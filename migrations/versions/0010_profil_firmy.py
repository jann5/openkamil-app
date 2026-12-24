"""profil firmy (dane, podpis, styl) z historią zmian i cennik z wersjami

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-17 00:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "firma_profil",
        sa.Column("zespol", sa.String(160), primary_key=True),
        sa.Column("klucz", sa.String(32), primary_key=True),
        sa.Column("wartosc", sa.Text(), nullable=False),
        sa.Column("autor", sa.String(160)),
        sa.Column("zmieniono", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "firma_wersje",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("zespol", sa.String(160), nullable=False),
        sa.Column("klucz", sa.String(32), nullable=False),
        sa.Column("stara", sa.Text()),
        sa.Column("nowa", sa.Text()),
        sa.Column("autor", sa.String(160)),
        sa.Column("zrodlo", sa.String(300)),
        sa.Column("zapisano", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_firma_wersje_zespol", "firma_wersje", ["zespol"])
    op.create_table(
        "cennik_wersje",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("zespol", sa.String(160), nullable=False),
        sa.Column("plik", sa.String(200)),
        sa.Column("autor", sa.String(160)),
        sa.Column("cofniety", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("zapisano", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_cennik_wersje_zespol", "cennik_wersje", ["zespol"])
    op.create_table(
        "cennik_pozycje",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("wersja", ID, nullable=False),
        sa.Column("nazwa", sa.String(300), nullable=False),
        sa.Column("jednostka", sa.String(30)),
        sa.Column("cena_netto", sa.String(32), nullable=False),
        sa.Column("vat", sa.String(8)),
        sa.Column("kod", sa.String(60)),
    )
    op.create_index("ix_cennik_pozycje_wersja", "cennik_pozycje", ["wersja"])


def downgrade() -> None:
    for t in ("cennik_pozycje", "cennik_wersje", "firma_wersje", "firma_profil"):
        op.drop_table(t)
