"""Czy słowa osoby pozwalają zapisać coś u wspólnego specjalisty.

To, co osoba pisze Kamilowi prywatnie, zostaje u niej. Wspólnego specjalistę czyta cały zespół, więc zapis u niego z
rozmowy prywatnej albo zamkniętej idzie dopiero, gdy osoba sama o to prosi: każe mu coś zapamiętać albo się zmienić,
każe coś u niego zapisać albo mówi wprost, że to dla zespołu (dla_zespolu.py). Decydują jej słowa, nie model. Sama nazwa na początku
(„Księgowość: policz mi netto z mojej pensji”) to zlecenie pracy, nie zgoda na zapis. „Ania z księgowości ma…” to nie
prośba do specjalisty „Księgowość”, a prośba sprzed kilku wiadomości nie obejmuje tego, co osoba napisała później."""

from __future__ import annotations

import re
from collections.abc import Iterable

from openkamil import dla_zespolu, pamiec, pamiec_tekst, specjalisci
from openkamil.pamiec import Gdzie
from openkamil.specjalisci import Widok

TAK, ZAPYTAJ, NIE = "tak", "zapytaj", "nie"

# Coś zostaje u nazwanego specjalisty albo zmienia się on sam: „dopisz Księgowości…”, „popraw Księgowość”.
_ZAPISUJE = re.compile(
    r"zapamiet(?:aj|ac)|zapisz|zapisac|zanotuj|wpisz|dopisz|dopisac|dodaj|dodac|dorzuc|ustaw|zmien|popraw|uzupelnij"
    r"|zaktualizuj|naucz|remember|note|save|write|add|put|teach|update|change"
)
# Te słowa każą mu coś wiedzieć albo coś zrobić; rozstrzyga to, co stoi za nazwą.
_MOWI = re.compile(r"przekaz|powiedz|niech|tell|let")
_MA = re.compile(r"ma|musi|powinn[ay]|powinien|niech|should|must|has|needs?")
_WIE = re.compile(
    r"wie|wiedziala?|wiedziec|zna|znac|(?:za)?pamieta[cl]?a?|zapisze|zapisac|zanotuje|zanotowac|nauczy|nauczyc"
    r"|zawsze|nigdy|know|remember|note|learn|always|never"
)
_ZE = frozenset(("ze", "iz", "that"))
_NIE_DO_NIEGO = frozenset("ze z ze o that from about".split())  # „zapisz, że Ania z księgowości…”
_ZGODA = frozenset("tak jasne ok okej dobra dobrze zgoda pewnie yes yep sure please prosze poprosze".split())
_W_CUDZYSLOWIE = re.compile(r"[„\"“«*_]+([^„”\"“«»*_\n]{1,45})[”\"“»*_]+")
MAX_ODSTEP = 4  # słowa między „dopisz” a nazwą

# Prośba o zapamiętanie albo zmianę, gdy wiadomo już, do kogo osoba mówi. Zwykłe polecenia pracy („zapisz fakturę w
# folderze”, „popraw wyliczenie”, „dodaj, że odchodzę w marcu”) nią nie są. Tekst bez ogonków, małymi literami.
_POCZATEK = r"\A(?:(?:prosze|please|i|and|a|hej|hi)\b,? )?"
_SWOJE = (
    r"(?:swoj\w*|swe|twoj\w*|your) (?:\w+ )?(?:instrukcj|zasad|regul|rol|wiedz|pamie|nazw|opis|umiejetn|styl|ton|sposob"
    r"|notat|instruction|rule|role|knowledge|memory|name|description|skill|tone|style|note)\w*"
)
_O_ZAPIS = re.compile(
    r"\bzapamieta(?:j|c)\b|\bnaucz sie\b|\bmasz (?:wiedziec|pamietac)\b|\bzebys (?:wiedzial|pamietal|zapamietal)\w*"
    r"|\byou should (?:know|remember)\b"
    r"|\b(?:zapisz|zanotuj|save|note)(?: (?:mi|to|tez|prosze|it|this|down))*,? (?:ze|that)\b"
    r"|\b(?:zapisz|zanotuj|dopisz|dodaj|wpisz)(?: (?:to|tez|prosze))* sobie\b"
    r"|\b(?:zapisz|zanotuj|dopisz|dodaj|wpisz|save|note|write|add|put)\b[^.!?\n]{0,80}? (?:do|w|to|in|into) "
    rf"(?:wiedzy|pamieci|memory|knowledge|{_SWOJE})\b"
    r"|\b(?:zmien|popraw|zaktualizuj|uzupelnij|ustaw|usun|skroc|change|update|edit|set|fix|rewrite)(?: \w+){0,2}? "
    rf"(?:{_SWOJE}|(?:instrukcje|wiedze|instructions?|knowledge)(?=\s*(?:$|[,.;]| na\b| tak\b| zeby\b| to\b| so\b)))"
    # W środku zdania to zwykle wskazówka do tej jednej pracy: „policz netto, pamiętaj, że mam dwoje dzieci”.
    rf"|{_POCZATEK}(?:pamietaj(?! o\b)|zanotuj(?! (?:\w+ ){{0,3}}(?:w|we|do) )|wiedz,? ze|remember|learn)\b"
)
_NIE_PROSI = re.compile(
    r"\b(?:nie|not|never|don.?t)(?: \w+){0,2}? (?:zapamieta[jc]|zapisz|zapisac|zanotuj|dopisz|dodaj|wpisz|remember|save|note)\b"
)
_ODTAD = re.compile(
    r"(?:\A(?:(?:prosze|please|i|and|a|hej|hi)\b,? )?|\b(?:i|oraz|and) )"
    r"(?:zawsze|nigdy|od (?:teraz|dzis|dzisiaj|jutra)|na (?:przyszlosc|stale)|nastepnym razem|za kazdym razem"
    r"|always|never|from now on|going forward|in (?:the )?future|next time|every time)\b,? *(?:nie )?(?P<dalej>\w*)"
)
# „Od jutra jestem na urlopie, ile mi zostało?” mówi o osobie, a nie o tym, jak specjalista ma pracować.
_O_SOBIE = re.compile(r"moj\w*|moi\w*|u|ja|i|my|im|ive|\w{2,}[ae]m|mam|bede|\w+ę")


def _o_zapis(prosba: str) -> bool:
    """Osoba prosi, żeby coś zostało na później albo żeby specjalista się zmienił."""
    t = " ".join(pamiec_tekst.bez_ogonkow(prosba).split())
    if _O_ZAPIS.search(_NIE_PROSI.sub(" ", t)):
        return True
    if "?" in t or (m := _ODTAD.search(t)) is None:
        return False
    # Ogonek rozstrzyga: „choruję” to osoba, „księguje” ktoś inny.
    slowo = " ".join(prosba.casefold().split())[m.start("dalej") : m.end("dalej")]
    return m["dalej"] == "prosze" or not (_O_SOBIE.fullmatch(m["dalej"]) or _O_SOBIE.fullmatch(slowo))


def _ma_wiedziec(dalej: list[str]) -> bool:
    """Reszta zdania za nazwą każe mu coś wiedzieć („…wie, że”, „…, że płacimy w piątki”), a nie coś zrobić."""
    slowa = [z for z in dalej if z[0].isalnum()]
    if slowa[:1] and slowa[0] in _ZE:
        return not (len(slowa) > 1 and _MA.fullmatch(slowa[1])) or _ma_wiedziec(slowa[2:])
    return any(_WIE.fullmatch(z) for z in slowa[:3]) or slowa[:2] in (["od", "teraz"], ["od", "dzis"], ["from", "now"])


def _to_samo(a: str, b: str) -> bool:
    """Jedno słowo nazwy w dowolnym przypadku: „Obsłudze” i „Obsługa”."""
    if a == b:
        return True
    ile = min(len(a), len(b))
    return ile >= 4 and a[: max(4, ile - 3)] == b[: max(4, ile - 3)]


def _nazwany(prosba: str, nazwa: str) -> bool:
    """Prośba skierowana do tego specjalisty, a nie zdanie, w którym pada to samo słowo."""
    szukane = pamiec_tekst.slowa(nazwa)
    znaki = re.findall(r"\w+|[^\w\s]", pamiec_tekst.bez_ogonkow(prosba))
    ile = len(szukane)
    for i in range(len(znaki) - ile + 1):
        if not all(map(_to_samo, znaki[i : i + ile], szukane)):
            continue
        dalej = znaki[i + ile :]
        if i == 0 and dalej and _MA.fullmatch(dalej[0]) and _ma_wiedziec(dalej[1:]):
            return True
        for j in range(i - 1, max(-1, i - 2 - MAX_ODSTEP), -1):
            if not znaki[j][0].isalnum() or znaki[j] in _NIE_DO_NIEGO:
                break
            if _ZAPISUJE.fullmatch(znaki[j]) or _MOWI.fullmatch(znaki[j]):
                if j and znaki[j - 1] in ("nie", "not"):
                    break
                # „Tell Księgowość we pay on Fridays” mówi mu coś i bez „that”; „tell Księgowość to…” zleca pracę.
                wprost = znaki[j] == "tell" and dalej[:1] not in ([], ["to"], ["about"])
                if _ZAPISUJE.fullmatch(znaki[j]) or wprost or _ma_wiedziec(dalej):
                    return True
                break
    return False


def _ocen(tekst: str, x: Widok) -> str:
    """Jedna wiadomość osoby: TAK (prosi o zapis u `x` albo dla zespołu), ZAPYTAJ (prosi o zapamiętanie, ale nie mówi,
    że u niego), NIE (niczego nie każe zapisywać)."""
    reszta = _po_nazwie(tekst, x)
    t = _W_CUDZYSLOWIE.sub(
        lambda m: m[1] if all(map(_to_samo, *_pary(m[1], x.nazwa))) else m[0], tekst if reszta is None else reszta
    )
    prosby = pamiec._prosby(t)
    if pamiec.zastrzega((t,)):
        return ZAPYTAJ if any(map(dla_zespolu.wprost, prosby)) else NIE
    if any(dla_zespolu.wprost(y) or _nazwany(y, x.nazwa) for y in prosby):
        return TAK
    if any(map(_o_zapis, prosby)):
        return ZAPYTAJ if reszta is None else TAK
    return NIE


def _po_nazwie(tekst: str, x: Widok) -> str | None:
    """Treść za nazwą, od której zaczyna się wiadomość; None, gdy osoba nie zwraca się nią do `x`."""
    w = specjalisci.wolany(tekst, [x])
    if w is None or w[0] is None:
        return None
    return tekst[w[1] :] if w[1] else tekst.partition(",")[2].strip()


def _pary(a: str, b: str) -> tuple[list[str], list[str]]:
    x, y = pamiec_tekst.slowa(a), pamiec_tekst.slowa(b)
    return (x, y) if len(x) == len(y) else ([""], ["-"])


def ocena(g: Gdzie, x: Widok, slowa: Iterable[str]) -> str:
    """Czy treść z tej rozmowy może trafić do specjalisty `x`: TAK, ZAPYTAJ albo NIE. `slowa`: własne wiadomości osoby
    od najnowszej."""
    if x.zakres != "zespol" or (g.tylko_osoba() and not g.prywatna):  # w oknie aplikacji właściciel prosi sam
        return TAK
    if not g.prywatna and g.widzowie is None:  # otwarty kanał: zespół już to widzi
        return TAK
    for t in slowa:
        if (o := _ocen(t, x)) != NIE:
            return o
        if not _ZGODA.issuperset(pamiec_tekst.slowa(_po_nazwie(t, x) or t)):  # samo „tak” dotyczy prośby sprzed niego
            return NIE
    return NIE
