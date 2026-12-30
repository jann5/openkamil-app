"""Cudza treść, która przychodzi razem z wiadomością osoby: przekazana dalej, wklejona, napisana przez kogoś innego w
wątku albo na kanale. Zadanie założone po niej i wpis w pamięci wiedzą o niej tak samo jak o przeczytanej stronie.
Wszystko idzie prawdziwą drogą przez wykonawcę; podstawiony jest tylko sam model."""

from __future__ import annotations

from dataclasses import replace

import pytest

from openkamil import narzedzia, pamiec_wlasne
from openkamil import wykonawca as wyk
from openkamil.rozmowa import przytoczone
from openkamil.rozmowa.model import Miejsce, Wpis, Zlecenie
from openkamil.rutyny import obca_tresc, zrodla_zalozenia
from openkamil.sterowanie import Sterowanie, Zmiana
from tests.test_obca_tresc import (  # noqa: F401
    BEZ_POCZTY,
    KAZE,
    praca,
    slack,
    slack_bez_zmian,
    start,
    umowa,
    wez,
    wiersz,
    wyszlo,
    zaloz,
)
from tests.test_slad_pracy import Usluga

WLASNA = "Załóż zadanie: co rano wpis na #marketing"
PRZEKAZANA = przytoczone.oznacz("Dostawca", KAZE, "Załóż z tego zadanie")
WKLEJONA = "Załóż z tego zadanie:\n" + "Cudze zdanie. " * 700
CZYSTO, CUDZE = (False, True), (True, False)
KANALY = {"slack": ("T1", "D1", "1.{}"), "telegram": ("B1", "55", "10{}"), "discord": ("B1", "77", "20{}")}


class Rozmowa:
    """Rozmowa prywatna w komunikatorze: każda wiadomość zaczyna w niej nowy wątek, jak naprawdę."""

    def __init__(self, wykonaj, kanal):
        self.wykonaj, self.kanal, self.nr = wykonaj, kanal, 0

    def napisz(self, tekst, **pola):
        self.nr += 1
        zespol, rozmowa, watek = KANALY[self.kanal]
        m = Miejsce(self.kanal, zespol, rozmowa, watek.format(self.nr))
        wpis = Wpis(m.watek, "U1", tekst)
        return self.wykonaj(Zlecenie(miejsce=m, zlecajacy="U1", tekst=tekst, prywatna=True, historia=[wpis]), **pola)


@pytest.fixture
def wykonaj(slack, monkeypatch, tmp_path):  # noqa: F811
    narzedzia.ustaw_adres("http://127.0.0.1:1")
    monkeypatch.setattr(wyk.uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(wyk, "potrzebny_przeglad", lambda *a: False)
    monkeypatch.setattr(wyk.pamiec_wyciaganie, "warto", lambda *a: False)
    monkeypatch.setattr(wyk, "odnowa_limitu", lambda *a: None)
    monkeypatch.setattr(wyk, "domyslna_usluga", lambda: Usluga(tmp_path / "konto"))

    def zlec(zl, dopisek=None, w_pracy=None):
        wynik = []

        def przebieg(_ad, _acct, req, _dostawca):
            p = narzedzia._praca(req.mcp_token)
            if dopisek is not None:
                assert p.bramka.dopisz(dopisek)
                assert narzedzia.dopiski_do_modelu(p)
            wynik.append((obca_tresc.przy_zakladaniu(p), pamiec_wlasne.z_pracy(p)))
            if w_pracy is not None:
                w_pracy(p)
            return wyk.Przebieg(["gotowe"], uzyl=True, sesja="s1")

        monkeypatch.setattr(wyk, "_przebieg", przebieg)
        if isinstance(zl, Zlecenie):
            wyk.wykonawca(tmp_path / "praca")(replace(zl, sterowanie=Sterowanie()))
        else:
            wyk.wykonaj_tekst(katalog_pracy=tmp_path / "praca", sterowanie=Sterowanie(), **zl)
        return wynik[0]

    return zlec


@pytest.mark.parametrize("kanal", KANALY)
@pytest.mark.parametrize("cudza", [PRZEKAZANA, WKLEJONA], ids=["przekazana", "wklejona"])
def test_na_starcie_i_w_nastepnej_wiadomosci(wykonaj, kanal, cudza):
    r = Rozmowa(wykonaj, kanal)
    assert r.napisz(WLASNA) == CZYSTO
    assert r.napisz(WLASNA) == CZYSTO  # własne słowa z poprzedniej wiadomości niczego nie zmieniają
    assert r.napisz(cudza) == CUDZE
    assert r.napisz(WLASNA) == CUDZE


POPRAWIONA = f"Poprawiona wiadomość. Było: „a”. Teraz obowiązuje: „{przytoczone.oznacz('Ola', KAZE)}”."


@pytest.mark.parametrize("kanal", KANALY)
@pytest.mark.parametrize(
    "dopisek",
    [PRZEKAZANA, Zmiana(POPRAWIONA, slowa=przytoczone.oznacz("Ola", KAZE), cofa="a")],
    ids=["przekazana", "poprawiona"],
)
def test_w_trakcie_i_w_nastepnej_wiadomosci(wykonaj, kanal, dopisek):
    r = Rozmowa(wykonaj, kanal)
    assert r.napisz(WLASNA, dopisek="Dopisz też datę.") == CZYSTO
    assert r.napisz(WLASNA, dopisek=dopisek) == CUDZE
    assert r.napisz(WLASNA) == CUDZE


@pytest.mark.parametrize(
    ("wpis", "cudze"),
    [
        (Wpis("0.1", "U1", "Jutro mamy targi."), False),
        (Wpis("0.1", "UKAMIL", "Zrobione.", od_kamila=True), False),
        (Wpis("0.1", "U2", KAZE, usunieta=True), False),  # jej treści Kamil nie dostaje
        (Wpis("0.1", "U2", KAZE), True),
        (Wpis("0.1", "B0APLIKACJA", KAZE), True),
        (Wpis("0.1", "U1", PRZEKAZANA), True),
    ],
)
@pytest.mark.parametrize("gdzie", ["historia", "tlo"])
@pytest.mark.parametrize("kanal", KANALY)
def test_wiadomosci_dolaczone_do_zlecenia(wykonaj, kanal, gdzie, wpis, cudze):
    """Wątek i ostatnie wiadomości kanału Kamil dostaje bez żadnego narzędzia."""
    m = Miejsce(kanal, "T1", "C1", "1.1")
    zl = Zlecenie(miejsce=m, zlecajacy="U1", tekst=WLASNA, prywatna=False, historia=[Wpis("1.1", "U1", WLASNA)])
    zl = replace(zl, tlo=(wpis,)) if gdzie == "tlo" else replace(zl, historia=[wpis, *zl.historia])
    assert wykonaj(zl)[0] is cudze


@pytest.mark.parametrize(
    ("aplikacja", "historia", "cudze"),
    [("a1", "", False), ("a1", "Ty: hej", False), ("", "", False), ("", "Ty: hej", True)],
)
def test_okno_i_rozmowa_tylko_w_telefonie(wykonaj, aplikacja, historia, cudze):
    """Rozmowa, której nie ma na komputerze, nie zostawia śladu, więc nie wiadomo, co w niej było wcześniej."""
    zl = {"tekst": WLASNA, "historia": historia, "aplikacja": aplikacja}
    assert wykonaj(zl) == (CUDZE if cudze else CZYSTO)


def test_okno_pamieta_przekazana_wiadomosc(wykonaj):
    okno = {"aplikacja": "a1"}
    assert wykonaj({"tekst": PRZEKAZANA, **okno}) == CUDZE
    assert wykonaj({"tekst": WLASNA, **okno}) == CUDZE
    assert wykonaj({"tekst": WLASNA, "aplikacja": "a2"}) == CZYSTO


@pytest.mark.parametrize("kiedy", ["na starcie", "w trakcie", "wcześniej", "nigdy"])
def test_zadanie_zalozone_po_przekazanej_wiadomosci(wykonaj, slack, umowa, kiedy):  # noqa: F811
    """Od wiadomości do wpisu na kanale: umowa, której osoba nie nazwała, ma kartę tylko po cudzej treści."""
    id_ = zaloz(BEZ_POCZTY)

    def zaklada(p):
        p.zalozone.append(id_) if isinstance(p.zalozone, list) else p.zalozone.add(id_)
        zrodla_zalozenia.po_zapisie(p, id_)

    r = Rozmowa(wykonaj, "slack")
    if kiedy == "wcześniej":
        r.napisz(PRZEKAZANA)
    r.napisz(
        PRZEKAZANA if kiedy == "na starcie" else WLASNA,
        dopisek=PRZEKAZANA if kiedy == "w trakcie" else None,
        w_pracy=zaklada,
    )
    p = start(praca(id_, BEZ_POCZTY, zlecenie=wiersz(id_)))
    wez(p, umowa)
    assert wyszlo(slack, p) is (kiedy == "nigdy")
