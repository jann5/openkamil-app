"""Własny serwer od polecenia do połączonego Kamila: prawdziwe narzędzia i podpisy, atrapa sieci i Dockera.

Najważniejsze jest to, czego instalator nie robi: przy złym kodzie, podpisie albo cudzym kontenerze nie rusza niczego."""

import base64
import hashlib
import hmac
import http.server
import io
import json
import os
import platform
import shutil
import signal
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("fcntl", reason="instalator własnego serwera działa na samym serwerze, czyli na Linuksie")

from deploy.wlasny import wydanie as pakowanie
from openkamil.serwer_wlasny import instalator, klucz_compose, maszyna, polecenia, skrzynka, wydanie
from openkamil.serwer_wspolny import aktualizacja, klucz_danych

REPO = Path(__file__).parent.parent
KOD = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQ"
SKROT = {w: f"sha256:{w * 64}" for w in "123"}
OBRAZ = {w: f"ghcr.io/jann5/openkamil-serwer@{s}" for w, s in SKROT.items()}


def odszyfruj(kod: str, dane: str) -> dict:
    """Druga strona skrzynki: okno. Ten sam klucz, więc zaszyfrowanie szyfrogramu z tym samym nonce oddaje treść."""
    b = base64.urlsafe_b64decode(dane + "=" * (-len(dane) % 4))
    nonce, szyfrogram, znacznik = b[:16], b[16:-32], b[-32:]
    k = skrzynka._hkdf(skrzynka.z_kodu(kod), nonce, b"openkamil/skrzynka/tresc/1", 1024 + 32)
    assert hmac.compare_digest(hmac.new(k[1024:], nonce + szyfrogram, hashlib.sha256).digest(), znacznik)
    return json.loads(bytes(x ^ y for x, y in zip(szyfrogram, k, strict=False)))


class Siec:
    """openkamil.com z plikami wydania i skrzynką."""

    def __init__(self, pliki: Path):
        self.pliki, self.skrzynki, self.wpisy, self.wygasla, self.zadania = pliki, {}, [], False, []
        self.kod = KOD
        siec = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _oddaj(self, kod, tresc=b"{}"):
                self.send_response(kod)
                self.send_header("Content-Length", str(len(tresc)))
                self.end_headers()
                self.wfile.write(tresc)

            def do_GET(self):
                siec.zadania.append(self.path)
                p = siec.pliki / Path(self.path).name
                self._oddaj(200, p.read_bytes()) if p.is_file() else self._oddaj(404)

            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                siec.zadania.append(self.path)
                if siec.wygasla:
                    return self._oddaj(410)
                if siec.skrzynki.setdefault(self.path, d["proba"]) != d["proba"]:
                    return self._oddaj(409)
                siec.wpisy.append(d["dane"])
                self._oddaj(200)

        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.adres = f"http://127.0.0.1:{self.s.server_port}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()

    def stany(self):
        """Co zobaczyło okno przy ostatniej instalacji."""
        return [odszyfruj(self.kod, w) for w in self.wpisy]


class Gniazdo(socketserver.ThreadingUnixStreamServer):
    """Docker od strony pobierania: oddaje obraz tylko pod skrótem, który zna rejestr."""

    daemon_threads = True

    def __init__(self, t: "Test", sciezka: str):
        self.rejestr, self.pobrania, self.zla_warstwa = {SKROT["1"]}, 0, False
        g = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def address_string(self):
                return "gniazdo"

            def do_POST(self):
                g.pobrania += 1
                self.send_response(200)
                self.end_headers()
                skrot = self.path.rpartition("tag=")[2].replace("%3A", ":")
                if skrot not in g.rejestr:
                    odp = [{"error": "manifest unknown"}]
                elif g.zla_warstwa:
                    odp = [{"error": "filesystem layer verification failed for digest sha256:00"}]
                else:
                    odp = [{"status": "Downloading", "id": "a", "progressDetail": {"current": n}} for n in (10, 90)]
                    t.docker_ustaw(obrazy=[*t.docker()["obrazy"], f"ghcr.io/jann5/openkamil-serwer@{skrot}"])
                self.wfile.write(b"".join(json.dumps(o).encode() + b"\n" for o in odp))

        super().__init__(sciezka, H)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Test:
    __test__ = False

    def __init__(self, b: Path, mp: pytest.MonkeyPatch):
        if not (REPO / "tests" / "atrapa_dockera.py").exists():
            pytest.skip("ta kopia nie ma udawanego Dockera; z prawdziwym sprawdza to deploy/wlasny/proba")
        self.b, self.pliki = b, b / "r2"
        self.pliki.mkdir()
        self.siec = Siec(self.pliki)
        self.gdzie = Path(tempfile.mkdtemp(prefix="ok-", dir="/tmp"))  # ścieżka gniazda ma limit około 100 znaków
        self.gniazdo = Gniazdo(self, str(self.gdzie / "d.sock"))
        opcje = '["name=seccomp,profile=builtin","name=cgroupns"]'
        self.docker_ustaw(
            **{"kontener": None, "volume": [], "network": [], "obrazy": [], "chore": [], "psuje_baze": []},
            pracuje=False,
            version="29.5.2",
            context=f"unix://{self.gdzie}/d.sock",
            info={"{{json .SecurityOptions}}": opcje, "{{.DockerRootDir}}": str(b)},
            polacz={"adres": "https://openkamil.com/start/#p=tajne", "wazne_do": 1790000000},
            lacznosc={"polaczony": True, "urzadzen": 1},
            polaczone={"ai": True},
            programy={"dziala": True},
        )
        bin_ = b / "bin"
        bin_.mkdir()
        (bin_ / "docker").write_text(
            f'#!/bin/sh\nPYTHONPATH="{REPO}/src" exec "{sys.executable}" "{REPO}/tests/atrapa_dockera.py" "$@"\n'
        )
        (bin_ / "docker").chmod(0o755)
        mp.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
        mp.setenv("ATRAPA_DOCKERA", str(b))
        for n in ("wydania", "obcy"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(b / n)], check=True)
            typ, klucz = (b / f"{n}.pub").read_text().split()[:2]
            (b / f"{n}.klucz").write_text(f"wydania@openkamil {typ} {klucz}\n")
        self.maszyna = b / "var/openkamil"
        self.polecenie = b / "bin2/openkamil"
        (b / "var").mkdir()
        mp.setattr(polecenia, "Maszyna", self._nowa_maszyna)
        for modul in (maszyna, instalator, polecenia):
            mp.setattr(modul, "dane", lambda n: zipfile.ZipFile(self.pyz).read(f"openkamil/serwer_wlasny/dane/{n}"))
        mp.setattr(platform, "system", lambda: "Linux")
        mp.setattr(maszyna, "_pamiec_mb", lambda: 8000)
        mp.setattr(wydanie, "PRZERWY_S", (0, 0))
        mp.setattr(aktualizacja.Aktualizacja.__init__, "__defaults__", (lambda s: None,))
        mp.setattr(polecenia, "_uprzedz_o_starcie", lambda: None)
        mp.setattr(os, "execv", self._zamien_program)
        self.mp = mp
        self.wydaj("1", 1)
        self.wgraj_narzedzia(self.pliki / "narzedzia-1.pyz")

    def docker(self) -> dict:
        return json.loads((self.b / "docker.json").read_text())

    def docker_ustaw(self, **k):
        p = self.b / "docker.json"
        p.write_text(json.dumps({**(json.loads(p.read_text()) if p.exists() else {}), **k}))

    def polecenia_dockera(self) -> str:
        p = self.b / "polecenia.log"
        return p.read_text() if p.exists() else ""

    def wydaj(self, wersja, numer, klucz="wydania", **k):
        """Drogą wydającego: pakowanie, a potem podpis."""
        publiczny = self.b / "wydania.klucz"
        pakowanie.spakuj(wersja, OBRAZ[wersja], 100, publiczny, self.pliki, self.siec.adres, k, numer)
        pakowanie.podpisz(self.pliki, self.b / klucz)

    def wgraj_narzedzia(self, pyz):
        self.pyz = Path(pyz)
        self.mp.setattr(sys, "argv", [str(pyz)])

    def _nowa_maszyna(self):
        self.biezaca = maszyna.Maszyna(self.maszyna, self.polecenie, self.b / "apparmor/profil")
        return self.biezaca

    def _zamien_program(self, program, a):
        assert not os.get_inheritable(self.biezaca._blokada.fileno())  # prawdziwe execv samo puszcza blokadę
        self.biezaca.zwolnij()
        self.wgraj_narzedzia(a[2])
        raise SystemExit(polecenia.main(a[3:]))

    def instaluj(self, kod=KOD) -> int:
        self.siec.kod = kod
        self.siec.wpisy.clear()
        self.mp.setattr(sys, "stdin", io.StringIO(kod + "\n"))
        return polecenia.main(["instaluj", "pl"])

    def openkamil(self, *a) -> int:
        try:
            return polecenia.main(list(a))
        except SystemExit as e:
            return e.code

    @property
    def stan(self) -> dict:
        return json.loads((self.maszyna / "stan.json").read_text())

    @property
    def dane(self) -> Path:
        return self.b / "openkamil-dane"

    def pisz(self, notatka="faktura od Ani"):
        with sqlite3.connect(self.dane / "openkamil.db") as b:
            b.execute("CREATE TABLE alembic_version (version_num TEXT)")
            b.execute("INSERT INTO alembic_version VALUES ('stary')")
            b.execute("CREATE TABLE notatki (t TEXT)")
            b.execute("INSERT INTO notatki VALUES (?)", (notatka,))

    def notatki(self, wolumen="openkamil-dane"):
        with sqlite3.connect(self.b / wolumen / "openkamil.db") as b:
            return [n for (n,) in b.execute("SELECT t FROM notatki")]

    def nietknieta(self) -> bool:
        """Ani śladu po instalatorze."""
        d = self.docker()
        return not (self.maszyna.exists() or self.polecenie.exists() or d["kontener"] or d["volume"] or d["network"])


@pytest.fixture
def t(tmp_path, monkeypatch):
    sygnaly = {s: signal.getsignal(s) for s in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)}
    t = Test(tmp_path, monkeypatch)
    yield t
    for s, h in sygnaly.items():
        signal.signal(s, h)
    t.siec.s.shutdown()
    t.gniazdo.shutdown()
    shutil.rmtree(t.gdzie)


# --- droga człowieka ----------------------------------------------------------------------------------------------------
def test_od_polecenia_do_polaczonego_kamila(t, capfd):
    assert t.instaluj() == 0
    stany = t.siec.stany()
    assert list(dict.fromkeys(s["stan"] for s in stany)) == ["instaluje", "uruchamia", "polaczony"]
    assert {"sprawdzam", "pobieram", "wgrywam"} <= {s.get("krok") for s in stany}
    assert stany[-1]["adres"] == "https://openkamil.com/start/#p=tajne" and stany[-1]["wersja"] == "1"
    assert [s["nr"] for s in stany] == sorted({s["nr"] for s in stany})
    start = t.docker()["kontener"]["polecenie"]
    for zamkniecie in ("--read-only", "no-new-privileges", "unless-stopped", "OPENKAMIL_TRYB_DOSTAWCOW=client_runtime"):
        assert zamkniecie in start
    assert not {"--publish", "-p", "--privileged"} & set(start) and "docker.sock" not in " ".join(start)
    assert klucz_danych.odczytaj(t.maszyna / "klucz-danych") and not (t.dane / "klucz-danych").exists()
    assert (t.maszyna.stat().st_mode & 0o777, (t.maszyna / "stan.json").stat().st_mode & 0o777) == (0o700, 0o600)
    assert os.access(t.polecenie, os.X_OK)


def test_kod_i_adres_parowania_nie_zostaja_nigdzie(t, capfd):
    assert t.instaluj() == 0
    wyszlo = "".join(capfd.readouterr()) + t.polecenia_dockera() + "".join(t.siec.zadania)
    na_dysku = b"".join(p.read_bytes() for p in t.maszyna.rglob("*") if p.is_file())
    for tajne in (KOD, "#p=tajne"):
        assert tajne not in wyszlo and tajne.encode() not in na_dysku
    assert not any(tajne in w for w in t.siec.wpisy for tajne in (KOD, "tajne"))


def test_bez_kodu_paruje_w_terminalu(t, capfd):
    assert t.instaluj("") == 0
    assert "kod QR" in capfd.readouterr().out and not t.siec.wpisy


# --- ataki i awarie -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("powod", ["zuzyty", "wygasl", "zly"])
def test_zly_kod_konczy_zanim_cokolwiek_ruszy(t, capfd, powod):
    if powod == "zuzyty":
        skrzynka.Skrzynka(polecenia.Instalator(polecenia.Maszyna()).c, KOD).zajmij()
    t.siec.wygasla = powod == "wygasl"
    assert t.instaluj("za-krotki" if powod == "zly" else KOD) == 2
    assert t.nietknieta() and not t.polecenia_dockera()
    assert "Niczego tu nie zmieniłem" in capfd.readouterr().err


def test_opis_podpisany_obcym_kluczem_nie_wchodzi(t):
    t.wydaj("1", 2, klucz="obcy")
    assert t.instaluj() == 1
    assert t.siec.stany()[-1]["powod"] == "zly_podpis"
    assert not t.docker()["kontener"] and not t.gniazdo.pobrania and not t.polecenie.exists()


def test_opis_zmieniony_po_podpisie_nie_wchodzi(t):
    p = t.pliki / "wydanie.json"
    p.write_text(p.read_text().replace(SKROT["1"], SKROT["2"]))
    assert t.instaluj() == 1 and t.siec.stany()[-1]["powod"] == "zly_podpis" and not t.gniazdo.pobrania


def test_podpis_z_innej_przestrzeni_nie_wchodzi(t):
    """Ten sam klucz podpisuje też obrazy naszego hostingu: tamtego podpisu nie da się użyć tutaj."""
    (t.pliki / "wydanie.json.sig").unlink()
    a = ["ssh-keygen", "-Y", "sign", "-f", str(t.b / "wydania"), "-n", "openkamil-obraz", str(t.pliki / "wydanie.json")]
    subprocess.run(a, check=True, capture_output=True)
    assert t.instaluj() == 1 and t.siec.stany()[-1]["powod"] == "zly_podpis"


def test_podmieniony_obraz_nie_rusza(t):
    t.gniazdo.zla_warstwa = True
    assert t.instaluj() == 1
    assert t.siec.stany()[-1]["powod"] == "zly_podpis" and not t.docker()["kontener"]


def test_starsze_wydanie_nie_cofa_serwera(t, capfd):
    """Prawdziwy podpis, ale stary opis: ktoś podsuwa wersję z dziurą."""
    t.gniazdo.rejestr |= {SKROT["2"]}
    t.wydaj("2", 20)
    assert t.instaluj() == 0
    t.wydaj("1", 10)
    assert t.openkamil("aktualizuj") == 1
    assert "starszy" in capfd.readouterr().err and t.docker()["kontener"]["obraz"] == OBRAZ["2"]


@pytest.mark.parametrize("cudze", ["volume", "network", "kontener", "polecenie", "stan"])
def test_cudze_rzeczy_o_naszej_nazwie_zostaja(t, cudze):
    if cudze == "polecenie":
        t.polecenie.parent.mkdir()
        t.polecenie.write_text("#!/bin/sh\necho cudze\n")
    elif cudze == "stan":
        t.maszyna.mkdir()
        (t.maszyna / "stan.json").write_text('{"centrala": 1}')  # serwer z naszego hostingu
    elif cudze == "kontener":
        t.docker_ustaw(kontener={"obraz": "cudzy"})
    else:
        t.docker_ustaw(**{cudze: ["openkamil-dane" if cudze == "volume" else "openkamil"]})
    przed = t.docker()
    assert t.instaluj() == 1 and t.siec.stany()[-1]["powod"] == "zajete"
    assert t.docker() == przed
    assert cudze != "polecenie" or "cudze" in t.polecenie.read_text()


def test_przerwane_pobieranie_i_drugie_uruchomienie(t):
    t.gniazdo.rejestr.clear()
    assert t.instaluj() == 1 and t.siec.stany()[-1]["powod"] == "brak_sieci" and t.gniazdo.pobrania == 3
    t.gniazdo.rejestr.add(SKROT["1"])
    assert t.instaluj("Z" * 43) == 0 and t.docker()["kontener"]


def test_ctrl_c_w_trakcie_startu_i_drugie_uruchomienie(t):
    prawdziwy = aktualizacja.Aktualizacja._wstal

    def _ctrl_c(self):
        signal.raise_signal(signal.SIGINT)

    t.mp.setattr(aktualizacja.Aktualizacja, "_wstal", _ctrl_c)
    assert t.instaluj() == 130 and t.siec.stany()[-1]["powod"] == "przerwano"
    klucz = (t.maszyna / "klucz-danych").read_bytes()
    t.mp.setattr(aktualizacja.Aktualizacja, "_wstal", prawdziwy)
    assert t.instaluj("Z" * 43) == 0
    assert (t.maszyna / "klucz-danych").read_bytes() == klucz and t.gniazdo.pobrania == 1


def test_druga_instalacja_na_istniejacych_danych_to_aktualizacja(t):
    assert t.instaluj() == 0
    t.pisz()
    klucz = (t.maszyna / "klucz-danych").read_bytes()
    t.gniazdo.rejestr.add(SKROT["2"])
    t.wydaj("2", 2)
    t.wgraj_narzedzia(t.pliki / "narzedzia-2.pyz")
    assert t.instaluj("Z" * 43) == 0
    assert (t.notatki(), t.stan["wersja"], t.stan["poprzedni"]) == (["faktura od Ani"], "2", OBRAZ["1"])
    assert (t.maszyna / "klucz-danych").read_bytes() == klucz


def test_dane_bez_klucza_zostaja_nietkniete(t):
    assert t.instaluj() == 0
    t.pisz()
    (t.maszyna / "klucz-danych").unlink()
    assert t.instaluj("Z" * 43) == 1 and t.siec.stany()[-1]["powod"] == "brak_klucza"
    assert t.notatki() == ["faktura od Ani"] and not (t.maszyna / "klucz-danych").exists()


def test_bez_polaczenia_nie_ma_sukcesu(t):
    t.docker_ustaw(polacz="nie_polaczony")
    assert t.instaluj() == 1
    assert t.siec.stany()[-1]["powod"] == "bez_polaczenia" and t.docker()["kontener"]


def test_malo_pamieci_i_dysku_mowi_przed_pobieraniem(t):
    t.mp.setattr(maszyna, "_pamiec_mb", lambda: 1000)
    assert t.instaluj() == 1 and t.siec.stany()[-1]["powod"] == "malo_pamieci" and t.nietknieta()


# --- aktualizacje -------------------------------------------------------------------------------------------------------
def test_aktualizacja_najpierw_wymienia_narzedzia(t):
    assert t.instaluj() == 0
    t.pisz()
    t.gniazdo.rejestr.add(SKROT["2"])
    t.wydaj("2", 2, NOWA_ZMIENNA="1")  # nowa wersja chce być uruchomiona inaczej niż stara
    assert t.openkamil("aktualizuj") == 0
    assert t.docker()["kontener"]["obraz"] == OBRAZ["2"] and "NOWA_ZMIENNA=1" in t.docker()["kontener"]["polecenie"]
    assert t.notatki() == ["faktura od Ani"] and t.stan["numer"] == 2


def test_nowa_wersja_nie_wstaje_i_wraca_poprzednia_z_baza(t, capfd):
    assert t.instaluj() == 0
    t.pisz()
    t.gniazdo.rejestr.add(SKROT["2"])
    t.docker_ustaw(chore=[OBRAZ["2"]], psuje_baze=[OBRAZ["2"]])
    t.wydaj("2", 2)
    assert t.openkamil("aktualizuj") == 1
    assert "wróciła poprzednia" in capfd.readouterr().err
    assert (t.docker()["kontener"]["obraz"], t.notatki(), t.stan["numer"]) == (OBRAZ["1"], ["faktura od Ani"], 1)
    assert (t.maszyna / "ostatni-blad.log").exists() and OBRAZ["2"] not in t.docker()["obrazy"]


def test_zanik_pradu_w_polowie_aktualizacji(t, capfd):
    assert t.instaluj() == 0
    t.pisz()
    (t.maszyna / "stan.json").write_text(json.dumps({**t.stan, "aktualizacja": {"etap": "stop", "obraz": OBRAZ["2"]}}))
    t.docker_ustaw(kontener=None)
    assert t.openkamil("status") == 1 and "przerwana" in capfd.readouterr().out
    assert t.openkamil("start") == 0
    assert t.docker()["kontener"]["obraz"] == OBRAZ["1"] and t.stan["aktualizacja"] is None


# --- polecenie na co dzień ----------------------------------------------------------------------------------------------
def test_status_mowi_prawde(t, capfd):
    assert t.instaluj() == 0
    capfd.readouterr()
    assert t.openkamil("status") == 0 and "jest połączenie" in capfd.readouterr().out
    t.docker_ustaw(lacznosc={"polaczony": False, "urzadzen": 1})
    t.gniazdo.rejestr.add(SKROT["2"])
    t.wydaj("2", 2)
    assert t.openkamil("status") == 1
    wyszlo = capfd.readouterr().out
    assert "brak połączenia" in wyszlo and "nowsza wersja 2" in wyszlo


WSTAJE = {"Health": {"Status": "starting"}}


def test_zaraz_po_starcie_status_i_aktualizacja_pytaja_samego_kamila(t, capfd):
    """Docker mówi jeszcze „starting”, a Kamil już odpowiada: człowiek dostaje prawdę, a nie „uruchamia się”."""
    assert t.instaluj() == 0
    t.docker_ustaw(stan=WSTAJE)
    ile = t.polecenia_dockera().count("--detach")
    capfd.readouterr()
    assert t.openkamil("status") == 0
    wyszlo = capfd.readouterr().out
    assert "chwilę czekam" in wyszlo and "Kamil 1: działa" in wyszlo and "jest połączenie" in wyszlo
    assert t.openkamil("aktualizuj") == 0 and "Masz najnowszą wersję" in capfd.readouterr().out
    assert t.polecenia_dockera().count("--detach") == ile  # działającego Kamila nie stawia od nowa


def test_status_czeka_az_kamil_wstanie_i_sie_polaczy(t, capfd, monkeypatch):
    assert t.instaluj() == 0
    t.docker_ustaw(stan=WSTAJE, chore=[OBRAZ["1"]], lacznosc={"polaczony": False, "urzadzen": 1})
    spal = []

    def spij(s):
        spal.append(s)
        if len(spal) == 2:
            t.docker_ustaw(chore=[])
        if len(spal) == 4:
            t.docker_ustaw(lacznosc={"polaczony": True, "urzadzen": 1})

    monkeypatch.setattr(time, "sleep", spij)
    assert t.openkamil("status") == 0 and len(spal) == 4
    assert "jest połączenie" in capfd.readouterr().out


def test_kamil_ktory_nie_wstaje_nie_udaje_ze_dziala(t, capfd, monkeypatch):
    assert t.instaluj() == 0
    t.docker_ustaw(stan=WSTAJE, chore=[OBRAZ["1"]])
    monkeypatch.setattr(instalator, "CZEKAM_NA_START_S", 0.5)
    monkeypatch.setattr(time, "sleep", lambda s, spij=time.sleep: spij(0.1))
    capfd.readouterr()
    assert t.openkamil("status") == 1
    wyszlo = capfd.readouterr().out
    assert "dalej się uruchamia" in wyszlo and "działa" not in wyszlo
    # Padł w czasie czekania: mówi o tym od razu.
    monkeypatch.setattr(instalator, "CZEKAM_NA_START_S", 60)
    monkeypatch.setattr(time, "sleep", lambda s: t.docker_ustaw(stan={"Running": True, "Restarting": True}))
    assert t.openkamil("status") == 1 and "nie może się uruchomić" in capfd.readouterr().out


@pytest.mark.parametrize("co", ["status", "aktualizuj"])
def test_wylaczony_docker_to_nie_brak_kamila(t, capfd, co):
    assert t.instaluj() == 0
    capfd.readouterr()
    (t.b / "bin/docker").write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n")
    assert t.openkamil(co) == 1
    wyszlo = "".join(capfd.readouterr())
    assert "sudo systemctl start docker" in wyszlo and "nie ma go" not in wyszlo


def test_status_mowi_czego_kamil_nie_zrobi_bez_profilu_apparmor(t, capfd, monkeypatch):
    t.docker_ustaw(info={**t.docker()["info"], "{{json .SecurityOptions}}": '["name=apparmor","name=seccomp"]'})
    czym = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: None if n == "apparmor_parser" else czym(n, *a, **k))
    assert t.instaluj() == 0 and t.stan["apparmor"] == "unconfined"
    capfd.readouterr()
    assert t.openkamil("status") == 0 and "Programy i strony" not in capfd.readouterr().out  # tu profil nie przeszkadza
    t.docker_ustaw(programy={"dziala": False})
    assert t.openkamil("status") == 0
    wyszlo = capfd.readouterr().out
    assert "AppArmor" in wyszlo and "apt install apparmor" in wyszlo and "sudo openkamil restart" in wyszlo

    # Właściciel doinstalował pakiet: restart wgrywa profil i zakłada kontener na nowo, dane zostają.
    t.pisz()
    (t.b / "apparmor").mkdir()
    (t.b / "bin/apparmor_parser").write_text("#!/bin/sh\nexit 0\n")
    (t.b / "bin/apparmor_parser").chmod(0o755)
    monkeypatch.setattr(shutil, "which", czym)
    assert t.openkamil("restart") == 0 and t.stan["apparmor"] == "profil"
    assert "apparmor=profil" in t.docker()["kontener"]["polecenie"] and t.notatki()
    ile = t.polecenia_dockera().count("--detach")
    assert t.openkamil("restart") == 0 and t.polecenia_dockera().count("--detach") == ile  # nic się nie zmieniło


def test_status_bez_programow_z_innego_powodu_nie_zwala_na_apparmor(t, capfd):
    assert t.instaluj() == 0
    t.docker_ustaw(programy={"dziala": False})
    capfd.readouterr()
    assert t.openkamil("status") == 0
    wyszlo = capfd.readouterr().out
    assert "max_user_namespaces" in wyszlo and "AppArmor" not in wyszlo
    t.docker_ustaw(programy=None)  # starszy Kamil nie zna tego pytania
    assert t.openkamil("status") == 0 and "Programy i strony" not in capfd.readouterr().out


def test_kopia_i_przywrocenie(t, tmp_path, capfd):
    assert t.instaluj() == 0
    t.pisz()
    kopia = tmp_path / "kopia.tar.gz"
    assert t.openkamil("kopia", str(kopia)) == 0
    assert kopia.stat().st_mode & 0o777 == 0o600
    assert t.openkamil("kopia", str(kopia)) == 1  # nie nadpisuje
    with sqlite3.connect(t.dane / "openkamil.db") as b:
        b.execute("DELETE FROM notatki")
    assert t.openkamil("przywroc", str(kopia)) == 0
    nowy = t.stan["wolumen"]
    assert nowy != "openkamil-dane" and t.notatki(nowy) == ["faktura od Ani"] and t.notatki() == []
    assert t.docker()["kontener"]["wolumen"] == nowy and t.stan["odlozone"] == [["openkamil-dane", "klucz-danych"]]
    assert t.openkamil("restart") == 0 and t.openkamil("kopia", str(tmp_path / "druga.tar.gz")) == 0


def test_zla_kopia_niczego_nie_zmienia(t, tmp_path, capfd):
    assert t.instaluj() == 0
    t.pisz()
    zla = tmp_path / "zla.tar.gz"
    zla.write_bytes(b"to nie jest kopia")
    przed = (t.docker()["kontener"], t.stan)
    ile = t.polecenia_dockera().count("--detach")
    assert t.openkamil("przywroc", str(zla)) == 1
    assert (t.docker()["kontener"], t.stan) == przed and t.docker()["volume"] == ["openkamil-dane"]
    assert t.polecenia_dockera().count("--detach") == ile  # Kamil nawet się nie zatrzymał
    assert not list(t.maszyna.glob("klucz-openkamil*"))


def test_odinstalowanie_zostawia_dane_a_ponowna_instalacja_je_znajduje(t, capfd):
    assert t.instaluj() == 0
    t.pisz()
    assert t.openkamil("odinstaluj") == 0
    d = t.docker()
    assert (d["kontener"], d["network"], d["obrazy"], d["volume"]) == (None, [], [], ["openkamil-dane"])
    assert not t.polecenie.exists() and (t.maszyna / "klucz-danych").exists()
    assert t.instaluj("Z" * 43) == 0 and t.notatki() == ["faktura od Ani"]


def test_dane_znikaja_dopiero_po_wpisaniu_slowa(t, monkeypatch, capfd):
    assert t.instaluj() == 0
    t.pisz()
    slowo = ["nie\n"]
    prawdziwy = open
    monkeypatch.setattr(
        polecenia, "open", lambda p, *a: io.StringIO(slowo[0]) if p == "/dev/tty" else prawdziwy(p, *a), raising=False
    )
    assert t.openkamil("odinstaluj", "--razem-z-danymi") == 1 and t.notatki()
    slowo[0] = "usuwam\n"
    assert t.openkamil("odinstaluj", "--razem-z-danymi") == 0 and t.nietknieta()


def test_bez_instalacji_polecenia_niczego_nie_robia(t):
    for a in ("status", "start", "stop", "aktualizuj", "kopia", "odinstaluj"):
        assert t.openkamil(a) == 1
    assert t.openkamil("bzdura") == 2 and t.nietknieta() and not t.polecenia_dockera()


# --- to, co wychodzi do ludzi -------------------------------------------------------------------------------------------
def test_narzedzia_dzialaja_bez_bibliotek_projektu(t):
    for python in {sys.executable, "/usr/bin/python3"}:
        if Path(python).exists():
            r = subprocess.run([python, "-I", "-S", str(t.pyz), "--help"], capture_output=True, text=True, cwd=t.b)
            assert r.returncode == 0 and "status" in r.stdout, r.stderr


def test_te_same_zrodla_daja_te_same_narzedzia(t):
    klucz, u = (t.b / "wydania.klucz").read_bytes(), {"adres": "https://openkamil.com", "srodowisko": {}}
    assert pakowanie.narzedzia(klucz, u) == pakowanie.narzedzia(klucz, u)
    assert b"PRIVATE" not in t.pyz.read_bytes()


def test_szyfr_zgadza_sie_z_przekaznikiem():
    w = json.loads((REPO / "deploy/przekaznik/skrzynka.wektor.json").read_text())
    kod = skrzynka.z_kodu(w["kod"])
    assert skrzynka.id_skrzynki(kod) == w["id"]
    nonce = base64.urlsafe_b64decode(w["dane"] + "=" * (-len(w["dane"]) % 4))[:16]
    assert skrzynka.zaszyfruj(kod, w["jawne"], nonce) == w["dane"]


def test_klucz_compose_nie_zaklada_drugiego_klucza_do_starych_danych(tmp_path):
    klucz, dane = tmp_path / "klucz" / "klucz-danych", tmp_path / "dane"
    klucz.parent.mkdir()
    dane.mkdir()
    assert klucz_compose.main(klucz, dane) == 0
    pierwszy = klucz.read_bytes()
    assert klucz_compose.main(klucz, dane) == 0 and klucz.read_bytes() == pierwszy
    klucz.unlink()
    (dane / "openkamil.db").write_bytes(b"x")
    assert klucz_compose.main(klucz, dane) == klucz_danych.KOD_ZLEGO_KLUCZA and not klucz.exists()


def _skrypt(t, wejscie, **k):
    """serwer.sh jak z `curl … | bash`, z podstawionym `uname`, `id` i `sudo`."""
    b = t.b / "bin3"
    b.mkdir(exist_ok=True)
    for n, tresc in {
        "uname": "echo Linux",
        "id": "echo 0",
        "python3": f'case "$*" in *"openkamil.pyz instaluj"*) printf "%s\\n" "$*" >"{t.b}/argumenty"; env >"{t.b}/srodowisko"; '
        f'cat >"{t.b}/wejscie";; *) exec "{sys.executable}" "$@";; esac',
    }.items():
        (b / n).write_text(f"#!/bin/sh\n{tresc}\n")
        (b / n).chmod(0o755)
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", **k}
    return subprocess.run(["bash"], input=wejscie, capture_output=True, text=True, env=env, cwd=t.b)


def test_skrypt_podaje_kod_tylko_wejsciem(t):
    skrypt = (t.pliki / "serwer.sh").read_text()
    r = _skrypt(t, f"OPENKAMIL_KOD={KOD} OPENKAMIL_JEZYK=pl\n{skrypt}")
    assert r.returncode == 0, r.stderr
    assert (t.b / "wejscie").read_text() == KOD + "\n"
    assert (t.b / "argumenty").read_text().split()[-2:] == ["instaluj", "pl"]
    for miejsce in ((t.b / "argumenty").read_text(), (t.b / "srodowisko").read_text(), r.stdout, r.stderr):
        assert KOD not in miejsce


@pytest.mark.parametrize("co", ["wydanie.json", "narzedzia-1.pyz"])
def test_skrypt_nie_uruchamia_podmienionych_plikow(t, co):
    with open(t.pliki / co, "ab") as f:
        f.write(b" ")
    r = _skrypt(t, (t.pliki / "serwer.sh").read_text(), LANG="pl_PL.UTF-8", LC_ALL="")
    assert r.returncode == 1 and "niczego nie zmieniłem" in r.stderr and not (t.b / "argumenty").exists()


def test_urwany_skrypt_niczego_nie_robi(t):
    """`curl | bash` z zerwanym łączem: całość jest w funkcjach, a wywołanie w ostatniej linii."""
    skrypt = (t.pliki / "serwer.sh").read_text()
    for ile in (len(skrypt) // 3, len(skrypt) - 20):
        _skrypt(t, skrypt[:ile])
        assert not (t.b / "argumenty").exists() and not [z for z in t.siec.zadania if "wydanie" in z]


@pytest.mark.parametrize(
    ("stany", "wstala"), [(["pada"] * 100, False), (["pada", "wstaje"] * 6 + ["dziala"] * 50, True)]
)
def test_wersja_ktora_pada_w_kolko_nie_czeka_do_konca_a_powolny_start_tak(stany, wstala):
    """Zepsuta wersja wraca po minucie, a nie po dziesięciu. Kilka potknięć przy starcie jeszcze nic nie znaczy."""
    czas, kolejne = [], iter(stany)

    class Kontener:
        def stan(self):
            self.teraz = next(kolejne)
            return self.teraz

        def w_srodku(self, *_, **__):
            return {"dziala": self.teraz == "dziala"}

    a = aktualizacja.Aktualizacja(Kontener(), {}, lambda: None, czas.append)
    a.wstaje_s = 600
    assert a._wstal() is wstala
    assert wstala or sum(czas) <= 90
