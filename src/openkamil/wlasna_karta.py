"""Karty zgody samego Kamila widać też tam, gdzie Kamil klika: w Slacku, w Teams, w innym komunikatorze i na stronie.
Decyduje na nich człowiek. Kamil nie naciska na nich niczego, także po „Zatwierdź” na innej karcie i na żadne zlecenie.

Kartę poznajemy po jej własnej treści z bazy (tytuł razem z nagłówkiem albo z przyciskami), a nie po napisie na
klikanym przycisku. Dlatego nie zależy to od języka ani od tego, jak ten przycisk się nazywa.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.pamiec import BladPamieci
from openkamil.teksty_en import KARTY, KAWALKI, ZDANIA

log = logging.getLogger(__name__)

NIE_KLIKAM = (
    "to karta z prośbą o zgodę od samego Kamila, a na niej decyduje tylko człowiek. Nic nie naciśnięto. Nie próbuj tego "
    "innym przyciskiem ani innym narzędziem: powiedz osobie jednym zdaniem, co czeka na jej decyzję, i rób to, co od "
    "niej nie zależy."
)
_NAGLOWEK = "Czeka na Twoją zgodę"
_PRZYCISKI = ("Zatwierdź", "Odrzuć", "Popraw", "Zatwierdź i przywróć zgodę")
_IGLA = 48  # tyle liter tytułu wystarczy, a okna programów i tak ucinają dłuższe napisy
_NAJKROCEJ = 5
_ZNACZNIK = re.compile(r"<[^<>]*>")  # wzmianka albo kanał: komunikator pokazuje tam nazwę
_KLIKA_ZA_NAS = re.compile(
    r"system\s+events|\bcliclick\b|CGEventPost|AXUIElementPerformAction|\bpyautogui\b|\bpynput\b|"
    r"\b(?:execute|do)\b[^\n]{0,200}\bjavascript\b",
    re.I,
)


def _litery(t: object) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", str(t or "")).lower() if c.isalnum())


def _oba(t: str) -> tuple[str, str]:
    return _litery(t), _litery(KARTY.get(t) or KAWALKI.get(t) or ZDANIA.get(t) or t)


@dataclass(frozen=True)
class Karta:
    tytuly: tuple[str, ...]  # same litery i cyfry, w obu językach
    przyciski: frozenset[str]
    dlugosc: int  # ile liter może mieć cała karta razem z obwódką komunikatora

    def dla_strony(self) -> dict[str, Any]:
        return {
            "tytuly": list(self.tytuly),
            "znaki": self.znaki(),
            "przyciski": list(self.przyciski),
            "ile": self.dlugosc,
        }

    def znaki(self) -> list[str]:
        return [*_oba(_NAGLOWEK), *self.przyciski]


def _igla(tytul: str) -> str:
    return max((_litery(x) for x in _ZNACZNIK.split(tytul or "")), key=len, default="")[:_IGLA]


def czekajace() -> list[Karta]:
    """Wszystkie karty, które czekają na czyjąś decyzję. Zapisanej karty nie da się odczytać: ta jedna przepada."""
    from openkamil import szkice

    with sesja() as s:
        q = select(Szkic).where(Szkic.stan == szkice.CZEKA, Szkic.utworzono > datetime.now(UTC) - szkice.WAZNOSC)
        widoki = [szkice._widok(x) for x in s.scalars(q)]
    return [k for w in widoki if (k := _karta(w)).tytuly]


def _karta(w: Any) -> Karta:
    druga = w.druga or {}
    igly = {_igla(w.tytul), _igla(str(druga.get("tytul") or ""))}
    napisy = [n for _, n in w.wybory] + [w.odmowa, str(druga.get("odmowa") or "")]
    napisy += [str(x[1]) for x in druga.get("wybory") or () if len(x) > 1]
    znane = {x for n in _PRZYCISKI for x in _oba(n)} | {x for n in napisy if n for x in _oba(n)}
    dlugosc = len(_litery(w.tytul)) + len(_litery(w.podglad)) + 700
    return Karta(tuple(sorted(i for i in igly if len(i) >= _NAJKROCEJ)), frozenset(znane - {""}), dlugosc)


# --- strona w przeglądarce ----------------------------------------------------------------------------------------------
def na_stronie(b: Any, karta: str, **cel: Any) -> None:
    """Błąd, gdy wskazany element strony (numer, punkt albo miejsce kursora) leży na karcie zgody Kamila."""
    if not (karty := czekajace()):
        return
    if b.js(karta, "karta_zgody", karty=[k.dla_strony() for k in karty], **cel):
        raise BladPamieci(NIE_KLIKAM)


# --- okno programu na Macu ----------------------------------------------------------------------------------------------
_POLA = ("TextArea", "TextField", "ComboBox")
_WYSOKOSC, _MARGINES, _SZEROKOSC = 700, 60, 520


def _teksty(wezly: Iterable[Any]) -> Iterator[tuple[Any, str]]:
    for w in wezly:
        if t := _litery(f"{w.nazwa} {w.wartosc}"):
            yield w, t


def _to_przycisk_karty(k: Karta, napis: str) -> bool:
    return any(napis == x or (len(x) >= _NAJKROCEJ and x in napis and len(napis) <= len(x) + 12) for x in k.przyciski)


def _w_polu_karty(tytuly: list[Any], pola: list[Any], ramka: tuple[float, float, float, float]) -> bool:
    x, y = ramka[0] + ramka[2] / 2, ramka[1] + ramka[3] / 2
    for t in tytuly:
        tx, ty, tw, th = t
        dol = min([p[1] for p in pola if p[1] > ty + th], default=ty + th + _WYSOKOSC)
        w_pionie = ty - _MARGINES <= y <= min(dol, ty + th + _WYSOKOSC)
        if w_pionie and tx - _MARGINES <= x <= tx + max(tw, _SZEROKOSC):
            return True
    return False


def w_programie(wezly: Iterable[Any], napis: str, ramka: Any = None, *, karty: list[Karta] | None = None) -> None:
    """Błąd, gdy kliknięcie w oknie programu trafiłoby w kartę zgody Kamila. `napis`: nazwa klikanego elementu, `ramka`:
    jego miejsce na ekranie (x, y, szerokość, wysokość). Element bez nazwy i bez miejsca przy widocznej karcie: też."""
    karty = czekajace() if karty is None else karty
    if not karty:
        return
    wezly = list(wezly)
    teksty = list(_teksty(wezly))
    calosc = "".join(t for _, t in teksty)
    cel = _litery(napis)
    for k in karty:
        if not any(t in calosc for t in k.tytuly) or not any(z in calosc for z in k.znaki()):
            continue
        if not cel and not ramka:
            raise BladPamieci(NIE_KLIKAM)
        if cel and _to_przycisk_karty(k, cel):
            raise BladPamieci(NIE_KLIKAM)
        miejsca = [r for w, t in teksty if any(i in t for i in k.tytuly) and (r := getattr(w, "ramka", None))]
        miejsca = [r for r in miejsca if r[3] <= _WYSOKOSC]  # całe okno też potrafi mieć w nazwie tytuł karty
        pola = [r for w in wezly if w.rola in _POLA and (r := getattr(w, "ramka", None))]
        if ramka and _w_polu_karty(miejsca, pola, ramka):
            raise BladPamieci(NIE_KLIKAM)


def w_poleceniu(polecenie: str) -> None:
    """Polecenie, które samo klika albo pisze w cudzych oknach, ominęłoby sprawdzenie karty. Gdy nic nie czeka na
    decyzję, działa jak zawsze."""
    if _KLIKA_ZA_NAS.search(polecenie) and czekajace():
        raise BladPamieci(
            "teraz ktoś ma kartę do decyzji, więc klikania w oknach nie robi się poleceniem, bo mogłoby trafić w tę kartę. "
            "Nic nie uruchomiono. Zrób to samo narzędziami ekran_* albo przegladarka_*."
        )
