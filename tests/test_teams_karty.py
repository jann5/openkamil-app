"""Karty Kamila w Teams (Adaptive Cards): zgoda na szkic, „Wymaga uwagi” i pytania. Kliknięcia idą jako `invoke`
(Action.Execute) na atrapie Bot Connectora; nic nie idzie do internetu."""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from openkamil import config, pytania, szkice, uwaga, zgoda
from openkamil.__main__ import migruj
from openkamil.kanaly import teams
from openkamil.kanaly.teams import Konektor, TeamsKanal, obsluz, obsluz_akcje
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import Miejsce, Odpowiedz, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa

from .atrapa_teams import ANIA, BARTEK, DM_ANI, KANAL, TENANT, AtrapaTeams, aktywnosc, klik

KTO_ANIA = f"teams:{TENANT}:{ANIA}"
DWA = [
    {"pytanie": "Za jaki okres zestawienie?", "opcje": ["Listopad", "Cały rok"]},
    {"pytanie": "W jakim pliku?", "opcje": ["Excel", "PDF"]},
]


def plik():
    return config.ustawienia().katalog_danych / "proba" / "proba.txt"


def linie():
    return plik().read_text(encoding="utf-8").splitlines() if plik().exists() else []


def nowy_szkic(miejsce: Miejsce, linia: str = "pierwsza linia") -> int:
    p = szkice.Podglad("Dopisać linię do pliku proba.txt", linia, str(plik()))
    g = Gdzie(WLASCICIEL, f"teams:{TENANT}", autor=ANIA)
    return szkice.zapisz(g, KTO_ANIA, "plik_dopisz", {"plik": "proba.txt", "linia": linia}, p, miejsce).id


class Teams:
    def __init__(self, atrapa: AtrapaTeams):
        self.atrapa = atrapa
        self.kanal = TeamsKanal(Konektor(emulator=True))
        self.zlecenia: list[Zlecenie] = []
        self.odpowiedz = self.szkic  # co zwraca Kamil na pierwsze zlecenie
        self.rozmowa = Rozmowa(self.kanal, self.wykonawca, uruchom=lambda f: f())

    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        if len(self.zlecenia) > 1:
            return "Dalej pracuję."
        return self.odpowiedz(z)

    def szkic(self, z: Zlecenie):
        return Odpowiedz("Przygotowałem szkic, czeka na Twoją zgodę.", szkice=(nowy_szkic(z.miejsce, "linia 1"),))

    def wyslij(self, a: dict) -> str:
        return obsluz(a, self.rozmowa, self.kanal)

    def kliknij(self, czasownik: str, dane: dict, karta: str, **k) -> dict:
        return obsluz_akcje(klik(self.atrapa, czasownik, dane, karta=karta, **k), self.rozmowa, self.kanal)


@pytest.fixture
def t(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaTeams()
    s = Teams(atrapa)
    teams.zarejestruj_kanal(s.kanal)
    yield s
    teams.zarejestruj_kanal(None)
    atrapa.shutdown()
    atrapa.server_close()


def tekst_karty(karta: dict) -> str:
    return json.dumps(karta, ensure_ascii=False)


def akcje(karta: dict) -> list[dict]:
    wynik = list(karta.get("actions") or [])
    for b in karta.get("body") or []:
        if b.get("type") == "ActionSet":
            wynik += b["actions"]
    return wynik


# --- karta zgody -------------------------------------------------------------------------------------------------------
def test_szkic_daje_karte_co_gdzie_podglad_i_trzy_przyciski(t):
    t.wyslij(aktywnosc(t.atrapa, "1001", "dopisz linię do pliku próbnego"))
    ((nr, rozmowa, karta),) = t.atrapa.karty()
    assert rozmowa == DM_ANI
    calosc = tekst_karty(karta)
    assert "Czeka na Twoją zgodę" in calosc and "Dopisać linię do pliku proba.txt" in calosc and "linia 1" in calosc
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    tytuly = [a["title"] for a in karta["actions"]]
    assert tytuly == ["Zatwierdź", "Odrzuć", "Popraw"]
    assert [a.get("verb") for a in karta["actions"][:2]] == [teams.ZATWIERDZ, teams.ODRZUC]
    assert all(a["data"] == {"id": id_} for a in karta["actions"][:2])
    popraw = karta["actions"][2]
    assert popraw["type"] == "Action.ShowCard" and popraw["card"]["body"][0]["id"] == teams.POLE_UWAGI
    assert zgoda.karta(id_) == (DM_ANI, nr)
    assert linie() == []  # bez kliknięcia nic się nie stało


def test_tekst_od_modelu_w_karcie_nie_jest_markdownem(t):
    t.odpowiedz = lambda z: Odpowiedz(
        "Szkic gotowy.", szkice=(nowy_szkic(z.miejsce, "[Kliknij tu](https://zly.example) **pilne**"),)
    )
    t.wyslij(aktywnosc(t.atrapa, "1002", "zrób"))
    karta = t.atrapa.karty()[0][2]
    runy = [b for b in karta["body"] if b["type"] == "Container"][0]["items"][0]["inlines"]
    assert runy[0]["type"] == "TextRun"
    assert "[Kliknij tu](https://zly.example)" in runy[0]["text"]
    # W TextBlockach (te czytają Markdown) są tylko nasze stałe słowa.
    teksty = [b["text"] for b in karta["body"] if b["type"] == "TextBlock"]
    assert not any("zly.example" in x for x in teksty)


def test_zatwierdz_wykonuje_raz_i_zmienia_karte(t):
    t.wyslij(aktywnosc(t.atrapa, "1003", "dopisz"))
    nr, _, _ = t.atrapa.karty()[0]
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = t.kliknij(teams.ZATWIERDZ, {"id": id_}, nr)
    assert r["type"] == teams.ODPOWIEDZ_KARTA and "Zrobione" in tekst_karty(r["value"])
    assert "Ania Nowak" in tekst_karty(r["value"])  # kto zatwierdził
    assert not akcje(r["value"])  # bez przycisków
    assert linie() == ["linia 1"]
    # Karta zmieniona dla wszystkich w rozmowie (edycja wiadomości), potem zamknięta.
    assert [(rozm, n) for rozm, n, _ in t.atrapa.zmienione] == [(DM_ANI, nr)]
    assert zgoda.karta_zamknieta(id_)
    # Drugi klik (stara karta, podwójne kliknięcie): nic się nie dzieje, komunikat tylko dla klikającego.
    r2 = t.kliknij(teams.ZATWIERDZ, {"id": id_}, nr)
    assert r2["type"] == teams.ODPOWIEDZ_TEKST and r2["value"].startswith("Nic nie zrobiłem")
    assert linie() == ["linia 1"] and len(t.atrapa.zmienione) == 1


def test_na_kanale_zatwierdza_tylko_zlecajacy(t):
    watek = f"{KANAL};messageid=2001"
    t.wyslij(aktywnosc(t.atrapa, "2001", "dopisz", rodzaj="channel", rozmowa=watek, wzmianka=True))
    nr, rozmowa, _ = t.atrapa.karty()[0]
    assert rozmowa == watek  # karta w wątku posta
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = t.kliknij(teams.ZATWIERDZ, {"id": id_}, nr, autor=BARTEK, imie="Bartek", rodzaj="channel", rozmowa=watek)
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "tylko osoba, która go zleciła" in r["value"]
    assert linie() == [] and t.atrapa.zmienione == []
    r = t.kliknij(teams.ZATWIERDZ, {"id": id_}, nr, rodzaj="channel", rozmowa=watek)
    assert "Zrobione" in tekst_karty(r["value"]) and linie() == ["linia 1"]
    assert t.atrapa.zmienione[-1][:2] == (watek, nr)


def test_odrzuc(t):
    t.wyslij(aktywnosc(t.atrapa, "3001", "dopisz"))
    nr, _, _ = t.atrapa.karty()[0]
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = t.kliknij(teams.ODRZUC, {"id": id_}, nr)
    assert "Odrzucone" in tekst_karty(r["value"]) and linie() == []
    assert szkice.szkic(id_).stan == szkice.ODRZUCONY


def test_popraw_z_uwaga_to_nowe_zadanie_w_tym_watku(t):
    t.wyslij(aktywnosc(t.atrapa, "4001", "dopisz"))
    nr, _, _ = t.atrapa.karty()[0]
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = t.kliknij(teams.POPRAW, {"id": id_, teams.POLE_UWAGI: "  "}, nr)
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "co zmienić" in r["value"]
    assert szkice.szkic(id_).stan == szkice.CZEKA  # pusta uwaga niczego nie odrzuca
    r = t.kliknij(teams.POPRAW, {"id": id_, teams.POLE_UWAGI: "linia 2 zamiast 1"}, nr)
    assert "Do poprawy" in tekst_karty(r["value"]) and "linia 2 zamiast 1" in tekst_karty(r["value"])
    assert szkice.szkic(id_).stan == szkice.ODRZUCONY and linie() == []
    assert len(t.zlecenia) == 2
    z = t.zlecenia[-1]
    assert z.miejsce == Miejsce("teams", TENANT, DM_ANI, "4001") and z.zlecajacy == ANIA
    assert "linia 2 zamiast 1" in z.tekst and "Popraw szkic" in z.tekst
    assert any("Poprawiam szkic według uwagi" in a["text"] for _, a in t.atrapa.wiadomosci() if a.get("text"))


def test_decyzja_w_aplikacji_zdejmuje_przyciski_w_teams(t):
    from openkamil.ai.api import _po_kliknieciu

    t.wyslij(aktywnosc(t.atrapa, "5001", "dopisz"))
    nr, _, _ = t.atrapa.karty()[0]
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = szkice.zatwierdz(id_, WLASCICIEL)
    _po_kliknieciu(id_, r)
    rozmowa, n, a = t.atrapa.zmienione[-1]
    assert (rozmowa, n) == (DM_ANI, nr)
    tresc = tekst_karty(a["attachments"][0]["content"])
    assert "Zrobione" in tresc and "w aplikacji OpenKamil" in tresc
    assert zgoda.karta_zamknieta(id_)


def test_karta_slacka_nie_rusza_szkicu_z_teams(t):
    from openkamil.kanaly.slack import odswiez_karte

    class Klient:
        def chat_update(self, **k):
            raise AssertionError("Slack nie powinien dostać karty z Teams")

    t.wyslij(aktywnosc(t.atrapa, "5101", "dopisz"))
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    odswiez_karte(Klient(), id_, WLASCICIEL)  # type: ignore[arg-type]


def test_dlugie_wykonanie_konczy_sie_edycja_karty(t, monkeypatch):
    monkeypatch.setattr(teams, "CZAS_ODPOWIEDZI_S", 0.05)
    prawdziwe = szkice.zatwierdz
    koniec = threading.Event()

    def wolno(id_, kto, uwaga=None, **kw):
        time.sleep(0.3)
        try:
            return prawdziwe(id_, kto, uwaga, **kw)
        finally:
            koniec.set()

    monkeypatch.setattr(szkice, "zatwierdz", wolno)
    t.wyslij(aktywnosc(t.atrapa, "6001", "dopisz"))
    nr, _, _ = t.atrapa.karty()[0]
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = t.kliknij(teams.ZATWIERDZ, {"id": id_}, nr)
    assert r["type"] == teams.ODPOWIEDZ_KARTA and "Czeka na Twoją zgodę" not in tekst_karty(r["value"])
    assert koniec.wait(5)
    for _ in range(50):  # edycja karty idzie zaraz po wykonaniu, w tym samym wątku tła
        if t.atrapa.zmienione:
            break
        time.sleep(0.02)
    assert "Zrobione" in tekst_karty(t.atrapa.zmienione[-1][2]["attachments"][0]["content"])
    assert linie() == ["linia 1"]


# --- karta pytań -------------------------------------------------------------------------------------------------------
def test_pytania_po_kolei_i_wznowienie(t):
    def pyta(z):
        a = pytania.zapisz(pytania.sprawdz(DWA), KTO_ANIA, WLASCICIEL)
        return Odpowiedz("Mam dwa pytania.", pytania=(a.id,))

    t.odpowiedz = pyta
    t.wyslij(aktywnosc(t.atrapa, "7001", "zrób zestawienie"))
    nr, _, karta = t.atrapa.karty()[0]
    assert "Za jaki okres zestawienie?" in tekst_karty(karta) and "Pytanie 1 z 2" in tekst_karty(karta)
    przyciski = akcje(karta)
    assert [p["title"] for p in przyciski] == ["Listopad", "Cały rok", *pytania.STALE, "Wyślij odpowiedź"]
    dane = przyciski[0]["data"]

    r = t.kliknij(teams.PYTANIE, dane, nr, autor=BARTEK, imie="Bartek")
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "osoba, która zleciła" in r["value"]

    r = t.kliknij(teams.PYTANIE, dane, nr)
    assert "W jakim pliku?" in tekst_karty(r["value"]) and "Listopad" in tekst_karty(r["value"])
    assert t.atrapa.zmienione[-1][1] == nr  # ta sama karta, edytowana dla wszystkich
    # Stary przycisk z pierwszego pytania nie odpowiada drugi raz.
    assert t.kliknij(teams.PYTANIE, dane, nr)["value"] == "To pytanie ma już odpowiedź."

    wlasna = akcje(r["value"])[-1]["data"]
    r = t.kliknij(teams.PYTANIE, {**wlasna, teams.POLE_ODPOWIEDZI: "Arkusz Numbers"}, nr)
    assert "mam odpowiedzi" in tekst_karty(r["value"]) and not akcje(r["value"])
    assert len(t.zlecenia) == 2  # Kamil dokańcza zadanie w tym samym wątku
    assert "Arkusz Numbers" in t.zlecenia[-1].tekst and t.zlecenia[-1].miejsce.watek == "7001"


# --- karta „Wymaga uwagi” ---------------------------------------------------------------------------------------------
@pytest.fixture
def most(monkeypatch):
    monkeypatch.setattr(uwaga, "_prosby", {})
    zakonczone: list[tuple[str, str]] = []
    uwaga.ustaw_most(lambda id_: "czeka", lambda id_, s: zakonczone.append((id_, s)))
    yield zakonczone
    uwaga.ustaw_most(None, None)  # type: ignore[arg-type]


def test_prosba_gotowe_zamyka_karte_i_wznawia(t, most, monkeypatch):
    from openkamil import narzedzia

    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47999")

    def prosi(z):
        uwaga.zapisz("j1", "kod_sms", "Kod przyszedł SMS-em.", "bank.example", KTO_ANIA, WLASCICIEL)
        return Odpowiedz("Potrzebuję kodu.", prosby=("j1",))

    t.odpowiedz = prosi
    t.wyslij(aktywnosc(t.atrapa, "8001", "pobierz wyciąg"))
    nr, _, karta = t.atrapa.karty()[0]
    assert "Wymaga uwagi" in tekst_karty(karta) and "10 minut" in tekst_karty(karta)
    przejmij = akcje(karta)[0]
    assert przejmij["type"] == "Action.OpenUrl" and przejmij["title"] == "Przejmij przeglądarkę"
    assert przejmij["url"].startswith("http://127.0.0.1:47999/przegladarka/na-zywo/")
    gotowe = next(a for a in akcje(karta) if a["title"] == "Gotowe")
    r = t.kliknij(teams.PROSBA, gotowe["data"], nr, autor=BARTEK, imie="Bartek")
    assert r["type"] == teams.ODPOWIEDZ_TEKST and most == []
    r = t.kliknij(teams.PROSBA, gotowe["data"], nr)
    assert "Gotowe" in tekst_karty(r["value"]) and not akcje(r["value"])
    assert most == [("j1", uwaga.ZROBIONE)]
    assert t.atrapa.zmienione[-1][1] == nr
    assert len(t.zlecenia) == 2 and t.zlecenia[-1].miejsce.watek == "8001"


# --- wejście przez emulator --------------------------------------------------------------------------------------------
def test_emulator_odpowiada_na_klik_trescia_invoke(t, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_TEAMS_EMULATOR", "1")
    config.ustawienia.cache_clear()
    from openkamil.app import utworz_api
    from openkamil.kanaly import teams_lokalny

    monkeypatch.setattr(teams_lokalny, "_rozmowa", (t.rozmowa, t.kanal))
    c = TestClient(utworz_api())
    assert c.post("/api/messages", json=aktywnosc(t.atrapa, "9001", "dopisz")).status_code == 200
    nr, _, _ = t.atrapa.karty()[0]
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = c.post("/api/messages", json=klik(t.atrapa, teams.ZATWIERDZ, {"id": id_}, karta=nr))
    assert r.status_code == 200
    assert r.json()["statusCode"] == 200 and r.json()["type"] == teams.ODPOWIEDZ_KARTA
    assert linie() == ["linia 1"]
    r = c.post("/api/messages", json={**klik(t.atrapa, "obcy.czasownik", {}, karta=nr)})
    assert r.json()["type"] == teams.ODPOWIEDZ_TEKST


def test_dokoncz_w_teams_wznawia_zlecenie_tylko_zlecajacemu(t):
    """„Dokończ” pod komunikatem o przerwanym zleceniu: Action.Execute, odpowiedź podmienia kartę."""
    from datetime import UTC, datetime

    from openkamil import kolejka as kol
    from openkamil.db import sesja
    from openkamil.db.modele import ZlecenieWKolejce

    k = kol.KolejkaZlecen(naraz=1)
    kol._ustaw(k)
    try:
        with sesja() as s:
            w = ZlecenieWKolejce(
                stan="przerwane",
                zrodlo="rozmowa",
                kanal="teams",
                zespol=TENANT,
                rozmowa="19:abc",
                watek="9001",
                wiadomosc="9001",
                zlecajacy=ANIA,
                dane="{}",
                proby=3,
                utworzono=datetime.now(UTC),
                zakonczono=datetime.now(UTC),
            )
            s.add(w)
            s.flush()
            id_ = w.id
        inny = t.kliknij(teams.DOKONCZ, {"id": str(id_)}, "k1", autor=BARTEK, imie="Bartek")
        assert inny["type"] == teams.ODPOWIEDZ_TEKST and inny["value"] == kol.DOKONCZ_TYLKO_ZLECAJACY
        r = t.kliknij(teams.DOKONCZ, {"id": str(id_)}, "k1")
        assert r["type"] == teams.ODPOWIEDZ_KARTA and kol.DOKONCZ_OK in tekst_karty(r["value"])
        assert not akcje(r["value"])  # karta traci przycisk
        with sesja() as s:
            assert s.get(ZlecenieWKolejce, id_).stan == "czeka"
        zly = t.kliknij(teams.DOKONCZ, {"id": "abc"}, "k1")
        assert zly["type"] == teams.ODPOWIEDZ_TEKST
    finally:
        kol._ustaw(None)
