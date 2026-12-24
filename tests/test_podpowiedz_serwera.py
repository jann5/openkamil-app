"""Podpowiedź o serwerze: tylko z prawdziwego zdarzenia (zadanie spóźnione, bo komputer był wyłączony albo spał),
tylko dla właściciela, najwyżej raz na 7 dni i nigdy w odpowiedzi na wiadomość."""

import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from openkamil import podpowiedz_serwera as ps
from openkamil.db import sesja
from openkamil.db.modele import ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.kanaly import tozsamosc
from openkamil.przerwanie import LIMIT, Przerwanie
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_kolejka_trwala import czekaj_az
from tests.test_rutyny import KANAL_C, START, swiat, zaloz  # noqa: F401  (swiat: fixture)
from tests.test_slack_centrala import PrzekaznikOtwarty, czekaj, od_slacka, podlaczony, slack  # noqa: F401

LINK = "https://openkamil.com/start/?sciezka=serwer"
DZIEWIATA = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)  # 9:00 w Warszawie


class Komputer:
    """Komputer na niby: kiedy się włączył i czy program na nim ruszył od nowa."""

    def __init__(self, monkeypatch):
        self.mp = monkeypatch
        self.wlaczony = (START - timedelta(days=3)).timestamp()

    def wylacz_i_wlacz(self, kiedy: datetime) -> None:
        self.wlaczony = kiedy.timestamp()
        self.mp.setattr(ps, "_widziany", None)  # po włączeniu program startuje od nowa
        self.mp.setattr(ps, "_zapisany", None)


@pytest.fixture
def komputer(monkeypatch):
    """Właściciel w Slacku to U_ANIA, sprzedaż serwerów trwa."""
    skad = {**dict.fromkeys(tozsamosc._SKAD, lambda: None), "slack": lambda: ("T1", "U_ANIA")}
    monkeypatch.setattr(tozsamosc, "_SKAD", skad)
    monkeypatch.setattr(ps, "sprzedaz_trwa", lambda: True)
    k = Komputer(monkeypatch)
    monkeypatch.setattr(ps, "_wlaczony_od", lambda: k.wlaczony)
    monkeypatch.setattr(ps, "_widziany", None)
    monkeypatch.setattr(ps, "_zapisany", None)
    return k


def o_serwerze(teksty) -> int:
    return sum("plany serwera" in t for t in teksty)


def wylaczony_o_dziewiatej(swiat, komputer) -> None:  # noqa: F811
    """Program działa o 8:00, komputer gaśnie i wstaje o 12:00 (czasu warszawskiego), zadanie o 9:00 przepadło."""
    swiat.krok()
    komputer.wylacz_i_wlacz(datetime(2026, 12, 16, 11, 0, tzinfo=UTC))
    swiat.zegar.teraz = datetime(2026, 12, 16, 11, 5, tzinfo=UTC)


def test_wylaczony_laptop_jedna_podpowiedz(swiat, komputer):  # noqa: F811
    zaloz()
    zaloz(pora=Pora(CODZIENNIE, 10))
    wylaczony_o_dziewiatej(swiat, komputer)
    assert swiat.krok() == 2
    wyniki = swiat.kanal.w_rozmowie("D1")
    assert len(wyniki) == 2 and all(w.startswith("(Spóźnione:") for w in wyniki)
    assert o_serwerze(wyniki) == 1
    assert sum(f"[plany serwera]({LINK})" in w for w in wyniki) == 1
    # Zdanie nie trafia do historii, z której Kamil układa odpowiedzi.
    with sesja() as s:
        wpisy = [w.tekst for w in s.query(ZdarzenieRozmowy).filter(ZdarzenieRozmowy.rozmowa == "D1")]
    assert len(wpisy) == 2 and o_serwerze(wpisy) == 0
    assert ps.dla_aplikacji(swiat.zegar.teraz) == {
        "pokaz": False,  # tydzień ciszy po zdaniu w wiadomości
        "powod": "spoznione_zadania",
        "liczba": 2,
        "od": DZIEWIATA.isoformat(),
        "do": (DZIEWIATA + timedelta(hours=1)).isoformat(),
    }


def test_drugi_raz_w_tym_samym_tygodniu_cisza(swiat, komputer):  # noqa: F811
    zaloz()
    wylaczony_o_dziewiatej(swiat, komputer)
    assert swiat.krok() == 1
    swiat.zegar.teraz = datetime(2026, 12, 17, 11, 0, tzinfo=UTC)  # przez noc spał: przerwa w tykaniu zegara
    assert swiat.krok() == 1
    wyniki = swiat.kanal.w_rozmowie("D1")
    assert len(wyniki) == 2 and wyniki[1].startswith("(Spóźnione:") and o_serwerze(wyniki) == 1
    assert ps.dla_aplikacji(swiat.zegar.teraz)["liczba"] == 2
    ps._zapisz(ps.STAN, {"pokazana": int(time.time() - ps.PAMIEC_S - 60)})  # po tygodniu wolno znowu
    swiat.zegar.teraz = datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    assert swiat.krok() == 1
    assert o_serwerze(swiat.kanal.w_rozmowie("D1")) == 2


def test_uspiony_laptop_w_porze_zadania(swiat, komputer):  # noqa: F811
    zaloz()
    swiat.krok()
    swiat.zegar.teraz = datetime(2026, 12, 16, 9, 30, tzinfo=UTC)
    assert swiat.krok() == 1
    assert o_serwerze(swiat.kanal.w_rozmowie("D1")) == 1


def test_przypomnienie_spoznione_przez_wylaczony_komputer(swiat, komputer):  # noqa: F811
    zaloz(przypomnienie=True)
    wylaczony_o_dziewiatej(swiat, komputer)
    assert swiat.krok() == 1
    (tekst,) = swiat.kanal.w_rozmowie("D1")
    assert o_serwerze([tekst]) == 1 and LINK in tekst


def test_spoznienie_z_innego_powodu_cisza(swiat, komputer):  # noqa: F811
    """Komputer działa cały czas, a zadanie czeka, bo Slack się nie połączył."""
    zaloz()
    swiat.k._kanaly.clear()
    while swiat.zegar.teraz < DZIEWIATA + timedelta(minutes=10):
        swiat.zegar.teraz += timedelta(seconds=60)
        swiat.krok()
    swiat.k.zarejestruj(swiat.rozmowa)
    assert swiat.krok() == 1
    (wynik,) = swiat.kanal.w_rozmowie("D1")
    assert wynik.startswith("(Spóźnione:") and o_serwerze([wynik]) == 0
    assert ps.dla_aplikacji(swiat.zegar.teraz)["liczba"] == 0


def test_limit_ai_cisza(swiat, komputer):  # noqa: F811
    zaloz()
    proby = []

    def praca(z):
        proby.append(z)
        if len(proby) == 1:
            z.sterowanie.przerwanie = Przerwanie(LIMIT, "Claude", time.time() + 3600)
            z.sterowanie.odlozone = True
        return "Raport: 3 nowe faktury."

    swiat.rozmowa.wykonawca = praca
    swiat.zegar.teraz = DZIEWIATA
    assert swiat.h.krok() == 1
    czekaj_az(lambda: len(proby) == 1 and not swiat.k.w_toku())
    with sesja() as s:
        s.query(ZlecenieWKolejce).one().nie_przed = None
    with swiat.k._lock:
        swiat.k._lock.notify_all()
    swiat.spokoj()
    assert len(proby) == 2
    assert o_serwerze(swiat.kanal.w_rozmowie("D1") + [t for _, t in swiat.kanal.wyslane]) == 0
    assert ps.dla_aplikacji(swiat.zegar.teraz)["liczba"] == 0


def test_nie_pokazuj_cisza_na_stale(swiat, komputer):  # noqa: F811
    zaloz()
    ps.ustaw("nie_pokazuj")
    wylaczony_o_dziewiatej(swiat, komputer)
    assert swiat.krok() == 1
    assert o_serwerze(swiat.kanal.w_rozmowie("D1")) == 0
    assert ps.dla_aplikacji(swiat.zegar.teraz)["pokaz"] is False
    ps.ustaw("pokazuj")
    assert ps.dla_aplikacji(swiat.zegar.teraz)["pokaz"] is True


@pytest.mark.parametrize("powod", ["sprzedaz", "serwer", "kolega", "kanal"])
def test_kiedy_zdania_nie_ma(swiat, komputer, monkeypatch, tmp_path, powod):  # noqa: F811
    if powod == "sprzedaz":
        monkeypatch.setattr(ps, "sprzedaz_trwa", lambda: False)
    elif powod == "serwer":
        (tmp_path / "dockerenv").touch()
        monkeypatch.setattr(spoznienie, "DOCKER", tmp_path / "dockerenv")
    elif powod == "kolega":
        skad = {**tozsamosc._SKAD, "slack": lambda: ("T1", "U_SZEF")}
        monkeypatch.setattr(tozsamosc, "_SKAD", skad)
    zaloz(KANAL_C) if powod == "kanal" else zaloz()
    wylaczony_o_dziewiatej(swiat, komputer)
    assert swiat.krok() == 1
    teksty = [t for _, t in swiat.kanal.nowe] + [t for _, t in swiat.kanal.wyslane]
    assert teksty and o_serwerze(teksty) == 0


def test_nieudana_wysylka_nie_zjada_tygodnia(swiat, komputer):  # noqa: F811
    m = Miejsce("slack", "T1", "D1", "")
    with pytest.raises(ConnectionError):
        with ps.przy_zdarzeniu(True, m, "U_ANIA", True, "wynik", str):
            raise ConnectionError
    with ps.przy_zdarzeniu(True, m, "U_ANIA", True, "wynik", str) as tekst:
        assert LINK in tekst
    with ps.przy_zdarzeniu(True, m, "U_ANIA", True, "wynik", str) as tekst:
        assert tekst == "wynik"


@pytest.mark.parametrize("czy_spal", [True, False])
def test_spozniona_odpowiedz_bez_serwera(swiat, komputer, czy_spal):  # noqa: F811
    """Wiadomość, która czekała, dostaje dopisek o spóźnieniu bez słowa o serwerze. Aplikacja liczy ją tylko wtedy,
    gdy z zapisów wynika, że komputer był wyłączony."""
    teraz = datetime.now(UTC)
    od = teraz.timestamp() - 3600
    if czy_spal:
        ps.puls(teraz - timedelta(hours=2))
    else:
        ps.puls(teraz - timedelta(seconds=20))
    zdarzenie = Zdarzenie(
        "slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, "1.1", "U_ANIA", "policz faktury", prywatna=True, spoznione_od=od
    )
    swiat.rozmowa.przyjmij(zdarzenie)
    czekaj_az(lambda: swiat.kanal.wyslane)
    ((_, tekst),) = swiat.kanal.wyslane
    assert tekst.startswith("(Odpowiedź spóźniona:") and o_serwerze([tekst]) == 0 and LINK not in tekst
    dane = ps.dla_aplikacji()
    assert (dane["powod"], dane["liczba"]) == (("czekaly_prosby", 1) if czy_spal else (None, 0))


def test_api_dla_okna_i_telefonu(swiat, komputer):  # noqa: F811
    from openkamil import telefon_api
    from openkamil.app import utworz_api

    pusto = {"pokaz": False, "powod": None, "liczba": 0, "od": None, "do": None}
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    for przedrostek in ("", "/ai"):
        assert c.get(f"{przedrostek}/podpowiedz-serwera").json() == pusto
        assert c.post(f"{przedrostek}/podpowiedz-serwera", json={"co": "pokazana"}).status_code == 204
    assert c.post("/ai/podpowiedz-serwera", json={"co": "inne"}).status_code == 422
    assert telefon_api.dozwolone("GET", "/podpowiedz-serwera")
    assert telefon_api.dozwolone("POST", "/podpowiedz-serwera")
    obcy = TestClient(utworz_api(), base_url="http://localhost", client=("10.0.0.5", 1))
    assert obcy.get("/ai/podpowiedz-serwera").status_code == 403


@pytest.mark.parametrize(
    ("oferta", "trwa"),
    [
        ('{"sprzedaz": "zywa", "wolne": true}', True),
        ('{"sprzedaz": "zywa", "wolne": false}', False),
        ('{"sprzedaz": "test", "wolne": true}', False),
        ('{"sprzedaz": "wylaczona"}', False),
        ("<html>404</html>", False),
    ],
)
def test_sprzedaz_tylko_gdy_naprawde_trwa(monkeypatch, oferta, trwa):
    import io

    monkeypatch.setattr(ps, "_oferta", None)
    pytania = []

    def urlopen(zapytanie, timeout):
        pytania.append(zapytanie.full_url)
        return io.BytesIO(oferta.encode())

    monkeypatch.setattr(ps.urllib.request, "urlopen", urlopen)
    assert ps.sprzedaz_trwa() is trwa and ps.sprzedaz_trwa() is trwa
    assert pytania == ["https://openkamil.com/serwery/oferta"]  # druga odpowiedź z pamięci


def test_czas_wlaczenia_komputera():
    start = ps._wlaczony_od()
    assert start is None or 0 < start < time.time()


@pytest.mark.parametrize(("kto", "jest"), [("U_ANIA", True), ("U_SZEF", False)])
def test_staly_przycisk_w_ustawieniach_slacka(swiat, komputer, kto, jest):  # noqa: F811
    from openkamil import ustawienia_osoby
    from openkamil.kanaly import slack_ustawienia as su

    stan = ustawienia_osoby.stan("slack", "T1", kto)
    okno = su.okno(stan, su.Skad(skad="D1", adres=""))
    guziki = [e for b in okno["blocks"] if b["type"] == "actions" for e in b["elements"]]
    przyciski = [(g["text"]["text"], g["url"]) for g in guziki if g["action_id"] == su.AKCJA_SERWER]
    assert przyciski == ([("Kamil całą dobę", LINK)] if jest else [])


def test_kolega_pisal_przy_wylaczonym_komputerze_wlasciciel_widzi_to_w_aplikacji(slack, komputer):  # noqa: F811
    """Cała droga: wiadomość z kolejki przekaźnika, Slack, kolejka Kamila, `GET /podpowiedz-serwera`. Przekaźnik o
    serwerze nie mówi nikomu, więc to jest jedyne miejsce, w którym właściciel się o tym dowiaduje."""
    zrob, atrapa, zlecenia = slack
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    assert czekaj(lambda: atrapa.wyslane())  # powitanie
    przed = len(atrapa.wyslane())
    teraz = time.time()
    zgasl, napisana = teraz - 3 * 3600, teraz - 3600
    ps.puls(datetime.fromtimestamp(zgasl, UTC))  # ostatni znak życia programu przed wyłączeniem
    komputer.wylacz_i_wlacz(datetime.fromtimestamp(teraz - 600, UTC))
    wzmianka = {
        "type": "event_callback",
        "team_id": "T1",
        "event_id": "EvKolega",
        "event_time": int(napisana),
        "event": {
            "type": "message",
            "channel": "C1",
            "channel_type": "channel",
            "user": "U_BARTEK",
            "text": "<@UKAMIL> policz faktury",
            "ts": f"{napisana:.6f}",
            "team": "T1",
        },
    }
    m = json.loads(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(wzmianka)}))
    # Przekaźnik ostatni raz słyszał komputer pół minuty po tym znaku życia.
    p.kolejka.append(json.dumps({**m, "z_kolejki": True, "wylaczony_od": int((zgasl + 30) * 1000)}))
    assert czekaj(lambda: len(atrapa.wyslane()) > przed)
    assert zlecenia == ["policz faktury"]
    assert o_serwerze(w["text"] for w in atrapa.wyslane()) == 0  # ani koledze, ani w wątku
    stan = ps.dla_aplikacji()
    assert (stan["pokaz"], stan["powod"], stan["liczba"]) == (True, ps.CZEKALY_PROSBY, 1)
    p.close()
    s.zamknij()
