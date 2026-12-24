"""Język osoby na podstawie jej własnych słów: komunikaty programu mają być w tym samym języku co rozmowa.

Polski jest domyślny. Angielski tylko wtedy, gdy widać go wyraźnie: żadnego polskiego słowa z polskim znakiem i więcej
częstych słów angielskich niż polskich. Krótki albo niejasny tekst zostaje przy polskim. Nazwa własna w środku zdania
(„send it to Łukasz in Łódź”) i „zł” przy kwocie nie zdradzają języka.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

_Z_POLSKIM_ZNAKIEM = re.compile(r"\w*[ąćęłńóśźż]\w*", re.I)
_POCZATEK_ZDANIA = re.compile(r"(?:^|[.!?])\W*$")
_SLOWO = re.compile(r"[a-z']+")
# Angielskie „I” (ja) to nie polskie „i”. Na początku zdania może być jednym i drugim, więc samo nie liczy się tam wcale.
_JA = re.compile(r"\bI(['’](?:m|ve|d|ll))?(?=\s+[a-z])")
_POCZATEK_WIERSZA = re.compile(r"(?:^|[.!?\n])\W*$")
# Najczęstsze słowa pomocnicze, takie same w każdej rozmowie; bez słów, które istnieją w obu językach („to”, „do”, „a”).
_ANGIELSKIE = frozenset(
    "the and of for with from this that is are was be been have has had will would can could should please my your "
    "our we you it its in on at an by not what when where which who how all any send make me them their there".split()
)
_POLSKIE = frozenset(
    "i w z na nie sie jest dla od po ze za ten ta te tego tej jak co czy oraz przez przy moje moj mi mnie jutro "
    "prosze zrob wyslij sprawdz napisz dzis juz tylko lub albo ma byc".split()
)


def angielski(*teksty: str | None) -> bool:
    """Czy osoba pisze po angielsku."""
    return bool(_jezyk(*teksty))


def zdradza(tekst: str | None) -> bool | None:
    """To samo co `angielski`, tylko None, gdy słowa nie mówią nic i warto zapytać kogoś innego (np. ustawienia programu)."""
    return _jezyk(tekst)


def _jezyk(*teksty: str | None) -> bool | None:
    """True: angielski, False: polski, None: te słowa nie zdradzają języka."""
    tekst = " ".join(t for t in teksty if t)[:4000]
    if any(_polskie_slowo(tekst, m) for m in _Z_POLSKIM_ZNAKIEM.finditer(tekst)):
        return False
    ja = sum(bool(m[1]) or not _POCZATEK_WIERSZA.search(tekst[: m.start()][-20:]) for m in _JA.finditer(tekst))
    slowa = _SLOWO.findall(_JA.sub(" ", tekst).lower())
    en, pl = ja + sum(s in _ANGIELSKIE for s in slowa), sum(s in _POLSKIE for s in slowa)
    return None if en == pl else en > pl


def _polskie_slowo(tekst: str, m: re.Match) -> bool:
    slowo = m[0]
    if slowo.lower() == "zł":
        return False
    # Wielka litera na początku zdania nic nie mówi („Wyślij…”), w środku to imię, firma albo miasto.
    return not slowo[0].isupper() or bool(_POCZATEK_ZDANIA.search(tekst[max(0, m.start() - 20) : m.start()]))


def pisze_po_angielsku(slowa: Sequence[str | None]) -> bool:
    """Język osoby po jej wiadomościach, od bieżącej. Krótkie „ok” nie zdradza języka: wtedy liczy się najnowsza
    z wcześniejszych, która go zdradza. Dawna wiadomość w drugim języku nie zmienia dzisiejszej rozmowy."""
    return next((en for t in slowa if (en := _jezyk(t)) is not None), False)


# Dopisek do drugiego pytania, gdy tani model odpisał w języku instrukcji zamiast w języku osoby.
W_JEZYKU_OSOBY = (
    "\n\nUWAGA\nPoprzednia odpowiedź wyszła po polsku, a ta osoba pisze w innym języku i by jej nie zrozumiała. Napisz "
    "wszystko, co zobaczy, w jej języku."
)


def nie_ten_jezyk(wynik: str, slowa: str, podany: object = None) -> bool:
    """Instrukcje dla modeli są po polsku i tani model czasem odpisuje po polsku komuś, kto pisze inaczej. `podany`: język
    osoby nazwany przez sam model, bo krótkie zdanie i języki inne niż angielski nie zawsze zdradzają się słowami."""
    if _jezyk(wynik) is not False or (osoby := _jezyk(slowa)) is False:
        return False
    nazwa = re.findall(r"[^\W_]+", podany.casefold()) if isinstance(podany, str) else []
    # „polski”, „po polsku”, „język polski”, „Polish”, „pl-PL”
    return bool(osoby or nazwa and not any(s == "pl" or s.startswith("pol") for s in nazwa))
