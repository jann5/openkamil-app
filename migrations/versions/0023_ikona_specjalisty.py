"""specjaliści: ikona przy wiadomości

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-22 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("specjalisci", sa.Column("ikona", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("specjalisci", "ikona")
