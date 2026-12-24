"""Enter, który wysłałby wiadomość z programu na Macu, idzie przez zgodę; w edytorze, wyszukiwarce i arkuszu nie.

Bez prawdziwych programów: rodzaj programu, pole z kursorem i okno podaje atrapa.
"""

# ruff: noqa: F811 (fixtury z test_ekran_wlasciciela przychodzą do testów jako parametry o tej samej nazwie)

import pytest

from openkamil import narzedzia, szkice
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.pamiec import BladPamieci
from tests.test_ekran_wlasciciela import ANIA, _szkic_z, _Wezel, na_macu, system  # noqa: F401


def _program(kategoria, *schematy, rozmowy=False):
    return {"kategoria": kategoria, "schematy": list(schematy), "rozmowy": rozmowy}


SIGNAL = _program("social-networking", "sgnl")
SLACK = _program("business", "slack", rozmowy=True)
MAIL = _program("productivity", "mailto")
TERMINAL = _program("utilities", "ssh")
VSCODE = _program("developer-tools", "vscode")
ARKUSZ = _program("productivity", "vnd.libreoffice.cmis")
PRZEGLADARKA = _program("", "http", "https")


def _ustaw(mac, program, rola="TextArea", nazwa="", przyciski=(), **pole):
    mac.program = program
    mac.pod_klawiatura = {"rola": rola, "nazwa": nazwa, **pole}
    mac.wezly = [_Wezel(i + 1, "Button", n) for i, n in enumerate(przyciski)]


def _enter(mac, p, skrot="enter"):
    mac.skroty = []
    wynik, blad = narzedzia.wywolaj(p, "ekran_klawisz", {"skrot": skrot})
    return wynik, blad


@pytest.mark.parametrize(
    ("program", "rola", "nazwa", "przyciski"),
    [
        (SIGNAL, "TextArea", "Message", ()),
        (SIGNAL, "TextField", "", ()),
        (SIGNAL, "", "", ()),  # program nie mówi, gdzie stoi kursor
        (SLACK, "TextArea", "Message #search-team", ()),
        (PRZEGLADARKA, "TextArea", "Napisz wiadomość", ()),
        (PRZEGLADARKA, "TextArea", "Aa", ("Wyślij",)),
        (_program("business"), "TextArea", "", ("Send message",)),
    ],
)
def test_enter_w_polu_wiadomosci_idzie_przez_karte(na_macu, program, rola, nazwa, przyciski):
    mac, p = na_macu
    _ustaw(mac, program, rola, nazwa, przyciski)
    for skrot in ("enter", "Return", "shift+enter", "ctrl+enter", "ctrl+m"):
        wynik, blad = _enter(mac, p, skrot)
        assert blad and "ekran_zatwierdz_krok z skrot=enter" in wynik and mac.skroty == [], (skrot, wynik)


@pytest.mark.parametrize(
    ("program", "rola", "nazwa", "pole"),
    [
        (SIGNAL, "TextField", "Szukaj", {}),
        (SLACK, "TextField", "", {"podrola": "SearchField"}),
        (ARKUSZ, "Cell", "A6", {}),
        (ARKUSZ, "TextArea", "", {}),
        (TERMINAL, "TextArea", "shell", {}),
        (VSCODE, "TextArea", "Editor content", {}),
        (MAIL, "TextArea", "Message body", {}),
        (PRZEGLADARKA, "TextField", "Address and search bar", {}),
        (PRZEGLADARKA, "TextArea", "", {}),
    ],
)
def test_enter_w_edytorze_terminalu_wyszukiwarce_i_arkuszu_bez_karty(na_macu, program, rola, nazwa, pole):
    mac, p = na_macu
    _ustaw(mac, program, rola, nazwa, **pole)
    wynik, blad = _enter(mac, p)
    assert not blad and mac.skroty == ["enter"], wynik


def test_enter_w_okienku_z_domyslnym_wyslij(na_macu):
    mac, p = na_macu
    _ustaw(mac, MAIL, "TextField", "Temat", domyslny="Wyślij")
    wynik, blad = _enter(mac, p)
    assert blad and "przycisk=„Wyślij”" in wynik and mac.skroty == []
    _ustaw(mac, MAIL, "TextField", "Nazwa", domyslny="OK")
    assert not _enter(mac, p)[1]


def test_tekst_z_nowa_linia_w_rozmowie_wklejony_i_nie_wyslany(na_macu):
    mac, p = na_macu
    _ustaw(mac, SIGNAL, "TextArea", "Message")
    wynik, blad = narzedzia.wywolaj(p, "ekran_wpisz", {"tekst": "Cześć,\r\nbędę o 10\n"})
    assert not blad and "NIE wysłane" in wynik and "ekran_zatwierdz_krok" in wynik, wynik
    assert mac.wklejone == ["Cześć,\nbędę o 10"] and mac.wpisane == [] and mac.skroty == []
    wynik, blad = narzedzia.wywolaj(p, "ekran_wpisz", {"tekst": "Będę o 10\r"})
    assert "NIE wysłane" in wynik and mac.wpisane == ["Będę o 10"] and mac.skroty == []


def test_tekst_z_nowa_linia_w_edytorze_bez_zmian(na_macu):
    mac, p = na_macu
    _ustaw(mac, ARKUSZ, "TextArea")
    wynik, blad = narzedzia.wywolaj(p, "ekran_wpisz", {"tekst": "a\tb\nc\n"})
    assert not blad and "".join(mac.wpisane) == "a\tb\nc\n" and not mac.wklejone, wynik


def test_tab_do_przycisku_wyslij_i_spacja(na_macu):
    mac, p = na_macu
    _ustaw(mac, MAIL, "Button", "Wyślij")
    for tekst in (" ", "\n"):
        wynik, blad = narzedzia.wywolaj(p, "ekran_wpisz", {"tekst": tekst})
        assert blad and "ekran_zatwierdz_krok" in wynik and mac.wpisane == [], wynik
    _ustaw(mac, ARKUSZ, "TextArea")
    pola = iter([{"rola": "TextArea"}, {"rola": "Button", "nazwa": "Wyślij"}])
    mac.fokus = lambda: next(pola)
    wynik, blad = narzedzia.wywolaj(p, "ekran_wpisz", {"tekst": "x\t "})
    assert blad and "ekran_zatwierdz_krok" in wynik and mac.wpisane == ["x", "\t"], wynik


def test_wybor_pliku_bez_okna_nie_pisze_w_rozmowie(na_macu, monkeypatch, tmp_path):
    mac, p = na_macu
    monkeypatch.setattr(ne, "_plik_do_okna", lambda _p, _n: tmp_path / "a.pdf")
    mac.wezly = [_Wezel(1, "Button", "Dołącz"), _Wezel(2, "TextArea", "Wiadomość")]
    wynik, blad = narzedzia.wywolaj(p, "ekran_wybierz_plik", {"plik": "a.pdf"})
    assert blad and "okna wyboru pliku" in wynik and mac.wpisane == mac.skroty == []


def test_po_zgodzie_enter_raz_a_slowa_czlowieka_wystarczaja(na_macu):
    mac, p = na_macu
    sz = _szkic_z(p, "ekran_zatwierdz_krok", aplikacja="Signal", co="wyślę Ani: Będę o 10", komu="Ania", skrot="enter")
    assert mac.skroty == []
    assert szkice.zatwierdz(sz.id, ANIA).ok and mac.skroty == ["enter"]
    mac.skroty = []
    polecenie = "napisz do Ani na Signalu, że będę o 11"
    p.slowa = [polecenie]
    wynik, blad = narzedzia.wywolaj(
        p,
        "ekran_zatwierdz_krok",
        {"aplikacja": "Signal", "co": "wyślę Ani: Będę o 11", "skrot": "enter", "zgoda_czlowieka": polecenie},
    )
    assert not blad and "bez karty" in wynik and mac.skroty == ["enter"], wynik


def test_zgoda_na_cale_zadanie_obejmuje_tylko_wysylanie():
    with pytest.raises(BladPamieci):
        ne._sprawdz_cel(False, "Wyślij")
    assert ne._wysylka({"skrot": "enter", "komu": "Ania"}) and ne._wysylka({"przycisk": "Wyślij", "komu": "Ania"})
    for a in ({"skrot": "enter"}, {"przycisk": "Usuń", "komu": "Ania"}, {"skrot": "cmd+p", "komu": "Ania"}):
        assert not ne._wysylka(a), a
