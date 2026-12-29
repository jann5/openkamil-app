"""Ustawienia Kamila bez aplikacji (ustawienia_osoby.py, kanaly/slack_ustawienia.py): komendy, okno, zakładka Biurko i
zwykłe zdanie do Kamila, wszystko z jednego spisu. Slack i konta AI to lokalne atrapy."""

import json
import time

import pytest
import yaml

from openkamil import jezyk_wybrany, narzedzia, nowosci, oddaj, ustawienia_osoby, zgody
from openkamil.ai import komunikatory, logowanie
from openkamil.config import ustawienia
from openkamil.kanaly import slack_biurko, slack_ustawienia, slack_zlec
from openkamil.narzedzia import Praca
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.podlaczenie import MANIFEST
from openkamil.zespol import Zespol

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_oddaj_kamilowi import kliknij
from .test_rozmowa import slack  # noqa: F401  (fixture)
from .test_zlec_kamilowi import DM, biuro, komenda, okno, tylko_dla_niej  # noqa: F401  (fixture)


def _model(slug, nazwa, *poziomy):
    return {"slug": slug, "nazwa": nazwa, "wysilki": [{"id": p} for p in poziomy], "wysilek": "medium"}


class Usluga:
    """Dwa konta: Claude z trzema modelami i ChatGPT z dwoma. Bez wyboru Kamil pracuje na Claude."""

    MODELE = {
        "claude": [
            _model("claude-opus-5-6", "Opus 5.6", "low", "medium", "high"),
            _model("claude-sonnet-5-6", "Sonnet 5.6", "low", "medium", "high"),
            _model("claude-haiku-5-5", "Haiku 5.5"),
        ],
        "chatgpt": [_model("gpt-9", "GPT-9", "medium", "xhigh"), _model("gpt-9-mini", "GPT-9 mini", "medium")],
    }

    def __init__(self):
        self.czekaj = 0.0
        self.polaczone = ["claude", "chatgpt"]

    def konta(self):
        time.sleep(self.czekaj)
        nazwy = {"claude": "Claude", "chatgpt": "ChatGPT"}
        return [{"dostawca": d, "konto": "moje", "nazwa": nazwy[d], "zalogowany": True} for d in self.polaczone]

    def limity(self):
        time.sleep(self.czekaj)
        okna = [{"nazwa": "5h", "procent": 23, "reset": 1798200000}, {"nazwa": "tydzien", "procent": 61, "reset": None}]
        limit = {"claude": {"okna": okna, "plan": None, "odczytano": 1}}
        return [{"dostawca": d, "konto": "moje", "limit": limit.get(d)} for d in self.polaczone]

    def konto_do_pracy(self, dostawca=None, konto=None):
        d = dostawca or (self.polaczone[0] if self.polaczone else None)
        return (d, None, type("K", (), {"account_id": "moje"})()) if d in self.polaczone else None

    def modele(self, dostawca, konto=None):  # noqa: ARG002
        return {"modele": self.MODELE[dostawca]}

    def zna_model(self, dostawca, konto, model):  # noqa: ARG002
        return not model or any(m["slug"] == model for m in self.MODELE[dostawca])

    def zalecane(self, dostawca, konto):  # noqa: ARG002
        return {"claude": ("claude-sonnet-5-6", "medium"), "chatgpt": ("gpt-9", "medium")}[dostawca]

    def ustawienia_pracy(self, dostawca, konto, model, wysilek):  # noqa: ARG002
        szukany = model or self.zalecane(dostawca, konto)[0]
        m = next(m for m in self.MODELE[dostawca] if m["slug"] == szukany)
        return model, wysilek if any(w["id"] == wysilek for w in m["wysilki"]) else None


@pytest.fixture(autouse=True)
def usluga(monkeypatch, tmp_path):
    """Ania podłączyła Kamila, Bartek jest w jej zespole."""
    u = Usluga()
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    monkeypatch.setattr(ustawienia(), "katalog_danych", tmp_path)
    monkeypatch.setattr(Zespol, "wlasciciel", lambda *_: ANIA)
    monkeypatch.setattr(Zespol, "adres_zaproszenia", lambda *_: "https://openkamil.test/zaproszenie")
    ustawienia_osoby.zapomnij()
    return u


@pytest.fixture
def s(biuro, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(ustawienia(), "katalog_danych", tmp_path)  # atrapa Slacka tworzy ustawienia od nowa
    from openkamil.__main__ import migruj

    migruj()
    return biuro


def zapis():
    return komunikatory.wczytaj(ustawienia().katalog_danych, "slack")


def pola(v) -> dict[str, dict]:
    return {b["block_id"].split(":")[0]: b["element"] for b in v["blocks"] if b["type"] == "input"}


def nazwy(e) -> list[str]:
    grupy = e.get("option_groups") or [{"options": e["options"]}]
    return [o["text"]["text"] for g in grupy for o in g["options"]]


def cale(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def stan_okna(v, **zmiany) -> dict:
    """To, co odsyła Slack: zaznaczenia z okna, a w `zmiany` to, co kliknął człowiek (nazwa albo lista nazw)."""
    wynik: dict = {}
    for b in v["blocks"]:
        if b["type"] != "input":
            continue
        e, id_ = b["element"], b["block_id"].split(":")[0]
        opcje = [o for g in e.get("option_groups") or [e] for o in g["options"]]
        if id_ in zmiany:
            chce = [zmiany[id_]] if isinstance(zmiany[id_], str) else zmiany[id_]
            wybrane = [o for o in opcje if o["text"]["text"] in chce]
            assert len(wybrane) == len(chce), nazwy(e)
        else:
            wybrane = e.get("initial_options") or ([e["initial_option"]] if "initial_option" in e else [])
        if e["type"] in ("checkboxes", "multi_static_select"):
            pole = {"type": e["type"], "selected_options": wybrane}
        else:
            pole = {"type": e["type"], "selected_option": wybrane[0] if wybrane else None}
        wynik[b["block_id"]] = {e["action_id"]: pole}
    return {"values": wynik}


def zapisz_okno(s, v, kto=ANIA, **zmiany):  # noqa: F811
    widok = {**v, "id": "V1", "state": stan_okna(v, **zmiany)}
    kliknij(s, {"type": "view_submission", "user": {"id": kto}, "view": widok})


def okna(s) -> int:  # noqa: F811
    return sum(n == "views.open" for n, _ in s.klient.wywolania)


# --- komendy ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "wpis", ["model opus 5.6", "model: Opus 5.6", "model na opus", "settings model claude-opus-5-6"]
)
def test_model_zmienia_sie_od_razu_i_widzi_to_tylko_ta_osoba(s, tylko_dla_niej, wpis):  # noqa: F811
    komenda(s, wpis)
    assert (zapis().wybor.dostawca, zapis().wybor.konto, zapis().wybor.model) == ("claude", "moje", "claude-opus-5-6")
    ((_, tekst),) = tylko_dla_niej
    assert "Model: Opus 5.6." in tekst and "od następnego zlecenia" in tekst
    assert not s.zlecenia and not s.klient.wyslane() and not okna(s)


def test_model_z_innego_konta_przelacza_tez_konto(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "model gpt-9 mini")
    assert (zapis().wybor.dostawca, zapis().wybor.model) == ("chatgpt", "gpt-9-mini")


def test_sama_nazwa_pokazuje_liste_z_prawdziwymi_nazwami(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "model")
    v = okno(s)
    e = pola(v)["model"]
    assert set(pola(v)) == {"model"} and nazwy(e) == ["Opus 5.6", "Sonnet 5.6", "Haiku 5.5", "GPT-9", "GPT-9 mini"]
    assert [g["label"]["text"] for g in e["option_groups"]] == ["Claude", "ChatGPT"]
    assert e["initial_option"]["text"]["text"] == "Sonnet 5.6"
    assert zapis() is None and not tylko_dla_niej and not s.zlecenia
    zapisz_okno(s, v, model="Haiku 5.5")
    assert zapis().wybor.model == "claude-haiku-5-5" and zapis().wybor.wysilek is None
    assert "Model: Haiku 5.5." in tylko_dla_niej[0][1]


# --- /usage, /model, /effort --------------------------------------------------------------------------------------------
def test_skroty_sa_w_manifescie_i_kazdy_cos_znaczy():
    m = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))["features"]["slash_commands"]
    assert [k["command"] for k in m] == [slack_zlec.KOMENDA, *slack_zlec.SKROTY]
    for nazwa in slack_zlec.SKROTY:
        assert ustawienia_osoby.pyta_o_zuzycie(nazwa[1:]) or ustawienia_osoby.z_nazwy(nazwa[1:], "").ustawienie


def test_model_i_effort_jako_osobne_komendy(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "opus 5.6", nazwa="/model")
    komenda(s, "high", nazwa="/effort")
    assert (zapis().wybor.model, zapis().wybor.wysilek) == ("claude-opus-5-6", "high")
    assert "Model: Opus 5.6." in tylko_dla_niej[0][1] and "Thinking: high." in tylko_dla_niej[1][1]
    assert not s.zlecenia and not s.klient.wyslane() and not okna(s)
    komenda(s, nazwa="/model")
    assert set(pola(okno(s))) == {"model"}
    komenda(s, nazwa="/effort")
    assert set(pola(okno(s))) == {"thinking"}


@pytest.mark.parametrize("wpis", ["stop", "gemini 99", "umowy najmu dla nowego klienta z Krakowa"])
def test_osobna_komenda_nigdy_nie_zleca_ani_nie_zatrzymuje_pracy(s, tylko_dla_niej, wpis):  # noqa: F811
    komenda(s, wpis, nazwa="/model")
    v = okno(s)
    assert "model" in pola(v) and wpis in cale(v) and slack_ustawienia.AKCJA_ZLEC not in cale(v)
    assert not s.zlecenia and zapis() is None and not tylko_dla_niej


@pytest.mark.parametrize(
    ("nazwa", "wpis"), [("/usage", ""), ("/usage", "claude"), ("/kamil", "usage"), ("/kamil", "Zużycie")]
)
def test_zuzycie_widzi_tylko_wlasciciel_konta(s, tylko_dla_niej, nazwa, wpis):  # noqa: F811
    komenda(s, wpis, nazwa=nazwa)
    ((_, tekst),) = tylko_dla_niej
    assert "Claude (tu pracuje Kamil): 5 godzin: 23%, odnowi się <!date^1798200000^" in tekst
    assert "tydzień: 61%" in tekst and "ChatGPT: zużycie nieznane" in tekst
    komenda(s, wpis, nazwa=nazwa, kto=BARTEK, nr="TR2")
    assert "%" not in tylko_dla_niej[1][1] and f"<@{ANIA}>" in tylko_dla_niej[1][1]
    assert not s.zlecenia and not okna(s)


def test_zuzycie_po_angielsku_bez_konta_i_gdy_dostawca_zawiedzie(s, usluga, tylko_dla_niej, monkeypatch):  # noqa: F811
    jezyk_wybrany.ustaw(f"slack:{ZESPOL}:{ANIA}", jezyk_wybrany.ANGIELSKI)
    komenda(s, nazwa="/usage")
    assert "5 hours: 23%, resets" in tylko_dla_niej[0][1] and "week: 61%" in tylko_dla_niej[0][1]
    monkeypatch.setattr(usluga, "limity", lambda: 1 / 0)
    komenda(s, nazwa="/usage", nr="TR2")
    assert tylko_dla_niej[1][1].startswith("I couldn’t check your usage")
    usluga.polaczone = []
    ustawienia_osoby.zapomnij()
    komenda(s, nazwa="/usage", nr="TR3")
    assert tylko_dla_niej[2][1].startswith("No AI account is connected")


def test_wolne_zuzycie_wchodzi_do_okna(s, usluga, monkeypatch):
    monkeypatch.setattr(slack_ustawienia, "NA_OKNO_S", 0.02)
    usluga.czekaj = 0.1
    stara = s.klient.odpowiedz
    monkeypatch.setattr(
        s.klient, "odpowiedz", lambda m, a: {**stara(m, a), **({"view": {"id": "V9"}} if m == "views.open" else {})}
    )
    komenda(s, nazwa="/usage")
    assert "Sprawdzam zużycie" in cale(okno(s))
    zmiany = [a["view"] for n, a in s.klient.wywolania if n == "views.update"]
    assert "61%" in cale(zmiany[-1])


def test_zuzycie_pradu_to_zwykle_zlecenie(s):
    komenda(s, "zużycie prądu w listopadzie")
    assert [z.tekst for z in s.zlecenia] == ["zużycie prądu w listopadzie"]


@pytest.mark.parametrize("wpis", ["model gemini 99", "model gpt"])
def test_zly_albo_niepelny_wpis_otwiera_wybor(s, tylko_dla_niej, wpis):  # noqa: F811
    komenda(s, wpis)
    v = okno(s)
    assert "model" in pola(v) and wpis.removeprefix("model ") in cale(v) and zapis() is None


def test_wpis_ktory_byl_zadaniem_rusza_jednym_kliknieciem(s):
    komenda(s, "model umowy najmu")
    v = okno(s)
    guzik = next(b["elements"][0] for b in v["blocks"] if b["type"] == "actions")
    assert guzik["value"] == "model umowy najmu" and not s.zlecenia
    akcja = {"type": "block_actions", "actions": [{**guzik, "block_id": "x"}], "view": {**v, "id": "V1"}}
    kliknij(s, akcja)
    kliknij(s, akcja)  # drugie kliknięcie nie zleca drugi raz
    assert [z.tekst for z in s.zlecenia] == ["model umowy najmu"] and s.zlecenia[0].miejsce.rozmowa == DM


@pytest.mark.parametrize(
    "wpis",
    [
        "policz faktury z listopada",
        "model umowy najmu dla nowego klienta",
        "ask Tom about the invoice",
        "modelowanie danych",
    ],
)
def test_reszta_to_dalej_zwykle_zlecenie(s, wpis):
    komenda(s, wpis)
    assert [z.tekst for z in s.zlecenia] == [wpis] and not okna(s)


def test_thinking_limit_i_emotka(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "thinking high", nr="1")
    komenda(s, "limit ChatGPT", nr="2")
    komenda(s, "emotka 🦾", nr="3")
    z = zapis()
    assert (z.wybor.model, z.wybor.wysilek, z.limit, z.zapasowe.dostawca) == (
        None,  # modelu nikt nie wybierał: zostaje zalecany
        "high",
        "zapasowe",
        "chatgpt",
    )
    assert oddaj.emotka("slack") == "mechanical_arm" and len(tylko_dla_niej) == 3 and not okna(s)
    komenda(s, "ai chatgpt", nr="4")  # konto zapasowe staje się głównym: człowiek widzi, że zasada limitu się zmieniła
    assert zapis().limit == "pytaj" and "limit: Zapytaj mnie" in tylko_dla_niej[-1][1]


def test_jezyk_kazdy_zmienia_swoj_i_odpowiedz_jest_juz_w_nowym(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "język angielski")
    assert jezyk_wybrany.wybrany(f"slack:{ZESPOL}:{ANIA}") is True
    assert tylko_dla_niej[-1][1] == "Done. Language: English."
    komenda(s, "language polish", kto=BARTEK, nr="2")
    assert jezyk_wybrany.wybrany(f"slack:{ZESPOL}:{BARTEK}") is False
    assert tylko_dla_niej[-1][1] == "Ustawione. Język: Polski."
    assert jezyk_wybrany.wybrany(f"slack:{ZESPOL}:{ANIA}") is True


def test_to_samo_co_jest_mowi_ze_juz_tak_jest(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "model sonnet")
    assert "tak już jest" in tylko_dla_niej[0][1]
    assert zapis().wybor.model == "claude-sonnet-5-6"  # poprosiła wprost, więc to jej wybór, a nie domyślny
    komenda(s, "thinking high", nr="2")
    assert zapis().wybor.model == "claude-sonnet-5-6"


# --- okno -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("wpis", ["ustawienia", "settings", "Ustawienia"])
def test_okno_ze_wszystkim_naraz(s, wpis):
    komenda(s, wpis)
    v = okno(s)
    assert list(pola(v)) == [u.id for u in ustawienia_osoby.USTAWIENIA]
    assert nazwy(pola(v)["model"]) == ["Opus 5.6", "Sonnet 5.6", "Haiku 5.5"]  # modele wybranego konta
    assert v["submit"]["text"] == "Zapisz" and not s.zlecenia


def test_zapis_bez_zmian_nic_nie_zapisuje_i_nic_nie_pisze(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "ustawienia")
    zapisz_okno(s, okno(s))
    assert zapis() is None and not tylko_dla_niej


def test_kilka_zmian_naraz_daje_jedna_odpowiedz(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "ustawienia")
    wylacz = [n.nazwa for n in nowosci.NOWOSCI][1:]
    zapisz_okno(
        s, okno(s), model="Opus 5.6", thinking="high", jezyk="English", pytania=["Wpisy na kanałach"], nowosci=wylacz
    )
    assert (zapis().wybor.model, zapis().wybor.wysilek) == ("claude-opus-5-6", "high")
    assert zgody.swoboda() == {"mail": True, "wiadomosci": True, "wpisy": False}
    assert nowosci.wylaczone() == {nowosci.NOWOSCI[0].id}
    ((_, tekst),) = tylko_dla_niej
    assert tekst.startswith("Done.") and "Model: Opus 5.6." in tekst and "Channel posts" in tekst


def test_zmiana_ai_w_oknie_pokazuje_jego_modele(s):
    komenda(s, "ustawienia")
    v = okno(s)
    widok = {**v, "id": "V1", "hash": "h", "state": stan_okna(v, ai="ChatGPT")}
    akcja = {"action_id": slack_ustawienia.AKCJA_WYBOR, "block_id": "ai:", "type": "radio_buttons"}
    kliknij(s, {"type": "block_actions", "actions": [akcja], "view": widok})
    nowy = [a["view"] for n, a in s.klient.wywolania if n == "views.update"][-1]
    assert nazwy(pola(nowy)["model"]) == ["GPT-9", "GPT-9 mini"] and nazwy(pola(nowy)["thinking"]) == [
        "medium",
        "xhigh",
    ]
    assert zapis() is None  # dopiero „Zapisz” coś zmienia
    zapisz_okno(s, nowy, ai="ChatGPT", thinking="xhigh")
    # Modelu nikt nie wskazał, więc zapis mówi „zalecany”, a nie „wybór człowieka”.
    assert (zapis().wybor.dostawca, zapis().wybor.model, zapis().wybor.wysilek) == ("chatgpt", None, "xhigh")


def test_wolne_konta_ai_najpierw_otwieraja_okno(s, usluga, monkeypatch):
    """Slack czeka na okno 3 sekundy, a program dostawcy potrafi odpowiadać dłużej."""
    monkeypatch.setattr(slack_ustawienia, "NA_OKNO_S", 0.05)
    usluga.czekaj = 0.3
    stara = s.klient.odpowiedz
    monkeypatch.setattr(
        s.klient, "odpowiedz", lambda m, a: {**stara(m, a), **({"view": {"id": "V9"}} if m == "views.open" else {})}
    )
    komenda(s, "model")
    assert "Sprawdzam" in cale(okno(s)) and "submit" not in okno(s)
    (zmiana,) = [a for n, a in s.klient.wywolania if n == "views.update"]
    assert zmiana["view_id"] == "V9" and "Opus 5.6" in cale(zmiana["view"])


def test_gdy_okno_sie_nie_otworzy_czlowiek_dostaje_inny_sposob(s, tylko_dla_niej, monkeypatch):  # noqa: F811
    stara = s.klient.odpowiedz
    monkeypatch.setattr(
        s.klient,
        "odpowiedz",
        lambda m, a: {"ok": False, "error": "expired_trigger_id"} if m == "views.open" else stara(m, a),
    )
    komenda(s, "model")
    assert tylko_dla_niej[0][1] == slack_ustawienia.BEZ_OKNA


# --- cudze konto AI ---------------------------------------------------------------------------------------------------
def test_osoba_na_cudzym_koncie_widzi_a_zmienia_tylko_swoje(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "settings", kto=BARTEK)
    v = okno(s)
    assert list(pola(v)) == ["jezyk"] and "Sonnet 5.6" in cale(v) and f"<@{ANIA}>" in cale(v)
    assert "https://openkamil.test/zaproszenie" in cale(v) and v["title"]["text"] == "Kamil settings"
    komenda(s, "model opus 5.6", kto=BARTEK, nr="2")
    assert zapis() is None and not pola(okno(s)) and "submit" not in okno(s)


def test_podrobione_okno_nie_zmienia_wspolnych_ustawien(s, tylko_dla_niej):  # noqa: F811
    komenda(s, "ustawienia")
    zapisz_okno(s, okno(s), kto=BARTEK, model="Opus 5.6", pytania=[], emotka="📥 :inbox_tray:")
    assert zapis() is None and not any(zgody.swoboda().values()) and oddaj.emotka("slack") != "inbox_tray"
    tekst = tylko_dla_niej[0][1]
    assert tekst.count("Bez zmian") == 3 and "Ustawione" not in tekst


def test_bez_konta_ai_jest_nastepny_krok(s, usluga):
    usluga.polaczone = []
    komenda(s, "model")
    assert "Ustawienia › Konta AI" in cale(okno(s))


# --- Biurko -----------------------------------------------------------------------------------------------------------
def test_z_biurka_otwiera_sie_to_samo_okno_a_odpowiedz_zostaje_na_biurku(s, tylko_dla_niej, monkeypatch):  # noqa: F811
    noty = []
    monkeypatch.setattr(slack_biurko, "powiedz", lambda _c, kto, tekst, *_: noty.append((kto, tekst)))
    akcja = {"action_id": slack_biurko.AKCJA_USTAWIENIA, "block_id": "x", "type": "button", "value": "ustawienia"}
    kliknij(s, {"type": "block_actions", "trigger_id": "TR9", "actions": [akcja], "view": {"id": "H", "type": "home"}})
    v = okno(s)
    assert list(pola(v)) == [u.id for u in ustawienia_osoby.USTAWIENIA]
    zapisz_okno(s, v, model="Haiku 5.5")
    assert zapis().wybor.model == "claude-haiku-5-5" and not tylko_dla_niej and not s.klient.wyslane()
    assert noty[0][0] == f"slack:{ZESPOL}:{ANIA}" and "Haiku 5.5" in noty[0][1]


# --- zwykłe zdanie do Kamila ------------------------------------------------------------------------------------------
def praca(kto=ANIA) -> Praca:
    return Praca(
        Gdzie(f"slack:{ZESPOL}:{kto}", f"slack:{ZESPOL}"),
        kto=f"slack:{ZESPOL}:{kto}",
        slowa=("przełącz się na Opus 5.6",),
    )


def _wykonaj(a, kto=ANIA):
    return ustawienia_osoby._wykonaj(praca(kto), a)


def test_narzedzie_jest_z_tego_samego_spisu(s):
    assert ustawienia_osoby.NARZEDZIE in {n.nazwa for n in narzedzia.NARZEDZIA}
    lista = _wykonaj({})
    assert all(f"- {u.id} (" in lista for u in ustawienia_osoby.USTAWIENIA) and "Opus 5.6" in lista
    assert "Model: Opus 5.6." in _wykonaj({"ustawienie": "model", "wartosc": "Opus 5.6"})
    assert zapis().wybor.model == "claude-opus-5-6"
    with pytest.raises(BladPamieci, match="nie ma takiej opcji"):
        _wykonaj({"ustawienie": "model", "wartosc": "Opus 99"})
    with pytest.raises(BladPamieci, match=ANIA):
        _wykonaj({"ustawienie": "model", "wartosc": "Haiku 5.5"}, BARTEK)
    assert zapis().wybor.model == "claude-opus-5-6"


def test_narzedzie_podaje_zuzycie_tylko_wlascicielowi(s):
    assert "5 godzin: 23%, odnowi się" in _wykonaj({"ustawienie": "zużycie"})
    assert "%" not in _wykonaj({"ustawienie": "usage"}, BARTEK)


def test_narzedzie_nie_wylacza_pytania_o_zgode(s):
    with pytest.raises(BladPamieci, match="sama osoba"):
        _wykonaj({"ustawienie": "pytania", "wartosc": "maile", "wlacz": False})
    assert not any(zgody.swoboda().values())
    zgody.ustaw_swobode("mail", True)
    _wykonaj({"ustawienie": "pytania", "wartosc": "maile"})
    assert not zgody.swoboda()["mail"]
