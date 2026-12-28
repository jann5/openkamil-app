"""Okno pokazuje „#social” zamiast kodu kanału i bez nazw narzędzi, a zapis zostaje, jaki był. Dane fikcyjne."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from openkamil import config, ludzki_tekst, pamiec, pamiec_md
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, WiadomoscAplikacji
from openkamil.kanaly import slack_wpis
from openkamil.ludzki_tekst import do_slacka, ludzki, z_powrotem

C, OBCY = "C0123ABCD", "C0NIEZNANY1"
ANIA = "U0123ABCD"
TYTUL = f"Wyślij na kanał <#{C}> (slack_napisz) dokładnie tę treść"


class Slack:
    """Slack, który zna jeden kanał i jedną osobę."""

    def __init__(self):
        self.pytania = []

    def conversations_list(self, **_):
        self.pytania.append("lista")
        return {"channels": [{"id": C, "name": "social"}]}

    def conversations_info(self, channel):
        self.pytania.append(channel)
        return {"channel": {}}

    def users_info(self, user):
        self.pytania.append(user)
        return {"user": {"name": "Ania Nowak"} if user == ANIA else {}}


@pytest.fixture(autouse=True)
def slack(monkeypatch):
    s = Slack()
    for nazwa in ("_nazwy", "_osoby", "_listy"):
        monkeypatch.setattr(slack_wpis, nazwa, {})
    monkeypatch.setattr(slack_wpis, "_bez_nazw", set())
    monkeypatch.setattr(ludzki_tekst, "_nieznane", {})
    monkeypatch.setattr(slack_wpis, "klient", lambda _zespol: s)
    return s


@pytest.fixture
def api():
    from openkamil.app import utworz_api

    config.ustawienia.cache_clear()
    migruj()
    return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})


@pytest.mark.parametrize(
    ("zapis", "widac"),
    [
        (TYTUL, "Wyślij na kanał #social dokładnie tę treść"),
        (f"Na kanale <#{OBCY}> Kamil pyta tę osobę", "Na kanale Kamil pyta tę osobę"),
        (f"wpisy na <#{OBCY}> i <#{C}>", "wpisy na kanał i #social"),
        (f"kanał {OBCY} rano, kanał {C} wieczorem", "kanał rano, kanał #social wieczorem"),
        (f"<#{OBCY}> (to kanał <#{OBCY}>)", "kanał"),
        (f"Napisz do <@{ANIA}> (slack_napisz)", "Napisz do @Ania Nowak"),
        (f"Post to channel <#{OBCY}> (slack_napisz) every day", "Post to channel every day"),
        (f"Post in the <#{OBCY}> channel every day", "Post in the channel every day"),
        ("Wyślij (slack_napisz albo teams_napisz, po zgodzie).", "Wyślij (po zgodzie)."),
        ("Wyślij przez slack_napisz raport", "Wyślij raport"),
        ("(slack_napisz) Wyślij raport", "Wyślij raport"),
        ("Na końcu użyj `slack_napisz`.", "Na końcu użyj „Przygotowuję wiadomość”."),
        ("At the end of the day use slack_napisz.", "At the end of the day use “Preparing a message”."),
        ("Wyślij na kanał <#C0123A…", "Wyślij na kanał…"),  # tytuł ucięty w środku kodu
        (f"Wyślij na kanał <#{C}> (slack_na…", "Wyślij na kanał #social…"),
    ],
)
def test_co_widzi_czlowiek(zapis, widac):
    assert ludzki(None, zapis) == widac


@pytest.mark.parametrize(
    "tekst",
    [
        "",
        "Raport (ważne) na #social",
        "plik raport_2026 (moj_plik)",
        "a < b, <#x>, <@waldemar>",
        "Umowa C0123ABCD (kopia)",
    ],
)
def test_zwyklego_tekstu_nie_rusza_i_o_nic_nie_pyta(slack, tekst):
    assert ludzki(None, tekst) == tekst and slack.pytania == []


def test_odlaczony_slack_to_zwykle_kanal(monkeypatch):
    monkeypatch.setattr(slack_wpis, "klient", lambda _zespol: None)
    assert ludzki(None, TYTUL) == "Wyślij na kanał dokładnie tę treść"


def test_o_nieznana_nazwe_nie_pyta_slacka_przy_kazdym_odswiezeniu(slack):
    ludzki(None, f"na <#{OBCY}>")
    ile = len(slack.pytania)
    assert ile and ludzki(None, f"na <#{OBCY}>") == "na kanał" and len(slack.pytania) == ile


def test_do_zapisu_wraca_kod_tam_gdzie_czlowiek_nic_nie_zmienil(monkeypatch):
    dawny = f"Wyślij na kanał <#{C}> (slack_napisz) raport.\nPotem na <#{OBCY}> plan."
    widac = ludzki(None, dawny)
    assert z_powrotem(dawny, widac) == dawny
    assert z_powrotem(dawny, widac.replace("plan", "listę")) == dawny.replace("plan", "listę")
    assert z_powrotem(dawny, widac.replace("raport", "plik")) == dawny.replace("raport", "plik")
    monkeypatch.setattr(slack_wpis, "_nazwy", {})  # okno pokazało nazwę, a potem komputer ruszył od nowa
    assert z_powrotem(f"<#{C}> co rano", "kanał co rano") == f"<#{C}> co rano"


NA_OBCYM = f"Na kanale <#{OBCY}> Kamil pyta tę osobę"


@pytest.mark.parametrize(
    ("dawny", "poprawka", "zapis"),
    [
        (NA_OBCYM, "Na kanale Kamil zawsze pyta tę osobę", f"Na kanale <#{OBCY}> Kamil zawsze pyta tę osobę"),
        (NA_OBCYM, "Na kanale pytaj tę osobę", f"Na kanale <#{OBCY}> pytaj tę osobę"),
        (NA_OBCYM, "Kamil pyta na kanale rano", f"Kamil pyta na kanale <#{OBCY}> rano"),  # przestawione zdanie
        (f"wpisy na <#{OBCY}> i <#{C}>", "posty na kanał i #social", f"posty na <#{OBCY}> i <#{C}>"),
        (f"wpisy na <#{OBCY}> i <#{C}>", "wpisy na kanale i #social", f"wpisy na kanale <#{OBCY}> i <#{C}>"),
        (
            f"Pisz na <#{OBCY}> (slack_napisz) rano",
            "Pisz na kanał co rano",
            f"Pisz na <#{OBCY}> (slack_napisz) co rano",
        ),
        (f"Post to channel <#{OBCY}> daily", "Post to channel twice daily", f"Post to channel <#{OBCY}> twice daily"),
        # Człowiek sam wskazał inny kanał albo skreślił ten: zostają jego słowa.
        (NA_OBCYM, "Na kanale #finanse Kamil pyta tę osobę", "Na kanale #finanse Kamil pyta tę osobę"),
        (NA_OBCYM, "Na #finanse Kamil pyta tę osobę", "Na #finanse Kamil pyta tę osobę"),
        (NA_OBCYM, "Kamil pyta tę osobę", "Kamil pyta tę osobę"),
        (NA_OBCYM, "Faktury na kanale wysyła Ola", "Faktury na kanale wysyła Ola"),  # inne zdanie, nie poprawka
    ],
)
def test_reczna_poprawka_nie_gubi_kanalu_bez_nazwy(dawny, poprawka, zapis):
    ludzki(None, dawny)  # okno najpierw to pokazało, więc nazwę „#social” już znamy
    assert z_powrotem(dawny, poprawka) == zapis


def test_dwie_jednakowe_linie_z_roznymi_kanalami():
    dawny = f"Pisz na <#{OBCY}>\nPisz na <#C0NIEZNANY2>\nKoniec"
    assert z_powrotem(dawny, "Pisz na kanał\nPisz na kanał\nKoniec pracy") == dawny + " pracy"
    assert z_powrotem(dawny, "Pisz na kanał\nPisz na kanał o 8\nKoniec") == dawny.replace("2>", "2> o 8")


def test_do_slacka_wzmianka_zostaje_klikalna():
    assert do_slacka(TYTUL) == f"Wyślij na kanał <#{C}> dokładnie tę treść"
    assert do_slacka(f"<@{ANIA}> prosi o wpis: kanał {OBCY}") == f"<@{ANIA}> prosi o wpis: kanał <#{OBCY}>"
    assert do_slacka("Wyślij na <#C0123…") == "Wyślij na kanał…"


def test_umiejetnosc_na_ekranie_i_po_poprawce(api):
    g = pamiec.Gdzie()
    tresc = f"1. Zbierz faktury.\n2. Wyślij na <#{OBCY}> (slack_napisz) i na <#{C}>."
    pamiec.zapisz_procedure(g, "Raport", tresc, opis=f"Raport na <#{C}>", zakres="osoba")
    [u] = api.get("/ai/umiejetnosci").json()["umiejetnosci"]
    assert u["tresc"] == "1. Zbierz faktury.\n2. Wyślij na kanał i na #social." and u["opis"] == "Raport na #social"
    assert u["skrocona"] and api.get("/ai/pamiec").json()["procedury"][0]["tresc"] == u["tresc"]

    nowa = {
        "nazwa": "Raport",
        "zakres": "osoba",
        "opis": u["opis"],
        "tresc": u["tresc"].replace("Wyślij", "Potem wyślij"),
    }
    for sciezka in ("/ai/umiejetnosci", "/ai/pamiec/procedury"):
        assert api.post(sciezka, json=nowa).status_code == 200
        [p] = pamiec.procedury(g)  # Kamil dalej czyta kody i nazwę narzędzia
        assert p.tresc == tresc.replace("Wyślij", "Potem wyślij")
        assert p.opis == f"Raport na <#{C}>"
    h = api.get("/ai/pamiec/procedury/historia", params={"nazwa": "Raport"}).json()
    assert h and not any("<#" in (w["tresc"] or "") for w in h)


def test_wlasna_wersja_gotowej_umiejetnosci_zna_narzedzia(api):
    z_nazwami = [x for x in api.get("/ai/umiejetnosci/gotowe").json()["gotowe"] if x["nazwa"] == "Notatka ze spotkania"]
    assert z_nazwami and "rozmowa_cala" not in z_nazwami[0]["tresc"]
    x = z_nazwami[0]
    dane = {"nazwa": x["nazwa"], "opis": x["opis"], "tresc": x["tresc"] + "\nNa końcu podziękuj."}
    assert api.post("/ai/umiejetnosci", json=dane).status_code == 200
    [p] = pamiec.procedury(pamiec.Gdzie())
    assert "rozmowa_cala" in p.tresc and p.tresc.endswith("Na końcu podziękuj.")


def test_pobrany_plik_z_pamiecia_ma_nazwy_a_wczytany_niczego_nie_gubi(api):
    g = pamiec.Gdzie()
    zapis = f"Na kanale <#{OBCY}> Kamil pyta tę osobę, a na <#{C}> nie (slack_napisz)."
    f = pamiec.zapisz_fakt(g, zapis, "zespol")
    pamiec.zapisz_procedure(g, "Raport", f"Wyślij na <#{C}> (slack_napisz).", opis="Raport", zakres="zespol")
    pliki = pamiec_md.eksport([g], do_pobrania=True)
    calosc = "\n".join(pliki.values())
    assert "Na kanale Kamil pyta tę osobę, a na #social nie." in calosc and "Wyślij na #social." in calosc
    assert "<#" not in calosc and "slack_napisz" not in calosc
    assert zapis in "\n".join(pamiec_md.eksport([g]).values())  # kopia, z której odtwarzamy pamięć, jest dokładna

    w = pamiec_md.wczytaj(pliki, [g])
    assert (w.dodane, w.zmienione) == (0, 0) and pamiec.historia_faktu(g, f.id)["tekst"] == zapis
    pamiec_md.wczytaj({k: x.replace("Kamil pyta", "Kamil zawsze pyta") for k, x in pliki.items()}, [g])
    assert pamiec.historia_faktu(g, f.id)["tekst"] == zapis.replace("pyta", "zawsze pyta")
    assert pamiec.procedury(g)[0].tresc == f"Wyślij na <#{C}> (slack_napisz)."


def test_pamiec_pokazuje_nazwe_a_zapis_zostaje(api):
    g = pamiec.Gdzie()
    zapis = f"Na kanale <#{C}> Kamil pyta tę osobę o zgodę (slack_napisz)."
    f = pamiec.zapisz_fakt(g, zapis, "osoba")
    widac = "Na kanale #social Kamil pyta tę osobę o zgodę."
    assert [x["tekst"] for x in api.get("/ai/pamiec").json()["fakty"]] == [widac]

    assert api.post(f"/ai/pamiec/fakty/{f.id}", json={"tekst": widac}).status_code == 200
    assert pamiec.historia_faktu(g, f.id)["tekst"] == zapis and not pamiec.historia_faktu(g, f.id)["wersje"]

    api.post(f"/ai/pamiec/fakty/{f.id}", json={"tekst": widac.replace("pyta", "zawsze pyta")})
    assert pamiec.historia_faktu(g, f.id)["tekst"] == zapis.replace("pyta", "zawsze pyta")
    h = api.get(f"/ai/pamiec/fakty/{f.id}/historia").json()
    assert h["tekst"] == widac.replace("pyta", "zawsze pyta") and h["wersje"][0]["tekst"] == widac


def _zapisana(id_: str) -> dict:
    with sesja() as s:
        return json.loads(s.get(RozmowaAplikacji, id_).dane)


def test_stara_rozmowa_na_liscie_i_w_plikach_ma_nazwe_kanalu(api):
    """Z tytułu rozmowy okno robi nazwę na liście zleceń i podpis pliku w „Pliki”."""
    stara = {
        "id": "z1",
        "tytul": TYTUL,
        "status": "gotowe",
        "msgs": [
            {"id": 1, "kto": "ty", "tekst": f"wrzuć na <#{C}>"},
            {
                "id": 2,
                "kto": "kamil",
                "tekst": f"Wpis jest na <#{C}>. Kod: `slack_napisz(x)`",
                "pamiec": [{"id": 7, "tekst": f"wpisy na <#{C}>", "zakres": "osoba"}],
            },
        ],
    }
    wersja = api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": stara}]}).json()["wersje"]["z1"]
    (r,) = api.get("/ai/rozmowy").json()
    assert api.get("/ai/rozmowy/tresc", params={"id": "z1"}).json()["rozmowy"][0]["dane"] == r["dane"]
    dane = r["dane"]
    assert dane["tytul"] == "Wyślij na kanał #social dokładnie tę treść"
    assert dane["msgs"][0] == stara["msgs"][0]
    assert dane["msgs"][1]["tekst"] == "Wpis jest na #social. Kod: `slack_napisz(x)`"
    assert dane["msgs"][1]["pamiec"][0]["tekst"] == "wpisy na #social"
    assert _zapisana("z1") == stara

    dane["msgs"].append({"id": 3, "kto": "ty", "tekst": "Dzięki"})  # okno odsyła cały wątek z nową wiadomością
    z = api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": dane, "wersja": wersja}]}).json()
    assert z["zapisane"] == 1 and _zapisana("z1") == {**stara, "msgs": [*stara["msgs"], dane["msgs"][2]]}
    api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": {"tytul": "Ogłoszenie"}}]})
    assert _zapisana("z1")["tytul"] == "Ogłoszenie"


def test_zlecenia_w_toku_i_przerwane(api, monkeypatch):
    z = {"id": 1, "kanal": "slack", "zespol": "T1", "zlecajacy": "U1", "tekst": TYTUL}
    zespoly = []
    klient = slack_wpis.klient(None)
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: zespoly.append(zespol) or klient)

    class Kolejka:
        def lista(self):
            return [{**z, "stan": "czeka"}]

        def przerwane(self):
            return [z]

    monkeypatch.setattr("openkamil.kolejka.kolejka", Kolejka)
    for adres in ("/zlecenia", "/zlecenia/przerwane"):
        assert [x["tekst"] for x in api.get(adres).json()] == ["Wyślij na kanał #social dokładnie tę treść"]
    assert set(zespoly) == {"T1"}  # nazwy z tego Slacka, z którego przyszło zlecenie


def test_wynik_stalego_zadania(api):
    with sesja() as s:
        s.add(WiadomoscAplikacji(tytul=TYTUL, tekst=f"Gotowe, wpis jest na <#{C}>."))
    (w,) = api.get("/ai/rutyny/wiadomosci").json()
    assert (w["tytul"], w["tekst"]) == ("Wyślij na kanał #social dokładnie tę treść", "Gotowe, wpis jest na #social.")
    with sesja() as s:
        assert s.scalar(select(WiadomoscAplikacji.tytul)) == TYTUL
