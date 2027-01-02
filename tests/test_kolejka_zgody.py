"""Zlecenie czekające na zgodę systemu wraca samo, bez nowej wiadomości i bez powtórek (openkamil.kolejka_zgody)."""

# ruff: noqa: F811  (fixture `kolejka` przyjeżdża importem)
import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from openkamil import dostepy, kolejka_zgody, samo_tak
from openkamil import kolejka as kol
from openkamil.db import sesja
from openkamil.db.modele import ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Wpis, Zlecenie
from openkamil.sterowanie import Sterowanie

from .test_kolejka_trwala import Kanal, czekaj_az, dm, kolejka, stany  # noqa: F401
from .test_zlecenia_sterowanie import w_watku

PIERWSZA = "Zrobiłem resztę, ekran dokończę, gdy będzie zgoda."


def praca(id_: int | None, *, z_okna: int | None = None, rodzic=None):
    st = Sterowanie(id_)
    st.zlecenie_z_okna = z_okna
    return SimpleNamespace(rodzic=rodzic, bramka=st)


def czekajace() -> list[tuple[int, str]]:
    with sesja() as s:
        wiersze = s.query(ZlecenieWKolejce).filter_by(zrodlo=kolejka_zgody.ZRODLO).all()
        return [(w.id, w.stan) for w in wiersze]


@pytest.fixture
def system(monkeypatch):
    """Zgoda systemu na niby: `odpowiedz` ustawia test, `pytania` mówią, o co i ile razy pytano."""
    s = SimpleNamespace(odpowiedz="czekaj", pytania=[])

    def czekanie(rodzaje):
        s.pytania.append(tuple(rodzaje))
        return s.odpowiedz

    monkeypatch.setattr(dostepy, "czekanie", czekanie, raising=False)
    return s


def _zlecenie(k, kanal, rodzaje=("ekran",), trzymaj: threading.Event | None = None):
    """Zlecenie, którego pierwsza próba trafia na brak zgody. Zwraca rdzeń rozmowy, numer i to, co widział wykonawca.
    `trzymaj`: pierwsza próba nie kończy się, dopóki test jej nie puści."""
    widzial: list[Zlecenie] = []
    numer: list[int] = []
    jest_numer, zapisane = threading.Event(), threading.Event()

    def wykonawca(z: Zlecenie) -> str:
        widzial.append(z)
        if len(widzial) > 1:
            return "Dokończone."
        jest_numer.wait(5)
        assert kol.czeka_na_zgode(praca(numer[0]), list(rodzaje))
        zapisane.set()
        if trzymaj:
            trzymaj.wait(10)
        return PIERWSZA

    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    zl = Zlecenie(Miejsce("slack", "T1", "D1", "1.1"), "U_ANIA", "zrób zrzut i raport", [], prywatna=True)
    numer.append(k.dodaj(r, zl, "1.1"))
    jest_numer.set()
    assert zapisane.wait(5)
    if not trzymaj:
        czekaj_az(lambda: stany()[numer[0]] == "gotowe")
    return r, numer[0], widzial


def _zapytaj(k) -> None:
    """Następne pytanie o zgodę od razu, bez czekania na porę."""
    k._zgody_kiedy = -kolejka_zgody.CO_SPRAWDZAC_S


def test_wraca_sam_gdy_zgoda_jest_i_nie_pisze_o_wznowieniu(kolejka, system):
    k, kanal = kolejka(), Kanal()
    _, _, widzial = _zlecenie(k, kanal)
    time.sleep(0.2)
    assert [stan for _, stan in czekajace()] == ["na_zgode"]  # dyspozytor go nie rusza
    assert len(widzial) == 1
    system.odpowiedz = "jest"
    _zapytaj(k)
    czekaj_az(lambda: "Dokończone." in kanal.teksty("1.1"))
    czekaj_az(lambda: not czekajace())
    assert kanal.teksty("1.1") == [PIERWSZA, "Dokończone."]
    assert widzial[1].tekst.startswith(kolejka_zgody.NOTA)
    assert widzial[1].wlasne == widzial[0].wlasne  # słowa osoby bez dopisku (zgoda liczy się tylko z nich)


def test_po_restarcie_czeka_dalej_i_wznawia_tylko_raz(kolejka, system):
    k, kanal = kolejka(), Kanal()
    _, _, widzial = _zlecenie(k, kanal)
    k.zatrzymaj()
    system.odpowiedz = "jest"
    k2 = kolejka(start=False)  # nowy proces: czekanie zostało w bazie
    k2.zarejestruj(Rozmowa(kanal, lambda z: widzial.append(z) or "Dokończone."))
    assert [stan for _, stan in czekajace()] == ["na_zgode"]
    k2.start()
    czekaj_az(lambda: "Dokończone." in kanal.teksty("1.1"))
    kolejka_zgody.sprawdz(k2)
    time.sleep(0.2)
    assert len(widzial) == 2
    assert kanal.teksty("1.1") == [PIERWSZA, "Dokończone."]
    assert not czekajace()


def test_kolejne_wolania_sumuja_rodzaje_a_uzyta_zgoda_spada(kolejka, system):
    k, kanal = kolejka(), Kanal()
    _, id_, _ = _zlecenie(k, kanal)
    assert kol.czeka_na_zgode(praca(None, rodzic=praca(id_)), ["pliki", "ekran"])  # pomocnik
    assert len(czekajace()) == 1
    (wiersz,) = [z for z in k.lista() if z["na_zgode"]]
    assert wiersz["na_zgode"] == ["ekran", "pliki"]
    assert wiersz["stan"] == kol.CZEKA
    kol.zgoda_juz_jest(praca(id_), "ekran")
    assert [z["na_zgode"] for z in k.lista() if z["na_zgode"]] == [["pliki"]]
    kol.zgoda_juz_jest(praca(id_), "pliki")
    assert not czekajace()


def test_dopoki_pierwsza_proba_trwa_nikt_nie_pyta(kolejka, system):
    k, kanal, pusc = kolejka(), Kanal(), threading.Event()
    system.odpowiedz = "jest"
    _, _, widzial = _zlecenie(k, kanal, trzymaj=pusc)
    kolejka_zgody.sprawdz(k)
    assert system.pytania == []
    assert len(czekajace()) == 1
    pusc.set()
    czekaj_az(lambda: PIERWSZA in kanal.teksty("1.1"))
    assert len(widzial) == 1


def test_odmowa_konczy_czekanie_po_cichu(kolejka, system):
    k, kanal = kolejka(), Kanal()
    _zlecenie(k, kanal)
    system.odpowiedz = "koniec"
    _zapytaj(k)
    czekaj_az(lambda: [stan for _, stan in czekajace()] == ["zatrzymane"])
    assert kanal.teksty("1.1") == [PIERWSZA]


@pytest.mark.parametrize("jak", ["w_trakcie", "w_watku", "czekajace_po_numerze"])
def test_stop_zamyka_takze_czekanie(kolejka, system, jak):
    k, kanal, pusc = kolejka(), Kanal(), threading.Event()
    _, id_, widzial = _zlecenie(k, kanal, trzymaj=pusc if jak == "w_trakcie" else None)
    if jak == "w_watku":
        assert k.zatrzymaj_w_watku(Miejsce("slack", "T1", "D1", "1.1"), "U_ANIA")
    else:
        assert k.zatrzymaj_zlecenie(id_ if jak == "w_trakcie" else czekajace()[0][0], "slack:T1:U_ANIA").ok
    pusc.set()
    system.odpowiedz = "jest"
    kolejka_zgody.sprawdz(k)
    assert [stan for _, stan in czekajace()] == ["zatrzymane"]
    assert len(widzial) == 1


def test_praca_spoza_kolejki_i_stale_zadanie_nie_czekaja(kolejka, system):
    k, kanal = kolejka(), Kanal()
    _, id_, _ = _zlecenie(k, kanal)
    with sesja() as s:
        for x in s.query(ZlecenieWKolejce).filter_by(zrodlo=kolejka_zgody.ZRODLO):
            s.delete(x)
        s.get(ZlecenieWKolejce, id_).rutyna_id = 1
    assert not kol.czeka_na_zgode(praca(id_), ["ekran"])
    assert not kol.czeka_na_zgode(praca(None), ["ekran"])
    assert not kol.czeka_na_zgode(praca(999_999), ["ekran"])
    assert not czekajace()


def test_okno_aplikacji_wskazuje_swoja_kopie_i_usuniecie_rozmowy_ja_kasuje(kolejka, system):
    k, kanal = kolejka(), Kanal()
    _, id_, _ = _zlecenie(k, kanal)
    kol.zgoda_juz_jest(praca(id_), "ekran")
    assert kol.czeka_na_zgode(praca(None, z_okna=id_), ["mikrofon"])
    assert len(czekajace()) == 1
    kolejka_zgody.porzuc_rozmowe("slack", "D1")
    assert not czekajace()


def test_bez_funkcji_zgod_nic_sie_nie_dzieje(kolejka, monkeypatch):
    monkeypatch.delattr(dostepy, "czekanie", raising=False)
    k, kanal = kolejka(), Kanal()
    _zlecenie(k, kanal)
    kolejka_zgody.sprawdz(k)
    assert [stan for _, stan in czekajace()] == ["na_zgode"]


def test_wolne_pytanie_o_zgode_nie_stawia_drugiego_watku(kolejka, monkeypatch):
    trwa, puszczaj = [], threading.Event()
    monkeypatch.setattr(kolejka_zgody, "sprawdz", lambda k: trwa.append(1) or puszczaj.wait(5))
    k = kolejka(start=False)
    kolejka_zgody.pilnuj(k)
    _zapytaj(k)
    kolejka_zgody.pilnuj(k)
    puszczaj.set()
    k._watek_zgod.join(5)
    assert len(trwa) == 1


def _zapisane(tekst: str) -> bool:
    """Czy odpowiedź jest już w historii: Kamil zapisuje ją tam zaraz po wysłaniu."""
    with sesja() as s:
        return s.scalar(select(ZdarzenieRozmowy.id).where(ZdarzenieRozmowy.tekst == tekst)) is not None


def test_w_slacku_widzi_co_osoba_napisala_pozniej_a_odwolanie_wygrywa(kolejka, system):
    k, kanal = kolejka(), Kanal()
    widzial: list[Zlecenie] = []

    def wykonawca(z: Zlecenie) -> str:
        widzial.append(z)
        if len(widzial) == 1:
            assert kol.czeka_na_zgode(praca(z.sterowanie.id), ["ekran"])
            return PIERWSZA
        return "Dobrze." if len(widzial) == 2 else "Dokończone."

    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób zrzut i wyślij raport do biura"))
    czekaj_az(lambda: PIERWSZA in kanal.teksty("1.1") and _zapisane(PIERWSZA))
    r.przyjmij(w_watku("1.1", "1.5", "U_ANIA", "jednak nie wysyłaj raportu"))
    czekaj_az(lambda: "Dobrze." in kanal.teksty("1.1") and _zapisane("Dobrze."))
    system.odpowiedz = "jest"
    _zapytaj(k)
    czekaj_az(lambda: "Dokończone." in kanal.teksty("1.1"))
    trzecia = widzial[2]
    assert trzecia.wlasne == "zrób zrzut i wyślij raport do biura\n\njednak nie wysyłaj raportu"
    assert [x.tekst for x in trzecia.historia[:-1]][-2:] == ["jednak nie wysyłaj raportu", "Dobrze."]
    assert len(widzial) == 3 and not czekajace()


def test_dawne_tak_odpowiada_na_pytanie_sprzed_niego():
    pytal, nowsze = "Wysłać ofertę do biura?", "Usunąć też stary arkusz?"
    watek = [
        Wpis("1.1", "U_ANIA", "przygotuj ofertę"),
        Wpis("1.2", None, pytal, od_kamila=True),
        Wpis("1.3", "U_ANIA", "tak"),
        Wpis("1.4", None, nowsze, od_kamila=True),
    ]
    przed = samo_tak.przed_slowami(watek, "U_ANIA", "tak")
    assert samo_tak.z_watku(przed, "U_ANIA") == pytal
    assert samo_tak.z_watku(samo_tak.przed_slowami(watek, "U_ANIA", "tak\n\ndrugie"), "U_ANIA") is None
    assert samo_tak.przed_slowami(watek, "U_JAN", "tak") == []
