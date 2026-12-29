"""Prośba o maile bez podłączonej skrzynki: przycisk „Połącz Gmail / Outlook” pod odpowiedzią, a nie odsyłanie
człowieka do logowania w oknie przeglądarki Kamila. Kamil wymienia Outlooka obok Gmaila."""

import tempfile
import time
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import fake_adapter, new_store

from openkamil import wykonawca, zachowanie
from openkamil.ai import api
from openkamil.ai.api import router, usluga
from openkamil.ai.logowanie import LogowanieAi
from openkamil.poczta import konta, narzedzia_poczty
from openkamil.przegladarka import narzedzia_przegladarki as np

H = {"X-OpenKamil": "1"}


def skrzynka() -> None:
    k = konta.Konto(
        id=konta.nowe_id("biuro@test.local"),
        adres="biuro@test.local",
        nazwa="Biuro",
        imap_host="127.0.0.1",
        imap_port=3143,
        smtp_host="127.0.0.1",
        smtp_port=3025,
        login="biuro",
        tls="brak",
    )
    konta.dodaj(k, "tajne")


@pytest.fixture
def klient():
    store = new_store()
    u = LogowanieAi(store, {p: fake_adapter(p, store) for p in ("claude", "codex", "gemini")})
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usluga] = lambda: u
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 200
    d = store.account("claude", "lokalny", "lokalny").state_dir
    d.mkdir(parents=True, exist_ok=True)
    (d / "zatwierdzone").write_text("1")
    for _ in range(50):
        if c.get("/ai/claude/status").json()["zalogowany"]:
            break
        time.sleep(0.2)
    with tempfile.TemporaryDirectory(prefix="kamil-praca-"):
        yield c
    u.zamknij()


@pytest.mark.parametrize(
    "prosba, odpowiedz, przycisk",
    [
        ("Wyślij maila do klienta z ofertą", "Oferta gotowa. Podłącz skrzynkę, a wyślę ją od razu.", True),
        ("Sprawdź, co pisała księgowa", "Maili nie sprawdzę, bo skrzynka nie jest podłączona.", True),
        ("Email the offer to our client", "The offer is ready. Connect your mailbox and I’ll send it.", True),
        ("What did Ann write?", "I can’t check: your inbox isn’t connected.", True),
        ("Gdzie jest umowa z Zielonym Kątem?", "Nie ma jej w folderze. Poczty nie sprawdziłem: niepodłączona.", True),
        # Człowiek chciał tylko treść: szkic bez przycisków logowania.
        ("Napisz maila do klienta, ale nie wysyłaj", "Szkic:\nDzień dobry, oferta w załączniku.", False),
        ("Napisz maila do klienta, nie wysyłaj", "Nic nie wysłałem, poczta nie jest podłączona. Treść:", False),
        ("Write an email to Ann, don't send it", "Here it is. Nothing was sent, email isn’t connected.", False),
        ("Przygotuj szkic maila do Ani", "Poczta nie jest podłączona, więc to treść do skopiowania.", False),
        ("Napisz maila do klienta", "Dzień dobry,\nproszę o kontakt mailem albo telefonicznie.", False),
        ("Write an email to Ann", "Hi Ann,\nlet’s connect by email next week.", False),
        ("Podsumuj to", "Internet jest już podłączony.", False),
    ],
)
def test_przycisk_polacz_jest_dopiero_gdy_skrzynka_jest_potrzebna(prosba, odpowiedz, przycisk):
    assert api._polacz_poczte(prosba, odpowiedz) is przycisk  # noqa: SLF001


def test_odpowiedz_okna_niesie_przycisk_a_ze_skrzynka_nie(klient, monkeypatch):
    def zlec() -> bool:
        r = klient.post("/ai/zlecenie", json={"tekst": "Wyślij maila do klienta z ofertą"}, headers=H).json()
        assert r["ok"]
        return r["polacz_poczte"]

    assert zlec() is False  # odpowiedź nie mówi nic o skrzynce
    prawdziwe = wykonawca.wykonaj_tekst
    monkeypatch.setattr(
        wykonawca, "wykonaj_tekst", lambda *a, **k: replace(prawdziwe(*a, **k), tekst="Podłącz pocztę, to wyślę.")
    )
    assert zlec() is True
    skrzynka()
    assert zlec() is False


def _gmail_z_outlookiem(*teksty: str) -> None:
    for tekst in teksty:
        for zdanie in tekst.split("\n"):
            if "Gmail" in zdanie:
                assert "Outlook" in zdanie, zdanie


def test_bez_skrzynki_z_przegladarka_szukanie_mowi_jak_czytac_poczte_w_przegladarce(monkeypatch):
    monkeypatch.setattr(zachowanie, "_przegladarka", lambda: True)
    monkeypatch.setattr(np, "wlaczone", lambda: True)
    monkeypatch.setattr(np, "w_aplikacji", lambda: True)
    k = zachowanie.kontekst(narzedzia=True, internet=True, wlasciciel=True)
    assert zachowanie.POCZTA_NA_STRONIE in k and zachowanie.POCZTA_BRAK not in k
    assert "przegladarka_" not in zachowanie.POCZTA_NA_STRONIE
    # Co zrobić bez skrzynki, mówi wynik narzędzia, a nie reguła w prompcie.
    wynik = narzedzia_poczty.szukaj(None, {"od": "Jan"})
    assert "mail.google.com" in wynik and "outlook.office.com" in wynik
    assert "przegladarka_pokaz_czlowiekowi" in wynik and "Połącz pocztę" not in wynik
    assert "nie jest podłączona" not in wynik and "popros_o_mozliwosc" not in wynik
    _gmail_z_outlookiem(zachowanie.PROMPT, k, wynik)


def test_bez_skrzynki_i_bez_przegladarki_szukanie_kieruje_do_przycisku(monkeypatch):
    monkeypatch.setattr(zachowanie, "_przegladarka", lambda: False)
    monkeypatch.setattr(np, "wlaczone", lambda: False)
    k = zachowanie.kontekst(narzedzia=True, internet=True, wlasciciel=True)
    assert zachowanie.POCZTA_BRAK in k and "Połącz Gmail" not in k
    for wynik in (narzedzia_poczty.szukaj(None, {}), narzedzia_poczty.skrzynki(None, {})):
        assert (
            "Połącz pocztę" in wynik
            and "popros_o_mozliwosc" in wynik
            and "do skopiowania" in wynik
            and "przegladarka_" not in wynik
        )
        _gmail_z_outlookiem(zachowanie.PROMPT, k, wynik)


def test_kontekst_ze_skrzynka_kieruje_do_narzedzi_poczty():
    skrzynka()
    k = zachowanie.kontekst(narzedzia=True, wlasciciel=True)
    assert zachowanie.POCZTA_TAK in k and zachowanie.POCZTA_BRAK not in k
    assert zachowanie.POCZTA_TAK not in zachowanie.kontekst(narzedzia=False)
