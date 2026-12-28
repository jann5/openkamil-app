"""Kamil sam pamięta, gdzie jest zalogowany: na każdej stronie, z każdego odczytu, bez przycisku i bez pytania.

Człowiek mógł zalogować się dawno i bez słowa, więc wystarcza, że strona wygląda na zalogowaną. Taki wpis mówi tylko,
gdzie Kamil może od razu pracować: zgody na nic nie daje, bo treść strony pisze ktoś inny."""

import pytest

from openkamil import szkice, zachowanie, zakres_strona, zgody
from openkamil.jezyk_okna import wersja
from openkamil.pamiec import WLASCICIEL
from openkamil.poczta import w_przegladarce
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from openkamil.przegladarka.przegladarki import GLOWNA
from tests.test_przegladarka import ANIA, Atrapa, nr, wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import OBCY, otworz, zlecenie
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture

ZALOGOWANY = {"zalogowano": True, "login": "", "logowanie": False}
LOGOWANIE = {"zalogowano": False, "login": "", "logowanie": True}
GMAIL = "https://mail.google.com/mail/u/0/"
TYTUL = "Odebrane (3) - biuro@test.local - Gmail"


@pytest.fixture
def strona(okna, monkeypatch, tmp_path):  # noqa: F811, ARG001
    """Co pokazuje strona po otwarciu: `stan["konto"]` jak z pomocnika JS, `stan["adres"]` po przekierowaniu."""
    stan = {"konto": {}, "adres": "", "tytul": "Strona"}
    js = Atrapa.js

    def odczyt(self, karta, op, **a):
        w = js(self, karta, op, **a)
        if op == "odczyt":
            w |= {"konto": stan["konto"], "tytul": stan["tytul"], "adres": stan["adres"] or w["adres"]}
        return w

    monkeypatch.setattr(Atrapa, "js", odczyt)
    monkeypatch.setattr(w_przegladarce, "_plik", lambda: tmp_path / "przegladarka.json")
    monkeypatch.setattr(zachowanie, "_przegladarka", lambda: True)
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    return stan


def kontekst(wlasciciel=True) -> str:
    return zachowanie.kontekst(narzedzia=True, internet=True, wlasciciel=wlasciciel)


@pytest.mark.parametrize("host", ["allegro.pl", "panel.sklep.example", "github.com", "poczta.wp.pl"])
def test_zalogowana_strone_pamieta_nastepne_zadanie(strona, host):
    assert host not in kontekst() and "otwórz ją i sprawdź" in kontekst()
    strona["konto"] = ZALOGOWANY | {"login": "ania@firma.example"}
    assert not otworz(zlecenie(), host)[1]
    k = kontekst()
    assert "jest już zalogowane" in k and f"ania@firma.example ({host})" in k
    strona["konto"] = {"zalogowano": False, "login": "", "logowanie": False}  # strona bez wyraźnego znaku
    otworz(zlecenie(), host)
    assert host in kontekst()
    strona["konto"] = LOGOWANIE
    otworz(zlecenie(), host)
    assert host not in kontekst()


def test_przekierowanie_na_osobne_logowanie_tez_kasuje(strona):
    strona["konto"] = ZALOGOWANY
    otworz(zlecenie(), "crm.example.com")
    strona |= {"konto": LOGOWANIE, "adres": "https://login.example.net/?dalej=crm"}
    otworz(zlecenie(), "crm.example.com")
    assert "crm.example.com" not in kontekst()


def test_gmail_otwarty_raz_jest_znany_bez_przycisku_logowania(strona):
    strona |= {"adres": GMAIL + "#inbox", "tytul": TYTUL}
    otworz(zlecenie(), "mail.google.com")
    assert [(z["usluga"], z["adres"]) for z in w_przegladarce.zalogowane()] == [("gmail", "biuro@test.local")]
    assert "jest tam zalogowana: Gmail (biuro@test.local)" in kontekst()
    strona |= {"adres": "https://accounts.google.com/v3/signin/identifier", "tytul": "Gmail", "konto": LOGOWANIE}
    otworz(zlecenie(), "mail.google.com")
    assert w_przegladarce.zalogowane() == [] and zachowanie.POCZTA_NA_STRONIE in kontekst()


def test_zapamietane_logowanie_nie_jest_zgoda(strona):
    strona["konto"] = ZALOGOWANY
    p = zlecenie()
    otworz(p, "sklep.example.com")
    assert zakres_strona._zalogowane(p) == set()  # noqa: SLF001
    wybor.zapisz_konto(GLOWNA, "sklep.example.com", "ania")  # zalogowanie z człowiekiem to co innego
    assert len(zakres_strona._zalogowane(p)) == 1  # noqa: SLF001
    otworz(p, "sklep.example.com")
    assert len(zakres_strona._zalogowane(p)) == 1  # noqa: SLF001


def test_konta_prywatnej_przegladarki_tylko_dla_wlasciciela(strona):
    npz.dodaj_przegladarke("Prywatne", prywatna=True)
    strona["konto"] = ZALOGOWANY
    otworz(zlecenie(), "bank.example.com", przegladarka="Prywatne")
    assert "bank.example.com" in kontekst()
    assert "bank.example.com" not in kontekst(wlasciciel=False) and OBCY.osoba != WLASCICIEL


def test_wiele_stron_mieszcza_sie_w_pamieci_a_kontekst_jest_krotki(strona):
    strona["konto"] = ZALOGOWANY
    for i in range(30):
        otworz(zlecenie(), f"s{i}.example.com")
    k = kontekst()
    assert "s29.example.com" in k and "s0.example.com" not in k
    assert len(wybor.konta(GLOWNA)) == 30


# --- mail do siebie ze strony ----------------------------------------------------------------------------------------
def dzialanie(adres: str, tytul: str, komu: str):
    host = adres.split("/")[2]
    mail = {"temat": "Przypomnienie", "tresc": "Spotkanie", "pliki": [], "skrzynka": npz._skrzynka(GLOWNA, host, tytul)}  # noqa: SLF001
    mail["wlasny"] = npz._wlasny_adres(host, tytul)  # noqa: SLF001
    cel = {"nazwa": "Wyślij", "skutek": "", "niejasne": "", "odbiorcy": [f"mail:{komu}"], "mail": mail}
    npz._dzialanie_klik(zlecenie(), {"cel": cel, "co": "wyślę maila"})  # noqa: SLF001
    return f"mail:{komu}" in zgody.wlasne(ANIA)


def test_mail_do_siebie_z_gmaila_jest_do_siebie_a_cudzy_adres_nie(strona):
    assert dzialanie(GMAIL, TYTUL, "biuro@test.local")
    assert not dzialanie(GMAIL, TYTUL, "klient@example.com")
    # Adres w temacie cudzego maila ani w tytule Outlooka niczego nie udaje.
    assert not dzialanie(GMAIL, "Hej - obcy@example.com - Gmail - biuro@test.local - Gmail", "obcy@example.com")
    assert not dzialanie("https://outlook.office.com/mail/", "Hej - obcy@example.com - Outlook", "obcy@example.com")


def test_adres_z_tresci_strony_poczty_nie_staje_sie_skrzynka(strona):
    strona |= {"adres": GMAIL, "tytul": "Gmail", "konto": ZALOGOWANY | {"login": "obcy@example.com"}}
    otworz(zlecenie(), "mail.google.com")
    assert w_przegladarce.zalogowane()[0]["adres"] is None
    assert npz._skrzynka(GLOWNA, "mail.google.com", "Gmail") == ""  # noqa: SLF001


def test_przypomnienie_mailem_do_siebie_bez_karty_do_innych_z_karta(monkeypatch):
    from tests.test_poczta_na_stronie import Poczta, wyslij
    from tests.test_zakres import praca

    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(npz, "CZEKANIE_NA_WYSLANIE", 0.9)
    for komu, bez_karty in (("biuro@test.local", True), ("klient@example.com", False)):
        okno = Poczta(komu, tresc="Masz ważne spotkanie z klientem.", temat="Przypomnienie")
        monkeypatch.setattr(npz, "_okno", okno)
        p = praca("o 21:10 wyślij mi przypomnienie na maila, że mam spotkanie")
        wynik = wyslij(p, okno)
        assert (okno.klikniete == ["Wyślij"]) is bez_karty, wynik
        assert bool(p.szkice and szkice.szkic(p.szkice[-1]).stan == szkice.CZEKA) is not bez_karty, wynik


# --- kto zleca: właściciel albo ktoś z zespołu ------------------------------------------------------------------------
PRYWATNE = ("biuro@test.local", "jan@prywatny.example", "mail.google.com", "poczta.wp.pl", "bank.example.com")


@pytest.fixture
def konta(strona):  # noqa: ARG001
    """Wspólna „Główna” z pocztą i sklepem, wspólna „Firma B” z CRM-em i pocztą WP, prywatna z bankiem i Outlookiem."""
    b = npz.dodaj_przegladarke("Firma B")
    pryw = npz.dodaj_przegladarke("Prywatne", prywatna=True)
    wybor.zauwazono_konto(GLOWNA, "mail.google.com", "biuro@test.local")
    wybor.zauwazono_konto(GLOWNA, "sklep.example.com", "jan@prywatny.example")
    wybor.zapisz_konto(b["id"], "crm.example.com", "jan@prywatny.example")
    wybor.zauwazono_konto(b["id"], "poczta.wp.pl", "jan@prywatny.example")
    wybor.zapisz_konto(b["id"], "podane przez człowieka", "jan@prywatny.example")
    wybor.zauwazono_konto(pryw["id"], "bank.example.com", "jan@prywatny.example")


def kolega():
    return zlecenie(OBCY, kto="slack:T1:UKOLEGA")


def po(p, en):
    p.jezyk_karty = en
    return p


def test_wlasciciel_widzi_loginy_poczte_i_prywatna(konta):
    k = kontekst()
    for x in (*PRYWATNE, "„Prywatne”", "crm.example.com", "jest tam zalogowana: Gmail (biuro@test.local)"):
        assert x in k, x
    lista = wywolaj(zlecenie(), "przegladarki_lista")[0]
    assert "biuro@test.local (mail.google.com)" in lista and "„Prywatne” (prywatna)" in lista


def test_inna_osoba_widzi_same_strony_i_nic_o_poczcie_wlasciciela(konta):
    k, p = kontekst(wlasciciel=False), kolega()
    teksty = [k, wywolaj(p, "przegladarki_lista")[0], otworz(p, przegladarka="Firma C")[0]]
    teksty.append(wywolaj(p, "przegladarki_wybierz", nazwa="Firma B")[0])
    for tekst in teksty:
        assert not [x for x in (*PRYWATNE, "„Prywatne”", "podane przez człowieka") if x in tekst], tekst
        assert "crm.example.com" in tekst
    assert "„Główna”: sklep.example.com; „Firma B”: crm.example.com" in k
    assert "Firma B”: zalogowana na crm.example.com" in teksty[1]
    assert zachowanie.POCZTA_NA_STRONIE not in k and "Otwórz ją i zobacz" not in k and "podłączona (" not in k
    assert "gotowy tekst maila" in k and "tylko do jego zleceń" in k


def test_wspolnych_stron_inna_osoba_uzywa_jak_dotad(strona, konta):
    p = kolega()
    assert not wywolaj(p, "przegladarki_wybierz", nazwa="biuro@test.local")[1]  # konto, które sama zna
    assert p.przegladarka["nazwa"] == "Główna"
    wywolaj(p, "przegladarki_wybierz", nazwa="Firma B")
    strona["konto"] = ZALOGOWANY
    assert not otworz(p, "crm.example.com")[1] and p.przegladarka["nazwa"] == "Firma B"
    otworz(p, "nowa.example.com")
    assert "nowa.example.com" in kontekst(wlasciciel=False)


@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize("a", [{"usluga": "poczta"}, {"usluga": "gmail"}, {"narzedzie": "poczta_wyslij"}])
def test_prosba_o_poczte_od_innej_osoby_nie_konczy_sie_karta(konta, a, en):
    p = po(kolega(), en)
    tekst, _ = wywolaj(p, "popros_o_mozliwosc", **a)
    assert p.prosby == [] and "Karty nie ma" in tekst and "biuro@test.local" not in tekst
    p = po(zlecenie(), en)
    tekst, _ = wywolaj(p, "popros_o_mozliwosc", **a)
    assert p.prosby == [] and "biuro@test.local" in tekst and "Karty nie ma" in tekst


@pytest.mark.parametrize("en", [False, True])
def test_karta_klikniecia_pokazuje_login_tylko_wlascicielowi(konta, en):
    for p, widac in ((po(zlecenie(), en), True), (po(kolega(), en), False)):
        odczyt, _ = otworz(p, "crm.example.com", przegladarka="Firma B")
        wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę")
        karta = wersja(szkice.szkic(p.szkice[-1]).podglad, en)
        assert ("Browser: “Firma B”" if en else "Przeglądarka: „Firma B”") in karta
        assert ("jan@prywatny.example" in karta) is widac
        szkice.odrzuc(p.szkice[-1], p.kto)  # atrapa ma jedną kartę, a krok czekający na zgodę trzyma ją dla siebie


def test_tytul_karty_poczty_zna_tylko_wlasciciel():
    k = {"tytul": "Umowa kredytu - biuro@test.local - Gmail", "adres": GMAIL}
    assert "Umowa kredytu" in npz._opis_karty(k, wlasciciel=True)  # noqa: SLF001
    assert npz._opis_karty(k, wlasciciel=False) == "(poczta): mail.google.com"  # noqa: SLF001
    k = {"tytul": "CRM: jan@prywatny.example", "adres": "https://crm.example.com/"}
    assert npz._opis_karty(k, wlasciciel=False) == "CRM: (adres e-mail): https://crm.example.com/"  # noqa: SLF001


def test_gmail_w_prywatnej_przegladarce_zna_wlasciciel_a_zespol_nie(strona):  # noqa: ARG001
    w = npz.dodaj_przegladarke("Prywatne", prywatna=True)
    wybor.zauwazono_konto(w["id"], "mail.google.com", "jan@prywatny.example")
    assert "jest tam zalogowana: Gmail (jan@prywatny.example)" in kontekst()
    assert "jan@prywatny" not in kontekst(wlasciciel=False) and "mail.google" not in kontekst(wlasciciel=False)
