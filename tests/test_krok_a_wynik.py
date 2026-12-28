"""Następny krok porównany z tym, co człowiek naprawdę dostał: o przycisku decyduje program, nie obietnica w napisie."""

import json

import pytest

from openkamil import co_dalej, krok_a_wynik
from openkamil.czynnosci import Czynnosc
from openkamil.krok_a_wynik import Oddane
from openkamil.sterowanie import Sterowanie

DOBRY = {"nowe": True, "jest": True, "zobacza": "nikt", "dane": []}
PESEL = "44051401359"


def _wnosza(opisy, kroki=("Zrób A", "Zrób B"), odpowiedz="Gotowe", oddane=None, pytania=None):
    def model(system, tresc):
        assert system == krok_a_wynik.POROWNANIE
        if pytania is not None:
            pytania.append(tresc)
        return opisy if isinstance(opisy, str) else json.dumps({"kroki": opisy})

    return krok_a_wynik.wnosza(model, list(kroki), "prośba", odpowiedz, oddane or Oddane())


@pytest.mark.parametrize(
    ("zmiana", "jest"),
    [
        ({}, True),
        ({"nowe": False}, False),  # człowiek już to ma
        ({"jest": False}, False),  # opiera się na czymś, czego nie ma
        ({"nowe": "tak"}, False),
        ({"zobacza": "osoba", "dane": ["dane_zarobki"]}, True),  # wskazana osoba: dalej pyta zwykła karta
        ({"zobacza": "zespol"}, True),
        ({"zobacza": "zespol", "dane": ["dane_zarobki"]}, False),
        ({"zobacza": "obcy", "dane": ["dane_osobowe"]}, False),
        ({"zobacza": "zespol", "dane": None}, False),
        ({"zobacza": "?", "dane": ["dane_konto"]}, False),
    ],
)
def test_o_przycisku_decyduje_program(zmiana, jest):
    assert _wnosza([{"nr": 1, **DOBRY, **zmiana}, {"nr": 2, **DOBRY}]) == (["Zrób A", "Zrób B"] if jest else ["Zrób B"])


@pytest.mark.parametrize(
    "surowe",
    [
        "",
        "nie wiem",
        "[]",
        '{"kroki": 1}',
        "{zepsute}",
        '{"kroki": ["x"]}',
        json.dumps({"kroki": [{"nr": "1", **DOBRY}]}),
    ],
)
def test_bez_jasnego_opisu_nie_ma_przycisku(surowe):
    assert _wnosza(surowe) == []


def test_krok_opisany_dwa_razy_albo_wcale_odpada():
    assert _wnosza([{"nr": 1, **DOBRY}, {"nr": 1, **DOBRY}]) == []


def test_opis_zagniezdzony_w_kolejnej_liscie_tez_sie_liczy():
    assert _wnosza([{"nr": 1, **DOBRY}, {"kroki": [{"nr": 2, **DOBRY}]}]) == ["Zrób A", "Zrób B"]


def test_numer_dokumentu_poznaje_program_nawet_gdy_model_go_pominal():
    zespol = [{"nr": 1, **DOBRY, "zobacza": "zespol"}, {"nr": 2, **DOBRY}]
    plik = Oddane((("druk.pdf", f"numer {PESEL}"),), prywatna=False)
    assert _wnosza(zespol, oddane=plik) == ["Zrób B"]
    assert _wnosza(zespol, odpowiedz=f"Numer: {PESEL}") == ["Zrób B"]
    # Odpowiedź na kanale zespół już widzi, więc krok niczego tam nie ujawnia. Obcy jej nie widzą.
    kanal = Oddane(prywatna=False)
    assert _wnosza(zespol, odpowiedz=f"Numer: {PESEL}", oddane=kanal) == ["Zrób A", "Zrób B"]
    obcy = [{**zespol[0], "zobacza": "obcy"}, zespol[1]]
    assert _wnosza(obcy, odpowiedz=f"Numer: {PESEL}", oddane=kanal) == ["Zrób B"]


def test_numer_dokumentu_nie_trafia_na_przycisk():
    pytania = []
    assert _wnosza([{"nr": 1, **DOBRY}], kroki=[f"Sprawdź {PESEL}"], pytania=pytania) == [] and pytania == []


def test_model_dostaje_tresc_plikow_i_czynnosci_takze_pustego_druku(tmp_path):
    from pypdf import PdfWriter
    from reportlab.pdfgen import canvas

    surowy, druk, obraz = tmp_path / "s.pdf", tmp_path / "druk.pdf", tmp_path / "x.png"
    c = canvas.Canvas(str(surowy))
    c.drawString(72, 700, "Wniosek")
    c.acroForm.textfield(name="Nazwisko", x=72, y=650, width=200, height=20)
    c.save()
    PdfWriter(clone_from=str(surowy)).write(druk)
    obraz.write_bytes(b"\x89PNG")
    oddane = krok_a_wynik.z_pracy([druk, obraz, tmp_path / "nie-ma.txt"], ["Otwieram stronę"])
    pytania = []
    _wnosza([], oddane=oddane, pytania=pytania)
    [t] = pytania
    assert "Nazwisko" in t and "puste" in t and "Otwieram stronę" in t
    assert t.count(krok_a_wynik.NIEZNANA) == 2 and oddane.nazwy == ["druk.pdf", "x.png", "nie-ma.txt"]


def test_ten_sam_opis_oddanego_dostaje_ten_kto_uklada_podpowiedzi():
    oddane = Oddane((("lista.txt", "jabłka i gruszki"),), ("Zapamiętuję",))
    t = co_dalej.wiadomosc("Zrób listę", "Gotowe", oddane)
    assert "jabłka i gruszki" in t and "Zapamiętuję" in t


def test_blad_porownania_to_brak_podpowiedzi():
    def model(system, _):
        if system == krok_a_wynik.POROWNANIE:
            raise TimeoutError
        return '{"dalej": ["Zrób z tego tabelę"]}'

    assert co_dalej.podpowiedz(model, "Zbierz ceny", "Gotowe") == []


def test_czynnosci_pracy_bez_powtorzen_i_na_kanale_bez_szczegolow():
    st = Sterowanie()
    for szczegol in ("ceny", "ceny", "oferty"):
        st.czynnosc(Czynnosc("Szukam w sieci", "Searching", szczegol))
    assert st.zrobione() == ("Szukam w sieci: ceny", "Szukam w sieci: oferty")
    assert st.zrobione(szczegol=False) == ("Szukam w sieci",)
