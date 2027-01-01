"""W pamięci zostaje to, co osoba naprawdę powiedziała. Krótka odpowiedź i zgoda nie są faktem, a temat wpisu
bierze się z rozmowy, nie z innego wpisu w pamięci. Prawdziwe preferencje zapisują się jak dotąd. Model jest
udawany: oddaje to, co prawdziwy potrafi zmyślić. Dane fikcyjne Studia Przykład."""

import json
from datetime import UTC, datetime

import pytest

from openkamil import narzedzia, pamiec
from openkamil import pamiec_wyciaganie as pw
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce

DM = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA", prywatna=True)
WATEK = Miejsce("slack", "T1", "D1", "1.0")
ZNANE = {
    "druga opinia": "Odpowiedzi sprawdzać także w drugim modelu AI przed wysłaniem.",
    "raport sprzedaży": "Raport sprzedaży wysyłać Tomkowi w poniedziałki o 9.",
    "złoty kłos": "Piekarnia Złoty Kłos płaci przelewem w 21 dni.",
    "maile": "Maile do klientów podpisywać „Zespół Studia Przykład”.",
}
# Wiadomość osoby, „rzecz” podana przez model (KeyError: pominął ją) i wpis zmyślony z pamięci.
ZMYSLONE = {
    "nie, pytaj": ("nie, pytaj mnie", "druga opinia", "Odpowiedzi sprawdzać w drugim modelu AI dopiero po pytaniu."),
    "po staremu": ("nie, jednak po staremu", "raport sprzedaży", "Raport sprzedaży wysyłać Tomkowi jak dawniej."),
    "liczba": ("nie, 30 dni, tak ustalone", "złoty kłos", "Piekarnia Złoty Kłos płaci przelewem w 30 dni."),
    "english": (
        "no, not like that please",
        "maile",
        "Maile do klientów podpisywać inaczej niż „Zespół Studia Przykład”.",
    ),
}
ZGODY = {
    "zgoda": ("wpisy o parkingu i kawie wrzucaj sam, bez pytania", "Wpisy o parkingu i kawie publikować bez pytania."),
    "english": ("post to the coffee channel yourself, without asking me", "Wpisy o kawie publikować bez pytania."),
    "karta": ("tak, dopisz lampę do listy usterek", "Osoba potwierdziła dopisanie lampy do listy usterek."),
}
# Wiadomości, po których wpis ma zostać: (tło, nowa wiadomość, rzecz, rodzaj, temat, tekst).
PRAWDZIWE = {
    "format": (
        "",
        "od teraz w csv daty zawsze tak: 22.12.2026",
        "csv daty",
        "preferencja",
        "csv",
        "W CSV daty jako 22.12.2026.",
    ),
    "krótka przy znanej sprawie": (
        "[UOLA] kiedy przypominasz o oknach?\n[Kamil] Codziennie o 9:40. W piątki też przypominać o zamykaniu okien?",
        "w piątki nie, biuro jest zamknięte",
        "przypominać o zamykaniu okien",
        "preferencja",
        "okna",
        "W piątki nie przypominać o zamykaniu okien.",
    ),
    "zmiana znanego": (
        "",
        "raport sprzedaży dla Tomka od teraz w piątki",
        "raport sprzedaży",
        "preferencja",
        "raport sprzedaży",
        "Raport sprzedaży wysyłać Tomkowi w piątki o 9.",
    ),
    "zmiana po angielsku": (
        "",
        "From now on send the sales report on Fridays",
        "sales report",
        "preferencja",
        "raport sprzedaży",
        "Raport sprzedaży wysyłać Tomkowi w piątki o 9.",
    ),
    "pytanie jako zasada": (
        "",
        "gdy w zleceniu brakuje kwoty, zawsze mnie zapytaj zamiast zgadywać",
        "w zleceniu brakuje kwoty",
        "preferencja",
        "braki",
        "Gdy w zleceniu brakuje kwoty, zapytać tę osobę zamiast zgadywać.",
    ),
    "pytaj przed działaniem": (
        "",
        "od teraz pytaj mnie przed każdym wpisem na kanale",
        "wpisem na kanale",
        "preferencja",
        "wpisy na kanale",
        "Przed każdym wpisem na kanale pytać o zgodę.",
    ),
    "ask first": (
        "",
        "ask me before you post on any channel",
        "post on any channel",
        "preferencja",
        "wpisy na kanale",
        "Przed wpisem na dowolnym kanale pytać o zgodę.",
    ),
    "fakt": (
        "",
        "reklamacjami zajmuje się u nas Tomek",
        "reklamacjami",
        "fakt",
        "reklamacje",
        "Reklamacjami zajmuje się Tomek.",
    ),
}


@pytest.fixture(autouse=True)
def baza():
    migruj()
    for temat, tekst in ZNANE.items():
        pamiec.zapisz_fakt(DM, tekst, "osoba", rodzaj="preferencja", temat=temat)


def teksty():
    return {f.tekst for f in pamiec.fakty(DM)}


def po_rozmowie(tlo, nowa, drugie=None, pytania=None, **pozycja):
    """`drugie`: odpowiedź na drugie pytanie, zadane bez pamięci (None: model nie odpowiada na temat)."""
    p = {"nie_zapamietywac": False, "rodzaj": "preferencja", "cytat": nowa, **pozycja}

    def model(polecenie, tresc):
        if pytania is not None:
            pytania.append((polecenie, tresc))
        dane = (
            {"wiedza": [p]}
            if polecenie == pw.PROMPT_WYCIAGANIA
            else {"cytaty": [{"nr": 1, **drugie}] if drugie else []}
        )
        return json.dumps(dane, ensure_ascii=False)

    return pw.wyciagnij(DM, model, tlo=tlo, nowe=f"[UOLA] {nowa}")


def narzedziem(wiadomosc, nazwa="pamiec_zapisz", **a):
    token, p = narzedzia.otworz(DM, slowa=(wiadomosc,), miejsce=WATEK)
    try:
        return (*narzedzia.wywolaj(p, nazwa, {"nie_zapamietywac": False, "tylko_to_polecenie": False, **a}), p)
    finally:
        narzedzia.zamknij(token)


@pytest.mark.parametrize("przypadek", list(ZMYSLONE))
@pytest.mark.parametrize(
    "rzecz", [{"rzecz": None}, {}, {"rzecz": "z pamięci"}], ids=["null", "bez odpowiedzi", "z pamięci"]
)
def test_temat_wziety_z_pamieci_nie_staje_sie_wpisem_i_nie_zastepuje_prawdziwego(przypadek, rzecz):
    nowa, temat, tekst = ZMYSLONE[przypadek]
    if rzecz.get("rzecz"):
        rzecz = {"rzecz": ZNANE[temat]}
    w = po_rozmowie("", nowa, tekst=tekst, temat=temat, **rzecz)
    assert w.zapisane == [] and w.odrzucone[0][1] in (pw.BEZ_RZECZY, pw.ZGODA)
    assert teksty() == set(ZNANE.values())


@pytest.mark.parametrize("przypadek", list(ZGODY))
def test_zgoda_i_klikniecie_nie_sa_wiedza(przypadek):
    nowa, tekst = ZGODY[przypadek]
    w = po_rozmowie("", nowa, tekst=tekst, temat="nowy", rzecz=nowa, tylko_zgoda=True)
    assert w.zapisane == [] and teksty() == set(ZNANE.values())


def test_zgode_poznaje_kod_gdy_model_jej_nie_oznaczy():
    for nowa, tekst in (ZGODY["zgoda"], ZGODY["english"]):
        assert po_rozmowie("", nowa, tekst=tekst, temat="nowy", rzecz=nowa).zapisane == [], nowa
    assert teksty() == set(ZNANE.values())


@pytest.mark.parametrize("przypadek", list(PRAWDZIWE))
def test_prawdziwa_wiedza_zapisuje_sie_dalej(przypadek):
    tlo, nowa, rzecz, rodzaj, temat, tekst = PRAWDZIWE[przypadek]
    w = po_rozmowie(
        tlo, nowa, {"czego": rzecz}, tekst=tekst, temat=temat, rodzaj=rodzaj, rzecz=rzecz, tylko_zgoda=False
    )
    assert [f.tekst for f in w.zapisane] == [tekst], w.odrzucone
    assert (ZNANE.get(temat) in teksty()) is False


@pytest.mark.parametrize("przypadek", list(ZMYSLONE))
@pytest.mark.parametrize("drugie", [{"czego": None}, None], ids=["nie nazywa", "bez odpowiedzi"])
def test_gdy_model_poda_odpowiedz_jako_rzecz_pyta_sie_go_drugi_raz_bez_pamieci(przypadek, drugie):
    nowa, temat, tekst = ZMYSLONE[przypadek]
    pytania = []
    w = po_rozmowie("", nowa, drugie, pytania, tekst=tekst, temat=temat, rzecz=nowa, tylko_zgoda=False)
    assert w.zapisane == [] and teksty() == set(ZNANE.values())
    polecenie, tresc = pytania[1]
    assert polecenie == pw.PROMPT_SPRAWDZENIA and nowa in tresc and tekst not in tresc
    assert not any(z in tresc for z in ZNANE.values()), "drugie pytanie nie może pokazywać pamięci"


def test_z_zasady_podanej_razem_ze_zgoda_zostaje_sama_zasada():
    nowa = "ogłoszenia zawsze po polsku i do dwóch zdań, i wrzucaj je bez pytania"
    caly, samo = (
        "Ogłoszenia pisać po polsku, do dwóch zdań, i publikować bez pytania.",
        "Ogłoszenia pisać po polsku, do dwóch zdań.",
    )
    drugie = {"czego": "ogłoszenia", "zasada": samo}
    w = po_rozmowie("", nowa, drugie, tekst=caly, temat="ogłoszenia", rzecz="ogłoszenia", tylko_zgoda=False)
    assert [f.tekst for f in w.zapisane] == [samo], w.odrzucone


@pytest.mark.parametrize(
    ("nowa", "tekst", "drugie"),
    [
        (
            "wpisy o kawie wrzucaj sam, bez pytania",
            "Wpisy o kawie dodawać samodzielnie, bez pytania.",
            {"czego": "wpisy o kawie", "zgoda": "bez pytania", "zasada": "Wpisy o kawie dodawać."},
        ),
    ],
)
def test_z_samej_zgody_nie_robi_sie_pusta_zasada(nowa, tekst, drugie):
    w = po_rozmowie("", nowa, drugie, tekst=tekst, temat="wpisy", rzecz=nowa, tylko_zgoda=False)
    assert w.zapisane == [] and teksty() == set(ZNANE.values())


def test_rzecz_nazwana_w_innym_jezyku_niz_rozmowa_wystarcza():
    tekst = "Raport sprzedaży wysyłać Tomkowi w piątki o 9."
    nowa = "From now on send the sales report on Fridays"
    w = po_rozmowie(
        "", nowa, {"czego": "raport sprzedaży"}, tekst=tekst, temat="raport sprzedaży", rzecz="sales report"
    )
    assert [f.tekst for f in w.zapisane] == [tekst], w.odrzucone


def test_pewny_wpis_nie_kosztuje_drugiego_pytania():
    pytania = []
    po_rozmowie(
        "",
        "reklamacjami zajmuje się Tomek",
        None,
        pytania,
        tekst="Reklamacjami zajmuje się Tomek.",
        rzecz="reklamacjami",
        rodzaj="fakt",
    )
    assert len(pytania) == 1


def test_dzien_rozmowy_w_tekscie_to_nie_zmyslona_liczba():
    dzis = f"{datetime.now(UTC):%Y-%m-%d}"
    for tekst, ile in (
        (f"Hurtownia Demo daje rabat 15%, ustalone {dzis}.", 1),
        ("Hurtownia Demo daje rabat 15%, od 2019-03-04.", 0),
    ):
        w = po_rozmowie("", "Hurtownia Demo daje nam rabat 15%", tekst=tekst, rodzaj="fakt", rzecz="Hurtownia Demo")
        assert len(w.zapisane) == ile, w.odrzucone


def test_model_dostaje_pytanie_o_rzecz_i_o_zgode():
    assert '"rzecz"' in pw.PROMPT_WYCIAGANIA and '"tylko_zgoda"' in pw.PROMPT_WYCIAGANIA
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == "pamiec_zapisz")
    assert {"tylko_zgoda", "cytat"} <= set(n.parametry)


@pytest.mark.parametrize("przypadek", list(ZMYSLONE))
def test_narzedzie_nie_zapisuje_preferencji_ktorej_osoba_nie_wypowiedziala(przypadek):
    nowa, temat, tekst = ZMYSLONE[przypadek]
    for cytat in ({}, {"cytat": ZNANE[temat]}):
        wynik, blad, p = narzedziem(nowa, tekst=tekst, temat=temat, rodzaj="preferencja", **cytat)
        assert blad and "zapytaj" in wynik and not p.zapamietane, wynik
    assert teksty() == set(ZNANE.values())


@pytest.mark.parametrize("przypadek", list(ZGODY))
def test_narzedzie_mowi_ze_zgoda_ma_osobny_zapis(przypadek):
    nowa, tekst = ZGODY[przypadek]
    wynik, blad, p = narzedziem(nowa, tekst=tekst, rodzaj="preferencja", tylko_zgoda=True)
    assert not blad and wynik.startswith(narzedzia.ZGODA_TO_NIE_FAKT) and "zgody_lista" in wynik and not p.zapamietane
    id_ = pamiec.fakty(DM)[0].id
    wynik, blad, _ = narzedziem(nowa, "pamiec_zmien", id=id_, tekst=tekst, tylko_zgoda=True)
    assert not blad and wynik.startswith(narzedzia.ZGODA_TO_NIE_FAKT)
    assert teksty() == set(ZNANE.values())


@pytest.mark.parametrize("przypadek", [x for x in PRAWDZIWE if x != "krótka przy znanej sprawie"])
def test_narzedzie_zapisuje_prawdziwa_wiedze(przypadek):
    _, nowa, rzecz, rodzaj, temat, tekst = PRAWDZIWE[przypadek]
    wynik, blad, p = narzedziem(nowa, tekst=tekst, temat=temat, rodzaj=rodzaj, cytat=rzecz, tylko_zgoda=False)
    assert not blad and p.zapamietane and tekst in teksty(), wynik


def test_wiedza_z_pracy_nie_potrzebuje_slow_osoby():
    tekst = "Hurtownia Demo przyjmuje zwroty do 14 dni."
    wynik, blad, _ = narzedziem("przeczytaj regulamin i zapamiętaj, co ważne", tekst=tekst, tylko_zgoda=False)
    assert not blad and tekst in teksty(), wynik
