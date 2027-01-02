"""Sprawdzenie zainstalowanej aplikacji OpenKamil (CI na Windows i ręcznie na Macu), bez logowania człowieka.

1. Kamil odpowiada pod 127.0.0.1:47615.
2. Strona konfiguracji z zaufanego adresu może zapytać, czy Kamil jest (CORS i sieć lokalna), i tylko o to.
3. Dla każdego dostawcy, którego Kamil ma włączonego: aplikacja sama pobiera jego program, a logowanie lokalne (bez
   kodu) daje adres strony logowania. Logowania nie kończymy (to robi człowiek w przeglądarce), tylko anulujemy.
4. Windows: strona logowania otwiera się raz, w zwykłej przeglądarce człowieka (nie z pustym profilem w folderze
   konta), a anulowanie nie zamyka tej przeglądarki i sprząta folder konta.

Błąd u jednego dostawcy nie przerywa próby: sprawdzeni są wszyscy, a na końcu jest lista wszystkich błędów.

Użycie: python sprawdz_aplikacje.py [--tylko-zdrowie]
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import closing, suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ADRES = "http://127.0.0.1:47615"
STRONA = "https://openkamil.com"
NA_WINDOWS = sys.platform == "win32"
PRZEGLADARKI = ("msedge.exe", "chrome.exe", "firefox.exe", "brave.exe")
OD_1601_S = 11_644_473_600  # Chromium liczy czas od 1601 roku
ZAPIS_HISTORII_S = 12  # Chromium zapisuje historię na dysk co 10 s
# Strony logowania dostawców (host adresu, który program dostawcy otwiera w przeglądarce).
PODSTAWOWI = {"claude", "chatgpt"}  # ci muszą być wszędzie, pozostali tylko tam, gdzie aplikacja ich włącza
LOGOWANIE = {
    "claude": ("claude.ai", "claude.com", "anthropic.com"),
    "chatgpt": ("auth.openai.com",),
    "copilot": ("github.com",),
    "gemini": ("accounts.google.com",),
    "grok": ("accounts.x.ai", "auth.x.ai"),
    "cursor": ("cursor.com",),
}
BEZ_LOGOWANIA = {"lokalny"}  # model na własnym serwerze: nie ma strony logowania
BLEDY: list[str] = []
NIESPRAWDZONE: list[str] = []


def blad(opis: str) -> None:
    print(f"BŁĄD  {opis}", flush=True)
    BLEDY.append(opis)


def niesprawdzone(opis: str) -> None:
    print(f"NIESPRAWDZONE  {opis}", flush=True)
    NIESPRAWDZONE.append(opis)


def zapytanie(metoda: str, sciezka: str, naglowki: dict | None = None, limit: float = 300) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(  # noqa: S310 (tylko http://127.0.0.1)
        ADRES + sciezka, method=metoda, headers={"X-OpenKamil": "1", **(naglowki or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=limit) as r:  # noqa: S310 (tylko 127.0.0.1)
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def czekaj_na_kamila(limit_s: int = 120) -> None:
    koniec = time.time() + limit_s
    while time.time() < koniec:
        try:
            if zapytanie("GET", "/zdrowie", limit=3)[0] == 200:
                print("OK  Kamil odpowiada")
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit("BŁĄD  Kamil nie wstał")


def _zgoda_dla_strony(sciezka: str) -> tuple[int, dict[str, str]]:
    kod, nagl, _ = zapytanie(
        "OPTIONS",
        sciezka,
        {
            "Origin": STRONA,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-openkamil",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    return kod, {k.lower(): v for k, v in nagl.items()}


def sprawdz_strone() -> None:
    kod, nagl = _zgoda_dla_strony("/ai/obecnosc")
    if kod != 204 or nagl.get("access-control-allow-origin") != STRONA:
        sys.exit(f"BŁĄD  strona konfiguracji nie może zapytać, czy Kamil działa (kod {kod})")
    kod, nagl = _zgoda_dla_strony("/ai/konta")
    if zle := [k for k in nagl if k.startswith("access-control-")]:
        sys.exit(f"BŁĄD  strona z internetu może pytać o konta AI (kod {kod}, {', '.join(zle)})")
    print("OK  strona konfiguracji widzi, że Kamil działa, a kont AI nie")


def wlaczeni() -> list[str]:
    kod, _, cialo = zapytanie("GET", "/ai")
    if kod != 200:
        sys.exit(f"BŁĄD  Kamil nie podaje listy kont AI (kod {kod})")
    kto = [k["dostawca"] for k in json.loads(cialo) if k["dostepny"]]
    if brak := PODSTAWOWI - set(kto):
        sys.exit(f"BŁĄD  w Kamilu nie da się połączyć: {', '.join(sorted(brak))}")
    return kto


PRZEKIEROWANIE = 0xC0000000  # bity `transition`: przekierowała strona albo jej serwer


@dataclass
class Wpis:
    """Jedno wejście na stronę z historii przeglądarki."""

    profil: str
    czas: float
    przejscie: int  # bity `transition` z Chromium
    skad: int  # `from_visit`: poprzednie wejście w tej karcie, 0: nie było
    karta: int  # 0: przeglądarka jej nie zapisała
    strona: str  # sam host i ścieżka, bez parametrów adresu
    logowanie: bool

    @property
    def z_zewnatrz(self) -> bool:
        """Otwarte adresem, a nie przez stronę: jej przekierowania i odświeżenia mają `skad`."""
        return self.logowanie and self.skad == 0 and bool(self.przejscie & 0x10000000)  # początek przejścia

    def __str__(self) -> str:
        godzina = time.strftime("%H:%M:%S", time.localtime(self.czas))
        return (
            f"{godzina} {self.profil}: {self.strona}, transition {self.przejscie:08x}, from_visit {self.skad}, "
            f"karta {self.karta or 'nieznana'}{', to logowanie' if self.logowanie else ''}"
        )


def _to_logowanie(url: str, dostawca: str) -> bool:
    """Strona, od której zaczyna się logowanie u dostawcy. Adresu z programu nie porównujemy: nowy Claude wypisuje
    człowiekowi krótki link, a w przeglądarce otwiera pełny, i nie mają wspólnego pola."""
    u = urlsplit(url)
    if u.scheme != "https" or not (u.hostname or "").endswith(LOGOWANIE.get(dostawca, "")):
        return False
    pola = parse_qs(u.query)
    if dostawca == "grok" and u.path == "/oauth2/device":
        return "user_code" in pola
    if dostawca == "gemini":  # Google: dalsze strony (/v3/signin/…) to już przekierowanie w tej samej karcie
        return u.path in ("/o/oauth2/auth", "/o/oauth2/v2/auth") and "client_id" in pola
    if dostawca == "cursor":  # adres z kluczem logowania stoi w środku drugiego adresu
        return u.path == "/api/auth/login" and "challenge=" in pola.get("redirect_uri", [""])[0]
    return u.path.endswith("/authorize") and "code_challenge" in pola


def _wpisy(dostawca: str, od: float) -> list[Wpis]:
    """Wejścia na strony od chwili `od` (historia Edge i Chrome na tym koncie)."""
    wpisy = []
    lokalne = Path(os.environ["LOCALAPPDATA"])
    for historia in [*lokalne.glob("Microsoft/Edge/User Data/*/History"), *lokalne.glob("Google/Chrome/*/*/History")]:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            try:
                for p in historia.parent.glob("History*"):  # z dziennikiem zmian, jeśli jest
                    if p.name in ("History", "History-journal", "History-wal"):
                        shutil.copy(p, t)
                with closing(sqlite3.connect(Path(t) / "History")) as baza:
                    wpisy += _z_bazy(baza, historia.parent.name, dostawca, od)
            except (OSError, sqlite3.Error):
                continue  # przeglądarka właśnie zapisuje: następna próba
    return sorted(wpisy, key=lambda w: w.czas)


def _z_bazy(baza: sqlite3.Connection, profil: str, dostawca: str, od: float) -> list[Wpis]:
    karty = {}
    with suppress(sqlite3.Error):  # starsza przeglądarka nie ma tej tabeli
        karty = dict(baza.execute("SELECT visit_id, tab_id FROM context_annotations WHERE tab_id > 0"))
    wiersze = baza.execute(
        "SELECT v.id, v.visit_time, v.transition, v.from_visit, u.url FROM visits v JOIN urls u ON u.id = v.url"
        " WHERE v.visit_time >= ?",
        (int((od + OD_1601_S) * 1e6),),
    ).fetchall()
    # Przy szybkim przekierowaniu przeglądarka zapisuje kartę dopiero przy stronie, na której ono się kończy.
    for nr, _czas, przejscie, skad, _url in reversed(wiersze):
        if nr in karty and przejscie & PRZEKIEROWANIE:
            karty.setdefault(skad, karty[nr])
    return [
        Wpis(
            profil,
            czas / 1e6 - OD_1601_S,
            przejscie & 0xFFFFFFFF,
            skad,
            karty.get(nr, 0),
            f"{urlsplit(url).hostname or urlsplit(url).scheme}{urlsplit(url).path if urlsplit(url).hostname else ''}",
            _to_logowanie(url, dostawca),
        )
        for nr, czas, przejscie, skad, url in wiersze
    ]


def _ile_otwarc(wpisy: list[Wpis]) -> int:
    """Ile kart z logowaniem dostał człowiek. Bez zapisanej karty każde wejście z zewnątrz liczy się osobno."""
    otwarcia = [w for w in wpisy if w.z_zewnatrz]
    return len({(w.profil, w.karta) for w in otwarcia if w.karta}) + sum(not w.karta for w in otwarcia)


def _ruszyla_z_logowaniem(dostawca: str) -> bool:
    """Czy działa przeglądarka uruchomiona od razu z tym logowaniem (widać je w jej poleceniu)."""
    kod = "Get-CimInstance Win32_Process | ForEach-Object { if ($_.Name -in ($env:PROBA_CO -split ',')) { $_.CommandLine } }"
    w = subprocess.run(  # noqa: S603
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", kod],  # noqa: S607
        capture_output=True,
        timeout=60,
        env={**os.environ, "PROBA_CO": ",".join(PRZEGLADARKI)},
    )
    slowa = w.stdout.decode(errors="replace").replace('"', " ").split()
    return any(_to_logowanie(x, dostawca) for x in slowa if x.startswith("https://"))


def _przegladarki() -> set[str]:
    w = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace")  # noqa: S603, S607
    return {p for p in PRZEGLADARKI if f'"{p}"' in w.stdout.lower()}


def _folder_konta(dane: dict) -> Path:
    prov = {"chatgpt": "codex"}.get(dane["dostawca"], dane["dostawca"])
    return Path(os.environ["APPDATA"]) / "OpenKamil" / "dane" / "konta" / prov / dane["konto"]


def sprawdz_przegladarke(dane: dict, od: float) -> set[str]:
    """Po starcie logowania na Windowsie. Zwraca działające przeglądarki."""
    dostawca, folder = dane["dostawca"], _folder_konta(dane)
    if not folder.is_dir():
        blad(f"{dostawca}: nie ma folderu konta {folder}")
    koniec, wpisy = time.time() + 45, []
    while time.time() < koniec and not _ile_otwarc(wpisy):
        time.sleep(3)
        wpisy = _wpisy(dostawca, od)
    if _ile_otwarc(wpisy):
        time.sleep(ZAPIS_HISTORII_S)  # druga karta mogłaby dojść do historii dopiero z następnym zapisem
        wpisy = _wpisy(dostawca, od) or wpisy
    ile = _ile_otwarc(wpisy)
    if ile != 1 or sum(w.z_zewnatrz for w in wpisy) != 1:
        print(f"      {dostawca}: historia przeglądarki od początku logowania, wpisów: {len(wpisy)}")
        for w in wpisy[:30]:
            print(f"      {w}")
    profile = [p for wzor in ("User Data", "Firefox") for p in (folder / "home").rglob(wzor)]
    if profile:
        blad(f"{dostawca}: przeglądarka ruszyła z pustym profilem w folderze konta: {profile[0]}")
    if ile > 1:
        blad(f"{dostawca}: strona logowania otworzyła się {ile} razy")
    dzialaja = _przegladarki()
    if profile or ile > 1:
        return dzialaja
    if ile:
        print(f"OK  {dostawca}: strona logowania otwarta raz, w zwykłym profilu człowieka")
    else:
        z_adresem = "ruszyła z adresem logowania" if _ruszyla_z_logowaniem(dostawca) else "bez adresu logowania"
        niesprawdzone(
            f"{dostawca}: brak strony w historii; działa: {', '.join(sorted(dzialaja)) or 'nic'} ({z_adresem})"
        )
    return dzialaja


def sprawdz_anulowanie(dane: dict, przedtem: set[str]) -> None:
    if zamkniete := przedtem - _przegladarki():
        blad(f"{dane['dostawca']}: anulowanie zamknęło przeglądarkę człowieka: {', '.join(zamkniete)}")
    if zostal := _folder_konta(dane).exists():
        blad(f"{dane['dostawca']}: po anulowaniu został folder konta")
    if not zamkniete and not zostal:
        print(f"OK  {dane['dostawca']}: po anulowaniu przeglądarka działa dalej, folder konta posprzątany")


def sprawdz_logowanie(dostawca: str) -> None:
    t0 = time.time()
    dane, dzialaja = {}, set()
    try:
        kod, _, cialo = zapytanie("POST", f"/ai/{dostawca}/logowanie?przegladarka=lokalna")
        if kod != 200:
            return blad(f"{dostawca}: logowanie nie ruszyło (kod {kod}): {cialo[:300].decode(errors='replace')}")
        dane = json.loads(cialo)
        adres = urlsplit(dane["adres"])
        host = adres.hostname or ""
        if zly_host := adres.scheme != "https" or not host.endswith(LOGOWANIE[dostawca]):
            blad(f"{dostawca}: nieoczekiwana strona logowania: {host}")
        if dane.get("wymaga_kodu"):
            blad(f"{dostawca}: logowanie lokalne wymaga kodu")
        elif not zly_host:
            print(f"OK  {dostawca}: program pobrany, logowanie bez kodu na {host} ({time.time() - t0:.0f} s)")
        if NA_WINDOWS:
            dzialaja = sprawdz_przegladarke(dane, t0)
    finally:
        zapytanie("DELETE", f"/ai/{dostawca}/logowanie")
    if NA_WINDOWS:
        sprawdz_anulowanie(dane, dzialaja)


def sprawdz_logowania() -> None:
    """Wszyscy włączeni dostawcy po kolei, także po błędzie któregoś z nich."""
    for dostawca in wlaczeni():
        if dostawca in BEZ_LOGOWANIA:
            continue
        if dostawca not in LOGOWANIE:
            niesprawdzone(f"{dostawca}: próba nie zna jego strony logowania")
            continue
        try:
            sprawdz_logowanie(dostawca)
        except Exception as e:  # noqa: BLE001 (próba ma dojść do ostatniego dostawcy)
            blad(f"{dostawca}: próba przerwana: {type(e).__name__}: {e}")


def podsumuj() -> None:
    for opis in NIESPRAWDZONE:
        print(f"NIESPRAWDZONE  {opis}")
    if BLEDY:
        sys.exit("\n".join([f"Błędów: {len(BLEDY)}", *(f"BŁĄD  {b}" for b in BLEDY)]))
    print("Bez błędów, ale nie wszystko sprawdzone." if NIESPRAWDZONE else "Wszystko działa.")


if __name__ == "__main__":
    for wyjscie in (sys.stdout, sys.stderr):  # konsola Windows (cp1252) nie ma polskich liter
        wyjscie.reconfigure(encoding="utf-8")
    czekaj_na_kamila()
    if "--tylko-zdrowie" in sys.argv:
        sys.exit(0)
    sprawdz_strone()
    if zapytanie("GET", "/ai/slack")[0] != 200:
        sys.exit("BŁĄD  /ai/slack nie działa (brak pliku w paczce?)")
    print("OK  Slack w aplikacji gotowy do podłączenia")
    sprawdz_logowania()
    podsumuj()
