"""trwała kolejka zleceń

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-16 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "zlecenia",
        sa.Column("id", ID, nullable=False),
        sa.Column("stan", sa.String(length=16), nullable=False),
        sa.Column("zrodlo", sa.String(length=16), nullable=False),
        sa.Column("kanal", sa.String(length=16), nullable=False),
        sa.Column("zespol", sa.String(length=160), nullable=False),
        sa.Column("rozmowa", sa.String(length=64), nullable=False),
        sa.Column("watek", sa.String(length=64), nullable=False),
        sa.Column("wiadomosc", sa.String(length=64), nullable=False),
        sa.Column("zlecajacy", sa.String(length=160), nullable=False),
        sa.Column("dane", sa.Text(), nullable=False),
        sa.Column("proby", sa.Integer(), nullable=False),
        sa.Column("blad", sa.Text(), nullable=True),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("zaczeto", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sygnal_zycia", sa.DateTime(timezone=True), nullable=True),
        sa.Column("zakonczono", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_zlecenia_stan", "zlecenia", ["stan"])


def downgrade() -> None:
    op.drop_index("ix_zlecenia_stan", table_name="zlecenia")
    op.drop_table("zlecenia")
