"""Po czym widać w treści ofertę, kwotę, umowę, obietnicę i dane osobowe: jedno miejsce dla polskiego i angielskiego.

Po polsku wystarcza samo słowo. Po angielsku „offer”, „quote”, „contract” i „promise” żyją też w zwykłych zdaniach
(„we offer help”, „quote of the day”), więc liczą się dopiero z sąsiednimi słowami. Karta bez powodu to też błąd."""

from __future__ import annotations

import re
from collections.abc import Collection

from openkamil import dane_osob

_KWOTA_EN = r"(?:(?:[$£€]|\b(?:usd|eur|gbp|pln|chf)\s)\s?\d|\d[\d\s.,]{0,20}(?:k\s?)?(?:zł|zl|pln|eur|euros?|usd|gbp|chf|€|\$|£|dollars?|pounds?)(?!\w))"
_ZDANIE = r"[^.!?\n]"  # sąsiednie słowa szukamy w tym samym zdaniu
_DZIEN = (
    r"(?:(?:next|this|the\s+end|end\s+of|early|late|mid)\b|(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|tonight|"
    r"\d|january|february|march|april|may|june|july|august|september|october|november|december)"
)
_WYSYLA = r"(?:send(?:s|ing)?|sent|prepar(?:e|ed|ing)|attach(?:ed|ing)?|submit(?:ted|ting)?|accept(?:ed|ing)?|mak(?:e|ing)|made|here(?:\s+is|'s))"
_W_ZALACZNIKU = (
    r"(?:(?:is|are)\s+)?(?:attached|enclosed|(?:in|as)\s+(?:the\s+|an?\s+)?attachments?)\b"  # „find the quote attached”
)

_OFERTA_PL = (
    r"\b(?:ofert\w*|wycen\w*|cennik\w*|rabat\w*|upust\w*|promocj\w*|proponujemy|cen[aęy]\s+(?:dla|za|wynosi))\b"
)
_OFERTA_EN = (
    # rzeczownik: „our offer”, „offer for Kowalski”, „we sent them the offer”; nie „we offer help” ani „thanks for the offer”
    r"\b(?:our|attached|enclosed|revised|updated|final|price|pricing|commercial|sales|special|formal|new|draft)\s+offers?\b"
    r"(?!\s+(?:help|support|advice))",
    r"(?:^|[\n:;.!?(*_•-]\s*)(?:an?\s+|the\s+)?offers?\s*(?::|(?:for|no\.?|number|nr|valid|includes?)\s|#|\bto\s+(?-i:[A-ZŁŚŻ]))"
    r"(?!\s*(?:help|support)\b)",
    r"\b(?<!thanks for )(?<!thank you for )(?:an?|the|this|my|your)\s+offers?\s+(?:for|no\.?|number|is\s+valid|valid|includes?|"
    r"expires?|covers?|totals?|stands|comes\s+to)\b(?!\s*(?:help|support)\b)",
    rf"\b{_WYSYLA}\s+(?:\w+\s+){{0,2}}(?:an?|the|this|my|your)\s+offers?\b",
    rf"\b(?:offer|quot(?:e|ed|ing)|propos(?:e|ed|al)|estimated?)\b{_ZDANIE}{{0,80}}?{_KWOTA_EN}",
    rf"{_KWOTA_EN}{_ZDANIE}{{0,40}}\b(?:offer|quote|quotation)\b",
    r"\b(?:price|our|attached|enclosed|revised|updated|formal)\s+(?:quotes?|quotations?)\b(?!\s+(?:in|from|by)\b)",
    r"\b(?:quotes?|quotations?)\s+(?:for\s+(?:your\b|\d|(?-i:[A-ZŁŚŻ]))|no\.?\s|number\b|nr\b|#|is\s+valid|valid\b)",
    rf"\b(?:offer|quote|quotation|estimate)s?\s+{_W_ZALACZNIKU}",
    r"\bprice\s*-?\s*lists?\b|\b(?:our|new|updated|attached)\s+pricing\b|\bpricing\s+(?:for|is|attached|below)\b",
    r"\b(?<!average )(?<!avg )prices?\s+(?:for|per)\b",
    rf"\bprices?\s+(?:of|is|are|will\s+be|comes?\s+to)\b{_ZDANIE}{{0,20}}?{_KWOTA_EN}",
    r"\bdiscount(?:s|ed)?\b(?!\s+(?:the|that|this|it)\b)|\d\s?%\s+off\b",
    r"\bpromo(?:\s+codes?)?\b|\bpromotional\s+(?:price|offer|rate)s?\b",
    r"\b(?:sales|special|price|our|new|current|spring|summer|autumn|winter|holiday|christmas)\s+promotions?\b",
    r"\bwe(?:'d\s+like\s+to|\s+would\s+like\s+to|\s+can)?\s+propose\s+(?:an?\s+|the\s+)?(?:\w+\s+)?(?:price|rate|deal|terms|fee)\b",
    r"\b(?:business|commercial|price|sales)\s+proposals?\b|\b(?:cost|price)\s+estimates?\b",
)

_KWOTA_PL = r"\d[\d\s.,]{0,20}(?:zł|zl|pln|eur|euro|usd|€|\$)(?!\w)|\b(?:netto|brutto)\b"
_PROCENT = r"\d+\s?%(?!\s*(?:done|complete\w*|finished|ready|gotow\w*|zrobion\w*|ukończon\w*|wykonan\w*)\b)"  # „50% done” to postęp

_UMOWA_PL = r"\b(?:umow\w*|umów|kontrakt\w*|zlecenie\s+nr|aneks\w*|NDA)\b"
_UMOWA = r"(?:contract|agreement|annex|addendum)s?"
_UMOWA_EN = (
    rf"\b(?:sign|send|sent|attach|draft|review|terminat|renew|extend|cancel|approv|prepar|conclud|enclos)\w*\b{_ZDANIE}{{0,30}}"
    rf"\b(?<!in )(?<!the word ){_UMOWA}\b",
    rf"\b(?:our|attached|enclosed|draft|framework|service|sales|purchase|employment|lease|rental|licen[cs]e|cooperation|"
    rf"binding|final|signed|new)\s+{_UMOWA}\b",
    r"\b(?:the|an?|this|your|my|their|his|her)\s+(?:contract|annex|addendum)s?(?=\s*(?:[,.;:!?\n]|$)|\s+(?:with|for|between|is|"
    r"was|will|goes|go|has|to|ends?|expires?|runs?|starts?|covers?|terms|value|no\.?|number|on|by|and)\b)",
    r"\b(?<!in )agreements?\s+(?:with\s+(?-i:[A-ZŁŚŻ])|for\s+signature|no\.?\s|number\b|nr\b|#|goes\s+out|is\s+(?:signed|ready|valid|attached))",
    rf"(?:^|[\n(*_•-]|\bre:)\s*{_UMOWA}\s*(?::|(?:for|with|no\.?|number|nr)\s|#)",
    rf"\b(?<!in ){_UMOWA}\s+{_W_ZALACZNIKU}",
    r"\bstatement\s+of\s+work\b|\b(?:work|purchase|service|job)\s+order\s+(?:no\.?|number|nr\.?|#)\s*[\w/-]*\d",
)

_OBIETNICA_PL = (
    r"\b(?:gwarant\w*|obiecuj\w*|zobowiązuj\w*|zapewniam\w*|deklaruj\w*|termin\s+realizacji|dostarczymy|"
    r"zrobimy\s+do|(?:\w+letni\w*|\w+miesięczn\w*|lat[a]?|miesi[ęą]c\w*|nasz\w*|pełn\w*)\s+gwarancj\w*|"
    r"gwarancj\w*\s+(?:na\s+)?(?:\d+|\w+\s+(?:lata?|miesi[ęą]c\w*)))\b"
)
_OBIETNICA_EN = (
    # „we promise”, ale „I promise” tylko z czymś, z czego da się rozliczyć: żart „I promise I'll behave” to nie obietnica
    r"\bwe(?:\s+(?:can|will|do|hereby|also|fully))*\s+(?:guarantee|promise|undertake|pledge|warrant|commit\s+to|commit\s+ourselves)\b",
    rf"\bi\s+(?:can\s+|will\s+)?(?:guarantee|promise|commit\s+to)\b{_ZDANIE}{{0,60}}?\b(?:deliver\w*|refunds?|warranty|guarantee|"
    rf"deadline|within\s+\d+|by\s+{_DZIEN})",
    r"\bguaranteed\s+(?:delivery|price|results?|by|until|for|within)\b",
    r"\b(?:money[- ]back|lifetime|full|our|(?:\w+|\d+)[- ](?:year|month|day)s?)\s+(?:guarantees?|warrant(?:y|ies))\b",
    r"\b(?:delivery|deliveries|price|quality|results?)\s+(?:is|are)\s+guaranteed\b",
    r"\bwe(?:'ll|\s+will|\s+shall)\s+(?:deliver|ship)\b",
    rf"\bwe(?:'ll|\s+will|\s+shall)\s+(?:do|finish|complete|have|get|make|send)\b{_ZDANIE}{{0,50}}?\bby\s+{_DZIEN}",
    # „average delivery time: 3 days” w raporcie to pomiar, a nie obietnica
    r"\b(?:delivery|completion)\s+(?:date|deadline)\b",
    r"\b(?<!average )(?<!avg )(?<!mean )(?:delivery|lead|turnaround)\s+time\s*(?::|(?:is|will|of)\b|\d)",
)

_DANE = (
    r"(?<!\d)\d{11}(?!\d)|\bPESEL\b",
    r"\bPL\d{26}\b|(?<!\d)\d{2}(?:\s?\d{4}){6}(?!\d)",
    # numer dowodu („ABC 123456”); „for 250000 users” i „USD 250000” to nie dokument
    r"\b(?!(?:pln|eur|usd|gbp|chf|czk)\b|(?:pln|eur|usd|gbp|chf|czk)\d)(?:(?-i:[A-Z]{3})\s?|[A-Z]{3})\d{6}\b",
    r"\b(?-i:[A-Z]{2})\d{2}\s?(?-i:[A-Z0-9]{4})(?:\s?\d{4}){2,6}(?:\s?\d{1,3})?\b",  # numer konta z innego kraju
    r"\b(?:passport|social\s+security|national\s+insurance|identity\s+card|id\s+card|personal\s+id)\s+(?:no\b|numbers?\b|#)",
    r"\bSSN\b|(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])|\b(?-i:[A-CEGHJ-PR-TW-Z]{2})\s?\d{2}\s?\d{2}\s?\d{2}\s?(?-i:[A-D])\b",
)


def _wzor(*czesci: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{c})" for c in czesci), re.I)


KLASY = {
    "oferta": _wzor(_OFERTA_PL, *_OFERTA_EN),
    "kwota": _wzor(_KWOTA_PL, _KWOTA_EN, r"\b(?:net|gross)\s+(?:price|amount|total|of\s+VAT)\b", _PROCENT),
    "umowa": _wzor(_UMOWA_PL, *_UMOWA_EN),
    "obietnica": _wzor(_OBIETNICA_PL, *_OBIETNICA_EN),
    "dane_osobowe": _wzor(*_DANE),
}


_KONTO = _wzor(_DANE[1], _DANE[3])
_DOKUMENT = _wzor(_DANE[0], _DANE[2], *_DANE[4:])


def dane(tekst: str) -> frozenset[str]:
    """Rodzaje danych osób (`dane_osob`), które widać po samym zapisie: numer konta, PESEL, numer dokumentu."""
    t = str(tekst or "").replace("’", "'")
    pary = ((dane_osob.KONTO, _KONTO), (dane_osob.DOKUMENT, _DOKUMENT))
    return frozenset(k for k, r in pary if r.search(t))


# Obietnica, za którą idą pieniądze albo formalna gwarancja. „Przyjadę ósmego” i „odeślę jutro” to zwykła treść.
_GWARANCJA = _wzor(
    r"\b(?:gwarant\w*|zobowiązuj\w*|(?:\w+letni\w*|\w+miesięczn\w*|lat[a]?|miesi[ęą]c\w*|nasz\w*|pełn\w*)\s+gwarancj\w*|"
    r"gwarancj\w*\s+(?:na\s+)?(?:\d+|\w+\s+(?:lata?|miesi[ęą]c\w*)))\b",
    r"\b(?:i|we)(?:'ll|\s+will)?\s+(?:promise|offer|give|provide)\s+(?:[\w-]+\s+){0,4}(?:guarantee|warranty)\b",
    r"\bwe(?:\s+(?:can|will|do|hereby|also|fully))*\s+(?:guarantee|undertake|pledge|warrant|commit\s+to|commit\s+ourselves)\b",
    rf"\bi\s+(?:can\s+|will\s+)?(?:guarantee|commit\s+to)\b{_ZDANIE}{{0,60}}?\b(?:deliver\w*|refunds?|warranty|deadline)",
    *_OBIETNICA_EN[2:5],
)
_ZAPLATA = _wzor(
    r"\b(?:zap[łl]ac|op[łl]ac|dop[łl]ac|wyp[łl]ac|sp[łl]ac)(?:[ęe]|imy)\b",
    r"\b(?:przelej(?:[ęe]|emy)|przelejemy)\b(?!\s+(?:wod|zup|kaw))",
    r"\b(?:pokryj(?:[ęe]|emy)\s+(?:\w+\s+){0,2}koszt\w*|(?:zwr[óo]c(?:[ęe]|imy)|odda(?:m|my))\s+(?:\w+\s+){0,3}"
    r"(?:pieni[ąa]d\w*|koszt\w*|kwot\w*|kaucj\w*|zaliczk\w*|wp[łl]at\w*|\d[\d\s.,]*(?:z[łl]|pln|eur|usd|€|\$)))",
    r"\b(?:dam|damy|udziel(?:[ęe]|imy))\s+(?:\w+\s+){0,3}zni[żz]k\w*",
    r"\b(?:i|we)(?:'ll|\s+(?:will|shall|agree\s+to|promise\s+to|can))\s+(?:\w+ly\s+)?(?:pay\b(?!\s+(?:attention|a\s+visit))|refund\b|"
    r"reimburse\b|compensate\b|cover\s+(?:\w+\s+){0,2}(?:costs?|expenses?|fees?)\b|waive\b)",
)


def zobowiazanie(tekst: str, znane: Collection[str] = ()) -> bool:
    """Czy ktoś zobowiązuje się tu do pieniędzy albo daje gwarancję. `znane`: klasy tej treści, także od modelu."""
    t = str(tekst or "").replace("’", "'")
    if _GWARANCJA.search(t) or _ZAPLATA.search(t):
        return True
    return "obietnica" in {*znane, *klasy(t)} and bool(KLASY["kwota"].search(t))


# Zobowiązanie, które powstaje przez samo napisanie: ktoś przyjmuje ofertę, zamawia, podpisuje umowę, obiecuje zapłatę
# albo gwarancję w imieniu piszących. „Klient zaakceptował ofertę” i „umowa na 500 zł” w raporcie to tylko wzmianki.
_O_CO = (
    r"(?:ofert|wycen|cen[ęey]|kosztorys|zam[óo]wieni|um[óo]w|aneks|kontrakt|warunk|propozycj|kwot|"
    r"\d[\d\s.,]*\s?(?:z[łl]|pln|eur|usd|€|\$))"
)
_O_CO_EN = r"(?:offer|quot(?:e|ation)|price|estimate|order|contract|agreement|terms|proposal|[$£€]\s?\d|\d[\d,.]*\s?(?:pln|eur|usd|gbp))"
_PRZYJMUJE = _wzor(
    rf"\b(?:akceptuj|przyjmuj)(?:ę|e|emy)\b{_ZDANIE}{{0,60}}?\b{_O_CO}",
    rf"\b(?:zgadzam(?:y)?\s+si[ęe]\s+na|potwierdzam(?:y)?|zlecam(?:y)?)\b{_ZDANIE}{{0,60}}?\b{_O_CO}",
    r"\bzamawiam(?:y)?\b|\bsk[łl]adam(?:y)?\s+(?:\w+\s+){0,2}zam[óo]wieni",
    rf"\b(?:podpisuj(?:ę|e|emy)|zawieram(?:y)?)\b{_ZDANIE}{{0,40}}?\b(?:um[óo]w|aneks|kontrakt)",
    r"\b(?:zobowi[ąa]zuj|gwarantuj)(?:ę|e|emy)\b|"
    r"\b(?:daj(?:ę|e|emy)|damy|udziel(?:am|amy|imy)|obiecuj(?:ę|e|emy)|zapewniam(?:y)?)\s+(?:\w+\s+){0,3}gwarancj",
    rf"\b(?:i|we)(?:'ll|\s+(?:will|hereby|shall))?\s+(?:accept|agree\s+to|confirm|approve)\b{_ZDANIE}{{0,60}}?{_O_CO_EN}",
    r"\b(?:i|we)(?:'d\s+like\s+to|\s+hereby|\s+would\s+like\s+to|(?:'ll|\s+will))?\s+(?:order|place\s+an\s+order)\b",
    r"\b(?:i\s+am|i'm|we\s+are|we're)\s+(?:ordering|placing\s+an\s+order)\b",
    r"\b(?:i|we)(?:\s+hereby|\s+are|\s+am|'re|'m)?\s+(?:sign|signing|enter\s+into|entering\s+into)\s+(?:\w+\s+){0,4}(?:contract|agreement|annex)",
    r"\b(?:i|we)(?:'ll|\s+will)?\s+(?:promise|offer|give|provide)\s+(?:[\w-]+\s+){0,4}(?:guarantee|warranty)\b",
    r"\bwe(?:\s+(?:can|will|do|hereby|also|fully))*\s+(?:guarantee|undertake|warrant|commit\s+to|commit\s+ourselves)\b",
)
_NIE_PRZED = re.compile(r"(?:\b(?:nie|not|never|don't|czy|jeśli|jesli|gdy|if|whether)\s+(?:\w+\s+)?)$", re.I)


def nowe_zobowiazanie(tekst: str) -> bool:
    """Czy ta treść sama zobowiązuje piszących: przyjęcie oferty, umowa, zamówienie, zapłata albo gwarancja. Pytanie,
    przeczenie i relacja o cudzej decyzji nie."""
    t = str(tekst or "").replace("’", "'")
    for wzor in (_PRZYJMUJE, _ZAPLATA):
        for m in wzor.finditer(t):
            koniec = re.search(r"[.!?\n]", t[m.end() :])
            if not (koniec and koniec[0] == "?") and not _NIE_PRZED.search(t[: m.start()]):
                return True
    return False


_HASLO = re.compile(
    r"(?<!\w)(?:has[łl][oa]|password|passwd|passcode|pin)(?!\w)[^\n:=]{0,40}(?:[:=]|\s(?:to|is)\s)\s*[„\"']?(?=\S*[\d!@#$%^&*])[^\s,]{4,}",
    re.I,
)


def haslo(tekst: str) -> bool:
    """Wartość hasła, PIN-u albo klucza w treści, a nie samo słowo: „hasło do panelu: Zima2026!”."""
    from openkamil import formularz

    return bool(_HASLO.search(str(tekst or ""))) or formularz.sekret(tekst)


def klasy(tekst: str) -> frozenset[str]:
    t = str(tekst or "").replace("’", "'")
    return frozenset(k for k, r in KLASY.items() if r.search(t))
