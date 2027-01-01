"""Zlecenie z niespełnionym warunkiem: „wyślij listę na #marketing, ale najpierw pokaż mi szkic”.

Takie słowa zlecają pracę, ale nie są jeszcze zgodą na skutek, więc przy groźnym skutku jest karta. Warunek to tutaj
tylko czyjaś decyzja: osoba chce coś zobaczyć, ma dać znać albo ktoś inny ma potwierdzić. Pora („jutro o 9”), treść
(„jeśli suma > 1000, dopisz uwagę”) i praca samego Kamila („gdy skończysz”) niczego nie wstrzymują.

Ten plik czyta samo zdanie: gdzie stoi warunek i jakimi słowami. Czy dotyczy danego działania i czy osoba później nie
pozwoliła, rozstrzyga pozniejsza_odmowa.py, jedno miejsce dla wszystkich narzędzi. Warunek, którego program nie pozna,
model podaje wprost w polu `najpierw_pokaz`; może ono kartę tylko dołożyć.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from openkamil import wlasne_slowa

_LITERY = str.maketrans("ąćęłńóśźż’", "acelnoszz'")


def plaski(t: str) -> str:
    """Małe litery bez polskich znaków, każdy znak na swoim miejscu: dopasowanie wskazuje słowa w oryginale."""
    return "".join(x if len(x := z.casefold()) == 1 else z for z in t).translate(_LITERY)


_GOTOWE = (
    r"(?:zgod(?:zie|y|e|a)|akcept(?:acj\w+|u|em)?|(?:za|po)twierdzeni\w+|aprobat\w+|pozwoleni\w+|ok(?:ej\w*|ay)?|"
    r"zielon\w+ swiat\w+|sygnal\w*|znak\w*|approval|permission|confirmation|consent|sign-?\s?off|go-?\s?ahead|"
    r"green light|thumbs up)\b"
)
_JA = r"(?:mnie|mna|mi|moj\w*|me|my)\b"
_DECYDUJE_JA = (
    r"(?:potwierdze|zatwierdze|(?:za)?akceptuje|zaaprobuje|zgodze|pozwole|sprawdze|przejrze|przeczytam|obejrze|zobacze|"
    r"zerkne|zdecyduje|wroce|klikne|klepne|kaze|ocenie|poprawie|powiem|dam (?:ci |wam |tu )?"
    rf"(?:znac|zielone|{_GOTOWE}))\b"
)
_PISZE_JA = r"(?:napisze|odpisze|odpowiem)\b"  # bez ogonka to też „klient napisze”, czyli zwykłe zdarzenie
_DECYDUJE_KTOS = (
    r"(?:(?:potwierdz|zatwierdz)[ia]|zaakceptuj[ea]|zaaprobuj[ea]|zgodz[ia]|pozwol[ia]|(?:przy)?klepn[ia]e?|"
    r"sprawdz[ia]|przejrz[ya]|przeczytaj?a|obejrz[ya]|zdecyduj[ea]|"
    rf"(?:da|dadza) (?:ci |mi |nam |tu )?(?:znac|zielone|{_GOTOWE})|powie(?:dza)?,? (?:ze )?(?:ok|tak|mozna))\b"
)
_BYLO_KTOS = r"(?:(?:potwierdz|zatwierdz)il[ai]?|zaakceptowa[l]\w?|zgodzil[ai]?|zgodzili|pozwolil[ai]?|dal[ai]? (?:znac|zgode|ok))\b"
_BIERNIE = (
    r"(?:(?:bedzie|beda|zostanie|zostana|jest|sa|is|are|gets?|been|has been|it's|its) )?(?:juz |fully )?"
    r"(?:potwierdzon|zatwierdzon|zaakceptowan|zaaprobowan|approved|confirmed|signed off|okayed|cleared|greenlit)\w{0,3}\b"
)
_DO_ME = r"(?:me|you|us|it|this|that|them|a|the|my|his|her|their|final)"
_I_DECIDE = (
    r"(?:confirm|approve|agree|okay|ok|say|tell|decide|check|review|read|see|look|sign|give|let|get back|return|reply|"
    r"respond|come back|am back)(?:e?d)?\b|(?:said|told|seen|had a look|been back|given|got back)\b"
)
_KTOS_EN = (
    r"(?:confirms?|approves?|agrees?|okays?|signs? off|reviews?|checks?|clears? (?:it|this|that)|lets? (?:me|you|us) know|"
    rf"gives? (?:{_DO_ME} )*(?:nod|{_GOTOWE})|says? (?:that )?(?:it's |its |it is )?(?:ok|okay|yes|go|fine|so)|"
    r"is (?:ok|okay|fine|happy) with)\b"
)
_BYLO_EN = (
    r"(?:has |have )?(?:confirmed|approved|agreed|okayed|signed off|reviewed|checked|given (?:\w+ )?(?:ok|approval))\b"
)
_SPRZECIW = (  # „o ile Ania nie ma nic przeciwko”, „unless Anna objects”
    r"(?:nie (?:ma|maja|bedzie mial\w*|beda miel\w*|zglos[iz]\w*|wnies\w*) (?:\w+ )?(?:przeciw\w*|uwag\w*|zastrzezen\w*|sprzeciwu)|"
    r"(?:nie )?(?:sie )?sprzeciw[ia]\w*|(?:nie )?zaprotestuj[ea]|(?:doesn't |does not |don't )?(?:objects?|minds?)|"
    r"(?:has|have) (?:no |any )?(?:objections?|concerns?)|says no)\b"
)
_OK_ODE_MNIE = (  # „jak dostaniesz ode mnie ok”, „once you have my approval”
    r"(?:dostaniesz|otrzymasz|uzyskasz|bedziesz mial\w?|masz|you (?:get|have|receive|hear)|you'?ve (?:got|received|heard))\b"
    rf"(?: (?!(?:z|o)\b)[^\s,;.!?]+){{0,4}}? (?:ode mnie|from me|(?:moj\w*|my) {_GOTOWE}|{_GOTOWE} (?:ode?|from)\b)"
)
_GDY = r"(?:chyba ze|unless|gdy|kiedy|jak|jesli|jezeli|o ile|pod warunkiem,? ze|az|dopiero|once|when|after|as soon as|if|until|till|provided(?: that)?)"
_ODSTEP = r"(?P<kto>(?:(?![,.;:!?])\S+ ){0,4}?)"
_PO = (
    rf"(?:\b(?:po|od|do czasu|do chwili|do momentu|pod warunkiem|after|upon|until|till|pending|subject to|conditional on) "
    rf"(?P<czyja>(?:\S+ ){{0,3}}?){_GOTOWE}(?! z\b))"
)
_CZEKAJ = r"\b(?:(?:po|za)?czekaj(?:cie|my)?|wstrzymaj(?:cie)?(?: sie)?|wait|hold(?: on| off)?)\b"
_NA_KOGO = rf"{_CZEKAJ},? ?(?:(?:z|ze|with) \S+ )?(?:na|(?:az )?do|for|until|till) (?P<na>(?:\S+ ?){{1,3}})"
_ZAPYTAJ = r"(?:(?:za|s|do)?pytaj|(?<!to )(?<!will )ask)\b"
_UZGODNIJ = (
    r"(?:skonsultuj|uzgodnij|ustal|obgadaj|upewnij sie|potwierdz|check|confirm|consult|clear|run)\b"
    r"(?: (?:to|je|ja|go|sie|it|this|that|them|everything|all|najpierw|wczesniej|first))*(?: (?:ze?|u|with|by|past))? "
)
_POKAZ = r"(?:pokaz|podeslij|przeslij|wyslij|przekaz|daj|podrzuc|show|send|give)\b"
_NAJPIERW = r"\b(?:najpierw|wpierw|wczesniej|uprzednio|przedtem|first|beforehand|upfront)\b"
_PRZED = r"\b(?:przed|zanim|before|prior to)\b"
_CHCE = (
    r"\b(?:chce|chcialbym|chcialabym|musze|wole|i want|i'd like|i would like|i need|i have|let me|daj mi|pozwol mi)\b"
    r"(?: to| je| ja| go| mi| sam| sama)*(?: najpierw| first)?(?: to| je| ja| go)* ?"
    r"(?:zobaczyc|sprawdzic|przeczytac|przejrzec|zerknac|rzucic okiem|luknac|zatwierdzic|zaakceptowac|potwierdzic|obejrzec|see|check|review|read|approve|"
    r"confirm|look|have a look|take a look|know)\b"
)
_DO_OCENY = (
    r"\b(?:do (?:mojej |mojego )?(?:akceptacji|zatwierdzenia|potwierdzenia|sprawdzenia|przejrzenia|wgladu)|"
    r"for (?:my )?(?:approval|review|confirmation|sign-?\s?off)|to (?:approve|review|check|confirm))\b"
)
_SZKIC = r"\b(?:szkic\w*|drafts?|wersj\w+ robocz\w+)\b"
_ZANIM_TO = (  # „zanim wyślesz, pokaż mi”: wcześniejsza część zdania mówi, przed czym
    rf"{_PRZED} (?:tym|(?:it|this|that) (?:goes|is|gets)(?: \S+)?|(?:to |go |cos |cokolwiek |you )?"
    r"(?:wysl|wysyl|publik|opublik|wrzuc|wpis|usun|usuw|skasuj|kasow|udostep|send|post|publish|shar|delet|remov)\w*"
    r"(?: [^\s,;:.!?]+){0,4}?)"
)
_KROTKO = (  # „najpierw szkic”, „po konsultacji z Anią”, „with my approval”
    r"\b(?:szkic|podglad|drafts?|preview) (?:najpierw|wpierw|first(?! thing))\b|\b(?:najpierw|wpierw) (?:tylko |sam )?(?:szkic|podglad)\b|"
    r"\bfirst (?:just )?an? (?:draft|preview)\b|"
    r"\b(?:po (?:konsultacji|uzgodnieniu|ustaleniu|omowieniu)(?: (?:tego|tresci))? ze?|"
    r"after (?:checking|consulting|clearing|confirming|agreeing)(?: (?:it|this|that))? (?:with|to)) (?P<z_kim>\S+)|"
    r"\b(?:za|with) (?P<czyja>(?:\S+ )?)(?:zgoda|aprobata|akceptacja|approval|consent|sign-?\s?off|go-?\s?ahead|confirmation)\b"
)
_KONTRAST = r"(?:\b(?:ale|lecz|tylko|but|just|only)(?: \w+)? |^)"
_NIE = re.compile(
    r"\b(?:nie|bez|zamiast|nigdy|not|don'?t|never|without|needn'?t|no need to|instead of)\b(?: \S+){0,3} ?$"
)
_NIE_CZEKAJ = re.compile(r"\b(?:nie|bez|don'?t|not|without) (?:czeka\w*|wait\w*),? ?$")
_INNY_TEMAT = re.compile(
    rf"^ ?(?:{_NAJPIERW} ?)?(?:o|about|for) (?!(?:to|it|this|sending|posting|wysl|wysyl|{_JA}|{_GOTOWE}))"
)
_ROBIENIA = r"\w{2,}(?:aj|ij|yj|uj|ob|isz?|sz|cz|uc|ierz|ul)(?:cie)?"
_BEZ_ZGODY = (  # „nie wysyłaj bez mojej zgody”, „don't post it until I confirm”
    rf"\b(?:nie|nic|nigdy|not|don'?t|never)\b (?!(?:czekaj|pytaj|musisz|trzeba|zapom|martw|wait|ask|bother|need|have|worry|forget|hesitate))(?P<co>[^,;:!?]{{2,80}}?)(?: (?:bez|without) (?:(?P<czyja>(?:\S+ ){{0,3}}?)"
    rf"(?:{_GOTOWE}|za?pytania|pytania|asking|checking)|\S+ing (?:with )?me\b)|,? (?:dopoki|poki|zanim|az|until|till|before|unless) (?:nie )?"
    rf"(?P<kto>(?:(?![,;:!?])\S+ ){{0,4}}?)(?:nie )?(?:{_DECYDUJE_JA}|{_PISZE_JA}|{_DECYDUJE_KTOS}|{_BIERNIE}|{_KTOS_EN}|(?:i|we)(?:'ve|'m| have)? {_I_DECIDE}))"
)
_ZNAK = r"(?:[^,;.!?]|[.](?=\w))"  # kropka w adresie nie kończy zdania
_JESZCZE_NIE = (  # „…, ale jeszcze nie wysyłaj”, „but not yet”
    rf"\b(?:jeszcze|na razie|poki co)(?: go| jej| ich| tego| nic| niczego)? nie (?P<a>{_ROBIENIA})\b(?P<b>{_ZNAK}*)|"
    rf"\bnie (?P<c>{_ROBIENIA}) (?P<d>(?:\S+ ){{0,2}}?)(?:jeszcze|na razie)\b(?P<e>{_ZNAK}*)|"
    r"\b(?:don'?t|do not) (?P<f>\w+ (?:\S+ ){0,5}?)(?:just )?(?:yet|for now)\b|"
    r"\b(?:ale|tylko|lecz|but|just)(?: jeszcze nie(?: teraz)?| nie teraz| not (?:just )?yet| not now)\b(?= *(?:[,;.!]|$))"
)
_GDY_COS = re.compile(
    r",? ?(?:jesli|jezeli|jak|gdy|gdyby|kiedy|w razie|if|when|whenever|in case)\b"
)  # „zapytaj, jeśli czegoś brakuje”
_TRESC = re.compile(  # „napisz Ani, że …”: dalej stoi treść wiadomości
    r"\b(?:napisz|wyslij|wrzuc|opublikuj|powiedz|przypomnij|poinformuj|powiadom|przekaz|daj znac|dopisz|odpisz|odpowiedz|"
    r"write|send|post|say|tell|remind|email|message|reply|let \S+ know)\b[^;.!?]*?\b(?:ze|that)\b"
)
_PYTANIE_KOGOS = re.compile(r"\bask (?!me\b)[^,;.!?]*$")
_DALSZY_KROK = re.compile(r"\b(?:and|then|before)\b|,")
_DNI = frozenset(
    "monday tuesday wednesday thursday friday saturday sunday january february march april may june july august "
    "september october november december christmas easter".split()
)
_TO_NIE_KTO = frozenset("najszybciej najlepiej zwykle zawsze zwykly you your twoj twoja twoje".split())
_WTRACENIA = frozenset(
    "mojej mojego moim jego jej ich naszej naszym od my our his her their the a an getting receiving get otrzymaniu "
    "uzyskaniu dostaniu pisemnej pisemnym wczesniejszej uprzedniej ostatecznej ostatecznym final explicit written "
    "szefa szefowej klienta klientki zarzadu ksiegowej prawnika boss boss's client client's legal".split()
)


@dataclass(frozen=True)
class Warunek:
    """`cytat`: słowa osoby, `zdanie`: w którym stoją, `od` i `do`: gdzie w tym zdaniu, `przed`: co ma poczekać, gdy
    warunek sam to mówi („przed wysłaniem maila do Jana”)."""

    cytat: str
    zdanie: str
    od: int
    do: int
    przed: str = ""


def zdania(tekst: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?;])\s+|\n+", tekst) if x.strip()]


def _osoba(slowa: str) -> bool:
    """Czy te słowa (jak w oryginale) wskazują człowieka: imię, a nie dzień ani skrót."""
    return any(re.fullmatch(r"[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]+(?:['’]s)?\W*", x) and plaski(x).strip(",.;:!?") not in _DNI
               for x in slowa.split())  # fmt: skip


def _kandydaci(z: str, t: str) -> Iterator[tuple[int, int]]:
    """Miejsca warunków w zdaniu. `z`: jak napisane, `t`: to samo na płasko."""
    for m in re.finditer(rf"\b(?P<gdy>{_GDY}),? (?:(?:tylko|juz|dopiero|only) )*(?={_ODSTEP})", t):
        reszta, ile = t[m.end() :], m.end()
        for wzor in (_DECYDUJE_JA, _PISZE_JA, _DECYDUJE_KTOS, _BYLO_KTOS, _BIERNIE, _KTOS_EN, _BYLO_EN, _SPRZECIW):
            x = re.match(rf"{_ODSTEP}{wzor}", reszta)
            if x is None or set(x["kto"].split()) & _TO_NIE_KTO:
                continue
            kto = x["kto"].strip()
            if wzor is _PISZE_JA and "ę" not in z[ile : ile + x.end()].split()[-1] and not x[0].endswith("odpowiem"):
                if kto and not set(kto.split()) <= {"ja", "ci", "wam", "to", "tu"}:
                    continue
            if wzor is _BYLO_KTOS and m["gdy"] not in ("jesli", "jezeli", "o ile") and "warunkiem" not in m["gdy"]:
                continue
            if wzor in (_KTOS_EN, _SPRZECIW) and (not kto or re.search(r"\b(?:i|we)$", kto)):
                continue
            if wzor is _BYLO_EN and m["gdy"] in ("when", "after") and " ha" not in f" {x[0][len(x['kto']) :]}":
                continue
            if wzor is _DECYDUJE_JA and x[0].endswith("wroce") and _TRESC.search(t[: m.start()]):
                continue  # „napisz klientowi, że oddzwonię, gdy wrócę”
            if (
                wzor is _KTOS_EN
                and _PYTANIE_KOGOS.search(t[: m.start()])
                and not _DALSZY_KROK.search(reszta[x.end() :])
            ):
                continue  # „ask Anna if she approves the budget”
            yield m.start(), ile + x.end()
        if x := re.match(_OK_ODE_MNIE, reszta):
            yield m.start(), ile + x.end()
        if x := re.match(
            rf"(?:i|we)(?:'ve|'m|'ll| have| had)?(?: \w+ly| personally| finally)? (?:{_I_DECIDE}|back\b)", reszta
        ):
            yield m.start(), ile + x.end()
    for m in re.finditer(_PO, t):
        czyja = z[m.start("czyja") : m.end("czyja")]
        if re.search(rf"{_TRESC.pattern}[^,;:]*$", t[: m.start()]) and not re.search(r"\b(?:moj|my\b)", m[0]):
            continue  # „napisz Ani, że po akceptacji szefa ruszamy”
        if all(plaski(x) in _WTRACENIA or _osoba(x) for x in czyja.split()):
            yield m.span()
    for m in re.finditer(_NA_KOGO, t):
        na, kto = m["na"], z[m.start("na") : m.end("na")]
        if re.match(rf"(?:\S+ )?(?:{_JA}|{_GOTOWE})", na) or _osoba(kto.split(",")[0]):
            yield m.span()
    for m in re.finditer(rf"{_KONTRAST}?(?P<co>{_ZAPYTAJ})(?P<r>{_ZNAK}*)(?P<d>, (?:czy|if|whether)\b{_ZNAK}*)?", t):
        r, dalej = m["r"], (m["r"] or "") + (m["d"] or "")
        zgoda = re.search(rf"\b(?:o|for) (?:\S+ )?{_GOTOWE}", dalej)
        czy = re.search(r"\b(?:czy|if|whether) (?:\S+ ){0,2}?(?:moge|mozesz|mozna|moze|wys|ok|sie zgadza|akcept|i can|you can|"
                        r"it's ok|its ok|to (?:send|post|delete|publish))", dalej)  # fmt: skip
        ja = re.search(rf"\b{_JA}", r)
        if not zgoda and not (czy and (ja or _osoba(z[m.start("r") : m.end("r")]))):
            if not ja or _INNY_TEMAT.match(r[ja.end() :]):
                continue
            sam_koniec = re.fullmatch(r" ?(?:o to|about it|prosze|please)? ?", r[ja.end() :]) and not _GDY_COS.match(
                t, m.end()
            )
            sam_koniec = sam_koniec and t[m.start() : m.start("co")].strip()
            if not re.search(rf"{_NAJPIERW}|{_PRZED}", t[max(0, m.start() - 12) : m.end()]) and not sam_koniec:
                continue
        yield m.start("co"), m.end()
    for m in re.finditer(rf"\b{_UZGODNIJ}(?:\S+ ?){{1,2}}", t):
        kto = re.search(r"(?:\b(?:ze?|u|with|by|past)) ", m[0])
        if kto is None:
            continue
        r = m[0][kto.end() :]
        if re.match(r"(?:mna|mnie|me|legal)\b", r) or _osoba(
            z[m.start() + kto.end() : m.end()].split(",")[0].split(" ")[0]
        ):
            yield m.span()
    for m in re.finditer(rf"\b{_POKAZ}{_ZNAK}*", t):
        czolo = t[max(0, m.start() - 12) : m.end()]
        przed = t[: m.start()]
        if re.search(rf"\b{_JA}", m[0]) and (x := re.search(rf"{_ZANIM_TO},? $", przed)):
            yield x.start(), m.end()
        elif (x := re.search(rf"{_ZANIM_TO} (?:mi|mnie) $", przed)) and re.match(r"pokaz\b", m[0]):
            yield x.start(), m.end()
        elif re.search(rf"\b{_JA}", m[0]) and re.search(rf"{_NAJPIERW}|{_PRZED}|{_SZKIC}|{_DO_OCENY}", czolo):
            yield m.span()
        elif re.match(rf"{_POKAZ} (?:mi |to )*znac {_PRZED}", m[0]) or re.search(rf"{_NAJPIERW} $", t[: m.start()]):
            if re.match(r"(?:pokaz|show)\b", m[0]) or "znac" in m[0]:
                yield m.span()
    for m in re.finditer(_KROTKO, t):
        ja, kim = rf"{_JA}|mna\b", z[m.start("z_kim") : m.end("z_kim")] if m["z_kim"] else ""
        czyja = z[m.start("czyja") : m.end("czyja")] if m["czyja"] is not None else None
        if kim and not (re.match(ja, plaski(kim)) or _osoba(kim)):
            continue
        if czyja is not None and not (re.match(ja, plaski(czyja)) or _osoba(czyja)):
            continue
        if not _TRESC.search(t[: m.start()]):  # „napisz Ani, że po rozmowie z Janem…”
            yield m.span()
    for m in re.finditer(rf"{_CHCE}{_ZNAK}*", t):
        czolo = t[max(0, m.start() - 12) : m.end()]
        if re.search(rf"{_NAJPIERW}|{_PRZED}", czolo) or re.match(r"(?:let me|daj mi|pozwol mi)\b(?!.*\bknow\b)", m[0]):
            yield m.span()


def _zakazy(z: str, t: str) -> Iterator[tuple[int, int, str]]:
    """„Wyślij…, ale nie wysyłaj bez mojej zgody”: zakaz na teraz przy zleceniu, razem z tym, czego dotyczy."""
    for m in re.finditer(_BEZ_ZGODY, t):
        czyja = z[m.start("czyja") : m.end("czyja")] if m["czyja"] else ""
        if all(plaski(x) in _WTRACENIA or _osoba(x) for x in czyja.split()) and not (m["kto"] or "").endswith("you "):
            yield *m.span(), z[m.start("co") : m.end("co")]
    for m in re.finditer(_JESZCZE_NIE, t):
        yield *m.span(), " ".join(z[m.start(g) : m.end(g)] for g in "abcdef" if m[g])


def czytaj(tekst: str | None) -> list[Warunek]:
    """Niespełnione warunki z własnych słów osoby, w kolejności."""
    wynik = []
    for z in zdania(wlasne_slowa.wlasne(tekst)):
        t = plaski(z)
        zakazy = list(_zakazy(z, t))
        for od, do, co in zakazy:
            wynik.append(Warunek(" ".join(z[od:do].split()), z, od, do, co))
        for od, do in sorted(set(_kandydaci(z, t))):
            czlon = re.split(r"[,;:(]|\b(?:ale|lecz|but)\b", t[:od])[-1]
            if _NIE.search(czlon) or _NIE_CZEKAJ.search(t[:od]):  # „nie musisz pytać”, „bez czekania na moje ok”
                continue
            if any(w.zdanie == z and w.od <= od < w.do for w in wynik):
                continue
            koniec = re.match(rf"{_ZNAK}*", t[do:]).end() + do
            przed = re.search(rf"{_PRZED} (?:tym,? |the |you )?(?P<co>{_ZNAK}+)", t[od:koniec])
            co = z[od:][przed.start("co") : przed.end("co")] if przed else ""
            pelny = m.start() if (m := re.search(rf"{_NAJPIERW} $", t[:od])) else od  # „najpierw” też z jej słów
            wynik.append(Warunek(" ".join(z[pelny:do].split()).strip(" ,;:"), z, od, do, co))
    return wynik


_WSTRZYMAJ = re.compile(
    rf"^\W*(?:(?:nie|no|nope|stop|ej|hej|oj|hey),? )(?:jeszcze |please |prosze )?{_CZEKAJ}|"
    rf"^\W*(?:prosze |please )?{_CZEKAJ} (?:jeszcze )?(?:z (?:tym|ta|wysyl|wpis|mail|publik|usuw)|with (?:it|this|that|the))|"
    r"^\W*(?:nie, )?(?:jeszcze nie|not yet|nie teraz|not now)\b(?=\W|$)"
)


def wstrzymuje(tekst: str | None) -> bool:
    """„Nie, poczekaj z tym do jutra”, „jeszcze nie, liczby są złe”: odpowiedź na wcześniejsze zlecenie."""
    return bool(_WSTRZYMAJ.match(plaski(wlasne_slowa.wlasne(tekst)).strip()))
