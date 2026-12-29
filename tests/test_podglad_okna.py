"""Kliknięty plik widać od razu w oknie: PDF, zdjęcie, dokument, arkusz z kartami i tekst, bez skryptów i bez sieci."""

import io
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image

from openkamil import config, podglad_okna, podglad_plikow

tylko_mac = pytest.mark.skipif(sys.platform != "darwin", reason="Szybki podgląd jest tylko na macOS")


@pytest.fixture
def pliki(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path / "dane"))
    config.ustawienia.cache_clear()
    k = config.ustawienia().katalog_danych / "pliki" / "zlecenie-1"
    k.mkdir(parents=True)
    yield k
    config.ustawienia.cache_clear()


@pytest.fixture
def okno(pliki):
    from openkamil.app import utworz_api

    return TestClient(
        utworz_api(), base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"}
    )


def _podglad(okno, nazwa):
    o = okno.get("/ai/pliki/podglad", params={"klucz": f"pliki/zlecenie-1/{nazwa}"})
    assert o.status_code == 200, o.text
    return o.json()


def _pdf(sciezka, stron=2):
    kartki = [Image.new("RGB", (600, 850), "white") for _ in range(stron)]
    kartki[0].save(sciezka, "PDF", save_all=True, append_images=kartki[1:])


def test_pdf_ma_wszystkie_strony(okno, pliki):
    _pdf(pliki / "umowa z panią od tarasu.pdf", 3)
    p = _podglad(okno, "umowa z panią od tarasu.pdf")
    assert (p["rodzaj"], p["stron"], p["otwiera"]) == ("strony", 3, True) and 0.6 < p["proporcje"] < 0.8
    klucz = "pliki/zlecenie-1/umowa z panią od tarasu.pdf"
    o = okno.get("/ai/pliki/podglad/strona", params={"klucz": klucz, "nr": 3})
    assert o.status_code == 200 and max(Image.open(io.BytesIO(o.content)).size) == podglad_plikow.BOK_DUZY
    assert okno.get("/ai/pliki/podglad/strona", params={"klucz": klucz, "nr": 4}).status_code == 422


def test_zdjecie_i_tekst(okno, pliki):
    Image.new("RGB", (300, 200), "red").save(pliki / "taras.png")
    assert _podglad(okno, "taras.png")["rodzaj"] == "strony"
    o = okno.get("/ai/pliki/podglad/strona", params={"klucz": "pliki/zlecenie-1/taras.png"})
    assert o.headers["content-type"] == "image/png"
    (pliki / "notatka.txt").write_bytes("Zażółć gęślą jaźń".encode("cp1250"))
    assert _podglad(okno, "notatka.txt")["tekst"] == "Zażółć gęślą jaźń"
    (pliki / "dlugi.md").write_text("ż" * (podglad_okna.MAX_TEKST * 3), "utf-8")
    p = _podglad(okno, "dlugi.md")
    assert p["uciety"] and p["tekst"] == "ż" * podglad_okna.MAX_TEKST


@pytest.mark.parametrize("nazwa", ["program.sh", "strona.html", "makra.xlsm", "paczka.zip"])
def test_programow_nie_otwieramy(okno, pliki, monkeypatch, nazwa):
    monkeypatch.setattr(podglad_okna.subprocess, "run", lambda *_a, **_k: pytest.fail("nic nie wolno uruchomić"))
    monkeypatch.setattr(podglad_okna, "_qlmanage", lambda: None)
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    (pliki / nazwa).write_bytes(b"x")
    p = _podglad(okno, nazwa)
    # Windows sam robi strony z arkusza, więc zepsuty nazywa zepsutym. Makr nie uruchamia i tu.
    powod = "nie_da_sie" if sys.platform == "win32" and nazwa == "makra.xlsm" else "nieznany"
    assert (p["rodzaj"], p["powod"], p["otwiera"]) == ("brak", powod, False)
    assert okno.post("/ai/pliki/otworz", json={"klucz": f"pliki/zlecenie-1/{nazwa}"}).json() == {"ok": False}


def test_otwieranie_mowi_gdy_nie_ma_programu(okno, pliki, monkeypatch):
    if sys.platform == "win32":
        pytest.skip("na Windows otwiera system")
    (pliki / "oferta.docx").write_bytes(b"x")
    wolane = []
    for kod in (0, 1):
        monkeypatch.setattr(
            podglad_okna.subprocess,
            "run",
            lambda argv, kod=kod, **_k: wolane.append(argv) or SimpleNamespace(returncode=kod),
        )
        o = okno.post("/ai/pliki/otworz", json={"klucz": "pliki/zlecenie-1/oferta.docx"})
        assert o.json() == {"ok": kod == 0}
    assert wolane[0][1] == str(pliki / "oferta.docx") and len(wolane[0]) == 2


def test_uszkodzony_i_za_duzy_plik(okno, pliki, monkeypatch):
    (pliki / "zly.pdf").write_bytes(b"to nie jest pdf")
    assert _podglad(okno, "zly.pdf")["powod"] == "nie_da_sie"
    monkeypatch.setattr(podglad_okna, "_qlmanage", lambda: "/usr/bin/qlmanage")
    monkeypatch.setattr(podglad_okna, "MAX_DOKUMENT", 3)
    (pliki / "wielki.docx").write_bytes(b"1234")
    p = _podglad(okno, "wielki.docx")
    assert p["powod"] == "za_duzy" and p["otwiera"]


@pytest.mark.parametrize("sciezka", ["podglad", "podglad/strona"])
def test_tylko_pliki_zlecen_i_tylko_z_tego_okna(okno, pliki, sciezka):
    (pliki.parent.parent / "sekret.txt").write_text("x")
    for klucz in ("sekret.txt", "pliki/../sekret.txt", "/etc/hosts"):
        assert okno.get(f"/ai/pliki/{sciezka}", params={"klucz": klucz}).status_code == 404
    (pliki / "a.txt").write_text("x")
    obca = {"origin": "https://obca.example"}
    assert okno.get(f"/ai/pliki/{sciezka}", params={"klucz": "pliki/zlecenie-1/a.txt"}, headers=obca).status_code == 403


def test_dokument_nie_ma_skryptow_ani_sieci(tmp_path):
    """Dokument od obcej osoby: style i obrazy z podglądu w środku, skrypt wypada, sieć zamyka CSP na samym początku."""
    (tmp_path / "Attachment1.css").write_text("td { background: url(Attachment2.png) }")
    (tmp_path / "Attachment2.png").write_bytes(b"obraz")
    (tmp_path / "Preview.html").write_text(
        '<html><head><script src="x.js"></script><link href="Attachment1.css" rel="stylesheet"></head>'
        '<body><script>zle()</script><img src="Attachment2.png"><img src="https://obcy.example/sledz.png"></body></html>'
    )
    (karta,) = podglad_okna._karty(tmp_path, "umowa", "")
    assert karta.nazwa == "umowa" and karta.html.startswith(
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\''
    )
    assert "<script" not in karta.html and "Attachment" not in karta.html
    assert karta.html.count("data:image/png;base64,b2JyYXo=") == 2
    assert "https:" not in podglad_okna.CSP and "script-src" not in podglad_okna.CSP


@tylko_mac
def test_arkusz_ma_karty_i_formaty(okno, pliki):
    w = Workbook()
    a = w.active
    a.title = "Koszty & VAT"
    a.append(["Sklep", "Kwota"])
    a.append(["Żabka", 1234.5])
    a["B2"].number_format = '#,##0.00 "zł"'
    w.create_sheet("Razem").append(["Suma", 150])
    w.save(pliki / "koszty.xlsx")
    p = _podglad(okno, "koszty.xlsx")
    assert p["rodzaj"] == "dokument" and [k["nazwa"] for k in p["karty"]] == ["Koszty & VAT", "Razem"]
    assert "Żabka" in p["karty"][0]["html"] and "50 zł" in p["karty"][0]["html"] and "Suma" in p["karty"][1]["html"]


@tylko_mac
def test_dluga_karta_mowi_ze_to_poczatek(okno, pliki):
    """macOS kończy kartę na wierszu 4096 i nic o tym nie mówi."""
    w = Workbook()
    for i in range(podglad_okna.MAX_WIERSZY + 20):
        w.active.append([f"w{i}"])
    w.create_sheet("Razem").append(["Suma", 150])
    w.save(pliki / "rok.xlsx")
    p = _podglad(okno, "rok.xlsx")
    assert f"w{podglad_okna.MAX_WIERSZY + 19}<" not in p["karty"][0]["html"]
    assert [k["urwana"] for k in p["karty"]] == [True, False]


@tylko_mac
def test_word_i_rtf_w_calosci_a_uszkodzony_mowi_wprost(okno, pliki):
    from docx import Document

    Image.new("RGB", (40, 40), "red").save(pliki / "logo.png")
    d = Document()
    d.add_picture(str(pliki / "logo.png"))
    for i in range(200):
        d.add_paragraph(f"Punkt {i}")
    d.save(pliki / "umowa.docx")
    p = _podglad(okno, "umowa.docx")
    assert p["rodzaj"] == "dokument" and "Punkt 199" in p["karty"][0]["html"] and "data:image/" in p["karty"][0]["html"]
    (pliki / "pismo.rtf").write_text(r"{\rtf1\ansi Pierwszy akapit\par Drugi}")
    assert "Drugi" in _podglad(okno, "pismo.rtf")["karty"][0]["html"]
    (pliki / "zly.docx").write_bytes((pliki / "umowa.docx").read_bytes()[:300])
    assert _podglad(okno, "zly.docx")["powod"] == "nie_da_sie"


def _pdf_z_tekstem(sciezka, strony, obrot=0):
    """PDF z prawdziwym tekstem: [(x, y, tekst)] na stronę, czcionką z samego formatu PDF."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    czcionka = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )
    for wiersze in strony:
        s = w.add_blank_page(600, 800)
        s[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): czcionka})}
        )
        tresc = DecodedStreamObject()
        tresc.set_data("".join(f"BT /F1 20 Tf {x} {y} Td ({t}) Tj ET\n" for x, y, t in wiersze).encode("cp1252"))
        s[NameObject("/Contents")] = w._add_object(tresc)
        if obrot:
            s.rotate(obrot)
    w.write(sciezka)


def _szukaj(okno, nazwa, q):
    return okno.get("/ai/pliki/podglad/szukaj", params={"klucz": f"pliki/zlecenie-1/{nazwa}", "q": q})


def test_znajdz_w_pdf_podaje_miejsca_na_stronach(okno, pliki):
    _pdf_z_tekstem(
        pliki / "umowa.pdf",
        [
            [(60, 700, "Umowa najmu. Kaucja 1200 euro."), (60, 670, "Zwrot: kaucja"), (60, 646, "za lokal.")],
            [],
            [(60, 100, "KAUCJÓ")],
        ],
    )
    w = _szukaj(okno, "umowa.pdf", " kaucj").json()
    assert [t["strona"] for t in w["trafienia"]] == [1, 1, 3] and (w["wiecej"], w["bez_tekstu"]) == (False, 0)
    lewo, gora, szer, wys = w["trafienia"][0]["ramki"][0]
    assert 0.25 < lewo < 0.45 and 0.09 < gora < 0.125 and 0.05 < szer < 0.15 and 0.02 < wys < 0.05
    assert _szukaj(okno, "umowa.pdf", "kaucjo").json()["trafienia"][0]["strona"] == 3
    # zdanie przechodzi do następnego wiersza: jedno trafienie, dwie ramki
    (jedno,) = _szukaj(okno, "umowa.pdf", "Kaucja za lokal").json()["trafienia"]
    assert len(jedno["ramki"]) == 2 and jedno["ramki"][0][1] < jedno["ramki"][1][1]
    assert _szukaj(okno, "umowa.pdf", "nie ma").json()["trafienia"] == []
    assert _szukaj(okno, "umowa.pdf", "   ").json()["trafienia"] == []


@pytest.mark.parametrize("obrot", [0, 90, 180, 270])
def test_znajdz_trafia_w_tekst_takze_na_obroconej_stronie(okno, pliki, obrot):
    _pdf_z_tekstem(pliki / "obrot.pdf", [[(60, 700, "Termin")]], obrot)
    (t,) = _szukaj(okno, "obrot.pdf", "termin").json()["trafienia"]
    o = okno.get("/ai/pliki/podglad/strona", params={"klucz": "pliki/zlecenie-1/obrot.pdf", "nr": 1})
    img = Image.open(io.BytesIO(o.content)).convert("L")
    ciemne = img.point(lambda j: 255 if j < 128 else 0).getbbox()
    lewo, gora, szer, wys = t["ramki"][0]
    ramka = (lewo * img.width, gora * img.height, (lewo + szer) * img.width, (gora + wys) * img.height)
    assert (
        ramka[0] - 6 <= ciemne[0]
        and ramka[1] - 6 <= ciemne[1]
        and ramka[2] + 6 >= ciemne[2]
        and ramka[3] + 6 >= ciemne[3]
    )
    assert (ramka[2] - ramka[0]) * (ramka[3] - ramka[1]) < 0.02 * img.width * img.height


def test_znajdz_mowi_o_skanie_za_wielu_i_zlym_pliku(okno, pliki, monkeypatch):
    from openkamil import szukanie_pdf

    _pdf(pliki / "skan.pdf", 2)
    assert _szukaj(okno, "skan.pdf", "umowa").json() == {"trafienia": [], "wiecej": False, "bez_tekstu": 2}
    monkeypatch.setattr(szukanie_pdf, "MAX_TRAFIEN", 3)
    _pdf_z_tekstem(pliki / "duzo.pdf", [[(60, 700, "a a a a a")]])
    w = _szukaj(okno, "duzo.pdf", "a").json()
    assert len(w["trafienia"]) == 3 and w["wiecej"]
    (pliki / "zly.pdf").write_bytes(b"to nie jest pdf")
    (pliki / "taras.txt").write_text("taras", "utf-8")
    assert _szukaj(okno, "zly.pdf", "x").status_code == _szukaj(okno, "taras.txt", "x").status_code == 422


KWOTY = [("Farba biala", "340,00 zl"), ("Farba szara", "1 129,90 zl"), ("Listwy", "55,00 zl"), ("Folia", "8,60 zl")]


def _szerokosc(tekst, wielkosc=20):
    """Szerokość napisu w Helvetice z samego formatu PDF."""
    szer = {" ": 278, ",": 278, ".": 278, "i": 222, "l": 222, "j": 222, "t": 278, "f": 278, "r": 333}
    szer |= dict.fromkeys("cksvxyz", 500) | {"m": 833, "w": 722, "C": 722, "K": 667, "F": 611, "L": 556}
    return sum(szer.get(z, 556) for z in tekst) * wielkosc / 1000


def _tekst(okno, nazwa, nr=1):
    return okno.get("/ai/pliki/podglad/tekst", params={"klucz": f"pliki/zlecenie-1/{nazwa}", "nr": nr})


def test_tekst_strony_ma_wiersze_i_kolumny(okno, pliki):
    _pdf_z_tekstem(
        pliki / "faktura.pdf",
        [
            [(60, 700, "Numer konta: 12 3456 7890"), (60, 600, "Papier"), (400, 600, "120,00")],
            [(60, 700, "Strona druga")],
        ],
    )
    w = _tekst(okno, "faktura.pdf").json()
    assert [(k["tekst"], k["po"], k["obrot"]) for k in w["kawalki"]] == [
        ("Numer konta: 12 3456 7890", "\n", 0),
        ("Papier", "\t", 0),
        ("120,00", "\n", 0),
    ]
    assert not w["skan"]
    # to samo miejsce, które zaznacza „Znajdź”
    (t,) = _szukaj(okno, "faktura.pdf", "Papier").json()["trafienia"]
    assert w["kawalki"][1]["ramka"] == pytest.approx(t["ramki"][0], abs=0.002)
    assert _tekst(okno, "faktura.pdf", 2).json()["kawalki"][0]["tekst"] == "Strona druga"
    assert _tekst(okno, "faktura.pdf", 3).status_code == 422


def _wiersze_tekstu(okno, nazwa):
    kawalki = _tekst(okno, nazwa).json()["kawalki"]
    return "".join(k["tekst"] + ("|" if k["po"] == "\t" else k["po"]) for k in kawalki).splitlines()


@pytest.mark.parametrize("obrot", [0, 90, 180, 270])
def test_kolumny_stojace_blisko_dziela_sie_wedlug_calej_tabeli(okno, pliki, obrot):
    """Kwota dosunięta do prawej, data do lewej: między nimi jest mniej miejsca niż szeroka spacja."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    # Strona w poziomie ma często obrót w ustawieniach strony, a tekst pisany w bok: na ekranie stoi prosto.
    macierz, miejsce = {
        0: ("1 0 0 1", lambda x, y: (x, y)),
        90: ("0 1 -1 0", lambda x, y: (600 - y, x)),
        180: ("-1 0 0 -1", lambda x, y: (600 - x, 800 - y)),
        270: ("0 -1 1 0", lambda x, y: (y, 800 - x)),
    }[obrot]

    def napis(x, y, t):
        mx, my = miejsce(x, y)
        return f"BT /F1 20 Tf {macierz} {mx} {my} Tm ({t}) Tj ET\n"

    dane = [("Lp.", "Pozycja", "Kwota", "Termin")]
    dane += [(str(i), p, k, f"0{i}.12.2026") for i, (p, k) in enumerate(KWOTY, 1)]
    _pdf_z_tekstem(pliki / "tabela.pdf", [[(60, 700, "x")]])
    w = PdfWriter(clone_from=PdfReader(pliki / "tabela.pdf"))
    s = w.pages[0]
    tresc = napis(60, 540, "Prosze o wycene do piatku")
    for nr, (lp, pozycja, kwota, termin) in enumerate(dane):
        for x, t in ((60, lp), (91, pozycja), (400 - _szerokosc(kwota), kwota), (404, termin)):
            tresc += napis(x, 500 - 24 * nr, t)
    strumien = DecodedStreamObject()
    strumien.set_data(tresc.encode("cp1252"))
    s[NameObject("/Contents")] = w._add_object(strumien)
    if obrot:
        s.rotate(obrot)
    w.write(pliki / "tabela.pdf")
    assert _wiersze_tekstu(okno, "tabela.pdf") == ["Prosze o wycene do piatku", *("|".join(d) for d in dane)]


def test_zwykly_tekst_nie_dostaje_kolumn(okno, pliki):
    """Wyjustowany akapit, lista i sufiks „zł” przy kwotach zostają w jednym kawałku."""
    akapit = [
        "Cena obejmuje dojazd i materialy",
        "Cena obejmuje montaz oraz wywoz",
        "Cena obejmuje sprzatanie i odbior",
        "Cena obejmuje gwarancje na rok",
        "Cena obejmuje przeglad po roku",
        "Cena obejmuje serwis i czesci",
    ]
    # Raz spacje są w pliku, raz każde słowo stoi osobno, a spację dopisuje czytnik.
    _pdf_z_tekstem(pliki / "ze-spacjami.pdf", [[(60, 700 - 24 * i, t) for i, t in enumerate(akapit)]])
    slowa = []
    for i, t in enumerate(akapit):
        x = 60
        for slowo in t.split():
            slowa.append((x, 700 - 24 * i, slowo))
            x += _szerokosc(slowo) + 6
    _pdf_z_tekstem(pliki / "bez-spacji.pdf", [slowa])
    assert _wiersze_tekstu(okno, "ze-spacjami.pdf") == _wiersze_tekstu(okno, "bez-spacji.pdf") == akapit
    lista = [(60 + 190 * k, 700 - 24 * i, t) for i, (p, q) in enumerate(KWOTY) for k, t in enumerate((p, q))]
    _pdf_z_tekstem(pliki / "kwoty.pdf", [lista])
    assert all(w.count("|") == 1 for w in _wiersze_tekstu(okno, "kwoty.pdf"))


@pytest.mark.parametrize("obrot", [0, 90, 180, 270])
def test_tekst_na_obroconej_stronie_wie_w_ktora_strone_biegnie(okno, pliki, obrot):
    _pdf_z_tekstem(pliki / "obrot.pdf", [[(60, 700, "Termin zwrotu")]], obrot)
    (k,) = _tekst(okno, "obrot.pdf").json()["kawalki"]
    lewo, gora, szer, wys = k["ramka"]
    assert (k["tekst"], k["obrot"]) == ("Termin zwrotu", obrot)
    assert (szer > wys) == (obrot in (0, 180)) and 0 <= lewo < 1 and 0 <= gora < 1


def test_tekst_na_ukos_nie_zaslania_tresci_a_skan_i_zly_plik_mowia_wprost(okno, pliki):
    _pdf_z_tekstem(pliki / "znak.pdf", [[(60, 700, "Kwota do zaplaty")]])
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    w = PdfWriter(clone_from=PdfReader(pliki / "znak.pdf"))
    s = w.pages[0]
    tresc = DecodedStreamObject()
    tresc.set_data(s.get_contents().get_data() + b"\nBT /F1 60 Tf 0.7 0.7 -0.7 0.7 120 150 Tm (WZOR UMOWY) Tj ET")
    s[NameObject("/Contents")] = w._add_object(tresc)
    w.write(pliki / "znak.pdf")
    assert [k["tekst"] for k in _tekst(okno, "znak.pdf").json()["kawalki"]] == ["Kwota do zaplaty"]
    _pdf(pliki / "skan.pdf", 1)
    assert _tekst(okno, "skan.pdf").json() == {"kawalki": [], "skan": True}
    (pliki / "zly.pdf").write_bytes(b"to nie jest pdf")
    (pliki / "taras.txt").write_text("taras", "utf-8")
    assert _tekst(okno, "zly.pdf").status_code == _tekst(okno, "taras.txt").status_code == 422
