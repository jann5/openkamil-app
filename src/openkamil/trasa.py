"""Trasa przez wiele adresów: najkrótsza kolejność, godziny przyjazdu i linki do nawigacji.

Na zewnątrz idą same adresy (państwowy spis adresów GUGiK, bez konta) i same współrzędne (czasy przejazdu z map
OpenStreetMap). Nazwy klientów, godziny i reszta listy zostają na komputerze.

Oba serwisy są darmowe i wspólne, więc pytamy je oszczędnie. Warunki:
- drogi (FOSSGIS, włączone dopiero po ich zgodzie, config.SERWER_DROG): https://www.fossgis.de/arbeitsgruppen/osm-server/nutzungsbedingungen/ - najwyżej jedno zapytanie na
  sekundę i jedno połączenie, nazwa programu w User-Agent, podpis z linkiem do zgłaszania błędów, adres serwera do
  zmiany; dostęp może zniknąć bez uprzedzenia;
- adresy (GUGiK): dane PRG są „bezpłatnie i do dowolnego wykorzystania”, limit nie jest podany, ale za masowe pytania
  serwis blokuje adres IP.
"""

from __future__ import annotations

import itertools
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from openkamil import __version__, porownanie, seria
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

SPIS = "https://services.gugik.gov.pl/uug/"
PROGRAM = f"OpenKamil/{__version__}"  # serwisy chcą wiedzieć, jaki program pyta; bez danych człowieka i firmy
MAPA_OSM = "https://www.openstreetmap.org/copyright"
BLAD_NA_MAPIE = "https://www.openstreetmap.org/fixthemap"
JAK = {
    "samochodem": ("car", "driving"),
    "rowerem": ("bike", "bicycling"),
    "pieszo": ("foot", "walking"),
}
# Minuty z kilometrów, gdy nie ma mapy dróg: mnożnik i wykładnik. Samochód w mieście jedzie ok. 25 km/h, a daleko ok.
# 90 km/h; porównane z mapą dróg dla 182 par miejsc w Polsce, od 1 do 700 km.
TEMPO = {"samochodem": (3.0, 0.73), "rowerem": (4.0, 1.0), "pieszo": (12.0, 1.0)}
MAX_MIEJSC = 80  # serwis z czasami przyjmuje 100 punktów naraz
DOKLADNIE = 12  # do tylu miejsc sprawdzamy każdą kolejność, dalej szukamy przybliżenia
SZUKAJ_S = 4.0
W_LINKU = 9  # tyle punktów pośrednich przyjmują Mapy Google
MAX_LINK = 2000
BLISKO_KM = 0.5
DOBA = 24 * 60


@dataclass
class Miejsce:
    adres: str  # tak, jak podał człowiek
    nazwa: str = ""
    od: int | None = None  # minuty od północy
    do: int | None = None
    postoj: int | None = None
    wiersz: seria.Wiersz | None = None
    lat: float = 0
    lon: float = 0
    znaleziony: str = ""
    uwaga: str = ""

    @property
    def opis(self) -> str:
        return f"{self.nazwa}, {self.znaleziony}" if self.nazwa else self.znaleziony


@dataclass
class Przystanek:
    miejsce: Miejsce
    przyjazd: int  # minuty od północy dnia wyjazdu
    odjazd: int
    dojazd_min: float
    dojazd_km: float

    @property
    def spoznienie(self) -> int:
        return max(self.przyjazd - self.miejsce.do, 0) if self.miejsce.do is not None else 0


@dataclass
class Trasa:
    przystanki: list[Przystanek]
    jazda_min: float
    km: float
    podana_min: float  # ta sama lista w kolejności człowieka
    podana_km: float
    uwagi: list[str] = field(default_factory=list)
    przyblizenie: str | None = None  # None: czasy z map dróg; tekst: w linii prostej, z powodem, gdy coś nie działa


def godzina(t: Any, pole: str) -> int | None:
    """„8”, „8:30”, „08.30” albo godzina z Excela na minuty."""
    s = seria.tekst(t).strip()
    if not s:
        return None
    m = re.fullmatch(r"(?:\D*\s)?(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})?", s)
    if not m or int(m[1]) > 24 or int(m[2] or 0) > 59:
        raise BladPamieci(f"{pole}: „{skrot(s, 40)}” to nie godzina; podaj np. 8:30")
    return int(m[1]) * 60 + int(m[2] or 0)


def zegar(minuty: float) -> str:
    m = round(minuty)
    dni = f" (+{m // DOBA} d.)" if m >= DOBA else ""
    return f"{m % DOBA // 60:02d}:{m % 60:02d}{dni}"


def czas(minuty: float) -> str:
    m = round(minuty)
    return f"{m // 60} godz. {m % 60} min" if m >= 60 else f"{m} min"


# --- sieć ---------------------------------------------------------------------------------------------------------------


class Odmowa(OSError):
    """Serwis działa, ale nie chce teraz odpowiadać: za dużo pytań, blokada albo przerwa. `za`: po ilu sekundach wolno."""

    def __init__(self, za: float | None = None):
        super().__init__("serwis odmówił")
        self.za = za


def _pobierz(url: str) -> Any:
    """Odpowiedź serwisu. OSError: nie ma połączenia; Odmowa: nie chce odpowiedzieć; ValueError: nie zrozumiał pytania."""
    try:
        r = urllib.request.Request(url, headers={"User-Agent": PROGRAM})  # noqa: S310
        with urllib.request.urlopen(r, timeout=20) as o:  # noqa: S310  (zwykle 0,1 s; pytanie tuż po poprzednim serwer dróg trzyma ok. 10 s)
            tresc = o.read()
    except urllib.error.HTTPError as e:
        za = e.headers.get("Retry-After") if e.headers else None
        if e.code in (401, 403, 429, 451) or za:
            raise Odmowa(float(za) if za and za.strip().isdigit() else None) from None
        if e.code < 500:
            raise ValueError(f"błąd {e.code}") from None
        raise
    if tresc.lstrip()[:1] == b"<":  # strona z komunikatem zamiast danych: blokada albo przerwa techniczna
        raise Odmowa
    return json.loads(tresc)


class Serwis:
    """Wspólny darmowy serwis: odstępy i liczba połączeń są jedne dla wszystkich zleceń naraz. Po odmowie i po awarii
    przez chwilę nie pytamy go wcale, żeby nie zasłużyć na blokadę i żeby człowiek nie czekał na każdy adres osobno."""

    def __init__(self, polaczenia: int, odstep: float):
        self.odstep, self.po_odmowie, self.po_awarii = odstep, 600.0, 20.0
        self._polaczenia = threading.BoundedSemaphore(polaczenia)
        self._zamek = threading.Lock()
        self.zeruj()

    def zeruj(self) -> None:
        self._nastepne, self._przerwa, self._odmowil = 0.0, 0.0, False

    def _stop(self, ile: float, odmowil: bool) -> None:
        self._przerwa, self._odmowil = time.monotonic() + ile, odmowil

    def _kolej(self) -> None:
        with self._zamek:
            teraz = time.monotonic()
            kiedy = max(teraz, self._nastepne)
            self._nastepne = kiedy + self.odstep
        time.sleep(kiedy - teraz)

    def pytaj(self, url: str) -> Any:
        if not self._polaczenia.acquire(timeout=30):
            raise TimeoutError("kolejka do serwisu jest za długa")
        try:
            for proba in range(2):
                if time.monotonic() < self._przerwa:
                    raise Odmowa if self._odmowil else OSError("serwis przed chwilą nie odpowiadał")
                self._kolej()
                try:
                    return _pobierz(url)
                except Odmowa as e:
                    czekaj = self.po_odmowie if e.za is None else e.za
                    if proba or czekaj > 5:
                        self._stop(max(czekaj, 1), True)
                        raise
                except OSError:
                    czekaj = self.odstep * 2
                    if proba:
                        self._stop(self.po_awarii, False)
                        raise
                time.sleep(czekaj)
        finally:
            self._polaczenia.release()
        raise OSError


_ADRESY = Serwis(polaczenia=2, odstep=0.25)  # GUGiK nie podaje limitu; cztery pytania na sekundę to ostrożny wybór
_DROGI = Serwis(polaczenia=1, odstep=1.1)


# --- adres na punkt na mapie --------------------------------------------------------------------------------------------

_KOD = re.compile(r"(?:\bPL[- ]?)?\b(\d{2})\s?[-–]\s?(\d{3})\b", re.I)
_PUNKT = re.compile(r"(-?\d{1,2}[.,]\d{3,})\s*[,; ]\s*(-?\d{1,3}[.,]\d{3,})")
_LOKAL = re.compile(
    r"[\s,/]+(?:m|lok|lokal|mieszk\w*|apt|ap|pok|pok[oó]j|biuro|klatka|kl|pi[eę]tro|p)\b\.?\s*(?:nr\s*)?\d+\w*", re.I
)
_RODZAJ = r"(?:ul|ulica|al|aleja|aleje|pl|plac|os|osiedle|skwer|rondo|bulwar|rynek|szosa|trakt|bulw)"
_ULICA = re.compile(rf"(?:^|\s)({_RODZAJ}\b\.?\s*\S.*)$", re.I)
_NUMER = r"\d+\s?[a-zA-Z]?(?:\s?[/-]\s?\d+\s?[a-zA-Z]?)?"
_BEZ_ZNACZENIA = set(
    "ul ulica al aleja aleje pl plac os osiedle skwer rondo bulwar szosa trakt im sw ks gen dr".split()
)


@dataclass
class _Adres:
    kod: str
    pary: list[tuple[str, str]]  # (miejscowość, ulica z numerem albo sam numer)
    miasta: list[str]  # osobno podane miejscowości; przy wsi może to być poczta albo gmina


def _rozbierz(adres: str) -> _Adres:
    """Możliwe odczytania adresu, od najpewniejszego. Rozstrzyga dopiero spis adresów, bo „Długa 5, Tarczyn” to ulica w
    mieście, a „Wola Przypkowska 15, 05-555 Tarczyn” to wieś z pocztą w mieście."""
    t = re.sub(r"\s+", " ", re.sub(r"[\n;|]+", ", ", adres)).strip(" ,.")
    t = re.sub(r",?\s*\b(?:Polska|Poland)\b\.?$", "", t, flags=re.I)
    m = _KOD.search(t)
    kod = f"{m[1]}-{m[2]}" if m else ""
    przy_kodzie = ""
    if m:
        przed, po = t[: m.start()].rstrip(" ,"), t[m.end() :].strip(" ,")
        przy_kodzie = po.split(",")[0].strip()
        t = f"{przed}, {po}" if przed else po
    t = _LOKAL.sub("", t)
    czesci: list[str] = []
    for c in filter(None, (x.strip(" .") for x in t.split(","))):
        if czesci and re.fullmatch(_NUMER, c):
            czesci[-1] += " " + c  # „Prosta, 5”: ulica i numer z osobnych kolumn
        else:
            czesci.append(c)
    czesci = [re.sub(r"(\d+)\s+([a-zA-Z])$", r"\1\2", c) for c in czesci]
    pary: list[tuple[str, str]] = []
    ulice = [c for c in czesci if _ULICA.match(c)] + [c for c in czesci if re.search(rf"\s{_NUMER}$", c)] + czesci
    miasta = [c for c in czesci if not re.search(r"\d", c)]
    if przy_kodzie in miasta:
        miasta.remove(przy_kodzie)
        miasta.insert(0, przy_kodzie)
    elif not m:
        miasta.reverse()  # „Firma, ul. Prosta 5, Warszawa”: miasto jest na końcu
    for u in dict.fromkeys(ulice):
        pary += [(x, u) for x in miasta if x != u]
    for c in dict.fromkeys(ulice):  # wszystko bez przecinka: „Warszawa ul. Prosta 5”, „Prosta 5 Warszawa”, „Wola 15”
        if (u := _ULICA.search(c)) and u.start():
            pary.append((c[: u.start()].strip(), u[1]))
        if x := re.fullmatch(rf"(.*\D\s{_NUMER})\s+([^\d]+)", c):
            pary.append((x[2], x[1]))
        slowa = c.split()
        if re.search(rf"\s{_NUMER}$", c) and not _ULICA.match(c):
            pary.append((" ".join(slowa[:-1]), slowa[-1]))
            pary += [(" ".join(slowa[:i]), " ".join(slowa[i:])) for i in range(1, min(len(slowa) - 1, 4))]
        elif len(czesci) == 1:
            pary.append((c, ""))
    return _Adres(kod, list(dict.fromkeys(pary)), miasta)


def _slowa(t: str) -> list[str]:
    return [x for x in re.findall(r"\w+", seria.klucz(t)) if x not in _BEZ_ZNACZENIA]


def _ta_ulica(szukana: str, jest: str) -> bool:
    chce, ma = _slowa(re.sub(rf"\s{_NUMER}$", "", szukana)), _slowa(jest)
    return not chce or bool(ma) and (chce[-1] in ma or bool(get_close_matches(chce[-1], ma, 1, 0.8)))


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (la, oa), (lb, ob) = ((math.radians(x), math.radians(y)) for x, y in (a, b))
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin((ob - oa) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


@lru_cache(2000)
def _spis(pytanie: str) -> list[dict]:
    try:
        d = _ADRESY.pytaj(SPIS + "?" + urlencode({"request": "GetAddress", "srid": "4326", "address": pytanie}))
    except ValueError:
        return []
    wynik = d.get("results") if isinstance(d, dict) else None
    lista = list(wynik.values()) if isinstance(wynik, dict) else wynik or []
    return [x for x in lista if x.get("x") and x.get("y")]


def _opis_adresu(r: dict) -> str:
    miasto = r.get("city") or ""
    ulica = re.sub(r"^ulica ", "", r.get("street") or "")
    pierwsze = f"{ulica} {r.get('number') or ''}".strip()
    if not ulica:
        pierwsze = f"{miasto} {r.get('number') or ''}".strip()
    drugie = f"{r.get('code') or ''} {miasto}".strip()
    return pierwsze if drugie == pierwsze else f"{pierwsze}, {drugie}"


def _okolica(r: dict) -> str:
    """„{Polska,mazowieckie,piaseczyński,Tarczyn}” na „mazowieckie, gmina Tarczyn”."""
    j = [x for x in (r.get("jednostka") or "").strip("{}").split(",") if x and not x.isdigit() and x != "Polska"]
    czesc = r.get("citypart") or ""
    gdzie = f"{j[0]}, gmina {j[-1]}" if len(j) > 1 else "".join(j)
    return f"{czesc}, {gdzie}" if czesc and czesc != r.get("city") else gdzie


def _nie_tam(a: _Adres, miasto: str, r: dict) -> bool:
    """Czy znalezione miejsce przeczy temu, co podał człowiek: inny koniec Polski albo inna miejscowość."""
    kod = r.get("code") or ""
    if a.kod and kod == a.kod:
        return False
    if a.kod and kod and a.kod[0] != kod[0]:
        return True
    if not a.miasta or miasto in a.miasta:
        return False
    okolica = set(_slowa(f"{r.get('jednostka') or ''} {r.get('citypart') or ''}"))
    return not any(set(_slowa(x)) & okolica for x in a.miasta)


def _pasujace(wyniki: list[dict], miasto: str, ulica: str, kod: str) -> list[dict]:
    chce = set(_slowa(miasto))
    dobre = [
        r
        for r in wyniki
        if (not chce or chce & set(_slowa(r.get("city") or ""))) and _ta_ulica(ulica, r.get("street") or "")
    ]
    if kod and any(r.get("code") == kod for r in dobre):
        dobre = [r for r in dobre if r.get("code") == kod]
    if not dobre:
        return []
    naj = max(float(r.get("accuracy") or 0) for r in dobre)
    return [r for r in dobre if float(r.get("accuracy") or 0) > naj - 0.02]


def znajdz(m: Miejsce) -> str:
    """Wpisuje współrzędne i pełny adres. Zwraca powód, gdy adresu nie ma albo pasuje kilka różnych miejsc."""
    if p := _PUNKT.search(m.adres):
        m.lat, m.lon = (float(x.replace(",", ".")) for x in p.groups())
        m.znaleziony = m.adres[: p.start()].strip(" ,(@") or f"{m.lat:.5f}, {m.lon:.5f}"
        return "" if abs(m.lat) <= 90 and abs(m.lon) <= 180 else "takich współrzędnych nie ma"
    a = _rozbierz(m.adres)
    # Najpierw dokładnie, potem numer bez mieszkania („10/16”), na końcu sama ulica z uwagą.
    proby: list[tuple[str, str, str, str]] = []
    for ciecie in (lambda u: u, lambda u: re.sub(r"(\d+\s?[a-zA-Z]?)\s?[/-]\s?\d+\w*$", r"\1", u)):
        for miasto, ulica in a.pary:
            u = ciecie(ulica)
            if u and re.search(r"\d", u):
                proby += [(k, miasto, u, "") for k in ((a.kod, "") if a.kod else ("",))]
    for miasto, ulica in a.pary:
        bez = re.sub(rf"\s*{_NUMER}$", "", ulica).strip()
        powod = "w spisie nie ma tego numeru" if bez != ulica else "bez numeru domu"
        if bez:
            proby.append(("", miasto, bez, f"{powod}, biorę środek ulicy"))
        else:
            proby.append(("", miasto, "", f"{powod}, biorę środek miejscowości"))
    moze = ""
    for kod, miasto, ulica, uwaga in dict.fromkeys(proby):
        pytanie = f"{kod} {miasto}".strip() + (f" {ulica}" if ulica[:1].isdigit() else f", {ulica}" if ulica else "")
        dobre = _pasujace(_spis(pytanie), miasto, "" if ulica[:1].isdigit() and " " not in ulica else ulica, a.kod)
        if not dobre:
            continue
        if not ulica and len(dobre) > 1:  # samo „Warszawa” to miasto, a nie wieś o tej samej nazwie
            miasta = [r for r in dobre if (r.get("jednostka") or "").strip("{}").split(",")[-1:] == [r.get("city")]]
            dobre = miasta if len(miasta) == 1 else dobre
        if _nie_tam(a, miasto, dobre[0]):
            moze = moze or f"{_opis_adresu(dobre[0])} ({_okolica(dobre[0])})"
            continue
        punkty = [(float(r["y"]), float(r["x"])) for r in dobre]
        if any(_km(punkty[0], x) > BLISKO_KM for x in punkty[1:]):
            ktore = "; ".join(dict.fromkeys(f"{_opis_adresu(r)} ({_okolica(r)})" for r in dobre[:6]))
            return f"pasuje kilka miejsc: {ktore}"
        r = dobre[0]
        (m.lat, m.lon), m.znaleziony, m.uwaga = punkty[0], _opis_adresu(r), uwaga
        if a.kod and r.get("code") and r["code"][:2] != a.kod[:2] and not uwaga:
            m.uwaga = f"w spisie ma kod {r['code']}"
        return ""
    if moze:
        return f"nie ma go tam, gdzie wskazuje miejscowość albo kod; w spisie jest {moze}"
    return "nie ma go w polskim spisie adresów"


class BrakSpisu(Exception):
    """Spis adresów nie odpowiada, więc nie wiadomo, gdzie są miejsca. Treść: zdanie dla człowieka."""


def znajdz_wszystkie(miejsca: list[Miejsce]) -> None:
    try:
        with ThreadPoolExecutor(2) as ex:
            powody = list(ex.map(znajdz, miejsca))
    except OSError as e:
        raise BrakSpisu(
            "Państwowy spis adresów chwilowo nie przyjmuje pytań; spróbuj za kilkanaście minut."
            if isinstance(e, Odmowa)
            else "Nie mam połączenia z państwowym spisem adresów; sprawdź internet i spróbuj za chwilę."
        ) from None
    if zle := [f"„{skrot(m.adres, 90)}”: {p}" for m, p in zip(miejsca, powody, strict=True) if p]:
        raise BladPamieci(
            f"tych adresów nie da się jednoznacznie znaleźć ({len(zle)} z {len(miejsca)}): {'; '.join(zle[:15])}. Popraw je "
            "(miejscowość, ulica i numer, najlepiej z kodem) albo zamiast adresu podaj współrzędne z mapy, np. „52.23190, "
            "21.00680”; tak samo dla miejsc poza Polską. Gdy nie wiesz, które miejsce jest właściwe, zapytaj człowieka"
        )


# --- czasy przejazdu ----------------------------------------------------------------------------------------------------

Macierz = list[list[float]]


@lru_cache(20)
def _tabela(serwer: str, punkty: tuple[str, ...], tydzien: int) -> tuple[list[list], list[list]]:
    """Sekundy i metry między każdą parą. Ta sama trasa z innymi godzinami, kolejnością albo startem nie pyta drugi raz;
    po tygodniu pytamy od nowa, bo drogi się zmieniają."""
    d = _DROGI.pytaj(f"{serwer}/table/v1/driving/{';'.join(punkty)}?annotations=duration,distance")
    n = len(punkty)
    try:
        tabele = d["durations"], d["distances"]
        dobre = all(len(t) == n and all(len(w) == n for w in t) for t in tabele)
    except (KeyError, TypeError):
        dobre = False
    if not dobre:
        raise ValueError("to nie jest tabela przejazdów")
    return tabele


def przejazdy(miejsca: list[Miejsce], jak: str) -> tuple[Macierz, Macierz, str | None, str]:
    """Minuty i kilometry między każdą parą, przybliżenie (jak w Trasa) i uwaga. Bez map dróg: linia prosta z zapasem."""
    (droga, _), (mnoznik, wykladnik) = JAK[jak], TEMPO[jak]
    km = [[_km((a.lat, a.lon), (b.lat, b.lon)) * 1.3 for b in miejsca] for a in miejsca]
    minuty = [[mnoznik * x**wykladnik for x in w] for w in km]
    serwer = ustawienia().trasa_serwer.strip().rstrip("/").replace("{rodzaj}", droga)
    if not serwer:
        return minuty, km, "", ""
    punkty = [f"{m.lon:.5f},{m.lat:.5f}" for m in miejsca]
    rozne = sorted(set(punkty))
    if len(rozne) < 2:
        return minuty, km, None, ""
    try:
        sekundy, metry = _tabela(serwer, tuple(rozne), int(time.time() // (7 * 24 * 3600)))
    except Odmowa:
        return minuty, km, "Serwis z mapami dróg chwilowo nie przyjmuje pytań; spróbuj za kilkanaście minut.", ""
    except OSError:
        return minuty, km, "Serwis z mapami dróg nie odpowiada; możesz spróbować za kilka minut.", ""
    except ValueError:
        return minuty, km, "Serwis z mapami dróg nie policzył tych miejsc.", ""
    nr, bez_drogi = [rozne.index(p) for p in punkty], False
    for i, a in enumerate(nr):
        for j, b in enumerate(nr):
            s, m = sekundy[a][b], metry[a][b]
            if s is None or m is None:
                bez_drogi = True
            else:
                minuty[i][j], km[i][j] = s / 60, m / 1000
    uwaga = "Między częścią miejsc mapa nie zna drogi (np. prom albo wyspa); tam czas jest liczony w linii prostej."
    return minuty, km, None, uwaga if bez_drogi else ""


# --- kolejność ----------------------------------------------------------------------------------------------------------

Stan = tuple[float, float, float]  # spóźnienia, godzina na końcu, jazda


def _krok(s: Stan, jazda: float, m: Miejsce, postoj: int) -> Stan:
    przyjazd = s[1] + jazda
    spoznienie = max(przyjazd - m.do, 0) if m.do is not None else 0
    return s[0] + spoznienie, max(przyjazd, m.od or 0) + postoj, s[2] + jazda


def _lepsza(a: Stan, b: Stan) -> bool:
    for x, y in zip(a, b, strict=True):
        if abs(x - y) > 1e-6:
            return x < y
    return False


class _Szukanie:
    """Miejsca 0..n-1; `start` i `koniec` to numery z macierzy poza nimi albo None (dowolny początek, koniec w trasie)."""

    def __init__(self, miejsca: list[Miejsce], czasy: Macierz, wyjazd: int, start: int | None, koniec: int | None):
        self.m, self.c, self.wyjazd, self.start, self.koniec = miejsca, czasy, wyjazd, start, koniec
        self.n = len(miejsca)

    def pierwszy(self, i: int) -> Stan:
        dojazd = self.c[self.start][i] if self.start is not None else 0
        return _krok((0, self.wyjazd, 0), dojazd, self.m[i], self.m[i].postoj or 0)

    def dalej(self, s: Stan, skad: int, i: int) -> Stan:
        return _krok(s, self.c[skad][i], self.m[i], self.m[i].postoj or 0)

    def meta(self, s: Stan, ostatni: int) -> Stan:
        dojazd = self.c[ostatni][self.koniec] if self.koniec is not None else 0
        return s[0], s[1] + dojazd, s[2] + dojazd

    def ocen(self, k: list[int]) -> Stan:
        s = self.pierwszy(k[0])
        for a, b in itertools.pairwise(k):
            s = self.dalej(s, a, b)
        return self.meta(s, k[-1])

    def dokladnie(self) -> list[int]:
        """Każda kolejność, ale bez powtarzania pracy: dla zestawu odwiedzonych miejsc i ostatniego z nich zostaje tylko
        najlepszy stan, bo wcześniejsza godzina nigdy nie szkodzi."""
        stany: dict[tuple[int, int], tuple[Stan, int]] = {(1 << i, i): (self.pierwszy(i), -1) for i in range(self.n)}
        warstwa = list(stany)
        for _ in range(self.n - 1):
            nowa: dict[tuple[int, int], tuple[Stan, int]] = {}
            for maska, ostatni in warstwa:
                s = stany[maska, ostatni][0]
                for i in range(self.n):
                    if maska >> i & 1:
                        continue
                    x, k = self.dalej(s, ostatni, i), (maska | 1 << i, i)
                    if k not in nowa or x < nowa[k][0]:
                        nowa[k] = (x, ostatni)
            stany |= nowa
            warstwa = list(nowa)
        maska, ostatni = min(warstwa, key=lambda k: self.meta(stany[k][0], k[1]))
        trasa = []
        while ostatni >= 0:
            trasa.append(ostatni)
            maska, ostatni = maska & ~(1 << ostatni), stany[maska, ostatni][1]
        return trasa[::-1]

    def _popraw(self, k: list[int], koniec: float) -> list[int]:
        """Przenoszenie kawałków trasy i odwracanie ich, dopóki coś się poprawia."""
        ocena, lepiej = self.ocen(k), True
        while lepiej and time.monotonic() < koniec:
            lepiej = False
            for dl in range(1, self.n + 1):
                for i in range(self.n - dl + 1):
                    for x in self._zmiany(k, i, dl):
                        if _lepsza(o := self.ocen(x), ocena):
                            k, ocena, lepiej = x, o, True
                            break
        return k

    @staticmethod
    def _zmiany(k: list[int], i: int, dl: int) -> list[list[int]]:
        kawalek, przed, po = k[i : i + dl], k[:i], k[i + dl :]
        if dl > 3:
            return [przed + kawalek[::-1] + po]
        reszta = przed + po
        return [reszta[:j] + x + reszta[j:] for j in range(len(reszta) + 1) for x in (kawalek, kawalek[::-1])]

    def blisko(self) -> list[int]:
        def najblizszy(pierwszy: int) -> list[int]:
            k, zostalo = [pierwszy], set(range(self.n)) - {pierwszy}
            while zostalo:
                k.append(min(zostalo, key=lambda i: self.c[k[-1]][i]))
                zostalo.remove(k[-1])
            return k

        koniec = time.monotonic() + SZUKAJ_S
        poczatki = [najblizszy(i) for i in range(self.n)]
        poczatki.append(sorted(range(self.n), key=lambda i: self.m[i].do if self.m[i].do is not None else 10**6))
        naj = min((self._popraw(k, koniec) for k in sorted(poczatki, key=self.ocen)[:6]), key=self.ocen)
        los, ocena = 1, self.ocen(naj)
        while (
            time.monotonic() < koniec
        ):  # potrząśnięcie: zamiana dwóch kawałków trasy, zawsze tak samo dla tych samych danych
            ciecia = []
            for _ in range(3):
                los = (los * 1103515245 + 12345) % 2**31
                ciecia.append(1 + los // 65536 % (self.n - 1))
            a, b, c = sorted(ciecia)
            k = self._popraw(naj[:a] + naj[b:c] + naj[a:b] + naj[c:], koniec)
            if _lepsza(o := self.ocen(k), ocena):
                naj, ocena = k, o
        return naj


def uloz(
    miejsca: list[Miejsce],
    start: Miejsce | None,
    koniec: Miejsce | None,
    wyjazd: int,
    jak: str,
    *,
    podana: bool = False,
) -> Trasa:
    """`koniec` ten sam co `start`: powrót. Miejsca muszą mieć już współrzędne."""
    wszystkie = [*miejsca, *([start] if start else []), *([koniec] if koniec and koniec is not start else [])]
    minuty, km, przyblizenie, uwaga = przejazdy(wszystkie, jak)
    s = len(miejsca) if start else None
    k = s if koniec is start and start else len(wszystkie) - 1 if koniec else None
    szukanie = _Szukanie(miejsca, minuty, wyjazd, s, k)
    zwykla = list(range(len(miejsca)))
    if podana or len(miejsca) == 1:
        kolejnosc = zwykla
    else:
        kolejnosc = szukanie.dokladnie() if len(miejsca) <= DOKLADNIE else szukanie.blisko()

    def droga(m: Macierz, trasa: list[int]) -> float:
        caly = [*([s] if s is not None else []), *trasa, *([k] if k is not None else [])]
        return sum(m[a][b] for a, b in itertools.pairwise(caly))

    przystanki, teraz, skad = [], float(wyjazd), s
    if start:
        przystanki.append(Przystanek(start, wyjazd, wyjazd, 0, 0))
    for i in [*kolejnosc, *([k] if k is not None else [])]:
        m = wszystkie[i]
        ile, dal = (minuty[skad][i], km[skad][i]) if skad is not None else (0.0, 0.0)
        przyjazd = teraz + ile
        teraz = max(przyjazd, m.od or 0) + (m.postoj or 0) if i < len(miejsca) else przyjazd
        przystanki.append(Przystanek(m, round(przyjazd), round(teraz), ile, dal))
        skad = i
    t = Trasa(przystanki, droga(minuty, kolejnosc), droga(km, kolejnosc), droga(minuty, zwykla), droga(km, zwykla))
    t.przyblizenie = przyblizenie
    if uwaga:
        t.uwagi.append(uwaga)
    if len(miejsca) > DOKLADNIE and not podana:
        t.uwagi.append("Przy tylu miejscach to bardzo dobra kolejność, ale nie na pewno najkrótsza z możliwych.")
    return t


# --- wynik --------------------------------------------------------------------------------------------------------------


def zrodla(t: Trasa) -> str:
    drogi = (
        ""
        if t.przyblizenie is not None
        else f", © autorzy OpenStreetMap ({MAPA_OSM}); błąd na mapie zgłosisz tu: {BLAD_NA_MAPIE}"
    )
    return f"Dane: GUGiK (adresy){drogi}"


def _na_mape(m: Miejsce) -> str:
    if not m.znaleziony:
        return m.adres
    dokladny = not m.uwaga.endswith(("ulicy", "miejscowości")) and re.search(r"\d", m.znaleziony)
    return m.znaleziony if dokladny else f"{m.lat:.5f},{m.lon:.5f}"


def linki(miejsca: list[Miejsce], jak: str) -> list[str]:
    """Trasa w Mapach Google. Długa jest w kilku linkach: następny zaczyna tam, gdzie skończył się poprzedni."""
    punkty = [_na_mape(m) for m in miejsca]

    def link(kawalek: list[str]) -> str:
        srodek = f"&waypoints={quote('|'.join(kawalek[1:-1]), safe='')}" if len(kawalek) > 2 else ""
        return (
            f"https://www.google.com/maps/dir/?api=1&travelmode={JAK[jak][1]}&origin={quote(kawalek[0], safe='')}"
            f"&destination={quote(kawalek[-1], safe='')}{srodek}"
        )

    wynik, i = [], 0
    while i < len(punkty) - 1:
        ile = min(W_LINKU + 2, len(punkty) - i)
        while ile > 2 and len(link(punkty[i : i + ile])) > MAX_LINK:
            ile -= 1
        wynik.append(link(punkty[i : i + ile]))
        i += ile - 1
    return wynik


def link_do(m: Miejsce, jak: str) -> str:
    return f"https://www.google.com/maps/dir/?api=1&travelmode={JAK[jak][1]}&destination={quote(_na_mape(m), safe='')}"


PRZYBLIZENIE = (
    "PRZYBLIŻENIE: godziny i kilometry są policzone z odległości w linii prostej, a dokładne pokaże nawigacja z linku."
)


def _km_tekst(km: float) -> str:
    return f"{km:.1f}".replace(".", ",") + " km" if km < 100 else f"{km:.0f} km"


def opis(t: Trasa, start: Miejsce | None, koniec: Miejsce | None, jak: str, ile: int = 25) -> str:
    linie, lp = [], 0
    ok = "ok. " if t.przyblizenie is not None else ""
    for p in t.przystanki:
        droga = f" (dojazd {ok}{czas(p.dojazd_min)}, {_km_tekst(p.dojazd_km)})" if p.dojazd_km or p.dojazd_min else ""
        if p.miejsce is start and not p.dojazd_min and not lp:
            linie.append(f"Start {zegar(p.odjazd)}: {p.miejsce.opis}")
            continue
        if p.miejsce is koniec and p is t.przystanki[-1]:
            linie.append(f"{'Powrót' if koniec is start else 'Koniec'} {zegar(p.przyjazd)}: {p.miejsce.opis}{droga}")
            continue
        lp += 1
        if p.miejsce.od is not None and p.przyjazd < p.miejsce.od:
            droga += f", czeka do {zegar(p.miejsce.od)}"
        if p.spoznienie:
            droga += f", PO CZASIE: miało być do {zegar(p.miejsce.do or 0)}"
        linie.append(f"{lp}. {zegar(p.przyjazd)} {p.miejsce.opis}{droga}")
    if len(linie) > ile + 1:
        linie = [*linie[:ile], f"… i {len(linie) - ile - 1} dalszych, wszystkie są w pliku", linie[-1]]
    razem = f"Razem {ok}{_km_tekst(t.km)} i {czas(t.jazda_min)} jazdy bez korków."
    if t.podana_min - t.jazda_min >= 1:
        razem += f" W podanej kolejności byłoby {ok}{_km_tekst(t.podana_km)} i {czas(t.podana_min)}."
    if t.przyblizenie is not None:
        razem += f"\n{PRZYBLIZENIE} {t.przyblizenie}".rstrip()
    return "\n".join([*linie, razem])


def zapisz(
    cel: Path, t: Trasa, start: Miejsce | None, koniec: Miejsce | None, lista: seria.Lista | None, jak: str
) -> None:
    """Trasa do druku i na telefon: każdy przystanek z linkiem do nawigacji, a z listy człowieka wszystkie jego kolumny."""
    kolumny = lista.kolumny if lista else ["Nazwa"] if any(p.miejsce.nazwa for p in t.przystanki) else []
    wiersze: list[list[tuple[Any, str, dict]]] = []
    lp, adresy, srodek = 0, [], {"align": "center"}
    for p in t.przystanki:
        m = p.miejsce
        skraj = m is start or m is koniec
        lp += not skraj
        nr = (lp, str(lp), srodek) if not skraj else (None, "Start" if p is t.przystanki[0] else "Koniec", srodek)
        if lista and m.wiersz:
            dane = [(*porownanie._wartosc(m.wiersz, k), {}) for k in kolumny]
        else:
            dane = [(None, m.nazwa if i == 0 else "", {}) for i in range(len(kolumny))]
        styl = {"bg_color": "#FFC7CE"} if p.spoznienie else {}
        wiersze.append(
            [
                nr,
                (None, zegar(p.przyjazd), styl),
                *dane,
                (None, m.znaleziony, {}),
                (round(p.dojazd_min), str(round(p.dojazd_min)), srodek),
                (round(p.dojazd_km, 1), f"{p.dojazd_km:.1f}", {**srodek, "num_format": "0.0"}),
                (None, "Nawiguj", {}),
            ]
        )
        adresy.append(link_do(m, jak))
    pis = porownanie._Pisarz(cel)
    ok = "ok. " if t.przyblizenie is not None else ""
    naglowki = ["Lp.", "Godzina", *kolumny, "Adres na mapie", f"Dojazd ({ok}min)", f"Dojazd ({ok}km)", "Nawigacja"]
    pis.arkusz("Trasa", naglowki, wiersze)
    ws, k = pis.wb.worksheets()[0], len(naglowki) - 1
    niebieski = pis._f(font_color="#0563C1", underline=1)
    for i, url in enumerate(adresy, 1):
        ws.write_url(i, k, url, niebieski, "Nawiguj")
    dol = len(adresy) + 2
    if t.przyblizenie is not None:
        ws.write_string(dol, 0, PRZYBLIZENIE, pis._f(bold=True))
        dol += 1
    ws.write_string(dol, 0, "Czasy bez korków. Adresy: GUGiK.", pis._f(italic=True))
    if t.przyblizenie is None:
        ws.write_url(dol + 1, 0, MAPA_OSM, niebieski, "Drogi: © autorzy OpenStreetMap (ODbL)")
        ws.write_url(dol + 2, 0, BLAD_NA_MAPIE, niebieski, "Zgłoś błąd na mapie")
    pis.wb.close()


def z_listy(
    lista: seria.Lista, wiersze: list[seria.Wiersz], kolumny: dict[str, Any]
) -> tuple[list[Miejsce], list[str]]:
    sa = {seria.klucz(k) for k in lista.kolumny}
    adres = kolumny.get("adres") or []
    adres = [str(x) for x in (adres if isinstance(adres, list) else [adres])]
    zle = [x for x in [*adres, *(str(v) for k, v in kolumny.items() if k != "adres" and v)] if seria.klucz(x) not in sa]
    if zle or not adres:
        co = (
            f"na liście nie ma kolumny {', '.join(zle)}"
            if zle
            else "podaj kolumny: {adres: [„Ulica”, „Kod”, „Miasto”]}"
        )
        raise BladPamieci(f"kolumny: {co}; są: {', '.join(lista.kolumny)}")

    def pole(w: seria.Wiersz, k: str) -> Any:
        v, t = porownanie._wartosc(w, str(kolumny[k])) if kolumny.get(k) else (None, "")
        return t or v

    miejsca, bez = [], []
    for w in wiersze:
        a = ", ".join(filter(None, (porownanie._wartosc(w, k)[1] for k in adres)))
        if not a:
            bez.append(w.nr)
            continue
        miejsca.append(zrob_miejsce(a, pole(w, "nazwa"), pole(w, "od"), pole(w, "do"), pole(w, "postoj_min"), w))
    return miejsca, [f"W wierszach {seria._numery(bez)} nie ma adresu, pomijam je."] if bez else []


def zrob_miejsce(adres: str, nazwa: Any, od: Any, do: Any, postoj: Any, w: seria.Wiersz | None = None) -> Miejsce:
    gdzie = f"{skrot(str(nazwa or adres), 40)}: "
    m = Miejsce(adres, str(nazwa or "").strip(), godzina(od, gdzie + "od"), godzina(do, gdzie + "do"), None, w)
    if m.od is not None and m.do is not None and m.do < m.od:
        raise BladPamieci(f"{gdzie}godzina „do” jest wcześniejsza niż „od”")
    if str(postoj if postoj is not None else "").strip():
        ile = re.fullmatch(r"(\d{1,3})(?:[.,]0+)?\s*(?:min\w*\.?)?", str(postoj).strip())
        if not ile:
            raise BladPamieci(f"{gdzie}postój podaj w minutach, np. 15")
        m.postoj = int(ile[1])
    return m
