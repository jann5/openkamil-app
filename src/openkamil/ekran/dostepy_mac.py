"""Zgody macOS jako wpisy wspólnego mechanizmu (dostepy.py) i zdania, po których poznajemy odmowę macOS."""

from __future__ import annotations

import errno
import re
from functools import partial
from pathlib import Path

from openkamil import z_obrazu_dysku
from openkamil.dostepy import Dostep
from openkamil.ekran import zgody_mac as zm
from openkamil.jezyk_okna import Dwujezyczny, z_przekladem

_STARA = z_przekladem(
    " Jeśli była już włączona, macOS przestał ją uznawać po aktualizacji OpenKamil i trzeba ją włączyć od nowa.",
    " If it was already on, macOS stopped honouring it after an OpenKamil update, so turn it on again.",
)
_WPIS_PLUS = z_przekladem(
    " Przełącznik może wyglądać na włączony: to wpis po poprzedniej wersji, którego Mac już nie uznaje.",
    " The switch may look on: that entry is from the previous version and the Mac no longer honours it.",
)
_WPIS = z_przekladem(
    " Jeśli wygląda na włączoną, to wpis po poprzedniej wersji: wyłącz ją i włącz jeszcze raz.",
    " If it looks on, that entry is from the previous version: turn it off and on again.",
)
_RESTART = (
    " macOS może po włączeniu poprosić o ponowne uruchomienie OpenKamil („Zakończ i otwórz ponownie”); wtedy "
    "zadanie wróci, gdy właściciel napisze do Kamila jeszcze raz."
)


def _gdzie(zgoda: str, otwarte: bool) -> Dwujezyczny:
    z = zm.opis_zgody(zgoda) if otwarte else zm.ZGODY[zgoda]
    return z_przekladem(
        f"Ustawienia systemowe › Prywatność i ochrona › {z.nazwa}: {z.jak}",
        f"System Settings › Privacy & Security › {z.en[0]}: {z.en[2]}",
    )


def _odnow(zgoda: str, otwarte: bool) -> Dwujezyczny:
    """Wpis na liście pochodzi od dawnej wersji OpenKamil i trzeba go zastąpić. W aplikacji robi to jej okienko,
    człowiekowi zostaje przełącznik."""
    z = zm.ZGODY[zgoda]
    lista, lista_en = f"Prywatność i ochrona › {z.nazwa}", f"Privacy & Security › {z.en[0]}"
    if zgoda not in zm.Z_PLUSEM:
        co = f"Wyłącz ją i włącz jeszcze raz (Ustawienia systemowe › {lista})"
        co_en = f"Turn it off and on again (System Settings › {lista_en})"
    elif zm.w_aplikacji(zgoda) and otwarte:
        # Działającej zgody aplikacja nie usuwa bez kliknięcia człowieka (link może otworzyć każda strona).
        co = (
            "Otworzyłem naprawę na ekranie Maca. Gdy OpenKamil zapyta, kliknij „Napraw teraz”, a potem "
            + zm.JAK_W_OKIENKU
        )
        co_en = (
            "I opened the repair on the Mac’s screen. If OpenKamil asks, click “Fix now”, then " + zm.JAK_W_OKIENKU_EN
        )
    elif zm.w_aplikacji(zgoda):
        co = (
            "Na Macu otwórz OpenKamil › Ustawienia › Dostęp do Maca i przy tej zgodzie kliknij „Włącz” albo „Nie "
            "działa?”: stary wpis zniknie sam"
        )
        co_en = (
            "On the Mac, open OpenKamil › Settings › Mac access and click “Turn on” or “Not working?” next to it: the "
            "old entry is removed for you"
        )
    else:
        co = (
            f"W Ustawieniach systemowych › {lista} zaznacz OpenKamil, usuń go przyciskiem −, dodaj od nowa przyciskiem + "
            "(Programy, OpenKamil) i włącz"
        )
        co_en = (
            f"In System Settings › {lista_en}, select OpenKamil, remove it with the − button, add it again with + "
            "(Applications, OpenKamil) and turn it on"
        )
    return z_przekladem(
        f"Zwykle wpis na liście pochodzi od poprzedniej wersji OpenKamil. {co}. Gdyby to nie pomogło, zamknij OpenKamil "
        "i otwórz ponownie.",
        f"Usually the entry on the list comes from a previous version of OpenKamil. {co_en}. If that doesn’t help, quit "
        "OpenKamil and open it again.",
    )


def _otworz(zgoda: str, naprawa: bool) -> None:
    if z_obrazu_dysku.krok() is not None:
        return zm.pokaz_w_aplikacji(zgoda)  # ani pytań macOS, ani Ustawień: zgoda dana tej kopii przepadnie
    if not naprawa:
        zm.popros_systemowo(zgoda)
    zm.otworz_ustawienia(zgoda, naprawa)


def dostep(zgoda: str) -> Dostep:
    z = zm.ZGODY[zgoda]
    return Dostep(
        id=zgoda,
        nazwa=z_przekladem(z.nazwa, z.en[0]),
        po_co=z_przekladem(z.po_co, z.en[1]),
        sprawdz=lambda: zm.stan(zgoda),
        otworz=partial(_otworz, zgoda),
        gdzie=partial(_gdzie, zgoda),
        odnow=partial(_odnow, zgoda),
        dopisek=_STARA if zgoda in zm.Z_PLUSEM else "",
        stary_wpis=_WPIS_PLUS if zgoda in zm.Z_PLUSEM else _WPIS,
        po_wlaczeniu=_RESTART if zgoda in (zm.NAGRYWANIE, zm.DYSK) else "",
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


def z_tekstu(tekst: str) -> str | None:
    """Której zgody brakuje, z tego, co wypisał program."""
    for zgoda, wzor in _ODMOWY:
        if wzor.search(tekst):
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
