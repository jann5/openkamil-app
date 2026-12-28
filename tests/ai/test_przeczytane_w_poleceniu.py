"""Informacja o źródle zmienionym po odpowiedzi dochodzi do modelu w nowej i we wznowionej sesji (przeczytane.py)."""

import pytest
from test_wykonawca import srodowisko, zaloguj  # noqa: F401

from openkamil import config, narzedzia, przeczytane, pytania, uczenie_koniec
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

NOTA = "\n\n[Zmieniło się od Twojej odpowiedzi: Przegląd 21 stycznia]"


@pytest.mark.parametrize("wznowiona", [False, True])
def test_model_dostaje_informacje_o_zmianie(srodowisko, monkeypatch, tmp_path, wznowiona):  # noqa: F811
    config.ustawienia.cache_clear()
    migruj()
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zadania = []

    def przebieg(ad, acct, req, dostawca):
        zadania.append(req)
        return w.Przebieg(["21 stycznia."], sesja="s1")

    monkeypatch.setattr(w, "_przebieg", przebieg)
    monkeypatch.setattr(narzedzia, "adres_mcp", lambda: "http://127.0.0.1:1/mcp")
    monkeypatch.setattr(przeczytane, "nota", lambda p: NOTA)
    monkeypatch.setattr(uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(w, "_wyciagnij_po_zleceniu", lambda *a: None)
    monkeypatch.setattr(w.pamiec_wyciaganie, "warto", lambda *a: False)
    monkeypatch.setattr(w, "potrzebny_przeglad", lambda *a: False)
    wznowienie = pytania.Wznowienie(dostawca="claude", sesja="s0", katalog=tmp_path / "sesja") if wznowiona else None
    wynik = w.wykonaj_tekst(
        "Przypomnij, kiedy przegląd",
        usluga=u,
        katalog_pracy=d,
        gdzie=Gdzie(autor=1, prywatna=True),
        wznowienie=wznowienie,
    )
    assert wynik.tekst == "21 stycznia."
    assert [z.native_session for z in zadania] == ["s0" if wznowiona else None]
    assert NOTA.strip() in zadania[0].prompt
