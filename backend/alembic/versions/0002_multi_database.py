"""앱당 DB 여러 개 + 계정별 DB 권한, 예전 apps.bucket 정리

- databases, db_grants 테이블
- DB 엔진이 있는 앱마다 기본 DB(<앱>, 하이픈→_) 한 줄
- 기존 계정은 그 DB에 지금 권한 그대로 (owner → owner, readonly/full → 같은 값), 계정 role 은 owner | user 로
- 예전 단일 버킷 컬럼 apps.bucket 이 남아 있으면 buckets 로 옮기고 컬럼 삭제

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    now = sa.text("CURRENT_TIMESTAMP")
    insp = sa.inspect(bind)
    # Alembic 도입 직전 코드가 create_all 로 빈 테이블을 먼저 만들었을 수 있다 → 없을 때만 만든다
    if not insp.has_table("databases"):
        op.create_table(
        "databases",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("app_id", sa.Integer, sa.ForeignKey("apps.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
    )
    if not insp.has_table("db_grants"):
        op.create_table(
        "db_grants",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("db_user_id", sa.Integer, sa.ForeignKey("db_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("database_id", sa.Integer, sa.ForeignKey("databases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.UniqueConstraint("db_user_id", "database_id"),
    )

    apps = bind.execute(sa.text(
        "SELECT a.id, a.name FROM apps a WHERE a.db_engine IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM databases d WHERE d.app_id = a.id)"
    )).all()
    for app_id, name in apps:
        bind.execute(sa.text("INSERT INTO databases (app_id, name) VALUES (:a, :n)"),
                     {"a": app_id, "n": name.replace("-", "_")})
    bind.execute(sa.text(
        "INSERT INTO db_grants (db_user_id, database_id, role) "
        "SELECT u.id, d.id, u.role FROM db_users u JOIN databases d ON d.app_id = u.app_id "
        "WHERE u.role <> 'user' AND NOT EXISTS (SELECT 1 FROM db_grants g WHERE g.db_user_id = u.id)"
    ))
    bind.execute(sa.text("UPDATE db_users SET role = 'user' WHERE role <> 'owner'"))

    if "bucket" in {c["name"] for c in sa.inspect(bind).get_columns("apps")}:
        bind.execute(sa.text(
            "INSERT INTO buckets (app_id, name, access, versioning) "
            "SELECT a.id, a.bucket, 'private', false FROM apps a "
            "WHERE a.bucket IS NOT NULL AND NOT EXISTS (SELECT 1 FROM buckets b WHERE b.name = a.bucket)"
        ))
        with op.batch_alter_table("apps") as batch:
            batch.drop_column("bucket")


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE db_users SET role = (SELECT g.role FROM db_grants g JOIN databases d ON d.id = g.database_id "
        "WHERE g.db_user_id = db_users.id ORDER BY d.id LIMIT 1) WHERE role = 'user'"
    ))
    op.drop_table("db_grants")
    op.drop_table("databases")
