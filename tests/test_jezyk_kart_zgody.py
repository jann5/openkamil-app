"""Osoba pisząca po angielsku nie widzi polskich słów z programu, a dopisek o braku karty stoi tylko tam, gdzie trzeba."""

from types import SimpleNamespace

import pytest

from openkamil import obiecana_karta, wykonawca, zgody
from openkamil.jezyk_okna import po_angielsku, przyciski
from openkamil.kanaly.discord_format import na_discorda
from openkamil.kanaly.slack_format import na_slacka


@pytest.mark.parametrize(
    ("pl", "en"),
    [
        ("Napisz „od teraz pytaj mnie” albo „cofnij zgodę nr 3”.", "Napisz “from now on ask me” albo “revoke consent no. 3”."),
        ("Kliknij „Zatwierdź całe zadanie” albo „Tylko ten raz”.", "Kliknij “Approve the whole task” albo “Just this once”."),
        ("Jest też „Nie wiem” i „Zdecyduj sam”.", "Jest też “I don’t know” i “You decide”."),
        ("W aplikacji: „Na co Kamil ma zgodę”.", "W aplikacji: “What Kamil may do”."),
        ("Plik „dokończ umowę.docx” zostaje.", "Plik „dokończ umowę.docx” zostaje."),
        ("Lista „Zatwierdź faktury” zostaje.", "Lista „Zatwierdź faktury” zostaje."),
    ],
)  # fmt: skip
def test_slowa_programu_do_powtorzenia_sa_po_angielsku(pl, en):
    assert przyciski(pl, True) == en
    assert przyciski(pl, False) == pl


def test_slowa_cofniecia_zgody_z_programu_naprawde_cofaja():
    slowa = przyciski("„od teraz pytaj mnie”", True).strip("“”")
    zamiar = zgody.rozpoznaj(slowa)
    assert zamiar is not None and zamiar.intencja == zgody.COFNIJ
    assert zgody.numery_zgod(przyciski("„cofnij zgodę nr 3”", True).strip("“”")) == {3}


@pytest.mark.parametrize("format_", [na_slacka, na_discorda])
@pytest.mark.parametrize(
    ("tekst", "ma_byc"),
    [
        ("Post to #social (#social) at 9.", "Post to #social at 9."),
        ("Najpierw #social (#biuro).", "Najpierw #social (#biuro)."),
        ("Zapis `#a (#a)` zostaje.", "Zapis `#a (#a)` zostaje."),
    ],
)
def test_ten_sam_kanal_raz(format_, tekst, ma_byc):
    assert format_(tekst) == ma_byc


def test_z_numeru_i_nazwy_kanalu_zostaje_wzmianka():
    assert na_slacka("Post in <#C1|social> (#social).") == "Post in <#C1|social>."
    assert na_slacka("Post in <#C1> (#social).") == "Post in <#C1>."
    assert na_slacka("Post in #social (<#C1|social>).") == "Post in <#C1|social>."
    assert na_slacka("Between <#C1> (<#C2>).") == "Between <#C1> (<#C2>)."


def _praca(en=False):
    return SimpleNamespace(zapisal=False, zlecajacy="slack:T1:U1", en=en)


@pytest.fixture(autouse=True)
def bez_kart(monkeypatch):
    monkeypatch.setattr(wykonawca.szkice, "czekajace", lambda _kto: [])


def test_o_dopisku_rozstrzyga_ocena_a_nie_same_slowa():
    pozniej = "Gotowe. Codziennie o 11 każdy wpis najpierw pokażę Ci do zatwierdzenia."
    pytania = []

    def ocena(system, tresc):
        pytania.append((system, tresc))
        return "NIE"

    assert wykonawca.uwaga_o_karcie(pozniej, _praca(), ocena) == ""
    assert pozniej in pytania[0][1] and "dane do oceny" in pytania[0][0]
    assert wykonawca.uwaga_o_karcie("Mail czeka na Twoją zgodę.", _praca(), lambda *_: "TAK") == wykonawca.BEZ_KARTY[0]


def test_bez_slow_o_zgodzie_nikt_o_nic_nie_pyta():
    def ocena(*_):
        raise AssertionError("zbędne pytanie do modelu")

    assert wykonawca.uwaga_o_karcie("Faktura jest zapłacona.", _praca(), ocena) == ""


@pytest.mark.parametrize(
    ("werdykt", "zostaje"),
    [("NIE", False), ("Nie.", False), ("**NIE**", False), ("TAK", True), ("", True), ("Mail czeka.", True)],
)
def test_niejasna_ocena_zostawia_dopisek(werdykt, zostaje):
    assert obiecana_karta.obiecuje(lambda *_: werdykt, "Mail czeka na Twoją zgodę.") is zostaje


def test_awaria_oceny_zostawia_dopisek():
    def ocena(*_):
        raise RuntimeError("limit")

    assert obiecana_karta.obiecuje(ocena, "Mail czeka na Twoją zgodę.")


def test_dopisek_i_zdania_programu_w_jezyku_osoby():
    t = wykonawca.uwaga_o_karcie("The email is waiting for your approval.", _praca(en=True), lambda *_: "TAK")
    assert t == wykonawca.BEZ_KARTY[1]
    for zdanie in (wykonawca.SKROCONA, wykonawca.CALOSC_W_PLIKU):
        assert po_angielsku(zdanie) != zdanie
