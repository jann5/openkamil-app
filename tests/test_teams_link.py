"""Teams bez kodu: link z przycisku w Teams łączy tylko w trakcie dodawania, po zgodzie i tylko z pokazaną osobą.

Centrala to mały serwer na 127.0.0.1 z odpowiedziami w tym samym kształcie co deploy/przekaznik/teams_polacz.js.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from openkamil.config import ustawienia
from tests.test_teams_centrala import ANIA, TENANT, Przekaznik, aktywnosc, centrala, czekaj, instalacja, od_teams

__all__ = ["centrala"]  # wspólna atrapa połączenia z pokojem

Z = "a" * 64
OBCY = "29:obcy"
LOGIN = "ania.nowak@firma.example"
LACZY = {"etap": "laczy", "potwierdz": False}


class Centrala:
    """Linki jak w przekaźniku: jednorazowe, na jedną osobę; po zgodzie „instalacja” idzie do pokoju."""

    def __init__(self, p: Przekaznik):
        self.p = p
        self.linki = {Z: (TENANT, ANIA, "Ania Nowak", LOGIN)}
        self.zapytania: list[tuple[str, dict]] = []
        self.odmowa: tuple[int, str] | None = None
        self.przyslij = lambda d: d  # co naprawdę dochodzi do pokoju
        self.zgub_odpowiedz = False
        self.potwierdz = False  # ta osoba albo firma ma już komputer: instalacja dopiero po kliknięciu w Teams
        self.instalacja: dict | None = None
        ja = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                ja.zapytania.append((self.path, d))
                kod, tresc = ja.odpowiedz(self.path, d)
                b = json.dumps(tresc).encode()
                self.send_response(kod)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):  # noqa: ANN002
                pass

        self.http = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()
        self.adres = f"http://127.0.0.1:{self.http.server_port}"

    def odpowiedz(self, sciezka: str, d: dict) -> tuple[int, dict]:
        if self.odmowa:
            return self.odmowa[0], {"powod": self.odmowa[1]}
        w = self.linki.get(d["z"])
        if w is None:
            return 410, {"powod": "link"}
        tenant, osoba, nazwa, login = w
        if sciezka == "/teams/polacz/kto":
            return 200, {"nazwa": nazwa, "login": login, "tenant": tenant, "osoba": osoba}
        self.linki.pop(d["z"])
        if (d["tenant"], d["osoba"]) != (tenant, osoba):
            return 409, {"powod": "inna_osoba"}
        a = aktywnosc("", "", tenant=tenant, autor=osoba)
        a.pop("id")
        i = instalacja(d["n"], tenant=tenant, osoba=osoba, nazwa=nazwa, aktywnosc=a, droga="przycisk")
        self.instalacja = self.przyslij(i)
        if self.potwierdz:
            return 200, {"ok": True, "potwierdz": True}
        self.potwierdzono()
        if self.zgub_odpowiedz:
            time.sleep(0.4)
            return 502, {"powod": "teams"}
        return 200, {"ok": True, "potwierdz": False}

    def potwierdzono(self) -> None:
        self.p.kolejka.append(od_teams(self.instalacja))


@pytest.fixture
def scena(centrala, monkeypatch):  # noqa: F811
    zrob, _ = centrala
    p = Przekaznik()
    c = Centrala(p)
    monkeypatch.setenv("OPENKAMIL_CENTRALA_URL", c.adres)
    ustawienia.cache_clear()
    _, t = zrob(p)
    assert t.centrala == c.adres
    yield t, c, p
    c.http.shutdown()
    c.http.server_close()


def test_dodaj_przyciskiem_pyta_o_osobe_i_laczy_po_zgodzie(scena):
    t, c, p = scena
    q = parse_qs(urlsplit(t.dodaj(kod=False)).query)
    assert q["v"] == ["2"]
    assert "v" not in parse_qs(urlsplit(t.dodaj()).query)  # telefon i stare okno: droga z kodem jak dotąd
    kto = t.link.kto(Z, False)
    assert kto == {
        "etap": "kto",
        "nazwa": "Ania Nowak",
        "login": LOGIN,
        "od_linku": False,
        "zastapi": False,
        "obecnie": None,
    }
    time.sleep(0.1)
    assert not t.stan()["polaczony"] and p.do_teams == []  # samo pytanie niczego nie łączy
    assert t.link.polacz(Z) == LACZY
    assert czekaj(lambda: t.stan()["polaczony"] and len(p.teksty()) >= 1)
    assert t.stan()["nazwa"] == "Ania Nowak" and not t.stan()["czeka"] and t.stan()["laczenie"] == "gotowe"
    # O połączeniu pisze centrala, więc komputer tylko je potwierdza i się wita: nie ma dwóch wiadomości o tym samym.
    assert [d["metoda"] for d in p.do_teams] == ["przyjeto", "wyslij"] and p.do_teams[0]["nr"] == c.zapytania[-1][1][
        "n"
    ]
    assert not any("połączyłem się" in x for x in p.teksty())
    _, dane = c.zapytania[-1]
    assert dane["pokoj"] == t.c.pokoj and (dane["tenant"], dane["osoba"]) == (TENANT, ANIA)


def test_link_podeslany_komus_kto_nie_dodaje_kamila_najpierw_pyta_czy_zaczyna(scena):
    t, c, _ = scena
    assert t.link.kto(Z, False) == {"etap": "zacznij"}
    assert t.link.polacz(Z) == {"etap": "odmowa", "powod": "link"}  # bez pytania nie ma zgody
    assert c.zapytania == [] and not t.stan()["czeka"]  # centrala nic nie wie, komputer na nic nie czeka
    kto = t.link.kto(Z, True)
    assert kto["etap"] == "kto" and kto["od_linku"] is True


def test_to_nie_ja_konczy_dodawanie_i_link_znowu_pyta_od_poczatku(scena):
    t, _, p = scena
    t.link.kto(Z, True)
    n = t._dane["jednorazowy"]
    t.link.nie()
    assert t.link.polacz(Z) == {"etap": "odmowa", "powod": "link"}
    assert t.link.kto(Z, False) == {"etap": "zacznij"}
    p.kolejka.append(od_teams(instalacja(n)))  # spóźniona instalacja z przerwanej próby
    time.sleep(0.2)
    assert not t.stan()["polaczony"]


def test_zgoda_dotyczy_tylko_pokazanego_linku(scena):
    t, c, _ = scena
    c.linki["b" * 64] = (TENANT, OBCY, "Obcy", "obcy@obca.example")
    t.dodaj(kod=False)
    t.link.kto(Z, False)
    assert t.link.polacz("b" * 64) == {"etap": "odmowa", "powod": "link"}
    assert all(s == "/teams/polacz/kto" for s, _ in c.zapytania)


@pytest.mark.parametrize("podmiana", [{"osoba": OBCY}, {"tenant": "inna-firma"}])
def test_podmieniona_osoba_albo_firma_po_zgodzie_jest_odrzucana(scena, podmiana):
    t, c, p = scena

    def przyslij(d: dict) -> dict:
        d = {**d, **podmiana}
        d["aktywnosc"] = aktywnosc("", "", tenant=d["tenant"], autor=d["osoba"])
        return d

    c.przyslij = przyslij
    t.dodaj(kod=False)
    t.link.kto(Z, False)
    assert t.link.polacz(Z) == LACZY
    time.sleep(0.3)
    assert not t.stan()["polaczony"] and p.do_teams == []


def test_link_przepisany_na_kogos_innego_miedzy_pytaniem_a_zgoda(scena):
    t, c, _ = scena
    t.dodaj(kod=False)
    t.link.kto(Z, False)
    c.linki[Z] = (TENANT, OBCY, "Obcy", "obcy@firma.example")
    assert t.link.polacz(Z) == {"etap": "odmowa", "powod": "inna_osoba"}
    assert t.link.polacz(Z) == {"etap": "odmowa", "powod": "link"}
    assert not t.stan()["polaczony"]


def test_zuzyty_przeterminowany_i_zmyslony_link(scena):
    t, c, _ = scena
    t.dodaj(kod=False)
    for z in ("", "A" * 64, "a" * 63, f"{Z}\n", "../" + "a" * 61):
        assert t.link.kto(z, True) == {"etap": "odmowa", "powod": "link"}
    assert c.zapytania == []  # zły kształt nie wychodzi z komputera
    assert t.link.kto("c" * 64, False) == {"etap": "odmowa", "powod": "link"}
    t.link.kto(Z, False)
    c.linki.clear()  # wygasł, zanim człowiek kliknął „Połącz”
    assert t.link.polacz(Z) == {"etap": "odmowa", "powod": "link"}
    assert t.stan()["czeka"]  # nowy przycisk z Teams zadziała bez zaczynania od nowa


def test_dodawanie_wygaslo_miedzy_pytaniem_a_zgoda(scena):
    t, c, _ = scena
    t.dodaj(kod=False)
    t.link.kto(Z, False)
    t._dane["jednorazowy_do"] = time.time() - 1
    assert t.link.polacz(Z) == {"etap": "zacznij"}
    assert len(c.zapytania) == 1


@pytest.mark.parametrize(
    ("kod", "powod"), [(403, "gosc"), (429, "za_duzo"), (502, "teams"), (500, "teams"), (404, "link")]
)
def test_kazda_odmowa_centrali_ma_powod(scena, kod, powod):
    t, c, _ = scena
    t.dodaj(kod=False)
    c.odmowa = (kod, "x")
    assert t.link.kto(Z, False) == {"etap": "odmowa", "powod": powod}


def test_bez_internetu_bez_nazwiska_i_bez_loginu(scena):
    t, c, _ = scena
    t.dodaj(kod=False)
    c.linki[Z] = (TENANT, ANIA, " \u202e\n ", LOGIN)
    assert t.link.kto(Z, False) == {"etap": "odmowa", "powod": "teams"}
    c.linki[Z] = (TENANT, ANIA, "Ania Nowak", "")
    assert t.link.kto(Z, False) == {"etap": "odmowa", "powod": "teams"}
    c.http.shutdown()
    c.http.server_close()
    assert t.link.kto(Z, False) == {"etap": "odmowa", "powod": "siec"}


def test_nazwisko_w_pytaniu_nie_udaje_innego_tekstu(scena):
    t, c, _ = scena
    c.linki[Z] = (TENANT, ANIA, "Ania\n\u202eNowak" + "x" * 200, f"{LOGIN}\u200b")
    k = t.link.kto(Z, True)
    assert k["nazwa"].startswith("Ania Nowak") and len(k["nazwa"]) == 80 and k["login"] == LOGIN


def test_zgubiona_odpowiedz_po_polaczeniu_nie_jest_odmowa(scena):
    t, c, _ = scena
    c.zgub_odpowiedz = True
    t.dodaj(kod=False)
    t.link.kto(Z, False)
    assert t.link.polacz(Z) == LACZY
    assert t.stan()["polaczony"]
    assert t.link.polacz(Z) == LACZY  # drugie kliknięcie


def test_inna_osoba_widzi_ze_zastapi_obecne_polaczenie(scena):
    t, c, _ = scena
    t.link.kto(Z, True)
    t.link.polacz(Z)
    assert czekaj(lambda: t.stan()["polaczony"])
    c.linki["b" * 64] = (TENANT, OBCY, "Jan Kos", "jan.kos@firma.example")
    c.linki["c" * 64] = (TENANT, ANIA, "Ania Nowak", LOGIN)
    assert t.link.kto("b" * 64, False) == {"etap": "zacznij"}
    k = t.link.kto("b" * 64, True)
    assert k["zastapi"] is True and k["obecnie"] == "Ania Nowak"
    assert t.link.kto("c" * 64, False)["zastapi"] is False
    t._dane["instalacja"]["nazwa"] = ""  # stare połączenie bez imienia też jest połączeniem
    k = t.link.kto("b" * 64, False)
    assert k["zastapi"] is True and k["obecnie"] is None
    t._dane["instalacja"]["nazwa"] = "Ania Nowak"
    t.link.nie()
    assert t.stan()["polaczony"] and t.stan()["nazwa"] == "Ania Nowak"  # odmowa nie rusza obecnego połączenia


def test_instalacja_z_przycisku_bez_zgody_w_oknie_jest_odrzucana(scena):
    t, _, p = scena
    n = parse_qs(urlsplit(t.dodaj(kod=False)).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(n, droga="przycisk")))
    time.sleep(0.2)
    assert not t.stan()["polaczony"] and p.do_teams == []
    t.link.kto(Z, False)  # okno pokazało osobę, ale nikt nie kliknął „Połącz”
    p.kolejka.append(od_teams(instalacja(n, droga="przycisk")))
    time.sleep(0.2)
    assert not t.stan()["polaczony"] and p.do_teams == []


def test_dwie_osoby_o_tym_samym_imieniu_rozni_login_a_zgoda_dotyczy_jednej(scena):
    t, c, p = scena
    c.linki["b" * 64] = (TENANT, OBCY, "Ania Nowak", "ania.nowak2@firma.example")
    n = parse_qs(urlsplit(t.dodaj(kod=False)).query)["n"][0]
    a, b = t.link.kto(Z, False), t.link.kto("b" * 64, False)
    assert a["nazwa"] == b["nazwa"] and a["login"] == LOGIN and b["login"] == "ania.nowak2@firma.example"
    t.link.kto(Z, False)
    c.potwierdz = True
    t.link.polacz(Z)
    obca = {"osoba": OBCY, "aktywnosc": aktywnosc("", "", autor=OBCY), "droga": "przycisk"}
    p.kolejka.append(od_teams(instalacja(n, **obca)))
    time.sleep(0.2)
    assert not t.stan()["polaczony"] and p.do_teams == []


def _nowy_komputer_czeka(scena) -> tuple:
    """Ania jest połączona, a Jan zgodził się w oknie na zmianę i ma ją jeszcze potwierdzić w Teams."""
    t, c, p = scena
    t.link.kto(Z, True)
    t.link.polacz(Z)
    assert czekaj(lambda: t.stan()["laczenie"] == "gotowe" and p.teksty())  # powitanie idzie chwilę po połączeniu
    z = "b" * 64
    c.linki[z] = (TENANT, OBCY, "Jan Kos", "jan.kos@firma.example")
    c.potwierdz = True
    t.link.kto(z, True)
    assert t.link.polacz(z) == {"etap": "laczy", "potwierdz": True}
    assert t.stan()["laczenie"] == "trwa" and t.stan()["nazwa"] == "Ania Nowak"
    return t, c, p, z


def test_zmiana_dopiero_po_potwierdzeniu_w_teams(scena):
    t, c, _, z = _nowy_komputer_czeka(scena)
    assert t.link.kto(z, False) == {"etap": "laczy", "potwierdz": True}  # okno zamknięte i otwarte jeszcze raz
    c.potwierdzono()
    assert czekaj(lambda: t.stan()["laczenie"] == "gotowe")
    assert t.stan()["nazwa"] == "Jan Kos" and t.link.kto(z, False)["etap"] == "laczy"


def test_zostaw_w_teams_konczy_laczenie_i_zostawia_stare(scena):
    t, _, p, _ = _nowy_komputer_czeka(scena)
    p.kolejka.append(od_teams({"typ": "laczenie_odmowa", "jednorazowy": "0" * 32}))  # inne łączenie
    p.kolejka.append(od_teams({"typ": "laczenie_odmowa", "jednorazowy": "zażółć"}))
    time.sleep(0.2)
    assert t.stan()["laczenie"] == "trwa"
    p.kolejka.append(od_teams({"typ": "laczenie_odmowa", "jednorazowy": t._dane["jednorazowy"]}))
    assert czekaj(lambda: t.stan()["laczenie"] == "odmowa")
    assert t.stan()["polaczony"] and t.stan()["nazwa"] == "Ania Nowak" and not t.stan()["czeka"]


def test_brak_odpowiedzi_w_teams_nie_udaje_polaczenia(scena):
    t, c, p, z = _nowy_komputer_czeka(scena)
    ile = len(p.do_teams)
    t._dane["jednorazowy_do"] = time.time() - 1
    assert t.stan()["laczenie"] == "wygaslo" and t.stan()["nazwa"] == "Ania Nowak"
    c.potwierdzono()  # spóźnione kliknięcie
    time.sleep(0.2)
    assert t.stan()["nazwa"] == "Ania Nowak" and len(p.do_teams) == ile
    assert t.link.kto(z, True) == {"etap": "odmowa", "powod": "link"}


def test_centrala_nie_przyjela_wiec_stare_polaczenie_dziala_dalej(scena):
    t, c, p, _ = _nowy_komputer_czeka(scena)
    p.wynik = {"ok": False, "kod": 409}
    c.potwierdzono()
    assert czekaj(lambda: t.stan()["laczenie"] is None)
    assert t.stan()["nazwa"] == "Ania Nowak" and not t.stan()["czeka"]


def test_bez_odpowiedzi_centrali_komputer_ponawia_i_nie_udaje_polaczenia(scena, monkeypatch):
    from openkamil.kanaly import teams_centrala

    t, c, p = scena
    monkeypatch.setattr(teams_centrala, "PONOW_PRZYJECIE_S", (0.05,))
    monkeypatch.setattr(teams_centrala, "CZAS_WYSYLKI_S", 0.1)
    p.wynik = None
    t.link.kto(Z, True)
    t.link.polacz(Z)
    assert czekaj(lambda: len(p.do_teams) >= 2)
    assert t.stan()["laczenie"] == "trwa" and not t.stan()["polaczony"]
    p.wynik = {"ok": True, "kod": 201}
    assert czekaj(lambda: t.stan()["laczenie"] == "gotowe" and p.teksty())
    assert {d["nr"] for d in p.do_teams if d["metoda"] == "przyjeto"} == {c.instalacja["jednorazowy"]}


def test_wiadomosc_ktora_nie_doszla_do_teams_jest_ponawiana_a_polaczenie_zostaje(scena, monkeypatch):
    from openkamil.kanaly import teams_centrala

    t, _, p = scena
    monkeypatch.setattr(teams_centrala, "PONOW_PRZYJECIE_S", (0.1, 0.1))
    p.wynik = {"ok": False, "kod": 502}
    t.link.kto(Z, True)
    t.link.polacz(Z)
    assert czekaj(lambda: t.stan()["laczenie"] == "gotowe")
    p.wynik = {"ok": True, "kod": 201}
    assert czekaj(lambda: p.teksty())
    assert [d["metoda"] for d in p.do_teams][-2:] == ["przyjeto", "wyslij"]


def test_to_nie_ja_w_trakcie_przyjmowania_nie_laczy(scena, monkeypatch):
    from openkamil.kanaly import teams_centrala

    t, _, p = scena
    monkeypatch.setattr(teams_centrala, "PONOW_PRZYJECIE_S", (0.05,))
    p.wynik = {"ok": False, "kod": 0}
    t.link.kto(Z, True)
    t.link.polacz(Z)
    assert czekaj(lambda: p.do_teams)
    t.link.nie()
    p.wynik = {"ok": True, "kod": 201}
    time.sleep(0.3)
    assert not t.stan()["polaczony"] and t.stan()["laczenie"] is None and p.teksty() == []


def test_zgoda_przetrwa_ponowne_uruchomienie_a_loginu_nie_ma_w_zapisie_ani_dzienniku(scena, caplog):
    from openkamil import klucz_serwera
    from openkamil.kanaly.teams_centrala import TeamsPrzezCentrale

    t, c, p = scena
    caplog.set_level("DEBUG")
    c.potwierdz = True
    t.link.kto(Z, True)
    t.link.polacz(Z)
    zapis = klucz_serwera.czytaj(t.plik).decode()
    nowy = TeamsPrzezCentrale(t.u, t.c, wykonawca=t.wykonawca)  # przejmuje to samo połączenie z pokojem
    assert nowy.zgoda == (TENANT, ANIA) and nowy.stan()["laczenie"] == "trwa"
    c.potwierdzono()
    assert czekaj(lambda: nowy.stan()["laczenie"] == "gotowe" and p.teksty())
    zapis += klucz_serwera.czytaj(t.plik).decode()
    assert LOGIN not in zapis and LOGIN not in caplog.text and nowy.zgoda is None


def test_droga_z_kodem_dziala_bez_pytania_w_oknie(scena):
    t, _, p = scena
    n = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(n, droga="kod", tryb="osoba")))
    assert czekaj(lambda: t.stan()["laczenie"] == "gotowe" and p.teksty())
    assert t.stan()["tryb"] == "osoba" and [d["metoda"] for d in p.do_teams] == ["przyjeto", "wyslij"]


def test_api_tylko_z_okna_aplikacji_i_nie_z_telefonu(scena, monkeypatch):
    from fastapi.testclient import TestClient

    from openkamil import telefon_api
    from openkamil.app import api
    from openkamil.kanaly import teams_centrala

    t, _, _ = scena
    monkeypatch.setattr(teams_centrala, "_teams", t)
    k = TestClient(api, base_url="http://localhost", client=("127.0.0.1", 50000))
    okno = {"X-OpenKamil": "1"}
    assert k.post("/ai/teams/polacz/kto", json={"z": Z, "zaczynam": True}).status_code == 403
    assert k.post("/ai/teams/polacz", json={"z": Z}).status_code == 403
    assert k.post("/ai/teams/dodaj", json={"kod": False}, headers=okno).json()["adres"].endswith("&v=2")
    assert k.post("/ai/teams/polacz/kto", json={"z": Z}, headers=okno).json()["login"] == LOGIN
    assert k.post("/ai/teams/polacz", json={"z": Z}, headers=okno).json()["etap"] == "laczy"
    assert czekaj(lambda: k.get("/ai/teams").json()["polaczony"])
    assert k.delete("/ai/teams/polacz", headers=okno).json()["polaczony"] is True
    for m, s in (("POST", "/teams/polacz"), ("POST", "/teams/polacz/kto"), ("DELETE", "/teams/polacz")):
        assert not telefon_api.dozwolone(m, s, True)
