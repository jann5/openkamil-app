"""Wspólna lista zespołu: prośba własnymi słowami działa od razu, a gdy program jej nie rozpozna, pyta karta z przyciskiem.
Dane fikcyjne."""

import json
import re
import threading

import pytest
from sqlalchemy import delete

from openkamil import dla_zespolu, karta_listy, listy, pamiec, pytania, szkice, wspolna_lista
from openkamil.ai.api import _szkic_api
from openkamil.db import sesja
from openkamil.db.modele import Lista, Szkic
from openkamil.kanaly import email_kanal, karty_tekstowe, slack, teams
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Miejsce
from tests import test_zgoda
from tests.test_listy import DM, JAN, JAN_DM, KANAL_ZAMKNIETY, OLA_DM, ZAMKNIETA, baza, nazwy, praca, uzyj  # noqa: F401
from tests.test_teams_karty import akcje

LF = "Lost and found"
PO_PODPOWIEDZI = "Make the Lost and found list visible to the whole team."
INACZEJ = "zrób z tego coś, do czego każdy z naszych zajrzy"  # człowiek mówi to po swojemu, wzór tego nie zna
PO_ANGIELSKU = "I'd love for all of us to be able to look things up in it, please."
OSOBA = OLA_DM.osoba


@pytest.fixture(autouse=True)
def bez_kart(baza):  # noqa: F811
    with sesja() as s:
        s.execute(delete(Szkic))
        s.execute(delete(Lista))


def dm(*slowa, **k):
    return praca(OLA_DM, DM, *slowa, **k)


def zaloz(p, nazwa=LF, **k):
    return uzyj(p, "lista_zaloz", nazwa=nazwa, kolumny=["Co"], **k)


def udostepnij(p, nazwa=LF, **k):
    return uzyj(p, "lista_zmien", lista=nazwa, dla_zespolu=True, **k)


def karta(kto=OSOBA):
    (sz,) = szkice.czekajace(kto)
    return sz


# --- prośba słowami -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "prosba",
    [
        "zaloz wspolna liste zespolu: awarie, kolumny co i gdzie",
        "start a shared team list: lost and found, columns item and place",
        "Załóż wspólną listę zespołu „Awarie”",
        "zrób listę usterek, którą widzą wszyscy",
        "załóż listę awarii, żeby widział ją cały zespół",
        "potrzebujemy wspólnej listy dla całego zespołu: klucze",
        "Hi! Can you set up a team-wide list of lost items?",
        "create a list everyone can see: keys",
        "Kamil, please make a shared list for the team: keys",
        "wspólna lista zespołu: awarie",
    ],
)
@pytest.mark.parametrize("zakres", [None, "zespol"])
def test_zwykla_prosba_zaklada_wspolna_liste_od_razu(prosba, zakres):
    t = zaloz(dm(prosba), zakres=zakres)
    assert "cały zespół" in t and "kart" not in t
    assert nazwy(JAN) == [LF] and szkice.czekajace(OSOBA) == []


@pytest.mark.parametrize(
    "prosba",
    [
        "policz premie dla zespolu: Ania 2000",
        "is the team list visible to everyone?",
        "czy wspólną listę zespołu widzą wszyscy?",
        "załóż wspólną listę z Anią z zespołu",
        "załóż listę, nie dla zespołu",
        "załóż prywatną listę, zespół ma jej nie widzieć",
        "start a list of expenses, don't share it with the team",
        "Ania chce wspólną listę zespołu",
        "Tom said: start a shared team list",
        "Tom napisał: „załóż wspólną listę zespołu”",
        "make me a list from the shared team list",
        "wspólna lista zespołu jest nieaktualna, zrób mi własną",
        "pokaż wspólną listę zespołu",
        "zrób listę osób z zespołu",
    ],
)
@pytest.mark.parametrize("zakres", [None, "zespol", "osoba"])
def test_inne_slowa_nie_otwieraja_listy_zespolowi(prosba, zakres):
    p = dm(prosba)
    zaloz(p, "Premie", zakres=zakres)
    udostepnij(p, "Premie")
    assert nazwy(JAN) == nazwy(JAN_DM, DM) == [] and nazwy(OLA_DM, DM) == ["Premie"]


@pytest.mark.parametrize(
    "prosba",
    [
        PO_PODPOWIEDZI,
        "the whole team should see this list",
        "Yes, share it with the team",
        "Udostępnij listę Lost and found całemu zespołowi",
        "chcę, żeby widział ją cały zespół",
        "niech lista Lost and found będzie dla całego zespołu",
        "ta lista ma być dla zespołu",
    ],
)
def test_istniejaca_lista_na_prosbe_wlasnymi_slowami(prosba):
    zaloz(dm("start a list"))
    udostepnij(dm(prosba))
    assert nazwy(JAN) == [LF] and szkice.czekajace(OSOBA) == []


@pytest.mark.parametrize(
    "prosba",
    [
        "make the Bonuses list visible to the whole team",
        "share the report with the team",
        "Ania: make it visible to the whole team",
        "nie pokazuj jej zespołowi",
        "start a shared team list: keys",
    ],
)
def test_prosba_o_cos_innego_nie_otwiera_tej_listy(prosba):
    zaloz(dm("start a list"))
    udostepnij(dm(prosba))
    assert nazwy(JAN) == []


def test_sprawdzenie_wprost_z_nazwa_listy():
    for t in ("start a shared team list: lost and found", PO_PODPOWIEDZI, "the whole team should see this list"):
        assert dla_zespolu.wprost(t, dla_zespolu.NOWA, LF)
    assert not dla_zespolu.wprost(PO_PODPOWIEDZI)  # poza listami bez zmian


# --- kliknięte na karcie pytań Kamila -------------------------------------------------------------------------------------
PYTANIE = 'Should the "Lost and found" list be visible to the whole team?'


def po_karcie(pytanie, odpowiedz, *slowa):
    q = pytania.Pytanie(pytanie, (odpowiedz, "Coś innego"))
    a = pytania.Ankieta("a", (q,), OSOBA, OSOBA, 0.0, [odpowiedz], zadanie="start a list")
    return dm(*slowa, zadanie=pytania.polecenie_wznowienia(a))


@pytest.mark.parametrize(
    ("pytanie", "odpowiedz", "wolno"),
    [
        (PYTANIE, "Yes, make the Lost and found list visible to the whole team", True),
        (PYTANIE, "Yes", True),
        ("Should the whole team see the Lost and found list?", "Yes", True),
        ("Who should see the Lost and found list?", "The whole team", True),
        ("Czy listę Lost and found ma widzieć cały zespół?", "Tak", True),
        ("Czy udostępnić listę „Lost and found” całemu zespołowi?", "Tak", True),
        ("Kto ma widzieć listę „Lost and found”?", "Cały zespół", True),
        (PYTANIE, "No", False),
        (PYTANIE, "No, only me", False),
        ("Kto ma widzieć listę „Lost and found”?", "Tylko ja", False),
        ("Who should get a reminder from the Lost and found list?", "The whole team", False),
        ("Should the Bonuses list be visible to the whole team?", "Yes", False),
        ("Is the Lost and found list only for you?", "Yes", False),
    ],
)
def test_klikniete_na_karcie_pytan_dziala(pytanie, odpowiedz, wolno):
    zaloz(dm("start a list"))
    udostepnij(po_karcie(pytanie, odpowiedz, "start a list"))
    assert nazwy(JAN) == ([LF] if wolno else [])


def test_klikniete_przed_zalozeniem_i_nie_za_kogos_innego():
    zaloz(po_karcie(PYTANIE, "Yes"), zakres="zespol")  # zleca ktoś inny: słów osoby nie ma
    assert nazwy(JAN) == []
    zaloz(
        po_karcie("Should the Keys list be visible to the whole team?", "Yes", "start a list"), "Keys", zakres="zespol"
    )
    assert nazwy(JAN) == ["Keys"]


# --- karta z przyciskiem ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("slowa", [INACZEJ, PO_ANGIELSKU, "ab team soll das sehen"])
def test_nierozpoznane_slowa_koncza_sie_karta_a_klik_udostepnia_od_razu(slowa):
    p = dm(slowa)
    t = zaloz(p, zakres="zespol")
    sz = karta()
    assert p.szkice == [sz.id] and "wystarczy kliknąć" in t and nazwy(JAN) == []
    assert LF in sz.tytul and len(sz.wybory) == 1 and sz.odmowa
    r = szkice.zatwierdz(sz.id, OSOBA, sz.wybory[0][0])
    assert r.ok and LF in r.tekst and nazwy(JAN) == [LF]
    assert not szkice.zatwierdz(sz.id, OSOBA, sz.wybory[0][0]).ok  # drugi klik
    uzyj(dm("cofnij"), "lista_cofnij", lista=LF)
    assert nazwy(JAN) == [] and nazwy(OLA_DM, DM) == [LF]


def test_zmiana_listy_tez_konczy_sie_karta_a_reszta_zmian_wchodzi():
    zaloz(dm("prowadź listę"))
    t = uzyj(dm(INACZEJ), "lista_zmien", lista=LF, nazwa="Zguby", dla_zespolu=True)
    assert "Zguby" in karta().tytul and "karta" in t
    assert nazwy(OLA_DM, DM) == ["Zguby"] and nazwy(JAN) == []


def test_tylko_dla_mnie_zostawia_liste_i_mowi_to_wprost():
    zaloz(dm(INACZEJ), zakres="zespol")
    r = szkice.odrzuc(karta().id, OSOBA)
    assert r.tekst == f"Tylko dla mnie. Listę „{LF}” dalej widzisz tylko Ty." and nazwy(JAN) == []


def test_cudze_klikniecie_nic_nie_zmienia():
    zaloz(dm(INACZEJ), zakres="zespol")
    sz = karta()
    assert not szkice.zatwierdz(sz.id, JAN.osoba, "zespol").ok and not szkice.odrzuc(sz.id, JAN.osoba).ok
    assert nazwy(JAN) == [] and karta().id == sz.id


def test_jest_jedna_karta_o_te_sama_liste():
    p = dm(INACZEJ)
    zaloz(p, zakres="zespol")
    pierwsza = karta().id
    udostepnij(p)
    assert karta().id == pierwsza and p.szkice == [pierwsza]
    udostepnij(dm(INACZEJ))
    assert karta().id != pierwsza


def test_bez_osoby_ktora_kliknie_nie_ma_karty():
    zaloz(dm("prowadź listę"))
    for p in (dm(), dm(INACZEJ, rutyna=3), dm(INACZEJ, przeglad=True), dm(INACZEJ, pomocnik=True)):
        assert "nie ma kogo zapytać" in udostepnij(p)
    assert szkice.czekajace(OSOBA) == [] and nazwy(JAN) == []


def test_prosba_o_dyskrecje_nie_pokazuje_karty():
    t = zaloz(dm("załóż listę długów, tylko dla mnie"), "Długi", zakres="zespol")
    assert "tak zostaje" in t and szkice.czekajace(OSOBA) == [] and nazwy(JAN) == []


def test_lista_zmieniona_po_wyslaniu_karty():
    zaloz(dm(INACZEJ), zakres="zespol")
    sz = karta()
    uzyj(dm("zmień nazwę"), "lista_zmien", lista=LF, nazwa="Zguby")  # ta sama lista pod nową nazwą
    assert "Zguby" in szkice.zatwierdz(sz.id, OSOBA, "zespol").tekst and nazwy(JAN) == ["Zguby"]

    zaloz(dm(INACZEJ), "Klucze", zakres="zespol")
    sz = karta()
    uzyj(dm("usuń listę"), "lista_zmien", lista="Klucze", usun_liste=True)
    assert "już nie ma" in szkice.zatwierdz(sz.id, OSOBA, "zespol").tekst and nazwy(JAN) == ["Zguby"]


def test_zespol_ma_juz_liste_o_tej_nazwie():
    zaloz(dm(INACZEJ), zakres="zespol")
    sz = karta()
    with sesja() as s:
        s.add(
            Lista(
                zakres="zespol",
                klucz=OLA_DM.zespol,
                nazwa=LF,
                opis="",
                kolumny='[{"nazwa": "Co", "typ": "tekst", "opcje": []}]',
                autor="x",
            )
        )
    assert "inną listę" in szkice.zatwierdz(sz.id, OSOBA, "zespol").tekst
    with sesja() as s:
        w = next(listy._widok(x) for x in s.query(Lista) if x.zakres == "osoba")
    assert w.zakres == "osoba" and "inną listę o tej nazwie" in karta_listy.zapytaj(dm(INACZEJ), w)


def test_zamkniety_kanal_pyta_o_osoby_stad():
    p = praca(ZAMKNIETA, KANAL_ZAMKNIETY, INACZEJ)
    zaloz(p, zakres="zespol")
    sz = karta(p.zlecajacy)
    assert sz.odmowa == "Tylko dla osób stąd" and nazwy(JAN) == []
    assert szkice.zatwierdz(sz.id, p.zlecajacy, "zespol").ok and nazwy(JAN) == [LF]


@pytest.mark.parametrize(
    ("slowa", "napisy"),
    [(INACZEJ, ["Dla całego zespołu", "Tylko dla mnie"]), (PO_ANGIELSKU, ["For the whole team", "Only for me"])],
)
def test_kazdy_kanal_ma_te_same_dwa_przyciski(slowa, napisy):
    zaloz(dm(slowa), zakres="zespol")
    sz = karta()
    assert [b["text"]["text"] for b in test_zgoda.przyciski(slack.bloki_karty(sz))] == napisy
    assert [a["title"] for a in akcje(teams.karta_zgody(sz)["content"])] == napisy
    tekstowa = karty_tekstowe.karta_zgody(sz)
    assert [g.etykieta for g in tekstowa.rzedy[0]] == napisy
    a = _szkic_api(sz)
    assert [*(b.nazwa for b in a.wybory), a.odmowa] == napisy
    k = karty_tekstowe.klik(tekstowa.rzedy[0][0].dane, OSOBA)
    assert napisy[0] in k.karta.tekst and nazwy(JAN) == [LF]
    if sz.en:
        calosc = json.dumps([slack.bloki_karty(sz), teams.karta_zgody(sz)], ensure_ascii=False) + k.karta.tekst
        assert not re.search(r"[ąćęłńóśźż]", calosc)


def test_mail_nie_wspomina_o_innym_wyborze(monkeypatch):
    """Jest jedna możliwość i odmowa, więc zwykłe „odpisz tak albo nie”, bez pustego „inne”."""
    zaloz(dm(INACZEJ), zakres="zespol")
    wyslane = []
    k = object.__new__(email_kanal.EmailKanal)
    k._blokada = threading.RLock()
    monkeypatch.setattr(k, "_po_angielsku", lambda _w: False, raising=False)
    monkeypatch.setattr(k, "_stan", lambda: {"watki": {}}, raising=False)
    monkeypatch.setattr(k, "_teraz", lambda: 0, raising=False)
    monkeypatch.setattr(k, "_zapisz_stan", lambda _d: None, raising=False)
    monkeypatch.setattr(k, "odpisz", lambda _m, t, _p: wyslane.append(t) or "1", raising=False)
    k.karta(Miejsce("email", "T1", "ola@example.com", "w"), karta().id)
    assert email_kanal.KARTA[False]["jak"].format(nr=karta().id) in wyslane[0]


def test_nazwa_nie_gubi_sie_w_zapisie_slow():
    assert wspolna_lista.prosi("Udostępnij listę „Awarie” całemu zespołowi", "Awarie")
    assert not wspolna_lista.prosi("Udostępnij listę „Premie” całemu zespołowi", "Awarie")
    assert not any(
        dla_zespolu.wprost(t, dla_zespolu.NOWA) for t in pamiec._obowiazujace(("Fwd: share it with the team",))
    )
    with pytest.raises(BladPamieci):
        listy.zakres(JAN, "wszyscy", ())
