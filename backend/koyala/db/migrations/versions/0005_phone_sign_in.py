"""phone sign-in

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-29 09:51:40.651298
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "otp_challenges",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("phone_lookup", sa.String(length=64), nullable=False),
        sa.Column("phone_masked", sa.String(length=32), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("ip_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_otp_challenges_created_at"), "otp_challenges", ["created_at"], unique=False
    )
    op.create_index(
        "ix_otp_challenges_ip_created", "otp_challenges", ["ip_hash", "created_at"], unique=False
    )
    op.create_index(
        "ix_otp_challenges_phone_created",
        "otp_challenges",
        ["phone_lookup", "created_at"],
        unique=False,
    )
    op.add_column("users", sa.Column("phone_lookup", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("phone_masked", sa.String(length=32), nullable=True))
    # A unique index rather than a constraint: SQLite can't ALTER TABLE ADD CONSTRAINT.
    op.create_index(op.f("ix_users_phone_lookup"), "users", ["phone_lookup"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_users_phone_lookup"), table_name="users")
    op.drop_column("users", "phone_masked")
    op.drop_column("users", "phone_lookup")
    op.drop_index("ix_otp_challenges_phone_created", table_name="otp_challenges")
    op.drop_index("ix_otp_challenges_ip_created", table_name="otp_challenges")
    op.drop_index(op.f("ix_otp_challenges_created_at"), table_name="otp_challenges")
    op.drop_table("otp_challenges")
