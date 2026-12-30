"""Terminal Kamila: długie polecenie nie ginie, program można podejrzeć, odpowiedzieć mu i go zatrzymać."""

import json
import re
import threading
import time
from types import SimpleNamespace

import pytest

from openkamil import komputer, komputer_miejsca, narzedzia
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.pamiec import Gdzie
from tests.system import NA_WINDOWS, dziala, po

GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
pytestmark = pytest.mark.skipif(not komputer.dostepny(), reason="na tym komputerze nie ma piaskownicy")


@pytest.fixture(autouse=True)
def baza():
    ustawienia.cache_clear()
    migruj()


@pytest.fixture
def praca():
    token, p = narzedzia.otworz(GDZIE)
    p.powroty, p.wrocil = [], threading.Event()
    p.w_tle = lambda polecenie, pliki, katalog: (p.powroty.append((polecenie, pliki)), p.wrocil.set())
    yield p
    for z in komputer.w_tle(komputer.katalog(GDZIE.zespol)):
        komputer.zatrzymaj_w_tle(z.id)
    narzedzia.zamknij(token)


def _uzyj(p, nazwa, **a) -> str:
    wynik, blad = narzedzia.wywolaj(p, nazwa, a)
    assert not blad, wynik
    return wynik if isinstance(wynik, str) else wynik[0]


def _id(tekst: str) -> str:
    return re.search(r"id (\d{8}-\d{6}-[0-9a-f]{6})", tekst).group(1)


def test_polecenie_po_czasie_dziala_dalej_i_oddaje_pliki(praca):
    polecenie = "echo start; sleep 12; echo dane > $DO_WATKU/raport.txt; echo meta"  # $DO_WATKU działa w obu powłokach
    wynik = _uzyj(praca, "powloka_uruchom", polecenie=polecenie, czas=6)
    assert "start" in wynik and "nie został przerwany" in wynik and not praca.pliki
    wynik = _uzyj(praca, "powloka_podglad", id=_id(wynik), czekaj_s=30)
    nowe = wynik.split("Wyjście")[1]
    assert "meta" in nowe and "start" not in nowe  # tylko to, czego jeszcze nie czytał
    assert [x.name for x in praca.pliki] == ["raport.txt"] and not praca.programy_w_tle
    assert not praca.powroty


@pytest.fixture
def wolny_rozruch(monkeypatch):
    """Komputer, na którym piaskownica i powłoka wstają długo (Windows po włączeniu), zanim zacznie się polecenie."""
    prawdziwe = komputer._Przebieg.wykonaj

    def ustaw(sekundy: float) -> None:
        def wykonaj(self, przygotuj):
            self.zatrzymaj.wait(sekundy)
            self.wstal = True
            return prawdziwe(self, przygotuj)

        monkeypatch.setattr(komputer._Przebieg, "wykonaj", wykonaj)
        monkeypatch.setattr(
            komputer._Przebieg, "ruszylo", lambda self: getattr(self, "wstal", False) and self.wyjscie.razem > 0
        )

    return ustaw


def test_wolny_rozruch_nie_zjada_czasu_na_polecenie(praca, wolny_rozruch):
    wolny_rozruch(4)
    wynik = _uzyj(praca, "powloka_uruchom", polecenie="echo start; sleep 20; echo meta", czas=2)
    # Pierwsze słowa widać w trakcie: polecenie trwa jeszcze kilkanaście sekund.
    assert "start" in wynik and "meta" not in wynik and "nie został przerwany" in wynik


def test_polecenie_ktore_jeszcze_nie_ruszylo_nie_udaje_pustego_wyniku(praca, wolny_rozruch, monkeypatch, caplog):
    monkeypatch.setattr(komputer, "NA_ROZRUCH_S", 1)
    wolny_rozruch(6)
    wynik = _uzyj(praca, "powloka_uruchom", polecenie="echo start", czas=1)
    assert "nie został przerwany" in wynik and "dopiero uruchamia to polecenie" in wynik and "(puste)" not in wynik
    assert "piaskownica jeszcze się szykuje" in caplog.text
    assert "start" in _uzyj(praca, "powloka_podglad", id=_id(wynik), czekaj_s=60)  # i nic nie zginęło


def test_kiedy_polecenie_ruszylo(tmp_path, monkeypatch):
    p = komputer._Przebieg(tmp_path, tmp_path, 5, powloka=True, siec=False)
    monkeypatch.setattr(komputer.komputer_windows, "WINDOWS", False)
    assert p.ruszylo()  # Mac i Linux: czekanie liczy się tak jak zawsze
    monkeypatch.setattr(komputer.komputer_windows, "WINDOWS", True)
    assert not p.ruszylo()
    p.proc, p.tmp = SimpleNamespace(), tmp_path
    assert not p.ruszylo()  # PowerShell działa, ale dopiero się szykuje
    (tmp_path / "env_przed").write_text("")
    assert p.ruszylo()
    # Ten sam plik zapisuje nasz start PowerShella, ostatnią rzecz przed poleceniem.
    slad, polecenie = "_kamil_stan 'env_przed'", "try { . ([ScriptBlock]::Create($polecenie"
    assert f"{slad}\n{polecenie}" in komputer.komputer_windows._START_PS


@pytest.mark.skipif(NA_WINDOWS, reason="na Windowsie Kamil nie ma terminala z odpisywaniem (pole `terminal` schowane)")
def test_program_pyta_a_kamil_odpowiada(praca):
    od = time.monotonic()
    wynik = _uzyj(praca, "powloka_uruchom", polecenie="read -p 'Imie? ' x; echo \"czesc $x\"", terminal=True, czas=60)
    assert "Imie?" in wynik and time.monotonic() - od < 40  # nie czekał pełnej minuty na program, który pyta
    id_ = _id(wynik)
    _uzyj(praca, "powloka_napisz", id=id_, tekst="Ola")
    lista = _uzyj(praca, "powloka_podglad", id=id_, czekaj_s=20)
    assert "czesc Ola" in lista or "czesc Ola" in _uzyj(praca, "powloka_podglad", id=id_, szukaj="czesc")


def test_folder_i_zmienne_zostaja(praca):
    ustaw = po("mkdir projekt; cd projekt; export KOLOR=zielony", "mkdir projekt; cd projekt; $env:KOLOR = 'zielony'")
    _uzyj(praca, "powloka_uruchom", polecenie=ustaw)
    czytaj = po("echo $KOLOR; pwd; false", "echo $env:KOLOR; pwd; cmd /c exit 1")
    wynik = _uzyj(praca, "powloka_uruchom", polecenie=czytaj)
    assert "zielony" in wynik and "[folder: projekt" in wynik
    assert "zielony" in _uzyj(praca, "kod_uruchom", kod="import os; print(os.environ['KOLOR'])")


def test_zatrzymaj_konczy_tez_programy_potomne(praca):
    polecenie = po(
        "sleep 60 & echo potomny=$!; wait",
        "$p = Start-Process cmd -ArgumentList '/c', 'ping -n 60 127.0.0.1' -NoNewWindow -PassThru; "
        "echo potomny=$($p.Id); sleep 60",
    )
    wynik = _uzyj(praca, "powloka_uruchom", polecenie=polecenie, czas=6)
    pid = int(re.search(r"potomny=(\d+)", wynik).group(1))
    assert "Przerwano" not in _uzyj(praca, "powloka_zatrzymaj", id=_id(wynik))
    for _ in range(50):
        if not dziala(pid):
            break
        time.sleep(0.1)
    else:
        raise AssertionError("program potomny dalej działa")


def test_po_koncu_zlecenia_wynik_wraca_do_watku(praca):
    _uzyj(praca, "powloka_uruchom", polecenie="sleep 8; echo x > $DO_WATKU/a.txt", czas=1)
    token = next(t for t, p in narzedzia._sesje.items() if p is praca)
    narzedzia.zamknij(token)
    assert praca.wrocil.wait(30)
    assert [x.name for x in praca.powroty[0][1]] == ["a.txt"]


def test_kolejka_i_cudza_rozmowa(praca, monkeypatch):
    monkeypatch.setattr(komputer_miejsca, "pojemnosc", lambda: 1)
    _uzyj(praca, "powloka_uruchom", polecenie="sleep 8", w_tle=True, opis="pierwszy")
    drugi = _uzyj(praca, "powloka_uruchom", polecenie="echo drugi", w_tle=True, opis="drugi")
    assert "w kolejce" in drugi
    obcy = narzedzia.Praca(Gdzie("wlasciciel", "slack:T1", autor="UOBCY"))
    assert "drugi" not in _uzyj(obcy, "powloka_podglad")
    assert "Nie ma programu" in _uzyj(obcy, "powloka_podglad", id=_id(drugi))
    assert praca.wrocil.wait(30)
    for _ in range(100):
        if len(praca.powroty) == 2:
            break
        time.sleep(0.1)
    assert len(praca.powroty) == 2  # drugi sam ruszył po pierwszym


def test_program_przerwany_restartem_jest_na_liscie(praca):
    folder = narzedzia._folder(praca)
    k = ustawienia().katalog_danych / komputer.PROGRAMY / "20260101-000000-abcdef"
    k.mkdir(parents=True)
    d = {"opis": "import danych", "praca": str(folder.resolve()), "rozmowa": narzedzia._rozmowa_programow(praca)}
    (k / "stan.json").write_text(json.dumps(d), encoding="utf-8")
    (k / "wyjscie.txt").write_text("500 z 2000\n", encoding="utf-8")
    assert "przerwany" in _uzyj(praca, "powloka_podglad")
    wynik = _uzyj(praca, "powloka_podglad", id=k.name)
    assert "500 z 2000" in wynik and "powtórzenie" in wynik


def test_lista_w_oknie_i_zatrzymaj(praca):
    from openkamil import zlecenia_api

    praca.zadanie = "Przerób 500 zdjęć z folderu"
    wynik = _uzyj(praca, "powloka_uruchom", polecenie="sleep 60", czas=1, opis="przerabianie zdjęć")
    [program] = zlecenia_api.programy()
    assert program.opis == "przerabianie zdjęć" and program.prosba == praca.zadanie and not program.czeka
    assert zlecenia_api.zatrzymaj_program(program.id).ok
    podglad = _uzyj(praca, "powloka_podglad", id=_id(wynik), czekaj_s=20)
    assert "Człowiek zatrzymał" in podglad and not zlecenia_api.programy()
    assert not zlecenia_api.zatrzymaj_program(program.id).ok


def _w_watku(p, **a) -> tuple[threading.Thread, list]:
    wynik: list[str] = []
    watek = threading.Thread(target=lambda: wynik.append(_uzyj(p, "powloka_uruchom", **a)))
    watek.start()
    return watek, wynik


def _czekaj_na_id(p) -> str:
    koniec = time.monotonic() + 15
    while "(id " not in (lista := _uzyj(p, "powloka_podglad")) or "działa" not in lista:
        assert time.monotonic() < koniec, lista
        time.sleep(0.1)
    return _id(lista)


def test_dlugi_krok_widac_od_poczatku_a_powtorka_nie_uruchamia_drugiej_kopii(praca, monkeypatch):
    """Po zerwanym połączeniu pierwszy krok dalej liczy. Ma być widoczny, nie może blokować zajrzenia do folderu
    i nie może ruszyć drugi raz."""
    monkeypatch.setattr(narzedzia, "PONOWIENIE_PO_S", 1)
    polecenie = "echo raz >> ile.txt; echo start; sleep 20; echo koniec"
    pierwszy, a = _w_watku(praca, polecenie=polecenie)
    id_ = _czekaj_na_id(praca)
    assert "start" in _uzyj(praca, "powloka_podglad", id=id_, czekaj_na="start", czekaj_s=10)
    od = time.monotonic()
    assert "ile.txt" in _uzyj(praca, "powloka_uruchom", polecenie="ls")
    assert time.monotonic() - od < 8 and pierwszy.is_alive()  # zajrzenie nie czekało na długie polecenie
    time.sleep(1)
    assert "już działa" in _uzyj(praca, "powloka_uruchom", polecenie=polecenie, opis="inaczej opisane")
    drugi, b = _w_watku(praca, polecenie=polecenie)  # to samo wywołanie: dostaje wynik pierwszego
    pierwszy.join(30)
    drugi.join(30)
    assert a == b and "koniec" in a[0]
    assert "raz\nraz" not in _uzyj(praca, "powloka_uruchom", polecenie="cat ile.txt")
    assert "nie ma żadnych programów" in _uzyj(praca, "powloka_podglad")
    assert not komputer.w_tle(komputer.katalog(GDZIE.zespol), z_przodu=True)


def test_powtorka_po_przejsciu_w_tlo(praca):
    wynik = _uzyj(praca, "powloka_uruchom", polecenie="sleep 30", czas=1)
    assert "już działa" in _uzyj(praca, "powloka_uruchom", polecenie="sleep 30", czas=2)
    assert "Zatrzymane" in _uzyj(praca, "powloka_zatrzymaj", id=_id(wynik))
    assert "już działa" not in _uzyj(praca, "powloka_uruchom", polecenie="sleep 30", czas=1)


def test_dwa_takie_same_naraz_to_nie_powtorka_i_mozna_zatrzymac_przed_tlem(praca):
    pierwszy, a = _w_watku(praca, polecenie="echo x; sleep 40")
    id_ = _czekaj_na_id(praca)
    assert "Zatrzymane" in _uzyj(praca, "powloka_zatrzymaj", id=id_)
    pierwszy.join(15)
    assert a and not pierwszy.is_alive()
    watki = [_w_watku(praca, polecenie="echo dwa") for _ in range(2)]
    for watek, wynik in watki:
        watek.join(20)
        assert "dwa" in wynik[0] and "już działa" not in wynik[0]


@pytest.mark.parametrize("od_razu_w_tle", [False, True])
def test_zatrzymany_slowami_oddaje_to_co_zdazyl(praca, od_razu_w_tle):
    def zatrzymaj_w_watku():  # jak kolejka: programy z zapisanym powrotem zatrzymuje ona
        return [
            "program"
            for z in komputer.w_tle(komputer.katalog(GDZIE.zespol))
            if od_razu_w_tle and komputer.zatrzymaj_w_tle(z.id)
        ]

    polecenie = "echo a,b > $DO_WATKU/tabela.csv; echo gotowe; sleep 60"
    _uzyj(praca, "powloka_uruchom", polecenie=polecenie, **({"w_tle": True} if od_razu_w_tle else {"czas": 8}))
    if od_razu_w_tle:
        time.sleep(8)
    praca.bramka = SimpleNamespace(zatrzymaj_w_watku=zatrzymaj_w_watku, czy_zatrzymane=False, obudz=lambda: False)
    wynik = narzedzia._prace_zatrzymaj(praca, {})  # samo narzędzie jest tylko w rozmowie z komunikatora
    praca.bramka = None
    assert "„tabela.csv”" in wynik, wynik
    assert "tabela.csv" in _uzyj(praca, "plik_wyslij", plik="tabela.csv")
