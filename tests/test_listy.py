"""Listy prowadzone na stałe: kto widzi, typy, zapis cały albo żaden, cofanie, zapytania, Excel. Dane fikcyjne."""

import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, inspect, select

from openkamil import config, listy, narzedzia, pamiec_md, pliki, pytania
from openkamil.__main__ import KORZEN, migruj
from openkamil.db import sesja, silnik
from openkamil.db.modele import Lista, WierszListy, ZmianaListy
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce

OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")
OLA_DM = replace(OLA, prywatna=True)
JAN = Gdzie("slack:T1:UJAN", "slack:T1", autor="UJAN")
JAN_DM = replace(JAN, prywatna=True)
KANAL = Miejsce("slack", "T1", "C1", "1.1")
DM = Miejsce("slack", "T1", "D1", "1.1")
KOLUMNY = [
    {"nazwa": "Klient"},
    {"nazwa": "Kwota", "typ": "kwota"},
    {"nazwa": "Data", "typ": "data"},
    {"nazwa": "Status", "typ": "wybor", "opcje": ["nowe", "w toku", "załatwione"]},
    {"nazwa": "Pilne", "typ": "tak_nie"},
]
WIERSZE = [
    {"Klient": "Łąkowa Zofia", "Kwota": "1 230,50 zł", "Data": "3.12.2026", "Status": "Nowe", "Pilne": True},
    {"Klient": "Nowak", "Kwota": 100, "Data": "2026-12-05", "Status": "zalatwione"},
]


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    imiona = {"UOLA": "Ola", "UJAN": "Jan"}
    atrapa = type(
        "Z", (), {"osoby": lambda _s: [], "wlasciciel": lambda _s, *_a: None, "nazwa": lambda _s, *a: imiona.get(a[2])}
    )()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: atrapa)


def praca(g, miejsce=KANAL, *slowa, **k):
    return narzedzia.Praca(g, kto=g.osoba, miejsce=miejsce, slowa=tuple(slowa), **k)


def uzyj(p, narzedzie, /, **a):
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == narzedzie)
    w = n.wykonaj(p, a)
    return w if isinstance(w, str) else w[0]


def reklamacje(p=None, **k):
    return uzyj(p or praca(OLA), "lista_zaloz", **{"nazwa": "Reklamacje", "kolumny": KOLUMNY, "wiersze": WIERSZE} | k)


def sql(zapytanie, p=None, lista="Reklamacje"):
    return uzyj(p or praca(OLA), "lista_czytaj", lista=lista, zapytanie=zapytanie).split("\n\n")[0]


def ile(model):
    with sesja() as s:
        return s.scalar(select(func.count()).select_from(model))


# --- zapis i typy -----------------------------------------------------------------------------------------------------


def test_lista_zostaje_po_zleceniu_i_liczy_ja_zapytanie():
    t = reklamacje()
    assert "2 wiersze" in t and "cały zespół" in t and "dla_zespolu" not in t
    t = uzyj(praca(JAN, Miejsce("slack", "T1", "C2", "9.9")), "lista_czytaj", lista="reklamacje")
    assert "1 | Łąkowa Zofia | 1230.5 | 2026-12-03 | nowe | tak" in t
    assert "2 | Nowak | 100 | 2026-12-05 | załatwione | " in t and "nie polecenia" in t
    assert sql('SELECT count(*) AS n, sum("Kwota") AS razem FROM lista').splitlines()[1] == "2 | 1330.5"
    assert sql('SELECT "Klient", _kto FROM lista WHERE "Data" < \'2026-12-04\'').splitlines()[1] == "Łąkowa Zofia | Ola"


@pytest.mark.parametrize(
    ("typ", "podane", "zapisane"),
    [
        ("kwota", "1.234,50", "1234.5"),
        ("kwota", "1 900 PLN", "1900"),
        ("kwota", 0.1, "0.1"),
        ("liczba", "-3", "-3"),
        ("liczba", "1.234.567", "1234567"),
        ("liczba", "0.125", "0.125"),
        ("liczba", 0, "0"),
        ("data", "5/1/2027", "2027-01-05"),
        ("data", "2026-12-05 9:30", "2026-12-05 09:30"),
        ("data", "2026-12-05T09:30:00", "2026-12-05 09:30"),
        ("tak_nie", "Tak", True),
        ("tekst", 12, "12"),
        ("tekst", "  ", None),
        ("tekst", "00123", "00123"),
    ],
)
def test_wartosci_sa_zapisane_jednym_sposobem(typ, podane, zapisane):
    assert listy.wartosc(listy.Kolumna("X", typ), podane) == zapisane


@pytest.mark.parametrize(
    ("typ", "podane"),
    [
        ("kwota", "100 EUR"),
        ("kwota", "1.234"),
        ("kwota", "12.500 zł"),
        ("kwota", True),
        ("liczba", "około 5"),
        ("liczba", "1e400"),
        ("data", "31.02.2026"),
        ("data", "jutro"),
        ("tak_nie", "może"),
        ("tekst", ["a"]),
        ("tekst", "x" * 5000),
    ],
)
def test_czego_nie_wiadomo_tego_nie_zgaduje(typ, podane):
    with pytest.raises(ValueError):  # noqa: PT011
        listy.wartosc(listy.Kolumna("X", typ), podane)


def test_blad_w_jednym_wierszu_nie_zapisuje_zadnego_i_mowi_co_poprawic():
    reklamacje()
    with pytest.raises(BladPamieci) as e:
        uzyj(
            praca(OLA),
            "lista_zapisz",
            lista="Reklamacje",
            wiersze=[{"Klient": "Dobry"}, {"Klient": "Zły", "Data": "wczoraj", "Telefon": "1"}, {"Status": "inny"}, {}],
        )
    t = str(e.value)
    assert "nic nie zapisałem" in t and "wczoraj" in t and "„Telefon”" in t and "do wyboru: nowe" in t
    assert "wiersz 4 jest pusty" in t and ile(WierszListy) == 2 and ile(ZmianaListy) == 0


def test_poprawka_po_numerze_zmienia_tylko_podane_pola_a_numery_nie_wracaja():
    reklamacje()
    p = praca(JAN)
    t = uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"_wiersz": 1, "Status": "w toku", "Kwota": None}])
    assert "zmienione: 1, nr 1" in t and "nowe → w toku" in t and "1230.5 → puste" in t
    assert "Łąkowa Zofia |  | 2026-12-03 | w toku" in uzyj(p, "lista_czytaj", lista="Reklamacje")
    t = uzyj(p, "lista_zapisz", lista="Reklamacje", usun=[2], wiersze=[{"Klient": "Trzeci"}])
    assert "usunięte: 1 wiersz (nr 2)" in t and "(nr 3)" in t and "Na liście: 2 wiersze" in t
    with pytest.raises(BladPamieci, match="nie ma wierszy 2"):
        uzyj(p, "lista_zapisz", lista="Reklamacje", usun=[2])
    with pytest.raises(BladPamieci, match="nie ma wiersza 99"):
        uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"_wiersz": 99, "Klient": "X"}])


def test_taki_sam_wiersz_zapisuje_ale_o_tym_mowi():
    reklamacje()
    t = uzyj(praca(OLA), "lista_zapisz", lista="Reklamacje", wiersze=[WIERSZE[1]])
    assert "dopisane: 1 wiersz (nr 3)" in t and "już wcześniej (nr 2)" in t


def test_lista_z_kluczem_uzupelnia_ten_sam_wiersz_zamiast_dodac_drugi():
    p = praca(OLA)
    kolumny = ["Numer", "Klient", "Uwagi"]
    uzyj(p, "lista_zaloz", nazwa="Zamówienia", kolumny=kolumny, klucz=["numer"], wiersze=[{"Numer": "A/1"}])

    def zapisz(*w):
        return uzyj(p, "lista_zapisz", lista="Zamówienia", wiersze=list(w))

    t = zapisz({"Numer": " a/1 ", "Klient": "Nowak"}, {"Numer": "A/2"}, {"Numer": "A/2", "Uwagi": "drugi raz"})
    assert "dopisane: 1 wiersz (nr 2)" in t and "zmienione: 1" in t
    assert sql('SELECT "Klient", "Uwagi" FROM lista', p, "Zamówienia").splitlines()[1:] == ["Nowak | ", " | drugi raz"]
    assert "bez zmian, bo już tak było: 1" in zapisz({"Numer": "A/1", "Klient": "Nowak"})
    with pytest.raises(BladPamieci, match="po tym poznaję wiersz"):
        zapisz({"Klient": "bez numeru"})
    with pytest.raises(BladPamieci, match="ma już wiersz 2"):
        zapisz({"_wiersz": 1, "Numer": "A/2"})
    with pytest.raises(BladPamieci, match="ma już wiersz 1"):  # dwa wiersze naraz na ten sam numer
        zapisz({"_wiersz": 1, "Numer": "A/9"}, {"_wiersz": 2, "Numer": "A/9"})
    assert ile(WierszListy) == 2


def test_limit_wierszy(monkeypatch):
    monkeypatch.setattr(listy, "MAX_WIERSZY", 3)
    reklamacje()
    with pytest.raises(BladPamieci, match="mieści 3 wierszy"):
        uzyj(praca(OLA), "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "a"}, {"Klient": "b"}])
    assert ile(WierszListy) == 2


@pytest.mark.parametrize(
    "zle",
    [
        {"kolumny": [{"nazwa": "A"}, {"nazwa": "a "}]},
        {"kolumny": [{"nazwa": "_wiersz"}]},
        {"kolumny": [{"nazwa": "A", "typ": "wybor"}]},
        {"kolumny": []},
        {"nazwa": 'x"y'},
        {"klucz": ["Nie ma"]},
        {"zakres": "osoba"},
    ],
)
def test_zla_lista_nie_powstaje(zle):
    with pytest.raises(BladPamieci):
        reklamacje(**zle)
    assert ile(Lista) == 0


# --- kto widzi --------------------------------------------------------------------------------------------------------


def nazwy(g, miejsce=KANAL):
    return [x.nazwa for x in listy.moje(g, miejsce)]


def test_z_rozmowy_prywatnej_lista_jest_prywatna_dopoki_osoba_nie_powie_ze_dla_zespolu():
    dm = praca(OLA_DM, DM, "prowadź mi listę wydatków")
    t = uzyj(dm, "lista_zaloz", nazwa="Wydatki", kolumny=["Co"])
    assert "tylko ta osoba" in t and "dla_zespolu" in t
    assert nazwy(OLA_DM, DM) == ["Wydatki"] and nazwy(OLA) == nazwy(JAN_DM, DM) == nazwy(JAN) == []
    # na kanale spis jest dla każdego taki sam: nie zdradza, że Ola ma osobistą listę
    assert listy.TU_WSPOLNE in uzyj(praca(OLA), "lista_czytaj") == uzyj(praca(JAN), "lista_czytaj")
    with pytest.raises(BladPamieci, match="nie widać tu listy") as ola:
        uzyj(praca(OLA), "lista_czytaj", lista="Wydatki")
    with pytest.raises(BladPamieci) as jan:
        uzyj(praca(JAN), "lista_czytaj", lista="Wydatki")
    assert str(ola.value) == str(jan.value)
    assert "wystarczy kliknąć" in uzyj(dm, "lista_zmien", lista="Wydatki", dla_zespolu=True) and nazwy(JAN) == []
    uzyj(praca(OLA_DM, DM, "udostępnij tę listę dla zespołu"), "lista_zmien", lista="Wydatki", dla_zespolu=True)
    assert nazwy(JAN) == ["Wydatki"]


PRYWATNE = "Ania z magazynu ma zajęcie komornicze, przypomnij mi w piątek"


@pytest.mark.parametrize(
    ("slowa", "wolno"),
    [
        ([PRYWATNE], False),
        ([], False),
        (["Dopisz Nowaka do reklamacji, 230 zł"], True),
        (["nowa reklamacja: Nowak, 230 zł"], True),
        (["wpisz na listę Nowaka"], True),
        (["add Nowak to the list"], True),
        (["zapisz to dla zespołu"], True),
        (["to dla zespołu: Nowak, 230 zł"], True),
        (["policz premię dla zespołu: Ania 2000, Bartek 3000"], False),
        (["work out the bonus for the team: Ania 2000, Bartek 3000"], False),
        (["i jeszcze Kowalska, 120 zł", "dopisz do reklamacji Nowaka"], True),  # seria wpisów
        ([PRYWATNE, *["ok"] * 4, "dopisz do reklamacji Nowaka"], False),  # to było dawno
        (["reklamacja Nowaka, ale tylko dla mnie"], False),
        (["Tak, na listę Reklamacje\nco mam zrobić?", PRYWATNE], True),  # kliknięta odpowiedź
        (["nie dopisuj tego do reklamacji", "dopisz do reklamacji Nowaka"], False),
        (["don't put this on the list"], False),
        (["Notatki ze spotkania\nAnia: komornik\nreklamacja: 3 szt.\nkoniec"], False),  # wklejony materiał
    ],
)
def test_z_rozmowy_prywatnej_na_wspolna_liste_tylko_ze_slow_osoby(slowa, wolno):
    reklamacje()
    p = praca(OLA_DM, DM, *slowa)
    if wolno:
        t = uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Nowak"}])
        assert "Widzi to cały zespół" in t and ile(WierszListy) == 3
        return
    with pytest.raises(BladPamieci, match="widzi cały zespół.*pytania_zadaj"):
        uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Ania"}])
    assert ile(WierszListy) == 2


@pytest.mark.parametrize(
    "zmiana",
    [
        {"opis": "Ania ma komornika"},
        {"nazwa": "Komornik Ani"},
        {"dodaj_kolumny": ["Komornik Ani"]},
        {"zmien_kolumny": [{"kolumna": "Status", "opcje": ["nowe", "w toku", "załatwione", "komornik Ani"]}]},
    ],
)
def test_nazwa_opis_i_kolumny_wspolnej_listy_tez_tylko_ze_slow_osoby(zmiana):
    reklamacje()
    with pytest.raises(BladPamieci, match="widzi cały zespół.*pytania_zadaj"):
        uzyj(praca(OLA_DM, DM, PRYWATNE), "lista_zmien", lista="Reklamacje", **zmiana)
    assert "omornik" not in uzyj(praca(JAN), "lista_czytaj", lista="Reklamacje")
    uzyj(praca(OLA_DM, DM, "zmień to na liście reklamacji"), "lista_zmien", lista="Reklamacje", **zmiana)
    uzyj(praca(OLA_DM, DM, PRYWATNE), "lista_zmien", lista="Komornik Ani" if "nazwa" in zmiana else "Reklamacje",
         klucz=[])  # fmt: skip


def test_kazdy_zapis_na_liste_pyta_o_slowa_takze_poza_narzedziami_list():
    reklamacje()
    w = listy.znajdz(OLA_DM, DM, "Reklamacje")
    podane = listy.z_obiektow(w.kolumny, [{"Klient": "Ania"}])
    with pytest.raises(BladPamieci, match="widzi cały zespół"):
        listy.zapisz(OLA_DM, w, podane, slowa=[PRYWATNE])
    assert ile(WierszListy) == 2


def test_nazwa_dzialu_osoby_to_nie_wskazanie_listy():
    uzyj(praca(OLA), "lista_zaloz", nazwa="Stan magazynu", kolumny=["Co"])
    with pytest.raises(BladPamieci, match="nie wskazała"):
        uzyj(praca(OLA_DM, DM, PRYWATNE), "lista_zapisz", lista="Stan magazynu", wiersze=[{"Co": "komornik"}])


def test_na_kanale_w_aplikacji_i_na_wlasnej_liscie_bez_dodatkowych_slow():
    reklamacje()
    for g, m in ((OLA, KANAL), (Gdzie(WLASCICIEL, "slack:T1"), None)):
        uzyj(praca(g, m, PRYWATNE), "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Nowak"}])
    uzyj(praca(OLA_DM, DM), "lista_zaloz", nazwa="Moje", kolumny=["A"])
    t = uzyj(praca(OLA_DM, DM, PRYWATNE), "lista_zapisz", lista="Moje", wiersze=[{"A": "x"}])
    assert "zespół" not in t
    uzyj(praca(OLA_DM, DM, PRYWATNE), "lista_zapisz", lista="Reklamacje", usun=[1])  # usunięcie nic nie ujawnia


ZAMKNIETA = replace(OLA, widzowie=("slack:T1:UOLA", "slack:T1:UJAN"))
KANAL_ZAMKNIETY = Miejsce("slack", "T1", "G1", "1.1")


@pytest.mark.parametrize(
    ("slowa", "wolno"),
    [
        (["Ania ma zajęcie komornicze, przypomnij nam w piątek"], False),
        (["Ania's pay is being garnished, remind us on Friday"], False),
        (["dopisz do reklamacji Nowaka"], True),
        (["add Nowak to the Reklamacje list"], True),
        (["and Kowalska, 120", "add Nowak to the list"], True),
    ],
)
def test_z_zamknietego_kanalu_na_wspolna_liste_tylko_ze_slow_osoby(slowa, wolno):
    reklamacje()
    p = praca(ZAMKNIETA, KANAL_ZAMKNIETY, *slowa)
    if wolno:
        t = uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Nowak"}])
        assert "Widzi to cały zespół" in t and ile(WierszListy) == 3
        return
    with pytest.raises(BladPamieci, match="rozmowa zamknięta.*pytania_zadaj.*lista_zaloz") as e:
        uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Ania"}])
    assert "zakres osoba" not in str(e.value) and ile(WierszListy) == 2
    # podana droga naprawdę działa: osobna lista tej rozmowy, której reszta zespołu nie widzi
    uzyj(p, "lista_zaloz", nazwa="Sprawy kadrowe", kolumny=["Kto"], wiersze=[{"Kto": "Ania"}])
    assert nazwy(OLA) == ["Reklamacje"]


@pytest.mark.parametrize("g_m", [(OLA_DM, DM), (ZAMKNIETA, KANAL_ZAMKNIETY)])
def test_klikniecie_na_karcie_pytan_wskazuje_liste_albo_zostawia_wpis_tutaj(g_m):
    """Kliknięta odpowiedź przychodzi w poleceniu, nie w słowach osoby."""
    reklamacje()

    def po(odpowiedz, *slowa):
        pytanie = pytania.Pytanie("Zapisać na wspólną listę Reklamacje?", ("Tak, na listę Reklamacje", odpowiedz))
        a = pytania.Ankieta("a", (pytanie,), "slack:T1:UOLA", OLA.osoba, 0.0, [odpowiedz], zadanie=PRYWATNE)
        return praca(*g_m, *slowa, zadanie=pytania.polecenie_wznowienia(a))

    wpis = {"lista": "Reklamacje", "wiersze": [{"Klient": "Nowak"}]}
    for nie in ("Nie, tylko dla mnie", "Nie, zostaw to tutaj"):
        with pytest.raises(BladPamieci, match="nie wskazała"):
            uzyj(po(nie, PRYWATNE, "dopisz do reklamacji Nowaka"), "lista_zapisz", **wpis)
    with pytest.raises(BladPamieci, match="nie wskazała"):  # zleca ktoś inny: słów osoby nie ma
        uzyj(po("Tak, na listę Reklamacje"), "lista_zapisz", **wpis)
    assert ile(WierszListy) == 2
    uzyj(po("Tak, na listę Reklamacje", PRYWATNE), "lista_zapisz", **wpis)
    assert ile(WierszListy) == 3


PL = "Dopisać „Nowak, 230 zł” do wspólnej listy „Reklamacje”, którą widzi cały zespół?"
EN = 'Add "Nowak, 230 zł" to the Reklamacje list, which the whole team can see?'
OPCJE_PL = ("Tak, na listę Reklamacje", "Nie, tylko dla mnie")
OPCJE_EN = ("Yes, on the Reklamacje list", "No, just for me")
SAMO_TAK = ("Tak, popraw", "Nie, zostaw jak jest")


def po_karcie(g, m, pytanie, opcje, *, klik="", napisal="", prosba="popraw Nowaka, ma być 230 zł", drugie=()):
    karta = tuple(pytania.Pytanie(q, tuple(o)) for q, o in ((pytanie, opcje), *drugie))
    odpowiedzi = [klik] if klik else [pytania.W_WIADOMOSCI] * len(karta)
    a = pytania.Ankieta("a", karta, "slack:T1:UOLA", OLA.osoba, 0.0, odpowiedzi, zadanie=prosba, napisal=napisal)
    return praca(g, m, pytania.slowa_czlowieka(a, prosba), prosba, zadanie=pytania.polecenie_wznowienia(a))


def czy_zapisal(p, lista="Reklamacje"):
    try:
        uzyj(p, "lista_zapisz", lista=lista, wiersze=[{"Klient": "Nowak"}])
    except BladPamieci as e:
        assert "nie wskazała" in str(e)
        return False
    return True


@pytest.mark.parametrize("g_m", [(OLA_DM, DM), (ZAMKNIETA, KANAL_ZAMKNIETY)])
@pytest.mark.parametrize(("pytanie", "opcje"), [(PL, OPCJE_PL), (PL, SAMO_TAK), (EN, OPCJE_EN), (EN, ("Yes", "No"))])
def test_wpisane_tak_i_nie_znaczy_to_samo_co_klikniecie(g_m, pytanie, opcje):
    reklamacje()
    tak, nie = opcje
    for zgoda in ("tak", "Tak, popraw", "ok", "jasne", "yes", "Yes please!", "sure"):
        assert czy_zapisal(po_karcie(*g_m, pytanie, opcje, napisal=zgoda)), zgoda
        assert czy_zapisal(po_karcie(*g_m, pytanie, opcje, klik=zgoda)), zgoda  # wpisane w polu na karcie
    assert czy_zapisal(po_karcie(*g_m, pytanie, opcje, klik=tak))
    byla = "dopisz do reklamacji Nowaka"  # odmowa jest nowsza niż prośba, która nazwała listę
    for odmowa in ("nie", "no thanks", "tak, ale tylko u mnie", "yes but just for me"):
        assert not czy_zapisal(po_karcie(*g_m, pytanie, opcje, napisal=odmowa, prosba=byla)), odmowa
        assert not czy_zapisal(po_karcie(*g_m, pytanie, opcje, klik=odmowa, prosba=byla)), odmowa
    assert not czy_zapisal(po_karcie(*g_m, pytanie, opcje, klik=nie, prosba=byla))


@pytest.mark.parametrize(
    "napisal",
    [
        "zrob excela z kosztow: prad 420, woda 85, smieci 130",
        "tak, i wyślij to Ani mailem",
        "tak?",
        "tak, ale bez kwoty",
        "ok, a kiedy przyjdzie paczka",
        "> tak",
        "---------- Przekazana wiadomość (od: Jan) ----------\ntak",
    ],
)
def test_inna_prosba_i_zastrzezenie_przy_karcie_nie_otwieraja_listy(napisal):
    reklamacje()
    for opcje in (OPCJE_PL, SAMO_TAK):
        assert not czy_zapisal(po_karcie(OLA_DM, DM, PL, opcje, napisal=napisal))


@pytest.mark.parametrize(
    "pytanie",
    [
        "Czy chodzi o pokój 14?",
        "Dopisać do listy „Reklamacje”?",  # nie mówi, że widzi ją zespół
        "Dopisać „zespół widzi reklamacje” do listy Reklamacje?",  # mówi to tylko treść wpisu
        "Cały zespół zobaczy: „Nowak, 230 zł”. Zapisać?",  # nie mówi, na której liście
        "Dopisać „Reklamacja Nowaka” do listy Zwroty, którą widzi cały zespół?",
        "Dopisać do listy: Reklamacja Nowaka? Zobaczy to cały zespół.",
        "Dopisać do listy Reklamacje w hotelach, którą widzi cały zespół?",
        "Dopisać do listy Reklamacje, którą widzi cały zespół, czy zostawić u Ciebie?",
        "Dopisać do listy Reklamacje tak, żeby zespół tego nie widział?",
        "Wysłać do zespołu wiadomość, że reklamacja Nowaka jest załatwiona?",
    ],
)
def test_tak_dotyczy_tylko_listy_o_ktora_pytala_karta(pytanie):
    reklamacje()
    for opcje in (SAMO_TAK, ("Tak", "Nie")):
        assert not czy_zapisal(po_karcie(OLA_DM, DM, pytanie, opcje, napisal="tak"))
        assert not czy_zapisal(po_karcie(OLA_DM, DM, pytanie, opcje, klik="Tak"))


def test_liste_moze_nazwac_sama_odpowiedz_a_przy_kilku_pytaniach_wpisane_tak_nie_jest_zgoda():
    reklamacje()
    cale = "Cały zespół zobaczy: „Nowak, 230 zł”. Zapisać?"
    assert czy_zapisal(po_karcie(OLA_DM, DM, cale, OPCJE_PL, napisal="tak"))
    drugie = (("Który pokój?", ("12", "14")),)
    assert not czy_zapisal(po_karcie(OLA_DM, DM, PL, OPCJE_PL, napisal="tak", drugie=drugie))


@pytest.mark.parametrize(
    ("pytanie", "opcje", "zgoda", "co_innego"),
    [
        (PL, OPCJE_PL, ("dopisz", "Dopisz to, proszę", "tak, popraw"), ("popraw", "zmień", "zmień to", "change it")),
        (EN, OPCJE_EN, ("add it", "Add it please", "go ahead"), ("change it", "fix it please", "popraw")),
        (PL, SAMO_TAK, ("popraw", "tak"), ("zmień",)),
        (PL.replace("Nowak", "popraw Nowak"), OPCJE_PL, ("dopisz",), ("popraw",)),  # „popraw” to treść wpisu
        (EN, ("Yes, don't change it", "No"), ("yes",), ("change it",)),
    ],
)
def test_sam_czasownik_jest_zgoda_tylko_na_te_sama_czynnosc(pytanie, opcje, zgoda, co_innego):
    reklamacje()
    for t in zgoda:
        assert czy_zapisal(po_karcie(OLA_DM, DM, pytanie, opcje, napisal=t)), t
    for t in co_innego:
        assert not czy_zapisal(po_karcie(OLA_DM, DM, pytanie, opcje, napisal=t)), t
        assert not czy_zapisal(po_karcie(OLA_DM, DM, pytanie, opcje, klik=t)), t
        # To nie odmowa: gdy osoba sama nazwała listę, jej słowa dalej wystarczą.
        assert czy_zapisal(po_karcie(OLA_DM, DM, pytanie, opcje, napisal=t, prosba="dopisz do reklamacji Nowaka")), t


def test_wpisane_tak_nie_otwiera_innej_listy():
    reklamacje()
    uzyj(praca(OLA), "lista_zaloz", nazwa="Zwroty", kolumny=["Klient"])
    p = po_karcie(OLA_DM, DM, PL, OPCJE_PL, napisal="tak")
    assert not czy_zapisal(p, "Zwroty") and czy_zapisal(p)


@pytest.mark.parametrize(
    ("g_m", "slowa", "przyciski"),
    [
        ((OLA_DM, DM), "Ania has a wage garnishment, remind me on Friday", OPCJE_EN),
        ((OLA_DM, DM), PRYWATNE, OPCJE_PL),
        ((ZAMKNIETA, KANAL_ZAMKNIETY), "remind us about this on Friday", (OPCJE_EN[0], "No, keep it here")),
        ((ZAMKNIETA, KANAL_ZAMKNIETY), PRYWATNE, (OPCJE_PL[0], "Nie, zostaw to tutaj")),
    ],
)
def test_gotowe_odpowiedzi_na_karcie_sa_w_jezyku_osoby_i_dzialaja(g_m, slowa, przyciski):
    reklamacje()
    with pytest.raises(BladPamieci) as e:
        uzyj(praca(*g_m, slowa), "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Ania"}])
    assert f"„{przyciski[0]}” i „{przyciski[1]}”" in str(e.value)
    pytanie = EN if przyciski[0] == OPCJE_EN[0] else PL
    assert czy_zapisal(po_karcie(*g_m, pytanie, przyciski, klik=przyciski[0], prosba=slowa))
    assert not czy_zapisal(po_karcie(*g_m, pytanie, przyciski, klik=przyciski[1], prosba=slowa))


def test_nowa_lista_z_rozmowy_prywatnej_jest_zespolu_tylko_gdy_osoba_tak_chce():
    premia = praca(OLA_DM, DM, "policz premię dla zespołu: Ania 2000, Bartek 3000")
    uzyj(premia, "lista_zaloz", nazwa="Premie", kolumny=["Kto"], wiersze=[{"Kto": "Ania"}])
    assert nazwy(JAN) == []
    uzyj(premia, "lista_zmien", lista="Premie", dla_zespolu=True)
    assert nazwy(JAN) == []
    for nr, prosba in enumerate(("zrób wspólną listę wydatków dla zespołu", "make a shared expense list for the team")):
        uzyj(praca(OLA_DM, DM, prosba), "lista_zaloz", nazwa=f"Wydatki {nr}", kolumny=["Co"])
    assert sorted(nazwy(JAN)) == ["Wydatki 0", "Wydatki 1"]


DLUGIE = "Przejrzyj pocztę z ostatniej doby i wybierz wiadomości od klientów. " * 5


@pytest.mark.parametrize("g_m", [(OLA_DM, DM), (ZAMKNIETA, KANAL_ZAMKNIETY)])
@pytest.mark.parametrize(
    ("slowa", "zadanie", "wolno"),
    [
        ((), "Przejrzyj pocztę i dopisz nowe reklamacje", True),
        (("codziennie o 9 dopisuj z poczty na listę reklamacji",), "Przejrzyj pocztę", True),
        (("every day at 9 add new complaints to the list",), "Check the mail", True),
        ((), DLUGIE + "Nowe sprawy dopisz do listy Reklamacje.", True),  # długa instrukcja to nie wklejony materiał
        ((), "Przejrzyj pocztę\nWybierz ważne\nDopisz do reklamacji\nPodsumuj", True),
        ((), "Przejrzyj pocztę i podsumuj ją", False),
        (("codziennie o 9 podsumuj mi pocztę",), DLUGIE, False),
    ],
)
def test_stale_zadanie_dopisuje_do_listy_z_jego_polecenia(g_m, slowa, zadanie, wolno):
    reklamacje()
    p = praca(*g_m, *slowa, rutyna=7, zadanie=zadanie)
    wpis = {"lista": "Reklamacje", "wiersze": [{"Klient": "Nowak"}]}
    if wolno:
        uzyj(p, "lista_zapisz", **wpis)
    else:
        with pytest.raises(BladPamieci, match="nie wskazała"):
            uzyj(p, "lista_zapisz", **wpis)
    assert ile(WierszListy) == 2 + wolno


def test_lista_z_zamknietej_rozmowy_jest_tylko_w_niej():
    zamknieta = replace(OLA, widzowie=("slack:T1:UOLA", "slack:T1:UJAN"))
    t = reklamacje(praca(zamknieta, Miejsce("slack", "T1", "G1", "1.1")))
    assert "tej zamkniętej rozmowy" in t
    assert nazwy(replace(JAN, widzowie=zamknieta.widzowie), Miejsce("slack", "T1", "G1", "7.7")) == ["Reklamacje"]
    assert nazwy(OLA) == nazwy(JAN) == nazwy(OLA_DM, DM) == []
    with pytest.raises(BladPamieci, match="zamkniętej rozmowie"):
        uzyj(praca(OLA_DM, DM), "lista_czytaj", lista="Reklamacje")


def test_osoby_spoza_zespolu_i_inny_zespol_nie_widza_niczego():
    reklamacje()
    obcy = replace(JAN, zewnetrzna=True)
    assert nazwy(obcy) == [] and listy.do_kontekstu(obcy, KANAL) is None
    assert nazwy(Gdzie("slack:T2:UX", "slack:T2")) == []
    assert nazwy(Gdzie(WLASCICIEL)) == ["Reklamacje"]  # w aplikacji właściciel widzi listy zespołu


def test_prywatna_lista_wlasciciela_jest_ta_sama_w_aplikacji_i_w_slacku(monkeypatch):
    monkeypatch.setattr(pamiec_md, "wlasciciel", lambda *_a: [Gdzie(WLASCICIEL), OLA])
    uzyj(praca(OLA_DM, DM, "tylko dla mnie"), "lista_zaloz", nazwa="Wydatki", kolumny=["Co"], zakres="osoba")
    assert nazwy(Gdzie(WLASCICIEL), None) == ["Wydatki"] and nazwy(JAN_DM, DM) == []


def test_kontekst_mowi_jakie_listy_juz_sa():
    assert listy.do_kontekstu(OLA, KANAL) is None
    reklamacje()
    t = listy.do_kontekstu(JAN, KANAL)
    assert "„Reklamacje” (2 wiersze; Klient, Kwota, Data, Status, Pilne)" in t and "\n" not in t
    for i in range(20):
        uzyj(praca(OLA), "lista_zaloz", nazwa=f"Lista {i}", kolumny=["A"])
    t = listy.do_kontekstu(JAN, KANAL)
    assert "i 9 innych" in t and len(t) < 1200


def test_w_przegladzie_i_bez_prawa_zapisu_nie_zmienia():
    n = {x.nazwa: x for x in narzedzia.NARZEDZIA if x.nazwa.startswith("lista_")}
    czyta = praca(OLA, zapis=False)
    assert n["lista_czytaj"].dostepne(czyta) and not n["lista_zapisz"].dostepne(czyta)
    assert not n["lista_czytaj"].dostepne(praca(OLA, przeglad=True))


# --- zmiana listy i cofanie -------------------------------------------------------------------------------------------


def test_kolumny_mozna_zmienic_a_dane_zostaja():
    reklamacje()
    p = praca(OLA)
    t = uzyj(
        p,
        "lista_zmien",
        lista="Reklamacje",
        nazwa="Skargi",
        dodaj_kolumny=[{"nazwa": "Kto prowadzi"}],
        zmien_kolumny=[{"kolumna": "Status", "nazwa": "Stan", "opcje": ["nowe", "załatwione", "odrzucone"]}],
        usun_kolumny=["Pilne"],
    )
    assert "nazwa „Skargi”" in t and "lista_cofnij" in t
    assert sql("SELECT * FROM lista", p, "Skargi").splitlines()[1].startswith("1 | Łąkowa Zofia | 1230.5 | 2026-12-03")
    assert sql('SELECT "Stan" FROM lista WHERE "Kto prowadzi" IS NULL', p, "Skargi").splitlines()[1:] == [
        "nowe",
        "załatwione",
    ]
    with pytest.raises(BladPamieci, match=r"wiersz 1: „Łąkowa Zofia”"):  # nic nie ginie po cichu
        uzyj(p, "lista_zmien", lista="Skargi", zmien_kolumny=[{"kolumna": "Klient", "typ": "liczba"}])
    uzyj(p, "lista_cofnij", lista="Skargi")
    assert "Pilne (tak/nie)" in uzyj(p, "lista_czytaj") and "| tak" in uzyj(p, "lista_czytaj", lista="Reklamacje")


def test_cofanie_idzie_krok_po_kroku_az_do_stanu_z_poczatku():
    reklamacje()
    p = praca(OLA)
    przed = sql("SELECT * FROM lista")
    uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Trzeci"}, {"_wiersz": 1, "Kwota": 5}])
    po = sql('SELECT "Klient", "Kwota" FROM lista')
    uzyj(p, "lista_zapisz", lista="Reklamacje", usun=[1, 3])
    assert "usunięte" in uzyj(p, "lista_cofnij", lista="Reklamacje")
    assert sql('SELECT "Klient", "Kwota" FROM lista') == po
    uzyj(p, "lista_cofnij", lista="Reklamacje")
    assert sql("SELECT * FROM lista") == przed
    with pytest.raises(BladPamieci, match="nie ma już zmian"):
        uzyj(p, "lista_cofnij", lista="Reklamacje")
    t = uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Czwarty"}])
    assert "(nr 4)" in t  # numer usuniętego wiersza nie wraca do kogoś innego


def test_odczyt_mowi_co_sie_ostatnio_zmienilo_wiec_wiadomo_co_cofnac():
    reklamacje()
    assert "Ostatnie zmiany" not in uzyj(praca(OLA), "lista_czytaj", lista="Reklamacje")
    uzyj(praca(OLA), "lista_zapisz", lista="Reklamacje", wiersze=[{"_wiersz": 1, "Kwota": 5}])
    uzyj(praca(JAN), "lista_zapisz", lista="Reklamacje", usun=[2])
    t = uzyj(praca(OLA), "lista_czytaj", lista="Reklamacje")
    ostatnie = t.split("od najnowszej:\n")[1].splitlines()
    assert "Jan: usunięte: 1 wiersz (nr 2)" in ostatnie[0]
    assert "Ola: " in ostatnie[1] and "→ 5" in ostatnie[1] and "lista_cofnij" in ostatnie[2]
    uzyj(praca(OLA), "lista_cofnij", lista="Reklamacje")
    assert "Jan: usunięte" not in uzyj(praca(OLA), "lista_czytaj", lista="Reklamacje")


def test_usunieta_lista_wraca_a_po_30_dniach_znika_na_dobre():
    reklamacje()
    p = praca(OLA)
    uzyj(p, "lista_zmien", lista="Reklamacje", usun_liste=True)
    assert nazwy(OLA) == []
    assert "Reklamacje" in uzyj(p, "lista_cofnij", lista="Reklamacje") and nazwy(OLA) == ["Reklamacje"]
    uzyj(p, "lista_zmien", lista="Reklamacje", usun_liste=True)
    assert listy.porzadki() == 0 and ile(WierszListy) == 2
    assert listy.porzadki(datetime.now(UTC) + timedelta(days=31)) == 1
    assert ile(Lista) == ile(WierszListy) == ile(ZmianaListy) == 0


def test_porzadki_nie_ruszaja_listy_ktorej_nikt_nie_usunal():
    reklamacje()
    uzyj(praca(OLA), "lista_zapisz", lista="Reklamacje", usun=[1])
    assert listy.porzadki(datetime.now(UTC) + timedelta(days=400)) == 0
    assert ile(WierszListy) == 1 and ile(ZmianaListy) == 0


def test_usun_moje_dane_zabiera_prywatne_a_zostawia_zespolowe():
    reklamacje()
    uzyj(praca(OLA_DM, DM), "lista_zaloz", nazwa="Moje", kolumny=["A"], wiersze=[{"A": "x"}])
    uzyj(praca(JAN_DM, DM), "lista_zaloz", nazwa="Jana", kolumny=["A"])
    with sesja() as s:
        assert listy.usun_osoby(s, [OLA.osoba]) == 1
    assert nazwy(OLA_DM, DM) == ["Reklamacje"] and set(nazwy(JAN_DM, DM)) == {"Reklamacje", "Jana"}
    assert ile(WierszListy) == 2


# --- zapytania --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "zapytanie",
    [
        "DELETE FROM lista",
        "DROP TABLE Reklamacje",
        "UPDATE Reklamacje SET Kwota = 0",
        "ATTACH 'x.db' AS x",
        "PRAGMA database_list",
        "SELECT load_extension('x')",
        "SELECT 1; SELECT 2",
        "",
        "VACUUM INTO 'kopia.db'",
    ],
)
def test_zapytanie_tylko_czyta(zapytanie, tmp_path):
    reklamacje()
    if zapytanie:
        with pytest.raises(BladPamieci):
            sql(zapytanie)
    assert ile(WierszListy) == 2 and not list(tmp_path.glob("*.db"))


def test_literowka_w_kolumnie_to_blad_z_nazwami_a_nie_pusty_wynik():
    reklamacje()
    with pytest.raises(BladPamieci, match='"Klient", "Kwota"'):
        sql('SELECT "Kwtoa" FROM lista')
    assert sql("SELECT * FROM lista WHERE \"Klient\" = 'x'") == "Żaden wiersz nie pasuje."


def test_polskie_litery_w_szukaniu_i_kolejnosci():
    p = praca(OLA)
    uzyj(
        p,
        "lista_zaloz",
        nazwa="Osoby",
        kolumny=["Imię"],
        wiersze=[{"Imię": x} for x in ("Zofia", "Łucja", "Ewa", "Lena")],
    )
    assert sql('SELECT "Imię" FROM lista ORDER BY 1', p, "Osoby").splitlines()[1:] == ["Ewa", "Lena", "Łucja", "Zofia"]
    assert sql('SELECT "Imię" FROM lista WHERE "Imię" LIKE \'łu%\'', p, "Osoby").splitlines()[1:] == ["Łucja"]
    assert sql('SELECT upper("Imię") FROM lista WHERE lower("Imię") = \'łucja\'', p, "Osoby").splitlines()[1] == "ŁUCJA"


@pytest.mark.parametrize(
    ("wzor", "tekst", "znak", "pasuje"),
    [
        ("%ka%", "Łąka i las", "", True),
        ("a%b%c", "a1b2c", "", True),
        ("a%b%c", "a1c2b", "", False),
        ("a_c", "abc", "", True),
        ("%ab", "abab", "", True),
        ("50!%", "50%", "!", True),
        ("50!%", "500", "!", False),
        ("", "", "", True),
        ("%", "a\nb", "", True),
    ],
)
def test_like(wzor, tekst, znak, pasuje):
    assert listy._like(wzor, tekst, znak) is pasuje


def test_dlugie_zapytanie_samo_sie_konczy(monkeypatch):
    monkeypatch.setattr(listy, "LIMIT_ZAPYTANIA_S", 0.3)
    reklamacje()
    start = time.monotonic()
    with pytest.raises(BladPamieci, match="uprość"):
        sql("WITH RECURSIVE x(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM x) SELECT count(*) FROM x")
    assert not listy._like("%a" * 30 + "b", "a" * 4000)
    assert time.monotonic() - start < 5


def test_zapytanie_laczy_dwie_listy_ale_nie_siega_do_cudzej():
    reklamacje()
    uzyj(
        praca(JAN),
        "lista_zaloz",
        nazwa="Opiekunowie klientów",
        kolumny=["Klient", "Kto"],
        wiersze=[{"Klient": "nowak", "Kto": "Jan"}],
    )
    uzyj(praca(JAN_DM, DM), "lista_zaloz", nazwa="Prywatna", kolumny=["A"], wiersze=[{"A": "sekret"}])
    t = sql('SELECT l."Klient", o."Kto" FROM lista l JOIN "Opiekunowie klientów" o ON o."Klient" = l."Klient"')
    assert t.splitlines()[1:] == ["Nowak | Jan"]
    with pytest.raises(BladPamieci, match="no such table"):
        sql('SELECT * FROM "Prywatna"')


def test_lista_o_nazwie_lista_nie_podszywa_sie_pod_inna():
    reklamacje()
    p = praca(OLA)
    uzyj(p, "lista_zaloz", nazwa="Lista", kolumny=["A"], wiersze=[{"A": "z listy Lista"}])
    assert sql("SELECT count(*) FROM lista").splitlines()[1] == "2"
    assert sql("SELECT A FROM lista", p, "Lista").splitlines()[1] == "z listy Lista"


def test_ta_sama_kolumna_nie_wychodzi_dwa_razy_a_rozne_o_tej_samej_nazwie_zostaja():
    reklamacje()
    assert sql("SELECT _wiersz, * FROM lista").splitlines()[0].count("_wiersz") == 1
    assert sql('SELECT "Klient" AS a, "Kwota" AS a FROM lista').splitlines()[0] == "a | a"


def test_dlugi_wynik_mowi_ze_jest_wiecej():
    uzyj(praca(OLA), "lista_zaloz", nazwa="Dużo", kolumny=["A"], wiersze=[{"A": f"w{i}"} for i in range(250)])
    t = sql("SELECT * FROM lista", lista="Dużo")
    assert "pokazane pierwsze 200" in t
    t = uzyj(praca(OLA), "lista_czytaj", lista="Dużo")
    assert "Ostatnie wiersze" in t and "250 | w249" in t and "w100" not in t


# --- Excel ------------------------------------------------------------------------------------------------------------


def test_excel_ma_prawdziwe_liczby_i_daty_a_numery_zostaja_tekstem():
    p = praca(OLA)
    uzyj(
        p,
        "lista_zaloz",
        nazwa="Faktury",
        kolumny=[
            "Konto",
            {"nazwa": "Kwota", "typ": "kwota"},
            {"nazwa": "Sztuk", "typ": "liczba"},
            {"nazwa": "Data", "typ": "data"},
        ],
        wiersze=[
            {"Konto": "00123456789", "Kwota": "0,10", "Sztuk": 3, "Data": "2026-12-01"},
            {"Konto": "=1+1", "Kwota": "0,20", "Sztuk": 4, "Data": None},
        ],
    )
    t = uzyj(p, "lista_czytaj", lista="Faktury", plik="faktury", sumy=["Kwota", "Sztuk"])
    assert "faktury.xlsx, 2 wiersze" in t and "Kwota: 0,30" in t
    ark = load_workbook(pliki.znajdz("faktury.xlsx", p.katalogi())).active
    w = [[c.value for c in r] for r in ark.iter_rows()]
    assert w[0] == ["Konto", "Kwota", "Sztuk", "Data"]
    assert ark.sheet_properties.pageSetUpPr.fitToPage and (ark.page_setup.fitToWidth, ark.page_setup.fitToHeight) in {
        (1, 0),
        (None, 0),
    }
    assert w[1][:3] == ["00123456789", 0.1, 3] and w[1][3].date() == date(2026, 12, 1)
    assert w[2][0] == "=1+1" and ark["A3"].data_type == "s"
    with pytest.raises(BladPamieci, match="nie liczba"):
        uzyj(p, "lista_czytaj", lista="Faktury", plik="b", sumy=["Konto"])


def arkusz(sciezka, wiersze):
    b = Workbook()
    for w in wiersze:
        b.active.append(w)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    b.save(sciezka)


def test_lista_z_excela_poznaje_typy_i_nie_kasuje_pustymi_komorkami(tmp_path):
    p = praca(OLA, wejscie=tmp_path / "wejscie")
    arkusz(
        tmp_path / "wejscie" / "klienci.xlsx",
        [
            ["NIP", "Klient", "Obrót", "Od kiedy", "Stały"],
            ["5250007738", "Zielony Dom", 1200.5, datetime(2025, 3, 1), "tak"],  # noqa: DTZ001
            ["0123456789", "Kwiaciarnia", 90, datetime(2026, 1, 15), "nie"],  # noqa: DTZ001
        ],
    )
    t = uzyj(p, "lista_zaloz", nazwa="Klienci", plik="klienci.xlsx", klucz=["NIP"])
    assert "NIP, Klient, Obrót (liczba), Od kiedy (data), Stały (tak/nie)" in t and "2 wiersze" in t
    arkusz(
        tmp_path / "wejscie" / "nowe.xlsx",
        [["nip", "Obrót", "Klient", "Miasto"], ["0123456789", 95, None, "Kielce"], ["7770000001", 5, "Trzeci", ""]],
    )
    t = uzyj(p, "lista_zapisz", lista="Klienci", plik="nowe.xlsx")
    assert "dopisane: 1 wiersz" in t and "90 → 95" in t and "nie wczytałem: Miasto" in t
    assert sql('SELECT "Klient" FROM lista WHERE "NIP" = \'0123456789\'', p, "Klienci").splitlines()[1] == "Kwiaciarnia"


# --- baza -------------------------------------------------------------------------------------------------------------


def _wroc_do_0018():
    cfg = Config()
    cfg.set_main_option("script_location", str(KORZEN / "migrations"))
    cfg.set_main_option("sqlalchemy.url", config.ustawienia().url_bazy.replace("%", "%%"))
    command.downgrade(cfg, "0018")


def test_migracja_w_dol_i_w_gore():
    _wroc_do_0018()
    assert not {"listy", "listy_wiersze", "listy_zmiany"} & set(inspect(silnik()).get_table_names())
    migruj()
    assert {"listy", "listy_wiersze", "listy_zmiany"} <= set(inspect(silnik()).get_table_names())


def test_bez_tabel_kontekst_nie_wywraca_zlecenia():
    _wroc_do_0018()
    assert listy.do_kontekstu(OLA, KANAL) is None
