"""Karta klienta: kontakt, wpłaty, następny krok i ustalenia złożone z tego, co Kamil już wie. Bez modelu i formularzy.

Skąd to jest: wpisy w pamięci o tym kliencie i wiersze list, które widać w tym miejscu, a kontakt także z plików, które
Kamil niedawno czytał dla tej osoby (`kontakt_z_plikow`). Listę człowiek układa po swojemu,
więc znaczenie kolumny poznajemy po jej typie i nazwie. Gdy nie jest pewne, wiersz pokazujemy tak, jak stoi na liście,
a kwota nie wchodzi do sumy: lepiej mniej niż źle.

Do jednej karty wiersze trafiają po całej nazwie w kolumnie z klientem („Nowak” to nie „Nowak Transport”). Tylko tam,
gdzie lista nie ma takiej kolumny, liczy się nazwa w treści, w dowolnej odmianie (`o_kliencie.Szukany`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import select

from openkamil import listy, pamiec, pamiec_encje, pamiec_tekst, seria
from openkamil.db import sesja
from openkamil.db.modele import FaktEncja, WierszListy
from openkamil.o_kliencie import Szukany, _zbite, bez_formy, szukany
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce

if TYPE_CHECKING:
    from openkamil.kontakt_z_plikow import ZPliku

RODZAJE = ("klient", "kontrahent")
MAX_KLIENTOW = 5000
MAX_KONTAKTOW = 3  # jednego rodzaju
MAX_WIEDZY = 12
MAX_ZROBIONYCH = 5
MAX_WIERSZY = 5  # z jednej zwykłej listy
MAX_WPLAT = 50

# --- znaczenie kolumn i wartości --------------------------------------------------------------------------------------
_KLIENT = re.compile(
    r"^(nazwa )?(klient|kontrahent|nabywc|odbiorc|zamawiajac|pacjent|firm[ay]\b|client|customer|company|account)"
)
_NIE_NAZWA = re.compile(r"nip|mail|tel|adres|status|typ|rodzaj|type|id\b")
_NASZ = re.compile(r"opiekun|prowadz|handlow|odpowiedzial|^kto\b|autor|owner|assign|sales|manager")
_OSOBA = re.compile(r"kontakt|osoba|contact")
_TELEFON = re.compile(r"\btel|komork|phone|mobile")
_NIP = re.compile(r"\bnip\b|\bvat (id|no|number)|\btax id")
_ADRES = re.compile(r"^(adres|address)(?!.*(mail|www|stron))")
_NUMER = re.compile(r"faktur|numer|\bnr\b|dokument|rachun|invoice|number")
_KWOTA = re.compile(r"do zaplaty|brutto|total|gross")
_ZOSTALO = re.compile(r"^(zostalo|pozostal|saldo|niedoplat|remaining|balance|outstanding)")
_WPLACONO = re.compile(r"^(wplacono|zaplacono|wplat|oplacono|paid|amount paid)")
_PLATNOSC = re.compile(r"zaplac|oplac|rozlicz|wplat|platnos|paid|payment")
_STATUS = re.compile(r"status|stan\b|etap|state|stage")
_TERMIN = re.compile(r"termin|platnos|do kiedy|do dnia|due|deadline")
_WALUTA = re.compile(r"walut|currency")
_KROK = re.compile(r"(nastepn|kolejn|dalsz)\w* krok|co dalej|next (step|action)")
_KIEDY_KROK = re.compile(r"nastepn|kolejn|kontakt|next|follow")
_ZROBIONE = re.compile(r"^(zrobion|gotow|zalatwion|zakonczon|wykonan|zamknie|done|complete|closed)")
_SPRAWA = re.compile(r"zadani|spraw|temat|tytul|\bco\b|ustaleni|opis|tresc|task|title|subject|what")
_KTO = re.compile(r"^kto\b|osoba|odpowiedzial|opiekun|prowadz|who|owner|assign")
_KOSZTY = re.compile(r"koszt|wydat|zakup|dostawc|expens|cost|purchas|supplier|vendor|\bbills")

_ROZLICZENIA = re.compile(r"faktur|rozlicz|nalezn|platnos|wplat|invoic|payment|receivabl|billing")

_CZESC = re.compile(r"czesc|partial|partly")
_NIE = re.compile(
    r"\bnie ?(za|o|roz)|niezapl|nieopl|nierozl|\bnie\b|brak|do zaplaty|zaleg|po terminie|wystawion|wyslan|oczek|czeka|"
    r"unpaid|not paid|overdue|\bdue|open|issued|\bsent|pending|\bno\b"
)
_TAK = re.compile(r"zaplac|oplac|rozlicz|nadplat|wplynel|\btak\b|\bpaid|settled|\byes\b")
_ANULOWANE = re.compile(r"anulow|storn|szkic|cancel|\bvoid|draft|odrzuc")
_KONIEC = re.compile(
    r"^(zrobion|gotow|zalatw|zakoncz|zamkni|wykonan|anulow|przegran|wygran|done|closed|complete|cancel|won|lost)"
)

_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NUMER_TEL = re.compile(r"(?<![\d.,/-])(?:(?:\+|00)\d{2}[ -]?)?\d{3}[ -]?\d{3}[ -]?\d{3}(?![\d/-])")
_NUMER_NIP = re.compile(
    r"\bnip\W{0,3}((?:pl)?\d{3}[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}|(?:pl)?\d{3}[ -]?\d{2}[ -]?\d{2}[ -]?\d{3})\b", re.I
)
_ISO = re.compile(r"^[A-Z]{3}$")
_BEZ_NAZWY = {"brak", "nieznany", "nieznana", "none", "unknown", "test", "inne", "other"}


def _dzien(v: object) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _liczba(v: object) -> Decimal | None:
    try:
        return Decimal(str(v)) if v not in (None, "") and not isinstance(v, bool) else None
    except InvalidOperation:
        return None


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


Placone = Literal["tak", "nie", "czesc", "anulowane"]


def placone(v: object) -> Placone | None:
    """Czy wartość pola mówi, że zapłacono. None: to nie jest o płaceniu albo nie wiadomo."""
    t = seria.klucz(v)
    for wzor, wynik in ((_ANULOWANE, "anulowane"), (_CZESC, "czesc"), (_NIE, "nie"), (_TAK, "tak")):
        if wzor.search(t):
            return wynik
    return None


@dataclass(frozen=True)
class Role:
    """Która kolumna listy co znaczy. Pusty tekst: nie ma takiej."""

    klient: str = ""
    kwota: str = ""
    numer: str = ""
    termin: str = ""
    zostalo: str = ""
    wplacono: str = ""
    zaplacono: str = ""  # tak/nie, wybór albo data wpłaty
    waluta: str = ""
    krok: str = ""
    kiedy_krok: str = ""
    zrobione: str = ""
    sprawa: str = ""
    kto: str = ""
    platnosci: bool = False
    zadania: bool = False


def role(w: listy.Widok) -> Role:
    ks = [(k, seria.klucz(k.nazwa)) for k in w.kolumny]
    wziete: set[str] = set()
    o_czym = seria.klucz(f"{w.nazwa} {w.opis}")

    def ta(wzor: re.Pattern[str], *typy: str, bez: re.Pattern[str] | None = None) -> str:
        for k, n in ks:
            if k.nazwa not in wziete and (not typy or k.typ in typy) and wzor.search(n) and not (bez and bez.search(n)):
                wziete.add(k.nazwa)
                return k.nazwa
        return ""

    klient = ta(_KLIENT, "tekst", "wybor", bez=_NIE_NAZWA)
    zostalo = ta(_ZOSTALO, "kwota", "liczba")
    wplacono = ta(_WPLACONO, "kwota", "liczba")
    kwota = ta(_KWOTA, "kwota") or next((k.nazwa for k, _ in ks if k.typ == "kwota" and k.nazwa not in wziete), "")
    wziete.add(kwota)
    zaplacono = ta(_PLATNOSC, "tak_nie") or ta(
        re.compile(f"status.*({_PLATNOSC.pattern})|^({_PLATNOSC.pattern})"),
        "tekst",
        "wybor",
        bez=re.compile("termin|sposob|metod|method"),
    )
    if not zaplacono:
        zaplacono = next(
            (
                k.nazwa
                for k, n in ks
                if k.typ == "wybor" and _STATUS.search(n) and any(placone(o) == "tak" and _PLATNOSC.search(seria.klucz(o)) for o in k.opcje)
            ),
            "",
        ) or ta(re.compile(r"(data|dzien|date).*(wplat|zaplat|payment)|^(zaplacono|paid)"), "data", bez=re.compile("termin|due"))  # fmt: skip
        # Status wpisywany ręcznie: co znaczy, mówi dopiero wiersz. Liczy się tylko tam, gdzie widać, że to rozliczenia.
        if not zaplacono and kwota and (zostalo or wplacono or _ROZLICZENIA.search(o_czym)):
            zaplacono = next((k.nazwa for k, n in ks if k.typ in ("tekst", "wybor") and _STATUS.search(n)), "")
        wziete.add(zaplacono)
    krok = ta(_KROK, "tekst", "wybor")
    kiedy_krok = ta(_KIEDY_KROK, "data") if krok else ""
    zrobione = ta(_ZROBIONE, "tak_nie") or next(
        (k.nazwa for k, n in ks if k.typ == "wybor" and _STATUS.search(n) and any(_KONIEC.match(seria.klucz(o)) for o in k.opcje)), ""
    )  # fmt: skip
    termin = ta(_TERMIN, "data")
    platnosci = bool(kwota and (zostalo or wplacono or zaplacono)) and not _KOSZTY.search(o_czym)
    sprawa = ta(_SPRAWA, "tekst")
    if not sprawa:
        sprawa = next(
            (
                k.nazwa
                for k, n in ks
                if k.typ == "tekst" and k.nazwa not in wziete and not _KTO.search(n) and not _OSOBA.search(n)
            ),
            "",
        )
    return Role(
        klient=klient,
        kwota=kwota,
        numer=ta(_NUMER, "tekst", "liczba", bez=_NIP),
        termin=termin,
        zostalo=zostalo,
        wplacono=wplacono,
        zaplacono=zaplacono,
        waluta=ta(_WALUTA, "tekst", "wybor"),
        krok=krok,
        kiedy_krok=kiedy_krok,
        zrobione=zrobione,
        sprawa=sprawa,
        kto=ta(_KTO, "tekst", "wybor"),
        platnosci=platnosci,
        zadania=not platnosci and not kwota and bool(zrobione and sprawa),
    )


# --- to, co widać na karcie --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Skad:
    rodzaj: Literal["pamiec", "lista"]
    id: int  # numer wpisu w pamięci albo listy
    nazwa: str = ""  # nazwa listy
    wiersz: int | None = None
    prywatne: bool = False


@dataclass(frozen=True)
class Kontakt:
    rodzaj: Literal["osoba", "email", "telefon", "nip", "adres"]
    wartosc: str
    skad: Skad


@dataclass(frozen=True)
class Krok:
    tekst: str
    skad: Skad
    termin: date | None = None
    kto: str = ""
    zrobione: bool = False
    zmieniono: datetime | None = None
    # Czym odhaczyć w liście: kolumna, wartość „zrobione” i to, co stoi tam teraz. Puste: nie da się jednym kliknięciem.
    kolumna: str = ""
    gotowe: str | bool | None = None
    teraz: str | bool | None = None


@dataclass(frozen=True)
class Wplata:
    nazwa: str
    kwota: Decimal
    zostalo: Decimal | None  # None: z listy nie wynika, ile zostało
    termin: date | None
    waluta: str
    skad: Skad
    zmieniono: datetime

    def po_terminie(self, dzis: date) -> bool:
        return bool(self.zostalo and self.zostalo > 0 and self.termin and self.termin < dzis)


@dataclass(frozen=True)
class Suma:
    waluta: str
    zostalo: Decimal
    po_terminie: Decimal
    zaplacono: Decimal


@dataclass(frozen=True)
class Wiedza:
    tekst: str
    zmieniono: datetime
    skad: Skad


@dataclass(frozen=True)
class ZListy:
    skad: Skad
    razem: int
    wiersze: tuple[tuple[int, tuple[tuple[listy.Kolumna, Any], ...]], ...]


@dataclass
class Karta:
    nazwa: str
    znany: bool = False  # Kamil ma go w pamięci albo na liście, choćby samą nazwę
    tez: tuple[str, ...] = ()
    opis: str = ""
    kontakt: list[Kontakt] = field(default_factory=list)
    kroki: list[Krok] = field(default_factory=list)  # otwarte, najbliższy pierwszy
    zrobione: list[Krok] = field(default_factory=list)
    wplaty: list[Wplata] = field(default_factory=list)  # najpierw niezapłacone
    sumy: list[Suma] = field(default_factory=list)
    bez_statusu: int = 0  # tyle wpłat nie weszło do sumy, bo nie wiadomo, czy są zapłacone
    wiedza: list[Wiedza] = field(default_factory=list)
    inne: list[ZListy] = field(default_factory=list)
    z_plikow: list[ZPliku] = field(default_factory=list)  # kontakt, każdy wpis osobno, z nazwą pliku

    @property
    def pusta(self) -> bool:
        co = (self.opis, self.kontakt, self.kroki, self.zrobione, self.wplaty, self.wiedza, self.inne, self.z_plikow)
        return not any(co)


@dataclass(frozen=True)
class Klient:
    nazwa: str
    po_terminie: bool


# --- odczyt list ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Wiersz:
    nr: int
    pola: dict[str, Any]
    zmieniono: datetime


def _wczytaj(widoki: Iterable[listy.Widok]) -> dict[int, list[_Wiersz]]:
    """Wiersze naraz ze wszystkich list, ostatnio zmienione pierwsze."""
    wynik: dict[int, list[_Wiersz]] = {w.id: [] for w in widoki}
    if wynik:
        with sesja() as s:
            q = select(WierszListy.lista, WierszListy.nr, WierszListy.dane, WierszListy.zmieniono)
            q = q.where(WierszListy.lista.in_(wynik)).order_by(WierszListy.zmieniono.desc(), WierszListy.nr.desc())
            for lista, nr, dane, zm in s.execute(q):
                wynik[lista].append(_Wiersz(nr, json.loads(dane), _utc(zm)))
    return wynik


def _klucz(nazwa: object) -> str:
    """Ten sam klient: bez wielkości liter, ogonków, znaków i formy prawnej."""
    return _zbite(bez_formy(" ".join(str(nazwa or "").split())))


def _odmiana(nazwa: object) -> tuple[str, ...]:
    """„Hurtowni Demo” i „Hurtownia Demo” mają ją tę samą."""
    return tuple(pamiec_tekst.rdzen(x) for x in pamiec_tekst.slowa(bez_formy(str(nazwa or ""))))


def _bez_nazw(teksty: Iterable[str | None], nazwy: Iterable[Szukany]) -> str:
    """Tekst bez podanych nazw, w dowolnej odmianie: zostaje to, co nie jest o tamtych firmach."""
    slowa = pamiec_tekst.slowa(" ".join(t for t in teksty if t))
    for n in nazwy:
        ile = len(pamiec_tekst.slowa(n.nazwy[0]))
        i = 0
        while i + ile <= len(slowa):
            if n.w(" ".join(slowa[i : i + ile])):
                slowa[i : i + ile] = ["|"]
            i += 1
    return " ".join(slowa)


def _nazwa(v: object) -> str:
    n = " ".join(str(v or "").split())
    k = _klucz(n)
    return n if len(k) >= 2 and not k.isdigit() and k not in _BEZ_NAZWY else ""


def _skad(w: listy.Widok, nr: int | None = None) -> Skad:
    return Skad("lista", w.id, w.nazwa, nr, w.zakres == "osoba")


def _wplata(w: listy.Widok, r: Role, x: _Wiersz) -> Wplata | None:
    kwota = _liczba(x.pola.get(r.kwota))
    if kwota is None:
        return None
    k = next((k for k in w.kolumny if k.nazwa == r.zaplacono), None)
    stan: Placone | None = None
    if k is not None:
        v = x.pola.get(k.nazwa)
        if k.typ in ("tak_nie", "data"):
            stan = "tak" if v else "nie"
        elif v:
            stan = placone(v)
    if stan == "anulowane":
        return None
    zostalo, wplacono = _liczba(x.pola.get(r.zostalo)), _liczba(x.pola.get(r.wplacono))
    if zostalo is None:
        if stan == "tak":
            zostalo = Decimal(0)
        elif wplacono is not None:
            zostalo = kwota - wplacono
        elif stan == "nie" or (r.wplacono and not r.zaplacono):
            zostalo = kwota
    waluta = str(x.pola.get(r.waluta) or "").strip().upper()
    if not _ISO.match(waluta):
        waluta = next((t for t in re.findall(r"\b[A-Z]{3}\b", r.kwota) if t != "VAT"), "PLN")
    nazwa = str(x.pola.get(r.numer) or x.pola.get(r.sprawa) or "")
    return Wplata(nazwa, kwota, zostalo, _dzien(x.pola.get(r.termin)), waluta, _skad(w, x.nr), x.zmieniono)


def _krok(w: listy.Widok, r: Role, x: _Wiersz) -> Krok | None:
    k = next((k for k in w.kolumny if k.nazwa == r.zrobione), None)
    teraz = x.pola.get(r.zrobione) if k else None
    zrobione = bool(teraz) if k and k.typ == "tak_nie" else bool(teraz and _KONIEC.match(seria.klucz(teraz)))
    if r.krok:
        tekst, termin = x.pola.get(r.krok), x.pola.get(r.kiedy_krok) or x.pola.get(r.termin)
    elif r.zadania or (r.termin and r.zrobione and not r.platnosci):
        tekst, termin = x.pola.get(r.sprawa), x.pola.get(r.termin)
    else:
        return None
    if not tekst:
        return None
    kto = str(x.pola.get(r.kto) or "")
    if not r.zadania:  # „wygrana” kończy całą sprawę, a nie ten krok: tego nie odhaczamy jednym kliknięciem
        return Krok(str(tekst), _skad(w, x.nr), _dzien(termin), kto, zrobione, x.zmieniono)
    gotowe: str | bool = True if k.typ == "tak_nie" else next(o for o in k.opcje if _KONIEC.match(seria.klucz(o)))
    return Krok(str(tekst), _skad(w, x.nr), _dzien(termin), kto, zrobione, x.zmieniono, k.nazwa, gotowe, teraz)


def _wplaty(k: Karta, wszystkie: list[Wplata], dzis: date) -> None:
    """Ta sama faktura na dwóch listach liczy się raz: ważniejszy jest świeższy wiersz."""
    znane: dict[object, Wplata] = {}
    for x in sorted(wszystkie, key=lambda x: x.zmieniono, reverse=True):
        numer = _zbite(x.nazwa)
        jaka = (numer, x.kwota) if any(c.isdigit() for c in numer) else (x.skad.id, x.skad.wiersz)
        znane.setdefault(jaka, x)
    k.wplaty = sorted(
        znane.values(),
        key=lambda x: (x.zostalo is not None and x.zostalo <= 0, x.termin or date.max, -x.zmieniono.timestamp()),
    )
    k.bez_statusu = sum(x.zostalo is None for x in k.wplaty)
    for waluta in dict.fromkeys(x.waluta for x in k.wplaty):
        moje = [x for x in k.wplaty if x.waluta == waluta and x.zostalo is not None]
        if moje:
            po = sum((x.zostalo for x in moje if x.po_terminie(dzis)), Decimal(0))
            ile = sum((x.zostalo for x in moje), Decimal(0))
            k.sumy.append(Suma(waluta, ile, po, sum((x.kwota for x in moje), Decimal(0)) - ile))


# --- kontakt ----------------------------------------------------------------------------------------------------------
def _jaki(rodzaj: str, v: str) -> str:
    """Ten sam numer albo adres w innym zapisie."""
    return re.sub(r"\D", "", v)[-9:] if rodzaj == "telefon" else v.casefold() if rodzaj == "email" else _zbite(v)


def rodzaj_kontaktu(kolumna: str, v: str) -> str | None:
    """Czym jest wartość z tej kolumny (`seria.klucz` jej nazwy). None: to nie kontakt do klienta."""
    if _NASZ.search(kolumna):
        return None
    if _MAIL.fullmatch(v.strip()):
        return "email"
    if _TELEFON.search(kolumna) and len(re.sub(r"\D", "", v)) >= 7:
        return "telefon"
    if _NIP.search(kolumna):
        return "nip"
    if _ADRES.search(kolumna) and "@" not in v:
        return "adres"
    if _OSOBA.search(kolumna) and _NUMER_TEL.fullmatch(v.strip()):  # „Kontakt: 600 700 800”
        return "telefon"
    return "osoba" if _OSOBA.search(kolumna) and re.search(r"[^\W\d]", v) and len(v) <= 80 else None


class _Kontakty:
    def __init__(self) -> None:
        self.wpisy: dict[tuple[str, str], Kontakt] = {}

    def dodaj(self, rodzaj: Any, wartosc: object, skad: Skad) -> None:
        v = " ".join(str(wartosc or "").split()).rstrip(".,;")
        if not v or len(v) > 160:
            return
        self.wpisy.setdefault((rodzaj, _jaki(rodzaj, v)), Kontakt(rodzaj, v, skad))

    def z_wiersza(self, w: listy.Widok, x: _Wiersz, klient: str) -> set[str]:
        """Zwraca nazwy kolumn, które weszły do kontaktu."""
        uzyte = set()
        for k in w.kolumny:
            v = x.pola.get(k.nazwa)
            if k.nazwa == klient or not isinstance(v, str) or k.typ not in ("tekst", "liczba"):
                continue
            if rodzaj := rodzaj_kontaktu(seria.klucz(k.nazwa), v):
                self.dodaj(rodzaj, v, _skad(w, x.nr))
                uzyte.add(k.nazwa)
        return uzyte

    def z_tekstu(self, t: str, skad: Skad) -> None:
        for v in _MAIL.findall(t):
            self.dodaj("email", v, skad)
        for m in _NUMER_NIP.finditer(t):
            self.dodaj("nip", m[1], skad)
        if re.search(r"\btel|zadzwo|dzwoni|kom[oó]r|numer|phone|call|mobile", t, re.I):
            for v in _NUMER_TEL.findall(_NUMER_NIP.sub("", t)):
                self.dodaj("telefon", v, skad)

    def lista(self) -> list[Kontakt]:
        wynik = []
        for rodzaj in ("osoba", "telefon", "email", "adres", "nip"):
            wynik += [k for k in self.wpisy.values() if k.rodzaj == rodzaj][:MAX_KONTAKTOW]
        return wynik


# --- całość -----------------------------------------------------------------------------------------------------------
def _encja(encje: Iterable[pamiec_encje.WidokEncji], nazwa: str) -> pamiec_encje.WidokEncji | None:
    """Po całej nazwie albo innym zapisie, nie po podobieństwie: karta nie może pomylić dwóch firm."""
    k = _klucz(nazwa)
    pasuja = [e for e in encje if k in {_klucz(n) for n in (e.nazwa, *e.aliasy)}]
    return min(pasuja, key=lambda e: (e.rodzaj not in RODZAJE, _klucz(e.nazwa) != k), default=None)


def _kolejnosc(k: Krok) -> tuple:
    return (k.termin or date.max, k.skad.rodzaj != "lista", -(k.zmieniono.timestamp() if k.zmieniono else 0))


def _czytane(g: Gdzie):  # noqa: ANN202
    from openkamil import kontakt_z_plikow

    return kontakt_z_plikow.Czytane(g.osoba)


def karta(
    g: Gdzie,
    nazwa: str,
    dzis: date,
    miejsce: Miejsce | None = None,
    *,
    kogo: Szukany | None = None,
    encja: pamiec_encje.WidokEncji | None = None,
    prywatnie: bool = True,
) -> Karta:
    """`prywatnie`: kartę przeczyta tylko ta osoba. Na kanale osobiste wpisy i osobiste listy na nią nie wchodzą."""
    wolno = (lambda zakres: True) if prywatnie else (lambda zakres: zakres != "osoba")
    encje = [e for e in pamiec_encje.encje(g) if wolno(e.zakres)]
    encja = encja or _encja(encje, nazwa)
    kogo = kogo or szukany(encja, nazwa)
    klucze = {_klucz(n) for n in kogo.nazwy}
    k = Karta(encja.nazwa if encja else nazwa)
    if encja:
        k.opis = encja.opis
        k.tez = tuple(a for a in encja.aliasy if _klucz(a) != _klucz(encja.nazwa) and "@" not in a)

    widoki = [w for w in listy.moje(g, miejsce) if w.wierszy and wolno(w.zakres)]
    role_ = {w.id: role(w) for w in widoki}
    wiersze = _wczytaj(widoki)
    na_listach: dict[str, str] = {}
    for w in widoki:
        for x in wiersze[w.id] if role_[w.id].klient else ():
            if n := _nazwa(x.pola.get(role_[w.id].klient)):
                na_listach.setdefault(_klucz(n), n)
    czytane = _czytane(g) if prywatnie else None
    na_listach |= {z: n for z, n in czytane.nazwy().items() if z not in na_listach} if czytane else {}
    if encja is None and not klucze & na_listach.keys():  # Kamil pyta słowami człowieka: „co z Hurtownią Demo”
        klucze |= {z for z, n in na_listach.items() if _odmiana(n) in {_odmiana(x) for x in kogo.nazwy}}
    if encja is None:  # pisownia z listy, nie z pytania
        k.nazwa = next((na_listach[z] for z in klucze if z in na_listach), nazwa)
    k.znany = encja is not None or bool(klucze & na_listach.keys())
    # „Nowak” pada też w „Nowak Transport”. Wolny tekst z dłuższą, znaną nazwą jest o tamtej firmie.
    znane = {e.nazwa for e in encje} | set(na_listach.values())
    dluzsze = [
        Szukany((bez_formy(n),)) for n in znane if (z := _klucz(n)) not in klucze and any(a in z for a in klucze)
    ]

    def o_nim(*t: str | None) -> bool:
        return kogo.w(*t) and (not any(d.w(*t) for d in dluzsze) or kogo.w(_bez_nazw(t, dluzsze)))

    kontakty, wplaty, kroki = _Kontakty(), [], []
    for w in widoki:
        r = role_[w.id]
        if r.klient:
            moje = [x for x in wiersze[w.id] if _klucz(x.pola.get(r.klient)) in klucze]
        elif o_nim(w.nazwa):
            moje = wiersze[w.id]  # cała lista jest o tym kliencie
        else:
            moje = [x for x in wiersze[w.id] if o_nim(*(v for v in x.pola.values() if isinstance(v, str)))]
        zwykle = []
        for x in moje:
            uzyte = {r.klient} | kontakty.z_wiersza(w, x, r.klient)
            if krok := _krok(w, r, x):
                kroki.append(krok)
                uzyte |= {r.krok, r.kiedy_krok}
            if r.platnosci:
                if wp := _wplata(w, r, x):
                    wplaty.append(wp)
            elif not r.zadania:
                pola = tuple(
                    (c, v) for c in w.kolumny if c.nazwa not in uzyte and (v := x.pola.get(c.nazwa)) is not None
                )
                if pola:
                    zwykle.append((x.nr, pola))
        if zwykle:
            k.inne.append(ZListy(_skad(w), len(zwykle), tuple(zwykle[:MAX_WIERSZY])))
    _wplaty(k, wplaty, dzis)

    polaczone = {f.id for f in pamiec_encje.o_encji(g, encja.nazwa).fakty} if encja else set()
    for f in pamiec.fakty(g):
        # Pamięć łączy fakt także po samej nazwie w treści, więc „Nowak Transport” bywa podpięty pod „Nowak”.
        inny = kogo.w(f.tekst, f.temat) and not o_nim(f.tekst, f.temat)
        if not wolno(f.zakres) or inny or not (f.id in polaczone or o_nim(f.tekst, f.temat)):
            continue
        skad = Skad("pamiec", f.id, prywatne=f.zakres == "osoba")
        if f.rodzaj == "ustalenie":
            termin = _utc(f.termin).date() if f.termin else None
            kroki.append(Krok(f.tekst, skad, termin, f.kto_obiecal or "", f.zrobione, _utc(f.zmieniono)))
        elif f.rodzaj in ("fakt", "preferencja"):
            k.wiedza.append(Wiedza(f.tekst, _utc(f.zmieniono), skad))
            kontakty.z_tekstu(f.tekst, skad)
    del k.wiedza[MAX_WIEDZY:]
    k.kontakt = kontakty.lista()
    k.z_plikow = czytane.o_kliencie(sorted(klucze), k.kontakt) if czytane else []
    k.kroki = sorted((x for x in kroki if not x.zrobione), key=_kolejnosc)
    k.zrobione = sorted((x for x in kroki if x.zrobione), key=lambda x: x.zmieniono, reverse=True)[:MAX_ZROBIONYCH]
    return k


def klienci(g: Gdzie, dzis: date) -> list[Klient]:
    """Każdy, o kim jest karta: klienci z pamięci i z list, które mają kolumnę z klientem."""
    encje = pamiec_encje.encje(g)
    ktora: dict[str, str] = {}  # inny zapis → klucz klienta
    nazwy: dict[str, str] = {}
    po_encji: dict[int, str] = {}
    for e in encje:
        if e.rodzaj in RODZAJE and _nazwa(e.nazwa):
            glowny = ktora.setdefault(_klucz(e.nazwa), _klucz(e.nazwa))
            nazwy.setdefault(glowny, e.nazwa)
            po_encji[e.id] = glowny
            for a in e.aliasy:
                ktora.setdefault(_klucz(a), glowny)
    widoki = [(w, r) for w in listy.moje(g) if w.wierszy and (r := role(w)).klient]
    wiersze = _wczytaj(w for w, _ in widoki)
    karty: dict[str, Karta] = {}
    wplaty: dict[str, list[Wplata]] = {}
    spoznione: set[str] = set()
    for w, r in widoki:
        for x in wiersze[w.id]:
            if not (n := _nazwa(x.pola.get(r.klient))):
                continue
            k = ktora.setdefault(_klucz(n), _klucz(n))
            nazwy.setdefault(k, n)
            krok = _krok(w, r, x)
            if krok and not krok.zrobione and krok.termin and krok.termin < dzis:
                spoznione.add(k)
            if r.platnosci and (wp := _wplata(w, r, x)):
                wplaty.setdefault(k, []).append(wp)
    for k, moje in wplaty.items():
        karty[k] = Karta(k)
        _wplaty(karty[k], moje, dzis)
        if any(x.po_terminie(dzis) for x in karty[k].wplaty):
            spoznione.add(k)
    zalegle = [f.id for f in pamiec.ustalenia(g) if f.termin and _utc(f.termin).date() < dzis]
    if zalegle and po_encji:
        with sesja() as s:
            for eid in s.scalars(select(FaktEncja.encja).where(FaktEncja.fakt.in_(zalegle))):
                if eid in po_encji:
                    spoznione.add(po_encji[eid])
    wynik = [Klient(n, k in spoznione) for k, n in nazwy.items()]
    return sorted(wynik, key=lambda x: _klucz(x.nazwa))[:MAX_KLIENTOW]


# --- dla modelu -------------------------------------------------------------------------------------------------------
def _pieniadze(v: Decimal, waluta: str) -> str:
    return f"{v:,.2f}".replace(",", " ").replace(".", ",") + f" {'zł' if waluta == 'PLN' else waluta}"


def skrot(k: Karta, dzis: date) -> list[str]:
    """Policzone linie do „Co z klientem X?”: ile zostało do zapłaty i co jest następne."""
    linie = []
    if k.kroki:
        s = k.kroki[0]
        kiedy = f", termin {s.termin:%d.%m.%Y}{' (minął)' if s.termin < dzis else ''}" if s.termin else ""
        linie.append(f"- następny krok: {s.tekst}{f', kto: {s.kto}' if s.kto else ''}{kiedy}")
    for s in k.sumy:
        po = f", w tym po terminie {_pieniadze(s.po_terminie, s.waluta)}" if s.po_terminie else ""
        linie.append(f"- zostało do zapłaty: {_pieniadze(s.zostalo, s.waluta)}{po}; zapłacono {_pieniadze(s.zaplacono, s.waluta)}")  # fmt: skip
    if k.bez_statusu:
        linie.append(f"- pozycji, przy których lista nie mówi, czy są zapłacone (nie ma ich w sumie): {k.bez_statusu}")
    if k.z_plikow:
        ile = len(k.z_plikow)
        linie.append(
            "- kontakt z plików, które czytałeś; karta klienta w aplikacji już go pokazuje, więc nie zakładaj na to listy"
            + (f". Pasują {ile} różne wpisy: podaj je z nazwami plików, nie wybieraj za osobę:" if ile > 1 else ":")
        )
        for x in k.z_plikow[:MAX_WIERSZY]:
            wiersz = f", wiersz {x.wiersz}" if x.wiersz else ""
            linie.append(f"  - {', '.join(v for _, v in x.kontakt)} (z pliku {', '.join(x.pliki)}{wiersz})")
        if ile > MAX_WIERSZY:
            linie.append(f"  - i jeszcze {ile - MAX_WIERSZY}")
    return linie
