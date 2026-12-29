"""Projekty z własnym adresem czekają na sieć w piaskownicy Windowsa: narzędzi tam nie ma, a Kamil dostaje inną drogę."""

from types import SimpleNamespace

import pytest

from openkamil import komputer, komputer_windows, narzedzia, projekty
from openkamil.klucz_w_programie import Usluga, Uslugi
from openkamil.pamiec import Gdzie


@pytest.mark.parametrize("system", ["win32", "darwin", "linux"])
def test_narzedzia_projektow_tylko_tam_gdzie_dzialaja(monkeypatch, system):
    monkeypatch.setattr(projekty, "sys", SimpleNamespace(platform=system))
    projektowe = {n.nazwa: n for n in narzedzia.NARZEDZIA if n.nazwa.startswith("projekt_")}
    assert len(projektowe) == 7
    assert {n.wlaczone() for n in projektowe.values()} == {system != "win32"}
    kod = [n for n in narzedzia.NARZEDZIA if n.nazwa in ("kod_zmien", "kod_szukaj")]
    assert len(kod) == 2 and all(n.wlaczone is None for n in kod)


def test_schowane_narzedzie_mowi_o_innej_drodze(monkeypatch):
    monkeypatch.setattr(projekty, "sys", SimpleNamespace(platform="win32"))
    p = narzedzia.Praca(Gdzie("wlasciciel", "slack:T1", autor="U0WL"), kto="slack:T1:U0WL")
    for n in [n for n in narzedzia.NARZEDZIA if n.nazwa.startswith("projekt_")]:
        tekst, blad = narzedzia.wywolaj(p, n.nazwa, {})
        assert blad and "jeden plik HTML" in tekst and "Jak włączyć" not in tekst
    assert not komputer_windows.terminal()


def test_plik_html_ma_dzialac_sam_gdy_nie_ma_projektow(monkeypatch):
    monkeypatch.setattr(projekty, "sys", SimpleNamespace(platform="win32"))
    assert "projekt" not in komputer.ze_strony(" Gdy tak zrobisz, cofnij załącznik: pliki=[].")
    monkeypatch.setattr(projekty, "sys", SimpleNamespace(platform="darwin"))
    assert komputer.ze_strony(" X") == komputer.ZE_STRONY + " X"


@pytest.mark.parametrize("port,poczatek", [(komputer_windows.PORT, ""), (50123, "http://127.0.0.1:50123")])
def test_przekierowanie_uslugi_trafia_do_lacznika_w_piaskownicy(port, poczatek):
    """Na Windowsie port łącznika zna tylko program, więc w odpowiedzi nie może stać nasz zastępczy."""
    u = Usluga("sklep", "Sklep", "https://sklep.pl/api", lambda: ("https://sklep.pl/api", None))
    uslugi = Uslugi([u])
    uslugi.zmienne(port)
    adres = uslugi._tutaj(u, "https://sklep.pl/api", "https://sklep.pl/api/a", "/api/b?c=1")
    assert adres == f"{poczatek}/{uslugi._znak}/sklep/b?c=1"
