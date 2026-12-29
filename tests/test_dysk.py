import errno
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import config, dysk, dysk_windows, narzedzia, pliki, szkice
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce


@pytest.fixture
def mac(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    migruj()
    root = tmp_path / "Dokumenty"
    root.mkdir()
    (root / "Rok").mkdir()
    (root / "Rok" / "Faktura.csv").write_text("koszt;kwota\nTaxi;45")
    cfg = config.ustawienia().katalog_danych / "foldery-mac.json"
    cfg.write_text(json.dumps([str(root)]))
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T", autor="U"),
        kto="slack:T:U",
        miejsce=Miejsce("slack", "T", "C", "1"),
        slowa=("przenieś fakturę",),
    )
    return root, p, cfg


def call(p, tool, **args):
    if tool == "lista":  # dysk_lista jest wprost: od niego Kamil wie, co widzi na Macu
        return narzedzia.wywolaj(p, "dysk_lista", args)
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_" + tool, "argumenty": args})


def test_lista_i_import(mac):
    root, p, _ = mac
    assert str(root) in json.loads(call(p, "lista")[0])["foldery"]
    f = root / "Rok" / "Faktura.csv"
    assert str(f) in [w["sciezka"] for w in json.loads(call(p, "lista", folder=str(root), szukaj="FAKT")[0])["wyniki"]]
    assert "Taxi" in call(p, "otworz", plik=str(f))[0]
    assert not call(p, "otworz", plik=str(f), importuj=True)[1]
    assert (p.katalog_wynikow() / f.name).read_bytes() == f.read_bytes()
    assert not p.pliki


def test_pelna_sciezka_w_kazdym_narzedziu_od_plikow(mac):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    (root / "Faktura.csv").write_text("koszt;kwota\nHotel;300")
    assert "Taxi" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(f)})[0]
    # plik o tej samej nazwie z innego folderu to inny plik, a nie kopia, która już jest w zleceniu
    assert "Hotel" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(root / "Faktura.csv")})[0]
    # tak samo w narzędziach, które biorą listę, wzór, logo albo załącznik: wszystkie szukają pliku tą drogą
    kopia = pliki.znajdz(str(f), p.katalogi())
    assert kopia.parent == p.katalog_wynikow()
    assert "Taxi" in kopia.read_text()
    assert not p.pliki  # do wątku nic nie poszło
    assert f.read_text() == "koszt;kwota\nTaxi;45"


def test_plik_z_dawnej_wiadomosci_i_plik_z_dysku_w_jednym_zleceniu(mac, tmp_path):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    p.dawne = tmp_path / "dawne"
    p.dawne.mkdir()
    (p.dawne / "ceny.csv").write_text("usluga;cena\nTransport;120")
    # ta sama nazwa w dawnej wiadomości i na dysku: sama nazwa to plik z rozmowy, pełna ścieżka to plik z dysku
    (p.dawne / "Faktura.csv").write_text("koszt;kwota\nParking;15")
    assert "Parking" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "Faktura.csv"})[0]
    for _ in range(2):  # po wzięciu pliku z dysku dawny plik dalej jest pod ręką i na odwrót
        assert "Transport" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "ceny.csv"})[0]
        assert "Taxi" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(f)})[0]
    assert (p.dawne / "Faktura.csv").read_text() == "koszt;kwota\nParking;15"
    assert f.read_text() == "koszt;kwota\nTaxi;45"
    assert not p.pliki  # samo czytanie niczego nie oddaje


def test_pelna_sciezka_bez_dostepu_i_z_programu(mac):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    (p.katalog_wynikow() / "raport.txt").write_text("z programu")
    # ścieżka z piaskownicy: liczy się nazwa pliku zlecenia
    assert "z programu" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "/private/var/x/do_watku/raport.txt"})[0]
    wynik, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(root / "nie ma.csv")})
    assert blad
    assert "raport.txt" in wynik
    obcy = narzedzia.Praca(Gdzie("slack:T:X", "slack:T", autor="X"), kto="slack:T:X", miejsce=p.miejsce)
    wynik, blad = narzedzia.wywolaj(obcy, "plik_czytaj", {"nazwa": str(f)})
    assert blad
    assert "właściciela" in wynik
    assert "Taxi" not in wynik


def test_sciezka_do_folderu_nie_bierze_go_po_cichu(mac):
    root, p, _ = mac
    wynik, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(root / "Rok")})
    assert blad and "To folder" in wynik and "importuj=true" in wynik
    assert not (p.katalog_wynikow() / "Faktura.csv").exists() and not p.z_dysku


def test_pomylona_nazwa_pola(mac):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    assert "Taxi" in call(p, "otworz", sciezka=str(f))[0]
    wynik, blad = call(p, "otworz", uwaga="nie wysyłaj")  # inne znaczenie: nie zgadujemy, mówimy, jakie są pola
    assert blad
    assert "brakuje argumentu „plik”" in wynik
    assert "plik (wymagane), importuj" in wynik


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("op", ["przenies", "kopiuj", "folder", "zapisz"])
def test_karta(mac, op):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    cel = root / "Nowa"
    if op == "zapisz":
        (p.katalog_wynikow() / "raport.txt").write_text("gotowy")
    wynik, blad = call(
        p,
        "zmien",
        akcja=op,
        plik="raport.txt" if op == "zapisz" else str(f),
        cel=str(cel),
        zgoda_czlowieka="przenieś fakturę",
    )
    assert not blad and "czeka" in wynik
    assert not cel.exists()
    i = p.szkice[0]
    assert not szkice.zatwierdz(i, "slack:T:INNY").ok
    assert szkice.zatwierdz(i, p.kto).ok
    assert not szkice.zatwierdz(i, p.kto).ok
    assert f.exists() == (op != "przenies")
    if op == "folder":
        assert cel.is_dir()
    else:
        assert cel.read_text() == ("gotowy" if op == "zapisz" else "koszt;kwota\nTaxi;45")


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("wariant", ["zmiana", "kolizja", "cofniecie", "link"])
def test_ponowna_weryfikacja(mac, wariant):
    root, p, cfg = mac
    f = root / "Rok" / "Faktura.csv"
    cel = root / "kopia.csv"
    call(p, "zmien", akcja="przenies", plik=str(f), cel=str(cel))
    if wariant == "zmiana":
        f.write_text("nowa")
    if wariant == "kolizja":
        cel.write_text("inna")
    if wariant == "cofniecie":
        cfg.write_text("[]")
    if wariant == "link":
        f.unlink()
        f.symlink_to(cfg)
    assert not szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert f.exists()
    assert cel.read_text() == "inna" if wariant == "kolizja" else not cel.exists()


def test_granice(mac):
    root, p, cfg = mac
    (root / "link.txt").symlink_to(cfg)
    for f in [cfg, root / "link.txt", root / ".env", root / ".." / "inne.txt"]:
        assert call(p, "otworz", plik=str(f))[1]
    for osoba in [
        narzedzia.Praca(Gdzie("slack:T:INNY")),
        narzedzia.Praca(Gdzie(), przeglad=True),
        narzedzia.Praca(Gdzie(), zapis=False),
    ]:
        assert str(root) not in call(osoba, "lista")[0]


def test_nie_zastapi_istniejacego_celu(mac):
    from openkamil.dysk import przenies_bez_nadpisania

    root, _, _ = mac
    a, b = root / "a.txt", root / "b.txt"
    a.write_text("A")
    b.write_text("B")
    with pytest.raises(FileExistsError):
        przenies_bez_nadpisania(a, b)
    assert a.read_text() == "A" and b.read_text() == "B"


@pytest.mark.usefixtures("najpierw_karta")
def test_dom(mac, monkeypatch):
    root, p, cfg = mac
    dom = root.parent / "Dom"
    dom.mkdir()
    cfg.write_text(json.dumps([str(root), str(dom)]))
    ustawienia = "Library"
    if sys.platform == "win32":  # tym, czym na Macu jest ~/Library, na Windowsie są foldery ustawień w AppData
        ustawienia = "AppData/Roaming"
        monkeypatch.setenv("APPDATA", str(dom / "AppData" / "Roaming"))
    for n in ("Desktop", "Downloads", ustawienia, ".ssh"):
        (dom / n).mkdir(parents=True)
        (dom / n / "przyklad.txt").write_text("dane")
    wyniki = json.loads(call(p, "lista", folder=str(dom), szukaj="przyklad")[0])
    assert len(wyniki["wyniki"]) == 2
    for n in (ustawienia, ".ssh"):
        assert call(p, "otworz", plik=str(dom / n / "przyklad.txt"))[1]
    f = dom / "Downloads" / "przyklad.txt"
    assert call(p, "otworz", plik=str(f))[0] == "dane"
    call(p, "zmien", akcja="przenies", plik=str(f), cel=str(root / "cel.txt"))
    cfg.write_text(json.dumps([str(root)]))
    assert call(p, "otworz", plik=str(f))[1]
    assert not szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert f.exists() and not (root / "cel.txt").exists()
    assert "Taxi" in call(p, "otworz", plik=str(root / "Rok" / "Faktura.csv"))[0]


def test_odmowa_systemu(mac, monkeypatch):
    from openkamil import dysk

    root, p, _ = mac
    walk = dysk.os.walk

    def brak(folder, onerror):
        onerror(PermissionError(13, "odmowa", str(root / "Prywatne")))
        yield from walk(folder, onerror=onerror)

    monkeypatch.setattr(dysk.os, "walk", brak)
    r = json.loads(call(p, "lista", folder=str(root), szukaj="faktura")[0])
    assert r["pominiete_foldery"] == 1 and len(r["wyniki"]) == 1


def test_bez_folderow_mowi_co_kliknac(mac):
    _, p, cfg = mac
    cfg.write_text("[]")
    wynik, blad = call(p, "lista")
    assert not blad
    assert "nie udostępnił" in wynik
    if sys.platform == "win32":
        assert "Pliki na komputerze" in wynik and "Macu" not in wynik
    else:
        assert "Pliki na Macu" in wynik and "Folder domowy i podfoldery" in wynik


@pytest.mark.skipif(sys.platform == "win32", reason="zgoda na Biurko i Dokumenty to zabezpieczenie macOS")
def test_macos_bez_zgody_na_biurko(mac, tmp_path, monkeypatch):
    from openkamil import dysk

    _, p, cfg = mac
    dom = tmp_path / "dom"
    biurko = dom / "Desktop"
    (dom / "Documents").mkdir(parents=True)
    biurko.mkdir()
    (biurko / "raport.docx").write_bytes(b"x")
    (dom / "Documents" / "umowa.pdf").write_bytes(b"x")
    cfg.write_text(json.dumps([str(dom)]))
    monkeypatch.setattr(dysk.Path, "home", classmethod(lambda cls: dom))
    scandir = dysk.os.scandir

    def tcc(k):  # tak odmawia macOS bez zgody w Prywatność i ochrona › Pliki i foldery
        if str(k) == str(biurko):
            raise PermissionError(1, "Operation not permitted", str(k))
        return scandir(k)

    monkeypatch.setattr(dysk.os, "scandir", tcc)
    r = json.loads(call(p, "lista")[0])
    assert r["foldery"] == [str(dom)] and r["bez_zgody_macos"] == [str(biurko)]
    assert "Biurko" in r["co_dalej"] and "Prywatność i ochrona › Pliki i foldery › OpenKamil" in r["co_dalej"]
    assert "Dokumenty" not in r["co_dalej"]

    walk = dysk.os.walk

    def walk_tcc(folder, onerror):
        for k, d, f in walk(folder, onerror=onerror):
            if str(biurko) in [str(Path(k) / n) for n in d]:
                onerror(PermissionError(1, "Operation not permitted", str(biurko)))
                d.remove("Desktop")
            yield k, d, f

    monkeypatch.setattr(dysk.os, "walk", walk_tcc)
    s = json.loads(call(p, "lista", folder=str(dom), szukaj="umowa")[0])
    assert [w["sciezka"] for w in s["wyniki"]] == [str(dom / "Documents" / "umowa.pdf")]
    assert s["bez_zgody_macos"] == [str(biurko)] and "Biurko" in s["co_dalej"]

    wynik, blad = call(p, "lista", folder=str(biurko))
    assert not blad and "Biurko" in wynik and "Ustawienia systemowe" in wynik


def test_dysk_lista_wprost_i_komputer_wskazuje_na_niego(mac):
    _, p, _ = mac
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "dysk_lista")
    assert not n.w_katalogu
    for nazwa in ("kod_uruchom", "powloka_uruchom"):
        assert "dysk_lista" in next(x for x in narzedzia.NARZEDZIA if x.nazwa == nazwa).opis


@pytest.fixture
def kosz(mac, tmp_path, monkeypatch):
    from openkamil import dysk

    k = tmp_path / "Kosz"
    k.mkdir()
    monkeypatch.setattr(dysk, "kosz", lambda: k)
    if sys.platform == "win32":  # prawdziwy Kosz sprawdza tests/windows; tu liczy się, że plik trafia do Kosza

        def do_kosza(p):
            os.rename(p, k / p.name)
            return k / p.name

        monkeypatch.setattr(dysk_windows, "ma_kosz", lambda _p: True)
        monkeypatch.setattr(dysk_windows, "do_kosza", do_kosza)
    return k


@pytest.mark.usefixtures("najpierw_karta")
def test_usuniecie_idzie_do_kosza_z_karta_i_da_sie_przywrocic(mac, kosz):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    wynik, blad = call(p, "zmien", akcja="usun", plik=str(f), zgoda_czlowieka="przenieś fakturę")
    assert not blad and "czeka" in wynik
    assert f.exists()  # do kliknięcia nic się nie dzieje
    karta = szkice.szkic(p.szkice[0])
    assert "Do Kosza" in karta.podglad and "przywrócić" in karta.podglad
    assert not szkice.zatwierdz(karta.id, "slack:T:INNY").ok
    odp = szkice.zatwierdz(karta.id, p.kto)
    assert odp.ok and "Kosza" in odp.tekst
    assert not f.exists()
    assert (kosz / "Faktura.csv").read_text() == "koszt;kwota\nTaxi;45"  # nic nie skasowane na stałe


def test_usuniecie_folderu_i_zmiana_przed_klikiem_i_cos_poza_zakresem(mac, kosz):
    root, p, _ = mac
    call(p, "zmien", akcja="usun", plik=str(root / "Rok"))
    (root / "Rok" / "Nowy.txt").write_text("x")  # zawartość się zmieniła, ale folder usuwa się w całości
    assert szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert not (root / "Rok").exists() and (kosz / "Rok" / "Faktura.csv").exists()
    # Cały udostępniony folder i ścieżki poza zakresem odpadają z podpowiedzią, co zrobić.
    for cel in (root, root.parent / "obce.txt", root / ".env"):
        wynik, blad = call(p, "zmien", akcja="usun", plik=str(cel))
        assert blad and wynik


@pytest.mark.usefixtures("najpierw_karta")
def test_usuniecie_pliku_zmienionego_po_podgladzie_nie_rusza_go(mac, kosz):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    call(p, "zmien", akcja="usun", plik=str(f))
    f.write_text("nowa wersja")
    assert not szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert f.read_text() == "nowa wersja" and not list(kosz.iterdir())


@pytest.mark.usefixtures("najpierw_karta")
def test_nadpisanie_odkłada_stary_plik_do_kosza(mac, kosz):
    root, p, _ = mac
    zrodlo, cel = root / "nowy.csv", root / "Rok" / "Faktura.csv"
    zrodlo.write_text("nowa treść")
    # Zwykłe kopiowanie na istniejący cel nadal odmawia i mówi, co zrobić.
    wynik, blad = call(p, "zmien", akcja="kopiuj", plik=str(zrodlo), cel=str(cel))
    assert blad and "nadpisz" in wynik
    wynik, blad = call(p, "zmien", akcja="nadpisz", plik=str(zrodlo), cel=str(cel))
    assert not blad and "czeka" in wynik
    karta = szkice.szkic(p.szkice[0])
    assert "Poprzednia wersja trafi do Kosza" in karta.podglad
    assert cel.read_text() == "koszt;kwota\nTaxi;45"  # do kliknięcia bez zmian
    assert szkice.zatwierdz(karta.id, p.kto).ok
    assert cel.read_text() == "nowa treść" and zrodlo.exists()
    assert (kosz / "Faktura.csv").read_text() == "koszt;kwota\nTaxi;45"


@pytest.mark.usefixtures("najpierw_karta")
def test_nadpisanie_bez_istniejacego_celu_i_gdy_cel_zmienil_sie(mac, kosz):
    root, p, _ = mac
    zrodlo, cel = root / "nowy.csv", root / "Rok" / "Faktura.csv"
    zrodlo.write_text("nowa treść")
    wynik, blad = call(p, "zmien", akcja="nadpisz", plik=str(zrodlo), cel=str(root / "nie-ma.csv"))
    assert blad and "kopiuj" in wynik
    call(p, "zmien", akcja="nadpisz", plik=str(zrodlo), cel=str(cel))
    cel.write_text("ktoś zmienił w międzyczasie")
    assert not szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert cel.read_text() == "ktoś zmienił w międzyczasie" and not list(kosz.iterdir())


def _nadpisanie(mac):
    root, p, _ = mac
    zrodlo, cel = root / "nowy.csv", root / "Rok" / "Faktura.csv"
    zrodlo.write_text("nowa treść")
    call(p, "zmien", akcja="nadpisz", plik=str(zrodlo), cel=str(cel))
    return p, cel, cel.read_text()


def _odmawia_w(monkeypatch, gdzie, cel, *, tylko: str = ""):
    """Wkładanie pliku na miejsce `cel` się nie udaje (np. trzyma je inny program)."""
    prawdziwe = getattr(gdzie[0], gdzie[1])

    def odmowa(skad, dokad, *a, **k):
        if Path(dokad) == cel and Path(skad).name.endswith(tylko):
            raise PermissionError(13, "zajęte")
        return prawdziwe(skad, dokad, *a, **k)

    monkeypatch.setattr(*gdzie, odmowa)


@pytest.mark.usefixtures("najpierw_karta")
def test_nadpisanie_przy_pelnym_dysku_nie_rusza_starego_pliku(mac, kosz, monkeypatch):
    p, cel, stara = _nadpisanie(mac)
    byl_na_miejscu = []

    def pelny(*_a, **_k):
        byl_na_miejscu.append(cel.exists())
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(dysk.shutil, "copyfileobj", pelny)
    odp = szkice.zatwierdz(p.szkice[0], p.kto)
    assert not odp.ok and "bez zmian" in odp.tekst and "nie ma miejsca" in odp.tekst
    assert byl_na_miejscu == [True] and cel.read_text() == stara
    assert not list(kosz.iterdir()) and [f.name for f in cel.parent.iterdir()] == [cel.name]


@pytest.mark.usefixtures("najpierw_karta")
def test_nadpisanie_nieudane_po_odlozeniu_starego_przywraca_go(mac, kosz, monkeypatch):
    p, cel, stara = _nadpisanie(mac)
    _odmawia_w(monkeypatch, (dysk, "przenies_bez_nadpisania"), cel, tylko=".nowe")
    odp = szkice.zatwierdz(p.szkice[0], p.kto)
    assert not odp.ok and "wrócił na miejsce" in odp.tekst
    assert cel.read_text() == stara and not list(kosz.iterdir())
    assert [f.name for f in cel.parent.iterdir()] == [cel.name]


@pytest.mark.usefixtures("najpierw_karta")
def test_nadpisanie_gdy_stary_nie_wraca_mowi_gdzie_jest_i_cofniecie_go_oddaje(mac, kosz, monkeypatch):
    p, cel, stara = _nadpisanie(mac)
    with monkeypatch.context() as m:
        _odmawia_w(m, (dysk, "przenies_bez_nadpisania"), cel)
        _odmawia_w(m, (os, "replace"), cel)
        odp = szkice.zatwierdz(p.szkice[0], p.kto)
    assert not odp.ok and "w Koszu jako „Faktura.csv”" in odp.tekst and "cofnij" in odp.tekst
    assert not cel.exists() and (kosz / "Faktura.csv").read_text() == stara
    wynik, blad = call(p, "cofnij")
    assert not blad and "cofnięte w całości" in wynik
    assert cel.read_text() == stara


@pytest.mark.usefixtures("najpierw_karta")
def test_nadpisanie_bez_znanej_nazwy_w_koszu_nie_obiecuje_cofniecia(mac, kosz, monkeypatch):
    p, cel, _ = _nadpisanie(mac)
    prawdziwe = dysk.do_kosza
    monkeypatch.setattr(dysk, "do_kosza", lambda f: prawdziwe(f) and None)
    odp = szkice.zatwierdz(p.szkice[0], p.kto)
    assert odp.ok and "cofnę" not in odp.tekst
    wynik, _ = call(p, "cofnij")
    assert "ręcznie" in wynik
    assert cel.read_text() == "nowa treść"  # nowej nie wyrzucamy, skoro starej nie umiemy oddać


@pytest.mark.usefixtures("najpierw_karta")
def test_nieudane_cofniecie_nadpisania_mowi_gdzie_jest_stary_plik(mac, kosz):
    p, cel, _ = _nadpisanie(mac)
    assert szkice.zatwierdz(p.szkice[0], p.kto).ok
    cel.write_text("dopisane po zmianie")
    wynik, _ = call(p, "cofnij")
    assert "poprzedni plik nadal jest w Koszu jako „Faktura.csv”" in wynik
    assert cel.read_text() == "dopisane po zmianie"


@pytest.mark.usefixtures("najpierw_karta")
def test_nadpisanie_bez_kosza_nie_mowi_ze_stary_plik_jest_w_koszu(mac, kosz, monkeypatch):
    root = mac[0]
    p, cel, _ = _nadpisanie(mac)

    def obok(f):
        (root / dysk.ODLOZONE).mkdir()
        os.rename(f, root / dysk.ODLOZONE / f.name)
        return root / dysk.ODLOZONE / f.name

    monkeypatch.setattr(dysk, "do_kosza", obok)
    odp = szkice.zatwierdz(p.szkice[0], p.kto)
    assert odp.ok and "w folderze „Usunięte przez Kamila”" in odp.tekst
    assert "jest w Koszu" not in odp.tekst


@pytest.mark.usefixtures("najpierw_karta")
def test_brak_dostepu_do_kosza_mowi_co_kliknac(mac, kosz, monkeypatch):
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"

    def odmowa(*_a):
        raise PermissionError

    monkeypatch.setattr("os.rename", odmowa)
    call(p, "zmien", akcja="usun", plik=str(f))
    odp = szkice.zatwierdz(p.szkice[0], p.kto)
    powod = "Windows nie pozwala tego zmienić" if sys.platform == "win32" else "Prywatność i ochrona"
    assert not odp.ok and powod in odp.tekst
    assert f.exists()


def test_duzy_plik_po_czesciach_i_kawalkami(mac, monkeypatch):
    from openkamil import dysk, pliki

    root, p, _ = mac
    monkeypatch.setattr(dysk, "MAX_IMPORT", 1000)
    monkeypatch.setattr(dysk, "FRAGMENT", 400)
    monkeypatch.setattr(pliki, "MAX_ROZMIAR_WEJSCIA", 500)
    f = root / "log.csv"
    dane = "".join(f"wiersz żółć {i};{i * 3}\n" for i in range(200)).encode()
    f.write_bytes(dane)

    # podgląd ponad limit: zamiast odmowy droga dalej (kawałki albo import i program)
    t, blad = call(p, "otworz", plik=str(f))
    assert blad and "od_bajtu=0" in t and "kod_uruchom" in t and "czesc" in t

    # czytanie kawałkami do końca składa cały plik
    od, zlozone = 0, b""
    while True:
        t, blad = call(p, "otworz", plik=str(f), od_bajtu=od)
        assert not blad
        tresc, _, stopka = t.rpartition("\n")
        zlozone += tresc.encode()
        if "koniec pliku" in stopka:
            break
        od = int(stopka.split("od_bajtu=")[1].split(";")[0])
    assert zlozone == dane

    # import ponad limit: mówi, ile części, a części składają się w cały plik
    t, blad = call(p, "otworz", plik=str(f), importuj=True)
    ile = -(-len(dane) // 1000)
    assert blad and f"czesc od 1 do {ile}" in t
    for c in range(1, ile + 1):
        t, blad = call(p, "otworz", plik=str(f), importuj=True, czesc=c)
        assert not blad and f"Część {c} z {ile}" in t
    zlozone = b"".join((p.katalog_wynikow() / f"log.czesc-{c}.csv").read_bytes() for c in range(1, ile + 1))
    assert zlozone == dane
    assert call(p, "otworz", plik=str(f), importuj=True, czesc=ile + 1)[1]
    assert not p.pliki

    # PDF nie czyta się bajtami: wskazuje import i program
    pdf = root / "duzy.pdf"
    pdf.write_bytes(b"%PDF-1.4" + b"\0" * 600)
    t, blad = call(p, "otworz", plik=str(pdf), od_bajtu=0)
    assert blad and "kod_uruchom" in t
    t, blad = call(p, "otworz", plik=str(pdf))
    assert blad and "od_bajtu" not in t and "importuj" in t


def test_szukaj_bez_folderu_przeglada_wszystkie_udostepnione(mac, tmp_path):
    import os

    root, p, cfg = mac
    drugi = tmp_path / "Praca"
    (drugi / "Kowalski").mkdir(parents=True)
    (drugi / "Kowalski" / "umowy_2025.pdf").write_text("stara")
    (root / "Umowa Kowalski.pdf").write_text("nowa")
    os.utime(drugi / "Kowalski" / "umowy_2025.pdf", (1, 1))
    cfg.write_text(json.dumps([str(root), str(drugi), str(drugi / "Kowalski")]))  # jeden w drugim: bez powtórzeń
    r = json.loads(call(p, "lista", szukaj="umowa kowalski")[0])
    assert [Path(w["sciezka"]).name for w in r["wyniki"]] == ["Umowa Kowalski.pdf", "umowy_2025.pdf"]
    assert r["razem"] == 2 and "dalej_od" not in r and "co_dalej" not in r


def test_szukaj_kilku_slow_pokazuje_najblizsze_i_wlasciwy_folder(mac):
    root, p, _ = mac
    for n in ("Hotel A/grafik.xlsx", "Hotel B/grafik.xlsx", "Kadry/godziny.csv"):
        (root / n).parent.mkdir(exist_ok=True)
        (root / n).write_text("x")
    r = json.loads(call(p, "lista", szukaj="grafiku hotelu A")[0])
    assert [Path(w["sciezka"]).parent.name for w in r["wyniki"]] == ["Hotel A", "Hotel B"] and "podobne" not in r
    r = json.loads(call(p, "lista", szukaj="grafik hotelu A godziny pracowników")[0])
    assert r["wyniki"] == [] and Path(r["podobne"][0]["sciezka"]).parts[-2:] == ("Hotel A", "grafik.xlsx")
    assert "Otwórz ten" in r["co_dalej"] and len(r["podobne"]) <= 10
    r = json.loads(call(p, "lista", szukaj="wniosek urlopowy")[0])
    assert "podobne" not in r and r["co_dalej"].startswith(f"Nic nie znaleziono dla „wniosek urlopowy” w: {root}")


def test_szukaj_najnowsze_pierwsze_i_kolejna_strona(mac, monkeypatch):
    import os

    from openkamil import dysk

    root, p, _ = mac
    monkeypatch.setattr(dysk, "NA_STRONIE", 2)
    for i in range(3):
        (root / f"raport {i}.txt").write_text("x")
        os.utime(root / f"raport {i}.txt", (i + 1, i + 1))
    r = json.loads(call(p, "lista", szukaj="raport")[0])
    assert (
        [Path(w["sciezka"]).stem for w in r["wyniki"]] == ["raport 2", "raport 1"]
        and r["dalej_od"] == 2
        and r["razem"] == 3
    )
    r = json.loads(call(p, "lista", szukaj="raport", od=2)[0])
    assert [Path(w["sciezka"]).stem for w in r["wyniki"]] == ["raport 0"] and "dalej_od" not in r


def test_szukaj_bez_wyniku_i_urwane_mowia_co_dalej(mac, monkeypatch):
    from openkamil import dysk

    root, p, _ = mac
    r = json.loads(call(p, "lista", szukaj="nie ma takiego")[0])
    assert r["wyniki"] == [] and "po nazwie" in r["co_dalej"] and str(root) in r["co_dalej"]
    monkeypatch.setattr(dysk, "CZAS_SZUKANIA", -1.0)
    r = json.loads(call(p, "lista", szukaj="faktura")[0])
    assert r["niepelne"] and "Podaj folder" in r["co_dalej"]


def test_szukaj_pomija_foldery_programow_ale_to_mowi(mac):
    root, p, _ = mac
    (root / "node_modules" / "faktura").mkdir(parents=True)
    r = json.loads(call(p, "lista", szukaj="faktura")[0])
    assert len(r["wyniki"]) == 1 and r["pominiete_foldery_programow"] == 1


def test_caly_folder_z_podfolderami_jednym_wywolaniem(mac, monkeypatch):
    import os

    root, p, _ = mac
    for n in ("Klienci/Nowak/umowa.pdf", "Klienci/Nowak/aneks.pdf", "Klienci/Zielińska/oferta.docx", "notatka.txt"):
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_text("abc")
    os.utime(root / "notatka.txt", (datetime(2026, 11, 3, 9, 5).timestamp(),) * 2)
    (root / "Puste").mkdir()
    (root / "Program.app" / "Contents").mkdir(parents=True)
    (root / "Program.app" / "Contents" / "silnik").write_text("x")
    (root / "klucz.pem").write_text("tajne")
    r = json.loads(call(p, "lista", folder=str(root))[0])
    assert "podfoldery=true" in r["co_dalej"]  # sama zawartość folderu mówi, jak zobaczyć resztę
    r = json.loads(call(p, "lista", folder=str(root), podfoldery=True)[0])
    drzewo = {Path(g["folder"]).name: [f["nazwa"] for f in g["pliki"]] for g in r["foldery"]}
    assert drzewo == {
        "Dokumenty": ["notatka.txt"],
        "Nowak": ["aneks.pdf", "umowa.pdf"],
        "Zielińska": ["oferta.docx"],
        "Rok": ["Faktura.csv"],
    }
    assert r["razem_plikow"] == 5 and r["puste_foldery"] == 1 and "dalej_od" not in r and "co_dalej" not in r
    assert r["foldery"][0]["pliki"][0] == {"nazwa": "notatka.txt", "bajty": 3, "zmieniono": "2026-11-03 09:05"}
    assert json.loads(call(p, "lista", podfoldery=True)[0])["foldery"] == r["foldery"]  # wszystkie udostępnione

    monkeypatch.setattr(dysk, "PLIKOW_DRZEWA", 2)
    strony = [json.loads(call(p, "lista", folder=str(root), podfoldery=True, od=od)[0]) for od in (0, 2, 4)]
    assert [f for s in strony for g in s["foldery"] for f in g["pliki"]] == [
        f for g in r["foldery"] for f in g["pliki"]
    ]
    assert strony[0]["dalej_od"] == 2 and "dalej_od" not in strony[2]
    assert strony[0]["ile_plikow_w"][str(root / "Klienci")] == 3 and "ile_plikow_w" in strony[0]["co_dalej"]


def test_caly_folder_mowi_gdy_nie_zdazyl(mac, monkeypatch):
    root, p, _ = mac
    monkeypatch.setattr(dysk, "CZAS_SZUKANIA", -1.0)
    r = json.loads(call(p, "lista", folder=str(root), podfoldery=True)[0])
    assert r["niepelne"] and "mniejszy folder" in r["co_dalej"]


def faktury(root, ile=5):
    k = root / "Faktury"
    (k / "Stare").mkdir(parents=True)
    for i in range(1, ile + 1):
        (k / f"Faktura żółta {i}.txt").write_text(f"Firma {i}, do zapłaty {i * 100},00 zł")
    (k / "Stare" / "Faktura żółta 1.txt").write_text("Stara firma, do zapłaty 7,00 zł")
    (k / "notatki.md").write_text("nic ważnego")
    (k / ".ukryty.txt").write_text("tajne")
    (k / "klucz.pem").write_text("tajne")
    return k


def test_caly_folder_naraz(mac):
    root, p, _ = mac
    k = faktury(root)

    # sam folder bez importu: mówi, co dalej, a nie tylko „to nie plik”
    t, blad = call(p, "otworz", plik=str(k))
    assert blad and "importuj" in t and "dysk_lista" in t

    t, blad = call(p, "otworz", plik=str(k), importuj=True, szukaj="FAKTURA ŻÓŁTA")
    assert not blad and "nowych plików: 5." in t and "podfoldery=true" in t and "nazwy" in t
    w = {f.name for f in p.katalog_wynikow().glob("[!.]*")}
    assert w == {f"Faktura żółta {i}.txt" for i in range(1, 6)}

    # drugi raz: nic podwójnie; z podfolderami ta sama nazwa dostaje numer i widać, skąd jest
    t, _ = call(p, "otworz", plik=str(k), importuj=True, podfoldery=True)
    assert "nowych plików: 2. Wcześniej wzięte: 5." in t
    assert f"Faktura żółta 1 (2).txt (na dysku: {Path('Stare', 'Faktura żółta 1.txt')})" in t
    assert (p.katalog_wynikow() / "Faktura żółta 1 (2).txt").read_text().startswith("Stara")
    assert not any("tajne" in f.read_text() for f in p.katalog_wynikow().glob("[!.]*") if f.is_file())
    assert not p.pliki  # nic nie idzie do człowieka

    t, blad = call(p, "otworz", plik=str(k), importuj=True, szukaj=".pdf")
    assert blad and "nie ma plików pasujących do „.pdf”" in t


def test_duzy_folder_wchodzi_po_kolei_a_zly_plik_go_nie_zatrzymuje(mac, monkeypatch):
    from openkamil import dysk

    root, p, _ = mac
    k = faktury(root, 7)
    (k / "wielki.txt").write_text("x" * 500)
    (k / "zamkniety.txt").write_text("x")
    (k / "zamkniety.txt").chmod(0)
    if sys.platform == "win32":  # prawa z chmod tu nie działają: odczyt odmawia system
        otworz = os.open

        def bez_dostepu(sciezka, *a, **kw):
            if str(sciezka).endswith("zamkniety.txt"):
                raise PermissionError(13, "odmowa dostępu", str(sciezka))
            return otworz(sciezka, *a, **kw)

        monkeypatch.setattr(os, "open", bez_dostepu)
    monkeypatch.setattr(dysk, "MAX_PLIKOW", 5)
    monkeypatch.setattr(dysk, "MAX_IMPORT", 400)
    t, blad = call(p, "otworz", plik=str(k), importuj=True)
    assert not blad and "nowych plików: 5." in t and "Zostało plików: 4." in t and "wielki.txt" in t
    t, _ = call(p, "otworz", plik=str(k), importuj=True)
    assert "Wcześniej wzięte: 5." in t and "zamkniety.txt" in t and "Zostało" not in t
    assert len([f for f in p.katalog_wynikow().glob("[!.]*") if f.is_file()]) == 8

    monkeypatch.setattr(dysk, "ZAPAS_DYSKU", 10**18)
    (k / "nowy.txt").write_text("x")
    t, _ = call(p, "otworz", plik=str(k), importuj=True)
    assert "za mało miejsca" in t and not (p.katalog_wynikow() / "nowy.txt").exists()


def test_dwa_pliki_o_tej_samej_nazwie_z_roznych_folderow(mac):
    root, p, _ = mac
    k = faktury(root)
    a, b = k / "Faktura żółta 1.txt", k / "Stare" / "Faktura żółta 1.txt"
    assert not call(p, "otworz", plik=str(a), importuj=True)[1]
    t, blad = call(p, "otworz", plik=str(b), importuj=True)
    assert not blad and "pod nazwą Faktura żółta 1 (2).txt" in t
    assert "już jest w zleceniu" in call(p, "otworz", plik=str(b), importuj=True)[0]
    assert len(list(p.katalog_wynikow().glob("[!.]*"))) == 2


def test_kazde_narzedzie_na_pliki_bierze_pelna_sciezke_z_dysku(mac):
    root, p, _ = mac
    for hotel, imie in (("hotel A", "Anna"), ("hotel B", "Bartek")):
        (root / hotel).mkdir()
        (root / hotel / "grafik.csv").write_text(f"osoba;godziny\n{imie};8\n")
    a, b = (root / h / "grafik.csv" for h in ("hotel A", "hotel B"))
    assert "Anna" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(a)})[0]
    # Drugi plik o tej samej nazwie to drugi plik, nie ten, który już jest w zleceniu.
    t, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(b)})
    assert not blad and "Bartek" in t and "Anna" not in t
    t, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwy": [str(a), str(b), str(root / "nie ma.csv")]})
    assert not blad and "Anna" in t and "Bartek" in t and "nie ma.csv" in t
    assert len(list(p.katalog_wynikow().glob("[!.]*"))) == 2  # ta sama kopia przy każdym użyciu
    zmiany = {"plik": str(a), "zmiany": [{"stary": "Anna", "nowy": "Ola"}]}
    narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "plik_zmien", "argumenty": zmiany})
    assert "Anna" in a.read_text()  # oryginał na dysku zostaje


def test_zla_sciezka_z_dysku_mowi_co_dalej_a_sciezka_ze_zlecenia_dziala(mac, tmp_path):
    root, p, _ = mac
    t, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(root / "Rok")})
    assert blad and "importuj" in t
    (tmp_path / "poza.csv").write_text("a;b")
    assert narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(tmp_path / "poza.csv")})[1]
    (p.katalog_wynikow() / "wynik.csv").write_text("x;y\n1;2")
    for s in (p.katalog_wynikow() / "wynik.csv", Path("/praca/do_watku/wynik.csv")):
        t, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(s)})
        assert not blad and "1" in t


def test_wiele_plikow_w_jednym_wyniku(mac, monkeypatch):
    root, p, _ = mac
    k = faktury(root)
    (k / "zly.pdf").write_bytes(b"%PDF-1.4 uszkodzony")
    call(p, "otworz", plik=str(k), importuj=True)

    def czytaj(**a):
        return narzedzia.wywolaj(p, "plik_czytaj", a)

    t, blad = czytaj(nazwy=["faktura*.txt", "zly.pdf", "brak*.csv"])
    assert not blad and "Pliki w tym wyniku: 6 z 6." in t and "Nic nie pasuje do: brak*.csv" in t
    assert all(f"do zapłaty {i * 100},00 zł" in t for i in range(1, 6)) and "nie przeczytano" in t

    # za dużo na raz: reszta jest wymieniona gotowym wywołaniem i drugie doczytuje do końca
    monkeypatch.setattr(narzedzia, "MAX_TEKST_RAZEM", 50)
    t, _ = czytaj(nazwy=["Faktura*.txt"])
    assert "2 z 5" in t
    reszta = json.loads(t.rsplit("nazwy=", 1)[1])
    assert len(reszta) == 3
    monkeypatch.setattr(narzedzia, "MAX_TEKST_RAZEM", 40000)
    assert "3 z 3" in czytaj(nazwy=reszta)[0]

    t, blad = czytaj(nazwy=["*.xlsx"])
    assert blad and "Faktura żółta 1.txt" in t
    assert czytaj(nazwy=["*.txt"], od_znaku=5)[1]


def test_dlugi_plik_wsrod_wielu_mowi_skad_czytac_dalej(mac):
    root, p, _ = mac
    k = faktury(root, 2)
    (k / "umowa.txt").write_text("\n".join(f"§ {i} treść umowy" for i in range(5000)))
    call(p, "otworz", plik=str(k), importuj=True, szukaj=".txt")
    t, _ = narzedzia.wywolaj(p, "plik_czytaj", {"nazwy": ["*.txt"]})
    assert "3 z 3" in t and len(t) < 42000
    od = int(t.split("dalej: od_znaku=")[1].split(".")[0])
    t, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "umowa.txt", "od_znaku": od})
    assert not blad and "treść umowy" in t


def test_cofnij_na_kanale_nie_zdradza_kart_z_innych_rozmow(monkeypatch):
    karta = SimpleNamespace(
        id=5,
        tytul="Umowa z Kowalskim",
        argumenty={dysk.SLAD: [{}]},
        kanal="slack",
        rozmowa="D1",
        watek="1",
        utworzono=datetime.now(UTC),
    )
    monkeypatch.setattr(dysk, "dostep", lambda p: True)

    def odpowiedz(karty: list, gdzie: Gdzie) -> str:
        monkeypatch.setattr(szkice, "zrobione", lambda *a: karty)
        with pytest.raises(BladPamieci) as e:
            dysk.cofnij(narzedzia.Praca(gdzie, slowa=("cofnij to",)), {})
        return str(e.value)

    kanal = Gdzie("wlasciciel", "slack:T", autor="U")
    prywatnie = Gdzie("wlasciciel", "slack:T", autor="U", prywatna=True)
    assert odpowiedz([karta], kanal) == odpowiedz([], kanal) and "prywatnej" in odpowiedz([], kanal)
    assert "Kowalskim" in odpowiedz([karta], prywatnie)
