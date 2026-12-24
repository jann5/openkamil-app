"""historia rozmów Teams w bazie (przetrwa restart)

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-19 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Identyfikatory Teams są długie: rozmowa prywatna „a:1…” i osoba „29:1…” mają często ponad 64 znaki. PostgreSQL
# odrzuca je w kolumnach String(64); SQLite długości nie sprawdza, więc tam nic nie zmieniamy.
SZERSZE = (
    ("zdarzenia_rozmowy", "rozmowa", False),
    ("zdarzenia_rozmowy", "autor", True),
    ("prowadzone_watki", "rozmowa", False),
    ("prowadzone_watki", "zlecajacy", False),
    ("szkice", "rozmowa", True),
    ("zlecenia", "rozmowa", False),
    ("rutyny", "rozmowa", False),
)


def upgrade() -> None:
    if op.get_bind().dialect.name != "sqlite":
        for tabela, kolumna, pusta in SZERSZE:
            op.alter_column(tabela, kolumna, type_=sa.String(255), existing_type=sa.String(64), existing_nullable=pusta)
    op.create_table(
        "teams_wiadomosci",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("zespol", sa.String(64), nullable=False),
        sa.Column("rozmowa", sa.String(255), nullable=False),
        sa.Column("watek", sa.String(64), nullable=False),
        sa.Column("wiadomosc", sa.String(64), nullable=False),
        sa.Column("autor", sa.String(255), nullable=False),
        sa.Column("imie", sa.String(80), nullable=True),
        sa.Column("tekst", sa.Text(), nullable=False),
        sa.Column("pliki", sa.Text(), nullable=True),
        sa.Column("edytowana", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("usunieta", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("czas", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_teams_wiadomosci", "teams_wiadomosci", ["rozmowa", "wiadomosc"], unique=True)
    op.create_index("ix_teams_wiadomosci_czas", "teams_wiadomosci", ["rozmowa", "czas"])
    op.create_index("ix_teams_wiadomosci_autor", "teams_wiadomosci", ["zespol", "autor"])
    op.create_table(
        "teams_miejsca",
        sa.Column("rozmowa", sa.String(255), primary_key=True),
        sa.Column("zespol", sa.String(64), nullable=False),
        sa.Column("rodzaj", sa.String(16), nullable=False),
        sa.Column("nazwa", sa.String(200), nullable=True),
        sa.Column("ostatnio", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("teams_miejsca")
    op.drop_index("ix_teams_wiadomosci_autor", table_name="teams_wiadomosci")
    op.drop_index("ix_teams_wiadomosci_czas", table_name="teams_wiadomosci")
    op.drop_index("uq_teams_wiadomosci", table_name="teams_wiadomosci")
    op.drop_table("teams_wiadomosci")
    # Szerszych kolumn nie zwężamy: dłuższe identyfikatory już w nich są.
