"""Próba na Ubuntu po awarii idzie dalej i na końcu wypisuje wszystkie, a nie tylko pierwszą."""

import subprocess
import sys
import threading
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pty")
sys.path.append(str(Path(__file__).resolve().parents[1] / "deploy/wlasny/proba"))
import proba as wspolna  # noqa: E402
import proba_ubuntu  # noqa: E402

KROKI = (
    "przygotuj przerwana_i_dokonczona zamkniecie piaskownice drugi_telefon zadanie codzienne restart_uslug aktualizacje "
    "ataki"
)
KONIEC = "druga_instalacja usun_wszystko nic_nie_zostalo na_maszynie drugi_telefon_bez_okna"
STARE = "wydaj ze_starego_na_nowe"


@pytest.fixture
def proba(tmp_path, monkeypatch):
    """Cały scenariusz bez systemu: każdy krok tylko zapisuje, że był, a `psuje` mówi, który ma paść."""
    p = object.__new__(proba_ubuntu.ProbaUbuntu)
    p.byly, p.psuje, p.stary, p.zrobione = [], {}, None, None

    def krok(nazwa):
        def f(*a, **k):
            p.byly.append(nazwa)
            if nazwa in p.psuje:
                raise p.psuje[nazwa]

        return f

    for n in f"{KROKI} {KONIEC} {STARE} postaw dziennik".split():
        monkeypatch.setattr(p, n, krok(n), raising=False)
    return p


def test_dobra_proba_przechodzi_wszystkie_kroki_po_kolei(proba):
    proba.scenariusz()
    assert not proba.awarie and not {"postaw", "dziennik"} & set(proba.byly)
    assert list(dict.fromkeys(proba.byly)) == f"{KROKI} {KONIEC}".split()
    assert proba.byly.count("piaskownice") == 3 and proba.byly.count("zadanie") == 4


def test_po_powrocie_danych_czlowiek_laczy_ai_jeszcze_raz(proba, monkeypatch):
    """Kopia nie ma logowań do AI, więc bez tego zadanie po jej powrocie nie ma na czym ruszyć."""
    razy = []
    monkeypatch.setattr(proba, "zadanie", lambda kiedy, polacz=False: razy.append((kiedy, polacz)))
    proba.scenariusz()
    assert [k for k, polacz in razy if polacz] == ["po instalacji", "po powrocie danych"]


class TelefonPoKopii:
    def __init__(self, nazwa, serwer):
        self.nazwa, self.serwer = nazwa, serwer

    def odpowiada(self):
        return self.nazwa in self.serwer["wpuszcza"]

    def ping(self):
        if not self.odpowiada():
            raise SystemExit("Kamil nie odpowiada telefonowi")
        return {"typ": "pong"}

    def widzi_skrzynke(self):
        self.ping()
        return self.serwer["skrzynka"]


@pytest.mark.parametrize(
    ("po_powrocie", "awaria"),
    [
        ({"wpuszcza": {"nowy"}, "skrzynka": True}, None),
        ({"wpuszcza": set(), "skrzynka": True}, "nie odpowiada telefonowi"),
        ({"wpuszcza": {"nowy"}, "skrzynka": False}, "widać skrzynkę"),
        ({"wpuszcza": {"nowy", "stary"}, "skrzynka": True}, "stary link"),
    ],
)
def test_po_powrocie_kopii_nowy_telefon_widzi_dane_a_stary_link_nie_dziala(monkeypatch, po_powrocie, awaria):
    p, serwer = object.__new__(wspolna.Proba), {"wpuszcza": {"stary"}, "skrzynka": True}
    p.telefon = TelefonPoKopii("stary", serwer)

    def na_maszynie(polecenie):
        if polecenie.startswith("openkamil przywroc"):
            serwer.update(po_powrocie)
        return "sudo openkamil polacz\nUrządzenia: żadne"

    monkeypatch.setattr(wspolna, "w_kamilu", lambda kod: serwer.update(skrzynka=False))
    monkeypatch.setattr(p, "na_maszynie", na_maszynie)
    monkeypatch.setattr(p, "nowy_telefon", lambda: TelefonPoKopii("nowy", serwer))
    monkeypatch.setattr(p, "dane", lambda: True)
    if awaria:
        with pytest.raises(SystemExit, match=awaria):
            p.powrot_z_kopii()
    else:
        p.powrot_z_kopii()
        assert p.telefon.nazwa == "nowy"


def test_ze_starym_wydaniem_konczy_sie_aktualizacja_do_nowego(proba):
    proba.stary = Path("stary.tar")
    proba.scenariusz()
    koniec = "wydaj na_maszynie drugi_telefon_bez_okna ze_starego_na_nowe usun_wszystko nic_nie_zostalo"
    assert not proba.awarie and proba.byly[-6:] == koniec.split()


def test_po_awarii_ida_nastepne_kroki_a_na_koncu_jest_cala_lista(proba, capsys):
    proba.psuje = {"codzienne": RuntimeError("docker exec: nie ma"), "ataki": SystemExit("ŹLE: odmowa")}
    with pytest.raises(SystemExit) as e:
        proba.scenariusz()
    assert e.value.code == 1
    assert proba.awarie == ["codzienne: docker exec: nie ma", "ataki: ŹLE: odmowa"]
    assert {"restart_uslug", "aktualizacje", "druga_instalacja", "drugi_telefon_bez_okna"} <= set(proba.byly)
    assert proba.byly.count("postaw") == proba.byly.count("dziennik") == 2
    koniec = capsys.readouterr().out.partition("awarie: 2")[2]
    assert all(a in koniec for a in proba.awarie)


def test_bez_instalacji_nie_ma_czego_probowac(proba):
    proba.psuje = {"przerwana_i_dokonczona": SystemExit("ŹLE: kod")}
    with pytest.raises(SystemExit):
        proba.scenariusz()
    assert proba.byly == ["przygotuj", "przerwana_i_dokonczona", "dziennik"]


def test_gdy_kamil_nie_wstaje_mowi_czego_nie_sprawdzil(proba, capsys):
    proba.psuje = {"codzienne": SystemExit("a"), "postaw": SystemExit("b")}
    with pytest.raises(SystemExit):
        proba.scenariusz()
    assert "restart_uslug" not in proba.byly and "usun_wszystko" in proba.byly
    assert (
        "nie sprawdzone, bo Kamil nie wstał: restart, zadanie po starcie, piaskownice po starcie, aktualizacje"
        in capsys.readouterr().out
    )


def test_skrypt_do_kontenera_jest_poprawny_i_mowi_o_kazdej_czesci():
    r = subprocess.run(
        [sys.executable, "-c", "import sys; compile(sys.stdin.read(), 'x', 'exec')"],
        input=proba_ubuntu.PIASKOWNICE,
        text=True,
    )  # noqa: S603
    assert not r.returncode
    czesci = {w.split(":")[0] for w in proba_ubuntu.RUSZA}
    assert czesci == {"program", "dokument", "przegladarka", "pobranie"}
    assert all(f"def {c}()" in proba_ubuntu.PIASKOWNICE for c in czesci)


def test_czeka_na_kontrole_zdrowia_i_mowi_ile(monkeypatch, capsys):
    stany = iter(["starting", "starting", "healthy"])
    monkeypatch.setattr(wspolna, "docker", lambda *a: next(stany))
    monkeypatch.setattr(wspolna.time, "sleep", lambda s: None)
    object.__new__(proba_ubuntu.ProbaUbuntu).gotowy()
    assert "czekałem 0 s" in capsys.readouterr().out and not list(stany)


@pytest.mark.parametrize("stan", ["starting", "unhealthy"])
def test_po_czasie_brak_zdrowia_dalej_jest_awaria(monkeypatch, stan):
    monkeypatch.setattr(wspolna, "docker", lambda *a: stan)
    monkeypatch.setattr(wspolna.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit, match=stan):
        object.__new__(proba_ubuntu.ProbaUbuntu).gotowy(0.05)


def test_okno_milczy_gdy_przekaznik_zgasl(monkeypatch):
    okno, razy = object.__new__(wspolna.Okno), []
    okno.id, okno.stany, okno.koniec = "x", [], threading.Event()
    monkeypatch.setattr(okno.koniec, "wait", lambda s: len(razy) == 2)

    def http(*_):
        razy.append(1)
        raise urllib.error.URLError(ConnectionRefusedError())

    monkeypatch.setattr(wspolna, "http", http)
    okno._patrz()
    assert len(razy) == 2 and not okno.stany
    with pytest.raises(SystemExit, match="nie doczekało się"):  # brak stanu dalej jest awarią
        okno.czekaj("polaczony", czas=0)


class Zegar:
    """Czas idzie tylko wtedy, gdy ktoś śpi."""

    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s


@pytest.mark.parametrize("trwa", [299, 14 * 60])
def test_wolny_serwer_paczek_nie_konczy_proby_a_czas_jest_w_dzienniku(monkeypatch, capsys, trwa):
    zegar, p = Zegar(), object.__new__(wspolna.Proba)
    monkeypatch.setattr(wspolna, "time", zegar)

    class Okno(wspolna.Okno):
        def __init__(self):
            self.kod = "k"

        @property
        def stany(self):
            return [{"stan": "instaluje", "krok": "docker" if zegar.t < trwa else "pobieram"}]

    class Dalej(Exception):
        pass

    def na_maszynie(polecenie, *_):
        if polecenie.startswith("pkill"):
            raise Dalej

    monkeypatch.setattr(wspolna, "Okno", Okno)
    monkeypatch.setattr(p, "na_maszynie", na_maszynie, raising=False)
    with pytest.raises(Dalej):
        p.przerwana_i_dokonczona()
    assert f"z Dockerem trwało {trwa} s" in capsys.readouterr().out


def test_blad_instalatora_konczy_czekanie_od_razu(monkeypatch):
    zegar, okno = Zegar(), object.__new__(wspolna.Okno)
    monkeypatch.setattr(wspolna, "time", zegar)
    okno.stany = [{"stan": "instaluje", "krok": "docker"}, {"stan": "blad", "powod": "brak_dockera"}]
    with pytest.raises(SystemExit, match="brak_dockera"):
        okno.czekaj("instaluje", "pobieram", 900)
    assert zegar.t == 0 and okno.czekaj("blad")["powod"] == "brak_dockera"


class Telefon:
    """Kamil, który odda plik z taką treścią i użyje takich narzędzi."""

    def __init__(self, p, dopisek="", narzedzia=proba_ubuntu.NARZEDZIA):
        self.p, self.dopisek, self.narzedzia, self.pliki = p, dopisek, narzedzia, {}

    def polacz_model(self, adres):
        self.model = adres

    def wyslij_plik(self, zlecenie, nazwa, tresc):
        suma = sum(int(w.split(",")[1]) for w in tresc.decode().splitlines()[1:])
        self.suma, self.nazwa = suma, nazwa.replace("zamowienie", "wynik").replace(".csv", ".txt")

    def zlec(self, zlecenie, tekst, czas):
        kurs = int(tekst.split("/kurs/")[1][:3])
        self.pliki[zlecenie] = f"Razem: {self.suma * kurs / 100:.2f}{self.dopisek}".encode()
        self.p.ai.kroki += self.narzedzia
        return {"pliki": [{"nazwa": self.nazwa, "klucz": zlecenie}]}

    def pobierz_plik(self, klucz):
        return self.pliki[klucz]


@pytest.fixture
def praca(monkeypatch):
    p = object.__new__(proba_ubuntu.ProbaUbuntu)
    p.ai, p.zrobione = SimpleNamespace(adres="10.0.0.1:1", strona="http://10.0.0.1:1", kroki=[]), None
    monkeypatch.setattr(wspolna, "w_kamilu", lambda kod: wspolna.HASLO)
    return p


def test_zadanie_sprawdza_tresc_pliku_i_pamieta_pierwszy(praca):
    praca.telefon = t = Telefon(praca)
    praca.zadanie("a", polacz=True)
    pierwszy = praca.zrobione
    praca.zadanie("b")
    assert t.model == "10.0.0.1:1" and praca.zrobione == pierwszy and praca.dane()
    t.pliki[pierwszy[0]] = b"Razem: 0.00"
    assert not praca.dane()


@pytest.mark.parametrize("zle", [{"dopisek": "1"}, {"narzedzia": ["plik_wyslij"]}])
def test_zadanie_z_innym_wynikiem_albo_bez_narzedzi_jest_awaria(praca, zle):
    praca.telefon = Telefon(praca, **zle)
    with pytest.raises(SystemExit):
        praca.zadanie("a")
    assert not praca.zrobione
