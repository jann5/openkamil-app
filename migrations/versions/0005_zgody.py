"""zgody stałe, dziennik działań bez pytania, własne adresy osób

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "zgody",
        sa.Column("id", ID, nullable=False),
        sa.Column("kto", sa.String(length=160), nullable=False),
        sa.Column("zespol", sa.String(length=160), nullable=True),
        sa.Column("rodzaj", sa.String(length=40), nullable=False),
        sa.Column("odbiorcy", sa.Text(), nullable=False),
        sa.Column("rutyna", sa.String(length=80), nullable=True),
        sa.Column("klasy", sa.Text(), nullable=False),
        sa.Column("opis", sa.String(length=300), nullable=False),
        sa.Column("zrodlo", sa.String(length=16), nullable=False),
        sa.Column("cytat", sa.Text(), nullable=True),
        sa.Column("udzielil", sa.String(length=160), nullable=False),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("wazna_do", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cofnieto", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cofnal", sa.String(length=160), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_zgody_kto", "zgody", ["kto"])
    op.create_table(
        "dziennik_bez_pytania",
        sa.Column("id", ID, nullable=False),
        sa.Column("kto", sa.String(length=160), nullable=False),
        sa.Column("rodzaj", sa.String(length=40), nullable=False),
        sa.Column("odbiorcy", sa.Text(), nullable=False),
        sa.Column("tytul", sa.String(length=200), nullable=False),
        sa.Column("powod", sa.String(length=300), nullable=False),
        sa.Column("zgoda", ID, nullable=True),
        sa.Column("szkic", ID, nullable=True),
        sa.Column("narzedzie", sa.String(length=80), nullable=True),
        sa.Column("rutyna", sa.String(length=80), nullable=True),
        sa.Column("wynik", sa.Text(), nullable=True),
        sa.Column("kiedy", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dziennik_bez_pytania_kto_kiedy", "dziennik_bez_pytania", ["kto", "kiedy"])
    op.create_table(
        "wlasne_adresy",
        sa.Column("kto", sa.String(length=160), nullable=False),
        sa.Column("adres", sa.String(length=320), nullable=False),
        sa.Column("zrodlo", sa.String(length=40), nullable=False),
        sa.Column("dodano", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("kto", "adres"),
    )


def downgrade() -> None:
    op.drop_table("wlasne_adresy")
    op.drop_index("ix_dziennik_bez_pytania_kto_kiedy", table_name="dziennik_bez_pytania")
    op.drop_table("dziennik_bez_pytania")
    op.drop_index("ix_zgody_kto", table_name="zgody")
    op.drop_table("zgody")
