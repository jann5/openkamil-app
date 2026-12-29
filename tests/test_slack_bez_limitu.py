"""Slack, który wpuszcza raz na minutę po 15 wiadomości: Kamil czyta to, co Slack sam mu przysłał, a z API bierze
tylko brakujące kawałki. Zegar jest podstawiony, więc widać, ile minut czekałby człowiek."""

import json
import sqlite3
import stat
import subprocess
import sys
import threading
import time as prawdziwy
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import config, przechowywanie
from openkamil.__main__ import migruj
from openkamil.kanaly import (
    slack_centrala,
    slack_odebrane,
    slack_szukaj,
    slack_ustalenia,
    slack_w_tle,
    slack_wpis,
    slack_wszedzie,
)
from openkamil.przegladarka import narzedzia_przegladarki, wybor
from openkamil.rozmowa.model import Miejsce
from tests.test_slack_bez_przegladarki import (
    ANIA,
    BIURO,
    KAMIL,
    MAREK,
    MARKETING,
    OGOLNY,
    SZEF,
    ZARZAD,
    Slack,
    Zegar,
    adres,
    blad,
    do_konca,
    slack,  # noqa: F401
    wolaj,
    z_aplikacji,
    ze_slacka,
)

GODZINA = 3600.0  # wpisy są sprzed 3 godzin, więc czytamy dni=2: tuż po północy to już wczoraj


class ZegarScian(Zegar):
    """Jeden zegar dla wszystkiego: także daty wiadomości i łączności."""

    def __init__(self, przed):
        super().__init__()
        self.poczatek = prawdziwy.time() - przed - self.t

    def time(self):
        return self.poczatek + self.t


class SlackZPrzekaznikiem(Slack):
    """Slack z limitem i przekaźnik: gdy komputer działa, każda zmiana w rozmowach Kamila przychodzi zdarzeniem.
    Odpowiedzi wątku jak w prawdziwym Slacku (zmierzone): z `latest` od najnowszych, bez niego od najstarszych."""

    def __init__(self, zegar):
        super().__init__(zegar)
        self.mala, self.dziala, self.od_najnowszych, self.strona = True, False, True, 15
        self.znaczniki = None  # lista: przekaźnik, który odkłada zmiany dla wyłączonego komputera

    # --- co przysyła Slack -----------------------------------------------------------------------------------------
    def czas(self, s, dziala=None):
        """Mija czas. Przekaźnik daje znak życia co kilkanaście sekund."""
        koniec = self.zegar.t + s
        if dziala is not None:
            self.przelacz(dziala)
        while self.dziala and self.zegar.t + 20 < koniec:
            self.zegar.t += 20
            slack_odebrane.zyje("T1")
        self.zegar.t = koniec
        if self.dziala:
            slack_odebrane.zyje("T1")

    def przelacz(self, dziala):
        if dziala and not self.dziala:
            if self.znaczniki is not None:  # zaraz po połączeniu, przed wszystkim innym
                assert slack_odebrane.zmiany("T1", self.znaczniki, wszystkie=True)
                self.znaczniki = []
            slack_odebrane.slyszy("T1")
        elif self.dziala and not dziala:
            slack_odebrane.ucichl("T1")
        self.dziala = dziala

    def _wyslij(self, kanal, **event):
        if self.dziala and KAMIL in self.sklad.get(kanal, [KAMIL]):
            e = {"type": "message", "channel": kanal, "event_ts": f"{self.zegar.time():.6f}", **event}
            slack_odebrane.zdarzenie("T1", json.loads(json.dumps(e)), KAMIL)

    def mowi(self, kanal, kto, tekst, watek=None):
        self.czas(7)
        t = self.napisz(kanal, kto, tekst, f"{self.zegar.time():.6f}", watek=watek)
        self._wyslij(kanal, ts=t, user=kto, text=tekst, **({"thread_ts": watek} if watek else {}))
        return t

    def _odloz(self, co, kanal, t=""):
        if self.znaczniki is not None:
            if self.dziala:
                slack_odebrane.zmiany("T1", [[co, "T1", kanal, t]])
            else:
                self.znaczniki.append([co, "T1", kanal, t])

    def edytuje(self, kanal, t, tekst):
        m = next(m for m in self.wiad[kanal] if m["ts"] == t)
        m["text"] = tekst
        self._odloz("zmienione", kanal, t)
        self._wyslij(kanal, subtype="message_changed", message=m, ts=f"{self.zegar.time():.6f}")

    def usuwa(self, kanal, t):
        m = next(m for m in self.wiad[kanal] if m["ts"] == t)
        self.wiad[kanal].remove(m)
        if (watek := m.get("thread_ts", t)) != t:
            root = next(m for m in self.wiad[kanal] if m["ts"] == watek)
            root["reply_count"] -= 1
            root["latest_reply"] = max(m["ts"] for m in self.wiad[kanal] if m.get("thread_ts") == watek)
        self._odloz("usuniete", kanal, t)
        self._wyslij(kanal, subtype="message_deleted", deleted_ts=t, ts=f"{self.zegar.time():.6f}")

    # --- co mówi API -----------------------------------------------------------------------------------------------
    def conversations_info(self, channel):
        k = self.kanaly.get(channel, {"id": channel})
        return {"channel": {**k, "is_member": KAMIL in self.sklad.get(channel, [])}}

    def _okno(self, wiad, limit, cursor, oldest, latest, inclusive, od_konca):
        ile, od, do = min(limit, self.strona), float(oldest or 0), float(latest or 9e12)
        w = [m for m in wiad if od < float(m["ts"]) < do or (inclusive and float(m["ts"]) in (od, do))]
        i = int(cursor or 0)
        if od_konca:
            koniec = len(w) - i
            czesc = w[max(0, koniec - ile) : koniec]
        else:
            czesc = w[i : i + ile]
        dalej = i + ile < len(w)
        return json.loads(json.dumps(czesc)), {
            "has_more": dalej,
            "response_metadata": {"next_cursor": str(i + ile) if dalej else ""},
        }

    def conversations_history(self, channel, oldest=None, latest=None, limit=100, cursor=None, inclusive=False):
        self._("conversations_history", channel)
        w = [m for m in self.wiad.get(channel, []) if m.get("thread_ts") in (None, m["ts"])]
        w.sort(key=lambda m: float(m["ts"]))
        czesc, r = self._okno(w, limit, cursor, oldest, latest, inclusive, True)
        return {"messages": czesc[::-1], **r}

    def conversations_replies(self, channel, ts, limit=100, cursor=None, oldest=None, latest=None, inclusive=False):
        self._("conversations_replies", channel)
        m = next((m for m in self.wiad[channel] if m["ts"] == ts), None)
        if m is None:
            raise blad("thread_not_found")
        if m.get("thread_ts", ts) != ts:
            return {"messages": [dict(m)], "has_more": False, "response_metadata": {"next_cursor": ""}}
        w = sorted((x for x in self.wiad[channel] if x.get("thread_ts") == ts != x["ts"]), key=lambda m: float(m["ts"]))
        czesc, r = self._okno(w, limit, cursor, oldest, latest, inclusive, bool(latest) and self.od_najnowszych)
        return {"messages": [dict(m), *czesc], **r}

    def odczyty(self):
        return [w for w in self.wolania if w in ("conversations_history", "conversations_replies")]


@pytest.fixture
def s(slack, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    config.ustawienia.cache_clear()
    migruj()
    zegar = ZegarScian(3 * GODZINA)
    x = SlackZPrzekaznikiem(zegar)
    zegar.sleep = lambda t: (zegar.spane.append(t), x.czas(t))  # gdy Kamil czeka, przekaźnik dalej daje znak życia
    czas = SimpleNamespace(monotonic=zegar.monotonic, sleep=zegar.sleep, time=zegar.time)
    for modul in (slack_ustalenia, slack_szukaj, slack_wszedzie, slack_odebrane):
        monkeypatch.setattr(modul, "time", czas)
    monkeypatch.setattr("openkamil.kanaly.slack_kanal._wspolne_z", lambda c, o: {k for k in x.kanaly if o in x.sklad[k]})  # fmt: skip
    slack_odebrane.zapomnij()
    monkeypatch.setattr(slack_odebrane, "_od_konca", True)
    slack_w_tle._pracuje.clear()
    # W testach w tle czyta `w_tle`, na podstawionym zegarze.
    monkeypatch.setattr(slack_w_tle, "_uruchom", lambda c: setattr(x, "w_tle", c))
    slack_odebrane.wlacz("T1")
    monkeypatch.setattr(slack_wpis, "klient", lambda z: slack_odebrane.z_pamiecia(x, z) if z == "T1" else None)
    yield x
    slack_odebrane.zapomnij()
    config.ustawienia.cache_clear()


def watek_100(s, ile=100, kanal=MARKETING, root=None, od=1):
    root = root or s.mowi(kanal, ANIA, "Targi w marcu: ustalmy wszystko tutaj")
    for i in range(od, od + ile):
        s.mowi(kanal, (MAREK, ANIA)[i % 2], f"Odpowiedź numer {i}.", watek=root)
    return root


def caly(s, p=None, **a):
    """(tekst, ile sekund czekał człowiek, ile razy pytaliśmy Slacka o wiadomości)"""
    t0, n = s.zegar.t, len(s.odczyty())
    t = do_konca(p or z_aplikacji(), **a)
    return t, s.zegar.t - t0, len(s.odczyty()) - n


def w_tle(s, najwyzej=9e9):
    """Praca w tle na podstawionym zegarze. (ile trwała, kiedy pytała Slacka)"""
    t0, pytania, k = s.zegar.t, [], s.w_tle
    while (n := len(s.odczyty()), ile := slack_w_tle.krok(k))[1] is not None:
        pytania += [s.zegar.t] * (len(s.odczyty()) - n)
        if s.zegar.t + ile - t0 > najwyzej:
            break
        s.czas(ile)
    return s.zegar.t - t0, pytania


def watek_sprzed_dodania(s, ile=100):
    s.sklad[MARKETING].remove(KAMIL)
    root = watek_100(s, ile)
    s.sklad[MARKETING].append(KAMIL)
    s.czas(60, dziala=True)
    return root


def odpowiedzi(t, ile=100):
    return [i for i in range(1, ile + 1) if f"Odpowiedź numer {i}." in t]


# --- ile trwa wątek 100 odpowiedzi --------------------------------------------------------------------------------------
@pytest.mark.parametrize("skad", ["aplikacja", "prywatna rozmowa w Slacku", "ten sam kanał"])
def test_watek_w_ktorym_kamil_byl_od_poczatku_jest_od_razu(s, skad):
    s.czas(60, dziala=True)
    s.mowi(MARKETING, ANIA, "Dzień dobry")
    root = watek_100(s)
    p = {"aplikacja": z_aplikacji(), "ten sam kanał": ze_slacka(ANIA, MARKETING)}.get(skad) or ze_slacka(
        ANIA, "D0ANIA1"
    )
    t, czekal, pytan = caly(s, p, link=adres(MARKETING, root))
    assert odpowiedzi(t) == list(range(1, 101)) and czekal == 0 and pytan <= 1


def test_watek_sprzed_dodania_od_najnowszych_a_reszta_po_kawalku(s):
    s.sklad[MARKETING].remove(KAMIL)
    root = watek_100(s)
    s.sklad[MARKETING].append(KAMIL)
    s.czas(60, dziala=True)
    p = z_aplikacji()
    t, zle = wolaj(p, "rozmowa_cala", link=adres(MARKETING, root))
    assert not zle and "Targi w marcu" in t and odpowiedzi(t) == list(range(86, 101))  # najnowsze i od razu
    assert "przeczytałem 16 z 101" in t and "od najnowszej" in t and "dalej=true" in t and "To już koniec" not in t
    assert s.zegar.spane == []
    t0 = s.zegar.t
    calosc = t + do_konca(p, dalej=True)
    assert odpowiedzi(calosc) == list(range(1, 101)) and 5 * 60 <= s.zegar.t - t0 <= 6 * 61
    # Drugi raz, także z innej rozmowy: nic nie pobieramy ponownie i nikt nie czeka.
    t, czekal, pytan = caly(s, ze_slacka(ANIA, "D0ANIA1"), link=adres(MARKETING, root))
    assert odpowiedzi(t) == list(range(1, 101)) and czekal == 0 and pytan <= 1


def test_kamil_dodany_w_polowie_watku_pobiera_tylko_poczatek(s):
    s.sklad[MARKETING].remove(KAMIL)
    root = watek_100(s, 40)
    s.sklad[MARKETING].append(KAMIL)
    s.czas(60, dziala=True)
    watek_100(s, 60, root=root, od=41)
    p = z_aplikacji()
    t, zle = wolaj(p, "rozmowa_cala", link=adres(MARKETING, root))
    assert not zle and set(odpowiedzi(t)) >= set(range(41, 101))  # wszystko, co przyszło zdarzeniami, jest od razu
    t0 = s.zegar.t
    assert odpowiedzi(t + do_konca(p, dalej=True)) == list(range(1, 101)) and s.zegar.t - t0 <= 3 * 61


def test_komputer_wylaczony_w_srodku_watku_pobiera_tylko_te_przerwe(s):
    s.czas(60, dziala=True)
    root = watek_100(s, 50)
    s.przelacz(False)
    watek_100(s, 20, root=root, od=51)
    s.usuwa(MARKETING, next(m["ts"] for m in s.wiad[MARKETING] if m["text"] == "Odpowiedź numer 7."))
    s.czas(60, dziala=True)
    watek_100(s, 30, root=root, od=71)
    p = z_aplikacji()
    t, zle = wolaj(p, "rozmowa_cala", link=adres(MARKETING, root))
    assert not zle and {*range(8, 51), *range(71, 101)} <= set(odpowiedzi(t))
    calosc, czekal, _ = caly(s, p, dalej=True)
    # Usuniętej podczas przerwy nie ma w ostatecznej treści: licznik Slacka pokazał, że coś zniknęło.
    ostatecznie, _, _ = caly(s, link=adres(MARKETING, root))
    assert odpowiedzi(ostatecznie) == [i for i in range(1, 101) if i != 7], czekal
    assert not odpowiedzi(calosc) or czekal <= 7 * 61


def test_kanal_ktory_kamil_zna_ze_zdarzen_i_kanal_sprzed_dodania(s):
    s.czas(60, dziala=True)
    s.mowi(MARKETING, ANIA, "Początek")
    for i in range(60):
        s.mowi(MARKETING, ANIA, f"Wpis {i}.")
    root = watek_100(s, 40)
    t, czekal, pytan = caly(s, kanal="#marketing", dni=2)
    assert all(f"Wpis {i}." in t for i in range(60)) and odpowiedzi(t, 40) == list(range(1, 41))
    assert czekal <= 2 * 61 and pytan <= 4, (czekal, pytan, root)
    t, zle = wolaj(z_aplikacji(), "slack_szukaj", czego="Początek", kanal="#marketing")
    assert not zle and "Początek" in t


def test_kanal_sprzed_dodania_zaczyna_od_najnowszych_i_mowi_czego_brakuje(s):
    s.sklad[MARKETING].remove(KAMIL)
    for i in range(45):
        s.mowi(MARKETING, ANIA, f"Wpis {i}.")
    s.sklad[MARKETING].append(KAMIL)
    s.czas(60, dziala=True)
    p = z_aplikacji()
    t, zle = wolaj(p, "rozmowa_cala", kanal="#marketing", dni=2)
    assert not zle and s.zegar.spane == []
    assert all(f"Wpis {i}." in t for i in range(30, 45)) and "Wpis 29." not in t and "jeszcze" in t
    t += do_konca(p, dalej=True)
    assert all(f"Wpis {i}." in t for i in range(45))


def test_link_z_innego_kanalu_i_link_do_kanalu_bez_kamila(s):
    s.czas(60, dziala=True)
    root = watek_100(s)
    odp = next(m["ts"] for m in s.wiad[MARKETING] if m["text"] == "Odpowiedź numer 50.")
    s.sklad[ZARZAD].append(MAREK)
    t, czekal, _ = caly(s, ze_slacka(MAREK, "D0MAREK01"), link=adres(MARKETING, odp, watek=root))
    assert odpowiedzi(t) == list(range(1, 101)) and czekal == 0
    t, zle = wolaj(ze_slacka(ANIA, "D0ANIA1"), "rozmowa_cala", link=f"https://firma.slack.com/archives/{OGOLNY}")
    assert "/invite" in t  # tam Kamila nie ma: mówi, co zrobić


# --- edycje, usunięcia, kto może czytać ---------------------------------------------------------------------------------
def test_edycja_i_usuniecie_widac_od_razu(s):
    s.czas(60, dziala=True)
    root = watek_100(s)
    numer = {m["text"]: m["ts"] for m in s.wiad[MARKETING]}
    s.edytuje(MARKETING, numer["Odpowiedź numer 12."], "Termin: 14 marca")
    s.usuwa(MARKETING, numer["Odpowiedź numer 30."])
    t, czekal, _ = caly(s, link=adres(MARKETING, root))
    assert "Termin: 14 marca" in t and czekal == 0
    assert odpowiedzi(t) == [i for i in range(1, 101) if i not in (12, 30)]
    plik = next(Path(config.ustawienia().katalog_danych).glob("slack_odebrane/*.db"))
    db = slack_odebrane._db()
    assert not db.execute("SELECT 1 FROM wiadomosci WHERE ts=?", (numer["Odpowiedź numer 30."],)).fetchone()
    assert stat.S_IMODE(plik.stat().st_mode) == 0o600 and stat.S_IMODE(plik.parent.stat().st_mode) == 0o700
    assert "Odpowiedź numer".encode() not in plik.read_bytes()  # zaszyfrowane jak inne sekrety


def test_edycja_gdy_komputer_byl_wylaczony_wynik_mowi_ze_moze_byc_stara(s):
    s.czas(60, dziala=True)
    root = watek_100(s, 60)
    numer = {m["text"]: m["ts"] for m in s.wiad[MARKETING]}
    s.przelacz(False)
    s.edytuje(MARKETING, numer["Odpowiedź numer 5."], "Zmieniona stara")
    s.edytuje(MARKETING, numer["Odpowiedź numer 58."], "Zmieniona nowa")
    s.czas(1800)
    s.czas(60, dziala=True)
    t, czekal, pytan = caly(s, link=adres(MARKETING, root))
    assert "Zmieniona nowa" in t and "Odpowiedź numer 58." not in t  # najnowszą stronę bierzemy świeżą
    assert czekal == 0 and pytan == 1 and "sprzed przerwy" in t


# --- zmiany z czasu, gdy komputer był wyłączony -------------------------------------------------------------------------
def z_nowym_przekaznikiem(s, ile=60):
    s.znaczniki = []
    s.czas(60, dziala=True)
    root = watek_100(s, ile)
    return root, {m["text"]: m["ts"] for m in s.wiad[MARKETING]}


def tresci(s):
    w = slack_odebrane._db().execute("SELECT odkryj(rozmowa), ts, tresc FROM wiadomosci")
    return [slack_odebrane._odszyfruj("T1", r, ts, b)["text"] for r, ts, b in w if b]


def test_usuniete_i_zmienione_przy_wylaczonym_komputerze_znikaja_przed_pierwszym_czytaniem(s):
    root, numer = z_nowym_przekaznikiem(s)
    s.przelacz(False)
    s.usuwa(MARKETING, numer["Odpowiedź numer 5."])
    s.edytuje(MARKETING, numer["Odpowiedź numer 7."], "Zmieniona siódma")
    s.edytuje(MARKETING, numer["Odpowiedź numer 40."], "Zmieniona czterdziesta")
    s.edytuje(MARKETING, root, "Targi w kwietniu")
    s.czas(1800)
    s.czas(60, dziala=True)
    stare = {"Odpowiedź numer 5.", "Odpowiedź numer 7.", "Odpowiedź numer 40."}
    assert not stare & set(tresci(s)) and not any("w marcu" in t for t in tresci(s))  # na dysku też ich nie ma
    t, _, _ = caly(s, link=adres(MARKETING, root))
    assert not any(x in t for x in (*stare, "w marcu")) and "sprzed przerwy" not in t
    assert all(x in t for x in ("Zmieniona siódma", "Zmieniona czterdziesta", "Targi w kwietniu"))
    assert odpowiedzi(t, 60) == [i for i in range(1, 61) if i not in (5, 7, 40)]
    # Poprawione zostają zapamiętane: następnym razem nikt nie czeka.
    t, czekal, pytan = caly(s, link=adres(MARKETING, root))
    assert "Zmieniona siódma" in t and czekal == 0 and pytan <= 1


def test_zmieniony_wpis_na_kanale_i_jedna_wskazana_wiadomosc_przychodza_z_api(s):
    _, numer = z_nowym_przekaznikiem(s, 3)
    wpis = s.mowi(MARKETING, ANIA, "Wpis stary")
    for i in range(20):
        s.mowi(MARKETING, ANIA, f"Nowszy {i}.")
    s.przelacz(False)
    s.edytuje(MARKETING, wpis, "Wpis nowy")
    s.edytuje(MARKETING, numer["Odpowiedź numer 2."], "Druga nowa")
    s.czas(1800)
    s.czas(60, dziala=True)
    k = slack_wpis.klient("T1")
    jedna = k.conversations_history(channel=MARKETING, oldest=wpis, latest=wpis, inclusive=True, limit=1)["messages"]
    assert [m["text"] for m in jedna] == ["Wpis nowy"]
    odp = k.conversations_replies(channel=MARKETING, ts=numer["Odpowiedź numer 2."])["messages"]
    assert [m["text"] for m in odp] == ["Druga nowa"]
    s.zegar.t += 120
    t, _, _ = caly(s, kanal="#marketing", dni=2)
    assert "Wpis nowy" in t and "Wpis stary" not in t and all(f"Nowszy {i}." in t for i in range(20))


def test_dopoki_przekaznik_nie_powie_co_sie_zmienilo_czytamy_prosto_ze_slacka(s):
    """Aplikacja wstała albo komputer się obudził: usuniętej wiadomości nie ma w odpowiedzi nawet przez chwilę."""
    root, numer = z_nowym_przekaznikiem(s, 10)
    k = slack_wpis.klient("T1")

    def widac():
        s.zegar.t += 61  # limit Slacka
        return "Odpowiedź numer 5." in [
            m["text"] for m in k.conversations_replies(channel=MARKETING, ts=root)["messages"]
        ]

    assert widac()
    s.dziala = False  # sen: połączenie wisi, nikt nie zauważył
    s.usuwa(MARKETING, numer["Odpowiedź numer 5."])
    s.czas(600)
    assert slack_odebrane.trzeba_uzgodnic("T1") and not widac()
    slack_odebrane.zyje("T1")  # sam znak życia po śnie to za mało
    assert slack_odebrane.trzeba_uzgodnic("T1") and not widac()
    s.przelacz(True)
    assert not slack_odebrane.trzeba_uzgodnic("T1") and not widac()
    slack_odebrane.niepewne("T1")  # start aplikacji
    assert slack_odebrane.trzeba_uzgodnic("T1")


@pytest.mark.parametrize("co", ["wyszedl", "wszystko", "koniec", "cos nowego"])
def test_znacznik_wiekszy_niz_wiadomosc_kasuje_kanal_albo_caly_slack(s, co):
    z_nowym_przekaznikiem(s, 3)
    s.mowi(ZARZAD, ANIA, "Zostaje tylko po wyjściu z innego kanału")
    lista = [["zmienione", "TINNY", ZARZAD, "1.1"], [co, "T1", MARKETING if co == "wyszedl" else "", ""]]
    assert slack_odebrane.zmiany("T1", lista)
    assert tresci(s) == (["Zostaje tylko po wyjściu z innego kanału"] if co == "wyszedl" else [])


def test_nieudane_usuwanie_nie_potwierdza_znacznikow_i_nie_czyta_pliku(s, monkeypatch):
    root, numer = z_nowym_przekaznikiem(s, 5)
    s.przelacz(False)
    s.usuwa(MARKETING, numer["Odpowiedź numer 5."])
    s.czas(600)
    monkeypatch.setattr(slack_odebrane, "_db", lambda: 1 / 0)
    assert slack_odebrane.zmiany("T1", s.znaczniki, wszystkie=True) is False
    monkeypatch.undo()
    assert slack_odebrane.trzeba_uzgodnic("T1") and root


def test_osoba_bez_dostepu_nie_przeczyta_tego_co_kamil_pamieta(s):
    s.czas(60, dziala=True)
    root = watek_100(s, 20, kanal=ZARZAD)
    p = z_aplikacji()
    assert odpowiedzi(do_konca(p, link=adres(ZARZAD, root)), 20)  # właściciel jest w tym kanale
    for a in ({"link": adres(ZARZAD, root)}, {"kanal": "#zarzad"}):
        for osoba, skad in ((ANIA, "D0ANIA1"), (ANIA, MARKETING), (SZEF, MARKETING)):
            t, _ = wolaj(ze_slacka(osoba, skad), "rozmowa_cala", **a)
            assert "Odpowiedź numer" not in t and "Targi" not in t, (osoba, skad)
    t, _ = wolaj(ze_slacka(ANIA, "D0ANIA1"), "slack_szukaj", czego="Odpowiedź")
    assert "Odpowiedź numer" not in t
    s.sklad[ZARZAD].remove(SZEF)  # dostęp sprawdzamy przy każdym czytaniu, nie w chwili zapisu
    slack_wpis._osoby.clear()
    t, _ = wolaj(z_aplikacji(), "rozmowa_cala", link=adres(ZARZAD, root))
    assert "Odpowiedź numer" not in t


def test_po_usunieciu_kamila_z_kanalu_pamiec_o_nim_znika(s):
    s.czas(60, dziala=True)
    root = watek_100(s, 5)
    s.sklad[MARKETING].remove(KAMIL)
    s.czas(120)
    t, _ = wolaj(z_aplikacji(), "rozmowa_cala", link=adres(MARKETING, root))
    assert "Odpowiedź numer" not in t
    centrala = SimpleNamespace(
        katalog=list,
        klient=lambda: slack_wpis.klient("T1"),
        _trasa={"tutaj": True},
        _polaczony=True,
        _stop=threading.Event(),
    )
    slack_centrala.SlackPrzezCentrale._czy_wszystko_tutaj(centrala, "T1")  # samo, co kilka minut
    assert slack_odebrane._db().execute("SELECT count(*) FROM wiadomosci").fetchone()[0] == 0


# --- reszta w tle, a nie przez stronę Slacka ----------------------------------------------------------------------------
@pytest.fixture
def otwarte(monkeypatch):
    """Właściciel ma w przeglądarce Kamila zalogowane konto Slacka."""
    adresy = []
    monkeypatch.setattr(wybor, "widoczne", lambda p: [{"id": "kamil"}])
    monkeypatch.setattr(wybor, "konta", lambda i: [{"strona": "firma.slack.com"}])
    monkeypatch.setattr(narzedzia_przegladarki, "_otworz_w_oknie", lambda p, a: adresy.append(a["adres"]) or "strona")
    return adresy


@pytest.mark.parametrize("kto", ["właściciel", "inna osoba"])
def test_limit_nie_odsyla_do_strony_tylko_mowi_czego_brakuje_i_ile_to_potrwa(s, otwarte, kto):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    p = z_aplikacji() if kto == "właściciel" else ze_slacka(ANIA, MARKETING)
    t, zle = wolaj(p, "rozmowa_cala", link=link)
    assert not zle and odpowiedzi(t) == list(range(86, 101)) and s.zegar.spane == []
    assert "przeczytałem 16 z 101" in t and "w tle" in t and "ok. 6 min" in t, t
    assert "przegladark" not in t.lower() and "przeglądark" not in t.lower()
    # Ten sam link otwarty wprost, także zaraz po odmowie Slacka: dalej API, nie strona.
    for _ in range(2):
        t = narzedzia_przegladarki._otworz(p, {"adres": link})
        assert otwarte == [] and "Odpowiedź numer 100." in t, t


def test_reszta_dochodzi_w_tle_w_granicach_limitu_i_potem_jest_od_razu(s):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    p = z_aplikacji()
    wolaj(p, "rozmowa_cala", link=link)
    trwalo, pytania = w_tle(s)
    assert 5 * 60 <= trwalo <= 8 * 60 and len(pytania) == 6, (trwalo, pytania)
    assert all(b - a >= 60 for a, b in zip(pytania, pytania[1:], strict=False))
    spane = len(s.zegar.spane)
    t, zle = wolaj(p, "rozmowa_cala", dalej=True)  # to samo zlecenie bierze wszystko, co przyszło
    assert not zle and odpowiedzi(t) == list(range(1, 86)) and "To już koniec" in t and len(s.zegar.spane) == spane
    t, czekal, pytan = caly(s, ze_slacka(ANIA, "D0ANIA1"), link=link)  # i każde następne
    assert odpowiedzi(t) == list(range(1, 101)) and czekal == 0 and pytan <= 1


def test_dalej_w_trakcie_daje_to_co_juz_przyszlo_bez_czekania(s):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    p = z_aplikacji()
    wolaj(p, "rozmowa_cala", link=link)
    w_tle(s, 150)
    spane = len(s.zegar.spane)
    t, zle = wolaj(p, "rozmowa_cala", dalej=True)
    assert not zle and odpowiedzi(t) and max(odpowiedzi(t)) == 85 and "To już koniec" not in t
    assert len(s.zegar.spane) == spane and "ok. " in t


def test_kto_czeka_na_odpowiedz_pyta_przed_praca_w_tle(s):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    wolaj(z_aplikacji(), "rozmowa_cala", link=link)
    s.czas(slack_w_tle.krok(s.w_tle))
    assert 60 < slack_w_tle.krok(s.w_tle) <= 60 + slack_w_tle.ODSTEP_S  # nikt nie czeka
    s.sklad[OGOLNY].append(KAMIL)
    inny = s.napisz(OGOLNY, ANIA, "Inna sprawa", f"{s.zegar.time() - 9000:.6f}")
    s.napisz(OGOLNY, ANIA, "Odpowiedź", f"{s.zegar.time() - 8000:.6f}", watek=inny)
    t, _ = wolaj(z_aplikacji(), "rozmowa_cala", link=adres(OGOLNY, inny))
    assert "Inna sprawa" not in t and "Czytam to w tle" in t  # tę minutę zajęła praca w tle
    assert slack_w_tle.krok(s.w_tle) > 60  # następna jest dla człowieka
    s.czas(61)
    t, _ = wolaj(z_aplikacji(), "rozmowa_cala", link=adres(OGOLNY, inny))
    assert "Inna sprawa" in t
    w_tle(s)
    t, czekal, _ = caly(s, link=adres(OGOLNY, inny))
    assert "Inna sprawa" in t and czekal == 0


@pytest.mark.parametrize("co", ["odłączony Slack", "Kamil usunięty z kanału", "cofnięta zgoda"])
def test_praca_w_tle_konczy_sie_gdy_nie_ma_prawa_czytac(s, co):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    wolaj(z_aplikacji(), "rozmowa_cala", link=link)
    w_tle(s, 70)
    if co == "odłączony Slack":
        slack_odebrane.zapomnij()
    elif co == "Kamil usunięty z kanału":
        s.sklad[MARKETING].remove(KAMIL)
        slack_odebrane.zdarzenie("T1", {"type": "member_left_channel", "user": KAMIL, "channel": MARKETING}, KAMIL)
        s.bledy["conversations_replies"] = "not_in_channel"
    else:
        s.bledy["conversations_replies"] = "token_revoked"
    s.czas(61)
    n = len(s.odczyty())
    w_tle(s)
    assert len(s.odczyty()) - n <= 1 and not slack_w_tle._kolejki.get("T1")
    if co != "Kamil usunięty z kanału":
        assert not slack_odebrane._wlaczone


def test_zerwany_internet_nie_konczy_pracy_w_tle(s):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    wolaj(z_aplikacji(), "rozmowa_cala", link=link)
    prawdziwe, razy = s.conversations_replies, []

    def zrywa(**a):
        razy.append(1)
        if len(razy) in (2, 3):
            raise TimeoutError("sieć")
        return prawdziwe(**a)

    s.conversations_replies = zrywa
    w_tle(s)
    t, czekal, _ = caly(s, link=link)
    assert odpowiedzi(t) == list(range(1, 101)) and czekal == 0 and len(razy) >= 8


def test_praca_w_tle_dziala_w_osobnym_watku_programu(s, monkeypatch):
    link = adres(MARKETING, watek_sprzed_dodania(s, 40))
    ruszyl = []

    def uruchom(c):
        w = threading.Thread(target=slack_w_tle._pracuj, args=(c,), daemon=True)
        ruszyl.append(w)
        w.start()

    monkeypatch.setattr(slack_w_tle, "_uruchom", uruchom)
    monkeypatch.setattr(slack_w_tle, "_stop", SimpleNamespace(wait=lambda ile: s.czas(ile)))
    wolaj(z_aplikacji(), "rozmowa_cala", link=link)
    ruszyl[0].join(20)
    assert len(ruszyl) == 1 and not ruszyl[0].is_alive() and not slack_w_tle._pracuje
    t, czekal, _ = caly(s, link=link)
    assert odpowiedzi(t, 40) == list(range(1, 41)) and czekal == 0


def test_slack_bez_limitu_nic_nie_robi_w_tle(s):
    s.mala, s.strona = False, 1000
    s.sklad[MARKETING].remove(KAMIL)
    root = watek_100(s)
    s.sklad[MARKETING].append(KAMIL)
    s.czas(60, dziala=True)
    t, czekal, _ = caly(s, link=adres(MARKETING, root))
    assert odpowiedzi(t) == list(range(1, 101)) and czekal == 0 and "w tle" not in t and not slack_w_tle._kolejki


def test_szukanie_wszedzie_i_w_kanale_dociaga_reszte_w_tle(s, otwarte):
    s.sklad[MARKETING].remove(KAMIL)
    for i in range(45):
        s.mowi(MARKETING, ANIA, f"Wpis {i}." + " Umowa z drukarnią" * (i == 3))
    s.mowi(ZARZAD, SZEF, "Budżet na targi: 40 tysięcy")
    s.sklad[MARKETING].append(KAMIL)
    s.czas(60, dziala=True)
    t, zle = wolaj(z_aplikacji(), "slack_szukaj", czego="umowa drukarnia", kanal="#marketing")
    assert (
        not zle
        and "Wpis 3." not in t
        and "Bez starszych wiadomości" in t
        and "w tle: ok. " in t.replace("co najmniej", "ok.")
    )
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", czego="budżet targi")
    assert "Nie sprawdziłem: " in t and "w tle" in t and " min" in t, t
    assert "przeglądark" not in t and "stronie Slacka" not in t
    w_tle(s)
    n = len(s.zegar.spane)
    t, zle = wolaj(z_aplikacji(), "slack_szukaj", czego="budżet targi")
    assert not zle and "40 tysięcy" in t and "Nie sprawdziłem: " not in t and len(s.zegar.spane) == n, t
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", czego="umowa drukarnia", kanal="#marketing")
    assert "Wpis 3. Umowa z drukarnią" in t


PROSBA = "Otwórz to w przeglądarce"


@pytest.mark.parametrize(
    ("slowa", "cytat", "otwiera"),
    [
        (f"{PROSBA} proszę", PROSBA, True),
        ("Wejdź na stronę Slacka i przeczytaj ten wątek", "Wejdź na stronę Slacka", True),
        ("Zrób to w Chrome, nie czekaj", "Zrób to w Chrome", True),
        ("Open it in the browser", "Open it in the browser", True),
        ("Streść ten wątek", PROSBA, False),  # tego nie napisał
        ("Streść ten wątek", "Streść ten wątek", False),  # o przeglądarce ani słowa
        ("Nie otwieraj tego w przeglądarce", "Nie otwieraj tego w przeglądarce", False),
        ("Nie otwieraj tego w przeglądarce", "otwieraj tego w przeglądarce", False),
        ("Streść ten wątek", "", False),
    ],
)
def test_przegladarka_na_prosbe_wlasciciela(s, otwarte, slowa, cytat, otwiera):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    t, zle = wolaj(z_aplikacji(slowa), "przegladarka_otworz", adres=link, na_prosbe=cytat)
    assert (otwarte == [link]) is otwiera and ("Odpowiedź numer 100." in t) is not otwiera, t


def test_prosba_innej_osoby_ani_cudza_rozmowa_nie_otwiera_strony(s, otwarte):
    link = adres(MARKETING, watek_sprzed_dodania(s))
    t = narzedzia_przegladarki._otworz(
        ze_slacka(ANIA, MARKETING, "5.5", PROSBA), {"adres": link, "na_prosbe": PROSBA}
    )  # w przeglądarce jest konto właściciela, nie Ani
    assert otwarte == [] and "Odpowiedź numer 100." in t
    root = s.mowi(ZARZAD, SZEF, "Tylko dla zarządu")
    t = narzedzia_przegladarki._otworz(
        ze_slacka(SZEF, MARKETING, "5.5", PROSBA), {"adres": adres(ZARZAD, root), "na_prosbe": PROSBA}
    )
    assert otwarte == [] and "Tylko dla zarządu" not in t


# --- ile i jak długo zostaje --------------------------------------------------------------------------------------------
def test_slack_bez_limitu_dziala_jak_dotad_i_nic_nie_zostaje(s):
    s.mala, s.strona = False, 1000
    for i in range(30):
        s.mowi(MARKETING, ANIA, f"Wpis {i}.")
    s.czas(60, dziala=True)
    s.mowi(MARKETING, ANIA, "To jeszcze zapisujemy: nie wiemy, czy ten Slack ma limit")
    caly(s, kanal="#marketing", dni=2)
    root = watek_100(s)
    t, czekal, pytan = caly(s, link=adres(MARKETING, root))
    assert odpowiedzi(t) == list(range(1, 101)) and czekal == 0 and pytan <= 2
    s.mowi(MARKETING, ANIA, "Tego już nie zapisujemy")
    assert slack_odebrane._db().execute("SELECT count(*) FROM wiadomosci").fetchone()[0] == 0


def test_wygasa_z_surowymi_rozmowami_i_znika_z_danymi_osoby(s):
    s.czas(60, dziala=True)
    watek_100(s, 3)
    ile = lambda: slack_odebrane._db().execute("SELECT count(*) FROM wiadomosci").fetchone()[0]  # noqa: E731
    slack_odebrane.porzadki(s.zegar.time() + 6 * 86400, 7)
    assert ile() == 4
    slack_odebrane.porzadki(s.zegar.time() + 8 * 86400, 7)
    assert ile() == 0
    watek_100(s, 3)
    slack_odebrane.porzadki(s.zegar.time() + 31 * 86400, None)  # rozmowy bez terminu: Slack i tak najwyżej 30 dni
    assert ile() == 0
    slack_odebrane.zapomnij()
    assert not list(Path(config.ustawienia().katalog_danych).glob("slack_odebrane/*"))
    assert "slack_odebrane" in Path(przechowywanie.__file__).read_text(encoding="utf-8")


# --- gdy zdarzenia nie mówią wszystkiego --------------------------------------------------------------------------------
def test_kolega_z_kamilem_na_wlasnym_komputerze_wiec_ufamy_tylko_api(s):
    s.czas(60, dziala=True)
    root = watek_100(s, 20)
    slack_odebrane.nie_wszystko("T1")  # część wiadomości przekaźnik daje jemu
    s.czas(7)
    s.napisz(MARKETING, MAREK, "Do mojego Kamila", f"{s.zegar.time():.6f}", watek=root)
    s.czas(30)
    t, _, _ = caly(s, link=adres(MARKETING, root))
    assert "Do mojego Kamila" in t and odpowiedzi(t, 20) == list(range(1, 21))


def test_zgubione_zdarzenie_wychodzi_na_jaw_z_licznika_slacka(s):
    s.czas(60, dziala=True)
    root = watek_100(s, 30)
    s.czas(7)
    s.napisz(MARKETING, MAREK, "Zgubione", f"{s.zegar.time():.6f}", watek=root)
    s.czas(7)
    watek_100(s, 30, root=root, od=31)
    s.czas(3700)
    s.przelacz(False)
    s.czas(300)
    s.czas(60, dziala=True)
    slack_wpis.klient("T1").conversations_history(channel=MARKETING, limit=200)  # licznik przychodzi przy okazji
    t, _, _ = caly(s, link=adres(MARKETING, root))
    assert "Zgubione" in t and odpowiedzi(t, 60) == list(range(1, 61))


def test_gdy_slack_zacznie_od_najstarszych_jak_w_dokumentacji_tez_jest_calosc(s):
    s.od_najnowszych = False
    s.sklad[MARKETING].remove(KAMIL)
    root = watek_100(s, 50)
    s.sklad[MARKETING].append(KAMIL)
    s.czas(60, dziala=True)
    t, _, _ = caly(s, link=adres(MARKETING, root))
    assert odpowiedzi(t, 50) == list(range(1, 51))


def test_kontekst_prosby_w_watku_tez_nie_czeka(s):
    """Każda droga w Slacku korzysta z tego samego: tu rozmowa, w której ktoś poprosił Kamila."""
    from openkamil.kanaly.slack import wiadomosci_watku

    s.czas(60, dziala=True)
    root = watek_100(s)
    m = Miejsce("slack", "T1", MARKETING, root)
    t0 = s.zegar.t
    for _ in range(3):
        assert len(wiadomosci_watku(slack_wpis.klient("T1"), m)) == 101
    assert s.zegar.t == t0 and len(s.odczyty()) <= 1


def test_szukanie_wszedzie_siega_kanalow_znanych_ze_zdarzen(s):
    s.czas(60, dziala=True)
    for k in (MARKETING, ZARZAD):
        s.mowi(k, ANIA, "Początek")
        s.mowi(k, ANIA, f"Faktura z {k}")
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", czego="faktura")
    assert f"Faktura z {MARKETING}" in t and f"Faktura z {ZARZAD}" in t and BIURO not in t


# --- co zostaje na dysku i kiedy znika ----------------------------------------------------------------------------------
def ile_zapisanych():
    return slack_odebrane._db().execute("SELECT count(*) FROM wiadomosci").fetchone()[0]


def folder_zapisu():
    return Path(config.ustawienia().katalog_danych) / "slack_odebrane"


def surowe():
    """Ile wiadomości leży w pliku naprawdę, bez pytania programu (on sam sprząta przy każdym użyciu)."""
    db = sqlite3.connect(folder_zapisu() / "wiadomosci.db")
    try:
        return db.execute("SELECT count(*) FROM wiadomosci").fetchone()[0]
    finally:
        db.close()


@pytest.mark.parametrize("jak", ["start aplikacji", "pierwsze czytanie", "obudzenie ze snu"])
def test_po_dlugiej_przerwie_wygasle_znika_zanim_ktos_je_przeczyta(s, monkeypatch, jak):
    s.czas(60, dziala=True)
    root = watek_100(s, 5)
    link = adres(MARKETING, root)
    if jak != "obudzenie ze snu":
        s.przelacz(False)
        slack_odebrane._zamknij()  # komputer wyłączony
    s.zegar.t += 31 * 86400
    assert surowe() == 6
    if jak == "start aplikacji":
        centrala = SimpleNamespace(
            _lock=threading.Lock(), _instalacja=lambda: {"token_bota": "x", "zespol": "T1"}, _app=None
        )
        centrala._bot = centrala._kamile = lambda *a: None
        centrala._polacz = lambda: None
        slack_centrala.SlackPrzezCentrale.start(centrala)
        assert surowe() == 0
    else:
        monkeypatch.setattr(s, "conversations_replies", lambda **p: (_ for _ in ()).throw(blad("internal_error")))
        t, _ = wolaj(z_aplikacji(), "rozmowa_cala", link=link)
        assert "Odpowiedź numer" not in t and surowe() == 0


def test_przy_starcie_bez_slacka_nie_zostaje_zaden_plik(s):
    s.czas(60, dziala=True)
    watek_100(s, 2)
    centrala = SimpleNamespace(_lock=threading.Lock(), _instalacja=lambda: None, _czeka=lambda: False)
    assert slack_centrala.SlackPrzezCentrale.start(centrala) is False
    assert not list(folder_zapisu().glob("*"))


def test_gdy_wygaszanie_zawodzi_zapisu_nie_uzywamy(s, monkeypatch):
    s.czas(60, dziala=True)
    root = watek_100(s, 5)
    s.zegar.t += 31 * 86400
    with monkeypatch.context() as m:
        m.setattr(przechowywanie.Okresy, "z_ustawien", lambda: 1 / 0)
        for _ in range(2):  # także za drugim razem, a nie dopiero po dziesięciu minutach
            with pytest.raises(ZeroDivisionError):
                slack_odebrane._db()
        t, _ = wolaj(z_aplikacji(), "rozmowa_cala", link=adres(MARKETING, root))
        assert odpowiedzi(t, 5) == [1, 2, 3, 4, 5]  # z API
    assert ile_zapisanych() == 0


@pytest.mark.parametrize(
    ("event", "znika"),
    [
        ({"type": "channel_left", "channel": MARKETING}, True),
        ({"type": "group_left", "channel": MARKETING}, True),
        ({"type": "member_left_channel", "channel": MARKETING, "user": KAMIL}, True),
        ({"type": "message", "subtype": "channel_leave", "channel": MARKETING, "user": KAMIL, "ts": "1.1"}, True),
        ({"type": "member_left_channel", "channel": MARKETING, "user": MAREK}, False),
        ({"type": "message", "subtype": "channel_leave", "channel": MARKETING, "user": MAREK, "ts": "1.1"}, False),
    ],
)
def test_wyjscie_kamila_z_kanalu_kasuje_od_razu_tylko_ten_kanal(s, event, znika):
    s.czas(60, dziala=True)
    watek_100(s, 3)
    s.mowi(ZARZAD, ANIA, "Z innego kanału")
    przed, poszlo = s.wolania[:], []
    centrala = SimpleNamespace(
        _app=SimpleNamespace(dispatch=poszlo.append), _instalacja=lambda: {"zespol": "T1", "bot": KAMIL}
    )
    slack_centrala.SlackPrzezCentrale._zdarzenie(centrala, {"cialo": json.dumps({"team_id": "T1", "event": event})})
    if znika:
        assert ile_zapisanych() == 1 and not poszlo
    else:
        assert ile_zapisanych() >= 5 and poszlo
    assert s.wolania == przed  # bez pytania Slacka


@pytest.mark.parametrize("kod", ["token_revoked", "account_inactive", "invalid_auth"])
def test_cofnieta_zgoda_bez_zdarzenia_wychodzi_przy_pierwszym_pytaniu(s, monkeypatch, kod):
    s.czas(60, dziala=True)
    root = watek_100(s, 3)
    klient = slack_wpis.klient("T1")
    monkeypatch.setattr(s, "conversations_history", lambda **p: (_ for _ in ()).throw(blad(kod)))
    s.przelacz(False)
    s.czas(700)
    with pytest.raises(slack_odebrane.SlackApiError):
        klient.conversations_history(channel=MARKETING, limit=15)
    assert root and not list(folder_zapisu().glob("*"))


def test_w_pliku_nie_ma_jawnych_numerow_slacka_ani_rozmow(s):
    s.czas(60, dziala=True)
    root = watek_100(s, 20)
    caly(s, link=adres(MARKETING, root))
    slack_wpis.klient("T1").conversations_history(channel=ZARZAD, limit=200)
    db = slack_odebrane._db()
    for (tabela,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        for w in db.execute(f"SELECT * FROM {tabela}"):  # noqa: S608
            assert not {"T1", MARKETING, ZARZAD, ANIA, MAREK} & {x for x in w if isinstance(x, str)}
    plik = (folder_zapisu() / "wiadomosci.db").read_bytes()
    assert MARKETING.encode() not in plik and ZARZAD.encode() not in plik and b"Odpowied" not in plik


def test_zapis_z_innym_kluczem_znika_zamiast_lezec(s, monkeypatch):
    s.czas(60, dziala=True)
    watek_100(s, 3)
    slack_odebrane._zamknij()
    monkeypatch.setattr("openkamil.bazy.polaczenia._klucz", lambda: b"x" * 32)
    assert ile_zapisanych() == 0


@pytest.mark.skipif(sys.platform != "darwin", reason="Time Machine jest tylko na Macu")
def test_time_machine_nie_zabiera_zapisanych_wiadomosci(s):
    s.czas(60, dziala=True)
    s.mowi(MARKETING, ANIA, "Wpis")
    # `tmutil isexcluded` w folderze tymczasowym mówi „tak” zawsze, więc sprawdzamy sam znacznik.
    w = subprocess.run(["/usr/bin/xattr", str(folder_zapisu())], capture_output=True, text=True)  # noqa: S603
    assert "com.apple.metadata:com_apple_backup_excludeItem" in w.stdout


def test_sprawdzanie_kanalow_obejmuje_wszystkie_w_tempie_ktore_slack_przyjmie(s, monkeypatch):
    s.czas(60, dziala=True)
    for i in range(65):
        slack_odebrane._bezpiecznie("test", lambda i=i: slack_odebrane._wpisz("T1", f"C{i:04}", {"ts": "5.5"}, 9e9))
    pytane, przerwy = [], []
    monkeypatch.setattr(s, "conversations_info", lambda channel: pytane.append(channel) or {"channel": {}})
    slack_wpis.klient("T1").sprawdz_rozmowy(lambda t: przerwy.append(t))
    assert len(set(pytane)) == 65 and przerwy == [slack_odebrane.CO_ROZMOWA_S] * 64
    assert 60 / slack_odebrane.CO_ROZMOWA_S <= 25  # conversations.info: ponad 50 na minutę na wszystko
    assert ile_zapisanych() == 0
    pytane.clear()
    slack_odebrane._bezpiecznie("test", lambda: [slack_odebrane._wpisz("T1", x, {"ts": "5.5"}, 9e9) for x in ("C1", "C2")])  # fmt: skip
    slack_wpis.klient("T1").sprawdz_rozmowy(lambda t: True)  # aplikacja się zamyka
    assert len(pytane) == 1
