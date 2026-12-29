"""Zamknięty kanał i prywatna pamięć w Slacku, gdy odpowiedź czyta ktoś inny niż osoba, która zleca.

Rozmowa prywatna z Kamilem nie zawsze jest rozmową zlecającego: prośbę innej osoby wykonuje po karcie właściciel konta,
a wiadomość na numer osoby (U…) czyta ta osoba. Każda droga ma ten sam sekret i żadna nie może go tam pokazać."""

from dataclasses import replace
from datetime import UTC, timedelta
from types import SimpleNamespace

import pytest

from openkamil import config, narzedzia, po_zgodzie, przeczytane, rutyny, slack_narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.kanaly import slack_szukaj, slack_wpis, zewnetrzne
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa, zlecenie_w_watku
from openkamil.rutyny import czekanie, narzedzia_rutyn, odbiorca_pliku
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_rutyny import START, WARSZAWA, rutyna, swiat  # noqa: F401
from tests.test_slack_szukaj import BOT, Slack, adres, ts

SEKRET = "premia 7777"
OSOBA, INNY = "U0OLA0001", "U0BARTEK1"
ZARZAD, OGOLNY = "C0ZARZAD1", "C0OGOLNY1"
JA = f"slack:T1:{OSOBA}"
MOJA = Gdzie("wlasciciel", "slack:T1", autor=OSOBA, prywatna=True)
CUDZA = replace(MOJA, prywatna=False)
OBCA = po_zgodzie.INNA_OSOBA


class SlackZWpisami(Slack):
    """Czytanie jak w testach szukania, do tego konta osób i wysłane wiadomości."""

    base_url = "https://slack.test/"

    def __init__(self, tam, prywatny, d1):
        super().__init__(
            {
                ZARZAD: [{"ts": ts(5), "user": OSOBA, "text": SEKRET}],
                OGOLNY: [],
                "D1": [{"ts": ts(9), "user": d1, "text": "hej"}],
            },
            czlonkowie={ZARZAD: list(tam), OGOLNY: [OSOBA, INNY, BOT]},
            kanaly={
                ZARZAD: {"name": "zarzad", "is_private": prywatny},
                OGOLNY: {"name": "ogolny", "is_private": False},
            },
        )
        self.wpisy, self.goscie, self.d1 = [], set(), d1
        self.plik = {"id": "F0PREMIE1", "name": "premie 7777.xlsx", "user": OSOBA, "groups": [ZARZAD]}

    def conversations_open(self, users):
        return {"channel": {"id": "D1" if users == self.d1 else "D0INNA001"}}

    def files_list(self, **_):
        return {"files": []}

    def files_info(self, file):
        return {"file": self.plik}

    def users_conversations(self, user, **_):
        return {"channels": [{"id": k} for k, kto in self.czlonkowie.items() if user in kto]}

    def conversations_history(self, channel, oldest, limit, cursor=None, **_):
        return super().conversations_history(channel, oldest, limit, cursor)

    def conversations_list(self, **_):
        return {"channels": [{"id": k, "is_member": True, **v} for k, v in self.kanaly.items()]}

    def users_list(self, **_):
        return {"members": [self.users_info(u)["user"] for u in (OSOBA, INNY)]}

    def users_info(self, user):
        return {"user": {"id": user, "team_id": "T1", "real_name": user, "is_restricted": user in self.goscie}}

    def chat_postMessage(self, channel, text, **_):  # noqa: N802
        self.wpisy.append((channel, text))
        return {"ok": True, "channel": channel, "ts": f"100.{len(self.wpisy)}"}


@pytest.fixture
def slack(monkeypatch):
    """`slack()` stawia Slacka z zamkniętym kanałem zarządu, na którym jest tylko osoba, która zleca. `d1`: czyja jest
    rozmowa prywatna D1."""
    config.ustawienia.cache_clear()
    migruj()

    def postaw(tam=(OSOBA, BOT), prywatny=True, d1=OSOBA):
        s = SlackZWpisami(tam, prywatny, d1)
        przeczytane.zapomnij()
        przeczytane.prywatna_z("D1", d1)  # Slack przysłał to z pierwszą wiadomością w tej rozmowie
        monkeypatch.setattr(slack_wpis, "klient", lambda _zespol=None: s)
        return s

    return postaw


def praca(g: Gdzie, rozmowa: str, od: str | None = None, **pola) -> narzedzia.Praca:
    return narzedzia.Praca(g, kto=JA, miejsce=Miejsce("slack", "T1", rozmowa, "5.5"), od_innej=od, **pola)


def wolaj(p, nazwa, /, **a) -> str:
    n = next(x for x in narzedzia._wszystkie() if x.nazwa == nazwa)
    return narzedzia.wywolaj(
        p, *(("narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a}) if n.w_katalogu else (nazwa, a))
    )[0]


def czytania(p) -> list[str]:
    """Wszystkie drogi do treści innego kanału: szukanie, link i cała rozmowa."""
    z_linku = adres(ZARZAD, ts(5))
    return [
        wolaj(p, "rozmowa_szukaj", czego="premia", kanal=f"<#{ZARZAD}|zarzad>"),
        wolaj(p, "rozmowa_szukaj", link=z_linku),
        wolaj(p, "rozmowa_cala", kanal=f"<#{ZARZAD}|zarzad>", dni=2),
        wolaj(p, "rozmowa_cala", link=z_linku),
        wolaj(p, "slack_szukaj", czego="premia", kanal="#zarzad"),
        wolaj(p, "slack_szukaj", link=z_linku),
    ]


# --- wynik wyszukiwania ------------------------------------------------------------------------------------------------
CUDZE_ROZMOWY = [
    pytest.param(CUDZA, "D1", INNY, id="rozmowa osoby, która prosi"),
    pytest.param(CUDZA, "D1", OBCA, id="po karcie nie wiadomo, kto prosił"),
    pytest.param(CUDZA, "D1", None, id="zadanie założone w cudzej rozmowie"),
    pytest.param(MOJA, INNY, None, id="numer innej osoby"),
    pytest.param(CUDZA, INNY, INNY, id="numer osoby, która prosi"),
]


@pytest.mark.parametrize(("g", "rozmowa", "od"), CUDZE_ROZMOWY)
def test_zamkniety_kanal_nie_wychodzi_do_innej_osoby(slack, g, rozmowa, od):
    s = slack(d1=INNY)
    for w in czytania(praca(g, rozmowa, od)):
        assert SEKRET not in w and "zamkniętym kanale" in w and "Zrób resztę" in w, w
    assert s.wpisy == [] and s.inne == []


@pytest.mark.parametrize(("g", "rozmowa", "od"), [x for x in CUDZE_ROZMOWY if INNY in x.values])
def test_kto_i_tak_widzi_ten_kanal_dostaje_tresc(slack, g, rozmowa, od):
    for pola in ({"tam": (OSOBA, INNY, BOT)}, {"prywatny": False}):
        slack(**pola)
        for w in czytania(praca(g, rozmowa, od)):
            assert SEKRET in w, w


@pytest.mark.parametrize(
    ("rozmowa", "od"),
    [("D1", None), (OSOBA, None), ("D1", OBCA)],  # OBCA: własne zlecenie wracające po karcie bez słów osoby
)
def test_we_wlasnej_rozmowie_zlecajacy_czyta_swoje_kanaly(slack, rozmowa, od):
    slack()
    for w in czytania(praca(MOJA, rozmowa, od)):
        assert SEKRET in w, w


@pytest.mark.parametrize(("g", "rozmowa", "od"), CUDZE_ROZMOWY)
def test_szukanie_wszedzie_i_lista_kanalow_pokazuja_tylko_to_co_widzi_ta_osoba(slack, g, rozmowa, od):
    slack(d1=INNY)
    w = wolaj(praca(g, rozmowa, od), "slack_szukaj", czego="premia")
    assert SEKRET not in w and "zarzad" not in w, w
    w = wolaj(praca(g, rozmowa, od), "slack_szukaj", co="kanaly")
    assert "ogolny" in w and "zarzad" not in w, w
    w = wolaj(praca(g, rozmowa, od), "slack_szukaj", czego="premia", kanal="#zarzadu")
    assert "nie widzę" in w.lower() and "#zarzad " not in w and "#zarzad," not in w, w


def test_szukanie_wszedzie_we_wlasnej_rozmowie_i_u_osoby_z_tego_kanalu(slack):
    slack()
    assert SEKRET in wolaj(praca(MOJA, "D1"), "slack_szukaj", czego="premia")
    slack(tam=(OSOBA, INNY, BOT))
    assert SEKRET in wolaj(praca(CUDZA, "D1", INNY), "slack_szukaj", czego="premia")


@pytest.mark.parametrize(("g", "rozmowa", "od"), CUDZE_ROZMOWY)
def test_plik_z_linku_nie_wychodzi_do_innej_osoby(slack, g, rozmowa, od):
    """Plik wrzuciła osoba, która zleca, ale leży na zamkniętym kanale, a odpowiedź czyta ktoś inny."""
    slack(d1=INNY)
    link = "https://firma.slack.com/files/U0OLA0001/F0PREMIE1/premie.xlsx"
    p = praca(g, rozmowa, od)
    for nazwa in ("slack_szukaj", "rozmowa_szukaj"):
        assert "7777" not in wolaj(p, nazwa, link=link)
    assert p.znalezione_w_slacku == {}
    slack()
    assert "7777" in wolaj(praca(MOJA, "D1"), "slack_szukaj", link=link)


def test_prywatna_rozmowa_zlecajacego_nie_otwiera_sie_u_innej_osoby(slack):
    s = slack()
    s.rozmowy["D0OLA0001"] = [{"ts": ts(5), "user": OSOBA, "text": SEKRET}]
    link = adres("D0OLA0001", ts(5))
    for w in (wolaj(praca(CUDZA, "D1", INNY), n, link=link) for n in ("slack_szukaj", "rozmowa_szukaj")):
        assert SEKRET not in w and "rozmowa prywatna" in w, w
    assert SEKRET in wolaj(praca(MOJA, "D1"), "slack_szukaj", link=link)


@pytest.mark.parametrize(("g", "rozmowa", "od"), CUDZE_ROZMOWY)
def test_odpowiedz_w_watku_z_cudzej_rozmowy_nie_siega_zamknietego_kanalu(slack, g, rozmowa, od):
    slack(d1=INNY)
    with pytest.raises(BladPamieci) as e:
        slack_narzedzia.wiadomosc(praca(g, rozmowa, od), adres(ZARZAD, ts(5)), "watek")
    assert SEKRET not in str(e.value) and "zamkniętym kanale" in str(e.value)


@pytest.mark.parametrize(("g", "rozmowa", "widac"), [(CUDZA, OGOLNY, False), (MOJA, "D1", True), (MOJA, OSOBA, True)])
def test_karta_na_kanale_nie_cytuje_zamknietego_kanalu(slack, g, rozmowa, widac):
    slack()
    w = slack_narzedzia.wiadomosc(praca(g, rozmowa), adres(ZARZAD, ts(5)), "watek")
    assert w.kanal == ZARZAD and (SEKRET in w.skrot()) is widac


def test_stare_zadanie_z_cudzej_rozmowy_nie_wierzy_zapisowi_ze_jest_prywatne(slack):
    """Zapis zadania mówi „prywatna”, ale Slack mówi, że to rozmowa kogoś innego."""
    slack(d1=INNY)
    for w in czytania(praca(MOJA, "D1", rutyna=7)):
        assert SEKRET not in w, w


def test_blad_slacka_nie_otwiera_kanalu_innej_osobie(slack):
    s = slack(tam=(OSOBA, INNY, BOT))
    s.bledy = {"conversations_info": "missing_scope", "conversations_members": "missing_scope"}
    assert all(SEKRET not in w for w in czytania(praca(CUDZA, "D1", INNY)))


# --- wpis --------------------------------------------------------------------------------------------------------------
def test_wpis_do_innej_osoby_z_jej_prosby_czeka_na_karte_wlasciciela(slack):
    """Zlecenie idzie na koncie właściciela, ale żadne słowa w nim nie są jego: treść pokaże mu karta."""
    s = slack()
    p = praca(CUDZA, "D1", INNY)
    wolaj(p, "slack_napisz", kanal=f"<@{INNY}>", tekst=f"Na zarządzie: {SEKRET}")
    assert s.wpisy == [] and len(p.szkice) == 1
    sz = szkice.szkic(p.szkice[0])
    assert SEKRET in sz.podglad and INNY in sz.podglad + sz.tytul


def test_stale_zadanie_nie_wysyla_po_numerze_osoby_tresci_z_kanalu_o_ktorym_nie_bylo_mowy(slack):
    s = slack()
    slowa = f"codziennie o 9 napisz do <@{INNY}>, co nowego w branży"
    id_ = rutyny.zaloz(
        wlasciciel=OSOBA,
        gdzie=rutyny.Gdzie("slack", "T1", "D1", True),
        tresc="napisz, co nowego",
        pora=Pora(CODZIENNIE, 9),
        strefa="Europe/Warsaw",
        slowa=slowa,
    )
    p = praca(MOJA, "D1", slowa=(slowa,), rutyna=id_)
    assert SEKRET in czytania(p)[0]
    wolaj(p, "slack_napisz", kanal=f"<@{INNY}>", tekst=f"Nowe: {SEKRET}", zgoda_czlowieka=slowa)
    assert s.wpisy == [] and len(p.szkice) == 1
    podglad = szkice.szkic(p.szkice[0]).podglad
    assert "z innej rozmowy" in podglad and SEKRET in podglad  # karta mówi, skąd jest treść


# --- plik --------------------------------------------------------------------------------------------------------------
def test_plik_dla_osoby_nie_idzie_na_numer_kogos_innego(slack):
    slack()
    m = Miejsce("slack", "T1", INNY, "5.5")
    assert odbiorca_pliku.odmowa(m, OSOBA) == odbiorca_pliku.NIE_JEJ_ROZMOWA
    assert odbiorca_pliku.odmowa(m, INNY) is None


def test_numer_goscia_to_rozmowa_z_kims_spoza_zespolu(slack):
    s = slack()
    m = Miejsce("slack", "T1", INNY, "")
    assert zewnetrzne._slack_obcy(m, OSOBA, znana=True) is False
    s.goscie = {INNY}
    assert zewnetrzne._slack_obcy(m, OSOBA, znana=True) is True
    assert zewnetrzne._slack_obcy(replace(m, rozmowa=OSOBA), OSOBA, znana=True) is False


# --- prywatna pamięć w dalszym ciągu tego zadania ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("od", "prywatna"),
    [(None, True), (OSOBA, True), (OBCA, True), (INNY, False)],
)
def test_prywatna_pamiec_nie_wraca_do_rozmowy_osoby_ktora_prosi(slack, od, prywatna):
    slack()
    with sesja() as s:
        zl = zlecenie_w_watku(s, Miejsce("slack", "T1", "D1", "5.5"), OSOBA, "7.7", "dalej", True, od_innej=od)
    assert (zl.prywatna, zl.od_innej) == (prywatna, od)


@pytest.mark.parametrize(
    ("g", "od", "prywatna"),
    [(MOJA, None, True), (MOJA, OBCA, True), (CUDZA, INNY, False), (CUDZA, OBCA, False)],
)
def test_zadanie_zalozone_z_prosby_innej_osoby_nie_jest_prywatne(g, od, prywatna):
    p = praca(g, "D1", od)
    assert narzedzia_rutyn._moja_prywatna(p, p.miejsce) is prywatna


# --- zadania zapisane, zanim program pytał, czyja to rozmowa -------------------------------------------------------------
def zapisane(swiat, s, **pola) -> int:  # noqa: F811
    """Stałe zadanie właściciela zapisane jako prywatne w rozmowie „D1”, tuż przed swoją porą."""
    swiat.kanal.client = s
    id_ = rutyny.zaloz(
        wlasciciel=OSOBA,
        gdzie=rutyny.Gdzie("slack", "T1", "D1", True),
        tresc="podsumuj, co nowego",
        pora=Pora(CODZIENNIE, 9),
        strefa=WARSZAWA,
        teraz=START,
        **pola,
    )
    swiat.zegar.teraz = rutyna(id_).nastepna.replace(tzinfo=UTC)
    return id_


@pytest.mark.parametrize("skad", ["slack", "dziennik"])
@pytest.mark.parametrize(("kto", "prywatna"), [(OSOBA, True), (INNY, False)])
def test_dawne_zadanie_wie_czyja_to_rozmowa(slack, swiat, kto, prywatna, skad):  # noqa: F811
    s = slack()
    if skad == "slack":
        s.rozmowy["D1"] = [{"ts": ts(9), "user": kto, "text": "hej"}, {"ts": ts(8), "user": BOT, "bot_id": "B1"}]
    else:
        with sesja() as b:
            z = Zdarzenie("slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, "1.1", autor=kto, tekst="hej")
            dziennik.dopisz(b, z, "1.1")
    id_ = zapisane(swiat, s)
    assert swiat.krok() == 1  # zadanie działa dalej u obu
    assert swiat.wykonawca.zlecenia[-1].prywatna is prywatna
    assert rutyna(id_).prywatna is prywatna


def test_nieznana_rozmowa_nie_jest_prywatna_tylko_w_tym_uruchomieniu(slack, swiat):  # noqa: F811
    s = slack()
    s.bledy = {"conversations_history": "ratelimited"}
    id_ = zapisane(swiat, s)
    assert swiat.krok() == 1
    assert swiat.wykonawca.zlecenia[-1].prywatna is False and rutyna(id_).prywatna is True
    s.bledy = {}
    s.rozmowy["D1"] = [{"ts": ts(9), "user": OSOBA, "text": "hej"}]
    swiat.zegar.teraz += timedelta(days=1)
    assert swiat.krok() == 1 and swiat.wykonawca.zlecenia[-1].prywatna is True


def test_dawne_czekanie_z_cudzej_rozmowy_wraca_bez_prywatnej_pamieci(slack, swiat):  # noqa: F811
    s = slack()
    s.rozmowy["D1"] = [{"ts": ts(9), "user": INNY, "text": "hej"}]
    zapisane(
        swiat,
        s,
        warunek={"rodzaj": czekanie.RODZAJ, "kanal": "slack", "zespol": "T1", "rozmowa": "D1", "watek": "1.1"},
        watek="1.1",
    )
    assert swiat.krok() == 1
    assert swiat.wykonawca.zlecenia[-1].prywatna is False


def test_popraw_na_karcie_pamieta_czyja_to_rozmowa(slack, monkeypatch):
    slack()

    def karta(droga):
        return SimpleNamespace(argumenty={po_zgodzie.KLUCZ: droga} if droga is not None else {})

    assert po_zgodzie.do_poprawki(karta({"prywatna": False, "od": INNY}), True) == {"prywatna": False, "od_innej": INNY}
    assert po_zgodzie.do_poprawki(karta({"prywatna": True}), True) == {"prywatna": True, "od_innej": None}
    assert po_zgodzie.do_poprawki(karta(None), True) == {"prywatna": True, "od_innej": None}  # karta sprzed zmiany
    assert po_zgodzie.do_poprawki(karta({"prywatna": True}), False) == {"prywatna": False}  # karta na kanale

    czat = SimpleNamespace(nazwa="slack", odpisz=lambda *_a, **_k: "1700000000.0009")
    r, zlecone = Rozmowa(czat, uruchom=lambda f: None), []
    monkeypatch.setattr(r, "_zlec", lambda zl, _w: zlecone.append(zl))
    pola = po_zgodzie.do_poprawki(karta({"prywatna": False, "od": INNY}), True)
    r.popraw(Miejsce("slack", "T1", "D1", "5.5"), OSOBA, "popraw szkic", "krócej", **pola)
    assert (zlecone[0].prywatna, zlecone[0].od_innej, zlecone[0].wlasne) == (False, INNY, "krócej")


def test_granica_jest_jedna_dla_kazdej_drogi():
    """Rozmowa z numeru osoby jest jej, a rozmowa prywatna jest osoby, która czyta, gdy nie jest to zlecający."""
    czyta = slack_szukaj._czytelnik
    assert czyta(INNY, OSOBA, None) == INNY and czyta(INNY, OSOBA, OSOBA) == INNY
    assert czyta("D1", OSOBA, None) == OSOBA and czyta("D1", OSOBA, INNY) == INNY
    assert czyta(OGOLNY, OSOBA, None) is None
