"""szkice działań czekające na zgodę

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "szkice",
        sa.Column("id", ID, nullable=False),
        sa.Column("kto", sa.String(length=160), nullable=False),
        sa.Column("osoba", sa.String(length=160), nullable=False),
        sa.Column("zespol", sa.String(length=160), nullable=True),
        sa.Column("autor", sa.String(length=160), nullable=True),
        sa.Column("narzedzie", sa.String(length=80), nullable=False),
        sa.Column("argumenty", sa.Text(), nullable=False),
        sa.Column("tytul", sa.String(length=200), nullable=False),
        sa.Column("podglad", sa.Text(), nullable=False),
        sa.Column("plik", sa.String(length=500), nullable=True),
        sa.Column("stan", sa.String(length=16), nullable=False),
        sa.Column("kanal", sa.String(length=16), nullable=True),
        sa.Column("rozmowa", sa.String(length=64), nullable=True),
        sa.Column("watek", sa.String(length=64), nullable=True),
        sa.Column("rozstrzygnal", sa.String(length=160), nullable=True),
        sa.Column("uwaga", sa.Text(), nullable=True),
        sa.Column("wynik", sa.Text(), nullable=True),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rozstrzygnieto", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_szkice_kto_stan", "szkice", ["kto", "stan"])
    op.create_index("ix_szkice_osoba_stan", "szkice", ["osoba", "stan"])


def downgrade() -> None:
    op.drop_index("ix_szkice_osoba_stan", table_name="szkice")
    op.drop_index("ix_szkice_kto_stan", table_name="szkice")
    op.drop_table("szkice")
