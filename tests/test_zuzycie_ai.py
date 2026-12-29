"""zuzycie_ai: ile zostało z limitu, kiedy się odnowi, i „dostawca tego nie podał” zamiast domysłu."""

import time

import pytest

from openkamil import narzedzia, ustawienia_osoby
from openkamil.ai import logowanie
from openkamil.config import ustawienia
from tests.test_dawne_rozmowy import OLA, SZEF, aplikacja, baza, ola, telegram  # noqa: F401
from tests.test_ustawienia_w_slacku import Usluga


@pytest.fixture
def konta(baza, monkeypatch, tmp_path):  # noqa: F811
    u = Usluga()
    u.odczyt = [
        {"dostawca": "claude", "konto": "szef@firma.pl", "nazwa": "Claude", "limit": None},
        {"dostawca": "chatgpt", "konto": "moje", "nazwa": "ChatGPT", "limit": None},
    ]
    u.konta = lambda: [{**x, "zalogowany": True} for x in u.odczyt]
    u.limity = lambda: u.odczyt
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    monkeypatch.setattr(ustawienia(), "katalog_danych", tmp_path)
    ustawienia_osoby.zapomnij()
    yield u
    ustawienia_osoby.zapomnij()


def ustaw(u, nr, *okna, odczytano=None, plan=None):
    u.odczyt[nr]["limit"] = {"plan": plan, "okna": list(okna), "odczytano": odczytano or time.time()}


def zuzycie(p):
    tekst, blad = narzedzia.wywolaj(p, "zuzycie_ai", {})
    assert not blad, tekst
    return tekst


def linia(tekst, nazwa):
    return next(x for x in tekst.splitlines() if x.startswith(f"- {nazwa}"))


@pytest.mark.parametrize("p", [aplikacja, telegram])
def test_ile_zostalo_i_kiedy_sie_odnowi(konta, p):
    teraz = time.time()
    ustaw(
        konta,
        0,
        {"nazwa": "5h", "procent": 30, "reset": teraz + 2 * 3600 + 30},
        {"nazwa": "tydzien", "procent": 80, "reset": teraz + 3 * 86400 + 30},
        plan="Max",
    )
    t = zuzycie(p())
    claude = linia(t, "Claude")
    assert "okno 5 godzin: zostało 70% (zużyte 30%)" in claude and "za 2 h" in claude
    assert "tydzień: zostało 20%" in claude and "za 3 dni" in claude and "plan Max" in claude
    assert "nie podał teraz zużycia" in linia(t, "ChatGPT") and "zostało" not in linia(t, "ChatGPT").split("ile")[0]


def test_bez_daty_i_stary_odczyt_sa_nazwane(konta):
    ustaw(konta, 0, {"nazwa": "5h", "procent": 12, "reset": None}, odczytano=time.time() - 7200)
    claude = linia(zuzycie(aplikacja()), "Claude")
    assert "daty odnowienia dostawca nie podał" in claude and "stan z " in claude


def test_przy_innych_nie_ma_nazw_kont(konta):
    konta.odczyt[1] = {"dostawca": "claude", "konto": "drugi@firma.pl", "nazwa": "Claude", "limit": None}
    assert "szef@firma.pl" in zuzycie(telegram())
    przy_innych = zuzycie(telegram(rozmowa="C1", prywatna=False))
    assert "@firma.pl" not in przy_innych and "konto 2" in przy_innych


@pytest.mark.parametrize("p", [lambda: ola(), lambda: telegram(OLA), lambda: telegram(od_innej=f"telegram:B1:{OLA}")])
def test_cudzego_zuzycia_nie_widac(konta, p):
    ustaw(konta, 0, {"nazwa": "5h", "procent": 30, "reset": time.time() + 3600})
    t = zuzycie(p())
    assert "%" not in t and "tylko właściciel" in t


def test_bez_konta_i_model_na_komputerze(konta):
    konta.odczyt[:] = [{"dostawca": "lokalny", "konto": "x", "nazwa": "Ollama", "limit": None}]
    assert "bez limitu" in zuzycie(aplikacja())
    konta.odczyt[:] = []
    ustawienia_osoby.zapomnij()
    assert ustawienia_osoby.BEZ_KONTA in zuzycie(aplikacja())


def test_na_serwerze_bez_kont_mowi_gdzie_to_jest(konta, monkeypatch):
    monkeypatch.setattr(ustawienia(), "polecenie_ai", "atrapa")
    assert "w aplikacji OpenKamil" in zuzycie(aplikacja())
