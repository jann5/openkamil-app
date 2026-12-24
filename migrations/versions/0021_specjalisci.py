"""specjaliści „Zespołu Kamilów”, zmiany do cofnięcia i to, kto prowadzi wątek

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-22 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | Sequence[str] | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _numer() -> sa.types.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer, "sqlite")


def upgrade() -> None:
    op.create_table(
        "specjalisci",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("zakres", sa.String(16), nullable=False),
        sa.Column("klucz", sa.String(400), nullable=False),
        sa.Column("nazwa", sa.String(40), nullable=False),
        sa.Column("rola", sa.String(200), nullable=False),
        sa.Column("instrukcja", sa.Text(), nullable=False),
        sa.Column("umiejetnosci", sa.Text(), nullable=False),
        sa.Column("wiedza", sa.Text(), nullable=False),
        sa.Column("aplikacje", sa.Text()),
        sa.Column("autor", sa.String(160)),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("zmieniono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("usuniety", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_specjalisci_zakres", "specjalisci", ["zakres", "klucz"])
    op.create_table(
        "specjalisci_zmiany",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("specjalista", _numer(), nullable=False),
        sa.Column("autor", sa.String(160)),
        sa.Column("kiedy", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opis", sa.String(300), nullable=False),
        sa.Column("przed", sa.Text(), nullable=False),
    )
    op.create_index("ix_specjalisci_zmiany_specjalista", "specjalisci_zmiany", ["specjalista"])
    op.create_table(
        "specjalisci_watki",
        sa.Column("id", _numer(), primary_key=True),
        sa.Column("klucz", sa.String(400), nullable=False),
        sa.Column("specjalista", _numer(), nullable=False),
        sa.Column("kiedy", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_specjalisci_watki", "specjalisci_watki", ["klucz"], unique=True)


def downgrade() -> None:
    op.drop_table("specjalisci_watki")
    op.drop_table("specjalisci_zmiany")
    op.drop_table("specjalisci")
