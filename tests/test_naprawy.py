"""Przycisk „Napraw”: lista rozłączonych rzeczy i jedna droga naprawy z komunikatora i z aplikacji (naprawy.py)."""

import http.server
import imaplib
import json
import re
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from openkamil import kolejka as kol
from openkamil import komputer, konto_czeka, naprawy, narzedzia, wykonawca, zgody
from openkamil.__main__ import migruj
from openkamil.ai import logowanie
from openkamil.config import ustawienia
from openkamil.jezyk_okna import po_angielsku
from openkamil.kanaly import karty_tekstowe as kt
from openkamil.kanaly import slack as kanal_slack
from openkamil.kanaly import teams
from openkamil.naprawy import Stan, WynikNaprawy
from openkamil.pamiec import Gdzie
from openkamil.poczta import imap, konta
from openkamil.poczta.konta import BladSkrzynki, Konto
from openkamil.rozmowa.model import AKCJA_NAPRAW, Miejsce, Odpowiedz

from . import atrapa_discorda, atrapa_telegrama
from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_discord import dc  # noqa: F401  (fixture)
from .test_kolejka_trwala import czekaj_az, dm, stany
from .test_konto_czeka import CMD, Kanal, Praca, konto, na_kanale, start  # noqa: F401  (fixture)
from .test_nastepny_krok import biuro, bloki, gotowe  # noqa: F401  (fixture)
from .test_rozmowa import slack  # noqa: F401  (fixture)
from .test_teams_karty import t as okno_teams  # noqa: F401  (fixture)
from .test_teams_karty import tekst_karty
from .test_telegram import tg  # noqa: F401  (fixture)
from .test_zlecenia_limit import kolejka  # noqa: F401  (fixture)

WLASCICIEL = "wlasciciel"


@pytest.fixture
def most(monkeypatch):
    """Aplikacja na komputerze: prawdziwy serwer HTTP z tym, co okno dostało do pokazania."""

    class Most:
        okna: list[str] = []
        nieobecny = False
        ok = True

    m = Most()
    m.okna = []

    class Obsluga(http.server.BaseHTTPRequestHandler):
        def _odpowiedz(self, dane: dict, kod: int = 200) -> None:
            tresc = json.dumps(dane).encode()
            self.send_response(kod)
            self.send_header("content-length", str(len(tresc)))
            self.end_headers()
            self.wfile.write(tresc)

        def do_GET(self):  # noqa: N802
            self._odpowiedz({"nieobecny": m.nieobecny})

        def do_POST(self):  # noqa: N802
            dane = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if self.headers["x-klucz"] != "klucz" or self.path != "/napraw":
                return self._odpowiedz({"blad": "nie"}, 403)
            if m.ok:
                m.okna.append(dane["co"])
            self._odpowiedz({"ok": m.ok})

        def log_message(self, *_):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Obsluga)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(ustawienia(), "przegladarka_most", f"http://127.0.0.1:{s.server_port}")
    monkeypatch.setattr(ustawienia(), "przegladarka_klucz", SecretStr("klucz"))
    yield m
    s.shutdown()
    s.server_close()


@pytest.fixture
def ai(monkeypatch):
    """Konto AI na niby: `gotowe` mówi, czy da się na nim pracować."""

    class Usluga:
        gotowe = False
        do_ponownego = "claude/default"

        def konto_do_pracy(self, dostawca=None, konto=None):  # noqa: ARG002, F811
            return ("claude", None, None) if self.gotowe else None

        def konto_do_ponownego(self, dostawca=None, konto=None):  # noqa: ARG002, F811
            return self.do_ponownego

    u = Usluga()
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    return u


@pytest.fixture(autouse=True)
def czysto():
    naprawy._nie_dziala.clear()
    yield
    naprawy._nie_dziala.clear()


@pytest.fixture
def skrzynka(monkeypatch):
    """Skrzynka z serwerem na niby; `blad` to jego odpowiedź na logowanie."""
    migruj()
    prawdziwe = imaplib.IMAP4
    s = SimpleNamespace(blad=None, error=prawdziwe.error)

    class Serwer:
        error, abort = prawdziwe.error, prawdziwe.abort

        def __init__(self, *_, **__):
            pass

        def login(self, *_):
            if s.blad:
                raise s.blad

        def logout(self):
            pass

    monkeypatch.setattr(imap.imaplib, "IMAP4", Serwer)
    s.konto = konta.dodaj(
        Konto(
            "ab12", "biuro@test.local", "Biuro", "127.0.0.1", 1, "127.0.0.1", 1, "biuro", tls="brak", smtp_tls="brak"
        ),
        "tajne",
    )
    s.cel = f"poczta:{s.konto.id}"
    return s


def zaloguj(s) -> None:
    with imap.Skrzynka(s.konto):
        pass


# --- co się rozłączyło ------------------------------------------------------------------------------------------------
def test_konto_ai_wygaslo_i_niepodlaczone(ai):
    assert Stan("ai:claude/default", "Claude", "Połączenie z kontem Claude wygasło.") in naprawy.stany()
    ai.do_ponownego = None
    assert [s for s in naprawy.stany() if s.cel == "ai"] == [Stan("ai", "konto AI", "Nie mam połączonego konta AI.")]
    ai.gotowe = True
    assert not naprawy.rozlaczona("ai")


def test_skrzynka_czeka_na_logowanie_dopiero_po_odmowie_i_do_udanego_logowania(skrzynka):
    zaloguj(skrzynka)
    assert not naprawy.rozlaczona(skrzynka.cel)
    skrzynka.blad = TimeoutError()  # chwilowa awaria: nowe logowanie nic by nie dało
    with pytest.raises(BladSkrzynki):
        zaloguj(skrzynka)
    assert not naprawy.rozlaczona("poczta")
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED] tajne'")
    with pytest.raises(BladSkrzynki):
        zaloguj(skrzynka)
    assert naprawy.rozlaczona(skrzynka.cel) and naprawy.rozlaczona("poczta")
    (s,) = [s for s in naprawy.stany() if s.cel == skrzynka.cel]
    assert s.nazwa == "biuro@test.local" and "ponowne zalogowanie" in s.opis
    skrzynka.blad = TimeoutError()  # awaria po odmowie nie kasuje tego, co wiemy
    with pytest.raises(BladSkrzynki):
        zaloguj(skrzynka)
    assert naprawy.rozlaczona(skrzynka.cel)
    skrzynka.blad = None
    zaloguj(skrzynka)
    assert not naprawy.rozlaczona("poczta")


def test_haslo_ktore_czlowiek_dopiero_wpisuje_nie_jest_rozlaczeniem(skrzynka):
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED]'")
    with pytest.raises(BladSkrzynki), imap.Skrzynka(skrzynka.konto, haslo="literowka"):
        pass
    assert not naprawy.rozlaczona("poczta")


def test_jedno_chore_zrodlo_nie_zabiera_reszty(ai, monkeypatch):
    def pada():
        raise RuntimeError("dysk")
        yield

    monkeypatch.setitem(naprawy.ZRODLA, "slack", pada)
    assert [s.cel for s in naprawy.stany()] == ["ai:claude/default"]


# --- kliknięcie -------------------------------------------------------------------------------------------------------
def test_bez_okna_aplikacji_nie_ma_przycisku():
    assert not naprawy.mozna() and naprawy.przycisk("ai") is None and naprawy.otworz("ai") is False


def test_klikniecie_otwiera_okno_w_miejscu_naprawy(most, ai):
    p = naprawy.przycisk("ai:claude/default")
    assert (p.etykieta, p.akcja, p.wartosc) == ("Napraw", AKCJA_NAPRAW, "ai:claude/default")
    r = naprawy.napraw(p.wartosc, WLASCICIEL)
    assert most.okna == ["ai:claude/default"] and not r.dziala
    assert "okno: Claude" in r.tekst and "wrócę do zleceń sam" in r.tekst and "aż wrócisz" not in r.tekst
    most.nieobecny = True
    assert "Okno poczeka, aż wrócisz do komputera." in naprawy.napraw(p.wartosc, WLASCICIEL).tekst


def test_co_juz_dziala_nie_otwiera_okna(most, ai):
    ai.gotowe = True
    assert naprawy.napraw("ai:claude/default", WLASCICIEL) == WynikNaprawy(True, "Już działa: Claude.")
    assert most.okna == []


def test_cudze_i_stare_klikniecie_nic_nie_otwiera(most, ai):
    r = naprawy.napraw("ai", "slack:T1:U_OBCY")
    assert "tylko właściciel" in r.tekst and not r.dziala
    assert "nieaktualny" in naprawy.napraw("cos:innego", WLASCICIEL).tekst
    assert most.okna == []


def test_zamknieta_aplikacja_daje_nastepny_krok(most, ai):
    most.ok = False  # okno się nie pokazało, choć most odpowiada
    assert "Otwórz tam aplikację OpenKamil" in naprawy.napraw("ai", WLASCICIEL).tekst


def test_poczta_naprawia_sie_sama_albo_mowi_ze_logowanie_nic_nie_da(most, skrzynka):
    naprawy.zepsute(skrzynka.cel)
    assert naprawy.sprobuj(skrzynka.cel) == (True, None) and not naprawy.rozlaczona("poczta")
    skrzynka.blad = TimeoutError()
    r = naprawy.napraw(skrzynka.cel, WLASCICIEL)
    assert not r.dziala and most.okna == [] and r.tekst  # serwer poczty nie odpowiada: okno logowania nic nie da
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED]'")
    assert "okno: biuro@test.local" in naprawy.napraw(skrzynka.cel, WLASCICIEL, prywatnie=True).tekst
    assert most.okna == [skrzynka.cel]


def test_slack_bez_internetu_laczy_od_nowa_zamiast_logowania(most, monkeypatch):
    from openkamil.kanaly import slack_centrala

    polaczone = []
    c = SimpleNamespace(stan=lambda: {"polaczony": True, "problem": "przekaznik"}, polacz=lambda: polaczone.append(1))
    monkeypatch.setattr(slack_centrala, "centrala", lambda: c)
    assert naprawy.rozlaczona("slack")
    r = naprawy.napraw("slack", WLASCICIEL)
    assert polaczone and most.okna == [] and "sprawdź internet" in r.tekst


@pytest.mark.parametrize(
    "cel", ["ai", "ai:claude/default", "slack", "poczta:ab", "aplikacja:x", "notion", "przegladarka"]
)
def test_kazdy_tekst_ma_angielski(most, ai, cel):
    """Odpowiedzi idą do Slacka i do okna w języku osoby."""
    for tekst in (naprawy.napraw(cel, WLASCICIEL).tekst, naprawy.napraw(cel, "slack:T1:U9").tekst):
        assert po_angielsku(tekst) != tekst
    assert all(po_angielsku(s.opis) != s.opis for s in naprawy.stany())


# --- zlecenie, które czeka na konto AI --------------------------------------------------------------------------------
def test_w_rozmowie_prywatnej_przycisk_a_po_naprawie_praca_rusza_od_razu(kolejka, konto, most, ai, monkeypatch):  # noqa: F811
    guziki = []

    class Okno(Kanal):
        def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
            guziki.append(przycisk)
            return super().odpisz(miejsce, tekst, wzmianka, przycisk)

    from openkamil.rozmowa import Rozmowa

    k, kanal = kolejka(naraz=1), Okno()
    r = Rozmowa(kanal, Praca(konto))
    k.zarejestruj(r)
    monkeypatch.setattr(kol, "kolejka", lambda: k)
    monkeypatch.setattr(kol, "KONTO_CO", 0.3)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("1.1"))
    (tekst,) = kanal.teksty("1.1")
    assert "Kliknij „Napraw” i zaloguj się" in tekst and CMD not in tekst and "wrócę do tego sam" in tekst
    assert guziki[-1].akcja == AKCJA_NAPRAW and guziki[-1].wartosc == "ai:claude/default"
    monkeypatch.setattr(kol, "KONTO_CO", 3600)  # sam obieg by tego nie zauważył
    time.sleep(0.4)
    konto.gotowe = ai.gotowe = True
    assert naprawy.napraw(guziki[-1].wartosc, WLASCICIEL).dziala
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])


def test_na_kanale_przycisk_jest_w_prywatnej_wiadomosci(kolejka, konto, most, ai):  # noqa: F811
    k, kanal, r = start(kolejka, Praca(konto))
    r.przyjmij(na_kanale("2.1", "raport"))
    czekaj_az(lambda: kanal.teksty("2.1"))
    assert "Napraw" not in kanal.teksty("2.1")[0]
    assert "Kliknij „Napraw”" in konto.dm[0][1] and konto.guziki[0].wartosc == "ai:claude/default"


# --- zadanie, któremu coś się rozłączyło ------------------------------------------------------------------------------
def test_zadanie_pamieta_co_sie_rozlaczylo_i_daje_przycisk(most, skrzynka, monkeypatch):
    p = narzedzia.Praca(Gdzie(WLASCICIEL))
    p.miejsce = Miejsce("slack", ZESPOL, "D1", "1.1")
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED]'")
    monkeypatch.setattr(narzedzia, "_po_nazwie", lambda *_, **__: SimpleNamespace(nazwa="poczta", w_katalogu=False))
    monkeypatch.setattr(narzedzia, "_uruchom", lambda *_: zaloguj(skrzynka))
    wynik, blad = narzedzia.wywolaj(p, "poczta", {})
    assert blad and p.do_naprawy == [skrzynka.cel] and "przycisk „Napraw”" in wynik
    w = wykonawca.Wynik("Nie mam dostępu do poczty.", "claude", do_naprawy=tuple(p.do_naprawy))
    assert wykonawca._naprawa(w).wartosc == skrzynka.cel
    naprawy.sprawne(skrzynka.cel)  # naprawiło się, zanim Kamil skończył
    assert wykonawca._naprawa(w) is None


def test_na_serwerze_zespolu_zostaje_instrukcja(skrzynka, monkeypatch):
    p = narzedzia.Praca(Gdzie(WLASCICIEL))
    p.miejsce = Miejsce("slack", ZESPOL, "D1", "1.1")
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED]'")
    monkeypatch.setattr(narzedzia, "_po_nazwie", lambda *_, **__: SimpleNamespace(nazwa="poczta", w_katalogu=False))
    monkeypatch.setattr(narzedzia, "_uruchom", lambda *_: zaloguj(skrzynka))
    wynik, _ = narzedzia.wywolaj(p, "poczta", {})
    assert "przycisk" not in wynik
    assert wykonawca._naprawa(wykonawca.Wynik("x", "claude", do_naprawy=(skrzynka.cel,))) is None


# --- komunikatory -----------------------------------------------------------------------------------------------------
def test_slack_pokazuje_przycisk_i_zdejmuje_go_po_naprawie(biuro, most, ai, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto == f"slack:{ZESPOL}:{ANIA}")
    biuro.model = '{"dalej": []}'
    biuro.wynik = Odpowiedz("Konto jest rozłączone.", naprawy.przycisk("ai:claude/default"))
    biuro.pisz("1.1", "policz faktury")
    gotowe()
    wiad = next(a for _, a in reversed(biuro.klient.wywolania) if "kamil_napraw" in json.dumps(bloki(a)))
    (guzik,) = [e for b in bloki(wiad) if b["type"] == "actions" for e in b["elements"]]
    assert guzik["action_id"] == kanal_slack.AKCJA_NAPRAW and guzik["value"] == "ai:claude/default"
    biuro.klik(wiad, guzik, kto=BARTEK)
    assert "tylko właściciel" in biuro.dla_osoby()[-1] and most.okna == []
    biuro.klik(wiad, guzik)
    assert (
        most.okna == ["ai:claude/default"] and "Otworzyłem na komputerze Kamila okno: Claude" in biuro.dla_osoby()[-1]
    )
    ai.gotowe = True
    biuro.klik(wiad, guzik)
    po = bloki(biuro.zmiany()[-1])
    assert "Już działa: Claude." in json.dumps(po, ensure_ascii=False) and not any(b["type"] == "actions" for b in po)


def test_slack_prywatna_wiadomosc_do_wlasciciela_ma_przycisk(slack):  # noqa: F811
    k = kanal_slack.SlackKanal(slack_klient(slack))
    k.napisz("D1", "Konto wygasło.", naprawy.Przycisk("Napraw", akcja=AKCJA_NAPRAW, wartosc="ai"))
    a = slack.klient.wyslane()[-1]
    assert a["text"] == "Konto wygasło." and '"kamil_napraw"' in json.dumps(bloki(a))
    k.napisz("D1", "Bez przycisku.")
    assert not bloki(slack.klient.wyslane()[-1])


def slack_klient(s):
    from slack_sdk import WebClient

    return WebClient(token="xoxb-test", base_url=s.klient.adres)  # noqa: S106  (atrapa)


def test_teams_klikniecie_i_karta_bez_przycisku(okno_teams, most, ai, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda _kto: True)
    karta = json.dumps(teams.karta_z_przyciskiem(naprawy.przycisk("ai:claude/default")))
    assert teams.NAPRAW in karta and "ai:claude/default" in karta
    r = okno_teams.kliknij(teams.NAPRAW, {"cel": "ai:claude/default"}, "k1")
    assert most.okna == ["ai:claude/default"] and "Otworzyłem" in json.dumps(r, ensure_ascii=False)
    ai.gotowe = True
    r = okno_teams.kliknij(teams.NAPRAW, {"cel": "ai:claude/default"}, "k1")
    assert r["type"] == teams.ODPOWIEDZ_KARTA and "Już działa: Claude." in tekst_karty(r["value"])
    monkeypatch.setattr(teams, "CZAS_ODPOWIEDZI_S", 0.05)
    monkeypatch.setattr(naprawy, "napraw", lambda *_, **__: time.sleep(0.3) or WynikNaprawy(True, "x"))
    r = okno_teams.kliknij(teams.NAPRAW, {"cel": "poczta:ab"}, "k1")
    assert "Sprawdzam to połączenie" in json.dumps(r, ensure_ascii=False)


def test_telegram_i_discord_mieszcza_cel_i_oddaja_wynik(most, ai, monkeypatch):
    p = naprawy.przycisk("ai:claude/default")
    guzik = kt.guzik_odpowiedzi(p)
    assert (guzik.etykieta, guzik.dane) == ("Napraw", "f:ai:claude/default")
    dlugi = kt.guzik_odpowiedzi(naprawy.przycisk("aplikacja:" + "x" * 80))
    assert dlugi.dane == "f:aplikacja" and len(dlugi.dane.encode()) <= 64
    monkeypatch.setattr(naprawy, "rozlaczona", lambda cel: cel == "aplikacja")
    assert not kt.klik(dlugi.dane, WLASCICIEL).zdejmij and most.okna == ["aplikacja"]
    most.okna.clear()
    r = kt.klik(guzik.dane, WLASCICIEL)
    assert most.okna == ["ai:claude/default"] and r.zdejmij is False and "Otworzyłem" in r.komunikat
    ai.gotowe = True
    assert kt.klik(guzik.dane, WLASCICIEL).zdejmij is True


@pytest.mark.parametrize("kanal", ["telegram", "discord"])
def test_przycisk_dochodzi_do_wlasciciela(kanal, monkeypatch):
    from openkamil.kanaly import discord_lokalny, telegram_lokalny

    wyslane = []
    k = SimpleNamespace(zespol="Z", rozmowa_prywatna=lambda o: o, napisz=lambda *a: wyslane.append(a) or "1")
    modul = telegram_lokalny if kanal == "telegram" else discord_lokalny
    monkeypatch.setattr(modul, "menedzer", lambda: SimpleNamespace(kanal=lambda: k))
    p = naprawy.Przycisk("Napraw", akcja=AKCJA_NAPRAW, wartosc="ai")
    assert konto_czeka.napisz_wlascicielowi(kanal, "Z", "7", "Konto wygasło.", p)
    assert wyslane == [("7", "Konto wygasło.", p)]


# --- adres skrzynki: tylko w rozmowie prywatnej --------------------------------------------------------------------------
def test_wspolna_rozmowa_nie_pokazuje_adresu(most, ai, skrzynka, monkeypatch):
    def tekst(prywatnie):
        return naprawy.napraw(skrzynka.cel, WLASCICIEL, prywatnie=prywatnie).tekst

    assert tekst(True) == "Już działa: biuro@test.local." and tekst(False) == "Już działa: poczta."
    assert naprawy.napraw(skrzynka.cel, WLASCICIEL).tekst == "Już działa: poczta."  # kto nie powie gdzie, nie pokaże
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED]'")
    assert "okno: biuro@test.local." in tekst(True) and "okno: poczta." in tekst(False)
    for powod, bez in (
        ("Nie sprawdzę teraz dostępu do biuro@test.local: {}. Spróbuj za chwilę.", "do tej skrzynki: błąd połączenia."),
        (
            "Skrzynka biuro@test.local ma wyłączony dostęp dla innych programów, więc Kamil jej nie czyta. Włącza się go "
            "w ustawieniach poczty na jej stronie, a w firmie robi to osoba, która ją prowadzi.",
            "Skrzynka pocztowa ma wyłączony",
        ),
    ):
        powod = powod.format("błąd połączenia")
        monkeypatch.setattr(naprawy, "_samo", lambda _cel, p=powod: (False, p))
        assert tekst(True) == powod and bez in tekst(False) and "@" not in tekst(False)
        assert "this mailbox" in po_angielsku(tekst(False)) and "skrzynki" not in po_angielsku(tekst(False))


def test_konto_ai_i_aplikacja_bez_adresu_we_wspolnej_rozmowie(most, ai, monkeypatch):
    from openkamil.aplikacje import rdzen

    ai.gotowe = True
    assert naprawy.napraw("ai:claude/jan@test.local", WLASCICIEL).tekst == "Już działa: Claude."
    monkeypatch.setattr(naprawy, "_samo", lambda _cel: (True, None))
    for nazwa, wspolna in (("HubSpot", "HubSpot"), ("Dysk (jan@test.local)", "to połączenie")):
        monkeypatch.setattr(rdzen, "rekord", lambda _id, n=nazwa: {"nazwa": n})
        assert naprawy.napraw("aplikacja:x", WLASCICIEL, prywatnie=True).tekst == f"Już działa: {nazwa}."
        assert naprawy.napraw("aplikacja:x", WLASCICIEL).tekst == f"Już działa: {wspolna}."


@pytest.mark.parametrize("rozmowa,typ,widac", [("D1", "im", True), ("C1", "channel", False), ("G1", "mpim", False)])
def test_slack_adres_tylko_prywatnie(biuro, most, skrzynka, monkeypatch, rozmowa, typ, widac):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda _kto: True)
    guzik = {"type": "button", "action_id": kanal_slack.AKCJA_NAPRAW, "value": skrzynka.cel}
    wiad = {
        "channel": rozmowa,
        "ts": "9.1",
        "text": "Poczta się rozłączyła.",
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": "Poczta się rozłączyła."}},
            {"type": "actions", "elements": [guzik]},
        ],
    }
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED]'")
    biuro.klik(wiad, guzik)  # tekst tylko dla klikającego
    assert ("biuro@test.local" in biuro.dla_osoby()[-1]) is widac and "okno: " in biuro.dla_osoby()[-1]
    skrzynka.blad = None
    biuro.klik(wiad, guzik)  # wiadomość, którą widzą wszyscy w tej rozmowie
    po = json.dumps(biuro.zmiany()[-1], ensure_ascii=False)
    assert "Już działa: " in po and ("biuro@test.local" in po) is widac


@pytest.mark.parametrize("rodzaj,widac", [("personal", True), ("channel", False), ("groupChat", False), ("", False)])
def test_teams_adres_tylko_prywatnie(okno_teams, most, skrzynka, monkeypatch, rodzaj, widac):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda _kto: True)
    skrzynka.blad = skrzynka.error("b'[AUTHENTICATIONFAILED]'")
    r = okno_teams.kliknij(teams.NAPRAW, {"cel": skrzynka.cel}, "k1", rodzaj=rodzaj)
    assert r["type"] == teams.ODPOWIEDZ_TEKST and ("biuro@test.local" in r["value"]) is widac
    skrzynka.blad = None
    r = okno_teams.kliknij(teams.NAPRAW, {"cel": skrzynka.cel}, "k1", rodzaj=rodzaj)
    po = tekst_karty(r["value"])
    assert r["type"] == teams.ODPOWIEDZ_KARTA and "Już działa: " in po and ("biuro@test.local" in po) is widac


@pytest.mark.parametrize("wspolna", [False, True])
def test_telegram_adres_tylko_prywatnie(tg, most, skrzynka, monkeypatch, wspolna):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda _kto: True)
    tg.polacz_wlasciciela()
    if wspolna:
        tg.dodaj_grupe()
    chat = atrapa_telegrama.GRUPA if wspolna else None
    for blad, poczatek in ((skrzynka.error("b'[AUTHENTICATIONFAILED]'"), "Otworzyłem"), (None, "Już działa: ")):
        skrzynka.blad = blad
        tekst = tg.kliknij(atrapa_telegrama.klik(kt.NAPRAW + skrzynka.cel, 5, chat=chat))
        assert tekst.startswith(poczatek) and ("biuro@test.local" in tekst) is not wspolna


@pytest.mark.parametrize("wspolna", [False, True])
def test_discord_adres_tylko_prywatnie(dc, most, skrzynka, monkeypatch, wspolna):  # noqa: F811
    from openkamil.kanaly.discord import DiscordKanal

    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda _kto: True)
    dc.dodaj_serwer()
    teksty = []
    monkeypatch.setattr(DiscordKanal, "tylko_dla", lambda _self, _i, tekst: teksty.append(tekst))
    kanal = atrapa_discorda.OGOLNY if wspolna else None
    for blad, poczatek in ((skrzynka.error("b'[AUTHENTICATIONFAILED]'"), "Otworzyłem"), (None, "Już działa: ")):
        skrzynka.blad = blad
        assert dc.kliknij(atrapa_discorda.klik(kt.NAPRAW + skrzynka.cel, "77", kanal=kanal)) == "klik"
        assert teksty[-1].startswith(poczatek) and ("biuro@test.local" in teksty[-1]) is not wspolna


# --- aplikacja --------------------------------------------------------------------------------------------------------
def test_okno_aplikacji_pyta_o_liste_i_probuje_naprawic(ai, skrzynka):
    from openkamil.ai import api as modul

    app = FastAPI()
    app.include_router(modul.router)
    o = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"})
    naprawy.zepsute(skrzynka.cel)
    assert [r["cel"] for r in o.get("/ai/naprawy").json()] == ["ai:claude/default", skrzynka.cel]
    assert o.post("/ai/naprawy", json={"cel": "ai:claude/default"}).json() == {"dziala": False, "tekst": None}
    assert o.post("/ai/naprawy", json={"cel": skrzynka.cel}).json() == {"dziala": True, "tekst": None}
    assert [r["cel"] for r in o.get("/ai/naprawy").json()] == ["ai:claude/default"]


@pytest.mark.parametrize("wlasny", [True, False])
def test_programy_na_wlasnym_serwerze(monkeypatch, ai, wlasny):
    """System serwera nie pozwala zamknąć programów: panel mówi, czego Kamil nie zrobi. Logowania to nie otwiera."""
    monkeypatch.setattr(ustawienia(), "wlasny_serwer", wlasny)
    dostepny = [False]
    monkeypatch.setattr(komputer, "dostepny", lambda: dostepny[0])
    s = [s for s in naprawy.stany() if s.cel == naprawy.PROGRAMY]
    assert bool(s) is wlasny
    if not wlasny:
        return
    assert "sudo openkamil status" in s[0].opis and "compose.yml" in s[0].opis
    dziala, powod = naprawy.sprobuj(naprawy.PROGRAMY)
    assert not dziala and powod
    for zdanie in (s[0].opis, s[0].nazwa, powod):
        assert not re.search("[ąćęłńóśźż]", po_angielsku(zdanie))
    dostepny[0] = True
    assert naprawy.sprobuj(naprawy.PROGRAMY) == (True, None)
    assert not [s for s in naprawy.stany() if s.cel == naprawy.PROGRAMY]
