"""Stałe zadanie z wynikiem w aplikacji: prośba o pomoc i pytania Kamila docierają do człowieka, a nie giną."""

from dataclasses import replace
from datetime import timedelta

import pytest

from openkamil import polecenia, pytania, rutyny, uwaga, wykonawca, zgody
from openkamil.pytania import Pytanie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Zlecenie
from openkamil.rutyny import aplikacja
from openkamil.rutyny.pora import rozpoznaj
from tests.test_przypomnienia import aplik  # noqa: F401
from tests.test_rutyny import START, KanalZRozmowa, rutyna, swiat  # noqa: F401
from tests.test_rutyny_aplikacja import api  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

TY = "wlasciciel"
TRESC = "Pobierz fakturę za prąd i wyślij ją księgowej."
SLOWA = "co miesiąc pobieraj fakturę za prąd"


@pytest.fixture(autouse=True)
def czysto(monkeypatch):
    monkeypatch.setattr(aplikacja, "_prosby", {})


def zadanie(tresc: str = TRESC, zlecenie: str = "z7") -> int:
    g = rutyny.Gdzie("aplikacja", "", zlecenie, True)
    return rutyny.zaloz(
        wlasciciel=TY, gdzie=g, tresc=tresc, nazwa="faktura", pora=rozpoznaj("codziennie o 9"), slowa=SLOWA
    )


def prosba() -> uwaga.Prosba:
    return uwaga.mozliwosc("Dostęp do Dysku", "Kliknij Połącz przy Dysku Google.", TY, TY)


def ankieta() -> pytania.Ankieta:
    return pytania.zapisz(
        (Pytanie("Za który lokal?", ("Biuro", "Magazyn")), Pytanie("Wysłać od razu?", ("Tak", "Pokaż mi najpierw"))),
        TY,
        TY,
    )


def test_prosba_ze_stalego_zadania_jest_kafelkiem_i_raz_wraca_do_pracy(api, aplik):  # noqa: F811
    p = prosba()
    aplik.wykonawca.odpowiedz = Odpowiedz("Nie mam dostępu do Dysku.", prosby=(p.id,))
    zadanie()
    aplik.przewin(START + timedelta(hours=2))
    (w,) = api.get("/ai/rutyny/wiadomosci").json()
    # Kafelek mówi, o co chodzi: treść wiadomości tego nie powtarza.
    assert (w["zlecenie"], w["tekst"]) == ("z7", "Nie mam dostępu do Dysku.")
    (k,) = w["prosby"]
    assert k["id"] == p.id and k["stan"] == uwaga.CZEKA and k["polecenie"] is None
    # „Gotowe” z kafelka: okno samo wysyła polecenie, więc kolejka nie zaczyna tej samej pracy drugi raz.
    ile = len(aplik.wykonawca.zlecenia)
    assert uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, TY).ok
    aplik.spokoj()
    assert len(aplik.wykonawca.zlecenia) == ile
    (w,) = api.get("/ai/rutyny/wiadomosci").json()
    polecenie = w["prosby"][0]["polecenie"]
    assert TRESC in polecenie
    # Treść zadania ułożył Kamil: zgodą na dalszą pracę są tylko słowa człowieka.
    assert polecenia.slowa_czlowieka(polecenie) == SLOWA


def test_prosba_po_restarcie_zostaje_w_tresci(aplik):  # noqa: F811
    p = prosba()
    aplik.wykonawca.odpowiedz = Odpowiedz("Nie mam dostępu do Dysku.", prosby=(p.id,))
    zadanie()
    aplik.przewin(START + timedelta(hours=2))
    aplikacja._prosby.clear()  # nowy proces nie zna prośby
    (w,) = aplikacja.nieodebrane()
    assert w["prosby"] == () and w["tekst"].startswith("Nie mam dostępu do Dysku.\n\n**")
    assert "Kliknij Połącz przy Dysku Google." in w["tekst"]
    assert f"napisz tutaj „gotowe”, a dokończę zadanie „faktura”: {TRESC}" in w["tekst"]


def test_prosba_ktorej_czas_minal_zostaje_w_tresci(aplik):  # noqa: F811
    p = prosba()
    aplik.wykonawca.odpowiedz = Odpowiedz("Nie mam dostępu.", prosby=(p.id,))
    zadanie()
    aplik.przewin(START + timedelta(hours=2))
    uwaga.zakonczona(p.id, uwaga.WYGASLO)
    (w,) = aplikacja.nieodebrane()
    assert w["prosby"] == () and "napisz tutaj „gotowe”" in w["tekst"]


def test_pytania_ze_stalego_zadania_sa_w_tresci_z_przykladami(aplik):  # noqa: F811
    a = ankieta()
    aplik.wykonawca.odpowiedz = Odpowiedz("Mam dwa pytania.", pytania=(a.id,))
    zadanie("faktura")
    aplik.przewin(START + timedelta(hours=2))
    (w,) = aplikacja.nieodebrane()
    assert w["tekst"] == (
        "Mam dwa pytania.\n\n"
        "1. Za który lokal?\n   Na przykład: „Biuro”, „Magazyn”.\n"
        "2. Wysłać od razu?\n   Na przykład: „Tak”, „Pokaż mi najpierw”.\n\n"
        "Odpowiedz tutaj, a dokończę zadanie „faktura”."
    )


def test_gdy_okno_juz_pokazalo_wynik_prosba_idzie_nowa_wiadomoscia_w_tym_samym_zleceniu(aplik):  # noqa: F811
    k = aplikacja.KanalAplikacji()
    nr = k.napisz("z7", "Wynik.")
    k.przypisz_rutyne(nr, zadanie())
    aplikacja.odebrane([int(nr)])
    p = prosba()
    nowa = k.karta_prosby(Miejsce("aplikacja", "", "z7", nr), p)
    (w,) = aplikacja.nieodebrane()
    assert str(w["id"]) == nowa != nr
    assert (w["zlecenie"], w["tytul"], w["prosby"]) == ("z7", "faktura", (p.id,))


@pytest.mark.parametrize("co", ["prosba", "pytania"])
def test_wynik_ktorego_komunikator_nie_dostarczy_niesie_do_aplikacji_takze_pytania(zegar, monkeypatch, co):  # noqa: F811
    kto = "teams:T1:29:ania"
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda k: k == kto)
    teams = KanalZRozmowa()
    teams.nazwa = "teams"
    zegar.k.zarejestruj(Rozmowa(teams, zegar.wykonawca))
    wywolaj(
        praca("codziennie o 9 wrzucaj tu raport", kto=kto, rozmowa="19:kanal@thread", kanal="teams"),
        "rutyna_zaloz",
        tresc="r",
        nazwa="raport",
    )
    zgody.cofnij(rutyna(1).zgoda_id, kto)
    p, a = prosba(), ankieta()
    o = Odpowiedz("Raport.")
    zegar.wykonawca.odpowiedz = replace(o, prosby=(p.id,)) if co == "prosba" else replace(o, pytania=(a.id,))
    zegar.przewin(START + timedelta(hours=2))
    assert teams.nowe == [] and teams.wyslane == []
    (w,) = aplikacja.nieodebrane()
    assert w["prosby"] == ((p.id,) if co == "prosba" else ())
    assert ("Za który lokal?" in w["tekst"]) == (co == "pytania")


def test_wykonawca_aplikacji_oddaje_prosby_i_pytania(monkeypatch):
    w = wykonawca.Wynik(True, "Czekam.", prosby=("p1",), pytania=("a1",))
    monkeypatch.setattr(wykonawca, "wykonaj_tekst", lambda *a, **k: w)
    o = aplikacja.wykonawca_aplikacji()(Zlecenie(aplikacja.miejsce("z7"), TY, TRESC, [], True, slowa=SLOWA))
    assert isinstance(o, Odpowiedz) and (o.prosby, o.pytania) == (("p1",), ("a1",))
