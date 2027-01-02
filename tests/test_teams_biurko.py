"""Biurko w Teams (kanaly/teams_biurko.py): jedna karta w rozmowie prywatnej. Polecenia i kliknięcia idą prawdziwą
ścieżką bota na atrapie Bot Connectora; nic nie idzie do internetu."""

import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import biurko, nowosci, pytania, rutyny, szkice, uwaga, zespol
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.kanaly import slack_wpis, teams, teams_biurko, teams_manifest
from openkamil.kanaly.teams import BladTeams
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rutyny import teams_rutyn
from openkamil.rutyny.pora import Pora
from openkamil.zespol_prosby import przekaz

from .atrapa_teams import ANIA, BARTEK, DM_ANI, KANAL, TENANT, aktywnosc
from .test_teams_karty import KTO_ANIA, Teams, linie, nowy_szkic, t  # noqa: F401  (fixture)

KTO_BARTEK = f"teams:{TENANT}:{BARTEK}"
DM_BARTKA = "a:dm-bartek"
POLSKIE = re.compile(r"[ąćęłńóśźż]", re.I)
B = teams_biurko
W_DM = Miejsce("teams", TENANT, DM_ANI, "1001")


@pytest.fixture(autouse=True)
def swiezy_proces(monkeypatch):
    monkeypatch.setattr(zespol, "_zespol", None)

    def czysto():
        teams_biurko.zapomnij()
        for x in (biurko._PLIKI, pytania._ankiety, uwaga._prosby):
            x.clear()

    czysto()
    yield
    czysto()


@pytest.fixture
def b(t):  # noqa: F811
    t.kanal.w_tle = lambda f: f()  # zmiana wiadomości od razu, a nie w osobnym wątku
    zespol.zespol().zapamietaj("teams", TENANT, ANIA)
    zespol.zespol().ustaw_wlasciciela("teams", TENANT, ANIA)
    return t


_nr = iter(range(5000, 9000))


def otworz(b: Teams, slowo: str = "biurko", kto: str = ANIA, **pola) -> dict:
    osoba = {} if kto == ANIA else {"autor": BARTEK, "imie": "Bartek Lis", "rozmowa": DM_BARTKA}
    assert b.wyslij(aktywnosc(b.atrapa, str(next(_nr)), slowo, **osoba, **pola)) == "biurko"
    return b.atrapa.karty()[-1][2]


def najnowsza(b: Teams, kto: str = ANIA) -> str:
    return teams_biurko._osoba(TENANT, kto).nr


def kliknij(b: Teams, przycisk: dict, kto: str = ANIA, karta: str | None = None, pola: dict | None = None, **k) -> dict:
    """Kliknięcie prawdziwego przycisku z karty. Zwraca kartę, którą Teams pokaże w odpowiedzi."""
    osoba = {} if kto == ANIA else {"autor": BARTEK, "imie": "Bartek Lis", "rozmowa": DM_BARTKA}
    r = b.kliknij(przycisk["verb"], {**przycisk["data"], **(pola or {})}, karta or najnowsza(b, kto), **{**osoba, **k})
    assert r["statusCode"] == 200
    return r["value"]


def napis(x: object) -> str:
    return json.dumps(x, ensure_ascii=False)


def chodz(x: object):
    if isinstance(x, dict):
        yield x
        x = list(x.values())
    if isinstance(x, list):
        for y in x:
            yield from chodz(y)


def przyciski(karta: dict) -> list[dict]:
    return [x for x in chodz(karta["body"]) if str(x.get("type")).startswith("Action.")]


def guzik(karta: dict, tytul: str, nr: int = 0) -> dict:
    return [x for x in przyciski(karta) if x["title"] == tytul][nr]


def tytuly(karta: dict) -> list[str]:
    return [x["title"] for x in przyciski(karta)]


def naglowki(karta: dict) -> list[str]:
    return [x["text"] for x in karta["body"] if x.get("type") == "TextBlock" and x.get("weight") == "Bolder"]


def zlecenie(tekst: str, stan: str = "czeka", kto: str = ANIA, watek: str = "501", **pola) -> int:
    rozmowa = pola.pop("rozmowa", DM_ANI)
    dane = {
        "miejsce": {"kanal": "teams", "zespol": TENANT, "rozmowa": rozmowa, "watek": watek},
        "zlecajacy": kto,
        "tekst": tekst,
        "historia": [],
        "prywatna": True,
        **pola.pop("dane", {}),
    }
    teraz = datetime.now(UTC)
    w = ZlecenieWKolejce(
        stan=stan,
        zrodlo=pola.pop("zrodlo", "rozmowa"),
        kanal="teams",
        zespol=TENANT,
        rozmowa=rozmowa,
        watek=watek,
        wiadomosc=watek,
        zlecajacy=kto,
        dane=json.dumps(dane, ensure_ascii=False),
        zaczeto=None if stan == "czeka" else teraz - timedelta(minutes=2),
        zakonczono=teraz if stan in ("gotowe", "przerwane") else None,
        **pola,
    )
    with sesja() as s:
        s.add(w)
        s.flush()
        return w.id


def stan(id_: int) -> str:
    with sesja() as s:
        return s.get(ZlecenieWKolejce, id_).stan


def stale(nazwa: str = "Raport sprzedaży", kto: str = ANIA) -> int:
    return rutyny.zaloz(
        wlasciciel=kto,
        gdzie=rutyny.Gdzie("teams", TENANT, DM_ANI, True),
        tresc="zrób raport",
        nazwa=nazwa,
        pora=Pora("codziennie", 9),
        strefa="Europe/Warsaw",
    )


def ankieta(ile: int = 1, kto: str = KTO_ANIA) -> pytania.Ankieta:
    lista = tuple(pytania.Pytanie(f"Za jaki okres {i}?", ("Listopad", "Cały rok")) for i in range(1, ile + 1))
    a = pytania.zapisz(lista, kto, ANIA)
    a.miejsce, a.wiadomosc = W_DM, "777"
    return a


def pusc_czas(kto: str = ANIA) -> None:
    o = teams_biurko._osoba(TENANT, kto)
    o.zmieniono = o.policzono = o.przerwa_do = -1e9


# --- otwarcie ------------------------------------------------------------------------------------------------------
def test_nowa_osoba_widzi_od_czego_zaczac_i_cztery_gotowe_zadania(b):
    k = otworz(b)
    assert naglowki(k) == ["Od czego zaczniemy?", "Gotowi specjaliści"]
    assert tytuly(k) == ["Zleć"] * 4 + ["Włącz"] * 4 + ["Odśwież"]
    assert "Nic nie czeka" not in napis(k) and b.zlecenia == []  # to nie zadanie dla modelu
    assert k["refresh"]["userIds"] == [ANIA] and k["refresh"]["action"]["data"]["sam"] is True


@pytest.mark.parametrize("slowo", ["Biurko", " biurko. ", "„biurko”", "<at>Kamil</at> biurko"])
def test_polecenie_rozpoznaje_samo_slowo(b, slowo):
    otworz(b, slowo)


@pytest.mark.parametrize("slowo", ["zamów biurko", "biurko do pokoju 4 poproszę", "desktop"])
def test_zwykla_wiadomosc_idzie_do_kamila(b, slowo):
    b.wyslij(aktywnosc(b.atrapa, "1", slowo))
    assert [z.tekst for z in b.zlecenia] == [slowo]


def test_powtorzone_zdarzenie_to_jedna_karta(b):
    a = aktywnosc(b.atrapa, "77", "biurko")
    b.wyslij(a)
    teams_biurko.zapomnij()  # także po restarcie
    b.wyslij(a)
    assert len(b.atrapa.karty()) == 1


def test_nowe_biurko_zdejmuje_przyciski_ze_starego(b):
    nowy_szkic(W_DM)
    k = otworz(b)
    stara = najnowsza(b)
    otworz(b)
    rozmowa, nr, a = b.atrapa.zmienione[-1]
    assert (rozmowa, nr) == (DM_ANI, stara) and stara != najnowsza(b)
    tresc = a["attachments"][0]["content"]
    assert "Nowsze Biurko jest niżej" in napis(tresc) and przyciski(tresc) == []
    # Teams nie zdążył zmienić starej karty, a ktoś w nią kliknął: działa raz, a karta mówi, gdzie jest nowa.
    r = kliknij(b, guzik(k, "Zatwierdź"), karta=stara)
    assert linie() == ["pierwsza linia"] and "Nowsze Biurko" in napis(r) and "Zrobione" in napis(r)
    ostatnie = {nr: a["attachments"][0]["content"] for _, nr, a in b.atrapa.zmienione}
    assert "Zatwierdź" not in tytuly(ostatnie[najnowsza(b)])


# --- prywatność ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("rodzaj", "rozmowa"), [("channel", f"{KANAL};messageid=1"), ("groupChat", "19:x@thread.v2")])
def test_na_kanale_i_w_czacie_grupowym_tylko_zdanie(b, rodzaj, rozmowa):
    nowy_szkic(W_DM, "tajna treść")
    a = aktywnosc(b.atrapa, "2", "biurko", rodzaj=rodzaj, rozmowa=rozmowa, wzmianka=True)
    assert b.wyslij(a) == b.wyslij(a) == "biurko"
    assert b.atrapa.karty() == [] and "tajna" not in napis(b.atrapa.wyslane)
    ((_, w),) = b.atrapa.wiadomosci()
    assert "tylko w rozmowie prywatnej" in w["text"] and b.zlecenia == []


def test_slowo_miedzy_ludzmi_na_kanale_nic_nie_wywoluje(b):
    b.wyslij(aktywnosc(b.atrapa, "3", "biurko", rodzaj="channel", rozmowa=f"{KANAL};messageid=1"))
    assert b.atrapa.wyslane == [] and b.zlecenia == []


@pytest.mark.parametrize("rodzaj", ["channel", "groupChat", "personal"])
def test_klikniecie_spoza_rozmowy_prywatnej_nic_nie_robi_i_nic_nie_pokazuje(b, rodzaj):
    id_ = nowy_szkic(W_DM, "tajna treść")
    g = guzik(otworz(b), "Zatwierdź")
    r = b.kliknij(g["verb"], g["data"], "9", rodzaj=rodzaj, rozmowa="19:x@thread.v2")
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "prywatnie" in r["value"]
    assert szkice.szkic(id_).stan == szkice.CZEKA and linie() == [] and b.atrapa.zmienione == []


def test_kazdy_widzi_tylko_swoje_a_cudzy_przycisk_nie_dziala(b):
    id_ = nowy_szkic(W_DM, "tajna treść")
    zl, rut = zlecenie("Sekretna oferta", "pracuje"), stale("Sekretny raport")
    k = otworz(b)
    kb = otworz(b, kto=BARTEK)
    assert "ajna" not in napis(kb) and "ekretn" not in napis(kb)
    assert naglowki(kb)[0] == "Od czego zaczniemy?" and "koncie AI Ania Nowak" in napis(kb)
    for tytul in ("Zatwierdź", "Odrzuć", "Popraw", "Zatrzymaj", "Wstrzymaj"):
        r = kliknij(b, guzik(k, tytul), kto=BARTEK)
        assert "tajna" not in napis(r) and "ekretn" not in napis(r), tytul
    assert szkice.szkic(id_).stan == szkice.CZEKA and stan(zl) == "pracuje" and rutyny.jedna(rut)["aktywna"]
    assert {r for r, nr, _ in b.atrapa.zmienione} == {DM_BARTKA}


# --- zgoda ---------------------------------------------------------------------------------------------------------
def test_zatwierdz_robi_raz_zamyka_zwykla_karte_i_pokazuje_wynik(b):
    b.wyslij(aktywnosc(b.atrapa, "1001", "dopisz linię"))
    zwykla = b.atrapa.karty()[0][0]
    k = otworz(b)
    assert naglowki(k)[:2] == ["Twoje Biurko", "Czeka na Ciebie"] and "linia 1" in napis(k)
    r = kliknij(b, guzik(k, "Zatwierdź"))
    assert linie() == ["linia 1"] and "Zrobione" in napis(r["body"][0]) and "Zatwierdź" not in tytuly(r)
    zmienione = {nr: a["attachments"][0]["content"] for _, nr, a in b.atrapa.zmienione}
    assert przyciski(zmienione[zwykla]) == [] and "Zatwierdź" not in tytuly(zmienione[najnowsza(b)])
    r = kliknij(b, guzik(k, "Zatwierdź"))  # drugie kliknięcie w stary widok: wynik pierwszego zostaje
    assert linie() == ["linia 1"] and "Zrobione" in napis(r["body"][0])


def test_dwa_klikniecia_naraz_to_jedno_dzialanie(b):
    nowy_szkic(W_DM)
    g = guzik(otworz(b), "Zatwierdź")
    watki = [threading.Thread(target=kliknij, args=(b, g)) for _ in range(4)]
    for w in watki:
        w.start()
    for w in watki:
        w.join(10)
    assert linie() == ["pierwsza linia"]
    assert "Zrobione" in napis(b.atrapa.zmienione[-1][2]["attachments"][0]["content"]["body"][0])


@pytest.mark.parametrize("pierwsze_wygrywa", [True, False])
def test_wynik_dzialania_zostaje_bez_wzgledu_na_kolejnosc_klikniec(b, monkeypatch, pierwsze_wygrywa):
    """Drugie kliknięcie wchodzi, gdy pierwsze trwa. Odmowa („to już się wykonuje”) nie zasłania wyniku."""
    nowy_szkic(W_DM)
    g, prawdziwe, ile = guzik(otworz(b), "Zatwierdź"), szkice.zatwierdz, []

    def zatwierdz(*a, **k):
        ile.append(1)
        if len(ile) > 1:
            return prawdziwe(*a, **k)
        wynik = prawdziwe(*a, **k) if pierwsze_wygrywa else None
        drugie = threading.Thread(target=kliknij, args=(b, g))
        drugie.start()
        drugie.join(10)
        return wynik or prawdziwe(*a, **k)

    monkeypatch.setattr(szkice, "zatwierdz", zatwierdz)
    r = kliknij(b, g)
    assert len(ile) == 2 and linie() == ["pierwsza linia"] and "Zrobione" in napis(r["body"][0])
    assert "Zrobione" in napis(b.atrapa.zmienione[-1][2]["attachments"][0]["content"]["body"][0])


def test_odrzuc_niczego_nie_robi(b):
    id_ = nowy_szkic(W_DM)
    r = kliknij(b, guzik(otworz(b), "Odrzuć"))
    assert linie() == [] and szkice.szkic(id_).stan == szkice.ODRZUCONY and "Odrzucone" in napis(r["body"][0])


def test_popraw_otwiera_szkic_z_polem_a_tlo_nie_kasuje_wpisywanego_tekstu(b):
    id_ = nowy_szkic(W_DM)
    k = otworz(b)
    assert not any(str(x.get("type")).startswith("Input.") for x in chodz(k))
    k = kliknij(b, guzik(k, "Popraw"))
    assert any(x.get("id") == teams.POLE_UWAGI for x in k["body"])  # od razu, bez drugiego „Popraw”
    assert tytuly(k) == ["Wyślij poprawkę", "Wróć do Biurka"] and "pierwsza linia" in napis(k)
    ile = len(b.atrapa.zmienione)
    pusc_czas()
    zlecenie("Coś nowego w kolejce")
    assert teams_biurko.tik() == 1 and len(b.atrapa.zmienione) == ile
    r = kliknij(b, guzik(k, "Wyślij poprawkę"))
    assert "Napisz, co zmienić" in napis(r["body"][0]) and "Wyślij poprawkę" in tytuly(r)
    r = kliknij(b, guzik(k, "Wyślij poprawkę"), pola={teams.POLE_UWAGI: "rabat 15%"})
    assert "Do poprawy" in napis(r["body"][0]) and naglowki(r)[0] == "Twoje Biurko"
    assert szkice.szkic(id_).stan == szkice.ODRZUCONY and "rabat 15%" in b.zlecenia[-1].tekst
    assert "Coś nowego w kolejce" in napis(r)


def test_dlugiego_szkicu_nie_zatwierdza_sie_w_ciemno(b):
    p = szkice.Podglad("Dopisać linię", "początek " + "bardzo długa treść " * 60 + "KONIEC", "proba.txt")
    gdzie = szkice.Gdzie("wlasciciel", f"teams:{TENANT}", autor=ANIA)
    szkice.zapisz(gdzie, KTO_ANIA, "plik_dopisz", {"plik": "proba.txt", "linia": "koniec"}, p, W_DM)
    k = otworz(b)
    assert "KONIEC" not in napis(k) and not {"Zatwierdź", "Odrzuć", "Popraw"} & set(tytuly(k))
    k = kliknij(b, guzik(k, "Przeczytaj całość i zdecyduj"))
    assert "KONIEC" in napis(k) and linie() == []
    r = kliknij(b, guzik(k, "Zatwierdź"))
    assert "Zrobione" in napis(r["body"][0]) and linie() == ["koniec"] and "Wróć do Biurka" not in tytuly(r)


def test_porzucona_otwarta_sprawa_ustepuje_biurku(b):
    nowy_szkic(W_DM)
    k = kliknij(b, guzik(otworz(b), "Popraw"))
    assert naglowki(kliknij(b, guzik(k, "Wróć do Biurka")))[0] == "Twoje Biurko"
    kliknij(b, guzik(otworz(b), "Popraw"))
    teams_biurko._osoba(TENANT, ANIA).czytany_do = -1e9
    pusc_czas()
    zlecenie("Nowe")
    teams_biurko.tik()
    assert "Nowe" in napis(b.atrapa.zmienione[-1][2])


@pytest.mark.parametrize(("napis_", "klucz"), [("Zatwierdź całe zadanie", "cale"), ("Tylko ten raz", "raz")])
def test_karta_z_wyborem_ma_te_same_mozliwosci(b, napis_, klucz):
    """Zgoda na całe zadanie albo tylko ten raz: wybór z Biurka dochodzi do tej samej zgody co ze zwykłej karty."""
    wybory = (("cale", "Zatwierdź całe zadanie"), ("raz", "Tylko ten raz"))
    p = szkice.Podglad("Dopisać linię", "linia", "proba.txt", wybory=wybory)
    gdzie = szkice.Gdzie("wlasciciel", f"teams:{TENANT}", autor=ANIA)
    id_ = szkice.zapisz(gdzie, KTO_ANIA, "plik_dopisz", {"plik": "proba.txt", "linia": "linia"}, p, W_DM).id
    k = otworz(b)
    assert tytuly(k)[:3] == ["Zatwierdź całe zadanie", "Tylko ten raz", "Odrzuć"]
    kliknij(b, guzik(k, napis_))
    sz = szkice.szkic(id_)
    assert sz.stan == szkice.WYKONANY and sz.argumenty[szkice.WYBOR] == klucz and linie() == ["linia"]


def test_dlugie_wykonanie_konczy_sie_zmiana_biurka(b, monkeypatch):
    nowy_szkic(W_DM)
    monkeypatch.setattr(teams, "CZAS_ODPOWIEDZI_S", 0.05)
    puszczam, prawdziwe = threading.Event(), szkice.zatwierdz

    def wolno(*a, **k):
        puszczam.wait(5)
        return prawdziwe(*a, **k)

    monkeypatch.setattr(szkice, "zatwierdz", wolno)
    g = guzik(otworz(b), "Zatwierdź")
    r = kliknij(b, g)
    assert "Zrobione" not in napis(r["body"][0])
    puszczam.set()
    koniec = time.monotonic() + 5
    while time.monotonic() < koniec and "Zrobione" not in napis([a for _, _, a in b.atrapa.zmienione][-1:]):
        time.sleep(0.02)
    ostatnia = [a for _, nr, a in b.atrapa.zmienione if nr == najnowsza(b)][-1]["attachments"][0]["content"]
    assert "Zrobione" in napis(ostatnia["body"][0]) and linie() == ["pierwsza linia"]


# --- pytania i pomoc -----------------------------------------------------------------------------------------------
def test_pytanie_ma_odpowiedzi_na_biurku(b):
    a = ankieta(2)
    k = otworz(b)
    assert tytuly(k)[:5] == ["Listopad", "Cały rok", "Nie wiem", "Zdecyduj sam", "Odpowiedz własnymi słowami"]
    r = kliknij(b, guzik(k, "Listopad"))
    assert a.odpowiedzi == ["Listopad"] and "Za jaki okres 2?" in napis(r)
    r = kliknij(b, guzik(k, "Cały rok"))  # drugie kliknięcie w stary widok nie odpowiada na następne pytanie
    assert a.odpowiedzi == ["Listopad"]
    k = kliknij(b, guzik(r, "Odpowiedz własnymi słowami"))
    r = kliknij(b, guzik(k, "Wyślij odpowiedź"), pola={teams.POLE_ODPOWIEDZI: "od marca do maja"})
    assert a.odpowiedzi == ["Listopad", "od marca do maja"] and a.stan == pytania.GOTOWE
    assert "mam odpowiedzi" in napis(r["body"][0]) and "**" not in napis(r["body"][0])


def test_prosba_o_pomoc_zamyka_sie_z_biurka(b):
    p = uwaga.mozliwosc("Zaloguj się do banku", "Potrzebuję kodu z telefonu.", KTO_ANIA, ANIA)
    p.miejsce, p.wiadomosc = W_DM, "778"
    k = otworz(b)
    assert "Zaloguj się do banku" in napis(k)
    kliknij(b, guzik(k, "Gotowe"))
    assert p.stan == uwaga.ZROBIONE and "Gotowe" not in tytuly(otworz(b))


# --- praca, stałe zadania, wyniki -----------------------------------------------------------------------------------
def test_praca_kolejka_i_zatrzymaj(b):
    x, y = zlecenie("Zrób zestawienie faktur", "pracuje"), zlecenie("Napisz ofertę", watek="502")
    k = otworz(b)
    assert "Teraz robię" in naglowki(k) and "czeka w kolejce" in napis(k) and "pracuję od" in napis(k)
    r = kliknij(b, guzik(k, "Zatrzymaj", 1))
    assert stan(y) == "zatrzymane" and stan(x) == "pracuje" and "Napisz ofertę" not in napis(r["body"][1:])
    pierwsza = napis(r["body"][0])
    assert napis(kliknij(b, guzik(k, "Zatrzymaj", 1))["body"][0]) == pierwsza


def test_przerwane_wraca_do_pracy(b):
    id_ = zlecenie("Zrób raport", "przerwane")
    r = kliknij(b, guzik(otworz(b), "Dokończ"))
    assert stan(id_) == "czeka" and "Dokończ" not in tytuly(r)


def test_nazwa_kanalu_zamiast_kodu_i_bez_nazwy_narzedzia(b, monkeypatch):
    monkeypatch.setattr(slack_wpis, "_nazwy", {"C0123ABCD": "social"})
    tytul = "Wyślij na kanał <#C0123ABCD> (slack_napisz) plan"
    for i, st in enumerate(("pracuje", "przerwane", "gotowe")):
        zlecenie(tytul, st, watek=f"50{i + 1}")
    stale(nazwa=tytul)
    x = napis(otworz(b))
    assert x.count("Wyślij na kanał #social plan") == 4 and "slack_napisz" not in x and "C0123ABCD" not in x


def test_stale_zadanie_wstrzymuje_sie_i_wznawia(b, monkeypatch):
    id_ = stale()
    r = kliknij(b, guzik(otworz(b), "Wstrzymaj"))
    assert not rutyny.jedna(id_)["aktywna"] and "Wstrzymałem „Raport sprzedaży”" in napis(r["body"][0])
    assert "Usuń" not in tytuly(r)
    r = kliknij(b, guzik(r, "Wznów"))
    assert rutyny.jedna(id_)["aktywna"]

    def minelo(*_a):
        raise ValueError(rutyny.MINELO)

    monkeypatch.setitem(teams_rutyn._ZMIANY, teams_rutyn.WZNOW, (minelo, "x"))
    r = teams_rutyn.klik({"id": id_, "akcja": teams_rutyn.WZNOW}, KTO_ANIA)
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "ustaw nowy" in r["value"]


def test_dzisiejszy_wynik_z_plikiem_bez_wczorajszego(b):
    from openkamil.pliki_oddane import _korzen, oddane

    zlecenie("Zrób tabelę faktur", "gotowe", watek="501")
    stary = zlecenie("Stara sprawa", "gotowe", watek="500")
    with sesja() as s:
        s.get(ZlecenieWKolejce, stary).zakonczono = datetime.now(UTC) - timedelta(days=2)
    f = _korzen() / "z1" / "faktury.xlsx"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    oddane(Miejsce("teams", TENANT, DM_ANI, "501"), [f])
    k = napis(otworz(b))
    assert "Dzisiaj gotowe" in k and "Zrób tabelę faktur" in k and "faktury.xlsx" in k and "Stara sprawa" not in k


# --- gotowe zadania --------------------------------------------------------------------------------------------------
def test_zlec_rusza_raz_w_rozmowie_prywatnej(b):
    b.odpowiedz = lambda z: "Gotowe."
    k = otworz(b)
    g = guzik(k, "Zleć")
    r = kliknij(b, g)
    assert "Zlecone: „" in napis(r["body"][0]) and len(b.zlecenia) == 1
    assert "już zlecone" in napis(kliknij(b, g)["body"][0]) and len(b.zlecenia) == 1
    z = b.zlecenia[0]
    assert z.miejsce.rozmowa == DM_ANI and z.zlecajacy == ANIA and z.prywatna
    assert [r for r, a in b.atrapa.wiadomosci() if "Twoje zlecenie" in a.get("text", "")] == [DM_ANI]


def test_nieudane_zlecenie_mowi_co_dalej_i_mozna_powtorzyc(b, monkeypatch):
    b.odpowiedz = lambda z: "Gotowe."
    g = guzik(otworz(b), "Zleć")
    with monkeypatch.context() as m:
        m.setattr(b.kanal, "napisz", lambda *_: (_ for _ in ()).throw(OSError("sieć")))
        assert "Teams teraz nie odpowiada" in napis(kliknij(b, g)["body"][0])
    assert b.zlecenia == []
    assert "Zlecone" in napis(kliknij(b, g)["body"][0]) and len(b.zlecenia) == 1


def test_zadanie_ktorego_juz_nie_ma(b):
    g = guzik(otworz(b), "Zleć")
    assert "nie ma na liście" in napis(kliknij(b, {**g, "data": {**g["data"], "id": "x"}})["body"][0])


# --- inna osoba bez konta AI -------------------------------------------------------------------------------------------
def test_osoba_bez_konta_widzi_swoja_prosbe_i_kto_decyduje(b):
    zespol.zespol().zapamietaj_nazwe("teams", TENANT, BARTEK, "Bartek Lis")
    zespol.zespol().zapamietaj_nazwe("teams", TENANT, ANIA, "Ania Nowak")
    m = Miejsce("teams", TENANT, DM_BARTKA, "900")
    przekaz(Zlecenie(m, BARTEK, "Zrób mi ofertę", (), prywatna=True), ANIA, "Bartek Lis")
    k = otworz(b, kto=BARTEK)
    assert "Zrób mi ofertę" in napis(k) and "decyduje Ania Nowak" in napis(k) and "Zatwierdź" not in tytuly(k)
    assert "Zrób mi ofertę" in napis(otworz(b))  # właściciel ma ją do decyzji


# --- odświeżanie, restart, awarie -----------------------------------------------------------------------------------
def test_tlo_zmienia_karte_tylko_gdy_cos_sie_zmienilo_takze_po_restarcie(b):
    otworz(b)
    nr = najnowsza(b)
    pusc_czas()
    teams_biurko.tik()
    assert b.atrapa.zmienione == []
    teams_biurko.zapomnij()
    id_ = nowy_szkic(W_DM)
    assert teams_biurko.tik() == 1 and najnowsza(b) == nr
    assert [(r, n) for r, n, _ in b.atrapa.zmienione] == [(DM_ANI, nr)]
    szkice.odrzuc(id_, KTO_ANIA)  # decyzja w aplikacji
    pusc_czas()
    teams_biurko.tik()
    assert "Zatwierdź" not in tytuly(b.atrapa.zmienione[-1][2]["attachments"][0]["content"])
    assert teams_biurko.tik() == 0  # nie częściej niż co kilka sekund


def test_teams_sam_prosi_o_swiezy_widok_bez_zmiany_wiadomosci(b):
    k = otworz(b)
    nowy_szkic(W_DM)
    r = kliknij(b, k["refresh"]["action"])
    assert "Zatwierdź" in tytuly(r) and b.atrapa.zmienione == []


def test_dawno_nieogladane_biurko_czeka_na_otwarcie(b):
    k = otworz(b)
    o = teams_biurko._osoba(TENANT, ANIA)
    o.otwarto = time.time() - teams_biurko.OTWARTE_S - 1
    nowy_szkic(W_DM)
    pusc_czas()
    assert teams_biurko.tik() == 0
    kliknij(b, k["refresh"]["action"])
    pusc_czas()
    assert teams_biurko.tik() == 1


@pytest.mark.parametrize(("kod", "zostaje"), [(404, False), (403, False), (429, True), (502, True)])
def test_odmowa_teams(b, monkeypatch, kod, zostaje):
    otworz(b)
    nowy_szkic(W_DM)
    pusc_czas()
    with monkeypatch.context() as m:
        m.setattr(b.kanal, "zmien_karte", lambda *_: (_ for _ in ()).throw(BladTeams(kod)))
        assert teams_biurko.tik() == 1
    assert bool(najnowsza(b)) is zostaje
    assert teams_biurko.tik() == 0  # przerwa albo koniec
    pusc_czas()
    assert teams_biurko.tik() == (1 if zostaje else 0) and bool(b.atrapa.zmienione) is zostaje
    otworz(b)  # polecenie zawsze przywraca Biurko


def test_zerwane_polaczenie_przy_kliknieciu_nie_cofa_decyzji(b, monkeypatch):
    nowy_szkic(W_DM)
    g = guzik(otworz(b), "Zatwierdź")
    monkeypatch.setattr(b.kanal, "zmien_karte", lambda *_: (_ for _ in ()).throw(OSError("sieć")))
    assert "Zrobione" in napis(kliknij(b, g)["body"][0]) and linie() == ["pierwsza linia"]


def test_nieudane_otwarcie_mowi_co_zrobic(b, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(b.kanal, "_wyslij_karte", lambda *_: (_ for _ in ()).throw(BladTeams(413)))
        b.wyslij(aktywnosc(b.atrapa, "60", "biurko"))
    assert "jeszcze raz za chwilę" in b.atrapa.wiadomosci()[-1][1]["text"]
    otworz(b)


def test_zapis_miesci_sie_w_bazie(b):
    dluga = "29:" + "x" * 120
    o = teams_biurko._osoba("0" * 36, dluga)
    o.nr, o.prosba, o.skrot, o.strefa = "1" * 20, "2" * 20, "f" * 16, "America/Argentina/ComodRivadavia"
    teams_biurko._zapisz(o)
    with sesja() as s:
        m = s.get(Meta, o.klucz)
        assert len(m.klucz) <= 64 and len(m.wartosc) <= 512
    teams_biurko.zapomnij()
    assert teams_biurko._osoba("0" * 36, dluga).nr == "1" * 20


# --- rozmiar, język, strefa ------------------------------------------------------------------------------------------
def test_pelne_biurko_miesci_sie_w_limicie_teams(b):
    for i in range(9):
        nowy_szkic(W_DM, f"{i} " + "żółć " * 130)
        zlecenie(f"Zadanie {i} " + "ą" * 200, "pracuje" if i < 2 else "czeka", watek=str(600 + i))
        zlecenie(f"Wynik {i} " + "ą" * 200, "gotowe", watek=str(700 + i))
        stale(f"Raport {i} " + "ę" * 60)
    a = b.atrapa
    k = otworz(b)
    assert len(json.dumps(k, ensure_ascii=False).encode()) < 30_000 and "I jeszcze" in napis(k)
    assert "do zatwierdzenia" in napis(k) and a.karty()


def test_po_angielsku_bez_polskich_resztek(b):
    with sesja() as s:
        s.add(ZdarzenieRozmowy(kanal="teams", zespol=TENANT, rozmowa=DM_ANI, watek="1", wiadomosc="1", autor=ANIA,
                               rodzaj="wiadomosc", tekst="Please prepare the sales report for me", od_kamila=False))  # fmt: skip
    zlecenie("Prepare the offer", "pracuje")
    zlecenie("Finish the table", "przerwane", watek="503")
    zlecenie("Invoices", "gotowe", watek="504")
    stale("Sales")
    k = otworz(b, "desk")
    assert naglowki(k)[0] == "Your Desk" and "As of" in napis(k) and {"Stop", "Start", "Refresh"} <= set(tytuly(k))
    assert POLSKIE.findall(re.sub(r'"(verb|akcja)": "[^"]*"', "", napis(k))) == []
    r = kliknij(b, guzik(k, "Start"))
    assert "Started" in napis(r["body"][0])


@pytest.mark.parametrize(
    ("slowo", "locale", "strefa", "en"),
    [
        ("biurko", "pl-PL", "Europe/Warsaw", False),
        ("biurko", "en-US", "Europe/Warsaw", False),  # angielski Teams w Polsce
        ("biurko", "en-US", "America/New_York", True),
        ("desk", "pl-PL", "Europe/Warsaw", True),
    ],
)
def test_jezyk_nowej_osoby(b, slowo, locale, strefa, en):
    k = otworz(b, slowo, locale=locale, localTimezone=strefa)
    assert naglowki(k)[0] == ("Where shall we start?" if en else "Od czego zaczniemy?")
    assert teams_biurko._osoba(TENANT, ANIA).strefa == strefa


def test_nieznana_strefa_nie_psuje_biurka(b):
    otworz(b, localTimezone="Mars/Olympus")
    assert teams_biurko._osoba(TENANT, ANIA).strefa == teams_biurko.STREFA


# --- menu i powitanie -------------------------------------------------------------------------------------------------
def test_polecenie_w_menu_tylko_w_rozmowie_prywatnej():
    listy = teams_manifest.manifest("00000000-0000-0000-0000-000000000001")["bots"][0]["commandLists"]
    gdzie = {s: [c["title"] for c in x["commands"]] for x in listy for s in x["scopes"]}
    assert gdzie == {"personal": ["biurko", "pomoc"], "team": ["pomoc"], "groupChat": ["pomoc"]}


# --- wyłączone (nowosci.py, ten sam przełącznik co Biurko w Slacku) ---------------------------------------------------
def teksty(b: Teams) -> list[str]:
    return [a.get("text") or "" for _, a in b.atrapa.wiadomosci()]


@pytest.mark.parametrize(
    ("slowo", "pola", "poczatek"),
    [
        ("biurko", {}, "Biurko jest teraz wyłączone."),
        ("desk", {}, "The Desk is off right now."),
        ("biurko", {"locale": "en-US", "localTimezone": "America/New_York"}, "The Desk is off right now."),
    ],
)
def test_wylaczone_slowo_mowi_gdzie_wlaczyc_a_zlecenia_ida_dalej(b, slowo, pola, poczatek):
    nowosci.ustaw("biurko", False)
    a = aktywnosc(b.atrapa, "41", slowo, **pola)
    assert b.wyslij(a) == b.wyslij(a) == "biurko"  # Teams bywa, że ponawia zdarzenie
    (tekst,) = teksty(b)
    assert tekst.startswith(poczatek) and ("Nowości do wypróbowania" in tekst or "New features to try" in tekst)
    assert b.atrapa.karty() == [] and b.zlecenia == []
    b.wyslij(aktywnosc(b.atrapa, "42", "Przygotuj raport ze sprzedaży"))
    assert len(b.zlecenia) == 1


def test_wylaczone_na_kanale_nie_odsyla_do_rozmowy_prywatnej(b):
    nowosci.ustaw("biurko", False)
    b.wyslij(aktywnosc(b.atrapa, "43", "biurko", rodzaj="channel", rozmowa=KANAL, wzmianka=True))
    (tekst,) = teksty(b)
    assert "Biurko jest teraz wyłączone." in tekst and "prywatnie" not in tekst


def test_wylaczone_nic_nie_liczy_w_tle(b, monkeypatch):
    otworz(b)
    nowosci.ustaw("biurko", False)
    nowy_szkic(W_DM)
    pusc_czas()
    with monkeypatch.context() as m:
        for x in ("puls", "zbierz"):
            m.setattr(biurko, x, lambda *_: pytest.fail("wyłączone Biurko niczego nie liczy"))
        assert teams_biurko.tik() == 0
    assert b.atrapa.zmienione == []


def test_stara_karta_po_wylaczeniu_zalatwia_zgode_i_pytanie(b):
    nowy_szkic(W_DM)
    a = ankieta()
    k = otworz(b)
    nowosci.ustaw("biurko", False)
    r = kliknij(b, guzik(k, "Zatwierdź"))
    assert linie() == ["pierwsza linia"] and "Zrobione" in napis(r["body"][0])
    # Karta zostaje: druga sprawa dalej na niej czeka, a Teams nie prosi już sam o świeży widok.
    assert "Listopad" in tytuly(r) and "Biurko jest teraz wyłączone." in napis(r) and "refresh" not in r
    zapisana = b.atrapa.zmienione[-1][2]["attachments"][0]["content"]
    assert "Listopad" in tytuly(zapisana) and "refresh" not in zapisana
    r = kliknij(b, guzik(r, "Listopad"))
    assert a.odpowiedzi == ["Listopad"] and a.stan == pytania.GOTOWE and "mam odpowiedzi" in napis(r["body"][0])


def test_dlugie_wykonanie_po_wylaczeniu_oddaje_wynik_na_starej_karcie(b, monkeypatch):
    monkeypatch.setattr(teams, "CZAS_ODPOWIEDZI_S", 0.05)
    pusc, zatwierdz = threading.Event(), szkice.zatwierdz
    monkeypatch.setattr(szkice, "zatwierdz", lambda *a, **k: (pusc.wait(5), zatwierdz(*a, **k))[1])
    nowy_szkic(W_DM)
    k = otworz(b)
    nowosci.ustaw("biurko", False)
    kliknij(b, guzik(k, "Zatwierdź"))
    ile = len(b.atrapa.zmienione)
    pusc.set()
    koniec = time.monotonic() + 5
    while time.monotonic() < koniec and not any("Zrobione" in napis(x[2]) and "wyłączone" in napis(x[2])
                                                for x in b.atrapa.zmienione[ile:]):  # fmt: skip
        time.sleep(0.02)
    ostatnia = b.atrapa.zmienione[-1][2]["attachments"][0]["content"]
    assert linie() == ["pierwsza linia"] and "Zrobione" in napis(ostatnia)


def test_przelaczone_w_trakcie(b):
    nowosci.ustaw("biurko", False)
    b.wyslij(aktywnosc(b.atrapa, "44", "biurko"))
    nowosci.ustaw("biurko", True)
    k = otworz(b)
    nowosci.ustaw("biurko", False)
    kliknij(b, guzik(k, "Odśwież"))
    pusc_czas()
    assert teams_biurko.tik() == 0
    nowosci.ustaw("biurko", True)
    teams_biurko._osoba(TENANT, ANIA).zmieniono = -1e9  # minęło kilka sekund, a w sprawach nic się nie zmieniło
    assert teams_biurko.tik() == 1
    karta = b.atrapa.zmienione[-1][2]["attachments"][0]["content"]
    assert "wyłączone" not in napis(karta) and karta["refresh"]


@pytest.mark.parametrize("dziala", [True, False])
def test_powitanie_mowi_o_biurku_tylko_gdy_dziala(b, dziala):
    nowosci.ustaw("pierwsze_zadanie", False)  # zwykłe powitanie, bez trzech zadań (test_teams_start.py)
    nowosci.ustaw("biurko", dziala)
    b.wyslij(aktywnosc(b.atrapa, "45", "", typ="installationUpdate", action="add"))
    (tekst,) = teksty(b)
    assert ("„biurko”" in tekst) is dziala and "zapytam o zgodę." in tekst


@pytest.mark.parametrize("dziala", [True, False])
def test_powitanie_po_angielsku_podaje_angielskie_slowo_biurka(b, dziala):
    nowosci.ustaw("pierwsze_zadanie", False)  # zwykłe powitanie, bez trzech zadań (test_teams_start.py)
    nowosci.ustaw("biurko", dziala)
    w_usa = {"locale": "en-US", "localTimezone": "America/New_York"}
    b.wyslij(aktywnosc(b.atrapa, "46", "", typ="installationUpdate", action="add", **w_usa))
    (tekst,) = teksty(b)
    assert tekst.startswith("Hi, I’m Kamil") and ("“desk”" in tekst) is dziala and "zgod" not in tekst
