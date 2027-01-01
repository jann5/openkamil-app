"""Komputer Kamila: Python i powłoka w zamkniętym folderze zespołu (wykresy, przeliczenia, pliki, pakiety, internet).

Zamiast osobnego narzędzia do każdej czynności Kamil pisze krótki program albo polecenie, tak jak zrobiłby to człowiek
przy komputerze. Wszystko działa w piaskownicy macOS (sandbox-exec) z regułą „domyślnie nic”:
- czyta i zapisuje tylko folder zespołu i własny katalog tymczasowy; reszta dysku (dom, dane OpenKamil, tokeny,
  sejf haseł, profil przeglądarki) jest niedostępna, a w zmiennych środowiska nie ma żadnych kluczy;
- internet tylko przez pośrednika (`komputer_siec`): adresy publiczne, porty WWW; 127.0.0.1, sieci lokalne i adresy
  metadanych chmury są zablokowane, więc program nie dosięgnie serwera narzędzi Kamila ani przeglądarki; w aplikacji
  na komputerze właściciel może kartą zezwolić na konkretny `nazwa:port` w swojej sieci (porty Kamila i metadane
  chmury zostają zablokowane zawsze);
- program w Pythonie (kod_uruchom) uruchamia tylko ten sam Python; powłoka (powloka_uruchom) uruchamia programy
  systemowe z /bin i /usr/bin, Pythona, Node i to, co zespół zainstalował w swoim folderze, ale nie osascript, open,
  security, sudo i innych programów, które sięgają poza piaskownicę;
- każde zlecenie, pomocnik i zadanie w tle pracuje na własnej kopii folderu zespołu (`stanowiska`), więc nie kasuje,
  nie nadpisuje i nie zabiera plików innego, a zmiany wracają do folderu po końcu pracy;
- pakiety: pip instaluje do `.pakiety/python`, npm do `.pakiety/npm` w folderze zespołu;
- limity: czas (krótko na zwykłe uruchomienie, dłużej w tle), rozmiar pojedynczego pliku, miejsce na folder zespołu,
  niższy priorytet procesora.
Nic nie wychodzi na zewnątrz poza zapytaniami do internetu: pliki z `do_watku/` zostają u Kamila, a do człowieka idą te,
które wskaże (wybor_plikow.py). Do końca zlecenia zostają też w `do_watku/` przy kolejnych uruchomieniach, więc następny krok je widzi.
Pliki robocze (tmp.json, temp_dane.csv, *.tmp, *.log, ...) do wątku nie idą: leżą obok wyników w `.robocze/`
i też wracają do `do_watku/` w następnym kroku.

Długie polecenia idą w tle (`uruchom_w_tle`): Kamil kończy odpowiedź od razu, a po końcu zadania warstwa rozmowy
wznawia pracę w tym samym wątku z wynikiem i plikami.

Na serwerze z Linuksem to samo robi bubblewrap (`komputer_linux`): te same foldery, ten sam pośrednik internetu i te
same limity. Na Windowsie robi to AppContainer (`komputer_windows`), a powłoką jest PowerShell. Bez piaskownicy nie
uruchamiamy kodu po cichu nigdzie: na Linuksie narzędzia mówią wtedy, co doinstalować, a na Windowsie Kamil może poprosić
właściciela kartą o zgodę na ten jeden program (`bez_ochrony`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import signal
import subprocess  # noqa: S404 - uruchamiamy wyłącznie w piaskownicy, ze stałym argv
import sys
import sysconfig
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from openkamil import (
    arkusz_wyniki,
    bez_usypiania,
    komputer_linux,
    komputer_miejsca,
    komputer_siec,
    komputer_stan,
    komputer_windows,
    komputer_wyjscie,
    nazwy_plikow,
    node_pobrany,
    pamiec_procesow,
    projekty,
    siec_firmowa,
    stanowiska,
    straznik,
    tabele_word,
)
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.klucz_w_programie import Uslugi
if sys.platform != "win32":  # pseudoterminal: tylko tam, gdzie jest piaskownica
    import fcntl
    import pty
    import struct
    import termios

log = logging.getLogger(__name__)

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
NICE = "/usr/bin/nice"
POWLOKA = "/bin/bash"
LIMIT_S = 120
NA_ROZRUCH_S = 30  # Windows: tyle najwyżej dokładamy do czekania, zanim polecenie w ogóle się zacznie
LIMIT_W_TLE_S = 6 * 60 * 60  # długie budowy i pobieranie; czekanie na nie nie zużywa AI
MAX_KOD = 100_000
MAX_POLECENIE = 20_000
MAX_WYJSCIE = 12_000
MAX_PLIK = 200 * 1024 * 1024  # RLIMIT_FSIZE: pojedynczy plik
MAX_DO_WATKU = 20
MAX_CZEKANIA_S = 600  # tyle najdłużej Kamil czeka na program w jednym wywołaniu (limit narzędzi u dostawców: 660 s)
CISZA_W_TERMINALU_S = 5  # program w terminalu, który coś wypisał i milczy, pewnie o coś pyta
MAX_W_KOLEJCE = 10  # programów jednej osoby czekających na miejsce
PROGRAMY = "komputer_programy"  # w katalogu danych: wyjście i stan programów (poza piaskownicą)
DO_WATKU = "do_watku"
TEN_KOMPUTER = ("localhost", "127.0.0.1", "::1")
ZALACZNIKI = "zalaczniki"
PAKIETY = ".pakiety"
W_TLE = ".w_tle"
WYNIK_W_TLE = "wynik"  # .w_tle/<id>/wynik: wyjście zadania i gotowe pliki (Kamil czyta je po końcu)
WYJSCIE_W_TLE = "_wyjscie_zadania.txt"
# W folderze zespołu: pliki zleceń, które akurat pracują (w tym ich kopie robocze).
CUDZE = (ZALACZNIKI, DO_WATKU, W_TLE, stanowiska.KATALOG)
ROBOCZE = ".robocze"  # pliki robocze zlecenia: obok wyników, ale nie do wątku
# Pliki robocze: tmp.json, tmp_1.csv, temp-dane.txt, ~$raport.xlsx (blokada Office) i typowe rozszerzenia śmieci.
# Nie łapie nazw, które tylko zaczynają się podobnie (template.docx, temperatura.png).
_ROBOCZY = re.compile(r"^(?:(?:tmp|temp)(?:[\d_. -]|$)|~\$)|\.(?:tmp|temp|log|pyc|pyo|bak|swp|part|crdownload)$", re.I)
TRZYMAJ_W_TLE_S = 7 * 24 * 3600  # katalogi skończonych zadań w tle sprzątamy po tygodniu
BIBLIOTEKI = "pandas, numpy, matplotlib, openpyxl, python-docx (docx), python-pptx (pptx), reportlab, pypdf"
CERTYFIKATY = "/private/etc/ssl/cert.pem"
# Programy systemowe, które sięgają poza piaskownicę (skrypty aplikacji, otwieranie okien, pęk kluczy, uprawnienia,
# usługi systemu, schowek, zrzuty ekranu, inne konta). Piaskownica i tak zabrania im większości rzeczy; to druga zapora.
ZAKAZANE = (
    "/usr/bin/osascript",
    "/usr/bin/osacompile",
    "/usr/bin/open",
    "/usr/bin/security",
    "/usr/bin/sudo",
    "/usr/bin/su",
    "/usr/bin/login",
    "/bin/launchctl",
    "/usr/bin/automator",
    "/usr/bin/shortcuts",
    "/usr/bin/defaults",
    "/usr/bin/pbcopy",
    "/usr/bin/pbpaste",
    "/usr/sbin/screencapture",
    "/usr/bin/sandbox-exec",
    "/usr/bin/ssh",
    "/usr/bin/scp",
    "/usr/bin/sftp",
    "/usr/bin/tccutil",
    "/usr/bin/dscl",
    "/usr/bin/codesign",
    "/usr/bin/xattr",
    "/usr/sbin/networksetup",
    "/usr/sbin/systemsetup",
)


class BrakPiaskownicy(BladPamieci, RuntimeError):
    """Nie ma czym zamknąć programu, więc go nie uruchamiamy. Tekst mówi, co z tym zrobić."""


def _brak() -> str:
    """Pusty tekst: piaskownica działa. Inaczej powód i następny krok."""
    if pamiec_procesow.LINUX:
        _, odczyt, programy = _interpreter()
        return komputer_linux.brak(odczyt, programy)
    if komputer_windows.WINDOWS:
        polecenie, odczyt, programy = _interpreter()
        return komputer_windows.brak(odczyt, programy, polecenie, ustawienia().katalog_danych)
    if sys.platform == "darwin" and os.access(SANDBOX_EXEC, os.X_OK):
        return ""
    return "piaskownica niedostępna na tym systemie"


def _wymagaj_piaskownicy() -> None:
    if not dostepny():
        raise BrakPiaskownicy(_brak() or "piaskownica niedostępna na tym systemie")


def _wymagaj(bez_ochrony: bool) -> None:
    if not bez_ochrony:
        _wymagaj_piaskownicy()
    elif not komputer_windows.WINDOWS:
        raise BrakPiaskownicy("program bez piaskownicy, za zgodą na karcie, ruszy tylko na Windowsie")


def dostepny() -> bool:
    return not _brak()


def wlaczone() -> bool:
    return bool(getattr(ustawienia(), "komputer", True)) and dostepny()


def widoczne() -> bool:
    """Warunek narzędzi do uruchamiania programów. Na serwerze i na Windowsie bez piaskownicy zostają na liście i mówią,
    co dalej: znikając po cichu, zostawiłyby Kamila bez odpowiedzi, czemu nie policzy."""
    bez_proby = pamiec_procesow.LINUX or komputer_windows.WINDOWS
    return bool(getattr(ustawienia(), "komputer", True)) and (bez_proby or dostepny())


def z_folderem() -> bool:
    """Czy Kamil ma tu swój folder z plikami. Na Windowsie bez piaskownicy też: pliki robi program za zgodą na karcie."""
    return wlaczone() or (komputer_windows.WINDOWS and widoczne())


def internet() -> bool:
    return bool(getattr(ustawienia(), "komputer_internet", True))


def limit_miejsca() -> int:
    return max(64, int(getattr(ustawienia(), "komputer_miejsce_mb", 2048))) * 1024 * 1024


def limit_pamieci() -> int:
    """Najwięcej pamięci na jeden program z potomkami. Bez limitu jeden program zawiesiłby Maca właściciela."""
    mb = int(getattr(ustawienia(), "komputer_pamiec_mb", 0))
    return max(256, mb) * 1024 * 1024 if mb > 0 else pamiec_procesow.limit_automatyczny()


# --- sieć lokalna i inne porty za zgodą właściciela -------------------------------------------------------------------
# Zgody leżą w katalogu danych poza folderem zespołu, więc program z piaskownicy ich nie dopisze. Działają tylko
# w aplikacji na komputerze właściciela (tam „sieć lokalna” to jego sieć, nie sieć naszego serwera).
ZGODY_SIECI = "komputer_siec.json"
MAX_ADRESOW = 50
PORT_BAZY = 5432  # Postgres, gdy adres bazy nie mówi inaczej
_zgody_blokada = threading.Lock()
_chronione: set[int] = set()


def chron_port(adres: str | None) -> None:
    """Port, na którym słucha sam Kamil (serwer, most przeglądarki): programowi z piaskownicy nie da go żadna zgoda."""
    try:
        port = urlsplit(adres or "").port
    except ValueError:
        return
    if port:
        _chronione.add(port)


def _porty_bazy() -> set[int]:
    """Port bazy Kamila, gdy działa ona na tym komputerze (SQLite to plik, więc nie ma portu)."""
    try:
        u = make_url(ustawienia().url_bazy)
    except (ArgumentError, ValueError):
        return set()
    if u.get_backend_name() == "sqlite":
        return set()

    def z_adresu(nazwa: str) -> list[str]:  # adres i port mogą też stać po „?”, nawet kilka po przecinku
        w = u.query.get(nazwa, ())
        return [x.strip() for kawalek in ((w,) if isinstance(w, str) else w) for x in kawalek.split(",")]

    hosty = [h for h in (u.host, *z_adresu("host"), *z_adresu("hostaddr")) if h]
    # Bez adresu albo z folderem gniazda baza też jest tutaj, a zwykle słucha i na porcie.
    if hosty and not any(
        h.startswith("/") or h.lower().rstrip(".") == "localhost" or komputer_siec.lokalny(h.strip("[]")) for h in hosty
    ):
        return set()
    return {int(x) for x in (str(u.port or ""), *z_adresu("port")) if x.isdigit()} or {PORT_BAZY}


def chronione() -> frozenset[int]:
    """Porty Kamila na tym komputerze: serwer narzędzi, baza, most przeglądarki i DevTools jego okna przeglądarki."""
    chron_port(ustawienia().przegladarka_most)
    porty = _chronione | _porty_bazy()
    # Porty DevTools okien przeglądarek Kamila (losowe, każde okno zapisuje swój w swoim profilu).
    for plik in ustawienia().katalog_danych.glob("przegladarka-profil*/DevToolsActivePort"):
        try:
            porty.add(int(plik.read_text().split()[0]))
        except (OSError, ValueError, IndexError):
            pass
    return frozenset(porty)


def siec_lokalna() -> bool:
    """Czy zgody na sieć lokalną mają tu sens: Kamil pracuje na komputerze właściciela, nie na naszym serwerze."""
    return ustawienia().tryb_dostawcow == "client_runtime"


def siec_lokalna_wlaczona() -> bool:
    """Warunek narzędzi zgód na sieć: komputer Kamila działa i to aplikacja na komputerze właściciela."""
    return wlaczone() and siec_lokalna()


def _zgody_sieci() -> dict[str, list[str]]:
    try:
        d = json.loads((ustawienia().katalog_danych / ZGODY_SIECI).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): [str(x) for x in v] for k, v in d.items() if isinstance(v, list)} if isinstance(d, dict) else {}


def _zapisz_zgody(d: dict[str, list[str]]) -> None:
    plik = ustawienia().katalog_danych / ZGODY_SIECI
    plik.parent.mkdir(parents=True, exist_ok=True)
    tmp = plik.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(plik)


def folder_zespolu(praca: Path) -> Path | None:
    """Folder zespołu dla folderu rozmowy prywatnej albo zamkniętej; None: `praca` sama jest folderem zespołu."""
    zespol, kropka, _ = praca.name.partition(".")
    return praca.parent / zespol if kropka and zespol else None


def _zespol_folderu(praca: Path) -> str:
    return (folder_zespolu(praca) or praca).name


def adresy(praca: Path) -> list[str]:
    """Adresy `nazwa:port`, na które właściciel zgodził się dla tego folderu. Zgoda dana całemu zespołowi działa też
    w rozmowach prywatnych i zamkniętych, a zgoda z takiej rozmowy zostaje w niej."""
    if not siec_lokalna():
        return []
    with _zgody_blokada:  # programy pytają tu co chwilę, a Windows nie podmieni pliku, który ktoś właśnie czyta
        d = _zgody_sieci()
    return list(dict.fromkeys([*d.get(_zespol_folderu(praca), []), *d.get(praca.name, [])]))


def dodaj_adres(praca: Path, adres: str) -> str:
    """Zapisuje zgodę na `nazwa:port`, całe urządzenie `nazwa:*` albo publiczny adres; zwraca zapisaną postać."""
    k = komputer_siec.klucz_zgody(adres)
    with _zgody_blokada:
        d = _zgody_sieci()
        lista = d.setdefault(praca.name, [])
        if k not in lista:
            publiczne = [x for x in lista if x.startswith(komputer_siec.PUBLICZNY)]
            if len(lista) >= MAX_ADRESOW and publiczne:  # te powstają bez pytania, więc najstarszy ustępuje miejsca
                lista.remove(publiczne[0])
            if len(lista) >= MAX_ADRESOW:
                raise ValueError(f"jest już {MAX_ADRESOW} dozwolonych adresów; najpierw cofnij niepotrzebne")
            lista.append(k)
            _zapisz_zgody(d)
    return k


def cofnij_adres(praca: Path, adres: str) -> bool:
    """Cofa zgodę wszędzie w zespole: dla całego zespołu i w rozmowach prywatnych, żeby „cofnij” znaczyło koniec."""
    k = komputer_siec.klucz_zgody(adres)
    with _zgody_blokada:
        d = _zgody_sieci()
        zespol = _zespol_folderu(praca)
        mialy = [f for f, lista in d.items() if f.partition(".")[0] == zespol and k in lista]
        for f in mialy:
            d[f].remove(k)
        if not mialy:
            return False
        _zapisz_zgody(d)
    return True


def _nazwa_folderu(t: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", t).strip("-") or "wlasne"


def katalog(zespol: str | None, czyje: str | None = None) -> Path:
    """Folder zespołu (trwały między zleceniami): tu Kamil trzyma swoje skrypty, dane robocze i pakiety.

    `czyje`: rozmowa prywatna albo zamknięta (osoba lub rozmowa). Ma własny folder `<zespół>.<skrót>`, żeby jej pliki
    nie leżały tam, gdzie pracuje cały zespół; pliki i pakiety zespołu tylko z niego czyta."""
    nazwa = _nazwa_folderu(zespol or "wlasne")
    if czyje and zespol:
        nazwa += "." + hashlib.sha256(czyje.encode()).hexdigest()[:16]
    k = ustawienia().katalog_danych / "komputer" / nazwa
    k.mkdir(parents=True, exist_ok=True)
    return k


def _q(p: str | Path) -> str:
    return '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _interpreter() -> tuple[list[str], list[Path], list[Path]]:
    """Polecenie uruchomienia skryptu, katalogi do odczytu (Python i biblioteki) i pliki wolne do uruchomienia."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        # Spakowana aplikacja (PyInstaller): ten sam program uruchamia skrypt (podpolecenie „skrypt”).
        korzen = Path(getattr(sys, "_MEIPASS", exe.parent))
        return [str(exe), "skrypt"], [exe.parent.resolve(), korzen.resolve()], [exe, exe.resolve()]
    korzenie = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), Path(sys.exec_prefix).resolve()}
    korzenie |= _sciezki_pythona()
    # Windows: bez trybu UTF-8 zwykłe open() pisze w stronie kodowej systemu; zmiennych Pythona -I nie czyta
    if komputer_windows.WINDOWS:
        prosto = Path(komputer_windows.python_wprost())
        return [str(prosto), "-I", "-B", "-X", "utf8"], sorted(korzenie), [exe, prosto]
    return [str(exe), "-I", "-B"], sorted(korzenie), [exe, exe.resolve(), *_drugi_program_pythona()]


def _drugi_program_pythona() -> list[Path]:
    """Python zbudowany jako framework (python.org, Homebrew, Apple): `bin/python3` tylko przekazuje pracę programowi z
    Python.app obok, w tym samym procesie. Bez zgody na ten jeden plik piaskownica zatrzymuje go z niejasnym
    „posix_spawn: … Undefined error: 0”."""
    if not sysconfig.get_config_var("PYTHONFRAMEWORK"):
        return []
    drugi = (Path(sys.base_prefix) / "Resources/Python.app/Contents/MacOS/Python").resolve()
    return [drugi] if drugi.is_file() else []


def _sciezki_pythona() -> set[Path]:
    """Katalogi z sys.path serwera (np. pakiet zainstalowany do edycji): pip przegląda je wszystkie, więc bez prawa
    odczytu kończy się błędem uprawnień. Pomijamy dom i katalogi nad nim, wszystko, co dotyka danych OpenKamil,
    bieżący katalog i korzenie projektów (z .git albo .env), bo tam leżą ustawienia i klucze."""
    dom = Path.home().resolve()
    cwd = Path.cwd().resolve()
    dane = ustawienia().katalog_danych.resolve()
    wynik: set[Path] = set()
    for s in sys.path:
        if not s:
            continue
        p = Path(s).resolve()
        if not p.is_dir() or p == cwd or dom.is_relative_to(p) or dane.is_relative_to(p) or p.is_relative_to(dane):
            continue
        if (p / ".git").exists() or (p / ".env").exists():
            continue
        wynik.add(p)
    return wynik


def _pip() -> Path | None:
    """Pip z pakietu wbudowanego w Pythona (ensurepip): działa wprost z pliku .whl, bez instalowania."""
    try:
        import ensurepip
    except ImportError:
        return None
    kola = sorted((Path(ensurepip.__file__).parent / "_bundled").glob("pip-*.whl"))
    return kola[-1] if kola else None


@dataclass(frozen=True)
class Node:
    node: Path
    npm: Path | None  # npm-cli.js
    npx: Path | None
    katalogi: tuple[Path, ...]  # do odczytu w piaskownicy


@lru_cache(maxsize=8)
def _rusza_w_piaskownicy(node: str, _zmieniony: int, katalogi: tuple[Path, ...]) -> bool:
    """Czy Node startuje, gdy widzi tylko swoje katalogi. Node z Homebrew bierze biblioteki spoza nich i pada od razu
    (kod 134), więc wtedy potrzebny jest własny."""
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t).resolve()
        argv = [SANDBOX_EXEC, "-p", profil(tmp, tmp, list(katalogi), [Path(node)]), node, "--version"]
        try:
            return subprocess.run(argv, cwd=tmp, capture_output=True, timeout=10, check=False).returncode == 0  # noqa: S603
        except (OSError, subprocess.SubprocessError):
            return False


def _node() -> Node | None:
    """Node i npm z tego komputera, gdy są kompletne, dość nowe i ruszają w piaskownicy; inaczej None i Node pobrany
    przez OpenKamil (node_pobrany). Do piaskownicy wpuszczamy tylko ich własne katalogi."""
    sciezka = os.pathsep.join(
        [os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin")]
    )
    znaleziony = shutil.which("node", path=sciezka)
    if not znaleziony:
        return None
    node = Path(znaleziony).resolve()
    katalogi = {node.parent if komputer_windows.WINDOWS else node.parent.parent}  # tam node nie ma podkatalogu bin
    npm = npx = None
    if (n := shutil.which("npm", path=sciezka)) is not None:
        cli = Path(n).resolve()
        if komputer_windows.WINDOWS:  # npm.cmd leży obok katalogu z samym programem
            cli = cli.parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if cli.name == "npm-cli.js" and (cli.parent / "npx-cli.js").is_file():
            npm, npx = cli, cli.parent / "npx-cli.js"
            katalogi.add(cli.parent.parent)
    dom = Path.home().resolve()
    if any(dom.is_relative_to(k) for k in katalogi):
        return None  # katalog obejmujący dom (np. node w ~/bin): nie otwieramy go piaskownicy
    if npm is None or not node_pobrany.dosc_nowy(node):
        return None
    w_katalogach = tuple(sorted(katalogi))
    if sys.platform == "darwin" and not _rusza_w_piaskownicy(str(node), node.stat().st_mtime_ns, w_katalogach):
        return None
    return Node(node, npm, npx, w_katalogach)


@dataclass(frozen=True)
class NarzedziaApple:
    programista: Path  # to, co wskazuje xcode-select: stąd /usr/bin/git, make, clang i podobne biorą właściwy program
    katalog: Path  # do odczytu i uruchamiania w piaskownicy; przy Xcode cała aplikacja, bo ma biblioteki obok


def _narzedzia_apple() -> NarzedziaApple | None:
    """Narzędzia programisty Apple z tego komputera (gdy są). Bez pamiętania: człowiek może je doinstalować w każdej
    chwili."""
    if sys.platform != "darwin":
        return None
    try:
        p = subprocess.run(  # noqa: S603
            ["/usr/bin/xcode-select", "-p"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0 or not p.stdout.strip():
        return None
    programista = Path(p.stdout.strip()).resolve()
    katalog = next((k for k in programista.parents if k.suffix == ".app"), programista)
    if not (programista / "usr").is_dir() or Path.home().resolve().is_relative_to(katalog):
        return None  # wskazanie na katalog z domem: nie otwieramy go piaskownicy
    return NarzedziaApple(programista, katalog)


_BRAK_NARZEDZI_APPLE = re.compile(r"^(?:xcode-select|xcrun): ", re.M)


def profil(
    praca: Path,
    tmp: Path,
    odczyt: list[Path],
    programy: list[Path],
    *,
    port: int | None = None,
    powloka: bool = False,
    zespol: Path | None = None,
    apple: NarzedziaApple | None = None,
    widok: Path | None = None,
    nasluch: tuple[int, ...] = (),
    terminal: str | None = None,
) -> str:
    """Reguły piaskownicy: domyślnie wszystko zabronione. `port`: jedyny dozwolony adres sieci (pośrednik na
    127.0.0.1); `nasluch`: porty, na których wolno słuchać serwerowi z projektu (projekty/serwer.py); `powloka`: wolno
    uruchamiać programy systemowe (bez listy ZAKAZANE) i programy z folderu zespołu;
    `zespol`: folder zespołu tylko do odczytu, gdy `praca` to folder rozmowy prywatnej albo zamkniętej. Bez plików
    ostatniego zlecenia zespołu (`CUDZE`): to załączniki i wyniki z innego wątku. `widok`: kopia robocza w `praca`;
    program zapisuje tylko w niej i w pakietach, a cudzych kopii i plików zleceń w ogóle nie czyta. Semafory tylko
    z nazwą, którą nadaje im Python: bez nich nie działa multiprocessing (np. Pool, a na nim Flask w trybie debug)."""
    czytane = " ".join(f"(subpath {_q(p)})" for p in [*odczyt, *([zespol] if zespol else [])])
    exe = " ".join(f"(literal {_q(p)})" for p in programy)
    if powloka:
        wykonanie = (
            f'(allow process-exec (subpath "/bin") (subpath "/usr/bin") (subpath "/usr/libexec") '
            f"(subpath {_q(praca)}) (subpath {_q(tmp)}) {f'(subpath {_q(zespol)})' if zespol else ''} {exe})\n"
            f"(deny process-exec {' '.join(f'(literal {_q(p)})' for p in ZAKAZANE)})\n"
            '(allow file-read* (subpath "/bin") (subpath "/usr/bin") (subpath "/usr/libexec") (subpath "/dev/fd"))\n'
            '(allow file-write* (subpath "/dev/fd"))\n'
            # Usługa oceny zaufania macOS: bez niej curl odrzuca certyfikaty, których łańcuch kończy się w pęku
            # kluczy systemu (np. część stron rządowych), z błędem „self signed certificate in certificate chain”.
            '(allow mach-lookup (global-name "com.apple.TrustEvaluationAgent"))\n'
        )
        if apple is not None:
            wykonanie += (
                f"(allow process-exec file-read* (subpath {_q(apple.katalog)}))\n"
                # Przy Xcode programy czytają stąd, czy człowiek przyjął licencję.
                '(allow file-read* (literal "/Library/Preferences/com.apple.dt.Xcode.plist"))\n'
            )
    else:
        wykonanie = f"(allow process-exec {exe})\n"
    siec = f'(allow network-outbound (remote tcp "localhost:{int(port)}"))\n' if port else ""
    for n in nasluch:
        siec += (
            f'(allow network-bind (local tcp "localhost:{int(n)}"))\n'
            f'(allow network-inbound (local tcp "localhost:{int(n)}"))\n'
            f'(allow network-outbound (remote tcp "localhost:{int(n)}"))\n'
        )
    if terminal:  # tylko ten jeden pseudoterminal, który założył Kamil dla tego programu
        urzadzenia = f'(literal {_q(terminal)}) (literal "/dev/tty")'
        siec += f"(allow file-read* file-write* file-ioctl {urzadzenia})\n"
    cudze = f"(deny file-read* {' '.join(f'(subpath {_q(zespol / c)})' for c in CUDZE)})\n" if zespol else ""
    osobno = ""
    if widok:
        zakryte = " ".join(f"(subpath {_q(praca / c)})" for c in CUDZE)
        osobno = (
            f"(deny file-write* (subpath {_q(praca)}))\n(deny file-read* {zakryte})\n"
            f"(allow file-read* file-write* (subpath {_q(widok)}))\n"
            f"(allow file-write* (subpath {_q(praca / PAKIETY)}))\n"
        )
    return f"""(version 1)
(deny default)
(allow process-fork)
{wykonanie}(allow signal (target same-sandbox))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* (literal "/") (subpath "/System") (subpath "/usr/lib") (subpath "/usr/share")
  (subpath "/private/var/db/dyld") (subpath "/System/Volumes/Preboot/Cryptexes") (subpath "/private/var/db/timezone")
  (literal "/private/etc/localtime") (literal "/private/etc/apache2/mime.types") (subpath "/private/etc/ssl")
  (literal "/dev/urandom") (literal "/dev/random") (literal "/dev/null") (literal "/dev/zero"))
(allow file-read* {czytane})
{cudze}(allow file-read* file-write* (subpath {_q(praca)}) (subpath {_q(tmp)}))
{osobno}(allow file-write* (literal "/dev/null"))
(allow file-ioctl (literal "/dev/null"))
(allow ipc-posix-sem (ipc-posix-name-regex #"^/mp-"))
{siec}"""


@dataclass
class Wynik:
    kod_wyjscia: int | None
    wyjscie: str
    czas_s: float
    pliki: list[Path] = field(default_factory=list)  # gotowe pliki z do_watku/ (już przeniesione)
    robocze: list[str] = field(default_factory=list)  # pliki robocze z do_watku/, które nie idą do wątku
    wycofane: list[str] = field(default_factory=list)  # gotowe pliki z wcześniejszych kroków, które program usunął
    uwagi: list[str] = field(default_factory=list)  # co poprawić w gotowych plikach (np. formuły z błędem)
    przekroczony_czas: bool = False
    przekroczone_miejsce: bool = False
    przekroczona_pamiec: int = 0  # ile bajtów miał program, gdy go przerwaliśmy; 0: zmieścił się
    zamkniety_przez_system: bool = False  # Linux: pamięć kontenera się skończyła, zanim program przekroczył swój limit
    limit_s: int = 0
    hosty: list[str] = field(default_factory=list)  # adresy w internecie, z którymi program się łączył
    odmowy: list[str] = field(default_factory=list)  # połączenia, których pośrednik nie przepuścił
    trwa: str = ""  # id programu, który nie skończył w czasie czekania i działa dalej w tle
    nie_ruszylo: bool = False  # Windows: `trwa`, ale samo polecenie jeszcze się nie zaczęło, więc nie ma wyjścia
    folder: str = ""  # folder, w którym skończyło polecenie, gdy inny niż folder pracy
    calosc: str = ""  # nazwa pliku roboczego z całym długim wynikiem
    bez_ochrony: bool = False  # ruszył poza piaskownicą, za zgodą na karcie (Windows)


# Start programu w piaskownicy: limity (miękki = twardy, więc program ich nie podniesie), folder pracy w sys.path
# i dopiero potem kod modelu. Spis typów plików (mimetypes, czytają go openpyxl i python-pptx przy imporcie) bierze
# tylko pliki, które piaskownica pozwala otworzyć: inaczej sam import biblioteki kończy się błędem uprawnień.
# Pakiety zainstalowane przez zespół są na końcu ścieżki: wbudowane biblioteki mają pierwszeństwo.
START = """import mimetypes, os, resource, runpy, sys
resource.setrlimit(resource.RLIMIT_CPU, ({cpu}, {cpu}))
resource.setrlimit(resource.RLIMIT_FSIZE, ({plik}, {plik}))
def _czytelny(p):
    try:
        open(p, "rb").close()
        return True
    except OSError:
        return False
mimetypes.knownfiles[:] = [p for p in mimetypes.knownfiles if os.path.isfile(p) and _czytelny(p)]
sys.path.insert(0, os.getcwd())
sys.path.extend({pakiety!r})
sys.argv = ["skrypt.py"]
runpy.run_path({skrypt!r}, run_name="__main__")
"""


def _przytnij(t: str, pominiete: int = 0) -> str:
    if len(t) <= MAX_WYJSCIE and not pominiete:
        return t
    pol = MAX_WYJSCIE // 2
    return f"{t[:pol]}\n… (pominięto {len(t) - 2 * pol + pominiete} znaków) …\n{t[-pol:]}"


_Wyjscie = komputer_wyjscie.Wyjscie
_STERUJACE = re.compile(  # kolory, ruchy kursora i inne sterowanie terminalem
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]|[\x00-\x08\x0b\x0c\x0e-\x1a]"
)


class _Terminal:
    """Strona Kamila pseudoterminala jako strumień dla `Wyjscie`."""

    def __init__(self, fd: int) -> None:
        self.fd = fd

    def read1(self, ile: int) -> bytes:
        return os.read(self.fd, ile)

    def ostatnie(self, znakow: int) -> str:
        """Koniec wyjścia programu, który jeszcze działa (dziennik serwera z projektu)."""
        return (self.poczatek + self.koniec if not self.pominiete else self.koniec).decode("utf-8", "replace")[-znakow:]


def _dowiazanie(p: Path) -> bool:
    """Dowiązanie, także to katalogowe z Windowsa (junction)."""
    return p.is_symlink() or p.is_junction()


def _podmieniony(k: Path) -> bool:
    """Czy program podstawił dowiązanie zamiast tego katalogu albo któregoś nad nim. Kamil działa poza piaskownicą, więc
    idąc za nim, zabrałby pliki człowieka z miejsca, do którego program sam nie ma dostępu."""
    return k.resolve() != k


def _wlasny_katalog(praca: Path, k: Path) -> Path:
    """Zakłada katalog w folderze zespołu. Dowiązanie, które po drodze zostawił program, usuwa, zamiast iść za nim."""
    p = praca
    for nazwa in k.relative_to(praca).parts:
        p /= nazwa
        if _dowiazanie(p) or (p.exists() and not p.is_dir()):
            p.unlink()
        p.mkdir(exist_ok=True)
    return k


def _rozmiar(*katalogi: Path, pomin: str = "") -> int:
    """Zajęte miejsce (bloki na dysku) bez podążania za dowiązaniami. `pomin`: nazwa katalogów, których nie liczymy
    (klony plików w kopiach roboczych udają pełne kopie)."""
    suma = 0
    stos = [k for k in katalogi if k.exists()]
    while stos:
        try:
            with os.scandir(stos.pop()) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    suma += getattr(st, "st_blocks", 0) * 512 or st.st_size
                    if e.is_dir(follow_symlinks=False) and e.name != pomin and not e.is_junction():
                        stos.append(Path(e.path))
        except OSError:
            continue
    return suma


def _shim(bin_: Path, nazwa: str, tresc: str) -> None:
    p = bin_ / nazwa
    p.write_text(f"#!/bin/sh\n{tresc}\n", encoding="utf-8")
    p.chmod(0o755)


def _shimy(tmp: Path, praca: Path, pip: Path | None, node: Node | None, znacznik: str = "") -> Path:
    """Polecenia python, pip, node, npm w katalogu tymczasowym (pierwsze w PATH): wskazują na programy, które
    piaskownica pozwala uruchomić, i instalują pakiety do folderu zespołu."""
    bin_ = tmp / "bin"
    if komputer_windows.WINDOWS:
        komputer_windows.shimy(bin_, _polecenia(pip, node))
        return bin_
    bin_.mkdir()
    exe = Path(sys.executable)
    python = f'"{exe}" python' if getattr(sys, "frozen", False) else f'"{exe}"'
    for n in ("python", "python3"):
        _shim(bin_, n, f'exec {python} "$@"')
    if pip is not None:
        for n in ("pip", "pip3"):
            _shim(bin_, n, f'exec {python} -m pip "$@"')
    else:
        for n in ("pip", "pip3"):
            _shim(bin_, n, 'echo "pip nie jest dostępny w tej instalacji OpenKamil." >&2; exit 1')
    if node is not None:
        _shim(bin_, "node", f'exec "{node.node}" "$@"')
        if node.npm is not None and node.npx is not None:
            _shim(bin_, "npm", f'exec "{node.node}" "{node.npm}" "$@"')
            _shim(bin_, "npx", f'exec "{node.node}" "{node.npx}" "$@"')
    elif znacznik:
        for n, argumenty in (("node", ""), *((x, f'"{node_pobrany.npm(x)}" ') for x in ("npm", "npx"))):
            _shim(bin_, n, node_pobrany.polecenie(argumenty, tmp, znacznik))
    return bin_


def _polecenia(pip: Path | None, node: Node | None) -> dict[str, tuple[str, list[str]]]:
    """To samo na Windowsie: nazwa polecenia -> program i jego stałe argumenty."""
    python = [sys.executable, "python"] if getattr(sys, "frozen", False) else [komputer_windows.python_wprost()]
    n = [str(x) if x else None for x in ((node.node, node.npm, node.npx) if node else (None,) * 3)]
    return komputer_windows.polecenia(python, pip is not None, *n)


def _pakiety(praca: Path) -> list[Path]:
    """Skąd program bierze zainstalowane pakiety: własny folder, potem folder zespołu."""
    return [k / PAKIETY for k in (praca, folder_zespolu(praca)) if k is not None]


def _certyfikaty(tmp: Path) -> dict[str, str]:
    """Certyfikaty dla programów z piaskownicy. Gdy firma podała Kamilowi własny, dokładamy go do systemowych: pośrednik,
    który zagląda w ruch, podpisuje nim strony."""
    if komputer_windows.WINDOWS:
        return _certyfikaty_windows(tmp)
    systemowe = komputer_linux.CERTYFIKATY if pamiec_procesow.LINUX else CERTYFIKATY
    if not os.path.isfile(systemowe):
        return {}
    plik, nazwy = systemowe, ["SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS"]
    if firmowe := siec_firmowa.certyfikaty_firmy():
        razem = tmp / "certyfikaty.pem"
        razem.write_text(Path(systemowe).read_text("latin-1") + "\n" + firmowe, "latin-1")
        plik, nazwy = str(razem), [*nazwy, "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "PIP_CERT"]
    return dict.fromkeys(nazwy, plik)


def _certyfikaty_windows(tmp: Path) -> dict[str, str]:
    """Python i curl biorą certyfikaty z Windowsa. Własny certyfikat firmy dostają programy, które mają swoją listę."""
    firmowe = siec_firmowa.certyfikaty_firmy()
    if not firmowe:
        return {}
    razem = tmp / "certyfikaty.pem"
    try:
        import certifi

        publiczne = Path(certifi.where()).read_text("latin-1")
    except (ImportError, OSError):
        razem.write_text(firmowe, "latin-1")
        return {"NODE_EXTRA_CA_CERTS": str(razem)}
    razem.write_text(publiczne + "\n" + firmowe, "latin-1")
    return dict.fromkeys(("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "PIP_CERT"), str(razem))


def _moduly(praca: Path) -> list[str]:
    """Czysty folder programu bez piaskownicy: gdzie leżą zatwierdzone moduły Pythona."""
    pomijane = {PAKIETY, "node_modules", *CUDZE}
    moduly = [p.relative_to(praca) for p in praca.rglob("*.py")]
    return [
        str(praca),
        *sorted({str(praca / m.parent) for m in moduly if len(m.parts) > 1 and m.parts[0] not in pomijane}),
    ]


def _wprost(nasluch: tuple[int, ...], zgody: list[str]) -> list[str]:
    """Nazwy tego komputera, z którymi program łączy się sam, a nie przez pośrednika.

    Serwer z projektu ma swój port i woła go bezpośrednio. Zwykły program na Macu nie może niczego nasłuchiwać, więc
    bezpośrednie połączenie i tak by nie wyszło: pośrednik przepuści adres, na który właściciel się zgodził, a przy innym
    powie, że trzeba o zgodę poprosić. Na innych systemach program widzi własny serwer, więc przez pośrednika idą tylko
    nazwy ze zgody."""
    if nasluch:
        return list(TEN_KOMPUTER)
    if sys.platform == "darwin":
        return []
    ze_zgody = {z.rpartition(":")[0].strip("[]") for z in zgody}
    return [n for n in TEN_KOMPUTER if n not in ze_zgody]


def _srodowisko(
    praca: Path,
    tmp: Path,
    do_watku: Path,
    znacznik: str,
    port: int | None,
    pip: Path | None,
    dom: Path | None = None,
    bez_ochrony: bool = False,
    wprost: list[str] | None = None,
) -> dict:
    """Zmienne środowiska programu: tylko to, czego potrzebuje praca. Bez kluczy, tokenów i ścieżek spoza piaskownicy."""
    pakiety = praca / PAKIETY
    jezyk = "C.UTF-8" if pamiec_procesow.LINUX else "pl_PL.UTF-8"  # obraz serwera nie ma polskich ustawień regionalnych
    python = os.pathsep.join([*(str(k / "python") for k in _pakiety(praca)), *([str(pip)] if pip else [])])
    programy = [str(k / x / "bin") for k in _pakiety(praca) for x in ("python", "npm")]
    env = {
        "HOME": str(dom or praca),
        "TMPDIR": str(tmp),
        "MPLCONFIGDIR": str(tmp / "mpl"),
        "MPLBACKEND": "Agg",
        "PATH": os.pathsep.join([str(tmp / "bin"), *programy, "/usr/bin", "/bin"]),
        "LANG": jezyk,
        "LC_ALL": jezyk,
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONPATH": python,
        "KAMIL_PYTHONPATH": python,
        "DO_WATKU": str(do_watku),
        "KAMIL_ZNACZNIK": znacznik,
        "PIP_TARGET": str(pakiety / "python"),
        "PIP_CACHE_DIR": str(tmp / "pip"),
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_INPUT": "1",
        "PIP_PROGRESS_BAR": "off",
        "PIP_ROOT_USER_ACTION": "ignore",
        "npm_config_prefix": str(pakiety / "npm"),
        "npm_config_cache": str(tmp / "npm"),
        "npm_config_update_notifier": "false",
        "npm_config_fund": "false",
        "npm_config_audit": "false",
    }
    if (zespol := folder_zespolu(praca)) is not None:
        env["FOLDER_ZESPOLU"] = str(zespol)
    env |= _certyfikaty(tmp)
    if port:
        adres = f"http://127.0.0.1:{port}"
        for k in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "http_proxy",
            "https_proxy",
            "npm_config_proxy",
            "npm_config_https_proxy",
        ):
            env[k] = adres
        env["NODE_USE_ENV_PROXY"] = "1"
        env["NO_PROXY"] = env["no_proxy"] = ",".join(TEN_KOMPUTER if wprost is None else wprost)
    if bez_ochrony:
        env["PYTHONPATH"] = env["KAMIL_PYTHONPATH"] = str(pip or "")
        env["KAMIL_NA_KONCU"] = os.pathsep.join([str(pakiety / "python"), *_moduly(praca)])
    if komputer_windows.WINDOWS:
        return komputer_windows.srodowisko(env, dom or praca, tmp, _pakiety(praca), bez_ochrony)
    return env


@contextmanager
def _sprzatanie(co: str) -> Iterator[None]:
    """Polecenie już się wykonało: błąd sprzątania idzie do dziennika i nie zastępuje wyniku, bo Kamil widząc błąd
    mógłby je powtórzyć."""
    try:
        yield
    except Exception:
        log.exception("sprzątanie po poleceniu: %s", co)


def _dobij(znacznik: str) -> None:
    """Procesy programu, które wyszły z grupy (np. setsid), znajdujemy po znaczniku w środowisku i kończymy."""
    # bubblewrap ma własną listę procesów, a Windows obiekt zadania: wszystkie kończą się razem z programem
    if pamiec_procesow.LINUX or komputer_windows.WINDOWS:
        return
    with _sprzatanie("procesy poza grupą"):
        out = subprocess.run(  # noqa: S603
            ["/bin/ps", "-axwwE", "-o", "pid=,command="],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        ).stdout
        for linia in out.splitlines():
            if f"KAMIL_ZNACZNIK={znacznik}" in linia:
                try:
                    os.kill(int(linia.split(None, 1)[0]), signal.SIGKILL)
                except (ValueError, OSError):
                    pass


@dataclass
class _Przebieg:
    """Jedno uruchomienie w piaskownicy (wspólne dla Pythona, powłoki i zadań w tle)."""

    praca: Path
    do_watku: Path
    limit_s: int
    powloka: bool
    siec: bool
    uslugi: Uslugi | None = None
    wolno_wyslac: Callable[[str], bool] | None = field(default_factory=komputer_siec.WOLNO_WYSLAC.get)
    bez_ochrony: bool = False  # tylko Windows i tylko po zgodzie człowieka na karcie
    zespol: Path | None = None  # czyje zgody na sieć, gdy `praca` to czysty folder programu bez ochrony
    znacznik: str = field(default_factory=lambda: secrets.token_hex(8))
    proc: subprocess.Popen | komputer_windows.Program | None = None
    zatrzymaj: threading.Event = field(default_factory=threading.Event)
    za_duzo_pamieci: int = 0
    # Serwer z projektu (projekty/serwer.py): porty, na których słucha, dodatkowe zmienne i chwila na zapisanie danych.
    nasluch: tuple[int, ...] = ()
    zmienne: Callable[[Path, dict[str, str]], dict[str, str]] | None = None
    na_koniec_s: float = 0.0
    wyjscie: komputer_wyjscie.Wyjscie = field(default_factory=komputer_wyjscie.Wyjscie)
    zamkniete_wczesniej: int = field(default_factory=pamiec_procesow.zamkniete_z_braku_pamieci)
    widok: Path | None = None  # kopia robocza, w której program pracuje; None: wprost w `praca`
    czekal_na_node_s: float = 0.0  # pobieranie Node nie liczy się do limitu czasu programu
    terminal: bool = False  # prawdziwy terminal: program może pytać, a Kamil odpowiada
    stan: str = ""  # klucz ciągłości (folder i zmienne między poleceniami); "": każde polecenie od zera
    zapisz_stan: bool = True  # program, który przeszedł w tło, nie nadpisuje stanu nowszych poleceń
    wejscie: int | None = None  # deskryptor terminala, gdy program działa
    tmp: Path | None = None  # Windows: tam start zostawia ślad, że doszedł do polecenia
    proces_po_s: float = 0.0

    def dom(self) -> Path:
        return self.widok or self.praca

    def tekst(self, dane: bytes) -> str:
        """Bajty z programu jako tekst bez ścieżek piaskownicy i bez sterowania terminalem."""
        t = dane.decode("utf-8", "replace")
        if komputer_windows.WINDOWS:
            t = t.replace("\r\n", "\n")
        if self.terminal:
            t = _STERUJACE.sub("", t.replace("\r\n", "\n"))
            t = "\n".join(x.rstrip("\r").rsplit("\r", 1)[-1] for x in t.split("\n"))
        for k in (self.widok, self.praca):
            if k is not None:
                t = t.replace(str(k) + os.sep, "").replace(str(k), ".")
        return t

    def napisz(self, dane: bytes) -> bool:
        if self.wejscie is None or self.proc is None or self.proc.poll() is not None:
            return False
        try:
            while dane:
                dane = dane[os.write(self.wejscie, dane) :]
        except OSError:
            return False
        return True

    def przerwij_jak_ctrl_c(self) -> bool:
        if self.proc is None or self.proc.poll() is not None or isinstance(self.proc, komputer_windows.Program):
            return False
        try:
            os.killpg(self.proc.pid, signal.SIGINT)
        except (ProcessLookupError, PermissionError):
            return False
        return True

    def _pilnuj_pamieci(self, proc: subprocess.Popen | komputer_windows.Program) -> None:
        """Osobny wątek, bo liczenie miejsca na dysku trwa czasem sekundy, a pamięć rośnie w tym czasie o gigabajty."""
        limit = limit_pamieci()
        rodzina = proc if isinstance(proc, komputer_windows.Program) else pamiec_procesow.Rodzina(proc.pid)
        try:
            while proc.poll() is None:
                zajete = rodzina.zajete()
                if pamiec_procesow.za_duzo(self.znacznik, zajete, limit):
                    self.za_duzo_pamieci = zajete
                    self._zabij()
                    _dobij(self.znacznik)
                    return
                time.sleep(0.5)
        finally:
            pamiec_procesow.koniec(self.znacznik)

    def wykonaj(self, przygotuj: Callable[[Path], list[str]]) -> Wynik:
        """`przygotuj(tmp)` zapisuje pliki startowe w katalogu tymczasowym i zwraca polecenie w piaskownicy."""
        linux, windows = pamiec_procesow.LINUX, komputer_windows.WINDOWS
        if windows:
            tmp = komputer_windows.nowy_tymczasowy(ustawienia().katalog_danych)
        else:
            gdzie = komputer_linux.katalog_tymczasowy(ustawienia().katalog_danych) if linux else None
            tmp = Path(tempfile.mkdtemp(prefix="kamil-kod-", dir=gdzie)).resolve()
        polecenie, odczyt, programy = _interpreter()
        pip, node = _pip(), _node() if self.powloka else None
        bez_node = self.powloka and node is None
        posrednik = (
            komputer_siec.Posrednik(
                # Na bieżąco: cofnięcie działa też w trakcie programu.
                dozwolone=lambda: adresy(self.zespol or self.praca),
                chronione=chronione(),
                gniazdo=linux,
                uslugi=self.uslugi,
                wolno_wyslac=self.wolno_wyslac,
            )
            if self.siec
            else None
        )
        start = time.monotonic()
        przekroczony = miejsce = False
        zamkniete: komputer_linux.Piaskownica | komputer_windows.Piaskownica | None = None
        apple: NarzedziaApple | None = None
        master = slave = None
        dom = self.dom()
        wyjscie = self.wyjscie
        try:
            if posrednik is not None:
                posrednik.__enter__()
            _shimy(tmp, self.praca, pip, node, self.znacznik if bez_node else "")
            wewnatrz = przygotuj(tmp)
            dodatkowe = list(node.katalogi) if node else []
            exe_node = [node.node] if node else []
            if bez_node:
                dodatkowe, exe_node = [node_pobrany.baza()], [node_pobrany.program()]
            czytane, uruchamiane = [*odczyt, *dodatkowe], [*programy, *exe_node]
            if self.terminal:
                master, slave = pty.openpty()
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
            zespol = folder_zespolu(self.praca)
            port = posrednik.port if posrednik else None
            argv: list[str] = []
            if windows:
                zamkniete = komputer_windows.Piaskownica(
                    dom,
                    tmp,
                    czytane,
                    uruchamiane,
                    python=polecenie,
                    zespol=zespol,
                    pomijane=CUDZE,
                    port=port,
                    powloka=self.powloka,
                    # Strażnik kończy program przy samym limicie i mówi dlaczego; ten jest na wypadek nagłego skoku.
                    pamiec=limit_pamieci() * 5 // 4,
                    bez_ochrony=self.bez_ochrony,
                    pakiety=self.praca / PAKIETY if self.widok else None,
                ).__enter__()
                if port and not self.bez_ochrony:
                    port = komputer_windows.PORT
            elif linux:
                zamkniete = komputer_linux.Piaskownica(
                    self.praca,
                    tmp,
                    czytane,
                    uruchamiane,
                    zespol=zespol,
                    pomijane=CUDZE,
                    gniazdo=posrednik.gniazdo if posrednik else None,
                    powloka=self.powloka,
                    widok=self.widok,
                    zakryte=CUDZE,
                    nasluch=self.nasluch,
                ).__enter__()
                port = komputer_linux.PORT if posrednik else None
                argv = pamiec_procesow.ustepujace(
                    [NICE, "-n", "10", *zamkniete.argv(wewnatrz)], pamiec_procesow.USTEPUJE_PROGRAM
                )
            else:
                apple = _narzedzia_apple() if self.powloka else None
                regulki = profil(
                    self.praca,
                    tmp,
                    czytane,
                    uruchamiane,
                    port=port,
                    powloka=self.powloka,
                    zespol=zespol,
                    widok=self.widok,
                    nasluch=self.nasluch,
                    apple=apple,
                    terminal=os.ttyname(slave) if slave is not None else None,
                )
                if slave is not None:
                    wewnatrz = _z_terminalem(tmp, wewnatrz)
                argv = [NICE, "-n", "10", SANDBOX_EXEC, "-p", regulki, *wewnatrz]
            wprost = _wprost(self.nasluch, adresy(self.zespol or self.praca))
            env = _srodowisko(self.praca, tmp, self.do_watku, self.znacznik, port, pip, dom, self.bez_ochrony, wprost)
            if self.zmienne is not None:
                env |= self.zmienne(tmp, env)
            if apple is not None:
                # Wprost, żeby piaskownica nie musiała czytać ustawienia systemu; pamięć podręczną xcrun trzymałby
                # w folderze, w którym nie wolno mu pisać.
                env |= {"DEVELOPER_DIR": str(apple.programista), "xcrun_nocache": "1"}
            if self.terminal:  # bez kolorów i stronicowania, które czekałoby na klawisz
                env |= {"TERM": "dumb", "PAGER": "cat", "GIT_PAGER": "cat", "MANPAGER": "cat"}
            gdzie_start = dom
            if self.stan:
                pamietany = komputer_stan.stan(self.praca, self.stan)
                env = komputer_stan.nalozony(pamietany, env, tmp, dom)
                if self.powloka:
                    gdzie_start = komputer_stan.folder(pamietany, dom)
            if windows and self.powloka:  # PowerShell wchodzi tam sam: start.ps1 powstaje przed zapamiętanym stanem
                env["KAMIL_FOLDER"] = str(gdzie_start)
            if self.uslugi is not None and port:  # po zapamiętanych zmiennych: adresy są nowe przy każdym starcie
                env |= self.uslugi.zmienne(port)
            kopia = _rozmiar(self.widok) if self.widok else 0

            def zajete(*dodatkowe: Path) -> int:
                """Folder i to, co program dopisał w swojej kopii (same klony nie zajmują miejsca)."""
                przybylo = max(0, _rozmiar(self.widok) - kopia) if self.widok else 0
                return _rozmiar(self.praca, *dodatkowe, pomin=stanowiska.KATALOG) + przybylo

            # Folder już ponad limitem: wolno sprzątać, ale nie dokładać więcej niż 16 MB.
            limit_bajtow = max(limit_miejsca(), zajete() + 16 * 1024 * 1024)
            if isinstance(zamkniete, komputer_windows.Piaskownica):
                self.tmp = tmp
                self.proc = zamkniete.start(wewnatrz, env)  # koniec Kamila kończy też jego zadanie, z całym drzewem
                self.proces_po_s = time.monotonic() - start
            else:
                self.proc = subprocess.Popen(  # noqa: S603 - stałe argv, treść modelu tylko w plikach w piaskownicy
                    argv,
                    cwd=gdzie_start,
                    env=env,
                    stdin=subprocess.DEVNULL if slave is None else slave,
                    stdout=subprocess.PIPE if slave is None else slave,
                    stderr=subprocess.STDOUT if slave is None else slave,
                    start_new_session=True,
                    pass_fds=zamkniete.fds if zamkniete else (),
                )
                straznik.pilnuj(self.proc)  # po restarcie Kamil uruchomi go od nowa, więc stary nie może liczyć obok
            if slave is not None:
                os.close(slave)
                slave, self.wejscie = None, master
            strumien = self.proc.stdout if master is None else _Terminal(master)
            czytnik = threading.Thread(target=wyjscie.czytaj, args=(strumien,), daemon=True)
            czytnik.start()
            pomiar = threading.Thread(target=self._pilnuj_pamieci, args=(self.proc,), daemon=True)
            pomiar.start()
            koniec = start + self.limit_s
            nastepny_pomiar = 0.0
            pobieranie: threading.Thread | None = None
            poprzednio = start
            while self.proc.poll() is None:
                teraz = time.monotonic()
                if pobieranie is not None and pobieranie.is_alive():
                    self.czekal_na_node_s += teraz - poprzednio
                elif bez_node and pobieranie is None and node_pobrany.prosi(tmp):
                    pobieranie = threading.Thread(target=node_pobrany.spelnij, args=(self.znacznik,), daemon=True)
                    pobieranie.start()
                poprzednio = teraz
                if teraz >= koniec + self.czekal_na_node_s:
                    przekroczony = True
                    break
                if self.zatrzymaj.is_set():
                    break
                if teraz >= nastepny_pomiar:
                    t0 = time.monotonic()
                    if zajete(tmp) > limit_bajtow:
                        miejsce = True
                        break
                    nastepny_pomiar = time.monotonic() + max(3.0, 10 * (time.monotonic() - t0))
                time.sleep(0.1)
            if self.proc.poll() is None:
                self._popros_o_koniec()
                self._zabij()
            self.proc.wait()
            pomiar.join(15)
            _dobij(self.znacznik)
            czytnik.join(5)
            rc = self.proc.returncode
            out = wyjscie.calosc()
            folder = ""
            if self.stan and self.powloka and self.zapisz_stan:
                with _sprzatanie("folder i zmienne na następne polecenie"):
                    komputer_stan.zapisz(self.praca, self.stan, tmp, dom)
                    gdzie = komputer_stan.folder(komputer_stan.stan(self.praca, self.stan), dom)
                    folder = "" if gdzie == dom else str(gdzie.relative_to(dom))
        finally:
            if self.proc is not None and self.proc.returncode is None:
                self._zabij()
                _dobij(self.znacznik)
            if self.proc is not None:
                with _sprzatanie("strażnik programów"):
                    straznik.zwolnij(self.proc)
            if zamkniete is not None:
                with _sprzatanie("piaskownica"):
                    zamkniete.__exit__()
            if posrednik is not None:
                with _sprzatanie("pośrednik sieci"):
                    posrednik.zamknij()
            if bez_node:
                with _sprzatanie("pobrany Node"):
                    node_pobrany.posprzataj(self.znacznik)
            self.wejscie = None
            for fd in (master, slave):
                if fd is not None:
                    with suppress(OSError):
                        os.close(fd)
            with _sprzatanie("folder tymczasowy"):
                komputer_windows.usun(tmp) if windows else shutil.rmtree(tmp, ignore_errors=True)
        tekst = self.tekst(out)
        if not linux and not windows and self.powloka and apple is None and _BRAK_NARZEDZI_APPLE.search(tekst):
            tekst += (
                "\nNa tym komputerze nie ma narzędzi programisty Apple (git, make, clang i podobne). Doinstalować je "
                "może tylko człowiek: w aplikacji Terminal polecenie `xcode-select --install`.\n"
            )
        return Wynik(
            rc,
            _przytnij(tekst, self.wyjscie.pominiete),
            round(time.monotonic() - start, 1),
            przekroczony_czas=przekroczony,
            przekroczone_miejsce=miejsce,
            przekroczona_pamiec=self.za_duzo_pamieci,
            zamkniety_przez_system=rc in (137, -9)
            and pamiec_procesow.zamkniete_z_braku_pamieci() > self.zamkniete_wczesniej,
            limit_s=self.limit_s,
            hosty=list(posrednik.hosty) if posrednik else [],
            odmowy=list(posrednik.odmowy) if posrednik else [],
            folder=folder,
        )

    def ruszylo(self) -> bool:
        """Czy zaczęło się już polecenie, a nie tylko przygotowania. Na Macu i Linuksie to ułamek sekundy, więc nie
        odróżniamy. Na Windowsie prawa piaskownicy i pierwszy start PowerShella po włączeniu komputera trwają nieraz
        kilkanaście sekund; tuż przed poleceniem nasz start zapisuje plik ze zmiennymi (komputer_windows._START_PS)."""
        if not komputer_windows.WINDOWS:
            return True
        if self.proc is None:
            return False
        return (
            not self.powloka or self.wyjscie.razem > 0 or (self.tmp is not None and (self.tmp / "env_przed").exists())
        )

    def rozruch(self) -> str:
        return "piaskownica jeszcze się szykuje" if self.proc is None else f"proces od {self.proces_po_s:.1f} s"

    def _popros_o_koniec(self) -> None:
        """Serwer dostaje chwilę, żeby dopisać dane i zamknąć bazę; zwykły program kończymy od razu."""
        if self.proc is None or not self.na_koniec_s or isinstance(self.proc, komputer_windows.Program):
            return
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
            koniec = time.monotonic() + self.na_koniec_s
            while time.monotonic() < koniec:  # powłoka kończy się od razu, a serwer obok niej może jeszcze pisać
                self.proc.poll()
                os.killpg(self.proc.pid, 0)
                time.sleep(0.05)
        except (ProcessLookupError, PermissionError):
            pass

    def _zabij(self) -> None:
        if self.proc is None:
            return
        if isinstance(self.proc, komputer_windows.Program):
            self.proc.zabij()
            return
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


# Krótkie programy na pierwszym planie w jednym folderze zespołu idą po kolei (pamięć i procesor komputera właściciela);
# dłuższy nie trzyma następnego, więc zajrzenie do folderu nie czeka, aż skończy. Plików pilnują osobne kopie robocze
# (`stanowiska`), nie ta blokada: ona nie obejmuje programów w tle ani dwóch kroków.
CZEKA_NA_SASIADA_S = 3
_foldery: dict[Path, threading.Lock] = {}
_pierwsze: dict[Path, _Przebieg] = {}  # folder -> program, który trzyma w nim kolejkę
_polozone: dict[Path, dict[str, tuple[int, ...]]] = {}  # folder -> załącznik -> skąd i w jakiej wersji
_foldery_blokada = threading.Lock()


def _folder(praca: Path) -> threading.Lock:
    with _foldery_blokada:
        return _foldery.setdefault(praca, threading.Lock())


@contextmanager
def _po_kolei(gdzie: Path, przebieg: _Przebieg):
    """Chwila czekania na poprzedni program, potem start obok niego."""
    zamek = _folder(gdzie)
    mam = zamek.acquire(timeout=CZEKA_NA_SASIADA_S)
    with _foldery_blokada:
        if mam:
            _pierwsze[gdzie] = przebieg
        elif (wyprzedzony := _pierwsze.get(gdzie)) is not None:
            wyprzedzony.zapisz_stan = False  # skończy później i nie nadpisze folderu ani zmiennych nowszego polecenia
    try:
        yield
    finally:
        if mam:
            with _foldery_blokada:
                _pierwsze.pop(gdzie, None)
            zamek.release()


def _przygotuj_folder(praca: Path, zalaczniki: Path | tuple[Path, ...] | None) -> None:
    """W `zalaczniki/` są pliki tego zlecenia i tylko one. Folder zespołu zostaje między zleceniami, więc bez tego
    program policzyłby stary plik o tej samej nazwie albo zobaczył załącznik z cudzej rozmowy. Plik, który program sam
    zmienił w tym zleceniu, zostaje zmieniony."""
    cel = praca / ZALACZNIKI
    if _dowiazanie(cel) or (cel.exists() and not cel.is_dir()):
        cel.unlink()
    cel.mkdir(parents=True, exist_ok=True)
    zrodla = {}
    foldery = (zalaczniki,) if isinstance(zalaczniki, Path) else zalaczniki or ()
    for k in reversed(foldery):  # przy tej samej nazwie liczy się plik z wcześniejszego folderu
        if k.is_dir():
            zrodla |= {p.name: p for p in k.iterdir() if p.is_file() and not p.is_symlink()}
    with _foldery_blokada:
        polozone = _polozone.setdefault(praca, {})
        # program w tle mógł jeszcze nie doczytać swoich załączników
        if not w_tle(praca) and len(_zywe.get(praca, ())) <= 1:
            for p in cel.iterdir():
                if p.name not in zrodla:
                    shutil.rmtree(p, ignore_errors=True) if p.is_dir() and not _dowiazanie(p) else p.unlink()
                    polozone.pop(p.name, None)
        for nazwa, p in zrodla.items():
            wersja = (*_ktory(p), *_stan(p))
            if polozone.get(nazwa) == wersja and (cel / nazwa).exists():
                continue
            nowy = cel / f".{secrets.token_hex(6)}"
            shutil.copy2(p, nowy)
            nowy.replace(cel / nazwa)  # w całości: program, który właśnie czyta starą wersję, doczyta ją do końca
            polozone[nazwa] = wersja


def _czysty_do_watku(do_watku: Path) -> None:
    if _dowiazanie(do_watku) or (do_watku.exists() and not do_watku.is_dir()):
        do_watku.unlink()
    shutil.rmtree(do_watku, ignore_errors=True)
    do_watku.mkdir(parents=True, exist_ok=True)


@dataclass
class Czekanie:
    """Jak czekać na program. Z `w_tlo` program, który nie zdąży, nie ginie: działa dalej w tle."""

    sekundy: float = LIMIT_S
    w_tlo: Callable[[ZadanieWTle], None] | None = None  # program przeszedł w tło: zapisz, że trwa
    zatrzymano: Callable[[], bool] = lambda: False  # człowiek zatrzymał zlecenie: program się kończy
    pilne: Callable[[], bool] = lambda: False  # człowiek coś dopisał: nie czekaj dalej
    rozmowa: str = ""  # tylko ta rozmowa zobaczy program i jego wyjście
    opis: str = ""
    odcisk: str = ""  # po nim poznajemy, że to samo polecenie już działa


@contextmanager
def _miejsce(praca: Path, bez_ochrony: bool, pliki: Path | None) -> Iterator[Path]:
    """Folder, w którym rusza program. Bez piaskownicy nowy i pusty, tylko z plikami z karty: do folderu zespołu pisze
    każdy program z piaskownicy, więc podłożony tam csv.py, moduł albo node_modules ruszyłby z prawami człowieka."""
    praca = praca.resolve()
    if not bez_ochrony:
        yield praca
        return
    czysty = komputer_windows.nowy_tymczasowy(ustawienia().katalog_danych)
    try:
        if pliki is not None and pliki.is_dir():
            shutil.copytree(pliki, czysty, dirs_exist_ok=True)
        yield czysty
    finally:
        with _foldery_blokada:
            _foldery.pop(czysty, None)
            _polozone.pop(czysty, None)
            _pliki.pop(czysty, None)
        komputer_windows.usun(czysty)


def uruchom(
    kod: str,
    praca: Path,
    *,
    zalaczniki: Path | tuple[Path, ...] | None = None,
    wyniki: Path | None = None,
    siec: bool | None = None,
    stanowisko: str | None = None,
    rodzic: str | None = None,
    czekanie: Czekanie | None = None,
    stan: str = "",
    uslugi: Uslugi | None = None,
    bez_ochrony: bool = False,
    pliki: Path | None = None,
) -> Wynik:
    """Uruchom kod w Pythonie w folderze `praca`. Załączniki zlecenia kopiujemy do `zalaczniki/`, a pliki, które
    program zapisze w `do_watku/`, przenosimy do `wyniki` (katalog gotowych plików zlecenia) i zwracamy w
    `Wynik.pliki`.

    Gotowe pliki tego zlecenia (z wcześniejszych uruchomień i z narzędzi plików) wracają na czas programu do
    `do_watku/`: kolejny krok czyta arkusz z poprzedniego tam, gdzie go zapisał. W `Wynik.pliki` są tylko pliki nowe
    albo zmienione.

    `stanowisko`: klucz kopii roboczej zlecenia (`rodzic`: zlecenia, którego pomocnikiem jest); program pracuje w niej,
    a jej zmiany wracają do folderu po `zamknij_stanowisko`. Bez klucza program pracuje wprost w `praca`.
    `stan`: klucz ciągłości (zmienne ustawione przez wcześniejsze polecenia tej pracy).
    `bez_ochrony`: na Windowsie po zgodzie człowieka na ten program; limity zostają, piaskownicy nie ma. Program
    rusza wtedy w czystym folderze, a z folderu zespołu ma tylko `pliki`: kopię tego, co człowiek widział na karcie."""
    _wymagaj(bez_ochrony)
    zespol = praca.resolve()
    if bez_ochrony:  # czysty folder znika razem z programem: bez kopii roboczej, ciągłości i przejścia w tło
        stanowisko, stan, czekanie = None, "", None
    limit = LIMIT_W_TLE_S if czekanie and czekanie.w_tlo else LIMIT_S
    with _miejsce(praca, bez_ochrony, pliki) as praca:
        gdzie = stanowiska.sciezka(praca, stanowisko) if stanowisko else praca
        polecenie, _, _ = _interpreter()

        def przygotuj(tmp: Path) -> list[str]:
            skrypt = tmp / "skrypt.py"
            skrypt.write_text(kod, encoding="utf-8")
            start_py = tmp / "start.py"
            pakiety = [str(k / "python") for k in _pakiety(praca)]
            if komputer_windows.WINDOWS:
                start = komputer_windows.start_programu(tmp, skrypt, pakiety, bez_ochrony)
            else:
                start = START.format(cpu=limit + 5, plik=MAX_PLIK, skrypt=str(skrypt), pakiety=pakiety)
            start_py.write_text(start, encoding="utf-8")
            return [*polecenie, str(start_py)]

        przebieg = _Przebieg(
            praca,
            gdzie / DO_WATKU,
            limit,
            powloka=False,
            siec=internet() if siec is None else siec,
            widok=gdzie if stanowisko else None,
            bez_ochrony=bez_ochrony,
            zespol=zespol,
        )
        przebieg.stan, przebieg.uslugi = stan, uslugi
        return _na_pierwszym_planie(przebieg, przygotuj, praca, zalaczniki, wyniki, stanowisko, rodzic, czekanie)


_zywe: dict[Path, set[int]] = {}  # kopia robocza -> programy, które teraz w niej działają
_do_zamkniecia: dict[Path, tuple[Path, str]] = {}  # kopie skończonej pracy, w których jeszcze coś działa
_pliki: dict[Path, threading.RLock] = {}


def _blokada_plikow(praca: Path) -> threading.RLock:
    """Na czas układania i zbierania plików (nie na czas działania programu)."""
    with _foldery_blokada:
        return _pliki.setdefault(praca, threading.RLock())


def _wejdz(gdzie: Path, przebieg: object) -> bool:
    """Program zaczyna pracę w kopii. True: jest w niej sam."""
    with _foldery_blokada:
        zywe = _zywe.setdefault(gdzie, set())
        sam = not zywe
        zywe.add(id(przebieg))
        _do_zamkniecia.pop(gdzie, None)  # kopia znów w użyciu: zamknie ją ten, kto teraz pracuje
    return sam


def _sam(gdzie: Path, przebieg: object) -> bool:
    with _foldery_blokada:
        return not _zywe.get(gdzie, set()) - {id(przebieg)}


def _wyjdz(gdzie: Path, przebieg: object) -> None:
    with _foldery_blokada:
        zywe = _zywe.get(gdzie, set())
        zywe.discard(id(przebieg))
        if zywe:
            return
        _zywe.pop(gdzie, None)
        zamknac = _do_zamkniecia.pop(gdzie, None)
    if zamknac:
        try:
            zamknij_stanowisko(*zamknac)
        except Exception:
            log.exception("pliki pracy z programem w tle")


def _nowe_id() -> str:
    return f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"


def _zbierz(
    w: Wynik, przebieg: _Przebieg, wyniki: Path | None, wczesniej: dict[str, tuple[int, int]], sam: bool
) -> None:
    """Gotowe pliki po programie. Gdy obok jeszcze coś działa w tej kopii, pliki kopiujemy i nic nie wycofujemy."""
    do_watku = przebieg.do_watku
    zostalo = _nazwy(do_watku)
    w.pliki = _oddaj(do_watku, wyniki, wczesniej, w.robocze, zostaw=not sam) if wyniki is not None else []
    if wyniki is not None and w.kod_wyjscia == 0 and sam:  # przerwany program mógł usunąć plik przed zapisem nowego
        w.wycofane = _wycofaj(zostalo, wyniki, wczesniej)
    w.uwagi = _sprawdz(w.pliki, do_watku.parent)
    calosc = przebieg.wyjscie
    if wyniki is not None and calosc is not None and calosc.razem > MAX_WYJSCIE:
        w.calosc = _odloz_wyjscie(calosc, wyniki)


def _odloz_wyjscie(wyjscie: komputer_wyjscie.Wyjscie, wyniki: Path) -> str:
    """Długi wynik w całości jako plik roboczy: następne polecenie przeszuka go w `do_watku/`."""
    if wyjscie.plik is None or not wyjscie.plik.is_file():
        return ""
    nazwa = f"wynik-{time.strftime('%H%M%S')}-{secrets.token_hex(2)}.log"
    try:
        (wyniki / ROBOCZE).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(wyjscie.plik, wyniki / ROBOCZE / nazwa)
    except OSError:
        log.warning("nie zapiszę całego wyniku programu", exc_info=True)
        return ""
    return nazwa


def _na_pierwszym_planie(
    przebieg: _Przebieg,
    przygotuj: Callable[[Path], list[str]],
    praca: Path,
    zalaczniki: Path | tuple[Path, ...] | None,
    wyniki: Path | None,
    stanowisko: str | None,
    rodzic: str | None,
    czekanie: Czekanie | None,
) -> Wynik:
    do_watku = przebieg.do_watku
    gdzie = do_watku.parent
    with _po_kolei(gdzie, przebieg):
        with _blokada_plikow(praca):
            if stanowisko:
                stanowiska.otworz(praca, stanowisko, rodzic)
            sam = _wejdz(gdzie, przebieg)
            if sam:
                _czysty_do_watku(do_watku)
            else:
                do_watku.mkdir(parents=True, exist_ok=True)
            wczesniej = _przywroc(wyniki, do_watku, nadpisz=sam) if wyniki is not None else {}
            _przygotuj_folder(gdzie, zalaczniki)
        id_ = _nowe_id()
        przebieg.wyjscie = komputer_wyjscie.Wyjscie(_dziennik(id_) / "wyjscie.txt")
        if czekanie is not None and czekanie.w_tlo is not None:
            z = ZadanieWTle(id_, czekanie.opis.strip()[:200], praca, przebieg)
            z.klucz, z.wlasna, z.rozmowa = stanowisko or "", False, czekanie.rozmowa
            z.do_watku, z.wczesniej, z.wyniki = do_watku, wczesniej, wyniki
            z.odcisk, z.z_przodu = czekanie.odcisk, True
            with _w_tle_blokada:  # od pierwszej sekundy widać go w powloka_podglad, także po zerwanym połączeniu
                _w_tle[z.id] = z
            return _czekaj_albo_w_tlo(z, przygotuj, czekanie, sam)
        try:
            w = przebieg.wykonaj(przygotuj)
            with _blokada_plikow(praca):
                _zbierz(w, przebieg, wyniki, wczesniej, sam and _sam(gdzie, przebieg))
        finally:
            _wyjdz(gdzie, przebieg)
            shutil.rmtree(_dziennik(id_), ignore_errors=True)
    return w


def _czekaj_albo_w_tlo(z: ZadanieWTle, przygotuj: Callable[[Path], list[str]], czekanie: Czekanie, sam: bool) -> Wynik:
    przebieg = z.przebieg
    gdzie = z.do_watku.parent
    zamek = threading.Lock()
    skonczyl = threading.Event()
    oddane: list[Wynik | Exception] = []
    odlaczony = False

    @bez_usypiania.praca()  # komputer nie zasypia, a aktualizacja aplikacji czeka na koniec programu
    def bieg() -> None:
        try:
            w: Wynik | Exception = przebieg.wykonaj(przygotuj)
        except Exception as e:
            log.exception("program %s", z.id)
            w = e
        with zamek:
            if not odlaczony:
                oddane.append(w)
                skonczyl.set()
                return
        if isinstance(w, Exception):
            w = Wynik(None, f"Program padł: {type(w).__name__}", round(time.monotonic() - z.start, 1))
        _koniec_w_tle(z, w)

    threading.Thread(target=bieg, name=f"komputer-{z.id}", daemon=True).start()
    koniec = time.monotonic() + czekanie.sekundy
    ruszylo, najpozniej = przebieg.ruszylo(), koniec + NA_ROZRUCH_S
    razem, cicho_od = 0, time.monotonic()
    while not skonczyl.wait(0.1):
        if czekanie.zatrzymano():
            przebieg.zatrzymaj.set()
            continue
        teraz = time.monotonic()
        if not ruszylo and (ruszylo := przebieg.ruszylo()):
            koniec = min(teraz + czekanie.sekundy, najpozniej)  # czas czekania jest na polecenie, nie na rozruch
        if przebieg.wyjscie.razem != razem:
            razem, cicho_od = przebieg.wyjscie.razem, teraz
        pyta = przebieg.terminal and razem and teraz - cicho_od >= CISZA_W_TERMINALU_S
        if teraz < (koniec if ruszylo else najpozniej) and not pyta and not czekanie.pilne():
            continue
        with zamek:
            if skonczyl.is_set():
                break
            z.miejsce = komputer_miejsca.Miejsce(z.id, z.rozmowa or str(z.praca), z.opis)
            komputer_miejsca.dopisz(z.miejsce)
            z.z_przodu = False
            _zapisz_dziennik(z)
            try:
                czekanie.w_tlo(z)
            except Exception:
                log.exception("zapis programu w tle %s", z.id)
            odlaczony = True
        break
    if odlaczony:
        if not ruszylo:
            log.warning(
                "program %s: polecenie nie ruszyło w %.1f s, %s", z.id, time.monotonic() - z.start, przebieg.rozruch()
            )
        dane, z.pozycja, _ = przebieg.wyjscie.od(0)
        return Wynik(
            None,
            _przytnij(przebieg.tekst(dane)),
            round(time.monotonic() - z.start, 1),
            limit_s=przebieg.limit_s,
            trwa=z.id,
            nie_ruszylo=not ruszylo,
        )
    try:
        w = oddane[0]
        if isinstance(w, Exception):
            raise w
        with _blokada_plikow(z.praca):
            _zbierz(w, przebieg, z.wyniki, z.wczesniej, sam and _sam(gdzie, przebieg))
        z.wynik = w
        return w
    finally:
        z.wynik = z.wynik or Wynik(None, "", round(time.monotonic() - z.start, 1))  # kto na niego czekał, przestaje
        with _w_tle_blokada:
            _w_tle.pop(z.id, None)
        _wyjdz(gdzie, przebieg)
        shutil.rmtree(_dziennik(z.id), ignore_errors=True)


def zamknij_stanowisko(praca: Path, klucz: str) -> list[str]:
    """Koniec pracy na kopii roboczej: jej zmiany wracają do folderu. Zwraca nazwy drugich wersji plików. Gdy w kopii
    jeszcze działa program, zamknie ją ostatni, który skończy."""
    praca = praca.resolve()
    gdzie = stanowiska.sciezka(praca, klucz)
    with _foldery_blokada:
        if _zywe.get(gdzie):
            _do_zamkniecia[gdzie] = (praca, klucz)
            return []
        _polozone.pop(gdzie, None)
    return stanowiska.zamknij(praca, klucz)


def _skrypt_powloki(polecenie: str, tmp: Path, limit_s: int, stan: bool = False, *, praca: Path) -> list[str]:
    """Polecenie w pliku, z limitami ustawionymi przed nim (twarde: program ich nie podniesie)."""
    if komputer_windows.WINDOWS:
        return komputer_windows.skrypt_powloki(polecenie, tmp, praca, _polecenia(_pip(), _node()), stan)
    s = tmp / "polecenie.sh"
    zapis = komputer_stan.skrypt_zapisu(tmp) if stan else ""
    s.write_text(
        f"ulimit -t {limit_s + 5} 2>/dev/null\nulimit -f {MAX_PLIK // 1024} 2>/dev/null\n{zapis}{polecenie}\n",
        encoding="utf-8",
    )
    return [POWLOKA, "--noprofile", "--norc", str(s)]


def _z_terminalem(tmp: Path, argv: list[str]) -> list[str]:
    """macOS: nowa sesja nie ma terminala sterującego. Bez niego programy pytające o coś z /dev/tty nie działają."""
    polecenie, _, _ = _interpreter()
    s = tmp / "tty.py"
    s.write_text(
        "import fcntl, os, termios\n"
        "try:\n"
        "    fcntl.ioctl(0, getattr(termios, 'TIOCSCTTY', 0x20007461), 0)\n"
        "except OSError:\n"
        "    pass\n"
        f"os.execv({argv[0]!r}, {argv!r})\n",
        encoding="utf-8",
    )
    return [*polecenie, str(s)]


def powloka(
    polecenie: str,
    praca: Path,
    *,
    zalaczniki: Path | tuple[Path, ...] | None = None,
    wyniki: Path | None = None,
    siec: bool | None = None,
    stanowisko: str | None = None,
    rodzic: str | None = None,
    czekanie: Czekanie | None = None,
    stan: str = "",
    terminal: bool = False,
    uslugi: Uslugi | None = None,
    bez_ochrony: bool = False,
    pliki: Path | None = None,
) -> Wynik:
    """Polecenie powłoki (bash, a na Windowsie PowerShell) w folderze `praca`, z tymi samymi zasadami plików co
    `uruchom`. `stan`: klucz ciągłości, pod którym zostają folder i zmienne dla następnego polecenia."""
    _wymagaj(bez_ochrony)
    zespol = praca.resolve()
    if bez_ochrony:  # jak w `uruchom`
        stanowisko, stan, czekanie = None, "", None
    limit = LIMIT_W_TLE_S if czekanie and czekanie.w_tlo else LIMIT_S
    with _miejsce(praca, bez_ochrony, pliki) as praca:
        gdzie = stanowiska.sciezka(praca, stanowisko) if stanowisko else praca
        przebieg = _Przebieg(
            praca,
            gdzie / DO_WATKU,
            limit,
            powloka=True,
            siec=internet() if siec is None else siec,
            widok=gdzie if stanowisko else None,
            bez_ochrony=bez_ochrony,
            zespol=zespol,
        )
        przebieg.stan, przebieg.terminal = stan, terminal and sys.platform == "darwin"
        przebieg.uslugi = uslugi
        skrypt = lambda tmp: _skrypt_powloki(polecenie, tmp, limit, bool(stan), praca=gdzie)  # noqa: E731
        return _na_pierwszym_planie(przebieg, skrypt, praca, zalaczniki, wyniki, stanowisko, rodzic, czekanie)


# --- programy w tle ---------------------------------------------------------------------------------------------------
@dataclass
class ZadanieWTle:
    id: str
    opis: str
    praca: Path
    przebieg: _Przebieg
    start: float = field(default_factory=time.monotonic)
    wynik: Wynik | None = None
    po_koncu: Callable[[ZadanieWTle], None] | None = None  # None: należy do pracy, która go jeszcze prowadzi
    klucz: str = ""  # kopia robocza, w której pracuje
    wlasna: bool = True  # kopia tylko tego programu; False: kopia zlecenia, z którego przeszedł w tło
    rozmowa: str = ""
    pozycja: int = 0  # dotąd Kamil przeczytał wyjście
    do_watku: Path | None = None
    wczesniej: dict[str, tuple[int, int]] = field(default_factory=dict)
    wyniki: Path | None = None  # gotowe pliki zlecenia, z którego program wyszedł
    miejsce: komputer_miejsca.Miejsce | None = None
    # Dla listy w oknie aplikacji: od kiedy, z której rozmowy i czyja prośba.
    od: datetime = field(default_factory=lambda: datetime.now(UTC))
    kanal: str = ""
    kto: str = ""
    prosba: str = ""
    zatrzymal_czlowiek: bool = False  # zatrzymany w oknie: nie wracamy do wątku i nie uruchamiamy drugi raz
    odcisk: str = ""
    z_przodu: bool = False  # jeszcze nie w tle: wynik dostanie wywołanie, które go uruchomiło

    @property
    def katalog(self) -> Path:
        return self.praca / W_TLE / self.id

    @property
    def czeka_na(self) -> str:
        """Na co czeka program w kolejce; "": działa albo skończył."""
        return komputer_miejsca.powod(self.miejsce) if self.miejsce and self.wynik is None else ""


_w_tle: dict[str, ZadanieWTle] = {}
_w_tle_blokada = threading.Lock()


def w_tle(praca: Path, *, z_przodu: bool = False) -> list[ZadanieWTle]:
    """Zadania w tle tego folderu, które jeszcze trwają; `z_przodu`: także te, na które ktoś właśnie czeka."""
    praca = praca.resolve()
    with _w_tle_blokada:
        return [z for z in _w_tle.values() if z.praca == praca and z.wynik is None and (z_przodu or not z.z_przodu)]


def wszystkie_w_tle() -> list[ZadanieWTle]:
    """Wszystkie trwające programy na tym komputerze (lista w oknie aplikacji właściciela)."""
    with _w_tle_blokada:
        return sorted((z for z in _w_tle.values() if z.wynik is None and not z.z_przodu), key=lambda z: z.od)


def programy(praca: Path, rozmowa: str) -> list[ZadanieWTle]:
    """Programy tej rozmowy: trwające i skończone, których wyniku jeszcze nikt nie odebrał."""
    praca = praca.resolve()
    with _w_tle_blokada:
        return [z for z in _w_tle.values() if z.praca == praca and z.rozmowa == rozmowa]


def uruchom_w_tle(
    polecenie: str,
    praca: Path,
    po_koncu: Callable[[ZadanieWTle], None],
    *,
    opis: str = "",
    zalaczniki: Path | tuple[Path, ...] | None = None,
    siec: bool | None = None,
    limit_s: int | None = None,
    stanowisko: str | None = None,
    terminal: bool = False,
    rozmowa: str = "",
) -> ZadanieWTle:
    """Polecenie powłoki w tle (do LIMIT_W_TLE_S). Zadanie ma własną kopię roboczą folderu (z kopii zlecenia
    `stanowisko`), więc `do_watku/` i `$DO_WATKU` to jeden katalog tylko tego zadania. Pliki stamtąd lądują po końcu
    w `wynik.pliki`, reszta zmian wraca do zlecenia albo folderu, a `po_koncu(zadanie)` woła wątek zadania, także po
    błędzie i po przekroczeniu limitu. Gdy komputer jest zajęty, program czeka w kolejce i sam rusza."""
    _wymagaj_piaskownicy()
    praca = praca.resolve()
    osoba = rozmowa or str(praca)
    if komputer_miejsca.w_kolejce(osoba) >= MAX_W_KOLEJCE:
        raise RuntimeError(
            f"w kolejce czeka już {MAX_W_KOLEJCE} programów tej rozmowy. Zobacz je (powloka_podglad bez id), zatrzymaj "
            "niepotrzebne (powloka_zatrzymaj) albo połącz pracę w jeden program."
        )
    _sprzataj_w_tle(praca)
    id_ = _nowe_id()
    _wlasny_katalog(praca, praca / W_TLE / id_ / WYNIK_W_TLE)
    klucz = f"tlo-{id_}"
    with _blokada_plikow(praca):
        widok = stanowiska.otworz(praca, klucz, stanowisko)
        do_watku = widok / DO_WATKU
        _czysty_do_watku(do_watku)
        _przygotuj_folder(widok, zalaczniki)
    limit = int(limit_s or LIMIT_W_TLE_S)
    przebieg = _Przebieg(praca, do_watku, limit, powloka=True, siec=internet() if siec is None else siec, widok=widok)
    przebieg.stan, przebieg.zapisz_stan = rozmowa, False
    przebieg.terminal = terminal and sys.platform == "darwin"
    przebieg.wyjscie = komputer_wyjscie.Wyjscie(_dziennik(id_) / "wyjscie.txt")
    z = ZadanieWTle(id_, (opis or polecenie).strip()[:200], praca, przebieg)
    z.po_koncu, z.klucz, z.rozmowa, z.do_watku = po_koncu, klucz, rozmowa, do_watku
    z.miejsce = komputer_miejsca.Miejsce(id_, osoba, z.opis)
    komputer_miejsca.zajmij(z.miejsce)
    _wejdz(widok, przebieg)
    with _w_tle_blokada:
        _w_tle[id_] = z
    _zapisz_dziennik(z)

    @bez_usypiania.praca()  # komputer nie zasypia, a aktualizacja aplikacji czeka na koniec programu
    def praca_w_tle() -> None:
        try:
            if komputer_miejsca.czekaj(z.miejsce, przebieg.zatrzymaj.is_set):
                w = przebieg.wykonaj(lambda tmp: _skrypt_powloki(polecenie, tmp, limit, bool(rozmowa), praca=widok))
            else:
                w = Wynik(None, "Zatrzymane, zanim ruszyło (czekało w kolejce).", 0.0)
        except Exception as e:
            log.exception("zadanie w tle %s", id_)
            w = Wynik(None, f"Zadanie nie ruszyło: {type(e).__name__}", round(time.monotonic() - z.start, 1))
        _koniec_w_tle(z, w)

    threading.Thread(target=praca_w_tle, name=f"komputer-w-tle-{id_}", daemon=True).start()
    return z


def _koniec_w_tle(z: ZadanieWTle, w: Wynik) -> None:
    """Program w tle skończył: pliki do `.w_tle/<id>/wynik`, potem wiadomość temu, kto na nią czeka."""
    gdzie = z.do_watku.parent
    wynik = z.katalog / WYNIK_W_TLE
    try:
        with _blokada_plikow(z.praca):
            _wlasny_katalog(z.praca, wynik)
            pliki = _oddaj(z.do_watku, wynik, z.wczesniej, w.robocze, zostaw=not z.wlasna, znane=z.wyniki)
            w.pliki = [x for x in pliki if x.name != WYJSCIE_W_TLE]
            w.uwagi = _sprawdz(w.pliki, gdzie)
    except Exception:
        log.exception("pliki programu w tle %s", z.id)
    _wyjdz(gdzie, z.przebieg)
    if z.miejsce:
        komputer_miejsca.zwolnij(z.miejsce)
    if z.wlasna:
        try:
            zamknij_stanowisko(z.praca, z.klucz)  # przed wznowieniem wątku: ma już widzieć pliki zadania
        except Exception:
            log.exception("pliki zadania w tle %s", z.id)
    try:
        wyjscie = _wlasny_katalog(z.praca, wynik) / WYJSCIE_W_TLE
        wyjscie.unlink(missing_ok=True)  # program mógł tu zostawić dowiązanie do pliku człowieka
        wyjscie.write_text(opis_wyniku(w), encoding="utf-8")
    except OSError:
        log.exception("wyjście zadania w tle %s", z.id)
    _zapisz_dziennik(z, w)
    with _w_tle_blokada:
        z.wynik = w
        po_koncu = z.po_koncu
    if po_koncu:
        _powiadom(z, po_koncu)


def _powiadom(z: ZadanieWTle, po_koncu: Callable[[ZadanieWTle], None]) -> None:
    try:
        po_koncu(z)
    except Exception:
        log.exception("po końcu zadania w tle %s", z.id)
    finally:
        with _w_tle_blokada:
            _w_tle.pop(z.id, None)


def odbierz(z: ZadanieWTle) -> bool:
    """Praca, która prowadzi program, bierze jego wynik sama (nie będzie osobnej wiadomości po końcu)."""
    with _w_tle_blokada:
        if z.wynik is None or z.po_koncu is not None:
            return False
        return _w_tle.pop(z.id, None) is not None


def zwolnij_programy(
    praca: Path, klucz: str, po_koncu: Callable[[ZadanieWTle], None], *, zatrzymaj: bool = False
) -> None:
    """Praca się kończy, a jej programy jeszcze nie: od teraz ich wynik wraca przez `po_koncu`. `zatrzymaj`: człowiek
    zatrzymał pracę, więc programy też."""
    praca = praca.resolve()
    gotowe = []
    with _w_tle_blokada:
        for z in _w_tle.values():
            if z.praca != praca or z.klucz != klucz or z.wlasna or z.z_przodu or z.po_koncu is not None:
                continue
            z.po_koncu = po_koncu
            if zatrzymaj:
                z.przebieg.zatrzymaj.set()
            if z.wynik is not None:
                gotowe.append(z)
    for z in gotowe:
        _powiadom(z, po_koncu)


# --- ślad na dysku: podgląd po końcu i po restarcie (poza piaskownicą) -------------------------------------------------
def _dziennik(id_: str) -> Path:
    return ustawienia().katalog_danych / PROGRAMY / id_


def _zapisz_dziennik(z: ZadanieWTle, w: Wynik | None = None) -> None:
    d = {
        "opis": z.opis,
        "praca": str(z.praca),
        "rozmowa": z.rozmowa,
        "od": int(time.time() - (time.monotonic() - z.start)),
    }
    if w is not None:
        d |= {"koniec": int(time.time()), "kod": w.kod_wyjscia, "po_limicie": w.przekroczony_czas}
    try:
        k = _dziennik(z.id)
        k.mkdir(parents=True, exist_ok=True)
        (k / "stan.tmp").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(k / "stan.tmp", k / "stan.json")
    except OSError:
        log.warning("nie zapiszę stanu programu %s", z.id, exc_info=True)


def dzienniki(praca: Path, rozmowa: str) -> list[dict]:
    """Ślady programów tej rozmowy, od najnowszego. `przerwany`: działał, gdy OpenKamil się wyłączył."""
    praca = praca.resolve()
    korzen = ustawienia().katalog_danych / PROGRAMY
    with _w_tle_blokada:
        zywe = set(_w_tle)
    wynik = []
    for k in sorted(korzen.glob("*/stan.json"), reverse=True):
        try:
            d = json.loads(k.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("praca") != str(praca) or d.get("rozmowa") != rozmowa:
            continue
        id_ = k.parent.name
        d |= {"id": id_, "plik": k.parent / "wyjscie.txt", "przerwany": "koniec" not in d and id_ not in zywe}
        wynik.append(d)
    return wynik


def _sprzataj_w_tle(praca: Path) -> None:
    """Katalogi zadań w tle i ich ślady starsze niż tydzień (trwające zostają)."""
    trwa = {z.id for z in w_tle(praca)}
    granica = time.time() - TRZYMAJ_W_TLE_S
    for k in (praca / W_TLE, ustawienia().katalog_danych / PROGRAMY):
        if not k.is_dir() or _podmieniony(k):
            continue
        for d in k.iterdir():
            try:
                if d.name not in trwa and d.is_dir() and not _dowiazanie(d) and d.stat().st_mtime < granica:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                continue


def polecenie_po_w_tle(z: ZadanieWTle) -> str:
    """Polecenie dla Kamila po końcu zadania w tle. Bez wyjścia programu w treści: wyjście (np. treść stron) leży
    w pliku, bo polecenie liczy się jak słowa osoby, a cudzy tekst nie może udawać jej zgody."""
    w = z.wynik
    if w is None or w.kod_wyjscia is None and not w.przekroczony_czas:
        stan = "nie ruszyło albo zostało zatrzymane"
    elif w.przekroczony_czas:
        stan = f"przerwane po limicie {w.limit_s // 60} min"
    elif w.przekroczone_miejsce:
        stan = "przerwane: folder zespołu przekroczył limit miejsca"
    elif w.przekroczona_pamiec or w.zamkniety_przez_system:
        stan = "przerwane: program brał za dużo pamięci komputera"
    elif w.kod_wyjscia == 0:
        stan = "skończone bez błędu"
    else:
        stan = f"skończone z błędem (kod {w.kod_wyjscia})"
    pliki = len(w.pliki) if w is not None else 0
    gotowe = (
        f" Gotowe pliki ({pliki}) są u Ciebie; te, które są wynikiem dla człowieka, wskaż przez plik_wyslij."
        if pliki
        else ""
    )
    if w is not None and w.uwagi:
        gotowe += f" W tych plikach jest coś do poprawy: co, przeczytasz w {WYJSCIE_W_TLE}."
    return (
        f"Zadanie w tle, które uruchomiłeś w tym wątku, jest {stan}. Jego wyjście jest w pliku {WYJSCIE_W_TLE} wśród "
        f"plików zlecenia (plik_czytaj), obok gotowych plików.{gotowe} Sprawdź wynik i dokończ zadanie; jeśli coś "
        "poszło źle, popraw i spróbuj jeszcze raz."
    )


def zatrzymaj_w_tle(id_: str, praca: Path | None = None) -> bool:
    """Zatrzymuje zadanie w tle; z `praca` tylko zadanie tego folderu zespołu (inny zespół go nie zatrzyma)."""
    with _w_tle_blokada:
        z = _w_tle.get(id_)
    if z is None or z.wynik is not None or (praca is not None and z.praca != praca.resolve()):
        return False
    z.przebieg.zatrzymaj.set()
    return True


def _ktory(p: Path) -> tuple[int, int]:
    """Który to plik na dysku. Ten sam plik w folderze Kamila i pomocnika (dowiązanie) nie jest kopiowany drugi raz."""
    s = p.stat()
    return s.st_dev, s.st_ino


def _stan(p: Path) -> tuple[int, int]:
    s = p.stat()
    return s.st_size, s.st_mtime_ns


def roboczy(nazwa: str) -> bool:
    """Plik roboczy (tmp.json, *.log, ...): zostaje w folderze zlecenia, do wątku nie idzie."""
    return bool(_ROBOCZY.search(nazwa))


def _przywroc(z: Path, do: Path, *, nadpisz: bool = True) -> dict[str, tuple[int, int]]:
    """Skopiuj gotowe i robocze pliki zlecenia do do_watku/ (bez podkatalogów i dowiązań); zwróć ich stan sprzed
    programu."""
    stan: dict[str, tuple[int, int]] = {}
    for zrodlo in (z / ROBOCZE, z):
        if not zrodlo.is_dir():
            continue
        for p in sorted(zrodlo.iterdir()):
            if p.is_symlink() or not p.is_file() or p.name.startswith("."):
                continue
            cel = do / p.name
            if nadpisz or not cel.exists():  # działający obok program mógł już zmienić swój plik
                shutil.copy2(p, cel)
                stan[p.name] = _stan(cel)
    return stan


def _oddaj(
    z: Path,
    do: Path,
    wczesniej: dict[str, tuple[int, int]] | None = None,
    robocze: list[str] | None = None,
    *,
    zostaw: bool = False,
    znane: Path | None = None,
) -> list[Path]:
    """Przenieś nowe i zmienione pliki z do_watku/ do katalogu wyników zlecenia (bez podkatalogów i dowiązań).
    Niezmienione kopie plików z wcześniejszych kroków tylko usuwamy: oryginał już jest w wynikach. Pliki robocze
    (`roboczy`) idą do `.robocze/` obok wyników, a ich nazwy do listy `robocze`: do wątku nie trafiają.

    `zostaw`: w kopii działa jeszcze inny program, więc kopiujemy zamiast przenosić. Plik taki sam jak już oddany (tu
    albo w `znane`) nie jest nowy."""
    wczesniej = wczesniej or {}
    gotowe: list[Path] = []
    if not z.is_dir() or _podmieniony(z):
        return gotowe
    for p in sorted(z.iterdir()):
        if p.is_symlink() or not p.is_file() or p.name.startswith("."):
            continue
        if p.name in wczesniej and _stan(p) == wczesniej[p.name]:
            if not zostaw:
                p.unlink()
            continue
        oddane = [k / p.name for k in (do, znane) if k is not None] if zostaw or znane else []
        if any(k.is_file() and _stan(k) == _stan(p) for k in oddane):
            continue
        przenies = shutil.copy2 if zostaw else shutil.move
        if roboczy(p.name):
            (do / ROBOCZE).mkdir(parents=True, exist_ok=True)
            przenies(str(p), do / ROBOCZE / p.name)
            nazwy_plikow.nadaj_pisownie(do / ROBOCZE / p.name)
            if robocze is not None:
                robocze.append(p.name)
            continue
        if len(gotowe) >= MAX_DO_WATKU:
            break
        do.mkdir(parents=True, exist_ok=True)
        cel = do / p.name
        przenies(str(p), cel)
        nazwy_plikow.nadaj_pisownie(cel)
        gotowe.append(cel)
    return gotowe


def odloz(praca: Path, katalog: str, pliki: list[Path]) -> list[str]:
    """Kopie plików w podkatalogu folderu zespołu; zwraca ścieżki względne. Zadanie wraca po kliknięciu na karcie bez
    plików tamtego zlecenia, więc tu Kamil je znajdzie."""
    if not pliki:
        return []
    praca = praca.resolve()
    cel = _wlasny_katalog(praca, praca / katalog)
    nazwy = []
    for p in pliki:
        nowy = cel / f".{secrets.token_hex(6)}"
        shutil.copy2(p, nowy)
        nowy.replace(cel / p.name)
        nazwy.append(f"{katalog}/{p.name}")
    return nazwy


def _nazwy(k: Path) -> set[str]:
    return {p.name for p in k.iterdir()} if k.is_dir() and not _podmieniony(k) else set()


def _wycofaj(zostalo: set[str], do: Path, wczesniej: dict[str, tuple[int, int]]) -> list[str]:
    """Plik, który program usunął z do_watku/ (albo zmienił mu nazwę), nie idzie do wątku: gotowy przenosimy do
    `.robocze/`, więc pomyłkę da się cofnąć, a usunięty roboczy znika. Zwraca nazwy wycofanych gotowych plików.

    Na dysku, który nie rozróżnia wielkości liter, `Raport.xlsx` zmieniony na `raport.xlsx` to ten sam plik: pod starą
    nazwą leży właśnie oddany wynik, więc zostaje."""
    wycofane: list[str] = []
    for nazwa in sorted(set(wczesniej) - zostalo):
        gotowy, roboczy_ = do / nazwa, do / ROBOCZE / nazwa
        if any(nazwy_plikow.ten_sam_plik(p, zostalo) for p in (gotowy, roboczy_)):
            continue
        if gotowy.is_file():
            roboczy_.parent.mkdir(parents=True, exist_ok=True)
            os.replace(gotowy, roboczy_)
            wycofane.append(nazwa)
        else:
            roboczy_.unlink(missing_ok=True)
    return wycofane


def _sprawdz(gotowe: list[Path], praca: Path) -> list[str]:
    """Kontrola gotowych plików przed oddaniem: arkusze dostają wyniki formuł, a tabele Worda wygląd wprost, żeby było je
    widać w każdym podglądzie. Załącznik przekazany dalej bez zmian zostaje taki, jaki był."""
    for p in gotowe:
        tabele_word.wprost(p, [praca / ZALACZNIKI])
    return [uwaga for p in gotowe if (uwaga := arkusz_wyniki.przelicz(p, [praca / ZALACZNIKI]))]


def _poza_piaskownica() -> str:
    """Odmowa piaskownicy to nie koniec: na Macu właściciela są narzędzia, które robią to poza nią."""
    from openkamil.ekran import narzedzia_ekranu
    from openkamil.ekran.narzedzia_ekranu import wlaczone as na_macu

    if komputer_windows.WINDOWS:
        tekst = "Piaskownica tego nie przepuściła (pliki poza folderem zespołu, okna programów i usługi Windowsa)."
        ekran = getattr(narzedzia_ekranu, "na_komputerze_czlowieka", None)
        if ekran is not None and ekran():
            tekst += (
                " Na komputerze właściciela zrób to inaczej: program otworzysz przez ekran_otworz_program, plik przez "
                "ekran_otworz, a polecenie PowerShella poza piaskownicą przez windows_polecenie (wykona się od razu)."
            )
        return tekst + (
            " Gdy bez tego się nie da, poproś właściciela o zgodę na ten jeden program: "
            f"{komputer_windows.NARZEDZIE_BEZ_OCHRONY} (karta pokaże mu całą treść)."
        )
    tekst = (
        "Piaskownica tego nie przepuściła (programy systemowe jak open, osascript, defaults albo pliki poza folderem "
        "zespołu)."
    )
    if na_macu():
        tekst += (
            " Na Macu właściciela zrób to inaczej: program otworzysz przez ekran_otworz_program, plik przez "
            "ekran_otworz, a polecenie poza piaskownicą przez mac_polecenie (wykona się od razu)."
        )
    else:
        tekst += " Zrób to w piaskownicy inną drogą albo napisz człowiekowi jednym zdaniem, co ma uruchomić u siebie."
    return tekst


# Po czym poznać, że to system nie wpuścił programu (na Windowsie po angielsku i po polsku).
_ODMOWY_SYSTEMU = {
    False: ("not permitted", "read-only file system"),
    True: ("access is denied", "access to the path", "permission denied", "winerror 5]", "odmowa dostępu", "eperm"),
}

_ODMOWA_BEZ_OCHRONY = (
    "Windows odmówił dostępu, choć program działał z uprawnieniami właściciela: plik jest otwarty w innym programie "
    "albo potrzebne są prawa administratora. Powiedz właścicielowi, co zamknąć, albo zapisz pod inną nazwą."
)

W_PORCJACH = (
    "Zrób to samo w porcjach: duży plik czytaj po kawałku (pandas chunksize i usecols, openpyxl read_only=True), "
    "obrazy, strony i filmy po jednym, a wynik dopisuj do pliku na bieżąco."
)


ZE_STRONY = (
    "Plik HTML człowiek dostanie jako załącznik: bez podglądu w rozmowie, a wpisane w nim dane łatwo przepadną. Gdy ma w "
    "tym klikać albo coś zapisywać, zrób z tego projekt: przenieś plik do projekty/<nazwa>/index.html (powloka_uruchom: "
    "mkdir -p i mv), potem projekt_uruchom, przeglądarka i projekt_pokaz. Sam plik zostaw, gdy prosił o plik."
)
_SAMODZIELNA = (
    "Plik HTML człowiek dostanie jako załącznik i otworzy w swojej przeglądarce, więc ma działać sam: style, skrypty i "
    "obrazy w środku pliku, bez serwera. Gdy coś się w nim zapisuje, trzymaj to w localStorage i daj przyciski zapisania "
    "danych do pliku i wczytania ich. Gdy kilka osób ma się dopisywać, zrób wspólną listę (lista_zaloz)."
)


def ze_strony(cofnij: str = "") -> str:
    """Co zrobić z gotowym plikiem HTML. `cofnij`: dopisek, gdy plik zamienia się w projekt."""
    return ZE_STRONY + cofnij if projekty.dostepne() else _SAMODZIELNA


def strona(nazwa: str) -> bool:
    return nazwa.lower().endswith((".html", ".htm"))


def opis_wyniku(w: Wynik, *, pomocnik: bool = False) -> str:
    czesci = []
    if w.trwa:
        czesci.append(
            f"Program jeszcze działa (id {w.trwa}) i nie został przerwany: od teraz jest w tle, do {w.limit_s // 3600} h. "
            "Nie uruchamiaj go drugi raz. Nowe linie, czekanie na koniec albo na tekst i szukanie: powloka_podglad. "
            "Gdy o coś pyta, odpowiedz przez powloka_napisz. Koniec: powloka_zatrzymaj. Jego gotowe pliki dostaniesz, "
            "gdy skończy; do tego czasu mogą być niepełne."
        )
    elif w.przekroczony_czas:
        czesci.append(
            f"Przerwano: program działał dłużej niż {w.limit_s or LIMIT_S} s. Dłuższą pracę uruchom w tle "
            "(powloka_uruchom z w_tle)."
        )
    elif w.przekroczone_miejsce:
        czesci.append(
            f"Przerwano: folder zespołu przekroczył limit miejsca ({limit_miejsca() // (1024 * 1024)} MB). Usuń "
            f"zbędne pliki albo pakiety ({PAKIETY}/) i spróbuj jeszcze raz."
        )
    elif w.zamkniety_przez_system:
        czesci.append(f"Przerwano: na serwerze skończyła się pamięć i system zamknął ten program. {W_PORCJACH}")
    elif w.przekroczona_pamiec:
        limit = limit_pamieci()
        gb, limit_gb = (f"{b / 1024**3:.1f}".replace(".", ",") for b in (w.przekroczona_pamiec, limit))
        if w.przekroczona_pamiec > limit:
            czesci.append(
                f"Przerwano: program zajął {gb} GB pamięci, a wolno {limit_gb} GB, żeby komputer się nie "
                f"zawiesił. {W_PORCJACH}"
            )
        else:
            czesci.append(
                f"Przerwano: programy działające naraz zajęły za dużo pamięci komputera, a ten najwięcej ({gb} GB). "
                "Uruchom go jeszcze raz, gdy skończy się zadanie w tle, albo zrób to w mniejszych porcjach."
            )
    elif w.kod_wyjscia in (153, -25) or "File size limit exceeded" in w.wyjscie:
        czesci.append(
            f"Przerwano: plik urósł ponad {MAX_PLIK // (1024 * 1024)} MB (limit jednego pliku). Zapisz wynik w "
            "częściach (split, kilka plików) albo od razu skompresowany (gzip, zip) i uruchom jeszcze raz."
        )
    elif w.kod_wyjscia not in (0, None):
        czesci.append(f"Program zakończył się błędem (kod {w.kod_wyjscia}).")
        wyjscie = w.wyjscie.casefold()
        odmowa = any(x in wyjscie for x in _ODMOWY_SYSTEMU[komputer_windows.WINDOWS])
        if odmowa:
            czesci.append(_ODMOWA_BEZ_OCHRONY if w.bez_ochrony else _poza_piaskownica())
        nul = "" if w.bez_ochrony else komputer_windows.bez_nul()
        if nul and (odmowa or re.search(r"/dev/null|(?<![a-z])nul(?![a-z])", wyjscie)):
            czesci.append(nul)
    puste = "(jeszcze nic: komputer dopiero uruchamia to polecenie i zaraz samo ruszy)" if w.nie_ruszylo else "(puste)"
    czesci.append(f"Wyjście ({w.czas_s} s):\n{w.wyjscie.strip() or puste}")
    if w.kod_wyjscia not in (0, None) and any(x in w.wyjscie for x in ("EOFError", "not a tty", "not a terminal")):
        czesci.append("Program chciał o coś zapytać. Uruchom go z terminal: true i odpowiedz przez powloka_napisz.")
    if w.calosc:
        czesci.append(f"Wynik jest długi: całość masz w {DO_WATKU}/{w.calosc} (następne polecenie może go przeszukać).")
    if w.folder:
        czesci.append(f"[folder: {w.folder}; gotowe pliki zapisuj do $DO_WATKU]")
    if w.odmowy:
        dalej = (
            tu(
                " Gdy to adres w sieci właściciela albo na tym komputerze (np. localhost:3000, 192.168.1.20:8123), "
                "poproś o zgodę na niego: powloka_zezwol_adres (właściciel klika „Zatwierdź”)."
            )
            if siec_lokalna() and any(komputer_siec.ZADNA_ZGODA not in o for o in w.odmowy)
            else ""
        )
        czesci.append(
            "Internet: tych połączeń nie przepuszczono (bez zgody dozwolone są tylko publiczne strony): "
            + "; ".join(w.odmowy)
            + dalej
        )
    if w.pliki:
        czesci.append(
            "Gotowe pliki: "
            + ", ".join(p.name for p in w.pliki)
            + (
                ". Dostanie je Kamil razem z Twoim wynikiem; nie wklejaj ich treści."
                if pomocnik
                else ". Są u Ciebie i same nie wyjdą. Gdy któryś jest wynikiem, o który prosił człowiek, wskaż go przez "
                "plik_wyslij i nie wklejaj jego treści. Źródła, próby i paczkę czegoś, co działa już pod adresem, zostaw "
                "u siebie."
            )
        )
        if any(strona(p.name) for p in w.pliki):
            czesci.append(ze_strony())
    if w.wycofane:
        czesci.append(
            f"Usunięte z {DO_WATKU}/, więc nie da się ich wysłać: "
            + ", ".join(w.wycofane)
            + f". Gdy któryś jest jednak potrzebny, zapisz go w {DO_WATKU}/ jeszcze raz (kopia czeka tam w następnym kroku)."
        )
    if w.uwagi:
        czesci.append("Do poprawy przed oddaniem:\n" + "\n".join(w.uwagi))
    if w.robocze:
        czesci.append(
            "Pliki robocze (tylko dla Ciebie): " + ", ".join(w.robocze) + ". Następny krok dalej je widzi w do_watku/."
        )
    return "\n\n".join(czesci)


def wykonaj_plik(sciezka: str) -> None:
    """Podpolecenie `skrypt` spakowanej aplikacji: uruchamia plik startowy tym samym Pythonem (już w piaskownicy)."""
    import runpy

    runpy.run_path(sciezka, run_name="__main__")


def python_cli(argv: list[str]) -> None:
    """Podpolecenie `python` spakowanej aplikacji (polecenie python w powłoce Kamila): `-m moduł`, `-c kod` albo plik.
    Pakiety zespołu i pip bierzemy z KAMIL_PYTHONPATH (spakowany program nie czyta PYTHONPATH)."""
    import runpy

    for p in reversed(os.environ.get("KAMIL_PYTHONPATH", "").split(os.pathsep)):
        if p:
            sys.path.insert(0, p)
    if poprawki := os.environ.get("KAMIL_POPRAWKI"):  # Windows: spakowany program nie czyta też sitecustomize
        runpy.run_path(poprawki)
    if start := os.environ.get("KAMIL_START_SERWERA"):  # serwer z projektu: słucha tylko na tym komputerze
        runpy.run_path(start)
    while argv and argv[0] in ("-u", "-B", "-I", "-s", "-E", "-q"):
        argv = argv[1:]
    if not argv:
        sys.stderr.write("Użycie: python -m moduł | python -c kod | python plik.py\n")
        raise SystemExit(2)
    if argv[0] == "-m" and len(argv) > 1:
        sys.argv = [argv[1], *argv[2:]]
        runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
    elif argv[0] == "-c" and len(argv) > 1:
        sys.argv = ["-c", *argv[2:]]
        exec(compile(argv[1], "<string>", "exec"), {"__name__": "__main__"})  # noqa: S102 - kod w piaskownicy
    else:
        sys.argv = list(argv)
        if not os.environ.get("PYTHONSAFEPATH"):  # zwykły Python też tak robi
            sys.path.insert(0, str(Path(argv[0]).resolve().parent))
        runpy.run_path(argv[0], run_name="__main__")
