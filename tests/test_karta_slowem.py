"""Odpowiedź na kartę słowem zamiast kliknięciem: odmowa zamyka kartę, zanim ruszy Kamil, a niejasna odpowiedź, cudza
odpowiedź i zgoda niczego same nie rozstrzygają. Dane fikcyjne."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, update

from openkamil import czekajace_karty, karta_listy, karta_slowem, listy, narzedzia, pytania, specjalisci, szkice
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
def dwie(slowa="wpisu nie wysyłaj, listę jeszcze przemyślę"):
    p, o_liscie = lista()
    wywolaj(p, "probne", co="poniedziałek")
    return zlecenie(slowa), o_liscie, szkice.czekajace(p.zlecajacy)[-1]


def test_po_odpowiedzi_zamyka_sie_tylko_karta_ktorej_osoba_nie_chce(slad):
    p, o_liscie, o_wpisie = dwie()
    pytano = []
    dopisek = karta_slowem.po_odpowiedzi(
        p, "Dobrze, wpis nie wyjdzie.", lambda *a: pytano.append(a) or f"{o_wpisie.id}."
    )
    assert dopisek == "" and stan(o_wpisie) == ODRZUCONY and stan(o_liscie) == CZEKA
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


def widzi(p):
    return any(n.nazwa == karta_slowem.ODPOWIEDZ and n.dostepne(p) for n in narzedzia._wszystkie())


@pytest.mark.parametrize(("wiadomosc", "odpowiedz"), MIESZANE)
def test_odpowiedz_z_inna_sprawa_zamyka_pytanie_i_rusza_tamto_zadanie(pytanie, wiadomosc, odpowiedz):
    a, wznowione = pytanie
    p = zlecenie(wiadomosc)
    assert widzi(p)
    wynik = wywolaj(p, karta_slowem.ODPOWIEDZ, odpowiedz=odpowiedz)
    assert a.stan == pytania.GOTOWE and wznowione == [a] and a.napisal == odpowiedz
    polecenie = pytania.polecenie_wznowienia(a)
    assert odpowiedz in polecenie and "dopisz cukier" in polecenie
    assert "dni roboczych" not in polecenie and "working days" not in polecenie  # osobna sprawa nie zrobi się dwa razy
    assert "Do której listy?" in wynik and "Tutaj go nie rób" in wynik
    assert not widzi(p) and narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"odpowiedz": odpowiedz})[1]
    assert wznowione == [a]


@pytest.mark.parametrize("zmyslone", ["", "starą", "nową, tę do biura", "the old one"])
def test_na_karte_ida_tylko_slowa_osoby(pytanie, zmyslone):
    a, wznowione = pytanie
    p = zlecenie(MIESZANE[0][0])
    wynik, blad = narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"odpowiedz": zmyslone})
    assert blad and "słowo w słowo" in str(wynik)
    assert a.stan == pytania.CZEKA and not wznowione


@pytest.mark.parametrize(
    "inne",
    [
        {"g": JAN},  # ktoś inny
        {"rozmowa": "D2"},  # inna rozmowa
        {"rutyna": 7},  # stałe zadanie
        {"wczesniej": ("przypomnij mi o kurierze",)},  # wątek z własną sprawą
    ],
)
def test_odpowiada_tylko_osoba_z_pytania_nowa_wiadomoscia_w_tej_rozmowie(pytanie, inne):
    a, wznowione = pytanie
    inne = dict(inne)
    p = zlecenie("nową, tę do kuchni", *inne.pop("wczesniej", ()), **inne)
    assert not widzi(p)
    assert narzedzia.wywolaj(p, karta_slowem.ODPOWIEDZ, {"odpowiedz": "nową, tę do kuchni"})[1]
    assert a.stan == pytania.CZEKA and not wznowione


def test_bez_czekajacego_pytania_nie_ma_narzedzia():
    pytania._ankiety.clear()
    assert not widzi(zlecenie("nową"))
