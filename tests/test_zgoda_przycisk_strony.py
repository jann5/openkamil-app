"""Zgoda i prośba „pytaj” o stronę, sprawdzone na prawdziwym kliknięciu: zgoda na jedną stronę nie obejmuje przycisku,
przy którym nie widać, co albo do kogo pójdzie, a „pytaj na tej stronie” dotyczy każdego przycisku na niej."""

from __future__ import annotations

import pytest

from openkamil import narzedzia
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, WSZYSTKO, WYSYLKA
from openkamil.przegladarka import narzedzia_przegladarki as npz
from tests.test_przegladarka import Atrapa
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zakres_strony import RAPORT
from tests.test_zgoda_zapisz import _kanaly, d, praca, zapisz  # noqa: F401

STRONA = {"rodzaj": "strona", "nazwa": "firma.example", "id": "https://firma.example"}
TU = "Na firma.example wysyłaj bez pytania"
O_NIC = "O nic mnie nie pytaj"
PYTAJ_TU = "Na firma.example zawsze pytaj"
ZGODA_TU = (TU, (d(NIE_PYTAJ, TU, WYSYLKA, STRONA),))
ZGODA_NA_WSZYSTKO = (O_NIC, (d(NIE_PYTAJ, O_NIC, WSZYSTKO, wszedzie="O nic"),))
PROSBA_TU = (PYTAJ_TU, (d(PYTAJ, PYTAJ_TU, WYSYLKA, STRONA),))


@pytest.fixture(autouse=True)
def mac(zespol, poczta, monkeypatch):  # noqa: F811
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(npz.time, "sleep", lambda s: None)


def karta(monkeypatch, przycisk="Wyślij", do="", adres="https://firma.example/raport") -> bool:
    el = [dict(e) for e in RAPORT]
    el[-1]["nazwa"] = przycisk
    if do:
        el.insert(0, {"rola": "textbox", "nazwa": "Do", "pole": True, "form": 1, "wartosc": do})
    a = Atrapa(el, adres=adres)
    monkeypatch.setattr(npz, "_okno", a)
    p = praca("Zajmij się raportem")
    narzedzia.wywolaj(p, "przegladarka_odczyt", {})
    wynik, _ = narzedzia.wywolaj(p, "przegladarka_zatwierdz_klik", {"nr": len(el), "co": "wyślę raport"})
    assert bool(p.szkice) != (a.klikniete == [przycisk]), wynik
    return bool(p.szkice)


@pytest.mark.parametrize(
    ("decyzje", "krok", "pyta"),
    [
        ((ZGODA_TU,), {}, False),
        ((ZGODA_TU,), {"adres": "https://sklep.example/raport"}, True),
        ((ZGODA_TU,), {"przycisk": "Dalej"}, True),
        ((ZGODA_TU,), {"do": "obcy@gdzies.example"}, True),
        ((ZGODA_TU,), {"do": "Zenek"}, True),
        ((ZGODA_TU,), {"przycisk": "Zapłać 120 zł"}, True),
        ((ZGODA_NA_WSZYSTKO,), {}, False),
        ((ZGODA_NA_WSZYSTKO, PROSBA_TU), {}, True),
        ((ZGODA_NA_WSZYSTKO, PROSBA_TU), {"przycisk": "Dalej"}, True),
        ((ZGODA_NA_WSZYSTKO, PROSBA_TU), {"przycisk": "Usuń konto na zawsze"}, True),
        ((ZGODA_NA_WSZYSTKO, PROSBA_TU), {"adres": "https://sklep.example/raport"}, False),
        ((PROSBA_TU, ZGODA_TU), {}, False),
    ],
)
def test_przycisk_na_stronie(monkeypatch, decyzje, krok, pyta):
    for slowa, lista in decyzje:
        zapisz(praca(slowa), *lista)
    assert karta(monkeypatch, **krok) is pyta
