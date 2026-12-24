"""„Zapisz jako” pod odpowiedzią Kamila: ta sama treść jako dokument Word, PDF albo arkusz Excel z tabelami.

Robi to program, bez modelu, więc nie zużywa limitu konta AI i niczego nie zmienia w treści. Plik ląduje wśród plików
zleceń i okno dopisuje go do odpowiedzi, więc jest w „Plikach”, a Kamil ma go pod ręką w następnej wiadomości.

`dokument` odrzuca tabelę z błędem i mówi modelowi, co poprawić. Człowiek, który klika przycisk, nic już nie poprawi,
dlatego `do_pisma` najpierw naprawia zapis: każde pole zostaje, nic nie znika po cichu.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import threading
from pathlib import Path

from openkamil import dokument, pliki_zlecen, tabele_pliku
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.pliki import _czcionki

FORMATY = ("docx", "pdf", "xlsx")
BEZ_NAZWY, BEZ_NAZWY_EN = "Odpowiedź Kamila", "Kamil answer"
BEZ_TABELI = "W tej odpowiedzi nie ma tabeli do arkusza. Zapisz ją jako Word albo PDF."
NIE_WYSZLO = "Nie udało się zapisać tej odpowiedzi w pliku. Spróbuj innego rodzaju pliku albo użyj „Kopiuj”."
MAX_NAZWY = 60

_PLOT = re.compile(r"\s*(```|~~~)")
_KRESKI = re.compile(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*")
_OBRAZ = re.compile(r"!\[([^\]\n]*)\]\(\s*([^)\s]*)[^)\n]*\)")
_NIE_W_NAZWIE = re.compile(r"[^\w ąćęłńóśźżĄĆĘŁŃÓŚŹŻ.,()-]+")
# Kolorowych znaczków nie ma w czcionce PDF. W tabeli „tak/nie” niosą treść, więc te dwa mają zamienniki.
_ZAMIENNIKI = {"✅": "✓", "❌": "✗"}
_zapis = threading.Lock()  # dwa szybkie kliknięcia robią jeden plik


# --- treść ------------------------------------------------------------------------------------------------------------
def _obraz(m: re.Match[str]) -> str:
    """Obrazu z rozmowy nie ma w pliku; zostaje jego opis, a przy adresie strony także link."""
    opis = m[1].strip()
    return f"[{opis or m[2]}]({m[2]})" if re.match(r"https?://", m[2], re.I) else opis


def _tabela(linie: list[str]) -> list[str]:
    """Wiersze tabeli z tyloma kolumnami, ile ma najdłuższy: w Markdownie pole ponad nagłówek znika bez słowa."""
    wiersze = [dokument.pola(x) for x in linie]
    ile = max(map(len, wiersze))
    wciecie = linie[0][: len(linie[0]) - len(linie[0].lstrip())]
    wynik = []
    for nr, w in enumerate(wiersze):
        brak = ["---" if nr == 1 else " "] * (ile - len(w))
        wynik.append(f"{wciecie}|{'|'.join([*w, *brak])}|")
    return wynik


def do_pisma(tekst: str) -> str:
    """Odpowiedź z rozmowy w zapisie, który `dokument` przyjmie w całości."""
    linie, wynik, i, kod = tekst.replace("\r\n", "\n").split("\n"), [], 0, False
    while i < len(linie):
        linia = linie[i]
        if _PLOT.match(linia):
            kod = not kod
        if kod or _PLOT.match(linia):
            wynik.append(linia)
            i += 1
            continue
        if "|" in linia and i + 1 < len(linie) and "|" in linie[i + 1] and _KRESKI.fullmatch(linie[i + 1]):
            j = i + 2
            while j < len(linie) and "|" in linie[j]:
                j += 1
            wynik += _tabela([_OBRAZ.sub(_obraz, x) for x in linie[i:j]])
            if j < len(linie) and linie[j].strip():
                wynik.append("")  # zdanie tuż pod tabelą byłoby jej kolejnym wierszem
            i = j
            continue
        linia = _OBRAZ.sub(_obraz, linia)
        # Wiersze z kreskami, ale bez linii pod nagłówkiem: w rozmowie to zwykły tekst, więc w pliku też.
        wynik.append(re.sub(r"^(\s*)\|", r"\1\\|", linia))
        i += 1
    return "\n".join(wynik)


def _do_pdf(tekst: str) -> str:
    _czcionki()
    brak = set(dokument.nieznane_znaki(dokument.czytaj("", tekst))) | {"\ufe0f", "\u200d"}
    for znak in brak:
        tekst = tekst.replace(znak, _ZAMIENNIKI.get(znak, ""))
    return tekst


# --- nazwa ------------------------------------------------------------------------------------------------------------
def nazwa(tekst: str, tytul: str = "", en: bool = False) -> str:
    """Nazwa po ludzku, bez rozszerzenia: nagłówek, którym zaczyna się odpowiedź, a bez niego tytuł rozmowy."""
    pierwsza = next((x for x in tekst.split("\n") if x.strip()), "")
    naglowek = re.sub(r"^\s{0,3}#{1,6}\s+", "", pierwsza) if re.match(r"\s{0,3}#{1,6}\s", pierwsza) else ""
    for kandydat in (naglowek, tytul):
        n = " ".join(_NIE_W_NAZWIE.sub(" ", re.sub(r"\]\([^)]*\)", " ", kandydat)).replace("_", " ").split())
        if len(n) > MAX_NAZWY:
            n = n[:MAX_NAZWY].rsplit(" ", 1)[0]
        if n := re.sub(r"^\W+|[\s.,(-]+$", "", n):
            return n
    return BEZ_NAZWY_EN if en else BEZ_NAZWY


# --- plik -------------------------------------------------------------------------------------------------------------
def _slowa(linia: dokument.Linia) -> str:
    return "".join(k.tekst for k in linia).replace("\u00a0", " ").strip()


def _arkusz(sciezka: Path, tresc: str, en: bool) -> None:
    """Każda tabela na osobnej karcie, nazwanej nagłówkiem albo zdaniem znad niej."""
    karty: list[tabele_pliku.Karta] = []
    zajete: set[str] = set()
    for tytul, t in dokument.tabele_z_tytulami(dokument.czytaj("", tresc)):
        if not t.wiersze:
            continue
        naglowek = [_slowa(x) for x in t.naglowek] or [""] * len(t.strony)
        tabela = tabele_pliku.Tabela(naglowek, [[_slowa(x) for x in w] for w in t.wiersze])
        podpis = _slowa(tytul).rstrip(":") or f"{'Table' if en else 'Tabela'} {len(karty) + 1}"
        karty.append(tabele_pliku.Karta(tabele_pliku.nazwa_karty(podpis, zajete), tabela, [], []))
    if not karty:
        raise pliki_zlecen.BladPliku(422, BEZ_TABELI)
    tabele_pliku.zapisz(sciezka, karty, en)


def zapisz(zid: str, tekst: str, rodzaj: str, tytul: str = "", en: bool = False) -> Path:
    """Plik z odpowiedzią. Ta sama odpowiedź w tym samym formacie drugi raz: ten sam plik, także gdy człowiek zdążył
    coś w nim poprawić."""
    znak = hashlib.sha256(f"{zid}\n{tekst}".encode()).hexdigest()[:16]
    folder = ustawienia().katalog_danych / pliki_zlecen.KORZEN_WYNIKOW / f"odpowiedz-{znak}"
    cel = folder / f"{nazwa(tekst, tytul, en)}.{rodzaj}"
    with _zapis:
        if cel.is_file():
            return cel
        robocze = folder / ".robocze"  # urwany zapis nie zostawia na liście pół pliku
        robocze.mkdir(parents=True, exist_ok=True)
        try:
            tresc = do_pisma(tekst)
            if rodzaj == "xlsx":
                _arkusz(robocze / cel.name, tresc, en)
            elif rodzaj == "pdf":
                dokument.pdf(robocze / cel.name, "", _do_pdf(tresc))
            else:
                dokument.docx(robocze / cel.name, "", tresc)
            (robocze / cel.name).replace(cel)
        except BladPamieci as e:  # jej zdanie mówi modelowi, jak poprawić treść; człowiekowi mówimy, co kliknąć
            raise pliki_zlecen.BladPliku(422, NIE_WYSZLO) from e
        finally:
            shutil.rmtree(robocze, ignore_errors=True)
            if not any(folder.iterdir()):
                folder.rmdir()
    return cel
