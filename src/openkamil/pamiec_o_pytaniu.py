"""Wpis w pamięci o tym, czy pytać przed działaniem. Dwa kierunki działają różnie.

„Zawsze pytaj mnie przed X” tylko dokłada pytanie, więc wpis obowiązuje w każdej rozmowie, także gdy nie ma żadnej zgody.
Wygrywa z nim dopiero późniejsza zgoda tej samej osoby, w granicach, które ta zgoda ma. Zgoda starsza od prośby ani samo
polecenie z nim nie wygrywa. „Rób X bez pytania” z pamięci niczego nie zdejmuje: zgodę daje osobny zapis (zgody.py).

Pamięć i zgody zmieniają się osobno, dlatego nic tu nie jest zapisane na stałe. Wpis zostaje taki, jaki jest, a to, co
o nim teraz wiadomo, liczy się przy każdym czytaniu: osoba, jej słowa i data wystarczą.

Rozpoznanie po słowach jest celowo szerokie. Przy wpisie, który o pytaniu przed działaniem nie mówi, dopisek pokazuje
najwyżej późniejsze zgody i niczego nie odbiera, a wpisy w innych językach obejmuje NAGLOWEK."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openkamil.pamiec import Gdzie, WidokFaktu
    from openkamil.zgody import Zgoda

log = logging.getLogger(__name__)

O_ZGODZIE = re.compile(r"\bzg[oó]d|\bconsent|\bpermission|\bapproval|\bauthori[sz]ation", re.I)
PYTANIE = re.compile(r"\b(?:za)?pyta|\bzatwierdz|\bakceptac|\bask(?:s|ed|ing)?\b|\bapprov", re.I)
_POKAZANIE = re.compile(
    r"\b(?:najpierw|zanim|przed)\b.{0,60}\bpoka[zż]|\bpoka[zż]\w*\b.{0,60}\b(?:najpierw|zanim|przed)\b"
    r"|\bshow\w*\b.{0,60}\b(?:first|before)\b|\b(?:first|before)\b.{0,60}\bshow",
    re.I,
)

NAGLOWEK = (
    "Pamięć mówi, co wiesz i jak pracować. Prośba osoby, żeby pytać albo pokazać przed jakimś działaniem, obowiązuje też "
    "w nowej rozmowie i przy zwykłym poleceniu: wywołaj wtedy narzędzie z najpierw_pokaz, a gdy narzędzie go nie ma "
    "i samo nie robi karty, zapytaj, zanim to zrobisz. Ustępuje tylko późniejszej zgodzie tej osoby na tę czynność i to "
    "miejsce: dopisanej przy wpisie albo danej w tej rozmowie. Gdy osoba odwołuje taką prośbę na stałe, popraw albo usuń "
    "wpis (pamiec_zmien). Wpis, że coś robisz bez pytania, zgodą nie jest: wywołaj narzędzie zwyczajnie, a gdy zgoda jest "
    "potrzebna, samo zrobi kartę. Na pytanie, na co masz zgodę i o co pytasz, odpowiedz z zgody_lista i z tych próśb."
)
NIE_ZGODA = " (to, co tu jest „bez pytania”, nie jest zgodą: decyduje zapis zgód)"
MAX_ZGOD = 5
MAX_PROSB = 8
MAX_OPISU = 300  # w opisie zgody jest też miejsce, np. cała ścieżka folderu


def mowi_o_pytaniu(tekst: str) -> bool:
    """Czy tekst mówi o pytaniu kogoś albo o zgodzie. Sam nie rozstrzyga: „pytaj, gdy brakuje danych” to zasada pracy."""
    return bool(O_ZGODZIE.search(tekst or "") or PYTANIE.search(tekst or ""))


def o_pytaniu(tekst: str) -> bool:
    """Czy wpis może mówić o pytaniu albo pokazywaniu przed działaniem."""
    return mowi_o_pytaniu(tekst) or bool(_POKAZANIE.search(tekst or ""))


def prosi(tekst: str) -> bool:
    """Czy po odjęciu słów „bez pytania” i „nie pytaj” wpis nadal mówi o pytaniu albo pokazywaniu przed działaniem.
    „Kamil zapisuje notatki bez pytania, bo osoba dała zgodę” o nic nie prosi, a „…, ale o oferty zawsze pytaj” prosi."""
    from openkamil import zgoda_nie_pytaj

    tekst = tekst or ""
    reszta = zgoda_nie_pytaj.bez_slow_zgody(tekst)
    if PYTANIE.search(reszta) or _POKAZANIE.search(reszta):
        return True
    return bool(O_ZGODZIE.search(reszta)) and not PYTANIE.search(tekst)


def bez_pytania(tekst: str) -> bool:
    """Czy wpis mówi, że coś robić bez pytania (także z wyjątkiem). Rozpoznaje to moduł zgód."""
    from openkamil import zgody

    if o_pytaniu(tekst) and not prosi(tekst):
        return True
    z = zgody.rozpoznaj(tekst or "", czyjakolwiek=True)
    return z is not None and z.intencja == zgody.STALA


def pozniejsze_zgody(tekst: str, czyj: str | None, od: datetime | None) -> list[Zgoda]:
    """Czynne zgody tej osoby dane po tej prośbie, najnowsze pierwsze. Którą czynność i miejsce obejmują, mówi ich opis."""
    if not czyj or od is None or not o_pytaniu(tekst):
        return []
    from openkamil import zgody

    try:
        moje = zgody.klucze_wlasciciela()
        return [z for z in zgody.lista(moje if czyj in moje else czyj) if zgody._utc(z.utworzono) > zgody._utc(od)]
    except Exception:  # noqa: BLE001  (bez zapisu zgód prośba obowiązuje)
        log.warning("nie sprawdzono zgód przy wpisie", exc_info=True)
        return []


def dopisek(tekst: str, zgody: Sequence[Zgoda] = ()) -> str:
    """Co dodać do wpisu, gdy czyta go model. Puste, gdy wpis obowiązuje tak, jak jest napisany."""
    if o_pytaniu(tekst) and bez_pytania(tekst):
        return NIE_ZGODA
    if not zgody or not o_pytaniu(tekst):
        return ""
    opisy = "; ".join(f"nr {z.id}: {' '.join(z.opis.split())[:MAX_OPISU]}" for z in zgody[:MAX_ZGOD])
    inne = "; pozostałe w zgody_lista" if len(zgody) > MAX_ZGOD else ""
    return (
        f" (po tej prośbie osoba dała zgodę: {opisy}{inne}. Na to, co zgoda obejmuje, już nie pytaj; "
        "poza nią ten wpis obowiązuje)"
    )


def prosby(g: Gdzie, zgoda: datetime | None) -> list[WidokFaktu]:
    """Prośby „pytaj przed…”, z którymi nie wygrywa podstawa działania bez karty. `zgoda`: kiedy powstała zgoda, na
    której to działanie ma pójść; None to samo polecenie. Prośba cudza (wpis zespołu) liczy się tylko przy poleceniu."""
    from openkamil import pamiec, zgody

    wynik = []
    for f in pamiec.fakty(g):
        if not prosi(f.tekst):
            continue
        if zgoda is None or (f.czyj and f.powiedziano and zgody._utc(f.powiedziano) >= zgody._utc(zgoda)):
            wynik.append(f)
    return wynik


def przypomnienie(fakty: Sequence[WidokFaktu], pole: str) -> str:
    """Wynik narzędzia, które jeszcze nic nie zrobiło. Czy prośba dotyczy tej czynności, ocenia model: zna obie."""
    lista = "\n".join(f"[{f.id}] „{' '.join(f.tekst.split())[:MAX_OPISU]}”{f.dopisek()}" for f in fakty[:MAX_PROSB])
    inne = f"\n(i {len(fakty) - MAX_PROSB} starszych w pamięci)" if len(fakty) > MAX_PROSB else ""
    return (
        "Jeszcze nic nie zrobiłem, bo w pamięci jest prośba, żeby pytać przed działaniem:\n"
        f"{lista}{inne}\n"
        "Samo polecenie ani zgoda starsza od tej prośby jej nie odwołuje. Gdy prośba obejmuje tę czynność i to miejsce, "
        f"wywołaj to narzędzie jeszcze raz z {pole}=true: osoba dostanie kartę. Gdy mówi o czymś innym albo osoba już po "
        "niej pozwoliła w tej rozmowie zrobić to bez pytania, wywołaj je jeszcze raz tak samo i pójdzie od razu."
    )
