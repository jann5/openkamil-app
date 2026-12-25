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
- pakiety: pip instaluje do `.pakiety/python`, npm do `.pakiety/npm` w folderze zespołu;
- limity: czas (krótko na zwykłe uruchomienie, dłużej w tle), rozmiar pojedynczego pliku, miejsce na folder zespołu,
  niższy priorytet procesora.
Nic nie wychodzi na zewnątrz poza zapytaniami do internetu: pliki z `do_watku/` trafiają do wątku razem z odpowiedzią
Kamila. Do końca zlecenia zostają też w `do_watku/` przy kolejnych uruchomieniach, więc następny krok je widzi.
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
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from openkamil import (
    arkusz_wyniki,
    komputer_linux,
    komputer_siec,
    komputer_windows,
    pamiec_procesow,
    siec_firmowa,
    tabele_word,
)
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
NICE = "/usr/bin/nice"
POWLOKA = "/bin/bash"
LIMIT_S = 120
LIMIT_W_TLE_S = 30 * 60
MAX_KOD = 100_000
MAX_POLECENIE = 20_000
MAX_WYJSCIE = 12_000
MAX_PLIK = 200 * 1024 * 1024  # RLIMIT_FSIZE: pojedynczy plik
MAX_DO_WATKU = 20
MAX_W_TLE = 2  # zadań w tle naraz na zespół
DO_WATKU = "do_watku"
ZALACZNIKI = "zalaczniki"
PAKIETY = ".pakiety"
W_TLE = ".w_tle"
WYNIK_W_TLE = "wynik"  # .w_tle/<id>/wynik: wyjście zadania i gotowe pliki (Kamil czyta je po końcu)
WYJSCIE_W_TLE = "_wyjscie_zadania.txt"
CUDZE = (ZALACZNIKI, DO_WATKU, W_TLE)  # w folderze zespołu: pliki zlecenia, które akurat tam pracuje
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


def chronione() -> frozenset[int]:
    """Porty Kamila na tym komputerze: serwer narzędzi, most przeglądarki i DevTools jego okna przeglądarki."""
    chron_port(ustawienia().przegladarka_most)
    porty = set(_chronione)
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
    return (folder_zespolu(praca) or praca).name  # zgody na sieć są wspólne dla zespołu


def adresy(praca: Path) -> list[str]:
    """Adresy `nazwa:port`, na które właściciel zgodził się dla tego folderu zespołu."""
    return _zgody_sieci().get(_zespol_folderu(praca), []) if siec_lokalna() else []


def dodaj_adres(praca: Path, adres: str) -> str:
    """Zapisuje zgodę na `nazwa:port` (postać z `komputer_siec.klucz`); zwraca zapisany adres."""
    host, port = komputer_siec.host_port(adres)
    k = komputer_siec.klucz(host, port)
    with _zgody_blokada:
        d = _zgody_sieci()
        lista = d.setdefault(_zespol_folderu(praca), [])
        if k not in lista:
            if len(lista) >= MAX_ADRESOW:
                raise ValueError(f"zespół ma już {MAX_ADRESOW} dozwolonych adresów; najpierw cofnij niepotrzebne")
            lista.append(k)
            _zapisz_zgody(d)
    return k


def cofnij_adres(praca: Path, adres: str) -> bool:
    host, port = komputer_siec.host_port(adres)
    k = komputer_siec.klucz(host, port)
    with _zgody_blokada:
        d = _zgody_sieci()
        if k not in d.get(_zespol_folderu(praca), []):
            return False
        d[_zespol_folderu(praca)].remove(k)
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
    return [str(exe), "-I", "-B"], sorted(korzenie), [exe, exe.resolve()]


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


def _node() -> Node | None:
    """Node i npm z tego komputera (gdy są). Do piaskownicy wpuszczamy tylko ich własne katalogi."""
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
    return Node(node, npm, npx, tuple(sorted(katalogi)))


def profil(
    praca: Path,
    tmp: Path,
    odczyt: list[Path],
    programy: list[Path],
    *,
    port: int | None = None,
    powloka: bool = False,
    zespol: Path | None = None,
) -> str:
    """Reguły piaskownicy: domyślnie wszystko zabronione. `port`: jedyny dozwolony adres sieci (pośrednik na
    127.0.0.1); `powloka`: wolno uruchamiać programy systemowe (bez listy ZAKAZANE) i programy z folderu zespołu;
    `zespol`: folder zespołu tylko do odczytu, gdy `praca` to folder rozmowy prywatnej albo zamkniętej. Bez plików
    ostatniego zlecenia zespołu (`CUDZE`): to załączniki i wyniki z innego wątku."""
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
    else:
        wykonanie = f"(allow process-exec {exe})\n"
    siec = f'(allow network-outbound (remote tcp "localhost:{int(port)}"))\n' if port else ""
    cudze = f"(deny file-read* {' '.join(f'(subpath {_q(zespol / c)})' for c in CUDZE)})\n" if zespol else ""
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
(allow file-write* (literal "/dev/null"))
(allow file-ioctl (literal "/dev/null"))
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


class _Wyjscie:
    """Wyjście programu: trzymamy początek i koniec, środek od razu znika. Program, który pisze bez końca, zająłby
    inaczej pamięć serwera Kamila, a limit pamięci programu tego nie widzi."""

    BRZEG = 64 * 1024  # więcej niż MAX_WYJSCIE znaków, także gdy każdy zajmuje cztery bajty

    def __init__(self) -> None:
        self.poczatek = self.koniec = b""
        self.pominiete = 0

    def czytaj(self, strumien) -> None:
        while kawalek := strumien.read1(self.BRZEG):
            brak = self.BRZEG - len(self.poczatek)
            self.poczatek += kawalek[:brak]
            koniec = self.koniec + kawalek[brak:]
            self.pominiete += max(0, len(koniec) - self.BRZEG)
            self.koniec = koniec[-self.BRZEG :]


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


def _rozmiar(*katalogi: Path) -> int:
    """Zajęte miejsce (bloki na dysku) bez podążania za dowiązaniami."""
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
                    if e.is_dir(follow_symlinks=False) and not e.is_junction():
                        stos.append(Path(e.path))
        except OSError:
            continue
    return suma


def _shim(bin_: Path, nazwa: str, tresc: str) -> None:
    p = bin_ / nazwa
    p.write_text(f"#!/bin/sh\n{tresc}\n", encoding="utf-8")
    p.chmod(0o755)


def _shimy(tmp: Path, praca: Path, pip: Path | None, node: Node | None) -> Path:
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


def _srodowisko(
    praca: Path,
    tmp: Path,
    do_watku: Path,
    znacznik: str,
    port: int | None,
    pip: Path | None,
    bez_ochrony: bool = False,
) -> dict:
    """Zmienne środowiska programu: tylko to, czego potrzebuje praca. Bez kluczy, tokenów i ścieżek spoza piaskownicy."""
    pakiety = praca / PAKIETY
    jezyk = "C.UTF-8" if pamiec_procesow.LINUX else "pl_PL.UTF-8"  # obraz serwera nie ma polskich ustawień regionalnych
    python = os.pathsep.join([*(str(k / "python") for k in _pakiety(praca)), *([str(pip)] if pip else [])])
    programy = [str(k / x / "bin") for k in _pakiety(praca) for x in ("python", "npm")]
    env = {
        "HOME": str(praca),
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
    if bez_ochrony:
        env["PYTHONPATH"] = env["KAMIL_PYTHONPATH"] = str(pip or "")
        env["KAMIL_NA_KONCU"] = os.pathsep.join([str(pakiety / "python"), *_moduly(praca)])
    if komputer_windows.WINDOWS:
        return komputer_windows.srodowisko(env, praca, tmp, _pakiety(praca), bez_ochrony)
    return env


def _dobij(znacznik: str) -> None:
    """Procesy programu, które wyszły z grupy (np. setsid), znajdujemy po znaczniku w środowisku i kończymy."""
    # bubblewrap ma własną listę procesów, a Windows obiekt zadania: wszystkie kończą się razem z programem
    if pamiec_procesow.LINUX or komputer_windows.WINDOWS:
        return
    try:
        out = subprocess.run(  # noqa: S603
            ["/bin/ps", "-axwwE", "-o", "pid=,command="], capture_output=True, text=True, timeout=10, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return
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
    bez_ochrony: bool = False  # tylko Windows i tylko po zgodzie człowieka na karcie
    zespol: Path | None = None  # czyje zgody na sieć, gdy `praca` to czysty folder programu bez ochrony
    znacznik: str = field(default_factory=lambda: secrets.token_hex(8))
    proc: subprocess.Popen | komputer_windows.Program | None = None
    zatrzymaj: threading.Event = field(default_factory=threading.Event)
    za_duzo_pamieci: int = 0
    zamkniete_wczesniej: int = field(default_factory=pamiec_procesow.zamkniete_z_braku_pamieci)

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
        posrednik = (
            komputer_siec.Posrednik(
                dozwolone=frozenset(adresy(self.zespol or self.praca)), chronione=chronione(), gniazdo=linux
            )
            if self.siec
            else None
        )
        start = time.monotonic()
        przekroczony = miejsce = False
        zamkniete: komputer_linux.Piaskownica | komputer_windows.Piaskownica | None = None
        try:
            if posrednik is not None:
                posrednik.__enter__()
            _shimy(tmp, self.praca, pip, node)
            wewnatrz = przygotuj(tmp)
            dodatkowe = list(node.katalogi) if node else []
            exe_node = [node.node] if node else []
            czytane, uruchamiane = [*odczyt, *dodatkowe], [*programy, *exe_node]
            zespol = folder_zespolu(self.praca)
            port = posrednik.port if posrednik else None
            argv: list[str] = []
            if windows:
                zamkniete = komputer_windows.Piaskownica(
                    self.praca,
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
                ).__enter__()
                port = komputer_linux.PORT if posrednik else None
                argv = pamiec_procesow.ustepujace(
                    [NICE, "-n", "10", *zamkniete.argv(wewnatrz)], pamiec_procesow.USTEPUJE_PROGRAM
                )
            else:
                regulki = profil(self.praca, tmp, czytane, uruchamiane, port=port, powloka=self.powloka, zespol=zespol)
                argv = [NICE, "-n", "10", SANDBOX_EXEC, "-p", regulki, *wewnatrz]
            env = _srodowisko(self.praca, tmp, self.do_watku, self.znacznik, port, pip, self.bez_ochrony)
            # Folder już ponad limitem: wolno sprzątać, ale nie dokładać więcej niż 16 MB.
            limit_bajtow = max(limit_miejsca(), _rozmiar(self.praca) + 16 * 1024 * 1024)
            if isinstance(zamkniete, komputer_windows.Piaskownica):
                self.proc = zamkniete.start(wewnatrz, env)
            else:
                self.proc = subprocess.Popen(  # noqa: S603 - stałe argv, treść modelu tylko w plikach w piaskownicy
                    argv,
                    cwd=self.praca,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    pass_fds=zamkniete.fds if zamkniete else (),
                )
            wyjscie = _Wyjscie()
            czytnik = threading.Thread(target=wyjscie.czytaj, args=(self.proc.stdout,), daemon=True)
            czytnik.start()
            straznik = threading.Thread(target=self._pilnuj_pamieci, args=(self.proc,), daemon=True)
            straznik.start()
            koniec = start + self.limit_s
            nastepny_pomiar = 0.0
            while self.proc.poll() is None:
                teraz = time.monotonic()
                if teraz >= koniec:
                    przekroczony = True
                    break
                if self.zatrzymaj.is_set():
                    break
                if teraz >= nastepny_pomiar:
                    t0 = time.monotonic()
                    if _rozmiar(self.praca, tmp) > limit_bajtow:
                        miejsce = True
                        break
                    nastepny_pomiar = time.monotonic() + max(3.0, 10 * (time.monotonic() - t0))
                time.sleep(0.1)
            if self.proc.poll() is None:
                self._zabij()
            self.proc.wait()
            straznik.join(15)
            _dobij(self.znacznik)
            czytnik.join(5)
            rc = self.proc.returncode
            out = wyjscie.poczatek + wyjscie.koniec
        finally:
            if self.proc is not None and self.proc.returncode is None:
                self._zabij()
                _dobij(self.znacznik)
            if zamkniete is not None:
                zamkniete.__exit__()
            if posrednik is not None:
                posrednik.zamknij()
            komputer_windows.usun(tmp) if windows else shutil.rmtree(tmp, ignore_errors=True)
        tekst = out.decode("utf-8", "replace").replace(str(self.praca) + os.sep, "").replace(str(self.praca), ".")
        if windows:
            tekst = tekst.replace("\r\n", "\n")
        return Wynik(
            rc,
            _przytnij(tekst, wyjscie.pominiete),
            round(time.monotonic() - start, 1),
            przekroczony_czas=przekroczony,
            przekroczone_miejsce=miejsce,
            przekroczona_pamiec=self.za_duzo_pamieci,
            zamkniety_przez_system=rc in (137, -9)
            and pamiec_procesow.zamkniete_z_braku_pamieci() > self.zamkniete_wczesniej,
            limit_s=self.limit_s,
            hosty=list(posrednik.hosty) if posrednik else [],
            odmowy=list(posrednik.odmowy) if posrednik else [],
        )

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


# Programy na pierwszym planie w jednym folderze zespołu idą po kolei: `do_watku/` i `zalaczniki/` to stałe miejsca,
# więc drugie zlecenie w tej samej chwili wyczyściłoby pierwszemu pliki.
_foldery: dict[Path, threading.Lock] = {}
_polozone: dict[Path, dict[str, tuple[int, ...]]] = {}  # folder -> załącznik -> skąd i w jakiej wersji
_foldery_blokada = threading.Lock()


def _folder(praca: Path) -> threading.Lock:
    with _foldery_blokada:
        return _foldery.setdefault(praca, threading.Lock())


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
        if not w_tle(praca):  # zadanie w tle innego zlecenia może jeszcze czytać swoje załączniki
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
        komputer_windows.usun(czysty)


def uruchom(
    kod: str,
    praca: Path,
    *,
    zalaczniki: Path | tuple[Path, ...] | None = None,
    wyniki: Path | None = None,
    siec: bool | None = None,
    bez_ochrony: bool = False,
    pliki: Path | None = None,
) -> Wynik:
    """Uruchom kod w Pythonie w folderze `praca`. Załączniki zlecenia kopiujemy do `zalaczniki/`, a pliki, które
    program zapisze w `do_watku/`, przenosimy do `wyniki` (katalog gotowych plików zlecenia) i zwracamy w
    `Wynik.pliki`.

    Gotowe pliki tego zlecenia (z wcześniejszych uruchomień i z narzędzi plików) wracają na czas programu do
    `do_watku/`: kolejny krok czyta arkusz z poprzedniego tam, gdzie go zapisał. W `Wynik.pliki` są tylko pliki nowe
    albo zmienione. Folder zespołu zostaje między zleceniami, więc `do_watku/` czyścimy przed każdym uruchomieniem:
    pliki innego zlecenia nie trafią do tego wątku.

    `bez_ochrony`: na Windowsie po zgodzie człowieka na ten program; limity zostają, piaskownicy nie ma. Program
    rusza wtedy w czystym folderze, a z folderu zespołu ma tylko `pliki`: kopię tego, co człowiek widział na karcie."""
    _wymagaj(bez_ochrony)
    zespol = praca.resolve()
    with _miejsce(praca, bez_ochrony, pliki) as praca:
        do_watku = praca / DO_WATKU
        polecenie, _, _ = _interpreter()

        def przygotuj(tmp: Path) -> list[str]:
            skrypt = tmp / "skrypt.py"
            skrypt.write_text(kod, encoding="utf-8")
            start_py = tmp / "start.py"
            pakiety = [str(k / "python") for k in _pakiety(praca)]
            if komputer_windows.WINDOWS:
                start = komputer_windows.start_programu(tmp, skrypt, pakiety, bez_ochrony)
            else:
                start = START.format(cpu=LIMIT_S + 5, plik=MAX_PLIK, skrypt=str(skrypt), pakiety=pakiety)
            start_py.write_text(start, encoding="utf-8")
            return [*polecenie, str(start_py)]

        wolno = internet() if siec is None else siec
        przebieg = _Przebieg(
            praca, do_watku, LIMIT_S, powloka=False, siec=wolno, bez_ochrony=bez_ochrony, zespol=zespol
        )
        with _folder(praca):
            _czysty_do_watku(do_watku)
            wczesniej = _przywroc(wyniki, do_watku) if wyniki is not None else {}
            _przygotuj_folder(praca, zalaczniki)
            w = przebieg.wykonaj(przygotuj)
            zostalo = _nazwy(do_watku)
            w.pliki = _oddaj(do_watku, wyniki, wczesniej, w.robocze) if wyniki is not None else []
            if wyniki is not None and w.kod_wyjscia == 0:  # przerwany program mógł usunąć plik, zanim zapisał nowy
                w.wycofane = _wycofaj(zostalo, wyniki, wczesniej)
            w.uwagi = _sprawdz(w.pliki, praca)  # w blokadzie: inne zlecenie nie podmieni w tym czasie załączników
        return w


def _skrypt_powloki(polecenie: str, tmp: Path, limit_s: int, praca: Path) -> list[str]:
    """Polecenie w pliku, z limitami ustawionymi przed nim (twarde: program ich nie podniesie)."""
    if komputer_windows.WINDOWS:
        return komputer_windows.skrypt_powloki(polecenie, tmp, praca, _polecenia(_pip(), _node()))
    s = tmp / "polecenie.sh"
    s.write_text(
        f"ulimit -t {limit_s + 5} 2>/dev/null\nulimit -f {MAX_PLIK // 1024} 2>/dev/null\n{polecenie}\n",
        encoding="utf-8",
    )
    return [POWLOKA, "--noprofile", "--norc", str(s)]


def powloka(
    polecenie: str,
    praca: Path,
    *,
    zalaczniki: Path | tuple[Path, ...] | None = None,
    wyniki: Path | None = None,
    siec: bool | None = None,
    bez_ochrony: bool = False,
    pliki: Path | None = None,
) -> Wynik:
    """Polecenie powłoki (bash, a na Windowsie PowerShell) w folderze `praca`, z tymi samymi zasadami plików co
    `uruchom`."""
    _wymagaj(bez_ochrony)
    zespol = praca.resolve()
    with _miejsce(praca, bez_ochrony, pliki) as praca:
        do_watku = praca / DO_WATKU
        wolno = internet() if siec is None else siec
        przebieg = _Przebieg(praca, do_watku, LIMIT_S, powloka=True, siec=wolno, bez_ochrony=bez_ochrony, zespol=zespol)
        with _folder(praca):
            _czysty_do_watku(do_watku)
            wczesniej = _przywroc(wyniki, do_watku) if wyniki is not None else {}
            _przygotuj_folder(praca, zalaczniki)
            w = przebieg.wykonaj(lambda tmp: _skrypt_powloki(polecenie, tmp, LIMIT_S, praca))
            zostalo = _nazwy(do_watku)
            w.pliki = _oddaj(do_watku, wyniki, wczesniej, w.robocze) if wyniki is not None else []
            if wyniki is not None and w.kod_wyjscia == 0:  # przerwany program mógł usunąć plik, zanim zapisał nowy
                w.wycofane = _wycofaj(zostalo, wyniki, wczesniej)
            w.uwagi = _sprawdz(w.pliki, praca)  # w blokadzie: inne zlecenie nie podmieni w tym czasie załączników
        return w


# --- zadania w tle ----------------------------------------------------------------------------------------------------
@dataclass
class ZadanieWTle:
    id: str
    opis: str
    praca: Path
    przebieg: _Przebieg
    start: float = field(default_factory=time.monotonic)
    wynik: Wynik | None = None

    @property
    def katalog(self) -> Path:
        return self.praca / W_TLE / self.id


_w_tle: dict[str, ZadanieWTle] = {}
_w_tle_blokada = threading.Lock()


def w_tle(praca: Path) -> list[ZadanieWTle]:
    """Zadania w tle tego folderu, które jeszcze trwają."""
    praca = praca.resolve()
    with _w_tle_blokada:
        return [z for z in _w_tle.values() if z.praca == praca and z.wynik is None]


def uruchom_w_tle(
    polecenie: str,
    praca: Path,
    po_koncu: Callable[[ZadanieWTle], None],
    *,
    opis: str = "",
    zalaczniki: Path | tuple[Path, ...] | None = None,
    siec: bool | None = None,
    limit_s: int | None = None,
) -> ZadanieWTle:
    """Polecenie powłoki w tle (do LIMIT_W_TLE_S). Pliki z `$DO_WATKU` (osobny katalog zadania) lądują po końcu
    w `wynik.pliki`, a `po_koncu(zadanie)` woła wątek zadania, także po błędzie i po przekroczeniu limitu."""
    _wymagaj_piaskownicy()
    praca = praca.resolve()
    if len(trwa := w_tle(praca)) >= MAX_W_TLE:
        lista = "; ".join(f"„{z.opis}” (id {z.id}, od {int(time.monotonic() - z.start) // 60} min)" for z in trwa)
        raise RuntimeError(
            f"w tle działają już {MAX_W_TLE} zadania: {lista}. Wynik każdego sam wróci do jego wątku. Gdy któreś jest "
            "już niepotrzebne, zatrzymaj je (powloka_zatrzymaj z jego id) i uruchom to; inaczej uruchom bez w_tle "
            f"(do {LIMIT_S} s) albo podziel pracę na krótsze kroki."
        )
    _sprzataj_w_tle(praca)
    id_ = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
    k = praca / W_TLE / id_
    do_watku = k / DO_WATKU
    _wlasny_katalog(praca, do_watku)
    wynik = _wlasny_katalog(praca, k / WYNIK_W_TLE)
    with _folder(praca):
        _przygotuj_folder(praca, zalaczniki)
    limit = int(limit_s or LIMIT_W_TLE_S)
    przebieg = _Przebieg(praca, do_watku, limit, powloka=True, siec=internet() if siec is None else siec)
    z = ZadanieWTle(id_, (opis or polecenie).strip()[:200], praca, przebieg)
    with _w_tle_blokada:
        _w_tle[id_] = z

    def praca_w_tle() -> None:
        try:
            w = przebieg.wykonaj(lambda tmp: _skrypt_powloki(polecenie, tmp, limit, praca))
            _wlasny_katalog(praca, wynik)
            w.pliki = [x for x in _oddaj(do_watku, wynik, robocze=w.robocze) if x.name != WYJSCIE_W_TLE]
            w.uwagi = _sprawdz(w.pliki, praca)
        except Exception as e:
            log.exception("zadanie w tle %s", id_)
            w = Wynik(None, f"Zadanie nie ruszyło: {type(e).__name__}", round(time.monotonic() - z.start, 1))
        try:
            wyjscie = _wlasny_katalog(praca, wynik) / WYJSCIE_W_TLE
            wyjscie.unlink(missing_ok=True)  # program mógł tu zostawić dowiązanie do pliku człowieka
            wyjscie.write_text(opis_wyniku(w), encoding="utf-8")
        except OSError:
            log.exception("wyjście zadania w tle %s", id_)
        z.wynik = w
        try:
            po_koncu(z)
        except Exception:
            log.exception("po końcu zadania w tle %s", id_)
        finally:
            with _w_tle_blokada:
                _w_tle.pop(id_, None)

    threading.Thread(target=praca_w_tle, name=f"komputer-w-tle-{id_}", daemon=True).start()
    return z


def _sprzataj_w_tle(praca: Path) -> None:
    """Katalogi zadań w tle starsze niż tydzień (trwające zostają)."""
    trwa = {z.id for z in w_tle(praca)}
    granica = time.time() - TRZYMAJ_W_TLE_S
    k = praca / W_TLE
    if not k.is_dir() or _podmieniony(k):
        return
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
        f" Gotowe pliki ({pliki}) pójdą do wątku razem z Twoją odpowiedzią; nie wysyłaj ich drugi raz." if pliki else ""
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


def _przywroc(z: Path, do: Path) -> dict[str, tuple[int, int]]:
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
            shutil.copy2(p, cel)
            stan[p.name] = _stan(cel)
    return stan


def _oddaj(
    z: Path,
    do: Path,
    wczesniej: dict[str, tuple[int, int]] | None = None,
    robocze: list[str] | None = None,
) -> list[Path]:
    """Przenieś nowe i zmienione pliki z do_watku/ do katalogu wyników zlecenia (bez podkatalogów i dowiązań).
    Niezmienione kopie plików z wcześniejszych kroków tylko usuwamy: oryginał już jest w wynikach. Pliki robocze
    (`roboczy`) idą do `.robocze/` obok wyników, a ich nazwy do listy `robocze`: do wątku nie trafiają."""
    wczesniej = wczesniej or {}
    gotowe: list[Path] = []
    if not z.is_dir() or _podmieniony(z):
        return gotowe
    for p in sorted(z.iterdir()):
        if p.is_symlink() or not p.is_file() or p.name.startswith("."):
            continue
        if p.name in wczesniej and _stan(p) == wczesniej[p.name]:
            p.unlink()
            continue
        if roboczy(p.name):
            (do / ROBOCZE).mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), do / ROBOCZE / p.name)
            if robocze is not None:
                robocze.append(p.name)
            continue
        if len(gotowe) >= MAX_DO_WATKU:
            break
        do.mkdir(parents=True, exist_ok=True)
        cel = do / p.name
        shutil.move(str(p), cel)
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
    `.robocze/`, więc pomyłkę da się cofnąć, a usunięty roboczy znika. Zwraca nazwy wycofanych gotowych plików."""
    wycofane: list[str] = []
    for nazwa in sorted(set(wczesniej) - zostalo):
        gotowy, roboczy_ = do / nazwa, do / ROBOCZE / nazwa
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
                "ekran_otworz, a polecenie PowerShella poza piaskownicą przez windows_polecenie (zmiany właściciel "
                "zatwierdza na karcie)."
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
            "ekran_otworz, a polecenie poza piaskownicą przez mac_polecenie (właściciel zatwierdza je na karcie)."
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


def opis_wyniku(w: Wynik) -> str:
    czesci = []
    if w.przekroczony_czas:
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
    czesci.append(f"Wyjście ({w.czas_s} s):\n{w.wyjscie.strip() or '(puste)'}")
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
            "Do wątku pójdą pliki: "
            + ", ".join(p.name for p in w.pliki)
            + ". Trafią tam razem z Twoją odpowiedzią; nie wklejaj ich treści. Człowiek ma dostać tylko to, o co "
            f"prosił: obraz do własnego sprawdzenia albo starszą wersję usuń z {DO_WATKU}/, wtedy nie pójdzie."
        )
    if w.wycofane:
        czesci.append(
            f"Usunięte z {DO_WATKU}/, więc do wątku nie pójdą: "
            + ", ".join(w.wycofane)
            + f". Gdy któryś ma jednak pójść, zapisz go w {DO_WATKU}/ jeszcze raz (kopia czeka tam w następnym kroku)."
        )
    if w.uwagi:
        czesci.append("Do poprawy przed oddaniem:\n" + "\n".join(w.uwagi))
    if w.robocze:
        czesci.append(
            "Pliki robocze zostały u Ciebie, do wątku nie pójdą: "
            + ", ".join(w.robocze)
            + ". Następny krok dalej je widzi w do_watku/."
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
