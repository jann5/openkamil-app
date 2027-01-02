"""Stałe zadanie z wynikiem w aplikacji: prośba o pomoc i pytania Kamila docierają do człowieka, a nie giną."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta

import pytest

from openkamil import karty_po_restarcie, polaczenia, pytania, rutyny, szkice, uwaga, wykonawca, zgody
from openkamil.pamiec import Gdzie
from openkamil.przegladarka import na_zywo
from openkamil.pytania import Pytanie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Zlecenie
from openkamil.rutyny import aplikacja, zrodla_wysylki
from openkamil.rutyny.pora import rozpoznaj
from tests.test_przejmij_przegladarke import AtrapaOkna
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
    monkeypatch.setattr(aplikacja, "_dalsze", {})
    monkeypatch.setattr(aplikacja, "_z_pytaniem", set())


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


def pytal(aplik, api, *ids, odpowiedz="Nie mam dostępu do Dysku.", zlecenie="z7"):  # noqa: F811
    """Stałe zadanie, które skończyło się prośbą. Zwraca jej wiadomość i numer stałego zadania."""
    aplik.wykonawca.odpowiedz = Odpowiedz(odpowiedz, prosby=ids)
    nr = zadanie(zlecenie=zlecenie)
    aplik.przewin(START + timedelta(hours=2))
    aplik.wykonawca.odpowiedz = "Faktura wysłana."  # tak skończy dalsza praca
    (w,) = api.get("/ai/rutyny/wiadomosci").json()
    return w, nr


def odbierz(api) -> list[dict]:  # noqa: F811
    """Okno zabiera to, co czeka."""
    lista = api.get("/ai/rutyny/wiadomosci").json()
    assert api.post("/ai/rutyny/wiadomosci/odebrane", json={"ids": [w["id"] for w in lista]}).status_code == 200
    return lista


def dalsza(aplik, ile: int = 1) -> Zlecenie:  # noqa: F811
    """Kolejka wróciła do zadania dokładnie raz: z tą samą pracą, słowami i zgodami co bieg, który się zatrzymał."""
    aplik.spokoj()
    assert len(aplik.wykonawca.zlecenia) == 1 + ile
    pierwsze, *_, z = aplik.wykonawca.zlecenia
    # Treść zadania ułożył Kamil: zgodą na dalszą pracę są tylko słowa człowieka.
    assert TRESC in z.tekst and z.wlasne == SLOWA
    assert (z.ciag, z.zlecajacy, z.prywatna) == (pierwsze.ciag, pierwsze.zlecajacy, pierwsze.prywatna)
    assert z.miejsce.rozmowa == pierwsze.miejsce.rozmowa
    return z


def test_po_gotowe_zadanie_rusza_raz_takze_przy_zamknietym_oknie(api, aplik):  # noqa: F811
    p = prosba()
    w, nr = pytal(aplik, api, p.id)
    # Kafelek mówi, o co chodzi: treść wiadomości tego nie powtarza.
    assert (w["zlecenie"], w["tekst"]) == ("z7", "Nie mam dostępu do Dysku.")
    (k,) = w["prosby"]
    assert k["id"] == p.id and k["stan"] == uwaga.CZEKA and k["polecenie"] is None
    assert uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, TY).ok  # okno niczego nie odebrało
    z = dalsza(aplik)
    assert zrodla_wysylki.zadanie_ciagu(z) == nr  # z niego bierze zgody swojego stałego zadania
    pierwsza, wynik = odbierz(api)
    # Okno widzi skończoną prośbę bez polecenia, więc samo nie zaczyna tej pracy drugi raz.
    assert [(x["stan"], x["polecenie"]) for x in pierwsza["prosby"]] == [(uwaga.ZROBIONE, None)]
    assert (wynik["zlecenie"], wynik["tytul"], wynik["tekst"]) == ("z7", "faktura", "Faktura wysłana.")
    assert wynik["prosby"] == [] and odbierz(api) == []


def test_klikniecia_w_dwoch_oknach_ruszaja_zadanie_raz(api, aplik):  # noqa: F811
    p = prosba()
    pytal(aplik, api, p.id)
    odbierz(api)
    kliki = [lambda: api.post(f"/ai/prosby/{p.id}/koniec", json={"stan": "zrobione"})] * 6
    with ThreadPoolExecutor(6) as pula:
        list(pula.map(lambda f: f(), kliki))
    assert [api.post(f"/ai/prosby/{p.id}/wznow").json()["polecenie"] for _ in range(2)] == [None, None]
    dalsza(aplik)
    (wynik,) = odbierz(api)
    assert (wynik["zlecenie"], wynik["tytul"], wynik["tekst"]) == ("z7", "faktura", "Faktura wysłana.")


def test_gotowe_zanim_powstanie_kafelek_nie_rusza_kolejki_i_okna(api, aplik, monkeypatch):  # noqa: F811
    p, karta = prosba(), aplikacja.KanalAplikacji.karta_prosby

    def szybki_czlowiek(kanal, miejsce, x):
        assert uwaga.rozstrzygnij(x.id, uwaga.ZROBIONE, TY).ok
        return karta(kanal, miejsce, x)

    monkeypatch.setattr(aplikacja.KanalAplikacji, "karta_prosby", szybki_czlowiek)
    licznik = iter([Odpowiedz("Nie mam dostępu.", prosby=(p.id,))])
    monkeypatch.setattr(type(aplik.wykonawca), "__call__", lambda w, z: w.zlecenia.append(z) or next(licznik, "Już."))
    zadanie()
    aplik.przewin(START + timedelta(hours=2))
    assert api.post(f"/ai/prosby/{p.id}/wznow").json()["polecenie"] is None
    dalsza(aplik)


@pytest.mark.parametrize("zabrana", [True, False])
def test_po_restarcie_gotowe_rusza_zadanie_raz(api, aplik, zabrana):  # noqa: F811
    p = prosba()
    _, nr = pytal(aplik, api, p.id)
    if zabrana:
        odbierz(api)
    for pamiec in (uwaga._prosby, aplikacja._prosby, aplikacja._dalsze, aplikacja._z_pytaniem):
        pamiec.clear()
    aplik.uruchom()  # start przywraca karty
    assert uwaga.prosba(p.id) is not None
    if not zabrana:  # kafelek, a nie „napisz gotowe”: inaczej wróciłyby i kolejka, i okno
        (w,) = api.get("/ai/rutyny/wiadomosci").json()
        assert w["tekst"] == "Nie mam dostępu do Dysku." and [x["id"] for x in w["prosby"]] == [p.id]
    for _ in range(2):
        api.post(f"/ai/prosby/{p.id}/koniec", json={"stan": "zrobione"})
    assert api.post(f"/ai/prosby/{p.id}/wznow").json()["polecenie"] is None
    assert zrodla_wysylki.zadanie_ciagu(dalsza(aplik)) == nr
    assert (odbierz(api)[-1]["zlecenie"], karty_po_restarcie.przywroc()) == ("z7", 0)


@pytest.mark.parametrize("stan", [uwaga.ANULOWANE, uwaga.WYGASLO])
def test_anulowanie_i_wygasniecie_niczego_nie_ruszaja(api, aplik, stan):  # noqa: F811
    p = prosba()
    pytal(aplik, api, p.id)
    if stan == uwaga.ANULOWANE:
        assert api.post(f"/ai/prosby/{p.id}/koniec", json={"stan": "anulowane"}).status_code == 200
    else:
        uwaga.zakonczona(p.id, uwaga.WYGASLO)
    assert api.post(f"/ai/prosby/{p.id}/wznow").json()["polecenie"] is None
    dalsza_ile = len(aplik.wykonawca.zlecenia)
    aplik.spokoj()
    assert uwaga.prosba(p.id).stan == stan and len(aplik.wykonawca.zlecenia) == dalsza_ile == 1


def test_gdy_kolejka_nie_ruszy_do_zadania_wraca_okno(api, aplik, monkeypatch):  # noqa: F811
    p = prosba()
    pytal(aplik, api, p.id)
    monkeypatch.setattr(Rozmowa, "wznow", lambda *_a, **_k: 1 / 0)
    assert uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, TY).ok
    polecenia_okien = [api.post(f"/ai/prosby/{p.id}/wznow").json()["polecenie"] for _ in range(2)]
    assert TRESC in polecenia_okien[0] and polecenia_okien[1] is None
    assert len(aplik.wykonawca.zlecenia) == 1


def test_zadanie_bez_rozmowy_i_jego_dalszy_ciag_sa_w_jednej(api, aplik):  # noqa: F811
    p = prosba()
    pytal(aplik, api, p.id, zlecenie="")
    (pierwsza,) = odbierz(api)
    assert pierwsza["zlecenie"]  # numer nadaje serwer, nie okno
    assert uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, TY).ok
    dalsza(aplik)
    (wynik,) = odbierz(api)
    assert wynik["zlecenie"] == pierwsza["zlecenie"]


@pytest.mark.parametrize("zabrana", [True, False])
def test_pliki_i_zgoda_z_dalszej_pracy_docieraja_do_okna(api, aplik, tmp_path, zabrana):  # noqa: F811
    p = prosba()
    pytal(aplik, api, p.id)
    if zabrana:
        odbierz(api)
    plik = tmp_path / "faktura.pdf"
    plik.write_bytes(b"%PDF-1.4")
    g = Gdzie(TY, None)
    sz = szkice.zapisz(g, TY, "poczta_wyslij", {"do": "ksiegowa@firma.example"}, szkice.Podglad("Mail", "Faktura"))
    aplik.wykonawca.odpowiedz = Odpowiedz("Mam fakturę.", pliki=(plik,), szkice=(sz.id,))
    assert uwaga.rozstrzygnij(p.id, uwaga.ZROBIONE, TY).ok
    dalsza(aplik)
    *pierwsza, wynik = aplikacja.nieodebrane()
    assert len(pierwsza) == (0 if zabrana else 1)
    assert (wynik["tekst"], wynik["pliki"], wynik["szkice"]) == ("Mam fakturę.", [plik], (sz.id,))


@pytest.fixture
def most(monkeypatch):
    o = AtrapaOkna()
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(na_zywo, "_podglady", {})
    monkeypatch.setattr(na_zywo, "_okno", lambda: o)
    uwaga.ustaw_most(o.stan_przejecia, o.zakoncz_przejecie)
    yield o
    uwaga.ustaw_most(None, None)  # type: ignore[arg-type]


@pytest.mark.parametrize("gdzie", ["kafelek", "pasek"])
def test_pomoc_na_stronie_ze_stalego_zadania_raz_wraca_do_pracy(api, aplik, most, gdzie):  # noqa: F811
    uwaga.zapisz("r1", "logowanie", "Zaloguj się.", "sklep.example", TY, TY)
    most.stany["r1"] = "czeka"
    aplik.wykonawca.odpowiedz = Odpowiedz("Potrzebuję logowania.", prosby=("r1",))
    zadanie()
    aplik.przewin(START + timedelta(hours=2))
    aplik.wykonawca.odpowiedz = "Faktura wysłana."
    (w,) = api.get("/ai/rutyny/wiadomosci").json()
    assert [(k["id"], k["stan"], k["polecenie"]) for k in w["prosby"]] == [("r1", "czeka", None)]
    if gdzie == "kafelek":
        k = api.post("/ai/prosby/r1/koniec", json={"stan": "zrobione"}).json()
    else:
        most.stany["r1"] = "zrobione"
        uwaga.sprawdz_teraz()  # „Gotowe” w pasku okna przeglądarki zauważa pętla w tle
        k = api.get("/ai/prosby/r1").json()
    assert (k["stan"], k["polecenie"]) == ("zrobione", None)
    # Do zadania wraca sama kolejka. Żadne okno już nie.
    assert [api.post("/ai/prosby/r1/wznow").json()["polecenie"] for _ in range(2)] == [None, None]
    uwaga.sprawdz_teraz()
    dalsza(aplik)


@pytest.mark.parametrize("gdzie", ["polaczenie", "gotowe"])
def test_dwie_uslugi_w_jednym_stalym_zadaniu_wracaja_do_niego_raz(api, aplik, most, monkeypatch, gdzie):  # noqa: F811
    podlaczone: set[str] = set()
    monkeypatch.setattr(polaczenia, "stan", lambda _u: ())
    monkeypatch.setattr(polaczenia, "podlaczona", lambda u, _bylo: u in podlaczone)
    ids = tuple(uwaga.mozliwosc(u, "Kliknij Połącz.", TY, TY, usluga=u).id for u in ("notion", "github"))
    pytal(aplik, api, *ids)
    podlaczone |= {"notion", "github"}
    if gdzie == "gotowe":
        assert api.post(f"/ai/prosby/{ids[0]}/koniec", json={"stan": "zrobione"}).status_code == 200
    assert [api.get(f"/ai/prosby/{i}").json()["stan"] for i in ids] == ["zrobione", "zrobione"]
    assert [api.post(f"/ai/prosby/{i}/wznow").json()["polecenie"] for i in ids] == [None, None]
    dalsza(aplik)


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
    w, dane = wykonawca.Wynik("Czekam.", prosby=("p1",), pytania=("a1",)), {}
    monkeypatch.setattr(wykonawca, "wykonaj_tekst", lambda *a, **k: dane.update(k) or w)
    monkeypatch.setattr(zrodla_wysylki, "zadanie_ciagu", lambda _zl: 5)
    o = aplikacja.wykonawca_aplikacji()(Zlecenie(aplikacja.miejsce("z7"), TY, TRESC, [], True, slowa=SLOWA))
    assert isinstance(o, Odpowiedz) and (o.prosby, o.pytania) == (("p1",), ("a1",))
    assert dane["po_rutynie"] == 5  # dalszy ciąg po „Gotowe” ma zgody swojego stałego zadania
