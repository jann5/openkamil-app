"""Usunięcie konta i zmiana maila: potwierdza okno na komputerze, a po usunięciu Kamil działa tu dalej."""

import threading
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.hashes import SHA256

from openkamil.urzadzenia import protokol as p
from openkamil.urzadzenia.konto import BladKonta
from tests.test_urzadzenia_komputer import sw, z_cyfr, z_kodu  # noqa: F401  (fixture)

NUMER = "ab" * 16


class Zmiany:
    """Konto z `zmiany.js` w najkrótszej postaci: zna klucz komputera, który je założył, i jeden numer naraz."""

    def __init__(self, sw):  # noqa: F811
        self.sw, self.stare = sw, sw.konto.zapytaj
        self.klucz = p.b64(p.publiczny(sw.k.sejf.klucz_zgody()))
        self.jest, self.mail, self.numer, self.wyslane = True, "ja@example.com", None, []
        self.zgubione = 0  # ile odpowiedzi na usunięcie ginie już po usunięciu
        self.siec = self.zalozyl_inny = self.czeka = self.wylogowany = self.odlaczony = False
        self.na_co = None  # do czego służy wydany numer
        sw.konto.zapytaj = self.zapytaj

    def zapytaj(self, metoda, sciezka, cialo=None, *, sesja="", jezyk="pl"):
        self.wyslane.append((sciezka, cialo))
        if self.siec:
            raise BladKonta(0, "siec")
        if not self.jest:
            raise BladKonta(401, "zaloguj")
        if sciezka == "wyloguj":
            self.odlaczony = True
            return {}
        if self.odlaczony and sciezka != "usun-konto" and (cialo or {}).get("co") != "usun":
            if sciezka == "stan":
                return {"zalogowane": False, "odlaczony": True, "odlaczone": []}
            raise BladKonta(401, "wylogowano", "", True)
        if sciezka == "zgoda":
            assert sesja == "s"  # także po wylogowaniu: podpis idzie z ostatnią sesją
            self.na_co = cialo["co"]
            if self.zalozyl_inny or self.czeka:
                raise BladKonta(403, "na_komputerze")
            self.numer = NUMER
            return {"numer": NUMER, "urzadzenie": "urz_mac"}
        if sciezka in ("usun-konto", "mail"):
            if self.zalozyl_inny:
                raise BladKonta(403, "na_komputerze", "Zrobisz to na innym komputerze.")
            if not self.czeka:
                self.sprawdz(cialo, "usun" if sciezka == "usun-konto" else "mail")
            if sciezka == "mail":
                return {"wazny_s": 600}
            if self.czeka:
                return {"czeka": "2027-01-02T10:00:00.000Z"}
            time.sleep(0.02)
            self.jest = False
            if self.zgubione:
                self.zgubione -= 1
                raise BladKonta(0, "siec")
            return {"usuniete": True}
        if sciezka == "mail/kod":
            if cialo["kod"] != "DOBRY":
                raise BladKonta(403, "zly", "Zły kod.")
            self.mail = "nowy@example.com"
            return {"mail": self.mail}
        if self.wylogowany and sciezka in ("stan", "moje"):
            raise BladKonta(401, "wylogowano")
        if sciezka in ("stan", "moje"):
            return {"zalogowane": True, "odlaczone": [], "mail": self.mail}
        return self.stare(metoda, sciezka, cialo, sesja=sesja, jezyk=jezyk)

    def sprawdz(self, cialo, co):
        podpis = p.z_b64(cialo["podpis"])
        assert len(podpis) == 64 and cialo["numer"] == self.numer and self.na_co == co
        self.numer = None
        mail = self.mail if co == "usun" else cialo["nowy"]
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p.z_b64(self.klucz)).verify(
            encode_dss_signature(int.from_bytes(podpis[:32], "big"), int.from_bytes(podpis[32:], "big")),
            f"openkamil-konto|1|{co}|urz_mac|{NUMER}|{mail}".encode(),
            ec.ECDSA(SHA256()),
        )

    def ile(self, sciezka):
        return sum(s == sciezka for s, _ in self.wyslane)


@pytest.fixture
def konto(sw):  # noqa: F811
    return Zmiany(sw)


def test_usuniecie_odlacza_urzadzenia_z_konta_a_te_z_kodu_qr_zostawia(sw, konto):  # noqa: F811
    _, z_konta = z_cyfr(sw)
    _, z_qr = z_kodu(sw)
    sw.t.ustaw(z_qr["urz"], konto_id="urz_qr")
    pokoj = sw.k.sejf.dane["pokoje"]["prosby"]["pokoj"]
    znak = sw.k.sejf.dane["znak"]
    assert sw.k.usun_konto() == {"usuniete": True, "czeka": None}
    assert set(sw.t.wpisy()) == {z_qr["urz"]} and not sw.t.wpisy()[z_qr["urz"]].get("konto_id")
    assert sw.pilot(z_konta, {"typ": "ping"}) is None
    assert sw.k.stan()["konto"] is None
    assert sw.k.sejf.dane["pokoje"]["prosby"]["pokoj"] != pokoj
    assert sw.k.sejf.dane["znak"] == znak


def test_dwa_klikniecia_naraz_usuwaja_raz(sw, konto):  # noqa: F811
    wyniki = []
    watki = [threading.Thread(target=lambda: wyniki.append(sw.k.usun_konto())) for _ in range(2)]
    [w.start() for w in watki]
    [w.join() for w in watki]
    assert wyniki == [{"usuniete": True, "czeka": None}] * 2 and konto.ile("usun-konto") == 1


def test_zgubiona_odpowiedz_nie_zostawia_konta_w_pol_drogi(sw, konto):  # noqa: F811
    z_cyfr(sw)
    konto.zgubione = 1
    assert sw.k.usun_konto()["usuniete"]
    assert not sw.t.wpisy() and sw.k.stan()["konto"] is None


def test_dlugi_brak_sieci_po_usunieciu_konczy_sie_przy_nastepnym_sprawdzeniu(sw, konto):  # noqa: F811
    z_cyfr(sw)
    prawdziwe = sw.k._usun_na_koncie

    def raz(*a):
        try:
            return prawdziwe(*a)
        finally:
            konto.siec = True

    konto.zgubione, sw.k._usun_na_koncie = 1, raz
    with pytest.raises(BladKonta):
        sw.k.usun_konto()
    assert len(sw.t.wpisy()) == 1
    konto.siec = False
    sw.uruchom()  # także po ponownym włączeniu Kamila
    sw.k.sprawdz_konto()
    assert not sw.t.wpisy() and sw.k.sejf.dane["konto"] is None


def test_bez_sieci_nic_nie_znika_a_pozniejsze_wylogowanie_nikogo_nie_odlacza(sw, konto):  # noqa: F811
    z_cyfr(sw)
    konto.siec = True
    with pytest.raises(BladKonta):
        sw.k.usun_konto()
    sw.k.sejf.ustaw(konto={**sw.k.sejf.dane["konto"], "usuwane": True})
    konto.siec = False
    sw.k.sprawdz_konto()  # konto dalej jest
    konto.jest = False
    sw.k.sprawdz_konto()  # ktoś wylogował ten komputer
    assert len(sw.t.wpisy()) == 1 and sw.k.sejf.dane["konto"]["wylogowany"]


def test_wylogowany_komputer_nie_udaje_ze_usunal_konto(sw, konto):  # noqa: F811
    z_cyfr(sw)
    konto.jest = False
    with pytest.raises(BladKonta) as e:
        sw.k.usun_konto()
    assert e.value.kod == "zaloguj" and len(sw.t.wpisy()) == 1 and sw.k.sejf.dane["konto"]


def test_wylogowany_pierwszy_komputer_dalej_usuwa_konto_i_zmienia_mail(sw, konto):  # noqa: F811
    """Kto ma cudzą skrzynkę, klika „Wyloguj wszędzie”. Konto przyjmuje podpis tego komputera bez logowania."""
    _, d = z_cyfr(sw)
    sw.k.sejf.ustaw(zalozyl=True, zalozone_tu=["urz_mac"])
    assert sw.k.stan()["zalozone"] is None  # zalogowany: wszystko jest w zwykłych wierszach konta
    konto.wylogowany = True
    sw.k.sprawdz_konto()
    assert (sw.k.stan()["konto"], sw.k.stan()["zalozone"]) == (None, {"mail": "ja@example.com", "zmieni_mail": True})
    assert sw.k.zmien_mail("nowy@example.com") == {"wazny_s": 600}
    sw.k.potwierdz_mail("DOBRY")
    assert (sw.k.stan()["konto"], sw.k.stan()["zalozone"]) == (None, {"mail": "nowy@example.com", "zmieni_mail": True})
    assert d["urz"] in sw.t.wpisy()
    assert sw.k.usun_konto() == {"usuniete": True, "czeka": None}
    assert sw.k.stan()["zalozone"] is None and not sw.t.wpisy()


def odlacza_obcy(sw, konto):  # noqa: F811
    konto.odlaczony = True
    sw.k.sprawdz_konto()


def odlacza_obcy_od_okna(sw, konto):  # noqa: F811
    konto.odlaczony = True
    with pytest.raises(BladKonta):
        sw.k.konto_okna("GET", "moje", None)


def wlasne_wyloguj(sw, konto):  # noqa: F811
    sw.k.wyloguj_z_konta()
    assert sw.k.sejf.dane["konto"] is None


@pytest.mark.parametrize("jak", [odlacza_obcy, odlacza_obcy_od_okna, wlasne_wyloguj])
def test_odlaczony_pierwszy_komputer_usuwa_konto_bez_logowania_ale_maila_nie_zmienia(sw, konto, jak):  # noqa: F811
    z_cyfr(sw)
    sw.k.sejf.ustaw(zalozyl=True, zalozone_tu=["urz_mac"])
    jak(sw, konto)
    sw.uruchom()  # pamięta to po starcie programu
    assert (sw.k.stan()["konto"], sw.k.stan()["zalozone"]) == (None, {"mail": "ja@example.com", "zmieni_mail": False})
    with pytest.raises(BladKonta) as e:
        sw.k.zmien_mail("nowy@example.com")
    assert e.value.status == 401 and konto.ile("mail") == 0
    assert sw.k.usun_konto() == {"usuniete": True, "czeka": None}
    assert sw.k.stan()["zalozone"] is None and not sw.t.wpisy() and not sw.k.sejf.dane["zszedl"]


def test_wlasne_wyloguj_nie_wraca_na_konto_a_przerwane_usuniecie_da_sie_dokonczyc(sw, konto):  # noqa: F811
    z_cyfr(sw)
    sw.k.sejf.ustaw(zalozyl=True, zalozone_tu=["urz_mac"])
    konto.siec = True  # konto nie dowiedziało się o wylogowaniu, więc sesja na nim jeszcze żyje
    sw.k.wyloguj_z_konta()
    konto.siec, ile = False, len(konto.wyslane)
    sw.k.sprawdz_konto()
    assert len(konto.wyslane) == ile and sw.k.stan()["konto"] is None and sw.k.kto_na_koncie() is None
    konto.zgubione, prawdziwe = 1, sw.k._usun_na_koncie

    def raz(*a):
        try:
            return prawdziwe(*a)
        finally:
            konto.siec = True

    sw.k._usun_na_koncie = raz
    with pytest.raises(BladKonta):
        sw.k.usun_konto()
    konto.siec, sw.k._usun_na_koncie = False, prawdziwe
    assert sw.k.usun_konto() == {"usuniete": True, "czeka": None}  # człowiek klika drugi raz, a konta już nie ma
    assert sw.k.stan()["zalozone"] is None and not sw.t.wpisy()


def test_po_wlasnym_wyloguj_klucz_sesji_zostaje_tylko_na_pierwszym_komputerze(sw, konto):  # noqa: F811
    sw.k.sejf.ustaw(zalozyl=False)
    sw.k.wyloguj_z_konta()
    assert not sw.k.sejf.dane["zszedl"] and sw.k.stan()["zalozone"] is None
    with pytest.raises(BladKonta) as e:
        sw.k.usun_konto()
    assert e.value.kod == "zaloguj" and konto.ile("zgoda") == 0


@pytest.mark.parametrize("zalozyl", [False, None])
def test_wylogowany_komputer_ktory_nie_zakladal_konta_nic_nie_proponuje(sw, konto, zalozyl):  # noqa: F811
    sw.k.sejf.ustaw(zalozyl=zalozyl)
    konto.wylogowany = True
    sw.k.sprawdz_konto()
    assert sw.k.stan()["konto"] is None and sw.k.stan()["zalozone"] is None


def test_konto_zalozone_na_innym_komputerze_odmawia_i_nic_nie_znika(sw, konto):  # noqa: F811
    z_cyfr(sw)
    konto.zalozyl_inny = True
    for zrob in (sw.k.usun_konto, lambda: sw.k.zmien_mail("nowy@example.com")):
        with pytest.raises(BladKonta) as e:
            zrob()
        assert e.value.kod == "na_komputerze"
    assert "podpis" not in konto.wyslane[-1][1]
    assert len(sw.t.wpisy()) == 1 and not sw.k.sejf.dane["konto"].get("usuwane")


def test_konto_bez_komputera_czeka_siedem_dni(sw, konto):  # noqa: F811
    z_cyfr(sw)
    konto.czeka = True
    assert sw.k.usun_konto() == {"usuniete": False, "czeka": "2027-01-02T10:00:00.000Z"}
    assert len(sw.t.wpisy()) == 1 and sw.k.stan()["konto"] == "ja@example.com"


def test_nowy_mail_dziala_dopiero_po_kodzie(sw, konto):  # noqa: F811
    _, d = z_cyfr(sw)
    assert sw.k.zmien_mail(" Nowy@Example.com ") == {"wazny_s": 600}
    assert konto.wyslane[-1][1]["nowy"] == "nowy@example.com"
    with pytest.raises(BladKonta):
        sw.k.potwierdz_mail("ZLY")
    assert sw.k.stan()["konto"] == "ja@example.com"
    assert sw.k.potwierdz_mail("DOBRY")["mail"] == "nowy@example.com"
    assert sw.k.stan()["konto"] == "nowy@example.com" and d["urz"] in sw.t.wpisy()


@pytest.mark.parametrize("numer, zostaje", [("urz_mac", True), ("urz_inny", False)])
def test_po_zmianie_maila_na_innym_komputerze_to_dalej_to_samo_konto(sw, numer, zostaje):  # noqa: F811
    _, d = z_cyfr(sw)
    przed = sw.t.wpisy()[d["urz"]]["konto_id"]
    sw.k.sejf.ustaw(konto=None, mail="ja@example.com", numer_na_koncie="urz_mac")
    stare = sw.konto.zapytaj

    def zapytaj(metoda, sciezka, cialo=None, **k):
        if sciezka == "wejscie":
            assert len(cialo["urzadzenie"]["klucz"]) == 87
            return {"sesja": "s2", "urzadzenie": numer, "mail": "nowy@example.com"}
        return stare(metoda, sciezka, cialo, **k)

    sw.konto.zapytaj = zapytaj
    sw.k.zaloguj_na_konto("KOD")
    assert sw.t.wpisy()[d["urz"]].get("konto_id") == (przed if zostaje else None)
