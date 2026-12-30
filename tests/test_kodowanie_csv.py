"""Kodowanie CSV: nowy plik zawsze w UTF-8 ze znacznikiem, plik człowieka zostaje w swoim (kodowanie_csv.py)."""

import json
import os

import pytest

from openkamil import config, dysk, kodowanie_csv, komputer, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.system import NA_WINDOWS

mac = pytest.mark.skipif(not komputer.dostepny(), reason="na tym komputerze nie ma piaskownicy")
BOM = b"\xef\xbb\xbf"
TABELA = "Miasto;Ulica;Kwota\nŁódź;Żółta;12,50\nKraków;Świętej Gertrudy;7,00\n"
DOPISANE = "WÓŻ;Źródlana;3,10\n"


def _plik(tmp_path, nazwa, dane: bytes):
    p = tmp_path / nazwa
    p.write_bytes(dane)
    return p


@pytest.mark.parametrize("kod", ["utf-8", "utf-8-sig", "cp1250", "iso8859_2", "utf-16"])
def test_nowy_plik_zawsze_utf8_ze_znacznikiem(tmp_path, kod):
    p = _plik(tmp_path, "nowy.csv", TABELA.encode(kod))
    kodowanie_csv.ujednolic(p)
    assert p.read_bytes() == BOM + TABELA.encode()
    assert not kodowanie_csv.ujednolic(p)  # drugi raz nie ma czego zmieniać


def test_zmienia_sie_samo_kodowanie(tmp_path):
    tekst = 'a;"b\r\nc"\r\n007;1,50\r\n\r\n=1+1;"x""y"'
    p = _plik(tmp_path, "nowy.csv", tekst.encode())
    p.chmod(0o640)
    assert kodowanie_csv.ujednolic(p)
    assert p.read_bytes() == BOM + tekst.encode()
    assert NA_WINDOWS or p.stat().st_mode & 0o777 == 0o640  # Windows nie ma takich praw, plik dziedziczy je z folderu
    assert [x.name for x in tmp_path.iterdir()] == ["nowy.csv"]


# ISO z dopiskiem w Windows-1250 pomijamy: tych dwóch w jednym pliku nie da się rozróżnić na pewno.
@pytest.mark.parametrize(
    "baza, dopisek",
    [("utf-8", "utf-8"), ("utf-8", "cp1250"), ("utf-8-sig", "utf-8"), ("utf-8-sig", "cp1250")]
    + [("cp1250", "utf-8"), ("cp1250", "cp1250"), ("iso8859_2", "utf-8")],
)
def test_dopisane_wiersze_w_kodowaniu_pliku(tmp_path, baza, dopisek):
    wzor = _plik(tmp_path, "klienci.csv", TABELA.encode(baza))
    p = _plik(tmp_path, "nowa.csv", TABELA.encode(baza) + DOPISANE.encode(dopisek))
    kodowanie_csv.ujednolic(p, wzor)
    assert p.read_bytes() == (TABELA + DOPISANE).encode(baza)


@pytest.mark.parametrize("windows", [True, False])
@pytest.mark.parametrize("baza", ["utf-8", "cp1250", "utf-16"])
def test_konce_linii_czlowieka_wracaja_po_programie_z_windowsa(tmp_path, monkeypatch, baza, windows):
    monkeypatch.setattr(kodowanie_csv, "WINDOWS", windows)
    wzor = _plik(tmp_path, "klienci.csv", TABELA.encode(baza))
    calosc = TABELA + DOPISANE
    # Program przepisał cały plik albo dopisał do niego jeden wiersz.
    for nowa in (calosc.replace("\n", "\r\n"), TABELA + DOPISANE.replace("\n", "\r\n")):
        p = _plik(tmp_path, "nowa.csv", nowa.encode())
        kodowanie_csv.ujednolic(p, wzor)
        assert p.read_bytes() == (calosc if windows else nowa).encode(baza)


def test_crlf_w_pliku_czlowieka_i_w_nowym_zostaje(tmp_path, monkeypatch):
    monkeypatch.setattr(kodowanie_csv, "WINDOWS", True)
    crlf = (TABELA + DOPISANE).replace("\n", "\r\n").encode()
    p = _plik(tmp_path, "nowa.csv", crlf)
    kodowanie_csv.ujednolic(p, _plik(tmp_path, "klienci.csv", TABELA.replace("\n", "\r\n").encode()))
    assert p.read_bytes() == crlf
    kodowanie_csv.ujednolic(p)
    assert p.read_bytes() == BOM + crlf


def test_znak_spoza_starego_kodowania_nie_ginie(tmp_path):
    wzor = _plik(tmp_path, "a.csv", TABELA.encode("cp1250"))
    p = _plik(tmp_path, "b.csv", (TABELA + "Ελλάδα;x;1\n").encode())
    assert kodowanie_csv.ujednolic(p, wzor)
    assert p.read_bytes() == BOM + (TABELA + "Ελλάδα;x;1\n").encode()


def test_plik_bez_polskich_liter(tmp_path):
    wzor = _plik(tmp_path, "a.csv", b"a;b\n1;2\n")
    p = _plik(tmp_path, "b.csv", b"a;b\n1;2\n3;4\n")
    assert not kodowanie_csv.ujednolic(p, wzor)  # dalej nie ma w nim czego kodować
    p.write_bytes("a;b\n1;2\nŁódź;4\n".encode("cp1250"))
    assert kodowanie_csv.ujednolic(p, wzor) and p.read_bytes() == BOM + "a;b\n1;2\nŁódź;4\n".encode()


@pytest.mark.parametrize("dane", [b"", b"PK\x03\x04\x00\x00\xff\xfe\x81", "Москва;Улица\nКиев;1\n".encode("cp1251")])
def test_nieczytelnego_pliku_nie_rusza(tmp_path, dane):
    p = _plik(tmp_path, "x.csv", dane)
    assert not kodowanie_csv.ujednolic(p) and p.read_bytes() == dane


def test_wzor_to_ta_sama_nazwa_albo_ta_sama_tabela(tmp_path):
    stary = _plik(tmp_path, "klienci.csv", TABELA.encode("cp1250"))
    inny = _plik(tmp_path, "inny.csv", "Numer;Świadek\n1;Ćma\n2;Żuk\n".encode("cp1250"))
    nowy = _plik(tmp_path, "klienci_2.csv", (TABELA + DOPISANE).encode())
    assert kodowanie_csv.wzor(nowy, [inny, stary]) == stary
    assert kodowanie_csv.wzor(nowy, [inny]) is None
    (tmp_path / "w").mkdir()
    assert kodowanie_csv.wzor(_plik(tmp_path / "w", "inny.csv", b"x;y\n1;2\n"), [stary, inny]) == inny


# --- w prawdziwym narzędziu -------------------------------------------------------------------------------------------


@pytest.fixture
def praca():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", autor="UANIA"))
    yield p
    narzedzia.zamknij(token)


def _kod(p, kod):
    wynik, blad = narzedzia.wywolaj(p, "kod_uruchom", {"kod": kod})
    assert not blad, wynik
    return wynik


@mac
@pytest.mark.parametrize("kod", ["cp1250", "utf-8", "utf-8-sig"])
def test_program_kamila_i_nowy_plik(praca, kod):
    w = _kod(praca, f"open('do_watku/nowy.csv', 'w', encoding='{kod}').write({TABELA!r})")
    [p] = praca.pliki
    konce = os.linesep.encode()  # nowy plik ma końce linii takie jak każdy inny na tym komputerze
    assert p.read_bytes() == BOM + TABELA.encode().replace(b"\n", konce)
    assert ("utf-8-sig" in w) is (kod != "utf-8-sig")
    # Następny krok dopisuje po swojemu i plik dalej jest w jednym kodowaniu.
    _kod(praca, f"open('do_watku/nowy.csv', 'a', encoding='cp1250').write({DOPISANE!r})")
    assert p.read_bytes() == BOM + (TABELA + DOPISANE).encode().replace(b"\n", konce)


@mac
def test_nowa_wersja_zalacznika_zostaje_w_jego_kodowaniu(praca, tmp_path):
    praca.wejscie = tmp_path / "zal"
    praca.wejscie.mkdir()
    _plik(praca.wejscie, "klienci.csv", TABELA.encode("cp1250"))
    w = _kod(
        praca,
        "t = open('zalaczniki/klienci.csv', encoding='cp1250').read()\n"
        f"open('do_watku/klienci_nowi.csv', 'w', encoding='utf-8').write(t + {DOPISANE!r})",
    )
    assert praca.pliki, w
    assert praca.pliki[0].read_bytes() == (TABELA + DOPISANE).encode("cp1250")


@pytest.mark.usefixtures("najpierw_karta")
@mac
@pytest.mark.parametrize("kod", ["cp1250", "utf-8", "utf-8-sig"])
@pytest.mark.parametrize("nazwa", ["Klienci.csv", "wynik.csv"])
def test_dopisanie_do_pliku_na_macu(tmp_path, monkeypatch, kod, nazwa):
    (tmp_path / "Kosz").mkdir()
    monkeypatch.setattr(dysk, "kosz", lambda: tmp_path / "Kosz")
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    migruj()
    root = tmp_path / "Dokumenty"
    root.mkdir()
    cel = _plik(root, "Klienci.csv", TABELA.encode(kod))
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(root)]))
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T", autor="U"),
        kto="slack:T:U",
        miejsce=Miejsce("slack", "T", "C", "1"),
        slowa=("dopisz klienta",),
    )
    w = {"nazwa": "dysk_otworz", "argumenty": {"plik": str(cel), "importuj": True}}
    assert not narzedzia.wywolaj(p, "narzedzia_wywolaj", w)[1]
    _kod(
        p,
        f"t = open('do_watku/Klienci.csv', encoding='{kod}').read()\n"
        f"open('do_watku/{nazwa}', 'w', encoding='utf-8').write(t + {DOPISANE!r})",
    )
    w = {"nazwa": "dysk_zmien", "argumenty": {"akcja": "nadpisz", "plik": nazwa, "cel": str(cel)}}
    wynik, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", w)
    assert not blad, wynik
    assert szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert cel.read_bytes() == (TABELA + DOPISANE).encode(kod)
