"""Teams na równi ze Slackiem: historia w bazie (przetrwa restart), rozmowa_szukaj, teams_napisz po zgodzie i karta
stałych zadań z przyciskami. Wszystko na atrapie Bot Connectora; nic nie idzie do internetu."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from openkamil import config, narzedzia, rutyny, szkice, zgoda
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import WiadomoscTeams
from openkamil.kanaly import teams, teams_historia, teams_szukaj
from openkamil.kanaly.teams import Konektor, TeamsKanal, obsluz, obsluz_akcje
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import Miejsce, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rutyny import teams_rutyn
from openkamil.rutyny.pora import CODZIENNIE, Pora

from .atrapa_teams import ANIA, BARTEK, DM_ANI, KANAL, TENANT, AtrapaTeams, aktywnosc, klik

KTO_ANIA = f"teams:{TENANT}:{ANIA}"
SPRZEDAZ = "19:sprzedaz@thread.tacv2"
ZARZAD = "19:zarzad@thread.tacv2"
DM_BARTKA = "a:dm-bartek"


class Teams:
    def __init__(self, atrapa: AtrapaTeams):
        self.atrapa = atrapa
        self.kanal = TeamsKanal(Konektor(emulator=True))
        self.zlecenia: list[Zlecenie] = []
        self.rozmowa = Rozmowa(self.kanal, self.wykonawca, uruchom=lambda f: f())

    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        return "Gotowe."

    def wyslij(self, a: dict) -> str:
        return obsluz(a, self.rozmowa, self.kanal)

    def kliknij(self, czasownik: str, dane: dict, karta: str, **k) -> dict:
        return obsluz_akcje(klik(self.atrapa, czasownik, dane, karta=karta, **k), self.rozmowa, self.kanal)


@pytest.fixture
def t():
    migruj()
    atrapa = AtrapaTeams()
    s = Teams(atrapa)
    teams.zarejestruj_kanal(s.kanal)
    yield s
    teams.zarejestruj_kanal(None)
    atrapa.shutdown()
    atrapa.server_close()


def na_kanale(t: Teams, id_: str, tekst: str, *, rozmowa: str = KANAL, watek: str | None = None, **k) -> str:
    r = f"{rozmowa};messageid={watek}" if watek else rozmowa
    return t.wyslij(aktywnosc(t.atrapa, id_, tekst, rodzaj="channel", rozmowa=r, **k))


def praca(rozmowa: str = KANAL, watek: str | None = "1700000000001", kto: str = KTO_ANIA):
    return narzedzia.otworz(
        Gdzie(WLASCICIEL, f"teams:{TENANT}", autor=kto.split(":", 2)[2]),
        kto=kto,
        miejsce=Miejsce("teams", TENANT, rozmowa, watek),
    )


# --- historia ----------------------------------------------------------------------------------------------------------
def test_historia_kanalu_przetrwa_restart(t):
    na_kanale(t, "5001", "klient Nowak chce ofertę do piątku", autor=BARTEK, imie="Bartek Kowalski")
    na_kanale(t, "5002", "pomyłka", watek="5001", autor=BARTEK, imie="Bartek Kowalski")
    t.wyslij(
        {
            **aktywnosc(t.atrapa, "5002", "", rodzaj="channel", rozmowa=f"{KANAL};messageid=5001", autor=BARTEK),
            "type": "messageDelete",
        }
    )
    na_kanale(t, "5003", "dorzuć logo", watek="5001")
    nowy = TeamsKanal(Konektor(emulator=True))  # nowy proces: nic w pamięci
    k = nowy.kontekst(Miejsce("teams", TENANT, KANAL, "5001"), prywatna=False)
    assert [(w.autor, w.tekst) for w in k.watek if not w.usunieta] == [
        (BARTEK, "klient Nowak chce ofertę do piątku"),
        (ANIA, "dorzuć logo"),
    ]


def test_stare_wiadomosci_znikaja_po_okresie_z_ustawien(t, monkeypatch):
    na_kanale(t, "6001", "stara sprawa")
    na_kanale(t, "6002", "nowa sprawa")
    with sesja() as s:
        s.execute(
            update(WiadomoscTeams)
            .where(WiadomoscTeams.wiadomosc == "6001")
            .values(czas=datetime.now(UTC) - timedelta(days=8))
        )
    teams_historia.sprzatnij_teraz()  # domyślnie 30 dni: zostaje
    assert [z.tekst for z in teams_historia.rozmowa(KANAL)] == ["stara sprawa", "nowa sprawa"]
    monkeypatch.setenv("OPENKAMIL_PRZECHOWUJ_ROZMOWY_DNI", "0")  # 0: bez wygasania
    config.ustawienia.cache_clear()
    teams_historia.sprzatnij_teraz()
    assert len(teams_historia.rozmowa(KANAL)) == 2
    monkeypatch.setenv("OPENKAMIL_PRZECHOWUJ_ROZMOWY_DNI", "7")
    config.ustawienia.cache_clear()
    teams_historia.sprzatnij_teraz()
    assert [z.tekst for z in teams_historia.rozmowa(KANAL)] == ["nowa sprawa"]
    token, p = praca()
    try:
        szukaj, _ = narzedzia.wywolaj(p, "rozmowa_szukaj", {"dni": 90})
        assert "ostatnie 7 dni" in szukaj and "najwyżej z 7 dni" in szukaj
    finally:
        narzedzia.zamknij(token)
        monkeypatch.delenv("OPENKAMIL_PRZECHOWUJ_ROZMOWY_DNI")
        config.ustawienia.cache_clear()


def test_rozmowa_prywatna_nie_daje_tla_kanalu(t):
    na_kanale(t, "7001", "tajny plan", autor=BARTEK)
    t.wyslij(aktywnosc(t.atrapa, "7002", "co słychać?"))
    z = t.zlecenia[-1]
    assert z.prywatna and all("tajny" not in w.tekst for w in (*z.historia, *z.tlo))


# --- rozmowa_szukaj ----------------------------------------------------------------------------------------------------
def test_narzedzia_w_teams_bez_narzedzi_slacka(t):
    token, p = praca()
    try:
        nazwy = [n.nazwa for n in narzedzia._wszystkie() if n.dostepne(p)]
        assert "teams_napisz" in nazwy and "slack_napisz" not in nazwy
        assert nazwy.count("rozmowa_szukaj") == 1 and "postep" in nazwy and "pytania_zadaj" in nazwy
        assert narzedzia._po_nazwie("rozmowa_szukaj", p=p).kanal == "teams"
    finally:
        narzedzia.zamknij(token)


def test_szukaj_w_tej_rozmowie_i_w_watku(t):
    na_kanale(t, "8001", "klient Nowak: termin oferty przesunięty na wtorek", autor=BARTEK, imie="Bartek Kowalski")
    na_kanale(t, "8002", "ok, dam znać księgowej", watek="8001")
    na_kanale(t, "8003", "obiad o 13?", autor=BARTEK, imie="Bartek Kowalski")
    token, p = praca()
    try:
        tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"czego": "Nowak termin"})
        assert not blad and "przesunięty na wtorek" in tekst and "Bartek Kowalski" in tekst and "obiad" not in tekst
        assert "wątek 8001" in tekst
        caly, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"watek": "8001"})
        assert not blad and "przesunięty" in caly and "dam znać księgowej" in caly
    finally:
        narzedzia.zamknij(token)


def test_inna_rozmowa_tylko_gdy_zlecajacy_tam_pisal(t):
    na_kanale(t, "9001", "budżet na reklamy: 20 tys.", rozmowa=SPRZEDAZ)  # Ania tu pisała
    na_kanale(t, "9002", "pensje zarządu", rozmowa=ZARZAD, autor=BARTEK)  # Ania nie
    token, p = praca()
    try:
        lista, _ = narzedzia.wywolaj(p, "rozmowa_szukaj", {"kanal": "wszystkie", "czego": "budżet"})
        assert "20 tys." not in lista and "pensje" not in lista  # na kanale czytają inni: kanał trzeba wskazać
        znak = teams_historia.kod(SPRZEDAZ)
        assert f"[{znak}]" in lista
        jedna, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"kanal": znak})
        assert not blad and "20 tys." in jedna
        obca, _ = narzedzia.wywolaj(p, "rozmowa_szukaj", {"kanal": teams_historia.kod(ZARZAD)})
        assert "pensje" not in obca and "Nie znam rozmowy" in obca and znak in obca  # podpowiada, gdzie wolno
    finally:
        narzedzia.zamknij(token)


def test_szukanie_mowi_ile_pominelo_i_ze_watek_jest_caly(t, monkeypatch):
    monkeypatch.setattr(teams_szukaj, "MAX_WIADOMOSCI", 2)
    monkeypatch.setattr(teams_szukaj, "MAX_W_WATKU", 2)
    na_kanale(t, "9001", "dostawa palet")
    for i in range(3):
        na_kanale(t, f"901{i}", f"dostawa {i}", watek="9001")
    token, p = praca()
    try:
        t1, _ = narzedzia.wywolaj(p, "rozmowa_szukaj", {"czego": "dostawa"})
        assert "pokazuję 2 z 4" in t1
        t2, _ = narzedzia.wywolaj(p, "rozmowa_szukaj", {"watek": "9001", "czego": "palet"})
        assert "4 wiadomości, pokazuję ostatnie 2" in t2 and "bez wybierania po czego" in t2
        t3, _ = narzedzia.wywolaj(p, "rozmowa_szukaj", {"watek": "9001"})
        assert "bez wybierania" not in t3
    finally:
        narzedzia.zamknij(token)


def test_pliki_z_kanalu_to_nazwy_i_uczciwa_podpowiedz(t):
    plik = {
        "contentType": "reference",
        "contentUrl": "https://firma.sharepoint.com/sites/x/Shared%20Documents/oferta.docx",
        "name": "oferta.docx",
    }
    na_kanale(t, "9101", "oferta w załączniku", attachments=[plik])
    token, p = praca()
    try:
        tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", {"czego": "oferta"})
        assert not blad and "oferta.docx" in tekst and teams_szukaj.PLIKI_KANALU in tekst
    finally:
        narzedzia.zamknij(token)


# --- teams_napisz ------------------------------------------------------------------------------------------------------
def test_wpis_na_innym_kanale_po_zgodzie(t):
    na_kanale(t, "9201", "tu omawiamy sprzedaż", rozmowa=SPRZEDAZ)
    token, p = praca()
    try:
        wynik, blad = narzedzia.wywolaj(
            p, "teams_napisz", {"kanal": teams_historia.kod(SPRZEDAZ), "tekst": "Raport tygodniowy gotowy."}
        )
        assert not blad and t.atrapa.wiadomosci() == []  # najpierw szkic, nic nie poszło
        (id_,) = p.szkice
        assert szkice.szkic(id_).tytul.startswith("Napisać w Teams:")
    finally:
        narzedzia.zamknij(token)
    r = szkice.zatwierdz(id_, KTO_ANIA)
    assert r.ok, r.tekst
    ((rozmowa, a),) = t.atrapa.wiadomosci()
    assert rozmowa == SPRZEDAZ and "Raport tygodniowy gotowy." in a["text"]  # nowy post, nie odpowiedź w wątku


def test_wiadomosc_prywatna_do_osoby_ktora_pisala_do_kamila(t):
    t.wyslij(aktywnosc(t.atrapa, "9301", "cześć", autor=BARTEK, imie="Bartek Kowalski", rozmowa=DM_BARTKA))
    t.atrapa.wyslane.clear()
    token, p = praca()
    try:
        _, blad = narzedzia.wywolaj(p, "teams_napisz", {"osoba": "Bartek Kowalski", "tekst": "Spotkanie o 10."})
        assert not blad
        (id_,) = p.szkice
        assert "odbiorca: Bartek Kowalski" in szkice.szkic(id_).tytul
        o = zgoda.opis(szkice.szkic(id_))
        assert (o.komu, o.gdzie) == ("Bartek Kowalski", "Microsoft Teams, jako wpis Kamila")
    finally:
        narzedzia.zamknij(token)
    assert szkice.zatwierdz(id_, KTO_ANIA).ok
    assert [(r, a["text"]) for r, a in t.atrapa.wiadomosci()] == [(DM_BARTKA, "Spotkanie o 10.")]


def test_nieznany_cel_mowi_co_dalej(t):
    na_kanale(t, "9401", "x", rozmowa=ZARZAD, autor=BARTEK)
    token, p = praca()
    try:
        tekst, blad = narzedzia.wywolaj(p, "teams_napisz", {"osoba": "Celina", "tekst": "hej"})
        assert blad and "Celina" in tekst
        tekst, blad = narzedzia.wywolaj(p, "teams_napisz", {"kanal": teams_historia.kod(ZARZAD), "tekst": "hej"})
        assert blad and p.szkice == []  # na kanale, gdzie Ania nie pisała, Kamil nie pisze
    finally:
        narzedzia.zamknij(token)
    assert t.atrapa.wiadomosci() == []


def test_dlugie_identyfikatory_teams(t):
    dlugi = "a:1" + "x" * 120  # tak wyglądają rozmowy prywatne w prawdziwym Teams (ponad 64 znaki)
    osoba = "29:1" + "y" * 100
    t.wyslij(aktywnosc(t.atrapa, "9501", "zrób listę", autor=osoba, rozmowa=dlugi))
    assert t.zlecenia[-1].miejsce.rozmowa == dlugi
    assert [z.tekst for z in teams_historia.rozmowa(dlugi)] == ["zrób listę"]


# --- karta stałych zadań -----------------------------------------------------------------------------------------------
def zaloz(nazwa: str = "raport", kto: str = KTO_ANIA) -> int:
    return rutyny.zaloz(
        wlasciciel=kto.split(":", 2)[2],
        gdzie=rutyny.Gdzie("teams", TENANT, DM_ANI, True),
        tresc="wyślij mi raport z nowych faktur",
        pora=Pora(CODZIENNIE, 9),
        nazwa=nazwa,
        strefa="Europe/Warsaw",
    )


def akcje(karta: dict) -> list[dict]:
    wynik = []

    def zbierz(el):  # noqa: ANN001, ANN202
        if isinstance(el, dict):
            if el.get("type", "").startswith("Action."):
                wynik.append(el)
            for v in el.values():
                zbierz(v)
        elif isinstance(el, list):
            for v in el:
                zbierz(v)

    zbierz(karta)
    return wynik


def test_karta_rutyn_w_teams_i_przyciski_wlasciciela(t):
    id_ = zaloz()
    t.wyslij(aktywnosc(t.atrapa, "1", "pokaż moje stałe zadania"))  # Kamil zna adres rozmowy
    t.atrapa.wyslane.clear()
    nr = t.kanal.karta_rutyn(Miejsce("teams", TENANT, DM_ANI, "1"), rutyny.lista(KTO_ANIA))
    assert nr is not None
    ((_, _, karta),) = t.atrapa.karty()
    tytuly = [a["title"] for a in akcje(karta)]
    assert tytuly == ["Wstrzymaj", "Usuń", "Usuń na dobre"]  # Usuń najpierw pyta

    r = t.kliknij(teams.RUTYNA, {"id": id_, "akcja": teams_rutyn.WSTRZYMAJ}, karta=nr)
    assert rutyny.jedna(id_)["aktywna"] is False
    assert "Wstrzymałem" in str(r["value"]) and [a["title"] for a in akcje(r["value"])][0] == "Wznów"

    r = t.kliknij(teams.RUTYNA, {"id": id_, "akcja": teams_rutyn.USUN}, karta=nr)
    assert rutyny.jedna(id_) is None and "Nie masz już żadnych stałych zadań." in str(r["value"])


def test_cudze_klikniecie_w_karcie_rutyn(t):
    id_ = zaloz()
    r = t.kliknij(teams.RUTYNA, {"id": id_, "akcja": teams_rutyn.USUN}, karta="1", autor=BARTEK)
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "nie Twoje" in r["value"]
    assert rutyny.jedna(id_) is not None


def test_wlasny_wpis_da_sie_poprawic_i_usunac(t):
    na_kanale(t, "9501", "tu omawiamy sprzedaż", rozmowa=SPRZEDAZ)
    token, p = praca()
    try:
        cel = {"kanal": teams_historia.kod(SPRZEDAZ), "tekst": "Raport o 10."}
        assert not narzedzia.wywolaj(p, "teams_napisz", cel)[1]
        (id_,) = p.szkice
    finally:
        narzedzia.zamknij(token)
    assert szkice.zatwierdz(id_, KTO_ANIA).ok
    token, p = praca()
    try:
        p.slowa = ("popraw na 11",)
        wynik, blad = narzedzia.wywolaj(p, "wpis_popraw", {"tekst": "Raport o 11.", narzedzia.ZGODA: "popraw na 11"})
        assert not blad and "Poprawiłem wpis" in wynik, wynik
        p.slowa = ("usuń to",)
        wynik, blad = narzedzia.wywolaj(p, "wpis_usun", {narzedzia.ZGODA: "usuń to"})
        assert not blad and "Usunąłem wpis" in wynik, wynik
    finally:
        narzedzia.zamknij(token)
    ((rozmowa, nr, a),) = t.atrapa.zmienione
    assert rozmowa == SPRZEDAZ and "Raport o 11." in a["text"]
    assert t.atrapa.usuniete == [(SPRZEDAZ, nr)]
    assert len(t.atrapa.wiadomosci()) == 1
