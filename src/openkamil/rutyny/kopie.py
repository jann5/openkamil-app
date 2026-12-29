"""Kopia stałego zadania i „Cofnij” po jego usunięciu. Oba odtwarzają zapisane zadanie bez zgód na wysyłanie."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import select

from openkamil import cofanie, rutyny, zgoda_zadania
from openkamil.db import sesja
from openkamil.db.modele import Meta, Rutyna
from openkamil.rutyny import czekanie, pliki_zadania, przebieg, warunki

RODZAJ = "zadanie"
# Zawsze razem ze słowami osoby: tu jest zapisane, gdzie te słowa nie są już zgodą.
_SLOWA = "rutyna_slowa:{}"
_OGRANICZENIA = ("rutyna_zrodla:{}", rutyny._BEZ_SLOW)  # noqa: SLF001
_META = (_SLOWA, *_OGRANICZENIA, rutyny._PRZERWA, zgoda_zadania.MIEJSCA, zgoda_zadania.TRESC)  # noqa: SLF001


def _miejsca(id_: int) -> dict[str, Path]:
    return {
        "zalaczniki": pliki_zadania._katalog(id_),  # noqa: SLF001
        "zrodla.json": pliki_zadania._katalog_zrodel(id_),  # noqa: SLF001
        "przebieg.json": przebieg._plik(id_),  # noqa: SLF001
        "wersje": warunki._katalog() / str(int(id_)),  # noqa: SLF001
    }


def _poloz(skad: Path, id_: int, nazwy: tuple[str, ...] | None = None) -> None:
    for nazwa, cel in _miejsca(id_).items():
        if nazwy is not None and nazwa not in nazwy:
            continue
        p = skad / nazwa
        cel.parent.mkdir(parents=True, exist_ok=True)
        if p.is_dir():
            shutil.rmtree(cel, ignore_errors=True)
            shutil.copytree(p, cel)
        elif p.is_file():
            shutil.copyfile(p, cel)


def _meta(s, id_: int, klucze: tuple[str, ...]) -> dict[str, str]:  # noqa: ANN001
    return {k: m.wartosc for k in klucze if (m := s.get(Meta, k.format(id_))) is not None}


def _wstaw(s, pola: dict[str, Any], meta: dict[str, str]) -> int:  # noqa: ANN001
    r = Rutyna(**pola)
    s.add(r)
    s.flush()
    for k in _META:  # baza może dać numer usuniętego zadania: jego zapisy nie przechodzą na nowe
        if (stary := s.get(Meta, k.format(r.id))) is not None:
            s.delete(stary)
    s.flush()
    s.add_all(Meta(klucz=k.format(r.id), wartosc=w) for k, w in meta.items())
    return r.id


def odloz(id_: int, *, wazne_s: int = cofanie.WAZNE_S) -> str | None:
    """Migawka przed „Usuń”. Zadania, które prowadzi program, jej nie mają: ich zgoda obejmuje konkretne osoby i treść,
    więc po usunięciu wracają tylko nową kartą."""
    with sesja() as s:
        r = s.get(Rutyna, id_)
        if r is None or rutyny._program(warunki.z_tekstu(r.warunek)):  # noqa: SLF001
            return None
        dane = {"wiersz": cofanie.wiersz(r), "meta": _meta(s, id_, _META)}
    return cofanie.odloz(RODZAJ, dane, _miejsca(id_), wazne_s=wazne_s)


def usuniete(kto: str | None) -> list[tuple[str, dict[str, Any], float]]:
    """(znak, pola zadania, kiedy usunięte) zadań tej osoby, od ostatnio usuniętego; None: wszystkich."""
    wszystkie = [(znak, dane["wiersz"], kiedy) for znak, dane, kiedy in cofanie.lista(RODZAJ)]
    return [x for x in wszystkie if kto is None or f"{x[1]['kanal']}:{x[1]['zespol']}:{x[1]['wlasciciel']}" == kto]


def przywroc(znak: str) -> tuple[int, bool] | None:
    """(numer zadania, czy miało zgodę, o którą Kamil zapyta od nowa). None: za późno na „Cofnij”."""
    if (m := cofanie.wez(RODZAJ, znak)) is None:
        return None
    dane, folder = m
    pola = dane["wiersz"]
    miala_zgode = pola.pop("zgoda_id", None) is not None
    with sesja() as s:
        if s.get(Rutyna, pola["id"]) is not None:
            pola.pop("id")
        id_ = _wstaw(s, pola, dane["meta"])
    _poloz(folder, id_)
    cofanie.zapomnij(znak)
    return id_, miala_zgode


def da_sie_skopiowac(r: Rutyna) -> bool:
    """Bez zadań prowadzonych przez program, czekania na jedną odpowiedź, sygnału z innego programu (adres jest jeden)
    i zadań zrobionych."""
    warunek = warunki.z_tekstu(r.warunek)
    return not (
        rutyny._program(warunek)  # noqa: SLF001
        or (warunek or {}).get("rodzaj") == "sygnal"
        or czekanie.z_rutyny(r) is not None
        or rutyny.zrobiona(r)
        or rutyny.skonczone(r)
    )


def kopia(id_: int, wzor_nazwy: str) -> int | None:
    """Takie samo zadanie, wstrzymane: dwa włączone robiłyby to samo dwa razy. Bez zapisanych słów osoby, bo dotyczyły
    tamtego zadania, więc o wysyłanie Kamil pyta od nowa. None: tego zadania nie da się skopiować."""
    with sesja() as s:
        r = s.get(Rutyna, id_)
        if r is None or not da_sie_skopiowac(r):
            return None
        pola = cofanie.wiersz(r)
        for k in ("id", "zgoda_id", "ostatnio", "wynik", "utworzono"):
            pola.pop(k)
        zajete = set(s.scalars(select(Rutyna.nazwa)))
        nazwa, nr = wzor_nazwy.format(r.nazwa)[: rutyny.MAX_NAZWA], 2
        while nazwa in zajete:
            nazwa = f"{wzor_nazwy.format(r.nazwa)[: rutyny.MAX_NAZWA - 5]} {nr}"
            nr += 1
        pola |= {"nazwa": nazwa, "aktywna": False, "bledy": 0, "alarm": False}
        nowe = _wstaw(s, pola, {_SLOWA: "", **_meta(s, id_, _OGRANICZENIA)})
    pliki_zadania.usun(nowe)
    przebieg.usun(nowe)
    with pliki_zadania._blokada:  # noqa: SLF001
        zrodla = pliki_zadania._zrodla(id_)  # noqa: SLF001
        if pliki := pliki_zadania._pliki(id_):  # noqa: SLF001
            pliki_zadania.zachowaj(nowe, pliki, {p: frozenset(zrodla.get(p.name, ())) for p in pliki})
    return nowe


def kopiowalne(id_: int) -> bool:
    with sesja() as s:
        r = s.get(Rutyna, id_)
        return r is not None and da_sie_skopiowac(r)
