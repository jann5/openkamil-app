"""Na kanale liczy się język bieżącej wiadomości i wątku, a Kamil mówi o przyciskach tak, jak widzi je człowiek."""

import asyncio
from types import SimpleNamespace

import pytest

from openkamil import config, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.jezyk import nie_ten_jezyk, pisze_po_angielsku
from openkamil.jezyk_okna import dwa, przyciski
from openkamil.kanaly import slowa_kart
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.szkice import Podglad

PO_POLSKU = "przygotuj proszę wpis na kanał o jutrzejszej dostawie"
PO_ANGIELSKU = "please write a post for the team that we close at 10"


@pytest.fixture
def popraw(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    noty = []
    monkeypatch.setattr(Rozmowa, "wznow", lambda _s, _m, _kto, nota, *_a, **_k: noty.append(nota))

    def popraw(uwaga, *wczesniej, prywatna=False):
        """Uwaga z karty w wątku „t”; `wczesniej` to (wątek, słowa osoby) od najstarszej wiadomości."""
        with sesja() as s:
            for i, (watek, tekst) in enumerate(wczesniej):
                z = Zdarzenie("slack", "T1", "C1", watek, Rodzaj.WIADOMOSC, f"{len(noty)}.{i}", "UANIA", tekst)
                assert dziennik.dopisz(s, z, watek)
            s.commit()
        Rozmowa(SimpleNamespace(nazwa="slack")).popraw(Miejsce("slack", "T1", "C1", "t"), "UANIA", "x", uwaga, prywatna)
        return noty[-1].split(" „")[0]

    return popraw


EN, PL = "I’m changing the draft based on your note:", "Poprawiam szkic według uwagi:"


@pytest.mark.parametrize(
    ("uwaga", "wczesniej", "nota"),
    [
        ("make it 11", [("inny", PO_POLSKU)] * 6, EN),  # cały kanał po polsku, ta uwaga po angielsku
        ("11 am", [("t", PO_ANGIELSKU), *[("inny", PO_POLSKU)] * 6], EN),  # uwaga nie zdradza: rozstrzyga wątek
        ("11 am", [("t", PO_POLSKU), ("t", PO_ANGIELSKU)], EN),  # w wątku najnowsza wiadomość, nie większość
        ("zmień na 11, proszę", [("t", PO_ANGIELSKU)] * 6, PL),
        ("11", [("t", PO_POLSKU), *[("inny", PO_ANGIELSKU)] * 6], PL),
        ("11", [], PL),
    ],
)
def test_nota_na_kanale_w_jezyku_uwagi_i_watku(popraw, uwaga, wczesniej, nota):
    assert popraw(uwaga, *wczesniej) == nota


def test_w_prywatnej_liczy_sie_cala_rozmowa(popraw):
    """W rozmowie prywatnej każda wiadomość zaczyna swój wątek."""
    assert popraw("11", ("inny", PO_ANGIELSKU), prywatna=True) == EN


def test_najnowsza_wiadomosc_ktora_zdradza_jezyk():
    assert pisze_po_angielsku(["ok", "make it 11 please", PO_POLSKU, PO_POLSKU])
    assert not pisze_po_angielsku(["ok", PO_POLSKU, PO_ANGIELSKU, PO_ANGIELSKU])
    assert not pisze_po_angielsku(["ok", None]) and not pisze_po_angielsku([])


def test_nazwy_przyciskow_jak_na_karcie():
    pl = "Napisz „Zatwierdź”, pod spodem są Zatwierdź / Odrzuć / Popraw. Popraw plik i zapisz."
    assert przyciski(pl, False) == pl
    assert przyciski(pl, True) == ("Napisz “Approve”, pod spodem są Approve / Reject / Change. Popraw plik i zapisz.")


@pytest.fixture
def probne(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    n = narzedzia.Narzedzie(
        "probne_kanal",
        "Człowiek zatwierdza „Zatwierdź” albo „Popraw”.",
        parametry={"co": ("string", True, "co")},
        wykonaj=lambda _p, a: a["co"],
        podglad=lambda _p, a: Podglad(dwa("Napisać na kanale {} w Slacku", "#social"), a["co"]),
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, n])
    monkeypatch.setattr(narzedzia, "pokaz_wynik_na_karcie", lambda *_: None)

    def zrob(slowa, co, nr, **pola):
        kto = "slack:T1:UANIA"
        p = narzedzia.Praca(
            Gdzie(kto, "slack:T1", autor="UANIA"), kto=kto, miejsce=Miejsce("slack", "T1", "C1", "t"), slowa=(slowa,)
        )
        p.zlecenie = nr
        wynik, blad = narzedzia.wywolaj(p, "probne_kanal", {"co": co, **pola})
        assert not blad, wynik
        return p, wynik

    return zrob


def test_angielska_karta_ma_jeden_tytul_i_jedne_nazwy_przyciskow(probne):
    p, wynik = probne(PO_ANGIELSKU, "10", "z1")
    (stara,) = p.szkice
    assert "Write in the Slack channel #social" in wynik and "Approve / Reject / Change" in wynik
    assert not any(x in wynik for x in ("Napisać", "Zatwierdź", "Popraw"))

    p2, _ = probne("make it 11", "11", "z2", zamiast=stara)
    odpowiedz = szkice.zatwierdz(stara, "slack:T1:UANIA").tekst
    po = slowa_kart.po_decyzji(szkice.szkic(stara))
    for tekst in (str(odpowiedz), po.reszta):
        assert f"draft no. {p2.szkice[0]}" in tekst and "Write in the Slack channel #social" in tekst
        assert "Napisać" not in tekst


def test_polska_karta_bez_zmian(probne):
    p, wynik = probne(PO_POLSKU, "10", "z1")
    assert "Zatwierdź / Odrzuć / Popraw" in wynik and "Napisać na kanale #social w Slacku" in wynik
    p2, _ = probne("zmień na 11, proszę", "11", "z2", zamiast=p.szkice[0])
    odpowiedz = szkice.zatwierdz(p.szkice[0], "slack:T1:UANIA").tekst
    assert "Napisać na kanale #social w Slacku" in odpowiedz and f"szkic nr {p2.szkice[0]}" in odpowiedz


def _opisy(slowa):
    p = narzedzia.Praca(Gdzie(autor="U1"), slowa=(slowa,))
    return p.en, str(asyncio.run(narzedzia._obsluz({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, p)))


def test_opisy_narzedzi_mowia_o_przyciskach_z_karty():
    en, po_angielsku = _opisy(PO_ANGIELSKU)
    pl, po_polsku = _opisy(PO_POLSKU)
    assert en and not pl
    for a, b in (("„Popraw”", "“Change”"), ("„Zatwierdź”", "“Approve”")):
        if a in po_polsku:
            assert a not in po_angielsku and b in po_angielsku
    assert "“Approve”" not in po_polsku and "“Change”" not in po_polsku


@pytest.mark.parametrize(
    ("tekst", "en"),
    [
        ("[realne] I coordinate volunteers at a community garden", True),
        ("I'm a dentist", True),
        ("Yesterday I baked bread", True),
        ("I co dalej z tym zamówieniem", False),
        ("I co dalej z tym", False),
        ("ZROB OFERTE I WYSLIJ", False),
        ("kawa i herbata", False),
    ],
)
def test_angielskie_i_to_nie_polskie_i(tekst, en):
    assert pisze_po_angielsku([tekst]) is en


def test_samo_i_na_poczatku_nie_rozstrzyga():
    assert pisze_po_angielsku(["I run a bakery", PO_ANGIELSKU]) and not pisze_po_angielsku(
        ["I run a bakery", PO_POLSKU]
    )


@pytest.mark.parametrize(
    ("podany", "inny"),
    [
        *(
            (p, False)
            for p in ("polski", "po polsku", "język polski", "Język: Polski", "Polish", "pl", "pl-PL", "", None)
        ),
        *((p, True) for p in ("angielski", "po angielsku", "język niemiecki", "English", "en", "español")),
    ],
)
def test_jezyk_nazwany_przez_model_przy_krotkiej_wiadomosci(podany, inny):
    assert nie_ten_jezyk("Przygotuj listę zadań na dyżur", "faktury, sklep", podany) is inny
