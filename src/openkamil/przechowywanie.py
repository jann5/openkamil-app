"""Przechowywanie danych: co wygasa, kiedy, i co Kamil robi przed usunięciem.

Pamięć Kamila (fakty, ustalenia, preferencje, instrukcje, profil firmy, cennik i ich kopia w plikach .md) nie wygasa
nigdy. Usuwa ją tylko człowiek. Wygasają wyłącznie surowe zapisy (domyślne dni w `config.py`, 0 wyłącza wygasanie):

- dziennik rozmów w Slacku i Teams: wątek po `przechowuj_rozmowy_dni` od ostatniej wiadomości. Zanim zniknie, Kamil
  wypisuje z niego trwałe fakty do pamięci (`pamiec_wyciaganie.przenies_przed_wygasnieciem`, z zakresem nie szerszym
  niż krąg osób, które widziały wątek). Gdy to się nie uda (brak konta AI, limit), wątek czeka do następnego
  przebiegu, więc wiedza nie przepada po cichu;
- historia rozmów Teams (to, co Teams przysłał Kamilowi, `kanaly/teams_historia.py`): każda wiadomość po
  `przechowuj_rozmowy_dni` od wysłania;
- historia pracy Kamila (kroki zleceń i uruchomienia stałych zadań, historia_pracy.py): po `przechowuj_rozmowy_dni`;
- zakończone zlecenia z kolejki (stan, historia i treść rozmowy z aplikacji): po `przechowuj_zlecenia_dni` od końca.
  Wiedzę z nich Kamil zapisuje już po każdym zleceniu. Tak samo wynik zadania innej osoby, który czeka, aż będzie
  można do niej pisać prywatnie (od założenia zlecenia);
- pliki zleceń (załączniki od człowieka, gotowe pliki Kamila, eksporty, próby): po `przechowuj_pliki_dni` od zapisu,
  chyba że człowiek kliknął przy nich „Zachowaj” albo pracuje na nich stałe zadanie (pliki_zachowane.py);
- kopie załączników do maili i plików do Teams, które czekają na zgodę: tak samo, ale nigdy przed końcem ważności
  karty ani przed porą, na którą człowiek ustawił wysyłkę (wysylka_pozniej.py);
- kopie plików z rozmów prywatnych w Teams (link od Teams działa krótko): po 7 dniach od wiadomości;
- zapis długiego nagrania, odłożony na wypadek przerwania pracy: po `nagrania.ZAPIS_DNI` dniach;
- odebrane wiadomości Kamila w aplikacji: po `przechowuj_wiadomosci_dni`;
- pliki usunięte na ekranie „Pliki”: po 30 dniach od usunięcia (pliki_usuniete.py);
- prośby „Połącz…” z okna aplikacji, ze słowami osoby: po 7 dniach albo z usuniętą rozmową (karty_po_restarcie.py);
- usunięte listy i zmiany list zapamiętane do cofnięcia: po 30 dniach (listy.py). Same listy nie wygasają. Tak samo
  panele (panele.py) i specjaliści (specjalisci.py), a wątek, w którym od 90 dni nikt nie pisał, wraca do Kamila bez specjalizacji.

Nie wygasają: pamięć, stałe zadania, zgody, połączenia i konta AI (żyją, dopóki człowiek ich nie usunie) oraz dziennik
działań bez pytania (kto, co i kiedy zrobił w czyim imieniu). Porządki robi wątek w tle raz na dobę. Po nich powstaje
kopia bazy na wypadek uszkodzenia pliku (kopia_danych.py): zostają dwie ostatnie, a po aktualizacji także ta sprzed niej.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select

from openkamil import kopia_danych, listy, panele, pliki_usuniete, pliki_zachowane, specjalisci, wysylka_pozniej
from openkamil.config import ustawienia
from openkamil.db.modele import ProwadzonyWatek, WiadomoscAplikacji, ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.db.polaczenie import sesja
from openkamil.nagrania import usun_stare_zapisy
from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

KATALOGI_PLIKOW = ("pliki", "zlecenia-aplikacji", "eksport", "proba", "niedokonczone", "pliki-rozmow", "czytane")
# Kopie, które czekają na kliknięcie człowieka: załączniki maili, pliki do Teams, do wpisu stałego zadania, dla Kamila
# innej osoby i dołączone na stronie w przeglądarce.
CZEKAJACE_NA_ZGODE = ("poczta/wychodzace", "teams-pliki", "rutyny-wpisy", "kamile-do-oddania", "strona-pliki")
# „czeka_na_osobe”: wynik, który nie doczekał się osoby, to taki sam surowy zapis jak skończone zlecenie.
STANY_KONCOWE = ("gotowe", "blad", "przerwane", "zatrzymane", "czeka_na_osobe")
MAX_WATKOW = 20  # tyle wątków na jeden przebieg: przeniesienie wiedzy zużywa limit konta AI
PIERWSZY_PRZEBIEG_S = 10 * 60
CO_ILE_S = 24 * 3600


@dataclass(frozen=True)
class Okresy:
    rozmowy_dni: int
    zlecenia_dni: int
    pliki_dni: int
    wiadomosci_dni: int

    @classmethod
    def z_ustawien(cls) -> Okresy:
        u = ustawienia()
        return cls(
            u.przechowuj_rozmowy_dni, u.przechowuj_zlecenia_dni, u.przechowuj_pliki_dni, u.przechowuj_wiadomosci_dni
        )


@dataclass
class Wynik:
    kiedy: str
    watki_usuniete: int = 0
    watki_czekaja: int = 0  # przeniesienie wiedzy się nie udało; spróbujemy przy następnym przebiegu
    zlecenia: int = 0
    wiadomosci: int = 0
    pliki: int = 0
    okresy: dict = field(default_factory=dict)


_ostatni: Wynik | None = None


def ostatni() -> Wynik | None:
    return _ostatni


def _granica(teraz: datetime, dni: int) -> datetime | None:
    return teraz - timedelta(days=dni) if dni > 0 else None


def _naiwna(t: datetime) -> datetime:
    """SQLite oddaje daty bez strefy; porównujemy w UTC bez strefy, Postgres z nią."""
    return t.astimezone(UTC).replace(tzinfo=None)


def _stare_watki(granica: datetime, limit: int) -> list[Miejsce]:
    ostatnia = func.max(ZdarzenieRozmowy.zapisano)
    with sesja() as s:
        bind = s.get_bind()
        g = granica if bind.dialect.name != "sqlite" else _naiwna(granica)
        wiersze = s.execute(
            select(ZdarzenieRozmowy.kanal, ZdarzenieRozmowy.zespol, ZdarzenieRozmowy.rozmowa, ZdarzenieRozmowy.watek)
            .group_by(ZdarzenieRozmowy.kanal, ZdarzenieRozmowy.zespol, ZdarzenieRozmowy.rozmowa, ZdarzenieRozmowy.watek)
            .having(ostatnia < g)
            .order_by(ostatnia)
            .limit(limit)
        ).all()
    return [Miejsce(*w) for w in wiersze]


def usun_watek(m: Miejsce) -> int:
    """Dziennik jednego wątku i zapis, kto go prowadził. Zwraca liczbę usuniętych zdarzeń."""
    with sesja() as s:
        n = s.execute(
            delete(ZdarzenieRozmowy).where(
                ZdarzenieRozmowy.kanal == m.kanal,
                ZdarzenieRozmowy.zespol == m.zespol,
                ZdarzenieRozmowy.rozmowa == m.rozmowa,
                ZdarzenieRozmowy.watek == m.watek,
            )
        ).rowcount
        s.execute(
            delete(ProwadzonyWatek).where(
                ProwadzonyWatek.kanal == m.kanal,
                ProwadzonyWatek.zespol == m.zespol,
                ProwadzonyWatek.rozmowa == m.rozmowa,
                ProwadzonyWatek.watek == m.watek,
            )
        )
    return int(n or 0)


def _stare_pliki(granica: datetime, teraz: datetime) -> int:
    from openkamil.szkice import WAZNOSC

    korzen = ustawienia().katalog_danych
    zwykly, z_karta = granica.timestamp(), min(granica, teraz - WAZNOSC).timestamp()
    n = 0
    zachowane, do_wyslania = pliki_zachowane.foldery(), wysylka_pozniej.trzymane()
    if do_wyslania is None:  # nie wiadomo, co jeszcze ma wyjść: posprząta następnym razem
        return 0
    for nazwa in (*(KATALOGI_PLIKOW if zachowane is not None else ()), *CZEKAJACE_NA_ZGODE):
        prog = z_karta if nazwa in CZEKAJACE_NA_ZGODE else zwykly
        k = korzen / nazwa
        if not k.is_dir():
            continue
        for p in k.iterdir():
            try:
                if p in (zachowane or ()) or p in do_wyslania or najnowszy(p) >= prog:
                    continue
                shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
                n += 1
            except OSError:
                log.warning("przechowywanie: nie udało się usunąć %s", p.name, exc_info=True)
    return n


def najnowszy(p: Path) -> float:
    """Czas ostatniej zmiany pliku albo czegokolwiek w folderze (dopisany plik przedłuża życie całego zlecenia)."""
    t = p.lstat().st_mtime
    if p.is_dir() and not p.is_symlink():
        for q in p.rglob("*"):
            t = max(t, q.lstat().st_mtime)
    return t


def porzadki(
    teraz: datetime | None = None,
    *,
    przenies: Callable[[Miejsce], bool] | None = None,
    okresy: Okresy | None = None,
) -> Wynik:
    """Jeden przebieg: usuwa surowe zapisy starsze niż okresy. `przenies(miejsce)` przenosi wiedzę z wątku do pamięci
    i zwraca True, gdy wątek można usunąć (domyślnie Kamil na koncie AI właściciela)."""
    global _ostatni
    teraz = teraz or datetime.now(UTC)
    o = okresy or Okresy.z_ustawien()
    if przenies is None:
        from openkamil.pamiec_wyciaganie import przenies_przed_wygasnieciem

        przenies = przenies_przed_wygasnieciem
    w = Wynik(kiedy=teraz.isoformat(timespec="seconds"), okresy=asdict(o))

    if (g := _granica(teraz, o.rozmowy_dni)) is not None:
        for m in _stare_watki(g, MAX_WATKOW):
            try:
                ok = bool(przenies(m))
            except Exception:  # noqa: BLE001  (nie usuwamy, gdy nie udało się zachować wiedzy)
                log.exception("przechowywanie: przeniesienie wiedzy z wątku")
                ok = False
            if ok:
                usun_watek(m)
                w.watki_usuniete += 1
            else:
                w.watki_czekaja += 1

    with sesja() as s:
        sqlite = s.get_bind().dialect.name == "sqlite"
        if (g := _granica(teraz, o.zlecenia_dni)) is not None:
            g = _naiwna(g) if sqlite else g
            koniec = func.coalesce(ZlecenieWKolejce.zakonczono, ZlecenieWKolejce.utworzono)
            w.zlecenia = int(
                s.execute(delete(ZlecenieWKolejce).where(ZlecenieWKolejce.stan.in_(STANY_KONCOWE), koniec < g)).rowcount
                or 0
            )
        if (g := _granica(teraz, o.wiadomosci_dni)) is not None:
            g = _naiwna(g) if sqlite else g
            w.wiadomosci = int(
                s.execute(
                    delete(WiadomoscAplikacji).where(
                        WiadomoscAplikacji.odebrana.is_(True), WiadomoscAplikacji.utworzono < g
                    )
                ).rowcount
                or 0
            )

    if (g := _granica(teraz, o.pliki_dni)) is not None:
        w.pliki = _stare_pliki(g, teraz)
    pliki_usuniete.porzadki(teraz.timestamp())
    usun_stare_zapisy(teraz.timestamp())
    from openkamil import historia_pracy, karty_po_restarcie, przeczytane, uwaga
    from openkamil.kanaly import pamiec_plikow, slack_odebrane
    from openkamil.projekty import przywracanie
    from openkamil.przegladarka import dolaczone

    dolaczone.posprzataj()
    uwaga.porzadki()
    karty_po_restarcie.porzadki_okna(teraz.timestamp())

    pamiec_plikow.posprzataj()
    slack_odebrane.porzadki(teraz.timestamp(), o.rozmowy_dni)
    przeczytane.porzadki(teraz.timestamp(), o.rozmowy_dni)
    historia_pracy.porzadki(teraz.timestamp(), o.rozmowy_dni)

    listy.porzadki(teraz)
    panele.porzadki(teraz)
    specjalisci.porzadki(teraz)
    przywracanie.porzadki(teraz.timestamp())

    if w.watki_czekaja:
        log.warning(
            "przechowywanie: %d wątków czeka, bo Kamil nie przeniósł z nich wiedzy (konto AI?)", w.watki_czekaja
        )
    log.info("przechowywanie: %s", asdict(w))
    _ostatni = w
    return w


class Porzadki:
    """Wątek w tle: pierwszy przebieg kilka minut po starcie, potem raz na dobę."""

    def __init__(self, *, pierwszy_s: float = PIERWSZY_PRZEBIEG_S, co_ile_s: float = CO_ILE_S):
        self.pierwszy_s, self.co_ile_s = pierwszy_s, co_ile_s
        self._stop = threading.Event()
        self._watek: threading.Thread | None = None

    def start(self) -> None:
        if self._watek is not None and self._watek.is_alive():
            return
        self._stop.clear()
        self._watek = threading.Thread(target=self._petla, name="przechowywanie", daemon=True)
        self._watek.start()

    def zatrzymaj(self, czekaj: float = 5.0) -> None:
        self._stop.set()
        if self._watek is not None:
            self._watek.join(czekaj)
        self._watek = None

    def _petla(self) -> None:
        czekaj = self.pierwszy_s
        while not self._stop.wait(czekaj):
            start = time.monotonic()
            try:
                porzadki()
            except Exception:
                log.exception("przechowywanie: przebieg")
            try:
                kopia_danych.zrob()  # po porządkach: to, co wygasło, nie trafia do nowej kopii
            except Exception:
                log.exception("kopia danych")
            czekaj = max(60.0, self.co_ile_s - (time.monotonic() - start))


_porzadki: Porzadki | None = None


def porzadki_w_tle() -> Porzadki:
    global _porzadki
    if _porzadki is None:
        _porzadki = Porzadki()
    return _porzadki
