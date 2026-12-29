"""„Połącz…” w rozmowie: prośba pamięta, której usługi brakuje, a po podłączeniu Kamil sam kończy zadanie, raz."""

import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import (
    dane_osoby,
    karty_po_restarcie,
    naprawy,
    narzedzia,
    polacz_strona,
    polaczenia,
    polecenia,
    przechowywanie,
    rozmowy_aplikacji,
    usuniete_wiadomosci,
    uwaga,
    wykonawca,
)
from openkamil import kolejka as kol
from openkamil.ai import api
from openkamil.ai.api import router as router_ai
from openkamil.aplikacje import rdzen
from openkamil.config import ustawienia
from openkamil.kanaly import slowa_kart
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.poczta import konta, w_przegladarce
from openkamil.przegladarka import na_zywo
from openkamil.rozmowa.spoznienie import po_przerwie
from tests import test_karty_po_restarcie as restart
from tests.test_karty_po_restarcie import czysta_pamiec  # noqa: F401
from tests.test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401

H = {"X-OpenKamil": "1"}
KTO = "slack:T1:U0WL"
MIEJSCE = SimpleNamespace(kanal="slack")
HUBSPOT = {"id": "hubspot", "nazwa": "HubSpot", "logowanie": rdzen.OAUTH}


@pytest.fixture
def podlaczone(monkeypatch):
    """Usługa -> ślady podłączenia; test dopisuje tu to, co człowiek właśnie podłączył."""
    d: dict[str, list[str]] = {}
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(karty_po_restarcie, "_odlozone", {})
    monkeypatch.setattr(rozmowy_aplikacji, "_usuniete", set())
    monkeypatch.setattr(uwaga, "_watek", None)  # wątek z poprzedniego testu śpi jeszcze zwykłym odstępem
    monkeypatch.setattr(uwaga, "ODSTEP_S", 0.05)
    monkeypatch.setattr(uwaga, "ODSTEP_USLUG_S", 0.05)
    monkeypatch.setattr(polaczenia, "stan", lambda u: list(d.get(u, [])))
    monkeypatch.setattr(rdzen, "rekordy", lambda: {"hubspot": HUBSPOT})
    monkeypatch.setattr(rdzen, "rekord", lambda i: HUBSPOT if i == "hubspot" else None)
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:8000")
    return d


@pytest.fixture
def klient(podlaczone):  # noqa: ARG001
    app = FastAPI()
    app.include_router(router_ai)
    app.include_router(polacz_strona.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1), headers=H, follow_redirects=False)


def prosba(usluga="notion", kto=KTO, **kw):
    return uwaga.mozliwosc(kw.pop("co", "Notion"), "Są tam ustalenia.", kto, "", usluga=usluga, **kw)


def na_czacie(p, zadanie="spisz ustalenia"):
    ruszylo: list[str] = []
    uwaga.przypisz(
        p.id,
        miejsce=MIEJSCE,  # type: ignore[arg-type]
        zadanie=zadanie,
        wznow=lambda x: ruszylo.append(uwaga.polecenie_wznowienia(x)),
        odswiez=lambda x: ruszylo.append(x.stan),
    )
    return ruszylo


# --- rozpoznanie i słowa ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "slowo, usluga",
    [
        ("Gmail", "poczta"),
        (" e-mail ", "poczta"),
        ("Notion", "notion"),
        ("hubspot", "aplikacja:hubspot"),
        ("aplikacja:hubspot", "aplikacja:hubspot"),
        ("baza danych", "baza"),
        ("cokolwiek innego", ""),
        ("", ""),
    ],
)
def test_usluge_poznaje_po_tym_jak_ja_nazwie_kamil(podlaczone, slowo, usluga):
    assert polaczenia.rozpoznaj(slowo) == usluga


def test_usluge_zna_z_wylaczonego_narzedzia(podlaczone):
    assert polaczenia.z_narzedzia("poczta_szukaj", "openkamil.poczta.narzedzia_poczty") == "poczta"
    assert polaczenia.z_narzedzia("hubspot__kontakty") == "aplikacja:hubspot"
    assert polaczenia.z_narzedzia("komputer_klik", "openkamil.komputer") == ""


def test_kazda_usluga_ma_przycisk_ekran_i_slowa(podlaczone, monkeypatch):
    monkeypatch.setattr(polaczenia, "_przegladarka", lambda: True)
    assert str(polaczenia.etykieta("poczta")) == "Zaloguj się do poczty"
    monkeypatch.setattr(polaczenia, "_przegladarka", lambda: False)
    for u in ("poczta", "notion", "confluence", "wiedza", "obsidian", "baza", "foldery", "aplikacja:hubspot"):
        assert str(polaczenia.etykieta(u)).startswith("Połącz") and polaczenia.krok(u) and polaczenia.czego(u)
        assert polaczenia.ekran(u) in ("poczta", "wiedza", "aplikacje")
        assert polaczenia.ma_przycisk(u) is (u != "foldery")


def test_stan_to_slad_podlaczenia_takze_tego_samego_konta_drugi_raz(monkeypatch):
    kiedy = {"notion": "2026-12-01T10:00:00"}
    from openkamil.wiedza import uslugi

    monkeypatch.setattr(uslugi, "stan", lambda: [{"id": "notion", "polaczona": True, "polaczono": kiedy["notion"]}])
    bylo = polaczenia.stan("notion")
    assert bylo and not polaczenia.podlaczona("notion", bylo)
    kiedy["notion"] = "2026-12-22T10:00:00"
    assert polaczenia.podlaczona("notion", bylo) and polaczenia.podlaczona("wiedza", bylo)


def test_blad_odczytu_to_jeszcze_nie_podlaczone(monkeypatch):
    def zly(_u):
        raise OSError("plik zajęty")

    monkeypatch.setattr(polaczenia, "stan", zly)
    assert polaczenia.podlaczona("poczta", ()) is False


# --- prośba zamyka się sama i praca rusza raz ---------------------------------------------------------------------------


def test_po_podlaczeniu_karta_zamyka_sie_i_kamil_wraca_do_zadania_raz(podlaczone):
    ruszylo = na_czacie(prosba())
    time.sleep(0.2)
    assert ruszylo == []
    podlaczone["notion"] = ["notion:teraz"]
    czekaj_az(lambda: len(ruszylo) == 2)
    assert ruszylo[0] == uwaga.ZROBIONE and "spisz ustalenia" in ruszylo[1] and "Notion" in ruszylo[1]
    uwaga.sprawdz_uslugi()
    time.sleep(0.2)
    assert len(ruszylo) == 2


def test_gotowe_przed_podlaczeniem_nie_zamyka_karty(podlaczone):
    p = prosba("notion")
    ruszylo = na_czacie(p)
    r = uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, KTO)
    assert not r.ok and "Nadal tego nie widzę" in r.tekst and "Notion" in r.tekst
    assert p.stan == uwaga.CZEKA and ruszylo == []
    podlaczone["notion"] = ["notion:1"]
    assert uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, KTO).ok and len(ruszylo) == 2


def test_gotowe_dziala_gdy_usluga_byla_a_czlowiek_zrobil_w_niej_cos_innego(podlaczone):
    podlaczone["notion"] = ["notion:1"]
    p = prosba("notion", co="dostęp do strony Ustalenia")
    assert uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, KTO).ok


def test_to_co_bylo_podlaczone_wczesniej_nie_zamyka_prosby(podlaczone):
    podlaczone["poczta"] = ["konto:stara"]
    p = prosba("poczta", co="druga skrzynka")
    na_czacie(p)
    uwaga.sprawdz_uslugi()
    assert p.stan == uwaga.CZEKA


def test_dwie_karty_z_jednego_zadania_ruszaja_prace_raz(podlaczone):
    a, b = prosba(co="Notion"), prosba(co="strona w Notion")
    ruszylo = na_czacie(a) + na_czacie(b)
    zebrane = []
    for p in (a, b):
        p.odswiez, p.wznow = (lambda x: None), (lambda x: zebrane.append(x.id))
    podlaczone["notion"] = ["n"]
    uwaga.sprawdz_uslugi()
    czekaj_az(lambda: a.stan == b.stan == uwaga.ZROBIONE and zebrane)
    time.sleep(0.1)
    assert len(zebrane) == 1 and ruszylo == []


def test_anulowana_prosba_nie_rusza_po_podlaczeniu(podlaczone):
    p = prosba()
    ruszylo = na_czacie(p)
    assert uwaga.rozstrzygnij(p.id, uwaga.ANULOWANE, KTO).ok
    podlaczone["notion"] = ["n"]
    uwaga.sprawdz_uslugi()
    time.sleep(0.1)
    assert p.stan == uwaga.ANULOWANE and not [x for x in ruszylo if "spisz" in x]


@pytest.mark.parametrize("usluga", ["notion", ""])
def test_po_restarcie_karta_dalej_widzi_podlaczenie(kolejka, tmp_path, podlaczone, monkeypatch, usluga):  # noqa: F811
    prawdziwa = uwaga.mozliwosc
    monkeypatch.setattr(uwaga, "mozliwosc", lambda *a: prawdziwa(*a, usluga=usluga))
    k0 = kolejka()
    kanal, zlecenia = restart.ZKartami(), []
    wykonawca = restart.pytajacy(tmp_path, zlecenia, prosba=True)
    id_ = restart.zlec(k0, kanal, wykonawca)
    czekaj_az(lambda: restart.dane(id_)[0] == kol.GOTOWE)
    k = restart.restart(k0)
    try:
        podlaczone["notion"] = ["n"]  # podłączone, gdy komunikator jeszcze się łączy: praca musi na niego poczekać
        time.sleep(0.2)
        assert len(zlecenia) == 1
        k.zarejestruj(restart.Rozmowa(kanal, wykonawca))
        if usluga:
            czekaj_az(lambda: len(zlecenia) == 2)
            assert "zrób zestawienie" in zlecenia[1].tekst and kanal.zmiany == [("2.3", uwaga.ZROBIONE)]
        else:
            time.sleep(0.3)
            assert len(zlecenia) == 1
    finally:
        k.zatrzymaj()


# --- co dostaje Kamil ---------------------------------------------------------------------------------------------------


def _praca(monkeypatch, wlasciciel=True):
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: wlasciciel)
    return narzedzia.Praca(Gdzie("wlasciciel", "slack:T1", autor="U0WL"), kto=KTO)


def test_wlasciciel_dostaje_przycisk_a_inna_osoba_droge_do_wlasciciela(podlaczone, monkeypatch):
    p = _praca(monkeypatch)
    tekst = narzedzia._popros_o_mozliwosc(p, {"usluga": "Notion", "po_co": "ustalenia"})  # noqa: SLF001
    [pr] = uwaga.czekajace(p.prosby)
    assert pr.usluga == "notion" and "„Połącz Notion”" in tekst and "zamknie się sama" in tekst

    p = _praca(monkeypatch, wlasciciel=False)
    tekst = narzedzia._popros_o_mozliwosc(p, {"usluga": "HubSpot"})  # noqa: SLF001
    [pr] = uwaga.czekajace(p.prosby)
    assert pr.usluga == "" and "właściciel" in pr.opis and "Gotowe i Anuluj" in tekst


def test_foldery_bez_przycisku_ale_zauwazone_same(podlaczone, monkeypatch):
    p = _praca(monkeypatch)
    tekst = narzedzia._popros_o_mozliwosc(p, {"usluga": "foldery"})  # noqa: SLF001
    [pr] = uwaga.czekajace(p.prosby)
    assert pr.usluga == "foldery" and "Gotowe i Anuluj" in tekst and "od razu" in tekst
    assert polacz_strona.adres(pr) is None
    assert "sam to zauważę" in slowa_kart.wskazowka_prosby(pr, False)


def test_karta_ma_polacz_po_polsku_i_po_angielsku(podlaczone):
    pl, en = prosba(), prosba(co="Notion page", en=True)
    assert slowa_kart.okno_prosby(pl) == ("Połącz Notion", f"http://127.0.0.1:8000/polacz/{pl.id}")
    assert slowa_kart.okno_prosby(en)[0] == "Connect Notion"
    assert "sam dokończę" in slowa_kart.wskazowka_prosby(pl, True)
    assert "Gdy" not in slowa_kart.wskazowka_prosby(en, True)
    assert slowa_kart.okno_prosby(prosba("", co="coś")) is None


def test_wygasla_skrzynka_jeden_przycisk_a_naprawa_rusza_zadanie(monkeypatch):
    zepsute = {"poczta:a1"}
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(konta, "lista", lambda: [SimpleNamespace(id="a1", adres="ja@example.com")])
    monkeypatch.setattr(w_przegladarce, "zalogowane", list)
    monkeypatch.setattr(naprawy, "rozlaczona", lambda cel: cel in zepsute)
    monkeypatch.setattr(naprawy, "przycisk", lambda cel: cel)
    wynik = wykonawca.Wynik("Poczta się wylogowała.", "claude", do_naprawy=("poczta:a1",))
    assert wykonawca._naprawa(wynik) == "poczta:a1"  # noqa: SLF001
    p = prosba("poczta", co="poczta")
    wynik.prosby = (p.id,)
    assert wykonawca._naprawa(wynik) is None  # noqa: SLF001 - karta „Połącz pocztę” już to robi i sama rusza zadanie
    assert not polaczenia.podlaczona("poczta", p.bylo)
    zepsute.clear()
    assert polaczenia.podlaczona("poczta", p.bylo)


# --- strona przycisku ---------------------------------------------------------------------------------------------------


def test_polacz_prowadzi_od_razu_do_logowania(klient, monkeypatch):
    monkeypatch.setattr(polaczenia, "zacznij_logowanie", lambda u, port: f"https://logowanie.example/{u}?{port}")
    r = klient.get(f"/polacz/{prosba().id}")
    assert r.status_code == 303 and r.headers["location"] == "https://logowanie.example/notion?80"
    wybor = klient.get(f"/polacz/{prosba('wiedza', co='wiedza').id}")
    assert wybor.status_code == 200 and "Notion" in wybor.text and "Confluence" in wybor.text


def test_blad_logowania_ma_przycisk_ponow(klient, monkeypatch):
    def zly(_u, _p):
        raise BladPamieci("Notion nie odpowiada.")

    monkeypatch.setattr(polaczenia, "zacznij_logowanie", zly)
    r = klient.get(f"/polacz/{prosba().id}")
    assert r.status_code == 200 and "Notion nie odpowiada." in r.text and "Spróbuj jeszcze raz" in r.text


def test_strona_tylko_z_tego_komputera_i_tylko_dla_otwartej_prosby(klient, podlaczone):
    p = prosba()
    obcy = TestClient(klient.app, base_url="http://localhost", client=("192.168.1.5", 1))
    assert obcy.get(f"/polacz/{p.id}").status_code == 403
    assert obcy.get(f"/polacz/{p.id}/stan").status_code == 404
    assert klient.get("/polacz/m000000000000").status_code == 410
    podlaczone["notion"] = ["n"]  # podłączone w ustawieniach, zanim człowiek kliknął na karcie
    r = klient.get(f"/polacz/{p.id}")
    assert r.status_code == 200 and "Kamil dokańcza zadanie" in r.text and p.stan == uwaga.ZROBIONE


def test_poczta_na_stronie_przez_przegladarke_kamila(klient, podlaczone, monkeypatch):
    monkeypatch.setattr(polacz_strona, "_przegladarka", lambda: True)
    monkeypatch.setattr(w_przegladarce, "zacznij", lambda u: {"prosba": "j1", "usluga": u})
    monkeypatch.setattr(w_przegladarce, "po_prosbie", lambda *_: None)
    monkeypatch.setattr(na_zywo, "stan", lambda _id: "czeka")
    p = prosba("poczta", co="poczta")
    strona = klient.get(f"/polacz/{p.id}").text
    assert "Zaloguj się do Gmail" in strona and "Outlook" in strona and "Inna poczta" not in strona
    assert klient.post(f"/polacz/{p.id}/poczta", json={"usluga": "gmail"}).status_code == 403  # nie z tej strony
    r = klient.post(f"/polacz/{p.id}/poczta", json={"usluga": "gmail"}, headers={"x-polacz": "1"}).json()
    assert r["logowanie"] == "j1"
    assert klient.get(f"/polacz/{p.id}/stan?logowanie=j1").json() == {"stan": "czeka", "logowanie": "czeka"}
    podlaczone["poczta"] = ["gmail@teraz"]
    assert klient.get(f"/polacz/{p.id}/stan?logowanie=j1").json() == {"stan": "zrobione"}


# --- okno aplikacji -----------------------------------------------------------------------------------------------------


def test_kafelek_w_oknie_i_jedno_wznowienie(klient, podlaczone, monkeypatch):
    monkeypatch.setattr(polaczenia, "zacznij_logowanie", lambda u, _p: f"https://logowanie.example/{u}")
    p = prosba()
    p.zadanie = "spisz ustalenia"
    k = klient.get(f"/ai/prosby/{p.id}").json()
    assert (k["usluga"], k["nazwa"], k["ekran"], k["stan"]) == ("notion", "Notion", "wiedza", "czeka")
    assert k["logowania"] == [{"id": "notion", "nazwa": "Notion"}]
    r = klient.post(f"/ai/prosby/{p.id}/polacz", json={"usluga": "notion"})
    assert r.json() == {"adres": "https://logowanie.example/notion"}
    assert klient.post(f"/ai/prosby/{p.id}/polacz", json={"usluga": "poczta"}).status_code == 409
    assert klient.post(f"/ai/prosby/{p.id}/wznow").json() == {"polecenie": None}  # jeszcze nie podłączone

    podlaczone["notion"] = ["n"]
    k = klient.get(f"/ai/prosby/{p.id}").json()
    assert k["stan"] == "zrobione" and k["polecenie"] is None
    pierwsze, drugie = (klient.post(f"/ai/prosby/{p.id}/wznow").json()["polecenie"] for _ in range(2))
    assert "spisz ustalenia" in pierwsze and drugie is None
    assert klient.post("/ai/prosby/m000000000000/wznow").status_code == 404


def po_restarcie_okna():
    uwaga._prosby.clear()  # noqa: SLF001
    polecenia._polecenia.clear()  # noqa: SLF001
    return karty_po_restarcie.przywroc()


def w_oknie(rozmowa, zadanie, **kw):
    """Kamil skończył zlecenie z okna prośbą o usługę: kafelek z jej numerem jest w rozmowie."""
    p = prosba(kto="wlasciciel", rozmowa=rozmowa, **kw)
    api._prosby_api([p.id], zadanie)  # noqa: SLF001
    return p.id


@pytest.mark.usefixtures("kolejka")
def test_prosba_z_okna_po_restarcie_czeka_i_rusza_raz(klient, podlaczone):
    tekst = polecenia.zapamietaj("Człowiek chce: spisz ustalenia", "spisz ustalenia")
    id_ = w_oknie("z1", tekst)
    assert po_restarcie_okna() == 1
    k = klient.get(f"/ai/prosby/{id_}").json()
    assert (k["stan"], k["usluga"], k["tytul"]) == ("czeka", "notion", "Kamil potrzebuje: Notion")

    podlaczone["notion"] = ["n"]  # podłączone, ale aplikacja zamknięta, zanim Kamil ruszył
    assert klient.get(f"/ai/prosby/{id_}").json()["stan"] == "zrobione"
    assert po_restarcie_okna() == 1
    polecenie = klient.post(f"/ai/prosby/{id_}/wznow").json()["polecenie"]
    assert "spisz ustalenia" in polecenie and polecenia.slowa_czlowieka(polecenie) == "spisz ustalenia"
    assert klient.post(f"/ai/prosby/{id_}/wznow").json() == {"polecenie": None}
    assert po_restarcie_okna() == 0  # praca już ruszyła: kolejny start jej nie powtarza


@pytest.mark.usefixtures("kolejka")
def test_podlaczone_przy_zamknietej_aplikacji_rusza_po_starcie(klient, podlaczone):
    id_ = w_oknie("z1", "spisz ustalenia")
    podlaczone["notion"] = ["n"]
    assert po_restarcie_okna() == 1
    assert klient.get(f"/ai/prosby/{id_}").json()["stan"] == "zrobione"
    assert "spisz ustalenia" in klient.post(f"/ai/prosby/{id_}/wznow").json()["polecenie"]


def rozmowa_z_kafelkiem(zid, id_):
    return {
        "id": zid,
        "msgs": [
            {"id": 1, "kto": "ty", "tekst": "cześć"},
            {"id": 2, "kto": "kamil", "tekst": "Cześć."},
            {"id": 3, "kto": "ty", "tekst": "spisz ustalenia"},
            {"id": 4, "kto": "kamil", "tekst": "Podłącz Notion.", "prosby": [{"id": id_, "usluga": "notion"}]},
        ],
    }


def bez_prosby_osoby(dane):
    """Tak okno zapisuje „Usuń” przy prośbie osoby: kafelek pod odpowiedzią Kamila schodzi razem z nią."""
    msgs = [{k: v for k, v in m.items() if k != "prosby"} for m in dane["msgs"] if m["id"] != 3]
    return {**dane, "msgs": msgs, "usuniete": [3]}


@pytest.mark.usefixtures("kolejka")
def test_usuniecie_wiadomosci_wycofuje_prosbe_a_cofnij_ja_oddaje(klient, podlaczone):
    zid, inna = "z1", w_oknie("z2", "policz faktury")
    id_ = w_oknie(zid, "spisz ustalenia")
    cala = rozmowa_z_kafelkiem(zid, id_)
    usuniete_wiadomosci.po_zapisie(zid, cala, {**cala, "msgs": cala["msgs"][1:], "usuniete": [1]})
    assert klient.get(f"/ai/prosby/{id_}").json()["stan"] == "czeka"  # zniknęła inna wiadomość

    usuniete_wiadomosci.po_zapisie(zid, cala, bez_prosby_osoby(cala))
    assert klient.get(f"/ai/prosby/{id_}").status_code == 404
    zapis = karty_po_restarcie._plik_okna().read_text("utf-8")  # noqa: SLF001
    assert "spisz ustalenia" not in zapis and "policz faktury" in zapis
    podlaczone["notion"] = ["n"]  # podłączenie nie rusza skasowanego zadania
    uwaga.sprawdz_teraz()
    assert klient.post(f"/ai/prosby/{id_}/wznow").status_code == 404

    usuniete_wiadomosci.po_zapisie(zid, bez_prosby_osoby(cala), cala)  # „Cofnij”
    assert po_restarcie_okna() == 2
    assert klient.get(f"/ai/prosby/{id_}").json()["stan"] == "zrobione"
    assert "spisz ustalenia" in klient.post(f"/ai/prosby/{id_}/wznow").json()["polecenie"]
    assert uwaga.prosba(inna) is not None


@pytest.mark.usefixtures("kolejka")
def test_za_pozno_na_cofnij_albo_usunieta_rozmowa_nie_oddaje_prosby(klient, monkeypatch):
    for zid, koniec in (("z1", "rozmowa"), ("z2", "czas")):
        id_ = w_oknie(zid, "spisz ustalenia")
        cala = rozmowa_z_kafelkiem(zid, id_)
        usuniete_wiadomosci.po_zapisie(zid, cala, bez_prosby_osoby(cala))
        if koniec == "rozmowa":
            karty_po_restarcie.zapomnij_rozmowe(zid)
        else:
            monkeypatch.setattr(karty_po_restarcie, "COFNIJ_S", -1)
        usuniete_wiadomosci.po_zapisie(zid, bez_prosby_osoby(cala), cala)
        assert klient.get(f"/ai/prosby/{id_}").status_code == 404
        assert not karty_po_restarcie._plik_okna().exists() and not karty_po_restarcie._odlozone  # noqa: SLF001


@pytest.mark.usefixtures("kolejka")
def test_kazda_rozmowa_wraca_do_swojego_zadania(klient, podlaczone):
    jedna, druga = w_oknie("z1", "spisz ustalenia"), w_oknie("z2", "policz faktury")
    assert jedna != druga and w_oknie("z1", "i dodaj daty") == jedna  # ta sama rozmowa: ten sam kafelek
    assert po_restarcie_okna() == 2
    podlaczone["notion"] = ["n"]
    assert all(klient.get(f"/ai/prosby/{i}").json()["stan"] == "zrobione" for i in (jedna, druga))
    jedno, drugie = (klient.post(f"/ai/prosby/{i}/wznow").json()["polecenie"] for i in (jedna, druga))
    assert "i dodaj daty" in jedno and "policz faktury" in drugie


@pytest.mark.usefixtures("kolejka")
def test_zamknieta_stara_i_usunieta_prosba_nie_wraca(klient, podlaczone, monkeypatch):  # noqa: ARG001
    anulowana, wycofana = w_oknie("z1", "a"), w_oknie("z2", "b")
    klient.post(f"/ai/prosby/{anulowana}/koniec", json={"stan": "anulowane"})
    uwaga.wycofaj([wycofana])
    assert po_restarcie_okna() == 0
    stara = w_oknie("z3", "c")
    monkeypatch.setattr(uwaga, "TRZYMAMY_S", -1)
    assert po_restarcie_okna() == 0
    assert klient.get(f"/ai/prosby/{stara}").status_code == 404
    monkeypatch.undo()


def plik_prosb():
    return ustawienia().katalog_danych / karty_po_restarcie.PLIK_OKNA


def postarz(id_, dni):
    d = json.loads(plik_prosb().read_text(encoding="utf-8"))
    d[id_]["utworzono"] -= dni * 24 * 3600
    plik_prosb().write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


@pytest.mark.usefixtures("kolejka")
@pytest.mark.parametrize("sprzata", [po_restarcie_okna, przechowywanie.porzadki])
def test_slowa_starej_prosby_znikaja_z_dysku(podlaczone, sprzata):  # noqa: ARG001
    stara, nowa = w_oknie("z1", "spisz ustalenia"), w_oknie("z2", "policz faktury")
    postarz(stara, 8)
    postarz(nowa, 6)
    sprzata()
    tekst = plik_prosb().read_text(encoding="utf-8")
    assert "policz faktury" in tekst and "spisz ustalenia" not in tekst
    postarz(nowa, 2)
    sprzata()
    assert not plik_prosb().exists()


@pytest.mark.usefixtures("kolejka")
def test_stara_prosba_z_pamieci_nie_wraca_na_dysk(podlaczone):  # noqa: ARG001
    p = uwaga.prosba(w_oknie("z1", "spisz ustalenia"))
    p.utworzono -= 8 * 24 * 3600
    p.zapis()
    assert not plik_prosb().exists()
    przechowywanie.porzadki()
    assert uwaga.prosba(p.id) is None


@pytest.mark.usefixtures("kolejka")
def test_porzadki_usuwaja_nieczytelny_i_niedokonczony_zapis(podlaczone):  # noqa: ARG001
    plik_prosb().parent.mkdir(parents=True, exist_ok=True)
    plik_prosb().write_text('{"m1": {"slowa": "spisz ust', encoding="utf-8")
    obok = plik_prosb().with_name(karty_po_restarcie.OBOK_OKNA)
    obok.write_text("spisz ustalenia", encoding="utf-8")
    assert po_restarcie_okna() == 0
    assert not plik_prosb().exists() and not obok.exists()


def rozmowa_w_oknie(id_):
    r = rozmowy_aplikacji.RozmowaZapis(id=id_, dane={"id": id_, "msgs": []})
    rozmowy_aplikacji.zapisz([r])


@pytest.mark.usefixtures("kolejka")
@pytest.mark.parametrize("po_starcie", [False, True])
def test_usunieta_rozmowa_zabiera_swoja_prosbe(klient, podlaczone, po_starcie):  # noqa: ARG001
    klient.app.include_router(rozmowy_aplikacji.router)
    rozmowa_w_oknie("z1")
    jej, inna = w_oknie("z1", "spisz ustalenia"), w_oknie("z2", "policz faktury")
    if po_starcie:
        assert po_restarcie_okna() == 2
    assert klient.delete("/ai/rozmowy/z1").json() == {"ok": True}
    tekst = plik_prosb().read_text(encoding="utf-8")
    assert "policz faktury" in tekst and "spisz ustalenia" not in tekst
    assert uwaga.prosba(jej) is None and uwaga.prosba(inna) is not None


@pytest.mark.usefixtures("kolejka")
def test_rozmowa_usunieta_w_trakcie_pracy_nie_zostawia_prosby(podlaczone):  # noqa: ARG001
    rozmowa_w_oknie("z1")
    przed = prosba(kto="wlasciciel", rozmowa="z1")  # Kamil już poprosił, ale jeszcze nie skończył
    assert rozmowy_aplikacji.usun("z1")
    assert api._prosby_api([przed.id], "spisz ustalenia") == []  # noqa: SLF001
    po = w_oknie("z1", "spisz ustalenia")
    assert uwaga.prosba(po) is None and not plik_prosb().exists()
    rozmowa_w_oknie("z1")  # telefon zapisał ją od nowa: prośba znowu czeka
    assert uwaga.prosba(w_oknie("z1", "spisz ustalenia")) is not None and plik_prosb().exists()


def test_plik_prosb_tylko_dla_konta_kamila(podlaczone):  # noqa: ARG001
    obok = plik_prosb().with_name(karty_po_restarcie.OBOK_OKNA)
    obok.parent.mkdir(parents=True, exist_ok=True)
    obok.write_text("{}", encoding="utf-8")  # przerwany zapis ze zwykłymi prawami
    obok.chmod(0o644)
    w_oknie("z1", "spisz ustalenia")
    assert plik_prosb().stat().st_mode & 0o777 == 0o600
    w_oknie("z2", "policz faktury")
    assert plik_prosb().stat().st_mode & 0o777 == 0o600


def test_usun_moje_dane_usuwa_prosby_z_okna(podlaczone):  # noqa: ARG001
    id_ = w_oknie("z1", "spisz ustalenia")
    plik = ustawienia().katalog_danych / karty_po_restarcie.PLIK_OKNA
    assert "spisz ustalenia" in plik.read_text(encoding="utf-8")
    dane_osoby._usun_pliki(SimpleNamespace(pliki=0, nie_udalo_sie=[]))  # noqa: SLF001
    assert not plik.exists() and uwaga.prosba(id_) is None


def test_poprawka_szkicu_bez_konta_nie_obiecuje_powrotu():
    from openkamil.przerwanie import BRAK_KONTA, KONTO, LIMIT, Przerwanie, okno_nie_wroci

    for powod in KONTO:
        w = SimpleNamespace(
            tekst=wykonawca.BRAK_KONTA, przerwanie=Przerwanie(powod, "" if powod == BRAK_KONTA else "Claude")
        )
        okno_nie_wroci(w)
        assert "napisz „dokończ”" in w.tekst and "wrócę do tego sam" not in w.tekst and "od razu" not in w.tekst
    w = SimpleNamespace(tekst="Limit.", przerwanie=Przerwanie(LIMIT, "Claude"))
    okno_nie_wroci(w)
    assert w.tekst == "Limit."


def test_skrzynka_w_przegladarce_kamila_wznawia_z_ta_droga(podlaczone, monkeypatch):
    from openkamil.poczta import narzedzia_poczty

    monkeypatch.setattr(konta, "lista", list)
    monkeypatch.setattr(narzedzia_poczty, "bez_skrzynki", lambda _p=None: "Czytaj pocztę w przeglądarce.")
    ruszylo = na_czacie(prosba("poczta", co="poczta"), "streść maile")
    podlaczone["poczta"] = ["gmail@teraz"]
    czekaj_az(lambda: len(ruszylo) == 2)
    assert "Czytaj pocztę w przeglądarce." in ruszylo[1] and "streść maile" in ruszylo[1]


# --- długie czekanie ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "godzin, pyta, termin", [(0.1, False, False), (3, False, True), (24, True, False), (90, True, False)]
)
def test_po_dlugim_czekaniu_najpierw_pyta(godzin, pyta, termin):
    od = datetime(2026, 12, 22, 9, tzinfo=UTC).timestamp()
    t = po_przerwie(od, od + godzin * 3600, UTC)
    assert ("Minęło dużo czasu" in t) is pyta and ("terminu, który już minął" in t) is termin
    assert bool(t) is (pyta or termin)


def test_zlecenie_z_kolejki_po_polaczeniu_konta_wie_od_kiedy_czekalo():
    dawno = {"po_koncie": {"od": "2026-12-01T09:00:00+00:00"}, "nota": "Pracuj dalej."}
    nota = kol._z_czekaniem(dawno, "czat")  # noqa: SLF001
    assert nota.startswith("Pracuj dalej.") and "czy nadal to zrobić" in nota
    assert kol._z_czekaniem(dawno, "rutyna") == "Pracuj dalej."  # noqa: SLF001
    swieze = {"po_koncie": {"od": datetime.now(UTC).isoformat()}}
    assert kol._z_czekaniem(swieze, "czat") is None and kol._z_czekaniem({}, None) is None  # noqa: SLF001
