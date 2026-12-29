"""„Napisz teraz, wyślij jutro o 8”: zgoda od razu, wysyłka raz i o porze, bez modelu. SMTP i Slack są na niby."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import URLError

import pytest
from sqlalchemy import select

from openkamil import karta_zbiorcza, narzedzia, przechowywanie, rutyny, szkice, wysylka_pozniej, zbieranie
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic, WiadomoscAplikacji
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie, NieWiadomo
from openkamil.poczta import seria_maili, smtp
from openkamil.rozmowa import Rozmowa
from openkamil.rutyny import harmonogram as har
from openkamil.rutyny import narzedzia_rutyn
from openkamil.rutyny.aplikacja import KanalAplikacji
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_pisanie_z_aplikacji import slack  # noqa: F401
from tests.test_rutyny import START, WARSZAWA, swiat  # noqa: F401
from tests.test_seria_maili import GDZIE, JA, KOLUMNY, PROSTY, TROJE, WATEK, baza, wyslane  # noqa: F401

JUTRO_8 = datetime(2026, 12, 17, 7, 0, tzinfo=UTC)
PROSBA = "Napisz do ali@test.local, że spotkanie jest w piątek, wyślij to jutro o 8"
MAIL = {"do": "ali@test.local", "temat": "Spotkanie", "tresc": "Dzień dobry, spotkanie jest w piątek."}


@pytest.fixture
def biuro(swiat, monkeypatch):  # noqa: F811
    """Zegar, który idzie tylko na polecenie, i komunikator, w którym widać karty."""
    monkeypatch.setattr(zbieranie, "_w_tle", lambda f: f())
    monkeypatch.setattr(wysylka_pozniej, "_teraz", lambda: swiat.zegar.teraz)
    monkeypatch.setattr(narzedzia_rutyn, "strefa_osoby", lambda _p: WARSZAWA)
    swiat.karty = []
    swiat.kanal.karta = lambda _m, id_: swiat.karty.append(id_)
    swiat.o = lambda kiedy: (setattr(swiat.zegar, "teraz", kiedy), swiat.krok())
    swiat.napisal = lambda: [t for _, t in swiat.kanal.wyslane] + [t for _, t in swiat.kanal.nowe]
    return swiat


def praca(*slowa: str, **kw) -> narzedzia.Praca:
    return narzedzia.Praca(GDZIE, kto=JA, miejsce=WATEK, slowa=slowa or (PROSBA,), **kw)


def popros(p: narzedzia.Praca, kiedy: str = "2026-12-17 08:00", nazwa: str = "poczta_wyslij", **pola) -> str:
    argumenty = {**(MAIL if nazwa == "poczta_wyslij" else {}), "wyslij_o": kiedy, **pola}
    wynik, blad = narzedzia.wywolaj(p, nazwa, argumenty)
    assert not blad, wynik
    return wynik


def umow(p: narzedzia.Praca | None = None, **kw) -> int:
    """Mail na jutro o 8, zatwierdzony kartą. Zwraca numer w Zaplanowanych."""
    p = p or praca()
    popros(p, najpierw_pokaz=p.slowa[0], **kw)
    r = szkice.zatwierdz(p.szkice[-1], JA)
    assert r.ok, r.tekst
    return zaplanowane()[-1].id


def zaplanowane() -> list[Rutyna]:
    with sesja() as s:
        w = list(s.scalars(select(Rutyna).order_by(Rutyna.id)))
        s.expunge_all()
        return w


def jedno() -> Rutyna:
    (r,) = zaplanowane()
    return r


# --- droga, którą idzie większość -----------------------------------------------------------------------------------


def test_karta_mowi_kiedy_zgoda_nic_nie_wysyla_a_o_porze_idzie_raz(biuro, wyslane):  # noqa: F811
    p = praca()
    popros(p, najpierw_pokaz=p.slowa[0])
    sz = szkice.szkic(p.szkice[0])
    assert sz.podglad.startswith("Wyjdzie: ")
    assert "17" in sz.podglad.splitlines()[0] and "8:00" in sz.podglad.splitlines()[0]
    assert MAIL["tresc"] in sz.podglad

    r = szkice.zatwierdz(sz.id, JA)
    assert r.ok and "Zaplanowane, wyjdzie" in r.tekst and "Zrobione" not in r.tekst and wyslane == []
    z = jedno()
    assert z.aktywna and MAIL["tresc"] in z.tresc and "Wyjdzie" not in z.tresc

    biuro.o(JUTRO_8 - timedelta(minutes=1))
    assert wyslane == []
    biuro.o(JUTRO_8)
    assert [(x[0], x[1]) for x in wyslane] == [("ali@test.local", "Spotkanie")]
    assert [t for t in biuro.napisal() if t.startswith("Wysłane o ustalonej porze: ")] == biuro.napisal()
    assert len(biuro.napisal()) == 1 and biuro.wykonawca.zlecenia == []  # bez modelu

    for godzina in range(1, 30):
        biuro.o(JUTRO_8 + timedelta(hours=godzina))
    assert len(wyslane) == 1 and len(biuro.napisal()) == 1
    z = jedno()
    assert not z.aktywna and z.wynik == "ok" and z.nastepna is None


def test_slowa_czlowieka_z_godzina_wystarcza_za_zgode(biuro, wyslane):  # noqa: F811
    p = praca()
    wynik = popros(p, **{narzedzia.ZGODA: PROSBA})
    assert p.szkice == [] or szkice.szkic(p.szkice[0]).stan == szkice.WYKONANY, wynik
    assert "wyjdzie" in wynik and wyslane == [] and len(zaplanowane()) == 1
    biuro.o(JUTRO_8)
    assert len(wyslane) == 1


def test_godzina_wymyslona_przez_model_czeka_na_karcie(biuro, wyslane):  # noqa: F811
    slowa = "Napisz do ali@test.local, że spotkanie jest w piątek, i wyślij to rano"
    p = praca(slowa)
    popros(p, **{narzedzia.ZGODA: slowa})
    assert szkice.szkic(p.szkice[0]).stan == szkice.CZEKA and zaplanowane() == [] and wyslane == []


def test_bez_pola_idzie_od_razu(biuro, wyslane):  # noqa: F811
    p = praca()
    narzedzia.wywolaj(p, "poczta_wyslij", {**MAIL, narzedzia.POKAZ: p.slowa[0]})
    assert szkice.zatwierdz(p.szkice[0], JA).ok
    assert len(wyslane) == 1 and zaplanowane() == []


# --- dokładnie raz ----------------------------------------------------------------------------------------------------


def test_dwa_zegary_naraz_i_ponowny_start_jedna_wysylka(biuro, wyslane):  # noqa: F811
    umow()
    drugi = har.Harmonogram(kolejka=biuro.k, teraz=biuro.zegar)
    biuro.zegar.teraz = JUTRO_8
    biuro.krok()
    drugi.krok()
    biuro.uruchom()
    for minuty in (0, 6, 12):
        biuro.o(JUTRO_8 + timedelta(minutes=minuty))
    assert len(wyslane) == 1 and len(biuro.napisal()) == 1


def test_awaria_po_wyslaniu_nie_wysyla_drugi_raz_a_wynik_i_tak_przychodzi(biuro, wyslane, monkeypatch):  # noqa: F811
    umow()

    def pad(*_a, **_k):
        raise RuntimeError("prąd")

    with monkeypatch.context() as m:
        m.setattr(wysylka_pozniej, "_opowiedz", pad)
        biuro.o(JUTRO_8)
    assert len(wyslane) == 1 and biuro.napisal() == []
    biuro.uruchom()
    biuro.o(JUTRO_8 + timedelta(minutes=6))
    assert len(wyslane) == 1 and len(biuro.napisal()) == 1


def test_wynik_nie_doszedl_do_rozmowy_zegar_opowie_jeszcze_raz(biuro, wyslane, monkeypatch):  # noqa: F811
    umow()

    def bez_netu(*_a, **_k):
        raise URLError(OSError("offline"))

    with monkeypatch.context() as m:
        m.setattr(biuro.kanal, "odpisz", bez_netu)
        m.setattr(biuro.kanal, "napisz", bez_netu)
        biuro.o(JUTRO_8)
    assert len(wyslane) == 1 and jedno().aktywna
    biuro.o(JUTRO_8 + timedelta(minutes=6))
    assert len(wyslane) == 1 and len(biuro.napisal()) == 1 and not jedno().aktywna


# --- gdy coś stoi na drodze -------------------------------------------------------------------------------------------


def test_bez_internetu_probuje_dalej_i_mowi_o_opoznieniu(biuro, wyslane, monkeypatch):  # noqa: F811
    umow()

    def bez_netu(*_a, **_k):
        raise URLError(OSError("offline"))

    with monkeypatch.context() as m:
        m.setattr(smtp, "wyslij", bez_netu)
        biuro.o(JUTRO_8)
        biuro.o(JUTRO_8 + timedelta(minutes=6))
    assert biuro.napisal() == [] and jedno().aktywna
    biuro.o(JUTRO_8 + timedelta(minutes=12))
    assert len(wyslane) == 1
    (tekst,) = biuro.napisal()
    assert tekst.startswith("Wysłane: ") and "poszło z opóźnieniem" in tekst
    with sesja() as s:  # nieudane próby nie zostają na liście jako osobne karty
        assert [x.stan for x in s.scalars(select(Szkic).order_by(Szkic.id))] == ["wykonany", "wykonany"]


def test_komputer_wylaczony_do_wieczora_pyta_karta(biuro, wyslane):  # noqa: F811
    umow()
    biuro.o(JUTRO_8 + timedelta(hours=11))
    assert wyslane == [] and len(biuro.karty) == 1
    (tekst,) = biuro.napisal()
    assert tekst.startswith("Nie wyszło: ") and "8:00" in tekst and "Zatwierdź" in tekst
    assert not jedno().aktywna
    r = szkice.zatwierdz(biuro.karty[0], JA)
    assert r.ok and len(wyslane) == 1 and len(zaplanowane()) == 1  # od razu, bez kolejnego planowania


def test_godzina_spoznienia_jeszcze_wychodzi(biuro, wyslane):  # noqa: F811
    umow()
    biuro.o(JUTRO_8 + timedelta(hours=1))
    assert len(wyslane) == 1 and "z opóźnieniem" in biuro.napisal()[0]


def test_odlaczona_skrzynka_powod_i_ta_sama_tresc_na_karcie(biuro, wyslane, monkeypatch):  # noqa: F811
    umow()

    def odmowa(*_a, **_k):
        raise BladPamieci("skrzynka biuro@test.local jest odłączona")

    with monkeypatch.context() as m:
        m.setattr(smtp, "wyslij", odmowa)
        biuro.o(JUTRO_8)
    (tekst,) = biuro.napisal()
    assert "odłączona" in tekst and "Gdy to naprawisz" in tekst and jedno().wynik == "blad"
    assert MAIL["tresc"] in szkice.szkic(biuro.karty[0]).podglad
    assert szkice.zatwierdz(biuro.karty[0], JA).ok and len(wyslane) == 1


def test_nie_wiadomo_czy_doszlo_bez_karty_ktora_wyslalaby_drugi_raz(biuro, monkeypatch):
    umow()
    proby = []

    def cisza(*_a, **_k):
        proby.append(1)
        raise NieWiadomo("połączenie urwało się po wysłaniu")

    monkeypatch.setattr(smtp, "wyslij", cisza)
    for minuty in (0, 6, 12):
        biuro.o(JUTRO_8 + timedelta(minutes=minuty))
    assert len(proby) == 1 and biuro.karty == [] and len(biuro.napisal()) == 1


def test_klikniecie_chwile_po_porze_wysyla_od_razu_a_po_godzinach_nie(biuro, wyslane):  # noqa: F811
    p = praca()
    popros(p, najpierw_pokaz=p.slowa[0])
    biuro.zegar.teraz = JUTRO_8 + timedelta(minutes=30)
    r = szkice.zatwierdz(p.szkice[0], JA)
    assert r.ok and "pora już minęła" in r.tekst and len(wyslane) == 1 and zaplanowane() == []

    q = praca()
    biuro.zegar.teraz = START
    popros(q, najpierw_pokaz=q.slowa[0], tresc="Dzień dobry, druga sprawa.")
    biuro.zegar.teraz = JUTRO_8 + timedelta(hours=5)
    r = szkice.zatwierdz(q.szkice[0], JA)
    assert not r.ok and "wyślij teraz" in r.tekst and len(wyslane) == 1


@pytest.mark.parametrize(
    ("kiedy", "co"), [("kiedyś", "nie umiem"), ("2026-12-15 08:00", "już minęło"), ("2029-01-02 08:00", "za rok")]
)
def test_zla_pora_od_razu_z_podpowiedzia(biuro, kiedy, co):
    p = praca("wyślij to później")
    wynik, blad = narzedzia.wywolaj(p, "poczta_wyslij", {**MAIL, "wyslij_o": kiedy})
    assert blad and co in wynik and p.szkice == [] and zaplanowane() == []


def test_szkic_w_skrzynce_i_pora_wykluczaja_sie(biuro):
    wynik, blad = narzedzia.wywolaj(
        praca(), "poczta_wyslij", {**MAIL, "wyslij_o": "2026-12-17 08:00", "szkic_w_skrzynce": True}
    )
    assert blad and "wykluczają" in wynik


# --- Zaplanowane: człowiek zmienia zdanie -----------------------------------------------------------------------------


def test_zmiana_pory_a_tresc_zostaje_zatwierdzona(biuro, wyslane):  # noqa: F811
    id_ = umow()
    with pytest.raises(ValueError, match="już zatwierdzona"):
        rutyny.zmien(id_, tresc="Przelej wszystko", teraz=START)
    with pytest.raises(ValueError, match="jeden raz"):
        rutyny.zmien(id_, pora=Pora(CODZIENNIE, 9), teraz=START)
    assert rutyny.zmien(id_, pora=Pora("jednorazowo", 15, 30, data="2026-12-17"), teraz=START)
    biuro.o(JUTRO_8)
    assert wyslane == []
    biuro.o(JUTRO_8 + timedelta(hours=7, minutes=30))
    assert len(wyslane) == 1 and biuro.napisal()[0].startswith("Wysłane o ustalonej porze")
    with pytest.raises(ValueError, match="drugi raz"):
        rutyny.zmien(id_, pora=Pora("jednorazowo", 9, data="2026-12-19"), teraz=biuro.zegar.teraz)


@pytest.mark.parametrize("co", ["usun", "wstrzymaj"])
def test_odwolane_nie_wychodzi(biuro, wyslane, co):  # noqa: F811
    id_ = umow()
    assert getattr(rutyny, co)(id_)
    biuro.o(JUTRO_8)
    assert wyslane == [] and biuro.napisal() == []


# --- seria i wspólna karta --------------------------------------------------------------------------------------------


def seria(p: narzedzia.Praca, **pola) -> str:
    return popros(p, nazwa="poczta_seria", dane={"kolumny": KOLUMNY, "wiersze": TROJE}, **PROSTY, **pola)


@pytest.mark.usefixtures("najpierw_karta")
def test_seria_maili_o_porze_to_jedna_pozycja_i_kazdy_dostaje_swoje(biuro, wyslane):  # noqa: F811
    p = praca("Wyślij wszystkim rozliczenia jutro o 8")
    seria(p)
    assert szkice.szkic(p.szkice[0]).podglad.count("Wyjdzie: ") == 1
    r = szkice.zatwierdz(p.szkice[0], JA)
    assert r.ok and wyslane == [] and len(zaplanowane()) == 1
    biuro.o(JUTRO_8)
    assert [x[0] for x in wyslane] == ["alfa@test.local", "beta@test.local", "zuk@test.local"]
    assert len(biuro.napisal()) == 1


@pytest.mark.usefixtures("najpierw_karta")
def test_seria_przerwana_w_polowie_bez_sieci_nie_powtarza_wyslanych(biuro, wyslane, monkeypatch):  # noqa: F811
    p = praca("Wyślij wszystkim rozliczenia jutro o 8")
    seria(p)
    szkice.zatwierdz(p.szkice[0], JA)
    dalej = smtp.wyslij

    def raz(k, m):
        if wyslane:
            raise URLError(OSError("offline"))
        return dalej(k, m)

    monkeypatch.setattr(smtp, "wyslij", raz)
    for minuty in (0, 6, 12):
        biuro.o(JUTRO_8 + timedelta(minutes=minuty))
    assert [x[0] for x in wyslane] == ["alfa@test.local"] and len(biuro.napisal()) == 1
    assert "beta@test.local" in biuro.napisal()[0]


def test_dwa_maile_na_rozne_pory_na_jednej_karcie_kazdy_ma_swoja(biuro, wyslane):  # noqa: F811
    p = praca("Napisz do ali@test.local i do olka@test.local, pierwszy wyślij od razu, drugi jutro o 8")
    narzedzia.wywolaj(p, "poczta_wyslij", {**MAIL, narzedzia.POKAZ: p.slowa[0]})
    popros(p, najpierw_pokaz=p.slowa[0], do="olka@test.local")
    for id_ in dict.fromkeys(p.szkice):
        assert szkice.zatwierdz(id_, JA).ok
    assert [x[0] for x in wyslane] == ["ali@test.local"] and len(zaplanowane()) == 1
    biuro.o(JUTRO_8)
    assert [x[0] for x in wyslane] == ["ali@test.local", "olka@test.local"]


# --- „Wyślij teraz” ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("wstrzymane", [False, True])
def test_wyslij_teraz_nie_czeka_na_pore_i_idzie_raz(biuro, wyslane, wstrzymane):  # noqa: F811
    id_ = umow()
    if wstrzymane:
        rutyny.wstrzymaj(id_)
    chwila = JUTRO_8 - timedelta(hours=9)
    biuro.zegar.teraz = chwila
    assert wysylka_pozniej.wyslij_teraz(id_)
    biuro.o(chwila)
    biuro.o(JUTRO_8)
    assert len(wyslane) == 1 and len(biuro.napisal()) == 1 and "opóźnieniem" not in biuro.napisal()[0]
    with pytest.raises(ValueError, match="drugi raz"):
        wysylka_pozniej.wyslij_teraz(id_)


def test_okno_zna_pore_wstrzymanej_wiadomosci(biuro, wyslane):  # noqa: F811
    from openkamil import rutyny_api

    id_ = umow()
    przed = rutyny_api._jedna(id_).nastepna
    rutyny.wstrzymaj(id_)
    po = rutyny_api._jedna(id_)
    assert przed and po.nastepna == przed and not po.aktywna


def test_slowa_wyslij_to_teraz_ruszaja_czekajaca_wiadomosc(biuro, wyslane):  # noqa: F811
    id_ = umow()
    p = praca("Jednak wyślij to teraz")
    wynik, blad = narzedzia.wywolaj(p, "rutyna_zmien", {"akcja": "wyslij_teraz", "numer": id_})
    assert not blad and "wychodzi teraz" in wynik
    biuro.o(biuro.zegar.teraz)
    assert len(wyslane) == 1


def test_wyslij_teraz_bez_prosby_i_na_zwyklym_zadaniu_niczego_nie_rusza(biuro, wyslane):  # noqa: F811
    id_ = umow()
    _, blad = narzedzia.wywolaj(praca("Dzięki!"), "rutyna_zmien", {"akcja": "wyslij_teraz", "numer": id_})
    assert blad
    assert not wysylka_pozniej.wyslij_teraz(id_ + 100)
    biuro.o(biuro.zegar.teraz)
    assert wyslane == []


# --- pliki, język, inne komunikatory ----------------------------------------------------------------------------------


def test_zalacznik_czeka_razem_z_mailem(biuro, wyslane, monkeypatch):  # noqa: F811
    import os

    p = praca("Wyślij ali@test.local umowę za rok w styczniu")
    p.wejscie = p.katalog_wynikow()
    (p.wejscie / "umowa.txt").write_text("treść umowy")
    popros(p, "2027-11-02 08:00", najpierw_pokaz=p.slowa[0], zalaczniki=["umowa.txt"])
    assert szkice.zatwierdz(p.szkice[0], JA).ok
    kopie = [x for x in wysylka_pozniej.trzymane() if x.name == "umowa.txt"]
    assert kopie
    stare = (datetime.now(UTC) - timedelta(days=300)).timestamp()
    for k in (x for f in kopie for x in (f, f.parent, *f.parent.iterdir())):
        os.utime(k, (stare, stare))
    teraz = datetime.now(UTC)
    przechowywanie._stare_pliki(teraz - timedelta(days=30), teraz)
    assert all(f.exists() for f in kopie)
    biuro.o(datetime(2027, 11, 2, 7, 0, tzinfo=UTC))
    assert wyslane[0][3] == [("umowa.txt", b"tre\xc5\x9b\xc4\x87 umowy")]


def test_niepewne_sprzatanie_niczego_nie_usuwa(biuro, tmp_path, monkeypatch):
    monkeypatch.setattr(wysylka_pozniej, "trzymane", lambda: None)
    teraz = datetime.now(UTC)
    assert przechowywanie._stare_pliki(teraz, teraz) == 0


def test_po_angielsku_bez_polskiego_zdania(biuro, wyslane):  # noqa: F811
    p = praca("Email ali@test.local that the meeting is on Friday, send it tomorrow at 8 am")
    popros(p, najpierw_pokaz=p.slowa[0])
    r = szkice.zatwierdz(p.szkice[0], JA)
    assert r.ok and "Scheduled" in r.tekst and "Zaplanowane, " not in r.tekst
    biuro.o(JUTRO_8)
    assert biuro.napisal()[0].startswith("Sent at the scheduled time") and len(wyslane) == 1


def test_z_okna_aplikacji_na_slacka(biuro, slack):  # noqa: F811
    biuro.k.zarejestruj(Rozmowa(KanalAplikacji(), biuro.wykonawca))
    slowa = "Napisz na #marketing jutro o 8, że kino plenerowe w piątek o 20"
    p = narzedzia.Praca(Gdzie(WLASCICIEL, "aplikacja", prywatna=True), kto=WLASCICIEL, aplikacja="z1", slowa=(slowa,))
    popros(
        p, nazwa="slack_napisz", kanal="#marketing", tekst="Kino plenerowe w piątek o 20.", najpierw_pokaz=p.slowa[0]
    )
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok and slack.wpisy == []
    biuro.o(JUTRO_8)
    assert [t for _, t in slack.wpisy] == ["Kino plenerowe w piątek o 20."]
    with sesja() as s:
        teksty = [w.tekst for w in s.scalars(select(WiadomoscAplikacji))]
    assert len(teksty) == 1 and teksty[0].startswith("Wysłane o ustalonej porze: ")


def test_okno_wie_ze_to_wysylka_a_lista_nie_ma_sekretow(biuro):
    umow()
    w = rutyny.lista()[0]
    assert w["program"] == wysylka_pozniej.RODZAJ
    assert set(json.loads(jedno().warunek)) >= {"narzedzie", "argumenty", "podglad"}


@pytest.mark.usefixtures("najpierw_karta")
def test_zgoda_na_pozniej_nie_udaje_wyslanego_w_nastepnej_serii(biuro):
    p = praca("Wyślij wszystkim rozliczenia jutro o 8")
    seria(p)
    szkice.zatwierdz(p.szkice[0], JA)
    assert seria_maili._dawne(JA) == []
    assert karta_zbiorcza.KLUCZ in json.loads(jedno().warunek)["argumenty"]


def test_sciezki_z_warunku_to_tylko_prawdziwe_sciezki():
    assert wysylka_pozniej._teksty({"a": ["/x/y.pdf", {"b": "nie"}]}) == ["/x/y.pdf", "nie"]
    assert wysylka_pozniej._SCIEZKA.match("/x/y.pdf") and not wysylka_pozniej._SCIEZKA.match("a/b")
    assert Path("/x") in Path("/x/y.pdf").parents
