"""Dane na skanie, zdjęciu i obrazku w PDF-ie: program sam je znajduje i zakrywa, a gdy nie może, mówi, co obejrzeć."""

import io
import json
import subprocess

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from openkamil import pliki as pl
from openkamil import podglad_plikow, tekst_skanu, zamazywanie, zamazywanie_skanow
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików
from tests.test_tekst_skanu import PRAWDZIWE_MOZNA, System, pismo_na

PESEL = "02210112348"  # wymyślony, z poprawną cyfrą kontrolną
KONTO = "61 1090 1014 0000 0712 1981 2874"  # przykładowy numer z dokumentacji IBAN


@pytest.fixture
def system(monkeypatch):
    s = System(monkeypatch)
    tekst_skanu._odczyty.clear()
    # gotową stronę czyta się już zamazaną: tu nic na niej nie zostało, chyba że test powie inaczej
    s.gotowa = []
    dawne = s.rozpoznaj

    def rozpoznaj(obrazy, *, wiersze=False):
        if [o.stem for o in obrazy] == ["gotowe"]:
            return [s.gotowa.pop(0) if s.gotowa else []], True
        return dawne(obrazy)

    monkeypatch.setattr(tekst_skanu, "_rozpoznaj", rozpoznaj)
    return s


def _slowa(*linie, x=0.1, y=0.9, pismo=0.02):
    """Odczyt: każda linia to napis albo (napis, x, y); litery mają po 1% szerokości kartki."""
    wynik = []
    for i, linia in enumerate(linie):
        t, x0, y0 = linia if isinstance(linia, tuple) else (linia, x, y - i * 0.03)
        slowa = []
        for s in t.split(" "):
            slowa.append([s, x0, y0, x0 + 0.01 * len(s), y0, x0, y0 + pismo])
            x0 += 0.01 * (len(s) + 1)
        wynik.append([1.0, slowa])
    return wynik


def _znajdz(teksty, rodzaje, *odczyty):
    s = zamazywanie_skanow.znajdz(
        tekst_skanu.Odczyty(1, 595.0, 842.0, list(odczyty)), zamazywanie._gladkie(teksty), rodzaje
    )
    return [(m.co, " ".join(x.tekst for x in m.slowa)) for m in s.miejsca], [t for _, t in s.podobne]


@pytest.mark.parametrize(
    ("teksty", "rodzaje", "linie", "ile"),
    [
        (["Anna Wzorcowa"], [], ["z Anna Wzorcowa, a dalej"], 1),
        (["Łukasz Żak"], [], ["tukasz Zak"], 1),  # zgubione ogonki i „ł” jako „t”
        (["Anna"], [], ["Joanna została"], 0),
        (["Wzorcow*"], [], ["AnnaWzorcowej"], 1),  # odczyt skleił słowa
        (["Anna"], [], ["|Anna| 12"], 1),  # kreska tabeli przyklejona do słowa
        (["Marian Tomczyk"], [], ["Marian", "Tomczyk"], 1),  # przełamane na dwa wiersze
        (["Anna Wzorcowa"], [], [("Anna", 0.1, 0.9), ("Wzorcowa", 0.6, 0.9)], 1),  # dwie kratki tabeli
        ([], ["PESEL"], ["PESEL: O22lO112348"], 1),
        ([], ["PESEL"], ["nr 02210112349"], 1),  # zła cyfra kontrolna to może być błąd odczytu
        ([], ["PESEL"], ["PESEL: 0221011234"], 1),  # odczyt zgubił cyfrę
        ([], ["PESEL"], ["NIP 5260250274, faktura 12345"], 0),
        ([], ["numer konta"], ["konto 61 1090 1014 0000", "0712 1981 2874 bank"], 1),
        ([], ["e-mail"], ["pisz: jan.nowak©firma.pl dziś"], 1),
        ([], ["telefon"], ["tel. 6O0 7OO 800"], 1),
        (["2 800,00"], [], ["razem 2 600,00 zł"], 0),
    ],
)
def test_czego_szukam_w_odczycie(teksty, rodzaje, linie, ile):
    odczyt = _slowa(*linie)
    miejsca, _ = _znajdz(teksty, rodzaje, odczyt, odczyt)
    assert len(miejsca) == ile, miejsca


def test_podobne_slowo():
    a, b = _slowa("Jan Kowalska"), _slowa("Jan Kowalski")
    assert _znajdz(["Kowalski"], [], a, a) == ([], ["Kowalska"])  # oba widzą to samo: inna osoba, więc tylko mówię
    assert len(_znajdz(["Kowalski"], [], a, b)[0]) == 1
    c, d = _slowa("Pan Xomczyk", "dalej"), _slowa("Pan Xomczak", "dalej")
    assert _znajdz(["Tomczyk"], [], c, d) == ([("Tomczyk", "Xomczyk")], [])  # odczyty się spierają: zakrywam
    e, f = _slowa("pan Xarian", "Tomczyk"), _slowa("pan Yarian", "Tomczyk")
    assert _znajdz(["Marian Tomczyk"], [], e, f)[0]  # to samo złamane na dwa wiersze


def _czarne(plik, x0, y0, x1, y1):
    """Jaka część prostokąta (w punktach, od dołu kartki 595 × 842) jest czarna."""
    if plik.suffix == ".pdf":
        img = Image.open(io.BytesIO(podglad_plikow.podglad(plik, [1]).dane)).convert("L")
    else:
        img = Image.open(plik).convert("L")
    k = img.height / 842
    k = img.crop(tuple(round(v * k) for v in (x0, 842 - y1, x1, 842 - y0)))
    return sum(k.histogram()[:50]) / (k.width * k.height)


def _umowa(p, linie=("Umowa z panem", "Marian Tomczyk", f"PESEL {PESEL}", "Kwota 2 800,00")):
    pl._czcionki()
    c = canvas.Canvas(str(p), pagesize=(595, 842))
    c.setFont("Kamil", 12)
    for i, t in enumerate(linie):
        c.drawString(80, 700 - 40 * i, t)
    c.showPage()
    c.save()
    return p


@pytest.mark.parametrize("nazwa", ["Skan.pdf", "Zdjęcie.png"])
def test_skan_i_zdjecie_same_z_tekstow(mcp, wejscie, system, tmp_path, nazwa):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    system.skan(_umowa(tmp_path / "o.pdf"), wejscie / nazwa)
    tekst, blad = narzedzie("pdf_zamaz", nazwa=nazwa, teksty=["Marian Tomczyk"], rodzaje=["PESEL"])
    assert not blad, tekst
    assert "Marian Tomczyk” 1×" in tekst and "PESEL” 1×" in tekst
    [plik] = praca.pliki
    assert _czarne(plik, 82, 658, 170, 668) > 0.95 and _czarne(plik, 125, 618, 195, 628) > 0.95
    assert _czarne(plik, 80, 575, 200, 592) < 0.4 and _czarne(plik, 80, 695, 200, 712) < 0.4


def test_obrazek_obok_tekstu(tmp_path, system):
    """Dowód wklejony na stronę z tekstem: warstwa tekstu go nie zna, więc bez czytania obrazu dane by zostały."""
    system.skan(_umowa(tmp_path / "o.pdf"), tmp_path / "dowod.png")
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    c.drawImage(ImageReader(str(tmp_path / "dowod.png")), 0, 0, 595, 842)
    c.drawString(80, 100, "Zalacznik do umowy numer jeden")
    c.showPage()
    c.drawString(80, 100, "Druga strona bez obrazka")
    c.save()
    system.oryginal[(tmp_path / "a.pdf").read_bytes()] = tmp_path / "o.pdf"
    w = zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Marian Tomczyk"], [], [])
    assert w.strony == [1] and system.razy == [[1]]
    assert _czarne(tmp_path / "b.pdf", 82, 658, 170, 668) > 0.95


def test_bez_odczytu_ostrzega_o_obrazkach(tmp_path):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    c.drawImage(ImageReader(Image.new("RGB", (300, 200), "gray")), 50, 50, 300, 200)
    c.drawString(80, 600, "Umowa z Marian Tomczyk")
    c.save()
    w = zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Tomczyk"], [], [])
    assert any("Na stronach 1 są też obrazki" in u and "plik_podglad" in u for u in w.uwagi)


def test_co_zostalo_po_zamazaniu_tez_zakrywa(tmp_path, system):
    system.skan(_umowa(tmp_path / "o.pdf"), tmp_path / "a.pdf")
    system.gotowa = [_slowa(("Tomczyk", 0.5, 0.2))]
    zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Tomczyk"], [], [])
    assert _czarne(tmp_path / "b.pdf", 300, 170, 336, 182) > 0.95
    tekst_skanu._odczyty.clear()
    system.gotowa = [_slowa(("Tomczyk", 0.5, 0.2 + i / 10)) for i in range(3)]
    with pytest.raises(BladPamieci, match="na stronie 1 nadal.*Tomczyk.*obszary"):
        zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "c.pdf", ["Tomczyk"], [], [])
    assert not (tmp_path / "c.pdf").exists()


def test_dlugi_skan_idzie_dalej_od_miejsca_w_ktorym_skonczyl(tmp_path, system, monkeypatch):
    pismo_na(tmp_path / "o.pdf", [[f"Marian Tomczyk {i}"] for i in range(5)])
    system.skan(tmp_path / "o.pdf", tmp_path / "a.pdf")
    monkeypatch.setattr(zamazywanie_skanow, "CZAS_S", -1)  # każde wywołanie robi najwyżej jedną porcję
    bledy = []
    for _ in range(12):
        try:
            w = zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Tomczyk"], [], [])
            break
        except BladPamieci as e:
            bledy.append(str(e))
            assert "jeszcze raz tak samo" in str(e) and not (tmp_path / "b.pdf").exists()
            if "sprawdziłem" in str(e):
                monkeypatch.setattr(zamazywanie_skanow, "CZAS_S", 60)
    assert w.strony == [1, 2, 3, 4, 5]
    assert "przeczytałem 3 z 5" in bledy[0] and "wszystkie strony" in bledy[-1]
    assert system.razy == [[1, 2, 3], [4, 5]]  # żadnej strony drugi raz


def test_nic_nie_znalazl(tmp_path, system):
    system.skan(_umowa(tmp_path / "o.pdf"), tmp_path / "a.pdf")
    system.skan(_umowa(tmp_path / "o.pdf"), tmp_path / "a.png")
    with pytest.raises(BladPamieci, match="nic nie znalazłem.*„Tomczyk” \\(str. 1\\).*obszary"):
        zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Tomczak"], [], [])
    with pytest.raises(BladPamieci, match="nic nie znalazłem.*„Tomczyk”.*obszary"):
        zamazywanie.zamaz_zdjecie(tmp_path / "a.png", tmp_path / "b.png", [], ["Tomczak"], [])


def test_odczyt_zawiodl(tmp_path, monkeypatch):
    _umowa(tmp_path / "o.pdf")
    monkeypatch.setattr(tekst_skanu, "mozna", lambda: True)

    def psuje(*_a, **_k):
        raise subprocess.TimeoutExpired("x", 1)

    system = System(monkeypatch)
    system.skan(tmp_path / "o.pdf", tmp_path / "a.pdf")
    monkeypatch.setattr(tekst_skanu, "_rozpoznaj", tekst_skanu._uruchom)
    monkeypatch.setattr(tekst_skanu.subprocess, "run", psuje)
    # Windows czyta własnym programem, nie przez `subprocess.run`
    monkeypatch.setattr(tekst_skanu.tekst_skanu_windows, "stan", lambda: {"jezyk": "pl-PL", "bok": 0})
    monkeypatch.setattr(tekst_skanu.tekst_skanu_windows, "_wywolaj", psuje)
    tekst_skanu._odczyty.clear()
    with pytest.raises(BladPamieci, match="(nie zadziałało|nie ma programu).*Strony 1 to obraz.*obszary"):
        zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Tomczyk"], [], [])


# Samo rozpoznawanie tekstu macOS, bez kodu Kamila: czy system w tej chwili w ogóle czyta ten obraz.
_SAM_MACOS = """
ObjC.import('Vision');
function run([sciezka]) {
  const prosba = $.VNRecognizeTextRequest.alloc.init;
  const obraz = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(sciezka), $({}));
  return obraz.performRequestsError($([prosba]), null) ? 'czyta' : 'nie czyta';
}
"""


def _macos_nie_czyta(obraz):
    r = subprocess.run(  # noqa: S603 - stałe argv i obraz z folderu tymczasowego
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", _SAM_MACOS, str(obraz)],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,  # błąd w samej próbie to nie awaria systemu
    )
    return r.stdout.strip() == "nie czyta"


@pytest.mark.skipif(not PRAWDZIWE_MOZNA(), reason="rozpoznawanie tekstu jest tylko na Macu")
@pytest.mark.naprawde_na_macu
def test_prawdziwy_mac_krzywy_skan(tmp_path, monkeypatch):
    monkeypatch.setattr(tekst_skanu, "mozna", PRAWDZIWE_MOZNA)
    _umowa(tmp_path / "o.pdf", ("Umowa z Łukaszem i Zofią", "Łukasz Żółkiewski", f"konto {KONTO}", "Kwota 2 800,00"))
    dok = podglad_plikow._otworz_pdf(tmp_path / "o.pdf")
    kartka = dok[0].render(scale=2).to_pil().convert("L")
    dok.close()
    kartka.rotate(2, expand=True, fillcolor=255).save(tmp_path / "a.pdf", "PDF", resolution=144)
    try:
        w = zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Łukasz Żółkiewski"], ["numer konta"], [])
    except BladPamieci as e:
        # macOS czasem przez chwilę nie wczytuje swojego modelu (E5RT, Code: 13). Pomijam tylko wtedy, gdy Kamil otwarcie
        # odmówił i nic nie oddał, a sam system też nie czyta. Gdy system czyta, a Kamil nie, test jest czerwony.
        kartka.rotate(2, expand=True, fillcolor=255).save(tmp_path / "proba.png")
        odmowil = "system nie umiał odczytać" in str(e) and not (tmp_path / "b.pdf").exists()
        if odmowil and _macos_nie_czyta(tmp_path / "proba.png"):
            pytest.skip(f"macOS teraz sam nie rozpoznaje tekstu, a Kamil odmówił i nic nie zamazał: {e}")
        raise
    assert len(w.znalezione) == 2, w
    dok = podglad_plikow._otworz_pdf(tmp_path / "b.pdf")
    tekst = json.dumps(tekst_skanu.gdzie_slowa_na(dok[0].render(scale=2).to_pil()).odczyty, ensure_ascii=False)
    dok.close()
    assert "Kwota" in tekst and "kiewski" not in tekst and "1981" not in tekst
