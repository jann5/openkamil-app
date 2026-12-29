"""Kontakt do klienta z plików, które Kamil niedawno czytał: bez zgadywania, dla tej osoby i zawsze z pliku. Dane fikcyjne."""

from datetime import date

import openpyxl
import pytest
from fastapi.testclient import TestClient

from openkamil import config, dane_osoby, kontakt_z_plikow, narzedzia, o_kliencie
from openkamil.app import utworz_api
from openkamil.db import sesja
from openkamil.karta_klienta import karta, skrot
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.przechowywanie import KATALOGI_PLIKOW
from tests.test_listy import DM, JAN_DM, KANAL, OLA_DM, baza, praca  # noqa: F401

DZIS = date(2026, 12, 10)
JA = Gdzie(WLASCICIEL, None)
CSV = """Klient;Telefon;E-mail;Opiekun
Kwiaciarnia Malwa;600 100 200;malwa@example.com;Ola
Nowak;600 300 400;nowak@example.com;Jan
Nowak Transport;600 500 600;biuro@transport.example;Jan
"""


def czytaj(p, narzedzie="plik_czytaj", /, **a):
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == narzedzie)
    w = narzedzia._uruchom(p, n, a)
    return w if isinstance(w, str) else w[0]


def z_zalacznikiem(tmp_path, g=OLA_DM, nazwa="klienci.csv", tresc=CSV, folder="wejscie"):
    k = tmp_path / folder
    k.mkdir(exist_ok=True)
    f = k / nazwa
    f.write_text(tresc) if isinstance(tresc, str) else tresc.save(f)
    return praca(g, DM, wejscie=k), f


def kontakt(nazwa="Nowak", g=OLA_DM, **k):
    return [(x.pliki, [v for _, v in x.kontakt]) for x in karta(g, nazwa, DZIS, **k).z_plikow]


@pytest.fixture
def dysk_wlasciciela(baza, tmp_path, monkeypatch):  # noqa: F811
    root = tmp_path / "Firma"
    root.mkdir()
    (root / "klienci.csv").write_text(CSV)
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "client_runtime")
    config.ustawienia.cache_clear()
    monkeypatch.setattr("openkamil.dysk.foldery", lambda: [root])
    yield root
    config.ustawienia.cache_clear()


def test_zalacznik_z_rozmowy_zostaje_na_karcie_po_zleceniu(baza, tmp_path):  # noqa: F811
    p, f = z_zalacznikiem(tmp_path)
    assert kontakt() == []
    czytaj(p, nazwa="klienci.csv")
    f.unlink()  # po zleceniu załącznika już nie ma
    assert kontakt() == [(("klienci.csv",), ["600 300 400", "nowak@example.com"])]
    assert kontakt("Kwiaciarnię Malwa")[0][1][0] == "600 100 200"  # odmiana z rozmowy
    assert kontakt("Nowak Transport")[0][1][0] == "600 500 600" and kontakt("Nowakowski") == []
    assert kontakt_z_plikow.KATALOG in KATALOGI_PLIKOW


def test_program_ktory_przeszedl_po_zalacznikach_tez_je_czytal(baza, tmp_path):  # noqa: F811
    p, f = z_zalacznikiem(tmp_path)
    (f.parent / "faktury.csv").write_text(CSV.replace("600 300 400", "600 999 999"))
    assert kontakt_z_plikow._nazwane(p, {"kod": "open('zalaczniki/faktury.csv')"}) == [
        (f.parent / "faktury.csv", False)
    ]
    for kod in ("glob('zalaczniki/*.csv')", "os.listdir('zalaczniki')"):
        assert len(kontakt_z_plikow._nazwane(p, {"kod": kod})) == 2, kod
    assert kontakt_z_plikow._nazwane(p, {"kod": "print(2 + 2)"}) == []


def test_dwa_wpisy_zostaja_dwoma_z_nazwa_pliku(baza, tmp_path):  # noqa: F811
    p, f = z_zalacznikiem(tmp_path, tresc=CSV + "NOWAK sp. z o.o.;600 777 888;;Ola\n")
    (f.parent / "kontakty 2025.csv").write_text("Nazwa firmy,Osoba kontaktowa,Tel.\nNowak,Ewa,600300400\n")
    (f.parent / "kopia.csv").write_text(CSV)
    for n in ("klienci.csv", "kontakty 2025.csv", "kopia.csv"):
        czytaj(p, nazwa=n)
    k = karta(OLA_DM, "Nowak", DZIS)
    wpisy = {x.pliki: ([v for _, v in x.kontakt], x.wiersz) for x in k.z_plikow}
    assert wpisy == {
        ("kontakty 2025.csv",): (["Ewa", "600300400"], 2),
        ("kopia.csv", "klienci.csv"): (["600 300 400", "nowak@example.com"], None),
        ("klienci.csv",): (["600 777 888"], 5),
    }
    t = "\n".join(skrot(k, DZIS))
    assert "Pasują 3 różne wpisy" in t and "kontakty 2025.csv, wiersz 2" in t and "nie wybieraj" in t


def test_widzi_to_tylko_osoba_dla_ktorej_kamil_czytal(baza, tmp_path):  # noqa: F811
    czytaj(z_zalacznikiem(tmp_path)[0], nazwa="klienci.csv")
    assert kontakt(g=JAN_DM) == [] and kontakt(prywatnie=False) == []
    obcy, _ = z_zalacznikiem(tmp_path, g=JAN_DM)
    obcy.obcy = True
    kontakt_z_plikow.po_kroku(obcy, {"plik": "klienci.csv"})
    assert kontakt(g=JAN_DM) == []


def test_nowsza_wersja_zalacznika_zastepuje_starsza(baza, tmp_path):  # noqa: F811
    czytaj(z_zalacznikiem(tmp_path)[0], nazwa="klienci.csv")
    p, _ = z_zalacznikiem(tmp_path, tresc=CSV.replace("600 300 400", "600 000 111"), folder="nowe")
    czytaj(p, nazwa="klienci.csv")
    assert kontakt() == [(("klienci.csv",), ["600 000 111", "nowak@example.com"])]


def test_plik_z_komputera_czytamy_na_nowo_i_tylko_gdy_jest_dostep(dysk_wlasciciela, monkeypatch):
    f = dysk_wlasciciela / "klienci.csv"
    czytaj(praca(JA, None), "dysk_otworz", plik=str(f))
    assert kontakt(g=JA)[0][1][0] == "600 300 400"
    f.write_text(CSV.replace("600 300 400", "600 000 111 "))
    assert kontakt(g=JA)[0][1][0] == "600 000 111"
    with monkeypatch.context() as m:
        m.setattr("openkamil.dysk.foldery", list)  # właściciel zabrał folder
        assert kontakt(g=JA) == []
    assert kontakt(g=JA)
    f.unlink()
    assert kontakt(g=JA) == []


def test_pytanie_o_klienta_samo_zapamietuje_pliki_z_trafieniem(dysk_wlasciciela):
    (dysk_wlasciciela / "inne.csv").write_text("Klient;Telefon\nZupełnie Kto Inny;600 000 000\n")
    q = o_kliencie.Pytanie(praca(JA, None), o_kliencie.Szukany(("Nowak",)), None, 30, True, False)
    z = o_kliencie.Zrodlo("Dysk")
    o_kliencie._w_tresci(q, z, sorted(dysk_wlasciciela.iterdir()), float("inf"))
    assert [x[0] for x in kontakt(g=JA)] == [("klienci.csv",)] and kontakt("Zupełnie Kto Inny", g=JA) == []


def test_arkusz_z_tytulem_i_liczbowym_telefonem(baza, tmp_path):  # noqa: F811
    wb = openpyxl.Workbook()
    for w in (["Nasi klienci 2026"], [], ["Imię", "Nazwisko", "Komórka", "Mail"], ["Anna", "Nowak", 600300400.0, "a@x.example, b@x.example"]):  # fmt: skip
        wb.active.append(w)
    p, _ = z_zalacznikiem(tmp_path, nazwa="klienci.xlsx", tresc=wb)
    czytaj(p, nazwa="klienci.xlsx")
    assert kontakt("Anna Nowak") == [(("klienci.xlsx",), ["600300400", "a@x.example", "b@x.example"])]
    assert kontakt("Nowak") == []


def test_notatka_liczy_sie_tylko_gdy_linia_jest_o_tym_kliencie(baza, tmp_path):  # noqa: F811
    t = "Nowak: tel. 600 300 400\nNowak Transport: tel. 600 500 600\n\nMalwa\nzadzwonić przed 10\ntel. 600 100 200\n\nRozmowa z Nowak, tel. do szefa 600 000 000\n"  # noqa: E501
    p, _ = z_zalacznikiem(tmp_path, nazwa="notatki.txt", tresc=t)
    czytaj(p, nazwa="notatki.txt")
    assert kontakt() == [(("notatki.txt",), ["600 300 400"])]
    assert kontakt("Malwa") == [(("notatki.txt",), ["600 100 200"])]


def test_plik_bez_kontaktow_i_zepsuty_nie_sa_pamietane(baza, tmp_path):  # noqa: F811
    p, f = z_zalacznikiem(tmp_path, tresc="Towar;Cena\nRóża;5\n")
    (f.parent / "zepsuty.xlsx").write_bytes(b"to nie arkusz")
    kontakt_z_plikow.po_kroku(p, {"pliki": ["klienci.csv", "zepsuty.xlsx"]})
    with sesja() as s:
        assert kontakt_z_plikow._wiersze(s) == []


def test_pamietamy_ostatnie_i_znikaja_z_moimi_danymi(baza, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kontakt_z_plikow, "MAX_PLIKOW", 2)
    p, f = z_zalacznikiem(tmp_path)
    for i in range(4):
        (f.parent / f"k{i}.csv").write_text(CSV.replace("600 300 400", f"600 300 40{i}"))
        czytaj(p, nazwa=f"k{i}.csv")
    with sesja() as s:
        assert len(kontakt_z_plikow._wiersze(s)) >= 2
        kontakt_z_plikow.usun_osoby(s, ["ktos:inny:X"])
        assert kontakt_z_plikow._wiersze(s)
        kontakt_z_plikow.usun_osoby(s, [OLA_DM.osoba])
        assert not kontakt_z_plikow._wiersze(s)
    assert "kontakt_z_plikow.usun_osoby" in open(dane_osoby.__file__).read()


def test_okno_dostaje_wpisy_z_nazwa_pliku(dysk_wlasciciela):
    czytaj(praca(JA, None), "dysk_otworz", plik=str(dysk_wlasciciela / "klienci.csv"))
    okno = TestClient(
        utworz_api(), base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"}
    )
    d = okno.get("/ai/klienci/karta", params={"nazwa": "Nowak"})
    assert d.status_code == 200, d.text
    assert d.json()["z_plikow"] == [
        {
            "pliki": ["klienci.csv"],
            "wiersz": 3,
            "kontakt": [
                {"rodzaj": "telefon", "wartosc": "600 300 400"},
                {"rodzaj": "email", "wartosc": "nowak@example.com"},
            ],
        }
    ]
