"""zbieranie odpowiedzi od kilku osób: co i kogo pytamy, rundy i odpowiedzi

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-22 05:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _numer() -> sa.types.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer, "sqlite")


def _czas() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "zbierania",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("rutyna", _numer(), nullable=False),
        sa.Column("kto", sa.String(160), nullable=False),
        sa.Column("pyta", sa.String(160), nullable=False),
        sa.Column("kanal", sa.String(16), nullable=False),
        sa.Column("zespol", sa.String(64), nullable=False),
        sa.Column("pytanie", sa.Text(), nullable=False),
        sa.Column("opcje", sa.Text(), nullable=False),
        sa.Column("osoby", sa.Text(), nullable=False),
        sa.Column("minuty", sa.Integer(), nullable=False),
        sa.Column("przypomnien", sa.Integer(), nullable=False),
        sa.Column("cel", sa.Text(), nullable=False),
        sa.Column("en", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("start", _czas()),
        sa.Column("odwolane", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("utworzono", _czas(), nullable=False),
    )
    op.create_index("ix_zbierania_rutyna", "zbierania", ["rutyna"])
    op.create_table(
        "zbierania_rundy",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("zbieranie", _numer(), nullable=False),
        sa.Column("poczatek", _czas(), nullable=False),
        sa.Column("termin", _czas(), nullable=False),
        sa.Column("zamknieta", _czas()),
        sa.Column("wynik", sa.String(16), nullable=False, server_default=""),
        sa.Column("decyzje", sa.Text(), nullable=False, server_default=""),
        sa.Column("gdzie", sa.String(255)),
        sa.Column("watek", sa.String(64)),
        sa.Column("wiadomosc", sa.String(64)),
    )
    op.create_index("ix_zbierania_rundy", "zbierania_rundy", ["zbieranie"])
    op.create_table(
        "zbierania_odpowiedzi",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("runda", _numer(), nullable=False),
        sa.Column("zespol", sa.String(64), nullable=False),
        sa.Column("osoba", sa.String(64), nullable=False),
        sa.Column("imie", sa.String(120), nullable=False),
        sa.Column("stan", sa.String(16), nullable=False),
        sa.Column("rozmowa", sa.String(64)),
        sa.Column("wiadomosc", sa.String(64)),
        sa.Column("wybor", sa.String(80)),
        sa.Column("slowa", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("kiedy", _czas()),
        sa.Column("powod", sa.String(200)),
        sa.Column("przypomniano", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cisza", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("strefa", sa.String(64)),
        sa.Column("en", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("uq_zbierania_odpowiedzi", "zbierania_odpowiedzi", ["runda", "osoba"], unique=True)
    op.create_index("ix_zbierania_odpowiedzi_osoba", "zbierania_odpowiedzi", ["zespol", "osoba"])


def downgrade() -> None:
    for tabela in ("zbierania_odpowiedzi", "zbierania_rundy", "zbierania"):
        op.drop_table(tabela)
