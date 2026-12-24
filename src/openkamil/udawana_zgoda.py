"""Odpowiedź mówi o zgodzie, a żadnej karty nie ma: człowiek szukałby przycisku, którego nie będzie.

Po polsku i po angielsku po słowach („czeka na Twoją zgodę”, “waiting for your approval”), a w każdym innym języku po
samej nazwie przycisku w cudzysłowie, bo tę Kamil przepisuje dosłownie."""

from __future__ import annotations

import re

from openkamil.jezyk_obcy import obcy

_ZGODA = re.compile(
    r"do zatwierdzenia|czeka(?:ją)? na (?:twoj[ąe] |wasz[ąe] )?(?:zgod|zatwierdz|akceptacj)|kliknij[^.\n]{0,20}zatwierd"
    r"|po (?:twoim|waszym) zatwierdzeniu",
    re.I,
)
# Zdanie, które samo mówi, że karty albo zgody nie ma, niczego nie udaje. Tak samo warunek („jeśli tamta nadal
# czeka, odrzuć ją”) i mowa o wcześniejszej karcie: to nie jest obietnica karty pod tą odpowiedzią.
_BEZ_ZGODY = re.compile(
    r"\b(?:nie ma|nie by[lł]o|nie powsta[lł]|nie czeka|nic nie|nie trzeba|bez)\b"
    r"|\b(?:je[sś]li|je[zż]eli|gdyby|o ile)\b|\b(?:wcze[sś]niejsz|poprzedni|starsz|star(?:a|ą|ej|y|ym)\b)",
    re.I,
)
_NA_CO = r"(?:approval|confirmation|sign[- ]?off|go[- ]ahead|consent|permission|ok(?:ay)?)\b"
_ZGODA_EN = re.compile(
    rf"\b(?:ready|wait(?:s|ing)?|here|up|pending) for (?:you to approve\b|your (?:final |review and )?{_NA_CO})"
    r"|\bready (?:for you )?to approve\b|\b(?:ready|waiting|up) for approval\b"
    rf"|\b(?:await(?:s|ing)|pending|needs?) your (?:final )?{_NA_CO}"
    r"|\b(?:click|press|tap|hit|choose|select)\b[^.\n]{0,30}\bapprove\b"
    r"|\b(?:once|after|when|as soon as|the moment) (?:you|you have|you['’]ve) approved?\b|\b(?:after|upon) your approval\b",
    re.I,
)
_BEZ_ZGODY_EN = re.compile(
    r"\b(?:no|not|nothing|none|never|cannot|without|if|unless|whether|earlier|previous|older|old)\b|n['’]t\b", re.I
)
_PRZYCISK = re.compile(r"[„“”\"«‚‘'*]\s*(?:zatwierdź|approve)\s*[„“”\"»‘’'*]", re.I)

BEZ_KARTY = (
    "Uwaga od OpenKamil: pod tą odpowiedzią nie ma przycisku zgody, więc nic nie czeka na wysłanie ani zapis. "
    "Jeśli mam to zrobić, odpisz „przygotuj do zatwierdzenia”.",
    "Note from OpenKamil: there is no approval button under this reply, so nothing is waiting to be sent or saved. "
    "If you want me to do it, reply “prepare it for approval”.",
)
# Gdy wcześniejsze karty naprawdę czekają, „nic nie czeka” byłoby nieprawdą.
BEZ_NOWEJ_KARTY = (
    "Uwaga od OpenKamil: pod tą odpowiedzią nie ma nowego przycisku zgody, czekają tylko wcześniejsze karty. "
    "Jeśli mam przygotować nową, odpisz „przygotuj do zatwierdzenia”.",
    "Note from OpenKamil: there is no new approval button under this reply, only earlier cards are waiting. "
    "If you want a new one, reply “prepare it for approval”.",
)


def udawana_zgoda(tekst: str) -> bool:
    """Odpowiedź obiecuje kartę zgody. Każda część zdania osobno: „nie ma karty do zatwierdzenia” to prawda,
    a „nic nie wysłałem, mail czeka na zgodę” już nie."""
    czesci = re.split(r"(?<=[.!?,;:])\s+|\n+|\s+(?=but\b)", tekst or "")
    for z in czesci:
        if (_ZGODA.search(z) and not _BEZ_ZGODY.search(z)) or (_ZGODA_EN.search(z) and not _BEZ_ZGODY_EN.search(z)):
            return True
    return bool(_PRZYCISK.search(tekst or "")) and obcy(tekst)
