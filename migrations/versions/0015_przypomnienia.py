"""przypomnienia jednorazowe i wyniki w aplikacji

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-17 22:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("rutyny", sa.Column("watek", sa.String(64), nullable=True))
    op.add_column("rutyny", sa.Column("przypomnienie", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "wiadomosci_aplikacji",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("watek", sa.String(64), nullable=True),
        sa.Column("rutyna_id", sa.Integer(), nullable=True),
        sa.Column("tytul", sa.String(200), nullable=True),
        sa.Column("tekst", sa.Text(), nullable=False),
        sa.Column("pliki", sa.Text(), nullable=True),
        sa.Column("szkice", sa.Text(), nullable=True),
        sa.Column("odebrana", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_wiadomosci_aplikacji_odebrana", "wiadomosci_aplikacji", ["odebrana", "id"])


def downgrade() -> None:
    op.drop_index("ix_wiadomosci_aplikacji_odebrana", table_name="wiadomosci_aplikacji")
    op.drop_table("wiadomosci_aplikacji")
    with op.batch_alter_table("rutyny") as b:
        b.drop_column("przypomnienie")
        b.drop_column("watek")
