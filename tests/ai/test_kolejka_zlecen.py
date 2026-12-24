"""Kolejka zleceń na jednym koncie AI i uczciwa odpowiedź, gdy nie ma przycisku zgody."""

import threading
import time

import pytest
from helpers import fake_adapter, new_store

from openkamil import wykonawca as w
from openkamil.ai.logowanie import LogowanieAi


@pytest.fixture
def konto(monkeypatch):
    """Połączone konto Claude na atrapie dostawcy; przebieg zlecenia podmienia test."""
    store = new_store()
    u = LogowanieAi(store, {p: fake_adapter(p, store) for p in ("claude", "codex", "gemini")})
    acct = store.account("claude", "lokalny", "lokalny")
    monkeypatch.setattr(LogowanieAi, "konto_do_pracy", lambda self, d, k: ("claude", self.adaptery["claude"], acct))
    yield u, acct
    u.zamknij()


def czekaj(warunek, s: float = 5) -> None:  # noqa: ANN001
    koniec = time.monotonic() + s
    while not warunek():
        assert time.monotonic() < koniec, "nie doczekałem się"
        time.sleep(0.01)


def test_drugie_zlecenie_czeka_w_kolejce_zamiast_przepadac(monkeypatch, tmp_path, konto):
    u, acct = konto
    u.adaptery["claude"].ustaw_rownolegle(1)  # konto ustawione na jedno zlecenie naraz
    pierwsze_trwa, pusc = threading.Event(), threading.Event()
    kolejnosc: list[str] = []

    def przebieg(ad, a, req, dostawca):  # noqa: ANN001
        tekst = "pierwsze" if "PIERWSZE" in req.prompt else "drugie"
        kolejnosc.append(tekst)
        if tekst == "pierwsze":
            pierwsze_trwa.set()
            pusc.wait(5)
        return w.Przebieg([f"zrobione {tekst}"])

    monkeypatch.setattr(w, "_przebieg", przebieg)
    wyniki: dict[str, str] = {}
    numery: list[int] = []

    def zlec(tekst: str, **kw) -> None:  # noqa: ANN003
        wyniki[tekst] = w.wykonaj_tekst(tekst, usluga=u, katalog_pracy=tmp_path, **kw).tekst

    a = threading.Thread(target=zlec, args=("PIERWSZE",))
    a.start()
    assert pierwsze_trwa.wait(5)
    b = threading.Thread(target=zlec, args=("DRUGIE",), kwargs={"w_kolejce": numery.append})
    b.start()
    czekaj(lambda: numery == [1])
    assert kolejnosc == ["pierwsze"]
    pusc.set()
    a.join(5)
    b.join(5)
    assert kolejnosc == ["pierwsze", "drugie"]
    assert wyniki == {"PIERWSZE": "zrobione pierwsze", "DRUGIE": "zrobione drugie"}
    assert w.KOLEJKA.czeka(acct.root.as_posix()) == 0


def test_dwa_zlecenia_naraz_na_jednym_koncie_a_trzecie_czeka(monkeypatch, tmp_path, konto):
    u, acct = konto
    assert u.adaptery["claude"].miejsca() == 2  # domyślnie dwa zlecenia naraz na konto
    trwa: dict[str, threading.Event] = {t: threading.Event() for t in ("A", "B", "C")}
    pusc = threading.Event()

    def przebieg(ad, a, req, dostawca):  # noqa: ANN001
        tekst = next(t for t in ("A", "B", "C") if f"ZLECENIE-{t}" in req.prompt)
        trwa[tekst].set()
        pusc.wait(5)
        return w.Przebieg([f"zrobione {tekst}"])

    monkeypatch.setattr(w, "_przebieg", przebieg)
    numery: list[int] = []
    watki = [
        threading.Thread(
            target=w.wykonaj_tekst,
            args=(f"ZLECENIE-{t}",),
            kwargs={"usluga": u, "katalog_pracy": tmp_path, "w_kolejce": numery.append},
        )
        for t in ("A", "B", "C")
    ]
    watki[0].start()
    watki[1].start()
    assert trwa["A"].wait(5) and trwa["B"].wait(5)  # oba pracują jednocześnie
    watki[2].start()
    czekaj(lambda: numery == [1])
    assert not trwa["C"].is_set()
    pusc.set()
    for t in watki:
        t.join(5)
    assert trwa["C"].is_set()
    assert w.KOLEJKA.czeka(acct.root.as_posix()) == 0


def test_tekst_o_zgodzie_bez_szkicu_dostaje_uwage(monkeypatch, tmp_path, konto):
    u, _ = konto
    monkeypatch.setattr(w, "_przebieg", lambda *a: w.Przebieg(["Mail do klienta czeka na Twoją zgodę."]))
    wynik = w.wykonaj_tekst("wyślij maila do jan@example.com", usluga=u, katalog_pracy=tmp_path)
    assert wynik.tekst == "Mail do klienta czeka na Twoją zgodę.\n\n" + w.BEZ_KARTY[0]
