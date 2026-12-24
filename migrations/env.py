"""Alembic: adres bazy z ustawień OpenKamil (albo z alembic.ini nadpisanego w kodzie)."""

from alembic import context
from sqlalchemy import Engine, String, event

from openkamil.config import ustawienia
from openkamil.db.modele import Baza
from openkamil.db.polaczenie import nowy_silnik

config = context.config
target_metadata = Baza.metadata


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or ustawienia().url_bazy


def _porownaj_typ(kontekst, _kolumna_w_bazie, _kolumna_w_modelu, typ_w_bazie, typ_w_modelu):  # noqa: ANN001
    """`alembic check`: na SQLite sama długość tekstu (VARCHAR(64) a String(255)) nie jest rozjazdem, bo SQLite jej nie
    pilnuje. Migracja 0016 poszerza takie kolumny tylko na PostgreSQL i MariaDB. Inne różnice typów porównuje Alembic."""
    if kontekst.dialect.name == "sqlite" and isinstance(typ_w_bazie, String) and isinstance(typ_w_modelu, String):
        return False
    return None


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def _transakcje_sqlite(silnik: Engine) -> None:
    """Sterownik sqlite3 zatwierdza CREATE/ALTER od razu, poza transakcją. Gdy proces zginie w połowie migracji (np.
    człowiek zamknie aplikację przy pierwszym starcie), zostaje baza z częścią tabel bez wpisu wersji i każdy kolejny
    start kończy się błędem „table … already exists”. Tu migracja idzie w jednej transakcji: w całości albo wcale.
    BEGIN IMMEDIATE ustawia też w kolejce dwa procesy, które migrują naraz."""
    if silnik.dialect.name != "sqlite":
        return

    @event.listens_for(silnik, "connect")
    def _bez_autozatwierdzania(polaczenie, _rekord):  # noqa: ANN001
        polaczenie.isolation_level = None

    @event.listens_for(silnik, "begin")
    def _poczatek(polaczenie):  # noqa: ANN001
        polaczenie.exec_driver_sql("BEGIN IMMEDIATE")


def run_migrations_online() -> None:
    silnik = nowy_silnik(_url())
    _transakcje_sqlite(silnik)
    try:
        with silnik.connect() as polaczenie:
            # render_as_batch: SQLite nie umie ALTER TABLE wprost.
            context.configure(
                connection=polaczenie,
                target_metadata=target_metadata,
                render_as_batch=True,
                compare_type=_porownaj_typ,
                # Alembic sam nie obejmuje DDL na SQLite transakcją (patrz _transakcje_sqlite).
                transactional_ddl=silnik.dialect.name == "sqlite" or None,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        silnik.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
