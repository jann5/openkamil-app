"""Kilka godzin w jednej prośbie o stałe zadanie: „codziennie o 9 i 15”, „o 8, 12 i 16”, „rano i po południu”.

`terminy.py` widzi tylko godziny z własnym „o” / „at”, więc druga potrafiła zniknąć po cichu. Tu czytamy całe
wyliczenia. Jedno stałe zadanie ma jedną godzinę, więc każda z nich to osobne zadanie."""

from __future__ import annotations

import re

from openkamil.rutyny import nieuzyte
from openkamil.rutyny import pora as rdzen

_PORY_DNIA = {
    "rano": 9, "z rana": 9, "przed poludniem": 9, "w poludnie": 12, "w samo poludnie": 12, "po poludniu": 15,
    "popoludniu": 15, "wieczorem": 18,
    "morning": 9, "noon": 12, "midday": 12, "lunchtime": 12, "afternoon": 15, "evening": 18,
}  # fmt: skip
_PORA_PL = r"(?:z rana|rano|przed poludniem|w (?:samo )?poludnie|po poludniu|popoludniu|wieczorem)"
# Po angielsku „morning” bywa przymiotnikiem z treści („the morning report”), więc tylko z „every”, „in the” albo „at”.
_PORA_EN = r"(?:(?:(?:in the|every|each) )(?:mornings?|afternoons?|evenings?)|(?:at )?(?:noon|midday|lunchtime))"
_PORA_EN_DALEJ = r"(?:(?:(?:in the|every|each) )?(?:mornings?|afternoons?|evenings?|noon|midday|lunchtime))"
# `pora.py` nie zna części godzin słowem („o piętnastej”), a w wyliczeniu żadna nie może zniknąć.
_GODZINY_SLOWEM = rdzen._SLOWNIE_GODZ | {
    "trzynastej": 13, "czternastej": 14, "pietnastej": 15, "dziewietnastej": 19, "dwudziestej": 20,
    "dwudziestej pierwszej": 21, "dwudziestej drugiej": 22, "dwudziestej trzeciej": 23,
}  # fmt: skip
_SLOWEM = "|".join(sorted(_GODZINY_SLOWEM, key=len, reverse=True))
_PRZYIMEK = r"(?:o godz(?:inie|\.)?|o|at|oraz o|godz\.?|godzine|godzinie)"
_PRZYIMEK_ZMIANY = r"(?:o godz(?:inie|\.)?|o|at|oraz o|godz\.?|godzine|godzinie|na(?: godzine)?|to)"
_LICZBA = (
    r"(?:(?<![\d.:/-])(?:[01]?\d|2[0-3])(?:[:.][0-5]\d)?(?!\d|[.:]\d|\s?%|[/-]\d)"
    rf"|(?:{_SLOWEM})\b)"
)
_AMPM = r"(?:\s?[ap]\.?m\b\.?)"
# Po gołej liczbie stoi nazwa tego, co się liczy, więc to nie godzina („o 9 i 3 pozycje”).
_NIE_GODZINA_DALEJ = re.compile(
    r"\s*(?:%|proc|zl\b|tys|godzin[y ]|godzin\b|godz\.? |minut|min\b|sekund|dni\b|dzien|tygod|miesi|lat\b|pozycj|"
    r"zdan|punkt|stron|osob|faktur|rzeczy|raz\b|razy|sztuk|maili|wiadomosci|zamowien|klient|plik|hours?\b|minutes?\b|"
    r"days?\b|items?\b|times\b|people\b|stycz|lut|marc|kwiet|maj|czerw|lip|sierp|wrze|pazdzier|listopad|grud)"
)
_LACZNIK = re.compile(
    r"\s*(?:,\s*(?:(?:a|i|oraz|and)\s+)?|(?:\s|^)(?:i|oraz|and|a takze|plus|a potem|i potem|then)\s+|[&+]\s*)"
    r"(?:(?:potem|pozniej|nastepnie|then|takze|tez|rowniez|jeszcze|also|drugi raz|again)\s+)*"
)
# „…rano sprawdź pocztę, a wieczorem wyślij raport”: między porami stoi treść, ale druga zaczyna się od „a”.
_A_POTEM = re.compile(
    rf"(?:,\s*a|\band)\s+(?:(?:potem|pozniej|then|takze|also)\s+)?(?P<p>{_PORA_PL}|(?:in the|every) "
    r"(?:mornings?|afternoons?|evenings?))\b"
)
# „Co 2 godziny od 8 do 16”: odstęp w godzinach program zapisze, ale bez okna w ciągu dnia, więc mówi to wprost.
_ODSTEP_W_OKNIE = re.compile(
    r"\b(?:co|every)\s+(?:(?:\d+|dwie|trzy|cztery|piec|szesc|two|three|four|five|six)\s+)?(?:godzin\w*|godz\b|hours?\b)"
    r"[^.?!]{0,20}?\b(?:od|miedzy|from|between)\s+(?:godz\w*\.?\s+)?\d{1,2}(?:[:.]\d\d)?\s*(?:-|–|do|a|to|and)\s*\d{1,2}"
)
_DOKLADA = r"(?:dodaj|dodac|doloz|dorzuc|dopisz|add)\w*"
_TEZ = r"(?:tez|takze|rowniez|jeszcze|dodatkowo|also|additionally)"
_CZAS = rf"(?:(?:o|at)\s+(?:godz\w*\.?\s+)?(?:\d|{_SLOWEM})|\d{{1,2}}[:.]\d\d|\d{{1,2}}{_AMPM}|{_PORA_PL}|{_PORA_EN})"
_DRUGA = re.compile(
    rf"\b{_DOKLADA}\b[^.?!]{{0,30}}?{_CZAS}|\b{_TEZ}\s+(?:\w+\s+){{0,3}}?{_CZAS}|{_CZAS}\s*,?\s*(?:tez|takze|"
    r"rowniez|too|as well)\b|\b(?:drug\w+\s+(?:godzin|por[ay]\b|termin)|second\s+(?:time|hour)|another\s+time)"
)


_SPOJNIK = re.compile(r"\s*(?:i|oraz|and|&)\s+")
# Rytm całymi słowami też mówi o dniach: „codziennie o 9”, „w dni robocze”. „The daily report” to treść.
_CO_DZIEN = re.compile(r"\b(?:codziennie|co dzien|every ?day|each day|daily(?=\s+(?:at\b|\d)))\b")
_ROBOCZE = re.compile(
    r"\b(?:w (?:kazdy )?(?:dni|dzien) (?:robocz|powszedn)\w*|(?:on )?weekdays|every (?:week|working |business )day|"
    r"od poniedzialku do piatku|monday (?:to|through) friday)\b"
)
# Rytmu co dwa tygodnie i co miesiąc nie da się złożyć z samych dni, więc te zdania czytają inne sprawdzenia.
_INNY_RYTM = re.compile(r"\b(?:co drugi|co dwa|every other|every two|biweekly|fortnight|miesiac|miesiacu|month)\w*")
_ZAPIS_CZASU = re.compile(rf"\d[:.]\d\d|{_AMPM}")


def _przygotuj(tekst: str) -> str:
    t = rdzen._ILOSC.sub(" ", rdzen._STARE.sub(" ", nieuzyte._przygotuj(tekst)))
    return nieuzyte._NIE_GODZINY.sub(" , ", t)


def _pozycje(t: str) -> list[tuple[int, int, tuple[int, int], bool]]:
    """(od, do, (godzina, minuta), pewna) dla godzin i pór dnia. Pewna to taka, która sama mówi, że jest czasem."""
    przyimek = _PRZYIMEK_ZMIANY if rdzen._PRZESTAW.search(t) else _PRZYIMEK
    pora = rf"(?:{_PORA_PL}|{_PORA_EN_DALEJ})"
    wzor = re.compile(
        rf"(?<![\w.:])(?:(?:(?P<p1>{pora})\s+)?(?:(?P<prz>{przyimek})\s+)?(?P<n>{_LICZBA})(?P<ampm>{_AMPM})?"
        rf"(?:\s+(?P<p2>{pora})\b)?|(?P<sama>{_PORA_PL}|{_PORA_EN_DALEJ})\b)"
    )
    wynik = []
    for m in wzor.finditer(t):
        if m["sama"]:
            slowo = m["sama"]
            godzina = next(h for k, h in sorted(_PORY_DNIA.items(), key=lambda x: -len(x[0])) if k in slowo)
            angielska = not re.fullmatch(_PORA_PL, slowo)
            pewna = not angielska or re.fullmatch(_PORA_EN, slowo) is not None
            wynik.append((m.start(), m.end(), (godzina, 0), pewna))
            continue
        liczba, dopisek = m["n"], m["p2"] or m["p1"] or ""
        pewna = bool(m["prz"] or m["ampm"] or ":" in liczba or "." in liczba)
        if not pewna and _NIE_GODZINA_DALEJ.match(t, m.end()):
            continue
        g = rdzen.godzina_ze_slow(f"{'at' if m['ampm'] else 'o'} {liczba}{m['ampm'] or ''} {dopisek}".strip())
        if g is None and liczba in _GODZINY_SLOWEM:
            g = (_GODZINY_SLOWEM[liczba], 0)
        if g is not None:
            wynik.append((m.start(), m.end(), g, pewna))
    return wynik


def _wyliczenia(t: str) -> list[list[tuple[int, int, tuple[int, int], bool]]]:
    grupy: list[list] = []
    for x in _pozycje(t):
        if grupy and _LACZNIK.fullmatch(t, grupy[-1][-1][1], x[0]):
            grupy[-1].append(x)
        else:
            grupy.append([x])
    return grupy


def _wszystkie(t: str) -> list[tuple[int, int, tuple[int, int]]]:
    """Godziny, które padają jako czas: pewne same w sobie albo wyliczone po pewnej."""
    wynik = []
    for grupa in _wyliczenia(t):
        if not any(x[3] for x in grupa):
            continue
        cyfrowa = False  # goła liczba tylko po godzinie, nie po samej porze dnia („rano i 5 osób”)
        for od, do, g, pewna in grupa:
            liczba = re.search(rf"\d|\b(?:{_SLOWEM})\b", t[od:do]) is not None
            if pewna or not liczba or cyfrowa:
                wynik.append((od, do, g))
                cyfrowa = cyfrowa or (liczba and pewna)
        # „9 and 3 pm”, „9 i 15:00”: goła liczba tuż przed godziną z minutami albo am/pm też jest godziną.
        for (od, do, g, pewna), (dalej, koniec, _, _) in zip(grupa, grupa[1:], strict=False):
            if not pewna and _SPOJNIK.fullmatch(t, do, dalej) and _ZAPIS_CZASU.search(t, dalej, koniec):
                wynik.append((od, do, g))
    for m in _A_POTEM.finditer(t):
        if any(od < m.start() for od, _, _ in wynik) and not any(od <= m.start("p") < do for od, do, _ in wynik):
            godzina = next(h for k, h in sorted(_PORY_DNIA.items(), key=lambda x: -len(x[0])) if k in m["p"])
            wynik.append((m.start("p"), m.end("p"), (godzina, 0)))
    return sorted(set(wynik))


def godziny(tekst: str) -> set[tuple[int, int]]:
    """Różne godziny z tych słów, gdy jest ich co najmniej dwie; inaczej pusto."""
    wynik = {g for _, _, g in _wszystkie(_przygotuj(tekst))}
    return wynik if len(wynik) >= 2 else set()


def wymienione_razem(tekst: str) -> set[tuple[int, int]]:
    """Godziny postawione obok siebie jako chciane („na 9 i 15”, „rano i wieczorem”). „O 9 jest za wcześnie, daj o 11”
    to przeniesienie, nie dwie godziny."""
    t = _przygotuj(tekst)
    czasy = _wszystkie(t)
    wynik: set[tuple[int, int]] = set()
    for (_, koniec, g), (od, _, nastepna) in zip(czasy, czasy[1:], strict=False):
        if _LACZNIK.fullmatch(t, koniec, od) or any(m.start("p") == od for m in _A_POTEM.finditer(t)):
            wynik |= {g, nastepna}
    return wynik if len(wynik) >= 2 else set()


def z_kiedy(kiedy: str) -> tuple[int, int] | None:
    """Godzina z pola `kiedy`, także podana porą dnia („codziennie rano”)."""
    if (g := rdzen.godzina_ze_slow(kiedy)) is not None:
        return g
    if rdzen.pora_dnia(kiedy) or re.search(r"poludni|afternoon|noon", nieuzyte._przygotuj(kiedy)):
        if (pelna := rdzen.rozpoznaj(kiedy)) is not None:
            return (pelna.godzina, pelna.minuta)
    pory = {g for _, _, g in _wszystkie(_przygotuj(kiedy))}  # samo „wieczorem”
    return pory.pop() if len(pory) == 1 else None


def _znaczniki_dni(tekst: str, t: str) -> list[tuple[int, int, set[int]]]:
    """(od, do, dni) każdego miejsca, w którym słowa o porze mówią o dniach. Dni z treści zadania się nie liczą."""
    pora = nieuzyte.dni_o_porze(tekst)
    wynik = [
        (m.start(), m.end(), d)
        for m in nieuzyte._DZIEN.finditer(t)
        if (d := {x for x in nieuzyte._numery(m) if x in pora})
    ]
    for wzor, dni in ((_CO_DZIEN, set(range(7))), (_ROBOCZE, set(range(5)))):
        wynik += [(m.start(), m.end(), dni) for m in wzor.finditer(t)]
    return sorted(wynik, key=lambda x: x[0])


def dni_przy_godzinie(tekst: str, godzina: tuple[int, int]) -> set[int]:
    """Dni, które w wyliczeniu „w poniedziałki o 9, w piątki o 15” (albo „o 9 w poniedziałki, o 15 w piątki”) należą
    do tej godziny. Godzina bez własnego dnia ma dni sąsiedniej: poprzedniej, gdy dzień stoi przed godziną, a
    następnej, gdy za nią („o 9 i 15 w dni robocze”)."""
    t = _przygotuj(tekst)
    czasy = _wszystkie(t)
    dni = _znaczniki_dni(tekst, t)
    if not dni or not czasy:
        return set()

    def przed_swoja(od: int, do: int) -> bool:  # „…, a w piątek o 17”: tuż przed godziną i nie tuż po innej
        tuz_przed = any(a >= do and not t[do:a].strip(" ,") for a, _, _ in czasy)
        tuz_po = any(b <= od and t[b:od].strip(" ,") in ("", "w", "we", "on") for _, b, _ in czasy)
        return tuz_przed and not tuz_po

    przed = dni[0][0] < czasy[0][0] or any(przed_swoja(od, do) for od, do, _ in dni)
    przypisane: list[set[int]] = []
    for i, (od, do, _) in enumerate(czasy):
        if przed:
            lewo, prawo = (czasy[i - 1][1] if i else 0), od
        else:
            lewo, prawo = do, (czasy[i + 1][0] if i + 1 < len(czasy) else len(t))
        przypisane.append({d for gdzie, _, numery in dni if lewo <= gdzie < prawo for d in numery})
    kolejnosc = range(1, len(czasy)) if przed else range(len(czasy) - 2, -1, -1)
    for i in kolejnosc:
        przypisane[i] = przypisane[i] or przypisane[i - 1 if przed else i + 1]
    return set().union(*(d for (_, _, g), d in zip(czasy, przypisane, strict=True) if g == godzina))


def pora_przy_godzinie(tekst: str, kiedy: str, godzina: tuple[int, int]) -> rdzen.Pora | None:
    """Pora zadania na tę jedną z kilku godzin: dni te, które w zdaniu stoją przy niej. None, gdy `kiedy` mówi o innych
    dniach, gdy o dniach nie mówi nikt albo gdy zdanie ma rezygnację czy rytm, którego z dni nie da się złożyć."""
    t = _przygotuj(tekst)
    bez = rdzen.wykluczone_dni(tekst)  # „ale nie w weekendy”: te dni schodzą z każdej godziny
    if _INNY_RYTM.search(t) or (rdzen.przeczy_dniom(tekst) and not bez):
        return None
    z_kiedy = set().union(*(d for _, _, d in _znaczniki_dni(kiedy, _przygotuj(kiedy))))
    przy = dni_przy_godzinie(tekst, godzina)
    # Gdy godziny mają różne dni, sama godzina w `kiedy` nie wystarcza: model ma wskazać też dzień.
    if not z_kiedy and len({frozenset(dni_przy_godzinie(tekst, g)) for _, _, g in _wszystkie(t)}) > 1:
        return None
    if not przy:
        if (z_kiedy and len(z_kiedy) < 7) or not (z_kiedy or rdzen.mowi_o_porze(tekst)):
            return None
        przy = set(range(7))
    dni = przy - bez
    if not dni or (z_kiedy and z_kiedy - bez != dni):
        return None
    return rdzen.z_dni(dni, godzina, False)


def druga_godzina(tekst: str) -> set[tuple[int, int]]:
    """Godziny, które osoba dokłada do zadania („też o 15”, „add 3 pm as well”). Pusto, gdy przenosi („przesuń”) albo
    dokłada dzień."""
    t = _przygotuj(tekst)
    if rdzen._PRZESTAW.search(t) or nieuzyte.dni_o_porze(tekst) or not _DRUGA.search(t):
        return set()
    return {g for od, do, g, pewna in _pozycje(t) if pewna}


def odstep_w_oknie(tekst: str) -> str:
    m = _ODSTEP_W_OKNIE.search(nieuzyte._przygotuj(tekst))
    return m.group(0) if m else ""
