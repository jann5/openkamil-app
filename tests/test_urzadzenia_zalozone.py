"""Komputer, który założył konto: znak życia jego kluczem i decyzja o prośbie usunięcia z innego urządzenia."""

import threading
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.hashes import SHA256

from openkamil.urzadzenia import protokol as p
from openkamil.urzadzenia import zalozone
from openkamil.urzadzenia.konto import BladKonta
from tests.test_urzadzenia_komputer import sw, z_cyfr  # noqa: F401  (fixture)

OD = 1_798_000_000_000


class Konta:
    """`POST zyje` z `web/konto-worker/zmiany.js`: sprawdza podpis i pilnuje, że numer działa raz na treść."""

    def __init__(self, sw):  # noqa: F811
        self.sw, self.stare = sw, sw.konto.zapytaj
        self.konta = {"konto_1": "ja@example.com"}
        self.numery = {"konto_1": "urz_mac"}  # numer tego komputera na kontach, które założył
        self.prosby: dict[str, int] = {}
        self.znaki, self.wyslane = 0, []
        self.siec = self.zgub = False
        self.po_prosbie = False
        sw.konto.zapytaj = self.zapytaj

    def zapytaj(self, metoda, sciezka, cialo=None, *, sesja="", jezyk="pl"):
        self.wyslane.append((sciezka, cialo))
        if self.siec:
            raise BladKonta(0, "siec")
        if sciezka == "zyje/numer":
            assert not sesja
            return {"numer": f"{len(self.wyslane)}.abc"}
        if sciezka == "zyje":
            assert not sesja
            return self.zyje(cialo)
        if sciezka in ("stan", "moje"):
            mail = (self.sw.k.sejf.dane["konto"] or {}).get("mail")
            konto = next((k for k, m in self.konta.items() if m == mail), None)
            if konto is None:
                raise BladKonta(401, "zaloguj")
            zmiana = None
            if konto in self.prosby:
                kiedy = None if self.po_prosbie else "2027-01-17T10:00:00.000Z"
                zmiana = {"co": "usun", "kiedy": kiedy, "komputer": "Mac Ani", "odezwal": self.po_prosbie}
            return {"zalogowane": True, "odlaczone": [], "mail": mail, "zmiana": zmiana}
        return self.stare(metoda, sciezka, cialo, sesja=sesja, jezyk=jezyk)

    def zyje(self, c):
        podpis = p.z_b64(c["podpis"])
        tresc = "|".join(str(c.get(x, "")) for x in ("numer", "decyzja", "konto", "od"))
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p.z_b64(c["klucz"])).verify(
            encode_dss_signature(int.from_bytes(podpis[:32], "big"), int.from_bytes(podpis[32:], "big")),
            f"openkamil-zyje|1|{tresc}".encode(),
            ec.ECDSA(SHA256()),
        )
        zna = bool(self.konta)
        self.znaki += 1
        self.po_prosbie = True
        if c.get("decyzja"):
            if self.prosby.get(c["konto"]) != int(c["od"]):
                raise BladKonta(403, "zgoda")
            del self.prosby[c["konto"]]
            if c["decyzja"] == "usun":
                del self.konta[c["konto"]]
            if self.zgub:
                self.zgub = False
                raise BladKonta(0, "siec")
        return {
            "zna": zna,
            "prosby": [{"konto": k, "mail": self.konta[k], "od": od} for k, od in self.prosby.items()],
            "urzadzenia": [n for k, n in self.numery.items() if k in self.konta],
        }

    def popros(self, konto="konto_1"):
        self.prosby[konto], self.po_prosbie = OD, False


@pytest.fixture
def konta(sw):  # noqa: F811
    sw.k.sejf.klucz_zgody()
    sw.k.sejf.ustaw(mail="ja@example.com")
    return Konta(sw)


def test_znak_zycia_co_szesc_godzin_takze_po_wylogowaniu(sw, konta):  # noqa: F811
    z = sw.k.zalozone
    z.gdy_pora()
    z.gdy_pora()
    assert konta.znaki == 1
    sw.k.wyloguj_z_konta()
    sw.czas.t += zalozone.ZYJE_CO_S - 1
    z.gdy_pora()
    assert konta.znaki == 1
    sw.czas.t += 1
    z.gdy_pora()
    assert konta.znaki == 2


def test_po_awarii_nastepna_proba_przychodzi_szybciej(sw, konta):  # noqa: F811
    konta.siec = True
    sw.k.zalozone.gdy_pora()
    konta.siec = False
    sw.k.zalozone.gdy_pora()
    assert konta.znaki == 0
    sw.czas.t += zalozone.PO_BLEDZIE_CO_S
    sw.k.zalozone.gdy_pora()
    assert konta.znaki == 1


def test_komputer_ktory_niczego_nie_zalozyl_nie_daje_znakow(sw, konta):  # noqa: F811
    konta.konta.clear()
    sw.k.zalozone.gdy_pora()
    assert not sw.k.zalozone.moze()
    sw.uruchom()  # pamięta to po starcie programu, a nowe logowanie pyta od nowa
    assert not sw.k.zalozone.moze()
    sw.k.zalozone.start = lambda: None
    sw.k.zalozone.po_zalogowaniu()
    assert sw.k.zalozone.moze()


def test_slad_po_wyloguj_znika_gdy_konto_zalozyl_kto_inny(sw, konta):  # noqa: F811
    konta.konta.clear()
    sw.k.wyloguj_z_konta()  # zanim konto powiedziało, kto je założył
    assert sw.k.sejf.dane["zszedl"] and sw.k.stan()["zalozone"] is None
    sw.k.zalozone.gdy_pora()
    assert not sw.k.sejf.dane["zszedl"]


def test_komputer_bez_logowania_nie_daje_znaku_i_nie_robi_klucza(sw):  # noqa: F811
    sw.k.zalozone.start()
    assert sw.k.zalozone._watek is None and not sw.k.sejf.dane.get("klucz_zgody")


def test_prosbe_z_innego_urzadzenia_okno_widzi_przy_pierwszym_sprawdzeniu_konta(sw, konta):  # noqa: F811
    sw.k.zalozone.gdy_pora()
    konta.popros()
    sw.k.sprawdz_konto()
    s = sw.k.stan()
    assert s["usuniecia"] == [{"konto": "konto_1", "mail": "ja@example.com", "od": OD}]
    assert konta.znaki == 2
    sw.k.sprawdz_konto()
    assert konta.znaki == 2 and sw.k.stan()["zmiana"]["odezwal"]
    konta.prosby.clear()  # odwołana na telefonie
    sw.k.sprawdz_konto()
    assert not sw.k.stan()["usuniecia"] and sw.k.stan()["zmiana"] is None


def test_ekran_konta_od_razu_mowi_ze_prosba_czeka_na_ten_komputer(sw, konta):  # noqa: F811
    konta.popros()
    assert sw.k.lista_konta()["zmiana"]["kiedy"] is None
    assert sw.k.konto_okna("GET", "moje", None)["zmiana"]["odezwal"]


def test_zostaw_konto_kasuje_sama_prosbe(sw, konta):  # noqa: F811
    konta.popros()
    sw.k.sprawdz_konto()
    assert sw.k.zalozone.rozstrzygnij("konto_1", OD, False) is False
    assert konta.konta and not konta.prosby
    assert sw.k.stan()["konto"] == "ja@example.com" and not sw.k.stan()["usuniecia"] and not sw.k.stan()["zmiana"]


@pytest.mark.parametrize("zgub", [False, True])
@pytest.mark.parametrize("wylogowany", [False, True])
def test_usun_konto_sprzata_tez_ten_komputer(sw, konta, zgub, wylogowany):  # noqa: F811
    z_cyfr(sw)
    konta.popros()
    sw.k.sprawdz_konto()
    if wylogowany:
        sw.k.wyloguj_z_konta()
    konta.zgub = zgub
    assert sw.k.zalozone.rozstrzygnij("konto_1", OD, True) is True
    assert not konta.konta and not sw.t.wpisy() and sw.k.stan()["konto"] is None


def test_prosba_odwolana_w_tej_samej_chwili_niczego_nie_usuwa(sw, konta):  # noqa: F811
    z_cyfr(sw)
    konta.popros()
    sw.k.sprawdz_konto()
    konta.prosby.clear()
    with pytest.raises(BladKonta) as e:
        sw.k.zalozone.rozstrzygnij("konto_1", OD, True)
    assert e.value.kod == "nie_czeka" and sw.t.wpisy() and sw.k.stan()["konto"]
    assert not sw.k.sejf.dane["konto"].get("usuwane")


def test_bez_sieci_nic_sie_nie_zmienia(sw, konta):  # noqa: F811
    konta.popros()
    sw.k.sprawdz_konto()
    konta.siec = True
    with pytest.raises(BladKonta) as e:
        sw.k.zalozone.rozstrzygnij("konto_1", OD, True)
    assert e.value.kod == "siec"
    konta.siec = False
    sw.k.sprawdz_konto()
    assert konta.konta and not sw.k.sejf.dane["konto"].get("usuwane") and sw.k.stan()["usuniecia"]


def test_inne_konto_zalozone_tutaj_nie_rusza_obecnego(sw, konta):  # noqa: F811
    z_cyfr(sw)
    konta.konta["konto_2"] = "stare@example.com"
    konta.popros("konto_2")
    sw.k.zalozone.gdy_pora()
    assert sw.k.zalozone.rozstrzygnij("konto_2", OD, True) is True
    assert list(konta.konta) == ["konto_1"] and sw.t.wpisy() and sw.k.stan()["konto"] == "ja@example.com"


def na_cudze_konto(sw, konta):  # noqa: F811
    """Ten komputer założył konto_1, wylogował się, a potem ktoś zalogował go na cudze konto."""
    sw.k.zalozone.start = lambda: None  # znak życia dajemy ręcznie
    sw.k.sejf.ustaw(numer_na_koncie="urz_mac")
    sw.k.zalozone.gdy_pora()
    sw.k.wyloguj_z_konta()
    zwykle = sw.konto.zapytaj

    def zapytaj(metoda, sciezka, cialo=None, *, sesja="", jezyk="pl"):
        if sciezka == "wejscie":
            return {"sesja": "cudza", "urzadzenie": "urz_u_kogos", "mail": "ktos@example.com"}
        if sciezka == "zgoda":
            konta.wyslane.append((sesja, cialo))
            return {"numer": "ab" * 16}
        if sciezka == "usun-konto":
            konta.wyslane.append((sesja, cialo))
            for k in [k for k in konta.konta if sesja == "s"]:
                del konta.konta[k]
            return {"usuniete": True}
        return zwykle(metoda, sciezka, cialo, sesja=sesja, jezyk=jezyk)

    sw.k.start = lambda: None  # bez wątku, który w tle pyta konto o stan
    sw.konto.zapytaj = zapytaj
    sw.k.zaloguj_na_konto("KOD")


@pytest.mark.parametrize("znak_przed_wyjsciem", [False, True])
def test_po_zejsciu_z_cudzego_konta_okno_dalej_usuwa_wlasne(sw, konta, znak_przed_wyjsciem):  # noqa: F811
    z_cyfr(sw)
    na_cudze_konto(sw, konta)
    if znak_przed_wyjsciem:
        sw.k.zalozone.gdy_pora()
    assert sw.k.stan()["zalozone"] is None  # na cudzym koncie okno mówi o nim, a nie o starym
    sw.k.wyloguj_z_konta()
    sw.uruchom()
    sw.k.zalozone.gdy_pora()
    assert sw.k.stan()["zalozone"] == {"mail": "ja@example.com", "zmieni_mail": False}
    with pytest.raises(BladKonta) as e:
        sw.k.usun_konto(mail="ktos@example.com")  # człowiek widział w pytaniu inne konto
    assert e.value.kod == "inne_konto" and konta.konta
    konta.wyslane.clear()
    assert sw.k.usun_konto(mail="ja@example.com")["usuniete"] and not konta.konta
    assert [s for s, _ in konta.wyslane] == ["s", "s"]  # sesja cudzego konta nigdzie nie poszła
    assert sw.k.stan()["zalozone"] is None and sw.t.wpisy()  # telefony ostatniego konta zostają
    with pytest.raises(BladKonta):
        sw.k.usun_konto()


def test_odlaczony_od_cudzego_konta_tez_usuwa_wlasne(sw, konta):  # noqa: F811
    na_cudze_konto(sw, konta)
    sw.k.zalozone.gdy_pora()
    sw.k._oznacz_wylogowany(True)
    assert sw.k.stan()["zalozone"] == {"mail": "ja@example.com", "zmieni_mail": False}
    assert sw.k.usun_konto()["usuniete"] and not konta.konta
    assert sw.k.sejf.dane["konto"]["mail"] == "ktos@example.com" and sw.k.stan()["zalozone"] is None


def test_drugie_klikniecie_nie_usuwa_nastepnego_konta(sw, konta):  # noqa: F811
    sw.k.sejf.ustaw(
        konto=None,
        zalozyl=True,
        zalozone_tu=["urz_1", "urz_2"],
        zszedl=[
            {"sesja": "a", "id": "urz_1", "mail": "a@example.com"},
            {"sesja": "b", "id": "urz_2", "mail": "b@example.com"},
        ],
    )
    usuwane = []

    def usun(jezyk, k):
        usuwane.append(k["id"])
        return {"usuniete": True}

    sw.k._usun_na_koncie = usun
    zamek, wynik = sw.k._zmiana, []
    zamek.acquire()
    watki = [threading.Thread(target=lambda: wynik.append(sw.k.usun_konto())) for _ in range(2)]
    for w in watki:
        w.start()
    time.sleep(0.1)  # oba czekają na zamek i oba dotyczą tego samego pytania
    zamek.release()
    for w in watki:
        w.join(5)
    assert usuwane == ["urz_2"] and len(wynik) == 2 and all(w["usuniete"] for w in wynik)
    assert sw.k.stan()["zalozone"]["mail"] == "a@example.com"


def test_decyzja_o_nieznanej_prosbie_nie_wychodzi_do_konta(sw, konta):  # noqa: F811
    with pytest.raises(BladKonta):
        sw.k.zalozone.rozstrzygnij("konto_1", OD, True)
    assert not konta.wyslane


def test_wyslanie_kodu_mowi_ze_czlowiek_widzial_warunki(sw, konta):  # noqa: F811
    sw.k.wyslij_kod_konta("ja@example.com")
    sciezka, cialo = konta.wyslane[-1]
    assert sciezka == "kod" and cialo["warunki"] is True
