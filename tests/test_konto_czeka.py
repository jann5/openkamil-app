"""Konto AI niepołączone albo wygasłe: zlecenie z kolejki czeka i rusza samo, gdy konto wróci (openkamil.kolejka)."""

import json
import time

import pytest

from openkamil import kolejka as kol
from openkamil import konto_czeka, naprawy, poprawka, przerwanie
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.przerwanie import LOGOWANIE, Przerwanie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Rodzaj, Zdarzenie, Zlecenie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany
from tests.test_zlecenia_limit import kolejka, w_watku, wiersz  # noqa: F401  (fikstura)

ZAPYTAJ = poprawka.zapytaj  # prawdziwe, zanim conftest podstawi atrapę
CMD = "docker compose exec kamil openkamil podlacz ai"


@pytest.fixture
def konto(monkeypatch):
    """Konto AI na niby: `gotowe` przełącza test, `dm` zbiera prywatne wiadomości do właściciela."""

    class Konto:
        gotowe = False
        zalogowane = False  # dostawca konto odrzucił, ale jego program mówi, że jest zalogowane
        dm: list[tuple[str, str]] = []
        dochodzi = True
        guziki: list = []

    k = Konto()
    k.dm, k.guziki = [], []

    def napisz(_kanal, _zespol, osoba, tekst, przycisk=None):
        if k.dochodzi:
            k.dm.append((osoba, tekst))
            k.guziki.append(przycisk)
        return k.dochodzi

    monkeypatch.setattr(ustawienia(), "polecenie_ai", CMD)
    monkeypatch.setattr(kol, "KONTO_CO", 0.1)
    monkeypatch.setattr(konto_czeka, "gotowe", lambda _kanal: k.gotowe)
    monkeypatch.setattr(konto_czeka, "mozna_sprobowac", lambda _kanal: k.gotowe or k.zalogowane)
    monkeypatch.setattr(konto_czeka, "napisz_wlascicielowi", napisz)
    return k


class Praca:
    def __init__(self, konto, zaczete=False):
        self.konto, self.zaczete = konto, zaczete
        self.zlecenia: list[Zlecenie] = []

    def __call__(self, z: Zlecenie) -> str:
        self.zlecenia.append(z)
        if not self.konto.gotowe:
            z.sterowanie.odloz(None, Przerwanie(LOGOWANIE, "Claude", ruszyla=self.zaczete))
            return ""
        return "Raport gotowy."


def start(kolejka, praca, naraz=2):  # noqa: F811
    k, kanal = kolejka(naraz=naraz), Kanal()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    return k, kanal, r


def na_kanale(ts: str, tekst: str) -> Zdarzenie:
    return Zdarzenie("slack", "T1", "C1", ts, Rodzaj.WIADOMOSC, ts, autor="U_ANIA", tekst=tekst, wzmianka=True)


def na_kanale_w_watku(watek: str, ts: str, autor: str, tekst: str) -> Zdarzenie:
    return Zdarzenie("slack", "T1", "C1", watek, Rodzaj.WIADOMOSC, ts, autor=autor, tekst=tekst)


def test_prywatnie_mowi_raz_z_poleceniem_i_rusza_samo(kolejka, konto):  # noqa: F811
    praca = Praca(konto)
    k, kanal, r = start(kolejka, praca)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("1.1"))
    time.sleep(0.5)  # kolejka nie próbuje w kółko
    w = wiersz()
    assert w.stan == kol.CZEKA and w.proby == 0 and len(praca.zlecenia) == 1
    (tekst,) = kanal.teksty("1.1")
    assert "wygasło" in tekst and CMD in tekst and "wrócę do tego sam" in tekst
    assert konto.dm == []  # rozmowa i tak jest prywatna
    konto.gotowe = True
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.teksty("1.1")[1:] == ["Raport gotowy."]
    assert "na_konto" not in json.loads(wiersz().dane)


def test_na_kanale_jedna_prywatna_wiadomosc_na_wszystkie_zlecenia(kolejka, konto):  # noqa: F811
    k, kanal, r = start(kolejka, Praca(konto))
    for ts in ("2.1", "2.2"):
        r.przyjmij(na_kanale(ts, f"raport {ts}"))
        czekaj_az(lambda ts=ts: kanal.teksty(ts))
        assert CMD not in kanal.teksty(ts)[0] and "Wysłałem Ci prywatnie" in kanal.teksty(ts)[0]
    assert [o for o, _ in konto.dm] == ["U_ANIA"] and CMD in konto.dm[0][1]
    konto.gotowe = True
    czekaj_az(lambda: set(stany().values()) == {"gotowe"})


def test_gdy_prywatna_nie_dojdzie_polecenie_jest_w_watku(kolejka, konto):  # noqa: F811
    konto.dochodzi = False
    k, kanal, r = start(kolejka, Praca(konto))
    r.przyjmij(na_kanale("3.1", "raport"))
    czekaj_az(lambda: kanal.teksty("3.1"))
    assert CMD in kanal.teksty("3.1")[0]


def test_przezywa_restart_i_nie_powtarza_informacji(kolejka, konto):  # noqa: F811
    praca = Praca(konto)
    k, kanal, r = start(kolejka, praca)
    r.przyjmij(dm("4.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("4.1"))
    k.zatrzymaj()
    konto.gotowe = True
    k2 = kolejka()
    k2.zarejestruj(Rozmowa(kanal, praca))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.teksty("4.1")[1:] == ["Raport gotowy."]


def test_zaczeta_praca_dostaje_uwage_zeby_nie_powtarzac(kolejka, konto):  # noqa: F811
    praca = Praca(konto, zaczete=True)
    k, kanal, r = start(kolejka, praca)
    r.przyjmij(dm("5.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("5.1"))
    konto.gotowe = True
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert "Nie rób drugi raz niczego, co coś wysłało" in praca.zlecenia[-1].nota


def test_stop_anuluje_czekajace(kolejka, konto):  # noqa: F811
    praca = Praca(konto)
    k, kanal, r = start(kolejka, praca)
    r.przyjmij(dm("7.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("7.1"))
    r.przyjmij(w_watku("7.1", "7.2", "U_ANIA", "stop"))
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE])
    konto.gotowe = True
    time.sleep(0.5)
    assert len(praca.zlecenia) == 1


def test_kazda_wiadomosc_w_watku_dostaje_prawde_i_droge(kolejka, konto):  # noqa: F811
    """Zgłoszenie właściciela: na „już”, „jak” i „i?” Kamil odpisywał, że właśnie próbuje, choć konta nie było."""
    praca = Praca(konto)
    k, kanal, r = start(kolejka, praca)
    r.przyjmij(na_kanale("20.1", "przypomnij mi o 20:45 o spotkaniu"))
    czekaj_az(lambda: kanal.teksty("20.1"))
    assert "Wysłałem Ci prywatnie" in kanal.teksty("20.1")[0]
    for i, slowa in enumerate(("juz", "jak", "i?", "przypomnij mi o 20:45 o spotkaniu"), 2):
        r.przyjmij(na_kanale_w_watku("20.1", f"20.{i}", "U_ANIA", slowa))
        czekaj_az(lambda i=i: len(kanal.teksty("20.1")) == i)
        tekst = kanal.teksty("20.1")[-1]
        assert "Połączenie z kontem Claude wygasło." in tekst and CMD in tekst, tekst
        assert "wrócę do tego sam" in tekst and "Twoją wiadomość też uwzględnię." in tekst
        assert "próbuję" not in tekst and "prywatnie" not in tekst
    time.sleep(0.4)
    assert len(praca.zlecenia) == 1 and len(kanal.teksty("20.1")) == 5  # bez prób, które nie mogą się udać
    konto.gotowe = True
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.teksty("20.1")[5:] == ["Raport gotowy."]
    assert "i?" in praca.zlecenia[-1].tekst


def test_po_polaczeniu_slowo_osoby_rusza_od_razu(kolejka, konto, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kol, "KONTO_CO", 3600)  # tylko słowo osoby, bez obiegu w tle
    praca = Praca(konto)
    k, kanal, r = start(kolejka, praca)
    k._konta_kiedy = time.monotonic()
    r.przyjmij(dm("21.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("21.1"))
    k.zmien_dane(wiersz().id, lambda d: d["na_konto"].update(od="2026-01-01T00:00:00+00:00"))
    konto.gotowe = True
    r.przyjmij(w_watku("21.1", "21.2", "U_ANIA", "już"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.teksty("21.1")[1:] == [kol.DOPISANE_RUSZAM, "Raport gotowy."]
    assert "już" in praca.zlecenia[-1].tekst
    assert "Prośba czekała na podłączenie od" in praca.zlecenia[-1].nota  # termin mógł minąć, więc najpierw pyta


@pytest.mark.parametrize(
    ("prosba", "slowo", "odpowiedz", "podpis"),
    [
        (
            "przypomnij mi o 20:45 o spotkaniu",
            "jak",
            "Dalej nie mogę nad tym pracować. Połączenie z kontem Claude wygasło. Kliknij „Napraw” i zaloguj się w "
            "oknie, które otworzę na komputerze Kamila, a wrócę do tego sam („stop” anuluje). Twoją wiadomość też "
            "uwzględnię.",
            "Napraw",
        ),
        (
            "please remind me about the meeting at 8:45",
            "how do I do that?",
            "I still can’t work on this. The connection to the Claude account has expired. Click “Fix” and sign in in the "
            "window I’ll open on Kamil’s computer, and I’ll come back to this on my own (“stop” cancels). I’ll include "
            "your message too.",
            "Fix",
        ),
    ],
)
def test_w_aplikacji_odpowiedz_ma_przycisk_napraw(kolejka, konto, monkeypatch, prosba, slowo, odpowiedz, podpis):  # noqa: F811
    monkeypatch.setattr(naprawy, "mozna", lambda: True)

    class ZPrzyciskami(Kanal):
        przyciski: list = []

        def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
            self.przyciski.append(przycisk)
            return super().odpisz(miejsce, tekst, wzmianka, przycisk)

    k, kanal = kolejka(naraz=2), ZPrzyciskami()
    r = Rozmowa(kanal, Praca(konto))
    k.zarejestruj(r)
    r.przyjmij(na_kanale("24.1", prosba))
    czekaj_az(lambda: kanal.teksty("24.1"))
    r.przyjmij(na_kanale_w_watku("24.1", "24.2", "U_ANIA", slowo))
    czekaj_az(lambda: len(kanal.teksty("24.1")) == 2)
    assert kanal.teksty("24.1")[1] == odpowiedz
    guzik = kanal.przyciski[-1]
    assert (guzik.etykieta, guzik.akcja) == (podpis, naprawy.AKCJA_NAPRAW)
    # Kto nie pokaże przycisku, ma w tej samej odpowiedzi pełną drogę słowami.
    assert "Napraw" not in k.dopisz(wiersz().id, "i?") and "Fix" not in k.dopisz(wiersz().id, "i?")


def test_proba_na_slowo_osoby_nie_konczy_sie_cisza(kolejka, konto):  # noqa: F811
    """Program AI mówi, że jest zalogowany, więc próbujemy, ale dostawca dalej odrzuca konto."""
    praca = Praca(konto)
    k, kanal, r = start(kolejka, praca)
    r.przyjmij(na_kanale("22.1", "raport"))
    czekaj_az(lambda: kanal.teksty("22.1"))
    konto.zalogowane = True
    for i in (1, 2):
        r.przyjmij(na_kanale_w_watku("22.1", f"22.{i + 1}", "U_ANIA", "już"))
        czekaj_az(lambda i=i: len(kanal.teksty("22.1")) == 1 + 2 * i)
        assert kanal.teksty("22.1")[-2] == kol.DOPISANE_RUSZAM
        assert "wygasło" in kanal.teksty("22.1")[-1] and CMD in kanal.teksty("22.1")[-1]
    assert len(konto.dm) == 1 and len(praca.zlecenia) == 3
    time.sleep(0.4)
    assert len(praca.zlecenia) == 3


def test_po_angielsku_tez_mowi_co_kliknac(kolejka, konto, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ustawienia(), "polecenie_ai", "")
    k, kanal, r = start(kolejka, Praca(konto))
    r.przyjmij(dm("23.1", "U_ANIA", "please prepare the sales report for this week"))
    czekaj_az(lambda: kanal.teksty("23.1"))
    r.przyjmij(w_watku("23.1", "23.2", "U_ANIA", "how do I do that?"))
    czekaj_az(lambda: len(kanal.teksty("23.1")) == 2)
    assert kanal.teksty("23.1")[1] == (
        "I still can’t work on this. The connection to the Claude account has expired. In the OpenKamil app, under "
        "Settings → AI accounts, click “Reconnect”, and I’ll come back to this on my own (“stop” cancels). I’ll "
        "include your message too."
    )


def test_po_tygodniu_czeka_juz_na_dokoncz(kolejka, konto, monkeypatch):  # noqa: F811
    monkeypatch.setitem(przerwanie._ODSTEPY_MIN, LOGOWANIE, (1 / 60,))
    k, kanal, r = start(kolejka, Praca(konto))
    r.przyjmij(dm("8.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("8.1"))
    time.sleep(2.5)  # kolejne próby w ciemno idą po cichu, nawet gdy jest ich dużo
    assert len(kanal.teksty("8.1")) == 1 and json.loads(wiersz().dane)["czekania"] == 0
    monkeypatch.setattr(kol, "MAX_NA_KONTO_S", 0)
    czekaj_az(lambda: list(stany().values()) == [kol.PRZERWANE] and len(kanal.teksty("8.1")) == 2)
    assert CMD in kanal.teksty("8.1")[1] and "kliknij tutaj „Dokończ”" in kanal.teksty("8.1")[1]
    konto.gotowe = True
    k.dokoncz_zlecenie(wiersz().id, "slack:T1:U_ANIA")
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    with sesja() as s:
        assert s.query(ZlecenieWKolejce).one().zakonczono is not None


def test_konto_wyglada_na_polaczone_a_odmawia_bez_pracy_w_kolko(kolejka, konto):  # noqa: F811
    proby = []

    def praca(z: Zlecenie) -> str:
        proby.append(z)
        z.sterowanie.odloz(None, Przerwanie(LOGOWANIE, "Claude"))
        return ""

    konto.gotowe = True
    k, kanal, r = start(kolejka, praca)
    r.przyjmij(dm("9.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: len(proby) == 2)  # raz od razu po „połączone”
    od = json.loads(wiersz().dane)
    time.sleep(1.0)
    assert len(proby) == 2 and len(kanal.teksty("9.1")) == 1
    d = json.loads(wiersz().dane)
    assert (od.get("na_konto") or od["po_koncie"])["od"] == d["na_konto"]["od"]  # tydzień liczy się od początku


def test_dopisek_w_tej_samej_chwili_nie_ginie(kolejka, konto):  # noqa: F811
    k, kanal, r = start(kolejka, Praca(konto))
    r.przyjmij(dm("10.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("10.1"))
    id_ = wiersz().id

    def zmien(d: dict) -> None:
        with sesja() as s:  # osoba dopisała między odczytem a zapisem
            w = s.get(ZlecenieWKolejce, id_)
            w.dane = json.dumps({**json.loads(w.dane), "tekst": "zrób raport\n\ntylko dla Anny"}, ensure_ascii=False)
        d.pop("na_konto")

    assert k._zmien_czekajace(id_, zmien) is False
    assert "tylko dla Anny" in json.loads(wiersz().dane)["tekst"]


@pytest.mark.parametrize("kanal", ["slack", "teams", "telegram", "discord"])
def test_sprawdza_to_konto_ktore_wezmie_zlecenie(monkeypatch, tmp_path, kanal):
    from openkamil.ai import logowanie
    from openkamil.ai.komunikatory import UstawieniaKanalu, WyborPracy, zapisz

    monkeypatch.setattr(ustawienia(), "katalog_danych", tmp_path)
    zapisz(tmp_path, kanal, UstawieniaKanalu(wybor=WyborPracy(dostawca="chatgpt", konto="firma")))
    pytane = []

    class Usluga:
        def konto_do_pracy(self, dostawca=None, konto=None):
            pytane.append((dostawca, konto))
            return None if dostawca == "chatgpt" else ("claude", None, None)

    monkeypatch.setattr(logowanie, "domyslna_usluga", Usluga)
    assert konto_czeka.gotowe(kanal) is False and pytane == [("chatgpt", "firma")]


def test_praca_obok_zlecenia_idzie_na_konto_wybrane_dla_komunikatora(monkeypatch, tmp_path):
    """Dwa konta podłączone, w Slacku wybrany ChatGPT: treść rozmowy nie idzie do Claude ani przy ocenie poprawki, ani
    przy przenoszeniu wiedzy do pamięci przed skasowaniem starego wątku."""
    from openkamil import pamiec_wyciaganie, wykonawca
    from openkamil.__main__ import migruj
    from openkamil.ai import logowanie
    from openkamil.ai.komunikatory import UstawieniaKanalu, WyborPracy, zapisz
    from openkamil.rozmowa.model import Miejsce
    from tests.test_pamiec_wyciaganie import WATEK, _watek

    monkeypatch.setattr(ustawienia(), "katalog_danych", tmp_path)
    migruj()  # baza leży w katalogu danych, więc dopiero po jego podmianie
    zapisz(tmp_path, "slack", UstawieniaKanalu(wybor=WyborPracy(dostawca="chatgpt", konto="firma")))
    poszlo = []

    class Usluga:
        def konto_do_pracy(self, dostawca=None, konto=None):
            return (dostawca or "claude", None, konto)

    def krotko(_ad, acct, dostawca, _u, konto_ai, *_, **__):
        poszlo.append((dostawca, acct, konto_ai))
        return "0"

    monkeypatch.setattr(logowanie, "domyslna_usluga", Usluga)
    monkeypatch.setattr(wykonawca, "domyslna_usluga", Usluga)
    monkeypatch.setattr(wykonawca, "_krotko", krotko)
    assert ZAPYTAJ("system", "sorki, o 19", "slack") == "0"
    m = Miejsce("slack", "T1", "C1", "100.0")
    _watek(m, WATEK)
    pamiec_wyciaganie.przenies_przed_wygasnieciem(m)
    assert poszlo == [("chatgpt", "firma", "firma")] * 2
    ZAPYTAJ("system", "sorki, o 19", "teams")  # tu człowiek nic nie wybierał: pierwsze połączone konto
    assert poszlo[2] == ("claude", None, None)


@pytest.mark.parametrize("kanal", ["telegram", "discord"])
def test_prywatna_wiadomosc_w_telegramie_i_discordzie(monkeypatch, kanal):
    from types import SimpleNamespace

    from openkamil.kanaly import discord_lokalny, telegram_lokalny

    wyslane = []
    k = SimpleNamespace(
        zespol="Z1", rozmowa_prywatna=lambda o: f"dm-{o}", napisz=lambda r, t, p=None: wyslane.append((r, t)) or "1"
    )
    modul = telegram_lokalny if kanal == "telegram" else discord_lokalny
    monkeypatch.setattr(modul, "menedzer", lambda: SimpleNamespace(kanal=lambda: k))
    assert konto_czeka.napisz_wlascicielowi(kanal, "Z1", "7", "Połącz konto") is True
    assert konto_czeka.napisz_wlascicielowi(kanal, "Z2", "7", "Połącz konto") is False
    assert wyslane == [("dm-7", "Połącz konto")]
