"""Aktualizacja, która sama się cofa.

Kolejność: obraz z dobrym podpisem, chwila bez pracy, stop, kopia bazy, start nowej wersji, sprawdzenie. Gdy nowa wersja nie
wstanie albo zaraz padnie, wraca poprzedni obraz, a baza tylko wtedy, gdy nowa wersja zdążyła ją przebudować. Etap jest na
dysku, więc zanik prądu w połowie też kończy się poprzednią wersją."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from .kontener import BladDockera, Kontener
from .obraz import Obraz

log = logging.getLogger(__name__)

CZEKAJ_NA_WOLNE_S = 30 * 60
WSTAJE_S = 180
STABILNA_S = 60
PADA_RAZY = 20  # tyle razy (co 3 s) widziany między upadkami: to nie powolny start, tylko zepsuta wersja


class NieWstala(Exception):
    """`powod` mówi, co się stało; `wrocila`: czy poprzednia wersja działa."""

    def __init__(self, powod: str, wrocila: bool):
        super().__init__(powod)
        self.powod, self.wrocila = powod, wrocila


class Aktualizacja:
    """`stan`: zapisany opis maszyny (wersja, obraz, numer, poprzedni, aktualizacja), `zapisz`: zapis na dysk."""

    def __init__(self, k: Kontener, stan: dict, zapisz: Callable[[], None], spij: Callable[[float], None] = time.sleep):
        self.k, self.stan, self.zapisz, self.spij = k, stan, zapisz, spij
        self.wstaje_s, self.stabilna_s = WSTAJE_S, STABILNA_S

    def _etap(self, etap: str | None, **reszta) -> None:
        self.stan["aktualizacja"] = None if etap is None else {"etap": etap, **reszta}
        self.zapisz()

    def _zdrowy(self) -> bool:
        try:
            return self.k.stan() in ("dziala", "wstaje") and self.k.w_srodku("zdrowie", czas=30)["dziala"] is True
        except (BladDockera, ValueError, KeyError):
            return False

    def czekaj_na_wolne(self) -> None:
        """Najpierw Kamil kończy to, co robi. Po CZEKAJ_NA_WOLNE_S i tak: zlecenia wznowi po starcie z kolejki."""
        for _ in range(CZEKAJ_NA_WOLNE_S // 10):
            try:
                if not self.k.w_srodku("zdrowie", czas=30)["pracuje"]:
                    return
            except (BladDockera, ValueError, KeyError):
                return
            self.spij(10)

    def _wstal(self) -> bool:
        """Odpowiada w ciągu `wstaje_s`, a potem jeszcze przez `stabilna_s` bez przerwy."""
        pada = 0
        for _ in range(self.wstaje_s // 3):
            if self._zdrowy():
                break
            stan = self.k.stan()
            pada += stan == "pada"
            if stan in ("brak", "stoi", "zly_klucz") or pada >= PADA_RAZY:
                return False
            self.spij(3)
        else:
            return False
        for _ in range(self.stabilna_s // 10):
            self.spij(10)
            if not self._zdrowy():
                return False
        return True

    def wykonaj(self, o: Obraz) -> None:
        stary = self.stan.get("obraz")
        if stary == o.obraz and self._zdrowy():
            return
        if stary:
            self.czekaj_na_wolne()
        self._etap("stop", obraz=o.obraz)
        try:
            self.k.usun()
            if stary:
                self.k.obok("migawka", stary)
            self._etap("start", obraz=o.obraz)
            self.k.uruchom(o.obraz)
            powod = None if self._wstal() else "nie_wstala"
        except (BladDockera, ValueError) as e:
            powod = getattr(e, "powod", "docker")
        if powod:
            raise NieWstala(powod, self.cofnij())
        poprzedni = self.stan.get("poprzedni")
        self.stan.update(
            wersja=o.wersja, obraz=o.obraz, numer=o.numer, poprzedni=stary if stary != o.obraz else poprzedni
        )
        self._etap(None)
        for porzadki in (
            lambda: self.k.w_srodku("usun-migawke"),
            lambda: self.k.usun_obraz(poprzedni) if poprzedni and poprzedni not in (stary, o.obraz) else None,
        ):
            try:
                porzadki()
            except (BladDockera, ValueError):
                log.info("aktualizacja: porządki zostają na następny raz")

    def cofnij(self) -> bool:
        """Powrót do obrazu sprzed aktualizacji. Można wołać wiele razy (także po restarcie maszyny w połowie)."""
        etap, stary = self.stan.get("aktualizacja") or {}, self.stan.get("obraz")
        wrocila = False
        try:
            self.k.usun()
            if stary:
                if etap.get("etap") == "start":
                    try:
                        self.k.obok("przywroc-migawke", stary)
                    except BladDockera as e:
                        if e.powod != "brak_migawki":
                            raise
                self.k.uruchom(stary)
                wrocila = self._wstal()
        except (BladDockera, ValueError):
            log.warning("aktualizacja: powrót do poprzedniej wersji nie wyszedł")
        if wrocila or not stary:
            self._etap(None)
        if (nieudany := etap.get("obraz")) and nieudany != stary:
            try:
                self.k.usun_obraz(nieudany)
            except BladDockera:
                log.info("aktualizacja: obraz nieudanej wersji zostaje do porządków")
        return wrocila
