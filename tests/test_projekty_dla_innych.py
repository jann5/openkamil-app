"""Kto otworzy to, co Kamil zbudował: wynik dla Kamila, przycisk na kanale i podpowiedzi pod odpowiedzią."""

import json

import pytest

from openkamil import co_dalej, komputer, krok_a_wynik, zgody
from openkamil.kanaly import karty_tekstowe, teams
from openkamil.kanaly import slack as kanal_slack
from openkamil.projekty import dla_innych, pokaz, rejestr
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa.model import AKCJA_PROJEKT, Miejsce, Odpowiedz

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_nastepny_krok import biuro, bloki, gotowe  # noqa: F401  (fixture)
from .test_projekty_narzedzia import dobrze, praca, srodowisko, strona  # noqa: F401  (fixture)
from .test_rozmowa import slack  # noqa: F401  (fixture)
from .test_zlecenia_limit import kolejka  # noqa: F401  (fixture)

KANAL = Miejsce("slack", ZESPOL, "C1", "1.1")


@pytest.fixture
def gotowa(srodowisko, monkeypatch):  # noqa: F811
    """Pokazana strona, właściciel = Ania, otwarte adresy zamiast prawdziwej przeglądarki."""
    otwarte: list[str] = []
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto.endswith(f":{ANIA}"))
    monkeypatch.setattr(dla_innych, "_otworz", lambda a: otwarte.append(a) or True)
    p = praca(prywatna=False, watek=KANAL)
    strona(p, tytul="Zapisy na turniej")
    p.wynik = dobrze(p, "projekt_pokaz", nazwa="kawa")
    (p.projekt,) = rejestr.wszystkie()
    p.otwarte = otwarte
    return p


# --- co wie Kamil -----------------------------------------------------------------------------------------------------
def test_kamil_wie_kto_otworzy_zanim_skonczy_budowac(srodowisko, monkeypatch):  # noqa: F811
    p = praca(prywatna=False, watek=KANAL)
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    strona(p)
    t = dobrze(p, "projekt_uruchom", nazwa="kawa")
    assert "Kto to otworzy: tylko ta osoba" in t and "lista_zaloz" in t and "Publicznego linku teraz nie ma" in t
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    assert "Kto to otworzy" not in dobrze(p, "projekt_uruchom", nazwa="kawa")  # raz wystarczy, nie przy każdej zmianie
    assert "dostanie sam obraz" in dla_innych.kto_otworzy(praca("slack:T1:UBARTEK"))
    monkeypatch.setattr(komputer, "siec_lokalna", lambda: False)
    assert "nikt z ludzi" in dla_innych.kto_otworzy(p)


def test_wynik_pokazania_mowi_kto_otworzy_i_co_dziala_u_wszystkich(gotowa, monkeypatch):
    t = gotowa.wynik
    assert "Otworzy to tylko on" in t and "wyjaśnienie, że to nie u nich" in t and "lista_zaloz" in t
    assert "link_wystaw" not in t
    monkeypatch.setattr(dla_innych, "link_publiczny", lambda: True)
    t = dobrze(gotowa, "projekt_pokaz", nazwa="kawa")
    assert "link_wystaw" in t and "nie obiecuj" not in t


# --- przycisk ---------------------------------------------------------------------------------------------------------
def test_przycisk_na_kanale_jest_akcja_a_w_rozmowie_prywatnej_linkiem(gotowa):
    id_ = gotowa.projekt.id
    kanal, prywatnie = pokaz.przycisk([id_], prywatna=False), pokaz.przycisk([id_])
    assert (kanal.akcja, kanal.wartosc, prywatnie.akcja) == (AKCJA_PROJEKT, id_, "")
    assert pokaz.z_linkami("Gotowe.", [id_], pomin=kanal) == "Gotowe."


def test_slack_wlascicielowi_otwiera_a_innym_wyjasnia(gotowa, biuro):  # noqa: F811
    biuro.model = '{"dalej": []}'
    biuro.wynik = Odpowiedz("Gotowe.", pokaz.przycisk([gotowa.projekt.id], prywatna=False))
    biuro.pisz("1.1", "zrób stronę z zapisami")
    gotowe()
    wiad = next(a for _, a in reversed(biuro.klient.wywolania) if "kamil_projekt" in json.dumps(bloki(a)))
    (guzik,) = [e for b in bloki(wiad) if b["type"] == "actions" for e in b["elements"]]
    assert guzik["action_id"] == kanal_slack.AKCJA_PROJEKT and "url" not in guzik
    biuro.klik(wiad, guzik, kto=BARTEK)
    t = biuro.dla_osoby()[-1]
    assert "u Ciebie się nie otworzy" in t and "wspólną listę" in t and "http" not in t and gotowa.otwarte == []
    biuro.klik(wiad, guzik)
    assert gotowa.otwarte == [pokaz.adres(gotowa.projekt)]
    assert "jest otwarte w przeglądarce" in biuro.dla_osoby()[-1]


def test_teams_telegram_i_discord(gotowa):
    id_ = gotowa.projekt.id
    p = pokaz.przycisk([id_], prywatna=False)
    (a,) = teams.karta_z_przyciskiem(p)["content"]["actions"]
    assert a["type"] == "Action.Execute" and a["verb"] == teams.PROJEKT and a["data"]["id"] == id_
    zdarzenie = {
        "name": "adaptiveCard/action",
        "value": {"action": {"verb": a["verb"], "data": a["data"]}},
        "from": {"id": BARTEK},
        "conversation": {"id": "19:abc@thread.tacv2;messageid=1", "tenantId": "T1"},
        "channelData": {"tenant": {"id": "T1"}},
    }
    r = teams._obsluz_akcje(zdarzenie, None, None)
    assert "u Ciebie się nie otworzy" in json.dumps(r, ensure_ascii=False)
    g = karty_tekstowe.guzik_odpowiedzi(p)
    assert len(g.dane.encode()) <= 64
    assert "u Ciebie się nie otworzy" in karty_tekstowe.klik(g.dane, f"telegram:B1:{BARTEK}").komunikat
    assert "jest otwarte" in karty_tekstowe.klik(g.dane, f"telegram:B1:{ANIA}").komunikat


def test_klik_po_usunieciu_po_angielsku_i_gdy_przegladarka_nie_wstala(gotowa, monkeypatch):
    kto = f"slack:{ZESPOL}:{ANIA}"
    for id_ in ("nie-ma", "../x", ""):
        assert "już nie ma" in dla_innych.klik(id_, kto) and "gone" in dla_innych.klik(id_, kto, en=True)
    assert "won’t open for you" in dla_innych.klik(gotowa.projekt.id, f"slack:{ZESPOL}:{BARTEK}", en=True)
    monkeypatch.setattr(dla_innych, "_otworz", lambda _a: False)
    assert pokaz.adres(gotowa.projekt) in dla_innych.klik(gotowa.projekt.id, kto)


# --- podpowiedzi ------------------------------------------------------------------------------------------------------
KROKI = [
    "Przygotuj treść zaproszenia z linkiem do listy",
    "Załóż wspólną listę i udostępnij ją zespołowi",
    "Dodaj kolumnę z numerem telefonu",
]


def _podpowiedzi(odpowiedz: str) -> tuple[list[str], str]:
    pytania = []

    def model(system: str, tresc: str) -> str:
        if system == krok_a_wynik.POROWNANIE:
            ile = len(tresc.rpartition("PROPOZYCJE\n")[2].splitlines())
            opis = {"nowe": True, "jest": True, "zobacza": "nikt", "dane": []}
            return json.dumps({"kroki": [{"nr": i, **opis} for i in range(1, ile + 1)]})
        pytania.append(tresc)
        return json.dumps({"dalej": KROKI}, ensure_ascii=False)

    return co_dalej.podpowiedz(model, "Zrób aplikację, w której każdy sam się dopisze", odpowiedz), pytania[0]


def test_podpowiedz_nie_kaze_rozsylac_linku_z_jednego_komputera(monkeypatch):
    lokalny = "Gotowe.\n\n[Otwórz: Zapisy](http://localhost:8787/projekt/kawa-1#podglad-kawa.png)"
    kroki, pytanie = _podpowiedzi(lokalny)
    assert kroki == KROKI[1:] and "KTO OTWORZY LINK" in pytanie
    kroki, pytanie = _podpowiedzi("Lista jest na https://firma.pl/zapisy.")
    assert kroki == KROKI and "KTO OTWORZY LINK" not in pytanie
    monkeypatch.setattr(dla_innych, "link_publiczny", lambda: True)
    kroki, pytanie = _podpowiedzi(lokalny)
    assert kroki == KROKI and "publicznym linkiem" in pytanie


@pytest.mark.parametrize(
    ("krok", "zostaje"),
    [
        ("Wyślij zespołowi link do zapisów", False),
        ("Write an invitation with the link", False),
        ("Zrób kod QR do tej strony", False),
        ("Spakuj to do ZIP i udostępnij Ani", True),
        ("Create a shared list for the team", True),
        ("Zmień kolor przycisków na zielony", True),
    ],
)
def test_ktory_krok_rozsyla(krok, zostaje):
    assert dla_innych.bez_rozsylania([krok], "http://127.0.0.1:8787/projekt/x") == ([krok] if zostaje else [])
