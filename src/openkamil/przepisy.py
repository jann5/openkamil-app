"""Jak powstał gotowy plik: narzędzia i dane, z których Kamil go zrobił.

Człowiek wraca z „daj mu 5% rabatu” i chce tej samej oferty z jedną zmianą. Kamil w nowym zleceniu widzi tylko gotowy
plik, więc bez tego zapisu robił go od nowa: innym programem, w innych kolorach, bez logo. Tu każdy krok, który
zapisał albo zmienił plik w wynikach zlecenia, zostaje obok nich (`.przepis/`), a gdy ten sam plik wróci w następnym
zleceniu, `plik_czytaj` pokazuje, czym i z jakich danych powstał.

Plik poznajemy po treści, więc wersja zmieniona przez człowieka nie dostaje przepisu starej. Obraz komunikator bywa, że
zapisze po swojemu: ten poznajemy po nazwie w tym samym wątku, chyba że przysłał go człowiek. Program może mieć w sobie
więcej, niż widać w pliku, więc przepis dostaje tylko ta sama osoba, w tym samym wątku albo tam, gdzie odpowiedź czyta
sama. Zapis znika razem z plikami zlecenia (`przechowywanie`)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import threading
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import komputer, obrazy, pliki_rozmowy
from openkamil.config import ustawienia

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

FOLDER = ".przepis"
KROKI = "kroki.json"
PROGRAMY = {"kod_uruchom": ("kod", ".py"), "powloka_uruchom": ("polecenie", ".sh")}
MAX_KROKOW = 60
MAX_POKAZ = 15_000  # znaków przepisu w wyniku narzędzia; cały program i tak leży w pliku roboczym
MAX_SKROT = 200 * 1024 * 1024
_blokada = threading.Lock()  # kilka narzędzi jednego zlecenia może działać naraz

TU, OSOBNO, INDZIEJ = (
    "w tej rozmowie",
    "wcześniej w tej rozmowie prywatnej, w osobnym zleceniu",
    "w innej rozmowie z tą osobą",
)

Stan = dict[str, tuple[int, int]]


@dataclass(frozen=True)
class Przepis:
    plik: str
    kiedy: str
    kroki: list[dict] = field(default_factory=list)  # puste: plik jest Kamila, ale przepisu ta osoba nie zobaczy
    gdzie: str = ""  # TU, OSOBNO albo INDZIEJ (dwa ostatnie: zawsze ta sama osoba); puste: stary zapis tego nie mówi
    dawna_nazwa: str = ""  # jak nazwał go Kamil, gdy teraz nazywa się inaczej


def _pliki(k: Path) -> list[Path]:
    return [x for d in (k, k / komputer.ROBOCZE) if d.is_dir() for x in d.iterdir() if x.is_file() and x.name[0] != "."]


def stan(p: Praca) -> Stan:
    if p._wyniki is None:
        return {}
    wynik = {}
    try:
        for x in _pliki(p._wyniki):
            with contextlib.suppress(FileNotFoundError):  # inne narzędzie tego zlecenia właśnie go zabrało
                s = x.stat()
                wynik[x.name] = (s.st_size, s.st_mtime_ns)
    except OSError:
        log.warning("nie odczytano plików wyników", exc_info=True)
    return wynik


def _osoba(p: Praca) -> str:
    return f"{p.gdzie.zespol}|{p.gdzie.osoba}"


def _watek(p: Praca) -> str:
    m = p.miejsce
    return "" if m is None else f"{m.kanal}|{m.zespol}|{m.rozmowa}|{m.watek}"


def _gdzie(p: Praca, d: dict) -> str:
    """W której rozmowie powstał plik. W rozmowie prywatnej każda wiadomość bez wątku to osobne zlecenie: Kamil nie widzi
    tam poprzedniego, a dla człowieka to dalej ta sama rozmowa."""
    if p.miejsce is None:
        if p.aplikacja and d.get("aplikacja") == p.aplikacja:
            return TU
        return INDZIEJ if d.get("watek") or (p.aplikacja and d.get("aplikacja")) else ""
    dawny, ten = str(d.get("watek") or ""), _watek(p)
    if dawny == ten:
        return TU
    if p.gdzie.prywatna and dawny.split("|")[:3] == ten.split("|")[:3]:
        return OSOBNO
    return INDZIEJ if dawny or d.get("aplikacja") else ""


def _skrot(plik: Path) -> str | None:
    if plik.stat().st_size > MAX_SKROT:
        return None
    with plik.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()[:40]


def _skrot_nazwy(watek: str, nazwa: str) -> str:
    return "n-" + hashlib.sha256(f"{watek}|{nazwa}".encode()).hexdigest()[:40]


def _wczytaj(folder: Path) -> dict:
    try:
        d = json.loads((folder / KROKI).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("kroki"), list) else {}
    except (OSError, ValueError):
        return {}


def po_kroku(p: Praca, narzedzie: str, argumenty: Any, przed: Stan, *, przyniesione: bool = False) -> list[str]:
    """Zapisz krok, jeśli zmienił pliki wyników, i zwróć ich nazwy. `przyniesione`: cudzy plik bez zmian, więc krok
    zostaje (przyda się w przepisie pliku, który z niego powstanie), ale sam plik nie dostaje znaku „zrobił go Kamil”.
    Kłopot z zapisem nie zatrzymuje pracy."""
    zmienione: list[str] = []
    try:
        teraz = stan(p)
        zmienione = sorted(n for n, s in teraz.items() if przed.get(n) != s)
        if not zmienione or not isinstance(argumenty, dict):
            return zmienione
        with _blokada:
            _zapisz(p, narzedzie, argumenty, zmienione, znaki=not przyniesione)
    except (OSError, TypeError, ValueError):
        log.warning("nie zapisano, jak powstał plik", exc_info=True)
    return zmienione


def _zapisz(p: Praca, narzedzie: str, argumenty: dict, zmienione: list[str], *, znaki: bool) -> None:
    folder = p.katalog_wynikow() / FOLDER
    folder.mkdir(exist_ok=True)
    d = _wczytaj(folder) or {
        "osoba": _osoba(p),
        "watek": _watek(p),
        "aplikacja": p.aplikacja or "",
        "kroki": [],
    }
    tresc = json.dumps(argumenty, ensure_ascii=False)
    znane = {n for k in d["kroki"] for n in k["pliki"]}
    for k in p.do_programu():  # poprawka poprawki: zostaje cały przepis, nie sam ostatni krok
        for x in k.iterdir() if k.is_dir() else ():
            if x.is_file() and x.name not in znane and x.name in tresc and (stary := znajdz(p, x)) and stary.kroki:
                d["kroki"] += [{**k, "pliki": sorted({*k["pliki"], x.name})} for k in stary.kroki]
    d["kroki"].append({"narzedzie": narzedzie, "argumenty": argumenty, "pliki": zmienione})
    d["kroki"] = d["kroki"][-MAX_KROKOW:]
    d["kiedy"] = p.start.date().isoformat()
    tmp = folder / "kroki.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / KROKI)
    for n in zmienione if znaki else ():
        plik = p.katalog_wynikow() / n
        if plik.is_file() and not _bez_zmian(p, plik) and (s := _skrot(plik)):
            (folder / s).write_text(n, encoding="utf-8")
            if d["watek"] and plik.suffix.lower() in obrazy.OBRAZY:
                (folder / _skrot_nazwy(d["watek"], n)).write_text(n, encoding="utf-8")


def _bez_zmian(p: Praca, plik: Path) -> bool:
    """Plik człowieka przełożony do wyników co do bajtu, także wyjęty przez program z jego paczki ZIP. To dalej jego
    plik: inaczej faktura wyjęta z paczki wracałaby kiedyś jako „ten plik zrobiłeś Ty”."""
    from openkamil.narzedzia import ROZPAKOWANE

    rozmiar = plik.stat().st_size
    tresc = None
    for k in (*p.do_programu(), p.katalog_wynikow() / ROZPAKOWANE):
        for x in k.iterdir() if k.is_dir() else ():
            if not x.is_file():
                continue
            if x.stat().st_size == rozmiar and _skrot(x) == _skrot(plik):
                return True
            if x.suffix.lower() != ".zip" or rozmiar > MAX_SKROT or not zipfile.is_zipfile(x):
                continue
            tresc = tresc if tresc is not None else plik.read_bytes()
            with (
                contextlib.suppress(OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile),
                zipfile.ZipFile(x) as z,
            ):
                # suma kontrolna i rozmiar są w spisie paczki, więc rozpakowujemy tylko to, co i tak się zgadza
                suma = zlib.crc32(tresc)
                if any(i.file_size == rozmiar and i.CRC == suma and z.read(i) == tresc for i in z.infolist()):
                    return True
    return False


def _dla_pliku(kroki: list[dict], nazwa: str) -> list[dict]:
    """Kroki, z których powstał ten plik: te, które go zapisały, i te, które zrobiły pliki, z których korzystały."""
    potrzebne, wybrane = {nazwa}, []
    znane = {n for k in kroki for n in k["pliki"]}
    for k in reversed(kroki):
        if potrzebne & set(k["pliki"]):
            wybrane.append(k)
            tresc = json.dumps(k["argumenty"], ensure_ascii=False)
            potrzebne |= {n for n in znane if n in tresc}
    return wybrane[::-1]


def znajdz(p: Praca, plik: Path) -> Przepis | None:
    """Przepis pliku, który Kamil zrobił we wcześniejszym zleceniu. None: to nie jego plik albo ktoś go już zmienił.
    O pliku z cudzej rozmowy, a na kanale także z rozmowy prywatnej, też None: nikt się nie dowie, że taka praca była."""
    inny: Przepis | None = None
    try:
        skad = pliki_rozmowy.pochodzenie(plik)
        nazwa = (skad.nazwa if skad else "") or plik.name  # „plakat (2).png” to w rozmowie „plakat.png”
        szukane = [s] if (s := _skrot(plik)) else []
        if _watek(p) and plik.suffix.lower() in obrazy.OBRAZY and not pliki_rozmowy.od_zlecajacego(plik):
            szukane.append(_skrot_nazwy(_watek(p), nazwa))
        for s in szukane:
            for znak in sorted((ustawienia().katalog_danych / "pliki").glob(f"*/{FOLDER}/{s}"), reverse=True):
                if znak.parent.parent == p._wyniki:
                    continue  # plik z tego zlecenia: Kamil wie, jak go zrobił
                d = _wczytaj(znak.parent)
                ten_watek = bool(_watek(p)) and d.get("watek") == _watek(p)
                if not d:
                    continue
                kiedy, swoj = str(d.get("kiedy") or ""), d.get("osoba") == _osoba(p)
                if swoj and (ten_watek or p.gdzie.tylko_osoba()):
                    dawna, gdzie = znak.read_text(encoding="utf-8"), _gdzie(p, d)
                    r = Przepis(
                        plik.name, kiedy, _dla_pliku(d["kroki"], dawna), gdzie, dawna if dawna != plik.name else ""
                    )
                    if gdzie == TU:
                        return r
                    inny = inny if inny and inny.kroki else r
                elif ten_watek:
                    inny = inny or Przepis(plik.name, kiedy, gdzie=TU)
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("nie odczytano, jak powstał plik", exc_info=True)
    return inny


_ZASADA = (
    "Prośba o poprawkę dotyczy tylko tego, o czym pisze człowiek: układ, kolory, logo, kolejność i reszta treści mają "
    "zostać takie same."
)


_JAK = (
    "Zacznij od plik_czytaj: pokaże też, czym i z jakich danych plik powstał. Potem plik_zmien albo to samo narzędzie z "
    "poprawioną daną, nie nowy projekt."
)
_ODESLANE = {
    TU: "Twoja praca z tej rozmowy, odesłana bez zmian",
    OSOBNO: "Twoja dawna praca z tej rozmowy prywatnej, ale z osobnego zlecenia, przysłana teraz bez zmian",
    INDZIEJ: "Twoja dawna praca z innej rozmowy z tą osobą, przysłana teraz bez zmian",
    "": "Twoja dawna praca, przysłana teraz bez zmian",
}
_DAWNE = {
    TU: "Wcześniej w tej rozmowie zrobiłeś Ty",
    OSOBNO: "Wcześniejsze pliki, które zrobiłeś Ty w tej rozmowie prywatnej, w osobnym zleceniu",
    INDZIEJ: "Wcześniejsze pliki, które zrobiłeś Ty w innej rozmowie z tą osobą",
    "": "Wcześniejsze pliki, które zrobiłeś Ty",
}
_SAME_DAWNE = {
    TU: "Pliki z tej rozmowy, które zrobiłeś Ty",
    OSOBNO: "Pliki, które zrobiłeś Ty wcześniej w tej rozmowie prywatnej, w osobnym zleceniu",
    INDZIEJ: "Pliki przysłane w tej rozmowie, które zrobiłeś Ty w innej rozmowie z tą osobą",
    "": "Pliki, które zrobiłeś Ty",
}


def _nazwa(p: Praca, n: str, dawna: str = "") -> str:
    if (wlasciwa := p.dawne_nazwy.get(n)) is None:
        return f"„{n}”" + (f" (zrobiłeś go jako „{dawna}”)" if dawna else "")
    return f"„{n}” (Twoja wersja pliku „{wlasciwa}”; poprawioną oddaj jako „{wlasciwa}”)"


def _wymien(p: Praca, moje: dict[str, tuple[str, str]], slowa: dict[str, str]) -> list[str]:
    """Pliki Kamila z podziałem na to, gdzie powstały: jedno zdanie na miejsce."""
    wynik = []
    for gdzie, zdanie in slowa.items():
        if nazwy := [_nazwa(p, n, dawna) for n, (g, dawna) in moje.items() if g == gdzie]:
            wynik.append(f"{zdanie}: {', '.join(nazwy[:10])}")
    return wynik


def dopisek(p: Praca) -> str:
    """Do polecenia: które pliki z rozmowy zrobił sam Kamil, żeby prośba o zmianę nie skończyła się nowym projektem.
    Plik z tej wiadomości jest zawsze na liście przysłanych, także gdy to dawna praca Kamila."""
    moje: dict[str, tuple[str, str]] = {}
    if p.wejscie is not None and p.wejscie.is_dir():
        for x in sorted(p.wejscie.iterdir()):
            if x.is_file() and (r := znajdz(p, x)) is not None:
                moje[x.name] = (r.gdzie, r.dawna_nazwa)
    if p.dawne is not None:  # na starcie zlecenia są tu tylko pliki Kamila z tej rozmowy (pliki_oddane.dolacz)
        moje |= {x.name: (TU, "") for x in sorted(p.dawne.iterdir()) if x.name not in p.z_zatrzymanej}
    if not moje:
        return ""
    podzial = pliki_rozmowy.podziel(p.wejscie, p.dawne)
    nowe = podzial.nowe if podzial else ()
    if not nowe:
        return f"\n\n{'. '.join(_wymien(p, moje, _SAME_DAWNE))}. {_ZASADA} {_JAK}"
    # „Popraw ten” z nowym plikiem dotyczy nowego pliku, choćby Kamil oddał wcześniej plik o tej samej nazwie.
    czesci = [f"Z tą wiadomością człowiek przysłał: {', '.join(nowe)}. „Ten plik” to plik z tej wiadomości"]
    odeslane = {n: m for n, m in moje.items() if n in nowe}
    czesci += _wymien(p, odeslane, _ODESLANE)
    czesci += [
        f"{x}; weź je, gdy prośba mówi o nich"
        for x in _wymien(p, {n: m for n, m in moje.items() if n not in nowe}, _DAWNE)
    ]
    return f"\n\n{'. '.join(czesci)}. {_ZASADA}" + (f" {_JAK}" if odeslane else "")


def opis(p: Praca, plik: Path) -> str:
    """Do wyniku plik_czytaj: przepis pliku i to, jak go użyć. Pusty: plik nie jest Kamila."""
    if (r := znajdz(p, plik)) is None:
        return ""
    wstep = f"\n\nTen plik zrobiłeś Ty ({', '.join(x for x in (r.kiedy, r.gdzie) if x)}). {_ZASADA}"
    if not r.kroki:
        return f"{wstep} Zmień go przez plik_zmien."
    kroki, programy, zostalo = [], [], MAX_POKAZ
    for i, k in enumerate(r.kroki, 1):
        nazwa, a = k["narzedzie"], k["argumenty"]
        if nazwa in PROGRAMY and isinstance(a.get(PROGRAMY[nazwa][0]), str):
            pole, koncowka = PROGRAMY[nazwa]
            tresc, robocza = a[pole], f"tmp_przepis_{i}{koncowka}"
            if _poloz(p, robocza, tresc):
                programy.append(f"{komputer.DO_WATKU}/{robocza}")
        else:
            tresc = json.dumps(a, ensure_ascii=False)
        if len(tresc) > zostalo:
            tresc = tresc[: max(zostalo, 0)] + "\n(…dalej przycięte)"
        zostalo -= len(tresc)
        kroki.append(f"Krok {i}, {nazwa}, pliki: {', '.join(k['pliki'])}\n{tresc}")
    jak = " Zmianę słów i kwot w Wordzie, Excelu i PowerPoincie zrobisz przez plik_zmien. Inaczej powtórz kroki poniżej z poprawioną daną."
    if programy:
        jak += (
            f" Programy masz też w plikach: {', '.join(programy)}. Wczytaj taki w kod_uruchom, podmień to, co ma być "
            f"inne, i uruchom; plik zapisz jako „{p.dawne_nazwy.get(plik.name, plik.name)}”, chyba że człowiek chce "
            "osobnej wersji."
        )
    return f"{wstep}{jak}\n\nJak powstał:\n" + "\n\n".join(kroki)


def _poloz(p: Praca, nazwa: str, tresc: str) -> bool:
    if not komputer.wlaczone():
        return False
    k = p.katalog_wynikow() / komputer.ROBOCZE
    try:
        k.mkdir(parents=True, exist_ok=True)
        (k / nazwa).write_text(tresc, encoding="utf-8")
        return True
    except OSError:
        return False
