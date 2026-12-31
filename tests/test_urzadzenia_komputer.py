"""Nowe urządzenie na komputerze z Kamilem: kod QR, prośba z cyframi, limity, wstrzymanie, odłączenie i stare telefony."""

import json
import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.exceptions import InvalidTag

from openkamil import telefon
from openkamil.telefon import Telefony, odszyfruj
from openkamil.urzadzenia import komputer as kom
from openkamil.urzadzenia import poczekalnia
from openkamil.urzadzenia import protokol as p
from openkamil.urzadzenia.komputer import Komputer
from openkamil.urzadzenia.konto import BladKonta
from openkamil.urzadzenia.sejf import Sejf, Zegar
from tests.system import tylko_wlasciciel
from tests.test_telefon import AtrapaPrzekaznika, od_telefonu, teraz_ms


class Czas:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class AtrapaKonta:
    """Konto, które mówi to, co mu każemy. `prosby`: numer -> urządzenie, które ją zgłosiło."""

    def __init__(self):
        self.prosby: dict[str, dict] = {}
        self.odlaczone: list[dict] = []
        self.wywolania: list[tuple] = []
        self.awaria = False

    def zapytaj(self, metoda, sciezka, cialo=None, *, sesja="", jezyk="pl"):
        self.wywolania.append((sciezka, cialo))
        if self.awaria:
            raise BladKonta(0, "siec")
        if sciezka == "prosba/sprawdz":
            if cialo["nr"] not in self.prosby:
                raise BladKonta(404, "nie_ma")
            return self.prosby[cialo["nr"]]
        if sciezka == "stan":
            return {"zalogowane": True, "odlaczone": self.odlaczone}
        if sciezka == "wpust":
            return {"wpust": "w" * 43}
        return {"ok": True}

    def odlacz(self, id_, podpis=None, kiedy="2026-12-26T20:00:00.000Z"):
        self.odlaczone = [x for x in self.odlaczone if x["id"] != id_] + [{"id": id_, "kiedy": kiedy, "podpis": podpis}]


class Swiat:
    def __init__(self, katalog):
        self.katalog, self.konto, self.czas = katalog, AtrapaKonta(), Czas()
        self.uruchom()
        self.k.sejf.ustaw(konto={"sesja": "s", "id": "urz_mac", "mail": "ja@example.com"})

    def uruchom(self):
        self.t = Telefony(self.katalog, "wss://p.test/przekaznik", "https://s.test/start/", lambda *a: "", lambda: [])
        self.t._ws = AtrapaPrzekaznika()
        self.k = Komputer(self.t, konto=self.konto, nazwa=lambda: "Mac Ani", zegar=self.czas)
        self.t.urzadzenia = self.k
        self.k._pokoj_prosb._ws = self.poczekalnia = AtrapaPrzekaznika()

    def do_poczekalni(self, urz, t):
        self.k.prosby.przyjmij(urz, json.dumps(t))
        return self.ostatnia(urz)

    def ostatnia(self, urz):
        moje = [json.loads(w["dane"]) for w in self.poczekalnia.wyslane if w["do"] == urz]
        return moje[-1] if moje else None

    def pilot(self, dostep, tresc):
        """Wiadomość połączonego urządzenia -> odpowiedź komputera (None: cisza)."""
        ile = len(self.t._ws.wyslane)
        klucz = telefon._z_b64(dostep["klucz"])
        m = {"id": os.urandom(6).hex(), "czas": teraz_ms(), **tresc}
        od_telefonu(self.t, dostep["pokoj"], dostep["urz"], klucz, m)
        start = time.time()
        while time.time() < start + (5 if self.t.wpis(dostep["urz"]) else 0.3):  # bez dostępu odpowiedzi nie będzie
            for w in self.t._ws.wyslane[ile:]:
                if w["do"] == dostep["urz"]:
                    o = odszyfruj(klucz, dostep["pokoj"], dostep["urz"], "k2t", w["dane"])
                    if o["id"] == m["id"]:
                        return o
            if tresc["typ"] not in ("urzadzenia", "ping"):
                return None
            time.sleep(0.01)
        return None


class Urzadzenie:
    """Druga strona: to, co robi przeglądarka."""

    def __init__(self, nazwa="iPhone Ani", konto="urz_tel", podpis=None):
        self.konto_id, self.nazwa = konto, nazwa
        self.podpis = podpis or p.nowy_klucz()
        self.nasz = p.nowy_klucz()
        self.gosc = p.Gosc(p.publiczny(self.nasz), p.publiczny(self.podpis), nazwa)
        self.urz, self.nr, self.los = os.urandom(8).hex(), os.urandom(16).hex(), os.urandom(32)

    # kod QR
    def powitanie(self, adres):
        self.pokoj, sekret, self.odcisk = adres.split("#kod=")[1].split(".")
        self.sekret = p.z_b64(sekret)
        self.klucz = p.klucz_kodu(self.sekret, self.pokoj)
        return p.zamknij(self.klucz, p.DO_KOMPUTERA, {"typ": "kod", "wersja": p.WERSJA, **self.gosc.pola()})

    def odbierz_kod(self, odp):
        w = p.otworz(self.klucz, p.DO_URZADZENIA, odp)
        komputer = p.z_b64(w["komputer"])
        assert p.b64(p.odcisk(komputer)) == self.odcisk
        s = p.sesja_kodu_urzadzenia(self.sekret, self.pokoj, self.gosc, self.nasz, komputer, p.z_b64(w["chwilowy"]))
        return p.otworz(s, p.DO_URZADZENIA, w["dane"])

    # cyfry
    def prosba(self, sw):
        s = sw.k.sejf
        sw.konto.prosby[self.nr] = {"id": self.konto_id, "nazwa": self.nazwa, "odlaczone": None, "podpis": None}
        self.id_komputera, self.komputer = s.komputer, s.publiczny
        zob = p.zobowiazanie(self.nr, s.komputer, s.publiczny, self.gosc, self.los)
        return {
            "typ": "prosba",
            "nr": self.nr,
            "wersja": p.WERSJA,
            "komputer": s.komputer,
            "zobowiazanie": p.b64(zob),
            **self.gosc.pola(),
        }

    def odslon(self):
        return {"typ": "odslon", "nr": self.nr, "los": p.b64(self.los)}

    def uzgodnij(self, los):
        assert p.z_b64(los["komputer"]) == self.komputer
        self.uzgodnione = p.uzgodnij_na_urzadzeniu(
            self.nr,
            self.id_komputera,
            self.gosc,
            self.los,
            p.z_b64(los["los"]),
            self.nasz,
            self.komputer,
            p.z_b64(los["chwilowy"]),
        )
        return self.uzgodnione.cyfry

    def do_cyfr(self, sw):
        los = sw.do_poczekalni(self.urz, self.prosba(sw))
        assert los["typ"] == "los", los
        cyfry = self.uzgodnij(los)
        assert sw.do_poczekalni(self.urz, self.odslon())["typ"] == "czeka"
        return cyfry

    def dostep(self, sw):
        o = sw.ostatnia(self.urz)
        assert o["typ"] == "dostep"
        return p.otworz(self.uzgodnione.sesja, p.DO_URZADZENIA, o["dane"])

    def decyzja(self, sw, dostep, co, kogo, **inne):
        d = {
            "co": co,
            "kto": dostep["urz"],
            "kogo": kogo,
            "komputer": sw.k.sejf.komputer,
            "numer": os.urandom(16).hex(),
            "czas": teraz_ms(),
            **inne,
        }
        return p.podpisz(self.podpis, d)


@pytest.fixture
def sw(tmp_path, monkeypatch):
    monkeypatch.setattr(Telefony, "start", lambda self: None)
    monkeypatch.setattr(poczekalnia.Poczekalnia, "start", lambda self: None)
    return Swiat(tmp_path)


def z_kodu(sw, nazwa="Telefon z kodu", podpis=None):
    u = Urzadzenie(nazwa, podpis=podpis)
    d = u.odbierz_kod(sw.k.kody.przyjmij(u.powitanie(sw.k.kod()["adres"])))
    assert sw.pilot(d, {"typ": "ping"})["typ"] == "pong"
    return u, d


def z_cyfr(sw, konto="urz_tel", nazwa="iPhone Ani", podpis=None):
    u = Urzadzenie(nazwa, konto, podpis)
    assert sw.k.wpusc(u.nr, u.do_cyfr(sw))["ok"]
    return u, u.dostep(sw)


def decyzja(sw, u, d, co, kogo, **inne):
    return sw.pilot(d, {"typ": "urzadzenia", "co": "decyzja", "decyzja": u.decyzja(sw, d, co, kogo, **inne)})


def powod(odp):
    return json.loads(odp)["powod"]


# --- kod QR -----------------------------------------------------------------------------------------
def test_kod_laczy_od_razu_i_daje_zwykly_wpis(sw):
    u, d = z_kodu(sw)
    assert d["pokoj"] == sw.t._dane["pokoj"] and d["komputer"] == sw.k.sejf.komputer and d["nazwa"] == "Mac Ani"
    assert [x["nazwa"] for x in sw.t.lista()] == ["Telefon z kodu"]
    assert sw.k.lista()[0]["zaufane"] is True


def test_kod_nie_zdradza_glownego_pokoju_ani_wejscia_na_konto(sw):
    adres = sw.k.kod()["adres"]
    assert sw.t._dane["pokoj"] not in adres and "w" * 43 not in adres
    assert sw.k.sejf.dane["pokoje"]["prosby"]["pokoj"] not in adres


def test_kod_dziala_raz_a_to_samo_urzadzenie_moze_powtorzyc(sw):
    adres = sw.k.kod()["adres"]
    a, b = Urzadzenie("pierwszy"), Urzadzenie("drugi")
    odp = sw.k.kody.przyjmij(a.powitanie(adres))
    assert powod(sw.k.kody.przyjmij(b.powitanie(adres))) == "zuzyty"
    assert sw.k.kody.przyjmij(a.powitanie(adres)) == odp
    assert [x["nazwa"] for x in sw.t.lista()] == ["pierwszy"] and sw.k.kody.zostalo() == 0


def test_dwa_skany_naraz_wpuszczaja_jeden(sw):
    from concurrent.futures import ThreadPoolExecutor

    adres = sw.k.kod()["adres"]
    powitania = [Urzadzenie(f"u{i}").powitanie(adres) for i in range(8)]
    with ThreadPoolExecutor(8) as pula:
        odp = list(pula.map(sw.k.kody.przyjmij, powitania))
    assert len(sw.t.lista()) == 1 and sum(o.startswith("{") for o in odp) == 7


def test_kod_wygasa_po_pieciu_minutach_i_po_restarcie(sw):
    adres = sw.k.kod()["adres"]
    sw.czas.t += 5 * 60
    assert powod(sw.k.kody.przyjmij(Urzadzenie().powitanie(adres))) == "kod"
    adres = sw.k.kod()["adres"]
    sw.uruchom()
    assert powod(sw.k.kody.przyjmij(Urzadzenie().powitanie(adres))) == "kod"
    adres = sw.k.kod()["adres"]
    sw.k.kod()  # nowy kod kasuje poprzedni
    assert powod(sw.k.kody.przyjmij(Urzadzenie().powitanie(adres))) == "kod"
    assert not sw.t.lista()


def test_zegara_nie_da_sie_cofnac():
    scienny, rowny = [1000.0], [50.0]
    z = Zegar(lambda: scienny[0], lambda: rowny[0])
    scienny[0] -= 500  # ktoś cofnął zegar
    rowny[0] += 200
    assert z() == 200
    scienny[0] += 400  # komputer spał: zegar monotoniczny stał
    assert z() == 600


def test_urzadzenie_odrzuca_komputer_z_innym_odciskiem(sw):
    u = Urzadzenie()
    odp = sw.k.kody.przyjmij(u.powitanie(sw.k.kod()["adres"]))
    u.odcisk = p.b64(p.odcisk(p.publiczny(p.nowy_klucz())))
    with pytest.raises(AssertionError):
        u.odbierz_kod(odp)


def test_wpust_na_konto_tylko_w_szyfrogramie_dla_jednego_urzadzenia(sw):
    adres = sw.k.kod()["adres"]
    koniec = time.time() + 5
    while not sw.k._wpust and time.time() < koniec:
        time.sleep(0.01)
    u = Urzadzenie()
    odp = sw.k.kody.przyjmij(u.powitanie(adres))
    assert u.odbierz_kod(odp)["wpust"] == "w" * 43 and sw.k._wpust == ""


# --- cztery cyfry -----------------------------------------------------------------------------------
def test_cyfry_w_oknie_wpuszczaja(sw):
    u, d = z_cyfr(sw)
    assert sw.pilot(d, {"typ": "ping"})["umie"][-1] == "urzadzenia"
    assert sw.k.prosby.lista()[0]["stan"] == "wpuszczone"
    assert sw.t.wpis(d["urz"])["konto_id"] == "urz_tel"


def test_komputer_nikomu_nie_pokazuje_cyfr(sw):
    u = Urzadzenie()
    cyfry = u.do_cyfr(sw)
    _, d = z_kodu(sw)
    lista = sw.pilot(d, {"typ": "urzadzenia", "co": "lista"})
    assert lista["prosby"][0]["nr"] == u.nr
    assert cyfry not in json.dumps([sw.k.stan()["prosby"], lista["prosby"], sw.poczekalnia.wyslane]).replace(u.nr, "")


def test_cyfry_na_zaufanym_urzadzeniu_wpuszczaja_a_na_zwyklym_telefonie_nie(sw):
    zaufany, d = z_kodu(sw)
    u = Urzadzenie()
    cyfry = u.do_cyfr(sw)
    stary = sw.t.paruj("stary telefon")
    s = dict(zip(("pokoj", "urz", "klucz"), stary["adres"].split("#para=")[1].split("."), strict=True))
    assert sw.pilot(s, {"typ": "urzadzenia", "co": "lista"}).get("prosby") is None
    assert decyzja(sw, zaufany, s, "wpusc", u.nr, cyfry=cyfry)["kod"] == "podpis"
    assert decyzja(sw, zaufany, d, "wpusc", u.nr, cyfry=cyfry)["ok"]
    assert u.dostep(sw)["urz"] in {x["id"] for x in sw.t.lista()}


def test_trzy_pomylki_koncza_prosbe(sw):
    u = Urzadzenie()
    dobre = u.do_cyfr(sw)
    zle = f"{(int(dobre) + 1) % 10_000:04d}"
    assert [sw.k.wpusc(u.nr, zle)["zostalo"] for _ in range(3)] == [2, 1, 0]
    assert sw.k.wpusc(u.nr, dobre) == {"ok": False, "kod": "nie_czeka"}
    assert sw.ostatnia(u.urz)["powod"] == "pomylki" and not sw.t.lista()


@pytest.mark.parametrize("co", ["zobowiazanie", "klucz", "los", "nazwa"])
def test_zmiana_po_zobowiazaniu_konczy_prosbe(sw, co):
    u = Urzadzenie()
    prosba = u.prosba(sw)
    sw.do_poczekalni(u.urz, prosba)
    if co == "los":
        odp = sw.do_poczekalni(u.urz, {**u.odslon(), "los": p.b64(os.urandom(32))})
    else:
        nowe = {"klucz": p.b64(p.publiczny(p.nowy_klucz())), "zobowiazanie": p.b64(os.urandom(32)), "nazwa": "inna"}
        odp = sw.do_poczekalni(u.urz, {**prosba, co: nowe[co]})
    assert (odp["typ"], odp["powod"]) == ("koniec", "zmiana")
    assert sw.do_poczekalni(u.urz, u.odslon())["typ"] == "koniec"


def test_komputer_losuje_raz_na_prosbe(sw):
    u = Urzadzenie()
    prosba = u.prosba(sw)
    a, b = sw.do_poczekalni(u.urz, prosba), sw.do_poczekalni(u.urz, prosba)
    assert a == b and len(sw.k.prosby._policzone) == 1
    u.uzgodnij(a)
    sw.do_poczekalni(u.urz, u.odslon())
    assert sw.do_poczekalni(u.urz, prosba)["typ"] == "czeka"  # wartości po odsłonięciu nie da się zmienić


def test_odtworzona_stara_prosba_nie_dziala(sw):
    u, _ = z_cyfr(sw)
    prosba = u.prosba(sw)
    sw.czas.t += 3 * 3600
    sw.uruchom()
    los = sw.do_poczekalni(u.urz, prosba)
    stare = u.uzgodnione.cyfry
    if los["typ"] == "los":  # konto kłamie i dalej potwierdza ten numer: komputer i tak losuje nową wartość
        assert u.uzgodnij(los) != stare or u.uzgodnione.sesja


def test_przerywanie_w_petli_zuzywa_limit(sw):
    wyniki = []
    for _ in range(6):
        u = Urzadzenie()
        wyniki.append(sw.do_poczekalni(u.urz, u.prosba(sw)).get("typ"))
        sw.do_poczekalni(u.urz, {"typ": "anuluj", "nr": u.nr})
    assert wyniki == ["los", "los", "koniec", "koniec", "koniec", "koniec"]


def test_zlodziej_z_wieloma_logowaniami_nie_zamyka_drogi(sw):
    for i in range(50):
        z = Urzadzenie("obcy", f"urz_zlodziej{i}")
        sw.do_poczekalni(z.urz, z.prosba(sw))
    ja = Urzadzenie()
    assert sw.do_poczekalni(ja.urz, ja.prosba(sw))["powod"] == "limit"
    z_kodu(sw)  # okno działa zawsze i otwiera zapas
    ja = Urzadzenie()
    assert sw.k.wpusc(ja.nr, ja.do_cyfr(sw))["ok"]
    assert len(sw.konto.wywolania) < 70


def test_prosba_spoza_konta_nie_liczy_sie_i_nikt_jej_nie_widzi(sw):
    u = Urzadzenie()
    prosba = u.prosba(sw)
    sw.konto.prosby.clear()
    assert sw.do_poczekalni(u.urz, prosba)["powod"] == "konto"
    assert not sw.k.prosby.lista() and not sw.k.prosby._policzone


def test_jedno_polaczenie_nie_zuzyje_wspolnego_limitu_pytan(sw):
    upor = Urzadzenie()
    odp = []
    for _ in range(80):
        upor.nr = os.urandom(16).hex()
        prosba = upor.prosba(sw)
        sw.konto.prosby.clear()
        odp.append(sw.do_poczekalni(upor.urz, prosba)["powod"])
    assert odp == ["konto"] * 5 + ["limit"] * 75
    ja = Urzadzenie()
    assert sw.k.wpusc(ja.nr, ja.do_cyfr(sw))["ok"]


def test_po_to_nie_ja_stary_adres_nie_dziala_a_urzadzenie_z_konta_przechodzi(sw):
    stary, adres = sw.k._pokoj_prosb, sw.k.adres()
    obcy = Urzadzenie("obcy", "urz_obcy")
    obcy.do_cyfr(sw)
    w_tle = Urzadzenie("w tle", "urz_tlo")
    w_tle.do_cyfr(sw)
    assert sw.k.to_nie_ja(obcy.nr)["ok"]
    assert sw.ostatnia(obcy.urz)["powod"] == "odrzucona" and sw.ostatnia(w_tle.urz)["powod"] == "wygasla"
    podane = [s if s != "to-urzadzenie" else c["adres"] for s, c in sw.konto.wywolania]
    assert sw.k.adres() != adres and podane.index("prosba/to-nie-ja") < podane.index(sw.k.adres())
    assert Sejf(sw.katalog).dane["pokoje"]["prosby"]["pokoj"] == sw.k.adres().split(".")[0]

    ile = len(sw.konto.wywolania)
    for _ in range(100):  # numery zmyślone, wysłane na stary adres
        u = Urzadzenie()
        stary._wiadomosc(json.dumps({"typ": "wiadomosc", "od": u.urz, "dane": json.dumps(u.prosba(sw))}))
    assert len(sw.konto.wywolania) == ile and stary._stop.is_set()

    sw.k._pokoj_prosb._ws = sw.poczekalnia = AtrapaPrzekaznika()
    ja = Urzadzenie()
    assert sw.k.wpusc(ja.nr, ja.do_cyfr(sw))["ok"]


def test_prosba_sprawdzana_w_chwili_zmiany_adresu_przepada(sw):
    u = Urzadzenie()
    prosba, zapytaj = u.prosba(sw), sw.konto.zapytaj

    def w_trakcie(metoda, sciezka, *a, **kw):
        if sciezka == "prosba/sprawdz":
            sw.k._nowy_adres_prosb()
        return zapytaj(metoda, sciezka, *a, **kw)

    sw.konto.zapytaj = w_trakcie
    assert sw.do_poczekalni(u.urz, prosba) is None and not sw.k.prosby._prosby


@pytest.mark.parametrize("jak", ["okno", "konto"])
def test_po_wylogowaniu_z_konta_adres_jest_nowy(sw, jak, monkeypatch):
    sw.k._podaj_adres()
    adres = sw.k.adres()
    if jak == "okno":
        sw.k.wyloguj_z_konta()
        sw.k._podaj_adres()
        assert sw.k.sejf.dane["konto"] is None
    else:
        zapytaj = sw.konto.zapytaj
        monkeypatch.setattr(
            sw.konto, "zapytaj", lambda m, s, *a, **k: zapytaj(m, s, *a, **k) | {"zalogowane": s != "stan"}
        )
        sw.k.sprawdz_konto()
        nowy = sw.k.adres()
        sw.k.sprawdz_konto()
        assert sw.k.adres() == nowy  # zmienia się raz, nie co minutę
    assert sw.k.adres() != adres


@pytest.mark.parametrize("jak", ["cisza", "anulowana_przed", "anulowana_po"])
def test_przerwana_probe_widac_i_mozna_ja_odrzucic(sw, jak):
    u = Urzadzenie("obcy")
    if jak == "anulowana_po":
        u.do_cyfr(sw)
    else:
        sw.do_poczekalni(u.urz, u.prosba(sw))
    if jak == "cisza":
        assert not sw.k.prosby.lista()
        sw.czas.t += 30
    else:
        sw.do_poczekalni(u.urz, {"typ": "anuluj", "nr": u.nr})
    assert [(x["nr"], x["stan"]) for x in sw.k.prosby.lista()] == [(u.nr, "przerwana")]
    assert len(sw.k.prosby._policzone) == 1
    assert sw.k.to_nie_ja(u.nr) == {"ok": True, "wylogowane": True} and not sw.k.to_nie_ja(u.nr)["ok"]
    assert sw.k.prosby.lista()[0]["powod"] == "odrzucona" and len(sw.k.prosby._policzone) == 1


def test_nastepna_prosba_tego_samego_urzadzenia_zastepuje_przerwana_na_liscie(sw):
    u = Urzadzenie()
    u.do_cyfr(sw)
    sw.do_poczekalni(u.urz, {"typ": "anuluj", "nr": u.nr})
    v = Urzadzenie()
    v.do_cyfr(sw)
    assert [(x["nr"], x["stan"]) for x in sw.k.prosby.lista()] == [(v.nr, "czeka")]


def test_nazwa_urzadzenia_nie_oszuka_oka(sw):
    u = Urzadzenie("iPhone\u202e\n Ani\u200b", "urz_x")
    cyfry = u.do_cyfr(sw)
    assert sw.k.prosby.lista()[0]["nazwa"] == "iPhone Ani"
    assert sw.k.wpusc(u.nr, cyfry)["ok"]
    _, d = z_kodu(sw, "\u2066Mac\u0007")
    assert [x["nazwa"] for x in sw.k.lista()] == ["iPhone Ani", "Mac"]


def test_prosba_wygasa(sw):
    u = Urzadzenie()
    cyfry = u.do_cyfr(sw)
    sw.czas.t += 10 * 60
    assert sw.k.wpusc(u.nr, cyfry)["kod"] == "nie_czeka" and sw.ostatnia(u.urz)["powod"] == "wygasla"


def test_pelna_lista_nie_psuje_prosby_ani_powrotu(sw):
    for i in range(telefon.MAX_URZADZEN):
        sw.t.paruj(f"t{i}")
    u = Urzadzenie()
    cyfry = u.do_cyfr(sw)
    with pytest.raises(ValueError):
        sw.k.kod()
    assert sw.k.wpusc(u.nr, cyfry)["kod"] == "pelno"
    ktory = sw.t.lista()[0]["id"]
    sw.k.wstrzymaj(ktory)
    assert sw.k.wpusc(u.nr, cyfry)["ok"]
    assert sw.k.wznow(ktory) and len(sw.t.lista()) == telefon.MAX_URZADZEN + 1


# --- jedno urządzenie, jeden wpis -------------------------------------------------------------------------
def z_linku(sw, podpis=None):
    """Stary link z „Połącz telefon”: urządzenie mówi, kim jest, dopiero po połączeniu."""
    d = dict(zip(("pokoj", "urz", "klucz"), sw.t.paruj("Telefon")["adres"].split("#para=")[1].split("."), strict=True))
    return d, (zglos_klucz(sw, d, podpis) if podpis else None)


def zglos_klucz(sw, d, podpis):
    return sw.pilot(d, {"typ": "urzadzenia", "co": "klucz", "klucz": p.b64(p.publiczny(podpis))})


def ma_dostep(sw, d):
    try:
        return (sw.pilot(d, {"typ": "ping"}) or {}).get("typ") == "pong"
    except InvalidTag:  # podpisane „odłączono”, zaszyfrowane kluczem odłączenia
        return False


def od_wczoraj(sw):
    """Wpisy i wstrzymania sprzed doby (zapis ma dokładność do sekundy)."""
    wczoraj = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
    for lista in ("urzadzenia", "wstrzymane"):
        for w in sw.t._dane.get(lista, {}).values():
            w |= {k: wczoraj for k in ("dodano", "wstrzymano") if k in w}


@pytest.mark.parametrize("drugi", [z_kodu, z_cyfr])
@pytest.mark.parametrize("pierwszy", [z_kodu, z_cyfr])
@pytest.mark.parametrize("nazwa", ["MacBook Ani", "iPhone Ani", "Chrome Ani"])
def test_drugie_polaczenie_zastepuje_wpis_i_stary_klucz_nie_dziala(sw, nazwa, pierwszy, drugi):
    u, stary = pierwszy(sw, nazwa=nazwa)
    _, nowy = drugi(sw, nazwa="Inna nazwa", podpis=u.podpis)
    sw.uruchom()  # także po ponownym uruchomieniu programu
    assert not ma_dostep(sw, stary) and ma_dostep(sw, nowy)
    assert [(x["id"], x["wstrzymane"]) for x in sw.k.lista()] == [(nowy["urz"], False)]


def test_powrot_cyframi_z_nowym_kluczem_podpisu_poznajemy_po_numerze_na_koncie(sw):
    _, stary = z_cyfr(sw)
    _, nowy = z_cyfr(sw)
    assert not ma_dostep(sw, stary) and [x["id"] for x in sw.k.lista()] == [nowy["urz"]]
    sw.konto.odlacz("urz_tel")
    sw.k.sprawdz_konto()
    assert not ma_dostep(sw, nowy)


@pytest.mark.parametrize("jak", [z_kodu, z_cyfr])
def test_dwa_urzadzenia_o_tej_samej_nazwie_to_dwa_wpisy(sw, jak):
    _, a = z_cyfr(sw, "urz_a", "MacBook Air")
    b = jak(sw, nazwa="MacBook Air")[1]
    assert ma_dostep(sw, a) and ma_dostep(sw, b) and len(sw.k.lista()) == 2


def test_wstrzymane_nie_odzyska_dostepu_kodem_tylko_zgoda_przy_komputerze(sw):
    inny, di = z_kodu(sw, "Laptop")
    u, stary = z_cyfr(sw)
    sw.k.wstrzymaj(stary["urz"])
    sw.k._wpust = "wejscie"
    d = stary
    for _ in range(3):  # próbuje w kółko, także po ponownym uruchomieniu programu
        nowe = Urzadzenie("Zupełnie nowy telefon", podpis=u.podpis)
        d = nowe.odbierz_kod(sw.k.kody.przyjmij(nowe.powitanie(sw.k.kod()["adres"])))
        assert "wpust" not in d and not ma_dostep(sw, stary) and not ma_dostep(sw, d)
        assert decyzja(sw, nowe, d, "wznow", d["urz"]) is None
        wpis = next(x for x in sw.k.lista() if x["id"] == d["urz"])
        assert wpis["wstrzymane"] and wpis["prosi"] and wpis["konto"] == "urz_tel" and len(sw.k.lista()) == 2
        sw.uruchom()
    od_wczoraj(sw)
    assert decyzja(sw, inny, di, "wznow", d["urz"])["ok"]
    assert ma_dostep(sw, d) and not ma_dostep(sw, stary)


def test_cyfry_wpisane_przy_komputerze_przywracaja_wstrzymane_w_jednym_wpisie(sw):
    u, stary = z_cyfr(sw)
    sw.k.wstrzymaj(stary["urz"])
    _, nowy = z_cyfr(sw, podpis=u.podpis)
    assert ma_dostep(sw, nowy) and not ma_dostep(sw, stary) and len(sw.k.lista()) == 1


def test_wstrzymane_nie_wroci_z_nowym_kluczem_podpisu_ani_starym_linkiem(sw):
    u, stary = z_cyfr(sw)
    sw.k.wstrzymaj(stary["urz"])
    od_wczoraj(sw)
    _, d = z_kodu(sw)  # klucz podpisu zniknął z przeglądarki, więc zdradza je dopiero numer na koncie
    sw.pilot(d, {"typ": "urzadzenia", "co": "konto", "konto": "urz_tel"})
    assert not ma_dostep(sw, d) and [(x["id"], x["prosi"]) for x in sw.k.lista()] == [(d["urz"], True)]
    assert sw.k.wznow(d["urz"]) and ma_dostep(sw, d)
    assert sw.pilot(d, {"typ": "urzadzenia", "co": "konto", "konto": "urz_tel"})["ok"] and ma_dostep(sw, d)

    d, _ = z_linku(sw, u.podpis)
    sw.k.wstrzymaj(d["urz"])
    od_wczoraj(sw)
    e, _ = z_linku(sw, u.podpis)
    assert not ma_dostep(sw, e) and not ma_dostep(sw, d)
    f = Urzadzenie(podpis=u.podpis)
    f = f.odbierz_kod(sw.k.kody.przyjmij(f.powitanie(sw.k.kod()["adres"])))
    assert not ma_dostep(sw, f) and sum(x["wstrzymane"] for x in sw.k.lista()) == 1


def test_podwojne_wpisy_sprzed_tej_zmiany_znikaja_a_dzialajace_urzadzenie_zostaje(sw):
    u, d = z_kodu(sw)
    dawny = {**sw.t.wpis(d["urz"]), "konto_id": "urz_tel"}
    sw.t._dane["urzadzenia"]["a" * 16] = dict(dawny)
    sw.t._dane["wstrzymane"] = {"b" * 16: {**dawny, "wstrzymano": dawny["dodano"]}}
    assert zglos_klucz(sw, d, u.podpis)["zaufane"]
    assert sw.pilot(d, {"typ": "urzadzenia", "co": "konto", "konto": "urz_tel"})["ok"]
    assert ma_dostep(sw, d) and [x["id"] for x in sw.k.lista()] == [d["urz"]]


def test_klamiace_konto_nie_usuwa_dzialajacego_urzadzenia(sw):
    _, a = z_cyfr(sw)
    _, b = z_kodu(sw)
    assert sw.pilot(b, {"typ": "urzadzenia", "co": "konto", "konto": "urz_tel"})["kod"] == "zajete"
    assert ma_dostep(sw, a) and ma_dostep(sw, b)


def test_pelna_lista_wpuszcza_urzadzenie_ktore_na_niej_jest(sw):
    u, stary = z_cyfr(sw)
    for i in range(telefon.MAX_URZADZEN - 1):
        sw.t.paruj(f"t{i}")
    _, nowy = z_cyfr(sw, podpis=u.podpis)
    assert ma_dostep(sw, nowy) and not ma_dostep(sw, stary) and len(sw.t.lista()) == telefon.MAX_URZADZEN


@pytest.mark.parametrize("wstrzymane", [True, False])
def test_brak_miejsca_zostawia_stary_wpis_bez_zmian(sw, wstrzymane):
    _, stary = z_cyfr(sw)
    sw.k.wstrzymaj(stary["urz"])
    for i in range(telefon.MAX_URZADZEN):
        sw.t.paruj(f"t{i}")
    if not wstrzymane:
        sw.k.wznow(stary["urz"])
    sw.konto.odlacz("urz_tel")
    u = Urzadzenie()
    cyfry = u.do_cyfr(sw)
    sw.k.prosby._prosby[u.nr].konto["odlaczone"] = sw.konto.odlaczone[0]["kiedy"]
    przed = sw.t.wpisy(wstrzymane=wstrzymane)[stary["urz"]]
    assert sw.k.wpusc(u.nr, cyfry)["kod"] == "pelno"
    assert sw.t.wpisy(wstrzymane=wstrzymane)[stary["urz"]] == przed and not sw.k.sejf.dane["obsluzone"]


def test_to_nie_ja_konczy_prosbe_i_sesje_na_koncie_a_zaufanych_nie_rusza(sw):
    zaufany, d = z_kodu(sw)
    u = Urzadzenie("obcy")
    cyfry = u.do_cyfr(sw)
    assert decyzja(sw, zaufany, d, "odrzuc", u.nr) | {"id": 0} == {
        "ok": True,
        "wylogowane": True,
        "id": 0,
        "typ": "odpowiedz",
    }
    assert ("prosba/to-nie-ja", {"nr": u.nr}) in sw.konto.wywolania
    assert sw.k.wpusc(u.nr, cyfry)["kod"] == "nie_czeka" and sw.ostatnia(u.urz)["powod"] == "odrzucona"
    assert len(sw.t.lista()) == 1


# --- decyzje, wstrzymanie, odłączenie -----------------------------------------------------------------
def test_decyzja_dziala_raz_takze_po_restarcie(sw):
    a, da = z_kodu(sw)
    _, db = z_kodu(sw, "drugi")
    tekst = a.decyzja(sw, da, "wstrzymaj", db["urz"])
    assert sw.k.decyzja(da["urz"], tekst)["ok"]
    sw.k.wznow(db["urz"])
    assert sw.k.decyzja(da["urz"], tekst)["kod"] == "powtorka"
    sw.uruchom()
    assert sw.k.decyzja(da["urz"], tekst)["kod"] == "powtorka" and sw.t.wpis(db["urz"])


def test_decyzja_innego_komputera_stara_i_cudza_odpada(sw):
    a, da = z_kodu(sw)
    b, db = z_kodu(sw, "drugi")
    for tekst in (
        a.decyzja(sw, da, "odlacz", db["urz"], komputer="0" * 32),
        a.decyzja(sw, da, "odlacz", db["urz"], czas=teraz_ms() - 11 * 60_000),
        a.decyzja(sw, da, "odlacz", db["urz"], czas=teraz_ms() + 11 * 60_000),
        a.decyzja(sw, da, "odlacz", db["urz"], numer="x"),
        a.decyzja(sw, da, "skasuj", db["urz"]),
        b.decyzja(sw, da, "odlacz", db["urz"]),  # podpisał ktoś inny, niż twierdzi
        b.decyzja(sw, db, "odlacz", da["urz"]),  # przyszło kanałem innego urządzenia
    ):
        assert sw.k.decyzja(da["urz"], tekst) == {"kod": "podpis"}
    assert len(sw.t.lista()) == 2


def test_klucz_i_numer_komputera_zostaja_po_restarcie_takze_bez_zmian(tmp_path):
    a, b = Sejf(tmp_path), Sejf(tmp_path)
    assert (a.komputer, a.publiczny, a.dane["pokoje"]) == (b.komputer, b.publiczny, b.dane["pokoje"])
    tylko_wlasciciel(tmp_path / "urzadzenia.json")


def test_stare_numery_nie_wracaja_po_wyczyszczeniu(tmp_path, monkeypatch):
    monkeypatch.setattr("openkamil.urzadzenia.sejf.NAJWIECEJ_NUMEROW", 3)
    s = Sejf(tmp_path)
    assert all(s.zuzyj(str(i), 100 + i) for i in range(5))
    s = Sejf(tmp_path)
    assert not s.zuzyj("0", 100) and not s.zuzyj("4", 104) and s.zuzyj("9", 200)


def test_wstrzymany_traci_wszystko_i_moze_tylko_poprosic(sw):
    a, da = z_kodu(sw)
    _, db = z_kodu(sw, "drugi")
    assert decyzja(sw, a, da, "wstrzymaj", db["urz"])["ok"]
    for typ in ("ping", "urzadzenia"):
        odp = sw.pilot(db, {"typ": typ, "co": "lista"})
        assert odp is None or set(odp) == {"id", "typ"} and odp["typ"] == "wstrzymany"
        sw.czas.t += 11
    sw.uruchom()  # wstrzymanie zostaje po restarcie
    prosby = []
    sw.t.powiadom_o_nowym = lambda *a: prosby.append(a)
    klucz = telefon._z_b64(db["klucz"])
    for i in range(3):
        od_telefonu(sw.t, db["pokoj"], db["urz"], klucz, {"id": f"p{i}", "czas": teraz_ms(), "typ": "popros"})
    assert len(prosby) == 1 and prosby[0][2] == [da["urz"]]
    assert [x["prosi"] for x in sw.k.lista()] == [False, True]
    ile = len(sw.t._ws.wyslane)
    assert decyzja(sw, a, da, "wznow", db["urz"])["ok"]
    do_b = [w for w in sw.t._ws.wyslane[ile:] if w["do"] == db["urz"]]  # otwarty telefon dowiaduje się od razu
    o = odszyfruj(klucz, db["pokoj"], db["urz"], "k2t", do_b[0]["dane"])
    assert (o["typ"], o["koniec"]) == ("wstrzymany", True)
    assert sw.pilot(db, {"typ": "ping"})["typ"] == "pong"


def test_po_wznowieniu_stare_polecenie_nie_wykona_sie_drugi_raz(sw):
    _, d = z_kodu(sw)
    klucz, m = telefon._z_b64(d["klucz"]), {"id": "polecenie1", "czas": teraz_ms(), "typ": "ping"}
    dane = telefon.szyfruj(klucz, d["pokoj"], d["urz"], "t2k", m)
    ile = lambda: len([w for w in sw.t._ws.wyslane if w["do"] == d["urz"]])  # noqa: E731
    wyslij = lambda: sw.t._odbierz(json.dumps({"typ": "wiadomosc", "od": d["urz"], "dane": dane}))  # noqa: E731
    przed = ile()
    wyslij()
    assert ile() == przed + 1
    sw.k.wstrzymaj(d["urz"])
    sw.t.wpusc("prosba")  # link dla kogoś z zespołu też nie kasuje pamięci wstrzymanego
    sw.k.wznow(d["urz"])
    przed = ile()
    wyslij()
    assert ile() == przed
    assert sw.pilot(d, {"typ": "ping"})["typ"] == "pong"


def test_starsza_wersja_kamila_nie_wpuszcza_wstrzymanego(sw):
    _, d = z_kodu(sw)
    sw.k.wstrzymaj(d["urz"])
    sw.uruchom()
    sw.t.urzadzenia = None  # starsza wersja albo wyłączona funkcja
    ile = len(sw.t._ws.wyslane)
    od_telefonu(sw.t, d["pokoj"], d["urz"], telefon._z_b64(d["klucz"]), {"id": "1", "czas": teraz_ms(), "typ": "ping"})
    assert len(sw.t._ws.wyslane) == ile
    sw.t._zapisz()
    sw.uruchom()
    assert sw.k.lista()[0]["wstrzymane"] and sw.k.wznow(d["urz"])


def test_wstrzymane_urzadzenie_nie_decyduje(sw):
    a, da = z_kodu(sw)
    _, db = z_kodu(sw, "drugi")
    tekst = a.decyzja(sw, da, "odlacz", db["urz"])
    sw.k.wstrzymaj(da["urz"])
    assert sw.k.decyzja(da["urz"], tekst)["kod"] == "podpis"


# --- konto --------------------------------------------------------------------------------------------
def test_konto_bez_podpisu_tylko_wstrzymuje(sw):
    _, d = z_cyfr(sw)
    sw.pilot(d, {"typ": "ping"})
    sw.konto.odlacz("urz_tel")
    sw.k.sprawdz_konto()
    assert not sw.t.lista() and sw.k.lista()[0]["wstrzymane"]
    assert not [w for w in sw.konto.wywolania if w[0] == "usuniete"]
    sw.k.wznow(d["urz"])
    sw.k.sprawdz_konto()  # ta sama wiadomość z konta nie wstrzyma drugi raz
    assert sw.t.wpis(d["urz"])
    sw.konto.odlacz("urz_tel", kiedy="2026-12-26T21:00:00.000Z")
    sw.k.sprawdz_konto()
    assert not sw.t.wpis(d["urz"])


def test_podpisane_odlaczenie_przez_konto_usuwa(sw):
    a, da = z_kodu(sw)
    _, d = z_cyfr(sw)
    sw.pilot(d, {"typ": "ping"})
    sw.konto.odlacz("urz_tel", a.decyzja(sw, da, "odlacz", d["urz"], czas=teraz_ms() - 5 * 24 * 3600 * 1000))
    sw.k.sprawdz_konto()
    assert [x["id"] for x in sw.k.lista()] == [da["urz"]]
    assert ("usuniete", {"id": "urz_tel"}) in sw.konto.wywolania


@pytest.mark.parametrize("co", ["falszywy", "inny_komputer", "powtorzony", "inne_urzadzenie", "smiec"])
def test_zly_podpis_z_konta_tylko_wstrzymuje(sw, co):
    a, da = z_kodu(sw)
    _, d = z_cyfr(sw)
    sw.pilot(d, {"typ": "ping"})
    podpis = {
        "falszywy": lambda: Urzadzenie().decyzja(sw, da, "odlacz", d["urz"]),
        "inny_komputer": lambda: a.decyzja(sw, da, "odlacz", d["urz"], komputer="1" * 32),
        "powtorzony": lambda: a.decyzja(sw, da, "odlacz", d["urz"], numer="e" * 32),
        "inne_urzadzenie": lambda: a.decyzja(sw, da, "odlacz", da["urz"]),
        "smiec": lambda: "abc",
    }[co]()
    if co == "powtorzony":
        sw.k.sejf.zuzyj("e" * 32, teraz_ms())
        sw.uruchom()
    sw.konto.odlacz("urz_tel", podpis)
    sw.k.sprawdz_konto()
    assert {x["id"]: x["wstrzymane"] for x in sw.k.lista()} == {da["urz"]: False, d["urz"]: True}


def test_podmieniany_smiec_nie_wstrzymuje_przywroconego_a_wazny_podpis_usuwa(sw):
    a, da = z_kodu(sw)
    _, d = z_cyfr(sw)
    sw.pilot(d, {"typ": "ping"})
    sw.konto.odlacz("urz_tel")
    sw.k.sprawdz_konto()
    assert sw.k.wznow(d["urz"])
    for podpis in ("smiec1", "smiec2", a.decyzja(sw, da, "odlacz", da["urz"])):
        sw.konto.odlacz("urz_tel", podpis)
        sw.k.sprawdz_konto()
        assert sw.t.wpis(d["urz"])
    sw.konto.odlacz("urz_tel", a.decyzja(sw, da, "odlacz", d["urz"]))
    sw.k.sprawdz_konto()
    assert [x["id"] for x in sw.k.lista()] == [da["urz"]]


def test_adres_komputera_dochodzi_do_konta_po_awarii(sw):
    podane = lambda: [c for s, c in sw.konto.wywolania if s == "to-urzadzenie"]  # noqa: E731
    sw.konto.awaria = True
    sw.k._podaj_adres()
    sw.konto.awaria = False
    sw.konto.wywolania.clear()
    sw.k.sprawdz_konto()
    sw.k.sprawdz_konto()
    assert podane() == [{"kamil": True, "adres": sw.k.adres()}]
    assert sw.t._dane["pokoj"] not in sw.k.adres()


def test_awaria_konta_nikogo_nie_odlacza(sw):
    _, d = z_cyfr(sw)
    sw.konto.awaria = True
    with pytest.raises(BladKonta):
        sw.k.sprawdz_konto()
    assert sw.pilot(d, {"typ": "ping"})["typ"] == "pong"
    z_kodu(sw)  # kod działa bez konta


def test_dawne_odlaczenie_nie_wstrzymuje_nowo_wpuszczonego(sw):
    sw.konto.odlacz("urz_tel")
    u = Urzadzenie()
    prosba = u.prosba(sw)
    sw.konto.prosby[u.nr] |= {"odlaczone": sw.konto.odlaczone[0]["kiedy"]}
    cyfry = u.uzgodnij(sw.do_poczekalni(u.urz, prosba))
    sw.do_poczekalni(u.urz, u.odslon())
    assert sw.k.wpusc(u.nr, cyfry)["ok"]
    sw.k.sprawdz_konto()
    assert len(sw.t.lista()) == 1


def test_telefon_nie_ucieknie_przed_odlaczeniem_zmieniajac_konto(sw):
    _, d = z_kodu(sw)
    _, e = z_kodu(sw, "drugi")
    zglos = lambda x, i: sw.pilot(x, {"typ": "urzadzenia", "co": "konto", "konto": i})  # noqa: E731
    assert zglos(d, "urz_a")["ok"] and zglos(d, "urz_a")["ok"]
    assert zglos(d, "urz_b")["kod"] == "inne_konto" and zglos(e, "urz_a")["kod"] == "zajete"
    sw.konto.awaria = True
    assert zglos(e, "urz_c")["kod"] == "siec"


# --- dzisiejsze telefony --------------------------------------------------------------------------------
def test_stary_telefon_json_dziala_bez_skanu_i_z_tym_samym_kluczem(sw):
    """Plik sprzed tej funkcji: bez nowych pól."""
    klucz, push = os.urandom(32), {"endpoint": "https://push.test/x", "jezyk": "pl"}
    pokoj = "c" * 32
    stary = {
        "pokoj": pokoj,
        "token": "t" * 64,
        "urzadzenia": {
            f"{i:016x}": {
                "klucz": telefon._b64(klucz),
                "nazwa": f"tel{i}",
                "dodano": "2026-12-01T10:00:00+00:00",
                "ostatnio": None,
                "push": push,
            }
            for i in range(3)
        },
    }
    (sw.katalog / telefon.PLIK).write_text(json.dumps(stary))
    sw.uruchom()
    for i in range(3):
        d = {"pokoj": pokoj, "urz": f"{i:016x}", "klucz": telefon._b64(klucz)}
        assert sw.pilot(d, {"typ": "ping"})["typ"] == "pong"
    po = json.loads((sw.katalog / telefon.PLIK).read_text())
    assert po["pokoj"] == pokoj and [w["klucz"] for w in po["urzadzenia"].values()] == [telefon._b64(klucz)] * 3
    assert all(w["push"] == push for w in po["urzadzenia"].values())
    assert not any(x["zaufane"] for x in sw.k.lista())


@pytest.mark.parametrize("gdzie", ["okno", "zaufane"])
def test_stary_telefon_zyskuje_prawa_dopiero_po_potwierdzeniu(sw, gdzie):
    a, da = z_kodu(sw)
    stary = Urzadzenie("stary")
    s = dict(zip(("pokoj", "urz", "klucz"), sw.t.paruj("stary")["adres"].split("#para=")[1].split("."), strict=True))
    zglos = {"typ": "urzadzenia", "co": "klucz", "klucz": p.b64(p.publiczny(stary.podpis))}
    assert sw.pilot(s, zglos)["zaufane"] is False
    assert decyzja(sw, stary, s, "wstrzymaj", da["urz"])["kod"] == "podpis"
    czeka = next(x["klucz_czeka"] for x in sw.k.lista() if x["id"] == s["urz"])
    assert not sw.k.zaufaj(s["urz"], "0" * 64)
    if gdzie == "okno":
        assert sw.k.zaufaj(s["urz"], czeka)
    else:
        assert decyzja(sw, a, da, "klucz", s["urz"], klucz=czeka)["ok"]
    assert sw.pilot(s, zglos)["zaufane"] is True
    assert decyzja(sw, stary, s, "wstrzymaj", da["urz"])["ok"]


def test_wylaczona_funkcja_nie_zmienia_telefonow(sw, monkeypatch):
    sw.t.urzadzenia = None
    s = dict(zip(("pokoj", "urz", "klucz"), sw.t.paruj("t")["adres"].split("#para=")[1].split("."), strict=True))
    assert "urzadzenia" not in sw.pilot(s, {"typ": "ping"})["umie"]
    from openkamil import urzadzenia

    assert not urzadzenia.wlaczone()


def test_nieodebrany_wpis_znika_po_dziesieciu_minutach(sw, monkeypatch):
    u = Urzadzenie()
    d = u.odbierz_kod(sw.k.kody.przyjmij(u.powitanie(sw.k.kod()["adres"])))
    sw.t._dane["urzadzenia"][d["urz"]]["dodano"] = "2026-12-01T10:00:00+00:00"
    assert sw.t.wpis(d["urz"]) is None and not sw.k.lista()
    assert kom.skrot_klucza("x") != kom.skrot_klucza("y")


def test_poczekalnia_zamknieta_w_trakcie_laczenia_nie_zostaje_w_starym_pokoju():
    """`zamknij` trafia w chwilę, gdy połączenia jeszcze nie ma: nikt go potem nie zamknie, więc pętla kończy sama."""
    czytane, polaczenia = [], []

    class Ws:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            polaczenia.append("zamknięte")

        def __iter__(self):
            czytane.append(1)
            return iter(())

    def polacz(*_, **__):
        p_.zamknij()
        return Ws()

    p_ = poczekalnia.Poczekalnia(
        "prosby", "wss://p.test", {"pokoj": "a" * 32, "token": "t"}, lambda *a: None, lambda: True, polacz
    )
    p_._petla()
    assert polaczenia == ["zamknięte"] and not czytane
