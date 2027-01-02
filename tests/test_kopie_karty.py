"""Ta sama karta pokazana w dwóch miejscach: decyzja na jednej zabiera przyciski wszystkim."""

import json

import pytest

from openkamil import szkice, zgoda
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.kanaly import karty_tekstowe
from openkamil.kanaly import slack as kanal_slacka
from openkamil.rozmowa import Odpowiedz

from .atrapa_slacka import ANIA, BARTEK
from .test_slack_biurko import bot  # noqa: F401
from .test_telegram import _edycje, _karta, _przyciski, tg, wiadomosc  # noqa: F401
from .test_telegram import klik as klik_tg
from .test_telegram import nowy_szkic as szkic_tg
from .test_zgoda import KTO_ANIA, bloki, klik, linie, nowy_szkic, przyciski

ZGODA, NIE = kanal_slacka.AKCJA_ZATWIERDZ, kanal_slacka.AKCJA_ODRZUC


@pytest.fixture
def dwie(bot):  # noqa: F811
    """Numer szkicu i wiadomości z jego kartą: w pierwszym wątku i w drugim, po takiej samej prośbie."""
    id_ = nowy_szkic()
    bot.wynik = Odpowiedz("Karta czeka na Twoją zgodę.", szkice=(id_,))
    karty = []
    for ts in ("1.1", "7.7"):
        bot.wyslij("dopisz linię", ts=ts)
        karty.append(zgoda.karta(id_)[1])
    assert len(set(karty)) == 2 and [k[2] for k in zgoda_kopie(id_)] == karty
    return id_, *karty


def zgoda_kopie(id_: int) -> list:
    with sesja() as s:
        m = s.get(Meta, f"karta_kopie:{id_}")
        return json.loads(m.wartosc) if m is not None else []


def wyniki(bot) -> dict[str, str]:  # noqa: F811
    """wiadomość -> treść po zmianie. Każda zmieniona karta jest już bez przycisków."""
    zmiany = bot.wywolania("chat.update")
    assert all(przyciski(bloki(z)) == [] for z in zmiany)
    return {z["ts"]: json.dumps(bloki(z), ensure_ascii=False) for z in zmiany}


@pytest.mark.parametrize("ktora", [1, 2])
@pytest.mark.parametrize(("akcja", "napis", "linii"), [(NIE, "Odrzucone", 0), (ZGODA, "Zrobione", 1)])
def test_decyzja_na_jednej_kopii_gasi_obie(bot, dwie, ktora, akcja, napis, linii):  # noqa: F811
    bot.interakcja(klik(akcja, dwie[0], ANIA, dwie[ktora]))
    po = wyniki(bot)
    assert set(po) == set(dwie[1:]) and all(napis in t for t in po.values())
    assert len(linie()) == linii and zgoda_kopie(dwie[0]) == []
    for k in dwie[1:]:  # stary klik w drugą kopię niczego już nie robi
        bot.interakcja(klik(ZGODA, dwie[0], ANIA, k))
    assert len(linie()) == linii


def test_cudzy_klik_nie_gasi_niczego(bot, dwie):  # noqa: F811
    bot.interakcja(klik(NIE, dwie[0], BARTEK, dwie[1]))
    assert wyniki(bot) == {} and szkice.szkic(dwie[0]).stan == szkice.CZEKA and len(zgoda_kopie(dwie[0])) == 2


@pytest.mark.parametrize("decyzja", ["odrzuc", "zatwierdz"])
def test_decyzja_w_aplikacji_gasi_obie(bot, dwie, monkeypatch, decyzja):  # noqa: F811
    from openkamil.ai import api as modul

    monkeypatch.setattr(modul, "_klient_slacka", lambda: bot.app.client)
    modul._po_kliknieciu(dwie[0], getattr(szkice, decyzja)(dwie[0], KTO_ANIA))
    assert set(wyniki(bot)) == set(dwie[1:])


def test_kopia_ktorej_nie_udalo_sie_zmienic_zmienia_sie_przy_nastepnym_kliknieciu(bot, dwie):  # noqa: F811
    bot.atrapa.bledy["chat.update"] = "ratelimited"
    bot.interakcja(klik(NIE, dwie[0], ANIA, dwie[1]))
    assert szkice.szkic(dwie[0]).stan == szkice.ODRZUCONY and zgoda_kopie(dwie[0])
    bot.atrapa.bledy.clear()
    bot.atrapa.wywolania.clear()
    bot.interakcja(klik(ZGODA, dwie[0], ANIA, dwie[2]))
    assert dwie[2] in wyniki(bot) and zgoda_kopie(dwie[0]) == [] and linie() == []


def test_usunieta_wiadomosc_nie_wisi_na_liscie(bot, dwie):  # noqa: F811
    bot.atrapa.bledy["chat.update"] = "message_not_found"
    bot.interakcja(klik(NIE, dwie[0], ANIA, dwie[1]))
    assert zgoda_kopie(dwie[0]) == []


def test_karta_sprzed_listy_kopii_tez_gasnie(bot):  # noqa: F811
    """Po aktualizacji: pierwszą kartę zapisała starsza wersja, bez listy."""
    id_ = nowy_szkic()
    zgoda.zapamietaj_karte(id_, "D1", "3.3")
    bot.wynik = Odpowiedz("Karta czeka.", szkice=(id_,))
    bot.wyslij("dopisz linię", ts="7.7")
    druga = zgoda.karta(id_)[1]
    bot.interakcja(klik(NIE, id_, ANIA, druga))
    assert set(wyniki(bot)) == {"3.3", druga}


def test_kopia_w_innym_komunikatorze(bot, dwie, monkeypatch):  # noqa: F811
    zmienione = []
    monkeypatch.setattr(karty_tekstowe, "pokaz_rozstrzygniete", lambda *a: zmienione.append(a[:3]))
    zgoda.zapamietaj_karte(dwie[0], "55", "9", "telegram")
    bot.interakcja(klik(NIE, dwie[0], ANIA, dwie[1]))
    assert zmienione == [("telegram", "55", "9")] and set(wyniki(bot)) == set(dwie[1:])


def test_telegram_gasi_obie_kopie(tg):  # noqa: F811
    tg.polacz_wlasciciela()
    nry, ids = [], []
    for _ in range(2):
        tg.odpowiedz = lambda z: Odpowiedz("Czeka.", szkice=(ids[0] if ids else szkic_tg(z.miejsce),))
        tg.wyslij(wiadomosc("dopisz linię"))
        ids.append(int(_przyciski(_karta(tg))["Odrzuć"].split(":")[1]))
        nry.append(int(zgoda.karta(ids[0])[1]))
    assert len(set(nry)) == 2 and len(set(ids)) == 1
    tg.kliknij(klik_tg(f"o:{ids[0]}", nry[0]))
    for nr in nry:
        assert _edycje(tg, nr)[-1]["reply_markup"] == {"inline_keyboard": []}, nr
    assert szkice.szkic(ids[0]).stan == szkice.ODRZUCONY and linie() == []
