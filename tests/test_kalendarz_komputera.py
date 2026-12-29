"""Kalendarz komputera na Windowsie: wolna pora, spotkania i stałe zadania z podstawionym Outlookiem."""

# ruff: noqa: F811  (fixtury z innych testów)

import json
import sys
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from openkamil import config, kalendarz_adres, narzedzia, rutyny, spotkanie, wolna_pora
from openkamil.__main__ import migruj
from openkamil.ekran import kalendarz_komputera as kk
from openkamil.ekran import system, windows_apki, windows_skrypty
from openkamil.jezyk_okna import wersja
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa import spoznienie
from openkamil.rutyny import narzedzia_rutyn, przed_spotkaniem
from tests.system import tylko_wlasciciel
from tests.test_o_kliencie import NAZWA, firma  # noqa: F401
from tests.test_o_kliencie import praca as prywatnie
from tests.test_rutyny import START, swiat  # noqa: F401
from tests.test_rutyny_przed_spotkaniem import po, praca, zaloz
from tests.test_rutyny_slowami import ANIA, zegar  # noqa: F401
from tests.test_slack_szukaj import INNY

BRAK = "OK_BRAK|Outlook.Application|0x80040154"
ORGANIZATOR, MOZE, TAK, NIE, BEZ_ODPOWIEDZI = 1, 2, 3, 4, 5  # odpowiedzi w Outlooku
WYMAGANA, OPCJONALNA, ZASOB = 1, 2, 3  # role w Outlooku


def osoba(nazwa, adres, odpowiedz=BEZ_ODPOWIEDZI, rola=WYMAGANA, ja=False):
    return {"nazwa": nazwa, "adres": adres, "odpowiedz": odpowiedz, "rola": rola, "ja": ja}


@pytest.fixture
def outlook(monkeypatch):
    """Windows właściciela i Outlook: `stan` to otwarty, zamkniety, brak albo kod błędu startu."""
    monkeypatch.delenv("OPENKAMIL_EKRAN", raising=False)
    config.ustawienia.cache_clear()
    migruj()
    monkeypatch.setattr(sys, "platform", "linux")  # ani Mac, ani moduły samego Windowsa
    monkeypatch.setattr(system, "windows", lambda: True)
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    na_tym_systemie = {n.nazwa: n for m in (wolna_pora, spotkanie, narzedzia_rutyn) for n in m.narzedzia()}
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [na_tym_systemie.get(n.nazwa, n) for n in narzedzia.NARZEDZIA])
    o = SimpleNamespace(stan="otwarty", wydarzenia=[], pytania=[], otwarcia=0)

    def dodaj(id_, od, minut=60, tytul="Demo", **inne):
        t = od.timestamp()
        w = {"id": id_, "tytul": tytul, "od": t, "do": t + minut * 60, "caly_dzien": False, "miejsce": "",
             "notatki": "TAJNA NOTATKA", "kalendarz": "Kalendarz", "osoby": [], "powtarza": False, "stan": 1,
             "odpowiedz": 0, "zajetosc": 2, **inne}  # fmt: skip
        o.wydarzenia.append(w)
        return w

    def uruchom(skrypt, dane=None, sekundy=60, czytanie=False):
        assert skrypt is windows_skrypty.KALENDARZ and czytanie
        o.pytania.append({**dane, "sekundy": sekundy})
        zle = None
        if o.stan == "brak":
            zle = BRAK
        elif o.stan.startswith("0x"):
            zle = f"OK_BRAK|Outlook.Application|{o.stan}"
        elif o.stan == "zajety":
            return windows_apki.Wynik(False, blad={"id": "czas"}, przerwane=True)
        elif o.stan == "zamkniety":
            if dane.get("bez_otwierania"):
                zle = "OK_ZAMKNIETY|Outlook"
            else:
                o.otwarcia += 1
                o.stan = "otwarty"
        if zle:
            return windows_apki.Wynik(False, blad={"tekst": zle})
        w = [x for x in o.wydarzenia if x["od"] < dane["do"] and x["do"] > dane["od"]]
        if dane.get("krotko"):
            w = [{**x, "osoby": [], "notatki": ""} for x in w]
        kal = [{"nazwa": n, "konto": "a", "zapis": True} for n in ("Kalendarz", "Zespół")]
        return windows_apki.Wynik(True, json.dumps({"kalendarze": kal, "wydarzenia": w}))

    monkeypatch.setattr(windows_apki, "uruchom", uruchom)
    o.dodaj = dodaj
    yield o
    config.ustawienia.cache_clear()


@pytest.fixture
def podlaczony(monkeypatch):
    """Kalendarz podłączony do Kamila obok Outlooka."""
    k = SimpleNamespace(wydarzenia=[])
    monkeypatch.setattr(kalendarz_adres, "podlaczony", lambda _o: True)
    monkeypatch.setattr(kalendarz_adres, "adresy", lambda _o: set())
    monkeypatch.setattr(
        kalendarz_adres,
        "wydarzenia",
        lambda _o, od, do: [w for w in k.wydarzenia if w["od"] < do.timestamp() and w["do"] > od.timestamp()],
    )
    k.dodaj = lambda id_, od, tytul: k.wydarzenia.append(
        {"id": id_, "tytul": tytul, "od": od.timestamp(), "do": od.timestamp() + 3600, "caly_dzien": False,
         "miejsce": "", "notatki": "", "kalendarz": "Google", "osoby": [], "powtarza": False}
    )  # fmt: skip
    return k


def jutro(godzina, minuta=0):
    t = datetime.now(ZoneInfo("Europe/Warsaw")) + timedelta(days=1)
    return t.replace(hour=godzina, minute=minuta, second=0, microsecond=0)


def pora(p=None, **a):
    dzien = f"{jutro(0):%Y-%m-%d}"
    a = {"od": dzien, "do": dzien, "godziny": "8-17", "wolne_dni": True, **a}
    return narzedzia.wywolaj(p or prywatnie(), "narzedzia_wywolaj", {"nazwa": "wolna_pora", "argumenty": a})


def przygotuj(p=None, **a):
    return narzedzia.wywolaj(p or prywatnie(), "spotkanie_przygotuj", a)


def za(minut):
    return datetime.now().astimezone() + timedelta(minutes=minut)


# --- wolna pora -------------------------------------------------------------------------------------------------------
def test_wolna_pora_liczy_zajetosc_z_outlooka(outlook):
    outlook.dodaj("A", jutro(8), 120)
    outlook.dodaj("B", jutro(12), tytul="TAJNY tytuł", kalendarz="Zespół")
    outlook.stan = "zamkniety"  # człowiek pyta teraz, więc wolno otworzyć
    t, blad = pora(kalendarze_komputera=["*"])
    assert not blad, t
    assert "10:00–12:00" in t and "13:00–17:00" in t and "08:00" not in t and "TAJN" not in t
    assert outlook.otwarcia == 1
    t, _ = pora(kalendarze_komputera=["Zespół"])
    assert "08:00–12:00" in t


def test_wolne_odrzucone_i_odwolane_nie_zajmuja_czasu(outlook):
    outlook.dodaj("A", jutro(9), zajetosc=0)
    outlook.dodaj("B", jutro(10), odpowiedz=NIE)
    outlook.dodaj("C", jutro(11), stan=3)
    t, blad = pora(kalendarze_komputera=["*"])
    assert not blad and "08:00–17:00" in t, t
    outlook.dodaj("D", jutro(12), odpowiedz=TAK)
    assert "08:00–12:00" in pora(kalendarze_komputera=["*"])[0]


def test_cudze_zlecenie_nie_czyta_outlooka_i_nie_slyszy_o_macu(outlook):
    outlook.dodaj("A", jutro(8))
    t, blad = pora(prywatnie(osoba=f"slack:T1:{INNY}", kto=INNY), kalendarze_komputera=["*"])
    assert blad and "tylko w zleceniach jego właściciela" in t and "Mac" not in t
    assert not outlook.pytania


def test_bez_outlooka_mowi_prawde_i_podaje_obie_drogi(outlook):
    outlook.stan = "brak"
    t, blad = pora(kalendarze_komputera=["*"])
    assert blad and "nie ma klasycznego Outlooka" in t and "Nowy Outlook" in t
    assert "moj_kalendarz=true" in t and "kalendarz_podlacz" in t and "outlook.office.com" in t and "Mac" not in t


def test_outlook_ktory_nie_wstal_to_nie_brak_outlooka(outlook):
    outlook.stan = "0x80080005"
    t, blad = pora(kalendarze_komputera=["*"])
    assert blad and "nie dał się uruchomić" in t and "nie ma klasycznego Outlooka" not in t


# --- przygotowanie do spotkania ---------------------------------------------------------------------------------------
def test_przygotuj_z_outlooka_z_odpowiedziami_osob(firma, outlook):
    osoby = [
        osoba("Biuro", "biuro@firma.example", ja=True),
        osoba("Jan Nowicki", "jan@demo.example", TAK, OPCJONALNA),
        osoba("Ewa Lis", "ewa@demo.example", NIE),
        osoba("Sala 3", "sala3@firma.example", TAK, ZASOB),
    ]
    outlook.dodaj("N", za(10), tytul="Odrzucone", odpowiedz=NIE)
    outlook.dodaj("A", za(40), tytul=f"{NAZWA}: warunki", osoby=osoby, odpowiedz=TAK)
    t, blad = przygotuj()
    assert not blad, t
    assert f"## Spotkanie: {NAZWA}: warunki" in t and "Odrzucone" not in t
    assert "Jan Nowicki <jan@demo.example>: potwierdzone" in t  # opcjonalna osoba to nie sala
    assert "ewa@demo.example" in t and "sala3@" not in t
    assert "Ewa Lis <ewa@demo.example>: potwierdzone" not in t
    assert "płaci w 14 dni" in t


def test_przygotuj_kogos_innego_nie_zaglada_do_outlooka(firma, outlook):
    outlook.dodaj("A", za(40), tytul="Warunki")
    t, blad = przygotuj(prywatnie("D2", osoba=f"slack:T1:{INNY}", kto=INNY))
    assert blad and "Warunki" not in t and "Mac" not in t and not outlook.pytania
    t, blad = przygotuj(prywatnie("C0OGOLNY", prywatna=False))
    assert blad and "Warunki" not in t and not outlook.pytania


def test_przygotuj_bez_outlooka_podaje_droge(firma, outlook):
    outlook.stan = "brak"
    t, blad = przygotuj()
    assert blad and "Nowy Outlook" in t and "kalendarz_podlacz" in t and "Mac" not in t


def test_podlaczony_i_outlook_razem_bez_powtorek(firma, outlook, podlaczony):
    a, b = za(60), za(30)
    podlaczony.dodaj("g1", a, "Demo oferta")
    outlook.dodaj("A", a, tytul="Demo  Oferta")
    outlook.dodaj("B", b, tytul="Tylko w Outlooku")
    t, blad = przygotuj()
    assert not blad and "## Spotkanie: Tylko w Outlooku" in t, t
    assert t.casefold().count("demo oferta") == 1 and "Demo  Oferta" not in t


def test_zamkniety_outlook_otwiera_sie_dopiero_gdy_w_podlaczonym_nie_ma(firma, outlook, podlaczony):
    podlaczony.dodaj("g1", za(60), "Demo oferta")
    outlook.dodaj("B", za(30), tytul="Budżet roczny")
    outlook.stan = "zamkniety"
    t, blad = przygotuj()
    assert not blad and "## Spotkanie: Demo oferta" in t and outlook.otwarcia == 0
    assert spotkanie.NIECZYTANY in t and "windows_kalendarz" in t  # mówi, czego nie widzi
    t, blad = przygotuj(szukaj="budżet")
    assert not blad and "## Spotkanie: Budżet roczny" in t and outlook.otwarcia == 1
    assert spotkanie.NIECZYTANY not in t


def test_nowy_outlook_nie_psuje_podlaczonego_kalendarza(firma, outlook, podlaczony):
    outlook.stan = "brak"
    podlaczony.dodaj("g1", za(60), "Demo oferta")
    t, blad = przygotuj()
    assert not blad and "Demo oferta" in t and spotkanie.NIECZYTANY not in t


# --- stałe zadanie przed każdym spotkaniem ----------------------------------------------------------------------------
@pytest.fixture
def biuro(outlook, zegar, monkeypatch):
    monkeypatch.setattr(przed_spotkaniem, "_teraz", zegar.zegar)

    class Zegar(datetime):
        @classmethod
        def now(cls, tz=None):
            return zegar.zegar().astimezone(tz)

    monkeypatch.setattr(narzedzia_rutyn, "datetime", Zegar)
    outlook.za = lambda minut: START + timedelta(minutes=minut)
    return outlook


def test_zegar_nigdy_nie_otwiera_outlooka(biuro, zegar):
    biuro.stan = "zamkniety"
    t, blad = zaloz()
    assert not blad and "zamkniętego Outlooka sam nie otwieram" in t and "Mac" not in t, t
    assert biuro.otwarcia == 1 and rutyny.lista()[0]["przed_spotkaniem"]  # raz, bo człowiek właśnie o to prosi
    biuro.pytania.clear()
    biuro.dodaj("A", biuro.za(60))
    assert po(zegar, 40) == 1
    biuro.stan = "zamkniety"
    po(zegar, 180)
    assert len(biuro.pytania) > 2 and all(q["bez_otwierania"] and q["krotko"] for q in biuro.pytania)
    assert biuro.otwarcia == 1


def test_zamkniety_outlook_nie_gubi_kartki(biuro, zegar):
    assert not zaloz()[1]
    biuro.dodaj("A", biuro.za(300), tytul="Demo oferta")
    po(zegar, 30)
    biuro.stan = "zamkniety"
    assert po(zegar, 265) == 0
    assert po(zegar, 285) == 1
    assert "Demo oferta" in zegar.wykonawca.zlecenia[-1].nota
    assert po(zegar, 400) == 0


def test_dlugo_zamkniety_outlook_daje_jeden_ludzki_alarm(biuro, zegar):
    assert not zaloz()[1]
    biuro.stan = "zamkniety"
    zegar.zegar.teraz += timedelta(days=8)
    for _ in range(20):
        zegar.zegar.teraz += timedelta(minutes=5)
        zegar.krok()
    [alarm] = zegar.kanal.w_rozmowie("D1")
    assert "Outlook jest zamknięty" in alarm and "Ustawienia → Aplikacje i poczta → Kalendarz" in alarm
    assert biuro.otwarcia == 0


def test_alarm_ma_wersje_angielska():
    from openkamil.jezyk_okna import dwa

    assert wersja(dwa(kk.ZAMKNIETY_ZA_DLUGO), True).startswith("Outlook is closed")


def test_bez_outlooka_nie_zaklada_i_podaje_droge(biuro, zegar):
    biuro.stan = "brak"
    t, blad = zaloz()
    assert blad and "Nowy Outlook" in t and "kalendarz_podlacz" in t and "codziennie o 7:30" in t and "Mac" not in t
    assert not rutyny.lista()


def test_cudzej_osobie_na_windowsie_nie_wspomina_maca(biuro, zegar):
    t, blad = zaloz(praca(osoba=ANIA))
    assert blad and "podłączonego kalendarza" in t and "Mac" not in t and not biuro.pytania


def test_stale_zadanie_z_obu_kalendarzy(biuro, zegar, podlaczony):
    biuro.stan = "zamkniety"
    assert not zaloz()[1]
    assert biuro.otwarcia == 0  # podłączony kalendarz wystarcza na start
    biuro.stan = "otwarty"
    podlaczony.dodaj("g1", biuro.za(60), "Z Google")
    biuro.dodaj("A", biuro.za(60), tytul="Z Google")
    biuro.dodaj("B", biuro.za(120), tytul="Z Outlooka")
    assert po(zegar, 45) == 1
    assert po(zegar, 105) == 1 and "Z Outlooka" in zegar.wykonawca.zlecenia[-1].nota
    biuro.stan = "0x80080005"  # Outlook się zaciął: podłączony dalej działa, bez alarmu
    podlaczony.dodaj("g2", biuro.za(240), "Drugie z Google")
    assert po(zegar, 225) == 1 and "Drugie z Google" in zegar.wykonawca.zlecenia[-1].nota


# --- zapamiętane terminy ----------------------------------------------------------------------------------------------
def test_zapamietane_terminy_bez_szczegolow_i_tylko_dla_wlasciciela(outlook):
    outlook.dodaj("A", za(60), osoby=[osoba("Jan", "jan@demo.example")], miejsce="Sala 3")
    teraz = za(0)
    assert [w["id"] for w in kk.do_sprawdzania(teraz, teraz + timedelta(hours=2))] == ["A"]
    p = config.ustawienia().katalog_danych / kk.PLIK
    tylko_wlasciciel(p)
    [w] = json.loads(p.read_text(encoding="utf-8"))["wydarzenia"]
    assert not {"osoby", "notatki", "miejsce"} & set(w)


def test_zajety_outlook_korzysta_tylko_ze_swiezego_odczytu(outlook, monkeypatch):
    outlook.dodaj("A", za(60))
    teraz = za(0)
    kk.do_sprawdzania(teraz, teraz + timedelta(hours=2))
    outlook.stan = "zajety"
    assert kk.do_sprawdzania(teraz, teraz + timedelta(hours=2))
    minelo = time.time() + 2 * 3600
    monkeypatch.setattr(kk, "time", SimpleNamespace(time=lambda: minelo))
    with pytest.raises(BladPamieci, match="Przerwałem"):
        kk.do_sprawdzania(teraz, teraz + timedelta(hours=2))
    outlook.stan = "zamkniety"  # zamkniętego nikt nie zmienia, więc zapis sprzed godzin jest dobry
    assert kk.do_sprawdzania(teraz, teraz + timedelta(hours=2))


def test_uszkodzony_zapis_to_brak_zapisu(outlook):
    (config.ustawienia().katalog_danych / kk.PLIK).write_text("{", encoding="utf-8")
    outlook.stan = "zamkniety"
    with pytest.raises(BladPamieci, match="Outlook jest zamknięty"):
        kk.do_sprawdzania(za(0), za(60))


# --- słowa w opisach --------------------------------------------------------------------------------------------------
def test_opisy_mowia_o_tym_komputerze(outlook, monkeypatch):
    def opisy():
        for m in (wolna_pora, spotkanie, narzedzia_rutyn):
            for n in m.narzedzia():
                yield repr([getattr(n, k) for k in getattr(n, "__slots__", None) or vars(n)])

    razem = " ".join(opisy())
    assert "Mac" not in razem and "mac_kalendarz" not in razem
    assert "windows_kalendarz" in razem and "kalendarze_komputera" in razem
    monkeypatch.setattr(system, "windows", lambda: False)
    razem = " ".join(opisy())
    assert "Outlook" not in razem and "kalendarze_maca" in razem and "Kalendarza na Macu właściciela" in razem
