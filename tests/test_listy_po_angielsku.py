"""Karty z listą („Twoje stałe zadania”, „Aplikacje Kamila”) mówią językiem osoby, która o nie poprosiła, także po
kliknięciu. Przyciski niosą te same dane i mają ten sam skutek; nazwy od ludzi zostają dosłowne."""

import json
import re

import pytest

from openkamil import jezyk_okna as jo
from openkamil import rutyny
from openkamil.aplikacje import narzedzia_aplikacji, rdzen, slack_aplikacji
from openkamil.kanaly import teams
from openkamil.rozmowa import Miejsce
from openkamil.rutyny import narzedzia_rutyn, slack_rutyn
from openkamil.teksty_en import KARTY, KAWALKI, ZDANIA

from .atrapa_teams import BARTEK, DM_ANI, TENANT, aktywnosc
from .test_aplikacje import atrapa, czysto, dodaj_publiczny  # noqa: F401
from .test_karty_kanalow import ania_wlasciciel  # noqa: F401
from .test_rutyny import swiat, zaloz  # noqa: F401
from .test_rutyny_aplikacja import Slack
from .test_rutyny_slowami import ANIA
from .test_teams_karty import KTO_ANIA, t  # noqa: F401
from .test_teams_rownosc import zaloz as zaloz_w_teams

NAZWA = "Wstrzymane: nie działa „Usuń”"  # nazwa od człowieka, która brzmi jak program
POLSKIE = re.compile(r"[ąćęłńóśźż]|\b(stałe|Usuń|nie masz|Zostaw|codziennie|prywatnie|wstrzymane)\b", re.IGNORECASE)


def _tekst(co) -> str:
    return json.dumps(co, ensure_ascii=False)


def _sprawdz(co, en: bool, nazwa: str = NAZWA) -> str:
    calosc = _tekst(co)
    if en:
        bez_nazw = calosc.replace(nazwa, "").replace("\\n", " ")
        assert not POLSKIE.search(re.sub(r'"(action_id|block_id|akcja|verb)": "[^"]*"', "", bez_nazw)), calosc
    else:
        assert not re.search(r"\b(Pause|Resume|Delete|Keep|Check|Disconnect|paused|every day|apps)\b", calosc), calosc
    return calosc


def _przyciski(bloki: list[dict]) -> dict[str, dict]:
    return {e["action_id"]: e for b in bloki if b["type"] == "actions" for e in b["elements"]}


def _dane(bloki: list[dict]) -> list[tuple]:
    return [(b.get("block_id"), a, e["value"]) for b in bloki for a, e in _przyciski([b]).items()]


def _klik(wpis: dict, akcja: str, osoba: str, zespol: str) -> dict:
    """Kliknięcie tak, jak odsyła je Slack: razem z tekstem klikniętej wiadomości."""
    return {
        "user": {"id": osoba, "team_id": zespol},
        "team": {"id": zespol},
        "container": {"channel_id": "D1", "message_ts": "900.1", "thread_ts": "1.1"},
        "message": {"text": wpis["text"]},
        "actions": [{"action_id": akcja, "value": _przyciski(wpis["blocks"])[akcja]["value"]}],
    }


@pytest.mark.parametrize("en", [False, True], ids=["pl", "en"])
def test_stale_zadania_w_slacku_ten_sam_skutek_i_jezyk_po_kliknieciu(swiat, en):  # noqa: F811
    id_, c = zaloz(nazwa=NAZWA), Slack()
    slack_rutyn.karta(c, "D1", "1.1", rutyny.lista(ANIA), en)
    wpis = c.wpisy[-1]
    assert NAZWA in _sprawdz(wpis, en)
    assert _dane(wpis["blocks"]) == _dane(slack_rutyn.bloki_listy(rutyny.lista(ANIA)))

    assert not slack_rutyn.klik(_klik(wpis, slack_rutyn.AKCJA_USUN, "U_BOB", "T1"), c, slack_rutyn.AKCJA_USUN)
    assert rutyny.jedna(id_)["aktywna"] and not c.zmiany
    _sprawdz(c.tylko_dla[-1]["text"].replace("pokaż moje stałe zadania", ""), en)
    assert ("isn’t your" in c.tylko_dla[-1]["text"]) is en

    for akcja, aktywna in ((slack_rutyn.AKCJA_WSTRZYMAJ, False), (slack_rutyn.AKCJA_WZNOW, True)):
        assert slack_rutyn.klik(_klik(wpis, akcja, "U_ANIA", "T1"), c, akcja)
        assert rutyny.jedna(id_)["aktywna"] is aktywna
        wpis = c.zmiany[-1]
        assert f"{'“' if en else '„'}{NAZWA}”" in _sprawdz(wpis, en)
    assert slack_rutyn.klik(_klik(wpis, slack_rutyn.AKCJA_USUN, "U_ANIA", "T1"), c, slack_rutyn.AKCJA_USUN)
    assert rutyny.jedna(id_) is None
    _sprawdz(c.zmiany[-1], en)


def _akcje(el) -> list[dict]:
    if isinstance(el, list):
        return [a for x in el for a in _akcje(x)]
    if not isinstance(el, dict):
        return []
    return ([el] if el.get("type") == "Action.Execute" else []) + [a for x in el.values() for a in _akcje(x)]


def _teams_przycisk(karta: dict, akcja: str) -> dict:
    return next(a for a in _akcje(karta) if a["data"]["akcja"] == akcja)


@pytest.mark.parametrize("en", [False, True], ids=["pl", "en"])
def test_stale_zadania_w_teams_ten_sam_skutek_i_jezyk_po_kliknieciu(t, en):  # noqa: F811
    id_ = zaloz_w_teams(nazwa=NAZWA)
    t.wyslij(aktywnosc(t.atrapa, "1", "pokaż moje stałe zadania"))
    nr = t.kanal.karta_rutyn(Miejsce("teams", TENANT, DM_ANI, "1"), rutyny.lista(KTO_ANIA), en)
    karta = t.atrapa.karty()[-1][2]
    assert NAZWA in _sprawdz(karta, en)
    dane = [{k: v for k, v in a["data"].items() if k != "en"} for a in _akcje(karta)]
    assert dane == [{"id": id_, "akcja": "wstrzymaj"}, {"id": id_, "akcja": "usun"}]
    assert all(("en" in a["data"]) is en for a in _akcje(karta))

    def kliknij(akcja, **k):
        a = _teams_przycisk(karta, akcja)
        return t.kliknij(a["verb"], a["data"], nr, **k)

    obce = kliknij("usun", autor=BARTEK, imie="Bartek")
    assert obce["type"] == teams.ODPOWIEDZ_TEKST and rutyny.jedna(id_)["aktywna"]
    assert ("isn’t your" in obce["value"]) is en

    for akcja, aktywna in (("wstrzymaj", False), ("wznow", True)):
        karta = kliknij(akcja)["value"]
        assert rutyny.jedna(id_)["aktywna"] is aktywna
        assert NAZWA in _sprawdz(karta, en)
    _sprawdz(kliknij("usun")["value"], en)
    assert rutyny.jedna(id_) is None


@pytest.mark.parametrize("en", [False, True], ids=["pl", "en"])
def test_aplikacje_w_slacku_ten_sam_skutek_i_jezyk_po_kliknieciu(atrapa, en):  # noqa: F811
    w, c = dodaj_publiczny(atrapa), Slack()
    slack_aplikacji.karta(c, "D1", "1.1", [w], en)
    wpis = c.wpisy[-1]
    assert "Dokumenty" in _sprawdz(wpis, en)
    assert _dane(wpis["blocks"]) == _dane(slack_aplikacji.bloki_listy([w]))
    testuj, odlacz = slack_aplikacji.AKCJA_TESTUJ, slack_aplikacji.AKCJA_ODLACZ

    assert not slack_aplikacji.klik(_klik(wpis, odlacz, "U2", "T"), c, odlacz)
    assert rdzen.rekord(w["id"]) is not None and ("isn’t your" in c.tylko_dla[-1]["text"]) is en

    assert slack_aplikacji.klik(_klik(wpis, testuj, "U", "T"), c, testuj)
    wpis = {**wpis, "text": c.zmiany[-1]["text"]}
    assert ("Dokumenty: the connection works." in _sprawdz(c.zmiany[-1], en)) is en
    assert slack_aplikacji.klik(_klik(wpis, odlacz, "U", "T"), c, odlacz)
    assert rdzen.rekord(w["id"]) is None
    assert ("I disconnected Dokumenty." in _sprawdz(c.zmiany[-1], en)) is en


@pytest.mark.parametrize("wolno", [False, True], ids=["od razu", "po czasie"])
@pytest.mark.parametrize("en", [False, True], ids=["pl", "en"])
def test_aplikacje_w_teams_ten_sam_skutek_i_jezyk(t, atrapa, ania_wlasciciel, monkeypatch, en, wolno):  # noqa: F811
    import threading

    w = dodaj_publiczny(atrapa)
    t.wyslij(aktywnosc(t.atrapa, "3101", "pokaż aplikacje"))
    nr = t.kanal.karta_aplikacji(Miejsce("teams", TENANT, DM_ANI, "3101"), [w], en)
    karta = t.atrapa.karty()[-1][2]
    _sprawdz(karta, en)
    test, odlacz = _teams_przycisk(karta, "testuj"), _teams_przycisk(karta, "odlacz")
    obce = t.kliknij(odlacz["verb"], odlacz["data"], nr, autor=BARTEK, imie="Bartek")
    assert rdzen.rekord(w["id"]) is not None and ("isn’t your" in obce["value"]) is en
    if wolno:
        dalej, gotowe, prawdziwy, zmien = threading.Event(), threading.Event(), rdzen.testuj, t.kanal.zmien_karte
        monkeypatch.setattr(teams, "CZAS_ODPOWIEDZI_S", 0.05)
        monkeypatch.setattr(rdzen, "testuj", lambda id_: (dalej.wait(5), prawdziwy(id_))[1])
        monkeypatch.setattr(t.kanal, "zmien_karte", lambda *a: (zmien(*a), gotowe.set()))
        r = t.kliknij(test["verb"], test["data"], nr)
        assert r["value"].startswith("I’m checking" if en else "Sprawdzam")
        dalej.set()
        assert gotowe.wait(5)
        wynik = t.atrapa.zmienione[-1][2]
    else:
        wynik = t.kliknij(test["verb"], test["data"], nr)["value"]
    assert ("Dokumenty: the connection works." in _sprawdz(wynik, en)) is en
    r = t.kliknij(odlacz["verb"], odlacz["data"], nr)
    if not wolno:
        assert ("I disconnected Dokumenty." in _sprawdz(r["value"], en)) is en
        assert rdzen.rekord(w["id"]) is None


@pytest.mark.parametrize("modul, metoda", [(narzedzia_rutyn, "karta_rutyn"), (narzedzia_aplikacji, "karta_aplikacji")])
@pytest.mark.parametrize("en", [False, True])
def test_lista_dostaje_jezyk_osoby_ktora_prosi(monkeypatch, modul, metoda, en):
    from types import SimpleNamespace

    dane = []
    kanal = SimpleNamespace(**{metoda: lambda m, lista, en=False: dane.append(en) or "1.1"})
    monkeypatch.setattr(narzedzia_rutyn, "_kanal", lambda nazwa: kanal)
    assert modul._karta(SimpleNamespace(miejsce=Miejsce("slack", "T", "D", "1.1"), en=en), [])
    assert dane == [en]


@pytest.mark.parametrize(
    ("pl", "en"),
    [
        ("pon 22.12 o 9:05", "Mon, 22 Dec at 9:05"),
        ("niedz 03.01 o 18:00", "Sun, 3 Jan at 18:00"),
        ("codziennie o 9:00, przerwa (wraca 07.01)", "every day at 9:00, on a break (back 7 Jan)"),
        ("co godzinę, przerwa od 24.12 (wraca 27.12)", "every hour, on a break from 24 Dec (back 27 Dec)"),
        (
            "gdy przyjdzie nowy mail od ola@firma.pl, najpóźniej we wt. 22.12 o 10:00",
            "when a new email arrives from ola@firma.pl, on Tue, 22 Dec at 10:00 at the latest",
        ),
        ("gdy ktoś odpisze w wątku, najpóźniej w pt. 25.12 o 8:00", None),
    ],
)
def test_pora_na_liscie_po_angielsku(pl, en):
    wynik = jo.po_angielsku(pl, karta=True)
    assert wynik == (en or "when someone replies in the thread, on Fri, 25 Dec at 8:00 at the latest")
    assert jo.po_angielsku(f"Raport: {pl}") == f"Raport: {pl}"  # w środku słów człowieka nic się nie zmienia


def test_kazde_zdanie_po_zmianie_na_liscie_jest_przetlumaczone():
    from openkamil.rutyny import teams_rutyn

    lista = {jo._klucz(z.replace("{=}", "{}")) for z in {**ZDANIA, **KAWALKI, **KARTY}}
    for zmiany in (slack_rutyn._ZMIANY, teams_rutyn._ZMIANY):
        assert all(jo._klucz(zdanie) in lista for _, zdanie in zmiany.values())
    assert all(jo._klucz(x) in lista for x in (slack_rutyn.TYTUL, slack_aplikacji.TYTUL))
