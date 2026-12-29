"""Skan i zdjęcie kartki jako tekst i tabela. System Maca zastępuje tu odczyt podstawiony z oryginału, z błędami, jakie
robi prawdziwy; jeden test na końcu pyta prawdziwy system, gdy jest."""

import io
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from openpyxl import load_workbook
from PIL import Image, ImageDraw

from openkamil import kontrola_plikow, tresc_pdf, wyciag, zrodla
from openkamil import pliki as pl
from openkamil import tabele_pliku as tp
from openkamil import tekst_skanu as ts
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401
from tests.test_tabele_pliku import KRATKA, pdf, pismo, towary, zl  # noqa: F401

PRAWDZIWE_MOZNA = ts.mozna
SLOWA = "Umowa najmu lokalu przy ulicy Zielonej w Krakowie zawarta między stronami na czas nieokreślony".split()


def linie_z(plik, nr):
    """Strona oryginału tak, jak oddaje ją system: słowa z rogami pól w ułamkach kartki."""
    dok = pdfium.PdfDocument(plik)
    try:
        szer, wys = dok[nr].get_size()
        wynik = []
        for linia in tp._strona(dok[nr], nr)[0]:
            y, h = linia.y - nr * tp._STRONA, linia.pismo / 0.85
            dol, gora = 1 - (y + 0.2 * h) / wys, 1 - (y - 0.8 * h) / wys
            for pole in linia.pola():
                slowa = [[s.tekst, s.lewo / szer, dol, s.prawo / szer, dol, s.lewo / szer, gora] for s in pole]
                wynik.append([1.0, slowa])
        return wynik
    finally:
        dok.close()


def _na_kartki(plik):
    dok = pdfium.PdfDocument(plik)
    try:
        return [dok[i].render(scale=100 / 72).to_pil().convert("RGB") for i in range(len(dok))]
    finally:
        dok.close()


class System:
    """Podstawiony system: `zmien(ktory_odczyt, strona, slowo)` psuje słowo, None je gubi. `wycinek`: co widać z bliska."""

    def __init__(self, monkeypatch):
        self.oryginal: dict[bytes, Path] = {}
        self.zmien = lambda _j, _nr, t: t
        self.wycinek = ""
        self.razy = []  # numery stron w kolejnych odczytach
        self._teraz: list[tuple[Path, int]] = []
        strony, obraz = ts._strony_pdf, ts._strona_obrazu

        def strony_pdf(plik, numery, tmp):
            self._teraz = [(self.oryginal[plik.read_bytes()], n) for n in numery]
            self.razy.append([n + 1 for n in numery])
            return strony(plik, numery, tmp)

        def strona_obrazu(plik, tmp):
            self._teraz = [(self.oryginal[plik.read_bytes()], 0)]
            return obraz(plik, tmp)

        monkeypatch.setattr(ts, "_strony_pdf", strony_pdf)
        monkeypatch.setattr(ts, "_strona_obrazu", strona_obrazu)
        monkeypatch.setattr(ts, "_rozpoznaj", self.rozpoznaj)
        monkeypatch.setattr(ts, "mozna", lambda: True)
        ts._pamiec.clear()

    def skan(self, oryginal, cel):
        """Ten sam dokument jako same obrazy; `cel` z końcówką .png to zdjęcie pierwszej strony."""
        kartki = _na_kartki(oryginal)
        if cel.suffix == ".pdf":
            kartki[0].save(cel, "PDF", save_all=True, append_images=kartki[1:], resolution=100)
        else:
            kartki[0].save(cel)
        self.oryginal[cel.read_bytes()] = oryginal
        return cel

    def rozpoznaj(self, obrazy, *, wiersze=False):
        wynik = []
        for o in obrazy:
            if not (m := re.fullmatch(r"(\d+)-([01])", o.stem)):
                wynik.append(self._wycinki(o) if self.wycinek else [])
                continue
            plik, nr = self._teraz[int(m[1])]
            linie = []
            for pewnosc, slowa in linie_z(plik, nr):
                nowe = [[t, *w[1:]] for w in slowa if (t := self.zmien(int(m[2]), nr + 1, w[0])) is not None]
                if nowe:
                    linie.append([pewnosc, nowe])
            wynik.append(linie)
        return wynik, True

    def _wycinki(self, o):
        """Ten sam napis w każdym wycinku, między słowami, które program tam dopisał."""
        with Image.open(o) as img:
            wys = img.height
        przed, po = ts._SASIEDZI[int(o.stem[-1])]
        linie = []
        for i in range(round((wys - 40) / ts._WIERSZ)):
            y = 1 - (20 + ts._WIERSZ * (i + 0.5)) / wys
            linie.append(
                [1.0, [[t, x, y, x + 0.1, y, x, y] for t, x in ((przed, 0.1), (self.wycinek, 0.4), (po, 0.8))]]
            )
        return linie


@pytest.fixture
def system(monkeypatch):
    return System(monkeypatch)


def pismo_na(plik, strony):
    from reportlab.pdfgen import canvas

    pl._czcionki()
    c = canvas.Canvas(str(plik), pagesize=(595, 842))
    for linie in strony:
        c.setFont("Kamil", 11)
        for i, t in enumerate(linie):
            c.drawString(60, 780 - 18 * i, t)
        c.showPage()
    c.save()
    return plik


# --- treść ----------------------------------------------------------------------------------------------------------------


def test_skan_na_macu_to_tekst_z_niepewnymi_cyframi_i_strona(tmp_path, system):
    tresc = [" ".join(SLOWA), "Czynsz wynosi 2 450,00 zł, płatny do 10 dnia miesiąca."]
    oryginal = pismo_na(tmp_path / "o.pdf", [tresc, [*tresc[:1], "Kara umowna: 1 500,00 zł, NIP 123-456-78-90."]])
    skan = system.skan(oryginal, tmp_path / "umowa.pdf")
    system.zmien = lambda j, nr, t: "450,80" if (j, nr, t) == (1, 1, "450,00") else t
    tekst = pl.czytaj(skan)
    assert "to skan" in tekst and "na tym Macu" in tekst and "[strona 2]" in tekst
    assert re.search(r"450,.0 \[NIEPEWNE, może „.*450,.0”\]", tekst)  # obie cyfry na widoku
    glowa = tekst.split("[strona 1]")[0]
    assert "strona 1: „" in glowa and "strona 2: NIP 123-456-78-90 nie ma dobrej cyfry kontrolnej" in glowa
    assert "1 500,00 zł" in tekst and "plik_podglad ze strony=[1]" in glowa


def test_bez_systemu_maca_kamil_oglada_strony(tmp_path, wejscie, mcp):  # noqa: F811
    pismo_na(tmp_path / "o.pdf", [["Umowa"], ["Aneks"]])
    kartki = _na_kartki(tmp_path / "o.pdf")
    kartki[0].save(wejscie / "umowa.pdf", "PDF", save_all=True, append_images=kartki[1:])
    narzedzie, *_ = mcp()
    tekst, blad = narzedzie("plik_czytaj", nazwa="umowa.pdf")
    assert not blad and "plik_podglad ze strony=[1, 2]" in tekst
    tekst, blad = narzedzie("tabele_do_excela", pliki=["umowa.pdf"])
    assert blad and "plik_podglad" in tekst and "xlsx_utworz" in tekst


def test_dlugi_skan_idzie_po_kawalku_i_nic_nie_ginie(tmp_path, system, monkeypatch):
    strony = [[f"Paragraf {i}.{j} {' '.join(SLOWA)}" for j in range(8)] for i in range(1, 9)]
    skan = system.skan(pismo_na(tmp_path / "o.pdf", strony), tmp_path / "dlugi.pdf")
    calosc = pl.czytaj(skan, ile=100_000)
    ts._pamiec.clear()
    system.razy.clear()
    czas = iter(range(0, 100_000, 25))  # każda porcja „trwa” tyle, że w wywołaniu mieści się mało stron
    zegar = SimpleNamespace(monotonic=lambda: float(next(czas)))  # tylko w czytaniu skanu, nie w całym programie
    for modul in (ts, tresc_pdf):
        monkeypatch.setattr(modul, "time", zegar)
    kawalki, od = [], 0
    for _ in range(40):
        t = pl.czytaj(skan, od, ile=1500)
        tresc = t.split("\n(…")[0].split("\n(koniec")[0]
        kawalki.append(re.sub(r"\AUWAGA:.*\n", "", tresc) if not tresc.startswith("(do tego") else "")
        if not (m := re.search(r"od_znaku=(\d+)", t)):
            break
        od = int(m[1])
    czytane = [n for x in system.razy for n in x]
    assert czytane == list(range(1, 9))  # każda strona raz, po kolei
    assert max(map(len, system.razy)) <= ts.NARAZ
    razem = "\n".join(kawalki)
    for i in range(1, 9):
        for j in range(8):
            assert razem.count(f"Paragraf {i}.{j} ") == calosc.count(f"Paragraf {i}.{j} ") == 1


def test_dopisek_skanera_nie_udaje_tresci(tmp_path, system):
    from reportlab.pdfgen import canvas

    oryginal = pismo_na(tmp_path / "o.pdf", [["Protokół odbioru z dnia 12.11.2026"]])
    _na_kartki(oryginal)[0].save(tmp_path / "k.png")
    c = canvas.Canvas(str(tmp_path / "s.pdf"), pagesize=(595, 842))
    c.drawImage(str(tmp_path / "k.png"), 0, 0, 595, 842)
    c.drawString(20, 20, "Scanned with an app")
    c.save()
    system.oryginal[(tmp_path / "s.pdf").read_bytes()] = oryginal
    tekst = pl.czytaj(tmp_path / "s.pdf")
    assert "Protokół odbioru z dnia 12.11.2026" in tekst and "Scanned with an app" in tekst


def test_system_sie_potknal_wiec_zostaje_ogladanie(tmp_path, system, monkeypatch):
    skan = system.skan(pismo_na(tmp_path / "o.pdf", [["Umowa"]]), tmp_path / "s.pdf")

    def zepsuty(_, **_k):
        raise ts.BladOdczytu("nie zadziałało")

    monkeypatch.setattr(ts, "_rozpoznaj", zepsuty)
    assert "plik_podglad ze strony=[1]" in pl.czytaj(skan)


def test_obraz_na_ktorym_system_sie_potknal_idzie_jeszcze_raz(monkeypatch):
    razy = []

    def uruchom(obrazy, **_):
        razy.append(obrazy)
        return [None if o == "b" and len(razy) == 1 else [o] for o in obrazy], True

    monkeypatch.setattr(ts, "_uruchom", uruchom)
    assert ts._rozpoznaj(["a", "b", "c"]) == ([["a"], ["b"], ["c"]], True)
    assert razy == [["a", "b", "c"], ["b"]]


def test_zdjecie_dokumentu_daje_obraz_i_tekst(wejscie, mcp, tmp_path, system):  # noqa: F811
    linie = [" ".join(SLOWA), " ".join(SLOWA), "Do zapłaty: 1 230,00 zł"]
    system.skan(pismo_na(tmp_path / "o.pdf", [linie]), wejscie / "kartka.png")
    narzedzie, *_ = mcp()
    tekst, blad = narzedzie("plik_czytaj", nazwa="kartka.png")
    assert not blad and "Obraz jest dołączony" in tekst and "Do zapłaty: 1 230,00 zł" in tekst


def test_zrodlo_ze_skanu_mowi_ze_to_odczyt(tmp_path, system):
    skan = system.skan(pismo_na(tmp_path / "o.pdf", [["Stawka wynosi 23 procent"]]), tmp_path / "s.pdf")
    z = zrodla._pdf(io.BytesIO(skan.read_bytes()), ts.time.monotonic() + 60)
    assert "Stawka wynosi 23 procent" in z.tekst and "odczytany ze skanu" in z.uwaga


def test_kontrola_gotowego_pliku_nie_czyta_skanow(tmp_path, system):
    skan = system.skan(pismo_na(tmp_path / "o.pdf", [["Umowa"]]), tmp_path / "s.pdf")
    kontrola_plikow.sprawdz(skan) if hasattr(kontrola_plikow, "sprawdz") else None
    pl.czytaj(skan, skany=False)
    assert system.razy == []


# --- tabele ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("wyglad", [[KRATKA], []])
def test_tabela_ze_skanu_jest_jak_w_oryginale(tmp_path, pismo, system, wyglad):  # noqa: F811
    wiersze, dane, _ = towary(pismo, 40)
    skan = system.skan(pdf(tmp_path / "o.pdf", dane, pismo, wyglad), tmp_path / "s.pdf")
    # nagłówek na drugiej stronie system odczytał inaczej, a „Śruba” raz bez kreski
    system.zmien = lambda j, nr, t: "llość" if (nr, t) == (2, "Ilość") else "Sruba" if (j, t) == (0, "Śruba") else t
    o = tp.czytaj(skan)
    assert o.ze_skanu == [1, 2] and not o.watpliwe
    (t,) = o.tabele
    assert t.wiersze[:-1] == wiersze
    assert tp.sprawdz(t)[0] and not tp.sprawdz(t)[1]


def test_niepewna_kwota_jest_zolta_z_numerem_strony(wejscie, mcp, tmp_path, pismo, system):  # noqa: F811
    wiersze, dane, _ = towary(pismo, 40)
    system.skan(pdf(tmp_path / "o.pdf", dane, pismo, [KRATKA]), wejscie / "cennik.pdf")
    zla = wiersze[4][4]
    system.zmien = lambda j, _nr, t: zla[:-1] + "3" if (j, t) == (1, zla) else t
    narzedzie, _, p = mcp()
    tekst, blad = narzedzie("tabele_do_excela", pliki=["cennik.pdf"])
    assert not blad and "odczytane ze skanu" in tekst and "strona 1: „" in tekst
    ws = load_workbook(next(p.katalog_wynikow().glob("*.xlsx"))).active
    zolte = [c for r in ws.iter_rows() for c in r if c.comment]
    assert len(zolte) == 1 and zolte[0].row == 6 and "strona 1" in zolte[0].comment.text
    assert zolte[0].fill.fgColor.rgb.endswith(tp.ZOLTY.strip("#"))
    assert zla in f"{zl(zolte[0].value)} {zolte[0].comment.text}"


def test_tabela_ze_zdjecia_i_wyciag_ze_skanu(tmp_path, pismo, system):  # noqa: F811
    dane = [["Data", "Opis", "Kwota", "Saldo"]]
    saldo = 1000
    for i in range(1, 13):
        saldo += (kwota := 100 * i * (-1) ** i)
        dane.append([f"{i:02}.11.2026", f"Przelew faktura FV/{i}/2026", zl(kwota), zl(saldo)])
    oryginal = pdf(tmp_path / "o.pdf", dane, pismo, [KRATKA])
    for nazwa in ("wyciag.pdf", "wyciag.png"):
        skan = system.skan(oryginal, tmp_path / nazwa)
        (t,) = tp.czytaj(skan).tabele
        assert [w[0] for w in t.wiersze] == [w[0] for w in dane[1:]]
        w = wyciag.wczytaj(skan)
        assert len(w.ruchy) == 12 and any("skan" in u for u in w.uwagi)


def test_dlugi_skan_z_tabela_mowi_ze_to_nie_koniec(tmp_path, pismo, system, monkeypatch):  # noqa: F811
    skan = system.skan(pdf(tmp_path / "o.pdf", towary(pismo, 260)[1], pismo, [KRATKA]), tmp_path / "s.pdf")
    monkeypatch.setattr(tp, "CZAS_SKANU_S", 0)
    ile = 0
    for _ in range(10):
        try:
            o = tp.czytaj(skan)
        except BladPamieci as e:
            assert "jeszcze raz" in str(e)
            continue
        assert len(o.ze_skanu) > ile
        ile = len(o.ze_skanu)
        if not o.dalej:
            break
        assert any("Wywołaj to samo jeszcze raz" in u for u in tp.skany(o))
    assert len(o.tabele) == 1 and len(o.tabele[0].wiersze) == 261


def test_uwaga_w_komorce_jest_w_jezyku_osoby():
    assert tp._komentarz("strona 2: może też być „1,08”", True) == "Check with the scan, page 2: could also be „1,08”"
    assert tp._komentarz("strona 2: widać słabo", False) == "Sprawdź ze skanem, strona 2: widać słabo"


def test_niepewne_komorki_z_wielu_plikow_zostaja_przy_swoich_wierszach():
    a = tp.Tabela(["Nazwa", "Kwota"], [["Lis", "1,00"], ["Bąk", "2,00"]], [1])
    b = tp.Tabela(["Nazwa", "Kwota"], [["Żuk", "3,00"], ["Kos", "4,00"]], [1])
    b.niepewne = {(1, 1): "strona 1"}
    (k,) = tp.zloz_karty([("a.pdf", [a]), ("b.pdf", [b])])
    ((wiersz, kol),) = k.tabela.niepewne
    assert k.tabela.wiersze[wiersz][kol] == "4,00"


# --- części ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "razem"),
    [
        ("Sruba", "Śruba", "Śruba"),
        ("pom iedzy", "pomiędzy", "pomiędzy"),
        ("Łódz", "Lódź", "Łódź"),
        ("Lipa", "Lira", None),
        ("rok", "roku", None),
    ],
)
def test_dwa_odczyty_slowa(a, b, razem):
    assert ts._litery(a, b) == razem


@pytest.mark.parametrize(
    ("tekst", "zle"),
    [
        ("NIP: 526-000-12-46", False),
        ("NIP: 526-000-12-45", True),
        ("PL61 1090 1014 0000 0712 1981 2874", False),
        ("61 1090 1014 0000 0712 1981 2875", True),
        ("termin 31.02.2026", True),
        ("termin 28.02.2026", False),
        ("PESEL 44051401359", False),
        ("PESEL 44051401358", True),
    ],
)
def test_numery_z_cyfra_kontrolna(tekst, zle):
    assert bool(ts.bledne_numery(tekst)) is zle


def test_kreski_a_nie_litery_i_tlo():
    img = Image.new("L", (1654, 2339), 250)
    d = ImageDraw.Draw(img)
    d.rectangle((100, 100, 1500, 180), fill=200)  # tło nagłówka
    for y in (300, 400, 500):
        d.line((100, y, 1500, y), fill=60, width=2)
    d.line((800, 300, 800, 500), fill=60, width=2)
    for i in range(40):
        d.text((120 + 30 * i, 600), "mW", fill=0)
    poziome, pionowe = ts._kreski(img, 200 / 72)
    assert [round(y * 200 / 72, -1) for y, *_ in sorted(poziome)] == [300, 400, 500]
    assert len(pionowe) == 1 and abs(pionowe[0][0] * 200 / 72 - 800) < 4


@pytest.mark.parametrize("krzywo", [0.6, -0.45, 0])
def test_krzywa_kartka_prostuje_sie_z_obrazu(tmp_path, krzywo):
    img = Image.new("L", (1654, 2339), 255)
    d = ImageDraw.Draw(img)
    for i in range(30):
        for x in range(150, 1500, 90):
            d.rectangle((x, 200 + 60 * i, x + 60, 220 + 60 * i), fill=30)
    img.rotate(krzywo, fillcolor=255, resample=Image.Resampling.BICUBIC).save(tmp_path / "k.png")
    assert abs(ts.math.degrees(ts._dokladny_kat(tmp_path / "k.png", 0.0)) + krzywo) <= 0.1


def test_zakresy_stron():
    assert tresc_pdf.zakresy([1, 2, 3, 7]) == "1-3, 7"


@pytest.mark.skipif(sys.platform != "darwin", reason="rozpoznawanie tekstu macOS")
@pytest.mark.naprawde_na_macu
def test_prawdziwy_system_czyta_skan(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "mozna", PRAWDZIWE_MOZNA)
    linie = [" ".join(SLOWA), "Numer konta 61 1090 1014 0000 0712 1981 2874", "Do zapłaty 1 234,56 zł do 15.12.2026"]
    kartka = _na_kartki(pismo_na(tmp_path / "o.pdf", [linie]))[0]
    kartka.save(tmp_path / "s.pdf", "PDF", resolution=100)
    try:
        (s,) = ts.strony(tmp_path / "s.pdf", [1])
    except ts.BladOdczytu:
        pytest.skip("ten Mac nie ma rozpoznawania tekstu")
    assert "61 1090 1014 0000 0712 1981 2874" in s.tekst and "1 234,56" in s.tekst and "15.12.2026" in s.tekst
