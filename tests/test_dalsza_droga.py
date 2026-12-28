"""Zapamiętana strona się nie otwiera, a tę samą robotę da się zrobić gdzie indziej: wynik podaje jeden konkretny
następny krok, a sprawdzenie końca wie z przeglądarki, że Kamil go nie zrobił (próba 1502: plik .eml i „w której
skrzynce ma być szkic?” uszły za oddaną pracę)."""

import pytest

from openkamil import inna_droga, narzedzia
from openkamil import uczenie_koniec as k
from openkamil.poczta import narzedzia_poczty
from openkamil.przegladarka import dalsza_droga, slad_stron, wybor
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.przegladarki import GLOWNA
from tests.test_poczta_logowanie import GMAIL, prywatna_z_poczta
from tests.test_poczta_logowanie import siec as siec  # noqa: PLC0414 - fixture
from tests.test_przegladarka import wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import OBCY, otworz, zlecenie
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture

MARTWA = "http://poczta.localhost:8767"
PANEL = "https://panel.firma.example"


def slad(p) -> str:
    return " ".join(slad_stron.dla_sedziego(p))


def krok(tekst: str) -> str:
    """Pierwsze polecenie z wyniku: od niego Kamil zaczyna."""
    return tekst.split("Otwórz teraz: ", 1)[1].split(". ", 1)[0]


@pytest.fixture
def martwa(siec):
    """Jak w próbie 1502: jedyna zapamiętana skrzynka jest w „Prywatna” i jej strona nie działa."""
    prywatna_z_poczta()
    siec["padly"][MARTWA] = "net::ERR_CONNECTION_REFUSED"
    p = zlecenie()
    return p, *otworz(p, MARTWA, przegladarka="Prywatna")


# --- poczta (próby 1500–1502) ------------------------------------------------------------------------------------------
def test_1502_po_martwej_skrzynce_jest_jeden_krok_a_nie_wybor_poczty(martwa, siec):
    p, tekst, blad = martwa
    assert (
        blad
        and krok(tekst)
        == "przegladarka_otworz z adres=https://mail.google.com/mail/, przegladarka=Prywatna, skrzynka=swoja"
    )
    assert tekst.index("Otwórz teraz") < tekst.index("outlook.office.com") and "bez pytania, która to skrzynka" in tekst
    # Ten krok naprawdę działa i kończy się prośbą o zalogowanie w otwartym oknie.
    tekst, blad = otworz(p, "https://mail.google.com/mail/", przegladarka="Prywatna", skrzynka="swoja")
    assert not blad and "Na stronie jest logowanie" in tekst and p.przegladarka["nazwa"] == "Prywatna"


def test_1502_sedzia_wie_ze_innej_poczty_nie_probowano(martwa):
    p, *_ = martwa
    assert "Innej poczty w przeglądarce w tym zleceniu nie próbowano" in slad(p)
    assert "otworzyć https://mail.google.com/mail/ w „Prywatna” (tego jeszcze nie próbowano)" in slad(p)
    n = k.notatka(
        k.Werdykt("kontynuuj", "nie otworzył innej poczty"), "Plik .eml.", najpierw=dalsza_droga.do_notatki(p)
    )
    assert "Zacznij od tego: poczta.localhost:8767 się nie otwiera i nie otwieraj jej ponownie. Otwórz teraz" in n
    otworz(p, "mail.google.com", przegladarka="Prywatna")
    assert "Innej poczty" not in slad(p) and "nie zrobił" not in slad(p) and "otwierano też: mail.google.com" in slad(p)
    assert dalsza_droga.do_notatki(p) == ""  # czeka już tylko na zalogowanie
    assert "mail.google.com" in slad_stron.czeka_na_logowanie(p)


def test_narzedzia_poczty_po_martwej_skrzynce_daja_ten_sam_krok(martwa):
    p, tekst, _ = martwa
    for nazwa in ("poczta_szukaj", "poczta_przeglad"):
        assert krok(wywolaj(p, nazwa)[0]) == krok(tekst)
    assert krok(narzedzia._niedostepne_po_nazwie("poczta_wyslij", p) or "") == krok(tekst)


def test_czekajace_logowanie_nie_kaze_otwierac_kolejnej_poczty(martwa):
    p, *_ = martwa
    otworz(p, "mail.google.com", przegladarka="Prywatna")
    tekst, blad = otworz(p, MARTWA, przegladarka="Prywatna")
    assert blad and "mail.google.com w oknie „Prywatna” jest już otwarta i pokazuje logowanie" in tekst
    assert "Otwórz teraz" not in tekst


def test_zalogowana_poczta_jest_pierwsza_z_adresem_i_oknem(siec):
    prywatna_z_poczta()
    wybor.zapisz_konto(GLOWNA, "poczta.wp.pl", "ania@wp.example")
    siec["padly"][MARTWA] = "net::ERR_CONNECTION_REFUSED"
    siec["zalogowane"].add("https://poczta.wp.pl")
    p = zlecenie()
    tekst, _ = otworz(p, MARTWA)
    assert krok(tekst) == "przegladarka_otworz z adres=https://poczta.wp.pl, przegladarka=Główna"
    assert "mail.google.com" not in tekst and "(jest tam już zalogowane)" in slad(p)
    otworz(p, "https://poczta.wp.pl", przegladarka="Główna")
    assert "nie zrobił" not in slad(p) and dalsza_droga.do_notatki(p) == ""


@pytest.mark.parametrize(
    ("slowa", "wskazana"),
    [
        ("zapisz szkic w poczcie poczta.localhost:8767, nigdzie indziej", True),
        ("zapisz szkic do ania@poczta.localhost.example", False),  # adresat to nie skrzynka, w której pracujemy
        ("sprawdź moją pocztę", False),
    ],
)
def test_skrzynki_wskazanej_przez_czlowieka_nie_zastepuje_inna(siec, slowa, wskazana):
    prywatna_z_poczta()
    siec["padly"][MARTWA] = "net::ERR_CONNECTION_REFUSED"
    p = zlecenie(
        slowa=(slowa, "wczoraj poczta.localhost działała"), wczesniejsze=("wczoraj poczta.localhost działała",)
    )
    tekst, _ = otworz(p, MARTWA)
    assert ("Otwórz teraz" not in tekst and "inna jej nie zastąpi" in tekst) is wskazana
    assert ("człowiek wskazał sam" in slad(p) and "mail.google.com" not in slad(p)) is wskazana
    assert (dalsza_droga.do_notatki(p) == "") is wskazana


def test_wskazany_gmail_poznajemy_po_nazwie_uslugi():
    assert dalsza_droga.wskazana(zlecenie(slowa=("Zapisz to w moim Gmailu",)), "mail.google.com")
    assert not dalsza_droga.wskazana(zlecenie(slowa=("Napisz do ola@gmail.com",)), "mail.google.com")


def test_gdy_wszystko_padlo_nie_ma_zmyslonej_drogi(siec):
    prywatna_z_poczta()
    siec["padly"] |= {x: "net::ERR_X" for x in (MARTWA, GMAIL, "https://outlook.office.com")}
    p = zlecenie()
    otworz(p, MARTWA)
    assert "outlook.office.com" in krok(otworz(p, "mail.google.com")[0])
    tekst, blad = otworz(p, "outlook.office.com")
    assert blad and "Otwórz teraz" not in tekst and "napisz człowiekowi, które się nie otwierają" in tekst


def test_sedzia_wie_ze_skrzynka_nie_jest_podlaczona(martwa, monkeypatch):
    p, *_ = martwa
    nazwy = narzedzia.bezposrednie()
    odsylaja = inna_droga.tylko_odsylaja(p, nazwy)
    assert "poczta_szukaj" in odsylaja and "poczta_przeglad" in odsylaja and "przegladarka_otworz" not in odsylaja
    t = k.wiadomosc("Zapisz szkic", "Plik .eml", narzedzia=nazwy, odsylaja=odsylaja, strony=slad_stron.dla_sedziego(p))
    mial = next(w for w in t.splitlines() if w.startswith("Narzędzia, które Kamil miał"))
    assert "poczta_szukaj" not in mial and "przegladarka_otworz" in mial
    assert "tylko odsyłają do przeglądarki: poczta_szukaj" in t and "Skrzynka nie jest podłączona i nie musi być" in t
    monkeypatch.setattr(narzedzia_poczty.konta, "lista", lambda: [object()])
    assert inna_droga.tylko_odsylaja(p, nazwy) == []


# --- każda inna zapamiętana strona -------------------------------------------------------------------------------------
def test_zapamietana_strona_prowadzi_na_zalogowana_strone_tej_samej_firmy(siec):
    wybor.zapisz_konto(GLOWNA, "panel.firma.example", "ania")
    wybor.zapisz_konto(GLOWNA, "app.firma.example", "ania")
    siec["padly"][PANEL] = "net::ERR_CONNECTION_REFUSED"
    siec["zalogowane"].add("https://app.firma.example")
    p = zlecenie()
    tekst, blad = otworz(p, PANEL)
    assert blad and krok(tekst) == "przegladarka_otworz z adres=https://app.firma.example"
    assert "Innej strony w przeglądarce w tym zleceniu nie próbowano" in slad(p) and "app.firma.example" in slad(p)
    assert "ostatnio się nie otwierała" in wybor.do_kontekstu(wlasciciel=True)
    otworz(p, "https://app.firma.example")
    assert "nie próbowano" not in slad(p) and "nie zrobił" not in slad(p)


def test_zapamietana_strona_bez_zastepstwa_prowadzi_na_strone_firmy_potem_do_szukania(siec):
    wybor.zapisz_konto(GLOWNA, "panel.firma.example", "ania")
    wybor.zapisz_konto(GLOWNA, "crm.inna.example", "ania")
    siec["padly"] |= {PANEL: "net::ERR_X", "https://firma.example": "net::ERR_X"}
    p = zlecenie()
    tekst, _ = otworz(p, PANEL)
    assert krok(tekst) == "przegladarka_otworz z adres=https://firma.example" and "https://crm.inna.example" in tekst
    otworz(p, "https://firma.example")
    tekst, _ = otworz(p, PANEL)
    assert "Poszukaj teraz w internecie obecnego adresu" in tekst and "Otwórz teraz" not in tekst


def test_strona_ktora_wrocila_traci_uwage(siec):
    wybor.zapisz_konto(GLOWNA, "panel.firma.example", "ania")
    siec["padly"][PANEL] = "net::ERR_X"
    otworz(zlecenie(), PANEL)
    siec["padly"].clear()
    siec["zalogowane"].add(PANEL)
    assert not otworz(zlecenie(), PANEL)[1]
    assert "nie otwierała" not in wybor.do_kontekstu(wlasciciel=True)


def test_inny_port_zapamietanej_strony_to_nie_awaria(siec):
    wybor.zapisz_konto(GLOWNA, "panel.firma.example", "ania", PANEL + ":8443/")
    siec["padly"][PANEL + "/"] = "net::ERR_CONNECTION_REFUSED"
    tekst, blad = otworz(zlecenie(), PANEL + "/")
    assert blad and f"zalogowana pod {PANEL}:8443: otwórz ten adres" in tekst
    assert "nie otwierała" not in wybor.do_kontekstu(wlasciciel=True)


def test_inna_osoba_nie_widzi_w_podpowiedzi_loginow_ani_prywatnych_stron(siec):
    w = npz.dodaj_przegladarke("Prywatna", prywatna=True)
    wybor.zapisz_konto(w["id"], "app.firma.example", "szef@firma.example")
    wybor.zapisz_konto(GLOWNA, "panel.firma.example", "ania@firma.example")
    siec["padly"][PANEL] = "net::ERR_X"
    p = zlecenie(OBCY, kto="U0OBCY")
    tekst, blad = otworz(p, PANEL)
    assert blad and "app.firma.example" not in tekst + slad(p) and "@" not in tekst + slad(p)
