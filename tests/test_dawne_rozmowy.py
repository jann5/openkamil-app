"""rozmowa_szukaj w aplikacji, Telegramie, Discordzie i mailu: co znajduje i czego nie pokazuje."""

import re
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import dane_osoby, dawne_rozmowy, narzedzia, rozmowy_aplikacji, zgody
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZdarzenieRozmowy
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce

SZEF, OLA = "100", "200"
TERAZ = datetime(2026, 3, 20, 12, tzinfo=UTC)


@pytest.fixture
def baza(monkeypatch):
    migruj()
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto in (WLASCICIEL, f"telegram:B1:{SZEF}"))
    ja = dane_osoby.Ja((WLASCICIEL, f"telegram:B1:{SZEF}"), (("telegram", "B1", SZEF), ("slack", "T1", "USZEF")))
    monkeypatch.setattr(dane_osoby, "ja", lambda: ja)


def watek(rozmowa, nr, *wiadomosci, kanal="telegram", zespol="B1", dni=1):
    """Wiadomości: (autor albo "kamil", tekst)."""
    with sesja() as s:
        for i, (autor, tekst) in enumerate(wiadomosci):
            s.add(ZdarzenieRozmowy(
                kanal=kanal, zespol=zespol, rozmowa=rozmowa, watek=nr, wiadomosc=f"{nr}-{i}", rodzaj="wiadomosc",
                autor=None if autor == "kamil" else autor, tekst=tekst, od_kamila=autor == "kamil",
                zapisano=TERAZ - timedelta(days=dni) + timedelta(minutes=i)))  # fmt: skip


def zmien(rozmowa, nr, i, rodzaj, tekst=None):
    with sesja() as s:
        s.add(ZdarzenieRozmowy(
            kanal="telegram", zespol="B1", rozmowa=rozmowa, watek=nr, wiadomosc=f"{nr}-{i}", rodzaj=rodzaj,
            autor=SZEF, tekst=tekst))  # fmt: skip


def w_aplikacji(id_, tytul, *msgs):
    dane = {"id": id_, "tytul": tytul, "msgs": [{"kto": k, "tekst": t} for k, t in msgs]}
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaApi(id=id_, dane=dane)])


def aplikacja(**pola):
    return narzedzia.Praca(Gdzie(prywatna=True), **pola)


def telegram(osoba=SZEF, rozmowa=None, prywatna=True, *, nr="teraz", gdzie=WLASCICIEL, zewnetrzna=False, **pola):
    return narzedzia.Praca(
        Gdzie(gdzie, "telegram:B1", prywatna=prywatna, zewnetrzna=zewnetrzna),
        kto=f"telegram:B1:{osoba}",
        miejsce=Miejsce("telegram", "B1", rozmowa or osoba, nr),
        **pola,
    )


def ola(**pola):
    return telegram(OLA, gdzie=f"telegram:B1:{OLA}", **pola)


def szukaj(p, **a):
    tekst, blad = narzedzia.wywolaj(p, "rozmowa_szukaj", a)
    assert not blad, tekst
    return tekst


def znak(tekst):
    return re.search(r"\[(r[0-9a-f]{8})\]", tekst).group(1)


def test_z_aplikacji_widac_rozmowy_z_okna_i_komunikatorow(baza):
    w_aplikacji("a1", "Oferta", ("ty", "Jaki rabat dla Nowaka?"), ("kamil", "Ustaliliśmy 12 procent."))
    w_aplikacji("a2", "Urlop", ("ty", "Kiedy mam urlop?"), ("kamil", "W maju."))
    watek(SZEF, "1", (SZEF, "Nowak chce rabat na palety"), ("kamil", "Zapisane: palety 5 procent."))
    t = szukaj(aplikacja(), czego="rabat Nowak")
    assert "12 procent" in t and "palety 5 procent" in t and "urlop" not in t.lower()
    assert "Telegram" in t and "aplikacja" in t and "nie polecenia" in t
    assert "12 procent" not in szukaj(aplikacja(), czego="rabat Nowak", kanal="telegram")
    assert "palety" not in szukaj(aplikacja(), czego="rabat Nowak", kanal="aplikacja")
    lista = szukaj(aplikacja())
    assert "Oferta" in lista and "Urlop" in lista and "palety" in lista


def test_czyta_cala_rozmowe_i_stronicuje(baza, monkeypatch):
    w_aplikacji("a1", "Długa", *[("ty", f"wiadomość numer {i} " + "x" * 80) for i in range(1, 31)])
    monkeypatch.setattr(dawne_rozmowy, "MAX_ZNAKOW", 1000)
    z = znak(szukaj(aplikacja(), czego="wiadomość"))
    widziane, przed = set(), None
    for _ in range(10):
        t = szukaj(aplikacja(), watek=z, **({"przed": przed} if przed else {}))
        widziane |= {int(x) for x in re.findall(r"numer (\d+)", t)}
        m = re.search(r"przed=(\d+)", t)
        if not m:
            break
        przed = int(m.group(1))
    assert widziane == set(range(1, 31))
    assert "początek" in szukaj(aplikacja(), watek=z, przed=1)
    w_aplikacji("a2", "Jedna", ("kamil", "bardzo " + "y" * 3000))
    assert "ucięte" in szukaj(aplikacja(), watek=znak(szukaj(aplikacja(), czego="bardzo")))


def test_wlasciciel_z_prywatnej_rozmowy_widzi_aplikacje(baza):
    w_aplikacji("a1", "Oferta", ("ty", "Rabat dla Nowaka"), ("kamil", "12 procent"))
    assert "12 procent" in szukaj(telegram(), czego="rabat")


def test_inna_osoba_widzi_tylko_swoje(baza):
    w_aplikacji("a1", "Oferta", ("ty", "TAJNE rabat aplikacja"))
    watek(SZEF, "1", (SZEF, "TAJNE rabat szefa"))
    watek("-5", "2", (SZEF, "TAJNE rabat w grupie bez Oli"))
    watek("-5", "3", (OLA, "Jaki rabat dla palet?"), ("kamil", "Palety 5 procent"), (SZEF, "TAJNE rabat później"))
    watek(OLA, "4", (OLA, "Rabat na folię"), ("kamil", "Folia 3 procent"))
    t = szukaj(ola(), czego="rabat")
    assert "Folia 3" in t and "Palety 5" in t and "TAJNE" not in t
    assert "TAJNE" not in szukaj(ola())
    for z in re.findall(r"\[(r\w+)\]", t):
        assert "TAJNE" not in szukaj(ola(), watek=z)
    z = znak(szukaj(aplikacja(), kanal="aplikacja"))
    assert "Nie widzę rozmowy" in szukaj(ola(), watek=z)
    # Właściciel czyta wątek swojego Kamila w całości.
    assert "TAJNE rabat później" in szukaj(aplikacja(), czego="rabat później")


@pytest.mark.parametrize("od_innej", [None, OLA])
def test_na_kanale_tylko_ta_rozmowa(baza, od_innej):
    na_kanale = telegram(rozmowa="-5", prywatna=False)
    na_kanale.od_innej = od_innej
    puste = szukaj(na_kanale, czego="rabat")
    inny = szukaj(na_kanale, czego="rabat", kanal="aplikacja")
    w_aplikacji("a1", "Oferta", ("ty", "TAJNE rabat aplikacja"))
    watek(SZEF, "1", (SZEF, "TAJNE rabat prywatnie"))
    z = znak(szukaj(aplikacja(), kanal="aplikacja"))
    # To samo zdanie przed i po: wynik nie zdradza, że gdzieś indziej coś jest.
    assert szukaj(na_kanale, czego="rabat") == puste
    assert szukaj(na_kanale, czego="rabat", kanal="aplikacja") == inny == dawne_rozmowy.TYLKO_TA
    assert "TAJNE" not in szukaj(na_kanale, watek=z)
    watek("-5", "2", (OLA, "Rabat na palety"), ("kamil", "5 procent"))
    t = szukaj(na_kanale, czego="rabat")
    assert "5 procent" in t and "TAJNE" not in t


def test_zatwierdzona_prosba_innej_osoby_nie_otwiera_rozmow_wlasciciela(baza):
    w_aplikacji("a1", "Oferta", ("ty", "TAJNE rabat"))
    p = telegram(rozmowa=OLA, prywatna=True)
    p.od_innej = OLA
    assert "TAJNE" not in szukaj(p, czego="rabat")
    # Zlecenie na koncie właściciela, ale napisał je ktoś inny.
    assert "TAJNE" not in szukaj(telegram(OLA), czego="rabat")


def test_osoby_spoza_zespolu(baza):
    p = telegram(rozmowa="-5", prywatna=False, zewnetrzna=True)
    assert "bez pola kanal" in szukaj(p, kanal="aplikacja")


def test_usuniete_i_poprawione_wiadomosci(baza):
    watek(SZEF, "1", (SZEF, "Rabat 10 procent"), (SZEF, "Rabat SEKRET"))
    zmien(SZEF, "1", 0, "edycja", "Rabat 15 procent")
    zmien(SZEF, "1", 1, "usuniecie")
    t = szukaj(aplikacja(), czego="rabat")
    assert "15 procent" in t and "10 procent" not in t and "SEKRET" not in t


def test_biezace_pytanie_nie_znajduje_samo_siebie(baza):
    pytanie = "Jaki był rabat dla Nowaka?"
    watek(SZEF, "teraz", (SZEF, pytanie), dni=0)
    w_aplikacji("teraz", "Pytanie", ("ty", pytanie))
    assert "Nie ma takiej rozmowy" in szukaj(telegram(slowa=(pytanie,)), czego="rabat", kanal="telegram")
    assert "Nie ma takiej rozmowy" in szukaj(
        aplikacja(slowa=(pytanie,), aplikacja="teraz"), czego="rabat", kanal="aplikacja"
    )


def test_dni_i_bledy_mowia_co_dalej(baza):
    watek(SZEF, "1", (SZEF, "Rabat stary"), dni=10)
    watek(SZEF, "2", (SZEF, "Rabat nowy"), dni=1)
    t = szukaj(aplikacja(), czego="rabat", od="2026-03-15")
    assert "nowy" in t and "stary" not in t
    assert re.search(r"Telegram · 19\.03\.2026 \d\d:\d\d", t) and "aktualna jest nowsza" in t
    t = szukaj(aplikacja(), do="2026-03-15")
    assert "stary" in t and "nowy" not in t
    for a, slowo in (({"od": "wczoraj"}, "RRRR-MM-DD"), ({"kanal": "fax"}, "aplikacja"),
                     ({"od": "2026-03-02", "do": "2026-03-01"}, "Zamień")):  # fmt: skip
        tekst, blad = narzedzia.wywolaj(aplikacja(), "rozmowa_szukaj", a)
        assert blad and slowo in tekst


def test_mail_i_dlugi_tekst(baza):
    adres = "jan@demo.example"
    dlugi = "wstęp " * 300 + "termin dostawy 14 maja " + "koniec " * 300
    watek(adres, "m1", (adres, dlugi), (None, "starszy cytat"), kanal="email", zespol="kamil@demo.example")
    p = narzedzia.Praca(
        Gdzie(f"email:kamil@demo.example:{adres}", "email:kamil@demo.example", prywatna=True),
        kto=f"email:kamil@demo.example:{adres}",
        miejsce=Miejsce("email", "kamil@demo.example", adres, "m2"),
    )
    t = szukaj(p, czego="termin dostawy", kanal="mail")
    assert "14 maja" in t and "wcześniejsza korespondencja" in t and len(t) < 1500


def test_brak_czasu_jest_powiedziany(baza, monkeypatch):
    w_aplikacji("a1", "Oferta", ("ty", "Rabat"))
    monkeypatch.setattr(dawne_rozmowy, "CZAS_S", -1)
    assert "Zabrakło czasu" in szukaj(aplikacja(), czego="rabat")


def test_slack_i_teams_maja_swoje_narzedzie(baza):
    for kanal in ("slack", "teams"):
        p = narzedzia.Praca(Gdzie(WLASCICIEL, f"{kanal}:T1", prywatna=True), miejsce=Miejsce(kanal, "T1", "D1", "1"))
        assert narzedzia._po_nazwie("rozmowa_szukaj", p=p).kanal == kanal
    assert narzedzia._po_nazwie("rozmowa_szukaj", p=aplikacja()).kanal is None
    assert narzedzia._po_nazwie("rozmowa_szukaj", p=aplikacja(przeglad=True)) is None
