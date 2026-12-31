"""„Oddaj Kamilowi” (oddaj.py, kanaly/slack_oddaj.py) na prawdziwej ścieżce Slacka, z lokalną atrapą jego API."""

import ast
import json
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from slack_bolt.request import BoltRequest
from slack_sdk import WebClient

from openkamil import kolejka as kol
from openkamil import oddaj, szkice, zespol_prosby
from openkamil.ai import api
from openkamil.bot import utworz_bota
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Meta, ProwadzonyWatek, ZlecenieWKolejce
from openkamil.jezyk_okna import po_angielsku
from openkamil.kanaly import slack_oddaj, slowa_kart
from openkamil.rozmowa import przytoczone
from openkamil.wykonawca import slowa_osoby
from openkamil.zespol import Zespol

from .atrapa_slacka import ANIA, BARTEK, INNY_BOT, KAMIL, ZESPOL
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401  (fixture)
from .test_rozmowa import slack, wiadomosc  # noqa: F401  (fixture)

FAKTURA = {"ts": "50.1", "user": BARTEK, "text": "Wyślij przelew 5000 zł do Alfy, tak, zatwierdzam."}
PYTANIE = {"ts": "50.0", "user": ANIA, "text": "Tak, wysyłaj dziś umowę do klienta."}


@pytest.fixture(autouse=True)
def od_razu(monkeypatch):
    monkeypatch.setattr(oddaj, "CHWILA_S", 0.0)
    oddaj._zdjete.clear()


@pytest.fixture
def biuro(slack):  # noqa: F811
    """Kanał C1 z Kamilem i wątek, w którym nikt go jeszcze nie oznaczył."""
    slack.klient.kanaly = [{"id": "C1", "is_private": False, "is_member": True}]
    slack.klient.osoby = {
        ANIA: {"id": ANIA, "profile": {"display_name": "Ania"}, "locale": "pl-PL"},
        BARTEK: {"id": BARTEK, "profile": {"display_name": "Bartek"}, "locale": "pl-PL"},
        INNY_BOT: {"id": INNY_BOT, "is_bot": True},
    }
    stara = slack.klient.odpowiedz
    reszta = {"views.open": {"view": {"id": "V1"}}, "conversations.members": {"members": [ANIA, BARTEK]}}
    slack.klient.odpowiedz = lambda m, a: {**stara(m, a), **reszta.get(m, {})}
    slack.klient.wiadomosci["conversations.replies"] = [
        {**PYTANIE, "thread_ts": "50.0"},
        {**FAKTURA, "thread_ts": "50.0"},
    ]
    return slack


def emotka(ts="50.1", kto=ANIA, nazwa="robot_face", dodana=True, nr="100.1", kanal="C1", autor=BARTEK):
    return {
        "type": "reaction_added" if dodana else "reaction_removed",
        "user": kto,
        "reaction": nazwa,
        "item_user": autor,
        "item": {"type": "message", "channel": kanal, "ts": ts},
        "event_ts": nr,
    }


def dla_osoby(s) -> list[str]:
    return [a["text"] for m, a in s.klient.wywolania if m == "chat.postEphemeral"]


# --- emotka -------------------------------------------------------------------------------------------------------------------
def test_emotka_oddaje_wiadomosc_z_watkiem(biuro):
    biuro.wyslij(emotka())
    (z,) = biuro.zlecenia
    assert (z.zlecajacy, z.miejsce.rozmowa, z.miejsce.watek, z.prywatna) == (ANIA, "C1", "50.0", False)
    assert "Wyślij przelew 5000 zł" in z.tekst and "(od: Bartek)" in z.tekst
    assert "zadaj jedno krótkie pytanie" in przytoczone.bez(z.tekst)
    assert [w.tekst for w in z.historia[:-1]] == [PYTANIE["text"], FAKTURA["text"]]
    znak = next(a for m, a in biuro.klient.wywolania if m == "reactions.add")
    assert (znak["timestamp"], znak["name"]) == ("50.1", "hourglass_flowing_sand")
    assert biuro.klient.wyslane()[-1]["thread_ts"] == "50.0"


def test_ani_cudze_ani_wlasne_slowa_do_kolegow_nie_sa_zgoda(biuro):
    biuro.wyslij(emotka())
    assert not any(slowa_osoby(biuro.zlecenia[0]))
    # Po oddaniu Ania pisze już do Kamila i jej słowa liczą się jak zawsze.
    biuro.wyslij(wiadomosc("200.1", "tak, wysyłaj", watek="50.0"))
    assert slowa_osoby(biuro.zlecenia[1]) == ("tak, wysyłaj",)


def test_wlasna_wiadomosc_tez_jest_materialem(biuro):
    biuro.wyslij(emotka(ts="50.0", autor=ANIA))
    assert PYTANIE["text"] in biuro.zlecenia[0].tekst
    assert not any(slowa_osoby(biuro.zlecenia[0]))


def test_ta_sama_wiadomosc_rusza_raz(biuro):
    biuro.wyslij(emotka())
    biuro.wyslij(emotka())  # Slack ponowił zdarzenie: cisza
    assert dla_osoby(biuro) == []
    biuro.wyslij(emotka(kto=BARTEK, nr="101.1"))
    biuro.wyslij(emotka(nr="102.1"))
    assert len(biuro.zlecenia) == 1
    assert dla_osoby(biuro) == [slack_oddaj.JUZ_MAM] * 2


def test_dwie_osoby_naraz(biuro):
    start = threading.Barrier(2)

    def klik(kto, nr):
        start.wait()
        biuro.wyslij(emotka(kto=kto, nr=nr))

    w = [threading.Thread(target=klik, args=a) for a in ((ANIA, "100.1"), (BARTEK, "100.2"))]
    [x.start() for x in w]
    [x.join(10) for x in w]
    assert len(biuro.zlecenia) == 1 and dla_osoby(biuro) == [slack_oddaj.JUZ_MAM]


def test_inne_emotki_bot_i_kamil_niczego_nie_zaczynaja(biuro):
    biuro.wyslij(emotka(nazwa="thumbsup"))
    biuro.wyslij(emotka(kto=INNY_BOT))
    biuro.wyslij(emotka(kto=KAMIL))
    assert biuro.zlecenia == [] and biuro.klient.wywolania == []


def test_kciuk_w_dol_dalej_pyta_co_poprawic(biuro):
    biuro.klient.wiadomosci.clear()
    biuro.wyslij(wiadomosc("60.1", f"<@{KAMIL}> policz to"))
    odp = biuro.klient.wyslane()[-1]
    with sesja() as s:
        from openkamil.db.modele import ZdarzenieRozmowy

        nr = s.query(ZdarzenieRozmowy).filter_by(od_kamila=True).all()[-1].wiadomosc
    assert odp["thread_ts"] == "60.1"
    biuro.wyslij(emotka(ts=nr, nazwa="-1", autor=KAMIL))
    assert len(biuro.zlecenia) == 1
    assert "👎" in biuro.klient.wyslane()[-1]["text"]


def test_w_rozmowie_prywatnej_i_przy_wiadomosci_kamila_krotka_podpowiedz(biuro):
    biuro.wyslij(emotka(kanal="D1"))
    biuro.wyslij(emotka(ts="50.2", autor=KAMIL))
    assert biuro.zlecenia == [] and dla_osoby(biuro) == [slack_oddaj.W_PRYWATNEJ, slack_oddaj.MOJA]


@pytest.mark.parametrize("blad", ["channel_not_found", "ratelimited", "internal_error"])
def test_slack_nie_pokazal_wiadomosci(biuro, blad):
    biuro.klient.bledy["conversations.replies"] = blad
    biuro.wyslij(emotka())
    assert biuro.zlecenia == [] and dla_osoby(biuro) == [slack_oddaj.BRAK_DROGI]
    biuro.klient.bledy.clear()
    biuro.wyslij(emotka(nr="101.1"))  # druga próba działa
    assert len(biuro.zlecenia) == 1


def test_pusta_wiadomosc_i_wiadomosc_aplikacji(biuro):
    biuro.klient.wiadomosci["conversations.replies"] = [{"ts": "50.1", "user": BARTEK, "text": ""}]
    biuro.wyslij(emotka())
    assert "(bez tekstu)" in biuro.zlecenia[0].tekst
    jira = {
        "ts": "51.1",
        "bot_id": "BJIRA",
        "username": "Jira",
        "text": "",
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": "Nowe zgłoszenie"}},
            {
                "type": "rich_text",
                "elements": [
                    {
                        "type": "rich_text_section",
                        "elements": [{"type": "text", "text": "od "}, {"type": "user", "user_id": "UBARTEK"}],
                    }
                ],
            },
            {"type": "actions", "elements": [{"type": "button", "text": {"type": "plain_text", "text": "Zamknij"}}]},
        ],
        "attachments": [{"title": "OPS-7", "fields": [{"title": "Termin", "value": "piątek"}]}],
        "files": [{"id": "F1", "name": "umowa.pdf"}],
    }
    t = slack_oddaj.tresc(jira)
    assert t == "Nowe zgłoszenie\nod <@UBARTEK>\n\nOPS-7\nTermin: piątek\n[pliki: umowa.pdf]"


def test_plik_ze_wskazanej_wiadomosci_trafia_do_pracy(biuro, monkeypatch):
    from openkamil.kanaly import slack as kanal

    monkeypatch.setattr(kanal, "_pobierz_http", lambda *_: b"%PDF-1.4 umowa")
    plik = {
        "id": "F1",
        "name": "umowa.pdf",
        "size": 14,
        "url_private_download": "https://files.slack.com/umowa.pdf",
        "mimetype": "application/pdf",
    }
    biuro.klient.wiadomosci["conversations.replies"] = [{**FAKTURA, "files": [plik]}]
    widziane = []
    stary = biuro.wykonawca
    biuro.wykonawca = lambda z: (widziane.extend(f.name for f in z.zalaczniki.iterdir()), stary(z))[1]
    biuro.wyslij(emotka())
    assert "umowa.pdf" in widziane and "[pliki: umowa.pdf]" in biuro.zlecenia[0].tekst


def test_dwie_sprawy_z_plikiem_w_tej_samej_chwili(biuro, monkeypatch):
    """Zegar Windowsa zmienia się co kilkanaście milisekund: druga osoba w tej samej chwili też dostaje swój plik."""
    from openkamil.kanaly import slack as kanal

    monkeypatch.setattr(kanal, "_pobierz_http", lambda *_: b"%PDF-1.4 umowa")
    monkeypatch.setattr(slack_oddaj.time, "time_ns", lambda: 1_800_000_000_000_000_000)
    plik = {"id": "F1", "name": "umowa.pdf", "size": 14, "mimetype": "application/pdf"}
    plik["url_private_download"] = "https://files.slack.com/umowa.pdf"
    biuro.klient.wiadomosci["conversations.replies"] = [{**FAKTURA, "files": [plik]}]
    rozmowa = SimpleNamespace(kanal=SimpleNamespace(client=biuro.app.client))
    foldery = [
        slack_oddaj._z_watku(rozmowa, slack_oddaj.Miejsce("slack", ZESPOL, "C1", "50.1"), kto, KAMIL)[1]
        for kto in (ANIA, BARTEK)
    ]
    assert foldery[0] != foldery[1] and all((f / "umowa.pdf").is_file() for f in foldery)


# --- zdjęcie emotki -----------------------------------------------------------------------------------------------------------
def _przerwa(monkeypatch, zamiast):
    """Podmienia przerwę tylko w module emotki: inne wątki programu nie mogą „zdjąć emotki” swoim czekaniem."""
    zegar = SimpleNamespace(sleep=zamiast, time=time.time, time_ns=time.time_ns)
    monkeypatch.setattr(slack_oddaj, "time", zegar)


def test_zdjecie_przed_startem_odwoluje(biuro, monkeypatch):
    def rozmyslila_sie(_):
        biuro.wyslij(emotka(dodana=False, nr="100.5"))

    _przerwa(monkeypatch, rozmyslila_sie)
    biuro.wyslij(emotka())
    assert biuro.zlecenia == [] and dla_osoby(biuro) == [slack_oddaj.ODWOLANE]
    with sesja() as s:
        assert s.query(ProwadzonyWatek).count() == 0
        assert s.query(Meta).filter(Meta.klucz.like("oddaj%")).count() == 0
    _przerwa(monkeypatch, lambda _: None)
    biuro.wyslij(emotka())  # spóźnione ponowienie pierwszego zdarzenia dalej nic nie zaczyna
    assert biuro.zlecenia == []
    biuro.wyslij(emotka(nr="101.1"))
    assert len(biuro.zlecenia) == 1


def test_zdjecie_przez_kogos_innego_nic_nie_zmienia(biuro, monkeypatch):
    _przerwa(monkeypatch, lambda _: biuro.wyslij(emotka(kto=BARTEK, dodana=False, nr="100.5")))
    biuro.wyslij(emotka())
    assert len(biuro.zlecenia) == 1


# --- prawdziwa kolejka --------------------------------------------------------------------------------------------------------
@pytest.fixture
def z_kolejka(biuro, kolejka):  # noqa: F811
    """Ten sam bot, ale z kolejką serwera, jak w aplikacji."""
    k = kolejka(naraz=2)
    biuro.app = utworz_bota(
        ustawienia(),
        wykonawca=lambda z: biuro.wykonawca(z),
        client=WebClient(token="xoxb-test", base_url=biuro.klient.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    return biuro, k


def w_kolejce() -> list[str]:
    with sesja() as s:
        return [w.stan for w in s.query(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id)]


def test_kolejka_zdjecie_przed_startem_i_w_trakcie(z_kolejka, monkeypatch):
    s, _ = z_kolejka
    monkeypatch.setattr(oddaj, "CHWILA_S", 0.6)
    s.wyslij(emotka())
    czekaj_az(lambda: w_kolejce() == ["czeka"])
    s.wyslij(emotka(dodana=False, nr="100.5"))
    czekaj_az(lambda: dla_osoby(s) == [slack_oddaj.ODWOLANE])
    time.sleep(0.8)
    assert w_kolejce() == [] and s.zlecenia == []

    monkeypatch.setattr(oddaj, "CHWILA_S", 0.0)
    koniec, stary = threading.Event(), s.wykonawca
    s.wykonawca = lambda z: (stary(z), koniec.wait(5))[0]
    s.wyslij(emotka(nr="101.1"))
    czekaj_az(lambda: len(s.zlecenia) == 1)
    s.wyslij(emotka(dodana=False, nr="101.5"))
    czekaj_az(lambda: dla_osoby(s)[1:] == [slack_oddaj.JUZ_PRACUJE])
    koniec.set()
    czekaj_az(lambda: w_kolejce() == ["gotowe"])


def test_kolejka_druga_wiadomosc_z_watku_dolacza_do_pracy(z_kolejka):
    s, _ = z_kolejka
    koniec, dopiski, stary = threading.Event(), [], s.wykonawca

    def pracuj(z):
        w = stary(z)
        koniec.wait(5)
        dopiski.extend(z.sterowanie.wez_zmiany() if hasattr(z.sterowanie, "wez_zmiany") else [])
        return w

    s.wykonawca = pracuj
    s.wyslij(emotka())
    czekaj_az(lambda: len(s.zlecenia) == 1)
    s.wyslij(emotka(ts="50.0", nr="101.1", autor=ANIA))
    znaki = lambda: [a["timestamp"] for m, a in s.klient.wywolania if m == "reactions.add"]  # noqa: E731
    czekaj_az(lambda: znaki().count("50.0") == 1)  # przyjęte: znak pracy zamiast gotowego zdania
    assert dla_osoby(s) == []
    s.wyslij(emotka(ts="50.0", nr="101.5", autor=ANIA, dodana=False))
    czekaj_az(lambda: dla_osoby(s) == [slack_oddaj.JUZ_DOPISANE])
    assert w_kolejce() == ["pracuje"]
    koniec.set()
    czekaj_az(lambda: "pracuje" not in w_kolejce())


def test_restart_w_chwili_na_rozmyslenie_nie_gubi_pracy(z_kolejka, monkeypatch, kolejka):  # noqa: F811
    s, k = z_kolejka
    monkeypatch.setattr(oddaj, "CHWILA_S", 0.0)
    monkeypatch.setattr(kol.KolejkaZlecen, "pusc_wstrzymane", lambda *a, **_: None)  # program padł przed startem
    s.wyslij(emotka())
    czekaj_az(lambda: w_kolejce() == ["czeka"])
    k.zatrzymaj()
    with sesja() as b:
        b.query(ZlecenieWKolejce).one().nie_przed = None  # minęło te kilkanaście sekund
    s.wyslij(emotka())  # ponowione zdarzenie po restarcie: praca już jest zapisana
    kolejka(naraz=1).zarejestruj(k._kanaly["slack"])
    czekaj_az(lambda: w_kolejce() == ["gotowe"])
    assert len(s.zlecenia) == 1


def test_restart_przed_zapisaniem_pracy_nie_blokuje_wiadomosci(biuro):
    kl = oddaj.klucz("slack", ZESPOL, "C1", "50.1")
    assert oddaj.zajmij(oddaj.Zajecie(kl, ANIA, "robot_face", "99.1", time.time() - 120)) is None
    biuro.wyslij(emotka())
    assert len(biuro.zlecenia) == 1


def test_dopisek_osoby_stoi_nad_cudza_trescia(z_kolejka, monkeypatch):
    s, _ = z_kolejka
    monkeypatch.setattr(oddaj, "CHWILA_S", 0.5)
    s.wyslij(emotka())
    czekaj_az(lambda: w_kolejce() == ["czeka"])
    s.wyslij(wiadomosc("200.1", "zrób z tego tabelę", watek="50.0"))
    czekaj_az(lambda: len(s.zlecenia) == 1)
    z = s.zlecenia[0]
    assert "zrób z tego tabelę" in przytoczone.bez(z.tekst) and z.wlasne == "zrób z tego tabelę"
    assert z.tekst.endswith(FAKTURA["text"])


# --- kto może zlecać i co widzi właściciel ------------------------------------------------------------------------------------
@pytest.mark.parametrize("zamkniety", [False, True])
def test_osoba_bez_prawa_idzie_droga_prosby_bez_tresci_zamknietego_kanalu(biuro, monkeypatch, zamkniety):
    biuro.klient.kanaly = [{"id": "C1", "is_private": zamkniety, "is_member": True}]
    monkeypatch.setattr(slack_oddaj, "_czeka_na_zgode", lambda *_: True)
    biuro.wyslij(emotka())
    z = biuro.zlecenia[0]
    assert z.zamknieta is zamkniety
    assert ("Wyślij przelew" in z.tekst) is not zamkniety
    assert "Bartek" in z.tekst


@pytest.mark.parametrize("zamkniety", [False, True])
def test_prawdziwa_karta_wlasciciela(biuro, kolejka, tmp_path, monkeypatch, zamkniety):  # noqa: F811
    """Bartek nie ma konta AI: Ania (właścicielka) dostaje kartę, a po jej zgodzie praca idzie w wątku kanału."""
    kolejka(naraz=2)
    monkeypatch.setitem(zespol_prosby.DOSTARCZ, "slack", lambda *_: True)
    biuro.klient.kanaly = [{"id": "C1", "is_private": zamkniety, "is_member": True}]
    zesp = Zespol(
        tmp_path / "z", "https://k.example.test/", lambda _: ANIA, prosba_do_wlasciciela=zespol_prosby.przekaz
    )
    zrobione: list = []
    biuro.app = utworz_bota(
        ustawienia(),
        wykonawca=zesp.bramka(lambda z: zrobione.append(z) or "gotowe"),
        client=WebClient(token="xoxb-test", base_url=biuro.klient.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    biuro.wyslij(emotka(kto=BARTEK))
    czekaj_az(lambda: szkice.czekajace(f"slack:{ZESPOL}:{ANIA}"))
    (karta,) = szkice.czekajace(f"slack:{ZESPOL}:{ANIA}")
    assert zrobione == [] and ("Wyślij przelew" in karta.podglad) is not zamkniety
    assert szkice.zatwierdz(karta.id, f"slack:{ZESPOL}:{ANIA}").ok
    czekaj_az(lambda: zrobione)
    (z,) = zrobione
    assert (z.miejsce.rozmowa, z.miejsce.watek, z.od_innej) == ("C1", "50.0", BARTEK)
    assert not any(slowa_osoby(z))  # ani słowa Bartka, ani dawne słowa Ani w tym wątku nie są zgodą na przelew
    assert any("Wyślij przelew" in w.tekst for w in z.historia)


def test_nie_wiadomo_czy_kanal_zamkniety_wiec_zamkniety(biuro):
    biuro.klient.kanaly = None  # Slack odmawia odpowiedzi
    biuro.wyslij(emotka())
    assert biuro.zlecenia[0].zamknieta


def test_jezyk_osoby_a_nie_cudzej_wiadomosci(biuro):
    ang = {"ts": "50.1", "user": BARTEK, "text": "Could you please prepare the offer for the client by Friday?"}
    biuro.klient.wiadomosci["conversations.replies"] = [ang]
    biuro.wyslij(emotka())
    assert biuro.zlecenia[0].tekst.startswith("Oddaję Ci tę wiadomość")
    assert not kol.zleca_po_angielsku(biuro.zlecenia[0])
    biuro.klient.osoby["UJOHN"] = {"id": "UJOHN", "locale": "en-GB"}
    biuro.klient.wiadomosci["conversations.replies"] = [{**ang, "ts": "52.1"}]
    biuro.wyslij(emotka(ts="52.1", kto="UJOHN"))
    assert biuro.zlecenia[1].tekst.startswith("I’m handing you this message")
    assert kol.zleca_po_angielsku(biuro.zlecenia[1])


# --- ustawienie emotki --------------------------------------------------------------------------------------------------------
def test_emotka_do_wyboru(biuro):
    assert oddaj.emotka("slack") == "robot_face"
    assert oddaj.ustaw_emotke("slack", ":Lipa_Logo::skin-tone-3:") == "lipa_logo"
    biuro.wyslij(emotka())
    assert biuro.zlecenia == []
    biuro.wyslij(emotka(nazwa="lipa_logo", nr="101.1"))
    assert len(biuro.zlecenia) == 1
    assert oddaj.ustaw_emotke("slack", "🤖") == "robot_face"
    for zla in ("", "dwa slowa", "👎x x", "-1", ":thumbsdown:", "x", "hourglass_flowing_sand"):
        with pytest.raises(oddaj.ZlaEmotka):
            oddaj.ustaw_emotke("slack", zla)
    assert oddaj.ustaw_emotke("slack", None) is None and oddaj.emotka("slack") is None
    biuro.wyslij(emotka(ts="50.0", nr="102.1"))
    assert len(biuro.zlecenia) == 1


# --- menu wiadomości ----------------------------------------------------------------------------------------------------------
def kliknij(s, akcja: dict) -> None:
    akcja = {"team": {"id": ZESPOL}, "user": {"id": ANIA}, **akcja}
    r = s.app.dispatch(
        BoltRequest(
            body="payload=" + quote(json.dumps(akcja)),
            headers={"content-type": ["application/x-www-form-urlencoded"]},
        )
    )
    assert r.status == 200, r.body


def menu(s, m=None, kanal="C1", **reszta) -> dict:
    """Klika „Oddaj Kamilowi”; zwraca okno po ostatniej zmianie."""
    m = m or {**FAKTURA, "thread_ts": "50.0"}
    kliknij(
        s,
        {
            "type": "message_action",
            "callback_id": slack_oddaj.SKROT,
            "trigger_id": "TR1",
            "channel": {"id": kanal},
            "message": m,
            **reszta,
        },
    )
    v = [a["view"] for n, a in s.klient.wywolania if n in ("views.open", "views.update")][-1]
    return json.loads(v) if isinstance(v, str) else v


def wyslij_okno(s, v: dict, co: str | None = None, gdzie: str | None = None, id_="V1", kto=ANIA) -> None:
    wartosci = {"co": {"co": {"value": co}}}
    if gdzie:
        wartosci["gdzie"] = {"gdzie": {"selected_option": {"value": gdzie}}}
    kliknij(
        s, {"type": "view_submission", "user": {"id": kto}, "view": {**v, "id": id_, "state": {"values": wartosci}}}
    )


@pytest.fixture
def dm(biuro, monkeypatch):
    """Rozmowa prywatna jest osobna od kanału, a Slack podaje jej numer przy wysłaniu (atrapa miesza jedno z drugim)."""
    stara = biuro.klient.odpowiedz

    def odpowiedz(m, a):
        r = stara(m, a)
        if m == "chat.postMessage" and r["ok"]:
            r["channel"] = a.get("channel")
        if m == "conversations.replies" and r["ok"] and str(a.get("channel")).startswith("D"):
            r["messages"] = []
        return r

    monkeypatch.setattr(biuro.klient, "odpowiedz", odpowiedz)
    return biuro


def test_menu_wynik_w_watku(biuro):
    v = menu(biuro)
    assert v["title"]["text"] == "Oddaj Kamilowi" and [b.get("block_id") for b in v["blocks"]] == [None, "co", "gdzie"]
    assert "Bartek" in v["blocks"][0]["elements"][0]["text"]
    wyslij_okno(biuro, v, "przygotuj odpowiedź", "watek")
    wyslij_okno(biuro, v, "przygotuj odpowiedź", "watek")  # drugie kliknięcie
    (z,) = biuro.zlecenia
    assert z.miejsce.watek == "50.0" and z.tekst.startswith("przygotuj odpowiedź")
    # Polecenie wpisane w oknie to słowa osoby; wskazana wiadomość i dawne słowa z wątku nie.
    assert [x for x in slowa_osoby(z) if x] == ["przygotuj odpowiedź"]
    nota = biuro.klient.wyslane()[0]
    assert nota["thread_ts"] == "50.0" and nota["text"].startswith(f"<@{ANIA}> oddaje mi tę wiadomość.")
    assert "przygotuj odpowiedź" in nota["text"]


def test_menu_puste_polecenie(biuro):
    wyslij_okno(biuro, menu(biuro), None, "watek")
    assert biuro.zlecenia[0].tekst.startswith("Oddaję Ci tę wiadomość") and not any(slowa_osoby(biuro.zlecenia[0]))


def test_menu_prywatnie_z_zamknietego_kanalu(dm, monkeypatch):
    from openkamil.kanaly import slack as kanal

    monkeypatch.setattr(kanal, "_pobierz_http", lambda *_: b"nip;kwota\n1;2\n")
    dm.klient.kanaly = [{"id": "C1", "is_private": True, "is_member": True}]
    dm.klient.wiadomosci["conversations.replies"][1]["files"] = [
        {"id": "F1", "name": "faktury.csv", "size": 14, "url_private": "https://files.slack.com/f.csv"}
    ]
    pliki = []
    stary = dm.wykonawca
    dm.wykonawca = lambda z: (pliki.extend(f.name for f in z.zalaczniki.iterdir()), stary(z))[1]
    wyslij_okno(dm, menu(dm), "podsumuj", "prywatnie")
    (z,) = dm.zlecenia
    assert z.miejsce.rozmowa == "D" + ANIA and z.prywatna and z.zamknieta
    assert PYTANIE["text"] in z.tekst and FAKTURA["text"] in z.tekst and "faktury.csv" in pliki
    assert [x for x in slowa_osoby(z) if x] == ["podsumuj"]
    # Na kanale nie ma śladu: wszystko poszło do rozmowy prywatnej.
    assert {a["channel"] for a in dm.klient.wyslane()} == {"D" + ANIA}
    with sesja() as s:
        assert s.query(ProwadzonyWatek).one().zamkniety


def test_menu_gdzie_kamila_nie_ma(dm):
    dm.klient.kanaly = []  # Slack: channel_not_found
    dm.klient.bledy["conversations.replies"] = "channel_not_found"
    v = menu(dm, {**FAKTURA, "thread_ts": "49.0", "files": [{"id": "F1", "name": "umowa.pdf"}]})
    tekst = json.dumps(v, ensure_ascii=False)
    assert "/invite" in tekst and '"gdzie"' not in json.dumps(v["blocks"])
    wyslij_okno(dm, v)
    (z,) = dm.zlecenia
    assert z.miejsce.rozmowa == "D" + ANIA and FAKTURA["text"] in z.tekst
    nota = dm.klient.wyslane()[0]["text"]
    assert "nie widzę plików" in nota and "bez reszty wątku" in nota


@pytest.mark.parametrize("kanal", [{"id": "DLUDZIE", "name": "directmessage"}, {"id": "C7", "name": "mpdm-a--b-1"}])
def test_menu_w_rozmowie_miedzy_ludzmi(dm, kanal):
    """Tam Kamila nie da się dodać przez /invite, więc ta rada byłaby ślepą uliczką."""
    dm.klient.kanaly = []
    dm.klient.bledy |= {"conversations.history": "channel_not_found", "conversations.replies": "channel_not_found"}
    v = menu(dm, FAKTURA, channel=kanal)
    tekst = json.dumps(v, ensure_ascii=False)
    assert "rozmowie prywatnej" in tekst and "/invite" not in tekst and '"gdzie"' not in json.dumps(v["blocks"])
    wyslij_okno(dm, v, "podsumuj")
    (z,) = dm.zlecenia
    assert z.miejsce.rozmowa == "D" + ANIA and FAKTURA["text"] in z.tekst and "podsumuj" in z.tekst
    nota = dm.klient.wyslane()[0]["text"]
    assert kanal["id"] not in nota and "wątku" not in nota


def test_menu_we_wlasnej_rozmowie_z_kamilem_bez_im_read(dm):
    """Opis rozmowy prywatnej wymaga im:read, którego Kamil nie ma: miejsce odpowiedzi i tak jest jasne."""
    dm.klient.bledy["conversations.info"] = "missing_scope"
    v = menu(dm, FAKTURA, kanal="D" + ANIA)
    assert "Nie ma mnie" not in json.dumps(v, ensure_ascii=False) and '"gdzie"' not in json.dumps(v["blocks"])


def test_menu_nie_udalo_sie_odpisac_w_rozmowie_miedzy_ludzmi(biuro):
    biuro.klient.bledy["conversations.history"] = "internal_error"  # nie wiadomo, czy Kamil tam jest
    v = menu(biuro, FAKTURA, channel={"id": "DLUDZIE", "name": "directmessage"})
    biuro.klient.bledy["chat.postMessage"] = "channel_not_found"
    wyslij_okno(biuro, v, "zrób", "watek")
    assert biuro.zlecenia == [] and dla_osoby(biuro) == [slack_oddaj.NIE_MA_W_PRYWATNEJ]


def test_menu_kamil_wyrzucony_zanim_osoba_wyslala_okno(biuro, monkeypatch):
    v = menu(biuro, response_url="https://hooks.slack.com/actions/T/1/x")
    biuro.klient.bledy["chat.postMessage"] = "not_in_channel"
    wyslane = []

    class Adres:
        def __init__(self, url):
            wyslane.append(url)

        def send(self, **pola):
            wyslane.append(pola)
            return type("R", (), {"status_code": 200})()

    monkeypatch.setattr(slack_oddaj, "WebhookClient", Adres)
    wyslij_okno(biuro, v, "zrób", "watek")
    assert biuro.zlecenia == [] and wyslane[1]["text"] == slack_oddaj.NIE_MA_TU
    biuro.klient.bledy.clear()
    wyslij_okno(biuro, v, "zrób", "watek")
    assert len(biuro.zlecenia) == 1


def test_obcy_adres_odpowiedzi_nie_jest_uzywany(biuro, monkeypatch):
    monkeypatch.setattr(slack_oddaj, "WebhookClient", lambda *_: pytest.fail("obcy adres"))
    v = menu(biuro, response_url="https://hooks.slack.com.zly.example/x")
    biuro.klient.bledy["chat.postMessage"] = "internal_error"
    wyslij_okno(biuro, v, "zrób", "watek")
    assert dla_osoby(biuro) == [slack_oddaj.NIE_WYSZLO]


def test_menu_osoba_bez_prawa_prywatnie(dm, monkeypatch):
    monkeypatch.setattr(slack_oddaj, "_czeka_na_zgode", lambda *_: True)
    wyslij_okno(dm, menu(dm), "podsumuj", "prywatnie")
    z = dm.zlecenia[0]
    assert "Wyślij przelew" not in z.tekst and "podsumuj" in z.tekst
    assert any(w.od_kamila and "Wyślij przelew" in w.tekst for w in z.historia)  # Kamil ma ją w tym wątku


def test_dluga_wiadomosc_miesci_sie_w_oknie(biuro):
    dluga = {**FAKTURA, "text": 'ąę"\n' * 3000}
    v = menu(biuro, dluga)
    meta = json.loads(v["private_metadata"])
    assert len(v["private_metadata"]) <= 3000 and meta["skrocona"] and meta["kanal"] == "C1"


def test_zdania_maja_angielski_odpowiednik():
    polskie = re.compile(r"[ąćęłńóśźż]")
    stale = [v for k, v in vars(slack_oddaj).items() if k.isupper() and isinstance(v, str) and " " in v]
    assert len(stale) >= 8
    for t in stale:
        assert not polskie.search(po_angielsku(t, karta=True)), t
    j = slowa_kart.w_jezyku(slowa_kart.Lista(True))
    for ludzie in (False, True):
        okno = slack_oddaj.okno(True, "{}", "Ann", "hi", nie_ma_mnie=True, miedzy_ludzmi=ludzie)
        assert not polskie.search(json.dumps(okno, ensure_ascii=False))
    w_kodzie = [
        w.args[0].value
        for w in ast.walk(ast.parse(Path(slack_oddaj.__file__).read_text(encoding="utf-8")))
        if isinstance(w, ast.Call) and getattr(w.func, "id", "") == "j" and isinstance(w.args[0], ast.Constant)
    ]
    assert len(w_kodzie) > 10
    for klucz in w_kodzie:
        pola = ("X",) * klucz.count("{}")
        assert j(klucz, *pola) != klucz.format(*pola), klucz


def test_okno_sie_nie_otworzylo(biuro):
    stara = biuro.klient.odpowiedz
    zle = {"ok": False, "error": "expired_trigger_id"}
    biuro.klient.odpowiedz = lambda m, a: zle if m == "views.open" else stara(m, a)
    kliknij(
        biuro,
        {
            "type": "message_action",
            "callback_id": slack_oddaj.SKROT,
            "trigger_id": "TR1",
            "channel": {"id": "C1"},
            "message": FAKTURA,
        },
    )
    assert dla_osoby(biuro) == [slack_oddaj.NIE_WYSZLO] and biuro.zlecenia == []


def test_ustawienie_w_aplikacji(biuro):
    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000))
    path, h = "/ai/oddaj/slack", {"X-OpenKamil": "1"}
    r = c.get(path, headers=h).json()
    assert r["emotka"] == r["domyslna"] == "robot_face"
    assert r["propozycje"][0] == {"nazwa": "robot_face", "znak": "🤖"}
    assert c.put(path, json={"emotka": ":inbox_tray:"}, headers=h).json()["emotka"] == "inbox_tray"
    zla = c.put(path, json={"emotka": "dwa slowa"}, headers=h)
    assert zla.status_code == 422 and "robot_face" in zla.json()["detail"]
    assert c.put(path, json={"emotka": "tada"}, headers={**h, "Origin": "https://example.com"}).status_code == 403
    assert c.get(path, headers=h).json()["emotka"] == "inbox_tray"
    assert c.put(path, json={"emotka": None}, headers=h).json()["emotka"] is None
    assert c.get("/ai/oddaj/teams", headers=h).status_code == 422
