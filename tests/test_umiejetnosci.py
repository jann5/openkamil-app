"""Umiejętności: procedury z plikami i skryptami, paczki .zip, gotowe dla biura, prywatność plików. Dane fikcyjne."""

import base64
import io
import json
import os
import re
import runpy
import stat
import subprocess
import sys
import zipfile
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, inspect, select

from openkamil import arkusz_wyniki, config, narzedzia, pamiec, pamiec_api, uczenie, umiejetnosci_api
from openkamil import umiejetnosci as um
from openkamil.__main__ import migruj
from openkamil.db import sesja, silnik
from openkamil.db.modele import PlikProcedury
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce

H = {"X-OpenKamil": "1"}
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola")
OLA_DM = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola", prywatna=True)
JAN = Gdzie("slack:T1:UJAN", "slack:T1", autor="Jan")
SKRYPT = b"print('raport')\n"


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    atrapa = type("Z", (), {"osoby": lambda _s: [], "wlasciciel": lambda _s, *_a: None})()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: atrapa)
    monkeypatch.setattr(narzedzia.komputer, "wlaczone", lambda: True)


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(umiejetnosci_api.router)
    app.include_router(pamiec_api.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)


def praca(g):
    return narzedzia.Praca(g, kto=g.osoba, miejsce=Miejsce("slack", "T1", "D1", "1.1"))


def zrob_zip(wpisy):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for nazwa, tresc in wpisy.items():
            z.writestr(nazwa, tresc)
    return b.getvalue()


def b64(b):
    return base64.b64encode(b).decode()


def zapisz(g, nazwa="raport sprzedaży", tresc="1. Uruchom skrypt.", zakres="zespol", **k):
    return um.zapisz(g, nazwa, tresc, opis="gdy ktoś prosi o raport", zakres=zakres, **k)


# --- wersje z plikami -------------------------------------------------------------------------------------------------
def test_pliki_maja_wersje_i_wracaja_przy_przywroceniu():
    zapisz(OLA, nowe={"skrypty/raport.py": SKRYPT, "szablon.txt": b"Dzien dobry"})
    zapisz(OLA, nowe={"skrypty/raport.py": b"print('nowy')\n"}, usun=["szablon.txt"])
    p = um.znajdz(JAN, "Raport sprzedaży")  # zespołowa, wielkość liter bez znaczenia
    assert p.wersja == 2 and um.pliki(JAN, p) == {"skrypty/raport.py": b"print('nowy')\n"}

    zapisz(OLA, tresc="1. Uruchom skrypt.\n2. Wyślij.")  # sama treść: pliki zostają
    assert list(um.pliki(OLA, um.znajdz(OLA, "raport sprzedaży"))) == ["skrypty/raport.py"]

    pamiec.przywroc_procedure(OLA, "raport sprzedaży", 1)
    p = um.znajdz(OLA, "raport sprzedaży")
    assert um.pliki(OLA, p) == {"skrypty/raport.py": SKRYPT, "szablon.txt": b"Dzien dobry"}
    assert "bez zmian" in zapisz(OLA, nowe={"szablon.txt": b"Dzien dobry"})

    pamiec.usun_procedure(OLA, "raport sprzedaży", "zespol")
    with sesja() as s:
        assert s.scalar(select(func.count()).select_from(PlikProcedury)) == 0


def test_cudza_prywatna_umiejetnosc_i_jej_pliki_sa_niewidoczne():
    zapisz(OLA_DM, zakres="osoba", nowe={"a.txt": b"tylko Oli"})
    p = um.znajdz(OLA_DM, "raport sprzedaży")
    with pytest.raises(BladPamieci, match="nie ma procedury"):
        um.znajdz(JAN, "raport sprzedaży")
    with pytest.raises(BladPamieci, match="nie ma takiej"):
        pamiec.pliki_procedury(JAN, p.id)


# --- paczki -----------------------------------------------------------------------------------------------------------
def test_eksport_i_import_zachowuje_wszystko():
    p = um.Paczka("Zażółć raport", 'Gdy trzeba „raport”: "tak"', "# Raport\n\n---\n\n1. Krok", {"skrypty/a.py": SKRYPT})
    dane = um.pakuj(p)
    assert zipfile.ZipFile(io.BytesIO(dane)).namelist() == ["zazolc-raport/SKILL.md", "zazolc-raport/skrypty/a.py"]
    assert um.czytaj_paczke("x.zip", dane) == p


def test_paczka_spoza_openkamil():
    md = "---\r\nname: pdf-tools\r\ndescription: >\r\n  Use when\r\n  reading PDFs\r\nlicense: MIT\r\n---\r\nRun it."
    dane = zrob_zip(
        {
            "repo/pdf-tools/SKILL.md": md,
            "repo/pdf-tools/scripts/run.py": SKRYPT,
            "repo/README.md": "obok",
            "__MACOSX/x": "śmieć",
            "repo/pdf-tools/.DS_Store": "śmieć",
        }
    )
    p = um.czytaj_paczke("pdf.zip", dane)
    assert (p.nazwa, p.opis, p.tresc) == ("pdf-tools", "Use when reading PDFs", "Run it.")
    assert p.pliki == {"scripts/run.py": SKRYPT}
    # Sam plik .md bez nagłówka: nazwa z pliku, opis z pierwszej linii.
    p = um.czytaj_paczke("obieg faktur.md", "# Jak księgujemy\n\n1. Krok".encode())
    assert (p.nazwa, p.opis, p.pliki) == ("obieg faktur", "Jak księgujemy", {})


def _z_dowiazaniem():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("SKILL.md", "Krok")
        i = zipfile.ZipInfo("haslo.txt")
        i.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(i, "/etc/passwd")
    return b.getvalue()


def test_dowiazanie_i_wyjscie_z_folderu_w_paczce_sa_pomijane():
    assert um.czytaj_paczke("x.zip", _z_dowiazaniem()).pliki == {}
    assert um.czytaj_paczke("x.zip", zrob_zip({"SKILL.md": "a", "x/../../zle.txt": "b"})).pliki == {}


@pytest.mark.parametrize(
    ("nazwa", "dane", "blad"),
    [
        ("x.zip", zrob_zip({"readme.txt": "a"}), "nie ma pliku SKILL.md"),
        ("x.zip", zrob_zip({"a/SKILL.md": "a", "b/SKILL.md": "b"}), "kilka umiejętności"),
        ("x.zip", zrob_zip({"SKILL.md": "a", "duzy.bin": b"\0" * (um.MAX_PACZKA + 1)}), "więcej niż 10 MB"),
        ("x.zip", zrob_zip({"SKILL.md": "a"} | {f"{i}.txt": "a" for i in range(51)}), "do 50 plików"),
        ("x.zip", zrob_zip({"SKILL.md": "a", "k.py": "K='sk-" + "a" * 30 + "'"}), "klucz dostępu"),
        ("x.zip", b"PK\x03\x04uszkodzony", "nie mogę otworzyć"),
        ("x.exe", b"MZ", "z pliku .zip"),
    ],
)
def test_zla_paczka_mowi_co_zrobic(nazwa, dane, blad):
    with pytest.raises(BladPamieci, match=blad):
        um.czytaj_paczke(nazwa, dane)


@pytest.mark.parametrize("s", ["../a", "/etc/passwd", "a/../../b", ".env", "a/.git/x", "", "a\nb", "SKILL.md", "c:\\x"])
def test_zla_sciezka(s):
    with pytest.raises(BladPamieci):
        um.sciezka_w_paczce(s)


def test_kilka_poziomow_instrukcji_to_jedna_umiejetnosc():
    p = um.czytaj_paczke("x.zip", zrob_zip({"SKILL.md": "Krok", "przyklad/SKILL.md": "inna"}))
    assert p.tresc == "Krok" and list(p.pliki) == ["przyklad/SKILL.md"]


# --- gotowe dla biura -------------------------------------------------------------------------------------------------
def test_gotowe_dzialaja_od_razu_i_da_sie_je_wylaczyc():
    assert len(um.gotowe()) == 13
    for klucz, p in um.gotowe().items():
        assert p.opis.startswith("Gdy") and pamiec.czysta_nazwa(p.nazwa) == p.nazwa, klucz
        assert um.czytaj_paczke("x.zip", um.pakuj(p)) == p, klucz
        for s in p.pliki:
            assert s.rsplit("/", 1)[-1] in p.tresc, f"{klucz}: instrukcja nie mówi o {s}"
    assert {p.gotowa for p in um.wszystkie(OLA)} == set(um.gotowe())
    um.przelacz("raport-tygodniowy", False)
    assert "raport-tygodniowy" not in {p.gotowa for p in um.wszystkie(OLA)}
    um.przelacz("raport-tygodniowy", True)
    assert "raport-tygodniowy" in {p.gotowa for p in um.wszystkie(OLA)}
    with pytest.raises(BladPamieci):
        um.przelacz("nieznana", True)


def test_poprawka_gotowej_przejmuje_jej_pliki_i_ja_zastepuje():
    wzor = um.gotowe()["zestawienie-faktur"]
    um.zapisz(OLA, wzor.nazwa, wzor.tresc + "\n\nKwoty zawsze w PLN.", zakres="zespol")
    p = um.znajdz(JAN, wzor.nazwa)
    assert not p.gotowa and p.opis == wzor.opis and um.pliki(JAN, p) == wzor.pliki
    assert sum(x.nazwa == wzor.nazwa for x in um.wszystkie(JAN)) == 1


def test_przeglad_nie_wycina_gotowej():
    wzor = um.gotowe()["raport-tygodniowy"]
    with pytest.raises(BladPamieci, match="25%"):
        um.zapisz(OLA, wzor.nazwa, "Krótko.", zakres="zespol", przeglad=True)


# --- narzędzia Kamila -------------------------------------------------------------------------------------------------
def test_kamil_zapisuje_skrypt_i_ma_go_nastepnym_razem():
    p = praca(OLA)
    k = narzedzia.komputer.katalog(OLA.zespol)
    (k / "skrypty").mkdir()
    (k / "skrypty" / "raport.py").write_bytes(SKRYPT)
    a = {"nazwa": "raport sprzedaży", "opis": "raport", "tresc": "1. Uruchom.", "pliki": ["skrypty/raport.py"]}
    wynik, blad = narzedzia.wywolaj(p, "procedura_zapisz", a)
    assert not blad and "skrypty/raport.py" in wynik, wynik

    (k / "skrypty" / "raport.py").unlink()
    wynik, blad = narzedzia.wywolaj(praca(JAN), "procedura_czytaj", {"nazwa": "raport sprzedaży"})
    assert not blad and "umiejetnosci/raport-sprzedazy/skrypty/raport.py" in wynik
    plik = k / "umiejetnosci/raport-sprzedazy/skrypty/raport.py"
    assert plik.read_bytes() == SKRYPT
    # Zmieniona kopia wraca do zapisanej wersji, a zapis poprawionej trafia pod tę samą ścieżkę.
    plik.write_text("print('poprawiony')")
    a = {"nazwa": "raport sprzedaży", "tresc": "1. Uruchom.", "pliki": [str(plik.relative_to(k))]}
    assert not narzedzia.wywolaj(praca(JAN), "procedura_zapisz", a)[1]
    w = um.znajdz(OLA, "raport sprzedaży")
    assert um.pliki(OLA, w) == {"skrypty/raport.py": b"print('poprawiony')"}
    plik.write_text("zepsute")
    narzedzia.wywolaj(praca(JAN), "procedura_czytaj", {"nazwa": "raport sprzedaży"})
    assert plik.read_text() == "print('poprawiony')"


def test_pliki_prywatnej_znikaja_ze_wspolnego_folderu_po_zleceniu():
    zapisz(OLA_DM, zakres="osoba", nowe={"a.txt": b"tylko Oli"})
    token, p = narzedzia.otworz(OLA_DM, kto=OLA_DM.osoba)
    wynik, blad = narzedzia.wywolaj(p, "procedura_czytaj", {"nazwa": "raport sprzedaży"})
    k = narzedzia._folder(p)  # rozmowa prywatna ma własny folder; w folderze zespołu nic nie leży nawet na chwilę
    assert not blad and "umiejetnosci_prywatne/" in wynik
    assert not (narzedzia.komputer.katalog(OLA.zespol) / um.PRYWATNE).exists()
    assert [f.name for f in (k / um.PRYWATNE).rglob("*.txt")] == ["a.txt"]
    narzedzia.zamknij(token)
    assert list((k / um.PRYWATNE).iterdir()) == []


def test_podstawione_dowiazanie_nie_wyprowadza_plikow(tmp_path):
    zapisz(OLA, nowe={"a.txt": b"x"})
    k, obcy = narzedzia.komputer.katalog(OLA.zespol), tmp_path / "obcy"
    obcy.mkdir()
    os.symlink(obcy, k / um.FOLDER)
    um.dla_modelu(OLA, "raport sprzedaży", k)
    assert list(obcy.iterdir()) == [] and (k / um.FOLDER / "raport-sprzedazy" / "a.txt").read_bytes() == b"x"


def test_bez_komputera_kamil_dostaje_tresc_skryptu(monkeypatch):
    monkeypatch.setattr(narzedzia.komputer, "wlaczone", lambda: False)
    zapisz(OLA, nowe={"a.py": SKRYPT, "logo.png": b"\x89PNG"})
    wynik, blad = narzedzia.wywolaj(praca(OLA), "procedura_czytaj", {"nazwa": "raport sprzedaży"})
    assert not blad and "print('raport')" in wynik and "logo.png (4 B)" in wynik


def test_procedura_z_zamknietego_kanalu_zostaje_u_osoby():
    zamknieta = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola", widzowie=("slack:T1:UOLA", "slack:T1:UX"))
    a = {"nazwa": "premie", "opis": "premie", "tresc": "1. Policz."}
    wynik, blad = narzedzia.wywolaj(praca(zamknieta), "procedura_zapisz", a)
    assert not blad and "zamknięta rozmowa" in wynik
    assert um.znajdz(OLA_DM, "premie").zakres == "osoba"
    assert "premie" not in {p.nazwa for p in pamiec.procedury(JAN)}


def uzyj(p, nazwa, argumenty):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": argumenty})


def test_wyslanie_paczki_i_wczytanie_u_innej_osoby():
    zapisz(OLA_DM, zakres="osoba", nowe={"a.py": SKRYPT})
    p = praca(OLA_DM)
    wynik, blad = uzyj(p, "procedura_wyslij", {"nazwa": "raport sprzedaży"})
    assert not blad and "pójdzie do tej rozmowy" in wynik
    (paczka,) = p.pliki
    k = narzedzia.komputer.katalog(OLA.zespol)
    (k / "paczka.zip").write_bytes(paczka.read_bytes())
    a = {"plik": "paczka.zip"}
    wynik, blad = uzyj(praca(JAN), "procedura_wczytaj", a)
    assert (
        not blad
        and "plików: 1" in wynik
        and um.znajdz(replace(JAN, prywatna=True), "raport sprzedaży").zakres == "osoba"
    )
    wynik, blad = uzyj(praca(JAN), "procedura_wczytaj", a)
    assert blad and "w zastap podaj jej słowa" in wynik
    a["zastap"] = "zastąp starą wersję"
    wynik, blad = uzyj(praca(JAN), "procedura_wczytaj", a)  # model sam sobie zgody nie wymyśli
    assert blad and "Zapytaj osobę" in wynik
    p = praca(JAN)
    p.slowa = ("Tak, zastąp starą wersję.",)
    wynik, blad = uzyj(p, "procedura_wczytaj", a)
    assert not blad and "bez zmian" in wynik


def test_paczka_mowi_jakie_pliki_przynosi_i_zabiera():
    zapisz(JAN, zakres="osoba", nowe={"a.py": SKRYPT, "wzor.csv": b"x"})
    k = narzedzia.komputer.katalog(JAN.zespol)
    pk = um.Paczka("raport sprzedaży", "gdy raport", "1. Krok", {"a.py": SKRYPT, "b.py": SKRYPT})
    (k / "nowa.zip").write_bytes(um.pakuj(pk))
    p = praca(JAN)
    wynik, blad = uzyj(p, "procedura_wczytaj", {"plik": "nowa.zip"})
    assert blad and "dojdą pliki: b.py" in wynik and "znikną: wzor.csv" in wynik
    p.slowa = ("tak, zastąp ją",)
    wynik, blad = uzyj(p, "procedura_wczytaj", {"plik": "nowa.zip", "zastap": "zastąp ją"})
    assert not blad and "plików: 2 (a.py, b.py)" in wynik


def test_propozycja_mowi_o_plikach_i_gotowa_jej_nie_ucisza():
    wzor = um.gotowe()["raport-tygodniowy"]  # ogólna; sposób tej osoby nadal warto zapisać
    t = uczenie.propozycja_procedury(OLA, f"{wzor.nazwa} {wzor.opis}", uczenie.PODOBNYCH_DO_PROCEDURY)
    assert "procedura_zapisz" in t and "pliki" in t


# --- API ekranu -------------------------------------------------------------------------------------------------------
def test_api_zapis_lista_plik_eksport_import_usun(api):
    n = {"nazwa": "raport", "opis": "gdy raport", "tresc": "1. Krok", "zakres": "osoba"}
    r = api.post("/ai/umiejetnosci", json=n | {"pliki": [{"sciezka": "s/a.py", "dane": b64(SKRYPT)}]})
    assert r.status_code == 200, r.text
    id_ = r.json()["id"]
    (u,) = api.get("/ai/umiejetnosci").json()["umiejetnosci"]
    assert u["pliki"] == [{"sciezka": "s/a.py", "rozmiar": len(SKRYPT), "skrypt": True}] and u["zmieniono"]
    r = api.get(f"/ai/umiejetnosci/{id_}/plik", params={"sciezka": "s/a.py"})
    assert r.content == SKRYPT and "attachment" in r.headers["content-disposition"]
    assert api.get(f"/ai/umiejetnosci/{id_}/plik", params={"sciezka": "../x"}).status_code == 404

    paczka = api.get(f"/ai/umiejetnosci/{id_}/eksport").content
    i = {"nazwa_pliku": "raport.zip", "dane": b64(paczka), "zakres": "osoba"}
    assert api.post("/ai/umiejetnosci/import", json=i).status_code == 409
    nowa = um.pakuj(um.Paczka("raport", "gdy raport", "2. Inny", {"b.txt": b"b"}))
    r = api.post("/ai/umiejetnosci/import", json=i | {"dane": b64(nowa), "zastap": True})
    assert r.status_code == 200 and r.json()["id"] == id_
    (u,) = api.get("/ai/umiejetnosci").json()["umiejetnosci"]
    assert (u["wersja"], u["tresc"], [p["sciezka"] for p in u["pliki"]]) == (2, "2. Inny", ["b.txt"])

    assert api.post("/ai/umiejetnosci", json=n | {"pliki": [{"sciezka": "../a", "dane": ""}]}).status_code == 400
    assert api.post("/ai/umiejetnosci/import", json=i | {"dane": "%%"}).status_code == 400
    assert api.delete(f"/ai/umiejetnosci/{id_}").status_code == 200
    assert api.get("/ai/umiejetnosci").json() == {"umiejetnosci": []}
    assert api.delete(f"/ai/umiejetnosci/{id_}").status_code == 404


def test_nazwa_jaka_wpisal_czlowiek(api):
    for wpisana, jest in (
        ("Oferta: Nowak & Syn – 50% zniżki?", "Oferta: Nowak & Syn – 50% zniżki?"),
        ("This week's report for Boss'", "This week's report for Boss'"),
        ("Porównaj oferty drukarni i zrób z tego…", "Porównaj oferty drukarni i zrób z tego…"),
        (' Raport „Kwartał"\ndla szefa ', "Raport Kwartał dla szefa"),
    ):
        r = api.post("/ai/umiejetnosci", json={"nazwa": wpisana, "tresc": "Kroki", "opis": "Kiedyś", "zakres": "osoba"})
        assert r.status_code == 200, r.text
        assert jest in {u["nazwa"] for u in api.get("/ai/umiejetnosci").json()["umiejetnosci"]}
        paczka = um.czytaj_paczke("x.zip", api.get(f"/ai/umiejetnosci/{r.json()['id']}/eksport").content)
        assert paczka.nazwa == jest  # wraca z pliku pod tą samą nazwą
    for zla in ("„”", "...", "a\n"):
        r = api.post("/ai/umiejetnosci", json={"nazwa": zla, "tresc": "Kroki", "opis": "Kiedyś", "zakres": "osoba"})
        assert r.status_code == 400 and "od 2 do 80 znaków" in r.text


def test_api_gotowe(api):
    g = {x["klucz"]: x for x in api.get("/ai/umiejetnosci/gotowe").json()["gotowe"]}
    assert len(g) == 13 and g["zestawienie-faktur"]["pliki"][0]["skrypt"]
    assert all(x["wlaczona"] and not x["zmieniona"] and x["etykieta"] == x["nazwa"] for x in g.values())
    en = api.get("/ai/umiejetnosci/gotowe", headers={"Accept-Language": "en"}).json()["gotowe"]
    assert all(x["nazwa"] == g[x["klucz"]]["nazwa"] for x in en), "własna wersja zastępuje gotową po tej nazwie"
    for x in en:
        assert x["etykieta"] != x["nazwa"] and x["opis"] != g[x["klucz"]]["opis"], x["klucz"]
        assert not re.search(r"[ąćęłńóśźż]", x["etykieta"] + x["opis"]), x["klucz"]
        assert um.znajdz(OLA, x["etykieta"]).gotowa == x["klucz"], "Kamil zna ją też pod nazwą z angielskiego okna"
    assert api.post("/ai/umiejetnosci/gotowe/przeglad-umowy", json={"wlaczona": False}).status_code == 200
    assert api.post("/ai/umiejetnosci/gotowe/nieznana", json={"wlaczona": False}).status_code == 404
    g = {x["klucz"]: x for x in api.get("/ai/umiejetnosci/gotowe").json()["gotowe"]}
    assert not g["przeglad-umowy"]["wlaczona"]


def test_api_tylko_z_okna_aplikacji(api):
    z_sieci = TestClient(api.app, base_url="http://localhost", client=("10.0.0.5", 1), headers=H)
    assert z_sieci.get("/ai/umiejetnosci").status_code == 403
    bez_naglowka = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert bez_naglowka.post("/ai/umiejetnosci/gotowe/przeglad-umowy", json={"wlaczona": False}).status_code == 403


# --- skrypty gotowych -------------------------------------------------------------------------------------------------
def skrypt(klucz, nazwa):
    return str(um.KATALOG / klucz / "skrypty" / nazwa)


def odpal(*polecenie):
    return subprocess.run([sys.executable, *map(str, polecenie)], capture_output=True, text=True, check=False)  # noqa: S603


def test_zestawienie_faktur(tmp_path):
    f = {"numer": "FV 1/2026", "data": "2026-11-02", "sprzedawca": "Alfa", "nip": "123-456-32-18"}
    f |= {"netto": "1 000,00", "vat": "230,00", "brutto": "1 230,00"}
    zla = f | {"numer": "=1+1", "brutto": "1 300,00", "waluta": "EUR"}
    (tmp_path / "f.json").write_text(json.dumps([f, f | {"numer": "FV1/2026", "nip": "PL1234563218"}, zla]))
    w = odpal(skrypt("zestawienie-faktur", "zestaw.py"), tmp_path / "f.json", tmp_path / "w.xlsx")
    assert w.returncode == 0, w.stderr
    assert "Suma PLN: netto 2000.00, VAT 460.00, brutto 2460.00" in w.stdout
    assert "2. FV1/2026: ta sama faktura co w pozycji 1" in w.stdout and "netto + VAT = 1230.00" in w.stdout
    ws = load_workbook(tmp_path / "w.xlsx")["Faktury"]
    assert ws["B4"].value == "=1+1" and ws["B4"].data_type == "s"  # tekst, nie formuła
    assert [c.value for c in ws[1]][:5] == ["Lp.", "Numer", "Data", "Sprzedawca", "NIP"]
    assert "Plik" not in [c.value for c in ws[1]]  # pustych kolumn nie pokazujemy
    assert not arkusz_wyniki.przelicz(tmp_path / "w.xlsx")
    ws = load_workbook(tmp_path / "w.xlsx", data_only=True)["Faktury"]
    razem = {w[1]: w[5:8] for w in ws.iter_rows(min_row=5, values_only=True)}
    assert razem == {"Razem EUR": (1000, 230, 1300), "Razem PLN": (2000, 460, 2460)}
    assert ws.auto_filter.ref == "A1:J4" and ws.page_setup.orientation == "landscape"


def test_porzadek_w_arkuszu(tmp_path):
    wb = Workbook()
    for w in (["Nazwa", "NIP", "Kwota", "Data"], ["Alfa ", "0123456789", "1 234,50", "02.11.2026"], [None] * 4):
        wb.active.append(w)
    wb.active.append(["Alfa", "0123456789", "1 234,50", "02.11.2026"])
    wb.save(tmp_path / "a.xlsx")
    przed = (tmp_path / "a.xlsx").read_bytes()
    s = skrypt("porzadek-w-arkuszu", "porzadek.py")
    w = odpal(s, tmp_path / "a.xlsx", "--zapisz", tmp_path / "b.xlsx", "--bez-powtorek")
    assert w.returncode == 0 and "powtórzone wiersze: 1" in w.stdout, w.stderr
    wiersze = list(load_workbook(tmp_path / "b.xlsx").active.iter_rows(values_only=True))
    assert len(wiersze) == 2 and wiersze[1][:3] == ("Alfa", "0123456789", 1234.5) and wiersze[1][3].day == 2
    assert (tmp_path / "a.xlsx").read_bytes() == przed
    assert odpal(s, tmp_path / "a.xlsx", "--zapisz", tmp_path / "a.xlsx").returncode != 0


def test_sprawdzenie_kontrahenta():
    s = runpy.run_path(skrypt("sprawdzenie-kontrahenta", "sprawdz.py"))
    assert s["nip_ok"]("1234563218") and not s["nip_ok"]("1234567890") and not s["nip_ok"]("123")
    assert s["konto_ok"]("61109010140000071219812874") and not s["konto_ok"]("61109010140000071219812875")
    maska = "XX109010140000YYY123XXXXXX"
    assert s["na_liscie"]("61109010140000071123812874", [maska])
    assert not s["na_liscie"]("61109010140000071999812874", [maska])


# --- migracja ---------------------------------------------------------------------------------------------------------
def test_migracja_dodaje_pliki():
    i = inspect(silnik())
    assert "procedury_pliki" in i.get_table_names()
    for t in ("procedury", "procedury_wersje"):
        assert "pliki" in {c["name"] for c in i.get_columns(t)}


def test_usunieta_umiejetnosc_wraca_z_wersjami_i_plikami(api):
    um.zapisz(OLA, "raport", "1. Krok.", opis="o", zakres="zespol", nowe={"skrypt.py": SKRYPT})
    um.zapisz(OLA, "raport", "2. Inny krok.", opis="o", zakres="zespol")
    (id_,) = [u["id"] for u in api.get("/ai/umiejetnosci").json()["umiejetnosci"] if u["nazwa"] == "raport"]
    znak = api.delete(f"/ai/umiejetnosci/{id_}").json()["cofnij"]
    assert all(p.nazwa != "raport" for p in pamiec.procedury(OLA))
    r = api.post("/ai/umiejetnosci/przywroc", json={"znak": znak})
    assert r.status_code == 200 and r.json()["opis"] == "raport", r.text
    (p,) = [p for p in pamiec.procedury(OLA) if p.nazwa == "raport"]
    assert "Inny krok" in p.tresc and p.wersja == 2 and um.pliki(OLA, p) == {"skrypt.py": SKRYPT}
    assert api.get("/ai/pamiec/procedury/historia", params={"nazwa": "raport", "zakres": "zespol"}).json()
    assert api.post("/ai/umiejetnosci/przywroc", json={"znak": znak}).status_code == 409


def test_cofnij_nie_nadpisuje_nowej_umiejetnosci_o_tej_nazwie(api):
    um.zapisz(OLA, "raport", "stara", opis="o", zakres="zespol")
    (id_,) = [u["id"] for u in api.get("/ai/umiejetnosci").json()["umiejetnosci"] if u["nazwa"] == "raport"]
    znak = api.delete(f"/ai/umiejetnosci/{id_}").json()["cofnij"]
    um.zapisz(OLA, "raport", "nowa", opis="o", zakres="zespol")
    r = api.post("/ai/umiejetnosci/przywroc", json={"znak": znak})
    assert r.status_code == 409 and "nowa umiejętność" in r.json()["detail"]
    assert [p.tresc for p in pamiec.procedury(OLA) if p.nazwa == "raport"] == ["nowa"]
