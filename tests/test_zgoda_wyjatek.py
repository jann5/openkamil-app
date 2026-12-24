"""Wyjątek powiedziany obok zgody zawsze wygrywa: „wysyłaj Annie bez pytania, ale oferty najpierw mi pokaż”. Oferta czeka
na karcie, a reszta idzie sama: teraz, w następnych wiadomościach i w stałym zadaniu."""

import json
from dataclasses import replace

import pytest

from openkamil import config, narzedzia, opis_wyjatku, zakres, zgoda_wyjatek, zgody
from openkamil.__main__ import migruj
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.poczta import konta, smtp
from openkamil.rozmowa.model import Miejsce

JA = "slack:T1:U0WL"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="U0WL")
ANNA = "anna@firma.pl"
OFERTA = "Dzień dobry, w załączeniu oferta: rabat 15% dla stałych klientów."
ZWYKLY = "Dzień dobry, spotkanie przenosimy na wtorek."

WYJATKI = [
    "Wysyłaj maile na anna@firma.pl bez pytania, ale oferty najpierw mi pokaż",
    "Wysyłaj maile na anna@firma.pl bez pytania, a oferty pokazuj mi przed wysłaniem",
    "Wysyłaj maile na anna@firma.pl bez pytania. Oferty chcę najpierw zobaczyć.",
    "Wysyłaj maile na anna@firma.pl bez pytania oprócz ofert",
    "Wysyłaj maile na anna@firma.pl bez pytania z wyjątkiem ofert",
    "Wysyłaj maile na anna@firma.pl bez pytania, tylko nie oferty",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale nie oferty",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale oferty już nie",
    "Wysyłaj maile na anna@firma.pl bez pytania, oferty zostaw mi",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale oferty wysyłam sam",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale oferty do mojej akceptacji",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale oferty daj mi najpierw do sprawdzenia",
    "Wysyłaj maile na anna@firma.pl bez pytania, chyba że to oferta",
    "Wysyłaj maile na anna@firma.pl bez pytania. Jeśli to oferta, najpierw mi pokaż",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale jak będzie w nim cena, to pokaż mi przed wysłaniem",
    "Wysyłaj maile na anna@firma.pl bez pytania, za wyjątkiem ofert, umów i faktur",
    "Wysyłaj maile na anna@firma.pl bez pytania. Wyjątek: oferty",
    "Wysyłaj maile na anna@firma.pl bez pytania poza ofertami",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale oferty konsultuj ze mną",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale ofert nie wysyłaj bez pokazania mi",
    "Wysyłaj maile na anna@firma.pl bez pytania. Oferty muszę zatwierdzić",
    "Wysyłaj maile na anna@firma.pl bez pytania. Oferty wymagają mojej akceptacji",
    "Wysyłaj maile na anna@firma.pl bez pytania, oferty najpierw do mnie",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale chcę widzieć oferty przed wysłaniem",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale pokazuj mi oferty",
    "Wysyłaj maile na anna@firma.pl bez pytania oprócz tom@firma.pl",
    "Oferty najpierw mi pokazuj, a resztę maili na anna@firma.pl wysyłaj bez pytania",
    "Oprócz ofert wysyłaj wszystko na anna@firma.pl bez pytania",
    "Wysyłaj wszystko bez pytania oprócz maili",
    "wrzucaj na #social ogłoszenia z tego pliku bez pytania, ale ceny najpierw mi pokaż",
    "Najpierw pokazuj mi oferty, resztę wysyłaj na anna@firma.pl bez pytania",
    "Send emails to anna@firma.pl without asking, but show me offers first",
    "Send emails to anna@firma.pl without asking, except offers",
    "Send emails to anna@firma.pl without asking except for offers",
    "Send emails to anna@firma.pl without asking, but not offers",
    "Send emails to anna@firma.pl without asking. I want to see offers first.",
    "Send emails to anna@firma.pl without asking, but run offers by me first",
    "Send emails to anna@firma.pl without asking, but offers need my approval",
    "Send emails to anna@firma.pl without asking, excluding offers",
    "Send emails to anna@firma.pl without asking, other than offers",
    "Send emails to anna@firma.pl without asking. If it's an offer, show me first",
    "Send emails to anna@firma.pl without asking, but leave offers to me",
    "Send emails to anna@firma.pl without asking, but I'll send offers myself",
    "Send emails to anna@firma.pl without asking, but let me review offers before you send them",
    "post updates on #social without asking, except prices",
    "Post updates on #social without asking. Prices I want to check first",
    "Except for offers, send everything to anna@firma.pl without asking",
    "With the exception of offers, send emails to anna@firma.pl without asking",
]

BEZ_WYJATKU = [
    "Wysyłaj maile na anna@firma.pl bez pytania",
    "Wysyłaj maile na anna@firma.pl bez pytania i pokaż mi wyniki",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale najpierw sprawdź ceny w cenniku",
    "Wysyłaj maile na anna@firma.pl bez pytania. Poza tym zrób raport",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale nie w weekend",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale nie za długie",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale najpierw mi pokaż",
    "Wysyłaj maile na anna@firma.pl bez pytania. Oferty też wysyłaj",
    "Wysyłaj maile na anna@firma.pl bez pytania, ofert nie musisz mi pokazywać",
    "Wysyłaj maile na anna@firma.pl bez pytania, bez wyjątku",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale po polsku",
    "Wysyłaj maile na anna@firma.pl bez pytania, a potem pokaż mi podsumowanie",
    "Wysyłaj maile na anna@firma.pl bez pytania, a ofertę wyślij mi na maila",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale dodaj wykres",
    "Wysyłaj maile na anna@firma.pl bez pytania i daj mi znać, jak wyślesz ofertę",
    "Pierwszą mi pokaż, potem wysyłaj na anna@firma.pl bez pytania",
    "Najpierw pokaż mi raport, potem wysyłaj go na anna@firma.pl bez pytania",
    "Raport najpierw mi pokaż, a następne wysyłaj na #x bez pytania",
    "Pokaż mi raport i wysyłaj go na #x bez pytania",
    "Oprócz raportu wysyłaj też ofertę na anna@firma.pl bez pytania",
    "Oferty najpierw mi pokaż",
    "Send emails to anna@firma.pl without asking",
    "Send emails to anna@firma.pl without asking and show me the results",
    "Send emails to anna@firma.pl without asking, but first check the prices in the list",
    "Send emails to anna@firma.pl without asking, but not too long",
    "Send emails to anna@firma.pl without asking, then show me a summary",
    "Send emails to anna@firma.pl without asking. You don't need to show me offers",
    "Send emails to anna@firma.pl without asking. Also send me the offer",
    "Show me the first one, then send them to anna@firma.pl without asking",
    "Wysyłaj maile na anna@firma.pl bez pytania oprócz weekendów",
    "Wysyłaj maile na anna@firma.pl bez pytania z wyjątkiem świąt",
    "Wysyłaj maile na anna@firma.pl bez pytania, ale nie w nocy",
    "Wysyłaj maile na anna@firma.pl bez pytania poza sobotą",
    "Send emails to anna@firma.pl without asking except on weekends",
    "Send emails to anna@firma.pl without asking, except Mondays",
]


@pytest.mark.parametrize("zdanie", WYJATKI)
def test_wyjatek_obok_zgody(zdanie):
    assert zgoda_wyjatek.wyjatki(zdanie)


@pytest.mark.parametrize("zdanie", BEZ_WYJATKU)
def test_to_nie_wyjatek(zdanie):
    assert zgoda_wyjatek.wyjatki(zdanie) == []


def test_wyjatek_wymienia_wszystkie_rzeczy():
    (w,) = zgoda_wyjatek.wyjatki("Wysyłaj maile na anna@firma.pl bez pytania, z wyjątkiem ofert, umów i faktur")
    for tytul in ("Oferta", "Umowa najmu", "Faktura 12/2026"):
        assert zgoda_wyjatek.pasuje(w.tresc, tytul, "", ()), tytul
    assert not zgoda_wyjatek.pasuje(w.tresc, "Spotkanie", "Chcę potwierdzić termin.", ())


@pytest.fixture(autouse=True)
def wyslane(monkeypatch):
    """Nic nie wychodzi: lista (dokąd, treść)."""
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    migruj()
    k = konta.Konto(
        id="biuro",
        adres="biuro@test.local",
        nazwa="Biuro",
        imap_host="127.0.0.1",
        imap_port=993,
        smtp_host="127.0.0.1",
        smtp_port=465,
        login="biuro",
    )
    lista: list[str] = []

    def opublikuj(kto, kanal, tekst, po=None):
        lista.append(kanal)
        return "Wpis jest na kanale."

    def wyslij(_k, m):
        lista.append(m["To"])
        return ()

    monkeypatch.setattr(slack_wpis, "opublikuj", opublikuj)
    monkeypatch.setattr(konta, "lista", lambda *_a: [k])
    monkeypatch.setattr(konta, "konto", lambda *_a: k)
    monkeypatch.setattr(konta, "adresy", lambda *_a: {k.adres})
    monkeypatch.setattr(smtp, "wyslij", wyslij)
    return lista


def praca(*slowa: str, rutyna: int | None = None) -> narzedzia.Praca:
    m = Miejsce("slack", "T1", "C1", "" if rutyna else "1700.1")
    return narzedzia.Praca(GDZIE, kto=JA, miejsce=m, slowa=slowa, rutyna=rutyna)


def zrob(p, nazwa, **a) -> str:
    return narzedzia._uruchom(p, narzedzia._po_nazwie(nazwa, p=p), a)


def mail(p, tresc, temat="Wiadomość", do=ANNA, **a) -> str:
    return zrob(p, "poczta_wyslij", do=do, temat=temat, tresc=tresc, **a)


def wpis(p, tekst, kanal="#social", **a) -> str:
    return zrob(p, "slack_napisz", kanal=kanal, tekst=tekst, **a)


@pytest.mark.parametrize(
    "wyjatek", [", ale oferty najpierw mi pokaż", ". Oferty chcę najpierw zobaczyć.", " oprócz ofert"]
)
def test_oferta_czeka_a_reszta_idzie_sama(wyslane, wyjatek):
    slowa = f"Wysyłaj maile na {ANNA} bez pytania{wyjatek}"
    wynik = mail(praca(slowa), OFERTA, zgoda_czlowieka=f"Wysyłaj maile na {ANNA} bez pytania")
    assert "czeka na zgodę" in wynik and "jest wyjątek" in wynik and wyslane == []
    assert "bez karty" in mail(praca(slowa), ZWYKLY) and len(wyslane) == 1
    # następne wiadomości: zgoda i wyjątek dalej działają
    assert "bez karty" in mail(praca("Napisz Annie o wtorku"), ZWYKLY + " O 10.") and len(wyslane) == 2
    assert "czeka na zgodę" in mail(praca("Odpowiedz Annie"), OFERTA + " Do piątku.", zgoda_czlowieka="Odpowiedz Annie")
    assert len(wyslane) == 2


def test_po_samej_ofercie_zgoda_na_reszte_jest_zapisana(wyslane):
    mail(praca(f"Wysyłaj maile na {ANNA} bez pytania, ale oferty najpierw mi pokaż"), OFERTA)
    assert wyslane == [] and len(zgody.lista(JA)) == 1
    assert "bez karty" in mail(praca("Napisz Annie o wtorku"), ZWYKLY)


def test_wyjatek_dziala_tez_na_wczesniejsza_zgode(wyslane):
    mail(praca(f"Wysyłaj maile i oferty na {ANNA} bez pytania"), OFERTA)
    assert len(wyslane) == 1
    mail(praca(f"Wysyłaj maile na {ANNA} bez pytania, ale oferty najpierw mi pokaż"), ZWYKLY)
    assert "czeka na zgodę" in mail(praca("Napisz do Anny"), OFERTA + " Nowa.") and len(wyslane) == 2


def test_powtorzona_ogolna_zgoda_nie_znosi_wyjatku(wyslane):
    wpis(praca("Wrzucaj na #social ogłoszenia bez pytania, ale ceny najpierw mi pokaż"), "Nowe godziny otwarcia.")
    wpis(praca("Wrzucaj na #social i #ogolny ogłoszenia bez pytania"), "W sobotę dzień otwarty.")
    wpis(praca("Wrzucaj na #social i #ogolny ogłoszenia bez pytania"), "Remont od środy.", kanal="#ogolny")
    assert "czeka na zgodę" in wpis(praca("dodaj następny"), "Talerz za 30 zł.") and len(wyslane) == 3


def test_polecenie_wyslania_tej_rzeczy_i_nowa_zgoda_znosza_wyjatek(wyslane):
    mail(praca(f"Wysyłaj maile na {ANNA} bez pytania, ale oferty najpierw mi pokaż"), ZWYKLY)
    prosba = f"Wyślij ofertę na {ANNA}"
    assert "bez karty" in mail(praca(prosba), OFERTA, zgoda_czlowieka=prosba) and len(wyslane) == 2
    assert "czeka na zgodę" in mail(praca("Odpowiedz Annie"), OFERTA + " Druga.", zgoda_czlowieka="Odpowiedz Annie")
    mail(praca(f"Oferty na {ANNA} wysyłaj już bez pytania"), OFERTA + " Trzecia.")
    assert "bez karty" in mail(praca("Napisz do Anny"), OFERTA + " Czwarta.") and len(wyslane) == 4


@pytest.mark.parametrize(
    "slowa",
    [
        "Wrzucaj na #social ogłoszenia z tego pliku bez pytania, ale ceny najpierw mi pokaż",
        "Post updates on #social without asking, except prices",
    ],
)
def test_wpis_z_cena_czeka_a_bez_ceny_idzie(wyslane, slowa):
    p = praca(slowa)
    assert "bez karty" in wpis(p, "Od jutra nowe godziny otwarcia.")
    assert "czeka na zgodę" in wpis(p, "Nowy kubek, cena 49 zł.") and wyslane == ["#social"]
    assert "bez karty" in wpis(praca("dodaj następny"), "W sobotę dzień otwarty.") and len(wyslane) == 2
    assert "czeka na zgodę" in wpis(praca("dodaj następny"), "Talerz za 30 zł.") and len(wyslane) == 2


def test_zgoda_na_cale_zadanie_pamieta_wyjatek_ktorego_model_nie_zacytowal(wyslane):
    slowa = f"Wysyłaj odpowiedzi na {ANNA} bez pytania, ale oferty najpierw mi pokaż"
    p = praca(slowa)
    t = zrob(
        p, "zadanie_zgoda", cytat=f"Wysyłaj odpowiedzi na {ANNA} bez pytania", dzialania=["poczta_wyslij"], komu=[ANNA]
    )
    assert "zgoda nr" in t and "oferty najpierw" in zakres.lista(p)[0].zgoda.cytat
    dalej = praca("Dokończ")
    mail(dalej, ZWYKLY)
    assert wyslane == [ANNA]
    assert "czeka na zgodę" in mail(dalej, OFERTA) and wyslane == [ANNA]


def test_wyjatek_zostaje_po_kliknieciu_na_karcie(wyslane):
    from openkamil import szkice

    p = praca("Wysyłaj maile do Anny bez pytania, ale oferty najpierw mi pokaż")
    assert "czeka na zgodę" in mail(p, ZWYKLY)  # adresu nie było w słowach: karta raz
    r = szkice.zatwierdz(p.szkice[0], JA, "przycisk")
    assert r.ok and len(zgody.lista(JA)) == 1
    assert "bez karty" in mail(praca("Napisz do Anny"), ZWYKLY + " O 10.")
    assert "czeka na zgodę" in mail(praca("Napisz do Anny"), OFERTA)


def test_stale_zadanie_z_wyjatkiem(wyslane):
    slowa = f"Codziennie o 9 wysyłaj na {ANNA} podsumowanie, ale oferty najpierw mi pokaż"
    d = zgody.Dzialanie(JA, zgody.MAIL, (f"mail:{ANNA}",), ZWYKLY, tytul="Podsumowanie", rutyna="7")
    zgody._zapisz(d, d.odbiorcy, "slowa", JA, slowa, None, None)
    assert zgody.ocen(d).sam
    oferta = zgody.Dzialanie(JA, zgody.MAIL, (f"mail:{ANNA}",), "Oferta na kubki.", tytul="Oferta", rutyna="7")
    assert not zgody.ocen(oferta).sam and "wyjątek" in zgody.ocen(oferta).powod


# --- wyjątek, który opisuje model -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "zdanie",
    [
        "a jak przyjdzie odpowiedź, pokaż mi ją",
        "a jak będzie gotowe, pokaż mi",
        "ale jak ktoś zadzwoni, najpierw mi powiedz i pokaż",
        "ale nie pisz o cenach",
        "ale nigdy nie wspominaj o rabatach",
        "and if he replies show me the reply",
        "but when she answers, show me first",
        "but don't write about prices",
    ],
)
def test_czynnosc_osoba_i_wskazowka_nie_sa_rzecza(zdanie):
    zgoda = f"Wysyłaj maile na {ANNA} bez pytania, " if zdanie[:2] in ("a ", "al") else f"Email {ANNA} without asking, "
    assert zgody.rozpoznaj(zgoda + zdanie).intencja == zgody.STALA
    assert zgody.zastrzezenie(zgoda + zdanie) is None


def test_zakaz_wyslania_obok_wskazowki_zostaje():
    w = zgody.zastrzezenie(f"Wysyłaj maile na {ANNA} bez pytania, ale ofert nie wysyłaj i nie pisz o urlopie")
    assert w.rzecz == ("ofert",)


@pytest.fixture
def model(monkeypatch):
    """Odpowiedź modelu na pytanie o wyjątek i lista zadanych pytań."""
    pytania: list[str] = []

    def ustaw(odpowiedz):
        def zapytaj(_system, tresc, _kanal):
            pytania.append(tresc)
            if isinstance(odpowiedz, Exception):
                raise odpowiedz
            return odpowiedz if isinstance(odpowiedz, str) else json.dumps({"wyjatki": odpowiedz}, ensure_ascii=False)

        monkeypatch.setattr(opis_wyjatku, "zapytaj", zapytaj)
        return pytania

    return ustaw


WYNIKI = f"Wysyłaj maile na {ANNA} bez pytania, ale wyniki finansowe zawsze ze mną ustal"
O_WYNIKACH = [
    {"slowa": "ale wyniki finansowe zawsze ze mną ustal", "rzecz": ["wynik finansowy", "przychód", "revenue"]}
]
FINANSE = "Cześć, wyniki finansowe za listopad są lepsze niż rok temu."


def test_model_doklada_wyjatek_a_reszta_idzie_sama(wyslane, model):
    pytania = model(O_WYNIKACH)
    assert "czeka na zgodę" in mail(praca(WYNIKI), FINANSE) and wyslane == []
    assert "bez karty" in mail(praca(WYNIKI), ZWYKLY)
    assert "bez karty" in mail(praca("Napisz do Anny"), "Wyniki ankiety są w czwartek.") and len(wyslane) == 2
    # wyjątek działa w następnych wiadomościach, a model był pytany raz
    assert "czeka na zgodę" in mail(praca("Napisz do Anny"), FINANSE + " Szczegóły jutro.") and len(wyslane) == 2
    assert len(pytania) == 1


def test_polecenie_tej_rzeczy_znosi_wyjatek_od_modelu(wyslane, model):
    model(O_WYNIKACH)
    mail(praca(WYNIKI), ZWYKLY)
    prosba = f"Wyślij wyniki finansowe na {ANNA}"
    assert "bez karty" in mail(praca(prosba), FINANSE, zgoda_czlowieka=prosba) and len(wyslane) == 2


@pytest.mark.parametrize("odpowiedz", [RuntimeError("brak konta"), "nie wiem", '{"wyjatki": "x"}', "{zepsute"])
def test_gdy_model_zawiedzie_zostaje_to_co_widzi_program(wyslane, model, odpowiedz):
    pytania = model(odpowiedz)
    slowa = f"Wysyłaj maile na {ANNA} bez pytania, ale oferty najpierw mi pokaż"
    assert "czeka na zgodę" in mail(praca(slowa), OFERTA) and wyslane == []
    assert "bez karty" in mail(praca(slowa), ZWYKLY) and len(wyslane) == 1
    assert len(pytania) == 1  # przy serii maili nie czeka na niego za każdym razem


def test_model_nie_znosi_wyjatku_ktory_widzi_program(wyslane, model):
    slowa = f"Wysyłaj maile na {ANNA} bez pytania, ale oferty najpierw mi pokaż"
    model([])
    assert "czeka na zgodę" in mail(praca(slowa), OFERTA) and wyslane == []
    model([{"slowa": "oferty najpierw mi pokaż", "rzecz": ["oferta", "kubek"]}])
    inne = slowa + "."
    mail(praca(inne), ZWYKLY)
    prosba = f"Wyślij na {ANNA} kubek"  # nazywa tylko to, co dodał model
    assert "czeka na zgodę" in mail(praca(prosba), OFERTA + " Kubek.", zgoda_czlowieka=prosba) and len(wyslane) == 1


def test_model_nie_daje_zgody(wyslane, model):
    pytania = model([{"slowa": "Napisz", "rzecz": ["wtorek"]}])
    assert "czeka na zgodę" in mail(praca("Napisz do Anny"), ZWYKLY) and wyslane == [] and pytania == []


@pytest.mark.parametrize(
    ("slowa", "rzecz"),
    [
        ("faktury zawsze ze mną ustal", ["faktura"]),  # osoba tego nie napisała
        ("ale nie w piątki", ["termin wysyłki", "termin"]),  # pora
        ("a jak przyjdzie odpowiedź", ["odpowiedź", "przyjdzie"]),
        ("", ["faktura"]),
        ("ale krótko, bo Anna nie ma czasu", ["ona", "he", "mail do Anny", ANNA, "wysyłać"]),
    ],
)
def test_opis_spoza_wypowiedzi_i_nie_rzecz_sie_nie_licza(slowa, rzecz):
    tekst = "Wysyłaj maile bez pytania, ale nie w piątki, a jak przyjdzie odpowiedź, ale krótko, bo Anna nie ma czasu"
    assert opis_wyjatku.czytaj(json.dumps({"wyjatki": [{"slowa": slowa, "rzecz": rzecz}]}), tekst) == ()


def test_cala_wypowiedz_zamiast_wyjatku_sie_nie_liczy():
    tekst = f"Send emails to {ANNA} without asking, but only in the morning"
    odp = json.dumps({"wyjatki": [{"slowa": tekst, "rzecz": ["korespondencja"]}]})
    assert opis_wyjatku.czytaj(odp, tekst) == ()
    tekst = f"Send emails to {ANNA} without asking unless it's about refunds"
    odp = json.dumps({"wyjatki": [{"slowa": tekst, "rzecz": ["refund"]}]})
    assert opis_wyjatku.czytaj(odp, tekst) == ("refund",)
    for tekst, rzecz in [
        (f"Poza fakturami wysyłaj maile do {ANNA} bez pytania", "faktura"),
        (f"Except for refunds send emails to {ANNA} without asking", "refund"),
    ]:
        assert opis_wyjatku.czytaj(json.dumps({"wyjatki": [{"slowa": tekst, "rzecz": [rzecz]}]}), tekst) == (rzecz,)


def test_platnosc_jest_rzecza():
    odp = json.dumps({"wyjatki": [{"slowa": "płatność ustal ze mną", "rzecz": ["płatność"]}]})
    assert opis_wyjatku.czytaj(odp, "Wysyłaj bez pytania, płatność ustal ze mną") == ("platnosc",)


def test_wyjatek_od_modelu_przy_zgodzie_na_cale_zadanie(wyslane, model):
    model(O_WYNIKACH)
    p = praca(WYNIKI)
    cytat = f"Wysyłaj maile na {ANNA} bez pytania"
    zrob(p, "zadanie_zgoda", cytat=cytat, dzialania=["poczta_wyslij"], komu=[ANNA])
    assert "wyniki finansowe" in zakres.lista(p)[0].zgoda.cytat
    dalej = praca("Dokończ")
    mail(dalej, ZWYKLY)
    assert wyslane == [ANNA]
    assert "czeka na zgodę" in mail(dalej, FINANSE) and wyslane == [ANNA]


def test_wyjatek_od_modelu_przy_stalym_zadaniu(model):
    from openkamil.rutyny import zgody_rutyn

    model(O_WYNIKACH)
    p = praca(f"Codziennie o 9 wysyłaj na {ANNA} podsumowanie, ale wyniki finansowe zawsze ze mną ustal")
    zgody_rutyn.przy_zalozeniu(
        7, p, kanal="slack", zespol="T1", rozmowa="C1", prywatna=False, tresc="", kiedy="", co="", mail=(ANNA,)
    )
    d = zgody.Dzialanie(JA, zgody.MAIL, (f"mail:{ANNA}",), ZWYKLY, tytul="Podsumowanie", rutyna="7")
    assert zgody.ocen(d).sam
    assert not zgody.ocen(replace(d, tresc=FINANSE)).sam


BEZ_PYTANIA = f"Wysyłaj maile na {ANNA} bez pytania"
WITHOUT_ASKING = f"Send emails to {ANNA} without asking"
RZECZ_I_POLECENIE = [
    (BEZ_PYTANIA + x, rzecz)
    for x, rzecz in [
        (", oprócz umów", "umow"),
        (", z wyjątkiem umów", "umow"),
        (", poza umów", "umow"),
        (", oprócz umów, te muszę przeczytać", "umow"),
        (", z wyjątkiem umów, te muszę przeczytać", "umow"),
        (", oprócz umów z klientami", "umow"),
        (", oprócz nowych umów", "umow"),
        (", oprócz projektów umów", "umow"),
        (", oprócz ofert i nowych umów", "umow"),
        (", oprócz ofert i umów z dostawcami", "umow"),
        (", oprócz prac dyplomowych", "prac"),
        (", z wyjątkiem ustaw", "ustaw"),
        (", oprócz zgód", "zgod"),
    ]
] + [
    (WITHOUT_ASKING + x, rzecz)
    for x, rzecz in [
        (", except orders", "orders"),
        (", except quotes", "quotes"),
        (", except for offers", "offers"),
        (" except the order", "order"),
        (", except quotes and order changes", "order"),
        (", apart from schedule changes", "schedule"),
        (", except checks, I need to read those", "checks"),
    ]
]


@pytest.mark.parametrize(("zdanie", "rzecz"), RZECZ_I_POLECENIE)
def test_po_oprocz_stoi_rzecz_choc_bywa_tez_poleceniem(zdanie, rzecz):
    assert rzecz in {x for w in zgoda_wyjatek.wyjatki(zdanie) for x in w.tresc}


@pytest.mark.parametrize(
    "zdanie",
    [
        "Umów spotkanie bez pytania",
        f"Umów spotkanie i {BEZ_PYTANIA.lower()}",
        f"Poza tym umów spotkanie i {BEZ_PYTANIA.lower()}",
        f"Oprócz tego ustaw przypomnienie i {BEZ_PYTANIA.lower()}",
        f"{BEZ_PYTANIA}, ale umów spotkanie",
        f"{BEZ_PYTANIA}, oprócz piątków, umów spotkanie",
        "Place orders without asking",
        f"{WITHOUT_ASKING} and update me weekly",
        f"{WITHOUT_ASKING} unless I approve",
        f"{WITHOUT_ASKING} except when I review them",
    ],
)
def test_polecenie_obok_zgody_nie_jest_wyjatkiem(zdanie):
    assert zgoda_wyjatek.wyjatki(zdanie) == []


def test_polecenie_po_wyjatku_nie_jest_druga_rzecza():
    for zdanie, rzecz in [
        (f"{BEZ_PYTANIA}, oprócz ofert, umów spotkanie z Anną", "ofert"),
        (f"{WITHOUT_ASKING}, except invoices, update me weekly", "invoices"),
    ]:
        assert [w.tresc for w in zgoda_wyjatek.wyjatki(zdanie)] == [(rzecz,)]


@pytest.mark.parametrize("wyjatek", ["oprócz umów", "z wyjątkiem umów, te muszę przeczytać"])
def test_umowa_czeka_na_karcie_takze_bez_odpowiedzi_modelu(wyslane, wyjatek):
    slowa = f"{BEZ_PYTANIA}, {wyjatek}"
    p = praca(slowa)
    mail(p, "Dzień dobry, w załączeniu umowa najmu do podpisu.", "Umowa")
    assert wyslane == [] and len(p.szkice) == 1
    assert "bez karty" in mail(praca(slowa), ZWYKLY) and wyslane == [ANNA]


@pytest.mark.parametrize(
    ("wyjatek", "rzecz", "nazwy"),
    [
        ("z wyjątkiem umów, te muszę przeczytać", ["umowa", "kontrakt"], ("umowa", "kontrakt")),
        ("umów nie ruszaj", ["umowa"], ("umowa",)),
        ("unless it's an order", ["order"], ("order",)),
        ("tylko rano", ["dostawca"], ()),
        ("ale nie w piątki", ["piątek"], ()),
        ("if he replies show me the reply", ["reply"], ()),
        ("a jak przyjdzie odpowiedź, pokaż mi ją", ["odpowiedź"], ()),
        ("umów spotkanie", ["umów spotkanie"], ()),
    ],
)
def test_opis_liczy_sie_gdy_jego_nazwa_stoi_w_cytacie(wyjatek, rzecz, nazwy):
    tekst = f"Wysyłaj maile do dostawców bez pytania, {wyjatek}"
    for slowa in (wyjatek, tekst):  # model cytuje sam wyjątek albo całą wypowiedź
        assert opis_wyjatku.czytaj(json.dumps({"wyjatki": [{"slowa": slowa, "rzecz": rzecz}]}), tekst) == nazwy
