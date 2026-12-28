"""Silnik i sesje. Na serwerze zespołu PostgreSQL; lokalnie i w szybkich testach SQLite w trybie WAL."""

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from openkamil.config import ustawienia


def _tryb_wal(kursor, cierpliwosc: float = 30) -> None:  # noqa: ANN001
    """Zmianę trybu nowej bazy przy kilku połączeniach naraz SQLite odrzuca od razu, bez czekania z `timeout`."""
    koniec = time.monotonic() + cierpliwosc
    while True:
        try:
            kursor.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as e:
            if getattr(e, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY or time.monotonic() > koniec:
                raise
            time.sleep(0.02)


def nowy_silnik(url: str) -> Engine:
    if url.startswith("sqlite"):
        silnik = create_engine(url, connect_args={"timeout": 30})

        @event.listens_for(silnik, "connect")
        def _pragmy(polaczenie, _rekord):  # noqa: ANN001
            kursor = polaczenie.cursor()
            _tryb_wal(kursor)
            kursor.execute("PRAGMA foreign_keys=ON")
            kursor.execute("PRAGMA busy_timeout=30000")
            kursor.close()

        return silnik
    return create_engine(url, pool_pre_ping=True)


@lru_cache
def silnik() -> Engine:
    u = ustawienia()
    u.katalog_danych.mkdir(parents=True, exist_ok=True)
    return nowy_silnik(u.url_bazy)


@contextmanager
def sesja() -> Iterator[Session]:
    with sessionmaker(silnik(), expire_on_commit=False).begin() as s:
        yield s
