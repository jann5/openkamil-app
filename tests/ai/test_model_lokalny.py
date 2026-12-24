"""Model na komputerze człowieka (Ollama, LM Studio) od wykrycia do odpowiedzi. Programy z modelami są podstawione:
mały serwer HTTP z odpowiedziami w kształcie z ich dokumentacji. Codex też jest podstawiony (fake_provider)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from test_przerwana_praca import limit_do, praca  # noqa: F401  (fikstura)
from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import kolejka as kol
from openkamil.jezyk_okna import po_angielsku
from openkamil.providers import lokalny
from openkamil.telefon import Telefony
from openkamil.wykonawca import wykonaj_tekst
from tests.test_kolejka_trwala import czekaj_az, dm, stany

GB = 1024**3


class Atrapa:
    """Ollama i LM Studio w jednym: odpowiada na 127.0.0.1 i zapisuje, o co ją pytano."""

    def __init__(self):
        self.pytania: list[tuple[str, str, dict]] = []
        self.wersja = "0.13.5"
        self.ollama = {"qwen3:8b": self.model(5), "llama3.1:70b": self.model(40)}
        self.dzialaja: list[dict] = []
        self.lmstudio: list[dict] = []
        self.kody: dict[str, int] = {}  # ścieżka -> błąd, którym ma odpowiedzieć
        atrapa = self

        class Obsluga(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _obsluz(self):
                dl = int(self.headers.get("Content-Length") or 0)
                dane = json.loads(self.rfile.read(dl)) if dl else {}
                atrapa.pytania.append((self.command, self.path, dane))
                kod = atrapa.kody.get(self.path, 200)
                wynik = {"error": "out of memory"} if kod != 200 else atrapa.odpowiedz(self.path, dane)
                if wynik is None:
                    kod, wynik = 404, {"error": "not found"}
                tresc = json.dumps(wynik).encode()
                self.send_response(kod)
                self.send_header("Content-Length", str(len(tresc)))
                self.end_headers()
                self.wfile.write(tresc)

            do_GET = do_POST = do_DELETE = _obsluz

        self.serwer = ThreadingHTTPServer(("127.0.0.1", 0), Obsluga)
        self.port = self.serwer.server_address[1]
        threading.Thread(target=self.serwer.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @staticmethod
    def model(gb, okno=131_072, umie=("completion", "tools"), **reszta):
        return {"size": gb * GB, "capabilities": list(umie), "model_info": {"qwen3.context_length": okno}, **reszta}

    def odpowiedz(self, sciezka, dane):
        if sciezka == "/api/version":
            return {"version": self.wersja}
        if sciezka == "/api/ps":
            return {"models": self.dzialaja}
        if sciezka == "/api/tags":
            zdalne = ("remote_model", "remote_host")
            return {
                "models": [
                    {"name": n, "model": n, "size": m["size"], **{k: m[k] for k in zdalne if k in m}}
                    for n, m in self.ollama.items()
                ]
            }
        if sciezka == "/api/show":
            return self.ollama.get(dane["model"])
        if sciezka == "/api/create":
            self.ollama[dane["model"]] = self.ollama[dane["from"]]
            return {"status": "success"}
        if sciezka == "/api/generate":
            return {"done": True}
        if sciezka == "/api/delete":
            del self.ollama[dane["model"]]
            return {}
        if sciezka == "/api/v1/models" and self.lmstudio:
            return {"models": self.lmstudio}
        if sciezka == "/api/v1/models/load":
            return {"instance_id": dane["model"], "status": "loaded"}
        return None

    def zapytania(self, sciezka):
        return [d for _, s, d in self.pytania if s == sciezka]

    def wylacz(self):
        self.serwer.shutdown()
        self.serwer.server_close()


def lm(klucz, gb=5, narzedzia=True, **reszta):
    return {
        "type": "llm",
        "key": klucz,
        "display_name": klucz.split("/")[-1],
        "size_bytes": gb * GB,
        "max_context_length": 131_072,
        "capabilities": {"trained_for_tool_use": narzedzia},
        "loaded_instances": [],
        **reszta,
    }


@pytest.fixture
def atrapa(srodowisko, monkeypatch):  # noqa: F811
    _, u, _ = srodowisko
    a = Atrapa()
    u.adaptery["lokalny"].porty = {"ollama": a.port, "lmstudio": 1}  # port 1: nikt tam nie słucha
    monkeypatch.setattr(lokalny, "pamiec", lambda: 16 * GB)
    yield a
    a.wylacz()


def dodaj(c, serwer="ollama"):
    r = c.post(f"/ai/lokalne/{serwer}", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def argumenty(u, serwer="ollama"):
    _, acct, _ = u._konto("lokalny", None, serwer, utworz=False)
    return json.loads((acct.state_dir / "ostatnie_argumenty.json").read_text())


def lokalne_konta(c):
    return [k for k in c.get("/ai/konta").json() if k["dostawca"] == "lokalny"]


def test_ollama_jednym_kliknieciem_i_praca_na_niej(srodowisko, atrapa):  # noqa: F811
    c, u, d = srodowisko
    assert c.get("/ai/lokalne").json() == [
        {"serwer": "ollama", "nazwa": "Ollama", "modele": 2, "polaczony": False, "powod": None}
    ]
    assert lokalne_konta(c) == []  # samo wykrycie niczego nie dodaje
    k = dodaj(c)
    assert (k["konto"], k["etykieta"], k["zalogowany"], k["wskazowka"]) == ("ollama", "Ollama", True, None)
    assert c.get("/ai/lokalne").json()[0]["polaczony"] is True

    m = c.get("/ai/lokalny/modele?konto=ollama").json()["modele"]
    assert {x["slug"]: x["zalecany"] for x in m} == {"qwen3:8b": True, "llama3.1:70b": False}

    w = wykonaj_tekst("Cześć", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="ollama")
    assert w.ok and w.tekst == "odpowiedź codex"
    a = argumenty(u)
    assert 'model_provider="wlasny_lokalny"' in a
    assert f'model_providers.wlasny_lokalny.base_url="http://127.0.0.1:{atrapa.port}/v1"' in a
    assert a[a.index("-m") + 1] == "openkamil-qwen3-8b-32k"
    # Rozmowa ma ustawioną długość: domyślna w Ollamie po cichu ucina zasady pracy.
    assert atrapa.zapytania("/api/create")[0]["parameters"] == {"num_ctx": 32_768}
    assert "openkamil-qwen3-8b-32k" not in [x["slug"] for x in u.modele("lokalny", "ollama", odswiez=True)["modele"]]


def test_wybrany_model_i_model_juz_wlaczony(srodowisko, atrapa):  # noqa: F811
    c, u, d = srodowisko
    dodaj(c)
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="ollama", model="llama3.1:70b")
    assert "openkamil-llama3-1-70b-32k" in argumenty(u)
    # Działa już nasz wpis dużego modelu: krótkie pytanie bez wskazania nie wczytuje obok drugiego.
    atrapa.dzialaja = [{"model": "openkamil-llama3-1-70b-32k:latest", "context_length": 32_768}]
    u.modele("lokalny", "ollama", odswiez=True)  # w pracy katalog odświeża się sam po kilku sekundach
    ile = len(atrapa.zapytania("/api/generate"))
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="ollama")
    assert "openkamil-llama3-1-70b-32k:latest" in argumenty(u) and len(atrapa.zapytania("/api/generate")) == ile


def test_model_wysylajacy_na_zewnatrz_albo_bez_narzedzi_nie_jest_na_liscie(srodowisko, atrapa):  # noqa: F811
    c, _, _ = srodowisko
    atrapa.ollama = {
        "chmura:120b": Atrapa.model(1, remote_host="https://ollama.com", remote_model="chmura"),
        "bez-narzedzi": Atrapa.model(1, umie=("completion",)),
        "krotka-pamiec": Atrapa.model(1, okno=8192),
    }
    (p,) = c.get("/ai/lokalne").json()
    assert p["modele"] == 0 and p["powod"].startswith(
        "W Ollamie nie ma modelu, który umie korzystać z narzędzi. Pobierz"
    )
    r = c.post("/ai/lokalne/ollama", headers=H)
    assert r.status_code == 409 and r.json()["detail"] == p["powod"]
    assert lokalne_konta(c) == []


def test_stara_ollama_mowi_o_aktualizacji(srodowisko, atrapa):  # noqa: F811
    c, _, _ = srodowisko
    atrapa.wersja = "0.12.0"
    assert c.get("/ai/lokalne").json()[0]["powod"].endswith("Zaktualizuj program Ollama.")


def test_lm_studio(srodowisko, atrapa):  # noqa: F811
    c, u, d = srodowisko
    u.adaptery["lokalny"].porty = {"ollama": 1, "lmstudio": atrapa.port}
    atrapa.lmstudio = [lm("qwen/qwen3-8b"), lm("nomic", type="embedding"), lm("maly", narzedzia=False)]
    assert [(p["nazwa"], p["modele"]) for p in c.get("/ai/lokalne").json()] == [("LM Studio", 1)]
    dodaj(c, "lmstudio")
    w = wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="lmstudio", model="qwen/qwen3-8b")
    assert w.ok
    assert atrapa.zapytania("/api/v1/models/load") == [{"model": "qwen/qwen3-8b", "context_length": 32_768}]
    # Model włączony przez człowieka z za krótką rozmową: Kamil go nie wyłącza, tylko mówi, co zrobić.
    atrapa.lmstudio[0]["loaded_instances"] = [{"id": "qwen/qwen3-8b", "config": {"context_length": 4096}}]
    w = wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="lmstudio")
    assert w.ok is False and "Eject" in w.tekst


def test_brak_pamieci_mowi_co_zrobic(srodowisko, atrapa):  # noqa: F811
    c, u, d = srodowisko
    dodaj(c)
    atrapa.kody["/api/generate"] = 500
    w = wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="ollama")
    assert w.ok is False
    assert "Zamknij duże programy albo wybierz mniejszy model." in w.tekst and "out of memory" not in w.tekst


def test_wylaczony_program_zostaje_na_liscie_z_podpowiedzia(srodowisko, atrapa):  # noqa: F811
    c, u, d = srodowisko
    dodaj(c)
    u.adaptery["lokalny"].porty["ollama"] = 1
    (k,) = lokalne_konta(c)
    assert k["wskazowka"] == "Program Ollama jest wyłączony. Włącz program Ollama."
    assert c.get("/ai/lokalne").json()[0]["powod"] == k["wskazowka"]
    assert (
        Telefony._konta(SimpleNamespace(konta=lambda: [k]))[0]["zalogowany"] is False
    )  # telefon też nie mówi, że działa
    w = wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="ollama")
    assert w.ok is False and "Ollama jest wyłączony. Włącz program Ollama." in w.tekst
    assert "wyłączony" not in po_angielsku(k["wskazowka"], podpis=True)
    assert "wyłączony" not in po_angielsku(w.tekst)


def test_odlaczenie_sprzata_wpisy_kamila_a_modele_czlowieka_zostaja(srodowisko, atrapa):  # noqa: F811
    c, u, d = srodowisko
    dodaj(c)
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="lokalny", konto_ai="ollama")
    assert "openkamil-qwen3-8b-32k" in atrapa.ollama
    r = c.delete("/ai/lokalny?konto=ollama", headers=H)
    assert r.status_code == 200, r.text
    assert set(atrapa.ollama) == {"qwen3:8b", "llama3.1:70b"} and lokalne_konta(c) == []


def test_bez_wskazania_model_lokalny_tylko_gdy_nie_ma_innego_konta(srodowisko, atrapa):  # noqa: F811
    c, u, _ = srodowisko
    assert u.konto_do_pracy() is None
    dodaj(c)
    assert u.konto_do_pracy()[0] == "lokalny"
    zaloguj(c, u, "claude")
    assert u.konto_do_pracy()[0] == "claude"


def test_na_serwerze_zespolu_nie_ma_modeli_lokalnych(srodowisko, atrapa):  # noqa: F811
    c, u, _ = srodowisko
    u.tryb = "kamil_hosted"
    assert c.get("/ai/lokalne").json() == [] and atrapa.pytania == []
    r = c.post("/ai/lokalne/ollama", headers=H)
    assert r.status_code == 403 and "na tym samym komputerze" in r.json()["detail"]


def test_nieznany_program_i_logowanie(srodowisko, atrapa):  # noqa: F811
    c, _, _ = srodowisko
    assert c.post("/ai/lokalne/cos", headers=H).status_code == 404
    assert c.post("/ai/lokalny/logowanie", headers=H).status_code == 400


def test_limit_planu_konczy_model_na_komputerze(praca, atrapa, monkeypatch):  # noqa: F811
    """Po to jest to wszystko: limit się skończył, a praca idzie dalej na modelu z tego komputera."""
    dodaj(praca.c)
    _, kanal, r = praca.uruchom("claude", "pytaj")
    dane = {
        "wybor": {"dostawca": "claude", "konto": "lokalny"},
        "limit": "zapasowe",
        "zapasowe": {"dostawca": "lokalny", "konto": "ollama", "model": "qwen3:8b"},
    }
    assert praca.c.put("/ai/komunikatory/slack", headers=H, json=dane).status_code == 200
    limit_do(praca, monkeypatch, "claude", 3600)
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_LIMIT@claude znajdź umowę"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=20)
    assert kanal.teksty("1.1")[-1].endswith("Umowa z tarasem to nr 7. Skończył codex.")
    assert "openkamil-qwen3-8b-32k" in argumenty(praca.u)


def test_limit_i_wylaczona_ollama_mowi_o_obu(praca, atrapa, monkeypatch):  # noqa: F811
    dodaj(praca.c)
    _, kanal, r = praca.uruchom("claude", "pytaj")
    dane = {
        "wybor": {"dostawca": "claude", "konto": "lokalny"},
        "limit": "zapasowe",
        "zapasowe": {"dostawca": "lokalny", "konto": "ollama"},
    }
    assert praca.c.put("/ai/komunikatory/slack", headers=H, json=dane).status_code == 200
    praca.u.adaptery["lokalny"].porty["ollama"] = 1
    limit_do(praca, monkeypatch, "claude", 3600)
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_LIMIT@claude znajdź umowę"))
    czekaj_az(lambda: list(stany().values()) == [kol.CZEKA] and len(kanal.teksty("1.1")) == 2, czas=20)
    tekst = kanal.teksty("1.1")[-1]
    assert "limit planu Claude" in tekst and "Włącz program Ollama." in tekst and "Wrócę do tego sam" in tekst
