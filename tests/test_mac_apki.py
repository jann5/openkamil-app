"""Kalendarz, Kontakty, powiadomienie i schowek na Macu właściciela: bez prawdziwego macOS (skrypty podmienione)."""

import json
import subprocess
import sys
from datetime import datetime

import pytest

from openkamil import config, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.dwa_teksty import DLA_MODELU
from openkamil.ekran import kalendarz_zmiany, mac_apki
from openkamil.ekran import zgody_mac as zm
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce


def _ts(s):
    return datetime.fromisoformat(s).astimezone().timestamp()


WYDARZENIA = [
    {
        "id": "B",
        "tytul": "Przegląd budżetu",
        "od": _ts("2026-12-22T14:00"),
        "do": _ts("2026-12-22T15:00"),
        "caly_dzien": False,
        "miejsce": "",
        "notatki": "",
        "kalendarz": "Praca",
        "osoby": [],
        "powtarza": True,
    },
    {
        "id": "A",
        "tytul": "Spotkanie z Kowalskim",
        "od": _ts("2026-12-22T09:00"),
        "do": _ts("2026-12-22T10:00"),
        "caly_dzien": False,
        "miejsce": "Biuro",
        "notatki": "umowa",
        "kalendarz": "Praca",
        "osoby": [{"nazwa": "Jan Kowalski", "adres": "jan@firma.pl", "stan": 2}],
        "powtarza": False,
    },
]
KALENDARZE = [{"nazwa": "Praca", "konto": "iCloud", "zapis": True}, {"nazwa": "Święta", "konto": "", "zapis": False}]


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.delenv("OPENKAMIL_EKRAN", raising=False)
    config.ustawienia.cache_clear()
    migruj()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    stan = {"kalendarz": 3, "kontakty": 3, "zaproszenia": True, "skrypty": [], "zapisane": [], "osa": []}
    stan |= {"wydarzenia": WYDARZENIA, "zepsute": []}

    def jxa(skrypt, *argumenty, czas=30):
        for zgoda, sprawdz in zm._JXA_STAN.items():
            if skrypt is sprawdz:
                return str(stan[zgoda])
        dane = json.loads(argumenty[0]) if argumenty else {}
        stan["skrypty"].append(dane)
        if skrypt is mac_apki._CZYTAJ_KALENDARZ:
            if stan["kalendarz"] != 3:
                return json.dumps({"stan": stan["kalendarz"]})
            return json.dumps({"kalendarze": KALENDARZE, "wydarzenia": stan["wydarzenia"]})
        if skrypt is kalendarz_zmiany._SPRAWDZ:
            if stan["kalendarz"] != 3:
                return json.dumps({"stan": stan["kalendarz"]})
            w = [{**x, "zapis": x["kalendarz"] != "Święta"} for x in stan["wydarzenia"]]
            jest = [next((x for x in w if x["id"] == q["id"] and q["od"] in (None, x["od"])), None) for q in dane["id"]]
            obok = [[x for x in w if x["od"] < do and od < x["do"]] for od, do in dane["okna"]]
            return json.dumps({"kalendarze": KALENDARZE, "jest": jest, "obok": obok})
        if skrypt is kalendarz_zmiany._ZAPISZ:
            if dane.get("tytul") in stan["zepsute"]:
                return json.dumps({"blad": "kalendarz odmówił"})
            stan["zapisane"].append(dane)
            return json.dumps({"id": dane.get("id", "NOWE"), "uid": "UID-1", "kalendarz": "Praca"})
        if skrypt is mac_apki._KONTAKTY:
            if stan["kontakty"] not in (3, 4):
                return json.dumps({"stan": stan["kontakty"]})
            osoby = [
                {
                    "imie": "Jan",
                    "nazwisko": "Kowalski",
                    "firma": "Firma",
                    "stanowisko": "Prezes",
                    "maile": ["jan@firma.pl"],
                    "telefony": ["+48 600 000 000"],
                }
            ]
            return json.dumps({"osoby": osoby, "razem": 1})
        raise AssertionError("nieznany skrypt")

    def run(cmd, *a, **kw):
        stan["osa"].append(cmd)
        if cmd[0] == "/usr/bin/pbpaste":
            return subprocess.CompletedProcess(cmd, 0, stdout=b"faktura 12/2026", stderr=b"")
        if cmd[0] == "/usr/bin/pbcopy":
            stan["schowek"] = kw["input"].decode()
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(zm, "jxa", jxa)
    monkeypatch.setattr(zm, "stan", lambda z: stan["zaproszenia"] if z == zm.ZAPROSZENIA else True)
    monkeypatch.setattr(mac_apki.subprocess, "run", run)
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T", autor="U"),
        kto="slack:T:U",
        miejsce=Miejsce("slack", "T", "C", "1"),
        slowa=("umów spotkanie",),
    )
    return stan, p


def call(p, nazwa, **args):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": args})


def test_kalendarz_czyta_bez_karty_po_kolei_z_szukaniem(mac):
    stan, p = mac
    t, blad = call(p, "mac_kalendarz", od="2026-12-22", do="2026-12-23")
    assert not blad
    assert t.index("Spotkanie z Kowalskim") < t.index("Przegląd budżetu")  # po godzinie, nie po kolejności z macOS
    assert "2026-12-22 09:00–10:00" in t and "Jan Kowalski" in t and "(powtarza się)" in t
    assert "Święta (tylko odczyt)" in t and not p.szkice
    t, _ = call(p, "mac_kalendarz", od="2026-12-22", do="2026-12-23", szukaj="budżet")
    assert "Przegląd budżetu" in t and "Kowalskim" not in t
    t, blad = call(p, "mac_kalendarz", kalendarz="Prywatny")
    assert blad and "Praca" in t
    assert call(p, "mac_kalendarz", od="2026-01-01", do="2026-12-31")[1]  # za długi okres: podziel


def test_kalendarz_szuka_po_slowach_i_mowi_gdy_pasuje_tylko_czesc(mac):
    stan, p = mac
    for szukaj in ("kowalski spotkania", "umowę biuro", "jan@firma.pl"):  # kolejność i odmiana, notatki, osoby
        t, blad = call(p, "mac_kalendarz", od="2026-12-22", szukaj=szukaj)
        assert not blad and "Spotkanie z Kowalskim" in t and "budżetu" not in t and "Najbliższe" not in t, szukaj
    t, _ = call(p, "mac_kalendarz", od="2026-12-22", szukaj="budżet Nowak")
    assert "Najbliższe" in t and "Przegląd budżetu" in t and "Kowalskim" not in t
    t, blad = call(p, "mac_kalendarz", od="2026-12-22", szukaj="dentysta")
    assert not blad and "Nic nie pasuje do „dentysta”" in t and "wstecz" in t
    od, do = (datetime.fromisoformat(call_do) for call_do in ("2026-12-22", "2027-03-24"))
    assert (do - od).days == mac_apki.MAKS_DNI and "2027-03-24" in t  # bez „do” szuka w całym dozwolonym okresie


@pytest.mark.parametrize(
    ("stan_macos", "slowo"), [(0, "ekran_popros_o_zgode"), (2, "ekran_popros_o_zgode"), (4, "Pełny dostęp"), (1, "MDM")]
)
def test_brak_zgody_kalendarza_mowi_co_wlaczyc(mac, stan_macos, slowo):
    stan, p = mac
    stan["kalendarz"] = stan_macos
    t, blad = call(p, "mac_kalendarz")
    assert blad and slowo in t
    if slowo == "ekran_popros_o_zgode":
        assert "zgoda=kalendarz" in t and "Kalendarze" in t


def test_nowe_wydarzenie_z_zaproszeniem_dopiero_po_karcie(mac):
    stan, p = mac
    t, blad = call(
        p,
        "mac_kalendarz_zmien",
        akcja="dodaj",
        tytul="Umowa",
        od="2026-12-22T10:00",
        zaproszeni="jan@firma.pl, ola@firma.pl",
    )
    assert not blad and not stan["zapisane"]
    sz = szkice.szkic(p.szkice[0])
    assert sz.podglad.startswith("Tytuł: Umowa") and "jan@firma.pl, ola@firma.pl" in sz.podglad
    assert "wt. 22.12.2026, 10:00–11:00" in sz.podglad
    r = szkice.zatwierdz(p.szkice[0], p.kto)
    assert r.ok and "Zaproszeni: jan@firma.pl, ola@firma.pl" in r.tekst
    assert stan["zapisane"][0]["tytul"] == "Umowa"
    zapros = [c for c in stan["osa"] if c[0] == "/usr/bin/osascript"]
    assert zapros and zapros[0][-3:] == ["UID-1", "jan@firma.pl", "ola@firma.pl"]


def test_zaproszenie_bez_automatyzacji_zapisuje_wydarzenie_i_mowi_co_dalej(mac):
    stan, p = mac
    stan["zaproszenia"] = False
    call(
        p,
        "mac_kalendarz_zmien",
        akcja="dodaj",
        tytul="Umowa",
        od="2026-12-22T10:00",
        zaproszeni="jan@firma.pl",
    )
    r = szkice.zatwierdz(p.szkice[0], p.kto)
    assert r.ok and "Zaproszeń jeszcze nie wysłałem" in r.tekst and "zgoda=" not in r.tekst  # karta dla człowieka
    dla_modelu = r.szkic.argumenty[DLA_MODELU]
    assert "zgoda=zaproszenia" in dla_modelu and "akcja=zapros" in dla_modelu and "id=NOWE" in dla_modelu
    assert not [c for c in stan["osa"] if c[0] == "/usr/bin/osascript"]


def test_zmiana_i_zle_dane(mac):
    stan, p = mac
    assert call(p, "mac_kalendarz_zmien", akcja="zmien", tytul="X", zgoda_czlowieka="x")[1]  # bez id
    assert call(p, "mac_kalendarz_zmien", akcja="dodaj", tytul="X", od="jutro", zgoda_czlowieka="x")[1]
    assert call(p, "mac_kalendarz_zmien", akcja="zapros", id="A", zaproszeni="Jan", zgoda_czlowieka="x")[1]
    t, blad = call(
        p,
        "mac_kalendarz_zmien",
        akcja="zmien",
        id="A",
        od="2026-12-22T11:00",
        do="2026-12-22T12:00",
        zgoda_czlowieka="przesuń",
    )
    assert not blad and not p.szkice, t  # własny kalendarz osoby, na jej zlecenie: od razu
    assert stan["zapisane"][-1]["id"] == "A" and "tytul" not in stan["zapisane"][-1]


def test_kontakty_powiadomienie_schowek(mac, monkeypatch):
    stan, p = mac
    t, blad = call(p, "mac_kontakty", szukaj="Kowalski")
    assert not blad and "Jan Kowalski (Prezes, Firma)" in t and "jan@firma.pl" in t
    stan["kontakty"] = 2
    t, blad = call(p, "mac_kontakty", szukaj="Kowalski")
    assert blad and "zgoda=kontakty" in t

    monkeypatch.setattr(config.ustawienia(), "przegladarka_most", "")
    t, blad = call(p, "mac_powiadom", tekst="Skończyłem raport kosztów")
    assert not blad and stan["osa"][-1][-1] == "Skończyłem raport kosztów"

    t, blad = call(p, "mac_schowek")
    assert not blad and "faktura 12/2026" in t
    t, blad = call(p, "mac_schowek", akcja="zapisz", tekst="Dzień dobry")
    assert not blad and stan["schowek"] == "Dzień dobry"


def test_tylko_wlasciciel_na_jego_macu(mac):
    _, p = mac
    kolega = narzedzia.Praca(Gdzie("slack:T:KOLEGA"), kto="slack:T:KOLEGA")
    for n in ("mac_kalendarz", "mac_kalendarz_zmien", "mac_kontakty", "mac_powiadom", "mac_schowek"):
        t = narzedzia._po_nazwie(n)
        assert t is not None and t.dostepne(p)
        assert not t.dostepne(kolega)
        assert not t.dostepne(narzedzia.Praca(Gdzie(), przeglad=True))


def test_popros_o_zgode_zna_nowe_zgody(mac, monkeypatch):
    from openkamil import dostepy
    from openkamil.ekran import dostepy_mac
    from openkamil.ekran import narzedzia_ekranu as ne

    _, p = mac
    monkeypatch.setattr(ne.zm, "stan", lambda z: False)
    monkeypatch.setattr(zm, "popros_systemowo", lambda z: None)
    otwarte = []
    monkeypatch.setattr(zm, "otworz_ustawienia", otwarte.append)
    monkeypatch.setattr(zm, "ustawienia_na_ekranie", lambda: True)
    monkeypatch.setattr(zm, "odmowiono", lambda _z: False)
    monkeypatch.setattr(zm, "bezczynnosc_s", lambda: 0)
    monkeypatch.setattr(ne, "CZEKAJ_NA_ZGODE_S", 0)
    t = ne._popros_o_zgode(p, {"zgoda": "kalendarz"})
    assert otwarte == ["kalendarz"] and "Kalendarze" in t
    assert "Pełny dostęp" in dostepy.prosba(dostepy_mac.dostep("kalendarz"))
    assert "Kalendarz" in dostepy.prosba(dostepy_mac.dostep("zaproszenia"))
