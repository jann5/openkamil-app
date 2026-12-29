"""Stałe zadanie „do mnie w Slacku” zapisane na numer osoby: tekst, plik, karty i odpowiedzi są w jednej rozmowie, a gdy
plik nie dojdzie, wiadomość mówi prawdę i ma przycisk ponownej próby (kanaly/slack_rozmowa.py, rozmowa/ponow_pliki.py)."""

import json
import os
from dataclasses import replace
from datetime import timedelta
from urllib.parse import quote

import pytest
from slack_bolt import App
from slack_bolt.request import BoltRequest
from slack_sdk import WebClient

from openkamil import pliki_oddane, rutyny, szkice, zgoda
from openkamil.db import sesja
from openkamil.db.modele import Meta, Rutyna, ZdarzenieRozmowy
from openkamil.kanaly import slack_nadawca, slack_ponow, slack_rozmowa
from openkamil.kanaly.slack import SlackKanal
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Rozmowa, dziennik, ponow_pliki
from openkamil.rozmowa.model import Miejsce, Nadawca, Odpowiedz, Rodzaj, Zdarzenie, Zlecenie

from .atrapa_slacka import ANIA, BARTEK, AtrapaSlacka
from .test_rutyny import swiat, zaloz  # noqa: F401  (fixture)

DM = "DANIA1"
TEKST = "Raport za wczoraj. W załączniku jest Excel."
POZA = {"auth.test", "users.info", "users.list", "bots.info", "conversations.open", "team.info", "chat.postMessage"}


class PrawdziwySlack(AtrapaSlacka):
    """Jak Slack bez im:write: numer osoby przyjmuje samo chat.postMessage i oddaje numer rozmowy."""

    def __init__(self):
        super().__init__()
        self.bledy["conversations.open"] = "missing_scope"
        self.brak_historii = False
        self.zle: list[str] = []

    def odpowiedz(self, metoda, args):
        gdzie = args.get("channel") or args.get("channel_id") or ""
        if metoda not in POZA and str(gdzie).startswith("U"):
            self.zle.append(metoda)
            return {"ok": False, "error": "invalid_arguments"}
        if metoda == "conversations.history" and self.brak_historii:
            return {"ok": False, "error": "channel_not_found"}
        r = super().odpowiedz(metoda, args)
        if metoda == "chat.postMessage" and r.get("ok"):
            r["channel"] = DM if gdzie == ANIA else gdzie
        return r

    def z(self, metoda):
        return [a for m, a in self.wywolania if m == metoda]


@pytest.fixture
def api():
    for x in (slack_nadawca._kim_, slack_nadawca._odmowy, slack_nadawca._wyslane):
        x.clear()
    a = PrawdziwySlack()
    yield a
    a.shutdown()
    a.server_close()


@pytest.fixture
def s(swiat, api):  # noqa: F811
    """Świat stałych zadań na prawdziwym SlackKanal, z przyciskami."""
    klient = WebClient(token="xoxb-test", base_url=api.adres)  # noqa: S106  (atrapa)
    swiat.api = api
    swiat.slack = SlackKanal(klient)
    swiat.rozmowa = Rozmowa(swiat.slack, swiat.wykonawca)
    swiat.k.zarejestruj(swiat.rozmowa)
    swiat.app = App(
        client=klient,
        token_verification_enabled=False,
        request_verification_enabled=False,
        process_before_response=True,
    )
    slack_ponow.zarejestruj(swiat.app, swiat.rozmowa)
    return swiat


def plik(nazwa="raport.xlsx", folder="z1"):
    p = pliki_oddane._korzen() / folder / nazwa
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"PK raport")
    return p


def zadanie(**k) -> int:
    id_ = zaloz(gdzie=rutyny.Gdzie("slack", "T1", ANIA, True), **k)
    with sesja() as b:
        b.get(Rutyna, id_).wlasciciel = ANIA
    return id_


def uruchom(s, godzin=2):
    s.przewin(s.zegar.teraz + timedelta(hours=godzin))


def rozmowa_zadania(id_):
    with sesja() as b:
        return b.get(Rutyna, id_).rozmowa


def klik(s, w, kto=ANIA):
    """Kliknięcie „Wyślij plik jeszcze raz” pod wiadomością `w` (wywołanie Slacka z blokami)."""
    guzik = next(b for b in bloki(w) if b["type"] == "actions")["elements"][0]
    ts = w.get("ts") or "9.9"
    cialo = {
        "type": "block_actions",
        "team": {"id": "T1"},
        "user": {"id": kto, "team_id": "T1"},
        "channel": {"id": DM},
        "container": {"message_ts": ts, "channel_id": DM},
        "message": {"ts": ts, "text": w["text"], "blocks": bloki(w)},
        "actions": [{**guzik, "action_ts": "1.2", "block_id": "plik"}],
    }
    r = s.app.dispatch(
        BoltRequest(
            body="payload=" + quote(json.dumps(cialo)), headers={"content-type": ["application/x-www-form-urlencoded"]}
        )
    )
    assert r.status == 200


def bloki(w):
    b = w.get("blocks") or []
    return json.loads(b) if isinstance(b, str) else b


def ma_przycisk(w):
    return any(b["type"] == "actions" for b in bloki(w))


def historia(rozmowa=DM):
    with sesja() as b:
        watek = b.query(ZdarzenieRozmowy).filter(ZdarzenieRozmowy.rozmowa == rozmowa).first().watek
        return dziennik.historia(b, Miejsce("slack", "T1", rozmowa, watek))


# --- numer rozmowy -------------------------------------------------------------------------------------------------------
def test_zadanie_zapisane_na_osobe_oddaje_tekst_i_plik(s):
    id_ = zadanie()
    s.wykonawca.odpowiedz = Odpowiedz(TEKST, pliki=(plik(),))
    uruchom(s)
    [tekst] = s.api.wyslane()
    [wyslany] = s.api.z("files.completeUploadExternal")
    assert (tekst["channel"], tekst["text"]) == (ANIA, TEKST)
    assert (wyslany["channel_id"], wyslany["thread_ts"]) == (DM, "9000.0001") and s.api.przeslane
    assert s.api.zle == [] and s.api.z("chat.update") == []

    # Następnego dnia numer jest już znany: zadanie idzie od razu do rozmowy, a jego wątek jest tam, gdzie odpowiedzi.
    uruchom(s, 24)
    assert s.api.wyslane()[1]["channel"] == DM and rozmowa_zadania(id_) == DM
    assert s.api.z("files.completeUploadExternal")[1]["channel_id"] == DM and s.api.zle == []


def test_odpowiedz_czlowieka_w_watku_zna_wynik_zadania(s):
    zadanie()
    uruchom(s)
    s.wykonawca.odpowiedz = "Dodałem."
    s.rozmowa.przyjmij(
        Zdarzenie(
            "slack", "T1", DM, "9000.0001", Rodzaj.WIADOMOSC, "9000.9", autor=ANIA, tekst="dodaj sumę", prywatna=True
        )
    )
    s.spokoj()
    zl = s.wykonawca.zlecenia[-1]
    assert zl.tekst == "dodaj sumę" and [w.tekst for w in zl.historia] == ["Raport: 3 nowe faktury.", "dodaj sumę"]


def test_karta_zgody_i_jej_poprawka_sa_w_watku_zadania(s):
    zadanie()
    osoba = f"slack:T1:{ANIA}"
    sz = szkice.zapisz(
        Gdzie(osoba, "slack:T1", autor=ANIA),
        osoba,
        "mail_wyslij",
        {},
        szkice.Podglad(tytul="Mail", tekst="Dzień dobry"),
        miejsce=Miejsce("slack", "T1", ANIA, ""),
    )
    s.wykonawca.odpowiedz = Odpowiedz("Szkic czeka.", szkice=(sz.id,))
    uruchom(s)
    [wynik, karta] = s.api.wyslane()
    assert (wynik["channel"], karta["channel"], karta["thread_ts"]) == (ANIA, DM, "9000.0001")
    assert szkice.szkic(sz.id).rozmowa == DM and zgoda.karta(sz.id)[0] == DM
    s.rozmowa.popraw(Miejsce("slack", "T1", ANIA, "9000.0001"), ANIA, "popraw szkic", "krócej", prywatna=True)
    s.spokoj()
    zl = s.wykonawca.zlecenia[-1]
    assert zl.miejsce.rozmowa == DM and zl.historia[0].tekst == "Szkic czeka."
    assert slack_rozmowa.prywatna(ANIA) and slack_rozmowa.prywatna(DM) and not slack_rozmowa.prywatna("C1")


def test_numer_z_dawnej_rozmowy_naprawia_zadanie_przed_pierwsza_wiadomoscia(s):
    id_ = zadanie()
    with sesja() as b:
        dziennik.dopisz(b, Zdarzenie("slack", "T1", DM, "", Rodzaj.WIADOMOSC, "1.1", autor=ANIA, tekst="hej"), "1.1")
    s.wykonawca.odpowiedz = Odpowiedz(TEKST, pliki=(plik(),))
    uruchom(s)
    assert s.api.wyslane()[0]["channel"] == DM and rozmowa_zadania(id_) == DM


def test_numer_rozmowy_z_inna_aplikacja_nie_jest_brany(s):
    s.api.brak_historii = True  # Slack nie zna tej rozmowy pod obecnym Kamilem
    id_ = zadanie()
    with sesja() as b:
        dziennik.dopisz(
            b, Zdarzenie("slack", "T1", "DSTARY", "", Rodzaj.WIADOMOSC, "1.1", autor=ANIA, tekst="hej"), "1.1"
        )
        b.merge(Meta(klucz=slack_rozmowa.KLUCZ.format("UINNY", ANIA), wartosc="DSTARY"))
    uruchom(s)
    assert s.api.wyslane()[0]["channel"] == ANIA and rozmowa_zadania(id_) == ANIA


@pytest.mark.parametrize("nie_dojdzie", [False, True])
def test_plik_bez_wczesniejszego_tekstu(s, nie_dojdzie):
    if nie_dojdzie:
        s.api.bledy["files.completeUploadExternal"] = "internal"
    powod = s.slack.wyslij_pliki(Miejsce("slack", "T1", ANIA, ""), (plik(),))
    [zapowiedz] = s.api.wyslane()
    assert zapowiedz["channel"] == ANIA and zapowiedz["text"] == "Wysyłam plik: raport.xlsx"
    if nie_dojdzie:
        assert powod == "Slack nie przyjął pliku"
        assert [(d["channel"], d["ts"]) for d in s.api.z("chat.delete")] == [(DM, "9000.0001")]
        return
    assert powod is None and s.api.z("files.completeUploadExternal")[0]["channel_id"] == DM
    # Drugi plik: numer jest znany, więc bez zapowiedzi, także po ponownym starcie.
    drugi = SlackKanal(WebClient(token="xoxb-test", base_url=s.api.adres))  # noqa: S106  (atrapa)
    assert drugi.wyslij_pliki(Miejsce("slack", "T1", ANIA, ""), (plik("b.csv"),)) is None
    assert len(s.api.wyslane()) == 1


def test_wszystko_w_rozmowie_osoby_idzie_pod_jej_numer(s):
    k = s.slack.client
    k.chat_postMessage(channel=ANIA, text="start")
    k.chat_update(channel=ANIA, ts="1.1", text="b")
    k.reactions_add(channel=ANIA, timestamp="1.1", name="eyes")
    k.reactions_remove(channel=ANIA, timestamp="1.1", name="eyes")
    k.conversations_replies(channel=ANIA, ts="1.1")
    k.chat_postEphemeral(channel=ANIA, user=ANIA, text="x")
    k.chat_delete(channel=ANIA, ts="1.1")
    assert s.api.zle == []
    assert {a["channel"] for m, a in s.api.wywolania if m not in ("chat.postMessage", "conversations.open")} == {DM}
    assert [a["channel"] for m, a in s.api.odczyty if m == "conversations.replies"] == [DM]
    k.chat_postMessage(channel="C1", text="kanał")
    assert s.api.wyslane()[-1]["channel"] == "C1"


# --- plik nie doszedł ----------------------------------------------------------------------------------------------------
def nieudany(s, **pola):
    s.api.bledy["files.completeUploadExternal"] = "invalid_arguments"
    zadanie()
    s.wykonawca.odpowiedz = Odpowiedz(TEKST, pliki=(plik(),), **pola)
    uruchom(s)
    [w] = s.api.z("chat.update")
    return w


def test_wiadomosc_mowi_ze_zalacznika_nie_ma_i_ma_przycisk(s):
    w = nieudany(s)
    assert (w["channel"], w["ts"]) == (DM, "9000.0001")
    assert w["text"].startswith("Uwaga: załącznika tu nie ma") and w["text"].endswith(TEKST)
    assert "raport.xlsx" in w["text"] and "ekranie Pliki" in w["text"] and "Slack nie przyjął pliku" in w["text"]
    assert ma_przycisk(w) and len(s.api.wyslane()) == 1  # bez drugiej wiadomości
    assert historia()[-1].tekst.startswith("Uwaga: załącznika tu nie ma")


def test_przycisk_wysyla_plik_i_wraca_pierwotna_tresc(s):
    w = nieudany(s)
    klik(s, w)  # dalej nie idzie: przycisk zostaje, osoba wie dlaczego
    [e] = s.api.z("chat.postEphemeral")
    assert "dalej nie doszedł" in e["text"] and len(s.api.z("chat.update")) == 1

    del s.api.bledy["files.completeUploadExternal"]
    klik(s, w, kto=BARTEK)
    assert "tylko osoba" in s.api.z("chat.postEphemeral")[-1]["text"]
    ile = len(s.api.z("files.completeUploadExternal"))
    klik(s, w)
    assert len(s.api.z("files.completeUploadExternal")) == ile + 1
    assert s.api.z("files.completeUploadExternal")[-1]["thread_ts"] == "9000.0001"
    po = s.api.z("chat.update")[-1]
    assert po["text"] == TEKST and not ma_przycisk(po)
    assert historia()[-1].tekst == TEKST
    klik(s, w)  # drugi klik: pliku nie ma drugi raz
    assert len(s.api.z("files.completeUploadExternal")) == ile + 1


def test_plik_ktory_mogl_dojsc_nie_ma_przycisku(s):
    s.api.bledy["files.completeUploadExternal"] = "internal_error"
    zadanie()
    s.wykonawca.odpowiedz = Odpowiedz(TEKST, pliki=(plik(),))
    uruchom(s)
    [w] = s.api.z("chat.update")
    assert w["text"].startswith("Uwaga: nie wiem, czy doszło") and not ma_przycisk(w)


def test_przerwana_wysylka_nie_blokuje_przycisku_na_zawsze(s):
    w = nieudany(s)
    [z] = pliki_oddane._korzen().glob("*/.oddane/ponow-*.json")
    zajety = z.rename(z.with_suffix(".wysylam"))
    os.utime(zajety)
    del s.api.bledy["files.completeUploadExternal"]
    klik(s, w)
    assert "Już wysyłam" in s.api.z("chat.postEphemeral")[-1]["text"]
    os.utime(zajety, (1, 1))
    klik(s, w)
    assert s.api.z("chat.update")[-1]["text"] == TEKST


def test_usuniety_plik_i_dlugi_wynik(s):
    s.api.bledy["files.completeUploadExternal"] = "invalid_arguments"
    zadanie()
    p, dlugi = plik(), "\n\n".join(f"Punkt {i}. " + "tekst " * 400 for i in range(12))
    s.wykonawca.odpowiedz = Odpowiedz(dlugi, pliki=(p,))
    uruchom(s)
    [w] = s.api.z("chat.update")
    assert w["text"].startswith("Uwaga: załącznika tu nie ma") and not ma_przycisk(w)
    w2 = s.api.wyslane()[-1]  # przycisk stoi w wątku
    assert w2["thread_ts"] == "9000.0001" and ma_przycisk(w2)
    p.unlink()
    klik(s, w2)
    assert "już nie mam" in s.api.z("chat.postEphemeral")[-1]["text"]


def test_odpowiedz_w_watku_tez_ma_przycisk_i_wraca_do_swojej_tresci(s):
    s.api.bledy["files.completeUploadExternal"] = "invalid_arguments"
    m = Miejsce("slack", "T1", DM, "1.1")
    zl = Zlecenie(miejsce=m, zlecajacy=ANIA, tekst="zrób raport", historia=[], prywatna=True)
    s.rozmowa._odpisz(zl, Odpowiedz(TEKST, pliki=(plik(),)))
    [w] = s.api.z("chat.update")
    assert w["text"].count("Uwaga:") == 1 and w["text"].endswith(TEKST) and ma_przycisk(w)
    del s.api.bledy["files.completeUploadExternal"]
    klik(s, w)
    assert s.api.z("chat.update")[-1]["text"] == TEKST


def test_po_angielsku(s):
    s.api.bledy["files.completeUploadExternal"] = "invalid_arguments"
    m = Miejsce("slack", "T1", DM, "1.1")
    zl = Zlecenie(miejsce=m, zlecajacy=ANIA, tekst="please make me the sales report", historia=[], prywatna=True)
    s.rozmowa._odpisz(zl, Odpowiedz("The Excel file is attached.", pliki=(plik("a.xlsx"), plik("b.xlsx"))))
    [w] = s.api.z("chat.update")
    assert w["text"].startswith("Note: the attachment isn’t here") and "a.xlsx, b.xlsx" in w["text"]
    assert bloki(w)[-1]["elements"][0]["text"]["text"] == "Send the files again"


def test_gdy_nie_da_sie_poprawic_wiadomosci_powod_idzie_osobno(s):
    s.api.bledy["chat.update"] = "cant_update_message"
    s.api.bledy["files.completeUploadExternal"] = "invalid_arguments"
    zadanie()
    s.wykonawca.odpowiedz = Odpowiedz(TEKST, pliki=(plik(),))
    uruchom(s)
    assert "nie udało mi się wysłać pliku" in s.api.wyslane()[-1]["text"]


def test_plik_do_osoby_nie_wylacza_nazwy_specjalisty(s):
    s.api.zakresy = "chat:write,users:read,chat:write.customize"
    zadanie()
    s.wykonawca.odpowiedz = Odpowiedz(TEKST, pliki=(plik(),), nadawca=Nadawca("Księgowość", "abacus"))
    uruchom(s)
    assert s.api.z("files.completeUploadExternal")[0]["channel_id"] == DM and not slack_nadawca._odmowy


def test_obcy_znak_nie_wychodzi_poza_foldery_zlecen(s):
    for znak in ("../../x", "", "*", "0" * 15):
        assert ponow_pliki.wyslij(s.rozmowa, znak, ANIA).tekst == ponow_pliki.NIE_MA
    z = ponow_pliki.Zapis(Miejsce("slack", "T1", DM, "1"), "1", ANIA, "t", "t", None, False, (plik(),))
    assert (
        ponow_pliki._zapisz(z) and ponow_pliki._zapisz(replace(z, pliki=(pliki_oddane._korzen().parent / "x",))) is None
    )
