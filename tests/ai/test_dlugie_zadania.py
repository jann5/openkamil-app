# ruff: noqa: F811  (fikstury z innych plików testów są też nazwami argumentów)
"""Długie zadania: zlecenie na wiele godzin kończy się wynikiem, bez pilnowania i bez zaczynania od nowa.

Program AI jest udawany (podstawiony przebieg), a zegar przyspieszony: zamiast 15 minut przebieg od razu kończy się
„po czasie”, a zamiast godzin czekania na limit konta kolejka próbuje od razu."""

import json
import shutil
import threading
import time
from types import SimpleNamespace

import pytest
from test_przerwana_praca import praca  # noqa: F401  (fikstura: prawdziwa kolejka i prawdziwy wykonawca)
from test_wykonawca import srodowisko  # noqa: F401  (fikstura)

from openkamil import bez_usypiania, komputer, narzedzia, przerwanie
from openkamil import kolejka as kol
from openkamil import wykonawca as w
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.providers.events import classify
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Rodzaj, Zdarzenie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany

SEDZIA_OK = '{"stan": "oddane", "brakuje": "", "za_wczesnie": false}'
KONIEC = "Gotowe: całość zrobiona."
DOSTAWCY = ["claude", "chatgpt"]


@pytest.fixture
def program(monkeypatch):
    """`program(krok)`: `krok(nr, req, praca)` gra jeden przebieg programu AI z narzędziami tego zlecenia i oddaje
    `Przebieg`. Zwraca listę poleceń kolejnych przebiegów."""
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:1")
    for p, odstepy in przerwanie._ODSTEPY_MIN.items():
        if odstepy:  # powody bez ponawiania zostają bez ponawiania
            monkeypatch.setitem(przerwanie._ODSTEPY_MIN, p, (0,))

    def ustaw(krok):
        polecenia = []

        def przebieg(ad, acct, req, dostawca, *a):  # noqa: ARG001
            p = narzedzia._praca(req.mcp_token) if req.mcp_token else None
            if p is None or p.przeglad:  # sędzia końca i przegląd po zleceniu to nie jest praca nad zleceniem
                return w.Przebieg([SEDZIA_OK], sesja="obok")
            polecenia.append(req)
            return krok(len(polecenia), req, p)

        monkeypatch.setattr(w, "_przebieg", przebieg)
        return polecenia

    return ustaw


def po_czasie(sesja_ai: str = "s-1"):
    return w.Przebieg([], uzyl=True, sesja=sesja_ai, po_czasie=True, ostatni="Teraz dalsza część.")


def gotowe(tekst: str = KONIEC, sesja_ai: str = "s-1"):
    return w.Przebieg([tekst], uzyl=True, sesja=sesja_ai)


def blad(kategoria: str):
    return w.Przebieg([], kategoria, True, "s-1", False, ostatni="Sprawdzam dalej.")


def plan(p, zrobione: int, ile: int = 30):
    kroki = [{"opis": f"pozycja {i}", "zrobione": i <= zrobione} for i in range(1, ile + 1)]
    return narzedzia.wywolaj(
        p, "plan_zadania", {"cel": "raport z 30 firm, bez wysyłania", "kroki": kroki, "ustalenia": ["plik: raport.csv"]}
    )


def skonczone(kanal, watek: str = "1.1", czas: float = 30) -> None:
    czekaj_az(lambda: any(KONIEC in t for t in kanal.teksty(watek)), czas=czas)
    czekaj_az(lambda: set(stany().values()) == {kol.GOTOWE}, czas=10)


def wiersz() -> tuple[str, dict]:
    with sesja() as s:
        x = s.query(ZlecenieWKolejce).one()
        return x.stan, json.loads(x.dane)


def odpowiedz_w_watku(r, tekst: str, nr: str, watek: str = "1.1") -> None:
    r.przyjmij(Zdarzenie("slack", "T1", "D1", watek, Rodzaj.WIADOMOSC, nr, autor="U_ANIA", tekst=tekst, prywatna=True))


# --- limit czasu przebiegu i liczby tur ---------------------------------------------------------------------------


@pytest.mark.parametrize("dostawca", DOSTAWCY)
def test_praca_dluzsza_niz_12_przebiegow_konczy_sie_sama(praca, program, dostawca):
    """30 przebiegów po 15 minut to ponad 7 godzin. Dawniej po 12 (3 godziny) człowiek musiał klikać „Dokończ”."""

    def krok(nr, req, p):
        if nr <= 30:
            plan(p, nr - 1)
            return po_czasie()
        return gotowe()

    polecenia = program(krok)
    _, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 30 firmach"))
    skonczone(kanal)
    assert len(polecenia) == 31
    assert {x.native_session for x in polecenia[1:]} == {"s-1"}  # ta sama sesja, nie od zera
    assert not any("Dokończ" in t for t in kanal.teksty("1.1"))


def test_samo_czytanie_nowych_rzeczy_to_tez_postep(praca, program):
    """Badanie albo przegląd poczty godzinami tylko czyta: bez planu, plików i zapisów. To nie jest stanie w miejscu."""

    def krok(nr, req, p):
        if nr <= 20:
            narzedzia.wywolaj(p, "plan_zadania", {})  # to samo wywołanie: nie liczy się drugi raz
            req.wywolania.add(nr)  # nowa strona albo nowe polecenie we wbudowanym narzędziu dostawcy
            return po_czasie()
        return gotowe()

    program(krok)
    _, kanal, r = praca.uruchom("claude")
    r.przyjmij(dm("1.1", "U_ANIA", "przejrzyj rynek i porównaj oferty"))
    skonczone(kanal)


def test_praca_ktora_stoi_w_miejscu_nie_kreci_sie_dobe(praca, program):
    polecenia = program(lambda nr, req, p: po_czasie())
    _, kanal, r = praca.uruchom("claude")
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane"))
    czekaj_az(lambda: list(stany().values()) == [kol.PRZERWANE], czas=30)
    assert len(polecenia) == w.MAX_BEZ_POSTEPU  # po tylu przebiegach bez śladu: ok. 2 godziny, a nie doba


# --- pełny kontekst rozmowy ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("dostawca", DOSTAWCY)
def test_po_przerwie_polecenie_niesie_cel_ustalenia_i_zrobione_kroki(praca, program, dostawca):
    """Program AI skraca długą rozmowę po swojemu, więc to, co ważne, Kamil dostaje z zapisanego planu."""

    def krok(nr, req, p):
        if nr == 1:
            wynik, zle = plan(p, 2, ile=3)
            assert not zle, wynik
            return po_czasie()
        return gotowe()

    polecenia = program(krok)
    _, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 3 firmach"))
    skonczone(kanal)
    dalej = polecenia[1].prompt
    for co in ("raport z 30 firm, bez wysyłania", "[x] pozycja 2", "[ ] pozycja 3", "plik: raport.csv"):
        assert co in dalej
    assert any("Zrobione 2 z 3" in t for t in kanal.teksty("1.1"))


# --- wyczerpany limit konta AI ------------------------------------------------------------------------------------


def test_limit_konta_wraca_tyle_razy_ile_trzeba(praca, program):
    """Zadanie na kilka dni trafia w limit wiele razy. Dawniej po 12 czekaniach kończyło się na „Dokończ”."""

    def krok(nr, req, p):
        return blad("rate_limit") if nr <= 14 else gotowe()

    polecenia = program(krok)
    _, kanal, r = praca.uruchom("claude")
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane"))
    skonczone(kanal)
    assert len(polecenia) == 15  # czekając nie zużywa AI: jeden przebieg na każdy powrót
    assert not any("Kliknij „Dokończ”" in t for t in kanal.teksty("1.1"))


# --- restart, aktualizacja, uśpienie, internet --------------------------------------------------------------------


@pytest.mark.parametrize("dostawca", DOSTAWCY)
def test_restart_w_srodku_przebiegu_wraca_do_tej_samej_sesji_z_planem(praca, program, dostawca):
    stoi, pusc = threading.Event(), threading.Event()

    def krok(nr, req, p):
        if nr == 1:
            if przy := getattr(req, "przy_sesji", None):
                przy("s-przed-restartem")
            plan(p, 2, ile=3)
            stoi.set()
            pusc.wait(30)  # aplikacja ginie w trakcie przebiegu
            return gotowe("za późno")
        return gotowe()

    polecenia = program(krok)
    k, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 3 firmach"))
    assert stoi.wait(20)
    k.zatrzymaj(czekaj=0)
    slady = ustawienia().katalog_danych / "niedokonczone"
    kopia = slady.with_name("niedokonczone-po-awarii")
    shutil.copytree(slady, kopia) if slady.is_dir() else None
    _, po, _ = praca.nowa_kolejka()  # aplikacja wstała od nowa
    try:
        skonczone(po)
    finally:
        pusc.set()
        for t in threading.enumerate():  # spóźniony przebieg kończy się tu, a nie w bazie następnego testu
            if t.name.startswith("zlecenie-"):
                t.join(20)
    drugi = polecenia[1]
    assert drugi.native_session == "s-przed-restartem"
    assert "[x] pozycja 2" in drugi.prompt


def test_zerwany_internet_to_nie_awaria_programu(praca, program):
    """Bez sieci przez dłuższy czas: Kamil próbuje dalej, a nie poddaje się po dwóch próbach."""
    komunikat = "API Error: Unable to connect to API (ECONNRESET)"

    def krok(nr, req, p):
        return blad(classify(komunikat)) if nr <= 6 else gotowe()

    program(krok)
    _, kanal, r = praca.uruchom("claude")
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane"))
    skonczone(kanal)


@pytest.mark.parametrize(
    "komunikat",
    [
        "getaddrinfo ENOTFOUND api.anthropic.com",
        "stream error: error sending request: failed to connect",
        "TypeError: fetch failed",
        "request to https://chatgpt.com failed, reason: connect ETIMEDOUT",
    ],
)
def test_komunikaty_o_sieci(komunikat):
    assert classify(komunikat) == "overloaded"


# --- polecenia w tle ----------------------------------------------------------------------------------------------


class ProgramNaDwieGodziny:
    """Zamiast prawdziwego procesu: program, który potrzebuje 2 godzin. Limit krótszy niż to go przerywa."""

    czuwal: list[bool] = []

    def __init__(self, praca_, do_watku, limit, **_):
        self.limit, self.zatrzymaj = limit, threading.Event()

    def wykonaj(self, _skrypt):
        ProgramNaDwieGodziny.czuwal.append(bez_usypiania.trwa())
        za_dlugo = self.limit < 2 * 60 * 60
        x = komputer.Wynik(None if za_dlugo else 0, "", 7200.0, przekroczony_czas=za_dlugo)
        x.limit_s = self.limit
        return x


def test_program_w_tle_ma_godziny_i_komputer_nie_zasypia(monkeypatch, tmp_path):
    monkeypatch.setattr(bez_usypiania, "_zaloz", lambda: None)
    monkeypatch.setattr(komputer, "_wymagaj_piaskownicy", lambda: None)
    monkeypatch.setattr(komputer, "_przygotuj_folder", lambda *a: None)
    monkeypatch.setattr(komputer, "_Przebieg", ProgramNaDwieGodziny)
    monkeypatch.setattr(komputer, "_oddaj", lambda *a, **k: [])
    monkeypatch.setattr(komputer, "_sprawdz", lambda *a: [])
    ProgramNaDwieGodziny.czuwal = []
    koniec, wyniki = threading.Event(), []
    komputer.uruchom_w_tle("pobierz wszystko", tmp_path, lambda z: (wyniki.append(z), koniec.set()), siec=False)
    assert koniec.wait(10)
    assert "bez błędu" in komputer.polecenie_po_w_tle(wyniki[0])
    assert ProgramNaDwieGodziny.czuwal == [True]


# --- dopisek człowieka w trakcie ----------------------------------------------------------------------------------


@pytest.mark.parametrize("dostawca", DOSTAWCY)
def test_dlugi_dopisek_konczy_sie_w_tej_samej_sesji(praca, program, dostawca):
    """Dopisek w trakcie długiej pracy sam potrzebuje więcej niż jednego przebiegu: dawniej zlecenie na tym stawało."""
    stoi, pusc = threading.Event(), threading.Event()

    def krok(nr, req, p):
        if nr == 1:
            stoi.set()
            pusc.wait(20)
            return gotowe("Zrobione bez dopisku.")
        if nr == 2:
            plan(p, 1, ile=2)
            return po_czasie()
        return gotowe()

    polecenia = program(krok)
    _, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o firmach"))
    assert stoi.wait(20)
    odpowiedz_w_watku(r, "dodaj też telefony", "1.2")
    pusc.set()
    skonczone(kanal)
    assert "dodaj też telefony" in polecenia[1].prompt
    assert {x.native_session for x in polecenia[1:]} == {"s-1"}
    assert not any("Nie skończyłem" in t for t in kanal.teksty("1.1"))


# --- „Zatrzymaj” --------------------------------------------------------------------------------------------------


def test_stop_gasi_tez_program_w_tle(praca, program, monkeypatch):
    """Kamil odpisał „pobieram, dam znać” i czeka na program. „stop” ma zgasić program i skasować powrót."""
    zgaszone = []

    def uruchom_w_tle(polecenie, folder, po_koncu, **_):  # noqa: ARG001
        return SimpleNamespace(id="prog-1", opis="pobieranie")

    monkeypatch.setattr(komputer, "uruchom_w_tle", uruchom_w_tle)
    monkeypatch.setattr(komputer, "zatrzymaj_w_tle", lambda id_, praca=None: zgaszone.append(id_) or True)

    def krok(nr, req, p):
        narzedzia._powloka_uruchom(p, {"polecenie": "pobierz", "w_tle": True, "opis": "pobieranie"})
        return gotowe("Pobieram, dam znać w tym wątku.")

    polecenia = program(krok)
    _, kanal, r = praca.uruchom("claude")
    r.przyjmij(dm("1.1", "U_ANIA", "pobierz cenniki"))
    czekaj_az(lambda: "Pobieram, dam znać w tym wątku." in kanal.teksty("1.1"), czas=20)
    czekaj_az(lambda: kol.PRACUJE not in stany().values())
    odpowiedz_w_watku(r, "stop", "1.2")
    czekaj_az(lambda: zgaszone == ["prog-1"], czas=10)
    assert kol.po_tle.W_TLE not in stany().values()
    time.sleep(0.3)
    assert len(polecenia) == 1


# --- inne zlecenia nie stoją przez jedno długie -------------------------------------------------------------------


def test_krotkie_zlecenie_nie_czeka_na_koniec_dlugiego(praca, program, monkeypatch):
    monkeypatch.setattr(w, "_miejsca", lambda ad: 1)  # jedno miejsce na koncie
    kolejnosc: list[str] = []
    ruszylo = threading.Event()

    def krok(nr, req, p):
        kto = "krótkie" if "krótkie pytanie" in req.prompt else "długie"
        kolejnosc.append(kto)
        if kto == "krótkie":
            return gotowe()
        ruszylo.set()
        time.sleep(0.4)
        ile = kolejnosc.count("długie")
        if ile <= 5:
            plan(p, ile)
            return po_czasie()
        return gotowe()

    program(krok)
    _, kanal, r = praca.uruchom("claude")
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 30 firmach"))
    assert ruszylo.wait(20)
    r.przyjmij(dm("2.1", "U_BARTEK", "krótkie pytanie", rozmowa="D2"))
    skonczone(kanal)
    skonczone(kanal, "2.1")
    assert kolejnosc.index("krótkie") < len(kolejnosc) - 3, kolejnosc


# --- T173: słowo o przerwaniu ginie ------------------------------------------------------------------------------


class KanalKtoryNiePrzyjmuje(Kanal):
    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        raise ConnectionError("brak sieci")

    def napisz(self, rozmowa, tekst):
        raise ConnectionError("brak sieci")


def przerwane_po_restarcie(r) -> int:
    k = kol.KolejkaZlecen(naraz=1)
    id_ = k.dodaj(r, kol.Zlecenie(kol_miejsce("5.1"), "U_ANIA", "policz faktury", [], True), "5.1")
    with sesja() as s:
        x = s.get(ZlecenieWKolejce, id_)
        x.stan, x.proby = kol.PRACUJE, kol.MAX_PROB
    return id_


def kol_miejsce(watek: str):
    from openkamil.rozmowa.model import Miejsce

    return Miejsce("slack", "T1", "D1", watek)


def test_slowo_o_przerwaniu_bez_watku_nie_przepada(praca):
    """Zlecenie bez wątku (stałe zadanie, wiadomość wprost): gdy wysyłka nie wyjdzie, wiadomość czeka i wyjdzie."""
    praca.uruchom("claude")[0].zatrzymaj()
    r = Rozmowa(KanalKtoryNiePrzyjmuje(), lambda z: "nie dojdzie")
    k = kol.KolejkaZlecen(naraz=1)
    id_ = k.dodaj(r, kol.Zlecenie(kol_miejsce(""), "U_ANIA", "policz faktury", [], True), "")
    with sesja() as s:
        x = s.get(ZlecenieWKolejce, id_)
        x.stan, x.proby = kol.PRACUJE, kol.MAX_PROB
    k2 = kol.KolejkaZlecen(naraz=1)
    kol._ustaw(k2)
    k2.zarejestruj(r)
    k2.podnies_po_restarcie()
    k2._powiadom_przerwane()
    assert stany()[id_] == kol.ODDAJE


def test_padl_w_chwili_wysylki_to_powie_przy_nastepnej_okazji(praca, program):
    """Program padł między znacznikiem a wysłaniem: nie wysyłamy drugi raz, ale Kamil mówi o tym przy okazji."""
    program(lambda nr, req, p: gotowe())
    k, kanal, r = praca.uruchom("claude")
    k.zatrzymaj()
    id_ = przerwane_po_restarcie(r)
    with sesja() as s:
        x = s.get(ZlecenieWKolejce, id_)
        d = json.loads(x.dane)
        d[getattr(kol, "NIEPOTWIERDZONE", "powiadomienie_niepotwierdzone")] = True
        x.stan, x.zakonczono, x.dane = kol.PRZERWANE, kol._teraz(), json.dumps(d)
    time.sleep(1.1)
    polecenia = program(lambda nr, req, p: gotowe())
    _, po, r2 = praca.nowa_kolejka()
    r2.przyjmij(dm("6.1", "U_ANIA", "co słychać"))
    czekaj_az(lambda: any(KONIEC in t for t in po.teksty("6.1")), czas=20)
    assert "policz faktury" in polecenia[0].prompt and "przerwało ponowne uruchomienie" in polecenia[0].prompt
