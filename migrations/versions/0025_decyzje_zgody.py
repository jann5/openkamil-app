"""zgody: jedna decyzja o pytaniu dla osoby, skutku i miejsca

Dawne zgody zostają w `zgody` bez zmian. Do nowej tabeli przepisuje je program przy starcie (`decyzje_dawne.przenies`),
bo miejsce i wyjątki stoją w nich w słowach osoby.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-25 22:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | Sequence[str] | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _numer() -> sa.types.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer, "sqlite")


def _czas() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "decyzje_zgody",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("kto", sa.String(160), nullable=False),
        sa.Column("zespol", sa.String(160)),
        sa.Column("skutek", sa.String(80), nullable=False),
        sa.Column("miejsce", sa.String(500), nullable=False),
        sa.Column("nazwa", sa.String(200), nullable=False),
        sa.Column("zadanie", sa.String(255), nullable=False),
        sa.Column("temat", sa.String(200), nullable=False),
        sa.Column("decyzja", sa.String(16), nullable=False),
        sa.Column("razem", _numer()),
        sa.Column("zgoda", _numer()),
        sa.Column("granice", sa.Text(), nullable=False),
        sa.Column("cytat", sa.Text()),
        sa.Column("zrodlo", sa.String(16), nullable=False),
        sa.Column("udzielil", sa.String(160), nullable=False),
        sa.Column("utworzono", _czas(), nullable=False),
        sa.Column("wazna_do", _czas()),
        sa.Column("koniec", _czas()),
        sa.Column("zakonczyl", sa.String(160)),
        sa.Column("poprzednia", _numer()),
    )
    op.create_index("ix_decyzje_zgody_kto", "decyzje_zgody", ["kto"])
    op.create_index("ix_decyzje_zgody_zgoda", "decyzje_zgody", ["zgoda"])
    czynna = sa.text("koniec IS NULL")
    op.create_index(
        "uq_decyzje_zgody_czynna",
        "decyzje_zgody",
        ["kto", "skutek", "miejsce", "zadanie", "temat"],
        unique=True,
        postgresql_where=czynna,
        sqlite_where=czynna,
    )


def downgrade() -> None:
    op.drop_table("decyzje_zgody")
