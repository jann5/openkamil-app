"""Zgoda osoby na dane osób w stałym zadaniu obejmuje kolejne uruchomienia. Nowy rodzaj danych albo inne miejsce
pyta raz i mówi, co się zmieniło, a „tak” na pytanie Kamila nie daje drugiej karty o to samo."""

from __future__ import annotations

from dataclasses import replace

import pytest

from openkamil import dane_osob, narzedzia, pytania, szkice, tak_na_pytanie, wlasne_slowa, zgody
from openkamil.kanaly import slack_wpis
from openkamil.rutyny import wpis_na_kanal, zgody_rutyn
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil, zrob  # noqa: F401
from tests.test_wpis_na_kanal import ANIA, KANAL, C, czytaj, karta, kliknij, zadanie, zespol  # noqa: F401
from tests.test_zakres_wpis import na_kanale, rozmowa, wpis, zgodz

PREMIE = "Premie za grudzień: Ewa Zmyślona 600 zł, Piotr Wzorcowy 350 zł. Razem 950 zł."
BONUSES = "December bonuses: Eve Example $600, Peter Sample $350. Total $950."
Z_PESEL = f"{PREMIE} PESEL Ewy Zmyślonej: 44051401458."
WITH_ID = f"{BONUSES} Passport number of Eve Example: AB1234567."
PL = "codziennie wrzucaj na <#C0SOCIAL01> premie z nazwiskami i kwotami z moich maili, bez pytania"
EN = "post the bonuses with names and amounts from my mail to <#C0SOCIAL01> every day without asking"
JEZYKI = pytest.mark.parametrize(
    ("slowa", "tresc", "nowe", "rodzaj"),
    [(PL, PREMIE, Z_PESEL, "numery PESEL"), (EN, BONUSES, WITH_ID, "national ID")],
    ids=["pl", "en"],
)
DANE = ["nazwiska", "zarobki"]


def z_opisem(id_: int, *opis: str) -> zgody.Decyzja:
    """Wpis z premiami, o którym Kamil powiedział (`rutyna_co_w_wyniku`), że są w nim zarobki."""
    d = zgody_rutyn._wpis(id_, KANAL, "U_ANIA", False, PREMIE)
    return zgody.ocen(replace(d, opisane=frozenset(opis or ("dane_zarobki",))))


# --- obietnica dotrzymana ---------------------------------------------------------------------------------------------
@JEZYKI
def test_zgoda_na_premie_z_nazwiskami_wystarcza_na_kolejne_dni(zespol, slowa, tresc, nowe, rodzaj):  # noqa: F811
    id_ = zadanie(zgoda=False, slowa=slowa)
    t = zgodz(rozmowa(slowa), slowa, id_, dane=DANE)
    assert (
        "zarobki i premie" in t or "pay and bonuses" in t
    ) and "Nie zapisałem" not in t  # obietnica wynika z narzędzia

    zespol.gra(czytaj("poczta_szukaj", tresc))
    dzien(zespol)
    dzien(zespol, 1)
    assert na_kanale(zespol) == [tresc] * 2 and zespol.karty == []

    zespol.gra(czytaj("poczta_szukaj", nowe))  # doszedł nowy rodzaj danych: jedno pytanie, które go nazywa
    dzien(zespol, 2)
    assert len(na_kanale(zespol)) == 2 and len(zespol.karty) == 1
    assert rodzaj in karta(zespol).podglad
    kliknij(karta(zespol), wpis_na_kanal.ZAWSZE)
    dzien(zespol, 3)
    assert na_kanale(zespol)[2:] == [nowe] * 2 and len(zespol.karty) == 1


@JEZYKI
def test_inny_kanal_i_inne_zadanie_nadal_pytaja(zespol, slowa, tresc, nowe, rodzaj):  # noqa: F811
    id_, inne = zadanie(zgoda=False), zadanie(zgoda=False)
    zgodz(rozmowa(slowa), slowa, id_, dane=DANE)
    assert wpis(id_, tresc).sam and not wpis(inne, tresc).sam
    obok = zgody_rutyn._wpis(id_, replace(KANAL, rozmowa="C0INNY0001"), "U_ANIA", False, tresc)
    assert not zgody.ocen(obok).sam


def test_kamil_nie_zapisze_zgody_na_dane_o_ktorych_osoba_nie_mowila(zespol):  # noqa: F811
    slowa = "wrzucaj codziennie podsumowanie na <#C0SOCIAL01> bez pytania"
    id_ = zadanie(zgoda=False)
    t = zgodz(rozmowa(slowa), slowa, id_, dane=["zarobki"])
    assert "Nie zapisałem w zgodzie: zarobki i premie" in t and "Nie mów jej, że pójdą bez pytania" in t
    assert not z_opisem(id_).sam and wpis(id_, "Dziś trzy zgłoszenia.").sam


def test_zgoda_z_odpowiedzi_na_karcie_przy_zakladaniu(zespol):  # noqa: F811
    slowa = "wrzucaj codziennie podsumowanie premie.xlsx na <#C0SOCIAL01> bez pytania"
    id_ = zadanie(zgoda=False)
    p = rozmowa(slowa)
    p.zadanie = po_pytaniu("W pliku są premie z nazwiskami. Co wrzucać?", "Pełną listę: nazwiska i kwoty")
    zgodz(p, slowa, id_, dane=DANE)
    assert z_opisem(id_).sam and not wpis(id_, Z_PESEL).sam


def test_kamil_dowiaduje_sie_ze_zgoda_nie_ma_jeszcze_danych(zespol):  # noqa: F811
    t = zgodz(rozmowa(PL), PL, zadanie(zgoda=False))
    assert "zapisz zgodę jeszcze raz z dane=['nazwiska', 'zarobki']" in t or "dane=['zarobki']" in t


def test_karty_nie_zatwierdzi_inna_osoba(zespol):  # noqa: F811
    zadanie(zgoda=False)
    zespol.gra(czytaj("poczta_szukaj", PREMIE))
    dzien(zespol)
    assert not szkice.zatwierdz(karta(zespol).id, "slack:T1:U_OBCY", wybor=wpis_na_kanal.ZAWSZE).ok
    dzien(zespol, 1)
    assert na_kanale(zespol) == []


# --- rozpoznanie zgody i danych ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tekst", "tak", "nie"),
    [
        ("wysyłaj listę premii z nazwiskami", {"nazwiska", "zarobki"}, set()),
        ("post names and bonuses, but no PESEL or passport numbers", {"nazwiska", "zarobki"}, {"dokument"}),
        ("wysyłaj listę bez nazwisk i pensji", set(), {"nazwiska", "zarobki"}),
        ("wrzucaj codziennie liczbę zgłoszeń", set(), set()),
    ],
)
def test_stanowisko_osoby(tekst, tak, nie):
    s = dane_osob.stanowisko([tekst])
    assert {r for r, x in s.items() if x} == tak and {r for r, x in s.items() if not x} == nie


@pytest.mark.parametrize(
    "tekst",
    [
        "Telefon do biura: 22 555 01 02",
        "Jan Kowalski spotka się z Anną Nowak o 10",
    ],
)
def test_zwykle_rzeczy_nie_sa_danymi_osob(tekst):
    assert not {k for k in zgody.klasy_tresci(tekst) if k.startswith("dane")}


# --- „tak” na pytanie -------------------------------------------------------------------------------------------------
TAK_PL = ("Czy mimo to wrzucić tam listę premii z nazwiskami i kwotami?", "Tak, wrzuć pełną listę")
TAK_EN = ("Should I still post the list of bonuses with names there?", "Yes, post the full list")


def po_pytaniu(pytanie: str, odpowiedz: str, zadanie_: str = f"Wrzuć na <#{C}> listę premii") -> str:
    a = pytania.Ankieta("a1", (pytania.Pytanie(pytanie, (odpowiedz, "Nie")),), ANIA, ANIA, 0.0)
    a.zadanie, a.odpowiedzi = zadanie_, [odpowiedz]
    return pytania.polecenie_wznowienia(a)


def ciag(id_: int | None, pytanie: str, odpowiedz: str) -> narzedzia.Praca:
    p = rozmowa()
    p.po_rutynie, p.zadanie = id_, po_pytaniu(pytanie, odpowiedz)
    return p


def dzialanie(tresc: str, kanal: str = C) -> zgody.Dzialanie:
    return zgody.Dzialanie(ANIA, zgody.SLACK_WPIS, (f"slack:T1:{kanal}",), tresc)


@pytest.mark.parametrize(("pytanie", "odpowiedz"), [TAK_PL, TAK_EN], ids=["pl", "en"])
def test_tak_wysyla_od_razu_i_tylko_raz(zespol, pytanie, odpowiedz, monkeypatch):  # noqa: F811
    wpisy = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda kto, kanal, tekst, po=None: wpisy.append(tekst) or "Wysłane.")
    p = ciag(zadanie(zgoda=False), pytanie, odpowiedz)
    t = zrob(p, "slack_napisz", kanal=f"<#{C}>", tekst=PREMIE)[0]
    assert wpisy == [PREMIE] and p.tak_uzyte, t
    t = zrob(p, "slack_napisz", kanal=f"<#{C}>", tekst="Jeszcze lista premii za listopad: Ewa Zmyślona 500 zł")[0]
    assert "czeka na zgodę" in t and len(wpisy) == 1


@pytest.mark.parametrize(
    ("pytanie", "odpowiedz", "tresc", "kanal"),
    [
        (*TAK_PL, Z_PESEL, C),  # o numerach nie było mowy
        (*TAK_PL, f"{PREMIE} Przyjmujemy ofertę na 450 zł.", C),  # ani o zobowiązaniu
        (*TAK_EN, f"{BONUSES} We guarantee delivery by Friday.", C),
        (*TAK_PL, PREMIE, "C0INNY0001"),  # inne miejsce
        (TAK_PL[0], "Tak, ale bez kwot", PREMIE, C),
        (TAK_PL[0], "Nie, nie wrzucaj", PREMIE, C),
        (TAK_EN[0], "Yes, but only the total", BONUSES, C),
        ("Czy sprawdzić jeszcze premie za listopad?", "Tak", PREMIE, C),  # nie o wysłaniu
        ("Czy na pewno nie wrzucać listy premii?", "Tak", PREMIE, C),
        ("Czy wrzucić listę premii?", "Zdecyduj sam", PREMIE, C),
    ],
)
def test_co_nie_jest_zgoda_na_te_wysylke(zespol, pytanie, odpowiedz, tresc, kanal):  # noqa: F811
    p = ciag(zadanie(zgoda=False), pytanie, odpowiedz)
    assert tak_na_pytanie.zgoda(p, dzialanie(tresc, kanal)) is None


def test_tak_liczy_sie_tylko_w_dalszym_ciagu_zadania_i_nigdy_przy_platnosci(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    assert tak_na_pytanie.zgoda(ciag(id_, *TAK_PL), dzialanie(PREMIE)) == TAK_PL[1]
    assert tak_na_pytanie.zgoda(ciag(None, *TAK_PL), dzialanie(PREMIE)) is None
    (rodzaj, *_) = zgody.ZAWSZE_PYTAJ
    assert tak_na_pytanie.zgoda(ciag(id_, *TAK_PL), replace(dzialanie(PREMIE), rodzaj=rodzaj)) is None


def test_tak_na_pytanie_z_trescia_obejmuje_tylko_te_tresc(zespol):  # noqa: F811
    pytanie = f"{TAK_PL[0].rstrip('?')}: „{PREMIE}”?"
    p = ciag(zadanie(zgoda=False), pytanie, TAK_PL[1])
    assert tak_na_pytanie.zgoda(p, dzialanie(PREMIE)) == TAK_PL[1]
    assert tak_na_pytanie.zgoda(p, dzialanie("Zupełnie inny wpis.")) is None


def test_wyjatek_z_innej_rozmowy_nie_lamie_zgody_na_zadanie(zespol):  # noqa: F811
    """Przyczyna T111: „ceny najpierw mi pokaż” z innej zgody zatrzymywało każdą kwotę, także premie z tego zadania."""
    inna = "pisz na <#C0SOCIAL01> bez pytania, ale ceny najpierw mi pokaż"
    zgody.udziel(dzialanie(""), zgody.Slowa.z_pracy(rozmowa(inna)))
    d = replace(dzialanie(PREMIE), rutyna=1, opisane=frozenset({"dane_zarobki"}))
    assert zgody.zastrzezone(d) is not None and zgody.zastrzezone(d, wlasna=True) is None
    oferta = replace(d, tresc="Oferta: cena 1200 zł", opisane=frozenset({"oferta"}))
    assert zgody.zastrzezone(oferta, wlasna=True) is not None
    assert wlasne_slowa.wlasne(inna)
