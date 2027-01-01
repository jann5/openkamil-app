"""Foldery człowieka na Macu (Biurko, Dokumenty, Pobrane) bez wieszania pracy.

Przy pierwszym zajrzeniu do takiego folderu macOS pyta człowieka, a otwarcie folderu nie kończy się, dopóki ktoś nie
odpowie. W aplikacji folder jest częścią jednej prośby o wszystkie zgody (dostepy.py), więc `wejdz` nie otwiera takiego,
o który macOS jeszcze nie pytał. Poza nią nikt może nie siedzieć przy komputerze, więc `wejdz` sprawdza folder w osobnym
wątku i czeka krótko. Potem narzędzie kończy się jasnym zdaniem, a Kamil robi resztę zadania. Jedno okno systemu to jeden
wątek, choćby Kamil próbował wiele razy i z wielu rozmów. Po odpowiedzi zadanie, które czekało, rusza dalej samo: odkłada
je kolejka (dostepy.zaczekaj), a gdy to nie zlecenie z kolejki, `Praca.w_tle`.

Wołaj `wejdz` przed pierwszym odczytem z folderu człowieka i nigdy pod blokadą, na którą czekają inne rozmowy. Gdy
folder jest tylko jednym z wielu do przejrzenia, `wpuszcza` mówi, czy go pominąć, a `o_czekaniu`, co wtedy napisać."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import dostepy, z_obrazu_dysku
from openkamil.config import ustawienia
from openkamil.ekran import dostepy_mac
from openkamil.ekran import zgody_mac as zm
from openkamil.jezyk_okna import dwa, wersja, z_przekladem
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

PAMIEC_S = 60.0
LIMIT_S = 3.0  # tyle czeka pierwsze narzędzie; gdy okno systemu dalej stoi, następne nie czekają wcale
_CHRONIONE = {"Desktop": "Biurko", "Documents": "Dokumenty", "Downloads": "Pobrane"}

PO_ZGODZIE = (
    "Człowiek wpuścił OpenKamil do folderu {}, na który czekało to zadanie. Dokończ tylko to, co na niego czekało. Nie "
    "powtarzaj tego, co już zrobione albo wysłane. Gdy nic nie zostało, napisz to jednym zdaniem."
)


class CzekaNaZgode(BladPamieci):
    """macOS pyta człowieka o folder i nie ma jeszcze odpowiedzi."""


@dataclass(eq=False)
class _Proba:
    """Jedno otwarcie folderu, które czeka na odpowiedź w oknie systemu."""

    folder: Path
    od: float = field(default_factory=time.monotonic)
    koniec: threading.Event = field(default_factory=threading.Event)
    wpuszcza: bool = True
    czekaja: list[Praca] = field(default_factory=list)
    wiedza: set[str] = field(default_factory=set)  # osoby, które dostały już zdanie, co kliknąć


_lock = threading.Lock()  # tylko na zapisy poniżej, nigdy na czas otwierania folderu
_trwajace: dict[Path, _Proba] = {}
_gotowe: list[tuple[Praca, Path]] = []  # zgoda przyszła, zadanie rusza, gdy skończy się jego obecna próba
_odlozone: list[tuple[Praca, Path]] = []  # zadania, które do folderu ma wznowić kolejka
_wpuszczone: dict[Path, float] = {}  # kiedy macOS ostatnio wpuścił; przy wielu plikach nie pytamy o każdy z osobna
_praca: ContextVar[Praca | None] = ContextVar("kamil_czekajaca_praca", default=None)


@contextmanager
def w_pracy(p: Praca) -> Iterator[None]:
    """Na czas jednego narzędzia: kto czeka, wiadomo też głęboko w odczycie plików, gdzie nikt nie podaje `p`."""
    znak = _praca.set(p)
    try:
        yield
    finally:
        _praca.reset(znak)


def chroniony(sciezka: Path) -> Path | None:
    """Folder człowieka, o który macOS pyta, gdy `sciezka` jest w nim albo nim jest. None: nie ma o co pytać."""
    if sys.platform != "darwin":
        return None
    dom = Path.home()
    for s in (sciezka, Path(os.path.realpath(sciezka))):
        for d in (dom, Path(os.path.realpath(dom))):
            if s.is_relative_to(d) and (reszta := s.relative_to(d).parts) and reszta[0] in _CHRONIONE:
                return dom / reszta[0]
    return None


def moze_byc(jest: Callable[[], object]) -> bool:
    """Czy to, o co pyta `jest`, jest na dysku, bez otwierania folderu. Gdy macOS nie da nawet tego sprawdzić: może
    być, a `wejdz` powie człowiekowi, co kliknąć."""
    try:
        return bool(jest())
    except PermissionError:
        return True


def wejdz(sciezka: Path, p: Praca | None = None, wstep: str = "", *, odmowa: bool = True) -> None:
    """Wraca, gdy z folderu można czytać. Rzuca `BladPamieci`, gdy macOS nie wpuszcza albo jeszcze czeka na człowieka.
    `wstep`: co Kamil już sprawdził bez tego folderu (całe zdanie dla modelu). `odmowa=False`: o odmowie powie
    wywołujący. Bez `p` liczy się praca z `w_pracy`, a poza pracą (zegar, klik na karcie) nie ma czego wznawiać."""
    if (folder := chroniony(sciezka)) is None:
        return
    p = p or _praca.get()
    if _niedawno(folder):
        _doszlo(folder, p)
        return
    if _w_jednej_prosbie(folder):
        raise _bez_pytania(folder, p, wstep)
    proba = _sprawdz(folder)
    if (pierwszy_raz := _zapisz(proba, p)) is not None:
        raise _czeka(folder, p, wstep, pierwszy_raz)
    if not proba.wpuszcza and odmowa:
        raise _odmowa(folder, p, wstep)


def wpuszcza(sciezka: Path) -> bool | None:
    """Czy z folderu można czytać. None: macOS jeszcze czeka na odpowiedź człowieka."""
    if (folder := chroniony(sciezka)) is None or _niedawno(folder):
        return True
    if _w_jednej_prosbie(folder):
        return False
    proba = _sprawdz(folder)
    return proba.wpuszcza if proba.koniec.is_set() else None


def o_czekaniu(sciezki: list[Path]) -> tuple[str, list[Path]]:
    """Zdanie dla modelu o pominiętych folderach, na które macOS czeka, i te ścieżki. Praca wróci do nich po zgodzie."""
    p = _praca.get()
    zdania: dict[Path, str] = {}
    czekaja = []
    for s in sciezki:
        if (folder := chroniony(s)) is None:
            continue
        with _lock:
            proba = _trwajace.get(folder)
        if proba is None:
            continue
        if folder not in zdania and (pierwszy_raz := _zapisz(proba, p)) is not None:
            zdania[folder] = _czeka(folder, p, "", pierwszy_raz).dla_modelu
        if folder in zdania:
            czekaja.append(s)
    return " ".join(zdania.values()), czekaja


def _w_jednej_prosbie(folder: Path) -> bool:
    """macOS o ten folder jeszcze nie pytał, a aplikacja umie poprosić o wszystko naraz: osobne okienko niepotrzebne."""
    if not ustawienia().zgody_w_aplikacji or z_obrazu_dysku.krok() is not None:
        return False
    with _lock:
        if folder in _trwajace:
            return False
    return zm.nie_pytano(folder)


def _niedawno(folder: Path) -> bool:
    return time.monotonic() - _wpuszczone.get(folder, -PAMIEC_S) < PAMIEC_S


def _doszlo(folder: Path, p: Praca | None) -> None:
    """To zadanie samo doszło do folderu, więc nie wraca do niego drugi raz."""
    with _lock:
        _gotowe[:] = [(x, f) for x, f in _gotowe if x is not p or f != folder]
        zostaja = [(x, f) for x, f in _odlozone if x is not p or f != folder]
        odlozone, _odlozone[:] = len(zostaja) < len(_odlozone), zostaja
    if odlozone and p is not None:
        dostepy.juz_jest(p, (_rodzaj(folder),))


def _rodzaj(folder: Path) -> str:
    return f"{zm.PLIKI}:{folder.name}"


def _odloz(folder: Path, p: Praca) -> None:
    with _lock:
        if not any(x is p and f == folder for x, f in _odlozone):
            _odlozone.append((p, folder))


def _sprawdz(folder: Path) -> _Proba:
    proba = _zacznij(folder)
    proba.koniec.wait(max(0.0, proba.od + LIMIT_S - time.monotonic()))
    return proba


def _zapisz(proba: _Proba, p: Praca | None) -> bool | None:
    """Zapisuje czekające zadanie. None: jest już odpowiedź; True: ta osoba nie wie jeszcze, co kliknąć."""
    if proba.koniec.is_set():
        _doszlo(proba.folder, p)
        return None
    # Bez pewnej odpowiedzi macOS kolejka nie wiedziałaby, kiedy wrócić: wtedy pilnuje tego otwarcie folderu.
    kolejka = p is not None and zm.nie_pytano(proba.folder) and dostepy.zaczekaj(p, (_rodzaj(proba.folder),))
    if kolejka and p is not None:
        _odloz(proba.folder, p)
    with _lock:
        if proba.koniec.is_set():
            return None
        if p is None:
            return True
        pierwszy_raz = p.zlecajacy not in proba.wiedza
        proba.wiedza.add(p.zlecajacy)
        if not kolejka and not any(x is p for x in proba.czekaja):
            proba.czekaja.append(p)
        return pierwszy_raz


def _zacznij(folder: Path) -> _Proba:
    with _lock:
        if (proba := _trwajace.get(folder)) is None:
            proba = _trwajace[folder] = _Proba(folder)
            threading.Thread(target=_otworz, args=(proba,), name="folder-czlowieka", daemon=True).start()
        return proba


def _otworz(proba: _Proba) -> None:
    try:
        with os.scandir(proba.folder) as wpisy:
            next(iter(wpisy), None)
        _wpuszczone[proba.folder] = time.monotonic()
    except PermissionError:
        proba.wpuszcza = False
    except OSError:
        pass  # np. nie ma takiego folderu: powie o tym zwykły odczyt
    with _lock:
        _trwajace.pop(proba.folder, None)
        proba.koniec.set()
        czekaly = proba.czekaja if proba.wpuszcza else []
        _gotowe.extend((p, proba.folder) for p in czekaly)
    from openkamil import narzedzia

    for p in czekaly:
        if not narzedzia.trwa(p):
            koniec_pracy(p)


def koniec_pracy(p: Praca) -> None:
    """Próba zadania się skończyła. Gdy w trakcie przyszła zgoda na folder, a Kamil już do niego nie wrócił, zadanie
    rusza dalej w tym samym wątku rozmowy."""
    with _lock:
        foldery = [f for x, f in _gotowe if x is p]
        _gotowe[:] = [(x, f) for x, f in _gotowe if x is not p]
        _odlozone[:] = [(x, f) for x, f in _odlozone if x is not p]
    if not foldery or p.w_tle is None or (p.bramka is not None and p.bramka.czy_zatrzymane):
        return
    polecenie = PO_ZGODZIE.format(", ".join(f"„{_CHRONIONE[f.name]}”" for f in foldery))

    def dalej() -> None:
        try:
            p.w_tle(polecenie, (), p.katalog_wynikow())
        except Exception:
            log.exception("nie udało się wznowić zadania po zgodzie na folder")

    threading.Thread(target=dalej, name="po-zgodzie-na-folder", daemon=True).start()


def _nazwa(folder: Path) -> str:
    return z_przekladem(_CHRONIONE[folder.name], folder.name)


def _czeka(folder: Path, p: Praca | None, wstep: str, pierwszy_raz: bool) -> CzekaNaZgode:
    if p is not None and not dostepy.komputer_wlasciciela(p):
        zdanie = dwa("Folder „{}” czeka na zgodę właściciela tego komputera.", _nazwa(folder))
    elif (krok := z_obrazu_dysku.krok()) is not None:
        # Okno z pytaniem stoi i trzyma zadanie, ale na listę w Ustawieniach nie ma po co wysyłać.
        zdanie = dwa(
            "Czekam na dostęp do folderu „{}”: na Macu z OpenKamil kliknij „Pozwól” w oknie, które o niego pyta. {}",
            _nazwa(folder),
            krok,
        )
    else:
        zdanie = dwa(
            "Czekam na dostęp do folderu „{}”: na Macu z OpenKamil kliknij „Pozwól” w oknie, które o niego pyta.",
            _nazwa(folder),
        )
    mow = (
        f"Napisz osobie raz, jednym zdaniem: „{wersja(zdanie, p is not None and p.en)}”"
        if pierwszy_raz
        else "Ta osoba dostała już prośbę, co kliknąć, więc jej nie powtarzaj; napisz najwyżej, czego przez to brakuje."
    )
    potem = (
        "Po odpowiedzi OpenKamil sam wznowi to zadanie w tym wątku."
        if p is not None and p.w_tle is not None
        else "Po odpowiedzi wystarczy to samo wywołanie, bez restartu aplikacji."
    )
    return CzekaNaZgode(
        zdanie,
        dla_modelu=f"{wstep} macOS czeka na odpowiedź człowieka, czy OpenKamil może zajrzeć do folderu "
        f"„{_CHRONIONE[folder.name]}”. {mow} Nie próbuj teraz ponownie i nie omijaj tego pytania. Zrób resztę zadania, "
        f"która nie wymaga tego folderu. {potem}".strip(),
        nie_ruszylo=True,
    )


def jak_wlaczyc(foldery: list[Path]) -> str:
    """Zdanie dla modelu o folderach, do których macOS nie wpuszcza: właścicielowi jedna prośba, nikomu innemu żadna."""
    if (krok := z_obrazu_dysku.krok()) is not None:
        return str(krok)
    for f in foldery:
        if (folder := chroniony(f)) is not None:
            zm.odmowil(folder)
    d, p = dostepy_mac.dostep(zm.PLIKI), _praca.get()
    if p is None:
        return f"{dostepy.zdanie_aktualizacji(d.id)}Włącza się to tutaj: {d.gdzie}."
    return _dalej(p, d)


def _dalej(p: Praca, d: dostepy.Dostep) -> str:
    if dostepy.komputer_wlasciciela(p):
        return dostepy.po_odmowie(p, d)
    return (
        "Zgodę może dać tylko właściciel tego komputera, więc nie proś o nią tej osoby i nie dawaj jej instrukcji. Napisz "
        "jednym zdaniem, czego przez to nie ma, i zrób resztę zadania."
    )


def _bez_pytania(folder: Path, p: Praca | None, wstep: str) -> CzekaNaZgode:
    zm.odmowil(folder)
    if p is not None and dostepy.komputer_wlasciciela(p):
        _odloz(folder, p)
    zdanie, model = _nie_wpuszcza(folder, p, wstep)
    return CzekaNaZgode(zdanie, dla_modelu=model, nie_ruszylo=True)


def _odmowa(folder: Path, p: Praca | None, wstep: str) -> BladPamieci:
    zm.odmowil(folder)
    zdanie, model = _nie_wpuszcza(folder, p, wstep)
    return BladPamieci(zdanie, dla_modelu=model, nie_ruszylo=True)


def _nie_wpuszcza(folder: Path, p: Praca | None, wstep: str) -> tuple[str, str]:
    d = dostepy_mac.dostep(zm.PLIKI)
    if (krok := z_obrazu_dysku.krok()) is not None:
        zdanie = dwa("macOS nie wpuszcza OpenKamil do folderu „{}”. {}", _nazwa(folder), krok)
    else:
        zdanie = dwa("macOS nie wpuszcza OpenKamil do folderu „{}”. Włącza się to tutaj: {}.", _nazwa(folder), d.gdzie)
    if p is None:
        return zdanie, f"{wstep} {zdanie} Nie próbuj ponownie i zrób resztę zadania.".strip()
    fakt = f"macOS nie wpuszcza OpenKamil do folderu „{_CHRONIONE[folder.name]}”."
    return zdanie, f"{wstep} {fakt} {_dalej(p, d)}".strip()
