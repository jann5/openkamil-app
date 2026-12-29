"""Pole tajne na klucz do usługi: klucz idzie do podłączonych aplikacji, a Kamil dowiaduje się tylko, czy jest zapisany."""

from __future__ import annotations

import json

import pytest

from openkamil import formularz, karty_po_restarcie, pytania, tajne_pole
from openkamil.aplikacje import rdzen
from openkamil.kanaly import karty_tekstowe, slack_formularz, teams_formularz

from .test_aplikacje import klient_api
from .test_aplikacje_api import KLUCZ, api, dodaj  # noqa: F401
from .test_formularz import KTO_ANIA, _formularz_zadaj, czysta_pamiec, nowy  # noqa: F401
from .test_formularz_okna import okno, zlec  # noqa: F401
from .test_kolejka_trwala import kolejka  # noqa: F401
from .test_pytania import WATEK, praca  # noqa: F401


@pytest.fixture
def pole(api):  # noqa: F811
    """Usługa przygotowana przez Kamila, bez klucza."""
    w, _ = dodaj(api, klucz=None, bez_klucza=True)
    return {"etykieta": "Klucz API", "rodzaj": "tajne", "aplikacja": w["id"]}


def test_cel_pochodzi_z_zapisanej_uslugi_a_nie_od_modelu(pole):
    (p,) = formularz.sprawdz_pola([{**pole, "propozycja": "sk-123", "na_zewnatrz": False}])
    assert (p.propozycja, p.na_zewnatrz, tajne_pole.aplikacja(p.cel)) == ("", True, pole["aplikacja"])
    assert tajne_pole.pokaz(p.cel) == "CRM · 127.0.0.1"
    for zle, powod in (
        ({"aplikacja": "nie_ma"}, "nie czeka na klucz"),
        ({"strona": "crm.pl"}, "podaj jedno"),
        ({"etykieta": "PIN"}, "bezpiecznie"),
        ({"etykieta": "Numer karty"}, "bezpiecznie"),
        ({"rodzaj": "tekst"}, "bezpiecznie"),
    ):
        with pytest.raises(pytania.BladPytan, match=powod):
            formularz.sprawdz_pola([{**pole, **zle}])


def test_kamil_dostaje_tylko_zapisany_a_po_odrzuceniu_moze_prosic_o_nowy(pole):
    a, ruszyl = nowy([pole])
    r = formularz.wyslij(a.id, {}, KTO_ANIA)
    assert not r.ok and r.tekst.startswith("Tego klucza jeszcze nie ma")
    assert not formularz.wyslij(a.id, {0: KLUCZ}, KTO_ANIA).ok and a.stan == pytania.CZEKA
    rdzen.wpisz_klucz(pole["aplikacja"], KLUCZ)
    assert formularz.wyslij(a.id, {}, KTO_ANIA).ok and a.odpowiedzi == [pytania.KLUCZ_ZAPISANY]
    assert "usługa już działa" in ruszyl[0] and KLUCZ not in ruszyl[0] and "przegladarka_zaloguj" not in ruszyl[0]
    b, _ = nowy([pole])  # usługa odrzuciła klucz: stary zapis nie liczy się jako odpowiedź
    assert not formularz.wyslij(b.id, {}, KTO_ANIA).ok
    assert formularz.zdecyduj_sam(b.id, KTO_ANIA).ok and b.odpowiedzi == [pytania.BEZ_KLUCZA]


def test_o_klucz_prosi_tylko_wlasciciela(pole, praca, monkeypatch):  # noqa: F811
    p, _ = praca
    dane = {"tytul": "Dostęp do CRM", "pola": [pole]}
    monkeypatch.setattr("openkamil.ekran.narzedzia_ekranu.wlasciciela", lambda _: False)
    tekst, blad = _formularz_zadaj(p, dane)
    assert blad and "wpisuje właściciel" in tekst and p.pytania == []
    monkeypatch.setattr("openkamil.ekran.narzedzia_ekranu.wlasciciela", lambda _: True)
    monkeypatch.setattr(rdzen, "cudza", lambda _: True)
    assert _formularz_zadaj(p, dane)[1]
    monkeypatch.setattr(rdzen, "cudza", lambda _: False)
    assert not _formularz_zadaj(p, dane)[1] and len(p.pytania) == 1


@pytest.mark.parametrize("en", [False, True])
def test_w_komunikatorze_nie_ma_gdzie_wpisac_klucza(pole, en):
    a, _ = nowy([pole, {"etykieta": "Miesiąc"}], en=en)
    b = slack_formularz.okno(a, "D1", WATEK)["blocks"][1:]
    assert [x["type"] for x in b] == ["section", "input"]
    zdanie = "Don’t type the key here" if en else "Klucza tu nie wpisuj"
    assert "CRM · 127.0.0.1" in b[0]["text"]["text"] and zdanie in b[0]["text"]["text"]
    teams = json.dumps(teams_formularz.karta(a), ensure_ascii=False)
    assert zdanie in teams and teams.count("Input.") == 1
    assert zdanie in karty_tekstowe.karta_pytan(a, "x").tekst


def test_okno_zapisuje_klucz_prosto_do_uslugi_takze_po_restarcie(okno, pole, monkeypatch):  # noqa: F811
    c, kamil, _ = okno
    monkeypatch.setattr("openkamil.ekran.narzedzia_ekranu.wlasciciela", lambda _: True)
    kamil.pola = [pole]
    (id_,) = zlec(c, "k-1", "pobierz klientów z CRM")["formularze"]
    pytania._ankiety.clear()  # noqa: SLF001 - ponowne uruchomienie
    karty_po_restarcie._przywroc_okno()  # noqa: SLF001
    (p,) = c.get(f"/ai/formularze/{id_}").json()["pola"]
    assert (p["cel"], p["aplikacja"], p["zapisane"]) == ("CRM · 127.0.0.1", pole["aplikacja"], False)
    zapisz = klient_api().put
    adres = f"/ai/aplikacje/{p['aplikacja']}/klucz"
    r = zapisz(adres, json={"klucz": "zly-klucz"})
    assert r.status_code >= 400 and "Nie zapisałem klucza" in r.text
    assert not c.post(f"/ai/formularze/{id_}", json={"wartosci": {}}).json()["ok"]
    assert zapisz(adres, json={"klucz": KLUCZ}).status_code == 200
    r = c.post(f"/ai/formularze/{id_}", json={"wartosci": {}})
    assert r.json()["ok"] and r.json()["formularz"]["pola"][0]["zapisane"] and KLUCZ not in r.text
