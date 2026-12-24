"""Limity komputera i ekranu Kamila zostają, ale każdy komunikat mówi, co zrobić dalej (raport kagańców 32, 33, 37)."""

import threading
import time
from pathlib import Path

import pytest

from openkamil import komputer, narzedzia
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.pamiec import Gdzie

GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")


def _zadanie(id_: str, praca: Path, opis: str) -> komputer.ZadanieWTle:
    przebieg = type("P", (), {"zatrzymaj": threading.Event()})()
    return komputer.ZadanieWTle(id_, opis, praca.resolve(), przebieg, start=time.monotonic() - 125)


def test_pelne_tlo_wymienia_zadania_i_jak_zrobic_miejsce(tmp_path, monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    trwa = {"a1": _zadanie("a1", tmp_path, "pobieranie"), "b2": _zadanie("b2", tmp_path, "przeliczenie")}
    monkeypatch.setattr(komputer, "_w_tle", trwa)
    with pytest.raises(RuntimeError) as e:
        komputer.uruchom_w_tle("true", tmp_path, lambda _z: None)
    tekst = str(e.value)
    assert "„pobieranie” (id a1, od 2 min)" in tekst and "powloka_zatrzymaj" in tekst and "bez w_tle" in tekst


def test_zatrzymanie_tylko_w_swoim_folderze(tmp_path, monkeypatch):
    moje, cudze = tmp_path / "moje", tmp_path / "cudze"
    moje.mkdir(), cudze.mkdir()
    z = _zadanie("a1", moje, "pobieranie")
    monkeypatch.setattr(komputer, "_w_tle", {"a1": z})
    assert not komputer.zatrzymaj_w_tle("a1", cudze) and not z.przebieg.zatrzymaj.is_set()
    assert komputer.zatrzymaj_w_tle("a1", moje) and z.przebieg.zatrzymaj.is_set()


def test_narzedzie_zatrzymaj_bez_id_pokazuje_liste(monkeypatch):
    praca = narzedzia.Praca(GDZIE)
    folder = komputer.katalog(GDZIE.zespol)
    monkeypatch.setattr(komputer, "_w_tle", {"a1": _zadanie("a1", folder, "pobieranie")})
    assert "„pobieranie” (id a1)" in narzedzia._powloka_zatrzymaj(praca, {})
    assert "Nie ma trwającego zadania" in narzedzia._powloka_zatrzymaj(praca, {"id": "zz"})
    assert narzedzia._powloka_zatrzymaj(praca, {"id": "a1"}).startswith("Zatrzymane")


def test_za_duzy_plik_mowi_jak_zapisac():
    tekst = komputer.opis_wyniku(komputer.Wynik(153, "", 1.0))
    assert "200 MB" in tekst and "częściach" in tekst and "gzip" in tekst
    assert "kod 1" in komputer.opis_wyniku(komputer.Wynik(1, "", 1.0))


def test_w_tle_bez_watku_mowi_jak_dalej(monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    token, praca = narzedzia.otworz(GDZIE)
    try:
        wynik, blad = narzedzia.wywolaj(praca, "powloka_uruchom", {"polecenie": "true", "w_tle": True})
    finally:
        narzedzia.zamknij(token)
    assert blad and "bez w_tle" in wynik and "podziel" in wynik


class _Mac:
    def __init__(self, n: int):
        self.n, self.maks = n, None

    def pid_aplikacji(self, _nazwa):
        return 1

    def drzewo(self, pid=None, maks=400):  # noqa: ARG002
        self.maks = maks
        pokazane = min(self.n, maks)
        naglowek = f"Aplikacja: Excel; okno: „Raport”; elementów: {pokazane}"
        if self.n > maks:
            naglowek += f" (ucięte po {maks}; okno ma więcej)"
        return naglowek + "\n" + "\n".join(f"[{i}] Button „B{i}”" for i in range(1, pokazane + 1)), []


def test_uciete_drzewo_mowi_jak_zawezic(monkeypatch):
    mac = _Mac(900)
    monkeypatch.setattr(ne, "_mac", lambda: mac)
    monkeypatch.setattr(ne, "_zgoda", lambda _z: True)  # zgoda macOS Dostępność: na CI jej nie ma
    tekst = ne._drzewo(narzedzia.Praca(GDZIE), {})
    assert "ucięte po 400" in tekst and "szukaj" in tekst and "pagedown" in tekst and "ekran_zrzut" in tekst
    tekst = ne._drzewo(narzedzia.Praca(GDZIE), {"szukaj": "B850"})
    assert mac.maks == ne.MAX_WEZLOW_SZUKAJ and "B850" in tekst and "ucięte" not in tekst
    mac = _Mac(10)
    monkeypatch.setattr(ne, "_mac", lambda: mac)
    assert "Dalej:" not in ne._drzewo(narzedzia.Praca(GDZIE), {})
