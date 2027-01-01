"""Instalacja oficjalnych programów dostawców AI (Claude Code, Codex, Antigravity CLI) w katalogu Kamila.

W aplikacji na komputer człowiek nie ma Terminala ani menedżerów pakietów: Kamil sam pobiera program dostawcy z jego
oficjalnego źródła, sprawdza sumę kontrolną opublikowaną przez dostawcę i zapisuje go w `katalog_cli/bin`. Niczego nie
dopisuje do PATH ani do plików powłoki. Programy nie są dołączone do aplikacji (to nie nasze programy, każdy pobiera je
sam ze źródła dostawcy).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import os
import platform
import re
import shutil
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path

log = logging.getLogger(__name__)

CLAUDE_BAZA = "https://downloads.claude.ai/claude-code-releases"
CODEX_WYDANIE = "https://api.github.com/repos/openai/codex/releases/latest"
# Program i biblioteka, przez którą z nim rozmawiamy (microsoft-copilot-sdk), muszą być z tej samej pary: inna wersja
# odmawia połączenia. Wersję podaje biblioteka, zgodności pilnuje test_instalacja.py.
COPILOT_WERSJA = "1.0.129"
COPILOT_WYDANIE = f"https://api.github.com/repos/github/copilot-cli/releases/tags/v{COPILOT_WERSJA}"
# xAI nie publikuje sum kontrolnych, więc wersja jest stała, a sumy policzone przez nas z plików pobranych z x.ai
# (22.12.2026). Nowa wersja = nowe sumy i test, bo rozmawiamy z programem jego formatem zdarzeń.
GROK_WERSJA = "1.0.116"
GROK_BAZA = "https://x.ai/cli"
GROK_SUMY = {
    ("darwin", "arm64"): ("macos-aarch64", "f9a61bb280d4f9995055986ff31d7f802fd4877d65fd4082e12a98c87d6e080f"),
    ("darwin", "x64"): ("macos-x86_64", "c45c677101be90cc6880560342a3bd8de07d7b4672ca94e06f07e08665d8c946"),
    ("linux", "arm64"): ("linux-aarch64", "a6ca2d0d93579b4f035037e791e0c2079929a4c905ce61a6fe037ce82636f07c"),
    ("linux", "x64"): ("linux-x86_64", "96b7d436d7405eb8b4da5ad5fd9f97c900b8d63175682aa41db119a5ec1c29c0"),
    ("windows", "x64"): ("windows-x86_64.exe", "e99f48bc783ee5e0e1f07bb8be2b2501b95f51a877d8b62f21669f4a05940310"),
}
# Cursor: od 30.11.2026 ten sam program w wersji 2.x, logowanie kontem Cursora (providers/cursor.py). Sumy policzone przez
# nas z plików pobranych z x.ai (28.12.2026). Nowa wersja = nowe sumy i ponowna próba zamknięcia narzędzi.
CURSOR_WERSJA = "2.0.30"
CURSOR_SUMY = {
    ("darwin", "arm64"): ("macos-aarch64", "c540a71ae0539bf6034e53a092297fef7ad11afe283ae9f360566bc37a5ccb5c"),
    ("darwin", "x64"): ("macos-x86_64", "17164b6a7ad22da66d9d4e34545471136b4da0955f654f4413454e1c88e2353c"),
    ("linux", "arm64"): ("linux-aarch64", "4206a2e45693e1f7514729f451a1142b3881e929be551e41a5bcc9e9c9d23fea"),
    ("linux", "x64"): ("linux-x86_64", "7e4411b49dbf6d89a1dac104220e8fb6fd37c19b6d65397fbf16756db287db95"),
    ("windows", "x64"): ("windows-x86_64.exe", "7fa7e9116eca2b256e82bb7f980af69d4621f0f5fd1cfb12aa53db9e1b4195ec"),
}
# Antigravity CLI (Gemini). Wersja stała, sumy z manifestów Google (28.12.2026): narzędzia zamykamy ustawieniami tego
# programu, więc nowa wersja = nowe sumy i ponowna próba zamknięcia.
AGY_WERSJA = "1.6.4"
AGY_BAZA = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.6.4-4620199824064512"
AGY_SUMY = {
    ("darwin", "arm64"): (
        "darwin-arm/cli_mac_arm64.tar.gz",
        "e250fdfbb7203499e66f1516668378a42695ce4500808cfc2bed571579c0f567"
        "d66fd7918c60782021685642cf4ac1ccb371f8785e5b3c69b6ea97b6b43c31e9",
    ),
    ("darwin", "x64"): (
        "darwin-x64/cli_mac_x64.tar.gz",
        "722eef2cb110c311eda0ea161cc87234d87591f52c3af3c87f4f1c64071fd4cb"
        "cf273ac4f4670f06d2f17dfc2dfaa493c0eccf3b672d58e97453da4eddc68d3e",
    ),
    ("linux", "arm64"): (
        "linux-arm/cli_linux_arm64.tar.gz",
        "4ccca64dd7eb8aafcc0513350f4d7f3b46c71c2a71751eca329a0c492b4c59fe"
        "627d9e741786dcba0fb02c70143747392eb1380573ce0629690868afee409265",
    ),
    ("linux", "x64"): (
        "linux-x64/cli_linux_x64.tar.gz",
        "ec5844c3130cd78b9ccdb10ec9bf6f6ec960933b4cc3efe7c23c6a80b4635591"
        "d2a4b3cc9d8e25c5afe0b60adddca3452cbea67112bade42f09240ad5e1d3272",
    ),
    ("windows", "x64"): (
        "windows-x64/cli_windows_x64.exe",
        "23a63ac81eac53b55b62f41638b684a38c80a961a875999e71a14279e6e33858"
        "2264a270c1fa09871006522839c3af8dd1e22a980f14e6e6728c90fced14bb2c",
    ),
}
LIMIT_S = 30  # tyle ciszy na łączu uznajemy za zerwane połączenie (nie czas całego pobierania)
MAX_ROZMIAR = 800 * 1024 * 1024
KAWALEK = 256 * 1024
# Kto pobiera program, może tu podać funkcję (pobrane bajty, rozmiar całości albo None): okno pokazuje z tego postęp.
POSTEP: ContextVar[Callable[[int, int | None], None] | None] = ContextVar("postep_pobierania", default=None)


class BladInstalacji(Exception):
    pass


def _system() -> tuple[str, str]:
    """(system, architektura): darwin|linux|windows, arm64|x64."""
    s = platform.system().lower()
    m = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(m)
    if s not in ("darwin", "linux", "windows") or arch is None or (s == "windows" and arch != "x64"):
        raise BladInstalacji(f"Ten system ({platform.system()} {platform.machine()}) nie jest jeszcze obsługiwany.")
    return s, arch


def _pobierz(url: str, *, limit: int = MAX_ROZMIAR) -> bytes:
    if not url.startswith("https://"):
        raise BladInstalacji("Adres pobierania musi być https.")
    req = urllib.request.Request(url, headers={"User-Agent": "openkamil-instalator"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=LIMIT_S) as r:  # noqa: S310 (tylko https, sprawdzone wyżej)
        naglowek = r.headers.get("Content-Length") or ""
        calosc = int(naglowek) if naglowek.isdigit() else None
        # Małe pliki (numer wersji, sumy kontrolne) mają własny limit i do postępu się nie liczą.
        postep = POSTEP.get() if limit == MAX_ROZMIAR else None
        bufor, pobrane = io.BytesIO(), 0
        while pobrane <= limit and (kawalek := r.read(min(KAWALEK, limit + 1 - pobrane))):
            pobrane += bufor.write(kawalek)
            if postep is not None:
                postep(pobrane, calosc)
    if pobrane > limit:
        raise BladInstalacji("Pobrany plik jest większy niż oczekiwano.")
    if calosc is not None and pobrane < calosc:  # zerwane łącze wygląda tu jak zwykły koniec pliku
        raise ConnectionResetError(f"przerwane pobieranie: {pobrane} z {calosc} B")
    return bufor.getvalue()


def _sprawdz(dane: bytes, algorytm: str, oczekiwana: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}|[0-9a-f]{128}", oczekiwana or ""):
        raise BladInstalacji("Dostawca nie podał poprawnej sumy kontrolnej.")
    if hashlib.new(algorytm, dane).hexdigest() != oczekiwana:
        raise BladInstalacji("Suma kontrolna pobranego programu się nie zgadza. Przerywam instalację.")


def _z_tar(dane: bytes, nazwa: str) -> bytes:
    with tarfile.open(fileobj=io.BytesIO(dane), mode="r:gz") as t:
        for czlon in t.getmembers():
            if czlon.isfile() and Path(czlon.name).name == nazwa:
                f = t.extractfile(czlon)
                if f is not None:
                    return f.read()
    raise BladInstalacji(f"W archiwum dostawcy nie ma pliku {nazwa}.")


def _z_zip(dane: bytes, nazwa: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(dane)) as t:
        for czlon in t.infolist():
            if not czlon.is_dir() and Path(czlon.filename).name == nazwa:
                return t.read(czlon)
    raise BladInstalacji(f"W archiwum dostawcy nie ma pliku {nazwa}.")


def _z_wydania(wydanie: dict, repo: str, plik: str, nazwa: str) -> bytes:
    """Jeden plik z wydania na GitHubie, ze sprawdzoną sumą z wydania. `nazwa`: program dla człowieka."""
    zasob = next((a for a in wydanie.get("assets", []) if a.get("name") == plik), None)
    if zasob is None:
        raise BladInstalacji(f"Nie znalazłem programu {nazwa} dla tego systemu.")
    url = zasob.get("browser_download_url", "")
    if not url.startswith(f"https://github.com/{repo}/releases/download/"):
        raise BladInstalacji(f"Nieoczekiwany adres programu {nazwa}.")
    dane = _pobierz(url)
    _sprawdz(dane, "sha256", (zasob.get("digest") or "").removeprefix("sha256:"))
    return dane


def copilot() -> bytes:
    s, arch = _system()
    plik = f"copilot-{'win32' if s == 'windows' else s}-{arch}." + ("zip" if s == "windows" else "tar.gz")
    wydanie = json.loads(_pobierz(COPILOT_WYDANIE, limit=5_000_000))
    dane = _z_wydania(wydanie, "github/copilot-cli", plik, "GitHub Copilot")
    return _z_zip(dane, "copilot.exe") if s == "windows" else _z_tar(dane, "copilot")


def grok() -> bytes:
    plik, suma = GROK_SUMY[_system()]
    dane = _pobierz(f"{GROK_BAZA}/grok-{GROK_WERSJA}-{plik}")
    _sprawdz(dane, "sha256", suma)
    return dane


def cursor() -> bytes:
    plik, suma = CURSOR_SUMY[_system()]
    dane = _pobierz(f"{GROK_BAZA}/unified/agent-host-{CURSOR_WERSJA}-{plik}")
    _sprawdz(dane, "sha256", suma)
    return dane


def claude() -> bytes:
    s, arch = _system()
    wersja = _pobierz(f"{CLAUDE_BAZA}/latest", limit=100).decode().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+[0-9A-Za-z.\-]*", wersja):
        raise BladInstalacji("Serwer Claude nie podał wersji programu (może niedostępny w tym kraju).")
    manifest = json.loads(_pobierz(f"{CLAUDE_BAZA}/{wersja}/manifest.json", limit=1_000_000))
    plat = f"{'win32' if s == 'windows' else s}-{arch}"
    wpis = manifest.get("platforms", {}).get(plat) or {}
    plik = "claude.exe" if s == "windows" else "claude"
    if wpis.get("binary", plik) != plik:
        raise BladInstalacji("Nieoczekiwany plik programu Claude.")
    suma = wpis.get("checksum", "")
    dane = _pobierz(f"{CLAUDE_BAZA}/{wersja}/{plat}/{plik}")
    _sprawdz(dane, "sha256", suma)
    return dane


def _cel_codex() -> tuple[str, str]:
    s, arch = _system()
    return s, {
        ("darwin", "arm64"): "aarch64-apple-darwin",
        ("darwin", "x64"): "x86_64-apple-darwin",
        ("linux", "arm64"): "aarch64-unknown-linux-musl",
        ("linux", "x64"): "x86_64-unknown-linux-musl",
        ("windows", "x64"): "x86_64-pc-windows-msvc",
    }[(s, arch)]


def _z_wydania_codex(nazwa: str, wydanie: dict | None = None) -> bytes:
    """Jeden plik z wydania Codex (np. `codex-package-<cel>.tar.gz`), ze sprawdzoną sumą z wydania."""
    wydanie = wydanie or json.loads(_pobierz(CODEX_WYDANIE, limit=5_000_000))
    return _z_wydania(wydanie, "openai/codex", nazwa, "Codex")


# Pełna paczka Codex w tym samym układzie co oficjalna instalacja (npm): bin/codex z programami obok siebie
# (codex-code-mode-host do narzędzi, w tym czytania stron), codex-path (rg) i codex-resources (na Windows programy
# piaskownicy: codex-command-runner, codex-windows-sandbox-setup). Codex sam znajduje je przez codex-package.json.
# Sam plik `codex` bez reszty odpowiada, że „narzędzie przeglądania się nie uruchomiło” (sprawdzone na żywo, 0.177).
KATALOG_PAKIETOW = "pakiety"
DOZWOLONE_W_PAKIECIE = ("bin/", "codex-path/", "codex-resources/", "codex-package.json")
POMIJANE_W_PAKIECIE = ("codex-resources/voice/",)  # rozmowy głosowe: Kamil ich nie używa (oszczędza ~50 MB)


def _wersja(nazwa: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", nazwa)[:4])


def pakiet_codex(katalog_cli: Path) -> Path | None:
    """Program `codex` z najnowszej kompletnej paczki w `katalog_cli/pakiety`, albo None."""
    baza = Path(katalog_cli) / KATALOG_PAKIETOW
    kandydaci = sorted(baza.glob("codex-[0-9]*"), key=lambda p: _wersja(p.name), reverse=True) if baza.is_dir() else []
    for k in kandydaci:
        try:
            opis = json.loads((k / "codex-package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        wejscie = k / str(opis.get("entrypoint", ""))
        if opis.get("entrypoint") and wejscie.is_file() and wejscie.resolve().is_relative_to(k.resolve()):
            return wejscie
    return None


def _rozpakuj_pakiet(archiwum: bytes, cel: Path) -> None:
    """Tylko zwykłe pliki i katalogi z dozwolonych miejsc paczki: bez dowiązań, ścieżek bezwzględnych i „..”."""
    with tarfile.open(fileobj=io.BytesIO(archiwum), mode="r:gz") as t:
        for czlon in t.getmembers():
            nazwa = czlon.name.removeprefix("./")
            czesci = Path(nazwa).parts
            if not nazwa or nazwa.startswith(POMIJANE_W_PAKIECIE) or not nazwa.startswith(DOZWOLONE_W_PAKIECIE):
                continue
            if Path(nazwa).is_absolute() or ".." in czesci or not (czlon.isfile() or czlon.isdir()):
                raise BladInstalacji("Nieoczekiwana zawartość paczki Codex.")
            sciezka = cel.joinpath(*czesci)
            if czlon.isdir():
                sciezka.mkdir(parents=True, exist_ok=True)
                continue
            sciezka.parent.mkdir(parents=True, exist_ok=True)
            zrodlo = t.extractfile(czlon)
            if zrodlo is None:
                continue
            with open(sciezka, "wb") as f:
                while kawalek := zrodlo.read(1 << 20):
                    f.write(kawalek)
            os.chmod(sciezka, 0o755 if czlon.mode & 0o111 else 0o644)  # noqa: S103 (prywatny katalog Kamila)


def zainstaluj_pakiet_codex(katalog_cli: Path, wydanie: dict | None = None) -> Path:
    """Pobiera pełną paczkę Codex dla tego systemu do `katalog_cli/pakiety/codex-<wersja>` i zwraca ścieżkę programu.
    Katalog z wersją pojawia się dopiero kompletny; starsze wersje usuwamy, gdy się da (na Windows uruchomiony program
    blokuje swój plik, wtedy zostaje do następnego razu)."""
    _, cel = _cel_codex()
    archiwum = _z_wydania_codex(f"codex-package-{cel}.tar.gz", wydanie)
    baza = Path(katalog_cli) / KATALOG_PAKIETOW
    baza.mkdir(parents=True, exist_ok=True)
    tymczasowy = Path(tempfile.mkdtemp(dir=baza, prefix=".codex-"))
    try:
        _rozpakuj_pakiet(archiwum, tymczasowy)
        try:
            opis = json.loads((tymczasowy / "codex-package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise BladInstalacji("Paczka Codex nie ma opisu (codex-package.json).") from e
        wersja = str(opis.get("version", ""))
        if not re.fullmatch(r"\d+\.\d+\.\d+[0-9A-Za-z.\-]*", wersja):
            raise BladInstalacji("Paczka Codex nie podała wersji.")
        if not (tymczasowy / str(opis.get("entrypoint", "-"))).is_file():
            raise BladInstalacji("W paczce Codex nie ma programu codex.")
        docelowy = baza / f"codex-{wersja}"
        if docelowy.exists():
            shutil.rmtree(docelowy, ignore_errors=True)
        os.replace(tymczasowy, docelowy)
    finally:
        if tymczasowy.exists():
            shutil.rmtree(tymczasowy, ignore_errors=True)
    for stary in baza.glob("codex-[0-9]*"):
        if stary != docelowy:
            shutil.rmtree(stary, ignore_errors=True)
    wejscie = pakiet_codex(katalog_cli)
    if wejscie is None:
        raise BladInstalacji("Paczka Codex po rozpakowaniu jest niekompletna.")
    log.info("zainstalowano paczkę Codex %s (%d B)", wersja, len(archiwum))
    return wejscie


def agy() -> bytes:
    plik, suma = AGY_SUMY[_system()]
    dane = _pobierz(f"{AGY_BAZA}/{plik}")
    _sprawdz(dane, "sha512", suma)
    return _z_tar(dane, "antigravity") if plik.endswith(".tar.gz") else dane


# Pojedyncze programy; Codex to pełna paczka (wyżej).
POBIERZ = {"claude": claude, "gemini": agy, "copilot": copilot, "grok": grok, "cursor": cursor}
Z_WERSJA_W_NAZWIE = ("copilot", "grok", "cursor", "gemini")


def _zapisz(bin_: Path, program: str, dane: bytes) -> Path:
    """Zapis atomowy: plik pojawia się pod docelową nazwą dopiero cały i sprawdzony."""
    bin_.mkdir(parents=True, exist_ok=True)
    cel = bin_ / program
    for stary in bin_.glob(f".{program}-stary-*"):  # odłożony przy poprzedniej aktualizacji, gdy jeszcze działał
        with contextlib.suppress(OSError):
            stary.unlink()
    fd, tymczasowy = tempfile.mkstemp(dir=bin_, prefix=f".{program}-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dane)
        os.chmod(tymczasowy, 0o755)  # noqa: S103 (program wykonywalny w prywatnym katalogu Kamila)
        try:
            os.replace(tymczasowy, cel)
        except PermissionError:  # Windows: program właśnie działa. Przenieść go wolno, zastąpić nie.
            odlozony = cel.with_name(f".{program}-stary-{os.getpid()}-{time.monotonic_ns()}")
            os.rename(cel, odlozony)
            os.replace(tymczasowy, cel)
    except BaseException:
        Path(tymczasowy).unlink(missing_ok=True)
        raise
    return cel


def zainstaluj(dostawca: str, program: str, katalog_cli: Path) -> Path:
    """Pobiera program dostawcy (`dostawca`: claude, codex, gemini…) i zwraca ścieżkę do uruchamiania: Claude i Gemini
    jako `katalog_cli/bin/<program>`, Codex jako pełna paczka w `katalog_cli/pakiety`."""
    if dostawca == "codex":
        return zainstaluj_pakiet_codex(katalog_cli)
    dane = POBIERZ[dostawca]()
    cel = _zapisz(Path(katalog_cli) / "bin", program, dane)
    if dostawca in Z_WERSJA_W_NAZWIE:  # po zmianie wersji zostałby stary program (190–360 MB)
        for stary in cel.parent.glob(f"{program.partition('-')[0]}-[0-9]*"):
            if stary != cel:
                try:
                    stary.unlink()
                except OSError:  # na Windows uruchomiony program blokuje swój plik: zniknie następnym razem
                    log.info("stary program %s zostaje do następnego pobrania", stary.name)
    log.info("zainstalowano program %s (%s, %d B)", program, dostawca, len(dane))
    return cel
