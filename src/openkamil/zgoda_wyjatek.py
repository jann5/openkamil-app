"""Wyjątek powiedziany obok zgody: „wysyłaj maile na… bez pytania, ale oferty najpierw mi pokaż”, „… oprócz ofert”,
„send updates without asking, except prices”.

Liczy się budowa zdania, nie lista zwrotów. Wyjątkiem jest nazwana rzecz, która stoi po słowie wyłączającym („oprócz”,
„z wyjątkiem”, „tylko nie”, „except”) albo w części zdania, w której osoba chce ją zobaczyć, zatwierdzić lub wysłać sama.
„Wysyłaj raport bez pytania i pokaż mi wyniki” oraz „ale najpierw sprawdź ceny w cenniku” wyjątkami nie są: pierwsze
prosi o coś obok, drugie każe sprawdzić Kamilowi. „Pierwszą mi pokaż, potem wysyłaj bez pytania” mówi o kolejności.

Działa tylko obok zgody (`zgody.rozpoznaj`). Te same słowa bez niej niczego tu nie znaczą."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from openkamil import cofniecie_o_czym as o_czym
from openkamil import zgoda_o_czym
from openkamil.cofniecie_o_czym import RZECZ, WYSYLKA, Cofniecie
from openkamil.zgoda_o_czym import ADRES

_ZGODA = re.compile(
    r"\bbez\s+(?:\w+\s+){0,2}(?:pyta|zgod|potwierdz|akceptac|zatwierdz)\w*|\bnie\s+(?:\w+\s+)?(?:pytaj|pytać)|\bzgod[ęa]\b|"
    r"\bwithout\s+(?:\w+\s+){0,3}(?:ask|check|confirm|approv|permission|consent)\w*|"
    r"\b(?:don['’]?t|do\s+not|no\s+need\s+to|stop|never)\s+(?:\w+\s+){0,2}ask\w*|\bpermission\b",
    re.I,
)
_PO_ANGIELSKU = set("the me you without asking show see want first before send post is are except its approval".split())
_DZIELI_EN = re.compile(r"[;–—]|[,:](?!\d)|\s-\s|\b(?:and|but|then|while|whereas|though|however|so)\b", re.I)
_KONTRAST = re.compile(r"\b(?:ale|lecz|but|while|whereas|though|however)\b", re.I)
_KONTRAST_W_SRODKU = set("jednak natomiast tylko zas however though only".split())

# --- co wyłącza ---
_OPROCZ = re.compile(
    r"^(?:oprocz|procz|poza|minus|wyjawszy|pomijajac|wylaczajac|wylaczeniem|except|excepting|excluding|unless)$"
)
_WYJATEK = re.compile(r"^(?:wyjat(?:ek|k\w*)|exceptions?)$")
_DWA_SLOWA = {
    ("chyba", "ze"),
    ("nie", "liczac"),
    ("other", "than"),
    ("apart", "from"),
    ("aside", "from"),
    ("save", "for"),
}
_DODAJE = set("tez takze rowniez also too".split())  # „oprócz raportu wysyłaj też ofertę”: jedno i drugie
_NIE = {"nie", "not"}
_ZA_NIE = set("tylko byle juz tak ale and but just".split())
_NIE_O_RZECZY = set(  # „ale nie w weekend”, „ale nie za długie”, „but not too long”
    "za zbyt tak w we na o od do po przed przy czesciej wiecej dluzej pozniej wczesniej too so on in at more later before after".split()
)
_KIEDY = re.compile(  # „oprócz weekendów” mówi o porze, a nie o tym, co w wiadomości
    r"^(?:poniedzial\w*|wtor(?:ek|k\w*)|srod[ayeo]\w*|czwart(?:ek|k\w*)|piat(?:ek|k\w*)|sobot\w*|niedziel\w*|weekend\w*|"
    r"swiat|swiet\w*|swiat(?:a|eczn\w*)|noc(?:y|e|ami|ach)?|wieczor\w*|rano|poran\w*|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|"
    r"holidays?|nights?|evenings?|mornings?)$"
)

# --- kto patrzy ---
_POKAZ = re.compile(
    r"^(?:(?:po|przed)?kaz(?:uj|yw|a)?\w*|pokaz\w*|przedstaw\w*|(?:za|do|o|s)?pyt(?:aj|ac|am|asz)\w*|konsult\w*|skonsult\w*|"
    r"uzgod\w*|uzgadn\w*|dogad\w*|show\w*|ask|consult\w*|run|clear|discuss)$"
)
_PYTAJ = re.compile(r"^(?:(?:za|s)?pytaj|ask)$")  # „a w Confluence pytaj”: bez „mnie”, bo to po „nie pytaj” jasne
_PO_PYTAJ = set("o na w we przy przed do dla zanim zawsze about in on at before for with always first".split())
_OCENIA = re.compile(
    r"^(?:zobacz\w*|widz\w*|obejrz\w*|oglad\w*|(?:prze|przy)?jrz\w*|przegl\w*|(?:prze)?czyta\w*|sprawdz\w*|zatwierdz\w*|"
    r"(?:za)?akcept\w*|potwierdz\w*|autoryz\w*|(?:z)?decyd\w*|decyzj\w*|wglad\w*|podglad\w*|zerk\w*|okiem|opini\w*|"
    r"zgod\w*|see|view|review\w*|check\w*|approv\w*|confirm\w*|look|preview|read|verify|ok|okay|permission|consent)$"
)
_SAM_SPRAWDZ = re.compile(  # „najpierw sprawdź ceny”: to ma zrobić Kamil
    r"^(?:sprawdz(?:aj)?|przejrz(?:yj)?|przegladaj|zobacz|(?:prze)?czytaj|obejrz(?:yj)?|ogladaj|(?:po|za)twierdz(?:aj)?|akceptuj|zerknij)$"
)
_MNIE = set("mi mnie mna ja me i id ill im us myself".split())
_MOJ = re.compile(r"^(?:moj\w*|nasz\w*|my|our)$")
_CHCE = re.compile(r"^(?:chc\w*|wol[ea]\w*|musze|musimy|chcial\w*)$")
_JA_ROBI = re.compile(r"(?:e|am|em|imy|amy|emy)$")  # „zobaczę”, „sprawdzam”
_WYMAGA = re.compile(r"^(?:wymaga\w*|musz\w*|need|needs|require|requires|must)$")
_Z = {"ze", "z", "u", "with", "by", "past", "przez", "przeze"}
_NAJPIERW = set("najpierw wczesniej uprzednio zanim first before beforehand prior".split())
_WYSLANIE = re.compile(r"^(?:wys[ly]\w*|publik\w*|wrzuc\w*|wpis\w*|odpow\w*)$")
_POTEM = re.compile(r"^(?:potem|pozniej|nastepn\w*|kolejn\w*|dopiero|then|afterwards|after|later|next|subsequent)$")
_RESZTA = re.compile(r"^(?:reszt\w*|pozostal\w*|inne|rest|others?|else)$")
_ZOSTAW = re.compile(r"^(?:zostaw\w*|zostaj\w*|leave)$")
_OSOBISCIE = set("sam sama samodzielnie osobiscie ja myself".split())
_NIE_POKAZUJ = set("nie nigdy dont never not bez without".split())

_PRZYIMEK = set("na po w we przy do dla od on in at for with after to o about".split())
_ZAIMEK = set("je ja go ich te to them those these it ones one taki taka takie".split())
_JESLI = set("jesli jezeli gdy gdyby kiedy jak if when whenever".split())
# „Jeśli to oferta”, „gdy w mailu będzie cena” nazywa rzecz. „Jak przyjdzie odpowiedź” i “when she replies” mówi, kiedy.
_WIAZE = re.compile(
    r"^(?:to|o|jest|sa|bedzie|beda|bylaby|bylby|chodzi|maja?|dotycz\w*|zawier\w*|pojawi\w*|pad(?:a|n)\w*|its|is|are|be|has|have|"
    r"theres|theyre|about|concerns?|contain\w*|includ\w*|mention\w*|involv\w*)$"
)
_OSOBY = set(
    "on ona ono oni one mu jej jemu nim nia nimi ktos ktokolwiek kogos komus nikt cos cokolwiek nic ten ta tego tej tym "
    "he she they we us him her his hers their it its this that who whoever someone somebody anyone anybody everyone "
    "everybody something anything nothing".split()
)
_STAN = re.compile(r"^(?:gotow\w*|skoncz\w*|zrobion\w*|ready|done|finished|complete)$")  # „jak będzie gotowe”
_BEZ_TRESCI = re.compile(  # słowa wokół rzeczy, które jej nie nazywają: „gdy w mailu będzie cena”, „those with prices”
    r"^(?:zawier\w*|dotycz\w*|mow[aiy]\w*|bedzie|beda|jest|sa|ma|maja|bylo|pojawi\w*|padn\w*|kazd\w*|wszelk\w*|jakie\w*|taki\w*|"
    r"te[nj]?|nich|nim|niej|daj\w*|dawaj\w*|podes\w*|podsy\w*|przysy\w*|przysl\w*|przynos\w*|okiem|rzuc\w*|osobno|jedyn\w*|"
    r"natomiast|zas|tylko|pierwsz\w*|koniec|koncu|okazj\w*|stron\w*|uwag\w*|contain\w*|includ\w*|mention\w*|involv\w*|let|get|"
    r"like|would|want|need\w*|requir\w*|must|always|those|ones|only|however|though|other|than|apart|from|aside|save|"
    r"chyba|liczac|bylyby|by|past|leave|handle|ill|id|im|wolalb\w*|chcial\w*|wymaga\w*|musz\w*|zostaj\w*|zostaw\w*|my|our|moj\w*|"
    r"myself|osobiscie|there|theres|theyre|them|chc\w*|wyjat\w*|exceptions?)$"
)

# Rzecz z wyjątku, którą w treści widać po czym innym niż nazwa: „ceny” to w ogłoszeniu „1200 zł”.
_KLASY = {
    "oferta": re.compile(
        r"^(?:ofert|wycen|cen(?:a|y|e|om|ami|ach|nik\w*)?$|rabat|promocj|offer|quot|pric|discount|proposal)"
    ),
    "kwota": re.compile(r"^(?:cen(?:a|y|e|om|ami|ach|nik\w*)?$|kwot|koszt|stawk|pieniad|pric|amount|cost|money)"),
    "umowa": re.compile(r"^(?:umow|umow$|kontrakt|aneks|contract|agreement)"),
    "obietnica": re.compile(r"^(?:obietnic|gwaranc|promis|guarant)"),
    "zobowiazanie": re.compile(r"^(?:zobowiaz|gwaranc|commitment|guarant)"),
    "haslo": re.compile(r"^(?:hasl|hasel|password|pin(?:y|u|ow|s)?$)"),
    "dane_osobowe": re.compile(r"^(?:osobow|personal)"),
    "dane:dokument": re.compile(r"^(?:pesel|paszport|passport|ssn)"),
    "dane:zarobki": re.compile(r"^(?:premi|pensj|wynagrodz|zarob|salar|bonus|payroll|wage)"),
    "dane:zdrowie": re.compile(r"^(?:zdrow|chorob|medical|health|illness)"),
}


@dataclass(frozen=True)
class _Czesc:
    od: int
    do: int
    zdanie: int
    kontrast: bool  # przed nią stoi „ale”, „but”
    slowa: tuple[tuple[str, int], ...]  # wyraz bez ogonków i miejsce, w którym się kończy

    @property
    def s(self) -> list[str]:
        return [x for x, _ in self.slowa]


_DOPELNIENIE = set("a an the my me us you him her them it this that these those your our his their all every".split())
_PRZYMIOTNIK = re.compile(r"(?:[yi]ch|ego|ej)$")  # „oprócz nowych umów”


def _czesci(t: str) -> list[_Czesc]:
    zakryty = ADRES.sub(lambda m: "0" * len(m[0]), t)
    wynik, poczatek = [], 0
    konce = [*((m.start(), m.end()) for m in o_czym.GRANICA.finditer(zakryty)), (len(t), len(t))]
    for nr, (koniec, dalej) in enumerate(konce):
        po_ang = len(_PO_ANGIELSKU & set(o_czym.slowa(zakryty[poczatek:koniec]))) >= 1
        dzieli = _DZIELI_EN if po_ang else zgoda_o_czym._DZIELI  # „i” i „a” są po angielsku zwykłymi słowami
        od, kontrast = poczatek, False
        for m in [*dzieli.finditer(zakryty, poczatek, koniec), None]:
            do = m.start() if m else koniec
            wyrazy = tuple(
                (x, w.end()) for w in re.compile(r"[\w'’]+").finditer(zakryty, od, do) for x in o_czym.slowa(w[0])
            )
            if wyrazy or m is None:
                wynik.append(_Czesc(od, do, nr, kontrast, wyrazy))
                kontrast = False
            if m:
                kontrast, od = kontrast or bool(_KONTRAST.search(m[0])), m.end()
        poczatek = dalej
    return wynik


# „przyjdzie”, „odezwie”, „odpisze”, „zapłacili”: forma czasownika, której polecenia nie mają
_BYWA_CZYNNOSCIA = re.compile(r"\w(?:dzie|[eo]zwie|pisze|uje|uja|[ai]li)$")


def _nazwy(slowa: Iterable[str]) -> tuple[str, ...]:
    return tuple(
        x
        for x in zgoda_o_czym._tresc(slowa)
        if not (
            _BEZ_TRESCI.match(x)
            or _POKAZ.match(x)
            or _OCENIA.match(x)
            or _POTEM.match(x)
            or _RESZTA.match(x)
            or _KIEDY.match(x)
            or _STAN.match(x)
        )
        and x not in _MNIE | _NAJPIERW | _KONTRAST_W_SRODKU | _OSOBISCIE | _OSOBY
    )


def _rzeczy(s: list[str]) -> tuple[str, ...]:
    """Nazwy rzeczy z części zdania. Z warunku tylko wtedy, gdy mówi on, co jest w wiadomości, a nie, co się stanie."""
    i = next((i for i, x in enumerate(s) if x in _JESLI), len(s))
    return (*_nazwy(s[:i]), *(_nazwy(s[i + 1 :]) if any(map(_WIAZE.match, s[i + 1 :])) else ()))


def _bez_zgody(kawalek: str) -> str:
    """Sama zgoda („wysyłaj maile do Anny bez pytania”) nie nazywa wyjątku. Nazywa go to, co stoi po niej, i „poza
    fakturami” przed nią."""
    wynik: list[str] = []
    for c in _czesci(kawalek):
        zgoda = None if {"nie", "dont", "never"} & set(c.s) else _ZGODA.search(kawalek, c.od, c.do)
        if zgoda:
            przed = ((x, k) for x, k in c.slowa if k <= zgoda.start() and (_OPROCZ.match(x) or _WYJATEK.match(x)))
            od = next((k for _, k in przed), zgoda.start())
            wynik += (kawalek[od : zgoda.start()], kawalek[zgoda.end() : c.do])
        else:
            wynik.append(kawalek[c.od : c.do])
    return " ".join(wynik)


def ma_rzecz(kawalek: str) -> bool:
    """Czy te słowa w ogóle coś nazywają: „nie w piątki” to pora, a „if he replies show me the reply” to odpowiedź."""
    if ADRES.search(reszta := _bez_zgody(kawalek)):
        return True
    s = [x for x in o_czym.slowa(reszta) if x not in _ZA_NIE]
    return bool(_nazwy(s)) or any(x.endswith("osc") and not o_czym._WYSYLKI.match(x) for x in s)


def stoi_w(nazwa: str, kawalek: str) -> bool:
    """Czy ta nazwa, w dowolnej odmianie, stoi w kawałku poza samą zgodą: „umowa” w „z wyjątkiem umów”."""
    slowa = o_czym.slowa(_bez_zgody(kawalek))
    return any(x in slowa or o_czym.pasuje((x,), " ".join(slowa)) for x in nazwa.split())


def nazwa_rzeczy(fraza: str) -> tuple[str, ...]:
    """Słowa frazy, które nazywają rzecz. Pusto, gdy jest w niej czynność, zaimek albo sama wysyłka („przyjdzie”, „he”,
    „mail do Anny”)."""
    if ADRES.search(fraza) or any(map(o_czym._WYSYLKI.match, o_czym.slowa(fraza))):
        return ()
    wynik: list[str] = []
    s = o_czym.slowa(fraza)
    for i, x in enumerate(s):
        # „Order” i „umów” na końcu nazwy to rzecz, a „umów spotkanie” to czynność.
        na_koncu = i == len(s) - 1 and _bywa_rzecza(x) and not zgoda_o_czym._BEZOKOLICZNIK.match(x)
        if x.endswith("osc") or (
            na_koncu and not _OCENIA.match(x)
        ):  # „płatność” kończy się jak bezokolicznik, ale jest rzeczą
            wynik.append(x)
        elif x in _OSOBY | _MNIE or _BYWA_CZYNNOSCIA.search(x) or zgoda_o_czym._polecenie(x):
            return ()
        else:
            wynik += _nazwy((x,))
    return tuple(wynik)


def _bywa_rzecza(x: str) -> bool:
    """„Umów”, „ustaw”, „order”: polecenie i rzecz pisze się tak samo. „Wysyłaj” i „pokaż” rzeczą nie są nigdy."""
    return zgoda_o_czym._polecenie(x) and not (
        zgoda_o_czym._PEWNE.match(x) or x in zgoda_o_czym._ROB or o_czym._WYSYLA.match(x) or _POKAZ.match(x)
    )


def _czynnosc(x: str) -> bool:
    return bool(o_czym._WYSYLA.match(x)) or zgoda_o_czym._polecenie(x) or x in zgoda_o_czym._ROB


def _za_wylaczeniem(cz: list[_Czesc], nr: int) -> int | None:
    """Miejsce w części, za którym stoi to, czego zgoda nie obejmuje: „oprócz |ofert”, „tylko nie |oferty”."""
    s = cz[nr].s
    for i, x in enumerate(s):
        if tuple(s[i : i + 2]) in _DWA_SLOWA:
            return i + 2
        if _OPROCZ.match(x) or (_WYJATEK.match(x) and not {"bez", "without"} & set(s[max(0, i - 2) : i])):
            return i + 1
        if x in _NIE and (cz[nr].kontrast or i or nr) and all(y in _ZA_NIE for y in s[:i]):
            dalej = s[i + 1 :]
            if dalej and dalej[0] not in _NIE_O_RZECZY and not any(map(_czynnosc, dalej)):
                return i + 1
    if len(s) > 1 and s[-1] in _NIE and nr and not any(map(_czynnosc, s)):
        return 0  # „…, ale oferty już nie”
    return None


def _nazwy_po_wylaczeniu(s: list[str], pelne: bool, po_ang: bool) -> tuple[tuple[str, ...], int]:
    """Nazwy zaraz po „oprócz” i miejsce, w którym zaczyna się już co innego. Stoi tam rzecz, a nie polecenie, więc „umów”,
    „prac” i „orders” są tu rzeczami także wtedy, gdy gdzie indziej bywają czasownikiem. `pelne`: rzecz już padła, więc
    takie słowo jest poleceniem, gdy ma dopełnienie („oprócz ofert, umów spotkanie”). Po angielsku dopełnienie poznać
    po „me” albo „the”, bo “order changes” to jedna nazwa."""
    nazwy: list[str] = []
    for i, x in enumerate(s):
        if x in zgoda_o_czym._CALOSC or x in {"bez", "without"}:
            return tuple(nazwy), i
        if _czynnosc(x):
            dalej = s[i + 1] if i + 1 < len(s) else None
            if po_ang and dalej is not None:
                sama = dalej not in _DOPELNIENIE
            else:
                sama = dalej is None or dalej in _PRZYIMEK | {"z", "ze"} or _czynnosc(dalej)
            if not _bywa_rzecza(x) or (pelne and not (sama and not zgoda_o_czym._BEZOKOLICZNIK.match(x))):
                return tuple(nazwy), i
            nazwy.append(x)
            pelne = True
        elif n := _nazwy((x,)):
            nazwy += n
            pelne = not _PRZYMIOTNIK.search(x)
        elif not pelne and _OCENIA.match(x) and not _JA_ROBI.search(x):  # „oprócz zgód”, “except checks”
            nazwy.append(x)
            pelne = True
        elif _KIEDY.match(x) or x in _JESLI | _MNIE | {"tym", "tego"}:  # „poza tym umów spotkanie”
            pelne = True
    return tuple(nazwy), len(s)


def _wylaczone(t: str, cz: list[_Czesc], nr: int) -> tuple[tuple[str, ...], tuple[str, ...], str] | None:
    """Nazwy i adresy wyłączone ze zgody razem z ich słowami."""
    if (i := _za_wylaczeniem(cz, nr)) is None:
        return None
    zdanie = {x for c in cz if c.zdanie == cz[nr].zdanie for x in c.s}
    if _DODAJE & zdanie:
        return None
    if i >= len(cz[nr].slowa):  # „oferty to wyjątek”
        i = 0
    od = cz[nr].slowa[i - 1][1] if i else cz[nr].od
    nazwy: list[str] = []
    do = od
    # „Chyba że”, „unless” i „tylko nie” otwierają zdanie, a nie nazwę: tam czasownik jest zwykłym czasownikiem.
    pelne = not i or cz[nr].s[i - 1] in {"unless", "ze"} | _NIE
    po_ang = bool(_PO_ANGIELSKU & set(o_czym.slowa(t[: cz[nr].do])))
    for k in range(nr, len(cz)):  # „oprócz ofert, umów i faktur”
        if cz[k].zdanie != cz[nr].zdanie or (k > nr and cz[k].kontrast):
            break
        if k > nr and len(cz[k].s) == 1 and not o_czym._WYSYLA.match(cz[k].s[0]):  # „umów” to tutaj nie rozkaz
            nazwy.append(cz[k].s[0])
            continue
        od_k = i if k == nr else 0
        n, stop = _nazwy_po_wylaczeniu(cz[k].s[od_k:], pelne if k == nr else True, po_ang)
        if k > nr and stop < len(cz[k].s) and not n:
            break
        nazwy += n
        if stop:
            do = cz[k].slowa[od_k + stop - 1][1]
        if od_k + stop < len(cz[k].s):
            break
    return tuple(nazwy), tuple(ADRES.findall(t[od:do])), t[od:do]


def _przez_osobe(s: list[str]) -> tuple[bool, bool]:
    """(osoba chce to zobaczyć, zatwierdzić albo wysłać sama, od razu wiadomo, że najpierw)."""
    ja = bool(_MNIE & set(s)) or any(map(_CHCE.match, s))
    pokaz = any(map(_POKAZ.match, s))
    ocenia = [i for i, x in enumerate(s) if _OCENIA.match(x)]
    ze_mna = any(x in _Z and s[i + 1] in _MNIE for i, x in enumerate(s[:-1]))
    moja = any(_MOJ.match(y) for i in ocenia for y in s[max(0, i - 2) : i])
    robi = any(_JA_ROBI.search(s[i]) and not _SAM_SPRAWDZ.match(s[i]) for i in ocenia)
    osoby = [i for i in ocenia if not _SAM_SPRAWDZ.match(s[i])]
    patrzy = (
        (pokaz and ja)
        or (bool(ocenia) and (ze_mna or moja))
        or (bool(osoby) and (ja or robi or any(map(_WYMAGA.match, s))))
    )
    sam = any(o_czym._WYSYLA.match(x) and (_JA_ROBI.search(x) or "i" in s or "ill" in s) for x in s)
    zostaje = (any(map(_ZOSTAW.match, s)) and bool(_MNIE & set(s))) or (sam and bool(_OSOBISCIE & set(s)))
    przed = any(x == "przed" and any(map(_WYSLANIE.match, s[i + 1 : i + 3])) for i, x in enumerate(s))
    najpierw = bool(_NAJPIERW & set(s)) or przed
    if _NIE_POKAZUJ & set(s):  # „ofert nie musisz mi pokazywać”, ale „ofert nie wysyłaj bez pokazania mi”
        zakaz = {"nie", "dont", "never", "nigdy"} & set(s) and any(map(o_czym._WYSYLA.match, s))
        bez = najpierw or {"bez", "without"} & set(s)
        return bool(zakaz and bez and (pokaz or patrzy)), True
    if any(_PYTAJ.match(x) and (i + 1 == len(s) or s[i + 1] in _PO_PYTAJ) for i, x in enumerate(s)):
        return True, True  # „pytaj Anię o ceny” to polecenie dla Kamila, a „o ceny pytaj” to prośba tej osoby
    return patrzy or zostaje or (najpierw and (ja or pokaz)), najpierw or zostaje or ze_mna or moja


def _z_przodu(s: list[str], nazwy: tuple[str, ...]) -> bool:
    """„Oferty pokazuj mi”: rzecz stoi przed czynnością, więc jest przeciwstawiona reszcie."""
    czyn = next((i for i, x in enumerate(s) if _POKAZ.match(x) or _OCENIA.match(x) or _czynnosc(x)), len(s))
    return any(x in nazwy and (i == 0 or s[i - 1] not in _PRZYIMEK) for i, x in enumerate(s[:czyn]))


_JAKIE_MIEJSCE = re.compile(r"(?:folder|katalog|kalendarz|kana[lł])\w{0,4}$|(?:directory|calendar|channel)s?$")


def wyjatki(tekst: str, *, zgoda_jest: bool = False) -> list[Cofniecie]:
    """Rzeczy, których nie obejmuje zgoda z tych słów, w tej samej postaci co „ale o oferty zawsze pytaj”. `zgoda_jest`:
    zgoda już powstała (np. przy zakładaniu stałego zadania), więc „bez pytania” nie musi w nich stać."""
    t = str(tekst or "")
    zgoda = _ZGODA.search(t)
    if zgoda is None and not zgoda_jest:
        return []
    cz = _czesci(t)
    wynik: list[Cofniecie] = []

    def dodaj(nazwy: tuple[str, ...], adresy: tuple[str, ...], fraza: str) -> None:
        # „Poza folderem Faktury”: wyjątkiem są Faktury, a nie każdy folder.
        nazwy = tuple(x for x in nazwy if not _JAKIE_MIEJSCE.match(x)) or nazwy
        if nazwy or adresy:
            wynik.append(Cofniecie(RZECZ, (*adresy, *nazwy), "", fraza))
        elif any(map(o_czym._WYSYLKI.match, o_czym.slowa(fraza))):  # „oprócz maili”
            wynik.append(Cofniecie(WYSYLKA, (), fraza, fraza))

    for nr, c in enumerate(cz):
        if (w := _wylaczone(t, cz, nr)) is not None:
            dodaj(*w)
            continue
        s, fraza = c.s, t[c.od : c.do]
        if _ZGODA.search(fraza) and not {"nie", "dont", "never"} & set(s):
            continue
        jest, najpierw = _przez_osobe(s)
        if not jest or any(x.startswith("pierwsz") for x in s) or ("the", "first") in zip(s, s[1:], strict=False):
            continue
        nazwy, adresy = _rzeczy(s), tuple(ADRES.findall(fraza))
        poprzednia = cz[nr - 1] if nr and cz[nr - 1].zdanie == c.zdanie else None
        if not nazwy and not adresy and poprzednia is not None and not _ZGODA.search(t[poprzednia.od : poprzednia.do]):
            if (_JESLI & set(poprzednia.s[:2])) or _ZAIMEK & set(s):  # „jeśli to oferta, najpierw mi pokaż”
                nazwy, fraza = _rzeczy(poprzednia.s), t[poprzednia.od : c.do]
                dodaj(nazwy, adresy, fraza)
                continue
        z_przodu = _z_przodu(s, nazwy)
        if (
            zgoda is not None and c.do <= zgoda.start()
        ):  # przed zgodą: „najpierw pokaż mi raport, potem wysyłaj go bez pytania” to kolejność
            dalej = [x for d in cz[nr:] if d.zdanie <= c.zdanie + 1 for x in d.s]
            if not any(map(_RESZTA.match, dalej)) and (not z_przodu or any(map(_POTEM.match, dalej))):
                continue
        kontrast = c.kontrast or bool(_KONTRAST_W_SRODKU & set(s))
        if najpierw or z_przodu or kontrast:
            dodaj(nazwy, adresy, fraza)
    return wynik


def klasa_pasuje(nazwy: Collection[str], klasy: Collection[str]) -> bool:
    """Czy klasa treści jest tym, co mówią nazwy: „ceny” to w ogłoszeniu „1200 zł”."""
    return any(k in klasy and any(map(r.match, nazwy)) for k, r in _KLASY.items())


def pasuje(rzecz: Collection[str], tytul: str, tresc: str, klasy: Collection[str]) -> bool:
    """Czy działanie jest tym, co osoba zastrzegła: po nazwie w tytule i całej treści albo po klasie treści („ceny”)."""
    nazwy = tuple(x for x in rzecz if not ADRES.fullmatch(x))
    if klasa_pasuje(nazwy, klasy):
        return True
    return bool(nazwy) and o_czym.pasuje(nazwy, f"{tytul}\n{tresc[:20_000]}")
