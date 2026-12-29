"""Szukanie programów dostawców AI (claude, codex, agy), które człowiek już ma na komputerze.

Aplikacja na komputer startuje Kamila z krótkim PATH (/usr/bin:/bin…), więc programu z Homebrew, z ~/.local/bin, z npm
albo z wnętrza aplikacji dostawcy (np. Codex.app) Kamil sam nie zobaczy i pobrałby go niepotrzebnie drugi raz. Tu
sprawdzamy typowe miejsca instalacji. Kandydat liczy się tylko wtedy, gdy uruchamia się w środowisku Kamila
(`<program> --version` kończy się kodem 0): skrypt npm bez Node'a w PATH odpada i Kamil pobiera własną kopię.
"""

from __future__ import annotations

import glob
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

LIMIT_S = 15

# Miejsca względem katalogu domowego (macOS i Linux); `*` = dowolna wersja, wygrywa najnowsza.
_DOM_UNIX = (
    ".local/bin/{p}",
    ".npm-global/bin/{p}",
    ".bun/bin/{p}",
    ".volta/bin/{p}",
    ".cargo/bin/{p}",
    "Library/pnpm/{p}",
    ".local/share/pnpm/{p}",
    ".nvm/versions/node/*/bin/{p}",
    ".claude/local/{p}",
    "Applications/Codex.app/Contents/Resources/{p}",
    "Applications/ChatGPT.app/Contents/Resources/{p}",
    "Library/Application Support/Claude/claude-code/*/{p}",
)
_SYSTEM_UNIX = (
    "/opt/homebrew/bin/{p}",
    "/usr/local/bin/{p}",
    "/Applications/Codex.app/Contents/Resources/{p}",
    "/Applications/ChatGPT.app/Contents/Resources/{p}",
)
# Windows: %USERPROFILE%, %APPDATA%, %LOCALAPPDATA%.
_WINDOWS = (
    "{USERPROFILE}/.local/bin/{p}.exe",
    "{APPDATA}/npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/*/{p}/{p}.exe",
    "{APPDATA}/npm/node_modules/@openai/codex/vendor/*/{p}/{p}.exe",
    "{LOCALAPPDATA}/Programs/*/resources/{p}.exe",
    "{LOCALAPPDATA}/Microsoft/WinGet/Links/{p}.exe",
)
# npm: skrypt w bin/ wskazuje pakiet, a w pakiecie leży gotowy program na ten system (Node niepotrzebny).
_NPM_W_PAKIECIE = (
    "../codex-*/vendor/*/bin/{p}",  # npm z pakietami obok siebie (node_modules/@openai/codex-darwin-arm64)
    "../codex-*/vendor/*/{p}/{p}",
    "node_modules/@openai/codex-*/vendor/*/bin/{p}",  # npm -g: pakiet z systemem w środku pakietu codex
    "node_modules/@openai/codex-*/vendor/*/{p}/{p}",
    "vendor/*/bin/{p}",
    "vendor/*/{p}/{p}",
)


def _klucz_wersji(sciezka: str) -> list:
    """Sortowanie po numerach w ścieżce: …/1.10.0/… po …/1.9.2/…"""
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", sciezka)]


def _rozwin(wzor: str) -> list[str]:
    return sorted(glob.glob(wzor), key=_klucz_wersji, reverse=True)


def kandydaci(program: str, dom: Path | None = None) -> list[Path]:
    """Miejsca, w których program może leżeć, w kolejności sprawdzania (bez sprawdzania, czy działa)."""
    dom = Path(dom) if dom is not None else Path.home()
    wzory: list[str] = []
    if sys.platform == "win32":
        zm = {k: os.environ.get(k, "") for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA")}
        zm["USERPROFILE"] = zm["USERPROFILE"] or str(dom)
        wzory = [w.format(p=program, **zm) for w in _WINDOWS if all(zm[k] for k in re.findall(r"\{([A-Z]+)\}", w))]
    else:
        wzory = [str(dom / w.format(p=program)) for w in _DOM_UNIX] + [w.format(p=program) for w in _SYSTEM_UNIX]
    out: list[Path] = []
    for wzor in wzory:
        for s in _rozwin(wzor) if "*" in wzor else [wzor]:
            p = Path(s)
            if p not in out:
                out.append(p)
    return out


def _z_npm(sciezka: Path, program: str) -> list[Path]:
    """Skrypt npm (np. …/bin/codex → …/node_modules/@openai/codex/bin/codex.js): programy w pakiecie obok."""
    try:
        cel = sciezka.resolve()
    except OSError:
        return []
    if "node_modules" not in cel.parts:
        return []
    pakiet = cel.parent.parent if cel.parent.name == "bin" else cel.parent
    out: list[Path] = []
    for w in _NPM_W_PAKIECIE:
        out += [Path(os.path.normpath(s)) for s in _rozwin(str(pakiet / w.format(p=program)))]
    return out


def dziala(sciezka: Path, timeout: float = LIMIT_S) -> bool:
    """Czy program uruchamia się w środowisku Kamila (`--version`, kod 0)."""
    try:
        if not (sciezka.is_file() and os.access(sciezka, os.X_OK)):
            return False
        r = subprocess.run(  # noqa: S603 (stała lista argumentów, ścieżka z listy znanych miejsc)
            [str(sciezka), "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def znajdz(program: str, dom: Path | None = None) -> Path | None:
    """Pierwszy działający program spośród typowych miejsc instalacji albo None."""
    for k in kandydaci(program, dom):
        for p in [k, *_z_npm(k, program)] if k.exists() else []:
            if dziala(p):
                log.info("używam programu %s, który jest już na komputerze: %s", program, p)
                return p
    return None
