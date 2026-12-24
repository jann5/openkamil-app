"""Zadanie stałe z jednego kliknięcia: przycisk „Rób to w każdy poniedziałek o 9” pod gotową odpowiedzią.

Cała droga na prawdziwej ścieżce Slacka (odpowiedź, przyciski, kliknięcie, zlecenie w trwałej kolejce), a narzędzie
rutyn dostaje to, co dostałoby od wykonawcy. Zmyślone są tylko odpowiedzi modelu i komunikator."""

import json
from unittest.mock import patch

import pytest

from openkamil import co_dalej, narzedzia, pytania, rutyny, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.kanaly import slowa_kart
from openkamil.rutyny import narzedzia_rutyn, slowa
from openkamil.wykonawca import slowa_osoby

from .atrapa_slacka import ANIA, ZESPOL
from .test_kolejka_trwala import kolejka  # noqa: F401  (fixture)
from .test_nastepny_krok import Biuro, gotowe, spokoj
from .test_rozmowa import slack  # noqa: F401  (fixture)

PROSBA = "Przygotuj zestawienie zaległych faktur z folderu Faktury i wyślij je Markowi"
KROK = "Rób to w każdy poniedziałek o 9"
PELNE = "Przygotuj zestawienie zaległych faktur z folderu Faktury i wyślij je Markowi."
ANIA_PELNA = f"slack:{ZESPOL}:{ANIA}"
TYLKO_DO_SIEBIE = [("slack_dm", (ANIA_PELNA,))]  # wynik do własnej rozmowy; nic do Marka


class Rutynowe(Biuro):
    """Praca z kliknięcia woła jedno narzędzie tak, jak zrobiłby to model."""

    def __init__(self, s, k, monkeypatch):
        super().__init__(s, k, monkeypatch)
        self.wywolanie = ("rutyna_zaloz", {"tresc": PELNE, "nazwa": "zaległe faktury"})
        self.narzedzie: list[tuple[str, bool]] = []
        self.prace: list = []

    def _wykonaj(self, z):
        if z.tekst_programu and self.wywolanie:
            _, p = narzedzia.otworz(
                narzedzia.Gdzie(f"slack:{ZESPOL}:{z.zlecajacy}", f"slack:{ZESPOL}", autor=z.zlecajacy),
                kto=f"slack:{ZESPOL}:{z.zlecajacy}",
                miejsce=z.miejsce,
                slowa=slowa_osoby(z),
                zadanie=z.tekst,
            )
            nazwa, argumenty = self.wywolanie
            self.prace.append(p)
            self.narzedzie.append(narzedzia.wywolaj(p, nazwa, argumenty))
        return super()._wykonaj(z)

    def kliknij(self, krok: str, prosba: str = PROSBA) -> str:
        self.model = json.dumps({"dalej": [krok]}, ensure_ascii=False)
        self.pisz("1.1", prosba)
        wiad, guziki = self.pokazane()
        self.model = '{"dalej": []}'
        self.klik(wiad, guziki[0])
        gotowe(2)
        spokoj(self)
        ((wynik, blad),) = self.narzedzie
        assert not blad, wynik
        return wynik


@pytest.fixture
def biuro(slack, kolejka, monkeypatch):  # noqa: F811
    return Rutynowe(slack, kolejka(naraz=1), monkeypatch)


def rutyny_w_bazie() -> list[Rutyna]:
    with sesja() as s:
        return list(s.query(Rutyna).order_by(Rutyna.id))


def slowa_zadania(id_: int) -> str:
    with sesja() as s:
        return slowa(s, id_)


def zgody_ani() -> list[tuple[str, tuple[str, ...]]]:
    return [(z.rodzaj, z.odbiorcy) for z in zgody.lista(ANIA_PELNA)]


def test_klikniecie_zaklada_zadanie_bez_dopytywania_i_bez_zgody(biuro):
    wynik = biuro.kliknij(KROK)
    (r,) = rutyny_w_bazie()
    assert (r.tresc, r.rozmowa, r.prywatna, r.wlasciciel) == (PELNE, "D1", True, ANIA)
    assert "w poniedziałki o 9:00" in wynik
    # Kliknięta propozycja wybiera porę, ale nie jest słowem osoby: przy uruchomieniu nic z niej ani z prośby na raz
    # („wyślij je Markowi”) nie staje się zgodą na cotygodniową wysyłkę.
    assert slowa_zadania(r.id) == "" and zgody_ani() == TYLKO_DO_SIEBIE, zgody_ani()


def test_dwa_klikniecia_to_jedno_zadanie(biuro):
    biuro.model = json.dumps({"dalej": [KROK]}, ensure_ascii=False)
    biuro.pisz("1.1", PROSBA)
    wiad, guziki = biuro.pokazane()
    biuro.model = '{"dalej": []}'
    biuro.klik(wiad, guziki[0])
    biuro.klik(wiad, guziki[0])
    gotowe(2)
    spokoj(biuro)
    assert len(rutyny_w_bazie()) == 1


def test_po_angielsku(biuro):
    biuro.wywolanie = ("rutyna_zaloz", {"tresc": "List overdue invoices from the Invoices folder.", "nazwa": "overdue"})
    wynik = biuro.kliknij("Do this every Monday at 9", "List the overdue invoices in my Invoices folder, please")
    (r,) = rutyny_w_bazie()
    assert "w poniedziałki o 9:00" in wynik and slowa_zadania(r.id) == ""
    assert slowa_kart.po_angielsku_tu(biuro.zlecenia[-1].miejsce, ANIA, "", wszedzie=True)


@pytest.mark.parametrize("tresc", ["", KROK, "rób to w każdy poniedziałek o 9."])
def test_sam_przycisk_to_nie_tresc_zadania(biuro, tresc):
    biuro.wywolanie = ("rutyna_zaloz", {"tresc": tresc, "nazwa": "faktury"})
    biuro.model = json.dumps({"dalej": [KROK]}, ensure_ascii=False)
    biuro.pisz("1.1", PROSBA)
    wiad, guziki = biuro.pokazane()
    biuro.model = '{"dalej": []}'
    biuro.klik(wiad, guziki[0])
    gotowe(2)
    ((wynik, blad),) = biuro.narzedzie
    assert blad and "tresc" in wynik and not rutyny_w_bazie()


@pytest.mark.parametrize("krok", ["Rób to co tydzień", "Powtarzaj to regularnie"])
def test_godzina_z_wczesniejszej_prosby_nie_staje_sie_pora(biuro, krok):
    biuro.model = json.dumps({"dalej": [krok]}, ensure_ascii=False)
    biuro.pisz("1.1", "Zrób agendę na spotkanie w piątek o 15")
    wiad, guziki = biuro.pokazane()
    biuro.model = '{"dalej": []}'
    biuro.klik(wiad, guziki[0])
    gotowe(2)
    spokoj(biuro)
    ((wynik, blad),) = biuro.narzedzie
    assert "15:00" not in wynik and "piątki" not in wynik
    assert blad == (not rutyny_w_bazie()) == (krok == "Powtarzaj to regularnie"), wynik


def praca_po_kliknieciu(biuro, zadanie: str, slowa_: tuple[str, ...], krok: str = KROK):
    """Ta sama rozmowa po kliknięciu `krok`, jak po odpowiedziach na karcie pytań albo po „Gotowe”."""
    biuro.wywolanie = None
    biuro.model = json.dumps({"dalej": [krok]}, ensure_ascii=False)
    biuro.pisz("1.1", PROSBA)
    wiad, guziki = biuro.pokazane()
    biuro.model = '{"dalej": []}'
    biuro.klik(wiad, guziki[0])
    gotowe(2)
    spokoj(biuro)
    _, p = narzedzia.otworz(
        narzedzia.Gdzie(ANIA_PELNA, f"slack:{ZESPOL}"),
        kto=ANIA_PELNA,
        miejsce=biuro.zlecenia[-1].miejsce,
        slowa=slowa_,
        zadanie=zadanie,
    )
    return p


def po_karcie(zadanie: str, godzina: str) -> str:
    return f"{pytania.NAGLOWEK}\n- O której? → {godzina}{pytania.ZLECENIE}{zadanie}"


def test_po_pytaniu_o_godzine_odpowiedz_wygrywa_a_zgody_dalej_nie_ma(biuro):
    p = praca_po_kliknieciu(biuro, po_karcie(KROK, "o 11"), ("o 11", PROSBA))
    wynik, blad = narzedzia.wywolaj(p, "rutyna_zaloz", {"tresc": PELNE, "nazwa": "faktury"})
    assert not blad, wynik
    (r,) = rutyny_w_bazie()
    assert "w poniedziałki o 11:00" in wynik
    assert slowa_zadania(r.id) == "o 11" and zgody_ani() == TYLKO_DO_SIEBIE, zgody_ani()


@pytest.mark.parametrize(
    "slowa_, zadanie",
    [(("Rób to w każdy poniedziałek o 9",), KROK), (("", PROSBA), "Zrób raport w każdy piątek o 8")],
)
def test_tylko_klikniety_przycisk_uchodzi_za_wybor(biuro, slowa_, zadanie):
    # Napisane własnoręcznie to zwykłe słowa osoby; tekst programu, którego nikt nie kliknął, nie mówi o porze.
    p = praca_po_kliknieciu(biuro, zadanie, slowa_)
    _, blad = narzedzia.wywolaj(p, "rutyna_zaloz", {"tresc": PELNE, "nazwa": "faktury"})
    assert blad == (slowa_[0] == "")
    if not blad:
        (r,) = rutyny_w_bazie()
        assert slowa_zadania(r.id) == KROK


def test_klikniecie_nie_daje_zgody_stalej_przy_zmianie(biuro):
    krok = "Wysyłaj to Markowi bez pytania"
    p = praca_po_kliknieciu(biuro, krok, ("", PROSBA), krok)
    with sesja() as s:
        assert not s.query(Rutyna).count()
    _, p0 = narzedzia.otworz(
        narzedzia.Gdzie(ANIA_PELNA, f"slack:{ZESPOL}"),
        kto=ANIA_PELNA,
        miejsce=biuro.zlecenia[-1].miejsce,
        slowa=("Codziennie o 9 rób raport",),
        zadanie="Codziennie o 9 rób raport",
    )
    wynik, blad = narzedzia.wywolaj(p0, "rutyna_zaloz", {"tresc": PELNE, "nazwa": "faktury"})
    assert not blad, wynik
    (r,) = rutyny_w_bazie()
    with patch.object(rutyny, "przywroc_slowa") as przywroc:
        narzedzia_rutyn._zgoda_po_zmianie(p, r.id, r.tresc, None)
    assert not przywroc.called


def test_przyciski_o_stalej_porze_maja_dzien_i_godzine():
    assert "zawsze z dniem i godziną" in co_dalej.PROMPT
