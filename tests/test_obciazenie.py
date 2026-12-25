"""Próba obciążenia kolejki: 10 zleceń naraz, proces zabity w trakcie, wyczerpany limit konta AI."""

import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

import openkamil
from openkamil import kolejka as kol
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Zlecenie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany


@pytest.fixture
def kolejka():
    migruj()
    k = kol.KolejkaZlecen(naraz=3)
    kol._ustaw(k)
    k.start()
    yield k
    k.zatrzymaj()
    kol._ustaw(None)


def test_dziesiec_zlecen_naraz_kazde_z_jedna_odpowiedzia(kolejka):
    """Ania zleca sześć rzeczy, cztery inne osoby po jednej: naraz trzy, nikt nie czeka na całą kolejkę Ani.

    O kolejności decyduje kolejka, nie szybkość komputera: kończy się tylko pierwsza praca Ani, następne trwają,
    dopóki nie ruszą prace wszystkich innych osób."""
    lock = threading.Lock()
    w_toku, najwiecej, kolejnosc = 0, 0, []
    wszystkie = threading.Event()  # praca czeka, aż przyjdą wszystkie zlecenia, także na zajętym komputerze
    inni_ruszyli = threading.Event()

    def wykonawca(z: Zlecenie) -> str:
        nonlocal w_toku, najwiecej
        with lock:
            w_toku += 1
            najwiecej = max(najwiecej, w_toku)
            kolejnosc.append(z.zlecajacy)
            if set(kolejnosc) == set(osoby):
                inni_ruszyli.set()
            nastepna_ani = z.zlecajacy == "U_ANIA" and kolejnosc.count("U_ANIA") > 1
        wszystkie.wait(30)
        if nastepna_ani:
            inni_ruszyli.wait(30)
        time.sleep(0.1)
        with lock:
            w_toku -= 1
        return f"Gotowe: {z.tekst}"

    osoby = ["U_ANIA"] * 6 + ["U_B", "U_C", "U_D", "U_E"]
    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    for i, osoba in enumerate(osoby):
        r.przyjmij(dm(f"1.{i}", osoba, f"zlecenie {i}", rozmowa=f"D_{osoba}"))
    wszystkie.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"] * 10, czas=90)
    assert najwiecej == 3
    for i in range(10):
        assert [t for t in kanal.teksty(f"1.{i}") if t.startswith("Gotowe")] == [f"Gotowe: zlecenie {i}"]
    assert kolejnosc[-3:] == ["U_ANIA"] * 3  # reszta kolejki Ani dopiero po pracach wszystkich innych osób


def test_limit_konta_przy_dziesieciu_czeka_i_konczy_sam(kolejka, monkeypatch):
    monkeypatch.setattr(kol, "ZAPAS_LIMIT_S", 0)
    odnowa = time.time() + 2
    lock = threading.Lock()
    proby: dict[str, int] = {}

    def wykonawca(z: Zlecenie) -> str:
        with lock:
            proby[z.tekst] = proby.get(z.tekst, 0) + 1
        if time.time() < odnowa:  # konto wyczerpane: tak zgłasza to wykonawca, zanim praca ruszy
            z.sterowanie.odloz(odnowa)
            return ""
        return f"Gotowe: {z.tekst}"

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    for i in range(10):
        r.przyjmij(dm(f"2.{i}", f"U_{i}", f"zlecenie {i}", rozmowa=f"D{i}"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"] * 10, czas=30)
    for i in range(10):
        teksty = kanal.teksty(f"2.{i}")
        assert sum("limit planu" in t for t in teksty) == 1, teksty
        assert [t for t in teksty if t.startswith("Gotowe")] == [f"Gotowe: zlecenie {i}"]
        assert proby[f"zlecenie {i}"] == 2  # bez kręcenia się w kółko przed odnowieniem
    with sesja() as s:
        assert {w.proby for w in s.query(ZlecenieWKolejce).all()} == {1}  # limit nie zużywa prób po restarcie


def test_odlozone_przez_limit_po_restarcie_dalej_czeka_na_zrobienie(kolejka):
    """Uwaga wysłana przed odłożeniem to nie wynik: znacznik odpowiedzi nie może zamknąć niezrobionego zlecenia."""

    def wykonawca(z: Zlecenie) -> str:
        z.sterowanie.odpowiedziano()
        z.sterowanie.odloz(time.time() + 600)
        return ""

    r = Rozmowa(Kanal(), wykonawca)
    r.przyjmij(dm("4.0", "U_ANIA", "raport", rozmowa="D_ANIA"))

    def dane() -> dict:
        with sesja() as s:
            return json.loads(s.query(ZlecenieWKolejce).one().dane)

    czekaj_az(lambda: dane().get("czekania") == 1 and list(stany().values()) == ["czeka"])
    assert "odpowiedziane" not in dane()


# Prawdziwy osobny proces, który zabijamy bez ostrzeżenia. W pierwszym przebiegu zlecenie 1 zawisa już po wysłaniu
# odpowiedzi, a zlecenia od 4 wzwyż w trakcie pracy.
SERWER = textwrap.dedent(
    """
    import json, sys, threading, time
    from openkamil import kolejka as kol
    from openkamil.db import sesja
    from openkamil.db.modele import ZlecenieWKolejce
    from openkamil.rozmowa import Rozmowa
    from openkamil.rozmowa.model import Rodzaj, Zdarzenie

    plik, etap = sys.argv[1], sys.argv[2]
    wpis = threading.Lock()  # na Windowsie dwa dopiski w tej samej chwili trafiłyby w to samo miejsce pliku

    class Kanal:
        nazwa = "slack"
        def odpisz(self, m, tekst, wzmianka, przycisk=None):
            with wpis, open(plik, "a", encoding="utf-8") as f:
                f.write(json.dumps([m.watek, tekst]) + "\\n")
            return str(time.time_ns())
        def napisz(self, rozmowa, tekst):
            return None
        def znak_pracy(self, m, wiadomosc, wlacz):
            return None

    def wykonawca(z):
        if etap == "pierwszy" and int(z.tekst.split()[1]) >= 4:
            time.sleep(120)
        time.sleep(0.05)
        return "Gotowe: " + z.tekst

    if etap == "pierwszy":
        Rozmowa._karty = lambda self, zl, o: time.sleep(120) if zl.tekst == "zlecenie 1" else None

    r = Rozmowa(Kanal(), wykonawca)
    k = kol.KolejkaZlecen(naraz=3)
    kol._ustaw(k)
    k.zarejestruj(r)
    k.start()
    if etap == "pierwszy":
        for i in range(10):
            r.przyjmij(Zdarzenie("slack", "T1", f"D{i}", f"3.{i}", Rodzaj.WIADOMOSC, f"3.{i}",
                                 autor=f"U_{i}", tekst=f"zlecenie {i}", prywatna=True))
    while True:
        time.sleep(0.05)
        with sesja() as s:
            if etap == "drugi" and all(w.stan == "gotowe" for w in s.query(ZlecenieWKolejce).all()):
                break
    """
)


def test_proces_zabity_w_polowie_dziesieciu_zlecen(tmp_path):
    migruj()
    skrypt, plik = tmp_path / "serwer.py", tmp_path / "wpisy.jsonl"
    skrypt.write_text(SERWER, encoding="utf-8")
    log = (tmp_path / "serwer.log").open("w")

    def wpisy() -> list[list[str]]:
        if not plik.exists():
            return []
        return [json.loads(x) for x in plik.read_text(encoding="utf-8").splitlines()]

    srodowisko = {**os.environ, "PYTHONPATH": str(Path(openkamil.__file__).parents[1])}  # ten sam kod co w teście

    def uruchom(etap: str) -> subprocess.Popen:
        return subprocess.Popen(  # noqa: S603
            [sys.executable, str(skrypt), str(plik), etap], env=srodowisko, stdout=log, stderr=log
        )

    def w_polowie() -> bool:
        gotowe = {t for _, t in wpisy() if t.startswith("Gotowe")}
        if gotowe != {f"Gotowe: zlecenie {i}" for i in range(4)}:
            return False
        with sesja() as s:
            w = s.query(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id).all()
            if len(w) < 10:  # serwer jeszcze przyjmuje zlecenia: to, czego nie zapisał, nie mogłoby wrócić
                return False
            # Odpowiedź wychodzi chwilę przed zapisem „gotowe”, więc samo „trzy pracują” bywa prawdą, zanim ruszy 5.
            stany_w = ["gotowe", "pracuje", "gotowe", "gotowe", "pracuje", "pracuje", *["czeka"] * 4]
            return [x.stan for x in w] == stany_w and '"odpowiedziane": true' in w[1].dane

    p = uruchom("pierwszy")
    try:
        czekaj_az(w_polowie, czas=60)
    finally:
        p.send_signal(signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
        p.wait(10)
    p = uruchom("drugi")
    try:
        assert p.wait(60) == 0, (tmp_path / "serwer.log").read_text()
    finally:
        p.kill()
        log.close()

    assert list(stany().values()) == ["gotowe"] * 10
    po_watkach = {f"3.{i}": [t for w, t in wpisy() if w == f"3.{i}"] for i in range(10)}
    for i in range(10):  # każde dokładnie z jedną odpowiedzią, także to zabite tuż po jej wysłaniu
        assert [t for t in po_watkach[f"3.{i}"] if t.startswith("Gotowe")] == [f"Gotowe: zlecenie {i}"]
    przerwane = [i for i in range(10) if kol.PO_RESTARCIE in po_watkach[f"3.{i}"]]
    assert przerwane == [4, 5]  # przerwane w trakcie: Kamil mówi, że zaczyna od nowa; reszta bez zbędnych słów
