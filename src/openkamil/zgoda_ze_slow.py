"""Jedna zasada zapisu zgody: bez karty tylko to, co osoba sama powiedziała o niepytaniu.

Pytamy o trzy rzeczy. Czy te słowa napisała osoba (po wycięciu każdej podpowiedzi)? Czy same mówią, żeby jej nie pytać?
Czy skutek, miejsce i czas w zapisie nie są szersze niż one? Trzy razy tak: zapis od razu. Inaczej, także gdy nie
wiadomo, jedna karta z pełnym zakresem. Zapis na stałe wymaga też, żeby program rozumiał każde słowo prośby
(`zgoda_zrozumiana`): słowo, którego nie zna, mogło ją zawęzić albo odwrócić. Przy odpowiedzi na pytanie Kamila o
niepytaniu musi mówić samo pytanie, i o tym skutku."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openkamil import zdjecie_zasady, zgoda_czyja, zgoda_zrozumiana
from openkamil.decyzje import (
    DOSTEP,
    POLECENIA,
    SEKRETY,
    USUWANIE,
    WSZEDZIE,
    WSZYSTKO,
    WYSYLKA,
    ZMIANA,
    Wpis,
)

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

_ZDANIE = re.compile(r"[.!?…]+(?=\s|$)|[;\n]+")
_CZESC = re.compile(r",\s|\s[-–—]\s|(?<![\w-])(?:a|ale|i|oraz|albo|lub|and|but|or|und|aber)(?![\w-])", re.I)
_ADRES = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|<[#@!][^>\s]*>|https?://\S+|(?<![\w&])[#@][\w-]+")

_PL = r"(?:moj\w+|nasz\w+)\s+"
_ZGODA_PL = r"(?:zgod\w+|akceptacj\w+|potwierdz\w+|zatwierdz\w+|pozwoleni\w+|aprobat\w+|ok|okej|decyzj\w+|odpowied\w+)"
_ZGODA_EN = r"(?:approval|permission|consent|confirmation|ok(?:ay)?|go-?ahead|sign-?off|answer|reply|response)"
_KONIEC_RZECZY = (  # „bez potwierdzenia ceny”, „bez zgody księgowej”: mowa o czymś innym niż pytanie osoby
    r"(?=\s*(?:$|[,.;:!?()\"”»]|(?:na|w|we|do|u|przy|dla|od|z|ze|i|a|oraz|ale|bo|zawsze|już|nigdy|także|też|tam|tu|wszędzie|"
    r"to|for|in|on|at|from|and|but|always|ever|again|any\s?more|every|there|here|please|proszę|dzięki|"
    r"wysyłaj|pisz|odpisuj|odpowiadaj|publikuj|wrzucaj|usuwaj|kasuj|zmieniaj|zapisuj|udostępniaj|uruchamiaj)\b|#|<#|@))"
)
# „bez pytania”, „without asking”: sposób, w jaki Kamil ma coś zrobić
_BEZ = re.compile(
    rf"\bbez\s+(?:żadn\w+\s+|dalsz\w+\s+|każdorazow\w+\s+)?(?:pytania|pytań|dopytywania)(?:\s+(?:mnie|nas)|\s+o\s+(?:{_PL})?(?:zgodę|zgode|pozwolenie))?"
    rf"{_KONIEC_RZECZY}|"
    rf"\bbez\s+(?:{_PL}{_ZGODA_PL}|kart(?:y|ek)\b|(?:zgody|akceptacji|potwierdzania|zatwierdzania|potwierdzenia){_KONIEC_RZECZY})|"
    rf"\bwithout\s+(?:ever\s+|first\s+)?(?:asking|checking\s+with|consulting)(?:\s+(?:me|us))?(?:\s+for\s+(?:my\s+)?{_ZGODA_EN})?{_KONIEC_RZECZY}|"
    rf"\bwithout\s+(?:(?:my|our)\s+{_ZGODA_EN}\b|(?:approval|permission|confirmation|confirming|a\s+card){_KONIEC_RZECZY})|"
    rf"\bskip\s+(?:(?:the|my|any|all)\s+)?(?:approvals?|confirmations?|permissions?){_KONIEC_RZECZY}|"
    r"\bno\s+more\s+(?:approvals?|confirmations?|permissions?|asking|approval\s+cards?)\b(?!\s+from\s+(?!me\b|my\b))|"
    r"\bno\s+(?:approvals?|confirmations?|permissions?)\s+(?:is\s+|are\s+)?(?:needed|required|necessary)\b|"
    rf"\bohne\s+(?:mich\s+)?(?:zu\s+fragen|nachzufragen|nachfrage|rückfrage)\b",
    re.I,
)
# „nie pytaj”, „nie musisz czekać na moją zgodę”, „don't ask me”: prośba sama w sobie
_KOGO = r"(?:(?:mnie|mi|nas|się|sie|o|już|juz|więcej|wiecej|nic|nigdy|zawsze|ciągle|nawet|to|tego|za|każdym|razem|w|ogóle)\s+){0,5}"
_NIE_PYTAJ = re.compile(
    rf"\b(?:(?:nie|przesta\w+)\s+(?:(?:musisz|trzeba|potrzeba|powinieneś|powinnaś|chcę|chce|ma\s+potrzeby|potrzebujesz)\s+)?"
    rf"{_KOGO}(?:żebyś\s+|zebys\s+|abyś\s+)?{_KOGO}(?:do|za)?pyt(?:a\w*|uj\w*)|"
    rf"nie\s+(?:musisz\s+|trzeba\s+)?(?:\w+\s+)?(?:czeka\w+|potrzebujesz|potrzeba|proś|prosić|pros|wymaga\w*)\s+(?:(?:nigdy|już|juz|więcej|wiecej)\s+)*(?:na\s+|o\s+)?"
    rf"(?:mnie\b|{_PL}{_ZGODA_PL}|zgod\w+|potwierdz\w+|akceptacj\w+))|"
    r"\b(?:(?:do\s+not|don.?t)\s+(?:have\s+to|need\s+to|want\s+you\s+to)|do\s+not|don.?t|never|stop|no\s+need\s+to|needn.?t|no\s+longer\s+need\s+to)\s+"
    r"(?:ever\s+|even\s+|keep\s+|bother\s+|always\s+|to\s+)*"
    r"(?:ask(?:ing)?|check(?:ing)?\s+with|confirm(?:ing)?\s+with|confirm(?:ing)?(?=\s+(?:before|when|every|each|first|anything)\b|\s*$)|"
    r"bother(?:ing)?|consult(?:ing)?|wait(?:ing)?\s+for|request(?:ing)?|need)\b"
    rf"(?:\s+(?:for\s+)?(?:me|us|(?:my|our)\s+{_ZGODA_EN}|{_ZGODA_EN})\b)?|"
    r"\bfrage?n?\s+(?:(?:mich|bitte|mehr|uns)\s+){0,3}nicht\b(?:\s+mehr)?|\bnicht\s+(?:(?:mehr|mich|erst|immer)\s+){0,3}(?:nach)?frag\w*",
    re.I,
)
# „nie pytaj Ani”, „don't ask Annie”, „don't wait for the client”: to nie o tej osobie
_KOGO_INNEGO = re.compile(
    r"\s*(?!(?:mnie|mi|nas|o|przed|za|zanim|przy|w|na|do|u|gdy|kiedy|już|juz|więcej|wiecej|nigdy|zawsze|nic|tu|tam|ponownie|znowu|"
    r"dzięki|dzieki|proszę|prosze|też|tez|także|dalej|bo|i|a|ale|oraz|tylko|każdym|wszędzie|wcale|"
    r"me|us|about|before|when|for|if|again|any\s?more|ever|anything|first|every|each|on|in|to|at|and|but|or|please|thanks|now|here|there|nach|bei|vor|wegen|mehr|mich|bitte)\b)\w"
)
# „sam publikuj”, „pisz sam”: Kamil ma to robić sam. „Wyślij sam link”, „sam wybierz kolor” i „sama dodam” nim nie są.
_SAM = re.compile(
    r"\b(?:sam|sama|samodzielnie|automatycznie|od\s+razu\s+sam|on\s+your\s+own|by\s+yourself|automatically)\b", re.I
)
_STALY_ROZKAZ = re.compile(
    r"\b(?:wysyłaj|wysylaj|rozsyłaj|rozsylaj|przesyłaj|przesylaj|pisz|odpisuj|odpowiadaj|publikuj|wrzucaj|wstawiaj|zamieszczaj|usuwaj|"
    r"kasuj|zmieniaj|edytuj|poprawiaj|zapisuj|dopisuj|udostępniaj|udostepniaj|uruchamiaj|instaluj|działaj|dzialaj|send|post|publish|write|"
    r"reply|delete|remove|edit|change|share|run|act|schreib)\b",
    re.I,
)
_ROB = re.compile(r"\b(?:rób|rob|do\s+it)\b", re.I)
# „pozwalam Ci pisać zawsze”, „masz moją zgodę na stałe”: pozwolenie jest zgodą na przyszłość tylko z takim słowem
_POZWALAM = re.compile(
    r"\b(?:pozwalam|zezwalam|upoważniam|upowazniam|zgadzam\s+się|zgadzam\s+sie|wyrażam\s+zgodę|"
    r"masz\s+(?:\w+\s+){0,2}(?:zgodę|zgode|pozwolenie)|(?:stała|moja)\s+zgoda|"
    r"(?:możesz|mozesz)\b(?=.*\b(?:od\s+razu|sam|samodzielnie)\b)|"
    r"you\s+(?:have|got)\s+(?:my\s+)?(?:\w+\s+)?(?:permission|consent|approval)|i\s+(?:allow|permit|authori[sz]e)\s+you|"
    r"(?:my\s+)?(?:standing|permanent)\s+(?:permission|consent|approval))\b",
    re.I,
)
_STALE = re.compile(
    r"\b(?:zawsze|od\s+teraz|od\s+dziś|od\s+dzis|od\s+dzisiaj|od\s+jutra|na\s+przyszłość|na\s+przyszlosc|na\s+stałe|na\s+stale|stał[aąeę]|stala|"
    r"nigdy|odtąd|odtad|bezterminowo|za\s+każdym\s+razem|za\s+kazdym\s+razem|codziennie|"
    r"(?<=pytaj )(?:\w+ )?(?:już|juz|więcej|wiecej)|(?:już|juz|więcej|wiecej)(?= (?:\w+ ){0,3}pyt)|(?:już|juz|więcej|wiecej)(?= nie )|"
    r"always|from\s+now\s+on|never|no\s+longer\s+need|any\s?more|again|ever|forever|permanent(?:ly)?|for\s+good|every\s+time|going\s+forward|in\s+(?:the\s+)?future|stop|no\s+more|przesta\w+|"
    r"immer|ab\s+jetzt|nie\s+wieder|nicht\s+mehr)\b",
    re.I,
)
# „Pisz sam na #social”, „post on your own”: tryb „rób to za każdym razem”. „Wyślij to sam” jest o jednej rzeczy.
_STALE_SAM = re.compile(
    r"\b(?:\w+aj|pisz|odpisuj|publikuj|edytuj|instaluj|send|post|publish|write|reply|delete|remove|edit|change|share|run)\b",
    re.I,
)
_TA_RZECZ = re.compile(
    r"\b(?:to|ten|tę|te|tego|tych|teraz|dziś|dzis|dzisiaj|jutro|raz|the|a|an|it|this|that|these|those|them|now|today|tonight|tomorrow|once)\b",
    re.I,
)
_TYLKO_TERAZ = re.compile(
    r"\b(?:tym\s+razem|ten\s+(?:jeden\s+)?raz|jeden\s+raz|tylko\s+(?:teraz|dziś|dzis|dzisiaj|raz)|na\s+razie|"
    r"w\s+tym\s+(?:zadaniu|wątku|watku|tygodniu|miesiącu|miesiacu)|do\s+(?:jutra|końca|konca|piątku|piatku|poniedziałku|wtorku|środy|czwartku|soboty|niedzieli|wieczora)|"
    r"this\s+(?:time|once|task|thread|week|month)|just\s+(?:once|today|now)|for\s+(?:now|today)|until|till|today\s+only)\b",
    re.I,
)
# „bez pytania, jeśli szef się zgodzi”: takiego warunku zapis by nie pamiętał, więc pokazuje go karta
_WARUNEK = re.compile(
    r"\b(?:jeśli|jesli|jeżeli|jezeli|o\s+ile|dopóki|dopoki|pod\s+warunkiem|dopiero|chyba\s+[żz]e\s+(?:jest|będzie|bedzie|są|to|ktoś|ktos|coś|cos|się|sie)|if|unless|as\s+long\s+as|provided|only\s+when|wenn|falls)\b",
    re.I,
)
# „Pisz sam, ale najpierw mi pokaż”: to prośba o pokazanie, także w osobnym zdaniu obok
_NAJPIERW = re.compile(
    r"\b(?:najpierw|przedtem|wcześniej|wczesniej)\s+(?:\w+\s+){0,2}(?:poka\w+|zapyta\w*|pyta\w*|daj\w*|sprawdź|upewnij)|"
    r"\bpoka\w+\s+(?:\w+\s+){0,3}(?:najpierw|przedtem|wcześniej|wczesniej|przed|zanim)\b|"
    r"\b(?:show|send|let)\s+(?:me|us)\s+(?:\w+\s+){0,4}(?:first|before\w*)\b|\b(?:but\s+first|first\s+(?:show|let|check))\b|"
    r"\b(?:once|after)\s+(?:i|we|you|he|she|they|my)\b",
    re.I,
)
# „Nie pytaj mnie więcej, dobrze?” jest prośbą, a „mam pisać sam?” pytaniem
_PROSI_PYTAJAC = re.compile(r"\b(?:dobrze|dobra|ok|okej|okay|proszę|prosze|jasne|zgoda|please|right|alright)\W*$", re.I)
_ZAPRZECZA = re.compile(r"\b(?:nie|nigdy|żadn\w+|zadn\w+|przesta\w+|don.?t|do\s+not|never|stop|not|no|nicht)\b", re.I)

_SKUTEK = {
    WYSYLKA: re.compile(
        r"(?:wy|roze|prze|pod|ode|po|do|na)?(?:syl|sył|śl|sl)[aijeoąę]\w*|(?:wy|roze|prze|ode)sła\w*|(?:na|od|do|wy)?pis(?:z|ać|ac|anie|ania|aniu|uj\w*|ywa\w*|emne\w*)|"
        r"wpis\w*|post(?:y|ów|ow|uj\w*|ować|owan\w*)?|mail\w*|e-?mail\w*|(?:o|wy)?publik\w*|(?:wy|w|za)rzuca\w*|wrzut\w*|wstawia\w*|zamieszcz\w*|"
        r"wiadomo\w*|odpowiad\w*|odpowiedzi\w*|ogłosz\w*|oglosz\w*|powiadom\w*|powiadami\w*|przypomnie\w*|przypomina\w*|zaprosz\w*|zaprasza\w*|newsletter\w*|sms\w*|"
        r"send\w*|sent|post(?:s|ing|ed)?|publish\w*|messag\w*|repl(?:y|ies|ying)|writ(?:e|ing)|shar(?:e|ing)\s+with|notif\w*|announc\w*|invit\w*|schreib\w*|send\w*|schick\w*",
        re.I,
    ),
    ZMIANA: re.compile(
        r"zmian\w*|zmieni\w*|edy(?:tuj|cj|tow)\w*|popraw\w*|dopis\w*|zapis\w*|przenos\w*|przenies\w*|aktualiz\w*|nadpis\w*|modyfik\w*|uzupełni\w*|uzupelni\w*|"
        r"plik\w*|dokument\w*|arkusz\w*|kalendarz\w*|wydarze\w*|notat\w*|chang\w*|edit\w*|updat\w*|modif\w*|sav(?:e|ing)|mov(?:e|ing)|files?|documents?|calendars?|events?|notes?",
        re.I,
    ),
    USUWANIE: re.compile(
        r"usu[wnń]\w*|(?:s|wy|po)?kasow\w*|(?:s|wy|po)?kasuj\w*|wyrzuc\w*|czyszcz\w*|czyść|czysc\w*|wyczyś\w*|wymaz\w*|opróżni\w*|delet\w*|remov\w*|eras\w*|clean\w*\s+up|trash\w*|wip(?:e|ing)|lösch\w*",
        re.I,
    ),
    DOSTEP: re.compile(
        r"dost[eę]p\w*|udost[eę]p\w*|uprawn\w*|zabezpiecz\w*|access\w*|shar(?:e|ing)|permissions?\s+(?:settings|changes)",
        re.I,
    ),
    SEKRETY: re.compile(r"has(?:ł|e)\w*|hasl\w*|sekret\w*|klucz\w*|password\w*|secret\w*|(?:api\s+)?keys?", re.I),
    POLECENIA: re.compile(
        r"polece\w*|komend\w*|skrypt\w*|program\w*|terminal\w*|uruch[ao]mi\w*|instal\w*|narzędzi\w*|narzedzi\w*|command\w*|script\w*|run(?:ning)?|tools?",
        re.I,
    ),
}
_PRZY_OKAZJI = {
    ZMIANA: re.compile(
        r"plik|dokument|arkusz|kalendarz|wydarze|notat|files?|documents?|calendars?|events?|notes?", re.I
    )
}
_OGOLNIE = re.compile(
    r"\b(?:wszystk\w*|nic|niczego|cokolwiek|czegokolwiek|wszędzie|wszedzie|działaj\w*|dzialaj\w*|działać|everything|anything|nothing|everywhere|anywhere|gdziekolwiek|act|alles|nichts|überall)\b",
    re.I,
)
# Słowa, które nic nie nazywają: po nich widać, że „nie pytaj mnie” mówi o wszystkim.
_PUSTE = frozenset(
    "mnie mi nas się sie ci cię cie tobie ty ja my o na w we do u z ze od przy za przed zanim po dla przez tu tam to jest są "
    "i a ale bo więc wiec też tez także takze dalej tylko proszę prosze dzięki dzieki kamil kamilu teraz już juz więcej wiecej zawsze nigdy stałe "
    "stale przyszłość przyszlosc dziś dzis dzisiaj jutra razu raz razem każdym kazdym każdy każde każdą zgodę zgode zgody zgoda pozwolenie moją moja moje mojej możesz "
    "mozesz masz pozwalam zezwalam musisz chcę chce żebyś zebys wolno sam sama samodzielnie zupełnie wcale ogóle prostu po żadne żadnej no dobra dobrze ok okej nawet ciągle "
    "me us my our you your i it is are the a an for about of to in on at with by and but so please thanks now just always ever never again anymore any more "
    "from forever future time every each before when first permission consent approval have got can may allow need not do don t ab jetzt immer mich bitte mehr auf bei kanał kanale kanał kanal channel "
    "folder folderze folderu kalendarzu aplikacja aplikacji aplikacje aplikacjach aplikację app apps application applications jednak zamiast only instead also too as well".split()
)

WSZYSTKIE = frozenset({WYSYLKA, ZMIANA, USUWANIE, DOSTEP, SEKRETY, POLECENIA, WSZYSTKO})


@dataclass(frozen=True)
class Mowa:
    """Co mówi jedno „nie pytaj”. `skutki`: o czym; wszystkie, gdy o niczym nie pytać. `reszta`: rzeczy nazwane, ale
    nie skutkiem („o parking”). `to`: wskazuje coś, czego w tych słowach nie widać („rób to bez pytania”)."""

    skutki: frozenset[str]
    stale: bool
    reszta: tuple[str, ...] = ()
    to: bool = False


def _slowa(t: str) -> str:
    return " ".join(re.findall(r"\w+", str(t or "").casefold()))


def skutki(tekst: str) -> frozenset[str]:
    """Skutki, które nazywają te słowa."""
    wynik = {s for s, w in _SKUTEK.items() for x in re.findall(r"[\w-]+", tekst) if w.fullmatch(x)}
    # „Usuwaj pliki”, „wysyłaj dokumenty”: rzecz należy do nazwanej czynności, a nie jest osobną zgodą na jej zmianę.
    if len(wynik) > 1 and ZMIANA in wynik:
        zmiana = [x for x in re.findall(r"[\w-]+", tekst) if _SKUTEK[ZMIANA].fullmatch(x)]
        if all(_PRZY_OKAZJI[ZMIANA].match(x) or _SKUTEK[WYSYLKA].fullmatch(x) for x in zmiana):
            wynik.discard(ZMIANA)
    return frozenset(wynik)


def o_wszystkim(tekst: str) -> bool:
    """„Wszędzie”, „o nic”, „anything”."""
    return bool(_OGOLNIE.search(tekst))


def _czesci(zdanie: str) -> list[tuple[int, int]]:
    wynik, od = [], 0
    for m in _CZESC.finditer(zdanie):
        wynik.append((od, m.start()))
        od = m.end()
    return [*wynik, (od, len(zdanie))]


def _prosba(zdanie: str, od: int, do: int) -> tuple[int, int] | None:
    """Gdzie w tej części zdania stoi „nie pytaj”, „bez pytania”, „rób to sam” albo stałe pozwolenie."""
    czesc = zdanie[od:do]
    for m in _NIE_PYTAJ.finditer(czesc):
        if not _KOGO_INNEGO.match(czesc[m.end() :]):
            return od + m.start(), od + m.end()
    for wzor in (_BEZ, _POZWALAM):
        if (m := wzor.search(czesc)) is None or _ZAPRZECZA.search(czesc[: m.start()]):
            continue
        if wzor is _BEZ or (_STALE.search(zdanie) and skutki(czesc)):  # „pozwalam sobie zawsze na kawę”
            return od + m.start(), od + m.end()
    for m in _SAM.finditer(czesc):
        rozkaz = _STALY_ROZKAZ.search(czesc)
        if rozkaz is None or _ZAPRZECZA.search(czesc[: m.start()]):
            continue
        obok = czesc[min(m.end(), rozkaz.end()) : max(m.start(), rozkaz.start())]
        po = re.match(r"\s*(\w+)", czesc[m.end() :]) if m.start() > rozkaz.start() else None
        if len(obok.split()) <= 2 and (po is None or po[1].casefold() in _PUSTE):  # „wysyłaj sam link”
            return od + m.start(), od + m.end()
    return None


# „Nie pytaj mnie o wpisy. Nigdy.”: drugie zdanie należy do pierwszego
_DOPOWIADA = re.compile(
    r"[.!…]+\s+((?:(?:już|juz)\s+)?(?:nigdy|(?:na\s+)?zawsze|na\s+(?:stałe|stale)|od\s+teraz|never|ever|always|from\s+now\s+on)(?:\s+(?:więcej|wiecej|again))?)"
    r"\s*(?=[.!…]|$)",
    re.I,
)


_CHCE_ZEBYS = re.compile(r"(?<=\bchc[ęe]),(?=\s+(?:żebyś|zebys|abyś|abys)\b)", re.I)  # przecinek w środku prośby


def _zdania(tekst: str) -> list[tuple[str, str]]:
    """Zdania z tym, czym się kończą."""
    tekst = _CHCE_ZEBYS.sub(" ", _DOPOWIADA.sub(r", \1", tekst))
    kawalki = re.split(f"({_ZDANIE.pattern})", tekst)
    return list(zip(kawalki[::2], [*kawalki[1::2], ""], strict=True))


_NIE_CHCE = re.compile(r"nie\s+(?:chcę|chce)\b", re.I)


def _od_niej(zdanie: str, od: int, do: int) -> bool:
    if _NIE_CHCE.match(zdanie, od):  # „nie chcę, żebyś mnie pytał” znaczy „nie pytaj mnie”
        zdanie = zdanie[:od] + "nie pytaj mnie".ljust(do - od)[: do - od] + zdanie[do:]
    return zgoda_czyja.jej(zdanie, od, do)


# „Nie pytaj mnie nigdy o wysyłanie maili bez mojej zgody”: nie pytaj o robienie tego bez zgody, czyli odmowa.
_BEZ_ZGODY = re.compile(
    r"\b(?:bez\s+(?:\w+\s+){0,3}(?:(?:pyta|pytań|zapyta|dopyt|zgod|pozwole|zezwole|potwierdz|zatwierdz|akceptacj|aprobat|wiedz)\w*|ok(?:ej)?\b)|"
    r"without\s+(?:\w+\s+){0,3}(?:(?:ask|check|permission|approv|consent|confirm|consult)\w*|ok(?:ay)?\b))",
    re.I,
)
_RZECZ = re.compile(
    r"\b(?:o|przed|przy|zanim|gdy|kiedy|jak|czy|w\s+sprawie|about|before|when|if|whether|to|for)\s", re.I
)
_RZECZ_NA_POCZATKU = re.compile(r"\s*(?:\w+,?\s+)?(?:o|przed|przy|about|before)\s", re.I)
# „wysyłaj bez pytania”, „and just send without asking”: osobne polecenie. „Before you send” i „o pisanie” nim nie są.
_OSOBNE_POLECENIE = re.compile(
    r"\b(?:\w{2,}aj|r[óo]b|pisz|instaluj|publikuj|edytuj|odpisuj)\b|"
    r"(?:,|\s[-–—]|\b(?:and|just|then|always|please))\s+(?:send|post|publish|write|reply|delete|remove|edit|change|share|run|act|do)\b",
    re.I,
)


def _o_robienie_bez(zdanie: str) -> bool:
    """Czy „bez zgody” albo „bez pytania” należy do rzeczy, o którą Kamil ma nie pytać, a nie do polecenia obok."""
    for m in _NIE_PYTAJ.finditer(zdanie):
        po, przed = zdanie[m.end() :], zdanie[: m.start()]
        if (bez := _BEZ_ZGODY.search(po)) and (_RZECZ.search(rzecz := po[: bez.start()] + " ") or skutki(rzecz)):
            obok = _CZESC.split(po[bez.end() :], maxsplit=1)[0]  # „i bez pytania wysyłaj”
            if not _OSOBNE_POLECENIE.search(rzecz) and not _OSOBNE_POLECENIE.search(obok):
                return True
        if _RZECZ_NA_POCZATKU.match(przed) and (bez := _BEZ_ZGODY.search(przed)):
            if not _OSOBNE_POLECENIE.search(przed):
                return True
    return False


def mowy(tekst: str) -> list[Mowa]:
    """Każde „nie pytaj” z tych słów osobno, z tym, co nazywa. Pusto: te słowa nie mówią o niepytaniu."""
    wynik = []
    tekst = zdjecie_zasady.bez_tresci(tekst)
    if _NAJPIERW.search(tekst):
        return []
    for zdanie, koniec in _zdania(tekst):
        if _WARUNEK.search(zdanie) or "?" in koniec and not _PROSI_PYTAJAC.search(zdanie):
            continue
        gole = _ADRES.sub(lambda m: " " * len(m[0]), zdanie)
        if _o_robienie_bez(gole):
            continue
        czesci = _czesci(gole)
        znaki = [_prosba(gole, a, b) for a, b in czesci]
        for nr, (gdzie, (a, b)) in enumerate(zip(znaki, czesci, strict=True)):
            if gdzie is None or not _od_niej(zdanie, *gdzie):
                continue
            wynik.append(_co(gole, czesci, znaki, nr, gole[a : gdzie[0]] + " " + gole[gdzie[1] : b]))
    return wynik


# Obok „nie pytaj” stoi jeszcze prośba, wyjątek albo zakaz: o to zapyta dotychczasowe rozpoznanie.
_COS_JESZCZE = re.compile(
    r"\b(?:pyt\w*|zapyt\w*|dopyt\w*|czeka\w*|poczekaj|pokaż|pokaz\w*|potwierdz\w*|zgod\w*|zgód|cofam|cofnij|odwołuj\w*|odwoluj\w*|ask\w*|"
    r"check\w*|confirm\w*|wait\w*|show|approv\w*|permission|revoke|withdraw)\b",
    re.I,
)
_POZA = re.compile(
    r"\b(?:oprócz|oprocz|poza|prócz|procz|z\s+wyjątkiem|z\s+wyjatkiem|chyba\s+że|chyba\s+ze|ale|tylko|except|unless|but|only|other\s+than|apart\s+from)\b",
    re.I,
)


_NA_POCZATKU = re.compile(
    r"^\s*(?:tak|nie|no|nope|yes|yeah|sure|jasne|pewnie|oczywi[śs]cie)\b\s*[,.!;-]+", re.I
)  # „Nie, nigdy nie pytaj”


def bez_wstepu(tekst: str) -> str:
    """„Nie, nigdy nie pytaj mnie o maile”: pierwsze „nie” odpowiada na pytanie, a nie zabrania. Czy jest zgodą, mówi
    pytanie (`w_odpowiedzi`)."""
    return _NA_POCZATKU.sub("", tekst) if mowy(tekst) else tekst


_GOLE_NIE = frozenset("nie no nope not nein".split())


def _samo_nie(tekst: str) -> bool:
    """„Nie. Nigdy nie pytaj mnie o maile”, „Raczej nie, …”, „No, never ask me”: obok „nie pytaj” stoi krótka odpowiedź
    „nie”. Polskie „no, nie pytaj” znaczy „tak”, a „nie, wysyłaj bez pytania” to jasne polecenie."""
    nie = _GOLE_NIE - {"no"} if re.search(r"\bnie\b", tekst, re.I) else _GOLE_NIE
    jest = False
    for zdanie, _ in _zdania(tekst):
        gole = _ADRES.sub(lambda m: " " * len(m[0]), zdanie)
        for a, b in _czesci(gole):
            gdzie = _prosba(gole, a, b)
            if gdzie and not _NIE_PYTAJ.search(gole[a:b]) and _STALY_ROZKAZ.search(gole[a:b]):
                return False
            slowa = _slowa(gole[a : gdzie[0] if gdzie else b]).split()
            jest |= bool(nie & set(slowa)) and (slowa[-1] in nie and len(slowa) <= 3 or set(slowa) <= _NIE | _TAK)
    return jest


def tylko_nie_pytac(tekst: str) -> bool:
    """„Nie pytaj mnie przed wysłaniem na #social”: osoba mówi tylko, żeby nie pytać, i niczego nie wyłącza."""
    from openkamil import wlasne_slowa

    tekst = _NA_POCZATKU.sub("", tekst)
    if not mowy(tekst) or _POZA.search(tekst):
        return False
    obok = []
    for zdanie, _ in _zdania(tekst):
        gole = _ADRES.sub(lambda m: " " * len(m[0]), zdanie)
        for a, b in _czesci(gole):
            gdzie = _prosba(gole, a, b)
            obok.append(gole[a:b] if gdzie is None else gole[a : gdzie[0]] + " . " + gole[gdzie[1] : b])
    # Samo „nigdy” obok „nie pytaj” mówi, na jak długo, a nie czego nie wolno.
    return not any(_COS_JESZCZE.search(x) or _nazwane(x) and wlasne_slowa.zakazuje(x) for x in obok)


def _co(zdanie: str, czesci: list[tuple[int, int]], znaki: list, nr: int, tu: str) -> Mowa:
    a, b = czesci[nr]
    o = skutki(tu)
    obok = [zdanie[x:y] for i, (x, y) in enumerate(czesci) if i != nr and znaki[i] is None]
    # „o wysyłanie i kasowanie”, „wysyłaj i kasuj bez pytania”, „zanim coś wyślesz, nie pytaj”: sąsiad bez własnej treści
    krotkie = [x for x in obok if skutki(x) and len(_nazwane(x)) <= 1]
    stale = bool(_STALE.search(zdanie)) and not _TYLKO_TERAZ.search(zdanie)
    if o and not stale and _SAM.search(zdanie[a:b]) and _STALE_SAM.search(zdanie[a:b]):
        stale = not _TA_RZECZ.search(re.sub(r"\bto\s+(?=\s|$)|^to$", " ", zdanie[a:b])) and not _TYLKO_TERAZ.search(
            zdanie
        )
    nazwane = tuple(x for x in _nazwane(tu) if not skutki(x))
    wskazuje = bool(re.search(r"\b(?:to|tego|ten|tę|te|takie|it|this|that|them|these|das)\b", tu, re.I))
    if o:
        return Mowa(o.union(*map(skutki, krotkie)), stale, nazwane)
    if nazwane and not _OGOLNIE.search(tu):
        return Mowa(frozenset(), stale, nazwane, wskazuje)
    if not _OGOLNIE.search(tu) and (z_boku := frozenset().union(*map(skutki, obok))):
        return Mowa(z_boku, stale)  # „wysyłaj raporty, nie pytaj mnie”
    return Mowa(WSZYSTKIE, stale, (), wskazuje and not _OGOLNIE.search(tu))


def _nazwane(tekst: str) -> list[str]:
    return [
        x
        for x in re.findall(r"[^\W\d_]+", tekst.casefold())
        if x not in _PUSTE and not _OGOLNIE.fullmatch(x) and len(x) > 1 and not _STALE.fullmatch(x)
    ]


def _starczy(m: Mowa, skutek: str, stale: bool, temat: Collection[str] = ()) -> bool:
    if stale and (not m.stale or m.to):
        return False
    if not m.skutki:  # „nie pytaj o parking”: skutku nie nazwano, ale zapis też jest tylko o parkingu
        return bool(temat)
    return skutek in m.skutki


def _to_samo(nazwane: str, miejsce: str) -> bool:
    """„<#C0NOWY>” w słowach osoby i „slack:T1:C0NOWY” w zapisie."""
    k = nazwane.rpartition(":")[2]
    return k.lstrip("#") in miejsce.split(":") if k.startswith("#") else bool(k) and k in miejsce


def _w_slowach_miejsca(tekst: str, wpisy: Iterable[Wpis]) -> bool:
    """Gdy te słowa same nazywają miejsce, zapis nie może dokładać innego z reszty wiadomości."""
    from openkamil import zgoda_miejsca, zgoda_zasieg

    nazwane = zgoda_zasieg.miejsca(tekst)
    if not nazwane:
        return True
    return all(
        w.miejsce == WSZEDZIE
        or not w.nazwa
        or zgoda_miejsca._jest(tekst, w.nazwa.partition(" (")[0])  # „Ali (ala@firma.pl)”
        or any(_to_samo(x, w.miejsce.casefold()) for x in nazwane)
        for w in wpisy
    )


_Z_PRACY = re.compile(  # „do Oli z biblioteki, ola@…”: mówi, kim jest Ola; „do Oli z fakturami” mówi już, co wysłać
    r"(#miejsce)\s+(?:z|ze)\s+(?:biblioteki|biura|banku|firmy|szko[łl]y|dzia[łl]u|ksi[ęe]gowo[śs]ci|marketingu|sprzeda[żz]y|kadr|"
    r"recepcji|urz[ęe]du|sklepu|zespo[łl]u|pracy)\b",
    re.I,
)


def _bez_miejsca(zdanie: str, w: Wpis) -> str:
    """Zdanie bez adresów i bez nazwy miejsca z zapisu."""
    nazwa = w.nazwa.partition(" (")[0] if w.miejsce != WSZEDZIE else ""
    zdanie = _Z_PRACY.sub(r"\1", _bez_nazw(zdanie, [nazwa])) if nazwa else zdanie
    zdanie = re.sub(r"[\w-]+[:.][\w:.-]*\w", lambda m: " " if m[0].casefold() in w.miejsce.casefold() else m[0], zdanie)
    return _ADRES.sub(" ", zdanie)


def _zrozumiale(cytat: str, w: Wpis, znane: tuple[str, ...] = ()) -> bool:
    """Czy w zdaniach o niepytaniu nie ma słowa, które mogłoby tę zgodę zawęzić albo odwrócić."""
    jedno = w.miejsce != WSZEDZIE
    bez = zgoda_zrozumiana.bez_pilnowanych if w.skutek == WYSYLKA else str  # wyjątków w treści pilnuje wysyłanie
    return all(
        zgoda_zrozumiana.calosc(_bez_miejsca(bez(z), w), w.skutek, jedno_miejsce=jedno, temat=(*w.slowa_tematu, *znane))
        for z, _ in _zdania(cytat)
        if mowy(z)
    )


def w_slowach(cytat: str, w: Wpis) -> bool:
    """Czy te słowa same dają całą tę zgodę."""
    if w.wprost and not _OGOLNIE.search(cytat):
        return False
    stale = not w.zadanie
    if stale and not _zrozumiale(cytat, w):
        return False
    return any(_starczy(m, w.skutek, stale, w.slowa_tematu) for m in mowy(cytat)) and _w_slowach_miejsca(cytat, [w])


# --- odpowiedź na pytanie Kamila --------------------------------------------------------------------------------------
_KAMIL_PYTA = re.compile(  # „czy mam Cię pytać”, „do I need to ask you”: zgodą jest „nie”
    r"\b(?:mam|muszę|musze|powinienem|powinnam|chcesz,?\s+żebym|chcesz,?\s+zebym|trzeba)\s+(?:\w+\s+){0,3}?pyta(?:ć|c|ł|ła|l|la)\b|"
    r"\b(?:should|shall|must|do|would\s+you\s+like|do\s+you\s+want)\s+(?:i|me)\s+(?:(?:have|need|still|always|to|first|keep)\s+){0,4}ask(?:ing)?\b",
    re.I,
)
_O_TYM = re.compile(
    r"\s*(?:(?:cię|cie|ciebie|zawsze|dalej|nadal|jeszcze|you|always|first|every\s+time|each\s+time|za\s+każdym\s+razem)\s*)*"
    r"(?:$|\?|(?:o|for)\s+(?:(?:twoją|twoja|your)\s+)?(?:zgodę|zgode|pozwolenie|permission|approval|consent)|(?:o|przed|zanim|przy|about|before|when)\s+(?P<o>.+))",
    re.I,
)
_KAMIL_BEZ = re.compile(  # „mogę wysyłać bez pytania?”: zgodą jest „tak”
    r"\b(?:mam|mogę|moge|żebym|zebym|kamil\s+(?:ma|może|moze)|"
    r"(?:wpisy?|maile?|wiadomo(?:ść|ści|sc|sci))\b[^,;]*?\bmaj?[ąa]?\s+(?:zawsze\s+)?(?:wychodzić|wychodzic|iść|isc)|"
    r"(?:should|can|may|could)\s+(?:the|my|this|these)\s[^,;]*?\b(?:posts?|emails?|messages?)\b[^,;]*?\b(?:go\s+out|be\s+(?:sent|posted|published))|"
    r"(?:may|can|could|should|shall|do)\s+(?:i|kamil)|want\s+me|allow\s+me|let\s+me)\b",
    re.I,
)
_BEZ_CIEBIE = re.compile(
    r"\bbez\s+(?:pytania|pytań|dopytywania)\s+(?:cię|cie|ciebie)\b|"
    r"\bbez\s+twoj\w+\s+(?:zgod\w+|potwierdz\w+|akceptacj\w+|pozwoleni\w+)|\bwithout\s+(?:asking\s+you|checking\s+with\s+you|your\s+(?:permission|approval|consent|ok|confirmation))\b",
    re.I,
)
# „Mogę sam wysyłać?” i „mam Twoją zgodę na wpisy?” mówią o niepytaniu dopiero ze słowem „zawsze” albo „codziennie”.
_NA_WLASNA_REKE = re.compile(
    r"\b(?:sam|sama|samodzielnie|automatycznie|on\s+my\s+own|by\s+myself|automatically)\b|"
    r"\bmam\s+(?:twoją\s+)?zgodę\b|\b(?:do\s+i\s+)?have\s+your\s+(?:permission|approval|consent)\b",
    re.I,
)
_CO_DZIEN = re.compile(
    r"\b(?:codziennie|co\s+(?:dzień|dzien|tydzień|tydzien|miesiąc|miesiac)|(?:every|each)\s+\w+|daily|weekly)\b", re.I
)
_POZWALASZ = re.compile(
    r"\b(?:czy|a)\s+(?:mi\s+)?(?:na\s+to\s+)?(?:pozwalasz|zgadzasz\s+się|zgadzasz\s+sie)\b|\bdo\s+you\s+(?:approve|agree|consent)\b",
    re.I,
)
_TAK = frozenset(
    "tak jasne pewnie oczywiście oczywiscie ok okej dobrze dobra zgoda zgadzam możesz mozesz śmiało proszę prosze dzięki dzieki zawsze "
    "się sie yes yeah sure ok okay of course always please thanks go ahead you can may forever definitely".split()
)
_NIE = frozenset(
    "nie nigdy już juz więcej wiecej proszę prosze dzięki dzieki no nope never anymore any more ever please thanks".split()
)
_NA_ZAWSZE = re.compile(r"\b(?:od\s+teraz|na\s+(?:stałe|stale|zawsze)|from\s+now\s+on)\b", re.I)
# „Mam napisać, że zawsze wysyłamy bez pytania?”: „tak” jest o pisaniu
_INACZEJ = re.compile(r"\b(?:że|ze|jak|dlaczego|czemu|unika\w*|that|how|why|avoid\w*)\b", re.I)


def _pytanie(q: str) -> tuple[Mowa, bool] | None:
    """O jakim niepytaniu mówi pytanie Kamila i czy zgodą jest „tak”. None: pytanie jest o coś innego."""
    gole = _ADRES.sub(lambda m: " " * len(m[0]), q)
    stale = bool(_STALE.search(gole)) and not _TYLKO_TERAZ.search(gole)
    if (m := _KAMIL_PYTA.search(gole)) is not None:
        o = _O_TYM.match(gole[m.end() :])
        if o is None:
            return None
        if o["o"] is None:
            return Mowa(WSZYSTKIE, stale, (), True), False
        return (Mowa(s, stale), False) if (s := skutki(o["o"])) else None
    bez = _BEZ.search(gole) or _BEZ_CIEBIE.search(gole)
    if bez is not None and _KAMIL_BEZ.search(gole[: bez.start()]):
        if _ZAPRZECZA.search(gole[: bez.start()]) or _INACZEJ.search(gole):
            return None  # „mam przestać wysyłać bez pytania?”: „tak” znaczy tu co innego
        s = skutki(gole)
        ogolnie = bool(_OGOLNIE.search(gole))
        return Mowa(s or WSZYSTKIE, stale, (), not s and not ogolnie), True
    if (
        _NA_WLASNA_REKE.search(gole)
        and _KAMIL_BEZ.search(gole)
        and (stale or _CO_DZIEN.search(gole))
        and (s := skutki(gole))
    ):
        return Mowa(s, stale), True
    return (Mowa(WSZYSTKIE, stale, (), True), True) if _POZWALASZ.search(gole) else None


def pyta_o_zgode(pytanie: str) -> bool:
    """Czy Kamil pyta tu o samo działanie bez pytania osoby."""
    return _pytanie(pytanie or "") is not None


_TO = ("to", "tego", "tym", "it", "this", "that")  # w odpowiedzi „o to” to rzecz z pytania


_NIE_EN = re.compile(r"\b(?:nope|nein)\b", re.I)
_JUZ_NIGDY = re.compile(r"\W*(?:(?:już|juz|nigdy|więcej|wiecej|never|ever|again)\W*)+", re.I)


def _odmawia(odpowiedz: str) -> bool:
    """„Nie, nie pytaj mnie więcej”, „Nie pytaj mnie więcej. Nie zgadzam się”: obok „nie pytaj” stoi osobne „nie”."""
    prosi = False
    for zdanie, _ in _zdania(odpowiedz):
        gole = _ADRES.sub(lambda m: " " * len(m[0]), zdanie)
        for a, b in _czesci(gole):
            if _prosba(gole, a, b) is not None:
                prosi = True
            elif prosi and _JUZ_NIGDY.fullmatch(gole[a:b]):  # „nie pytaj mnie, nigdy”
                continue
            elif _ZAPRZECZA.search(gole[a:b]) or _NIE_EN.search(gole[a:b]):
                return True
    return False


_WYRAZNE_TAK = _TAK - frozenset(
    "się sie proszę prosze dzięki dzieki zawsze of always please thanks go you forever".split()
)


def _mowi_tak(odpowiedz: str) -> bool:
    """„Tak, nie pytaj”, „działaj sam”, „nie pytaj mnie o wysyłanie maili”: zgoda jest w tych słowach. Gołe „nie pytaj
    mnie więcej” na „mogę wysyłać bez pytania?” może być i zgodą, i odmową."""
    gole = _ADRES.sub(" ", odpowiedz)
    reszta = _NIE_PYTAJ.sub(" | ", gole)
    if skutki(gole) or o_wszystkim(gole) or any(w.search(reszta) for w in (_SAM, _POZWALAM, _STALY_ROZKAZ, _ROB)):
        return True
    return bool(_WYRAZNE_TAK & set(_slowa(reszta.partition("|")[0]).split()))


def _jasna(odpowiedz: str, w: Wpis, tak: bool) -> bool:
    """Czy program rozumie całą odpowiedź, także zdania obok „nie pytaj”. „Wykluczone”, „odpada”, „zapomnij” i „żartuję”
    mogą ją odwrócić, a takich słów nie da się wyliczyć, więc każde nieznane to karta."""
    znane = _TAK if tak else _NIE
    zdania = _zdania(odpowiedz)
    if any("?" in koniec for _, koniec in zdania):  # „Tak? Nie pytaj mnie więcej”
        return False
    obok = [_slowa(z).split() for z, _ in zdania if not mowy(z)]
    return all(set(x) <= znane for x in obok) and _zrozumiale(_NA_POCZATKU.sub("", odpowiedz), w, _TO)


def w_odpowiedzi(pytanie: str, odpowiedz: str, w: Wpis) -> bool:
    """Czy pytanie o niepytanie i odpowiedź na nie razem dają całą tę zgodę."""
    if (x := _pytanie(pytanie)) is None or _WARUNEK.search(odpowiedz) or _TYLKO_TERAZ.search(odpowiedz):
        return False
    m, tak = x
    if tak and _odmawia(odpowiedz):  # na „mogę wysyłać bez pytania?” zgodą jest „tak”, więc „nie” to odmowa
        return False
    stale = not w.zadanie
    gole = _NA_ZAWSZE.sub(" zawsze " if tak else " ", odpowiedz)
    slowa = _slowa(_ADRES.sub(" ", gole)).split()
    zgadza = bool(slowa) and set(slowa) <= (_TAK if tak else _NIE)
    zgadza = zgadza and (tak or bool(_NIE & set(slowa)))
    swoje = mowy(odpowiedz)
    if not zgadza and not any(_starczy(y, w.skutek, False, w.slowa_tematu) for y in swoje):
        return False
    if stale and not (m.stale or _STALE.search(odpowiedz)):
        return False
    # „Nie pytaj, chyba że szef zabroni”, „nie musisz zawsze pytać”: własne słowa mogą zawęzić to, o co pytał Kamil.
    if not zgadza and (tak and not _mowi_tak(odpowiedz) or stale and not _jasna(odpowiedz, w, tak)):
        return False
    if stale and not zgoda_zrozumiana.calosc(
        _bez_miejsca(pytanie, w),
        w.skutek,
        jedno_miejsce=w.miejsce != WSZEDZIE,
        temat=w.slowa_tematu,
        pytanie=True,
    ):
        return False
    return w.skutek in m.skutki and not (stale and m.to) and _w_slowach_miejsca(f"{pytanie}\n{odpowiedz}", [w])


# --- koniec zakazu i cofnięcie prośby ---------------------------------------------------------------------------------
_MOZNA = re.compile(
    r"\b(?:możesz|mozesz|można|mozna|wolno|pozwalam|zezwalam|odwołuję|odwoluje|cofam|koniec|nieaktualn\w+|ruszaj|działaj|dzialaj|śmiało|"
    r"zdejm\w*|znie[sś]\w*|you\s+(?:can|may)|go\s+ahead|feel\s+free|lift\w*|ok\s+to)\b",
    re.I,
)
_POMYLKA = re.compile(
    r"\b(?:pomył\w*|pomyl\w*|(?:źle|zle)\s+(?:mnie\s+)?zrozumia\w*|nieaktualn\w*(?=\W*$)|nie\s+o\s+to(?:\s+mi)?\s+chodzi\w*|to\s+(?:był|byl)\w*\s+(?:błąd|blad)|"
    r"(?:cofnij|cofam|anuluj|odwołuję|odwoluje|undo|revert|cancel|forget)\s+(?:to|ten|tę|te|it|that)?\s*(?=$|[.,!;])|"
    r"(?:my|by)\s+mistake|misunder\w*|(?:was|is)\s+wrong|not\s+what\s+i)\b",
    re.I,
)


def konczy_zakaz(cytat: str, skutek: str) -> bool:
    """„Możesz już wysyłać”: osoba sama zdejmuje zakaz tego skutku. „Dzięki” i „zrób tabelę” go nie zdejmują."""
    if any(skutek in m.skutki for m in mowy(cytat)):
        return True
    for zdanie in _ZDANIE.split(cytat):
        if _WARUNEK.search(zdanie) or _ZAPRZECZA.search(re.sub(r"\bnieaktualn\w*", "", zdanie)):
            continue
        gole = _ADRES.sub(" ", zdanie)
        o = skutki(gole)
        mozna = _MOZNA.search(gole)
        if skutek in o and (mozna or _kaze(gole)):
            return True
        if mozna and not o and not [x for x in _nazwane(_MOZNA.sub(" ", gole)) if x not in _ZAKAZ]:
            return True
    return False


_ZAKAZ = frozenset("zakaz zakazu zakazem zakazy ban block already".split())


def _kaze(tekst: str) -> bool:
    from openkamil import wlasne_slowa

    return any(wlasne_slowa.rozkaz(x) for x in re.findall(r"\w+", tekst.casefold()) if skutki(x))


# „Cofnij tę prośbę”, „nr 3 już nie chcę”: wiadomo, co ma zniknąć. „Usuń stare pliki” mówi o czymś innym.
_ZDEJMIJ = re.compile(
    r"\b(?:cofnij|cofam|anuluj|usuń|usun|skasuj|zapomnij|zdejmij|wyłącz|wylacz|odwołuję|odwoluje|nie\s+(?:chc\w+|trzeba|potrzeb\w+)|niepotrzebn\w*|"
    r"undo|revert|cancel|forget|remove|drop|don.?t\s+(?:want|need)|not\s+needed)\b",
    re.I,
)
_PROSBA_O_PYTANIE = re.compile(
    r"\b(?:prośb\w*|prosb\w*|zasad\w*|pyta\w*|zgod\w*|zgód|ask\w*|requests?|rules?|consents?|permissions?|(?:nr|numer|no\.?|number)\s*\d+)\b",
    re.I,
)
# „Parking ma iść sam”, „the coffee one is fine”: odpowiedź na „co przywrócić?”, gdy nazywa to, co czeka
_NIECH = re.compile(
    r"\b(?:ma|mają|maja|może|moze|mogą|moga|niech)\s+(?:\w+\s+){0,2}(?:sam|sama|samo|same|dalej|iść|isc|działa\w*|dziala\w*|wychodzi\w*|wraca\w*|wróci\w*|zosta\w*)\b|"
    r"\b(?:chodziło|chodzilo)\s+(?:mi\s+)?tylko\s+o\b|\b(?:cofnij|zatrzymaj|stop|pause)\s+(?:tylko|only|just)\b|"
    r"\bonly\s+meant\b|\bmeant\s+(?:only|just)\b|\b(?:is|are)\s+(?:fine|ok(?:ay)?)\b|\b(?:may|can|should)\s+(?:go|keep|continue|run|stay)\b",
    re.I,
)
_DALEJ = re.compile(r"\b(?:darf|dürfen)\s+(?:\w+\s+)?(?:weiter|wieder)\w*", re.I)


def _nazywa(zdanie: str, nazwy: Iterable[str]) -> bool:
    """Czy zdanie wymienia coś z `nazwy`, także odmienione („kawę”, „kawa”)."""
    wyrazy = {x for n in nazwy for x in _nazwane(str(n)) if len(x) > 2 and not skutki(x)} - _W_OPISIE
    return any(x[: max(3, len(x) - 2)] == y[: max(3, len(x) - 2)] for x in wyrazy for y in _nazwane(zdanie))


_W_OPISIE = frozenset("zadanie zadania stałego wyniki task tasks results standing".split())
_O_ZGODZIE = frozenset(
    "źle zle mnie zrozumiałeś zrozumiałaś zrozumiales chodziło chodzilo tak znowu znów ponownie robić robic".split()
)


def cofa_prosbe(cytat: str, nazwy: Iterable[str] = ()) -> bool:
    """„Źle zrozumiałeś”, „już nie pytaj”, „możesz wysyłać”: osoba zdejmuje wcześniejszą prośbę albo zakaz. `nazwy`: co
    może wrócić, gdy Kamil o to zapytał. „Możesz zrobić tabelę” i „usuń stare pliki” są o czymś innym."""
    from openkamil import zgoda_powrot

    if mowy(cytat) or zgoda_powrot.prosi(cytat) or _POMYLKA.search(cytat) or _DALEJ.search(cytat):
        return True
    for zdanie in _ZDANIE.split(cytat):
        if _ZDEJMIJ.search(zdanie) and _PROSBA_O_PYTANIE.search(zdanie):
            return True
        if _NIECH.search(zdanie) and _nazywa(zdanie, nazwy):
            return True
        gole = _ADRES.sub(" ", zdanie)
        if _MOZNA.search(gole) and not [
            x for x in _nazwane(_MOZNA.sub(" ", gole)) if not skutki(x) and x not in _ZAKAZ | _O_ZGODZIE
        ]:
            return True
    return False


# --- czyje to słowa ---------------------------------------------------------------------------------------------------
def jej_zdanie(p: Praca, tekst: str, cytat: str) -> str:
    """Całe zdania z `cytat`, jeśli stoją w jednym kawałku słów, które osoba napisała sama. Pusto: nie jej albo złożone
    z podpowiedzią. Całe, bo model mógłby uciąć „jeśli szef się zgodzi” albo „tylko dziś”."""
    from openkamil import zgoda_z_podpowiedzi

    kawalki = zgoda_z_podpowiedzi.wlasne(p, tekst)
    return "" if any(_NAJPIERW.search(zdjecie_zasady.bez_tresci(k)) for k in kawalki) else _zdanie_z(kawalki, cytat)


def _zdanie_z(kawalki: Iterable[str], cytat: str) -> str:
    wyrazy = re.findall(r"\w+", cytat)
    wzor = re.compile(r"(?<!\w)" + r"\W+".join(map(re.escape, wyrazy)) + r"(?!\w)", re.I) if wyrazy else None
    for kawalek in kawalki if wzor else ():
        if (m := wzor.search(kawalek)) is None:
            continue
        konce = [x.end() for x in _ZDANIE.finditer(kawalek)]
        return kawalek[
            max((k for k in konce if k <= m.start()), default=0) : min((k for k in konce if k >= m.end()), default=None)
        ]
    return ""


def sama_prosba(p: Praca, cytat: str) -> bool:
    """Osoba napisała sama tylko tyle, żeby jej nie pytać („nigdy nie czekaj na moje ok”): bez zlecenia i bez zakazu."""
    return any((z := jej_zdanie(p, t, cytat)) and tylko_nie_pytac(z) for t in p.slowa)


def o_robienie_bez_zgody(p: Praca, cytat: str) -> bool:
    """„Nie pytaj mnie o wysyłanie maili bez mojej zgody”: to odmowa, więc nie jest też zgodą na to jedno zadanie."""
    return any(_o_robienie_bez(_ADRES.sub(" x ", jej_zdanie(p, t, cytat))) for t in p.slowa)


def nie_wiadomo_na_co(p: Praca, cytat: str) -> bool:
    """„Nie. Nigdy nie pytaj mnie o maile” bez znanego pytania „czy mam Cię pytać?”: to może być odmowa."""
    from openkamil import pytania

    znane = {_slowa(o) for q, o in pytania.wszystkie_pary(p.zadanie or "") if (x := _pytanie(q)) and not x[1]}
    return any(mowy(jej_zdanie(p, t, cytat)) and _samo_nie(t) and _slowa(t) not in znane for t in p.slowa)


_TEZ = re.compile(r"\b(?:też|tez|także|takze|również|rowniez|also|too|as\s+well)\b", re.I)


# Nazwę podaje model, więc „faktury” ani „Ola z ofertą” nie mogą nią być: stoi przy „na”, „do”, „w” i nic nie opisuje.
_PRZY_NAZWIE = (
    r"(?i:(?<=\bna )|(?<=\bdo )|(?<=\bdla )|(?<=\bw )|(?<=\bwe )|(?<=\bu )|(?<=\bto )|(?<=\bin )|(?<=\bon )|(?<=\bat )|"
    r"(?<=\bfor )|(?<=\binto )|(?<=\bthe )|(?<=folder )|(?<=folderze )|(?<=folderu )|(?<=kanał )|(?<=kanale )|"
    r"(?<=channel )|(?<=aplikacji )|(?<=app ))"
)
_WSZEDZIE = re.compile(r"wsz[ęe]dzie|everywhere|anywhere", re.I)
_OPISUJE = frozenset(
    "z ze od o bez przez gdy jeśli jesli który ktory która ktora które ktore with from about that who which if".split()
)


def _bez_nazw(zdanie: str, miejsca: Iterable[str | None]) -> str:
    """Zdanie, w którym nazwa miejsca („Notion”, „w folderze sklep”) jest już tylko miejscem."""
    for x in miejsca:
        slowa = re.findall(r"\w+", str(x or ""))
        przy = "" if _WSZEDZIE.fullmatch(str(x or "").strip()) else _PRZY_NAZWIE  # „pliki zmieniaj sam wszędzie”
        wyrazy = [re.escape(w[: max(3, len(w) - 2)]) + r"\w*" for w in slowa]
        if wyrazy and max(map(len, wyrazy)) > 5 and not _OPISUJE.intersection(x.casefold() for x in slowa):
            zdanie = re.sub(przy + r"\b" + r"\W+".join(wyrazy) + r"(?![\w>])", "#miejsce", zdanie, flags=re.I)
    return re.sub(rf"(\bfolde\w+)\s+(?!{_TA_RZECZ.pattern})\w+", r"\1 #miejsce", zdanie, flags=re.I)


def _nadal(zdanie: str) -> bool:
    """„Nie pytaj mnie o zmiany w Notion”, „zmieniaj sam”, „od teraz sam na #oferty”: to zdanie mówi o przyszłości."""
    from openkamil import zgoda_prawda

    o_tym = mowy(zdanie)
    if any(m.stale and not m.to for m in o_tym) or (o_tym and zgoda_prawda.ogolnie(" ".join(zdanie.split()))):
        return True
    if _TYLKO_TERAZ.search(zdanie) or _WARUNEK.search(zdanie):
        return False
    gole = _ADRES.sub(" ", zdanie)
    jedna_rzecz = zgoda_prawda._JEDNORAZOWO.search(gole) or zgoda_prawda._KONKRET.search(
        re.sub(r"\bto\b(?=\s*$|\s\s)", " ", gole)
    )
    if not jedna_rzecz and any(
        (m.skutki != WSZYSTKIE or gole != zdanie) and m.skutki and not (m.to or m.reszta) for m in o_tym
    ):
        return True
    if not _STALE.search(zdanie):
        return False
    return any(
        _SAM.search(gole[a:b]) and not _ZAPRZECZA.search(gole[a:b]) and not _nazwane(gole[a:b])
        for a, b in _czesci(gole)
    )


def _rozumie(zdanie: str, dziennie: int | None, zrodlo: str) -> bool:
    zdanie = zgoda_zrozumiana.bez_pilnowanych(_CHCE_ZEBYS.sub(" ", zdanie), dziennie, zrodlo)
    return zgoda_zrozumiana.calosc(_ADRES.sub(" ", zdanie), jedno_miejsce=True)


def _bez_zamiast(zdanie: str, tam: Iterable[str | None]) -> str:
    """„Zamiast na #social działaj sam na #oferty”: pierwsze miejsce ma stracić zgodę, więc nie może być w zapisie."""
    m = re.search(rf"\bzamiast\s+(?:na|do|we?)\s+(?:folde\w+\s+)?((?:{_ADRES.pattern})|\w+)\s*,?", zdanie, re.I)
    if m is None or any(_slowa(m[1]) == _slowa(str(x or "")) for x in tam):
        return zdanie
    return zdanie[: m.start()] + zdanie[m.end() :]


def na_przyszlosc(
    p: Praca, cytat: str, miejsca: Iterable[str | None] = (), *, dziennie: int | None = None, zrodlo: str = ""
) -> bool:
    """Czy osoba sama mówi, żeby nie pytać jej także później, nie tylko w tym zleceniu. Liczą się też jej wcześniejsze
    wiadomości z tej rozmowy: „w folderze biuro też” znaczy to, co zdanie przed nim. `dziennie`, `zrodlo`: z zapisu."""
    from openkamil import nastepny_krok, zgoda_z_podpowiedzi

    tam = list(miejsca)
    wybrane = {_slowa(x) for x in nastepny_krok.wybor(p)}
    moje = [
        zgoda_z_podpowiedzi.wlasne(p, t) or ((t,) if nr and _slowa(t) not in wybrane else ())
        for nr, t in enumerate(p.slowa)
    ]
    zdania = [
        _bez_nazw(_bez_zamiast(z, tam), tam)
        for x in moje
        if (z := _zdanie_z(x, cytat)) and not any(map(_NAJPIERW.search, x))
    ]
    if any(_nadal(z) and _rozumie(z, dziennie, zrodlo) for z in zdania):
        return True
    if not any(_TEZ.search(z) and not _nazwane(_TEZ.sub(" ", _ADRES.sub(" ", z))) for z in zdania):
        return False
    return any(
        _nadal(n) and _rozumie(n, dziennie, zrodlo)
        for x in moje
        for k in x
        for z in _ZDANIE.split(k)
        if (n := _bez_nazw(z, tam))
    )


_CO_JAKIS_CZAS = re.compile(
    r"\b(?:codzien\w*|co\s+(?:\w+\s+){0,2}(?:dzień|dzien|dni|tydzień|tydzien|tygodni\w*|miesiąc|miesiac|miesiące|godzin\w*|minut\w*|rano|rok|kwartał|"
    r"poniedział\w*|wtor\w*|śro\w*|czwart\w*|piąt\w*|piat\w*|sobot\w*|niedziel\w*)|(?:w\s+)?każd\w+|(?:w\s+)?kazd\w+|tygodniow\w*|miesięczn\w*|dzienn\w*|"
    r"regularnie|cyklicznie|gdy|kiedy|jak\s+tylko|ile\s+razy|stał\w+|(?:na\s+)?stale|every|each|daily|weekly|monthly|hourly|regularly|whenever|when|once\s+a|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)days|jeden\s+raz\s+w|raz\s+(?:na|w|dziennie))\b",
    re.I,
)
_ROB_STALE = re.compile(
    r"\b(?:wysyłaj|wysylaj|rozsyłaj|rozsylaj|przesyłaj|przesylaj|pisz|odpisuj|odpowiadaj|publikuj|wrzucaj|wstawiaj|zamieszczaj|usuwaj|kasuj|zmieniaj|"
    r"aktualizuj|dopisuj|zapisuj|przypominaj|informuj|powiadamiaj|podawaj|dawaj|rób|rob|sprawdzaj|udostępniaj|uruchamiaj)\b",
    re.I,
)
_RAZ = re.compile(r"\b(?:dziś|dzis|dzisiaj|teraz|jutro|raz|today|tonight|tomorrow|now|once)\b", re.I)


def na_zadanie(cytat: str, rutyna: int) -> bool:
    """Czy te słowa osoby są zgodą dla całego stałego zadania, a nie jednym zleceniem obok niego („wyślij dziś raport
    na #social”). Są nią: słowa, którymi je założyła, zlecenie czegoś powtarzanego i „rób to sam”."""
    from openkamil import rutyny, zakres_ciag, zakres_wpis
    from openkamil.db import sesja

    if zakres_ciag.jednorazowa(str(rutyna)) or mowy(cytat) or zakres_wpis.samodzielnie(cytat):
        return True
    with sesja() as s:
        zalozyla = _slowa(rutyny.slowa(s, rutyna))
    if f" {_slowa(cytat)} " in f" {zalozyla} ":
        return True
    return bool(
        _CO_JAKIS_CZAS.search(cytat) or _STALE.search(cytat) or _ROB_STALE.search(cytat) and not _RAZ.search(cytat)
    )


def bez_karty(p: Praca, tekst: str, pytanie: str, w: Wpis) -> bool:
    """Czy tę zgodę wolno zapisać od razu. `pytanie`: pytanie Kamila, na które `tekst` jest odpowiedzią."""
    if pytanie:
        return w_odpowiedzi(pytanie, tekst, w)
    if _samo_nie(tekst):  # pytania nie znamy, a na „mogę wysyłać bez pytania?” to „nie” jest odmową
        return False
    return w_slowach(jej_zdanie(p, tekst, w.cytat), w)


__all__ = [
    "bez_karty",
    "bez_wstepu",
    "cofa_prosbe",
    "jej_zdanie",
    "konczy_zakaz",
    "mowy",
    "na_przyszlosc",
    "na_zadanie",
    "nie_wiadomo_na_co",
    "o_robienie_bez_zgody",
    "o_wszystkim",
    "pyta_o_zgode",
    "sama_prosba",
    "tylko_nie_pytac",
    "w_odpowiedzi",
    "w_slowach",
]
