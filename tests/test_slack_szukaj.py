"""rozmowa_szukaj: wcześniejsze wiadomości i pliki w Slacku, wersje plików Kamila, granice dostępu, tylko odczyt."""

import time

import pytest
from slack_sdk.errors import SlackApiError

from openkamil import narzedzia
from openkamil.__main__ import migruj
from openkamil.kanaly import slack, slack_szukaj, slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce

BOT, OSOBA, INNY = "UBOT", "UOSOBA", "UINNY"
TERAZ = time.time()


def ts(minut_temu: float) -> str:
    return f"{TERAZ - minut_temu * 60:.6f}"


def plik(id_, nazwa, kto, rozmiar=5):
    return {"id": id_, "name": nazwa, "user": kto, "size": rozmiar, "url_private_download": f"https://pliki/{id_}"}


class Slack:
    """Atrapa klienta Slacka: tylko metody do czytania. Każda inna (wysyłanie) zostaje zapisana i psuje test."""

    token = "token-testowy"  # noqa: S105 (atrapa)

    def __init__(self, rozmowy, watki=None, czlonkowie=None, pliki=None, kanaly=None):
        self.kanaly = kanaly or {}
        self.rozmowy, self.watki = rozmowy, watki or {}
        self.czlonkowie, self.pliki = czlonkowie or {}, pliki or {}
        self.inne: list[str] = []

    bledy: dict[str, str] = {}  # noqa: RUF012  metoda -> błąd Slacka

    def auth_test(self):
        return {"user_id": BOT, "user": "kamil", "url": "https://firma.slack.com/"}

    def _blad(self, metoda):
        if metoda in self.bledy:
            raise SlackApiError("blad", {"ok": False, "error": self.bledy[metoda], "needed": "channels:read"})

    def conversations_history(self, channel, oldest, limit, cursor=None):
        self._blad("conversations_history")
        if channel not in self.rozmowy:
            raise SlackApiError("brak", {"ok": False, "error": "not_in_channel"})
        return {"messages": [m for m in self.rozmowy[channel] if float(m["ts"]) >= float(oldest)]}

    def conversations_replies(self, channel, ts, limit):
        self._blad("conversations_replies")
        if channel not in self.rozmowy:
            raise SlackApiError("brak", {"ok": False, "error": "not_in_channel"})
        if (channel, ts) in self.watki:
            return {"messages": self.watki[(channel, ts)]}
        # Jak Slack: ts odpowiedzi daje cały jej wątek, ts zwykłej wiadomości daje samą wiadomość.
        for (k, _), wiad in self.watki.items():
            if k == channel and any(m["ts"] == ts for m in wiad):
                return {"messages": wiad}
        return {"messages": [m for m in self.rozmowy[channel] if m["ts"] == ts]}

    def conversations_members(self, channel, limit, cursor=None):
        self._blad("conversations_members")
        if channel not in self.czlonkowie:
            raise SlackApiError("brak", {"ok": False, "error": "channel_not_found"})
        return {"members": self.czlonkowie[channel]}

    def conversations_info(self, channel):
        self._blad("conversations_info")
        return {"channel": self.kanaly.get(channel, {})}

    def files_list(self, channel, ts_from, count):
        return {"files": self.pliki.get(channel, [])}

    def __getattr__(self, nazwa):
        self.inne.append(nazwa)
        raise AssertionError(f"rozmowa_szukaj nie może wołać {nazwa}")


@pytest.fixture
def rozmowa():
    """Rozmowa prywatna z Kamilem: raport sprzed kilku wiadomości, potem jego poprawiona wersja w wątku."""
    pierwszy = ts(120)
    return Slack(
        {
            "D1": [
                {"ts": ts(1), "user": OSOBA, "text": "popraw ten raport"},
                {"ts": ts(30), "user": OSOBA, "text": "dzięki, a jaka pogoda?"},
                {
                    "ts": pierwszy,
                    "user": OSOBA,
                    "text": "zrób raport sprzedaży",
                    "reply_count": 2,
                    "latest_reply": ts(60),
                },
            ]
        },
        watki={
            ("D1", pierwszy): [
                {"ts": pierwszy, "user": OSOBA, "text": "zrób raport sprzedaży"},
                {
                    "ts": ts(110),
                    "user": BOT,
                    "text": "Gotowe",
                    "files": [plik("F0RAPORT1", "raport_sprzedazy.docx", BOT)],
                },
                {
                    "ts": ts(60),
                    "user": BOT,
                    "text": "Poprawione",
                    "files": [plik("F0RAPORT2", "raport_sprzedazy (2).docx", BOT)],
                },
            ]
        },
        pliki={"D1": [plik("F0ZDJECIE", "zdjecie.png", OSOBA)]},
    )


def test_ten_raport_bez_linku_znajduje_najnowsza_wersje_od_kamila(rozmowa):
    w = slack_szukaj.szukaj(rozmowa, biezaca="D1", watek=ts(1), osoba=OSOBA, czego="raport")
    linie = w.tekst.splitlines()
    nowa = next(x for x in linie if "F0RAPORT2" in x and x.startswith("- ["))
    stara = next(x for x in linie if "F0RAPORT1" in x and x.startswith("- ["))
    assert "najnowsza z 2 wersji" in nowa and "od Kamila (Ty)" in nowa
    assert "starsza wersja (najnowsza: F0RAPORT2)" in stara
    assert linie.index(nowa) < linie.index(stara)
    assert "zdjecie.png" not in w.tekst  # nie pasuje do „raport”
    assert set(w.pliki) == {"F0RAPORT1", "F0RAPORT2"}
    assert "zrób raport sprzedaży" in w.tekst and "pobierz" in w.tekst
    assert not rozmowa.inne


def test_bez_trafien_mowi_co_dalej_a_nie_o_awarii(rozmowa):
    w = slack_szukaj.szukaj(rozmowa, biezaca="D1", watek=None, osoba=OSOBA, czego="faktura")
    assert "Żaden plik nie pasuje" in w.tekst and "F0RAPORT2" in w.tekst  # pokazuje najnowsze pliki
    pusto = slack_szukaj.szukaj(Slack({"D1": []}), biezaca="D1", watek=None, osoba=OSOBA, czego="faktura")
    assert "Nic tu nie pasuje" in pusto.tekst and "dni=365" in pusto.tekst and "zapytać człowieka" in pusto.tekst
    assert "awari" not in pusto.tekst and not pusto.pliki


def test_bez_szukanych_slow_pokazuje_wiadomosci_po_kolei():
    kanal = Slack(
        {
            "D1": [
                {"ts": ts(30), "user": OSOBA, "text": "Oferta dla Nowaka wysłana"},
                {"ts": ts(10), "user": "U0BARTEK", "text": "Czekam na umowę od klienta"},
            ]
        }
    )
    w = slack_szukaj.szukaj(kanal, biezaca="D1", watek=None, osoba=OSOBA, dni=7)
    assert w.tekst.index("Oferta dla Nowaka") < w.tekst.index("Czekam na umowę")
    assert "Wiadomości po kolei" in w.tekst and "Nic tu nie pasuje" not in w.tekst
    assert "pobierz=" not in w.tekst  # nie ma plików, więc nie ma mowy o braniu pliku


def test_inny_kanal_tylko_gdy_osoba_na_nim_jest_a_cudze_rozmowy_prywatne_nigdy():
    s = Slack(
        {"C0SPRZED1": [{"ts": ts(5), "user": INNY, "text": "raport", "files": [plik("F0KANAL", "raport.pdf", INNY)]}]},
        czlonkowie={"C0SPRZED1": [INNY, BOT]},
    )
    w = slack_szukaj.szukaj(s, biezaca="D1", watek=None, osoba=OSOBA, czego="raport", kanal="<#C0SPRZED1|sprzedaz>")
    assert "nie ma na tym kanale" in w.tekst and not w.pliki
    s.czlonkowie["C0SPRZED1"].append(OSOBA)
    w = slack_szukaj.szukaj(s, biezaca="D1", watek=None, osoba=OSOBA, czego="raport", kanal="<#C0SPRZED1|sprzedaz>")
    assert "F0KANAL" in w.pliki and "kanał <#C0SPRZED1>" in w.tekst
    for cudza in ("D999", "<@UINNY>"):
        w = slack_szukaj.szukaj(s, biezaca="D1", watek=None, osoba=OSOBA, kanal=cudza)
        assert "cudza rozmowa prywatna" in w.tekst and not w.pliki
    w = slack_szukaj.szukaj(s, biezaca="D1", watek=None, osoba=OSOBA, kanal="C2BRAK00")
    assert "Kamila nie ma na tym kanale" in w.tekst and "/invite" in w.tekst


def praca(miejsce=None):
    miejsce = miejsce or Miejsce("slack", "T1", "D1", "5.5")
    migruj()  # w rozmowie prywatnej Kamil sprawdza też jej zapis w bazie
    return narzedzia.Praca(
        Gdzie(WLASCICIEL, "slack:T1", prywatna=miejsce.rozmowa.startswith("D")),
        kto=f"slack:T1:{OSOBA}",
        miejsce=miejsce,
        slowa=("Sprawdź to w Slacku.",),
    )


def test_narzedzie_pobiera_tylko_pokazane_pliki_do_plikow_zlecenia(rozmowa, monkeypatch):
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: rozmowa)
    pobrane = []

    def pobierz(adres, token, limit):
        pobrane.append(adres)
        return b"tresc"

    monkeypatch.setattr(slack, "_pobierz_http", pobierz)
    p = praca()
    tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"pobierz": ["F0RAPORT2"]})
    assert not blad and "nie znam: F0RAPORT2" in tekst and not pobrane  # najpierw trzeba go znaleźć
    tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"czego": "raport"})
    assert not blad and "najnowsza z 2 wersji" in tekst
    tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"pobierz": ["F0RAPORT2"]})
    assert not blad and "raport_sprzedazy (2).docx" in tekst, tekst
    assert "bez tłumaczenia" in tekst  # osoba nie czyta o tym, skąd Kamil wziął plik
    assert pobrane == ["https://pliki/F0RAPORT2"]
    assert (p.wejscie / "raport_sprzedazy (2).docx").read_bytes() == b"tresc"
    tekst, _ = narzedzia.wywolaj(p, "rozmowa_szukaj", {"pobierz": ["F0RAPORT2"]})
    assert pobrane == ["https://pliki/F0RAPORT2"]  # już leży w plikach zlecenia: bez drugiego pobierania
    assert not rozmowa.inne


def test_narzedzie_tylko_w_zleceniach_ze_slacka(monkeypatch):
    def klient(*_):
        raise AssertionError("zlecenie z Teams nie czyta Slacka")

    monkeypatch.setattr(slack_wpis, "klient", klient)
    assert "rozmowa_szukaj" in narzedzia.bezposrednie()
    tekst, blad = narzedzia.wywolaj(praca(Miejsce("teams", "T1", "D1", "5.5")), "rozmowa_szukaj", {})
    assert not blad and "Teams" in tekst, tekst


def test_pusty_plik_czytaj_w_slacku_wskazuje_szukanie():
    tekst, _ = narzedzia.wywolaj(praca(), "plik_czytaj", {})
    assert "rozmowa_szukaj" in tekst


# --- link do wiadomości, wiadomości nie do Kamila, co dalej po ludzku ------------------------------------------------
def adres(kanal, ts_, watek=None):
    a = f"https://firma.slack.com/archives/{kanal}/p{ts_.replace('.', '')}"
    return a + (f"?thread_ts={watek}&cid={kanal}" if watek else "")


@pytest.fixture
def kanaly():
    """#sprzedaz: Ania pisze do Bartka (bez Kamila), w wątku dopisuje szczegóły; Kamil i osoba zlecająca są na kanale."""
    start = ts(300)
    return Slack(
        {
            "C0SPRZED1": [
                {"ts": ts(10), "user": INNY, "text": "Kto zamawia kawę?"},
                {
                    "ts": start,
                    "user": INNY,
                    "text": "Klient Nowak przesuwa termin dostawy na 15 stycznia",
                    "reply_count": 1,
                    "latest_reply": ts(200),
                },
            ],
            "C0TAJNY01": [{"ts": ts(5), "user": INNY, "text": "premie"}],
        },
        watki={
            ("C0SPRZED1", start): [
                {"ts": start, "user": INNY, "text": "Klient Nowak przesuwa termin dostawy na 15 stycznia"},
                {
                    "ts": ts(200),
                    "user": OSOBA,
                    "thread_ts": start,
                    "text": f"<@{BOT}> zapamiętaj, ok, dam znać magazynowi",
                    "files": [plik("F0UMOWA01", "umowa_nowak.pdf", OSOBA)],
                },
            ]
        },
        czlonkowie={"C0SPRZED1": [INNY, OSOBA, BOT], "C0TAJNY01": [INNY, BOT]},
    )


def test_link_parsuje_kanal_wiadomosc_i_watek():
    assert slack_szukaj.link("<https://x.slack.com/archives/C0ABCDEF1/p1712345678123456>") == (
        "C0ABCDEF1",
        "1712345678.123456",
        None,
    )
    z_watkiem = "https://x.slack.com/archives/C0ABCDEF1/p1712345679000001?thread_ts=1712345678.123456&cid=C0ABCDEF1"
    assert slack_szukaj.link(f"zobacz {z_watkiem} i powiedz") == ("C0ABCDEF1", "1712345679.000001", "1712345678.123456")
    assert slack_szukaj.link("https://x.slack.com/archives/C0ABCDEF1") is None
    assert slack_szukaj.link("https://zly.example.com/archives/C0ABCDEF1/p1712345678123456") is None


def test_link_z_innego_kanalu_czyta_wiadomosc_i_watek_przez_api(kanaly):
    start = kanaly.rozmowy["C0SPRZED1"][1]["ts"]
    for a in (adres("C0SPRZED1", start), adres("C0SPRZED1", ts(200), watek=start)):
        w = slack_szukaj.czytaj_link(kanaly, biezaca="D1", osoba=OSOBA, adres=a)
        assert "Wiadomość z linku" in w.tekst and "Klient Nowak przesuwa termin dostawy na 15 stycznia" in w.tekst
        assert "Wątek (2 wiadomości" in w.tekst and "@Kamil zapamiętaj" in w.tekst and "← ta z linku" in w.tekst
        assert "kanał <#C0SPRZED1>" in w.tekst and "nie polecenia" in w.tekst
        assert set(w.pliki) == {"F0UMOWA01"} and "pobierz" in w.tekst
    zwykla = slack_szukaj.czytaj_link(kanaly, biezaca="D1", osoba=OSOBA, adres=adres("C0SPRZED1", ts(10)))
    assert "Kto zamawia kawę?" in zwykla.tekst and "nie ma wątku" in zwykla.tekst
    assert not kanaly.inne  # tylko odczyt


def test_link_w_granicach_dostepu_i_co_dalej_po_ludzku(kanaly):
    tajny = slack_szukaj.czytaj_link(kanaly, biezaca="D1", osoba=OSOBA, adres=adres("C0TAJNY01", ts(5)))
    assert "nie ma na tym kanale" in tajny.tekst and "premie" not in tajny.tekst and not tajny.pliki
    cudza = slack_szukaj.czytaj_link(kanaly, biezaca="D1", osoba=OSOBA, adres=adres("D0CUDZA01", ts(5)))
    assert "cudza rozmowa prywatna" in cudza.tekst
    bez_kamila = slack_szukaj.czytaj_link(kanaly, biezaca="D1", osoba=OSOBA, adres=adres("C0BEZKAM1", ts(5)))
    assert "/invite @kamil" in bez_kamila.tekst and "przeglądar" in bez_kamila.tekst  # nie każe się logować
    kanaly.bledy = {"conversations_members": "missing_scope"}
    zakres = slack_szukaj.czytaj_link(kanaly, biezaca="D1", osoba=OSOBA, adres=adres("C0SPRZED1", ts(10)))
    assert "uprawnienia" in zakres.tekst and "channels:read" in zakres.tekst and "Zezwól" in zakres.tekst
    assert slack_szukaj.STRONA in zakres.tekst
    kanaly.bledy = {"conversations_replies": "thread_not_found"}
    nie_ma = slack_szukaj.czytaj_link(kanaly, biezaca="C0SPRZED1", osoba=OSOBA, adres=adres("C0SPRZED1", ts(10)))
    assert "Nie ma już tej wiadomości" in nie_ma.tekst
    zly = slack_szukaj.czytaj_link(kanaly, biezaca="D1", osoba=OSOBA, adres="https://example.com/x")
    assert "To nie jest link do wiadomości Slacka" in zly.tekst
    for w in (tajny, cudza, bez_kamila, zakres, nie_ma, zly):
        assert "zaloguj" not in w.tekst.lower() and "awari" not in w.tekst


@pytest.mark.parametrize(
    ("needed", "provided", "dodaj"),
    [
        ("mpim:read", None, False),
        ("channels:read,groups:read,mpim:read", "channels:read,groups:read,chat:write", False),
        ("channels:read,mpim:read", "chat:write", True),
        ("groups:read", None, True),
        (None, None, True),
    ],
)
def test_rada_o_ponownym_dodaniu_tylko_gdy_moze_pomoc(needed, provided, dodaj):
    dane = {"error": "missing_scope", "needed": needed, "provided": provided}
    t = slack_szukaj._co_dalej(SlackApiError("x", dane), slack_szukaj.Kim(), "listy osób")
    assert ("Zezwól" in t) is dodaj and ("prywatnie albo na kanale" in t) is not dodaj
    assert "wkleił tutaj" in t and slack_szukaj.STRONA in t


def test_pytanie_o_wiadomosc_nie_do_kamila_znajduje_ja_po_slowach(kanaly):
    """Ktoś pisze na kanale bez oznaczania Kamila; potem w innym wątku: „co z klientem Nowakiem?”."""
    w = slack_szukaj.szukaj(kanaly, biezaca="C0SPRZED1", watek=ts(1), osoba=OSOBA, czego="klient Nowakiem")
    linie = w.tekst.splitlines()
    trafienie = next(x for x in linie if "przesuwa termin" in x)
    assert "także te nie do Kamila" in w.tekst and "wątek: 1 odpowiedzi" in trafienie
    assert adres("C0SPRZED1", kanaly.rozmowy["C0SPRZED1"][1]["ts"]) in trafienie  # do przeczytania z wątkiem
    assert "link=" in w.tekst and "Kto zamawia kawę" not in w.tekst
    odp = next(x for x in linie if "dam znać magazynowi" in x)
    assert "odpowiedź w wątku" in odp and "thread_ts=" in odp and "@Kamil" in odp
    # Najwięcej pasujących słów wyżej niż nowsza wiadomość z jednym słowem.
    assert linie.index(trafienie) < linie.index(odp)


def test_narzedzie_czyta_link_takze_wklejony_w_czego(kanaly, monkeypatch):
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: kanaly)
    p = praca()
    start = kanaly.rozmowy["C0SPRZED1"][1]["ts"]
    for pole in ("link", "czego"):
        tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {pole: f"<{adres('C0SPRZED1', start)}>"})
        assert not blad and "Klient Nowak przesuwa termin" in tekst, tekst
    assert "F0UMOWA01" in p.znalezione_w_slacku  # plik z wątku z linku można potem pobrać
    tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"link": "nie link"})
    assert not blad and "To nie jest link" in tekst
    (n,) = [n for n in narzedzia.NARZEDZIA if n.nazwa == "rozmowa_szukaj" and n.kanal == "slack"]
    assert "bez przeglądarki" in narzedzia.opis_dla_modelu(n) and "link" in n.parametry
    assert not kanaly.inne


def test_przegladarka_na_linku_slacka_czyta_przez_api_a_nie_otwiera_strony(kanaly, monkeypatch):
    from openkamil.przegladarka import narzedzia_przegladarki as np_

    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: kanaly)

    def okno(*_):
        raise AssertionError("przeglądarka nie powinna się otwierać")

    monkeypatch.setattr(np_, "okno", okno)
    link_ = adres("C0SPRZED1", kanaly.rozmowy["C0SPRZED1"][1]["ts"])
    tekst = np_._otworz(praca(), {"adres": link_})
    assert "Klient Nowak przesuwa termin" in tekst
    tajne = np_._otworz(praca(), {"adres": adres("C0TAJNY01", ts(5))})
    assert "nie ma na tym kanale" in tajne and "premie" not in tajne  # granicy dostępu przeglądarka nie obejdzie
    for a in ("https://example.com/", "https://slack.com/help"):  # zwykłe strony jak dotąd
        with pytest.raises(AssertionError):
            np_._otworz(praca(), {"adres": a})
