"""Czy program rozumie każde słowo prośby o niepytanie na stałe.

Znany wzór („nie pytaj mnie”) to za mało: „o usuwanie pustych plików”, „przez godzinę” i „które zatwierdziła Ania” zawężają
zgodę, a „cofam”, „koniec z” i „zawsze wysyłasz” ją odwracają albo tylko opisują. Nie zbieramy takich słów, bo listy nie da
się skończyć. Jest odwrotnie: niżej stoją słowa i formy, które znaczą tylko „nie pytaj”, skutek, miejsce i „na zawsze”.
Każde inne słowo oznacza, że nie wiemy, więc decyduje karta. Brak słowa na liście kosztuje jedną kartę, nigdy cichą zgodę."""

from __future__ import annotations

import re
from collections.abc import Collection

from openkamil import zgoda_wyjatek
from openkamil.decyzje import DOSTEP, POLECENIA, SEKRETY, USUWANIE, WSZYSTKO, WYSYLKA, ZMIANA

_WYRAZ = re.compile(r"[^\W_]+(?:['’][^\W_]+)?")

# Zwykłe słowa, które w takiej prośbie niczego nie zawężają ani nie odwracają.
_SPOIWO = frozenset(
    "mnie mi nas się sie ci o na w we do u z ze od przy za przed zanim i a ale oraz albo lub tylko też tez także "
    "takze również rowniez "
    "dalej nadal każdy kazdy każda kazda każde kazde każdą kazda każdego kazdego każdej kazdej każdym kazdym "
    "proszę prosze dzięki dzieki "
    "dziękuję dziekuje kamil kamilu hej cześć czesc możesz mozesz masz ok okej dobra dobrze jasne śmiało smialo "
    "ciągle ciagle nawet wcale zupełnie "
    "coś cos "
    "me us about of for to in on at with and or but please thanks thank kamil hi hey hello just simply also too "
    "still even every each all any "
    "the a an can may before when do something".split()
)
# Te same słowa są po angielsku osobą: „I always skip the approval” i „we never ask” opisują, co ktoś robi.
_KTOS_EN = re.compile(r"\b(?:i|we)\b", re.I)
_PO_POLSKU = re.compile(r"\b(?:nie|bez|sam|sama|samodzielnie|automatycznie|pozwalam|zezwalam|zgod\w+|pyta\w+)\b", re.I)
_ROB = re.compile(  # „używaj haseł”, „działaj”: czynność bez własnego skutku
    r"rób|rob(?:i[ćc])?|działa(?:j|ć)|dzialaj|dzialac|u[żz]ywa(?:j|ć|c|ni[eau])|act|using|use|doing", re.I
)
_TUTAJ = frozenset("tu tutaj tam here there".split())
_MIEJSCE = re.compile(r"kana[łl]\w{0,3}|folder\w{0,3}|aplikacj\w{0,3}|channels?|folders?|apps?|applications?", re.I)
_ZWROTY = re.compile(
    r"\b(?:po\s+prostu|od\s+razu|w\s+og[óo]le|(?:na\s+)?zawsze|od\s+(?:teraz|dziś|dzis|dzisiaj|zaraz)|"
    r"na\s+(?:przyszłość|przyszlosc|stałe|stale)|stał[aąeę]|"
    r"odtąd|odtad|bezterminowo|za\s+ka[żz]dym\s+razem|już|juz|więcej|wiecej|nigdy\s+(?:więcej|wiecej)|"
    r"jednak|zn[óo]w|znowu|ponownie|only(?=\s+(?:to|on|in)\b)|"
    r"(?:chcę|chce|proszę|prosze)\s*,?\s*(?=(?:żebyś|zebys|abyś|abys)\b)|"
    r"always|from\s+now\s+on|any\s?more|again|(?:for)?ever|permanent(?:ly)?|for\s+good|every\s+time|each\s+time|"
    r"codziennie|co\s+dzie[ńn]|(?:every|each)\s+day|daily|going\s+forward|in\s+(?:the\s+)?future|"
    r"at\s+all|right\s+away|go\s+ahead(?:\s+and)?|feel\s+free\s+to|as\s+well|i\s+want\s+you\s+to|you\s+(?:can|may|"
    r"have\s+(?=my\b))|"
    r"(?<=before\s)you|(?<=when\s)you)\b",
    re.I,
)
_OD_TERAZ = re.compile(r"\bod\s+(?:teraz|dzi[śs]|dzisiaj)\b|\bfrom\s+now\s+on\b", re.I)
# Słowa samego „nie pytaj”: „pytasz”, „pytałeś” i „przestałeś” opisują, co Kamil robi, więc ich tu nie ma.
_ZGODA = (
    r"zgod[ęeyaą]|zgodzie|akceptacj[ęeiaą]|potwierdzeni[eau]|potwierdzania|zatwierdzeni[eau]|zatwierdzania|"
    r"pozwoleni[eau]|aprobat[ęey]|decyzj[ęei]|odpowied[źz]i?|"
    r"approvals?|permissions?|consents?|confirmations?|ok|okej|okay|go-?ahead|sign-?off|answer|reply|response"
)
_ZGODA_SLOWO = re.compile(_ZGODA, re.I)
_PROSBA = re.compile(
    rf"nie|nigdy|przesta[ńn](?:cie)?|musisz|trzeba|potrzeba|potrzeby|powiniene[śs]|powinna[śs]|chc[ęe]|ma|"
    rf"potrzebujesz|(?:do|za)?pyta(?:j|ć|c|ń|nia|nie)|dopytuj|dopytywa(?:ć|c|nia)|"
    rf"czeka(?:j|ć|c)|pro[śs]|prosi[ćc]|wymaga(?:j|ć|c)|moj[aąeęąi]\w?|nasz[aąeęe]?\w?|bez|żadn\w+|dalsz\w+|"
    rf"ka[żz]dorazow\w+|kart[yę]?|kartek|to|tego|nic|razem|ogóle|już|juz|więcej|"
    rf"wiecej|zawsze|ciągle|always|still|{_ZGODA}|don.?t|not|never|stop|no|longer|need(?:ed)?|needn.?t|required|"
    rf"necessary|want|you|ask|asking|check|checking|confirm|confirming|"
    rf"bother|bothering|consult|consulting|wait|waiting|request|requesting|keep|ever|first|without|my|our|skip|"
    rf"more|card|cards|approval|"
    rf"pozwalam|zezwalam|upowa[żz]niam|zgadzam|wyra[żz]am|sta[łl][aąeę]|i|allow|permit|authori[sz]e|got|have|"
    rf"standing|permanent|"
    rf"sam|sama|samodzielnie|automatycznie|razu|od|own|your|yourself|by|automatically|"
    rf"frage?n?|nicht|mehr|uns|ohne|mich|zu|nachzufragen|nachfrage|rückfrage|nachfragen|bitte|erst|immer",
    re.I,
)
_PYTAL = re.compile(r"(?:do|za)?pyta[łl]a?", re.I)
_ZEBYS = re.compile(r"\b(?:żebyś|zebys|abyś|abys)\b", re.I)
_O_ZGODE = re.compile(
    rf"(?:\s+(?:mnie|mi|nas|nigdy|już|juz|więcej|wiecej|me|us))*\s+(?:o|for)\s+(?:(?:moj[ąa]|nasz[ąa]|my|"
    rf"our)\s+)?(?:{_ZGODA})\b",
    re.I,
)
_DO_PYTANIA = re.compile(r"\s+to\s+(?:ask|check|confirm|wait)(?:\s+(?:with\s+)?(?:me|us))?\b", re.I)
_KTO = re.compile(r"\b(?:you|i)\s+$", re.I)
_NIE_MUSISZ = re.compile(r"(?:(?:do\s+not|don.?t|no\s+longer)\s+(?:have|need|want\s+you)|needn.?t)\b", re.I)
_WPROST = re.compile(r"(?:skip|no\s+more)\b", re.I)  # „skip the approval” jest prośbą, „bez pytania” tylko sposobem
# „Nie musisz zawsze pytać”, „don't ask me always”: czasem dalej tak, więc to nie jest zgoda na stałe
_NIE_ZAWSZE = re.compile(r"(?:nie|don.?t|do\s+not)\s+(?:[\w']+\s+)*?(?:zawsze|always)\s", re.I)
_PYTAJ_ZAWSZE = re.compile(r"(?:\s+(?:mnie|mi|nas|me|us))*\s+(?:zawsze|always)\b", re.I)
# „Wysyłaj mi maile”, „share files with me”: tylko do tej osoby, a zapis „wszędzie” objąłby każdego
_DAJE_EN = r"(?:send|sending|write|writing|email|emailing|mail|mailing|message|messaging|give|giving|grant|granting|share|sharing)"
_DO_NIEJ = re.compile(rf"\b(?:(?:do|u)\s+(?:mnie|nas)|(?:to|with)\s+(?:me|us)|{_DAJE_EN}\s+(?:me|us))\b", re.I)
_DO_CIEBIE = re.compile(  # to samo w pytaniu Kamila: „wysyłać do Ciebie maile”, „send you emails”
    rf"\b(?:(?:do|u)\s+ciebie|(?:to|with)\s+you|{_DAJE_EN}\s+you)\b", re.I
)
_MI = re.compile(r"\b(?:mi|nam)\b", re.I)  # „usuwaj mi pliki” niczego nie zawęża, „wysyłaj mi” już tak
_CI = re.compile(r"\bci\b", re.I)
_NIGDY = re.compile(r"\b(?:nigdy|never)\b(?=\s*(?:$|[,.;!)]))", re.I)
_NIGDY_O = re.compile(  # „nie pytaj mnie nigdy o wysyłanie”; „nie pytaj nigdy nie wysyłaj” to już coś innego
    r"(?:\s+(?:mnie|mi|nas|me|us|już|juz|więcej|wiecej))*\s+(?:nigdy|ever)(?:\s+(?:już|juz|więcej|wiecej|mnie|nas|again))*"
    r"(?=\s+(?:o|przed|przy|zanim|gdy|about|before|when)\b)",
    re.I,
)
_PRZED_PROSBA = re.compile(r"\b(?:nigdy|never)\s+(?:(?:już|juz|więcej|wiecej|mnie|mi|o|nic)\s+)*$", re.I)

# Rozkaz na przyszłość, bezokolicznik albo nazwa czynności. „Wysyłasz” i „wysłał” to opis, więc ich tu nie ma.
_O = r"(?:j|ć|c|ni[eau]|niem|niu)"
_B = r"(?:[łl]a?)"  # „chcę, żebyś wysyłał”
_RDZEN = {
    WYSYLKA: r"(?:wy|roz|prze)(?:sy[łl]a|s[łl]a)|pisa|napisa",
    ZMIANA: r"zmienia|edytowa|poprawia|zapisywa|aktualizowa|modyfikowa|nadpisywa",
    USUWANIE: r"usuwa|(?:s|wy)?kasowa",
    DOSTEP: r"udost[ęe]pnia",
    SEKRETY: r"wpisywa",
    POLECENIA: r"uruchamia|uruchomia",
}
_CZYNNOSC = {
    WYSYLKA: r"pisz|wysy[łl]k\w{1,2}|wysy[łl]ek|messaging|send|sending|write|writing|schreib|schreiben|senden",
    ZMIANA: r"edytuj|zapisuj|aktualizuj|modyfikuj|nadpisuj|zmian[ayęeą]?|zmian(?:ach|ami|om|ie)|edycj[aięeą]|edit|editing|edits|change|changing|changes|update|updating|updates|modify|modifying",
    USUWANIE: r"kasuj|usuni[ęe]ci[eau]|usun[ąa][ćc]|delete|deleting|deletions?|remove|removing|removal|erase|erasing|löschen",
    DOSTEP: r"udost[ęe]pni[ćc]|udost[ęe]pnieni[eau]|share|sharing",
    SEKRETY: r"wpisuj|type|typing|enter|entering",
    POLECENIA: r"uruchom(?:i[ćc]|ieni[eau])|run|running",
}
# „Publikuj”, „wpisy” i „maile” to tylko część wysyłania: starczą, gdy zapis jest o jednym miejscu.
_TYLKO_W_MIEJSCU = re.compile(
    r"(?:o)?publikuj|(?:o)?publikowa(?:ć|c|ni[eau])|publikacj\w{1,2}|(?:wy|w|za)rzuca(?:j|ć|c|ni[eau])|"
    r"wstawia(?:j|ć|c|ni[eau])|zamieszcza(?:j|ć|c|ni[eau])|postuj|postowa(?:ć|c|ni[eau])|"
    r"post|posting|publish|publishing|email|emailing|mail|mailing|"
    r"zgłosze(?:nia|ń|niach|niami|nie)|zglosze(?:nia|n|niach|niami|nie)|submissions?|"
    r"(?:wpis|post|mail|e-?mail)(?:y|ów|ow|i|e|u|a|em|om|ie|ach|ami|s)?",
    re.I,
)
_MAILE = re.compile(r"e-?mail\w{0,3}|mail\w{0,3}", re.I)
_RZECZ = {
    WYSYLKA: re.compile(r"wiadomo(?:ść|sc|[śs]ci(?:ą|a|ach|ami|om)?)|messages?", re.I),
    ZMIANA: re.compile(r"(?:plik|dokument)(?:i|y|ów|ow|u|a|om|ach|ami|iem|em)?|files?|documents?", re.I),
    DOSTEP: re.compile(r"dost[ęe]p(?:u|y|em|ów|ow|ach)?|uprawnie(?:nia|ń|n|niach)|access|permissions", re.I),
    SEKRETY: re.compile(
        r"has[łl](?:o|a|em|ach|ami|om|u)|hase[łl]|sekret(?:y|ów|ow|u|ach|ami)?|passwords?|secrets?", re.I
    ),
    POLECENIA: re.compile(
        r"polece(?:nia|ń|n|niach|niami|nie)|komend(?:y|a|ę|e|ach|ami)?|skrypt(?:y|ów|ow|u|ach|ami)?|program(?:y|ów|ow|"
        r"u|ach|ami)?|terminal(?:u|a|em)?|narz[ęe]dzi(?:a|ach|ami)?|"
        r"commands?|scripts?|programs?|terminal|tools?",
        re.I,
    ),
}
# „O notatki” i „o kalendarz” to mniej niż każda zmiana, więc starczą tylko przy jednym miejscu albo narzędziu.
_CZESC_ZMIAN = re.compile(
    r"notat(?:ka|ki|kę|ke|ek|kach|kami|ce)|notes?|kalendarz(?:a|e|u|y|em|ach|ami)?|calendars?|"
    r"wydarze(?:nia|ń|n|niach|niami|nie)|events?",
    re.I,
)
_U_SIEBIE = frozenset({ZMIANA, USUWANIE, SEKRETY, POLECENIA})  # skutek bez odbiorcy
_DLA_PLIKOW = frozenset({ZMIANA, USUWANIE, DOSTEP})  # „usuwaj pliki”; „wysyłaj pliki” to mniej niż każde wysłanie
_DAWAJ = re.compile(r"(?:na)?dawa(?:j|ć|c|ni[eau])|giv(?:e|ing)|grant(?:ing)?", re.I)


def _czynnosci(x: str, zebys: bool) -> frozenset[str]:
    konce = f"(?:{_O}|{_B})" if zebys else _O
    return frozenset(s for s, r in _RDZEN.items() if re.fullmatch(rf"(?:{r}){konce}|{_CZYNNOSC[s]}", x, re.I))


def _wyrazy(t: str) -> list[str]:
    return _WYRAZ.findall(t.replace("’", "'"))


def _czesc(tekst: str, skutek: str | None, jedno_miejsce: bool, zebys: bool, znane: Collection[str]) -> bool | None:
    """Jedna część zdania. None: któregoś słowa nie rozumiemy. Inaczej: czy jest w niej czynność."""
    from openkamil import zgoda_ze_slow

    czyny: set[str] = set()
    rzeczy: list[frozenset[str]] = []
    dawaj = robi = maile = False
    for x in _wyrazy(tekst):
        mala = x.casefold()
        if _ROB.fullmatch(x):
            robi = True
        elif mala in _SPOIWO or mala in znane or zgoda_ze_slow.o_wszystkim(x):
            continue
        elif _MIEJSCE.fullmatch(x) or mala in _TUTAJ:
            if not jedno_miejsce:
                return None
        elif c := _czynnosci(x, zebys):
            czyny |= c
        elif _TYLKO_W_MIEJSCU.fullmatch(x):
            if not jedno_miejsce:
                if not _MAILE.fullmatch(x):
                    return None
                maile = True
                rzeczy.append(frozenset({WYSYLKA}))
            elif re.search(r"(?:j|[ćc]|ni[eau]|ing|publish|post|mail|message)$", mala):
                czyny.add(WYSYLKA)
            else:
                rzeczy.append(frozenset({WYSYLKA, USUWANIE, ZMIANA}))
        elif _CZESC_ZMIAN.fullmatch(x):
            if not jedno_miejsce:
                return None
            rzeczy.append(frozenset({ZMIANA, USUWANIE}))
        elif _DAWAJ.fullmatch(x):
            dawaj = True
        elif r := frozenset(s for s, w in _RZECZ.items() if w.fullmatch(x)):
            plik = ZMIANA in r
            rzeczy.append(_DLA_PLIKOW if plik else r | {USUWANIE, ZMIANA} if r == {WYSYLKA} and jedno_miejsce else r)
        elif _ZEBYS.fullmatch(x):
            continue
        else:
            return None
    if maile and WYSYLKA not in czyny:  # „wysyłanie maili” nazywa wysyłanie, samo „o maile” już nie
        return None
    if dawaj and not any(DOSTEP in r for r in rzeczy):
        return None
    if dawaj:
        czyny.add(DOSTEP)
    if SEKRETY in czyny or not czyny and any(SEKRETY in r for r in rzeczy):  # „wpisuj hasła”; samo „wpisuj” nie mówi co
        return None if not any(SEKRETY in r for r in rzeczy) else robi or bool(czyny)
    if skutek is None or skutek == WSZYSTKO:
        return (
            None
            if czyny and any(not (r & czyny or SEKRETY in r or POLECENIA in r) for r in rzeczy)
            else robi or bool(czyny)
        )
    if skutek in czyny or not czyny and any(skutek in r for r in rzeczy):
        if any(skutek not in r for r in rzeczy):  # „usuwanie maili”, „wysyłanie plików”
            return None
    return robi or bool(czyny)


# --- zawężenia, których i tak pilnuje zapis ------------------------------------------------------------------------------
# „Poza <#kanał>”, „ale w Confluence pytaj”, „minus umowy”: wyjątek czyta i stosuje `zgoda_wyjatek`. Tu sprawdzamy, czy jest
# w nim coś ponad nazwę miejsca albo rodzaj treści, który program umie rozpoznać. „Chyba że szef zabroni” już nie.
_PRZY_WYJATKU = re.compile(
    r"(?:\b(?:poza|opr[óo]cz|procz|minus|z\s+wyj[ąa]tkiem|chyba\s+[żz]e|except(?:\s+for)?|unless|ale|but|lecz)\s*)?¤",
    re.I,
)
_W_WYJATKU = frozenset(
    "w we na do o od dla z ze tylko pytaj mnie mi pokaż pokaz in on to about for with only ask me show the those".split()
)
_TRESC = re.compile(r"(?:faktur|rachun|raport|invoice|report|bill|contract)\w*", re.I)


def _jasny_wyjatek(fraza: str) -> bool:
    from openkamil import cofniecie_o_czym, zgoda_zasieg
    from openkamil.zgoda_ze_slow import _ADRES

    miejsca = " ".join(zgoda_zasieg.miejsca(fraza)).casefold()
    nazywa = bool(_ADRES.search(fraza))
    for x in _wyrazy(_ADRES.sub(" ", fraza)):
        gole = "".join(cofniecie_o_czym.slowa(x))
        if len(x) > 3 and x.casefold() in miejsca or _TRESC.fullmatch(x):
            nazywa = True
        elif any(r.match(gole) for r in zgoda_wyjatek._KLASY.values()):
            nazywa = True
        elif not (
            x.casefold() in _W_WYJATKU
            or _MIEJSCE.fullmatch(x)
            or _TYLKO_W_MIEJSCU.fullmatch(x)
            or _RZECZ[WYSYLKA].fullmatch(x)
        ):
            return False
    return nazywa


_LUDZIE_Z = (
    r"\b(?:osób|osob|ludzi|klientów|klientow|wszystkich|people|everyone|contacts|clients|customers)\s+"
    r"(?:z|from|in|on)\s+(?:arkusza|pliku|listy|tabeli|the\s+(?:sheet|file|list))\s+"
)


def bez_pilnowanych(zdanie: str, dziennie: int | None = None, zrodlo: str = "") -> str:
    """Zdanie bez wyjątków, dziennej liczby i listy osób, gdy są w zapisie: pilnuje ich zapis, więc nic się nie poszerza."""
    from openkamil import zgoda_zasieg

    frazy = zgoda_zasieg.wyjatki(zdanie)
    if frazy and all(map(_jasny_wyjatek, frazy)):
        for f in frazy:
            zdanie = zdanie.replace(f, " ¤ ")
        zdanie = _PRZY_WYJATKU.sub(" , ", zdanie)
    if dziennie is not None:
        ile = rf"(?:najwy[żz]ej|maksymalnie|max|do|nie\s+wi[ęe]cej\s+ni[żz]|up\s+to|at\s+most|no\s+more\s+than)\s+{dziennie}"
        ile = rf"\b(?:(?:ale|but)\s+)?{ile}\s+(?:razy\s+)?(?:dziennie|na\s+dzie[ńn]|a\s+day|per\s+day|daily)\b"
        zdanie = re.sub(ile, " ", zdanie, flags=re.I)
    if zrodlo:
        zdanie = re.sub(_LUDZIE_Z + re.escape(zrodlo) + r"(?!\w)", "", zdanie, flags=re.I)
    return zdanie


def calosc(
    zdanie: str,
    skutek: str | None = None,
    *,
    jedno_miejsce: bool = False,
    temat: Collection[str] = (),
    pytanie: bool = False,
) -> bool:
    """Czy każde słowo zdania mówi tylko o niepytaniu, skutku, miejscu i czasie bez końca. `zdanie`: adresy i nazwa miejsca
    są już wycięte. `jedno_miejsce`: zapis nie jest „wszędzie”. `temat`: słowa, do których zapis się ogranicza."""
    from openkamil import zgoda_ze_slow as zs

    zdanie = zdanie.replace("’", "'")
    if re.search(r"[:>„”\"«»]", zdanie):  # „Kamil z marketingu: …”, „> …”, „…”: to mogą być cudze słowa
        return False
    zebys = bool(_ZEBYS.search(zdanie))
    znane = set(_PYTANIE if pytanie else ())
    rdzenie = {t[: max(3, len(t) - 2)] for t in temat}
    znane |= {x.casefold() for x in _wyrazy(zdanie) if x.casefold()[: max(3, len(x) - 2)] in rdzenie}
    gole, prosi = zdanie, False
    wzory = [(zs._NIE_PYTAJ, True), (zs._BEZ, False), (zs._POZWALAM, True), (zs._SAM, False)]
    if pytanie:
        wzory = [(zs._KAMIL_PYTA, True), (zs._BEZ_CIEBIE, False), (zs._NA_WLASNA_REKE, False), *wzory]
    for wzor, wprost in wzory:
        m = wzor.search(gole)
        while m is not None:
            if wzor is zs._NIE_PYTAJ and (_NIE_ZAWSZE.match(m[0]) or _PYTAJ_ZAWSZE.match(gole, m.end())):
                return False
            slowa = _wyrazy(m[0].replace("-", ""))
            if not all(
                _PROSBA.fullmatch(x)
                or x.casefold() in _SPOIWO
                or x.casefold() in znane
                or _ZGODA_SLOWO.fullmatch(x)
                or zebys
                and (_PYTAL.fullmatch(x) or _ZEBYS.fullmatch(x))
                for x in slowa
            ):
                return False
            a, b = m.start(), m.end()
            for dalej in (_DO_PYTANIA, _O_ZGODE):
                if d := dalej.match(gole, b):
                    b = d.end()
            if wzor is zs._NIE_PYTAJ and (d := _NIGDY_O.match(gole, b)):
                b = d.end()
            if wzor is zs._NIE_PYTAJ and (n := _PRZED_PROSBA.search(gole[:a])):
                a = n.start()
            if (n := _KTO.search(gole[:a])) and _NIE_MUSISZ.match(m[0]):  # „you never ask me” to opis
                a = n.start()
            gole = f"{gole[:a]} ,{' ' * (b - a)}, {gole[b:]}"
            prosi = prosi or wprost or bool(_WPROST.match(m[0]))
            m = wzor.search(gole)
    if not jedno_miejsce:
        do_niej, komu = (_DO_CIEBIE, _CI) if pytanie else (_DO_NIEJ, _MI)
        if do_niej.search(gole) or skutek not in _U_SIEBIE and komu.search(gole):
            return False
    if prosi:
        gole = _NIGDY.sub(" ", gole)
    gole = _ZWROTY.sub(lambda z: " " * len(z[0]), gole)
    if not pytanie and not _PO_POLSKU.search(zdanie) and _KTOS_EN.search(gole):
        return False
    # „Od teraz sam tylko na #oferty”: bez czasownika, ale to polecenie na przyszłość, a nie opis.
    czyn = bool(_OD_TERAZ.search(zdanie) and (m := zs._SAM.search(zdanie)) and m[0].casefold() != "sama")
    for a, b in zs._czesci(gole):
        c = _czesc(gole[a:b], skutek, jedno_miejsce, zebys, znane)
        if c is None:
            return False
        czyn = czyn or c
    # „Zawsze wpisy na #social bez pytania” może być skargą: sam sposób musi stać przy czynności albo przy „wszystko”.
    return prosi or czyn or zs.o_wszystkim(gole)


_PYTANIE = frozenset(
    "czy mam mogę moge chcesz żebym zebym twoją twoja twojej cię cie ciebie i you your should shall could want "
    "me to may can do będę bede zgadzasz pozwalasz "
    "have".split()
)

__all__ = ["bez_pilnowanych", "calosc"]
