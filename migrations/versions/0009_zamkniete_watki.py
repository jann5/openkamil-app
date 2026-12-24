"""wątek w zamkniętej rozmowie (kanał prywatny, rozmowa kilku osób): wiedza z niego tylko dla tych osób

Revision ID: 0009
Revises: 0006 (numer 0009, bo 0007 i 0008 zajmują zlecenia w osobnym PR)
Create Date: 2026-12-16 23:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("prowadzone_watki") as t:
        t.add_column(sa.Column("zamkniety", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("prowadzone_watki") as t:
        t.drop_column("zamkniety")
