"""콘솔 계정 2단계 인증 (TOTP 비밀키·마지막 사용 칸·복구 코드)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("console_users")}
    with op.batch_alter_table("console_users") as b:
        if "totp_secret" not in cols:
            b.add_column(sa.Column("totp_secret", sa.String(64)))
        if "totp_last_step" not in cols:
            b.add_column(sa.Column("totp_last_step", sa.BigInteger()))
        if "recovery_codes" not in cols:
            b.add_column(sa.Column("recovery_codes", sa.Text()))


def downgrade() -> None:
    with op.batch_alter_table("console_users") as b:
        b.drop_column("recovery_codes")
        b.drop_column("totp_last_step")
        b.drop_column("totp_secret")
