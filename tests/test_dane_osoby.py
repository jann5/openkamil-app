"""„Usuń moje dane”, „Wyloguj” i profil konta: dane osoby znikają, wiedza zespołu zostaje."""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from openkamil import config, dane_osoby, decyzje, odpowiedz_plik, pamiec, rozmowy_aplikacji, szkice
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.db.modele import MiejsceTeams, ProwadzonyWatek, WiadomoscTeams, ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.db.polaczenie import sesja
from openkamil.kanaly import teams_historia
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from tests.system import tylko_wlasciciel

H = {"X-OpenKamil": "1"}
APLIKACJA = Gdzie(WLASCICIEL, None, autor="Ja", prywatna=True)
JA_W_SLACKU = Gdzie("slack:T1:UJA", "slack:T1", autor="UJA", prywatna=True)
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")


class Zespol:
    def osoby(self):
        return [
            {"id": "UJA", "kanal": "slack", "zespol": "T1", "rola": "wlasciciel"},
            {"id": "29:ja", "kanal": "teams", "zespol": "tenant-1", "rola": "wlasciciel"},
        ]


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    from openkamil import telefon

    config.ustawienia.cache_clear()
    monkeypatch.setattr(telefon, "_telefony", None)  # „Usuń moje dane” sięga też po powiadomienia telefonów
    migruj()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: Zespol())
    # Konta AI i połączenia mają własne testy; tutaj tylko sprawdzamy, że są wołane.
    wolane = []
    monkeypatch.setattr(dane_osoby, "_wyloguj_ai", lambda usun: (wolane.append(usun), (2, []))[1])
    monkeypatch.setattr(dane_osoby, "_odlacz_polaczenia", lambda u: wolane.append("polaczenia"))
    return wolane


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(dane_osoby.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)


def _wiadomosc(m: Miejsce, autor: str, nr: str, prowadzi: str | None = None) -> None:
    with sesja() as s:
        if prowadzi:
            dziennik.prowadz(s, m, prowadzi)
        dziennik.dopisz(
            s, Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, nr, autor, "tekst"), m.watek
        )


def test_konto_zapisuje_sie_na_komputerze_tylko_dla_wlasciciela(api):
    assert api.get("/ai/dane/konto").json() == {"imie": "", "email": "", "firma": ""}
    assert api.put("/ai/dane/konto", json={"imie": "  Ania ", "firma": "Piekarnia"}).json()["imie"] == "Ania"
    api.put("/ai/dane/konto", json={"email": "ania@przyklad.pl"})
    assert api.get("/ai/dane/konto").json() == {"imie": "Ania", "email": "ania@przyklad.pl", "firma": "Piekarnia"}
    plik = ustawienia().katalog_danych / "konto.json"
    tylko_wlasciciel(plik)
    assert api.get("/ai/dane/konto", headers={"Origin": "https://przyklad.pl"}).status_code == 403
    z_sieci = TestClient(api.app, base_url="http://localhost", client=("10.0.0.5", 1), headers=H)
    assert z_sieci.put("/ai/dane/konto", json={"imie": "X"}).status_code == 403
    bez_naglowka = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert bez_naglowka.post("/ai/dane/usun-moje", json={"potwierdzam": True}).status_code == 403


def test_wyloguj_wylogowuje_konta_ai_i_czysci_profil_a_pamiec_zostaje(api, baza):
    api.put("/ai/dane/konto", json={"imie": "Ania"})
    pamiec.zapisz_fakt(APLIKACJA, "Wolę krótkie odpowiedzi.", "osoba", rodzaj="preferencja")
    assert api.post("/ai/dane/wyloguj").json() == {"konta_ai": 2, "nie_udalo_sie": []}
    assert baza == [False]  # wylogowanie bez kasowania katalogu konta
    assert api.get("/ai/dane/konto").json()["imie"] == ""
    assert len(pamiec.fakty(APLIKACJA)) == 1


def test_usun_moje_dane_usuwa_prywatne_a_wiedza_zespolu_zostaje(api, baza):
    pamiec.zapisz_fakt(APLIKACJA, "Wolę krótkie odpowiedzi.", "osoba", rodzaj="preferencja")
    pamiec.zapisz_fakt(JA_W_SLACKU, "Mój numer szafki to 12.", "osoba")
    pamiec.zapisz_fakt(OLA, "Piekarnia Złoty Kłos płaci przelewem w 21 dni.", "zespol")
    pamiec.zapisz_fakt(Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True), "Ola lubi herbatę.", "osoba")
    pamiec.zapisz_procedure(APLIKACJA, "moj raport", "Krótko.", opis="gdy piszę raport", zakres="osoba")
    pamiec.zapisz_procedure(OLA, "raport tygodniowy", "Co piątek.", opis="w piątek", zakres="zespol")
    moj, oli = Miejsce("slack", "T1", "D1", "1.0"), Miejsce("slack", "T1", "C1", "2.0")
    _wiadomosc(moj, "UJA", "1.0", prowadzi="UJA")
    _wiadomosc(oli, "UOLA", "2.0", prowadzi="UOLA")
    _wiadomosc(oli, "UJA", "2.1")
    for czyja in ("wlasciciel", "slack:T1:UJA", "slack:T1:UOLA"):
        decyzje.zapisz(decyzje.Wpis(czyja, decyzje.WYSYLKA, "slack:T1:C1", decyzje.PYTAJ, udzielil=czyja))
    with sesja() as s:
        for stan in ("gotowe", "pracuje"):
            s.add(
                ZlecenieWKolejce(
                    stan=stan,
                    kanal="slack",
                    zespol="T1",
                    rozmowa="D1",
                    watek="1",
                    wiadomosc="1",
                    zlecajacy="UJA",
                    dane=json.dumps({}),
                )
            )
    korzen = ustawienia().katalog_danych
    for k in (
        "pliki/a",
        "pliki-usuniete/a",
        "poczta/wychodzace/a",
        "teams-pliki/a",
        "wyzwalacze/strony",
        "komputer/wlasne",
        "komputer/T1",
        "komputer/T1.0123abcd",
    ):
        (korzen / k).mkdir(parents=True)
        (korzen / k / "x.txt").write_text("x")
    (korzen / "pliki-zachowane.json").write_text('["pliki/a/x.txt"]')
    (korzen / "pliki-foldery.json").write_text('{"pliki": {"pliki/a/x.txt": "Umowy"}}')
    sejf = korzen.parent / "sejf.json"
    sejf.write_text("{}")
    api.put("/ai/dane/konto", json={"imie": "Ania"})
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaApi(id="z1", dane={"tytul": "Faktury", "msgs": []})])

    assert api.post("/ai/dane/usun-moje", json={"potwierdzam": False}).status_code == 400
    w = api.post("/ai/dane/usun-moje", json={"potwierdzam": True}).json()
    assert [d.kto for d in decyzje.czynne()] == ["slack:T1:UOLA"]

    assert (w["fakty"], w["instrukcje"], w["watki"], w["wiadomosci_w_rozmowach"], w["zlecenia"]) == (2, 1, 1, 1, 1)
    assert w["sejf"] is True and w["nie_udalo_sie"] == [] and baza == [True, "polaczenia"]
    assert w["rozmowy_w_aplikacji"] == 1 and rozmowy_aplikacji.lista() == []  # rozmowy z okna aplikacji też
    for ja in (APLIKACJA, JA_W_SLACKU):  # zostaje tylko wiedza zespołu
        assert {f.tekst for f in pamiec.fakty(ja)} <= {"Piekarnia Złoty Kłos płaci przelewem w 21 dni."}
    assert {f.tekst for f in pamiec.fakty(Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True))} == {
        "Piekarnia Złoty Kłos płaci przelewem w 21 dni.",
        "Ola lubi herbatę.",
    }
    assert [p.nazwa for p in pamiec.procedury(OLA)] == ["raport tygodniowy"]
    with sesja() as s:
        assert s.scalars(select(ZdarzenieRozmowy.autor)).all() == ["UOLA"]  # rozmowa Oli zostaje, bez moich słów
        assert s.scalars(select(ProwadzonyWatek.zlecajacy)).all() == ["UOLA"]
        assert s.scalars(select(ZlecenieWKolejce.stan)).all() == ["pracuje"]  # trwające kończy się samo
        assert s.scalar(select(func.count()).select_from(ZdarzenieRozmowy)) == 1
    assert not (korzen / "pliki-usuniete").exists() and not (korzen / "pliki-zachowane.json").exists()
    assert not (korzen / "pliki-foldery.json").exists()
    assert not (korzen / "pliki").exists() and not (korzen / "komputer" / "wlasne").exists()
    assert not (korzen / "poczta" / "wychodzace").exists() and not (korzen / "teams-pliki").exists()
    assert not (korzen / "wyzwalacze").exists()  # tekst stron, które kazałam obserwować
    assert not (korzen / "komputer" / "T1.0123abcd").exists()  # pliki z rozmowy prywatnej w Slacku
    assert (korzen / "komputer" / "T1" / "x.txt").exists()  # folder zespołu zostaje
    assert not sejf.exists() and api.get("/ai/dane/konto").json()["imie"] == ""


def test_usun_moje_dane_usuwa_subskrypcje_powiadomien_ale_nie_odlacza_telefonow(api, monkeypatch):
    from openkamil import telefon
    from tests.test_webpush import poprawna_subskrypcja

    monkeypatch.setattr(telefon.Telefony, "start", lambda self: None)
    t = telefon.telefony()
    urz = t.paruj("Telefon Ani")["id"]
    t._dane["urzadzenia"][urz]["push"] = {
        "endpoint": "https://fcm.googleapis.com/x",
        **poprawna_subskrypcja()[0]["keys"],
    }
    t._zapisz()
    w = api.post("/ai/dane/usun-moje", json={"potwierdzam": True}).json()
    assert w["powiadomienia"] == 1 and w["nie_udalo_sie"] == []
    plik = (ustawienia().katalog_danych / "telefon.json").read_text()
    assert "fcm.googleapis.com" not in plik and urz in plik  # telefon zostaje sparowany, adres powiadomień znika
    assert telefon.telefony().lista()[0]["powiadomienia"] is False


def test_usun_moje_dane_usuwa_odpowiedzi_zapisane_jako_plik(api):
    """„Zapisz jako” pod odpowiedzią w oknie: plik znika razem z rozmową, z której powstał."""
    pliki = [
        odpowiedz_plik.zapisz("z1", "# Oferta\n\n| Co | Ile |\n|---|---|\n| Stół | 2 |", r) for r in ("docx", "xlsx")
    ]
    assert all(p.is_file() for p in pliki)
    assert api.post("/ai/dane/usun-moje", json={"potwierdzam": True}).json()["pliki"] == 2
    assert not any(p.exists() or p.parent.exists() for p in pliki)


def test_przechowywanie_mowi_ile_dni_i_ze_pamiec_nie_wygasa(api):
    d = api.get("/ai/dane/przechowywanie").json()
    assert d["pamiec_wygasa"] is False and d["okresy"]["rozmowy_dni"] == 30 and d["okresy"]["zlecenia_dni"] == 7


def zapisz(zespol: str, rozmowa: str, nr: str, autor: str, rodzaj: str) -> None:
    teams_historia.zapisz(
        zespol=zespol, rozmowa=rozmowa, watek=nr, wiadomosc=nr, autor=autor, imie=None, tekst="tekst", rodzaj=rodzaj
    )


def test_usun_moje_dane_czysci_moja_historie_teams(api):
    assert ("teams", "tenant-1", "29:ja") in dane_osoby.ja().w_komunikatorach  # id osoby w Teams ma dwukropek
    kanal, moja, wspolny = "19:ogolny@thread.tacv2", "a:dm-ja", "19:czat@thread.v2"
    teams_historia.oznacz_miejsce(kanal, "tenant-1", teams_historia.KANAL, "Firma › Ogólny")
    teams_historia.nazwij_zespol("19:firma", "tenant-1", "Firma")
    teams_historia.oznacz_miejsce(wspolny, "tenant-1", teams_historia.CZAT, "Ja i Ola")
    for rozmowa, nr, autor, rodzaj in (
        (moja, "1", "29:ja", teams_historia.PRYWATNA),
        (kanal, "2", "29:ja", teams_historia.KANAL),
        (kanal, "3", "29:ola", teams_historia.KANAL),
        (wspolny, "4", "29:ja", teams_historia.CZAT),
    ):
        zapisz("tenant-1", rozmowa, nr, autor, rodzaj)
    zapisz("tenant-2", "a:inna-firma", "5", "29:ja", teams_historia.PRYWATNA)

    w = api.post("/ai/dane/usun-moje", json={"potwierdzam": True}).json()

    assert w["wiadomosci_teams"] == 3
    with sesja() as s:
        zostaly = s.execute(select(WiadomoscTeams.zespol, WiadomoscTeams.autor)).all()
        miejsca = set(s.scalars(select(MiejsceTeams.rozmowa)))
    assert sorted(zostaly) == [("tenant-1", "29:ola"), ("tenant-2", "29:ja")]  # cudze i z innej organizacji zostają
    assert kanal in miejsca and "team:19:firma" in miejsca  # kanał z wiadomością Oli i nazwa zespołu zostają
    assert moja not in miejsca and wspolny not in miejsca


@pytest.mark.tylko_sqlite
def test_usun_moje_dane_usuwa_tez_z_kopii_danych(api):
    from openkamil import kopia_danych

    pamiec.zapisz_fakt(APLIKACJA, "Sekret Zenona", "osoba")
    stara = kopia_danych.zrob()
    assert b"Zenona" in stara.read_bytes()
    assert dane_osoby.usun_moje_dane().nie_udalo_sie == []
    assert len(kopia_danych.kopie()) == 1 and b"Zenona" not in kopia_danych.kopie()[0].read_bytes()


def test_po_usun_moje_dane_stary_przycisk_nie_zatwierdza_nowej_karty(api):
    """Karty w Slacku zostają. Numer usuniętej karty nie może wrócić, bo dawny klik zgodziłby się na coś innego."""
    kto = "slack:T1:UJA"
    stara = szkice.zapisz(JA_W_SLACKU, kto, "poczta_wyslij", {"do": "a@b.pl"}, szkice.Podglad("Mail", "Treść"))
    assert api.post("/ai/dane/usun-moje", json={"potwierdzam": True}).json()["szkice"] == 1
    zostalo = szkice.szkic(stara.id)
    assert zostalo is not None and not (zostalo.kto or zostalo.podglad or zostalo.argumenty)
    nowa = szkice.zapisz(JA_W_SLACKU, kto, "poczta_wyslij", {"do": "c@d.pl"}, szkice.Podglad("Inny mail", "Inna"))
    assert nowa.id > stara.id
    assert szkice.zatwierdz(stara.id, kto).tekst == szkice.NIE_MA
    assert szkice.szkic(nowa.id).stan == szkice.CZEKA


@pytest.mark.parametrize("inni", [[], [{"id": "UOLA", "imie": "Ola"}]])
def test_usun_moje_dane_konczy_cudze_pytanie_tylko_gdy_nikt_nie_zostal(inni):
    """Pytanie, które inna osoba zadaje mnie (zbieranie.py)."""
    from datetime import timedelta

    from openkamil import zbieranie
    from openkamil.db.modele import Rutyna, Zbieranie
    from openkamil.rutyny import Gdzie as Dokad
    from openkamil.rutyny.pora import CODZIENNIE, POLSKA, Pora

    teraz = zbieranie._teraz()
    id_ = zbieranie.zaloz(
        kto="slack:T1:UEWA",
        pyta="slack:T1:UEWA",
        gdzie=Dokad("slack", "T1", "D_UEWA", True),
        pytanie="Co dziś robisz?",
        opcje=[],
        osoby=[{"id": "UJA", "imie": "Ja"}, *inni],
        pora=Pora(CODZIENNIE),
        strefa=POLSKA,
        start=teraz + timedelta(days=1),
        minuty=60,
        przypomnien=0,
        cel={},
        en=False,
    )
    dane_osoby.usun_moje_dane()
    with sesja() as s:
        z, r = s.scalars(select(Zbieranie)).one(), s.get(Rutyna, id_)
        assert json.loads(z.osoby) == inni and r.aktywna  # przy pustej liście zegar ma jeszcze o tym powiedzieć
        assert (z.start is not None) == bool(inni)
