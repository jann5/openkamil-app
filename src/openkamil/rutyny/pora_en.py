"""Pora po angielsku („every day at 9”, „on Mondays at 9:30 am”, „tomorrow at 10”, „in 15 minutes”).

`po_polsku()` zamienia angielskie słowa człowieka na tę samą porę po polsku, więc wszystkie zasady (najkrótszy odstęp,
godzina domyślna, zmiana czasu, termin w przeszłości) zostają w jednym miejscu, w `pora.py`. `opis()` mówi porę po
angielsku w oknie. Tekst z polską porą zostaje nietknięty: człowiek może pisać w obu językach."""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openkamil.rutyny.pora import Pora

DNI = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MIESIACE = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip

_W_DZIEN = ("poniedziałek", "wtorek", "środę", "czwartek", "piątek", "sobotę", "niedzielę")
_W_DNI = ("poniedziałki", "wtorki", "środy", "czwartki", "piątki", "soboty", "niedziele")
_OD_DO = ("poniedziałku", "wtorku", "środy", "czwartku", "piątku", "soboty", "niedzieli")
_SKROTY = {"mon": 0, "tue": 1, "tues": 1, "wed": 2, "weds": 2, "thu": 3, "thur": 3, "thurs": 3, "fri": 4, "sat": 5,
           "sun": 6}  # fmt: skip
_LICZBY = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45,
    "sixty": 60, "ninety": 90,
}  # fmt: skip
_KTORY = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
    "tenth": 10, "fifteenth": 15, "twentieth": 20,
}  # fmt: skip

# Tekst z polską porą czyta `pora.py`; tu nic nie zmieniamy („daily o 9” to dalej polskie „o 9”).
_POLSKI = re.compile(
    r"[ąćęłńóśźż]|\b(?:o\s+(?:godz\w*\.?\s+)?\d|co\s+(?:\d|dzien|tydzien|tygodni|miesiac|godzin|minut|rano|wiecz|drug)|"
    r"za\s+(?:\d|godzin|kwadrans|pol|tydzien|minut)|codzien|jutr|pojutrze|dzisiaj|dzis\b|kazd|dni\s+robocze|miesiaca|"
    r"wieczorem|poludni|poniedzial|wtor(?:ek|k)|srod[aey]\b|czwart(?:ek|k)|piat(?:ek|k)|sobot|niedziel)"
)

_LICZBA = r"(?:\d{1,3}|" + "|".join(sorted(_LICZBY, key=len, reverse=True)) + r")"
_PELNE = "|".join(d.lower() for d in DNI)
_DOWOLNY = _PELNE + "|" + "|".join(sorted(_SKROTY, key=len, reverse=True))
_I = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)(?:on\s+)?"
_NUMER = r"(?:(?P<nr>\d{1,2})(?:st|nd|rd|th)?|(?P<ktory>" + "|".join(_KTORY) + r"))"
_MIESIAC = r"(?P<mies>" + "|".join(rf"{m.lower()[:3]}(?:{m.lower()[3:]})?" for m in MIESIACE) + r"|sept)\.?"
_ROK = r"(?:,?\s+(?P<rok>20\d{2}))?"
_TEGO_MIESIACA = r"(?:(?:the|each|every|this|next)\s+)?month\b"
# „daily”, „weekly” to pora tylko jako przysłówek: „weekly report” to nazwa raportu.
_PRZYSLOWEK = r"(?=\s*(?:$|[,.;:!]|at\b|on\b|in\s+the\b|@))"

_NIEOBSLUGIWANE = re.compile(
    rf"\bevery\s+(?:other|second|third|fourth|{_LICZBA}(?<!\ba)(?<!\ban)(?<!\bone)(?<!\b1))\s+"
    rf"(?:days?|weeks?|months?|weekdays?|(?:{_DOWOLNY})s?)\b"
    r"|\b(?:bi-?weekly|fortnightly|bi-?monthly|every\s+fortnight|quarterly|every\s+quarter|yearly|annually|every\s+year)\b"
    rf"|\b(?:twice|{_LICZBA}\s+times)\s+(?:a|per|every)\s+(?:day|week|month)\b"
    rf"|\b(?:first|second|third|fourth|last|\d(?:st|nd|rd|th))\s+(?:{_DOWOLNY})\s+(?:of|in|every|each)\b"
)
# Co drugi tydzień umiemy. „biweekly” zostaje poza tym: znaczy też dwa razy w tygodniu.
_CO_DWA = re.compile(
    r"\b(?P<tydzien>every\s+(?:other|second|two|2)\s+weeks?|fortnightly|every\s+fortnight)\b"
    rf"|\bevery\s+other\s+(?=(?:{_DOWOLNY})s?\b(?!\s+of\b))"
)
# Wyjątki („except Sundays”) przechodzą na polskie „oprócz …”; nie mogą zostać dniem uruchomienia.
_OPROCZ = re.compile(
    rf"\b(?:except|excluding|apart\s+from|other\s+than|but\s+not)\s+(?:on\s+)?(?:the\s+)?"
    rf"(?P<co>(?:weekends?|(?:{_PELNE})s?)(?:{_I}(?:weekends?|(?:{_PELNE})s?))*)\b"
)
# „not on weekends”, „skip Fridays”: tylko liczba mnoga i weekendy, bo „not on Friday” to jeden dzień. Po przecinku
# bez „on”: w „not on Mondays, on Tuesdays” wtorki to nowy dzień.
_MNOGIE_DNI = rf"(?:weekends?|(?:{_PELNE})s)"
_NIE_W = re.compile(
    r"\b(?:(?:do\s+not|don'?t|never)(?:\s+(?:send|run|do|post|write|remind)(?:\s+(?:it|me|this|that|them))?)?"
    r"|not|no|skip(?:ping)?|without)\s+(?:on\s+)?(?:the\s+)?"
    rf"(?P<co>{_MNOGIE_DNI}(?:(?:\s*,\s*|\s+(?:and|or|nor)\s+(?:on\s+)?|\s*&\s*){_MNOGIE_DNI})*)\b"
    r"|\b(?P<wolne>weekends)\s+(?:off|excluded)\b"
)
# Dwie godziny naraz i dzień roboczy miesiąca: rutyna tego nie zrobi.
_NIE_UMIEMY = re.compile(
    r"\bat\s+\d{1,2}(?::\d\d)?\s*(?:[ap]\.?m\.?)?\s*(?:and|&)\s*(?:at\s+)?\d{1,2}(?::\d\d)?\s*(?:[ap]\.?m\b|(?=$|[,;!?]))"
    r"|\b(?:business|working)\s+day\s+of\b"
)
_TYLKO_CZASEM = re.compile(r"\bfrom\s+\d.*\bto\s+\d|\bbetween\b|\bweekdays?\b|\bworking\s+hours\b")
_GODZINA = re.compile(
    r"(?:(?:\bat|@)\s*(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?(?![\d%:/])(?:\s*(?P<ap>[ap])\.?\s?m\b\.?)?"
    r"|\b(?P<h2>\d{1,2})(?:[:.](?P<m2>\d{2}))?\s*(?P<ap2>[ap])\.?\s?m\b\.?"
    r"|\bat\s+(?P<hs>one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b(?:\s*(?P<ap3>[ap])\.?\s?m\b\.?)?)"
    r"(?:\s*o['’]?clock)?(?:\s+(?P<pora>in\s+the\s+(?:morning|afternoon|evening)|at\s+night))?"
)


def _godzina(t: str) -> str:
    """„ o 9:30” albo pusty tekst, gdy człowiek nie podał godziny (wtedy decyduje `pora.py`)."""
    if re.search(r"\b(?:at|by)\s+(?:noon|midday)\b", t):
        return " o 12:00"
    if re.search(r"\bat\s+midnight\b", t):
        return " o 0:00"
    m = _GODZINA.search(t)
    if not m:
        if re.search(r"\b(?:tonight|evenings?|every\s+night|nightly)\b", t):
            return " wieczorem"
        return " po południu" if re.search(r"\b(?:every|each|this|tomorrow|day)\s+afternoon\b", t) else ""
    h = int(m["h"] or m["h2"] or _LICZBY[m["hs"]])
    minuta = int(m["m"] or m["m2"] or 0)
    ap, pora = m["ap"] or m["ap2"] or m["ap3"], m["pora"] or ""
    if ap:
        h = h % 12 + (12 if ap == "p" else 0) if h <= 12 else h
    elif "night" in pora:
        h = 0 if h == 12 else h + 12 if 6 <= h < 12 else h
    elif "morning" not in pora and h < 12:
        po_poludniu = pora or re.search(r"\b(?:tonight|(?:every|each|this|tomorrow|day)\s+(?:evening|afternoon))\b", t)
        h += 12 if po_poludniu else 0
    # „3 am”, „at night”, „03:00”: zero z przodu mówi w `pora.py`, że to naprawdę noc albo świt.
    noc = ap or "morning" in pora or "night" in pora or (m["h"] or m["h2"] or "").startswith("0")
    if noc and h < 7:
        return f" o {h:02d}:{minuta:02d}"
    # Bez minut bez dwukropka: „at 3” to nie zapis 24-godzinny „3:00”.
    return f" o {h}:{minuta:02d}" if m["m"] or m["m2"] else f" o {h}"


def _dzien(slowo: str) -> int:
    slowo = slowo.removesuffix("s") if slowo.removesuffix("s") in _PELNE.split("|") else slowo
    pelne = _PELNE.split("|")
    return pelne.index(slowo) if slowo in pelne else _SKROTY[slowo]


def _powtarzalne_dni(t: str) -> list[int]:
    lista = rf"(?:{_DOWOLNY})s?\b(?:{_I}(?:{_DOWOLNY})s?\b)*"
    mnogie = rf"(?:{_PELNE})s\b(?:{_I}(?:{_PELNE})s?\b)*"
    wzory = [rf"\b(?:every|each)\s+(?:single\s+)?(?P<l>{lista})", rf"\b(?P<l>{mnogie})"]
    if re.search(rf"\b(?:(?:every|each|a|per)\s+week\b|weekly{_PRZYSLOWEK})", t):
        wzory.append(rf"\bon\s+(?P<l>{lista})")
    for w in wzory:
        if m := re.search(w, t):
            return sorted({_dzien(x) for x in re.findall(rf"\b(?:{_DOWOLNY})s?\b", m["l"])})
    return []


def _zakres(t: str) -> str | None:
    """„from Monday to Saturday” jako „od poniedziałku do soboty”. Zakres z treści („every Friday, sales from Monday
    to Saturday”) i przeniesienie („move it from Monday to Saturday”) to nie pora."""
    m = re.search(
        rf"(?:\bfrom\s+)?(?<![\w-])(?P<od>{_DOWOLNY})s?(?:\s+(?:to|through|thru|until|till)\s+|\s*[-–—]\s*)"
        rf"(?P<do>{_DOWOLNY})s?\b",
        t,
    )
    if not m:
        return None
    przed, po = t[: m.start()], t[m.end() :]
    if re.search(r"\b(?:move|change|switch|shift|reschedule)\b", przed):
        return None
    if re.search(rf"\b(?:every|each)\s+(?:{_PELNE})\b|\b(?:{_PELNE})s\b", f"{przed} | {po}"):
        return None
    w_miejscu = not przed.strip() or re.match(r"\s*(?:at\b|@)", po)
    w_miejscu = w_miejscu or re.search(
        r"(?:\bat\s+[\d:.]+\s*(?:[ap]\.?m\.?)?|\bevery(?:\s+(?:day|week))?|\bdaily|\bweekly|\bremind\s+me),?\s*$", przed
    )
    return f"od {_OD_DO[_dzien(m['od'])]} do {_OD_DO[_dzien(m['do'])]}" if w_miejscu else None


_ROBOCZE = (
    r"(?:(?:weekdays?|(?:working|business|week)\s+days?|workdays?)\b"
    r"|mon(?:day)?s?\s*(?:to|through|thru|until|-|–)\s*fri(?:day)?s?\b)"
)
_WOLNE = r"(?:(?:saturday|sunday|weekend)s?|sat|sun)\b"
_ROBOCZE_I = (  # „weekdays and saturdays”, „on weekends and weekdays”
    re.compile(
        rf"\b{_ROBOCZE}(?:\s+at\s+[\d:.]+\s*(?:[ap]\.?m\.?)?)?(?:\s*,\s*(?:and\s+)?|\s+(?:and|plus)\s+|\s*&\s*)"
        rf"(?:also\s+)?(?:(?:on|every)\s+)?(?P<inne>{_WOLNE}(?:{_I}{_WOLNE})*)"
    ),
    re.compile(rf"\b(?P<inne>{_WOLNE}(?:{_I}{_WOLNE})*){_I}(?:every\s+)?{_ROBOCZE}"),
)


def _robocze_i_inne(t: str) -> str:
    """Pusty tekst: dwie różne godziny, czyli dwa zadania."""
    for wzor in _ROBOCZE_I:
        if not (m := wzor.search(t)):
            continue
        if len(set(re.findall(r"\bat\s+(\d[\d:.]*\s*(?:[ap]\.?m\.?)?)", t))) > 1:
            return ""
        dni = []
        for x in re.findall(rf"\b{_WOLNE}", m["inne"]):
            dni += ["w weekendy"] if x.startswith("weekend") else [f"w {_W_DNI[_dzien(x)]}"]
        return "w dni robocze i " + " i ".join(dni)
    return "w dni robocze"


def _powtarzalnie(t: str) -> str | None:
    if re.search(rf"\b(?:every|each)\s+(?:single\s+)?hour\b|\bhourly{_PRZYSLOWEK}", t):
        return "co godzinę"
    if re.search(r"\bevery\s+half\s+(?:an\s+)?hour\b", t):
        return "co 30 minut"
    if re.search(r"\bevery\s+quarter\s+(?:of\s+an\s+)?hour\b", t):
        return "co 15 minut"
    if m := re.search(rf"\bevery\s+(?P<n>{_LICZBA})\s*(?P<j>min(?:ute)?s?|hours?|hrs?)\b", t):
        return f"co {_liczba(m['n'])} {'minut' if m['j'].startswith('m') else 'godzin'}"
    if re.search(
        r"\b(?:every|each|on)\s+(?:all\s+)?(?:weekdays?|(?:working|business|week)\s+days?|workdays?)\b|\bweekdays\b"
        r"|\bmon(?:day)?s?\s*(?:to|through|thru|until|-|–)\s*fri(?:day)?s?\b",
        t,
    ):
        return _robocze_i_inne(t)
    if zakres := _zakres(t):
        return zakres
    if re.search(r"\b(?:every|each|on)\s+(?:the\s+)?weekends?\b", t):
        return "w soboty i niedziele"
    kazdego = " każdego" if re.search(r"\b(?:each|every|monthly)\b", t) else ""
    if m := re.search(rf"\b(?:(?P<n>{_LICZBA})\s+)?days?\s+before\s+(?:the\s+)?end\s+of\s+{_TEGO_MIESIACA}", t):
        return f"{_liczba(m['n']) if m['n'] else 1} dni przed końcem{kazdego} miesiąca"
    if re.search(rf"\b(?:second[\s-]+to[\s-]+last|penultimate)\s+day\s+of\s+{_TEGO_MIESIACA}", t):
        return f"przedostatniego dnia{kazdego} miesiąca"
    if re.search(
        rf"\b(?:middle\s+of|mid[\s-]|last\s+week\s+of|before\s+the\s+end\s+of|(?:towards?|near)\s+the\s+end\s+of)\s*"
        rf"{_TEGO_MIESIACA}",
        t,
    ):
        return ""  # miejsce w miesiącu, którego nie umiemy: lepiej dopytać niż ustawić 1. dzień
    if re.search(r"\blast\s+day\s+of\s+(?:the|each|every)\s+month\b|\bend\s+of\s+(?:each|every)\s+month\b", t):
        return "ostatniego dnia miesiąca"
    co_miesiac = rf"\b(?:(?:every|each|a|per)\s+month\b|monthly{_PRZYSLOWEK})"
    m = re.search(rf"\b{_NUMER}\s+(?:day\s+)?of\s+(?:the|each|every)\s+month\b", t)
    if m is None and re.search(co_miesiac, t):
        m = re.search(rf"\bon\s+(?:the\s+)?{_NUMER}\b(?!\s*(?:[ap]\.?m|[:.]\d))", t)
    if m:
        return f"{m['nr'] or _KTORY[m['ktory']]}. dnia miesiąca"
    if re.search(rf"{co_miesiac}|\b(?:start|beginning)\s+of\s+(?:each|every)\s+month\b", t):
        return "co miesiąc"
    if dni := _powtarzalne_dni(t):
        return "w " + " i ".join(_W_DNI[d] for d in dni)
    if re.search(rf"\b(?:(?:every|each)\s+week\b|once\s+(?:a|per)\s+week\b|weekly{_PRZYSLOWEK})", t):
        return "co tydzień"
    if re.search(
        r"\b(?:every|each)\s+(?:single\s+)?(?:day|morning|afternoon|evening|night)\b|\beveryday\s+at\b"
        rf"|\bonce\s+(?:a|per)\s+day\b|\b(?:daily|nightly){_PRZYSLOWEK}",
        t,
    ):
        return "codziennie"
    return None


def _liczba(n: str) -> int:
    return int(n) if n.isdigit() else _LICZBY[n]


def _za_ile(t: str) -> str | None:
    # „within an hour”, „in the next 10 minutes” to to samo co „in …”.
    t = re.sub(r"\b(?:with)?in\s+the\s+next\s+(?=half\b|hour\b|quarter\b|\d|" + "|".join(_LICZBY) + r"\b)", "in ", t)
    t = re.sub(r"\bwithin\s+", "in ", t)
    t = re.sub(r"\bin\s+(?=hour\b)", "in an ", t)
    if re.search(r"\bin\s+(?:an\s+hour\s+and\s+a\s+half|(?:one|1)\s+and\s+a\s+half\s+hours?)\b", t):
        return "za 90 minut"
    if re.search(r"\bin\s+(?:about\s+)?half\s+(?:an\s+)?hour\b", t):
        return "za 30 minut"
    if re.search(r"\bin\s+(?:a\s+)?quarter\s+of\s+an\s+hour\b", t):
        return "za 15 minut"
    m = re.search(rf"\bin\s+(?:about\s+)?(?P<n>{_LICZBA})\s*(?P<j>min(?:ute)?s?|hours?|hrs?)\b", t)
    return f"za {_liczba(m['n'])} {'minut' if m['j'].startswith('m') else 'godzin'}" if m else None


def _data(t: str) -> str | None:
    """Dzień jako „18.12” albo „18.12.2027”; pusty tekst, gdy kolejność dnia i miesiąca jest niejasna („5/6”)."""
    if m := re.search(r"\b(?P<rok>20\d{2})-(?P<mies>\d{2})-(?P<nr>\d{2})\b", t):
        return f"{int(m['nr'])}.{int(m['mies'])}.{m['rok']}"
    if m := re.search(r"\b(?:on|by)\s+(?P<a>\d{1,2})/(?P<b>\d{1,2})(?:/(?P<rok>20\d{2}))?\b", t):
        a, b = int(m["a"]), int(m["b"])
        if a == b or (a > 12) != (b > 12):
            dzien, miesiac = (a, b) if a > 12 else (b, a)
            return f"{dzien}.{miesiac}" + (f".{m['rok']}" if m["rok"] else "")
        return ""
    if m := re.search(r"\bon\s+(?P<d>\d{1,2}\.\d{1,2}(?:\.20\d{2})?)\b(?!\s*[ap]\.?m)", t):
        return m["d"]
    # Bez „on” tylko obok angielskiej godziny; bez roku tylko na początku: „python 3.12 at 10” to nie 3 grudnia.
    if m := re.search(r"\b\d{1,2}\.\d{1,2}\.20\d{2}\b|^\d{1,2}\.(?:0?[1-9]|1[0-2])(?=,?\s+at\b)", t):
        return m[0] if _godzina(t) else None
    dzien = r"(?P<nr>\d{1,2})(?:st|nd|rd|th)?\b"
    for w in (rf"\b{_MIESIAC}\s+(?:the\s+)?{dzien}(?!:){_ROK}", rf"\b{dzien}\s+(?:of\s+)?{_MIESIAC}(?![a-z]){_ROK}"):
        if m := re.search(w, t):
            miesiac = [x.lower()[:3] for x in MIESIACE].index(m["mies"][:3]) + 1
            return f"{m['nr']}.{miesiac}" + (f".{m['rok']}" if m["rok"] else "")
    return None


def _jednorazowo(t: str) -> str | None:
    if za := _za_ile(t):
        return za
    if re.search(r"\bday\s+after\s+tomorrow\b", t):
        return "pojutrze"
    if re.search(r"\btomorrow\b", t):
        return "jutro"
    if re.search(r"\b(?:today|tonight|this\s+(?:morning|afternoon|evening))\b", t):
        return "dziś"
    if m := re.search(rf"\bin\s+(?P<n>{_LICZBA})\s+(?P<j>days?|weeks?)\b", t):
        return f"za {_liczba(m['n'])} {'dni' if m['j'].startswith('d') else 'tygodni'}"
    if (d := _data(t)) is not None:
        return d
    if m := re.search(rf"\b(?P<ktory>on|this|next|by)\s+(?P<d>{_DOWOLNY})\b|\b(?P<sam>{_PELNE})\b", t):
        dzien = _W_DZIEN[_dzien(m["d"] or m["sam"])]
        return f"następny {dzien}" if m["ktory"] == "next" else f"w {dzien}"
    return None


def po_polsku(tekst: str) -> str | None:
    """Ta sama pora po polsku. None: w tekście nie ma angielskiej pory. Pusty tekst: jest, ale takiej nie umiemy
    („every other week”), więc lepiej powiedzieć to człowiekowi, niż ustawić coś podobnego."""
    from openkamil.rutyny.pora import DNI as rdzen_dni

    t = " ".join(tekst.lower().replace("’", "'").split())
    if _POLSKI.search(t):
        return None
    t, co_dwa = _CO_DWA.subn(lambda m: "every week" if m["tydzien"] else "every ", t)
    if _NIEOBSLUGIWANE.search(t) or _NIE_UMIEMY.search(t):
        return ""
    wyjete = [m["co"] for m in _OPROCZ.finditer(t)] + [m["co"] or m["wolne"] for m in _NIE_W.finditer(t)]
    wyjatek = ""
    if wyjete:
        dni = [
            "weekendów" if x.startswith("weekend") else rdzen_dni[_dzien(x)]
            for x in re.findall(rf"\b(?:weekends?|(?:{_PELNE})s?)\b", " ".join(wyjete))
        ]
        wyjatek, t = " oprócz " + " i ".join(dni), _NIE_W.sub(" ", _OPROCZ.sub(" ", t))
    godzina = _godzina(t)
    stale = _powtarzalnie(t)
    if co_dwa:
        # „every other week on Monday”: dzień po „on” liczy się jak przy „every week on Monday”.
        if stale == "co tydzień":
            return "co dwa tygodnie" + godzina
        return f"co dwa tygodnie {stale}{godzina}" if stale and stale.startswith("w ") else ""
    if stale:
        if stale.startswith("co ") and stale.endswith(("minut", "godzin", "godzinę")):
            return "" if wyjatek or _TYLKO_CZASEM.search(t) else stale
        return stale + godzina + wyjatek
    raz = _jednorazowo(t)
    if raz is None:
        return (godzina + wyjatek).strip() or None
    if not raz or raz.endswith(("minut", "godzin")):
        return raz
    return raz + godzina


def opis(p: Pora) -> str:
    from openkamil.rutyny import pora as rdzen

    if p.rodzaj == rdzen.JEDNORAZOWO:
        d = date.fromisoformat(p.data)
        return f"on {DNI[d.weekday()][:3]}, {d.day} {MIESIACE[d.month - 1][:3]} at {p.godz}"
    if p.rodzaj == rdzen.CODZIENNIE:
        return z_godzina("every day", o_ktorej(p))
    if p.rodzaj == rdzen.DNI_ROBOCZE:
        return z_godzina("on weekdays", o_ktorej(p))
    if p.rodzaj == rdzen.TYGODNIOWO:
        dni = [DNI[d] + "s" for d in sorted(p.dni)]
        lista = dni[0] if len(dni) == 1 else ", ".join(dni[:-1]) + " and " + dni[-1]
        return z_godzina(f"every other week on {lista}" if p.co_dwa else f"on {lista}", o_ktorej(p))
    if p.rodzaj == rdzen.MIESIECZNIE:
        if p.dzien < rdzen.OSTATNI:
            przed = "1 day" if p.dzien == -2 else f"{-p.dzien - 1} days"
            return z_godzina(f"{przed} before the end of every month", o_ktorej(p))
        dzien = "last day" if p.dzien == rdzen.OSTATNI else f"{_ty(p.dzien)}"
        return z_godzina(f"on the {dzien} of every month", o_ktorej(p))
    return co_ile(p.co)


def co_ile(minuty: int) -> str:
    if minuty % 60:
        return f"every {minuty} minutes"
    return "every hour" if minuty == 60 else f"every {minuty // 60} hours"


def o_ktorej(p: Pora) -> str:
    from openkamil.rutyny import pora as rdzen

    if not p.godziny:
        return f"at {p.godz}"
    slowa = [f"{h}:{m:02d}" for h, m in p.godziny]
    if okno := rdzen.rowny_krok(p.godziny):
        krok, (h, m), (do_h, do_m) = okno
        return f"{co_ile(krok)} from {h}:{m:02d} to {do_h}:{do_m:02d}"
    return "at " + ", ".join(slowa[:-1]) + " and " + slowa[-1]


def z_godzina(dni: str, o: str) -> str:
    """„every day at 9:00”, ale „every 2 hours from 8:00 to 16:00 every day”."""
    return f"{dni} {o}" if o.startswith("at ") else f"{o} {dni}"


def _ty(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
