"""#10·#11 권한 최소화: 콘솔 메타DB 전용 비슈퍼유저 역할, 마운트 축소, 관리자 계정 접속 대역 제한."""

import asyncio
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from app import main
from app.config import Settings, get_settings
from app.services import fs, pg_admin

REPO = Path(__file__).resolve().parents[2]


def test_console_url_modes():
    base = dict(pg_host="postgres", pg_port=5432, pg_superuser="admin", pg_superpass="su")
    assert Settings(**base).console_url == "postgresql+asyncpg://admin:su@postgres:5432/console"  # 예전 배포 호환
    s = Settings(**base, console_db_password="Abc123")
    assert s.console_url == "postgresql+asyncpg://console_app:Abc123@postgres:5432/console"
    assert Settings(**base, console_database_url="sqlite+aiosqlite:///x").console_url == "sqlite+aiosqlite:///x"


class Fake:
    def __init__(self, roles=(), datdba="admin", rels=()):
        self.sql, self.roles, self.datdba, self.rels = [], set(roles), datdba, list(rels)

    async def fetchval(self, q, *a):
        if "pg_roles" in q:
            return 1 if a[0] in self.roles else None
        if "datdba" in q:
            return self.datdba
        return 1

    async def fetch(self, q, *a):
        return self.rels

    async def execute(self, sql, *a):
        self.sql.append(sql)


def _patch(monkeypatch, fake):
    @asynccontextmanager
    async def connect(database="postgres"):
        yield fake

    monkeypatch.setattr(pg_admin, "connect", connect)


@pytest.mark.parametrize("exists,verb", [(False, "CREATE"), (True, "ALTER")])
def test_ensure_console_role(monkeypatch, exists, verb):
    fake = Fake(roles={"console_app"} if exists else ())
    _patch(monkeypatch, fake)
    asyncio.run(pg_admin.ensure_console_role("console_app", "Secret123"))
    (q,) = fake.sql
    assert q.startswith(f'{verb} ROLE "console_app" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION')
    assert "PASSWORD 'SCRAM-SHA-256$" in q and "Secret123" not in q


def test_adopt_console_database_moves_ownership(monkeypatch):
    fake = Fake(rels=[{"relname": "apps", "relkind": "r"}, {"relname": "alembic_version", "relkind": "r"},
                      {"relname": "v_x", "relkind": "v"}, {"relname": "Weird;", "relkind": "r"}])
    _patch(monkeypatch, fake)
    moved = asyncio.run(pg_admin.adopt_console_database("console", "console_app"))
    assert fake.sql == [
        'ALTER DATABASE "console" OWNER TO "console_app"',
        'ALTER TABLE public."apps" OWNER TO "console_app"',
        'ALTER TABLE public."alembic_version" OWNER TO "console_app"',
        'ALTER VIEW public."v_x" OWNER TO "console_app"',
    ]
    assert moved == ["apps", "alembic_version", "v_x"]  # 이상한 이름은 건드리지 않음


def test_ensure_console_database_bootstrap_order(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "console_database_url", None)
    monkeypatch.setattr(s, "console_db_password", "Secret123")
    monkeypatch.setattr(s, "pg_superuser", "admin")
    steps = []

    async def role(u, p):
        steps.append(("role", u))

    async def adopt(d, o):
        steps.append(("adopt", d, o))
        return []

    fake = Fake()
    fake.fetchval = lambda *a: asyncio.sleep(0, None)  # console DB 없음
    _patch(monkeypatch, fake)
    monkeypatch.setattr(pg_admin, "ensure_console_role", role)
    monkeypatch.setattr(pg_admin, "adopt_console_database", adopt)
    asyncio.run(main.ensure_console_database())  # console DB 없음 → 장부 충돌 확인도 통과
    assert steps[0] == ("role", "console_app")
    assert fake.sql == ['CREATE DATABASE "console" OWNER "console_app"']
    assert steps[1] == ("adopt", "console", "console_app")

    monkeypatch.setattr(s, "console_db_password", "not alnum!")
    with pytest.raises(RuntimeError):
        asyncio.run(main.ensure_console_database())


def test_console_role_that_is_app_account_refuses_startup(monkeypatch):
    """N7: CONSOLE_DB_USER 가 장부의 앱 계정 이름이면 그 역할을 덮어쓰기 전에 기동을 거부한다."""
    s = get_settings()
    monkeypatch.setattr(s, "console_database_url", None)
    monkeypatch.setattr(s, "console_db_password", "Secret123")
    monkeypatch.setattr(s, "console_db_user", "blog")
    monkeypatch.setattr(s, "pg_superuser", "admin")

    class Ledger(Fake):
        async def fetchval(self, q, *a):
            if "db_users WHERE" in q:
                return 1 if a == ("blog",) else None
            return True  # console DB·db_users 테이블 있음

    fake = Ledger()
    _patch(monkeypatch, fake)
    touched = []

    async def role(u, p):
        touched.append(u)

    monkeypatch.setattr(pg_admin, "ensure_console_role", role)
    with pytest.raises(RuntimeError, match="앱 계정"):
        asyncio.run(main.ensure_console_database())
    assert touched == [] and fake.sql == []
    assert asyncio.run(pg_admin.console_role_in_ledger("console", "console_app")) is False


def _rule(type_, users, address, netmask=None, auth="scram-sha-256"):
    return {"type": type_, "user_name": users, "address": address, "netmask": netmask, "auth_method": auth}


@pytest.mark.parametrize("rules,expected", [
    ([_rule("local", ["all"], None), _rule("host", ["all"], "all")], True),  # 공식 이미지 기본값
    ([_rule("host", ["admin", "console_app"], "172.30.30.0", "255.255.255.0"),
      _rule("host", ["admin", "console_app"], "all", auth="reject"), _rule("host", ["all"], "all")], False),  # 생성 파일
    ([_rule("host", ["all"], "0.0.0.0", "0.0.0.0")], True),
    ([_rule("host", ["blog"], "all")], False),
])
def test_superuser_reachable_from_anywhere(monkeypatch, rules, expected):
    monkeypatch.setattr(get_settings(), "pg_superuser", "admin")
    fake = Fake(rels=rules)
    _patch(monkeypatch, fake)
    assert asyncio.run(pg_admin.superuser_reachable_from_anywhere()) is expected


def test_security_warnings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "console_database_url", "postgresql+asyncpg://admin:x@pg/console")
    monkeypatch.setattr(s, "pg_superuser", "admin")
    monkeypatch.setattr(s, "session_secret", "x" * 32)
    monkeypatch.setattr(s, "admin_password", "p" * 12)

    async def yes():
        return True

    monkeypatch.setattr(pg_admin, "superuser_reachable_from_anywhere", yes)
    monkeypatch.setattr(main.mysql_admin, "root_from_anywhere", yes)
    w = asyncio.run(main.security_warnings())
    assert len(w) == 3 and "CONSOLE_DB_PASSWORD" in w[0]
    # 비어 있는 SESSION_SECRET·짧은 관리자 비밀번호도 알린다 (값은 메시지에 넣지 않음)
    monkeypatch.setattr(s, "session_secret", "")
    monkeypatch.setattr(s, "admin_password", "short-pw")
    w = asyncio.run(main.security_warnings())
    assert len(w) == 5 and "SESSION_SECRET" in w[3] and "ADMIN_PASSWORD" in w[4] and "short-pw" not in " ".join(w)


def test_disk_path_uses_mounted_subdir(monkeypatch, tmp_path):
    (tmp_path / "volumes").mkdir()
    assert fs.disk_path(str(tmp_path)) == str(tmp_path)
    monkeypatch.setattr(os.path, "ismount", lambda p: p.endswith("volumes"))
    assert fs.disk_path(str(tmp_path)) == str(tmp_path / "volumes")


def test_hba_entrypoint_generates_restricted_rules(tmp_path):
    """deploy/postgres/entrypoint-hba.sh: 관리자 역할은 api 고정 IP(/32)에서만 (대역 전체는 게이트웨이 .1 포함 → N5), 그 밖은 reject. 공식 엔트리포인트에 hba_file 전달."""
    stub = tmp_path / "docker-entrypoint.sh"
    stub.write_text('#!/bin/sh\necho "ARGS $*"\n')
    stub.chmod(0o755)
    hba = tmp_path / "hba" / "pg_hba.conf"
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "POSTGRES_USER": "admin", "CONSOLE_DB_USER": "console_app",
           "CONSOLE_NET_SUBNET": "172.31.99.0/24", "CONSOLE_API_IP": "172.31.99.10", "PG_HBA_FILE": str(hba)}
    out = subprocess.run(["sh", str(REPO / "deploy/postgres/entrypoint-hba.sh"), "postgres", "-c", "max_connections=200"],
                         env=env, capture_output=True, text=True, check=True).stdout
    assert out.strip() == f"ARGS postgres -c max_connections=200 -c hba_file={hba}"
    lines = [line.split() for line in hba.read_text().splitlines() if line and not line.startswith("#")]
    hosts = [x for x in lines if x[0] == "host"]
    assert hosts[0] == ["host", "all", "admin,console_app", "127.0.0.1/32", "scram-sha-256"]
    assert hosts[1] == ["host", "all", "admin,console_app", "172.31.99.10/32", "scram-sha-256"]
    assert hosts[2] == ["host", "all", "admin,console_app", "all", "reject"]
    assert hosts[-1] == ["host", "all", "all", "all", "scram-sha-256"]


def test_compose_mounts_only_usage_dirs():
    text = (REPO / "docker-compose.yml").read_text()
    assert ":/srv:ro" not in text
    assert "/volumes:/srv/volumes:ro" in text and "/backups:/srv/backups:ro" in text
    assert "CONSOLE_DATABASE_URL: postgresql" not in text  # 슈퍼유저 URL 을 강제하지 않는다
    assert "MYSQL_ROOT_HOST" in text and "entrypoint-hba.sh" in text
    # 관리자 접속은 api 고정 IP 하나 (대역 와일드카드 기본값 금지), 다른 컨테이너는 동적 범위에서만
    assert "ipv4_address: ${CONSOLE_API_IP" in text and "ip_range:" in text
    assert "MYSQL_ROOT_HOST: ${MYSQL_ROOT_HOST:-${CONSOLE_API_IP" in text and "172.30.30.%" not in text
