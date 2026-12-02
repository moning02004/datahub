"""기준 스키마 (Alembic 도입 전 create_all 로 만들던 것)

이미 운영 중인 콘솔 DB 에는 테이블이 있으므로, 없는 테이블만 만든다.

Revision ID: 0001
Revises:
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _has(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    now = sa.text("CURRENT_TIMESTAMP")
    if not _has("apps"):
        op.create_table(
            "apps",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("name", sa.String(32), nullable=False),
            sa.Column("db_engine", sa.String(16)),
            sa.Column("volume_path", sa.String(255)),
            sa.Column("volume_quota_gb", sa.Integer),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        )
        op.create_index("ix_apps_name", "apps", ["name"], unique=True)
    if not _has("buckets"):
        op.create_table(
            "buckets",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("app_id", sa.Integer, sa.ForeignKey("apps.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(63), nullable=False, unique=True),
            sa.Column("access", sa.String(16), nullable=False),
            sa.Column("versioning", sa.Boolean, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        )
    if not _has("db_users"):
        op.create_table(
            "db_users",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("app_id", sa.Integer, sa.ForeignKey("apps.id", ondelete="CASCADE"), nullable=False),
            sa.Column("username", sa.String(64), nullable=False),
            sa.Column("host_pattern", sa.String(64)),
            sa.Column("role", sa.String(16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        )
    if not _has("access_keys"):
        op.create_table(
            "access_keys",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("app_id", sa.Integer, sa.ForeignKey("apps.id", ondelete="CASCADE"), nullable=False),
            sa.Column("access_key_id", sa.String(64), nullable=False, unique=True),
            sa.Column("name", sa.String(64), nullable=False),
            sa.Column("permission", sa.String(16), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True)),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        )
    if not _has("audit_log"):
        op.create_table(
            "audit_log",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("at", sa.DateTime(timezone=True), server_default=now, nullable=False),
            sa.Column("actor", sa.String(64), nullable=False),
            sa.Column("action", sa.String(64), nullable=False),
            sa.Column("target", sa.String(128), nullable=False),
            sa.Column("ok", sa.Boolean, nullable=False),
            sa.Column("detail", sa.JSON, nullable=False),
        )
        op.create_index("ix_audit_log_at", "audit_log", ["at"])


def downgrade() -> None:
    for t in ("audit_log", "access_keys", "db_users", "buckets", "apps"):
        op.drop_table(t)
