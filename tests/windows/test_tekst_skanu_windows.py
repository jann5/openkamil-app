"""Prawdziwy czytnik Windowsa na małym obrazku. Na serwerze testowym jest tylko angielski, więc sprawdzam liczby i
słowa bez ogonków. Błąd wypisuje, co Windows umie, i cały błąd PowerShella."""

import platform
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import tekst_skanu as ts  # noqa: E402
from openkamil import tekst_skanu_windows as tw  # noqa: E402

PRAWDZIWE_MOZNA = ts.mozna


def kartka(cel, linie):
    czcionka = ImageFont.truetype(str(Path(ts.__file__).parent / "czcionki" / "DejaVuSans.ttf"), 44)
    img = Image.new("L", (1600, 120 + 90 * len(linie)), 255)
    rysunek = ImageDraw.Draw(img)
    for i, (lewa, prawa) in enumerate(linie):
        rysunek.text((80, 60 + 90 * i), lewa, font=czcionka, fill=0)
        rysunek.text((1100, 60 + 90 * i), prawa, font=czcionka, fill=0)
    img.save(cel)
    return cel


def test_odczyt_malej_kartki(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "mozna", PRAWDZIWE_MOZNA)
    plik = kartka(
        tmp_path / "Zażółć faktura.png",
        [("Invoice number 2024/117", "Total"), ("Transport service", "1234.50"), ("Office supplies", "87.20")],
    )
    opis = (platform.version(), tw.powershell())
    try:
        surowy = tw._wywolaj([str(plik)])
    except Exception as e:  # noqa: BLE001 - chcę zobaczyć cały błąd PowerShella
        pytest.fail(f"{opis} {e!r} stderr={getattr(e, 'stderr', b'')[-2000:]!r}")
    assert surowy["jezyk"], (opis, surowy)
    assert surowy["strony"][0], (opis, surowy)
    assert ts.mozna()
    s = ts.obraz(plik)
    tekst = s.tekst
    for slowo in ("Invoice", "2024/117", "1234.50", "87.20", "supplies"):
        assert slowo in tekst, (opis, surowy["jezyk"], tekst, surowy["strony"][0])
    linia = next(x for x in s.czyste_linie() if "1234.50" in x)
    assert "Transport" in linia and "|" in linia, (opis, tekst)
