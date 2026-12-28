"""Formularz: kilka brakujących danych raz, w jednym oknie. Co wolno wpisać, kto może wysłać i co robi potem Kamil."""

from __future__ import annotations

import json
import time

import pytest

from openkamil import formularz, narzedzia, pytania
from openkamil.__main__ import migruj
from openkamil.kanaly import karty_tekstowe, slack_formularz, slowa_kart, teams_formularz
from openkamil.kanaly import slack as kanal_slacka
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Odpowiedz, Rozmowa, Zlecenie
from openkamil.rozmowa.model import Miejsce

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_karty_po_restarcie import ZKartami, dane, restart
from .test_kolejka_trwala import czekaj_az, dm, kolejka, stany  # noqa: F401
from .test_pytania import KTO_ANIA, WATEK, SlackZPytaniami, praca, slack  # noqa: F401
from .test_zgoda import bloki, przyciski

M = Miejsce("slack", ZESPOL, "D1", WATEK)
UMOWA = [
    {"etykieta": "Nazwa firmy klienta", "propozycja": "Lipa Sp. z o.o."},
    {"etykieta": "Podpisanie", "rodzaj": "data"},
    {"etykieta": "Opłata miesięczna", "rodzaj": "kwota"},
    {"etykieta": "Forma", "rodzaj": "wybor", "opcje": ["Najem", "Dzierżawa"], "propozycja": "najem"},
]


@pytest.fixture(autouse=True)
def czysta_pamiec():
    yield
    for a in list(pytania._ankiety.values()):  # noqa: SLF001
        pytania.wycofaj(a.id)


def nowy(pola=UMOWA, wznow=None, na_kanale=False, en=False) -> tuple[pytania.Ankieta, list[str]]:
    ruszyl: list[str] = []
    a = pytania.zapisz(formularz.sprawdz_pola(pola), KTO_ANIA, KTO_ANIA, en, "Dane do umowy")
    pytania.przypisz(
        a.id,
        miejsce=M,
        zadanie="przygotuj umowę",
        wznow=wznow or (lambda x: ruszyl.append(pytania.polecenie_wznowienia(x))),
        odswiez=None,
        na_kanale=na_kanale,
    )
    return a, ruszyl


def _formularz_zadaj(p, argumenty: dict) -> tuple[str, bool]:
    """Tak, jak wywołuje je model: przez katalog, bo opis narzędzia ładuje się dopiero, gdy jest potrzebny."""
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "formularz_zadaj", "argumenty": argumenty})


# --- pola ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("rodzaj", "wpisane", "zapisane"),
    [
        ("tekst", "  Jan   Lipa ", "Jan Lipa"),
        ("liczba", "1 250,5", "1 250,5"),
        ("kwota", "1200 zł", "1200 zł"),
        ("kwota", "€99.90", "€99.90"),
        ("data", "31.12.2026", "2026-12-31"),
        ("godzina", "9:05", "09:05"),
        ("data_godzina", "31.12.2026 o 9:05", "2026-12-31 09:05"),
        ("email", "a@firma.pl; b@firma.pl", "a@firma.pl, b@firma.pl"),
        ("wybor", "excel", "Excel"),
        ("wybor_kilka", "pdf, excel", "Excel; PDF"),
        ("tak_nie", "nie", "Nie"),
        ("osoba", "Ania Lipa", "Ania Lipa"),
        ("plik", "umowa.pdf", "umowa.pdf"),
    ],
)
def test_kazdy_rodzaj_pola_przyjmuje_to_co_wpisze_czlowiek(rodzaj, wpisane, zapisane):
    opcje = {"opcje": ["Excel", "PDF", "Arkusz"]} if rodzaj.startswith("wybor") else {}
    a, ruszyl = nowy([{"etykieta": "Pole", "rodzaj": rodzaj, **opcje}])
    r = formularz.wyslij(a.id, {0: wpisane}, KTO_ANIA)
    assert r.ok and a.odpowiedzi == [zapisane] and f"- Pole → {zapisane}" in ruszyl[0]


@pytest.mark.parametrize(
    ("rodzaj", "wpisane", "rada"),
    [
        ("data", "31.02.2026", "Wpisz datę"),
        ("data_godzina", "31.12.2026", "dzień i godzinę"),
        ("godzina", "25:00", "Wpisz godzinę"),
        ("liczba", "dużo", "Wpisz liczbę"),
        ("kwota", "tanio", "Wpisz kwotę"),
        ("email", "ania", "cały adres"),
    ],
)
def test_zla_wartosc_zostawia_formularz_i_mowi_co_poprawic(rodzaj, wpisane, rada):
    a, ruszyl = nowy([{"etykieta": "Nazwa"}, {"etykieta": "Pole", "rodzaj": rodzaj}])
    r = formularz.wyslij(a.id, {0: "Lipa", 1: wpisane}, KTO_ANIA)
    assert not r.ok and list(r.bledy) == [1] and rada in r.bledy[1] and r.bledy[1].en != r.bledy[1]
    assert a.stan == pytania.CZEKA and a.odpowiedzi == [] and ruszyl == []


def test_model_dostaje_powod_i_droge_gdy_pola_sa_zle():
    for pola, fragment in [
        ([], "listę pól"),
        ([{"etykieta": f"P{i}"} for i in range(9)], "najwyżej 8"),
        ([{"etykieta": "A"}, {"etykieta": "a"}], "już jest"),
        ([{"etykieta": "A", "rodzaj": "kolor"}], "rodzaj to jeden z"),
        ([{"etykieta": "A", "rodzaj": "wybor", "opcje": ["x"]}], "2–12"),
        ([{"etykieta": "A", "rodzaj": "data", "propozycja": "jutro"}], "zła propozycja"),
    ]:
        with pytest.raises(pytania.BladPytan, match=fragment):
            formularz.sprawdz_pola(pola)


# --- hasła i klucze -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("etykieta", ["Hasło do panelu", "Klucz API", "PIN", "Kod z SMS", "Numer karty", "API key"])
def test_pola_na_haslo_nie_ma_a_kamil_wie_jak_zrobic_to_bezpiecznie(etykieta):
    with pytest.raises(pytania.BladPytan, match="przegladarka_pokaz_czlowiekowi"):
        formularz.sprawdz_pola([{"etykieta": etykieta}])


@pytest.mark.parametrize("etykieta", ["Hasło reklamowe kampanii", "Kod pocztowy", "Kluczowe wnioski", "Numer umowy"])
def test_zwykle_pole_z_podobnym_slowem_przechodzi(etykieta):
    assert formularz.sprawdz_pola([{"etykieta": etykieta}])


def test_haslo_wpisane_w_zwykle_pole_nie_idzie_do_modelu():
    a, ruszyl = nowy([{"etykieta": "Uwagi", "rodzaj": "dlugi_tekst"}])
    for tajne in ("hasło: Zima2026!", "sk-ant-abcdefghijklmnop1234", "ghp_abcdefghijklmnopqrstuvwx"):
        r = formularz.wyslij(a.id, {0: tajne}, KTO_ANIA)
        assert not r.ok and "bezpieczne okno" in r.tekst and tajne not in r.tekst
    assert ruszyl == [] and a.odpowiedzi == []


# --- kto i ile razy -----------------------------------------------------------------------------------------------------
def test_wypelnia_tylko_pytana_osoba_i_tylko_raz():
    a, ruszyl = nowy()
    obcy = f"slack:{ZESPOL}:{BARTEK}"
    assert not formularz.wyslij(a.id, {0: "Dąb"}, obcy).ok and not formularz.zdecyduj_sam(a.id, obcy).ok
    assert formularz.bledy(a.id, {1: "zła data"}, obcy) == {}  # cudzy formularz niczego nie zdradza
    assert formularz.wyslij(a.id, {0: "Dąb"}, KTO_ANIA).ok
    assert not formularz.wyslij(a.id, {0: "Klon"}, KTO_ANIA).ok and not formularz.zdecyduj_sam(a.id, KTO_ANIA).ok
    assert pytania.odpowiedz_wiadomoscia(M, KTO_ANIA, "jednak Klon") is None
    assert len(ruszyl) == 1 and "→ Dąb" in ruszyl[0] and pytania.PUSTE in ruszyl[0]


def test_gdy_praca_nie_moze_ruszyc_formularz_czeka_i_przyjmuje_dane_za_drugim_razem():
    proby = []

    def wznow(a):
        proby.append(list(a.odpowiedzi))
        if len(proby) == 1:
            raise RuntimeError("kolejka stoi")

    a, _ = nowy(wznow=wznow)
    r = formularz.wyslij(a.id, {0: "Dąb"}, KTO_ANIA)
    assert not r.ok and r.tekst == pytania.NIE_DOSZLO and a.stan == pytania.CZEKA and a.odpowiedzi == []
    assert formularz.wyslij(a.id, {0: "Dąb"}, KTO_ANIA).ok and proby[0] == proby[1]


# --- cisza --------------------------------------------------------------------------------------------------------------
def test_po_ciszy_kamil_bierze_swoje_propozycje_ale_nie_zgaduje_kwoty():
    a, ruszyl = nowy()
    assert a.budzik is not None and a.budzik.interval == 600
    assert pytania.bez_odpowiedzi(a.id, 0)
    t = ruszyl[0]
    assert f"Opłata miesięczna → {pytania.CZEKAM}" in t and f"Nazwa firmy klienta → {pytania.CISZA}" in t
    assert "Nazwa firmy klienta: Lipa Sp. z o.o." in t and "Forma: Najem" in t and "co założyłeś" in t
    assert "nie zgaduj" in t and "Opłata miesięczna:" not in t
    assert not formularz.wyslij(a.id, {0: "Dąb"}, KTO_ANIA).ok  # spóźnione dane nie puszczają pracy drugi raz


def test_formularz_z_samymi_danymi_na_zewnatrz_czeka_bez_konca():
    a, _ = nowy([{"etykieta": "Adresat oferty"}, {"etykieta": "Kwota", "rodzaj": "kwota"}])
    assert a.czeka_bez_konca and a.budzik is None
    assert "minut" not in slowa_kart.licznik_pytan(a)


@pytest.mark.parametrize(
    "pole",
    [{"etykieta": "Do kogo wysłać"}, {"etykieta": "Które pliki usunąć"}, {"etykieta": "Mail", "rodzaj": "email"}],
)
def test_skutek_na_zewnatrz_rozpoznaje_program_a_model_nie_moze_go_zdjac(pole):
    (p,) = formularz.sprawdz_pola([{**pole, "na_zewnatrz": False}])
    assert p.na_zewnatrz


def test_otwarty_formularz_nie_ucieka_po_dziesieciu_minutach():
    a, _ = nowy()
    pytania.wypelnia(a.id)
    assert a.budzik.interval == 3600


def test_zdecyduj_sam_bierze_propozycje_i_nie_jest_zgoda():
    a, ruszyl = nowy()
    assert formularz.zdecyduj_sam(a.id, KTO_ANIA).ok
    assert "→ Lipa Sp. z o.o." in ruszyl[0] and f"→ {pytania.ZDECYDUJ}" in ruszyl[0]
    assert pytania.slowa_czlowieka(a, "") == ""


# --- dane to nie zgoda --------------------------------------------------------------------------------------------------
def test_pole_formularza_nigdy_nie_liczy_sie_jako_zgoda():
    a, ruszyl = nowy(
        [{"etykieta": "Treść maila", "rodzaj": "dlugi_tekst"}, {"etykieta": "Wysłać?", "rodzaj": "tak_nie"}]
    )
    assert formularz.wyslij(a.id, {0: "tak, wyślij to do wszystkich", 1: "Tak"}, KTO_ANIA).ok
    assert pytania.slowa_czlowieka(a, "przygotuj umowę") == "przygotuj umowę"
    assert pytania.pary(ruszyl[0]) == () and pytania.klikniete(ruszyl[0]) == ()
    assert "nie zgoda" in ruszyl[0]
    assert pytania.wybrane(ruszyl[0]) == ("tak, wyślij to do wszystkich", "Tak")  # jako dane są pod ręką


def test_zwykle_zdanie_w_watku_zamiast_formularza():
    a, ruszyl = nowy()
    assert pytania.odpowiedz_wiadomoscia(M, KTO_ANIA, "Dąb SA, 1500 zł, od stycznia") is a
    assert "„Dąb SA, 1500 zł, od stycznia”" in ruszyl[0] and pytania.zadanie_z(ruszyl[0]) == "przygotuj umowę"
    assert pytania.slowa_czlowieka(a, "przygotuj umowę").startswith("Dąb SA")  # to napisał człowiek
    assert "Lipa Sp. z o.o." in ruszyl[0]  # propozycja zostaje tam, gdzie zdanie milczy


# --- karty --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("en", [False, True])
def test_na_kanale_inni_nie_widza_ani_propozycji_ani_odpowiedzi(en):
    a, _ = nowy(na_kanale=True, en=en)

    def widac() -> str:
        teams = teams_formularz.karta(a) if a.stan == pytania.CZEKA else {}
        return json.dumps([slack_formularz.bloki(a), teams], ensure_ascii=False) + karty_tekstowe.karta_pytan(a).tekst

    assert "Lipa" not in widac() and "Nazwa firmy klienta" in widac()
    assert ("only you and Kamil" if en else "tylko Ty i Kamil") in widac()
    assert "Lipa" in json.dumps(slack_formularz.okno(a, "C1", "1.1"), ensure_ascii=False)  # okienko widzi tylko pytany
    assert formularz.wyslij(a.id, {0: "Dąb", 2: "1500 zł"}, KTO_ANIA).ok
    na_karcie = str(slowa_kart.odpowiedzi_na_karcie(a)) + str(kanal_slacka.bloki_pytan(a))
    assert "Dąb" not in na_karcie and "1500" not in na_karcie and ("filled in" if en else "wypełnione") in na_karcie


def test_okienko_slacka_ma_wlasciwe_pola_i_oddaje_wartosci():
    pola = [
        {"etykieta": "Kiedy", "rodzaj": "data_godzina", "propozycja": "31.12.2026 14:30"},
        {"etykieta": "Formaty", "rodzaj": "wybor_kilka", "opcje": ["Excel", "PDF"], "propozycja": "PDF"},
        {"etykieta": "Kto", "rodzaj": "osoba"},
        {"etykieta": "Umowa", "rodzaj": "plik"},
        {"etykieta": "Pilne", "rodzaj": "tak_nie"},
    ]
    a, _ = nowy(pola, en=True)
    b = slack_formularz.okno(a, "D1", WATEK)["blocks"][1:]
    typy = [x["element"]["type"] for x in b]
    assert typy == ["datetimepicker", "multi_static_select", "users_select", "file_input", "static_select"]
    assert [o["text"]["text"] for o in b[4]["element"]["options"]] == ["Yes", "No"]
    stan = {
        "pole_0": {"kamil_pole": {"selected_date_time": b[0]["element"]["initial_date_time"]}},
        "pole_1": {"kamil_pole": {"selected_options": b[1]["element"]["initial_options"]}},
        "pole_2": {"kamil_pole": {"selected_user": ANIA}},
        "pole_3": {"kamil_pole": {"files": [{"name": "umowa.pdf"}]}},
        "pole_4": {"kamil_pole": {"selected_option": {"value": "1"}}},
    }
    assert slack_formularz.wartosci(a, {"state": {"values": stan}}) == {
        0: "2026-12-31 14:30",
        1: "PDF",
        2: f"<@{ANIA}>",
        3: "umowa.pdf",
        4: "Nie",
    }


def test_teams_ma_wszystkie_pola_na_jednej_karcie_i_mowi_ktore_poprawic():
    a, _ = nowy()
    karta = json.dumps(teams_formularz.karta(a), ensure_ascii=False)
    assert "Input.Date" in karta and "Input.ChoiceSet" in karta and karta.count('"Action.Execute"') == 2
    r = teams_formularz.klik(a, {"pole_0": "Dąb", "pole_2": "tanio"}, KTO_ANIA)
    assert not r.ok and r.tekst.startswith("Opłata miesięczna: Wpisz kwotę")
    assert teams_formularz.klik(a, {"pole_0": "Dąb", "pole_2": "1500 zł", "pole_3": "1"}, KTO_ANIA).ok
    assert a.odpowiedzi == ["Dąb", pytania.PUSTE, "1500 zł", "Dzierżawa"]


# --- narzędzie ----------------------------------------------------------------------------------------------------------
def test_kamil_prosi_raz_a_drugi_formularz_dostaje_droge_dalej(praca):  # noqa: F811
    p, _ = praca
    tekst, blad = _formularz_zadaj(p, {"tytul": "Dane do umowy", "pola": UMOWA})
    assert not blad and "pod Twoją odpowiedzią" in tekst and "„Opłata miesięczna”" in tekst
    assert len(p.pytania) == 1 and pytania.ankieta(p.pytania[0]).kto == KTO_ANIA
    tekst, blad = _formularz_zadaj(p, {"tytul": "Jeszcze", "pola": UMOWA})
    assert blad and "już czekają na człowieka" in tekst and len(p.pytania) == 1


def test_formularz_w_trakcie_pracy_jej_nie_konczy(praca):  # noqa: F811
    from openkamil.sterowanie import Sterowanie

    p, _ = praca
    pokazane = []
    p.bramka = Sterowanie()
    p.bramka.przy_formularzu = lambda id_: pokazane.append(id_) or True
    tekst, blad = _formularz_zadaj(p, {"tytul": "Dane do umowy", "pola": UMOWA})
    assert not blad and "pracuj dalej" in tekst and pokazane == p.formularze and p.pytania == []
    tekst, blad = _formularz_zadaj(p, {"tytul": "Jeszcze", "pola": UMOWA})
    assert blad and "już czeka" in tekst and "Zrób to, co od niego nie zależy" in tekst and len(pokazane) == 1


# --- Slack od początku do końca -------------------------------------------------------------------------------------------
class SlackZFormularzem(SlackZPytaniami):
    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        if len(self.zlecenia) == 1:
            a = pytania.zapisz(formularz.sprawdz_pola(UMOWA), KTO_ANIA, KTO_ANIA, tytul="Dane do umowy")
            return Odpowiedz("Dokończę, gdy wypełnisz formularz.", pytania=(a.id,))
        return Odpowiedz("Umowa gotowa.")

    def okno(self, a: pytania.Ankieta, wpisane: dict[int, dict], kto: str = ANIA) -> None:
        okno = slack_formularz.okno(a, "D1", WATEK)
        stan = {f"pole_{i}": {slack_formularz.POLE: w} for i, w in wpisane.items()}
        self.interakcja(
            {
                "type": "view_submission",
                "team": {"id": ZESPOL},
                "user": {"id": kto, "team_id": ZESPOL},
                "view": {**okno, "id": "V1", "state": {"values": stan}},
            }
        )


@pytest.fixture
def slack_z_formularzem(monkeypatch, request):
    monkeypatch.setattr(SlackZPytaniami, "wykonawca", SlackZFormularzem.wykonawca)
    s = request.getfixturevalue("slack")
    s.__class__ = SlackZFormularzem
    return s


def test_slack_od_karty_do_gotowej_pracy(slack_z_formularzem):
    slack = slack_z_formularzem  # noqa: F811
    slack.wyslij("przygotuj umowę dla nowego klienta")
    (a,) = pytania.czekajace_na(KTO_ANIA)
    assert [b["text"]["text"] for b in przyciski(bloki(slack.karta()))] == ["Wypełnij", "Zdecyduj sam"]
    slack.okno(a, {0: {"value": "Obcy"}}, BARTEK)
    assert a.stan == pytania.CZEKA and len(slack.zlecenia) == 1
    slack.okno(a, {0: {"value": "Dąb SA"}, 1: {"selected_date": "2026-12-31"}, 2: {"value": "1500 zł"}})
    slack.okno(a, {0: {"value": "Dąb SA"}})  # Slack wysłał to samo drugi raz
    assert len(slack.zlecenia) == 2 and slack.atrapa.wyslane()[-1]["text"] == "Umowa gotowa."
    z = slack.zlecenia[1]
    assert "→ Dąb SA" in z.tekst and "→ 2026-12-31" in z.tekst
    assert z.wlasne == "przygotuj umowę dla nowego klienta"
    assert "Dąb SA" in json.dumps(bloki(slack.karta()), ensure_ascii=False)


# --- praca w toku i ponowne uruchomienie ----------------------------------------------------------------------------------
def z_formularzem(zlecenia: list[Zlecenie], formularze: list[str], dane_w_pracy: list[str], czeka: float):
    """Kamil pokazuje formularz od razu, pracuje dalej i bierze dane, jeśli przyjdą w porę."""

    def wykonawca(z: Zlecenie):
        zlecenia.append(z)
        if len(zlecenia) > 1:
            return "Umowa gotowa."
        pola = formularz.sprawdz_pola(UMOWA)
        a = pytania.zapisz(pola, "slack:T1:U_ANIA", "slack:T1:U_ANIA", tytul="Dane", zlecenie=z.sterowanie.id)
        assert z.sterowanie.przy_formularzu(a.id)
        formularze.append(a.id)
        koniec = time.monotonic() + czeka
        while time.monotonic() < koniec and not dane_w_pracy:
            dane_w_pracy.extend(z.sterowanie.odbierz())
            time.sleep(0.02)
        if dane_w_pracy:
            z.sterowanie.do_tury()
            z.sterowanie.po_turze(True)
            return "Umowa gotowa."
        return Odpowiedz("Dokończę, gdy wypełnisz formularz.", pytania=(a.id,))

    return wykonawca


def test_dane_w_trakcie_pracy_trafiaja_do_niej_a_nie_do_drugiej(kolejka):  # noqa: F811
    k, kanal = kolejka(), ZKartami()
    zlecenia, formularze, dane_w_pracy = [], [], []
    r = Rozmowa(kanal, z_formularzem(zlecenia, formularze, dane_w_pracy, czeka=5))
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "przygotuj umowę"))
    czekaj_az(lambda: formularze)
    assert kanal.karty == formularze and list(stany().values()) == ["pracuje"]
    assert formularz.wyslij(formularze[0], {0: "Dąb"}, "slack:T1:U_ANIA").ok
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert len(zlecenia) == 1 and "→ Dąb" in dane_w_pracy[0] and kanal.karty == formularze


def test_formularz_przezywa_restart_i_dane_ida_do_pracy_raz(kolejka):  # noqa: F811
    k0, kanal = kolejka(), ZKartami()
    zlecenia, formularze = [], []
    wykonawca = z_formularzem(zlecenia, formularze, [], czeka=0.05)
    r = Rozmowa(kanal, wykonawca)
    k0.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "przygotuj umowę"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.karty == formularze  # pokazany raz, koniec pracy nie dokłada drugiego
    k = restart(k0, kanal, wykonawca)
    try:
        a = pytania.ankieta(formularze[0])
        assert a is not None and a.formularz and a.tytul == "Dane" and a.pytania[2].na_zewnatrz
        assert a.pytania[0].propozycja == "Lipa Sp. z o.o."
        assert formularz.wyslij(a.id, {0: "Dąb", 2: "1500 zł"}, "slack:T1:U_ANIA").ok
        assert not formularz.wyslij(a.id, {0: "Dąb"}, "slack:T1:U_ANIA").ok
        czekaj_az(lambda: len(zlecenia) == 2 and "pracuje" not in stany().values())
        assert "→ Dąb" in zlecenia[1].tekst and pytania.zadanie_z(zlecenia[1].tekst) == "przygotuj umowę"
        assert len(zlecenia) == 2 and "karty" not in dane(min(stany()))[1]
    finally:
        k.zatrzymaj()


def test_narzedzie_mowi_kiedy_formularza_nie_uzywac():
    migruj()
    (n,) = formularz.narzedzia()
    for fragment in ("Najpierw poszukaj", "Nie używaj go, gdy brakuje drobiazgu", "ani do potwierdzenia wysyłki"):
        assert fragment in n.opis
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", autor="U1"), kto="slack:T1:U1", miejsce=M)
    try:
        assert _formularz_zadaj(p, {"tytul": "", "pola": UMOWA})[1] is True
    finally:
        narzedzia.zamknij(token)


UMOWA_Z_LUKAMI = "Zleceniobiorca: ________\n\nPESEL: ________\n\nWynagrodzenie: ........\n\nData i podpis: ________"


def _oddaj_worda(p, nazwa: str, tresc: str) -> str:
    word = {"nazwa": "docx_dokument", "argumenty": {"nazwa": nazwa, "tytul": nazwa, "tresc": tresc}}
    powstal, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", word)
    assert not blad, powstal
    tekst, blad = narzedzia.wywolaj(p, "plik_wyslij", {"plik": f"{nazwa}.docx", "powod": "umowa"})
    assert not blad
    return tekst


def test_oddany_dokument_z_lukami_podpowiada_jeden_formularz_zamiast_listy_brakow(praca):  # noqa: F811
    p, _ = praca
    tekst = _oddaj_worda(p, "umowa", UMOWA_Z_LUKAMI)
    assert "puste miejsca (3)" in tekst and "formularz_zadaj" in tekst  # podpis wpisuje się ręką


def test_podpowiedzi_nie_ma_gdy_nie_ma_o_co_prosic(praca):  # noqa: F811
    p, _ = praca
    assert "formularz_zadaj" not in _oddaj_worda(p, "gotowa", "Umowa z Anną Nowak, 1 200 zł, od 5 stycznia.")
    assert "formularz_zadaj" not in _oddaj_worda(p, "jedno", "Zleceniobiorca: ________\n\nPodpis: ________")
    p.formularze.append("czeka")
    assert "formularz_zadaj" not in _oddaj_worda(p, "umowa", UMOWA_Z_LUKAMI)


def test_po_odpowiedzi_nie_ma_drugiego_formularza_o_pola_zostawione_puste(praca):  # noqa: F811
    p, _ = praca
    a, ruszyl = nowy()
    p.miejsce = M
    assert "formularz_zadaj" in _oddaj_worda(p, "przed", UMOWA_Z_LUKAMI)  # nikt jeszcze nie odpowiedział
    assert formularz.wyslij(a.id, {0: "Dąb"}, KTO_ANIA).ok
    assert "nie proś o nie drugim formularzem" in ruszyl[0] and "poproś jednym formularzem" not in ruszyl[0]
    assert "formularz_zadaj" not in _oddaj_worda(p, "po", UMOWA_Z_LUKAMI)
    p.miejsce = Miejsce("slack", ZESPOL, "D1", "999.9")  # inny wątek to inna praca
    assert "formularz_zadaj" in _oddaj_worda(p, "inna", UMOWA_Z_LUKAMI)


def test_karta_nie_odhacza_pol_zostawionych_pustych():
    a, _ = nowy()
    assert formularz.wyslij(a.id, {0: "Dąb"}, KTO_ANIA).ok
    assert slowa_kart.odpowiedzi_na_karcie(a) == [("Nazwa firmy klienta", "Dąb")]
    tekst = json.dumps(kanal_slacka.bloki_pytan(a), ensure_ascii=False) + karty_tekstowe.karta_pytan(a).tekst
    assert "Podpisanie" not in tekst and "puste" not in tekst
