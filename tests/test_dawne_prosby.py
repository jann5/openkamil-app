"""„Zawsze pytaj mnie przed…” ma trwały zapis obok zgód, a prośby, które były tylko w pamięci, nie przepadają po cichu.

Pamięć nie decyduje już o pytaniu, więc bez tego zgoda ogólna albo zwykłe polecenie przeszłoby mimo takiego wpisu."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import dawne_prosby, konto_czeka, kopia_danych, narzedzia, zasada_pytania, zgody
from openkamil.db import sesja
from openkamil.db.modele import Fakt, Meta
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_rutyny import swiat, zaloz  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import C, zadanie, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zakres_wpis import rozmowa
from tests.test_zgoda_mowi_prawde import (  # noqa: F401
    KAZDY,
    RODZAJE,
    UMOWA,
    ZWYKLE,
    bez_pytania,
    komputer,
    sam,
    zgodz,
)

OSOBA = rozmowa("x").zlecajacy


def wpis_w_pamieci(
    tekst: str, klucz: str = OSOBA, zakres: str = "osoba", autor: str | None = None, dni: float = 0
) -> int:
    """`dni`: ile dni temu powstał."""
    kiedy = datetime.now(UTC) - timedelta(days=dni)
    with sesja() as s:
        f = Fakt(zakres=zakres, klucz=klucz, tekst=tekst, autor=autor, utworzono=kiedy, zmieniono=kiedy)
        s.add(f)
        s.flush()
        return f.id


def aktualizacja() -> None:
    """Pierwsze zlecenie po aktualizacji."""
    with sesja() as s:
        if (m := s.get(Meta, "dawne_prosby")) is not None:
            s.delete(m)
    _, p = narzedzia.otworz(Gdzie(WLASCICIEL), kto=OSOBA, slowa=("co u ciebie?",))


def napisz(*slowa: str, watek: str = "1800.1", prywatnie: bool = False) -> narzedzia.Praca:
    gdzie = Gdzie(OSOBA, "slack:T1", prywatna=prywatnie)
    return narzedzia.otworz(gdzie, kto=OSOBA, miejsce=Miejsce("slack", "T1", C, watek), slowa=slowa)[1]


def wprost(rodzaj: str, watek: str = "1800.1") -> tuple[narzedzia.Praca, str]:
    """Polecenie wprost w nowej wiadomości, z narzędziem wywołanym tak, jak robi to model."""
    nazwa, _, _, wywolanie = RODZAJE[rodzaj]
    slowa = f"zrób to teraz: {ZWYKLE}"
    gdzie = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA")
    p = narzedzia.otworz(gdzie, kto=OSOBA, miejsce=Miejsce("slack", "T1", C, watek), slowa=(slowa,))[1]
    return p, narzedzia._uruchom(p, narzedzia._po_nazwie(nazwa, p=p), {**wywolanie(ZWYKLE), narzedzia.ZGODA: slowa})


def ogolna_zgoda(rodzaj: str) -> None:
    slowa = bez_pytania(rodzaj)
    zgodz(rozmowa(slowa), rodzaj, slowa, na_stale=True)


# --- co groziło po aktualizacji ---------------------------------------------------------------------------------------
@KAZDY
def test_wyjatek_tylko_w_pamieci_dalej_zatrzymuje_mimo_ogolnej_zgody(rodzaj):
    ogolna_zgoda(rodzaj)
    assert sam(rodzaj, UMOWA)  # tak było bez przeniesienia
    wpis_w_pamieci("Zawsze pytaj mnie przed wszystkim o umowach")
    aktualizacja()
    assert not sam(rodzaj, UMOWA)
    assert sam(rodzaj, ZWYKLE)


@KAZDY
def test_polecenie_wprost_tez_czeka_gdy_pamiec_kazala_pytac(rodzaj):
    wpis_w_pamieci("Zawsze pytaj mnie przed każdą zmianą i wysyłką", dni=3)
    aktualizacja()
    p, wynik = wprost(rodzaj)
    assert p.szkice and "pytać przed takimi rzeczami" in wynik, wynik


def test_narzedzie_bez_karty_mowi_zeby_najpierw_zapytac():
    wpis_w_pamieci("Zawsze pytaj mnie przed każdym przypomnieniem")
    aktualizacja()
    p = napisz("spotkanie z Olą jutro o 10")
    a = {"tekst": "Przypomnienie: spotkanie z Olą", "kiedy": "2099-01-10 09:00"}
    n = narzedzia._po_nazwie("przypomnienie_ustaw", p=p)
    assert "Nic jeszcze nie zrobiono" in zasada_pytania.bez_karty(p, n, a)
    assert zasada_pytania.bez_karty(p, n, a) is None  # zapytał albo zgoda już jest w rozmowie: drugi raz idzie


# --- co wygrywa -------------------------------------------------------------------------------------------------------
@KAZDY
def test_pozniejsza_zgoda_na_to_samo_wygrywa_a_wczesniejsza_nie(rodzaj):
    wpis_w_pamieci("Zawsze pytaj mnie przed każdą zmianą i wysyłką", dni=3)
    ogolna_zgoda(rodzaj)
    aktualizacja()
    assert sam(rodzaj)
    wpis_w_pamieci("Zawsze pytaj mnie, zanim cokolwiek zrobisz")
    aktualizacja()
    assert not sam(rodzaj)


def test_usuniety_wpis_konczy_prosbe():
    ogolna_zgoda("wpis")
    nr = wpis_w_pamieci("Zawsze pytaj mnie przed wysłaniem wpisu")
    aktualizacja()
    assert not sam("wpis")
    with sesja() as s:
        s.delete(s.get(Fakt, nr))
    assert sam("wpis") and not zasada_pytania.lista(OSOBA)


def test_prosba_z_wiedzy_zespolu_dotyczy_kazdego_a_cudza_prywatna_nikogo_innego():
    ogolna_zgoda("wpis")
    wpis_w_pamieci("Zawsze pytaj przed wysłaniem wpisu", klucz="slack:T1:U_INNA")
    aktualizacja()
    assert sam("wpis")
    wpis_w_pamieci("Zawsze pytaj przed wysłaniem wpisu", klucz="slack:T1", zakres="zespol", autor=OSOBA)
    aktualizacja()
    assert not sam("wpis")


# --- jedna wiadomość --------------------------------------------------------------------------------------------------
def test_lista_przychodzi_raz_i_numer_zdejmuje_prosbe():
    wpis_w_pamieci("Zawsze pytaj mnie przed wysłaniem wpisu")
    wpis_w_pamieci("Nie usuwaj plików bez mojej zgody")
    wpis_w_pamieci("Faktury wysyłamy do Oli")
    p = napisz("co u ciebie?", prywatnie=True)
    t = dawne_prosby.po_odpowiedzi(p)
    assert "przed wysłaniem wpisu" in t and "Nie usuwaj plików" in t and "Oli" not in t
    assert dawne_prosby.po_odpowiedzi(p) == ""
    assert dawne_prosby.po_odpowiedzi(napisz("a teraz?", prywatnie=True)) == ""

    [druga, pierwsza] = zasada_pytania.jej(OSOBA)
    slowa = f"nr {pierwsza.id} już nie chcę"
    wynik, blad = narzedzia.wywolaj(napisz(slowa), "zgoda_cofnij", {"cytat": slowa, "numery": [pierwsza.id]})
    assert not blad and "Zgody ani inne prośby się nie zmieniły" in wynik
    assert [z.id for z in zasada_pytania.jej(OSOBA)] == [druga.id]
    aktualizacja()  # zdjęta nie wraca, choć wpis został
    assert [z.id for z in zasada_pytania.jej(OSOBA)] == [druga.id]


@pytest.mark.parametrize(
    ("slowa", "zdjeta"),
    [
        ("dzięki", False),
        ("usuń stare pliki", False),
        ("możesz zrobić tabelę", False),
        ("remove the old file", False),
        ("usuń tę prośbę", True),
        ("źle mnie zrozumiałeś", True),
        ("drop that rule", True),
    ],
)
def test_prosbe_zdejmuja_tylko_slowa_o_niej(slowa, zdjeta):
    wpis_w_pamieci("Zawsze pytaj mnie przed wysłaniem wpisu")
    dawne_prosby.po_odpowiedzi(napisz("co u ciebie?", prywatnie=True))
    [z] = zasada_pytania.jej(OSOBA)
    wynik, blad = narzedzia.wywolaj(napisz(slowa), "zgoda_cofnij", {"cytat": slowa, "numery": [z.id]})
    assert not blad, wynik
    assert ("stoi karta" in str(wynik)) is not zdjeta
    assert bool(zasada_pytania.jej(OSOBA)) is not zdjeta


@pytest.mark.parametrize("doszlo", [True, False])
def test_na_kanale_lista_idzie_prywatnie(monkeypatch, doszlo):
    poszlo = []
    monkeypatch.setattr(konto_czeka, "napisz_wlascicielowi", lambda *a: poszlo.append(a) or doszlo)
    wpis_w_pamieci("Zawsze pytaj mnie przed wysłaniem wpisu o rozwodzie")
    assert dawne_prosby.po_odpowiedzi(napisz("co u ciebie?")) == ""
    assert len(poszlo) == 1 and "rozwodzie" in poszlo[0][3] and poszlo[0][2] == OSOBA.split(":")[-1]
    dawne_prosby.po_odpowiedzi(napisz("a teraz?"))
    assert len(poszlo) == (1 if doszlo else 2)


def test_bez_takich_wpisow_nie_ma_wiadomosci():
    wpis_w_pamieci("Raporty wysyłaj bez pytania")
    assert dawne_prosby.po_odpowiedzi(napisz("co u ciebie?", prywatnie=True)) == ""


TAK = [
    "Jan chce, żeby zawsze pytać go przed wysłaniem czegokolwiek do klientów",
    "Przed publikacją posta zawsze pokaż mi treść",
    "Nie wysyłaj nic do klientów bez mojej zgody",
    "Zanim coś opublikujesz na LinkedIn, zapytaj mnie",
    "Kamil pyta przed dodaniem wydarzeń do kalendarza",
    "Pytaj o zgodę przed każdą zmianą w kalendarzu",
    "Never post anything without my approval",
    "Show me the draft before you send it",
    "User wants to be asked before any purchase",
    "Frag mich immer, bevor du E-Mails verschickst",
    "Pregúntame siempre antes de enviar correos",
    "Завжди питай мене перед відправкою листів",
    "Wysyłaj maile dopiero po moim potwierdzeniu",
    "Maile do klientów wymagają zgody Jana",
]
NIE = [
    "Raporty wysyłaj bez pytania",
    "Nie pytaj mnie przed wysłaniem maili",
    "Klient zawsze pyta o cenę przed zakupem",
    "Pytaj, gdy brakuje danych",
    "Zawsze pytaj o budżet przed przygotowaniem oferty",
    "Przed spotkaniem zawsze pokaż mi agendę",
    "Nie wysyłaj maili bez załącznika",
    "Klient zaakceptował ofertę przed terminem",
    "Umowa bez zgody zarządu jest nieważna",
    "Pytania od klientów zbieraj przed webinarem",
]


@pytest.mark.parametrize(("tekst", "prosba"), [(t, True) for t in TAK] + [(t, False) for t in NIE])
def test_co_w_pamieci_jest_prosba_o_pytanie(tekst, prosba):
    assert (dawne_prosby.rozpoznaj(tekst) is not None) is prosba


# --- prośba z rozmowy -------------------------------------------------------------------------------------------------
@KAZDY
def test_zawsze_pytaj_zapisuje_sie_choc_zadnej_zgody_nie_bylo(rodzaj):
    p = napisz("od teraz zawsze pytaj mnie o wszystko")
    assert "zapisane jako prośba" in p.nota_zgod and len(zasada_pytania.lista(OSOBA)) == 1
    p, wynik = wprost(rodzaj, "1900.1")
    assert p.szkice, wynik
    ogolna_zgoda(rodzaj)
    assert sam(rodzaj)


@pytest.mark.parametrize("czesc", [True, False])
def test_przywrocenie_zgod_znosi_prosbe_z_tych_samych_slow(czesc):
    ogolna_zgoda("wpis")
    ogolna_zgoda("notatka")
    napisz("od teraz zawsze pytaj mnie o wszystko")
    assert not sam("wpis") and not sam("notatka")
    napisz("przywróć zgodę na wpisy" if czesc else "przywróć zgody", watek="1900.2")
    assert sam("wpis") and sam("notatka") is not czesc
    assert len(zasada_pytania.lista(OSOBA)) == int(czesc)


def test_prosba_dziala_w_stalym_zadaniu_a_nowsze_zadanie_ma_zgode_ze_zlecenia():
    dawne = zadanie()
    d = zgody.Dzialanie(OSOBA, zgody.SLACK_WPIS, (f"slack:T1:{C}",), tresc=ZWYKLE, rutyna=dawne)
    zgody.udziel(d, zgody.Przycisk(OSOBA))
    assert zgody.ocen(d).sam
    zasada_pytania.zapisz(OSOBA, zasada_pytania.zasada_pytania("zawsze pytaj mnie przed wysłaniem wpisu"), None)
    assert zgody.ocen(d).powod == zasada_pytania.POWOD
    nowe = zgody.Dzialanie(OSOBA, zgody.SLACK_WPIS, (f"slack:T1:{C}",), tresc=ZWYKLE, rutyna=zadanie())
    assert zasada_pytania.kazano_pytac(nowe) is None


def test_powrot_do_kopii_nie_gubi_prosby():
    ogolna_zgoda("wpis")
    zasada_pytania.zapisz(OSOBA, zasada_pytania.zasada_pytania("zawsze pytaj mnie przed usunięciem plików"), None)
    kopia_danych._zamknij_stare(datetime.now(UTC), set())
    assert not zgody.lista(OSOBA) and len(zasada_pytania.lista(OSOBA)) == 1


@pytest.mark.parametrize(
    ("prosba", "nazwa", "a", "pyta"),
    [
        ("od teraz pytaj mnie przed wysłaniem", "zadanie_zgoda", {"opis": "wpisy o kawie"}, False),
        ("od teraz pytaj mnie przed wysłaniem", "rutyna_zmien", {"akcja": "zmien", "kiedy": "na 10"}, False),
        ("od teraz pytaj mnie przed wysłaniem", "rutyna_zaloz", {"tresc": "Wpis na #social o kawie"}, True),
        ("zawsze pytaj mnie przed usunięciem czegokolwiek", "lista_zapisz", {"wiersze": [{"co": "kawa"}]}, False),
        ("zawsze pytaj mnie przed usunięciem czegokolwiek", "lista_zapisz", {"usun": [3]}, True),
        ("zawsze pytaj mnie przed usunięciem czegokolwiek", "rutyna_zmien", {"akcja": "usun"}, True),
        ("zawsze pytaj mnie przed usunięciem czegokolwiek", "specjalista_usun", {"nazwa": "Księgowość"}, True),
    ],
)
def test_bez_karty_pyta_tylko_o_to_co_naprawde_robi(prosba, nazwa, a, pyta):
    napisz(prosba)
    p, n = napisz("zrób to"), narzedzia._po_nazwie(nazwa, p=napisz("zrób to"))
    assert (zasada_pytania.bez_karty(p, n, a) is not None) is pyta
