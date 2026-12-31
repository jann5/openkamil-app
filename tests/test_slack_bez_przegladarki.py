"""Slack bez przeglądarki: cały długi wątek, szukanie wszędzie, osoby i kanały, odpowiedź w wątku, reakcje i granice."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from slack_sdk.errors import SlackApiError

from openkamil import config, narzedzia, slack_narzedzia, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.kanaly import brak, slack_kanal, slack_szukaj, slack_ustalenia, slack_wpis, slack_wszedzie, tozsamosc
from openkamil.kanaly.brak import Brak
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.przegladarka import narzedzia_przegladarki
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import pochodzenie

SZEF, ANIA, MAREK, KAMIL = "U0SZEF001", "U0ANIA001", "U0MAREK01", "U0KAMIL01"
MARKETING, ZARZAD, BIURO, OGOLNY = "C0MARKET1", "C0ZARZAD1", "C0BIURO01", "C0OGOLNY1"
LUDZIE = {SZEF: "Janek Kowal", ANIA: "Ania Nowak", MAREK: "Marek Lis", KAMIL: "Kamil"}


def ts(minut_temu, i=0):
    return f"{(datetime.now(UTC) - timedelta(minutes=minut_temu)).timestamp() + i:.6f}"


class Odpowiedz(dict):
    headers = {}  # noqa: RUF012


def blad(kod, **naglowki):
    o = Odpowiedz(ok=False, error=kod)
    o.headers = {k.replace("_", "-"): v for k, v in naglowki.items()}
    return SlackApiError(kod, o)


class Zegar:
    """Czas stoi, dopóki ktoś nie śpi: test limitu na minutę trwa ułamek sekundy."""

    def __init__(self):
        self.t, self.spane = 1000.0, []

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.spane.append(s)
        self.t += s

    def time(self):
        return datetime.now(UTC).timestamp()


class Slack:
    """Slack dużej aplikacji. `mala`: jak u aplikacji spoza Marketplace, jedno zapytanie na minutę i 15 wiadomości."""

    token = "t"  # noqa: S105

    def __init__(self, zegar):
        self.zegar, self.mala = zegar, False
        self.kanaly = {
            MARKETING: {
                "id": MARKETING,
                "name": "marketing",
                "is_member": True,
                "topic": {"value": "Kampanie i targi"},
            },
            ZARZAD: {"id": ZARZAD, "name": "zarzad", "is_member": True, "is_private": True},
            BIURO: {"id": BIURO, "name": "biuro", "is_member": True},
            OGOLNY: {"id": OGOLNY, "name": "ogolny", "is_member": False},
        }
        self.sklad = {
            MARKETING: [SZEF, ANIA, MAREK, KAMIL], ZARZAD: [SZEF, KAMIL], BIURO: [MAREK, KAMIL], OGOLNY: [SZEF, ANIA],
        }  # fmt: skip
        self.wiad = {k: [] for k in self.kanaly}
        self.pliki, self.wpisy, self.reakcje = [], [], []
        self.bledy, self.ostatnio, self.wolania = {}, {}, []

    def napisz(self, kanal, kto, tekst, t, watek=None, **pola):
        m = {"ts": t, "user": kto, "text": tekst, **pola}
        if watek:
            m["thread_ts"] = watek
            root = next(x for x in self.wiad[kanal] if x["ts"] == watek)
            root.update(thread_ts=watek, reply_count=root.get("reply_count", 0) + 1, latest_reply=t)
        self.wiad.setdefault(kanal, []).append(m)
        return t

    def _(self, metoda, kanal=None):
        self.wolania.append(metoda)
        if metoda in self.bledy:
            raise blad(self.bledy[metoda])
        if kanal is not None and KAMIL not in self.sklad.get(kanal, [KAMIL] if kanal.startswith("D") else []):
            raise blad("not_in_channel" if kanal in self.kanaly else "channel_not_found")
        if self.mala and metoda in ("conversations_history", "conversations_replies"):
            czeka = self.ostatnio.get(metoda, -99.0) + 60 - self.zegar.t
            if czeka > 0:
                raise blad("ratelimited", Retry_After=str(int(czeka) or 1))
            self.ostatnio[metoda] = self.zegar.t

    def _strona(self, wiad, limit, cursor):
        ile, i = min(limit, 15) if self.mala else limit, int(cursor or 0)
        dalej = str(i + ile) if i + ile < len(wiad) else ""
        return {"messages": wiad[i : i + ile], "response_metadata": {"next_cursor": dalej}}

    def auth_test(self):
        return {"user_id": KAMIL, "user": "kamil", "url": "https://firma.slack.com/"}

    def users_list(self, limit=200, cursor=None):
        self._("users_list")
        return {"members": [{"id": i, "real_name": n, "is_bot": i == KAMIL,
                             "profile": {"title": "Kierowca" if i == MAREK else ""}} for i, n in LUDZIE.items()]}  # fmt: skip

    def users_info(self, user):
        return {"user": {"id": user, "real_name": LUDZIE.get(user, user), "profile": {}}}

    def users_conversations(self, user=None, **_):
        self._("users_conversations")
        return {"channels": [k for i, k in self.kanaly.items() if user in self.sklad[i]]}

    def conversations_list(self, **_):
        return {"channels": list(self.kanaly.values())}

    def conversations_info(self, channel):
        return {"channel": {"is_private": False, **self.kanaly.get(channel, {"id": channel})}}

    def conversations_open(self, users):
        self._("conversations_open")
        return {"channel": {"id": {SZEF: "D0SZEF001", ANIA: "D0ANIA001"}.get(users, "D0INNA001")}}

    def conversations_members(self, channel, limit, cursor=None):
        self._("conversations_members", channel)
        return {"members": self.sklad[channel]}

    def conversations_history(self, channel, oldest="0", latest="9999999999", limit=100, cursor=None):
        self._("conversations_history", channel)
        w = [m for m in self.wiad.get(channel, []) if m.get("thread_ts") in (None, m["ts"])]
        w = [m for m in w if float(oldest) <= float(m["ts"]) <= float(latest)]
        return self._strona(sorted(w, key=lambda m: -float(m["ts"])), limit, cursor)

    def conversations_replies(self, channel, ts, limit=100, cursor=None):
        self._("conversations_replies", channel)
        m = next((m for m in self.wiad[channel] if m["ts"] == ts), None)
        if m is None:
            raise blad("thread_not_found")
        root = m.get("thread_ts") or ts
        w = [x for x in self.wiad[channel] if x["ts"] == root or x.get("thread_ts") == root]
        return self._strona(sorted(w, key=lambda m: float(m["ts"])), limit, cursor)

    def files_list(self, ts_from, count, channel=None, user=None):
        return {"files": self.pliki}

    def files_info(self, file):
        f = next((f for f in self.pliki if f["id"] == file), None)
        if f is None:
            raise blad("file_not_found")
        return {"file": f}

    def chat_postMessage(self, channel, text, thread_ts=None, **_):  # noqa: N802
        self.wpisy.append((channel, text, thread_ts))
        return {"ok": True, "channel": channel, "ts": "100.1"}

    def reactions_add(self, channel, timestamp, name):
        self._("reactions_add")
        self.reakcje.append((channel, timestamp, name))
        return {"ok": True}

    def reactions_remove(self, channel, timestamp, name):
        self._("reactions_remove")
        self.reakcje.remove((channel, timestamp, name))
        return {"ok": True}


@pytest.fixture
def slack(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    zegar = Zegar()
    s = Slack(zegar)
    for modul, nazwy in ((slack_wpis, ("_osoby", "_nazwy", "_ludzie", "_listy")),):
        for n in nazwy:
            monkeypatch.setattr(modul, n, {})
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: s if zespol == "T1" else None)
    for modul in (slack_ustalenia, slack_szukaj, slack_wszedzie):
        monkeypatch.setattr(
            modul, "time", SimpleNamespace(monotonic=zegar.monotonic, sleep=zegar.sleep, time=zegar.time)
        )
    monkeypatch.setattr(slack_kanal, "_wspolne_z", lambda c, osoba: {k for k in s.kanaly if osoba in s.sklad[k]})
    monkeypatch.setattr(tozsamosc, "_SKAD", {**dict.fromkeys(tozsamosc._SKAD, lambda: None), "slack": lambda: ("T1", SZEF)})  # fmt: skip
    return s


def z_aplikacji(*slowa, **pola):
    return narzedzia.Praca(Gdzie("wlasciciel", "aplikacja", prywatna=True), slowa=slowa, **pola)


def ze_slacka(osoba=ANIA, rozmowa=MARKETING, watek="5.5", *slowa):
    prywatna = rozmowa.startswith("D")
    kto = f"slack:T1:{osoba}"
    return narzedzia.Praca(
        Gdzie(kto, "slack:T1", autor=osoba, prywatna=prywatna),
        kto=kto,
        miejsce=Miejsce("slack", "T1", rozmowa, watek),
        slowa=slowa or (("Sprawdź to w Slacku.",) if watek else ()),  # bez wątku działa tylko stałe zadanie
    )


def wolaj(p, nazwa, **a):
    if nazwa == "slack_zareaguj":  # z katalogu, jak w prawdziwym zleceniu
        return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a})
    return narzedzia.wywolaj(p, nazwa, a)


def adres(kanal, t, watek=None):
    return f"https://firma.slack.com/archives/{kanal}/p{t.replace('.', '')}" + (
        f"?thread_ts={watek}&cid={kanal}" if watek else ""
    )


def dlugi_watek(s, ile=120, kanal=MARKETING):
    root = s.napisz(kanal, ANIA, "Targi w marcu: ustalmy wszystko tutaj", ts(600))
    for i in range(1, ile + 1):
        s.napisz(kanal, (MAREK, ANIA)[i % 2], f"Odpowiedź numer {i}.", ts(500, i), watek=root)
    return root


def do_konca(p, **pierwsze):
    """Tak czyta model: rozmowa_cala, a potem dalej=true, aż wynik powie, że to koniec."""
    t, zle = wolaj(p, "rozmowa_cala", **pierwsze)
    calosc, razy = [t], 1
    while not zle and "To już koniec" not in t:
        t, zle = wolaj(p, "rozmowa_cala", dalej=True)
        calosc.append(t)
        razy += 1
        assert razy < 40, t
    assert not zle, t
    return "\n".join(calosc)


# --- czytanie ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("skad", ["aplikacja", "slack"])
def test_watek_120_odpowiedzi_z_linku_do_ostatniej_wiadomosci(slack, skad):
    root = dlugi_watek(slack)
    p = z_aplikacji() if skad == "aplikacja" else ze_slacka(rozmowa="D0ANIA001")
    ostatnia = next(m["ts"] for m in slack.wiad[MARKETING] if m["text"] == "Odpowiedź numer 120.")
    t = do_konca(p, link=adres(MARKETING, ostatnia, watek=root))
    assert all(f"Odpowiedź numer {i}." in t for i in range(1, 121)) and "Targi w marcu" in t
    assert slack.wolania.count("conversations_replies") == 1


def test_mala_aplikacja_dostaje_caly_watek_po_trochu_i_wie_co_robic(slack):
    """Slack klienta: 15 wiadomości na minutę. Nic nie ginie, a każda część mówi, ile już jest i co dalej."""
    slack.mala = True
    root = dlugi_watek(slack, 100)
    p = z_aplikacji()
    t, zle = wolaj(p, "rozmowa_cala", link=adres(MARKETING, root))
    assert not zle and "przeczytałem 15 z 101" in t and "dalej=true" in t and "To już koniec" not in t
    assert slack.zegar.spane == []  # początek od razu, bez czekania
    calosc = t + do_konca(p, dalej=True)
    assert all(f"Odpowiedź numer {i}." in calosc for i in range(1, 101))
    assert max(slack.zegar.spane) <= slack_ustalenia.CZEKAJ_DALEJ_S and slack.zegar.t - 1000 <= 7 * 61
    numery = [w.tekst for w in p.rozmowa_do_ustalen.ludzi]
    assert len(numery) == len(set(numery)) == 101  # bez dubli, więc numery do ustaleń się zgadzają


def test_kanal_z_okresu_z_watkami_u_malej_aplikacji(slack):
    slack.mala = True
    for i in range(40):
        slack.napisz(MARKETING, ANIA, f"Wpis {i}.", ts(300, i))
    root = slack.napisz(MARKETING, MAREK, "Kto jedzie na targi?", ts(100))
    slack.napisz(MARKETING, ANIA, "Ja jadę", ts(90), watek=root)
    t = do_konca(z_aplikacji(), kanal="#marketing", dni=3)
    assert all(f"Wpis {i}." in t for i in range(40)) and "Ja jadę" in t


def test_watek_z_samymi_wpisami_kamila_tez_sie_czyta(slack):
    root = slack.napisz(MARKETING, KAMIL, "Raport tygodnia: 12 zamówień", ts(50))
    slack.napisz(MARKETING, KAMIL, "Poprawka: 13 zamówień", ts(40), watek=root)
    t, zle = wolaj(z_aplikacji(), "rozmowa_cala", link=adres(MARKETING, root))
    assert not zle and "12 zamówień" in t and "13 zamówień" in t


@pytest.mark.parametrize(
    "wzor",
    [
        "https://firma.slack.com/archives/{k}/p{p}",
        "https://firma.slack.com/archives/{k}/p{p}?thread_ts={t}&cid={k}",
        "https://app.slack.com/client/T0FIRMA01/{k}/p{p}",
        "https://app.slack.com/client/T0FIRMA01/{k}/thread/{k}-{t}",
        "slack://channel?team=T0FIRMA01&id={k}&message={t}",
        "<https://firma.slack.com/archives/{k}/p{p}|wątek o targach>",
    ],
)
def test_kazdy_zapis_linku_do_watku_czyta_sie_od_razu(slack, wzor):
    root = dlugi_watek(slack, 3)
    link = wzor.format(k=MARKETING, t=root, p=root.replace(".", ""))
    t, zle = wolaj(z_aplikacji(), "rozmowa_cala", link=link)
    assert not zle and "Odpowiedź numer 3." in t and "To już koniec" in t


@pytest.mark.parametrize("link", [f"https://firma.slack.com/archives/{MARKETING}", f"https://app.slack.com/client/T0FIRMA01/{MARKETING}"])  # fmt: skip
def test_link_do_samego_kanalu_czyta_kanal(slack, link):
    slack.napisz(MARKETING, ANIA, "Baner jest gotowy", ts(20))
    for narzedzie in ("rozmowa_cala", "slack_szukaj"):
        t, zle = wolaj(z_aplikacji(), narzedzie, link=link)
        assert not zle and "Baner jest gotowy" in t


def test_plik_z_wiadomosci_trafia_do_plikow_zlecenia(slack, monkeypatch, tmp_path):
    plik = {"id": "F0UMOWA01", "name": "umowa.txt", "user": ANIA, "size": 5, "channels": [MARKETING],
            "url_private_download": "https://files.slack.com/umowa.txt", "timestamp": int(float(ts(20)))}  # fmt: skip
    slack.pliki = [plik]
    root = slack.napisz(MARKETING, ANIA, "Umowa do podpisu", ts(20), files=[plik])
    monkeypatch.setattr("openkamil.kanaly.slack._pobierz_http", lambda adres, token, limit: b"tresc")
    for narzedzie, a in (("rozmowa_cala", {"link": adres(MARKETING, root)}), ("slack_szukaj", {"czego": "umowa"}),
                         ("slack_szukaj", {"link": "https://firma.slack.com/files/U0ANIA001/F0UMOWA01/umowa.txt"})):  # fmt: skip
        p = z_aplikacji(wejscie=tmp_path / narzedzie / str(len(str(a))))
        p.wejscie.mkdir(parents=True)
        t, zle = wolaj(p, narzedzie, **a)
        assert not zle and "F0UMOWA01" in t, t
        t, zle = wolaj(p, narzedzie, pobierz=["F0UMOWA01"])
        assert not zle and [f.read_bytes() for f in p.wejscie.glob("*umowa*")] == [b"tresc"], t


# --- szukanie ---------------------------------------------------------------------------------------------------------
def test_szuka_po_wszystkich_kanalach_osoby_a_nie_po_cudzych(slack):
    root = slack.napisz(MARKETING, ANIA, "Faktura za stoisko", ts(50))
    slack.napisz(MARKETING, MAREK, "Faktura zapłacona wczoraj", ts(40), watek=root)
    slack.napisz(ZARZAD, SZEF, "Faktura dla zarządu", ts(30))
    slack.napisz(BIURO, MAREK, "Faktura za prąd", ts(20))
    t, zle = wolaj(z_aplikacji(), "slack_szukaj", czego="faktura")
    assert not zle and "stoisko" in t and "zapłacona" in t and "zarządu" in t and adres(MARKETING, root) in t
    assert "prąd" not in t and "#biuro" not in t  # właściciela tam nie ma
    assert "#ogolny" in t and "/invite" in t  # tu jest on, a Kamila nie ma: wynik mówi, co zrobić
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", czego="faktura", od_kogo="Marek Lis")
    assert "zapłacona" in t and "stoisko" not in t


def test_z_kanalu_publicznego_nie_wyplywa_kanal_zamkniety(slack):
    slack.napisz(ZARZAD, SZEF, "Premie: Ania 5000", ts(30))
    slack.napisz(MARKETING, SZEF, "Premie omówimy", ts(20))
    prywatnie, _ = wolaj(ze_slacka(SZEF, "D0SZEF001"), "slack_szukaj", czego="premie")
    assert "Ania 5000" in prywatnie
    na_kanale, _ = wolaj(ze_slacka(SZEF, MARKETING), "slack_szukaj", czego="premie")
    assert "Ania 5000" not in na_kanale and "omówimy" in na_kanale and "zarzad" not in na_kanale
    for a in ({"kanal": "#zarzad"}, {"link": adres(ZARZAD, slack.wiad[ZARZAD][0]["ts"])}):
        t, _ = wolaj(ze_slacka(SZEF, MARKETING), "slack_szukaj", czego="premie", **a)
        assert "Ania 5000" not in t and "nie mają dostępu" in t
    t, _ = wolaj(ze_slacka(ANIA, "D0ANIA001"), "slack_szukaj", czego="premie", kanal="#zarzad")
    assert "Ania 5000" not in t


def test_kanal_z_goscmi_z_innej_firmy_widzi_tylko_siebie(slack):
    slack.kanaly[MARKETING]["is_ext_shared"] = True
    slack.kanaly[BIURO] = {**slack.kanaly[BIURO], "is_member": True}
    slack.sklad[BIURO].append(ANIA)
    slack.napisz(BIURO, MAREK, "Kod do sejfu 1234", ts(20))
    t, _ = wolaj(ze_slacka(ANIA, MARKETING), "slack_szukaj", czego="kod sejfu")
    assert "1234" not in t


def test_cudza_rozmowa_prywatna_nigdy_a_wlasna_tylko_prywatnie(slack):
    slack.napisz("D0SZEF001", SZEF, "Zwolnienie Marka w styczniu", ts(20))
    link = adres("D0SZEF001", slack.wiad["D0SZEF001"][0]["ts"])
    for p in (ze_slacka(ANIA, "D0ANIA001"), ze_slacka(SZEF, MARKETING)):
        for narzedzie in ("rozmowa_cala", "slack_szukaj", "rozmowa_szukaj"):
            t, _ = wolaj(p, narzedzie, link=link)
            assert "Zwolnienie" not in t and "prywatna" in t, (narzedzie, t)
    t, zle = wolaj(z_aplikacji(), "rozmowa_cala", link=link)
    assert not zle and "Zwolnienie Marka" in t


def test_rozmowa_prywatna_znana_tylko_po_numerze_osoby(slack):
    """Stałe zadanie do właściciela w Slacku bez im:write ma za miejsce numer osoby (U…), a nie rozmowy (D…)."""
    slack.napisz(ZARZAD, SZEF, "Budżet na druk 7 tysięcy", ts(30))
    u_siebie, _ = wolaj(ze_slacka(SZEF, SZEF, None), "slack_szukaj", czego="budżet druk")
    assert "7 tysięcy" in u_siebie
    t, _ = wolaj(ze_slacka(SZEF, SZEF, None), "slack_szukaj", kanal=ZARZAD)
    assert "7 tysięcy" in t
    for kanal in ({}, {"kanal": ZARZAD}):  # rozmowa kogoś innego nie jest rozmową zlecającego
        u_ani, _ = wolaj(ze_slacka(SZEF, ANIA, None), "slack_szukaj", czego="budżet druk", **kanal)
        assert "7 tysięcy" not in u_ani


@pytest.mark.parametrize("otwiera", [True, False])  # False: Slack bez im:write
@pytest.mark.parametrize("skad", ["stałe zadanie", "zgoda właściciela"])
def test_w_rozmowie_innej_osoby_widac_tylko_to_co_ona_moze_zobaczyc(slack, otwiera, skad):
    """Zlecenie właściciela, którego wynik czyta ktoś inny w swojej rozmowie prywatnej (D…)."""
    if not otwiera:
        slack.bledy["conversations_open"] = "missing_scope"
    t0 = slack.napisz(ZARZAD, SZEF, "Budżet na druk 7 tysięcy", ts(30))
    slack.napisz(MARKETING, SZEF, "Budżet na targi 2 tysiące", ts(29))
    slack.napisz("D0ANIA001", ANIA, "Ile mamy budżetu?", ts(20))
    slack.napisz("D0SZEF001", SZEF, "hej", ts(20))

    def zlecenie(rozmowa):
        p = ze_slacka(SZEF, rozmowa, None)
        if skad == "stałe zadanie":
            p.rutyna = 7
        else:
            p.od_innej = ANIA
        return p

    link = adres(ZARZAD, t0)
    for narzedzie in ("slack_szukaj", "rozmowa_szukaj", "rozmowa_cala"):
        for a in ({"czego": "budżet"}, {"czego": "budżet", "kanal": ZARZAD}, {"link": link}):
            if narzedzie == "rozmowa_cala" and "link" not in a:
                continue
            t, _ = wolaj(zlecenie("D0ANIA001"), narzedzie, **a)
            assert "7 tysięcy" not in t, (narzedzie, a)
    t, zle = wolaj(zlecenie("D0ANIA001"), "slack_zareaguj", link=link, emotka="+1")
    assert zle and "7 tysięcy" not in t and not slack.reakcje
    # Strona Slacka jest zalogowana na właściciela, więc też nie jest obejściem, nawet gdy API czegoś nie pokaże.
    slack.sklad[ZARZAD].remove(KAMIL)
    for rozmowa in ("D0ANIA001", ANIA):
        t, otworz = slack_narzedzia.zamiast_strony(zlecenie(rozmowa), link)
        assert not otworz and "7 tysięcy" not in t, rozmowa
    slack.sklad[ZARZAD].append(KAMIL)
    t, _ = wolaj(zlecenie("D0ANIA001"), "slack_szukaj", czego="budżet")
    assert "2 tysiące" in t  # to, co ona może zobaczyć, dostaje dalej
    t, _ = wolaj(zlecenie("D0SZEF001"), "slack_szukaj", czego="budżet")
    assert "7 tysięcy" in t and "2 tysiące" in t  # u siebie właściciel widzi wszystko, co jego


def test_rozmowa_prywatna_nie_wiadomo_czyja_mowi_co_zrobic(slack):
    slack.bledy["conversations_open"] = "missing_scope"
    slack.napisz(ZARZAD, SZEF, "Budżet na druk 7 tysięcy", ts(30))
    p = ze_slacka(SZEF, "D0NOWA001", None)
    p.rutyna = 7
    t, zle = wolaj(p, "slack_szukaj", czego="budżet")
    assert zle and "7 tysięcy" not in t and "napisze tu do Kamila" in t


def test_mala_aplikacja_mowi_ktorych_kanalow_nie_sprawdzila(slack):
    slack.mala = True
    slack.napisz(MARKETING, ANIA, "Targi w marcu", ts(20))
    t, zle = wolaj(z_aplikacji(), "slack_szukaj", czego="marketing targi")
    assert not zle and "Targi w marcu" in t  # kanał z nazwą z pytania idzie pierwszy
    assert "Nie sprawdziłem: #zarzad" in t and "rozmowa_cala" in t


def test_osoba_i_kanal(slack):
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", co="osoby", czego="Marek")
    assert f"Marek Lis, Kierowca · <@{MAREK}>" in t and "Ania" not in t
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", co="osoby", czego="kierowca")
    assert "Marek Lis" in t
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", co="kanaly", czego="targi")
    assert f"<#{MARKETING}|marketing>" in t and "zarzad" not in t
    t, _ = wolaj(ze_slacka(SZEF, MARKETING), "slack_szukaj", co="kanaly")
    assert "zarzad" not in t and "ogolny" in t and "Kamila tam nie ma" in t
    t, _ = wolaj(z_aplikacji(), "slack_szukaj", co="osoby", czego="Zenobia")
    assert "Nie ma w tym Slacku osoby" in t


def test_nie_wlasciciel_i_wspolna_rozmowa_poza_slackiem_nie_czytaja(slack):
    slack.napisz(MARKETING, ANIA, "Baner jest gotowy", ts(20))
    obcy = narzedzia.Praca(Gdzie("teams:X:ola", "teams:X", prywatna=True), kto="teams:X:ola",
                           miejsce=Miejsce("teams", "X", "a", "1"))  # fmt: skip
    wspolna = narzedzia.Praca(Gdzie("wlasciciel", "teams:X"), miejsce=Miejsce("teams", "X", "kanal", "1"))
    for p in (obcy, wspolna):
        with pytest.raises(BladPamieci) as e:
            slack_narzedzia._szukaj(p, {"czego": "baner"})
        assert isinstance(e.value.args[0], Brak) and "Baner" not in str(e.value)


# --- pisanie i reakcje ------------------------------------------------------------------------------------------------
def test_odpowiedz_w_watku_zlecona_wprost_idzie_od_razu(slack):
    root = dlugi_watek(slack, 3)
    odp = slack.wiad[MARKETING][-1]["ts"]
    slowa = "Odpisz w tym wątku, że stoisko zamówione"
    t, zle = wolaj(z_aplikacji(slowa), "slack_napisz", watek=adres(MARKETING, odp, root), tekst="Stoisko zamówione.",
                   **{narzedzia.ZGODA: slowa})  # fmt: skip
    assert not zle and slack.wpisy == [(MARKETING, "Stoisko zamówione.", root)], t
    assert "wątku na kanale" in t


def test_odpowiedz_ktorej_nikt_nie_zlecil_czeka_na_karte(slack):
    root = dlugi_watek(slack, 3)
    p = z_aplikacji("Co słychać na marketingu?")
    t, zle = wolaj(p, "slack_napisz", watek=adres(MARKETING, root), tekst="Zapłaćcie fakturę.")
    assert not zle and "czeka na zgodę" in t and slack.wpisy == []
    sz = szkice.szkic(p.szkice[0])
    assert sz.tytul == "Odpowiedzieć w wątku na kanale #marketing w Slacku"
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok and slack.wpisy == [(MARKETING, "Zapłaćcie fakturę.", root)]


def test_odpowiedz_w_watku_na_kanale_na_ktorym_osoby_nie_ma(slack):
    t0 = slack.napisz(ZARZAD, SZEF, "Premie", ts(20))
    t, zle = wolaj(ze_slacka(ANIA, "D0ANIA001"), "slack_napisz", watek=adres(ZARZAD, t0), tekst="Hej")
    assert zle and slack.wpisy == [] and "nie ma na tym kanale" in t and "Premie" not in t


def test_reakcja_na_prosbe_od_razu_bez_prosby_karta(slack):
    root = slack.napisz(MARKETING, ANIA, "Baner jest gotowy", ts(20))
    slowa = "Daj kciuk pod wiadomością Ani o banerze"
    a = {"link": adres(MARKETING, root), "emotka": "👍"}
    t, zle = wolaj(z_aplikacji(slowa), "slack_zareaguj", **a, **{narzedzia.ZGODA: slowa})
    assert not zle and slack.reakcje == [(MARKETING, root, "+1")], t
    p = z_aplikacji("Co z banerem?")
    t, zle = wolaj(p, "slack_zareaguj", **{**a, "emotka": ":tada:"})
    assert not zle and "czeka na zgodę" in t and len(slack.reakcje) == 1
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok and slack.reakcje[-1] == (MARKETING, root, "tada")
    slowa = "Zdejmij swój kciuk"
    wolaj(z_aplikacji(slowa), "slack_zareaguj", **a, zdejmij=True, **{narzedzia.ZGODA: slowa})
    assert slack.reakcje == [(MARKETING, root, "tada")]


@pytest.mark.parametrize(
    ("kod", "co"),
    [("already_reacted", "już tam jest"), ("invalid_name", "emotki"), ("missing_scope", "uprawnienia"), ("is_archived", "zarchiwizowany")],
)  # fmt: skip
def test_reakcja_mowi_co_poszlo_nie_tak(slack, kod, co):
    root = slack.napisz(MARKETING, ANIA, "Baner jest gotowy", ts(20))
    slack.bledy["reactions_add"] = kod
    slowa = "Daj kciuk pod banerem"
    t, _ = wolaj(z_aplikacji(slowa), "slack_zareaguj", link=adres(MARKETING, root), emotka="+1",
                 **{narzedzia.ZGODA: slowa})  # fmt: skip
    assert co in t and slack.reakcje == []


# --- przeglądarka jako droga zapasowa ---------------------------------------------------------------------------------
def test_strona_slacka_otwiera_sie_tylko_gdy_api_nie_pokaze_i_tylko_wlascicielowi(slack, monkeypatch):
    otwarte = []
    monkeypatch.setattr(narzedzia_przegladarki, "_otworz_w_oknie", lambda p, a: otwarte.append(a["adres"]) or "strona")
    otworz = narzedzia_przegladarki._otworz
    slack.napisz(MARKETING, ANIA, "Baner jest gotowy", ts(20))
    kanal = f"https://app.slack.com/client/T0FIRMA01/{MARKETING}"
    assert "Baner jest gotowy" in otworz(z_aplikacji(), {"adres": kanal}) and otwarte == []

    bez_kamila = f"https://app.slack.com/client/T0FIRMA01/{OGOLNY}"
    t = otworz(z_aplikacji(), {"adres": bez_kamila})
    assert otwarte == [bez_kamila] and "/invite" in t and "strona" in t  # powód i strona, na której to widać
    t = otworz(ze_slacka(ANIA, "D0ANIA001"), {"adres": bez_kamila})  # w przeglądarce jest konto właściciela
    assert len(otwarte) == 1 and "/invite" in t
    t = otworz(ze_slacka(SZEF, MARKETING), {"adres": f"https://app.slack.com/client/T0FIRMA01/{ZARZAD}"})
    assert len(otwarte) == 1 and "nie mają dostępu" in t  # granicy nie obchodzi się stroną
    otworz(z_aplikacji(), {"adres": "https://example.com/"})
    assert otwarte[-1] == "https://example.com/"


def test_wzor_braku_pasuje_do_kazdego_komunikatora():
    """Rodzaj braku, a nie nazwa kanału ani kod błędu, mówi, czy strona pomoże."""
    pomaga = {brak.BEZ_KAMILA, brak.UPRAWNIENIE, brak.POLACZENIE, brak.BLAD}
    for rodzaj in (brak.BEZ_KAMILA, brak.UPRAWNIENIE, brak.POLACZENIE, brak.BLAD, brak.PRZERWA, brak.NIE_WOLNO,
                   brak.NIE_MA, brak.ZLE_PODANE):  # fmt: skip
        assert brak.pomoze_strona(Brak("Nie widzę.", rodzaj)) is (rodzaj in pomaga)
    assert str(Brak("Nie widzę.", brak.BLAD)) == "Nie widzę." and not brak.pomoze_strona("zwykły tekst")


# --- opisy, z których korzysta model ----------------------------------------------------------------------------------
def test_narzedzia_slacka_sa_widoczne_od_razu_takze_poza_slackiem(slack):
    p = z_aplikacji()
    widoczne = {n.nazwa: n for n in narzedzia._wszystkie() if n.dostepne(p)}
    for nazwa in ("rozmowa_cala", "slack_szukaj", "slack_zareaguj", "slack_napisz"):
        assert nazwa in widoczne, nazwa
    for nazwa in ("rozmowa_cala", "slack_szukaj"):
        assert not widoczne[nazwa].w_katalogu and "bez przeglądarki" in narzedzia.opis_dla_modelu(widoczne[nazwa])


def test_szukanie_wszedzie_liczy_sie_jako_inna_rozmowa(slack):
    p = ze_slacka(SZEF, MARKETING)
    assert pochodzenie.z_narzedzia(p, "slack_szukaj", {"czego": "premie"})
    assert pochodzenie.z_narzedzia(p, "slack_szukaj", {"link": adres(ZARZAD, "1712345678.123456")})
    assert not pochodzenie.z_narzedzia(p, "slack_szukaj", {"co": "osoby", "czego": "Marek"})
    assert not pochodzenie.z_narzedzia(p, "slack_szukaj", {"kanal": f"<#{MARKETING}|marketing>"})
    assert zgody.SLACK_WPIS in narzedzia_zakresu("slack_zareaguj")


def narzedzia_zakresu(nazwa):
    from openkamil import zakres

    return zakres._RODZAJE[nazwa]
