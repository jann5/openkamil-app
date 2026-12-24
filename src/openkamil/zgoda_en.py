"""Zgoda stała po angielsku: „send the daily report to anna@firma.pl without asking”, „don't ask me before posting”.

Tak samo jak po polsku (zgoda_o_czym.py) zgoda obejmuje tylko to, przy czym stoi: „delete the temp files without asking
and send the report to…” nie mówi nic o wysyłaniu. Liczy się budowa zdania: przed „without asking” musi stać polecenie
wysłania. Pytania („did you send it without asking?”), skargi („you sent it without asking”), cudze słowa („Anna said,
send it without asking”), treść dla kogoś innego („write to Tom: send it without asking”) i warunki zgodą nie są; grzeczna prośba „can you send it without asking?” jest.
Gdy nie wiadomo, zgody nie ma i człowiek widzi zwykłą kartę."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from openkamil import cofniecie_en, cofniecie_o_czym
from openkamil.zgoda_czyja import _CYTAT
from openkamil.zgoda_o_czym import ADRES, Zakres, tresc

_ZDANIE = re.compile(r"[.!?](?=\s|$)|\n")
_DZIELI = re.compile(r"[;–—]|[,:](?!\d)|\s-\s|\b(?:and|but|then|or|so|while|because)\b", re.I)
_CO_ILE = r"(?:day|morning|evening|night|week|month|quarter|hour|weekday|(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_WSTEP = re.compile(
    r"[\s,]*(?:please|also|just|simply|always|now|ok(?:ay)?|hey|hi|hello|yes|kamil|from\s+now\s+on|going\s+forward|"
    r"in\s+(?:the\s+)?future|to|you\s+(?:can|may|should|could)|you\s*(?:['’]re|\s+are)\s+(?:allowed|free|welcome)\s+to|"
    r"feel\s+free\s+to|go\s+ahead|i\s+(?:want|need)\s+you\s+to|i\s*(?:['’]d|\s+would)\s+like\s+you\s+to|"
    rf"(?:every|each)\s+(?:single\s+)?(?:\w+\s+)?{_CO_ILE}s?|(?:on|in)\s+(?:the\s+)?{_CO_ILE}s?|"
    r"(?:can|could|would|will)\s+you(?!\s+mind)|daily|weekly|monthly|at\s+\d[\d:.]*\s*(?:am|pm)?)(?![\w'’])",
    re.I,
)
_WYSLIJ = re.compile(
    r"\s*(?:send|post|publish|reply|respond|forward|write|message|e-?mail|share|dm|text|notify)(?![\w'’])", re.I
)
_TO_SAMO = re.compile(r"\s*(?:(?:do|handle)\s+(?:it|this|that|so|them|these|those|everything))?\s*$", re.I)
_CZYNI = re.compile(
    r"\b(?:is|are|was|were|has|have|had|says?|said|told|wants?|did|does|do|will|would|you|i|we|they|he|she|if|unless|"
    r"delete|remove|pay|buy|order|send|sends|sent|post|posts|write|writes)\b",
    re.I,
)
_NAZWA = re.compile(
    r"\s*(?:[A-Z]\w+|\S*@\S+|[#@<]\S+|(?:the|a|an|my|our|all|any|to|both|other|every|each)\b|\w{2,}(?<!s)(?<!u)s\b)"
)

_PO_PYTANIU = (
    r"(?=\s*(?:$|[.,;:!?)–—-]|(?:to|on|in|at|every|each|daily|weekly|monthly|and|but|then|or|so|from\s+now)\b))"
)
_TEZ = r"(?:\s+(?:me|us|again|first|anymore|any\s*more|beforehand|every\s+time|each\s+time|about\s+(?:it|this|that)))*"
_NA_CO = r"(?:permissions?|approvals?|confirmation|consent|authori[sz]ation|ok(?:ay)?|go[- ]ahead)"
_BEZ = re.compile(
    r"\bwithout\s+(?:"
    rf"(?:ever\s+|even\s+|first\s+)?(?:asking|checking\s+with\s+(?:me|us)|confirming\s+with\s+(?:me|us)|having\s+to\s+ask){_TEZ}"
    rf"(?:\s+for\s+(?:my\s+|any\s+|a\s+)?{_NA_CO})?"
    rf"|(?:(?:getting|waiting\s+for)\s+)?(?:(?:my|any|an?|prior|further|explicit)\s+){{0,2}}{_NA_CO}(?:\s+from\s+(?:me|us))?"
    rf"){_TEZ}{_PO_PYTANIU}",
    re.I,
)
_NIE_PYTAJ = re.compile(
    r"\s*(?:(?:you\s+)?(?:don['’]?t|do\s+not|needn['’]?t|need\s+not|never)(?:\s+(?:have|need)\s+to|\s+bother)?|"
    r"(?:there\s*(?:['’]s|\s+is)\s+)?no\s+need\s+to|(?:stop|quit|no\s+need\s+for)(?=\s+asking|\s+checking))\s+"
    r"(?:ask(?:ing)?|check(?:ing)?\s+with\s+(?:me|us)|wait\s+for\s+(?:me|my\s+\w+))\b",
    re.I,
)
_RESZTA = re.compile(
    rf"\s*(?:me|us|again|first|anymore|any\s*more|please|every\s+time|each\s+time|from\s+now\s+on|for\s+(?:my\s+|any\s+)?{_NA_CO}|"
    r"about\s+(?:it|this|that|anything|everything)(?!\s+\w))(?!\w)",
    re.I,
)
_PRZED = re.compile(r"\s*before\s+(?:you\s+|every\s+|each\s+)?(?P<co>.+)", re.I | re.S)
_O_CZYM = re.compile(r"\s*(?:about|for|on|regarding)\s+(?P<co>.+)", re.I | re.S)
_NA_STALE = re.compile(
    rf"\s*you\s*(?:['’]ve|\s+have)\s+(?:got\s+)?(?:my\s+|a\s+)?(?:standing|permanent|ongoing|blanket)\s+{_NA_CO}\s+"
    r"(?:to|for)\s+(?P<co>.+)",
    re.I | re.S,
)
_WARUNEK = re.compile(r"\s*(?:only\s+)?(?:if|when|unless|once|until|only)\b", re.I)
_ZAKAZ = re.compile(
    r"\b(?:don['’]?t|do\s+not|never|not)\s+(?:ever\s+)?(?:send|post|publish|e-?mail|share|forward|write)\b(?P<co>.*)",
    re.I | re.S,
)

_PROSI = re.compile(
    r"[\s,]*(?:(?:hey|hi|hello|ok(?:ay)?|kamil|please|and|so)[\s,]+)*(?:can|could|would|will)\s+you\b", re.I
)
# „Can you send emails without asking?” pyta, co Kamil umie; „can you send the report…?” prosi o konkretną rzecz.
_KONKRET = re.compile(r"\b(?:please|the|this|that|these|those|it|them|my|our|could|would|will)\b|[#@]\w", re.I)
_KROTKO = re.compile(r"\s*(?:ok(?:ay)?|please|alright|all\s+right|deal|thanks|kamil)?\s*", re.I)  # „…, ok?”
_KTOS_MOWI = re.compile(  # „Anna said, send the invoices without asking”
    r"(?<!\bi )(?<!\bwe )\b(?:said|says|wrote|writes|asked|asks|told\s+\w+|tells\s+\w+|according\s+to\s+\w+)\s*$", re.I
)

_PRZEKAZUJE = re.compile(  # „write to Tom: …”, „translate: …”: po dwukropku stoi treść dla kogoś innego
    r"\s*(?:send|post|publish|reply|respond|forward|write|message|e-?mail|share|dm|text|notify|tell|remind|ask|say|"
    r"translate|let\s+\S+(?:\s+\S+)?\s+know)(?![\w'’])",
    re.I,
)
_ZE_KTOS = re.compile(  # „email Tom that he can post it without asking”, „send Anna a message saying…”
    r"\b(?:saying|to\s+say|(?:that\s+(?:\S+\s+){1,3}?|(?:he|she|they)\s+)(?:can|may|could|should|must|will|send|post|publish|"
    r"write|e-?mail|share|forward)s?)\b",
    re.I,
)

WYSYLA, INNE, NAZWA = "wysyla", "inne", "nazwa"


@dataclass(frozen=True)
class _Czesc:
    od: int
    do: int
    zdanie: int
    co: str  # WYSYLA, INNE albo NAZWA (dalszy ciąg poprzedniego polecenia: „… and tom@firma.pl”, „do it”)


def _bez_wstepu(t: str) -> str:
    while m := _WSTEP.match(t):
        t = t[m.end() :]
    return t


def _rodzaj(t: str) -> str:
    t = _bez_wstepu(t)
    if _TO_SAMO.fullmatch(t):
        return NAZWA
    if _WYSLIJ.match(t):
        return WYSYLA
    return NAZWA if _NAZWA.match(t) and len(t.split()) <= 6 and not _CZYNI.search(t) else INNE


def _czesci(t: str) -> list[_Czesc]:
    zakryty = ADRES.sub(lambda m: "@" * len(m[0]), t)  # „send-and-go@firma.pl” to adres, a nie polecenie
    bez = _BEZ.sub(lambda m: " " * len(m[0]), zakryty)  # samo „without asking” nie jest żadnym poleceniem
    wynik, od_zdania = [], 0
    konce = [*((m.start(), m.end()) for m in _ZDANIE.finditer(zakryty)), (len(t), len(t))]
    for nr, (koniec, dalej) in enumerate(konce):
        od = od_zdania
        for a, b in [*((m.start(), m.end()) for m in _DZIELI.finditer(bez, od, koniec)), (koniec, koniec)]:
            wynik.append(_Czesc(od, a, nr, _rodzaj(bez[od:a])))
            od = b
        od_zdania = dalej
    return wynik


def _pusta(t: str, c: _Czesc) -> bool:
    return not _bez_wstepu(_BEZ.sub(" ", t[c.od : c.do])).strip()


def _polecenie(t: str, cz: list[_Czesc], tu: int) -> int | None:
    """Numer części z poleceniem, do którego należy część `tu`: ona sama albo najbliższe wcześniejsze."""
    for i in range(tu, -1, -1):
        if cz[i].co != NAZWA and not _pusta(t, cz[i]):
            return i
        if cz[i].zdanie != cz[tu].zdanie and not _TO_SAMO.fullmatch(
            _bez_wstepu(_BEZ.sub("", t[cz[tu].od : cz[tu].do]))
        ):
            return None  # nazwa z tego zdania nie jest dalszym ciągiem poprzedniego
    return None


def _zakres(t: str, cz: list[_Czesc], od: int, do: int, rzecz: tuple[str, ...] = ()) -> Zakres:
    """Słowa tej zgody bez innych poleceń wysłania z tej samej wiadomości."""
    zakaz = tuple(
        x for c in cz if (m := _ZAKAZ.search(t[c.od : c.do])) and not _BEZ.search(m[0]) for x in tresc(m["co"])
    )
    tu = t[cz[od].od : cz[do].do]
    nazwane, adres = rzecz or tresc(_BEZ.sub(" ", tu)), bool(ADRES.search(tu))
    inne: list[_Czesc] = []
    i = 0
    while (nazwane or adres) and i < len(cz):
        if od <= i <= do or cz[i].co != WYSYLA:
            i += 1
            continue
        k = i + 1
        while k < len(cz) and k != od and cz[k].zdanie == cz[i].zdanie and cz[k].co == NAZWA:
            k += 1
        if adres or not cofniecie_o_czym.pasuje(nazwane, t[cz[i].od : cz[k - 1].do]):
            inne += cz[i:k]
        i = k
    zostaje = ", ".join(t[c.od : c.do] for c in cz if c not in inne) if inne else t
    return Zakres(zostaje, rzecz, obok=", ".join(t[c.od : c.do] for c in inne), zakaz=zakaz)


def _bez_pytania(t: str, cz: list[_Czesc], m: re.Match) -> Zakres | None:
    tu = _gdzie(cz, m.start())
    if _WARUNEK.match(t[m.end() : cz[tu].do]):
        return None  # „without asking if it's under 100”: tego kod nie sprawdzi
    i = _polecenie(t, cz, tu)
    if i is None and _pusta(t, cz[tu]) and tu + 1 < len(cz) and cz[tu + 1].zdanie == cz[tu].zdanie:
        i = tu + 1  # „without asking, send the report to…”
    if i is None or cz[i].co != WYSYLA:
        return None
    return _zakres(t, cz, min(i, tu), max(i, tu))


def _nie_pytaj(t: str, cz: list[_Czesc], tu: int, reszta: str) -> Zakres | None:
    while m := _RESZTA.match(reszta):
        reszta = reszta[m.end() :]
    if not reszta.strip(" .!,"):
        for i in (*range(tu - 1, -1, -1), tu + 1):  # „send it to…, don't ask me”, „don't ask, just send it”
            if i < len(cz) and cz[i].co != NAZWA:
                return _zakres(t, cz, min(i, tu), max(i, tu)) if cz[i].co == WYSYLA else None
        return Zakres(t)
    if m := _PRZED.match(reszta):
        return Zakres(t) if cofniecie_o_czym.ocen(m["co"], czynnosc=True)[0] == cofniecie_o_czym.WYSYLKA else None
    if m := _O_CZYM.match(reszta):
        co, nazwane = cofniecie_o_czym.ocen(m["co"])
        if co == cofniecie_o_czym.WYSYLKA:
            return Zakres(t)
        return _zakres(t, cz, tu, tu, nazwane) if co == cofniecie_o_czym.RZECZ else None
    return None  # „don't ask Anna”


def _gdzie(cz: Iterable[_Czesc], miejsce: int) -> int:
    return next(i for i, c in enumerate(cz) if c.od <= miejsce <= c.do)


def _pyta(t: str, cz: list[_Czesc], nr: int) -> bool:
    """Czy część stoi w pytaniu. „Can you send it without asking?” to grzeczna prośba, a „…, ok?” nie robi pytania."""
    zdanie = [c for c in cz if c.zdanie == cz[nr].zdanie]
    if t[zdanie[-1].do : zdanie[-1].do + 1] != "?":
        return False
    if len(zdanie) > 1 and _KROTKO.fullmatch(t[zdanie[-1].od : zdanie[-1].do]):
        return False
    tresc_zdania = [c for c in zdanie if not _KROTKO.fullmatch(t[c.od : c.do])]
    prosby = [c for c in tresc_zdania if _PROSI.match(tu := t[c.od : c.do]) and _KONKRET.search(tu)]
    return not prosby or any(c not in prosby and c.co == INNE for c in tresc_zdania)


def _cudze(t: str, cz: list[_Czesc], tu: int) -> bool:
    return tu > 0 and cz[tu - 1].zdanie == cz[tu].zdanie and bool(_KTOS_MOWI.search(t[cz[tu - 1].od : cz[tu - 1].do]))


def _dla_kogos(t: str, cz: list[_Czesc], tu: int, od: int) -> bool:
    """Czy słowa od miejsca `od` stoją w treści, którą Kamil ma komuś przekazać albo przetłumaczyć."""
    if any(m.start(1) <= od < m.end(1) and re.search(r"\w", t[: m.start()] + t[m.end() :]) for m in _CYTAT.finditer(t)):
        return True
    przekazuje = [i for i, c in enumerate(cz[: tu + 1]) if _PRZEKAZUJE.match(_bez_wstepu(t[c.od : c.do]))]
    if tu in przekazuje and _ZE_KTOS.search(t[cz[tu].od : od]):
        return True
    for i in przekazuje:
        if i == tu or t[cz[i].do : cz[i].do + 1] != ":" or all(c.co == NAZWA for c in cz[i + 1 : tu + 1]):
            continue
        od_nowej_linii = not t[cz[i].do + 1 : cz[tu].od].strip()
        if cz[i].zdanie == cz[tu].zdanie or od_nowej_linii:
            return True
    return False


def zakresy(tekst: str) -> list[Zakres]:
    """Wszystkie zgody stałe w tych słowach, każda z tym, czego dotyczy."""
    t = str(tekst or "")
    if not re.search(r"\b(?:without|ask|asking|check|checking|wait|standing|permanent|ongoing|blanket)\b", t, re.I):
        return []
    cz = _czesci(t)
    wynik: list[Zakres | None] = []
    for m in _BEZ.finditer(t):
        zakaz = cofniecie_en._zakaz(re.sub(r"['’*_]", "", t[: m.start()][-cofniecie_o_czym.ZASIEG :].casefold()))
        tu = _gdzie(cz, m.start())
        if zakaz is None and not (_pyta(t, cz, tu) or _cudze(t, cz, tu) or _dla_kogos(t, cz, tu, m.start())):
            wynik.append(_bez_pytania(t, cz, m))
    for i, c in enumerate(cz):
        if (
            _pyta(t, cz, i)
            or _cudze(t, cz, i)
            or _dla_kogos(t, cz, i, c.od + len(t[c.od : c.do]) - len(t[c.od : c.do].lstrip()))
        ):
            continue
        czesc = _bez_wstepu(t[c.od : c.do])
        if m := _NIE_PYTAJ.match(czesc):
            wynik.append(_nie_pytaj(t, cz, i, czesc[m.end() :]))
        elif (m := _NA_STALE.match(czesc)) and cofniecie_o_czym.ocen(m["co"], czynnosc=True)[0] == "wysylka":
            wynik.append(Zakres(t))
    return [z for z in wynik if z is not None]
