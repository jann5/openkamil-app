"""Powrót do wątku po zadaniu w tle (`powloka_uruchom` z `w_tle`), także gdy aplikacja uruchomi się po drodze ponownie.

Kamil mówi osobie „dam znać w tym wątku”, a program działa potem do godziny. Sam program żyje tylko tyle, co aplikacja,
więc przed jego startem w kolejce staje wiersz w stanie `w_tle`. Zwykły koniec programu wznawia wątek i zdejmuje wiersz.
Gdy aplikacja uruchomi się ponownie, wiersz zostaje, a kolejka robi z niego zlecenie: Kamil wraca do wątku, sprawdza, co
zdążyło powstać, i kończy zadanie."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import delete, select

from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa.model import Wpis, Zlecenie

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

W_TLE = "w_tle"  # `stan` wiersza: program działa, więc zlecenie jeszcze nie ma czego robić
PRZERWANE_W_TLE = (
    "Zadanie w tle „{opis}”, które uruchomiłeś w tym wątku, przerwało ponowne uruchomienie aplikacji Kamila. Wyniku nie "
    "ma i sam nie wróci. Sprawdź w folderze zespołu, co zdążyło powstać, uruchom zadanie jeszcze raz (tylko brakującą "
    "część, jeśli się da) i dokończ pracę. Osobie powiedz jednym zdaniem, że trwa to dłużej i dlaczego."
)

_trwa: set[int] = set()  # wiersze programów, które działają w tym uruchomieniu aplikacji
_blokada = threading.Lock()


def dalszy_ciag(polecenie: str, zl: Zlecenie) -> str:
    """Treść zlecenia po końcu programu: Kamil dostaje oryginalne zlecenie, a wynik czyta z plików."""
    return f"{polecenie}\n\nZadanie: {zl.tekst[:3000]}"


class PoTle:
    """`Praca.w_tle` zlecenia z wątku: wołane po końcu programu. `zapowiedz` przed startem robi osobny powrót dla
    każdego programu, a `odwolaj` zdejmuje go, gdy program nie ruszył."""

    def __init__(self, rozmowa: Rozmowa, zl: Zlecenie, wiersz: int | None = None):
        self._rozmowa, self._zl, self._wiersz = rozmowa, zl, wiersz

    def zapowiedz(self, opis: str) -> PoTle:
        if not self._rozmowa.przez_kolejke():
            return self
        return PoTle(self._rozmowa, self._zl, _zapisz(self._zl, opis))

    def odwolaj(self) -> None:
        if self._wiersz is None:
            return
        with sesja() as s:
            s.execute(
                delete(ZlecenieWKolejce).where(ZlecenieWKolejce.id == self._wiersz, ZlecenieWKolejce.stan == W_TLE)
            )
        with _blokada:
            _trwa.discard(self._wiersz)

    def __call__(self, polecenie: str, pliki: tuple[Path, ...], wyjscie: Path) -> None:
        zl = self._zl
        self._rozmowa.wznow(
            zl.miejsce,
            zl.zlecajacy,
            None,
            dalszy_ciag(polecenie, zl),
            zl.prywatna,
            zalaczniki=wyjscie,
            gotowe=pliki,
            od_innej=zl.od_innej,
            tekst_programu=zl.tekst_programu,
            slowa=zl.wlasne,
            ciag=zl.ciag,
        )
        self.odwolaj()  # dopiero teraz: gdy wznowienie się nie uda, powrót zostaje na następne uruchomienie


def _zapisz(zl: Zlecenie, opis: str) -> int:
    from openkamil import kolejka

    m = zl.miejsce
    powrot = Zlecenie(
        m,
        zl.zlecajacy,
        dalszy_ciag(PRZERWANE_W_TLE.format(opis=" ".join(opis.split())[:200]), zl),
        [],
        zl.prywatna,
        zamknieta=zl.zamknieta,
        od_innej=zl.od_innej,
        tekst_programu=zl.tekst_programu,
        slowa=zl.wlasne,
        ciag=zl.ciag,
    )
    rodzic = getattr(zl.sterowanie, "id", None)
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, rodzic) if rodzic is not None else None
        razy = json.loads(w.dane).get("restarty_w_tle", 0) if w is not None else 0
        dane = {**json.loads(kolejka.zapisz(powrot, m.watek)), "rodzic": rodzic, "restarty_w_tle": razy}
        w = ZlecenieWKolejce(
            stan=W_TLE,
            zrodlo="rozmowa",
            kanal=m.kanal,
            zespol=m.zespol,
            rozmowa=m.rozmowa,
            watek=m.watek,
            wiadomosc=m.watek,
            zlecajacy=zl.zlecajacy,
            dane=json.dumps(dane, ensure_ascii=False),
            proby=0,
        )
        s.add(w)
        s.flush()
        with _blokada:
            _trwa.add(w.id)
        return w.id


def po_restarcie(s: Session, niedokonczone: set[int]) -> None:
    """Programy w tle, które zgasły razem z aplikacją: wracamy do ich wątków. `niedokonczone`: zlecenia przerwane tym
    samym restartem. Te wracają same (albo po „Dokończ”), więc ich program nie dostaje drugiego powrotu."""
    from openkamil import kolejka
    from openkamil.rozmowa import dziennik

    with _blokada:
        trwa = set(_trwa)
    for w in s.scalars(select(ZlecenieWKolejce).where(ZlecenieWKolejce.stan == W_TLE)).all():
        if w.id in trwa:
            continue
        d = json.loads(w.dane)
        if d.get("rodzic") in niedokonczone:
            s.delete(w)
            continue
        d["restarty_w_tle"] = d.get("restarty_w_tle", 0) + 1
        zl, _ = kolejka.odczytaj(w)
        # Rozmowa mogła pójść dalej, gdy program działał: bierzemy ją z dziennika teraz, a nie z chwili startu.
        historia = [*dziennik.historia(s, zl.miejsce), Wpis(f"popraw-{w.id}", w.zlecajacy, zl.tekst)]
        d["historia"] = [kolejka._wpis(x) for x in historia]
        w.dane = json.dumps(d, ensure_ascii=False)
        if d["restarty_w_tle"] >= kolejka.MAX_PROB:  # może to właśnie ten program kładzie aplikację
            w.stan, w.blad = kolejka.PRZERWANE, kolejka.PRZERWANE_PROBY
        else:
            w.stan = kolejka.CZEKA
        log.info("zadanie w tle ze zlecenia %s po restarcie: %s", d.get("rodzic"), w.stan)
