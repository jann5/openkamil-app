"""Pliki stałego zadania: wzór pisma, cennik, lista klientów dołączone do prośby „co poniedziałek zrób z tego…”.

Zadanie rusza za tydzień albo za rok, a pliki z rozmowy znikają po sprzątaniu, więc przy zakładaniu powstaje ich kopia.
Każde uruchomienie dostaje własną kopię z tej kopii: praca Kamila nie zmienia wzoru na następny raz. Kopie leżą
w „wyzwalacze”, razem z innymi danymi stałych zadań (usuwa je „Usuń moje dane”), i znikają razem z zadaniem."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import unicodedata
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import nazwy_plikow, pliki_rozmowy, sciezki
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import warunki
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)
_blokada = threading.RLock()

NOTA = " Do tego stałego zadania należą pliki, które ta osoba do niego dała: {nazwy}. Masz je w załącznikach."
NOTA_BRAKU = (
    " Do tego stałego zadania należały też pliki, których nie udało się teraz wczytać: {nazwy}. Powiedz o tym osobie "
    "i poproś, żeby przysłała je jeszcze raz."
)
ZA_DUZO = "stałe zadanie trzyma najwyżej {ile} plików; wybierz te, bez których nie da się go zrobić"
ZA_DUZE = tu(
    "pliki mają razem ponad {mb} MB, a tyle mieści jedno stałe zadanie. Gdy leżą na tym komputerze, wpisz do zadania "
    "ich pełną ścieżkę: Kamil przeczyta je z dysku"
)
BRAK_MIEJSCA = "nie udało się zapisać plików zadania (sprawdź, czy na dysku jest miejsce)"
ZACHOWANE = " Pliki do każdego uruchomienia: {nazwy} (OpenKamil trzyma ich kopię)."
USUNIETE = " Zadanie nie ma już własnych plików."
NIEZAPISANE = (
    " Zadanie jest założone, ale bez plików: {powod}. Powiedz o tym osobie; dodasz je potem: rutyna_zmien z akcja=zmien, "
    "numer={id} i polem pliki."
)
ZA_DUZY = tu("plik {nazwa} ma ponad {mb} MB. Gdy leży na tym komputerze, wpisz do opisu zadania jego pełną ścieżkę")
PUSTY = "plik {nazwa} jest pusty"
NIEDODANE = (
    " Zadanie nie dostało plików z tej wiadomości ({nazwy}). Jeśli ma z nich korzystać za każdym razem, dodaj je teraz: "
    "rutyna_zmien z akcja=zmien, numer={id} i polem pliki."
)
POLE = (
    {"type": "array", "items": {"type": "string"}},
    False,
    "nazwy plików z tej rozmowy, z których zadanie ma korzystać przy każdym uruchomieniu (wzór, cennik, lista). OpenKamil "
    "zachowa ich kopię z tej chwili. Gdy plik leży na komputerze i ktoś go zmienia, zamiast tego wpisz jego pełną ścieżkę "
    "do opisu zadania",
)


def _katalog(id_: int) -> Path:
    return warunki._katalog() / "zalaczniki" / str(int(id_))  # noqa: SLF001


def _katalog_zrodel(id_: int) -> Path:
    return _katalog(id_).with_name(f"{int(id_)}.zrodla.json")


def _zrodla(id_: int) -> dict[str, list[str]]:
    try:
        return json.loads(_katalog_zrodel(id_).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _zapisz_zrodla(id_: int, d: Mapping[str, Iterable[str]]) -> None:
    """Cały plik naraz: urwany zapis (pełny dysk) zgubiłby źródła i plik Kamila uszedłby za plik od osoby."""
    cel = _katalog_zrodel(id_)
    if d := {n: sorted(x) for n, x in d.items() if x}:
        nowy = cel.with_name(f"{cel.name}.nowe")
        nowy.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        nowy.replace(cel)
    else:
        cel.unlink(missing_ok=True)


def _ubyly(id_: int, d: Mapping[str, Iterable[str]]) -> None:
    """Pliki już zmienione, zostaje skreślić źródła tych, których nie ma. Gdy się nie uda, Kamil najwyżej zapyta raz
    za dużo, więc zmiana plików i tak jest udana."""
    try:
        _zapisz_zrodla(id_, d)
    except OSError:
        log.warning("źródła plików stałego zadania %s", id_, exc_info=True)


def zrodla(id_: int) -> frozenset[str]:
    """Skąd są pliki zadania, których nie dała osoba, tylko Kamil sam je wziął (z dysku, z poczty)."""
    return frozenset(x for lista in _zrodla(id_).values() for x in lista)


def od_osoby(id_: int, zrodlo: str) -> bool:
    """„komputer:cennik.xlsx” to plik, który osoba sama dała do tego zadania: leży w załącznikach uruchomienia, więc jego
    treść nie jest nowym źródłem. Plik z dysku ma tu pełną ścieżkę i to nie jest on, nawet gdy nazywa się tak samo."""
    rodzaj, _, plik_ = zrodlo.partition(":")
    f = Path(plik_)
    if rodzaj != "komputer" or not plik_ or (sciezki.z_folderem(plik_) and warunki._katalog() not in f.parents):  # noqa: SLF001
        return False
    klucz = unicodedata.normalize("NFC", f.name).casefold()
    moje = {unicodedata.normalize("NFC", n).casefold(): n for n in nazwy(id_)}
    return klucz in moje and not _zrodla(id_).get(moje[klucz])


def wziete_przez_kamila(p: Praca, pliki: Iterable[Path]) -> dict[Path, frozenset[str]]:
    """Plik z rozmowy albo z okna jest od osoby. Ten, który Kamil sam skopiował do tej pracy, ma prywatne źródło, chyba
    że osoba nazwała je w tej samej prośbie."""
    from openkamil.rutyny.pochodzenie import OBCA
    from openkamil.rutyny.zrodla_zgody import nienazwane

    if p._wyniki is None:  # noqa: SLF001  (niczego nie brał)
        return {}
    z_dysku = {nazwa: f"komputer:{klucz[0]}" for klucz, nazwa in p.z_dysku.items()}
    wynik = {}
    for f in pliki:
        if f.parent != p.katalog_wynikow():
            continue
        skad = {z_dysku[f.name]} if f.name in z_dysku else p.skad_pliki.get(f.name, frozenset())
        wynik[f] = frozenset(x for x in skad if nienazwane({x}, p.slowa[:1], p.zlecajacy, praca={x, OBCA}))
    return wynik


def _pliki(id_: int) -> list[Path]:
    k = _katalog(id_)
    return sorted(p for p in k.iterdir() if p.is_file()) if k.is_dir() else []


def nazwy(id_: int) -> list[str]:
    return [p.name for p in _pliki(id_)]


def wskazane(p: Praca, a: dict, id_: int | None = None) -> list[Path] | None:
    """Pliki z pola `pliki`, tylko spośród tych, które ta praca i tak widzi, a przy zmianie także dotychczasowe pliki
    zadania `id_`. None: pola nie podano."""
    if a.get("pliki") is None:
        return None
    lista = a["pliki"] if isinstance(a["pliki"], list) else [a["pliki"]]
    katalogi = p.katalogi()
    if id_ is not None:
        katalogi.append(_katalog(id_))
    return sprawdz(pl.znajdz(str(n), katalogi) for n in dict.fromkeys(lista) if str(n).strip())


def sprawdz(pliki: Iterable[Path]) -> list[Path]:
    lista = list(dict.fromkeys(pliki))
    _w_limicie(len(lista), sum(f.stat().st_size for f in lista))
    return lista


def _w_limicie(ile: int, razem: int) -> None:
    from openkamil.pliki_zlecen import MAX_PLIKOW, MAX_RAZEM

    if ile > MAX_PLIKOW:
        raise BladPamieci(ZA_DUZO.format(ile=MAX_PLIKOW))
    if razem > MAX_RAZEM:
        raise BladPamieci(ZA_DUZE.format(mb=MAX_RAZEM // (1024 * 1024)))


def zachowaj(id_: int, pliki: list[Path], skad: Mapping[Path, frozenset[str]] | None = None) -> list[str]:
    """Kopia plików dla zadania; zastępuje poprzednie. `skad`: źródła plików, które Kamil wziął sam. Najpierw cały nowy komplet, dopiero potem zamiana: gdy zabraknie
    miejsca, zostają stare."""
    from openkamil.kanaly.slack import _bezpieczna_nazwa

    with _blokada:
        cel = _katalog(id_)
        dawne, zrodla_ = _zrodla(id_), {}
        nowy = cel.with_name(f"{cel.name}.nowe")
        shutil.rmtree(nowy, ignore_errors=True)
        if pliki:
            zajete: set[str] = set()
            try:
                nowy.mkdir(parents=True)
                for f in pliki:
                    nazwa = _bezpieczna_nazwa(f.name, zajete)
                    shutil.copyfile(f, nowy / nazwa)
                    zrodla_[nazwa] = dawne.get(f.name, ()) if f.parent == cel else (skad or {}).get(f, ())
                # Przed zamianą plików: gdyby coś przerwało, plik bez źródła uszedłby za plik od osoby.
                _zapisz_zrodla(id_, {n: {*dawne.get(n, ()), *zrodla_.get(n, ())} for n in {*dawne, *zrodla_}})
            except OSError as e:
                shutil.rmtree(nowy, ignore_errors=True)
                log.warning("pliki stałego zadania %s", id_, exc_info=True)
                raise BladPamieci(BRAK_MIEJSCA) from e
        shutil.rmtree(cel, ignore_errors=True)
        if pliki:
            nowy.rename(cel)
        _ubyly(id_, zrodla_)
        return nazwy(id_)


def plik(id_: int, nazwa: str) -> Path | None:
    """Plik zadania po nazwie z listy (sama nazwa: niczego spoza katalogu zadania)."""
    return next((p for p in _pliki(id_) if p.name == nazwa), None)


def dodaj(id_: int, nazwa: str, tresc: bytes) -> list[str]:
    """Plik dodany w oknie aplikacji. Ta sama nazwa podmienia dotychczasowy: nowy cennik zamiast starego."""
    from openkamil.kanaly.slack import _bezpieczna_nazwa

    nazwa = _bezpieczna_nazwa(nazwa, set())
    if not tresc:
        raise BladPamieci(PUSTY.format(nazwa=nazwa))
    if len(tresc) > pl.MAX_Z_ROZMOWY:
        raise BladPamieci(ZA_DUZY.format(nazwa=nazwa, mb=pl.MAX_Z_ROZMOWY // (1024 * 1024)))
    with _blokada:
        dawne = [p for p in _pliki(id_) if nazwy_plikow.klucz(p.name) == nazwy_plikow.klucz(nazwa)]
        inne = [p for p in _pliki(id_) if p not in dawne]
        _w_limicie(len(inne) + 1, sum(p.stat().st_size for p in inne) + len(tresc))
        nowy = _katalog(id_).with_name(f"{int(id_)}.nowy")
        try:
            _katalog(id_).mkdir(parents=True, exist_ok=True)
            nowy.write_bytes(tresc)
            nowy.replace(_katalog(id_) / nazwa)
        except OSError as e:
            nowy.unlink(missing_ok=True)
            log.warning("pliki stałego zadania %s", id_, exc_info=True)
            raise BladPamieci(BRAK_MIEJSCA) from e
        nazwy_plikow.nadaj_pisownie(_katalog(id_) / nazwa)
        for p in dawne:
            if p.name != nazwa and not p.samefile(_katalog(id_) / nazwa):
                p.unlink(missing_ok=True)
        _ubyly(id_, {n: x for n, x in _zrodla(id_).items() if nazwy_plikow.klucz(n) != nazwy_plikow.klucz(nazwa)})
        return nazwy(id_)


def usun_plik(id_: int, nazwa: str) -> bool:
    with _blokada:
        if (p := plik(id_, nazwa)) is None:
            return False
        p.unlink(missing_ok=True)
        _ubyly(id_, {n: x for n, x in _zrodla(id_).items() if n != nazwa})
        return True


def usun(id_: int) -> None:
    with _blokada:
        shutil.rmtree(_katalog(id_), ignore_errors=True)
        _katalog_zrodel(id_).unlink(missing_ok=True)


def do_uruchomienia(id_: int, inne: Path | None) -> tuple[Path | None, str]:
    """(katalog załączników, dopisek do polecenia). `inne`: pliki tego uruchomienia (np. strona przed zmianą i po niej)."""
    with _blokada:
        if not (moje := nazwy(id_)):
            return inne, ""
        cel = inne or warunki._nowy_katalog(id_)  # noqa: SLF001
        try:
            pliki_rozmowy.daj_do_zadania(cel, _katalog(id_))
        except OSError:  # brak miejsca: zadanie rusza z tym, co się skopiowało, i mówi, czego nie ma
            log.warning("pliki stałego zadania %s", id_, exc_info=True)
        sa = [n for n in moje if (cel / n).is_file()]
        brak = [n for n in moje if n not in sa]
        nota = (NOTA.format(nazwy=", ".join(sa)) if sa else "") + (
            NOTA_BRAKU.format(nazwy=", ".join(brak)) if brak else ""
        )
        return (cel if sa or inne else None), nota


def po_zalozeniu(p: Praca, id_: int, pliki: list[Path] | None) -> str:
    """Zdanie dla Kamila: co zadanie trzyma albo że plik dołączony do tej prośby do niego nie trafił."""
    if pliki:
        try:
            return ZACHOWANE.format(nazwy=", ".join(zachowaj(id_, pliki, wziete_przez_kamila(p, pliki))))
        except BladPamieci as e:  # zadanie już jest: ponowne założenie nic by nie dało
            return NIEZAPISANE.format(powod=e, id=id_)
    if pliki is not None:
        return ""
    podzial = pliki_rozmowy.podziel(p.wejscie, p.dawne)
    return NIEDODANE.format(nazwy=", ".join(podzial.nowe), id=id_) if podzial and podzial.nowe else ""
