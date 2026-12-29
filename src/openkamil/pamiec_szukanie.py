"""Szukanie w pamięci firmy bez zewnętrznych usług: rdzenie słów z wagą rzadkości (BM25), słowa bliskoznaczne
z języka firm („rachunek” znajdzie „fakturę”), literówki („fatkura”), encje z aliasami i rodzaj pytania („kiedy”,
„ile”, „kto”, „jaki mail”). Ten sam ranking wybiera fakty do kontekstu zlecenia, gdy pamięć nie mieści się w bloku.

Embeddingi nie są potrzebne do działania. Gdy kiedyś dojdą (lokalnie albo przez konto AI osoby), dołożą się jako
jeszcze jeden składnik oceny w `_ocen`.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache

from openkamil import pamiec, pamiec_o_pytaniu, pamiec_tekst, przypiete
from openkamil.pamiec import AKTUALNY, ZASTAPIONY, Gdzie, WidokFaktu

K1, B = 1.2, 0.75
WAGA_BLISKOZNACZNEGO = 0.6
WAGA_LITEROWKI = 0.5
PROG_LITEROWKI = 0.55  # podobieństwo trójek znaków
BONUS_ENCJI = 2.0
BONUS_RODZAJU_PYTANIA = 1.0
BONUS_FRAZY = 0.5

# Słowa bliskoznaczne w języku małej firmy. Grupy, nie pary: każde słowo grupy znajduje pozostałe.
_GRUPY = [
    "faktura rachunek fv paragon",
    "płatność zapłata przelew płacić zapłacić należność",
    "klient kontrahent odbiorca zleceniodawca",
    "dostawca hurtownia sprzedawca",
    "mail email e-mail poczta",
    "telefon komórka numer tel",
    "spotkanie zebranie call rozmowa wideorozmowa",
    "termin deadline",
    "umowa kontrakt porozumienie",
    "oferta wycena kosztorys",
    "cena stawka koszt kwota cennik",
    "szef prezes właściciel dyrektor kierownik",
    "urlop wolne nieobecność",
    "zamówienie zlecenie",
    "strona witryna www serwis",
    "siedziba ulica adres",
    "nip regon",
    "konto iban",
    "dostawa wysyłka kurier przesyłka",
    "reklamacja zwrot skarga",
    "pracownik współpracownik",
    "projekt zadanie",
    "raport sprawozdanie zestawienie podsumowanie",
]


def _rdzen_slowa(w: str) -> str:
    r = pamiec_tekst.rdzenie(w, ze_stop=True)
    return r[0] if len(r) == 1 else " ".join(r)


_BLISKOZNACZNE: dict[str, frozenset[str]] = {}
for _g in _GRUPY:
    _rdz = frozenset(_rdzen_slowa(w) for w in _g.split())
    for _r in _rdz:
        _BLISKOZNACZNE[_r] = _BLISKOZNACZNE.get(_r, frozenset()) | (_rdz - {_r})

# Rodzaj pytania: czego szukać w treści faktu.
_PYTANIA: list[tuple[re.Pattern[str], re.Pattern[str] | None, str]] = [
    (re.compile(r"\b(?:kiedy|do kiedy|termin\w*|deadline|data|dat[aęy])\b", re.I), re.compile(r"\d"), "ustalenie"),
    (re.compile(r"\b(?:ile|kwot\w*|cen[aęy]|koszt\w*|stawk\w*)\b", re.I), re.compile(r"\d"), ""),
    (re.compile(r"\b(?:mail\w*|e-mail\w*|email\w*|adres\w* e-?mail)\b", re.I), re.compile(r"\S+@\S+\.\w+"), ""),
    (re.compile(r"\b(?:telefon\w*|numer\w* tel\w*|komórk\w*)\b", re.I), re.compile(r"(?:\d[\s-]?){7,}"), ""),
    (re.compile(r"\b(?:kto|komu|kogo|kim)\b", re.I), None, "ustalenie"),
]


@dataclass(frozen=True)
class Trafienie:
    fakt: WidokFaktu
    ocena: float


def _tekst_faktu(f: WidokFaktu) -> str:
    return " ".join([f.tekst, f.temat or "", f.kto_obiecal or "", *f.encje])


@lru_cache(maxsize=20000)
def _trojki(r: str) -> frozenset[str]:
    return pamiec_tekst.trojki(r)


def _rozwin(rdz: Iterable[str], slownik: set[str]) -> dict[str, float]:
    """Rdzenie zapytania z wagami: własne 1.0, bliskoznaczne 0.6, poprawione literówki 0.5."""
    wagi: dict[str, float] = {}
    for r in rdz:
        wagi[r] = 1.0
        for b in _BLISKOZNACZNE.get(r, ()):
            for czesc in b.split():
                wagi.setdefault(czesc, WAGA_BLISKOZNACZNEGO)
        if r not in slownik and len(r) >= 4 and not r.isdigit():
            tr = _trojki(r)
            for s in slownik:
                if abs(len(s) - len(r)) <= 2 and len(s) >= 4:
                    ts = _trojki(s)
                    if len(tr & ts) / len(tr | ts) >= PROG_LITEROWKI:
                        wagi.setdefault(s, WAGA_LITEROWKI)
    return wagi


def _frazy(rdz: list[str]) -> set[tuple[str, str]]:
    return {(a, b) for a, b in zip(rdz, rdz[1:], strict=False)}


def oceny_tekstow(dokumenty: list[list[str]], zapytanie: str) -> list[float]:
    """Trafność każdego tekstu (rdzenie z `pamiec_tekst.rdzenie`) do zapytania: BM25, bliskoznaczne i literówki."""
    n = len(dokumenty)
    srednia = sum(len(d) for d in dokumenty) / (n or 1) or 1.0
    df: Counter[str] = Counter()
    for d in dokumenty:
        df.update(set(d))
    wagi = _rozwin(dict.fromkeys(pamiec_tekst.rdzenie(zapytanie)), set(df))
    idf = {r: math.log(1 + (n - df[r] + 0.5) / (df[r] + 0.5)) for r in wagi if r in df}
    oceny = []
    for d in dokumenty:
        tf = Counter(d)
        oceny.append(
            sum(
                wagi[r] * i * tf[r] * (K1 + 1) / (tf[r] + K1 * (1 - B + B * len(d) / srednia))
                for r, i in idf.items()
                if r in tf
            )
        )
    return oceny


def _ocen(
    fakty: list[WidokFaktu], zapytanie: str, przy_encjach: set[int], *, teraz: datetime | None = None
) -> list[Trafienie]:
    if not fakty:
        return []
    dokumenty = [pamiec_tekst.rdzenie(_tekst_faktu(f)) for f in fakty]
    frazy_zap = _frazy(pamiec_tekst.rdzenie(zapytanie))
    pytania = [(znak, rodzaj) for wzor, znak, rodzaj in _PYTANIA if wzor.search(zapytanie)]
    teraz = teraz or datetime.now(UTC)
    wyniki = []
    for f, d, ocena in zip(fakty, dokumenty, oceny_tekstow(dokumenty, zapytanie), strict=True):
        if f.id in przy_encjach:
            ocena += BONUS_ENCJI
        if ocena <= 0:
            continue
        if frazy_zap & _frazy(d):
            ocena += BONUS_FRAZY
        for znak, rodzaj in pytania:
            if (znak is not None and znak.search(f.tekst)) or (rodzaj and f.rodzaj == rodzaj):
                ocena += BONUS_RODZAJU_PYTANIA
                break
        if f.stan == ZASTAPIONY:
            ocena *= 0.5  # stara wersja: tylko gdy ktoś pyta o historię, i za aktualną
        zm = f.zmieniono if f.zmieniono.tzinfo else f.zmieniono.replace(tzinfo=UTC)
        dni = max(0.0, (teraz - zm).total_seconds() / 86400)
        ocena += 0.2 / (1 + dni / 30)  # świeższe wygrywają remisy
        wyniki.append(Trafienie(f, ocena))
    wyniki.sort(key=lambda t: (-t.ocena, -t.fakt.id))
    return wyniki


def szukaj(g: Gdzie, zapytanie: str, *, limit: int = 20, historia: bool = False) -> list[Trafienie]:
    """Fakty pasujące do zapytania, najlepsze pierwsze. `historia`: także stare wersje faktów (zastąpione)."""
    from openkamil import pamiec_encje

    stany = (AKTUALNY, ZASTAPIONY) if historia else (AKTUALNY,)
    wszystkie = pamiec.fakty(g, stany=stany)
    if not pamiec_tekst.zbior(zapytanie):
        return [Trafienie(f, 0.0) for f in wszystkie[:limit]]
    return _ocen(wszystkie, zapytanie, pamiec_encje.fakty_encji_z_tekstu(g, zapytanie))[:limit]


def do_kontekstu(fakty: list[WidokFaktu], g: Gdzie | None, tekst: str, *, pasujacych: int = 12) -> list[WidokFaktu]:
    """Kolejność faktów w bloku kontekstu: najpierw przypięte, potem pasujące do zlecenia, potem najnowsze.
    Blok ma budżet znaków, więc przy dużej pamięci do modelu trafia to, co ważne dla tego zlecenia, a nie tylko to, co
    ostatnio zapisane."""
    fakty = przypiete.najpierw(fakty)  # te człowiek chce mieć w każdym zleceniu
    if g is None or not fakty or not pamiec_tekst.zbior(tekst):
        return fakty
    from openkamil import pamiec_encje

    trafione = [t.fakt for t in _ocen(fakty, tekst, pamiec_encje.fakty_encji_z_tekstu(g, tekst))[:pasujacych]]
    ids = {f.id for f in trafione}
    reszta = [f for f in fakty if f.id not in ids]
    pytac = [f for f in reszta if pamiec_o_pytaniu.o_pytaniu(f.tekst)]  # prośba „pytaj przed…” nie może wypaść z bloku
    ids |= {f.id for f in pytac}
    return przypiete.najpierw(trafione + pytac + [f for f in reszta if f.id not in ids])
