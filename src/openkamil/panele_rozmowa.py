"""Panel w wątku komunikatora: obraz razem z odpowiedzią i przycisk „Otwórz panel”, bez otwierania aplikacji.

Kamil nie musi o obrazie pamiętać: po zapisie panelu robi go program. Na kanale obraz ma tylko to, o co ktoś tam
poprosił: cały panel ułożony w tym wątku, a z innego panelu same dodane albo zmienione kafelki."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import naprawy, panele
from openkamil import pliki as pl
from openkamil.config import ustawienia
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.rozmowa.model import AKCJA_PANEL, Przycisk
from openkamil.wpisy import skrot_rozmowy
from openkamil.zdania_serwera import na_serwerze, tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.panele import Kafelek, Obraz, Widok

log = logging.getLogger(__name__)

Z_PRZYCISKIEM = ("slack", "teams")
MAX_TYTUL = 50


def w_rozmowie(p: Praca) -> bool:
    """Człowiek pisze w wątku komunikatora. Nie okno aplikacji, stałe zadanie, przegląd po pracy ani pomocnik."""
    return p.miejsce is not None and p.aplikacja is None and p.rutyna is None and not p.przeglad and p.dziennik is None


def watek(p: Praca) -> str:
    m = p.miejsce
    return skrot_rozmowy(m.kanal, f"{m.zespol}:{m.rozmowa}:{m.watek}") if m is not None and p.aplikacja is None else ""


def stad(p: Praca, w: Widok) -> bool:
    """Panel ułożony w tym wątku."""
    return bool(tu := watek(p)) and w.tresc.get("watek") == tu


def do_pokazania(p: Praca, o: Obraz, zmienione: list[Kafelek]) -> list[Kafelek]:
    return o.kafelki if p.gdzie.tylko_osoba() or stad(p, o.widok) else zmienione


def zapisz_obraz(p: Praca, cel: Path, o: Obraz) -> None:
    """Obraz do rozmowy: wąski, do czytania na telefonie. W oknie aplikacji szeroki, jak eksport z ekranu."""
    from openkamil import panele_obraz, panele_raport

    (panele_raport if p.miejsce is None or p.aplikacja is not None else panele_obraz).zapisz(cel, o, en=p.en)


def zabierz(p: Praca, id_: int) -> None:
    """Obraz sprzed tej zmiany nie idzie już do człowieka."""
    if (stary := p.panele.pop(id_, None)) is not None:
        p.wybor.cofnij([stary])
        p.pliki[:] = [f for f in p.pliki if f != stary]
        stary.unlink(missing_ok=True)


def pokaz(p: Praca, o: Obraz, zmienione: list[Kafelek]) -> str:
    """Po zapisie panelu w rozmowie: obraz do odpowiedzi. Zwraca zdania dla Kamila."""
    from openkamil.narzedzia import _wskaz

    w = o.widok
    zabierz(p, w.id)
    p.panele[w.id] = None
    kafelki, t = do_pokazania(p, o, zmienione), ""
    if kafelki:
        cel = wolny(p, w.nazwa, ".png")
        try:
            zapisz_obraz(p, cel, replace(o, kafelki=kafelki))
        except Exception:  # panel jest zapisany, więc bez obrazu praca idzie dalej
            log.exception("obraz panelu %s", w.id)
            t = "Obrazu nie udało się zrobić, więc podaj te liczby w odpowiedzi. "
        else:
            _wskaz(p, cel, "obraz panelu", samo=True)
            p.panele[w.id] = cel
            czego = "panelu" if len(kafelki) == len(o.kafelki) else "tylko zmienionych kafelków, bo to kanał"
            t = f"Obraz {czego} pójdzie do wątku razem z Twoją odpowiedzią; drugiego nie rób. "
    return (
        f"{t}W odpowiedzi podaj w jednym zdaniu najważniejszą liczbę, bez przepisywania reszty. {_wejscie(p)}Prośba "
        "o zmianę w tym wątku dotyczy tego panelu. „Wysyłaj mi to co poniedziałek” to rutyna_zaloz z treścią: "
        f"panel_czytaj „{w.nazwa}” z raport=obraz, w wiadomości najważniejsza liczba."
    )


def wolny(p: Praca, nazwa: str, koncowka: str) -> Path:
    """Miejsce na plik. Dwa obrazy tego samego panelu, np. za dwa miesiące, to dwa pliki."""
    cel = p.katalog_wynikow() / pl.nazwa_pliku(nazwa, koncowka)
    baza, n = cel.stem, 2
    while cel in p.wybor.pliki:
        cel = cel.with_name(f"{baza} ({n}){koncowka}")
        n += 1
    return cel


def _wejscie(p: Praca) -> str:
    if p.miejsce is not None and p.miejsce.kanal in Z_PRZYCISKIEM:
        return "Pod odpowiedzią będzie przycisk „Otwórz panel”. "
    return "Cały panel jest w aplikacji, w zakładce Panele. "


# --- przycisk ---------------------------------------------------------------------------------------------------------


def przycisk(numery: tuple[int, ...], en: bool = False) -> Przycisk | None:
    """„Otwórz panel” pod odpowiedzią: ostatni panel z tej pracy, o ile jeszcze jest."""
    w = next((w for nr in reversed(numery) if (w := _panel(nr)) is not None), None)
    if w is None:
        return None
    napis = "Open dashboard" if en else "Otwórz panel"
    if na_serwerze():  # nie ma komputera z oknem Kamila, jest aplikacja na telefonie i w przeglądarce
        return Przycisk(napis, f"{ustawienia().strona_telefonu.rstrip('/')}/?panel={w.id}")
    return Przycisk(napis, akcja=AKCJA_PANEL, wartosc=str(w.id))


def _panel(nr: str | int) -> Widok | None:
    try:
        return panele.znajdz_numer(Gdzie(WLASCICIEL, None), int(nr))
    except (ValueError, BladPamieci):
        return None


def otworz(numer: str, kto: str) -> str:
    """Kliknięcie „Otwórz panel” przez `kto`. Zwraca zdanie tylko dla tej osoby."""
    from openkamil.zgody import _jest_wlascicielem

    if not _jest_wlascicielem(kto):
        return "Cały panel otwiera właściciel Kamila w aplikacji. Napisz tu, co chcesz zobaczyć, a pokażę to w wątku."
    if (w := _panel(numer)) is None:
        return "Tego panelu już nie ma. Napisz, co ma pokazywać, a ułożę go od nowa."
    t = w.nazwa if len(w.nazwa) <= MAX_TYTUL else w.nazwa[: MAX_TYTUL - 1].rstrip() + "…"
    if not naprawy.mozna():
        from openkamil.narzedzia import adres_serwera

        adres = f"{adres_serwera()}/?w=aplikacja&panel={w.id}"
        return tu("Panel „{}” otworzysz tutaj, na komputerze Kamila: {}", t, adres)
    if _na_ekran(w.id):
        return tu(
            "Otworzyłem na komputerze Kamila panel „{}”. Na telefonie znajdziesz go w aplikacji, w zakładce Panele.", t
        )
    return tu("Nie mogę teraz otworzyć okna na komputerze Kamila. Panel „{}” jest w aplikacji, w zakładce Panele.", t)


def _na_ekran(id_: int) -> bool:
    try:
        return naprawy._most("POST", "/ekran", {"strona": "panele", "panel": id_}).get("ok") is True
    except Exception:  # aplikacja zamknięta albo zajęta: człowiek dostaje drogę słowami
        log.warning("okno panelu się nie otworzyło", exc_info=True)
        return False
