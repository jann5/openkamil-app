"""rozmowy w oknie aplikacji w bazie (przetrwają restart i aktualizację)

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-20 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | Sequence[str] | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rozmowy_aplikacji",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("dane", sa.Text(), nullable=False),
        sa.Column("utworzono", sa.DateTime(timezone=True), nullable=False),
        sa.Column("zmieniono", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("rozmowy_aplikacji")
