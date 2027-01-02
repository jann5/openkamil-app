"""Gemini w Kamilu: praca na koncie właściciela, a każdy kłopot z kontem to proste zdanie z drogą dalej. Program podstawiony,
komunikaty błędów z prawdziwego agy 1.6.4."""

from types import SimpleNamespace

import pytest
from test_copilot_konto import bez_konta_i_po_przerwanym_logowaniu
from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import przerwanie
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.ai import logowanie
from openkamil.jezyk_okna import po_angielsku
from openkamil.providers import accounts


@pytest.fixture
def gemini(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    migruj()
    monkeypatch.setenv("DISPLAY", ":0")  # podstawione agy loguje przez przeglądarkę tylko, gdy widzi ekran
    monkeypatch.setitem(logowanie.DOSTAWCY, "gemini", logowanie.DODATKOWI["gemini"])
    monkeypatch.setattr(logowanie, "Z_LOGOWANIEM", (*logowanie.Z_LOGOWANIEM, "gemini"))
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    return SimpleNamespace(c=c, u=u, d=d)


@pytest.mark.parametrize("windows", [True, False])
def test_na_windowsie_strone_gemini_otwiera_raz_kamil(gemini, monkeypatch, windows):
    """Program nie ma tam drogi do przeglądarki człowieka. Claude i każdy program na Macu otwierają stronę same."""
    monkeypatch.setattr(accounts, "NA_WINDOWS", windows)
    otwarte = []
    monkeypatch.setattr(logowanie, "_otworz_strone", otwarte.append)
    adresy = {
        d: gemini.c.post(f"/ai/{d}/logowanie?przegladarka=lokalna", headers=H).json()["adres"]
        for d in ("gemini", "claude")
    }
    assert otwarte == ([adresy["gemini"]] if windows else [])


def praca(s, tekst="cześć", dostawca="gemini", **reszta):
    return w.wykonaj_tekst(tekst, usluga=s.u, katalog_pracy=s.d, dostawca=dostawca, konto_ai="lokalny", **reszta)


@pytest.mark.parametrize(
    ("tekst", "powod", "slowa"),
    [
        ("GEMINI_LIMIT", przerwanie.LIMIT, ("Skończył się limit planu Gemini.", "Gdy limit się odnowi")),
        (
            "GEMINI_PLAN",
            przerwanie.PLATNOSC,
            ("Gemini odrzucił pracę z powodu planu lub płatności.", "ustawieniach planu Gemini"),
        ),
        ("GEMINI_ODMOWA", przerwanie.PLATNOSC, ("Gemini odrzucił pracę z powodu planu lub płatności.",)),
        ("GEMINI_MODEL", przerwanie.MODEL, ("Gemini nie przyjął", "wybierz inny model")),
        ("GEMINI_WYLOGOWANY", przerwanie.LOGOWANIE, ("Połączenie z kontem Gemini wygasło.", "„Połącz ponownie”")),
        ("GEMINI_POTWIERDZ", przerwanie.LOGOWANIE, ("Połączenie z kontem Gemini wygasło.", "„Połącz ponownie”")),
    ],
)
def test_przerwana_praca_mowi_co_dalej(gemini, tekst, powod, slowa):
    zaloguj(gemini.c, gemini.u, "gemini")
    zaloguj(gemini.c, gemini.u, "claude")
    r = praca(gemini, tekst)
    assert not r.ok and r.przerwanie.powod == powod
    for s in slowa:
        assert s in r.tekst
    ang = po_angielsku(r.tekst)
    assert ang != r.tekst and "Gemini" in ang
    assert praca(gemini, dostawca="claude").ok


def test_bez_konta_i_po_przerwanym_logowaniu_jest_droga_dalej(gemini):
    bez_konta_i_po_przerwanym_logowaniu(gemini, "gemini", "Gemini")
