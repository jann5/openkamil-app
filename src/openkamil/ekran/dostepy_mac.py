"""Zgody macOS jako wpisy wspólnego mechanizmu (dostepy.py) i zdania, po których poznajemy odmowę macOS."""

from __future__ import annotations

import errno
import re
import time
from functools import partial
from pathlib import Path

from openkamil import z_obrazu_dysku
from openkamil.dostepy import CZEKA, OKNO, Dostep, przejscie
from openkamil.ekran import zgody_mac as zm
from openkamil.jezyk_okna import Dwujezyczny, z_przekladem

RODZAJE = tuple(zm.ZGODY)
OSOBNE = (zm.AUTOMATYZACJA, zm.PLIKI)  # osobno dla każdego programu i folderu: jeden działa, drugi może jeszcze nie
_OKNO_S = 8  # tyle aplikacja ma na pokazanie okna; dopiero jej potwierdzenie pozwala napisać „jest na ekranie”
_programy: dict[str, str] = {}  # którymi programami macOS nie dał sterować (identyfikator: nazwa), ostatni na końcu


def _gdzie(zgoda: str) -> Dwujezyczny:
    z = zm.ZGODY[zgoda]
    if zm.w_aplikacji(zgoda):
        return z_przekladem("OpenKamil › Ustawienia › Dostęp do Maca", "OpenKamil › Settings › Mac access")
    return z_przekladem(
        f"Ustawienia systemowe › Prywatność i ochrona › {z.nazwa}: {z.jak}",
        f"System Settings › Privacy & Security › {z.en[0]}: {z.en[2]}",
    )


def _lista(nazwy: list[str], i: str) -> str:
    return nazwy[0] if len(nazwy) == 1 else f"{', '.join(nazwy[:-1])} {i} {nazwy[-1]}"


def _wlacz(zgody: tuple[str, ...], okno: str) -> Dwujezyczny:
    co, co_en = ("ją", "it on") if len(zgody) == 1 else ("wszystko za jednym razem", "everything on in one go")
    if any(zm.w_aplikacji(z) for z in zgody):
        if okno == OKNO:
            return z_przekladem(
                f"Włącz {co} w oknie OpenKamil na ekranie Maca.", f"Turn {co_en} in the OpenKamil window on your Mac."
            )
        if okno == CZEKA:
            return z_przekladem(
                f"Prośba czeka na ekranie Maca: gdy przy nim usiądziesz, włącz {co}. Do tego czasu robię resztę.",
                f"The request is waiting on your Mac: when you’re back, turn {co_en}. Meanwhile I’m doing the rest.",
            )
        return z_przekladem(
            f"Na Macu otwórz OpenKamil › Ustawienia › Dostęp do Maca i włącz {co}.",
            f"On your Mac, open OpenKamil › Settings › Mac access and turn {co_en}.",
        )
    if zgody == (zm.AUTOMATYZACJA,) and _programy:
        nazwa = [*_programy.values()][-1]
        return z_przekladem(
            f"Kliknij „OK” w okienku na ekranie Maca, które pyta o program „{nazwa}”.",
            f"Click “OK” in the window on your Mac that asks about the app “{nazwa}”.",
        )
    if len(zgody) == 1:
        g = _gdzie(zgody[0])
        if okno == OKNO:
            return z_przekladem(f"Otworzyłem {g}.", f"I opened {g.en}.")
        return z_przekladem(f"Włącza się ją tutaj: {g}.", f"Turn it on here: {g.en}.")
    listy = _lista([f"„{zm.ZGODY[x].nazwa}”" for x in zgody], "i")
    listy_en = _lista([f"“{zm.ZGODY[x].en[0]}”" for x in zgody], "and")
    return z_przekladem(
        f"W Ustawieniach systemowych › Prywatność i ochrona włącz OpenKamil od razu na tych listach: {listy}.",
        f"In System Settings › Privacy & Security, turn OpenKamil on in all of these lists: {listy_en}.",
    )


def _odnow(zgoda: str, okno: str) -> Dwujezyczny:
    """Zostaje już tylko wpis na liście po dawnej wersji OpenKamil. W aplikacji zastępuje go jej okno."""
    z = zm.ZGODY[zgoda]
    lista, lista_en = f"Prywatność i ochrona › {z.nazwa}", f"Privacy & Security › {z.en[0]}"
    if zm.w_aplikacji(zgoda) and okno == OKNO:
        # Działającej zgody aplikacja nie usuwa bez kliknięcia człowieka (link może otworzyć każda strona).
        return z_przekladem(
            "Kliknij „Napraw teraz” w oknie OpenKamil na ekranie Maca i włącz ją jeszcze raz.",
            "Click “Fix now” in the OpenKamil window on your Mac and turn it on again.",
        )
    if zm.w_aplikacji(zgoda):
        return z_przekladem(
            "Na Macu otwórz OpenKamil › Ustawienia › Dostęp do Maca i przy tej zgodzie kliknij „Nie działa?”.",
            "On your Mac, open OpenKamil › Settings › Mac access and click “Not working?” next to it.",
        )
    if zgoda in zm.NA_LISCIE:
        return z_przekladem(
            f"W Ustawieniach systemowych › {lista} zaznacz OpenKamil, usuń go przyciskiem −, dodaj od nowa przyciskiem + "
            "(Aplikacje, OpenKamil) i włącz.",
            f"In System Settings › {lista_en}, select OpenKamil, remove it with the − button, add it again with + "
            "(Applications, OpenKamil) and turn it on.",
        )
    return z_przekladem(
        f"Wyłącz ją i włącz jeszcze raz (Ustawienia systemowe › {lista}).",
        f"Turn it off and on again (System Settings › {lista_en}).",
    )


def _otworz(zgoda: str, zgody: tuple[str, ...], naprawa: bool, ktos: bool) -> str:
    """Co naprawdę jest teraz na ekranie Maca. Samo „polecenie poszło” to jeszcze nie okno."""
    if z_obrazu_dysku.krok() is not None:
        zm.pokaz_w_aplikacji(zgoda)  # ani pytań macOS, ani Ustawień: zgoda dana tej kopii przepadnie
        return ""
    if zm.w_aplikacji(zgoda):
        od = time.time()
        zm.pokaz_w_aplikacji(*zgody, naprawa=naprawa)
        return _z_aplikacji(od)
    if not ktos:
        return ""  # bez aplikacji nie ma komu przytrzymać okna do powrotu człowieka
    if zgoda == zm.AUTOMATYZACJA and _programy:
        zm.zapytaj_o_program([*_programy][-1])
        return ""
    if not naprawa:
        zm.popros_systemowo(zgoda)
    zm.otworz_ustawienia(zgoda)
    return OKNO if zm.ustawienia_na_ekranie() else ""


def _z_aplikacji(od: float) -> str:
    koniec = time.monotonic() + _OKNO_S
    while time.monotonic() < koniec:
        p = przejscie()
        if p.get("czas", 0) >= od - 1 and p.get("stan") in (OKNO, CZEKA):
            return p["stan"]
        time.sleep(0.4)
    return ""


def _na_co(zgoda: str) -> tuple[str, ...]:
    if zgoda == zm.PLIKI:
        return tuple(f"{zgoda}:{f.name}" for f in zm.niewpuszczone())
    return tuple(f"{zgoda}:{b}" for b in [*_programy][-1:]) if zgoda == zm.AUTOMATYZACJA else ()


def czekanie(rodzaj: str) -> tuple[bool | None, bool] | None:
    """Stan jednego folderu („pliki:Documents”) albo programu („automatyzacja:com.apple.Notes”): czy jest zgoda i czy
    człowiek odmówił. None: to zgoda bez takiego szczegółu."""
    zgoda, _, co = rodzaj.partition(":")
    if zgoda == zm.PLIKI and co in zm.CHRONIONE:
        folder = Path.home() / co
        return zm.stan_folderu(folder), zm.folder_odmowiony(folder)
    if zgoda == zm.AUTOMATYZACJA and co:
        return zm.stan_programu(co), zm.program_odmowiony(co)
    return None


def _odmowiono(zgoda: str) -> bool:
    if zgoda == zm.AUTOMATYZACJA:  # tę odmowę macOS zgłasza dopiero po kliknięciu „Nie zezwalaj”
        return not _programy or zm.program_odmowiony([*_programy][-1])
    return zm.odmowiono(zgoda)


def dostep(zgoda: str) -> Dostep:
    z = zm.ZGODY[zgoda]
    return Dostep(
        id=zgoda,
        nazwa=z_przekladem(z.nazwa, z.en[0]),
        po_co=z_przekladem(z.po_co, z.en[1]),
        sprawdz=lambda: zm.stan(zgoda),
        otworz=partial(_otworz, zgoda),
        gdzie=_gdzie(zgoda),
        odnow=partial(_odnow, zgoda),
        wlacz=_wlacz,
        odmowiono=lambda: _odmowiono(zgoda),
        czeka=lambda: _na_co(zgoda),
        sprawa=next(iter(_na_co(zgoda)), "") if zgoda == zm.AUTOMATYZACJA else "",
        w_zestawie=zgoda != zm.AUTOMATYZACJA,  # macOS pyta o każdy program osobno, przy jego pierwszym użyciu
        zastepuje=(zm.PLIKI,) if zgoda == zm.DYSK else (),
        najpierw=z_obrazu_dysku.krok(),
    )


def wszystkie() -> dict[str, Dostep]:
    return {z: dostep(z) for z in zm.ZGODY}


# Kody i angielskie zdania z samego macOS: w wersji polskiej kod w nawiasie zostaje ten sam.
_ODMOWY = (
    (zm.AUTOMATYZACJA, re.compile(r"\(-1743\)|Not authori[sz]ed to send Apple events", re.I)),
    (zm.DOSTEPNOSC, re.compile(r"\(-25211\)|not allowed assistive access", re.I)),
    (zm.NAGRYWANIE, re.compile(r"could not create image from (?:display|window|rect)", re.I)),
)
_PLIK = re.compile(r"(?P<plik>(?:~|/|\./)?[^\n:'\"]*[^\n:'\"\s])['\"]?: Operation not permitted")


_PROGRAM = re.compile(r"to send Apple events to ([^\n.(]+)|application \"([^\"\n]+)\"", re.I)


def _zapamietaj_program(tekst: str) -> str | None:
    if (m := _PROGRAM.search(tekst)) and (b := zm.identyfikator(nazwa := (m[1] or m[2]).strip())):
        _programy.pop(b, None)
        _programy[b] = nazwa
        return b
    return None


def z_przerwanego(polecenie: str) -> str | None:
    """Polecenie nie skończyło się na czas. Czy dlatego, że okienko macOS pyta o program i nikt jeszcze nie kliknął?"""
    if "osascript" not in polecenie or not (b := _zapamietaj_program(polecenie)):
        return None
    return zm.AUTOMATYZACJA if zm.nie_pytano_o_program(b) else None


def z_tekstu(tekst: str) -> str | None:
    """Której zgody brakuje, z tego, co wypisał program."""
    for zgoda, wzor in _ODMOWY:
        if wzor.search(tekst):
            if zgoda == zm.AUTOMATYZACJA:
                _zapamietaj_program(tekst)
            return zgoda
    for m in _PLIK.finditer(tekst):
        plik = Path(m["plik"].strip()).expanduser()
        if id_ := _z_miejsca(
            plik if plik.is_absolute() else Path.home() / plik
        ):  # polecenia ruszają z katalogu domowego
            return id_
    return None


def z_pliku(e: OSError) -> str | None:
    """EPERM to odmowa macOS, a EACCES zwykłe prawa pliku, na które zgoda nic nie da."""
    if e.errno != errno.EPERM or not e.filename:
        return None
    return _z_miejsca(Path(str(e.filename)))


def _z_miejsca(plik: Path) -> str | None:
    dom = Path.home()
    if folder := zm.folder_chroniony(plik):
        zm.odmowil(folder)
        return zm.PLIKI
    if plik.is_relative_to(dom / "Library") or plik.is_relative_to(dom / ".Trash"):
        return zm.DYSK
    return None  # np. plik zablokowany w Finderze albo część systemu: tego żadna zgoda nie zmieni
