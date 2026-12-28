"""Kamil proponuje przypomnienia z terminami: „tak” albo klik ustawia dokładnie to, co stoi na karcie, i nic więcej."""

from datetime import timedelta

import pytest

from openkamil import narzedzia, rutyny, szkice
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rutyny import propozycja_przypomnien as pp
from openkamil.szkice import Podglad
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

# START: śr 16.12.2026, 8:00 w Warszawie
UMOWY = [
    {"kiedy": "2027-03-01 09:00", "tekst": "wypowiedz umowę z Netia do 31.03"},
    {"kiedy": "2027-01-29 09:00", "tekst": "przedłuż najem biura"},
]
SPOTKANIE = [{"kiedy": "2026-12-18 08:30", "tekst": "Marek: czy magazyn odpisał"}]


def okno(slowa: str, rozmowa: str = "z1"):
    _, p = narzedzia.otworz(Gdzie(WLASCICIEL, "aplikacja"), slowa=(slowa,), aplikacja=rozmowa, zlecenie=f"{rozmowa}-1")
    return p


def slack(slowa: str, _rozmowa: str = ""):
    return praca(slowa, rozmowa="C1", watek="5.5")


def zaproponuj(p, lista=UMOWY):
    wynik, blad = wywolaj(p, pp.NAZWA, przypomnienia=lista)
    if (
        "Nic jeszcze nie zrobiono" in wynik
    ):  # „żeby nic nam nie uciekło” brzmi jak zakaz, więc najpierw rozstrzyga model
        assert not wywolaj(p, "zgoda_zapisz", nic=True)[1]
        wynik, blad = wywolaj(p, pp.NAZWA, przypomnienia=lista)
    assert not blad, wynik
    return szkice.szkic(p.szkice[-1]), wynik


def tak(p, **k):
    return wywolaj(p, "szkice_zatwierdz", **{narzedzia.ZGODA: p.slowa[0], **k})


def ustawione():
    return sorted((r["nastepna"], r["tresc"]) for r in rutyny.lista())


@pytest.mark.parametrize("gdzie", [okno, slack])
@pytest.mark.parametrize("droga", ["tak", "klik"])
def test_ustawia_dokladnie_to_co_na_karcie(zegar, gdzie, droga):  # noqa: F811
    p = gdzie("Zrób z tych umów rejestr, żeby nic nam nie uciekło.")
    karta, wynik = zaproponuj(p)
    assert karta.tytul == "Ustawić przypomnienia (2)?" and "nikogo innego" in karta.podglad
    assert karta.podglad.index("przedłuż najem") < karta.podglad.index("wypowiedz umowę")  # od najbliższego
    assert "29.01 o 9:00" in karta.podglad and "1.03 o 9:00" in karta.podglad
    assert rutyny.lista() == [] and "Nic jeszcze nie zostało zrobione" in wynik
    if droga == "tak":
        wynik, blad = tak(gdzie("tak"))
        assert not blad and "Zatwierdzone 1 z 1" in wynik
    else:
        r = szkice.zatwierdz(karta.id, karta.kto)
        assert r.ok and "29.01 o 9:00" in r.tekst
    assert [(k[:16], t) for k, t in ustawione()] == [
        ("2027-01-29T08:00", "przedłuż najem biura"),
        ("2027-03-01T08:00", "wypowiedz umowę z Netia do 31.03"),
    ]
    assert all(r["kanal"] == ("aplikacja" if gdzie is okno else "slack") for r in rutyny.lista())


def test_tak_nie_przechodzi_na_termin_ktorego_czlowiek_nie_widzial(zegar):  # noqa: F811
    p = okno("tak")
    wynik, _ = wywolaj(p, pp.NAZWA, przypomnienia=UMOWY, zgoda_czlowieka="tak")
    assert rutyny.lista() == [], wynik
    narzedzie = next(n for n in narzedzia.NARZEDZIA if n.nazwa == pp.NAZWA)
    assert narzedzia.ZGODA not in narzedzie.schemat()["properties"]


def test_dwie_propozycje_najpierw_pokazuje_co_ustawi(zegar):  # noqa: F811
    zaproponuj(okno("rejestr umów"))
    druga, _ = zaproponuj(okno("a z notatki ze spotkania?"), SPOTKANIE)
    for k in ({}, {"szkice": [druga.id]}):  # model nie wybiera za człowieka
        wynik, _ = tak(okno("tak"), **k)
        assert "Nic nie zostało zatwierdzone" in wynik and "Marek" in wynik and "Netia" in wynik
        assert rutyny.lista() == []
    wynik, blad = tak(okno("tak, te ze spotkania"), szkice=[druga.id])
    assert not blad and [t for _, t in ustawione()] == [SPOTKANIE[0]["tekst"]]


def test_tak_na_przypomnienia_nie_wysyla_maila(zegar):  # noqa: F811
    from openkamil import powtorki

    def mail(rozmowa: str):
        p = okno("przygotuj maila", rozmowa)
        znak = powtorki.znacznik(p.zlecenie, rozmowa, p.aplikacja)
        return szkice.zapisz(p.gdzie, p.zlecajacy, "poczta_wyslij", znak, Podglad("Wysłać maila?", "Do: x@example.com"))

    obcy = mail("z2")
    zaproponuj(okno("rejestr umów"))
    wynik, blad = tak(okno("tak"))  # mail z innej rozmowy czeka dalej
    assert not blad and len(rutyny.lista()) == 2 and szkice.szkic(obcy.id).stan == szkice.CZEKA, wynik
    zaproponuj(okno("a ze spotkania?"), SPOTKANIE)
    tu = mail("z1")
    wynik, _ = tak(okno("tak"))
    assert "Nic nie zostało zatwierdzone" in wynik and szkice.szkic(tu.id).stan == szkice.CZEKA
    assert len(rutyny.lista()) == 2


def test_termin_minal_zanim_czlowiek_sie_zgodzil(zegar):  # noqa: F811
    karta, _ = zaproponuj(okno("rejestr"), [*UMOWY, *SPOTKANIE])
    zegar.zegar.teraz += timedelta(days=3)
    r = szkice.zatwierdz(karta.id, karta.kto)
    assert r.ok and len(rutyny.lista()) == 2
    assert "termin już minął" in r.tekst and "Marek" in r.tekst.split("minął")[1]
    karta, _ = zaproponuj(okno("rejestr"), [{"kiedy": "2026-12-20 09:00", "tekst": "faktura"}])
    zegar.zegar.teraz += timedelta(days=3)
    r = szkice.zatwierdz(karta.id, karta.kto)
    assert not r.ok and "Napisz, kiedy przypomnieć" in r.tekst and len(rutyny.lista()) == 2


@pytest.mark.parametrize(
    ("kiedy", "co"),
    [
        ("29.01", "RRRR-MM-DD"),
        ("2026-12-01 09:00", "już minął"),
        ("2028-05-01 09:00", "dalej niż za rok"),
        ("", "RRRR"),
    ],
)
def test_zly_termin_mowi_co_poprawic(zegar, kiedy, co):  # noqa: F811
    wynik, blad = wywolaj(okno("rejestr"), pp.NAZWA, przypomnienia=[{"kiedy": kiedy, "tekst": "umowa"}])
    assert blad and co in wynik and szkice.czekajace(WLASCICIEL) == []


def test_tak_po_propozycji_w_tekscie_prowadzi_do_karty(zegar):  # noqa: F811
    wynik, blad = wywolaj(okno("tak"), "przypomnienie_ustaw", kiedy="2027-01-29 09:00", tekst="najem")
    assert blad and pp.NAZWA in wynik and "pytania_zadaj" not in wynik
