"""Wspólny zapis komunikatora podłączonego w aplikacji (Telegram, Discord): jeden plik JSON i lista osób z grup.

Dwie zasady, które muszą działać tak samo w każdym kanale:
- pełny albo zablokowany dysk nie zatrzymuje odbioru: Kamil pracuje dalej z pamięci, a aplikacja mówi, co jest nie tak;
- osoba ma dostęp do rozmowy prywatnej tak długo, jak długo jest w którejś grupie z Kamilem. Dlatego osoby trzymamy
  przy grupie: odejście z grupy albo usunięcie z niej Kamila odbiera dostęp. O odejściu komunikator często nie mówi
  (Discord wcale, Telegram w dużych grupach), więc przed pracą dla osoby pytamy go, czy ona dalej tam jest.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

from openkamil.config import ustawienia

log = logging.getLogger(__name__)
MAX_OSOB = 500  # w jednej grupie; najdawniejsze odpadają
SPRAWDZ_CO_S = 5 * 60  # tak długo wierzymy, że osoba dalej jest w grupie; potem pytamy komunikator jeszcze raz
BLAD_ZAPISU = (
    "Kamil odbiera wiadomości, ale nie może zapisać ustawień na dysku tego komputera. Sprawdź, czy jest wolne miejsce: "
    "bez zapisu po ponownym uruchomieniu może nie pamiętać połączenia ani nowych grup i osób."
)


def polaczone() -> str:
    """Pierwsza wiadomość w rozmowie z właścicielem. Mówi, gdzie Kamil naprawdę pracuje."""
    gdzie = "serwerze" if ustawienia().serwer_osoby else "komputerze"
    return f"✓ Połączone z OpenKamil na Twoim {gdzie}. Kamil pracuje na Twoim koncie AI."


class DaneKanalu:
    plik: Path
    _dane: dict
    _lock: threading.RLock
    blad: str | None = None  # ostatni problem z połączeniem, prostymi słowami
    blad_zapisu: str | None = None
    odbiera = False  # pętla odbioru pracuje; False, gdy skończyła na dobre (np. odwołany token)
    _sprawdzone: dict[tuple[str, str], float] | None = None  # (grupa, osoba) → kiedy komunikator to potwierdził

    # --- plik ------------------------------------------------------------------------------------------------
    def _wczytaj(self) -> dict:
        try:
            d = json.loads(self.plik.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict):
            return {}
        if not isinstance(d.get("osoby"), dict):
            d.pop("osoby", None)
        return d

    def _zapisz(self) -> None:
        self.plik.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.plik.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self._dane, f, ensure_ascii=False)
        os.replace(tmp, self.plik)

    def _zachowaj(self) -> None:
        """Zapis w trakcie odbioru: nieudany nie przerywa pracy, a następny udany zdejmuje komunikat."""
        with self._lock:
            try:
                self._zapisz()
                self.blad_zapisu = None
            except OSError as e:
                if self.blad_zapisu is None:
                    log.warning("%s: nie mogę zapisać danych kanału: %s", self.plik.stem, e)
                self.blad_zapisu = BLAD_ZAPISU

    # --- osoby z grup ----------------------------------------------------------------------------------------
    def osoby(self) -> list[str]:
        """Właściciel i osoby, które pisały w grupach zespołu (do nich Kamil może pisać prywatnie)."""
        with self._lock:
            wl = str(self._dane.get("wlasciciel") or "")
            grupy = (self._dane.get("osoby") or {}).values()
            return [o for o in dict.fromkeys([wl, *(o for g in grupy for o in g)]) if o]

    def _zna_osobe(self, osoba: str) -> bool:
        return bool(osoba) and osoba in self.osoby()

    def _w_grupie(self, grupa: str, osoba: str, czas: float) -> bool | None:
        """Czy komunikator widzi tę osobę w grupie. None: nie chce powiedzieć. Bez połączenia: wyjątek."""
        raise NotImplementedError

    def _nadal(self, osoba: str, grupa: str | None = None, czas: float = 10.0) -> bool:
        """Czy osoba dalej może zlecać: właściciel albo ktoś, kto wciąż jest w grupie z Kamilem (`grupa`: w tej jednej).
        Kto wyszedł, znika z listy. Gdy komunikatora nie da się zapytać, zostaje to, co wiadomo."""
        with self._lock:
            if not osoba or osoba == str(self._dane.get("wlasciciel") or ""):
                return bool(osoba)
            if self._sprawdzone is None:
                self._sprawdzone = {}
            pewne = self._sprawdzone
            grupy = [g for g, o in (self._dane.get("osoby") or {}).items() if osoba in o and grupa in (None, g)]
            if any(time.monotonic() - pewne.get((g, osoba), float("-inf")) < SPRAWDZ_CO_S for g in grupy):
                return True
        for g in grupy:  # bez blokady: to pytanie do internetu
            try:
                jest = self._w_grupie(g, osoba, czas)
            except Exception as e:  # noqa: BLE001  (przerwa w sieci nie odbiera dostępu; zapytamy przy następnej prośbie)
                log.debug("%s: nie wiadomo, czy osoba jest w grupie: %s", self.plik.stem, e)
                return True
            if jest is not False:
                with self._lock:
                    pewne[(g, osoba)] = time.monotonic()
                return True
            log.info("%s: osoba wyszła z grupy, bez dostępu z niej", self.plik.stem)
            self._zapomnij_osobe(g, osoba)
        return False

    def _dodaj_osobe(self, grupa: str, osoba: str) -> None:
        with self._lock:
            osoby = self._dane.setdefault("osoby", {}).setdefault(grupa, [])
            if osoba in osoby:
                return
            osoby.append(osoba)
            del osoby[:-MAX_OSOB]
            self._zachowaj()

    def _zapomnij_osobe(self, grupa: str, osoba: str) -> None:
        with self._lock:
            osoby = (self._dane.get("osoby") or {}).get(grupa) or []
            (self._sprawdzone or {}).pop((grupa, osoba), None)
            if osoba in osoby:
                osoby.remove(osoba)
                self._zachowaj()

    def _zapomnij_grupe(self, klucz: str, grupa: str) -> None:
        """Kamila nie ma już w tej grupie (`klucz`: „grupy” albo „serwery”): znika ona i jej osoby."""
        with self._lock:
            byla = (self._dane.get(klucz) or {}).pop(grupa, None)
            osoby = (self._dane.get("osoby") or {}).pop(grupa, None)
            if byla is not None or osoby is not None:
                self._zachowaj()
