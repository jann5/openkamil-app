"""To, czego nie pokaże Mac: prawdziwe pliki, pamięć, strefa, ustawienia sieci i okno przeglądarki Windowsa."""

import http.server
import os
import shutil
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import pamiec_procesow, pliki_zlecen, pomocnicy, prawa_windows, procesy, windows  # noqa: E402
from openkamil.ai import instalator  # noqa: E402
from openkamil.przegladarka import okno  # noqa: E402
from openkamil.rutyny import pora  # noqa: E402
from tests.system import tylko_wlasciciel  # noqa: E402

GB = 1024**3


def test_pamiec_i_strefa(monkeypatch):
    monkeypatch.delenv("TZ", raising=False)
    cala, wolne = windows.pamiec()
    assert GB < cala < 4096 * GB and 0 <= wolne <= 100, (cala, wolne)
    assert pamiec_procesow._fizyczna() == cala and pomocnicy.wolna_pamiec() is not None
    nazwa = windows.strefa()
    assert nazwa and pora._znana(nazwa), nazwa
    assert pora.strefa_komputera() == nazwa


def test_podmiana_czeka_az_ktos_zamknie_plik(tmp_path):
    stary, nowy = tmp_path / "zażółć gęślą.json", tmp_path / "nowy"
    stary.write_text("stary", "utf-8")
    nowy.write_text("nowy", "utf-8")
    f = stary.open("rb")
    with pytest.raises(PermissionError):
        os.replace(nowy, stary)
    threading.Timer(0.5, f.close).start()
    windows.cierpliwie(os.replace)(nowy, stary)
    assert stary.read_text("utf-8") == "nowy"


def test_folder_znika_gdy_program_w_tle_pusci_plik(tmp_path):
    folder = tmp_path / "Profil żółty"
    (folder / "Default").mkdir(parents=True)
    f = (folder / "Default" / "Cookies").open("wb")
    with pytest.raises(PermissionError):
        shutil.rmtree(folder)
    threading.Timer(0.5, f.close).start()
    windows.cierpliwie(shutil.rmtree, windows.CZEKAJ_FOLDER_S, windows.ZAJETY_FOLDER)(folder)
    assert not folder.exists()


def test_nowa_wersja_programu_ktory_dziala(tmp_path):
    folder = tmp_path / "Żółć i spacja"
    ping = Path(os.environ["SYSTEMROOT"]) / "System32" / "PING.EXE"
    cel = instalator._zapisz(folder, "claude.exe", ping.read_bytes())
    p = subprocess.Popen([str(cel), "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL)  # noqa: S603
    try:
        time.sleep(0.5)
        assert p.poll() is None, p.returncode
        instalator._zapisz(folder, "claude.exe", b"nowy")
        assert cel.read_bytes() == b"nowy" and p.poll() is None
    finally:
        p.kill()
        p.wait()
    instalator._zapisz(folder, "claude.exe", b"nowszy")
    assert [x.name for x in folder.iterdir()] == ["claude.exe"]


@pytest.fixture
def ustawienia(monkeypatch):
    """Osobny klucz rejestru: ustawień sieci tego komputera test nie rusza."""
    import winreg

    klucz = r"Software\OpenKamil-test-sieci"
    monkeypatch.setattr(windows, "USTAWIENIA", klucz)
    monkeypatch.setattr(windows, "_pac", {})
    monkeypatch.setattr(windows, "_wykrywa_sam", lambda: False)

    def ustaw(**co):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, klucz) as k:
            for nazwa, w in co.items():
                winreg.SetValueEx(k, nazwa, 0, winreg.REG_DWORD if isinstance(w, int) else winreg.REG_SZ, w)

    ustaw()
    yield ustaw
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, klucz)


def test_posrednik_z_rejestru(ustawienia):
    assert windows.posrednik() == {}
    ustawienia(ProxyEnable=1, ProxyServer="p.firma:8080", ProxyOverride="*.firma;<local>")
    assert windows.posrednik() == {
        "HTTP_PROXY": "http://p.firma:8080",
        "HTTPS_PROXY": "http://p.firma:8080",
        "NO_PROXY": ".firma,localhost,127.0.0.1,::1",
    }


def test_skrypt_sieci_firmowej_wykonuje_windows(ustawienia):
    class Pac(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            tresc = b'function FindProxyForURL(u, h) { return h == "api.anthropic.com" ? "PROXY pac.firma:3128" : "DIRECT"; }'
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ns-proxy-autoconfig")
            self.send_header("Content-Length", str(len(tresc)))
            self.end_headers()
            self.wfile.write(tresc)

        def log_message(self, *_):
            pass

    serwer = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pac)
    threading.Thread(target=serwer.serve_forever, daemon=True).start()
    adres = f"http://127.0.0.1:{serwer.server_port}/proxy.pac"
    try:
        assert windows._z_pac(adres, "https://example.com/") == ""
        ustawienia(AutoConfigURL=adres)
        assert windows.posrednik().get("HTTPS_PROXY") == "http://pac.firma:3128"
    finally:
        serwer.shutdown()


def test_windows_szuka_posrednika_w_sieci():
    """Tutaj żadnego nie ma, więc wynik jest pusty. Liczy się, że Windows przyjmuje oba pytania i odpowiada."""
    assert isinstance(windows._wykrywa_sam(), bool)
    assert windows._z_pac("") == ""
    assert windows._adresy()


def test_certyfikaty_nie_rosna_na_zwyklym_windowsie():
    """Także tam, gdzie ktoś wgrał do głównego magazynu wszystkie zwykłe urzędy świata, jak na maszynach do budowania."""
    from cryptography import x509

    firmowe = [x509.load_der_x509_certificate(d).subject.rfc4514_string() for d in windows.certyfikaty_firmy()]
    w_magazynie = len(ssl.enum_certificates("ROOT"))
    assert len(firmowe) < 5, (f"lista Microsoftu: {len(windows._lista_microsoftu())} B", w_magazynie, firmowe[:40])


def test_folder_danych_poza_profilem_zamyka_sie_dla_innych():
    """Folder prosto na C: czyta każde konto. Po starcie Kamila tylko to jedno, także pliki, które już tam były."""
    folder = Path(os.environ["SYSTEMDRIVE"] + "\\") / f"Kamil próba {os.getpid()}"
    folder.mkdir()
    try:
        stary = folder / "klucz.json"
        stary.write_text("{}")
        assert prawa_windows.obcy(folder) and prawa_windows.obcy(stary), prawa_windows.zapis(folder)
        prawa_windows.tylko_to_konto(folder)
        nowy = folder / "nowe" / "token.json"
        nowy.parent.mkdir()
        nowy.write_text("{}")
        for p in (folder, stary, nowy):
            tylko_wlasciciel(p)
        assert stary.read_text() == "{}"
        przed = prawa_windows.zapis(folder)
        prawa_windows.tylko_to_konto(folder)
        assert prawa_windows.zapis(folder) == przed
    finally:
        shutil.rmtree(folder)


def test_okno_przegladarki(tmp_path):
    binarka = okno.znajdz()
    assert binarka, [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    strona = tmp_path / "Zażółć strona.html"
    strona.write_text("<meta charset=utf-8><title>Próba</title><h1>Gęślą jaźń</h1>", "utf-8")
    p = okno.Przegladarka(binarka, tmp_path / "profil Żak", ("--headless=new",))
    try:
        karta = p.nowa_karta(strona.as_uri())
        p.czekaj(karta)
        wynik = p.polecenie_karty(karta, "Runtime.evaluate", {"expression": "document.body.innerText"})
        assert wynik["result"]["value"].strip() == "Gęślą jaźń", (str(binarka), wynik)
        assert p.zrzut(karta)[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0")
    finally:
        if p._proces:
            procesy.zakoncz(p._proces.pid)
        shutil.rmtree(tmp_path / "profil Żak", ignore_errors=True)


def test_eksplorator_dostaje_cala_sciezke(tmp_path, monkeypatch):
    plik = tmp_path / "Oferta dla Żak, 1.txt"
    plik.write_text("x", "utf-8")
    polecenia = []
    prawdziwy = subprocess.Popen
    monkeypatch.setattr(pliki_zlecen.subprocess, "Popen", lambda a, **k: polecenia.append(a) or prawdziwy(a, **k))
    pliki_zlecen.pokaz_w_folderze(plik)
    assert polecenia == [f'explorer /select,"{plik}"']
