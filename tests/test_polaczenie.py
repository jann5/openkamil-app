"""Pierwsze otwarcie bazy z kilku wątków naraz: każdy ma dostać połączenie, a nie „database is locked”."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import text

from openkamil.db.polaczenie import _tryb_wal, nowy_silnik


def test_kilka_polaczen_naraz_z_nowa_baza(tmp_path):
    for i in range(60):
        razem = Barrier(4)
        url = f"sqlite:///{tmp_path / f'{i}.db'}"

        def otworz(_n, razem=razem, url=url):
            silnik = nowy_silnik(url)
            razem.wait()
            try:
                with silnik.connect() as p:
                    return p.execute(text("PRAGMA journal_mode")).scalar()
            finally:
                silnik.dispose()

        with ThreadPoolExecutor(4) as watki:
            assert set(watki.map(otworz, range(4))) == {"wal"}


def test_stale_zajeta_baza_konczy_sie_bledem_a_nie_czekaniem_bez_konca(tmp_path):
    plik = tmp_path / "a.db"
    with sqlite3.connect(plik) as inny:
        inny.execute("CREATE TABLE a (x)")
        inny.commit()
        inny.execute("BEGIN EXCLUSIVE")
        ja = sqlite3.connect(plik, timeout=0)
        with pytest.raises(sqlite3.OperationalError):
            _tryb_wal(ja.cursor(), cierpliwosc=0.1)
        ja.close()
