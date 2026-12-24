"""umiejętności: pliki i skrypty przy procedurze, razem z jej wersjami

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-21 22:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for tabela in ("procedury", "procedury_wersje"):
        op.add_column(tabela, sa.Column("pliki", sa.Text(), nullable=False, server_default="{}"))
    op.create_table(
        "procedury_pliki",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True),
        sa.Column("procedura", sa.BigInteger().with_variant(sa.Integer, "sqlite"), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("dane", sa.LargeBinary(), nullable=False),
    )
    op.create_index("uq_procedury_pliki", "procedury_pliki", ["procedura", "sha256"], unique=True)


def downgrade() -> None:
    op.drop_table("procedury_pliki")
    for tabela in ("procedury_wersje", "procedury"):
        op.drop_column(tabela, "pliki")
