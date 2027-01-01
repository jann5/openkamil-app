"""„czekaj” wstrzymuje pracę, „dalej” do niej wraca: to samo zlecenie, ta sama wiadomość o pracy, bez gotowych zdań o
wznowieniu. Pytanie zadane w przerwie dostaje odpowiedź i nie odbiera powrotu."""

import json
import threading
import time
from datetime import timedelta

import pytest

from openkamil import kolejka as kol
from openkamil import po_tle, wykonawca
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.jezyk_okna import po_angielsku
from openkamil.kanaly import karty_tekstowe, slack, teams
from openkamil.rozmowa import Rozmowa, slowa_stop
from openkamil.rozmowa.model import Zlecenie
from openkamil.rozmowa.postep import Stan, Widok
from tests.test_kolejka_trwala import KanalZPostepem, czekaj_az, dm, kolejka, stany  # noqa: F401
from tests.test_zlecenia_sterowanie import w_watku


@pytest.mark.parametrize(
    "tekst",
    [
        "czekaj",
        "Czekaj!",
        "poczekaj chwilę",
        "Kamil, zaczekaj",
        "pauza",
        "wstrzymaj się na moment",
        "stop na chwilę",
        "ok, chwila",
        "wait",
        "Hold on a sec",
        "pause it please",
    ],
)
def test_pauza(tekst):
    assert slowa_stop.pauza(tekst)
    assert not slowa_stop.cala_wiadomosc(tekst)  # to nie „stop”


@pytest.mark.parametrize(
    "tekst",
    [
        "czekaj, zmień jeszcze kolor",
        "poczekaj na odpowiedź od Oli i dopiero wyślij",
        "pauza na lunch od 12 do 13, wpisz do kalendarza",
        "wait for Anna before sending",
        "stop",
        "",
    ],
)
def test_to_nie_pauza(tekst):
    assert not slowa_stop.pauza(tekst)


@pytest.mark.parametrize(
    ("tekst", "zmiana"),
    [
        ("dalej", ""),
        ("Dalej!", ""),
        ("ok, rób dalej", ""),
        ("kontynuuj proszę", ""),
        ("wznów", ""),
        ("dokończ", ""),
        ("go on", ""),
        ("continue, please", ""),
        ("dalej, tylko w euro", "tylko w euro"),
        ("dalej ale bez logo", "ale bez logo"),
        ("rób dalej. Kolor zmień na zielony", "Kolor zmień na zielony"),
    ],
)
def test_dalej(tekst, zmiana):
    assert slowa_stop.dalej(tekst) == zmiana


@pytest.mark.parametrize(
    "tekst", ["wznów subskrypcję", "dalsze kroki?", "co dalej?", "dokończ raport za maj", "czekaj", "tak", ""]
)
def test_to_nie_dalej(tekst):
    assert slowa_stop.dalej(tekst) is None


class Praca:
    """Wykonawca na niby: długie zlecenie pracuje, aż ktoś je zatrzyma albo test puści; krótkie odpowiada od razu."""

    def __init__(self):
        self.proby: list[Zlecenie] = []
        self.pusc = threading.Event()
        self.staje_wolno = threading.Event()
        self.staje_wolno.set()

    def __call__(self, z: Zlecenie) -> str:
        self.proby.append(z)
        if "raport" not in z.tekst:
            return "Odpowiedź obok."
        z.zaczynam()
        z.postep("Mam dane ze stycznia.")
        koniec = time.monotonic() + 10
        while time.monotonic() < koniec and not self.pusc.is_set():
            if z.sterowanie.czy_zatrzymane:
                self.staje_wolno.wait(5)
                return wykonawca.po_zatrzymaniu(z.sterowanie)
            time.sleep(0.02)
        return "Raport gotowy."


def _ustaw(kolejka, naraz=2):  # noqa: F811
    k = kolejka(naraz=naraz)
    kanal, praca = KanalZPostepem(), Praca()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("2.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.postepy)
    return k, r, kanal, praca


def _pisze(r, ts, tekst, watek="2.1"):
    r.przyjmij(w_watku(watek, ts, "U_ANIA", tekst))


class KanalZGuzikami(KanalZPostepem):
    def __init__(self):
        super().__init__()
        self.guziki: dict[str, str] = {}  # wiadomość, pod którą teraz stoi przycisk → wątek
        self.postawione = 0

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        nr = super().odpisz(miejsce, tekst, wzmianka, przycisk)
        if przycisk is not None:
            self.guziki[nr] = miejsce.watek
            self.postawione += 1
        return nr

    def zdejmij_przycisk(self, miejsce, nr, tekst, wzmianka):  # noqa: ARG002
        self.guziki.pop(nr, None)


ZATRZYMANIA = ("slowo", "przycisk", "przed_startem_slowem", "przed_startem_przyciskiem", "dalej_od_razu", "czekaj")


@pytest.mark.parametrize("powrot", ["dalej", "przycisk"])
@pytest.mark.parametrize("jak", ZATRZYMANIA)
def test_wznow_znika_kazda_droga_zatrzymania_i_powrotu(kolejka, jak, powrot):  # noqa: F811
    przed = jak.startswith("przed_startem")
    k = kolejka(naraz=1 if przed else 2)
    kanal, praca = KanalZGuzikami(), Praca()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("2.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.postepy)
    id_, watek = 1, "2.1"
    if przed:
        r.przyjmij(dm("3.1", "U_ANIA", "drugi raport"))
        czekaj_az(lambda: stany().get(2) == "czeka")
        id_, watek = 2, "3.1"
    if jak == "dalej_od_razu":
        praca.staje_wolno.clear()
    if jak.endswith(("przycisk", "przyciskiem")):
        k.zatrzymaj_zlecenie(id_, "slack:T1:U_ANIA")
    else:
        _pisze(r, "4.1", "czekaj" if jak == "czekaj" else "stop", watek=watek)
    if jak == "dalej_od_razu":
        czekaj_az(lambda: praca.proby[0].sterowanie.czy_zatrzymane)
        _pisze(r, "4.2", "dalej", watek=watek)
        praca.pusc.set()
        praca.staje_wolno.set()
    else:
        czekaj_az(lambda: stany()[id_] == "zatrzymane" and kanal.teksty(watek))
        # Po „czekaj” przycisku nie ma wcale; po każdym innym zatrzymaniu stoi jeden.
        czekaj_az(lambda: list(kanal.guziki.values()) == ([] if jak == "czekaj" else [watek]))
        praca.pusc.set()
        if powrot == "przycisk":
            k.dokoncz_zlecenie(id_, "slack:T1:U_ANIA")
        else:
            _pisze(r, "4.2", "dalej", watek=watek)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    czekaj_az(lambda: not kanal.guziki)


def test_wstrzymana_praca_nie_wygasa_po_dobie(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    _pisze(r, "2.2", "czekaj")
    czekaj_az(lambda: stany()[1] == "zatrzymane")
    with sesja() as s:
        s.get(ZlecenieWKolejce, 1).zakonczono -= timedelta(days=3)
    praca.pusc.set()
    _pisze(r, "2.3", "dalej")
    czekaj_az(lambda: stany()[1] == "gotowe")
    assert list(stany()) == [1]


def test_zatrzymana_stopem_wygasa_po_dobie_a_zgaszone_programy_nie_zaslaniaja(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    _pisze(r, "2.2", "czekaj")
    czekaj_az(lambda: stany()[1] == "zatrzymane" and kanal.teksty("2.1"))
    gdzie = praca.proby[0].miejsce
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, 1)
        for _ in range(12):  # programy zgaszone razem z pracą: nowsze wiersze w tym samym wątku
            s.add(
                ZlecenieWKolejce(
                    stan="zatrzymane",
                    zrodlo="rozmowa",
                    kanal=w.kanal,
                    zespol=w.zespol,
                    rozmowa=w.rozmowa,
                    watek=w.watek,
                    wiadomosc=w.wiadomosc,
                    zlecajacy=w.zlecajacy,
                    dane=json.dumps({kol.ZGASZONY: True}),
                    proby=0,
                )
            )
    assert k.do_wznowienia(gdzie, "U_ANIA") == (1, "2.1")
    k.zmien_dane(1, lambda d: d.pop(kol.KLUCZ_WSTRZYMANE))
    with sesja() as s:
        s.get(ZlecenieWKolejce, 1).zakonczono -= timedelta(days=3)
    assert k.do_wznowienia(gdzie, "U_ANIA") is None


@pytest.mark.parametrize("slowo", ["czekaj", "stop"])
def test_dalej_wraca_do_tej_samej_pracy(kolejka, slowo, monkeypatch):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    przyciski, odpisz = [], kanal.odpisz

    def z_przyciskiem(miejsce, tekst, wzmianka, przycisk=None):
        przyciski.append(przycisk)
        return odpisz(miejsce, tekst, wzmianka, przycisk)

    monkeypatch.setattr(kanal, "odpisz", z_przyciskiem)
    _pisze(r, "2.2", slowo)
    czekaj_az(lambda: stany()[1] == "zatrzymane" and kanal.teksty("2.1"))
    pauza = slowo == "czekaj"
    assert kanal.teksty("2.1")[-1] == (
        wykonawca.WSTRZYMANE if pauza else "Zatrzymałem to zlecenie na Twoją prośbę. Nic więcej w nim nie robię."
    )
    czekaj_az(lambda: kanal.postepy[-1][1].stan is (Stan.WSTRZYMANE if pauza else Stan.PRZERWANE))
    # Po „czekaj” nie ma „Wznów”, które zostałoby w wątku po napisanym „dalej”. Po „stop” jest jak było.
    assert [p is not None for p in przyciski][-1] is not pauza
    wiadomosci = len(kanal.wyslane)
    praca.pusc.set()
    _pisze(r, "2.3", "dalej")
    czekaj_az(lambda: stany()[1] == "gotowe")
    assert list(stany()) == [1]  # to samo zlecenie, nie drugie
    assert kol.NOTA_WZNOW in praca.proby[-1].nota
    assert [t for _, t in kanal.wyslane[wiadomosci:]] == ["Raport gotowy."]  # bez „Wracam do zlecenia”
    assert kanal.znak("2.3")[:1] == [True]
    if pauza:
        assert len({nr for nr, _ in kanal.postepy}) == 1  # ta sama wiadomość o pracy


def test_pytanie_w_przerwie_nie_odbiera_powrotu(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    _pisze(r, "2.2", "poczekaj chwilę")
    czekaj_az(lambda: stany()[1] == "zatrzymane")
    _pisze(r, "2.3", "ile to potrwa?")
    czekaj_az(lambda: stany().get(2) == "gotowe")
    praca.pusc.set()
    _pisze(r, "2.4", "dalej, tylko w euro")
    czekaj_az(lambda: stany()[1] == "gotowe")
    assert len(stany()) == 2 and "tylko w euro" in praca.proby[-1].tekst


def test_po_stopie_i_innym_zleceniu_dalej_jest_zwykla_wiadomoscia(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    _pisze(r, "2.2", "stop")
    czekaj_az(lambda: stany()[1] == "zatrzymane")
    _pisze(r, "2.3", "która godzina?")
    czekaj_az(lambda: stany().get(2) == "gotowe")
    _pisze(r, "2.4", "dalej")
    czekaj_az(lambda: stany().get(3) == "gotowe")
    assert stany()[1] == "zatrzymane"


def test_dalej_zanim_praca_stanela(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    praca.staje_wolno.clear()
    _pisze(r, "2.2", "czekaj")
    czekaj_az(lambda: praca.proby[0].sterowanie.czy_zatrzymane)
    _pisze(r, "2.3", "dalej, tylko w euro")
    praca.pusc.set()
    praca.staje_wolno.set()
    czekaj_az(lambda: stany()[1] == "gotowe")
    assert list(stany()) == [1] and "tylko w euro" in praca.proby[-1].tekst


@pytest.mark.parametrize(
    ("najpierw", "potem"),
    [("stop", "stop"), ("czekaj", "czekaj"), ("czekaj", "stop"), ("stop", "czekaj"), ("stop", "przycisk")],
)
def test_zatrzymanie_po_dalej_wygrywa_gdy_praca_jeszcze_staje(kolejka, najpierw, potem):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    praca.staje_wolno.clear()
    _pisze(r, "2.2", najpierw)
    czekaj_az(lambda: praca.proby[0].sterowanie.czy_zatrzymane)
    _pisze(r, "2.3", "dalej, tylko w euro")
    _pisze(r, "2.4", "dalej")
    if potem == "przycisk":
        k.zatrzymaj_zlecenie(1, "slack:T1:U_ANIA")
    else:
        _pisze(r, "2.5", potem)
    praca.pusc.set()
    praca.staje_wolno.set()
    czekaj_az(lambda: k.sterowanie(1) is None)
    assert stany() == {1: "zatrzymane"} and len(praca.proby) == 1
    with sesja() as s:
        wstrzymana = json.loads(s.get(ZlecenieWKolejce, 1).dane).get(kol.KLUCZ_WSTRZYMANE)
    assert bool(wstrzymana) is (potem == "czekaj")  # liczy się ostatnie słowo
    _pisze(r, "2.6", "dalej")
    czekaj_az(lambda: stany()[1] == "gotowe")
    assert "tylko w euro" in praca.proby[-1].tekst  # zmiana z odwołanego „dalej” nie ginie


def test_dwa_dalej_w_czasie_stawania_nie_gubia_zmiany(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    praca.staje_wolno.clear()
    _pisze(r, "2.2", "czekaj")
    czekaj_az(lambda: praca.proby[0].sterowanie.czy_zatrzymane)
    _pisze(r, "2.3", "dalej, tylko w euro")
    _pisze(r, "2.4", "dalej")
    praca.pusc.set()
    praca.staje_wolno.set()
    czekaj_az(lambda: stany()[1] == "gotowe")
    assert "tylko w euro" in praca.proby[-1].tekst


def test_poprawka_z_czekaj_to_dopisek_a_nie_pauza(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    _pisze(r, "2.2", "czekaj, zmień jeszcze kolor")
    assert not praca.proby[0].sterowanie.czy_zatrzymane
    praca.pusc.set()
    czekaj_az(lambda: stany()[1] == "gotowe")


def test_pauza_przed_startem(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka, naraz=1)
    r.przyjmij(dm("3.1", "U_ANIA", "drugi raport"))
    czekaj_az(lambda: stany().get(2) == "czeka")
    _pisze(r, "3.2", "czekaj", watek="3.1")
    assert stany()[2] == "zatrzymane"
    assert kanal.teksty("3.1")[-1] == kol.WSTRZYMANE_PRZED
    praca.pusc.set()
    czekaj_az(lambda: stany()[1] == "gotowe")
    _pisze(r, "3.3", "dalej", watek="3.1")
    czekaj_az(lambda: stany()[2] == "gotowe")


def test_dalej_bez_wstrzymanej_pracy(kolejka):  # noqa: F811
    k = kolejka()
    praca = Praca()
    r = Rozmowa(KanalZPostepem(), praca)
    k.zarejestruj(r)
    r.przyjmij(dm("4.1", "U_ANIA", "dalej"))
    czekaj_az(lambda: stany().get(1) == "gotowe")
    assert praca.proby[0].tekst == "dalej"


@pytest.mark.parametrize(
    "tekst",
    [
        wykonawca.WSTRZYMANE,
        wykonawca.WSTRZYMANE_PLIKI,
        wykonawca.WSTRZYMANE_SZKICE,
        kol.WSTRZYMANE_PRZED,
        kol.WSTRZYMUJE,
    ],
)
def test_po_angielsku(tekst):
    assert po_angielsku(tekst) != tekst


@pytest.mark.parametrize("stan", list(Stan))
def test_kazdy_komunikator_rysuje_kazdy_stan(stan):
    """Slack, Teams i karty tekstowe (Telegram, Discord, WhatsApp): przerwanego kroku nie oznaczają jako zrobiony."""
    w = Widok(stan, 2, ("Zebrałem dane.", "Robię wykres."))
    wyniki = {
        "slack": str(slack.bloki_postepu(w)),
        "teams": teams.tekst_postepu(w),
        "karty": str(karty_tekstowe.karta_postepu(w)),
    }
    for kanal, tekst in wyniki.items():
        assert "Zebrałem dane." in tekst, kanal
        if stan in (Stan.PRACUJE, Stan.PRZERWANE, Stan.WSTRZYMANE):
            assert "▸" in tekst, kanal
            assert "✓  Robię wykres." not in tekst and "✓ Robię wykres." not in tekst, kanal


def test_dlugi_pasek_w_slacku_gubi_cale_najstarsze_zdania():
    w = Widok(Stan.PRACUJE, 40, tuple(f"Krok {i}: " + "x" * 100 for i in range(60)))
    sekcja = slack.bloki_postepu(w)[0]["text"]["text"]
    assert len(sekcja) <= 3000 and sekcja.startswith("✓  Krok ") and "Krok 58" in sekcja


def test_czekaj_mowi_o_zgaszonym_programie_a_dalej_kaze_go_puscic_od_nowa(kolejka):  # noqa: F811
    k, r, kanal, praca = _ustaw(kolejka)
    with sesja() as s:
        rodzic = s.get(ZlecenieWKolejce, 1)
        s.add(
            ZlecenieWKolejce(
                stan=po_tle.W_TLE,
                zrodlo="rozmowa",
                kanal=rodzic.kanal,
                zespol=rodzic.zespol,
                rozmowa=rodzic.rozmowa,
                watek=rodzic.watek,
                wiadomosc=rodzic.wiadomosc,
                zlecajacy=rodzic.zlecajacy,
                dane=json.dumps({"rodzic": 1, "opis": "liczenie sum"}),
                proby=0,
            )
        )
    _pisze(r, "2.2", "czekaj")
    czekaj_az(lambda: stany()[1] == "zatrzymane" and kanal.teksty("2.1"))
    assert kanal.teksty("2.1")[-1] == wykonawca.wstrzymane_z_programami(["liczenie sum"])
    assert "nic nie przepada" not in kanal.teksty("2.1")[-1]
    praca.pusc.set()
    _pisze(r, "2.3", "dalej")
    czekaj_az(lambda: stany()[1] == "gotowe")
    assert kol.NOTA_PO_PAUZIE.format(opisy="„liczenie sum”") in praca.proby[-1].nota
