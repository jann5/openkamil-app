"""Wyzwalacze: „gdy zmieni się strona” i zdarzenia bez podanej pory, sprawdzane kodem bez modelu AI."""

# ruff: noqa: F811  (fixtury z innych testów rutyn)

from __future__ import annotations

import sys
from datetime import timedelta

import pytest

from openkamil import rutyny
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rutyny import poczta_na_stronie, warunki
from openkamil.rutyny.pora import CO_MINUT, Pora
from tests.test_rutyny import START, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

PROSBA = "Daj mi znać, gdy zmieni się strona https://sklep.example/cennik"


@pytest.fixture
def strona(monkeypatch):
    tresc = {"tekst": "Cena: 10 zł"}

    def pobierz(adres):
        if tresc["tekst"] is None:
            raise warunki.BladWarunku("Strona sklep.example/cennik odpowiada błędem 500. Sprawdź adres.")
        return tresc["tekst"]

    monkeypatch.setattr(warunki, "pobierz_strone", pobierz)
    return tresc


def zaloz(p, **wiecej):
    argumenty = {"tresc": "powiedz, co się zmieniło", "nazwa": "cennik", **wiecej}
    return wywolaj(p, "rutyna_zaloz", **argumenty)


def test_zdarzenie_bez_pory_sprawdza_sie_co_kwadrans(zegar, strona):
    wynik, blad = zaloz(praca(PROSBA), tylko_gdy_zmieni_sie_strona="https://sklep.example/cennik")
    assert not blad, wynik
    [r] = rutyny.lista()
    assert r["kiedy"] == Pora(CO_MINUT, co=15).opis()
    assert r["warunek"] == "tylko gdy zmieni się strona sklep.example/cennik"
    assert "ruszy po pierwszej zmianie" in wynik or "tylko gdy zmieni się strona" in wynik


def test_adres_spoza_slow_osoby_odpada(zegar, strona):
    wynik, blad = zaloz(praca(PROSBA), tylko_gdy_zmieni_sie_strona="https://zly.example/dane")
    assert blad and "poproś ją o adres" in wynik and not rutyny.lista()


def test_kawalek_innej_nazwy_to_nie_adres_osoby(zegar, strona):
    wynik, blad = zaloz(
        praca("Daj znać, gdy zmieni się strona moj-sklep.example"), tylko_gdy_zmieni_sie_strona="https://sklep.example"
    )
    assert blad and "poproś ją o adres" in wynik and not rutyny.lista()


def test_bez_zdarzenia_i_bez_pory_dalej_pyta_kiedy(zegar, strona):
    wynik, blad = zaloz(
        praca("Zajmij się stroną https://sklep.example/cennik"),
        tylko_gdy_zmieni_sie_strona="https://sklep.example/cennik",
    )
    assert blad and "stałej pory" in wynik


def test_dwie_rozne_strony_to_dwa_zadania(zegar, strona):
    for adres in ("https://sklep.example/cennik", "https://sklep.example/regulamin"):
        _, blad = zaloz(praca(f"Daj znać, gdy zmieni się {adres}"), tylko_gdy_zmieni_sie_strona=adres)
        assert not blad
    assert len(rutyny.lista()) == 2


def test_bez_zmian_cisza_a_po_zmianie_obie_wersje(zegar, strona):
    _, blad = zaloz(praca(PROSBA), tylko_gdy_zmieni_sie_strona="https://sklep.example/cennik")
    assert not blad
    zegar.zegar.teraz += timedelta(minutes=16)
    assert zegar.krok() == 0 and rutyny.lista()[0]["wynik"] == "bez_zmian"
    strona["tekst"] = "Cena: 12 zł"
    zegar.zegar.teraz += timedelta(minutes=15)
    assert zegar.krok() == 1
    zl = zegar.wykonawca.zlecenia[-1]
    assert "zmieniła się treść strony https://sklep.example/cennik" in zl.nota
    assert zl.spoznienie is None
    assert (zl.zalaczniki / "strona_przed.txt").read_text() == "Cena: 10 zł"
    assert (zl.zalaczniki / "strona_teraz.txt").read_text() == "Cena: 12 zł"


def test_obserwowanie_po_przerwie_nie_tlumaczy_sie_ze_spoznienia(zegar, strona):
    _, blad = zaloz(praca(PROSBA), tylko_gdy_zmieni_sie_strona="https://sklep.example/cennik")
    assert not blad
    strona["tekst"] = "Cena: 12 zł"
    zegar.zegar.teraz += timedelta(hours=9)  # komputer spał przez noc
    assert zegar.krok() == 1
    assert zegar.wykonawca.zlecenia[-1].spoznienie is None


def test_tekst_strony_bez_skryptow():
    surowy = "<html><head><style>a{}</style><script>var t=1</script></head><body><h1>Cennik</h1><p>10&nbsp;zł</p>"
    assert warunki.tekst_strony(surowy) == "Cennik\n10 zł"


@pytest.mark.parametrize("adres", ["http://127.0.0.1:9/", "http://10.0.0.1/", "http://169.254.169.254/latest"])
def test_strony_z_sieci_lokalnej_nie_sprawdza(adres):
    with pytest.raises(warunki.BladWarunku, match="publicznym internecie"):
        warunki.pobierz_strone(adres)


# --- formularz „Kamil obserwuje” w aplikacji -----------------------------------------------------------------------------


@pytest.fixture
def okno(zegar, monkeypatch):
    from fastapi.testclient import TestClient

    from openkamil import rutyny_api
    from openkamil.app import utworz_api

    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: None)
    monkeypatch.setattr(rutyny, "_teraz", zegar.zegar)
    return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})


def test_formularz_obserwuje_strone_co_kwadrans(okno, strona):
    nowe = {"tresc": "Napisz, co się zmieniło", "obserwuj": {"rodzaj": "strona", "adres": "sklep.example/cennik"}}
    odp = okno.post("/ai/rutyny", json=nowe)
    assert odp.status_code == 201, odp.text
    r = odp.json()
    assert (r["kiedy"], r["kanal"]) == (Pora(CO_MINUT, co=15).opis(), "aplikacja")
    assert (r["obserwuje"]["rodzaj"], r["obserwuje"]["adres"]) == ("strona", "https://sklep.example/cennik")
    assert okno.post("/ai/rutyny", json=nowe).json()["id"] == r["id"]  # drugie kliknięcie nie zakłada drugiego
    rzadziej = okno.post("/ai/rutyny", json={**nowe, "kiedy": "codziennie o 9"}).json()
    assert rzadziej["kiedy"] == "codziennie o 9:00" and rzadziej["obserwuje"]["rodzaj"] == "strona"


def test_formularz_obserwuje_plik(okno, tmp_path):
    plik = tmp_path / "raport.xlsx"
    plik.write_text("a")
    odp = okno.post("/ai/rutyny", json={"tresc": "Streść", "obserwuj": {"rodzaj": "plik", "sciezka": str(plik)}})
    assert odp.status_code == 201 and odp.json()["obserwuje"]["sciezka"] == str(plik)


def _obserwuj_na_dm(sciezka, **wiecej):
    from tests.test_rutyny import zaloz as zaloz_rutyne

    return zaloz_rutyne(warunek={"rodzaj": "plik", "sciezka": str(sciezka), **wiecej})


def test_zmieniony_plik_idzie_do_kamila_w_dwoch_wersjach(zegar, tmp_path):
    plik = tmp_path / "naleznosci.csv"
    plik.write_text("ABC;100")
    id_ = _obserwuj_na_dm(plik, wskazany=True)
    plik.write_text("ABC;100\nXYZ;250")
    zegar.przewin(START + timedelta(days=1))
    [zl] = zegar.wykonawca.zlecenia
    assert (zl.zalaczniki / "naleznosci.csv").read_text() == "ABC;100\nXYZ;250"
    assert (zl.zalaczniki / "przed_naleznosci.csv").read_text() == "ABC;100"
    assert str(plik) in zl.nota and "przed_naleznosci.csv" in zl.nota
    kopie = warunki._kopie_pliku(plik)
    assert kopie.is_dir()
    drugie = _obserwuj_na_dm(plik, wskazany=True)
    assert rutyny.usun(id_) and kopie.is_dir()  # drugie zadanie dalej potrzebuje kopii
    assert rutyny.usun(drugie) and not kopie.exists()


def test_nowe_pliki_z_folderu_ida_do_kamila(zegar, tmp_path):
    folder = tmp_path / "Faktury"
    folder.mkdir()
    (folder / "stara.txt").write_text("1")
    (folder / "zbedna.txt").write_text("1")
    _obserwuj_na_dm(folder, wskazany=True)
    (folder / "FV 12.txt").write_text("Do zapłaty: 1 230,00")
    (folder / "zbedna.txt").unlink()
    zegar.przewin(START + timedelta(days=1))
    [zl] = zegar.wykonawca.zlecenia
    assert [f.name for f in zl.zalaczniki.iterdir()] == ["FV 12.txt"]
    assert "Nowe: FV 12.txt." in zl.nota and "Usunięte: zbedna.txt." in zl.nota


def test_pliki_tymczasowe_nie_budza_zadania(zegar, tmp_path):
    folder = tmp_path / "Umowy"
    folder.mkdir()
    (folder / "umowa.docx").write_text("1")
    _obserwuj_na_dm(folder, wskazany=True)
    for nazwa in ("~$umowa.docx", "wyciąg.pdf.crdownload", "film.mp4.part", "kopia.TMP", ".DS_Store"):
        (folder / nazwa).write_text("x")
    zegar.przewin(START + timedelta(days=1))
    assert zegar.wykonawca.zlecenia == []
    (folder / "wyciąg.pdf.crdownload").rename(folder / "wyciąg.pdf")
    zegar.przewin(START + timedelta(days=2))
    [zl] = zegar.wykonawca.zlecenia
    assert "Nowe: wyciąg.pdf." in zl.nota and "umowa" not in zl.nota


def _pelny_dysk(skad, cel, **_):
    from pathlib import Path

    Path(cel).write_text("ucięte")
    raise OSError(28, "No space left on device")


def test_pelny_dysk_nie_zatrzymuje_zadania(zegar, tmp_path, monkeypatch):
    plik, folder = tmp_path / "raport.csv", tmp_path / "Faktury"
    plik.write_text("a")
    folder.mkdir()
    _obserwuj_na_dm(plik, wskazany=True)
    _obserwuj_na_dm(folder, wskazany=True)
    plik.write_text("ab")
    (folder / "FV 1.txt").write_text("1")
    monkeypatch.setattr(warunki.shutil, "copyfile", _pelny_dysk)
    zegar.przewin(START + timedelta(days=1))
    noty = {zl.nota for zl in zegar.wykonawca.zlecenia if zl.zalaczniki is None}
    assert len(noty) == 2
    assert any("otwórz go z dysku" in n and str(plik) in n for n in noty)
    assert any("Nowe: FV 1.txt." in n and "załączniku" not in n for n in noty)


def test_strona_bez_zapisanej_poprzedniej_wersji(zegar, strona):
    import shutil

    from tests.test_rutyny import zaloz as zaloz_rutyne

    zaloz_rutyne(warunek={"rodzaj": "strona", "adres": "https://sklep.example/cennik"})
    strona["tekst"] = "Cennik\n12 zł"
    shutil.rmtree(warunki._katalog() / "strony")
    zegar.przewin(START + timedelta(days=1))
    [zl] = zegar.wykonawca.zlecenia
    assert "nie da się porównać" in zl.nota and "strona_przed.txt" not in zl.nota


def test_plik_podany_slowami_nie_poszerza_dostepu_do_dysku(zegar, tmp_path):
    plik = tmp_path / "tajne.csv"
    plik.write_text("a")
    _obserwuj_na_dm(plik)
    plik.write_text("ab")
    zegar.przewin(START + timedelta(days=1))
    [zl] = zegar.wykonawca.zlecenia
    assert zl.zalaczniki is None and str(plik) in zl.nota
    assert not warunki._kopie_pliku(plik).exists()


def test_zadanie_z_aplikacji_dostaje_zalaczniki(monkeypatch, tmp_path):
    from openkamil import wykonawca
    from openkamil.rozmowa.model import Zlecenie
    from openkamil.rutyny import aplikacja

    wywolania = []

    def udawany(tekst, *_, **kw):
        wywolania.append(kw)
        return wykonawca.Wynik("ok")

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", udawany)
    zl = Zlecenie(aplikacja.miejsce(None), "ty", "Porównaj", historia=[], prywatna=True, zalaczniki=tmp_path)
    aplikacja.wykonawca_aplikacji()(zl)
    assert wywolania[0]["zalaczniki"] == tmp_path


# pełna ścieżka do czegoś, czego nie ma, w zapisie tego systemu
NIE_MA = "C:\\nie\\ma\\raport.xlsx" if sys.platform == "win32" else "/nie/ma/raport.xlsx"


@pytest.mark.parametrize(
    ("obserwuj", "kiedy", "tekst"),
    [
        ({"rodzaj": "strona", "adres": "cennik"}, None, "Podaj pełny adres strony"),
        ({"rodzaj": "strona", "adres": "https://a:b@sklep.example"}, None, "bez logowania"),
        ({"rodzaj": "strona", "adres": "sklep.example"}, "jutro o 10", "Obserwowanie działa stale"),
        ({"rodzaj": "plik", "sciezka": "raport.xlsx"}, None, "pełną ścieżką"),
        ({"rodzaj": "plik", "sciezka": NIE_MA}, None, "Nie ma pliku ani folderu"),
    ],
)
def test_formularz_mowi_co_poprawic(okno, strona, obserwuj, kiedy, tekst):
    odp = okno.post("/ai/rutyny", json={"tresc": "Streść", "kiedy": kiedy, "obserwuj": obserwuj})
    assert odp.status_code == 422 and tekst in odp.json()["detail"], odp.text
    assert not rutyny.lista()


def test_formularz_maili_bez_skrzynki_i_przegladarki_mowi_gdzie_ja_dodac(okno, monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    odp = okno.post("/ai/rutyny", json={"tresc": "Streść", "obserwuj": {"rodzaj": "poczta"}})
    assert odp.status_code == 409 and "Ustawienia › Aplikacje i poczta" in odp.json()["detail"]


def test_formularz_obserwuje_maile_od_osoby(okno, monkeypatch):
    from types import SimpleNamespace

    from openkamil.poczta import konta

    monkeypatch.setattr(konta, "konto", lambda *_: SimpleNamespace(adres="ja@firma.example"))
    monkeypatch.setattr(poczta_na_stronie, "wlaczona", lambda: False)
    monkeypatch.setitem(warunki._REJESTR, "poczta", lambda w: "1:a")
    pola = {"rodzaj": "poczta", "od": " anna@firma.example ", "temat": ""}
    odp = okno.post("/ai/rutyny", json={"tresc": "Streść", "obserwuj": pola})
    assert odp.status_code == 201, odp.text
    o = odp.json()["obserwuje"]
    assert (o["rodzaj"], o["od"], o["temat"]) == ("poczta", "anna@firma.example", None)
