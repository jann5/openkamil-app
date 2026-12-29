"""Zapis przeczytanych źródeł i historia pracy: oba znikają po „Usuń moje dane” i oba starzeją się w porządkach."""

import time
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import historia_pracy, przechowywanie, przeczytane
from tests.test_dane_osoby import api, baza  # noqa: F401


def _pliki() -> set:
    return {f for m in (przeczytane, historia_pracy) for f in m._sciezka().parent.glob(f"{m._sciezka().name}*")}


def _wpisy() -> tuple[int, int]:
    return tuple(
        m._db().execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608
        for m, t in ((przeczytane, "zrodla"), (historia_pracy, "biegi"))
    )


@pytest.fixture
def zapisy(baza):  # noqa: F811
    t = time.time()
    przeczytane._db().execute(
        "INSERT INTO zrodla (rozmowa, watek, zrodlo, ostatnio) VALUES (x'01', 'w', x'02', ?)", (t,)
    )
    historia_pracy._db().execute("INSERT INTO biegi (rutyna, kiedy) VALUES (1, ?)", (t,))
    assert _wpisy() == (1, 1) and len(_pliki()) >= 2


def test_usun_moje_dane_usuwa_oba_zapisy(zapisy, api):  # noqa: F811
    assert api.post("/ai/dane/usun-moje", json={"potwierdzam": True}).status_code == 200
    assert not _pliki()


def test_porzadki_usuwaja_stare_wpisy_z_obu(zapisy):
    przechowywanie.porzadki(datetime.now(UTC) + timedelta(days=5), przenies=lambda m: True)
    assert _wpisy() == (1, 1)
    przechowywanie.porzadki(datetime.now(UTC) + timedelta(days=400), przenies=lambda m: True)
    assert _wpisy() == (0, 0)
