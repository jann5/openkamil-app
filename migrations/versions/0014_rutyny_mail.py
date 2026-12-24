"""rutyny: wynik mailem (adresy odbiorców)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-16 23:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("rutyny", sa.Column("mail", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("rutyny") as b:
        b.drop_column("mail")
