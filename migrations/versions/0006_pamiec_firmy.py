"""pamięć firmy: encje, powiązania, źródła i historia faktów, ustalenia, dostęp ograniczony

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16 20:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
TERAZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.batch_alter_table("pamiec") as t:
        t.add_column(sa.Column("rodzaj", sa.String(length=16), nullable=False, server_default="fakt"))
        t.add_column(sa.Column("stan", sa.String(length=16), nullable=False, server_default="aktualny"))
        t.add_column(sa.Column("temat", sa.String(length=160), nullable=True))
        t.add_column(sa.Column("zastapiony_przez", ID, nullable=True))
        t.add_column(sa.Column("kto_obiecal", sa.String(length=160), nullable=True))
        t.add_column(sa.Column("termin", TERAZ, nullable=True))
        t.add_column(sa.Column("zrobione", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_pamiec_temat", "pamiec", ["zakres", "klucz", "temat"])

    op.create_table(
        "encje",
        sa.Column("id", ID, nullable=False),
        sa.Column("zakres", sa.String(length=16), nullable=False),
        sa.Column("klucz", sa.String(length=160), nullable=False),
        sa.Column("rodzaj", sa.String(length=16), nullable=False),
        sa.Column("nazwa", sa.String(length=160), nullable=False),
        sa.Column("aliasy", sa.Text(), nullable=False),
        sa.Column("opis", sa.Text(), nullable=False),
        sa.Column("stan", sa.String(length=16), nullable=False),
        sa.Column("autor", sa.String(length=160), nullable=True),
        sa.Column("utworzono", TERAZ, nullable=False),
        sa.Column("zmieniono", TERAZ, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_encje_zakres", "encje", ["zakres", "klucz"])
    op.create_table(
        "encje_powiazania",
        sa.Column("id", ID, nullable=False),
        sa.Column("encja_a", ID, nullable=False),
        sa.Column("encja_b", ID, nullable=False),
        sa.Column("rodzaj", sa.String(length=40), nullable=False),
        sa.Column("autor", sa.String(length=160), nullable=True),
        sa.Column("utworzono", TERAZ, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_powiazania", "encje_powiazania", ["encja_a", "encja_b", "rodzaj"], unique=True)
    op.create_index("ix_encje_powiazania_encja_a", "encje_powiazania", ["encja_a"])
    op.create_index("ix_encje_powiazania_encja_b", "encje_powiazania", ["encja_b"])
    op.create_table(
        "pamiec_encje",
        sa.Column("fakt", ID, nullable=False),
        sa.Column("encja", ID, nullable=False),
        sa.PrimaryKeyConstraint("fakt", "encja"),
    )
    op.create_index("ix_pamiec_encje_encja", "pamiec_encje", ["encja"])
    op.create_table(
        "pamiec_zrodla",
        sa.Column("id", ID, nullable=False),
        sa.Column("fakt", ID, nullable=False),
        sa.Column("kanal", sa.String(length=16), nullable=True),
        sa.Column("miejsce", sa.String(length=200), nullable=True),
        sa.Column("autor", sa.String(length=160), nullable=True),
        sa.Column("opis", sa.String(length=300), nullable=True),
        sa.Column("zapisano", TERAZ, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pamiec_zrodla_fakt", "pamiec_zrodla", ["fakt"])
    op.create_table(
        "pamiec_wersje",
        sa.Column("id", ID, nullable=False),
        sa.Column("fakt", ID, nullable=False),
        sa.Column("tekst", sa.Text(), nullable=False),
        sa.Column("stan", sa.String(length=16), nullable=False),
        sa.Column("zakres", sa.String(length=16), nullable=False),
        sa.Column("klucz", sa.String(length=160), nullable=False),
        sa.Column("temat", sa.String(length=160), nullable=True),
        sa.Column("powod", sa.String(length=300), nullable=True),
        sa.Column("autor", sa.String(length=160), nullable=True),
        sa.Column("zapisano", TERAZ, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pamiec_wersje_fakt", "pamiec_wersje", ["fakt"])
    op.create_table(
        "pamiec_dostep",
        sa.Column("fakt", ID, nullable=False),
        sa.Column("osoba", sa.String(length=160), nullable=False),
        sa.PrimaryKeyConstraint("fakt", "osoba"),
    )
    op.create_index("ix_pamiec_dostep_osoba", "pamiec_dostep", ["osoba"])


def downgrade() -> None:
    for tabela in ("pamiec_dostep", "pamiec_wersje", "pamiec_zrodla", "pamiec_encje", "encje_powiazania", "encje"):
        op.drop_table(tabela)
    op.drop_index("ix_pamiec_temat", table_name="pamiec")
    with op.batch_alter_table("pamiec") as t:
        for kolumna in ("zrobione", "termin", "kto_obiecal", "zastapiony_przez", "temat", "stan", "rodzaj"):
            t.drop_column(kolumna)
