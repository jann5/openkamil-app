"""Wykonawca zleceń (1.5): Kamil robi zlecenie na połączonym koncie AI, w aplikacji i w Slacku."""

import json
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import fake_adapter, new_store

from openkamil import dlugie, zachowanie
from openkamil.__main__ import migruj
from openkamil.ai.api import router, usluga
from openkamil.ai.logowanie import LogowanieAi
from openkamil.rozmowa.model import Miejsce, Wpis, Zlecenie
from openkamil.wykonawca import BRAK_KONTA, polecenie, wykonaj_tekst, wykonawca

H = {"X-OpenKamil": "1"}


@pytest.fixture
def srodowisko():
    store = new_store()
    u = LogowanieAi(store, {p: fake_adapter(p, store) for p in ("claude", "codex", "gemini")})
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usluga] = lambda: u
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
    with tempfile.TemporaryDirectory(prefix="kamil-praca-") as d:
        yield c, u, Path(d)
        for (
            t
        ) in threading.enumerate():  # praca w tle po zleceniu (przegląd, wiedza z rozmowy) kończy się przed sprzątaniem
            if t.name == "kamil-przeglad":
                t.join(30)
    u.zamknij()


def zaloguj(c, u, dostawca="claude"):
    """Logowanie lokalne jak w aplikacji: program dostawcy kończy sam, gdy człowiek zatwierdzi w przeglądarce."""
    prov = {"chatgpt": "codex"}.get(dostawca, dostawca)
    assert c.post(f"/ai/{dostawca}/logowanie", headers=H).status_code == 200
    konto = u.store.account(prov, "lokalny", "lokalny")
    d = konto.home / ".gemini" if prov == "gemini" else konto.state_dir
    d.mkdir(parents=True, exist_ok=True)
    (d / "zatwierdzone").write_text("1")
    for _ in range(50):
        if c.get(f"/ai/{dostawca}/status").json()["zalogowany"]:
            return
        time.sleep(0.2)
    raise AssertionError("logowanie atrapy się nie zakończyło")


def test_bez_polaczonego_konta_mowi_co_zrobic(srodowisko):
    c, u, d = srodowisko
    w = wykonaj_tekst("Napisz maila do klienta", usluga=u, katalog_pracy=d)
    assert w.ok is False and w.tekst == BRAK_KONTA
    r = c.post("/ai/zlecenie", json={"tekst": "Cześć"}, headers=H)
    odp = r.json()
    assert abs(odp.pop("czeka_na_konto") - time.time()) < 60  # okno samo wróci do tej prośby po połączeniu konta
    assert r.status_code == 200 and odp == {
        "tekst": BRAK_KONTA,
        "dostawca": None,
        "ok": False,
        "przebieg": None,
        "zatrzymane": False,
        "wraca": False,
        "polacz_ponownie": None,
        "polacz_poczte": False,
        "poczta_przegladarka": False,
        "szkice": [],
        "pliki": [],
        "formularze": [],
        "pamiec": [],
        "prosby": [],
        "zadania": [],
    }


def test_zlecenie_z_aplikacji_idzie_na_polaczone_konto(srodowisko):
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    r = c.post(
        "/ai/zlecenie",
        json={
            "tekst": "Podsumuj to",
            "historia": [{"kto": "ty", "tekst": "wcześniej"}, {"kto": "kamil", "tekst": "ok"}],
        },
        headers=H,
    )
    assert r.status_code == 200, r.text
    wynik = r.json()
    # „Jak pracował Kamil”: bez wyboru w oknie idzie model domyślny z poziomem medium.
    przebieg = wynik.pop("przebieg")
    assert (przebieg["model"], przebieg["wysilek"], przebieg["kroki"]) == ("Sonnet 5.6", "medium", [])
    assert wynik == {
        "tekst": "odpowiedź claude",
        "dostawca": "claude",
        "ok": True,
        "polacz_ponownie": None,
        "polacz_poczte": False,
        "poczta_przegladarka": False,
        "szkice": [],
        "pliki": [],
        "formularze": [],
        "pamiec": [],
        "prosby": [],
        "zadania": [],
        "zatrzymane": False,
        "wraca": False,
        "czeka_na_konto": None,
    }
    assert list(d.iterdir()) == []  # katalog roboczy zlecenia sprzątnięty


def test_zlecenie_wymaga_naglowka_i_limitu_dlugosci(srodowisko):
    c, _, _ = srodowisko
    assert c.post("/ai/zlecenie", json={"tekst": "x"}).status_code == 403
    assert c.post("/ai/zlecenie", json={"tekst": "x" * (dlugie.MAX_WIADOMOSC + 1)}, headers=H).status_code == 422
    assert c.post("/ai/zlecenie", json={"tekst": ""}, headers=H).status_code == 422


def test_chatgpt_gdy_jedyne_polaczone(srodowisko):
    c, u, d = srodowisko
    zaloguj(c, u, "chatgpt")
    w = wykonaj_tekst("Zrób listę", usluga=u, katalog_pracy=d)
    assert (w.ok, w.dostawca, w.tekst) == (True, "chatgpt", "odpowiedź codex")


def test_wygasle_logowanie_daje_prosty_komunikat(srodowisko):
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    w = wykonaj_tekst("AUTH", usluga=u, katalog_pracy=d)
    assert w.ok is False and "wygasło" in w.tekst and "„Połącz ponownie”" in w.tekst
    assert w.polacz_ponownie == "claude/lokalny"


def test_po_wygasnieciu_kamil_prosi_o_polaczenie_i_sam_widzi_naprawe(srodowisko):
    """Dostawca odrzucił logowanie: aplikacja pokazuje „Połącz ponownie”. Człowiek może zalogować się też poza Kamilem,
    więc każde następne zlecenie pyta dostawcę jeszcze raz, a nie polega na zapamiętanym błędzie."""
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    for _ in range(2):  # dalej odrzuca: za każdym razem ta sama prośba
        w = wykonaj_tekst("AUTH", usluga=u, katalog_pracy=d)
        assert (w.ok, w.polacz_ponownie) == (False, "claude/lokalny") and "wygasło" in w.tekst
        st = c.get("/ai/claude/status").json()
        assert (st["zalogowany"], st["wygaslo"]) == (False, True)
    w = wykonaj_tekst("Napisz maila", usluga=u, katalog_pracy=d)
    assert (w.ok, w.polacz_ponownie) == (True, None)
    st = c.get("/ai/claude/status").json()
    assert (st["zalogowany"], st["wygaslo"]) == (True, False)


def test_odrzucone_konto_nie_wyprzedza_sprawnego(srodowisko):
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zaloguj(c, u, "chatgpt")
    assert wykonaj_tekst("AUTH", usluga=u, katalog_pracy=d).polacz_ponownie == "claude/lokalny"
    assert wykonaj_tekst("Zrób listę", usluga=u, katalog_pracy=d).dostawca == "chatgpt"


def test_konto_bez_logowania_przy_wyborze_dostawcy_daje_przycisk(srodowisko):
    c, u, d = srodowisko
    zaloguj(c, u, "chatgpt")
    acct = u.store.account("codex", "lokalny", "lokalny")
    (acct.state_dir / "auth.json").unlink()  # logowanie zniknęło (np. dostawca wylogował na wszystkich urządzeniach)
    w = wykonaj_tekst("Zrób listę", usluga=u, katalog_pracy=d, dostawca="chatgpt")
    assert (w.ok, w.polacz_ponownie) == (False, "chatgpt/lokalny")
    assert c.get("/ai/chatgpt/status").json()["wygaslo"] is True


def test_polecenie_ma_kontekst_historie_i_zlecenie():
    """Wiadomość niesie blok <kamil_kontekst> (kto, skąd, kiedy, co Kamil teraz może), a stałe reguły idą osobno."""
    teraz = datetime(2026, 12, 12, 14, 5)
    p = polecenie("Napisz szkic", "[Ania] Klient pyta o termin", "Ania", skad="Slack, rozmowa prywatna", teraz=teraz)
    assert p.startswith("<kamil_kontekst>\nTen blok dodaje OpenKamil")
    assert "Skąd: Slack, rozmowa prywatna" in p and "Kto pisze: Ania" in p
    assert "Teraz: sobota, 12 grudnia 2026, 14:05" in p
    assert zachowanie.STRONY_NIE in p and "Kalendarz" not in p
    assert "[Ania] Klient pyta o termin" in p and p.endswith("Zlecenie od Ania:\nNapisz szkic")
    assert zachowanie.PROMPT not in p
    # Na komputerze człowieka Kamil wie, że czyta strony sam, zamiast prosić o wklejenie treści.
    z = polecenie("Co robi przyklad-firma.pl?", internet=True)
    assert zachowanie.STRONY_TAK in z and zachowanie.STRONY_NIE not in z
    # Kursy i dane urzędowe: źródło pierwotne to zasada ogólna w prompcie, bez adresów konkretnych stron.
    assert "api.nbp.pl" not in z and "ze źródła pierwotnego" in zachowanie.PROMPT


def test_stale_reguly_ida_promptem_systemowym(srodowisko):
    """Claude dostaje reguły przez --append-system-prompt (tekst stały między zleceniami, działa pamięć podręczna)."""
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    dane = json.loads(zrzut.read_text())
    argv = dane["argv"]
    assert argv[argv.index("--append-system-prompt") + 1] == zachowanie.PROMPT
    assert dane["prompt"].startswith("<kamil_kontekst>")


def test_dostawca_bez_promptu_systemowego_dostaje_reguly_w_wiadomosci(srodowisko, monkeypatch):
    c, u, d = srodowisko
    zaloguj(c, u, "chatgpt")
    monkeypatch.setattr(u.adaptery["codex"], "obsluguje_system", False)
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    prompt = json.loads(zrzut.read_text())["prompt"]
    assert prompt.startswith(zachowanie.PROMPT + "\n\n<kamil_kontekst>")


def test_ukryty_gemini_daje_jasna_odpowiedz_zamiast_pracy(srodowisko):
    c, u, d = srodowisko
    w = wykonaj_tekst("Napisz maila do klienta", usluga=u, katalog_pracy=d, dostawca="gemini")
    assert w.ok is False and "Gemini" in w.tekst and "Claude albo ChatGPT" in w.tekst


def test_odmowa_bez_proby_daje_jedna_dodatkowa_ture(srodowisko, monkeypatch):
    """Kamil ma narzędzia do stron, a odpisał „nie mogę otworzyć” bez próby: dostaje jedno ponaglenie."""
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(LogowanieAi, "lokalnie", property(lambda self: True))
    assert wykonaj_tekst("NIE_OTWORZE", usluga=u, katalog_pracy=d).tekst == "sprawdziłem stronę"
    # Na serwerze bez internetu taka odpowiedź jest prawdziwa: bez ponaglania.
    monkeypatch.setattr(LogowanieAi, "lokalnie", property(lambda self: False))
    assert wykonaj_tekst("NIE_OTWORZE", usluga=u, katalog_pracy=d).tekst == "Nie mogę tu otworzyć przyklad-firma.pl."


def test_do_czlowieka_idzie_odpowiedz_bez_zapowiedzi(srodowisko):
    """„Sprawdzam stronę.” przed otwarciem strony to zapowiedź: w Slacku ma się pojawić tylko wynik."""
    c, u, d = srodowisko
    zaloguj(c, u, "chatgpt")
    assert wykonaj_tekst("ZAPOWIEDZ", usluga=u, katalog_pracy=d).tekst == "Przykład zbiera dokumenty."


def test_komunikat_o_postepie_bez_narzedzia_nie_trafia_do_odpowiedzi(srodowisko):
    """ChatGPT pisze „Sprawdzam sumę.” jako osobną wiadomość także bez narzędzia: do człowieka idzie tylko ostatnia."""
    c, u, d = srodowisko
    zaloguj(c, u, "chatgpt")
    assert wykonaj_tekst("POSTEP", usluga=u, katalog_pracy=d).tekst == "Suma to 1240 zł."


@pytest.mark.parametrize(
    ("tekst", "odmowa"),
    [
        ("Nie mogę tu otworzyć przyklad-firma.pl.", True),
        ("Niestety nie mam dostępu do internetu, więc nie sprawdzę tej firmy.", True),
        ("Wklej mi treść strony, a podsumuję.", True),
        ("I can't browse the web.", True),
        ("Przykład to platforma do dokumentów budowlanych (źródło: https://przyklad-firma.pl).", False),
        ("Nie mogę się doczekać spotkania.", False),
    ],
)
def test_rozpoznanie_odmowy(tekst, odmowa):
    assert zachowanie.odmowa_bez_proby(tekst) is odmowa


def test_wykonawca_dla_slacka_bierze_historie_watku_bez_biezacej_wiadomosci(srodowisko, monkeypatch):
    migruj()  # czy zlecenie to cudza wiadomość oddana Kamilowi, mówi baza
    c, u, d = srodowisko
    migruj()  # baza pamięta, od której wiadomości osoba pisze do Kamila (oddaj.py)
    zaloguj(c, u, "claude")
    widziane = {}

    def atrapa(tekst, historia="", zlecajacy=None, usluga=None, katalog_pracy=None, skad=None, gdzie=None, **kw):
        widziane.update(tekst=tekst, historia=historia, zlecajacy=zlecajacy, skad=skad, gdzie=gdzie, **kw)
        return wykonaj_tekst(tekst, historia, zlecajacy, usluga=u, katalog_pracy=d)

    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", atrapa)
    zl = Zlecenie(
        miejsce=Miejsce("slack", "T1", "D1", "1.0"),
        zlecajacy="UANIA",
        tekst="zrób szkic",
        historia=[Wpis("1.0", "UANIA", "klient pyta o termin"), Wpis("2.0", "UANIA", "@Kamil zrób szkic")],
        prywatna=True,
    )
    assert wykonawca(d)(zl) == "odpowiedź claude"
    assert widziane["historia"] == "[UANIA] klient pyta o termin" and widziane["zlecajacy"] == "UANIA"
    assert widziane["skad"] == "Slack, rozmowa prywatna"
    # Bez bramki każda osoba ma własną pamięć osobistą; pamięć zespołu jest wspólna dla zespołu Slacka.
    assert widziane["gdzie"].osoba == "slack:T1:UANIA" and widziane["gdzie"].zespol == "slack:T1"
    # Szkice z tego zlecenia zatwierdza Ania, a wynik wraca do tego wątku.
    assert widziane["kto"] == "slack:T1:UANIA" and widziane["miejsce"] == zl.miejsce


def test_wykonawca_oddaje_szkice_do_karty(srodowisko, monkeypatch):
    from openkamil.rozmowa.model import Odpowiedz
    from openkamil.wykonawca import Wynik

    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", lambda *a, **kw: Wynik("Przygotowałem.", szkice=(7,)))
    zl = Zlecenie(Miejsce("slack", "T1", "C1", "1.0"), "UANIA", "dopisz", [], prywatna=False)
    assert wykonawca()(zl) == Odpowiedz("Przygotowałem.", szkice=(7,))


def test_dostawca_bez_zapisu_nie_dostaje_narzedzi_zapisujacych(srodowisko, monkeypatch):
    from openkamil import config, narzedzia
    from openkamil import wykonawca as w

    migruj()
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    assert "mcp__kamil__plik_dopisz" in " ".join(json.loads(zrzut.read_text())["argv"])
    monkeypatch.setattr(w, "BEZ_ZAPISU", frozenset({"claude"}))
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    argv = " ".join(json.loads(zrzut.read_text())["argv"])
    assert "mcp__kamil__pamiec_zapisz" in argv and "plik_dopisz" not in argv


def test_na_serwerze_bez_maca_kamil_wie_czego_brakuje_i_jak_to_odblokowac(srodowisko, monkeypatch):
    """Na naszym serwerze nie ma narzędzi, pamięci, plików ani internetu: Kamil dostaje o tym dopisek z adresem aplikacji,
    zamiast kończyć na „nie mogę”. Na komputerze człowieka dopisku nie ma."""
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    assert "na serwerze OpenKamil" not in json.loads(zrzut.read_text())["prompt"]
    monkeypatch.setattr(type(u), "lokalnie", property(lambda self: False))  # serwer, ale z kontem już zalogowanym
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    zlecenie = json.loads(zrzut.read_text())["prompt"]
    assert "na serwerze OpenKamil" in zlecenie and "https://openkamil.com/start/" in zlecenie
    assert "nie masz narzędzi, pamięci, plików ani internetu" in zlecenie


def test_dostawca_bez_zapisu_dostaje_dopisek_z_droga_dalej(srodowisko, monkeypatch):
    from openkamil import config, narzedzia
    from openkamil import wykonawca as w

    migruj()
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    assert "nie mam narzędzi zapisujących" not in json.loads(zrzut.read_text())["prompt"]
    monkeypatch.setattr(w, "BEZ_ZAPISU", frozenset({"claude"}))
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    zlecenie = json.loads(zrzut.read_text())["prompt"]
    assert "nie mam narzędzi zapisujących" in zlecenie and "Ustawienia → Konta AI" in zlecenie


def test_z_serwerem_narzedzi_kamil_dostaje_pamiec_i_mcp(srodowisko, monkeypatch):
    """Na komputerze człowieka: fakty w bloku, a narzędzia pamięci przez nasz serwer MCP z tokenem tego zlecenia."""
    from openkamil import narzedzia, pamiec
    from openkamil.pamiec import Gdzie

    migruj()
    pamiec.zapisz_fakt(Gdzie(), "Faktury wysyłamy do Oli")
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    przed = set(narzedzia._sesje)
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    dane = json.loads(zrzut.read_text())
    argv, prompt = dane["argv"], dane["prompt"]
    assert "--mcp-config" in argv and "mcp__kamil__pamiec_zapisz" in " ".join(argv)
    assert "(zespół) Faktury wysyłamy do Oli" in prompt and zachowanie.PAMIEC_TAK in prompt
    assert set(narzedzia._sesje) == przed  # token wygasł razem ze zleceniem


def test_bez_serwera_narzedzi_pamiec_tylko_do_czytania(srodowisko):
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zrzut = d / "zrzut.json"
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d)
    dane = json.loads(zrzut.read_text())
    assert "--mcp-config" not in dane["argv"] and zachowanie.PAMIEC_NIE in dane["prompt"]


def test_przeglad_rusza_gdy_czlowiek_mowi_cos_trwalego_a_kamil_nie_zapisal(srodowisko, monkeypatch):
    from openkamil import narzedzia
    from openkamil import wykonawca as w

    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    wywolania = []
    monkeypatch.setattr(w, "_przeglad", lambda *a, **k: wywolania.append(a))
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wykonaj_tekst("Zapamiętaj: faktury wysyłamy do Oli", usluga=u, katalog_pracy=d)
    for _ in range(50):
        if wywolania:
            break
        time.sleep(0.05)
    assert len(wywolania) == 1
    wykonaj_tekst("napisz szkic maila do klienta", usluga=u, katalog_pracy=d)
    time.sleep(0.2)
    assert len(wywolania) == 1


@pytest.mark.parametrize(
    ("tekst", "uzyte", "oczekiwane"),
    [
        ("Zapamiętaj, że faktury idą do Oli", [], True),
        ("od teraz podpisuj maile jako Zespół", [], True),
        ("Ola odpowiada za faktury", [], True),
        ("Zapamiętaj, że faktury idą do Oli", ["pamiec_zapisz"], False),
        ("napisz szkic odpowiedzi do klienta", [], False),
    ],
)
def test_kiedy_przeglad(tekst, uzyte, oczekiwane):
    from openkamil.wykonawca import potrzebny_przeglad

    assert potrzebny_przeglad(tekst, uzyte) is oczekiwane


def test_gemini_na_razie_bez_zapisu():
    """agy nie przeszedł jeszcze sprawdzenia wyłączenia własnych narzędzi: Gemini nie dostaje narzędzi zapisujących."""
    from openkamil import wykonawca as w

    assert "gemini" in w.BEZ_ZAPISU
    assert "chatgpt" not in w.BEZ_ZAPISU and "claude" not in w.BEZ_ZAPISU


def test_zalaczniki_w_kontekscie_a_gotowe_pliki_w_wyniku(srodowisko, monkeypatch):
    """E2: nazwy załączników idą do modelu, a plik zrobiony narzędziem wraca w Wynik.pliki (potem do wątku)."""
    from openkamil import narzedzia

    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wejscie = d / "zalaczniki"
    wejscie.mkdir()
    (wejscie / "faktury.csv").write_text("numer,brutto\nF1,10.00\n")
    otworz = narzedzia.otworz
    sesje = []

    def otworz_i_zrob_plik(*a, **kw):  # tak, jakby model w trakcie zlecenia wywołał xlsx_utworz
        token, praca = otworz(*a, **kw)
        sesje.append(praca)
        arkusze = [{"nazwa": "A", "kolumny": ["x"], "wiersze": []}]
        narzedzia.wywolaj(praca, "xlsx_utworz", {"nazwa": "wynik", "arkusze": arkusze})
        narzedzia.wywolaj(praca, "plik_wyslij", {"plik": "wynik.xlsx", "powod": "arkusz, o który prosi"})
        return token, praca

    monkeypatch.setattr(narzedzia, "otworz", otworz_i_zrob_plik)
    zrzut = d / "zrzut.json"
    w = wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d, zalaczniki=wejscie)
    dane = json.loads(zrzut.read_text())
    argv, prompt = dane["argv"], dane["prompt"]
    assert "Załączniki w tym zleceniu: faktury.csv" in prompt and zachowanie.PLIKI_TAK in prompt
    assert "mcp__kamil__xlsx_utworz" in " ".join(argv) and "mcp__kamil__pdf_oferta" in " ".join(argv)
    assert sesje[0].wejscie == wejscie
    assert len(w.pliki) == 1 and w.pliki[0].name == "wynik.xlsx" and w.pliki[0].is_file()
    # Następna wiadomość w tej rozmowie: Kamil wie, że to jego plik i że ma zostać taki sam poza poprawką.
    (wejscie / "wynik.xlsx").write_bytes(w.pliki[0].read_bytes())
    wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=u, katalog_pracy=d, zalaczniki=wejscie)
    prompt = json.loads(zrzut.read_text())["prompt"]
    assert "które zrobiłeś Ty: „wynik.xlsx”. Prośba o poprawkę dotyczy tylko tego" in prompt


def test_wykonawca_oddaje_pliki_do_watku(srodowisko, monkeypatch, tmp_path):
    from openkamil.rozmowa.model import Odpowiedz
    from openkamil.wykonawca import Wynik

    plik = tmp_path / "Zestawienie.xlsx"
    dostal = {}

    def atrapa(*a, **kw):
        dostal.update(kw)
        return Wynik("Gotowe.", pliki=(plik,))

    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", atrapa)
    zl = Zlecenie(Miejsce("slack", "T1", "C1", "1.0"), "UANIA", "zestawienie", [], False, zalaczniki=tmp_path)
    assert wykonawca()(zl) == Odpowiedz("Gotowe.", pliki=(plik,))
    assert dostal["zalaczniki"] == tmp_path


def test_slack_po_limicie_startowym_przechodzi_na_wybrane_konto(srodowisko, monkeypatch):
    from types import SimpleNamespace

    from openkamil import wykonawca as w
    from openkamil.providers.events import Event, error_event

    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zaloguj(c, u, "chatgpt")
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    dane = {
        "wybor": {"dostawca": "claude", "konto": "lokalny"},
        "limit": "zapasowe",
        "zapasowe": {"dostawca": "chatgpt", "konto": "lokalny"},
    }
    r = c.put("/ai/komunikatory/slack", headers=H, json=dane)
    assert r.status_code == 200, r.text
    historia, polecenia = [], []

    def limit(acct, req):
        historia.append("claude")
        yield error_event("rate_limit", "limit")

    def wynik(acct, req):
        historia.append("chatgpt")
        polecenia.append(req.prompt)
        yield Event("text", text="Wynik testu.")

    monkeypatch.setattr(u.adaptery["claude"], "run", limit)
    monkeypatch.setattr(u.adaptery["codex"], "run", wynik)
    f = wykonawca(d, bramka=SimpleNamespace(bramka=lambda fn: fn))
    zl = Zlecenie(Miejsce("slack", "T1", "D1", "1.0"), "UANIA", "hej", [], True)
    assert "Wynik testu." in f(zl)
    assert historia == ["claude", "chatgpt"]

    def po_akcji(acct, req):
        yield Event("tool_call", tool="plik")
        yield error_event("rate_limit", "limit")

    monkeypatch.setattr(u.adaptery["claude"], "run", po_akcji)
    assert "Wynik testu." in f(zl)  # przerwane w połowie: zapasowe konto kończy i wie, co już zrobiono
    assert historia == ["claude", "chatgpt", "chatgpt"] and "stanęła w połowie" in polecenia[-1]


def test_przebieg_bez_koncowego_tekstu_oddaje_wynik_a_nie_zapowiedzi():
    from openkamil.wykonawca import _bez_koncowego_tekstu as bez

    raport = "A 1200, B 1450, C 1310, D 990, E 1105. Źródło: https://a.pl/x"
    assert bez([], "claude") == []
    assert bez([["Sprawdzam pocztę."], ["Szukam w plikach."], ["Raport jest gotowy."]], "claude") == [
        "Raport jest gotowy."
    ]
    assert bez([["Sprawdzam."], [raport], ["Zapisuję plik."]], "chatgpt") == [f"{raport}\n\nZapisuję plik."]
    assert bez([["Dzień ", "dobry"]], "gemini") == ["Dzień dobry"]


def test_gotowa_odpowiedz_podpisuje_link_do_surowych_danych(srodowisko, monkeypatch):
    """Cała droga: adres otwarty w pracy oddaje JSON, więc link zostaje i mówi, co się otworzy."""
    from openkamil import wykonawca as w
    from openkamil import zrodla

    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    adres = "https://api.pogoda-przyklad.com/v1/forecast"

    def przebieg(_ad, _acct, req, _dostawca, *_):
        req.otwarte.append(adres)
        return w.Przebieg([f"Jutro 21 stopni.\n\nŹródło: [Prognoza]({adres})"], None, True, None)

    monkeypatch.setattr(w, "_przebieg", przebieg)
    monkeypatch.setattr(zrodla, "wlaczone", lambda: True)
    monkeypatch.setattr(zrodla, "_jedno", lambda *_: (200, {"content-type": "application/json"}, b"{}"))
    wynik = wykonaj_tekst("Jaka jutro pogoda?", usluga=u, katalog_pracy=d)
    assert wynik.tekst.endswith(f"Źródło: [Prognoza (pogoda-przyklad.com), surowe dane]({adres})")
