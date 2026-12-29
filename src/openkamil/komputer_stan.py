"""Ciągłość komputera Kamila: folder, w którym skończyło poprzednie polecenie, i zmienne środowiska, które ustawiło.

Każde polecenie to nowy bash (na Windowsie PowerShell), więc bez tego `cd projekt` albo `source .venv/bin/activate` znikałyby po jednym kroku.
Stan trzymamy tylko w pamięci, osobno dla każdej rozmowy (inna rozmowa nie widzi cudzych zmiennych), i nakładamy na
środowisko przy starcie programu. Ścieżki kopii roboczej i katalogu tymczasowego zmieniają się między zleceniami, więc
zapisujemy je jako znaczniki. Pakiety z pip i npm zostają i tak w folderze (`.pakiety`)."""

from __future__ import annotations

import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

MAX_ZMIENNYCH = 200
MAX_WARTOSC = 32 * 1024
MAX_ROZMOW = 500
# Ustawia je Kamil przy każdym uruchomieniu albo bash sam: nie przenosimy.
_STALE = frozenset(
    "_ SHLVL PWD OLDPWD HOME TMPDIR MPLCONFIGDIR DO_WATKU FOLDER_ZESPOLU PIP_TARGET PIP_CACHE_DIR npm_config_prefix "
    "npm_config_cache SSL_CERT_FILE NODE_EXTRA_CA_CERTS REQUESTS_CA_BUNDLE CURL_CA_BUNDLE PIP_CERT NODE_USE_ENV_PROXY "
    "DEVELOPER_DIR xcrun_nocache".split()
)
WINDOWS = sys.platform == "win32"
# Tam wielkość liter w nazwach się nie liczy, a część zmiennych ustawia `komputer_windows`.
_STALE_WINDOWSA = frozenset(x.upper() for x in _STALE) | frozenset(
    "USERPROFILE HOMEDRIVE HOMEPATH USERNAME TEMP TMP LOCALAPPDATA APPDATA CURL_HOME NODE_OPTIONS PSMODULEPATH "
    "PSEXECUTIONPOLICYPREFERENCE PYTHONSAFEPATH __PYVENV_LAUNCHER__ PROMPT SYSTEMROOT WINDIR COMSPEC".split()
)


@dataclass
class Stan:
    folder: str = ""  # względem folderu pracy; "" to sam folder
    zmienne: dict[str, str] = field(default_factory=dict)
    usuniete: set[str] = field(default_factory=set)


_stany: dict[tuple[Path, str], Stan] = {}
_blokada = threading.Lock()


def _przenoszona(nazwa: str) -> bool:
    if WINDOWS and nazwa.upper() in _STALE_WINDOWSA:
        return False
    return not (
        nazwa in _STALE or nazwa.startswith(("KAMIL_", "BASH_FUNC_")) or nazwa.lower().endswith("_proxy") or not nazwa
    )


def _znaczniki(tmp: Path, dom: Path) -> list[tuple[str, str]]:
    return [("\x01TMP", str(tmp)), ("\x01DOM", str(dom))]


def stan(praca: Path, klucz: str) -> Stan:
    with _blokada:
        if (s := _stany.get((praca, klucz))) is None:
            if len(_stany) >= MAX_ROZMOW:
                _stany.pop(next(iter(_stany)))
            s = _stany[(praca, klucz)] = Stan()
        return Stan(s.folder, dict(s.zmienne), set(s.usuniete))


def nalozony(s: Stan, env: dict[str, str], tmp: Path, dom: Path) -> dict[str, str]:
    """`env` z tym, co zostawiły poprzednie polecenia."""
    if WINDOWS:
        env = {k.upper(): v for k, v in env.items()}
    wynik = {k: v for k, v in env.items() if k not in s.usuniete}
    for nazwa, wartosc in s.zmienne.items():
        for znacznik, sciezka in _znaczniki(tmp, dom):
            wartosc = wartosc.replace(znacznik, sciezka)
        wynik[nazwa] = wartosc
    return wynik


def folder(s: Stan, dom: Path) -> Path:
    """Gdzie ma ruszyć następne polecenie: zapamiętany folder, gdy dalej jest i leży w folderze pracy."""
    if s.folder:
        cel = (dom / s.folder).resolve()
        if cel.is_dir() and cel.is_relative_to(dom):
            return cel
    return dom


def skrypt_zapisu(tmp: Path) -> str:
    """Linie na początek skryptu: środowisko przed poleceniem, a po nim (także po `exit` i błędzie) drugie i folder."""
    przed, po, gdzie = (_q(tmp / n) for n in ("env_przed", "env_po", "cwd"))
    zapis = f"__kod=$?; /usr/bin/env -0 >{po} 2>/dev/null; pwd -P >{gdzie} 2>/dev/null; exit $__kod"
    return f"/usr/bin/env -0 >{przed} 2>/dev/null\ntrap {_q(zapis)} EXIT\n"


def _q(tekst: str | Path) -> str:
    return "'" + str(tekst).replace("'", "'\\''") + "'"


def _srodowisko(plik: Path) -> dict[str, str] | None:
    try:
        tekst = plik.read_bytes().decode("utf-8", "surrogateescape")
    except OSError:
        return None
    pary = (x.split("=", 1) for x in tekst.split("\0") if "=" in x)
    return {k.upper() if WINDOWS else k: v for k, v in pary}


def zapisz(praca: Path, klucz: str, tmp: Path, dom: Path) -> None:
    """Po poleceniu, przed usunięciem `tmp`. Przerwany program nie zostawia plików, więc stan się nie zmienia."""
    przed, po = _srodowisko(tmp / "env_przed"), _srodowisko(tmp / "env_po")
    try:
        gdzie = Path((tmp / "cwd").read_text("utf-8", "surrogateescape").rstrip("\n"))
    except OSError:
        gdzie = None
    if przed is None or po is None:
        return
    with _blokada:
        s = _stany.setdefault((praca, klucz), Stan())
        if gdzie is not None:
            s.folder = str(gdzie.relative_to(dom)) if gdzie != dom and gdzie.is_relative_to(dom) else ""
        for nazwa, wartosc in po.items():
            if _przenoszona(nazwa) and przed.get(nazwa) != wartosc and len(wartosc) <= MAX_WARTOSC:
                for znacznik, sciezka in _znaczniki(tmp, dom):
                    wartosc = wartosc.replace(sciezka, znacznik)
                if nazwa in s.zmienne or len(s.zmienne) < MAX_ZMIENNYCH:
                    s.zmienne[nazwa] = wartosc
                    s.usuniete.discard(nazwa)
        for nazwa in set(przed) - set(po):
            if _przenoszona(nazwa):
                s.zmienne.pop(nazwa, None)
                s.usuniete.add(nazwa)


def zapomnij() -> None:
    """Do testów."""
    with _blokada:
        _stany.clear()
