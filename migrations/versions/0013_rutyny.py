"""rutyny o stałej porze i powiązanie zlecenia z rutyną

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-16 19:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rutyny",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("nazwa", sa.String(120), nullable=False),
        sa.Column("wlasciciel", sa.String(160), nullable=False),
        sa.Column("kanal", sa.String(16), nullable=False),
        sa.Column("zespol", sa.String(160), nullable=False),
        sa.Column("rozmowa", sa.String(64), nullable=False),
        sa.Column("prywatna", sa.Boolean(), nullable=False),
        sa.Column("tresc", sa.Text(), nullable=False),
        sa.Column("pora", sa.Text(), nullable=False),
        sa.Column("strefa", sa.String(64), nullable=False),
        sa.Column("aktywna", sa.Boolean(), nullable=False),
        sa.Column("nastepna", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ostatnio", sa.DateTime(timezone=True), nullable=True),
        sa.Column("wynik", sa.String(16), nullable=True),
        sa.Column("bledy", sa.Integer(), nullable=False),
        sa.Column("alarm", sa.Boolean(), nullable=False),
        sa.Column("warunek", sa.Text(), nullable=True),
        sa.Column("warunek_stan", sa.Text(), nullable=True),
        sa.Column("zgoda_id", sa.Integer(), nullable=True),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rutyny_nastepna", "rutyny", ["aktywna", "nastepna"])
    op.add_column("zlecenia", sa.Column("rutyna_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("zlecenia") as b:
        b.drop_column("rutyna_id")
    op.drop_index("ix_rutyny_nastepna", table_name="rutyny")
    op.drop_table("rutyny")
