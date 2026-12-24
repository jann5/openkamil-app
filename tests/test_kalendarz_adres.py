"""Kalendarz z adresu iCal: co jest w pliku, kto go widzi i gdzie leży jego adres."""

# ruff: noqa: F811  (fixtury z innych testów)

import json
import logging
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from openkamil import config, dane_osoby, ical, kalendarz_adres, klucz_serwera, narzedzia, telefon_api, zrodla
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as np
from openkamil.przegladarka import strona, wybor
from openkamil.rutyny import przed_spotkaniem
from tests.test_serwer_eksport import _paczka, dane  # noqa: F401
from tests.test_serwer_poczta import SZEF, api, serwer  # noqa: F401

PL = ZoneInfo("Europe/Warsaw")
OLA = "slack:T1:U0OLA4567"
ADRES = "https://calendar.google.com/calendar/ical/szef%40firma.example/private-tajne0123456789/basic.ics"
TAJNE = "tajne0123456789"


def plik(*wydarzenia, naglowek="X-WR-CALNAME:Praca\nX-WR-TIMEZONE:Europe/Warsaw\n"):
    srodek = "".join(f"BEGIN:VEVENT\n{w.strip()}\nEND:VEVENT\n" for w in wydarzenia)
    return f"BEGIN:VCALENDAR\nVERSION:2.0\n{naglowek}{srodek}END:VCALENDAR\n".replace("\n", "\r\n")


def okres(tekst, od, do, strefa=PL):
    k = ical.czytaj(tekst, strefa)
    w = ical.w_okresie(
        k, datetime.fromisoformat(od).replace(tzinfo=PL), datetime.fromisoformat(do).replace(tzinfo=PL), PL
    )
    return [(x["tytul"], f"{datetime.fromtimestamp(x['od'], PL):%m-%d %H:%M}") for x in w]


# --- plik -------------------------------------------------------------------------------------------------------------
def test_cykliczne_z_wyjatkami_przesunieciem_i_zmiana_czasu():
    t = plik(
        "UID:a\nSUMMARY:Status\nDTSTART;TZID=Europe/Warsaw:20261013T100000\nDTEND;TZID=Europe/Warsaw:20261013T110000\n"
        "RRULE:FREQ=WEEKLY;BYDAY=TU;UNTIL=20261110T225959Z\nEXDATE;TZID=Europe/Warsaw:20261020T100000",
        "UID:a\nSUMMARY:Status przesunięty\nRECURRENCE-ID:20261103T090000Z\nDTSTART:20261104T130000Z\nDTEND:20261104T140000Z",
    )
    assert okres(t, "2026-10-01", "2026-12-01") == [
        ("Status", "10-13 10:00"),
        ("Status", "10-27 10:00"),  # po zmianie czasu nadal o 10
        ("Status przesunięty", "11-04 14:00"),
        ("Status", "11-10 10:00"),
    ]
    assert okres(t, "2026-11-03", "2026-11-04") == []


def test_odwolane_powtorzenie_i_odwolane_wydarzenie_znikaja():
    t = plik(
        "UID:a\nSUMMARY:X\nDTSTART:20261201T090000Z\nDURATION:PT30M\nRRULE:FREQ=DAILY;COUNT=3",
        "UID:a\nSUMMARY:X\nSTATUS:CANCELLED\nRECURRENCE-ID:20261202T090000Z\nDTSTART:20261202T090000Z",
        "UID:b\nSUMMARY:Y\nSTATUS:CANCELLED\nDTSTART:20261201T120000Z",
    )
    assert okres(t, "2026-12-01", "2026-12-20") == [("X", "12-01 10:00"), ("X", "12-03 10:00")]


def test_calodniowe_trwajace_i_puste_granice():
    t = plik("UID:u\nSUMMARY:Urlop\nDTSTART;VALUE=DATE:20261221\nDTEND;VALUE=DATE:20261224")
    k = ical.czytaj(t, PL)
    (w,) = ical.w_okresie(k, datetime(2026, 12, 23, 12, tzinfo=PL), datetime(2026, 12, 25, tzinfo=PL), PL)
    assert w["caly_dzien"] and datetime.fromtimestamp(w["do"], PL) == datetime(2026, 12, 24, tzinfo=PL)
    assert okres(t, "2026-12-24", "2026-12-25") == [] == okres(t, "2026-12-20", "2026-12-21")


OUTLOOK = """BEGIN:VTIMEZONE
TZID:Strefa firmowa 7
BEGIN:STANDARD
DTSTART:16010101T030000
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=10
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE
"""


def test_wlasna_strefa_z_pliku_outlooka():
    t = plik(
        "UID:o\nSUMMARY:Oferta\nDTSTART;TZID=Strefa firmowa 7:20261222T090000\nDTEND;TZID=Strefa firmowa 7:20261222T100000",
        "UID:l\nSUMMARY:Lato\nDTSTART;TZID=Strefa firmowa 7:20260722T090000\nDTEND;TZID=Strefa firmowa 7:20260722T100000",
        naglowek=OUTLOOK,
    )
    assert okres(t, "2026-12-01", "2026-12-31", ZoneInfo("UTC")) == [("Oferta", "12-22 09:00")]
    assert okres(t, "2026-07-01", "2026-07-31", ZoneInfo("UTC")) == [("Lato", "07-22 09:00")]


def test_osoby_zlamane_wiersze_i_przypomnienie_w_srodku():
    t = plik(
        "UID:s\nSUMMARY:Umowa\\, druga\n  część\nDTSTART:20261222T090000Z\nDTEND:20261222T100000Z\n"
        "DESCRIPTION:linia\\nnastępna\nTRANSP:TRANSPARENT\n"
        'ATTENDEE;CN="Nowicki: Jan";PARTSTAT=ACCEPTED:mailto:jan@demo.example\n'
        "ATTENDEE;CUTYPE=RESOURCE;CN=Sala 3;PARTSTAT=ACCEPTED:mailto:sala@firma.example\n"
        "BEGIN:VALARM\nDESCRIPTION:To nie notatka\nDURATION:PT5M\nEND:VALARM"
    )
    k = ical.czytaj(t, PL)
    (w,) = ical.w_okresie(k, datetime(2026, 12, 22, tzinfo=PL), datetime(2026, 12, 23, tzinfo=PL), PL)
    assert (w["tytul"], w["notatki"], w["wolny"]) == ("Umowa, druga część", "linia\nnastępna", True)
    assert [(o["nazwa"], o["adres"], o["stan"], o["typ"]) for o in w["osoby"]] == [
        ("Nowicki: Jan", "jan@demo.example", 2, 1),
        ("Sala 3", "sala@firma.example", 2, 3),
    ]


def test_zepsuty_wpis_i_dziwne_powtorzenie_nie_psuja_reszty():
    t = plik(
        "UID:z\nSUMMARY:Zły\nDTSTART:kiedyś",
        "UID:s\nSUMMARY:Co sekundę\nDTSTART:20261222T080000Z\nRRULE:FREQ=SECONDLY",
        "UID:r\nSUMMARY:Od dawna\nDTSTART:19700101T080000Z\nRRULE:FREQ=DAILY",
        "UID:n\nSUMMARY:Nieznana\nDTSTART:20261222T100000Z\nRRULE:FREQ=CZASEM",
    )
    assert okres(t, "2026-12-22", "2026-12-23") == [
        ("Co sekundę", "12-22 09:00"),
        ("Od dawna", "12-22 09:00"),
        ("Nieznana", "12-22 11:00"),
    ]
    with pytest.raises(ical.ZlyPlik):
        ical.czytaj("<html>zaloguj się</html>")


# --- podłączanie ------------------------------------------------------------------------------------------------------
def za(godzin):
    return datetime.now(PL).replace(minute=0, second=0, microsecond=0) + timedelta(hours=godzin)


def wpis(uid, tytul, od, minut=60, tez=""):
    f = "%Y%m%dT%H%M%S"
    return (
        f"UID:{uid}\nSUMMARY:{tytul}\nDTSTART;TZID=Europe/Warsaw:{od:{f}}\n"
        f"DTEND;TZID=Europe/Warsaw:{od + timedelta(minutes=minut):{f}}\n{tez}"
    )


@pytest.fixture
def siec(serwer, monkeypatch):
    """Adres -> treść, przekierowanie (tekst) albo kod błędu; zapisuje, o co pytano."""
    s = SimpleNamespace(strony={ADRES: plik(wpis("a", "Demo oferta", za(3)))}, pytania=[])

    def jedno(adres, _koniec, _ile=0):
        s.pytania.append(adres)
        x = s.strony.get(adres, 404)
        if isinstance(x, int):
            return x, {}, b""
        if x.startswith("->"):
            return 302, {"location": x[2:]}, b""
        return 200, {}, x.encode()

    monkeypatch.setattr(zrodla, "_jedno", jedno)
    kalendarz_adres._pobrane.clear()
    return s


def zlecenie(osoba=WLASCICIEL, **pola):
    pola = {"prywatna": True, **pola}
    return narzedzia.Praca(Gdzie(osoba, "slack:T1", **pola), kto=SZEF if osoba == WLASCICIEL else osoba)


def wywolaj(p, nazwa, **a):
    if nazwa == "spotkanie_przygotuj":
        return narzedzia.wywolaj(p, nazwa, a)
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a})  # są w katalogu


def test_adres_zaszyfrowany_i_nigdzie_nie_wraca(siec, api, caplog):
    caplog.set_level(logging.DEBUG)
    assert api.get("/ai/kalendarz").json() == {"dostepny": True, "kalendarze": []}
    r = api.post("/ai/kalendarz", json={"adres": ADRES.replace("https://", "webcal://"), "strefa": "Europe/Warsaw"})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": r.json()["id"], "nazwa": "Praca", "usluga": "google"}
    assert api.post("/ai/kalendarz", json={"adres": ADRES}).json() == r.json()  # drugi raz to ten sam
    assert api.get("/ai/kalendarz").json()["kalendarze"] == [r.json()]
    p = config.ustawienia().katalog_danych / kalendarz_adres.PLIK
    assert p.name in klucz_serwera.PLIKI and p.stat().st_mode & 0o77 == 0
    assert TAJNE.encode() not in p.read_bytes() and b"szef" not in p.read_bytes()
    t, blad = wywolaj(zlecenie(), "kalendarz")
    assert not blad and "Demo oferta" in t and TAJNE not in t
    siec.strony[ADRES] = 404
    kalendarz_adres._pobrane.clear()
    t, blad = wywolaj(zlecenie(), "kalendarz")
    assert blad and "Weź nowy z ustawień kalendarza" in t and TAJNE not in t
    assert TAJNE not in caplog.text
    assert api.delete(f"/ai/kalendarz/{r.json()['id']}").status_code == 200
    assert api.delete(f"/ai/kalendarz/{r.json()['id']}").status_code == 404
    assert TAJNE.encode() not in klucz_serwera.czytaj(p)


@pytest.mark.parametrize(
    "adres, tresc, zdanie",
    [
        ("biuro@firma.example", None, "to nie jest adres kalendarza"),
        ("https://calendar.google.com/calendar/u/0/r", None, "to adres strony kalendarza"),
        ("https://firma.example/k.ics", "<html>zaloguj</html>", "tylko zwykła strona"),
        ("https://firma.example/k.ics", "->http://firma.example/k.ics", "prowadzi do innej strony"),
        ("https://firma.example/k.ics", 500, "ma teraz awarię (kod 500)"),
    ],
)
def test_zly_adres_mowi_co_dalej_i_nic_nie_zapisuje(siec, api, adres, tresc, zdanie):
    siec.strony["https://firma.example/k.ics"] = tresc
    r = api.post("/ai/kalendarz", json={"adres": adres})
    assert r.status_code == 400 and zdanie in r.text
    assert kalendarz_adres.lista(WLASCICIEL) == []


def test_adres_w_sieci_firmy_nie_jest_pobierany(serwer, monkeypatch):
    monkeypatch.setattr(zrodla.komputer_siec, "_rozwiaz", lambda *_a: [(2, ("192.168.1.20", 443))])
    with pytest.raises(BladPamieci, match="nie udało się teraz pobrać"):
        kalendarz_adres.podlacz(WLASCICIEL, "https://firma.example/k.ics")


def test_kazdy_widzi_i_odlacza_tylko_swoj(siec, api):
    ola_adres = "https://calendar.google.com/calendar/ical/ola%40firma.example/private-oli/basic.ics"
    siec.strony[ola_adres] = plik(wpis("o", "Lekarz Oli", za(4)))
    k = kalendarz_adres.podlacz(OLA, ola_adres)
    t, blad = wywolaj(zlecenie(), "kalendarz")
    assert blad and "nie ma jeszcze podłączonego kalendarza" in t and "Lekarz" not in t
    assert api.get("/ai/kalendarz").json()["kalendarze"] == []
    assert api.delete(f"/ai/kalendarz/{k['id']}").status_code == 404
    kalendarz_adres.podlacz(WLASCICIEL, ADRES)
    assert "Lekarz" not in wywolaj(zlecenie(), "kalendarz")[0]
    t = wywolaj(zlecenie(OLA), "kalendarz")[0]
    assert "Lekarz Oli" in t and "Demo oferta" not in t
    t, blad = wywolaj(zlecenie(), "kalendarz_odlacz", kalendarz=k["id"])
    assert blad and kalendarz_adres.lista(OLA) == [k]
    # zlecenie, które właściciel dostał od Oli, nie zagląda do jego kalendarza
    cudze = zlecenie()
    cudze.od_innej = True
    for n in ("kalendarz", "kalendarz_podlacz", "kalendarz_odlacz"):
        assert not next(x for x in narzedzia.NARZEDZIA if x.nazwa == n).dostepne(cudze)
    assert wywolaj(cudze, "wolna_pora", moj_kalendarz=True)[1]


def test_na_kanale_przypomina_o_innych(siec):
    kalendarz_adres.podlacz(WLASCICIEL, ADRES)
    assert "czytają też inni" in wywolaj(zlecenie(prywatna=False), "kalendarz")[0]
    assert "czytają też inni" not in wywolaj(zlecenie(), "kalendarz")[0]
    t, _ = wywolaj(zlecenie(prywatna=False), "kalendarz_podlacz", adres=ADRES)
    assert "zresetowała go" in t and TAJNE not in t


def test_nie_ma_go_w_paczce_i_znika_z_danymi(siec, dane, monkeypatch):
    monkeypatch.setattr(kalendarz_adres, "_plik", lambda: dane / kalendarz_adres.PLIK)
    kalendarz_adres.podlacz(WLASCICIEL, ADRES)
    szyfr = (dane / kalendarz_adres.PLIK).read_bytes()
    p = _paczka(dane)
    assert not [n for n, t in p.items() if TAJNE.encode() in t or szyfr in t or kalendarz_adres.PLIK in n]
    u = dane_osoby.Usuniete()
    dane_osoby._odlacz_polaczenia(u)
    assert not (dane / kalendarz_adres.PLIK).exists() and "kalendarze" not in u.nie_udalo_sie


def test_z_telefonu_i_panelu_wolno_tylko_te_adresy():
    import re

    def wolno(metoda, sciezka):
        return any(re.fullmatch(w, sciezka) for w in telefon_api.DOZWOLONE_NA_SERWERZE.get(metoda, ()))

    assert wolno("GET", "/kalendarz") and wolno("POST", "/kalendarz") and wolno("DELETE", "/kalendarz/0123456789ab")
    assert not wolno("DELETE", "/kalendarz") and not wolno("GET", "/kalendarz/0123456789ab")


# --- z otwartej strony ------------------------------------------------------------------------------------------------
class Okno:
    przegladarka = "p1"

    def __init__(self, adresy):
        self.adresy = adresy

    def karta(self):
        return "k1"

    def js(self, _karta, op, **_):
        assert op == "adres_kalendarza"
        return self.adresy


@pytest.fixture
def na_stronie(siec, monkeypatch):
    def ustaw(*adresy):
        b = Okno(list(adresy))
        monkeypatch.setattr(np, "wlaczone", lambda: True)
        monkeypatch.setattr(np, "_moje", lambda _p: b)
        monkeypatch.setattr(wybor, "prywatne", lambda o: [{"id": "p1"}] if o == OLA else [])

    return ustaw


def test_adres_ze_strony_ustawien_nie_przechodzi_przez_rozmowe(na_stronie):
    na_stronie(ADRES)
    t, blad = wywolaj(zlecenie(), "kalendarz_podlacz")
    assert not blad and "„Praca”" in t and "wydarzeń: 1" in t and TAJNE not in t
    assert not wywolaj(zlecenie(OLA), "kalendarz_podlacz")[1]
    t, blad = wywolaj(zlecenie("slack:T1:U0JAN9999"), "kalendarz_podlacz")
    assert blad and "pracuje kilka osób" in t and kalendarz_adres.lista("slack:T1:U0JAN9999") == []
    na_stronie()
    t, blad = wywolaj(zlecenie(), "kalendarz_podlacz")
    assert blad and "ikonę oka" in t and "administrator" in t


@pytest.mark.skipif(shutil.which("node") is None, reason="bez node")
def test_wzor_na_stronie_lapie_tylko_tajny_adres(tmp_path):
    kod = Path(strona.__file__).read_text(encoding="utf-8")
    wzor = strona.POMOCNIK.split("const wzor = ", 1)[1].split("/g;", 1)[0] + "/g"
    assert "adres_kalendarza" in kod
    teksty = [
        f"Tajny adres {ADRES} kopiuj",
        "https://calendar.google.com/calendar/ical/szef%40firma.example/public/basic.ics",
        "https://outlook.office365.com/owa/calendar/abc@firma.example/def/calendar.ics",
        "https://zly.example/calendar.google.com/basic.ics",
    ]
    (tmp_path / "t.js").write_text(f"console.log(JSON.stringify({json.dumps(teksty)}.map((t) => t.match({wzor}))))")
    w = subprocess.run(["node", tmp_path / "t.js"], capture_output=True, text=True, check=True)  # noqa: S603, S607
    assert json.loads(w.stdout) == [[ADRES], None, [teksty[2]], None]


# --- całe zadania -----------------------------------------------------------------------------------------------------
def test_przygotowanie_do_spotkania_bierze_podlaczony_kalendarz(siec):
    t, blad = wywolaj(zlecenie(OLA), "spotkanie_przygotuj")
    assert blad and "Tajny adres w formacie iCal" in t
    od = za(3)
    ja = "ATTENDEE;PARTSTAT={}:mailto:szef@firma.example\nATTENDEE;CN=Jan Nowicki;PARTSTAT=ACCEPTED:mailto:jan@demo.example"
    siec.strony[ADRES] = plik(
        wpis("x", "Odrzucone", za(2), tez=ja.format("DECLINED")),
        wpis("a", "Demo oferta", od, tez=ja.format("ACCEPTED")),
    )
    kalendarz_adres.podlacz(WLASCICIEL, ADRES)
    t, blad = wywolaj(zlecenie(), "spotkanie_przygotuj")
    assert not blad, t
    assert "Spotkanie: Demo oferta" in t and f"{od:%Y-%m-%d %H:%M}" in t
    assert "szef@firma.example>: osoba, która zleca" in t and "Jan Nowicki <jan@demo.example>" in t


def test_wolna_pora_liczy_w_strefie_osoby(siec, monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    import time

    time.tzset()
    try:
        dzien = (datetime.now(PL) + timedelta(days=3)).date()
        g = lambda h: datetime(dzien.year, dzien.month, dzien.day, h)  # noqa: E731, DTZ001
        siec.strony[ADRES] = plik(
            wpis("a", "Zajęte", g(9), 120),
            wpis("b", "Tylko wpis", g(12), 60, "TRANSP:TRANSPARENT"),
            f"UID:c\nSUMMARY:Targi\nDTSTART;VALUE=DATE:{dzien:%Y%m%d}",
        )
        kalendarz_adres.podlacz(WLASCICIEL, ADRES)
        t, blad = wywolaj(
            zlecenie(), "wolna_pora", moj_kalendarz=True, od=str(dzien), do=str(dzien), godziny="8-14", wolne_dni=True
        )
        assert not blad, t
        assert "08:00–09:00" in t and "11:00–14:00" in t and "Targi" in t and "Bez podanych" not in t
        osoby = [{"kto": "Jan", "zajete": [{"od": f"{dzien}T11:00", "do": f"{dzien}T13:00"}]}]
        t, _ = wywolaj(
            zlecenie(), "wolna_pora", moj_kalendarz=True, osoby=osoby, od=str(dzien), do=str(dzien), godziny="8-14",
            wolne_dni=True,
        )  # fmt: skip
        assert "13:00–14:00" in t and "11:00–" not in t
    finally:
        monkeypatch.undo()
        time.tzset()


def test_zadanie_przed_spotkaniem_patrzy_w_kalendarz_tej_osoby(siec):
    from openkamil.rutyny import narzedzia_rutyn as nr

    with pytest.raises(BladPamieci, match="potrzebuje podłączonego kalendarza"):
        nr._warunek_spotkania(zlecenie(OLA), 30)
    od = za(1)
    siec.strony[ADRES] = plik(wpis("a", "Demo oferta", od))
    kalendarz_adres.podlacz(OLA, ADRES)
    w = nr._warunek_spotkania(zlecenie(OLA), 90)
    assert w == {"rodzaj": "spotkanie", "minut": 90, "osoba": OLA}
    assert json.loads(przed_spotkaniem.odcisk(w)) == {f"a#{int(od.timestamp())}": f"{od:%H:%M} Demo oferta"}
    kalendarz_adres.odlacz(OLA, kalendarz_adres.lista(OLA)[0]["id"])
    with pytest.raises(przed_spotkaniem.warunki.BladWarunku):
        przed_spotkaniem.odcisk(w)


def test_czesc_kalendarzy_nie_dziala(siec):
    drugi = "https://firma.example/zespol.ics"
    siec.strony[drugi] = plik(wpis("z", "Zespół", za(5)), naglowek="X-WR-CALNAME:Zespół\n")
    kalendarz_adres.podlacz(WLASCICIEL, ADRES)
    kalendarz_adres.podlacz(WLASCICIEL, drugi, "Europe/Warsaw")
    siec.strony[drugi] = 500
    kalendarz_adres._pobrane.clear()
    t, blad = wywolaj(zlecenie(), "kalendarz")
    assert not blad and "Demo oferta" in t and "Nie widzę teraz kalendarza „Zespół”" in t
    t, blad = wywolaj(zlecenie(), "wolna_pora", moj_kalendarz=True)
    assert blad and "nie widzę teraz całego kalendarza" in t
