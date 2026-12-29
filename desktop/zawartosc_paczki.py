"""Czy spakowany Kamil ma w środku wszystko, czego używa jego kod: moduły, biblioteki i pliki danych.

Aplikacja potrafi wstać mimo braku: biblioteka do jednej funkcji (np. czytania starego Excela) ładuje się dopiero przy
pierwszym użyciu i błąd zobaczyłby dopiero człowiek. Ten program czyta kod Kamila i wypisuje skrypt, który spakowany
Python uruchamia przy budowaniu (buduj.sh). Nowa biblioteka albo plik trafia do sprawdzenia bez dopisywania czegokolwiek.

Użycie: python zawartosc_paczki.py [dodatkowe moduły…] > skrypt.py && build/kamil/kamil skrypt skrypt.py
"""

import ast
import importlib
import importlib.util
import json
import sys
from pathlib import Path

KOD = Path(__file__).resolve().parent.parent / "src" / "openkamil"
# Biblioteki z kodu, których na tym systemie słusznie nie ma.
TYLKO_WINDOWS = {"winpty", "winreg", "msvcrt", "comtypes", "_winapi"}
TYLKO_MAC = {"AppKit", "ApplicationServices", "Foundation", "Quartz", "objc", "Vision", "CoreFoundation"}
TYLKO_UNIX = {"fcntl", "pty", "termios", "tty", "resource", "pwd", "grp"}
OBCE = {"win32": TYLKO_MAC | TYLKO_UNIX, "darwin": TYLKO_WINDOWS}.get(sys.platform, TYLKO_WINDOWS | TYLKO_MAC)

SKRYPT = """import importlib, json, sys
from pathlib import Path
import openkamil
spis = json.loads({spis!r})
braki = []
for m in spis["moduly"]:
    try:
        importlib.import_module(m)
    except BaseException as e:
        braki.append(f"moduł {{m}}: {{type(e).__name__}}: {{e}}")
katalog = Path(openkamil.__file__).parent
braki += [f"plik openkamil/{{p}}" for p in spis["pliki"] if not (katalog / p).is_file()]
if braki:
    sys.exit("W paczce brakuje:\\n  " + "\\n  ".join(braki))
print(f"Zawartość paczki: {{len(spis['moduly'])}} modułów i {{len(spis['pliki'])}} plików na miejscu.")
"""


def _nazwa_modulu(plik: Path, kod: Path) -> str | None:
    """Nazwa modułu Kamila albo None, gdy plik .py jest tylko danymi (np. skrypt w folderze umiejętności)."""
    folder = plik.parent
    while folder != kod.parent:
        if not (folder / "__init__.py").exists():
            return None
        folder = folder.parent
    czesci = plik.relative_to(kod.parent).with_suffix("").parts
    return ".".join(czesci[:-1] if czesci[-1] == "__init__" else czesci)


def _importy(plik: Path) -> set[str]:
    """Wszystkie biblioteki z pliku, także ładowane w środku funkcji. Moduły Kamila są na liście z nazw plików."""
    wynik = set()
    for w in ast.walk(ast.parse(plik.read_text(encoding="utf-8"))):
        if isinstance(w, ast.Import):
            wynik |= {a.name for a in w.names}
        elif isinstance(w, ast.ImportFrom) and w.module and not w.level:
            wynik |= {w.module} | {f"{w.module}.{a.name}" for a in w.names}
    return {m for m in wynik if m.split(".")[0] != "openkamil"}


def _wczytuje_sie(modul: str) -> bool:
    """Czy moduł działa tutaj, ze źródeł: nazwa funkcji to nie moduł, a biblioteki Windows nie ma na Macu."""
    try:
        importlib.import_module(modul)
    except Exception:  # noqa: BLE001 - każdy powód znaczy to samo: na tym systemie nie da się go użyć
        return False
    return True


def spis(kod: Path = KOD, dodatkowe: tuple[str, ...] = ()) -> dict[str, list[str]]:
    moduly, pliki, biblioteki = [], [], set(dodatkowe)
    for p in sorted(kod.rglob("*"), key=lambda p: p.relative_to(kod).parts):
        if not p.is_file() or "__pycache__" in p.parts or p.name.startswith("."):
            continue
        nazwa = _nazwa_modulu(p, kod) if p.suffix == ".py" else None
        if p.suffix == ".py":
            biblioteki |= _importy(p)
        if nazwa is None:
            pliki.append(p.relative_to(kod).as_posix())
        elif not nazwa.endswith("__main__"):
            moduly.append(nazwa)
    # Nieobecna już tutaj nie trafiłaby do spisu po cichu, a w paczce też by jej nie było.
    brak = {m.split(".")[0] for m in biblioteki if importlib.util.find_spec(m.split(".")[0]) is None} - OBCE
    if brak:
        raise SystemExit(
            f"Kod używa bibliotek, których nie ma w zależnościach (pyproject.toml): {', '.join(sorted(brak))}"
        )
    sprawne = [m for m in [*moduly, *sorted(biblioteki)] if _wczytuje_sie(m)]
    # Moduł Kamila, który nie działa nawet ze źródeł: na innym systemie bywa to słuszne (np. ekran Maca), ale ma być widać.
    if pominiete := sorted(set(moduly) - set(sprawne)):
        print(f"Moduły Kamila, które nie wczytują się na tym systemie: {', '.join(pominiete)}", file=sys.stderr)
    return {"moduly": sprawne, "pliki": pliki}


if __name__ == "__main__":
    print(SKRYPT.format(spis=json.dumps(spis(dodatkowe=tuple(sys.argv[1:])))))
