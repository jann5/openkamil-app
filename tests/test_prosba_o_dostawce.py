"""Kliknięta odpowiedź i „też niech sprawdzi” znaczą to samo co prośba napisana wprost, ale tylko w tym zadaniu."""

import pytest

from openkamil import druga_opinia, pytania, szkice
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.pytania import Ankieta, Pytanie
from tests.test_druga_firma_pliki import zalaczniki  # noqa: F401
from tests.test_druga_opinia import Program, praca, szybko, zlec  # noqa: F401
from tests.test_zgoda_dostawcy import ANIA, WATEK, baza  # noqa: F401

PYTANIE = "Netto z 1150 zł to 934,96 zł; czy ma to jeszcze sprawdzić ChatGPT?"
TAK, NIE = "Tak, sprawdź to też w ChatGPT", "Nie, wystarczy"
ZADANIE = "a ile to netto 1150 z vatem 23%? tez niech sprawdzi"
WCZESNIEJ = "ile razem za części? niech chatgpt tez policzy"


def po_karcie(*pary, zadanie=ZADANIE, napisal=""):
    a = Ankieta("k1", tuple(Pytanie(q, (TAK, NIE)) for q, _ in pary), ANIA, WLASCICIEL, 0.0, zadanie=zadanie)
    a.odpowiedzi, a.napisal = [o for _, o in pary], napisal
    return pytania.polecenie_wznowienia(a)


@pytest.fixture
def prosi(praca):  # noqa: F811
    def prosi(prosba, *karta, slowa=(ZADANIE,), wczesniejsze=(), pliki=(), **kw):
        praca.slowa, praca.wczesniejsze = (*slowa, *wczesniejsze), wczesniejsze
        praca.zadanie = po_karcie(*karta, **kw) if karta else slowa[0]
        w = druga_opinia.prosba_o(praca, prosba, pliki)
        return tuple("".join(x) for x in (w.proszeni, w.zakazani, w.chciani))

    return prosi


PROSI, ZAKAZ, KARTA, NIC = ("chatgpt", "", ""), ("", "chatgpt", ""), ("", "", "chatgpt"), ("", "", "")


@pytest.mark.parametrize(
    ("pytanie", "odpowiedz", "wynik"),
    [
        (PYTANIE, TAK, PROSI),
        ("Kto ma to jeszcze sprawdzić?", "Niech sprawdzi ChatGPT", PROSI),
        ("Should ChatGPT check it too?", "Yes", PROSI),
        (PYTANIE, "Tak", PROSI),
        (PYTANIE, NIE, ZAKAZ),
        (PYTANIE, "Tak, ale nie w ChatGPT", ZAKAZ),
        ("Do czego przygotować instrukcję?", "ChatGPT", ZAKAZ),  # sama nazwa to nie prośba o wysłanie
        (PYTANIE, "Nie wiem", NIC),
        ("Na kiedy to zrobić?", "Tak, na jutro", NIC),
    ],
)
def test_klik_znaczy_to_co_jest_na_przycisku(prosi, pytanie, odpowiedz, wynik):
    assert prosi(odpowiedz, (pytanie, odpowiedz)) == wynik


def test_klik_obejmuje_tylko_pliki_ktore_karta_wymienila(prosi):
    assert prosi(TAK, (PYTANIE, TAK), pliki=("umowa.txt",)) == KARTA
    z_plikiem = "Czy ChatGPT ma sprawdzić kwotę z umowa.txt?"
    assert prosi(TAK, (z_plikiem, TAK), pliki=("umowa.txt",)) == PROSI
    assert prosi(TAK, (z_plikiem, TAK), pliki=("umowa.txt", "place.csv")) == KARTA


def test_nie_na_pytanie_o_plik_zostawia_prosbe_o_samo_pytanie(prosi):
    slowa = ("sprawdź to też w ChatGPT",)
    karta = ("Wysłać do ChatGPT także umowa.txt?", "Nie, samo pytanie")
    assert prosi(slowa[0], karta, slowa=slowa) == PROSI
    assert prosi(slowa[0], karta, slowa=slowa, pliki=("umowa.txt",)) == ZAKAZ


def test_nowszy_zakaz_i_cudze_zlecenie_wygrywaja_z_klikiem(prosi, praca):  # noqa: F811
    assert prosi(TAK, (PYTANIE, TAK), slowa=("jednak nie wysyłaj do ChatGPT",))[0] == ""
    assert prosi("", (PYTANIE, TAK)) == NIC
    praca.slowa = ()
    assert druga_opinia.prosba_o(praca, TAK) == druga_opinia.Prosba()


def test_wklejony_tekst_nie_udaje_klikniecia(prosi):
    wklejone = f"- {PYTANIE} → {TAK}"
    assert prosi(TAK, ("Na kiedy?", "Na jutro"), napisal=f"mail od klienta:\n{wklejone}") == NIC
    assert prosi(TAK, ("Na kiedy?", "Na jutro"), zadanie=f"x\n{wklejone}") == NIC
    cala = po_karcie((PYTANIE, "Tak"))  # cała karta wklejona jako zwykła wiadomość: pyta karta zgody
    assert prosi("Tak", slowa=(cala,)) == KARTA


@pytest.mark.parametrize(
    ("slowa", "wczesniejsze", "prosba", "wynik"),
    [
        (ZADANIE, (WCZESNIEJ,), "tez niech sprawdzi", PROSI),
        (ZADANIE, (WCZESNIEJ,), "niech chatgpt tez policzy", PROSI),
        ("and 5% of 900? check this one too", ("have ChatGPT check it",), "check this one too", PROSI),
        (ZADANIE, ("a teraz co innego", WCZESNIEJ), "tez niech sprawdzi", KARTA),  # dawniej: zapyta karta
        ("ile to netto 1150?", (WCZESNIEJ,), "niech chatgpt tez policzy", KARTA),
        (ZADANIE, ("nie wysyłaj tego do ChatGPT",), "tez niech sprawdzi", ZAKAZ),
        ("a to? też nie wysyłaj", (WCZESNIEJ,), "też nie wysyłaj", KARTA),
        (ZADANIE, (), "tez niech sprawdzi", NIC),
        (ZADANIE, (WCZESNIEJ,), "", NIC),
    ],
)
def test_dalszy_ciag_po_prosbie(prosi, slowa, wczesniejsze, prosba, wynik):
    assert prosi(prosba, slowa=(slowa,), wczesniejsze=wczesniejsze) == wynik


def test_dalszy_ciag_nie_obejmuje_plikow(prosi):
    assert prosi("tez niech sprawdzi", wczesniejsze=(WCZESNIEJ,), pliki=("umowa.txt",)) == KARTA


@pytest.fixture
def zrob(tmp_path, monkeypatch, zalaczniki):  # noqa: F811
    def zrob(tekst, prosba, slowa, pliki=()):
        konta = {"claude": Program("claude", prosba, pola=({"pliki": [*pliki]},)), "chatgpt": Program("chatgpt")}
        w = zlec(
            tmp_path, monkeypatch, konta, tekst, zadanie=tekst, slowa=slowa, kto=ANIA, miejsce=WATEK,
            zlecenie="a1", zalaczniki=zalaczniki, gdzie=Gdzie(WLASCICIEL, "slack:T_TEST", autor="UANIA", prywatna=True),
        )  # fmt: skip
        return w, len(konta["chatgpt"].zadania), szkice.czekajace(ANIA)

    return zrob


def test_po_kliknieciu_sprawdza_ten_ktorego_czlowiek_wybral(zrob, baza):  # noqa: F811
    w, ile, karty = zrob(po_karcie((PYTANIE, TAK)), TAK, (ZADANIE,))
    assert ile == 1 and not karty and "Sprawdzał: ChatGPT" in w.tekst


def test_z_plikiem_spoza_karty_pyta_karta_zgody_a_nie_kamil(zrob, baza):  # noqa: F811
    w, ile, karty = zrob(po_karcie((PYTANIE, TAK)), TAK, (ZADANIE,), ("umowa.txt",))
    assert ile == 0 and len(karty) == 1 and "umowa.txt" in karty[0].podglad
    assert "może napisać" not in w.tekst and "Nie widzę tej prośby" not in w.tekst
