"""Specjalista pisze w Slacku pod swoją nazwą i ikoną. Bez zakresu, przy odmowie i przy wątpliwości: jak dotąd."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from openkamil import ikony_specjalistow, specjalisci, szkice
from openkamil.kanaly import slack_nadawca, slack_wpis
from openkamil.kanaly.slack import SlackKanal, wiadomosci_watku, zdarzenie_z_wiadomosci
from openkamil.oddawanie import Paczka
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce, Nadawca, Odpowiedz, jako
from openkamil.rozmowa.obsluga import Rozmowa

from .atrapa_slacka import ANIA, KAMIL
from .test_rozmowa import slack, wiadomosc  # noqa: F401  (fixture)
from .test_specjalisci import KANAL, OLA, OLA_DM, baza, praca, uzyj, zaloz, zlec  # noqa: F401  (fixture)

KSIEG = Nadawca("Księgowość", "abacus")
ODP = Odpowiedz("**Księgowość:** VAT to 230 zł.", nadawca=KSIEG)
WSZYSTKIE = "chat:write,users:read,chat:write.customize"
M = Miejsce("slack", "T1", "C1", "1.1")


@pytest.fixture(autouse=True)
def bez_pamieci():
    for x in (slack_nadawca._kim_, slack_nadawca._odmowy, slack_nadawca._wyslane, slack_wpis._ludzie):
        x.clear()


@pytest.fixture
def atrapa(slack):  # noqa: F811
    slack.klient.zakresy = WSZYSTKIE
    slack.klient.osoby = {ANIA: {"real_name": "Anna Kowalska", "profile": {"display_name": "Ania"}}}
    return slack.klient


def kanal(atrapa) -> SlackKanal:
    return SlackKanal(WebClient(token="xoxb-test", base_url=atrapa.adres))  # noqa: S106  (atrapa)


def zapytaj(slack, odpowiedz, **k):  # noqa: F811
    slack.wynik = odpowiedz
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> ile VAT", **k))
    return slack.klient.wyslane()


# --- wysyłanie --------------------------------------------------------------------------------------------------------
def test_z_zakresem_widac_nazwe_i_ikone_a_tresc_jest_bez_nazwy(slack, atrapa):  # noqa: F811
    [w] = zapytaj(slack, ODP)
    assert (w["username"], w["icon_emoji"]) == ("Księgowość (Kamil)", ":abacus:")
    assert w["text"] == f"<@{ANIA}> VAT to 230 zł."


@pytest.mark.parametrize("zakresy", [None, "", "chat:write,users:read"])
def test_bez_zakresu_jak_dotad(slack, atrapa, zakresy):  # noqa: F811
    atrapa.zakresy = zakresy
    [w] = zapytaj(slack, ODP)
    assert "username" not in w and "icon_emoji" not in w
    assert w["text"] == f"<@{ANIA}> *Księgowość:* VAT to 230 zł."


@pytest.mark.parametrize("kod", ["missing_scope", "invalid_arguments"])
def test_odmowa_nadawcy_nie_gubi_ani_nie_powtarza_wiadomosci(slack, atrapa, kod):  # noqa: F811
    atrapa.odmowa_nadawcy = kod
    odrzucona, w = zapytaj(slack, ODP)
    assert odrzucona["username"] and "username" not in w
    assert w["text"] == f"<@{ANIA}> *Księgowość:* VAT to 230 zł."
    # Przez następne minuty Kamil już nie próbuje: każda wiadomość to jedno wywołanie.
    slack.wyslij(wiadomosc("2.1", f"<@{KAMIL}> a brutto"))
    assert len(atrapa.wyslane()) == 3 and "username" not in atrapa.wyslane()[-1]


@pytest.mark.parametrize("kod", ["internal_error", "channel_not_found", "ratelimited"])
def test_inny_blad_nie_jest_ponawiany_jako_kamil(atrapa, kod):
    atrapa.bledy["chat.postMessage"] = kod  # wiadomość mogła już dojść: o ponowieniu decyduje oddawanie.py
    with pytest.raises(SlackApiError):
        kanal(atrapa).odpisz(jako(M, KSIEG), ODP.tekst, None)
    assert len(atrapa.wyslane()) == 1


def test_slack_nie_mowi_na_co_pozwolono(atrapa, monkeypatch):
    k = kanal(atrapa)
    monkeypatch.setattr(k.client, "auth_test", lambda: (_ for _ in ()).throw(TimeoutError()))
    assert k.odpisz(jako(M, KSIEG), ODP.tekst, None)
    assert atrapa.wyslane()[0]["text"] == "*Księgowość:* VAT to 230 zł."


def test_karty_pytania_i_pliki_tez_pod_nazwa(atrapa, tmp_path, monkeypatch):
    k, gdzie = kanal(atrapa), jako(M, KSIEG)
    gdzie_ = Gdzie("wlasciciel", "slack:T1", autor="U1")
    nr = szkice.zapisz(gdzie_, "U1", "wyslij_probny", {}, szkice.Podglad("Wyślij", "Mail do klienta"), M).id
    monkeypatch.setattr("openkamil.kanaly.slack.tekst_pytan", lambda _a: "Która firma?")
    monkeypatch.setattr("openkamil.kanaly.slack.bloki_pytan", lambda _a: [])
    monkeypatch.setattr("openkamil.kanaly.slack.slowa_kart.tytul", lambda _p: "logowanie")
    monkeypatch.setattr("openkamil.kanaly.slack.bloki_prosby", lambda _p: [])
    k.karta(gdzie, nr)
    k.karta_pytan(gdzie, SimpleNamespace(formularz=False))
    k.karta_prosby(gdzie, object())
    assert [w["username"] for w in atrapa.wyslane()] == ["Księgowość (Kamil)"] * 3
    plik = tmp_path / "vat.csv"
    plik.write_text("a;b", encoding="utf-8")
    assert k.wyslij_pliki(gdzie, (plik,)) is None
    [koniec] = [a for m, a in atrapa.wywolania if m == "files.completeUploadExternal"]
    assert koniec["username"] == "Księgowość (Kamil)" and koniec["icon_emoji"] == ":abacus:"
    atrapa.odmowa_nadawcy = "missing_scope"
    assert k.wyslij_pliki(gdzie, (plik,)) is None
    proby = [a for m, a in atrapa.wywolania if m == "files.completeUploadExternal"][1:]
    assert [("username" in a) for a in proby] == [True, False]


def test_odpowiedz_oddana_po_restarcie_ma_tego_samego_nadawce():
    p = Paczka(replace(ODP, nadawca=Nadawca("Kadry", "clipboard", "D1")), "gotowe")
    assert Paczka.z_zapisu(json.loads(json.dumps(p.zapis()))).odpowiedz == p.odpowiedz
    stara = p.zapis()
    del stara["odpowiedz"]["nadawca"]  # zapis sprzed tej zmiany
    assert Paczka.z_zapisu(stara).odpowiedz.nadawca is None


def test_komunikator_bez_wlasnego_nadawcy_dostaje_zwykle_miejsce():
    kanal_ = type("Teams", (), {"nazwa": "teams"})()
    assert type(Rozmowa(kanal_)._jako(M, KSIEG)) is Miejsce


# --- późniejsze poprawki ----------------------------------------------------------------------------------------------
def _edycje(atrapa):
    return [a for m, a in atrapa.wywolania if m == "chat.update"]


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("zakres", [True, False])
def test_poprawka_ma_te_sama_tresc_co_wiadomosc(atrapa, restart, zakres):
    if not zakres:
        atrapa.zakresy = "chat:write"
    k = kanal(atrapa)
    nr = k.odpisz(jako(M, KSIEG), ODP.tekst, None)
    [w] = atrapa.wyslane()
    if restart:
        slack_nadawca._wyslane.clear()
        atrapa.wiadomosci["conversations.replies"] = [{"ts": nr, "text": w["text"]}]
    assert k.pokaz_kroki(M, nr, ODP.tekst, None, ANIA, ["Policz brutto"])
    k.schowaj_kroki(M, nr, ODP.tekst, None)
    pokazana, schowana = _edycje(atrapa)
    assert pokazana["text"] == schowana["text"] == w["text"]
    assert "username" not in pokazana  # chat.update nie zna nadawcy; Slack zostawia pierwszego


def test_poprawka_dochodzi_gdy_slack_nie_pokazal_wiadomosci(atrapa):
    atrapa.bledy["conversations.replies"] = "missing_scope"
    assert kanal(atrapa).pokaz_kroki(M, "5.5", ODP.tekst, None, ANIA, ["Policz brutto"])
    assert _edycje(atrapa)[0]["text"] == "*Księgowość:* VAT to 230 zł."


# --- czytanie własnych wiadomości -------------------------------------------------------------------------------------
def test_kamil_poznaje_wlasne_slowa_pod_nazwa_specjalisty(atrapa):
    swoja = {"ts": "1.2", "text": "VAT to 230 zł.", "bot_id": "BKAMIL", "username": "Księgowość (Kamil)"}
    cudza = {"ts": "1.3", "text": "Kupuj", "bot_id": "BINNY", "username": "Reklama (Kamil)"}
    atrapa.wiadomosci["conversations.replies"] = [swoja, cudza]
    k = kanal(atrapa)
    a, b = wiadomosci_watku(k.client, M)
    assert a["user"] == KAMIL and "user" not in b
    from openkamil.kanaly.slack import _wpis

    assert _wpis(a, KAMIL).od_kamila and _wpis(a, KAMIL).tekst == "*Księgowość:* VAT to 230 zł."
    assert not _wpis(b, KAMIL).od_kamila and "Reklama" not in _wpis(b, KAMIL).tekst


def test_zdarzenie_z_wlasna_wiadomoscia_jest_od_kamila():
    e = {"channel": "C1", "ts": "1.2", "text": "VAT", "subtype": "bot_message", "bot_id": "BKAMIL"}
    assert zdarzenie_z_wiadomosci(e, KAMIL, "T1", "BKAMIL").od_kamila
    assert not zdarzenie_z_wiadomosci(e | {"bot_id": "BINNY"}, KAMIL, "T1", "BKAMIL").od_kamila


# --- nazwa jak człowiek -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("nazwa", "imiona", "jest"),
    [
        ("Ania", ["Ania"], True),
        ("Kowalska", ["Anna Kowalska"], True),
        ("Kowalski", ["Anna Kowalska"], True),
        ("Ania od faktur", ["Ania"], True),
        ("AnnaKowalska", ["Anna Kowalska"], True),
        ("anna.kowalska", ["Anna Kowalska"], True),
        ("Księgowość", ["Anna Kowalska"], False),
        ("Księgowość", ["Ania – Księgowość"], False),
        ("Marketing", ["Marek (Marketing)"], False),
        ("Marketing", ["Marek Nowak"], False),
        ("Kadry", ["Kacper", "Karol"], False),
    ],
)
def test_nazwa_podobna_do_osoby(nazwa, imiona, jest):
    assert slack_nadawca.jak_osoba(nazwa, imiona) is jest


@pytest.mark.parametrize("nazwa", ["Ania", "Kowalska", "Аnna"])
def test_specjalista_nazwany_jak_osoba_pisze_jako_kamil(atrapa, nazwa):
    kanal(atrapa).odpisz(jako(M, Nadawca(nazwa, "owl")), f"**{nazwa}:** Gotowe.", None)
    [w] = atrapa.wyslane()
    assert "username" not in w and w["text"] == f"*{nazwa}:* Gotowe."


def test_bez_listy_osob_nie_ma_pewnosci_wiec_pisze_kamil(atrapa):
    atrapa.bledy["users.list"] = "missing_scope"
    kanal(atrapa).odpisz(jako(M, KSIEG), ODP.tekst, None)
    [w] = atrapa.wyslane()
    assert "username" not in w and w["text"].startswith("*Księgowość:*")


# --- prywatny ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("zakresy", [WSZYSTKIE, None])
def test_prywatny_nie_zdradza_nazwy_na_kanale(atrapa, zakresy):
    atrapa.zakresy = zakresy
    prywatny = Nadawca("Rozwód", "scales", "D1")
    kanal(atrapa).odpisz(jako(M, prywatny), "**Rozwód:** Gotowe.", None)
    kanal(atrapa).napisz_jako(jako(M, prywatny), "**Rozwód:** Gotowe.")
    assert all("username" not in w and w["text"] == "Gotowe." for w in atrapa.wyslane())
    kanal(atrapa).odpisz(jako(replace(M, rozmowa="D1"), prywatny), "**Rozwód:** Gotowe.", None)
    ostatnia = atrapa.wyslane()[-1]
    assert ostatnia.get("username") == ("Rozwód (Kamil)" if zakresy else None)


# --- kto podpisuje ----------------------------------------------------------------------------------------------------
def test_jeden_specjalista_podpisuje_calosc(zlec):  # noqa: F811
    zaloz()
    w = zlec("@Kamil Księgowość: ile VAT", lambda _p, _t: "230 zł.")
    assert w.tekst == "**Księgowość:** 230 zł." and w.nadawca == KSIEG
    assert zlec("@Kamil jaka pogoda", lambda _p, _t: "Pada.", miejsce=replace(KANAL, watek="9.9")).nadawca is None


def test_dwoje_zostaje_z_nazwami_w_tresci(zlec):  # noqa: F811
    zaloz()
    zaloz("Prawnik")

    def model(p, _prompt):
        if p.udzial.kto.nazwa == "Księgowość":
            uzyj(p, "specjalista_oddaj", komu="Prawnik", polecenie="Sprawdź umowę.")
            return "Kwoty się zgadzają."
        return "Umowa jest w porządku."

    w = zlec("@Kamil Księgowość: sprawdź umowę", model)
    assert "**Księgowość:**" in w.tekst and "**Prawnik:**" in w.tekst and w.nadawca is None


def test_prywatny_ma_nadawce_tylko_dla_swojej_rozmowy():
    zaloz(p=praca(OLA_DM, replace(KANAL, rozmowa="D1")))
    [x] = specjalisci.widoczni(OLA_DM, replace(KANAL, rozmowa="D1"))
    assert specjalisci.nadawca(x, "D1").tylko_w == "D1"


# --- ikona ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("slowo", "klucz"),
    [
        ("kalkulator", "abacus"),
        ("kalkulatorem", "abacus"),
        ("Kalkulator ", "abacus"),
        ("calculator", "abacus"),
        ("🧮", "abacus"),
        (":abacus:", "abacus"),
        ("ciężarówkę", "truck"),
        ("⚖", "scales"),
        ("⚖️", "scales"),
        ("megafon", "mega"),
    ],
)
def test_ikona_ze_slowa(slowo, klucz):
    assert ikony_specjalistow.znajdz(slowo) == klucz


@pytest.mark.parametrize(
    ("nazwa", "rola", "klucz"),
    [
        ("Księgowość", "", "abacus"),
        ("Faktury i sprzedaż", "", "receipt"),
        ("Ola 2", "umowy z klientami", "scales"),
        ("Marketing", "", "mega"),
        ("Accounting", "", "abacus"),
    ],
)
def test_domyslna_ikona_pasuje_do_roli(nazwa, rola, klucz):
    assert ikony_specjalistow.domyslna(nazwa, rola, 1) == klucz


def test_bez_podpowiedzi_ikona_jest_neutralna_i_stala():
    a = ikony_specjalistow.domyslna("Zefir", "", 3)
    assert a in ikony_specjalistow.NEUTRALNE and a == ikony_specjalistow.domyslna("Zefir", "", 3)


def test_ikony_sa_poprawne_i_nie_udaja_ludzi():
    nazwy = [n for _z, n, _i, _r in ikony_specjalistow.IKONY.values()]
    znaki = [z for z, *_ in ikony_specjalistow.IKONY.values()]
    assert len(set(nazwy)) == len(nazwy) and len(set(znaki)) == len(znaki)
    assert set(ikony_specjalistow.NEUTRALNE) <= set(ikony_specjalistow.IKONY)
    assert all(ikony_specjalistow.znajdz(n) == k for k, (_z, n, *_) in ikony_specjalistow.IKONY.items())
    assert all(ikony_specjalistow.znajdz(z) == k for k, (z, *_) in ikony_specjalistow.IKONY.items())


def test_ikone_zmienia_sie_slowami_i_cofa():
    zaloz()
    p = praca(OLA, KANAL, "niech Księgowość ma bank")
    t = uzyj(p, "specjalista_zapisz", nazwa="Księgowość", ikona="bank")
    assert "ikona 🏦 bank" in t
    assert specjalisci.widoczni(OLA, KANAL)[0].jaka_ikona() == "bank"
    assert "🏦" in uzyj(p, "specjalista_pokaz", nazwa="Księgowość")
    uzyj(p, "specjalista_cofnij", nazwa="Księgowość")
    assert specjalisci.widoczni(OLA, KANAL)[0].jaka_ikona() == "abacus"


def test_nieznana_ikona_mowi_jakie_sa_i_niczego_nie_zapisuje():
    from openkamil.pamiec import BladPamieci

    with pytest.raises(BladPamieci, match="🧮 kalkulator"):
        zaloz(ikona="jednorożec w kasku")
    assert specjalisci.widoczni(OLA, KANAL) == []


@pytest.mark.parametrize(
    ("zakresy", "nazwa", "jest"),
    [
        (WSZYSTKIE, "Księgowość", "widać „Księgowość (Kamil)”"),
        ("chat:write", "Księgowość", "nie ma w tym Slacku zgody"),
        (WSZYSTKIE, "Ania", "przypomina osobę"),
    ],
)
def test_wynik_mowi_czy_nazwe_i_ikone_widac(atrapa, monkeypatch, zakresy, nazwa, jest):
    atrapa.zakresy = zakresy
    client = kanal(atrapa).client
    monkeypatch.setattr(slack_wpis, "klient", lambda _z: client)
    assert jest in zaloz(nazwa)
