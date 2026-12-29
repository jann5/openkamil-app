"""Jeden spis propozycji Kamila: czekające i pominięte, z powrotem do każdej. Dane fikcyjne."""

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import narzedzia, propozycje, szkice
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny.pora import CODZIENNIE, JEDNORAZOWO, Pora
from openkamil.szkice import Podglad
from tests.test_pliki_zachowane import okno  # noqa: F401
from tests.test_rutyny import WARSZAWA, swiat  # noqa: F401

pytestmark = pytest.mark.usefixtures("swiat")


def rutyna(nazwa="Raport sprzedaży", pora=None, kto=WLASCICIEL) -> int:
    a = {
        "tresc": f"Przygotuj: {nazwa}.",
        "nazwa": nazwa,
        "kiedy": "codziennie o 9:00",
        "_pora": (pora or Pora(CODZIENNIE, 9, 0)).json(),
        "_kanal": "aplikacja",
        "_zespol": "",
        "_rozmowa": "aplikacja",
        "_prywatna": True,
        "_osoba": kto,
        "_strefa": WARSZAWA,
    }
    p = Podglad(f"Założyć stałe zadanie „{nazwa}”?", "Kiedy: codziennie o 9:00\nCo zrobić: raport")
    return szkice.zapisz(Gdzie(kto), kto, "rutyna_zaproponuj", a, p).id


def numery(kto=WLASCICIEL):
    return tuple([x.id for x in grupa] for grupa in propozycje.lista(kto))


def postarz(id_: int, dni: int):
    with sesja() as s:
        s.get(Szkic, id_).utworzono = datetime.now(UTC) - timedelta(days=dni)


def test_czekajace_i_pominiete_a_ustawione_znikaja():
    a, b, c = rutyna("A"), rutyna("B"), rutyna("C")
    szkice.odrzuc(b, WLASCICIEL)
    postarz(c, 8)  # nikt nie kliknął w ciągu tygodnia
    assert numery() == ([a], [c, b])
    assert szkice.zatwierdz(a, WLASCICIEL).ok
    assert numery() == ([], [c, b])


def test_poprawiona_zdjeta_przez_program_i_zbyt_stara_nie_wracaja():
    a, b, c = rutyna("A"), rutyna("B"), rutyna("C")
    szkice.odrzuc(a, WLASCICIEL, "zmień na 8")
    szkice.wycofaj(b, WLASCICIEL, "jest nowsza")
    postarz(c, 100)
    assert numery() == ([], [])


def test_termin_ktory_minal_nie_wraca():
    wczoraj = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    a = rutyna("A", Pora(JEDNORAZOWO, 9, 0, data=wczoraj))
    szkice.odrzuc(a, WLASCICIEL)
    assert numery() == ([], [])
    with pytest.raises(BladPamieci):
        propozycje.pokaz_znowu(a)


def test_pokazana_znowu_to_nowa_karta_i_dziala_po_kliknieciu():
    a = rutyna()
    szkice.odrzuc(a, WLASCICIEL)
    nowa = propozycje.pokaz_znowu(a)
    assert nowa.id != a and nowa.stan == szkice.CZEKA and nowa.podglad == szkice.szkic(a).podglad
    assert numery() == ([nowa.id], [])  # stara i nowa to ta sama propozycja
    assert propozycje.pokaz_znowu(nowa.id).id == nowa.id  # drugi klik nie robi drugiej karty
    with sesja() as s:
        assert s.query(Rutyna).count() == 0
    assert szkice.zatwierdz(nowa.id, WLASCICIEL).ok
    with sesja() as s:
        assert s.query(Rutyna).count() == 1
    assert numery() == ([], [])


def test_cudzych_nie_widac_i_nie_da_sie_ich_pokazac():
    a = rutyna(kto="slack:T1:U_BOB")
    szkice.odrzuc(a, "slack:T1:U_BOB")
    assert numery() == ([], []) and numery("slack:T1:U_BOB") == ([], [a])
    with pytest.raises(BladPamieci):
        propozycje.pokaz_znowu(a)


def test_okno_pokazuje_liste_i_przywraca(okno):  # noqa: F811
    a, b = rutyna("A"), rutyna("B")
    szkice.odrzuc(b, WLASCICIEL)
    r = okno.get("/ai/propozycje").json()
    assert [x["id"] for x in r["czekaja"]] == [a] and [x["id"] for x in r["pominiete"]] == [b]
    nowa = okno.post(f"/ai/propozycje/{b}/pokaz")
    assert nowa.status_code == 200 and nowa.json()["stan"] == "czeka"
    szkice.zatwierdz(nowa.json()["id"], WLASCICIEL)
    r = okno.post(f"/ai/propozycje/{b}/pokaz")
    assert r.status_code == 409 and "nieaktualna" in r.json()["detail"]


def kamil(p, **a):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": propozycje.NARZEDZIE, "argumenty": a})


def test_kamil_zna_ten_sam_spis_i_pokazuje_karte():
    a = rutyna("Raport")
    szkice.odrzuc(a, WLASCICIEL)
    p = narzedzia.Praca(Gdzie(prywatna=True))
    wynik, blad = kamil(p)
    assert not blad and f"nr {a}," in wynik and "pominięta" in wynik
    wynik, blad = kamil(p, pokaz=a)
    assert not blad and len(p.szkice) == 1 and numery() == (p.szkice, [])
    with sesja() as s:
        assert s.query(Rutyna).count() == 0


def test_na_kanale_nie_ma_spisu():
    rutyna("Raport")
    kanal = narzedzia.Praca(Gdzie(zespol="slack:T1"), miejsce=Miejsce("slack", "T1", "C1", "1"), kto="slack:T1:U1")
    wynik, _ = kamil(kanal)
    assert "niedostępne" in wynik and "Raport" not in wynik
