"""Poczta na stronie bez ślepych zaułków: podpowiedź wymienia tylko drogi działające w tym miejscu, niezalogowany Gmail
prowadzi do logowania, a nie na reklamę, i jedna niedziałająca skrzynka nie kończy zadania. Zapamiętany adres ma port."""

import pytest

from openkamil.poczta import narzedzia_poczty, w_przegladarce
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import StronaNieDziala
from openkamil.przegladarka.przegladarki import GLOWNA
from openkamil.rutyny import poczta_na_stronie
from tests.test_pamiec_logowan import LOGOWANIE, TYTUL, ZALOGOWANY
from tests.test_przegladarka import Atrapa, wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import OBCY, otworz, zlecenie
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture

GMAIL = "https://mail.google.com"
SERVICE = "https://accounts.google.com/ServiceLogin?service=mail&continue="
REKLAMA = "https://workspace.google.com/intl/pl/gmail/"
FIRMOWA = "https://poczta.firma.example:2096"


@pytest.fixture
def siec(okna, monkeypatch, tmp_path):  # noqa: F811, ARG001
    """Internet na niby: `zalogowane` (początki adresów), `padly` {początek: kod błędu} i dziennik `wejscia`."""
    s = {"zalogowane": set(), "padly": {}, "wejscia": [], "zawiesza": set()}
    js = Atrapa.js

    def nawiguj(self, karta, adres):  # noqa: ARG001
        s["wejscia"].append(adres)
        if any(adres.startswith(x) for x in s["zawiesza"]):
            raise BladCDP("karta nie odpowiada")
        if kod := next((k for x, k in s["padly"].items() if adres.startswith(x)), None):
            raise StronaNieDziala(adres, kod, f"nie udało się otworzyć {adres} ({kod})")
        wszedl = any(adres.startswith(x) for x in s["zalogowane"])
        if adres.startswith(GMAIL):
            adres = GMAIL + "/mail/u/0/#inbox" if wszedl else REKLAMA
        elif adres.startswith("https://outlook.office.com") and not wszedl:
            adres = "https://www.microsoft.com/pl-pl/microsoft-365/outlook/email-and-calendar-software"
        self.adres = adres

    def odczyt(self, karta, op, **a):
        w = js(self, karta, op, **a)
        if op == "odczyt":
            wszedl = any(self.adres.startswith(x) for x in s["zalogowane"])
            reklama = self.adres.startswith((REKLAMA, "https://www.microsoft.com"))
            w |= {"adres": self.adres, "konto": ZALOGOWANY if wszedl else {} if reklama else LOGOWANIE}
            w |= {"tytul": TYTUL if wszedl and self.adres.startswith(GMAIL) else "Poczta"}
        return w

    monkeypatch.setattr(Atrapa, "nawiguj", nawiguj)
    monkeypatch.setattr(Atrapa, "js", odczyt)
    monkeypatch.setattr(Atrapa, "nowa_karta", lambda *_a: "K1", raising=False)
    monkeypatch.setattr(Atrapa, "zamknij_karte", lambda *_a: None, raising=False)
    monkeypatch.setattr(w_przegladarce, "_plik", lambda: tmp_path / "przegladarka.json")
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    miejsce(monkeypatch, "bez aplikacji")
    return s


def miejsce(monkeypatch, gdzie: str) -> None:
    monkeypatch.setattr(npz, "w_aplikacji", lambda: gdzie == "aplikacja")
    monkeypatch.setattr(npz, "na_serwerze", lambda: gdzie == "serwer")


# --- podpowiedź: tylko to, co tu działa ------------------------------------------------------------------------------
MIEJSCA = {
    "aplikacja": ({"przegladarka_zaloguj", "przegladarka_pokaz_czlowiekowi"}, "Hasłach Kamila"),
    "serwer": ({"przegladarka_pokaz_czlowiekowi"}, "Przejmij przeglądarkę"),
    "bez aplikacji": (set(), "na ekranie tego komputera"),
}


@pytest.mark.parametrize("zalogowana", [False, True])
@pytest.mark.parametrize("gdzie", MIEJSCA)
def test_podpowiedz_wymienia_tylko_drogi_dzialajace_w_tym_miejscu(siec, monkeypatch, gdzie, zalogowana):
    if zalogowana:
        wybor.zapisz_konto(GLOWNA, "mail.google.com", "biuro@test.local")
    miejsce(monkeypatch, gdzie)
    dziala, zdanie = MIEJSCA[gdzie]
    for tekst in (narzedzia_poczty.szukaj(None, {}), narzedzia_poczty.bez_skrzynki(zlecenie())):
        assert {n for n in ("przegladarka_zaloguj", "przegladarka_pokaz_czlowiekowi") if n in tekst} == dziala
        assert zdanie in tekst and "ekran_" not in tekst and "programu Mail" not in tekst


@pytest.mark.parametrize("gdzie", ["serwer", "bez aplikacji"])
def test_strona_logowania_mowi_jak_zalogowac_sie_tutaj(siec, monkeypatch, gdzie):
    miejsce(monkeypatch, gdzie)
    tekst, blad = otworz(zlecenie(), "crm.example.com")
    assert not blad and "Na stronie jest logowanie" in tekst and MIEJSCA[gdzie][1] in tekst
    assert ("przegladarka_pokaz_czlowiekowi" in tekst) is (gdzie == "serwer")


# --- niezalogowany Gmail ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("adres", "dalej"),
    [
        ("mail.google.com", GMAIL + "/mail/"),
        (GMAIL + "/mail/?view=cm&fs=1&to=a%40b.pl", GMAIL + "/mail/%3Fview%3Dcm%26fs%3D1%26to%3Da%2540b.pl"),
    ],
)
@pytest.mark.parametrize("nowa", [False, True])
def test_niezalogowany_gmail_prowadzi_do_logowania_a_nie_na_reklame(siec, adres, dalej, nowa):
    tekst, blad = otworz(zlecenie(), adres, **({"nowa_karta": True} if nowa else {}))
    assert not blad and siec["wejscia"][-1] == SERVICE + dalej
    assert "workspace.google.com" not in tekst and "Na stronie jest logowanie" in tekst


def test_zalogowanego_gmaila_nic_nie_wysyla_do_logowania(siec):
    siec["zalogowane"].add(GMAIL)
    tekst, blad = otworz(zlecenie(), "mail.google.com")
    assert not blad and siec["wejscia"] == [GMAIL]
    assert "ServiceLogin" not in tekst and "nikt nie jest" not in tekst and "Na stronie jest logowanie" not in tekst


def test_po_wygasnieciu_gmail_nie_jest_juz_pamietany_jako_zalogowany(siec):
    siec["zalogowane"].add(GMAIL)
    otworz(zlecenie(), "mail.google.com")
    assert [z["adres"] for z in w_przegladarce.zalogowane()] == ["biuro@test.local"]
    siec["zalogowane"].clear()
    otworz(zlecenie(), "mail.google.com")
    assert w_przegladarce.zalogowane() == []


def test_reklama_outlooka_mowi_zeby_kliknac_zaloguj_sie(siec):
    tekst, blad = otworz(zlecenie(), "outlook.office.com")
    assert not blad and "a nie skrzynka" in tekst and "kliknij na niej „Zaloguj się”" in tekst


@pytest.mark.parametrize(
    "adres", ["https://workspace.google.com/pricing", "https://www.microsoft.com/pl-pl/windows", REKLAMA + "x"]
)
def test_do_logowania_prowadzi_tylko_z_poczty(adres):
    assert w_przegladarce.do_logowania("https://sklep.example.com", adres) == ""
    assert w_przegladarce.do_logowania(GMAIL, "https://accounts.google.com/v3/signin") == ""
    assert w_przegladarce.do_logowania(GMAIL, GMAIL + "/mail/u/0/") == ""


# --- skrzynka, której strona nie działa -------------------------------------------------------------------------------
def test_niedzialajaca_skrzynka_kieruje_do_innej_zalogowanej(siec):
    wybor.zapisz_konto(GLOWNA, "poczta.wp.pl", "ania@wp.example")
    wybor.zapisz_konto(GLOWNA, "poczta.firma.example", "ania@firma.example")
    siec["padly"]["https://poczta.firma.example"] = "net::ERR_CONNECTION_REFUSED"
    tekst, blad = otworz(zlecenie(), "poczta.firma.example")
    assert blad and "nie działa" in tekst and "To nie koniec zadania" in tekst
    assert "ania@wp.example na https://poczta.wp.pl" in tekst and "mail.google.com" not in tekst
    assert "ostatnio się nie otwierała" in wybor.do_kontekstu(wlasciciel=True)
    podpowiedz = narzedzia_poczty.bez_skrzynki(zlecenie())
    assert podpowiedz.index("ania@wp.example") < podpowiedz.index("Ostatnio nie otwierała się: ania@firma.example")
    # Strona wróciła: uwaga znika sama.
    siec["padly"].clear()
    siec["zalogowane"].add("https://poczta.firma.example")
    assert not otworz(zlecenie(), "poczta.firma.example")[1]
    assert "nie otwierała" not in wybor.do_kontekstu(wlasciciel=True)


def test_bez_innej_poczty_kieruje_do_logowania(siec):
    wybor.zapisz_konto(GLOWNA, "poczta.firma.example")
    siec["padly"]["https://poczta.firma.example"] = "net::ERR_NAME_NOT_RESOLVED"
    tekst, blad = otworz(zlecenie(), "poczta.firma.example")
    assert blad and GMAIL in tekst and "outlook.office.com" in tekst and "Gdy pokaże logowanie" in tekst
    assert "już otwarta" not in tekst  # dopiero ma ją otworzyć: „jest już otwarta” kończyło drogę


def test_zawieszona_strona_poczty_tez_podaje_nastepna_droge(siec):
    siec["zawiesza"].add("https://poczta.firma.example")
    tekst, blad = otworz(zlecenie(), "poczta.firma.example")
    assert blad and "To nie koniec zadania" in tekst


def test_bez_internetu_i_poza_poczta_blad_jest_jak_dotad(siec):
    siec["padly"] |= {"https://poczta.firma.example": "net::ERR_INTERNET_DISCONNECTED", "https://sklep": "net::ERR_X"}
    for adres in ("poczta.firma.example", "sklep.example.com"):
        tekst, blad = otworz(zlecenie(), adres)
        assert blad and "nie udało się otworzyć" in tekst and "To nie koniec zadania" not in tekst


def test_inna_osoba_nie_dowiaduje_sie_o_skrzynkach_wlasciciela(siec):
    wybor.zapisz_konto(GLOWNA, "poczta.wp.pl", "ania@wp.example")
    siec["padly"]["https://poczta.firma.example"] = "net::ERR_CONNECTION_REFUSED"
    p = zlecenie(OBCY, kto="U0OBCY")
    for tekst in (otworz(p, "poczta.firma.example")[0], wywolaj(p, "przegladarki_lista")[0]):
        assert "wp.pl" not in tekst and "ania@" not in tekst


# --- port ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("adres", "pamieta"),
    [
        (FIRMOWA, FIRMOWA),
        ("http://poczta.localhost:8767", "http://poczta.localhost:8767"),
        ("https://poczta.wp.pl", "poczta.wp.pl"),
        ("https://poczta.wp.pl:443", "poczta.wp.pl"),
        ("https://crm.example.com:8443", "https://crm.example.com:8443"),
    ],
)
def test_zapamietany_adres_ma_port_tylko_gdy_jest_potrzebny(siec, adres, pamieta):
    siec["zalogowane"].add(adres)
    assert not otworz(zlecenie(), adres + "/skrzynka?x=1")[1]
    assert wybor.do_kontekstu(wlasciciel=True) == pamieta
    assert pamieta in wywolaj(zlecenie(), "przegladarki_lista")[0]


def test_wpis_bez_portu_dziala_dalej_i_sam_go_dostaje(siec):
    wybor.zapisz_konto(GLOWNA, "poczta.firma.example", "ania@firma.example")  # tak zapisywała wcześniejsza wersja
    assert wybor.konta(GLOWNA) == [{"strona": "poczta.firma.example", "login": "ania@firma.example"}]
    assert wybor.inne_poczty(zlecenie(), "") == ["ania@firma.example na https://poczta.firma.example"]
    siec["zalogowane"].add(FIRMOWA)
    otworz(zlecenie(), FIRMOWA)
    assert wybor.inne_poczty(zlecenie(), "") == [f"ania@firma.example na {FIRMOWA}"]
    assert len(wybor.konta(GLOWNA)) == 1
    wybor.zapisz_konto(GLOWNA, "poczta.firma.example", "ania@firma.example")  # bez adresu: port zostaje
    assert wybor.zapamietany_adres(GLOWNA, "poczta.firma.example") == FIRMOWA


def test_adres_bez_portu_kieruje_pod_zapamietany_port(siec):
    siec["zalogowane"].add(FIRMOWA)
    otworz(zlecenie(), FIRMOWA)
    siec["padly"]["https://poczta.firma.example/"] = "net::ERR_CONNECTION_REFUSED"
    tekst, blad = otworz(zlecenie(), "https://poczta.firma.example/")
    assert blad and f"zalogowana pod {FIRMOWA}: otwórz ten adres" in tekst
    assert "nie otwierała" not in wybor.do_kontekstu(wlasciciel=True)


def test_stale_zadanie_czyta_poczte_pod_zapamietanym_portem(siec):
    wybor.zauwazono_konto(GLOWNA, "poczta.firma.example", adres=FIRMOWA + "/inbox")
    assert poczta_na_stronie._adres(GLOWNA, "poczta.firma.example") == FIRMOWA + "/"  # noqa: SLF001
    assert poczta_na_stronie._adres(GLOWNA, "poczta.wp.pl") == "https://poczta.wp.pl/"  # noqa: SLF001


def test_adres_osobnej_strony_logowania_ani_haslo_z_adresu_nie_trafia_do_pamieci(siec):
    wybor.zapisz_konto(GLOWNA, "poczta.firma.example", "ania", "https://sso.firma.example:8443/login")
    assert wybor.zapamietany_adres(GLOWNA, "poczta.firma.example") == ""
    wybor.zapisz_konto(GLOWNA, "poczta.firma.example", "ania", "https://ania:tajne@poczta.firma.example:2096/")
    assert wybor.zapamietany_adres(GLOWNA, "poczta.firma.example") == FIRMOWA


# --- gdzie poczta jest już zalogowana ---------------------------------------------------------------------------------
def prywatna_z_poczta() -> None:
    w = npz.dodaj_przegladarke("Prywatna", prywatna=True)
    wybor.zauwazono_konto(w["id"], "poczta.localhost", adres="http://poczta.localhost:8767/")


def test_lista_i_podpowiedz_mowia_gdzie_poczta_jest_zalogowana(siec):
    prywatna_z_poczta()
    lista, blad = wywolaj(zlecenie(), "przegladarki_lista")
    podpowiedz = narzedzia_poczty.bez_skrzynki(zlecenie())
    assert not blad
    for tekst in (lista, podpowiedz):
        assert "http://poczta.localhost:8767 w „Prywatna”" in tekst
        assert "zacznij od niej" in tekst and "nazwała konkretną pocztę" in tekst
        assert "mail.google.com" not in tekst and "outlook.office.com" not in tekst
    assert "Nie wiesz jeszcze" not in podpowiedz


def test_przyklad_nowego_maila_jest_z_zalogowanej_uslugi(siec):
    wybor.zapisz_konto(GLOWNA, "outlook.office.com", "ania@firma.example")
    podpowiedz = narzedzia_poczty.bez_skrzynki(zlecenie())
    assert "deeplink/compose" in podpowiedz and "mail.google.com" not in podpowiedz


def test_niezalogowany_gmail_wskazuje_zalogowana_poczte_ale_nazwany_wygrywa(siec):
    prywatna_z_poczta()
    tekst, blad = otworz(zlecenie(), "mail.google.com", przegladarka="Główna")
    assert not blad and siec["wejscia"][-1].startswith(SERVICE)  # nazwany Gmail: logowanie jest gotowe
    assert "http://poczta.localhost:8767 w „Prywatna”" in tekst and "Gdy ją nazwała, zostań przy niej" in tekst


def test_bez_zalogowanej_poczty_lista_o_niej_nie_mowi(siec):
    wybor.zapisz_konto(GLOWNA, "crm.example.com", "ania")
    assert "Poczta już zalogowana" not in wywolaj(zlecenie(), "przegladarki_lista")[0]
