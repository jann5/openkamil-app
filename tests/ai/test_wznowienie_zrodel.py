# ruff: noqa: F811  (fikstury z innych plików testów są też nazwami argumentów)
"""Wznowienie po restarcie i przerwie działa tak samo dla każdego źródła zlecenia: komunikator, stałe zadanie, okno
aplikacji i telefon. „Dokończ” zostaje tylko przy działaniu przerwanym w locie i przy „Zatrzymaj”. Długie zadania nie
trzymają wszystkich miejsc.

Program AI jest udawany. „Program zniknął” to wyjątek spoza `Exception` w środku przebiegu: nic po sobie nie sprząta."""

import json
import threading
import time
from datetime import UTC, datetime

import pytest
from test_dlugie_zadania import KONIEC, blad, gotowe, plan, po_czasie, program  # noqa: F401  (fikstura)
from test_przerwana_praca import praca  # noqa: F401  (fikstura: prawdziwa kolejka i prawdziwy wykonawca)
from test_wykonawca import H, srodowisko  # noqa: F401  (fikstura)

from openkamil import kolejka as kol
from openkamil import powtorki, przerwanie, rozmowy_aplikacji, telefon
from openkamil import wykonawca as w
from openkamil.ai.api import _PRACE_OKNA, rozmowy_w_toku
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, Szkic, WiadomoscAplikacji
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rutyny import aplikacja
from openkamil.sterowanie import Sterowanie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany


class Zniknal(BaseException):
    """Restart albo zabity proces w środku pracy."""


@pytest.fixture(autouse=True)
def usluga_z_testu(praca, monkeypatch):
    """Praca wznowiona przez kolejkę bierze konto AI tak jak w programie, a nie z żądania okna."""
    monkeypatch.setattr("openkamil.ai.logowanie.domyslna_usluga", lambda: praca.u)
    monkeypatch.setattr(telefon, "_telefony", None)


def watek(zid: str, tekst: str) -> dict:
    return {
        "id": zid,
        "tytul": tekst,
        "status": "w-toku",
        "msgs": [{"id": 1, "kto": "ty", "tekst": tekst}, {"id": 2, "kto": "pracuje"}],
    }


def z_okna(praca, zid: str, tekst: str):
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaZapis(id=zid, dane=watek(zid, tekst))])
    cialo = {"tekst": tekst, "zlecenie": zid, "odpowiedz": 2, "dostawca": "claude", "konto": "lokalny"}
    return praca.c.post("/ai/zlecenie", headers=H, json=cialo)


def z_telefonu(praca, zid: str, tekst: str):
    st = Sterowanie()
    r = telefon.RozmowyKomputera().przyjmij(zid, tekst, watek(zid, tekst), "", st)
    praca_telefonu = telefon.Praca(rozmowa=r, sterowanie=st, slowa=(tekst,))
    return telefon.telefony().wykonaj(tekst, "", {"dostawca": "claude", "konto": "lokalny"}, praca_telefonu)


ZRODLA_APLIKACJI = {"okno": z_okna, "telefon": z_telefonu}


def rozmowa(zid: str) -> list[dict]:
    with sesja() as s:
        return json.loads(s.get(RozmowaAplikacji, zid).dane)["msgs"]


def ostatnia(zid: str) -> str:
    m = rozmowa(zid)[-1]
    return "" if m["kto"] == "pracuje" else m.get("tekst", "")


def restart(praca):
    """Nowy proces: kolejka podnosi to, co zostało, potem podłącza się „komunikator” aplikacji (jak w __main__)."""
    k, kanal, r = praca.nowa_kolejka()
    aplikacja.zarejestruj(praca.d)
    return k, kanal, r


def uruchom(praca, dostawca: str = "claude"):
    k, kanal, r = praca.uruchom(dostawca)
    aplikacja.zarejestruj(praca.d)
    return k, kanal, r


def zniknij_w_trakcie(praca, zlec, zid: str) -> None:
    with pytest.raises(Zniknal):  # tylko zniknięcie programu: zwykły błąd w udawanym programie ma wyjść na wierzch
        zlec(praca, zid, "zrób raport z 30 firm")


# --- okno i telefon po restarcie --------------------------------------------------------------------------------------


@pytest.mark.parametrize("zrodlo", list(ZRODLA_APLIKACJI))
def test_restart_w_trakcie_zlecenia_z_aplikacji_konczy_sie_sam(praca, program, zrodlo):
    def krok(nr, req, p):
        if nr == 1:
            raise Zniknal
        return gotowe()

    polecenia = program(krok)
    k, *_ = uruchom(praca)
    zniknij_w_trakcie(praca, ZRODLA_APLIKACJI[zrodlo], "z1")
    k.zatrzymaj()
    restart(praca)
    czekaj_az(lambda: KONIEC in ostatnia("z1"), czas=30)
    assert [m["kto"] for m in rozmowa("z1")] == ["ty", "kamil"]
    assert len(polecenia) == 2
    assert "zrób raport z 30 firm" in polecenia[1].prompt and kol.NOTA_PO_RESTARCIE[:40] in polecenia[1].prompt
    czekaj_az(lambda: stany() == {} or set(stany().values()) == {kol.GOTOWE})


@pytest.mark.parametrize("zrodlo", list(ZRODLA_APLIKACJI))
def test_przeciazenie_w_aplikacji_mija_bez_klikania(praca, program, zrodlo):
    polecenia = program(lambda nr, req, p: blad("overloaded") if nr == 1 else gotowe())
    uruchom(praca)
    wynik = ZRODLA_APLIKACJI[zrodlo](praca, "z1", "zrób raport z 30 firm")
    wynik = wynik if isinstance(wynik, dict) else wynik.json()
    assert wynik["wraca"] and wynik["ok"]
    czekaj_az(lambda: KONIEC in ostatnia("z1"), czas=30)
    assert len(polecenia) == 2 and polecenia[1].native_session == "s-1"


@pytest.mark.parametrize("zrodlo", list(ZRODLA_APLIKACJI))
def test_dopisek_juz_podany_nie_wraca_po_restarcie_jako_nowy(praca, program, zrodlo):
    """Model dostał dopisek przed restartem. Po nim nie może go czytać jako „człowiek właśnie dopisał”, bo wstrzymuje
    działania i każe je powtórzyć. Świeża sesja dostaje go jako wcześniejszy."""

    def krok(nr, req, p):
        if nr == 1:
            st = _PRACE_OKNA["z1"].sterowanie
            assert st.dopisz("dodaj kolumnę z adresem e-mail")
            st.do_tury()
            st.po_turze(True)
            raise Zniknal
        return gotowe()

    polecenia = program(krok)
    k, *_ = uruchom(praca)
    zniknij_w_trakcie(praca, ZRODLA_APLIKACJI[zrodlo], "z1")
    k.zatrzymaj()
    restart(praca)
    czekaj_az(lambda: KONIEC in ostatnia("z1"), czas=30)
    drugie = polecenia[1]
    assert "dopisała w trakcie Twojej pracy" not in drugie.prompt
    assert drugie.native_session or "wcześniej, w trakcie tej pracy, osoba dopisała" in drugie.prompt
    assert "nie traktuj tego jak nowej prośby" in drugie.prompt or drugie.native_session


def test_czekajace_zlecenie_z_okna_mowi_dlaczego_przyjmuje_dopisek_i_stop(praca, program, monkeypatch):
    polecenia = program(lambda nr, req, p: blad("overloaded"))
    monkeypatch.setitem(przerwanie._ODSTEPY_MIN, przerwanie.PRZECIAZENIE, (60,))
    uruchom(praca)
    assert z_okna(praca, "z1", "zrób raport z 30 firm").json()["wraca"]
    stan = praca.c.get("/ai/zlecenie/z1/postep", headers=H).json()
    assert stan["pracuje"] and "wrócę do tego zadania sam" in stan["kroki"][0] and "około" in stan["kroki"][0]
    assert "z1" in rozmowy_w_toku()
    assert praca.c.post("/ai/zlecenia/z1/dopisek", headers=H, json={"tekst": "tylko polskie firmy"}).json()["ok"]
    assert praca.c.post("/ai/zlecenie/z1/zatrzymaj", headers=H).json()["ok"]
    assert "Zatrzymane na Twoją prośbę" in ostatnia("z1")
    assert stany() == {} and len(polecenia) == 1


# --- kiedy „Dokończ” zostaje ------------------------------------------------------------------------------------------


def karta(stan: str, kanal: str, rozmowa_: str, watek_: str, zlecenie: str = "") -> None:
    with sesja() as s:
        s.add(
            Szkic(
                kto="aplikacja:ty",
                osoba="aplikacja:ty",
                narzedzie="slack_wyslij",
                argumenty=json.dumps(powtorki.znacznik(zlecenie, "a1")),  # karta z narzędzia zna swoje zlecenie
                tytul="Oferta",
                podglad="…",
                stan=stan,
                kanal=kanal,
                rozmowa=rozmowa_,
                watek=watek_,
                utworzono=datetime.now(UTC),
            )
        )


@pytest.mark.parametrize("zrodlo", list(ZRODLA_APLIKACJI))
def test_dzialanie_przerwane_w_locie_nie_rusza_samo(praca, program, zrodlo):
    """Zatwierdzona karta w trakcie wykonywania: nie wiadomo, czy wysyłka doszła, więc Kamil nie zgaduje."""

    def krok(nr, req, p):
        karta("zatwierdzony", "aplikacja", "z1", "z1")
        raise Zniknal

    polecenia = program(krok)
    k, *_ = uruchom(praca)
    zniknij_w_trakcie(praca, ZRODLA_APLIKACJI[zrodlo], "z1")
    k.zatrzymaj()
    restart(praca)
    czekaj_az(lambda: "nie wiem, czy doszło do skutku" in ostatnia("z1"), czas=20)
    time.sleep(0.3)
    assert len(polecenia) == 1


@pytest.mark.parametrize("zrodlo", list(ZRODLA_APLIKACJI))
def test_zatrzymane_przez_czlowieka_nie_wraca_po_restarcie(praca, program, zrodlo):
    def krok(nr, req, p):
        _PRACE_OKNA["z1"].sterowanie.zatrzymaj()
        raise Zniknal

    polecenia = program(krok)
    k, *_ = uruchom(praca)
    zniknij_w_trakcie(praca, ZRODLA_APLIKACJI[zrodlo], "z1")
    k.zatrzymaj()
    restart(praca)
    czekaj_az(lambda: "Zatrzymane na Twoją prośbę" in ostatnia("z1"), czas=20)
    time.sleep(0.3)
    assert len(polecenia) == 1 and stany() == {}


# --- komunikator i stałe zadanie ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("zrodlo", ["rozmowa", "rutyna"])
def test_czekajaca_karta_nie_zatrzymuje_wznowienia(praca, program, zrodlo):
    """Karta, której człowiek jeszcze nie zatwierdził, niczego nie wysłała: reszta pracy idzie dalej sama."""
    polecenia = program(lambda nr, req, p: gotowe())
    k, *_ = praca.uruchom("claude")
    k.zatrzymaj()
    kanal = "aplikacja" if zrodlo == "rutyna" else "slack"
    m = Miejsce("aplikacja", "", "p1", "p1") if zrodlo == "rutyna" else Miejsce("slack", "T1", "D1", "6.1")
    k1 = kol.KolejkaZlecen(naraz=2)
    kol._ustaw(k1)
    stara = Rozmowa(Kanal(), lambda z: "nie dojdzie")
    k1.zarejestruj(stara)
    kto = aplikacja.WLASCICIEL if zrodlo == "rutyna" else "U_ANIA"
    id_ = k1.dodaj(stara, Zlecenie(m, kto, "przygotuj ofertę i raport", [], True), m.watek, zrodlo=zrodlo)
    assert k1._zajmij(id_)
    karta("czeka", kanal, m.rozmowa, m.watek, "z1")
    _, slack, _ = restart(praca)
    czekaj_az(lambda: stany()[id_] == kol.GOTOWE, czas=30)
    assert len(polecenia) == 1
    if kanal == "slack":
        czekaj_az(lambda: any(KONIEC in t for t in slack.teksty("6.1")))
    else:
        with sesja() as s:
            assert any(KONIEC in x.tekst for x in s.query(WiadomoscAplikacji))


# --- długie zadania nie trzymają wszystkich miejsc ----------------------------------------------------------------------


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_dwa_dlugie_zadania_nie_blokuja_krotkiej_prosby(praca, program, monkeypatch, dostawca):
    monkeypatch.setattr(w, "_miejsca", lambda ad: 8)  # tu chodzi o miejsca w kolejce, nie o konto
    zdarzenia: list[str] = []
    ruszyly = threading.Semaphore(0)

    def krok(nr, req, p):
        if "krótkie pytanie" in req.prompt:
            zdarzenia.append("krótkie")
            return gotowe()
        zdarzenia.append("długie")
        ruszyly.release()
        time.sleep(0.4)
        if zdarzenia.count("długie") <= 10:
            plan(p, zdarzenia.count("długie"))
            return po_czasie()
        zdarzenia.append("koniec długiego")
        return gotowe()

    program(krok)
    _, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 30 firmach"))
    r.przyjmij(dm("2.1", "U_CELINA", "uporządkuj archiwum umów", rozmowa="D3"))
    assert ruszyly.acquire(timeout=30) and ruszyly.acquire(timeout=30)
    r.przyjmij(dm("3.1", "U_BARTEK", "krótkie pytanie", rozmowa="D2"))
    assert "w kolejce" in kanal.teksty("3.1")[0]  # czekający wie dlaczego i nie musi pisać drugi raz
    czekaj_az(lambda: any(KONIEC in t for t in kanal.teksty("3.1")), czas=40)
    assert "koniec długiego" not in zdarzenia, zdarzenia
    czekaj_az(lambda: set(stany().values()) == {kol.GOTOWE}, czas=60)
    assert any(KONIEC in t for t in kanal.teksty("1.1")) and any(KONIEC in t for t in kanal.teksty("2.1"))
