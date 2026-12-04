"""덤프 업로드 → 앱 DB 복원 작업.

흐름: 라우터가 업로드를 임시 파일로 받음 → Job 생성 → 백그라운드 태스크(run)가 적용 → 감사 로그.
작업 상태는 api 프로세스 메모리에만 둔다 (재시작하면 사라짐. 결과는 감사 로그에 남는다).

안전장치
- 슈퍼유저/root 로 덤프를 돌리지 않는다. 앱 DB에만 권한이 있는 임시 계정을 만들어 쓰고 끝나면 지운다.
- 클라이언트 바이너리(psql/mysql)를 쓰지 않으므로 메타 명령(셸 실행, 로컬 파일 읽기)이 실행될 길이 없다.
- Postgres 추가(append): 한 트랜잭션 → 실패하면 아무것도 안 바뀐다.
- Postgres 교체(replace): 임시 DB에 복원 성공한 뒤에만 이름을 바꿔 끼운다 → 실패하면 기존 DB 그대로.
- MySQL 은 DDL 이 자동 커밋이라 트랜잭션이 안 된다. 교체는 임시 DB에서 먼저 검증한 뒤 실제 DB를 비우고 다시 적용.
"""

import asyncio
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from starlette.concurrency import run_in_threadpool

from .. import audit
from .. import db as dbmod
from ..config import get_settings
from . import mysql_admin, naming, pg_admin
from .dump_parse import DumpError, mysql_definer, mysql_prepare, open_lines, parse_mysql, parse_pg, pg_skip_reason

log = logging.getLogger(__name__)

Mode = Literal["append", "replace"]
Status = Literal["running", "ok", "failed"]


@dataclass
class Job:
    id: str
    app: str
    engine: str
    database: str
    mode: Mode
    filename: str
    size_bytes: int
    actor: str
    path: str
    owner_host: str = "%"  # MySQL 앱 유저의 host 패턴 (DEFINER 로 씀)
    regrants: list[tuple[str, str]] = field(default_factory=list)  # PG: 복원 뒤 다시 줄 (계정, readonly|full)
    status: Status = "running"
    phase: str = "대기 중"
    bytes_read: int = 0
    statements: int = 0
    copy_rows: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    error: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    def reset_counts(self) -> None:
        self.bytes_read = self.statements = self.copy_rows = 0
        self.skipped = {}


JOBS: dict[str, Job] = {}
_BUSY: set[str] = set()  # 복원 중인 앱 이름 (앱당 하나만)
_TASKS: set[asyncio.Task] = set()  # 태스크가 GC 되지 않도록 참조 유지
_MAX_JOBS = 50


class Busy(Exception):
    pass


def reserve(app: str) -> None:
    if app in _BUSY:
        raise Busy(app)
    _BUSY.add(app)


def release(app: str) -> None:
    _BUSY.discard(app)


def start(job: Job) -> None:
    """reserve() 한 앱에 대해 작업을 등록하고 백그라운드로 실행한다."""
    JOBS[job.id] = job
    for old in sorted(JOBS.values(), key=lambda j: j.started_at)[: max(0, len(JOBS) - _MAX_JOBS)]:
        if old.status != "running":
            JOBS.pop(old.id, None)
    t = asyncio.create_task(run(job))
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)


def new_job_id() -> str:
    return secrets.token_hex(8)


async def run(job: Job) -> None:
    t0 = time.monotonic()
    try:
        if job.engine == "postgres":
            await _run_pg(job)
        elif job.engine == "mysql":
            await _run_mysql(job)
        else:
            raise DumpError(f"지원하지 않는 엔진: {job.engine}")
        job.status, job.phase = "ok", "완료"
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 작업 결과로 남긴다
        job.status, job.phase = "failed", "실패"
        job.error = str(e) or type(e).__name__
        if not isinstance(e, (DumpError, ApplyError)):
            log.exception("restore %s failed", job.id)
    finally:
        job.finished_at = datetime.now(UTC)
        release(job.app)
        try:
            os.unlink(job.path)
        except OSError:
            pass
        try:
            async with dbmod.SessionLocal() as session:
                await audit.record(
                    session, job.actor, "db.restore", job.app, ok=job.status == "ok",
                    error=job.error, mode=job.mode, engine=job.engine, filename=job.filename,
                    size_bytes=job.size_bytes, statements=job.statements, copy_rows=job.copy_rows,
                    skipped=job.skipped, seconds=round(time.monotonic() - t0, 1),
                )
        except Exception:
            log.exception("restore %s: audit record failed", job.id)


# ------------------------------------------------------------------ Postgres

async def _run_pg(job: Job) -> None:
    owner, db = naming.db_name(job.app), job.database  # 소유자 역할은 앱 이름, 대상 DB 는 앱의 DB 중 하나
    target = db if job.mode == "append" else f"{db}__restore"
    if job.mode == "replace":
        job.phase = "임시 DB 준비"
        await pg_admin.create_database(target, owner)
    role, pw = await pg_admin.create_temp_login(owner)
    ok = False
    try:
        job.phase = "적용 중" if job.mode == "append" else "임시 DB에 적용 중"
        await run_in_threadpool(_apply_pg, job, target, role, pw, owner)
        ok = True
    finally:
        try:
            if not ok and job.mode == "replace":
                await pg_admin.drop_database(target)
                await pg_admin.drop_temp_login(role, None, owner)
            else:
                await pg_admin.drop_temp_login(role, target, owner)
        except Exception as e:  # noqa: BLE001
            job.notes.append(f"임시 계정 {role} 정리 실패 (12시간 뒤 만료): {e}")
    if job.mode == "replace":
        job.phase = "기존 DB와 교체"
        await pg_admin.swap_database(target, db)
    # 복원된 객체는 임시 역할이 만든 뒤 소유자에게 넘어갔으므로 소유자의 기본 권한(ALTER DEFAULT PRIVILEGES)이
    # 적용되지 않았다 → 이 DB 에 권한이 있는 계정들의 권한을 다시 적용
    if job.regrants:
        job.phase = "계정 권한 다시 적용"
        for user, role in job.regrants:
            try:
                await pg_admin.grant(db, owner, user, role)
            except Exception as e:  # noqa: BLE001
                job.notes.append(f"{user} 권한 다시 적용 실패: {e}")


def _apply_pg(job: Job, dbname: str, user: str, password: str, owner: str) -> None:
    import psycopg

    s = get_settings()
    with open(job.path, "rb") as f, psycopg.connect(
        host=s.pg_host, port=s.pg_port, user=user, password=password, dbname=dbname, connect_timeout=3
    ) as conn:  # 블록을 정상 종료하면 commit, 예외면 rollback → 한 트랜잭션
        cur = conn.cursor()  # 임시 역할 그대로 실행 (소유자로 SET ROLE 하지 않는다 — pg_admin.create_temp_login 참고)
        n = 0
        for ev in parse_pg(open_lines(f)):
            n += 1
            stmt = ev[1]
            try:
                if ev[0] == "copy":
                    with cur.copy(stmt) as cp:
                        for row in ev[2]:
                            cp.write(row)
                            job.copy_rows += 1
                            if job.copy_rows % 10000 == 0:
                                job.bytes_read = f.tell()
                else:
                    reason = pg_skip_reason(stmt)
                    if reason:
                        job.skip(reason)
                        continue
                    cur.execute(stmt)
            except psycopg.Error as e:
                raise ApplyError(n, stmt, e) from e
            job.statements += 1
            if n % 50 == 0:
                job.bytes_read = f.tell()
        job.phase = "커밋 중"
    job.bytes_read = job.size_bytes


# ------------------------------------------------------------------ MySQL

async def _run_mysql(job: Job) -> None:
    db = job.database
    if job.mode == "append":
        user, pw = await mysql_admin.create_temp_user([db])
        try:
            job.phase = "적용 중"
            await run_in_threadpool(_apply_mysql, job, db, user, pw)
            await _check_definers(job, db, user)
        except Exception:
            if job.statements:
                job.notes.append(
                    "MySQL 은 트랜잭션으로 묶이지 않아 실패 전까지 적용된 내용이 DB에 남아 있어요. "
                    "다시 시도하려면 'DB 비우고 교체'를 쓰세요."
                )
            raise
        finally:
            await _drop_mysql_user(job, user)
        return

    tmp = f"{db}__restore"
    job.phase = "임시 DB 준비"
    await mysql_admin.recreate_database(tmp)
    user, pw = await mysql_admin.create_temp_user([db, tmp])
    try:
        # 1단계: 임시 DB에 먼저 적용해 덤프가 끝까지 들어가는지 확인 (실패하면 기존 DB는 그대로)
        job.phase = "검증: 임시 DB에 적용 중 (1/2)"
        await run_in_threadpool(_apply_mysql, job, tmp, user, pw)
        # 2단계: 실제 DB를 비우고 적용
        job.reset_counts()
        job.phase = "기존 DB 비우는 중 (2/2)"
        await mysql_admin.recreate_database(db)
        job.phase = "적용 중 (2/2)"
        try:
            await run_in_threadpool(_apply_mysql, job, db, user, pw)
            await _check_definers(job, db, user)
        except Exception:
            job.notes.append("검증은 통과했지만 실제 DB 적용 중 실패했어요. DB가 일부만 복원된 상태일 수 있어요.")
            raise
    finally:
        try:
            await mysql_admin.drop_database(tmp)
        except Exception as e:  # noqa: BLE001
            job.notes.append(f"임시 DB {tmp} 삭제 실패: {e}")
        await _drop_mysql_user(job, user)


async def _check_definers(job: Job, db: str, temp_user: str) -> None:
    """DEFINER 절 없이 만들어진 뷰·트리거·루틴은 임시 유저 소유가 되어, 유저를 지우면 동작하지 않는다."""
    try:
        objs = await mysql_admin.objects_defined_by(db, temp_user)
    except Exception as e:  # noqa: BLE001
        job.notes.append(f"DEFINER 확인 실패: {e}")
        return
    if objs:
        job.notes.append(
            "DEFINER 절 없이 만들어진 객체가 있어 임시 유저를 정의자로 갖게 됐어요. 다시 만들어 주세요: " + ", ".join(objs[:20])
        )


async def _drop_mysql_user(job: Job, user: str) -> None:
    try:
        await mysql_admin.drop_temp_user(user)
    except Exception as e:  # noqa: BLE001
        job.notes.append(f"임시 유저 {user} 정리 실패: {e}")


def _apply_mysql(job: Job, dbname: str, user: str, password: str) -> None:
    import pymysql

    s = get_settings()
    definer = mysql_definer(naming.db_name(job.app), job.owner_host)
    conn = pymysql.connect(
        host=s.mysql_host, port=s.mysql_port, user=user, password=password, database=dbname,
        charset="utf8mb4", autocommit=True, connect_timeout=3, local_infile=False,
        max_allowed_packet=256 * 1024 * 1024,
    )
    try:
        with open(job.path, "rb") as f, conn.cursor() as cur:
            n = 0
            for ev in parse_mysql(open_lines(f)):
                n += 1
                stmt, reason = mysql_prepare(ev[1], definer)
                if stmt is None:
                    job.skip(reason or "건너뜀")
                    continue
                if reason:
                    job.skip(reason)
                try:
                    cur.execute(stmt)
                except pymysql.Error as e:
                    hint = None
                    if e.args and e.args[0] == 1419:
                        hint = "MySQL 서버에 --log-bin-trust-function-creators=1 설정이 필요해요 (docker-compose.yml 참고)."
                    raise ApplyError(n, stmt, e, hint) from e
                job.statements += 1
                if n % 50 == 0:
                    job.bytes_read = f.tell()
    finally:
        conn.close()
    job.bytes_read = job.size_bytes


class ApplyError(Exception):
    def __init__(self, n: int, stmt: bytes, err: Exception, hint: str | None = None):
        preview = stmt[:300].decode("utf-8", errors="replace")
        if len(stmt) > 300:
            preview += " …"
        msg = f"{n}번째 문장에서 실패: {str(err).strip()}"
        if hint:
            msg += f"\n{hint}"
        super().__init__(f"{msg}\n\n{preview}")
