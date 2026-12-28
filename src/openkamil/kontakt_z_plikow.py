"""Telefon i mail klienta z plików, które Kamil niedawno czytał dla tej osoby: karta klienta pokazuje je sama.

Pamiętamy tylko, który plik był czytany i dla kogo. Treść bierzemy z pliku za każdym razem, więc poprawka w nim od razu
widać, a plik usunięty albo z cofniętym dostępem znika z karty. Plik z komputera zostaje na swoim miejscu. Załącznik
z komunikatora żyje tylko tyle, co zlecenie, więc trzymamy jego kopię razem z innymi plikami zleceń: znika po tym samym
czasie i przy „Usuń moje dane”.

Bez zgadywania: wpis jest o kliencie tylko wtedy, gdy w kolumnie z nazwą albo na początku linii stoi cała jego nazwa.
Dwa pasujące wpisy zostają dwoma wpisami, każdy z nazwą pliku.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import time
from collections import OrderedDict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import dysk, dysk_tresc, seria
from openkamil import karta_klienta as kk
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.pamiec import WLASCICIEL, BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

KATALOG = "czytane"  # kopie załączników; sprząta przechowywanie.py
_KLUCZ = "czytane:"
_MIEJSCE = 512  # tyle mieści Meta.wartosc
MAX_PLIKOW = 20  # tyle ostatnich plików jednej osoby
_PAMIETAMY = timedelta(days=30)
LIMIT_CZASU = 4.0  # s na wszystkie pliki jednej karty
DO_SPRAWDZENIA = 300_000  # bajtów: tak mały plik czytamy od razu i bez kontaktów w środku go nie pamiętamy
MAX_WPISOW = 5  # na karcie
_blokada = threading.Lock()

_NAZWA = re.compile(r"^(pelna )?(nazwa|nazwa firmy|name|full name|company name|imie i nazwisko|nazwisko i imie)$")
_MAIL_KOLUMNA = re.compile(r"mail")
_GLOWA = re.compile(
    r"\s*(?:[-*•#]+\s*)?(?:(?:klient|firma|kontrahent|client|company|customer)\s*:\s*)?([^:;,|(–\n]+)", re.I
)


# --- co Kamil czytał --------------------------------------------------------------------------------------------------
def _kogo(osoba: str) -> str:
    """Właściciel to jedna osoba, czy pisze ze Slacka, czy z aplikacji."""
    from openkamil import zgody

    return WLASCICIEL if zgody._jest_wlascicielem(osoba) else osoba


def _skrot(*t: str) -> str:
    return hashlib.sha256("\0".join(t).encode()).hexdigest()[:32]


@dataclass(frozen=True)
class _Czytany:
    osoba: str
    plik: Path
    dysk: bool  # leży w folderze właściciela; inaczej: wśród plików zleceń
    kiedy: datetime


def _wiersze(s) -> list[tuple[Meta, _Czytany | None]]:  # noqa: ANN001
    wynik = []
    for m in s.scalars(select(Meta).where(Meta.klucz.like(f"{_KLUCZ}%"))):
        try:
            d = json.loads(m.wartosc)
            c = _Czytany(d["o"], Path(d["p"]), bool(d["d"]), datetime.fromisoformat(d["t"]))
        except (ValueError, KeyError, TypeError):
            c = None
        wynik.append((m, c))
    return wynik


def _usun_kopie(f: Path) -> None:
    if f.parent.parent == ustawienia().katalog_danych / KATALOG:
        shutil.rmtree(f.parent, ignore_errors=True)


def _teksty(x: Any) -> Iterator[str]:
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict | list | tuple):
        for v in x.values() if isinstance(x, dict) else x:
            yield from _teksty(v)


def _nazwane(p: Praca, argumenty: Any) -> list[tuple[Path, bool]]:
    """Pliki, o które chodziło w tym kroku: podane nazwą, pełną ścieżką, końcówką („*.csv”) albo w programie."""
    teksty = list(_teksty(argumenty))
    razem = "\n".join(teksty).casefold()
    pelne = [t for t in teksty if t.startswith(("/", "~/")) or re.match(r"[A-Za-z]:[\\/]", t)]
    wynik: dict[Path, bool] = {}
    if dysk.dostep(p):
        for t in pelne:
            f = Path(t).expanduser()
            if f.suffix.lower() in dysk_tresc.TABELE | dysk_tresc.TEKSTY:
                try:
                    wynik[dysk.sciezka(str(f))] = True
                except BladPamieci:
                    continue
        for (oryginal, *_), nazwa in p.z_dysku.items():
            if nazwa.casefold() in razem:
                wynik[Path(oryginal)] = True
    moje = [f for k in p.do_programu() if k.is_dir() for f in k.iterdir() if f.is_file() and not f.is_symlink()]
    koncowki = tuple(re.findall(r"\*(\.\w+)", razem))
    podane = [f for f in moje if f.name.casefold() in razem or (koncowki and f.name.casefold().endswith(koncowki))]
    if not podane and "zalaczniki" in razem:  # program przeszedł po całym folderze
        podane = moje
    return [*wynik.items(), *((f, False) for f in podane)]


def po_kroku(p: Praca, argumenty: Any) -> None:
    """Po udanym kroku. Kłopot z zapisem nie może zepsuć pracy, która już się udała."""
    if p.obcy or p.przeglad or p.gdzie.zewnetrzna:
        return
    try:
        zapamietaj(p.gdzie.osoba, _nazwane(p, argumenty))
    except Exception:  # noqa: BLE001
        log.warning("czytane pliki: nie zapamiętałem", exc_info=True)


def zapamietaj(osoba: str, pliki: Iterable[tuple[Path, bool]]) -> None:
    """`pliki`: (ścieżka, czy leży w folderze właściciela)."""
    wazne = [(f, d) for f, d in pliki if dysk_tresc.czytelny(f) and _warto(f)]
    if not wazne:
        return
    osoba, korzen = _kogo(osoba), ustawienia().katalog_danych
    for f, z_dysku in wazne:
        klucz = _KLUCZ + _skrot(osoba, str(f) if z_dysku else f.name.casefold())
        cel = f
        if not z_dysku and not f.is_relative_to(korzen):
            cel = korzen / KATALOG / klucz.removeprefix(_KLUCZ) / f.name
        opis = {"o": osoba, "p": str(cel), "d": z_dysku, "t": datetime.now(UTC).isoformat()}
        zapis = json.dumps(opis, ensure_ascii=False)
        if len(zapis) > _MIEJSCE:
            continue
        with _blokada:
            if cel != f:
                shutil.rmtree(cel.parent, ignore_errors=True)
                cel.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, cel)
            with sesja() as s:
                stary = next((c for m, c in _wiersze(s) if m.klucz == klucz), None)
                s.merge(Meta(klucz=klucz, wartosc=zapis))
            if stary is not None and stary.plik != cel:
                _usun_kopie(stary.plik)
    _przytnij(osoba)


def _przytnij(osoba: str) -> None:
    granica = datetime.now(UTC) - _PAMIETAMY
    with _blokada, sesja() as s:
        wiersze = _wiersze(s)
        moje = sorted((c.kiedy for _, c in wiersze if c and c.osoba == osoba), reverse=True)
        prog = max(granica, moje[MAX_PLIKOW - 1]) if len(moje) > MAX_PLIKOW else granica
        for m, c in wiersze:
            if c is None or c.kiedy < (prog if c.osoba == osoba else granica):
                s.delete(m)
                if c is not None:
                    _usun_kopie(c.plik)


def usun_osoby(s, osoby: Iterable[str]) -> None:  # noqa: ANN001
    """„Usuń moje dane”: w sesji kasowania. Kopie plików znikają razem z innymi plikami zleceń."""
    czyje = {*osoby, *(_kogo(o) for o in osoby)}
    for m, c in _wiersze(s):
        if c is None or c.osoba in czyje:
            s.delete(m)


# --- kontakty w jednym pliku ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Wpis:
    klient: str  # klucz nazwy (karta_klienta._klucz)
    nazwa: str
    wiersz: int | None  # w tabeli
    kontakt: tuple[tuple[str, str], ...]  # (rodzaj, wartość)


def _nazwa_klienta(naglowek: list[str], pola: list[str]) -> str:
    pary = [(n, v) for n, v in zip(naglowek, pola, strict=False) if v]
    klient = next((v for n, v in pary if kk._KLIENT.search(n) and not kk._NIE_NAZWA.search(n)), "")
    klient = klient or next((v for n, v in pary if _NAZWA.match(n)), "")
    d = dict(reversed(pary))
    return klient or " ".join(x for k in ("imie", "nazwisko") if (x := d.get(k)))


def _jest_naglowkiem(pola: list[str]) -> bool:
    klient = any(
        (kk._KLIENT.search(n) and not kk._NIE_NAZWA.search(n)) or _NAZWA.match(n) or n == "nazwisko" for n in pola
    )
    return klient and any(kk._TELEFON.search(n) or _MAIL_KOLUMNA.search(n) or kk._OSOBA.search(n) for n in pola)


def _z_tabeli(kopia: Path) -> Iterator[Wpis]:
    for wiersze in dysk_tresc._wiersze(kopia):
        naglowek: list[str] | None = None
        for nr, w in enumerate(wiersze, 1):
            pola = [re.sub(r"^(\d{7,})\.0$", r"\1", dysk_tresc._pole(v)) for v in w]
            if naglowek is None:
                nazwy = [seria.klucz(v) for v in pola]
                if _jest_naglowkiem(nazwy):
                    naglowek = nazwy
                elif nr >= 10:
                    break  # ta karta nie jest spisem kontaktów
                continue
            nazwa = kk._nazwa(_nazwa_klienta(naglowek, pola))
            if not nazwa:
                continue
            kontakty = kk._Kontakty()
            for n, v in zip(naglowek, pola, strict=False):
                if v == nazwa or kk._KLIENT.search(n) and not kk._NIE_NAZWA.search(n):
                    continue
                if _MAIL_KOLUMNA.search(n) and not kk._NASZ.search(n) and not kk._MAIL.fullmatch(v):
                    for m in kk._MAIL.findall(v):  # dwa adresy w jednym polu
                        kontakty.dodaj("email", m, None)
                elif rodzaj := kk.rodzaj_kontaktu(n, v):
                    kontakty.dodaj(rodzaj, v, None)
            if k := _do_wpisu(kontakty):
                yield Wpis(kk._klucz(nazwa), nazwa, nr, k)


def _do_wpisu(kontakty: kk._Kontakty) -> tuple[tuple[str, str], ...]:
    """Sam adres albo NIP to nie jest kontakt, którego ktoś szuka na karcie."""
    k = tuple((x.rodzaj, x.wartosc) for x in kontakty.lista())
    return k if any(r in ("telefon", "email") for r, _ in k) else ()


def _z_tekstu(kopia: Path) -> Iterator[Wpis]:
    from openkamil import pliki

    tekst = pliki.docx_tekst(kopia) if kopia.suffix.lower() == ".docx" else dysk_tresc._odczyt(kopia)
    for akapit in re.split(r"\n\s*\n", tekst.replace("\r\n", "\n")):
        linie = [x for x in akapit.split("\n") if x.strip()]
        # Linia „Nowak: tel. …” jest o Nowaku. Pod linią z samą nazwą cały akapit jest o niej.
        kawalki = linie if len(linie) == 1 or _kontakt_w(linie[0]) else ["\n".join(linie), *linie[1:]]
        for t in kawalki:
            m = _GLOWA.match(t)
            nazwa = kk._nazwa(m[1]) if m else ""
            if nazwa and len(nazwa) <= 120 and (k := _kontakt_w(t)):
                yield Wpis(kk._klucz(nazwa), nazwa, None, k)


def _kontakt_w(t: str) -> tuple[tuple[str, str], ...]:
    kontakty = kk._Kontakty()
    kontakty.z_tekstu(t, None)
    return _do_wpisu(kontakty)


def _wpisy(kopia: Path) -> dict[str, list[Wpis]]:
    wynik: dict[str, list[Wpis]] = {}
    for w in (_z_tabeli if kopia.suffix.lower() in dysk_tresc.TABELE else _z_tekstu)(kopia):
        wynik.setdefault(w.klient, []).append(w)
    return wynik


def _warto(f: Path) -> bool:
    if f.stat().st_size > DO_SPRAWDZENIA:
        return True
    try:
        return bool(_wpisy(f))
    except Exception:  # noqa: BLE001  (uszkodzony plik)
        return False


_odczytane: OrderedDict[tuple[str, int, int], dict[str, list[Wpis]]] = OrderedDict()


def _z_pliku(c: _Czytany) -> dict[str, list[Wpis]]:
    f = c.plik
    if c.dysk:
        if not (c.osoba == WLASCICIEL and dysk.wlaczone()):
            return {}
        f = dysk.sciezka(str(f))  # dostęp sprawdzamy także wtedy, gdy treść już znamy
    elif not f.is_relative_to(ustawienia().katalog_danych) or f.is_symlink():
        return {}
    if not dysk_tresc.czytelny(f):
        return {}
    st = f.stat()
    klucz = (str(f), st.st_mtime_ns, st.st_size)
    with _blokada:
        if (znane := _odczytane.get(klucz)) is not None:
            _odczytane.move_to_end(klucz)
            return znane
    wynik = dysk.na_kopii(str(f), _wpisy) if c.dysk else _wpisy(f)
    with _blokada:
        for stary in [k for k in _odczytane if k[0] == klucz[0]]:
            del _odczytane[stary]
        _odczytane[klucz] = wynik
        while len(_odczytane) > 2 * MAX_PLIKOW:
            _odczytane.popitem(last=False)
    return wynik


# --- dla karty --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ZPliku:
    pliki: tuple[str, ...]  # nazwy; kilka, gdy w każdym stoi to samo
    wiersz: int | None
    kontakt: tuple[tuple[str, str], ...]


class Czytane:
    """Kontakty ze wszystkich niedawno czytanych plików tej osoby, najświeżej czytane pierwsze."""

    def __init__(self, osoba: str) -> None:
        osoba, granica = _kogo(osoba), datetime.now(UTC) - _PAMIETAMY
        with sesja() as s:
            moje = [c for _, c in _wiersze(s) if c is not None and c.osoba == osoba and c.kiedy >= granica]
        self._pliki: list[tuple[str, dict[str, list[Wpis]]]] = []
        koniec = time.monotonic() + LIMIT_CZASU
        for c in sorted(moje, key=lambda c: c.kiedy, reverse=True):
            if time.monotonic() > koniec:
                log.info("czytane pliki: zabrakło czasu na wszystkie")
                break
            try:
                self._pliki.append((c.plik.name, _z_pliku(c)))
            except (BladPamieci, OSError):
                continue  # przeniesiony, usunięty albo poza dostępem
            except Exception as e:  # noqa: BLE001  (uszkodzony plik nie zabiera kontaktów z pozostałych)
                log.info("nie czytam pliku %s: %s", c.plik.suffix, type(e).__name__)

    def nazwy(self) -> dict[str, str]:
        """Klucz klienta → jak jest zapisany."""
        return {k: w[0].nazwa for _, wpisy in reversed(self._pliki) for k, w in wpisy.items()}

    def o_kliencie(self, klucze: Iterable[str], znane: Iterable[kk.Kontakt] = ()) -> list[ZPliku]:
        juz = {(x.rodzaj, kk._jaki(x.rodzaj, x.wartosc)) for x in znane}
        wynik: dict[frozenset, ZPliku] = {}
        for nazwa, wpisy in self._pliki:
            for w in (w for k in dict.fromkeys(klucze) for w in wpisy.get(k, ())):
                co = frozenset((r, kk._jaki(r, v)) for r, v in w.kontakt)
                if {x for x in co if x[0] != "osoba"} <= juz:
                    continue  # stoi już wyżej, z pamięci albo z listy
                if (jest := wynik.get(co)) is None:
                    wynik[co] = ZPliku((nazwa,), w.wiersz, w.kontakt)
                elif nazwa not in jest.pliki:
                    wynik[co] = ZPliku((*jest.pliki, nazwa), None, jest.kontakt)
        return list(wynik.values())
