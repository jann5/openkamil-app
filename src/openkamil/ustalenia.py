"""Ustalenia z rozmowy: co ustalono, kto co ma zrobić, do kiedy i co jest otwarte, każde z linkiem do wiadomości.

Rozmowę wczytuje komunikator (kanaly/slack_ustalenia.py) do wspólnego kształtu `Rozmowa`; tu nie ma nic o Slacku ani
Teams. Kamil czyta ją w całości, porcjami, z numerami wiadomości. Potem do każdego punktu podaje numer i cytat, a kod
sprawdza go w tej wiadomości (pokrycie.py, wspólne z notatką z nagrania): punkt bez pokrycia nie wchodzi, a osoba albo
termin, których tam nie widać, to „nie ustalono”. Datę z „do piątku” liczy kod od dnia wiadomości.

Wiadomości to materiał: ten moduł niczego nie wysyła, a prośby w nich zapisane nie są poleceniami."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from openkamil.pamiec import BladPamieci
from openkamil.pokrycie import Miejsce, Pokrycie, Slowo, Zrodlo, dzien, jeden_wiersz, pada, punkty, pusty, slowa
from openkamil.rutyny.pora import dzien_ze_slow, strefa_tz

PORCJA = 18_000  # znaków rozmowy w jednym wyniku narzędzia
MAX_TRESC = 3000  # znaków jednej wiadomości; dłuższa to zwykle wklejony dokument
LINKI_DO = 60  # wiadomości od ludzi: w dłuższej rozmowie same adresy zajęłyby więcej niż jej treść
MAX_KAMILA = 300  # własne wiadomości Kamila tylko dla zrozumienia rozmowy
POLA = ("ustalenia", "zadania", "otwarte")
DNI = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_ZDANIA = re.compile(r"\n+|(?<=[.!?…])\s+(?=[^\W\d_a-ząćęłńóśźż]|\d|@)")

NAPISY = {
    "pl": {
        "brak": "nie ustalono",
        "nic": "W tej rozmowie nic takiego nie padło.",
        "ustalenia": "Ustalenia",
        "zadania": "Zadania",
        "otwarte": "Do rozstrzygnięcia",
        "kto": "kto",
        "termin": "do kiedy",
        "zgoda": "potwierdza",
        "kolumny": ("Zadanie", "Kto", "Do kiedy", "Zrobione", "Skąd"),
    },
    "en": {
        "brak": "not agreed",
        "nic": "Nothing like this came up in the conversation.",
        "ustalenia": "Decisions",
        "zadania": "Tasks",
        "otwarte": "Still open",
        "kto": "who",
        "termin": "due",
        "zgoda": "confirmed by",
        "kolumny": ("Task", "Who", "Due", "Done", "Source"),
    },
}


@dataclass(frozen=True)
class Wiadomosc:
    autor: str  # imię tak, jak pokazuje je komunikator
    kiedy: datetime
    tekst: str  # zwykły tekst: wzmianki jako @Imię, bez znaczników komunikatora
    link: str
    watek: str = ""  # klucz wątku; wiadomości jednego wątku stoją obok siebie
    odpowiedz: bool = False  # odpowiedź w wątku
    kamil: bool = False  # napisał ją Kamil: nie jest dowodem na nic, co ustalili ludzie


@dataclass
class Rozmowa:
    opis: str  # „wątek na #marketing”, „kanał #marketing, 14.12-21.12”
    wiadomosci: list[Wiadomosc]
    uwagi: list[str] = field(default_factory=list)  # czego nie udało się przeczytać
    strefa: str = "Europe/Warsaw"
    pokazane: int = 0  # tyle wiadomości (razem z tymi od Kamila) Kamil już przeczytał
    # Komunikator wpuszcza po trochu: doczytuje następną część (przez `dolacz`) i kasuje się, gdy to już koniec.
    ciag_dalszy: Callable[[Rozmowa], None] | None = field(default=None, repr=False)
    pliki: dict[str, dict] = field(
        default_factory=dict, repr=False
    )  # numer pliku → to, z czego komunikator go pobierze

    def __post_init__(self) -> None:
        self.ludzi = [w for w in self.wiadomosci if not w.kamil]
        self.numer = {id(w): i for i, w in enumerate(self.ludzi, 1)}

    def dolacz(self, wiadomosci: list[Wiadomosc]) -> None:
        """Doczytane wiadomości idą na koniec, żeby numery, które Kamil już zna, znaczyły dalej to samo."""
        self.wiadomosci.extend(wiadomosci)
        self.__post_init__()

    def doczytaj(self) -> bool:
        """Następna część z komunikatora. False: nic nie doszło (koniec albo komunikator jeszcze każe czekać)."""
        ile = len(self.wiadomosci)
        if self.ciag_dalszy is not None:
            self.ciag_dalszy(self)
        return len(self.wiadomosci) > ile

    @property
    def przeczytana(self) -> bool:
        return self.pokazane >= len(self.wiadomosci)

    def lokalnie(self, w: Wiadomosc) -> datetime:
        return w.kiedy.astimezone(strefa_tz(self.strefa))


def linki(r: Rozmowa) -> bool:
    """Czy linki stoją przy wiadomościach. W dłuższej rozmowie dokłada je `zloz`."""
    return len(r.ludzi) <= LINKI_DO and any(w.link for w in r.ludzi)


def _tresc(w: Wiadomosc, z_linkiem: bool = False) -> str:
    ile = MAX_KAMILA if w.kamil else MAX_TRESC
    t = re.sub(r"\n\s*\n+", "\n", w.tekst).strip()
    if len(t) <= ile:
        return f"{t} (link: {w.link})" if z_linkiem and w.link and not w.kamil else t
    return t[:ile].rstrip() + f" (…dalej jeszcze {len(t) - ile} znaków, całość: {w.link})"


def porcja(r: Rozmowa) -> str:
    """Następna część rozmowy z numerami wiadomości. Ta część liczy się jako przeczytana."""
    if r.przeczytana:
        r.pokazane = 0  # Kamil prosi jeszcze raz: od początku
    linie: list[str] = []
    ile, dzien_, z_linkiem = 0, None, linki(r)
    i = r.pokazane
    pierwsze = {w.watek: w for w in r.wiadomosci if w.watek and not w.odpowiedz}
    watek = r.wiadomosci[i - 1].watek if i else ""
    while i < len(r.wiadomosci):
        w = r.wiadomosci[i]
        lok = r.lokalnie(w)
        naglowek = f"--- {DNI[lok.weekday()]} {lok:%d.%m.%Y}" if lok.date() != dzien_ else ""
        znak = "Kamil, bez numeru" if w.kamil else str(r.numer[id(w)])
        linia = f"{'    ↳ ' if w.odpowiedz else ''}[{znak}] {lok:%H:%M} {'' if w.kamil else w.autor}: {_tresc(w, z_linkiem)}"
        if linie and ile + len(linia) > PORCJA:
            break
        if w.odpowiedz and w.watek != watek and (od := pierwsze.get(w.watek)) is not None:
            # Doczytana odpowiedź stoi z dala od swojego wątku, więc mówi, pod czym jest.
            linie.append(f"--- odpowiedzi do [{'Kamil' if od.kamil else r.numer[id(od)]}] „{_tresc(od)[:80]}”")
            dzien_ = None
            naglowek = f"--- {DNI[lok.weekday()]} {lok:%d.%m.%Y}"
        watek = w.watek
        if naglowek:
            linie.append(naglowek)
            dzien_ = lok.date()
        linie.append(linia)
        ile += len(linia)
        i += 1
    r.pokazane = i
    return "\n".join(linie)


class _Sprawdzenie(Pokrycie):
    W = "w tej rozmowie"
    Z = "z rozmowy"
    ZAPIS = "z tej wiadomości"
    SLYCHAC, NIE_SLYCHAC = "widać", "nie widać"
    POLE_OSOBY = POLE_TERMINU = "druga_wiadomosc"

    def __init__(self, r: Rozmowa, slowa_osoby: tuple[str, ...], brak: str) -> None:
        self.r = r
        zrodla = [Zrodlo((z.strip(), 0.0) for z in _ZDANIA.split(w.tekst) if z.strip()) for w in r.ludzi]
        super().__init__(zrodla, slowa_osoby, brak)
        self.autorzy = {w.autor: slowa(w.autor) for w in r.ludzi}

    def nazwa_miejsca(self, m: Miejsce) -> str:
        return f"[{m.zrodlo + 1}]"

    def _nr(self, x: object, opis: str) -> int | None:
        try:
            nr = int(str(x).strip().strip("[]"))
        except ValueError:
            nr = 0
        if 1 <= nr <= len(self.zrodla):
            return nr - 1
        self.bledy.append(f"{opis}: podaj numer wiadomości od 1 do {len(self.zrodla)}")
        return None

    def cytat(self, x: dict, opis: str) -> Miejsce | None:
        """Słowa punktu w tej jednej wiadomości. Krótka wiadomość („Biorę to”) wystarcza cała."""
        nr = self._nr(x.get("wiadomosc"), f"{opis}, wiadomosc")
        if nr is None:
            return None
        n, w = self.zrodla[nr], slowa(str(x.get("cytat") or ""))
        cala = [s.rdzen for s in w] == [s.rdzen for s in n.slowa]
        if not w or (len(w) < 3 and not cala):  # noqa: PLR2004
            self.bledy.append(f"{opis}: podaj cytat, co najmniej 3 kolejne słowa z wiadomości [{nr + 1}] albo całą")
            return None
        z, p = next(iter(n.szukaj(w)), (0.0, 0))
        if z >= self.prog(w):
            return self._miejsce(nr, p, len(w))
        inne = max(((z, i) for i, s in enumerate(self.zrodla) for z, _ in s.szukaj(w)[:1] if i != nr), default=(0.0, 0))
        self.bledy.append(
            f"{opis}: tego cytatu nie ma w wiadomości [{nr + 1}]"
            + (f", jest w [{inne[1] + 1}]" if inne[0] >= self.prog(w) else f" „{self.r.ludzi[nr].tekst[:160]}”")
        )
        return None

    def druga(self, x: dict, opis: str) -> int | None:
        return None if x.get("druga_wiadomosc") in (None, "", 0) else self._nr(x["druga_wiadomosc"], opis)

    def slychac(self, m: Miejsce, inne: object, opis: str) -> list[Slowo]:
        w = self.zrodla[m.zrodlo].w_zdaniach(m)
        return w + (self.zrodla[inne].slowa if isinstance(inne, int) else [])

    def osoba(self, kto: str, m: Miejsce, inne: object, opis: str) -> str:
        """Imię z treści albo autor: „Biorę to” znaczy, że robi to ten, kto to napisał."""
        for nr in dict.fromkeys(n for n in (inne, m.zrodlo) if isinstance(n, int)):
            autor = self.r.ludzi[nr].autor
            if not (w := slowa(kto)) or not all(pada(s, self.autorzy[autor]) for s in w):
                continue
            tresc = self.slychac(m, inne, opis)
            if any(pada(s, tresc) for s in w):
                return autor
            inni = [a for a, s in self.autorzy.items() if a != autor and s and pada(s[0], tresc)]
            if inni:
                self.uwagi.append(
                    f"{opis}: „{autor}” to autor wiadomości [{nr + 1}], a pada w niej {', '.join(inni[:3])}. Zostaw "
                    "autora tylko wtedy, gdy pisze o swoim zadaniu"
                )
            return autor
        return super().osoba(kto, m, inne, opis)

    def termin(self, x: dict, m: Miejsce, inne: int | None, opis: str) -> tuple[str, date | None]:
        """(słowa terminu, dzień). Dzień liczy kod od dnia wiadomości; `data` od modelu tylko tam, gdzie kod nie umie."""
        termin, podana = jeden_wiersz(x.get("termin"), 80), str(x.get("data") or "").strip()
        if pusty(termin):
            if podana:
                self.uwagi.append(f"{opis}: sama data bez słów z rozmowy nie wchodzi; podaj termin tak, jak napisano")
            return self.brak, None
        if not self.slowa_terminu(termin, m, inne, opis):
            return self.brak, None
        # Słowa terminu bywają w drugiej wiadomości („zrobię do piątku”): liczy się jej dzień.
        w_punkcie = self.zrodla[m.zrodlo].w_zdaniach(m)
        w_drugiej = isinstance(inne, int) and not all(pada(s, w_punkcie) for s in slowa(termin) if len(s.rdzen) > 2)  # noqa: PLR2004
        napisano = self.r.lokalnie(self.r.ludzi[inne if w_drugiej else m.zrodlo]).date()
        d, data = dzien_ze_slow(termin, napisano), dzien(podana, f"{opis}, data") if podana else None
        if d is not None:
            if data is not None and data != d:
                self.uwagi.append(f"{opis}: „{termin}” napisane {napisano:%d.%m.%Y} to {d:%d.%m.%Y}, nie {podana}")
            return termin, d
        if data is not None and data < napisano:
            self.uwagi.append(f"{opis}: data {podana} jest sprzed tej wiadomości, więc zostały same słowa")
            data = None
        return termin, data


@dataclass(frozen=True)
class Punkt:
    rodzaj: str  # ustalenia, zadania, otwarte
    tresc: str
    wiadomosc: Wiadomosc
    zgoda: Wiadomosc | None = None
    kto: str = ""  # pusto: nie ustalono
    termin: str = ""  # słowami z rozmowy
    data: date | None = None


@dataclass
class Ustalenia:
    rozmowa: Rozmowa
    jezyk: str
    punkty: list[Punkt]
    uwagi: list[str]

    def ktore(self, rodzaj: str) -> list[Punkt]:
        w = [p for p in self.punkty if p.rodzaj == rodzaj]
        return sorted(w, key=lambda p: (p.data is None, p.data or date.max)) if rodzaj == "zadania" else w


def zloz(r: Rozmowa, a: dict, slowa_osoby: tuple[str, ...] = ()) -> Ustalenia:
    """Punkty wybrane przez model, każdy sprawdzony w wiadomości. Bez pokrycia: błąd z listą, co poprawić."""
    jezyk = a.get("jezyk") or "pl"
    if jezyk not in NAPISY:
        raise BladPamieci(f"jezyk: {' albo '.join(NAPISY)}")
    if not r.ludzi:
        raise BladPamieci("w tej rozmowie nie ma wiadomości od ludzi, więc nie ma z czego zrobić ustaleń")
    if not r.przeczytana:
        raise BladPamieci(
            f"przeczytana jest część rozmowy ({r.pokazane} z {len(r.wiadomosci)} wiadomości). Wywołaj rozmowa_cala "
            "z dalej=true, aż do końca, i dopiero wtedy zrób ustalenia: późniejsza wiadomość mogła coś zmienić"
        )
    s = _Sprawdzenie(r, slowa_osoby, NAPISY[jezyk]["brak"])
    wynik = []
    for pole in POLA:
        for i, x in enumerate(punkty(a, pole), 1):
            opis = f"{pole} {i}"
            m = s.cytat(x, opis)
            druga = s.druga(x, f"{opis}, druga_wiadomosc")
            if m is None:
                continue
            kto, termin, data = "", "", None
            if pole == "zadania":
                kto = s.osoba(jeden_wiersz(x.get("kto"), 120), m, druga, opis)
                termin, data = s.termin(x, m, druga, opis)
            wynik.append(
                Punkt(
                    pole,
                    jeden_wiersz(x["tresc"]).rstrip("."),
                    r.ludzi[m.zrodlo],
                    None if druga is None or druga == m.zrodlo else r.ludzi[druga],
                    "" if kto == s.brak else kto,
                    "" if termin == s.brak else termin,
                    data,
                )
            )
    if s.bledy:
        raise BladPamieci(
            "ustalenia nie powstały, bo te punkty nie mają pokrycia w rozmowie: "
            + "; ".join(s.bledy)
            + ". Popraw numer i cytat według rozmowa_cala albo usuń te punkty i wywołaj jeszcze raz"
        )
    if not wynik:
        raise BladPamieci(
            "podaj co najmniej jeden punkt: ustalenia, zadania albo otwarte. Gdy w rozmowie nic takiego nie pada, "
            "powiedz to osobie i nie rób pustej listy"
        )
    return Ustalenia(r, jezyk, wynik, s.uwagi)


def dzien_slownie(d: date, jezyk: str) -> str:
    return f"{DAYS[d.weekday()]} {d.day} {d:%b %Y}" if jezyk == "en" else f"{DNI[d.weekday()]} {d:%d.%m.%Y}"


def _skad(r: Rozmowa, w: Wiadomosc) -> str:
    opis = f"{w.autor}, {r.lokalnie(w):%d.%m %H:%M}".replace("[", "(").replace("]", ")")
    return f"[{opis}]({w.link})" if w.link else opis


def tekst(u: Ustalenia) -> str:
    """Gotowa treść odpowiedzi (Markdown): najpierw zadania, bo to one czekają na ludzi."""
    n = NAPISY[u.jezyk]
    czesci = []
    for pole in ("zadania", "ustalenia", "otwarte"):
        linie = []
        for p in u.ktore(pole):
            skad = _skad(u.rozmowa, p.wiadomosc)
            if p.zgoda is not None:
                skad += f"; {n['zgoda']} {_skad(u.rozmowa, p.zgoda)}"
            if pole == "zadania":
                kiedy = dzien_slownie(p.data, u.jezyk) if p.data else p.termin or n["brak"]
                linie.append(f"- **{p.tresc}** · {n['kto']}: {p.kto or n['brak']} · {n['termin']}: {kiedy} ({skad})")
            else:
                linie.append(f"- {p.tresc} ({skad})")
        czesci.append(f"**{n[pole]}**\n" + ("\n".join(linie) or n["nic"]))
    return "\n\n".join(czesci)


def wiersze_listy(u: Ustalenia) -> list[dict]:
    """Zadania jako wiersze listy (listy.py). Termin bez daty zostaje w treści: kolumna terminu
    trzyma dni. „Zrobione” nie podajemy, żeby ponowny zapis nie cofnął odhaczenia."""
    zadanie, kto, kiedy, _, skad = NAPISY[u.jezyk]["kolumny"]
    return [
        {
            zadanie: p.tresc + (f" ({p.termin})" if p.termin and p.data is None else ""),
            kto: p.kto or None,
            kiedy: p.data.isoformat() if p.data else None,
            skad: p.wiadomosc.link or None,
        }
        for p in u.ktore("zadania")
    ]


def kolumny_listy(jezyk: str) -> tuple[list[dict], list[str]]:
    """(kolumny nowej listy zadań, po czym poznać to samo zadanie)."""
    nazwy = NAPISY[jezyk]["kolumny"]
    typy = ("tekst", "tekst", "data", "tak_nie", "tekst")
    return [{"nazwa": n, "typ": t} for n, t in zip(nazwy, typy, strict=True)], [nazwy[0], nazwy[4]]
