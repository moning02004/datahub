"""#9 Postgres 에 비밀번호 평문 대신 SCRAM-SHA-256 verifier 를 넘긴다."""

import asyncio
import base64
import hashlib
import hmac
from contextlib import asynccontextmanager

import pytest

from app.services import naming, pg_admin


def _verify_rfc7677(verifier: str) -> None:
    """RFC 7677 의 예시 교환(user/pencil)을 서버 입장에서 검증: verifier 만으로 클라이언트 증명과 서버 서명이 맞아야 한다."""
    head, keys = verifier.split("$", 1)[1].split("$")
    stored_key, server_key = (base64.b64decode(k) for k in keys.split(":"))
    auth = ("n=user,r=rOprNGfwEbeRWgbNEkqO,"
            "r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0,s=W22ZaJ0SNY7soEsUEjb6gQ==,i=4096,"
            "c=biws,r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0").encode()
    proof = base64.b64decode("dHzbZapWIk4jUhN+Ute9ytag9zjfMHgsqmmiz7AndVQ=")
    client_sig = hmac.new(stored_key, auth, hashlib.sha256).digest()
    client_key = bytes(a ^ b for a, b in zip(proof, client_sig, strict=True))
    assert hashlib.sha256(client_key).digest() == stored_key
    assert base64.b64encode(hmac.new(server_key, auth, hashlib.sha256).digest()).decode() == \
        "6rriTRBi23WpRR/wtup+mMhUZUn/dB5nLTJRsjl95G4="


def test_scram_verifier_matches_rfc7677_vector():
    v = naming.pg_scram_verifier("pencil", salt=base64.b64decode("W22ZaJ0SNY7soEsUEjb6gQ=="))
    assert v.startswith("SCRAM-SHA-256$4096:W22ZaJ0SNY7soEsUEjb6gQ==$")
    _verify_rfc7677(v)


def test_scram_verifier_format_and_salt():
    pw = naming.new_password()
    a, b = naming.pg_scram_verifier(pw), naming.pg_scram_verifier(pw)
    assert a != b  # 매번 새 salt
    assert pw not in a
    import re
    assert re.fullmatch(r"SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+", a)  # SQL 리터럴에 안전
    with pytest.raises(ValueError):
        naming.pg_scram_verifier("it's")


def test_pg_admin_never_sends_plaintext(monkeypatch):
    """역할 생성·비밀번호 재발급·복원용 임시 역할: 실행되는 SQL 에 평문 비밀번호가 없다."""
    sent: list[str] = []

    class Conn:
        async def execute(self, sql, *a):
            sent.append(sql)

        async def fetchval(self, *a):
            return None

    @asynccontextmanager
    async def fake_connect(database="postgres"):
        yield Conn()

    monkeypatch.setattr(pg_admin, "connect", fake_connect)
    pw = naming.new_password()

    async def run():
        await pg_admin.create_app_db("blog", "blog", pw)
        await pg_admin.create_login("blog_ro", pw)
        await pg_admin.set_password("blog", pw)
        await pg_admin.create_temp_login("blog")

    asyncio.run(run())
    pw_sql = [q for q in sent if "PASSWORD" in q]
    assert len(pw_sql) == 4
    assert all("PASSWORD 'SCRAM-SHA-256$4096:" in q for q in pw_sql)
    assert not any(pw in q for q in sent)
