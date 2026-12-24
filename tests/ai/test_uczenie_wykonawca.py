"""Uczenie w prawdziwym przebiegu zlecenia (atrapa CLI): uwaga zwykłymi słowami dokłada instrukcję nauki, przegląd
rusza, gdy Kamil lekcji nie zapisał, a lekcja z poniedziałku trafia do czwartkowego zlecenia w nowym wątku."""

import json
import time

import pytest
from test_wykonawca import srodowisko, zaloguj  # noqa: F401

from openkamil import narzedzia, pamiec, uczenie
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.wykonawca import wykonaj_tekst

MARTA = Gdzie("slack:T1:UMARTA", "slack:T1", autor="Marta")
TOMEK = Gdzie("slack:T1:UTOMEK", "slack:T1", autor="Tomek")
POPRZEDNIO = "Marta: napisz maila do Piekarni Złoty Kłos\nKamil: Gotowe, wysłałem szkic na biuro@zloty-klos.example"


@pytest.fixture
def kamil(srodowisko, monkeypatch):  # noqa: F811
    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    przeglady = []
    monkeypatch.setattr(w, "_przeglad", lambda *a, **k: przeglady.append((a, k)))
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    return u, d, przeglady


def _prompt(zrzut):
    return json.loads(zrzut.read_text())["prompt"]


def test_uwaga_po_pracy_kamila_dostaje_instrukcje_nauki(kamil):
    u, d, przeglady = kamil
    zrzut = d / "zrzut.json"
    tekst = f"znowu pomyliłeś adres DUMPENV:{zrzut}"
    wykonaj_tekst(tekst, POPRZEDNIO, usluga=u, katalog_pracy=d, gdzie=MARTA, slowa=(tekst,))
    p = _prompt(zrzut)
    assert "pamiec_lekcja" in p and "powtórzył" in p and "Zapamiętałem" in p
    # Kamil (atrapa) nie zapisał lekcji: rusza przegląd w tle z historią rozmowy.
    for _ in range(50):
        if przeglady:
            break
        time.sleep(0.05)
    assert len(przeglady) == 1
    assert "biuro@zloty-klos.example" in przeglady[0][1]["historia"] and przeglady[0][1]["slowa"] == (tekst,)


@pytest.mark.parametrize("co", ["plik", "przekazana", "nic"])
def test_material_w_wiadomosci_jest_oznaczony(kamil, monkeypatch, co):
    from openkamil.rozmowa import przytoczone

    u, d, _ = kamil
    prace = []
    otworz = narzedzia.otworz
    monkeypatch.setattr(narzedzia, "otworz", lambda *a, **k: (r := otworz(*a, **k), prace.append(r[1]))[0])
    zalaczniki = d / "wejscie"
    zalaczniki.mkdir()
    if co == "plik":
        (zalaczniki / "notatki.txt").write_text("Demo płaci 180 zł")
    tekst = przytoczone.oznacz("Marek", "Demo płaci 180 zł", "zobacz") if co == "przekazana" else "zobacz"
    wykonaj_tekst(tekst, usluga=u, katalog_pracy=d, slowa=("zobacz",), zalaczniki=zalaczniki)
    assert prace[0].material is (co != "nic")


def test_osobie_piszacej_po_angielsku_kamil_ma_pisac_po_angielsku(kamil):
    """Zlecenie po kliknięciu karty ma polskie słowa programu; o języku decydują własne słowa osoby."""
    from openkamil import wykonawca as w

    u, d, _ = kamil
    zrzut = d / "zrzut.json"
    z_programu = f"Zmień godzinę zadania. DUMPENV:{zrzut}"
    wykonaj_tekst(z_programu, usluga=u, katalog_pracy=d, gdzie=MARTA, slowa=("Please move it to 7 pm every day",))
    assert w.PO_ANGIELSKU in _prompt(zrzut)
    wykonaj_tekst(z_programu, usluga=u, katalog_pracy=d, gdzie=MARTA, slowa=("Przesuń to na 19 codziennie",))
    assert w.PO_ANGIELSKU not in _prompt(zrzut)


def test_bez_wczesniejszej_pracy_i_przy_zwyklym_zleceniu_nie_ma_instrukcji(kamil):
    u, d, przeglady = kamil
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"to nie tak DUMPENV:{zrzut}", usluga=u, katalog_pracy=d, gdzie=MARTA)
    assert "pamiec_lekcja" not in _prompt(zrzut).split("</kamil_kontekst>")[-1]
    wykonaj_tekst(f"napisz ofertę DUMPENV:{zrzut}", POPRZEDNIO, usluga=u, katalog_pracy=d, gdzie=MARTA)
    assert "[OpenKamil:" not in _prompt(zrzut)
    time.sleep(0.2)
    assert all(not k["historia"] for _, k in przeglady)  # najwyżej zwykły przegląd pamięci, bez nauki z rozmowy


def test_poniedzialek_uwaga_czwartek_ten_sam_blad_sie_nie_powtarza(kamil):
    """Poniedziałek: lekcja zapisana po uwadze Marty (tak, jak zrobi to narzędzie pamiec_lekcja). Czwartek: Tomek,
    nowy wątek bez historii, podobne zlecenie: lekcja jest w kontekście, który dostaje model."""
    u, d, _ = kamil
    uczenie.zapisz_lekcje(
        MARTA,
        "pisz na ewa@zloty-klos.example, nie na biuro@zloty-klos.example",
        kiedy="maile do Piekarni Złoty Kłos",
        blad="znowu pomyliłeś adres",
        zakres="zespol",
    )
    pamiec.zapisz_fakt(MARTA, "Termin płatności dla Piekarni to 14 dni")
    zrzut = d / "zrzut.json"
    wykonaj_tekst(
        f"Napisz maila do Piekarni Złoty Kłos z fakturą DUMPENV:{zrzut}", usluga=u, katalog_pracy=d, gdzie=TOMEK
    )
    p = _prompt(zrzut)
    assert "Lekcje z wcześniejszych uwag" in p and "ewa@zloty-klos.example, nie na biuro@" in p


def test_popraw_na_karcie_i_trzecie_podobne_zlecenie_w_prompcie(kamil):
    from types import SimpleNamespace

    from openkamil import zgoda
    from openkamil.db import sesja
    from openkamil.rozmowa import Miejsce
    from openkamil.rozmowa.dziennik import dopisz
    from openkamil.rozmowa.model import Rodzaj, Zdarzenie

    u, d, _ = kamil
    zrzut = d / "zrzut.json"
    sz = SimpleNamespace(tytul="Mail do Piekarni", narzedzie="gmail_wyslij", podglad="Do: biuro@zloty-klos.example")
    tekst = zgoda.polecenie_poprawki(sz, "zły adres, ma być ewa@zloty-klos.example") + f"\nDUMPENV:{zrzut}"
    wykonaj_tekst(tekst, usluga=u, katalog_pracy=d, gdzie=MARTA, slowa=(tekst,))
    assert "pamiec_lekcja" in _prompt(zrzut).split("</kamil_kontekst>")[-1]

    prosba = "Zrób tygodniowy raport sprzedaży dla zarządu z podziałem na klientów"
    with sesja() as s:
        for watek in ("10.1", "11.1", "12.1"):
            z = Zdarzenie("slack", "T1", "C1", watek, Rodzaj.WIADOMOSC, watek, autor="UMARTA", tekst=prosba)
            dopisz(s, z, watek)
    m = Miejsce("slack", "T1", "C1", "12.1")
    tlo = f"Wcześniej: DUMPENV:{zrzut}"  # atrapa szuka znacznika w całej wiadomości; w tle nie psuje porównania
    wykonaj_tekst(prosba, "", "UMARTA", usluga=u, katalog_pracy=d, gdzie=MARTA, miejsce=m, tlo=tlo)
    assert "trzeci raz" in _prompt(zrzut)


def test_prosba_w_stalym_rytmie_dostaje_karte_stalego_zadania(kamil):
    from datetime import timedelta

    from openkamil import rutyny
    from openkamil.db import sesja
    from openkamil.db.modele import RozmowaAplikacji

    u, d, _ = kamil
    zrzut = d / "zrzut.json"
    prosba = "zrób raport sprzedaży dla zarządu z podziałem na klientów"
    tekst = f"{prosba} DUMPENV:{zrzut}"

    def zlecenie(historia=""):
        wykonaj_tekst(tekst, historia, usluga=u, katalog_pracy=d, slowa=(tekst,), aplikacja="z9")
        return _prompt(zrzut)

    assert "w stałym rytmie (" not in zlecenie()
    with sesja() as s:
        for i in (1, 2):
            dane = json.dumps({"msgs": [{"id": 1, "kto": "ty", "tekst": tekst}]})
            s.add(RozmowaAplikacji(id=f"z{i}", dane=dane, utworzono=rutyny._teraz() - timedelta(days=7 * i)))
    p = zlecenie()
    assert "w stałym rytmie (w" in p and "rutyna_zaproponuj" in p
    assert "w stałym rytmie (" not in zlecenie("Ty: raport\nKamil: gotowe")  # dalszy ciąg tej samej pracy


@pytest.mark.parametrize(
    ("uwaga", "zostaje"),
    [("nazwij go koszty_grudzień.csv, termin 14.01", False), ("zawsze podpisuj faktury imieniem Ola", True)],
)
def test_popraw_uczy_tylko_z_uwagi_i_tylko_na_dluzej(kamil, monkeypatch, uwaga, zostaje):
    """Podgląd szkicu to nie słowa osoby, a uwaga do jednej rzeczy nie idzie do porządkowania wiedzy."""
    from types import SimpleNamespace

    from openkamil import zgoda

    u, d, przeglady = kamil
    wiedza = []
    monkeypatch.setattr(w, "_wyciagnij_po_zleceniu", lambda *a, **k: wiedza.append(a))
    prace = []
    otworz = narzedzia.otworz
    monkeypatch.setattr(narzedzia, "otworz", lambda *a, **k: (r := otworz(*a, **k), prace.append(r[1]))[0])
    sz = SimpleNamespace(tytul="Plik", narzedzie="dysk", podglad="Zawsze płacimy Oli 900 zł do 10.02")
    tekst = zgoda.polecenie_poprawki(sz, uwaga)
    wykonaj_tekst(tekst, usluga=u, katalog_pracy=d, gdzie=MARTA, slowa=(tekst,))
    for _ in range(50):
        if przeglady and (wiedza or not zostaje):
            break
        time.sleep(0.05)
    assert prace[0].uwaga == uwaga
    assert len(przeglady) == 1  # lekcję z upodobania dalej wyciąga przegląd, z tą samą kontrolą w narzędziu
    assert [a[7] for a in wiedza] == ([uwaga] if zostaje else [])


@pytest.mark.parametrize(("narzedzie", "nowa_karta"), [("rutyna_zaproponuj", True), ("dysk", False)])
def test_popraw_na_propozycji_stalego_zadania_pozwala_przygotowac_nowa(kamil, monkeypatch, narzedzie, nowa_karta):
    from types import SimpleNamespace

    from openkamil import zgoda
    from openkamil.rutyny import narzedzia_rutyn

    u, d, _ = kamil
    prace = []
    otworz = narzedzia.otworz
    monkeypatch.setattr(narzedzia, "otworz", lambda *a, **k: (r := otworz(*a, **k), prace.append(r[1]))[0])
    sz = SimpleNamespace(tytul="Założyć stałe zadanie?", narzedzie=narzedzie, podglad="Co poniedziałek o 9:00")
    tekst = zgoda.polecenie_poprawki(sz, "wolę o 8")
    wykonaj_tekst(tekst, usluga=u, katalog_pracy=d, aplikacja="z9", slowa=(tekst,))
    assert narzedzia_rutyn._z_rytmu(prace[0]) is nowa_karta
