"""Brak konta AI albo wygasłe logowanie: wykonawca oddaje zlecenie kolejce, a na serwerze podaje polecenie do wpisania."""

from types import SimpleNamespace

import pytest
from test_wykonawca import srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import wykonawca as w
from openkamil.config import ustawienia
from openkamil.przerwanie import BRAK_KONTA, LOGOWANIE
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.sterowanie import Sterowanie

CMD = "docker compose exec kamil openkamil podlacz ai"


@pytest.fixture
def praca(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    f = w.wykonawca(d, bramka=SimpleNamespace(bramka=lambda fn: fn))

    def zrob(tekst="raport", kolejka=True):
        st = Sterowanie(1) if kolejka else None
        zl = Zlecenie(Miejsce("slack", "T1", "D1", "1.0"), "UANIA", tekst, [], True, sterowanie=st)
        return f(zl), st

    return SimpleNamespace(zrob=zrob, c=c, u=u)


def test_bez_konta_zlecenie_z_kolejki_czeka(praca):
    odp, st = praca.zrob()
    assert odp == "" and st.odlozone and st.przerwanie.powod == BRAK_KONTA and not st.przerwanie.ruszyla
    assert "Nie mam połączonego konta AI" in st.przerwanie.tekst("około 9:00")
    assert praca.zrob(kolejka=False)[0] == w.BRAK_KONTA


def test_wygasniecie_w_trakcie_i_kolejne_zlecenie_czekaja(praca):
    zaloguj(praca.c, praca.u, "claude")
    odp, st = praca.zrob("AUTH")
    assert odp == "" and (st.przerwanie.powod, st.przerwanie.konto) == (LOGOWANIE, "Claude")
    # Program dostawcy dalej mówi, że jest zalogowany: każde następne zlecenie pyta dostawcę raz, zamiast wierzyć znakowi.
    odp, st = praca.zrob("AUTH")
    assert odp == "" and st.przerwanie.powod == LOGOWANIE and not st.przerwanie.ruszyla
    assert praca.zrob()[0] == "odpowiedź claude"


def test_na_serwerze_kazda_odpowiedz_podaje_polecenie(praca, monkeypatch):
    monkeypatch.setattr(ustawienia(), "polecenie_ai", CMD)
    assert CMD in praca.zrob(kolejka=False)[0]
    zaloguj(praca.c, praca.u, "claude")
    for _ in range(2):  # wygaśnięcie w trakcie, potem sprawdzenie przed pracą
        odp = str(praca.zrob("AUTH", kolejka=False)[0])
        assert CMD in odp and "aplikacji" not in odp
