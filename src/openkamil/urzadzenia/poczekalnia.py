"""Osobny pokój w przekaźniku dla urządzeń, które dopiero proszą o dostęp.

Obcy poznaje tylko ten pokój. Głównego pokoju, w którym działają połączone telefony, ani numerów innych urządzeń tu nie
ma, a próby obcych liczą się osobno, więc nie zabierają połączeń właścicielowi."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable

from openkamil.czuwanie import Czuwanie, czekaj, przerwa_po

log = logging.getLogger(__name__)

MAX_WIADOMOSC = 8000  # prośba ma kilkaset znaków


class Poczekalnia:
    def __init__(
        self,
        nazwa: str,
        przekaznik: str,
        pokoj: dict,
        odbierz: Callable[[str, str], None],
        potrzebna: Callable[[], bool],
        polacz_ws=None,
    ):
        self.nazwa, self._pokoj, self._odbierz, self._potrzebna = nazwa, pokoj, odbierz, potrzebna
        self._adres = f"{przekaznik.rstrip('/')}/{pokoj['pokoj']}?rola=komputer&token={pokoj['token']}&poczekalnia=1"
        self._polacz_ws = polacz_ws
        self._ws = None
        self._watek: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if not self._potrzebna() or (self._watek and self._watek.is_alive()):
                return
            self._stop.clear()
            self._watek = threading.Thread(target=self._petla, daemon=True, name=f"poczekalnia-{self.nazwa}")
            self._watek.start()

    def zamknij(self) -> None:
        self._stop.set()
        if (ws := self._ws) is not None:
            try:
                ws.close()
            except Exception:  # noqa: BLE001  (i tak zamykamy)
                log.debug("poczekalnia: zamknięcie połączenia", exc_info=True)

    def wyslij(self, urz: str, dane: str) -> None:
        """Tylko do połączonego teraz urządzenia: samo pyta o stan, gdy wróci, więc przekaźnik nic nie przechowuje."""
        if (ws := self._ws) is None:
            return
        try:
            ws.send(json.dumps({"do": urz, "dane": dane, "tylko_teraz": True}))
        except Exception:  # noqa: BLE001  (połączenie padło; urządzenie zapyta jeszcze raz)
            log.info("poczekalnia: nie wysłano odpowiedzi")

    def _petla(self) -> None:
        if (connect := self._polacz_ws) is None:
            from websockets.sync.client import connect
        przerwa = 1.0
        while not self._stop.is_set() and self._potrzebna():
            try:
                with connect(self._adres, open_timeout=15, ping_interval=None, max_size=64 * 1024) as ws:
                    self._ws, przerwa = ws, 1.0
                    if self._stop.is_set():  # zamknięta w trakcie łączenia, `zamknij` nie miało czego zamknąć
                        return
                    with Czuwanie(ws, f"poczekalnia-{self.nazwa}") as czuwanie:
                        for w in ws:
                            if not self._potrzebna():
                                break
                            with czuwanie.praca():
                                self._wiadomosc(w)
            except Exception as e:  # noqa: BLE001  (sieć, uśpienie, przekaźnik niedostępny: próbujemy dalej)
                log.info("poczekalnia: brak połączenia z przekaźnikiem (%s)", type(e).__name__)
            finally:
                self._ws = None
            if not self._potrzebna() or czekaj(self._stop, przerwa):
                return
            przerwa = przerwa_po(przerwa)

    def _wiadomosc(self, w: object) -> None:
        try:
            m = json.loads(w) if isinstance(w, str) and w != "pong" else None
        except ValueError:
            return
        if self._stop.is_set() or not isinstance(m, dict) or m.get("typ") != "wiadomosc":
            return
        urz, dane = m.get("od"), m.get("dane")
        if isinstance(urz, str) and isinstance(dane, str) and len(dane) <= MAX_WIADOMOSC:
            try:
                self._odbierz(urz, dane)
            except Exception:  # noqa: BLE001  (jedna zła wiadomość nie zrywa połączenia innym)
                log.exception("poczekalnia: wiadomość")
