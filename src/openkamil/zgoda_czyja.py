"""Czy słowa „bez pytania”, „nie pytaj mnie”, „masz stałą zgodę” są zgodą tej osoby.

Zgodą jest polecenie albo pozwolenie: „wysyłaj to bez pytania”, „możesz wysyłać to bez pytania”, „chcę, żebyś wysyłał”.
Nie jest nią pytanie („czy wysłałeś to bez pytania?”), pretensja i opis tego, co było („wysłałeś to bez pytania”), ani
cudze słowa („Anna mówiła, żeby wysyłać faktury bez pytania”), ani treść dla kogoś innego („napisz Annie, że może wysyłać
faktury bez pytania”). Liczy się budowa zdania, w którym te słowa stoją. Gdy nie
wiadomo, zgody nie ma i człowiek widzi zwykłą kartę."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise

from openkamil.wlasne_slowa import _CO_ILE, _CZYTANIE, _OTWIERA, _ROZKAZY, _norm, rozkaz

_ADRES = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|<[#@!][^>\s]*>|https?://\S+")
_BEZ_CZEGO = re.compile(r"(?<![\w-])(bez)(\s+\w+)", re.I)
_KONIEC = re.compile(r"[.!?…]+(?=\s|$|[)\"”»])|\n+")
_DZIELI = re.compile(
    r"[;–—()]|[,:](?!\d)|\s-\s|(?<![\w-])(?:i|oraz|a|ale|lecz|potem|następnie|nastepnie|więc|wiec|bo)(?![\w-])"
    # Zdanie podrzędne zaczyna się też bez przecinka: „Anna mówiła żeby wysyłać”.
    r"|(?<![\w-])(?=(?:że|ze|iż|żeby\w{0,5}|zeby\w{0,5}|aby\w{0,5}|gdyby\w{0,5}|czy|któr\w+|ktor\w+)(?![\w-])(?!\s+mn))",
    re.I,
)
_WYRAZ = re.compile(r"[\w'’]+")
_ZEBY = re.compile(r"^(?:ze|a|gdy)?by(?:m|s|scie|smy)?$")
_ZE = {"ze", "iz"}
_PRZEKAZUJE = re.compile(  # „napisz Annie, że…”, „przetłumacz: …”: dalej stoi treść dla kogoś innego
    r"^(?:(?:na|od|do)?pisz|(?:od|prze|pod)?powiedz|powiadom|(?:po)?informuj|przekaz|(?:prze)?tlumacz|popros|przypomnij|"
    r"oglos|(?:wy|prze|pode|ode)slij|wrzuc|opublikuj|wstaw|zacytuj|tell|write|reply|remind|notify|translate|post|message)$"
)
_POZWOL = re.compile(r"^(?:kaz|nakaz|pozwol|zezwol|polec|zlec)$")
_CYTAT = re.compile(r"[„“”\"«»]([^„“”\"«»]*)[„“”\"«»]")
_KTORY = re.compile(r"^ktor\w+$|^co$")
_PYTAJNE = set(
    "czy co kto kogo komu gdzie ile czemu dlaczego skad jaki jaka jakie jakim kiedy jak odkad why how who did do does was "
    "were have has is are".split()
)
_GRZECZNIE = set("mozesz mozecie moglbys moglabys moglibyscie mogloby zechcesz zechcialbys zechcialabys".split())
_WOLNO = _GRZECZNIE | set(
    "masz macie musisz musicie bedziesz bedziecie wolno mozna trzeba niech pozwalam zezwalam zgadzam upowazniam".split()
)
_ZAKRYWA_PRZESZLY = set("bedzie bedziesz bedziecie beda bede niech".split())  # „będziesz wysyłał”, a nie „wysyłał”
_WYSYLA = (
    r"(?:(?:po|wy|prze|do|roze|ze|ode|na)?(?:sl|syl)|(?:na|od|do|wy|prze|po)?pis|(?:od|po|do)powiad|(?:od|do)?powiedz|"
    r"(?:o|wy)?publik|(?:za|w|wy|pod|do)?rzuc|(?:do|po)?da|(?:prze|po|w)?kaz|wstawi|udostepni|odpis|zrob|rob|zamies|"
    r"informow|powiadom|zglos|pyta|zapyta|uzy|usun|skasow|zmien|zaplac|kupi|zamowi)"
)
_PISZA = r"(?:sl|syl|pis|publik|rzuc|kaz|udostepni|wstawi)"
_OSOBA_PRZESZLA = re.compile(r"[aeiouy]l(?:em|am|es|as|ismy|ysmy|iscie|yscie)$|szedl(?:em|es)$|szlas$")
_JA_PRZESZLA = re.compile(r"[aeiouy]l(?:em|am|ismy|ysmy)$")
_TY = re.compile(r"[aeiouy]l(?:es|as|iscie|yscie)$|\w{2,}(?:asz|esz|isz|ysz|acie|ecie|icie|ycie)$")
_ON_PRZESZLA = re.compile(r"[aeiouyąęó]ł[aoy]?$|szedł$|szł[aoy]$")
_ON_BEZ_OGONKOW = re.compile(rf"^{_WYSYLA}\w*[aeiy]l(?:[aoiy])?$|\w*sz(?:edl|l[aoy])$|^{_WYSYLA}\w*(?:an|on)o$")
_NIE_CZASOWNIK = re.compile(
    r"^(?:kanal|artykul|material|(?:od|roz|po|u|wy|prze)?dzial|tytul|protokol|szczegol|zespol|stol|cal|mal|stal|bial|zl|sil|"
    r"skal|szkol|mil|dol|gor|detal|hal|e?mail|portal|kwartal|oryginal|wspanial|doskonal|trwal|ogol)\w{0,3}$|"
    r"^(?:files|profiles|rules|roles|schedules|modules|sales)$"  # kończą się jak „pytałeś”
)
_TERAZ_ON = re.compile(  # „Ola wysyła maile”, „wysyłam”: opis, a nie polecenie; „wpisy” i „wysyłki” to rzeczowniki
    r"^\w*(?:(?:syla|rzuca|udostepnia|wstawia|powiada)(?:m|my|ja)?|sl(?:e|a|emy)|pisz(?:e|a|emy)|"
    r"(?:pis|publik|kaz)uj(?:e|a|emy))$"
)
_SAMO_IDZIE = re.compile(r"^(?:idzie|ida|leci|leca|wychodzi|wychodza)$")  # „maile idą bez pytania”
_TERAZ_TY = re.compile(r"^\w{3,}(?:asz|esz|isz|ysz)$")
_BEZOKOLICZNIK = re.compile(r"^\w{2,}(?:[aeiuy]c|sc|zc)$")
_OD_TERAZ = set(
    "teraz jutra jutro dzis dzisiaj zawsze codziennie co kazdy kazda kazde kazdego kazdej nastepne nastepnym nastepny "
    "nastepna kolejne kolejny kolejna kolejnym pozostale reszte reszta dalej przyszlosc przyszlosci rano wieczorem "
    "poniedzialku tygodnia odtad".split()
)
_ZNOWU = set("znowu znow ciagle wciaz ostatnio przedtem wczoraj wczesniej nadal niestety".split())
# Kto mówi, każe, chce albo pozwala. Osobę („mówiłem”, „mówiła”, „mówisz”) widać po końcówce.
_MOWI = re.compile(
    r"^(?:po|na|od|za|wy|prze|u|ob|do|ws|przy|s|z|ze|ro)?(?:mow|mawi|wiedz|powiedz|powiad|pis|kaz|pros|chc|chci|wol|twierdz|"
    r"waz|suger|pozwol|pozwal|zwol|zwal|zgodz|zgadz|zycz|oczek|wymag|sadz|mysl|obiec|radz|pewn|krzy|wspom|wspomin|"
    r"decydow|zadecyd|leci|lec|przekaz|podkresl|zaznacz|zaproponow|proponow|domag|zada|informow|pyta|odpowi)\w*$"
)
_MOWI_TERAZ = re.compile(  # „Anna chce”; pełne formy, bo „odpowiedzi”, „powiadomienia” i „pisma” to rzeczowniki
    r"^(?:mow(?:i|ia)|mawia|(?:po)?wie(?:dza)?|(?:na|do)?pisz[ea]|kaz[ea]|(?:po)?pros(?:i|za)|chc[ea]|woli|twierdz[ia]|"
    r"uwaza(?:ja)?|(?:suger|oczek|obiec|decyd|przekaz|propon|inform|nakaz)uj[ea]|(?:po|ze)zwala(?:ja)?|zgadza(?:ja)?|"
    r"zycz[ya]|wymaga(?:ja)?|sadz[ia]|mysl[ia]|radz[ia]|krzycz[ya]|(?:wspomin|zlec|polec|zaznacz|domag|odpowiad)a(?:ja)?|"
    r"podkresla(?:ja)?|zapewnia(?:ja)?|(?:za)?pyta(?:ja)?)$"
)
_NAPISANO = re.compile(
    r"^(?:napisan|(?:po)?wiedzian|(?:na|roz)?kazan|(?:po)?proszon|mowion)[oe]$"
)  # „w mailu jest napisane, żeby…”
_CHCESZ = set("chcesz chcecie wolisz wolicie uwazasz uwazacie pytasz".split())  # „możesz wysyłać, co chcesz”
_WLASNE = re.compile(  # „proszę”, „wolałbym”: pierwsza osoba widoczna mimo braku ogonków
    r"^(?:prosze|prosimy|chcialbym|chcialabym|wolalbym|wolalabym|chcemy|wole|pozwalam|zgadzam|umow\w*|ustal\w*|\w+[ail]lismy)$"
)
_UMOWA = re.compile(r"^(?:umow|ustal|dogad|zgod|zgadz|zdecyd|postanow|przyjm)\w*$")
_GDY = set("jesli jezeli jak gdy kiedy jakby gdyby skoro".split())
_PODOBNO = set("podobno ponoc rzekomo wedlug wg zdaniem".split())
_KROTKO = set("ok okej okay dobrze dobra jasne zgoda prawda tak co nie pasuje moze byc please".split())  # „…, ok?”
_KAMIL = re.compile(r"^kamil\w{0,3}$")
_ONI = set("on ona oni one ono jej jego ich ktos wszyscy".split())


@dataclass(frozen=True)
class _Czesc:
    od: int
    do: int
    surowe: tuple[str, ...]  # tak, jak napisane, bez znaków między wyrazami

    @property
    def s(self) -> tuple[str, ...]:
        return tuple(_norm(x) for x in self.surowe)


def _zdanie(t: str, od: int, do: int) -> tuple[int, int, bool]:
    poczatek = 0
    for m in _KONIEC.finditer(t):
        if m.end() <= od:
            poczatek = m.end()
        elif m.start() >= do:
            return poczatek, m.start(), "?" in m[0]
    return poczatek, len(t), False


def _czesci(t: str, od: int, do: int) -> list[_Czesc]:
    wynik, a = [], od
    for m in [*_DZIELI.finditer(t, od, do), None]:
        b, dalej = (m.start(), m.end()) if m is not None else (do, do)
        if slowa := tuple(_WYRAZ.findall(t[a:b])):
            wynik.append(_Czesc(a, b, slowa))
        a = dalej
    return wynik


def _podmiot(c: _Czesc, i: int) -> bool:
    """Czy przed `i`-tym wyrazem stoi ktoś albo coś innego niż Kamil („Anna chce”), a nie sam wstęp („więc chce”)."""
    return any(
        x in _ONI or (x not in _OTWIERA | _ZE | {"nie", "to", "zeby", "ja", "bardzo", "juz"} and not _KAMIL.match(x))
        for x in c.s[:i]
    )


def _cudze(c: _Czesc) -> bool:
    """Czy tę część mówi, każe albo chce ktoś inny niż ta osoba: „Anna mówiła”, „szef każe”, „napisałeś”."""
    pierwsze = next((x for x in c.s if x not in _OTWIERA), "")
    if _GDY & set(c.s[:2]):  # „jeśli Anna napisze, odpisz jej” to warunek, a nie jej słowa
        return False
    if pierwsze in _PODOBNO and not {"mnie", "nas"} & set(c.s[:3]):
        return True
    for i, (surowe, x) in enumerate(zip(c.surowe, c.s, strict=True)):
        if _NAPISANO.match(x):
            return True
        if not _MOWI.match(x) or x in _CHCESZ or _WLASNE.match(x) or rozkaz(x) or _BEZOKOLICZNIK.match(x):
            continue
        if _JA_PRZESZLA.search(x) or re.search(r"(?:ę|[aei]m|[aei]my)$", surowe.casefold()):
            continue
        if _TY.search(x) or _ON_PRZESZLA.search(surowe.casefold()) or re.search(r"[aeiy]l[aoiy]?$", x):
            return True
        if _MOWI_TERAZ.match(x) and _podmiot(c, i):
            return True  # „Anna chce”; samo „chce, żebyś…” to zwykle „chcę” bez ogonków
    return False


def _rozkazuje(c: _Czesc) -> bool:
    """Polecenie w tej części. Imię („Mikołaj”) i „wczoraj” wyglądają jak polecenie, więc przy opisie się nie liczą."""
    opis = _bylo(c)
    for surowe, x in zip(c.surowe, c.s, strict=True):
        if rozkaz(x) and (not opis or x in _ROZKAZY or (surowe[:1].islower() and x != "wczoraj")):
            return True
    return False


def _bylo(c: _Czesc) -> bool:
    """„wysłałeś”, „poszedł”, „wysłałem”: to już było."""
    if _ZAKRYWA_PRZESZLY & set(c.s) or any(map(_ZEBY.match, c.s)):
        return False
    for i, (surowe, x) in enumerate(zip(c.surowe, c.s, strict=True)):
        if _NIE_CZASOWNIK.match(x) or (i and surowe[:1].isupper()):  # „raporty dla Michała”
            continue
        if _OSOBA_PRZESZLA.search(x) or _ON_PRZESZLA.search(surowe.casefold()) or _ON_BEZ_OGONKOW.match(x):
            return True
    return False


def _kazano(c: _Czesc) -> bool:
    """„Miałeś wysyłać”, „prosiłem o”, „pozwoliłam ci”: przypomnienie własnego polecenia, a nie opis wysyłki."""
    if any(re.match(r"mial(?:es|as)$", x) for x in c.s) and any(map(_BEZOKOLICZNIK.match, c.s)):
        return True
    return any(_JA_PRZESZLA.search(x) and _MOWI.match(x) and not re.match(r"\w*(?:pis|pyta|mysl)", x) for x in c.s)


def _ktos_inny_moze(c: _Czesc) -> bool:
    """„Anna może wysyłać”, „mogę wysłać”: pozwolenie nie dla Kamila."""
    for i, x in enumerate(c.s):
        dalej = any(_BEZOKOLICZNIK.match(y) and re.search(rf"{_PISZA}|pyta", y) for y in c.s[i + 1 :])
        if x in {"moge", "mozemy", "musze", "musimy"} and dalej:
            return True
        if x in {"moze", "moga", "ma", "maja", "musi", "musza", "powinna", "powinien"} and dalej and _podmiot(c, i):
            return not any(map(_KAMIL.match, c.s[:i]))
    return False


def _opisuje(c: _Czesc, wczesniej: list[_Czesc], zdanie: set[str]) -> bool:
    """Część mówi, jak jest albo było, zamiast kazać lub pozwolić."""
    if _kazano(c):
        return False
    if _bylo(c) or _ktos_inny_moze(c):
        return True
    if _WOLNO & set(c.s) or any(map(_ZEBY.match, c.s)):
        return False
    if any(
        _TERAZ_TY.match(x) or _SAMO_IDZIE.match(x) for x in c.s
    ):  # „od jutra wysyłasz raporty bez pytania” każe, „wysyłasz to bez pytania” nie
        if any(_UMOWA.match(x) for w in wczesniej for x in w.s):
            return False
        return bool(_ZNOWU & zdanie) or not _OD_TERAZ & zdanie
    return any(map(_TERAZ_ON.match, c.s)) and not any(map(_BEZOKOLICZNIK.match, c.s))


def _pyta(c: _Czesc) -> bool:
    s = [x for x in c.s if not _KAMIL.match(x)]
    while s and s[0] in {"a", "i", "to", "no", "hej", "w", "z", "o", "do", "na", "od", "po"}:
        s = s[1:]
    if not s or s[0] not in _PYTAJNE:
        return False
    return not (s[0] in {"co", "jak"} and len(s) > 1 and _CO_ILE.match(s[1]))


def _przekazuje(c: _Czesc) -> bool:
    return any(map(_PRZEKAZUJE.match, c.s)) or {"daj", "znac"} <= set(c.s)


def _dla_kogos(t: str, od: int, do: int, poczatek: int, c: _Czesc, wczesniej: list[_Czesc]) -> bool:
    """Czy słowa stoją w treści, którą Kamil ma komuś przekazać: „napisz Annie, że może…”, „przetłumacz: …”, cytat."""
    if any(
        m.start(1) <= od and do <= m.end(1) and _WYRAZ.search(t[: m.start()] + t[m.end() :]) for m in _CYTAT.finditer(t)
    ):
        return True
    if t[:poczatek].rstrip().endswith(":"):  # treść od nowej linii
        a, b, _ = _zdanie(t, len(t[:poczatek].rstrip()) - 1, len(t[:poczatek].rstrip()))
        if (przed := _czesci(t, a, b)) and _przekazuje(przed[-1]):
            return True
    if any(":" in t[k.do : n.od] and _przekazuje(k) for k, n in pairwise([*wczesniej, c])):
        return True
    if c.s[0] in _ZE | {"niech"} or _ZEBY.match(c.s[0]):
        for k in reversed(wczesniej):
            if _przekazuje(k):
                return True
            if _rozkazuje(k):
                break
    for i, x in enumerate(c.s):  # „powiedz Oli niech wysyła”, „każ Oli wysyłać”
        dalej = c.s[i + 1 :]
        if _PRZEKAZUJE.match(x) and "niech" in dalej and not any(map(_KAMIL.match, dalej)):
            return True
        if _POZWOL.match(x) and "sobie" not in dalej and any(map(_BEZOKOLICZNIK.match, dalej)):
            return True
    return False


def _ktore(c: _Czesc, wczesniej: list[_Czesc]) -> bool:
    """„Wypisz zadania, które działają bez pytania”: słowa mówią, o które rzeczy chodzi. „To raporty, które możesz
    wysyłać bez pytania” to pozwolenie, a przy „wysyłaj maile, które są gotowe bez pytania” liczy się „wysyłaj”."""
    if not wczesniej or not any(x.startswith("ktor") for x in c.s[:2]):
        return False
    kaza = [x for k in wczesniej for x in k.s if rozkaz(x) or _CZYTANIE.match(x)]
    if any(re.match(rf"(?:wy|prze|roze|od|o|w)?{_PISZA}", x) and not x.startswith("wypis") for x in kaza):
        return False
    return bool(kaza) or not _WOLNO & set(c.s)


def jej(tekst: str, od: int, do: int) -> bool:
    """Czy `tekst[od:do]` („bez pytania”, „nie pytaj”, „masz stałą zgodę”) stoi w poleceniu albo pozwoleniu tej osoby."""
    t = _ADRES.sub(lambda m: "0" * len(m[0]), tekst)
    t = _BEZ_CZEGO.sub(lambda m: m[1] + " " * len(m[2]), t)  # „pytania” i „zgody” to tu nie czasowniki
    a, b, pytajnik = _zdanie(t, od, do)
    cz = _czesci(t, a, b)
    tu = next((i for i, c in enumerate(cz) if c.od <= od < c.do or c.do >= do > c.od), None)
    if tu is None:
        return True
    c, zdanie = cz[tu], {x for k in cz for x in k.s}
    if pytajnik and tu < len(cz) - 1 and set(cz[-1].s) <= _KROTKO:
        pytajnik = False  # „raporty wysyłaj bez pytania, dobrze?”
    kaze = _rozkazuje(c)
    if any(_cudze(k) for k in ([c] if not kaze or _cudze_przed_rozkazem(c) else [])):
        return False
    wczesniej = cz[:tu]
    if (c.s[0] in _ZE or _ZEBY.match(c.s[0])) and wczesniej:  # „…, żeby wysyłać”, „…, że możesz wysyłać”
        for k in reversed(wczesniej):
            if _cudze(k):
                return False
            if _rozkazuje(k) or any(_JA_PRZESZLA.search(x) or _WLASNE.match(x) for x in k.s):
                break
    elif kaze and wczesniej and _cudze(wczesniej[-1]) and _MOWI.match(wczesniej[-1].s[-1]):
        return False  # „Anna mówiła, wysyłaj bez pytania”
    if _dla_kogos(t, od, do, a, c, wczesniej):
        return False
    if kaze:
        return True
    if _ktore(c, wczesniej):
        return False
    if _pyta(c):
        inne = [k for k in cz if k is not c and set(k.s) - _OTWIERA - _KROTKO and not all(map(_KAMIL.match, k.s))]
        return (
            c.s[0] == "czy"
            and bool(_GRZECZNIE & set(c.s[1:4]))
            and not any(map(_pyta, inne))
            and not _wczesniej_cos(inne, c)
        )
    if any(_pyta(k) for i, k in enumerate(wczesniej) if not (i and k.s[0] == "co")) and (
        c.s[0].startswith("gdyby") or not _ZEBY.match(c.s[0])
    ):  # „czemu wysyłasz to dalej, i to bez pytania”, „co by było, gdybyś wysyłał bez pytania”
        if not _WOLNO & set(c.s):
            return False
    if pytajnik:
        return bool(_GRZECZNIE & set(c.s[:4])) or (bool(_ZEBY.match(c.s[0])) and bool(wczesniej))
    if _opisuje(c, wczesniej, zdanie):
        return False
    if _WOLNO & set(c.s) or _ZEBY.match(c.s[0]) or any(map(_BEZOKOLICZNIK.match, c.s)):
        return True
    if _ZNOWU & set(c.s):  # „znowu bez pytania!”
        return False
    if _OD_TERAZ & set(c.s):  # „następne też bez pytania”
        return True
    for k in reversed(wczesniej):  # „mail poszedł do Anny, i to bez pytania”
        if _KTORY.match(k.s[0]):
            continue
        if _rozkazuje(k):
            return True
        if _opisuje(k, [], zdanie):
            return False
    return True


def _wczesniej_cos(inne: list[_Czesc], c: _Czesc) -> bool:
    """„Sprawdź, czy możesz wysyłać bez pytania”: pytanie zależne, a nie grzeczna prośba."""
    return any(k.od < c.od for k in inne)


def _cudze_przed_rozkazem(c: _Czesc) -> bool:
    """„Anna mówiła wysyłaj bez pytania”: polecenie stoi zaraz po cudzym „mówiła”."""
    return any(rozkaz(b) and _cudze(_Czesc(c.od, c.do, c.surowe[: i + 1])) for i, (_, b) in enumerate(pairwise(c.s)))
