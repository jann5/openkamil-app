"""historia_pracy: co Kamil naprawdę robił, czemu coś nie przyszło i czego w odpowiedzi przy innych nie ma."""

import re
import time
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import historia_narzedzie, narzedzia, podpowiedz_serwera, powtorki, rozmowy_aplikacji, slad_pracy, szkice
from openkamil import historia_pracy as hp
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic, ZlecenieWKolejce
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import harmonogram as har
from tests.test_dawne_rozmowy import OLA, SZEF, aplikacja, baza, ola, telegram  # noqa: F401
from tests.test_rutyny import KANAL_C, START, swiat, zaloz  # noqa: F401


def klucz(nr, p):
    m = p.miejsce
    return f"kolejka|{nr}|{p.zlecajacy}|{m.kanal}:{m.zespol}:{m.rozmowa}:{m.watek}"


def praca(p, nr, *kroki, ok=True, pliki=()):
    """Jedno zlecenie z kolejki: wywołania narzędzi i koniec."""
    p.slad = klucz(nr, p)
    for nazwa, a in kroki:
        narzedzia.wywolaj(p, nazwa, a)
    hp.zamykane(p)
    slad_pracy.koniec(p.slad, ok=ok, oddane=pliki)


def historia(p, **a):
    tekst, blad = narzedzia.wywolaj(p, "historia_pracy", a)
    assert not blad, tekst
    return tekst


def numer(tekst, slowo):
    return next(re.search(r"praca (\w+) ·", x).group(1) for x in tekst.splitlines() if slowo in x)


BRAK = ("plik_czytaj", {"nazwa": "umowa-tajna.pdf"})
SZUKANIE = ("pamiec_szukaj", {"zapytanie": "rabat dla Nowaka"})


def test_kroki_z_wynikiem_i_bledem(baza):  # noqa: F811
    praca(telegram(slowa=("Znajdź rabat Nowaka i umowę",)), 11, SZUKANIE, BRAK, pliki=["raport.xlsx"])
    lista = historia(telegram(nr="nowy"))
    assert "Znajdź rabat Nowaka" in lista and "kroków: 2" in lista and "raport.xlsx" in lista and "gotowe" in lista
    t = historia(telegram(nr="nowy"), praca=numer(lista, "Nowaka"))
    assert "rabat dla Nowaka" in t and "umowa-tajna.pdf" in t and "✗ nie udało się" in t
    assert "rozmowa_szukaj z watek=r" in t


def test_praca_w_ktorej_pada_pytanie_nie_jest_na_liscie(baza):  # noqa: F811
    p = telegram(slowa=("Co dziś zrobiłeś?",))
    p.slad = klucz(5, p)
    narzedzia.wywolaj(p, *SZUKANIE)
    assert "Co dziś zrobiłeś" not in historia(p)
    assert "nie zgaduj" in historia(p, czego="faktura Kowalski")


def test_cudzych_prac_nie_widac(baza):  # noqa: F811
    praca(telegram(slowa=("SEKRET szefa",)), 1, SZUKANIE)
    praca(ola(slowa=("Zlecenie Oli",)), 2, SZUKANIE)
    t = historia(ola(nr="n"))
    assert "Zlecenie Oli" in t and "SEKRET" not in t
    assert historia_narzedzie.TYLKO_WLASNE in t and historia_narzedzie.TYLKO_WLASNE in historia(
        ola(nr="n"), czego="SEKRET"
    )
    cudza = numer(historia(telegram(nr="n")), "SEKRET szefa")
    assert "Nie widzę pracy" in historia(ola(nr="n"), praca=cudza)
    szefa = historia(telegram(nr="n"))
    assert "Zlecenie Oli" not in szefa


def test_przy_innych_tylko_ta_rozmowa_bez_szczegolow(baza):  # noqa: F811
    grupa = {"rozmowa": "-5", "prywatna": False}
    praca(telegram(slowa=("PRYWATNE szefa",)), 1, SZUKANIE)
    praca(telegram(**grupa, nr="a", slowa=("Jaki rabat?",)), 2, SZUKANIE, BRAK, ok=False)
    praca(telegram(OLA, **grupa, nr="b", slowa=("Prośba Oli w innym wątku",)), 3, SZUKANIE)
    praca(telegram(OLA, **grupa, nr="c", slowa=("Prośba Oli w tym wątku",)), 4, SZUKANIE)
    p = telegram(**grupa, nr="c")
    t = historia(p)
    assert "Jaki rabat" in t and "w tym wątku" in t
    assert "PRYWATNE" not in t and "innym wątku" not in t
    t = historia(p, praca=numer(t, "Jaki rabat"))
    assert "✗ nie udało się" in t and "tajna" not in t and "Nowaka" not in t
    # To samo zdanie jest zawsze, więc nie zdradza, że coś zostało pominięte.
    assert historia_narzedzie.TYLKO_TU in t
    assert historia_narzedzie.TYLKO_TU in historia(telegram(OLA, rozmowa="-9", prywatna=False), czego="nic")


def test_okno_ma_osobne_prace_i_powod(baza):  # noqa: F811
    kl = "aplikacja|w1"
    for tekst, ok in (("Pierwsza prośba", True), ("Druga prośba", False)):
        p = aplikacja(aplikacja="w1", slowa=(tekst,), slad=kl, zlecenie=tekst)
        narzedzia.wywolaj(p, *SZUKANIE)
        hp.zamykane(p)
        slad_pracy.koniec(kl, ok=ok, oddane=())
    hp.powod(kl, "Skończył się limit planu Claude.")
    t = historia(aplikacja(aplikacja="w2"))
    pierwsza, druga = (next(x for x in t.splitlines() if s in x) for s in ("Pierwsza", "Druga"))
    assert "gotowe" in pierwsza and "limit" not in pierwsza
    assert "Skończył się limit planu Claude." in druga
    assert "limit" in historia(aplikacja(aplikacja="w2"), tylko_nieudane=True)
    assert "Pierwsza" not in historia(aplikacja(aplikacja="w2"), tylko_nieudane=True)


def test_kolejka_podnosi_prace_z_okna_to_jedna_praca(baza):  # noqa: F811
    p = aplikacja(aplikacja="w1", slowa=("Duży raport",), slad="aplikacja|w1", zlecenie="ciag-1")
    narzedzia.wywolaj(p, *SZUKANIE)
    q = narzedzia.Praca(Gdzie(prywatna=True), miejsce=Miejsce("aplikacja", "", "w1", "w1"), zlecenie="ciag-1")
    q.slad = klucz(77, q)
    narzedzia.wywolaj(q, *BRAK)
    slad_pracy.koniec(q.slad, ok=True, oddane=())
    t = historia(aplikacja(aplikacja="w2"))
    assert t.count("Duży raport") == 1 and "kroków: 2" in t


def test_przerwane_zamknieciem_i_zatrzymane(baza, monkeypatch):  # noqa: F811
    p = aplikacja(aplikacja="w1", slowa=("Niedokończone",), slad="aplikacja|w1")
    narzedzia.wywolaj(p, *SZUKANIE)
    assert "w trakcie" in historia(aplikacja(aplikacja="w2"))
    monkeypatch.setattr(hp, "start_programu", time.time() + 1)
    assert "program został zamknięty" in historia(aplikacja(aplikacja="w2"))
    slad_pracy.zatrzymana("aplikacja|w1", oddane=())
    slad_pracy.koniec("aplikacja|w1", ok=False, oddane=())
    assert "zatrzymane przez osobę" in historia(aplikacja(aplikacja="w2"))


def wiersz(nr, osoba=SZEF, *, stan="gotowe", rozmowa=None, dane="{}", **pola):
    with sesja() as s:
        s.add(ZlecenieWKolejce(
            id=nr, kanal="telegram", zespol="B1", rozmowa=rozmowa or osoba, watek="x", wiadomosc=str(nr), zlecajacy=osoba,
            stan=stan, dane=dane, **pola))  # fmt: skip


def test_kolejka_wie_wiecej_niz_jedna_proba_i_zna_stare(baza):  # noqa: F811
    praca(telegram(slowa=("Wyślij ofertę",)), 21, SZUKANIE, ok=False)
    wroci = datetime.now(UTC) + timedelta(hours=2)
    wiersz(21, stan="czeka", dane='{"powod_przerwania": "limit"}', nie_przed=wroci, blad="konto a@b.pl")
    wiersz(20, stan="blad", dane='{"tekst": "Stare zlecenie", "prywatna": true}', blad="Brak miejsca na dysku")
    wiersz(19, OLA, stan="gotowe", dane='{"tekst": "Cudze stare", "prywatna": true}')
    t = historia(telegram(nr="n"))
    oferta, stare = (next(x for x in t.splitlines() if s in x) for s in ("ofertę", "Stare"))
    assert "wróci do tego samo" in oferta and "limit planu AI" in oferta
    assert "k20" in stare and "Brak miejsca na dysku" in stare and "Cudze" not in t
    assert "starsza niż zapis kroków" in historia(telegram(nr="n"), praca="k20")
    assert "Nie widzę pracy" in historia(telegram(nr="n"), praca="k19")


def test_karty_do_zgody_z_tej_pracy(baza):  # noqa: F811
    p = telegram(slowa=("Napisz do Nowaka",), zlecenie="ciag-9")
    praca(p, 31, SZUKANIE)
    for ciag, tytul in (("ciag-9", "Mail do Nowaka"), ("ciag-8", "Inna karta")):
        argumenty = {powtorki.KLUCZ: {"id": ciag}, "tresc": "x"}
        sz = szkice.zapisz(p.gdzie, p.zlecajacy, "poczta_wyslij", argumenty, szkice.Podglad(tytul, "treść"))
        with sesja() as s:
            s.get(Szkic, sz.id).stan = "odrzucony"
    t = historia(telegram(nr="n"), praca=numer(historia(telegram(nr="n")), "Nowaka"))
    assert "Mail do Nowaka”: odrzucona" in t and "Inna karta" not in t


def test_dni_i_slowa(baza, monkeypatch):  # noqa: F811
    praca(telegram(slowa=("Faktura Kowalski",)), 1, SZUKANIE)
    praca(telegram(slowa=("Oferta na palety",)), 2, BRAK)
    p = telegram(nr="n")
    t = historia(p, czego="oferta palety")
    assert "palety" in t and "Kowalski" not in t
    assert "Oferta" in historia(p, czego="umowa tajna")  # znajduje też po krokach
    jutro = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%d")
    assert "nie ma takiej pracy" in historia(p, od=jutro)
    assert "Zapis mam od" in historia(p, do="2020-01-01")
    tekst, blad = narzedzia.wywolaj(p, "historia_pracy", {"od": "2026-03-02", "do": "2026-03-01"})
    assert blad and "Zamień" in tekst


def test_zapis_znika(baza):  # noqa: F811
    praca(telegram(slowa=("Zlecenie A",)), 1, SZUKANIE)
    p = aplikacja(aplikacja="w1", slowa=("Zlecenie B",), slad="aplikacja|w1")
    narzedzia.wywolaj(p, *SZUKANIE)
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaApi(id="w1", dane={"id": "w1", "tytul": "B", "msgs": []})])
    rozmowy_aplikacji.usun("w1")
    t = historia(aplikacja(aplikacja="w2"))
    assert "Zlecenie A" in t and "Zlecenie B" not in t
    hp.porzadki(time.time() + 5 * 86400, 30)
    assert "Zlecenie A" in historia(aplikacja(aplikacja="w2"))
    hp.porzadki(time.time() + 31 * 86400, 30)
    assert "Zlecenie A" not in historia(aplikacja(aplikacja="w2"))


def test_awaria_zapisu_nie_zatrzymuje_pracy(baza, monkeypatch):  # noqa: F811
    monkeypatch.setattr(hp, "_db", lambda: 1 / 0)
    tekst, blad = narzedzia.wywolaj(telegram(slad="kolejka|1|a|b"), *SZUKANIE)
    assert not blad and tekst


def test_plik_nie_zawiera_tresci(baza):  # noqa: F811
    praca(telegram(slowa=("Bardzo tajna prośba",)), 1, SZUKANIE)
    surowe = hp._sciezka().read_bytes()
    assert b"tajna" not in surowe and b"Nowaka" not in surowe and SZEF.encode() + b"|" not in surowe


# --- stałe zadania ----------------------------------------------------------------------------------------------------
def ania(rozmowa="D1", prywatna=True):
    return narzedzia.Praca(
        Gdzie("slack:T1:U_ANIA", "slack:T1", prywatna=prywatna),
        kto="slack:T1:U_ANIA",
        miejsce=Miejsce("slack", "T1", rozmowa, "9.9"),
    )


@pytest.fixture
def zegar(swiat, monkeypatch):  # noqa: F811
    """Czas historii idzie razem z czasem zegara stałych zadań."""
    monkeypatch.setattr(hp.time, "time", lambda: swiat.zegar.teraz.timestamp())
    monkeypatch.setattr(hp, "start_programu", 0.0)
    monkeypatch.setattr(podpowiedz_serwera, "_byl_wylaczony", lambda chwila, zapas: False)
    hp._zamknij()
    hp._sciezka().unlink(missing_ok=True)
    hp.od_kiedy()
    return swiat


def test_uruchomienia_stalego_zadania(zegar):
    id_ = zaloz(nazwa="Raport faktur")
    zegar.zegar.teraz = START + timedelta(hours=1)
    assert zegar.krok() == 1
    zegar.wykonawca.odpowiedz = RuntimeError("Bank nie odpowiada")
    zegar.zegar.teraz = START + timedelta(days=1, hours=1)
    assert zegar.krok() == 1
    zegar.k._kanaly.clear()
    for minuty in range(3):
        zegar.zegar.teraz = START + timedelta(days=2, hours=1, minutes=minuty)
        assert zegar.krok() == 0
    t = historia(ania(), stale_zadanie=str(id_))
    linie = [x for x in t.splitlines() if x.startswith("  · ")]
    assert len(linie) == 3
    assert "18.12.2026 09:00" in linie[0] and "komunikator nie był połączony" in linie[0] and "3 razy" in linie[0]
    assert "17.12.2026 09:00" in linie[1] and "nie wyszło" in linie[1]
    assert "16.12.2026 09:00: gotowe" in linie[2]
    jeden = historia(ania(), stale_zadanie="raport faktur", od="2026-12-17", do="2026-12-17")
    assert "17.12" in jeden and "16.12.2026" not in jeden


def test_brak_uruchomienia_ma_powod_z_zapisu(zegar, monkeypatch):
    id_ = zaloz(nazwa="Raport faktur")
    with sesja() as s:
        s.get(Rutyna, id_).utworzono = START
    zegar.zegar.teraz = START + timedelta(days=2)  # dwie pory minęły bez programu
    monkeypatch.setattr(podpowiedz_serwera, "_byl_wylaczony", lambda c, z: c < (START + timedelta(days=1)).timestamp())
    t = historia(ania(), stale_zadanie=str(id_))
    assert "16.12.2026 09:00: nie ruszyło, bo komputer był wtedy wyłączony" in t
    assert "17.12.2026 09:00: według obecnej pory miało ruszyć" in t and "zapis nie mówi czemu" in t


def test_spoznione_mowi_o_ile(zegar, monkeypatch):
    id_ = zaloz()
    monkeypatch.setattr(podpowiedz_serwera, "_byl_wylaczony", lambda c, z: True)
    zegar.zegar.teraz = START + timedelta(hours=4)
    assert zegar.krok() == 1
    t = historia(ania(), stale_zadanie=str(id_))
    assert "16.12.2026 09:00, ruszyło dopiero 12:00, bo komputer był wyłączony albo uśpiony: gotowe" in t


def test_poprzednie_jeszcze_trwa(zegar):
    id_ = zaloz()
    zegar.k.zatrzymaj()
    zegar.zegar.teraz = START + timedelta(hours=1)
    assert zegar.h.krok() == 1
    zegar.zegar.teraz = START + timedelta(days=1, hours=1)
    assert zegar.h.krok() == 0
    t = historia(ania(), stale_zadanie=str(id_))
    assert "poprzednie uruchomienie jeszcze się nie skończyło" in t


def test_cudzego_zadania_nie_widac_i_na_kanale_nie_ma_prywatnych(zegar):
    zaloz(nazwa="Tajny raport")
    zaloz(KANAL_C, nazwa="Raport dla kanału")
    obca = ania()
    obca.kto = "slack:T1:U_INNA"
    obca.gdzie = Gdzie("slack:T1:U_INNA", "slack:T1", prywatna=True)
    assert "raport" not in historia(obca, czego="raport").lower().replace("raportu", "")
    kanal = historia(ania("C1", prywatna=False), czego="raport")
    assert "Raport dla kanału" in kanal and "Tajny" not in kanal
    assert "Tajny" not in historia(ania("C2", prywatna=False), czego="raport")
    prywatnie = historia(ania(), czego="raport")
    assert "Tajny raport" in prywatnie and "Raport dla kanału" in prywatnie


def test_ciche_uruchomienie_z_powodem(zegar):
    id_ = zaloz()
    har.po_uruchomieniu(id_, ok=True, cicho=True)
    assert "nie było o czym pisać" in historia(ania(), stale_zadanie=str(id_))
