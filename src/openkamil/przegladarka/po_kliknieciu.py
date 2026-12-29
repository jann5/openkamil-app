"""Co naprawdę stało się po kliknięciu: czy strona doszła do serwera i co on odpowiedział.

Sam klik niczego nie dowodzi: przeglądarka mogła pokazać stronę błędu, serwer odmówić, a prośba w ogóle nie wyjść. Karta
mówi wtedy „nie wysłano” (gdy to pewne) albo „nie wiadomo”, i Kamil najpierw sprawdza, zamiast klikać drugi raz.

Wszystko pochodzi z samej strony (operacja „stan” w strona.POMOCNIK), więc działa tak samo w oknie aplikacji, w osobnym
Chrome i na serwerze, i niczego na stronie nie podmienia."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from openkamil.dwa_teksty import BladDzialania
from openkamil.jezyk_okna import dwa
from openkamil.pamiec import NieWiadomo
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony

if TYPE_CHECKING:
    from openkamil.przegladarka.okno import Przegladarka

STRONA_BLEDU = "chrome-error:"
ODPOWIEDZ_S = 60.0  # tyle najwyżej czekamy na serwer po zatwierdzonym kliknięciu (duży plik wgrywa się długo)
WGRYWANIE_S = (
    8.0  # tyle najwyżej, gdy strona sama wgrywa plik i zostaje na miejscu: o prośbie wiadomo dopiero po odpowiedzi
)
BLAD_HTTP = 400
# Te błędy powstają, zanim cokolwiek wyjdzie z komputera. Przy innych serwer mógł już dostać całość, także wtedy, gdy nie
# wczytała się dopiero następna strona, na którą odesłał.
NIC_NIE_WYSZLO = {"ERR_FILE_NOT_FOUND", "ERR_UPLOAD_FILE_CHANGED", "ERR_ACCESS_DENIED", "ERR_INTERNET_DISCONNECTED"}
PLIKOWE = NIC_NIE_WYSZLO - {"ERR_INTERNET_DISCONNECTED"}
# Statystyki odwiedzin często są zablokowane albo padają i o samym działaniu nic nie mówią.
_STATYSTYKI = re.compile(
    r"analytic|telemetr|metrics|/rum\b|beacon|/collect\b|tracking|/log(s|ger)?\b|sentry|/ping\b|insights|prefetch|/_next/data",
    re.I,
)
_SPRAWDZ = (
    "Nie klikaj tego drugi raz w ciemno. Najpierw sprawdź, czy to doszło: przegladarka_odczyt, potem miejsce, w którym "
    "strona pokazuje skutek (Wysłane, lista zgłoszeń albo zamówień, konto, mail z potwierdzeniem). Doszło: napisz to "
    "człowiekowi. Nie doszło: otwórz formularz od nowa, wypełnij, dołącz pliki i przygotuj nową kartę przez "
    "przegladarka_zatwierdz_klik. Nie da się sprawdzić: powiedz to wprost i zapytaj, czy próbować drugi raz."
)


@dataclass(frozen=True)
class Chwila:
    """Strona tuż przed kliknięciem."""

    dokument: Any = None
    czas: float = 0.0
    karty: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Klopot:
    opis: str  # po polsku, w środek zdania „… więc nie wiem”
    kod: str = ""


def siec(b: Przegladarka, karta: str) -> dict:
    return (b.js(karta, "stan") or {}).get("siec") or {}


def przed(b: Przegladarka, karta: str) -> Chwila:
    karty = frozenset(k["id"] for k in b.karty())
    try:
        s = siec(b, karta)
    except (BladCDP, OkienkoStrony):
        s = {}
    return Chwila(s.get("dokument"), float(s.get("czas") or 0), karty)


def _na_stronie(s: dict, przed_: Chwila) -> Klopot | None:
    if str(s.get("adres") or "").startswith(STRONA_BLEDU):
        kod = str(s.get("kod_bledu") or "")
        return Klopot(f"zamiast strony pokazał się błąd {kod}".rstrip(), kod)
    if s.get("dokument") != przed_.dokument:  # nowa strona: liczy się jej własna odpowiedź
        if int(s.get("odpowiedz") or 0) >= BLAD_HTTP:
            return Klopot(f"strona odpowiedziała błędem {s['odpowiedz']}", str(s["odpowiedz"]))
        return None
    for z in s.get("prosby") or []:  # strona została na miejscu i wysłała to sama
        if z["od"] < przed_.czas or _STATYSTYKI.search(z["adres"]):
            continue
        if z["odpowiedz"] >= BLAD_HTTP:
            return Klopot(f"serwer odpowiedział błędem {z['odpowiedz']}", str(z["odpowiedz"]))
        if not z["odpowiedz"] and z["swoj"]:  # z cudzego serwera zero znaczy tylko „nie powiem”
            return Klopot("prośba strony nie dostała odpowiedzi serwera")
    return None


def _doszlo(b: Przegladarka, karta: str, przed_: Chwila) -> bool:
    """Po kliknięciu przyszła już jakaś odpowiedź: nowa strona, nowa karta albo prośba tej strony."""
    try:
        s = siec(b, karta)
    except (BladCDP, OkienkoStrony):
        return True
    if not s or s.get("dokument") != przed_.dokument or {k["id"] for k in b.karty()} != przed_.karty:
        return True
    return any(z["od"] >= przed_.czas and not _STATYSTYKI.search(z["adres"]) for z in s.get("prosby") or [])


def klopot(b: Przegladarka, karta: str, przed_: Chwila, czas: float = 0.0) -> Klopot | None:
    """None: nic nie wskazuje na błąd. Sprawdza też karty, które klik otworzył; do `czas` sekund czeka na serwer."""
    koniec = time.monotonic() + czas
    nowe = [k["id"] for k in b.karty() if k["id"] not in przed_.karty]
    for k in dict.fromkeys([karta, *nowe]):
        while True:
            try:
                s = siec(b, k)
            except OkienkoStrony:
                break  # strona o coś pyta: mówi o tym `_co_teraz`
            except BladCDP:
                if k not in {x["id"] for x in b.karty()}:
                    break  # karta zamknęła się sama
                if time.monotonic() >= koniec:
                    raise
                time.sleep(0.3)
                continue
            if x := _na_stronie(s, przed_ if k == karta else Chwila(karty=przed_.karty)):
                return x
            if not s or not b._w_drodze(k, str(s.get("adres") or "")):  # noqa: SLF001
                break
            if time.monotonic() >= koniec:
                return Klopot("serwer jeszcze nie odpowiedział") if czas else None
            time.sleep(0.5)
    return None


def sprawdz(b: Przegladarka, karta: str, przed_: Chwila, cel: dict, host: str) -> None:
    """Po zatwierdzonym kliknięciu. Kłopot to błąd z drogą dalej, nigdy „Zrobione”."""
    x = klopot(b, karta, przed_, ODPOWIEDZ_S)
    koniec = time.monotonic() + WGRYWANIE_S
    while x is None and cel.get("pliki") and not _doszlo(b, karta, przed_) and time.monotonic() < koniec:
        time.sleep(0.5)
        x = klopot(b, karta, przed_, ODPOWIEDZ_S)
    if x is None:
        return
    nazwa, ruch = cel.get("nazwa") or "", bool(cel.get("ruch"))
    if x.kod in NIC_NIE_WYSZLO:
        powod = (
            dwa("Nic nie wysłano na stronę {}: dołączonego pliku nie dało się już odczytać.", host)
            if x.kod in PLIKOWE
            else dwa("Nic nie wysłano na stronę {}, bo nie ma połączenia z internetem.", host)
        )
        raise BladDzialania(
            powod,
            f"{'po przeciągnięciu' if ruch else 'po kliknięciu'} „{nazwa}” przeglądarka pokazała {x.kod}: nic nie wyszło do {host}. Formularz przepadł: otwórz "
            f"stronę jeszcze raz (przegladarka_otworz z adresem {cel.get('adres')}), wypełnij, dołącz plik i przygotuj "
            "nową kartę przez przegladarka_zatwierdz_klik",
        )
    raise NieWiadomo(
        f"{'przeciągnąłem' if ruch else 'kliknąłem'} „{nazwa}” na stronie {host}, ale {x.opis}, więc nie wiem, czy to doszło.",
        dla_modelu=f"po zatwierdzonym {'przeciągnięciu' if ruch else 'kliknięciu'} „{nazwa}” na stronie {host}: "
        f"{x.opis}. Nie wiadomo, czy serwer to dostał. {_SPRAWDZ}",
    )


def uwaga(b: Przegladarka, karta: str, przed_: Chwila) -> str:
    """Zdanie dla Kamila po zwykłym kliknięciu albo Enterze. Pusto, gdy nic złego nie widać."""
    try:
        x = klopot(b, karta, przed_)
    except (BladCDP, OkienkoStrony):
        return ""
    return f"Uwaga: {x.opis}. Nie zakładaj, że to się udało. {dalej(x)}\n" if x else ""


def dalej(x: Klopot) -> str:
    if x.kod in NIC_NIE_WYSZLO:
        return "Nic nie wyszło z tego komputera: otwórz stronę jeszcze raz i powtórz."
    return "Gdy to miało coś wysłać albo zmienić, najpierw sprawdź na stronie, czy doszło, a dopiero potem powtarzaj."
