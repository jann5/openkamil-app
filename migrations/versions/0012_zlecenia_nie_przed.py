"""zlecenie czeka na odnowienie limitu konta AI (nie rusza przed tą chwilą)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-16 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("zlecenia", sa.Column("nie_przed", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("zlecenia") as b:
        b.drop_column("nie_przed")
