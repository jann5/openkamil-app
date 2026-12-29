"""Kamil ogląda swoje pliki i skany, czyta długie pliki do końca, a suma w Excelu widać też bez przeliczania."""

import io
import sys

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image
from pypdf import PdfReader

from openkamil import config, narzedzia, podglad_plikow
from openkamil import pliki as pl
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie

GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")


@pytest.fixture
def praca(tmp_path):
    config.ustawienia.cache_clear()
    migruj()
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    token, p = narzedzia.otworz(GDZIE, kto="slack:T1:UANIA", wejscie=wejscie)
    yield p
    narzedzia.zamknij(token)


def _skan(sciezka, stron=2):
    """PDF z samych obrazów, jak ze skanera."""
    kartki = [Image.new("RGB", (600, 850), (255, 255 - 40 * i, 255)) for i in range(stron)]
    kartki[0].save(sciezka, "PDF", save_all=True, append_images=kartki[1:])


def _czytaj_do_konca(czytaj) -> str:
    od, calosc = 0, ""
    for _ in range(50):
        tekst = czytaj(od)
        if "dalej: od_znaku=" not in tekst:
            return calosc + tekst.removesuffix("\n(koniec pliku)")
        calosc += tekst[: tekst.rindex("\n(…znaki")] + "\n"
        od = int(tekst.split("dalej: od_znaku=")[1].split(".")[0])
    raise AssertionError("czytanie nie ma końca")


def test_skan_pdf_da_sie_obejrzec_strona_po_stronie(praca):
    _skan(praca.wejscie / "umowa.pdf")
    (tekst, _, mime), blad = narzedzia.wywolaj(praca, "plik_czytaj", {"nazwa": "umowa.pdf"})
    assert mime.startswith("image/")  # pierwszą stronę widzi od razu
    assert not blad and "cały PDF bez warstwy tekstu" in tekst and "plik_podglad ze strony=[1, 2]" in tekst
    (opis, dane, mime), blad = narzedzia.wywolaj(praca, "plik_podglad", {"nazwa": "umowa.pdf", "strony": [2]})
    assert not blad and "na obrazie 2 z 2" in opis and mime.startswith("image/")
    assert max(Image.open(io.BytesIO(dane)).size) == podglad_plikow.BOK_DUZY
    tekst, blad = narzedzia.wywolaj(praca, "plik_podglad", {"nazwa": "umowa.pdf", "strony": [3]})
    assert blad and "plik ma 2" in tekst


def test_uszkodzony_pdf_mowi_co_dalej(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"to nie pdf")
    with pytest.raises(BladPamieci, match="hasłem"):
        podglad_plikow.podglad(tmp_path / "a.pdf")
    (tmp_path / "a.txt").write_text("x")
    with pytest.raises(BladPamieci, match="plik_czytaj"):
        podglad_plikow.podglad(tmp_path / "a.txt")


def test_dluga_umowa_do_ostatniego_paragrafu(tmp_path):
    tresc = "\n".join(f"§ {i}. Postanowienie numer {i} " + "treść " * 20 for i in range(1, 601))
    plik = tmp_path / "umowa.txt"
    plik.write_bytes(tresc.encode())  # te same znaki końca wiersza na każdym systemie
    pierwszy = pl.czytaj(plik)
    assert "§ 600." not in pierwszy and "to nie koniec pliku" in pierwszy
    assert _czytaj_do_konca(lambda od: pl.czytaj(plik, od)) == tresc
    with pytest.raises(BladPamieci, match="poza plikiem"):
        pl.czytaj(plik, len(tresc) + 5)


def test_duzy_csv_ma_wszystkie_wiersze(tmp_path):
    plik = tmp_path / "sprzedaz.csv"
    plik.write_text("nr;kwota\n" + "\n".join(f"{i};{i}.50" for i in range(1, 3001)), encoding="utf-8")
    calosc = _czytaj_do_konca(lambda od: pl.czytaj(plik, od))
    assert "3000 wierszy danych" in calosc and calosc.endswith("3000 | 3000.50")


def test_suma_w_excelu_ma_zapisany_wynik(tmp_path):
    """Podgląd w Slacku i na telefonie nie liczy formuł: bez zapisanego wyniku „Razem” pokazywało 0,00."""
    plik = tmp_path / "a.xlsx"
    pl.xlsx(
        plik,
        [
            {"nazwa": "Faktury", "kolumny": ["nr", "brutto", "data"], "sumy": ["brutto"]}
            | {"wiersze": [["F1", "100.50", "2026-12-01"], ["F2", "200", "2026-12-02"]]},
            {"nazwa": "faktury", "kolumny": ["nr", "brutto"], "wiersze": [], "sumy": ["brutto"]},
        ],
    )
    assert load_workbook(plik, data_only=True)["Faktury"]["B4"].value == 300.5
    assert load_workbook(plik)["Faktury"]["B4"].value == "=SUM(B2:B3)"
    tekst = pl.czytaj(plik)
    assert "Razem | 300.5" in tekst and "F1 | 100.5 | 2026-12-01\n" in tekst and "UWAGA" not in tekst
    assert "Arkusz „faktury 2”" in tekst  # dwa arkusze o tej samej nazwie nie psują pliku


def test_excel_bez_wynikow_formul_ostrzega(tmp_path):
    plik = tmp_path / "z_programu.xlsx"
    wb = Workbook()
    wb.active.append([2, 3, "=A1*B1"])
    wb.save(plik)
    tekst = pl.czytaj(plik)
    assert "UWAGA: 1 formuł" in tekst and "=A1*B1 [formuła bez zapisanego wyniku]" in tekst


def test_kamil_widzi_swoj_pdf_od_razu(praca):
    poz = [{"nazwa": "Strona", "ilosc": 1, "cena_netto": 100}]
    (tekst, dane, mime), blad = narzedzia.wywolaj(
        praca, "pdf_oferta", {"sprzedawca": "A", "klient": "B", "pozycje": poz}
    )
    assert not blad and "Gotowe: Oferta.pdf" in tekst and "tylko dla Ciebie" in tekst
    assert mime.startswith("image/") and Image.open(io.BytesIO(dane)).height == podglad_plikow.BOK_DUZY
    (tekst, *_), blad = narzedzia.wywolaj(
        praca,
        "narzedzia_wywolaj",
        {"nazwa": "pdf_dokument", "argumenty": {"nazwa": "Długi", "tresc": "Akapit.\n\n" * 400}},
    )
    assert not blad and f"z {len(PdfReader(praca.pliki[1]).pages)}." in tekst
    assert [p.name for p in praca.pliki] == ["Oferta.pdf", "Długi.pdf"]  # obraz podglądu nie idzie do człowieka


def test_awaria_podgladu_nie_zabiera_pliku(praca, monkeypatch):
    def padl(*_):
        raise RuntimeError("pdfium")

    monkeypatch.setattr(podglad_plikow, "podglad", padl)
    poz = [{"nazwa": "Strona", "ilosc": 1, "cena_netto": 100}]
    tekst, blad = narzedzia.wywolaj(praca, "pdf_oferta", {"sprzedawca": "A", "klient": "B", "pozycje": poz})
    assert not blad and tekst.startswith("Gotowe: Oferta.pdf") and praca.pliki


def test_bez_podgladu_plik_i_tak_jest_gotowy(tmp_path, monkeypatch):
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    monkeypatch.setattr(podglad_plikow.sys, "platform", "linux")
    pl.docx_dokument(tmp_path / "a.docx", "Tytuł", "Treść")
    assert not podglad_plikow.umie(tmp_path / "a.docx")
    assert podglad_plikow.dolacz("Gotowe.", [tmp_path / "a.docx"]) == "Gotowe."


def test_kilka_plikow_z_programu_na_jednym_obrazie(tmp_path):
    """Pliki zrobione własnym programem Kamil widzi tak samo jak te z gotowych narzędzi, a zepsuty od razu wychodzi."""
    Image.new("RGBA", (800, 400), (0, 0, 0, 0)).save(tmp_path / "a.png")
    _skan(tmp_path / "b.pdf")
    (tmp_path / "c.pdf").write_bytes(b"zepsuty")
    (tmp_path / "d.csv").write_text("a;b")
    pliki = [tmp_path / n for n in ("a.png", "b.pdf", "c.pdf", "d.csv")]
    tekst, dane, mime = podglad_plikow.dolacz("Wyjście: ok", pliki)
    assert tekst.startswith("Wyjście: ok") and "1. a.png, 2. b.pdf" in tekst and "c.pdf: " in tekst
    assert mime == "image/jpeg" and Image.open(io.BytesIO(dane)).width > 900
    assert podglad_plikow.dolacz("ok", pliki[3:]) == "ok"
    assert "Obraz podglądu nie powstał" in podglad_plikow.dolacz("ok", pliki[2:3])


def test_z_arkusza_najpierw_poczatek_kazdej_karty():
    assert podglad_plikow._numery(None, 3) == [1, 2, 3]
    assert podglad_plikow._numery(None, 40, [1, 30, 38]) == [1, 2, 3, 4, 30, 38]
    assert podglad_plikow._numery(None, 40, list(range(1, 41, 4))) == [1, 5, 9, 13, 17, 21]
    assert podglad_plikow._numery([7], 40, [1, 30]) == [7]


def test_pionowa_strona_nie_zmniejsza_poziomych():
    poziome, pionowa = [Image.new("RGB", (1400, 990), "white")] * 5, Image.new("RGB", (990, 1400), "white")
    same = Image.open(io.BytesIO(podglad_plikow.arkusz([*poziome, poziome[0]], [1, 2, 3, 4, 5, 6])))
    z_pionowa = Image.open(io.BytesIO(podglad_plikow.arkusz([*poziome, pionowa], [1, 2, 3, 4, 5, 6])))
    assert z_pionowa.size == same.size


def test_opis_mowi_ktora_karta_jest_na_ktorej_stronie(tmp_path):
    g = podglad_plikow.Podglad(b"", "", (1, 2, 30), 31, (("Sprzedaż", 1), ("Koszty", 30), ("Zysk", 31)), True)
    tekst = podglad_plikow.opis(tmp_path / "a.xlsx", g)
    assert "Karty i ich strony: „Sprzedaż” 1 do 29, „Koszty” 30, „Zysk” 31." in tekst and "łamać" not in tekst
    g = podglad_plikow.Podglad(b"", "", (1,), 90, (), True, ("„Rok”",))
    assert "„Rok”: na obrazach są tylko pierwsze 4096" in podglad_plikow.opis(tmp_path / "a.xlsx", g)
    assert "łamać" in podglad_plikow.opis(tmp_path / "a.docx", podglad_plikow.Podglad(b"", "", (1, 2), 2, (), True))


@pytest.mark.parametrize(
    "program",
    [
        pytest.param(podglad_plikow._soffice(), marks=pytest.mark.skipif(not podglad_plikow._soffice(), reason="brak")),
        pytest.param(None, marks=pytest.mark.skipif(sys.platform != "darwin", reason="tylko macOS")),
    ],
    ids=["libreoffice", "mac"],
)
@pytest.mark.naprawde_na_macu
def test_word_i_excel_caly_a_nie_sam_poczatek(tmp_path, monkeypatch, program):
    """Dalsze strony Worda, prawe kolumny i następne karty Kamil też ogląda, także na Macu bez LibreOffice."""
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: program)
    pl.docx_dokument(tmp_path / "a.docx", "Tytuł", "\n\n".join(f"§ {i}. " + "treść umowy " * 40 for i in range(30)))
    kolumny = [f"kolumna {k}" for k in range(14)]
    karta = {"kolumny": kolumny, "wiersze": [[str(w * k) for k in range(14)] for w in range(200)]}
    pl.xlsx(tmp_path / "a.xlsx", [{"nazwa": "Sprzedaż", **karta}, {"nazwa": "Koszty", **karta}])

    g = podglad_plikow.podglad(tmp_path / "a.docx")
    assert g.wszystkich > 1 and len(g.pokazane) > 1
    g = podglad_plikow.podglad(tmp_path / "a.docx", [g.wszystkich])
    assert max(Image.open(io.BytesIO(g.dane)).size) == podglad_plikow.BOK_DUZY
    g = podglad_plikow.podglad(tmp_path / "a.xlsx")
    assert [n for n, _ in g.karty] == ["Sprzedaż", "Koszty"] and g.karty[1][1] in g.pokazane
    assert g.wszystkich == 2 * (g.karty[1][1] - 1)  # każda karta na szerokość strony, bez kartek z samymi kolumnami


@pytest.mark.skipif(sys.platform != "darwin", reason="Szybki podgląd jest tylko na Macu")
def test_gdy_nie_da_sie_calego_zostaje_poczatek(tmp_path, monkeypatch):
    def nie(*_, **__):
        raise BladPamieci("nie")

    monkeypatch.setattr("openkamil.na_pdf.zamien", nie)
    pl.docx_dokument(tmp_path / "a.docx", "Tytuł", "Treść")
    pl.xlsx(tmp_path / "a.xlsx", [{"nazwa": "A", "kolumny": ["k"], "wiersze": [["1"]], "sumy": ["k"]}])
    for nazwa, co in (("a.docx", "pierwsza strona"), ("a.xlsx", "lewy górny róg")):
        tekst, dane, _ = podglad_plikow.dolacz("ok", [tmp_path / nazwa])
        assert co in tekst and Image.open(io.BytesIO(dane)).width > 300
    with pytest.raises(BladPamieci, match="wyglądu nie obejrzałeś"):
        podglad_plikow.podglad(tmp_path / "a.docx", [2])
