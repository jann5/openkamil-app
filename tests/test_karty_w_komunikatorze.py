"""Karta zgody jest w jednym miejscu: tam, gdzie toczy się rozmowa. Aplikacja i telefon dostają przy każdej karcie znak,
czy człowiek ma ją już w komunikatorze. Gdy nie dotarła albo komunikator jest rozłączony, znaku nie ma i karta zostaje."""

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import karty_w_komunikatorze as karty
from openkamil import szkice, telefon, zgoda
from openkamil.db import sesja
from openkamil.db.modele import Szkic, ZlecenieWKolejce
from openkamil.kanaly import karty_tekstowe
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce

from .atrapa_slacka import BARTEK, ZESPOL
from .test_zgoda import WATEK, api, nowy_szkic, slack  # noqa: F401  (przygotowanie testów)


class SlackZPrzycisku:
    """Kamil dodany do Slacka przyciskiem „Dodaj do Slacka”."""

    polaczony, workspace, problem = True, ZESPOL, None

    def klient(self):
        return object() if self.polaczony else None

    def zespol(self):
        return self.workspace if self.polaczony else None

    def stan(self):
        return {"problem": self.problem}


class BezSlacka(SlackZPrzycisku):
    polaczony = False


@pytest.fixture
def polaczenie(monkeypatch):
    from openkamil.kanaly import slack_centrala, slack_lokalny

    c = SlackZPrzycisku()
    monkeypatch.setattr(slack_centrala, "centrala", lambda: c)
    monkeypatch.setattr(slack_lokalny, "menedzer", BezSlacka)
    monkeypatch.setattr(karty, "_bez_polaczenia", {})
    return c


@pytest.fixture
def zegar(monkeypatch):
    czas = [1000.0]
    monkeypatch.setattr(karty.time, "monotonic", lambda: czas[0])
    return czas


def postarz(id_: int, minuty: int = 5) -> None:
    with sesja() as s:
        s.get(Szkic, id_).utworzono = datetime.now(UTC) - timedelta(minutes=minuty)


def w_komunikatorze(id_: int) -> bool:
    return karty.stoi_w_komunikatorze(szkice.szkic(id_))


def w_pracy(stan: str = "pracuje", watek: str = WATEK) -> None:
    with sesja() as s:
        s.add(
            ZlecenieWKolejce(
                stan=stan,
                kanal="slack",
                zespol=ZESPOL,
                rozmowa="D1",
                watek=watek,
                wiadomosc=watek,
                zlecajacy="x",
                dane="{}",
            )
        )


def test_karta_ktora_dotarla_do_slacka_ma_znak_a_karta_z_aplikacji_nie(slack, api, polaczenie):  # noqa: F811
    slack.wyslij("dopisz linię")
    (ze_slacka,) = [sz.id for sz in szkice.czekajace(WLASCICIEL)]
    postarz(ze_slacka)
    z_aplikacji = nowy_szkic("z okna", kto=WLASCICIEL, miejsce=Miejsce("aplikacja", "aplikacja", "z1", ""))
    bez_rozmowy = nowy_szkic("bez rozmowy", kto=WLASCICIEL, miejsce=None)
    lista = {x["id"]: x["w_komunikatorze"] for x in api.get("/ai/szkice").json()}
    assert lista == {ze_slacka: True, z_aplikacji: False, bez_rozmowy: False}


def test_karta_ktora_nie_dotarla_do_slacka_zostaje_w_aplikacji(slack, api, polaczenie):  # noqa: F811
    """Zapis „miejsce = Slack” nie wystarczy: wysyłka się nie udała, więc w Slacku tej karty nie ma."""
    id_ = nowy_szkic()
    postarz(id_)
    assert szkice.szkic(id_).kanal == "slack" and zgoda.karta(id_) is None
    assert [(x["id"], x["w_komunikatorze"]) for x in api.get("/ai/szkice").json()] == [(id_, False)]


@pytest.mark.parametrize("stan, ma_znak", [("pracuje", True), ("oddaje", False), ("blad", False), ("w_tle", False)])
def test_karta_czeka_na_odpowiedz_tylko_poki_kamil_pracuje(slack, polaczenie, stan, ma_znak):  # noqa: F811
    """Karta powstaje w trakcie pracy i wychodzi z odpowiedzią. Po pracy bez wysłanej karty trzeba ją pokazać."""
    id_ = nowy_szkic()
    assert w_komunikatorze(id_)  # przed chwilą: jeszcze idzie
    postarz(id_)
    w_pracy(stan)
    assert w_komunikatorze(id_) is ma_znak


def test_praca_w_innym_watku_nie_zatrzymuje_karty(slack, polaczenie):  # noqa: F811
    id_ = nowy_szkic()
    postarz(id_)
    w_pracy(watek="9.9")
    assert not w_komunikatorze(id_)


def test_po_rozlaczeniu_slacka_karta_wraca_do_aplikacji(slack, polaczenie, zegar):  # noqa: F811
    slack.wyslij("dopisz linię")
    (id_,) = [sz.id for sz in szkice.czekajace(WLASCICIEL)]
    assert w_komunikatorze(id_) and karty._bez_polaczenia == {}
    polaczenie.polaczony = False
    assert w_komunikatorze(id_)  # krótka przerwa: karta nie miga na ekranie głównym
    zegar[0] += karty.ZWLOKA_S - 1
    assert w_komunikatorze(id_)
    zegar[0] += 2
    assert not w_komunikatorze(id_)
    polaczenie.polaczony = True
    assert w_komunikatorze(id_)
    polaczenie.polaczony = False  # następna przerwa liczy się od nowa
    assert w_komunikatorze(id_)


@pytest.mark.parametrize("zmiana", [{"workspace": "T_INNY"}, {"problem": "przekaznik"}, {"problem": "inny_komputer"}])
def test_slack_w_ktorym_nie_da_sie_kliknac_to_rozlaczony(slack, polaczenie, zegar, zmiana):  # noqa: F811
    slack.wyslij("dopisz linię")
    (id_,) = [sz.id for sz in szkice.czekajace(WLASCICIEL)]
    assert w_komunikatorze(id_) and karty._bez_polaczenia == {}
    for pole, wartosc in zmiana.items():
        setattr(polaczenie, pole, wartosc)
    w_komunikatorze(id_)
    zegar[0] += karty.ZWLOKA_S + 1
    assert not w_komunikatorze(id_)


def test_prosba_innej_osoby_ma_karte_w_wiadomosci_do_wlasciciela(slack, polaczenie):  # noqa: F811
    p = szkice.Podglad("Zlecenie od Bartka", "policz raport")
    gdzie = Gdzie(WLASCICIEL, f"slack:{ZESPOL}", autor=BARTEK)
    id_ = szkice.zapisz(gdzie, f"slack:{ZESPOL}:{BARTEK}", "plik_dopisz", {}, p, None).id
    postarz(id_)
    assert not w_komunikatorze(id_)  # właściciel nie dostał jej w Slacku
    zgoda.zapamietaj_karte(id_, "D9", "7.7")
    assert w_komunikatorze(id_)


def test_karta_z_telegrama_ma_znak_tylko_przy_podlaczonym_bocie(slack, zegar, monkeypatch):  # noqa: F811
    monkeypatch.setattr(karty, "_bez_polaczenia", {})
    monkeypatch.setattr(karty_tekstowe, "_kanaly", {"telegram": object()})
    id_ = nowy_szkic(kto=WLASCICIEL, miejsce=Miejsce("telegram", "bot", "55", ""))
    postarz(id_)
    zgoda.zapamietaj_karte(id_, "55", "12")
    assert w_komunikatorze(id_)
    karty_tekstowe._kanaly.clear()
    w_komunikatorze(id_)
    zegar[0] += karty.ZWLOKA_S + 1
    assert not w_komunikatorze(id_)


def test_bledne_sprawdzenie_i_decyzja_nie_chowaja_karty(slack, polaczenie, monkeypatch):  # noqa: F811
    slack.wyslij("dopisz linię")
    (id_,) = [sz.id for sz in szkice.czekajace(WLASCICIEL)]
    monkeypatch.setattr(polaczenie, "stan", lambda: 1 / 0, raising=False)
    assert not w_komunikatorze(id_)
    monkeypatch.undo()
    szkice.odrzuc(id_, WLASCICIEL, "")
    assert not w_komunikatorze(id_)


def test_telefon_dostaje_najpierw_karty_ktorych_nie_ma_w_komunikatorze(slack, polaczenie):  # noqa: F811
    slack.wyslij("dopisz linię")
    (ze_slacka,) = [sz.id for sz in szkice.czekajace(WLASCICIEL)]
    z_aplikacji = nowy_szkic("z okna", kto=WLASCICIEL, miejsce=None)
    lista = telefon.ZgodyKomputera().lista()
    assert [(x["id"], x["w_komunikatorze"]) for x in lista] == [(z_aplikacji, False), (ze_slacka, True)]
