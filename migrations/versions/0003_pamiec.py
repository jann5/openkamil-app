"""pamięć i procedury Kamila

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12 12:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "pamiec",
        sa.Column("id", ID, nullable=False),
        sa.Column("zakres", sa.String(length=16), nullable=False),
        sa.Column("klucz", sa.String(length=160), nullable=False),
        sa.Column("tekst", sa.Text(), nullable=False),
        sa.Column("autor", sa.String(length=160), nullable=True),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("zmieniono", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pamiec_zakres", "pamiec", ["zakres", "klucz"])
    op.create_table(
        "procedury",
        sa.Column("id", ID, nullable=False),
        sa.Column("zakres", sa.String(length=16), nullable=False),
        sa.Column("klucz", sa.String(length=160), nullable=False),
        sa.Column("nazwa", sa.String(length=80), nullable=False),
        sa.Column("opis", sa.String(length=300), nullable=False),
        sa.Column("tresc", sa.Text(), nullable=False),
        sa.Column("wersja", sa.Integer(), nullable=False),
        sa.Column("zmieniono", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_procedury_nazwa", "procedury", ["zakres", "klucz", "nazwa"], unique=True)
    op.create_table(
        "procedury_wersje",
        sa.Column("id", ID, nullable=False),
        sa.Column("procedura", ID, nullable=False),
        sa.Column("wersja", sa.Integer(), nullable=False),
        sa.Column("opis", sa.String(length=300), nullable=False),
        sa.Column("tresc", sa.Text(), nullable=False),
        sa.Column("powod", sa.String(length=300), nullable=True),
        sa.Column("autor", sa.String(length=160), nullable=True),
        sa.Column("zapisano", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_procedury_wersje_procedura", "procedury_wersje", ["procedura"])


def downgrade() -> None:
    op.drop_index("ix_procedury_wersje_procedura", table_name="procedury_wersje")
    op.drop_table("procedury_wersje")
    op.drop_index("uq_procedury_nazwa", table_name="procedury")
    op.drop_table("procedury")
    op.drop_index("ix_pamiec_zakres", table_name="pamiec")
    op.drop_table("pamiec")
