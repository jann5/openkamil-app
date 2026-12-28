"""Sprawdzenie końca wie z przeglądarki, która strona naprawdę czeka na zalogowanie, a która się nie otworzyła. Fakt
powstaje z wyniku narzędzia i znika, gdy strona puści dalej."""

import pytest

from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import slad_stron, wybor
from openkamil.przegladarka.przegladarki import GLOWNA
from tests.test_poczta_logowanie import GMAIL, miejsce, prywatna_z_poczta
from tests.test_poczta_logowanie import siec as siec  # noqa: PLC0414 - fixture
from tests.test_przegladarka import Atrapa, wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import otworz, zlecenie

CRM = "https://crm.example.com"


def slad(p) -> str:
    return "\n".join(slad_stron.dla_sedziego(p))


@pytest.mark.parametrize("gdzie", ["serwer", "bez aplikacji"])
@pytest.mark.parametrize("nowa", [False, True])
def test_kazda_strona_z_logowaniem_zostawia_slad(siec, monkeypatch, gdzie, nowa):
    miejsce(monkeypatch, gdzie)
    p = zlecenie()
    assert slad(p) == slad_stron.czeka_na_logowanie(p) == ""
    otworz(p, CRM, **({"nowa_karta": True} if nowa else {}))
    assert "crm.example.com" in slad(p) and "pokazuje logowanie i nadal go wymaga" in slad(p)
    assert "Nigdzie indziej nie jest zalogowana" in slad(p) and "crm.example.com" in slad_stron.czeka_na_logowanie(p)


def test_poczta_nazywa_sie_skrzynka_a_nie_adresem_formularza_i_ma_okno(siec):
    p = zlecenie()
    otworz(p, "mail.google.com", skrzynka="swoja")
    assert list(p.strony) == ["mail.google.com"]
    assert f"w oknie „{p.przegladarka['nazwa']}”" in slad(p) and "accounts.google.com" not in slad(p)


def test_po_zalogowaniu_slad_znika_przy_nastepnym_odczycie(siec):
    p = zlecenie()
    otworz(p, CRM)
    siec["zalogowane"].add(CRM)
    wywolaj(p, "przegladarka_odczyt")
    assert p.strony == {}


def test_drugi_krok_logowania_pod_innym_adresem_to_dalej_ta_sama_strona(siec, okna):  # noqa: F811
    p = zlecenie()
    otworz(p, CRM)
    okna[GLOWNA].adres = "https://sso.example.net/haslo"
    wywolaj(p, "przegladarka_odczyt")
    assert list(p.strony) == ["crm.example.com"]
    okna[GLOWNA].adres = "https://app.example.org/pulpit"
    siec["zalogowane"].add("https://app.example.org")
    wywolaj(p, "przegladarka_odczyt")
    assert p.strony == {}


def test_wejscie_na_inna_strone_nie_kasuje_potrzeby_logowania(siec):
    siec["zalogowane"].add("https://gus.example.com")
    p = zlecenie()
    otworz(p, CRM)
    otworz(p, "https://gus.example.com")
    assert "crm.example.com" in slad(p) and "jego karty już nie widać" in slad(p) and len(p.strony) == 1
    siec["zalogowane"].add(CRM)
    otworz(p, CRM)
    assert p.strony == {}


def test_slad_mowi_gdzie_to_samo_jest_juz_zalogowane(siec):
    p = zlecenie()
    otworz(p, CRM)
    b = npz.dodaj_przegladarke("Firma B")
    wybor.zauwazono_konto(b["id"], "crm.example.com", adres=CRM)
    assert "Ta sama strona jest zalogowana w przeglądarce: „Firma B”" in slad(p)
    assert "Nigdzie indziej" not in slad(p)


def test_przy_poczcie_slad_mowi_o_innej_zalogowanej_skrzynce(siec):
    prywatna_z_poczta()
    p = zlecenie()
    otworz(p, "mail.google.com")
    assert "Zalogowana jest inna poczta: http://poczta.localhost:8767" in slad(p)


def test_strona_ktora_nie_dziala_ma_kod_az_sie_otworzy(siec):
    adres = "http://panel.firma.example:8443"
    siec["padly"][adres] = "net::ERR_CONNECTION_REFUSED"
    p = zlecenie()
    assert otworz(p, adres)[1]
    assert "panel.firma.example:8443" in slad(p) and "ERR_CONNECTION_REFUSED" in slad(p)
    assert slad_stron.czeka_na_logowanie(p) == ""
    siec["padly"].clear()
    siec["zalogowane"].add(adres)
    otworz(p, adres)
    assert p.strony == {}


def test_brak_internetu_to_nie_wina_strony(siec):
    siec["padly"][GMAIL] = siec["padly"][CRM] = "net::ERR_INTERNET_DISCONNECTED"
    p = zlecenie()
    assert otworz(p, CRM)[1] and otworz(p, "mail.google.com")[1] and p.strony == {}


def test_reklama_poczty_nie_kasuje_logowania(siec, monkeypatch):
    p = zlecenie()
    otworz(p, "mail.google.com")
    monkeypatch.setattr("openkamil.poczta.w_przegladarce.do_logowania", lambda *_a: "")
    otworz(p, "mail.google.com")
    assert "mail.google.com" in slad(p)


def test_sprawdzenie_konca_rusza_gdy_przegladarka_nie_odpowiada(siec, monkeypatch):
    p = zlecenie()
    otworz(p, CRM)
    monkeypatch.setattr(wybor, "znajace", lambda *_a: 1 / 0)
    assert slad(p).endswith("nadal go wymaga.")


def test_okienko_systemowe_login_i_haslo_to_tez_logowanie(siec, monkeypatch):
    siec["zalogowane"].add("https://router.example.com")  # sama treść strony nic o logowaniu nie mówi
    okienko = {"http": {"host": "router.example.com"}}
    monkeypatch.setattr(Atrapa, "uwagi", lambda *_a: okienko, raising=False)
    p = zlecenie()
    otworz(p, "https://router.example.com")
    monkeypatch.setattr(npz, "Z_CZLOWIEKIEM", (Atrapa,))
    wywolaj(p, "przegladarka_odczyt")
    assert "router.example.com" in slad(p) and "pokazuje logowanie" in slad(p)
    okienko.clear()
    wywolaj(p, "przegladarka_odczyt")
    assert p.strony == {}


def test_po_zamknieciu_karty_logowanie_dalej_jest_potrzebne(siec, monkeypatch):
    monkeypatch.setattr(npz, "_lista_kart", lambda *_a: "")
    p = zlecenie()
    otworz(p, CRM)
    wywolaj(p, "przegladarka_zamknij_karte")
    assert "wymaga logowania (jego karty już nie widać)" in slad(p)
