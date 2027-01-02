"""Aplikacja na komputer: brakujący program dostawcy Kamil pobiera sam, zanim zacznie logowanie."""

import errno
import hashlib
import http.client
import io
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import FAKE, KIND, new_store, w_limicie

from openkamil import mowa
from openkamil.ai import instalator, logowanie
from openkamil.ai.api import router, usluga
from openkamil.ai.logowanie import KLASY, PROGRAMY, LogowanieAi
from openkamil.jezyk_okna import po_angielsku as po_ang

H = {"X-OpenKamil": "1"}
LIMIT_TESTU_S = 30  # testy z logowaniem (pseudoterminal, proces dostawcy) nigdy nie blokują przebiegu;
# krócej niż faulthandler_timeout=60, żeby oba nie zrzucały stosu naraz


SIEC = "Nie udało się pobrać programu Claude. Sprawdź internet."
SIEC_EN = "Couldn’t download Claude. Check your internet connection."


def zbuduj(katalog: Path):
    store = new_store()
    brak = {p: KLASY[p](store, executable=[str(katalog / "brak" / p)]) for p in ("claude", "codex")}
    u = LogowanieAi(store, brak, katalog_instalacji=katalog)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usluga] = lambda: u
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)), u


@pytest.fixture
def katalog():
    with tempfile.TemporaryDirectory(prefix="kamil-inst-") as d:
        yield Path(d)


def atrapa_instalatora(monkeypatch, wywolania, czekaj: threading.Event | None = None, blad: Exception | None = None):
    """Zamiast pobierania: skrypt, który uruchamia atrapę CLI dostawcy."""

    def zainstaluj(prov, program, katalog_cli):
        wywolania.append(prov)
        if instalator.POSTEP.get() is not None:
            instalator.POSTEP.get()(30, 120)
        if czekaj is not None:
            czekaj.wait(5)
        if blad is not None:
            raise blad
        cel = Path(katalog_cli) / "bin" / program
        cel.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":  # skrypt udaje program tylko z końcówką .cmd, tak jak programy z npm
            cel = cel.with_suffix(".cmd")
            cel.write_text(f"@{subprocess.list2cmdline(FAKE + [KIND[prov]])} %*\n", encoding="utf-8")
            return cel
        cel.write_text(f'#!/bin/sh\nexec {shlex.join(FAKE + [KIND[prov]])} "$@"\n')
        cel.chmod(0o755)
        return cel

    monkeypatch.setattr(instalator, "zainstaluj", zainstaluj)


@w_limicie(LIMIT_TESTU_S)
def test_bez_programu_i_bez_instalacji_niedostepny():
    store = new_store()
    u = LogowanieAi(store, {p: KLASY[p](store, executable=["/nie/ma/" + p]) for p in ("claude", "codex")})
    s = u.status("claude")
    assert s["dostepny"] is False and "Nie znaleziono programu" in s["powod"] and s["instalacja"] is None
    u.zamknij()


@w_limicie(LIMIT_TESTU_S)
def test_logowanie_pobiera_program_raz_i_widac_postep(monkeypatch, katalog):
    wywolania, puszczaj = [], threading.Event()
    atrapa_instalatora(monkeypatch, wywolania, czekaj=puszczaj)
    c, u = zbuduj(katalog)
    try:
        s = c.get("/ai/claude/status").json()
        assert s["dostepny"] is True and s["instalacja"] == "potrzebna" and s["zalogowany"] is False
        odpowiedzi = []
        watki = [
            threading.Thread(target=lambda: odpowiedzi.append(c.post("/ai/claude/logowanie", headers=H)))
            for _ in range(2)
        ]
        for w in watki:
            w.start()
        s = czekaj_na_stan(c, "claude", "trwa")
        assert (s["pobrano"], s["rozmiar"]) == (30, 120)
        assert c.get("/ai/chatgpt/status").json()["instalacja"] == "potrzebna"
        puszczaj.set()
        for w in watki:
            w.join(15)
        assert wywolania == ["claude"]  # jedno pobieranie naraz, mimo kilku kliknięć
        r = next(r for r in odpowiedzi if r.status_code == 200)
        assert r.json()["adres"].startswith("https://auth.example.test/")
        s = c.get("/ai/claude/status").json()
        assert s["instalacja"] is None and s["pobrano"] is None
        assert Path(u.adaptery["claude"].exe[0]).parent == katalog / "bin"
    finally:
        puszczaj.set()
        u.zamknij()


def czekaj_na_stan(c, dostawca: str, stan: str) -> dict:
    for _ in range(200):
        s = c.get(f"/ai/{dostawca}/status").json()
        if s["instalacja"] == stan:
            return s
        time.sleep(0.02)
    raise AssertionError(s)


WSZYSCY = logowanie.DOSTAWCY | logowanie.DODATKOWI


@pytest.fixture
def wszyscy(monkeypatch, katalog):
    """Pusty profil ze wszystkimi dostawcami, także z tymi, których ta wersja jeszcze nie włącza."""
    monkeypatch.setattr(logowanie, "DOSTAWCY", WSZYSCY)
    monkeypatch.setattr(logowanie, "Z_LOGOWANIEM", tuple(d for d in WSZYSCY if d != logowanie.LOKALNY))
    wywolania = []
    atrapa_instalatora(monkeypatch, wywolania, blad=ConnectionResetError("zerwane"))
    store = new_store()
    u = LogowanieAi(
        store, {p: KLASY[p](store, executable=[str(katalog / "brak" / p)]) for p in KLASY}, katalog_instalacji=katalog
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usluga] = lambda: u
    yield TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)), u, wywolania
    u.zamknij()


def obejrzyj_wszystko(c, u):
    u.zapewnij_w_tle()  # start aplikacji
    assert c.get("/ai").status_code == 200
    assert c.get("/ai/konta").status_code == 200
    for d in WSZYSCY:
        assert c.get(f"/ai/{d}/status").status_code == 200
    for t in list(u._instalacje.values()):
        t.join(5)


@w_limicie(LIMIT_TESTU_S)
def test_ogladanie_listy_i_start_niczego_nie_pobieraja(wszyscy):
    c, u, wywolania = wszyscy
    obejrzyj_wszystko(c, u)
    assert wywolania == []


@pytest.mark.parametrize("dostawca", [d for d in WSZYSCY if d != logowanie.LOKALNY])
@w_limicie(LIMIT_TESTU_S)
def test_pobiera_sie_tylko_wybrany(wszyscy, dostawca):
    """Pobranie się tu nie udaje (zerwana sieć): jasny błąd, a druga próba zaczyna od nowa ten sam jeden program."""
    c, u, wywolania = wszyscy
    prov = WSZYSCY[dostawca][0]
    for proba in (1, 2):
        r = c.post(f"/ai/{dostawca}/logowanie", headers=H)
        assert r.status_code == 502 and "Sprawdź internet." in r.json()["detail"], r.text
        assert c.get(f"/ai/{dostawca}/status").json()["instalacja"] == "blad"
        obejrzyj_wszystko(c, u)
        assert wywolania == [prov] * proba


@pytest.mark.parametrize("dostawca", list(WSZYSCY))
@w_limicie(LIMIT_TESTU_S)
def test_podlaczone_konto_odzyskuje_brakujacy_program(wszyscy, dostawca):
    """Konto już działa, a program zniknął (nowa wersja albo sprzątanie dysku): start pobiera ten jeden sam."""
    c, u, wywolania = wszyscy
    prov = "codex" if dostawca == logowanie.LOKALNY else WSZYSCY[dostawca][0]
    acct = u._konto(dostawca, None, "ollama" if dostawca == logowanie.LOKALNY else None)[1]
    if dostawca != logowanie.LOKALNY:  # katalog sam nic nie znaczy: zostaje też po wylogowaniu i przerwanym logowaniu
        obejrzyj_wszystko(c, u)
        assert wywolania == []
        (acct.root / logowanie.POLACZONE).touch()
    u.zapewnij_w_tle()
    for t in u._instalacje.values():
        t.join(5)
    assert wywolania == [prov]


Z_LOGOWANIEM = [d for d in WSZYSCY if d != logowanie.LOKALNY]


def krotko(program: str) -> str:
    """Nazwa programu bez wersji i końcówki: „copilot-1.2.3.exe” → „copilot”."""
    return re.split(r"[-.]", Path(program).name)[0]


@pytest.fixture
def wybory(wszyscy, monkeypatch):
    """Pobieranie każdego programu czeka na swój znak, a `otwarte` zbiera programy logowania, które ruszyły."""
    c, u, wywolania = wszyscy
    znak, otwarte = {p: threading.Event() for p in KLASY}, []
    bez_atrapy = {krotko(PROGRAMY[p]) for p in PROGRAMY if p not in KIND}
    for p in PROGRAMY:
        monkeypatch.setitem(KIND, p, KIND.get(p, "brak"))
    atrapa_instalatora(monkeypatch, wywolania)
    zainstaluj, ruszyl = instalator.zainstaluj, logowanie.PtyLogin.start

    def z_czekaniem(prov, *a):
        znak[prov].wait(10)
        return zainstaluj(prov, *a)

    def start(login):
        otwarte.append(krotko(login.argv[0]))
        if otwarte[-1] in bez_atrapy:
            login.url = "https://auth.example.test/logowanie"
        else:
            ruszyl(login)

    monkeypatch.setattr(instalator, "zainstaluj", z_czekaniem)
    monkeypatch.setattr(logowanie.PtyLogin, "start", start)
    odpowiedzi, watki = {}, []

    def wybierz(nazwa, sciezka):
        ile = u._proba
        watki.append(threading.Thread(target=lambda: odpowiedzi.update({nazwa: c.post(sciezka, headers=H)})))
        watki[-1].start()
        for _ in range(500):
            if u._proba is not ile:
                return watki[-1]
            time.sleep(0.01)
        raise AssertionError("wybór nie doszedł")

    yield c, u, wybierz, znak, otwarte, odpowiedzi
    for z in znak.values():
        z.set()
    for w in watki:
        w.join(10)


@pytest.mark.parametrize("a", Z_LOGOWANIEM)
@w_limicie(LIMIT_TESTU_S)
def test_zmiana_kafelka_w_trakcie_pobierania_otwiera_tylko_ostatni(wybory, a):
    """Wybór A, w trakcie pobierania wybór B: strona B się otwiera, a pobranie A kończy się po cichu."""
    c, u, wybierz, znak, otwarte, odpowiedzi = wybory
    b = Z_LOGOWANIEM[(Z_LOGOWANIEM.index(a) + 1) % len(Z_LOGOWANIEM)]
    pa, pb = WSZYSCY[a][0], WSZYSCY[b][0]
    wa = wybierz("a", f"/ai/{a}/logowanie")
    wb = wybierz("b", f"/ai/{b}/logowanie")
    c.delete(f"/ai/{a}/logowanie", headers=H)  # okno zamyka A już po wyborze B: B ma to przetrwać
    znak[pa].set()
    wa.join(10)
    assert odpowiedzi["a"].status_code == 409 and otwarte == []
    znak[pb].set()
    wb.join(20)
    assert odpowiedzi["b"].status_code == 200, odpowiedzi["b"].text
    assert odpowiedzi["b"].json()["dostawca"] == b
    assert otwarte == [krotko(PROGRAMY[pb])]
    assert not c.get(f"/ai/{a}/status").json()["logowanie_w_toku"]
    assert [k["dostawca"] for k in c.get("/ai/konta").json()] == [b]  # po A nie zostaje puste konto


@pytest.mark.parametrize("a", Z_LOGOWANIEM)
@w_limicie(LIMIT_TESTU_S)
def test_wroc_w_trakcie_pobierania_nie_otwiera_strony(wybory, a):
    """„Wróć” albo zamknięte okno: program może się dograć, ale strona się nie otwiera. Nowy wybór działa od razu."""
    c, u, wybierz, znak, otwarte, odpowiedzi = wybory
    wa = wybierz("a", f"/ai/{a}/logowanie")
    assert c.delete(f"/ai/{a}/logowanie", headers=H).status_code < 300
    znak[WSZYSCY[a][0]].set()
    wa.join(10)
    assert odpowiedzi["a"].status_code == 409 and otwarte == []
    assert c.get("/ai/konta").json() == []
    assert c.post(f"/ai/{a}/logowanie", headers=H).status_code == 200


@w_limicie(LIMIT_TESTU_S)
def test_model_z_komputera_porzucony_dla_innego_ai(wybory, monkeypatch):
    c, u, wybierz, znak, otwarte, odpowiedzi = wybory
    monkeypatch.setattr(type(u.adaptery[logowanie.LOKALNY]), "dostepne", lambda *_: ["model"])
    wa = wybierz("a", "/ai/lokalne/ollama")
    wb = wybierz("b", "/ai/claude/logowanie")
    znak["codex"].set()
    wa.join(10)
    assert odpowiedzi["a"].status_code == 409, odpowiedzi["a"].text
    assert c.get("/ai/konta").json() == []
    znak["claude"].set()
    wb.join(20)
    assert odpowiedzi["b"].status_code == 200 and otwarte == ["claude"]


@w_limicie(LIMIT_TESTU_S)
def test_anulowanie_tuz_przed_startem_programu_nie_otwiera_strony(wybory, monkeypatch):
    """Zmiana wyboru po pobraniu, a przed uruchomieniem programu dostawcy, też zatrzymuje logowanie."""
    c, u, _, znak, otwarte, _ = wybory
    znak["claude"].set()
    zamknij = u._zamknij_dokonczone
    monkeypatch.setattr(u, "_zamknij_dokonczone", lambda d: (zamknij(d), u.anuluj("claude")))
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 409
    assert otwarte == [] and c.get("/ai/konta").json() == []


def test_pobieranie_podaje_postep_i_poznaje_zerwane_lacze(monkeypatch):
    dane = os.urandom(600_000)

    class Odpowiedz(io.BytesIO):
        headers = {"Content-Length": str(len(dane))}

    monkeypatch.setattr(instalator.urllib.request, "urlopen", lambda *_, **__: Odpowiedz(tresc))
    kroki = []
    token = instalator.POSTEP.set(lambda *k: kroki.append(k))
    try:
        tresc = dane
        assert instalator._pobierz("https://pliki.example.test/program") == dane
        assert kroki == [(262_144, 600_000), (524_288, 600_000), (600_000, 600_000)]
        kroki.clear()
        assert instalator._pobierz("https://pliki.example.test/manifest", limit=10**6) == dane and kroki == []
        tresc = dane[:300_000]  # łącze zerwane w połowie: urllib kończy wtedy bez błędu
        with pytest.raises(ConnectionResetError):
            instalator._pobierz("https://pliki.example.test/program")
    finally:
        instalator.POSTEP.reset(token)


@w_limicie(LIMIT_TESTU_S)
def test_nieudane_pobieranie_daje_komunikat_i_mozna_ponowic(monkeypatch, katalog):
    wywolania = []
    atrapa_instalatora(monkeypatch, wywolania, blad=instalator.BladInstalacji("Suma kontrolna się nie zgadza."))
    c, u = zbuduj(katalog)
    try:
        r = c.post("/ai/chatgpt/logowanie", headers=H)
        assert r.status_code == 502 and "Suma kontrolna" in r.json()["detail"]
        assert czekaj_na_stan(c, "chatgpt", "blad")["pobrano"] is None
        atrapa_instalatora(monkeypatch, wywolania)
        assert c.post("/ai/chatgpt/logowanie", headers=H).status_code == 200
        assert wywolania == ["codex", "codex"]
    finally:
        u.zamknij()


@w_limicie(LIMIT_TESTU_S)
@pytest.mark.parametrize(
    ("blad", "slowa", "po_angielsku"),
    [
        (OSError(errno.ENOSPC, "No space left on device"), "Na dysku brakuje miejsca", "The disk is full"),
        (PermissionError(errno.EACCES, "Permission denied"), "Sprawdź prawa", "Check the permissions"),
        (OSError(errno.EROFS, "Read-only file system"), "Sprawdź prawa", "Check the permissions"),
        (urllib.error.URLError(socket.gaierror(-2, "Name or service not known")), SIEC, SIEC_EN),
        (ConnectionResetError(errno.ECONNRESET, "reset"), SIEC, SIEC_EN),
        (TimeoutError("timed out"), SIEC, SIEC_EN),
        (http.client.IncompleteRead(b""), SIEC, SIEC_EN),
        (
            urllib.error.HTTPError("https://x.test", 503, "", None, None),
            "Claude. Spróbuj jeszcze raz.",
            "Claude. Try again.",
        ),
        (ValueError("zły opis paczki"), "Claude. Spróbuj jeszcze raz.", "Claude. Try again."),
    ],
)
def test_komunikat_mowi_prawdziwa_przyczyne(monkeypatch, katalog, blad, slowa, po_angielsku):
    """Pełny dysk to nie „brak połączenia”: człowiek ma wiedzieć, co naprawić, zanim spróbuje jeszcze raz."""
    atrapa_instalatora(monkeypatch, [], blad=blad)
    c, u = zbuduj(katalog)
    try:
        r = c.post("/ai/claude/logowanie", headers=H)
        assert r.status_code == 502 and slowa in r.json()["detail"]
        assert ("internet" in r.json()["detail"]) is (slowa == SIEC)
        assert po_angielsku in po_ang(r.json()["detail"])
    finally:
        u.zamknij()


def test_instalator_sprawdza_sume_i_wyciaga_program(monkeypatch, katalog):
    program = b"#!/bin/sh\necho ok\n"
    bufor = io.BytesIO()
    with tarfile.open(fileobj=bufor, mode="w:gz") as t:
        info = tarfile.TarInfo("antigravity")
        info.size = len(program)
        t.addfile(info, io.BytesIO(program))
    archiwum = bufor.getvalue()
    odpowiedz = [archiwum]
    monkeypatch.setattr(instalator, "_pobierz", lambda url, limit=0: odpowiedz[0])
    suma = hashlib.sha512(archiwum).hexdigest()
    monkeypatch.setitem(instalator.AGY_SUMY, ("darwin", "arm64"), ("darwin-arm/cli.tar.gz", suma))
    monkeypatch.setattr(instalator, "_system", lambda: ("darwin", "arm64"))
    cel = instalator.zainstaluj("gemini", "agy", katalog)
    assert cel.read_bytes() == program and os.access(cel, os.X_OK)

    odpowiedz[0] = archiwum + b"x"  # podmieniony plik
    with pytest.raises(instalator.BladInstalacji, match="Suma kontrolna"):
        instalator.zainstaluj("gemini", "agy2", katalog)
    assert not (katalog / "bin" / "agy2").exists()
    assert [p.name for p in (katalog / "bin").iterdir()] == ["agy"]  # bez resztek po nieudanym zapisie


def test_tylko_https():
    with pytest.raises(instalator.BladInstalacji):
        instalator._pobierz("http://example.test/plik")


def test_nowa_wersja_sprzata_stary_program(monkeypatch, katalog):
    """Program ma ok. 350 MB, więc po zmianie wersji poprzedni nie zostaje na dysku. Cudzych plików nie ruszamy."""
    dane = b"program"
    monkeypatch.setattr(instalator, "_pobierz", lambda url, limit=0: dane)
    monkeypatch.setattr(instalator, "_system", lambda: ("windows", "x64"))
    monkeypatch.setitem(instalator.AGY_SUMY, ("windows", "x64"), ("agy.exe", hashlib.sha512(dane).hexdigest()))
    monkeypatch.setitem(instalator.CURSOR_SUMY, ("windows", "x64"), ("c.exe", hashlib.sha256(dane).hexdigest()))
    for dostawca, program in (("gemini", "agy"), ("cursor", "cursor")):
        for stary in (f"{program}-0.9", program):
            (katalog / "bin").mkdir(exist_ok=True)
            (katalog / "bin" / stary).write_bytes(b"stary")
        nowy = instalator.zainstaluj(dostawca, f"{program}-1.0", katalog)
        assert nowy.exists() and (katalog / "bin" / program).exists()
        assert not (katalog / "bin" / f"{program}-0.9").exists()


def test_instalator_windows_bierze_exe(monkeypatch, katalog):
    """Windows: Claude jako claude.exe z platformy win32-x64, z sumą z manifestu."""
    program = b"MZ program"
    suma = hashlib.sha256(program).hexdigest()
    adresy = []

    def pobierz(url, limit=0):
        adresy.append(url)
        if url.endswith("/latest"):
            return b"2.1.345"
        if url.endswith("manifest.json"):
            return json.dumps({"platforms": {"win32-x64": {"binary": "claude.exe", "checksum": suma}}}).encode()
        return program

    monkeypatch.setattr(instalator, "_pobierz", pobierz)
    monkeypatch.setattr(instalator, "_system", lambda: ("windows", "x64"))
    cel = instalator.zainstaluj("claude", "claude.exe", katalog)
    assert cel.name == "claude.exe" and cel.read_bytes() == program
    assert adresy[-1].endswith("/2.1.345/win32-x64/claude.exe")


def paczka_codex(wersja="0.177.3", dodatkowe=()):
    """Atrapa oficjalnej paczki Codex (codex-package-<cel>.tar.gz) i wydania z jej sumą."""
    pliki = [
        ("bin/codex", b"#!/bin/sh\necho codex\n", 0o755),
        ("bin/codex-code-mode-host", b"host", 0o755),
        ("codex-path/rg", b"rg", 0o755),
        ("codex-resources/codex-command-runner.exe", b"runner", 0o755),
        ("codex-resources/voice/bin/codex-voice-host", b"glos", 0o755),
        ("codex-package.json", json.dumps({"version": wersja, "entrypoint": "bin/codex"}).encode(), 0o644),
        *dodatkowe,
    ]
    bufor = io.BytesIO()
    with tarfile.open(fileobj=bufor, mode="w:gz") as t:
        for nazwa, dane, tryb in pliki:
            info = tarfile.TarInfo(nazwa)
            info.size, info.mode = len(dane), tryb
            t.addfile(info, io.BytesIO(dane))
    archiwum = bufor.getvalue()
    url = "https://github.com/openai/codex/releases/download/rust-v0/codex-package-aarch64-apple-darwin.tar.gz"
    wydanie = {
        "assets": [
            {
                "name": "codex-package-aarch64-apple-darwin.tar.gz",
                "browser_download_url": url,
                "digest": "sha256:" + hashlib.sha256(archiwum).hexdigest(),
            }
        ]
    }
    return archiwum, wydanie


def test_codex_instaluje_sie_jako_pelna_paczka(monkeypatch, katalog):
    """Codex czyta strony przez codex-code-mode-host obok siebie, a na Windows potrzebuje programów piaskownicy
    z codex-resources: instalujemy całą oficjalną paczkę, nie sam plik codex."""
    monkeypatch.setattr(instalator, "_system", lambda: ("darwin", "arm64"))
    stara, wydanie_starej = paczka_codex("0.175.0")
    archiwum, wydanie = paczka_codex()
    teraz = {"wydanie": wydanie_starej, "paczka": stara}

    def pobierz(url, limit=0):
        return json.dumps(teraz["wydanie"]).encode() if url == instalator.CODEX_WYDANIE else teraz["paczka"]

    monkeypatch.setattr(instalator, "_pobierz", pobierz)
    instalator.zainstaluj("codex", "codex", katalog)
    teraz.update(wydanie=wydanie, paczka=archiwum)
    cel = instalator.zainstaluj("codex", "codex", katalog)
    paczka = katalog / "pakiety" / "codex-0.177.3"
    assert cel == paczka / "bin" / "codex" and os.access(cel, os.X_OK)
    assert (paczka / "bin" / "codex-code-mode-host").read_bytes() == b"host"
    assert (paczka / "codex-resources" / "codex-command-runner.exe").exists()
    assert not (paczka / "codex-resources" / "voice").exists()  # głos pomijamy
    assert sorted(p.name for p in (katalog / "pakiety").iterdir()) == ["codex-0.177.3"]  # stara wersja usunięta
    assert instalator.pakiet_codex(katalog) == cel

    # Podmieniona paczka (suma się nie zgadza) i paczka z dowiązaniem: nic nie zostaje.
    monkeypatch.setattr(instalator, "_pobierz", lambda url, limit=0: archiwum + b"x")
    with pytest.raises(instalator.BladInstalacji, match="Suma kontrolna"):
        instalator.zainstaluj_pakiet_codex(katalog, wydanie)
    zla = io.BytesIO()
    with tarfile.open(fileobj=zla, mode="w:gz") as t:
        info = tarfile.TarInfo("bin/codex")
        info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(info)
    zla_dane = zla.getvalue()
    wydanie["assets"][0]["digest"] = "sha256:" + hashlib.sha256(zla_dane).hexdigest()
    monkeypatch.setattr(instalator, "_pobierz", lambda url, limit=0: zla_dane)
    with pytest.raises(instalator.BladInstalacji, match="Nieoczekiwana"):
        instalator.zainstaluj_pakiet_codex(katalog, wydanie)
    assert sorted(p.name for p in (katalog / "pakiety").iterdir()) == ["codex-0.177.3"]  # bez resztek

    # Adapter przy starcie bierze program z paczki, nie stary plik z bin.
    from openkamil.ai.logowanie import zbuduj_adaptery

    (katalog / "bin").mkdir()
    (katalog / "bin" / PROGRAMY["codex"]).write_text("stary")
    assert zbuduj_adaptery(new_store(), katalog)["codex"].exe == [str(cel)]


def test_stary_codex_przechodzi_na_paczke_przed_zleceniem(monkeypatch, katalog):
    """Instalacja sprzed paczki (sam bin/codex): przed zleceniem na koncie ChatGPT Kamil dociąga pełną paczkę i od razu
    jej używa. Nazwa z wykonawcy to dostawca („chatgpt”), nie program. Nieudane pobranie nie blokuje zlecenia."""
    from openkamil.providers.codex import CodexAdapter

    stary = katalog / "bin" / PROGRAMY["codex"]
    stary.parent.mkdir(parents=True)
    stary.write_text("#!/bin/sh\n")
    stary.chmod(0o755)
    proby = []

    def zainstaluj_pakiet(katalog_cli, wydanie=None):
        proby.append(1)
        if len(proby) == 1:
            raise OSError("brak sieci")
        cel = Path(katalog_cli) / "pakiety" / "codex-1.0.0" / "bin" / PROGRAMY["codex"]
        cel.parent.mkdir(parents=True)
        cel.write_text("#!/bin/sh\n")
        cel.chmod(0o755)
        return cel

    monkeypatch.setattr(instalator, "zainstaluj_pakiet_codex", zainstaluj_pakiet)
    store = new_store()
    u = LogowanieAi(store, {"codex": CodexAdapter(store, executable=[str(stary)])}, katalog_instalacji=katalog)
    assert u.zapewnij_pelny_program("chatgpt").exe == [str(stary)]  # pierwsza próba się nie udała: stary program
    assert u.zapewnij_pelny_program("chatgpt").exe == [str(stary)] and len(proby) == 1  # bez ponawiania od razu
    u._blad_pakietu -= 10_000
    ad = u.zapewnij_pelny_program("chatgpt")
    assert (
        ad.exe == [str(katalog / "pakiety" / "codex-1.0.0" / "bin" / PROGRAMY["codex"])] and u.adaptery["codex"] is ad
    )
    assert not stary.exists()  # stary plik sprzątnięty
    assert u.zapewnij_pelny_program("chatgpt") is ad and len(proby) == 2
    assert u.zapewnij_pelny_program("claude") is None  # inni dostawcy bez zmian


def test_czytanie_stron_w_argumentach_dostawcow(katalog):
    from openkamil.providers.base import RunRequest
    from openkamil.providers.claude import ClaudeAdapter
    from openkamil.providers.codex import CodexAdapter

    store = new_store()
    acct = None  # bez zasad i narzędzi run_args nie czyta konta
    req = RunRequest(prompt="p", cwd=str(katalog), internet=True)
    arg = CodexAdapter(store).run_args(req, acct)
    assert 'web_search="live"' in arg and "read-only" in arg and "features.shell_tool=false" in arg
    assert 'web_search="disabled"' in CodexAdapter(store).run_args(RunRequest(prompt="p", cwd="."), acct)
    claude = ClaudeAdapter(store)
    claude.prepare(req, store.account("claude", "ania", "U_A"))
    c = claude.run_args(req, acct)
    assert c[c.index("--tools") + 1] == "WebSearch,WebFetch"
    lista = json.loads(Path(c[c.index("--settings") + 1]).read_text())
    assert lista == {"permissions": {"allow": ["WebSearch", "WebFetch"]}}
    bez = ClaudeAdapter(store).run_args(RunRequest(prompt="p", cwd="."), acct)
    assert bez[bez.index("--tools") + 1] == "" and "--settings" not in bez


def paczka_copilota(system: str, nazwa: str):
    """Atrapa archiwum z wydania github/copilot-cli i samego wydania z jego sumą."""
    bufor, tresc = io.BytesIO(), b"#!/bin/sh\necho copilot\n"
    if system == "win32":
        with zipfile.ZipFile(bufor, "w") as t:
            t.writestr("copilot.exe", tresc)
    else:
        with tarfile.open(fileobj=bufor, mode="w:gz") as t:
            info = tarfile.TarInfo("copilot")
            info.size = len(tresc)
            t.addfile(info, io.BytesIO(tresc))
    archiwum = bufor.getvalue()
    url = f"https://github.com/github/copilot-cli/releases/download/v{instalator.COPILOT_WERSJA}/{nazwa}"
    suma = "sha256:" + hashlib.sha256(archiwum).hexdigest()
    return tresc, archiwum, {"assets": [{"name": nazwa, "browser_download_url": url, "digest": suma}]}


@pytest.mark.parametrize(
    ("system", "plik"),
    [(("darwin", "arm64"), "copilot-darwin-arm64.tar.gz"), (("windows", "x64"), "copilot-win32-x64.zip")],
)
def test_copilot_z_oficjalnego_wydania_ze_sprawdzona_suma(monkeypatch, katalog, system, plik):
    tresc, archiwum, wydanie = paczka_copilota("win32" if system[0] == "windows" else system[0], plik)
    monkeypatch.setattr(instalator, "_system", lambda: system)

    def pobierz(url, limit=None):
        return json.dumps(wydanie).encode() if url == instalator.COPILOT_WYDANIE else archiwum

    monkeypatch.setattr(instalator, "_pobierz", pobierz)
    stary = katalog / "bin" / "copilot-1.0.1"
    stary.parent.mkdir(parents=True)
    stary.write_text("stary")
    cel = instalator.zainstaluj("copilot", f"copilot-{instalator.COPILOT_WERSJA}", katalog)
    assert cel.read_bytes() == tresc and os.access(cel, os.X_OK)
    assert not stary.exists()  # ~190 MB nie zostaje po zmianie wersji

    wydanie["assets"][0]["digest"] = "sha256:" + "0" * 64
    with pytest.raises(instalator.BladInstalacji):
        instalator.zainstaluj("copilot", f"copilot-{instalator.COPILOT_WERSJA}", katalog)
    wydanie["assets"][0]["browser_download_url"] = "https://zly.example.test/copilot"
    with pytest.raises(instalator.BladInstalacji):
        instalator.zainstaluj("copilot", f"copilot-{instalator.COPILOT_WERSJA}", katalog)


@pytest.mark.parametrize("system", list(instalator.GROK_SUMY))
def test_grok_w_stalej_wersji_ze_sprawdzona_suma(monkeypatch, katalog, system):
    """xAI nie podaje sum, więc pilnujemy własnych: podmieniony plik na serwerze nie zostanie uruchomiony."""
    plik, tresc, adresy = instalator.GROK_SUMY[system][0], b"program", []
    monkeypatch.setattr(instalator, "_system", lambda: system)
    monkeypatch.setattr(instalator, "_pobierz", lambda url, limit=None: adresy.append(url) or tresc)
    nazwa = f"grok-{instalator.GROK_WERSJA}"
    with pytest.raises(instalator.BladInstalacji):
        instalator.zainstaluj("grok", nazwa, katalog)
    assert adresy == [f"https://x.ai/cli/grok-{instalator.GROK_WERSJA}-{plik}"]
    assert not (katalog / "bin" / nazwa).exists()

    monkeypatch.setitem(instalator.GROK_SUMY, system, (plik, hashlib.sha256(tresc).hexdigest()))
    stary = katalog / "bin" / "grok-1.0.1"
    stary.parent.mkdir(parents=True, exist_ok=True)
    stary.write_text("stary")
    cel = instalator.zainstaluj("grok", nazwa, katalog)
    assert cel.read_bytes() == tresc and os.access(cel, os.X_OK) and not stary.exists()


def test_program_copilota_jest_z_tej_samej_pary_co_biblioteka(katalog):
    from copilot._cli_version import CLI_VERSION

    from openkamil.ai.logowanie import zbuduj_adaptery

    assert instalator.COPILOT_WERSJA == CLI_VERSION  # inna wersja odmawia połączenia
    # Kamil bierze tylko własny egzemplarz, nigdy `copilot` z terminala człowieka w innej wersji.
    exe = zbuduj_adaptery(new_store(), katalog, szukaj=True)["copilot"].exe
    assert exe == [str(katalog / "bin" / PROGRAMY["copilot"])]


@pytest.mark.parametrize("modul, klasa, daj", [(logowanie, "LogowanieAi", "domyslna_usluga"), (mowa, "Mowa", "mowa")])
@w_limicie(LIMIT_TESTU_S)
def test_pierwsze_zadania_naraz_dostaja_te_sama_usluge(monkeypatch, modul, klasa, daj):
    """Okno po starcie pyta kilkoma żądaniami naraz. Druga usługa pobierałaby te same setki megabajtów drugi raz."""
    zbudowane, razem, dostane = [], threading.Barrier(6), []

    class Wolna:
        def __init__(self, *_, **__):
            zbudowane.append(self)
            time.sleep(0.2)

        def zapewnij_w_tle(self):
            pass

    monkeypatch.setattr(modul, klasa, Wolna)
    pobierz = getattr(modul, daj)
    pobierz.cache_clear()
    try:
        watki = [threading.Thread(target=lambda: (razem.wait(5), dostane.append(pobierz()))) for _ in range(6)]
        for w in watki:
            w.start()
        for w in watki:
            w.join(10)
        assert len(zbudowane) == 1 and dostane == zbudowane * 6
    finally:
        pobierz.cache_clear()
