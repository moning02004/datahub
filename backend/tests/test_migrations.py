"""Alembic: 빈 DB 와, Alembic 도입 전(create_all) 콘솔 DB 둘 다 head 까지 올라가는지."""

import sqlalchemy as sa

from app.db import Base, run_migrations


def _engine(tmp_path, name="m.db"):
    return sa.create_engine(f"sqlite:///{tmp_path}/{name}")


def test_fresh_database_matches_models(tmp_path):
    eng = _engine(tmp_path)
    with eng.begin() as c:
        run_migrations(c)
    insp = sa.inspect(eng)
    assert set(insp.get_table_names()) >= set(Base.metadata.tables) | {"alembic_version"}
    for t in Base.metadata.tables.values():
        assert {c["name"] for c in insp.get_columns(t.name)} == {c.name for c in t.columns}, t.name
    with eng.begin() as c:
        run_migrations(c)  # 두 번 실행해도 안전
        assert c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == "0003"


def test_legacy_create_all_database_is_migrated(tmp_path):
    """Alembic 도입 전: apps.bucket 컬럼이 있고, 계정 role 이 owner/readonly/full, databases 테이블 없음."""
    eng = _engine(tmp_path)
    with eng.begin() as c:
        c.execute(sa.text("CREATE TABLE apps (id INTEGER PRIMARY KEY, name VARCHAR(32) NOT NULL UNIQUE, db_engine VARCHAR(16), "
                          "bucket VARCHAR(63), volume_path VARCHAR(255), volume_quota_gb INTEGER, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"))
        c.execute(sa.text("CREATE TABLE buckets (id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL REFERENCES apps(id), name VARCHAR(63) NOT NULL UNIQUE, "
                          "access VARCHAR(16) NOT NULL, versioning BOOLEAN NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"))
        c.execute(sa.text("CREATE TABLE db_users (id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL REFERENCES apps(id), username VARCHAR(64) NOT NULL, "
                          "host_pattern VARCHAR(64), role VARCHAR(16) NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"))
        c.execute(sa.text("INSERT INTO apps (id, name, db_engine, bucket) VALUES (1, 'my-blog', 'postgres', 'my-blog-files'), (2, 'cdn', NULL, NULL)"))
        c.execute(sa.text("INSERT INTO db_users (app_id, username, role) VALUES (1, 'my_blog', 'owner'), (1, 'my_blog_ro', 'readonly')"))
    with eng.begin() as c:
        run_migrations(c)
    with eng.connect() as c:
        assert c.execute(sa.text("SELECT app_id, name FROM databases")).all() == [(1, "my_blog")]
        grants = c.execute(sa.text("SELECT u.username, u.role, g.role FROM db_grants g JOIN db_users u ON u.id = g.db_user_id ORDER BY u.id")).all()
        assert grants == [("my_blog", "owner", "owner"), ("my_blog_ro", "user", "readonly")]
        assert c.execute(sa.text("SELECT name, access FROM buckets")).all() == [("my-blog-files", "private")]
    assert "bucket" not in {col["name"] for col in sa.inspect(eng).get_columns("apps")}
    assert {"access_keys", "audit_log"} <= set(sa.inspect(eng).get_table_names())  # 없던 테이블은 만들어짐


def test_legacy_with_empty_new_tables_already_created(tmp_path):
    """Alembic 도입 직전 코드(create_all)가 빈 databases/db_grants 를 먼저 만든 경우."""
    eng = _engine(tmp_path)
    with eng.begin() as c:
        Base.metadata.create_all(c)  # 최신 모델 테이블 전부 (비어 있음)
        c.execute(sa.text("ALTER TABLE apps ADD COLUMN bucket VARCHAR(63)"))
        c.execute(sa.text("INSERT INTO apps (id, name, db_engine, bucket, created_at) VALUES (1, 'shop', 'mysql', NULL, CURRENT_TIMESTAMP)"))
        c.execute(sa.text("INSERT INTO db_users (app_id, username, host_pattern, role, created_at) VALUES (1, 'shop', '%', 'owner', CURRENT_TIMESTAMP)"))
    with eng.begin() as c:
        run_migrations(c)
    with eng.connect() as c:
        assert c.execute(sa.text("SELECT name FROM databases")).scalars().all() == ["shop"]
        assert c.execute(sa.text("SELECT role FROM db_grants")).scalars().all() == ["owner"]


def test_startup_removes_leftover_upload_files(tmp_path, monkeypatch):
    from app import main
    from app.config import Settings

    (tmp_path / "restore-abc.dump").write_bytes(b"secret dump")
    (tmp_path / "upload-xyz").write_bytes(b"secret file")
    (tmp_path / "keep.txt").write_bytes(b"x")
    monkeypatch.setattr(main, "get_settings", lambda: Settings(restore_tmp_dir=str(tmp_path)))
    assert main.sweep_upload_temp_files() == 2
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"]
