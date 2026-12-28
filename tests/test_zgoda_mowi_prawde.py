"""T178, T179: to, co Kamil mówi o zgodzie, zgadza się z tym, co jest zapisane i co zrobi przy następnej rzeczy.

Te same scenariusze przechodzą przez różne narzędzia: wpis, mail, notatkę, kalendarz i plik."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta

import pytest

from openkamil import config, dysk, narzedzia, zakres, zakres_strona, zasada_pytania, zgoda_prawda, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZgodaStala
from openkamil.ekran import zgody_mac
from openkamil.rozmowa.model import Miejsce
from openkamil.wiedza import obsidian
from tests.test_rutyny import swiat, zaloz  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import ANIA, C, zadanie, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zakres_wpis import rozmowa, wpis

ZWYKLE = "Jutro o 10 malujemy salon na zielono."
UMOWA = "Podpisaliśmy umowę z nowym klientem."


def _wpis(tresc: str) -> dict:
    return {"kanal": C, "tekst": tresc}


def _mail(tresc: str) -> dict:
    return {"do": "ala@firma.pl", "temat": "Salon", "tresc": tresc}


def _notatka(tresc: str) -> dict:
    return {"notatka": "Salon.md", "tresc": tresc}


def _wydarzenie(tresc: str) -> dict:
    return {"akcja": "dodaj", "tytul": tresc, "od": "2099-01-10 10:00", "do": "2099-01-10 11:00"}


def _plik(tresc: str) -> dict:
    return {"zmiany": [{"akcja": "folder", "cel": str(dysk.Path.home() / "Desktop" / tresc.rstrip("."))}]}


# narzędzie, jak osoba nazywa taką rzecz, do kogo, wywołanie z daną treścią
RODZAJE = {
    "wpis": ("slack_napisz", "wpisy na <#C0SOCIAL01|social>", [f"<#{C}>"], _wpis),
    "mail": ("poczta_wyslij", "maile do ala@firma.pl", ["ala@firma.pl"], _mail),
    "notatka": ("obsidian_zapisz", "notatki", [], _notatka),
    "kalendarz": ("mac_kalendarz_zmien", "kalendarz", [], _wydarzenie),
    "plik": ("dysk_zmien", "pliki", [], _plik),
}
BEZ_RYZYKA = ("notatka", "kalendarz", "plik")
KAZDY = pytest.mark.parametrize("rodzaj", list(RODZAJE))


@pytest.fixture(autouse=True)
def komputer(zespol, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    (tmp_path / "dom" / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(dysk.Path, "home", classmethod(lambda cls: tmp_path / "dom"))
    kalendarze = {"kalendarze": [{"nazwa": "Praca", "konto": "", "zapis": True}], "jest": [None], "obok": [[]]}
    monkeypatch.setattr(zgody_mac, "jxa", lambda *a, **k: json.dumps(kalendarze))  # test nie rusza Kalendarza Maca
    monkeypatch.setattr(zgody_mac, "jest", lambda z: True)
    (tmp_path / "Sejf").mkdir()
    (tmp_path / "Sejf" / ".obsidian").mkdir()
    obsidian.zapisz_sejf(str(tmp_path / "Sejf"))


def zgodz(p: narzedzia.Praca, rodzaj: str, cytat: str, **a) -> str:
    nazwa, _, komu, _ = RODZAJE[rodzaj]
    gdzie = {"komu": komu} if komu else {"gdzie": [{"nazwa": "wszędzie"}]}
    pola = {"cytat": cytat, "dzialania": [nazwa], "zastepuje": [], **gdzie, **a}
    wynik, blad = narzedzia.wywolaj(p, "zadanie_zgoda", pola)
    assert not blad, wynik
    return wynik


def sam(rodzaj: str, tresc: str = ZWYKLE, p: narzedzia.Praca | None = None) -> bool:
    """Czy następna taka rzecz, w innej rozmowie i bez słowa o zgodzie, pójdzie bez karty."""
    nazwa, _, _, wywolanie = RODZAJE[rodzaj]
    p = p or replace(rozmowa(f"zrób to: {tresc}"), miejsce=Miejsce("slack", "T1", C, "1800.9"))
    a = wywolanie(tresc)
    n = narzedzia._po_nazwie(nazwa, p=p)
    assert n is not None, nazwa
    d = narzedzia._dzialanie(p, n, a)
    if d is not None and d.skutek is not None and not d.skutek.ryzyko:  # zwykły krok: robi, chyba że osoba kazała pytać
        moja = z.zgoda if (z := zakres.pasujacy(p, n)) is not None else None
        if zakres.zastrzezony_krok(p, n, a, d) is not None or zasada_pytania.przed_karta(p, n, a, d, moja) is not None:
            return False
        return zgody.ocen(d).sam
    o = zakres.ocen(p, n, a, d)
    return o is not None and o.zakres is not None and not o.poza


def bez_pytania(rodzaj: str, reszta: str = "") -> str:
    return f"nie pytaj mnie o {RODZAJE[rodzaj][1]}{reszta}"


def obiecane(p: narzedzia.Praca) -> list[str]:
    return [zakres.zdanie(z) for z in zakres.lista(p)]


# --- T178: zgoda ogólna i zgoda stałego zadania -----------------------------------------------------------------------
@KAZDY
@pytest.mark.parametrize("reszta", ["", " minus umowy", ", oprócz umów"], ids=["bez wyjątku", "minus", "oprócz"])
def test_ogolne_slowa_daja_ogolna_zgode_choc_model_podal_stale_zadanie(rodzaj, reszta):
    id_, slowa = zadanie(), bez_pytania(rodzaj, reszta)
    p = rozmowa(slowa)
    zgodz(p, rodzaj, slowa, stale_zadanie=id_)
    assert sam(rodzaj)
    assert sam(rodzaj, UMOWA) is not bool(reszta)
    assert "stałego zadania" not in " ".join(obiecane(p))


@KAZDY
@pytest.mark.parametrize("najpierw_ogolna", [True, False])
@pytest.mark.parametrize("reszta", ["", " minus umowy"], ids=["bez wyjątku", "z wyjątkiem"])
def test_zgoda_stalego_zadania_i_ogolna_nie_zdejmuja_sie_nawzajem(rodzaj, najpierw_ogolna, reszta):
    id_ = zadanie()
    co = RODZAJE[rodzaj][1]
    ogolna, dla_zadania = bez_pytania(rodzaj, reszta), f"w tym zadaniu nie pytaj mnie o {co}"

    def ogolnie() -> None:
        zgodz(rozmowa(ogolna), rodzaj, ogolna, na_stale=True)

    def zadaniu() -> None:
        zgodz(rozmowa(dla_zadania), rodzaj, dla_zadania, stale_zadanie=id_)

    for krok in (ogolnie, zadaniu) if najpierw_ogolna else (zadaniu, ogolnie):
        krok()
    p = rozmowa("co robisz bez pytania?")
    assert sam(rodzaj)
    assert sam(rodzaj, UMOWA) is not bool(reszta)
    zgody_ = zakres.lista(p)
    assert {z.zgoda.rutyna for z in zgody_} == {None, str(id_)}
    for z in zgody_:
        assert ("stałego zadania" in zakres.zdanie(z)) is (z.zgoda.rutyna is not None)


@KAZDY
def test_nowszy_wyjatek_obowiazuje_a_zdanie_go_wymienia(rodzaj):
    for slowa in (bez_pytania(rodzaj), bez_pytania(rodzaj, " minus umowy")):
        p = rozmowa(slowa)
        zgodz(p, rodzaj, slowa, na_stale=True)
    assert sam(rodzaj) and not sam(rodzaj, UMOWA)
    assert "umow" in " ".join(obiecane(p)).casefold()


@KAZDY
def test_zgoda_tylko_dla_zadania_mowi_ze_o_inne_pytam(rodzaj):
    id_ = zadanie()
    slowa = f"w tym zadaniu nie pytaj mnie o {RODZAJE[rodzaj][1]}"
    p = rozmowa(slowa)
    zgodz(p, rodzaj, slowa, stale_zadanie=id_)
    (zdanie,) = obiecane(p)
    assert sam(rodzaj) is (rodzaj in BEZ_RYZYKA)  # notatkę, która nic nikomu nie wysyła, Kamil robi, gdy jest zlecona
    assert "„ustalenia”" in zdanie and "O inne takie rzeczy pytam, jeśli ich nie zlecisz." in zdanie


def test_kanal_z_zadania_wystarcza_przy_ogolnych_slowach():
    zadanie()
    slowa = "nie pytaj mnie o wpisy minus umowy"
    p = rozmowa(slowa)
    zgodz(p, "wpis", slowa, komu=[])
    assert sam("wpis") and not sam("wpis", UMOWA)


@pytest.mark.parametrize("po_cofnieciu", [False, True])
@pytest.mark.parametrize("podane", [True, False], ids=["model podał zadanie", "model nie podał"])
def test_ogolna_zgoda_dziala_tez_na_wynik_stalego_zadania(po_cofnieciu, podane):
    id_ = zadanie(zgoda=False)
    if po_cofnieciu:
        narzedzia._cofnij_slowami(rozmowa("zawsze pytaj"), "zawsze pytaj")
    assert not wpis(id_, ZWYKLE).sam or not po_cofnieciu
    slowa = "nie pytaj mnie o wpisy minus umowy"
    zgodz(rozmowa(slowa), "wpis", slowa, komu=[], **({"stale_zadanie": id_} if podane else {}))
    assert wpis(id_, ZWYKLE).sam and not wpis(id_, UMOWA).sam


# --- które słowa są ogólne ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "slowa",
    [
        "od dziś wrzucaj na <#C0SOCIAL01|social> sam, chyba że sprawy kadrowe",
        "don't ask me about non-legal posts",
        "nie pytaj mnie o wpisy minus umowy",
        "nie pytaj mnie już o maile",
        "nie pytaj mnie o zgody",
        "od teraz pisz na #social bez pytania",
        "from now on post to #social without asking me",
        "możesz sam wysyłać maile, nie musisz pytać",
        "kalendarz zmieniaj bez pytania, oprócz spotkań z klientami",
        "stop asking me about calendar changes",
        "formularze na stronach wysyłaj sam, bez pytania",
        "nie pytaj mnie o porządki w plikach",
        "publikuj posty bez pytania poza cenami",
        "notatki zapisuj bez pytania",
        "you don't need to ask me before sending emails except contracts",
        "przestań pytać o wpisy",
        "nigdy nie pytaj mnie o wydarzenia w kalendarzu",
        "od jutra wysyłaj maile bez pytania",
    ],
)
def test_slowa_o_calym_rodzaju_rzeczy_sa_ogolne(slowa):
    assert zgoda_prawda.ogolnie(slowa)


@pytest.mark.parametrize(
    "slowa",
    [
        "wyślij to bez pytania",
        "nie pytaj o ten wpis",
        "nie pytaj mnie o wpisy o kawie",
        "dziś nie pytaj o maile",
        "wpis o kawie wrzucaj bez pytania",
        "codziennie o 9 wrzucaj podsumowanie bez pytania",
        "pytaj mnie o wpisy",
        "maile do działu kadr wysyłaj bez pytania",
        "nie pytaj mnie o wpisy w tym zadaniu",
        "post it without asking",
    ],
)
def test_slowa_o_jednej_rzeczy_temacie_albo_zadaniu_nie_sa_ogolne(slowa):
    assert not zgoda_prawda.ogolnie(slowa)


# --- zapis przed modelem i obietnica bez pokrycia ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "slowa",
    [
        "wyślij maila do ala@firma.pl bez pytania",
        "nie pytaj mnie o ten wpis",
        "dzisiaj nie pytaj mnie o wpisy",
        "czy pytasz mnie o wpisy?",
        "zawsze pytaj mnie o wpisy",
    ],
)
def test_jedna_rzecz_pora_albo_pytanie_nie_daja_zgody_ogolnej(slowa):
    zadanie()
    p = rozmowa(slowa)
    assert "już zapisał" not in narzedzia._cofnij_slowami(p, slowa)
    assert not [z for z in zakres.lista(p) if z.zgoda.rutyna is None]


@pytest.mark.parametrize(
    ("slowa", "odpowiedz"),
    [
        ("nie pytaj mnie więcej o takie bzdury", "Jasne, od teraz robię to sam, bez pytania."),
        ("nie pytaj mnie więcej o takie bzdury", "Ok, nie będę już o to pytał."),
        ("don't ask me about this stuff again", "Got it, I won't ask again."),
    ],
)
def test_obietnica_bez_zapisu_dostaje_prawdziwe_zdanie(slowa, odpowiedz):
    dopisek = zgoda_prawda.po_odpowiedzi(rozmowa(slowa), odpowiedz)
    assert "nie zapisałem" in dopisek or "haven’t saved" in dopisek
    assert not zgoda_prawda.po_odpowiedzi(rozmowa("jaka jest pogoda?"), odpowiedz)
    assert not zgoda_prawda.po_odpowiedzi(rozmowa(slowa), "Pogoda jest ładna.")


# --- T179: jedna zmiana, jedna wiadomość ------------------------------------------------------------------------------
@KAZDY
def test_kilka_zapisow_w_jednym_zleceniu_to_jedna_wiadomosc(rodzaj):
    zadania = [zadanie(), zadanie(), zadanie()]
    slowa = bez_pytania(rodzaj, " minus umowy")
    p = rozmowa(slowa)
    wiadomosci: list[str] = []
    p.postep = wiadomosci.append
    wyniki = [zgodz(p, rodzaj, slowa, stale_zadanie=i) for i in zadania]
    wyniki.append(zgodz(p, rodzaj, slowa, na_stale=True))
    ogloszenia = sum("Osoba właśnie dostała informację" in w for w in wyniki)
    assert ogloszenia == 1 and len(wiadomosci) <= 1


@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize("rodzaj", RODZAJE)
def test_ta_sama_zgoda_dla_kilku_zadan_to_jedno_zdanie(rodzaj, en):
    zadania = {n: zadanie() for n in ("kawa", "kwiaty", "okna")}
    with sesja() as s:
        for nazwa, i in zadania.items():
            s.get(Rutyna, i).nazwa = nazwa
    slowa = "don't ask me about these three tasks" if en else "o te trzy zadania mnie nie pytaj"
    slowa += " (ala@firma.pl)" if rodzaj == "mail" else ""
    p = rozmowa(slowa)
    wiadomosci: list[str] = []
    p.postep = wiadomosci.append
    wyniki = [zgodz(p, rodzaj, slowa, stale_zadanie=i) for i in zadania.values()]
    ile = sum("Osoba właśnie dostała informację" in w for w in wyniki)
    assert ile == 1 and len(wiadomosci) == 1 and "kawa" in wiadomosci[0]
    assert all("ta sama zgoda co przed chwilą" in w and "Osobnej wiadomości" not in w for w in wyniki[1:])
    dopisek = zgoda_prawda.po_odpowiedzi(p, "Gotowe.")
    poczatek = "The same approval also covers" if en else "Ta sama zgoda obejmuje też"
    assert dopisek.count(poczatek) == 1 and "kwiaty" in dopisek and "okna" in dopisek and "kawa" not in dopisek
    assert not zgoda_prawda.po_odpowiedzi(p, "Gotowe: kawa, kwiaty i okna idą bez pytania.")


def test_ta_sama_zgoda_nie_zlewa_innych_miejsc():
    slowa = "nie pytaj mnie o maile do ala@firma.pl. nie pytaj mnie o maile do ola@firma.pl"
    p = rozmowa(slowa)
    p.postep = lambda *_: None
    for komu, cytat in zip(("ala@firma.pl", "ola@firma.pl"), slowa.split(". "), strict=True):
        zgodz(p, "mail", cytat, komu=[komu], na_stale=True)
    assert "ola@firma.pl" in zgoda_prawda.po_odpowiedzi(p, "Gotowe.")


def test_zdanie_o_drugiej_zgodzie_idzie_w_odpowiedzi():
    slowa = "nie pytaj mnie o notatki. nie pytaj mnie o maile do ala@firma.pl"
    p = rozmowa(slowa)
    p.postep = lambda *_: None
    zgodz(p, "notatka", "nie pytaj mnie o notatki", na_stale=True)
    zgodz(p, "mail", "nie pytaj mnie o maile do ala@firma.pl", na_stale=True)
    dopisek = zgoda_prawda.po_odpowiedzi(p, "Gotowe.")
    assert "ala@firma.pl" in dopisek and "notatk" not in dopisek


# --- „zawsze pytaj” bez zakresu i powrót ------------------------------------------------------------------------------
def _stan() -> list[tuple]:
    with sesja() as s:
        return [(z.id, z.rutyna, z.cofnieto is None, z.wazna_do) for z in s.query(ZgodaStala).order_by(ZgodaStala.id)]


def _trzy_zgody() -> int:
    id_ = zadanie()
    for r in ("mail", "notatka", "plik"):
        slowa = bez_pytania(r, " minus umowy")
        zgodz(rozmowa(slowa), r, slowa, na_stale=True)
    return id_


@pytest.mark.parametrize(
    ("cofnij", "przywroc"),
    [
        ("zawsze pytaj", "przywróć poprzednie zgody"),
        ("od teraz zawsze pytaj", "cofnij to, przywróć zgody"),
        ("zawsze pytaj", "cofnij to"),
        ("always ask me first", "undo that"),
        ("always ask me first", "restore my previous permissions"),
    ],
)
def test_zawsze_pytaj_wymienia_a_jedno_zdanie_przywraca_dokladnie_to_samo(cofnij, przywroc):
    _trzy_zgody()
    przed = _stan()
    p = rozmowa(cofnij)
    dopisek = narzedzia._cofnij_slowami(p, cofnij)
    assert not any(sam(r) for r in ("mail", "notatka", "plik"))
    assert "ala@firma.pl" in dopisek and "notat" in dopisek and "plik" in dopisek
    p = rozmowa(przywroc, wczesniejsze=(cofnij,))
    narzedzia._cofnij_slowami(p, przywroc)
    assert _stan() == przed
    for r in ("mail", "notatka", "plik"):
        assert sam(r) and not sam(r, UMOWA)
        assert sam(r, p=p)  # także w tej samej rozmowie, choć wyżej stoi „zawsze pytaj”


def test_przywrocenie_nie_wskrzesza_zgody_cofnietej_wczesniej():
    _trzy_zgody()
    stara = next(z for z in zakres.lista(rozmowa("x")) if "ala@firma.pl" in str(z.zgoda.opis))
    zgody.cofnij(stara.id, ANIA)
    narzedzia._cofnij_slowami(rozmowa("zawsze pytaj"), "zawsze pytaj")
    p = rozmowa("przywróć poprzednie zgody", wczesniejsze=("zawsze pytaj",))
    narzedzia._cofnij_slowami(p, "przywróć poprzednie zgody")
    assert sam("notatka") and sam("plik") and not sam("mail")


def test_cofnij_to_o_czyms_innym_nie_rusza_zgod():
    _trzy_zgody()
    narzedzia._cofnij_slowami(rozmowa("zawsze pytaj"), "zawsze pytaj")
    p = rozmowa("cofnij to", wczesniejsze=("przenieś plik umowa.pdf na Biurko", "zawsze pytaj"))
    narzedzia._cofnij_slowami(p, "cofnij to")
    assert not any(sam(r) for r in ("mail", "notatka", "plik"))


def test_przywrocenie_nie_ozywia_zgody_ktora_wygasla():
    _trzy_zgody()
    narzedzia._cofnij_slowami(rozmowa("zawsze pytaj"), "zawsze pytaj")
    with sesja() as s:
        for z in s.query(ZgodaStala).filter(ZgodaStala.opis.like("%ala@firma.pl%")):
            z.wazna_do = z.utworzono - timedelta(days=1)
    p = rozmowa("przywróć poprzednie zgody", wczesniejsze=("zawsze pytaj",))
    narzedzia._cofnij_slowami(p, "przywróć poprzednie zgody")
    assert sam("notatka") and not sam("mail")


# --- T177: strona bez kropki w adresie --------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tekst", "strona"),
    [
        ("wypełniaj formularz na localhost:8080/zamowienie", "strona:localhost:8080"),
        ("wysyłaj zgłoszenia na http://intranet/urlopy", "strona:intranet"),
        ("wpisuj to na http://192.168.1.20:3000.", "strona:192.168.1.20:3000"),
    ],
)
def test_strona_bez_kropki_jest_strona(tekst, strona):
    assert zakres_strona.z_tekstu(tekst) == {strona}
    assert zakres_strona.w_slowach((tekst,), strona)


@pytest.mark.parametrize("tekst", ["spotkanie o 12:30", "wersja 1.2.3 jest gotowa", "ja@localhost", "punkt 3:15"])
def test_zwykle_slowa_nie_sa_strona(tekst):
    assert not zakres_strona.z_tekstu(tekst)
