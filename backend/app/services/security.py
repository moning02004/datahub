"""배포 설정 점검 (바꾸지는 않고 알리기만 — 잘못 바꾸면 관리자 접속이 끊긴다). README '권한 최소화' 참고.

api 기동 때 로그에 남기고(main.security_warnings), 설정 화면(GET /settings/system)에도 보여 준다.
운영자가 서버 로그를 보지 않아도 화면에서 알 수 있게.
"""

import logging

from sqlalchemy.engine import make_url

from ..config import get_settings
from . import mysql_admin, pg_admin

log = logging.getLogger(__name__)

MIN_ADMIN_PASSWORD = 12


async def checks() -> list[str]:
    """고칠 것 목록 (없으면 빈 목록). 서비스 조회가 실패한 항목은 건너뛴다."""
    s = get_settings()
    out = []
    if make_url(s.console_url).username == s.pg_superuser:
        out.append("콘솔 메타DB 에 PG 슈퍼유저로 접속 중: .env 에 CONSOLE_DB_PASSWORD 를 설정하세요")
    for msg, check in (("Postgres 슈퍼유저가 모든 주소에서 접속 가능 (pg_hba)", pg_admin.superuser_reachable_from_anywhere),
                       ("MySQL root 접속 허용 호스트가 와일드카드('%' 등): api 고정 IP(CONSOLE_API_IP)로 제한하세요",
                        mysql_admin.root_from_anywhere)):
        try:
            if await check():
                out.append(msg)
        except Exception as e:  # noqa: BLE001
            log.info("security check skipped (%s): %s", msg, e)
    if not s.session_secret:
        out.append("SESSION_SECRET 이 비어 있어요: api 를 다시 시작할 때마다 모두 로그아웃돼요")
    if len(s.admin_password) < MIN_ADMIN_PASSWORD:
        out.append(f"관리자 비밀번호(ADMIN_PASSWORD)가 {MIN_ADMIN_PASSWORD}자보다 짧아요")
    return out
