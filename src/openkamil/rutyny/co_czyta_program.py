"""Czy program bez sieci mógł przeczytać z folderu plik, który nie jest na pewno z własnej pracy tej osoby.

Program widzi cały folder kanału albo rozmowy. Leżą tam pliki innych osób, a we własnym folderze także to, co Kamil
zapisał wczoraj z obcej strony. Pewny jest tylko plik ze znakiem własnego (`pamiec_wlasne`). Gdy każda ścieżka stoi w
kodzie wprost, liczą się pliki pod tymi ścieżkami, a w każdym innym razie cały folder."""

from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from sqlalchemy.exc import SQLAlchemyError

from openkamil import komputer

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

# Te biblioteki nie otwierają plików. Każda inna może.
_BEZ_PLIKOW = frozenset(
    "__future__ base64 bisect calendar collections copy csv dataclasses datetime decimal difflib enum fractions functools "
    "hashlib heapq itertools json locale math operator random re statistics string textwrap time typing unicodedata uuid "
    "warnings zoneinfo".split()
)
# Tym program sam znajduje pliki albo wychodzi ze swojego folderu.
_SZUKA = re.compile(
    r"r?glob\w*|i?glob\d?|listdir|scandir|f?walk|iterdir|environb?|getenvb?|expand\w*|getcwdb?|cwd|chdir|fchdir|parents?|"
    r"with_\w+|dir_fd|open_fd|home|abspath|realpath|resolve|absolute|curdir|pardir|argv"
)
# Tym program bierze plik do środka. Ścieżka musi stać w kodzie wprost.
_CZYTA = re.compile(
    r"open\w*|read_\w+|load|load_\w+|loadtxt|\w*from_?file\w*|imread|genfromtxt|fromregex|memmap|TextFileReader|ExcelFile|"
    r"HDFStore|DataSource|Pixmap|Archive|\w*Reader|\w*Writer|\w*Document|\w*DocTemplate|Presentation|Workbook|ZipFile|"
    r"PyZipFile|FileIO|copy\w*|move|unpack_\w+|make_archive|add_\w*(?:picture|image|movie|ole_object|font)|"
    r"insert_\w*(?:image|pdf|file)|draw\w*Image|\w*Image|TTFont|symlink\w*|hardlink\w*|link|link_to|readlink|rename|join|"
    r"joinpath|P\w*Path|Path|FontProperties"
)
_SCIEZKA = re.compile(r"P\w*Path|Path")
# Argumenty po nazwie, które opisują format albo wygląd. Każdy inny może być ścieżką, jakkolwiek się nazywa.
_NIE_SCIEZKA = re.compile(
    r"dtypes?|encoding|errors|newline|mode|sep|delim\w*|decimal|thousands|quot\w+|escapechar|comment|lineterminator|"
    r"usecols|names|fieldnames|columns|index\w*|header|skip\w*|nrows|chunksize|parse_dates|date_\w+|dayfirst|"
    r"\w*na_\w+|converters|true_values|false_values|sheet_name|engine|compression|compresslevel|orient|lines|"
    r"read_only|data_only|keep_\w+|restkey|restval|extrasaction|dialect|strict|page\w*|\w*[mM]argin|title|author|subject|"
    r"width|height|size|\w*size|rect|dpi|format|color|colors?pace|alpha|anchor|mask|indent|ensure_ascii|default"
)
_CALY_FOLDER = ("", ".", "./", b"", b".", b"./")
_OTOCZENIE = re.compile(r"environ|getenv|expandvars|parent|\.\.[/\\]")
_ZAPISUJE = frozenset(
    "save savefig to_csv to_excel to_json to_html to_markdown to_parquet Workbook ExcelWriter".split()
)


def _nazwa(x: ast.AST) -> str:
    return x.attr if isinstance(x, ast.Attribute) else x.id if isinstance(x, ast.Name) else ""


def _napis(x: ast.AST) -> bool:
    return isinstance(x, ast.Constant) and isinstance(x.value, (str, bytes))


def _skleja(x: ast.AST) -> bool:
    """ ", ".join(…): napis złożony w programie, a nie ścieżka z `os.path.join`."""
    return isinstance(x, ast.Attribute) and x.attr == "join" and _napis(x.value)


def _czyta(x: ast.AST) -> bool:
    return isinstance(x, ast.Call) and _CZYTA.fullmatch(_nazwa(x.func)) is not None and not _skleja(x.func)


def _bez_plikow(wezly: list[ast.AST], biblioteki: set[str]) -> bool:
    """Program nie ma czym otworzyć pliku: ani wprost, ani przez moduł schowany w innym (`json.codecs.open`)."""
    return biblioteki <= _BEZ_PLIKOW and not any(
        re.fullmatch(r"open\w*", n := _nazwa(x)) or isinstance(x, ast.Attribute) and _SZUKA.fullmatch(n) for x in wezly
    )


def _tylko_zapis(x: ast.Call) -> bool:
    """Zapis pod podaną nazwą: tego, co leżało tam wcześniej, program nie widzi."""
    nazwa = _nazwa(x.func)
    if nazwa == "open" and isinstance(x.func, ast.Name):
        tryb = x.args[1] if len(x.args) > 1 else next((k.value for k in x.keywords if k.arg == "mode"), None)
        return isinstance(tryb, ast.Constant) and tryb.value in ("w", "wb", "wt", "x", "xb", "xt")
    if nazwa == "ExcelWriter" and any(k.arg == "mode" for k in x.keywords):
        return False
    return nazwa in _ZAPISUJE


def _biblioteki(wezly: list[ast.AST]) -> set[str]:
    sa = {a.name.split(".")[0] for x in wezly if isinstance(x, ast.Import) for a in x.names}
    return sa | {(x.module or "").split(".")[0] for x in wezly if isinstance(x, ast.ImportFrom)}


def _pewne(wezly: list[ast.AST]) -> tuple[dict[str, list[ast.AST]], set[str]]:
    """Nazwy, pod którymi zawsze stoi napis z kodu, i nazwy plików otwartych w tym programie (ich otwarcie oceniamy
    osobno)."""
    napisy: dict[str, list[ast.AST]] = {}
    uchwyty: dict[str, int] = {}
    wpisane: dict[str, int] = {}
    for x in wezly:
        if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load):
            wpisane[x.id] = wpisane.get(x.id, 0) + 1
        elif isinstance(x, ast.arg):
            wpisane[x.arg] = wpisane.get(x.arg, 0) + 1
        cel, z = None, None
        if isinstance(x, ast.Assign) and len(x.targets) == 1:
            cel, z = x.targets[0], x.value
        elif isinstance(x, ast.withitem):
            cel, z = x.optional_vars, x.context_expr
        if isinstance(cel, ast.Name) and z is not None:
            if _napis(z):
                napisy.setdefault(cel.id, []).append(z)
            elif _czyta(z):
                uchwyty[cel.id] = uchwyty.get(cel.id, 0) + 1
    return {n: v for n, v in napisy.items() if wpisane.get(n) == len(v)}, {
        n for n, ile in uchwyty.items() if wpisane.get(n) == ile
    }


def _wprost(drzewo: ast.AST) -> list[str] | None:
    """Ścieżki, które program mógł przeczytać; None: nie wszystkie stoją w kodzie wprost."""
    wezly = list(ast.walk(drzewo))
    biblioteki = _biblioteki(wezly)
    if _bez_plikow(wezly, biblioteki):
        return []
    stale, uchwyty = _pewne(wezly)

    def pewny(a: ast.AST) -> bool:
        napisy = [a] if _napis(a) else stale.get(a.id, []) if isinstance(a, ast.Name) else []
        if any(x.value in _CALY_FOLDER for x in napisy if isinstance(x, ast.Constant)):
            return False  # shutil.copytree(".", …)
        return isinstance(a, ast.Constant) or _czyta(a) or isinstance(a, ast.Name) and a.id in {*stale, *uchwyty}

    def moze_byc_sciezka(k: ast.keyword) -> bool:
        return k.arg is None or not (_NIE_SCIEZKA.fullmatch(k.arg) or isinstance(k.value, (ast.Dict, ast.Lambda)))

    uzyte = {_nazwa(x) for x in wezly}
    zapis: set[int] = set()  # napisy i nazwy podane tylko do zapisu
    znane: set[int] = set()  # nazwa zawołana albo stojąca przed kropką, a nie podana dalej jako funkcja
    for x in wezly:
        if isinstance(x, ast.Attribute):
            znane.add(id(x.value))
        if isinstance(x, ast.alias) and x.asname and any(w.fullmatch(x.name.split(".")[-1]) for w in (_CZYTA, _SZUKA)):
            return None  # czytanie pod inną nazwą
        if not isinstance(x, ast.Call):
            continue
        znane.add(id(x.func))
        if _tylko_zapis(x):
            zapis |= {id(a) for a in x.args[:1]}
            continue
        nazwa, przed = _nazwa(x.func), x.func.value if isinstance(x.func, ast.Attribute) else None
        if _skleja(x.func):
            continue
        czyta = (
            not nazwa
            or _CZYTA.fullmatch(nazwa)
            or nazwa == "write"
            and "ZipFile" in uzyte
            or nazwa in ("append", "merge")
            and "pypdf" in biblioteki
            or nazwa == "replace"
            and isinstance(przed, ast.Name)
            and przed.id == "os"
        )
        podane = [*x.args, *(k.value for k in x.keywords if moze_byc_sciezka(k))]
        if czyta and not all(pewny(a) for a in podane):
            return None
    for x in wezly:
        nazwa = _nazwa(x)
        if _SZUKA.fullmatch(nazwa):
            return None
        if nazwa and id(x) not in znane and _CZYTA.fullmatch(nazwa) and isinstance(x.ctx, ast.Load):  # type: ignore[attr-defined]
            return None  # sama funkcja podana dalej, np. map(pd.read_excel, …)
        if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Div) and any(_SCIEZKA.fullmatch(n) for n in uzyte):
            if not pewny(x.right):
                return None  # Path("…") / nazwa
    for n, napisy in stale.items():
        uzycia = {id(x) for x in wezly if isinstance(x, ast.Name) and x.id == n and isinstance(x.ctx, ast.Load)}
        if uzycia and uzycia <= zapis:
            zapis |= {id(v) for v in napisy}
    czytane = [x.value for x in wezly if isinstance(x, ast.Constant) and _napis(x) and id(x) not in zapis]
    sciezki = [x if isinstance(x, str) else x.decode("latin-1") for x in czytane if isinstance(x, (str, bytes))]
    return None if any("<img" in x for x in sciezki) else sciezki


def _ma_pliki(folder: Path) -> bool:
    return folder.is_dir() and any(
        not x.name.startswith(".") and x.name not in komputer.CUDZE for x in folder.iterdir()
    )


def _miejsca(sciezki: list[str]) -> set[str] | None:
    """Co z najwyższego poziomu folderu wskazują te napisy; None: któryś wychodzi poza folder i nie wiadomo dokąd."""
    wynik = set()
    for napis in sciezki:
        if not napis or "\0" in napis or "\n" in napis or len(napis) > 1000:
            continue
        czesci = PurePosixPath(napis.replace("\\", "/")).parts
        if czesci[:1] in (("/",), ("~",)) or ".." in czesci:
            return None
        if czesci and czesci[0] not in komputer.CUDZE:  # pliki tej rozmowy ocenia ten, kto wie, czyje są
            wynik.add(czesci[0])
    return wynik


def cudzy_plik(p: Praca, kod: str) -> bool:
    """Czy ten program mógł przeczytać z folderu coś, co nie jest na pewno własne. Gdy nie da się tego ustalić: tak."""
    from openkamil import dwa_teksty, narzedzia, pamiec_wlasne, stanowiska

    if not komputer.wlaczone() or p.gdzie.zewnetrzna:
        return False
    try:
        folder = narzedzia._folder_rozmowy(p)
        if (zespolu := komputer.folder_zespolu(folder)) is not None and _OTOCZENIE.search(kod) and _ma_pliki(zespolu):
            return True  # z rozmowy prywatnej i zamkniętej po folder zespołu program sięga przez zmienną
        if not _ma_pliki(folder):
            return False
        sciezki = _wprost(ast.parse(kod))
        miejsca = _miejsca(sciezki) if sciezki is not None else None
        if sciezki is not None and miejsca is None:
            return True
        return miejsca != set() and pamiec_wlasne.cudze_w_folderze(p, folder, miejsca)
    except (
        dwa_teksty.BladDzialania,
        NotImplementedError,
        OSError,
        SQLAlchemyError,
        SyntaxError,
        ValueError,
        stanowiska.BrakMiejsca,
    ):
        return True


__all__ = ["cudzy_plik"]
