"""panele: liczby, wykresy i tabele, które same się odświeżają

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-25 16:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | Sequence[str] | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _numer() -> sa.types.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer, "sqlite")


def _czas() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "panele",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("zakres", sa.String(16), nullable=False),
        sa.Column("klucz", sa.String(400), nullable=False),
        sa.Column("zespol", sa.String(160)),
        sa.Column("nazwa", sa.String(80), nullable=False),
        sa.Column("tresc", sa.Text(), nullable=False),
        sa.Column("wyniki", sa.Text(), nullable=False),
        sa.Column("autor", sa.String(160)),
        sa.Column("nastepna", _czas()),
        sa.Column("utworzono", _czas(), nullable=False),
        sa.Column("zmieniono", _czas(), nullable=False),
        sa.Column("usuniety", _czas()),
    )
    op.create_index("ix_panele_zakres", "panele", ["zakres", "klucz"])
    op.create_index("ix_panele_nastepna", "panele", ["nastepna"])
    op.create_table(
        "panele_wersje",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("panel", _numer(), nullable=False),
        sa.Column("autor", sa.String(160)),
        sa.Column("kiedy", _czas(), nullable=False),
        sa.Column("opis", sa.String(300), nullable=False),
        sa.Column("przed", sa.Text(), nullable=False),
    )
    op.create_index("ix_panele_wersje_panel", "panele_wersje", ["panel"])


def downgrade() -> None:
    op.drop_table("panele_wersje")
    op.drop_table("panele")
