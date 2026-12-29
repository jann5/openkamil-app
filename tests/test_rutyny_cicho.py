"""Stałe zadanie pamięta poprzednie uruchomienie i nie pisze do człowieka, gdy nie ma nic nowego."""

from __future__ import annotations

import json
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from openkamil import kolejka, narzedzia, oddawanie, rutyny, zakres
from openkamil import wykonawca as wyk
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa.model import Odpowiedz
from openkamil.rutyny import przebieg, zgody_rutyn
from openkamil.rutyny.pora import CO_MINUT, CODZIENNIE, JEDNORAZOWO, Pora
from tests.test_kolejka_trwala import czekaj_az
from tests.test_rutyny import KANAL_C, rutyna, swiat, zaloz  # noqa: F401
from tests.test_slad_pracy import Usluga

RANO = datetime(2026, 12, 16, 8, tzinfo=UTC)  # 9:00 w Warszawie


@pytest.fixture
def kamil(swiat, monkeypatch, tmp_path):  # noqa: F811
    """Prawdziwa droga od zegara do rozmowy; tylko model gra `praca(p, polecenie)`."""
    narzedzia.ustaw_adres("http://127.0.0.1:1")
    ocen = []
    monkeypatch.setattr(wyk.uczenie_koniec, "wlaczone", lambda: True)
    monkeypatch.setattr(wyk.uczenie_koniec, "warto_sprawdzic", lambda *a: ocen.append(a) or False)
    monkeypatch.setattr(wyk, "potrzebny_przeglad", lambda *a: False)
    monkeypatch.setattr(wyk.pamiec_wyciaganie, "warto", lambda *a: False)
    monkeypatch.setattr(wyk, "odnowa_limitu", lambda *a: None)
    swiat.polecenia, swiat.oceny = [], ocen

    def gra(praca):
        def tura(ad, acct, req, dostawca):  # noqa: ARG001
            swiat.polecenia.append(req.prompt)
            return wyk.Przebieg([praca(narzedzia._praca(req.mcp_token), req.prompt)], uzyl=True, sesja="s1")

        monkeypatch.setattr(wyk, "_przebieg", tura)

    def wykonawca(zl):
        w = wyk.wykonaj_tekst(
            f"{zl.tekst}\n\n[OpenKamil: {zl.nota}]",
            usluga=Usluga(tmp_path / "konto"),
            katalog_pracy=tmp_path / "praca",
            kto=f"slack:T1:{zl.zlecajacy}",
            miejsce=zl.miejsce,
            sterowanie=zl.sterowanie,
        )
        zl.sterowanie.wynik(w.ok, None if w.ok else w.tekst)
        return Odpowiedz(w.tekst, szkice=w.szkice, pliki=w.pliki) if w.szkice or w.pliki else w.tekst

    swiat.rozmowa.wykonawca = wykonawca
    swiat.gra = gra
    yield swiat
    narzedzia.ustaw_adres(None)


def zrob(p, nazwa, **a) -> tuple[str, bool]:
    return narzedzia.wywolaj(p, nazwa, a)


def dzien(kamil, n: int = 0) -> None:
    kamil.zegar.teraz = RANO + timedelta(days=n, seconds=5)
    kamil.krok()


def bez_nowosci(p, _):
    assert zrob(p, "rutyna_bez_wiadomosci", co_sprawdzone="Dwa ogłoszenia, oba znane.")[1] is False
    return "Koniec."


# --- cisza i pamięć ---------------------------------------------------------------------------------------------------
def test_nic_nowego_nie_pisze_a_nastepne_uruchomienie_wie_co_bylo(kamil):
    id_ = zaloz()

    def pierwszy(p, _):
        zrob(p, "rutyna_notatka", tekst="widziane: 101, 102")
        return "Dwa ogłoszenia: rower i sanki."

    kamil.gra(pierwszy)
    dzien(kamil)
    assert "Nie mam zapisanego poprzedniego uruchomienia" in kamil.polecenia[0]
    assert kamil.kanal.w_rozmowie("D1") == ["Dwa ogłoszenia: rower i sanki."]
    assert len(kamil.oceny) == 1

    kamil.gra(bez_nowosci)
    dzien(kamil, 1)
    assert "rower i sanki" in kamil.polecenia[1] and "widziane: 101, 102" in kamil.polecenia[1]
    assert f"{datetime.now():%d.%m.%Y}" in kamil.polecenia[1]
    assert len(kamil.kanal.nowe) == 1 and len(kamil.polecenia) == 2  # cisza i żadnej dodatkowej tury
    assert len(kamil.oceny) == 1
    r = rutyna(id_)
    assert (r.wynik, r.bledy, r.aktywna) == ("bez_zmian", 0, True)

    kamil.gra(lambda p, _: "Nowe ogłoszenie: narty.")
    dzien(kamil, 2)
    # Ostatni wysłany wynik i notatka zostają mimo cichego dnia, a cichy dzień też jest w poleceniu.
    assert "rower i sanki" in kamil.polecenia[2] and "widziane: 101" in kamil.polecenia[2]
    assert "oba znane" in kamil.polecenia[2]
    assert kamil.kanal.w_rozmowie("D1")[-1] == "Nowe ogłoszenie: narty." and rutyna(id_).wynik == "ok"

    kamil.gra(bez_nowosci)
    dzien(kamil, 3)
    assert "narty" in kamil.polecenia[3] and "rower i sanki" not in kamil.polecenia[3]
    assert "oba znane" not in kamil.polecenia[3]  # po wysłanym wyniku cichych dni już nie trzeba


def test_karta_po_ciszy_i_tak_dochodzi(kamil):
    zaloz()

    def praca(p, _):
        bez_nowosci(p, _)
        p.szkice.append(7)
        return "Przygotowałem szkic."

    kamil.gra(praca)
    dzien(kamil)
    assert kamil.kanal.w_rozmowie("D1") == ["Przygotowałem szkic."]


def test_pusta_odpowiedz_bez_narzedzia_to_nadal_blad(kamil):
    id_ = zaloz()
    kamil.gra(lambda p, _: "")
    dzien(kamil)
    assert "nie zwrócił odpowiedzi" in kamil.kanal.w_rozmowie("D1")[0]
    assert rutyna(id_).bledy == 1 and przebieg.odczytaj(id_) == {}


def test_uwagi_dochodza_mimo_ciszy_i_nie_zastepuja_wyniku(kamil):
    id_ = zaloz()
    przebieg.zapisz(id_, wynik="Stary wynik")
    kamil.gra(bez_nowosci)
    zwykly = kamil.rozmowa._przygotuj

    def z_uwaga(zl, *reszta):
        zl, katalog, postep = zwykly(zl, *reszta)
        return wyk.replace(zl, uwagi=("plik był za duży",)), katalog, postep

    kamil.rozmowa._przygotuj = z_uwaga
    dzien(kamil)
    assert "plik był za duży" in kamil.kanal.w_rozmowie("D1")[0]
    assert przebieg.odczytaj(id_)["wynik"] == "Stary wynik"


def test_wynik_ktory_nie_doszedl_to_porazka_i_nie_jest_znany(kamil, monkeypatch):
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0,))
    id_ = zaloz()
    kamil.gra(lambda p, _: "Nowe: narty.")
    dobry = kamil.kanal.napisz

    def odmowa(rozmowa, tekst):
        raise RuntimeError("channel_not_found")

    kamil.kanal.napisz = odmowa
    dzien(kamil)
    czekaj_az(lambda: rutyna(id_).wynik == "blad")
    assert (rutyna(id_).wynik, rutyna(id_).bledy) == ("blad", 1) and przebieg.odczytaj(id_) == {}
    kamil.kanal.napisz = dobry
    dzien(kamil, 1)
    assert kamil.kanal.w_rozmowie("D1") == ["Nowe: narty."] and rutyna(id_).bledy == 0


def bez_sieci(*_):
    raise urllib.error.URLError("nodename nor servname provided")


def stany_rutyny(id_) -> list[str]:
    with sesja() as s:
        return [z.stan for z in s.query(ZlecenieWKolejce).filter_by(rutyna_id=id_).order_by(ZlecenieWKolejce.id)]


def lacze_wraca(kamil, napisz) -> None:
    kamil.kanal.napisz = napisz
    with sesja() as s:
        s.query(ZlecenieWKolejce).update({"nie_przed": datetime.now(UTC) - timedelta(seconds=1)})


def test_wynik_bez_sieci_dochodzi_sam_a_praca_idzie_raz(kamil, monkeypatch):
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0,))
    monkeypatch.setattr(kolejka, "TIK", 0.02)
    id_ = zaloz()

    def praca(p, _):
        zrob(p, "rutyna_notatka", tekst="widziane: 7")
        return "Nowe: sanki."

    kamil.gra(praca)
    dobry, wyniki = kamil.kanal.napisz, []

    def zrywa(rozmowa, tekst):
        wyniki.append(rutyna(id_).wynik)
        return bez_sieci() if len(wyniki) < 5 else dobry(rozmowa, tekst)

    kamil.kanal.napisz = zrywa
    dzien(kamil)
    czekaj_az(lambda: rutyna(id_).wynik == "ok")
    assert len(wyniki) == 5 and "ok" not in wyniki  # „ok” dopiero, gdy doszło
    assert kamil.kanal.w_rozmowie("D1") == ["Nowe: sanki."] and len(kamil.polecenia) == 1
    zapis = przebieg.odczytaj(id_)
    assert zapis["wynik"] == "Nowe: sanki." and "widziane: 7" in str(zapis) and rutyna(id_).bledy == 0


def test_niedoreczony_wynik_nie_wstrzymuje_pracy_a_po_awarii_przychodzi_jedna_wiadomosc(kamil, monkeypatch):
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (3600,))
    id_, dobry = zaloz(), kamil.kanal.napisz
    kamil.gra(lambda p, _: f"Raport nr {len(kamil.polecenia)}.")
    kamil.kanal.napisz = bez_sieci
    for n in range(3):
        kamil.zegar.teraz = RANO + timedelta(days=n, seconds=5)
        kamil.h.krok()
        czekaj_az(lambda ile=n + 1: stany_rutyny(id_) == ["oddaje"] * ile)
    assert "Raport nr 2." in kamil.polecenia[2]  # porównuje z tym, co czeka, a nie z czymś starszym
    lacze_wraca(kamil, dobry)
    czekaj_az(lambda: stany_rutyny(id_) == ["gotowe"] * 3 and rutyna(id_).wynik == "ok")
    (tekst,) = kamil.kanal.w_rozmowie("D1")
    gdzie = [tekst.index(f"Raport nr {n}.") for n in (3, 2, 1)]
    assert gdzie == sorted(gdzie) and "nie mogłem ich wtedy wysłać: 3." in tekst


# --- pominięte pory i miejsce, do którego nie da się już pisać ------------------------------------------------------------
def o_dniu(kamil, n: int) -> None:
    kamil.zegar.teraz = RANO + timedelta(days=n, seconds=5)
    kamil.h.krok()


@pytest.mark.parametrize(
    "powod,zdanie",
    [
        (None, "(Pominięte pory tego zadania: 2, bo poprzednie uruchomienie jeszcze trwało.)"),
        ("limit", "(Pominięte pory tego zadania: 2, bo poprzednie uruchomienie czekało na konto AI.)"),
    ],
)
def test_osoba_czyta_ile_por_przepadlo_i_dlaczego(kamil, powod, zdanie):
    id_ = zaloz()
    kamil.gra(lambda p, _: "Raport.")
    kamil.k.zatrzymaj()
    o_dniu(kamil, 0)
    if powod:
        with sesja() as s:
            z = s.query(ZlecenieWKolejce).one()
            z.dane = json.dumps({**json.loads(z.dane), "powod_przerwania": powod})
    o_dniu(kamil, 1)
    o_dniu(kamil, 2)
    kamil.k.start()
    # Zapis do porównań powstaje chwilę po oznaczeniu zlecenia jako gotowe.
    czekaj_az(lambda: stany_rutyny(id_) == ["gotowe"] and "wynik" in przebieg.odczytaj(id_))
    assert kamil.kanal.w_rozmowie("D1") == [f"{zdanie}\n\nRaport."]
    assert przebieg.odczytaj(id_)["wynik"] == "Raport."  # do porównań idzie sam wynik
    dzien(kamil, 3)
    assert kamil.kanal.w_rozmowie("D1")[-1] == "Raport."  # powiedziane raz


def test_po_dniach_bez_komputera_jedno_uruchomienie_mowi_ile_przepadlo(kamil):
    zaloz()
    kamil.gra(lambda p, _: "Raport.")
    dzien(kamil, 3)
    (tekst,) = kamil.kanal.w_rozmowie("D1")
    assert tekst.startswith("(Spóźnione: zaplanowane na 16.12 9:00") and tekst.endswith("\n\nRaport.")
    assert "(Pominięte kolejne pory tego zadania: 3, bo nie mogłem wtedy pracować.)" in tekst


def test_zadanie_z_warunkiem_nie_mowi_o_pominietych(kamil, tmp_path):
    plik = tmp_path / "ceny.csv"
    plik.write_text("a")
    zaloz(warunek={"rodzaj": "plik", "sciezka": str(plik)})
    plik.write_text("ab")
    kamil.gra(lambda p, _: "Zmiana cen.")
    dzien(kamil, 3)
    assert "Pominięte" not in kamil.kanal.w_rozmowie("D1")[0]


@pytest.fixture
def usuniety_kanal(kamil, monkeypatch):
    """Na C1 nie da się już pisać, a rozmowa prywatna z osobą działa."""
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0,))
    monkeypatch.setattr(kolejka, "TIK", 0.02)
    dobry = kamil.kanal.napisz

    def napisz(rozmowa, tekst):
        if rozmowa == "C1":
            raise RuntimeError("channel_not_found")
        return dobry(rozmowa, tekst)

    kamil.kanal.napisz = napisz
    monkeypatch.setattr(zgody_rutyn, "rozmowa_prywatna", lambda *_: "D-U_ANIA")
    monkeypatch.setattr(
        zgody_rutyn,
        "cel_wysylki",
        lambda _id, _k, m, tekst, *_: zgody_rutyn.Cel(m, tekst, lambda _nr: None),
    )
    return kamil


def test_usuniety_kanal_wynik_od_razu_prywatnie_a_nastepna_pora_rusza(usuniety_kanal):
    kamil = usuniety_kanal
    id_ = zaloz(KANAL_C)
    kamil.gra(lambda p, _: f"Raport nr {len(kamil.polecenia)}.")
    dzien(kamil)
    czekaj_az(lambda: stany_rutyny(id_) == ["gotowe"])
    (tekst,) = kamil.kanal.w_rozmowie("D-U_ANIA")
    assert tekst.startswith("(To wynik stałego zadania „") and "dokąd mam wysyłać" in tekst and "Raport nr 1." in tekst
    assert (rutyna(id_).bledy, rutyna(id_).aktywna) == (0, True)
    # Osoby na kanale tego wyniku nie znają. Zapis tego idzie tuż po „gotowe”.
    czekaj_az(lambda: przebieg.odczytaj(id_)["wpis"] is False)
    dzien(kamil, 1)
    czekaj_az(lambda: stany_rutyny(id_) == ["gotowe"] * 2)
    assert "Raport nr 2." in kamil.kanal.w_rozmowie("D-U_ANIA")[1] and len(kamil.polecenia) == 2


def test_zalegle_wyniki_z_usunietego_kanalu_to_jedna_wiadomosc(usuniety_kanal, monkeypatch):
    kamil = usuniety_kanal
    id_, kanal_znika = zaloz(KANAL_C), kamil.kanal.napisz
    kamil.gra(lambda p, _: f"Raport nr {len(kamil.polecenia)}.")
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (3600,))
    kamil.kanal.napisz = bez_sieci
    for n in range(2):
        o_dniu(kamil, n)
        czekaj_az(lambda ile=n + 1: stany_rutyny(id_) == ["oddaje"] * ile)
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0,))
    lacze_wraca(kamil, kanal_znika)
    czekaj_az(lambda: stany_rutyny(id_) == ["gotowe"] * 2)
    (tekst,) = kamil.kanal.w_rozmowie("D-U_ANIA")
    assert tekst.count("To wynik stałego zadania") == 1 and "Raport nr 1." in tekst and "Raport nr 2." in tekst
    assert len(kamil.polecenia) == 2


def test_zmiana_ktorej_wynik_czeka_nie_uruchamia_pracy_drugi_raz(kamil, monkeypatch, tmp_path):
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (3600,))
    plik = tmp_path / "ceny.csv"
    plik.write_text("a")
    id_ = zaloz(warunek={"rodzaj": "plik", "sciezka": str(plik)})
    plik.write_text("ab")
    kamil.gra(lambda p, _: "Zmiana cen.")
    kamil.kanal.napisz = bez_sieci
    for n in range(3):
        kamil.zegar.teraz = RANO + timedelta(days=n, seconds=5)
        kamil.h.krok()
        czekaj_az(lambda: stany_rutyny(id_) == ["oddaje"])
    assert len(kamil.polecenia) == 1


def test_gdy_wynik_ostatecznie_nie_dojdzie_zmiana_jest_dalej_nowa(kamil, monkeypatch, tmp_path):
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (3600,))
    plik = tmp_path / "ceny.csv"
    plik.write_text("a")
    id_ = zaloz(warunek={"rodzaj": "plik", "sciezka": str(plik)})
    stan = rutyna(id_).warunek_stan
    plik.write_text("ab")
    kamil.gra(lambda p, _: "Zmiana cen.")
    dobry, kamil.kanal.napisz = kamil.kanal.napisz, bez_sieci
    dzien_bez_czekania = RANO + timedelta(seconds=5)
    kamil.zegar.teraz = dzien_bez_czekania
    kamil.h.krok()
    czekaj_az(lambda: stany_rutyny(id_) == ["oddaje"])
    assert rutyna(id_).warunek_stan != stan and przebieg.odczytaj(id_)["wynik"] == "Zmiana cen."
    monkeypatch.setattr(oddawanie, "NAJDLUZEJ_S", 0)
    lacze_wraca(kamil, bez_sieci)
    czekaj_az(lambda: stany_rutyny(id_) == ["blad"] and rutyna(id_).bledy == 1)
    assert rutyna(id_).warunek_stan == stan and przebieg.odczytaj(id_) == {}
    kamil.kanal.napisz = dobry
    dzien(kamil, 1)
    assert kamil.kanal.w_rozmowie("D1") == ["Zmiana cen."]


def test_cisza_przy_warunku_zapamietuje_zmiane(kamil, tmp_path):
    plik = tmp_path / "ceny.csv"
    plik.write_text("a")
    id_ = zaloz(pora=Pora(CO_MINUT, co=15), warunek={"rodzaj": "plik", "sciezka": str(plik)})
    plik.write_text("abc")
    kamil.gra(bez_nowosci)
    dzien(kamil)
    dzien(kamil, 1)
    assert len(kamil.polecenia) == 1 and kamil.kanal.nowe == [] and rutyna(id_).wynik == "bez_zmian"


def test_usuniete_zadanie_nie_zostawia_zapisu(kamil):
    id_ = zaloz()
    kamil.gra(lambda p, _: "Raport.")
    dzien(kamil)
    assert przebieg.odczytaj(id_)["wynik"] == "Raport."
    rutyny.usun(id_)
    assert przebieg.odczytaj(id_) == {} and not przebieg._plik(id_).exists()


def test_dlugi_wynik_jest_skracany_a_uszkodzony_zapis_pomijany(kamil):
    id_ = zaloz()
    przebieg.zapisz(id_, wynik="x" * 9000)
    assert len(przebieg.odczytaj(id_)["wynik"]) < 4100
    przebieg._plik(id_).write_text("{zepsute")
    kamil.gra(lambda p, _: "Raport.")
    dzien(kamil)
    assert przebieg.odczytaj(id_)["wynik"] == "Raport."


# --- kiedy nie wolno milczeć ------------------------------------------------------------------------------------------
def w_uruchomieniu(id_: int):
    _, p = narzedzia.otworz(DM_GDZIE, kto="slack:T1:U_ANIA", rutyna=id_)
    return p


DM_GDZIE = narzedzia.Gdzie(autor="U_ANIA", prywatna=True)


def test_narzedzia_tylko_w_uruchomieniu_stalego_zadania(kamil):
    _, zwykla = narzedzia.otworz(DM_GDZIE, kto="slack:T1:U_ANIA")
    for nazwa in ("rutyna_bez_wiadomosci", "rutyna_notatka"):
        assert narzedzia._po_nazwie(nazwa, p=zwykla) is None
        assert narzedzia._po_nazwie(nazwa, p=w_uruchomieniu(zaloz())) is not None


@pytest.mark.parametrize("pole", ["szkice", "pytania", "prosby", "pliki"])
def test_gdy_czlowiek_ma_cos_dostac_cisza_jest_odmowiona(kamil, pole):
    p = w_uruchomieniu(zaloz())
    if pole == "pliki":
        p.wybor.wskaz(Path("raport.pdf"))
    else:
        getattr(p, pole).append("x")
    t, blad = zrob(p, "rutyna_bez_wiadomosci", co_sprawdzone="nic")
    assert blad and "osoba musi coś dostać" in t and p.cisza is None


def test_jednorazowe_zadanie_zawsze_odpowiada(kamil):
    id_ = zaloz(pora=Pora(JEDNORAZOWO, 9, data="2026-12-20"))
    t, blad = zrob(w_uruchomieniu(id_), "rutyna_bez_wiadomosci", co_sprawdzone="nic")
    assert blad and "rusza tylko raz" in t
    assert przebieg.nota(rutyna(id_), RANO, zgoda=False) == ""


def test_za_dluga_notatka_wraca_do_poprawki_a_pusta_kasuje(kamil):
    id_ = zaloz()
    p = w_uruchomieniu(id_)
    assert zrob(p, "rutyna_notatka", tekst="x" * 5000)[1] and p.notatka_rutyny is None
    przebieg.zapisz(id_, notatka="stara")
    kamil.gra(lambda p, _: zrob(p, "rutyna_notatka", tekst="")[0] and "Raport.")
    dzien(kamil)
    assert "stara" in kamil.polecenia[0] and przebieg.odczytaj(id_)["notatka"] == ""


# --- zadanie na jedną zgodę: podsumowanie raz dziennie ----------------------------------------------------------------
def test_pozniej_dzis_tylko_pewne_uruchomienie_tego_samego_dnia(kamil, tmp_path):
    co_godzine = rutyna(zaloz(pora=Pora(CO_MINUT, co=60)))
    assert przebieg.pozniej_dzis(co_godzine, RANO).hour == 10
    assert przebieg.pozniej_dzis(co_godzine, RANO + timedelta(hours=14, minutes=30)) is None  # 23:30
    assert przebieg.pozniej_dzis(rutyna(zaloz(pora=Pora(CODZIENNIE, 9))), RANO) is None
    plik = tmp_path / "x"
    plik.write_text("a")
    z_warunkiem = zaloz(pora=Pora(CO_MINUT, co=60), warunek={"rodzaj": "plik", "sciezka": str(plik)})
    assert przebieg.pozniej_dzis(rutyna(z_warunkiem), RANO) is None
    assert "o 10:00" in przebieg.nota(co_godzine, RANO, zgoda=True)
    assert "raz dziennie" not in przebieg.nota(co_godzine, RANO, zgoda=False)


def test_ostatnie_uruchomienie_dnia_zdaje_sprawe_z_pracy_na_zgodzie(kamil, monkeypatch):
    p = w_uruchomieniu(zaloz())
    monkeypatch.setattr(zakres, "dla_rutyny", lambda _id: object())
    monkeypatch.setattr(zakres, "ile_dzis", lambda _z: 3)
    monkeypatch.setattr(przebieg, "pozniej_dzis", lambda r, teraz: None)
    t, blad = zrob(p, "rutyna_bez_wiadomosci", co_sprawdzone="wysłane 3")
    assert blad and "podsumowanie dnia" in t
    monkeypatch.setattr(przebieg, "pozniej_dzis", lambda r, teraz: teraz)
    assert zrob(p, "rutyna_bez_wiadomosci", co_sprawdzone="wysłane 3")[1] is False


def test_lista_mowi_ze_sprawdzone_i_nic_nowego(kamil):
    from openkamil.rutyny import narzedzia_rutyn, slack_rutyn

    id_ = zaloz()
    kamil.gra(bez_nowosci)
    dzien(kamil)
    w = rutyny.jedna(id_)
    for t in (narzedzia_rutyn._linia(w), slack_rutyn.opis(w)):
        assert "ostatnio sprawdzone" in t and "nic nowego" in t
