"""Wyczerpany limit konta AI przed pracą: wykonawca podaje godzinę odnowienia, a zlecenie z kolejki czeka."""

import time
from types import SimpleNamespace

from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import wykonawca as w
from openkamil.providers.events import Event, error_event
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.sterowanie import Sterowanie


def przygotuj(c, u, monkeypatch, limit: str, reset: float):
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    dane = {"wybor": {"dostawca": "claude", "konto": "lokalny"}, "limit": limit}
    assert c.put("/ai/komunikatory/slack", headers=H, json=dane).status_code == 200
    proby = []

    def limit_konta(acct, req):
        proby.append(req.prompt)
        # Claude podaje okna limitu w każdym zadaniu; adapter zapisuje je w openkamil.providers.uzycie.
        w.uzycie.zapisz(acct, [{"nazwa": "5h", "procent": 100, "reset": int(reset)}])
        yield error_event("rate_limit", "limit")

    monkeypatch.setattr(u.adaptery["claude"], "run", limit_konta)
    return proby


def zlecenie(st=None) -> Zlecenie:
    return Zlecenie(Miejsce("slack", "T1", "D1", "1.0"), "UANIA", "raport", [], True, sterowanie=st)


def test_limit_przed_praca_podaje_godzine_odnowienia(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    reset = time.time() + 2 * 3600
    przygotuj(c, u, monkeypatch, "pytaj", reset)
    wynik = w.wykonaj_tekst("raport", usluga=u, katalog_pracy=d)
    assert wynik.limit_przed_praca and wynik.limit_do == int(reset)


def test_zlecenie_z_kolejki_czeka_zamiast_pytac(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    reset = time.time() + 3600
    przygotuj(c, u, monkeypatch, "pytaj", reset)
    f = w.wykonawca(d, bramka=SimpleNamespace(bramka=lambda fn: fn))
    st = Sterowanie(1)
    assert f(zlecenie(st)) == ""  # kolejka sama powie w wątku, kiedy zacznie
    assert st.odlozone and st.odloz_do == int(reset)
    # Bez kolejki (np. stare wywołanie) zostaje pytanie o inne konto jak dawniej.
    assert "Chcesz użyć innego konta?" in f(zlecenie())


def test_wybrane_zatrzymaj_przy_limicie_nie_wraca_samo(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    przygotuj(c, u, monkeypatch, "stop", time.time() + 3600)
    f = w.wykonawca(d, bramka=SimpleNamespace(bramka=lambda fn: fn))
    st = Sterowanie(1)
    assert f(zlecenie(st)) == ""
    assert st.odlozone and st.przerwanie.sama is False  # kolejka daje „Dokończ”, zamiast wracać sama
    assert "kliknij „Dokończ”" in st.przerwanie.tekst(None)


def test_limit_po_rozpoczetej_pracy_odklada_z_opisem_tego_co_zrobione(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    reset = time.time() + 3600
    przygotuj(c, u, monkeypatch, "pytaj", reset)

    def po_akcji(acct, req):
        w.uzycie.zapisz(acct, [{"nazwa": "5h", "procent": 100, "reset": int(reset)}])
        yield Event("session", data={"session_id": "s1"}, session_id="s1")
        yield Event("text", text="Sprawdzę foldery z umowami.")
        yield Event("tool_call", tool="plik")
        yield error_event("rate_limit", "limit")

    monkeypatch.setattr(u.adaptery["claude"], "run", po_akcji)
    st = Sterowanie(1)
    assert w.wykonawca(d, bramka=SimpleNamespace(bramka=lambda fn: fn))(zlecenie(st)) == ""
    p = st.przerwanie
    assert st.odloz_do == int(reset) and p.ruszyla
    assert p.etap == "Sprawdzę foldery z umowami." and p.czesc == ""  # zapowiedź to etap, nie odpowiedź
    assert p.wznowienie.sesja == "s1"
