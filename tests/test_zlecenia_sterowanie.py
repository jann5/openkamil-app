"""„Zatrzymaj” i dopisek w trakcie: zlecenia z kolejki (openkamil.kolejka, openkamil.sterowanie)."""

import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from openkamil import kolejka as kol
from openkamil import narzedzia, powtorki, szkice
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.kanaly.slack import AKCJA_ZATRZYMAJ, bloki_postepu
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Rodzaj, Zdarzenie, Zlecenie
from openkamil.rozmowa.postep import Postep, Stan, Widok
from openkamil.sterowanie import Sterowanie, nota_dopisku
from openkamil.szkice import Podglad
from openkamil.wykonawca import Kolejka, Zatrzymane
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, kanal_miejsce, stany


@pytest.fixture
def kolejka():
    migruj()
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


def w_watku(watek: str, ts: str, autor: str, tekst: str, rozmowa: str = "D1") -> Zdarzenie:
    return Zdarzenie("slack", "T1", rozmowa, watek, Rodzaj.WIADOMOSC, ts, autor=autor, tekst=tekst, prywatna=True)


def _wzial(z: Zlecenie) -> None:
    """Jak wykonawca: dopiski widziane przy narzędziu dostaje jeszcze w dalszej turze, i to je dostarcza."""
    z.sterowanie.do_tury()
    z.sterowanie.po_turze(True)


def praca_az_do_zatrzymania(z: Zlecenie) -> str:
    """Wykonawca na niby: pracuje, aż ktoś go zatrzyma (jak program AI, który kończy wykonawca)."""
    koniec = time.monotonic() + 10
    while time.monotonic() < koniec:
        if z.sterowanie is not None and z.sterowanie.czy_zatrzymane:
            return "Zatrzymałem."
        time.sleep(0.05)
    return "Gotowe bez zatrzymania."


def test_dopisek_w_trakcie_trafia_do_tego_samego_zlecenia(kolejka):
    k = kolejka()
    widziane: list[str] = []

    def wykonawca(z: Zlecenie) -> str:
        koniec = time.monotonic() + 5
        while time.monotonic() < koniec and not widziane:
            widziane.extend(z.sterowanie.odbierz())
            time.sleep(0.05)
        _wzial(z)
        return f"Gotowe, uwzględniłem: {', '.join(widziane)}."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób listę faktur"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(w_watku("1.1", "1.2", "U_ANIA", "i dodaj kwoty brutto"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert widziane == ["i dodaj kwoty brutto"]
    assert kanal.teksty("1.1") == ["Gotowe, uwzględniłem: i dodaj kwoty brutto."]  # bez gotowego „przyjąłem”
    czekaj_az(lambda: kanal.znak("1.2") == [True, False])  # przyjęcie widać po znaku pracy, który schodzi z końcem
    assert len(stany()) == 1  # bez drugiego zlecenia obok


def _wyslane(z: Zlecenie, kto: str, wynik: str) -> None:
    """Działanie tego zlecenia, które już wyszło (np. zgodą wprost): wiersz szkicu z wynikiem."""
    znak = powtorki.znacznik(z.ciag, "x")
    sz = szkice.zapisz(Gdzie(kto, "slack:T1"), kto, "slack_wpis", znak, Podglad("Wpis", "x"), None)
    with sesja() as s:
        s.execute(update(Szkic).where(Szkic.id == sz.id).values(stan=szkice.WYKONANY, wynik=wynik))


def test_dopisek_po_wyslaniu_model_wie_co_juz_wyszlo(kolejka):
    """O tym, co poszło przed nową wiadomością, mówi Kamil swoimi słowami: dostaje to model, a nie osoba z automatu."""
    k = kolejka()
    poszlo = threading.Event()
    widziane: list[str] = []
    dla_modelu: list[str] = []

    def wykonawca(z: Zlecenie) -> str:
        _wyslane(z, "slack:T1:U_ANIA", "Wpis jest na kanale #social.")
        poszlo.set()
        koniec = time.monotonic() + 5
        while time.monotonic() < koniec and not widziane:
            widziane.extend(z.sterowanie.odbierz())
            time.sleep(0.05)
        praca = SimpleNamespace(zlecajacy="slack:T1:U_ANIA", zlecenie=z.ciag)
        dla_modelu.append(narzedzia._juz_wyszlo(praca))  # noqa: SLF001
        _wzial(z)
        # Prawdziwa praca trwa jeszcze długo po dopisku: potwierdzenie ma dojść przed wynikiem.
        while time.monotonic() < koniec and not kanal.teksty("1.1"):
            time.sleep(0.05)
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "daj na social, że zbiórka jest w pokoju 4"))
    assert poszlo.wait(5)
    r.przyjmij(w_watku("1.1", "1.2", "U_ANIA", "w pokoju 7, nie 4"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.teksty("1.1") == ["Gotowe."]
    assert "już wyszło: Wpis jest na kanale #social" in dla_modelu[0]


def test_dopisek_do_zlecenia_w_kolejce_dochodzi_do_tresci(kolejka):
    k = kolejka(naraz=1)
    puszczaj = threading.Event()
    teksty: list[str] = []
    slowa: list[str] = []

    def wykonawca(z: Zlecenie) -> str:
        teksty.append(z.tekst)
        slowa.append(z.wlasne)
        puszczaj.wait(5)
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("2.1", "U_ANIA", "pierwsze"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(dm("2.2", "U_BARTEK", "drugie", rozmowa="D2"))
    r.przyjmij(w_watku("2.2", "2.3", "U_BARTEK", "tylko z listopada", rozmowa="D2"))
    assert len(kanal.teksty("2.2")) == 1 and kanal.znak("2.3") == [True]  # tylko miejsce w kolejce; dopisek ma znak
    puszczaj.set()
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])
    czekaj_az(lambda: kanal.znak("2.3")[-1] is False)
    assert kanal.teksty("2.2")[1:] == ["Gotowe."]
    assert teksty[1] == slowa[1] == "drugie\n\ntylko z listopada"  # dopisek to też słowa tej osoby


def test_stop_slowem_zatrzymuje_w_kilka_sekund(kolejka):
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca_az_do_zatrzymania)
    k.zarejestruj(r)
    r.przyjmij(dm("3.1", "U_ANIA", "długi raport"))
    czekaj_az(lambda: "pracuje" in stany().values())
    start = time.monotonic()
    r.przyjmij(w_watku("3.1", "3.2", "U_ANIA", "Stop!"))
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE])
    assert time.monotonic() - start < 5
    assert kanal.teksty("3.1") == ["Zatrzymałem."]  # w wątku zlecenia mówi sam koniec pracy


def test_stop_w_rozmowie_prywatnej_bez_watku(kolejka):
    """W rozmowie prywatnej każda wiadomość to nowy wątek: samo „zatrzymaj” zatrzymuje ostatnie zlecenie."""
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca_az_do_zatrzymania)
    k.zarejestruj(r)
    r.przyjmij(dm("4.1", "U_ANIA", "długi raport"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(dm("4.2", "U_ANIA", "zatrzymaj"))
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE])
    assert kanal.teksty("4.2") == [kol.ZATRZYMUJE]
    assert len(stany()) == 1  # „zatrzymaj” nie stało się nowym zleceniem


@pytest.mark.parametrize("slowo", ["stop it", "Stop that!", "cancel", "Cancel that, please."])
def test_stop_po_angielsku_w_watku_i_poza_nim(kolejka, slowo):
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca_az_do_zatrzymania)
    k.zarejestruj(r)
    r.przyjmij(dm("5.1", "U_ANIA", "a long report"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(w_watku("5.1", "5.2", "U_ANIA", slowo))
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE])
    r.przyjmij(dm("5.3", "U_ANIA", "another long report"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(dm("5.4", "U_ANIA", slowo))
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE] * 2)
    assert len(stany()) == 2  # słowo nie stało się nowym zleceniem


def test_dluzsza_wiadomosc_z_slowem_stop_to_dopisek(kolejka):
    k = kolejka()
    widziane: list[str] = []

    def wykonawca(z: Zlecenie) -> str:
        koniec = time.monotonic() + 5
        while time.monotonic() < koniec and not widziane:
            widziane.extend(z.sterowanie.odbierz())
            time.sleep(0.05)
        _wzial(z)
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("5.1", "U_ANIA", "raport"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(w_watku("5.1", "5.2", "U_ANIA", "nie rób tego dla Q2, tylko dla Q3"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert widziane == ["nie rób tego dla Q2, tylko dla Q3"]


def test_zatrzymaj_zlecenie_w_kolejce_nie_ruszy(kolejka):
    k = kolejka(naraz=1)
    puszczaj = threading.Event()
    ruszyly: list[str] = []

    def wykonawca(z: Zlecenie) -> str:
        ruszyly.append(z.tekst)
        puszczaj.wait(5)
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("6.1", "U_ANIA", "pierwsze"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(dm("6.2", "U_BARTEK", "drugie", rozmowa="D2"))
    drugie = max(stany())
    assert k.zatrzymaj_zlecenie(drugie, "slack:T1:U_ANIA") == kol.Odp(False, kol.TYLKO_ZLECAJACY)
    assert k.zatrzymaj_zlecenie(drugie, "slack:T1:U_BARTEK") == kol.Odp(True, kol.ZATRZYMANE_PRZED)
    assert kol.ZATRZYMANE_PRZED in kanal.teksty("6.2")
    puszczaj.set()
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", kol.ZATRZYMANE])
    time.sleep(0.3)
    assert ruszyly == ["pierwsze"]
    assert k.zatrzymaj_zlecenie(drugie, None).tekst == kol.JUZ_ZATRZYMANE


def test_spozniony_dopisek_to_dalszy_ciag(kolejka):
    """Dopisek, którego praca nie zdążyła odebrać, nie ginie: rusza jako dalszy ciąg w tym samym wątku."""
    k = kolejka()
    teksty: list[str] = []
    slowa: list[str] = []
    pierwsze = threading.Event()

    def wykonawca(z: Zlecenie) -> str:
        teksty.append(z.tekst)
        slowa.append(z.wlasne)
        if len(teksty) == 1:
            z.sterowanie.dopisz("jeszcze wykres")  # przychodzi, gdy odpowiedź już idzie
            pierwsze.set()
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("7.1", "U_ANIA", "raport"))
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])
    assert teksty == slowa == ["raport", "jeszcze wykres"]
    assert kanal.teksty("7.1") == ["Gotowe.", "Gotowe."]  # dalszy ciąg rusza bez zapowiedzi


def test_sterowanie_konczy_program_ai_w_kilka_sekund():
    st = Sterowanie(1)
    p = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True
    )
    st.przy_starcie(p)
    start = time.monotonic()
    st.zatrzymaj()
    assert p.wait(5) is not None
    assert time.monotonic() - start < 4
    # Program, który rusza po „Zatrzymaj”, kończy się od razu.
    p2 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)  # noqa: S603
    st.przy_starcie(p2)
    assert p2.wait(5) is not None
    assert st.dopisz("coś jeszcze") is False


def test_zatrzymaj_w_kolejce_konta_ai():
    """Zlecenie czeka na wolne miejsce na koncie AI: „Zatrzymaj” działa od razu, bez czekania na kolejkę."""
    k = Kolejka()
    zajete, puszczaj = threading.Event(), threading.Event()

    def pierwsze():
        with k.miejsce("konto"):
            zajete.set()
            puszczaj.wait(10)

    threading.Thread(target=pierwsze, daemon=True).start()
    zajete.wait(5)
    st = Sterowanie(2)
    threading.Timer(0.3, st.zatrzymaj).start()
    start = time.monotonic()
    with pytest.raises(Zatrzymane), k.miejsce("konto", przerwij=lambda: st.czy_zatrzymane):
        pass
    assert time.monotonic() - start < 2.5
    puszczaj.set()


def test_dopisek_dochodzi_do_modelu_przy_narzedziu_i_liczy_sie_jako_slowa_osoby():
    st = Sterowanie(3)
    _, p = narzedzia.otworz(Gdzie("slack:T1:U1", "slack:T1"), slowa=("zrób raport",), dopiski=st.odbierz)
    try:
        assert narzedzia.dopiski_do_modelu(p) is None
        st.dopisz("wyślij go Ani na DM")
        assert narzedzia.dopiski_do_modelu(p) == nota_dopisku(["wyślij go Ani na DM"])
        assert p.slowa == ("zrób raport", "wyślij go Ani na DM")
        assert narzedzia.dopiski_do_modelu(p) is None  # raz dostarczony nie wraca
    finally:
        narzedzia.zamknij(_)


def test_przycisk_zatrzymaj_tylko_gdy_pracuje():
    bloki = bloki_postepu(Widok(Stan.PRACUJE, 2, ("Zbieram dane.",), zatrzymaj=7))
    (przycisk,) = bloki[-1]["elements"]
    assert przycisk["action_id"] == AKCJA_ZATRZYMAJ and przycisk["value"] == "7"
    assert przycisk["text"]["text"] == "Zatrzymaj"
    for stan in (Stan.GOTOWE, Stan.PRZERWANE, Stan.PYTA):
        assert all(b["type"] != "actions" for b in bloki_postepu(Widok(stan, 2, ("x",), zatrzymaj=7)))
    assert all(b["type"] != "actions" for b in bloki_postepu(Widok(Stan.PRACUJE, 0, ("x",))))


def test_postep_po_zatrzymaniu_traci_przycisk():
    p = Postep(Kanal(), kanal_miejsce("8.1", "D1"), tik_s=None)
    p.zatrzymaj = 5
    assert p.widok().zatrzymaj == 5
    p.zakoncz(Stan.PRZERWANE)
    assert p.widok().zatrzymaj is None


def test_api_w_toku_i_zatrzymaj(kolejka):
    from openkamil.app import utworz_api

    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca_az_do_zatrzymania)
    k.zarejestruj(r)
    r.przyjmij(dm("9.1", "U_ANIA", "długi raport"))
    czekaj_az(lambda: "pracuje" in stany().values())
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1))
    (z,) = c.get("/zlecenia").json()
    assert z["stan"] == "pracuje" and z["tekst"] == "długi raport" and z["zlecajacy"] == "U_ANIA"
    obca = c.post(f"/zlecenia/{z['id']}/zatrzymaj", headers={"X-OpenKamil": "1", "Origin": "https://zla.example"})
    assert obca.status_code == 403
    w = c.post(f"/zlecenia/{z['id']}/zatrzymaj", headers={"X-OpenKamil": "1"})
    assert w.status_code == 200 and w.json() == {"ok": True, "tekst": kol.ZATRZYMUJE}
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE])
    assert c.get("/zlecenia").json() == []
    spoza = TestClient(utworz_api(), base_url="http://localhost", client=("10.0.0.5", 1))
    assert spoza.get("/zlecenia").status_code == 403


def test_dopisek_mowi_ze_poprzedniej_wersji_czlowiek_nie_widzial():
    # Inaczej Kamil oddaje „zaktualizowany wykres” komuś, kto żadnego jeszcze nie dostał.
    assert "Poprzedniej odpowiedzi końcowej osoba nie widziała" in nota_dopisku(["dodaj też grudzień"])


def test_kazdy_dopisek_budzi_czekajaca_prace_raz():
    st = Sterowanie(3)
    assert st.obudz() is False
    st.dopisz("dodaj grudzień")
    assert st.obudz() is True and st.obudz() is False
    st.dopisz("i styczeń")
    assert st.obudz() is True and len(st.dopiski) == 2
