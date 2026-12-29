"""Pole tajne w formularzu: hasło trafia wprost do Haseł Kamila, a Kamil dowiaduje się tylko, czy jest zapisane."""

from __future__ import annotations

import json

import pytest

from openkamil import formularz, karty_po_restarcie, pytania, tajne_pole
from openkamil.kanaly import karty_tekstowe, slack_formularz, teams_formularz
from openkamil.pamiec import BladPamieci

from .test_formularz import KTO_ANIA, _formularz_zadaj, czysta_pamiec, nowy  # noqa: F401
from .test_formularz_okna import okno, zlec  # noqa: F401
from .test_kolejka_trwala import kolejka  # noqa: F401
from .test_pytania import WATEK, praca  # noqa: F401

HASLO = {"etykieta": "Login i hasło do eBOK", "rodzaj": "tajne", "strona": "https://www.ebok.pge.pl/logowanie"}
NAZWA = {"etykieta": "Numer umowy"}


@pytest.fixture
def sejf(monkeypatch):
    """Strony, do których jest hasło w Hasłach Kamila na tym komputerze."""
    strony: set[str] = set()
    monkeypatch.setattr(tajne_pole, "zapisane", lambda s: s in strony)
    monkeypatch.setattr(tajne_pole, "_okno", object)
    return strony


@pytest.mark.parametrize(
    ("strona", "cel"),
    [
        ("https://www.ebok.pge.pl/logowanie?x=1", "ebok.pge.pl"),
        ("EBOK.PGE.PL", "ebok.pge.pl"),
        ("https://bank.pl@zly.pl/", "zly.pl"),
        ("https://bаnk.pl", "xn--bnk-6cd.pl"),  # „а” z cyrylicy nie udaje banku
        *(
            (zla, "")
            for zla in ("", None, "eBOK", "localhost", "192.168.1.1", "ebok .pl", "https://[zle", "a" * 300 + ".pl")
        ),
    ],
)
def test_cel_to_prawdziwy_adres_strony(strona, cel):
    assert tajne_pole.cel(strona) == cel


def test_kamil_musi_podac_strone_a_innych_sekretow_tak_nie_zbiera():
    with pytest.raises(pytania.BladPytan, match="strona"):
        formularz.sprawdz_pola([{**HASLO, "strona": "eBOK"}])
    for etykieta in ("PIN", "Klucz API", "Kod z SMS", "Numer karty"):
        with pytest.raises(pytania.BladPytan, match="bezpiecznie"):
            formularz.sprawdz_pola([{**HASLO, "etykieta": etykieta}])
    (p,) = formularz.sprawdz_pola([{**HASLO, "propozycja": "Zima2026!", "na_zewnatrz": False}])
    assert (p.cel, p.propozycja, p.na_zewnatrz) == ("ebok.pge.pl", "", True)


def test_kamil_dostaje_tylko_zapisane_a_nigdy_haslo(sejf):
    a, ruszyl = nowy([HASLO, NAZWA])
    r = formularz.wyslij(a.id, {0: "Zima2026!", 1: "12/2026"}, KTO_ANIA)
    assert not r.ok and 0 in r.bledy and a.stan == pytania.CZEKA  # hasło wysłane w formularzu nie przechodzi
    sejf.add("ebok.pge.pl")
    assert formularz.wyslij(a.id, {1: "12/2026"}, KTO_ANIA).ok
    assert a.odpowiedzi == [pytania.ZAPISANE, "12/2026"]
    assert "przegladarka_zaloguj" in ruszyl[0] and "Zima2026" not in ruszyl[0]


def test_bez_hasla_kamil_robi_reszte_i_nie_prosi_drugi_raz(sejf):
    a, ruszyl = nowy([HASLO, NAZWA])
    assert formularz.wyslij(a.id, {1: "12/2026"}, KTO_ANIA).ok
    assert a.odpowiedzi[0] == pytania.ODMOWA and "Nie proś o nie drugi raz" in ruszyl[0]


def test_samo_haslo_czeka_bez_konca_a_nie_teraz_je_zamyka(sejf):
    a, ruszyl = nowy([HASLO])
    assert a.czeka_bez_konca
    r = formularz.wyslij(a.id, {}, KTO_ANIA)
    assert not r.ok and r.tekst.startswith("Tego hasła nie ma jeszcze")
    assert formularz.zdecyduj_sam(a.id, KTO_ANIA).ok and a.odpowiedzi == [pytania.ODMOWA] and len(ruszyl) == 1


def test_kto_i_gdzie_moze_byc_poproszony_o_haslo(praca, sejf, monkeypatch):  # noqa: F811
    p, _ = praca
    dane = {"tytul": "Faktury z eBOK", "pola": [HASLO]}
    monkeypatch.setattr("openkamil.ekran.narzedzia_ekranu.wlasciciela", lambda _: False)
    tekst, blad = _formularz_zadaj(p, dane)
    assert blad and "należą do właściciela" in tekst
    monkeypatch.setattr("openkamil.ekran.narzedzia_ekranu.wlasciciela", lambda _: True)
    sejf.add("ebok.pge.pl")
    tekst, blad = _formularz_zadaj(p, dane)
    assert blad and "przegladarka_zaloguj" in tekst and p.pytania == []
    sejf.clear()
    tekst, blad = _formularz_zadaj(p, dane)
    assert not blad and len(p.pytania) == 1
    monkeypatch.setattr(tajne_pole, "_okno", lambda: None)
    with pytest.raises(BladPamieci, match="nie ma na tym serwerze"):
        tajne_pole.sprawdz(p, "ebok.pge.pl")


@pytest.mark.parametrize("en", [False, True])
def test_w_komunikatorze_nie_ma_gdzie_wpisac_hasla(sejf, monkeypatch, en):
    monkeypatch.setattr("openkamil.narzedzia._adres", "http://127.0.0.1:47615")
    a, _ = nowy([HASLO, NAZWA], en=en)
    b = slack_formularz.okno(a, "D1", WATEK)["blocks"][1:]
    assert [x["type"] for x in b] == ["section", "input"]
    tekst = b[0]["text"]["text"]
    assert "*EBOK.PGE.PL*" in tekst and "strona=ebok.pge.pl" in tekst
    assert slack_formularz.wartosci(a, {"state": {"values": {}}}) == {0: "", 1: ""}
    teams = json.dumps(teams_formularz.karta(a), ensure_ascii=False)
    assert "EBOK.PGE.PL" in teams and teams.count("Input.") == 1
    karta = karty_tekstowe.karta_pytan(a, "odpowiedz na tę wiadomość")
    assert "EBOK.PGE.PL" in karta.tekst and ("Don’t type the password" if en else "Hasła tu nie wpisuj") in karta.tekst
    assert karta.rzedy[0][0].etykieta == ("You decide" if en else "Zdecyduj sam")
    samo, _ = nowy([HASLO], en=en)
    assert karty_tekstowe.karta_pytan(samo, "x").rzedy[0][0].etykieta == ("Not now" if en else "Nie teraz")


def test_w_oknie_widac_cel_i_czy_haslo_jest_zapisane(okno, sejf, monkeypatch):  # noqa: F811
    c, kamil, _ = okno
    monkeypatch.setattr("openkamil.ekran.narzedzia_ekranu.wlasciciela", lambda _: True)
    kamil.pola = [HASLO]
    (id_,) = zlec(c, "h-1", "pobierz faktury za prąd")["formularze"]
    (pole,) = c.get(f"/ai/formularze/{id_}").json()["pola"]
    assert (pole["cel"], pole["zapisane"]) == ("ebok.pge.pl", False)
    pytania._ankiety.clear()  # noqa: SLF001 - ponowne uruchomienie
    karty_po_restarcie._przywroc_okno()  # noqa: SLF001
    assert pytania.ankieta(id_).pytania[0].cel == "ebok.pge.pl"
    r = c.post(f"/ai/formularze/{id_}", json={"wartosci": {}}).json()
    assert not r["ok"] and r["bledy"][0]["pole"] == 0
    sejf.add("ebok.pge.pl")
    assert c.get(f"/ai/formularze/{id_}").json()["pola"][0]["zapisane"]
    r = c.post(f"/ai/formularze/{id_}", json={"wartosci": {}}).json()
    assert r["ok"] and r["formularz"]["pola"][0]["zapisane"]


def test_brak_hasla_w_przegladarce_prowadzi_do_formularza(praca, monkeypatch):  # noqa: F811
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    monkeypatch.setattr(npz, "_w_innych", lambda p, s: "")
    with pytest.raises(BladPamieci) as e:
        npz._wybierz_wpis(praca, {"strona": "ebok.pge.pl", "wpisy": []}, None)
    assert "formularz_zadaj z polem tajne i stroną ebok.pge.pl" in str(e.value) and "co=haslo" not in str(e.value)
