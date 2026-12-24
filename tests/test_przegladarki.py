"""Lista przeglądarek bez aplikacji: osobne profile, stałe id, nazwy i to, że nic nie zamienia jednej na drugą."""

import json

import pytest

from openkamil import config, komputer
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.okno import BladPrzegladarki
from openkamil.przegladarka.przegladarki import GLOWNA, KOLORY, NAJWIECEJ, Lista, profile_na_dysku


def test_pierwsza_zostaje_na_dotychczasowym_profilu_a_nastepne_maja_wlasne(tmp_path):
    li = Lista(tmp_path)
    assert li.lista() == [{"id": GLOWNA, "nazwa": "Główna", "kolor": "niebieski"}]
    assert li.profil(GLOWNA) == tmp_path / "przegladarka-profil"
    a, b = li.dodaj("Firma A"), li.dodaj("  Firma\tB ", "czerwony")
    assert (a["kolor"], b["nazwa"], b["kolor"]) == ("zielony", "Firma B", "czerwony")
    assert li.profil(a["id"]) == tmp_path / f"przegladarka-profil-{a['id']}" != li.profil(b["id"])
    assert Lista(tmp_path).lista() == li.lista() and (tmp_path / "przegladarki.json").stat().st_mode & 0o777 == 0o600
    assert li.zmien(a["id"], nazwa="Firma A sp. z o.o.")["id"] == a["id"]  # ten sam profil, więc te same logowania


def test_bledy_mowia_co_jest_i_nigdy_nie_podmieniaja_przegladarki(tmp_path):
    li = Lista(tmp_path)
    a = li.dodaj("Firma A")
    for zle in ("../dane", "f" * 32, "", None):
        with pytest.raises(BladPrzegladarki, match="Są: „Główna”, „Firma A”"):
            li.profil(zle)
    for nazwa, tekst in (("firma a", "już jest"), (" ", "podaj nazwę"), ("x" * 41, "najwyżej 40")):
        with pytest.raises(BladPrzegladarki, match=tekst):
            li.dodaj(nazwa)
    with pytest.raises(BladPrzegladarki, match="są: niebieski, "):
        li.dodaj("Firma B", "sraczkowaty")
    with pytest.raises(BladPrzegladarki, match="nie da się usunąć"):
        li.usun(GLOWNA)
    li.profil(a["id"]).mkdir()
    li.usun(a["id"])
    assert len(li.lista()) == 1 and profile_na_dysku(tmp_path) == []
    for i in range(NAJWIECEJ - 1):
        li.dodaj(f"Firma {i}")
    assert {w["kolor"] for w in li.lista()} == set(KOLORY)
    with pytest.raises(BladPrzegladarki, match=f"najwyżej {NAJWIECEJ}"):
        li.dodaj("Jeszcze jedna")


@pytest.mark.parametrize("tresc", ["{zepsute", "[]", '{"przegladarki": 5}'])
def test_uszkodzona_lista_nie_gubi_logowan(tmp_path, tresc):
    a = Lista(tmp_path).dodaj("Firma A")
    (tmp_path / f"przegladarka-profil-{a['id']}").mkdir()
    (tmp_path / "przegladarki.json").write_text(tresc)
    assert [(w["id"], w["nazwa"]) for w in Lista(tmp_path).lista()] == [(GLOWNA, "Główna"), (a["id"], "Odzyskana 1")]


def test_zle_wpisy_w_pliku_sa_pomijane(tmp_path):
    wpisy = [{"id": "../x", "nazwa": "Zła"}, 7, {"id": "a" * 32, "nazwa": "Dobra", "kolor": "brak"}]
    (tmp_path / "przegladarki.json").write_text(json.dumps({"przegladarki": wpisy}))
    assert [(w["id"], w["kolor"]) for w in Lista(tmp_path).lista()] == [(GLOWNA, "niebieski"), ("a" * 32, "niebieski")]


def test_wyczysc_kasuje_profile_i_liste_a_obcych_katalogow_nie_rusza(tmp_path):
    li = Lista(tmp_path)
    for id_ in (GLOWNA, li.dodaj("Firma A")["id"]):
        li.profil(id_).mkdir()
    (tmp_path / "przegladarka-profil-kopia").mkdir()
    li.wyczysc()
    assert [p.name for p in tmp_path.iterdir()] == ["przegladarka-profil-kopia"]


def test_porty_wszystkich_okien_sa_chronione_przed_programami_z_piaskownicy(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    config.ustawienia.cache_clear()
    try:
        for i, id_ in enumerate((GLOWNA, npz.dodaj_przegladarke("Firma A")["id"])):
            npz.profil(id_).mkdir()
            (npz.profil(id_) / "DevToolsActivePort").write_text(f"{50001 + i}\n/devtools/browser/x")
        assert {50001, 50002} <= komputer.chronione()
    finally:
        config.ustawienia.cache_clear()
