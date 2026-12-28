"""Trzy miejsca projektu: folder roboczy Kamila, kopia do prób i wersja ludzi z ich wpisami.

Dopóki wszystko działało w jednym folderze i na jednej bazie, Kamil, sprawdzając swoją zmianę, klikał „Usuń” na wpisach
prawdziwych osób. Teraz pilnuje tego kod, a nie polecenie:

- folder roboczy (`<praca>/projekty/<nazwa>`): tu Kamil pisze i buduje. Żaden program projektu stąd nie działa;
- kopia do prób (`<id>--proba.localhost`): kod roboczy i świeża kopia danych ludzi. Wolno na niej wszystko, ginie po
  pokazaniu nowej wersji;
- wersja ludzi (`<id>.localhost`): to, co człowiek otwiera z rozmowy, i jedyne prawdziwe wpisy. Zmienia ją tylko `wydaj`.

Foldery kopii i wersji ludzi leżą obok folderu rozmowy (`<zespół>.ludzie-<id>`), poza zasięgiem programów i poleceń
Kamila z rozmowy. `wydaj` składa nowy folder z nowego kodu i z tego, co zapisali ludzie, robi kopię zapasową, podmienia
foldery i sprawdza, czy program wstał i czy wpisy zostały. Gdy nie, wraca poprzednia wersja.

Co jest wpisem ludzi, poznajemy po spisie plików z chwili wydania: plik nowy albo zmieniony od tego czasu zapisał
program, a nie Kamil.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from openkamil import komputer
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.projekty import dane, kopiuj, pliki, rejestr, serwer, zapisy
from openkamil.projekty.rejestr import FOLDER, PROBA, USTAWIENIA, Projekt, Ustawienia

log = logging.getLogger(__name__)

LUDZIE_FOLDER, PROBA_FOLDER = "ludzie", "proba"
PROBA_S = 24 * 3600  # nieużywana kopia do prób znika po dobie
KOPII = 12
KOPIE_RAZEM = 1024 * 1024 * 1024
KLIKNIECIA_S = 600
KOPII_ZAWSZE = 3  # tyle ostatnich zostaje, choćby były duże
PRZED_USUNIECIEM = "przed usunięciem"  # tak zaczyna się powód kopii, które czekają 30 dni (`przywracanie.czeka`)
KOPII_USUNIETYCH, USUNIETE_RAZEM = 200, 5 * 1024 * 1024 * 1024  # bezpiecznik miejsca na dysku
KONCZENIE_S = 3.0  # tyle przed podmianą czekamy na zapytania, które już trwają
KOD = frozenset(
    "js mjs cjs jsx ts tsx mts cts py rb php go rs java html htm css scss less vue svelte astro map wasm sh".split()
)
# Pliki budowania: narzędzia dopisują w nich coś same, ale to dalej kod, a nie wpisy ludzi.
_ZAWSZE_KOD = frozenset(
    {
        USTAWIENIA,
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lockb",
        "uv.lock",
        "requirements.txt",
        "tsconfig.json",
        "next-env.d.ts",
        "tsconfig.tsbuildinfo",
    }
)
_BAZY = frozenset({"db", "sqlite", "sqlite3", "db3"})
_ZBUDOWANE = frozenset({"dist", "build", "out"})
_SAMO_BUDOWANIE = frozenset({".next", ".nuxt", ".svelte-kit", ".vite", ".parcel-cache"})
_NIE_DANE = frozenset(
    {
        FOLDER,
        komputer.DO_WATKU,
        komputer.PAKIETY,
        komputer.ZALACZNIKI,
        komputer.W_TLE,
        komputer.ROBOCZE,
        ".npm",
        ".node-gyp",
        "Library",
        *kopiuj.ZBEDNE,
    }
)

Spis = dict[str, list[int]]  # ścieżka w folderze projektu -> [rozmiar, czas zmiany]

_blokada = threading.Lock()
_blokady: dict[str, threading.RLock] = {}
_zmieniane: set[str] = set()  # wersja ludzi jest właśnie podmieniana


class BladStraty(BladPamieci):
    """Nowa wersja zgubiłaby wpisy ludzi, więc jej nie wydaliśmy."""

    def __init__(self, tekst: str, strata: list[str]) -> None:
        super().__init__(tekst)
        self.strata = strata


def blokada(id_: str) -> threading.RLock:
    with _blokada:
        return _blokady.setdefault(id_projektu(id_), threading.RLock())


# --- gdzie co leży ----------------------------------------------------------------------------------------------------
def czy_proba(id_: str) -> bool:
    return id_.endswith(PROBA)


def id_projektu(id_: str) -> str:
    return id_.removesuffix(PROBA)


def zmieniany(id_: str) -> bool:
    return id_ in _zmieniane


def _obok(p: Projekt, co: str) -> Path:
    """Folder obok folderu rozmowy. Część przed kropką to zespół, więc program dalej czyta pliki i pakiety zespołu, a
    niczego poza swoim folderem nie zapisze (`komputer.folder_zespolu`)."""
    return p.praca.parent / f"{p.praca.name}{'-' if '.' in p.praca.name else '.'}{co}-{p.id}"


def folder_wspolnego(nazwa: str) -> bool:
    """Czy to folder projektu z rozmowy całego zespołu (a nie prywatnej): `T1.ludzie-<id>`."""
    return nazwa.partition(".")[2].startswith((f"{LUDZIE_FOLDER}-", f"{PROBA_FOLDER}-"))


def folder_proby(nazwa: str) -> bool:
    return re.search(rf"[.-]{PROBA_FOLDER}-[a-z0-9-]+-[0-9a-f]{{16}}$", nazwa) is not None


def _katalog() -> Path:
    return ustawienia().katalog_danych / "projekty"


def _meta(id_: str, co: str) -> Path:
    return _katalog() / f"{id_}.{co}.json"


_pamiec: dict[Path, tuple[tuple[int, int], dict[str, Any]]] = {}


def _czytaj(id_: str, co: str) -> dict[str, Any] | None:
    f = _meta(id_, co)
    try:
        st = f.stat()
        stan = (st.st_mtime_ns, st.st_size)
        if (jest := _pamiec.get(f)) is not None and jest[0] == stan:
            return jest[1]
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    _pamiec[f] = (stan, d)
    return d


def _zapisz(id_: str, co: str, d: dict[str, Any] | None) -> None:
    f = _meta(id_, co)
    if d is None:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def _nowe(p: Projekt) -> str:
    return f"{FOLDER}/.{p.nazwa}.nowe"


def _poprzednie(p: Projekt) -> str:
    return f"{FOLDER}/.{p.nazwa}.poprzednie"


def _u_ludzi(p: Projekt) -> Projekt:
    return replace(p, praca=_obok(p, LUDZIE_FOLDER))


def wydanie(p: Projekt) -> dict[str, Any] | None:
    """Opis wersji ludzi; None: człowiek nic jeszcze nie dostał."""
    d = _czytaj(p.id, "wydanie")
    if d is None:
        return None
    if "w_toku" in d and p.id not in _zmieniane:  # OpenKamil zamknął się w połowie podmiany
        with blokada(p.id):
            d = _czytaj(p.id, "wydanie")
            if d is not None and "w_toku" in d and p.id not in _zmieniane:
                _wroc(p, d["w_toku"], None)
            d = _czytaj(p.id, "wydanie")
    if d is None:
        return None
    x = _u_ludzi(p)
    return d if pliki.jest_folder(x.praca, x.folder) else None


def ludzi(p: Projekt) -> Projekt:
    """Wersja, którą otwiera człowiek. Dopóki żadnej nie dostał, folder roboczy."""
    return _u_ludzi(p) if wydanie(p) is not None else p


def proba(p: Projekt) -> Projekt | None:
    """Kopia do prób; None: nie ma jej (jeszcze albo już)."""
    d = _czytaj(p.id, "proba")
    if d is None:
        return None
    praca = _obok(p, PROBA_FOLDER) if d.get("rodzaj") == "aplikacja" else p.praca
    return replace(p, id=p.id + PROBA, praca=praca, pokazany=False)


def z_adresu(id_: str) -> Projekt | None:
    """Projekt spod `<id>.localhost`: kopia do prób albo wersja ludzi."""
    p = rejestr.po_id(id_projektu(id_))
    if p is None:
        return None
    return proba(p) if czy_proba(id_) else ludzi(p)


def istnieje(p: Projekt) -> bool:
    return p.sciezka.is_dir() or wydanie(p) is not None


def odtworz_roboczy(p: Projekt) -> bool:
    """Folder roboczy zniknął (np. ktoś posprzątał), a ludzie mają działającą wersję: jej kod wraca do Kamila."""
    with blokada(p.id):
        d = wydanie(p)
        if d is None or pliki.jest_folder(p.praca, p.folder):
            return False
        x, kod = _u_ludzi(p), set(d["pliki"])
        kopiuj.drzewo(x.praca, x.folder, p.praca, p.folder, wybierz=lambda w, _: w in kod)
        return True


# --- spis plików ------------------------------------------------------------------------------------------------------
def _pliki(korzen: Path, folder: str) -> Spis:
    pomijaj = kopiuj.PAKIETY | kopiuj.ZBEDNE
    return {
        w: [st.st_size, st.st_mtime_ns]
        for w, st in pliki.przejdz(korzen, folder, pomijaj=pomijaj, ukryte=True, limit=kopiuj.MAX_WPISOW)
        if w.rpartition("/")[2] not in kopiuj.ZBEDNE
    }


def odcisk(p: Projekt) -> Spis:
    """Stan folderu roboczego: ten sam odcisk znaczy ten sam kod. Pakiety liczą się po dacie folderu."""
    wynik = _pliki(p.praca, p.folder)
    if pliki.KROKAMI:
        for n in kopiuj.PAKIETY:
            try:
                with pliki._folder(p.praca, [*pliki.czesci(p.folder), n]) as fd:
                    wynik[f"{n}/"] = [0, os.fstat(fd).st_mtime_ns]
            except OSError:
                continue
    return wynik


def _skrot(kod: Spis) -> str:
    """Ten sam kod, ten sam skrót; pakiety się nie liczą, bo kopie ich nie mają."""
    t = json.dumps(sorted((w, s) for w, s in kod.items() if not w.endswith("/")))
    return hashlib.sha256(t.encode()).hexdigest()[:16]


def niewydane(p: Projekt) -> bool:
    """Czy folder roboczy ma coś, czego ludzie jeszcze nie dostali."""
    d = wydanie(p)
    return d is None or d["kod"] != odcisk(p)


def _koncowka(w: str) -> str:
    return w.rpartition("/")[2].rpartition(".")[2].lower()


def _budowane(u: Ustawienia | None) -> frozenset[str]:
    if u is None or not u.budowanie:
        return _ZBUDOWANE
    return _ZBUDOWANE | {u.wynik.split("/")[0]} - {"."}


@dataclass
class _DaneLudzi:
    """Pliki, które w wersji ludzi zapisał program, a nie Kamil."""

    pliki: list[str] = field(default_factory=list)
    usuniete: list[str] = field(default_factory=list)  # program je usunął, a w folderze roboczym leżą bez zmian
    oba: list[str] = field(default_factory=list)  # zmienił je i program, i Kamil: zostaje wersja ludzi


def _dane_ludzi(jest: Spis, wydane: Spis, kod: Spis, robocze: Spis, budowane: frozenset[str]) -> _DaneLudzi:
    wynik = _DaneLudzi()

    def zmieniony(w: str) -> bool:
        return w in jest and jest[w] != wydane.get(w)

    for w in jest:
        nazwa, gora = w.rpartition("/")[2], w.split("/")[0]
        kod_ = _koncowka(w) in KOD
        if gora in _SAMO_BUDOWANIE or w.endswith("-shm") or (nazwa in _ZAWSZE_KOD and w in robocze):
            continue
        if gora in budowane and (kod_ or (w in wydane and _koncowka(w) not in _BAZY)):
            continue
        baza = zapisy.glowny(w)
        razem = [baza, f"{baza}-wal", f"{baza}-journal"] if (baza != w or f"{w}-wal" in jest) else [w]
        if not any(zmieniony(x) for x in razem) or (kod_ and w in robocze):
            continue
        wynik.pliki.append(w)
        if w in robocze and robocze[w] != kod.get(w):
            wynik.oba.append(w)
    for w, stan in wydane.items():
        if w not in jest and robocze.get(w) == stan and _koncowka(w) not in KOD and w.split("/")[0] not in budowane:
            wynik.usuniete.append(w)
    return wynik


def _poza(korzen: Path) -> dict[str, int]:
    """Pliki programu poza folderem projektu, ale w jego folderze pracy (np. `../../baza.db` albo w katalogu domowym)."""
    try:
        nazwy = sorted(e.name for e in korzen.iterdir() if e.name not in _NIE_DANE and not e.is_symlink())
    except OSError:
        return {}
    wynik = {}
    for n in nazwy:
        if pliki.jest_folder(korzen, n):
            pomijaj = kopiuj.PAKIETY | kopiuj.ZBEDNE
            for w, st in pliki.przejdz(korzen, n, pomijaj=pomijaj, ukryte=True, limit=kopiuj.MAX_WPISOW):
                wynik[f"{n}/{w}"] = st.st_size
        elif pliki.jest_plik(korzen, n):
            wynik[n] = (korzen / n).lstat().st_size
    return {w: r for w, r in wynik.items() if not w.endswith("-shm")}


def _przenies(z: Path, skad: str, do: Path, dokad: str) -> None:
    """Plik danych; baza razem ze swoim dziennikiem i z jednej chwili, choć program może właśnie do niej pisać."""
    for _ in range(6):
        przed = zapisy._stan(z, skad)
        kopiuj.plik(z, skad, do, dokad)
        if skad != zapisy.glowny(skad) or zapisy.rodzaj(z, skad) != "sqlite":
            return
        for k in ("-wal", "-journal"):
            kopiuj.usun(do, dokad + k)
            if pliki.jest_plik(z, skad + k):
                try:
                    kopiuj.plik(z, skad + k, do, dokad + k)
                except FileNotFoundError:
                    continue
        if zapisy._stan(z, skad) == przed:
            return
        time.sleep(0.1)


def _przenies_wiele(z: Path, skad: str, do: Path, dokad: str, lista: Iterable[str]) -> None:
    lista = list(lista)
    bazy = {w for w in lista if w == zapisy.glowny(w)}
    for w in lista:
        if w != zapisy.glowny(w) and zapisy.glowny(w) in bazy:
            continue  # przeniesie go razem ze swoją bazą
        try:
            _przenies(z, f"{skad}/{w}".lstrip("/"), do, f"{dokad}/{w}".lstrip("/"))
        except FileNotFoundError:
            continue  # program właśnie go usunął


# --- wpisy ludzi ------------------------------------------------------------------------------------------------------
def _wczytaj(korzen: Path, folder: str, w_projekcie: Iterable[str]) -> zapisy.Zapisy:
    rozmiary = _pliki(korzen, folder)
    lista = [(f"{folder}/{w}", rozmiary[w][0]) for w in w_projekcie if w in rozmiary and w not in _ZAWSZE_KOD]
    return zapisy.wczytaj(korzen, [*lista, *_poza(korzen).items()])


def _wszystkie_dane(korzen: Path, folder: str) -> zapisy.Zapisy:
    spis = _pliki(korzen, folder)
    return _wczytaj(
        korzen, folder, [w for w in spis if _koncowka(w) not in KOD and w.split("/")[0] not in _SAMO_BUDOWANIE]
    )


def _pliki_ludzi(p: Projekt, d: dict[str, Any]) -> _DaneLudzi:
    x = _u_ludzi(p)
    try:
        u = rejestr.ustawienia_projektu(x)
    except BladPamieci:
        u = None
    return _dane_ludzi(_pliki(x.praca, x.folder), d["pliki"], d["kod"], odcisk(p), _budowane(u))


def wpisy_ludzi(p: Projekt) -> zapisy.Zapisy:
    """Co ludzie zapisali przez własny program projektu."""
    if (d := wydanie(p)) is None:
        return zapisy.Zapisy()
    x = _u_ludzi(p)
    return _wczytaj(x.praca, x.folder, _pliki_ludzi(p, d).pliki)


def wpisy_proby(p: Projekt) -> zapisy.Zapisy:
    t = proba(p)
    return zapisy.Zapisy() if t is None or t.praca == p.praca else _wszystkie_dane(t.praca, t.folder)


# --- składanie folderu ------------------------------------------------------------------------------------------------
def _zloz(p: Projekt, do: Path, dokad: str, dane_: tuple[Path, str, _DaneLudzi] | None) -> tuple[Spis, _DaneLudzi]:
    """Kod z folderu roboczego i na wierzchu pliki, które zapisali ludzie. Zwraca spis plików pochodzących z kodu."""
    kopiuj.usun(do, dokad)
    kopiuj.drzewo(p.praca, p.folder, do, dokad)
    x = _u_ludzi(p)
    for n in kopiuj.PAKIETY:  # zainstalowane dopiero przez „start”: nie instalujemy ich za każdym razem od nowa
        if not pliki.jest_folder(p.praca, f"{p.folder}/{n}") and pliki.jest_folder(x.praca, f"{x.folder}/{n}"):
            kopiuj.drzewo(x.praca, f"{x.folder}/{n}", do, f"{dokad}/{n}")
    d = _DaneLudzi()
    if dane_ is not None:
        z, skad, d = dane_
        for w in d.usuniete:
            kopiuj.usun(do, f"{dokad}/{w}")
        _przenies_wiele(z, skad, do, dokad, d.pliki)
    ludzkie = set(d.pliki)
    return {w: s for w, s in _pliki(do, dokad).items() if w not in ludzkie}, d


def _pakiety_rozmowy(p: Projekt, do: Path) -> None:
    """Pakiety zainstalowane w rozmowie prywatnej: program ma inny folder pracy, więc dostaje ich kopię. Pakiety zespołu
    czyta wprost."""
    if "." in p.praca.name and pliki.jest_folder(p.praca, komputer.PAKIETY):
        kopiuj.usun(do, komputer.PAKIETY)
        if pliki.KROKAMI:
            with pliki._folder(p.praca, []) as a, pliki._folder(do, []) as b:
                if kopiuj._sklonuj_folder(a, komputer.PAKIETY, b):
                    return
        kopiuj.drzewo(p.praca, komputer.PAKIETY, do, komputer.PAKIETY)


# --- kopia do prób ----------------------------------------------------------------------------------------------------
def przygotuj_probe(p: Projekt, u: Ustawienia) -> Projekt:
    """Świeża kopia: obecny kod i obecne dane ludzi. Poprzednia kopia znika razem z tym, co na niej wyklikano."""
    with blokada(p.id):
        _posprzataj_stare(p.id)
        usun_probe(p)
        kod = odcisk(p)
        d = wydanie(p)
        if d is None:  # program sprzed kopii do prób działa jeszcze w folderze roboczym: niech dokończy zapis
            _zatrzymaj_ludzi(p)
        if u.rodzaj == "aplikacja":
            t = _obok(p, PROBA_FOLDER)
            t.mkdir(parents=True, exist_ok=True)
            x = _u_ludzi(p)
            _zloz(p, t, p.folder, None if d is None else (x.praca, x.folder, _pliki_ludzi(p, d)))
            if d is not None:
                _przenies_wiele(x.praca, "", t, "", _poza(x.praca))
            _pakiety_rozmowy(p, t)
        if dane.plik(p.id).exists():
            dane.zapisz_kopie(p.id, dane.plik(p.id + PROBA))
        _zapisz(p.id, "proba", {"czas": time.time(), "kod": kod, "rodzaj": u.rodzaj})
        wynik = proba(p)
        assert wynik is not None  # noqa: S101 - przed chwilą zapisana
        return wynik


def proba_aktualna(p: Projekt) -> bool:
    """Czy kopia do prób ma ten sam kod co folder roboczy."""
    d = _czytaj(p.id, "proba")
    return d is not None and d.get("kod") == odcisk(p)


def usun_probe(p: Projekt) -> None:
    serwer.zatrzymaj(p.id + PROBA, "ta kopia do prób została zastąpiona nową")
    _zapisz(p.id, "proba", None)
    t = _obok(p, PROBA_FOLDER)
    try:
        kopiuj.usun(t.parent, t.name)
    except OSError:
        log.warning("kopia do prób %s nie dała się usunąć", p.id, exc_info=True)
    dane.usun_baze(p.id + PROBA)


def _posprzataj_stare(oprocz: str) -> None:
    for f in _katalog().glob("*.proba.json"):
        id_ = f.name.removesuffix(".proba.json")
        d = _czytaj(id_, "proba")
        if id_ == oprocz or d is None or time.time() - float(d.get("czas") or 0) < PROBA_S:
            continue
        s = serwer.dzialajacy(id_ + PROBA)
        if (s is None or time.monotonic() - s.odwiedzony > serwer.BEZCZYNNY_S) and (
            p := rejestr.po_id(id_)
        ) is not None:
            usun_probe(p)


def strata_w_probie(p: Projekt) -> list[str]:
    """Czego z wpisów ludzi nie ma w kopii po starcie nowego kodu."""
    t = proba(p)
    if t is None or t.praca == p.praca or wydanie(p) is None:
        return []
    return zapisy.porownaj(wpisy_ludzi(p), _wszystkie_dane(t.praca, t.folder), p.folder)


# --- wydanie ----------------------------------------------------------------------------------------------------------
@dataclass
class Wydanie:
    nowe: bool
    kopia: str = ""  # kopia zapasowa poprzedniej wersji
    uwagi: list[str] = field(default_factory=list)


def wydaj(p: Projekt, *, powod: str = "nowa wersja", z_kopii: str = "") -> Wydanie:
    """Kod z folderu roboczego staje się wersją ludzi, a ich wpisy zostają. Błąd: ludzie mają dalej poprzednią wersję."""
    with blokada(p.id):
        d, kod = wydanie(p), odcisk(p)
        if d is not None and d["kod"] == kod and not z_kopii:
            return Wydanie(False)
        u = rejestr.ustawienia_projektu(p)
        x = _u_ludzi(p)
        k = _folder_kopii(p, z_kopii) if z_kopii else None

        def zloz() -> tuple[Spis, _DaneLudzi]:  # dopiero gdy program ludzi stoi i nic już nie dopisze
            zrodlo: tuple[Path, str, _DaneLudzi] | None = None
            if k is not None:
                zrodlo = (k, "pliki", _DaneLudzi(list(_opis_kopii(k).get("ludzkie") or [])))
            elif d is not None:
                zrodlo = (x.praca, x.folder, _pliki_ludzi(p, d))
            return _zloz(p, x.praca, _nowe(p), zrodlo)

        straz = d is not None and k is None
        return _wymien(p, u, d, kod, zloz, straz=straz, powod=powod, dane_z=k)


def _wymien(
    p: Projekt,
    u: Ustawienia,
    d: dict[str, Any] | None,
    kod: Spis,
    zloz: Callable[[], tuple[Spis, _DaneLudzi]],
    *,
    straz: bool,
    powod: str,
    dane_z: Path | None = None,
) -> Wydanie:
    x = _u_ludzi(p)
    x.praca.mkdir(parents=True, exist_ok=True)
    wlasny = u.rodzaj == "aplikacja"
    chroniony = wlasny or serwer.ostatni(p.id) is not None or dane_z is not None
    if chroniony:
        _zmieniane.add(p.id)
    kop = ""
    try:
        if chroniony:
            _zatrzymaj_ludzi(p)
        if d is not None or dane.plik(p.id).exists():
            kop = kopia(p, powod, zostaw=dane_z.name if dane_z else "")
        przed = wpisy_ludzi(p) if straz else zapisy.Zapisy()
        wydane, dl = zloz()
        nowe = {"czas": time.time(), "kod": kod, "pliki": wydane}
        _zapisz(p.id, "wydanie", {**nowe, "w_toku": d or {}})
        _zmieniane.add(p.id)
        kopiuj.usun(x.praca, _poprzednie(p))
        if pliki.jest_folder(x.praca, x.folder):
            kopiuj.zamien_nazwe(x.praca, x.folder, _poprzednie(p))
        kopiuj.zamien_nazwe(x.praca, _nowe(p), x.folder)
        try:
            if dane_z is not None:
                _przywroc_poza(x.praca, dane_z)
                dane.przywroc(p.id, dane_z / "wpisy.sqlite")
            if wlasny:
                _pakiety_rozmowy(p, x.praca)
                sprawdz_program(serwer.uruchom(x, u))
                if strata := zapisy.porownaj(przed, _wszystkie_dane(x.praca, x.folder), x.folder) if straz else []:
                    raise BladStraty("nowa wersja nie ma wszystkich wpisów ludzi:\n- " + "\n- ".join(strata), strata)
        except BaseException:
            serwer.zatrzymaj(p.id, "nowa wersja nie zadziałała, wraca poprzednia")
            _wroc(p, d or {}, _folder_kopii(p, kop) if kop else None)
            raise
        _zapisz(p.id, "wydanie", nowe)
        kopiuj.usun(x.praca, _poprzednie(p))
    except BaseException:
        if (_czytaj(p.id, "wydanie") or {}).get("w_toku") is not None:
            _wroc(p, d or {}, _folder_kopii(p, kop) if kop else None)
        raise
    finally:
        kopiuj.usun(x.praca, _nowe(p))
        _zmieniane.discard(p.id)
    if wlasny:
        usun_probe(p)
    uwagi = []
    if dl.oba:
        uwagi.append(
            f"Te pliki zmieniają ludzie przez aplikację, więc zostały w ich wersji, a nie w Twojej: {', '.join(dl.oba[:8])}. "
            "Ich zawartość zmienisz na prawdziwej stronie albo przez projekt_wpisy."
        )
    if wlasny and d is None and (z_kodu := _wszystkie_dane(x.praca, x.folder)).razem():
        jakie = ", ".join(f"{zapisy.nazwa(z, x.folder)} {n}" for z, n in z_kodu.ile.items() if n)
        uwagi.append(f"Na początek człowiek dostaje dane, które były w plikach albo założył je program: {jakie}.")
    ile = dane.ile(p.id)
    if bez := [f"{z} ({ile[z]})" for z in ile if ile[z] and z not in u.zbiory]:
        uwagi.append(
            f"Strona nie ma już w „zbiory”: {', '.join(bez)}. Te wpisy ludzi zostały zapisane, ale strona ich nie pokaże; "
            "gdy tylko zmieniłeś nazwę zbioru, przywróć starą."
        )
    return Wydanie(True, kop, uwagi)


def _zatrzymaj_ludzi(p: Projekt) -> None:
    time.sleep(0.1)  # zapytanie, które weszło tuż przed podmianą, zdąży obudzić swój program albo go zająć
    s = serwer.dzialajacy(p.id)
    koniec = time.monotonic() + KONCZENIE_S
    while s is not None and s.otwarte and time.monotonic() < koniec:
        time.sleep(0.05)
    serwer.zatrzymaj(p.id, "podmieniam wersję na nową")


def _wroc(p: Projekt, stare: dict[str, Any], kop: Path | None) -> None:
    """Poprzednia wersja ludzi z powrotem, tak jak była przed podmianą."""
    serwer._bledy.pop(p.id, None)  # błąd startu nowej wersji nie dotyczy starej
    x = _u_ludzi(p)
    if pliki.jest_folder(x.praca, _poprzednie(p)):
        kopiuj.usun(x.praca, x.folder)
        kopiuj.zamien_nazwe(x.praca, _poprzednie(p), x.folder)
    elif not stare:
        kopiuj.usun(x.praca, x.folder)
    if kop is not None:
        _przywroc_poza(x.praca, kop)
        dane.przywroc(p.id, kop / "wpisy.sqlite")
    _zapisz(p.id, "wydanie", stare or None)


def sprawdz_program(s: serwer.Serwer) -> None:
    """Jedno wejście wprost do programu: wiele z nich układa swoją bazę dopiero przy pierwszym zapytaniu."""
    c = http.client.HTTPConnection("localhost", timeout=30)
    try:
        c.sock = s.polacz(30)
        c.request("GET", "/", headers={"Accept": "text/html"})
        r = c.getresponse()
        r.read(200_000)
        if r.status >= 500:
            raise serwer.BladStartu(f"Strona główna programu oddaje błąd {r.status}.", s.dziennik())
    except (OSError, http.client.HTTPException) as e:
        raise serwer.BladStartu(f"Program wstał, ale nie odpowiedział ({type(e).__name__}).", s.dziennik()) from e
    finally:
        c.close()
    time.sleep(0.3)


# --- kopie zapasowe ---------------------------------------------------------------------------------------------------
def _kopie(p: Projekt) -> Path:
    return _katalog() / "kopie" / p.id


def _folder_kopii(p: Projekt, nazwa: str) -> Path:
    lista = [d["nazwa"] for d in lista_kopii(p)]
    if nazwa not in lista:
        sa = ", ".join(lista[:6]) or "żadnej"
        raise BladPamieci(
            f"projekt „{p.nazwa}” nie ma kopii „{nazwa}”. Są: {sa}. Listę pokaże projekt_cofnij bez „kopia”"
        )
    return _kopie(p) / nazwa


def _opis_kopii(k: Path) -> dict[str, Any]:
    try:
        d = json.loads((k / "opis.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def lista_kopii(p: Projekt) -> list[dict[str, Any]]:
    """Od najnowszej: nazwa, czas, powod, robocza (sam kod Kamila, bez danych), wpisy (ile czego)."""
    try:
        foldery = sorted((k for k in _kopie(p).iterdir() if not k.name.startswith(".")), reverse=True)
    except OSError:
        return []
    return [{**d, "nazwa": k.name} for k in foldery if (d := _opis_kopii(k))]


def poprzednia(p: Projekt, *, kod: bool) -> str | None:
    """Najnowsza kopia wersji ludzi; `kod`: najnowsza z innym kodem niż obecny."""
    d = wydanie(p)
    teraz = _skrot(d["kod"]) if d is not None else ""
    return next(
        (
            k["nazwa"]
            for k in lista_kopii(p)
            if not k.get("robocza") and (not kod or (k.get("kod") and k["kod"] != teraz))
        ),
        None,
    )


def kopia_przed_kliknieciem(p: Projekt) -> None:
    """Zanim Kamil za zgodą człowieka zmieni coś na prawdziwej stronie. Kilka kliknięć z rzędu ma jedną kopię."""
    powod = "przed zmianą wpisów na stronie"
    ost = next((d for d in lista_kopii(p) if not d.get("robocza")), None)
    if ost is None or ost.get("powod") != powod or time.time() - float(ost.get("czas") or 0) > KLIKNIECIA_S:
        kopia(p, powod)


def kopia(p: Projekt, powod: str, *, robocza: bool = False, zostaw: str = "") -> str:
    """Kopia wersji ludzi z ich wpisami; `robocza`: samego kodu z folderu roboczego. Zwraca nazwę kopii. `zostaw`:
    kopii, z której właśnie wracamy, nie usuwamy, choćby była najstarsza."""
    with blokada(p.id):
        d = None if robocza else wydanie(p)
        baza = _kopie(p)
        baza.mkdir(parents=True, exist_ok=True)
        nazwa = znacznik = time.strftime("%Y%m%d-%H%M%S")
        n = 1
        while (baza / nazwa).exists():
            n += 1
            nazwa = f"{znacznik}-{n}"
        tmp = baza / f".{nazwa}"
        tmp.mkdir()
        try:
            opis: dict[str, Any] = {"czas": time.time(), "powod": powod, "robocza": robocza}
            bez_pakietow = kopiuj.ZBEDNE | kopiuj.PAKIETY
            if robocza:
                kopiuj.drzewo(p.praca, p.folder, tmp, "pliki", pomijaj=bez_pakietow)
            elif d is not None:
                x = _u_ludzi(p)
                dl = _pliki_ludzi(p, d)
                kopiuj.drzewo(x.praca, x.folder, tmp, "pliki", pomijaj=bez_pakietow)
                _przenies_wiele(x.praca, x.folder, tmp, "pliki", dl.pliki)
                _przenies_wiele(x.praca, "", tmp, "poza", _poza(x.praca))
                opis |= {"ludzkie": dl.pliki, "kod": _skrot(d["kod"])}
                w = _wczytaj(x.praca, x.folder, dl.pliki)
                opis["wpisy"] = {zapisy.nazwa(z, x.folder): n for z, n in w.ile.items() if n}
            if not robocza:
                dane.zapisz_kopie(p.id, tmp / "wpisy.sqlite")
                opis["wpisy"] = {**opis.get("wpisy", {}), **dane.ile(p.id)}
            (tmp / "opis.json").write_text(json.dumps(opis, ensure_ascii=False), encoding="utf-8")
            tmp.rename(baza / nazwa)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        _przytnij_kopie(p, zostaw)
        return nazwa


def _przytnij_kopie(p: Projekt, zostaw: str = "", teraz: float | None = None) -> None:
    from openkamil.projekty.przywracanie import czeka

    lista = lista_kopii(p)
    chronione = [d for d in lista if czeka(d, teraz)]
    for grupa, ile, limit in (
        ([d for d in lista if d not in chronione], KOPII, KOPIE_RAZEM),
        (chronione, KOPII_USUNIETYCH, USUNIETE_RAZEM),
    ):
        razem = 0
        for i, d in enumerate(grupa):
            k = _kopie(p) / d["nazwa"]
            razem += komputer._rozmiar(k)
            if d["nazwa"] != zostaw and (i >= ile or i >= KOPII_ZAWSZE and razem > limit):
                shutil.rmtree(k, ignore_errors=True)


def _przywroc_poza(korzen: Path, kop: Path) -> None:
    jest, bylo = _poza(korzen), kop / "poza"
    for w in jest:
        kopiuj.usun(korzen, w)
    if bylo.is_dir():
        kopiuj.drzewo(bylo, "", korzen, "")


def cofnij_kod(p: Projekt, nazwa: str, *, z_danymi: bool = False) -> Wydanie:
    """Kod z kopii wraca do folderu roboczego i do ludzi. Wpisy zostają obecne, chyba że `z_danymi`."""
    with blokada(p.id):
        k = _folder_kopii(p, nazwa)
        opis = _opis_kopii(k)
        if not pliki.jest_folder(k, "pliki"):
            raise BladPamieci(f"kopia „{nazwa}” ma same wpisy, bez wyglądu i kodu. Wybierz inną albo podaj co=dane")
        if z_danymi and opis.get("robocza"):
            raise BladPamieci(f"kopia „{nazwa}” to sam kod, bez wpisów ludzi. Podaj co=kod")
        d, teraz = wydanie(p), odcisk(p) if pliki.jest_folder(p.praca, p.folder) else {}
        if teraz and (d is None or d["kod"] != teraz):
            kopia(p, "Twoje niepokazane zmiany sprzed powrotu", robocza=True, zostaw=nazwa)
        ludzkie = set(opis.get("ludzkie") or [])
        stary = {w for w in _pliki(k, "pliki") if w not in ludzkie}
        for w in teraz:
            if w not in stary and w not in ludzkie and not w.endswith("/"):
                kopiuj.usun(p.praca, f"{p.folder}/{w}")
        kopiuj.drzewo(k, "pliki", p.praca, p.folder, wybierz=lambda w, _: w in stary)
        try:
            return wydaj(p, powod="powrót do wcześniejszej wersji", z_kopii=nazwa if z_danymi else "")
        except BladStraty:
            raise
        except BladPamieci as e:
            raise BladPamieci(
                f"pliki z kopii „{nazwa}” są już w {p.folder}, ale ta wersja się nie uruchomiła, więc ludzie mają dalej "
                f"obecną. Uruchom projekt (projekt_uruchom zbuduje go i zainstaluje pakiety), popraw i pokaż. {e}"
            ) from e


def cofnij_dane(p: Projekt, nazwa: str) -> Wydanie:
    """Wpisy ludzi z kopii zamiast obecnych; kod zostaje ten, który mają. Obecne wpisy trafiają do nowej kopii."""
    with blokada(p.id):
        k = _folder_kopii(p, nazwa)
        opis, d = _opis_kopii(k), wydanie(p)
        if opis.get("robocza"):
            raise BladPamieci(f"kopia „{nazwa}” to sam kod, bez wpisów ludzi. Wybierz inną")
        if d is None:
            kop = kopia(p, "przed powrotem do wcześniejszych wpisów", zostaw=nazwa)
            dane.przywroc(p.id, k / "wpisy.sqlite")
            return Wydanie(True, kop)
        x = _u_ludzi(p)
        u = rejestr.ustawienia_projektu(x)
        z_kopii = list(opis.get("ludzkie") or [])

        def zloz() -> tuple[Spis, _DaneLudzi]:
            kopiuj.usun(x.praca, _nowe(p))
            kopiuj.drzewo(x.praca, x.folder, x.praca, _nowe(p))
            for w in _pliki_ludzi(p, d).pliki:
                kopiuj.usun(x.praca, f"{_nowe(p)}/{w}")
                if pliki.jest_plik(p.praca, f"{p.folder}/{w}"):  # wzór z kodu, np. pusta lista na start
                    kopiuj.plik(p.praca, f"{p.folder}/{w}", x.praca, f"{_nowe(p)}/{w}")
            _przenies_wiele(k, "pliki", x.praca, _nowe(p), z_kopii)
            return {w: s for w, s in d["pliki"].items() if w not in z_kopii}, _DaneLudzi()

        powod = "przed powrotem do wcześniejszych wpisów"
        return _wymien(p, u, d, d["kod"], zloz, straz=False, powod=powod, dane_z=k)


# --- wpisy na życzenie człowieka --------------------------------------------------------------------------------------
def usun_wpisy(p: Projekt, z: zapisy.Zrodlo, numery: list[str]) -> tuple[zapisy.Usuniete, str]:
    """Usuwa wskazane wpisy z danych własnego programu. Zwraca, co usunął, i nazwę kopii sprzed usunięcia."""
    from openkamil.projekty import przywracanie

    with blokada(p.id):
        x = _u_ludzi(p)
        _zmieniane.add(p.id)
        try:
            _zatrzymaj_ludzi(p)
            kop = kopia(p, "przed usunięciem wpisów")
            u = zapisy.bez_wpisow(x.praca, z, numery)
            if u.wpisy:
                pliki.zapisz(x.praca, z.plik, u.tresc)
                for k in zapisy.OBOK if z.rodzaj == "sqlite" else ():
                    kopiuj.usun(x.praca, z.plik + k)
                co = {"plik": z.plik, "tabela": z.tabela, "rodzaj": z.rodzaj, "znikly": u.znikly}
                co["numery"] = [n for n in numery if n not in u.nie_ma]
                przywracanie.zapamietaj(p, kop, {przywracanie.USUNIETE: co})
            return u, kop
        finally:
            _zmieniane.discard(p.id)


def usun_ze_zbioru(p: Projekt, zbior: str, numery: list[str]) -> tuple[list[str], str]:
    """To samo dla /api/dane. Zwraca numery usuniętych wpisów i nazwę kopii."""
    from openkamil.projekty import przywracanie

    with blokada(p.id):
        kop, usuniete = kopia(p, "przed usunięciem wpisów"), []
        for n in numery:
            try:
                dane.usun(p.id, zbior, n)
            except dane.Blad:
                continue  # ktoś usunął go na stronie chwilę wcześniej
            usuniete.append(n)
        if usuniete:
            przywracanie.zapamietaj(p, kop, {przywracanie.USUNIETE: {"zbior": zbior, "numery": usuniete}})
        return usuniete, kop


def usun_wszystko(p: Projekt) -> str:
    """Projekt znika ludziom i z folderu; zostaje kopia, z której da się wrócić."""
    with blokada(p.id):
        usun_probe(p)
        serwer.zatrzymaj(p.id, "projekt usunięty")
        d = wydanie(p)
        jest = pliki.jest_folder(p.praca, p.folder)
        if jest and (d is None or d["kod"] != odcisk(p)):
            kop = kopia(p, "przed usunięciem projektu (kod roboczy)", robocza=True)
        if d is not None or dane.plik(p.id).exists():
            kop = kopia(p, "przed usunięciem projektu")
        elif not jest:
            return ""
        kopiuj.usun(p.praca, p.folder)
        x = _u_ludzi(p)
        kopiuj.usun(x.praca.parent, x.praca.name)
        _zapisz(p.id, "wydanie", None)
        dane.usun_baze(p.id)
        rejestr.oznacz_pokazany(p.id, False)
        return kop


def zapomnij(p: Projekt) -> None:
    """„Usuń moje dane”: wersje, kopie zapasowe i wpisy projektu, bez śladu."""
    usun_probe(p)
    serwer.zatrzymaj(p.id, "projekt usunięty")
    x = _u_ludzi(p)
    kopiuj.usun(x.praca.parent, x.praca.name)
    shutil.rmtree(_kopie(p), ignore_errors=True)
    _zapisz(p.id, "wydanie", None)
    dane.usun_baze(p.id)
