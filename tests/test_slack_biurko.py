"""Biurko: zakładka główna Kamila w Slacku (biurko.py, kanaly/slack_biurko.py).

Slacka udaje lokalny serwer HTTP (atrapa), otwarcia i kliknięcia idą prawdziwą ścieżką Bolt. Kliknięcie w zakładce ma
`container.type == "view"` i nie ma w nim rozmowy ani wiadomości.
"""

import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from slack_bolt.request import BoltRequest
from slack_sdk import WebClient

from openkamil import (
    biurko,
    biurko_start,
    config,
    pytania,
    rutyny,
    spotkania_okno,
    szkice,
    uwaga,
    zadania_start,
    zbieranie,
    zespol,
    zgoda,
)
from openkamil.__main__ import migruj
from openkamil.bot import utworz_bota
from openkamil.db import sesja
from openkamil.db.modele import Meta, OdpowiedzZbierania, RundaZbierania, Zbieranie, ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.kanaly import slack as kanal_slacka
from openkamil.kanaly import slack_biurko, slack_odebrane, slack_wpis, slack_zbieranie
from openkamil.pliki_oddane import oddane
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rutyny import slack_rutyn
from openkamil.rutyny.pora import Pora
from openkamil.zespol_prosby import przekaz

from .atrapa_slacka import ANIA, BARTEK, ZESPOL, AtrapaSlacka
from .test_zgoda import Slack, linie, nowy_szkic, przyciski

KTO_ANIA, KTO_BARTEK = f"slack:{ZESPOL}:{ANIA}", f"slack:{ZESPOL}:{BARTEK}"
REPO = Path(__file__).resolve().parents[1]
STARTY = REPO / "web/aplikacja/src"
POLSKIE = re.compile(r"[ąćęłńóśźż]", re.I)


class Bot(Slack):
    def __init__(self, atrapa: AtrapaSlacka):
        super().__init__(atrapa)
        self.wynik = "Zrobione."

    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        return self.wynik

    def otworz(self, kto: str = ANIA, tab: str = "home") -> None:
        e = {"type": "app_home_opened", "user": kto, "channel": f"D{kto}", "tab": tab, "event_ts": "1.0"}
        body = {"type": "event_callback", "team_id": ZESPOL, "event_id": f"Ev{time.time()}", "event": e}
        r = self.app.dispatch(BoltRequest(body=json.dumps(body), headers={"content-type": ["application/json"]}))
        assert r.status == 200, r.body

    def klik(self, akcja: str, wartosc: object, kto: str = ANIA) -> None:
        """Przycisk w zakładce głównej."""
        self.interakcja(
            {
                "type": "block_actions",
                "team": {"id": ZESPOL},
                "user": {"id": kto, "team_id": ZESPOL},
                "trigger_id": "123.456.abc",
                "container": {"type": "view", "view_id": "V1"},
                "view": {"id": "V1", "type": "home"},
                "actions": [{"action_id": akcja, "block_id": "b", "value": str(wartosc), "type": "button"}],
            }
        )

    def widoki(self, kto: str = ANIA) -> list[list[dict]]:
        w = [a for a in self.wywolania("views.publish") if a["user_id"] == kto]
        return [(json.loads(a["view"]) if isinstance(a["view"], str) else a["view"])["blocks"] for a in w]

    def widok(self, kto: str = ANIA) -> list[dict]:
        return self.widoki(kto)[-1]


def napis(bloki: list[dict]) -> str:
    return json.dumps(bloki, ensure_ascii=False)


def naglowki(bloki: list[dict]) -> list[str]:
    return [b["text"]["text"] for b in bloki if b["type"] == "header"]


def guziki(bloki: list[dict]) -> list[tuple[str, str]]:
    w_sekcjach = [b["accessory"] for b in bloki if b.get("accessory")]
    return [(g["action_id"], g.get("value", "")) for g in [*przyciski(bloki), *w_sekcjach]]


@pytest.fixture(autouse=True)
def swiezy_proces(monkeypatch):
    monkeypatch.setattr(zespol, "_zespol", None)
    monkeypatch.setattr(slack_wpis, "_klienci", {})
    monkeypatch.setattr(slack_wpis, "_ostatni", None)
    slack_biurko.zapomnij()
    for x in (biurko._PLIKI, pytania._ankiety, uwaga._prosby):
        x.clear()
    yield
    slack_biurko.zapomnij()
    for x in (biurko._PLIKI, pytania._ankiety, uwaga._prosby):
        x.clear()


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-test")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaSlacka()
    b = Bot(atrapa)
    b.app = utworz_bota(
        config.ustawienia(),
        wykonawca=lambda z: b.wykonawca(z),
        uruchom=lambda f: f(),
        client=WebClient(token="xoxb-test", base_url=atrapa.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    zespol.zespol().zapamietaj("slack", ZESPOL, ANIA)
    zespol.zespol().ustaw_wlasciciela("slack", ZESPOL, ANIA)
    yield b
    atrapa.shutdown()
    atrapa.server_close()


def zlecenie(tekst: str, stan: str = "czeka", kto: str = ANIA, watek: str = "5.1", **pola) -> int:
    """Wiersz kolejki, jak po wiadomości osoby w rozmowie prywatnej."""
    dane = {
        "miejsce": {"kanal": "slack", "zespol": ZESPOL, "rozmowa": "DUANIA", "watek": watek},
        "zlecajacy": kto,
        "tekst": tekst,
        "historia": [],
        "prywatna": True,
        **pola.pop("dane", {}),
    }
    teraz = datetime.now(UTC)
    w = ZlecenieWKolejce(
        stan=stan,
        zrodlo=pola.pop("zrodlo", "rozmowa"),
        kanal="slack",
        zespol=ZESPOL,
        rozmowa=pola.pop("rozmowa", "DUANIA"),
        watek=watek,
        wiadomosc=watek,
        zlecajacy=kto,
        dane=json.dumps(dane, ensure_ascii=False),
        zaczeto=None if stan == "czeka" else teraz - timedelta(minutes=2),
        zakonczono=teraz if stan in ("gotowe", "przerwane") else None,
        **pola,
    )
    with sesja() as s:
        s.add(w)
        s.flush()
        return w.id


def stan(id_: int) -> str:
    with sesja() as s:
        return s.get(ZlecenieWKolejce, id_).stan


def stale(nazwa: str = "Raport sprzedaży", kto: str = ANIA, **pola) -> int:
    return rutyny.zaloz(
        wlasciciel=kto,
        gdzie=_gdzie(kto),
        tresc="zrób raport",
        nazwa=nazwa,
        pora=pola.pop("pora", Pora("codziennie", 9)),
        strefa="Europe/Warsaw",
        **pola,
    )


def _gdzie(kto: str) -> rutyny.Gdzie:
    return rutyny.Gdzie("slack", ZESPOL, f"D{kto}", True)


def pusc_czas(kto: str = ANIA) -> None:
    """Minęło dość czasu od ostatniej publikacji i liczenia."""
    o = slack_biurko._osoba(ZESPOL, kto)
    o.opublikowano = o.policzono = -1e9


# --- otwarcie ----------------------------------------------------------------------------------------------------
def test_nowa_osoba_widzi_od_czego_zaczac_i_cztery_gotowe_zadania(bot):
    bot.otworz()
    (w,) = bot.widoki()
    assert naglowki(w) == ["Od czego zaczniemy?", "Gotowi specjaliści"]
    akcje = [a for a, _ in guziki(w)]
    for swoja in (slack_biurko.AKCJA_USTAWIENIA, slack_biurko.AKCJA_ZAPROS):
        assert akcje.count(swoja) == 1
        akcje.remove(swoja)
    assert akcje[:4] == [slack_biurko.AKCJA_ZLEC] * 4
    assert all(a.startswith(slack_biurko.AKCJA_WLACZ) for a in akcje[4:])
    assert "Nic nie czeka" not in napis(w)
    assert bot.wywolania("chat.postMessage") == []  # samo otwarcie zakładki do nikogo nie pisze


def test_zakladka_wiadomosci_dalej_wita_i_nie_rusza_biurka(bot):
    bot.otworz(tab="messages")
    assert bot.widoki() == [] and len(bot.wywolania("chat.postMessage")) == 1


@pytest.mark.parametrize("typ", ["channel_left", "group_left"])
def test_wlasna_aplikacja_slacka_przyjmuje_wyjscie_z_kanalu(bot, monkeypatch, typ):
    """Nieobsłużone zdarzenie Bolt zostawia bez potwierdzenia, więc Slack wysyłałby je w kółko."""
    wyszedl, odebrane = [], threading.Event()

    def zapisz(zespol, event, bot=""):
        wyszedl.append((zespol, event["type"]))
        odebrane.set()

    monkeypatch.setattr(slack_odebrane, "wyszedl", zapisz)
    body = {
        "type": "event_callback",
        "team_id": ZESPOL,
        "event_id": "Ev1",
        "event": {"type": typ, "channel": "C0FIRMA"},
    }
    r = bot.app.dispatch(BoltRequest(body=json.dumps(body), headers={"content-type": ["application/json"]}))
    assert r.status == 200, r.body
    assert odebrane.wait(5) and wyszedl == [(ZESPOL, typ)]  # Bolt robi to w osobnym wątku


def test_slack_bez_zakladki_glownej_milknie_a_reszta_dziala(bot):
    bot.atrapa.bledy["views.publish"] = "not_enabled"
    bot.otworz()
    ile = len(bot.wywolania("views.publish"))
    pusc_czas()
    nowy_szkic()
    assert slack_biurko.tik() == 0 and len(bot.wywolania("views.publish")) == ile
    bot.wyslij("cześć, zrób raport")
    assert [z.tekst for z in bot.zlecenia] == ["cześć, zrób raport"]
    del bot.atrapa.bledy["views.publish"]  # ktoś włączył zakładkę: pierwsze otwarcie już działa
    bot.otworz()
    assert "Czeka na Ciebie" in naglowki(bot.widok())


# --- zgoda ---------------------------------------------------------------------------------------------------------
def test_zatwierdz_na_biurku_robi_raz_zamyka_karte_w_rozmowie_i_pokazuje_wynik(bot):
    id_ = nowy_szkic()
    zgoda.zapamietaj_karte(id_, "DUANIA", "7.7")
    bot.otworz()
    w = bot.widok()
    assert naglowki(w)[0] == "Czeka na Ciebie" and "pierwsza linia" in napis(w)
    assert (kanal_slacka.AKCJA_ZATWIERDZ, str(id_)) in guziki(w)
    bot.klik(kanal_slacka.AKCJA_ZATWIERDZ, id_)
    assert linie() == ["pierwsza linia"]
    (karta,) = bot.wywolania("chat.update")
    assert (karta["channel"], karta["ts"]) == ("DUANIA", "7.7") and kanal_slacka.AKCJA_ZATWIERDZ not in str(karta)
    w = bot.widok()
    assert "Zrobione" in napis(w[:1]) and (kanal_slacka.AKCJA_ZATWIERDZ, str(id_)) not in guziki(w)
    bot.klik(kanal_slacka.AKCJA_ZATWIERDZ, id_)  # drugie kliknięcie w stary widok
    assert linie() == ["pierwsza linia"]
    assert all(a.get("channel") for m, a in bot.atrapa.wywolania if m.startswith("chat."))


def test_odrzuc_na_biurku_niczego_nie_robi(bot):
    id_ = nowy_szkic()
    bot.otworz()
    bot.klik(kanal_slacka.AKCJA_ODRZUC, id_)
    assert linie() == [] and szkice.szkic(id_).stan == szkice.ODRZUCONY
    assert guziki(bot.widok()) and "Czeka na Ciebie" not in naglowki(bot.widok())


def test_cudzy_klik_nie_zatwierdza(bot):
    id_ = nowy_szkic()
    bot.klik(kanal_slacka.AKCJA_ZATWIERDZ, id_, BARTEK)
    assert linie() == [] and szkice.szkic(id_).stan == szkice.CZEKA
    w = bot.widok(BARTEK)
    assert "pierwsza linia" not in napis(w) and w[0]["type"] == "section"  # odpowiedź na jego Biurku, bez treści


def test_dlugi_szkic_czyta_sie_w_rozmowie_zanim_da_sie_zatwierdzic(bot):
    id_ = nowy_szkic("początek " + "bardzo długa treść " * 60 + "KONIEC")
    zgoda.zapamietaj_karte(id_, "DUANIA", "7.7")
    bot.otworz()
    w = bot.widok()
    assert "KONIEC" not in napis(w) and (kanal_slacka.AKCJA_ZATWIERDZ, str(id_)) not in guziki(w)
    assert "/client/T1/DUANIA|Przeczytaj całość i zdecyduj" in napis(w)


# --- pytania od innych osób -----------------------------------------------------------------------------------------
def zapytani(opcje=("Tak", "Nie"), rutyna: int = 900, pyta: str = ANIA, osoby=(BARTEK,), **pola) -> list[int]:
    """Ania pyta przez Kamila; pytanie już doszło do rozmów prywatnych."""
    teraz, kto = datetime.now(UTC), f"slack:{ZESPOL}:{pyta}"
    with sesja() as s:
        z = Zbieranie(rutyna=rutyna, kto=kto, pyta=kto, kanal="slack", zespol=ZESPOL, pytanie="Kto będzie w piątek?")
        z.opcje, z.osoby, z.minuty, z.przypomnien, z.cel = json.dumps(opcje), "[]", 60, 1, "{}"
        s.add(z)
        s.flush()
        r = RundaZbierania(zbieranie=z.id, poczatek=teraz, termin=teraz + timedelta(hours=1), **pola)
        s.add(r)
        s.flush()
        wiersze = [
            OdpowiedzZbierania(
                runda=r.id, zespol=ZESPOL, osoba=o, imie=o, stan=zbieranie.CZEKA, rozmowa=f"DU{o}", wiadomosc="8.8"
            )
            for o in osoby
        ]
        s.add_all(wiersze)
        s.flush()
        return [w.id for w in wiersze]


def odpowiedz(id_: int) -> tuple[str, str | None]:
    with sesja() as s:
        o = s.get(OdpowiedzZbierania, id_)
        return o.stan, o.wybor


def test_pytanie_od_innej_osoby_czeka_na_biurku_i_da_sie_na_nie_odpowiedziec(bot):
    (id_,) = zapytani()
    bot.otworz(BARTEK)
    w = bot.widok(BARTEK)
    assert naglowki(w)[0] == "Czeka na Ciebie"
    assert "Kto będzie w piątek?" in napis(w) and f"<@{ANIA}> pyta przez Kamila" in napis(w)
    assert "p88|Odpowiedz własnymi słowami" in napis(w) or f"DU{BARTEK}|Odpowiedz własnymi słowami" in napis(w)
    assert "w tym wątku" not in napis(w)  # w zakładce nie ma wątku
    bot.otworz(ANIA)
    assert "Kto będzie w piątek?" not in napis(bot.widok(ANIA))  # to nie do niej

    bot.klik(f"{slack_zbieranie.OPCJA}_1", f"{id_}:1", ANIA)
    assert odpowiedz(id_) == (zbieranie.CZEKA, None)  # cudzy klik nic nie zapisuje
    assert "To pytanie jest do innej osoby." in napis(bot.widok(ANIA)[:1])

    bot.klik(f"{slack_zbieranie.OPCJA}_1", f"{id_}:1", BARTEK)
    assert odpowiedz(id_) == (zbieranie.ODPOWIEDZ, "Nie")
    w = bot.widok(BARTEK)
    assert "Zapisałem Twoją odpowiedź" in napis(w[:1]) and "Kto będzie w piątek?" not in napis(w)
    (karta,) = bot.wywolania("chat.update")  # pytanie w rozmowie pokazuje tę samą odpowiedź
    assert karta["ts"] == "8.8" and "Twoja odpowiedź" in str(karta["blocks"])
    assert bot.wywolania("chat.postEphemeral") == []


def test_nie_przypominaj_i_nie_odpowiem_na_biurku(bot):
    (id_,) = zapytani()
    bot.otworz(BARTEK)
    bot.klik(slack_zbieranie.CICHO, id_, BARTEK)
    w = bot.widok(BARTEK)
    assert "nie będę o tym przypominać" in napis(w[:1]) and "Kto będzie w piątek?" in napis(w)
    assert (slack_zbieranie.CICHO, str(id_)) not in guziki(w)
    bot.klik(slack_zbieranie.ODMOW, id_, BARTEK)
    assert odpowiedz(id_)[0] == zbieranie.ODMOWA and "Kto będzie w piątek?" not in napis(bot.widok(BARTEK))


def test_zamkniete_i_odwolane_pytanie_schodzi_z_biurka(bot):
    zapytani(zamknieta=datetime.now(UTC))
    bot.otworz(BARTEK)
    assert "Kto będzie w piątek?" not in napis(bot.widok(BARTEK))


def test_biurko_odswieza_sie_po_odpowiedzi_napisanej_w_rozmowie(bot):
    a, _ = zapytani(rutyna=stale(), osoby=(BARTEK, "UOLA"))
    bot.otworz(BARTEK)
    bot.otworz(ANIA)
    assert "Mam odpowiedź od 0 z 2 osób." in napis(bot.widok(ANIA))
    assert "Mam odpowiedź" not in napis(bot.widok(BARTEK))
    zbieranie.zapisz_slowa(a, ZESPOL, BARTEK, "9.9", "Będę po 10")
    for kto in (ANIA, BARTEK):
        pusc_czas(kto)
    assert slack_biurko.tik() == 2
    assert "Mam odpowiedź od 1 z 2 osób." in napis(bot.widok(ANIA)) and "Będę po 10" not in napis(bot.widok(ANIA))
    assert "Kto będzie w piątek?" not in napis(bot.widok(BARTEK))


# --- praca, kolejka, stałe zadania ---------------------------------------------------------------------------------
def test_praca_z_zatrzymaj_i_kolejka(bot):
    a = zlecenie("Zrób zestawienie faktur", "pracuje", watek="5.1")
    b = zlecenie("Napisz ofertę", watek="5.2")
    bot.otworz()
    w = bot.widok()
    assert naglowki(w)[0] == "Teraz robię"
    t = napis(w)
    assert t.index("Zrób zestawienie faktur") < t.index("Napisz ofertę") and "czeka w kolejce" in t
    assert {(kanal_slacka.AKCJA_ZATRZYMAJ, str(x)) for x in (a, b)} <= set(guziki(w))
    bot.klik(kanal_slacka.AKCJA_ZATRZYMAJ, b)
    assert stan(b) == "zatrzymane" and "Napisz ofertę" not in napis(bot.widok()[2:])


def test_kanal_zostaje_klikalny_a_nazwa_narzedzia_znika(bot):
    tytul = "Wyślij na kanał <#C0123ABCD> (slack_napisz) plan"
    for i, st in enumerate(("pracuje", "przerwane", "gotowe")):
        zlecenie(tytul, st, watek=f"5.{i + 1}")
    stale(nazwa=tytul)
    bot.otworz()
    t = napis(bot.widok())
    assert t.count("Wyślij na kanał <#C0123ABCD> plan") == 4 and "slack_napisz" not in t


def test_przerwane_wraca_do_pracy_z_biurka(bot):
    id_ = zlecenie("Zrób raport", "przerwane")
    bot.otworz()
    assert (kanal_slacka.AKCJA_DOKONCZ, str(id_)) in guziki(bot.widok())
    bot.klik(kanal_slacka.AKCJA_DOKONCZ, id_)
    assert stan(id_) == "czeka" and (kanal_slacka.AKCJA_DOKONCZ, str(id_)) not in guziki(bot.widok())


def test_stale_zadanie_wstrzymuje_sie_i_wznawia(bot):
    id_ = stale()
    bot.otworz()
    assert "Raport sprzedaży" in napis(bot.widok()) and "Stałe zadania" in naglowki(bot.widok())
    bot.klik(slack_rutyn.AKCJA_WSTRZYMAJ, id_)
    assert not rutyny.jedna(id_)["aktywna"] and (slack_rutyn.AKCJA_WZNOW, str(id_)) in guziki(bot.widok())
    bot.klik(slack_rutyn.AKCJA_WZNOW, id_)
    assert rutyny.jedna(id_)["aktywna"]
    bot.klik(slack_rutyn.AKCJA_WSTRZYMAJ, id_, BARTEK)
    assert rutyny.jedna(id_)["aktywna"]


def test_wznowienie_po_terminie_mowi_co_dalej(bot, monkeypatch):
    id_ = stale()

    def minelo(*_a):
        raise ValueError(rutyny.MINELO)

    monkeypatch.setitem(slack_rutyn._ZMIANY, slack_rutyn.AKCJA_WZNOW, (minelo, "x"))
    bot.klik(slack_rutyn.AKCJA_WZNOW, id_)
    assert "ustaw nowy" in napis(bot.widok()[:1])


# --- dzisiejsze wyniki ---------------------------------------------------------------------------------------------
def test_dzisiejszy_wynik_z_plikiem_i_linkiem_bez_wczorajszego(bot):
    zlecenie("Zrób tabelę faktur", "gotowe", watek="5.1")
    stary = zlecenie("Stara sprawa", "gotowe", watek="5.0")
    with sesja() as s:
        s.get(ZlecenieWKolejce, stary).zakonczono = datetime.now(UTC) - timedelta(days=2)
    from openkamil.pliki_oddane import _korzen

    f = _korzen() / "z1" / "faktury.xlsx"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    oddane(Miejsce("slack", ZESPOL, "DUANIA", "5.1"), [f])
    bot.otworz()
    t = napis(bot.widok())
    assert "Dzisiaj gotowe" in t and "faktury.xlsx" in t and "Stara sprawa" not in t
    assert "https://app.slack.com/client/T1/DUANIA|Zrób tabelę faktur" in t


def test_link_do_watku_gdy_slack_poda_adres(bot, monkeypatch):
    slack_biurko._adresy[ZESPOL] = "https://firma.slack.com/"
    zlecenie("Zrób tabelę", "gotowe", watek="1700000000.000100")
    bot.otworz()
    assert "https://firma.slack.com/archives/DUANIA/p1700000000000100?thread_ts=1700000000.000100&cid=DUANIA" in napis(
        bot.widok()
    )


def test_wynik_stalego_zadania_prowadzi_do_wiadomosci(bot):
    id_ = stale()
    zlecenie("zrób raport", "gotowe", watek="", zrodlo="rutyna", rutyna_id=id_)
    with sesja() as s:
        s.add(
            ZdarzenieRozmowy(
                kanal="slack",
                zespol=ZESPOL,
                rozmowa="DUANIA",
                watek="8.8",
                wiadomosc="8.8",
                rodzaj="wiadomosc",
                od_kamila=True,
                tekst="Raport",
                zapisano=datetime.now(UTC) - timedelta(seconds=30),
            )
        )
    b = biurko.zbierz(biurko.kto("slack", ZESPOL, ANIA), "Europe/Warsaw")
    assert [(g.tytul, g.gdzie) for g in b.gotowe] == [("Raport sprzedaży", biurko.Gdzie("DUANIA", "8.8", "8.8"))]


# --- pytania i pomoc -----------------------------------------------------------------------------------------------
def test_pytanie_i_prosba_o_pomoc_prowadza_do_rozmowy(bot):
    a = pytania.zapisz((pytania.Pytanie("Za który miesiąc?", ("maj", "czerwiec")),), KTO_ANIA, ANIA)
    a.miejsce, a.wiadomosc = Miejsce("slack", ZESPOL, "DUANIA", "5.1"), "5.3"
    p = uwaga.mozliwosc("Kalendarz", "Połącz kalendarz", KTO_ANIA, ANIA)
    p.miejsce, p.wiadomosc = Miejsce("slack", ZESPOL, "DUANIA", "5.1"), "5.4"
    bot.otworz()
    t = napis(bot.widok())
    assert "Mam pytanie" in t and "Za który miesiąc?" in t and "Odpowiedz w rozmowie" in t
    assert "Potrzebuję Twojej pomocy" in t and "Kalendarz" in t
    bot.otworz(BARTEK)
    assert "Za który miesiąc?" not in napis(bot.widok(BARTEK))


# --- gotowe zadania ------------------------------------------------------------------------------------------------
def test_zlec_otwiera_watek_i_oddaje_wynik_a_dwa_klikniecia_to_jedno_zadanie(bot):
    bot.otworz()
    bot.klik(slack_biurko.AKCJA_ZLEC, "przepisy")
    bot.klik(slack_biurko.AKCJA_ZLEC, "przepisy")
    (z,) = bot.zlecenia
    assert z.tekst == zadania_start.PL["przepisy"][2] and z.zlecajacy == ANIA and z.prywatna
    nota, wynik = bot.wywolania("chat.postMessage")
    assert nota["channel"] == "DUANIA" and nota["text"].startswith("Twoje zlecenie: ") and not nota.get("thread_ts")
    assert wynik["text"] == "Zrobione." and wynik["thread_ts"] == z.miejsce.watek
    assert "już zlecone" in napis(bot.widok()[:1])


def test_zlec_kliknieciem_z_dwoch_urzadzen_naraz_rusza_raz(bot):
    bot.otworz()
    watki = [threading.Thread(target=bot.klik, args=(slack_biurko.AKCJA_ZLEC, "wolne")) for _ in range(4)]
    for w in watki:
        w.start()
    for w in watki:
        w.join(20)
    assert len(bot.zlecenia) == 1


def test_polecenie_z_przycisku_nie_jest_slowami_osoby(bot):
    bot.klik(slack_biurko.AKCJA_ZLEC, "wolne")
    assert bot.zlecenia[0].tekst_programu


def test_slack_nie_odpowiada_przy_zleceniu_mozna_kliknac_jeszcze_raz(bot):
    bot.atrapa.bledy["chat.postMessage"] = "internal_error"
    bot.klik(slack_biurko.AKCJA_ZLEC, "wolne")
    assert bot.zlecenia == [] and "Kliknij jeszcze raz" in napis(bot.widok()[:1])
    del bot.atrapa.bledy["chat.postMessage"]
    bot.klik(slack_biurko.AKCJA_ZLEC, "wolne")
    assert len(bot.zlecenia) == 1


def test_zadanie_ktorego_juz_nie_ma_na_liscie(bot):
    bot.klik(slack_biurko.AKCJA_ZLEC, "przeglad")  # poczta niepodłączona
    assert bot.zlecenia == [] and "już nie ma na liście" in napis(bot.widok()[:1])


# --- osoba spoza konta AI ------------------------------------------------------------------------------------------
def test_osoba_spoza_konta_widzi_tylko_swoje(bot, monkeypatch):
    nowy_szkic("tajna linia Ani")
    zlecenie("Pensje zarządu", "pracuje", watek="5.1")
    zlecenie("Umowa z klientem", "gotowe", watek="5.2")
    zlecenie("Przerwana sprawa Ani", "przerwane", watek="5.3")
    stale("Raport Ani")
    stale("Zadanie Bartka", BARTEK)
    zlecenie("Zestawienie Bartka", "pracuje", watek="6.1", rozmowa="DUBARTEK", dane={"od_innej": BARTEK})
    przekaz(Zlecenie(Miejsce("slack", ZESPOL, "DUBARTEK", "6.2"), BARTEK, "zrób plan szkoleń", [], True), ANIA)
    bot.otworz(BARTEK)
    t = napis(bot.widok(BARTEK))
    for cudze in ("tajna linia", "Pensje", "Umowa z klientem", "Przerwana sprawa", "Raport Ani"):
        assert cudze not in t
    assert "Zadanie Bartka" in t and "Zestawienie Bartka" in t
    assert "zrób plan szkoleń" in t and "Czeka na zgodę" in naglowki(bot.widok(BARTEK))
    assert kanal_slacka.AKCJA_ZATRZYMAJ not in dict(guziki(bot.widok(BARTEK)))  # zadanie idzie na koncie Ani
    bot.otworz()
    ania = napis(bot.widok())
    assert "zrób plan szkoleń" in ania and "Zadanie Bartka" not in ania and "dla <@UBARTEK>" in ania


@pytest.mark.parametrize("pola", [{"prywatna": True}, {"prywatna": False, "zamknieta": True}])
def test_wlasciciel_nie_widzi_nazw_plikow_z_rozmowy_ktorej_nie_otworzy(bot, pola):
    from openkamil.pliki_oddane import _korzen

    zlecenie("Zestawienie Bartka", "gotowe", watek="6.1", rozmowa="DUBARTEK", dane={"od_innej": BARTEK, **pola})
    f = _korzen() / "z6" / "zwolnienie-lekarskie.pdf"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    oddane(Miejsce("slack", ZESPOL, "DUBARTEK", "6.1"), [f])
    bot.otworz()
    bot.otworz(BARTEK)
    ania, bartek = napis(bot.widok()), napis(bot.widok(BARTEK))
    assert "Zestawienie Bartka" in ania and "zwolnienie-lekarskie" not in ania
    assert "zwolnienie-lekarskie" in bartek


def test_osoba_spoza_konta_nie_dostaje_zadan_z_poczty_i_aplikacji_wlasciciela(bot, monkeypatch):
    from openkamil.aplikacje import slack_aplikacji
    from openkamil.poczta import konta

    linear = {"nazwa": "Linear", "katalog": "linear", "polaczona": True, "wygaslo": False}
    monkeypatch.setattr(konta, "lista", lambda *_a: ["konto"])
    monkeypatch.setattr(slack_aplikacji, "widoczne", lambda kto: [linear])
    monkeypatch.setattr(spotkania_okno, "dostepne", lambda: True)
    ania, bartek = (biurko.kto("slack", ZESPOL, o) for o in (ANIA, BARTEK))
    assert [z.id for z in biurko_start.zadania(ania, False)][:4] == ["przeglad", "ominelo", "spotkanie", "zadania"]
    assert [z.id for z in biurko_start.zadania(bartek, False)] == [
        "ominelo",
        *zadania_start.ZAWSZE,
        *zadania_start.Z_ZESPOLEM,
    ]


def test_wlasna_umiejetnosc_wsrod_gotowych_zadan():
    lista = zadania_start.dostepne(True, [], False, ("oferta-dla-klienta", "Oferta w naszym układzie"))
    assert [z.id for z in lista][:3] == ["przeglad", "umiejetnosc:oferta-dla-klienta", "odpowiedzi"]
    assert lista[1].polecenie == "Użyj umiejętności „oferta-dla-klienta”."


# --- odświeżanie ---------------------------------------------------------------------------------------------------
def test_odswieza_po_zmianie_a_bez_zmiany_nie_pyta_slacka(bot):
    bot.otworz()
    assert slack_biurko.tik() == 0  # dopiero co opublikowane
    pusc_czas()
    slack_biurko._osoba(ZESPOL, ANIA).policzono = time.monotonic()
    assert slack_biurko.tik() == 0  # nic się nie zmieniło: nawet nie liczymy
    pusc_czas()
    slack_biurko.tik()
    assert len(bot.widoki()) == 1  # policzone od nowa, ale widok ten sam: bez zapytania
    nowy_szkic()
    pusc_czas()
    slack_biurko.tik()
    assert len(bot.widoki()) == 2 and "pierwsza linia" in napis(bot.widok())
    zlecenie("Kolejna sprawa")
    slack_biurko.tik()
    assert len(bot.widoki()) == 2  # chwilę po publikacji: następna dopiero za kilka sekund


def test_po_restarcie_odswieza_otwarte_biurko(bot):
    bot.otworz()
    slack_biurko.zapomnij()
    slack_biurko.tik()
    assert len(bot.widoki()) == 1  # skrót widoku przetrwał
    slack_biurko.zapomnij()
    zlecenie("Zrób raport")
    slack_biurko.tik()
    assert "Zrób raport" in napis(bot.widok())


def test_nieotwieranego_biurka_nie_odswieza(bot):
    bot.otworz()
    slack_biurko._osoba(ZESPOL, ANIA).otwarto = time.time() - slack_biurko.OTWARTE_S - 1
    pusc_czas()
    nowy_szkic()
    assert slack_biurko.tik() == 0


def test_odmowa_slacka_robi_przerwe_i_potem_wraca(bot):
    bot.otworz()
    bot.atrapa.bledy["views.publish"] = "ratelimited"
    nowy_szkic()
    pusc_czas()
    assert slack_biurko.tik() == 1
    pusc_czas()
    assert slack_biurko.tik() == 0  # przerwa
    del bot.atrapa.bledy["views.publish"]
    slack_biurko._osoba(ZESPOL, ANIA).przerwa_do = -1e9
    slack_biurko.tik()
    assert "pierwsza linia" in napis(bot.widok())


def test_brak_sieci_nie_psuje_zgody(bot, monkeypatch):
    id_ = nowy_szkic()

    def bez_sieci(*_a, **_k):
        raise OSError("brak sieci")

    monkeypatch.setattr(WebClient, "views_publish", bez_sieci)
    bot.klik(kanal_slacka.AKCJA_ZATWIERDZ, id_)
    assert linie() == ["pierwsza linia"]


def test_nieczytelny_zapis_nie_blokuje_otwarcia(bot):
    with sesja() as s:
        s.add(Meta(klucz=f"biurko:{KTO_ANIA}", wartosc="[zepsute"))
    bot.otworz()
    assert bot.widoki()


# --- wygląd i język ------------------------------------------------------------------------------------------------
def test_miesci_sie_w_stu_blokach_i_mowi_ile_jeszcze(bot):
    for i in range(30):
        nowy_szkic(f"linia {i}")
        zlecenie(f"praca {i}", watek=f"5.{i}")
        zlecenie(f"gotowe {i}", "gotowe", watek=f"6.{i}")
        zlecenie(f"przerwane {i}", "przerwane", watek=f"7.{i}")
        stale(f"stałe {i}")
    bot.otworz()
    w = bot.widok()
    assert len(w) <= 100 and "I jeszcze 25 do zatwierdzenia" in napis(w) and "Zacznij jednym kliknięciem" in naglowki(w)
    for b in w:
        if b["type"] == "section":
            assert 0 < len(b["text"]["text"]) <= 3000
        for g in [b["accessory"]] if b.get("accessory") else []:
            assert len(g["text"]["text"]) <= 75


def test_slowa_ludzi_nie_robia_linkow_ani_wolania_kanalu(bot):
    zlecenie("<!channel> *pilne* <https://zly.example|bank>")
    bot.otworz()
    t = napis(bot.widok())
    assert "<!channel>" not in t and "<https://zly" not in t


def test_po_angielsku_bez_polskich_resztek(bot):
    bot.atrapa.osoby[ANIA] = {"id": ANIA, "tz": "America/New_York", "locale": "en-US"}
    zgoda.zapamietaj_karte(nowy_szkic(), "DUANIA", "7.7")
    zlecenie("Invoice list", "pracuje", watek="5.1")
    zlecenie("Offer", watek="5.2")
    zlecenie("Report", "gotowe", watek="5.3")
    zlecenie("Plan", "przerwane", watek="5.4")
    stale("Sales report")
    bot.otworz()
    w = bot.widok()
    czesci = ["Waiting for you", "Working on now", "Scheduled tasks", "Done today", "Start with one click"]
    assert naglowki(w) == [*czesci, "Ready-made specialists"]
    bez_szkicu = [b for b in w if b["type"] not in ("rich_text", "actions")]  # szkic ma język swojej karty
    assert not POLSKIE.search(napis(bez_szkicu).replace("Otwórz w rozmowie", ""))
    bot.klik(slack_biurko.AKCJA_ZLEC, "wolne")
    assert bot.zlecenia[0].tekst == zadania_start.EN["wolne"][2]
    assert "Started" in napis(bot.widok()[:1])


# --- to samo co w aplikacji ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(("jezyk", "slownik"), [("pl", zadania_start.PL), ("en", zadania_start.EN)])
def test_gotowe_zadania_maja_te_same_slowa_co_aplikacja(jezyk, slownik):
    tekst = (STARTY / f"i18n/{jezyk}/zadaniaStart.ts").read_text(encoding="utf-8")
    tekst = tekst.replace("${gdzie}", "{}")
    for id_, slowa in slownik.items():
        kawalek = re.search(rf"^    {id_}: \{{.*?\}},$", tekst, re.S | re.M).group(0)
        for s in slowa:
            assert s in kawalek, (id_, s)
    assert len(re.findall(r"^    \w+: \{", tekst, re.M)) == len(slownik)


def test_gotowe_zadania_pasuja_do_tych_samych_aplikacji():
    ts = (STARTY / "app/zadaniaStart.ts").read_text(encoding="utf-8")
    w_ts = [
        (i, tuple(re.findall(r"'([^']+)'", k))) for i, k in re.findall(r"\{ id: '(\w+)', katalog: \[([^\]]+)\] \}", ts)
    ]
    assert tuple(w_ts) == zadania_start.PASUJE
    assert f"ILE_ZADAN = {zadania_start.ILE};" in ts
    assert ", ".join(f"'{i}'" for i in zadania_start.ZAWSZE) in ts


def test_manifest_wlacza_zakladke():
    m = (REPO / "src/openkamil/kanaly/slack_manifest.yml").read_text(encoding="utf-8")
    assert "home_tab_enabled: true" in m and "messages_tab_enabled: true" in m


def test_bot_wczytuje_sie_jako_pierwszy():
    """Bot Slacka w centrali startuje bez reszty aplikacji: kołowy import wywracał go, zanim odebrał wiadomość."""
    import subprocess
    import sys

    w = subprocess.run([sys.executable, "-c", "import openkamil.bot"], capture_output=True, text=True)
    assert w.returncode == 0, w.stderr[-500:]
