"""Windows z podstawionym systemem: to samo na prawdziwym sprawdza tests/windows/test_system.py."""

import ctypes
import hashlib
import os
import re
import shutil
import ssl
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import certifi
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from openkamil import pamiec_procesow, pliki_zlecen, pomocnicy, prawa_windows, procesy, siec_firmowa, windows
from openkamil.ai import instalator
from openkamil.przegladarka import okno
from openkamil.przegladarka.przegladarki import Lista
from openkamil.rutyny import pora

SIEC = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", *siec_firmowa.CERTYFIKATY)


@pytest.fixture
def bez_sieci(monkeypatch):
    for k in SIEC:
        monkeypatch.setenv(k, "x")  # żeby po teście wróciło to, co było
        monkeypatch.delenv(k)
        monkeypatch.delenv(k.lower(), raising=False)
    monkeypatch.setattr(windows, "_nasze", {})
    monkeypatch.setattr(windows, "_pac", {})
    monkeypatch.setattr(windows, "_wykrywanie", windows._Wykrywanie())
    monkeypatch.setattr(windows, "_zmiana_sieci", threading.Event())
    monkeypatch.setattr(windows, "certyfikaty_firmy", list)


def zajety(winerror: int) -> PermissionError:
    e = PermissionError(13, "zajęty")
    e.winerror = winerror
    return e


def test_podmiana_czeka_na_antywirusa_ale_nie_na_zawsze():
    bledy = [zajety(32), zajety(5)]
    zrobione = []

    def podmien(a, b):
        if bledy:
            raise bledy.pop()
        zrobione.append((a, b))

    windows.cierpliwie(podmien)("a", "b")
    assert zrobione == [("a", "b")]

    def nigdy(*_):
        raise zajety(32)

    with pytest.raises(PermissionError):
        windows.cierpliwie(nigdy, czas_s=0.05)("a", "b")
    with pytest.raises(FileNotFoundError):
        windows.cierpliwie(os.replace)("/nie/ma", "/nie/ma/tez")


def test_folder_zamknietej_przegladarki_znika_gdy_jej_procesy_puszcza_pliki(monkeypatch, tmp_path):
    """Usunięcie przeglądarki Kamila tuż po zamknięciu jej okna: proces w tle jeszcze trzyma plik, a skasowany plik
    chwilę zostaje w folderze (WinError 145)."""
    nie_pusty = OSError(41, "folder nie jest pusty")
    nie_pusty.winerror = 145
    bledy = [zajety(32), nie_pusty]
    prawdziwe = shutil.rmtree

    def rmtree(p, *a, **k):
        if bledy:
            raise bledy.pop(0)
        prawdziwe(p, *a, **k)

    monkeypatch.setattr(os, "replace", os.replace)  # po teście wracają zwykłe
    monkeypatch.setattr(os, "rename", os.rename)
    monkeypatch.setattr(shutil, "rmtree", rmtree)
    windows._cierpliwe_pliki()
    lista = Lista(tmp_path)
    b = lista.dodaj("Firma B")["id"]
    profil = lista.profil(b)
    (profil / "Default").mkdir(parents=True)
    lista.usun(b)
    assert not bledy and not profil.exists()


@pytest.mark.parametrize(
    ("wpis", "zmienne"),
    [
        (
            "proxy.firma.pl:8080",
            {"HTTP_PROXY": "http://proxy.firma.pl:8080", "HTTPS_PROXY": "http://proxy.firma.pl:8080"},
        ),
        ("http=a:80;https=b:443;ftp=c:21", {"HTTP_PROXY": "http://a:80", "HTTPS_PROXY": "http://b:443"}),
        ("socks=s:1080", {"ALL_PROXY": "socks5://s:1080"}),
        ("a:80;b:80", {"HTTP_PROXY": "http://a:80", "HTTPS_PROXY": "http://a:80"}),
        ("", {}),
    ],
)
def test_adres_posrednika_z_ustawien(wpis, zmienne):
    assert windows._serwery(wpis) == zmienne


def test_wyjatki_czyta_reszta_kamila():
    w = windows._wyjatki("*.firma.pl;10.*;192.168.*.*;<local>;intranet;http://stary")
    assert w == [".firma.pl", "10.0.0.0/8", "192.168.0.0/16", "intranet", "stary"]
    env = {"HTTPS_PROXY": "http://p:80", "NO_PROXY": ",".join(w)}
    assert siec_firmowa.wyjscie("https", "crm.firma.pl", env) is None
    assert siec_firmowa.wyjscie("https", "10.1.2.3", env) is None
    assert siec_firmowa.wyjscie("https", "claude.ai", env).host == "p"


def test_siec_z_windowsa_trafia_do_programow_ai_i_znika_po_wyjsciu_z_firmy(monkeypatch, tmp_path, bez_sieci):
    u = {"ProxyEnable": 1, "ProxyServer": "p:8080", "ProxyOverride": "*.firma.pl"}
    monkeypatch.setattr(windows, "_ustawienia_internetu", lambda: u)
    monkeypatch.setattr(windows, "certyfikaty_firmy", lambda: [b"certyfikat"])
    plik = tmp_path / "Zażółć" / "c.pem"
    windows.odswiez_siec(plik)
    zm = siec_firmowa.dla_programu_ai()
    assert zm["HTTPS_PROXY"] == "http://p:8080" and zm["NO_PROXY"] == ".firma.pl,localhost,127.0.0.1,::1"
    assert zm["NODE_EXTRA_CA_CERTS"] == zm["CODEX_CA_CERTIFICATE"] == str(plik)
    assert siec_firmowa.certyfikaty_firmy().count("BEGIN CERTIFICATE") == 1
    u["ProxyEnable"] = 0
    monkeypatch.setattr(windows, "certyfikaty_firmy", list)
    windows.odswiez_siec(plik)
    assert siec_firmowa.dla_programu_ai() == {}


def test_zmienne_czlowieka_wygrywaja(monkeypatch, tmp_path, bez_sieci):
    monkeypatch.setenv("HTTPS_PROXY", "http://moj:1")
    monkeypatch.setattr(windows, "_ustawienia_internetu", lambda: {"ProxyEnable": 1, "ProxyServer": "p:8080"})
    windows.odswiez_siec(tmp_path / "c.pem")
    assert os.environ["HTTPS_PROXY"] == "http://moj:1" and "HTTP_PROXY" not in os.environ


def test_skrypt_sieci_firmowej_a_bez_niego_zwykly_wpis(monkeypatch, bez_sieci):
    u = {"AutoConfigURL": "http://wpad/pac", "ProxyEnable": 1, "ProxyServer": "zapas:1"}
    monkeypatch.setattr(windows, "_ustawienia_internetu", lambda: u)
    pytania = []
    monkeypatch.setattr(windows, "_z_pac", lambda a: pytania.append(a) or "z-pac:3128")
    assert windows.posrednik()["HTTPS_PROXY"] == "http://z-pac:3128"
    assert windows.posrednik() and pytania == ["http://wpad/pac"]  # skryptu nie pobieramy co minutę
    windows._pac.clear()
    monkeypatch.setattr(windows, "_z_pac", lambda a: "")
    assert windows.posrednik()["HTTPS_PROXY"] == "http://zapas:1"


def test_posrednik_wykryty_w_sieci_bez_zadnego_adresu_w_ustawieniach(monkeypatch, bez_sieci):
    siec = ["10.0.0.5"]
    monkeypatch.setattr(windows, "_adresy", lambda: tuple(siec))
    monkeypatch.setattr(windows, "_ustawienia_internetu", lambda: {"wykrywaj": True})
    pytania = []
    monkeypatch.setattr(windows, "_z_pac", lambda a: pytania.append(a) or "wpad.firma:3128")
    assert windows.posrednik()["HTTPS_PROXY"] == "http://wpad.firma:3128"
    assert windows.posrednik() and pytania == [""]  # tej samej sieci nie przeszukujemy co minutę
    windows._zmiana_sieci.clear()
    siec[0] = "192.168.1.7"  # laptop wrócił do domu
    monkeypatch.setattr(windows, "_z_pac", lambda a: "")
    windows.posrednik()
    assert windows._zmiana_sieci.wait(5) and windows.posrednik() == {}


def test_dlugie_szukanie_posrednika_nie_wstrzymuje_startu(monkeypatch, bez_sieci):
    znalazl = threading.Event()
    monkeypatch.setattr(windows, "CZEKAJ_NA_SIEC_S", 0.05)
    u = {"wykrywaj": True, "ProxyEnable": 1, "ProxyServer": "wpisany:1"}
    monkeypatch.setattr(windows, "_ustawienia_internetu", lambda: u)
    monkeypatch.setattr(windows, "_z_pac", lambda a: znalazl.wait(10) and "wpad.firma:3128")
    assert windows.posrednik()["HTTPS_PROXY"] == "http://wpisany:1"
    assert not windows._zmiana_sieci.is_set()
    znalazl.set()
    assert windows._zmiana_sieci.wait(5)  # Kamil bierze wynik od razu, nie dopiero za minutę
    assert windows.posrednik()["HTTPS_PROXY"] == "http://wpad.firma:3128"


def test_wykryty_posrednik_trafia_do_kamila_od_razu(monkeypatch, tmp_path, bez_sieci):
    razy, petla = [], []
    monkeypatch.setattr(windows, "_cierpliwe_pliki", lambda: None)
    monkeypatch.setattr(prawa_windows, "tylko_to_konto", lambda f: None)

    def odswiez(_plik):
        razy.append(1)
        if len(razy) == 3:
            raise SystemExit  # kończy pętlę

    monkeypatch.setattr(windows, "odswiez_siec", odswiez)
    watek = lambda target, **k: SimpleNamespace(start=lambda: petla.append(target))  # noqa: E731
    monkeypatch.setattr(windows.threading, "Thread", watek)
    monkeypatch.setattr(windows, "CO_ILE_S", 0.01)
    windows.wlacz(tmp_path)
    monkeypatch.setattr(windows, "CO_ILE_S", 60)
    windows._zmiana_sieci.set()
    monkeypatch.setattr(windows._zmiana_sieci, "clear", lambda: None)
    with pytest.raises(SystemExit):
        petla[0]()
    assert len(razy) == 3 and len(petla) == 1  # start Windowsa rusza w tle tylko pilnowanie sieci


def certyfikat(nazwa: str, urzad: bool = True, dni: int = 30) -> bytes:
    klucz = ec.generate_private_key(ec.SECP256R1())
    kto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nazwa)])
    od = datetime.now(UTC) - timedelta(days=60)
    c = x509.CertificateBuilder().subject_name(kto).issuer_name(kto).public_key(klucz.public_key())
    c = c.serial_number(x509.random_serial_number()).not_valid_before(od)
    c = c.not_valid_after(datetime.now(UTC) + timedelta(days=dni))
    c = c.add_extension(x509.BasicConstraints(ca=urzad, path_length=None), critical=True)
    return c.sign(klucz, hashes.SHA256()).public_bytes(serialization.Encoding.DER)


def test_tylko_certyfikaty_dodane_przez_firme(monkeypatch):
    firma, zwykly = certyfikat("Firma Root"), certyfikat("DigiCert")
    inne = [certyfikat("Microsoft Root Authority"), certyfikat("Stary", dni=-1), certyfikat("Serwer", urzad=False)]
    mail = certyfikat("Do poczty")
    magazyny = {
        "AuthRoot": [(zwykly, "x509_asn", True)],
        "ROOT": [
            *((c, "x509_asn", True) for c in (firma, zwykly, *inne, b"nie certyfikat")),
            (firma, "x509_asn", {ssl.Purpose.SERVER_AUTH.oid}),
            (mail, "x509_asn", {"1.3.6.1.5.5.7.3.4"}),
        ],
    }
    # Wgrane ręcznie do głównego magazynu, ale z listy Microsoftu albo z listy przeglądarek: to nie firma.
    swiat = certyfikat("Netrust Root CA 2")
    pem = re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", certifi.contents(), re.S)
    magazyny["ROOT"] += [(c, "x509_asn", True) for c in (swiat, ssl.PEM_cert_to_DER_cert(pem[0]))]
    monkeypatch.setattr(
        windows,
        "_lista_microsoftu",
        lambda: b"lista\x04\x14" + hashlib.sha1(swiat, usedforsecurity=False).digest() + b"0",
    )
    monkeypatch.setattr(ssl, "enum_certificates", magazyny.__getitem__, raising=False)
    assert windows.certyfikaty_firmy() == [firma]


class Icu:
    def ucal_getDefaultTimeZone(self, gdzie, _ile, _blad):
        for i, z in enumerate("Europe/Warsaw"):
            gdzie[i] = ord(z)
        return 13


class Jadro:
    def GlobalMemoryStatusEx(self, adres):
        adres._obj.cala, adres._obj.zajete_procent = 16 * 1024**3, 70
        return 1


def test_pamiec_i_strefa(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda n: Jadro() if n == "kernel32" else Icu(), raising=False)
    monkeypatch.delenv("TZ", raising=False)
    assert pora.strefa_komputera() == "Europe/Warsaw"
    assert pomocnicy.wolna_pamiec() == 30
    assert pamiec_procesow._fizyczna() == 16 * 1024**3
    monkeypatch.setattr(procesy, "pamiec", lambda pid: pid * 10)
    assert pamiec_procesow.Rodzina(7).zajete() == 70


def test_przegladarka_na_windowsie(monkeypatch, tmp_path):
    monkeypatch.setattr(procesy, "NA_WINDOWS", True)
    for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        monkeypatch.setenv(k, str(tmp_path / k))
    assert okno.znajdz() is None and "Programy" not in okno.brak_przegladarki()
    edge = tmp_path / "PROGRAMFILES(X86)" / "Microsoft/Edge/Application/msedge.exe"
    chrome = tmp_path / "LOCALAPPDATA" / "Google/Chrome/Application/chrome.exe"
    for p in (edge, chrome):
        p.parent.mkdir(parents=True)
        p.touch()
        assert okno.znajdz() == p


def test_eksplorator_zaznacza_plik_ze_spacja(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    polecenia = []
    monkeypatch.setattr(pliki_zlecen.subprocess, "Popen", lambda a, **_: polecenia.append(a))
    pliki_zlecen.pokaz_w_folderze(Path("C:/Jan Żak/Oferta 1.docx"))
    assert polecenia == [f'explorer /select,"{Path("C:/Jan Żak/Oferta 1.docx")}"']


def test_program_ai_podmieniony_mimo_ze_dziala(monkeypatch, tmp_path):
    cel = tmp_path / "claude.exe"
    cel.write_bytes(b"stary")
    prawdziwa = os.replace

    def dzialajacy(a, b):
        if Path(b).exists():
            raise zajety(5)
        prawdziwa(a, b)

    monkeypatch.setattr(os, "replace", dzialajacy)
    instalator._zapisz(tmp_path, "claude.exe", b"nowy")
    assert cel.read_bytes() == b"nowy" and len(list(tmp_path.iterdir())) == 2
    monkeypatch.setattr(os, "replace", prawdziwa)
    instalator._zapisz(tmp_path, "claude.exe", b"nowszy")
    assert [p.read_bytes() for p in tmp_path.iterdir()] == [b"nowszy"]


JA = "S-1-5-21-1-2-3-1001"


@pytest.mark.parametrize(
    ("sddl", "obcy"),
    [
        (f"D:AI(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)(A;OICIID;FA;;;{JA})", set()),  # profil człowieka
        ("D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)", set()),  # tak tworzy folder Python z prawami 0700
        ("D:AI(A;OICIID;FA;;;BA)(A;OICIID;0x1200a9;;;BU)(A;ID;LC;;;AU)", {"BU", "AU"}),  # zwykły folder na C:
        (f"D:(D;;FA;;;WD)(A;;FA;;;{JA})(XA;;FR;;;S-1-5-21-9;(@User.x==1))", {"S-1-5-21-9"}),
        ("D:(A;;FA;;;LA)", {"LA"}),
        ("D:NO_ACCESS_CONTROL", {"WD"}),  # dysk bez uprawnień, np. FAT
        ("", {"WD"}),
    ],
)
def test_kto_poza_mna_czyta_folder(sddl, obcy):
    assert prawa_windows._obcy(sddl, JA) == obcy


def test_wbudowany_administrator_to_tez_ja():
    assert prawa_windows._obcy("D:(A;;FA;;;LA)", "S-1-5-21-1-2-3-500") == set()


def test_start_pilnuje_folderu_danych_a_blad_go_nie_zatrzymuje(monkeypatch, tmp_path):
    foldery = []

    def pilnuj(f):
        foldery.append(f)
        raise OSError("dysk FAT")

    monkeypatch.setattr(windows, "_cierpliwe_pliki", lambda: None)
    monkeypatch.setattr(windows, "odswiez_siec", lambda plik: None)
    monkeypatch.setattr(windows.threading, "Thread", lambda **k: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(prawa_windows, "tylko_to_konto", pilnuj)
    windows.wlacz(tmp_path / "Dane żółte")
    assert foldery == [tmp_path / "Dane żółte"] and foldery[0].is_dir()


def exe(sciezka, rodzaj):
    """Początek pliku .exe: 2 to program okienkowy, 3 konsolowy."""
    naglowek = b"MZ".ljust(0x3C, b"\0") + (0x80).to_bytes(4, "little")
    sciezka.write_bytes(naglowek.ljust(0x80, b"\0") + b"PE\0\0" + bytes(20 + 68) + rodzaj.to_bytes(2, "little"))
    return str(sciezka)


def test_anulowanie_logowania_nie_zamyka_przegladarki(monkeypatch, tmp_path):
    konsola, okno = exe(tmp_path / "codex.exe", 3), exe(tmp_path / "msedge.exe", 2)
    pliki = {10: konsola, 11: konsola, 12: okno, 13: okno, 14: None, 99: konsola}
    rodzice = {0: 0, 10: 1, 11: 10, 12: 11, 13: 12, 14: 11, 99: 1}
    zamkniete = []

    def zamknij(pid, _sygnal):
        zamkniete.append(pid)
        if pid == 14:
            raise ProcessLookupError

    monkeypatch.setattr(procesy, "NA_WINDOWS", True)
    system = SimpleNamespace(rodzice=lambda: rodzice, plik=pliki.get, start=lambda pid: pid, polecenie=lambda pid: "")
    monkeypatch.setattr(procesy, "_windows", lambda: system)
    monkeypatch.setattr(procesy.os, "kill", zamknij)
    procesy.zakoncz_bez_okien(10)
    assert sorted(zamkniete) == [10, 11, 14]
