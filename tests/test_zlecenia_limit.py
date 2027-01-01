"""Wyczerpany limit konta AI: zlecenie z kolejki czeka i rusza samo po odnowieniu (openkamil.kolejka)."""

import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import dostep_na_starcie, przerwanie
from openkamil import kolejka as kol
from openkamil import wykonawca as wyk
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie, Zlecenie
from openkamil.sterowanie import Sterowanie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany


@pytest.fixture
def kolejka(monkeypatch):
    migruj()
    monkeypatch.setattr(kol, "ZAPAS_LIMIT_S", 0)
    utworzone: list[kol.KolejkaZlecen] = []

    def nowa(naraz: int = 2) -> kol.KolejkaZlecen:
        k = kol.KolejkaZlecen(naraz=naraz)
        kol._ustaw(k)
        utworzone.append(k)
        k.start()
        return k

    yield nowa
    for k in utworzone:
        k.zatrzymaj()
    kol._ustaw(None)


def w_watku(watek: str, ts: str, autor: str, tekst: str) -> Zdarzenie:
    return Zdarzenie("slack", "T1", "D1", watek, Rodzaj.WIADOMOSC, ts, autor=autor, tekst=tekst, prywatna=True)


def wiersz() -> ZlecenieWKolejce:
    with sesja() as s:
        w = s.query(ZlecenieWKolejce).one()
        s.expunge(w)
        return w


class Limit:
    """Wykonawca na niby: pierwsze `ile` prób trafia na wyczerpany limit (z godziną odnowienia albo bez)."""

    def __init__(self, ile: int = 1, za_s: float | None = 1.0):
        self.ile, self.za_s = ile, za_s
        self.proby: list[str] = []

    def __call__(self, z: Zlecenie) -> str:
        self.proby.append(z.tekst)
        if len(self.proby) <= self.ile:
            z.sterowanie.odloz(time.time() + self.za_s if self.za_s is not None else None)
            return ""
        return "Raport gotowy."


def test_czeka_na_odnowienie_limitu_i_rusza_sam(kolejka):
    k = kolejka()
    kanal = Kanal()
    wyk_ = Limit(ile=1, za_s=1.5)
    r = Rozmowa(kanal, wyk_)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: kanal.teksty("1.1") and "Skończył się limit planu" in kanal.teksty("1.1")[0])
    w = wiersz()
    assert w.stan == kol.CZEKA and w.nie_przed is not None and w.proby == 0
    assert "Wrócę do tego sam " in kanal.teksty("1.1")[0] and "„stop”" in kanal.teksty("1.1")[0]
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=8)
    assert len(wyk_.proby) == 2
    assert kanal.teksty("1.1")[1:] == ["Raport gotowy."]  # o limicie mówi raz, potem sam wynik


def test_bez_godziny_odnowienia_probuje_co_chwile_i_mowi_raz(kolejka, monkeypatch):
    monkeypatch.setitem(przerwanie._ODSTEPY_MIN, przerwanie.LIMIT, (1 / 60,))
    k = kolejka()
    kanal = Kanal()
    wyk_ = Limit(ile=2, za_s=None)
    r = Rozmowa(kanal, wyk_)
    k.zarejestruj(r)
    r.przyjmij(dm("2.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=10)
    assert len(wyk_.proby) == 3
    pierwsza, *reszta = kanal.teksty("2.1")
    assert "Będę próbować sam" in pierwsza
    assert reszta == ["Raport gotowy."]  # kolejne próby w ciemno idą po cichu


def test_limit_na_kilka_dni_tez_czeka_i_podpowiada_szybsza_droge(kolejka):
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, Limit(ile=5, za_s=3 * 86400))
    k.zarejestruj(r)
    r.przyjmij(dm("3.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: list(stany().values()) == [kol.CZEKA] and kanal.teksty("3.1"))
    (tekst,) = kanal.teksty("3.1")
    assert "Wrócę do tego sam" in tekst and "kontem zapasowym" in tekst


def test_bledna_godzina_odnowienia_nie_zawiesza_zlecenia_na_miesiac(kolejka):
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, Limit(ile=5, za_s=30 * 86400))  # dalej niż najdłuższe okno limitu
    k.zarejestruj(r)
    r.przyjmij(dm("3.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: list(stany().values()) == [kol.CZEKA] and kanal.teksty("3.1"))
    assert "Będę próbować sam" in kanal.teksty("3.1")[0]
    assert wiersz().nie_przed.replace(tzinfo=UTC) < datetime.now(UTC) + timedelta(minutes=20)


def test_stop_anuluje_zlecenie_czekajace_na_limit(kolejka):
    k = kolejka()
    kanal = Kanal()
    wyk_ = Limit(ile=1, za_s=3600)
    r = Rozmowa(kanal, wyk_)
    k.zarejestruj(r)
    r.przyjmij(dm("4.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: list(stany().values()) == [kol.CZEKA] and kanal.teksty("4.1"))
    r.przyjmij(w_watku("4.1", "4.2", "U_ANIA", "stop"))
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE])
    assert kanal.teksty("4.1")[-1] == kol.ZATRZYMANE_PRZED
    assert len(wyk_.proby) == 1


def test_dopisek_do_czekajacego_na_limit_trafia_do_tresci(kolejka):
    k = kolejka()
    kanal = Kanal()
    wyk_ = Limit(ile=1, za_s=2.0)
    r = Rozmowa(kanal, wyk_)
    k.zarejestruj(r)
    r.przyjmij(dm("5.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: list(stany().values()) == [kol.CZEKA] and kanal.teksty("5.1"))
    r.przyjmij(w_watku("5.1", "5.2", "U_ANIA", "i dodaj wykres"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=8)
    assert "i dodaj wykres" in wyk_.proby[-1]
    assert len(stany()) == 1
    # Godzina jest znana, więc odpowiedź ją podaje, zamiast samego „gdy zacznę”.
    assert kanal.teksty("5.1")[1].startswith("Wrócę do tego sam ")


def test_dopisek_w_chwili_odkladania_nie_uruchamia_pracy_dwa_razy(kolejka):
    """Kamil jeszcze pisze, że stanął, a osoba już odpisała „spróbuj teraz”: następna próba czeka, aż tamta skończy."""
    k = kolejka()
    pisze, puszczaj = threading.Event(), threading.Event()

    class Wolny(Kanal):
        def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
            if not pisze.is_set():
                pisze.set()
                puszczaj.wait(8)
            return super().odpisz(miejsce, tekst, wzmianka, przycisk)

    kanal, wyk_ = Wolny(), Limit(ile=1, za_s=None)
    r = Rozmowa(kanal, wyk_)
    k.zarejestruj(r)
    r.przyjmij(dm("6.1", "U_ANIA", "zrób raport"))
    assert pisze.wait(5)
    id_ = wiersz().id
    assert k.dopisz(id_, "spróbuj teraz") == ""  # przyjęte; że ruszyło, pokaże sama praca
    k.obudz()
    time.sleep(kol.TIK + 0.3)
    assert len(wyk_.proby) == 1 and stany() == {id_: kol.CZEKA}
    puszczaj.set()
    czekaj_az(lambda: stany() == {id_: "gotowe"})
    assert len(wyk_.proby) == 2 and "spróbuj teraz" in wyk_.proby[1]
    assert kanal.teksty("6.1")[-1] == "Raport gotowy."


def test_czekajace_nie_zajmuje_miejsca_innym(kolejka):
    k = kolejka(naraz=1)
    kanal = Kanal()

    def wykonawca(z: Zlecenie) -> str:
        if "Ani" in z.tekst:
            z.sterowanie.odloz(time.time() + 3600)
            return ""
        return "Zrobione dla Bartka."

    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("6.1", "U_ANIA", "raport Ani"))
    czekaj_az(lambda: list(stany().values()) == [kol.CZEKA] and kanal.teksty("6.1"))
    r.przyjmij(dm("6.2", "U_BARTEK", "raport Bartka"))
    czekaj_az(lambda: sorted(stany().values()) == [kol.CZEKA, "gotowe"])
    assert kanal.teksty("6.2")[-1] == "Zrobione dla Bartka."


def test_lista_pokazuje_do_kiedy_czeka(kolejka):
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, Limit(ile=1, za_s=3600))
    k.zarejestruj(r)
    r.przyjmij(dm("7.1", "U_ANIA", "zrób raport"))
    czekaj_az(lambda: list(stany().values()) == [kol.CZEKA] and kanal.teksty("7.1"))
    (z,) = k.lista()
    assert z["nie_przed"] is not None
    assert datetime.fromisoformat(z["nie_przed"]) > datetime.now(UTC)
    assert json.loads(wiersz().dane)["czekania"] == 1


@pytest.mark.parametrize("przypadek", ["limit", "limit_po_czasie", "dostep"])
def test_po_czekaniu_na_inna_prace_obowiazuje_godzina_odlozenia(kolejka, monkeypatch, przypadek):
    """Zlecenie czekało na inną pracę, ruszyło i zostało odłożone (limit konta AI, komunikator nie odpowiada): koniec
    tamtej pracy nie może go wtedy uruchamiać w kółko."""
    if przypadek == "limit_po_czasie":
        monkeypatch.setattr(kol, "PO_PRACACH_MAX_S", 0.5)  # rusza, choć tamta praca jeszcze trwa
    puscic, proby = threading.Event(), []

    def wykonawca(z: Zlecenie) -> str:
        proby.append(z.tekst)
        if z.tekst == "zrób cennik":
            assert puscic.wait(10)
        elif proby.count(z.tekst) == 1 and przypadek != "dostep":
            z.sterowanie.odloz(time.time() + 3600)
            return ""
        return "Gotowe."

    def przenies(id_, rozmowa, zl, rutyna_id):
        if zl.tekst == "?" and przypadek == "dostep" and "dostęp" not in proby:
            proby.append("dostęp")
            raise dostep_na_starcie.Odloz(3600)
        return False

    monkeypatch.setattr(dostep_na_starcie, "przenies", przenies)
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("5.1", "U_ANIA", "zrób cennik"))
    czekaj_az(lambda: proby == ["zrób cennik"])
    (pierwsze,) = stany()
    drugie = k.dodaj(r, Zlecenie(Miejsce("slack", "T1", "D1", "5.2"), "U_ANIA", "?", [], True), "5.2", po=[pierwsze])
    if przypadek != "limit_po_czasie":
        assert [z["nie_przed"] for z in k.lista() if z["id"] == drugie] == [None]  # czekanie na pracę nie ma godziny
        puscic.set()
    odlozone = ["zrób cennik", "dostęp" if przypadek == "dostep" else "?"]
    czekaj_az(lambda: proby == odlozone and stany()[drugie] == kol.CZEKA)
    puscic.set()
    czekaj_az(lambda: stany()[pierwsze] == kol.GOTOWE)
    time.sleep(2 * kol.TIK + 0.2)
    assert proby == odlozone and stany()[drugie] == kol.CZEKA
    (z,) = [z for z in k.lista() if z["id"] == drugie]
    assert datetime.fromisoformat(z["nie_przed"]) > datetime.now(UTC) + timedelta(minutes=55)


def test_kiedy_po_polsku():
    teraz = datetime(2026, 12, 16, 10, 0).astimezone()
    assert przerwanie.godzina(teraz.replace(hour=14, minute=5), teraz) == "około 14:05"
    assert przerwanie.godzina(datetime(2026, 12, 17, 9, 0).astimezone(), teraz) == "jutro około 9:00"
    assert przerwanie.godzina(datetime(2026, 12, 19, 9, 30).astimezone(), teraz) == "19.12 około 9:30"


# --- wykonawca: limit przed pracą -------------------------------------------------------------------------------------


def zlecenie(sterowanie=None) -> Zlecenie:
    return Zlecenie(
        miejsce=Miejsce("slack", "T1", "D1", "1.1"),
        zlecajacy="U1",
        tekst="raport",
        historia=[],
        prywatna=True,
        sterowanie=sterowanie,
    )


def limit(kiedy: float | None = None) -> przerwanie.Przerwanie:
    return przerwanie.Przerwanie(przerwanie.LIMIT, "Claude", kiedy)


def test_wykonawca_odklada_zlecenie_z_kolejki(monkeypatch):
    monkeypatch.setattr(
        wyk,
        "wykonaj_tekst",
        lambda *a, **k: wyk.Wynik("limit", "claude", ok=False, przerwanie=limit(123.0)),
    )
    st = Sterowanie(1)
    assert wyk.wykonawca()(zlecenie(st)) == ""
    assert st.odlozone and st.odloz_do == 123.0


def test_wykonawca_bez_kolejki_mowi_o_limicie(monkeypatch):
    monkeypatch.setattr(
        wyk,
        "wykonaj_tekst",
        lambda *a, **k: wyk.Wynik("Twój plan osiągnął limit.", "claude", ok=False, przerwanie=limit()),
    )
    assert wyk.wykonawca()(zlecenie()) == "Twój plan osiągnął limit."


class Konto:
    root = None


def test_odnowa_limitu_z_okien_konta(monkeypatch):
    za_godzine = time.time() + 3600
    za_tydzien = time.time() + 7 * 86400
    okna = [
        {"nazwa": "5h", "procent": 100, "reset": za_godzine},
        {"nazwa": "tydzien", "procent": 40, "reset": za_tydzien},
    ]
    monkeypatch.setattr(wyk.uzycie, "stan", lambda acct: {"okna": okna})
    assert wyk.odnowa_limitu(None, Konto(), "claude") == pytest.approx(za_godzine)
    okna[1]["procent"] = 100  # wyczerpany też tydzień: czekamy do późniejszego odnowienia
    assert wyk.odnowa_limitu(None, Konto(), "claude") == pytest.approx(za_tydzien)
    monkeypatch.setattr(wyk.uzycie, "stan", lambda acct: None)
    assert wyk.odnowa_limitu(None, Konto(), "gemini") is None


def test_odnowa_limitu_chatgpt_czyta_swiezo(monkeypatch):
    zapisane = []
    reset = time.time() + 1800

    class Ad:
        exe = ["codex"]

        def _env(self, acct):  # noqa: ARG002
            return {}

    monkeypatch.setattr(wyk.uzycie, "odczytaj_codex", lambda exe, env: ([{"procent": 100, "reset": reset}], "plus"))
    monkeypatch.setattr(wyk.uzycie, "zapisz", lambda acct, okna, plan: zapisane.append(okna))
    monkeypatch.setattr(wyk.uzycie, "stan", lambda acct: {"okna": zapisane[-1]})
    assert wyk.odnowa_limitu(Ad(), Konto(), "chatgpt") == pytest.approx(reset)
