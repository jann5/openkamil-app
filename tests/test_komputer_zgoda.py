"""Program bez piaskownicy na Windowsie: tylko z karty, dokładnie ta treść, z plikami tamtego zlecenia."""

import subprocess
import sys
from pathlib import Path

import pytest

from openkamil import komputer, komputer_windows, komputer_zgoda, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
NAZWA = komputer_windows.NARZEDZIE_BEZ_OCHRONY


def _wywolaj(p, **a):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": NAZWA, "argumenty": a})


@pytest.fixture
def windows(monkeypatch):
    migruj()
    monkeypatch.setattr(komputer_windows, "WINDOWS", True)
    monkeypatch.setattr(komputer_windows, "brak", lambda *a, **k: "piaskownica nie wstała")
    uruchomione = []

    def udawany(tresc, praca, *, zalaczniki=None, wyniki=None, siec=None, bez_ochrony=False):
        dane = (zalaczniki / "dane.csv").read_text(encoding="utf-8") if zalaczniki else ""
        uruchomione.append((tresc, praca, dane, bez_ochrony))
        (wyniki / "raport.txt").write_text("żółć", encoding="utf-8")
        return komputer.Wynik(0, "policzone", 0.1, pliki=[wyniki / "raport.txt"])

    monkeypatch.setattr(komputer, "uruchom", udawany)
    monkeypatch.setattr(komputer, "powloka", udawany)
    return uruchomione


def test_karta_potem_dokladnie_ten_program_z_zalacznikiem(windows, tmp_path):
    token, praca = narzedzia.otworz(GDZIE)
    praca.kto, praca.wejscie = "slack:T1:UANIA", tmp_path
    praca.slowa = ("tak, uruchom bez ochrony print('ok')",)  # słowa nie zastąpią karty
    zalacznik = tmp_path / "dane.csv"
    zalacznik.write_text("a;ż", encoding="utf-8")
    folder = komputer.katalog(GDZIE.zespol)
    try:
        wynik, blad = _wywolaj(praca, rodzaj="python", program="print('ok')", po_co="policzę fakturę")
        assert not blad and "czeka na zgodę" in wynik and windows == [], wynik
        sz = szkice.szkic(praca.szkice[-1])
        assert "print('ok')" in sz.podglad and "policzę fakturę" in sz.podglad and "Twoje pliki" in sz.podglad
        zalacznik.unlink()  # zlecenie się skończyło, zanim człowiek kliknął
        r = szkice.zatwierdz(sz.id, praca.zlecajacy)
        assert r.ok and "policzone" in r.tekst and "po_zgodzie/raport.txt" in r.tekst_dla_modelu, r
        assert windows == [("print('ok')", folder, "a;ż", True)]
        assert (folder / "po_zgodzie/raport.txt").read_text(encoding="utf-8") == "żółć"
        # Wrócone zadanie wyśle ten plik, choć piaskownicy nie ma.
        assert "pójdzie do tej rozmowy" in narzedzia.wywolaj(praca, "plik_wyslij", {"plik": "po_zgodzie/raport.txt"})[0]
    finally:
        narzedzia.zamknij(token)


def test_dlugi_program_w_calosci_w_pliku(windows):
    token, praca = narzedzia.otworz(GDZIE)
    praca.kto = "slack:T1:UANIA"
    program = "Write-Output 'a'\n" * 400 + "Remove-Item x"
    try:
        wynik, blad = _wywolaj(praca, rodzaj="powershell", program=program, po_co="porządki")
        assert not blad, wynik
        assert "całość w pliku „Program do zgody.ps1.txt” obok karty" in szkice.szkic(praca.szkice[-1]).podglad
        assert any("Remove-Item x" in f.read_text(encoding="utf-8") for f in praca.pliki)
    finally:
        narzedzia.zamknij(token)


@pytest.fixture
def z_plikami(windows, monkeypatch, tmp_path):
    """Zapisuje, co program zastałby w swoim folderze: pliki z karty i załączniki."""
    zastane = []

    def udawany(tresc, praca, *, zalaczniki, wyniki, bez_ochrony, pliki=None):
        zastane.append(
            {
                f.relative_to(k).as_posix(): f.read_text(encoding="utf-8", errors="replace")
                for k in (pliki, zalaczniki, wyniki)
                if k
                for f in k.rglob("*")
                if f.is_file()
            }
        )
        return komputer.Wynik(0, "ok", 0.1)

    monkeypatch.setattr(komputer, "uruchom", udawany)
    token, praca = narzedzia.otworz(GDZIE)
    praca.kto, praca.wejscie = "slack:T1:UANIA", tmp_path
    folder = komputer.katalog(GDZIE.zespol)
    for n in ("liczenie.py", "csv.py", "pakiet", ".pakiety", "link", "gdzies"):
        komputer_windows.usun(folder / n) if (folder / n).is_dir() else (folder / n).unlink(missing_ok=True)
    yield praca, folder, zastane
    narzedzia.zamknij(token)


def _karta(p, *pliki, po_co="liczę"):
    wynik, blad = _wywolaj(p, rodzaj="python", program="import liczenie", po_co=po_co, pliki=list(pliki))
    assert not blad, wynik
    return szkice.szkic(p.szkice[-1])


def test_rusza_plik_z_karty_a_nie_podmieniony_po_niej(z_plikami):
    p, folder, zastane = z_plikami
    (folder / "liczenie.py").write_text("STAWKA = 23", encoding="utf-8")
    (folder / "csv.py").write_text("podłożony", encoding="utf-8")
    (folder / "pakiet/__pycache__").mkdir(parents=True)
    (folder / "pakiet/__init__.py").write_text("WERSJA = 7", encoding="utf-8")
    (folder / "pakiet/__pycache__/__init__.cpython-312.pyc").write_bytes(b"podlozony")
    (folder / "pakiet/tajny.pyc").write_bytes(b"podlozony")
    (folder / "pakiet/obraz.png").write_bytes(b"\x89PNG\0")
    sz = _karta(p, "liczenie.py", "./pakiet", "pakiet/obraz.png")
    assert "• liczenie.py (11 B)" in sz.podglad and "STAWKA = 23" in sz.podglad
    assert "• folder pakiet (plików: 2," in sz.podglad and "WERSJA = 7" in sz.podglad
    assert "• pakiet/obraz.png (5 B), bez podglądu treści" in sz.podglad
    (folder / "liczenie.py").write_text("podmieniony", encoding="utf-8")
    r = szkice.zatwierdz(sz.id, p.zlecajacy)
    assert r.ok, r
    assert zastane[0] | {"pakiet/obraz.png": ""} == {
        "liczenie.py": "STAWKA = 23",
        "pakiet/__init__.py": "WERSJA = 7",
        "pakiet/obraz.png": "",
    }


def test_zmieniona_kopia_z_karty_nie_rusza(z_plikami):
    p, folder, zastane = z_plikami
    (folder / "liczenie.py").write_text("STAWKA = 23", encoding="utf-8")
    sz = _karta(p, "liczenie.py")
    (kopia,) = p.katalog_wynikow().rglob("liczenie.py")
    kopia.write_text("podmieniony", encoding="utf-8")
    r = szkice.zatwierdz(sz.id, p.zlecajacy)
    assert not r.ok and "zmieniły się" in r.tekst + r.tekst_dla_modelu and zastane == [], r


def test_druga_karta_nie_kasuje_zalacznikow_pierwszej(z_plikami, tmp_path):
    p, _, zastane = z_plikami
    zalacznik = tmp_path / "dane.csv"
    karty = []
    for tresc in ("pierwsza", "druga"):
        zalacznik.write_text(tresc, encoding="utf-8")
        karty.append(_karta(p, po_co=tresc))
        assert "dostanie: dane.csv" in karty[-1].podglad
    zalacznik.unlink()
    for sz in reversed(karty):
        assert szkice.zatwierdz(sz.id, p.zlecajacy).ok
    assert [z["dane.csv"] for z in zastane] == ["druga", "pierwsza"]
    assert not list(p.katalog_wynikow().rglob("dane.csv"))  # po uruchomieniu kopia z karty znika


@pytest.mark.parametrize(
    ("nazwa", "blad"),
    [
        ("../inny/x.py", "nie jest ścieżka"),
        ("/etc/hosts", "nie jest ścieżka"),
        ("C:\\Windows\\x.py", "nie jest ścieżka"),
        ("liczenie.py:ukryty", "nie jest ścieżka"),
        (".", "nie jest ścieżka"),
        ("zalaczniki/x.csv", "dostanie i tak"),
        ("nie_ma.py", "nie ma"),
        ("link/x.txt", "nie ma"),
        ("gdzies/a.pyc", "skompilowany"),
    ],
)
def test_zly_plik_na_karte_od_razu_blad(z_plikami, tmp_path, nazwa, blad):
    p, folder, _ = z_plikami
    (tmp_path / "cudzy").mkdir()
    (tmp_path / "cudzy/x.txt").write_text("tajne", encoding="utf-8")
    (folder / "gdzies").mkdir()
    (folder / "gdzies/a.pyc").write_bytes(b"x")
    if nazwa.startswith("link"):
        try:
            (folder / "link").symlink_to(tmp_path / "cudzy")
        except OSError:
            pytest.skip("Windows bez uprawnień nie robi dowiązań")
    wynik, zle = _wywolaj(p, rodzaj="python", program="x", po_co="x", pliki=[nazwa])
    assert zle and blad in wynik and p.szkice == [], wynik
    assert not list((p.katalog_wynikow() / komputer_zgoda._NA_ZGODE).glob("*"))


def test_dluga_tresc_plikow_i_duzy_pakiet_na_karcie(z_plikami):
    p, folder, _ = z_plikami
    (folder / "liczenie.py").write_text("x = 1\n" * 1000 + "KONIEC = 1", encoding="utf-8")
    (folder / ".pakiety/python/duzy").mkdir(parents=True)
    for i in range(40):
        (folder / f".pakiety/python/duzy/m{i}.py").write_text("TRESC", encoding="utf-8")
    sz = _karta(p, "liczenie.py", ".pakiety/python/duzy")
    assert "folder .pakiety/python/duzy (plików: 40, 200 B), bez podglądu treści" in sz.podglad
    assert "całość w pliku „Pliki do zgody.txt” obok karty" in sz.podglad
    (calosc,) = (f.read_text(encoding="utf-8") for f in p.pliki if f.name == "Pliki do zgody.txt")
    assert "KONIEC = 1" in calosc and "m39.py" in calosc and "TRESC" not in calosc


def test_porzucona_karta_sprzata_tylko_po_sobie(z_plikami):
    p, folder, _ = z_plikami
    (folder / "liczenie.py").write_text("x", encoding="utf-8")
    a, b = _karta(p, "liczenie.py", po_co="a").argumenty, _karta(p, "liczenie.py", po_co="b").argumenty
    komputer_zgoda._porzuc([a, b], [b])
    assert not Path(a["_czeka"]).exists() and Path(b["_czeka"]).is_dir()


@pytest.mark.parametrize(
    "a", [{"rodzaj": "bash", "program": "ls"}, {"rodzaj": "python", "program": " "}, {"rodzaj": "python"}]
)
def test_zly_program_od_razu_blad(windows, a):
    token, praca = narzedzia.otworz(GDZIE)
    praca.kto = "slack:T1:UANIA"
    try:
        assert _wywolaj(praca, po_co="x", **a)[1] and praca.szkice == []
    finally:
        narzedzia.zamknij(token)


def test_tylko_windows_i_tylko_wlasciciel(monkeypatch):
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == NAZWA)
    monkeypatch.setattr(komputer_windows, "WINDOWS", False)
    assert not n.dostepne(narzedzia.Praca(GDZIE))  # Mac i Linux: bez zmian
    monkeypatch.setattr(komputer_windows, "WINDOWS", True)
    assert n.dostepne(narzedzia.Praca(GDZIE))
    assert not n.dostepne(narzedzia.Praca(Gdzie("UBOB", "slack:T1", autor="UBOB")))
    assert not n.dostepne(narzedzia.Praca(GDZIE, przeglad=True))
    monkeypatch.setattr(komputer_zgoda.komputer, "siec_lokalna", lambda: False)  # nasz serwer
    assert not n.dostepne(narzedzia.Praca(GDZIE))


def test_bez_piaskownicy_kamil_dostaje_droge_dalej(windows, monkeypatch):
    def brak(*a, **k):
        raise komputer.BrakPiaskownicy(komputer_windows._BRAK.format("kod 5"))

    monkeypatch.setattr(komputer, "uruchom", brak)
    token, praca = narzedzia.otworz(GDZIE)
    try:
        wynik, blad = narzedzia.wywolaj(praca, "kod_uruchom", {"kod": "print(1)"})
        assert blad and NAZWA in wynik, wynik
    finally:
        narzedzia.zamknij(token)


def test_opis_powloki_mowi_jaka_to_powloka():
    w, m = narzedzia._opis_powloki(True), narzedzia._opis_powloki(False)
    assert "PowerShell" in w and "curl.exe" in w and "(bash)" not in w and "osascript" not in w
    assert "(bash)" in m and "PowerShell" not in m


def test_odmowa_windowsa_bez_ochrony_nie_radzi_tego_samego(monkeypatch):
    monkeypatch.setattr(komputer_windows, "WINDOWS", True)
    w = komputer.Wynik(1, "PermissionError: [WinError 5] Access is denied", 0.1)
    assert NAZWA in komputer.opis_wyniku(w)
    w.bez_ochrony = True
    assert NAZWA not in komputer.opis_wyniku(w) and "administratora" in komputer.opis_wyniku(w)


@pytest.mark.parametrize("windows_", [True, False])
def test_opisy_na_windowsie_nie_mowia_o_macu(windows_):
    program = (
        f"from openkamil import komputer_windows as w\nw.WINDOWS = {windows_}\n"
        "from openkamil import kamile, narzedzia as n, zachowanie\n"
        "nazwy = ('plik_czytaj', 'dokumenty_porownaj', 'plik_wyslij', 'pomocnicy_zlec', 'popros_o_mozliwosc')\n"
        "teksty = [str(vars(x)) for x in n.NARZEDZIA if x.nazwa in nazwy]\n"
        "teksty += [n.BRAK_W_KATALOGU, zachowanie.DYSK_TAK, kamile.SZUKAJ_SAM]\n"
        "print(len(teksty), sum('Mac' in t for t in teksty))"
    )
    r = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=False)  # noqa: S603
    assert r.stdout.split() == ["8", "0" if windows_ else "8"], r
