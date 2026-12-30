"""Co skrypt w Pythonie albo JavaScripcie kasuje, dokąd wysyła i jakie polecenia uruchamia, czytane z jego treści.

Zwraca same fakty (`Fakty`), a czy to cudza rzecz i czy trzeba pytać, ocenia `skutek_polecenia`, tak samo jak dla `rm` i
`curl` wpisanych wprost. Ścieżka, której z kodu nie da się policzyć, to `NIE_WIADOMO`.
"""

from __future__ import annotations

import ast
import re
import shlex
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, field

from openkamil.ekran import stale

NIE_WIADOMO = "$nie_wiadomo"
SWOJE = stale.NOWY  # rzecz, którą ten sam skrypt zakłada jako tymczasową
_MAX_WARTOSCI = 40
_GLEBOKO = 12


@dataclass
class Fakty:
    kasuje: list[str] = field(default_factory=list)
    wysyla: list[str] = field(default_factory=list)  # adresy; `NIE_WIADOMO`: plik idzie nie wiadomo dokąd
    pisze_do_ludzi: bool = False  # mail z programu
    polecenia: list[tuple[str, str | None]] = field(default_factory=list)  # tekst i folder; None: ten, w którym stoi
    zmienia_folder: bool = False
    przenosi: list[str] = field(default_factory=list)  # dokąd; tam może już leżeć stara rzecz pod nową nazwą


_Wartosci = list[str] | None  # None: nie da się policzyć


def _razem(*w: _Wartosci) -> _Wartosci:
    if any(x is None for x in w):
        return None
    return list(dict.fromkeys(y for x in w for y in x or ()))[:_MAX_WARTOSCI]


def _pary(a: _Wartosci, b: _Wartosci, lacz) -> _Wartosci:  # noqa: ANN001
    if a is None or b is None:
        return None
    return list(dict.fromkeys(lacz(x, y) for x in a for y in b))[:_MAX_WARTOSCI]


def _sciezka(a: str, b: str) -> str:
    return b if b.startswith(("/", "~", "$TMPDIR")) else f"{a.rstrip('/')}/{b}" if a else b


def _nad(x: str) -> str:
    return SWOJE if x == SWOJE else (x.rstrip("/").rsplit("/", 1)[0] or "/") if "/" in x.rstrip("/") else "."


# --- Python -----------------------------------------------------------------------------------------------------------
_TO_SAMO = frozenset(
    "Path PurePath PosixPath str fspath abspath realpath normpath expanduser expandvars sorted list reversed set tuple "
    "iter copy resolve absolute as_posix strip rstrip Request".split()
)
_USUWA = {"os": {"remove", "unlink"}, "shutil": {"rmtree"}}
_KASUJACE = frozenset("os.remove os.unlink shutil.rmtree Path.unlink pathlib.Path.unlink".split())
_KLIENCI = frozenset("requests httpx aiohttp".split())
_SESJE = frozenset("Session Client AsyncClient ClientSession".split())
_ODDAJE = frozenset("post put patch delete".split())
_PROCESY = frozenset("run call check_call check_output Popen getoutput getstatusoutput".split())
_TYMCZASOWE = frozenset("mkdtemp mkstemp mktemp TemporaryDirectory NamedTemporaryFile TemporaryFile".split())


class _Python:
    def __init__(self, drzewo: ast.AST, plik: str, argumenty: tuple[str, ...]) -> None:
        self.plik, self.argumenty = plik, argumenty
        self.fakty = Fakty()
        self.skad: dict[str, str] = {}  # nazwa w kodzie → „os”, „shutil.rmtree”
        self.nadane: dict[str, list[tuple[ast.expr | None, bool]]] = {}  # wartość i czy to jeden element z niej
        self.parametry: dict[str, tuple[str, int]] = {}
        self.wywolania: dict[str, list[ast.Call]] = {}
        self.reszta: dict[str, tuple[str, int]] = {}  # „*a” funkcji: od którego argumentu
        self.w_toku: set[str] = set()
        self.dopisane: dict[str, list[ast.expr]] = {}  # „cmd.append(x)”, „cmd += [x]”: dalsze słowa polecenia
        self.policzone: dict[str, _Wartosci] = {}
        self.wezly = list(ast.walk(drzewo))
        self._poznaj()

    def _nadaj(self, cel: ast.expr | None, wartosc: ast.expr | None, element: bool = False) -> None:
        if isinstance(cel, ast.Name):
            self.nadane.setdefault(cel.id, []).append((wartosc, element))
        elif isinstance(cel, ast.Attribute):  # „self.plik = …”
            self.nadane.setdefault(f".{cel.attr}", []).append((wartosc, element))
        elif isinstance(cel, (ast.Tuple, ast.List)):
            razem = isinstance(wartosc, (ast.Tuple, ast.List)) and len(wartosc.elts) == len(cel.elts) and not element
            for nr, x in enumerate(cel.elts):
                if razem:
                    self._nadaj(x, wartosc.elts[nr])
                elif element and isinstance(wartosc, ast.Call) and self._nazwa(wartosc.func) == "os.walk":
                    self._nadaj(x, wartosc if nr == 0 else ast.Constant("*"))
                elif element and isinstance(wartosc, ast.Call) and self._nazwa(wartosc.func) == "enumerate":
                    self._nadaj(x, ast.Constant("1") if nr == 0 else wartosc.args[0] if wartosc.args else None, nr > 0)
                elif isinstance(wartosc, ast.Call) and self._koniec(wartosc.func) == "mkstemp":
                    self._nadaj(x, wartosc)
                else:
                    self._nadaj(x, None)

    def _poznaj(self) -> None:
        for w in self.wezly:
            if isinstance(w, ast.Import):
                for a in w.names:
                    self.skad[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            elif isinstance(w, ast.ImportFrom):
                for a in w.names:
                    self.skad[a.asname or a.name] = f"{w.module or ''}.{a.name}"
        klasy = {  # wywołanie klasy to jej „__init__”
            id(f): w.name
            for w in self.wezly
            if isinstance(w, ast.ClassDef)
            for f in w.body
            if isinstance(f, ast.FunctionDef) and f.name == "__init__"
        }
        for w in self.wezly:
            if isinstance(w, ast.Assign):
                for c in w.targets:
                    self._nadaj(c, w.value)
            elif isinstance(w, (ast.AnnAssign, ast.NamedExpr)):
                if w.value is not None:
                    self._nadaj(w.target, w.value)
            elif isinstance(w, ast.AugAssign):
                self._nadaj(w.target, None)
                self._dopisz(w.target, w.value)
            elif isinstance(w, (ast.For, ast.AsyncFor, ast.comprehension)):
                self._nadaj(w.target, w.iter, True)
            elif isinstance(w, ast.withitem):
                self._nadaj(w.optional_vars, w.context_expr)
            elif isinstance(w, (ast.FunctionDef, ast.AsyncFunctionDef)):
                parametry = [*w.args.posonlyargs, *w.args.args]
                domyslne = dict(zip((x.arg for x in reversed(parametry)), reversed(w.args.defaults), strict=False))
                domyslne |= {x.arg: d for x, d in zip(w.args.kwonlyargs, w.args.kw_defaults, strict=True) if d}
                nazwa = klasy.get(id(w), w.name)
                metoda = bool(parametry) and parametry[0].arg in ("self", "cls")
                if w.args.vararg:
                    self.reszta[w.args.vararg.arg] = (nazwa, len(parametry) - metoda)
                for nr, x in enumerate([*parametry, *w.args.kwonlyargs]):
                    self.parametry[x.arg] = (nazwa, nr - metoda) if x.arg not in self.parametry else ("", 0)
                    if x.arg in domyslne:
                        self.nadane.setdefault(x.arg, []).append((domyslne[x.arg], False))
            elif isinstance(w, ast.Call):
                self.wywolania.setdefault(self._koniec(w.func), []).append(w)
                if isinstance(w.func, ast.Attribute) and w.func.attr in ("append", "extend") and len(w.args) == 1:
                    self._dopisz(w.func.value, w.args[0])

    def _dopisz(self, cel: ast.expr, co: ast.expr) -> None:
        if isinstance(cel, ast.Name):
            self.dopisane.setdefault(cel.id, []).extend(co.elts if isinstance(co, (ast.List, ast.Tuple)) else [co])

    def _nazwa(self, x: ast.expr, gl: int = 0) -> str:
        """„shutil.rmtree” dla `s.rmtree` po `import shutil as s`; „” dla czegoś, co nie jest samą nazwą."""
        if isinstance(x, ast.Name):
            if x.id not in self.skad and gl < 3 and len(w := self.nadane.get(x.id, ())) == 1:  # „usun = os.remove”
                y = w[0][0]
                if isinstance(y, (ast.Name, ast.Attribute)) and self._z_importu(y):
                    return self._nazwa(y, gl + 1)
            return self.skad.get(x.id, x.id)
        if isinstance(x, ast.Attribute):
            nad = self._nazwa(x.value, gl)
            return f"{nad}.{x.attr}" if nad else ""
        return ""

    def _z_importu(self, x: ast.expr) -> bool:
        while isinstance(x, ast.Attribute):
            x = x.value
        return isinstance(x, ast.Name) and x.id in self.skad

    def _wywolana(self, funkcja: str) -> list[ast.Call]:
        """Wywołania funkcji z tego pliku: „subprocess.run(cmd)” w środku własnego „run(cmd)” to nie ona."""
        return [c for c in self.wywolania.get(funkcja, ()) if funkcja and not self._z_importu(c.func)]

    def _koniec(self, x: ast.expr) -> str:
        """Ostatni człon: „rmtree” także dla `r` po `from shutil import rmtree as r`."""
        return x.attr if isinstance(x, ast.Attribute) else self._nazwa(x).rsplit(".", 1)[-1]

    # --- wartości
    def wartosc(self, x: ast.expr | None, gl: int = 0) -> _Wartosci:
        if x is None or gl > _GLEBOKO:
            return None
        if isinstance(x, ast.Constant):
            return [str(x.value)] if isinstance(x.value, (str, int, float)) else [] if x.value is None else None
        if isinstance(x, ast.Name):
            return self._zmienna(x.id, gl)
        if isinstance(x, ast.JoinedStr):
            w: _Wartosci = [""]
            for c in x.values:
                w = _pary(w, self.wartosc(c.value if isinstance(c, ast.FormattedValue) else c, gl + 1), str.__add__)
            return w
        if isinstance(x, ast.BinOp) and isinstance(x.op, (ast.Add, ast.Div)):
            lacz = str.__add__ if isinstance(x.op, ast.Add) else _sciezka
            return _pary(self.wartosc(x.left, gl + 1), self.wartosc(x.right, gl + 1), lacz)
        if isinstance(x, ast.IfExp):
            return _razem(self.wartosc(x.body, gl + 1), self.wartosc(x.orelse, gl + 1))
        if isinstance(x, ast.BoolOp):
            return _razem(*(self.wartosc(y, gl + 1) for y in x.values))
        if isinstance(x, (ast.List, ast.Tuple, ast.Set)):
            return _razem(*(self.wartosc(y, gl + 1) for y in x.elts))
        if isinstance(x, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            return self.wartosc(x.elt, gl + 1)
        if isinstance(x, ast.Starred):
            return self.wartosc(x.value, gl + 1)
        if isinstance(x, ast.Await):
            return self.wartosc(x.value, gl + 1)
        if isinstance(x, ast.Subscript):
            return self._z_indeksu(x, gl)
        if isinstance(x, ast.Attribute):
            return self._atrybut(x, gl)
        return self._z_wywolania(x, gl) if isinstance(x, ast.Call) else None

    def _zmienna(self, n: str, gl: int) -> _Wartosci:
        if n == "__file__":
            return [self.plik]
        if n not in self.policzone:
            self.policzone[n] = None  # „p = p.parent”: w kółko, więc nie wiadomo
            self.policzone[n] = self._policz(n, gl)
        return self.policzone[n]

    def _policz(self, n: str, gl: int) -> _Wartosci:
        w: list[_Wartosci] = [
            self.element(y, gl + 1) if element else self.wartosc(y, gl + 1) for y, element in self.nadane.get(n, ())
        ]
        if n in self.parametry:
            funkcja, nr = self.parametry[n]
            z_wywolan = self._wywolana(funkcja)
            if not z_wywolan:
                return None
            for c in z_wywolan:
                if any(isinstance(a, ast.Starred) for a in c.args) or any(k.arg is None for k in c.keywords):
                    return None
                podane = next((k.value for k in c.keywords if k.arg == n), c.args[nr] if nr < len(c.args) else None)
                if podane is not None:
                    w.append(self.wartosc(podane, gl + 1))
        return _razem(*w) if w else None

    def element(self, x: ast.expr | None, gl: int) -> _Wartosci:
        """Jeden element tego, po czym idzie pętla."""
        if isinstance(x, ast.Call):
            n = self._nazwa(x.func)
            if n == "range":
                return ["1"]
            if n == "os.walk":
                return self.wartosc(x.args[0], gl + 1) if x.args else None
            if n in ("os.listdir", "os.scandir") and not x.args:
                return ["*"]
            if n == "os.listdir":
                return ["*"]
        if isinstance(x, ast.Constant):  # po literach napisu
            return None
        return self.wartosc(x, gl + 1)

    def _z_indeksu(self, x: ast.Subscript, gl: int) -> _Wartosci:
        if self._nazwa(x.value) == "sys.argv" and isinstance(x.slice, ast.Constant) and isinstance(x.slice.value, int):
            nr = x.slice.value
            return [self.plik] if nr == 0 else [self.argumenty[nr - 1]] if 0 < nr <= len(self.argumenty) else None
        if self._nazwa(x.value) == "sys.argv" and isinstance(x.slice, ast.Slice):
            return [*self.argumenty]
        if self._nazwa(x.value) == "os.environ" and isinstance(x.slice, ast.Constant):
            return {"HOME": ["~"], "TMPDIR": ["$TMPDIR"]}.get(x.slice.value)
        if isinstance(x.value, (ast.List, ast.Tuple)) or self._koniec(getattr(x.value, "func", x)) in _TYMCZASOWE:
            return self.wartosc(x.value, gl + 1)
        if isinstance(x.value, ast.Attribute) and x.value.attr == "parents" and isinstance(x.slice, ast.Constant):
            w = self.wartosc(x.value.value, gl + 1)
            for _ in range(int(x.slice.value) + 1 if isinstance(x.slice.value, int) else 0):
                w = None if w is None else [_nad(y) for y in w]
            return w
        return None

    def _atrybut(self, x: ast.Attribute, gl: int) -> _Wartosci:
        if self._nazwa(x) == "sys.executable":
            return ["python3"]
        if x.attr not in ("parent", "name", "path", "stem"):
            if (n := f".{x.attr}") in self.nadane:
                return self._zmienna(n, gl)
            return self._opcja(x, gl)
        w = self.wartosc(x.value, gl + 1)
        if w is None:
            return None
        if x.attr == "parent":
            return [_nad(y) for y in w]
        if x.attr in ("name", "path"):
            return (
                w if all(y == SWOJE for y in w) or x.attr == "path" else [y.rstrip("/").rsplit("/", 1)[-1] for y in w]
            )
        return [re.sub(r"\.\w+$", "", y.rsplit("/", 1)[-1]) for y in w]

    def _opcja(self, x: ast.Attribute, gl: int) -> _Wartosci:
        """„args.plik”: to, co skrypt dostał w poleceniu, albo wartość domyślna tej opcji."""
        if not isinstance(x.value, ast.Name) or not any(
            isinstance(y, ast.Call) and self._koniec(y.func) == "parse_args" for y, _ in self.nadane.get(x.value.id, ())
        ):
            return None
        w: _Wartosci = [y for z in self.argumenty for y in (z.partition("=")[2] if z.startswith("-") else z,) if y]
        for c in self.wywolania.get("add_argument", ()):
            nazwy = [str(a.value).lstrip("-").replace("-", "_") for a in c.args if isinstance(a, ast.Constant)]
            if x.attr in nazwy:
                w = _razem(w, *(self.wartosc(k.value, gl + 1) for k in c.keywords if k.arg == "default"))
        return w or None

    def _z_wywolania(self, x: ast.Call, gl: int) -> _Wartosci:
        n, k = self._nazwa(x.func), self._koniec(x.func)
        if k in _TYMCZASOWE:
            gdzie = next((y.value for y in x.keywords if y.arg == "dir"), None)
            return [SWOJE] if gdzie is None else _pary(self.wartosc(gdzie, gl + 1), ["kamil-nowy"], _sciezka)
        if n in ("os.getcwd", "pathlib.Path.cwd", "Path.cwd") or (n in ("pathlib.Path", "Path") and not x.args):
            return ["."]
        if n in ("pathlib.Path.home", "Path.home"):
            return ["~"]
        if n == "tempfile.gettempdir":
            return ["$TMPDIR"]
        if n in ("os.environ.get", "os.getenv") and x.args and isinstance(x.args[0], ast.Constant):
            znane = {"HOME": ["~"], "TMPDIR": ["$TMPDIR"]}.get(x.args[0].value)
            return znane or None
        if n in ("os.path.join", "os.path.dirname", "glob.glob", "glob.iglob", "os.path.basename"):
            czesci = [self.wartosc(y, gl + 1) for y in x.args]
            if not czesci or any(y is None for y in czesci):
                return None
            if k == "dirname":
                return [_nad(y) for y in czesci[0] or ()]
            if k == "basename":
                return [y.rstrip("/").rsplit("/", 1)[-1] for y in czesci[0] or ()]
            w = czesci[0]
            for y in czesci[1:]:
                w = _pary(w, y, _sciezka)
            return w
        if n in ("os.scandir",):
            return _pary(self.wartosc(x.args[0], gl + 1), ["*"], _sciezka) if x.args else ["*"]
        obiekt = x.func.value if isinstance(x.func, ast.Attribute) else None
        if k in ("glob", "rglob", "iterdir", "joinpath", "with_name", "with_suffix") and obiekt is not None:
            w = self.wartosc(obiekt, gl + 1)
            if k == "iterdir":
                return _pary(w, ["*"], _sciezka)
            if k == "rglob":  # głębiej też: chodzi o cały folder
                return w
            for y in x.args:
                y = self.wartosc(y, gl + 1)
                if k == "glob" and any("**" in v for v in y or ()):
                    return w
                if k == "with_suffix":
                    w = _pary(w, y, lambda a, b: re.sub(r"\.[^./]*$", "", a) + b)
                else:
                    w = _pary([_nad(v) for v in w] if k == "with_name" and w is not None else w, y, _sciezka)
            return w
        if k in _TO_SAMO:
            if x.args and (obiekt is None or n.startswith(("os.", "pathlib."))):
                w = self.wartosc(x.args[0], gl + 1)
                for y in x.args[1:] if k in ("Path", "PurePath", "PosixPath") else ():
                    w = _pary(w, self.wartosc(y, gl + 1), _sciezka)
                return w
            return self.wartosc(obiekt, gl + 1) if obiekt is not None else [] if k in ("list", "set", "tuple") else None
        return None

    # --- skutki
    def _klient(self, x: ast.expr, gl: int = 0) -> bool:
        """`requests`, `httpx` albo zmienna z ich sesją."""
        if self._nazwa(x) in _KLIENCI:
            return True
        if isinstance(x, ast.Call):
            return self._koniec(x.func) in _SESJE and self._nazwa(x.func).split(".")[0] in _KLIENCI
        if isinstance(x, ast.Name) and gl < 3:
            return any(y is not None and self._klient(y, gl + 1) for y, _ in self.nadane.get(x.id, ()))
        return isinstance(x, ast.Attribute) and any(
            isinstance(w, ast.Assign)
            and any(isinstance(c, ast.Attribute) and c.attr == x.attr for c in w.targets)
            and self._klient(w.value, 3)
            for w in self.wezly
        )

    def _z_pliku(self, x: ast.expr | None, gl: int = 0) -> bool:
        """Czy ta wartość to plik albo treść z pliku."""
        for w in ast.walk(x) if x is not None and gl < 4 else ():
            if isinstance(w, ast.Call) and self._koniec(w.func) in ("open", "read_text", "read_bytes"):
                return True
            if isinstance(w, ast.Name) and any(self._z_pliku(y, gl + 1) for y, _ in self.nadane.get(w.id, ())):
                return True
        return False

    def _adresy(self, x: ast.expr | None, cale: ast.Call) -> list[str]:
        """Adres z kodu. „https://a.pl/{numer}” też mówi, dokąd: resztę można pominąć. Gdy nie widać dokąd, liczy się
        tylko wysyłanie pliku: tak liczy adres własna aplikacja osoby i testy."""
        if (w := self.wartosc(x)) is None and x is not None:
            poczatek = x
            for _ in range(_GLEBOKO):
                if isinstance(poczatek, ast.Name) and len(self.nadane.get(poczatek.id, ())) == 1:
                    poczatek = self.nadane[poczatek.id][0][0] or poczatek
                elif isinstance(poczatek, ast.JoinedStr) and poczatek.values:
                    c = poczatek.values[0]
                    poczatek = c.value if isinstance(c, ast.FormattedValue) else c
                elif isinstance(poczatek, ast.BinOp):
                    poczatek = poczatek.left
                elif isinstance(poczatek, ast.Call) and poczatek.args and self._koniec(poczatek.func) == "Request":
                    poczatek = poczatek.args[0]
                else:
                    break
            w = self.wartosc(poczatek)
            w = w if w and all(re.match(r"https?://[^/{]+", y) for y in w) else None
        return w or (
            [NIE_WIADOMO] if any(map(self._z_pliku, (*cale.args[1:], *(k.value for k in cale.keywords)))) else []
        )

    def _ma_dane(self, x: ast.Call) -> bool:
        dane = next((k.value for k in x.keywords if k.arg == "data"), x.args[1] if len(x.args) > 1 else None)
        metoda = next((self.wartosc(k.value) for k in x.keywords if k.arg == "method"), None) or []
        return (dane is not None and not (isinstance(dane, ast.Constant) and dane.value is None)) or any(
            m.casefold() in _ODDAJE for m in metoda
        )

    def _wywolanie(self, x: ast.Call) -> None:
        n, k = self._nazwa(x.func), self._koniec(x.func)
        modul = n.rsplit(".", 1)[0] if "." in n else ""
        f, a = self.fakty, x.args
        obiekt = x.func.value if isinstance(x.func, ast.Attribute) else None
        if k in _USUWA.get(modul, ()):
            f.kasuje += self.sciezki(a[0] if a else None)
        elif k == "unlink" and obiekt is not None:
            if not (isinstance(obiekt, ast.Name) and "shared" in obiekt.id):
                f.kasuje += self.sciezki(obiekt)
        elif (nr := next((i for i, y in enumerate(a) if self._nazwa(y) in _KASUJACE), None)) is not None:
            # „map(os.remove, pliki)”, „atexit.register(shutil.rmtree, folder)”
            y = a[nr + 1] if len(a) > nr + 1 else None
            w = self.element(y, 0) if k == "map" else self.wartosc(y)
            f.kasuje += [NIE_WIADOMO] if w is None else w
        elif any(self._nazwa(y.value) in _KASUJACE for y in x.keywords if y.arg in ("target", "func")):  # Thread(…)
            w = next((y.value for y in x.keywords if y.arg == "args"), None)
            f.kasuje += self.sciezki(w.elts[0] if isinstance(w, (ast.List, ast.Tuple)) and w.elts else None)
        elif n in ("os.chdir", "contextlib.chdir"):
            f.zmienia_folder = True
        elif n in ("os.rename", "os.replace", "os.renames", "shutil.move", "os.symlink", "os.link") and len(a) > 1:
            f.przenosi += self.sciezki(a[1])
        elif k in ("rename", "replace", "symlink_to", "hardlink_to") and len(a) == 1 and obiekt is not None:
            f.przenosi += self.sciezki(obiekt if k.endswith("_to") else a[0])  # „str.replace” ma dwa argumenty
        elif k in _ODDAJE and (self._klient(obiekt) if obiekt is not None else modul in _KLIENCI):
            f.wysyla += self._adresy(next((y.value for y in x.keywords if y.arg == "url"), a[0] if a else None), x)
        elif k == "request" and a and (self._klient(obiekt) if obiekt is not None else modul in _KLIENCI):
            if any(m.casefold() in _ODDAJE for m in self.wartosc(a[0]) or ()):
                drugi = a[1] if len(a) > 1 else None
                f.wysyla += self._adresy(next((y.value for y in x.keywords if y.arg == "url"), drugi), x)
        elif k in ("urlopen", "Request") and n.startswith("urllib") and self._ma_dane(x):
            f.wysyla += self._adresy(a[0] if a else None, x)
        elif k in ("sendmail", "send_message") and any(y.startswith("smtplib") for y in self.skad.values()):
            f.pisze_do_ludzi = True
        elif k in ("upload_file", "upload_fileobj", "put_object") and "boto3" in self.skad.values():
            f.wysyla.append("https://aws.amazon.com")
        elif k in ("storbinary", "storlines"):
            f.wysyla.append(NIE_WIADOMO)  # FTP wysyła zawsze plik
        elif n in ("os.system", "os.popen") or (modul == "subprocess" and k in _PROCESY):
            self._proces(x)
        elif n == "asyncio.create_subprocess_shell":
            self._proces(x)
        elif n == "asyncio.create_subprocess_exec":
            f.polecenia += [(y, None) for y in self._tresc_polecenia(ast.List(elts=a))]
        elif re.fullmatch(r"os\.exec[lv]p?e?", n) and len(a) > 1:
            f.polecenia += [(y, None) for y in self._tresc_polecenia(ast.List(elts=a[1:]) if "execl" in n else a[1])]

    def _proces(self, x: ast.Call) -> None:
        co = x.args[0] if x.args else next((k.value for k in x.keywords if k.arg == "args"), None)
        folder = next((k.value for k in x.keywords if k.arg == "cwd"), None)
        w = [] if folder is None else self.wartosc(folder)
        gdzie = NIE_WIADOMO if w is None else w[0] if w else None  # „cwd=None”: tam, gdzie stoi
        self.fakty.polecenia += [(y, gdzie) for y in self._tresc_polecenia(co)[:_MAX_WARTOSCI]]

    def _tresc_polecenia(self, x: ast.expr | None, gl: int = 0) -> list[str]:
        """Polecenia, które może uruchomić „subprocess.run(x)”. Pusta lista: nie widać żadnego."""
        if x is None or gl > _GLEBOKO:
            return []
        if isinstance(x, (ast.List, ast.Tuple)):
            cale = [""]
            for y in x.elts:
                if isinstance(y, ast.Starred):  # „[*baza, 'push']”
                    slowa = self._tresc_polecenia(y.value, gl + 1) or [f'"{NIE_WIADOMO}"']
                else:
                    w = self.wartosc(y)
                    slowa = [f'"{NIE_WIADOMO}"' if w is None else " ".join(map(_cytuj, w))]
                cale = [f"{p} {q}".strip() for p in cale for q in slowa][:_MAX_WARTOSCI]
            return cale
        if isinstance(x, ast.Name):
            if x.id in self.w_toku:
                return []
            self.w_toku.add(x.id)
            z_kodu = [y for y, element in self.nadane.get(x.id, ()) if y is not None and not element]
            if x.id in self.parametry:  # „def run(cmd): subprocess.run(cmd)”
                funkcja, nr = self.parametry[x.id]
                for c in self._wywolana(funkcja):
                    z_nazwy = next((k.value for k in c.keywords if k.arg == x.id), None)
                    if (podane := z_nazwy or (c.args[nr] if nr < len(c.args) else None)) is not None:
                        z_kodu.append(podane)
            if x.id in self.reszta:  # „def git(*a): subprocess.run(['git', *a])”
                funkcja, nr = self.reszta[x.id]
                z_kodu += [ast.List(elts=c.args[nr:]) for c in self._wywolana(funkcja)]
            wynik = [y for co in z_kodu for y in self._tresc_polecenia(co, gl + 1)]
            if dalej := self.dopisane.get(x.id):
                dalej = sorted(dalej, key=lambda y: (y.lineno, y.col_offset))
                reszta = self._tresc_polecenia(ast.List(elts=dalej), gl + 1)[0]
                wynik = [f"{y} {reszta}".strip() for y in wynik]
            self.w_toku.discard(x.id)
            return list(dict.fromkeys(wynik))[:_MAX_WARTOSCI]
        if isinstance(x, ast.IfExp):
            return [*self._tresc_polecenia(x.body, gl + 1), *self._tresc_polecenia(x.orelse, gl + 1)]
        if isinstance(x, ast.Call):
            if self._koniec(x.func) == "split":  # „'git push'.split()”, „shlex.split(cmd)”
                tekst = x.args[0] if self._nazwa(x.func) == "shlex.split" and x.args else getattr(x.func, "value", None)
                return self._tresc_polecenia(tekst, gl + 1)
            if self._koniec(x.func) in ("list", "tuple") and len(x.args) == 1:
                return self._tresc_polecenia(x.args[0], gl + 1)
        if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add) and self._lista(x):
            lewe, prawe = self._tresc_polecenia(x.left, gl + 1), self._tresc_polecenia(x.right, gl + 1)
            return [f"{p} {q}" for p in lewe or [f'"{NIE_WIADOMO}"'] for q in prawe or [f'"{NIE_WIADOMO}"']]
        if (w := self.wartosc(x)) is not None:
            return w
        if isinstance(x, ast.JoinedStr):  # „rm -rf {folder}”
            czesci = []
            for c in x.values:
                w = self.wartosc(c.value if isinstance(c, ast.FormattedValue) else c)
                czesci.append(w[0] if w else "$nie_wiadomo")
            return ["".join(czesci)]
        return []

    def _lista(self, x: ast.expr | None, gl: int = 0) -> bool:
        """Czy to lista słów, a nie napis: „baza + ['push']”."""
        if isinstance(x, ast.BinOp):
            return self._lista(x.left, gl + 1) or self._lista(x.right, gl + 1)
        if isinstance(x, ast.Name) and gl < 4:
            return any(self._lista(y, gl + 1) for y, element in self.nadane.get(x.id, ()) if not element)
        return isinstance(x, (ast.List, ast.Tuple))

    def sciezki(self, x: ast.expr | None) -> list[str]:
        w = self.wartosc(x)
        return [NIE_WIADOMO] if w is None else w

    def czytaj(self) -> Fakty:
        martwe = self._martwe()
        for w in self.wezly:
            if isinstance(w, ast.Call) and id(w) not in martwe:
                self._wywolanie(w)
        return self.fakty

    def _martwe(self) -> set[int]:
        """Wnętrze funkcji, których ten plik nigdzie nie używa: uruchomiony jako skrypt ich nie wykona."""
        uzyte = {w.id for w in self.wezly if isinstance(w, ast.Name)} | {
            w.attr for w in self.wezly if isinstance(w, ast.Attribute)
        }
        if uzyte & {"getattr", "globals", "locals", "eval", "exec", "vars"}:  # nazwa funkcji może przyjść z tekstu
            return set()
        return {
            id(y)
            for w in self.wezly
            if isinstance(w, (ast.FunctionDef, ast.AsyncFunctionDef))
            and w.name not in uzyte
            and not w.decorator_list
            and not w.name.startswith(("__", "visit_", "do_", "test"))
            for y in ast.walk(w)
        }


def _cytuj(x: str) -> str:
    return x if re.fullmatch(r"[\w/.~=:@%+,-]+", x) else f'"{x}"' if x.startswith("$") else shlex.quote(x)


def python(kod: str, plik: str = "", argumenty: Iterable[str] = ()) -> Fakty | None:
    """None: to nie jest kod, który da się rozebrać."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            drzewo = ast.parse(kod.encode("utf-8", "replace").decode())
        return _Python(drzewo, plik, tuple(argumenty)).czytaj()
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


# --- JavaScript -------------------------------------------------------------------------------------------------------
_JS_USUWA = re.compile(
    r"(?<![\w$.])(?:(?:[\w$]*(?:fs|FS|promises|fse|fsp))\s*\.\s*(?:promises\s*\.\s*)?(?:rm|rmSync|unlink|unlinkSync|remove|removeSync)|"
    r"(?:rmSync|unlinkSync|unlink|rimraf(?:Sync|\.sync)?|Deno\.remove(?:Sync)?))\s*\("
)
_JS_USUWA_FOLDER = re.compile(r"(?<![\w$])rmdir(?:Sync)?\s*\(")  # razem z zawartością tylko z „recursive: true”
_JS_WYSYLA = re.compile(
    r"(?<![\w$.])(?:(?:axios|got|ky|superagent|\$http)\s*\.\s*(?:post|put|patch|delete)|(?:fetch|axios|got|request|ofetch|"
    r"https?\.request))\s*\("
)
_JS_METODA = re.compile(r"method[\"']?\s*:\s*[\"'`](?:POST|PUT|PATCH|DELETE)", re.I)
_JS_PROCES = re.compile(r"(?<![\w$])(?:exec|execSync|spawn|spawnSync|execFile|execFileSync)\s*\(")
_JS_NAPIS = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`", re.S)


def _js_bez_komentarzy(t: str) -> str:
    wzor = re.compile(rf"({_JS_NAPIS.pattern})|//[^\n]*|/\*.*?\*/", re.S)
    return wzor.sub(lambda m: m[1] or " ", t)


_JS_FS = r"[\"'](?:node:)?(?:fs(?:/promises)?|fs-extra)[\"']"
_JS_CP = r"[\"'](?:node:)?child_process[\"']"
_JS_POLECENIA = "execFileSync|execFile|execSync|exec|spawnSync|spawn"


def _js_wlasne_nazwy(t: str) -> str:
    """„require('fs').rmSync(…)”, „import F from 'fs'” i „import {rm as r} from 'fs/promises'” piszą się dalej jak „fs.rm”."""
    t = re.sub(rf"\brequire\({_JS_FS}\)\s*\.\s*promises\b(?!\s*\.)", "require('fs')", t)
    t = re.sub(rf"\brequire\({_JS_FS}\)\s*\.", "fs.", t)
    for x in set(re.findall(rf"(?<![\w$])([\w$]+)\s*(?:=\s*(?:require|await\s+import)\(|from\s*){_JS_FS}", t)) - {"fs"}:
        t = re.sub(rf"(?<![\w$.]){re.escape(x)}\s*\.", "fs.", t)
    for m in re.findall(rf"\{{([^{{}}]*)\}}\s*(?:=\s*require\(|from\s*){_JS_FS}", t):
        for co, nazwa in re.findall(
            r"\b(rm|rmSync|unlink|unlinkSync|remove|removeSync)\b(?:\s*(?:as\s|:)\s*([\w$]+))?", m
        ):
            t = re.sub(rf"(?<![\w$.]){re.escape(nazwa or co)}\s*\(", f"fs.{co}(", t)
    inne = [  # „import {execSync as e}”, „const run = promisify(exec)”
        y
        for m in re.findall(rf"\{{([^{{}}]*)\}}\s*(?:=\s*require\(|from\s*){_JS_CP}", t)
        for y in re.findall(rf"\b({_JS_POLECENIA})\b\s*(?:as\s|:)\s*([\w$]+)", m)
    ]
    obiecane = rf"([\w$]+)\s*=\s*[^\n;=]*\bpromisify\(\s*(?:[^()\n]*\.\s*)?({_JS_POLECENIA})\s*\)"
    for co, nazwa in (*inne, *((y, x) for x, y in re.findall(obiecane, t))):
        t = re.sub(rf"(?<![\w$.]){re.escape(nazwa)}\s*\(", f"{co}(", t)
    return t


def _js_argumenty(t: str, i: int) -> list[str]:
    """Argumenty wywołania, którego nawias otwiera się tuż przed `i`."""
    wynik, od, gleboko = [], i, 0
    while i < len(t):
        if m := _JS_NAPIS.match(t, i):
            i = m.end()
            continue
        z = t[i]
        if z in "([{":
            gleboko += 1
        elif z in ")]}":
            if not gleboko:
                break
            gleboko -= 1
        elif z == "," and not gleboko:
            wynik.append(t[od:i].strip())
            od = i + 1
        i += 1
    return [x for x in (*wynik, t[od:i].strip()) if x]


def _js_do_konca(t: str, i: int, koniec: str = ";,\n") -> str:
    """Wyrażenie od `i` do średnika, przecinka albo końca wiersza na tym samym poziomie nawiasów."""
    od, gleboko = i, 0
    while i < len(t):
        if m := _JS_NAPIS.match(t, i):
            i = m.end()
            continue
        z = t[i]
        gleboko += (z in "([{") - (z in ")]}")
        if gleboko < 0 or (not gleboko and z in koniec):
            break
        i += 1
    return t[od:i].strip() if koniec else t[od:i]


_W_TRAKCIE = "$w_trakcie"  # „p = join(p, 'a')”: zmienna, której wartość właśnie się liczy


class _Js:
    def __init__(self, kod: str, plik: str, argumenty: tuple[str, ...]) -> None:
        self.t = _js_wlasne_nazwy(_js_bez_komentarzy(kod))
        self.plik, self.argumenty = plik, argumenty
        self.znane: dict[str, str | None] = {}
        self.sciezki = re.findall(  # „const p = require('path')”
            r"(\w+)\s*(?:=\s*require\(|from\s*)[\"'](?:node:)?path[\"']", self.t
        )

    def _zgodna(self, wyrazenia: list[str], gl: int) -> str | None:
        """Wspólna wartość kilku miejsc: ta sama albo za każdym razem coś w nowym folderze tymczasowym."""
        w = {self.wartosc(x, gl + 1) for x in wyrazenia}
        if len(w) > 1:
            w.discard(_W_TRAKCIE)
        if len(w) == 1:
            return w.pop()
        nowe = all(x and x.startswith((SWOJE, _W_TRAKCIE)) and ".." not in x for x in w)
        return SWOJE if nowe and any(x and x.startswith(SWOJE) for x in w) else None

    def _z_funkcji(self, n: str, gl: int) -> str | None:
        """Co zwraca funkcja z tego samego pliku: „const katalog = (t) => { …; return k; }”."""
        n = re.escape(n)
        m = re.search(
            rf"\bfunction\s+{n}\s*\(|\b{n}\s*=\s*(?:async\s*)?(?:function\s*)?\(|\b{n}\s*=\s*\w+\s*=>\s*", self.t
        )
        if m is None:
            return None
        i = m.end()
        if m[0].endswith("("):
            i += len(self._do_konca(i, ""))
            i = (y.end() if (y := re.compile(r"\)\s*(?:=>\s*)?").match(self.t, i)) else i)  # fmt: skip
        if self.t[i : i + 1] != "{":
            return self._zgodna([self._do_konca(i)], gl)
        srodek = self._do_konca(i + 1, "")
        return self._zgodna([_js_do_konca(srodek, y.end()) for y in re.finditer(r"\breturn\s+", srodek)], gl)

    def wartosc(self, x: str, gl: int = 0) -> str | None:
        x = re.sub(r"^await\s+", "", x.strip())
        if gl > _GLEBOKO or not x:
            return None
        if (m := _JS_NAPIS.match(x)) and m.end() == len(x):
            if x[0] != "`":
                return x[1:-1]
            czesci = re.split(r"\$\{([^{}]*)\}", x[1:-1])
            w = [c if i % 2 == 0 else self.wartosc(c, gl + 1) for i, c in enumerate(czesci)]
            return None if None in w else "".join(c or "" for c in w)
        if (m := re.match(r"(?:(\w+)\s*\.\s*)?(?:join|resolve)\s*\(", x)) and m[1] in (None, "path", *self.sciezki):
            razem = ""
            for a in _js_argumenty(x, m.end()):
                if (w := self.wartosc(a, gl + 1)) is None:
                    return None
                razem = _sciezka(razem, w)
            return razem
        if m := re.match(r"new\s+URL\s*\(", x):  # „new URL('/a', BAZA)”
            a = [self.wartosc(y, gl + 1) for y in _js_argumenty(x, m.end())]
            if not a or None in a:
                return a[1] if len(a) > 1 else None  # ścieżki nie widać, ale dokąd to idzie, widać
            return (
                a[0]
                if len(a) == 1 or "://" in (a[0] or "")
                else f"{(a[1] or '').rstrip('/')}/{(a[0] or '').lstrip('/')}"
            )
        if re.fullmatch(r"(?:os\s*\.\s*)?homedir\(\)|process\.env\.HOME", x):
            return "~"
        if re.fullmatch(r"(?:os\s*\.\s*)?tmpdir\(\)|process\.env\.TMPDIR", x):
            return "$TMPDIR"
        if re.match(r"(?:[\w$]+\.)*mkdtemp(?:Sync)?\s*\(", x):
            return SWOJE
        if m := re.match(r"(?:[\w$]+\.)*realpath(?:Sync)?\s*\(", x):
            return self.wartosc(_js_argumenty(x, m.end())[0], gl + 1) if _js_argumenty(x, m.end()) else None
        if (m := re.match(r"([\w$]+)\s*\(", x)) and x.endswith(")"):
            return self._z_funkcji(m[1], gl + 1)
        if x == "process.cwd()":
            return "."
        if x == "__filename":
            return self.plik
        if x in ("__dirname", "import.meta.dirname"):
            return _nad(self.plik)
        if m := re.fullmatch(r"process\.argv\[(\d+)\]", x):
            nr = int(m[1]) - 2
            return self.argumenty[nr] if 0 <= nr < len(self.argumenty) else None
        if re.fullmatch(r"[\w$]+", x) and not x.isdigit():
            if x not in self.znane:
                self.znane[x] = _W_TRAKCIE
                nadane = re.finditer(rf"(?<![\w$.]){re.escape(x)}\s*(?::\s*\w+\s*)?=(?![=>])\s*", self.t)
                w = self._zgodna([self._do_konca(m.end()) for m in nadane], gl)
                self.znane[x] = None if w and _W_TRAKCIE in w else w
            return self.znane[x]
        czesci = re.split(r"\s*\+\s*", x)
        if len(czesci) > 1 and all(re.match(r"[\w$.\"'`]", c) for c in czesci):
            w = [self.wartosc(c, gl + 1) for c in czesci]
            return None if None in w else "".join(c or "" for c in w)
        return None

    def _do_konca(self, i: int, koniec: str = ";,\n") -> str:
        return _js_do_konca(self.t, i, koniec)

    def _adres(self, x: str) -> str | None:
        w = self.wartosc(x)
        if w is None and (m := re.match(r"[\"'`](https?://[^/$\"'`{]+)", x)):
            return m[1]
        if w is None and re.fullmatch(r"`\$\{[\w$]+\}.*`", x, re.S):  # `${BAZA}/zapisz`
            w = self.wartosc(x[3 : x.index("}")])
        return w

    def czytaj(self) -> Fakty:
        f = Fakty(zmienia_folder="process.chdir" in self.t)
        for m in re.finditer(r"\b(?:rename|symlink|link)(?:Sync)?\s*\(", self.t):
            a = _js_argumenty(self.t, m.end())
            f.przenosi.append((self.wartosc(a[1]) if len(a) > 1 else None) or NIE_WIADOMO)
        for m in _JS_USUWA.finditer(self.t):
            a = _js_argumenty(self.t, m.end())
            f.kasuje.append((self.wartosc(a[0]) if a else None) or NIE_WIADOMO)
        for m in _JS_USUWA_FOLDER.finditer(self.t):
            a = _js_argumenty(self.t, m.end())
            if len(a) > 1 and re.search(r"\brecursive\s*:\s*true", self._z_nazwy(a[1])):
                f.kasuje.append(self.wartosc(a[0]) or NIE_WIADOMO)
        for nazwa, opcje in re.findall(
            r"([\w$]+)\s*=\s*(?:axios|got|ky|require\([\"']axios[\"']\))\s*\.\s*(?:create|extend)\(([^)]*)", self.t
        ):
            baza = re.search(r"\b(?:baseURL|prefixUrl)\s*:\s*([^,}\n]+)", opcje)
            for m in re.finditer(rf"(?<![\w$.]){re.escape(nazwa)}\s*\.\s*(?:post|put|patch|delete)\s*\(", self.t):
                adres = self._adres(_js_argumenty(self.t, m.end())[0]) if _js_argumenty(self.t, m.end()) else None
                if gdzie := adres if adres and "://" in adres else self._adres(baza[1].strip()) if baza else None:
                    f.wysyla.append(gdzie)
        for m in _JS_WYSYLA.finditer(self.t):
            a = _js_argumenty(self.t, m.end())
            if not a:
                continue
            metoda = re.search(r"\.\s*(?:post|put|patch|delete)\s*\($", m[0])
            a = [a[0], *map(self._z_nazwy, a[1:])]
            if metoda or any(map(_JS_METODA.search, a)):
                adres = re.search(r"\b(?:url|hostname|host)\s*:\s*([^,}\n]+)", a[0]) if a[0].startswith("{") else None
                if gdzie := self._adres(adres[1] if adres else a[0]):
                    f.wysyla.append(gdzie)
                elif re.search(r"readFile|createReadStream|\bBun\.file\b", " ".join(a)):
                    f.wysyla.append(NIE_WIADOMO)
        f.pisze_do_ludzi = bool(re.search(r"\.sendMail\s*\(", self.t))
        if re.search(r"child_process|execa|\bBun\b", self.t):
            for m in _JS_PROCES.finditer(self.t):
                self._proces(f, _js_argumenty(self.t, m.end()))
        if re.search(r"(?:from\s*|require\()[\"'](?:zx|bun)[\"']", self.t):  # „await $`rm -rf …`”
            for m in re.finditer(r"(?<![\w$])\$(?=`)", self.t):
                if y := _JS_NAPIS.match(self.t, m.end()):
                    self._proces(f, [y[0]])
        return f

    def _z_nazwy(self, x: str) -> str:
        """Opcje podane nazwą: „const o = {method: 'POST'}; fetch(url, o)”."""
        if not re.fullmatch(r"[\w$]+", x):
            return x
        nadane = re.finditer(rf"(?<![\w$.]){re.escape(x)}\s*(?::\s*\w+\s*)?=(?![=>])\s*", self.t)
        return " ".join([self._do_konca(m.end()) for m in nadane]) or x

    def _proces(self, f: Fakty, a: list[str]) -> None:
        if not a:
            return
        cale = next((x for x in a[1:] if x.startswith("{")), "")
        m = re.search(r"\bcwd\s*:\s*([^,}\n]+)", cale)
        gdzie = (self.wartosc(m[1]) or NIE_WIADOMO) if m else None
        if len(a) > 1 and a[1].startswith("["):
            slowa = [a[0], *_js_argumenty(a[1], 1)]
            f.polecenia.append(
                (" ".join(f'"{NIE_WIADOMO}"' if (w := self.wartosc(x)) is None else _cytuj(w) for x in slowa), gdzie)
            )
        elif (w := self.wartosc(a[0])) is not None:
            f.polecenia.append((w, gdzie))
        elif a[0][:1] == "`":
            f.polecenia.append((re.sub(r"\$\{([^{}]*)\}", lambda m: self.wartosc(m[1]) or "$nie_wiadomo", a[0][1:-1]), gdzie))  # fmt: skip


def javascript(kod: str, plik: str = "", argumenty: Iterable[str] = ()) -> Fakty:
    return _Js(kod, plik, tuple(argumenty)).czytaj()
