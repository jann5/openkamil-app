"""Źródło, które ktoś zmienił albo usunął po odpowiedzi Kamila: następna tura o tym wie (przeczytane.py)."""

import os
import time

import pytest

from openkamil import dysk, narzedzia, przeczytane, slack_narzedzia
from openkamil.db import sesja
from openkamil.kanaly import slack_odebrane
from openkamil.kanaly.slack import SlackKanal
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from tests.test_slack_bez_przegladarki import (  # noqa: F401
    ANIA,
    BIURO,
    KAMIL,
    MAREK,
    MARKETING,
    SZEF,
    ZARZAD,
    adres,
    slack,
    wolaj,
    z_aplikacji,
    ze_slacka,
)

STARA, NOWA = "Przegląd 14 stycznia, firma Iskra", "Przegląd 21 stycznia, firma Płomyk"


def ts(minut):
    return f"{time.time() - minut * 60:.6f}"


def wiadomosc(slack, kanal, t):  # noqa: F811
    return next(m for m in slack.wiad[kanal] if m["ts"] == t)


def zmien(slack, kanal, t, tekst, **pola):  # noqa: F811
    m = wiadomosc(slack, kanal, t)
    stara = dict(m)
    m.update(text=tekst, **pola)
    przeczytane.zdarzenie(
        {
            "type": "message",
            "subtype": "message_changed",
            "channel": kanal,
            "message": dict(m),
            "previous_message": stara,
        }
    )


def usun(slack, kanal, t):  # noqa: F811
    slack.wiad[kanal].remove(wiadomosc(slack, kanal, t))
    przeczytane.zdarzenie({"type": "message", "subtype": "message_deleted", "channel": kanal, "deleted_ts": t})


CZYTANIA = {
    "slack_szukaj": lambda k, t: ("slack_szukaj", {"czego": "przegląd"}),
    "slack_szukaj na kanale": lambda k, t: ("slack_szukaj", {"czego": "przegląd", "kanal": k}),
    "rozmowa_szukaj": lambda k, t: ("rozmowa_szukaj", {"czego": "przegląd", "kanal": k}),
    "link": lambda k, t: ("rozmowa_szukaj", {"link": adres(k, t)}),
    "rozmowa_cala": lambda k, t: ("rozmowa_cala", {"kanal": k}),
}


@pytest.mark.parametrize("czym", CZYTANIA)
def test_zmieniona_wiadomosc_z_kanalu(slack, czym):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    narzedzie, a = CZYTANIA[czym](MARKETING, t)
    odp, zle = wolaj(ze_slacka(ANIA, MARKETING, "7.7"), narzedzie, **a)
    assert not zle and "Iskra" in str(odp)
    assert przeczytane.nota(ze_slacka(ANIA, MARKETING, "7.7")) == ""
    zmien(slack, MARKETING, t, NOWA)
    nota = przeczytane.nota(ze_slacka(ANIA, MARKETING, "7.7"))
    assert "21 stycznia" in nota and "Płomyk" in nota and "Zmieniona" in nota
    assert adres(MARKETING, t) in nota and "czytałeś ją" in nota
    # Dawna odpowiedź stoi w wątku dalej, więc następne pytanie też to dostaje.
    assert "Płomyk" in przeczytane.nota(ze_slacka(ANIA, MARKETING, "7.7"))
    # W innym wątku na kanale nikt tej treści nie dostał.
    assert przeczytane.nota(ze_slacka(ANIA, MARKETING, "8.8")) == ""


def test_usunieta_i_wrocona(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    p = ze_slacka(ANIA, MARKETING, "7.7")
    wolaj(p, "slack_szukaj", czego="przegląd")
    zmien(slack, MARKETING, t, NOWA)
    zmien(slack, MARKETING, t, STARA)
    assert przeczytane.nota(p) == ""
    usun(slack, MARKETING, t)
    nota = przeczytane.nota(p)
    assert "Usunięta" in nota and "Iskra" not in nota


def test_podglad_linku_i_odpowiedz_w_watku_to_nie_zmiana(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA + " https://iskra.example", ts(30))
    p = ze_slacka(ANIA, MARKETING, "7.7")
    wolaj(p, "slack_szukaj", czego="przegląd")
    podglad = [{"from_url": "https://iskra.example", "title": "Iskra", "text": "Przeglądy kominów", "id": 1}]
    zmien(slack, MARKETING, t, STARA + " https://iskra.example", attachments=podglad)
    slack.napisz(MARKETING, MAREK, "ok", ts(1), watek=t)
    assert przeczytane.nota(p) == ""


def test_w_rozmowie_prywatnej_nowa_wiadomosc_to_nowy_watek(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    wolaj(ze_slacka(ANIA, "D0ANIA001", "7.7"), "slack_szukaj", czego="przegląd")
    zmien(slack, MARKETING, t, NOWA)
    assert "Płomyk" in przeczytane.nota(ze_slacka(ANIA, "D0ANIA001", "9.9"))


def test_plik_przy_wiadomosci_usuniety(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, "przegląd, cennik", ts(30), files=[{"id": "F1", "name": "cennik.pdf"}])
    p = ze_slacka(ANIA, MARKETING, "7.7")
    wolaj(p, "slack_szukaj", czego="przegląd")
    zmien(slack, MARKETING, t, "przegląd, cennik", files=[{"id": "F1", "mode": "tombstone"}])
    assert "Zmieniona" in przeczytane.nota(p)


def test_watek_wyniku_stalego_zadania(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    zadanie = ze_slacka(ANIA, MARKETING, None)
    zadanie.rutyna = 7
    wolaj(zadanie, "slack_szukaj", czego="przegląd")
    zmien(slack, MARKETING, t, NOWA)
    assert "Płomyk" in przeczytane.nota(ze_slacka(ANIA, MARKETING, f"{time.time() + 5:.6f}"))
    assert przeczytane.nota(ze_slacka(ANIA, MARKETING, f"{time.time() + 86400:.6f}")) == ""


def test_z_okna_aplikacji(slack):  # noqa: F811
    t = slack.napisz(ZARZAD, SZEF, STARA, ts(30))
    wolaj(z_aplikacji("sprawdź", aplikacja="r1"), "slack_szukaj", czego="przegląd")
    zmien(slack, ZARZAD, t, NOWA)
    assert "Płomyk" in przeczytane.nota(z_aplikacji("i co?", aplikacja="r1"))
    assert przeczytane.nota(z_aplikacji("i co?", aplikacja="r2")) == ""


def test_kto_nie_moze_zobaczyc_dowiaduje_sie_tylko_ze_sie_zmienilo(slack):  # noqa: F811
    t = slack.napisz(ZARZAD, SZEF, STARA, ts(30))
    p = ze_slacka(SZEF, "D0SZEF001", "7.7")
    wolaj(p, "rozmowa_szukaj", link=adres(ZARZAD, t))
    zmien(slack, ZARZAD, t, NOWA)
    assert "Płomyk" in przeczytane.nota(p)
    slack.sklad[ZARZAD] = [MAREK, KAMIL]  # już tam nie należy
    nota = przeczytane.nota(p)
    assert "nie może teraz zobaczyć" in nota
    assert "Płomyk" not in nota and "Iskra" not in nota and ZARZAD not in nota


def test_slack_nie_pokazal_nowej_tresci(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    p = ze_slacka(ANIA, MARKETING, "7.7")
    wolaj(p, "slack_szukaj", czego="przegląd")
    zmien(slack, MARKETING, t, NOWA)
    slack.bledy["conversations_replies"] = "ratelimited"
    nota = przeczytane.nota(p)
    assert "Zmieniona" in nota and "przeczytaj ją jeszcze raz" in nota and "Iskra" not in nota


def test_watek_w_ktorym_kamil_pracuje(slack, monkeypatch):  # noqa: F811
    root = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    slack.napisz(MARKETING, KAMIL, "Przegląd jest 14 stycznia.", ts(28), watek=root)
    k = SlackKanal(slack)
    monkeypatch.setattr(k, "_ja", lambda: KAMIL)
    k._adres = "https://firma.slack.com/"
    m = Miejsce("slack", "T1", MARKETING, root)
    k.kontekst(m, True)
    zmien(slack, MARKETING, root, NOWA)
    k.kontekst(m, True)  # czyta się wątek jeszcze raz, zanim ruszy następna tura
    assert "Płomyk" in przeczytane.nota(ze_slacka(ANIA, MARKETING, root))


def test_po_przerwie_mowia_o_tym_znaczniki(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    u = slack.napisz(MARKETING, ANIA, "Przegląd gaśnic w piątek", ts(29))
    p = ze_slacka(ANIA, MARKETING, "7.7")
    wolaj(p, "slack_szukaj", czego="przegląd")
    wiadomosc(slack, MARKETING, t)["text"] = NOWA
    slack.wiad[MARKETING].remove(wiadomosc(slack, MARKETING, u))
    slack_odebrane.zmiany("T1", [["zmienione", "T1", MARKETING, t], ["usuniete", "T1", MARKETING, u]], True)
    nota = przeczytane.nota(p)
    assert "Płomyk" in nota and "Usunięta" in nota


@pytest.mark.parametrize("skad", ["restart", "za dużo zmian"])
def test_nie_wiadomo_co_sie_zmienilo_sprawdza_samo(slack, monkeypatch, skad):  # noqa: F811
    for i in range(30):
        slack.napisz(MARKETING, ANIA, f"Przegląd numer {i}", ts(60 - i))
    t = slack.napisz(MARKETING, ANIA, STARA, ts(5))
    p = ze_slacka(ANIA, MARKETING, "7.7")
    wolaj(p, "rozmowa_cala", kanal=MARKETING)
    if skad == "restart":
        monkeypatch.setattr(przeczytane, "_start", time.time() + 1)
        monkeypatch.setattr(slack_odebrane, "_znak", {})
    else:
        slack_odebrane.zmiany("T1", [["wszystko", "", "", ""]])
    slack.wolania.clear()
    nota = przeczytane.nota(p)
    assert "Iskra" not in nota and "nie wiadomo, czy są takie same" in nota
    assert slack.wolania.count("conversations_replies") <= przeczytane.MAX_PYTAN
    zmien(slack, MARKETING, t, NOWA)
    assert "Płomyk" in przeczytane.nota(p)


def _z_dysku(**pola):
    return narzedzia.Praca(Gdzie("wlasciciel", "aplikacja", prywatna=True), aplikacja="r1", **pola)


def test_plik_z_komputera(slack, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(dysk, "dostep", lambda p: True)
    f, g = tmp_path / "cennik.txt", tmp_path / "umowa.txt"
    f.write_text("gaśnica 100 zł")
    g.write_text("umowa")
    p = _z_dysku()
    dysk.zaznacz(p, f)
    dysk.zaznacz(p, g)
    os.utime(f, (1, 1))  # sama data, treść ta sama
    assert przeczytane.nota(p) == ""
    f.write_text("gaśnica 120 zł")
    g.unlink()
    nota = przeczytane.nota(p)
    assert f"Plik {f} zmienił się" in nota and f"Pliku {g}" in nota
    monkeypatch.setattr(dysk, "dostep", lambda p: False)
    assert str(f) not in przeczytane.nota(p)


def _w_dzienniku(s, m, rodzaj, id_, tekst, autor="u1", kamil=False):
    z = Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, rodzaj, id_, autor, tekst, od_kamila=kamil)
    dziennik.dopisz(s, z, m.watek)


def test_bez_sygnalu_wynik_ma_godzine_a_nastepna_tura_wie_z_kiedy(slack, monkeypatch):  # noqa: F811
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == "poczta_szukaj")
    monkeypatch.setattr(narzedzia, "_wykonaj", lambda p, n, a: "3 maile")
    p = z_aplikacji("sprawdź pocztę", aplikacja="r1")
    narzedzia._uruchom(p, n, {"czego": "faktura"})
    assert przeczytane.z_kiedy(p).startswith("Stan z ") and przeczytane.z_kiedy(p) == ""
    assert przeczytane.nota(p) == ""  # przed chwilą
    monkeypatch.setattr(przeczytane, "DAWNO_S", -1.0)
    assert "poczta (" in przeczytane.nota(p)


def test_zapis_nie_ma_tresci_ani_numerow(slack):  # noqa: F811
    t = slack.napisz(MARKETING, ANIA, STARA, ts(30))
    wolaj(ze_slacka(ANIA, MARKETING, "7.7"), "slack_szukaj", czego="przegląd")
    plik = przeczytane._sciezka()
    surowe = b"".join(f.read_bytes() for f in plik.parent.iterdir() if f.is_file())
    for x in ("Iskra", MARKETING, t, "firma.slack.com", ANIA):
        assert x.encode() not in surowe, x
    assert plik.stat().st_mode & 0o077 == 0 or os.name == "nt"
    przeczytane.porzadki(time.time() + 31 * 86400, None)
    assert przeczytane._db().execute("SELECT count(*) FROM zrodla").fetchone() == (0,)
    przeczytane.zapomnij()
    assert not plik.exists()


# --- z kim jest rozmowa prywatna --------------------------------------------------------------------------------------
def _czyja(slack, rozmowa="D0NOWA001"):  # noqa: F811
    slack.bledy["conversations_open"] = slack.bledy["conversations_history"] = "missing_scope"
    p = ze_slacka(SZEF, rozmowa, None)
    p.rutyna = 7
    return slack_narzedzia.dostep(p).czyta


def test_czyja_rozmowa_wiadomo_z_wiadomosci(slack):  # noqa: F811
    przeczytane.zdarzenie({"type": "message", "channel": "D0NOWA001", "user": KAMIL, "ts": "1.1"}, KAMIL)
    przeczytane.zdarzenie({"type": "message", "channel": "D0NOWA001", "user": MAREK, "ts": "1.2", "text": "hej"}, KAMIL)
    assert _czyja(slack) == MAREK
    assert "conversations_open" not in slack.wolania


def test_czyja_rozmowa_wiadomo_z_wysylki(slack, monkeypatch):  # noqa: F811
    from openkamil.kanaly import slack_nadawca

    monkeypatch.setattr(slack, "chat_postMessage", lambda **_: {"ok": True, "channel": "D0NOWA001", "ts": "1.1"})
    m = Miejsce("slack", "T1", MAREK, None)
    slack_nadawca.wyslij_tekst(slack, m, "Raport", lambda _: slack.chat_postMessage())
    assert _czyja(slack) == MAREK


def test_czyja_rozmowa_wiadomo_z_dziennika(slack):  # noqa: F811
    m = Miejsce("slack", "T1", "D0NOWA001", "1.1")
    with sesja() as s:
        _w_dzienniku(s, m, Rodzaj.WIADOMOSC, "1.1", "hej", MAREK)
        s.commit()
    assert _czyja(slack) == MAREK


# --- Teams i inne komunikatory ----------------------------------------------------------------------------------------
def test_wiadomosc_w_teams_zmieniona_po_odpowiedzi(slack):  # noqa: F811
    m = Miejsce("teams", "T1", "19:abc", "w1")
    p = narzedzia.Praca(Gdzie("teams:T1:u1", "teams:T1", autor="u1"), kto="teams:T1:u1", miejsce=m)
    with sesja() as s:
        _w_dzienniku(s, m, Rodzaj.WIADOMOSC, "1", "Przeglond 14 stycznia")
        _w_dzienniku(s, m, Rodzaj.EDYCJA, "1", STARA)
        s.commit()
    assert przeczytane.nota(p) == ""  # poprawiona, zanim Kamil odpowiedział
    with sesja() as s:
        _w_dzienniku(s, m, Rodzaj.WIADOMOSC, "2", "Przegląd jest 14 stycznia.", kamil=True)
        _w_dzienniku(s, m, Rodzaj.EDYCJA, "1", NOWA)
        s.commit()
    assert "Płomyk" in przeczytane.nota(p)
