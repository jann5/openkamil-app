"""Godziny stałego zadania z pól narzędzia: lista („9:00, 12:00, 16:00”) albo odstęp w części dnia (od, do, co ile).

To, co model wpisał w polach, jest zapisywane bez zmian. Słowa osoby służą tylko do sprawdzenia, czy nic nie zginęło:
czy w ogóle mówiły o porze i czy jakiś dzień albo godzina nie zostały poza zadaniem."""

from __future__ import annotations

import re
from dataclasses import replace

from openkamil.pamiec import BladDoPoprawki
from openkamil.rutyny import nieuzyte, terminy, wiele_godzin
from openkamil.rutyny import pora as rdzen

DOBA = 24 * 60
_GODZINA = re.compile(r"(\d{1,2})(?:[:.](\d\d))?")
_ROZDZIELA = re.compile(r"[,;]|\b(?:i|oraz|and)\b|\s")
# „co godzinę od 9 do 17” przysłania rytmy z dni („w dni robocze …”), więc przy czytaniu dni to zdejmujemy.
_ODSTEP = re.compile(
    r"\b(?:co|every)\s+(?:(?:\d+|dwie|trzy|cztery|two|three|four)\s+)?(?:godzin\w*|minut\w*|hours?|minutes?)\b"
    r"|\b(?:od|miedzy|from|between)\s+\d{1,2}(?:[:.]\d\d)?\s*(?:am|pm)?\s*(?:-|–|do|a|to|and)\s*"
    r"\d{1,2}(?:[:.]\d\d)?\s*(?:am|pm)?\b"
)
_JEDEN_DZIEN = re.compile(r"\b(?:jutro|pojutrze|dzis|dzisiaj|tomorrow|today|tonight)\b")

POLE_GODZINY = (
    "string",
    False,
    "stałe zadanie o kilku godzinach w ciągu dnia, albo gdy w wiadomości są różne godziny dla różnych spraw: godziny "
    "tego jednego zadania, 24-godzinnie, po przecinku („9:00, 12:00, 16:00” albo jedna „16:30”). Zapisuję dokładnie "
    "to. W kiedy zostają wtedy same dni („codziennie”, „w dni robocze”, „w soboty”, „1. dnia miesiąca”)",
)
POLA_OKNA = {
    "od_godziny": (
        "string",
        False,
        "odstęp w części dnia („co 2 godziny od 8 do 16”): pierwsza godzina, np. „8:00”. Zawsze razem z do_godziny i "
        "co_ile_minut. Może przechodzić przez północ (od 22:00 do 6:00)",
    ),
    "do_godziny": ("string", False, "odstęp w części dnia: ostatnia godzina, np. „16:00” (włącznie)"),
    "co_ile_minut": ("integer", False, "odstęp w części dnia: co ile minut, np. 60 albo 120"),
}
POLA = {"godziny": POLE_GODZINY, **POLA_OKNA}
_NAZWY = ("godziny", "od_godziny", "do_godziny", "co_ile_minut")
_ZAPIS = (
    "{pole}: nic nie zapisano. Podaj godziny 24-godzinnie jako „G:MM”, po przecinku, np. „9:00, 16:00” (4 po południu to "
    "16:00)"
)


def podane(a: dict) -> bool:
    return any(a.get(k) not in (None, "", []) for k in _NAZWY)


def lista(wartosc, pole: str = "godziny") -> set[tuple[int, int]]:
    czesci = [str(x) for x in wartosc] if isinstance(wartosc, list | tuple) else _ROZDZIELA.split(str(wartosc or ""))
    wynik = set()
    for x in (c.strip().rstrip(".") for c in czesci):
        if not x:
            continue
        m = _GODZINA.fullmatch(x)
        h, mi = (int(m[1]), int(m[2] or 0)) if m else (-1, -1)
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            raise BladDoPoprawki(_ZAPIS.format(pole=pole))
        wynik.add((h, mi))
    return wynik


def _jedna(a: dict, pole: str) -> tuple[int, int]:
    if len(g := lista(a.get(pole), pole)) != 1:
        raise BladDoPoprawki(f"{pole}: nic nie zapisano. Podaj jedną godzinę, np. „8:00”")
    return g.pop()


def okno(a: dict) -> tuple[tuple[int, int], tuple[int, int]] | None:
    return (_jedna(a, "od_godziny"), _jedna(a, "do_godziny")) if a.get("od_godziny") else None


def z_pol(a: dict) -> set[tuple[int, int]]:
    """Godziny z pól `godziny` i z okna (od, do, co ile), razem."""
    wynik = lista(a.get("godziny"))
    if any(a.get(k) not in (None, "") for k in _NAZWY[1:]):
        if any(a.get(k) in (None, "") for k in _NAZWY[1:]):
            raise BladDoPoprawki(
                "nic nie zapisano: od_godziny, do_godziny i co_ile_minut idą zawsze razem. Odstęp przez całą dobę wpisz "
                "w kiedy („co 2 godziny”) bez tych pól"
            )
        (od_h, od_m), (do_h, do_m) = okno(a)
        try:
            krok = int(a["co_ile_minut"])
        except (TypeError, ValueError):
            krok = 0
        if not rdzen.NAJKROCEJ_MIN <= krok < DOBA:
            raise BladDoPoprawki(f"co_ile_minut: nic nie zapisano. Najczęściej co {rdzen.NAJKROCEJ_MIN} minut")
        od, do = od_h * 60 + od_m, do_h * 60 + do_m
        if od == do:
            raise BladDoPoprawki("nic nie zapisano: od_godziny i do_godziny są takie same")
        wynik |= {divmod((od + i) % DOBA, 60) for i in range(0, (do - od) % DOBA + 1, krok)}
    if not wynik:
        raise BladDoPoprawki(_ZAPIS.format(pole="godziny"))
    return wynik


def ustaw(baza: rdzen.Pora, godziny: set[tuple[int, int]]) -> rdzen.Pora:
    try:
        return baza.z_godzinami(godziny)
    except ValueError as e:
        raise BladDoPoprawki(f"nic nie zapisano: {e} (godziny są zbyt blisko siebie)") from e


def rytm_dni(tekst: str) -> rdzen.Pora | None:
    """Same dni z tych słów (pora 9:00 to zaślepka) albo None, gdy o dniach nie mówią."""
    t = nieuzyte._przygotuj(tekst)
    if not t.strip():
        return None
    bez = " ".join(_ODSTEP.sub(" ", t).split())
    poza = rdzen.wykluczone_dni(tekst)
    pora = rdzen.rozpoznaj(bez)
    if pora is not None and pora.rodzaj in (rdzen.TYGODNIOWO, rdzen.MIESIECZNIE, rdzen.DNI_ROBOCZE):
        return pora
    if wiele_godzin._ROBOCZE.search(t):
        return rdzen.Pora(rdzen.DNI_ROBOCZE)
    if dni := nieuzyte.dni_o_porze(tekst) - poza:
        return rdzen.z_dni(dni, (9, 0))
    if poza:
        return rdzen.z_dni(set(range(7)) - poza, (9, 0))
    if wiele_godzin._CO_DZIEN.search(t):
        return rdzen.Pora(rdzen.CODZIENNIE)
    return None


def mowi_o_porze(teksty: list[str]) -> bool:
    return any(
        rdzen.mowi_o_porze(t)
        or rdzen.rozpoznaj(t) is not None
        or terminy.godziny(t)
        or wiele_godzin.godziny(t)
        or wiele_godzin.odstep_w_oknie(t)
        for t in teksty
    )


def na_jeden_dzien(teksty: list[str], kiedy: str) -> bool:
    """„Jutro co godzinę od 9 do 12” to nie zadanie na zawsze: bez dni tygodnia i rytmu potrzebny jest koniec."""
    if rytm_dni(kiedy) is not None or any(rytm_dni(t) is not None for t in teksty):
        return False
    t = " ".join(nieuzyte._przygotuj(x) for x in teksty)
    return bool(_JEDEN_DZIEN.search(t)) and not terminy._CYKL.search(_ODSTEP.sub(" ", t))


def nowa(kiedy: str, teksty: list[str], a: dict) -> rdzen.Pora:
    """Pora nowego zadania: godziny z pól, dni z `kiedy`, a gdy ich tam nie ma, ze słów osoby (nowsze wygrywają)."""
    baza = rytm_dni(kiedy) or next((x for t in reversed(teksty) if (x := rytm_dni(t)) is not None), None)
    if baza is None:
        baza = rdzen.Pora(rdzen.CODZIENNIE)
    return ustaw(replace(baza, od="", do="", razy=0), z_pol(a))


def poza_zadaniem(teksty: list[str], pora: rdzen.Pora, tresc: str, a: dict) -> str:
    """Dni i godziny ze słów o porze, których zadanie nie ma, słowami; "" gdy nic nie zginęło."""
    dni, godziny = nieuzyte.sprawdz(teksty, pora, tresc) or ((), ())
    if granice := okno(a):
        # Przy oknie jedna godzina obok niego („a o 16:30 podsumowanie”) to już druga sprawa.
        slyszane = next((g for t in reversed(teksty) if (g := nieuzyte._godziny(t))), set())
        obok = slyszane - set(pora.pory_dnia) - set(granice) - nieuzyte._godziny(tresc)
        godziny = tuple(dict.fromkeys([*(g for g in godziny if g not in _napisy(granice)), *_napisy(sorted(obok))]))
    return nieuzyte.slowami((dni, godziny)) if dni or godziny else ""


def _napisy(godziny) -> list[str]:
    return [f"{h}:{m:02d}" for h, m in godziny]


def zmieniona(baza: rdzen.Pora, kiedy: str, a: dict) -> rdzen.Pora:
    """Nowa pora istniejącego zadania: pola godzin zastępują komplet, `dodaj_godziny` i `usun_godziny` go poprawiają.
    Dni zostają, chyba że `kiedy` mówi o innych."""
    dni = rytm_dni(kiedy)
    cel = baza
    if dni is not None:
        cel = replace(dni, od=baza.od, do=baza.do, razy=baza.razy)
    elif baza.rodzaj == rdzen.CO_MINUT:
        cel = rdzen.Pora(rdzen.CODZIENNIE, od=baza.od, do=baza.do, razy=baza.razy)
    obecne = set() if baza.rodzaj == rdzen.CO_MINUT else set(baza.pory_dnia)
    godziny = z_pol(a) if podane(a) else obecne
    godziny = godziny | lista(a.get("dodaj_godziny"), "dodaj_godziny")
    usun = lista(a.get("usun_godziny"), "usun_godziny")
    if brak := usun - godziny:
        raise BladDoPoprawki(
            f"usun_godziny: nic nie zapisano. Zadanie nie ma godziny {_slowami(brak)} (stoi: {baza.opis()})"
        )
    if not (godziny := godziny - usun):
        raise BladDoPoprawki("nic nie zapisano: zadanie zostałoby bez godziny. Gdy ma zniknąć, użyj akcji usun")
    return ustaw(cel, godziny)


def _slowami(godziny: set[tuple[int, int]]) -> str:
    return ", ".join(f"{h}:{m:02d}" for h, m in sorted(godziny))


def zmiana_podana(a: dict) -> bool:
    return podane(a) or any(a.get(k) not in (None, "", []) for k in ("dodaj_godziny", "usun_godziny"))


POLA_ZMIANY = {
    "godziny": (
        "string",
        False,
        "zmien: nowy komplet godzin zadania, 24-godzinnie, po przecinku („9:00, 16:00”); zastępuje dotychczasowe",
    ),
    "dodaj_godziny": ("string", False, "zmien: godziny dokładane do obecnych („też o 15” to „15:00”)"),
    "usun_godziny": ("string", False, "zmien: godziny, których ma już nie być; przeniesienie to usun i dodaj"),
    **{k: (t, w, f"zmien: {o}") for k, (t, w, o) in POLA_OKNA.items()},
}


# Okno godzin w słowach osoby („od 9:00 do 13:00”, „między 8 a 12”), nie zakres dat ani kwot.
_OKNO = re.compile(
    r"\b(?:od|miedzy|from|between)\s+(?:godz\w*\.?\s+)?\d{1,2}(?:[:.]\d\d)?\s*(?:am|pm)?\s*(?:-|–|do|a|to|and)\s*"
    r"\d{1,2}(?:[:.]\d\d)?(?![\d:])(?!\.\d)"
    r"(?!\s*(?:sty|lut|mar|kwi|maj|cze|lip|sie|wrz|paz|lis|gru|jan|feb|apr|may|jun|jul|aug|sep|oct|nov|dec|zl|%))"
)


def okno_w_slowach(tekst: str) -> str:
    m = _OKNO.search(nieuzyte._przygotuj(tekst))
    return m.group(0) if m else ""


# --- tekst pory z okna aplikacji ---------------------------------------------------------------------------------------

_CZAS = r"\d{1,2}(?:[:.]\d\d)?"
_LISTA = re.compile(
    rf"\b(?:o|at)\s+(?P<lista>{_CZAS}(?:\s*(?:,|\bi\b|\boraz\b|\band\b)\s*(?:(?:o|at)\s+)?{_CZAS})+)(?![\d:.]\d)"
)
_OD_DO = re.compile(
    rf"\b(?:co|every)\s+(?:(?P<n>\d+)\s+)?(?P<j>godzin\w*|hours?|minut\w*|minutes?)\s+(?:od|from)\s+(?P<od>{_CZAS})\s+"
    rf"(?:do|to)\s+(?P<do>{_CZAS})(?![\d:]|\.\d)"
)


def z_opisu(tekst: str) -> rdzen.Pora | None:
    """Pora o kilku godzinach tak, jak pokazuje ją okno („codziennie o 9:00, 12:00 i 16:00”, „… co 2 godziny od 8:00 do
    16:00”), żeby człowiek mógł ją tam poprawić. None, gdy to inny zapis."""
    t = " ".join(nieuzyte._przygotuj(tekst).split())
    if m := _OD_DO.search(t):
        ile = int(m["n"] or 1) * (60 if m["j"].startswith(("godzin", "hour")) else 1)
        a = {"od_godziny": m["od"], "do_godziny": m["do"], "co_ile_minut": ile}
    elif m := _LISTA.search(t):
        a = {"godziny": re.sub(r"\b(?:o|at)\b", " ", m["lista"])}
    else:
        return None
    reszta = f"{t[: m.start()]} o 9:00 {t[m.end() :]}".strip()
    dni = rytm_dni(reszta)
    if dni is None and (_JEDEN_DZIEN.search(reszta) or rdzen.rozpoznaj(reszta) is None):
        return None
    try:
        return ustaw(dni or rdzen.Pora(rdzen.CODZIENNIE), z_pol(a))
    except BladDoPoprawki:
        return None
