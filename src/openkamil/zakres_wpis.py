"""Wynik stałego zadania a zgoda na całe zadanie.

Stałe zadanie samo wysyła swój wynik: wpis na kanał albo mail. Zgoda na to powstaje przy zakładaniu, z przycisku na
karcie albo ze słów („możesz to znowu wrzucać sam”), i każda znaczy to samo, o ile obejmuje to zadanie i to miejsce.
O treści (oferta, umowa, dane osobowe, prywatne źródła) rozstrzyga dalej `zgody.ocen`. Cofnięcie jednej z tych zgód
cofa też pozostałe na to samo miejsce.

Tutaj jest też to, co Kamil mówi osobie po zapisaniu takiej zgody, i liczby z osobnych wysyłek: gdy wynik czytają inni,
idą prywatnie do osoby, nigdy do treści."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import dane_osob, wlasne_slowa, zakres, zgoda_powrot, zgody
from openkamil.db import sesja
from openkamil.db.modele import DzialanieBezPytania, Rutyna, ZgodaStala
from openkamil.jezyk_okna import dwa, polacz, wersja, z_przekladem
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)
WYNIK = "rutyna"  # `Dzialanie.narzedzie` wyniku, który wysyła program, a nie Kamil narzędziem


# --- która zgoda obejmuje wynik ---------------------------------------------------------------------------------------
def rodzaje(z: zakres.Zakres) -> set[str]:
    return set().union(*(zakres._RODZAJE.get(n, set()) for n in z.narzedzia))


def _nazwa_kanalu(o: str, kto: str) -> str:
    """„#social” dla „slack:T1:C1”; pusty tekst, gdy nazwy nie znamy."""
    if not o.startswith("slack:"):
        return ""
    from openkamil.kanaly import slack_wpis

    try:
        nazwa = slack_wpis.czytelny(kto, f"<#{zakres._cel(o)}>")
    except Exception:  # noqa: BLE001  (bez nazwy zgoda zapisana nazwą nie pasuje: Kamil zapyta)
        log.warning("nazwa kanału %s", o, exc_info=True)
        return ""
    return nazwa.casefold() if nazwa.startswith("#") else ""


def _objeci(z: zakres.Zakres, odbiorcy: Iterable[str], kto: str) -> set[str]:
    """Którzy z odbiorców są w tej zgodzie wprost, numerem albo nazwą kanału."""
    nazwy = {o for o in z.odbiorcy if o.startswith("#")}
    return {o for o in odbiorcy if o in z.odbiorcy or (nazwy and _nazwa_kanalu(o, kto) in nazwy)}


def _ze_zlej_skrzynki(z: zakres.Zakres, d: zgody.Dzialanie) -> bool:
    if not z.konto or d.rodzaj != zgody.MAIL:
        return False
    from openkamil.poczta import ktora

    try:
        return ktora.dla_wyniku([o.removeprefix("mail:") for o in d.odbiorcy]).adres.casefold() != z.konto.casefold()
    except BladPamieci:
        return True


def jako_zgody(d: zgody.Dzialanie) -> list[zgody.Zgoda]:
    """Zgody na całe zadanie, które obejmują wysłanie jego wyniku: `zgody.ocen` traktuje je jak zgodę z zakładania."""
    if d.narzedzie != WYNIK or d.rutyna is None:
        return []
    with sesja() as s:
        wiersze = [w for w in reversed(zgody._aktywne(s, d.kto, zakres.RODZAJ)) if w.rutyna in (None, d.rutyna)]
        moje = [z for w in wiersze if (z := zakres._wczytaj(s, w)) is not None]
    wynik = []
    for z in moje:
        if (z.zgoda.rutyna is None and not z.na_stale) or d.rodzaj not in rodzaje(z) or _ze_zlej_skrzynki(z, d):
            continue
        if z.dziennie is not None and not (z.grupa or z.zrodlo) and zakres.ile_dzis(z) >= z.dziennie:
            continue
        if objeci := _objeci(z, d.odbiorcy, d.kto):
            wynik.append(replace(z.zgoda, odbiorcy=tuple(sorted({*z.zgoda.odbiorcy, *objeci}))))
    return wynik


def razem_z(x: ZgodaStala) -> list[int]:
    """Numery innych ważnych zgód tego samego stałego zadania na to samo miejsce. Cofnięcie jednej cofa je wszystkie:
    człowiek mówi „znowu pytaj”, a nie „cofnij jeden z dwóch zapisów”."""
    from openkamil.zgody import MAIL, WPISY

    if x.rutyna is None or (x.rodzaj != zakres.RODZAJ and x.rodzaj not in {MAIL, *WPISY}):
        return []
    with sesja() as s:
        inne = [w for w in zgody._aktywne(s, x.kto) if w.rutyna == x.rutyna and w.id != x.id]
        pary = [(w.id, w.rodzaj, zgody._widok(w), zakres._wczytaj(s, w)) for w in inne]
        moj = zakres._wczytaj(s, x) if x.rodzaj == zakres.RODZAJ else None
        moi_odbiorcy = zgody._widok(x).odbiorcy
    wynik = []
    for id_, rodzaj, widok, z in pary:
        if moj is not None and z is None:
            pasuje = rodzaj in rodzaje(moj) and bool(_objeci(moj, widok.odbiorcy, x.kto))
        elif moj is None and z is not None:
            pasuje = x.rodzaj in rodzaje(z) and bool(_objeci(z, moi_odbiorcy, x.kto))
        else:
            pasuje = moj is None and rodzaj == x.rodzaj and bool(set(widok.odbiorcy) & set(moi_odbiorcy))
        if pasuje:
            wynik.append(id_)
    return wynik


# --- wynik zadania ----------------------------------------------------------------------------------------------------
def wynik_zadania(rutyna: int) -> tuple[zgody.Dzialanie, Miejsce] | None:
    """Wysłanie wyniku tego zadania, jeszcze bez treści. None: wynik idzie tylko do samej osoby albo zadania nie ma."""
    from openkamil import rutyny
    from openkamil.rozmowa.model import Miejsce
    from openkamil.rutyny import zgody_rutyn

    with sesja() as s:
        if (r := s.get(Rutyna, rutyna)) is None:
            return None
        m, kto, mail = Miejsce(r.kanal, r.zespol, r.rozmowa, ""), r.wlasciciel, rutyny.adresy_mail(r)
        prywatna = r.prywatna or r.kanal == "aplikacja"
    d = zgody_rutyn._wpis(rutyna, m, kto, False, "")
    if mail:
        d = replace(d, rodzaj=zgody.MAIL, odbiorcy=tuple(f"mail:{a}" for a in mail))
        prywatna = not set(d.odbiorcy) - zgody.wlasne(d.kto)
    return None if prywatna else (d, m)


def tylko_wynik(z: zakres.Zakres, d: zgody.Dzialanie) -> bool:
    """Zgoda ze słów obejmuje wyłącznie wynik zadania, więc osobno nie ma czego wysyłać."""
    if z.grupa or z.zrodlo or not all(d.rodzaj in zakres._RODZAJE.get(n, ()) for n in z.narzedzia):
        return False
    return len(z.odbiorcy) == len(_objeci(z, d.odbiorcy, d.kto))


def widza_inni(rutyna: int) -> bool:
    """Czy wynik zadania czyta ktoś poza osobą, która je założyła."""
    return wynik_zadania(rutyna) is not None


_NA_KANAL = re.compile(
    r"\b(?:na|do|to|in|into|on)\s+(?:(?:the|nasz\w*|our|my|kana\w+|channel)\s+){0,2}(?:<#([A-Z0-9]+)(?:\|[^>]*)?>|(#[\w-]+))",
    re.I,
)


def _miejsca_ze_slow(rutyna: int) -> tuple[str, list[str]]:
    """(osoba, kanały), na które to zadanie pisze narzędziem, bo osoba sama tak poleciła przy zakładaniu albo zmianie,
    także przed ostatnią zmianą treści („pytaj mnie o te wpisy” kanału nie powtarza).
    Kanał, którego nie ma już w treści zadania, odpada."""
    from openkamil import zgoda_zadania
    from openkamil.rutyny import zrodla_zalozenia

    with sesja() as s:
        if (r := s.get(Rutyna, rutyna)) is None or r.kanal != "slack":
            return "", []
        kto, zespol, tresc = f"{r.kanal}:{r.zespol}:{r.wlasciciel}", r.zespol, r.tresc.casefold()
        dawne = zgoda_zadania.miejsca(s, r, kto)
    wynik = []
    for m in (m for t in zrodla_zalozenia.slowa_osoby(rutyna) for m in _NA_KANAL.finditer(t)):
        if (numer := m.group(1)) and numer.casefold() in tresc:
            wynik.append(f"slack:{zespol}:{numer}")
        elif (nazwa := (m.group(2) or "").casefold()) and nazwa in tresc:
            wynik.append(nazwa)
    return kto, list(dict.fromkeys([*wynik, *_dalej_w_tresci(dawne, tresc, zespol, kto)]))


def _dalej_w_tresci(dawne: list[str], tresc: str, zespol: str, kto: str) -> list[str]:
    """Miejsca, które osoba podała wcześniej, o ile zadanie dalej tam pisze. Treść ma czasem numer, a zgoda nazwę."""
    numery = {f"slack:{zespol}:{x.upper()}" for x in re.findall(r"<#([a-z0-9]+)(?:\|[^>]*)?>", tresc)}
    wynik = [o for o in dawne if o in numery or (o.startswith("#") and re.search(rf"{re.escape(o)}(?![\w-])", tresc))]
    if nazwy := {o for o in dawne if o.startswith("#")} - set(wynik):
        wynik += sorted(o for o in numery if _nazwa_kanalu(o, kto) in nazwy)
    return wynik


def miejsca(rutyna: int, cytat: str) -> list[str]:
    """Gdzie to zadanie i tak pisze: jego wynik i wpisy, które robi narzędziem. Tylko gdy osoba mówi „rób to sam”."""
    if not samodzielnie(cytat):
        return []
    w = wynik_zadania(rutyna)
    return list(dict.fromkeys([*(w[0].odbiorcy if w is not None else ()), *_miejsca_ze_slow(rutyna)[1]]))


def wlasne_miejsce(rutyna: int, k: str, cytat: str) -> str | None:
    """Kanał albo adres, na który to zadanie i tak pisze, gdy osoba mówi „wrzucaj to sam” i nie powtarza nazwy."""
    if not (moje := miejsca(rutyna, cytat)):
        return None
    w = wynik_zadania(rutyna)
    kto = w[0].kto if w is not None else _miejsca_ze_slow(rutyna)[0]
    szukany = zgody.odbiorca(k) if "@" in k else k.casefold()
    numer = re.fullmatch(r"<[#@]([^|>]+)(?:\|[^>]*)?>", k)
    for o in moje:
        if szukany in (o, zakres._cel(o).casefold()) or (numer and numer.group(1) == zakres._cel(o)):
            return o
        if k.startswith("#") and _nazwa_kanalu(o, kto) == szukany:
            return o
    return None


_CZYNNOSC = re.compile(
    r"^(?:to|je|go|ten|this|that|it|them)\b(?!\s+(?:grono|osob|kto|who))|\b(?:wrzuca|publikowa|pisa|wysyla|dodawa|post|publish|share)\w*",
    re.I,
)
_KTO = re.compile(r"\b(?:kto\w*|who\w*|that|whose)\b", re.I)


def zamiast_grupy(rutyna: int, cytat: str, grupa: str, narzedzia: Iterable[str]) -> list[str]:
    """Miejsca zadania, gdy zgoda „możesz to wrzucać sam” nie wskazuje ludzi. Opis odbiorców, który powtarza samą
    czynność („to codziennie wrzucać”), nie jest grupą: taka zgoda nie objęłaby kanału, na który zadanie pisze."""
    wpisy = all(zakres._RODZAJE.get(n, set()) & set(zgody.WPISY) for n in narzedzia)
    slowa = wlasne_slowa._norm(grupa)
    if not wpisy or (grupa and (not _CZYNNOSC.search(slowa) or _KTO.search(slowa))):
        return []
    return miejsca(rutyna, cytat)


def klasy(rutyna: int | None) -> list[str]:
    """Klasy treści, o których mówi samo zadanie: tak samo jak w zgodzie z zakładania. Bez danych osób: polecenie pisze
    model, a na nie zgadza się osoba (`dane` w `zadanie_zgoda`)."""
    if rutyna is None:
        return []
    with sesja() as s:
        r = s.get(Rutyna, rutyna)
        d = zgody.Dzialanie("", "", tresc=r.tresc) if r is not None else None
        return sorted((zgody.klasy_dzialania(d) & zgody.PYTANE) - {dane_osob.KLASA}) if d is not None else []


# --- słowa zgody a cofnięcie ------------------------------------------------------------------------------------------
_SAM = re.compile(
    r"(?<!\bten )(?<!\btaki )(?<!\btak )(?<!\bta )(?<!\btaka )(?<!\bto )(?<!\btakie )(?<!\bte )(?<!\bthe )(?<!\btych )"
    r"\bsam(?:a|o|i|e)?\b(?! (?:day|time|place|channel|thing|report|message|post|one|as)\b)|"
    r"\bsamodzielnie\b|\bautomatycznie\b|"
    r"\b(?:on|by) (?:your|its) own\b|\b(?:by )?(?:your|it)self\b|\bautomatically\b",
    re.I,
)
_BEZ_PYTANIA = re.compile(
    r"\bbez (?:pyta\w+|mojej (?:zgody|akceptacji)|potwierdz\w+|zatwierdz\w+)|\bnie (?:musisz|trzeba|pytaj)\b|"
    r"\bwithout (?:asking|checking|my (?:approval|permission|consent|ok(?:ay)?)|confirm\w*|approval)\b|"
    r"\bno need to (?:ask|check)|\b(?:don.?t|do not|needn.?t|never|not) (?:(?:have|need) to )?(?:ask|check with)\b|"
    r"\bstop asking\b",
    re.I,
)
_NIGDY = re.compile(r"\bnigdy\s+(?:więcej\s+|już\s+)*$", re.I)  # „nigdy nie pytaj” to dalej „nie pytaj”
_NIE = re.compile(r"\b(?:nie|przesta\w+|nigdy|don.?t|do not|never|stop|not)\b", re.I)


def samodzielnie(tekst: str) -> bool:
    """Osoba mówi wprost, że Kamil ma to robić sam, bez pytania."""
    if (z := zgody.rozpoznaj(zgody.Slowa("", tekst))) is not None:
        return z.intencja == zgody.STALA
    for zdanie in re.split(r"[.!?;,\n]|\b(?:ale|but|i|and|a)\b", tekst):
        if any(
            not _NIE.search(_NIGDY.sub("", zdanie[: m.start()]))
            for m in (*_BEZ_PYTANIA.finditer(zdanie), *_SAM.finditer(zdanie))
        ):
            return True
    return False


def _cofa(tekst: str, jakie: set[str]) -> bool:
    z = zgody.rozpoznaj(zgody.Slowa("", tekst))
    if z is not None and z.intencja == zgody.STALA:
        z = z.cofa
    if z is None or z.raz or zgody._NUMER_ZGODY.search(tekst):
        return False
    return bool(z.rodzaje & jakie) if z.rodzaje else not z.rzecz


def _ma(tekst: str, cytat: str) -> bool:
    return " ".join(cytat.split()).casefold() in " ".join(tekst.split()).casefold()


def _cofniete_wczesniej(p: Praca, rutyna: int, jakie: set[str]) -> bool:
    """To stałe zadanie miało zgodę i człowiek ją cofnął, a nowej jeszcze nie ma."""
    with sesja() as s:
        q = select(ZgodaStala).where(ZgodaStala.kto == zakres.osoba(p), ZgodaStala.rutyna == str(rutyna))
        moje = [w for w in s.scalars(q) if zakres.rodzaje_wiersza(s, w) & jakie and w.cofnal != zakres.ZASTAPIONA]
        moje = [w for w in moje if not zgody.z_odmowy(w)]
        return any(w.cofnieto is not None for w in moje) and all(w.cofnieto is not None for w in moje)


def opisz_wyjatek(p: Praca, cytat: str) -> None:
    """Zanim zgoda na całe zadanie się zapisze, model opisuje, czy w wiadomości z tym cytatem jest od niej wyjątek."""
    from openkamil.narzedzia import _slowa_do_pamieci

    kanal = p.miejsce.kanal if p.miejsce is not None else ""
    zgody.opisz_wyjatki([t for t in _slowa_do_pamieci(p) if _ma(t, cytat)][:1], kanal, zgoda_jest=True)


def z_wyjatkiem(p: Praca, cytat: str) -> str:
    """Słowa zgody razem z wyjątkiem od niej. Model cytuje „wysyłaj odpowiedzi bez pytania”, a osoba dopisała „ale oferty
    najpierw mi pokaż”: wtedy zostaje zapisana cała jej wiadomość."""
    from openkamil.narzedzia import _slowa_do_pamieci

    for t in _slowa_do_pamieci(p):
        if _ma(t, cytat):
            calosc = zgody.zastrzezenie(t, zgoda_jest=True)
            return " ".join(t.split()) if calosc != zgody.zastrzezenie(cytat, zgoda_jest=True) else cytat
    return cytat


def sprawdz_cytat(p: Praca, cytat: str, narzedzia: Iterable[str], rutyna: int | None) -> None:
    """Późniejsze „od teraz pytaj” wygrywa z wcześniejszym poleceniem: stare słowa nie dadzą zgody od nowa."""
    from openkamil.narzedzia import _slowa_do_pamieci

    jakie = set().union(*(zakres._RODZAJE.get(n, set()) for n in narzedzia))
    if not jakie:
        return
    slowa = zgoda_powrot.bez_odwolanych(zakres.osoba(p), _slowa_do_pamieci(p))  # od najnowszych
    if (gdzie := next((i for i, t in enumerate(slowa) if _ma(t, cytat)), None)) is None:
        return
    if any(_cofa(t, jakie) for t in slowa[: gdzie + 1]):
        raise BladPamieci(
            "cytat: osoba napisała, żeby przy takich działaniach pytać, i to obowiązuje. Zapisz zgodę bez nich albo "
            "zrób je zwykłym narzędziem: staną na karcie, na której osoba może zgodzić się na całe zadanie"
        )
    if samodzielnie(cytat):
        if gdzie == 0 or any(_cofa(t, jakie) for t in slowa[gdzie + 1 :]) or not p.wczesniejsze:
            return
    else:
        for t in slowa[gdzie + 1 :]:
            if samodzielnie(t):
                break
            if _cofa(t, jakie):
                raise BladPamieci(
                    "cytat: osoba prosiła wcześniej, żeby pytać, a te słowa tego nie zmieniają. Zgodą będą słowa, w "
                    "których mówi, żebyś robił to sam albo bez pytania. Do tego czasu każda taka rzecz staje na karcie"
                )
    if rutyna is not None and slowa[gdzie] in p.wczesniejsze and _cofniete_wczesniej(p, rutyna, jakie):
        raise BladPamieci(
            "cytat: zgodę na to zadanie osoba cofnęła już po tych słowach. Weź słowa z jej obecnej wiadomości. Jeśli "
            "ich nie ma, nie zapisuj zgody: wpis stanie na karcie, na której osoba może znów zgodzić się na stałe"
        )


# --- co usłyszy osoba -------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Dopisek:
    dla_modelu: str = ""
    dla_osoby: str = ""


def _gdzie(d: zgody.Dzialanie, m: Miejsce) -> str:
    from openkamil.rutyny import wpis_na_kanal

    if d.rodzaj == zgody.MAIL:
        return ", ".join(o.removeprefix("mail:") for o in d.odbiorcy)
    return z_przekladem(*(wpis_na_kanal.nazwa_kanalu(m, d.kto, en) for en in (False, True)))


def _dalej_pyta(d: zgody.Dzialanie) -> str:
    """„ofertę lub cenę, umowę lub zamówienie, dane osobowe”: o co Kamil zapyta mimo zgody."""
    from openkamil.rutyny.wpis_na_kanal import _KLASY

    with sesja() as s:
        zwykle = [zgody._widok(w) for w in zgody._aktywne(s, d.kto, d.rodzaj) if w.rutyna in (None, d.rutyna)]
    obejmuja = [z for z in (*zwykle, *jako_zgody(d)) if not set(d.odbiorcy) - set(z.odbiorcy)]
    # Jedna zgoda musi objąć całą treść (zgody.ocen), więc liczy się ta z największą liczbą klas.
    znane = max((z.klasy & zgody.RYZYKOWNE for z in obejmuja), key=len, default=frozenset())
    dane = dane_osob.zgodzone(max((z.klasy for z in obejmuja), key=lambda k: len(k & zgody.RYZYKOWNE), default=()))
    inne = [r for r in dane_osob.RODZAJE if r not in dane and r != dane_osob.NAZWISKA] if dane else []
    czesci = [z_przekladem(*_KLASY[k]) for k in _KLASY if k in zgody.RYZYKOWNE - znane - {dane_osob.KLASA}]
    if inne:  # na część danych jest już zgoda, więc zdanie wymienia resztę
        czesci.append(dwa("inne dane osób ({})", dane_osob.nazwy(inne)))
    elif not dane:
        czesci.append(z_przekladem(*_KLASY[dane_osob.KLASA]))
    return polacz(*czesci, sep=", ")


def po_zapisie(p: Praca, z: zakres.Zakres, cytat: str) -> Dopisek:
    """Czy nowa zgoda obejmuje też wynik stałego zadania: osoba ma usłyszeć to, co program naprawdę zrobi."""
    if z.zgoda.rutyna is None:
        return _inne_zadania(p, z)
    if (w := wynik_zadania(int(z.zgoda.rutyna))) is None:
        return Dopisek()
    d, m = w
    gdzie, o_wyniku = _gdzie(d, m), d.rodzaj in rodzaje(z)
    if zgody.ocen(d).sam:
        if not o_wyniku or not jako_zgody(d):
            return Dopisek()
        if pyta := _dalej_pyta(d):
            t = dwa("Wynik tego zadania też wyślę sam na {}. Zapytam tylko o: {}.", gdzie, pyta)
        else:
            t = dwa("Wynik tego zadania też wyślę sam na {}.", gdzie)
        return Dopisek(" Zgoda obejmuje też sam wynik zadania.", t)
    cel = f"<#{m.rozmowa}>" if m.kanal == "slack" and d.rodzaj != zgody.MAIL else str(gdzie)
    model = (
        f" Uwaga: wynik zadania nr {z.zgoda.rutyna} idzie na {gdzie}, a ta zgoda go nie obejmuje: każdy stanie na "
        f"karcie. Jeśli osoba chciała, żeby i on szedł sam, zapisz zgodę jeszcze raz i dodaj w komu {cel}. Nie mów jej, "
        "że wynik pójdzie sam, dopóki to narzędzie tego nie potwierdzi."
    )
    if not (o_wyniku or samodzielnie(cytat)):
        return Dopisek(model)
    return Dopisek(model, dwa("Wynik tego zadania na {} dalej najpierw Ci pokażę.", gdzie))


def _inne_zadania(p: Praca, z: zakres.Zakres) -> Dopisek:
    """Zgoda dla samej rozmowy nie działa w stałych zadaniach, które piszą w to samo miejsce."""
    if z.na_stale:
        return Dopisek()
    with sesja() as s:
        q = select(Rutyna.id, Rutyna.nazwa).where(Rutyna.aktywna.is_(True), Rutyna.prywatna.is_(False))
        zadania = [tuple(w) for w in s.execute(q)]
    czekaja = []
    for id_, nazwa in zadania:
        if (w := wynik_zadania(id_)) is None or w[0].kto != p.zlecajacy or w[0].rodzaj not in rodzaje(z):
            continue
        if _objeci(z, w[0].odbiorcy, w[0].kto) and not zgody.ocen(w[0]).sam:
            czekaja.append(f"nr {id_} „{nazwa}”")
    if not czekaja:
        return Dopisek()
    return Dopisek(
        f" Ta zgoda działa tylko w tej rozmowie. W to samo miejsce piszą stałe zadania, które dalej pytają: "
        f"{', '.join(czekaja[:5])}. Jeśli osoba mówi o którymś z nich, zapisz zgodę jeszcze raz z polem stale_zadanie."
    )


# --- liczby z osobnych wysyłek ----------------------------------------------------------------------------------------
def liczby_prywatnie(rutyna: int, kanal: Any, m: Miejsce, wlasciciel: str) -> None:
    """Po wyniku, który czytają inni: jedno zdanie do osoby o tym, co zadanie wysłało dziś osobno. Raz dziennie, po
    ostatnim uruchomieniu, a gdy nic nie poszło osobno, wcale."""
    try:
        _liczby(rutyna, kanal, m, wlasciciel)
    except Exception:  # noqa: BLE001  (wynik już poszedł; liczby są też w aplikacji)
        log.warning("liczby z zadania %s", rutyna, exc_info=True)


def _liczby(rutyna: int, kanal: Any, m: Miejsce, wlasciciel: str) -> None:
    from openkamil import rutyny
    from openkamil.rutyny import przebieg, zgody_rutyn

    numery = {n for z in zakres._wszystkie_dla(rutyna) if not z.z_karty for n in (z.id, *z.poprzednie)}
    if not numery:
        return
    with sesja() as s:
        r = s.get(Rutyna, rutyna)
        if r is None or przebieg.pozniej_dzis(r, rutyny._teraz()) is not None:
            return
        nazwa, u_siebie = r.nazwa, r.prywatna or r.kanal == "aplikacja"
        q = select(DzialanieBezPytania).where(DzialanieBezPytania.zgoda.in_(numery))
        wpisy = [w for w in s.scalars(q) if w.narzedzie != WYNIK]
        dzis, razem = len(zakres._dzisiejsze(wpisy)), len(wpisy)
    if not dzis:
        return
    if (dm := m.rozmowa if u_siebie else zgody_rutyn.rozmowa_prywatna(kanal, m.kanal, wlasciciel)) is None:
        return
    t = dwa("Stałe zadanie „{}”: poza wynikiem wysłałem dziś osobno {}, od początku {}.", nazwa, dzis, razem)
    kanal.napisz(dm, str(wersja(t, rutyny.pisze_po_angielsku(rutyna, m, wlasciciel))))
