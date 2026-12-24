"""Co Kamil robi w tej chwili: zdanie z użytego narzędzia, dla okna, telefonu i wiadomości „Kamil pracuje…”."""

from types import SimpleNamespace

import pytest

from openkamil import czynnosci, narzedzia, wykonawca
from openkamil.__main__ import migruj
from openkamil.czynnosci import Czynnosc
from openkamil.pamiec import Gdzie
from openkamil.providers.base import Event
from openkamil.rozmowa.model import Miejsce
from openkamil.rozmowa.postep import Postep, Stan
from openkamil.sterowanie import Sterowanie

# Narzędzia, o których człowiek nic nie widzi: szukanie w katalogu narzędzi i wiadomości, które sam zaraz dostanie.
CICHE = {
    "postep",
    "pytania_zadaj",
    "pytania_odpowiedz",
    "narzedzia_szukaj",
    "narzedzia_opisz",
    "narzedzia_wywolaj",
}


def test_kazde_narzedzie_z_tabeli_istnieje_i_bierze_istniejace_argumenty():
    sa = {n.nazwa: n for n in narzedzia._wszystkie()}
    assert set(czynnosci.NARZEDZIA) <= set(sa)
    for nazwa, (_, _, argumenty) in czynnosci.NARZEDZIA.items():
        assert set(argumenty) <= set(sa[nazwa].parametry), nazwa


def test_wiekszosc_narzedzi_ma_zdanie_a_ciche_nie():
    nazwy = [n.nazwa for n in narzedzia._wszystkie()]
    bez = {n for n in nazwy if czynnosci.z_narzedzia(n) is None}
    assert bez >= CICHE
    assert len(bez) < len(nazwy) / 4, sorted(bez)


@pytest.mark.parametrize(
    ("nazwa", "argumenty", "pl"),
    [
        (
            "przegladarka_otworz",
            {"adres": "https://www.Allegro.pl/oferta?token=abc#x"},
            "Otwieram stronę: allegro.pl",
        ),
        ("przegladarka_otworz", {"adres": "http://localhost:8000/tajne"}, "Otwieram stronę: localhost"),
        ("przegladarka_otworz", {"adres": "coś dziwnego"}, "Otwieram stronę"),
        ("plik_czytaj", {"nazwa": "/Users/jan/Faktury/fv 12.pdf"}, "Czytam plik: fv 12.pdf"),
        ("pamiec_szukaj", {"zapytanie": "cena\n  paneli"}, "Sprawdzam, co pamiętam: cena paneli"),
        ("pamiec_szukaj", {"zapytanie": "x" * 300}, "Sprawdzam, co pamiętam: " + "x" * 69 + "…"),
        ("poczta_szukaj", {"od": "biuro@firma.pl"}, "Szukam w poczcie: biuro@firma.pl"),
        ("pamiec_szukaj", None, "Sprawdzam, co pamiętam"),
        ("pamiec_szukaj", {"zapytanie": 7}, "Sprawdzam, co pamiętam"),
    ],
)
def test_zdanie_z_bezpiecznym_szczegolem(nazwa, argumenty, pl):
    assert czynnosci.z_narzedzia(nazwa, argumenty).tekst() == pl


def test_hasla_wpisywany_tekst_polecenia_i_zapytania_nigdy_nie_trafiaja_do_zdania():
    tajne = "TAJNE-123"
    for n in narzedzia._wszystkie():
        dozwolone = czynnosci.NARZEDZIA.get(n.nazwa, ("", "", ()))[2]
        for x in ("haslo", "kod", "polecenie", "sql", "tekst", "tresc", "skrypt", "login"):
            if x in n.parametry and not (n.nazwa == "poczta_szukaj" and x in dozwolone):
                c = czynnosci.z_narzedzia(n.nazwa, {x: tajne})
                assert c is None or tajne not in c.tekst(), (n.nazwa, x)


def test_narzedzie_podlaczonej_aplikacji_i_nieznane():
    c = czynnosci.z_narzedzia("allegro_oferty", {"klucz": "x"}, opis="[Allegro, czyta] Lista ofert")
    assert c.tekst() == "Szukam w aplikacji: Allegro" and c.tekst("en") == "Searching an app: Allegro"
    c = czynnosci.z_narzedzia("allegro_zmien", {}, opis="[Allegro, zmienia] Zmień ofertę", czyta=False)
    assert c.tekst(szczegol=False) == "Przygotowuję zmianę w aplikacji"
    assert czynnosci.z_narzedzia("poczta_nowa_funkcja").tekst() == "Pracuję w poczcie"
    assert czynnosci.z_narzedzia("cos_innego") is None


def test_wyszukiwanie_wbudowane_w_program_ai():
    assert czynnosci.z_wbudowanego("WebSearch", {"query": "ceny paneli"}).tekst() == "Szukam w sieci: ceny paneli"
    assert czynnosci.z_wbudowanego("web_search").tekst("en") == "Searching the web"
    assert czynnosci.z_wbudowanego("WebFetch", {"url": "https://gov.pl/a?b=c"}).tekst() == "Czytam stronę: gov.pl"
    assert czynnosci.z_wbudowanego("command_execution", {"command": "ls"}) is None


def test_uzyte_narzedzie_zglasza_czynnosc_takze_z_katalogu_i_mimo_usterki_podgladu():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "aplikacja", prywatna=True), aplikacja="z1", postep=lambda t: None)
    widziane: list[Czynnosc] = []
    try:
        p.czynnosc = widziane.append
        narzedzia.wywolaj(p, "pamiec_szukaj", {"zapytanie": "rabat"})
        narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "procedury_lista", "argumenty": {"szukaj": "x"}})
        assert [c.tekst() for c in widziane] == [
            "Sprawdzam, co pamiętam: rabat",
            "Zaglądam do umiejętności",
        ]
        p.czynnosc = lambda c: 1 / 0
        assert narzedzia.wywolaj(p, "pamiec_szukaj", {"zapytanie": "rabat"})[1] is False
    finally:
        narzedzia.zamknij(token)


def test_kamil_moze_napisac_o_postepie_takze_w_aplikacji():
    migruj()
    kroki: list[str] = []
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "aplikacja", prywatna=True), aplikacja="z1", postep=kroki.append)
    try:
        assert narzedzia.wywolaj(p, "postep", {"tekst": "Arkusz gotowy."})[1] is False and kroki == ["Arkusz gotowy."]
        assert narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": []})[1] is True  # karta pytań: tylko komunikatory
    finally:
        narzedzia.zamknij(token)


def test_narzedzie_wbudowane_w_przebiegu_idzie_do_sterowania():
    s, widziane = Sterowanie(), []
    s.przy_czynnosci += [lambda c: 1 / 0, widziane.append]  # usterka jednego odbiorcy nie zabiera czynności drugiemu
    zdarzenia = [
        Event("tool_call", tool="WebSearch", data={"input": {"query": "VAT 2027"}, "builtin": True}),
        Event("tool_call", tool="mcp__kamil__plik_czytaj", data={"input": {"nazwa": "a.pdf"}, "builtin": False}),
        Event("text", text="Wynik"),
        Event("done", data={"ok": True}),
    ]
    ad = SimpleNamespace(run=lambda acct, req: iter(zdarzenia))
    p = wykonawca._przebieg(ad, None, SimpleNamespace(dopiski=s), "claude")
    assert p.teksty == ["Wynik"] and [c.tekst() for c in widziane] == ["Szukam w sieci: VAT 2027"]
    assert wykonawca._przebieg(ad, None, SimpleNamespace(dopiski=None), "claude").teksty == ["Wynik"]


def test_okno_widzi_co_kamil_robi_teraz_i_bez_powtorek():
    from openkamil.ai import api

    migruj()
    with api.praca_w_rozmowie("z-czynnosci") as praca:
        assert api.postep_zlecenia("z-czynnosci").teraz is None
        for _ in range(2):
            praca.sterowanie.czynnosc(Czynnosc("Czytam plik", "Reading a file", "a.pdf"))
        t = api.postep_zlecenia("z-czynnosci").teraz
        assert (t.pl, t.en, t.szczegol) == ("Czytam plik", "Reading a file", "a.pdf") and len(praca.czynnosci) == 1
        for i in range(50):
            praca.sterowanie.czynnosc(Czynnosc("Czytam plik", "Reading a file", f"{i}.pdf"))
        assert len(praca.czynnosci) == 30
    assert api.postep_zlecenia("z-czynnosci").teraz is None


def test_komunikator_pokazuje_czynnosc_przy_odswiezeniu_bez_dodatkowych_edycji():
    from openkamil.kanaly import karty_tekstowe, slack, teams

    pokazane, zegar = [], [0.0]
    kanal = SimpleNamespace(pokaz_postep=lambda m, w, nr: pokazane.append(w) or "1")
    p = Postep(kanal, Miejsce("slack", "T1", "D1", "1.0"), teraz=lambda: zegar[0], tik_s=None)
    p.start()
    p.dodaj("Sprawdzam faktury.")
    p.czynnosc("Czytam plik: a.pdf")
    p.czynnosc("Czytam plik: b.pdf")
    assert len(pokazane) == 1
    zegar[0] = 61.0
    p.tik()
    assert pokazane[-1].teraz == "Czytam plik: b.pdf" and pokazane[-1].minuty == 1
    for tekst in (
        str(slack.bloki_postepu(pokazane[-1])),
        teams.tekst_postepu(pokazane[-1]),
        karty_tekstowe.karta_postepu(pokazane[-1]).tekst,
    ):
        assert "Czytam plik: b.pdf" in tekst
    p.zakoncz(Stan.GOTOWE)
    assert pokazane[-1].teraz == ""


def test_ile_czesci_jest_gotowych_w_obu_jezykach():
    c = Czynnosc("Szukam w sieci", "Searching the web", "ceny", (2, 5))
    assert c.tekst() == "Szukam w sieci (gotowe 2 z 5 części): ceny"
    assert c.tekst("en", szczegol=False) == "Searching the web (2 of 5 parts done)"
    assert c.zapis()["czesci"] in ((2, 5), [2, 5]) and "czesci" not in Czynnosc("Liczę", "Counting").zapis()
