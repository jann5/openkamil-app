"""Pliki między Kamilem a pomocnikiem (openkamil.pomocnicy_pliki)."""

from types import SimpleNamespace

import pytest

from openkamil import komputer, narzedzia, pomocnicy, pomocnicy_pliki, wykonawca
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.providers.events import Event


@pytest.fixture
def praca(tmp_path):
    migruj()
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    (wejscie / "wzor.txt").write_text("wzór od człowieka")
    token, p = narzedzia.otworz(
        Gdzie("wlasciciel", "slack:T1", prywatna=True), kto="slack:T1:U1", wejscie=wejscie, zapis=False
    )
    yield p
    narzedzia.zamknij(token)


class Program:
    obsluguje_system = True

    def __init__(self, robi):
        self.robi = robi
        self.polecenie = ""

    def run(self, acct, req):  # noqa: ARG002
        self.polecenie = req.prompt
        self.req = req
        yield Event("text", text=self.robi(narzedzia._praca(req.mcp_token)) or "gotowe")
        yield Event("done", data={"ok": True})


def pracuj(praca, tmp_path, robi, nr=1):
    pm, ad = pomocnicy.Pomocnik(nr, "Część", "zrób to"), Program(robi)
    wykonawca._pomocnik(
        pm, praca, ad, SimpleNamespace(root=tmp_path), "claude",
        adres="http://127.0.0.1:1/mcp", baza=tmp_path, model=None, wysilek=None, sterowanie=None,
    )  # fmt: skip
    assert not list(tmp_path.glob("pomocnik-*"))
    return pm, ad.polecenie


def test_trudna_czesc_dostaje_wiecej_namyslu_i_czasu_na_tym_samym_modelu(praca, tmp_path):
    ile = {}
    for trudnosc in pomocnicy.TRUDNOSCI:
        pm, ad = pomocnicy.Pomocnik(1, "Część", "zrób to", trudnosc=trudnosc), Program(lambda p: None)
        wykonawca._pomocnik(
            pm, praca, ad, SimpleNamespace(root=tmp_path), "claude",
            adres="http://127.0.0.1:1/mcp", baza=tmp_path, model="wybrany", wysilek="medium", sterowanie=None,
            dostepny=lambda w: w,
        )  # fmt: skip
        assert ad.req.model == "wybrany"
        ile[trudnosc] = (ad.req.effort, ad.req.max_seconds)
    assert [ile[t][0] for t in pomocnicy.TRUDNOSCI] == ["low", "medium", "high"]
    assert ile["trudna"][1] > ile["zwykła"][1] >= 20 * 60


def test_pomocnik_otwiera_wszystko_co_kamil_ma_w_zleceniu(praca, tmp_path):
    """Załącznik człowieka, plik z maila albo z dysku i plik z rozpakowanej paczki."""
    (praca.katalog_wynikow() / "umowa.txt").write_text("kaucja 4200 zł")
    praca.poloz_obok("aneks.txt", b"aneks nr 7")

    def robi(p):
        return " | ".join(narzedzia._uruchom(p, narzedzia._po_nazwie("plik_czytaj", p=p), {"nazwa": n}) for n in
                          ("wzor.txt", "umowa.txt", "aneks.txt"))  # fmt: skip

    pm, polecenie = pracuj(praca, tmp_path, robi)
    assert all(x in pm.wynik for x in ("wzór od człowieka", "kaucja 4200 zł", "aneks nr 7"))
    assert all(x in polecenie for x in ("wzor.txt", "umowa.txt", "aneks.txt"))
    assert not pm.pliki and not pm.zdobyte  # niczego nowego nie przyniósł


def test_poprawiony_plik_wygrywa_z_zalacznikiem(praca, tmp_path):
    (praca.katalog_wynikow() / "wzor.txt").write_text("wersja poprawiona")
    pm, _ = pracuj(praca, tmp_path, lambda p: (p.wejscie / "wzor.txt").read_text())
    assert pm.wynik == "wersja poprawiona"


def test_to_co_pomocnik_zdobyl_ma_potem_kamil(praca, tmp_path):
    """Dwaj pomocnicy biorą z poczty dwie różne „faktura.pdf”: Kamil ma obie i wie, która jest która."""

    def z_poczty(tresc):
        return lambda p: (p.katalog_wynikow() / "faktura.pdf").write_bytes(tresc) and None

    pierwszy, _ = pracuj(praca, tmp_path, z_poczty(b"od Ani"), 1)
    drugi, _ = pracuj(praca, tmp_path, z_poczty(b"od Bartka"), 2)
    trzeci, _ = pracuj(praca, tmp_path, z_poczty(b"od Ani"), 3)
    k = praca.katalog_wynikow()
    assert (k / "faktura.pdf").read_bytes() == b"od Ani" and (k / "faktura-2.pdf").read_bytes() == b"od Bartka"
    assert "faktura-2.pdf (u niego: faktura.pdf)" in drugi.opis() and "nie pobieraj" in drugi.opis()
    assert "u niego" not in pierwszy.opis() and [f.name for f in trzeci.zdobyte] == ["faktura.pdf"]
    assert len(list(k.iterdir())) == 2 and not praca.pliki  # do wątku nic nie idzie samo


def test_plik_pobrany_z_rozmowy_tez_wraca(praca, tmp_path):
    pm, _ = pracuj(praca, tmp_path, lambda p: (p.wejscie / "nagranie.txt").write_text("ze Slacka") and None)
    assert [f.name for f in pm.zdobyte] == ["nagranie.txt"]
    assert (praca.katalog_wynikow() / "nagranie.txt").read_text() == "ze Slacka"


def test_pomocnik_zmienia_kopie_a_oryginal_zostaje(praca, tmp_path):
    from openpyxl import Workbook, load_workbook

    wb = Workbook()
    wb.active.append(["Cena"])
    wb.active.append([10])
    wb.save(praca.katalog_wynikow() / "cennik.xlsx")

    def robi(p):
        wynik, blad = narzedzia.wywolaj(
            p, "narzedzia_wywolaj" if narzedzia._po_nazwie("plik_zmien", p=p).w_katalogu else "plik_zmien",
            {"nazwa": "cennik.xlsx", "zmiany": [{"komorki": "A2", "wartosc": 12}]},
        )  # fmt: skip
        assert not blad, wynik
        return "zmienione"

    pm, _ = pracuj(praca, tmp_path, robi, 4)
    assert pm.wynik == "zmienione"
    k = praca.katalog_wynikow()
    assert load_workbook(k / "cennik.xlsx").active["A2"].value == 10
    assert load_workbook(k / "cennik-4.xlsx").active["A2"].value == 12
    assert "cennik-4.xlsx (u niego: cennik.xlsx)" in pm.opis()


def test_bez_dowiazan_dziala_na_kopiach(praca, tmp_path, monkeypatch):
    def nie(*_):
        raise OSError("inny dysk")

    monkeypatch.setattr(pomocnicy_pliki.os, "link", nie)
    pm, _ = pracuj(praca, tmp_path, lambda p: (p.wejscie / "wzor.txt").read_text())
    assert pm.wynik == "wzór od człowieka" and not pm.zdobyte


def test_ten_sam_plik_u_kamila_i_pomocnika_nie_jest_kopiowany_dwa_razy(praca, tmp_path):
    folder, u_niego = tmp_path / "komputer", tmp_path / "u-niego"
    u_niego.mkdir()
    pomocnicy_pliki.wydaj(praca, u_niego)
    komputer._przygotuj_folder(folder, praca.wejscie)
    cel = folder / komputer.ZALACZNIKI / "wzor.txt"
    przed = cel.stat().st_ino
    komputer._przygotuj_folder(folder, u_niego)
    assert cel.stat().st_ino == przed


def test_dluga_lista_plikow_nie_zapycha_polecenia(tmp_path):
    for i in range(pomocnicy_pliki.MAX_NAZW + 5):
        (tmp_path / f"p{i:03}.txt").write_text("x")
    assert pomocnicy_pliki.nota(tmp_path).endswith("p059.txt i 5 innych]")
