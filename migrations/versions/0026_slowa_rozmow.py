"""rozmowy: co w wiadomości napisał człowiek, zapisane na stałe

Wiadomości sprzed tej wersji nie mają znaku. Zostają w rozmowie, ale ich słowa nie są już zgodą (slowa_rozmow.py).
Starsza wersja programu tej tabeli nie czyta, więc powrót do niej niczego nie psuje.

Revision ID: 0026
Revises: 0025
Create Date: 2027-01-01 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | Sequence[str] | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _numer() -> sa.types.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer, "sqlite")


def upgrade() -> None:
    op.create_table(
        "slowa_rozmow",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("rozmowa", sa.String(200), nullable=False),
        sa.Column("rodzaj", sa.String(16), nullable=False),
        sa.Column("wiadomosc", _numer()),
        sa.Column("odcisk", sa.String(64), nullable=False),
        sa.Column("tekst", sa.Text(), nullable=False),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_slowa_rozmow_rozmowa", "slowa_rozmow", ["rozmowa"])


def downgrade() -> None:
    op.drop_table("slowa_rozmow")
