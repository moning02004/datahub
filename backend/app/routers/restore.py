"""덤프 업로드 → 앱 DB 복원.

POST /apps/{name}/restore?mode=append|replace&filename=...&confirm=<앱이름>
  본문 = 덤프 파일 그대로 (application/octet-stream, .sql 또는 .sql.gz). multipart 아님.
  업로드를 다 받으면 202 + 작업 정보. 실제 적용은 백그라운드에서 진행된다.
GET /restores/{id}            작업 상태 (폴링)
GET /apps/{name}/restores     앱의 최근 작업들 (페이지를 새로 열었을 때 진행 중 작업 이어 보기)
"""

import os
import tempfile
from pathlib import PurePosixPath, PureWindowsPath

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import App, DbGrant, DbUser
from ..schemas import RestoreJobOut, RestoreMode
from ..services import naming, restore
from ..services.dump_parse import DumpError, open_lines

router = APIRouter()


def _out(job: restore.Job) -> RestoreJobOut:
    return RestoreJobOut.model_validate(job, from_attributes=True)


def _display_name(filename: str | None) -> str:
    # 화면·감사 로그 표시용일 뿐 경로로 쓰지 않는다
    base = PureWindowsPath(PurePosixPath(filename or "dump.sql").name).name
    return base[:200] or "dump.sql"


@router.post("/apps/{name}/restore", response_model=RestoreJobOut, status_code=202)
async def upload_restore(
    name: str,
    request: Request,
    mode: RestoreMode = "append",
    filename: str | None = None,
    confirm: str | None = Query(default=None, description="mode=replace 일 때 앱 이름을 다시 입력"),
    database: str | None = Query(default=None, description="대상 DB (비우면 앱의 기본 DB)"),
    session: AsyncSession = Depends(get_session),
    actor: str = Depends(current_actor),
):
    s = get_settings()
    app = await session.scalar(
        select(App).where(App.name == name).options(
            selectinload(App.db_users).selectinload(DbUser.grants).selectinload(DbGrant.database),
            selectinload(App.databases),
        )
    )
    if not app:
        raise HTTPException(404, "app not found")
    if app.db_engine not in ("postgres", "mysql"):
        raise HTTPException(400, "이 앱에는 데이터베이스가 없어요")
    target = database or naming.db_name(app.name)
    if target not in {d.name for d in app.databases}:
        raise HTTPException(400, "이 앱의 데이터베이스가 아니에요")
    if mode == "replace" and confirm != app.name:
        raise HTTPException(400, "교체 복원은 앱 이름을 다시 입력해야 해요")
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > s.restore_max_bytes:
        raise HTTPException(413, f"덤프가 너무 커요 (최대 {s.restore_max_bytes // 1024**2} MB)")

    try:
        restore.reserve(app.name)
    except restore.Busy:
        raise HTTPException(409, "이 앱은 이미 복원 중이에요") from None

    path = None
    try:
        fd, path = tempfile.mkstemp(prefix="restore-", suffix=".dump", dir=s.restore_tmp_dir)
        size = 0
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > s.restore_max_bytes:
                    raise HTTPException(413, f"덤프가 너무 커요 (최대 {s.restore_max_bytes // 1024**2} MB)")
                f.write(chunk)
        if size == 0:
            raise HTTPException(400, "빈 파일이에요")
        try:
            with open(path, "rb") as f:
                open_lines(f)  # 형식(평문/gzip/커스텀 형식) 빠른 확인
        except (DumpError, OSError, EOFError) as e:
            raise HTTPException(400, str(e)) from e

        job = restore.Job(
            id=restore.new_job_id(), app=app.name, engine=app.db_engine, database=target,
            mode=mode, filename=_display_name(filename), size_bytes=size, actor=actor, path=path,
            regrants=[(u.username, g.role) for u in app.db_users for g in u.grants
                      if u.role != "owner" and g.database.name == target and app.db_engine == "postgres"],
            owner_host=next((u.host_pattern for u in app.db_users if u.role == "owner" and u.host_pattern),
                            s.app_host_pattern),
        )
        restore.start(job)  # 이제부터 임시 파일 삭제·release 는 작업이 책임진다
        return _out(job)
    except BaseException:
        restore.release(app.name)
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
        raise


@router.get("/restores/{job_id}", response_model=RestoreJobOut)
async def get_restore(job_id: str):
    job = restore.JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "작업을 찾을 수 없어요 (api 가 재시작되면 사라져요. 결과는 감사 로그 확인)")
    return _out(job)


@router.get("/apps/{name}/restores", response_model=list[RestoreJobOut])
async def list_app_restores(name: str):
    jobs = sorted((j for j in restore.JOBS.values() if j.app == name), key=lambda j: j.started_at, reverse=True)
    return [_out(j) for j in jobs[:10]]
