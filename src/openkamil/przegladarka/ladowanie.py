"""Która karta jest w drodze na nową stronę: serwer jeszcze nie odpowiedział i na karcie dalej jest stara albo pusta strona.

Taka stara strona sama mówi, że jest wczytana, więc bez tego Kamil czytałby ją zamiast tej, o którą prosił. Droga kończy
się nową stroną (także stroną z błędem sieci) albo zatrzymaniem: plik do pobrania, odpowiedź bez strony, przerwanie."""

from __future__ import annotations

_TA_SAMA_STRONA = ("sameDocument", "historySameDocument")


class Ladowanie:
    def __init__(self) -> None:
        self._w_drodze: dict[str, bool] = {}
        self._glowna: dict[str, str] = {}  # karta -> jej główna ramka; zwykle ma ten sam numer co karta

    def w_drodze(self, karta: str) -> bool | None:
        """None: od połączenia z kartą nic o tym nie przyszło."""
        return self._w_drodze.get(karta)

    def zapomnij(self, karta: str) -> None:
        self._w_drodze.pop(karta, None)
        self._glowna.pop(karta, None)

    def zdarzenie(self, karta: str, m: dict) -> None:
        """Zdarzenie DevTools z tej karty. Ramki w środku strony (reklamy) nas nie zatrzymują."""
        d, co = m.get("params") or {}, m.get("method")
        if co == "Page.frameNavigated":
            ramka = d.get("frame") or {}
            if not ramka.get("parentId"):
                self._glowna[karta] = str(ramka.get("id") or karta)
                self._w_drodze[karta] = False
        elif d.get("frameId") not in (karta, self._glowna.get(karta)):
            return
        elif co == "Page.frameStartedNavigating":
            if d.get("navigationType") not in _TA_SAMA_STRONA:
                self._w_drodze[karta] = True
        elif co == "Page.frameStartedLoading":  # starsze przeglądarki mówią tylko to
            self._w_drodze[karta] = True
        elif co in ("Page.frameStoppedLoading", "Page.navigatedWithinDocument"):
            self._w_drodze[karta] = False
