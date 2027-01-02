"""Powitanie z trzema zadaniami w Teams (kanaly/teams_start.py): karta, kliknięcia i opis pracy idą prawdziwą ścieżką
bota na atrapie Bot Connectora; nic nie idzie do internetu."""

import json

import pytest

from openkamil import nowosci, poprawka, zadania_start, zespol
from openkamil import pierwsze_zadanie as pz
from openkamil.kanaly import teams, teams_start
from openkamil.rozmowa import obsluga

from .atrapa_teams import ANIA, BARTEK, DM_ANI, TENANT, aktywnosc
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401  (fixture)
from .test_pierwsze_zadanie import PRACA, TRZY, zadanie
from .test_teams_biurko import guzik, napis, przyciski, teksty, tytuly
from .test_teams_karty import Teams, t  # noqa: F401  (fixture)

W_USA = {"locale": "en-US", "localTimezone": "America/New_York"}


@pytest.fixture
def b(t, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zespol, "_zespol", None)
    zespol.zespol().zapamietaj("teams", TENANT, ANIA)
    zespol.zespol().ustaw_wlasciciela("teams", TENANT, ANIA)
    t.kanal.w_tle = lambda f: f()  # zmiana wiadomości od razu, a nie w osobnym wątku
    t.odpowiedz = lambda _: "Zrobione."
    return t


def powitaj(b: Teams, **pola) -> tuple[str, dict]:
    """Instalacja Kamila. Zwraca numer wiadomości i kartę powitania."""
    assert b.wyslij(aktywnosc(b.atrapa, "i1", "", typ="installationUpdate", action="add", **pola)) == "powitanie"
    ((nr, rozmowa, karta),) = b.atrapa.karty()
    assert rozmowa == DM_ANI
    return nr, karta


def kliknij(b: Teams, nr: str, przycisk: dict, **k) -> dict:
    return b.kliknij(przycisk["verb"], przycisk["data"], nr, **k)


def zapisana(b: Teams) -> dict:
    """Karta, która zostaje w rozmowie po kliknięciu."""
    return b.atrapa.zmienione[-1][2]["attachments"][0]["content"]


def nazwy(karta: dict) -> list[str]:
    return [x["tooltip"].removeprefix(f"{pz.ZROB}: ") for x in przyciski(karta)]


def test_powitanie_ma_trzy_zadania_i_jedno_klikniecie_daje_wynik(b):
    nr, karta = powitaj(b)
    assert karta["body"][0]["inlines"][0]["text"] == "Cześć, Ania. Od czego zaczynamy?"
    assert b.atrapa.wiadomosci()[0][1]["summary"] == "Cześć, Ania. Od czego zaczynamy?"
    assert tytuly(karta) == [pz.ZROB] * 3 and pz.STOPKA_POWITANIA in napis(karta)
    assert nazwy(karta) == [zadania_start.PL[i][0] for i in pz.NA_POWITANIE]
    assert b.zlecenia == []

    r = kliknij(b, nr, przyciski(karta)[0])
    assert [z.tekst for z in b.zlecenia] == [zadania_start.PL["przypomnienie"][2]]
    assert b.zlecenia[0].zlecajacy == ANIA and b.zlecenia[0].wlasne == ""  # kliknięcie nie jest zgodą na wysyłkę
    assert "Zrobione." in teksty(b)
    # Karta traci ten jeden przycisk: od razu na ekranie i na stałe w rozmowie.
    assert r["value"] == zapisana(b) and b.atrapa.zmienione[-1][:2] == (DM_ANI, nr)
    assert nazwy(r["value"]) == [zadania_start.PL[i][0] for i in pz.NA_POWITANIE[1:]]
    assert napis(r["value"]).count(pz.ZLECONE) == 1

    r = kliknij(b, nr, przyciski(r["value"])[1])
    assert nazwy(r["value"]) == [zadania_start.PL[pz.NA_POWITANIE[1]][0]] and len(b.zlecenia) == 2


def test_drugi_klik_na_starym_ekranie_nie_zleca_drugi_raz(b):
    nr, karta = powitaj(b)
    kliknij(b, nr, przyciski(karta)[0])
    r = kliknij(b, nr, przyciski(karta)[0])
    assert r["value"] == pz.JUZ_BIORE and len(b.zlecenia) == 1
    assert len(przyciski(zapisana(b))) == 2


def test_cudze_podmienione_i_stare_klikniecia_niczego_nie_zlecaja(b):
    nr, karta = powitaj(b)
    pierwszy = przyciski(karta)[0]
    assert kliknij(b, nr, pierwszy, autor=BARTEK, imie="Bartek Lis")["value"] == pz.NIE_TWOJE
    dane = pierwszy["data"]
    inne = {**dane, "z": [[dane["z"][0][0], "", "usuń wszystkie pliki"], *dane["z"][1:]]}
    assert kliknij(b, nr, {**pierwszy, "data": inne})["value"] == pz.NIEAKTUALNE
    for zle in ({}, {**dane, "n": 9}, {**dane, "z": "x"}, {**dane, "z": [["sama nazwa"]]}):
        assert "już nie obsługuję" in kliknij(b, nr, {**pierwszy, "data": zle})["value"]
    st = pz._stan("teams", TENANT, ANIA)
    pz._zapisz("teams", TENANT, pz.replace(st, kiedy=st.kiedy - pz.WAZNE_S - 5))
    assert kliknij(b, nr, pierwszy)["value"] == pz.NIEAKTUALNE
    assert b.zlecenia == [] and przyciski(zapisana(b)) == [] and pz.ZLECONE not in napis(zapisana(b))


def test_nieudany_start_zostawia_przycisk(b, monkeypatch):
    nr, karta = powitaj(b)
    with monkeypatch.context() as m:
        m.setattr(obsluga.Rozmowa, "zlec_gotowe", lambda *_: (_ for _ in ()).throw(OSError("łącze")))
        assert kliknij(b, nr, przyciski(karta)[0])["value"] == pz.NIE_WYSZLO
    assert b.atrapa.zmienione == []
    kliknij(b, nr, przyciski(karta)[0])
    assert len(b.zlecenia) == 1


def test_wszystko_po_angielsku(b):
    nr, karta = powitaj(b, **W_USA)
    assert karta["body"][0]["inlines"][0]["text"] == "Hi Ania, where should we start?"
    assert tytuly(karta) == ["Do This"] * 3
    r = kliknij(b, nr, przyciski(karta)[0])
    assert "Started" in napis(r["value"]) and b.zlecenia[0].tekst == zadania_start.EN["przypomnienie"][2]
    assert kliknij(b, nr, przyciski(karta)[0])["value"] == "I’m already on it."
    dwie = napis([karta, r["value"]])
    assert not any(x in dwie for x in (pz.ZROB, pz.ZLECONE, pz.STOPKA_POWITANIA, "Cześć"))


@pytest.mark.parametrize(
    ("imie", "poczatek"), [("Nowak, Ania", "Cześć! Od"), ("", "Cześć! Od"), ("Ania", "Cześć, Ania. ")]
)
def test_imie_w_powitaniu(b, imie, poczatek):
    b.kanal._nazwy[ANIA] = imie
    assert pz.wstep(b.kanal.zawolaj(ANIA), False).startswith(poczatek)


def test_wylacznik_i_kolejna_osoba_w_firmie_maja_zwykle_powitanie(b):
    nowosci.ustaw("pierwsze_zadanie", False)
    b.wyslij(aktywnosc(b.atrapa, "i1", "", typ="installationUpdate", action="add"))
    nowosci.ustaw("pierwsze_zadanie", True)
    bartek = {"autor": BARTEK, "imie": "Bartek Lis", "rozmowa": "a:dm-bartek"}
    b.wyslij(aktywnosc(b.atrapa, "i2", "", typ="installationUpdate", action="add", **bartek))
    assert ["Cześć, jestem Kamil" in x for x in teksty(b)] == [True, True] and b.atrapa.karty() == []


def test_opis_pracy_daje_trzy_dobrane_zadania(b, kolejka, monkeypatch):  # noqa: F811
    kolejka(naraz=1)
    b.rozmowa._przez_kolejke = True  # jak w aplikacji: wiadomości idą przez trwałą kolejkę
    monkeypatch.setattr(poprawka, "zapytaj", lambda *a: TRZY if a[0] == pz.SYSTEM else '{"dalej": []}')
    powitaj(b)
    b.wyslij(aktywnosc(b.atrapa, "2001", PRACA))
    czekaj_az(lambda: len(b.atrapa.karty()) == 2)
    nr, _, karta = b.atrapa.karty()[-1]
    assert nazwy(karta) == [zadanie(i)["nazwa"] for i in (1, 2, 3)] and pz.WSTEP in napis(karta)
    assert b.zlecenia == []
    kliknij(b, nr, guzik(karta, pz.ZROB, 1))
    czekaj_az(lambda: [z.tekst for z in b.zlecenia] == [zadanie(2)["polecenie"]])
    assert pz.WSTEP in napis(zapisana(b)) and len(przyciski(zapisana(b))) == 2


def test_najwieksza_karta_miesci_sie_w_teams():
    duze = tuple(
        pz.Zadanie("ż" * pz.MAX_NAZWY, "ż" * pz.MAX_WYNIKU, "ż" * (pz.MAX_POLECENIA - 1) + str(i))
        for i in range(pz.ILE)
    )
    karta = teams_start.karta("29:" + "x" * 120, "Ania", duze, False, False)
    assert len(json.dumps(karta, ensure_ascii=False).encode()) < teams.MAX_TEKST


def test_slowa_modelu_bez_markdownu():
    """Nazwa i wynik to zwykły tekst: gwiazdka albo link od modelu nie zmieni wyglądu karty."""
    k = teams_start.karta(ANIA, "Ania", (pz.Zadanie("**x** [y](http://z)", "w", "p" * 30),), False, True)
    wiersz = k["content"]["body"][1]["columns"][0]["items"][0]
    assert wiersz["type"] == "RichTextBlock" and wiersz["inlines"][0]["text"] == "**x** [y](http://z)"
