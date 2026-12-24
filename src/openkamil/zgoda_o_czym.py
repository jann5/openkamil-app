"""Na co osoba daje zgodę słowami „bez pytania” i „nie pytaj mnie”: tylko na to, przy czym te słowa stoją.

„Usuń pliki tymczasowe bez pytania i wyślij raport na…” to zgoda na usunięcie, a nie na maile; „nie pytaj mnie o kolory”
nie mówi nic o wysyłaniu. Jak w `cofniecie_o_czym`, liczy się budowa zdania: o zgodzie decyduje polecenie, przy którym
stoi „bez pytania”, a gdy jest tam sama nazwa („następne też bez pytania”), to polecenie wcześniejsze. Gdy nie wiadomo,
zgody stałej nie ma i człowiek widzi zwykłą kartę."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from openkamil import cofniecie_o_czym as o_czym
from openkamil import wlasne_slowa
from openkamil.cofniecie_o_czym import OBOK, RZECZ, WYSYLKA

ADRES = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|<[#@!][^>\s]*>|[#@][\w-]+")
_DZIELI = re.compile(
    r"[;–—]|[,:](?!\d)|\s-\s|(?<![\w-])(?:i|oraz|a|ale|lecz|potem|nastepnie|następnie|and|then|but)(?![\w-])", re.I
)

WYSYLA, OGOLNE, INNE, STWIERDZENIE = "wysyla", "ogolne", "inne", "stwierdzenie"
_WYSYLA_TEZ = re.compile(
    r"^(?:(?:po|za)?(?:informuj|informow|wiadam|wiadom)\w*|przypom\w*|isc|idz\w*|trafi\w*|leci\w*)$"
)
_POSZLO = re.compile(r"^(?:po|wy|prze)?sz(?:l[aoiy]|edl)\w*$|l[ae]s$")  # „mail poszedł bez pytania!”: skarga
_STWIERDZA = re.compile(r"(?:[aeo]|[aeu]m|em[yo]|amy|cie|l[ae]s|l|li|ly|no|to)$")  # „wysyła”, „piszę”, „wysłano”
_NAZYWA = re.compile(r"(?:k[aieu]|cj\w|ni[aeu]\w*|n[aey]\w{0,2})$")  # „wysyłka”, „publikacja”, „wysłane”
_BEZOKOLICZNIK = re.compile(r"^\w{2,}(?:[aeiuy]c|sc|zc|sz)$")
_PEWNE = re.compile(r"^\w{2,}[aiuy]j$")
_NIE_POLECENIE = set("miesiac tysiac noc noce moc pomoc wiec rzecz mecz ksiadz kolej kraj obiad zasz".split())
_MODALNE = set("mozesz mozecie masz macie musisz musicie bedziesz chcesz zechcesz mozna".split())
_ROB = set("rob zrob robic zrobic robisz zrobisz dzialaj dzialac dzialasz kontynuuj dawaj wykonuj jedz".split())
_CALOSC = set("wszystko wszystkie calosc oba obie obydwa everything all".split())
_ZEBY = re.compile(r"^(?:ze|a)?by(?:s|scie|m)?$|^niech$")
_PYTA_O_POWOD = set("czemu dlaczego why".split())
_GO = set("go je ja ich jej jego".split())  # „przestań pytać o raport, wysyłaj go na…”
_KTOS = re.compile(
    r"\s*(?!Kamil|Mnie\b|Nas\b|Już\b|Więcej\b|O\b|Przed\b)[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]+"
)  # „nie pytaj Ani”
_TU = set("tu tutaj here".split())
_KIEDY = set(
    "codziennie dzien dnia dni dziennie tydzien tygodniu tygodnia tygodniowo miesiac miesiacu miesiaca miesiecznie rano "
    "wieczorem wieczor poludnie poludniu godzine godziny godzinie minut minuty dzis dzisiaj jutro pojutrze wczoraj potem "
    "poniedzialek wtorek sroda srode czwartek piatek sobota sobote niedziela niedziele poniedzialki wtorki srody czwartki "
    "piatki soboty niedziele regularnie stale nastepne nastepny nastepna nastepnym kolejne kolejny kolejna kolejnym "
    "reszte reszta pozostale tam ja je go jej jego im mu ich nam wam wiecej juz nigdy tylko dopoki sam sama samo smialo "
    "caly czas ciagle spokojnie zwyczajnie normalnie po prostu niepotrzebnie nie ni kamil niech wlasnie tak ok okej "
    "bez pytania pytan potwierdzenia akceptacji zatwierdzania mojej czekania "
    "daily weekly monthly".split()
)
_PUSTE = o_czym._OGOLNE | o_czym._WSTEP | _KIEDY | _MODALNE | _ROB


@dataclass(frozen=True)
class Zakres:
    tekst: str  # słowa osoby, których dotyczy zgoda: odbiorca musi paść w nich
    rzecz: tuple[str, ...] = ()  # „przestań pytać o raport”: tylko działanie, które się tak nazywa
    obok: str = ""  # inne wysyłanie w tej samej wiadomości: do osób tylko stąd zgody nie ma
    zakaz: tuple[str, ...] = ()  # „…, ale ofert nie wysyłaj”
    rodzaje: frozenset[str] | None = None  # rodzaj wysyłki ze słów po angielsku; None: z polskich słów w `tekst`

    @property
    def obok_tutaj(self) -> bool:
        return bool(_TU & set(o_czym.slowa(self.obok))) and not _TU & set(o_czym.slowa(self.tekst))

    def obejmuje(self, opis: str) -> bool:
        """Czy działanie o takim tytule jest tym, o czym mówi zgoda, a nie tym, co stoi obok niej albo jest zakazane."""
        if self.rzecz and not o_czym.pasuje(self.rzecz, opis):
            return False
        if o_czym.pasuje(self.zakaz, opis):
            return False
        obok = _tresc(o_czym.slowa(ADRES.sub(" ", self.obok)))
        tu = _tresc(o_czym.slowa(ADRES.sub(" ", self.tekst)))
        return not o_czym.pasuje(obok, opis) or o_czym.pasuje(tu, opis)


@dataclass(frozen=True)
class _Czesc:
    od: int
    do: int
    zdanie: int
    slowa: tuple[str, ...]


def _polecenie(s: str) -> bool:
    if s in _NIE_POLECENIE or s in _MODALNE:
        return False
    czyta = wlasne_slowa._CZYTANIE.match(s) and re.search(r"(?:j|[cd]?z|w|k|d)$", s)
    return wlasne_slowa.rozkaz(s) or bool(czyta) or bool(_BEZOKOLICZNIK.match(s))


def _czasownik(slowa: Iterable[str]) -> str | None:
    """Co każe zrobić ta część zdania. Wysyłanie wygrywa z niepewnym czasownikiem, a przegrywa z późniejszym pewnym."""
    s = list(slowa)
    if s and s[0] in o_czym._WARUNEK:  # „jak skończysz”
        return None
    zeby = any(map(_ZEBY.match, s)) or bool({"bedziesz", "bedziecie"} & set(s))  # „będziesz wysyłał” to nie skarga
    wynik = None
    for i, x in enumerate(s):
        if x in _NIE_POLECENIE or x in _MODALNE:
            continue
        if o_czym._WYSYLA.match(x) or _WYSYLA_TEZ.match(x) or (i == 0 and x in o_czym._WYSYLA_LUB_RZECZ):
            if _polecenie(x) or (zeby and not _NAZYWA.search(x)) or x in o_czym._WYSYLA_LUB_RZECZ or x.endswith("i"):
                wynik = WYSYLA
            elif _STWIERDZA.search(x) and not _NAZYWA.search(x):
                wynik = STWIERDZENIE
            elif wynik is None and i and s[i - 1] == "na" and x.endswith("nie"):  # „pozwalam na wysyłanie”
                wynik = WYSYLA
        elif x in _ROB:
            wynik = wynik or OGOLNE
        elif _POSZLO.search(x):
            wynik = STWIERDZENIE
        elif _polecenie(x) and (wynik != WYSYLA or _PEWNE.match(x) or x in wlasne_slowa._ROZKAZY):
            wynik = INNE
        elif wynik is None and i and s[i - 1] == "na" and re.search(r"(?:nie|cie)$", x):  # „zgoda na usuwanie”
            wynik = INNE
    return wynik


def _czesci(t: str) -> list[_Czesc]:
    zakryty = ADRES.sub(lambda m: "0" * len(m[0]), t)  # „wyslij@firma.pl” to adres, a nie polecenie
    wynik, poczatek = [], 0
    konce = [*((m.start(), m.end()) for m in o_czym.GRANICA.finditer(zakryty)), (len(t), len(t))]
    for nr, (koniec, dalej) in enumerate(konce):
        od = poczatek
        for a, b in [*((m.start(), m.end()) for m in _DZIELI.finditer(zakryty, poczatek, koniec)), (koniec, koniec)]:
            wynik.append(_Czesc(od, a, nr, tuple(o_czym.slowa(zakryty[od:a]))))
            od = b
        poczatek = dalej
    return wynik


def _tresc(slowa: Iterable[str]) -> tuple[str, ...]:
    """Nazwy rzeczy: bez poleceń, okoliczności i słów, które pasują do każdej wysyłki („maile”)."""
    return tuple(
        x
        for x in slowa
        if x not in _PUSTE
        and not x.isdigit()
        and not _polecenie(x)
        and not o_czym._WYSYLA.match(x)
        and not o_czym._WYSYLKI.match(x)
    )


def tresc(fraza: str) -> tuple[str, ...]:
    return _tresc(o_czym.slowa(ADRES.sub(" ", fraza)))


def _zakres(t: str, cz: list[_Czesc], od: int, do: int, nazwana: tuple[str, ...] = ()) -> Zakres:
    """Słowa zgody bez innych poleceń wysłania: „raporty wysyłaj bez pytania, a ofertę wyślij do…”."""
    zakaz = tuple(x for c in cz if _zabronione(c.slowa) for x in _tresc(c.slowa))
    tu = [x for c in cz[od : do + 1] for x in c.slowa]
    rzecz, adres = nazwana or _tresc(tu), bool(ADRES.search(t[cz[od].od : cz[do].do]))
    inne: list[_Czesc] = []
    if rzecz or adres:
        i = 0
        while i < len(cz):
            if od <= i <= do or _czasownik(cz[i].slowa) != WYSYLA:
                i += 1
                continue
            k = i + 1  # „wyślij ofertę Oli i Ani”: dalsze nazwy należą do tego samego polecenia
            while k < len(cz) and k != od and cz[k].zdanie == cz[i].zdanie and _czasownik(cz[k].slowa) is None:
                k += 1
            blok = cz[i:k]
            w_bloku = [x for c in blok for x in c.slowa]
            o_tym = o_czym.pasuje(rzecz, " ".join(w_bloku)) or (bool(nazwana) and bool(_GO & set(w_bloku)))
            if adres or not o_tym:
                inne += blok
            i = k
    if not inne:
        return Zakres(t, nazwana, zakaz=zakaz)
    zostaje = ", ".join(t[c.od : c.do] for c in cz if c not in inne)
    return Zakres(zostaje, nazwana, obok=", ".join(t[c.od : c.do] for c in inne), zakaz=zakaz)


def _zabronione(s: tuple[str, ...]) -> bool:
    """„Ofert nie wysyłaj”: zakaz w innej części niż zgoda."""
    for i, x in enumerate(s):
        if x in {"nie", "nigdy"} and any(o_czym._WYSYLA.match(y) and _polecenie(y) for y in s[i + 1 : i + 4]):
            return not {"bez", "pytaj", "pytac"} & set(s)
    return False


# „Nie pisz o cenach”: wskazówka do treści, a nie rzecz, której nie wolno wysłać.
_WSKAZOWKA = re.compile(
    r"\b(?:nie|nigdy|don['’]?t|do\s+not|never)\s+(?:\w+\s+){0,2}(?:(?:na)?pis\w*|wspomin\w*|wspomn\w*|informuj\w*|write|mention|post)\s+"
    r"(?:\w+\s+){0,2}(?:o|about|on)\s[^.,;:!?\n]*",
    re.I,
)


def bez_wskazowek(tekst: str) -> str:
    return _WSKAZOWKA.sub(" ", tekst)


def bez_pytania(tekst: str, od: int, do: int, *, nazwa: bool = True) -> Zakres | None:
    """Zgoda ze słów `tekst[od:do]` („bez pytania”) albo None, gdy stoją przy czymś innym niż wysyłanie. `nazwa=False`:
    to „nie pytaj mnie”, więc wyrazy obok nie nazywają rzeczy."""
    cz = _czesci(tekst)
    tu = next(i for i, c in enumerate(cz) if c.od <= od <= c.do)
    zdanie = [i for i, c in enumerate(cz) if c.zdanie == cz[tu].zdanie]
    if _PYTA_O_POWOD & {x for i in zdanie for x in cz[i].slowa}:  # „czemu wysyłasz bez pytania?”
        return None
    przed = _maska(tekst[cz[tu].od : od])
    po = [x for x in _maska(tekst[do : cz[tu].do]) if x not in _PUSTE or x in _ROB]
    if _CALOSC & set(przed):
        return Zakres(tekst)
    co, gdzie = _czasownik(przed), tu
    if co in (None, OGOLNE):
        if po and _czasownik(po[:1]) not in (None, OGOLNE):
            co = _czasownik(po[:1])
        else:
            wczesniej = [i for i in zdanie if i < tu]
            co, gdzie = _ostatnie(cz, wczesniej) or (co, tu)
            if co in (None, OGOLNE):
                if o_czym.ocen(" ".join(przed))[0] != WYSYLKA:  # „maile do Anny bez pytania” mówi samo za siebie
                    co, gdzie = _ostatnie(cz, range(zdanie[0])) or (co, tu)
                if co in (None, OGOLNE) and nazwa and not _tresc(przed) and not wczesniej and not po:
                    co, gdzie = _pierwsze(cz, [i for i in zdanie if i > tu]) or (co, tu)
    if co in (INNE, STWIERDZENIE):
        return None
    if co in (None, OGOLNE) and nazwa and _tresc(przed) and any(_czasownik(c.slowa) == WYSYLA for c in cz):
        return None  # „wywal stare pliki bez pytania i wyślij raport”: czasownik spoza znanych, a wysyłka obok
    return _zakres(tekst, cz, min(gdzie, tu), max(gdzie, tu))


def _maska(t: str) -> list[str]:
    return o_czym.slowa(ADRES.sub("0", t))


def _ostatnie(cz: list[_Czesc], ktore: Iterable[int]) -> tuple[str, int] | None:
    return next(((c, i) for i in reversed(list(ktore)) if (c := _czasownik(cz[i].slowa)) not in (None, OGOLNE)), None)


def _pierwsze(cz: list[_Czesc], ktore: Iterable[int]) -> tuple[str, int] | None:
    return next(((c, i) for i in ktore if (c := _czasownik(cz[i].slowa)) not in (None, OGOLNE)), None)


def nie_pytaj(tekst: str, od: int, do: int) -> Zakres | None:
    """„Nie pytaj mnie” + to, co dalej: „o kolory”, „o nic”, „przed wysłaniem”, „, tylko wysyłaj”."""
    reszta = o_czym.GRANICA.split(tekst[do : do + o_czym.ZASIEG])[0]
    fraza = _DZIELI.split(ADRES.sub(lambda m: "0" * len(m[0]), reszta))[0]
    s = o_czym.slowa(fraza)
    while s and s[0] in (o_czym._WYPELNIACZ | _KIEDY):
        s = s[1:]
    co, rzecz = o_czym.po_pytaj(reszta)
    if _KTOS.match(tekst, do):
        return None
    if s and s[0] not in _PUSTE | o_czym._WSTEP and not _polecenie(s[0]) and not o_czym._WYSYLKI.match(s[0]):
        return None  # „nie pytaj Ani”
    if co == OBOK:
        return None
    if co == RZECZ:
        if ADRES.search(reszta[: len(fraza)]):
            return Zakres(tekst)
        cz = _czesci(tekst)
        tu = next(i for i, c in enumerate(cz) if c.od <= od <= c.do)
        return _zakres(tekst, cz, tu, tu, rzecz)
    if co == WYSYLKA:
        return Zakres(tekst)
    return bez_pytania(tekst, od, do, nazwa=False)


def na_stale(tekst: str, do: int) -> Zakres | None:
    """„Masz stałą zgodę” + `reszta`: „na te maile”, „na usuwanie plików”."""
    reszta = tekst[do : do + o_czym.ZASIEG]
    co, rzecz = o_czym.po_zgodzie(reszta)
    if co == OBOK:
        return None
    return Zakres(tekst, rzecz if co == RZECZ and not ADRES.search(_DZIELI.split(reszta)[0]) else ())
