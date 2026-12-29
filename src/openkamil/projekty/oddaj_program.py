"""Program na inny komputer: paczka ZIP z projektu, która sama wybiera wolny adres i otwiera przeglądarkę.

Człowiek dostaje dokładnie to polecenie, którym chwilę wcześniej ruszyła próba: ta sama paczka, rozpakowana w pustym
folderze, bez pakietów, które Kamil ma u siebie. W paczce nie ma wpisów, haseł ani ustawień OpenKamila.
"""

from __future__ import annotations

import ast
import http.client
import importlib.metadata
import io
import json
import re
import secrets
import shlex
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import komputer, projekty
from openkamil.pamiec import BladPamieci
from openkamil.projekty import kopiuj, pliki, program_startowy, rejestr, serwer, zapisy
from openkamil.projekty.rejestr import USTAWIENIA, Projekt, Ustawienia

if TYPE_CHECKING:
    from collections.abc import Iterable

    from openkamil.narzedzia import Narzedzie, Praca

MAX_PLIKOW = 5000
MAX_RAZEM = 200 * 1024 * 1024
PROBA_S = 240  # razem z pobraniem pakietów
_PYTHON = frozenset({"python", "python3", "py"})
_MODULY = frozenset({"uvicorn", "flask", "gunicorn", "hypercorn", "waitress", "streamlit", "gradio", "django"})
_NODE = frozenset({"node", "npm", "npx", "tsx", "next", "vite"})
_ZMIENNA = re.compile(r"[A-Za-z_]\w*=")
_SLUCHA = re.compile(
    r"\bapp\.run\(|uvicorn\.run\(|\bserve_forever\(|HTTPServer\(|make_server\(|\.listen\(\s*(?:\d|port|process\.env)|"
    r"\bweb\.run_app\(|launch\(\s*server_port",
    re.I,
)
_KOD = (".py", ".js", ".mjs", ".cjs", ".ts")

BEZ_PROGRAMU = (
    "to zwykła strona bez własnego programu, więc nie potrzebuje uruchamiania: spakuj jej pliki do ZIP "
    "(powloka_uruchom) i oddaj przez plik_wyslij, a index.html otworzy się po dwukliku"
)
ZBIORY = (
    "ta strona zapisuje wpisy przez OpenKamila, więc na innym komputerze nic by nie zapisała. Dodaj jej własny program z "
    "bazą (np. Python i SQLite), podaj go w projekt_uruchom jako „start”, sprawdź i spakuj jeszcze raz"
)


# --- co się uruchamia -------------------------------------------------------------------------------------------------
def kroki(start: str) -> tuple[str, list[dict[str, Any]]]:
    """„python” albo „node” i kolejne polecenia bez powłoki, bo na Windowsie jest inna niż ta, w której Kamil próbował."""
    zle = BladPamieci(
        f"polecenia „{start}” nie przeniosę na inny komputer. „start” ma być zwykłym uruchomieniem programu, np. python3 "
        "app.py albo node server.js (kilka po kolei połącz przez &&). Zmień je w projekt_uruchom, a resztę zrób w kodzie"
    )
    try:
        slowa = shlex.split(start.replace("&&", " && "))
    except ValueError:
        raise zle from None
    if re.search(r"[|;<>`]|\$\(|(?<!&)&(?!&)", start):
        raise zle
    grupy: list[list[str]] = [[]]
    for s in slowa:
        if s == "&&":
            grupy.append([])
        else:
            grupy[-1].append(s)
    wynik, rodzaje = [], []
    for g in grupy:
        zmienne = {}
        while g and (_ZMIENNA.match(g[0]) or g[0] in ("exec", "env")):
            if "=" in g[0]:
                n, _, w = g[0].partition("=")
                zmienne[n] = w
            g = g[1:]
        if not g:
            raise zle
        program, reszta = Path(g[0]).name, g[1:]
        if program in ("pip", "pip3") or (program in _PYTHON and reszta[:2] == ["-m", "pip"]):
            continue  # pakiety instaluje uruchom.py
        if program == "npm" and reszta[:1] in (["install"], ["ci"], ["i"]):
            continue
        if program in _PYTHON:
            while reszta and reszta[0] in ("-u", "-B", "-3"):
                reszta = reszta[1:]
            if not reszta or reszta[0].startswith("-") and reszta[0] != "-m" or reszta == ["-m"]:
                raise zle
            rodzaje.append("python")
        elif program in _MODULY:
            reszta = ["-m", program, *reszta]
            rodzaje.append("python")
        elif program in _NODE:
            reszta = [program, *reszta]
            rodzaje.append("node")
        else:
            raise zle
        wynik.append({"argumenty": reszta, "zmienne": zmienne})
    if not wynik or len(set(rodzaje)) != 1:
        raise zle
    return rodzaje[0], wynik


# --- co jest w paczce -------------------------------------------------------------------------------------------------
def _zbierz(x: Projekt, u: Ustawienia) -> tuple[dict[str, bytes], list[str]]:
    """Pliki programu i nazwy tych, które zostają u Kamila, bo mają w sobie wpisy."""
    wynik: dict[str, bytes] = {}
    pominiete: list[str] = []
    razem = 0
    pomijaj = kopiuj.PAKIETY | kopiuj.ZBEDNE | {program_startowy.FOLDER}
    for nazwa, st in pliki.przejdz(x.praca, x.folder, pomijaj=pomijaj):
        if nazwa in (USTAWIENIA, program_startowy.NAZWA_PY, program_startowy.NAZWA_JS):
            continue
        droga = f"{x.folder}/{nazwa}"
        z_wpisami = bool(u.dane) and nazwa.startswith(f"{u.dane}/")
        if z_wpisami or nazwa.endswith(zapisy.OBOK) or zapisy.rodzaj(x.praca, droga) == "sqlite":
            if not nazwa.endswith(zapisy.OBOK):
                pominiete.append(nazwa)
            continue
        razem += st.st_size
        if razem > MAX_RAZEM or len(wynik) >= MAX_PLIKOW:
            raise BladPamieci(
                f"projekt jest za duży na paczkę (ponad {MAX_RAZEM // 2**20} MB albo {MAX_PLIKOW} plików). Usuń z jego "
                "folderu to, czego program nie używa"
            )
        wynik[nazwa] = pliki.czytaj(x.praca, droga, MAX_RAZEM)
    return wynik, pominiete


def _importy(zrodla: Iterable[bytes]) -> set[str]:
    """Moduły, bez których program nie ruszy. Import w „try” bywa dodatkiem, więc go nie wymagamy."""
    wynik: set[str] = set()

    def idz(w: ast.AST) -> None:
        if isinstance(w, ast.Try):
            for d in (*w.handlers, *w.orelse, *w.finalbody):
                idz(d)
            return
        if isinstance(w, ast.Import):
            wynik.update(a.name.partition(".")[0] for a in w.names)
        elif isinstance(w, ast.ImportFrom) and w.module and not w.level:
            wynik.add(w.module.partition(".")[0])
        for d in ast.iter_child_nodes(w):
            idz(d)

    for z in zrodla:
        try:
            idz(ast.parse(z))
        except (SyntaxError, ValueError):
            continue  # błąd w kodzie pokaże próba
    return wynik


def _norma(nazwa: str) -> str:
    return re.sub(r"[-_.]+", "-", nazwa).lower()


def _wydania(x: Projekt) -> dict[str, tuple[str, str]]:
    """Moduł → (pakiet, wersja) z tego, co Kamil ma zainstalowane: najpierw jego pakiety, potem wbudowane."""
    wynik: dict[str, tuple[str, str]] = {}
    for gdzie in ([str(k / "python") for k in komputer._pakiety(x.praca)], None):
        znalezione = importlib.metadata.distributions(path=gdzie) if gdzie else importlib.metadata.distributions()
        for d in znalezione:
            nazwa = d.metadata["Name"] if d.metadata else None
            if not nazwa or _norma(nazwa) == "openkamil":
                continue
            for f in d.files or ():
                gora = f.parts[0]
                modul = gora.partition(".")[0] if len(f.parts) == 1 else gora
                if modul.isidentifier() and (len(f.parts) > 1 or gora.endswith((".py", ".so", ".pyd"))):
                    wynik.setdefault(modul, (nazwa, d.version))
    return wynik


def _dopisz_wymagania(x: Projekt, zebrane: dict[str, bytes], polecenia: list[dict[str, Any]]) -> list[str]:
    """Pakiety, których program używa, a requirements.txt ich nie wymienia: bez nich nie ruszy na innym komputerze."""
    tutejsze = {n.split("/")[-2] if n.endswith("/__init__.py") else Path(n).stem for n in zebrane if n.endswith(".py")}
    tutejsze |= {c for n in zebrane if n.endswith(".py") for c in n.split("/")[:-1]}
    potrzebne = _importy(t for n, t in zebrane.items() if n.endswith(".py"))
    potrzebne |= {k["argumenty"][1].partition(".")[0] for k in polecenia if k["argumenty"][0] == "-m"}
    potrzebne -= tutejsze | set(sys.stdlib_module_names) | {"__future__"}
    if not potrzebne:
        return []
    stare = zebrane.get("requirements.txt", b"").decode("utf-8", "replace")
    sa = {_norma(m[0]) for w in stare.splitlines() if (m := re.match(r"\s*[A-Za-z0-9][\w.-]*", w))}
    wydania = _wydania(x)
    nowe = sorted({wydania[m] for m in potrzebne if m in wydania and _norma(wydania[m][0]) not in sa})
    if nowe:
        linie = [w for w in stare.splitlines() if w.strip()] + [f"{n}=={v}" for n, v in nowe]
        zebrane["requirements.txt"] = ("\n".join(linie) + "\n").encode()
    return [n for n, _ in nowe]


def _czytaj_mnie(tytul: str, js: bool) -> str:
    plik = program_startowy.NAZWA_JS if js else program_startowy.NAZWA_PY
    program = "node" if js else "python3"
    czego, skad = ("Node.js", "nodejs.org") if js else ("Python 3", "python.org/downloads")
    return (
        f"{tytul}\n\n"
        f"Potrzebny jest {czego} ({skad}).\n"
        f"Mac, Linux: otwórz Terminal, wpisz „{program} ” ze spacją, przeciągnij do okna plik {plik} i naciśnij Enter.\n"
        "Windows: kliknij dwa razy plik Uruchom.bat.\n"
        "Program sam wybierze wolny adres i otworzy przeglądarkę. Pierwszy start może potrwać minutę i wymaga internetu.\n"
        "Wpisy zostają w tym folderze.\n\n"
        f"You need {czego} ({skad}).\n"
        f"Mac, Linux: open Terminal, type “{program} ” with a space, drag {plik} into the window and press Enter.\n"
        "Windows: double-click Uruchom.bat.\n"
        "The app picks a free address and opens your browser. The first start may take a minute and needs internet.\n"
    )


def _zip(korzen: str, zebrane: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for nazwa, tresc in sorted(zebrane.items()):
            z.writestr(f"{korzen}/{nazwa}", tresc)
    return b.getvalue()


def _paczka(x: Projekt, u: Ustawienia) -> tuple[bytes, bool, list[str], list[str]]:
    """(ZIP, czy Node, wpisy bez miejsca w paczce, dopisane pakiety)"""
    rodzaj, polecenia = kroki(u.start or "")
    js = rodzaj == "node"
    zebrane, pominiete = _zbierz(x, u)
    dopisane = [] if js else _dopisz_wymagania(x, zebrane, polecenia)
    foldery = {str(Path(n).parent) for n in pominiete} | ({u.dane} if u.dane else set())
    pakiety = False
    if js:
        try:
            pakiety = bool(json.loads(zebrane.get("package.json", b"{}")).get("dependencies"))
        except (ValueError, AttributeError):
            raise BladPamieci(
                "package.json projektu nie jest poprawnym JSON-em. Popraw go i spakuj jeszcze raz"
            ) from None
    obok = program_startowy.FOLDER
    opis = {
        "kroki": polecenia,
        "foldery": sorted(foldery - {"."}),
        "pakiety": pakiety,
        "python": list(sys.version_info[:2]),
    }
    zebrane[f"{obok}/program.json"] = json.dumps(opis, ensure_ascii=False, indent=1).encode()
    if js:
        zebrane[program_startowy.NAZWA_JS] = program_startowy.NODE.encode()
        zebrane[f"{obok}/start.cjs"] = serwer._NODE.encode()
        zebrane["Uruchom.bat"] = program_startowy.WINDOWS_JS.encode()
    else:
        zebrane[program_startowy.NAZWA_PY] = program_startowy.PYTHON.encode()
        zebrane[f"{obok}/sitecustomize.py"] = serwer._PYTHON.encode()
        zebrane["Uruchom.bat"] = program_startowy.WINDOWS_PY.encode()
    zebrane["CZYTAJ.txt"] = _czytaj_mnie(u.tytul, js).encode("utf-8-sig")
    return _zip(x.nazwa, zebrane), js, pominiete, dopisane


# --- próba ------------------------------------------------------------------------------------------------------------
def _odpowiedz(s: serwer.Serwer, port: int) -> int:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.sock = serwer._polacz(s, port, 30.0)
    try:
        c.request("GET", "/", headers={"Accept": "text/html"})
        return c.getresponse().status
    finally:
        c.close()


def wyprobuj(x: Projekt, paczka: bytes, js: bool) -> None:
    """Uruchamia rozpakowaną paczkę tym poleceniem, które dostanie człowiek. BladPamieci mówi, co poprawić."""
    komputer._wymagaj_piaskownicy()
    # Spacja w nazwie, bo u człowieka folder Pobrane też bywa w ścieżce ze spacją.
    folder = f".spakowane {secrets.token_hex(4)}"
    try:
        with zipfile.ZipFile(io.BytesIO(paczka)) as z:
            for n in z.namelist():
                pliki.zapisz(x.praca, f"{folder}/{n}", z.read(n))
        _uruchom_probe(x, f"{folder}/{x.nazwa}", js)
    finally:
        kopiuj.usun(x.praca, folder)


def _uruchom_probe(x: Projekt, folder: str, js: bool) -> None:
    porty = serwer._wolne_porty()
    przebieg = komputer._Przebieg(
        x.praca,
        x.praca / komputer.DO_WATKU,
        PROBA_S,
        powloka=True,
        siec=komputer.internet(),
        nasluch=porty,
        na_koniec_s=serwer.KONIEC_S,
    )
    s = serwer.Serwer(x, przebieg, porty)
    otwarte: list[Path] = []

    def zmienne(tmp: Path, _env: dict[str, str]) -> dict[str, str]:
        """Środowisko jak u człowieka: bez pakietów Kamila, a przeglądarkę zastępuje notatka z adresem."""
        s.tmp = tmp
        notatka = tmp / "otwarte.txt"
        komputer._shim(tmp / "bin", "przegladarka", f'printf %s "$1" > {shlex.quote(str(notatka))}')
        otwarte.append(notatka)
        pip = str(komputer._pip() or "")
        return {
            "PYTHONPATH": pip,
            "KAMIL_PYTHONPATH": pip,
            "PYTHONUNBUFFERED": "1",
            "KAMIL_PORTY": ",".join(map(str, porty)),  # piaskownica pozwala słuchać tylko na nich
            "BROWSER": str(tmp / "bin" / "przegladarka"),
        }

    przebieg.zmienne = zmienne
    program, plik = ("node", program_startowy.NAZWA_JS) if js else ("python3", program_startowy.NAZWA_PY)
    polecenie = f"{program} {shlex.quote(f'{folder}/{plik}')}"
    bledy: list[str] = []

    def praca() -> None:
        try:
            s.wynik = przebieg.wykonaj(lambda tmp: komputer._skrypt_powloki(polecenie, tmp, PROBA_S, praca=x.praca))
        except Exception as e:
            bledy.append(f"{type(e).__name__}: {e}")
        finally:
            s.skonczony.set()

    watek = threading.Thread(target=praca, name=f"spakowany-{x.id}", daemon=True)
    watek.start()
    try:
        koniec = time.monotonic() + PROBA_S
        while time.monotonic() < koniec and not s.skonczony.is_set():
            if otwarte and otwarte[0].is_file() and (adres := otwarte[0].read_text("utf-8").strip()):
                port = int(adres.rsplit(":", 1)[-1].strip("/"))
                if (stan := _odpowiedz(s, port)) >= 500:
                    raise BladPamieci(_nie_dziala(f"strona główna odpowiada błędem {stan}", s))
                return
            time.sleep(0.2)
        if bledy:
            raise BladPamieci(f"próby paczki nie udało się zacząć ({bledy[0]}). Spróbuj jeszcze raz")
        czemu = "skończył się od razu" if s.skonczony.is_set() else f"przez {PROBA_S} s nie otworzył strony"
        raise BladPamieci(_nie_dziala(czemu, s))
    finally:
        przebieg.zatrzymaj.set()
        watek.join(20)


def _nie_dziala(czemu: str, s: serwer.Serwer) -> str:
    dziennik = s.dziennik(3000)
    if not komputer.internet() and "pip" in dziennik:
        dalej = "Kamil nie ma teraz dostępu do internetu, więc nie pobrał pakietów i nie sprawdził programu"
    else:
        dalej = (
            "Popraw kod projektu i spakuj jeszcze raz. Pakiety Pythona wymień w requirements.txt, a pakiety Node w "
            "„dependencies” w package.json"
        )
    return f"paczki nie oddałem: w czystym folderze program {czemu}. {dalej}.\n\nOstatnie linie:\n{dziennik}"


# --- narzędzie --------------------------------------------------------------------------------------------------------
def _spakuj(p: Praca, a: dict) -> str:
    from openkamil.narzedzia import _limit_wysylki, _rozmiar, _wskaz, za_duzy
    from openkamil.projekty.narzedzia_projektow import _projekt

    if p.przeglad:
        raise BladPamieci("po zakończonej pracy nic już nie idzie do człowieka")
    x = _projekt(p, a)
    u = rejestr.ustawienia_projektu(x)
    if u.zbiory:
        raise BladPamieci(ZBIORY)
    if u.rodzaj != "aplikacja":
        raise BladPamieci(BEZ_PROGRAMU)
    paczka, js, pominiete, dopisane = _paczka(x, u)
    nazwa = f"{x.nazwa}.zip"
    limit, gdzie = _limit_wysylki(p)
    if len(paczka) > limit:
        raise BladPamieci(za_duzy(nazwa, len(paczka), limit, gdzie))
    try:
        wyprobuj(x, paczka, js)
    except (OSError, http.client.HTTPException) as e:
        raise BladPamieci(f"paczki nie udało się sprawdzić ({e}), więc jej nie oddałem. Spróbuj jeszcze raz") from e
    plik = p.katalog_wynikow() / nazwa
    plik.write_bytes(paczka)
    _wskaz(p, plik, "program na inny komputer", samo=True)
    program, start = ("node", program_startowy.NAZWA_JS) if js else ("python3", program_startowy.NAZWA_PY)
    czego = "Node.js z nodejs.org" if js else "Python 3 z python.org"
    linie = [
        f"„{nazwa}” ({_rozmiar(len(paczka))}) pójdzie z Twoją odpowiedzią. Sprawdzone przed chwilą na rozpakowanej paczce "
        f"w pustym folderze: polecenie „{program} {start}” uruchomiło program, a strona się otworzyła.",
        f"Przepisz człowiekowi dokładnie to: 1. Rozpakuj plik. 2. Na Macu otwórz Terminal, wpisz „{program} ” ze spacją, "
        f"przeciągnij do okna plik {start} i naciśnij Enter; na Windowsie kliknij dwa razy Uruchom.bat. Przeglądarka "
        f"otworzy się sama. Potrzebny jest {czego}. Nie podawaj innego polecenia ani adresu z numerem portu: program sam "
        "wybiera wolny.",
        "Każda kopia ma osobne wpisy. Program działa tylko na komputerze, na którym go uruchomiono, więc kilku osobom "
        "wspólnych wpisów nie da.",
        "Startu na Windowsie nie sprawdziłem.",
    ]
    if pominiete:
        linie.append(f"Bez wpisów, paczka zaczyna od zera: {', '.join(pominiete[:5])}.")
    if dopisane:
        linie.append(f"Do requirements.txt w paczce dopisane: {', '.join(dopisane)}.")
    return "\n".join(linie)


# --- podpowiedź przy zwykłym wysyłaniu pliku --------------------------------------------------------------------------
def uwaga(plik: Path) -> str:
    """Do plik_wyslij: ten plik to program ze stroną na stałym adresie. "" gdy nie albo gdy to nasza paczka."""
    try:
        if plik.suffix.lower() in _KOD:
            tresci = [plik.read_bytes()[:400_000]]
        elif plik.suffix.lower() == ".zip":
            with zipfile.ZipFile(plik) as z:
                nazwy = z.namelist()
                if any(n.endswith(f"/{program_startowy.FOLDER}/program.json") for n in nazwy):
                    return ""
                kod = [n for n in nazwy if n.endswith(_KOD) and not kopiuj.PAKIETY & set(n.split("/"))][:40]
                tresci = [z.read(n) for n in kod if z.getinfo(n).file_size < 400_000]
        else:
            return ""
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return ""
    if not any(_SLUCHA.search(t.decode("utf-8", "replace")) for t in tresci):
        return ""
    return (
        "to program z własną stroną: na stałym porcie (8000, 3000, 5000) często nie wstanie, bo adres bywa zajęty, także "
        "przez OpenKamila. Gdy człowiek ma go używać, a nie czytać kod, przenieś go do projekty/<nazwa>/, sprawdź przez "
        "projekt_uruchom i daj działający przez projekt_pokaz, a gdy prosił o plik, przez projekt_spakuj: paczka sama "
        "wybierze wolny adres i otworzy przeglądarkę. Ten plik wtedy cofnij"
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie
    from openkamil.projekty.narzedzia_projektow import _z_dysku

    return [
        Narzedzie(
            "projekt_spakuj",
            "Oddaj aplikację, grę albo program z własnym serwerem jako plik, który człowiek uruchomi sam, bez OpenKamila, "
            "np. na innym komputerze. Paczka ZIP sama wybiera wolny adres, instaluje potrzebne pakiety i otwiera "
            "przeglądarkę. Przed oddaniem uruchamiam ją w czystym folderze tym samym poleceniem, które dostaniesz do "
            "przekazania. Bez wpisów i haseł. Gdy wystarczy klikać na komputerze z OpenKamilem, lepszy jest projekt_pokaz.",
            {"nazwa": ("string", True, "nazwa projektu; samotny plik z kodem najpierw uruchom przez projekt_uruchom")},
            _z_dysku(_spakuj),
            w_katalogu=True,
            wlaczone=projekty.dostepne,
            pliki=True,
            powtarzalne=True,
            skrot="Daj program albo aplikację jako plik do uruchomienia na innym komputerze, sprawdzony przed oddaniem",
        )
    ]
