"""Word czytany w całości: numery nadawane przez Worda, recenzja, komentarze, przypisy, ramki, pola i nagłówki stron."""

import zipfile

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from openkamil import pliki as pl
from openkamil import roznica, tresc_word, zmiany_dokumentu

NS = nsdecls("w")


def _wstaw(d, *xml: str) -> None:
    koniec = d.element.body.sectPr
    for x in xml:
        koniec.addprevious(parse_xml(x.replace("<w:", "<w:", 1).replace(">", f" {NS}>", 1)))


def _p(tresc: str, wyglad: str = "") -> str:
    return f"<w:p><w:pPr>{wyglad}</w:pPr>{tresc}</w:p>"


def _r(t: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{t}</w:t></w:r>'


def _ins(t: str, autor: str = "Ola") -> str:
    return f'<w:ins w:id="1" w:author="{autor}" w:date="2026-12-01T10:00:00Z">{_r(t)}</w:ins>'


def _del(t: str) -> str:
    return f'<w:del w:id="2" w:author="Ola"><w:r><w:delText xml:space="preserve">{t}</w:delText></w:r></w:del>'


def _numeracja(d, poziomy: str, num: str = "") -> None:
    """Lista nr 90 o podanych poziomach (i ewentualnie następne listy o tym samym wzorze)."""
    n = d.part.numbering_part.element
    n.insert(0, parse_xml(f'<w:abstractNum {NS} w:abstractNumId="90">{poziomy}</w:abstractNum>'))
    n.append(parse_xml(f'<w:num {NS} w:numId="90"><w:abstractNumId w:val="90"/></w:num>'))
    if num:
        n.append(parse_xml(num.replace("<w:num ", f"<w:num {NS} ", 1)))


def _lvl(i: int, format_: str, wzor: str, reszta: str = "") -> str:
    return f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{format_}"/>{reszta}<w:lvlText w:val="{wzor}"/></w:lvl>'


def _nr(poziom: int, lista: int = 90) -> str:
    return f'<w:numPr><w:ilvl w:val="{poziom}"/><w:numId w:val="{lista}"/></w:numPr>'


def _czytaj(d, tmp_path) -> str:
    d.save(tmp_path / "a.docx")
    return pl.czytaj(tmp_path / "a.docx")


def test_poprawki_z_recenzji_nie_znikaja(tmp_path):
    d = Document()
    _wstaw(d, _p(_r("Kara wynosi ") + _del("5 000 zł") + _ins("20 000 zł") + _r(" netto.")))
    t = _czytaj(d, tmp_path)
    assert "Kara wynosi [skreślone: 5 000 zł][dopisane: 20 000 zł] netto." in t
    assert t.startswith("UWAGA: plik ma zmiany z recenzji") and "skreślone 1, dopisane 1; autor: Ola" in t


def test_dopisane_i_potem_skreslone_zostaje_skreslone(tmp_path):
    d = Document()
    _wstaw(d, _p(_r("Termin: ") + f'<w:ins w:id="1" w:author="Ola">{_del("7 dni")}</w:ins>' + _r("14 dni")))
    assert "Termin: [skreślone: 7 dni]14 dni" in _czytaj(d, tmp_path)


def test_dopisany_akapit_i_wiersz_tabeli(tmp_path):
    d = Document()
    wiersz = f"<w:tr><w:trPr><w:ins w:id='5' w:author='Jan'/></w:trPr><w:tc>{_p(_ins('Montaż', 'Jan'))}</w:tc></w:tr>"
    _wstaw(d, _p(_ins("Nowy akapit.")), f"<w:tbl><w:tr><w:tc>{_p(_r('Usługa'))}</w:tc></w:tr>{wiersz}</w:tbl>")
    t = _czytaj(d, tmp_path)
    assert "[dopisane: Nowy akapit.]\nUsługa\n[dopisane: Montaż]" in t and "autor: Ola, Jan" in t


def test_numery_paragrafow_i_punktow_z_worda(tmp_path):
    d = Document()
    poziomy = _lvl(0, "decimal", "§ %1.") + _lvl(1, "decimal", "%1.%2") + _lvl(2, "lowerLetter", "%3)")
    druga = (
        '<w:num w:numId="91"><w:abstractNumId w:val="90"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/>'
        "</w:lvlOverride></w:num>"
    )
    _numeracja(d, poziomy, druga)
    _wstaw(
        d,
        _p(_r("Przedmiot"), _nr(0)),
        _p(_r("Zakres"), _nr(1)),
        _p(_r("malowanie"), _nr(2)),
        _p(_r("montaż"), _nr(2)),
        _p(_r("Termin"), _nr(1)),
        _p(_r("Przerwa bez numeru")),
        _p(_r("Kary"), _nr(0)),
        _p(_r("Stawka"), _nr(1)),
        _p(_r("Załącznik"), _nr(0, 91)),
        _p(_r("Bez numeru"), _nr(0, 0)),
    )
    assert _czytaj(d, tmp_path).splitlines() == [
        "§ 1. Przedmiot",
        "1.1 Zakres",
        "a) malowanie",
        "b) montaż",
        "1.2 Termin",
        "Przerwa bez numeru",
        "§ 2. Kary",
        "2.1 Stawka",
        "§ 1. Załącznik",
        "Bez numeru",
    ]


def test_numer_ze_stylu_i_numer_sam_w_linii(tmp_path):
    d = Document()
    for t in ("Pierwszy", "", "Trzeci"):
        d.add_paragraph(t, style="List Number")
    d.add_paragraph("kropka", style="List Bullet")
    d.add_paragraph("", style="List Bullet")
    assert _czytaj(d, tmp_path) == "1. Pierwszy\n2.\n3. Trzeci\n- kropka"


@pytest.mark.parametrize(
    ("format_", "numery"),
    [("upperRoman", "I II III IV"), ("lowerLetter", "a b c d"), ("decimalZero", "01 02 03 04"), ("nowy", "1 2 3 4")],
)
def test_rodzaje_numerow(tmp_path, format_, numery):
    d = Document()
    _numeracja(d, _lvl(0, format_, "%1"))
    _wstaw(d, *[_p(_r("x"), _nr(0))] * 4)
    assert _czytaj(d, tmp_path).split("\n") == [f"{n} x" for n in numery.split()]


def test_pola_formularza_ramki_i_naglowki_stron(tmp_path):
    d = Document()
    _wstaw(d, f"<w:sdt><w:sdtContent>{_p(_r('Wartość z pola'))}</w:sdtContent></w:sdt>")
    ramka = f"<w:txbxContent>{_p(_r('Tekst w ramce'))}</w:txbxContent>"
    _wstaw(d, _p(_r("Obok ramki") + f"<w:r><w:pict>{ramka}</w:pict></w:r>"))
    d.sections[0].header.paragraphs[0].text = "Projekt 2 z 5 grudnia"
    d.sections[0].footer.paragraphs[0].text = "Poufne"
    assert _czytaj(d, tmp_path).splitlines() == [
        "Wartość z pola",
        "Obok ramki",
        "Tekst w ramce",
        "[nagłówek strony] Projekt 2 z 5 grudnia",
        "[stopka strony] Poufne",
    ]


def test_ramka_zapisana_dla_starego_i_nowego_worda_jest_raz(tmp_path):
    d = Document()
    ramka = f"<w:txbxContent>{_p(_r('Raz'))}</w:txbxContent>"
    mc = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
    wybor = f"<mc:AlternateContent {mc}><mc:Choice Requires='wps'>{ramka}</mc:Choice><mc:Fallback>{ramka}</mc:Fallback></mc:AlternateContent>"
    _wstaw(d, _p(f"<w:r>{wybor}</w:r>"))
    assert _czytaj(d, tmp_path) == "Raz"


def test_komentarz_ma_autora_i_miejsce(tmp_path):
    d = Document()
    p = d.add_paragraph("Termin płatności: ")
    d.add_comment(p.add_run("60 dni"), text="Za długo, chcemy 14", author="Marta", initials="M")
    t = _czytaj(d, tmp_path)
    assert "Termin płatności: 60 dni[komentarz 1]" in t
    assert t.endswith("Komentarze w pliku:\n[komentarz 1, Marta, do „60 dni”] Za długo, chcemy 14")


def test_przypis_z_dolu_strony(tmp_path):
    d = Document()
    _wstaw(d, _p(_r("Cena") + '<w:r><w:footnoteReference w:id="7"/></w:r>'))
    d.save(tmp_path / "x.docx")
    przypisy = f'<w:footnotes {NS}><w:footnote w:id="7">{_p(_r("Bez dojazdu."))}</w:footnote></w:footnotes>'
    typ = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
    with zipfile.ZipFile(tmp_path / "x.docx") as z, zipfile.ZipFile(tmp_path / "a.docx", "w") as n:
        for i in z.namelist():
            dane = z.read(i)
            if i == "word/_rels/document.xml.rels":
                rel = f'<Relationship Id="rIdP" Type="{typ}" Target="footnotes.xml"/></Relationships>'
                dane = dane.replace(b"</Relationships>", rel.encode())
            n.writestr(i, dane)
        n.writestr("word/footnotes.xml", przypisy)
    assert pl.czytaj(tmp_path / "a.docx") == "Cena[przypis 1]\n[przypis 1] Bez dojazdu."


def test_scalone_i_zagniezdzone_komorki(tmp_path):
    d = Document()
    t = d.add_table(2, 2)
    t.cell(0, 0).merge(t.cell(1, 0)).text = "Dział"
    t.cell(0, 1).text = "Ola"
    w = t.cell(1, 1).add_table(1, 2)
    w.cell(0, 0).text, w.cell(0, 1).text = "Jan", "pół etatu"
    assert _czytaj(d, tmp_path) == "Dział | Ola\nDział | Jan, pół etatu"


def test_po_zmianach_i_bez_numerow_do_porownania(tmp_path):
    d = Document()
    d.add_paragraph("Punkt", style="List Number")
    _wstaw(d, _p(_r("Kara ") + _del("5 zł") + _ins("20 zł")))
    d.save(tmp_path / "a.docx")
    assert pl.docx_tekst(tmp_path / "a.docx", do_porownania=True) == "Punkt\nKara 20 zł"
    assert tresc_word.czytaj(tmp_path / "a.docx", po_zmianach=True).zmiany == {"skreślone": 1, "dopisane": 1}


def test_karta_nie_pokazuje_przesunietych_numerow_jako_zmian(tmp_path):
    for nazwa, punkty in (("a", ["Jeden", "Dwa"]), ("b", ["Zero", "Jeden", "Dwa"])):
        d = Document()
        for x in punkty:
            d.add_paragraph(x, style="List Number")
        d.save(tmp_path / f"{nazwa}.docx")
    assert roznica.opis(tmp_path / "a.docx", tmp_path / "b.docx", 10) == ["dochodzi: „Zero”"]


@pytest.fixture
def punkty(tmp_path):
    d = Document()
    _numeracja(d, _lvl(0, "decimal", "§ %1.") + _lvl(1, "decimal", "%1.%2"))
    _wstaw(d, _p(_r("Zakres prac"), _nr(0)), _p(_r("Malowanie"), _nr(1)), _p(_r("Kary umowne"), _nr(0)))
    _wstaw(d, _p(_r("3. Punkt wpisany ręcznie")), _p(_r("Ostatni"), _nr(1)))
    d.save(tmp_path / "u.docx")
    return tmp_path / "u.docx"


def test_tekst_przepisany_z_numerem_worda_pasuje_do_pliku(punkty, tmp_path):
    zmiany = [
        {"znajdz": "§ 2. Kary umowne", "zamien": "§ 2. Kary i odsetki"},
        {"po": "1.1 Malowanie", "wstaw": "1.2 Montaż\n1.3 Sprzątanie"},
        {"znajdz": "3. Punkt wpisany ręcznie", "zamien": "4. Punkt wpisany ręcznie"},
        {"usun": "2.1 Ostatni"},
    ]
    _, uwagi = zmiany_dokumentu.zmien(punkty, tmp_path / "n.docx", zmiany)
    assert pl.czytaj(tmp_path / "n.docx").splitlines() == [
        "§ 1. Zakres prac",
        "1.1 Malowanie",
        "1.2 Montaż",
        "1.3 Sprzątanie",
        "§ 2. Kary i odsetki",
        "4. Punkt wpisany ręcznie",
    ]
    assert uwagi == [zmiany_dokumentu.NUMERY_NADAJE_WORD]


@pytest.mark.parametrize("tekst", ["5 dni na odbiór", "1.5 zł za sztukę", "w dniu odbioru", "§ 5 stosuje się"])
def test_liczba_z_tresci_to_nie_numer_punktu(punkty, tmp_path, tekst):
    zmiany_dokumentu.zmien(punkty, tmp_path / "n.docx", [{"po": "Zakres prac", "wstaw": tekst}])
    assert f"§ 2. {tekst}" in pl.czytaj(tmp_path / "n.docx")
