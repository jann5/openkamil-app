"""Rzadkie komunikaty programu w języku osoby: stałe zadania, zgody macOS, powrót do wątku, pierwsza odpowiedź osobie
z zespołu. Na początku strażnik całej klasy: zdanie z `dwa` bez angielskiej wersji po cichu zostałoby po polsku."""

import ast
import importlib
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import openkamil
from openkamil import dostepy, dwa_teksty, zgody
from openkamil.db import sesja
from openkamil.ekran import dostepy_mac, mac_apki, zgody_mac
from openkamil.ekran.narzedzia_ekranu import brak_zgody
from openkamil.jezyk_okna import dwa, miejsce_w_aplikacji
from openkamil.narzedzia import Praca
from openkamil.rozmowa import Rozmowa, dziennik, obsluga
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie, Zlecenie
from openkamil.rutyny import harmonogram
from openkamil.zespol import Zespol, odpowiedz_nieznany_wlasciciel, odpowiedz_prosba
from tests.test_kolejka_trwala import Kanal
from tests.test_przypomnienia import _bez_internetu
from tests.test_rutyny import START, swiat, zaloz  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

SRC = Path(openkamil.__file__).parent
PO_ANGIELSKU = "Please send me the price list every morning, thank you."


def _wzory(plik: Path):
    """Wzory podane w `dwa` wprost albo przez stałą modułu. Wybór z kilku napisów (`a if x else b`) liczy się w całości."""
    drzewo = ast.parse(plik.read_text("utf-8"))
    modul = None
    for w in ast.walk(drzewo):
        if not (isinstance(w, ast.Call) and getattr(w.func, "id", "") == "dwa" and w.args):
            continue
        do_sprawdzenia = [w.args[0]]
        while do_sprawdzenia:
            a = do_sprawdzenia.pop()
            if isinstance(a, ast.IfExp):
                do_sprawdzenia += [a.body, a.orelse]
            elif isinstance(a, ast.Constant):
                yield w.lineno, a.value
            elif isinstance(a, ast.Name) and a.id.lstrip("_").isupper():
                nazwa = ".".join(("openkamil", *plik.relative_to(SRC).with_suffix("").parts)).removesuffix(".__init__")
                modul = modul or importlib.import_module(nazwa)
                if isinstance(wzor := getattr(modul, a.id, None), str):
                    yield w.lineno, wzor


def test_kazde_zdanie_w_dwoch_jezykach_ma_angielska_wersje():
    znalezione, bez = 0, []
    for plik in sorted(SRC.rglob("*.py")):
        if "dwa(" not in (tekst := plik.read_text("utf-8")) or "jezyk_okna" not in tekst:
            continue
        for linia, wzor in _wzory(plik):
            znalezione += 1
            zdanie = dwa(wzor, *["7"] * wzor.count("{}"))
            if zdanie.en == str(zdanie) and any(z.isalpha() for z in wzor.replace("{}", "")):
                bez.append(f"{plik.relative_to(SRC)}:{linia} {wzor[:90]}")
    assert znalezione > 200 and bez == []


# --- zgody macOS --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("zgoda", sorted(zgody_mac.ZGODY))
def test_brak_zgody_macos_mowi_po_angielsku_gdzie_kliknac(zgoda, monkeypatch):
    monkeypatch.setattr(zgody_mac, "odmowiono", lambda _z: False)
    nazwa_en = zgody_mac.ZGODY[zgoda].en[0]
    pelny, prosba = brak_zgody(zgoda).en, dostepy.prosba(dostepy_mac.dostep(zgoda)).en
    assert f"zgoda={zgoda}" in pelny  # model wie, co wywołać
    na_karcie = dwa_teksty.bez_wskazowek(pelny, ["ekran_popros_o_zgode"])
    assert "ekran_popros" not in na_karcie
    for t in (na_karcie, prosba):
        assert f"System Settings › Privacy & Security › {nazwa_en}" in t and "Ustawienia" not in t


def test_kalendarz_bez_zgody_po_angielsku_i_po_polsku(monkeypatch):
    monkeypatch.setattr(zgody_mac, "odmowiono", lambda _z: False)
    for stan in (0, 1, 4):
        t = mac_apki._bez_zgody("kalendarz", stan)
        assert "Calendars" in t.en and "zgod" not in t.en.replace("ekran_popros_o_zgode with zgoda", "").lower()
        assert "Kalendarze" in str(t) and "Settings" not in str(t)


# --- czemu Kamil pyta -----------------------------------------------------------------------------------------------------
def test_powod_pytania_i_miejsce_ustawienia_po_angielsku(zegar):  # noqa: F811
    d = zgody.Dzialanie(
        rodzaj="mail", kto="slack:T1:U_ANIA", odbiorcy=("mail:jan@firma.pl",), tytul="Oferta", tresc="100 zł"
    )
    powod = zgody.ocen(d).powod
    assert "brak zgody stałej" in str(powod)
    assert "external address" in powod.en and "no standing permission" in powod.en and "zgod" not in powod.en
    assert "Settings › " in miejsce_w_aplikacji(zgody.SWOBODA_GDZIE).en


# --- stałe zadania --------------------------------------------------------------------------------------------------------
def test_przypomnienie_w_jezyku_prosby(zegar):  # noqa: F811
    wynik, blad = wywolaj(praca("remind me in 10 minutes about the bank"), "przypomnienie_ustaw", tekst="call the bank")
    assert not blad, wynik
    zegar.przewin(START + timedelta(hours=1), co=timedelta(minutes=1))
    assert zegar.kanal.teksty("1.1") == ["⏰ Reminder: call the bank"]


def test_spoznione_przypomnienie_w_jezyku_prosby(zegar):  # noqa: F811
    wywolaj(praca("remind me at 9 about the bank"), "przypomnienie_ustaw", tekst="call the bank")
    zegar.zegar.teraz = START + timedelta(hours=5)
    zegar.krok()
    (t,) = zegar.kanal.teksty("1.1")
    assert t.startswith("⏰ Reminder: call the bank") and "Kamil was off then" in t
    assert "server plans" not in t  # bez sprzedaży serwerów przypomnienie o nich nie mówi


def test_przypomnienie_po_przerwie_w_internecie_w_jezyku_prosby(zegar):  # noqa: F811
    wywolaj(praca("remind me in 10 minutes about tea"), "przypomnienie_ustaw", tekst="tea")
    siec, _ = _bez_internetu(zegar)
    zegar.przewin(START + timedelta(hours=1), co=timedelta(minutes=1))
    siec[0] = True
    zegar.przewin(START + timedelta(hours=2), co=timedelta(minutes=1))
    (t,) = zegar.kanal.teksty("1.1")
    assert t.startswith("⏰ Late reminder from 8:10: tea.") and "offline" in t


@pytest.mark.parametrize("slowa", [PO_ANGIELSKU, "Wysyłaj mi codziennie rano cennik, dziękuję bardzo."])
def test_alarm_stalego_zadania_w_jezyku_autora(swiat, slowa):  # noqa: F811
    id_ = zaloz()
    with sesja() as s:
        r = s.get(harmonogram.Rutyna, id_)
        m = Miejsce(r.kanal, r.zespol, r.rozmowa, "")
        zdarzenie = Zdarzenie(m.kanal, m.zespol, m.rozmowa, "0.1", Rodzaj.WIADOMOSC, "0.1", r.wlasciciel, slowa)
        dziennik.dopisz(s, zdarzenie, "0.1")
    r = Rozmowa(swiat.kanal, lambda zl: "ok")
    for _ in range(harmonogram.PROG_ALARMU):
        harmonogram.po_uruchomieniu(id_, ok=False, blad=None, rozmowa=r)
    t = swiat.kanal.nowe[-1][1]
    if slowa == PO_ANGIELSKU:
        assert "failed 2 times in a row" in t and "Check the AI account" in t and "Stałe" not in t
    else:
        assert "nie zadziałało 2 razy z rzędu" in t and "Sprawdź konto AI" in t


@pytest.mark.parametrize("miejsce", [Miejsce("slack", "T1", "D1", "1.1"), None])
@pytest.mark.parametrize("po_en", [True, False])
def test_karta_ze_stalego_zadania_w_jezyku_w_ktorym_je_zalozono(zegar, miejsce, po_en):  # noqa: F811
    """Uruchomienie nie ma świeżych słów osoby, a treść zadania układa Kamil: karta mówi językiem założenia."""
    id_ = zaloz(slowa=PO_ANGIELSKU if po_en else "Wysyłaj mi codziennie rano cennik, dziękuję bardzo.")
    p = Praca(gdzie=SimpleNamespace(osoba="U_ANIA"), przeglad=False, kto="U_ANIA", miejsce=miejsce)
    p.rutyna = id_
    assert p.en is po_en
    p.slowa = ("zmień to proszę na jutro",) if po_en else ("Please change this one to tomorrow",)
    assert p.en is not po_en, "słowa z tej rozmowy są ważniejsze niż założenie zadania"


# --- powrót do wątku i osoba z zespołu ------------------------------------------------------------------------------------
def test_nota_powrotu_do_watku_w_jezyku_osoby_a_nie_klikajacego(zegar, monkeypatch):  # noqa: F811
    monkeypatch.setattr(obsluga.Rozmowa, "_zlec", lambda *a, **k: None, raising=False)
    kanal = Kanal()
    r = Rozmowa(kanal, lambda zl: "ok")
    m = Miejsce("slack", "T1", "C1", "7.1")
    nota = dwa("Zmieniam zadanie: „{}”", "raport")
    r.wznow(m, "U_SZEF", nota, "x", od_innej="U_BOB", slowa=PO_ANGIELSKU)
    r.wznow(m, "U_SZEF", nota, "x", od_innej="U_OLA", slowa="Wyślij mi cennik, proszę, dziękuję.")
    assert [t for t in kanal.teksty("7.1") if t != "ok"][:2] == [
        "Changing the task: “raport”",
        "Zmieniam zadanie: „raport”",
    ]


def _bramka(tmp_path, tekst: str):
    z = Zespol(tmp_path, "https://openkamil.example", lambda _team: "UWLASC", lambda: "Firma")
    return z.bramka(lambda zl: "zrobione")(
        Zlecenie(Miejsce("slack", "T1", "C1", "1.0"), "UBOB", tekst, [], prywatna=False)
    )


def test_pierwsza_odpowiedz_osobie_z_zespolu_w_jej_jezyku(tmp_path):
    en, pl = _bramka(tmp_path, PO_ANGIELSKU), _bramka(tmp_path, "zrób mi zestawienie faktur")
    assert en.przycisk.etykieta == "Connect your AI" and "“Connect your AI”" in en.tekst and "<@UWLASC>" in en.tekst
    assert not set("ąćęłńśźż") & set(en.tekst)
    assert pl.przycisk.etykieta == "Połącz swoje AI" and pl.tekst.startswith(
        "Tutaj pracuję na koncie AI <@UWLASC>, więc"
    )


@pytest.mark.parametrize("kanal", ["slack", "teams", "email"])
@pytest.mark.parametrize(
    "w", [(None, "osoba", 0, 0), (None, "zespol", 0, 0), (1, "", 1, 0), (1, "", 1, 1), (1, "", 0, 0)]
)
def test_kazdy_wariant_odpowiedzi_osobie_z_zespolu_ma_angielski(kanal, w):
    wynik = SimpleNamespace(szkic=w[0], powod=w[1], powiadomiony=w[2], powtorka=w[3])
    teksty = [odpowiedz_prosba("<@U1>", wynik, kanal), odpowiedz_nieznany_wlasciciel("Bob", kanal)]
    teksty += [odpowiedz_nieznany_wlasciciel(None, kanal), odpowiedz_nieznany_wlasciciel(None, kanal, "docker x")]
    for t in teksty:
        assert not set("ąćęłńóśźż") & set(t.en) and "{}" not in t and "  " not in t
