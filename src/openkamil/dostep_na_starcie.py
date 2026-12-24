"""Praca, która rusza długo po prośbie (na godzinę, stałe zadanie, powrót po czekaniu), a miała oddać wynik na zamkniętym
kanale. Ludzie z takich kanałów wychodzą, więc tuż przed startem pytamy komunikator, czy osoba nadal tam jest.

- Jest, albo kanał jest otwarty: bez zmian.
- Nie ma jej: praca przenosi się do jej rozmowy prywatnej, zanim ruszy. Pracuje więc tylko na tym, co ta osoba nadal
  widzi, a wynik zaczyna się zdaniem, dlaczego jest tutaj i co dalej. Na kanale zostaje jedno zdanie bez wyniku: każdy,
  kto tam jest, może poprosić o to samo ze swoim dostępem. Stałe zadanie mówi to raz, a nie przy każdym wyniku.
- Praca, która wraca po przerwaniu, wie, co już zapisała, i nie robi tego drugi raz (slad_pracy.py).
- Nie da się sprawdzić: praca chwilę czeka, a potem też idzie prywatnie. Przerwa w sieci nie ma limitu prób, bo bez niej
  i tak nic by nie wyszło.

Komunikator, który umie to sprawdzić, ma metodę `czyta(rozmowa, osoba)`: True, False, None (nie wiadomo) albo
BrakUprawnienia. Przeniesienie zapisuje się w kolejce, więc restart i ponowiona wysyłka nie wracają na kanał."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from openkamil import slad_pracy
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZlecenieWKolejce
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz, wersja
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.siec import bez_sieci, za_ile
from openkamil.sterowanie import Sterowanie
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

DAWNO = timedelta(
    minutes=15
)  # zwykła prośba, która tyle czekała (limit konta, wyłączony komputer), też jest „na później”
PROBY, ODSTEP_S = 5, 60
MAX_CO = 80

NIE_MA_CIE = (
    "Miałem to oddać na zamkniętym kanale, ale nie ma Cię już na nim, więc piszę tylko do Ciebie. Chodzi o: „{}”."
)
NIE_WIEM = (
    "Miałem to oddać na zamkniętym kanale, ale nie mogę sprawdzić, czy nadal na nim jesteś, więc piszę tylko do Ciebie. "
    "Chodzi o: „{}”."
)
NIE_WIEM_BEZ_ZGODY = tu(
    "Miałem to oddać w zamkniętej rozmowie, ale Slack nie daje mi sprawdzić, kto w niej jest, więc piszę tylko do Ciebie. "
    "Żebym mógł znowu pisać tam, właściciel dodaje mnie do Slacka jeszcze raz w aplikacji OpenKamil i klika „Zezwól”. "
    "Chodzi o: „{}”."
)
# Slack nie podał, czego brakuje, więc nie obiecujemy, że „Zezwól” pomoże.
NIE_WIEM_BEZ_LISTY = (
    "Miałem to oddać w zamkniętej rozmowie, ale Slack nie daje mi sprawdzić, kto w niej jest, więc piszę tylko do Ciebie. "
    "Chodzi o: „{}”."
)
BEZ_LISTY = (NIE_WIEM_BEZ_ZGODY, NIE_WIEM_BEZ_LISTY)
INNY_KANAL = "Jeśli wynik ma trafić na inny kanał, napisz mi na który."
INNY_KANAL_ZADANIA = "Jeśli to stałe zadanie ma pisać na inny kanał albo ma się skończyć, napisz mi to tutaj."
W_WATKU = (
    "Osoby, która to zleciła, nie ma już na tym kanale, więc nie pokażę tu wyniku. Kto chce go tutaj, niech napisze w tym "
    "wątku „@Kamil zrób to”."
)
# Dla reszty kanału, bez treści i bez nazwy zadania: raz, gdy wyniki przestają tu przychodzić.
KANAL_NIE_WIEM = (
    "Nie mogę sprawdzić, czy osoba, która to zleciła, nadal tu jest, więc wynik dostaje tylko ona. Kto chce go tutaj, "
    "niech napisze „@Kamil” i co mam zrobić."
)
KANAL_ZADANIE = (
    "Osoby, która założyła stałe zadanie piszące na tym kanale, już tu nie ma, więc wyniki dostaje teraz tylko ona. Kto "
    "chce je mieć tutaj, niech napisze „@Kamil”, co i kiedy mam robić."
)
KANAL_ZADANIE_NIE_WIEM = (
    "Nie mogę sprawdzić, czy osoba, która założyła stałe zadanie piszące na tym kanale, nadal tu jest, więc wyniki "
    "dostaje teraz tylko ona. Kto chce je mieć tutaj, niech napisze „@Kamil”, co i kiedy mam robić."
)
# Bez uprawnienia nowe stałe zadanie z tej rozmowy też poszłoby prywatnie, więc nie radzimy go tu zakładać.
KANAL_BEZ_LISTY = (
    "Slack nie pokazuje mi, kto jest w tej rozmowie, więc stałe zadania i przypomnienia dostaje prywatnie tylko osoba, "
    "która o nie prosiła. Kto chce coś tutaj od razu, niech napisze „@Kamil” i co mam zrobić."
)
KANAL_RAZ = (
    "Osoby, która zleciła mi zadanie z wynikiem na tym kanale, już tu nie ma, więc wynik dostaje tylko ona. Kto chce go "
    "tutaj, niech napisze „@Kamil” i co mam zrobić."
)
KANAL_PRZYPOMNIENIE = (
    "Było tu umówione przypomnienie, ale osoby, która o nie prosiła, już tu nie ma, więc dostała je tylko ona. Kto chce "
    "własne, niech napisze „@Kamil”, o czym i kiedy przypomnieć."
)
KANAL_PRZYPOMNIENIE_NIE_WIEM = (
    "Było tu umówione przypomnienie, ale nie mogę sprawdzić, czy osoba, która o nie prosiła, nadal tu jest, więc dostała "
    "je tylko ona. Kto chce własne, niech napisze „@Kamil”, o czym i kiedy przypomnieć."
)
NOTA = (
    "Wynik idzie do rozmowy prywatnej tej osoby, bo nie ma potwierdzenia, że nadal jest na kanale, na który miał trafić. "
    "OpenKamil sam jej to napisze nad Twoją odpowiedzią. Tamtego kanału i jego plików nie używaj."
)


class Odloz(Exception):
    """Komunikator teraz nie odpowiada: zapytamy jeszcze raz za `za` sekund."""

    def __init__(self, za: float):
        super().__init__(f"za {za:.0f} s")
        self.za = za


class BrakUprawnienia(Exception):
    """Komunikator nie pozwala Kamilowi sprawdzić, kto jest w rozmowie. Czekanie nic nie da. `braki`: czego brakuje;
    puste, gdy komunikator tego nie podał."""

    def __init__(self, braki: frozenset[str] = frozenset()) -> None:
        super().__init__(", ".join(sorted(braki)))
        self.braki = braki


def dlaczego_prywatnie(kanal: Any, m: Miejsce, osoba: str) -> str | None:
    """Wzór zdania, gdy wynik ma pójść prywatnie, albo None, gdy może zostać na miejscu. Rzuca błąd komunikatora."""
    czyta = getattr(kanal, "czyta", None)
    if czyta is None:
        return None
    try:
        jest = czyta(m.rozmowa, osoba)
    except BrakUprawnienia as e:
        return NIE_WIEM_BEZ_ZGODY if e.braki else NIE_WIEM_BEZ_LISTY
    return None if jest else NIE_WIEM if jest is None else NIE_MA_CIE


def przenies(id_: int, rozmowa: Rozmowa, zl: Zlecenie, rutyna_id: int | None) -> bool:
    """Przed startem zlecenia z kolejki. True: zapisało się w kolejce jako prywatne, więc trzeba je odczytać na nowo."""
    from openkamil import rutyny
    from openkamil.rutyny import przebieg
    from openkamil.rutyny.pora import Pora

    m = zl.miejsce
    if zl.prywatna or m.kanal == "aplikacja":
        return False
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        dane, utworzono = json.loads(w.dane), w.utworzono
        r = s.get(Rutyna, rutyna_id) if rutyna_id is not None else None
        nazwa, mailem = (r.nazwa, bool(rutyny.adresy_mail(r))) if r is not None else ("", False)
        jednorazowe = r is not None and Pora.z_json(r.pora).jednorazowa
    if mailem:  # wynik nie idzie na kanał, a wysyłki pilnuje osobna zgoda
        return False
    utworzono = utworzono if utworzono.tzinfo else utworzono.replace(tzinfo=UTC)
    if not (zl.sam or rutyna_id is not None or datetime.now(UTC) - utworzono > DAWNO):
        return False
    osoba = zl.od_innej or zl.zlecajacy
    try:
        wzor = dlaczego_prywatnie(rozmowa.kanal, m, osoba)
    except Exception as e:  # noqa: BLE001  (sieć, limit albo usterka komunikatora)
        log.warning("czy osoba nadal jest na kanale: %s", type(e).__name__)
        wzor = NIE_WIEM
        n = dane.get("proby_dostepu", 0) + 1
        if bez_sieci(e) or n < PROBY:
            _zapisz(id_, dane | {"proby_dostepu": n})
            raise Odloz(max(ODSTEP_S, za_ile(e) or 0)) from e
    if wzor is None:
        if rutyna_id is not None:
            przebieg.poza_kanalem(rutyna_id, False)  # osoba wróciła: gdyby znowu wyszła, kanał ma się dowiedzieć
        return False
    en = _po_angielsku(rutyna_id, zl, osoba)
    dm = _rozmowa_prywatna(rozmowa.kanal, m, osoba)
    zdanie = dopisek(wzor, nazwa or zl.wlasne or zl.tekst, zadanie=rutyna_id is not None)
    dane |= {
        "prywatna": True,
        "zamknieta": True,
        "historia": [],  # wątek i tło z kanału: tej osoby już tam nie ma
        "tlo": [],
        "wznowienie": None,
        "wiadomosc": "",
        "nota": "\n".join(x for x in (dane.get("nota"), NOTA) if x),
        "spoznienie": " ".join(x for x in (dane.get("spoznienie"), str(wersja(zdanie, en))) if x),
    }
    kto = f"{m.kanal}:{m.zespol}:{zl.zlecajacy}"
    prywatnie = replace(m, rozmowa=dm, watek="")
    stary, nowy = (slad_pracy.klucz(Sterowanie(id_), kto, x) for x in (m, prywatnie))
    slad_pracy.przenies_zapisy(stary, nowy)  # przed zapisem w kolejce: przerwa między nimi niczego nie gubi
    _zapisz(id_, dane, rozmowa=dm, watek="", wiadomosc="")
    slad_pracy.koniec(stary, ok=True, oddane=False)
    log.info("zlecenie %s idzie prywatnie: osoby nie ma na kanale albo nie da się tego sprawdzić", id_)
    wyszla = wzor == NIE_MA_CIE
    try:
        if rutyna_id is None:
            powiedz(rozmowa, m, W_WATKU if wyszla else KANAL_NIE_WIEM, en)
        elif jednorazowe or przebieg.poza_kanalem(rutyna_id, True):
            raz, stale = (KANAL_RAZ, KANAL_ZADANIE) if wyszla else (KANAL_NIE_WIEM, KANAL_ZADANIE_NIE_WIEM)
            stale = KANAL_BEZ_LISTY if wzor in BEZ_LISTY else stale
            powiedz(rozmowa, m, raz if jednorazowe else stale, en, rutyna_id, osoba)
    except Exception:  # noqa: BLE001  (osoba i tak dostanie wynik prywatnie)
        log.info("zdanie na dawnym kanale nie wyszło", exc_info=True)
    return True


def powiedz(rozmowa: Rozmowa, m: Miejsce, wzor: str, en: bool, rutyna_id: int | None = None, osoba: str = "") -> None:
    """Jedno zdanie dla tych, którzy na kanale zostali. Stałe zadanie pisze tam tylko, gdy ma na to zgodę."""
    from openkamil.rutyny import zgody_rutyn

    tekst = str(wersja(dwa(wzor), en))
    if rutyna_id is not None:
        nr = zgody_rutyn.zdanie_na_kanal(rutyna_id, rozmowa.kanal, m, osoba, tekst, wolaj=False)
        m = replace(m, watek=zgody_rutyn.watek_zadania(rutyna_id)[0])
    else:
        nr = rozmowa.kanal.odpisz(m, tekst, None) if m.watek else rozmowa.kanal.napisz(m.rozmowa, tekst)
    if nr:
        rozmowa._zapisz_kamila(replace(m, watek=m.watek or nr), nr, tekst)


def przypomnienie(
    kanal: Any, m: Miejsce, osoba: str, prywatna: bool, tresc: str
) -> tuple[Miejsce, Dwujezyczny, str] | None:
    """Przypomnienie na zamknięty kanał, z którego osoba wyszła: dokąd, z jakim dopiskiem i co powiedzieć na kanale, gdy
    już do niej dojdzie. None: bez zmian. Ma swoją
    porę, więc na odpowiedź komunikatora nie czeka; tylko brak sieci zostawia ponowieniom zegara."""
    if prywatna or m.kanal == "aplikacja":
        return None
    try:
        wzor = dlaczego_prywatnie(kanal, m, osoba)
    except Exception as e:  # noqa: BLE001
        if bez_sieci(e):
            raise
        log.warning("czy osoba nadal jest na kanale: %s", type(e).__name__)
        wzor = NIE_WIEM
    if wzor is None:
        return None
    dokad = replace(m, rozmowa=_rozmowa_prywatna(kanal, m, osoba), watek="")
    na_kanal = KANAL_PRZYPOMNIENIE if wzor == NIE_MA_CIE else KANAL_PRZYPOMNIENIE_NIE_WIEM
    na_kanal = KANAL_BEZ_LISTY if wzor in BEZ_LISTY else na_kanal
    return dokad, dopisek(wzor, tresc, zadanie=False), na_kanal


def dopisek(wzor: str, co: str, *, zadanie: bool) -> Dwujezyczny:
    co = " ".join(co.split())
    co = co if len(co) <= MAX_CO else f"{co[: MAX_CO - 1].rstrip()}…"
    return polacz(dwa(wzor, co.rstrip(".")), dwa(INNY_KANAL_ZADANIA if zadanie else INNY_KANAL), sep=" ")


def _rozmowa_prywatna(kanal: Any, m: Miejsce, osoba: str) -> str:
    from openkamil.kanaly import slack
    from openkamil.rutyny.zgody_rutyn import rozmowa_prywatna

    # Slack: numer samej rozmowy, żeby odpowiedź osoby pod wynikiem trafiła do tej samej rozmowy w dzienniku.
    if m.kanal == slack.KANAL and (klient := getattr(kanal, "client", None)) is not None:
        try:
            return slack.rozmowa_prywatna(klient, osoba)
        except Exception as e:  # noqa: BLE001  (Slack przyjmie też sam identyfikator osoby)
            log.warning("rozmowa prywatna na Slacku: %s", type(e).__name__)
            return osoba
    # Gdy nie da się jej otworzyć, wysyłka się nie uda, a kolejka znajdzie inną drogę (aplikacja, czekanie na osobę).
    return rozmowa_prywatna(kanal, m.kanal, osoba) or osoba


def _po_angielsku(rutyna_id: int | None, zl: Zlecenie, osoba: str) -> bool:
    from openkamil import rutyny
    from openkamil.kanaly.slowa_kart import po_angielsku_tu

    if rutyna_id is not None:
        return rutyny.pisze_po_angielsku(rutyna_id, zl.miejsce, osoba)
    return po_angielsku_tu(zl.miejsce, osoba, zl.wlasne)


def _zapisz(id_: int, dane: dict, **pola: str) -> None:
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        w.dane = json.dumps(dane, ensure_ascii=False)
        for k, v in pola.items():
            setattr(w, k, v)
