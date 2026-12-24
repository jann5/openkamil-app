"""Rodzaje danych osób w treści: zarobki, numery dokumentów i kont, zdrowie. Jedno miejsce dla zgód i kart.

Zgoda na zadanie z nazwiskami i premiami nie jest zgodą na PESEL. Dlatego zgoda pamięta rodzaje, na które osoba się
zgodziła (`dane:zarobki` w `ZgodaStala.klasy`), a gdy dojdzie nowy, Kamil pyta raz i mówi, co się zmieniło. Same imiona i
nazwiska widać w opisie zgody, ale nigdy o nie osobno nie pytamy.

Rodzaj w treści opisuje model (`opis_tresci`), a kod dokłada to, co sam pozna na pewno. Na co osoba się zgodziła,
sprawdza kod: w jej słowach i w odpowiedziach na pytania z karty."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from typing import Any

from openkamil import wlasne_slowa
from openkamil.jezyk_okna import dwa, polacz

KLASA = "dane_osobowe"  # klasa treści dla wszystkich rodzajów razem
ZNACZNIK = "dane:"
NAZWISKA, ZAROBKI, DOKUMENT, KONTO, ZDROWIE, INNE = "nazwiska", "zarobki", "dokument", "konto", "zdrowie", "inne"
RODZAJE = (NAZWISKA, ZAROBKI, DOKUMENT, KONTO, ZDROWIE)
WSZYSTKIE = frozenset({*RODZAJE, INNE})
W_TRESCI = {f"dane_{r}": r for r in RODZAJE if r != NAZWISKA}  # tak nazywa je model w polu w_tresci

NAZWY = {
    NAZWISKA: "imiona i nazwiska",
    ZAROBKI: "zarobki i premie",
    DOKUMENT: "numery PESEL albo dokumentów",
    KONTO: "numery kont osób",
    ZDROWIE: "dane o zdrowiu",
    INNE: "dane osobowe",
}


def nazwy(rodzaje: Collection[str]) -> str:
    return polacz(*(dwa(NAZWY[r]) for r in NAZWY if r in rodzaje), sep=", ")


# --- co jest w treści -------------------------------------------------------------------------------------------------
_WAGI = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
_JEDENASCIE = re.compile(r"(?<!\d)\d{11}(?!\d)")
_NAZWANY = re.compile(
    r"\bpesel|\bssn\b|\b(?:social\s+security|national\s+insurance|passport|identity\s+card|id\s+card)\b|\bpaszport|"
    r"\bdow(?:ód|od)\w*",
    re.I,
)
_NUMER = re.compile(r"(?<!\d)\d{11}(?!\d)|\b[A-Z]{2,3}\s?\d{6,7}\b|(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])")


def _pesel(n: str) -> bool:
    miesiac, dzien = int(n[2:4]) % 20, int(n[4:6])
    suma = sum(w * int(c) for w, c in zip(_WAGI, n[:10], strict=True))
    return 1 <= miesiac <= 12 and 1 <= dzien <= 31 and (10 - suma % 10) % 10 == int(n[10])


def na_pewno(tekst: str) -> frozenset[str]:
    """Numer dokumentu, którego nie da się pomylić z telefonem ani numerem zamówienia."""
    t = str(tekst or "")
    jest = (_NAZWANY.search(t) and _NUMER.search(t)) or any(_pesel(n) for n in _JEDENASCIE.findall(t))
    return frozenset({DOKUMENT}) if jest else frozenset()


def z_opisu(opisane: Collection[str] | None) -> frozenset[str]:
    """Rodzaje, które nazwał model. Dawny opis „dane_osobowe” nie mówi, jakie to dane."""
    znane = frozenset(W_TRESCI[x] for x in opisane or () if x in W_TRESCI)
    return znane or (frozenset({INNE}) if KLASA in (opisane or ()) else frozenset())


def w_tresci(opisane: Collection[str] | None, tekst: str) -> frozenset[str]:
    return z_opisu(opisane) | na_pewno(tekst)


# --- na co jest zgoda -------------------------------------------------------------------------------------------------
def zgodzone(klasy: Collection[str]) -> frozenset[str]:
    """Rodzaje zapisane w zgodzie. Dawna zgoda na „dane osobowe” bez rodzajów obejmuje każdy."""
    znane = frozenset(k.removeprefix(ZNACZNIK) for k in klasy if k.startswith(ZNACZNIK))
    return znane or (WSZYSTKIE if KLASA in klasy else frozenset())


def do_zapisu(rodzaje: Collection[str]) -> list[str]:
    return sorted(f"{ZNACZNIK}{r}" for r in rodzaje if r in WSZYSTKIE)


def klasy_zgody(rodzaje: Collection[str]) -> list[str]:
    """To samo z klasą „dane osobowe”, na którą patrzy `zgody.ocen`. Same nazwiska nią nie są."""
    return [*do_zapisu(rodzaje), *([KLASA] if set(rodzaje) - {NAZWISKA} else [])]


_SLOWA = {
    NAZWISKA: r"nazwisk\w*|imion\w*|imi(?:ę|e|enia|eniem)|names?|surnames?",
    ZAROBKI: r"premi(?:a|e|i|ę|ą|om|ami|ach)|pensj\w*|wynagrodze\w*|zarob\w*|wypłat\w*|wyplat\w*|prowizj\w*|bonus\w*|salar(?:y|ies)|"
    r"payroll|wages?|earnings|commissions?|pay",
    DOKUMENT: r"pesel\w*|paszport\w*|dow(?:od|ód)\w*\s+osobist\w*|(?:numer\w*|nr)\s+dowod\w*|passports?|ssns?|id\s+cards?|"
    r"id\s+numbers?|social\s+security|national\s+insurance",
    KONTO: r"(?:numer\w*|nr)\s+(?:\w+\s+)?(?:kont\w*|rachunk\w*)|kont\w*\s+bankow\w*|rachunk\w*\s+bankow\w*|ibany?|"
    r"(?:bank\s+)?account\s+numbers?|bank\s+(?:accounts?|details)",
    ZDROWIE: r"(?:dan\w*|stan\w*|informacj\w*)\s+(?:o\s+)?zdrowi\w*|chorob\w*|zwolnie\w*\s+lekarsk\w*|l4|diagnoz\w*|"
    r"health\s+(?:data|info\w*|records?|status|issues?)|medical|sick\s+(?:leaves?|days?|notes?)|illness\w*",
}
_WZORY = {r: re.compile(rf"(?<!\w)(?:{w})(?!\w)", re.I) for r, w in _SLOWA.items()}
_KWOTY = re.compile(r"\b(?:kwot\w*|amounts?|figures)\b", re.I)  # przy pytaniu o premie „kwoty” to premie
_NIE_O_TYM = re.compile(  # „bez pytania”, „nie tylko nazwiska”: przeczenie, które nie dotyczy danych
    r"\bbez\s+(?:pyta\w+|mojej\s+\w+|potwierdz\w+|zatwierdz\w+)|\bnie\s+(?:tylko|pytaj\w*|musisz(?:\s+\w+)?|trzeba(?:\s+\w+)?)|"
    r"\bwithout\s+(?:asking|checking|my\s+\w+|confirm\w*|approval)|\bnot\s+only\b|\bno\s+need\s+to\s+\w+|"
    r"\b(?:don.?t|do\s+not|never)\s+(?:(?:have|need)\s+to\s+)?ask\b|\bstop\s+asking\b",
    re.I,
)
_ZDANIE = re.compile(r"(?<=[.!?])\s+|[;\n]|\b(?:ale|lecz|natomiast|but|however)\b", re.I)
_BEZ = re.compile(
    r"\b(?:bez|oprócz|oprocz|poza|pomiń|pomin|pomijaj|ukryj|ukrywaj|usuń|usun|without|except|excluding|omit|skip|hide|"
    r"remove|leave\s+out)\b",
    re.I,
)
_NIE = re.compile(r"\b(?:nie|nigdy|żadn\w*|zadn\w*|not?|never|don.?t|doesn.?t)\b", re.I)
_PYTA = re.compile(r"^\s*(?:czy|ile|jaki\w*|gdzie|is|are|does|do\s+(?:we|they)|what|which|how)\b.*\?\s*$", re.I | re.S)
_TAK = re.compile(
    r"^\W*(?:tak|yes|yeah|yep|sure|ok(?:ay)?|jasne|pewnie|zgoda|dobrze|go\s+ahead)\b|"
    r"\b(?:pełn\w*|pelna|całą|cała|całość|cały|wszystk\w*|full|whole|all|everything|entire)\b",
    re.I,
)
_TYLKO = re.compile(r"\b(?:tylko|wyłącznie|jedynie|samo|sam[ae]|only|just)\b", re.I)


def _mowa(rodzaj: str, tekst: str, tez: re.Pattern[str] | None = None) -> bool | None:
    """Czy tekst każe pokazywać takie dane (True), zabrania (False) albo o nich nie mówi (None). Raz tak, raz nie: False."""
    zdania: list[bool] = []
    for z in _ZDANIE.split(_NIE_O_TYM.sub(" ", tekst)):
        if _PYTA.match(z):
            continue
        for m in (x for w in (_WZORY[rodzaj], tez) if w is not None for x in w.finditer(z)):
            przed = z[: m.start()]
            czesc = z[przed.rfind(",") + 1 :].split(",", 1)[0]  # „nie” dotyczy swojej części, a „bez” całego wyliczenia
            bez = list(_BEZ.finditer(przed))
            zdania.append(not (_NIE.search(czesc) or (bez and not _TYLKO.search(przed, bez[-1].end()))))
    return all(zdania) if zdania else None


def _z_odpowiedzi(rodzaj: str, pytanie: str, odpowiedz: str) -> bool | None:
    o_tym = bool(_WZORY[rodzaj].search(pytanie))
    if (wprost := _mowa(rodzaj, odpowiedz, _KWOTY if rodzaj == ZAROBKI and o_tym else None)) is not None:
        return wprost
    if not o_tym:
        return None
    o = _NIE_O_TYM.sub(" ", odpowiedz)
    if _NIE.search(o) or _BEZ.search(o):
        return False
    return True if _TAK.search(o) and not _TYLKO.search(o) else None


def stanowisko(slowa: Iterable[str], pary: Iterable[tuple[str, str]] = ()) -> dict[str, bool]:
    """Na które rodzaje danych osoba się zgodziła (True), a które wykluczyła (False); o innych nie mówiła. `slowa`: jej
    wiadomości od najnowszej, `pary`: pytania z karty z jej odpowiedzią, po kolei. Rozstrzyga ostatnia wzmianka."""
    slowa, pary = list(slowa), list(pary)
    wynik = {}
    for r in RODZAJE:
        zdania = [*(_z_odpowiedzi(r, p, o) for p, o in reversed(pary)), *(_mowa(r, t) for t in slowa)]
        if (x := next((x for x in zdania if x is not None), None)) is not None:
            wynik[r] = x
    return wynik


def osoby(p: Any) -> dict[str, bool]:
    """`stanowisko` osoby, która zleca to zadanie (`narzedzia.Praca`): z jej wiadomości i kliknięć na kartach z
    pytaniami. Bez jej słów (stałe zadanie, zleca ktoś inny) nic z tego nie wynika."""
    from openkamil import pytania
    from openkamil.narzedzia import _slowa_do_pamieci

    moje = [wlasne_slowa.wlasne(t) for t in _slowa_do_pamieci(p)]
    return stanowisko(moje, pytania.wszystkie_pary(p.zadanie)) if moje else {}
