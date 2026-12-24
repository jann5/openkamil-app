"""żywa tablica: wiadomość, która pokazuje listę i zmienia się razem z nią

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-22 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _numer() -> sa.types.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer, "sqlite")


def _czas() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "tablice",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("kanal", sa.String(16), nullable=False),
        sa.Column("zespol", sa.String(64), nullable=False),
        sa.Column("rozmowa", sa.String(255), nullable=False),
        sa.Column("wiadomosc", sa.String(64)),
        sa.Column("kto", sa.String(160), nullable=False),
        sa.Column("lista", _numer(), nullable=False),
        sa.Column("tytul", sa.String(150), nullable=False),
        sa.Column("wstep", sa.Text(), nullable=False),
        sa.Column("widok", sa.Text(), nullable=False),
        sa.Column("en", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("strefa", sa.String(64), nullable=False),
        sa.Column("stan", sa.String(16), nullable=False),
        sa.Column("powod", sa.String(16), nullable=False, server_default=""),
        sa.Column("wersja", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lista_z", _czas()),
        sa.Column("dzien", sa.String(10), nullable=False, server_default=""),
        sa.Column("odcisk", sa.String(64), nullable=False, server_default=""),
        sa.Column("odswiezono", _czas()),
        sa.Column("bledy", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("nastepna", _czas()),
        sa.Column("utworzono", _czas(), nullable=False),
    )
    op.create_index("ix_tablice_lista", "tablice", ["lista"])


def downgrade() -> None:
    op.drop_table("tablice")
