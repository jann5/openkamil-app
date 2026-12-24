"""Zaproszenie zespołu jednym kliknięciem: Biurko w Slacku i Ustawienia › Zespół (kanaly/slack_zaproszenia.py)."""

import json
import threading
from types import SimpleNamespace

import pytest
from slack_sdk import WebClient

from openkamil import kamile, zespol
from openkamil.kanaly import slack_biurko, slack_wpis, slack_zaproszenia

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_slack_biurko import Bot, bot, guziki, napis  # noqa: F401  (bot to fikstura)
from .test_zespol import H, api  # noqa: F401  (api to fikstura)

CELINA, GOSC, OBCY, ROBOT = "UCELINA", "UGOSC", "UOBCY", "UROBOT"


def osoba(id_: str, imie: str, **reszta) -> dict:
    return {
        "id": id_,
        "team_id": ZESPOL,
        "real_name": imie,
        "tz": "Europe/Warsaw",
        "locale": "en-US",
        "profile": {"display_name": imie},
        **reszta,
    }


OSOBY = [
    osoba(ANIA, "Ania"),
    osoba(BARTEK, "Bartek"),
    osoba(CELINA, "Celina", tz="Europe/London"),
    osoba(GOSC, "Gość", is_restricted=True),
    osoba(OBCY, "Obcy", team_id="TINNY", is_stranger=True),
    osoba(ROBOT, "Robot", is_bot=True),
]


@pytest.fixture
def b(bot: Bot, monkeypatch):  # noqa: F811
    bot.atrapa.osoby = {o["id"]: o for o in OSOBY}
    slack_wpis._ludzie.clear()
    monkeypatch.setattr(kamile, "biezace", lambda: None)
    for kto in zespol.zespol().zaproszone("slack", ZESPOL):  # plik zespołu jest wspólny dla testów
        zespol.zespol().cofnij_zaproszenie("slack", ZESPOL, kto)
    assert zespol.zespol().wlasciciel("slack", ZESPOL) == ANIA
    return bot


def klient(b: Bot) -> WebClient:
    return b.app.client


def dostali(b: Bot) -> list[str]:
    return [m["channel"] for m in b.atrapa.wyslane()]


def bloki(m: dict) -> list[dict]:
    return json.loads(m["blocks"]) if isinstance(m["blocks"], str) else m["blocks"]


def zatwierdz(b: Bot, wybrane: list[str], kto: str = ANIA) -> None:
    pole = slack_biurko.POLE_OSOBY
    b.interakcja(
        {
            "type": "view_submission",
            "team": {"id": ZESPOL},
            "user": {"id": kto, "team_id": ZESPOL},
            "view": {
                "id": "V2",
                "type": "modal",
                "callback_id": slack_biurko.OKNO_ZAPROS,
                "state": {"values": {pole: {pole: {"type": "multi_users_select", "selected_users": wybrane}}}},
            },
        }
    )


def czekaj(warunek, s: float = 5.0) -> None:
    koniec = threading.Event()
    for _ in range(int(s / 0.05)):
        if warunek():
            return
        koniec.wait(0.05)
    raise AssertionError("nie doczekałem się")


def test_jedna_wiadomosc_na_osobe_z_przyciskiem_do_wlasnego_konta(b):
    w = slack_zaproszenia.zapros(klient(b), ZESPOL, ANIA, [BARTEK, CELINA, BARTEK, ANIA])
    assert sorted(w.wyslane) == sorted([BARTEK, CELINA]) and not (w.spoza or w.nie_wyszlo or w.wczesniej)
    wiad = b.atrapa.wyslane()
    assert len(wiad) == 2
    for m in wiad:
        (guzik,) = bloki(m)[1]["elements"]
        assert f"dolacz={ZESPOL}" in guzik["url"] and f"<@{ANIA}>" in m["text"]
    # Polska strefa: po polsku mimo angielskiego Slacka; Londyn: po angielsku.
    assert {bloki(m)[1]["elements"][0]["text"]["text"] for m in wiad} == {"Połącz swoje AI", "Connect your AI"}


def test_gosc_obcy_i_bot_nie_dostaja_zaproszenia(b):
    w = slack_zaproszenia.zapros(klient(b), ZESPOL, ANIA, [GOSC, OBCY, ROBOT])
    assert sorted(w.spoza) == sorted([GOSC, OBCY, ROBOT]) and dostali(b) == []


def test_drugie_klikniecie_nie_pisze_drugi_raz_a_nieudane_mozna_ponowic(b):
    b.atrapa.bledy["chat.postMessage"] = "ratelimited_test"
    assert slack_zaproszenia.zapros(klient(b), ZESPOL, ANIA, [BARTEK]).nie_wyszlo == [BARTEK]
    b.atrapa.bledy.clear()
    przed = len(dostali(b))
    assert slack_zaproszenia.zapros(klient(b), ZESPOL, ANIA, [BARTEK]).wyslane == [BARTEK]
    assert slack_zaproszenia.zapros(klient(b), ZESPOL, ANIA, [BARTEK]).wczesniej == [BARTEK]
    assert len(dostali(b)) == przed + 1


def test_dwa_klikniecia_naraz_to_jedna_wiadomosc(b):
    wyniki = []
    watki = [
        threading.Thread(target=lambda: wyniki.append(slack_zaproszenia.zapros(klient(b), ZESPOL, ANIA, [BARTEK])))
        for _ in range(3)
    ]
    [w.start() for w in watki]
    [w.join() for w in watki]
    assert sum(len(w.wyslane) for w in wyniki) == 1 and len(dostali(b)) == 1


def test_po_dobie_mozna_zaprosic_ponownie(tmp_path, monkeypatch):
    z = zespol.Zespol(tmp_path, "https://kamil.example.test/start/")
    assert z.zajmij_zaproszenie("slack", "T1", "U1") and not z.zajmij_zaproszenie("slack", "T1", "U1")
    assert z.zaproszone("slack", "T1") == {"U1"} and z.zaproszone("slack", "T2") == set()
    teraz = zespol.time.time()
    monkeypatch.setattr(zespol, "time", SimpleNamespace(time=lambda: teraz + zespol.ZAPROSZENIE_WAZNE_S + 1))
    assert z.zaproszone("slack", "T1") == set() and z.zajmij_zaproszenie("slack", "T1", "U1")


def test_lista_osob_mowi_kto_ma_juz_kamila(b, monkeypatch):
    monkeypatch.setattr(
        kamile, "biezace", lambda: SimpleNamespace(katalog_zespolu=lambda: [{"osoba": CELINA, "nazwa": "Celina"}])
    )
    zespol.zespol().zajmij_zaproszenie("slack", ZESPOL, BARTEK)
    lista = slack_zaproszenia.ludzie(klient(b), ZESPOL, ANIA)
    assert [(o["nazwa"], o["stan"]) for o in lista] == [("Bartek", "zaproszona"), ("Celina", "ma_kamila")]


# --- Biurko -----------------------------------------------------------------------------------------------
def test_przycisk_na_biurku_ma_tylko_wlasciciel(b):
    b.otworz()
    assert slack_biurko.AKCJA_ZAPROS in dict(guziki(b.widok()))
    b.otworz(BARTEK)
    assert slack_biurko.AKCJA_ZAPROS not in dict(guziki(b.widok(BARTEK)))


def test_z_biurka_wybor_osob_i_wynik_na_gorze(b):
    b.otworz()
    b.klik(slack_biurko.AKCJA_ZAPROS, "1")
    (okno,) = b.wywolania("views.open")
    assert "multi_users_select" in (okno["view"] if isinstance(okno["view"], str) else json.dumps(okno["view"]))
    zatwierdz(b, [BARTEK, GOSC])
    czekaj(lambda: f"Zaproszenie wysłane: <@{BARTEK}>" in napis(b.widok()))
    assert f"spoza zespołu: <@{GOSC}>" in napis(b.widok())
    assert len(dostali(b)) == 1


def test_cudze_klikniecie_nie_zaprasza(b):
    b.klik(slack_biurko.AKCJA_ZAPROS, "1", kto=BARTEK)
    assert b.wywolania("views.open") == []
    zatwierdz(b, [CELINA], kto=BARTEK)
    threading.Event().wait(0.3)
    assert dostali(b) == []


# --- aplikacja --------------------------------------------------------------------------------------------
@pytest.fixture
def okno(api, b, monkeypatch):  # noqa: F811
    from openkamil.kanaly import slack_lokalny

    c, z = api
    monkeypatch.setattr(slack_lokalny, "_menedzer", SimpleNamespace(klient=lambda: klient(b), zespol=lambda: ZESPOL))
    return c, z, b


def test_aplikacja_pokazuje_ludzi_i_zaprasza(okno, monkeypatch):
    c, z, b = okno
    z.zapamietaj("slack", ZESPOL, ANIA)
    with monkeypatch.context() as m:
        m.setattr(z, "wlasciciel", lambda *_: None)
        r = c.get("/ai/zespol/ludzie")
        assert r.status_code == 409 and "To ja" in r.json()["detail"]  # nie wiadomo, kto zaprasza
    z.ustaw_wlasciciela("slack", ZESPOL, ANIA)
    assert [o["id"] for o in c.get("/ai/zespol/ludzie").json()] == [BARTEK, CELINA]
    r = c.post("/ai/zespol/zapros", json={"osoby": [BARTEK]}, headers=H)
    assert r.status_code == 200 and r.json()["wyslane"] == [BARTEK], r.text
    assert len(dostali(b)) == 1
    assert c.get("/ai/zespol/ludzie").json()[0]["stan"] == "zaproszona"


def test_zaproszen_nie_wysle_strona_z_internetu(okno):
    c, z, b = okno
    z.zapamietaj("slack", ZESPOL, ANIA)
    z.ustaw_wlasciciela("slack", ZESPOL, ANIA)
    obca = {**H, "Origin": "https://kamil.example.test"}
    assert c.post("/ai/zespol/zapros", json={"osoby": [BARTEK]}, headers=obca).status_code == 403
    assert c.get("/ai/zespol/ludzie", headers=obca).status_code == 403
    assert c.post("/ai/zespol/zapros", json={"osoby": ["#kanal"]}, headers=H).status_code == 422
    assert dostali(b) == []


def test_bez_listy_osob_aplikacja_mowi_gdzie_zaprosic(okno):
    c, z, b = okno
    z.zapamietaj("slack", ZESPOL, ANIA)
    z.ustaw_wlasciciela("slack", ZESPOL, ANIA)
    b.atrapa.bledy["users.list"] = "missing_scope"
    r = c.get("/ai/zespol/ludzie")
    assert r.status_code == 409 and "zakładka Home" in r.json()["detail"]
