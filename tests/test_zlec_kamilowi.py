"""„Zleć z każdego miejsca” (kanaly/slack_zlec.py): `/kamil` i skrót „Zleć Kamilowi”, z lokalną atrapą API Slacka."""

import ast
import json
import re
import threading
import time
from datetime import UTC
from pathlib import Path
from urllib.parse import urlencode

import pytest
from slack_bolt.request import BoltRequest
from slack_sdk import WebClient

from openkamil import kolejka as kol
from openkamil.bot import utworz_bota
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly import slack_zlec, slowa_kart
from openkamil.wykonawca import slowa_osoby

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401  (fixture)
from .test_oddaj_kamilowi import kliknij
from .test_rozmowa import slack, wiadomosc  # noqa: F401  (fixture)

ADRES = "https://hooks.slack.com/commands/T1/1/x"
DM = "D" + ANIA


@pytest.fixture
def biuro(slack, monkeypatch):  # noqa: F811
    """Kamil jest na C1, a na C9 go nie ma. Slack podaje numer rozmowy przy wysłaniu wiadomości."""
    k = slack.klient
    k.kanaly = [{"id": "C1", "is_private": False, "is_member": True}]
    k.osoby = {
        ANIA: {"id": ANIA, "locale": "pl-PL", "tz": "Europe/Warsaw"},
        BARTEK: {"id": BARTEK, "locale": "en-US", "tz": "Europe/London"},
    }
    stara = k.odpowiedz

    def odpowiedz(m, a):
        if m == "chat.postMessage" and a.get("channel") == "C9":
            return {"ok": False, "error": "not_in_channel"}
        r = stara(m, a)
        if m == "chat.postMessage" and r["ok"]:
            r["channel"] = a["channel"]
        if m == "chat.getPermalink" and r["ok"]:
            r["permalink"] = "https://firma.slack.com/archives/DUANIA/p1"
        return r

    monkeypatch.setattr(k, "odpowiedz", odpowiedz)
    return slack


@pytest.fixture(autouse=True)
def tylko_dla_niej(monkeypatch) -> list[tuple[str, str]]:
    """Odpowiedzi na komendę (response_url): widzi je tylko osoba, która ją wpisała."""
    wyslane: list[tuple[str, str]] = []

    class Adres:
        def __init__(self, url):
            self.url = url

        def send(self, *, text, response_type, replace_original):
            assert response_type == "ephemeral" and replace_original is False
            wyslane.append((self.url, text))
            return type("R", (), {"status_code": 200})()

    monkeypatch.setattr(slack_zlec, "WebhookClient", Adres)
    return wyslane


def z_kolejka(s, k):
    """Ten sam bot, ale z kolejką serwera, jak w aplikacji."""
    s.app = utworz_bota(
        ustawienia(),
        wykonawca=lambda z: s.wykonawca(z),
        client=WebClient(token="xoxb-test", base_url=s.klient.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    return k


def komenda(s, tekst="", *, nr="TR1", kto=ANIA, kanal="C5", nazwa="/kamil", adres=ADRES) -> None:
    pola = {
        "command": nazwa,
        "text": tekst,
        "team_id": ZESPOL,
        "user_id": kto,
        "channel_id": kanal,
        "response_url": adres,
        "trigger_id": nr,
    }
    r = s.app.dispatch(
        BoltRequest(body=urlencode(pola), headers={"content-type": ["application/x-www-form-urlencoded"]})
    )
    assert r.status == 200 and not r.body  # potwierdzenie bez treści: na kanale nic nie widać


def okno(s) -> dict:
    v = [a["view"] for n, a in s.klient.wywolania if n == "views.open"][-1]
    return json.loads(v) if isinstance(v, str) else v


def wyslij_okno(s, v, co, *, kiedy=None, gdzie=None, nr="V1", kto=ANIA) -> None:
    pola = {
        "co": {"co": {"type": "plain_text_input", "value": co}},
        "kiedy": {"kiedy": {"type": "datetimepicker", "selected_date_time": kiedy}},
        "gdzie": {"gdzie": {"type": "conversations_select", "selected_conversation": gdzie}},
    }
    kliknij(s, {"type": "view_submission", "user": {"id": kto}, "view": {**v, "id": nr, "state": {"values": pola}}})


def w_kolejce() -> list[str]:
    with sesja() as s:
        return [w.stan for w in s.query(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id)]


# --- komenda ------------------------------------------------------------------------------------------------------------------
def test_komenda_oddaje_prywatnie_takze_tam_gdzie_kamila_nie_ma(biuro, tylko_dla_niej):
    komenda(biuro, "policz faktury <#C77|sprzedaz> z <@UBARTEK|bartek>", kanal="C9")
    (z,) = biuro.zlecenia
    assert (z.zlecajacy, z.miejsce.rozmowa, z.prywatna, z.tekst) == (
        ANIA,
        DM,
        True,
        "policz faktury <#C77> z <@UBARTEK>",
    )
    assert [x for x in slowa_osoby(z) if x] == [z.tekst]  # polecenie wpisała sama osoba
    assert {a["channel"] for a in biuro.klient.wyslane()} == {DM}
    assert biuro.klient.wyslane()[-1]["thread_ts"] == z.miejsce.watek
    ((adres, tekst),) = tylko_dla_niej
    assert adres == ADRES and tekst.startswith(slack_zlec.PRZYJETE) and "firma.slack.com" in tekst


def test_komenda_w_rozmowie_z_kamilem_nie_powtarza_potwierdzenia(biuro, tylko_dla_niej):
    komenda(biuro, "policz faktury", kanal=DM)
    assert len(biuro.zlecenia) == 1 and tylko_dla_niej == []


def test_dwa_klikniecia_i_ponowienie_to_jedno_zlecenie(biuro, tylko_dla_niej):
    start = threading.Barrier(2)

    def klik():
        start.wait()
        komenda(biuro, "policz faktury")

    w = [threading.Thread(target=klik) for _ in range(2)]
    [x.start() for x in w]
    [x.join(10) for x in w]
    komenda(biuro, "policz faktury")
    assert len(biuro.zlecenia) == 1 and len(tylko_dla_niej) == 1
    komenda(biuro, "policz faktury", nr="TR2")  # wpisane drugi raz świadomie
    assert len(biuro.zlecenia) == 2


def test_inna_nazwa_komendy_tez_dziala(biuro):
    komenda(biuro, "policz faktury", nazwa="/kamil-ai")
    assert len(biuro.zlecenia) == 1


def test_slack_nie_przyjal_slowa_wracaja_i_mozna_ponowic(biuro, tylko_dla_niej):
    biuro.klient.bledy["chat.postMessage"] = "internal_error"
    komenda(biuro, "policz faktury")
    assert biuro.zlecenia == []
    assert tylko_dla_niej[0][1].startswith(slack_zlec.NIE_WYSZLO) and "policz faktury" in tylko_dla_niej[0][1]
    biuro.klient.bledy.clear()
    komenda(biuro, "policz faktury")
    assert len(biuro.zlecenia) == 1


def test_obcy_adres_odpowiedzi_nie_dostaje_niczego(biuro, tylko_dla_niej):
    komenda(biuro, "policz faktury", adres="https://hooks.slack.com.zly.example/x")
    assert len(biuro.zlecenia) == 1 and tylko_dla_niej == []


# --- okno ---------------------------------------------------------------------------------------------------------------------
def test_sama_komenda_i_skrot_otwieraja_to_samo_okno(biuro, tylko_dla_niej):
    komenda(biuro)
    z_komendy = okno(biuro)
    kliknij(biuro, {"type": "shortcut", "callback_id": slack_zlec.SKROT, "trigger_id": "TR2"})
    ze_skrotu = okno(biuro)
    assert z_komendy["blocks"] == ze_skrotu["blocks"] and biuro.zlecenia == []
    assert [(b["block_id"], b.get("optional", False)) for b in ze_skrotu["blocks"]] == [
        ("co", False),
        ("kiedy", True),
        ("gdzie", True),
    ]
    assert len(ze_skrotu["title"]["text"]) <= 24 and len(ze_skrotu["submit"]["text"]) <= 24
    wyslij_okno(biuro, ze_skrotu, "policz faktury")
    wyslij_okno(biuro, ze_skrotu, "policz faktury")  # drugie kliknięcie „Zleć”
    (z,) = biuro.zlecenia
    assert z.miejsce.rozmowa == DM and z.prywatna and tylko_dla_niej == []  # bez adresu osoba widzi wątek w DM


def test_na_kanal_tylko_gdy_osoba_go_wybrala_i_kamil_tam_jest(biuro, tylko_dla_niej):
    komenda(biuro)
    wyslij_okno(biuro, okno(biuro), "policz <!channel>", gdzie="C1")
    (z,) = biuro.zlecenia
    assert (z.miejsce.rozmowa, z.prywatna) == ("C1", False)
    nota = biuro.klient.wyslane()[0]
    assert f"<@{ANIA}> zleca mi to" in nota["text"] and "<!channel>" not in nota["text"]
    assert tylko_dla_niej == [(ADRES, slack_zlec.PRZYJETE_NA_KANAL.format("<#C1>"))]


def test_kanal_bez_kamila_robi_prywatnie_i_mowi_jak_zaprosic(biuro):
    komenda(biuro)
    wyslij_okno(biuro, okno(biuro), "policz faktury", gdzie="C9")
    (z,) = biuro.zlecenia
    assert (z.miejsce.rozmowa, z.prywatna) == (DM, True)
    nota = biuro.klient.wyslane()[0]["text"]
    assert "Nie ma mnie na <#C9>" in nota and "/invite" in nota and "policz faktury" in nota


def test_okno_sie_nie_otworzylo(biuro, tylko_dla_niej):
    biuro.klient.bledy["views.open"] = "expired_trigger_id"
    komenda(biuro)
    assert tylko_dla_niej == [(ADRES, slack_zlec.BEZ_OKNA)]
    kliknij(biuro, {"type": "shortcut", "callback_id": slack_zlec.SKROT, "trigger_id": "TR2"})
    assert [(a["channel"], a["text"]) for a in biuro.klient.wyslane()] == [(DM, slack_zlec.BEZ_OKNA_ZE_SKROTU)]


# --- kiedy ------------------------------------------------------------------------------------------------------------------
def test_na_pozniej_czeka_w_tej_samej_kolejce_i_rusza_po_restarcie(biuro, kolejka):  # noqa: F811
    k = z_kolejka(biuro, kolejka(naraz=2))
    komenda(biuro)
    kiedy = int(time.time()) + 3600
    wyslij_okno(biuro, okno(biuro), "policz faktury", kiedy=kiedy)
    czekaj_az(lambda: w_kolejce() == [kol.CZEKA])
    czekaj_az(lambda: biuro.klient.wyslane())
    (nota,) = biuro.klient.wyslane()
    assert f"Zacznę: <!date^{kiedy}^" in nota["text"] and "„stop”" in nota["text"]
    time.sleep(0.3)
    assert biuro.zlecenia == []

    k.zatrzymaj()  # restart
    with sesja() as s:
        w = s.query(ZlecenieWKolejce).one()
        assert abs(w.nie_przed.replace(tzinfo=UTC).timestamp() - kiedy) < 5
        w.nie_przed = None  # godzina nadeszła
        s.commit()
    z_kolejka(biuro, kolejka(naraz=2))
    czekaj_az(lambda: len(biuro.zlecenia) == 1 and w_kolejce() == [kol.GOTOWE])
    z = biuro.zlecenia[0]
    assert z.miejsce.rozmowa == DM and "policz faktury" in z.tekst and "Europe/Warsaw" in f"{z.nota}{z.tekst}"


def test_godzina_przy_wylaczonej_kolejce_nie_rusza_po_cichu(biuro, tylko_dla_niej):
    kiedy = int(time.time()) + 3600
    komenda(biuro)
    wyslij_okno(biuro, okno(biuro), "policz faktury", kiedy=kiedy, gdzie="C1")
    assert biuro.zlecenia == [] and biuro.klient.wyslane() == []  # na kanale ani słowa o czymś, co nie ruszy
    ((_, tekst),) = tylko_dla_niej
    assert tekst.startswith(slack_zlec.BEZ_KOLEJKI) and "policz faktury" in tekst

    kliknij(biuro, {"type": "shortcut", "callback_id": slack_zlec.SKROT, "trigger_id": "TR2"})  # skrót: prywatnie
    wyslij_okno(biuro, okno(biuro), "policz faktury", kiedy=kiedy)
    assert biuro.zlecenia == [] and [a["channel"] for a in biuro.klient.wyslane()] == [DM]
    wyslij_okno(biuro, okno(biuro), "policz faktury")  # to samo okno bez godziny: rusza
    assert len(biuro.zlecenia) == 1


def test_godzina_ktora_minela_rusza_od_razu(biuro, kolejka):  # noqa: F811
    z_kolejka(biuro, kolejka(naraz=2))
    komenda(biuro)
    wyslij_okno(biuro, okno(biuro), "policz faktury", kiedy=int(time.time()) - 60)
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    assert "Ta godzina już minęła" in biuro.klient.wyslane()[0]["text"]


# --- stop -------------------------------------------------------------------------------------------------------------------
def test_stop_z_kazdego_miejsca_tylko_swoje(biuro, kolejka, tylko_dla_niej):  # noqa: F811
    z_kolejka(biuro, kolejka(naraz=2))
    komenda(biuro, "stop")
    czekaj_az(lambda: tylko_dla_niej == [(ADRES, slack_zlec.NIC_NIE_ROBIE)])
    komenda(biuro, nr="TR2")
    wyslij_okno(biuro, okno(biuro), "policz faktury", kiedy=int(time.time()) + 3600)
    czekaj_az(lambda: w_kolejce() == [kol.CZEKA])
    komenda(biuro, "stop", nr="TR3", kto=BARTEK)
    czekaj_az(lambda: len(tylko_dla_niej) >= 3)
    assert w_kolejce() == [kol.CZEKA]
    komenda(biuro, "stop", nr="TR4")
    czekaj_az(lambda: kol.CZEKA not in w_kolejce())
    assert biuro.zlecenia == []


# --- język -----------------------------------------------------------------------------------------------------------------
def test_osoba_z_angielskim_slackiem_dostaje_angielskie_okno(biuro):
    komenda(biuro, kto=BARTEK)
    assert okno(biuro)["blocks"][0]["label"]["text"] == "What should I do?"


def test_zdania_maja_angielski_odpowiednik():
    polskie = re.compile(r"[ąćęłńóśźż]")
    stale = [
        v
        for k, v in vars(slack_zlec).items()
        if k.isupper() and isinstance(v, str) and " " in v and k != "NOTA_PORA"  # nota jest dla modelu
    ]
    assert len(stale) >= 8
    j = slowa_kart.w_jezyku(slowa_kart.Lista(True))
    for t in stale:
        en = j(t, *("X",) * t.count("{}"))
        assert en != t and not polskie.search(en), t
    assert not polskie.search(json.dumps(slack_zlec.okno(j, "{}"), ensure_ascii=False))
    w_kodzie = [
        w.args[0].value
        for w in ast.walk(ast.parse(Path(slack_zlec.__file__).read_text(encoding="utf-8")))
        if isinstance(w, ast.Call) and getattr(w.func, "id", "") == "j" and isinstance(w.args[0], ast.Constant)
    ]
    assert len(w_kodzie) > 10
    for klucz in w_kodzie:
        pola = ("X",) * klucz.count("{}")
        assert j(klucz, *pola) != klucz.format(*pola), klucz
