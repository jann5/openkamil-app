"""Rutyny w aplikacji (nowa z formularza, zmiana przez POST pod /ai) i karta „Twoje rutyny” w Slacku z przyciskami."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from openkamil import rutyny, rutyny_api
from openkamil.rutyny import slack_rutyn
from tests.test_rutyny import DM, START, WARSZAWA, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_slowami import ANIA, praca, wywolaj, zegar  # noqa: F401


@pytest.fixture
def api(zegar, monkeypatch):  # noqa: F811
    from openkamil.app import utworz_api

    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: ("T1", "U_ANIA"))
    return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})


# --- aplikacja: nowa rutyna z formularza -------------------------------------------------------------------------------


def test_nowa_rutyna_z_aplikacji_idzie_prywatnie_do_wlasciciela_trzy_dni(api, zegar):  # noqa: F811
    odp = api.post("/ai/rutyny", json={"tresc": "Wyślij mi listę spotkań na dziś.", "kiedy": "Codziennie o 9:00"})
    assert odp.status_code == 201, odp.text
    r = odp.json()
    assert (r["kanal"], r["prywatna"], r["wlasciciel"], r["kiedy"]) == ("slack", True, "U_ANIA", "codziennie o 9:00")
    assert r["strefa"] == WARSZAWA  # strefa osoby z jej profilu w Slacku
    assert r["potwierdzenie"].startswith("Codziennie o 9:00 wyślę wynik Tobie w prywatnej wiadomości bez pytania.")
    # Slack bez im:write: rozmowa prywatna to identyfikator osoby.
    assert rutyna(r["id"]).rozmowa == "U_ANIA"

    ruszyly = zegar.przewin(START + timedelta(days=3))
    assert ruszyly == [datetime(2026, 12, d, 8, 0, tzinfo=UTC) for d in (16, 17, 18)]
    assert zegar.kanal.w_rozmowie("U_ANIA") == ["Raport: 3 nowe faktury."] * 3
    assert zegar.kanal.wyslane == []


def test_ta_sama_rutyna_z_aplikacji_nie_powstaje_dwa_razy(api):
    cialo = {"tresc": "raport", "kiedy": "w dni robocze o 8:30", "nazwa": "Raport"}
    a, b = api.post("/ai/rutyny", json=cialo).json(), api.post("/ai/rutyny", json=cialo).json()
    assert a["id"] == b["id"] and len(rutyny.lista()) == 1


def test_aplikacja_nie_zaklada_bez_pory_a_bez_slacka_wynik_w_aplikacji(api, monkeypatch):
    zle = api.post("/ai/rutyny", json={"tresc": "raport", "kiedy": "kiedyś"})
    assert zle.status_code == 422 and "codziennie o 9" in zle.json()["detail"]
    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: None)
    na_slacka = api.post("/ai/rutyny", json={"tresc": "raport", "kiedy": "codziennie o 9", "gdzie": "dm"})
    assert na_slacka.status_code == 409 and "W aplikacji" in na_slacka.json()["detail"]
    assert rutyny.lista() == []
    # Bez Slacka i bez wyboru: wynik w aplikacji, o dowolnej godzinie.
    odp = api.post("/ai/rutyny", json={"tresc": "raport", "kiedy": "codziennie o 7:45"})
    assert odp.status_code == 201, odp.text
    r = odp.json()
    assert (r["kanal"], r["kiedy"], r["prywatna"]) == ("aplikacja", "codziennie o 7:45", True)
    assert "w aplikacji, z powiadomieniem" in r["potwierdzenie"]


@pytest.mark.parametrize(
    "gdzie, zdanie",
    [
        ("aplikacja", "Codziennie o 9:00 zrobię to i dam wynik tutaj w aplikacji, z powiadomieniem."),
        ("dm", "Codziennie o 9:00 wyślę wynik zadania „Sprawdź tę listę” Tobie w prywatnej wiadomości bez pytania."),
    ],
)
def test_nazwa_bedaca_poleceniem_nie_psuje_zdania(api, gdzie, zdanie):
    cialo = {"tresc": "Sprawdź tę listę", "nazwa": "Sprawdź tę listę", "kiedy": "codziennie o 9", "gdzie": gdzie}
    odp = api.post("/ai/rutyny", json=cialo)
    assert odp.status_code == 201, odp.text
    assert odp.json()["potwierdzenie"].startswith(zdanie)


def test_nowa_i_zmiana_tylko_z_okna_aplikacji(api):
    obca = api.post(
        "/ai/rutyny", json={"tresc": "raport", "kiedy": "codziennie o 9"}, headers={"Origin": "https://zla.example"}
    )
    assert obca.status_code == 403 and rutyny.lista() == []
    bez_naglowka = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert bez_naglowka.post("/ai/rutyny", json={"tresc": "raport", "kiedy": "codziennie o 9"}).status_code == 403


def test_zmiana_przez_post_dla_bramki(api):
    id_ = zaloz()
    z = api.post(f"/ai/rutyny/{id_}/zmien", json={"kiedy": "w piątki o 16", "nazwa": "Podsumowanie"}).json()
    assert (z["kiedy"], z["nazwa"]) == ("w piątki o 16:00", "Podsumowanie")


# --- aplikacja: stałe zadanie dla zespołu na wybranym kanale ------------------------------------------------------------


@pytest.fixture
def kanaly_slacka(monkeypatch):
    """Kamil jest na #sprzedaz i #zarzad, właściciel tylko na #sprzedaz."""
    from openkamil.kanaly import slack_szukaj, slack_wpis

    lista = [{"id": "C0SPRZED1", "name": "sprzedaz"}, {"id": "C0ZARZAD1", "name": "zarzad"}]
    monkeypatch.setattr(slack_wpis, "kanaly_kamila", lambda team: lista)
    monkeypatch.setattr(slack_wpis, "klient", lambda team: object())
    monkeypatch.setattr(slack_szukaj, "jest_na_kanale", lambda c, kanal, osoba: kanal == "C0SPRZED1")


TYDZIEN = {"tresc": "Podsumuj tydzień na tym kanale.", "kiedy": "w piątki o 15:00", "nazwa": "Tydzień zespołu"}


def test_zadanie_na_kanal_pisze_na_kanale_bez_pytania(api, zegar, kanaly_slacka):  # noqa: F811
    from openkamil import zgody

    assert api.get("/ai/rutyny/kanaly").json()[0] == {"id": "C0SPRZED1", "nazwa": "sprzedaz"}
    odp = api.post("/ai/rutyny", json={**TYDZIEN, "gdzie": "kanal", "kanal": "C0SPRZED1"})
    assert odp.status_code == 201, odp.text
    r = odp.json()
    assert (r["kanal"], r["prywatna"]) == ("slack", False)
    assert r["potwierdzenie"].startswith("W piątki o 15:00 napiszę na #sprzedaz bez pytania")
    assert rutyna(r["id"]).rozmowa == "C0SPRZED1"
    # Drugie kliknięcie: to samo zadanie i jedna zgoda.
    assert api.post("/ai/rutyny", json={**TYDZIEN, "gdzie": "kanal", "kanal": "C0SPRZED1"}).json()["id"] == r["id"]
    zgoda = [z for z in zgody.lista("slack:T1:U_ANIA") if z.aktywna]
    assert [(z.odbiorcy, z.zrodlo, z.rutyna) for z in zgoda] == [(("slack:T1:C0SPRZED1",), "przycisk", str(r["id"]))]

    zegar.przewin(START + timedelta(days=7))
    assert zegar.kanal.w_rozmowie("C0SPRZED1") == ["Raport: 3 nowe faktury."]
    assert zegar.kanal.w_rozmowie("U_ANIA") == []

    # Usunięcie zadania cofa zgodę na kanał.
    assert api.delete(f"/ai/rutyny/{r['id']}").status_code == 200
    assert [z for z in zgody.lista("slack:T1:U_ANIA") if z.aktywna] == []


def test_zadanie_na_kanal_tylko_tam_gdzie_jest_kamil_i_wlasciciel(api, kanaly_slacka, monkeypatch):
    bez = api.post("/ai/rutyny", json={**TYDZIEN, "gdzie": "kanal"})
    obcy = api.post("/ai/rutyny", json={**TYDZIEN, "gdzie": "kanal", "kanal": "C0INNY111"})
    cudzy = api.post("/ai/rutyny", json={**TYDZIEN, "gdzie": "kanal", "kanal": "C0ZARZAD1"})
    assert (bez.status_code, obcy.status_code, cudzy.status_code) == (422, 409, 409)
    assert "/invite @Kamil" in obcy.json()["detail"] and "#zarzad" in cudzy.json()["detail"]
    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: None)
    bez_slacka = api.post("/ai/rutyny", json={**TYDZIEN, "gdzie": "kanal", "kanal": "C0SPRZED1"})
    assert bez_slacka.status_code == 409 and "podłącz Slacka" in bez_slacka.json()["detail"]
    assert api.get("/ai/rutyny/kanaly").json() == [] and rutyny.lista() == []


# --- Slack: karta „Twoje rutyny” z przyciskami ---------------------------------------------------------------------


class Slack:
    """Klient Slack Web API na niby: zapisuje wpisy, zmiany kart i odpowiedzi widoczne tylko dla klikającego."""

    def __init__(self):
        self.wpisy: list[dict] = []
        self.zmiany: list[dict] = []
        self.tylko_dla: list[dict] = []

    def chat_postMessage(self, **kw):  # noqa: N802
        self.wpisy.append(kw)
        return {"ts": "900.1"}

    def chat_update(self, **kw):
        self.zmiany.append(kw)
        return {"ok": True}

    def chat_postEphemeral(self, **kw):  # noqa: N802
        self.tylko_dla.append(kw)
        return {"ok": True}


def klikniecie(akcja: str, id_: int, osoba: str = "U_ANIA") -> dict:
    return {
        "user": {"id": osoba, "team_id": "T1"},
        "team": {"id": "T1"},
        "container": {"channel_id": "D1", "message_ts": "900.1", "thread_ts": "1.1"},
        "actions": [{"action_id": akcja, "value": str(id_)}],
    }


def przyciski(bloki: list[dict]) -> list[tuple[str, str]]:
    return [(e["action_id"], e["value"]) for b in bloki if b["type"] == "actions" for e in b["elements"]]


def test_karta_rutyn_ma_przyciski_wedlug_stanu(swiat):  # noqa: F811
    a, b = zaloz(), zaloz(nazwa="faktury")
    rutyny.wstrzymaj(b)
    bloki = slack_rutyn.bloki_listy(rutyny.lista(ANIA))
    assert przyciski(bloki) == [
        (slack_rutyn.AKCJA_WSTRZYMAJ, str(a)),
        (slack_rutyn.AKCJA_USUN, str(a)),
        (slack_rutyn.AKCJA_WZNOW, str(b)),
        (slack_rutyn.AKCJA_USUN, str(b)),
    ]
    usun = [e for blk in bloki if blk["type"] == "actions" for e in blk["elements"] if e.get("style") == "danger"][0]
    assert usun["confirm"]["title"]["text"] == "Usunąć stałe zadanie?"  # Usuń pyta jeszcze raz
    assert "wstrzymane" in str(bloki) and "codziennie o 9:00" in str(bloki)


def test_przyciski_wstrzymaj_wznow_usun_od_wlasciciela(swiat):  # noqa: F811
    id_ = zaloz()
    c = Slack()
    assert slack_rutyn.klik(klikniecie(slack_rutyn.AKCJA_WSTRZYMAJ, id_), c, slack_rutyn.AKCJA_WSTRZYMAJ)
    assert rutyna(id_).aktywna is False
    assert c.zmiany[-1]["ts"] == "900.1" and "Wstrzymałem" in str(c.zmiany[-1]["blocks"])
    assert przyciski(c.zmiany[-1]["blocks"])[0] == (slack_rutyn.AKCJA_WZNOW, str(id_))

    assert slack_rutyn.klik(klikniecie(slack_rutyn.AKCJA_WZNOW, id_), c, slack_rutyn.AKCJA_WZNOW)
    assert rutyna(id_).aktywna is True

    assert slack_rutyn.klik(klikniecie(slack_rutyn.AKCJA_USUN, id_), c, slack_rutyn.AKCJA_USUN)
    assert rutyny.jedna(id_) is None
    assert "Nie masz już żadnych stałych zadań." in str(c.zmiany[-1]["blocks"])
    assert c.tylko_dla == []


def test_cudze_klikniecie_niczego_nie_zmienia(swiat):  # noqa: F811
    id_ = zaloz()
    c = Slack()
    assert not slack_rutyn.klik(klikniecie(slack_rutyn.AKCJA_USUN, id_, "U_BOB"), c, slack_rutyn.AKCJA_USUN)
    assert rutyny.jedna(id_) is not None and rutyna(id_).aktywna
    assert c.zmiany == []  # karta Ani zostaje, Bob nie widzi na niej swoich rutyn
    assert c.tylko_dla[0]["user"] == "U_BOB" and "nie Twoje" in c.tylko_dla[0]["text"]


def test_przyciski_zarejestrowane_w_slacku():
    zarejestrowane = []

    class App:
        def action(self, akcja):
            return lambda f: zarejestrowane.append((akcja, f))

    slack_rutyn.zarejestruj(App())
    assert [a for a, _ in zarejestrowane] == [
        slack_rutyn.AKCJA_WSTRZYMAJ,
        slack_rutyn.AKCJA_WZNOW,
        slack_rutyn.AKCJA_USUN,
    ]


def test_pokaz_moje_rutyny_daje_karte_w_slacku(zegar):  # noqa: F811
    zaloz()
    pokazane = []
    zegar.kanal.karta_rutyn = lambda m, moje: pokazane.append((m.rozmowa, m.watek, [w["id"] for w in moje])) or "9.9"
    wynik, blad = wywolaj(praca("pokaż moje rutyny"), "rutyny_lista", pokaz=True)
    assert not blad and "Nie powtarzaj" in wynik
    assert pokazane == [("D1", "1.1", [1])]


def test_lista_bez_prosby_czlowieka_nie_wysyla_karty(zegar):  # noqa: F811
    zaloz()
    pokazane = []
    zegar.kanal.karta_rutyn = lambda m, moje: pokazane.append(m) or "9.9"
    wynik, blad = wywolaj(praca("zrób raport"), "rutyny_lista")
    assert not blad and "nr 1" in wynik and pokazane == []


def test_bez_karty_lista_idzie_tekstem(zegar):  # noqa: F811
    zaloz()

    def psuje(m, moje):
        raise RuntimeError("Slack nie odpowiada")

    zegar.kanal.karta_rutyn = psuje
    wynik, blad = wywolaj(praca("pokaż moje rutyny"), "rutyny_lista")
    assert not blad and wynik.startswith("Stałe zadania tej osoby") and "nr 1" in wynik


def test_aplikacja_pokazuje_nazwe_kanalu_a_zapis_nie_gubi_kodu(api, monkeypatch):
    from openkamil.kanaly import slack_wpis

    kod = "<#C0SOCIAL01>"
    monkeypatch.setitem(slack_wpis._nazwy, "C0SOCIAL01", "social")
    id_ = zaloz(DM, nazwa=f"Wpis na {kod}")
    rutyny.zmien(id_, tresc=f"Wyślij na {kod}: premiera")
    r = next(x for x in api.get("/ai/rutyny").json() if x["id"] == id_)
    assert (r["nazwa"], r["tresc"]) == ("Wpis na #social", "Wyślij na #social: premiera")
    api.patch(f"/ai/rutyny/{id_}", json={"tresc": r["tresc"], "nazwa": r["nazwa"]})
    assert rutyny.jedna(id_)["tresc"] == f"Wyślij na {kod}: premiera"
    zmiana = api.patch(f"/ai/rutyny/{id_}", json={"tresc": "Wyślij na #social: premiera w piątek"})
    assert zmiana.json()["tresc"] == "Wyślij na #social: premiera w piątek"
    assert rutyny.jedna(id_)["tresc"] == f"Wyślij na {kod}: premiera w piątek"
