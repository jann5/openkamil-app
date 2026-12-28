"""Czy w słowach o porze jest dzień albo godzina, których nie ma w odczytanej porze.

`pora.py` czyta porę wzorami, więc potrafi wziąć tylko część („w środy o 10 i w piątki o 12”: oba dni o 10). Tu szukamy,
co zostało, żeby nic nie zapisało się po cichu. Liczy się tylko dzień powiedziany jak pora: po „co” i „każdy”, „w piątki”,
przy godzinie, z „też” albo dopięty spójnikiem do takiego dnia. Dni z treści zadania („zapytaj o plany na czwartek”) nie."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from datetime import UTC, datetime

from openkamil.rutyny import dwa_rytmy, koniec, terminy
from openkamil.rutyny import pora as rdzen

_EN = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DZIEN = re.compile(
    r"\b(?:"
    + "|".join(rf"(?P<d{i}>{r}|{_EN[i]}s?\b(?!'))" for i, r in enumerate(rdzen._DNI_ODMIANY))
    + r"|(?P<wolne>weekend(?:y|ow|ach|s)?))\b"
)
_MNOGIE = rdzen._MNOGIE | {"weekendy"}

# „od środy”, „do piątku”, „z soboty”: start, koniec, źródło albo zakres, nie dzień do dołożenia.
_NIE_PORA = re.compile(
    r"\b(?:od|do|z|ze|za|from|until|till|since|starting(?:\s+on)?|zaczynajac|poczawszy)\s+"
    r"(?:(?:przyszl\w+|nastepn\w+|najblizsz\w+|kolejn\w+|tej|tego|next|this|the)\s+)?(?:(?:w|we|od)\s+)?$"
)
# Samo „co w piątek” to zwykle pytanie z treści („sprawdź, co w piątek sprzedano”), więc „w” tylko po „co tydzień”.
_STALE_PRZED = re.compile(
    r"\b(?:(?:co|kazd\w+|every|each)\s+(?:(?:drug\w+|other|single)\s+)?|co\s+(?:drug\w+\s+)?tydzien\s+(?:we?\s+)?)$"
)
_PRZYIMEK = re.compile(r"(?:^|\b(?:w|we|on)\s+)\s*$")
_GODZINA = r"(?:(?:o|at)\s+(?:godz\w*\.?\s+)?\d{1,2}(?:[:.]\d\d)?(?:\s*[ap]\.?m\b\.?)?|rano|wieczorem)"
_GODZINA_PO = re.compile(rf"\s*(?:[,–—-]\s*)?(?:{_GODZINA}|\d{{1,2}}:\d\d)")
_GODZINA_PRZED = re.compile(rf"(?<!\w){_GODZINA}\s*,?\s*(?:(?:w|we|on)\s+)?$")
_TEZ_PO = re.compile(r"\s*,?\s*(?:tez|takze|rowniez|too|also|as\s+well)\b")
_TEZ_PRZED = re.compile(r"\b(?:w|we|on|i|and)\s+$")
# Między dwoma dniami jednego wyliczenia: ewentualnie godzina pierwszego, potem spójnik albo sam przecinek.
_SPOJNIK = re.compile(
    rf"(?:\s+{_GODZINA})?(?:\s*,?\s*(?:i|oraz|and|plus|a\s+takze|&)\s+|(?P<przecinek>\s*,\s*))(?:(?:w|we|on)\s+)?"
)
_PO_PRZECINKU = re.compile(rf"\s*(?:$|[,.;!?]|(?:i|oraz|and)\b|{_GODZINA})")

# Słowa o powtarzaniu: treść zadania, która je ma, może być po prostu całą wiadomością, więc niczego nie tłumaczy.
_POWTARZANIE = re.compile(
    r"\b(?:kazd\w+|every|each|tez|takze|rowniez|too|also)\b"
    r"|\bco\s+(?:drug\w+\s+)?(?:tydzien|dzien|miesiac|godzin\w*|rano|wieczor\w*|weekend\w*|"
    + "|".join(rdzen._DNI_ODMIANY)
    + r")\b"
)
_GODZINA_W_TRESCI = re.compile(r"\b(?:o|at)\s+\d|\d:\d\d")
# Godziny, z których osoba rezygnuje, i zakresy („od 8 do 16”) to nie druga pora.
_NIE_GODZINY = re.compile(
    r"\b(?:od|do|z|ze|miedzy|from|between)\s+(?:godz\w*\.?\s+)?\d{1,2}(?:[:.]\d\d)?"
    r"(?:\s*(?:-|–|do|a|to|and)\s*\d{1,2}(?:[:.]\d\d)?)?"
)


def _przygotuj(tekst: str) -> str:
    tekst = rdzen._bez_zostawianych(unicodedata.normalize("NFC", koniec.usun(tekst)))
    return " ".join(rdzen._bez_ogonkow(rdzen._rozwin_skroty(tekst)).replace("’", "'").split())


def _numery(m: re.Match) -> tuple[int, ...]:
    return (5, 6) if m["wolne"] else tuple(i for i in range(7) if m[f"d{i}"])


def _przy_porze(t: str, m: re.Match) -> bool:
    przed, slowo = t[: m.start()], m.group(0)
    if _STALE_PRZED.search(przed):
        return True
    if slowo in _MNOGIE and re.search(r"\bwe?\s+$", przed):
        return True
    przyimek = _PRZYIMEK.search(przed) is not None
    if slowo.endswith(("days", "weekends")) and przyimek:
        return True
    if (przyimek or _GODZINA_PRZED.search(przed)) and (_GODZINA_PO.match(t, m.end()) or _GODZINA_PRZED.search(przed)):
        return True
    return bool(_TEZ_PO.match(t, m.end()) and _TEZ_PRZED.search(przed))


def dni_o_porze(tekst: str) -> set[int]:
    """Dni tygodnia, które w tych słowach należą do pory."""
    t = _przygotuj(tekst)
    pominiete = [
        m.span()
        for wzor in (rdzen._STARE, rdzen._OPROCZ, *rdzen._BEZ_DNI, rdzen._USUN, dwa_rytmy._CYTAT)
        for m in wzor.finditer(t)
    ]
    dni = [
        m
        for m in _DZIEN.finditer(t)
        if not (
            any(a <= m.start() < b for a, b in pominiete)
            or _NIE_PORA.search(t[: m.start()])
            or dwa_rytmy._ODRZUCONE.search(t[: m.start()])
        )
    ]
    pewne = {i for i, m in enumerate(dni) if _przy_porze(t, m)}
    ile = -1
    while ile != len(pewne):  # „w poniedziałek, środę i piątek o 8”: pewny jest tylko ostatni, reszta przez spójniki
        ile = len(pewne)
        for i in range(len(dni) - 1):
            lacznik = _SPOJNIK.fullmatch(t, dni[i].end(), dni[i + 1].start())
            if not lacznik or (i in pewne) == (i + 1 in pewne):
                continue
            if lacznik["przecinek"] and i in pewne and not _PO_PRZECINKU.match(t, dni[i + 1].end()):
                continue  # „co poniedziałek, w środę jest zajęta”
            pewne |= {i, i + 1}
    return {d for i in pewne for d in _numery(dni[i])}


def _godziny(tekst: str) -> set[tuple[int, int]]:
    t = _NIE_GODZINY.sub(" ", rdzen._STARE.sub(" ", _przygotuj(tekst)))
    znalezione = terminy.znajdz(t, datetime.now(UTC), rdzen.strefa_komputera())
    # `x.pora` bywa pusta („w piątki o 12” to nie jeden termin), więc godzinę czytamy z samych słów.
    wynik = {g for x in znalezione if x.godz and (g := rdzen.godzina_ze_slow(t[slice(*x.godz)])) is not None}
    from openkamil.rutyny import wiele_godzin  # tu, bo wiele_godzin korzysta z tego modułu

    return wynik | wiele_godzin.godziny(tekst)  # „o 8, 12 i 16”, „rano i po południu”: godziny bez własnego „o”


def sprawdz(teksty: Iterable[str], pora: rdzen.Pora, tresc: str = "") -> tuple[tuple[int, ...], tuple[str, ...]] | None:
    """(dni, godziny) ze słów o porze, których w `pora` nie ma, albo None. `tresc`: opis zadania od modelu; dzień albo
    godzina, które tam stoją bez słów o powtarzaniu, to treść. Godziny liczą się dopiero, gdy słowa mają dwie różne."""
    if pora.rodzaj in (rdzen.JEDNORAZOWO, rdzen.CO_MINUT):
        return None
    teksty = [x for x in teksty if x]  # od najstarszego
    dni = set().union(*(dni_o_porze(x) for x in teksty)) - rdzen.dni_pory(pora)
    dni -= set().union(*(rdzen.wykluczone_dni(x) for x in teksty))  # „don't send on Saturdays”: tego ma nie być
    godziny = next((g for x in reversed(teksty) if (g := _godziny(x))), set())  # nowsza godzina zastępuje starą
    if len(godziny) < 2:
        godziny = set()
    # „o 9 … wieczorem” czytane osobno daje 9, a w porze jest 21.
    wieczorem = any("wiecz" in rdzen._bez_ogonkow(x) for x in teksty)
    godziny = {
        (h, m) for h, m in godziny if (h, m) not in pora.pory_dnia and not (wieczorem and h + 12 == pora.godzina)
    }
    opis = _przygotuj(tresc)
    if opis and not _POWTARZANIE.search(opis):
        godziny -= _godziny(tresc)
        if not _GODZINA_W_TRESCI.search(opis):
            dni -= {d for m in _DZIEN.finditer(opis) for d in _numery(m)}
    if not dni and not godziny:
        return None
    return tuple(sorted(dni)), tuple(f"{h}:{m:02d}" for h, m in sorted(godziny))


_DNI = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")


def slowami(brak: tuple[tuple[int, ...], tuple[str, ...]]) -> str:
    dni, godziny = brak
    return ", ".join([*(_DNI[d] for d in dni), *(f"godzina {g}" for g in godziny)])


def odmowa(kiedy: str, pora: rdzen.Pora, osobne: str) -> str | None:
    """Odpowiedź narzędzia, gdy z pola `kiedy` coś by przepadło. `osobne`: co założyć dwa razy przy dwóch godzinach."""
    if (brak := sprawdz((kiedy,), pora)) is None:
        return None
    return (
        f"kiedy: nic nie zapisano. Odczytałem porę: {pora.opis()}. Nie użyłem: {slowami(brak)}. Podaj wszystkie dni "
        f"i jedną godzinę, np. „w środy i czwartki o 10”; przy różnych godzinach załóż {osobne}"
    )
