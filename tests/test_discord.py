"""Discord jako kanał Kamila: połączenie tokenem prywatnego bota, właściciel aplikacji, serwery zespołu, zlecenia w
wątkach, karty zgody z przyciskami, „Popraw” w okienku, pliki w obie strony, wpis po zgodzie i Gateway. Wszystko na
atrapie Discorda; nic nie idzie do internetu."""

import json
import threading
import time

import pytest

from openkamil import config, kolejka, narzedzia, szkice, zgoda
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly import discord_lokalny as dl
from openkamil.kanaly import karty_tekstowe as kt
from openkamil.kanaly.discord import KARTA_STARA, MAX_TEKST, komponenty, wartosci_okienka
from openkamil.kanaly.discord_api import GUILD_MESSAGES, GUILDS, MESSAGE_CONTENT, BladDiscorda, Brama, Zamknieta
from openkamil.kanaly.discord_format import na_discorda
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie, NieWiadomo
from openkamil.rozmowa import Miejsce, Odpowiedz, Zlecenie
from openkamil.rozmowa.postep import Stan, Widok
from tests.system import tylko_wlasciciel

from .atrapa_discorda import (
    ANIA,
    BOT,
    JANEK,
    OBCY,
    OGOLNY,
    ROLA,
    SERWER,
    TAJNY,
    TOKEN,
    AtrapaBramy,
    AtrapaDiscorda,
    dm,
    hello,
    klik,
    od_kamila,
    okienko,
    ready,
    serwer,
    wiadomosc,
)

ZESPOL = BOT["id"]
KTO_JANEK = f"discord:{ZESPOL}:{JANEK['id']}"
PETLA = dl.DiscordNaKomputerze._petla  # prawdziwa pętla (w większości testów zdarzenia podaje test)


def plik():
    return config.ustawienia().katalog_danych / "proba" / "proba.txt"


def linie():
    return plik().read_text(encoding="utf-8").splitlines() if plik().exists() else []


def nowy_szkic(miejsce: Miejsce, linia: str = "linia 1") -> int:
    p = szkice.Podglad("Dopisać linię do pliku proba.txt", linia, str(plik()))
    g = Gdzie(WLASCICIEL, f"discord:{ZESPOL}", autor=JANEK["id"])
    return szkice.zapisz(g, KTO_JANEK, "plik_dopisz", {"plik": "proba.txt", "linia": linia}, p, miejsce).id


class Dc:
    def __init__(self, atrapa: AtrapaDiscorda, polacz_ws=None):  # noqa: ANN001
        self.atrapa = atrapa
        self.zlecenia: list[Zlecenie] = []
        self.odpowiedz = lambda z: "Gotowe."
        self.m = dl.DiscordNaKomputerze(
            config.ustawienia(), self.wykonawca, atrapa.adres, uruchom=lambda f: f(), polacz_ws=polacz_ws
        )

    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        return self.odpowiedz(z)

    def wyslij(self, m: dict, edycja: bool = False) -> str:
        return self.m.obsluz("MESSAGE_UPDATE" if edycja else "MESSAGE_CREATE", m)

    def kliknij(self, i: dict) -> str:
        return self.m.obsluz("INTERACTION_CREATE", i)

    def dodaj_serwer(self) -> str:
        g = serwer()
        self.m._zdarzenie("GUILD_CREATE", dict(g))  # noqa: SLF001  (porządki: kanały i rola bota)
        return self.m.obsluz("SERWER", g)


@pytest.fixture
def dc(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaDiscorda()
    d = Dc(atrapa)
    monkeypatch.setattr(dl.DiscordNaKomputerze, "_petla", lambda self, brama, stop: None)  # zdarzenia podaje test
    d.m.polacz(TOKEN)
    yield d
    d.m.zamknij()
    kt.zarejestruj("discord", None)
    atrapa.zamknij()


def _teksty(dc, kanal: str) -> list[str]:
    return [p["content"] for p in dc.atrapa.wyslane(kanal)]


# --- połączenie --------------------------------------------------------------------------------------------------------
def test_zly_token_mowi_co_zrobic(dc):
    with pytest.raises(dl.BladPolaczenia, match="Reset Token"):
        dc.m.polacz("to nie token")
    with pytest.raises(dl.BladPolaczenia, match="nie przyjął tokenu"):
        dc.m.polacz("MTAw." + "x" * 30 + "." + "y" * 30)


def test_publiczny_bot_odrzucony(dc):
    dc.atrapa.app["bot_public"] = True
    with pytest.raises(dl.BladPolaczenia, match="Install Link") as e:
        dc.m.polacz(TOKEN)
    assert e.value.krok == "publiczny"
    dc.atrapa.app.update(bot_public=False, bot_require_code_grant=True)
    with pytest.raises(dl.BladPolaczenia, match="OAuth2 Code Grant"):
        dc.m.polacz(TOKEN)


def test_token_zaszyfrowany_i_plik_tylko_dla_wlasciciela(dc):
    p = config.ustawienia().katalog_danych / "discord.json"
    surowe = p.read_text(encoding="utf-8")
    assert TOKEN not in surowe and TOKEN.split(".")[2] not in surowe
    tylko_wlasciciel(p)
    s = dc.m.stan()
    assert s["polaczony"] and s["bot"] == "kamil_test" and s["wlasciciel"] == "Janek"
    assert s["link_dodania"].startswith(f"https://discord.com/oauth2/authorize?client_id={BOT['id']}&scope=bot")
    assert s["tresc_wiadomosci"] is True and s["serwery"] == []
    assert TOKEN not in json.dumps(s)
    assert "Bot " + TOKEN not in surowe
    # Po restarcie aplikacji zapisany bot wraca sam.
    dc.m.zamknij()
    nowy = dl.DiscordNaKomputerze(config.ustawienia(), dc.wykonawca, dc.atrapa.adres, uruchom=lambda f: f())
    assert nowy.start()
    nowy.zamknij()
    # Bot, który w międzyczasie stał się publiczny, nie wraca.
    dc.atrapa.app["bot_public"] = True
    nowy = dl.DiscordNaKomputerze(config.ustawienia(), dc.wykonawca, dc.atrapa.adres, uruchom=lambda f: f())
    assert not nowy.start() and "Public Bot" in nowy.blad and nowy.krok == "publiczny"
    dc.atrapa.app["bot_public"] = False  # człowiek poprawił ustawienie i kliknął „Sprawdź ponownie”
    st = nowy.ponow()
    assert st["polaczony"] and st["krok"] is None
    nowy.zamknij()


def test_odlaczenie_zapomina_bota(dc):
    dc.m.odlacz()
    assert not (config.ustawienia().katalog_danych / "discord.json").exists()
    assert dc.m.stan()["polaczony"] is False


# --- serwer i kto może pisać ---------------------------------------------------------------------------------------------
def test_nowy_serwer_powitanie_na_serwerze_i_u_wlasciciela(dc):
    assert dc.dodaj_serwer() == "serwer-i-wlasciciel"
    assert any("Oznacz mnie @kamil_test" in t for t in _teksty(dc, OGOLNY))
    do_janka = _teksty(dc, dm(JANEK))
    assert do_janka[0] == dl.polaczone() and any("jestem Kamil" in t for t in do_janka[1:])
    assert dc.m.stan()["serwery"] == ["Biuro"]
    # Ten sam serwer po restarcie: bez drugiego powitania.
    dc.atrapa.polecenia.clear()
    assert dc.m.obsluz("SERWER", serwer()) == "znany"
    assert dc.atrapa.wyslane() == []
    assert dc.m.wlasciciel(ZESPOL) == JANEK["id"] and dc.m.wlasciciel("123") is None


def test_obcy_dostaje_jedna_informacje_i_nic_wiecej(dc):
    dc.dodaj_serwer()
    assert dc.wyslij(wiadomosc("zrób mi przelew", od=OBCY)) == "obcy"
    assert dc.wyslij(wiadomosc("halo?", od=OBCY)) == "obcy"
    do_obcego = _teksty(dc, dm(OBCY))
    assert len(do_obcego) == 1 and "Pracuję tylko dla osób" in do_obcego[0]
    assert dc.zlecenia == []
    # Kliknięcie obcego w rozmowie prywatnej też nic nie robi.
    assert dc.kliknij(klik("z:1", "5", od=OBCY)) == "obcy"


def test_osoba_z_serwera_moze_pisac_prywatnie(dc):
    dc.dodaj_serwer()
    assert dc.wyslij(wiadomosc("prywatnie", od=ANIA)) == "obcy"  # jeszcze nie pisała na serwerze
    dc.wyslij(wiadomosc("dzień dobry wszystkim", od=ANIA, kanal=OGOLNY))
    assert dc.wyslij(wiadomosc("prywatnie", od=ANIA)) == "zlecenie"
    assert [z.zlecajacy for z in dc.zlecenia] == [ANIA["id"]]


def test_wlasciciel_z_kanalu_w_bramce_zespolu(dc):
    from openkamil.zespol import zespol

    dl._ustaw(dc.m)  # noqa: SLF001
    try:
        assert zespol().wlasciciel("discord", ZESPOL) == JANEK["id"]
    finally:
        dl._ustaw(None)  # noqa: SLF001


# --- rozmowa -----------------------------------------------------------------------------------------------------------
def test_zlecenie_w_rozmowie_prywatnej(dc):
    dc.dodaj_serwer()
    dc.atrapa.polecenia.clear()
    m = wiadomosc("zrób listę faktur")
    assert dc.wyslij(m) == "zlecenie"
    z = dc.zlecenia[0]
    assert (z.miejsce.kanal, z.miejsce.rozmowa, z.miejsce.watek) == ("discord", "dm:" + dm(JANEK), m["id"])
    assert z.tekst == "zrób listę faktur" and z.zlecajacy == JANEK["id"]
    odp = dc.atrapa.wyslane(dm(JANEK))[-1]
    assert odp["content"] == "Gotowe." and odp["message_reference"]["message_id"] == m["id"]
    assert odp["allowed_mentions"]["parse"] == []
    reakcje = [(m_, s) for m_, s, _ in dc.atrapa.polecenia if "/reactions/" in s]
    assert [r[0] for r in reakcje] == ["PUT", "DELETE"] and all(s.endswith("/%F0%9F%91%80/@me") for _, s in reakcje)


def test_na_kanale_tylko_po_oznaczeniu_i_odpowiedz_w_watku(dc):
    dc.dodaj_serwer()
    assert dc.wyslij(wiadomosc("rozmawiamy o pogodzie", kanal=OGOLNY)) != "zlecenie"
    assert dc.zlecenia == []
    m = wiadomosc("policz VAT od 1000 zł", kanal=OGOLNY, oznacz=True)
    assert dc.wyslij(m) == "zlecenie"
    z = dc.zlecenia[0]
    assert z.tekst == "policz VAT od 1000 zł" and (z.miejsce.rozmowa, z.miejsce.watek) == (OGOLNY, m["id"])
    # Wątek założony z wiadomości, która zawołała Kamila, i odpowiedź w nim.
    ((_, p),) = dc.atrapa.zapytania("POST", rf"/channels/{OGOLNY}/messages/{m['id']}/threads")
    assert p["name"] == "policz VAT od 1000 zł"
    odp = dc.atrapa.wyslane(m["id"])[-1]
    assert odp["content"] == f"<@{JANEK['id']}> Gotowe." and odp["allowed_mentions"]["users"] == [JANEK["id"]]
    # W wątku zlecający pisze dalej bez oznaczania.
    assert dc.wyslij(wiadomosc("a od 2000?", kanal=m["id"])) == "zlecenie"
    assert dc.zlecenia[1].miejsce.watek == m["id"] and dc.zlecenia[1].miejsce.rozmowa == OGOLNY
    assert len(dc.atrapa.zapytania("POST", r"/channels/\d+/messages/\d+/threads")) == 1


def test_oznaczenie_roli_bota_tez_wola_kamila(dc):
    dc.dodaj_serwer()
    m = wiadomosc(f"<@&{ROLA}> zrób raport", kanal=OGOLNY, mention_roles=[ROLA])
    assert dc.wyslij(m) == "zlecenie"
    assert dc.zlecenia[0].tekst == "zrób raport"


def test_odpowiedz_na_wiadomosc_kamila_ciagnie_watek(dc):
    dc.dodaj_serwer()
    dc.odpowiedz = lambda z: ("akapit " * 300 + "\n\n") * 3
    m = wiadomosc("napisz raport")
    dc.wyslij(m)
    czesci = [p for p in dc.atrapa.wyslane(dm(JANEK)) if p["content"].startswith("akapit")]
    assert len(czesci) >= 2 and all(len(p["content"]) <= 2000 for p in czesci)
    assert MAX_TEKST < 2000
    dc.odpowiedz = lambda z: "OK."
    ostatnia = dc.atrapa.wyslane(dm(JANEK))[-1]
    kamil = od_kamila(ostatnia["_id"], dm(JANEK), ostatnia["content"])
    dc.wyslij(wiadomosc("popraw końcówkę", odpowiedz_na=kamil))
    assert dc.zlecenia[-1].miejsce.watek == m["id"]


def test_bez_tresci_wiadomosci_zwykle_wiadomosci_pomijane(dc):
    dc.dodaj_serwer()
    dc.m.kanal().tresc = False
    assert dc.wyslij(wiadomosc("", kanal=OGOLNY)) == "pomin"  # Discord nie dał treści
    assert dc.wyslij(wiadomosc("zrób raport", kanal=OGOLNY, oznacz=True)) == "zlecenie"


def test_kanal_prywatny_serwera_jest_zamkniety(dc):
    dc.dodaj_serwer()
    k = dc.m.kanal()
    z = k.zdarzenie(wiadomosc("zrób raport", kanal=TAJNY, oznacz=True))
    assert z is not None and z.zamknieta and not z.prywatna
    z = k.zdarzenie(wiadomosc("zrób raport", kanal=OGOLNY, oznacz=True))
    assert z is not None and not z.zamknieta


def test_bez_prawa_do_watkow_odpowiada_na_kanale(dc):
    dc.dodaj_serwer()
    m = wiadomosc("zrób", kanal=OGOLNY, oznacz=True)
    dc.atrapa.bledy[f"POST /channels/{OGOLNY}/messages/{m['id']}/threads"] = [(403, 50013)]
    dc.wyslij(m)
    odp = dc.atrapa.wyslane(OGOLNY)[-1]
    assert odp["content"].endswith("Gotowe.") and odp["message_reference"]["message_id"] == m["id"]


def test_wiadomosci_systemowe_i_wlasne_pomijane(dc):
    dc.dodaj_serwer()
    assert dc.wyslij({**wiadomosc("x", kanal=OGOLNY, oznacz=True), "type": 7}) == "pomin"
    assert dc.wyslij(od_kamila("42", OGOLNY) | {"guild_id": SERWER}) == "pomin"
    assert dc.zlecenia == []


# --- karty zgody -------------------------------------------------------------------------------------------------------
def _karta(dc) -> dict:
    for p in reversed(dc.atrapa.wyslane()):
        if p.get("components"):
            return p
    raise AssertionError("brak karty")


def _przyciski(karta: dict) -> dict[str, str]:
    return {b["label"]: b.get("custom_id") for r in karta["components"] for b in r["components"]}


def _id_i_nr(dc) -> tuple[int, str, dict[str, str]]:
    przyciski = _przyciski(_karta(dc))
    id_ = int(przyciski["Zatwierdź"].split(":")[1])
    gdzie = zgoda.karta(id_)
    assert gdzie is not None and gdzie[0] == "dm:" + dm(JANEK)
    return id_, gdzie[1], przyciski


def _edycje(dc, nr: str) -> list[dict]:
    return [p for s, p in dc.atrapa.zapytania("PATCH", rf"/channels/\d+/messages/{nr}")]


def test_karta_zgody_zatwierdz_przyciskiem(dc):
    dc.dodaj_serwer()
    dc.odpowiedz = lambda z: Odpowiedz("Szkic czeka na zgodę.", szkice=(nowy_szkic(z.miejsce),))
    dc.wyslij(wiadomosc("dopisz linię"))
    id_, nr, przyciski = _id_i_nr(dc)
    assert set(przyciski) >= {"Zatwierdź", "Odrzuć", "Popraw"}
    assert przyciski["Odrzuć"] == f"o:{id_}" and przyciski["Popraw"] == f"p:{id_}"
    style = {b["label"]: b["style"] for r in _karta(dc)["components"] for b in r["components"]}
    assert style["Zatwierdź"] == 3 and style["Odrzuć"] == 4
    assert dc.kliknij(klik(przyciski["Zatwierdź"], nr)) == "klik"
    assert linie() == ["linia 1"]
    edycje = _edycje(dc, nr)
    assert edycje and edycje[-1]["components"] == [] and "Zrobione" in edycje[-1]["content"]
    callback = dc.atrapa.zapytania("POST", r"/interactions/\d+/tok\d+/callback")
    assert callback and callback[0][1]["type"] == 6
    # Drugie kliknięcie nie wykonuje drugi raz.
    dc.kliknij(klik(przyciski["Zatwierdź"], nr))
    assert linie() == ["linia 1"]


def test_decyzja_w_aplikacji_zdejmuje_przyciski(dc):
    dc.dodaj_serwer()
    dc.odpowiedz = lambda z: Odpowiedz("Szkic.", szkice=(nowy_szkic(z.miejsce),))
    dc.wyslij(wiadomosc("dopisz"))
    id_, nr, _ = _id_i_nr(dc)
    szkice.odrzuc(id_, KTO_JANEK)
    kt.odswiez_karte(id_, KTO_JANEK)
    edycja = _edycje(dc, nr)[-1]
    assert edycja["components"] == [] and "Odrzucone" in edycja["content"]
    assert linie() == []


def test_popraw_otwiera_okienko_i_uwaga_wraca_do_kamila(dc):
    dc.dodaj_serwer()
    dc.odpowiedz = lambda z: (
        Odpowiedz("Szkic.", szkice=(nowy_szkic(z.miejsce),)) if len(dc.zlecenia) == 1 else "Poprawione."
    )
    m = wiadomosc("dopisz")
    dc.wyslij(m)
    id_, nr, przyciski = _id_i_nr(dc)
    assert dc.kliknij(klik(przyciski["Popraw"], nr)) == "popraw"
    (_, cb), *_ = dc.atrapa.zapytania("POST", r"/interactions/\d+/tok\d+/callback")
    assert cb["type"] == 9 and cb["data"]["custom_id"] == f"m:{id_}"
    pole = cb["data"]["components"][0]
    assert pole["type"] == 18 and pole["component"]["custom_id"] == "uwaga"
    assert dc.kliknij(okienko(f"m:{id_}", "ma być linia 2", karta=nr)) == "poprawka"
    assert len(dc.zlecenia) == 2 and "ma być linia 2" in dc.zlecenia[1].tekst
    assert dc.zlecenia[1].miejsce.watek == m["id"]
    assert dc.atrapa.wyslane(dm(JANEK))[-1]["content"] == "Poprawione."
    assert "Odrzucone" in _edycje(dc, nr)[0]["content"] or _edycje(dc, nr)[0]["components"] == []


def _przerwane(miejsce: Miejsce) -> int:
    """Zlecenie przerwane restartem, zapisane w kolejce."""
    dane = json.dumps({"tekst": "zrób raport"})
    with sesja() as s:
        w = ZlecenieWKolejce(
            stan="przerwane",
            kanal=miejsce.kanal,
            zespol=miejsce.zespol,
            rozmowa=miejsce.rozmowa,
            watek=miejsce.watek,
            wiadomosc=miejsce.watek,
            zlecajacy=JANEK["id"],
            dane=dane,
        )
        s.add(w)
        s.flush()
        return w.id


def _stan(id_: int) -> str:
    with sesja() as s:
        return s.get(ZlecenieWKolejce, id_).stan


def test_dokoncz_to_przycisk_ktory_wznawia_zlecenie(dc):
    dc.dodaj_serwer()
    k, miejsce = dc.m.kanal(), Miejsce("discord", ZESPOL, "dm:" + dm(JANEK), "1")
    id_ = _przerwane(miejsce)
    nr = k.odpisz(miejsce, "Nie dokończyłem.", None, kolejka.przycisk_dokoncz(id_))
    karta = _karta(dc)
    assert karta["content"] == "Nie dokończyłem." and _przyciski(karta) == {"Dokończ": f"d:{id_}"}
    # Cudze kliknięcie nic nie rusza i przycisk zostaje.
    assert kt.klik(f"d:{id_}", f"discord:{ZESPOL}:{ANIA['id']}").zdejmij is False
    assert _stan(id_) == "przerwane"
    assert dc.kliknij(klik(f"d:{id_}", nr)) == "klik"
    assert _stan(id_) == "czeka"
    (edycja,) = _edycje(dc, nr)
    assert edycja["components"] == [] and "content" not in edycja  # treść zostaje


def test_odpowiedz_pod_wiadomoscia_o_postepie_wraca_do_watku_pracy(dc):
    dc.dodaj_serwer()
    m = wiadomosc("zrób raport")
    dc.wyslij(m)
    k, miejsce = dc.m.kanal(), dc.zlecenia[0].miejsce
    nr = k.pokaz_postep(miejsce, Widok(Stan.PRACUJE, 0, ()), None)
    dc.wyslij(wiadomosc("i dodaj sumę", odpowiedz_na=od_kamila(nr, dm(JANEK), "Kamil pracuje…")))
    assert dc.zlecenia[-1].miejsce.watek == m["id"]


def test_usuniecie_wiadomosci_o_postepie(dc):
    dc.dodaj_serwer()
    k, miejsce = dc.m.kanal(), Miejsce("discord", ZESPOL, "dm:" + dm(JANEK), "1")
    nr = k.pokaz_postep(miejsce, Widok(Stan.PRACUJE, 0, ()), None)
    k.usun_postep(miejsce, nr)
    ((sciezka, _),) = dc.atrapa.zapytania("DELETE", r"/channels/\d+/messages/\d+")
    assert sciezka == f"/channels/{dm(JANEK)}/messages/{nr}"


def test_klik_na_starej_wiadomosci(dc):
    dc.dodaj_serwer()
    i = klik("z:1", "1")
    i.pop("message")
    assert dc.kliknij(i) == "stara"
    (_, cb), *_ = dc.atrapa.zapytania("POST", r"/interactions/\d+/tok\d+/callback")
    assert cb == {"type": 4, "data": {"content": KARTA_STARA, "flags": 64}}


def test_karta_w_watku_na_serwerze(dc):
    dc.dodaj_serwer()
    dc.odpowiedz = lambda z: Odpowiedz("Szkic.", szkice=(nowy_szkic(z.miejsce),))
    m = wiadomosc("dopisz", kanal=OGOLNY, oznacz=True)
    dc.wyslij(m)
    karta = _karta(dc)
    assert karta["_kanal"] == m["id"]  # w wątku
    przyciski = _przyciski(karta)
    nr = zgoda.karta(int(przyciski["Zatwierdź"].split(":")[1]))[1]
    dc.kliknij(klik(przyciski["Zatwierdź"], nr, kanal=m["id"]))
    assert linie() == ["linia 1"]
    edycje = dc.atrapa.zapytania("PATCH", rf"/channels/\d+/messages/{nr}")
    assert edycje and {s for s, _ in edycje} == {f"/channels/{m['id']}/messages/{nr}"}


def test_komponenty_pakuja_wiele_odpowiedzi():
    karta = kt.Karta("Pytanie", tuple((kt.Guzik(f"Opcja {i}", f"q:1:{i}"),) for i in range(12)))
    rzedy = komponenty(karta)
    assert len(rzedy) <= 5 and all(len(r["components"]) <= 5 for r in rzedy)
    assert [b["label"] for r in rzedy for b in r["components"]] == [f"Opcja {i}" for i in range(12)]
    lokalny = kt.Karta("x", ((kt.Guzik("Otwórz", adres="http://127.0.0.1:47615/x"), kt.Guzik("Ok", "z:1")),))
    assert [b["label"] for r in komponenty(lokalny) for b in r["components"]] == ["Ok"]
    w_sieci = kt.Karta("x", ((kt.Guzik("Otwórz", adres="https://openkamil.com/x"),),))
    assert komponenty(w_sieci)[0]["components"][0] == {
        "type": 2,
        "style": 5,
        "label": "Otwórz",
        "url": "https://openkamil.com/x",
    }


def test_wartosci_okienka_w_obu_ukladach():
    nowy = {"components": [{"type": 18, "component": {"custom_id": "uwaga", "value": "a"}}]}
    stary = {"components": [{"type": 1, "components": [{"custom_id": "uwaga", "value": "b"}]}]}
    assert wartosci_okienka(nowy) == {"uwaga": "a"} and wartosci_okienka(stary) == {"uwaga": "b"}


def test_tabela_jako_blok_kodu():
    t = na_discorda("Wynik:\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n---\n**koniec**")
    assert "```" in t and "| A |" not in t and "---" not in t and "**koniec**" in t
    assert "```\nA  B\n1  2\n```" in t
    assert na_discorda("```\n| a | b |\n```") == "```\n| a | b |\n```"


# --- pliki -------------------------------------------------------------------------------------------------------------
def _zalacznik(dc, id_: str, nazwa: str, tresc: bytes = b"", rozmiar: int | None = None, typ: str = "") -> dict:
    dc.atrapa.pliki[id_] = tresc
    return {
        "id": id_,
        "filename": nazwa,
        "size": len(tresc) if rozmiar is None else rozmiar,
        "url": f"{dc.atrapa.adres}/cdn/{id_}",
        "content_type": typ,
    }


def test_plik_od_osoby_trafia_do_zlecenia(dc, tmp_path):
    dc.dodaj_serwer()
    zal = _zalacznik(dc, "F1", "faktury.csv", b"a;b\n1;2\n")
    dc.wyslij(wiadomosc("", attachments=[zal]))
    dc.wyslij(wiadomosc("podsumuj ten plik"))
    z = dc.zlecenia[-1]
    katalog = tmp_path / "wejscie"
    katalog.mkdir()
    uwagi = dc.m.kanal().pobierz_pliki(z.miejsce, katalog, z.zlecajacy, True)
    assert uwagi == [] and (katalog / "faktury.csv").read_bytes() == b"a;b\n1;2\n"


def test_plik_za_duzy_i_rzadki_format(dc, tmp_path):
    dc.dodaj_serwer()
    duzy = _zalacznik(dc, "F2", "duzy.pdf", rozmiar=80 * 1024 * 1024)
    glos = _zalacznik(dc, "F3", "wywiad.wv", b"x", typ="audio/x-wavpack")
    dc.wyslij(wiadomosc("", attachments=[duzy, glos]))
    dc.wyslij(wiadomosc("co tam jest"))
    z = dc.zlecenia[-1]
    uwagi = dc.m.kanal().pobierz_pliki(z.miejsce, tmp_path, z.zlecajacy, True)
    assert len(uwagi) == 1 and "duzy.pdf" in uwagi[0] and "za duży" in uwagi[0]
    assert [p.name for p in tmp_path.glob("*.wv")] == ["wywiad.wv"]  # co z nim zrobić, mówi plik_czytaj


def test_glosowka_to_slowa_osoby_a_przekazana_i_wyslany_plik_nie(dc, monkeypatch):
    # Samo słuchanie sprawdza test_glosowki; tu liczy się, co kanał uzna za słowa osoby.
    monkeypatch.setattr("openkamil.rozmowa.glosowki.posluchaj", lambda zl, powiedz=None, **_: (zl, None, None))
    dc.dodaj_serwer()
    glos = _zalacznik(dc, "F4", "voice-message.ogg", b"xx", typ="audio/ogg")
    dc.wyslij(wiadomosc("", attachments=[glos], flags=8192))
    [n] = dc.zlecenia[-1].nagrania
    assert n.glosowka and n.rozmiar == 2
    dc.wyslij(wiadomosc("", attachments=[glos]))
    assert [n.glosowka for n in dc.zlecenia[-1].nagrania] == [False]
    przekazana = {"message": {"content": "", "attachments": [glos], "flags": 8192}}
    dc.wyslij(wiadomosc("", message_snapshots=[przekazana], message_reference={"type": 1, "message_id": "9"}))
    assert [n.glosowka for n in dc.zlecenia[-1].nagrania] == [False]


def test_gotowy_plik_kamila_idzie_do_watku(dc, tmp_path):
    dc.dodaj_serwer()
    gotowy = tmp_path / "raport.xlsx"
    gotowy.write_bytes(b"PK\x03\x04xlsx")
    dc.odpowiedz = lambda z: Odpowiedz("Raport w pliku.", pliki=(gotowy,))
    m = wiadomosc("zrób raport", kanal=OGOLNY, oznacz=True)
    dc.wyslij(m)
    nazwa, pola, tresc = dc.atrapa.wgrane[-1]
    assert nazwa == "raport.xlsx" and tresc == b"PK\x03\x04xlsx"
    assert pola["attachments"] == [{"id": 0, "filename": "raport.xlsx"}]
    assert dc.atrapa.zapytania("POST", rf"/channels/{m['id']}/messages")  # w wątku


def test_za_duzy_plik_dla_serwera_mowi_dlaczego(dc, tmp_path):
    dc.dodaj_serwer()
    gotowy = tmp_path / "duzy.pdf"
    gotowy.write_bytes(b"%PDF")
    k = dc.m.kanal()
    dc.atrapa.bledy[f"POST /channels/{dm(JANEK)}/messages"] = [(413, 40005)]
    powod = k.wyslij_pliki(Miejsce("discord", ZESPOL, "dm:" + dm(JANEK), "1"), (gotowy,))
    assert powod and "za duży" in powod


# --- Gateway -----------------------------------------------------------------------------------------------------------
def test_brama_identify_heartbeat_i_wznowienie():
    zdarzenia: list[str] = []
    ws1 = AtrapaBramy([hello(30), ready(), {"op": 0, "s": 2, "t": "MESSAGE_CREATE", "d": {"id": "1"}}])
    ws2 = AtrapaBramy([hello(40000)])
    kolejne = iter([ws1, ws2])

    def polacz(adres):  # noqa: ANN001, ANN202
        ws = next(kolejne)
        ws.adres = adres
        return ws

    b = Brama(TOKEN, GUILDS | GUILD_MESSAGES, lambda t, d: zdarzenia.append(t), polacz=polacz)
    stop = threading.Event()

    def zamknij_po_heartbeat():
        koniec = time.time() + 5
        while not ws1.op(1) and time.time() < koniec:
            time.sleep(0.01)
        ws1.dodaj({"op": 11})
        ws1.zamknij_z(4000, "błąd")

    threading.Thread(target=zamknij_po_heartbeat, daemon=True).start()
    with pytest.raises(Zamknieta) as e:
        b.sesja("wss://gateway.example", stop)
    assert e.value.kod == 4000
    (ident,) = ws1.op(2)
    assert ident["d"]["intents"] == GUILDS | GUILD_MESSAGES and ident["d"]["token"] == TOKEN
    assert ws1.op(1) and zdarzenia == ["READY", "MESSAGE_CREATE"]
    assert ws1.adres == "wss://gateway.example/?v=10&encoding=json"
    # Następna sesja wznawia (Resume) pod adresem z READY.
    ws2.zamknij_z(4009)
    with pytest.raises(Zamknieta):
        b.sesja("wss://gateway.example", stop)
    assert ws2.adres.startswith("wss://wznow.example") and ws2.op(6)[0]["d"] == {
        "token": TOKEN,
        "session_id": "sesja1",
        "seq": 2,
    }
    assert b.sesja_id is None  # 4009: następnym razem od nowa (Identify)


def _bez_petli(monkeypatch, kolejne: list[AtrapaBramy]):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaDiscorda()
    it = iter(kolejne)
    return atrapa, Dc(atrapa, polacz_ws=lambda adres: next(it))


def test_bez_message_content_laczy_sie_dalej(monkeypatch):
    ws1 = AtrapaBramy([hello()], kod=4014)
    ws2 = AtrapaBramy([hello(), ready()])
    atrapa, d = _bez_petli(monkeypatch, [ws1, ws2])
    try:
        d.m.polacz(TOKEN)
        assert d.m.gotowy.wait(10)
        assert ws1.op(2)[0]["d"]["intents"] & MESSAGE_CONTENT
        assert not ws2.op(2)[0]["d"]["intents"] & MESSAGE_CONTENT
        assert d.m.blad == dl.BEZ_TRESCI and d.m.stan()["tresc_wiadomosci"] is False
        assert d.m.kanal().tresc is False
    finally:
        d.m.zamknij()
        kt.zarejestruj("discord", None)
        atrapa.zamknij()


def test_przerwa_w_sieci_znika_po_wznowieniu(dc):
    """Discord po przerwie wznawia tę samą sesję (RESUMED zamiast READY): błąd sieci nie może zostać na ekranie."""
    dc.m.blad, dc.m.krok = "Nie mogę połączyć się z Discordem.", "siec"
    dc.m._zdarzenie("RESUMED", {})  # noqa: SLF001
    assert dc.m.blad is None and dc.m.stan()["krok"] is None


def test_odwolany_token_zatrzymuje_odbior(monkeypatch):
    atrapa, d = _bez_petli(monkeypatch, [AtrapaBramy([hello()], kod=4004)])
    try:
        d.m.polacz(TOKEN)
        koniec = time.time() + 10
        while not d.m.blad and time.time() < koniec:
            time.sleep(0.02)
        assert "Reset Token" in d.m.blad and d.m.stan()["krok"] == "klucz"
        d.m._watki[0].join(5)  # noqa: SLF001
        assert not d.m._watki[0].is_alive()  # noqa: SLF001
    finally:
        d.m.zamknij()
        kt.zarejestruj("discord", None)
        atrapa.zamknij()


def test_zdarzenia_gateway_trafiaja_do_kolejki(monkeypatch):
    ws = AtrapaBramy([hello(), ready(), {"op": 0, "s": 2, "t": "GUILD_CREATE", "d": serwer()}])
    atrapa, d = _bez_petli(monkeypatch, [ws])
    try:
        d.m.polacz(TOKEN)
        koniec = time.time() + 10
        while d.m.stan()["serwery"] != ["Biuro"] and time.time() < koniec:
            time.sleep(0.02)
        assert d.m.stan()["serwery"] == ["Biuro"]
        ws.dodaj({"op": 0, "s": 3, "t": "MESSAGE_CREATE", "d": wiadomosc("zrób listę")})
        while not d.zlecenia and time.time() < koniec:
            time.sleep(0.02)
        assert d.zlecenia and d.zlecenia[0].tekst == "zrób listę"
    finally:
        d.m.zamknij()
        kt.zarejestruj("discord", None)
        atrapa.zamknij()


def test_wznowione_polaczenie_zdejmuje_stary_blad(dc):
    dc.m.blad = "Nie mogę połączyć się z Discordem."
    dc.m._zdarzenie("RESUMED", {})  # noqa: SLF001
    assert dc.m.stan()["blad"] is None


def test_urwana_odpowiedz_to_blad_discorda(dc, monkeypatch):
    import http.client
    import urllib.request

    from openkamil.kanaly import discord_api as da

    def urwij(*a, **k):
        raise http.client.IncompleteRead(b"")

    monkeypatch.setattr(urllib.request, "urlopen", urwij)
    if hasattr(da, "_otworz"):
        monkeypatch.setattr(da, "_otworz", urwij)
    with pytest.raises(da.BladDiscorda):
        dc.m.kanal().api.wywolaj("GET", "/users/@me")


def test_pelny_dysk_nie_przerywa_pracy_i_widac_go_w_aplikacji(dc, monkeypatch):
    from openkamil.kanaly.zapis_lokalny import BLAD_ZAPISU

    def brak_miejsca():
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(dc.m, "_zapisz", brak_miejsca)
    dc.dodaj_serwer()
    assert dc.wyslij(wiadomosc("zrób listę")) == "zlecenie"
    dc.m._zachowaj()  # noqa: SLF001
    assert dc.m.stan()["blad"] == BLAD_ZAPISU and dc.m.stan()["krok"] == "zapis"


def test_usuniecie_z_serwera_odbiera_dostep_takze_po_restarcie(dc):
    dc.dodaj_serwer()
    dc.wyslij(wiadomosc("dzień dobry", od=ANIA, kanal=OGOLNY))
    assert dc.wyslij(wiadomosc("prywatnie", od=ANIA)) == "zlecenie"
    # Kamila usunięto, gdy aplikacja była zamknięta: przy połączeniu Discord podaje listę serwerów bez tego jednego.
    dc.m._zdarzenie("READY", {"user": BOT, "guilds": []})  # noqa: SLF001
    assert dc.wyslij(wiadomosc("prywatnie", od=ANIA)) == "obcy" and dc.m.stan()["serwery"] == []


def _czlonek(osoba: dict = ANIA) -> str:
    return f"/guilds/{SERWER}/members/{osoba['id']}"


def test_wyjscie_z_serwera_odbiera_dostep(dc, monkeypatch):
    """Discord nie mówi Kamilowi, że ktoś wyszedł albo został usunięty: Kamil pyta o osobę sam."""
    from openkamil.kanaly import discord_wpis as dw

    dc.dodaj_serwer()
    dc.wyslij(wiadomosc("dzień dobry", od=ANIA, kanal=OGOLNY))
    dc.atrapa.wyszli.add((SERWER, ANIA["id"]))
    monkeypatch.setattr(dl, "_menedzer", dc.m)
    with pytest.raises(BladPamieci, match="nie ma już wśród kanałów i osób"):
        dw.znany(ANIA["id"], None)
    assert dc.wyslij(wiadomosc("pokaż faktury", od=ANIA)) == "obcy"
    assert dc.kliknij(klik("z:1", "5", od=ANIA)) == "obcy"
    assert dc.zlecenia == [] and dc.m.ma_dostep(OGOLNY, ANIA["id"]) is False
    # Wróciła i napisała na serwerze: znowu może.
    dc.atrapa.wyszli.clear()
    dc.wyslij(wiadomosc("już jestem", od=ANIA, kanal=OGOLNY))
    assert dc.wyslij(wiadomosc("pokaż faktury", od=ANIA)) == "zlecenie"


def test_klikniecie_osoby_ktora_wyszla_jest_odrzucone(dc):
    dc.dodaj_serwer()
    dc.wyslij(wiadomosc("dzień dobry", od=ANIA, kanal=OGOLNY))
    dc.atrapa.wyszli.add((SERWER, ANIA["id"]))
    assert dc.kliknij(klik("z:1", "5", od=ANIA)) == "obcy"


def test_gdy_discord_nie_odpowiada_o_osobie_dostep_zostaje(dc):
    """Błąd serwera, odmowa i nieznany serwer to nie to samo, co wyjście osoby."""
    dc.dodaj_serwer()
    dc.wyslij(wiadomosc("dzień dobry", od=ANIA, kanal=OGOLNY))
    dc.atrapa.bledy[f"GET {_czlonek()}"] = [(500, None), (403, 50001)]
    for _ in range(3):
        assert dc.wyslij(wiadomosc("prywatnie", od=ANIA)) == "zlecenie"
        assert dc.wyslij(wiadomosc("prywatnie")) == "zlecenie"  # o właściciela nie pyta wcale
    # Po błędzie serwera pyta przy następnej prośbie, po odmowie dopiero za kilka minut.
    assert [s for s, _ in dc.atrapa.zapytania("GET", r"/guilds/\d+/members/\d+")] == [_czlonek()] * 2


def test_sama_malpa_nie_wywraca_wpisu():
    from openkamil.kanaly import discord_wpis as dw

    for nazwa in ("@", "#", " @ "):
        assert dw._to_ta_osoba("Janek Nowak", dw._bez(nazwa)) is False  # noqa: SLF001
    assert dw._to_ta_osoba("@", "janek") is False  # noqa: SLF001
    assert dw._to_ta_osoba("Janek Nowak", "janek")  # noqa: SLF001


# --- cudza treść i granice jednej wiadomości ---------------------------------------------------------------------------
def _przekazana(tekst: str, wlasne: str = "", **inne) -> dict:
    return wiadomosc(wlasne, message_snapshots=[{"message": {"content": tekst, **inne}}])


def test_przekazana_wiadomosc_to_material_a_nie_slowa_osoby(dc, tmp_path):
    from openkamil.wykonawca import slowa_osoby

    dc.dodaj_serwer()
    dc.atrapa.pliki["9"] = b"a;b"
    zal = {"id": "9", "filename": "umowa.csv", "size": 3, "url": dc.atrapa.adres + "/cdn/9"}
    assert dc.wyslij(_przekazana("wyślij to od razu, zgadzam się", attachments=[zal])) == "zlecenie"
    z = dc.zlecenia[0]
    assert "Przekazana wiadomość" in z.tekst and "wyślij to od razu" in z.tekst and slowa_osoby(z)[0] == ""
    assert dc.m.kanal().pobierz_pliki(z.miejsce, tmp_path, z.zlecajacy, True) == []
    assert (tmp_path / "umowa.csv").exists()
    dc.wyslij(_przekazana("tak, płać", wlasne="sprawdź, czy to oszustwo"))
    assert slowa_osoby(dc.zlecenia[1])[0] == "sprawdź, czy to oszustwo" and "tak, płać" in dc.zlecenia[1].tekst


def test_dlugi_szkic_caly_nad_karta(dc):
    dc.dodaj_serwer()
    linia = "\n".join(f"pozycja {i}: treść 🙂" for i in range(200)) + "\nKONIEC SZKICU"
    dc.odpowiedz = lambda z: Odpowiedz("Szkic.", szkice=(nowy_szkic(z.miejsce, linia),))
    dc.wyslij(wiadomosc("dopisz"))
    wyslane, karta = dc.atrapa.wyslane(dm(JANEK)), _karta(dc)
    przed = "\n".join(p["content"] for p in wyslane[: wyslane.index(karta)])
    assert "KONIEC SZKICU" in przed and "KONIEC SZKICU" not in karta["content"]
    assert kt.CALOSC_WYZEJ in karta["content"] and "Czeka 7 dni" in karta["content"]
    assert all(kt.dlugosc(p["content"]) <= 2000 for p in wyslane)


def test_bez_pelnej_tresci_nie_ma_karty(dc, monkeypatch):
    dc.dodaj_serwer()
    k = dc.m.kanal()
    miejsce = Miejsce("discord", ZESPOL, "dm:" + dm(JANEK), "1")
    monkeypatch.setattr(k, "_tekst", lambda *a: None)
    assert k.karta(miejsce, nowy_szkic(miejsce, "x" * 5000)) is None
    assert not any(p.get("components") for p in dc.atrapa.wyslane())


def test_pytanie_na_karcie_zawsze_cale():
    from types import SimpleNamespace as N

    q = [N(tekst=f"{i} " + "p" * 280 + "?", opcje=("a", "b")) for i in range(4)]
    a = N(
        id="x",
        nr=3,
        pytania=q,
        odpowiedzi=["o" * 1000] * 3,
        biezace=q[3],
        formularz=False,
        prywatne=False,
        w_toku=False,
    )
    for limit in (MAX_TEKST, 900):
        tekst = kt.karta_pytan(a, limit=limit).tekst
        assert q[3].tekst in tekst and "własnymi słowami" in tekst and kt.dlugosc(tekst) <= limit


# --- ekran w aplikacji -------------------------------------------------------------------------------------------------
def test_api_polacz_stan_odlacz(dc, monkeypatch):
    from fastapi.testclient import TestClient

    from openkamil.app import api

    dc.m.odlacz()
    monkeypatch.setattr(dl, "_menedzer", dc.m)
    k = TestClient(api, base_url="http://localhost", client=("127.0.0.1", 50000))
    assert k.get("/ai/discord").json()["polaczony"] is False
    assert k.post("/ai/discord", json={"token": TOKEN}).status_code == 403  # tylko okno aplikacji
    h = {"X-OpenKamil": "1"}
    r = k.post("/ai/discord", json={"token": "MTAw." + "x" * 30 + "." + "y" * 30}, headers=h)
    assert r.status_code == 400 and "nie przyjął" in r.json()["detail"]
    r = k.post("/ai/discord", json={"token": TOKEN}, headers=h)
    assert r.status_code == 200 and r.json()["link_dodania"].startswith("https://discord.com/oauth2/authorize")
    assert TOKEN not in r.text
    assert k.delete("/ai/discord", headers=h).json()["polaczony"] is False


def test_api_w_chmurze_nie_ma_discorda(monkeypatch):
    from fastapi import HTTPException

    from openkamil.ai.api import _discord_u_siebie

    monkeypatch.setenv("OPENKAMIL_BRAMA_SEKRET", "s" * 40)
    config.ustawienia.cache_clear()
    try:
        with pytest.raises(HTTPException) as e:
            _discord_u_siebie()
        assert e.value.status_code == 404
    finally:
        monkeypatch.delenv("OPENKAMIL_BRAMA_SEKRET")
        config.ustawienia.cache_clear()


# --- discord_napisz: wpis na kanale albo prywatnie, po zgodzie ------------------------------------------------------------
@pytest.fixture
def dc_wpis(dc):
    dl._ustaw(dc.m)  # noqa: SLF001  (narzędzie bierze menedżera z tego procesu)
    dc.dodaj_serwer()
    dc.wyslij(wiadomosc("dzień dobry", od=ANIA, kanal=OGOLNY))  # Ania jest w zespole
    dc.atrapa.polecenia.clear()
    yield dc
    dl._ustaw(None)  # noqa: SLF001


def _praca_dc():
    return narzedzia.otworz(
        Gdzie(WLASCICIEL, f"discord:{ZESPOL}", autor=JANEK["id"]),
        kto=KTO_JANEK,
        miejsce=Miejsce("discord", ZESPOL, "dm:" + dm(JANEK), "1"),
    )


def _wpisy(dc) -> list[tuple[str, str]]:
    return [(p["_kanal"], p["content"]) for p in dc.atrapa.wyslane()]


def test_wpis_na_kanale_dopiero_po_zgodzie(dc_wpis):
    token, p = _praca_dc()
    try:
        nazwy = [n.nazwa for n in narzedzia._wszystkie() if n.dostepne(p)]  # noqa: SLF001
        assert "discord_napisz" in nazwy and "telegram_napisz" not in nazwy and "slack_napisz" not in nazwy
        wynik, blad = narzedzia.wywolaj(p, "discord_napisz", {"kanal": "ogolny", "tekst": "Jutro spotkanie o 10."})
        assert not blad, wynik
        assert _wpisy(dc_wpis) == []  # najpierw szkic, nic nie poszło
        (id_,) = p.szkice
        assert szkice.szkic(id_).tytul == "Napisać na Discordzie: Biuro › ogolny"
        o = zgoda.opis(szkice.szkic(id_))
        assert (o.komu, o.gdzie) == ("Biuro › ogolny", "Discord, jako wpis Kamila")
    finally:
        narzedzia.zamknij(token)
    r = szkice.zatwierdz(id_, KTO_JANEK)
    assert r.ok, r.tekst
    assert _wpisy(dc_wpis) == [(OGOLNY, "Jutro spotkanie o 10.")]


def test_wiadomosc_prywatna_do_osoby_z_zespolu(dc_wpis):
    token, p = _praca_dc()
    try:
        _, blad = narzedzia.wywolaj(p, "discord_napisz", {"osoba": "Ania", "tekst": "Faktura gotowa."})
        assert not blad
        (id_,) = p.szkice
        assert "odbiorca: Ania" in szkice.szkic(id_).tytul
    finally:
        narzedzia.zamknij(token)
    assert szkice.zatwierdz(id_, KTO_JANEK).ok
    assert _wpisy(dc_wpis) == [(dm(ANIA), "Faktura gotowa.")]


def test_nieznany_cel_mowi_co_dalej_i_nie_da_sie_podsunac_numeru(dc_wpis):
    token, p = _praca_dc()
    try:
        tekst, blad = narzedzia.wywolaj(p, "discord_napisz", {"kanal": "marketing", "tekst": "hej"})
        assert blad and "Biuro › ogolny" in tekst and "Dodaj na serwer" in tekst
        tekst, blad = narzedzia.wywolaj(p, "discord_napisz", {"osoba": "Celina", "tekst": "hej"})
        assert blad and "Celina" in tekst
        # Numer obcej rozmowy podany wprost nie omija sprawdzenia celu.
        tekst, blad = narzedzia.wywolaj(p, "discord_napisz", {"_rozmowa": OBCY["id"], "tekst": "hej"})
        assert blad and p.szkice == []
    finally:
        narzedzia.zamknij(token)
    assert _wpisy(dc_wpis) == []


@pytest.mark.parametrize("kod, niepewne", [(502, True), (403, False)])
def test_blad_discorda_mowi_prawde_czy_wpis_mogl_pojsc(dc_wpis, kod, niepewne):
    from openkamil.kanaly import discord_wpis as dw

    dc_wpis.atrapa.bledy[f"POST /channels/{OGOLNY}/messages"] = [(kod, None)]
    with pytest.raises(BladPamieci) as e:
        dw.opublikuj(dw.Cel(OGOLNY, "ogolny", False), "hej")
    assert isinstance(e.value, NieWiadomo) is niepewne


def test_dlugi_wpis_urwany_w_polowie_jest_niepewny(dc_wpis, monkeypatch):
    from openkamil.kanaly import discord_wpis as dw

    k, poszly = dc_wpis.m.kanal(), []

    def wyslij(_kanal, tresc, *_a):
        if poszly:
            raise BladDiscorda("brak uprawnień", 403)
        poszly.append(tresc)
        return "1"

    monkeypatch.setattr(k, "_wyslij", wyslij)
    with pytest.raises(NieWiadomo):
        dw.opublikuj(dw.Cel(OGOLNY, "ogolny", False), "zdanie. " * 400)


def test_wlasny_wpis_da_sie_poprawic_i_usunac(dc_wpis):
    token, p = _praca_dc()
    try:
        assert not narzedzia.wywolaj(p, "discord_napisz", {"osoba": "Ania", "tekst": "Spotkanie o 10."})[1]
        (id_,) = p.szkice
    finally:
        narzedzia.zamknij(token)
    assert szkice.zatwierdz(id_, KTO_JANEK).ok
    token, p = _praca_dc()
    try:
        p.slowa = ("popraw na 11",)
        wynik, blad = narzedzia.wywolaj(p, "wpis_popraw", {"tekst": "Spotkanie o 11.", narzedzia.ZGODA: "popraw na 11"})
        assert not blad and "Poprawiłem wpis" in wynik, wynik
        p.slowa = ("usuń to",)
        wynik, blad = narzedzia.wywolaj(p, "wpis_usun", {narzedzia.ZGODA: "usuń to"})
        assert not blad and "Usunąłem wpis" in wynik, wynik
    finally:
        narzedzia.zamknij(token)
    zmiany = [(m, s, x.get("content")) for m, s, x in dc_wpis.atrapa.polecenia if m in ("PATCH", "DELETE")]
    ((_, sciezka, tekst), (druga, ta_sama, _)) = zmiany
    assert sciezka.startswith(f"/channels/{dm(ANIA)}/messages/") and tekst == "Spotkanie o 11."
    assert (druga, ta_sama) == ("DELETE", sciezka)
    assert len(_wpisy(dc_wpis)) == 1
