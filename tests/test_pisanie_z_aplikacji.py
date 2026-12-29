"""Właściciel zleca w aplikacji, a wiadomość idzie do Slacka albo Teams: te same karty i granice co w rozmowie tam."""

import pytest

from openkamil import config, narzedzia, szkice, zgoda, zgody
from openkamil.__main__ import migruj
from openkamil.kanaly import slack_wpis, tozsamosc
from openkamil.pamiec import Gdzie

LUDZIE = [
    {"id": "U0JANEK01", "real_name": "Janek Kowal", "profile": {"display_name": "janek"}},
    {"id": "U0ANIA123", "real_name": "Ania Nowak", "profile": {}},
    {"id": "U0ANIA456", "real_name": "Ania Lis", "profile": {}},
    {"id": "U0TOMEK01", "real_name": "Tomek Zych", "profile": {}},
    {"id": "U0BOT0001", "real_name": "Tomek Bot", "is_bot": True, "profile": {}},
]


class Slack:
    def __init__(self):
        self.wpisy = []

    def conversations_list(self, **kw):
        return {"channels": [{"id": "C0MARKET1", "name": "marketing", "is_member": True}]}

    def users_list(self, **kw):
        return {"members": LUDZIE}

    def users_info(self, user):
        return {"user": next(o for o in LUDZIE if o["id"] == user)}

    def chat_postMessage(self, channel, text, **kw):  # noqa: N802
        self.wpisy.append((channel, text))
        return {"ok": True, "channel": channel, "ts": f"100.{len(self.wpisy)}"}


@pytest.fixture
def slack(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    s = Slack()
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: s if zespol == "T1" else None)
    monkeypatch.setattr(tozsamosc, "_SKAD", {**dict.fromkeys(tozsamosc._SKAD, lambda: None), "slack": lambda: ("T1", "U0JANEK01")})  # fmt: skip
    slack_wpis._ludzie.clear()
    slack_wpis._listy.clear()
    return s


def praca(*slowa: str) -> narzedzia.Praca:
    return narzedzia.Praca(Gdzie("wlasciciel", "aplikacja"), slowa=slowa)


def napisz(p, kanal, tekst="Raport gotowy.", **pola):
    return narzedzia.wywolaj(p, "slack_napisz", {"kanal": kanal, "tekst": tekst, **pola})


def test_na_kanal_przez_karte_a_po_zgodzie_idzie(slack):
    p = praca("Napisz na #marketing, że raport gotowy")
    wynik, blad = napisz(p, "#marketing")
    assert not blad and "czeka na zgodę" in wynik and slack.wpisy == []
    sz = szkice.szkic(p.szkice[0])
    assert sz.tytul == "Napisać na kanale #marketing w Slacku"
    assert (zgoda.opis(sz).komu, zgoda.opis(sz).gdzie) == ("#marketing", "Slack, jako wpis Kamila")
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok
    assert slack.wpisy == [("C0MARKET1", "Raport gotowy.")]


def test_do_osoby_po_imieniu(slack):
    p = praca("Napisz do Tomka, że raport gotowy")
    _, blad = napisz(p, "@Tomek")
    assert not blad and "Tomek Zych" in szkice.szkic(p.szkice[0]).tytul
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok
    assert slack.wpisy == [("U0TOMEK01", "Raport gotowy.")]


def test_dwie_anie_kamil_pyta_ktora(slack):
    p = praca("Napisz do Ani")
    wynik, blad = napisz(p, "@Ania")
    assert blad and "Ania Nowak" in wynik and "Ania Lis" in wynik and p.szkice == []
    assert not napisz(p, "@Ania Lis")[1]
    wynik, blad = napisz(p, "@Celina")
    assert blad and "Celina" in wynik and len(p.szkice) == 1


def test_do_siebie_bez_karty_chyba_ze_chce_zobaczyc(slack):
    assert "bez karty" in napisz(praca("Wyślij mi to na Slacka"), "@mnie")[0]
    assert slack.wpisy == [("U0JANEK01", "Raport gotowy.")]
    p = praca("Wyślij mi to na Slacka, ale najpierw pokaż")
    assert "czeka na zgodę" in napisz(p, "@mnie", najpierw_pokaz="ale najpierw pokaż")[0] and len(slack.wpisy) == 1
    assert "mnie" not in zgoda.opis(szkice.szkic(p.szkice[0])).komu  # karta mówi, kto to jest, a nie „@mnie”


def test_zgoda_stala_z_aplikacji_po_pierwszym_kliknieciu(slack):
    p = praca("Wysyłaj raport na #marketing bez pytania")
    napisz(p, "#marketing")
    assert slack.wpisy == [] and szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok
    assert "bez karty" in napisz(praca("Wyślij raport"), "#marketing")[0] and len(slack.wpisy) == 2


def test_tylko_podlaczone_komunikatory(slack):
    p = praca("cześć")
    nazwy = {n.nazwa for n in narzedzia._wszystkie() if n.dostepne(p)}
    assert "slack_napisz" in nazwy and not {"teams_napisz", "telegram_napisz", "discord_napisz"} & nazwy
    assert "Ustawienia › Komunikatory i połącz Teams" in narzedzia._po_nazwie("teams_napisz").niedostepne(p)


def test_wlasne_adresy_tylko_dla_wlasciciela(slack):
    assert "slack:T1:U0JANEK01" in zgody.wlasne("wlasciciel")
    assert zgody.wlasne("slack:T1:U0ANIA123") == {"slack:T1:U0ANIA123"}
