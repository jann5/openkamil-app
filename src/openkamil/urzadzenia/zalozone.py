"""Konto założone na tym komputerze: znak życia i prośby o jego usunięcie z innych urządzeń.

Gdy tego komputera już nie ma, konto usuwa się po 7 dniach od prośby i 21 dniach jego ciszy. Dopóki jest, sam upływ czasu
niczego nie usuwa, bo co kilka godzin daje koncie znak podpisany własnym kluczem. Nie używa do tego sesji, więc działa też po
wylogowaniu i nie zastąpi go nikt, kto ma tylko skrzynkę albo cudze urządzenie."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from openkamil.czuwanie import czekaj

from . import protokol as p
from .konto import BladKonta

if TYPE_CHECKING:
    from .komputer import Komputer

log = logging.getLogger(__name__)

ZYJE_CO_S = 6 * 3600.0
PO_BLEDZIE_CO_S = 10 * 60.0
SPRAWDZ_CO_S = 60.0


class Zalozone:
    def __init__(self, k: Komputer):
        self.k = k
        self.usuniecia: list[dict] = []  # prośby, które czekają na człowieka przy tym komputerze
        self._pora: float | None = None  # brak: od razu
        self._logowanie = 0
        self._stop = threading.Event()
        self._watek: threading.Thread | None = None

    def moze(self) -> bool:
        """Klucz powstaje przy pierwszym logowaniu. `zalozyl` False: konto powiedziało, że założył je kto inny."""
        dane = self.k.sejf.dane
        return bool(dane.get("klucz_zgody")) and dane.get("zalozyl") is not False

    def tutaj(self, konto: dict) -> bool | None:
        """Czy to konto założył ten komputer. Konto poznajemy po numerze, który ma na nim ten komputer. None: jeszcze nie wiadomo."""
        numery = self.k.sejf.dane.get("zalozone_tu")
        return None if numery is None else konto["id"] in numery

    def wylogowane(self) -> dict | None:
        """Konto założone na tym komputerze, z którego go wylogowano. Usunąć je można tu dalej: wystarcza podpis, bo kod do
        logowania przychodzi na skrzynkę, do której mógł wejść ktoś obcy. Maila tak samo, ale nie po odłączeniu."""
        w = None if self.k._na_koncie() else self.k._do_usuniecia()
        if not w or not self.tutaj(w):
            return None
        return {"mail": w["mail"], "zmieni_mail": w is self.k.sejf.dane["konto"] and not w.get("odlaczony")}

    def start(self) -> None:
        with self.k._lock:
            if not self.moze() or (self._watek and self._watek.is_alive()):
                return
            self._stop.clear()
            self._watek = threading.Thread(target=self._pilnuj, daemon=True, name="urzadzenia-zyje")
            self._watek.start()

    def zamknij(self) -> None:
        self._stop.set()

    def po_zalogowaniu(self) -> None:
        """To logowanie mogło założyć konto, więc pytamy konto od nowa."""
        with self.k._lock:
            self._logowanie += 1
            self._pora = None
            self.k.sejf.ustaw(zalozyl=None, zalozone_tu=None)
        self.start()

    def _pilnuj(self) -> None:
        while self.moze():
            self.gdy_pora()
            if czekaj(self._stop, SPRAWDZ_CO_S):
                return

    def gdy_pora(self) -> None:
        if self._pora is None or self.k.zegar() >= self._pora:
            self._pora = self.k.zegar() + PO_BLEDZIE_CO_S
            self._sprobuj()

    def _sprobuj(self) -> None:
        try:
            self.daj_znak()
        except BladKonta as e:
            log.info("urządzenia: konto nie przyjęło znaku życia (%s)", e.kod)
        except Exception:  # noqa: BLE001  (następna próba za minutę)
            log.exception("urządzenia: znak życia dla konta")

    def daj_znak(self, decyzja: str = "", konto: str = "", od: str = "", jezyk: str = "pl") -> bool | None:
        """Znak życia, a z nim ewentualnie decyzja człowieka. Oddaje, czy konto zna ten komputer jako ten, który je założył."""
        z, ktore = self.k.konto, self._logowanie
        klucz = self.k.sejf.klucz_zgody()
        publiczny = p.b64(p.publiczny(klucz))
        numer = z.zapytaj("POST", "zyje/numer", {"klucz": publiczny}, jezyk=jezyk).get("numer")
        if not isinstance(numer, str) or not numer:
            return None
        cialo = {
            "klucz": publiczny,
            "numer": numer,
            "podpis": p.podpisz_zyje(klucz, numer, decyzja, konto, od),
            "jezyk": jezyk,
        }
        if decyzja:
            cialo |= {"decyzja": decyzja, "konto": konto, "od": od}
        d = z.zapytaj("POST", "zyje", cialo, jezyk=jezyk)
        zna = d.get("zna")
        if not isinstance(zna, bool):
            return None
        prosby = [
            {"konto": x["konto"], "mail": x["mail"], "od": x["od"]}
            for x in d.get("prosby") or []
            if isinstance(x, dict)
            and isinstance(x.get("konto"), str)
            and isinstance(x.get("mail"), str)
            and type(x.get("od")) is int
        ]
        tu = [x for x in d.get("urzadzenia") or [] if isinstance(x, str)] if zna else []
        with self.k._lock:
            if ktore == self._logowanie:  # w tym czasie ktoś mógł tu właśnie założyć konto
                self.usuniecia, self._pora = prosby, self.k.zegar() + ZYJE_CO_S
                dane = self.k.sejf.dane
                if dane.get("zalozyl") is not zna or dane.get("zalozone_tu") != tu:
                    slady = [s for s in self.k._slady() if s["id"] in tu]  # po cudzych i usuniętych nic nie zostaje
                    self.k.sejf.ustaw(zalozyl=zna, zalozone_tu=tu, zszedl=slady)
        return zna

    def zauwaz(self, zmiana: object, mail: object) -> bool:
        """Co konto mówi o czekającej zmianie. Prośbę o usunięcie, o której ten komputer jeszcze nie wie, sprawdza od razu,
        żeby człowiek przy nim zobaczył pytanie, a nie samą datę. True: konto dostało przed chwilą znak życia."""
        if not isinstance(zmiana, dict) or zmiana.get("co") != "usun":
            self.zapomnij(mail)  # odwołana gdzie indziej
            return False
        if not zmiana.get("komputer") or any(x["mail"] == mail for x in self.usuniecia) or not self.moze():
            return False
        if not self.k._co_najwyzej("", "zyje", SPRAWDZ_CO_S):
            return False
        self._sprobuj()
        return any(x["mail"] == mail for x in self.usuniecia)

    def zapomnij(self, mail: object) -> None:
        with self.k._lock:
            self.usuniecia = [x for x in self.usuniecia if x["mail"] != mail]

    def rozstrzygnij(self, konto: str, od: int, usun: bool, jezyk: str = "pl") -> bool:
        """„Usuń konto” albo „Zostaw konto” w oknie tego komputera. Oddaje, czy konto zniknęło."""
        k = self.k
        with k._zmiana:
            prosba = next((x for x in self.usuniecia if x["konto"] == konto and x["od"] == od), None)
            if prosba is None:
                raise BladKonta(404, "nie_czeka")
            stad = k.sejf.dane.get("mail") == prosba["mail"]  # konto, na którym ten komputer jest albo był ostatnio
            ktore = (k._wpis(mail=prosba["mail"]) or {}).get("id", "") if stad else ""
            if usun and stad:
                k._oznacz_usuwane(True, ktore)  # gdyby odpowiedź zginęła, następne sprawdzenie konta dokończy to tutaj
            try:
                self.daj_znak("usun" if usun else "zostaw", konto, str(od), jezyk)
            except BladKonta as e:
                if e.status not in (0, 403):
                    k._oznacz_usuwane(False, ktore)
                    raise
                zna = self.daj_znak(jezyk=jezyk)  # decyzja mogła dojść, a zginęła tylko odpowiedź
                if prosba in self.usuniecia:
                    k._oznacz_usuwane(False, ktore)
                    raise
                if usun and zna is not False:
                    # Ten komputer założył więcej kont, więc o tym jednym mówi już tylko jego sesja.
                    if not (stad and k._na_koncie()):
                        raise BladKonta(404, "nie_czeka") from None
                    if k._konto_zyje():
                        k._oznacz_usuwane(False, ktore)
                        raise BladKonta(404, "nie_czeka") from None
            if usun and stad:
                k._po_usunieciu()
            elif stad:
                k._czeka = None
        return usun
