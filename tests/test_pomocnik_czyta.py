"""Pomocnik czyta to samo, co zlecenie, które go wysłało: co Kamil obiecuje w opisie narzędzia, naprawdę działa."""

import json

import pytest

from openkamil import config, narzedzia, pomocnicy
from openkamil.__main__ import migruj
from openkamil.pamiec import WLASCICIEL, Gdzie
from tests.test_pomocnicy_pliki import pracuj


@pytest.fixture
def dokumenty(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    monkeypatch.setenv("OPENKAMIL_KOMPUTER", "1")
    config.ustawienia.cache_clear()
    migruj()
    root = tmp_path / "Dokumenty"
    root.mkdir()
    (root / "najem.txt").write_text("czynsz 4200 zł")
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(root)]))
    return root


@pytest.fixture
def zlecenie(dokumenty):
    tokeny = []

    def zlecenie(osoba=WLASCICIEL, **pola):
        token, p = narzedzia.otworz(Gdzie(osoba, "slack:T1", prywatna=True), kto="slack:T1:U1", **pola)
        tokeny.append(token)
        return p

    yield zlecenie
    for t in tokeny:
        narzedzia.zamknij(t)


def do_czytania(p):
    return {n.nazwa for n in narzedzia.NARZEDZIA if n.nazwa in pomocnicy.DLA_POMOCNIKA and n.dostepne(p)}


def test_pomocnik_ma_kazde_narzedzie_do_czytania_ktore_ma_kamil(zlecenie, tmp_path):
    p, jego = zlecenie(), set()
    pracuj(p, tmp_path, lambda x: jego.update(do_czytania(x)))
    assert {"dysk_lista", "dysk_otworz", "kod_uruchom", "plik_czytaj"} <= jego
    assert do_czytania(p) - jego == set()


def test_pomocnik_czyta_plik_z_maca_a_kamil_ma_go_potem_w_zleceniu(zlecenie, dokumenty, tmp_path):
    def robi(p):
        lista = narzedzia.wywolaj(p, "dysk_lista", {"folder": str(dokumenty)})
        tresc = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": str(dokumenty / "najem.txt")})
        assert not lista[1] and not tresc[1], (lista, tresc)
        return f"{lista[0]} | {tresc[0]}"

    p = zlecenie()
    pm, _ = pracuj(p, tmp_path, robi)
    assert "najem.txt" in pm.wynik and "czynsz 4200 zł" in pm.wynik
    assert [f.name for f in pm.zdobyte] == ["najem.txt"] and "4200" in narzedzia.wywolaj(
        p, "plik_czytaj", {"nazwa": "najem.txt"}
    )[0]


def test_pomocnik_niczego_na_dysku_nie_zmienia(zlecenie, dokumenty, tmp_path):
    zmiana = {"akcja": "usun", "plik": str(dokumenty / "najem.txt"), "zgoda_czlowieka": "usuń"}

    def robi(p):
        assert narzedzia.wywolaj(p, "dysk_zmien", zmiana)[1] and narzedzia.wywolaj(p, "dysk_cofnij", {})[1]
        assert not p.szkice

    pracuj(zlecenie(slowa=("usuń",)), tmp_path, robi)
    assert (dokumenty / "najem.txt").exists()


@pytest.mark.parametrize("pola", [{"osoba": "slack:T1:UOBCA"}, {"zapis": False}, {"przeglad": True}])
def test_pomocnik_nie_widzi_dysku_gdy_zlecenie_go_nie_widzi(zlecenie, dokumenty, tmp_path, pola):
    def robi(p):
        assert "dysk_lista" not in do_czytania(p)
        for n, a in (("dysk_lista", {}), ("plik_czytaj", {"nazwa": str(dokumenty / "najem.txt")})):
            wynik, blad = narzedzia.wywolaj(p, n, a)
            assert blad and "4200" not in wynik

    pracuj(zlecenie(**pola), tmp_path, robi)
