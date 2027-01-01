"""macOS pyta człowieka, czy OpenKamil może zajrzeć do Pobranych, i do odpowiedzi otwarcie folderu się nie kończy. Tu
udaje to folder, którego otwarcie czeka na zdarzenie: prawdziwego okna zgody test nie wywołuje."""

import os
import threading
import time
from pathlib import Path

import pytest

from openkamil import czekanie_na_system as cz
from openkamil import komputer, narzedzia
from openkamil.pamiec import Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce

from .test_przegladarka import GDZIE, baza, wywolaj  # noqa: F401  (fikstura autouse)
from .test_przegladarka_pliki import POCZTA, AtrapaPoczty

ANIA, OLA = "slack:T1:UANIA", "slack:T1:UOLA"


class Okno:
    """Okno zgody macOS nad folderem: `odpowiedz(True)` wpuszcza, `odpowiedz(False)` odmawia."""

    def __init__(self, folder: Path):
        self.folder, self.otwarcia = folder, 0
        self._foldery = [f.stat() for f in (folder, folder / "Kamil") if f.exists()]
        self._odpowiedz, self._tak = threading.Event(), True

    def odpowiedz(self, tak: bool) -> None:
        self._tak = tak
        self._odpowiedz.set()

    def przejdz(self, sciezka) -> None:
        if isinstance(sciezka, int):  # folder już otwarty (deskryptor): liczy się miejsce, na które wskazuje
            if not any(os.path.samestat(os.fstat(sciezka), f) for f in self._foldery):
                return
        elif not Path(os.fspath(sciezka)).is_relative_to(self.folder):
            return
        self.otwarcia += 1
        self._odpowiedz.wait(20)
        if not self._tak:
            raise PermissionError(1, "Operation not permitted", str(sciezka))


@pytest.fixture
def okno(tmp_path, monkeypatch):
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    dom = tmp_path / "dom"
    (dom / "Downloads" / "Kamil").mkdir(parents=True)
    (dom / "Downloads" / "Kamil" / "faktura.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(Path, "home", lambda: dom)
    cz._wpuszczone.clear()
    o = Okno(dom / "Downloads")
    for nazwa in ("scandir", "listdir"):
        prawdziwe = getattr(os, nazwa)

        def czeka(sciezka=".", prawdziwe=prawdziwe):
            o.przejdz(sciezka)
            return prawdziwe(sciezka)

        monkeypatch.setattr(os, nazwa, czeka)
    yield o
    o.odpowiedz(True)
    doczekaj(lambda: not cz._trwajace)
    cz._gotowe.clear()
    cz._wpuszczone.clear()


@pytest.fixture
def poczta(monkeypatch):
    a = AtrapaPoczty(POCZTA)
    monkeypatch.setattr(npz, "_okno", a)
    return a


def doczekaj(warunek, ile_s=5):
    koniec = time.monotonic() + ile_s
    while not warunek() and time.monotonic() < koniec:
        time.sleep(0.01)
    return warunek()


@pytest.fixture
def krotko(monkeypatch):
    monkeypatch.setattr(cz, "LIMIT_S", 0.2)


def rozmowa(tmp_path, kto=ANIA, watek="1.1", **pola):
    wejscie = tmp_path / f"zalaczniki-{watek}"
    wejscie.mkdir(exist_ok=True)
    (wejscie / "oferta.pdf").write_bytes(b"%PDF-1.4 oferta")
    return narzedzia.Praca(GDZIE, kto=kto, miejsce=Miejsce("slack", "T1", "C1", watek), wejscie=wejscie, **pola)


def w_watku(f):
    t = threading.Thread(target=f, daemon=True)
    t.start()
    return t


def test_czekanie_na_macos_nie_zatrzymuje_przegladarki_w_innych_rozmowach(okno, poczta, tmp_path):
    jedna, druga = rozmowa(tmp_path), rozmowa(tmp_path, OLA, "2.2")
    wywolaj(jedna, "przegladarka_odczyt")
    w_watku(lambda: wywolaj(jedna, "przegladarka_dolacz_plik", plik="faktura.pdf"))
    assert doczekaj(lambda: okno.otwarcia)
    wynik = []
    t = w_watku(lambda: wynik.append(wywolaj(druga, "przegladarka_odczyt")))
    t.join(2)
    assert wynik and not wynik[0][1]


def test_plik_ze_zlecenia_nie_zaglada_do_pobranych(okno, poczta, tmp_path):
    p = rozmowa(tmp_path)
    wywolaj(p, "przegladarka_odczyt")
    wynik = []
    w_watku(lambda: wynik.append(wywolaj(p, "przegladarka_dolacz_plik", plik="oferta.pdf"))).join(5)
    assert wynik and not wynik[0][1] and len(poczta.wstawione) == 1
    assert okno.otwarcia == 0


def dolacz(p, plik="faktura.pdf"):
    return wywolaj(p, "przegladarka_dolacz_plik", plik=plik)


def wznowienia(p):
    p.w_tle = lambda polecenie, pliki, wyjscie: p.powroty.append((polecenie, pliki, wyjscie))
    p.powroty = []
    return p


def test_po_limicie_jest_jasne_zdanie_raz_dla_osoby(okno, poczta, krotko, tmp_path):
    ania, ania2 = rozmowa(tmp_path), rozmowa(tmp_path, watek="2.2")
    ola = rozmowa(tmp_path, OLA, "3.3")
    ola.gdzie = Gdzie(OLA, "slack:T1", autor="UOLA")
    wywolaj(ania, "przegladarka_odczyt")
    start = time.monotonic()
    wynik, blad = dolacz(ania)
    assert blad and time.monotonic() - start < 2
    assert "kliknij „Pozwól”" in wynik and "„Pobrane”" in wynik
    assert "oferta.pdf" in wynik  # co już jest w zleceniu
    drugi, blad = dolacz(ania2)
    assert blad and "kliknij" not in drugi and "nie powtarzaj" in drugi
    u_oli = dolacz(ola)[0]  # nie jej komputer: wie, że to czeka, ale nie dostaje instrukcji
    assert "kliknij" not in u_oli and "właściciela tego komputera" in u_oli


def test_kolejne_proby_nie_dokladaja_watkow_ani_czekania(okno, poczta, krotko, tmp_path):
    p = rozmowa(tmp_path)
    dolacz(p)
    start = time.monotonic()
    for i in range(20):
        assert dolacz(p if i % 2 else rozmowa(tmp_path, OLA, "2.2"))[1]
    assert time.monotonic() - start < 2
    assert okno.otwarcia == 1
    assert sum(t.name == "folder-czlowieka" for t in threading.enumerate()) == 1


def test_po_zgodzie_to_samo_dziala_bez_restartu(okno, poczta, krotko, tmp_path):
    p = rozmowa(tmp_path)
    wywolaj(p, "przegladarka_odczyt")
    assert dolacz(p)[1]
    okno.odpowiedz(True)
    assert doczekaj(lambda: not cz._trwajace)
    assert not dolacz(p)[1] and poczta.wstawione


def test_po_zgodzie_zadanie_rusza_samo(okno, krotko, tmp_path):
    p, bez_powrotu = wznowienia(rozmowa(tmp_path)), rozmowa(tmp_path, OLA, "2.2")
    assert "sam wznowi" in dolacz(p)[0] and "sam wznowi" not in dolacz(bez_powrotu)[0]
    dolacz(p)
    okno.odpowiedz(True)
    assert doczekaj(lambda: p.powroty)
    time.sleep(0.1)
    ((polecenie, pliki, wyjscie),) = p.powroty
    assert "„Pobrane”" in polecenie and "Nie powtarzaj" in polecenie and pliki == ()
    assert wyjscie == p.katalog_wynikow()


@pytest.fixture
def sesja(tmp_path):
    p = wznowienia(rozmowa(tmp_path))
    with narzedzia._blokada:
        narzedzia._sesje["zeton-proby"] = p
    yield p
    narzedzia.zamknij("zeton-proby")


def test_praca_w_toku_rusza_dalej_dopiero_po_swoim_koncu(okno, krotko, sesja):
    dolacz(sesja)
    okno.odpowiedz(True)
    assert doczekaj(lambda: cz._gotowe)
    assert not sesja.powroty
    narzedzia.zamknij("zeton-proby")
    assert doczekaj(lambda: sesja.powroty) and len(sesja.powroty) == 1


def test_kto_doszedl_do_pliku_w_tej_samej_pracy_nie_wraca_drugi_raz(okno, poczta, krotko, sesja):
    wywolaj(sesja, "przegladarka_odczyt")
    dolacz(sesja)
    okno.odpowiedz(True)
    assert doczekaj(lambda: cz._gotowe)
    assert not dolacz(sesja)[1]
    narzedzia.zamknij("zeton-proby")
    time.sleep(0.2)
    assert not sesja.powroty


def test_zatrzymana_praca_nie_rusza_po_zgodzie(okno, krotko, tmp_path):
    from openkamil.sterowanie import Sterowanie

    p = wznowienia(rozmowa(tmp_path, bramka=Sterowanie()))
    dolacz(p)
    p.bramka.zatrzymane.set()
    okno.odpowiedz(True)
    assert doczekaj(lambda: not cz._trwajace)
    time.sleep(0.2)
    assert not p.powroty


def test_odmowa_mowi_gdzie_wlaczyc_i_nie_wznawia(okno, krotko, tmp_path):
    p = wznowienia(rozmowa(tmp_path))
    dolacz(p)
    okno.odpowiedz(False)
    assert doczekaj(lambda: not cz._trwajace)
    wynik, blad = dolacz(p)
    assert blad and "nie wpuszcza" in wynik and "ekran_popros_o_zgode z zgoda=pliki" in wynik
    time.sleep(0.1)
    assert not p.powroty


def test_wysylka_pliku_do_watku_tak_samo(okno, krotko, tmp_path):
    p = rozmowa(tmp_path)
    assert narzedzia._znajdz_do_wyslania(p, "oferta.pdf")[0].name == "oferta.pdf" and not okno.otwarcia
    with pytest.raises(cz.CzekaNaZgode, match="kliknij „Pozwól”"):
        narzedzia._znajdz_do_wyslania(p, "faktura.pdf")
    okno.odpowiedz(True)
    assert doczekaj(lambda: not cz._trwajace)
    assert narzedzia._znajdz_do_wyslania(p, "faktura.pdf")[0].name == "faktura.pdf"


@pytest.fixture
def w_folderze(okno, krotko, tmp_path, monkeypatch):
    """Rozmowa, której folder na komputerze Kamila ma starą wersję pliku o tej samej nazwie."""
    monkeypatch.setattr(komputer, "wlaczone", lambda: True)
    p = rozmowa(tmp_path)
    folder = narzedzia._folder(p)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "faktura.pdf").write_bytes(b"%PDF stara")
    (folder / "umowa.pdf").write_bytes(b"%PDF umowa")
    return p


def test_swiezo_pobrany_wygrywa_ze_starym_z_folderu(okno, w_folderze):
    with pytest.raises(cz.CzekaNaZgode, match="kliknij „Pozwól”"):  # nigdy po cichu stara wersja
        narzedzia._znajdz_do_wyslania(w_folderze, "faktura.pdf")
    okno.odpowiedz(True)
    assert doczekaj(lambda: not cz._trwajace)
    plik, _ = narzedzia._znajdz_do_wyslania(w_folderze, "faktura.pdf")
    assert plik.read_bytes() == b"%PDF"


def test_plik_tylko_z_folderu_idzie_bez_pytania_macos(okno, w_folderze):
    plik, _ = narzedzia._znajdz_do_wyslania(w_folderze, "umowa.pdf")
    assert plik.read_bytes() == b"%PDF umowa"
    assert not okno.otwarcia


def test_odmowa_juz_przy_sprawdzaniu_nazwy_daje_jasne_zdanie(okno, w_folderze, poczta, monkeypatch):
    okno.odpowiedz(False)
    for nazwa in ("stat", "lstat"):
        prawdziwe = getattr(os, nazwa)

        def odmawia(sciezka, *a, prawdziwe=prawdziwe, **k):
            if not isinstance(sciezka, int) and Path(os.fspath(sciezka)).is_relative_to(okno.folder):
                raise PermissionError(1, "Operation not permitted", str(sciezka))
            return prawdziwe(sciezka, *a, **k)

        monkeypatch.setattr(os, nazwa, odmawia)
    for szukany in ("faktura.pdf", "nie-ma.pdf"):
        with pytest.raises(narzedzia.BladPamieci, match="nie wpuszcza OpenKamil do folderu „Pobrane”"):
            narzedzia._znajdz_do_wyslania(w_folderze, szukany)
    wywolaj(w_folderze, "przegladarka_odczyt")
    assert "nie wpuszcza OpenKamil do folderu „Pobrane”" in dolacz(w_folderze)[0]


def test_zdanie_po_angielsku(okno, krotko, tmp_path):
    p = rozmowa(tmp_path)
    p.jezyk_karty = True
    wynik, _ = dolacz(p)
    assert "click “Allow”" in wynik and "“Downloads”" in wynik and "Czekam na dostęp" not in wynik


def test_poza_makiem_i_poza_folderami_czlowieka_nie_ma_na_co_czekac(okno, tmp_path, monkeypatch):
    p, dom = rozmowa(tmp_path), Path.home()
    cz.wejdz(dom / "OpenKamil", p)
    cz.wejdz(tmp_path, p)
    monkeypatch.setattr("sys.platform", "linux")
    cz.wejdz(dom / "Downloads" / "Kamil", p)
    assert not okno.otwarcia
