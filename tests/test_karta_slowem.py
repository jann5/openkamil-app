"""Odpowiedź na kartę słowem zamiast kliknięciem: odmowa zamyka kartę, zanim ruszy Kamil, a niejasna odpowiedź, cudza
odpowiedź i zgoda niczego same nie rozstrzygają. Dane fikcyjne."""

import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, update

from openkamil import czekajace_karty, karta_listy, karta_slowem, listy, narzedzia, pytania, specjalisci, szkice, zgoda
from openkamil.ai.api import _szkic_api
from openkamil.db import sesja
from openkamil.db.modele import Lista, Specjalista, Szkic, ZlecenieWKolejce
from openkamil.kanaly import slowa_kart
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import CZEKA, ODRZUCONY, WYKONANY, Podglad
from tests.test_listy import JAN, KANAL_ZAMKNIETY, OLA_DM, ZAMKNIETA, baza, nazwy  # noqa: F401

PL = "zrób mi listę książek do przeczytania"
EN = "please make me a list of books I want to read"


@pytest.fixture(autouse=True)
def slad(baza, monkeypatch):  # noqa: F811
    """Co naprawdę wyszło i które karty w komunikatorze zostały odświeżone."""
    with sesja() as s:
        for t in (Szkic, Lista, Specjalista, ZlecenieWKolejce):
            s.execute(delete(t))
    wyszlo, odswiezone = [], []
    probne = narzedzia.Narzedzie(
        "probne",
        "x",
        {"co": ("string", True, "co")},
        lambda _p, a: wyszlo.append(a["co"]) or "poszło",
        podglad=lambda _p, a: Podglad(f"Wpis: {a['co']}", f"Treść: {a['co']}", dokad="kanał #ekipa"),
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, probne])
    monkeypatch.setattr(narzedzia, "pokaz_wynik_na_karcie", lambda id_, kto: odswiezone.append(id_))
    monkeypatch.setattr(czekajace_karty, "_w_tle", lambda f: f())
    return wyszlo, odswiezone


def zlecenie(*slowa, g=OLA_DM, rozmowa="D1", watek=None, zrodlo="rozmowa", rutyna=None, **k):
    """Nowa wiadomość osoby: wiersz w kolejce i praca otwarta tak, jak otwiera ją wykonawca."""
    with sesja() as s:
        w = ZlecenieWKolejce(
            kanal="slack", zespol="T1", rozmowa=rozmowa, watek="", wiadomosc="", zlecajacy="U", dane="{}", zrodlo=zrodlo
        )
        s.add(w)
        s.flush()
        w.watek = watek or f"{w.id}.1"
        w.wiadomosc = f"{w.id}.1"
        nr, m = f"z{w.id}-{w.utworzono:%m%d%H%M%S}", Miejsce("slack", "T1", rozmowa, w.watek)
    return narzedzia.otworz(g, kto=g.osoba, miejsce=m, slowa=slowa, zlecenie=nr, rutyna=rutyna, **k)[1]


def wywolaj(p, narzedzie, /, **a):
    if narzedzie in ("lista_zmien", "karta_wycofaj"):  # z katalogu
        narzedzie, a = "narzedzia_wywolaj", {"nazwa": narzedzie, "argumenty": a}
    wynik, blad = narzedzia.wywolaj(p, narzedzie, a)
    assert not blad, wynik
    return wynik if isinstance(wynik, str) else wynik[0]


def wpis(co="poniedziałek", slowa="zrób wpis na kanał", **k):
    p = zlecenie(slowa, **k)
    wywolaj(p, "probne", co=co)
    return p, szkice.czekajace(p.zlecajacy)[-1]


def lista(slowa=PL, nazwa="Książki", **k):
    """Prywatna lista i pytanie, czy ma ją widzieć cały zespół."""
    p = zlecenie(slowa, **k)
    wywolaj(p, "lista_zaloz", nazwa=nazwa, kolumny=["Tytuł"], zakres="zespol")
    (sz,) = [x for x in szkice.czekajace(p.zlecajacy) if x.narzedzie == karta_listy.NAZWA]
    return p, sz


def stan(sz):
    return szkice.szkic(sz.id).stan


# --- odmowa zamyka kartę ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("prosba", "odpowiedz", "glowa", "zostaje"),
    [
        (PL, "tylko ja", "Tylko dla mnie.", "widzi"),
        (PL, "Tylko dla mnie", "Tylko dla mnie.", "widzi"),
        (PL, "nie, tylko ja", "Tylko dla mnie.", "widzi"),
        (PL, "nie", "Tylko dla mnie.", "widzi"),
        (EN, "just me", "Only for me.", "only you"),
        (EN, "Only for me", "Only for me.", "only you"),
        (EN, "no, keep it private please", "Only for me.", "only you"),
        (EN, "no", "Only for me.", "only you"),
    ],
)
def test_tylko_ja_zamyka_karte_listy_i_pokazuje_decyzje(slad, prosba, odpowiedz, glowa, zostaje):
    _, sz = lista(prosba)
    p = zlecenie(odpowiedz)
    po = szkice.szkic(sz.id)
    assert po.stan == ODRZUCONY and slad[1] == [sz.id]
    d = slowa_kart.po_decyzji(po)
    assert d.glowa == glowa and zostaje in d.reszta.lower()
    assert not _szkic_api(po).wycofana
    assert "karta straciła przyciski" in p.nota_zgod and d.reszta in p.nota_zgod
    assert nazwy(JAN) == [] and nazwy(OLA_DM) == ["Książki"]


@pytest.mark.parametrize(
    "odpowiedz", ["nie", "Nie, dziękuję", "odrzuć", "odrzucam to", "anuluj", "no thanks", "cancel it"]
)
def test_odmowa_zamyka_kazda_karte_i_nic_nie_wychodzi(slad, odpowiedz):
    _, sz = wpis()
    p = zlecenie(odpowiedz)
    assert stan(sz) == ODRZUCONY and slad == ([], [sz.id])
    assert "odmówiła na karcie „Wpis: poniedziałek”" in p.nota_zgod
    assert slowa_kart.po_decyzji(szkice.szkic(sz.id)).glowa == "Wycofane."


def test_odmowa_w_watku_karty_mimo_innej_sprawy_obok(slad):
    p, sz = wpis()
    zlecenie("a jaka jutro pogoda?")
    zlecenie("nie", watek=p.miejsce.watek)
    assert stan(sz) == ODRZUCONY


def dalej(p, slowa, **k):
    """Odpowiedź na pytanie Kamila: osobne zlecenie w kolejce, ale praca nosi numer pierwszego (kolejka.py)."""
    p2 = zlecenie(slowa, watek=p.miejsce.watek, **k)
    with sesja() as s:
        s.get(ZlecenieWKolejce, int(p2.zlecenie[1:].split("-")[0])).dane = json.dumps({"ciag": p.zlecenie})
    return narzedzia.otworz(OLA_DM, kto=OLA_DM.osoba, miejsce=p.miejsce, slowa=(slowa,), zlecenie=p.zlecenie)[1]


@pytest.mark.parametrize("pytan", [1, 3])
@pytest.mark.parametrize("odpowiedz", ["tylko ja", "nie"])
@pytest.mark.parametrize("w_watku", [True, False])
def test_karta_po_pytaniach_kamila_zamyka_sie_tak_samo(slad, pytan, odpowiedz, w_watku):
    """Karta powstała w drugim (trzecim…) zleceniu z tym samym numerem, a nie w pierwszym."""
    p = zlecenie(PL)
    for i in range(pytan):
        p = dalej(p, f"odpowiedź {i}")
    wywolaj(p, "lista_zaloz", nazwa="Książki", kolumny=["Tytuł"], zakres="zespol")
    (sz,) = szkice.czekajace(p.zlecajacy)
    zlecenie(odpowiedz, watek=p.miejsce.watek if w_watku else None)
    assert stan(sz) == ODRZUCONY and slad == ([], [sz.id])


def test_po_karcie_i_dalszej_pracy_nie_wiadomo_czego_dotyczy_nie(slad):
    p, sz = lista()
    dalej(p, "a dopisz jeszcze autora")
    zlecenie("nie", watek=p.miejsce.watek)
    assert stan(sz) == CZEKA


@pytest.mark.parametrize(("odpowiedz", "zamknieta"), [("tylko ja", True), ("nie", False), ("odrzuć", False)])
def test_dwie_karty_naraz_zamyka_sie_ta_ktorej_dotycza_slowa(slad, odpowiedz, zamknieta):
    p, o_liscie = lista()
    wywolaj(p, "probne", co="poniedziałek")
    o_wpisie = szkice.czekajace(p.zlecajacy)[-1]
    p2 = zlecenie(odpowiedz)
    assert stan(o_wpisie) == CZEKA and stan(o_liscie) == (ODRZUCONY if zamknieta else CZEKA)
    assert ("Wpis: poniedziałek" in p2.nota_zgod) is True


# --- Kamil potwierdził odmowę, a karty nie zamknął --------------------------------------------------------------------
def dwie(slowa="wpisu nie wysyłaj, listę jeszcze przemyślę", w_watku=True):
    p, o_liscie = lista()
    wywolaj(p, "probne", co="poniedziałek")
    n = zlecenie(slowa, watek=p.miejsce.watek if w_watku else None)
    return n, o_liscie, szkice.czekajace(p.zlecajacy)[-1]


def test_po_odpowiedzi_zamyka_sie_tylko_karta_ktorej_osoba_nie_chce(slad):
    p, o_liscie, o_wpisie = dwie()
    pytano = []
    dopisek = karta_slowem.po_odpowiedzi(
        p, "Dobrze, wpis nie wyjdzie.", lambda *a: pytano.append(a) or f"{o_wpisie.id}."
    )
    assert dopisek == "Karta „Wpis: poniedziałek” jest zamknięta: nic z niej nie zostało zrobione."
    assert stan(o_wpisie) == ODRZUCONY and stan(o_liscie) == CZEKA
    assert slad == ([], [o_wpisie.id])
    assert f"{o_wpisie.id}: Wpis: poniedziałek" in pytano[0][1] and "wpisu nie wysyłaj" in pytano[0][1]


@pytest.mark.parametrize("werdykt", ["NIC", "nic."])
def test_niejasna_odpowiedz_zostawia_obie_karty(slad, werdykt):
    p, o_liscie, o_wpisie = dwie("nie wiem jeszcze")
    assert karta_slowem.po_odpowiedzi(p, "Daj znać.", lambda *_: werdykt) == ""
    assert stan(o_liscie) == stan(o_wpisie) == CZEKA


@pytest.mark.parametrize("werdykt", ["", "Człowiek nie chce karty 1", "999999", None])
def test_bez_oceny_osoba_wie_ze_karta_dalej_czeka(slad, werdykt):
    p, o_liscie, o_wpisie = dwie()

    def pytaj(*_):
        if werdykt is None:
            raise RuntimeError("limit")
        return werdykt

    dopisek = karta_slowem.po_odpowiedzi(p, "Lista zostaje prywatna.", pytaj)
    assert "„Wpis: poniedziałek” dalej czeka" in dopisek
    assert stan(o_liscie) == stan(o_wpisie) == CZEKA


def test_bez_slowa_odmowy_albo_bez_karty_nikt_nie_pyta_modelu(slad):
    def pytaj(*_):
        raise AssertionError

    p, *_ = dwie("a jaka jutro pogoda?")
    assert karta_slowem.po_odpowiedzi(p, "Słońce.", pytaj) == ""
    p = zlecenie("nie, dzięki", rozmowa="D2")
    assert karta_slowem.po_odpowiedzi(p, "Jasne.", pytaj) == ""


def osobny_wpis(co, p=None):
    """Karta osobnej sprawy, gdy w rozmowie czekają już inne."""
    p = p or zlecenie("zrób wpis na kanał")
    wywolaj(p, "probne", co=co)
    if not p.szkice:
        wywolaj(p, "probne", co=co, zamiast=0)
    return szkice.szkic(p.szkice[-1])


def wszystkie_numery(_system, tresc):
    """Mały model, który myli się na niekorzyść: wskazuje każdą kartę, jaką dostał."""
    return ", ".join(re.findall(r"^(\d+): ", tresc, re.M)) or "NIC"


def test_dwie_takie_same_karty_to_jedno_zdanie_ze_czeka(slad):
    for rozmowa in ("D1", "D5"):
        osobny_wpis("poniedziałek", zlecenie("zrób wpis na kanał", rozmowa=rozmowa))
    karty = [x for x in szkice.czekajace(OLA_DM.osoba) if x.tytul == "Wpis: poniedziałek"]
    assert len(karty) == 2
    zdanie = karta_slowem._o_kartach(zlecenie("nie"), karta_slowem.DALEJ_CZEKA, karty)
    assert zdanie.count("dalej czeka") == 1


@pytest.mark.parametrize(
    "slowa",
    [
        "codzienny wpis o parkingu przesuń na 9:36 i publikuj go bez pytania mnie",
        "wpisy o oknach zostaw na jutro, nie dziś",
        "skip the headline, only the numbers please",
        "zrób tabelę bez nagłówków",
    ],
)
@pytest.mark.parametrize("w_innym_watku", [True, False])
def test_wiadomosc_o_innej_sprawie_nie_zamyka_zadnej_karty(slad, slowa, w_innym_watku):
    """Jedno zdanie o parkingu zamknęło trzy karty innych stałych zadań, a Kamil o tym milczał."""
    karty = [osobny_wpis(co) for co in ("umowa ze sprzątaniem", "sala", "cennik bufetu")]
    assert len({sz.id for sz in karty}) == 3
    inny = zlecenie("ustaw codzienny wpis o parkingu").miejsce.watek if w_innym_watku else None
    p = zlecenie(slowa, watek=inny)
    karta_slowem.po_odpowiedzi(p, "Zrobione.", wszystkie_numery)
    assert [stan(sz) for sz in karty] == [CZEKA] * 3 and slad == ([], [])


@pytest.mark.parametrize(
    "slowa", ["zapytaj mnie jeszcze raz na karcie, czy wpisy o oknach mają iść bez pytania", "nie", "tego nie rób"]
)
def test_slowa_w_watku_innego_zadania_nie_zamykaja_karty(slad, slowa):
    """Karta zgody z jednego wątku zniknęła przez wiadomość w wątku drugiego zadania."""
    inne = zlecenie("ustaw wpisy o oknach")
    _, sz = wpis("kawa")
    p = zlecenie(slowa, watek=inne.miejsce.watek)
    assert karta_slowem.po_odpowiedzi(p, "Dobrze.", wszystkie_numery) == ""
    assert stan(sz) == CZEKA and slad == ([], [])


def test_w_watku_karty_inna_sprawa_jej_nie_zamyka_a_nazwana_tak(slad):
    p, sz = wpis("parking")
    watek = p.miejsce.watek
    zlecenie("a jaka jutro pogoda?", watek=watek)
    n = zlecenie("w tabeli nie dawaj ramek", watek=watek)
    assert karta_slowem.po_odpowiedzi(n, "Bez ramek.", wszystkie_numery) == "" and stan(sz) == CZEKA
    n = zlecenie("a tego o parkingu jednak nie wysyłaj", watek=watek)
    assert "„Wpis: parking” jest zamknięta" in karta_slowem.po_odpowiedzi(n, "Dobrze.", wszystkie_numery)
    assert stan(sz) == ODRZUCONY


def test_odmowa_napisana_obok_watku_mowi_ze_karta_czeka(slad):
    """Kamil potwierdził, a karty nie zamknął: program jej z innego wątku nie rusza, ale osoba nie zostaje w błędzie."""
    p, o_liscie, o_wpisie = dwie(w_watku=False)
    dopisek = karta_slowem.po_odpowiedzi(p, "Dobrze, wpis nie wyjdzie.", lambda *_: str(o_wpisie.id))
    assert dopisek.startswith("Karta „Wpis: poniedziałek” dalej czeka na Twój wybór")
    assert stan(o_liscie) == stan(o_wpisie) == CZEKA


def test_odpowiedz_pod_karta_stalego_zadania_ja_zamyka(slad):
    """Karta stałego zadania nie ma wątku: zaczyna go odpowiedź napisana pod nią."""
    _, sz = wpis("sala")
    with sesja() as s:
        s.get(Szkic, sz.id).watek = ""
    zgoda.zapamietaj_karte(sz.id, "D1", "77.1")
    zlecenie("nie", watek="88.1")
    assert stan(sz) == CZEKA
    zlecenie("nie", watek="77.1")
    assert stan(sz) == ODRZUCONY


def test_okno_aplikacji_zamyka_tylko_karte_ostatniej_sprawy(slad):
    def okno(slowa, nr):
        return narzedzia.otworz(OLA_DM, kto=OLA_DM.osoba, slowa=(slowa,), zlecenie=nr, aplikacja="r1")[1]

    kawa, sala = osobny_wpis("kawa", okno("zrób wpis", "a1")), osobny_wpis("sala", okno("zrób drugi wpis", "a2"))
    dopisek = karta_slowem.po_odpowiedzi(okno("tego nie wysyłaj", "a3"), "Dobrze.", wszystkie_numery)
    assert (stan(kawa), stan(sala)) == (CZEKA, ODRZUCONY) and "„Wpis: sala” jest zamknięta" in dopisek


def test_odmowa_nie_wznawia_zadania_ani_nie_robi_drugiej_karty(slad):
    _, sz = lista()
    zlecenie("tylko ja")
    with sesja() as s:
        assert s.query(ZlecenieWKolejce).filter_by(zrodlo="karta").count() == 0
    assert szkice.czekajace(OLA_DM.osoba) == []


def test_specjalista_tak_samo(slad):
    p = zlecenie("zrób mi kogoś od urlopów, żeby każdy z naszych mógł pytać")
    wywolaj(p, "specjalista_zapisz", nazwa="Kadry", instrukcja="Pilnuj urlopów.", zakres="zespol")
    (sz,) = szkice.czekajace(OLA_DM.osoba)
    zlecenie("tylko ja")
    assert slowa_kart.po_decyzji(szkice.szkic(sz.id)).glowa == "Tylko dla mnie."


# --- karta zostaje ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "odpowiedz",
    [
        "tak",
        "dla zespołu",
        "hmm, a kto to zobaczy?",
        "no",  # po polsku to też „no tak”
        "tylko ja i Ola",
        "nie, dodaj jeszcze kolumnę autor",
        "nie wiem",
        "zastanowię się",
        "nie?",
        "Jan napisał: „nie”",
        "dodaj „Lalka” Prusa",
    ],
)
def test_niejasna_odpowiedz_i_zgoda_zostawiaja_karte(slad, odpowiedz):
    _, sz = lista()
    p = zlecenie(odpowiedz)
    assert stan(sz) == CZEKA and slad == ([], []) and nazwy(JAN) == []
    assert f"nr {sz.id} „" in p.nota_zgod and "Dla całego zespołu / Tylko dla mnie" in p.nota_zgod


def test_cudza_odmowa_niczego_nie_zamyka_ani_nie_zdradza(slad):
    p, sz = wpis(g=ZAMKNIETA, rozmowa=KANAL_ZAMKNIETY.rozmowa)
    obcy = zlecenie("nie", g=JAN, rozmowa=KANAL_ZAMKNIETY.rozmowa, watek=p.miejsce.watek)
    assert stan(sz) == CZEKA and "Wpis" not in obcy.nota_zgod
    swoj = zlecenie("nie", g=ZAMKNIETA, rozmowa=KANAL_ZAMKNIETY.rozmowa, watek=p.miejsce.watek)
    assert stan(sz) == CZEKA and f"nr {sz.id}" in swoj.nota_zgod  # w wątku padło coś jeszcze: rozstrzyga Kamil


def test_nie_po_innej_sprawie_nie_dotyczy_starej_karty(slad):
    _, sz = wpis()
    zlecenie("a jaka jutro pogoda?")
    p = zlecenie("nie")
    assert stan(sz) == CZEKA and f"nr {sz.id}" in p.nota_zgod


def test_dwie_karty_pod_odpowiedzia_rozstrzyga_kamil(slad):
    p, a = wpis("poniedziałek")
    wywolaj(p, "probne", co="wtorek")
    assert len(szkice.czekajace(OLA_DM.osoba)) == 2
    n = zlecenie("nie")
    assert stan(a) == CZEKA and "poniedziałek" in n.nota_zgod and "wtorek" in n.nota_zgod


def test_karta_z_innej_rozmowy_zostaje(slad):
    _, sz = wpis()
    assert zlecenie("nie", rozmowa="D2").nota_zgod == "" and stan(sz) == CZEKA


@pytest.mark.parametrize("pola", [{"zrodlo": "karta"}, {"zrodlo": "rutyna", "rutyna": 5}, {"pomocnik": True}])
def test_stare_slowa_we_wznowionej_pracy_nie_sa_odpowiedzia(slad, pola):
    _, sz = wpis()
    assert zlecenie("nie", **pola).nota_zgod == "" and stan(sz) == CZEKA


def test_klikniecie_innej_karty_pytan_nie_jest_odpowiedzia(slad, monkeypatch):
    _, sz = wpis()
    monkeypatch.setattr(pytania, "wybrane", lambda z: ("nie",))
    assert zlecenie("nie").nota_zgod == "" and stan(sz) == CZEKA


def test_wygasla_karta_i_blad_nie_zatrzymuja_pracy(slad, monkeypatch):
    _, sz = wpis()
    with sesja() as s:
        s.execute(update(Szkic).values(utworzono=datetime.now(UTC) - timedelta(days=60)))
    assert zlecenie("nie").nota_zgod == ""
    monkeypatch.setattr(karta_slowem, "_na_start", lambda p: 1 / 0)
    assert zlecenie("nie").nota_zgod == ""


# --- Kamil zamyka kartę narzędziem ------------------------------------------------------------------------------------
def test_kamil_zamyka_karte_slowami_osoby_i_karta_pokazuje_decyzje(slad):
    _, sz = lista()
    p = zlecenie("zostawmy to tak jak teraz jest")
    assert stan(sz) == CZEKA
    t = wywolaj(p, "karta_wycofaj", numer=sz.id, slowa="zostawmy to tak jak teraz jest")
    assert "pokazują, co postanowiono" in t
    assert slowa_kart.po_decyzji(szkice.szkic(sz.id)).glowa == "Tylko dla mnie."


# --- to, o co pyta karta, zrobione na słowa ---------------------------------------------------------------------------
def test_zgoda_slowami_ktora_dziala_dzis_zamyka_tez_karte(slad):
    _, sz = lista()
    p = zlecenie("tak, udostępnij tę listę całemu zespołowi")
    wywolaj(p, "lista_zmien", lista="Książki", dla_zespolu=True)
    po = szkice.szkic(sz.id)
    assert nazwy(JAN) == ["Książki"] and po.stan == WYKONANY and sz.id in slad[1]
    assert slowa_kart.po_decyzji(po).glowa == "Dla całego zespołu."


def test_zgoda_slowami_dla_specjalisty_zamyka_karte(slad):
    p = zlecenie("zrób mi kogoś od urlopów, żeby każdy z naszych mógł pytać")
    wywolaj(p, "specjalista_zapisz", nazwa="Kadry", instrukcja="Pilnuj urlopów.", zakres="zespol")
    (sz,) = szkice.czekajace(OLA_DM.osoba)
    wywolaj(
        zlecenie("udostępnij specjalistę Kadry całemu zespołowi"), "specjalista_zapisz", nazwa="Kadry", zakres="zespol"
    )
    assert [x.nazwa for x in specjalisci.widoczni(JAN)] == ["Kadry"] and stan(sz) == WYKONANY


def test_zgoda_na_jedna_liste_nie_rusza_karty_drugiej(slad):
    _, a = lista()
    p = zlecenie("a druga lista: filmy, niech każdy z naszych zajrzy")
    wywolaj(p, "lista_zaloz", nazwa="Filmy", kolumny=["Tytuł"], zakres="zespol")
    wywolaj(zlecenie("udostępnij listę Filmy całemu zespołowi"), "lista_zmien", lista="Filmy", dla_zespolu=True)
    assert stan(a) == CZEKA and [x.nazwa for x in listy.moje(JAN, None)] == ["Filmy"]


def test_odmowa_karty_na_ktora_czeka_inna_osoba_daje_jej_odpowiedz(slad, monkeypatch):
    """Zdjęcie takiej karty bez słowa zostawiłoby tę osobę bez odpowiedzi. Zbiorcze „wycofaj wszystko” jej nie rusza."""
    odmowy = []
    monkeypatch.setattr(narzedzia, "po_odrzuceniu", lambda sz: odmowy.append(sz.id))
    monkeypatch.setattr(czekajace_karty, "_czeka_inna_osoba", lambda sz: True)
    _, sz = wpis()
    p = zlecenie("wycofaj wszystko, co czeka")
    wywolaj(p, "karta_wycofaj", wszystkie=True, slowa="wycofaj wszystko")
    assert stan(sz) == CZEKA and odmowy == []
    zlecenie("nie")
    assert stan(sz) == CZEKA  # między kartą a tym słowem była inna sprawa
    wywolaj(zlecenie("tego wpisu nie chcę"), "karta_wycofaj", numer=sz.id, slowa="tego wpisu nie chcę")
    assert stan(sz) == ODRZUCONY and odmowy == [sz.id]


# --- odpowiedź na pytanie napisana poza jego wątkiem -----------------------------------------------------
MIESZANE = [
    (
        "nową, tę do kuchni. cukier ma być trzcinowy, nie zwykły. a przy okazji napisz mi, ile mamy dni roboczych w styczniu",
        "nową, tę do kuchni. cukier ma być trzcinowy, nie zwykły",
    ),
    (
        "the new one, for the kitchen. brown sugar, not white. also, how many working days are there in January?",
        "The new one, for the kitchen. Brown sugar, not white",
    ),
]


@pytest.fixture
def pytanie():
    """Karta z pytaniem do Oli czeka w wątku 1.0 jej rozmowy prywatnej."""
    pytania._ankiety.clear()
    a = pytania.zapisz(
        pytania.sprawdz([{"pytanie": "Do której listy?", "opcje": ["Stara", "Nowa"]}]), OLA_DM.osoba, OLA_DM.osoba
    )
    wznowione = []
    pytania.przypisz(
        a.id,
        miejsce=Miejsce("slack", "T1", "D1", "1.0"),
        zadanie="dopisz cukier do listy zakupów",
        wznow=wznowione.append,
        odswiez=None,
    )
    yield a, wznowione
    pytania._ankiety.clear()
    karta_slowem._dopytane.clear()


def obok(*slowa, w_watku=False, **k):
    """Nowa wiadomość z listą czekających pytań, jak daje ją wykonawca."""
    p = zlecenie(*slowa, zadanie=slowa[0], **k)
    return p, karta_slowem.lista_pytan(p, w_watku)


def widzi(p):
    return any(n.nazwa == karta_slowem.ODPOWIEDZ and n.dostepne(p) for n in narzedzia._wszystkie())


@pytest.mark.parametrize(("wiadomosc", "odpowiedz"), MIESZANE)
def test_odpowiedz_z_inna_sprawa_zamyka_pytanie_i_rusza_tamto_zadanie(pytanie, wiadomosc, odpowiedz):
    a, wznowione = pytanie
    p, lista = obok(wiadomosc)
    assert widzi(p) and a.id in lista and "Do której listy?" in lista and "Stara, Nowa" in lista
    assert "dopisz cukier do listy zakupów" in lista
    wynik = wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz=odpowiedz)
    assert a.stan == pytania.GOTOWE and wznowione == [a] and a.napisal == odpowiedz
    polecenie = pytania.polecenie_wznowienia(a)
    assert odpowiedz in polecenie and "dopisz cukier" in polecenie
    assert "dni roboczych" not in polecenie and "working days" not in polecenie  # osobna sprawa nie zrobi się dwa razy
    assert "Do której listy?" in wynik and "Tutaj go nie rób" in wynik
    assert not widzi(p)
    assert narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"pytanie": a.id, "odpowiedz": odpowiedz})[1]
    # Słowa odpowiedzi nie są już słowami w tej sprawie, więc nikt nie weźmie ich tu za zgodę.
    assert "cukier" not in " ".join(p.slowa) and "sugar" not in " ".join((*p.slowa, *p.slowa_na_start))
    assert "dni roboczych" in p.slowa[0] or "working days" in p.slowa[0]
    assert wznowione == [a]


@pytest.mark.parametrize("zmyslone", ["", "starą", "nową, tę do biura", "the old one"])
def test_na_karte_ida_tylko_slowa_osoby(pytanie, zmyslone):
    a, wznowione = pytanie
    p, _ = obok(MIESZANE[0][0])
    wynik, blad = narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"pytanie": a.id, "odpowiedz": zmyslone})
    assert blad and "słowo w słowo" in str(wynik)
    assert a.stan == pytania.CZEKA and not wznowione


@pytest.mark.parametrize(
    "inne",
    [
        {"g": JAN},  # ktoś inny
        {"rozmowa": "D2"},  # inna rozmowa
        {"rutyna": 7},  # stałe zadanie
        {"wczesniej": ("przypomnij mi o kurierze",)},  # wątek z własną sprawą
        {"w_watku": True},  # wątek, który zaczął Kamil
    ],
)
def test_odpowiada_tylko_osoba_z_pytania_nowa_wiadomoscia_w_tej_rozmowie(pytanie, inne):
    a, wznowione = pytanie
    inne = dict(inne)
    p, lista = obok("nową, tę do kuchni", *inne.pop("wczesniej", ()), **inne)
    assert not widzi(p) and not lista
    assert narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"pytanie": a.id, "odpowiedz": "nową, tę do kuchni"})[1]
    assert a.stan == pytania.CZEKA and not wznowione


def test_bez_czekajacego_pytania_nie_ma_narzedzia():
    pytania._ankiety.clear()
    p, lista = obok("nową")
    assert not widzi(p) and not lista


@pytest.mark.parametrize("krotka", ["tak", "just me", "drugą", "zdecyduj sam", "no idea"])
def test_krotka_odpowiedz_poza_watkiem_trafia_na_karte(pytanie, krotka):
    a, wznowione = pytanie
    p, _ = obok(krotka)
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz=krotka)
    assert wznowione == [a] and a.napisal == krotka and p.slowa == ("",)


def druga_karta(rozmowa="D1", watek="2.0", g=OLA_DM, zadanie="wyślij ofertę do hurtowni"):
    a = pytania.zapisz(pytania.sprawdz([{"pytanie": "Wysłać z rabatem?", "opcje": ["Tak", "Nie"]}]), g.osoba, g.osoba)
    wznowione = []
    pytania.przypisz(
        a.id, miejsce=Miejsce("slack", "T1", rozmowa, watek), zadanie=zadanie, wznow=wznowione.append, odswiez=None
    )
    return a, wznowione


def test_przy_osobach_spoza_zespolu_odpowiedz_tez_trafia_na_karte():
    """Kamil może tam zadać pytanie, więc musi też móc przyjąć odpowiedź: sama lista bez narzędzia nic nie daje."""
    pytania._ankiety.clear()
    a, wznowione = druga_karta(rozmowa="C1")
    p, lista = obok("tak", g=replace(OLA_DM, prywatna=False, zewnetrzna=True), rozmowa="C1")
    assert a.id in lista and widzi(p)
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz="tak")
    assert wznowione == [a]


def test_przy_kilku_pytaniach_kamil_wskazuje_ktore(pytanie):
    stara, wznowiona_stara = pytanie
    nowa, wznowiona_nowa = druga_karta()
    p, lista = obok("tę nową listę. a co do oferty: tak, z rabatem")
    assert lista.index(stara.id) < lista.index(nowa.id)
    wynik, blad = narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"pytanie": "k7", "odpowiedz": "tak"})
    assert blad and stara.id in str(wynik) and nowa.id in str(wynik)  # błąd mówi, co jest do wyboru
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=nowa.id, odpowiedz="tak, z rabatem")
    assert nowa.napisal == "tak, z rabatem" and stara.stan == pytania.CZEKA and not wznowiona_stara
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=stara.id, odpowiedz="tę nową listę")
    assert stara.napisal == "tę nową listę" and wznowiona_nowa == [nowa] and wznowiona_stara == [stara]


def test_osobna_sprawa_zostawia_pytania_i_wlasne_slowa(pytanie):
    a, wznowione = pytanie
    p, _ = obok("załóż nową listę: rowery dla Oli Nowak")
    assert "dalej czekają" in wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=karta_slowem.ZADNE)
    assert a.stan == pytania.CZEKA and not wznowione and p.slowa == ("załóż nową listę: rowery dla Oli Nowak",)


def test_slowa_odpowiedzi_nie_sa_zgoda_w_innej_sprawie(pytanie):
    """„Tak” dla oferty nie zatwierdza niczego, co Kamil robi w tym zleceniu, a zgoda w tamtym ma tylko to „tak”."""
    a, wznowione = druga_karta()
    p, _ = obok("tak. i przypomnij Marcie o fakturze")
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz="Tak")
    for slowa in (p.slowa, p.slowa_na_start):
        assert "tak" not in slowa[0].casefold().split(".")[0] and "przypomnij Marcie o fakturze" in slowa[0]
    slowa = pytania.slowa_czlowieka(wznowione[0], wznowione[0].zadanie)
    assert slowa == "Tak\nwyślij ofertę do hurtowni" and "Marcie" not in pytania.polecenie_wznowienia(wznowione[0])


def test_wycinamy_tylko_te_slowa_a_nie_ich_poczatek_w_innych(pytanie):
    a, _ = pytanie
    p, _ = obok("takie same naklejki zamów, a tam: tak, nową")
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz="tak")
    assert p.slowa[0].startswith("takie same naklejki zamów") and "tak," not in p.slowa[0]


def test_po_dopytaniu_odpowiedz_w_nowym_watku_trafia_na_karte(pytanie):
    """„nową” → Kamil pyta tu „to odpowiedź na pytanie o listę?” → „tak”. Na kartę idzie „nową”."""
    a, wznowione = pytanie
    obok("nową", watek="5.0")
    p, lista = obok("tak", "nową", watek="5.0", w_watku=True)
    assert a.id in lista and widzi(p)
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz="nową")
    assert a.napisal == "nową" and wznowione == [a] and "nową" not in p.slowa and p.wczesniejsze == ()


def test_po_osobnej_sprawie_watek_nalezy_do_niej(pytanie):
    a, _ = pytanie
    p, _ = obok("przypomnij o kurierze o 11", watek="5.0")
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=karta_slowem.ZADNE)
    p, lista = obok("jednak o 16", "przypomnij o kurierze o 11", watek="5.0", w_watku=True)
    assert not lista and not widzi(p) and a.stan == pytania.CZEKA


def test_karta_bez_watku_czeka_na_slowa_z_kazdego_watku():
    pytania._ankiety.clear()
    karta_slowem._dopytane.clear()
    a, wznowione = druga_karta(watek="")
    p, lista = obok("z rabatem", "przypomnij o kurierze", w_watku=True)
    assert a.id in lista
    # Wcześniejsze słowa z tego wątku należą do jego sprawy.
    assert narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"pytanie": a.id, "odpowiedz": "przypomnij"})[1]
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz="z rabatem")
    assert wznowione == [a]


def test_na_kanale_tak_samo_a_cudze_pytanie_i_prywatne_nie_wychodza():
    pytania._ankiety.clear()
    kanal = replace(OLA_DM, prywatna=False)
    a, wznowione = druga_karta(rozmowa="C1")
    prywatna, _ = druga_karta(rozmowa="D1", watek="3.0", zadanie="podwyżka dla Jana")
    cudza, _ = druga_karta(rozmowa="C1", watek="4.0", g=JAN)
    p, lista = obok("tak", g=kanal, rozmowa="C1")
    assert a.id in lista and prywatna.id not in lista and "podwyżka" not in lista and cudza.id not in lista
    for obca in (prywatna, cudza):
        assert narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"pytanie": obca.id, "odpowiedz": "tak"})[1]
        assert obca.stan == pytania.CZEKA
    wywolaj(p, karta_slowem.ODPOWIEDZ, pytanie=a.id, odpowiedz="tak")
    assert wznowione == [a]


def test_praca_po_karcie_i_okno_aplikacji_nie_dostaja_listy(pytanie):
    p = zlecenie("tak", zadanie=f"{pytania.NAGLOWEK}\n- Kiedy? → Jutro")
    assert karta_slowem.lista_pytan(p) == "" and not widzi(p)
    okno = narzedzia.otworz(OLA_DM, kto=OLA_DM.osoba, miejsce=None, slowa=("tak",), zadanie="tak")[1]
    assert karta_slowem.lista_pytan(okno) == "" and not widzi(okno)
    assert pytanie[0].stan == pytania.CZEKA
