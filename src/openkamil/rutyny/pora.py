"""Pora rutyny: kiedy ma się uruchomić („codziennie o 9”, „w dni robocze o 8:30”, „co poniedziałek o 10”,
„pierwszego dnia miesiąca”, „co godzinę”), w strefie czasowej osoby.

`rozpoznaj()` czyta porę ze słów człowieka kodem, bez modelu AI: rutyna i zgoda na nią powstają tylko z tego, co
osoba naprawdę napisała. `nastepna()` liczy najbliższe uruchomienie (także przy zmianie czasu letniego)."""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openkamil.rutyny import pora_en
from openkamil.wolna_pora import swieto

CODZIENNIE, DNI_ROBOCZE, TYGODNIOWO, MIESIECZNIE, CO_MINUT, JEDNORAZOWO = (
    "codziennie",
    "dni_robocze",
    "tygodniowo",
    "miesiecznie",
    "co_minut",
    "jednorazowo",
)
MAX_POR = 1000  # tyle minionych pór liczymy
NAJKROCEJ_MIN = 15  # częściej rutyna nie rusza (każde uruchomienie to praca na koncie AI)
OSTATNI = -1  # dzień miesiąca: ostatni
CO_DWA = 2  # `co` przy tygodniowo: co drugi tydzień (starsze wersje programu to pole tu pomijają)
POLSKA = "Europe/Warsaw"

DNI = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")
_W_DZIEN = ("w pon.", "we wt.", "w śr.", "w czw.", "w pt.", "w sob.", "w niedz.")
_DNI_W = ("poniedziałki", "wtorki", "środy", "czwartki", "piątki", "soboty", "niedziele")


@dataclass(frozen=True)
class Pora:
    rodzaj: str
    godzina: int = 9
    minuta: int = 0
    dni: tuple[int, ...] = field(default=())  # tygodniowo: 0 = poniedziałek … 6 = niedziela
    dzien: int = 1  # miesięcznie: 1–31, OSTATNI albo ujemne od końca (-4 to trzy dni przed ostatnim)
    co: int = 60  # co_minut: co ile minut; tygodniowo: CO_DWA to co drugi tydzień
    # jednorazowo: dzień w strefie osoby (RRRR-MM-DD), godzina w `godzina` i `minuta`;
    # co drugi tydzień: dzień z tygodnia, w którym zadanie rusza (puste, dopóki nie zapisane)
    data: str = ""
    od: str = ""  # pierwszy dzień stałego zadania, gdy osoba podała, od kiedy (RRRR-MM-DD)
    do: str = ""  # ostatni dzień, włącznie (RRRR-MM-DD)
    razy: int = 0  # ile uruchomień zostało; 0 to bez limitu
    # Kilka godzin w ciągu dnia jako pary (godzina, minuta), rosnąco; puste przy jednej godzinie. `godzina` i `minuta`
    # to wtedy pierwsza z nich (tylko ją czytają starsze wersje programu).
    godziny: tuple[tuple[int, int], ...] = ()

    def __post_init__(self):
        if self.rodzaj not in (CODZIENNIE, DNI_ROBOCZE, TYGODNIOWO, MIESIECZNIE, CO_MINUT, JEDNORAZOWO):
            raise ValueError(f"nieznana pora: {self.rodzaj}")
        if not (0 <= self.godzina <= 23 and 0 <= self.minuta <= 59):
            raise ValueError("godzina poza zakresem")
        if self.rodzaj == TYGODNIOWO and (not self.dni or any(not 0 <= d <= 6 for d in self.dni)):
            raise ValueError("brak dni tygodnia")
        if self.rodzaj == MIESIECZNIE and not (-28 <= self.dzien <= OSTATNI or 1 <= self.dzien <= 31):
            raise ValueError("dzień miesiąca poza zakresem")
        if self.rodzaj == CO_MINUT and not NAJKROCEJ_MIN <= self.co <= 24 * 60:
            raise ValueError(f"najczęściej co {NAJKROCEJ_MIN} minut")
        if self.godziny:
            self._uporzadkuj_godziny()
        if self.rodzaj == JEDNORAZOWO or (self.co_dwa and self.data):
            date.fromisoformat(self.data)  # ValueError, gdy to nie jest dzień
        for dzien in (self.od, self.do):
            if dzien:
                date.fromisoformat(dzien)
        if not isinstance(self.razy, int) or self.razy < 0:
            raise ValueError("zła liczba uruchomień")

    def _uporzadkuj_godziny(self) -> None:
        if self.rodzaj in (CO_MINUT, JEDNORAZOWO):
            raise ValueError("kilka godzin ma tylko stałe zadanie o godzinach")
        godziny = tuple(sorted({(int(h), int(m)) for h, m in self.godziny}))
        if any(not (0 <= h <= 23 and 0 <= m <= 59) for h, m in godziny):
            raise ValueError("godzina poza zakresem")
        minuty = [h * 60 + m for h, m in godziny]
        odstepy = [(b - a) % (24 * 60) for a, b in zip(minuty, minuty[1:] + minuty[:1], strict=True)]
        if len(godziny) > 1 and min(odstepy) < NAJKROCEJ_MIN:
            raise ValueError(f"najczęściej co {NAJKROCEJ_MIN} minut")
        # Kto ustawia inną godzinę (`replace(pora, godzina=…)`), ten zastępuje nią wszystkie dotychczasowe.
        zostaja = len(godziny) > 1 and (self.godzina, self.minuta) == godziny[0]
        object.__setattr__(self, "godziny", godziny if zostaja else ())

    @property
    def pory_dnia(self) -> tuple[tuple[int, int], ...]:
        """Wszystkie godziny jednego dnia, rosnąco (przy zadaniu o godzinach, nie co ileś minut)."""
        return self.godziny or ((self.godzina, self.minuta),)

    def z_godzinami(self, godziny) -> Pora:
        """Ta sama pora (dni, koniec) o podanych godzinach; jedna albo więcej."""
        godziny = sorted({(int(h), int(m)) for h, m in godziny})
        (h, m), *_ = godziny
        return replace(self, godzina=h, minuta=m, godziny=tuple(godziny))

    @property
    def jednorazowa(self) -> bool:
        return self.rodzaj == JEDNORAZOWO

    @property
    def co_dwa(self) -> bool:
        return self.rodzaj == TYGODNIOWO and self.co == CO_DWA

    def zakotwiczona(self, po: datetime, strefa: str) -> Pora:
        """Zadanie co drugi tydzień dostaje przy zapisie tydzień, od którego liczy: ten z najbliższym uruchomieniem."""
        if not self.co_dwa or self.data:
            return self
        tz = strefa_tz(strefa)
        if self.od:  # od podanego dnia, także gdy już minął
            po = _lokalnie(date.fromisoformat(self.od), 0, 0, tz) - timedelta(seconds=1)
        return replace(self, data=self.nastepna(po, strefa).astimezone(tz).date().isoformat())

    def po_koncu(self, chwila: datetime, strefa: str) -> bool:
        """Ta chwila wypada po ostatnim dniu zadania."""
        chwila = chwila if chwila.tzinfo else chwila.replace(tzinfo=UTC)
        return bool(self.do) and chwila.astimezone(strefa_tz(strefa)).date() > date.fromisoformat(self.do)

    # --- zapis ---------------------------------------------------------------------------------------------------------

    def json(self) -> str:
        d = asdict(self)
        d["dni"] = list(self.dni)
        d["godziny"] = [list(g) for g in self.godziny]
        for pole in ("od", "do", "razy", "godziny"):
            if not d[pole]:
                del d[pole]  # zadania bez początku, końca i kilku godzin zapisują się jak dotąd
        return json.dumps(d)

    @staticmethod
    def z_json(tekst: str) -> Pora:
        """Po powrocie do starszej wersji w zapisie mogą być pola, których ta nie zna: pomija je (pierwszy termin i tak
        stoi osobno, w `nastepna`). Zapis, którego mimo to nie da się odczytać: ValueError."""
        try:
            d = {k: v for k, v in json.loads(tekst).items() if k in {f.name for f in fields(Pora)}}
            godziny = tuple(tuple(g) for g in d.get("godziny") or ())
            return Pora(**{**d, "dni": tuple(d.get("dni") or ()), "godziny": godziny})
        except (TypeError, AttributeError) as e:
            raise ValueError("nie umiem odczytać pory zadania") from e

    # --- opis dla człowieka -----------------------------------------------------------------------------------------

    @property
    def godz(self) -> str:
        return f"{self.godzina}:{self.minuta:02d}"

    def _o_ktorej(self) -> str:
        """„o 9:00”, „o 9:00, 12:00 i 16:00” albo, przy równych odstępach, „co 2 godziny od 8:00 do 16:00”."""
        if not self.godziny:
            return f"o {self.godz}"
        slowa = [f"{h}:{m:02d}" for h, m in self.godziny]
        if okno := rowny_krok(self.godziny):
            krok, (h, m), (do_h, do_m) = okno
            return f"{_co_ile(krok)} od {h}:{m:02d} do {do_h}:{do_m:02d}"
        return "o " + ", ".join(slowa[:-1]) + " i " + slowa[-1]

    def opis(self) -> str:
        if self.rodzaj == JEDNORAZOWO:
            d = date.fromisoformat(self.data)
            return f"{_W_DZIEN[d.weekday()]} {d.day}.{d.month:02d} o {self.godz}"
        if self.rodzaj == CODZIENNIE:
            return f"codziennie {self._o_ktorej()}"
        if self.rodzaj == DNI_ROBOCZE:
            return f"w dni robocze {self._o_ktorej()}"
        if self.rodzaj == TYGODNIOWO:
            dni = [_DNI_W[d] for d in sorted(self.dni)]
            lista = dni[0] if len(dni) == 1 else ", ".join(dni[:-1]) + " i " + dni[-1]
            opis = f"w {lista} {self._o_ktorej()}".replace("w wtorki", "we wtorki", 1)
            return f"co dwa tygodnie {opis}" if self.co_dwa else opis
        if self.rodzaj == MIESIECZNIE and self.dzien < OSTATNI:
            przed = "dzień" if self.dzien == -2 else f"{-self.dzien - 1} dni"
            return f"{przed} przed końcem każdego miesiąca {self._o_ktorej()}"
        if self.rodzaj == MIESIECZNIE:
            dzien = "ostatniego dnia" if self.dzien == OSTATNI else f"{self.dzien}. dnia"
            return f"{dzien} każdego miesiąca {self._o_ktorej()}"
        return _co_ile(self.co)

    # --- najbliższe uruchomienie ---------------------------------------------------------------------------------------

    def nastepna(self, po: datetime, strefa: str) -> datetime:
        """Najbliższe uruchomienie ściśle po chwili `po` (UTC na wejściu i na wyjściu)."""
        tz = strefa_tz(strefa)
        po = po.astimezone(UTC)
        if self.od and self.rodzaj != JEDNORAZOWO:  # przed pierwszym dniem nic nie rusza
            po = max(po, _lokalnie(date.fromisoformat(self.od), 0, 0, tz) - timedelta(seconds=1))
        lok = po.astimezone(tz)
        if self.rodzaj == JEDNORAZOWO:
            chwila = _lokalnie(date.fromisoformat(self.data), self.godzina, self.minuta, tz)
            if chwila <= po:
                raise ValueError("ten termin już minął")
            return chwila
        if self.rodzaj == CO_MINUT:
            polnoc = datetime.combine(lok.date(), time(0), tz)
            minuty = int((lok - polnoc).total_seconds() // 60)
            krok = (minuty // self.co + 1) * self.co
            kandydat = polnoc + timedelta(minutes=krok)
            if kandydat.date() != lok.date():  # po północy liczymy od nowa od 0:00
                kandydat = datetime.combine(lok.date() + timedelta(days=1), time(0), tz)
            return kandydat.astimezone(UTC)
        d = lok.date()
        for _ in range(400):
            if self._pasuje(d, strefa):
                # Najwcześniejsza z godzin dnia po `po`. Wiosną dwie mogą wypaść w tej samej chwili: jedno uruchomienie.
                chwile = [c for h, m in self.pory_dnia if (c := _lokalnie(d, h, m, tz)) > po]
                if chwile:
                    return min(chwile)
            d += timedelta(days=1)
        raise ValueError("brak terminu w ciągu roku")

    def ile_por(self, od: datetime, do: datetime, strefa: str) -> int:
        """Ile umówionych pór minęło od pory `od` (razem z nią) do chwili `do`."""
        if self.rodzaj == JEDNORAZOWO:
            return 1
        ile, pora = 0, od
        while pora <= do and ile < MAX_POR:
            ile, pora = ile + 1, self.nastepna(pora, strefa)
        return ile

    def _pasuje(self, d: date, strefa: str) -> bool:
        if self.rodzaj == CODZIENNIE:
            return True
        if self.rodzaj == DNI_ROBOCZE:
            # „W dni robocze” po polsku to nie Wigilia ani 11 listopada. Poza polską strefą świąt nie zgadujemy.
            return d.weekday() < 5 and not (strefa == POLSKA and swieto(d))
        if self.rodzaj == TYGODNIOWO:
            if d.weekday() not in self.dni:
                return False
            if not (self.co_dwa and self.data):
                return True
            kotwica = date.fromisoformat(self.data)
            return (d - timedelta(days=d.weekday()) - kotwica + timedelta(days=kotwica.weekday())).days % 14 == 0
        ostatni = ((d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
        dzien = ostatni + self.dzien + 1 if self.dzien < 0 else min(self.dzien, ostatni)
        return d.day == dzien

    @property
    def odstep(self) -> timedelta:
        """Przybliżony odstęp między uruchomieniami (do oceny, czy nadrabiać spóźnione)."""
        if self.rodzaj == CO_MINUT:
            return timedelta(minutes=self.co)
        if self.rodzaj == JEDNORAZOWO:
            return timedelta(days=365)
        if self.rodzaj in (CODZIENNIE, DNI_ROBOCZE):
            return timedelta(days=1)
        if self.rodzaj == TYGODNIOWO:
            return timedelta(days=(14 if self.co_dwa else 7) / len(self.dni))
        return timedelta(days=28)


def _co_ile(minuty: int) -> str:
    if minuty % 60:
        return f"co {minuty} minut"
    h = minuty // 60
    return "co godzinę" if h == 1 else f"co {h} godziny" if h in (2, 3, 4) else f"co {h} godzin"


def rowny_krok(godziny: tuple[tuple[int, int], ...]) -> tuple[int, tuple[int, int], tuple[int, int]] | None:
    """(odstęp w minutach, pierwsza, ostatnia), gdy godzin jest co najmniej cztery i idą równo, także przez północ;
    inaczej None (krótką listę czytamy wprost)."""
    if len(godziny) < 4:
        return None
    minuty = [h * 60 + m for h, m in godziny]
    przerwy = [(b - a) % (24 * 60) for a, b in zip(minuty, minuty[1:] + minuty[:1], strict=True)]
    najdluzsza = przerwy.index(max(przerwy))
    reszta = przerwy[:najdluzsza] + przerwy[najdluzsza + 1 :]
    if len(set(reszta)) != 1:
        return None
    if przerwy[najdluzsza] == reszta[0]:  # równo przez całą dobę
        return reszta[0], godziny[0], godziny[-1]
    return reszta[0], godziny[(najdluzsza + 1) % len(godziny)], godziny[najdluzsza]


def _lokalnie(d: date, h: int, m: int, tz: tzinfo) -> datetime:
    """Godzina zegarowa w strefie osoby jako UTC. Godzina, której nie ma (zmiana czasu na letni), przesuwa się
    o godzinę do przodu."""
    chwila = datetime.combine(d, time(h, m), tz)
    utc = chwila.astimezone(UTC)
    if utc.astimezone(tz).replace(tzinfo=None) != chwila.replace(tzinfo=None):
        utc = (chwila + timedelta(hours=1)).astimezone(UTC)
    return utc


# --- strefa czasowa ------------------------------------------------------------------------------------------------


def strefa_tz(strefa: str) -> tzinfo:
    """Strefa IANA („Europe/Warsaw”) albo stałe przesunięcie („+01:00”), gdy komputer nie zna nazwy strefy."""
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", strefa or "")
    if m:
        znak = 1 if m.group(1) == "+" else -1
        return timezone(znak * timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))
    try:
        return ZoneInfo(strefa)
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


def strefa_komputera() -> str:
    """Strefa czasowa tego komputera: nazwa IANA, gdy da się ją ustalić, inaczej bieżące przesunięcie."""
    tz = os.environ.get("TZ", "").strip().lstrip(":")
    if tz and _znana(tz):
        return tz
    if sys.platform == "win32":
        from openkamil import windows

        if (nazwa := windows.strefa()) and _znana(nazwa):
            return nazwa
    try:
        cel = str(Path("/etc/localtime").resolve())
        if "zoneinfo/" in cel and _znana(nazwa := cel.split("zoneinfo/", 1)[1]):
            return nazwa
    except OSError:
        pass
    przes = datetime.now().astimezone().utcoffset() or timedelta(0)
    minuty = int(przes.total_seconds() // 60)
    znak = "+" if minuty >= 0 else "-"
    return f"{znak}{abs(minuty) // 60:02d}:{abs(minuty) % 60:02d}"


def _znana(nazwa: str) -> bool:
    try:
        ZoneInfo(nazwa)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


# --- słowa człowieka -> pora -----------------------------------------------------------------------------------------


def _bez_ogonkow(t: str) -> str:
    t = t.replace("ł", "l").replace("Ł", "L")
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn").lower()


# Rdzenie nazw dni bez polskich znaków: poniedziałek/poniedziałki/poniedziałku, środa/środę/środy itd.
_DZIEN_RDZEN = (r"poniedzial\w*", r"wtor\w*", r"srod\w*", r"czwart\w*", r"piat\w*", r"sobot\w*", r"niedziel\w*")
_DZIEN = re.compile("|".join(f"(?P<d{i}>\\b{r})" for i, r in enumerate(_DZIEN_RDZEN)))
_GODZINA = re.compile(
    r"\bo\s+(?:godz(?:inie|\.)?\s+)?(?P<h>\d{1,2})(?:(?P<sep>[:.]|\s(?=(?:00|15|30|45)\b))(?P<m>\d{2}))?"
    r"(?:\s*(?P<pora>rano|z rana|wieczorem|wieczor|po poludniu|po poł|w nocy|w poludnie))?"
)
# „codziennie 8:30” bez „o”. Godziny po „od”, „do” i „z” to zakres albo to, z czego osoba rezygnuje.
_SAMA_GODZINA = re.compile(
    r"(?<!\bod )(?<!\bdo )(?<!\bz )(?<![\d:.])\b(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)\b(?![:.]\d)"
)
_PO_DNIU = re.compile(  # „jutro 8:30”, „w piątek 15:00”, „23.12 12:00”, „23.12.2026, 12:00”
    r"\b(?:(?:jutro|pojutrze|dzis|dzisiaj|poniedzial\w*|wtor\w*|srod\w*|czwart\w*|piat\w*|sobot\w*|niedziel\w*)\s+"
    r"|\d{1,2}\.\d{1,2}(?:\.\d{4})?(?:,\s*|\s+))\d{1,2}:\d{2}\b"
)
_DATA_ISO = re.compile(r"\b(?P<r>20\d\d)-(?P<m>\d\d)-(?P<d>\d\d)(?:[Tt](?=\d)|(?!\d))")
_LICZBY = {
    "pierwszego": 1, "drugiego": 2, "trzeciego": 3, "czwartego": 4, "piatego": 5, "szostego": 6, "siodmego": 7,
    "osmego": 8, "dziewiatego": 9, "dziesiatego": 10, "pietnastego": 15, "dwudziestego": 20,
}  # fmt: skip
_SLOWNIE_GODZ = {"dziewiatej": 9, "osmej": 8, "siodmej": 7, "dziesiatej": 10, "jedenastej": 11, "dwunastej": 12,
                 "szostej": 6, "piatej": 5, "szesnastej": 16, "siedemnastej": 17, "osiemnastej": 18}  # fmt: skip


# Słowa, po których „o 3” naprawdę znaczy trzecią w nocy albo nad ranem.
_NOCA = re.compile(r"\b(?:rano|rana|ranem|rankiem|noc\w*|swit\w*|poran\w*)\b")


def _bez_pory_dnia(t: str, h: int, mi: int, cyfry: str, rano: bool, doslownie: bool) -> int:
    """„O 3” bez pory dnia to 15:00, nigdy po cichu środek nocy. Dosłownie zostają: godzina cyframi w zapisie 24-godzinnym
    („3:00”, „4.15”, „03”), „o 3 w nocy”, „o 4 rano”, a w stałej porze i przy poprawce porannej („o piątej” zamiast 8:00)
    także 5 i 6. O gołe „o 3” w stałym zadaniu narzędzie każe zapytać (`narzedzia_rutyn._noc_czy_dzien`)."""
    if doslownie or not 1 <= h <= 6 or cyfry.startswith("0") or mi % 15 or _NOCA.search(t) or (rano and h >= 5):
        return h
    return h + 12


def _godzina(t: str, sama: bool = False, rano: bool = False, doslownie: bool = False) -> tuple[int, int] | None:
    """`sama`: liczy się też „8:30” bez „o” (w stałej porze i w krótkiej odpowiedzi, nie w dowolnym zdaniu).
    `rano`: stała pora albo poprawka porannej, więc „o 6” to 6:00. `doslownie`: bez dodawania 12 od programu."""
    if re.search(r"\bo polnocy\b", t):
        return 0, 0
    if re.search(r"\bw poludnie\b|\bo poludniu\b", t):
        return 12, 0
    m = _GODZINA.search(t)
    if m:
        h, mi = int(m.group("h")), int(m.group("m") or 0)
        pora = m.group("pora") or ""
        wieczorem = "wiecz" in pora or "po pol" in pora or (not pora and re.search(r"\bwieczor\w*|\bpo poludniu\b", t))
        if wieczorem and h < 12:
            h += 12
        elif not pora:
            h = _bez_pory_dnia(t, h, mi, m.group("h"), rano, doslownie or m.group("sep") in (":", "."))
        if "nocy" in pora and h == 12:
            h = 0
        return (h, mi) if h <= 23 and mi <= 59 else None
    m = re.search(r"\bo\s+(" + "|".join(_SLOWNIE_GODZ) + r")\b", t)
    if m:
        h = _SLOWNIE_GODZ[m.group(1)]
        if h < 12 and re.search(r"\bwieczor\w*|\bpo poludniu\b", t):
            return h + 12, 0
        return _bez_pory_dnia(t, h, 0, "", rano, doslownie), 0
    pozniej = 12 if re.search(r"\bwieczor\w*|\bpo poludniu\b", t) else 0
    if m := re.search(r"\bwpol do\s+(" + "|".join(_SLOWNIE_GODZ) + r")\b", t):
        h = _SLOWNIE_GODZ[m.group(1)] - 1
        return (h + pozniej if pozniej and h < 12 else _bez_pory_dnia(t, h, 30, "", rano, doslownie)), 30
    if sama and (m := _SAMA_GODZINA.search(t)):
        h, mi = int(m["h"]), int(m["m"])
        return (h + pozniej if pozniej and h < 12 else h), mi  # z dwukropkiem: dokładnie ta godzina
    return None


_MNOGIE = {"poniedzialki", "wtorki", "srody", "czwartki", "piatki", "soboty", "niedziele"}
# „środy” i „soboty” to też dopełniacz: po tych słowach to jeden dzień („od środy”), a nie „w środy”.
_DOPELNIACZ_PO = re.compile(r"\b(?:od|do|z|ze)\s+(?:(?:przyszlej|nastepnej|najblizszej|kolejnej|tej)\s+)?$")
_POWTARZALNIE = re.compile(r"\b(?:co|kazd\w*|w kazd\w*)\s+(?:tydzien\s+)?(?:we?\s+)?$")


def _od_dnia_tygodnia(t: str) -> set[int]:
    """Dzień z „od środy”, gdy to start, a nie początek zakresu „od … do …”."""
    zakresy = [z.span() for z in re.finditer(rf"\b{_ZAKRES_DNI}", t)]
    for m in _DZIEN.finditer(t):
        od = re.search(r"\bod\s+(?:\w+(?:ej|ego)\s+)?$", t[: m.start()])
        if od and not any(a <= m.start() < b for a, b in zakresy):
            return {next(i for i in range(7) if m.group(f"d{i}"))}
    return set()


def _dni_powtarzalne(t: str, oryginal: str) -> tuple[int, ...]:
    """Dni tygodnia, które się powtarzają: „co poniedziałek”, „w każdy wtorek”, „w piątki”. Samo „w poniedziałek”
    to jednorazowy termin, nie rutyna. Wyliczenie, którego pierwszy dzień należy do treści („zapytaj o plany na
    czwartek i piątek”), należy do niej w całości: nie dokłada dni do pory."""
    dni = set()
    zakresy = [z.span() for z in re.finditer(rf"\b{_ZAKRES_DNI}", t)]
    pora_do = tresc_do = None  # koniec ostatniego dnia z pory i ostatniego z treści zadania
    for m in _DZIEN.finditer(t):
        i = next(i for i in range(7) if m.group(f"d{i}"))
        slowo = m.group(0)
        mnogie = slowo in _MNOGIE and not (slowo == "niedziele" and "niedzielę" in oryginal)
        if _DOPELNIACZ_PO.search(t[: m.start()]) and not any(a <= m.start() < b for a, b in zakresy):
            mnogie = False
        lacznik = re.search(r"(\b(?:i|oraz)|,)\s*(?:we?\s+)?$", t[: m.start()])
        if mnogie or _POWTARZALNIE.search(t[: m.start()]):
            dni.add(i)
        elif dni and lacznik and not (tresc_do is not None and _DALSZY_DZIEN.fullmatch(t, tresc_do, m.start())):
            # „co poniedziałek i czwartek”. Po treści sam przecinek to za mało: dzień musi stać przy godzinie.
            if lacznik[1] == "," and not (_DALSZY_DZIEN.fullmatch(t, pora_do, m.start()) or _przy_dniu_godzina(t, m)):
                tresc_do = m.end()
                continue
            dni.add(i)
        else:
            tresc_do = m.end()
            continue
        pora_do = m.end()
    return tuple(sorted(dni))


# Sam spójnik między dniami: następny dzień należy do tego samego wyliczenia co poprzedni.
_DALSZY_DZIEN = re.compile(r"(?:\s*,\s*(?:(?:i|oraz)\s+)?|\s+(?:i|oraz)\s+)(?:(?:na|we?|o|za|do|z|ze)\s+)?")


def _przy_dniu_godzina(t: str, dzien: re.Match) -> bool:
    """„o 9, w środę” albo „w środę o 10”."""
    return bool(
        re.compile(rf"\s*(?:[,–—-]\s*)?(?:{_GODZINA_OBOK})").match(t, dzien.end())
        or re.search(rf"\b(?:{_GODZINA_OBOK})\s*,\s*(?:we?\s+)?$", t[: dzien.start()])
    )


# Powtarzanie, którego rutyny nie znają. Lepiej powiedzieć to osobie, niż ustawić co tydzień albo tylko raz.
_RZADZIEJ = re.compile(
    r"\bco\s+(?:drug\w*|trzec\w*|czwart(?:y|a|ego)|dwa|dwie|trzy|cztery|\d+)\s+"
    r"(?:dni\b|dzien|tydzien|tygodni\w*|miesi\w*|" + "|".join(_DZIEN_RDZEN) + r")|\bco\s+(?:kwartal|pol\s+roku|rok\b)"
)


# Co drugi tydzień to jedyne rzadsze powtarzanie, które umiemy. „Co drugi wtorek miesiąca” to coś innego.
_CO_DWA = re.compile(
    r"\bco\s+(?:(?P<tydzien>drugi\s+tydzien|(?:dwa|2)\s+tygodnie)\b|drug(?:i|a|iego)\s+(?=(?:"
    + "|".join(_DZIEN_RDZEN)
    + r")\b(?!\s+(?:w\s+)?(?:kazdym\s+)?miesiac)))"
)


# Inne słowa na porę, którą już umiemy.
_INACZEJ = tuple(
    (re.compile(rf"\b(?:{wzor})\b"), jak)
    for wzor, jak in (
        (r"co pol godziny", "co 30 minut"),
        (r"co kwadrans", "co 15 minut"),
        (r"co dwie godziny", "co 2 godziny"),
        (r"co trzy godziny", "co 3 godziny"),
        (r"co cztery godziny", "co 4 godziny"),
        (r"co szesc godzin", "co 6 godzin"),
        (r"w kazdy weekend|co weekend|w weekendy", "w soboty i niedziele"),
        (r"raz dziennie|(?:w )?kazdy dzien(?! roboczy| powszedni)", "codziennie"),
        (r"raz w tygodniu", "co tydzien"),
        (r"raz w miesiacu", "co miesiac"),
    )
)
# Tego rutyna nie zrobi. Lepiej powiedzieć to osobie, niż po cichu ustawić coś innego.
_NIE_UMIEMY = re.compile(
    r"\bo\s+\d{1,2}(?:[:.]\d\d)?\s*(?:i|oraz)\s+"  # dwie godziny naraz: „o 8 i 16”
    r"(?:o\s+\d{1,2}|\d{1,2}[:.]\d\d|\d{1,2}(?=\s*(?:$|[,;!?]|\.(?!\d))))"
    r"|\b(?:dzien|dnia) (?:robocz\w+|powszedni\w*) (?:kazdego )?miesiaca\b"
)
_CO_ILE_TYLKO_CZASEM = re.compile(
    r"\bod\s+\d{1,2}(?:[:.]\d\d)?\s+do\s+\d|\bdni (?:robocze|powszednie)\b|\bw godzinach\b"
)
_WYJATEK = r"(?:weekend\w*|" + "|".join(_DZIEN_RDZEN) + r")"
_OPROCZ = re.compile(
    rf"\b(?:(?:oprocz|poza|z wyjatkiem)\s+({_WYJATEK}(?:(?:\s*,\s*|\s+i\s+|\s+oraz\s+){_WYJATEK})*)|bez (weekendow))\b"
)
_ZAKRES_DNI = r"od (" + "|".join(_DZIEN_RDZEN) + r") do (" + "|".join(_DZIEN_RDZEN) + r")\b"
_ZAKRES = re.compile(  # „od poniedziałku do czwartku” jako pora, nie jako okres w treści raportu
    rf"(?:^|\bcodziennie\s+|\bo\s+\d{{1,2}}(?:[:.]\d\d)?\s+){_ZAKRES_DNI}|\b{_ZAKRES_DNI}(?=\s+o\s+\d)"
)


# Dzień liczony od końca miesiąca.
_DNI_SLOWNIE = {"jeden": 1, "dwa": 2, "trzy": 3, "cztery": 4, "piec": 5, "szesc": 6, "siedem": 7, "osiem": 8,
                "dziewiec": 9, "dziesiec": 10}  # fmt: skip
_OD_KONCA = re.compile(
    r"\b(?:(?P<n>\d{1,2}|" + "|".join(_DNI_SLOWNIE) + r")\s+)?(?:dni|dzien)\s+przed\s+(?:koncem|ostatnim\s+dniem)\s+"
    r"(?:(?:kazdego|tego|nastepnego|przyszlego)\s+)?miesiaca\b"
    r"|\b(?P<przed>przedostatni(?:ego|m)?)\s+(?:dzien|dnia|dniu)\s+(?:(?:kazdego|tego)\s+)?miesiaca\b"
)
# Miejsce w miesiącu, którego nie umiemy („w połowie miesiąca”, „w drugi wtorek miesiąca”). Bez tego samo „każdego
# miesiąca” po cichu ustawiłoby 1. dzień. „Raport z końca miesiąca” to treść, nie pora.
_GDZIES_W_MIESIACU = re.compile(
    r"(?P<tresc>\b(?:z|za|o)\s+)?"
    r"\b(?:(?:koniec|koncem|konca|polow\w*|srodk\w*|ostatni\w*|przedostatni\w*|tydzien|tygodni\w*|dni|dzien|dnia|dniu|"
    r"robocz\w*|przed|po|" + "|".join(_DZIEN_RDZEN) + r")\s+)+"
    r"(?:(?:w|we|kazdego|kazdym|tego|danego|nastepnego|przyszlego)\s+)*miesiac(?:a|u)\b"
)
_KTORY_DZIEN_MIESIACA = re.compile(
    r"\b(?:pierwsz\w*|drug\w*|trzec\w*|czwart\w*|ostatni\w*)\s+(?:" + "|".join(_DZIEN_RDZEN) + r")\s+"
    r"(?:(?:w|kazdego|kazdym|tego)\s+)*miesiac"
)
_CO_MIESIAC = re.compile(r"\bkazd\w*|\bco miesiac\b|\bprzypominaj|\bmiesiecznie\b")


def _od_konca(t: str) -> int | None:
    """„3 dni przed końcem miesiąca” → -4, „przedostatniego dnia miesiąca” → -2 (`Pora.dzien`)."""
    if not (m := _OD_KONCA.search(t)):
        return None
    if m.group("przed"):
        return -2
    n = m.group("n")
    ile = 1 if n is None else int(n) if n.isdigit() else _DNI_SLOWNIE[n]
    return -(ile + 1) if 1 <= ile <= 27 else None


def _gdzies_w_miesiacu(t: str) -> bool:
    return any(not m.group("tresc") for m in _GDZIES_W_MIESIACU.finditer(t))


def _ktory_dzien(slowo: str) -> int:
    m = _DZIEN.search(slowo)
    return next(i for i in range(7) if m.group(f"d{i}"))


# Dni, z których osoba rezygnuje: „nie w weekendy”, „w piątki nie”, „bez sobót”. Tylko liczba mnoga, „weekendy”
# i „każdy …”: „w piątek nie” to zwykle jeden dzień, nie stała zasada.
_MNOGI = (
    r"(?:poniedzialki|wtorki|srody|czwartki|piatki|soboty|niedziele|weekendy|(?:kazd\w+|co)\s+(?:weekend|poniedzialek"
    r"|wtorek|srode|sroda|czwartek|piatek|sobote|sobota|niedziele|niedziela))\b"
)
_DOPELNIACZ = r"(?:poniedzialkow|wtorkow|srod|czwartkow|piatkow|sobot|niedziel|weekendow)\b"
_W = r"(?:(?:w|we)\s+)?"
# Po przecinku bez „w”: w „nie w poniedziałki, we wtorki” wtorki to nowy dzień, nie następny odrzucony.
_LISTA = rf"{_W}{_MNOGI}(?:(?:\s+(?:i|oraz|ani)\s+{_W}|\s*,\s*){_MNOGI})*"
_CZASOWNIK = (  # tylko do Kamila albo o zadaniu: „w piątki nie robimy spotkań” to nie rezygnacja z dnia
    r"(?:wysylaj|wysyla|przysylaj|przysyla|przychodzi|przychodza|chodzi|leci|dziala|rob|robi|pisz|pisze|uruchamiaj"
    r"|odpalaj|sprawdzaj|przypominaj|dawaj|daj|chce|trzeba|potrzeba|potrzebuje|musisz)\b"
)
_BEZ_DNI = (
    re.compile(rf"\bbez\s+({_DOPELNIACZ}(?:(?:\s+(?:i|oraz)\s+|\s*,\s*){_DOPELNIACZ})*)"),
    re.compile(rf"\b(?:nie|nigdy)\s+(?:(?:juz\s+|tez\s+)?{_CZASOWNIK}\s+(?:(?:mi|tego|go|ich|to|juz)\s+)*)?({_LISTA})"),
    re.compile(rf"\b({_LISTA})\s+(?:(?:juz|to|tez|akurat|tego|mi)\s+)*nie(?=\s*(?:$|[.,;!)?]|{_CZASOWNIK}))"),
)
# Dzień w dowolnej formie i przeczenie w tym samym zdaniu (PL i EN): sygnał, że porę lepiej rozumie model.
_SLOWO_DNIA = (
    r"(?:"
    + "|".join(_DZIEN_RDZEN)
    + r"|(?:pon|pn|wto|wt|sr|czw|pt|sob|niedz|ndz|nd)\b|weekend\w*|dni\b|swiet\w*|tygodni\w*"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|weekdays?\b|holidays?\b|days\b)"
)
_PRZECZENIE = r"(?:nie|bez|nigdy|oprocz|poza|wyjatkiem|not|no|skip\w*|except|without|never|don'?t)\b"
_KONIEC_ZDANIA = re.compile(
    r"[!?\n]+|(?<!pon)(?<!wt)(?<!sr)(?<!czw)(?<!pt)(?<!sob)(?<!nd)(?<!niedz)(?<!pn)(?<!wto)(?<!ndz)\.\s+"
)
# Słowa o powtarzaniu, których program nie musi rozumieć („co pon”, „w każdy pt”).
_RYTM = re.compile(
    r"\bkazd\w+|\bcodzien\w*|\bevery\b|\beach\b|\bdaily\b|\bweekly\b|\bmonthly\b"
    rf"|\bco\s+(?:drug\w+\s+)?(?:{_SLOWO_DNIA}|dzien|dnia|rano|wiecz\w*|tydz\w*|miesi\w*|godzin\w*|\d)"
)


# Dzień, który osoba każe zdjąć („ale usuń wtorek”, “and remove Tuesday”) albo zostawić („nie usuwaj wtorku”).
_DZIEN_ZDEJMOWANY = (
    r"(?:poniedzial(?:ek|ki)|wtor(?:ek|ki)|srod[aey]|czwart(?:ek|ki)|piat(?:ek|ki)|sobot[aey]|niedziel[aei]|weekendy?"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|weekends?)\b(?!')"
)
_DNI_ZDEJMOWANE = (  # „wtorek i czwartek”; po „i” dzień z własnym „dodaj” należy już do dokładanych
    rf"{_DZIEN_ZDEJMOWANY}(?:(?:\s*,\s*|\s+(?:i|oraz|and)\s+){_DZIEN_ZDEJMOWANY}(?!\s+(?:dodaj|doloz|dorzuc)))*"
)
_USUWAJ = r"(?:usun\w*|wywal\w*|wyrzuc\w*|skresl\w*|wykresl\w*|skasuj|zdejm\w*|zabierz|odejm\w*)"
_PO_ZDJETYM = (  # po dniu nic, co robiłoby z niego treść („usuń piątek z raportu”)
    r"(?=\s*(?:$|[.,;:!?)]|(?:i|oraz|a|ale|and|but|please|pls|prosze|too|tez|z\s+(?:dni|harmonogramu)"
    r"|from\s+(?:the\s+)?(?:schedule|days))\b))"
)
_USUN = re.compile(
    rf"\b{_USUWAJ}\s+(?:(?:mi|tez|jeszcze)\s+)*(?P<po>{_DNI_ZDEJMOWANE}){_PO_ZDJETYM}"
    rf"|\b(?P<przed>{_DZIEN_ZDEJMOWANY})\s+{_USUWAJ}{_PO_ZDJETYM}"  # „a wtorek wywal”
    rf"|\b(?:remove|drop|delete)\s+(?:the\s+)?(?P<en>{_DNI_ZDEJMOWANE}){_PO_ZDJETYM}"
)
_DZIEN_ZOSTAWIANY = rf"(?:{'|'.join(_DZIEN_RDZEN)}|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|weekend\w*)\b"
_DNI_ZOSTAWIANE = rf"{_DZIEN_ZOSTAWIANY}(?:(?:\s*,\s*|\s+(?:i|oraz|ani|and|or|nor)\s+){_DZIEN_ZOSTAWIANY})*"
_NIE_USUWAJ = r"nie\s+(?:usuwaj|kasuj|wywalaj|wyrzucaj|skreslaj|zdejmuj|zabieraj|ruszaj)\b"
_ZOSTAW = re.compile(
    rf"\b(?:{_NIE_USUWAJ}\s+(?:(?:mi|tez)\s+)*{_DNI_ZOSTAWIANE}|{_DNI_ZOSTAWIANE}\s+{_NIE_USUWAJ}"
    rf"|(?:don'?t|do\s+not)\s+(?:remove|delete|drop|touch)\s+(?:the\s+)?{_DNI_ZOSTAWIANE})"
    r"(?:\s*,\s*(?:tylko|only)(?=\s+(?:dodaj|doloz|dorzuc|add)\b))?"  # „nie usuwaj wtorku, tylko dodaj środę”
)


def _bez_zostawianych(tekst: str) -> str:
    """Tekst bez „nie usuwaj wtorku”: to prośba, żeby dzień został, a nie przeczenie przy dniach."""
    tekst = unicodedata.normalize("NFC", tekst)  # litera z osobnym ogonkiem przesunęłaby miejsce cięcia
    for m in reversed(list(_ZOSTAW.finditer(_bez_ogonkow(tekst).replace("’", "'")))):
        tekst = tekst[: m.start()] + tekst[m.end() :]
    return tekst


def usuwane_dni(tekst: str) -> set[int]:
    """Dni, które osoba w tym samym zdaniu każe zdjąć („dołóż środę, ale usuń wtorek”)."""
    dni: set[int] = set()
    for m in _USUN.finditer(_bez_ogonkow(_bez_zostawianych(tekst))):
        for x in re.findall(_DZIEN_ZDEJMOWANY, next(g for g in m.groups() if g)):
            if x.startswith("weekend"):
                dni |= {5, 6}
            elif x.rstrip("s").endswith("day"):
                dni.add(_DNI_EN.index(x[:3]))
            else:
                dni.add(_ktory_dzien(x))
    return dni


def _norm(tekst: str) -> str:
    tekst = _bez_zostawianych(tekst)
    tekst = _NIE_TYLKO.sub(" ", tekst)  # „nie tylko w dni robocze” to nie rezygnacja z tych dni
    return " ".join(_bez_ogonkow(_po_polsku(_na_jako_o(tekst))).split())


def _wykluczone(t: str) -> tuple[set[int], str]:
    """Dni, z których osoba rezygnuje, i ten sam tekst bez tych słów (żeby nie stały się dniami uruchomienia)."""
    bez: set[int] = set()

    def zapisz(m: re.Match) -> str:
        for x in re.findall(_WYJATEK, next(g for g in m.groups() if g)):
            bez.update((5, 6) if x.startswith("weekend") else (_ktory_dzien(x),))
        return " "

    for wzor in (_OPROCZ, *_BEZ_DNI):
        t = wzor.sub(zapisz, t)
    return bez, t


def wykluczone_dni(tekst: str) -> set[int]:
    return _wykluczone(_norm(tekst))[0]


def przeczy_dniom(tekst: str) -> bool:
    """Przeczenie przy dniach, choćby program nie umiał go przełożyć na porę („w piątki to ja raczej nie”)."""
    t = _NIE_TYLKO.sub(" ", _bez_ogonkow(_bez_zostawianych(tekst)).replace("’", "'"))
    return any(re.search(rf"\b{_SLOWO_DNIA}", z) and re.search(rf"\b{_PRZECZENIE}", z) for z in _KONIEC_ZDANIA.split(t))


def mowi_o_porze(tekst: str, *, sam_dzien: bool = False) -> bool:
    """W słowach jest powtarzanie (przy `sam_dzien` wystarcza nazwa dnia: zadanie już jest stałe)."""
    t = _bez_ogonkow(tekst)
    return _RYTM.search(t) is not None or (sam_dzien and re.search(rf"\b{_SLOWO_DNIA}", t) is not None)


def nazwane_dni(tekst: str) -> set[int]:
    """Dni, które osoba sama nazwała jako porę („i w soboty”, „w weekendy”), bez tych z treści („sprzedaż z soboty”)."""
    t = _STARE.sub(" ", _wykluczone(_norm(tekst))[1])
    dni = {i for m in _DZIEN_PORY.finditer(t) for i in range(7) if m.group(f"d{i}")}
    return dni | ({5, 6} if re.search(r"\bw weekendy\b", t) else set())


def pora_dnia(tekst: str) -> bool:
    return _PORA_DNIA.search(_bez_ogonkow(tekst)) is not None


def godzina_ze_slow(tekst: str) -> tuple[int, int] | None:
    """Godzina, którą osoba podała wprost („o 6:45”, „8:30”), bez tej, z której rezygnuje („nie o 8”)."""
    return _godzina(_STARE.sub(" ", _wykluczone(_norm(tekst))[1]), sama=True, rano=True)


def dni_pory(pora: Pora) -> set[int]:
    return set({CODZIENNIE: range(7), DNI_ROBOCZE: range(5), TYGODNIOWO: pora.dni}.get(pora.rodzaj, ()))


def _bez_dni(pora: Pora, bez: set[int]) -> Pora | None:
    """Pora po zdjęciu dni. None: nie zostaje żaden albo ta pora nie zna dni tygodnia."""
    bylo = dni_pory(pora)
    dni = tuple(sorted(bylo - bez))
    if not dni:
        return None
    if set(dni) == bylo:
        return pora
    if dni == (0, 1, 2, 3, 4) and not pora.co_dwa:
        return replace(pora, rodzaj=DNI_ROBOCZE, dni=())
    return replace(pora, rodzaj=TYGODNIOWO, dni=dni)


def nic_nie_zostaje(baza: Pora | None, tekst: str) -> bool:
    """Po zdjęciu dni, z których osoba rezygnuje, nie ma w który dzień uruchamiać."""
    bez, t = _wykluczone(_norm(tekst))
    if not bez:
        return False
    pora = rozpoznaj(t) or (baza and (popraw(baza, t) or baza))
    return bool(pora) and bool(dni_pory(pora)) and dni_pory(pora) <= bez


def _o_ktorej(t: str) -> tuple[int, int]:
    """Godzina stałej pory; gdy osoba jej nie podała: rano 9:00, po południu 15:00, wieczorem 18:00."""
    bez_godziny = (18, 0) if re.search(r"\bwieczorem\b", t) else (15, 0) if re.search(r"\bpo poludniu\b", t) else (9, 0)
    return _godzina(t, sama=True, rano=True) or bez_godziny


def z_dni(dni: set[int], g: tuple[int, int], co_dwa: bool = False) -> Pora:
    """Pora na te dni tygodnia: cały tydzień to „codziennie”, poniedziałek–piątek to „dni robocze”."""
    if not co_dwa and len(dni) == 7:
        return Pora(CODZIENNIE, *g)
    if not co_dwa and dni == set(range(5)):
        return Pora(DNI_ROBOCZE, *g)
    return Pora(TYGODNIOWO, *g, dni=tuple(sorted(dni)), co=CO_DWA if co_dwa else 60)


def _z_zakresem(t: str, tekst: str) -> Pora | None:
    """Stała pora, także z zakresem dni „od … do …” (też przez niedzielę). Zakres, który opisuje treść („w piątki
    raport od poniedziałku do soboty”), nie dokłada dni. Poniedziałek–piątek czyta `_powtarzalna`."""
    zakresy = []
    for m in re.finditer(rf"\b{_ZAKRES_DNI}", t):
        od, do = (_ktory_dzien(x) for x in m.groups())
        if (od, do) != (0, 4):
            zakresy.append((m, {(od + i) % 7 for i in range((do - od) % 7 + 1)}))
    cala = _powtarzalna(t, tekst)
    if not zakresy:
        return cala
    reszta = t
    for m, _ in reversed(zakresy):
        reszta = f"{reszta[: m.start()]} {reszta[m.end() :]}"
    inna = _powtarzalna(reszta, tekst)
    w_miejscu = _ZAKRES.search(t) is not None
    if not w_miejscu and not (inna is None and cala is not None and cala.rodzaj == TYGODNIOWO):
        return inna  # zakres z treści zadania
    dni = set().union(*(d for _, d in zakresy))
    wlasne = inna is not None and (
        inna.rodzaj in (DNI_ROBOCZE, MIESIECZNIE, CO_MINUT)
        or (inna.rodzaj == TYGODNIOWO and bool(_dni_powtarzalne(reszta, tekst.lower())))
    )
    if not wlasne:
        return z_dni(dni, _o_ktorej(t))
    obok = any(  # „od poniedziałku do środy i w soboty”
        re.match(r"\s*(?:o\s+[\d:.]+\s*)?(?:i|oraz|,)\s", t[m.end() :])
        or re.search(r"(?:\bi|\boraz|,)\s*$", t[: m.start()])
        for m, _ in zakresy
    )
    return z_dni(dni | dni_pory(inna), _o_ktorej(t)) if obok and dni_pory(inna) else inna


# Skróty dni („pon”, „śr.”, „pt”, „nd”): rozwijamy je na całe słowo przed czytaniem pory, więc działają wszędzie tak
# samo jak pełne nazwy. Samo „pt.” to też „pod tytułem”, dlatego skrót liczy się tylko w miejscu dnia.
_SKROT = r"(?:pon|pn|wto|wt|[śs]r|czw|pt|sob|niedz|ndz|nd)"
_SKROTY_DNI = {"pon": 0, "pn": 0, "wto": 1, "wt": 1, "śr": 2, "sr": 2, "czw": 3, "pt": 4, "sob": 5, "niedz": 6,
               "ndz": 6, "nd": 6}  # fmt: skip
_BIERNIK = ("poniedziałek", "wtorek", "środę", "czwartek", "piątek", "sobotę", "niedzielę")
_DOPELNIACZE = ("poniedziałku", "wtorku", "środy", "czwartku", "piątku", "soboty", "niedzieli")
_PELNY = r"(?:poniedzia[łl]\w*|wtor\w*|[śs]rod\w*|czwart\w*|pi[ąa]t(?:ek|ku|ki)|sobot\w*|niedziel\w*)"
_MYSLNIK = re.compile(  # „pn-pt”, „pon–sob”, „wtorek - piątek”
    rf"(?<![\w-])(?:(?:od|w|we|co)\s+)?(?P<od>{_SKROT}\b\.?|{_PELNY}\b)\s*[-–—]\s*(?P<do>{_SKROT}|{_PELNY})\b(?![-–—])",
    re.IGNORECASE,
)
_SKROT_PO = re.compile(  # „co pon”, „w każdy pt”, „od wt do sob”, „dodaj sob”
    r"\b(?P<przed>od|do|w|we|na|co|ka[żz]d\w*|i|oraz|dodaj|do[łl][óo][żz]|dorzu[ćc]|te[żz]|tak[żz]e|jeszcze)"
    rf"(?P<odstep>\s+)(?P<s>{_SKROT})\b\.?",
    re.IGNORECASE,
)
_SKROT_PRZED = re.compile(  # „pt o 9”, „sob 10:00”, „pt też”, sama odpowiedź „sob”
    rf"(?<![\w-])(?P<s>{_SKROT})\b\.?(?=\s+(?:o\s+\d|\d{{1,2}}:\d\d|te[żz]\b|tak[żz]e\b))|^\s*(?P<sam>{_SKROT})\.?\s*$",
    re.IGNORECASE,
)
_SKROT_NA_LISCIE = re.compile(rf"(?P<dzien>\b{_PELNY}\s*,\s*)(?P<s>{_SKROT})\b\.?", re.IGNORECASE)


def _numer_dnia(slowo: str) -> int:
    slowo = slowo.lower().rstrip(".")
    if slowo in _SKROTY_DNI:
        return _SKROTY_DNI[slowo]
    return next(i for i, r in enumerate(_DZIEN_RDZEN) if re.match(r, _bez_ogonkow(slowo)))


def _rozwin_skroty(tekst: str) -> str:
    tekst = _MYSLNIK.sub(
        lambda m: f"od {_DOPELNIACZE[_numer_dnia(m['od'])]} do {_DOPELNIACZE[_numer_dnia(m['do'])]}", tekst
    )

    def po_slowie(m: re.Match) -> str:
        formy = _DOPELNIACZE if m["przed"].lower() in ("od", "do") else _BIERNIK
        return f"{m['przed']}{m['odstep']}{formy[_numer_dnia(m['s'])]}"

    tekst = _SKROT_PRZED.sub(lambda m: _BIERNIK[_numer_dnia(m["s"] or m["sam"])], _SKROT_PO.sub(po_slowie, tekst))
    ile = 1
    while ile:  # „w pon, śr, pt”: każdy następny po już rozwiniętym
        tekst, ile = _SKROT_NA_LISCIE.subn(lambda m: m["dzien"] + _BIERNIK[_numer_dnia(m["s"])], tekst)
    return tekst


def _po_polsku(tekst: str) -> str:
    """Angielska pora jako ta sama po polsku; inny tekst bez zmian."""
    # „2026-12-23 12:00” i „2026-12-23T12:00” czytamy jak „23.12.2026 12:00”, żeby data i godzina nie ginęły.
    tekst = _DATA_ISO.sub(lambda m: f"{int(m['d'])}.{int(m['m'])}.{m['r']}" + (" " if m[0][-1] in "Tt" else ""), tekst)
    tekst = _rozwin_skroty(tekst)
    pl = pora_en.po_polsku(tekst)
    return tekst if pl is None else pl


def rozpoznaj(tekst: str) -> Pora | None:
    """Pora ze słów osoby albo None, gdy w tekście nie ma powtarzalnej pory. Bez godziny: 9:00 (Kamil mówi to
    w potwierdzeniu, więc osoba od razu widzi i może poprawić). Przy dwóch rytmach w zdaniu wygrywa ten, na który
    wskazuje jego budowa; o nierozstrzygalnych mówi `dwa_rytmy.odczyty`."""
    from openkamil.rutyny import dwa_rytmy, koniec  # oba stąd korzystają, a koniec czyta daty wzorami początku

    tekst = koniec.usun(tekst)  # „do końca miesiąca” to koniec zadania, nie rytm
    if len(czytania := dwa_rytmy.odczyty(tekst)) == 1:
        return czytania[0]
    return _rozpoznaj_calosc(tekst)


def _rozpoznaj_calosc(tekst: str) -> Pora | None:
    """Pora z całego tekstu, bez patrzenia na budowę zdania."""
    tekst = _po_polsku(tekst)
    bez, t = _wykluczone(" ".join(_bez_ogonkow(tekst).split()))
    t = _STARE.sub(" ", t)
    t, co_dwa = _CO_DWA.subn(lambda m: "co tydzien" if m["tydzien"] else "co ", t)
    for wzor, jak in _INACZEJ:
        t = wzor.sub(jak, t)
    if _RZADZIEJ.search(t) or _NIE_UMIEMY.search(t):
        return None
    pora = _z_zakresem(t, tekst)
    if pora and bez:
        pora = _bez_dni(pora, bez)
    if pora and pora.rodzaj == CO_MINUT and (_CO_ILE_TYLKO_CZASEM.search(t) or _DZIEN_PORY.search(t)):
        return None  # „co godzinę od 8 do 16”: cała doba to nie to samo
    if not co_dwa or pora is None:
        return pora
    return replace(pora, co=CO_DWA) if pora.rodzaj == TYGODNIOWO else None


_ROBOCZE = r"(?:(?:w\s+)?dni (?:robocze|powszednie)|od poniedzialku do piatku)"
_LACZNIK = r"(?:\s*,\s*|\s+)(?:(?:i|oraz|plus|a)\s+)?(?:(?:takze|tez|rowniez|jeszcze)\s+)?"
_WOLNE = rf"(?:{_LISTA}|w\s+sobote(?:\s+(?:i|oraz)\s+(?:w\s+)?niedziele)?)"  # „w dni robocze i w sob”
_ROBOCZE_I = (  # „w dni robocze i w soboty”, „w weekendy oraz w dni robocze”; dzień z treści nie stoi w takim szyku
    re.compile(
        rf"\b{_ROBOCZE}(?:\s+o\s+[\d:.]+)?(?=\s*,|\s+(?:i|oraz|plus|a takze)\b){_LACZNIK}(?P<inne>{_WOLNE})\b"
        r"(?:\s+o\s+(?P<druga>\d[\d:.]*))?"
    ),
    re.compile(rf"\b(?P<inne>{_WOLNE})(?:\s*,\s*|\s+(?:i|oraz|plus|a takze)\s+){_ROBOCZE}\b"),
)


def _robocze_i_inne(t: str, h: int, mi: int) -> Pora | None:
    """Dni robocze, także razem z sobotą albo niedzielą. Dwie różne godziny to dwa zadania: nie zgadujemy."""
    for wzor in _ROBOCZE_I:
        if not (m := wzor.search(t)):
            continue
        dni = set(range(5))
        for x in re.findall(_WYJATEK, m["inne"]):
            dni |= {5, 6} if x.startswith("weekend") else {_ktory_dzien(x)}
        druga = m.groupdict().get("druga")
        if druga and _godzina(f"o {druga}", rano=True) != (h, mi):
            return None
        return z_dni(dni, (h, mi))
    return Pora(DNI_ROBOCZE, h, mi)


def _powtarzalna(t: str, tekst: str) -> Pora | None:
    g = _godzina(t, sama=True, rano=True)
    h, mi = _o_ktorej(t)

    m = re.search(r"\bco\s+(?:(?P<n>\d{1,3})\s*)?(?P<j>minut\w*|min\b|godzin\w*|godz\b)", t)
    if m and (m.group("n") or m.group("j").startswith("godz")):
        n = int(m.group("n") or 1)
        minuty = n * 60 if m.group("j").startswith("godz") else n
        if not NAJKROCEJ_MIN <= minuty <= 24 * 60:
            return None
        return Pora(CO_MINUT, co=minuty)
    if re.search(r"\bkazdej godziny\b|\bco godzine\b", t):
        return Pora(CO_MINUT, co=60)

    if re.search(
        r"\b(w|we)?\s*dni (robocze|powszednie)\b|\bdnia roboczego\b|\bdzien roboczy\b|od poniedzialku do piatku", t
    ):
        return _robocze_i_inne(t, h, mi)

    if (od := _od_konca(t)) is not None:
        # Bez „każdego” albo „co miesiąc” to jeden termin (`termin`), nie stałe zadanie.
        return Pora(MIESIECZNIE, h, mi, dzien=od) if _CO_MIESIAC.search(t) else None
    m = re.search(r"\bostatni(?:ego|m)? (?:dzien|dnia|dniu) (kazdego )?miesiaca\b|\bna koniec (kazdego )?miesiaca\b", t)
    if m:
        return Pora(MIESIECZNIE, h, mi, dzien=OSTATNI)
    m = re.search(
        r"\b(?:(?P<n>\d{1,2})\.?|(?P<s>" + "|".join(_LICZBY) + r"))\s+(?:(?:dnia|dzien)\s+)?(?:kazdego\s+)?miesiaca\b",
        t,
    )
    if m:
        dzien = int(m.group("n")) if m.group("n") else _LICZBY[m.group("s")]
        return Pora(MIESIECZNIE, h, mi, dzien=dzien) if 1 <= dzien <= 31 else None
    m = re.search(r"\bkazdego\s+(\d{1,2})(?:\s?-?(?:go|tego)\b|\.(?=\s+o\s))", t)
    if m is None and re.search(r"\bco miesiac\b", t):
        m = re.search(r"\bco miesiac\s+(?:dnia\s+)?(\d{1,2})\b(?=\s*(?:$|[.,]|o\s))|\b(\d{1,2})\s?-?(?:go|tego)\b", t)
    if m:
        dzien = int(next(x for x in m.groups() if x))
        return Pora(MIESIECZNIE, h, mi, dzien=dzien) if 1 <= dzien <= 31 else None
    if _gdzies_w_miesiacu(t):
        return None
    if re.search(r"\bco miesiac\b|\bna poczatku (kazdego )?miesiaca\b|\bkazdego miesiaca\b", t):
        return Pora(MIESIECZNIE, h, mi, dzien=1)

    dni = _dni_powtarzalne(t, tekst.lower())
    if dni:
        return Pora(TYGODNIOWO, h, mi, dni=dni)
    if m := re.search(r"\bco\s+tydzien\b|\bco\s+tygodnia\b|\bkazdego tygodnia\b", t):
        # „co tydzień w piątek”, „w piątek co tydzień”: dzień stoi obok. Bez dnia: poniedziałek.
        przed = t[: m.start()].rstrip(" ,")
        obok = [_DZIEN_PORY.match(t[m.end() :].lstrip(" ,"))]
        obok += [d for d in _DZIEN_PORY.finditer(przed) if d.end() == len(przed)]
        dni = {i for d in obok if d for i in range(7) if d.group(f"d{i}")} or _od_dnia_tygodnia(t)
        return Pora(TYGODNIOWO, h, mi, dni=tuple(sorted(dni)) or (0,))

    if re.search(
        r"\bcodzien\w*\b|\bkazdego (dnia|ranka|poranka|wieczoru)\b|\bco ?dzien\w*\b|\bco rano\b|\bco wieczor\w*\b", t
    ):
        if g is None and re.search(r"\bwieczor", t):
            h, mi = 18, 0
        return Pora(CODZIENNIE, h, mi)
    return None


# --- poprawka samej części pory („o 7:30”, „jednak we wtorki”) -----------------------------------------------------------

# Pełne odmiany nazw dni po przyimku: „o piątej” ani „w środku” to nie dzień, a „sprzedaż z piątku” to nie pora.
_DNI_ODMIANY = (
    r"poniedzial(?:ek|ki|ku|kow)", r"wtor(?:ek|ki|ku|kow)", r"srod(?:a|e|y|ach)", r"czwart(?:ek|ki|ku|kow)",
    r"piat(?:ek|ki|ku|kow)", r"sobot(?:a|e|y|ach)", r"niedziel(?:a|e|i|ach)",
)  # fmt: skip
_DZIEN_PORY = re.compile(
    r"\b(?:w|we|na|co|kazd\w+|i|oraz)\s+(?:(?:kazd\w+)\s+)?(?:"
    + "|".join(f"(?P<d{i}>{r})" for i, r in enumerate(_DNI_ODMIANY))
    + r")\b"
)
_STARE = re.compile(  # „zamiast o 8”, „nie w poniedziałki”: to, z czego osoba rezygnuje
    r"\b(?:zamiast|nie)\s+(?:(?:o\s+(?:godz(?:inie|\.)?\s+)?\d{1,2}(?:[:.]\d{2})?)|(?:(?:w|we|na)\s+)?(?:"
    + "|".join(_DNI_ODMIANY)
    + r"))\b"
)
_ILOSC = re.compile(  # „o 2 pozycje”, „o 3 godziny później”: liczba, nie godzina
    r"\bo\s+\d+(?:[.,]\d+)?\s*(?:%|proc\w*|zl\b|tys\w*|godzin[ey]?\b|godz\.?\s+(?:wczesniej|pozniej)|minut\w*"
    r"|dni\b|dzien\b|pozycj\w*|zdan\w*|punkt\w*|stron\w*|osob\w*|faktur\w*|rzeczy)"
)


_PORA_DNIA = re.compile(r"\b(?:wieczor\w*|rano|ranka|poranka|mornings?|evenings?|night)\b")
# Przy zmianie mówi się też „na”: „zmień na 8:30”, „jednak na godzinę 8”. Czytamy to jak „o”. Sama liczba bez
# minut i bez słowa „godzina” to nie godzina („zmień na 3 pozycje”), a „spotkanie na 10:00” bez prośby o zmianę też nie.
_NA_GODZINE = re.compile(
    r"(^\s*(?:(?:a|to|jednak|lepiej|albo)\s+)*|\b(?:zmie[nń]|przesu[nń]|przenie[sś]|przestaw|ustaw)\w*\b"
    r"[^.!?\n]{0,40}?\s)na\s+(?:godz(?:in[eę]\b|\.)\s*(?=\d)|(?=\d{1,2}:\d{2}\b))",
    re.IGNORECASE,
)
# „zmień godzinę na 7”: słowo „godzina” stoi przed „na”, więc wystarcza sama liczba.
_GODZINE_NA = re.compile(r"(\bgodzin[eę]\b[^.?!\d]{0,30}?)\bna\s+(?=\d{1,2}\b)", re.IGNORECASE)
_CO_ILE_MINUT = re.compile(r"\bco\s+(?:(?P<n>\d{1,3})\s*(?:minut\w*|min\b)|minute\b)")


def _na_jako_o(tekst: str) -> str:
    return _GODZINE_NA.sub(r"\1o ", _NA_GODZINE.sub(r"\1o ", tekst))


def za_czesto(tekst: str) -> bool:
    """„Co 2 minuty”: pora, której nie przyjmę, więc trzeba powiedzieć, jaki jest najkrótszy odstęp."""
    m = _CO_ILE_MINUT.search(" ".join(_bez_ogonkow(_po_polsku(tekst)).split()))
    return m is not None and int(m.group("n") or 1) < NAJKROCEJ_MIN


def popraw(baza: Pora, tekst: str) -> Pora | None:
    """Pora po krótkiej poprawce: zmienia się tylko to, co osoba napisała (godzina albo dni), reszta zostaje.
    Jednorazowa zmienia tylko godzinę, i to gdy w słowach nie ma nowego dnia. None: nie ma czego poprawić."""
    if baza.rodzaj == CO_MINUT:
        return None
    bez, t = _wykluczone(_norm(tekst))
    t = _ILOSC.sub(" ", _STARE.sub(" ", t))
    if _RZADZIEJ.search(t):
        return None  # „co drugi wtorek o 10”: sama godzina udawałaby, że reszta też się zmieniła
    if bez and re.search(r"\bco\s+(?:\d|godzin|minut|kwadrans|pol\b|miesi)|\bmiesiaca\b", t):
        return None  # „co godzinę, nie w weekendy”: samo zdjęcie dni zgubiłoby resztę prośby
    g = _godzina(t, sama=len(t.split()) <= 3, rano=not baza.jednorazowa or baza.godzina < 12)
    if baza.jednorazowa:
        dzis = date.fromisoformat(baza.data)
        if g is None or _odstep(t) is not None or _dzien(t, dzis) is not None:
            return None
        return replace(baza, godzina=g[0], minuta=g[1])
    dni = tuple(sorted({i for m in _DZIEN_PORY.finditer(t) for i in range(7) if m.group(f"d{i}")}))
    if baza.rodzaj == MIESIECZNIE:
        dni = ()  # „we wtorki” przy zadaniu raz w miesiącu to nowa pora, nie poprawka
    if g is None and not dni and not bez:
        return None
    nowa = replace(baza, godzina=g[0], minuta=g[1]) if g else baza
    if dni:
        nowa = replace(nowa, rodzaj=TYGODNIOWO, dni=dni)
    return _bez_dni(nowa, bez) if bez else nowa


# „W soboty też”, „dodaj czwartki”: nowy dzień dochodzi do tych, które są. „Zamiast”, „tylko” i „zmień na <dzień>”
# dalej zamieniają.
_NIE_TYLKO = re.compile(r"\b(?:nie\s+tylko|not\s+only|not\s+just)\b", re.IGNORECASE)
_TEZ_O_GODZINIE = re.compile(  # „w piątki, też o 9”: po przecinku „też” mówi o godzinie, nie o dołożeniu dnia
    r",\s*(?:(?:ale|i|but|and)\s+)?(?:tez|takze|also|too)(?=\s+(?:(?:o|at)\s+\d|rano\b|z\s+rana\b|wieczor|po\s+poludniu\b"
    r"|w\s+poludnie\b|w\s+nocy\b|in\s+the\s+(?:morning|afternoon|evening)\b))"
)
# Słowo dokładania liczy się tylko przy dniu. „Dodaj sumę i wysyłaj w piątki” zamienia dzień, bo dokładana jest suma.
_PRZY_DNIU = rf"\b(?:{_SLOWO_DNIA})"
_CALY_DZIEN = (  # dzień jako dopełnienie: „sobotę”, “Fridays”, ale nie „sobotnią sprzedaż” ani “Friday's numbers”
    r"\b(?:"
    + "|".join(_DNI_ODMIANY)
    + r"|sobot|srod|niedziel|pn|wto|ndz|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|weekendy?"
    r"|weekends|weekdays?|holidays?|dni|swieta|pon|wt|sr|czw|pt|sob|niedz|nd)\b(?!')"
)
_ZNAK = (
    r"(?:(?:tez|takze|rowniez|dodatkowo|also|as\s+well)\b|jeszcze\b(?!\s+(?:raz|nie)\b)"
    r"|too\b(?=\s*(?:$|[.,;:!?)]|please\b|pls\b|thanks\b|on\b|at\b)))"
)
_GODZINA_OBOK = r"(?:o|at)\s+\d{1,2}(?:[:.]\d{2})?(?:\s*[ap]m\b)?|rano|wieczorem|po\s+poludniu"
_OBOK = (  # tyle może stać między słowem dokładania a dniem; cokolwiek innego to już treść zadania
    r"w|we|na|co|on|in|every|each|kazd\w+|dzien|day|robocze|wolne|do\s+tego|mi|to|je|go|it|them|that|prosze"
    r"|please|niech|ma|tak|extra|another|one|more|jeden|kolejn\w+|" + _GODZINA_OBOK
)
_CZASOWNIKI_OBOK = (
    r"wysyl\w*|wysla\w*|wyslij|przysyla\w*|przyslij|przychodz\w*|przyjdz\w*|rob|rob(?:i|ic)\w*|zrob\w*|uruch\w*"
    r"|puszcz\w*|chodz\w*|idz\w*|dziala\w*|chc\w*|przypomin\w*|przypomnij|pisz\w*|napisz|daj|dawaj|send|sent|run|do|post|want"
    r"|need|remind|give|write|me|us|the|a"
)
# Po dniu spójnik otwiera nowy człon („w piątki i też sumę”), więc tam go nie przeskakuję.
_SPOJNIK = r"i|oraz|and"
_DOKLADAJ = r"(?:(?:dodaj|dodac|doloz|dorzuc)\w*|add|include|plus)\b"
_PO_DOKLADANYM = (  # po dniu nie stoi inne dopełnienie („dodaj w piątki sumę”)
    r"(?=\s*(?:$|\d|[.,;:!?)]|(?:o|at|od|rano|wieczor\w*|po|tez|takze|rowniez|jeszcze|jako|do|too|also|as|please|pls"
    r"|prosze|to|i|oraz|and|ale|but|na|plus|godz\w*|robocze|wolne|mornings?|evenings?|instead|then)\b))"
)
_DOKLADA = re.compile(
    rf"\b{_ZNAK}(?:\s+(?:(?:{_OBOK}|{_CZASOWNIKI_OBOK}|{_SPOJNIK}|tez|jeszcze|also)\b))*\s*{_PRZY_DNIU}"  # „też w piątki”
    rf"|{_PRZY_DNIU}\w*(?:\s+(?:(?:{_OBOK})\b))*\s+{_ZNAK}"  # „w piątki też”
    # „w piątki wysyłaj też”, „Fridays, too”: słowo dokładania kończy człon
    rf"|{_PRZY_DNIU}\w*(?:\s*,)?(?:\s+(?:(?:{_OBOK}|{_CZASOWNIKI_OBOK})\b))*\s+(?:{_ZNAK}|{_DOKLADAJ})"
    r"(?=\s*(?:$|[.;!?]|please\b|prosze\b))"
    rf"|\b{_DOKLADAJ}(?:\s+(?:(?:{_OBOK}|{_SPOJNIK}|tez|takze|rowniez|jeszcze|also)\b))*\s*{_CALY_DZIEN}{_PO_DOKLADANYM}"  # „dodaj sobotę”
    # „i w soboty”, “and Saturdays” jako cała dopowiedź: spójnik na samym początku
    rf"|^(?:(?:a|no)\s+)?(?:i|oraz|and)\s+(?=(?:(?:on|w|we)\s+)?{_SLOWO_DNIA})"
)
_DZIEN_EN = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|weekends?)\b"
_LISTY_DOKLADANYCH = (  # „add Saturday and Sunday”, „dodaj sobotę, niedzielę”: dni wymienione po słowie dokładania
    re.compile(
        rf"\b(?:add|plus|include|also|and)\s+(?:(?:also|on|every)\s+)*{_DZIEN_EN}"
        rf"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)(?:on\s+)?{_DZIEN_EN})*"
    ),
    re.compile(
        r"\b(?:dodaj|doloz|dorzuc|plus)\w*\s+(?:(?:jeszcze|tez|takze|mi|do\s+tego)\s+)*(?:"
        + "|".join(_DZIEN_RDZEN)
        + r")\b"
        r"(?:(?:\s*,\s*|\s+(?:i|oraz)\s+)(?:(?:w|we)\s+)?(?:" + "|".join(_DZIEN_RDZEN) + r")\b)*"
    ),
)
_DNI_EN = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_ZAMIENIA = re.compile(
    r"\bzamiast\b|\binstead\b|\b(?:tylko|jedynie|wylacznie|only)\b(?!\s+(?:o|at)\b)"
    r"|\b(?:zmien|przenies|przesun|przestaw)\w*\b[^.!?]{0,30}?\bna\s+(?:(?:kazd\w+)\s+)?(?:"
    + "|".join(_DZIEN_RDZEN)
    + r"|weekend|dni\b)|\b(?:change|move|switch)\b[^.!?]{0,30}?\bto\s+(?:every\s+)?"
    r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|weekend|weekday)"
)
_PRZESTAW = re.compile(r"\b(?:zmien|przenies|przesun|przestaw|ustaw|change|move|reschedule)\w*")
_GOLY_DZIEN = re.compile(  # „dodaj sobotę”, „dorzuć jeszcze czwartki”: dzień bez „w”
    r"\b(?:dodaj|doloz|dorzuc)\w*\s+(?:(?:jeszcze|tez|takze|mi|do\s+tego)\s+)*(?:"
    + "|".join(f"(?P<d{i}>{r})" for i, r in enumerate(_DNI_ODMIANY))
    + r")\b"
)


def doklada(tekst: str) -> bool:
    """Osoba dokłada dzień, a nie zamienia: „też”, „dodaj”, „too” stoi przy dniu."""
    tekst = _bez_zostawianych(tekst)
    tekst = _NIE_TYLKO.sub(" ", tekst)  # „nie tylko w dni robocze, też w soboty” to dołożenie, nie przeczenie
    slowa = _TEZ_O_GODZINIE.sub(",", " ".join(_bez_ogonkow(tekst).replace("’", "'").split()))
    if _ZAMIENIA.search(slowa) or przeczy_dniom(tekst):
        return False
    return _DOKLADA.search(slowa) is not None


def dni_dokladane(tekst: str) -> set[int]:
    """Dni, które osoba chce dołożyć do obecnych („w soboty też”, „add Fridays”). Pusto: niczego nie dokłada."""
    if not doklada(tekst):
        return set()
    tekst = _bez_zostawianych(tekst)
    tekst = _NIE_TYLKO.sub(" ", tekst)
    bez, t = _wykluczone(_norm(tekst))
    t = _STARE.sub(" ", t)
    pora = rozpoznaj(tekst)
    dni = dni_pory(pora) if pora is not None and pora.rodzaj in (DNI_ROBOCZE, TYGODNIOWO) else set()
    for wzor in (_DZIEN_PORY, _GOLY_DZIEN):
        dni |= {i for m in wzor.finditer(t) for i in range(7) if m.group(f"d{i}")}
    slowa = " ".join(_bez_ogonkow(tekst).split())
    for m in (m for wzor in _LISTY_DOKLADANYCH for m in wzor.finditer(slowa)):
        for x in re.findall(rf"\b(?:{_DZIEN_EN}|(?:{'|'.join(_DZIEN_RDZEN)})\b)", m[0]):
            if x.startswith("weekend"):
                dni |= {5, 6}
            elif x[:3] in _DNI_EN and x.rstrip("s").endswith("day"):
                dni.add(_DNI_EN.index(x[:3]))
            else:
                dni.add(next(i for i, r in enumerate(_DZIEN_RDZEN) if re.match(r, x)))
    return dni - bez


def suma_dni(baza: Pora, model: Pora, slowa: str) -> bool:
    """Model podał obecne dni razem z tymi, które osoba nazwała („a w soboty?” → od poniedziałku do soboty)."""
    if baza.jednorazowa or usuwane_dni(slowa) or _ZAMIENIA.search(_NIE_TYLKO.sub(" ", _bez_ogonkow(slowa))):
        return False
    return dni_pory(baza) < dni_pory(model) == dni_pory(baza) | nazwane_dni(slowa)


def dzien_osobno(baza: Pora, tekst: str) -> Pora | None:
    """Osoba dokłada dzień, którego nie da się dopisać do tego zadania: ma inną godzinę („także w piątki o 10” przy
    zadaniu o 9) albo zadanie nie chodzi po dniach tygodnia. Zwraca porę osobnego zadania, inaczej None."""
    if baza.jednorazowa or not (dni := dni_dokladane(tekst)):
        return None
    g = godzina_ze_slow(tekst)
    if baza.rodzaj not in (MIESIECZNIE, CO_MINUT):
        inna_godzina = g is not None and g != (baza.godzina, baza.minuta)
        if not inna_godzina or _PRZESTAW.search(_bez_ogonkow(tekst)):
            return None
    return z_dni(dni, g or (baza.godzina, baza.minuta))


def zmieniona(baza: Pora, tekst: str) -> Pora | None:
    """Pora istniejącego zadania po słowach osoby: pełna nowa pora, poprawka jednej części albo dołożony dzień. Pora
    podana bez godziny („jednak we wtorki”) zostawia dotychczasową godzinę."""
    if baza.jednorazowa or not (dni := dni_dokladane(tekst)):
        return _zamieniona(baza, tekst)
    if dzien_osobno(baza, tekst) is not None:
        return None
    g = godzina_ze_slow(tekst) or (baza.godzina, baza.minuta)
    zostaja = (dni_pory(baza) | dni) - usuwane_dni(tekst)
    return z_dni(zostaja, g, baza.co_dwa) if zostaja else None


def _zamieniona(baza: Pora, tekst: str) -> Pora | None:
    pora_dnia = _PORA_DNIA.search(_bez_ogonkow(tekst))
    pora = rozpoznaj(_na_jako_o(tekst))  # przed tłumaczeniem: angielskie zdanie zachowuje swoją budowę
    tekst = _po_polsku(_na_jako_o(tekst))
    if pora is None:
        return popraw(baza, tekst)
    t = _STARE.sub(" ", " ".join(_bez_ogonkow(tekst).split()))
    if baza.co_dwa and pora.rodzaj == TYGODNIOWO and not pora.co_dwa and not re.search(r"\bco\b|\bkazd|\btydzien", t):
        pora = replace(pora, co=CO_DWA)  # „jednak w piątki” zmienia dzień, nie to, że co drugi tydzień
    if _godzina(t, sama=True) is None and CO_MINUT not in (pora.rodzaj, baza.rodzaj) and not pora_dnia:
        return replace(pora, godzina=baza.godzina, minuta=baza.minuta)
    return pora


# --- jednorazowy termin („jutro o 10”, „za 10 minut”) -----------------------------------------------------------------

_ILE = {
    "jedna": 1, "jeden": 1, "jednej": 1, "dwie": 2, "dwa": 2, "dwoch": 2, "trzy": 3, "cztery": 4, "piec": 5,
    "szesc": 6, "dziesiec": 10, "pietnascie": 15, "dwadziescia": 20, "trzydziesci": 30, "czterdziesci": 40,
}  # fmt: skip
_N = r"(?P<n>\d{1,3}|" + "|".join(_ILE) + r")"
_ZA_MINUT = re.compile(rf"\bza\s+(?:{_N}\s*)?(?:minut\w*|min\b)")
_ZA_GODZIN = re.compile(rf"\bza\s+(?:{_N}\s*)?(?:godzin\w*|godz\b)")
_ZA_DNI = re.compile(rf"\bza\s+(?:{_N}\s*)?(?:dni\b|dzien\b|doby\b|dobe\b)")
_ZA_TYGODNI = re.compile(rf"\bza\s+(?:{_N}\s*)?(?:tydzien\b|tygodni\w*)")
_MIESIACE = ("stycz", "lut", "marc", "kwiet", "maj", "czerw", "lip", "sierp", "wrze", "pazdzier", "listopad", "grud")
_DATA = re.compile(r"\b(?P<d>\d{1,2})\.(?P<m>\d{1,2})(?:\.(?P<r>\d{4}))?\b")
_DATA_SLOWNIE = re.compile(r"\b(?P<d>\d{1,2})\s+(?P<m>" + "|".join(_MIESIACE) + r")\w*")
NAJDALEJ = timedelta(days=366)


def _ile(m: re.Match) -> int:
    n = m.group("n")
    return 1 if n is None else int(n) if n.isdigit() else _ILE[n]


def _odstep(t: str) -> timedelta | None:
    if re.search(r"\bza\s+kwadrans\b", t):
        return timedelta(minutes=15)
    if re.search(r"\bza\s+pol\s+godziny\b", t):
        return timedelta(minutes=30)
    if re.search(r"\bza\s+poltorej\s+godziny\b", t):
        return timedelta(minutes=90)
    if m := _ZA_MINUT.search(t):
        return timedelta(minutes=_ile(m))
    if m := _ZA_GODZIN.search(t):
        return timedelta(hours=_ile(m))
    return None


def _jak_za(t: str) -> str:
    """„W ciągu godziny”, „przez najbliższe pół godziny”, a w warunku też „jak do 10 minut nikt…”: to samo co „za …”."""
    jednostka = (
        rf"(?:(?:{_N}\s*)?(?:minut\w*|min\b|godzin[ey]?\b(?!\s*\d)|godz\b(?!\.?\s*\d))|kwadrans\w*|"
        r"pol\s+godziny|poltorej\s+godziny)"
    )
    obok = r"(?:najblizsz\w+|nastepn\w+)"
    przed = rf"w\s+(?:prze)?ciagu(?:\s+{obok})?|przez\s+{obok}"
    if re.search(r"\b(?:jak|jesli|jezeli|gdy)\b", t):  # bez warunku „do 10 minut” bywa treścią („skróć do 10 minut”)
        przed += "|do"
    return re.sub(rf"\b(?:{przed})\s+(?={jednostka})", "za ", t).replace("za kwadransa", "za kwadrans")


def _dzien(t: str, dzis: date) -> date | None:
    if re.search(r"\bpojutrze\b", t):
        return dzis + timedelta(days=2)
    if re.search(r"\bjutr\w*\b", t):
        return dzis + timedelta(days=1)
    if re.search(r"\bdzis\w*\b", t):
        return dzis
    if m := _ZA_TYGODNI.search(t):
        return dzis + timedelta(weeks=_ile(m))
    if m := _ZA_DNI.search(t):
        return dzis + timedelta(days=_ile(m))
    m = _DATA.search(t) or _DATA_SLOWNIE.search(t)
    if m:
        miesiac = int(m.group("m")) if m.group("m").isdigit() else _MIESIACE.index(m.group("m")) + 1
        rok = int(m.groupdict().get("r") or dzis.year)
        try:
            d = date(rok, miesiac, int(m.group("d")))
        except ValueError:
            return None
        # Data bez roku sprzed miesiąca i dawniej: następny rok („5 stycznia” w grudniu). Świeżo minioną (pomyłka?)
        # zostawiamy w przeszłości, więc termin() jej nie przyjmie.
        nowy_rok = d < dzis - timedelta(days=31) and not m.groupdict().get("r")
        return d.replace(year=d.year + 1) if nowy_rok else d
    if m := _DZIEN.search(t):
        i = next(i for i in range(7) if m.group(f"d{i}"))
        przod = (i - dzis.weekday()) % 7
        if re.search(r"\bprzyszl\w*\s+$|\bnastepn\w*\s+$", t[: m.start()]) and przod == 0:
            przod = 7
        return dzis + timedelta(days=przod)
    return None


_DO_KONCA = re.compile(  # „pod koniec miesiąca” to nie jeden dzień
    r"\b(?:do|z|przed)\s+kon\w+\s+(?:tego\s+)?(?:(?P<rok>roku)|miesiaca)\b"
    r"|\bby\s+(?:the\s+)?end\s+of\s+(?:the\s+|this\s+)?(?:(?P<rok_en>year)|month)\b",
    re.I,
)


def dzien_ze_slow(tekst: str, dzis: date) -> date | None:
    """Dzień ze słów napisanych w dniu `dzis` („do piątku”, „jutro”, „do 18.12”, „do końca miesiąca”), także gdy już
    minął dla nas. None: słowa nie mówią, który to dzień („po świętach”), albo pasują dwa („do piątku” w piątek)."""
    if rozpoznaj(tekst) is not None:
        return None
    t = " ".join(_bez_ogonkow(_po_polsku(tekst)).split())
    if _RZADZIEJ.search(t) or _KTORY_DZIEN_MIESIACA.search(t):
        return None
    d = _dzien(t, dzis)
    if d is None and (m := _DO_KONCA.search(_bez_ogonkow(tekst))):
        if m.group("rok") or m.group("rok_en"):
            return date(dzis.year, 12, 31)
        return (dzis.replace(day=28) + timedelta(days=4)).replace(day=1) + timedelta(days=_od_konca(t) or -1)
    if d == dzis and _DZIEN.search(t) and not re.search(r"\bdzis", t):
        return None
    return d if d is not None and d >= dzis else None


def dwa_czytania(tekst: str) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Godzina z tekstu tak, jak czyta ją `termin`, i dosłownie. Różne tylko wtedy, gdy program sam dodaje 12."""
    t = " ".join(_bez_ogonkow(_po_polsku(tekst)).split())
    sama = bool(_PO_DNIU.search(t))
    if (g := _godzina(t, sama=sama)) is None:
        return None
    return g, _godzina(t, sama=sama, doslownie=True)


def termin(tekst: str, teraz: datetime, strefa: str) -> Pora | None:
    """Jednorazowy termin ze słów osoby („za 10 minut”, „jutro o 10”, „w piątek o 9”, „18.12 o 15:30”, „o 16”) albo
    None. Dzień bez godziny: 9:00 (wieczorem 18:00). Sama godzina: dziś, a gdy już minęła, jutro. Termin w przeszłości
    albo dalej niż za rok: None."""
    if rozpoznaj(tekst) is not None:
        return None  # stała pora („codziennie o 9”), nie jednorazowy termin
    t = _wykluczone(" ".join(_bez_ogonkow(_po_polsku(tekst)).split()))[1]  # „nie w piątki” to nie termin w piątek
    if _RZADZIEJ.search(t):
        return None  # „co drugi poniedziałek” to nie jednorazowy poniedziałek
    tz = strefa_tz(strefa)
    teraz = teraz.astimezone(UTC)
    lok = teraz.astimezone(tz)
    if _godzina(t) is None and _dzien(t, lok.date()) is None:  # z dniem albo godziną to one są terminem
        t = _jak_za(t)
    if (delta := _odstep(t)) is not None:
        cel = (teraz + delta).astimezone(tz)
        return Pora(JEDNORAZOWO, cel.hour, cel.minute, data=cel.date().isoformat())
    if _KTORY_DZIEN_MIESIACA.search(t):
        return None  # „w drugi wtorek miesiąca” to nie najbliższy wtorek
    g = _godzina(t, sama=bool(_PO_DNIU.search(t)))
    d = _dzien(t, lok.date())
    if d is None and (od := _od_konca(t)) is not None:
        g = g or ((18, 0) if re.search(r"\bwieczor\w*", t) else (15, 0) if re.search(r"\bpo poludniu\b", t) else (9, 0))
        miesieczna = Pora(MIESIECZNIE, g[0], g[1], dzien=od)
        cel = miesieczna.nastepna(teraz, strefa).astimezone(tz)
        return Pora(JEDNORAZOWO, g[0], g[1], data=cel.date().isoformat())
    if d is None and _gdzies_w_miesiacu(t):
        return None  # „pod koniec miesiąca o 9” to nie dziś o 9
    if g is None:
        if d is None or (d == lok.date() and not re.search(r"\bwieczor\w*|\bpo poludniu\b", t)):
            return None  # „dziś” bez godziny: nie zgadujemy
        g = (18, 0) if re.search(r"\bwieczor\w*", t) else (15, 0) if re.search(r"\bpo poludniu\b", t) else (9, 0)
    if d is None:
        d = lok.date()
        if _lokalnie(d, *g, tz) <= teraz:
            d += timedelta(days=1)
    elif d.weekday() == lok.date().weekday() and d == lok.date() and _DZIEN.search(t) and not re.search(r"\bdzis", t):
        if _lokalnie(d, *g, tz) <= teraz:  # „w czwartek o 9” w czwartek po 9: następny czwartek
            d += timedelta(days=7)
    chwila = _lokalnie(d, *g, tz)
    if chwila <= teraz or chwila - teraz > NAJDALEJ:
        return None
    return Pora(JEDNORAZOWO, g[0], g[1], data=d.isoformat())
