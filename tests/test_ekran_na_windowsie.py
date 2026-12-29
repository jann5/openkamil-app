"""`ekran/windows.py` z podstawionym Windowsem (tests/windows_na_niby.py). Prawdziwy: tests/windows/."""

from __future__ import annotations

import inspect
import subprocess
import sys
from pathlib import Path

import pytest

from openkamil.ekran import windows as win
from openkamil.ekran import windows_system as prawdziwy
from tests import windows_na_niby as n

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="na Windowsie: tests/windows")


@pytest.fixture
def w(monkeypatch):
    atrapa = n.Windows()
    monkeypatch.setattr(win, "ws", atrapa)
    monkeypatch.setattr(win, "time", n.Zegar())
    monkeypatch.setattr(win.shutil, "which", lambda _p: None)
    return atrapa


def _pole(w, **k):
    return w.el(n.POLE, "Nazwa pliku:", autoid=k.pop("autoid", "1001"), **k)


def test_atrapa_ma_te_same_funkcje_co_windows():
    for nazwa, f in inspect.getmembers(n.Windows, inspect.isfunction):
        if not nazwa.startswith("_") and nazwa not in ("el", "okno_z", "zamknij"):
            assert callable(getattr(prawdziwy, nazwa)), nazwa
            nasze = [p for p in inspect.signature(f).parameters if p != "self"]
            assert len(nasze) == len(inspect.signature(getattr(prawdziwy, nazwa)).parameters), nazwa


# Praca w oknie z tyłu: cel.system() poznaje ją po `okna` i na Windowsie jej nie proponuje.
TYLKO_NA_MACU = {"okna", "opis_fokusu", "rozbierz_skrot"}


def test_te_same_funkcje_co_na_macu():
    if sys.platform != "darwin":
        pytest.skip("mac.py wymaga pyobjc")
    from openkamil.ekran import mac

    for nazwa, f in inspect.getmembers(mac, inspect.isfunction):
        if f.__module__ == mac.__name__ and not nazwa.startswith("_") and nazwa not in TYLKO_NA_MACU:
            na_macu = list(inspect.signature(f).parameters.values())
            tutaj = list(inspect.signature(getattr(win, nazwa)).parameters.values())
            assert [p.default for p in tutaj][: len(na_macu)] == [p.default for p in na_macu], nazwa


def test_drzewo_ma_role_wartosci_i_nie_ma_hasla(w):
    haslo = w.el(n.POLE, "Hasło", wartosc="tajne", haslo=True)
    dokument = w.el(n.DOKUMENT, "Edytor tekstu")
    dokument.com["tekst"] = "Zażółć\ngęślą"
    o = w.okno_z(
        "Faktura - Program",
        r"C:\F\faktury.exe",
        "Program do faktur",
        w.el(n.PRZYCISK, "Wystaw", ramka=(100, 200, 50, 20)),
        w.el(n.POLE_WYBORU, "Zapłacona", wartosc="1"),
        w.el(50014, "Przewijanie", w.el(n.PRZYCISK, "W górę")),
        haslo,
        dokument,
    )
    tekst, wezly = win.drzewo(o.pid)
    assert tekst.splitlines()[0] == "Aplikacja: Program do faktur; okno: „Faktura - Program”; elementów: 5"
    assert len(wezly) == 5
    assert "Button „Wystaw” @(125,210)" in tekst
    assert "CheckBox „Zapłacona” = „1”" in tekst
    assert "TextArea „Edytor tekstu” = „Zażółć gęślą”" in tekst
    assert "tajne" not in tekst and "pole hasła, treść pominięta" in tekst
    assert "W górę" not in tekst


def test_drzewo_arkusza_ma_wypelnione_komorki_i_miejsce_na_nowe(w):
    komorki = [
        w.el(n.KOMORKA, f'"{k}" {wiersz}', wartosc="x" if wiersz <= 3 and k == "A" else "")
        for wiersz in range(1, 40)
        for k in "ABCDEFGH"
    ]
    o = w.okno_z("Zeszyt1 - Excel", r"C:\O\EXCEL.EXE", "Microsoft Excel", w.el(n.TABELA, "Arkusz1", *komorki))
    _, wezly = win.drzewo(o.pid)
    adresy = [x.nazwa for x in wezly if x.rola == "Cell"]
    assert "A5" in adresy and "B5" in adresy
    assert "A6" not in adresy and "C1" not in adresy


def test_drzewo_pokazuje_rozwiniete_menu_i_inne_okna(w):
    a = w.okno_z("Zeszyt1 - Excel", r"C:\O\EXCEL.EXE", "Microsoft Excel", pid=5)
    w.okno_z("Zeszyt2 - Excel", r"C:\O\EXCEL.EXE", "Microsoft Excel", pid=5)
    w.okno_z("", r"C:\O\EXCEL.EXE", "Microsoft Excel", w.el(n.MENU, "Wstaw wiersz"), klasa="#32768", pid=5)
    tekst, _ = win.drzewo(5)
    assert "okno: „Zeszyt2 - Excel”" in tekst and "MenuItem „Wstaw wiersz”" in tekst
    assert f"inne okna tego programu: „{a.tytul}”" in tekst


def test_drzewo_wielkiego_okna_mowi_ze_ucielo(w):
    o = w.okno_z("Lista", "C:\\x.exe", "X", *[w.el(n.TEKST, f"wiersz {i}") for i in range(600)])
    tekst, wezly = win.drzewo(o.pid)
    assert len(wezly) == 400 and "(ucięte po 400" in tekst.splitlines()[0]


@pytest.mark.parametrize(
    ("nazwa", "trafia"),
    [
        ("Notatnik", "Notepad"),
        ("excel", "Microsoft Excel"),
        ("Word", "Microsoft Word"),
        ("Outlook", "Microsoft Outlook"),
        ("Subiekt", "InsERT nexo"),
        ("Signal", None),  # to tylko karta przeglądarki
        ("Kalkulator", None),
    ],
)
def test_program_po_nazwie_jak_mowi_czlowiek(w, nazwa, trafia):
    w.okno_z("bez tytułu - Notepad", r"C:\Windows\notepad.exe", "Notepad")
    w.okno_z("Zeszyt1 - Excel", r"C:\O\EXCEL.EXE", "Microsoft Excel")
    w.okno_z("Umowa - Word", r"C:\O\WINWORD.EXE", "Microsoft Word")
    w.okno_z("Odebrane - Outlook", r"C:\O\OUTLOOK.EXE", "Microsoft Outlook")
    w.okno_z("Subiekt nexo PRO - Faktury", r"C:\I\nexo.exe", "InsERT nexo")
    w.okno_z("Signal - Google Chrome", r"C:\G\chrome.exe", "Google Chrome")
    pid = win.pid_aplikacji(nazwa)
    assert next((o.opis for o in w.lista if o.pid == pid), None) == trafia


def test_klik_wyciaga_okno_na_przod_i_trafia_w_widoczny_srodek(w):
    guzik = w.el(n.PRZYCISK, "Oblicz", ramka=(700, 100, 400, 20))  # wystaje poza okno
    o = w.okno_z("Faktury", "C:\\f.exe", "Faktury", guzik)
    w.okno_z("Zasłania", "C:\\z.exe", "Zasłania")
    _, wezly = win.drzewo(o.pid)
    x = next(x for x in wezly if x.nazwa == "Oblicz")
    assert win.kliknij_wezel(x) == f"kliknięto [{x.nr}] Button „Oblicz”"
    assert w.zdarzenia == [("przod", "Faktury"), ("klik", 750, 110)]


def test_klik_w_przewiniety_i_znikniety_element(w):
    daleko = w.el(n.PRZYCISK, "Dalej", ramka=(10, 5000, 50, 20), poza_ekranem=True)
    daleko.com["po_przewinieciu"] = (10, 300, 50, 20)
    bez = w.el(n.PRZYCISK, "Ukryty", ramka=None)
    o = w.okno_z("F", "C:\\f.exe", "F", daleko, bez)
    wezly = {x.nazwa: x for x in win.drzewo(o.pid)[1]}
    assert "@" not in wezly["Dalej"].linia()
    win.kliknij_wezel(wezly["Dalej"])
    assert w.zdarzenia[-1] == ("klik", 35, 310)
    assert win.kliknij_wezel(wezly["Ukryty"]).startswith("naciśnięto")
    bez.com["zniknal"] = True
    with pytest.raises(win.BladEkranu, match="zrób ekran_drzewo"):
        win.kliknij_wezel(wezly["Ukryty"])


def test_program_jako_administrator_i_zablokowany_ekran(w):
    o = w.okno_z("Faktury", "C:\\f.exe", "Faktury", w.el(n.PRZYCISK, "Oblicz"))
    w.administratorzy.add(o.pid)
    tekst, wezly = win.drzewo(o.pid)
    assert "bez „Uruchom jako administrator”" in tekst
    for ruch in (
        lambda: win.kliknij(50, 50),
        lambda: win.kliknij_wezel(wezly[-1]),
        lambda: win.wpisz("a"),
        lambda: win.klawisz("tab"),
    ):
        with pytest.raises(win.BladEkranu, match="administrator"):
            ruch()
    w.administratorzy.clear()
    w.zablokowany = True
    with pytest.raises(win.BladEkranu, match="zablokowany"):
        win.klawisz("tab")
    assert not [z for z in w.zdarzenia if z[0] in ("klik", "znak", "skrot")]


def test_klawisze_ctrl_zamiast_cmd(w):
    w.okno_z("F", "C:\\f.exe", "F")
    win.klawisz("cmd+shift+z")
    win.klawisz("Ctrl+Z")
    win.klawisz("alt+f4")
    assert w.zdarzenia == [("skrot", (0x11, 0x10), 0x5A), ("skrot", (0x11,), 0x5A), ("skrot", (0x12,), 0x73)]
    with pytest.raises(win.BladEkranu, match="nieznany klawisz"):
        win.klawisz("ctrl+ą")


def test_wpisz_i_wklej(w):
    w.okno_z("F", "C:\\f.exe", "F")
    win.wpisz("ż\t1\n")
    assert w.zdarzenia == [("znak", "ż"), ("skrot", (), 9), ("znak", "1"), ("skrot", (), 13)]
    w.schowek = [(13, b"dawne")]
    win.wklej("nowe")
    assert w.zdarzenia[-1] == ("skrot", (0x11,), 0x56) and w.schowek == [(13, b"dawne")]


def test_fokus_haslo_domyslny_przycisk(w):
    zapisz = w.el(n.PRZYCISK, "Zapisz", autoid="1")
    pole = _pole(w)
    w.okno_z("Zapisywanie jako", "C:\\n.exe", "Notatnik", pole, zapisz, klasa="#32770")
    w.klawiatura = pole
    assert win.fokus() == {
        "rola": "TextField",
        "podrola": "",
        "nazwa": "Nazwa pliku:",
        "haslo": False,
        "domyslny": "Zapisz",
    }
    zapisz.com["domyslny"], zapisz.autoid = True, "77"
    assert win.fokus()["domyslny"] == "Zapisz"
    w.klawiatura = w.el(n.POLE, "Hasło", haslo=True, wartosc="tajne")
    assert win.fokus()["haslo"] and "tajne" not in str(win.fokus())
    w.klawiatura = None
    assert win.fokus() == {"domyslny": "Zapisz"}


def test_okno_ktore_nie_mowi_co_nacisnie_enter(w):
    pole = w.el(n.POLE, "Nabywca")
    pasek = w.el(n.PRZYCISK, "Zamknij", autoid="Close")
    guziki = [w.el(n.PRZYCISK, x, klasa="WindowsForms10.BUTTON") for x in ("Oblicz", "Wystaw")]
    # okno formularza może pokazać też znany program, np. skrypt PowerShella
    w.okno_z("Faktury", "C:\\powershell.exe", "PS", pole, *guziki, pasek, klasa="WindowsForms10.Window.8")
    w.klawiatura = pole
    assert (win.fokus()["domyslny"], win.fokus()["nieznany"]) == ("", ["Oblicz", "Wystaw"])
    guziki[1].com["domyslny"] = True
    assert win.fokus()["domyslny"] == "Wystaw" and "nieznany" not in win.fokus()
    w.klawiatura = guziki[0]  # Enter naciska przycisk, na którym stoi kursor
    guziki[1].com["domyslny"] = False
    assert "nieznany" not in win.fokus()
    w.okno_z("bez tytułu - Notatnik", "C:\\notepad.exe", "Notatnik", w.el(n.PRZYCISK, "Wyczyść"))
    w.klawiatura = w.el(n.DOKUMENT, "Edytor tekstu")
    assert win.fokus()["domyslny"] == "" and "nieznany" not in win.fokus()


def test_okienko_wewnatrz_okna_ma_przycisk_domyslny(w):
    pole = w.el(n.POLE, "Nazwa", framework="XAML")
    okienko = w.el(
        n.OKNO, "Zapisać zmiany?", pole, w.el(n.PRZYCISK, "Zapisz", autoid="PrimaryButton"), klasa="ContentDialog"
    )
    w.okno_z("Notatnik", "C:\\notepad.exe", "Notatnik", okienko)
    w.klawiatura = pole
    assert win.fokus()["domyslny"] == "Zapisz"


@pytest.mark.parametrize(
    ("exe", "kategoria", "mail"),
    [
        ("ms-teams.exe", "social-networking", False),
        ("OUTLOOK.EXE", "productivity", True),
        ("olk.exe", "productivity", True),
        ("WindowsTerminal.exe", "developer-tools", False),
        ("EXCEL.EXE", "utilities", False),
        ("faktury.exe", "business", False),
    ],
)
def test_rodzaj_programu(w, exe, kategoria, mail):
    w.okno_z("Okno", rf"C:\P\{exe}", "Program")
    p = win.program_z_przodu()
    assert (p["kategoria"], "mailto" in p["schematy"]) == (kategoria, mail)


def test_zrzut_ekranu_z_oknem_na_drugim_monitorze(w, tmp_path):
    w.monitory = [(0, 0, 1920, 1080), (-2560, 0, 0, 1440)]
    w.okno_z("F", "C:\\f.exe", "F", ramka=(-2000, 100, 100, 900))
    assert win.ekran_zrzutu() == (-2560, 0, 2560, 1440)
    from PIL import Image

    with Image.open(win.zrzut(tmp_path / "z.png", 1280)) as o:
        assert o.size == (1280, 720)


def test_otworz_program(w):
    w.menu_start = [
        ("Odinstaluj Notatnik Plus", "shell:AppsFolder\\u"),
        ("Notatnik", "shell:AppsFolder\\N"),
        ("Microsoft Teams (praca)", "shell:AppsFolder\\TP"),
        ("Microsoft Teams", "shell:AppsFolder\\T"),
    ]
    w.po_uruchomieniu = lambda _a, _k: w.okno_z("bez tytułu - Notatnik", r"C:\notepad.exe", "Notatnik")
    assert win.otworz_program("notatnik") is True
    assert ("uruchom", "shell:AppsFolder\\N") in w.zdarzenia
    w.zdarzenia.clear()
    assert win.otworz_program("Notatnik") is True  # już działa: tylko na przód
    assert w.zdarzenia == [("przod", "Notatnik")]
    w.po_uruchomieniu = lambda _a, _k: w.okno_z("Teams", r"C:\ms-teams.exe", "Microsoft Teams")
    win.otworz_program("Teams")
    assert ("uruchom", "shell:AppsFolder\\T") in w.zdarzenia
    assert win.programy() == ["Microsoft Teams", "Microsoft Teams (praca)", "Notatnik"]
    with pytest.raises(subprocess.CalledProcessError):
        win.otworz_program("Nieznany")


def test_otworz_plik_w_programie(w):
    w.rejestr["excel.exe"] = r"C:\O\EXCEL.EXE"
    w.po_uruchomieniu = lambda _a, k: w.okno_z("raport - Excel", r"C:\O\EXCEL.EXE", "Microsoft Excel")
    win.otworz_plik(r"C:\D\raport.csv", "Excel")
    assert w.zdarzenia[0] == ("uruchom", r"C:\O\EXCEL.EXE", r"C:\D\raport.csv")
    assert win.exe_programu("Excel") == r"C:\O\EXCEL.EXE"
    with pytest.raises(win.BladEkranu, match="nie ma programu"):
        win.otworz_plik(r"C:\D\raport.csv", "Nieznany")


def _okno_pliku(w, zapis: bool, pid: int, skutek, **k):
    pole = _pole(w, autoid="1001" if zapis else "1148", **k)
    ok = w.el(n.PRZYCISK, "Zapisz" if zapis else "Otwórz", autoid="1")
    anuluj = w.el(n.PRZYCISK, "Anuluj", autoid="2")
    o = w.okno_z("Plik", "C:\\notepad.exe", "Notatnik", pole, ok, anuluj, klasa="#32770", pid=pid)
    ok.com["skutek"] = lambda: skutek(o, pole)
    anuluj.com["skutek"] = lambda: w.zamknij(o.hwnd)
    return o


def test_wybierz_plik(w):
    with pytest.raises(win.BrakOknaPliku):
        win.wybierz_plik("C:\\a.pdf")
    wybrane = []
    _okno_pliku(w, False, 5, lambda o, pole: (wybrane.append(pole.wartosc), w.zamknij(o.hwnd)), wartosc="dawny.pdf")
    win.wybierz_plik("C:\\żółty raport.pdf")
    assert wybrane == ["C:\\żółty raport.pdf"]
    assert ("znak", "ż") in w.zdarzenia  # klawiszami: tekst ustawiony z zewnątrz okno potrafi zignorować


def test_okno_podmienia_nazwe_w_trakcie_wpisywania(w, monkeypatch):
    """Okno wczytało folder i wstawiło w pole swoją nazwę: raz da się to poprawić, stale podmieniane nic nie wybiera."""
    wybrane, ile = [], [1]
    o = _okno_pliku(w, False, 5, lambda o, pole: (wybrane.append(pole.wartosc), w.zamknij(o.hwnd)))
    pole, prawdziwy_znak = w.korzenie[o.hwnd].com["dzieci"][0], w.znak

    def znak(z):
        prawdziwy_znak(z)
        if z == "f" and ile[0]:
            ile[0] -= 1
            pole.wartosc = "dawna.pdf"

    monkeypatch.setattr(w, "znak", znak)
    win.wybierz_plik("C:\\a.pdf")
    assert wybrane == ["C:\\a.pdf"]
    o = _okno_pliku(w, False, 5, lambda *_: pytest.fail("nie wolno nacisnąć „Otwórz”"))
    pole, ile[0] = w.korzenie[o.hwnd].com["dzieci"][0], 99
    with pytest.raises(win.BladEkranu, match="dawna.pdf"):
        win.wybierz_plik("C:\\a.pdf")
    assert not w.lista  # okno zamknięte


def test_sciezka_nie_trafia_do_innego_okna(w, monkeypatch):
    """Klawiatura została w dokumencie albo na przód wyszło inne okno: ścieżka nie może wpaść w cudzy tekst."""
    dokument = w.el(n.DOKUMENT, "Edytor tekstu")
    _okno_pliku(w, False, 5, lambda *_: pytest.fail("nie wolno nacisnąć „Otwórz”"))
    monkeypatch.setattr(w, "ustaw_fokus", lambda _el: setattr(w, "klawiatura", dokument))
    with pytest.raises(win.BladEkranu, match="nie udało się wpisać"):
        win.wybierz_plik("C:\\a.pdf")
    assert not dokument.wartosc and not [z for z in w.zdarzenia if z[0] == "znak"]


@pytest.fixture
def czas(monkeypatch):
    """Zegar, który idzie razem z czekaniem; kroki to rzeczy, które program robi po drodze."""
    stan = {"t": 0.0, "kroki": []}

    def czekaj(s):
        stan["t"] += s
        for kiedy, co in list(stan["kroki"]):
            if stan["t"] >= kiedy:
                stan["kroki"].remove((kiedy, co))
                co()

    monkeypatch.setattr(win.time, "sleep", czekaj)
    monkeypatch.setattr(win.time, "monotonic", lambda: stan["t"])
    return stan


def test_zapisz_jako_czeka_az_program_naprawde_zapisze(w, czas, tmp_path):
    cel = tmp_path / "a.txt"
    cel.write_text("stare")

    def zapis(o, _pole):
        w.zamknij(o.hwnd)  # okno znika od razu, a plik jest pisany dopiero potem, w dwóch kawałkach
        czas["kroki"] += [
            (czas["t"] + 2, lambda: cel.write_text("nowa ")),
            (czas["t"] + 2.3, lambda: cel.write_text("nowa treść")),
        ]

    _notatnik_z_zapisem(w, zapis)
    win.zapisz_jako("Notatnik", cel, nadpisz=True)
    assert cel.read_text() == "nowa treść"
    _notatnik_z_zapisem(w, lambda o, _pole: w.zamknij(o.hwnd))
    w.zamknij(w.lista[-1].hwnd)
    with pytest.raises(win.BladEkranu, match="się nie zmienił"):
        win.zapisz_jako("Notatnik", cel, nadpisz=True)


def test_udany_zapis_z_nieswieza_data_pliku_to_nie_blad(w, czas, tmp_path):
    """Windows podał datę i rozmiar sprzed zapisu; treść na dysku jest nowa, więc Kamil nie zapisuje drugi raz."""
    cel = tmp_path / "a.txt"
    cel.write_text("stare")
    w.nieswiezy_stan = (1, 5, 1)

    def zapis(o, _pole):
        w.zamknij(o.hwnd)
        czas["kroki"].append((czas["t"] + 2, lambda: cel.write_text("nowe!")))

    _notatnik_z_zapisem(w, zapis)
    assert win.zapisz_jako("Notatnik", cel, nadpisz=True) == cel


@pytest.mark.parametrize(
    ("zajety", "zdanie"), [(False, "nadal stara treść.*pod inną nazwą"), (True, "nie mogę tego potw")]
)
def test_program_mowi_ze_zapisal_a_dysk_nie(w, czas, tmp_path, zajety, zdanie):
    cel = tmp_path / "Oferta żółta.txt"
    cel.write_text("stare")

    def zapis(o, _pole):
        w.zamknij(o.hwnd)
        w.plik_zajety = zajety
        glowne.tytul = "Oferta żółta.txt - Notatnik"

    glowne = _notatnik_z_zapisem(w, zapis)
    with pytest.raises(win.BladEkranu, match=zdanie):
        win.zapisz_jako("Notatnik", cel, nadpisz=True)

    # gwiazdka w tytule: program sam mówi, że nie zapisał
    glowne.tytul = "*Oferta żółta.txt - Notatnik"
    w.plik_zajety = False
    w.po_skrocie = lambda _m, vk: (
        _okno_pliku(w, True, 5, lambda o, _p: w.zamknij(o.hwnd)) if vk == 0x53 and len(w.lista) == 1 else None
    )
    with pytest.raises(win.BladEkranu, match="o co pyta program"):
        win.zapisz_jako("Notatnik", cel, nadpisz=True)


@pytest.mark.parametrize("istnial", [False, True])
def test_program_zapisal_obok_i_kamil_mowi_gdzie(w, czas, tmp_path, istnial):
    """Okno zignorowało ścieżkę i zapisało pod dawną nazwą w swoim folderze; raport ma każdy krok."""
    cel, obok = tmp_path / "Faktury" / "Oferta.txt", tmp_path / "Dokumenty" / "Oferta.txt"
    cel.parent.mkdir()
    obok.parent.mkdir()
    (obok.parent / "Oferta stara.txt").write_text("nie ten")
    if istnial:
        cel.write_text("stare")

    def zapis(o, _pole):
        obok.write_text("nowe")
        w.zamknij(o.hwnd)

    glowne = _notatnik_z_zapisem(w, zapis, wartosc="Oferta.txt")
    glowne.tytul = "Oferta.txt - Notatnik"
    w.foldery = {"dokumenty": obok.parent}
    with pytest.raises(win.BladEkranu, match="nie tam, gdzie trzeba") as e:
        win.zapisz_jako("Notatnik", cel, nadpisz=istnial)
    assert str(obok) in str(e.value) and "Oferta stara" not in str(e.value) and "nie usuwaj" in str(e.value)
    raport = win.diagnostyka()
    assert "pole 'Oferta.txt'" in raport and f"przed „Zapisz” pole {str(cel)!r}" in raport and "zapisane obok" in raport


def test_nazwa_podmieniona_tuz_przed_zapisem(w, monkeypatch, tmp_path):
    """Ostatni odczyt pola jest już po wpisaniu ścieżki: gdy pokazuje co innego, „Zapisz” nie pada."""
    cel = tmp_path / "a.txt"
    cel.write_text("stare")
    _notatnik_z_zapisem(w, lambda *_: pytest.fail("nie wolno nacisnąć „Zapisz”"))
    prawdziwy = w.odcisk_pliku

    def odcisk(plik):
        w.klawiatura.wartosc = "C:\\Umowy\\ważna.txt"
        return prawdziwy(plik)

    monkeypatch.setattr(w, "odcisk_pliku", odcisk)
    with pytest.raises(win.BladEkranu, match="ważna.txt.*nic nie wybrałem ani nie zapisałem"):
        win.zapisz_jako("Notatnik", cel, nadpisz=True)
    assert cel.read_text() == "stare" and len(w.lista) == 1


@pytest.mark.parametrize(
    ("tekst", "tak"),
    [
        ("Oferta.txt już istnieje.", True),
        ("Oferta już istnieje.", True),
        ("*oferta.TXT - Notatnik", True),
        ("Oferta.docx już istnieje.", False),
        ("Oferta.txt.bak już istnieje.", False),
        ("NowaOferta.txt już istnieje.", False),
        ("Oferta2.txt już istnieje.", False),
    ],
)
def test_czy_tekst_mowi_o_tym_pliku(tekst, tak):
    assert win._wspomina(tekst, Path("/x/Oferta.txt")) is tak


def test_folder_z_paska_adresu(w):
    pasek = w.el(50021, "Adres: C:\\Faktury\\2026", autoid="1001")
    o = win.OknoPliku(None, [_pole(w, wartosc="D:\\x\\y.txt"), pasek, w.el(n.PRZYCISK, "Zapisz", autoid="1")])
    assert win._foldery_okna(o) == ["C:\\Faktury\\2026"]


def test_dluga_sciezka():
    assert prawdziwy._dluga_sciezka("C:\\a.txt") == "C:\\a.txt"
    assert prawdziwy._dluga_sciezka("C:\\" + "a" * 260) == "\\\\?\\C:\\" + "a" * 260
    assert prawdziwy._dluga_sciezka("\\\\serwer\\" + "a" * 260) == "\\\\?\\UNC\\serwer\\" + "a" * 260


def test_zwykly_zapis_czeka_na_znikniecie_gwiazdki(w, czas):
    o = w.okno_z("*lista.txt - Notatnik", "C:\\notepad.exe", "Notatnik")
    with pytest.raises(win.BladEkranu, match="niezapisane zmiany"):
        win.zapisz("Notatnik")
    czas["kroki"].append((czas["t"] + 3.5, lambda: setattr(o, "tytul", "lista.txt - Notatnik")))
    win.zapisz("Notatnik")


def _notatnik_z_zapisem(w, skutek, **pole):
    glowne = w.okno_z("bez tytułu - Notatnik", "C:\\notepad.exe", "Notatnik", pid=5)

    def skrot(mody, vk):
        if vk in (0x53, 0x7B) and len(w.lista) == 1:
            _okno_pliku(w, True, 5, skutek, **pole)

    w.po_skrocie = skrot
    return glowne


def test_zapisz_jako(w, tmp_path):
    cel = tmp_path / "żółty.txt"

    def zapis(o, pole):
        assert pole.wartosc == str(cel)
        cel.write_text("treść", "utf-8")
        w.zamknij(o.hwnd)

    _notatnik_z_zapisem(w, zapis)
    assert win.zapisz_jako("Notatnik", cel) == cel
    with pytest.raises(win.BladEkranu, match="już istnieje"):
        win.zapisz_jako("Notatnik", cel)


@pytest.mark.parametrize(
    ("pytanie", "zastapi"),
    [("a.txt już istnieje.", True), ("A już istnieje.", True), ("lista.txt już istnieje.", False), ("", False)],
)
def test_zapisz_jako_gdy_program_pyta_o_zastapienie(w, tmp_path, pytanie, zastapi):
    """„Tak” tylko na pytanie o ten plik (także bez rozszerzenia, gdy Windows je ukrywa)."""
    cel = tmp_path / "a.txt"
    cel.write_text("stare")

    def zapis(o, _pole):
        def tak():
            cel.write_text("nowe")
            w.zamknij(p.hwnd)
            w.zamknij(o.hwnd)

        t = w.el(n.PRZYCISK, "OK", autoid="CommandButton_6")
        t.com["skutek"] = tak
        nie = w.el(n.PRZYCISK, "Nie", autoid="CommandButton_7")
        nie.com["skutek"] = lambda: w.zamknij(p.hwnd)
        p = w.okno_z(
            "Potwierdź",
            "C:\\notepad.exe",
            "Notatnik",
            w.el(n.TEKST, pytanie),
            t,
            nie,
            klasa="#32770",
            pid=5,
            wlasciciel=o.hwnd,
        )

    _notatnik_z_zapisem(w, zapis)
    if zastapi:
        win.zapisz_jako("Notatnik", cel, nadpisz=True)
        assert cel.read_text() == "nowe"
        return
    with pytest.raises(win.BladEkranu, match="nic nie zapisałem"):
        win.zapisz_jako("Notatnik", cel, nadpisz=True)
    assert cel.read_text() == "stare" and len(w.lista) == 1


def test_zwykly_zapis_nowego_pliku_pyta_o_miejsce(w):
    _notatnik_z_zapisem(w, lambda *_: pytest.fail("nie wolno nacisnąć „Zapisz”"))
    with pytest.raises(win.BrakNazwy):
        win.zapisz("Notatnik")
    assert len(w.lista) == 1  # okno zapisu zamknięte


def test_diagnostyka_nie_pada(w):
    w.okno_z("F", "C:\\f.exe", "F", w.el(n.PRZYCISK, "Oblicz"))
    w.monitory = None
    t = win.diagnostyka()
    assert "10.0.26100" in t and "Oblicz" in t


class _Com:
    """Element UI Automation taki, jaki oddaje comtypes: same własności `Cached…`."""

    CachedControlType, CachedName, CachedIsPassword = 50004, "Nabywca", False
    CachedIsOffscreen, CachedIsEnabled = False, True
    CachedAutomationId, CachedClassName, CachedFrameworkId, CachedAccessKey = "326", "Edit", "WinForm", "Alt+N"
    CachedLocalizedControlType, CachedHelpText, CachedProcessId, CachedNativeWindowHandle = "pole", "", 5, 0

    class CachedBoundingRectangle:
        left, top, right, bottom = 10, 20, 110, 40

    def GetCachedPropertyValue(self, nr):  # noqa: N802
        return f"wartość {nr}"

    def GetRuntimeId(self):  # noqa: N802
        return (42, 7)


class COMError(Exception):
    def __init__(self, kod):
        self.hresult, self.text = kod - (1 << 32), ""


@pytest.fixture
def uia(monkeypatch):
    """Prawdziwy odczyt z `windows_system.py` na podstawionym obiekcie automatyzacji."""

    class Uia:
        odpowiedzi: list = []

        def GetFocusedElementBuildCache(self, _z):  # noqa: N802
            o = self.odpowiedzi.pop(0)
            if isinstance(o, Exception):
                raise o
            return o

    class Numery:
        UIA_ValueValuePropertyId = 30045

    monkeypatch.setattr(prawdziwy, "_uia", lambda: (Numery, a, None))
    monkeypatch.setattr(prawdziwy.time, "sleep", lambda _s: None)
    a = Uia()
    return a


def test_prawdziwy_element_trafia_w_swoje_pola(uia):
    e = _Com()
    el = prawdziwy._el(e)
    assert el.com is e and el.okno == 0 and el.id == (42, 7)
    assert (el.nazwa, el.wartosc, el.ramka) == ("Nabywca", "wartość 30045", (10, 20, 100, 20))
    assert (el.autoid, el.klasa, el.framework, el.skrot, el.rodzaj, el.pid) == (
        "326",
        "Edit",
        "WinForm",
        "Alt+N",
        "pole",
        5,
    )
    e.CachedIsPassword = True
    assert prawdziwy._el(e).haslo and prawdziwy._el(e).wartosc == ""


def test_zajety_program_pytamy_jeszcze_raz(uia):
    e = _Com()
    uia.odpowiedzi = [COMError(0x8001010D), None, e]
    assert prawdziwy.element_z_klawiatura().com is e
    uia.odpowiedzi = [COMError(0x8001010D)] * 3
    with pytest.raises(prawdziwy.BladSystemu, match="zajęty"):
        prawdziwy.element_z_klawiatura()
    uia.odpowiedzi = [COMError(0x80040201), e]  # element zniknął: drugi raz nie pytamy
    with pytest.raises(prawdziwy.BladSystemu, match="nie ma"):
        prawdziwy.element_z_klawiatura()


def test_watek_ekranu_nie_czeka_w_nieskonczonosc():
    import threading

    stop = threading.Event()
    with pytest.raises(prawdziwy.BladSystemu, match="nie odpowiedział"):
        prawdziwy.na_watku(stop.wait, 0.05)
    stop.set()
    assert prawdziwy.na_watku(lambda: 7, 5) == 7
    with pytest.raises(ZeroDivisionError):
        prawdziwy.na_watku(lambda: 1 / 0, 5)


def test_rodzaj_programu_z_tylu(w):
    poczta = w.okno_z("Skrzynka", r"C:\Office\OUTLOOK.EXE", "Outlook")
    w.okno_z("Arkusz", r"C:\Office\EXCEL.EXE", "Excel")
    assert win.program_z_przodu()["schematy"] == []
    assert win.program_z_przodu(poczta.pid)["schematy"] == ["mailto"]
