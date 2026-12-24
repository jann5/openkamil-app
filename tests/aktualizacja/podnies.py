"""Podnosi dane publicznej wersji 1797714107 kodem wersji p (22-12-p) i pracuje na nich dwa dni.

Tak wygląda komputer człowieka, który zaktualizował się do p i dopiero potem dostaje r. Uruchamia się z kodem i testami
wersji p, nie bieżącej. Odtworzenie zapisanego obrazu danych:

    git worktree add --detach /tmp/ok-p 1e05a85
    cd /tmp/ok-p && OPENKAMIL_KATALOG_DANYCH=/tmp/ok-dane/dane PYTHONPATH=/tmp/ok-p/src:/tmp/ok-p \\
        python <repo>/tests/aktualizacja/podnies.py
    python -c "import shutil; shutil.make_archive('<repo>/tests/aktualizacja/dane-p', 'zip', '/tmp/ok-dane/dane')"
"""

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

KATALOG = Path(os.environ["OPENKAMIL_KATALOG_DANYCH"])
os.environ["OPENKAMIL_BAZA_URL"] = f"sqlite:///{KATALOG / 'openkamil.db'}"
os.environ["OPENKAMIL_NARZEDZIE_PROBNE"] = "1"

from openkamil import listy, pamiec, szkice, zakres_karta  # noqa: E402
from openkamil.db.polaczenie import silnik  # noqa: E402
from tests import conftest, test_aktualizacja_danych  # noqa: E402, F401  (conftest dokłada narzędzie próbne)

G = pamiec.Gdzie("wlasciciel", "slack:T1", autor="UANIA")


def main() -> None:
    KATALOG.mkdir(parents=True, exist_ok=True)
    dane = test_aktualizacja_danych.Dane(KATALOG)
    with pytest.MonkeyPatch.context() as m:
        swiat = test_aktualizacja_danych.Swiat(dane, m)
        swiat.start()
        id_ = dane.rutyny["aplikacja"]
        swiat.do_terminu(id_)
        (karta,) = test_aktualizacja_danych._karty(id_)
        assert szkice.zatwierdz(karta, "wlasciciel", wybor=zakres_karta.CALE).ok
        swiat.start()
        swiat.do_terminu(id_)  # drugi dzień: już bez karty
        assert test_aktualizacja_danych.linie(dane) == ["dzień"] * 2
        assert test_aktualizacja_danych._karty(id_) == [karta]
        ks = listy.kolumny([{"nazwa": "Klient"}, {"nazwa": "Kto"}])
        wiersz = {"Klient": "Zielony Dom", "Kto": "Ania"}
        listy.zaloz(G, None, "Reklamacje", ks, zakres="zespol", podane=listy.z_obiektow(ks, [wiersz]))
        pamiec.zapisz_fakt(G, "Zielony Dom woli kontakt mailem")
        swiat.stop()
    silnik().dispose()
    shutil.rmtree(KATALOG / "kopie-danych", ignore_errors=True)  # kopia tej samej bazy tylko powiększa obraz
    with sqlite3.connect(dane.baza) as b:
        meta = {"rutyny": dane.rutyny, "karty": dane.karty | {"zadanie": karta}, "zlecenia": dane.zlecenia}
        meta["kiedy"] = swiat.zegar.teraz.isoformat()
        b.execute("UPDATE meta SET wartosc=? WHERE klucz='proba_aktualizacji'", (json.dumps(meta),))
        b.commit()
        b.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        b.execute("VACUUM")
    b.close()
    for p in KATALOG.glob("openkamil.db-*"):
        p.unlink()


if __name__ == "__main__":
    main()
