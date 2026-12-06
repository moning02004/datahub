"""콘솔 계정: 이름·역할(owner/admin/viewer)·최근 로그인

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("console_users")}
    with op.batch_alter_table("console_users") as b:
        if "name" not in cols:
            b.add_column(sa.Column("name", sa.String(64)))
        if "role" not in cols:
            # 이미 있던 계정은 모두 최고관리자 (지금까지 모든 권한이 있었다)
            b.add_column(sa.Column("role", sa.String(16), server_default="owner", nullable=False))
        if "last_login_at" not in cols:
            b.add_column(sa.Column("last_login_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    with op.batch_alter_table("console_users") as b:
        b.drop_column("last_login_at")
        b.drop_column("role")
        b.drop_column("name")
