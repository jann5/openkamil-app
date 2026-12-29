"""Trudna część zlecenia na mocniejszym modelu z tego samego konta AI.

Zlecenie bez wyboru człowieka idzie na modelu zrównoważonym (`opisy.zalecany`), bo najmocniejszy szybko zjada limit. Do
większości pracy to wystarcza, a mocniejszy pracuje kilka razy dłużej. Dlatego Kamil oddaje mu część (`pomocnicy_zlec`,
pole `mocniejszy_model`) tylko wtedy, gdy człowiek o to poprosił albo gdy próba na modelu zlecenia już nie wyszła
(`nie_wyszlo`: co próbował i co jest źle). Resztę robi na swoim.

Program pilnuje tylko tego, co należy do człowieka:
- model jest z listy jego konta, a gdy plan go nie przyjmie, część robi model zlecenia (`WRACA`);
- wybór człowieka zostaje: model ustawiony przy zleceniu albo nazwany w jego słowach, chyba że w tej prośbie sam poprosił
  o mocniejszy;
- gdy limitu konta zostało mało, zostaje model zlecenia.

Które modele są mocniejsze, mówi katalog konta (`poziom`), a nie lista nazw w tym pliku.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openkamil.providers import opisy, uzycie
from openkamil.wlasne_slowa import wlasne

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

MALO_LIMITU = 80  # procent zużycia dowolnego okna; powyżej reszta limitu jest dla zwykłej pracy człowieka
SWIEZY_ODCZYT_S = 300
# Błędy, przy których model zlecenia może jeszcze pracować: plan nie ma tego modelu, jego osobny limit się skończył,
# trzeba by za niego dopłacić albo jest przeciążony. Odmowy treści nie obchodzimy innym modelem.
WRACA = frozenset({"model", "rate_limit", "billing", "overloaded"})

_SILA = {opisy.MOCNY: 3, opisy.ZROWNOWAZONY: 2, opisy.OSZCZEDNY: 1, opisy.STARSZY: 1}

_ZAKAZ = re.compile(r"\b(?:nie|nigdy|bez|zamiast|not|never|don['’]?t|without|instead|no)\b", re.I)
_MOCNIEJSZY = re.compile(
    r"\b(?:naj)?(?:mocn|siln|leps|mądr|madr)\w*|\b(?:strong|smart|better|best|powerful|capable)\w*|\bmost (?:powerful|capable)\b",
    re.I,
)
_MODEL = re.compile(r"\bmodel\w*", re.I)
_CZESC_ZDANIA = re.compile(r"[,;:!?\n()–—]|\.(?!\d)|\bale\b|\bbut\b", re.I)

WYBRANY = "człowiek sam wybrał model tego zlecenia, więc całe zostaje na nim"
NIE_MA = "na tym koncie AI nie ma mocniejszego modelu niż ten, na którym idzie zlecenie"
BEZ_POWODU = (
    "mocniejszy model pracuje na prośbę człowieka albo gdy Twoja próba nie wyszła. Jeśli nie wyszła, podaj w nie_wyszlo, "
    "co próbowałeś i co nadal jest źle"
)
MIN_POWODU = 20  # znaków: „trudne” to jeszcze nie opis nieudanej próby
MALO = "limitu na tym koncie AI zostało mało, więc zostaje model zlecenia"


@dataclass(frozen=True)
class Decyzja:
    """Na czym pójdą trudne części: `slug` i `nazwa` mocniejszego modelu albo `powod`, czemu zostaje model zlecenia."""

    slug: str = ""
    nazwa: str = ""
    powod: str = ""


def _wzor(m: dict) -> re.Pattern[str]:
    """Jak człowiek nazywa ten model: „Opus 5.6”, „claude-opus-5-6”, „na Opusie”, „GPT-5.5”."""
    slug, nazwa = str(m.get("slug") or ""), str(m.get("nazwa") or "")
    pelne = {re.sub(r"(?:\\?[\s-])+", r"[\\s-]?", re.escape(x)) for x in (slug, nazwa) if x}
    wzory = [rf"{x}(?!\w|\.\d|-\w{{3,}})" for x in pelne]
    rodzina = opisy.rodzina(slug) or ""
    if re.fullmatch(r"[a-z]{4,}", rodzina):
        # Polska odmiana zmienia koniec słowa: Sonnet, Sonnecie; Opus, Opusie.
        wzory.append(rf"{rodzina}\w{{0,2}}" if len(rodzina) < 5 else rf"{rodzina[:-1]}\w{{0,4}}")
        wzory[-1] += r"\b"
    return re.compile(rf"(?<!\w)(?:{'|'.join(wzory)})", re.I)


def nazwane(modele: list[dict], tekst: str) -> list[dict]:
    """Modele konta, które tekst wymienia z nazwy."""
    return [m for m in modele if m.get("slug") and m["slug"] != opisy.MODEL_PLANU and _wzor(m).search(tekst)]


def _wyrazy(t: str) -> str:
    return " ".join(re.findall(r"\w+", t.casefold()))


def _teraz(p: Praca) -> list[str]:
    """Własne słowa człowieka z tej prośby (bez wcześniejszych wiadomości, cytatów i wklejonych tekstów)."""
    return [wlasne(t) for t in p.slowa if t not in p.wczesniejsze]


def poprosil(p: Praca, prosba: str, modele: list[dict]) -> bool:
    """Czy człowiek w tej prośbie sam chciał mocniejszego modelu. `prosba`: jego słowa przepisane przez Kamila; muszą
    stać w tym, co napisał, i mówić o modelu."""
    szukane = _wyrazy(prosba)
    if " " not in szukane or not (nazwane(modele, prosba) or (_MODEL.search(prosba) and _MOCNIEJSZY.search(prosba))):
        return False
    for t in _teraz(p):
        if f" {szukane} " not in f" {_wyrazy(t)} ":
            continue
        zdania = [c for c in _CZESC_ZDANIA.split(t) if nazwane(modele, c) or _MOCNIEJSZY.search(c)]
        return any(not _ZAKAZ.search(c) for c in zdania)
    return False


def _wskazal(p: Praca, modele: list[dict]) -> bool:
    """Czy człowiek w tej rozmowie powiedział, na jakim modelu pracować, albo nie chciał mocniejszego."""
    for t in map(wlasne, p.slowa):
        if nazwane(modele, t):
            return True
        if any(_MODEL.search(c) and _MOCNIEJSZY.search(c) and _ZAKAZ.search(c) for c in _CZESC_ZDANIA.split(t)):
            return True
    return False


def ktory(modele: list[dict], teraz: str | None, chciane: list[dict] | None = None) -> dict | None:
    """Mocniejszy model z katalogu konta dla zlecenia na modelu `teraz`; None: nie ma albo nie wiadomo. Z kilku równie
    mocnych bierze ten najbliżej w katalogu, bo dalszy zużywa więcej limitu. `chciane`: człowiek wskazał je z nazwy."""
    rodzina = opisy.rodzina(teraz)
    i = next((i for i, m in enumerate(modele) if m.get("slug") == teraz), None)
    if i is None:
        i = next((i for i, m in enumerate(modele) if teraz and opisy.rodzina(m.get("slug")) == rodzina), None)
    if i is None:
        return None
    sila = _SILA.get(modele[i].get("poziom"))
    pasuja = []
    for j, m in enumerate(modele):
        jego = _SILA.get(m.get("poziom"), 0)
        if m.get("zapisany") or not m.get("slug") or opisy.rodzina(m["slug"]) == rodzina:
            continue
        if chciane:
            if m in chciane and jego >= (sila or 0):
                pasuja.append((-jego, abs(j - i), j))
        elif jego > sila if sila is not None else (jego == _SILA[opisy.MOCNY] and j < i):
            pasuja.append((-jego, abs(j - i), j))
    return modele[min(pasuja)[2]] if pasuja else None


def malo_limitu(acct, odswiez: Callable[[], object]) -> bool:
    """Czy konto jest blisko limitu. Bez danych od dostawcy: nie."""
    try:
        wiek = uzycie.wiek_s(acct)
        if wiek is None or wiek > SWIEZY_ODCZYT_S:
            odswiez()
        okna = (uzycie.stan(acct) or {}).get("okna") or []
    except Exception:  # noqa: BLE001  (odczyt limitu nie może zepsuć zlecenia)
        log.info("limit przed mocniejszym modelem", exc_info=True)
        return False
    return any((o.get("procent") or 0) >= MALO_LIMITU for o in okna)


def _katalog(u, dostawca: str, konto_ai: str | None) -> list[dict]:
    from openkamil.ai.logowanie import LOKALNY

    if dostawca == LOKALNY:
        return []
    try:
        return u.modele(dostawca, konto_ai)["modele"]
    except Exception:  # noqa: BLE001  (bez katalogu zlecenie idzie dalej na swoim modelu)
        log.info("katalog modeli przed trudną częścią", exc_info=True)
        return []


def wybierz(
    u,
    dostawca: str,
    konto_ai: str | None,
    model: str | None,
    p: Praca,
    prosba: str,
    *,
    nie_wyszlo: str = "",
    wybrany: bool,
    malo: Callable[[], bool],
) -> Decyzja:
    """`wybrany`: model zlecenia ustawił człowiek, a nie Kamil z zalecanych. `nie_wyszlo`: co Kamil sam próbował."""
    modele = _katalog(u, dostawca, konto_ai)
    chce = poprosil(p, prosba, modele)
    if not chce and (wybrany or _wskazal(p, modele)):
        return Decyzja(powod=WYBRANY)
    if not chce and len(nie_wyszlo.strip()) < MIN_POWODU:
        return Decyzja(powod=BEZ_POWODU)
    m = ktory(modele, model, nazwane(modele, prosba) if chce else None)
    if m is None:
        return Decyzja(powod=NIE_MA)
    if malo():
        return Decyzja(powod=MALO)
    return Decyzja(m["slug"], m.get("nazwa") or opisy.nazwa_modelu(m["slug"]))


def na_start(u, dostawca: str, konto_ai: str | None, slug: str, malo: Callable[[], bool]) -> Decyzja:
    """To samo tuż przed startem części: mogła czekać na miejsce albo wrócić po przerwie na innym koncie."""
    m = next((m for m in _katalog(u, dostawca, konto_ai) if m.get("slug") == slug), None)
    if m is None:
        return Decyzja(powod=NIE_MA)
    return Decyzja(powod=MALO) if malo() else Decyzja(slug, m.get("nazwa") or opisy.nazwa_modelu(slug))
