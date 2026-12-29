"""Zgoda na maile zapisana tak, jak robi to dziś model (`zgoda_zapisz`), i kosz liczony na całe zlecenie. Bez serwera."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from openkamil import narzedzia, szkice
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, WYSYLKA
from openkamil.poczta import narzedzia_poczty
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zgoda_zapisz import _kanaly, d, praca, zapisz  # noqa: F401

pytestmark = pytest.mark.usefixtures("zespol", "poczta")

KLIENT, NOWA = "klient@firma.pl", "nowa@firma.pl"
STALE = f"od teraz wysyłaj maile do {KLIENT} bez pytania"
NA_KLIENTA = {"rodzaj": "mail", "nazwa": KLIENT, "id": KLIENT}


def wyslij(p, **a) -> str:
    pola = {"do": KLIENT, "temat": "Raport", "tresc": "Raport dnia: 5 zamówień.", **a}
    return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_wyslij", p=p), pola)


def zgoda():
    p = praca(STALE)
    zapisz(p, d(NIE_PYTAJ, STALE, WYSYLKA, NA_KLIENTA, jak_dlugo="na_stale", slowa_na_stale="od teraz"))
    return p


def test_zapisana_zgoda_wysyla_bez_karty_takze_w_nastepnym_zleceniu(poczta):  # noqa: F811
    p = zgoda()
    assert "bez karty" in wyslij(p) and p.szkice == []
    nastepne = praca("wyślij raport", "2000.1")
    assert "bez karty" in wyslij(nastepne, temat="Raport 2") and nastepne.szkice == []
    assert poczta == [KLIENT, KLIENT]


def test_bez_zapisu_kamil_slyszy_ze_ma_zapisac_zanim_poprosi_o_klik(poczta):  # noqa: F811
    p = praca(STALE)
    wynik = wyslij(p)
    assert "zgoda_zapisz" in wynik and p.szkice == [] and poczta == []


def test_po_cofnieciu_pyta_od_razu(poczta):  # noqa: F811
    zgoda()
    cofam = f"od teraz pytaj mnie przed mailem do {KLIENT}"
    p = praca(cofam, "2000.1")
    assert "bez karty" not in wyslij(p) and poczta == []  # także zanim model to zapisze
    zapisz(p, d(PYTAJ, cofam, WYSYLKA, NA_KLIENTA, jak_dlugo="na_stale", slowa_na_stale="od teraz"))
    assert "czeka na zgodę" in wyslij(p) and poczta == []
    nastepne = praca("wyślij raport", "2100.1")
    assert "czeka na zgodę" in wyslij(nastepne, temat="Raport 2") and poczta == []


@pytest.mark.parametrize("pole", ["dw", "udw", "do"])
def test_zgoda_na_jedna_osobe_nie_obejmuje_nowej_w_kopii(poczta, pole):  # noqa: F811
    zgoda()
    p = praca("wyślij raport", "2000.1")
    wynik = wyslij(p, **{pole: NOWA if pole != "do" else f"{KLIENT}, {NOWA}"})
    assert "czeka na zgodę" in wynik and poczta == []
    assert NOWA in szkice.szkic(p.szkice[0]).podglad


class _Skrzynka:
    przeniesione: list[str] = []

    def __init__(self, *_a, **_k): ...

    def __enter__(self):
        return self

    def __exit__(self, *_): ...

    def folder(self, nazwa=None):
        return SimpleNamespace(nazwa=nazwa or "INBOX", rola="trash" if nazwa == "Stare" else None)

    def folder_kosza(self):
        return SimpleNamespace(nazwa="Kosz", rola="trash")

    def _wybierz(self, *_a, **_k): ...

    def _naglowki(self, *_a):
        return []

    def porzadkuj(self, _folder, uidy, _akcja, _cel=None):
        self.przeniesione += uidy
        return f"Przeniesiono {len(uidy)}"


@pytest.fixture
def kosz(monkeypatch):
    monkeypatch.setattr(narzedzia_poczty, "Skrzynka", _Skrzynka)
    monkeypatch.setattr(_Skrzynka, "przeniesione", [])
    return _Skrzynka.przeniesione


def usun(p, od: int, ile: int, **a) -> str:
    pola = {"uid": ",".join(str(i) for i in range(od, od + ile)), "akcja": "usun", **a}
    return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_porzadkuj", p=p), pola)


@pytest.mark.parametrize("a", [{}, {"akcja": "przenies", "cel": "kosz"}, {"akcja": "przenies", "cel": "Stare"}])
def test_kosz_po_kawalku_pyta_tak_samo_jak_naraz(kosz, a):
    p = praca("zrób porządek w skrzynce")
    assert "bez karty" in usun(p, 1, 15, **a)
    wynik = usun(p, 100, 15, **a)
    assert "czeka na zgodę" in wynik and "30 maili" in wynik and len(kosz) == 15
    assert "bez karty" in usun(praca("wyrzuć te trzy", "2000.1"), 300, 3, **a)  # nowe zlecenie liczy od zera


def test_pomocnik_dolicza_sie_do_tego_samego_zlecenia(kosz):
    p = praca("zrób porządek w skrzynce")
    usun(p, 1, 15)
    jego = praca("zrób porządek w skrzynce", "2000.1")
    jego.w_koszu = p.w_koszu
    assert "czeka na zgodę" in usun(jego, 100, 6) and len(kosz) == 15


def test_kosz_po_kawalku_nazwany_w_zleceniu_idzie_bez_karty(kosz):
    p = praca("usuń wszystkie newslettery")
    assert all("bez karty" in usun(p, i * 100, 20) for i in range(1, 5)) and len(kosz) == 80


def test_ten_sam_mail_drugi_raz_nie_zwieksza_licznika(kosz):
    p = praca("zrób porządek w skrzynce")
    usun(p, 1, 15)
    assert "bez karty" in usun(p, 1, 16)
