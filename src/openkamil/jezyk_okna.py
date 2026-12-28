"""Angielskie okno dostaje angielskie zdania serwera.

Okno wysyła `Accept-Language: en` (dokładnie tyle, `naglowekJezyka()` w web/aplikacja). Wtedy w odpowiedzi JSON
podmieniamy zdania serwera na angielskie z `teksty_en.py`. Reszta kodu pisze po polsku jak dotąd i o języku nie wie.

Podmieniamy tylko pola z tekstem do pokazania i tylko całe zdania z listy. Treść ludzi i odpowiedzi Kamila zostają bez
zmian, a zdanie spoza listy zostaje po polsku. Przeglądarka z własnym „en-US,en;q=0.9” niczego tu nie zmienia, bo okno
może być wtedy polskie."""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from functools import cache, lru_cache

from openkamil.jezyk import pisze_po_angielsku
from openkamil.teksty_en import KARTY, KAWALKI, ZDANIA
from openkamil.zdania_serwera import tu, z_serwerowymi

MAX_ODPOWIEDZI = 2_000_000  # bajtów; większe odpowiedzi (np. treść pliku) idą bez zmian
MAX_ZDANIA = 700  # znaków; dłuższa linia to treść, nie zdanie serwera
MAX_TEKSTU = 8000  # znaków; tyle ma najdłuższa wiadomość programu złożona z wielu linii (lista zamkniętych zleceń)
SKLEJ = 4  # tyle kawałków może mieć jedno zdanie z kropką albo dwukropkiem w środku („do kopii: 21.12.2026, 9:00”)
MIN_LITER = 6  # tyle stałych liter musi mieć wzór z `{}`, żeby dopasować całe pole
# Gdzie stoi tekst: pole z treścią, pole z podpisem, wnętrze zdania serwera, karta w komunikatorze.
ZDANIE, PODPIS, SRODEK, KARTA = range(4)
_MIEJSCE = re.compile(r"\{=?\}")  # `{}`: wartość od programu; `{=}`: słowa człowieka, zawsze dosłownie

# Pola z całymi zdaniami serwera (obok nich bywa treść człowieka, więc krótkich kawałków tu nie ruszamy).
POLA_ZDAN = frozenset(
    {"detail", "blad", "komunikat", "wynik", "tekst", "potwierdzenie", "podsumowanie", "rada", "brak"}
)
# Pola z podpisem od serwera: tu także krótkie kawałki („na tym komputerze”) i pora („codziennie o 9:00”).
POLA_PODPISOW = frozenset(
    {
        "opis",
        "stan_opis",
        "gdzie",
        "kiedy",
        "warunek",
        "powod",
        "powod_zmiany",
        "zrodlo",
        "autor",
        "etykieta",
        "wskazowka",
        "uwagi",
        "pominiete",
        "typy",
    }
)

# Prośba o pomoc (ProsbaApi) w oknie: jej nagłówek składa program, tak jak w komunikatorach. Pole „tytul” gdzie indziej to
# nazwa zlecenia, pliku albo wydarzenia, czyli słowa człowieka, więc poznajemy po całości.
PROSBA_OKNA = frozenset({"tytul", "opis", "polecenie", "barwa"})
# Karta do zgody (SzkicApi) przychodzi już cała w jednym języku (`szkice.w_jezyku`), więc nic w niej nie zmieniamy.
KARTA_OKNA = frozenset({"tytul", "co", "podglad", "wybory", "jezyk"})

# Język okna, z którego przyszło żądanie: True po angielsku, False po polsku, None, gdy okno go nie podało.
OKNO_PO_ANGIELSKU: ContextVar[bool | None] = ContextVar("okno_po_angielsku", default=None)

_DZIEN = {"pon": "Mon", "wt": "Tue", "śr": "Wed", "czw": "Thu", "pt": "Fri", "sob": "Sat", "niedz": "Sun"}
_DNI = {
    "poniedziałki": "Mondays",
    "wtorki": "Tuesdays",
    "środy": "Wednesdays",
    "czwartki": "Thursdays",
    "piątki": "Fridays",
    "soboty": "Saturdays",
    "niedziele": "Sundays",
}
_GODZ = r"(?P<g>\d{1,2}:\d{2})"
_LISTA_DNI = "|".join(_DNI)
# Kilka godzin w jednym zadaniu: „… o 9:00, 12:00 i 16:00” albo „… co 2 godziny od 8:00 do 16:00”.
_KILKA_GODZIN = re.compile(
    r"(?P<dni>.+?) (?:o (?P<lista>\d{1,2}:\d{2}(?:, \d{1,2}:\d{2})* i \d{1,2}:\d{2})"
    r"|(?P<co>co (?:godzinę|\d+ (?:godziny|godzin|minut))) od (?P<od>\d{1,2}:\d{2}) do (?P<do>\d{1,2}:\d{2}))"
)
_DATA = r"(?P<d{0}>\d\d)\.(?P<m{0}>0[1-9]|1[0-2])"


_TERMIN_DZIEN = rf"(?:{'|'.join(_DZIEN)})\.? \d\d\.(?:0[1-9]|1[0-2])\.\d{{4}}"
_TERMIN = re.compile(
    rf"(?P<nazwa>.+, )?(?P<termin>{_TERMIN_DZIEN}(?:, \d\d:\d\d)?(?: ?– ?(?:{_TERMIN_DZIEN})?(?:, )?(?:\d\d:\d\d)?)?)"
    r"(?P<caly>, cały dzień)?(?P<koniec>\??)",
    re.S,
)


def termin_wydarzenia(t: str) -> str | None:
    """„wt. 22.12.2026, 10:00–11:00” po angielsku, także za nazwą wydarzenia, która zostaje dosłowna."""
    if (m := _TERMIN.fullmatch(t)) is None:
        return None

    def dzien(d: re.Match) -> str:
        return f"{_DZIEN[d[1]]}, {_dzien(d[2], d[3])} {d[4]}"

    kiedy = re.sub(r"(\w+)\.? (\d\d)\.(\d\d)\.(\d{4})", dzien, m["termin"])
    return f"{m['nazwa'] or ''}{kiedy}{', all day' if m['caly'] else ''}{m['koniec']}"


def _dzien(dzien: str, miesiac: str) -> str:
    from openkamil.rutyny.pora_en import MIESIACE

    return f"{int(dzien)} {MIESIACE[int(miesiac) - 1][:3]}"


def pora(t: str) -> str | None:
    """Pora tak, jak pisze ją `Pora.opis()`, po angielsku; None, gdy to nie jest pora."""
    from openkamil.rutyny.pora_en import _ty, z_godzina

    if m := _KILKA_GODZIN.fullmatch(t):
        if (dni := pora(f"{m['dni']} o 0:00")) is None:
            return None
        if m["lista"]:
            o = "at " + m["lista"].replace(" i ", " and ")
        else:
            o = f"{pora(m['co'])} from {m['od']} to {m['do']}"
        return z_godzina(dni.removesuffix(" at 0:00"), o)
    if m := re.fullmatch(rf"(codziennie|w dni robocze) o {_GODZ}", t):
        return f"{'every day' if m[1] == 'codziennie' else 'on weekdays'} at {m['g']}"
    if (m := re.fullmatch(r"co dwa tygodnie (we? .+)", t)) and (dni := pora(m[1])):
        return f"every other week {dni}"
    if m := re.fullmatch(rf"(?:dzień|(?P<ile>\d+) dni) przed końcem każdego miesiąca o {_GODZ}", t):
        return f"{m['ile'] + ' days' if m['ile'] else '1 day'} before the end of every month at {m['g']}"
    if m := re.fullmatch(rf"we? (?P<l>(?:{_LISTA_DNI})(?:(?:, | i )(?:{_LISTA_DNI}))*) o {_GODZ}", t):
        lista = re.sub(rf"{_LISTA_DNI}", lambda d: _DNI[d[0]], m["l"]).replace(" i ", " and ")
        return f"on {lista} at {m['g']}"
    if m := re.fullmatch(rf"(?:ostatniego|(?P<d>\d+)\.) dnia każdego miesiąca o {_GODZ}", t):
        return f"on the {_ty(int(m['d'])) if m['d'] else 'last day'} of every month at {m['g']}"
    if m := re.fullmatch(rf"we? (?P<dt>{'|'.join(_DZIEN)})\. (?P<d>\d{{1,2}})\.(?P<m>0[1-9]|1[0-2]) o {_GODZ}", t):
        return f"on {_DZIEN[m['dt']]}, {_dzien(m['d'], m['m'])} at {m['g']}"
    if m := re.fullmatch(rf"(?P<dt>{'|'.join(_DZIEN)}) (?P<d>\d{{2}})\.(?P<m>0[1-9]|1[0-2]) o {_GODZ}", t):
        return f"{_DZIEN[m['dt']]}, {_dzien(m['d'], m['m'])} at {m['g']}"
    if m := re.fullmatch(rf"(?P<p>.+), przerwa(?: od {_DATA.format(1)})? \(wraca {_DATA.format(2)}\)", t, re.S):
        od = f" from {_dzien(m['d1'], m['m1'])}" if m["d1"] else ""
        return f"{_kawalek(m['p'])}, on a break{od} (back {_dzien(m['d2'], m['m2'])})"
    if m := re.fullmatch(r"(?P<p>.+), do (\d{2})\.(0[1-9]|1[0-2])\.(\d{4})", t, re.S):
        return f"{_kawalek(m['p'])}, until {_dzien(m[2], m[3])} {m[4]}"
    if m := re.fullmatch(r"(?P<p>.+), jeszcze (\d+) razy?", t, re.S):
        return f"{_kawalek(m['p'])}, {m[2]} more {'time' if m[2] == '1' else 'times'}"
    if m := re.fullmatch(r"(?P<p>.+), zakończone", t, re.S):
        return f"{_kawalek(m['p'])}, finished"
    if m := re.fullmatch(rf"(?P<p>.+), od {_DATA.format(1)}", t, re.S):
        return f"{_kawalek(m['p'])}, from {_dzien(m['d1'], m['m1'])}"
    if (m := re.fullmatch(r"(gdy .+), najpóźniej (.+)", t, re.S)) and (termin := pora(m[2])):
        return f"{_kawalek(m[1])}, {termin} at the latest"
    if t == "co godzinę":
        return "every hour"
    if m := re.fullmatch(r"co (\d+) (godziny|godzin|minut)", t):
        return f"every {m[1]} {'minutes' if m[2] == 'minut' else 'hours'}"
    return None


# --- szukanie zdania na liście ----------------------------------------------------------------------------------------
def _klucz(t: str) -> str:
    """Pierwsza litera i kropka na końcu nie mają znaczenia: serwer bywa, że dopisuje jedno i drugie."""
    t = t.removesuffix(".") if not t.endswith("..") else t
    return t[:1].lower() + t[1:]


class _Lista:
    """Zdania stałe (od razu ze słownika) i z miejscami `{}` (wzory, od najdokładniejszego)."""

    def __init__(self, zdania: dict[str, str]):
        self.stale: dict[str, str] = {}
        self.wzory: list[tuple[str, re.Pattern[str], str, tuple[bool, ...]]] = []
        for pl, en in zdania.items():
            if not _MIEJSCE.search(pl):
                self.stale[_klucz(pl)] = en
                continue
            czesci = _MIEJSCE.split(_klucz(pl))
            wzor = "(.+?)".join(re.escape(c) for c in czesci)
            # Nazwa w cudzysłowie to nazwa od człowieka: jej nie tłumaczymy.
            miejsca = _MIEJSCE.findall(pl)
            nazwy = tuple(a.endswith("„") or m == "{=}" for a, m in zip(czesci, miejsca, strict=False))
            self.wzory.append((czesci[0], re.compile(wzor, re.S), en, nazwy))
        self.wzory.sort(key=lambda w: -len(w[1].pattern))

    def znajdz(self, klucz: str, poziom: int = SRODEK) -> str | None:
        if (en := self.stale.get(klucz)) is not None:
            return en
        for poczatek, wzor, en, nazwy in self.wzory:
            if klucz.startswith(poczatek) and (m := wzor.fullmatch(klucz)):
                grupy = [g if n else _kawalek(g, poziom) for g, n in zip(m.groups(), nazwy, strict=True)]
                return en.format(*grupy)
        return None


def za_ogolny(pl: str) -> bool:
    """„do {}” pasuje do wszystkiego, więc działa tylko w środku zdania serwera, nigdy jako całe pole."""
    return bool(_MIEJSCE.search(pl)) and len(re.sub(r"\W", "", _MIEJSCE.sub("", pl))) < MIN_LITER


@cache
def _lista(poziom: int) -> _Lista:
    if poziom == ZDANIE:
        return _Lista(z_serwerowymi(ZDANIA))
    lista = {k: v for k, v in {**ZDANIA, **KAWALKI}.items() if poziom == SRODEK or not za_ogolny(k)}
    return _Lista(z_serwerowymi({**lista, **KARTY} if poziom == KARTA else lista))


def _jedno(t: str, poziom: int) -> str | None:
    """Jedno zdanie albo podpis po angielsku; None, gdy nie ma go na liście."""
    klucz = _klucz(t)
    en = (pora(klucz) if poziom != ZDANIE else None) or _lista(poziom).znajdz(
        klucz, KARTA if poziom == KARTA else SRODEK
    )
    if en is None:  # po liście zdań: „Dodać do kalendarza: Wizyta, pon. 11.01.2027” to zdanie, a nie nazwa z datą
        return termin_wydarzenia(t) if poziom == KARTA else None
    return _jak_wzor(en, t)


def _jak_wzor(en: str, t: str) -> str:
    """Pierwsza litera i kropka na końcu takie jak w polskim zdaniu."""
    en = en.removesuffix(".") + ("." if t.endswith(".") else "") if t[-1:] not in "!?…" else en
    return en[:1].upper() + en[1:] if t[:1].isupper() else en


_NAZWY = re.compile(r"„[^„”]*”(?:, „[^„”]*”)*")


def _kawalek(t: str, poziom: int = SRODEK) -> str:
    """Miejsce `{}` w zdaniu: „na tym komputerze” po angielsku, a nazwa pliku bez zmian. Lista nazw od człowieka
    dostaje tylko angielskie cudzysłowy."""
    if _NAZWY.fullmatch(t):
        return t.replace("„", "“")
    return _jedno(t, poziom) or t


@lru_cache(maxsize=4096)
def po_angielsku(tekst: str, podpis: bool = False, karta: bool = False) -> str:
    """Zdanie serwera po angielsku. Kilka zdań naraz: wszystkie albo żadne, żeby nie mieszać języków w jednym polu."""
    if isinstance(tekst, Dwujezyczny):
        return tekst.en
    t = tekst.strip()
    if not t or len(t) > MAX_TEKSTU:
        return tekst
    poziom = KARTA if karta else PODPIS if podpis else ZDANIE
    # Najpierw zdanie po zdaniu: `{}` na końcu wzoru pasuje do wszystkiego, więc całość połknęłaby następne zdania.
    return _po_zdaniu(t, poziom) or (_jedno(t, poziom) if len(t) <= MAX_ZDANIA else None) or tekst


def tytul_po_angielsku(tytul: str) -> str:
    """Tytuł karty to jeden wzór: temat maila albo nazwa pliku zostaje dosłowna, nawet gdy brzmi jak zdanie programu."""
    return _jedno(tytul, KARTA) or po_angielsku(tytul, karta=True)


@cache
def _wzory() -> dict[str, str]:
    return {_klucz(pl.replace("{=}", "{}")): en for pl, en in z_serwerowymi({**ZDANIA, **KAWALKI, **KARTY}).items()}


# Podpisy przycisków, o których program mówi modelowi: „Zatwierdź” w cudzysłowie albo „Zatwierdź / Odrzuć / Popraw”.
_PODPIS = (
    "(?:Zatwierdź całe zadanie|Zatwierdź|Tylko ten raz|Odrzuć|Popraw|Gotowe|Anuluj|Przejmij przeglądarkę"
    "|Zdecyduj sam|Nie wiem)"
)
_PRZYCISKI = re.compile(rf"\b{_PODPIS}(?:(?: / | i ){_PODPIS})+\b")
# Słowa, które człowiek ma napisać. Angielskie rozpoznaje ten sam kod co polskie (cofniecie_en.py) albo sam Kamil.
_DO_NAPISANIA = {
    "od teraz pytaj mnie": "from now on ask me",
    "cofnij zgodę nr": "revoke consent no.",
    "przygotuj do zatwierdzenia": "prepare it for approval",
    "pokaż moje stałe zadania": "show my scheduled tasks",
    "wyślij ponownie": "send again",
    "dokończ": "continue",
}
_W_CUDZYSLOWIE = re.compile(
    rf"„(?:(?P<podpis>{_PODPIS})|(?P<ekran>Na co Kamil ma zgodę|Ile swobody ma Kamil)"
    rf"|(?P<slowa>{'|'.join(map(re.escape, _DO_NAPISANIA))})(?P<reszta>(?: (?:…|N|\d+))?))”"
)


def _cytat_po_angielsku(m: re.Match) -> str:
    if m["podpis"]:
        return f"“{wzor_po_angielsku(m['podpis'])}”"
    return f"“{_MENU[m['ekran']]}”" if m["ekran"] else f"“{_DO_NAPISANIA[m['slowa']]}{m['reszta']}”"


def przyciski(tekst: str, en: bool) -> str:
    """Tekst programu dla modelu z nazwami przycisków i ekranów takimi, jakie człowiek widzi, i ze słowami, które ma
    napisać, w jego języku: Kamil je powtarza. Tylko dla słów programu, nigdy dla treści plików i wiadomości."""
    tekst = tu(tekst)
    if not en:
        return tekst
    tekst = _W_CUDZYSLOWIE.sub(_cytat_po_angielsku, tekst)
    tekst = _EKRANY.sub(lambda m: miejsce_w_aplikacji(m[0]).en, tekst)
    return _PRZYCISKI.sub(lambda m: re.sub(_PODPIS, lambda b: wzor_po_angielsku(b[0]), m[0]), tekst)


# Nazwy z menu aplikacji (web/aplikacja/src/i18n): ta sama ścieżka po angielsku, jaką widzi osoba z angielskim oknem.
_MENU = {
    "Ustawienia": "Settings",
    "Ustawieniach": "Settings",
    "Ustawień": "Settings",
    "Zaplanowane": "Scheduled",
    "Zaplanowanych": "Scheduled",
    "Konto": "Account",
    "Konta AI": "AI accounts",
    "Użycie": "Usage",
    "Bezpieczeństwo": "Security",
    "Powiadomienia": "Notifications",
    "Komunikatory": "Messengers",
    "Nowości do wypróbowania": "New features to try",
    "E-mail Kamila": "Kamil by email",
    "Aplikacje i poczta": "Apps and email",
    "Stałe zadania": "Scheduled tasks",
    "Uprawnienia": "Permissions",
    "Na co Kamil ma zgodę": "What Kamil may do",
    "Ile swobody ma Kamil": "How much freedom Kamil has",
    "Hasła Kamila": "Kamil’s passwords",
    "Zespół": "Team",
    "Udostępnione zespołowi": "Shared with the team",
    "Dane i prywatność": "Data and privacy",
    "Wiedza": "Knowledge",
    "Źródła wiedzy": "Knowledge sources",
}
_NAZWA = "(?:" + "|".join(sorted(map(re.escape, _MENU), key=len, reverse=True)) + ")"
_EKRANY = re.compile(
    rf"(?:\b(?:Ustawie(?:nia|niach|ń)|Wiedza)(?: › {_NAZWA})+(?!\w)"
    r"|(?<=zakładce )Zaplanowane\b|(?<=w )Zaplanowanych\b)"
)


def miejsce_w_aplikacji(sciezka: str) -> Dwujezyczny:
    """„Ustawienia › Zespół” → „Settings › Team”: nazwy dokładnie takie, jakie stoją w menu aplikacji."""
    return z_przekladem(sciezka, " › ".join(_MENU.get(x, x) for x in sciezka.split(" › ")))


def wzor_po_angielsku(wzor: str) -> str:
    """Wzór z miejscami `{}` po angielsku, jeszcze bez wartości: to, co wejdzie w miejsca, nigdy nie jest tłumaczone."""
    en = _wzory().get(_klucz(wzor))
    return wzor if en is None else _jak_wzor(en, wzor)


class Dwujezyczny(str):
    """Polski tekst programu, który zna też swoją angielską wersję (`en`). Dla podglądów na karcie zgody: człowiek
    zatwierdza to, co na niej widzi, więc jego treść nie może przejść przez szukanie zdań do przetłumaczenia."""

    en: str


def dwa(wzor: str, *pola: object) -> Dwujezyczny:
    """Zdanie programu w obu językach. `pola` wchodzą dosłownie; pole, które samo jest z `dwa`, w swoim języku."""
    t = Dwujezyczny(wzor.format(*pola) if pola else wzor)
    en = wzor_po_angielsku(wzor)
    t.en = en.format(*(wersja(p, True) for p in pola)) if pola else en
    return t


def polacz(*czesci: str, sep: str = "") -> Dwujezyczny:
    """Kilka tekstów w jeden; zwykły napis (treść człowieka) jest w obu wersjach taki sam."""
    t = Dwujezyczny(sep.join(czesci))
    t.en = sep.join(str(wersja(c, True)) for c in czesci)
    return t


def wersja(tekst, en: bool):  # noqa: ANN001, ANN201 (napis, None albo liczba, jak na wejściu)
    return tekst.en if en and isinstance(tekst, Dwujezyczny) else tekst


def w_wersji(dane, en: bool):  # noqa: ANN001, ANN201
    """Pola szkicu tak, jak trafią do bazy: każdy tekst w obu językach zostaje w tym, w którym jest karta."""
    if isinstance(dane, dict):
        return {k: w_wersji(v, en) for k, v in dane.items()}
    return [w_wersji(x, en) for x in dane] if isinstance(dane, list | tuple) else wersja(dane, en)


def z_przekladem(tekst: str, en: str) -> Dwujezyczny:
    t = Dwujezyczny(tekst)
    t.en = en
    return t


# Wyniki, za którymi idzie tekst z innego programu (usługi, aplikacji, polecenia): tłumaczy się tylko pierwsza linia.
_Z_CUDZYM_TEKSTEM = re.compile(r"(Gotowe w [^\n]+\.|Polecenie [^\n]+ Wyjście(?: do tej chwili)?:)\n")


def wynik_po_angielsku(tekst: str) -> str:
    """Wynik zatwierdzonej czynności. Tekst, który oddał inny program, zostaje dosłowny."""
    if isinstance(tekst, Dwujezyczny):
        return tekst.en
    if m := _Z_CUDZYM_TEKSTEM.match(tekst):
        return f"{po_angielsku(m[1], karta=True)}{tekst[m.end(1) :]}"
    return po_angielsku(tekst, karta=True)


def z_bledu(e: Exception) -> Dwujezyczny:
    """Powód z wyjątku w obu językach; `str(e)` zgubiłby angielską wersję."""
    t = e.args[0] if e.args and isinstance(e.args[0], str) else str(e)
    return t if isinstance(t, Dwujezyczny) else z_przekladem(t, wynik_po_angielsku(t))


_ODSTEP = re.compile(r"\n+|(?:(?<=[.!?:])|(?<=[.!?…]”))[ \n]+(?=[A-ZĄĆĘŁŃÓŚŹŻ„\d-])")


def _podziel(t: str) -> list[str]:
    """Na przemian zdanie i odstęp. Kropka w cudzysłowie nie dzieli: tam są słowa człowieka."""
    czesci, od, stad, w_cytacie = [], 0, 0, 0
    for m in _ODSTEP.finditer(t):
        for znak in t[stad : m.start()]:
            w_cytacie = max(0, w_cytacie + (znak == "„") - (znak == "”"))
        stad = m.end()
        if "\n" in m[0]:
            w_cytacie = 0  # cudzysłów bez pary (ucięte słowa człowieka) nie wychodzi poza swoją linię
        elif w_cytacie:
            continue
        czesci += [t[od : m.start()], m[0]]
        od = m.end()
    return [*czesci, t[od:]]


def _po_zdaniu(t: str, poziom: int) -> str | None:
    czesci = _podziel(t)
    if len(czesci) == 1:
        return None
    wynik, i, zdanie_serwera = [], 0, False
    while i < len(czesci):
        c = czesci[i]
        if not c:
            en, ile = "", 1
        elif c.startswith("„") and c.endswith("”"):  # linia ze słowami człowieka: zmienia się tylko cudzysłów
            en, ile = f"“{c[1:]}", 1
        elif c.startswith("- "):  # linia listy („- 3× mail do …”) to kawałek
            en, ile = _jedno(c, SRODEK), 1
        else:
            en, ile = _najkrotsze(czesci[i:], poziom)
            zdanie_serwera = zdanie_serwera or en is not None
        if en is None:
            return None
        wynik += [en, *czesci[i + ile : i + ile + 1]]
        i += ile + 1
    # Sama lista albo sam cytat to treść człowieka: kawałki dopuszczamy tylko obok zdania serwera.
    return "".join(wynik) if zdanie_serwera else None


def _najkrotsze(czesci: list[str], poziom: int) -> tuple[str | None, int]:
    """Zdanie z listy na początku `czesci` i z ilu z nich się składa (kawałki i odstępy, w jednej linii)."""
    for ile in range(1, 2 * SKLEJ, 2):
        if ile > len(czesci) or (ile > 1 and "\n" in czesci[ile - 2]):
            break
        calosc = "".join(czesci[:ile])
        if len(calosc) <= MAX_ZDANIA and (en := _jedno(calosc, poziom)) is not None:
            return en, ile
    return None, 1


def jak_osoba(tekst: str, *slowa: str | None, podpis: bool = False) -> str:
    """Wiadomość programu w języku osoby, do której idzie, poznanym po jej słowach od najnowszych (jezyk.py).
    Komunikator nie mówi nam o języku okna, więc to samo robi tu lista zdań serwera."""
    return po_angielsku(tekst, podpis) if pisze_po_angielsku(slowa) else tekst


# --- odpowiedź JSON ---------------------------------------------------------------------------------------------------
def przetlumacz(dane, pole: str = ""):
    """Ta sama odpowiedź z angielskimi zdaniami w polach z tekstem do pokazania."""
    if isinstance(dane, str):
        if pole in POLA_PODPISOW:
            return po_angielsku(dane, True)
        return po_angielsku(dane) if pole in POLA_ZDAN else dane
    if isinstance(dane, list):
        return [przetlumacz(x, pole) for x in dane]
    if isinstance(dane, dict):
        if KARTA_OKNA <= dane.keys():
            return dane
        podpisy = pole == "typy"  # słownik „rodzaj -> nazwa do pokazania”
        nowe = {k: przetlumacz(v, pole if podpisy else k) for k, v in dane.items()}
        return {**nowe, "tytul": tytul_po_angielsku(dane["tytul"])} if PROSBA_OKNA <= dane.keys() else nowe
    return dane


class JezykOkna:
    """Warstwa ASGI: przy `Accept-Language: en` podmienia zdania w odpowiedzi JSON. Pozostałe żądania i odpowiedzi
    (strumienie, pliki, strony) przechodzą bez dotykania."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        jezyk = dict(scope["headers"]).get(b"accept-language", b"").strip().lower()
        znak = OKNO_PO_ANGIELSKU.set({b"en": True, b"pl": False}.get(jezyk))
        try:
            await self._odpowiedz(scope, receive, send, en=jezyk == b"en")
        finally:
            OKNO_PO_ANGIELSKU.reset(znak)

    async def _odpowiedz(self, scope, receive, send, *, en: bool):
        if not en:
            return await self.app(scope, receive, send)
        start: dict | None = None
        zebrane = bytearray()

        async def wyslij(w):
            nonlocal start
            if w["type"] == "http.response.start":
                naglowki = {k.lower(): v for k, v in w.get("headers", [])}
                json_ = naglowki.get(b"content-type", b"").split(b";")[0].strip() == b"application/json"
                if json_ and b"content-encoding" not in naglowki:
                    start = w  # czeka na całą treść: zmieni się jej długość
                    return
                return await send(w)
            if start is None or w["type"] != "http.response.body":
                return await send(w)
            zebrane.extend(w.get("body", b""))
            dalej = w.get("more_body", False)
            if dalej and len(zebrane) <= MAX_ODPOWIEDZI:
                return
            tresc = bytes(zebrane)
            naglowki = start.get("headers", [])
            if not dalej and len(tresc) <= MAX_ODPOWIEDZI:
                tresc = _tresc(tresc)
                naglowki = [(k, str(len(tresc)).encode() if k.lower() == b"content-length" else v) for k, v in naglowki]
            poczatek, start = {**start, "headers": naglowki}, None
            await send(poczatek)
            await send({"type": "http.response.body", "body": tresc, "more_body": dalej})

        await self.app(scope, receive, wyslij)


def _tresc(tresc: bytes) -> bytes:
    try:
        dane = json.loads(tresc)
    except ValueError:
        return tresc
    nowe = przetlumacz(dane)
    return tresc if nowe == dane else json.dumps(nowe, ensure_ascii=False, separators=(",", ":")).encode()
