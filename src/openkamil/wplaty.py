"""Kto zapłacił: przelewy z wyciągu przypisane do faktur, czynszów, składek i innych należności z listy.

Pewne są tylko dowody: numer w tytule albo ta sama strona (nazwa, NIP, rachunek) i kwota co do grosza. Sama kwota to
podpowiedź, nie dowód, więc taki przelew wraca do sprawdzenia razem z tym, do czego może pasować. Człowiek rozstrzyga, a
jego decyzja (`reczne`) jest ważniejsza od wszystkiego.
"""

from __future__ import annotations

import itertools
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from openkamil import kursy, porownanie, seria, zmiany_arkusza
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci
from openkamil.wyciag import Ruch
from openkamil.zmiany_wspolne import skrot

ZERO = Decimal(0)
MAX_ZESTAW = 5  # tyle faktur najwyżej składamy na jedną kwotę bez numeru w tytule
MAX_OTWARTYCH = 16  # przy większej liczbie różnych zestawów z tą samą sumą jest za dużo, żeby coś znaczyły

ZAPLACONE, CZESC, NADPLATA, BRAK, SPRAWDZ = "zapłacone", "częściowo", "nadpłata", "brak wpłaty", "do sprawdzenia"
KOREKTA = "korekta do rozliczenia"
KOLUMNY = {"status": "Status wpłaty", "wplacono": "Wpłacono", "data": "Data wpłaty", "zostalo": "Zostało"}
TLA = {ZAPLACONE: "C6EFCE", CZESC: "FFEB9C", NADPLATA: "FFEB9C", SPRAWDZ: "FFEB9C", BRAK: "FFC7CE", KOREKTA: "FFEB9C"}


@dataclass
class Pozycja:
    wiersz: seria.Wiersz
    numer: str
    kwota: Decimal
    kto: str = ""  # nazwa, po której poznaje ją człowiek
    data: date | None = None
    termin: date | None = None
    waluta: str = ""
    wczesniej: Decimal = ZERO  # wpłacone przed tym wyciągiem
    wczesniej_data: date | None = None
    wplaty: list[tuple[Ruch, Decimal]] = field(default_factory=list)
    sprawdz: list[Ruch] = field(default_factory=list)

    @property
    def zostalo(self) -> Decimal:
        return self.kwota - self.wczesniej - sum((k for _, k in self.wplaty), ZERO)

    @property
    def wplacono(self) -> Decimal:
        return self.kwota - self.zostalo

    @property
    def nazwa(self) -> str:
        return self.numer or self.kto or f"wiersz {self.wiersz.nr}"

    @property
    def status(self) -> str:
        z = self.zostalo if self.kwota >= 0 else -self.zostalo
        if z == 0:
            return ZAPLACONE
        if z < 0:
            return NADPLATA
        if self.sprawdz:
            return SPRAWDZ
        return KOREKTA if self.kwota < 0 else CZESC if self.wplacono else BRAK


@dataclass
class Trafienie:
    ruch: Ruch
    pozycje: list[tuple[Pozycja, Decimal]]
    jak: str


@dataclass
class Wynik:
    pozycje: list[Pozycja]
    ruchy: list[Ruch]  # tylko w dobrą stronę
    trafione: list[Trafienie] = field(default_factory=list)
    sprawdz: list[tuple[Ruch, str, list[Pozycja]]] = field(default_factory=list)
    bez_pary: list[Ruch] = field(default_factory=list)
    znane: list[Ruch] = field(default_factory=list)  # rozliczone już poprzednim razem
    uwagi: list[str] = field(default_factory=list)


# --- numer w tytule przelewu --------------------------------------------------------------------------------------------

_ZWYKLE_PRZEDROSTKI = {
    "fv",
    "fa",
    "f",
    "fvat",
    "vat",
    "fs",
    "fra",
    "nr",
    "faktura",
    "faktury",
    "faktur",
    "fakture",
    "inv",
}
_PRZY_NUMERZE = re.compile(r"\b(f\W?v|fa|fakt\w*|f-ra|rachun\w*|rach|proform\w*|zamowieni\w*|nr|numer\w*|inv\w*)\b")
_OKRES = re.compile(r"(dni[ua]?|okres\w*|miesi\w*|m-c|mc|czynsz\w*|z|od|do|abonament\w*)\W*$")


@dataclass
class _Numer:
    cyfry: tuple[str, ...]
    pelny: re.Pattern[str]
    same_cyfry: re.Pattern[str] | None
    przedrostek: str


def _czysty(t: str) -> str:
    """Małe litery bez ogonków; znaki zostają na miejscu, bo „FV/1” i „FV 1” rozróżnia dopiero wzór."""
    return re.sub(r"\s+", " ", seria.klucz(t.replace("_", " ")))


def _wzor_numeru(numer: str) -> _Numer | None:
    kawalki = re.findall(r"\d+|[^\W\d_]+", _czysty(numer))
    cyfry = [x.lstrip("0") or "0" for x in kawalki if x.isdigit()]
    if not cyfry:
        return None

    def cz(x: str) -> str:
        return "0*" + r"\s?".join(x.lstrip("0") or "0") if x.isdigit() else re.escape(x)

    przed, po = r"(?<!\d)(?<!\d[/.\-])", r"(?!\d)(?![/\-]\d)"
    poczatek = przed if kawalki[0].isdigit() else r"(?<![^\W\d_])"
    koniec = po if kawalki[-1].isdigit() else r"(?![^\W\d_])"
    # Zera z przodu tylko po znaku przedziału albo literach: „FV40112026” to FV/40/11/2026, a nie FV/4/011/2026.
    pelny = cz(kawalki[0])
    for poprz, x in itertools.pairwise(kawalki):
        zbite = rf"(?:{x}|{x.lstrip('0') or '0'})" if poprz.isdigit() and x.isdigit() else cz(x)
        pelny += rf"(?:[\W_]{{1,3}}{cz(x)}|{zbite})"
    od = next(i for i, x in enumerate(kawalki) if x.isdigit())
    do = len(kawalki) - next(i for i, x in enumerate(reversed(kawalki)) if x.isdigit())
    srodek = kawalki[od:do]
    same = None
    if all(x.isdigit() for x in srodek):
        same = re.compile(przed + r"[\W_]{1,3}".join(map(cz, srodek)) + po)
    return _Numer(tuple(cyfry), re.compile(poczatek + pelny + koniec), same, "".join(kawalki[:od]))


def _numery_w(tekst: str, numery: list[tuple[Pozycja, _Numer]]) -> tuple[list[Pozycja], list[Pozycja]]:
    """Pozycje, których numer jest w tekście: (na pewno, być może), w kolejności z tytułu."""
    t = _czysty(tekst)
    cyfry = re.sub(r"\D", "", t)
    trafienia: list[tuple[int, int, int, Pozycja]] = []  # początek, koniec, pewność, pozycja
    for p, n in numery:
        if not all(c in cyfry for c in n.cyfry):
            continue
        # Sam numer bez liter i przedzielenia („7”, „2026”) bywa czymkolwiek, więc liczy się tylko po słowie „faktura”.
        for m in n.pelny.finditer(t):
            dlugi = len("".join(n.cyfry)) >= 7 and not _OKRES.search(t[: m.start()])
            if n.przedrostek or dlugi or _po_slowie(t, m.start()):
                trafienia.append((m.start(), m.end(), 2, p))
            else:
                trafienia.append((m.start(), m.end(), 0, p))
        if n.same_cyfry and n.przedrostek:
            for m in n.same_cyfry.finditer(t):
                inny = re.search(r"([^\W\d_]+)[/\-]$", t[: m.start()])
                obcy = inny and inny[1] not in _ZWYKLE_PRZEDROSTKI and inny[1] != n.przedrostek
                pewny = not obcy and (_po_slowie(t, m.start()) or len("".join(n.cyfry)) >= 9)
                trafienia.append((m.start(), m.end(), 1 if pewny else 0, p))
    # „FV/1/11/2026” w „FV/1/11/2026/K” to część innego numeru; dłuższe trafienie wygrywa.
    zostaja = [
        x
        for x in trafienia
        if not any(
            y[0] <= x[0] and x[1] <= y[1] and (y[1] - y[0], y[2]) > (x[1] - x[0], x[2]) and y[3] is not x[3]
            for y in trafienia
        )
    ]
    miejsca: dict[tuple[int, int], list[Pozycja]] = defaultdict(list)
    for a, b, _, p in zostaja:
        if p not in miejsca[a, b]:
            miejsca[a, b].append(p)
    pewne, moze = [], []
    for a, b, pewnosc, p in sorted(zostaja, key=lambda x: (x[0], -x[2])):
        sam = len(miejsca[a, b]) == 1  # te same cyfry w dwóch fakturach (FV/7 i KOR/7): sam numer nie wystarczy
        jeden = len({x.numer for x in miejsca[a, b]}) == 1  # „FV1112026” to FV/1/11/2026 albo FV/11/1/2026
        (pewne if (pewnosc == 2 and jeden) or (pewnosc == 1 and sam) else moze).append(p)
    pewne = list({id(p): p for p in pewne}.values())
    return pewne, [p for p in {id(p): p for p in moze}.values() if p not in pewne]


def _po_slowie(t: str, miejsce: int) -> bool:
    przed = t[:miejsce]
    return bool(_PRZY_NUMERZE.search(przed)) and not _OKRES.search(przed)


# --- strona przelewu ----------------------------------------------------------------------------------------------------

_FORMY = set(
    "sp z o oo zoo s a sa c sc k sk spk j spj p psa spolka ograniczona odpowiedzialnoscia komandytowa akcyjna jawna "
    "cywilna prosta phu fhu pphu ppuh puh firma handlowa handlowe uslugowa uslugowe handlowo przedsiebiorstwo zaklad i "
    "oraz w ul pan pani mgr inz dr".split()
)


def _slowa(t: str) -> frozenset[str]:
    wszystkie = re.findall(r"[^\W\d_]+|\d+", _czysty(t))
    return frozenset(x for x in wszystkie if x not in _FORMY and len(x) > 1) or frozenset(wszystkie)


@dataclass
class _Strona:
    slowa: frozenset[str]
    zwarta: str
    numery: set[str]  # NIP i rachunek
    pozycje: list[Pozycja] = field(default_factory=list)


def _strony(pozycje: list[Pozycja], kolumny: list[str]) -> list[_Strona]:
    grupy: dict[Any, _Strona] = {}
    for p in pozycje:
        slowa: frozenset[str] = frozenset()
        numery, zwarta = set(), ""
        for k in kolumny:
            t = porownanie._wartosc(p.wiersz, k)[1]
            cyfry = re.sub(r"\D", "", t)
            if len(cyfry) >= 10 and len(re.sub(r"[\d\s-]", "", t)) <= 3:
                numery.add(cyfry[-26:])
            elif t and not slowa:
                slowa = _slowa(t)
                zwarta = "".join(x for x in re.findall(r"[^\W_]+", _czysty(t)) if x not in _FORMY)
                p.kto = p.kto or t
        if slowa or numery:
            g = grupy.setdefault(min(numery, key=len) if numery else slowa, _Strona(slowa, zwarta, set()))
            g.numery |= numery
            g.pozycje.append(p)
    return list(grupy.values())


def _czyj(r: Ruch, strony: list[_Strona]) -> tuple[list[_Strona], list[_Strona]]:
    """Od kogo jest przelew: (na pewno, być może). Kilka pewnych to dalej „nie wiadomo”."""
    slowa = _slowa(r.tekst)
    zwarty = "".join(re.findall(r"[^\W_]+", _czysty(r.tekst)))
    cyfry = {re.sub(r"\D", "", x) for x in re.findall(r"\d[\d \-]{8,}\d", r.tekst)}
    po_numerze = [s for s in strony if any(n == c or c.endswith(n) and len(n) > 20 for n in s.numery for c in cyfry)]
    if po_numerze:
        return po_numerze, []
    pelne = [
        s
        for s in strony
        if s.slowa and (s.slowa <= slowa and max(map(len, s.slowa)) > 3 or len(s.zwarta) > 6 and s.zwarta in zwarty)
    ]
    # „Studio Urody” mieści się w „Studio Urody Ewa”: liczy się ta, która mówi najwięcej.
    pelne = [s for s in pelne if not any(s.slowa < x.slowa for x in pelne)]
    czesciowe = [s for s in strony if s not in pelne and len({x for x in s.slowa & slowa if len(x) > 2}) > 1]
    return pelne, czesciowe


# --- dopasowanie --------------------------------------------------------------------------------------------------------


def _zestaw(kwota: Decimal, otwarte: list[Pozycja]) -> list[Pozycja] | None:
    """Jedyny zestaw pozycji z dokładnie taką sumą. Kilka możliwych zestawów: None, bo to już zgadywanie."""
    if len(otwarte) > MAX_OTWARTYCH:
        return None
    znalezione: list[tuple[Pozycja, ...]] = []
    for ile in range(2, min(MAX_ZESTAW, len(otwarte)) + 1):
        for z in itertools.combinations(otwarte, ile):
            if sum((p.zostalo for p in z), ZERO) == kwota:
                znalezione.append(z)
                if len(znalezione) > 1:
                    return None
    return list(znalezione[0]) if znalezione else None


def _kolejno(pozycje: list[Pozycja]) -> list[Pozycja]:
    return sorted(pozycje, key=lambda p: (p.termin or p.data or date.min, p.wiersz.nr))


def _rozdziel(r: Ruch, pozycje: list[Pozycja]) -> list[tuple[Pozycja, Decimal]]:
    """Kwota przelewu na pozycje: najpierw korekty na minus, potem po kolei; nadwyżka zostaje przy ostatniej."""
    korekty = [p for p in pozycje if p.zostalo < 0 and p.kwota < 0]
    zwykle = [p for p in pozycje if p not in korekty]
    if r.kwota < 0 or not zwykle:
        zwykle, korekty = pozycje, []
    pula = r.kwota - sum((p.zostalo for p in korekty), ZERO)
    wynik = [(p, p.zostalo) for p in korekty]
    for i, p in enumerate(zwykle):
        ostatnia = i == len(zwykle) - 1
        znak = 1 if pula >= 0 else -1
        ile = pula if ostatnia else znak * max(min(abs(pula), max(znak * p.zostalo, ZERO)), ZERO)
        if ile:
            wynik.append((p, ile))
        pula -= ile
    return wynik


class _Dopasowanie:
    def __init__(self, w: Wynik, kolumny_kto: list[str]):
        self.w = w
        self.numery = [(p, n) for p in w.pozycje if p.numer and (n := _wzor_numeru(p.numer))]
        self.strony = _strony(w.pozycje, kolumny_kto)
        self.strona = {id(p): s for s in self.strony for p in s.pozycje}

    def przypisz(self, r: Ruch, pozycje: list[Pozycja], jak: str) -> None:
        podzial = _rozdziel(r, pozycje)
        for p, ile in podzial:
            p.wplaty.append((r, ile))
        self.w.trafione.append(Trafienie(r, podzial, jak))

    def do_sprawdzenia(self, r: Ruch, powod: str, moze: list[Pozycja]) -> None:
        self.w.sprawdz.append((r, powod, moze))
        for p in moze:
            p.sprawdz.append(r)

    def inna_waluta(self, r: Ruch, pozycje: list[Pozycja]) -> bool:
        return any(p.waluta and r.waluta and p.waluta != r.waluta for p in pozycje)

    def po_numerze(self, r: Ruch) -> bool:
        pewne, moze = _numery_w(r.tekst, self.numery)
        if not pewne and moze:  # numer niepewny, ale kwota albo strona go potwierdza
            pelne, _ = _czyj(r, self.strony)
            tej = [p for p in moze if self.strona.get(id(p)) in pelne] if len(pelne) == 1 else []
            zgodne = [p for p in (tej or moze) if p.zostalo == r.kwota]
            pewne = zgodne if len(zgodne) == 1 else tej if len(tej) == 1 else []
        if not pewne:
            return False
        if self.juz_bylo(r, pewne):
            return True
        if self.inna_waluta(r, pewne):
            self.do_sprawdzenia(r, f"przelew w {r.waluta}, a należność w innej walucie", pewne)
            return True
        if r.kwota < 0:  # pieniądze w drugą stronę: zwrot do korekty albo pomyłka
            if all(p.kwota < 0 for p in pewne):
                self.przypisz(r, pewne, "numer w tytule")
            else:
                self.do_sprawdzenia(r, "przelew w drugą stronę z tym numerem, np. zwrot", pewne)
            return True
        if all(p.kwota < 0 for p in pewne):
            self.do_sprawdzenia(r, "w tytule jest tylko numer korekty na minus", pewne)
            return True
        jak = "numer w tytule"
        reszta = r.kwota - sum((p.zostalo for p in pewne), ZERO)
        if reszta and (s := self.strona.get(id(pewne[0]))) and all(self.strona.get(id(p)) is s for p in pewne):
            tyle = [p for p in s.pozycje if p not in pewne and p.zostalo == reszta and p.kwota * reszta > 0]
            if len(tyle) == 1:
                pewne.append(tyle[0])
                jak = f"numer w tytule, a różnica to dokładnie {tyle[0].nazwa} tej samej strony"
        self.przypisz(r, pewne, jak)
        return True

    def juz_bylo(self, r: Ruch, pozycje: list[Pozycja]) -> bool:
        """Ten sam wyciąg podany drugi raz nie dolicza wpłat, które są już w pliku. „Zapłacone” wpisane przez człowieka
        bez daty to ta wpłata, a nie nadpłata; przy części bez daty nie wiadomo, więc przelew liczy się dalej."""

        def zapisana(p: Pozycja) -> bool:
            if p.wczesniej_data is None:
                return bool(p.wczesniej) and abs(p.wczesniej) >= abs(p.kwota)
            return bool(p.wczesniej) and r.data <= p.wczesniej_data

        if all(map(zapisana, pozycje)) and abs(r.kwota) <= abs(sum((p.wczesniej for p in pozycje), ZERO)):
            self.w.znane.append(r)
            return True
        return False

    def po_stronie(self, r: Ruch) -> None:
        if r.kwota < 0:
            return
        pelne, czesciowe = _czyj(r, self.strony)
        otwarte = [p for p in self.w.pozycje if p.zostalo > 0 and p.kwota > 0]
        if len(pelne) == 1:
            s = pelne[0]
            swoje = _kolejno([p for p in s.pozycje if p.zostalo and (p.zostalo > 0) == (p.kwota > 0)])
            wczesniejsze = [p for p in swoje if not p.data or p.data <= r.data]
            te_same = [p for p in wczesniejsze if p.zostalo == r.kwota]
            zestaw = None
            if not te_same and len(wczesniejsze) > 1:
                calosc = sum((p.zostalo for p in wczesniejsze), ZERO) == r.kwota
                zestaw = wczesniejsze if calosc else _zestaw(r.kwota, wczesniejsze)
            if (te_same or zestaw) and self.inna_waluta(r, te_same[:1] or zestaw or []):
                self.do_sprawdzenia(
                    r, f"przelew w {r.waluta}, a należność w innej walucie", te_same[:1] or zestaw or []
                )
            elif te_same:
                kolejna = f", najstarsza z {len(te_same)} na tę samą kwotę" if len(te_same) > 1 else ""
                self.przypisz(r, te_same[:1], "strona i kwota" + kolejna)
            elif zestaw:
                self.przypisz(r, zestaw, "strona i suma kilku pozycji")
            elif self.juz_bylo(r, [p for p in s.pozycje if p.wczesniej == r.kwota][:1] or s.pozycje):
                pass
            elif swoje:
                if len(wczesniejsze) == 1 and r.kwota < wczesniejsze[0].zostalo:
                    powod = "strona się zgadza, a kwota jest mniejsza; to może być część zapłaty"
                elif not wczesniejsze:
                    powod = "strona się zgadza, ale przelew jest sprzed wystawienia"
                else:
                    powod = "strona się zgadza, a kwota nie pasuje do żadnej pozycji ani ich sumy"
                self.do_sprawdzenia(r, powod, swoje[:4])
            else:
                self.w.bez_pary.append(r)
            return
        kandydaci = pelne or czesciowe
        z_kwota = [p for s in kandydaci for p in s.pozycje if p.zostalo == r.kwota and p.zostalo > 0]
        if z_kwota:
            powod = "kwota się zgadza, a nazwa tylko częściowo" if not pelne else "pasuje kilka osób albo firm"
            self.do_sprawdzenia(r, powod, z_kwota[:4])
            return
        ta_kwota = [p for p in otwarte if p.zostalo == r.kwota]
        if len(ta_kwota) == 1:
            self.do_sprawdzenia(r, "zgadza się tylko kwota; w przelewie nie ma numeru ani znanej nazwy", ta_kwota)
        else:
            self.w.bez_pary.append(r)


def dopasuj(
    pozycje: list[Pozycja],
    ruchy: list[Ruch],
    kolumny_kto: list[str],
    *,
    wydatki: bool = False,
    reczne: list[tuple[int, list[int]]] | None = None,
) -> Wynik:
    if wydatki:
        ruchy = [Ruch(r.nr, r.data, -r.kwota, r.waluta, r.tekst) for r in ruchy]
    ruchy = sorted(ruchy, key=lambda r: (r.data, r.nr))
    w = Wynik(pozycje, ruchy)
    d = _Dopasowanie(w, kolumny_kto)
    po_nr, wiersze = {r.nr: r for r in ruchy}, {p.wiersz.nr: p for p in pozycje}
    zalatwione: set[int] = set()
    for nr, do in reczne or []:
        if nr not in po_nr:
            raise BladPamieci(f"reczne: w wyciągu nie ma przelewu z wiersza {nr}; numery są w pliku z wpłatami")
        if zle := [x for x in do if x not in wiersze]:
            raise BladPamieci(f"reczne: na liście nie ma pozycji w wierszu {', '.join(map(str, zle))}")
        zalatwione.add(nr)
        if do:
            d.przypisz(po_nr[nr], [wiersze[x] for x in do], "wskazane ręcznie")
        else:
            w.bez_pary.append(po_nr[nr])
    reszta = [r for r in ruchy if r.nr not in zalatwione]
    reszta = [r for r in reszta if not d.po_numerze(r)]
    for r in reszta:
        d.po_stronie(r)
    return w


# --- należności z listy -------------------------------------------------------------------------------------------------

# „Zapłacone”, „opłacił 5.12”, ale nie „zapłacić do piątku”, „około 500” ani „zapłacona w części”.
_TAK = re.compile(r"^(tak|x|ok|v|zapl|(za|o)plac(on|il)\w*|(rozliczo|uregulowa)n\w*|paid)\b(?!.*\b(czes|polow|nie\b))")


def _suma(t: str) -> bool:
    """„Razem”, „Suma końcowa”, ale nie firma „Suma Sp. z o.o.”."""
    slowa = seria.klucz(t).split()
    return 0 < len(slowa) < 3 and slowa[0].rstrip(":") in porownanie._SUMY


def pozycje(
    lista: seria.Lista,
    wiersze: list[seria.Wiersz],
    kwota: str,
    numer: str,
    data: str,
    termin: str,
    waluta: str,
    opisy: dict[str, str],
) -> tuple[list[Pozycja], list[seria.Wiersz], list[str]]:
    """Pozycje do rozliczenia, wiersze z sumą i uwagi. Wpłaty zapisane wcześniej w kolumnach wyniku liczą się dalej."""
    sa = {seria.klucz(k) for k in lista.kolumny}
    kod = "" if seria.klucz(waluta) in sa else (kursy.waluta(waluta) or "") if waluta else ""
    if waluta and not kod and seria.klucz(waluta) not in sa:
        raise BladPamieci(f"waluta: „{waluta}” to ani kolumna z listy ({', '.join(lista.kolumny)}), ani kod, np. EUR")
    wynik, sumy, zle = [], [], []
    for w in wiersze:
        v, t = porownanie._wartosc(w, kwota)
        ile = kursy._kwota(v, t)
        nr = porownanie._wartosc(w, numer)[1] if numer else ""
        if any(map(_suma, [nr] if nr else w.teksty.values())):
            sumy.append(w)
            continue
        if ile is None:
            if t or nr:
                zle.append(w.nr)
            continue
        p = Pozycja(w, nr, ile.quantize(Decimal("0.01")))
        p.data = porownanie._data(*porownanie._wartosc(w, data)) if data else None
        p.termin = porownanie._data(*porownanie._wartosc(w, termin)) if termin else None
        p.waluta = kod or (kursy.waluta(porownanie._wartosc(w, waluta)[1]) or "" if waluta else "")
        bylo = kursy._kwota(*porownanie._wartosc(w, opisy["wplacono"])) if "wplacono" in opisy else None
        p.wczesniej_data = porownanie._data(*porownanie._wartosc(w, opisy["data"])) if "data" in opisy else None
        status = porownanie._wartosc(w, opisy["status"]) if "status" in opisy else (None, "")
        if bylo:
            p.wczesniej = bylo
        elif _TAK.match(seria.klucz(status[1])) or porownanie._data(*status):
            p.wczesniej = p.kwota
        wynik.append(p)
    uwagi = [f"W wierszach {seria._numery(zle)} nie ma kwoty, pomijam je."] if zle else []
    if not wynik:
        raise BladPamieci(f"na liście ({lista.skad}) w kolumnie „{kwota}” nie ma żadnej kwoty")
    return wynik, sumy, uwagi


# --- pliki --------------------------------------------------------------------------------------------------------------

_FORMATY = {"status": "General", "wplacono": "#,##0.00", "data": "dd\\.mm\\.yyyy", "zostalo": "#,##0.00"}


def _pole(p: Pozycja, co: str) -> Any:
    match co:
        case "status":
            return p.status
        case "wplacono":
            return p.wplacono
        case "data":
            return max((r.data for r, _ in p.wplaty), default=p.wczesniej_data)
    return p.zostalo


def wpisz(
    plik: Path, cel: Path, lista: seria.Lista, w: Wynik, sumy: list[seria.Wiersz], kwota: str, opisy: dict[str, str]
) -> list[str]:
    """Kopia pliku człowieka ze stanem wpłat; jego formuły i wygląd zostają."""
    try:
        s = zmiany_arkusza.Skoroszyt(plik)
    except zipfile.BadZipFile as e:
        raise BladPamieci(f"{plik.name}: tego pliku nie da się otworzyć jako Excel (uszkodzony albo z hasłem)") from e
    adres, formuly = zmiany_arkusza._adres, []
    with s.paczka:
        ark = s.arkusz(lista.arkusz)
        nowe = [co for co, n in opisy.items() if seria.klucz(n) not in lista.miejsca]
        miejsca = {co: lista.miejsca[seria.klucz(n)] for co, n in opisy.items() if co not in nowe}
        ostatnia, k_kwoty = max(lista.miejsca.values()), lista.miejsca[seria.klucz(kwota)]
        for i, co in enumerate(nowe, s.wolna_kolumna(ark, lista.naglowek, ostatnia, len(nowe))):
            miejsca[co] = i
            s.naglowek(ark, lista.naglowek, i, opisy[co], ostatnia)
            s.szerokosc(ark, i, {"status": 15, "data": 13}.get(co, 13))

        def jak_kwota(nr: int, co: str) -> str:
            """„1 230,00 zł” obok „1 230,00 zł”, a gdy kwota nie ma formatu, zwykłe dwa miejsca po przecinku."""
            c = ark.komorki.get((nr, k_kwoty))
            swoj = s._format(c.get("s")) if c is not None and co in ("wplacono", "zostalo") else "General"
            return _FORMATY[co] if swoj == "General" else swoj

        for p in w.pozycje:
            nr = p.wiersz.nr
            for co, k in miejsca.items():
                m = ark.pierwsza_ze_scalonej(nr, k)
                stara = s.wartosc(ark.komorki[m]) if m in ark.komorki else None
                if co in nowe:
                    s.wyglad(ark, *m, k_kwoty if co != "status" else ostatnia, jak_kwota(nr, co))
                elif isinstance(stara, str) and stara.startswith("="):
                    if co != "zostalo":
                        formuly.append(adres(*m))
                    continue
                elif co == "status" and stara not in (None, "") and not p.wplaty and not p.sprawdz:
                    continue  # to, co człowiek zapisał sam, zostaje
                elif stara in (None, "") and co != "status":
                    s.wyglad(ark, *m, k, _FORMATY[co], tylko_ogolny=True)
                v = _pole(p, co)
                zrodlo = ark.komorki.get((nr, k_kwoty))
                liczba = zrodlo is not None and not isinstance(s.wartosc(zrodlo), str)
                if zrodlo is not None and isinstance(f := s.wartosc(zrodlo), str) and f.startswith("="):
                    liczba = True
                if co == "zostalo" and liczba and "wplacono" in miejsca:
                    v = f"=ROUND({adres(nr, k_kwoty)}-{adres(nr, miejsca['wplacono'])},2)"
                s.ustaw(ark, *m, v)
                if co == "status":
                    s.tlo(ark, *m, TLA[p.status])
        for x in sumy:
            zrodlo = ark.komorki.get((x.nr, k_kwoty))
            for co in nowe:
                s.wyglad(ark, x.nr, miejsca[co], k_kwoty, jak_kwota(x.nr, co))
                f = kursy._suma_obok(s.wartosc(zrodlo), k_kwoty, miejsca[co]) if zrodlo is not None else None
                if f and co in ("wplacono", "zostalo"):
                    s.ustaw(ark, x.nr, miejsca[co], f)
        s.zapisz(cel)
    uwagi = list(s.uwagi)
    if formuly:
        uwagi.append(f"W {skrot(', '.join(formuly), 150)} były formuły człowieka, więc ich nie ruszałem.")
    return uwagi


def _wiersz_ruchu(r: Ruch) -> list[tuple[Any, str, dict]]:
    kw = {"num_format": "#,##0.00"}
    return [(r.nr, str(r.nr), {}), (r.data, "", {}), (r.kwota, pl.liczba(r.kwota), kw), (None, r.tekst, {})]


def zapisz_wplaty(cel: Path, w: Wynik, lista: seria.Lista | None, opisy: dict[str, str]) -> None:
    """Każdy przelew: z czym rozliczony i po czym poznany, co sprawdzić i co zostało bez pary. Gdy lista nie jest
    Excelem, pierwszy arkusz to ona ze stanem wpłat."""
    pis = porownanie._Pisarz(cel)
    kw = {"num_format": "#,##0.00"}
    if lista is not None:
        nowe = {seria.klucz(n) for n in opisy.values()}
        kolumny = [k for k in lista.kolumny if seria.klucz(k) not in nowe]
        wiersze = []
        for p in w.pozycje:
            r = [(*porownanie._wartosc(p.wiersz, k), {}) for k in kolumny]
            for co in opisy:
                v = _pole(p, co)
                styl = {"bg_color": "#" + TLA[p.status]} if co == "status" else kw if isinstance(v, Decimal) else {}
                r.append((v, seria.tekst(v, "#,##0.00"), styl))
            wiersze.append(r)
        pis.arkusz("Lista", [*kolumny, *opisy.values()], wiersze)
    nazwy = ["Wiersz wyciągu", "Data", "Kwota", "Przelew"]
    rozliczone = [
        [
            *_wiersz_ruchu(t.ruch),
            (None, "; ".join(f"{p.nazwa}: {pl.liczba(k)}" for p, k in t.pozycje), {}),
            (None, t.jak, {}),
        ]
        for t in sorted(w.trafione, key=lambda t: (t.ruch.data, t.ruch.nr))
    ]
    if rozliczone:
        pis.arkusz("Rozliczone", [*nazwy, "Z czym", "Po czym poznane"], rozliczone)
    if w.sprawdz:
        pis.arkusz(
            "Do sprawdzenia",
            [*nazwy, "Dlaczego", "Może pasować"],
            [
                [
                    *_wiersz_ruchu(r),
                    (None, powod, {}),
                    (None, "; ".join(f"{p.nazwa} (wiersz {p.wiersz.nr}): {pl.liczba(p.zostalo)}" for p in moze), {}),
                ]
                for r, powod, moze in w.sprawdz
            ],
        )
    if w.bez_pary:
        pis.arkusz("Bez pary", nazwy, [_wiersz_ruchu(r) for r in w.bez_pary])
    if w.znane:
        pis.arkusz("Rozliczone wcześniej", nazwy, [_wiersz_ruchu(r) for r in w.znane])
    if not (rozliczone or w.sprawdz or w.bez_pary or w.znane or lista is not None):
        pis.arkusz("Rozliczone", nazwy, [])
    pis.wb.close()


# --- odpowiedź ----------------------------------------------------------------------------------------------------------


def _razem(kwoty: list[tuple[Decimal, str]]) -> str:
    sumy: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for k, waluta in kwoty:
        sumy[waluta or "PLN"] += k
    return " + ".join(kursy.pieniadze(k, w) for w, k in sumy.items()) or "0,00 zł"


def podsumuj(w: Wynik, na_dzien: date | None, ile: int = 12) -> str:
    grupy: dict[str, list[Pozycja]] = defaultdict(list)
    for p in w.pozycje:
        grupy[p.status].append(p)
    zdania = []
    for s in (ZAPLACONE, CZESC, NADPLATA, SPRAWDZ, BRAK, KOREKTA):
        if g := grupy.get(s):
            co = "" if s == ZAPLACONE else ", nadwyżka " if s == NADPLATA else ", zostało "
            suma = _razem(
                [(abs(p.kwota if s == ZAPLACONE else p.zostalo), p.waluta) for p in g if p.kwota >= 0 or s == KOREKTA]
            )
            zdania.append(f"{s}: {len(g)}{co or ' na '}{suma}")
    t = "Pozycje: " + "; ".join(zdania) + "."
    for s, tytul in ((CZESC, "Częściowo"), (NADPLATA, "Nadpłaty"), (BRAK, "Bez wpłaty")):
        g = sorted(grupy.get(s, []), key=lambda p: (p.termin or p.data or date.max, -p.zostalo))
        if g:
            t += f" {tytul}: " + "; ".join(_opis(p, na_dzien) for p in g[:ile])
            t += f" i {len(g) - ile} dalszych." if len(g) > ile else "."
    if w.sprawdz:
        t += " Do sprawdzenia przelewy: " + "; ".join(
            f"wiersz {r.nr}, {r.data:%d.%m.%Y}, {pl.liczba(r.kwota)}, „{skrot(r.tekst, 60)}”: {powod}"
            + (f" (może {', '.join(f'{p.nazwa}, wiersz {p.wiersz.nr}' for p in moze[:3])})" if moze else "")
            for r, powod, moze in w.sprawdz[:ile]
        )
        t += f" i {len(w.sprawdz) - ile} dalszych." if len(w.sprawdz) > ile else "."
    if w.bez_pary:
        t += f" Przelewy bez pary na liście: {len(w.bez_pary)} na {_razem([(r.kwota, r.waluta) for r in w.bez_pary])}."
    if w.znane:
        t += f" Już rozliczone wcześniej, nie doliczam drugi raz: {len(w.znane)}"
        t += " (lista w arkuszu „Rozliczone wcześniej”; gdy któryś jest nową wpłatą, podaj go w reczne)."
    return t


def _opis(p: Pozycja, na_dzien: date | None) -> str:
    kto = f" {skrot(p.kto, 40)}" if p.kto and p.kto != p.nazwa else ""
    po = ""
    if na_dzien and p.termin and p.termin < na_dzien and p.zostalo > 0:
        po = f", termin minął {p.termin:%d.%m.%Y}"
    return f"{p.nazwa}{kto} {pl.liczba(abs(p.zostalo))}{po}"
