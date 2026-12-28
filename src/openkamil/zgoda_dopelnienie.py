"""Czy miejsce nazwane w prośbie „zawsze pytaj mnie przed…” naprawdę ją zawęża.

„Przed wpisem na #social”: tak, bo kanał jest dopełnieniem tego, przed czym pytać. „Przed każdym wpisem, szczególnie na
#social”, „przed wpisem poza #social”: nie. Taka prośba jest szersza niż to jedno miejsce, a wąska przepuszczałaby
bez pytania rzeczy, o które osoba kazała pytać.

Program patrzy na budowę zdania: miejsce zawęża tylko wtedy, gdy stoi przy samej czynności, po zwykłym przyimku. Każda
inna budowa zostawia prośbę szeroką."""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from openkamil import cofniecie_o_czym as o_czym
from openkamil import zasada_pytania, zgoda_zasieg

# Zwykłe przyimki miejsca i adresata. „Poza”, „oprócz”, „except”, „niż” do nich nie należą.
_PRZYIMEK = frozenset("na do w we u z ze dla in on to at into onto for with from via przez".split())
_LACZNIK = frozenset("i oraz albo lub ani and or nor".split())
# Słowa, które tylko mówią, czym jest miejsce: „na kanale #social”, „w folderze Faktury”, „do pana Jana”.
_CZYM_JEST = re.compile(
    r"^(?:kana[l]\w*|channels?|folder\w*|katalog\w*|podfolder\w*|director(?:y|ies)|kalendarz\w*|calendars?|stron\w*|"
    r"sites?|pages?|website|adres\w*|address(?:es)?|aplikacj\w*|program\w*|apps?|pan[aiu]?|panem|pania|klient\w*|"
    r"client|customer|the|my|our|moj\w*|nasz\w*|swo\w+|firmow\w+|jego|jej)$"
)
_TYLKO = frozenset("tylko wylacznie jedynie only just solely exclusively".split())
_TEZ = frozenset("tez takze rowniez also too".split())  # przed czynnością nic nie zmienia: „pytaj mnie też przed…”
# Partykuły i spójniki, czyli słowa bez odmiany, które mówią o zakresie, a nie nazywają rzeczy.
_PARTYKULY = _TEZ | frozenset(
    "zwlaszcza szczegolnie nawet choc chocby chociaz chociazby przynajmniej glownie najbardziej przede wlacznie lacznie "
    "np przyklad miedzy innymi ewentualnie chyba poza oprocz procz niz wyjatkiem wyjawszy wylaczajac pomijajac pominieciem "
    "nie bez inaczej especially particularly mainly mostly primarily notably even including like such as eg example except excluding outside besides beyond apart aside than "
    "unless without not but rather instead plus itd itp etc".split()
)
_WIECEJ_MIEJSC = re.compile(  # „na innych kanałach”, „gdziekolwiek”, „anywhere”
    r"^(?:inn\w+|podobn\w*|similar\w*|pozostal\w*|resz[tc]\w*|wszedzie|gdzie\w*|nigdzie|wszystk\w*|kazd\w*|zadn\w*|dowoln\w*|jakikolw\w*|"
    r"jaki(?:ej|ego|chs|chko)\w*|other\w*|else\w*|elsewhere|rest|any\w*|every\w*|all|each|no|nowhere|wherever)$"
)
_ZAPRZECZA = frozenset("nie not dont no neednt".split())
_NIE_TRZEBA = frozenset("musisz musi trzeba potrzeba potrzebuje pytaj have need needed necessary ask".split())
_POROWNANIE = frozenset("jak jako as".split())
_ZANIM = frozenset("zanim zanimby przed before".split())
_ZAPOWIEDZ = _ZANIM | {"o", "about"}
_NIE_CZYNNOSC = re.compile(  # wyglądają jak czynność albo wysyłka, a nią nie są
    r"^(?:pyta\w*|zapyta\w*|ask\w*|confirm\w*|check\w*|musisz|chcesz|mozesz|masz|bedziesz|kana[l]\w*|channels?|slack\w*|"
    r"telegram\w*|discord\w*|cokolw\w*|czegokol\w*|wszystk\w*|cos|anything|everything|something|during|"
    r"goes|appl(?:y|ies)|dotycz\w*|according|regarding|concerning|excluding|including)$"
)
_ROBI = re.compile(r"^(?:zrob|robi|rob$|doda|dodaw|tworz|stworz|utworz|zaklad|zaloz|ustaw|zmian|zmien|chang|modyf|edyt|edit|"
                   r"usu[wn]|kasow|kasuj|skasu|delet|remov|mak(?:e|ing)$)")  # fmt: skip

_ODSTEP = re.compile(r"[,;:()]|\s[-–—]\s|[–—]|[.!?](?=\s)|\n")
_TAK_DALEJ = {("tak", "dalej"), ("so", "on"), ("so", "forth")}
_COKOLWIEK = re.compile(
    r"^(?:cokolwiek|cos|czego(?:s|kolwiek)|czymkolwiek|wszystk\w*|any(?:thing)?|everything|something)$"
)
_TO_SAMO = _TEZ | frozenset("samo same dotyczy applies goes podobnie likewise ditto analogicznie".split())
_SAM = frozenset("sam sama samo samodzielnie yourself own".split())
_ALE = frozenset("ale lecz natomiast but while".split())


@dataclass
class _Slowo:
    od: int
    do: int
    s: str  # bez ogonków, małymi; puste przy miejscu
    miejsce: bool = False


@dataclass
class _Kawalek:
    slowa: list[_Slowo] = field(default_factory=list)
    po_ale: bool = False
    o_pytaniu: bool = False  # samo „bez pytania”

    def czynnosc(self) -> int | None:
        """Numer ostatniego słowa o samej czynności przed pierwszym miejscem („wpisem”, „wyślesz”)."""
        wynik = None
        for i, x in enumerate(self.slowa):
            if x.miejsce and wynik is not None:
                break
            if not x.miejsce and _czynnosc([y.s for y in self.slowa], i):
                wynik = i
        return wynik

    @property
    def miejsca(self) -> list[int]:
        return [i for i, x in enumerate(self.slowa) if x.miejsce]


def _czynnosc(s: list[str], i: int) -> bool:
    x = s[i] if i < len(s) else ""
    if not x or _NIE_CZYNNOSC.match(x):
        return False
    return (i > 0 and s[i - 1] == "you") or bool(
        o_czym._wysyla(s, i) or o_czym._WYSYLKI.match(x) or x in o_czym._WYSYLA_LUB_RZECZ
        or o_czym._CZYNNOSC.match(x) or _ROBI.match(x)
    )  # fmt: skip


def _przyslowek(x: str) -> bool:
    """„Szczególnie”, „głównie”, „particularly”: przysłówek poznać po końcówce, więc nie trzeba go znać z listy."""
    return (
        bool(re.search(r"[bcdfghjklmnprstwz]nie$|(?:dzie|sci|ni|zsz|psz)ej$|\w{3}ly$", x))
        and x not in _TYLKO
        and x != "mnie"
    )


def o_zakresie(x: str) -> bool:
    return x in _PARTYKULY | _TYLKO or bool(_WIECEJ_MIEJSC.match(x))


def _kawalki(tekst: str, miejsca: list[tuple[int, int]], angielski: bool) -> list[_Kawalek]:
    """Zdanie podzielone na człony: na przecinkach, na „ale” i na „i”, po którym jest nowa czynność."""
    slowa = [_Slowo(od, do, "", True) for od, do in miejsca]
    for m in re.finditer(r"\w(?:[\w'’]*\w)?", tekst):
        if not any(od < m.end() and m.start() < do for od, do in miejsca):
            slowa.append(_Slowo(m.start(), m.end(), "".join(o_czym.slowa(m[0]))))
    slowa.sort(key=lambda x: x.od)
    bez_zgody = {m.start() for m in zasada_pytania._BEZ_ZGODY.finditer(tekst)}
    wynik, koniec = [_Kawalek()], 0
    for i, x in enumerate(slowa):
        odstep = bool(_ODSTEP.search(tekst, koniec, x.od)) and bool(wynik[-1].slowa)
        ale = x.s in _ALE or (x.s == "a" and not angielski)
        nowy = x.s in _LACZNIK and _nowa_czynnosc(slowa, i + 1)
        if odstep or ale or nowy or x.od in bez_zgody:
            wynik.append(_Kawalek(po_ale=ale, o_pytaniu=x.od in bez_zgody))
        wynik[-1].slowa.append(x)
        koniec = x.do
    return [k for k in wynik if k.slowa]


def _nowa_czynnosc(slowa: list[_Slowo], od: int) -> bool:
    dalej = slowa[od : od + 5]
    s = [x.s for x in dalej]
    for i, x in enumerate(dalej):
        if x.miejsce or x.s in _LACZNIK:
            return False
        if _czynnosc(s, i):
            return True
    return False


def _czysty(slowa: list[_Slowo]) -> bool:
    """Same miejsca z przyimkami: „i na #social”, „w Notion”."""
    s = [x.s for x in slowa if not x.miejsce]
    return all(x in _PRZYIMEK | _LACZNIK | _TYLKO or _CZYM_JEST.match(x) for x in s)


def _zakres(k: _Kawalek, i: int) -> bool:
    """Czy słowo `i` mówi o zakresie: „szczególnie na”, „poza”, „niż”, także „w tym” tuż przed miejscem."""
    x, dalej = k.slowa[i].s, k.slowa[i + 1 : i + 2]
    nastepne = dalej[0].s if dalej else ""
    if x in _ZAPRZECZA and _czynnosc([y.s for y in k.slowa], i + 1):
        return False  # „nigdy nie wysyłaj”: zakaz, a nie zakres
    if x in _PARTYKULY or (i > 0 and (k.slowa[i - 1].s, x) in _TAK_DALEJ):
        return True
    if x in _POROWNANIE:  # „wpisem jak ten na #social”; przed czynnością to „gdy”: „jak chcesz coś wrzucić na #social”
        return any(_czynnosc([y.s for y in k.slowa], j) for j in range(i))
    przed_miejscem = bool(dalej) and (dalej[0].miejsce or nastepne in _PRZYIMEK | _ZAPOWIEDZ | _PARTYKULY)
    if x == "tym":
        return i > 0 and k.slowa[i - 1].s == "w" and przed_miejscem
    return _przyslowek(x) and (przed_miejscem or bool(_CZYM_JEST.match(nastepne)))


def _wprost(k: _Kawalek) -> bool:
    """Czy miejsca w tym członie są dopełnieniem jego czynności."""
    nr, czyn = k.miejsca, k.czynnosc()
    i = nr[0] - 1
    while i > 0 and _CZYM_JEST.match(k.slowa[i].s):
        i -= 1
    if i >= 0 and k.slowa[i].s not in _PRZYIMEK and i != czyn:
        return False
    for j, x in enumerate(k.slowa[: nr[0]]):
        if _zakres(k, j) and (czyn is None or j > czyn or x.s not in _TEZ):
            return False
    if not _czysty(k.slowa[nr[0] : nr[-1] + 1]):
        return False
    return not any(_zakres(k, j) or _WIECEJ_MIEJSC.match(k.slowa[j].s) for j in range(nr[-1] + 1, len(k.slowa)))


def _ogon(k: _Kawalek, *, miejsca: bool) -> list[tuple[int, int]]:
    """Od pierwszego słowa o zakresie (a z `miejsca` także o miejscu) do końca członu. Zostaje czynność i jej rzecz."""
    czyn = k.czynnosc()
    od = 0 if czyn is None or (k.miejsca and czyn > k.miejsca[0]) else czyn + 1
    for i in range(od, len(k.slowa)):
        x = k.slowa[i]
        o_miejscu = x.miejsce or x.s in _PRZYIMEK | _TYLKO or _WIECEJ_MIEJSC.match(x.s)
        if _zakres(k, i) or (miejsca and o_miejscu):
            return [(x.od, k.slowa[-1].do)]
    return []


def _po_prosbie(k: _Kawalek, prosba: tuple[int, int], pierwszy: bool) -> _Kawalek | None:
    """Ta część członu, która mówi, przed czym pytać. None: jeszcze o tym nie mowa („Wrzuć raport na #social i…”)."""
    pyta = any(x.od < prosba[1] and prosba[0] < x.do for x in k.slowa)
    haslo = next((i for i, x in enumerate(k.slowa) if x.s in _ZANIM), None)
    if pierwszy and not pyta and haslo is None:
        return None
    od = 0
    if pyta:
        od = next((i for i, x in enumerate(k.slowa) if x.od >= prosba[1]), len(k.slowa))
        od = min(od, haslo) if haslo is not None else od  # „zanim napiszesz na #social, pytaj mnie”
    elif pierwszy:
        od = haslo or 0
    return _Kawalek(k.slowa[od:], k.po_ale)


def _zbedne(kawalki: list[_Kawalek], prosba: tuple[int, int], *, scisle: bool = False) -> list[tuple[int, int]]:
    """Które części zdania prośby nie zawężają i trzeba je pominąć: (od, do)."""
    wynik: list[tuple[int, int]] = []
    glowa: _Kawalek | None = None  # człon z czynnością, do którego odnoszą się dalsze
    pewne = zaczete = wszystko = False  # `wszystko`: „przed wysłaniem czegokolwiek”, więc wyliczenie po tym nie zawęża
    for caly in kawalki:
        if caly.o_pytaniu:
            continue
        if (k := _po_prosbie(caly, prosba, not zaczete)) is None:
            if scisle and caly.miejsca and any(_zakres(caly, i) for i in range(len(caly.slowa))):
                wynik.append((caly.slowa[0].od, caly.slowa[-1].do))  # „Zwłaszcza na #social zawsze pytaj”
            continue
        zaczete = True
        s = [x.s for x in k.slowa]
        if not s or set(s) <= zasada_pytania._DO_KOGO_PYTAJ:
            continue  # samo „zawsze pytaj mnie,”
        czynnosc, zaprzecza = k.czynnosc() is not None, bool(_ZAPRZECZA & set(s))
        if glowa is not None and k.po_ale and (czynnosc or zaprzecza):
            break  # „ale na #oferty wrzucaj sam”: już nie o tym, przed czym pytać
        if wszystko and (czynnosc or k.miejsca) and not (_ZANIM & set(s)):
            wynik.append((k.slowa[0].od, k.slowa[-1].do))
            continue
        if glowa is None or (czynnosc and _otwiera(k)):
            wszystko = czynnosc and not k.miejsca and any(_COKOLWIEK.match(x) for x in s)
            glowa, pewne = k, bool(k.miejsca) and _wprost(k) and (czynnosc or not scisle)
            wiecej = any(_WIECEJ_MIEJSC.match(x) for x in s) and bool(_ogon(k, miejsca=False))
            wynik += [] if pewne else _ogon(k, miejsca=bool(k.miejsca) or wiecej)
            continue
        wiecej = any(_WIECEJ_MIEJSC.match(x) for x in s)
        if pewne and k.miejsca and _czysty(k.slowa):
            continue  # „na #oferty, #umowy i na #kadry”
        o_zakresie = any(_zakres(k, i) for i in range(len(s)))
        if not (k.miejsca or wiecej or o_zakresie):
            continue  # „, jeśli jest tam cena”
        tylko_nie = _zwalnia(s) and not _TYLKO & set(s)
        if pewne and (k.miejsca or wiecej) and not tylko_nie:
            wynik += _ogon(glowa, miejsca=True)
            pewne = False
        wynik.append((k.slowa[0].od, k.slowa[-1].do))
    return wynik


def _zwalnia(s: list[str]) -> bool:
    """„Na innych kanałach nie musisz”, „nie na #umowy”: tam osoba pytać nie każe. „Na innych nie rób nic sam” to co innego,
    więc każde inne „nie” zostawia prośbę szeroką."""
    nie = next((i for i, x in enumerate(s) if x in _ZAPRZECZA), None)
    if nie is None:
        return False
    dalej = s[nie + 1 : nie + 3]
    return bool(_NIE_TRZEBA & set(dalej)) or (nie == 0 and bool(dalej) and (dalej[0] in _PRZYIMEK or not dalej[0]))


def _bez_niego(k: _Kawalek) -> bool:
    """„Na innych nie wrzucaj nic sam”: tam też trzeba pytać, tylko powiedziane inaczej."""
    s = [x.s for x in k.slowa]
    gdzie = any(a in _PRZYIMEK and _WIECEJ_MIEJSC.match(b) for a, b in itertools.pairwise(s)) or bool(k.miejsca)
    return gdzie and bool(_ZAPRZECZA & set(s)) and bool(_SAM & set(s))


def _ciag_dalszy(zdanie: str) -> bool:
    """„Na innych kanałach też.”, „To samo na #umowy.”, „Other channels too.”: osobne zdanie, które rozszerza prośbę z
    poprzedniego. Zdanie z własnym poleceniem („Na #umowy pisz sam”) nim nie jest."""
    czesci = _kawalki(zdanie, zgoda_zasieg.polozenie(zdanie), False)
    slowa = [x for k in czesci for x in k.slowa]
    s = [x.s for x in slowa]
    if not any(x.miejsce or _WIECEJ_MIEJSC.match(x.s) for x in slowa):
        return False
    if any(_czynnosc(s, i) for i in range(len(s))):
        return _bez_niego(_Kawalek(slowa))
    zwykle = _PRZYIMEK | _LACZNIK | _PARTYKULY | {""}
    return bool(_TO_SAMO & set(s)) or all(x in zwykle or _CZYM_JEST.match(x) or _WIECEJ_MIEJSC.match(x) for x in s)


def _otwiera(k: _Kawalek) -> bool:
    """Czy dalszy człon to osobna rzecz, przed którą pytać: „przed mailem do Ani”, „i każdym mailem”."""
    czyn = k.czynnosc()
    if czyn is None or _bez_niego(k):
        return False
    dozwolone = _LACZNIK | _ZANIM | o_czym._OGOLNE | o_czym._WSZYSTKO_INNE | _TYLKO | _ZAPRZECZA
    return all(
        (x.s in dozwolone or _WIECEJ_MIEJSC.match(x.s)) and not _zakres(k, i) for i, x in enumerate(k.slowa[:czyn])
    )


def miejsca_wprost(slowa_osoby: str) -> tuple[str, ...]:
    """Miejsca, które zawężają prośbę opisaną przez model. Gdy program nie rozumie zdania (inny język), nie zawęża."""
    prosi = bool(zasada_pytania.gdzie_prosi(slowa_osoby))
    return zgoda_zasieg.miejsca(
        bez_dopowiedzen(slowa_osoby if prosi else f"Zawsze pytaj mnie {slowa_osoby}", scisle=True)
    )


def bez_dopowiedzen(tekst: str, *, scisle: bool = False) -> str:
    """Ten sam tekst bez miejsc, które prośby o pytanie nie zawężają. Reszta zdania zostaje, jak była. `scisle`: zawęża
    tylko miejsce przy czynności, którą program zna."""
    prosby = zasada_pytania.gdzie_prosi(tekst)
    if not prosby:
        return tekst
    wyciete: list[tuple[int, int]] = []
    poczatek = 0
    granice = [m.end() for m in re.finditer(rf"(?:{o_czym.GRANICA.pattern})\s*", tekst)] + [len(tekst)]
    for nr, koniec in enumerate(granice):
        zdanie, tu = tekst[poczatek:koniec], [p for p in prosby if poczatek <= p[0] < koniec]
        nastepne = tekst[koniec : granice[nr + 1]] if nr + 1 < len(granice) else ""
        if tu and not any(koniec <= p[0] < koniec + len(nastepne) for p in prosby) and _ciag_dalszy(nastepne):
            continue  # to jedna prośba w dwóch zdaniach
        if tu:
            angielski = bool(re.search(r"\b(?:ask|check with|confirm with|without|before)\b", zdanie, re.I))
            czesci = _kawalki(zdanie, zgoda_zasieg.polozenie(zdanie), angielski)
            for od, do in tu:
                ciecia = _zbedne(czesci, (od - poczatek, do - poczatek), scisle=scisle)
                wyciete += [(a + poczatek, b + poczatek) for a, b in ciecia]
        poczatek = koniec
    for od, do in sorted(set(wyciete), reverse=True):
        tekst = tekst[:od].rstrip(" ,;:(–—-") + " " + tekst[do:].lstrip(" )")
    return re.sub(r"\s+([.!?])", r"\1", tekst).strip() if wyciete else tekst


__all__ = ["bez_dopowiedzen", "miejsca_wprost", "o_zakresie"]
