"""Stałe zadanie innej osoby, do której nie da się pisać prywatnie: wynik czeka na nią w kolejce (kolejka.py), a
właściciel komputera nie widzi w aplikacji ani treści, ani nazwy zadania, ani plików, ani kart. Dwie osoby: Ola ma
Kamila na swoim komputerze, Ania jest z zespołu."""

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import dane_osoby, przechowywanie, zgody
from openkamil.db import sesja
from openkamil.db.modele import WiadomoscAplikacji, ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Odpowiedz, Rodzaj, Zdarzenie
from openkamil.rutyny import aplikacja
from tests.test_kolejka_trwala import czekaj_az
from tests.test_rutyny import START, KanalZRozmowa, rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

OLA, ANIA = "teams:T1:29:ola", "teams:T1:29:ania"
KANAL, DM = "19:kanal@thread", "a:dm-ani"
WYNIK = "Raport: 3 nowe faktury."
TAJNE = ("faktur", "PESEL", "wypłaty")


class Odmowa(Exception):
    kod = 403  # pewne „nie poszło”


class Teams(KanalZRozmowa):
    """Teams na niby: rozmowę prywatną ma dopiero z osobą, która napisała. `odmawia`: nie przyjmuje wiadomości."""

    nazwa = "teams"

    def __init__(self):
        super().__init__()
        self.dm: dict[str, str] = {}
        self.odmawia: set[str] = set()
        self.pliki: list[tuple[str, list[str]]] = []
        self.karty: list[tuple[str, int]] = []

    def rozmowa_prywatna(self, osoba):
        return self.dm.get(osoba)

    def napisz(self, rozmowa, tekst):
        if rozmowa in self.odmawia:
            raise Odmowa("chat not found")
        return super().napisz(rozmowa, tekst)

    def wyslij_pliki(self, miejsce, pliki):
        self.pliki.append((miejsce.rozmowa, [p.name for p in pliki]))

    def karta(self, miejsce, id_):
        self.karty.append((miejsce.rozmowa, id_))


@pytest.fixture
def teams(zegar, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda k: k == OLA)
    t = Teams()
    zegar.k.zarejestruj(Rozmowa(t, zegar.wykonawca))
    plik = tmp_path / "lista.txt"
    plik.write_text("faktury", encoding="utf-8")
    zegar.wykonawca.odpowiedz = Odpowiedz(WYNIK, szkice=(77,), pliki=(plik,))
    return t


def zaloz(rozmowa: str = KANAL) -> None:
    p = praca("codziennie o 9 wrzucaj tu raport", kto=ANIA, rozmowa=rozmowa, kanal="teams")
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc="r", nazwa="wypłaty")
    assert not blad, wynik


def restart(zegar, t: Teams) -> Rozmowa:  # noqa: F811
    zegar.uruchom()
    rozmowa = Rozmowa(t, zegar.wykonawca)
    zegar.k.zarejestruj(rozmowa)
    return rozmowa


def napisz_prywatnie(rozmowa: Rozmowa, zegar, nr: str) -> None:  # noqa: F811
    zegar.wykonawca.odpowiedz = "Cześć."
    rozmowa.kanal.dm["29:ania"] = DM
    z = Zdarzenie("teams", "T1", DM, nr, Rodzaj.WIADOMOSC, nr, autor="29:ania", tekst="hej", prywatna=True)
    rozmowa.przyjmij(z)


def wiersze() -> list[tuple[str, str]]:
    with sesja() as s:
        q = s.query(ZlecenieWKolejce).filter(ZlecenieWKolejce.zrodlo == "rutyna").order_by(ZlecenieWKolejce.id)
        return [(w.stan, w.dane) for w in q.all()]


def stany() -> list[str]:
    return [stan for stan, _ in wiersze()]


def minal_czas(zegar) -> None:  # noqa: F811
    """Przychodzi pora następnej próby oddania."""
    with sesja() as s:
        for w in s.query(ZlecenieWKolejce).filter(ZlecenieWKolejce.stan.in_(("oddaje", "czeka_na_osobe"))):
            w.nie_przed = datetime.now(UTC) - timedelta(seconds=1)
    with zegar.k._lock:  # noqa: SLF001
        zegar.k._lock.notify_all()  # noqa: SLF001


def w_aplikacji() -> list[str]:
    """Wszystko, co właściciel komputera ma w aplikacji, także pliki i karty."""
    with sesja() as s:
        return [
            " ".join(str(getattr(w, c.key)) for c in WiadomoscAplikacji.__table__.columns)
            for w in s.query(WiadomoscAplikacji).all()
        ]


def test_wlasciciel_nic_nie_widzi_a_osoba_dostaje_wszystko_raz_takze_po_restarcie(zegar, teams):  # noqa: F811
    zaloz()
    zgody.cofnij(rutyna(1).zgoda_id, ANIA)
    zegar.przewin(START + timedelta(days=2))  # dwa uruchomienia
    assert stany() == ["czeka_na_osobe"] * 2 and rutyna(1).bledy == 0
    (znak,) = aplikacja.nieodebrane()
    assert "czeka, aż napisze do mnie prywatnie (Teams)" in znak["tekst"] and znak["rutyna"] is None
    (caly,) = w_aplikacji()
    assert not any(x in caly for x in (*TAJNE, "lista.txt"))
    assert teams.nowe == [] and teams.pliki == [] and teams.karty == []

    rozmowa = restart(zegar, teams)
    minal_czas(zegar)  # nadal nie ma jak do niej pisać
    czekaj_az(lambda: stany() == ["czeka_na_osobe"] * 2)
    assert teams.nowe == []

    napisz_prywatnie(rozmowa, zegar, "m1")
    czekaj_az(lambda: stany() == ["gotowe"] * 2)
    zegar.spokoj()
    (tekst,) = teams.w_rozmowie(DM)
    assert tekst.count(WYNIK) >= 1 and "2" in tekst
    assert teams.pliki == [(DM, ["lista.txt"])] and teams.karty == [(DM, 77)]
    assert len(w_aplikacji()) == 1

    rozmowa = restart(zegar, teams)
    napisz_prywatnie(rozmowa, zegar, "m2")
    minal_czas(zegar)
    zegar.spokoj()
    assert teams.w_rozmowie(DM) == [tekst] and len(teams.pliki) == 1 and len(teams.karty) == 1


def test_wynik_wychodzi_sam_gdy_da_sie_juz_pisac_prywatnie(zegar, teams):  # noqa: F811
    zaloz()
    zgody.cofnij(rutyna(1).zgoda_id, ANIA)
    zegar.przewin(START + timedelta(days=1))
    teams.dm["29:ania"] = DM  # np. dodała Kamila do rozmów, nic jeszcze nie pisząc
    minal_czas(zegar)
    czekaj_az(lambda: stany() == ["gotowe"])
    zegar.spokoj()
    (tekst,) = teams.w_rozmowie(DM)
    assert WYNIK in tekst


def test_znak_tam_gdzie_wolno_pisac_bez_tresci_i_nazwy(zegar, teams, monkeypatch):  # noqa: F811
    """Zgoda na wpisy jest, ale nie obejmuje danych osobowych: wyniku kanał nie dostaje, sam znak tak, i to raz."""
    zaloz()
    zegar.wykonawca.odpowiedz = "Pracownik ma PESEL 90010112345."
    pracuj = type(zegar.wykonawca).__call__

    def spoza_kanalu(ja, zl):
        zl.sterowanie.pochodzenie = None  # nie wiadomo, skąd ta treść, więc kanał mógł jej nie widzieć
        return pracuj(ja, zl)

    monkeypatch.setattr(type(zegar.wykonawca), "__call__", spoza_kanalu)
    zegar.przewin(START + timedelta(days=2))
    assert stany() == ["czeka_na_osobe"] * 2
    (znak,) = teams.w_rozmowie(KANAL)
    assert "Napisz do mnie prywatnie" in znak and not any(x in znak for x in TAJNE)
    assert w_aplikacji() == []


def test_odmowa_komunikatora_nie_gubi_cudzego_wyniku(zegar, teams):  # noqa: F811
    """Rozmowa prywatna jest, ale komunikator jej nie przyjmuje (Telegram, Discord): wynik czeka, nie przepada."""
    teams.dm["29:ania"] = DM
    teams.odmawia = {DM}
    zaloz(rozmowa=DM)
    zegar.wykonawca.odpowiedz = WYNIK
    zegar.zegar.teraz = START + timedelta(hours=2)
    assert zegar.h.krok() == 1

    def ponawiaj() -> bool:
        minal_czas(zegar)
        return stany() == ["czeka_na_osobe"]

    czekaj_az(ponawiaj)
    assert not any(x in t for t in w_aplikacji() for x in TAJNE)
    teams.odmawia = set()
    napisz_prywatnie(restart(zegar, teams), zegar, "m1")
    czekaj_az(lambda: stany() == ["gotowe"])
    zegar.spokoj()
    assert len([t for t in teams.w_rozmowie(DM) if WYNIK in t]) == 1


def test_czekajacy_wynik_wygasa_i_znika_z_usun_moje_dane(zegar, teams):  # noqa: F811
    zaloz()
    zgody.cofnij(rutyna(1).zgoda_id, ANIA)
    zegar.przewin(START + timedelta(days=2))
    with sesja() as s:
        w = s.query(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id).first()
        w.utworzono = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=30)
    assert przechowywanie.porzadki(przenies=lambda m: True).zlecenia == 1
    assert stany() == ["czeka_na_osobe"]
    dane_osoby._usun_baze(dane_osoby.Ja(("wlasciciel", OLA), (("teams", "T1", "29:ola"),)), dane_osoby.Usuniete())  # noqa: SLF001
    assert stany() == []
