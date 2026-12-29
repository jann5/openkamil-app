"""Spis projektów: gdzie leżą, pod jakim adresem i jakie mają ustawienia.

Spis leży w danych OpenKamil (`projekty.json`), poza piaskownicą, bo mówi bramce, z którego folderu wolno jej czytać.
Ustawienia (`projekt.json`) leżą w folderze projektu: Kamil i jego programy mogą je zmieniać, więc każde pole sprawdzamy
przy odczycie, a polecenia z nich działają tylko w piaskownicy.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.projekty import pliki

FOLDER = "projekty"
USTAWIENIA = "projekt.json"
PROBA = "--proba"  # końcówka adresu kopii, na której Kamil sprawdza swoją pracę (wersje.py)
SPIS = "projekty.json"
MAX_USTAWIENIA = 64 * 1024
MAX_POLECENIE = 4000
MAX_ZBIOROW = 30
MAX_POL = 60
DOSTEPY = ("skrzynka", "tablica", "wspolna")
TYPY = ("tekst", "liczba", "tak_nie")
_NAZWA_ZBIORU = re.compile(r"[a-z][a-z0-9_]{0,39}")
_ADRES = re.compile(r"https://[a-z0-9.-]+(?::\d{1,5})?", re.I)

_blokada = threading.RLock()


class BladUstawien(BladPamieci):
    """W projekt.json jest coś, czego nie da się użyć. Tekst mówi, co poprawić."""


@dataclass(frozen=True)
class Ustawienia:
    nazwa: str
    tytul: str
    rodzaj: str = "strona"  # „strona” (same pliki) albo „aplikacja” (własny program)
    start: str | None = None
    budowanie: str | None = None
    wynik: str = "."
    spa: bool = False
    dane: str | None = None
    zbiory: dict[str, dict[str, Any]] = field(default_factory=dict)
    laczy_z: tuple[str, ...] = ()

    def jako_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "nazwa": self.nazwa,
            "tytul": self.tytul,
            "rodzaj": self.rodzaj,
            "start": self.start,
            "budowanie": self.budowanie,
            "wynik": self.wynik,
            "spa": self.spa,
            "dane": self.dane,
        }
        if self.zbiory:
            d["zbiory"] = self.zbiory
        if self.laczy_z:
            d["laczy_z"] = list(self.laczy_z)
        return d


@dataclass(frozen=True)
class Projekt:
    id: str  # zarazem nazwa w adresie: <id>.localhost
    nazwa: str
    praca: Path  # folder zespołu albo rozmowy na komputerze Kamila
    pokazany: bool = False  # Kamil pokazał go człowiekowi: link z rozmowy otwiera go bez pytania
    kto: str = ""  # czyja to aplikacja: osoba, która o nią poprosiła
    od: int = 0

    @property
    def folder(self) -> str:
        """Folder projektu względem `praca`."""
        return f"{FOLDER}/{self.nazwa}"

    @property
    def sciezka(self) -> Path:
        return self.praca / FOLDER / self.nazwa


def nazwa_folderu(tekst: str) -> str:
    """„Kalkulator rat” → „kalkulator-rat”. Pusta: nic z tego nie da się zrobić."""
    t = unicodedata.normalize("NFKD", str(tekst or "").replace("ł", "l").replace("Ł", "L"))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40].strip("-")


# --- spis -------------------------------------------------------------------------------------------------------------
def _plik() -> Path:
    return ustawienia().katalog_danych / SPIS


def _czytaj() -> dict[str, Any]:
    try:
        d = json.loads(_plik().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    d["projekty"] = d["projekty"] if isinstance(d.get("projekty"), dict) else {}
    return d


def _zapisz(d: dict[str, Any]) -> None:
    p = _plik()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def porty_bramki() -> list[int]:
    """Porty adresów projektów. Pierwszy jest stały: ma go człowiek w zakładkach. Dalsze zastępują go, gdy jest zajęty."""
    d = _czytaj()
    inne = d.get("porty_zapasowe")
    porty = [d.get("port"), *(inne if isinstance(inne, list) else [])]
    return list(dict.fromkeys(p for p in porty if isinstance(p, int) and 1024 <= p < 65536))


def zapisz_porty(porty: list[int]) -> None:
    with _blokada:
        d = _czytaj()
        d["port"], d["porty_zapasowe"] = porty[0], porty[1:]
        _zapisz(d)


def sekret(id_: str) -> str:
    """Stały sekret programu projektu (np. do podpisu sesji), żeby zalogowani zostali zalogowani po jego uśpieniu i po
    restarcie. Kopia do prób ma własny."""
    klucz = id_.removesuffix(PROBA)
    with _blokada:
        d = _czytaj()
        w = d["projekty"].get(klucz)
        if not isinstance(w, dict):
            return secrets.token_hex(32)
        if not isinstance(w.get("sekret"), str):
            w["sekret"] = secrets.token_hex(32)
            _zapisz(d)
    return hmac.new(w["sekret"].encode(), id_.encode(), "sha256").hexdigest()


def _projekt(id_: str, w: Any) -> Projekt | None:  # noqa: ANN401 - wpis z pliku JSON
    if not isinstance(w, dict) or not isinstance(w.get("nazwa"), str) or not isinstance(w.get("praca"), str):
        return None
    return Projekt(
        id_, w["nazwa"], Path(w["praca"]), bool(w.get("pokazany")), str(w.get("kto") or ""), int(w.get("od") or 0)
    )


def wszystkie() -> list[Projekt]:
    return [p for i, w in _czytaj()["projekty"].items() if (p := _projekt(i, w)) is not None]


def po_id(id_: str) -> Projekt | None:
    return _projekt(id_, _czytaj()["projekty"].get(id_))


def znajdz(praca: Path, nazwa: str) -> Projekt | None:
    praca, nazwa = praca.resolve(), nazwa_folderu(nazwa)
    return next((p for p in wszystkie() if p.nazwa == nazwa and p.praca == praca), None)


def w_folderze(praca: Path) -> list[Projekt]:
    """Projekty tego folderu, także te, które program założył sam (mają projekt.json, a nie ma ich w spisie)."""
    praca = praca.resolve()
    znane = {p.nazwa: p for p in wszystkie() if p.praca == praca}
    try:
        nazwy = sorted(x.name for x in (praca / FOLDER).iterdir() if x.is_dir() and not x.is_symlink())
    except OSError:
        return []
    return [
        znane.get(n) or zaloz(praca, n)
        for n in nazwy
        if nazwa_folderu(n) == n and (n in znane or pliki.jest_plik(praca, f"{FOLDER}/{n}/{USTAWIENIA}"))
    ]


def zaloz(praca: Path, nazwa: str, kto: str = "") -> Projekt:
    """Wpis w spisie; ten sam folder ma zawsze ten sam adres, więc link w rozmowie działa także po zmianach. `kto`: osoba,
    na której prośbę powstał, czyli jego właściciel."""
    praca = praca.resolve()
    with _blokada:
        if (jest := znajdz(praca, nazwa)) is not None:
            return jest
        d = _czytaj()
        nazwa = nazwa_folderu(nazwa)
        id_ = f"{nazwa[:24].strip('-')}-{secrets.token_hex(8)}"
        d["projekty"][id_] = {"nazwa": nazwa, "praca": str(praca), "od": int(time.time())}
        if kto:
            d["projekty"][id_]["kto"] = kto
        _zapisz(d)
        return Projekt(id_, nazwa, praca, kto=kto, od=d["projekty"][id_]["od"])


def przypisz(id_: str, kto: str) -> None:
    """Właściciel projektu, który jeszcze go nie ma."""
    with _blokada:
        d = _czytaj()
        w = d["projekty"].get(id_)
        if isinstance(w, dict) and kto and not w.get("kto"):
            w["kto"] = kto
            _zapisz(d)


def usun(id_: str) -> None:
    with _blokada:
        d = _czytaj()
        if d["projekty"].pop(id_, None) is not None:
            _zapisz(d)


def oznacz_pokazany(id_: str, tak: bool = True) -> None:
    with _blokada:
        d = _czytaj()
        w = d["projekty"].get(id_)
        if isinstance(w, dict) and bool(w.get("pokazany")) != tak:
            w["pokazany"] = tak
            _zapisz(d)


# --- ustawienia projektu ----------------------------------------------------------------------------------------------
def _tekst(d: dict, pole: str, limit: int) -> str | None:
    w = d.get(pole)
    if w is None or w == "":
        return None
    if not isinstance(w, str) or len(w) > limit:
        raise BladUstawien(f"{USTAWIENIA}: „{pole}” ma być tekstem do {limit} znaków")
    return w.strip() or None


def _podfolder(d: dict, pole: str) -> str | None:
    w = _tekst(d, pole, 200)
    if w is None:
        return None
    try:
        return "/".join(pliki.czesci(w)) or "."
    except pliki.ZlaSciezka:
        raise BladUstawien(f"{USTAWIENIA}: „{pole}” ma być folderem wewnątrz projektu, np. dist") from None


def _zbiory(w: Any) -> dict[str, dict[str, Any]]:  # noqa: ANN401 - pole z pliku JSON
    if not w:
        return {}
    if not isinstance(w, dict) or len(w) > MAX_ZBIOROW:
        raise BladUstawien(f'{USTAWIENIA}: „zbiory” to obiekt {{"nazwa": {{"dostep": …}}}}, do {MAX_ZBIOROW} zbiorów')
    wynik: dict[str, dict[str, Any]] = {}
    for nazwa, z in w.items():
        z = {} if z is None else z
        if not _NAZWA_ZBIORU.fullmatch(str(nazwa)) or not isinstance(z, dict):
            raise BladUstawien(
                f"{USTAWIENIA}: zbiór „{str(nazwa)[:60]}”: nazwa z małych liter bez polskich znaków, cyfr i _, od "
                "litery, do 40 znaków"
            )
        dostep = z.get("dostep") or DOSTEPY[0]
        if dostep not in DOSTEPY:
            raise BladUstawien(
                f"{USTAWIENIA}: zbiór „{nazwa}”: dostep to skrzynka (strona tylko dodaje, czyta właściciel), tablica "
                "(wszyscy czytają i dodają) albo wspolna (wszyscy czytają, dodają, zmieniają i usuwają)"
            )
        zbior: dict[str, Any] = {"dostep": dostep}
        if pola := z.get("pola"):
            if not isinstance(pola, dict) or len(pola) > MAX_POL:
                raise BladUstawien(f"{USTAWIENIA}: zbiór „{nazwa}”: pola to obiekt, do {MAX_POL} pól")
            zbior["pola"] = {}
            for pole, opis in pola.items():
                opis = {"typ": opis} if isinstance(opis, str) else opis
                if (
                    not _NAZWA_ZBIORU.fullmatch(str(pole))
                    or not isinstance(opis, dict)
                    or opis.get("typ", TYPY[0]) not in TYPY
                ):
                    raise BladUstawien(
                        f"{USTAWIENIA}: zbiór „{nazwa}”, pole „{str(pole)[:60]}”: nazwa z małych liter, cyfr i _, a typ "
                        f"to {', '.join(TYPY)}"
                    )
                zbior["pola"][pole] = {"typ": opis.get("typ", TYPY[0]), "wymagane": bool(opis.get("wymagane"))}
        wynik[nazwa] = zbior
    return wynik


def _laczy_z(w: Any) -> tuple[str, ...]:  # noqa: ANN401 - pole z pliku JSON
    if not w:
        return ()
    if not isinstance(w, list) or len(w) > 20 or not all(isinstance(x, str) and _ADRES.fullmatch(x) for x in w):
        raise BladUstawien(
            f"{USTAWIENIA}: „laczy_z” to lista adresów https bez ścieżki, np. https://api.nbp.pl, do 20 pozycji"
        )
    return tuple(x.lower() for x in w)


def sprawdz(d: Any, nazwa: str) -> Ustawienia:  # noqa: ANN401 - zawartość pliku JSON
    if not isinstance(d, dict):
        raise BladUstawien(f"{USTAWIENIA} ma być obiektem JSON")
    start = _tekst(d, "start", MAX_POLECENIE)
    return Ustawienia(
        nazwa=nazwa,
        tytul=" ".join((_tekst(d, "tytul", 200) or nazwa).split())[:80],
        rodzaj="aplikacja" if start and d.get("rodzaj") != "strona" else "strona",
        start=start,
        budowanie=_tekst(d, "budowanie", MAX_POLECENIE),
        wynik=_podfolder(d, "wynik") or ".",
        spa=bool(d.get("spa")),
        dane=_podfolder(d, "dane"),
        zbiory=_zbiory(d.get("zbiory")),
        laczy_z=_laczy_z(d.get("laczy_z")),
    )


def surowe(p: Projekt) -> dict[str, Any]:
    """projekt.json tak, jak leży na dysku; {} gdy go nie ma."""
    try:
        d = json.loads(pliki.czytaj(p.praca, f"{p.folder}/{USTAWIENIA}", MAX_USTAWIENIA))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise BladUstawien(f"{p.folder}/{USTAWIENIA} nie daje się przeczytać ({e}). Popraw go albo usuń") from e
    return d if isinstance(d, dict) else {}


def ustawienia_projektu(p: Projekt) -> Ustawienia:
    return sprawdz(surowe(p), p.nazwa)


def zmien_ustawienia(p: Projekt, zmiany: dict[str, Any]) -> Ustawienia:
    """Dopisuje podane pola (None: bez zmian, pusty tekst: usuń) i zapisuje projekt.json z kompletem pól."""
    d = surowe(p)
    if zmiany.get("start") is not None and "rodzaj" not in zmiany:
        d.pop("rodzaj", None)  # rodzaj wynika z tego, czy projekt ma własny program
    d |= {k: v for k, v in zmiany.items() if v is not None}
    u = sprawdz(d, p.nazwa)
    nowe = {**d, **u.jako_json()}
    tresc = (json.dumps(nowe, ensure_ascii=False, indent=2) + "\n").encode()
    try:
        if pliki.czytaj(p.praca, f"{p.folder}/{USTAWIENIA}", MAX_USTAWIENIA) == tresc:
            return u  # bez zmian: plik zachowuje datę, po której poznajemy, że kod jest ten sam
    except (OSError, ValueError):
        pass
    pliki.zapisz(p.praca, f"{p.folder}/{USTAWIENIA}", tresc)
    return u
