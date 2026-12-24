"""Wklejona umowa i raport na kilkanaście stron nie zatrzymują rozmowy: nic nie jest odrzucane ani gubione po cichu."""

import pytest
from docx import Document
from test_pelna_odpowiedz import odpowiada
from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import dlugie
from openkamil import wykonawca as w

UMOWA = "\n".join(f"§ {i}. Najemca płaci czynsz do {i % 28 + 1}. dnia miesiąca." for i in range(1, 400))


def test_krotka_rozmowa_idzie_bez_zmian():
    assert dlugie.historia([("ty", "hej"), ("kamil", "ok")]) == "[Ty] hej\n[Kamil] ok"


def test_dluga_wiadomosc_zostawia_poczatek_i_koniec():
    t = dlugie.skroc("P" * 500 + "S" * 9000 + "K" * 500, 1200)
    assert t.startswith("P" * 500) and t.endswith("K" * 400) and "znaków: 8800" in t and len(t) < 1300


def test_bardzo_dluga_rozmowa_miesci_sie_a_najnowsze_sa_cale():
    wpisy = [("ty" if i % 2 else "kamil", f"nr {i} " + "x" * 30_000) for i in range(60)]
    t = dlugie.historia(wpisy)
    assert len(t) < dlugie.MAX_HISTORIA + dlugie.MAX_WPISOW * (dlugie.MIN_WPIS + 100)
    linie = t.split("\n[")
    assert "nr 59 " + "x" * 30_000 in linie[-1]  # ostatnia wiadomość cała
    assert t.count("nr ") == dlugie.MAX_WPISOW and "nr 20 " in t and "nr 19 " not in t  # z każdej coś zostało


def test_wklejona_umowa_trafia_do_kamila_w_calosci(srodowisko, monkeypatch):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    polecenia = odpowiada(monkeypatch, u, ["Czynsz jest płatny co miesiąc."])
    assert len(UMOWA) > 8000
    r = c.post("/ai/zlecenie", json={"tekst": f"Streść:\n{UMOWA}"}, headers=H)
    assert r.status_code == 200, r.text
    assert UMOWA in polecenia[0]


def test_po_bardzo_dlugiej_odpowiedzi_rozmowa_idzie_dalej(srodowisko, monkeypatch):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    raport = (
        "# Raport\n\n" + "\n\n".join(f"Akapit {i}: sprzedaż wzrosła." for i in range(1, 900)) + "\n\nWniosek: rośnie."
    )
    polecenia = odpowiada(monkeypatch, u, [raport])
    r = c.post("/ai/zlecenie", json={"tekst": "Napisz raport", "zlecenie": "z-raport"}, headers=H)
    assert r.status_code == 200, r.text
    wynik = r.json()
    assert len(raport) > w.MAX_ODPOWIEDZ and len(wynik["tekst"]) > w.MAX_ODPOWIEDZ
    assert wynik["ok"] and wynik["tekst"].startswith("# Raport")
    polecenia.clear()
    dalej = {
        "tekst": "A teraz krócej",
        "zlecenie": "z-raport",
        "historia": [{"kto": "ty", "tekst": "Napisz raport"}, {"kto": "kamil", "tekst": wynik["tekst"] + "\n\nuwaga"}],
    }
    r = c.post("/ai/zlecenie", json=dalej, headers=H)
    assert r.status_code == 200, r.text
    assert "Akapit 1:" in polecenia[0]


def test_historia_dluzsza_niz_czterdziesci_wiadomosci_nie_jest_odrzucana(srodowisko, monkeypatch):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    polecenia = odpowiada(monkeypatch, u, ["ok"])
    historia = [{"kto": "ty", "tekst": f"wiadomość numer {i}."} for i in range(60)]
    assert c.post("/ai/zlecenie", json={"tekst": "x", "historia": historia}, headers=H).status_code == 200
    assert "numer 59." in polecenia[0] and "numer 19." not in polecenia[0]


class _Praca:
    def __init__(self, folder):
        self.folder = folder

    def katalog_wynikow(self):
        return self.folder


def test_cala_dluga_odpowiedz_jest_w_pliku_word(tmp_path):
    raport = "# Raport\n\n" + "\n\n".join(f"Akapit {i}." for i in range(1, 2000)) + "\n\nWniosek końcowy."
    (plik,) = w._cala_w_pliku(_Praca(tmp_path), raport)
    akapity = [a.text for a in Document(plik).paragraphs]
    assert plik.name == "Cała odpowiedź.docx" and "Raport" in akapity[0] and akapity[-1] == "Wniosek końcowy."
    (drugi,) = w._cala_w_pliku(_Praca(tmp_path), raport)
    assert drugi != plik and plik.exists()  # wcześniejszego pliku nie nadpisujemy


@pytest.mark.parametrize("praca", [None, object()])
def test_bez_miejsca_na_plik_odpowiedz_i_tak_wraca(praca):
    assert w._cala_w_pliku(praca, "x" * 20_000) == ()
