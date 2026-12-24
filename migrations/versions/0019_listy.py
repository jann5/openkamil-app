"""listy, które Kamil prowadzi na stałe: kolumny, wiersze i zmiany do cofnięcia

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-22 03:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | Sequence[str] | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _numer() -> sa.types.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer, "sqlite")


def upgrade() -> None:
    op.create_table(
        "listy",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("zakres", sa.String(16), nullable=False),
        sa.Column("klucz", sa.String(400), nullable=False),
        sa.Column("nazwa", sa.String(80), nullable=False),
        sa.Column("opis", sa.String(500), nullable=False),
        sa.Column("kolumny", sa.Text(), nullable=False),
        sa.Column("klucz_wiersza", sa.Text(), nullable=False),
        sa.Column("nastepny", sa.Integer(), nullable=False),
        sa.Column("autor", sa.String(160)),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("zmieniono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("usunieta", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_listy_zakres", "listy", ["zakres", "klucz"])
    op.create_table(
        "listy_wiersze",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("lista", _numer(), nullable=False),
        sa.Column("nr", sa.Integer(), nullable=False),
        sa.Column("dane", sa.Text(), nullable=False),
        sa.Column("autor", sa.String(160)),
        sa.Column("dodano", sa.DateTime(timezone=True), nullable=False),
        sa.Column("zmieniono", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_listy_wiersze", "listy_wiersze", ["lista", "nr"], unique=True)
    op.create_table(
        "listy_zmiany",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("lista", _numer(), nullable=False),
        sa.Column("autor", sa.String(160)),
        sa.Column("kiedy", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opis", sa.String(300), nullable=False),
        sa.Column("przed", sa.Text(), nullable=False),
    )
    op.create_index("ix_listy_zmiany_lista", "listy_zmiany", ["lista"])


def downgrade() -> None:
    for tabela in ("listy_zmiany", "listy_wiersze", "listy"):
        op.drop_table(tabela)
