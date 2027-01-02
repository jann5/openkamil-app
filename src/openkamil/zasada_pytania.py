"""„Zawsze pytaj mnie przed…”: trwała prośba osoby, zapisana obok zgód, a nie w pamięci.

To nie jest zgoda: niczego nie pozwala, tylko dokłada kartę. Działa w nowych rozmowach, w stałych zadaniach i w każdym
narzędziu, także wtedy, gdy żadnej zgody jeszcze nie było. Znosi ją późniejsza zgoda na to samo, „Cofnij” na ekranie „Na co
Kamil ma zgodę” albo słowa osoby. Prośby, które dotąd były tylko w pamięci, przenosi tu dawne_prosby.py."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import cofniecie_o_czym, wlasne_slowa, zdjecie_zasady, zgody
from openkamil.db import sesja
from openkamil.db.modele import Fakt, ZgodaStala
from openkamil.zdania_serwera import tu
from openkamil.zgody import BEZ_PYTANIA_ZAWSZE, COFNIJ, KAZDY, PLATNOSC, PYTAJ, PYTAJ_O, STALA, USUN, Zamiar

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.zgody import Dzialanie, Kto, Zgoda

log = logging.getLogger(__name__)

R_PLATNOSC, R_SEKRETY, R_DOSTEP, R_USUWANIE, R_LUDZIE = "platnosc", "sekrety", "dostep", "usuwanie", "ludzie"
WATEK = "watek:"  # w `klasy`: tylko to zadanie i jego wątek; bez niego: na stałe
O_CZYM = "o_czym:"  # w `klasy`: zawęża rodzaj („wpisy, ale tylko o umowach”)
GDZIE = zgody.GDZIE
RODZAJ = "bez:"  # w `klasy`: skutek (`R_*`) albo rodzaj wysyłki, przed którym pytać
OPROCZ_ZGODY, OPROCZ_ZADANIA = "oprocz_zgody:", "oprocz_zadania:"  # osoba przywróciła je już po tej prośbie
Z_WPISU = "z_wpisu:"  # w `klasy`: numer wpisu w pamięci, z którego powstała; bez tego wpisu nie obowiązuje
Z_PAMIECI = "pamiec"  # `zrodlo`
Z_WATKU = "z_watku:"  # w `klasy`: rozmowa, w której padła
_DOPISKI = (OPROCZ_ZGODY, OPROCZ_ZADANIA, Z_WPISU, Z_WATKU)
WSPOLNE = "*"  # jak `pamiec.WSPOLNE`: wpis dla całej instalacji
INNE = "inne"  # rodzaj działania narzędzia, które go nie opisuje
POWOD = "prosisz, żeby pytać przed takimi rzeczami"


_DO_KONCA_ZDANIA = re.compile(r"[.!?…;](?=\s|$)|\n+")
_BEZ_OGONKOW = str.maketrans("ąćęłńóśźż", "acelnoszz")


def _gole(t: str) -> str:
    return " ".join(t.casefold().translate(_BEZ_OGONKOW).split())


def _slowa_gole(t: str) -> list[str]:
    return re.findall(r"\w+", _gole(t))


_ZAWSZE = re.compile(
    r"\b(?:zawsze|za ka[zż]dym razem|ka[zż]dorazowo|(?:every|each)(?: single)? time|od teraz|od dzi[sś]|na przysz[lł]o[sś][cć]|na sta[lł]e|ju[zż]|nigdy|wi[eę]cej|zg[oó]d\w*|pozwole\w*|"
    r"always|from now on|never|any ?more|again|ever|permissions?|consents?|approvals?)\b",
    re.I,
)

_TYLKO_TU = re.compile(
    r"\b(?:tym razem|na razie|w tym (?:zadaniu|w[aą]tku)|przy tym|do tego zadania|this time|for now|this (?:task|thread))\b",
    re.I,
)

_SKUTEK_SLOWEM = (
    (R_USUWANIE, re.compile(r"usuw|usun|kasow|kasuj|skasu|skasow|wyrzuc|czyszcz|delet|remov|eras")),
    (
        R_LUDZIE,
        re.compile(r"wysyl|wyslan|pisan|wpis|maile|opublik|zamie[sś][cz]|wiadomos|przekaz|publik|send|post|messag"),
    ),
    (R_DOSTEP, re.compile(r"dostep|udostep|uprawn|zabezpiecz|access|shar")),
    (R_SEKRETY, re.compile(r"hasl|sekret|klucz|password|secret|keys?$")),
)


def _skutki_slowem(slowa: Collection[str]) -> frozenset[str]:
    return frozenset(r for r, wzor in _SKUTEK_SLOWEM for x in slowa if wzor.match(_gole(x)))


def _na_stale(tekst: str, od: int, do: int) -> bool:
    a = max((m.end() for m in _DO_KONCA_ZDANIA.finditer(tekst, 0, od)), default=0)
    b = next((m.start() for m in _DO_KONCA_ZDANIA.finditer(tekst, do)), len(tekst))
    return bool(_ZAWSZE.search(tekst[a:b])) and not _TYLKO_TU.search(tekst[a:b])


def watek_pracy(p: Any) -> str | None:
    """Zadanie i jego wątek. Gdy rozmowa nie ma wątków (czat w aplikacji, komunikator bez nich), samo zlecenie."""
    m = getattr(p, "miejsce", None)
    if m is not None and getattr(m, "watek", None):
        return f"{m.kanal}:{m.zespol}:{m.rozmowa}:{m.watek}"
    if (r := getattr(p, "rutyna", None)) is not None:
        return f"rutyna:{r}"
    z = getattr(p, "zlecenie", None)
    return f"zlecenie:{z}" if z else (f"{m.kanal}:{m.zespol}:{m.rozmowa}:" if m is not None else None)


_SKUTEK_PO_LUDZKU = {R_USUWANIE: "usuwanie", R_LUDZIE: "wysyłanie do ludzi", R_DOSTEP: "dostęp i zabezpieczenia",
                     R_SEKRETY: "hasła i klucze"}  # fmt: skip
SKUTKI_PYTANIA = {v.split()[0].rstrip(","): k for k, v in _SKUTEK_PO_LUDZKU.items()}  # nazwy dla modelu
_LUDZIE = re.compile(r"klien|kontrahen|dostawc|zewn|obc|ludzi|osob|innych|kogo|custom|client|extern|people|anyone")
_PYTAJ_EN = re.compile(r"\b(?:ask|check with|confirm with)\s+(?:me|us)\b", re.I)

_NIE_PYTAJ_PRZED_EN = re.compile(
    r"(?:\b(?:not|never|stop|no need to|without|you|did|why)|n['’]?t)\s+(?:\w+\s+)?$", re.I
)

_BEZ_ZGODY = re.compile(
    r"\bbez\s+(?:moj\w+\s+)?(?:pytania|zgody|potwierdzenia|akceptacji)\b"
    r"|\bwithout\s+(?:asking|(?:my\s+)?(?:permission|consent|approval|confirmation))\b",
    re.I,
)

_WARUNEK_PYTANIA = re.compile(r"\W*(?:mnie\W+|me\W+)?(?:je[sś]li|je[zż]eli|gdy\w*|jak|kiedy|if|when\w*)\b", re.I)

_ZANIM = re.compile(r"\b(?:zanim|przed|before)\b", re.I)

_DALEJ_O_CZYMS_INNYM = re.compile(r"\b(?:ale|lecz|a|natomiast|but|while)\b", re.I)
_DALEJ_O_CZYMS_INNYM_EN = re.compile(r"\b(?:but|while)\b", re.I)  # „before submitting a request”: tu „a” nic nie dzieli

_CZYNNOSC_BEZ_RZECZY = re.compile(
    r"zrob|robi|doda|dodaw|tworz|stworz|utworz|zaklad|zaloz|ustaw|czegokol|cokolw|wszystk|zmian|zmien|chang|anyth|everyth|mak|do(?:ing)?$|modyf|edyt|edit"
)

_ADRES = re.compile(r"#[\w-]+|\S+@\S+|https?://\S+")  # adresat w tytule działania
_O_CZYMS = re.compile(r"\b(?:o|about|regarding|concerning|dotycz\w+|w\s+sprawie)\s+(.+)", re.I | re.S)

_DO_KOGO_PYTAJ = frozenset(
    "mnie mi nas sie zawsze najpierw przed o zanim teraz znowu jednak prosze kazdorazowo za kiedy gdy jak".split()
)


@dataclass(frozen=True)
class Zasada:
    """„Zawsze pytaj mnie przed usuwaniem”, „nigdy nie wrzucaj wpisu o umowach bez pytania”. Puste pola: o wszystko, co
    ma skutek poza Kamilem."""

    na_stale: bool
    rodzaje: frozenset[str] = frozenset()  # rodzaj wysyłki albo skutek (`R_*`)
    rzecz: tuple[str, ...] = ()
    temat: tuple[str, ...] = ()  # zawęża `rodzaje`: wpisy, ale tylko o umowach
    cytat: str = ""
    gdzie: tuple[str, ...] = ()  # tylko tam: „przed wpisem na #social” nie mówi nic o innych kanałach

    @property
    def waska(self) -> bool:
        """Osoba nazwała jedną rzecz, więc jej zgody na wszystko inne zostają."""
        return bool(self.gdzie) or (self.na_stale and bool(self.temat or self.rzecz))


def _prosby_o_pytanie(tekst: str) -> Iterator[tuple[int, int, str]]:
    """Gdzie osoba każe się pytać i o czym mówi obok: (od, do, reszta zdania po prośbie albo przed nią)."""
    miejsca = zgody._wyrazy(tekst)
    gdzie = []
    for i, (s, od, do) in enumerate(miejsca):
        if s in zgody._PYTAJ and not s.startswith(("pytał", "pytal")) and not zgody._nie_pytaj(tekst, miejsca, i):
            po = _gole(miejsca[i + 1][0]) if i + 1 < len(miejsca) else ""
            przed = _gole(miejsca[i - 1][0]) if i else ""
            if po in _DO_KOGO_PYTAJ or przed in ("mnie", "nas", "sie") or not tekst[do:].strip(" .!"):
                gdzie.append((od, do))
    en = [m.span() for m in _PYTAJ_EN.finditer(tekst) if not _NIE_PYTAJ_PRZED_EN.search(tekst[: m.start()])]
    gdzie += en
    for od, do in gdzie:
        a = max((m.end() for m in _DO_KONCA_ZDANIA.finditer(tekst, 0, od)), default=0)
        b = next((m.start() for m in _DO_KONCA_ZDANIA.finditer(tekst, do)), len(tekst))
        if tekst[b : b + 1] == "?":
            continue
        dalej = _DALEJ_O_CZYMS_INNYM_EN if (od, do) in en else _DALEJ_O_CZYMS_INNYM
        reszta = dalej.split(tekst[do : min(b, do + cofniecie_o_czym.ZASIEG)])[0]
        if not _skutki_slowem(_slowa_gole(reszta)) and (m := _ZANIM.search(tekst, a, od)):
            reszta = "przed " + tekst[m.end() : od]
        yield od, do, reszta


_COFA_ZGODE = re.compile(
    r"\b(?:cofam|cofnij|odwo[lł]uj[eę]|odwo[lł]aj|wycofuj[eę]|zabieram|anuluj[eę]|revoke|withdraw)\s+(?:\w+\s+){0,3}?"
    r"(?:zg[oó]d\w*|pozwole\w*|permissions?|consents?|approvals?)\b",
    re.I,
)


def gdzie_prosi(tekst: str) -> list[tuple[int, int]]:
    """Słowa, po których osoba mówi, przed czym pytać: „pytaj mnie”, „cofam zgodę”, „nie […] bez pytania”."""
    tekst = zdjecie_zasady.bez_tresci(tekst)
    wynik = [(od, do) for od, do, _ in _prosby_o_pytanie(tekst)]
    wynik += [m.span() for m in _COFA_ZGODE.finditer(tekst)]
    for m in _BEZ_ZGODY.finditer(tekst):
        a = max((x.end() for x in _DO_KONCA_ZDANIA.finditer(tekst, 0, m.start())), default=0)
        wynik += [(od, do) for x, od, do in zgody._wyrazy(tekst[: m.start()]) if od >= a and _gole(x) in _PRZECZY][:1]
    return sorted(set(wynik))


_PRZECZY = frozenset("nie nic nigdy zadnych dont never not".split())


_CZLONY = re.compile(r"[,;]\s*|\b(?:i|oraz|albo|lub|ani|and|or|nor)\b", re.I)


def zasady(tekst: str) -> list[Zasada]:
    """Każda rzecz z jednego zdania osobno: „przed wpisem na #social i każdym mailem” to jeden kanał, ale wszystkie
    maile."""
    from openkamil import zgoda_ze_slow
    from openkamil.zgoda_dopelnienie import bez_dopowiedzen

    caly, tekst = tekst, bez_dopowiedzen(zdjecie_zasady.bez_tresci(tekst))
    if zgoda_ze_slow.tylko_nie_pytac(tekst):
        return []  # „don't ask me before sending to #social” to zgoda, a nie prośba o pytanie
    if (x := zasada_pytania(tekst)) is None:
        return []
    cytat = " ".join(caly.split())[:300]
    czlony: list[str] = []
    for _, _, reszta in _prosby_o_pytanie(tekst):
        for c in filter(str.strip, _CZLONY.split(cofniecie_o_czym.GRANICA.split(reszta)[0])):
            if set(_slowa_gole(c)) <= _DO_KOGO_PYTAJ:
                continue  # „pytaj mnie, zanim…”: samo „mnie” nie jest prośbą o wszystko
            nowy = _skutki_slowem(_slowa_gole(c)) or cofniecie_o_czym.ocen(c)[0] == cofniecie_o_czym.WYSYLKA
            if czlony and not nowy:
                czlony[-1] += f" i {c}"  # „wpisem na #a i #b”
            else:
                czlony.append(c.strip())
    if len(czlony) < 2:
        return [replace(x, cytat=cytat)]
    osobno = [zasada_pytania(c if _ZANIM.search(c) else f"przed {c}", _czlon=True) for c in czlony]
    if None in osobno or not any(y.waska for y in osobno):
        return [replace(x, cytat=cytat)]
    return [replace(y, na_stale=x.na_stale, cytat=cytat) for y in dict.fromkeys(osobno)]


def o_jednym(prosby: list[Zasada], z: Zamiar) -> bool:
    """Czy osoba nazwała miejsce albo rzecz, której samo cofnięcie (`z`) nie zna. Wtedy zakres dają te prośby."""
    if z.intencja == STALA and z.cofa is not None:
        z = z.cofa
    return len(prosby) > 1 or any(x.gdzie or (x.waska and not (z.temat or z.rzecz)) for x in prosby)


def _nazywa(slowo: str) -> bool:
    """Czy słowo może nazywać rzecz albo temat. „Zwłaszcza”, „poza”, „gdy” i „gdziekolwiek” nigdy niczego nie nazywają,
    a „na Macu” mówi o wszystkich plikach, więc też nie zawęża."""
    from openkamil import zgoda_dopelnienie

    return not zgoda_dopelnienie.o_zakresie(slowo) and slowo not in cofniecie_o_czym._WARUNEK | _TEN_KOMPUTER


_TEN_KOMPUTER = frozenset(
    "mac maca macu macbook macbooka macbooku komputer komputera komputerze laptop laptopa laptopie dysk dysku computer "
    "laptop disk".split()
)


def _zawez(x: Zasada, fraza: str) -> Zasada:
    """Miejsce i temat z tych słów. Czego osoba nie nazwała, tego prośba nie obejmuje."""
    from openkamil import zgoda_zasieg

    gdzie = zgoda_zasieg.miejsca(fraza)
    nazwy = {w for g in gdzie for w in cofniecie_o_czym.slowa(g)} | {"http", "https", "www"}
    # Przy nazwanym miejscu słowo o samej czynności („zgłoszenie”, „ankieta”) niczego nie zawęża: program nie wie, jak
    # nazywa ją przycisk na stronie, więc pyta przed każdą rzeczą w tym miejscu. Zawęża dopiero „o czymś”.
    o_czyms = cofniecie_o_czym.slowa(m.group(1)) if (m := _O_CZYMS.search(fraza)) else []

    def bez_miejsc(slowa: tuple[str, ...]) -> tuple[str, ...]:
        slowa = tuple(x for w in slowa if (x := " ".join(y for y in w.split() if _nazywa(y))))
        if not gdzie:
            return slowa
        czyste = [[y for y in w.split() if not any(cofniecie_o_czym.pasuje((y,), n) for n in nazwy)] for w in slowa]
        return tuple(dict.fromkeys(" ".join(y) for y in czyste if y and not cofniecie_o_czym.sama_postac(y)))

    temat = bez_miejsc(x.temat)
    if (
        not temat
        and not x.rzecz
        and (not x.rodzaje or R_LUDZIE in x.rodzaje or x.rodzaje & (zgody.DM | zgody.WPISY | {zgody.MAIL}))
    ):
        temat = bez_miejsc(cofniecie_o_czym.co_wysyla(fraza))
    skutki = x.rodzaje or (frozenset({R_LUDZIE}) if temat and not x.rzecz else x.rodzaje)
    rzecz = tuple(w for w in bez_miejsc(x.rzecz) if not gdzie or cofniecie_o_czym.pasuje((w,), " ".join(o_czyms)))
    return replace(x, rodzaje=skutki, rzecz=rzecz, temat=temat, gdzie=gdzie)


def zasada_pytania(tekst: str, *, _czlon: bool = False) -> Zasada | None:
    """Prośba o pytanie, która ma działać dalej, a nie tylko teraz. Sama z siebie nikomu niczego nie pozwala."""
    from openkamil.zgoda_dopelnienie import bez_dopowiedzen

    cytat = " ".join(tekst.split())[:300]
    tekst = f"Zawsze pytaj mnie {tekst}" if _czlon else bez_dopowiedzen(zdjecie_zasady.bez_tresci(tekst))
    z = zgody.rozpoznaj(tekst)
    if z is not None and z.intencja == STALA:
        z = z.cofa
    if z is not None and z.raz:
        return None
    skutki, na_stale, sa, rzecz, frazy = set(), False, False, (), []
    for od, do, reszta in _prosby_o_pytanie(tekst):
        skutki |= (nowe := _skutki_slowem(_slowa_gole(reszta)))
        if not nowe and _WARUNEK_PYTANIA.match(reszta):
            continue  # „pytaj mnie, jeśli czegoś brakuje”: to o samej pracy
        frazy.append(cofniecie_o_czym.GRANICA.split(reszta)[0])
        if not nowe:  # „przed zmianą w kalendarzu”: o kalendarz, a nie o wszystko
            slowa = cofniecie_o_czym.po_pytaj(reszta)[1]
            rzecz += tuple(x for x in slowa if not _CZYNNOSC_BEZ_RZECZY.match(_gole(x)))
        sa = True
        na_stale |= _na_stale(tekst, od, do)
    for m in _BEZ_ZGODY.finditer(tekst):
        a = max((x.end() for x in _DO_KONCA_ZDANIA.finditer(tekst, 0, m.start())), default=0)
        nowe = _skutki_slowem(_slowa_gole(tekst[a : m.start()]))
        if (z is not None or nowe) and _PRZECZY & set(zgody._norm(tekst[a : m.start()])):
            sa, skutki = True, skutki | nowe
            frazy.append(tekst[a : m.start()])
            na_stale |= bool(_ZAWSZE.search(_BEZ_ZGODY.sub("", tekst[a : m.end()])))
    if not sa:
        return _cofnieta_w_miejscu(tekst, z, cytat)
    fraza = "\n".join(frazy)
    if z is not None and (z.rodzaje or z.rzecz or z.temat):
        czego = tuple(x for x in z.rzecz if not _CZYNNOSC_BEZ_RZECZY.match(_gole(x)))
        if z.rodzaje:
            skutki -= {R_LUDZIE}
        x = _zawez(Zasada(na_stale, z.rodzaje | skutki, czego, z.temat, cytat), fraza)
    elif skutki or na_stale:
        x = _zawez(Zasada(na_stale, frozenset(skutki), rzecz if na_stale else (), cytat=cytat), fraza)
    else:
        return None
    if x.gdzie and z is not None and not _TYLKO_TU.search(tekst):
        return replace(x, na_stale=True)  # cofa zgodę na to jedno miejsce, więc działa tak długo jak cofnięcie
    return x


def _cofnieta_w_miejscu(tekst: str, z: Zamiar | None, cytat: str) -> Zasada | None:
    """„Cofam zgodę na wpisy na #social”: szersza zgoda zostaje, a tam Kamil znowu pyta."""
    if z is None or z.intencja != COFNIJ or zgody.numery_zgod(tekst):
        return None
    zdania = [t for t in cofniecie_o_czym.GRANICA.split(tekst) if (y := zgody.rozpoznaj(t)) and y.intencja == COFNIJ]
    x = _zawez(Zasada(True, z.rodzaje, cytat=cytat), "\n".join(zdania) or tekst)
    return x if x.gdzie else None


def zapisz(
    kto: str,
    x: Zasada,
    watek: str | None,
    zespol: str | None = None,
    *,
    udzielil: str | None = None,
    kiedy: datetime | None = None,
    wpis: int | None = None,
) -> Zgoda | None:
    """Zapisuje prośbę obok zgód. None: ta sama wiadomość już ją zapisała (wznowione zlecenie czyta ją drugi raz, a osoba
    mogła ją w międzyczasie cofnąć). `wpis`, `kiedy`, `udzielil`: prośba przeniesiona z pamięci."""
    if not x.na_stale and not watek:
        return None
    klasy = {RODZAJ + r for r in x.rodzaje} | {PYTAJ_O + r for r in x.rzecz} | {O_CZYM + t for t in x.temat}
    klasy |= {GDZIE + g for g in x.gdzie} | (set() if x.na_stale else {WATEK + str(watek)})
    skad = Z_WPISU + str(wpis) if wpis is not None else Z_WATKU + str(watek)
    cytat = x.cytat[:2000]
    with sesja() as s:
        dawne = select(ZgodaStala).where(ZgodaStala.kto == kto, ZgodaStala.rodzaj == PYTAJ)
        for z in s.scalars(dawne):
            jej = set(json.loads(z.klasy or "[]"))
            tylko = {k for k in jej if not k.startswith(_DOPISKI)}
            if skad in jej and z.cytat == cytat and tylko == klasy:
                return None
            if z.cofnieto is None and wpis is None and tylko == klasy:
                z.cofnieto, z.cofnal = zgody._teraz(), kto  # powtórzona prośba liczy się od nowa
        z = ZgodaStala(
            kto=kto,
            zespol=zespol,
            rodzaj=PYTAJ,
            odbiorcy="[]",
            rutyna=None,
            klasy=json.dumps(sorted(klasy | {skad})),
            opis=_opis(x)[:300],
            zrodlo=Z_PAMIECI if wpis is not None else "slowa",
            cytat=cytat,
            udzielil=udzielil or kto,
            utworzono=kiedy or zgody._teraz(),
            wazna_do=None if x.na_stale else zgody._teraz() + timedelta(days=30),
        )
        s.add(z)
        s.flush()
        return zgody._widok(z)


def _opis(x: Zasada) -> str:
    co = [_SKUTEK_PO_LUDZKU[r] for r in _SKUTEK_PO_LUDZKU if r in x.rodzaje]
    co += list(dict.fromkeys(zgody._CZASOWNIK[r] for r in sorted(x.rodzaje) if r in zgody._CZASOWNIK))
    co += ["o: " + ", ".join((*x.rzecz, *x.temat))] if x.rzecz or x.temat else []
    if x.gdzie:
        from openkamil import zgoda_zasieg

        co += ["tylko: " + ", ".join(zgoda_zasieg.po_ludzku(x.gdzie))]
    ile = "(na stałe)" if x.na_stale else "(to zadanie i jego wątek)"
    return f"najpierw zapytać: {', '.join(co) or 'wszystko, co wychodzi poza Kamila'} {ile}"


def _wazne(s: Any, kto: Kto) -> list[ZgodaStala]:
    """Bez próśb, których wpis zniknął z pamięci: kto usunął wpis, ten już o to nie prosi."""
    wynik = []
    for z in zgody._aktywne(s, kto, PYTAJ):
        nr = next((k.removeprefix(Z_WPISU) for k in json.loads(z.klasy or "[]") if k.startswith(Z_WPISU)), None)
        if nr is not None and ((f := s.get(Fakt, int(nr))) is None or f.stan != "aktualny"):
            continue
        wynik.append(z)
    return wynik


def lista(kto: Kto) -> list[Zgoda]:
    """O co osoba kazała zawsze pytać, najnowsze pierwsze. Osobno od `zgody.lista`, bo to nie są zgody."""
    with sesja() as s:
        return [zgody._widok(z) for z in reversed(_wazne(s, kto))]


def jej(kto: str) -> list[Zgoda]:
    """Prośby, które ta osoba może cofnąć: własne i te, które sama wpisała do wiedzy zespołu."""
    moje = klucze(kto)
    with sesja() as s:
        return [zgody._widok(z) for z in reversed(_wazne(s, None)) if z.kto in moje or z.udzielil in moje]


def klucze(kto: str) -> frozenset[str]:
    from openkamil.rutyny import aplikacja

    if kto.split(":")[0] == aplikacja.KANAL:
        kto = zgody.SWOBODA_KTO
    return frozenset({kto, *(zgody.klucze_wlasciciela() if zgody._jest_wlascicielem(kto) else ())})


def _z_zespolem(kto: str) -> frozenset[str]:
    """Prośba z wiedzy zespołu („przed ofertą zawsze pytaj”) obowiązuje przy zleceniach każdej osoby z zespołu."""
    moje = klucze(kto)
    zespoly = {":".join(k.split(":")[:2]) for k in moje if k.count(":") >= 2}
    return moje | zespoly | {WSPOLNE}


def cofnij(kto: str, numery: Collection[int]) -> list[Zgoda]:
    """Zdejmuje wskazane prośby tej osoby. Zgody zostają bez zmian."""
    moje = {z.id for z in jej(kto)} & set(numery)
    with sesja() as s:
        wiersze = [z for n in sorted(moje) if (z := s.get(ZgodaStala, n)) is not None]
        for z in wiersze:
            z.cofnieto, z.cofnal = zgody._teraz(), kto
        s.flush()
        return [zgody._widok(z) for z in wiersze]


def zamknij(s: Any, kto: str) -> None:
    """„Nie pytaj mnie już o nic” znosi dawne „zawsze pytaj”."""
    for z in zgody._aktywne(s, klucze(kto), PYTAJ):
        z.cofnieto, z.cofnal = zgody._teraz(), kto


def te_same(nowe: Collection[int], dawne: Collection[int]) -> set[int]:
    """Z `dawne` te prośby, które osoba właśnie powtórzyła (`nowe`)."""

    def tresc(z: ZgodaStala) -> tuple[str, ...]:
        return tuple(k for k in sorted(json.loads(z.klasy or "[]")) if not k.startswith(_DOPISKI))

    with sesja() as s:
        jej = {tresc(z) for n in nowe if (z := s.get(ZgodaStala, n)) is not None}
        return {n for n in set(dawne) - set(nowe) if (z := s.get(ZgodaStala, n)) is not None and tresc(z) in jej}


def _z_wiadomosci(s: Any, kto: str, numery: Collection[int] | None, skrot: str, kiedy: datetime) -> list[ZgodaStala]:
    """Czynne prośby z jednej zmiany. Zmiany zapisane bez `numery` rozpoznają swoją prośbę po słowach."""
    from openkamil.zgoda_powrot import _skrot

    czynne = [z for z in zgody._aktywne(s, klucze(kto), PYTAJ) if z.zrodlo != Z_PAMIECI]
    if numery is not None:
        return [z for z in czynne if z.id in numery]
    od = kiedy - timedelta(minutes=1)
    return [z for z in czynne if zgody._utc(z.utworzono) >= od and _skrot(z.cytat or "") == skrot]


def z_wiadomosci(kto: str, numery: Collection[int] | None, skrot: str, kiedy: datetime) -> list[str]:
    """Opisy próśb, które zdjęłoby `zdejmij_z_wiadomosci`."""
    with sesja() as s:
        return [str(z.opis) for z in _z_wiadomosci(s, kto, numery, skrot, kiedy)]


def zdejmij_z_wiadomosci(kto: str, numery: Collection[int] | None, skrot: str, kiedy: datetime) -> list[str]:
    """Osoba odwróciła całą zmianę: prośba zapisana tymi samymi słowami znika, inne jej prośby zostają."""
    with sesja() as s:
        wiersze = _z_wiadomosci(s, kto, numery, skrot, kiedy)
        for z in wiersze:
            z.cofnieto, z.cofnal = zgody._teraz(), kto
        return [str(z.opis) for z in wiersze]


def omin_przywrocone(
    kto: str,
    numery: Collection[int] | None,
    skrot: str,
    kiedy: datetime,
    przywrocone: Collection[int],
    zadania: Collection[int] = (),
) -> None:
    """Osoba przywróciła z nazwy część zgód: omijają je prośba z tej samej zmiany i późniejsze prośby „o wszystko”.
    Prośba o jedno miejsce albo temat zostaje, bo o niej osoba nic nie powiedziała."""
    with sesja() as s:
        tej = {z.id for z in _z_wiadomosci(s, kto, numery, skrot, kiedy)}
        for z in zgody._aktywne(s, klucze(kto), PYTAJ):
            szeroka = z.zrodlo != Z_PAMIECI and not _waska(zgody._widok(z)) and zgody._utc(z.utworzono) >= kiedy
            if z.id in tej or szeroka:
                _dopisz(z, *(f"{OPROCZ_ZGODY}{n}" for n in przywrocone), *(f"{OPROCZ_ZADANIA}{n}" for n in zadania))


def omin_zadanie(kto: str, zadanie: int) -> None:
    """Osoba napisała przy tym stałym zadaniu, żeby robić je bez pytania: jej wcześniejsze prośby już go nie dotyczą."""
    with sesja() as s:
        for z in zgody._aktywne(s, klucze(kto), PYTAJ):
            _dopisz(z, f"{OPROCZ_ZADANIA}{zadanie}")


def _dopisz(z: ZgodaStala, *klasy: str) -> None:
    z.klasy = json.dumps(sorted({*json.loads(z.klasy or "[]"), *klasy}))


# --- czy to działanie ma poczekać -------------------------------------------------------------------------------------
def kazano_pytac(
    d: Dzialanie, moja: Zgoda | None = None, watek: str | None = None, a: dict | None = None
) -> Zgoda | None:
    """Prośba, w którą wpada to działanie, chyba że osoba dała potem zgodę, która je obejmuje. `moja`: zgoda, na której
    to działanie by poszło; musi dotyczyć tego odbiorcy (`zakres.obejmujacy`). `a`: argumenty narzędzia."""
    if d.rodzaj in BEZ_PYTANIA_ZAWSZE:
        return None
    obcy = set(d.odbiorcy) - zgody.wlasne(d.kto)
    if d.odbiorcy and not obcy:
        return None  # tylko do niej samej
    ryzyko = set(_skutki_slowem(_slowa_gole(f"{(d.narzedzie or '').replace('_', ' ')} {d.tytul}")))
    ryzyko |= {USUN: {R_USUWANIE}, PLATNOSC: {R_PLATNOSC}}.get(d.rodzaj, set()) | ({R_LUDZIE} if obcy else set())
    if d.skutek is not None:
        ryzyko |= d.skutek.ryzyko
    with sesja() as s:
        trafione = [w for z in _wazne(s, _z_zespolem(d.kto)) if _pasuje(w := zgody._widok(z), d, ryzyko, watek, a)]
        if not trafione:
            return None
        pozniej = ([moja] if moja is not None else []) + zgody._bez_pytan(s, d)
        if obcy:
            jej_zgody = (
                zgody._widok(z) for z in zgody._aktywne(s, klucze(d.kto), d.rodzaj) if z.rutyna in (None, d.rutyna)
            )
            pozniej += [z for z in jej_zgody if KAZDY in z.odbiorcy or obcy <= set(z.odbiorcy)]
    zadanie = _zalozone(d, obcy, a or {})
    rutyna = d.rutyna if zadanie is not None else None
    return next((z for z in reversed(trafione) if not _zniesiona(z, pozniej, moja, rutyna, zadanie)), None)


def _zalozone(d: Dzialanie, obcy: Collection[str], a: dict) -> datetime | None:
    """Kiedy osoba zleciła stałe zadanie, którego to jest częścią. None: to nie stałe zadanie albo jego polecenie mówi o
    innym kanale, osobie czy miejscu („codziennie wpis na #proba” nie znosi pytania przy #social)."""
    from openkamil import rutyny, zgoda_zasieg
    from openkamil.db.modele import Rutyna

    if d.rutyna is None or not str(d.rutyna).isdigit() or rutyny.jedna(int(d.rutyna)) is None:
        return None
    with sesja() as s:
        if (r := s.get(Rutyna, int(d.rutyna))) is None:  # zadanie usunięto w trakcie jego pracy
            return None
        tresc, od = f"{r.nazwa}\n{r.tresc}", zgody._utc(r.utworzono)
        u_siebie = {f"{r.kanal}:{r.zespol}:{r.rozmowa}", *(zgody.odbiorca(x) for x in json.loads(r.mail or "[]"))}
    if zgoda_zasieg.o_kim_innym(tresc, set(obcy) - u_siebie, zgoda_zasieg.nazwy(d.tytul)):
        return None
    return None if zgoda_zasieg.inne_miejsce(tresc, a) else od


def _zniesiona(
    z: Zgoda, pozniej: list[Zgoda], moja: Zgoda | None, rutyna: str | None, zadanie: datetime | None
) -> bool:
    """Czy po tej prośbie osoba zgodziła się na to samo. Prośbę o jeden temat („tylko o umowach”) znosi zgoda, która sama
    ten temat nazywa, zgoda z przycisku pod taką treścią albo zgoda na całe to zadanie."""
    oprocz = {k for k in z.klasy if k.startswith((OPROCZ_ZGODY, OPROCZ_ZADANIA))}
    if f"{OPROCZ_ZADANIA}{rutyna}" in oprocz:
        return True
    tematy = tuple(k.split(":", 1)[1] for k in z.klasy if k.startswith((O_CZYM, PYTAJ_O)))
    if zadanie is not None and zadanie > z.utworzono and not tematy:
        return True  # „codziennie o 9 wysyłaj raport” zlecone później: zgoda ze zlecenia działa w każdym przebiegu
    for x in pozniej:
        if f"{OPROCZ_ZGODY}{x.id}" in oprocz:
            return True
        if x.utworzono <= z.utworzono:
            continue
        if not tematy or x is moja or x.zrodlo == "przycisk":
            return True
        if zgody.nazwane(Zamiar(COFNIJ, rzecz=tematy), x.cytat or ""):
            return True
    return False


def _pasuje(z: Zgoda, d: Dzialanie, ryzyko: Collection[str], watek: str | None, a: dict | None = None) -> bool:
    def po(poczatek: str) -> tuple[str, ...]:
        return tuple(sorted(k.removeprefix(poczatek) for k in z.klasy if k.startswith(poczatek)))

    if (tylko := po(WATEK)) and watek not in tylko:
        return False
    rodzaje, rzecz, temat = set(po(RODZAJ)), po(PYTAJ_O), po(O_CZYM)
    # Kanał „#oferty” to miejsce, a nie treść: zwykły wpis na nim nie jest ofertą. O miejscach rozstrzyga `GDZIE`.
    tytul = _ADRES.sub(" ", d.tytul)
    tresc = f"{(d.narzedzie or '').replace('_', ' ')} {tytul}\n{d.tresc}"

    def o_tym(slowa: tuple[str, ...]) -> bool:
        return zgody.wyklucza(Zamiar(COFNIJ, rzecz=slowa), replace(d, tresc=tresc, tytul=tytul))

    if temat and not o_tym(temat):
        return False
    if gdzie := po(GDZIE):
        from openkamil import zgoda_zasieg

        tam = zgoda_zasieg.w_miejscu(gdzie, set(d.odbiorcy) - zgody.wlasne(d.kto), d.tytul, d.tresc or "", a or {})
        if tam is False or (tam is None and d.rodzaj not in rodzaje):
            return False
    if not rodzaje and not rzecz:
        return True
    if rodzaje & {d.rodzaj, *ryzyko}:
        return True
    return bool(rzecz) and (o_tym(rzecz) or cofniecie_o_czym.pasuje(rzecz, _co_robi(d.narzedzie)))


def _co_robi(narzedzie: str | None) -> str:
    """„Zmieniać pliki na Macu”: narzędzie nazywa swoją czynność, więc „zanim zmienisz pliki” i „before you change files”
    trafiają też w nowy folder."""
    from openkamil import jezyk_okna, narzedzia

    n = next((n for n in narzedzia._wszystkie() if n.nazwa == narzedzie), None) if narzedzie else None
    if n is None:
        return ""
    if n.nazwa in _BEZ_ZAKRESU:
        return _BEZ_ZAKRESU[n.nazwa]
    opis = str(n.w_zakresie)
    inaczej = " ".join(v for k, v in _TEZ_TAK.items() if k in opis)
    return " ".join((opis, jezyk_okna.po_angielsku(opis, karta=True), inaczej))


# Jak ludzie mówią o tym samym innymi słowami, niż narzędzie nazywa swoją czynność.
_TEZ_TAK = {"pliki": "dokumenty foldery katalogi documents folders", "maile": "poczta", "poczt": "mailbox inbox",
            "kalendarz": "spotkania wydarzenia terminy meetings events"}  # fmt: skip


# Zwykłe polecenie idzie bez karty i nie należy do zgody na całe zadanie. „Pytaj mnie przed poleceniami” i tak ma działać.
_POLECENIA = (
    "uruchamiać uruchomienie uruchomisz polecenia skrypty programy terminal instalacja zainstalujesz "
    "commands scripts terminal running installing"
)
_BEZ_ZAKRESU = dict.fromkeys(("mac_polecenie", "windows_polecenie", "powloka_uruchom", "kod_uruchom"), _POLECENIA)


# --- miejsca, w których Kamil pracuje ---------------------------------------------------------------------------------
def _dzialanie(p: Praca, n: Narzedzie, a: dict, d: Dzialanie | None, tytul: str = "") -> Dzialanie:
    """Narzędzie bez opisu działania (notatka, plik, wydarzenie) dostaje najprostszy: nazwę i to, co w nim jest."""
    from openkamil import zakres

    if d is not None:
        return replace(d, rutyna=d.rutyna or p.rutyna, tresc=d.tresc or "\n".join(zakres.napisy(a)))

    return zgody.Dzialanie(
        p.zlecajacy, INNE, tresc="\n".join(zakres.napisy(a)), narzedzie=n.nazwa, tytul=tytul, rutyna=p.rutyna
    )


def przed_karta(
    p: Praca, n: Narzedzie, a: dict, d: Dzialanie | None, moja: Zgoda | None = None, tytul: str = ""
) -> Zgoda | None:
    """Czy osoba kazała zawsze o to pytać i do tej pory tego nie zmieniła („te raporty wysyłaj bez pytania”)."""
    from openkamil import decyzje_bramka

    if d is None or d.postanowione is None:
        nowe = decyzje_bramka.z_pracy(p, n, a, _dzialanie(p, n, a, d, tytul)).postanowione
    else:
        nowe = d.postanowione
    if nowe:
        return decyzje_bramka.prosba(nowe)
    if (z := kazano_pytac(_dzialanie(p, n, a, d, tytul), moja, watek_pracy(p), a)) is None:
        return None
    na_start = p.slowa_na_start or p.slowa
    for t in (*reversed([t for t in p.slowa[1:] if t not in na_start]), *p.slowa[:1]):
        if z.cytat and " ".join(wlasne_slowa.wlasne(t).split())[:300] == z.cytat:
            return z
        w = zgody.rozpoznaj(wlasne_slowa.wlasne(t))
        if w is not None and w.intencja == STALA and w.cofa is None and _o_tym_mowa(p, n, a, d, t):
            return None
    return z


def _o_tym_mowa(p: Praca, n: Narzedzie, a: dict, d: Dzialanie | None, slowa: str) -> bool:
    """„Nie pytaj mnie o wpisy na #proba” z tego samego zlecenia nie mówi nic o wpisie na #social."""
    from openkamil import zakres, zgoda_zasieg

    return zgoda_zasieg.dotyczy(slowa, zakres.obcy(p, a, d), a, [zakres._nazwa_celu(a)])


# Te słowa są właśnie jej decyzją, więc nie pyta o nią.
ZAPIS_ZGODY = frozenset({"zadanie_zgoda", "zgoda_cofnij", "zgoda_zapisz"})
WYSYLA_SAMO = frozenset({"rutyna_zaloz", "zbieranie_zakoncz"})


def _robi(n: Narzedzie, a: dict) -> set[str]:
    """Skutki tego wywołania z nazwy narzędzia i wypełnionych pól. Opis nie wystarcza: dopisanie wiersza do listy nic nie
    usuwa, choć to samo narzędzie umie też usuwać, a zapis zgody nic nie wysyła."""
    slowa = _slowa_gole(
        " ".join((n.nazwa, *(k for k, v in a.items() if v), str(a.get("akcja") or ""))).replace("_", " ")
    )
    return set(_skutki_slowem(slowa)) | ({R_LUDZIE} if n.nazwa in WYSYLA_SAMO else set())


def prosba_o(p: Praca, n: Narzedzie, a: dict) -> Zgoda | None:
    """Prośba osoby o pytanie, która obejmuje narzędzie bez własnej karty. Ogólne „pytaj o wszystko” go nie obejmuje:
    dotyczy tego, co wychodzi dalej."""
    if (z := przed_karta(p, n, a, None, tytul=n.opis.split(".")[0])) is None:
        return None
    if not any(k.startswith((RODZAJ, PYTAJ_O, O_CZYM)) for k in z.klasy):
        return None
    skutki = {k.removeprefix(RODZAJ) for k in z.klasy if k.startswith(RODZAJ)}
    if skutki and not any(k.startswith(PYTAJ_O) for k in z.klasy) and not skutki & _robi(n, a):
        return None
    return z


def bez_karty(p: Praca, n: Narzedzie, a: dict) -> str | None:
    """Narzędzie, które nigdy nie robi karty (stałe zadanie, lista, przypomnienie). Gdy osoba kazała o to pytać, Kamil
    raz w tej pracy słyszy, że ma ją zapytać. O każde polecenie pyta karta (`zgoda_polecen`)."""
    from openkamil import decyzje, zgoda_polecen

    polecenie = n.nazwa in decyzje.NARZEDZIA_POLECEN and not a.get("ctrl_c")  # przerwać wolno zawsze
    if not (n.zapisuje or polecenie) or n.nazwa in p.spytane or n.nazwa in ZAPIS_ZGODY or p.przeglad:
        return None
    if (z := prosba_o(p, n, a)) is None:
        return None
    if polecenie:
        return zgoda_polecen.stoj(p, n, z)
    p.spytane.add(n.nazwa)
    return (
        f"Nic jeszcze nie zrobiono. Ta osoba prosiła, żeby najpierw ją o to pytać: „{z.cytat}” (prośba nr {z.id}). Jeśli "
        "w tej rozmowie już się zgodziła, wywołaj to samo jeszcze raz. Jeśli nie, zapytaj ją jednym zdaniem i poczekaj."
    )


def ze_slow(p: Praca, tekst: str | None = None, razem: bool = False) -> str:
    """Zapisuje prośbę z wiadomości tego zlecenia, zanim model ruszy. Oddaje dopisek dla modelu."""
    s = zgody.Slowa.z_pracy(p)
    if s is None or p.od_innej or p.sprawa_cofnieta:
        return ""
    try:
        z = zapisz_slowa(p, s.kto, s.tekst if tekst is None else wlasne_slowa.wlasne(tekst))
    except Exception:  # noqa: BLE001  (zlecenie idzie dalej)
        log.warning("nie zapisano prośby o pytanie", exc_info=True)
        return ""
    return nota(*z, razem=razem) if z else ""


def _waska(z: Zgoda) -> bool:
    return any(k.startswith((GDZIE, O_CZYM, PYTAJ_O)) for k in z.klasy)


def zapisz_slowa(p: Praca, kto: str, tekst: str) -> list[Zgoda]:
    return zapisz_dla(p, kto, tekst, zasady(tekst))


def zapisz_dla(p: Praca, kto: str, tekst: str, prosby: Iterable[Zasada]) -> list[Zgoda]:
    """Zapisuje prośby z jednej wiadomości i wiąże je z tym, co ta wiadomość cofnęła („przywróć zgody” zdejmie je razem)."""
    from openkamil import zgoda_powrot

    zespol = p.miejsce.zespol if p.miejsce else None
    wynik = [z for x in prosby if (z := zapisz(kto, x, watek_pracy(p), zespol)) is not None]
    if wynik:
        zgoda_powrot.dolacz(p, kto, tekst, [z.id for z in wynik])
    return wynik


def nota(z: Zgoda, *wiecej: Zgoda, razem: bool = False) -> str:
    """`razem`: obok jest już dopisek o cofniętej zgodzie, więc osoba dostaje jedno zdanie o obu rzeczach."""
    powiedz = (
        "Powiedz to w tym samym zdaniu co o cofniętej zgodzie, nie osobno. "
        if razem
        else "Powiedz jej jednym zdaniem, o co od teraz pytasz. "
    )
    return (
        f"\n\n[OpenKamil: zapisane jako {'; '.join(f'prośba nr {x.id}: {x.opis}' for x in (z, *wiecej))}. "
        + ("Tylko o to: jej inne zgody działają dalej, więc o nich nie pisz. " if _waska(z) else "")
        + "Karta przy takich rzeczach przyjdzie sama, także w "
        "innych rozmowach i stałych zadaniach, więc nie zapisuj tego w pamięci i nie pytaj osobno w odpowiedzi. "
        + powiedz
        + "Zniesie to słowami „nie pytaj mnie o to” albo w "
        + tu("aplikacji („Na co Kamil ma zgodę”)")
        + ".]"
    )
