"""Której sprawy dotyczy „nie, zawsze pytaj”.

Osoba odmawia przy jednej rzeczy, a ma zgody na kilka. Cofnąć wolno tylko zgodę tej sprawy, więc program najpierw ustala,
o czym mowa: z pytania, na które osoba odpowiedziała, z zadania, które się właśnie wykonuje, z karty pod ostatnią
odpowiedzią i z wątku. Gdy tego nie widać, przestają działać wszystkie, które mogły być na myśli, a Kamil mówi które i
pyta, co przywrócić (`zgoda_przywrocenie`). „Pytaj mnie o wszystko” dalej znaczy wszystko."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil import cofniecie_o_czym as o_czym
from openkamil import zasada_pytania, zgoda_nie_pytaj, zgoda_o_czym, zgoda_przywrocenie, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala, ZlecenieWKolejce

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

# --- jak szeroko mówi osoba -------------------------------------------------------------------------------------------
_ZA_KAZDYM = re.compile(r"\b(?:za\s+)?każdym\s+razem\b|\b(?:every|each)\s+time\b|\bkażdorazowo\b", re.I)
_WSZYSTKIE_TE = re.compile(  # „wszystkie te wpisy”: tylko te
    r"\bwszystk\w*\s+(?:te|tych|tym|tymi)\b|\b(?:te|tych)\s+wszystk\w*|\ball\s+(?:of\s+)?(?:these|those|this|that)\b",
    re.I,
)
_WSZYSTKO = re.compile(
    r"\b(?:wszystk\w*|wszelk\w*|nic|niczego|niczym|niczemu|nikomu|nigdzie|cokolwiek|czegokolwiek|czymkolwiek|"
    r"gdziekolwiek|komukolwiek|jakiegokolwiek|jakiejkolwiek|każdą\s+rzecz\w*|everything|anything|nothing|anyone|"
    r"anybody|nobody|anywhere|all)\b",
    re.I,
)
_KAZDY = re.compile(r"\b(?:każd\w*|żadn\w*|every|each|any|no\s+(?=\w+s\b))", re.I)
_ODMOWA = re.compile(r"\W*(?:nie|no|nope|nah)\s*(?:[,.;:!–—]|-\s|\n|$)", re.I)
_TO = re.compile(  # „o to”, „przed tym”, „ten wpis”, „about this”
    r"\b(?:o|na|przed|przy|w)\s+(?:to|tym|tą|tę|te|ten|tej|tych|tego|nim|nie|nich|niej|nią|ta)\b|\b(?:tego|ten|tę|tych|te|tej)\s+\w+|"
    r"\b(?:about|before|for|on)\s+(?:it|this|that|these|those|them)\b|\b(?:this|these|those)\s+\w+",
    re.I,
)
_TA_ZGODA = re.compile(  # „cofam zgodę”: jedną, choć nie mówi którą
    r"\b(?:cof|odwoł|odwol|wycof|zabier|anuluj|revok|withdraw|cancel|take\s+back)\w*\b.*"
    r"\b(?:zgodę|zgode|pozwolenie|consent|permission|approval)\b",
    re.I | re.S,
)


def _zdania(tekst: str) -> list[str]:
    """Zdania, które cofają zgodę. Reszta wiadomości („dziś zrób wszystkie faktury”) nic o zgodach nie mówi."""
    cofa = []
    for x in o_czym.GRANICA.split(tekst):
        z = zgody.rozpoznaj(x) if x.strip() else None
        if z is not None and (z.intencja == zgody.COFNIJ or z.cofa is not None):
            cofa.append(x)
    return cofa or [tekst]


def _o_wszystkim(tekst: str) -> bool:
    return bool(_WSZYSTKO.search(_WSZYSTKIE_TE.sub(" ", _ZA_KAZDYM.sub(" ", tekst))))


def _o_kazdym(tekst: str) -> bool:
    return bool(_KAZDY.search(_ZA_KAZDYM.sub(" ", tekst)))


# --- sprawy osoby -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Sprawa:
    """Jedno stałe zadanie z jego zgodami albo jedna zgoda spoza zadań."""

    zgody: frozenset[int]
    zadanie: int | None = None
    nazwa: str = ""
    tekst: str = ""  # słowa, po których widać, że mowa o tej sprawie
    kiedy: str = ""
    cytaty: tuple[str, ...] = ()
    szeroka: bool = False  # zgoda na każdy temat w tym miejscu: obejmuje też inne sprawy


@dataclass(frozen=True)
class Wskazanie:
    """Co cofnąć. Bez sprawy: z `nowe` nic, a bez niego wszystko, bo nie widać, o którą chodzi."""

    sprawa: Sprawa | None = None
    nowe: tuple[str, ...] = ()  # rzecz, na którą zgody jeszcze nie było („kwiaty”)
    wszystkie: tuple[Sprawa, ...] = field(default=(), compare=False)


def _zwykly(t: str | None) -> str:
    return " ".join(o_czym.slowa(t or ""))


def sprawy(kto: str) -> tuple[Sprawa, ...]:
    """Wszystko, co Kamil robi dla tej osoby bez pytania: zgody i stałe zadania, które wysyłają na słowa z zakładania."""
    from openkamil import rutyny, zakres_wpis

    with sesja() as s:
        wiersze = list(zgody._aktywne(s, kto))
        opisy = {x.id: zgody._widok(x).opis for x in wiersze}
        szerokie = {x.id for x in wiersze if not zgody._o_czym_innym(s, x)}
        zadania = {r["id"]: r for r in rutyny.lista(kto)}
        slowa = {nr: rutyny.slowa(s, nr) for nr in zadania}
    wynik = []
    for nr, r in zadania.items():
        moje = [x for x in wiersze if x.rutyna == str(nr)]
        if not moje and not (
            r["aktywna"] and rutyny.KAZDE_MIEJSCE not in rutyny.bez_slow(nr) and zakres_wpis.wynik_zadania(nr)
        ):
            continue
        wynik.append(
            Sprawa(
                frozenset(x.id for x in moje),
                nr,
                r["nazwa"] or "",
                f"{r['nazwa']}\n{r['tresc']}",
                r["kiedy"] or "",
                tuple(x for x in (_zwykly(slowa[nr]), *(_zwykly(z.cytat) for z in moje)) if x),
            )
        )
    grupy: dict[str, list[ZgodaStala]] = {}
    for x in wiersze:
        if not (x.rutyna or "").isdigit() or int(x.rutyna) not in zadania:
            grupy.setdefault(_zwykly(x.cytat) or f"nr {x.id}", []).append(x)  # jedno zdanie mogło dać kilka zgód
    for cytat, xs in grupy.items():
        opis = "; ".join(opisy[x.id] for x in xs)
        cytaty = (cytat,) if xs[0].cytat else ()
        szeroka = any(x.id in szerokie for x in xs)
        o_czym_jest = zgody._KANAL.sub(" ", f"{opis}\n{xs[0].cytat or ''}")  # „#oferty” to miejsce, nie temat
        wynik.append(Sprawa(frozenset(x.id for x in xs), None, opis, o_czym_jest, cytaty=cytaty, szeroka=szeroka))
    return tuple(wynik)


# --- o czym mowa ------------------------------------------------------------------------------------------------------
# Słowa, z których zbudowane jest każde pytanie o zgodę. Nie mówią, czego ono dotyczy.
_Z_PYTANIA = set(
    "mam maja masz miec chcesz chce wolisz woli wole pytac pytaj pytam zapytac zapytaj zapytam pokazywac pokazuj pokaz "
    "pokazac zatwierdzac zatwierdzasz zatwierdz zatwierdzic klikac kliknac wysylac publikowac publikacja publikacji "
    "wpisow wpisu wpisem wpisach wpisami przed jutra zaczac zaczynam kolejnego nowego nowy nowe osobna osobno "
    "samodzielnie automatycznie zgode wrzucac wrzucam puszczac godzinie kanal kanale kanalu kartach kartami karcie karta "
    "karte stale staly zadanie zadaniu zadania raz razem kazdorazowo dalej taki takie takich tresci tresc "
    "should shall want keep asking show showing approve approving automatically card cards click post posts posting "
    "publish publishing send sending without ask asks before each every time today tomorrow channel".split()
)
_PORA = re.compile(r"(?<![\d:.])(\d{1,2})[:.](\d{2})(?![\d:.]\d|\d)")
_W_CUDZYSLOWIE = re.compile(r"[„“\"«]([^„“”\"«»]{3,200})[”“\"»]")


def _tresc(tekst: str) -> tuple[str, ...]:
    """Słowa, które coś nazywają: bez kanałów, godzin i słów z każdego pytania o zgodę."""
    zwykle = zgoda_o_czym._PUSTE | zgoda_nie_pytaj._NIEGROZNE | _Z_PYTANIA
    s = o_czym.slowa(o_czym._ADRES.sub(" ", tekst))
    return tuple(
        dict.fromkeys(
            x
            for x in s
            if len(x) > 3 and x not in zwykle and not x.isdigit() and not o_czym._WYSYLKI.match(x) and not _wysyla(x)
        )
    )


def _wysyla(x: str) -> bool:
    return bool(o_czym._WYSYLA.match(x))


def _ile(slowa: Collection[str], x: Sprawa) -> int:
    return sum(o_czym.pasuje((s,), x.tekst) for s in slowa)


def _nazwana(slowa: Collection[str], moje: Collection[Sprawa]) -> Sprawa | None:
    """Jedyna sprawa, do której pasuje większość tych słów."""
    wyniki = sorted(((_ile(slowa, x), i) for i, x in enumerate(moje)), reverse=True)
    if not wyniki or not wyniki[0][0] or wyniki[0][0] * 2 < len(slowa):
        return None
    if len(wyniki) > 1 and wyniki[1][0] == wyniki[0][0]:
        return None
    return tuple(moje)[wyniki[0][1]]


def _jedna(wskazane: Iterable[Sprawa | None]) -> Sprawa | None:
    rozne = list(dict.fromkeys(x for x in wskazane if x is not None))
    return rozne[0] if len(rozne) == 1 else None


def _po_porze(tekst: str, moje: Collection[Sprawa]) -> Sprawa | None:
    pory = {(int(g), int(m)) for g, m in _PORA.findall(tekst)}
    return _jedna(x for x in moje if pory & {(int(g), int(m)) for g, m in _PORA.findall(x.kiedy)}) if pory else None


def _pytanie(p: Praca, zdania: list[str]) -> tuple[str, str] | None:
    """Pytanie z karty, na które osoba odpowiedziała tymi słowami."""
    from openkamil import pytania

    pary = pytania.wszystkie_pary(p.zadanie or "")
    if not pary:
        return None
    moje = _zwykly(" ".join(zdania))
    tymi = [x for x in pary if (o := _zwykly(x[1])) and (o in moje or moje in o)]
    return tymi[-1] if tymi else None


def _numer_zlecenia(p: Praca) -> int | None:
    from openkamil import karta_slowem

    return karta_slowem._nr(p.zlecenie)


def _z_karty(p: Praca, moje: Collection[Sprawa]) -> Sprawa | None:
    """Zadanie, którego karta stoi pod ostatnią odpowiedzią Kamila w tym wątku."""
    from openkamil import czekajace_karty, karta_slowem, zastapione

    if p.miejsce is None or _numer_zlecenia(p) is None:
        return None
    karty = [x for x in zastapione.wczesniejsze(p) if karta_slowem._w_tym_watku(p, x) and karta_slowem._starsza(p, x)]
    pod = karta_slowem._pod_ostatnia(p, karty) if karty else []
    with sesja() as s:
        numery = {czekajace_karty._nr_zadania(s, x) for x in pod}
    return _jedna(x for x in moje if x.zadanie is not None and x.zadanie in numery)


def _z_watku(p: Praca, moje: Collection[Sprawa]) -> Sprawa | None:
    """Sprawa, którą osoba założyła albo nazwała wcześniej w tym wątku, albo wpis, pod którym odpisuje."""
    from openkamil import wpisy

    watek = p.miejsce.watek if p.miejsce is not None else ""
    if watek and _numer_zlecenia(p) is not None:
        with sesja() as s:
            z = ZlecenieWKolejce
            q = select(z.rutyna_id).where(
                z.kanal == p.miejsce.kanal, z.rozmowa == p.miejsce.rozmowa, z.watek == watek, z.rutyna_id.is_not(None)
            )
            numery = set(s.scalars(q))
            wpis = next((w for m in wpisy._wiersze(s) if (w := wpisy._z_wiersza(m)) and w.wiadomosc == watek), None)
        if x := _jedna(x for x in moje if x.zadanie in numery):
            return x
        if wpis is not None and (x := _nazwana(_tresc(wpis.tresc), moje)):
            return x
    dawne = [_zwykly(t) for t in p.wczesniejsze]
    if x := _jedna(x for x in moje if any(_to_samo(c, t) for c in x.cytaty for t in dawne)):
        return x
    return next((x for t in p.wczesniejsze if (x := _nazwana(_tresc(t), moje))), None)


def _to_samo(cytat: str, tekst: str) -> bool:
    krotszy = min(cytat, tekst, key=len)
    return len(krotszy) > 12 and (cytat in tekst or tekst in cytat)


def _nowa_rozmowa(p: Praca) -> bool:
    """Wiadomość spoza wątku jakiejś sprawy: ogólne „od teraz pytaj mnie” znaczy w niej wszystko."""
    from openkamil import karta_slowem

    return _numer_zlecenia(p) is None or karta_slowem._nowy_watek(p)


def wskaz(p: Praca, tekst: str, z: zgody.Zamiar) -> Wskazanie | None:
    """Do czego należy cofnięcie `z` ze słów `tekst`. None: słowa same mówią, co cofnąć (wszystko, nazwany rodzaj, temat,
    adres albo numer), więc działa `zgody.cofnij_slowami`."""
    zdania = _zdania(tekst)
    calosc = "\n".join(zdania)
    if z.raz or z.rzecz or z.temat or zgody.numery_zgod(tekst) or zgody._ADRES.search(calosc):
        return None
    if any(x.gdzie for x in zasada_pytania.zasady(calosc)):
        return None
    if _o_wszystkim(calosc) or not (moje := sprawy(p.zlecajacy)):
        return None
    pytanie = _pytanie(p, zdania)
    if pytanie is not None and _o_wszystkim(pytanie[0]):
        return None
    wprost = pytanie is not None or bool(_ODMOWA.match(tekst) or _TO.search(calosc) or _TA_ZGODA.search(calosc))
    sprawa, nowe = _sprawa(p, moje, tekst, zdania, pytanie)
    if sprawa is not None:
        if not wprost and z.rodzaje and sprawa.zgody and not _ten_rodzaj(sprawa, z):
            return None  # „nie wysyłaj maili bez pytania” w wątku o wpisach to osobne polecenie o mailach
        return Wskazanie(sprawa, wszystkie=moje)
    if nowe:
        return Wskazanie(None, nowe, moje)
    if not wprost and (z.rodzaje or _o_kazdym(calosc) or _nowa_rozmowa(p)):
        return None
    if len(moje) == 1:
        return Wskazanie(moje[0], wszystkie=moje)
    if z.rodzaje:
        return None  # osoba nazwała rodzaj („przed każdym mailem”): cofa się ten rodzaj
    return Wskazanie(wszystkie=moje)


def _sprawa(
    p: Praca, moje: tuple[Sprawa, ...], tekst: str, zdania: list[str], pytanie: tuple[str, str] | None
) -> tuple[Sprawa | None, tuple[str, ...]]:
    from openkamil.rutyny import zrodla_wysylki

    if x := _nazwana(_tresc(" ".join(zdania)), moje):  # „w zadaniu o parkingu od teraz pytaj”
        return x, ()
    if pytanie is not None:
        slowa = _tresc(" ".join(pytanie))
        reszta = " ".join(o_czym.slowa(tekst.replace(pytanie[1], " ")))
        w_nawiasie = _tresc(" ".join(_W_CUDZYSLOWIE.findall(pytanie[0])))
        pewne = tuple(x for x in slowa if x in w_nawiasie or o_czym.pasuje((x,), reszta))
        if x := _nazwana(pewne or slowa, moje):
            return x, ()
        if pewne:  # pytanie jest o czymś, czego nie ma w żadnej zgodzie: tamte zostają w spokoju
            return None, pewne
        if x := _po_porze(pytanie[0], moje):
            return x, ()
    nr = zrodla_wysylki.zadanie(p)
    if nr is not None and (x := _jedna(x for x in moje if x.zadanie == nr)):
        return x, ()
    return _z_karty(p, moje) or _z_watku(p, moje), ()


def _ten_rodzaj(x: Sprawa, z: zgody.Zamiar) -> bool:
    from openkamil import zakres

    with sesja() as s:
        wiersze = [w for n in x.zgody if (w := s.get(ZgodaStala, n)) is not None]
        return any(z.rodzaje & zakres.rodzaje_wiersza(s, w) for w in wiersze)


# --- co cofnąć --------------------------------------------------------------------------------------------------------
def cofnij(slowa: zgody.Slowa, w: Wskazanie) -> list[zgody.Zgoda]:
    """Cofa zgodę wskazanej sprawy. Szersza zgoda na to samo miejsce zostaje, ale od teraz pyta o tę sprawę."""
    x = w.sprawa
    zdjete = zgody.cofnij_opisane(slowa, x.zgody, [x.zadanie] if x.zadanie is not None else []) if x else []
    inne = [y for y in w.wszystkie if y != x]
    nazwa = tuple(
        t for t in (_tresc(x.nazwa) if x is not None else w.nowe) if not any(o_czym.pasuje((t,), y.tekst) for y in inne)
    )
    if nazwa and (szerokie := [n for y in inne if y.szeroka for n in y.zgody]):
        with sesja() as s:
            for z in (s.get(ZgodaStala, n) for n in szerokie):
                z.klasy = json.dumps(sorted({*json.loads(z.klasy or "[]"), zgody.PYTAJ_O + " ".join(nazwa)}))
    return zdjete


def opis(z: zgody.Zgoda) -> str:
    """Opis zgody razem z nazwą zadania: „pisać na Slacku; odbiorcy: #social” ma ta sama osoba przy pięciu zadaniach."""
    from openkamil import rutyny

    if not (z.rutyna or "").isdigit() or "(zadanie „" in z.opis:
        return z.opis
    nazwa = (rutyny.jedna(int(z.rutyna)) or {}).get("nazwa")
    return f"{z.opis} (zadanie „{nazwa}”)" if nazwa else z.opis


def lista(moje: Iterable[Sprawa], kto: str) -> str:
    """„zgoda nr 12: pisać na Slacku… (zadanie „parking”); zadanie nr 7 „kawa” wysyła bez pytania”."""
    aktywne = {z.id: z for z in zgody.lista(kto)}
    wiersze = []
    for x in moje:
        numery = [n for n in sorted(x.zgody) if n in aktywne]
        wiersze += [f"zgoda nr {n}: {opis(aktywne[n])}" for n in numery]
        if not numery and x.zadanie is not None:
            wiersze.append(f"stałe zadanie nr {x.zadanie} „{x.nazwa}”: wysyła wynik bez pytania")
    return "; ".join(wiersze[:15]) + (f"; i {len(wiersze) - 15} innych (zgody_lista)" if len(wiersze) > 15 else "")


JAK_WSKAZAC = (
    "Gdy z rozmowy widzisz, której dotyczyły te słowa, cofnij ją: zgoda_cofnij z jej numerem w numery albo z numerem "
    "stałego zadania w zadania. Gdy nie widzisz, zapytaj osobę jednym zdaniem, wymieniając je z nazwy; ona może też "
    "napisać „cofnij zgodę nr …” (po angielsku „revoke consent no. …”)"
)


def z_rozmowy(p: Praca, tekst: str) -> Wskazanie | None:
    """Sprawa dla `zgoda_cofnij` bez numerów. None: osoba mówi o wszystkim albo nie ma czego cofać."""
    moje = sprawy(p.zlecajacy)
    if not moje or _o_wszystkim(tekst):
        return None
    zdania = [tekst]
    sprawa, nowe = _sprawa(p, moje, tekst, zdania, _pytanie(p, zdania))
    if sprawa is None and not nowe and len(moje) == 1:
        sprawa = moje[0]
    return Wskazanie(sprawa, nowe, moje)


def wykonaj(p: Praca, slowa: zgody.Slowa, w: Wskazanie) -> str:
    """Cofa to, co wskazano, i oddaje dopisek dla modelu: co się zmieniło, co zostaje albo jak wskazać właściwą zgodę."""
    from openkamil import zgoda_a_czekajace

    if w.sprawa is None and not w.nowe:
        return f"\n\n[OpenKamil: {zgoda_przywrocenie.powiedz(p, slowa, w.wszystkie)}]"
    zdjete = cofnij(slowa, w)
    p.cofniete_zgody += (cofniete := [opis(z) for z in zdjete])
    if w.sprawa is None:
        p.pytaj_teraz = True
        return (
            f"\n\n[OpenKamil: osoba chce, żeby ją pytać o coś, na co zgody nie ma ({', '.join(w.nowe)}), więc żadnej nie "
            f"cofnięto. W tej pracy każda wysyłka pokaże kartę. Jej zgody: {lista(w.wszystkie, slowa.kto)}. Zostają bez "
            f"zmian; powiedz jej to jednym zdaniem. {JAK_WSKAZAC}.]"
        )
    reszta = lista((x for x in w.wszystkie if x != w.sprawa), slowa.kto)
    if cofniete:
        co = (
            f"tymi słowami osoba cofnęła zgodę stałą: {'; '.join(cofniete)}. To już zrobione, od teraz o to pytasz. "
            "Powiedz jej jednym zdaniem, co cofnięto"
            + (f": wymień wszystkie {len(cofniete)}." if len(cofniete) > 1 else ".")
        )
    else:
        co = (
            f"od teraz stałe zadanie nr {w.sprawa.zadanie} „{w.sprawa.nazwa}” przed wysyłką pokazuje kartę. "
            "To już zrobione. Powiedz jej to jednym zdaniem."
        )
    return (
        f"\n\n[OpenKamil: {co}"
        + (f" Bez zmian zostaje: {reszta}. Gdy chodziło o inną z nich: {JAK_WSKAZAC}." if reszta else "")
        + zgoda_a_czekajace.nota(p, zgoda_a_czekajace.czekajace(zdjete))
        + "]"
    )
