"""Moduły sięgają tylko po nazwy, które istnieją. Dwie gałęzie zmienione osobno łączą się bez konfliktu także wtedy, gdy
jedna usuwa stałą, której druga używa; wychodzi to dopiero u człowieka, w środku zlecenia."""

import ast
import importlib
import inspect
import sys
from pathlib import Path

SRC = Path(__file__).parent.parent / "src"


_NIE_NA_KAZDYM_SYSTEMIE = {"AppKit", "ApplicationServices", "Foundation", "Quartz", "objc", "fcntl"}


def _modul(nazwa: str) -> object | None:
    """None: moduł sięga po biblioteki, których ten system nie ma. Jego nazwy sprawdza ten sam test na Macu."""
    try:
        return importlib.import_module(nazwa)
    except ModuleNotFoundError as e:
        if sys.platform != "darwin" and (e.name or "").split(".")[0] in _NIE_NA_KAZDYM_SYSTEMIE:
            return None
        raise


def _moduly(drzewo: ast.AST) -> dict[str, object]:
    wynik = {}
    for n in ast.walk(drzewo):
        if not (isinstance(n, ast.ImportFrom) and n.level == 0 and (n.module or "").split(".")[0] == "openkamil"):
            continue
        pakiet = _modul(n.module)
        if pakiet is None:
            continue
        for a in n.names:
            if hasattr(pakiet, a.name):
                cel = getattr(pakiet, a.name)
            else:
                cel = _modul(f"{n.module}.{a.name}")
            if type(cel).__name__ == "module":
                wynik[a.asname or a.name] = cel
    return wynik


def _zmienne(drzewo: ast.AST) -> set[str]:
    """Nazwy, które gdzieś w pliku są zwykłą zmienną albo argumentem: tych nie sprawdzamy."""
    return {n.id for n in ast.walk(drzewo) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} | {
        n.arg for n in ast.walk(drzewo) if isinstance(n, ast.arg)
    }


def test_kazda_nazwa_z_innego_modulu_istnieje():
    brak = []
    for plik in sorted((SRC / "openkamil").rglob("*.py")):
        drzewo = ast.parse(plik.read_text(encoding="utf-8"))
        moduly, zmienne = _moduly(drzewo), _zmienne(drzewo)
        for n in ast.walk(drzewo):
            if not (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)):
                continue
            if n.value.id in moduly and n.value.id not in zmienne and not hasattr(moduly[n.value.id], n.attr):
                brak.append(f"{plik.relative_to(SRC)}:{n.lineno} {n.value.id}.{n.attr}")
    assert not brak, "\n".join(brak)


def _wolana(n: ast.Call, plik: Path, moduly: dict[str, object], zmienne: set[str]) -> object:
    """Funkcja, którą woła ten wiersz: z tego samego pliku albo przez `modul.funkcja`."""
    f = n.func
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id not in zmienne:
        return getattr(moduly.get(f.value.id), f.attr, None)
    if isinstance(f, ast.Name) and f.id not in zmienne:
        nazwa = ".".join(plik.relative_to(SRC).with_suffix("").parts).removesuffix(".__init__")
        return getattr(_modul(nazwa), f.id, None)
    return None


def test_kazda_funkcja_dostaje_tyle_argumentow_ile_przyjmuje():
    zle = []
    for plik in sorted((SRC / "openkamil").rglob("*.py")):
        if plik.name == "__main__.py":
            continue
        drzewo = ast.parse(plik.read_text(encoding="utf-8"))
        moduly, zmienne = _moduly(drzewo), _zmienne(drzewo)
        for n in ast.walk(drzewo):
            if not isinstance(n, ast.Call) or any(isinstance(a, ast.Starred) for a in n.args):
                continue
            if any(k.arg is None for k in n.keywords):
                continue
            f = _wolana(n, plik, moduly, zmienne)
            if not (inspect.isfunction(f) and f.__module__.startswith("openkamil")):
                continue
            try:
                inspect.signature(f).bind(*n.args, **{str(k.arg): None for k in n.keywords})
            except TypeError as e:
                zle.append(f"{plik.relative_to(SRC)}:{n.lineno} {ast.unparse(n.func)}: {e}")
    assert not zle, "\n".join(zle)
