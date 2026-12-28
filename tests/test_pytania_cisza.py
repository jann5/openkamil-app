"""Nikt nie odpowiedział na pytanie Kamila: praca idzie dalej z wyborem, który łatwo zmienić, ale bez zgody z ciszy."""

from __future__ import annotations

import time

import pytest

from openkamil import narzedzia, pamiec, pytania, zgody
from openkamil.__main__ import migruj
from openkamil.kanaly import karty_tekstowe, slack, teams
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce

KTO = "slack:T1:U_WL"
WATEK = Miejsce("slack", "T1", "C1", "1.1")
DWA = pytania.sprawdz(
    [
        {"pytanie": "Jaki format raportu?", "opcje": ["PDF", "Excel"]},
        {"pytanie": "Czy usunąć stare raporty?", "opcje": ["Tak, usuń", "Nie"]},
    ]
)


@pytest.fixture
def karta(monkeypatch):
    """Karta na czacie i lista tego, z czym Kamil ruszył dalej."""
    ruszyl: list[str] = []

    def nowa(wznow=None, en=False) -> pytania.Ankieta:
        a = pytania.zapisz(DWA, KTO, pamiec.WLASCICIEL, en)
        pytania.przypisz(
            a.id,
            miejsce=WATEK,
            zadanie="zrób raport sprzedaży",
            wznow=wznow or (lambda x: ruszyl.append(pytania.polecenie_wznowienia(x))),
            odswiez=None,
        )
        return a

    yield nowa, ruszyl
    for a in pytania.czekajace_na(KTO):
        if a.budzik is not None:
            a.budzik.cancel()


def poczekaj(warunek) -> bool:
    koniec = time.monotonic() + 3
    while not warunek() and time.monotonic() < koniec:
        time.sleep(0.01)
    return warunek()


def test_po_ciszy_kamil_dokancza_raz_i_mowi_co_zalozyl(karta, monkeypatch):
    monkeypatch.setattr(pytania, "CISZA_S", 0.05)
    nowa, ruszyl = karta
    a = nowa()
    assert poczekaj(lambda: ruszyl) and a.stan == pytania.GOTOWE
    time.sleep(0.1)
    assert len(ruszyl) == 1
    assert "zrób raport sprzedaży" in ruszyl[0] and "co założyłeś" in ruszyl[0] and "Cisza nie jest zgodą" in ruszyl[0]
    assert not pytania.odpowiedz(a.id, 0, "PDF", KTO).ok  # spóźnione kliknięcie nie puszcza pracy drugi raz


def test_odpowiedz_w_pore_zatrzymuje_zegar_a_kolejne_pytanie_ma_swoj_czas(karta):
    nowa, ruszyl = karta
    a = nowa()
    pierwszy = a.budzik
    assert pierwszy.interval == 600
    assert pytania.odpowiedz(a.id, 0, "Excel", KTO).ok
    assert pierwszy.finished.is_set() and a.budzik is not pierwszy
    assert not pytania.bez_odpowiedzi(a.id, 0)  # zegar pierwszego pytania, który się spóźnił
    assert pytania.bez_odpowiedzi(a.id, 1)
    assert a.odpowiedzi == ["Excel", pytania.CISZA] and "Jaki format raportu? → Excel" in ruszyl[0]
    b = nowa()
    pytania.odpowiedz_wiadomoscia(WATEK, KTO, "PDF i nic nie usuwaj")
    assert b.budzik is None and not pytania.bez_odpowiedzi(b.id, 0)


def test_cisza_nie_jest_slowami_ani_zgoda_osoby(karta):
    migruj()
    nowa, ruszyl = karta
    a = nowa()
    pytania.bez_odpowiedzi(a.id, 0)
    polecenie = ruszyl[0]
    assert pytania.wybrane(polecenie) == () == pytania.pary(polecenie) == pytania.z_karty(polecenie)
    slowa = pytania.slowa_czlowieka(a, "zrób raport sprzedaży")
    assert slowa == "zrób raport sprzedaży"
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == "wiedza_usun")
    p = narzedzia.Praca(Gdzie(pamiec.WLASCICIEL, "slack:T1"), kto=KTO, miejsce=WATEK, slowa=(slowa,))
    strona = {"narzedzie": "delete-page", "argumenty": {"id": "1"}, "_tytul": "Stare raporty"}
    d = narzedzia._dzialanie(p, n, strona, None, False)
    assert d is None or not zgody.ocen(d).sam  # None: bez opisu działania narzędzie pyta


def test_gdy_komunikator_jeszcze_nie_dziala_pytanie_zostaje(karta):
    nowa, _ = karta

    def padnij(_a):
        raise RuntimeError("komunikator slack nie jest podłączony")

    a = nowa(wznow=padnij)
    pytania.odpowiedz(a.id, 0, "PDF", KTO)
    assert not pytania.bez_odpowiedzi(a.id, 1)
    assert a.stan == pytania.CZEKA and a.odpowiedzi == ["PDF"] and a.budzik is not None


def test_po_ponownym_uruchomieniu_zegar_idzie_dalej(karta):
    nowa, _ = karta
    for wiek, od, do in ((60, 500, 545), (3 * 3600, 115, 125)):
        a = nowa()
        a.budzik.cancel()
        a.budzik, a.utworzono = None, time.time() - wiek
        pytania._ankiety.pop(a.id)
        pytania.przywroc(a)
        assert od < a.budzik.interval < do


@pytest.mark.parametrize("en", [False, True])
def test_karta_mowi_ile_kamil_czeka_i_ze_ruszyl_sam(karta, en):
    nowa, _ = karta
    a = nowa(en=en)
    kanaly = (
        lambda: str(slack.bloki_pytan(a)) + slack.tekst_pytan(a),
        lambda: str(teams.karta_pytan(a)),
        lambda: str(karty_tekstowe.karta_pytan(a)),
    )
    for widok in kanaly:
        assert ("without an answer in 10 minutes" if en else "bez odpowiedzi w 10 minut") in widok()
    pytania.bez_odpowiedzi(a.id, 0)
    for widok in kanaly:
        assert ("carrying on" if en else "Pracuję dalej bez odpowiedzi") in widok()
        assert "mam odpowiedzi" not in widok() and "I have the answers" not in widok()
