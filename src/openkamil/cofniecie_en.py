"""Cofnięcie zgody stałej po angielsku: „stop posting without asking”, „from now on ask me”, „revoke consent no. 3”.

Tylko cofnięcie; zgodę („send it to… without asking”) rozpoznaje zgoda_en.py. Skargi
(„you didn't ask me first”) i słowa o kimś innym („clients ask me before they order”) niczego nie cofają."""

from __future__ import annotations

import re

from openkamil import cofniecie_dopoki
from openkamil import cofniecie_o_czym as o_czym
from openkamil.cofniecie_o_czym import Cofniecie

MAIL, WPIS, PRYWATNA = "mail", "wpis", "prywatna"

_KONIEC = re.compile(r"[.!?](?=\s|$)|\n")  # kropka w adresie nie kończy zdania
_CZESC = re.compile(r"[,;:–—]|\s-\s|\b(?:but|just|instead)\b")
_BEZ = re.compile(
    r"\bwithout\s+(?:(?:my|me|your|the|any|an?|getting|first|prior|explicit|having|even|ever|express|written|clear)\s+){0,3}"
    r"(?:ask(?:ing|ed)?|permissions?|approvals?|approving|confirm(?:ation|ing)|consent|checking|authori[sz]ation|ok|okay|"
    r"go[- ]ahead|saying\s+(?:so|yes|ok))\b"
)
_NIE = re.compile(
    r"\b(?:dont|do\s+not|never|stop|not|no|nothing|nobody|quit|avoid|cannot|cant|shouldnt|mustnt|arent|isnt|wont)\b"
    r"(?!\s+(?:need|have\s+to|wait|hesitate|worry|bother|forget|be\s+afraid|problem|ask|asking)\b)"
)
_WLASNE = re.compile(
    r"(?!\s*and\b)(?!.*\b(?:or|nor)\b).*\b(?:send|post|publish|reply|forward|write|message|email|share|go\s+ahead|do\s+it|you\s+can)\b"
)

_PYTAJ = re.compile(
    r"\b(?P<co>ask|(?:start|begin)\s+(?:asking|to\s+ask)|check\s+with|(?:get|wait\s+for)\s+my\s+(?:ok|okay|approval|permission|consent|confirmation)|"
    r"run\s+(?:it|this|that|them|everything|every\s+\w+)\s+(?:by|past))\b(?P<reszta>[^.!?\n]*)"
)
_NIE_PYTAJ = re.compile(
    r"\b(?:dont|do\s+not|never|not|no|stop|neednt|didnt|doesnt|wont|without|need\s+to\s+stop|(?:do|did|does|why)\s+(?:you|they))"
    r"(?:\s+(?:need|have|has|want|bother|you|to|ever|even|always|keep|got|gotta|me|necessarily))*\s*$"
)
_KTOS_INNY = re.compile(
    r"\b(?:they|he|she|we|i|who|people|everyone|(?:the\s+|our\s+|my\s+)?(?:customers?|clients?|team|colleagues?|boss))"
    r"(?:\s+(?:often|usually|always|still|sometimes|just|should|must|can|will|would|have\s+to|need\s+to|want\s+to|\w+s))*\s*$"
)
_NAJPIERW = re.compile(  # „ask me first”, „ask before posting”, „ask for my approval”; nie „ask me again tomorrow”
    r"\s*(?:me|us)?\s*(?:,\s*)?(?:first|before(?:hand)?|every\s+(?:single\s+)?time|each\s+time|"
    r"again(?!\s+(?:tomorrow|later|on|in|at|next|when|if|about))|for\s+(?:my\s+|our\s+)?(?:permission|approval|confirmation|"
    r"consent|ok|okay)|(?:my|our)\s+(?:permission|consent))\b"
)
_OD_TERAZ = re.compile(
    r"\b(?:from\s+(?:now|today|here)(?:\s+on(?:wards?)?)?|going\s+forward|in\s+(?:the\s+)?future|"
    r"next\s+time|every\s+time|each\s+time)\b"
)
_ZAWSZE = re.compile(
    r"\balways(?:\s+(?:please|just|also|first))*\s*$"
)  # tuż przed „ask”; „always sort it and ask me” to nie to
_MNIE = re.compile(r"\s*(?:me|us)\b|\s*$")
_COFAM = re.compile(
    r"(?<!dont )(?<!not )\b(?:revoke|withdraw|cancel|retract|rescind|undo|take\s+back|taking\s+back|(?:revok|withdraw|cancell?|"
    r"retract)ing)\s+(?:(?:my|your|all|the|that|this|these|those|every|standing|permanent|earlier|previous|given|of|for|"
    r"e-?mail|posting|sending|channel|slack)\s+){0,4}(?:consents?|permissions?|approvals?(?!\s+(?:request|for|of)))\b"
    r"|\b(?:no\s+longer|dont|do\s+not)\s+have\s+my\s+(?:permission|consent|approval)\b"
)
_MOJA_ZGODA = r"my\s+(?:\w+\s+){0,2}(?:approval|ok|okay|permission|consent|confirmation|go[- ]ahead|sign[- ]?off)\b"
_JA = (
    r"(?:(?:i|we)(?:ve|\s+have)?\s+(?:\w+ly\s+|personally\s+|have\s+)*(?:approv|confirm|agree|authori[sz]|allow|check|review|read|"
    r"see\b|seen|look|ok\b|okay|say\b|said|sign|clear|give|gave|given|tell|told|let\s+you)\w*"
    rf"|you(?:ve)?\s+(?:have\s+|get\s+|got\s+|receive\s+)*{_MOJA_ZGODA})"
)
_AZ = re.compile(rf"\b(?:until|till|til|unless|before)\s+{_JA}")
_TYLKO = re.compile(
    rf"\bonly\b(?P<co>[^.!?\n]{{0,60}}?)\b(?:(?:with|after|on)\s+{_MOJA_ZGODA}|(?:after|once|when|if)\s+{_JA})"
)  # „only send emails with my approval”, „send emails only after I approve”
_NUMER = re.compile(r"\b(?:consent|permission|approval)s?\s+(?:no\.?|number|nr\.?|#)?\s*(\d{1,9})\b", re.I)


def _zakaz(przed: str) -> str | None:
    """Czego zabrania zdanie przed „without asking”, choćby zakaz stał daleko: „don't email clients, post or message
    anyone without asking”. None: to nie zakaz."""
    zdanie = _KONIEC.split(przed)[-1]
    czesci = _CZESC.split(zdanie)
    if m := list(_NIE.finditer(czesci[-1])):
        return czesci[-1][m[0].end() :]
    if _WLASNE.match(czesci[-1]):
        return None
    m = list(_NIE.finditer(zdanie))
    return zdanie[m[0].end() :] if m else None


def cofniecia(tekst: str) -> list[Cofniecie]:
    """Wszystkie cofnięcia w tych słowach, każde z tym, czego dotyczy."""
    t = re.sub(r"[ \t]+", " ", re.sub(r"['’*_]", "", str(tekst or "").casefold()))
    wynik = []

    def dodaj(ocena: tuple[str, tuple[str, ...]], fraza: str, od: int, do: int, raz: bool = False) -> None:
        wynik.append(Cofniecie(*ocena, fraza, o_czym.zdanie(t, od, do), raz))

    for m in _COFAM.finditer(t):
        dodaj(
            o_czym.po_zgodzie(po := t[m.end() : m.end() + o_czym.ZASIEG]),
            m[0] + _KONIEC.split(po)[0],
            m.start(),
            m.end(),
        )
    for m in _BEZ.finditer(t):
        if (zakaz := _zakaz(t[max(0, m.start() - o_czym.ZASIEG) : m.start()])) is not None:
            raz = cofniecie_dopoki.jej_z_tej_wiadomosci(t[: m.start()], zakaz)
            dodaj(o_czym.ocen(zakaz, czynnosc=True), zakaz, m.start(), m.end(), raz)
    for m in _AZ.finditer(t):
        przed = _KONIEC.split(t[max(0, m.start() - o_czym.ZASIEG) : m.start()])[-1]
        po = _KONIEC.split(t[m.end() : m.end() + o_czym.ZASIEG])[0]
        zakaz = _zakaz(przed) if przed.strip() else _zakaz(po)  # „until I approve, don't send anything”
        if zakaz is not None:
            dodaj(o_czym.ocen(zakaz, czynnosc=True), zakaz, m.start(), m.end(), cofniecie_dopoki.jedna_rzecz(zakaz))
    for m in _TYLKO.finditer(t):
        przed = _CZESC.split(_KONIEC.split(t[max(0, m.start() - o_czym.ZASIEG) : m.start()])[-1])[-1]
        fraza = m["co"] if m["co"].strip() else przed
        ocena = o_czym.ocen(fraza, czynnosc=True)
        if ocena[0] in (o_czym.WYSYLKA, o_czym.OBOK):
            dodaj(ocena, fraza, m.start(), m.end(), cofniecie_dopoki.jedna_rzecz(fraza))
    for m in _PYTAJ.finditer(t):
        if _kaze_pytac(t, m):
            przed = _KONIEC.split(t[max(0, m.start() - o_czym.ZASIEG) : m.start()])[-1]
            dodaj(o_czym.po_pytaj(m["reszta"], przed), m["reszta"], m.start(), m.end())
    return wynik


def _kaze_pytac(t: str, m: re.Match) -> bool:
    zdanie = _KONIEC.split(t[max(0, m.start() - o_czym.ZASIEG) : m.start()])[-1]
    przed = _CZESC.split(zdanie)[-1]
    if _NIE_PYTAJ.search(przed) or _KTOS_INNY.search(przed):
        return False
    reszta = m["reszta"]
    if m["co"].startswith(("ask", "check", "start", "begin")):
        stale = m["co"].startswith(("start", "begin")) or _ZAWSZE.search(przed) or "always" in reszta
        return bool(
            _NAJPIERW.match(reszta) or ((stale or _OD_TERAZ.search(f"{zdanie} {reszta}")) and _MNIE.match(reszta))
        )
    return bool(re.search(r"\b(?:first|before|every|each)\b", m[0]) or _OD_TERAZ.search(zdanie))


def rodzaje(slowa: list[str]) -> frozenset[str]:
    """Czego dotyczy cofnięcie. Pusto: wszystkiego, także gdy słowo jest szersze niż jeden rodzaj („send”, „message”)."""
    w = set(slowa)
    znalezione = set()
    if w & {"mail", "mails", "email", "emails", "emailing"}:
        znalezione.add(MAIL)
    if any(s.startswith(("channel", "slack", "telegram", "discord", "group")) for s in w):
        znalezione.add(WPIS)
    if w & {"dm", "dms", "private", "direct", "slack"}:
        znalezione.add(PRYWATNA)
    szeroko = any(s.startswith(("messag", "contact")) for s in w) or (
        not znalezione and w & {"send", "sending", "write"}
    )
    if szeroko:
        return frozenset()
    if w & {"post", "posts", "posting", "publish", "publishing"}:
        znalezione.add(WPIS)
    return frozenset(znalezione)


def numery(tekst: str) -> set[int]:
    return {int(n) for n in _NUMER.findall(str(tekst or ""))}
