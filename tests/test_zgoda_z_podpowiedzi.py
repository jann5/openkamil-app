"""Podpowiedź pod odpowiedzią Kamila nigdy sama nie poszerza zgody: osoba dostaje jedną kartę z całym zakresem, a zapis
powstaje dopiero po kliknięciu i jest dokładnie taki, jak na karcie. Dane fikcyjne."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import (
    decyzje,
    narzedzia,
    nastepny_krok,
    polecenia,
    pytania,
    sam_zakaz,
    szkice,
    zasada_pytania,
    zgoda_z_podpowiedzi,
)
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.decyzje import DOSTEP, NIE_PYTAJ, PYTAJ, USUWANIE, WSZEDZIE, WYSYLKA, ZAKAZ
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.sterowanie import Zmiana
from tests.test_decyzje import KTO, komputer, postanowione, ustal  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zgoda_zapisz import OFE, SOC, _kanaly, d, karta, odmowa, praca, zapisz  # noqa: F401

NIGDY = "Nigdy nie pytaj o wysyłanie"
# (podpowiedź, skutek, miejsce, czy na stałe, słowa o trwałości)
ZGODY = [
    (NIGDY, WYSYLKA, [], "Nigdy"),
    ("Never ask me before sending", WYSYLKA, [], "Never"),
    ("Od teraz zawsze wysyłaj na #social bez pytania", WYSYLKA, [SOC], "Od teraz zawsze"),
    ("Always post to #social without asking", WYSYLKA, [SOC], "Always"),
    ("Nigdy nie pytaj o kasowanie plików", USUWANIE, [], "Nigdy"),
    ("Never ask me before deleting files", USUWANIE, [], "Never"),
    ("Nigdy nie pytaj o udostępnianie", DOSTEP, [], "Nigdy"),
    ("Never ask me before sharing files", DOSTEP, [], "Never"),
    ("Nigdy nie pytaj o dostęp", DOSTEP, [], "Nigdy"),
    ("Never ask me about access", DOSTEP, [], "Never"),
]
DOPISKI = ["", ", dzięki", " i zrób tabelę", "!", ", thanks"]


def moje() -> list[decyzje.Wpis]:
    return decyzje.czynne(zasada_pytania.klucze(KTO))


def karty() -> list[szkice.WidokSzkicu]:
    return [x for x in szkice.czekajace(KTO) if x.narzedzie == zgoda_z_podpowiedzi.NAZWA]


def okno(krok: str, dopisek: str = "", rozmowa: str = "a1", *, ulozone: bool = True) -> narzedzia.Praca:
    """Wiadomość z okna aplikacji albo telefonu. `ulozone`: ten krok naprawdę był podpowiedzią."""
    if ulozone:
        polecenia.zaproponuj(krok)
    t = krok + dopisek
    g = Gdzie(WLASCICIEL, "aplikacja")
    return narzedzia.otworz(g, kto=KTO, slowa=(polecenia.slowa_czlowieka(t),), zadanie=t, aplikacja=rozmowa)[1]


def komunikator(krok: str, watek: str = "1900.1") -> narzedzia.Praca:
    p = praca("", watek)
    p.zadanie = krok
    pokazane = nastepny_krok.Pokazane("U_ANIA", "1.2", True, 0, True, nastepny_krok._odcisk(krok))
    nastepny_krok._zapamietaj_klik(p.miejsce, pokazane)
    return p


def stala(krok: str, skutek: str, gdzie: list, slowa: str) -> dict:
    return d(NIE_PYTAJ, krok, skutek, *gdzie, jak_dlugo="na_stale", slowa_na_stale=slowa)


def z_poprawka(p: narzedzia.Praca, *lista: dict) -> str:
    """Model raz dostaje pytanie, czy w słowach nie ma wyjątku, i wysyła to samo drugi raz."""
    t, blad = narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": list(lista)})
    return zapisz(p, *lista) if blad and "jeszcze raz tak samo" in t else t


def zgody_teraz() -> list[decyzje.Wpis]:
    return [w for w in moje() if w.decyzja == NIE_PYTAJ]


@pytest.fixture(autouse=True)
def _bez_cudzych_podpowiedzi():
    polecenia._propozycje.clear()
    yield
    for w in threading.enumerate():  # kliknięta karta wznawia zadanie; niech skończy na bazie tego testu
        if w.name.startswith("zlecenie-"):
            w.join(5)


def kliknij(k: szkice.WidokSzkicu) -> szkice.WidokSzkicu:
    return szkice.zatwierdz(k.id, KTO)


# --- jedna karta z całym zakresem, a zapis taki jak na niej -----------------------------------------------------------
@pytest.mark.parametrize("dopisek", DOPISKI)
@pytest.mark.parametrize(("krok", "skutek", "gdzie", "slowa"), ZGODY)
def test_w_oknie_zgoda_czeka_na_karte(krok, skutek, gdzie, slowa, dopisek):
    t = z_poprawka(okno(krok, dopisek), stala(krok, skutek, gdzie, slowa))
    assert moje() == [] and len(karty()) == 1, t
    assert "karta" in t and "Zgody jeszcze nie ma" in t
    k = karty()[0]
    assert "na stałe" in k.podglad and ("#social" in k.podglad) == bool(gdzie)
    assert kliknij(k).stan == szkice.WYKONANY
    (w,) = moje()
    assert w.decyzja == NIE_PYTAJ and w.skutek == skutek and w.wazna_do is None and w.zrodlo == "karta"
    assert (w.miejsce == WSZEDZIE) == (not gdzie)


@pytest.mark.parametrize(("krok", "skutek", "gdzie", "slowa"), ZGODY[:6])
def test_w_komunikatorze_tak_samo(krok, skutek, gdzie, slowa):
    t = zapisz(komunikator(krok), stala(krok, skutek, gdzie, slowa))
    assert moje() == [] and len(karty()) == 1 and "dostaniesz to zadanie z powrotem" in t
    kliknij(karty()[0])
    assert len(moje()) == 1


def test_zgoda_na_to_zadanie_tez_czeka_i_ma_koniec():
    krok = "Wyślij to na #social bez pytania"
    zapisz(komunikator(krok), d(NIE_PYTAJ, krok, WYSYLKA, SOC))
    assert moje() == [] and "w tym zadaniu" in karty()[0].podglad.casefold()
    kliknij(karty()[0])
    (w,) = moje()
    assert w.zadanie and timedelta(days=29) < w.wazna_do - datetime.now(UTC) < timedelta(days=31)
    assert not karta("kawa na social") and karta("kawa na social", watek="2000.1")


def test_kilka_zgod_z_jednej_podpowiedzi_to_jedna_karta():
    krok = "Nigdy nie pytaj o wysyłanie i kasowanie"
    zapisz(okno(krok), stala(krok, WYSYLKA, [], "Nigdy"), stala(krok, USUWANIE, [], "Nigdy"))
    (k,) = karty()
    kliknij(k)
    assert {w.skutek for w in moje()} == {WYSYLKA, USUWANIE}


def test_druga_proba_nie_mnozy_kart_a_odrzucona_nie_wraca_sama():
    p = okno(NIGDY)
    zapisz(p, stala(*ZGODY[0]))
    zapisz(p, stala(*ZGODY[0]))
    (k,) = karty()
    szkice.odrzuc(k.id, KTO)
    assert "odrzuciła" in zapisz(p, stala(*ZGODY[0]))
    assert moje() == [] and karty() == []


def test_po_zapisie_ta_sama_podpowiedz_nie_daje_karty():
    zapisz(okno(NIGDY), stala(*ZGODY[0]))
    kliknij(karty()[0])
    assert "już obowiązuje" in zapisz(okno(NIGDY), stala(*ZGODY[0]))
    assert karty() == [] and len(moje()) == 1


def test_w_trakcie_pracy_tez_karta():
    polecenia.zaproponuj(NIGDY)
    g = Gdzie(WLASCICIEL, "aplikacja")
    p = narzedzia.otworz(g, kto=KTO, slowa=("policz faktury",), zadanie="policz faktury", aplikacja="a1")[1]
    t = NIGDY + ", dzięki"
    narzedzia.nowe_slowa(p, [Zmiana(t, slowa=polecenia.slowa_czlowieka(t))])
    zapisz(p, stala(*ZGODY[0]))
    assert moje() == [] and len(karty()) == 1


# --- bez karty --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tekst",
    ["Nigdy nie pytaj o wysyłanie maili", "Never ask me before sending", "Od teraz nie pytaj mnie więcej o wysyłanie"],
)
def test_slowa_wpisane_przez_osobe_dzialaja_od_razu(tekst):
    zapisz(okno(tekst, ulozone=False), d(NIE_PYTAJ, tekst, jak_dlugo="na_stale", slowa_na_stale=tekst.split()[0]))
    assert karty() == [] and len(moje()) == 1


def test_wlasna_zgoda_obok_podpowiedzi_dziala_od_razu():
    wlasne = "na #social pisz zawsze bez pytania"
    p = okno(NIGDY, f", {wlasne}")
    zapisz(p, d(NIE_PYTAJ, wlasne, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="zawsze"))
    assert karty() == [] and [w.skutek for w in moje()] == [WYSYLKA] and moje()[0].miejsce != WSZEDZIE


@pytest.mark.parametrize("dopisek", ["dzięki", "zrób tabelę"])
def test_dopisek_nie_staje_sie_zgoda(dopisek):
    p = okno(NIGDY, f", {dopisek}")
    t = z_poprawka(p, d(NIE_PYTAJ, dopisek, jak_dlugo="na_stale", slowa_na_stale="Nigdy"))
    assert moje() == [] and len(karty()) == 1, t


def odpowiedz(q: str, o: str) -> narzedzia.Praca:
    p = praca("")
    p.zadanie = f"{pytania.NAGLOWEK}\n- {q} → {o}{pytania.ZLECENIE}zrób wpis"
    return p


@pytest.mark.parametrize(
    ("q", "o"),
    [
        ("Czy mam wysyłać na #social bez pytania?", "Zawsze wysyłaj na #social bez pytania"),
        ("Should I post to #social without asking?", "Always post to #social without asking"),
    ],
)
def test_odpowiedz_na_pytanie_o_zgode_dziala_od_razu(q, o):
    zapisz(odpowiedz(q, o), d(NIE_PYTAJ, o, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale=o.split()[0]))
    assert karty() == [] and len(moje()) == 1


def test_odpowiedz_na_inne_pytanie_daje_karte():
    o = "Zawsze wysyłaj na #social bez pytania"
    zapisz(
        odpowiedz("Jaki ma być wpis?", o), d(NIE_PYTAJ, o, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Zawsze")
    )
    assert moje() == [] and len(karty()) == 1


@pytest.mark.parametrize(
    ("krok", "decyzja"),
    [
        ("Od teraz zawsze pytaj przed wysłaniem", PYTAJ),
        ("From now on always ask before sending", PYTAJ),
        ("Nigdy nie wysyłaj nic na #social", ZAKAZ),
    ],
)
def test_zawezenie_z_podpowiedzi_dziala_od_razu(krok, decyzja):
    gdzie = [SOC] if "#social" in krok else []
    zapisz(komunikator(krok), d(decyzja, krok, WYSYLKA, *gdzie, jak_dlugo="na_stale", slowa_na_stale=krok))
    assert karty() == [] and [w.decyzja for w in moje()] == [decyzja]


# --- koniec zakazu, cofnięcie i powrót --------------------------------------------------------------------------------
def test_koniec_zakazu_i_prosby_czeka_na_karte():
    slowa = "Zawsze pytaj przed wysłaniem na #social"
    zapisz(praca(slowa), d(PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Zawsze"))
    (w,) = moje()
    krok = "Nie pytaj już o wysyłanie na #social"
    p = komunikator(krok)
    zapisz(p, cofnij=[{"nr": f"d{w.id}", "cytat": krok, "powod": "odwolanie"}])
    assert [x.id for x in moje()] == [w.id]
    assert "Przestaje obowiązywać" in karty()[0].podglad
    kliknij(karty()[0])
    assert moje() == []


def test_cofniecie_zgody_z_podpowiedzi_dziala_od_razu():
    slowa = "Zawsze wysyłaj na #social bez pytania"
    zapisz(praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Zawsze"))
    (w,) = moje()
    krok = "Znowu pytaj o wysyłanie na #social"
    zapisz(komunikator(krok), cofnij=[{"nr": f"d{w.id}", "cytat": krok, "powod": "odwolanie"}])
    assert zgody_teraz() == [] and karty() == []


@pytest.mark.parametrize("krok", ["Przywróć zgody", "Restore my permissions"])
def test_powrot_zgod_z_podpowiedzi_czeka_na_karte(krok):
    slowa = "Zawsze wysyłaj na #social bez pytania"
    zapisz(praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Zawsze"))
    (w,) = moje()
    znowu = "Znowu pytaj o wysyłanie na #social"
    zapisz(praca(znowu), d(PYTAJ, znowu, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Znowu"))
    przed = [x.id for x in moje()]
    p = okno(krok)
    assert "Nic jeszcze nie wróciło" in p.nota_zgod
    narzedzia.wywolaj(p, "zgoda_cofnij", {"cytat": krok, "przywroc": True})
    assert [x.id for x in moje()] == przed
    (k,) = karty()
    assert "Znowu obowiązuje" in k.podglad and "#social" in k.podglad
    assert kliknij(k).stan == szkice.WYKONANY
    assert any(x.decyzja == NIE_PYTAJ and x.miejsce == w.miejsce for x in moje())


def test_przywrocenie_po_numerze_czeka_na_karte():
    slowa = "Zawsze wysyłaj na #social bez pytania"
    zapisz(praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Zawsze"))
    (w,) = moje()
    decyzje.cofnij(w.id, KTO, decyzje.ODWOLANIE, "pytaj")
    krok = "Przywróć zgodę na #social"
    zapisz(okno(krok), cofnij=[{"nr": f"d{w.id}", "cytat": krok, "powod": "przywroc"}])
    assert zgody_teraz() == [] and len(karty()) == 1
    assert "Znowu obowiązuje" in karty()[0].podglad and "Przestaje obowiązywać" in karty()[0].podglad
    kliknij(karty()[0])
    assert len(moje()) == len(zgody_teraz()) == 1


# --- jedna linia na zakres, jedna decyzja na wszystkie kopie ---------------------------------------------------
def trzy_prosby() -> list[int]:
    """Ta sama prośba z trzech zadań: trzy zapisy, a dla osoby jeden zakres."""
    slowa = "W tym zadaniu pytaj przed wysłaniem na #social"
    for watek in ("2001.1", "2002.1", "2003.1"):
        zapisz(praca(slowa, watek), d(PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="to_zadanie"))
    return [w.id for w in moje()]


def zdejmij(p: narzedzia.Praca, krok: str, numery: list[int]) -> str:
    return zapisz(p, cofnij=[{"nr": f"d{n}", "cytat": krok, "powod": "odwolanie"} for n in numery])


@pytest.mark.parametrize("dawna", [False, True])
def test_ten_sam_zakres_to_jedna_linia_karty(dawna):
    numery = trzy_prosby()
    assert len(numery) == 3
    krok = "Nie pytaj już o wysyłanie na #social"
    zdejmij(komunikator(krok), krok, numery)
    (k,) = karty()
    assert k.podglad.count("Przestaje obowiązywać") == 1 == len(k.argumenty["_widac"])
    if dawna:  # karta sprzed tej zmiany czeka z powtórzonymi liniami i dalej działa
        with sesja() as s:
            s.get(Szkic, k.id).argumenty = json.dumps({**k.argumenty, "_widac": k.argumenty["_widac"] * 3})
    assert kliknij(k).stan == szkice.WYKONANY and moje() == []


def test_ta_sama_prosba_w_innej_rozmowie_pokazuje_te_sama_karte():
    zapisz(komunikator(NIGDY, "1900.1"), stala(*ZGODY[0]))
    (k,) = karty()
    p = komunikator(NIGDY, "1950.1")
    zapisz(p, stala(*ZGODY[0]))
    zapisz(p, stala(*ZGODY[0]))
    assert [x.id for x in karty()] == [k.id] == p.szkice
    szkice.odrzuc(k.id, KTO)
    assert karty() == [] and moje() == []


def test_zgoda_z_okna_dotyczy_slacka_do_ktorego_pojdzie_wpis(monkeypatch):
    """Karta z okna zapisuje to samo miejsce, o które potem pyta wysyłka."""
    krok = "Od teraz zawsze wysyłaj na #social bez pytania"
    zapisz(komunikator(krok), stala(krok, WYSYLKA, [SOC], "Od teraz zawsze"))
    kliknij(karty()[0])
    (ze_slacka,) = moje()
    decyzje.cofnij(ze_slacka.id, KTO, decyzje.ODWOLANIE, "sprzątam")
    for w in moje():
        decyzje.cofnij(w.id, KTO, decyzje.ODWOLANIE, "sprzątam")
    zapisz(okno(krok), stala(krok, WYSYLKA, [SOC], "Od teraz zawsze"))
    kliknij(karty()[0])
    assert [w.miejsce for w in zgody_teraz()] == [ze_slacka.miejsce]


# --- karta mówi prawdę ------------------------------------------------------------------------------------------------
def test_zmiana_po_pokazaniu_karty_uniewaznia_ja():
    zapisz(okno(NIGDY), stala(*ZGODY[0]))
    slowa = "Zawsze pytaj przed wysłaniem na #social"
    zapisz(praca(slowa), d(PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Zawsze"))
    (k,) = karty()
    zmieniony = zgoda_z_podpowiedzi._widac(okno("x"), k.argumenty["operacje"][0])
    if [str(t) for t in zmieniony] == k.argumenty["_widac"]:  # prośba o #social zostaje obok zgody ogólnej
        kliknij(k)
        assert {w.decyzja for w in moje()} == {NIE_PYTAJ, PYTAJ}
    else:
        assert kliknij(k).stan != szkice.WYKONANY and [w.decyzja for w in moje()] == [PYTAJ]


def test_podmieniony_zakres_nie_zapisze_sie():
    zapisz(okno(ZGODY[2][0]), stala(*ZGODY[2]))
    a = dict(karty()[0].argumenty)
    a["operacje"] = [{**a["operacje"][0], "wpis": {**a["operacje"][0]["wpis"], "miejsce": WSZEDZIE, "nazwa": ""}}]
    with pytest.raises(BladPamieci):
        zgoda_z_podpowiedzi._wykonaj(okno("x"), a)
    assert moje() == []


def test_model_nie_ma_tego_narzedzia():
    p = okno(NIGDY)
    _, blad = narzedzia.wywolaj(p, zgoda_z_podpowiedzi.NAZWA, {"operacje": [], "_widac": []})
    assert blad and moje() == []


def test_oferta_na_karcie_tylko_gdy_podpowiedz_ja_nazwala():
    zapisz(okno(NIGDY), stala(*ZGODY[0]))
    (k,) = karty()
    assert "Także" not in k.podglad and k.argumenty["operacje"][0]["wpis"]["granice"]["klasy"] == []
    krok = "Zawsze wysyłaj oferty z ceną na #social bez pytania"
    zapisz(okno(krok), stala(krok, WYSYLKA, [SOC], "Zawsze"))
    assert "Także: ofertę lub cenę" in next(x for x in karty() if x.id != k.id).podglad


def test_karta_po_angielsku_nie_ma_polskich_slow():
    krok = "Always post to #social without asking"
    zapisz(okno(krok), stala(krok, WYSYLKA, [SOC], "Always"))
    sz = szkice.w_jezyku(karty()[0], True)
    assert sz.tytul == "Should I do this without asking?"
    assert sz.podglad.splitlines() == [
        "Without asking: sending to people",
        "Where: #social",
        "For how long: permanently",
    ]


@pytest.mark.parametrize(
    "pytanie",
    ["Czy mam pytać o zgodę?", "Czy pozwalasz mi na to na stałe?", "May I do this without asking?", "Do you approve?"],
)
def test_pytanie_wprost_o_zgode(pytanie):
    assert zgoda_z_podpowiedzi.o_zgode(pytanie)


@pytest.mark.parametrize("pytanie", ["Jaki ma być wpis?", "Gdzie wysłać listę?", "What tone should it have?", ""])
def test_zwykle_pytanie_nie_jest_o_zgode(pytanie):
    assert not zgoda_z_podpowiedzi.o_zgode(pytanie)


@pytest.mark.parametrize(
    "tekst",
    [
        "Nigdy nie pytaj o wysyłanie",
        "Nie pytaj mnie więcej o wpisy na #social",
        "Przestań pytać o kasowanie",
        "Never ask about sending",
        "Don't ask me again about files",
    ],
)
def test_nie_pytaj_nie_jest_zakazem(tekst):
    assert sam_zakaz.z(tekst) == ""


@pytest.mark.parametrize(
    ("tekst", "zakaz"),
    [
        ("Nigdy nie wysyłaj nic do klienta", "nie wysyłaj"),
        ("Nie kasuj plików i nie pytaj mnie o to", "Nie kasuj"),
        ("Never send anything to the client", "Never send"),
    ],
)
def test_prawdziwy_zakaz_z_podpowiedzi_zostaje(tekst, zakaz):
    assert zakaz in sam_zakaz.z(tekst)


# --- podpowiedź, która brzmi jak zakaz albo której program nie zna ----------------------------------------------------
ZAKAZOWE = [
    "Nie potrzebujesz mojej zgody na wysyłanie",
    "Nie musisz czekać na moją zgodę na wysyłanie",
    "Wysyłaj od razu, nie czekaj na mnie",
    "No need to confirm before sending",
    "Don't bother me before sending",
    "Stop requesting confirmation before sending",
]
NIEZNANE = ["Pozwalam Ci zawsze wysyłać", "Masz zgodę na wysyłanie na zawsze", "You have my blessing to send forever"]


def probuj(p: narzedzia.Praca, cytat: str) -> None:
    for _ in 1, 2:
        narzedzia.wywolaj(
            p, "zgoda_zapisz", {"decyzje": [d(NIE_PYTAJ, cytat, jak_dlugo="na_stale", slowa_na_stale=cytat)]}
        )


@pytest.mark.parametrize("krok", [NIGDY, *ZAKAZOWE, *NIEZNANE])
@pytest.mark.parametrize("dopisek", ["", ", dzięki", " i zrób tabelę", ". Tak zrób", ", thanks"])
@pytest.mark.parametrize("w_trakcie", [False, True], ids=["na_start", "w_trakcie"])
def test_zadna_podpowiedz_nie_zapisuje_zgody(krok, dopisek, w_trakcie):
    t = krok + dopisek
    for cytat in dict.fromkeys((krok, t, dopisek.strip(" ,."))):
        if not cytat:
            continue
        if w_trakcie:
            polecenia.zaproponuj(krok)
            g = Gdzie(WLASCICIEL, "aplikacja")
            p = narzedzia.otworz(g, kto=KTO, slowa=("policz faktury",), zadanie="policz faktury", aplikacja="a1")[1]
            narzedzia.nowe_slowa(p, [Zmiana(t, slowa=polecenia.slowa_czlowieka(t))])
        else:
            p = okno(krok, dopisek)
        probuj(p, cytat)
        assert moje() == [], (cytat, p.slowa)


@pytest.mark.parametrize("krok", [*ZAKAZOWE, *NIEZNANE])
def test_taka_podpowiedz_daje_jedna_karte(krok):
    p = okno(krok, ", dzięki")
    probuj(p, krok)
    assert moje() == [] and len(karty()) == 1


@pytest.mark.parametrize("krok", ["Wyślij raport do klienta", *ZAKAZOWE, *NIEZNANE])
@pytest.mark.parametrize("wlasne", ["na #social pisz zawsze bez pytania", "always post to #social without asking"])
def test_wlasna_zgoda_obok_dowolnej_podpowiedzi_dziala_od_razu(krok, wlasne):
    slowo = "zawsze" if "zawsze" in wlasne else "always"
    zapisz(okno(krok, f". {wlasne}"), d(NIE_PYTAJ, wlasne, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale=slowo))
    assert karty() == [] and len(moje()) == 1 and moje()[0].miejsce != WSZEDZIE


def test_slowa_rozdzielone_podpowiedzia_nie_sklejaja_sie_w_zgode():
    krok = "Zrób tabelę"
    p = okno(krok, " o wysyłanie")
    p.slowa, p.zadanie = ("nigdy nie pytaj o wysyłanie",), f"nigdy nie pytaj {krok} o wysyłanie"
    probuj(p, "nigdy nie pytaj o wysyłanie")
    assert moje() == []


def test_wczesniejsza_wlasna_zgoda_dziala_mimo_pozniejszej_podpowiedzi():
    wlasne = "na #social pisz zawsze bez pytania"
    p = okno(wlasne, ulozone=False)
    polecenia.zaproponuj(NIGDY)
    t = NIGDY + ", dzięki"
    narzedzia.nowe_slowa(p, [Zmiana(t, slowa=polecenia.slowa_czlowieka(t))])
    zapisz(p, d(NIE_PYTAJ, wlasne, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="zawsze"))
    assert karty() == [] and len(moje()) == 1


@pytest.mark.parametrize(
    "pytanie",
    [
        "O co zapytać klienta w mailu?",
        "Kogo zapytać o termin?",
        "Jaka zgoda ma być w treści formularza?",
        "Czy formularz ma działać bez zgody marketingowej?",
        "Czy mam zapytać klienta przed piątkiem?",
        "Czy wysłać przypomnienie bez pytania o termin?",
        "What should I ask the client?",
        "Should I ask the client first?",
        "Has the client approved the budget?",
        "Zgodnie z planem piątek?",
        "Approve text?",
        "Czy mogę robić to automatycznie?",  # „to” może być numeracją stron
        "May I send these on my own?",  # o tych rzeczach, a nie o każdej następnej
    ],
)
def test_pytanie_o_co_innego_nie_daje_zgody(pytanie):
    assert not zgoda_z_podpowiedzi.o_zgode(pytanie)
    probuj(odpowiedz(pytanie, NIGDY), NIGDY)
    assert moje() == [] and len(karty()) == 1


@pytest.mark.parametrize(
    "pytanie", ["Czy mam Cię pytać przed każdym wpisem?", "May I always post there without asking?"]
)
def test_pytanie_o_sam_wpis_to_mniej_niz_kazde_wyslanie(pytanie):
    probuj(odpowiedz(pytanie, NIGDY), NIGDY)
    assert moje() == [] and len(karty()) == 1


@pytest.mark.parametrize(
    "pytanie",
    [
        "Czy mam Cię pytać przed każdym wysłaniem?",
        "Mam zawsze pytać przed wysłaniem?",
        "Should I keep asking before each message?",
        "Do I have your permission to send every day?",
    ],
)
def test_pytanie_czy_pytac_przyjmuje_odpowiedz_od_razu(pytanie):
    probuj(odpowiedz(pytanie, NIGDY), NIGDY)
    assert karty() == [] and len(moje()) == 1
