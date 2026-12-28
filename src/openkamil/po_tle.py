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
SPRAWDZ_PRZERWANE = (
    "Samo nie ruszy. Sprawdź, co zdążyło zrobić (powloka_podglad bez id, potem z id, i folder zespołu). Uruchom je jeszcze raz "
    "tylko wtedy, gdy powtórzenie niczego nie popsuje (tylko brakującą część, jeśli się da): nie wyśle ani nie zapłaci "
    "drugi raz i nie zdubluje danych. Gdy tego nie wiesz, powiedz osobie, co zostało zrobione, i zapytaj."
)
PRZERWANE_W_TLE = (
    "Zadanie w tle „{opis}”, które uruchomiłeś w tym wątku, przerwało ponowne uruchomienie aplikacji Kamila. "
    + SPRAWDZ_PRZERWANE
    + " Osobie powiedz jednym zdaniem, że trwa to dłużej i dlaczego."
)

_trwa: set[int] = set()  # wiersze programów, które działają w tym uruchomieniu aplikacji
_blokada = threading.Lock()
_programy: dict[int, object] = {}  # wiersz -> działający program (komputer.ZadanieWTle), żeby „Zatrzymaj” go zgasił
_zatrzymane: set[int] = set()  # te po końcu programu nie wracają do wątku


def dalszy_ciag(polecenie: str, zl: Zlecenie) -> str:
    """Treść zlecenia po końcu programu: Kamil dostaje oryginalne zlecenie, a wynik czyta z plików."""
    return f"{polecenie}\n\nZadanie: {zl.tekst[:3000]}"


class PoTle:
    """`Praca.w_tle` zlecenia z wątku: wołane po końcu programu. `zapowiedz` przed startem robi osobny powrót dla
    każdego programu, a `odwolaj` zdejmuje go, gdy program nie ruszył."""

    def __init__(self, rozmowa: Rozmowa, zl: Zlecenie, wiersz: int | None = None):
        self._rozmowa, self._zl, self._wiersz = rozmowa, zl, wiersz

    @property
    def wiersz(self) -> int | None:
        return self._wiersz

    def zapowiedz(self, opis: str, przerwane: str | None = None) -> PoTle:
        """`przerwane`: polecenie po ponownym uruchomieniu, gdy praca nie gaśnie razem z tą aplikacją."""
        if not self._rozmowa.przez_kolejke():
            return self
        return PoTle(self._rozmowa, self._zl, _zapisz(self._zl, opis, przerwane))

    def odwolaj(self) -> None:
        if self._wiersz is None:
            return
        with sesja() as s:
            s.execute(
                delete(ZlecenieWKolejce).where(ZlecenieWKolejce.id == self._wiersz, ZlecenieWKolejce.stan == W_TLE)
            )
        with _blokada:
            _trwa.discard(self._wiersz)
            _programy.pop(self._wiersz, None)

    def ruszyl(self, program: object) -> None:
        if self._wiersz is None:
            return
        with _blokada:
            _programy[self._wiersz] = program
            za_pozno = self._wiersz in _zatrzymane  # „Zatrzymaj” przyszło, gdy program startował
        if za_pozno:
            zatrzymaj([self._wiersz])

    def __call__(self, polecenie: str, pliki: tuple[Path, ...], wyjscie: Path) -> None:
        with _blokada:
            zatrzymany = self._wiersz in _zatrzymane
        if zatrzymany:
            return self.odwolaj()
        from openkamil import kolejka

        k = kolejka.aktywna()
        if self._wiersz is not None and k is not None:
            with _blokada:
                program = _programy.get(self._wiersz)
            return k.koniec_programu(self._wiersz, self._rozmowa, program, polecenie, pliki, wyjscie)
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


def wiersz(program: str) -> int | None:
    """Wiersz kolejki, przez który ten program wróciłby do wątku."""
    with _blokada:
        return next((w for w, p in _programy.items() if getattr(p, "id", None) == program), None)


def zatrzymaj(wiersze: list[int]) -> None:
    """Gasi programy tych wierszy. Po zatrzymaniu przez człowieka nie ma już powrotu do wątku."""
    from openkamil import komputer

    with _blokada:
        _zatrzymane.update(wiersze)
        programy = [_programy[i] for i in wiersze if i in _programy]
    for program in programy:
        if callable(gas := getattr(program, "zatrzymaj", None)):  # praca, która toczy się poza tym komputerem
            gas()
        else:
            komputer.zatrzymaj_w_tle(program.id)


def _zapisz(zl: Zlecenie, opis: str, przerwane: str | None = None) -> int:
    from openkamil import kolejka

    przerwane = przerwane or PRZERWANE_W_TLE.format(opis=" ".join(opis.split())[:200])

    m = zl.miejsce
    powrot = Zlecenie(
        m,
        zl.zlecajacy,
        dalszy_ciag(przerwane, zl),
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
        dane = {
            **json.loads(kolejka.zapisz(powrot, m.watek)),
            "rodzic": rodzic,
            "restarty_w_tle": razy,
            "opis": " ".join(opis.split())[:200],
            "zadanie": zl.tekst[:3000],
        }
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
            _zatrzymane.discard(w.id)  # SQLite oddaje numer skasowanego wiersza: to „Zatrzymaj” było o innym programie
        return w.id


def po_restarcie(s: Session, niedokonczone: set[int]) -> None:
    """Programy w tle, które zgasły razem z aplikacją, i te, których wynik czekał na resztę. Jedno zadanie człowieka to
    jedno zlecenie: gdy jakieś zlecenie tego zadania wraca (`niedokonczone`, czeka), dostaje to do siebie; inaczej z
    wszystkich programów powstaje jedno."""
    from openkamil import kolejka
    from openkamil.rozmowa import dziennik

    with _blokada:
        trwa = set(_trwa)
    zadania: dict[tuple, list[ZlecenieWKolejce]] = {}
    for w in s.scalars(select(ZlecenieWKolejce).where(ZlecenieWKolejce.stan == W_TLE).order_by(ZlecenieWKolejce.id)):
        if w.id not in trwa:
            ciag = json.loads(w.dane).get("ciag") or str(w.id)
            zadania.setdefault((w.kanal, w.zespol, w.rozmowa, w.zlecajacy, ciag), []).append(w)
    for klucz, wiersze in zadania.items():
        dane = [json.loads(w.dane) for w in wiersze]
        przerwane = [d.get("opis") or "program w tle" for d in dane if "wynik_programu" not in d]
        gotowe = [d["wynik_programu"] for d in dane if "wynik_programu" in d]
        rodzice = {d.get("rodzic") for d in dane}
        wraca = next(
            (
                x
                for x in s.scalars(select(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id.desc()))
                if x.stan != W_TLE
                and (x.id in niedokonczone or x.stan == kolejka.CZEKA)
                and (x.id in rodzice or kolejka.ten_sam_ciag(x, klucz))
            ),
            None,
        )
        if wraca is not None:
            kolejka.dolacz_programy(wraca, gotowe, przerwane)
            for w in wiersze:
                s.delete(w)
            continue
        w, d = wiersze[0], dane[0]
        d["restarty_w_tle"] = max(x.get("restarty_w_tle", 0) for x in dane) + 1
        zl, _ = kolejka.odczytaj(w)
        czesci = [PRZERWANE_W_TLE.format(opis="”, „".join(przerwane))] if przerwane else []
        czesci += [x["polecenie"] for x in gotowe]
        d["tekst"] = "\n\n".join(czesci) + f"\n\nZadanie: {d.get('zadanie') or zl.tekst}"
        d["gotowe"] = [p for x in gotowe for p in x["pliki"]]
        if gotowe:
            d["zalaczniki"] = kolejka.zbierz_wyjscia(gotowe)
        d.pop("wynik_programu", None)
        # Rozmowa mogła pójść dalej, gdy program działał: bierzemy ją z dziennika teraz, a nie z chwili startu.
        historia = [*dziennik.historia(s, zl.miejsce), Wpis(f"popraw-{w.id}", w.zlecajacy, d["tekst"])]
        d["historia"] = [kolejka._wpis(x) for x in historia]
        w.dane = json.dumps(d, ensure_ascii=False)
        if d["restarty_w_tle"] >= kolejka.MAX_PROB:  # może to właśnie ten program kładzie aplikację
            w.stan, w.blad = kolejka.PRZERWANE, kolejka.PRZERWANE_PROBY
        else:
            w.stan = kolejka.CZEKA
        for x in wiersze[1:]:
            s.delete(x)
        log.info("zadania w tle ze zlecenia %s po restarcie: %s", d.get("rodzic"), w.stan)
