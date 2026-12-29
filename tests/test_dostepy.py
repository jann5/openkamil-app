"""Wspólna droga dla każdego dostępu: zgody Maca, zgody Windowsa, usługi i to, co dojdzie później.

Systemu nie pytamy naprawdę: podmieniamy `_system()` i sprawdzenia, więc testy dają to samo na Macu, Windowsie i Linuksie.
"""

import errno
import json
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from openkamil import czego_brakuje, dostepy, dysk, naprawy, narzedzia
from openkamil.dostepy import Dostep, Stan
from openkamil.dwa_teksty import bez_wskazowek
from openkamil.ekran import dostepy_mac, dostepy_windows, mac_apki
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran import zgody_mac as zm
from openkamil.jezyk_okna import z_przekladem
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa import spoznienie


@pytest.fixture(autouse=True)
def komputer(monkeypatch):
    """Komputer właściciela. Czas nie płynie, a odmowy z innych testów nie zostają."""
    monkeypatch.setattr(dostepy, "_odmowy", {})
    monkeypatch.setattr(zm, "_odmowily", set())
    monkeypatch.setattr(naprawy, "_nie_dziala", set())
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    monkeypatch.setattr(dostepy.time, "sleep", lambda _s: None)


def _praca(osoba="wlasciciel", pozniej=0, **kw):
    """`pozniej`: następne zlecenie tej osoby, tyle minut po teraz."""
    return narzedzia.Praca(
        Gdzie(osoba), kto=f"slack:T:{osoba}", start=datetime.now(UTC) + timedelta(minutes=pozniej), **kw
    )


def _nowa(jest, otwarte=None):
    """Zgoda, o której nikt jeszcze nie słyszał: jeden wpis, bez żadnego kodu obok."""
    return Dostep(
        id="kamera",
        nazwa=z_przekladem("Kamera", "Camera"),
        po_co=z_przekladem("zeskanować dokument", "scan a document"),
        sprawdz=lambda: jest["v"],
        otworz=lambda naprawa: (otwarte if otwarte is not None else []).append(naprawa),
        gdzie=lambda _o: z_przekladem("Ustawienia › Kamera: włącz OpenKamil", "Settings › Camera: turn on OpenKamil"),
        odnow=lambda _o: z_przekladem("Usuń stary wpis i dodaj nowy.", "Remove the old entry and add a new one."),
    )


# --- cztery stany i jedna prośba -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("jest", "odmowil", "mowi", "stan"),
    [
        (True, False, False, Stan.DZIALA),
        (True, True, False, Stan.ODMAWIA),
        (False, False, False, Stan.WYLACZONY),
        (False, False, True, Stan.ODMAWIA),
        (None, False, False, Stan.NIEZNANY),
        (None, True, False, Stan.WYLACZONY),
        (None, True, True, Stan.ODMAWIA),
    ],
)
def test_stan_dostepu(jest, odmowil, mowi, stan):
    d = _nowa({"v": jest})
    if odmowil:
        dostepy.zapisz_odmowe(d)
    assert dostepy.stan(d, mowi_ze_jest=mowi) is stan


def test_przelacznik_wlaczony_po_odmowie_to_dziala():
    jest = {"v": False}
    d = _nowa(jest)
    dostepy.zapisz_odmowe(d)
    jest["v"] = True
    assert dostepy.stan(d) is Stan.DZIALA


def test_nowa_zgoda_ma_cala_droge_z_jednego_wpisu():
    jest, otwarte, wyslane = {"v": False}, [], []
    d = _nowa(jest, otwarte)

    def popros(**kw):
        return dostepy.popros(_praca(postep=wyslane.append), d, sekundy=2, **kw)

    popros()
    assert len(wyslane) == 1 and "Ustawienia › Kamera" in wyslane[0] and otwarte == [False]
    for _ in range(5):  # kolejne zlecenia: cisza, a praca idzie dalej
        t = popros()
        assert "Nie powtarzaj jej" in t and "Zrób teraz wszystko, co się da bez tej zgody" in t
    assert len(wyslane) == 1 and otwarte == [False]
    popros(wlaczona=True)  # „przecież jest włączona”: od razu inna droga, też raz
    assert len(wyslane) == 2 and "Usuń stary wpis" in wyslane[1] and otwarte == [False, True]
    popros(wlaczona=True)
    popros()
    assert len(wyslane) == 2
    jest["v"] = True
    assert "już jest" in popros(wlaczona=True)


def test_naprawa_nie_wraca_w_kolko_gdy_przelacznik_klamie():
    """macOS mówi „jest”, a i tak odmawia: wskazówka raz, potem próba i tylko skutek."""
    d, wyslane = _nowa({"v": True}), []
    for _ in range(4):
        dostepy.zapisz_odmowe(d)
        dostepy.popros(_praca(postep=wyslane.append), d, wlaczona=True, sekundy=0)
    assert len(wyslane) == 1 and "Usuń stary wpis" in wyslane[0]


def test_dostep_ktory_wrocil_i_znow_zginal_to_nowa_sprawa():
    jest, wyslane = {"v": False}, []
    d = _nowa(jest)
    dostepy.popros(_praca(postep=wyslane.append), d, sekundy=0)
    dostepy.dziala(d.id)
    dostepy.popros(_praca(postep=wyslane.append), d, sekundy=0)
    assert len(wyslane) == 2


# --- odmowa w trakcie pracy ------------------------------------------------------------------------------------------
@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(dostepy, "_system", lambda: dostepy_mac)
    monkeypatch.setattr(zm, "stan", lambda _z: None)
    monkeypatch.setattr(ne, "wlaczone", lambda: True)


@pytest.mark.parametrize(
    ("tekst", "zgoda"),
    [
        ("execution error: Not authorized to send Apple events to Mail. (-1743)", zm.AUTOMATYZACJA),
        ("błąd wykonania: Brak uprawnień (-1743)", zm.AUTOMATYZACJA),
        ("osascript is not allowed assistive access. (-25211)", zm.DOSTEPNOSC),
        ("could not create image from display", zm.NAGRYWANIE),
        ("ls: ~/Downloads: Operation not permitted", zm.PLIKI),
        ("cat: ~/Library/Mail/V10/x.emlx: Operation not permitted", zm.DYSK),
        ("cat: /etc/master.passwd: Permission denied", None),
        ("rm: /System/x: Operation not permitted", None),
        ("wszystko dobrze", None),
    ],
)
def test_odmowe_maca_widac_w_tym_co_wypisal_program(mac, tekst, zgoda):
    d = dostepy.odmowa_systemu(tekst)
    assert (d.id if d else None) == zgoda


def test_zwykle_prawa_pliku_to_nie_zgoda_maca(mac):
    plik = str(dostepy_mac.Path.home() / "Documents/a.txt")
    assert dostepy.odmowa_systemu(blad=PermissionError(errno.EPERM, "x", plik)).id == zm.PLIKI
    assert dostepy.odmowa_systemu(blad=PermissionError(errno.EACCES, "x", plik)) is None
    try:
        try:
            raise PermissionError(errno.EPERM, "x", plik)
        except PermissionError as e:
            raise BladPamieci("Nie mogę otworzyć pliku.") from e
    except BladPamieci as e:
        assert dostepy.odmowa_systemu(blad=e).id == zm.PLIKI


@pytest.fixture
def foldery_maca(monkeypatch):
    """Mac, który odmawia każdego chronionego folderu; oddaje listę tych, do których Kamil zajrzał."""
    zajrzal = []

    def scandir(folder):
        zajrzal.append(folder.name)
        raise PermissionError(errno.EPERM, "Operation not permitted", str(folder))

    monkeypatch.setattr(dostepy, "_system", lambda: dostepy_mac)
    monkeypatch.setattr(zm.sys, "platform", "darwin")
    monkeypatch.setattr(zm.os, "scandir", scandir)
    return zajrzal


def test_odmowa_w_jednym_folderze_nie_zaglada_do_innych(foldery_maca):
    """Folder, o który macOS jeszcze nie pytał, pokazałby jego okno i wstrzymał pracę."""
    plik = str(dostepy_mac.Path.home() / "Desktop/oferta.docx")
    d = dostepy.odmowa_systemu(blad=PermissionError(errno.EPERM, "x", plik))
    assert d.id == zm.PLIKI and dostepy.stan(d) is Stan.WYLACZONY
    assert "Pliki i foldery" in dostepy.popros(_praca(), d, ktos=False)
    assert set(foldery_maca) == {"Desktop"}


def test_prosba_o_pliki_bez_odmowy_nigdzie_nie_zaglada(foldery_maca):
    d = dostepy_mac.dostep(zm.PLIKI)
    t = dostepy.popros(_praca(), d, ktos=False)
    assert "Spróbuj od razu" in t and foldery_maca == []


def test_folder_wlaczony_po_odmowie_dziala(foldery_maca, monkeypatch):
    d = dostepy.odmowa_systemu("ls: ~/Downloads: Operation not permitted")
    monkeypatch.setattr(zm, "_wpuszcza", lambda f: f.name == "Downloads")
    assert dostepy.stan(d) is Stan.DZIALA


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(dostepy, "_system", lambda: dostepy_windows)
    monkeypatch.setattr(dostepy_windows, "Path", SimpleNamespace(home=lambda: r"C:\Users\ola"))
    monkeypatch.setattr(dostepy_windows, "_rejestr", lambda *_a: 1)
    monkeypatch.setattr(ne, "wlaczone", lambda: False)


def _odmowa_windows(plik, kod=5):
    e = PermissionError(errno.EACCES, "Odmowa dostępu", plik)
    e.winerror = kod
    return e


def test_windows_foldery_chronione_i_prawa_administratora(windows, monkeypatch):
    dok = r"C:\Users\ola\Documents\oferta.docx"
    assert dostepy.odmowa_systemu(blad=_odmowa_windows(dok)).id == dostepy_windows.FOLDERY
    assert dostepy.odmowa_systemu(blad=_odmowa_windows(r"C:\Windows\x.ini")).id == dostepy_windows.ADMINISTRATOR
    assert dostepy.odmowa_systemu(blad=_odmowa_windows("setup.exe", 740)).id == dostepy_windows.ADMINISTRATOR
    assert dostepy.odmowa_systemu(f"Access to the path '{dok}' is denied.").id == dostepy_windows.FOLDERY
    assert dostepy.odmowa_systemu(blad=_odmowa_windows(r"D:\wspolny\x.docx")) is None
    monkeypatch.setattr(dostepy_windows, "_rejestr", lambda *_a: 0)  # ochrona wyłączona: plik trzyma coś innego
    assert dostepy.odmowa_systemu(blad=_odmowa_windows(dok)) is None


# --- przez prawdziwe narzedzia.wywolaj -------------------------------------------------------------------------------
@pytest.fixture
def narzedzie(monkeypatch):
    """Zwykłe narzędzie, którego wynik ustala test: `daj(blad albo wynik)`."""
    co = {"v": "ok"}

    def wykonaj(_p, _a):
        if callable(co["v"]):
            return co["v"]()
        if isinstance(co["v"], Exception):
            raise co["v"]
        return co["v"]

    n = narzedzia.Narzedzie("proba_dostepu", "Próba.", {}, wykonaj, czyta=True, powtarzalne=True)
    wszystkie = narzedzia._wszystkie
    monkeypatch.setattr(narzedzia, "_wszystkie", lambda: [*wszystkie(), n])

    def wolaj(v, p):
        co["v"] = v
        return narzedzia.wywolaj(p, "proba_dostepu", {})

    return wolaj


def test_odmowa_windowsa_w_dowolnym_narzedziu_ma_droge(windows, narzedzie):
    blad = _odmowa_windows(r"C:\Users\ola\Documents\oferta.docx")
    t, zle = narzedzie(blad, _praca())
    assert zle and "Kontrolowany dostęp do folderu" in t and "Zabezpieczenia Windows" in t and "Zrób resztę" in t
    t, _ = narzedzie(blad, _praca(pozniej=1))
    assert "usuń OpenKamil i dodaj go od nowa" in t  # był proszony, a dalej odmawia
    t, _ = narzedzie(blad, _praca(pozniej=2))
    assert "nie powtarzaj instrukcji" in t and "Zabezpieczenia Windows" not in t


def test_kolega_z_firmy_nie_slyszy_o_zgodach_cudzego_komputera(windows, narzedzie):
    t, _ = narzedzie(_odmowa_windows(r"C:\Users\ola\Documents\oferta.docx"), _praca("KOLEGA"))
    assert "Kontrolowany dostęp" not in t and "Zabezpieczenia" not in t


def test_odmowa_maca_w_dowolnym_narzedziu_ma_droge(mac, narzedzie):
    plik = str(dostepy_mac.Path.home() / "Documents/a.txt")
    t, zle = narzedzie(PermissionError(errno.EPERM, "Operation not permitted", plik), _praca())
    assert zle and "zgoda=pliki" in t and "Najpierw zrób to, co się da bez niej" in t


USLUGI = {
    "poczta": czego_brakuje.POCZTA,
    "notion": czego_brakuje.uslugi("Notion"),
    "wygasle": czego_brakuje.uslugi("Confluence", wygaslo=True),
    "baza": czego_brakuje.BAZA,
    "aplikacja": czego_brakuje.logowania("Fakturownia"),
    "komunikator": czego_brakuje.komunikatora("Microsoft Teams"),
    "przyszla": czego_brakuje.Brak(
        z_przekladem("Drukarka nie jest podłączona.", "The printer isn’t connected."),
        z_przekladem("Podłącz ją w Ustawieniach.", "Connect it in Settings."),
    ),
}


@pytest.mark.parametrize("nazwa", USLUGI)
def test_brak_uslugi_instrukcja_raz_a_potem_tylko_skutek(narzedzie, nazwa):
    brak = USLUGI[nazwa]
    blad = BladPamieci(str(brak.tu().fakt), dla_modelu=brak.dla_modelu, brak=brak)
    p = _praca()
    for _ in range(2):  # w tym samym zleceniu pełny powód jest dalej potrzebny
        t, zle = narzedzie(blad, p)
        assert zle and "Napisz o tym raz" in t and "nie powtarzaj jej" not in t
    t, _ = narzedzie(blad, _praca(pozniej=1))
    assert "nie powtarzaj jej" in t and "zrób resztę zadania" in t and "odłączy i połączy" in t
    t, _ = narzedzie(blad, _praca("KOLEGA", pozniej=1))  # inna osoba jeszcze o tym nie wie
    assert "Napisz o tym raz" in t
    dostepy.dziala_brak(brak)
    t, _ = narzedzie(blad, _praca(pozniej=2))
    assert "Napisz o tym raz" in t


def test_polaczenie_uslugi_od_nowa_zaczyna_od_poczatku(narzedzie):
    brak = czego_brakuje.uslugi("Notion", wygaslo=True)
    blad = BladPamieci("x", dla_modelu=brak.dla_modelu, brak=brak)
    narzedzie(blad, _praca())
    dostepy.dziala("notion", "Notion")
    assert "Napisz o tym raz" in narzedzie(blad, _praca(pozniej=1))[0]


def test_rozlaczona_usluga_to_jedna_sprawa_i_znika_gdy_dziala(narzedzie):
    brak = czego_brakuje.logowania("Fakturownia")

    def odmowa():
        naprawy.zepsute("aplikacja:f")
        raise BladPamieci("x", dla_modelu=brak.dla_modelu, brak=brak)

    assert narzedzie(odmowa, _praca())[0].count("Napisz o tym raz") == 1
    assert "nie powtarzaj jej" in narzedzie(odmowa, _praca(pozniej=1))[0]
    naprawy.sprawne("aplikacja:f")
    assert "Napisz o tym raz" in narzedzie(odmowa, _praca(pozniej=2))[0]


def test_pomylona_skrzynka_i_zwykly_blad_to_nie_brak_dostepu(narzedzie):
    for blad in (BladPamieci("x", brak=czego_brakuje.INNA_SKRZYNKA), BladPamieci("Zły numer."), ValueError("x")):
        t, zle = narzedzie(blad, _praca())
        assert zle and "Napisz o tym raz" not in t and "instrukcję" not in t
    assert narzedzie("ok", _praca()) == ("ok", False)


def test_czesciowy_wynik_zostaje_a_obraz_nie_ginie(narzedzie):
    def czesc():
        dostepy.zglos("pliki")
        return "Trzy z czterech folderów.", b"png"

    (tekst, obraz), zle = narzedzie(czesc, _praca())
    assert not zle and tekst.startswith("Trzy z czterech folderów.") and "Napisz o tym raz" in tekst and obraz == b"png"


@pytest.mark.parametrize("modul", ["openkamil.wiedza.uslugi", "openkamil.bazy.narzedzia_baz"])
def test_wylaczone_narzedzie_wywolane_po_nazwie(monkeypatch, modul):
    def wlaczone():
        return False

    wlaczone.__module__ = modul
    n = narzedzia.Narzedzie("proba_wylaczona", "Próba.", {}, lambda _p, _a: "ok", wlaczone=wlaczone)
    wszystkie = narzedzia._wszystkie
    monkeypatch.setattr(narzedzia, "_wszystkie", lambda: [*wszystkie(), n])
    fakt = str(czego_brakuje.modulu(modul).tu().fakt)
    t, zle = narzedzia.wywolaj(_praca(), n.nazwa, {})
    assert zle and fakt in t and "Napisz o tym raz" in t
    t, _ = narzedzia.wywolaj(_praca(pozniej=1), n.nazwa, {})
    assert fakt in t and "nie powtarzaj jej" in t
    t, _ = narzedzia.wywolaj(_praca(pozniej=2), "narzedzia_szukaj", {"zapytanie": "proba_wylaczona"})
    assert "Jak włączyć proba_wylaczona, ta osoba już od Ciebie wie" in t


def test_samo_szukanie_narzedzi_nie_liczy_sie_za_prosbe():
    for minuta in range(3):
        t, _ = narzedzia.wywolaj(_praca(pozniej=minuta), "narzedzia_szukaj", {"zapytanie": "baza zapytanie sql"})
        assert "już od Ciebie wie" not in t


def test_karta_z_prosba_o_mozliwosc_liczy_sie_za_instrukcje():
    brak = czego_brakuje.BAZA
    dostepy.poproszony(_praca(), brak)
    assert dostepy.juz_wie(_praca(pozniej=1), brak) and not dostepy.juz_wie(_praca("KOLEGA", pozniej=1), brak)


def test_dzialajace_narzedzie_z_katalogu_czysci_brak(monkeypatch):
    def wlaczone():
        return True

    wlaczone.__module__ = "openkamil.bazy.narzedzia_baz"
    n = narzedzia.Narzedzie("proba_z_katalogu", "Próba.", {}, lambda _p, _a: "ok", wlaczone=wlaczone, w_katalogu=True)
    wszystkie = narzedzia._wszystkie
    monkeypatch.setattr(narzedzia, "_wszystkie", lambda: [*wszystkie(), n])
    dostepy.poproszony(_praca(), czego_brakuje.BAZA)
    assert narzedzia.wywolaj(_praca(), "narzedzia_wywolaj", {"nazwa": n.nazwa, "argumenty": {}}) == ("ok", False)
    assert not dostepy.juz_wie(_praca(pozniej=1), czego_brakuje.BAZA)


@pytest.mark.parametrize("wciecie", [None, 2])
def test_wynik_w_jsonie_zostaje_jsonem(wciecie):
    """Dopisek o dostępie doklejony za klamrą psułby wynik każdemu programowi, który go czyta."""
    r = dostepy.do_wyniku(json.dumps({"wyniki": ["ą"]}, indent=wciecie), ' Powiedz "raz".')
    assert json.loads(r) == {"wyniki": ["ą"], "dostep": 'Powiedz "raz".'}
    for zwykly in ("{}", "{nie json}", "tekst", '[{"a": 1}]'):
        assert dostepy.do_wyniku(zwykly, " Raz.") == f"{zwykly}\nRaz."
    assert dostepy.do_wyniku(("opis", b"png"), " Raz.") == ("opis\nRaz.", b"png")
    assert dostepy.do_wyniku("tekst", "") == "tekst"


# --- aktualizacja, która zabrała zgody: plik zapisuje aplikacja (desktop/slady-zgod.js) ------------------------------
MACA = list(zm.ZGODY)


def _po_aktualizacji(zgody, *, staly=True, od=None):
    dostepy._plik_aktualizacji().parent.mkdir(parents=True, exist_ok=True)
    od = datetime.now(UTC).timestamp() - 60 if od is None else od
    dostepy._plik_aktualizacji().write_text(json.dumps({"zgody": zgody, "staly": staly, "od": od}), encoding="utf-8")


@pytest.fixture
def brak(mac, monkeypatch):
    monkeypatch.setattr(zm, "stan", lambda _z: False)
    monkeypatch.setattr(zm, "popros_systemowo", lambda _z: None)
    monkeypatch.setattr(zm, "otworz_ustawienia", lambda *_a: None)


def _pros(zgoda, wyslane, **kw):
    return dostepy.popros(_praca(postep=wyslane.append), dostepy_mac.dostep(zgoda), sekundy=0, **kw)


@pytest.mark.parametrize("zgoda", MACA)
def test_uzywal_zgody_przed_aktualizacja_slyszy_prawde_raz(brak, zgoda):
    _po_aktualizacji({zgoda: "byla"})
    fakt = "Po tej aktualizacji OpenKamil Mac potrzebuje tej zgody jeszcze raz, choć była już dana, przy następnych już nie."
    # Karta dla człowieka gubi zdania z nazwami narzędzi, a to o aktualizacji na niej zostaje.
    assert fakt in bez_wskazowek(str(ne.brak_zgody(zgoda)), [dostepy.NARZEDZIE])
    wyslane = []
    _pros(zgoda, wyslane)
    assert len(wyslane) == 1 and wyslane[0].startswith(fakt)
    assert "wpis po poprzedniej wersji" in wyslane[0] and dostepy_mac._STARA not in wyslane[0]
    dostepy._odmowy.clear()  # ponowne uruchomienie: zostaje tylko to, co na dysku
    assert "Nie powtarzaj jej" in _pros(zgoda, wyslane) and len(wyslane) == 1
    en = dostepy.prosba(dostepy_mac.dostep(zgoda)).en
    assert (
        en.startswith("After this OpenKamil update the Mac needs this permission once more")
        and "previous version" in en
    )


@pytest.mark.parametrize("zgoda", MACA)
def test_nie_wiadomo_czy_uzywal_prosba_od_razu_mowi_o_aktualizacji(brak, zgoda):
    _po_aktualizacji({zgoda: "moze"})
    fakt = "Jeśli OpenKamil miał już tę zgodę, to po aktualizacji Mac potrzebuje jej jeszcze raz"
    assert fakt in str(ne.brak_zgody(zgoda))
    wyslane = []
    _pros(zgoda, wyslane)
    _pros(zgoda, wyslane)
    assert len(wyslane) == 1 and wyslane[0].startswith(fakt) and "choć była już dana" not in wyslane[0]


@pytest.mark.parametrize("zgoda", MACA)
def test_nie_uzywal_wiec_prosba_jest_zwykla(brak, zgoda):
    _po_aktualizacji({})
    wyslane = []
    _pros(zgoda, wyslane)
    assert wyslane[0].startswith("Żeby ") and "aktualizac" not in wyslane[0] + str(ne.brak_zgody(zgoda))
    assert "poprzedniej wersji" not in wyslane[0]


def test_bez_stalego_podpisu_kamil_nie_obiecuje_ze_to_ostatni_raz(brak):
    _po_aktualizacji({zm.NAGRYWANIE: "byla", zm.KALENDARZ: "moze"}, staly=False)
    for zgoda in (zm.NAGRYWANIE, zm.KALENDARZ):
        t = dostepy.prosba(dostepy_mac.dostep(zgoda))
        assert "jeszcze raz" in t and "przy następnych" not in t and "later ones" not in t.en


def test_prosba_sprzed_aktualizacji_nie_ucisza_nowej_a_inne_zgody_bez_zmian(brak):
    wyslane = []
    _pros(zm.NAGRYWANIE, wyslane)
    _pros(zm.KONTAKTY, wyslane)
    _po_aktualizacji({zm.NAGRYWANIE: "byla"}, od=datetime.now(UTC).timestamp() + 0.001)
    dostepy.time.sleep(0)
    while datetime.now(UTC).timestamp() <= dostepy._aktualizacja()["od"]:
        pass
    for zgoda in (zm.NAGRYWANIE, zm.KONTAKTY, zm.NAGRYWANIE):
        _pros(zgoda, wyslane)
    assert len(wyslane) == 3 and wyslane[2].startswith("Po tej aktualizacji")


@pytest.mark.skipif(sys.platform == "win32", reason="zgody macOS po aktualizacji; na Windowsie ich nie ma")
def test_zgoda_ktora_dziala_konczy_sprawe_aktualizacji(brak, monkeypatch):
    _po_aktualizacji({zm.NAGRYWANIE: "byla", zm.KALENDARZ: "byla", zm.PLIKI: "moze", zm.DYSK: "moze"})
    monkeypatch.setattr(zm, "stan", lambda z: z == zm.NAGRYWANIE)
    ne._wymagaj(zm.NAGRYWANIE)
    monkeypatch.setattr(mac_apki.zm, "jxa", lambda *_a, **_kw: "{}")
    mac_apki._uruchom("", {}, zm.KALENDARZ)
    assert dostepy._aktualizacja()["zgody"] == {zm.PLIKI: "moze", zm.DYSK: "moze"}
    assert dostepy._aktualizacja()["staly"] is True
    monkeypatch.setattr(zm, "stan", lambda _z: False)
    assert "aktualizac" not in str(ne.brak_zgody(zm.NAGRYWANIE))  # wyłączona później: to już nowa sprawa


@pytest.mark.skipif(sys.platform == "win32", reason="zgody macOS po aktualizacji; na Windowsie ich nie ma")
def test_foldery_po_aktualizacji(brak, monkeypatch, tmp_path):
    _po_aktualizacji({zm.PLIKI: "moze"})
    for n in dysk.CHRONIONE:
        (tmp_path / n).mkdir()
    monkeypatch.setattr(dysk.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(dysk, "_bez_zgody", lambda k: k.name == "Desktop")
    assert "po aktualizacji Mac potrzebuje jej jeszcze raz" in dysk.opis_zgody(dysk.zablokowane([tmp_path]))
    monkeypatch.setattr(dysk, "_bez_zgody", lambda _k: False)
    dysk.zablokowane([tmp_path / "nic"])  # nic nie sprawdzono, więc nic nie wiadomo
    assert dostepy.po_aktualizacji(zm.PLIKI) == "moze"
    assert dysk.zablokowane([tmp_path]) == [] and dostepy.po_aktualizacji(zm.PLIKI) is None


def test_odmowa_u_pomocnika_i_bez_ekranu_tez_mowi_o_aktualizacji(brak, monkeypatch):
    _po_aktualizacji({zm.DYSK: "byla"})
    d = dostepy_mac.dostep(zm.DYSK)
    assert "Po tej aktualizacji" in dostepy.po_odmowie(_praca(pomocnik=True), d)
    monkeypatch.setattr(ne, "wlaczone", lambda: False)
    assert "Po tej aktualizacji" in dostepy.po_odmowie(_praca(), d)


@pytest.mark.parametrize("tresc", ["", "[]", '{"zgody": []}', '{"zgody": {"nagrywanie": "co innego"}, "od": "x"}'])
def test_zepsuty_plik_aktualizacji_niczego_nie_zmienia(brak, tresc):
    dostepy._plik_aktualizacji().parent.mkdir(parents=True, exist_ok=True)
    dostepy._plik_aktualizacji().write_text(tresc, encoding="utf-8")
    wyslane = []
    _pros(zm.NAGRYWANIE, wyslane)
    assert wyslane[0].startswith("Żeby ")
