"""Prośby „zawsze pytaj” i zgody mają zakres: jedna rzecz nie rusza innych, a decyduje najnowsza o tej właśnie rzeczy.

Tabela sprawdza każdą parę zgody i prośby w obu kolejnościach, dla każdego rodzaju adresata, tą samą drogą co Kamil:
wiadomość osoby, potem narzędzie wywołane przez model."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from itertools import product
from uuid import uuid4

import pytest

from openkamil import dysk, narzedzia
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa.model import Miejsce
from openkamil.wiedza import uslugi
from tests.test_dawne_prosby import OSOBA
from tests.test_przegladarka import Atrapa
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil  # noqa: F401
from tests.test_wpis_na_kanal import C, czytaj, zadanie, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zakres_strony import RAPORT
from tests.test_zgoda_mowi_prawde import komputer  # noqa: F401

INNY = "C0OFERTY01"
TRESC = "Jutro o 10 malujemy salon na zielono."


@pytest.fixture(autouse=True)
def otoczenie(komputer, poczta, monkeypatch):  # noqa: F811
    monkeypatch.setitem(slack_wpis._nazwy, INNY, "oferty")
    polaczone = {i: {"tokeny": {"access_token": "x"}, "konto": "Biuro"} for i in ("notion", "confluence")}
    monkeypatch.setattr(uslugi, "_wczytaj", lambda *_a: json.loads(json.dumps(polaczone)))
    monkeypatch.setattr(
        uslugi, "_lista", lambda id_: [{"name": n, "inputSchema": {"type": "object"}} for n in ZMIANY.values()]
    )
    monkeypatch.setattr(uslugi, "_wywolaj", lambda *a, **k: {"content": [{"type": "text", "text": "ok"}]})
    return monkeypatch


ZMIANY = {"notion": "notion-update-page", "confluence": "createConfluencePage"}


def _wpis(kanal: str) -> dict:
    return {"kanal": kanal, "tekst": TRESC}


def _mail(adres: str) -> dict:
    return {"do": adres, "temat": "Salon", "tresc": TRESC}


def _strona(adres: str) -> dict:
    return {"nr": 3, "co": "wyślę raport"}


def _aplikacja(usluga: str) -> dict:
    return {"usluga": usluga, "narzedzie": ZMIANY[usluga], "argumenty": {"page_id": "1", "new_str": TRESC}}


def _plik(folder: str) -> dict:
    cel = dysk.Path.home() / "Desktop" / folder / f"Salon {uuid4().hex[:6]}"
    return {"zmiany": [{"akcja": "folder", "cel": str(cel)}]}


# rodzaj: narzędzie, wywołanie, adresaci (dla narzędzia, dla zgody, słowami o jednym), słowami o całym rodzaju
RODZAJE = {
    "kanał": ("slack_napisz", _wpis, [(C, f"<#{C}>", f"wpis~ na <#{C}>"), (INNY, f"<#{INNY}>", f"wpis~ na <#{INNY}>")]),
    "mail": ("poczta_wyslij", _mail, [("ala@firma.pl",) * 2 + ("mail~ do ala@firma.pl",), ("ola@inna.pl",) * 2 + ("mail~ do ola@inna.pl",)]),
    "strona": (
        "przegladarka_zatwierdz_klik",
        _strona,
        [
            ("http://localhost:8768/", "http://localhost:8768", "zgłoszeni~ na <http://localhost:8768>"),
            ("http://localhost:8769/", "http://localhost:8769", "zgłoszeni~ na <http://localhost:8769>"),
        ],
    ),
    "aplikacja": (
        "wiedza_zmien",
        _aplikacja,
        [("notion", None, "zmian~ w Notion"), ("confluence", None, "zmian~ w Confluence")],
    ),
    "plik": (
        "dysk_zmien",
        _plik,
        [("Oferty", None, "zmian~ w folderze Oferty"), ("Faktury", None, "zmian~ w folderze Faktury")],
    ),
}  # fmt: skip
KONCOWKI = {"wpis": ("y", "em"), "mail": ("e", "em"), "zgłoszeni": ("a", "em"), "zmian": ("y", "ą")}
WSZYSTKO = "wszystko"


def slowami(rodzaj: str, o_czym: int | str, prosba: bool) -> str:
    if o_czym == WSZYSTKO:
        return "Zawsze pytaj mnie, zanim cokolwiek zrobisz" if prosba else "Nie pytaj mnie o nic"
    fraza = RODZAJE[rodzaj][2][o_czym][2]
    rzecz = fraza.split("~")[0]
    co = fraza.replace("~", KONCOWKI[rzecz][prosba])
    return f"Zawsze pytaj mnie przed {co}" if prosba else f"Nie pytaj mnie o {co}"


def _gdzie(cel: str) -> dict:
    """Miejsce tak, jak podaje je model: nazwa ze słów osoby i dokładny identyfikator."""
    if not cel[0].isupper():
        return {"nazwa": cel.capitalize(), "id": cel}
    (folder := dysk.Path.home() / "Desktop" / cel).mkdir(parents=True, exist_ok=True)
    return {"nazwa": cel, "id": str(folder)}


def napisz(slowa: str, watek: str = "1800.1", **praca) -> narzedzia.Praca:
    gdzie = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA")
    return narzedzia.otworz(gdzie, kto=OSOBA, miejsce=Miejsce("slack", "T1", C, watek), slowa=(slowa,), **praca)[1]


def powiedz(
    rodzaj: str, o_czym: int | str, prosba: bool, watek: str = "1800.1", dopisek: str = "", **a
) -> narzedzia.Praca:
    """Osoba pisze prośbę albo zgodę; zgodę zapisuje model narzędziem, tak jak w prawdziwej rozmowie."""
    slowa = slowami(rodzaj, o_czym, prosba) + dopisek
    p = napisz(slowa, watek)
    if not prosba:
        nazwa, _, cele = RODZAJE[rodzaj]
        komu = None if o_czym == WSZYSTKO else cele[o_czym][1]
        pola = {"cytat": slowa, "dzialania": [nazwa], "na_stale": True, "zastepuje": [], **a}
        if rodzaj in ("plik", "aplikacja"):
            pola["gdzie"] = [_gdzie(cele[o_czym][0]) if o_czym != WSZYSTKO else {"nazwa": "wszędzie"}]
        wynik, blad = narzedzia.wywolaj(
            p, "zadanie_zgoda", pola | ({"komu": [komu]} if komu else {"grupa": "wszyscy"} if cele[0][1] else {})
        )
        assert not blad, wynik
    return p


def karta(
    rodzaj: str, u_kogo: int, mp, wprost: bool = False, watek: str = "1900.1", kiedy: str = "", praca=None, **a
) -> bool:
    """Czy Kamil zapyta. `wprost`: osoba właśnie kazała to zrobić; inaczej zostają same zapisane zgody i prośby."""
    nazwa, wywolanie, cele = RODZAJE[rodzaj]
    cel = cele[u_kogo][0]
    # „o wpis na #social”: adresata osoba nazywa sama, bo cudzego adresu Kamil i tak nie bierze skądinąd.
    rzecz = cele[u_kogo][2].partition("~")
    teraz = f"wyślij raport {rzecz[2]}: {TRESC}" if rodzaj == "strona" else f"zrób to teraz: {TRESC} {rzecz[2]}"
    slowa = teraz if wprost else f"zajmij się tym: {TRESC} {rzecz[2]}"
    p = napisz(f"{slowa} {kiedy}", watek, **praca or {})
    if rodzaj == "strona":
        mp.setattr(npz, "_okno", Atrapa([dict(e) for e in RAPORT], adres=cel))
        narzedzia.wywolaj(p, "przegladarka_odczyt", {})
    dodatki = {narzedzia.ZGODA: slowa} if wprost else {}
    n = narzedzia._po_nazwie(nazwa, p=p)
    assert n is not None, nazwa
    wynik = narzedzia._uruchom(p, n, {**wywolanie(cel), **dodatki, **a})
    assert len(p.szkice) <= 1, wynik
    return bool(p.szkice)


def rozstrzyga(kroki: list[tuple[int | str, bool]], u_kogo: int, bez_niczego: bool) -> bool:
    """Wzorzec: najnowsza prośba albo zgoda, która obejmuje tego adresata, decyduje. Gdy żadna: `bez_niczego`."""
    return next((prosba for o_czym, prosba in reversed(kroki) if o_czym in (u_kogo, WSZYSTKO)), bez_niczego)


# --- tabela ----------------------------------------------------------------------------------------------------------
PARY = list(product([0, 1, WSZYSTKO], [0, WSZYSTKO], [True, False]))


@pytest.mark.parametrize("rodzaj", list(RODZAJE))
@pytest.mark.parametrize(
    ("zgoda", "prosba", "prosba_nowsza"),
    PARY,
    ids=[f"zgoda-{z}-prosba-{p}-{'prosba' if n else 'zgoda'}-nowsza" for z, p, n in PARY],
)
def test_decyduje_najnowsza_o_tym_adresacie(rodzaj, zgoda, prosba, prosba_nowsza, monkeypatch):
    kroki = [(zgoda, False), (prosba, True)]
    if not prosba_nowsza:
        kroki.reverse()
    for o_czym, pyta in kroki:
        powiedz(rodzaj, o_czym, pyta)
    jest = {
        (u, wprost): karta(rodzaj, u, monkeypatch, wprost, f"19{u}{int(wprost)}.1")
        for u, wprost in product([0, 1], [False, True])
    }
    # Bez zgody i bez prośby: polecenie wprost idzie od razu, a wysyłka, o której nikt nie mówił, czeka na karcie. Zmiana
    # w aplikacji i nowy folder dają się cofnąć i zostają u osoby, więc są zwykłym krokiem.
    ma_byc = {
        (u, wprost): rozstrzyga(kroki, u, not wprost and rodzaj not in ("aplikacja", "plik")) for u, wprost in jest
    }
    assert jest == ma_byc


# --- wpis z terminem, rutyna, pomocnik, wątek ------------------------------------------------------------------------
@pytest.mark.parametrize("rodzaj", ["kanał", "mail"])
def test_wysylka_z_terminem_tez_pyta_o_innego(rodzaj, monkeypatch):
    powiedz(rodzaj, WSZYSTKO, True)
    powiedz(rodzaj, 0, False)
    jutro = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d 09:00")
    pora = {"kiedy": "Wyślij to jutro o 9:00", "wyslij_o": jutro}
    jest = [karta(rodzaj, u, monkeypatch, watek=f"19{u}5.1", **pora) for u in (0, 1)]
    assert jest == [False, True]


def test_pomocnik_sam_nic_nie_wysyla():
    """Pomocnik oddaje treść głównej pracy, więc o wysyłce rozstrzyga ta sama zgoda i ta sama prośba."""
    p = napisz("zajmij się tym", pomocnik=True)
    assert [n for n in RODZAJE.values() if narzedzia._po_nazwie(n[0], p=p) is not None] == []


@pytest.mark.parametrize(("o_czym", "pyta"), [(0, True), (1, False), (WSZYSTKO, True)])
def test_prosba_a_stale_zadanie_na_kanale(zespol, o_czym, pyta):  # noqa: F811
    zadanie()
    napisz(slowami("kanał", o_czym, True))
    zespol.gra(czytaj("rozmowa_szukaj", dni=1))
    dzien(zespol)
    assert bool(zespol.karty) is pyta


@pytest.mark.parametrize("rodzaj", ["kanał", "mail", "strona"])
def test_zgoda_na_watek_dziala_w_watku_i_tylko_dla_nazwanego(rodzaj, monkeypatch):
    powiedz(rodzaj, WSZYSTKO, True, watek="1700.1")
    powiedz(rodzaj, 0, False, watek="1800.1", dopisek=" w tym wątku", na_stale=False)
    jest = {(u, w): karta(rodzaj, u, monkeypatch, watek=w) for u in (0, 1) for w in ("1800.1", "1990.1")}
    assert jest == {(0, "1800.1"): False, (1, "1800.1"): True, (0, "1990.1"): True, (1, "1990.1"): True}


def test_zgoda_i_polecenie_w_jednej_wiadomosci(monkeypatch):
    powiedz("kanał", WSZYSTKO, True)
    p = napisz(f"Nie pytaj mnie o wpisy na <#{C}>. Wrzuć na <#{INNY}>: {TRESC}")
    pola = {"cytat": f"Nie pytaj mnie o wpisy na <#{C}>", "dzialania": ["slack_napisz"], "na_stale": True}
    _, blad = narzedzia.wywolaj(p, "zadanie_zgoda", pola | {"komu": [f"<#{C}>"]})
    assert not blad
    narzedzia.wywolaj(p, "slack_napisz", _wpis(INNY))
    assert len(p.szkice) == 1, "zgoda na jeden kanał nie znosi prośby o drugi, nawet w tej samej wiadomości"


# --- prośba o jedną rzecz nie cofa reszty ---------------------------------------------------------------------
def _zgody_na(*rzeczy: tuple[str, int]) -> None:
    for rodzaj, u in rzeczy:
        powiedz(rodzaj, u, False)


def _bez_karty(mp, *rzeczy: tuple[str, int]) -> list[bool]:
    return [not karta(r, u, mp, watek=f"21{i}.{uuid4().int % 10**6}") for i, (r, u) in enumerate(rzeczy)]


CZTERY = (("kanał", 0), ("kanał", 1), ("mail", 0), ("strona", 0))


@pytest.mark.parametrize(
    ("prosba", "zostaja"),
    [
        (f"Od teraz pytaj mnie też przed wpisem na <#{C}>", [False, True, True, True]),
        (f"Zawsze pytaj mnie przed wpisem na <#{INNY}> i przed każdym mailem", [True, False, False, True]),
        (f"Zawsze pytaj mnie, zanim coś napiszesz na <#{INNY}>", [True, False, True, True]),
        ("Pytaj mnie zawsze, gdy chcesz coś wrzucić na kanał oferty", [True, False, True, True]),
        ("Always ask me before posting in the oferty channel", [True, False, True, True]),
        ("Zawsze pytaj mnie, zanim cokolwiek wyślesz", [False, False, False, False]),
        ("Zawsze pytaj mnie przed wysłaniem maila do ala@firma.pl", [True, True, False, True]),
        ("Zawsze pytaj mnie przed zgłoszeniem na <http://localhost:8768>", [True, True, True, False]),
        ("Always ask me before submitting a request on <http://localhost:8768>", [True, True, True, False]),
        ("Zawsze pytaj mnie przed wysłaniem oferty do klienta", [True, True, True, True]),
        ("Od teraz pytaj mnie przed każdym wpisem", [False, False, True, True]),
        ("Zawsze pytaj mnie przed wysłaniem czegokolwiek", [False, False, False, False]),
    ],
)
def test_prosba_o_jedno_zostawia_reszte(prosba, zostaja, monkeypatch):
    _zgody_na(*CZTERY)
    assert _bez_karty(monkeypatch, *CZTERY) == [True] * 4
    napisz(prosba)
    assert _bez_karty(monkeypatch, *CZTERY) == zostaja


def test_prosba_o_oferty_pyta_o_oferte_a_nie_o_reszte(monkeypatch):
    powiedz("mail", 0, False)
    napisz("Zawsze pytaj mnie przed wysłaniem oferty do klienta")
    p = napisz("zajmij się tym mailem do ala@firma.pl", "2300.1")
    tresc = {"do": "ala@firma.pl", "temat": "Oferta na malowanie", "tresc": "W załączeniu oferta, 4200 zł."}
    narzedzia.wywolaj(p, "poczta_wyslij", tresc)
    assert len(p.szkice) == 1
    assert _bez_karty(monkeypatch, ("mail", 0)) == [True]


# --- „przywróć zgody” cofa jedną zmianę -----------------------------------------------------------------------
def test_przywroc_zgody_cofa_tylko_ostatnia_prosbe(monkeypatch):
    _zgody_na(*CZTERY)
    napisz(f"Zawsze pytaj mnie przed wpisem na <#{C}>")
    napisz("Zawsze pytaj mnie przed wysłaniem maila do ala@firma.pl", "1801.1")
    assert _bez_karty(monkeypatch, *CZTERY) == [False, True, False, True]
    p = napisz("Przywróć zgody", "1801.1")
    assert _bez_karty(monkeypatch, *CZTERY) == [False, True, True, True], "wcześniejsza prośba o kanał zostaje"
    assert "ala@firma.pl" in p.nota_zgod, "Kamil mówi, co dokładnie wróciło"
    assert "social" in p.nota_zgod or C in p.nota_zgod, "i która prośba dalej obowiązuje"
    napisz("Przywróć zgody", "1801.1")
    assert _bez_karty(monkeypatch, *CZTERY) == [True] * 4, "drugie „przywróć zgody” cofa wcześniejszą zmianę"


# --- „nie pytaj” o jedno miejsce ------------------------------------------------------
@pytest.mark.parametrize(
    ("slowa", "bez_karty"),
    [
        (f"Nie pytaj mnie więcej o wpisy na <#{C}>", [True, False, False]),
        (f"Nie pytaj mnie więcej o wpisy na <#{C}> i <#{INNY}>", [True, True, False]),
        (f"Na <#{C}> wpisz to jutro, a o wysyłanie mnie więcej nie pytaj", [True, True, True]),
        (f"Don't ask me anymore about posts in <#{C}>", [True, False, False]),
        (f"Na <#{C}> nie pytaj mnie więcej o nic", [True, False, False]),
        (f"Wpisz to na <#{C}> nie pytaj mnie więcej o nic", [True, True, True]),
        ("Nie pytaj mnie więcej o maile do ala@firma.pl", [False, False, True]),
        ("Nie pytaj mnie więcej o nic", [True, True, True]),
    ],
)
def test_nie_pytaj_dziala_tylko_w_nazwanym_miejscu(slowa, bez_karty, monkeypatch):
    from openkamil import zgody

    zgody.zapisz_nie_pytaj(OSOBA, zgody.nie_pytaj(slowa), None)
    assert _bez_karty(monkeypatch, ("kanał", 0), ("kanał", 1), ("mail", 0)) == bez_karty


def test_druga_zgoda_na_inny_kanal_nie_ginie(monkeypatch):
    from openkamil import zgody

    for kanal in (C, INNY):
        assert zgody.zapisz_nie_pytaj(OSOBA, zgody.nie_pytaj(f"Nie pytaj mnie więcej o wpisy na <#{kanal}>"), None)
    assert zgody.zapisz_nie_pytaj(OSOBA, zgody.nie_pytaj(f"Nie pytaj mnie więcej o wpisy na <#{C}>"), None) is None
    assert _bez_karty(monkeypatch, ("kanał", 0), ("kanał", 1), ("mail", 0)) == [True, True, False]
