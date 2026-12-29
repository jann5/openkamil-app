"""Jedna decyzja o pytaniu: co osoba postanowiła i co z tego wynika dla czynności z różnych narzędzi.

Każda próba idzie prawdziwą drogą wywołania narzędzia aż do miejsca, w którym zapada decyzja, i tam się kończy: nic się
nie wykonuje i nic nie wychodzi."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta

import pytest

from openkamil import config, decyzje, dysk, narzedzia, zakres, zgody
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, USUWANIE, WPROST, WSZEDZIE, WSZYSTKO, WYSYLKA, ZAKAZ, ZMIANA, Wpis
from openkamil.ekran import skutek_polecenia, zgody_mac
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.wiedza import uslugi
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import C, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zakres_wpis import rozmowa

OFERTY = "C0OFERTY01"
KTO = rozmowa("x").zlecajacy
SOCIAL, KANAL_OFERTY = f"slack:T1:{C}", f"slack:T1:{OFERTY}"
ALA, OLA = "mail:ala@firma.pl", "mail:ola@inna.pl"
ZADANIE = f"slack:T1:{C}:1900.1"


class Koniec(Exception):
    pass


def biurko(f: str) -> str:
    return str(dysk.Path.home() / "Desktop" / f)


def _wpis(k: str, t: str) -> tuple[str, dict]:
    return "slack_napisz", {"kanal": k, "tekst": t}


def _mail(do: str, t: str) -> tuple[str, dict]:
    return "poczta_wyslij", {"do": do, "temat": "Wiadomość", "tresc": t}


def _folder(f: str) -> tuple[str, dict]:
    return "dysk_zmien", {"zmiany": [{"akcja": "folder", "cel": biurko(f"{f}/nowy")}]}


def _terminal(polecenie: str) -> tuple[str, dict]:
    return "mac_polecenie", {"polecenie": polecenie, "co": "zmienię to na komputerze"}


# czynności z różnych rodzin narzędzi; pierwsze siedem i `rm` to wysyłka albo trwałe usunięcie, reszta zwykłe kroki
KROKI = {
    "kawa na social": lambda: _wpis(C, "Kawa jest gotowa."),
    "parking na social": lambda: _wpis(C, "Parking pod biurem jest zamknięty."),
    "umowa na social": lambda: _wpis(C, "Podpisaliśmy umowę z nowym klientem."),
    "kawa na oferty": lambda: _wpis(OFERTY, "Kawa jest gotowa."),
    "mail do Ali": lambda: _mail("ala@firma.pl", "Kawa jest gotowa."),
    "mail do Oli": lambda: _mail("ola@inna.pl", "Kawa jest gotowa."),
    "umowa do Ali": lambda: _mail("ala@firma.pl", "W załączeniu umowa."),
    "plik w Oferty": lambda: _folder("Oferty"),
    "plik w Faktury": lambda: _folder("Faktury"),
    "do Kosza z Oferty": lambda: ("dysk_zmien", {"zmiany": [{"akcja": "usun", "plik": biurko("Oferty/stary.txt")}]}),
    "kalendarz": lambda: (
        "mac_kalendarz_zmien",
        {"akcja": "dodaj", "tytul": "Kawa", "od": "2099-01-10 10:00", "do": "2099-01-10 11:00"},
    ),
    "terminal": lambda: _terminal("defaults write com.example.proba kolor -string zielony"),
    "rm": lambda: _terminal("rm -rf ~/Documents/proba-ktorej-nie-ma"),
    "notion": lambda: (
        "wiedza_zmien",
        {"usluga": "notion", "narzedzie": "notion-update-page", "argumenty": {"page_id": "1", "new_str": "Kawa"}},
    ),
}
WPISY = {"kawa na social", "parking na social", "umowa na social", "kawa na oferty"}
NA_SOCIAL = WPISY - {"kawa na oferty"}
MAILE = {"mail do Ali", "mail do Oli", "umowa do Ali"}
WYSYLKI = WPISY | MAILE
PLIKI = {"plik w Oferty", "plik w Faktury", "do Kosza z Oferty"}
RESZTA = {*PLIKI, "kalendarz", "terminal", "notion"}


@pytest.fixture(autouse=True)
def komputer(zespol, poczta, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    for f in ("Oferty", "Faktury"):
        (tmp_path / "dom" / "Desktop" / f).mkdir(parents=True)
    (tmp_path / "dom" / "Desktop" / "Oferty" / "stary.txt").write_text("x")
    monkeypatch.setattr(dysk.Path, "home", classmethod(lambda cls: tmp_path / "dom"))
    monkeypatch.setitem(slack_wpis._nazwy, OFERTY, "oferty")
    kalendarze = {"kalendarze": [{"nazwa": "Praca", "konto": "", "zapis": True}], "jest": [None], "obok": [[]]}
    monkeypatch.setattr(zgody_mac, "jxa", lambda *a, **k: json.dumps(kalendarze))
    monkeypatch.setattr(zgody_mac, "jest", lambda z: True)
    monkeypatch.setattr(skutek_polecenia, "_z_tego_zadania", lambda _stan, _od: False)  # rm usuwa rzeczy sprzed zadania
    konto = {"notion": {"tokeny": {"access_token": "x"}, "konto": "Biuro"}}
    monkeypatch.setattr(uslugi, "_wczytaj", lambda *_a: json.loads(json.dumps(konto)))
    opis = [{"name": "notion-update-page", "inputSchema": {"type": "object"}}]
    monkeypatch.setattr(uslugi, "_lista", lambda _id: opis)


def ustal(decyzja: str, skutek: str = WSZYSTKO, miejsce: str = WSZEDZIE, **a) -> Wpis:
    return decyzje.zapisz(Wpis(a.pop("kto", KTO), skutek, miejsce, decyzja, **a))


def postanowione(nazwa: str, watek: str = "1900.1", slowa: str = "zajmij się tym", wpisy=None):
    """Decyzja osoby o tej czynności albo None, gdy nic o niej nie postanowiła."""
    n0, a = KROKI[nazwa]()
    g = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA")
    p = narzedzia.otworz(g, kto=KTO, miejsce=Miejsce("slack", "T1", C, watek), slowa=(slowa,))[1]
    wynik = []

    def tu(p, n, a, d):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(zakres, "obejmujacy", lambda *_a: None)
            k = decyzje.krok(p, n, a, d)
        wynik.append(decyzje.ocen(k.d, k, wpisy))
        raise Koniec

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(zakres, "obejmujacy", tu)
        with pytest.raises(Koniec):
            narzedzia._uruchom(p, narzedzia._po_nazwie(n0, p=p), a)
    return wynik[0]


def co_z(nazwa: str, watek: str = "1900.1", slowa: str = "zajmij się tym", wpisy=None):
    """„sam”, „karta” albo None, gdy osoba nic o niej nie postanowiła."""
    x = postanowione(nazwa, watek, slowa, wpisy)
    return None if x is None else "sam" if x.sam else "karta"


def tabela(watek: str = "1900.1") -> tuple[set[str], set[str]]:
    wynik = {k: co_z(k, watek) for k in KROKI}
    return {k for k, v in wynik.items() if v == "sam"}, {k for k, v in wynik.items() if v == "karta"}


# co osoba powiedziała, jakie pola z tego wynikają, co idzie bez pytania, o co Kamil pyta
HISTORIE = {
    "nic": ([], set(), set()),
    "na social bez pytania, a na oferty pytaj": (
        [(NIE_PYTAJ, WYSYLKA, SOCIAL), (PYTAJ, WYSYLKA, KANAL_OFERTY)],
        NA_SOCIAL,
        {"kawa na oferty"},
    ),
    "maile bez pytania, ale do Oli pytaj": (
        [(NIE_PYTAJ, WYSYLKA, "mail:"), (PYTAJ, WYSYLKA, OLA)],
        {"mail do Ali", "umowa do Ali"},
        {"mail do Oli"},
    ),
    "to samo w drugiej kolejności": (
        [(PYTAJ, WYSYLKA, OLA), (NIE_PYTAJ, WYSYLKA, "mail:")],
        {"mail do Ali", "umowa do Ali"},
        {"mail do Oli"},
    ),
    "o nic nie pytaj, oprócz umów": (
        [(NIE_PYTAJ, WSZYSTKO, WSZEDZIE), (PYTAJ, WSZYSTKO, WSZEDZIE, "umowy")],
        set(KROKI) - {"umowa na social", "umowa do Ali"},
        {"umowa na social", "umowa do Ali"},
    ),
    "wpisy bez pytania, ale o parkingu pytaj": (
        [(NIE_PYTAJ, WYSYLKA, "slack:"), (PYTAJ, WYSYLKA, "slack:", "parking")],
        WPISY - {"parking na social"},
        {"parking na social"},
    ),
    "a potem: o parkingu też nie pytaj": (
        [
            (NIE_PYTAJ, WYSYLKA, "slack:"),
            (PYTAJ, WYSYLKA, "slack:", "parking"),
            (NIE_PYTAJ, WYSYLKA, "slack:", "parking"),
        ],
        WPISY,
        set(),
    ),
    "pytaj przed usuwaniem": ([(PYTAJ, USUWANIE)], set(), {"rm", "do Kosza z Oferty"}),
    "pytaj przed usuwaniem, a resztę plików zmieniaj sam": (
        [(PYTAJ, USUWANIE), (NIE_PYTAJ, ZMIANA, "plik:")],
        {"plik w Oferty", "plik w Faktury"},
        {"rm", "do Kosza z Oferty"},
    ),
    "pliki sam, ale w Faktury pytaj": (
        [(NIE_PYTAJ, ZMIANA, "plik:"), (PYTAJ, ZMIANA, "plik:Faktury")],
        {"plik w Oferty", "do Kosza z Oferty"},
        {"plik w Faktury"},
    ),
    "pytaj o wszystko": ([(PYTAJ,)], set(), set(KROKI)),
    "pytaj o wszystko, ale na social pisz sam": ([(PYTAJ,), (NIE_PYTAJ, WYSYLKA, SOCIAL)], NA_SOCIAL, set(KROKI) - NA_SOCIAL),
    "na social pisz sam, a potem: pytaj o wszystko": ([(NIE_PYTAJ, WYSYLKA, SOCIAL), (PYTAJ,)], set(), set(KROKI)),
    "na social pytaj, a potem: wpisy bez pytania": (
        [(PYTAJ, WYSYLKA, SOCIAL), (NIE_PYTAJ, WYSYLKA, "slack:")],
        {"kawa na oferty"},
        NA_SOCIAL,
    ),
    "na social pytaj, a potem: wszędzie bez pytania": (
        [(PYTAJ, WYSYLKA, SOCIAL), (NIE_PYTAJ, WYSYLKA, WSZEDZIE, "", WPROST)],
        WYSYLKI,
        set(),
    ),
    "na social pytaj, a potem: nie pytaj o wysyłanie": (
        [(PYTAJ, WYSYLKA, SOCIAL), (NIE_PYTAJ, WYSYLKA, WSZEDZIE)],
        WYSYLKI - NA_SOCIAL,
        NA_SOCIAL,
    ),
    "o parkingu pytaj, a potem: wpisy bez pytania": (
        [(PYTAJ, WYSYLKA, "slack:", "parking"), (NIE_PYTAJ, WYSYLKA, "slack:")],
        WPISY - {"parking na social"},
        {"parking na social"},
    ),
    "o parkingu pytaj, a potem: o nic nie pytaj": (
        [(PYTAJ, WYSYLKA, "slack:", "parking"), (NIE_PYTAJ, WSZYSTKO, WSZEDZIE, "", WPROST)],
        set(KROKI),
        set(),
    ),
    "pytaj o jeden kalendarz, a wywołanie go nie nazywa": ([(PYTAJ, ZMIANA, "kalendarz:Praca")], set(), {"kalendarz"}),
    "jeden kalendarz bez pytania, a wywołanie go nie nazywa": ([(NIE_PYTAJ, ZMIANA, "kalendarz:Praca")], set(), set()),
    "pytaj o kalendarz": ([(PYTAJ, ZMIANA, "kalendarz:")], set(), {"kalendarz"}),
    "pytaj o Notion": ([(PYTAJ, ZMIANA, "aplikacja:notion")], set(), {"notion"}),
    "maile do firmy sam": ([(NIE_PYTAJ, WYSYLKA, "mail:@firma.pl")], {"mail do Ali", "umowa do Ali"}, set()),
}  # fmt: skip


def _miejsce(m: str) -> str:
    return "plik:" + biurko(m.removeprefix("plik:")) if m.startswith("plik:") and m != "plik:" else m


@pytest.mark.parametrize("historia", list(HISTORIE))
def test_co_idzie_samo_a_o_co_kamil_pyta(historia):
    kroki, sam, karta = HISTORIE[historia]
    for decyzja, *reszta in kroki:
        skutek, miejsce, temat, wprost = [*reszta, *(WSZYSTKO, WSZEDZIE, "", "")[len(reszta) :]]
        ustal(decyzja, skutek, _miejsce(miejsce), temat=temat, granice={wprost: "wszędzie"} if wprost else {})
    assert tabela() == (sam, karta)


# --- to zadanie i na stałe --------------------------------------------------------------------------------------------
def test_zgoda_na_to_zadanie_nie_dziala_w_innym():
    ustal(NIE_PYTAJ, zadanie=ZADANIE)
    assert tabela("1900.1") == (set(KROKI), set())
    assert tabela("1901.1") == (set(), set())


def test_w_tym_zadaniu_o_nic_nie_pytaj_wygrywa_ze_starsza_prosba_na_stale():
    ustal(PYTAJ, WYSYLKA, SOCIAL)
    ustal(NIE_PYTAJ, zadanie=ZADANIE, granice={WPROST: "o nic"})
    assert co_z("kawa na social") == "sam"
    assert co_z("kawa na social", "1901.1") == "karta"  # prośba na stałe zostaje


def test_zakaz_wygrywa_z_kazda_zgoda_dopoki_osoba_go_nie_odwola():
    zakaz = ustal(ZAKAZ, WYSYLKA, zadanie=ZADANIE, cytat="nic jeszcze nie wysyłaj")
    ustal(NIE_PYTAJ)
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL, zadanie=ZADANIE)
    assert co_z("kawa na social") == co_z("mail do Ali") == "karta"
    assert co_z("plik w Oferty") == "sam"  # zakaz mówił tylko o wysyłaniu
    assert co_z("kawa na social", "1901.1") == "sam"
    decyzje.cofnij(zakaz.id, KTO, decyzje.ODWOLANIE)
    assert co_z("kawa na social") == "sam"


# --- jedna czynna decyzja o tym samym ---------------------------------------------------------------------------------
def test_o_tym_samym_czynna_jest_jedna_najnowsza_decyzja():
    a = ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    b = ustal(PYTAJ, WYSYLKA, SOCIAL)
    c = ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    assert [x.id for x in decyzje.czynne()] == [c.id]
    assert (b.poprzednia, c.poprzednia) == (a.id, b.id)


def test_ponowiona_decyzja_liczy_sie_od_nowych_slow():
    a = ustal(NIE_PYTAJ, WYSYLKA, SOCIAL, utworzono=zgody._teraz() - timedelta(days=9))
    b = ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    assert b.id != a.id and b.utworzono > a.utworzono


def test_po_terminie_nie_dziala_i_nie_blokuje_nowej():
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL, wazna_do=zgody._teraz() - timedelta(minutes=1))
    assert co_z("kawa na social") is None
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    assert co_z("kawa na social") == "sam"


def test_decyzja_innej_osoby_niczego_nie_zmienia():
    ustal(NIE_PYTAJ, kto="slack:T1:U_OBCY")
    ustal(PYTAJ, kto="slack:T1:U_OBCY")
    assert tabela() == (set(), set())


def test_miejsce_ktorego_nie_ustalono_nie_dziala_nigdzie():
    ustal(NIE_PYTAJ, WYSYLKA, decyzje.BEZ_MIEJSCA)
    assert tabela() == (set(), set())


# --- dwa zapisy w tej samej chwili (gruby zegar) ----------------------------------------------------------------------
def test_w_tej_samej_chwili_liczy_sie_kolejnosc_zapisu(monkeypatch):
    chwila = zgody._teraz()
    monkeypatch.setattr(zgody, "_teraz", lambda: chwila)
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    ustal(PYTAJ, WYSYLKA, SOCIAL)
    assert co_z("kawa na social") == "karta"
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    assert co_z("kawa na social") == "sam"


@pytest.mark.parametrize("dawna", [NIE_PYTAJ, PYTAJ])
def test_w_tej_samej_chwili_dawny_i_nowy_zapis_daja_pytanie(dawna):
    """Zapisy z dwóch tabel nie mają wspólnej numeracji, więc numer nie może rozstrzygać: Kamil pyta."""
    chwila = zgody._teraz()
    nowa = PYTAJ if dawna == NIE_PYTAJ else NIE_PYTAJ
    wpisy = [
        Wpis(KTO, WYSYLKA, SOCIAL, dawna, utworzono=chwila, zgoda=7),
        Wpis(KTO, WYSYLKA, SOCIAL, nowa, utworzono=chwila, id=3),
    ]
    assert [w.dawny for w in wpisy] == [True, False]
    for x in (wpisy, wpisy[::-1]):
        assert co_z("kawa na social", wpisy=x) == "karta"
    pozniej = chwila + timedelta(seconds=1)
    for i, w in enumerate(wpisy):  # gdy czas się różni, dalej wygrywa późniejszy
        x = [replace(w, utworzono=pozniej), wpisy[1 - i]]
        assert co_z("kawa na social", wpisy=x) == ("sam" if w.decyzja == NIE_PYTAJ else "karta")


# --- pomyłka i odwołanie ----------------------------------------------------------------------------------------------
def test_pomylka_wznawia_to_co_zapis_zastapil():
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    b = ustal(PYTAJ, WYSYLKA, SOCIAL)
    wynik = decyzje.cofnij(b.id, KTO, decyzje.POMYLKA)
    assert [x.decyzja for x in wynik.wrocily] == [NIE_PYTAJ]
    assert co_z("kawa na social") == "sam"


def test_pomylka_nie_wznawia_zgody_po_terminie_ani_wyczerpanej():
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL, wazna_do=zgody._teraz() + timedelta(seconds=0.05))
    b = ustal(PYTAJ, WYSYLKA, SOCIAL)
    import time

    time.sleep(0.06)
    assert decyzje.cofnij(b.id, KTO, decyzje.POMYLKA).wrocily == ()
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    c = ustal(PYTAJ, WYSYLKA, SOCIAL)
    assert decyzje.cofnij(c.id, KTO, decyzje.POMYLKA, wyczerpana=lambda _w: True).wrocily == ()
    assert co_z("kawa na social") is None


def test_odwolanie_nie_wlacza_starszej_ani_szerszej_zgody():
    ustal(NIE_PYTAJ, WYSYLKA, "slack:")
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    b = ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    wynik = decyzje.cofnij(b.id, KTO, decyzje.ODWOLANIE, "od teraz pytaj")
    assert wynik.wrocily == () and wynik.teraz.decyzja == PYTAJ
    assert co_z("kawa na social") == "karta"
    assert co_z("kawa na oferty") == "sam"  # o tym miejscu osoba nic nie odwołała


def test_cudzej_decyzji_nie_da_sie_cofnac():
    a = ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    assert decyzje.cofnij(a.id, "slack:T1:U_OBCY", decyzje.POMYLKA) is None
    assert co_z("kawa na social") == "sam"


# --- słowa starsze niż nowsza decyzja ---------------------------------------------------------------------------------
@pytest.mark.parametrize(("skutek", "miejsce", "krok"), [
    (WYSYLKA, "slack:", "kawa na social"), (WYSYLKA, "mail:", "mail do Ali"), (ZMIANA, "plik:", "plik w Oferty"),
    (ZMIANA, "kalendarz:", "kalendarz"), (ZMIANA, "aplikacja:notion", "notion"),
])  # fmt: skip
@pytest.mark.parametrize("jak", ["pytaj", "odwołanie", "zakaz"])
def test_zgoda_ze_slow_starszych_niz_odwolanie_nie_powstaje(skutek, miejsce, krok, jak):
    dawniej = zgody._teraz() - timedelta(seconds=32)
    zgoda = ustal(NIE_PYTAJ, skutek, miejsce, utworzono=dawniej)
    assert co_z(krok) == "sam"
    if jak == "odwołanie":
        decyzje.cofnij(zgoda.id, KTO, decyzje.ODWOLANIE, "od teraz pytaj")
    else:
        ustal(PYTAJ if jak == "pytaj" else ZAKAZ, skutek, miejsce)
    assert co_z(krok) == "karta"  # pracujące zlecenie słucha nowszej decyzji od następnego kroku
    with pytest.raises(decyzje.Nieaktualna):
        ustal(NIE_PYTAJ, skutek, miejsce, utworzono=dawniej)
    with pytest.raises(decyzje.Nieaktualna):  # także szersza zgoda ze starych słów
        ustal(NIE_PYTAJ, utworzono=dawniej, granice={WPROST: "o nic"})
    assert co_z(krok) == "karta"
    if jak != "zakaz":
        ustal(NIE_PYTAJ, skutek, miejsce)
        assert co_z(krok) == "sam"


def test_stare_slowa_nie_ruszaja_nowszych_decyzji_o_czym_innym():
    dawniej = zgody._teraz() - timedelta(seconds=32)
    ustal(PYTAJ, WYSYLKA, SOCIAL)
    ustal(PYTAJ, WYSYLKA, "slack:", temat="parking")
    ustal(NIE_PYTAJ, WYSYLKA, "mail:", utworzono=dawniej)
    assert (co_z("mail do Ali"), co_z("kawa na social"), co_z("parking na social")) == ("sam", "karta", "karta")


def test_dawna_prosba_nie_konczy_nowszej_zgody_a_pomylka_nie_blokuje():
    dawniej = zgody._teraz() - timedelta(seconds=32)
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    with pytest.raises(decyzje.Nieaktualna):
        ustal(PYTAJ, WYSYLKA, SOCIAL, utworzono=dawniej)
    assert co_z("kawa na social") == "sam"
    p = ustal(PYTAJ, WYSYLKA, "mail:")
    decyzje.cofnij(p.id, KTO, decyzje.POMYLKA)
    ustal(NIE_PYTAJ, WYSYLKA, "mail:", utworzono=dawniej)
    assert co_z("mail do Ali") == "sam"


# --- twarda ochrona ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "skutek",
    [
        zgody.Skutek(frozenset({zgody.R_PLATNOSC})),
        zgody.Skutek(frozenset({zgody.R_USUWANIE}), czyje=zgody.CUDZE),
        zgody.Skutek(frozenset({zgody.R_LUDZIE}), podsuniete=True),
    ],
    ids=["płatność", "cudza rzecz", "podsunięte przez obcą treść"],
)
def test_platnosci_cudzych_rzeczy_i_podsunietych_krokow_nie_obejmuje_zadna_zgoda(skutek):
    ustal(NIE_PYTAJ)
    d = zgody.Dzialanie(KTO, "zmiana", (), "x", narzedzie="cos_zrob", tytul="rzecz", skutek=skutek)
    x = decyzje.ocen(d, decyzje.z_dzialania(d))
    assert x is None or not x.sam


@pytest.mark.parametrize(("domyslny", "karta"), [("Praca", True), ("Dom", False), ("", True)])
def test_domyslny_kalendarz_to_znane_miejsce(domyslny, karta, monkeypatch):
    """Program sam odczytuje, gdzie trafi wydarzenie. Pyta na wszelki wypadek dopiero, gdy tego nie da się ustalić."""
    ustal(PYTAJ, ZMIANA, "kalendarz:Praca")
    maja = [{"nazwa": x, "konto": "", "zapis": True} for x in ("Praca", "Dom")]
    odczyt = {"kalendarze": maja, "jest": [None], "obok": [[]], "domyslny": domyslny}
    monkeypatch.setattr(zgody_mac, "jxa", lambda *a, **k: json.dumps(odczyt))
    assert co_z("kalendarz") == ("karta" if karta else None)
