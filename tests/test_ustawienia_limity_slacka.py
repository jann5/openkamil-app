"""Okno ustawień w Slacku, próba bez Slacka: gotowe bloki sprawdzone względem limitów z dokumentacji Block Kit.

Slack odrzuca całe okno za jedną za długą opcję, pustą listę albo za duże private_metadata, a człowiek widzi wtedy tylko
„okno się nie otworzyło”. Dlatego każda sytuacja przechodzi tu przez `sprawdz`."""

import json

import pytest

from openkamil import oddaj, ustawienia_osoby
from openkamil.ai.logowanie import BladAi
from openkamil.config import ustawienia
from openkamil.kanaly import slack_ustawienia as su

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_oddaj_kamilowi import kliknij
from .test_rozmowa import slack  # noqa: F401  (fixture)
from .test_ustawienia_w_slacku import _model, cale, nazwy, pola, s, stan_okna, usluga, zapis, zapisz_okno  # noqa: F401
from .test_zlec_kamilowi import biuro, komenda, okno, tylko_dla_niej  # noqa: F401  (fixture)

ADRES = "https://hooks.slack.com/commands/" + "T" * 150  # response_url bywa długi


# --- limity Slacka ----------------------------------------------------------------------------------------------------
def _napis(t: dict, ile: int, rodzaj: str = "plain_text") -> None:
    assert t["type"] == rodzaj and 0 < len(t["text"]) <= ile, (len(t["text"]), t["text"][:80])


def _opcje(e: dict) -> list[dict]:
    assert ("options" in e) != ("option_groups" in e)
    if "option_groups" not in e:
        listy = [e["options"]]
    else:
        assert e["type"] in ("static_select", "multi_static_select") and 1 <= len(e["option_groups"]) <= 100
        for g in e["option_groups"]:
            _napis(g["label"], 75)
        listy = [g["options"] for g in e["option_groups"]]
    ile = 10 if e["type"] in ("radio_buttons", "checkboxes") else 100
    assert all(1 <= len(lista) <= ile for lista in listy), [len(x) for x in listy]
    razem = [o for lista in listy for o in lista]
    for o in razem:
        _napis(o["text"], 75)
        assert 0 < len(o["value"]) <= 150, len(o["value"])
    assert len({o["value"] for o in razem}) == len(razem)
    return razem


def _przycisk(e: dict) -> None:
    _napis(e["text"], 75)
    assert 0 < len(e["action_id"]) <= 255 and len(e.get("url", "")) <= 3000
    assert "value" not in e or 0 < len(e["value"]) <= 2000, len(e["value"])


def sprawdz(v: dict) -> dict:
    """Limity okna i bloków, których używamy: docs.slack.dev, views i Block Kit."""
    assert v["type"] == "modal" and len(v["callback_id"]) <= 255
    assert len(v["private_metadata"]) <= 3000, len(v["private_metadata"])
    for co in ("title", "close", "submit"):
        if co in v:
            _napis(v[co], 24)
    assert 1 <= len(v["blocks"]) <= 100
    assert len(json.dumps(v)) <= 250_000
    id_ = [b["block_id"] for b in v["blocks"] if "block_id" in b]
    assert len(set(id_)) == len(id_) and all(0 < len(x) <= 255 for x in id_)
    for b in v["blocks"]:
        if b["type"] == "section":
            _napis(b["text"], 3000, "mrkdwn")
        elif b["type"] == "actions":
            assert 1 <= len(b["elements"]) <= 25
            for e in b["elements"]:
                assert e["type"] == "button"
                _przycisk(e)
        else:
            assert b["type"] == "input" and "submit" in v
            _napis(b["label"], 2000)
            if "hint" in b:
                _napis(b["hint"], 2000)
            e = b["element"]
            assert e["type"] in ("radio_buttons", "checkboxes", "static_select", "multi_static_select")
            assert 0 < len(e["action_id"]) <= 255
            opcje = _opcje(e)
            wiele = e["type"] in ("checkboxes", "multi_static_select")
            assert ("initial_option" if wiele else "initial_options") not in e
            zaznaczone = e.get("initial_options", [e["initial_option"]] if "initial_option" in e else None)
            assert zaznaczone is None or (zaznaczone and all(o in opcje for o in zaznaczone))
    return v


def ostatnie(s) -> dict:  # noqa: F811
    v = [a["view"] for n, a in s.klient.wywolania if n in ("views.open", "views.update")][-1]
    return json.loads(v) if isinstance(v, str) else v


def zmien_ai(s, v, nazwa) -> dict:  # noqa: F811
    widok = {**v, "id": "V1", "hash": "h", "state": stan_okna(v, ai=nazwa)}
    akcja = {"action_id": su.AKCJA_WYBOR, "block_id": "ai:", "type": "radio_buttons"}
    kliknij(s, {"type": "block_actions", "actions": [akcja], "view": widok})
    return ostatnie(s)


JEZYKI = pytest.mark.parametrize("slowo", ["ustawienia", "settings"])
NAZWY = [u.id for u in ustawienia_osoby.USTAWIENIA]


# --- kto otwiera ------------------------------------------------------------------------------------------------------
@JEZYKI
def test_wlasciciel_z_dwoma_kontami(s, slowo):  # noqa: F811
    komenda(s, slowo, adres=ADRES)
    v = sprawdz(okno(s))
    assert list(pola(v)) == NAZWY
    nowe = sprawdz(zmien_ai(s, v, "ChatGPT"))
    assert nazwy(pola(nowe)["model"]) == ["GPT-9", "GPT-9 mini"]


@pytest.mark.parametrize("co", NAZWY)
@pytest.mark.parametrize("kto", [ANIA, BARTEK])
def test_kazde_ustawienie_osobno(s, tylko_dla_niej, co, kto):  # noqa: F811
    komenda(s, co, kto=kto, adres=ADRES)
    sprawdz(okno(s))


@JEZYKI
def test_osoba_bez_uprawnien(s, slowo):  # noqa: F811
    komenda(s, slowo, kto=BARTEK, adres=ADRES)
    assert list(pola(sprawdz(okno(s)))) == ["jezyk"]


@JEZYKI
@pytest.mark.parametrize("kto", [ANIA, BARTEK])
def test_bez_polaczonego_konta(s, usluga, slowo, kto):  # noqa: F811
    usluga.polaczone = []
    komenda(s, slowo, kto=kto, adres=ADRES)
    v = sprawdz(okno(s))
    assert not {"ai", "model", "thinking", "limit"} & set(pola(v)) and "jezyk" in pola(v)
    # Następny krok: właściciel łączy konto w aplikacji, a kolega ma przycisk „Połącz swoje AI”.
    assert ("https://openkamil.test/zaproszenie" in cale(v)) == (kto == BARTEK)
    if kto == ANIA:
        assert "OpenKamil: Ustawienia › Konta AI" in cale(v) or "OpenKamil app: Settings › AI accounts" in cale(v)


# --- dużo i długo -----------------------------------------------------------------------------------------------------
def test_najdluzsze_nazwy_i_wiele_kont(s, usluga, monkeypatch):  # noqa: F811
    """Dziesięć kont z najdłuższą etykietą i 130 modeli na koncie: obecny wybór zostaje na liście, nawet gdy jest ostatni."""
    konta = [f"{'k' * 38}{i:02}" for i in range(10)]
    modele = [_model(f"{'m' * 77}{i:03}", f"Ęą {'długi model ' * 9}{i}", "low", "high") for i in range(130)]
    monkeypatch.setattr(
        usluga,
        "konta",
        lambda: [
            {
                "dostawca": "chatgpt",
                "konto": k,
                "etykieta": f"{k[-2:]} {'Ż' * 57}",
                "nazwa": "ChatGPT",
                "zalogowany": True,
            }
            for k in konta
        ],
    )
    monkeypatch.setattr(
        usluga, "konto_do_pracy", lambda *_: ("chatgpt", None, type("K", (), {"account_id": konta[-1]})())
    )
    monkeypatch.setattr(usluga, "modele", lambda *_: {"modele": modele})
    monkeypatch.setattr(usluga, "zalecane", lambda *_: (modele[-1]["slug"], "low"))
    komenda(s, "ustawienia", adres=ADRES)
    e = pola(sprawdz(okno(s)))["model"]
    assert e["initial_option"]["value"].endswith("129")
    komenda(s, "model", nr="2", adres=ADRES)
    e = pola(sprawdz(okno(s)))["model"]
    assert len(e["option_groups"]) == 10 and e["initial_option"]["value"].endswith("129")
    komenda(s, "limit", nr="3", adres=ADRES)
    assert len(nazwy(pola(sprawdz(okno(s)))["limit"])) == 11


def test_wlasna_dluga_emotka(s):  # noqa: F811
    oddaj.ustaw_emotke("slack", "e" * 80)
    komenda(s, "ustawienia")
    assert "initial_option" in pola(sprawdz(okno(s)))["emotka"]


@pytest.mark.parametrize("pada", [False, True])
def test_konto_bez_listy_modeli(s, usluga, monkeypatch, pada):  # noqa: F811
    """Program dostawcy nie podał modeli: okno pokazuje, co jest ustawione, a reszta dalej się zmienia."""

    def modele(dostawca, *_):
        if dostawca == "claude" and pada:
            raise BladAi(404, "nie ma")
        return {"modele": [] if dostawca == "claude" else usluga.MODELE[dostawca]}

    monkeypatch.setattr(usluga, "modele", modele)
    komenda(s, "ustawienia")
    v = sprawdz(okno(s))
    assert not {"model", "thinking"} & set(pola(v)) and {"ai", "limit"} <= set(pola(v))
    assert "Nie mam teraz listy modeli" in cale(v) and "Sonnet 5.6" in cale(v)
    nowe = sprawdz(zmien_ai(s, v, "ChatGPT"))
    assert {"model", "thinking"} <= set(pola(nowe))
    zapisz_okno(s, nowe, ai="ChatGPT", model="GPT-9 mini")
    assert zapis().wybor.model == "gpt-9-mini"


def test_ai_ustawione_przez_administratora(s, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ustawienia(), "polecenie_ai", "claude -p")
    komenda(s, "ustawienia")
    assert "model" not in pola(sprawdz(okno(s)))
    komenda(s, "model", nr="2")  # nazwane wprost: zdanie zamiast pustego okna
    assert "To ustawia właściciel konta AI" in cale(sprawdz(okno(s)))


# --- wpis człowieka ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("znak", ["ą", "<", "&", '"', "\\", "🦾"])
@pytest.mark.parametrize("glowa", ["model", "ustawienia"])
def test_dziwny_wpis_miesci_sie_w_oknie_i_zostaje_po_zmianie(s, tylko_dla_niej, znak, glowa):  # noqa: F811
    wpis = f"{glowa} {znak * 40} {znak * 40}"
    komenda(s, wpis, adres=ADRES)
    v = sprawdz(okno(s))
    assert su.Skad.z(v).wpis == wpis and "wpis" not in json.loads(v["private_metadata"])
    if glowa == "ustawienia":
        nowe = sprawdz(zmien_ai(s, v, "ChatGPT"))  # okno złożone od nowa dalej pamięta wpis
        guzik = next(b["elements"][0] for b in nowe["blocks"] if b["type"] == "actions")
        assert guzik["action_id"] == su.AKCJA_ZLEC and guzik["value"] == wpis


@pytest.mark.parametrize(
    "wpis", ["model " + "ą" * 3900, "model https://firma.test/" + "a" * 3000, "ustawienia " + "x" * 101]
)
def test_bardzo_dlugi_wpis_to_zwykle_zadanie(s, wpis):  # noqa: F811
    komenda(s, wpis)
    assert [z.tekst for z in s.zlecenia] == [wpis]


@pytest.mark.parametrize("ile", [1, 1900, 1901, 4000])
@pytest.mark.parametrize("kto", [ANIA, BARTEK])
@pytest.mark.parametrize("en", [False, True])
def test_dlugi_wpis_wprost_do_okna(s, ile, kto, en):  # noqa: F811
    """To samo bez komendy: `okno()` dostaje dowolnie długi wpis."""
    sk = su.Skad(skad="C5", adres=ADRES, uwaga="&amp;" * 100, wpis="ą" * ile, en=en)
    v = sprawdz(su.okno(ustawienia_osoby.stan("slack", ZESPOL, kto), sk))
    assert su.Skad.z(v) == su.Skad(**{**sk.__dict__, "wpis": sk.wpis if ile <= su.MAX_GUZIKA else ""})


def test_dlugie_odstepy_w_srodku_wpisu(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "model" + " " * 3000 + "gemini", adres=ADRES)
    v = sprawdz(okno(s))
    assert "gemini" in cale(v) and "model" in pola(v)
