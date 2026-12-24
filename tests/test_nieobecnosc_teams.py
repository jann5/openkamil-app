"""„Co mnie ominęło?” i przekazanie spraw w Teams: z rozmów, które Kamil widział, a wiadomość dokładnie jak na karcie."""

from openkamil import narzedzia, nieobecnosc, szkice
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Miejsce

from .atrapa_teams import ANIA, BARTEK, DM_ANI, KANAL, TENANT, aktywnosc
from .test_teams_rownosc import DM_BARTKA, KTO_ANIA, SPRZEDAZ, ZARZAD, na_kanale, t

__all__ = ["t"]


def praca(rozmowa=DM_ANI, prywatna=True):
    return narzedzia.Praca(
        Gdzie(KTO_ANIA, f"teams:{TENANT}", autor=ANIA, prywatna=prywatna),
        kto=KTO_ANIA,
        miejsce=Miejsce("teams", TENANT, rozmowa, None),
    )


def rozmowy(t):
    b = {"autor": BARTEK, "imie": "Bartek Kowalski"}
    na_kanale(t, "1", "zaczynam wątek")
    na_kanale(t, "2", "Ania Nowak, zatwierdzisz fakturę?", watek="1", **b)
    na_kanale(t, "3", "tu piszę ja", rozmowa=SPRZEDAZ)
    na_kanale(t, "4", "cennik zmieniamy od lutego", rozmowa=SPRZEDAZ, **b)
    na_kanale(t, "5", "TAJNE zarzad", rozmowa=ZARZAD, **b)
    t.wyslij(aktywnosc(t.atrapa, "6", "TAJNE dm", rozmowa=DM_BARTKA, **b))
    t.atrapa.wyslane.clear()


def test_prosba_z_imienia_i_reszta_z_moich_kanalow(t):
    rozmowy(t)
    tekst, blad = narzedzia.wywolaj(praca(), "nieobecnosc_sprawdz", {})
    assert not blad
    prosby, reszta = tekst.split(f"## {nieobecnosc.DECYZJE}")
    assert "zatwierdzisz fakturę" in prosby and "Bartek Kowalski" in prosby
    assert "cennik zmieniamy" in reszta and "TAJNE" not in tekst


def test_na_kanale_tylko_ten_kanal(t):
    rozmowy(t)
    tekst, _ = narzedzia.wywolaj(praca(KANAL, prywatna=False), "nieobecnosc_sprawdz", {})
    assert "zatwierdzisz fakturę" in tekst and "cennik" not in tekst and "rozmowie prywatnej" in tekst


def test_przekazanie_idzie_prywatnie_i_raz(t):
    rozmowy(t)
    p = praca()
    a = {"komu": "Bartek Kowalski", "sprawy": [{"opis": "Zamówić papier"}], "do": "2027-01-08"}
    tekst, blad = narzedzia.wywolaj(p, "zastepstwo_przekaz", a)
    assert not blad and not t.atrapa.wiadomosci(), tekst
    (sz,) = szkice.czekajace(KTO_ANIA)
    assert szkice.zatwierdz(sz.id, KTO_ANIA).ok
    szkice.zatwierdz(sz.id, KTO_ANIA)
    ((rozmowa, w),) = t.atrapa.wiadomosci()
    assert rozmowa == DM_BARTKA and "Ania Nowak prosi Cię o zastępstwo w tych sprawach do 08.01.2027" in w["text"]
