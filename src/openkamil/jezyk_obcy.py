"""Czy tekst jest w języku, którego słów program nie zna: listy słów zgody i ryzykownej treści są po polsku i angielsku.

Nie rozpoznaje, jaki to język. Odpowiada tylko „tego nie umiem ocenić sam”, i to dopiero wtedy, gdy widać to wyraźnie:
obcy alfabet, obce znaki w zwykłych wyrazach albo kilka obcych słów pomocniczych. Nazwy własne, liczby, listy i krótkie
teksty nigdy nie są obce, bo fałszywy alarm to zbędna karta."""

from __future__ import annotations

import re
import unicodedata

from openkamil.jezyk import _ANGIELSKIE, _POLSKIE

_WYRAZ = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
_NIE_TEKST = re.compile(r"https?://\S+|\S+@\S+|<[^>\s]*>|`[^`]*`|[#@/]\S+")
_AKAPIT = re.compile(r"\n+")
_ZDANIE = re.compile(r"[.!?;:\n]+")
_POLSKIE_ZNAKI = frozenset("ąćęłńóśźż")
_OBCE_ZNAKI = frozenset("äöüßñçàèìòùâêîôûëïãõåøæœčšžřěůťďňľĺŕőűğşıțţăāēīūģķļņėįųūðþáíúý")
# Słowa pomocnicze, które nie znaczą nic po polsku ani po angielsku i nie są częstą nazwą.
_OBCE = (
    frozenset(
        # niemiecki, niderlandzki
        "der das und ist nicht ich mich mir für mit auf ein eine einen wir sie bitte wird werden wurde haben auch "
        "dass ihre ihr ihnen unser unsere zum zur nach oder sind het een niet voor zijn wij ook naar deze "
        # hiszpański, portugalski, francuski, włoski, rumuński
        "el los que por una pero como muy está esta hola gracias uma não você com dos mais obrigado les une est vous "
        "nous avec pour dans votre notre qui merci bonjour il che gli della delle di sono questo questa grazie nel "
        "alla și este sunt pentru în "
        # szwedzki, norweski, duński, fiński
        "och att det som är inte jag för vi ikke og jeg på af har ei että ovat olen "
        # turecki, węgierski, czeski, słowacki, chorwacki, bałtyckie
        "bir için çok egy az és hogy nem vagy jsem jste ktery který které která byl bylo ste ktorý ktoré alebo sme "
        "ili kao što koji ir yra kad jūs jūsu".split()
    )
    - _ANGIELSKIE
    - _POLSKIE
)
_PELNE_ZDANIE = 8  # od tylu wyrazów część tekstu mówi coś o języku


def obcy(tekst: str | None) -> bool:
    """Czy cały tekst albo choć jeden jego akapit jest w innym języku niż polski i angielski."""
    t = _NIE_TEKST.sub(" ", str(tekst or ""))[:20_000]
    return _obca_czesc(t, 4) or any(_obca_czesc(a, _PELNE_ZDANIE) for a in _AKAPIT.split(t) if len(a) > 30)


def _obca_czesc(t: str, najmniej: int) -> bool:
    wyrazy = _WYRAZ.findall(t)
    litery = [z for w in wyrazy for z in w]
    if len(litery) < 8:
        return False
    if sum(not _lacinska(z) for z in litery) > 0.3 * len(litery):
        return True
    if len(wyrazy) < najmniej:
        return False
    zwykle = [w for w in wyrazy if w[0].islower() or w is wyrazy[0]]
    polskie = sum(bool(_POLSKIE_ZNAKI & set(w)) for w in zwykle)
    znaki = sum(bool(_OBCE_ZNAKI & set(w.lower())) for w in zwykle)
    male = [w.lower() for w in wyrazy]
    znane = sum(w in _ANGIELSKIE or w in _POLSKIE for w in male) + polskie
    obce = sum(w in _OBCE for w in male)
    if len(set(male) & _OBCE) >= 2 and obce > znane:
        return True
    if znaki >= 2 and znaki > polskie and znaki + obce > znane:
        return True
    # Język spoza list, pisany łacinką: pełne zdania i prawie żadnego znanego słowa.
    zdania = [len(_WYRAZ.findall(z)) for z in _ZDANIE.split(t)]
    zdania = [n for n in zdania if n]
    male_litery = sum(w.islower() for w in wyrazy)
    return 8 * znane < len(wyrazy) >= 15 and len(wyrazy) >= 6 * len(zdania) and male_litery > 0.7 * len(wyrazy)


def _lacinska(znak: str) -> bool:
    return znak.isascii() or unicodedata.name(znak, "").startswith("LATIN")
