"""Zdjęcia i obrazy od ludzi: obróbka (obrazy.py), plik_czytaj z obrazem w wyniku MCP i obraz w wywołaniu CLI
(Claude: wiadomość stream-json na stdin, Codex: --image=). Bez prawdziwego modelu: CLI to atrapa z testów."""

import base64
import io
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from openkamil import config, narzedzia, obrazy, strony_pdf
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.providers import AccountStore, AgyAdapter, ClaudeAdapter, CodexAdapter, RunRequest


def new_store():
    return AccountStore(Path(tempfile.mkdtemp(prefix="kamil-test-")) / "konta")


def zapisz(p: Path, img: Image.Image, fmt: str, **kw) -> Path:
    img.save(p, fmt, **kw)
    return p


def kolor(w=400, h=300, c=(200, 30, 30)) -> Image.Image:
    return Image.new("RGB", (w, h), c)


def otworz(dane: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(dane))
    img.load()
    return img


def heic(p: Path) -> Path | None:
    """Prawdziwy HEIC: przez pillow_heif (CI po uv sync) albo sips (macOS). Nic z tych: None."""
    try:
        from pillow_heif import register_heif_opener
    except ImportError:
        sips = shutil.which("sips") if sys.platform == "darwin" else None
        if sips is None:
            return None
        jpg = zapisz(p.with_suffix(".jpg"), kolor(600, 400), "JPEG")
        subprocess.run([sips, "-s", "format", "heic", str(jpg), "--out", str(p)], capture_output=True, check=True)  # noqa: S603
        jpg.unlink()
        return p
    register_heif_opener()
    return zapisz(p, kolor(600, 400), "HEIF")


# --- obróbka ----------------------------------------------------------------------------------------------------------
def test_maly_jpg_idzie_bez_zmian(tmp_path):
    p = zapisz(tmp_path / "paragon.jpg", kolor(), "JPEG", quality=90)
    o = obrazy.przygotuj(p)
    assert (o.dane, o.mime, o.szer, o.wys, o.zmiany) == (p.read_bytes(), "image/jpeg", 400, 300, ())
    assert o.opis() == "paragon.jpg, 400×300 px"


def test_duzy_obraz_pomniejszony_do_2000_px(tmp_path):
    p = zapisz(tmp_path / "tablica.png", kolor(4000, 1000), "PNG")
    o = obrazy.przygotuj(p)
    img = otworz(o.dane)
    assert img.size == (2000, 500) == (o.szer, o.wys)
    assert "pomniejszony z 4000×1000 px" in o.opis()


def test_zdjecie_obrocone_wedlug_exif(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6  # aparat trzymany pionowo: obrót o 90°
    p = zapisz(tmp_path / "faktura.jpg", kolor(400, 300), "JPEG", exif=exif.tobytes())
    o = obrazy.przygotuj(p)
    assert otworz(o.dane).size == (300, 400) and o.mime == "image/jpeg"
    assert "obrócony według EXIF" in o.zmiany


def test_gif_daje_pierwsza_klatke(tmp_path):
    klatki = [kolor(100, 80, (255, 0, 0)), kolor(100, 80, (0, 0, 255))]
    p = tmp_path / "animacja.gif"
    klatki[0].save(p, "GIF", save_all=True, append_images=klatki[1:], duration=100)
    o = obrazy.przygotuj(p)
    img = otworz(o.dane).convert("RGB")
    r, _, b = img.getpixel((50, 40))
    assert r > 200 and b < 50  # pierwsza klatka (czerwona), nie druga
    assert "pierwsza klatka z 2" in o.zmiany


def test_webp_na_jpg_a_przezroczysty_png_zostaje_png(tmp_path):
    o = obrazy.przygotuj(zapisz(tmp_path / "wykres.webp", kolor(), "WEBP"))
    assert o.mime == "image/jpeg" and o.rozszerzenie == ".jpg" and otworz(o.dane).format == "JPEG"
    logo = Image.new("RGBA", (3000, 100), (0, 0, 0, 0))
    o = obrazy.przygotuj(zapisz(tmp_path / "logo.png", logo, "PNG"))
    assert o.mime == "image/png" and otworz(o.dane).mode == "RGBA" and o.szer == 2000


def test_heic_zamieniony_na_jpg(tmp_path):
    p = heic(tmp_path / "IMG_0001.heic")
    if p is None:
        pytest.skip("brak pillow_heif i sips: nie ma czym zrobić próbki HEIC")
    assert obrazy.rozszerzenie(p.read_bytes()[:16]) == ".heic"
    o = obrazy.przygotuj(p)
    assert o.mime == "image/jpeg" and otworz(o.dane).format == "JPEG" and (o.szer, o.wys) == (600, 400)
    assert "HEIC zamieniony na JPG" in o.zmiany


def test_heic_bez_konwertera_mowi_co_dalej(tmp_path, monkeypatch):
    p = tmp_path / "IMG_0002.heic"
    p.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64)
    monkeypatch.setitem(sys.modules, "pillow_heif", None)  # import pillow_heif: ImportError
    monkeypatch.setattr(obrazy.shutil, "which", lambda _: None)
    with pytest.raises(BladPamieci, match="nie umiem tu zamienić na JPG; poproś o JPG albo PNG"):
        obrazy.przygotuj(p)


def test_wynik_miesci_sie_w_limicie_bajtow(tmp_path, monkeypatch):
    szum = Image.effect_noise((1800, 1800), 120).convert("RGB")  # szum: JPEG się prawie nie kompresuje
    p = zapisz(tmp_path / "szum.png", szum, "PNG")
    monkeypatch.setattr(obrazy, "MAX_BAJTOW", 300_000)
    o = obrazy.przygotuj(p)
    assert len(o.dane) <= 300_000 and o.mime == "image/jpeg"


def test_za_duzy_plik_i_za_duzo_pikseli(tmp_path, monkeypatch):
    p = zapisz(tmp_path / "wielki.png", kolor(300, 300), "PNG")
    monkeypatch.setattr(obrazy, "MAX_ROZMIAR_PLIKU", 10)
    with pytest.raises(BladPamieci, match="ponad 20 MB"):
        obrazy.przygotuj(p)
    monkeypatch.setattr(obrazy, "MAX_ROZMIAR_PLIKU", 20 * 1024 * 1024)
    monkeypatch.setattr(obrazy, "MAX_PIKSELI", 1000)
    with pytest.raises(BladPamieci, match="300×300 px, za dużo"):
        obrazy.przygotuj(p)


@pytest.mark.parametrize("tryb", ["I;16", "I;16B"])
def test_skan_16_bitowy_nie_robi_sie_bialy(tmp_path, tryb):
    img = Image.frombytes(tryb, (2, 1), (20000).to_bytes(2, "big" if tryb[-1] == "B" else "little") * 2).resize(
        (60, 80)
    )
    p = zapisz(tmp_path / "skan.tiff", img, "TIFF")
    assert Image.open(p).mode == tryb
    piksel = otworz(obrazy.przygotuj(p).dane).getpixel((30, 40))
    assert all(abs(k - 78) <= 2 for k in piksel)
    strona = strony_pdf._ze_zdjecia(p).pages[0].images[0].image
    assert abs(strona.convert("L").getpixel((strona.width // 2, strona.height // 2)) - 78) <= 2


def test_skan_wielostronicowy_mowi_jak_obejrzec_reszte(tmp_path):
    p = zapisz(tmp_path / "umowa.tif", kolor(), "TIFF", save_all=True, append_images=[kolor(c=(0, 0, 0))])
    o = obrazy.przygotuj(p)
    assert o.mime == "image/jpeg" and "strona 1 z 2" in str(o.zmiany) and "pdf_strony" in str(o.zmiany)
    assert len(strony_pdf._ze_zdjecia(p).pages) == 2


def test_bmp_i_tiff_rozpoznane_po_tresci(tmp_path):
    for nazwa, fmt in (("a.bmp", "BMP"), ("b.tif", "TIFF")):
        p = zapisz(tmp_path / nazwa, kolor(), fmt)
        assert obrazy.rozszerzenie(p.read_bytes()[:16]) == {"BMP": ".bmp", "TIFF": ".tiff"}[fmt]
        assert otworz(obrazy.przygotuj(p).dane).size == (400, 300)


def test_uszkodzony_obraz_to_jasny_blad(tmp_path):
    p = tmp_path / "zepsuty.jpg"
    p.write_bytes(b"to nie jest obraz")
    with pytest.raises(BladPamieci, match="nie udało się otworzyć .*poproś o JPG albo PNG"):
        obrazy.przygotuj(p)


def test_rozpoznanie_po_bajtach(tmp_path):
    b = io.BytesIO()
    for fmt, roz in (("JPEG", ".jpg"), ("PNG", ".png"), ("GIF", ".gif"), ("WEBP", ".webp")):
        b = io.BytesIO()
        kolor(10, 10).save(b, fmt)
        assert obrazy.rozszerzenie(b.getvalue()) == roz
    assert obrazy.rozszerzenie(b"\x00\x00\x00\x18ftypmif1") == ".heic"
    assert obrazy.rozszerzenie(b"%PDF-1.7") is None


def test_czytaj_obrazu_jako_tekstu_wskazuje_plik_czytaj(tmp_path):
    p = zapisz(tmp_path / "zrzut.png", kolor(), "PNG")
    assert {".jpg", ".png", ".heic", ".webp", ".gif"} <= obrazy.OBRAZY
    with pytest.raises(BladPamieci, match="to obraz, nie tekst: obejrzysz go przez plik_czytaj"):
        pl.czytaj(p)


# --- na start: kopie w katalogu pracy i dopisek do polecenia -------------------------------------------------------
def test_na_start_robi_kopie_i_dopisek_mowi_gdzie_leza(tmp_path):
    wejscie, cwd = tmp_path / "zalaczniki", tmp_path / "praca"
    wejscie.mkdir()
    cwd.mkdir()
    zapisz(wejscie / "paragon.webp", kolor(), "WEBP")
    zapisz(wejscie / "wykres.png", kolor(3000, 1500), "PNG")
    (wejscie / "faktury.csv").write_text("a,b\n")
    (wejscie / "zepsuty.jpg").write_bytes(b"nic")
    w = obrazy.na_start(wejscie, cwd)
    assert sorted(Path(s).name for s in w.sciezki) == [
        "paragon.jpg",
        "wykres.jpg",
    ]  # PNG bez przezroczystości po pomniejszeniu: JPG
    assert all(Path(s).parent == cwd / "obrazy" and Path(s).is_file() for s in w.sciezki)
    assert otworz((cwd / "obrazy" / "wykres.jpg").read_bytes()).size == (2000, 1000)
    d = w.dopisek(dolaczone_widac=True, narzedzia=True)
    assert "Obrazy z tej wiadomości są dołączone do niej i widzisz je" in d and "folderze obrazy/" in d
    assert "wykres.png, 2000×1000 px, pomniejszony z 3000×1500 px" in d
    assert "Nie otworzyłem obrazu: obrazu „zepsuty.jpg” nie udało się otworzyć" in d


def test_na_start_ponad_limit_i_dostawca_bez_obrazow_otwiera_plik_czytaj(tmp_path):
    wejscie, cwd = tmp_path / "zalaczniki", tmp_path / "praca"
    wejscie.mkdir()
    for i in range(3):
        zapisz(wejscie / f"zdjecie{i}.jpg", kolor(), "JPEG")
    w = obrazy.na_start(wejscie, cwd, ile=2)
    assert len(w.dolaczone) == 2 and len(w.pozostale) == 1
    d = w.dopisek(dolaczone_widac=True, narzedzia=True)
    assert f"Obrazy {w.pozostale[0]}: otwórz je plik_czytaj" in d
    d = w.dopisek(dolaczone_widac=False, narzedzia=True)  # np. Gemini: nic nie widzi od razu
    assert "widzisz je" not in d and "otwórz je plik_czytaj" in d and "zdjecie0.jpg" in d
    assert obrazy.na_start(None, cwd).dopisek(dolaczone_widac=True, narzedzia=True) == ""


# --- plik_czytaj: obraz w wyniku narzędzia (blok image w MCP) --------------------------------------------------------
@pytest.fixture
def mcp(tmp_path):
    config.ustawienia.cache_clear()
    from openkamil.__main__ import migruj

    migruj()
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    app = FastAPI()
    app.include_router(narzedzia.router)
    c = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))
    token, _ = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", autor="UANIA"), kto="slack:T1:UANIA", wejscie=wejscie)

    def wywolaj(nazwa: str) -> dict:
        return c.post(
            narzedzia.SCIEZKA,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "plik_czytaj", "arguments": {"nazwa": nazwa}},
            },
            headers={"Authorization": f"Bearer {token}"},
        ).json()["result"]

    yield wejscie, wywolaj
    narzedzia.zamknij(token)


def test_plik_czytaj_oddaje_obraz_w_wyniku(mcp):
    wejscie, wywolaj = mcp
    zapisz(wejscie / "paragon.webp", kolor(), "WEBP")
    w = wywolaj("paragon.webp")
    assert not w["isError"]
    tekst, obraz = w["content"]
    assert tekst["text"].startswith("Obraz jest dołączony do tego wyniku: paragon.webp, 400×300 px")
    assert "W kod_uruchom to plik zalaczniki/paragon.webp." in tekst["text"]
    assert obraz["type"] == "image" and obraz["mimeType"] == "image/jpeg"
    assert otworz(base64.b64decode(obraz["data"])).size == (400, 300)


def test_plik_czytaj_zepsuty_obraz_to_blad_z_podpowiedzia(mcp):
    wejscie, wywolaj = mcp
    (wejscie / "zrzut.png").write_bytes(b"\x89PNG\r\n\x1a\nzepsute")
    w = wywolaj("zrzut.png")
    assert w["isError"] and "poproś o JPG albo PNG" in w["content"][0]["text"]


def test_opis_plik_czytaj_mowi_o_obrazach():
    opis = next(n.opis for n in narzedzia.NARZEDZIA if n.nazwa == "plik_czytaj")
    assert "HEIC" in opis and "przychodzi w wyniku jako obraz" in opis


# --- obraz w wywołaniu CLI (bez prawdziwego modelu) -------------------------------------------------------------------
def _req(store, prov, tmp_path, **kw):
    acct = store.account(prov, "ania", owner="U_A")
    return acct, RunRequest(prompt="Co jest na paragonie?", cwd=str(tmp_path), **kw)


def test_codex_dostaje_obraz_flaga_image_przed_poleceniem(tmp_path):
    store = new_store()
    acct, r = _req(store, "codex", tmp_path, obrazy=("/p/obrazy/a.jpg", "/p/obrazy/b.png"))
    a = CodexAdapter(store).run_args(r, acct)
    assert a[-3:] == ["--image=/p/obrazy/a.jpg", "--image=/p/obrazy/b.png", "-"]
    _, r = _req(store, "codex", tmp_path, obrazy=("/p/a.jpg",), native_session="T1")
    a = CodexAdapter(store).run_args(r, acct)
    assert a[-4:] == ["resume", "T1", "--image=/p/a.jpg", "-"]
    _, r = _req(store, "codex", tmp_path)
    assert not any(x.startswith("--image") for x in CodexAdapter(store).run_args(r, acct))


def test_claude_dostaje_obraz_w_wiadomosci_stream_json(tmp_path):
    store = new_store()
    jpg = zapisz(tmp_path / "a.jpg", kolor(), "JPEG")
    png = zapisz(tmp_path / "b.png", kolor(), "PNG")
    acct, r = _req(store, "claude", tmp_path, obrazy=(str(jpg), str(png)))
    ad = ClaudeAdapter(store)
    a = ad.run_args(r, acct)
    assert a[-2:] == ["--input-format", "stream-json"] and "--" not in a and "Co jest na paragonie?" not in a
    w = json.loads(ad.run_stdin(r))
    assert (w["type"], w["message"]["role"]) == ("user", "user")
    tekst, o1, o2 = w["message"]["content"]
    assert tekst == {"type": "text", "text": "Co jest na paragonie?"}
    assert o1["source"]["media_type"] == "image/jpeg" and base64.b64decode(o1["source"]["data"]) == jpg.read_bytes()
    assert o2["source"]["media_type"] == "image/png"
    _, r = _req(store, "claude", tmp_path)
    assert json.loads(ad.run_stdin(r))["message"]["content"] == [{"type": "text", "text": "Co jest na paragonie?"}]


def test_inny_dostawca_nie_bierze_obrazow():
    assert ClaudeAdapter.przyjmuje_obrazy and CodexAdapter.przyjmuje_obrazy and not AgyAdapter.przyjmuje_obrazy


def test_zrzut_dla_modelu_zmniejsza_duzy_i_zostawia_maly():
    duzy = io.BytesIO()
    Image.new("RGB", (2560, 1640), (200, 30, 30)).save(duzy, "PNG")
    dane, mime = obrazy.zrzut_dla_modelu(duzy.getvalue())
    img = Image.open(io.BytesIO(dane))
    assert max(img.size) <= obrazy.MAX_BOK and len(dane) <= obrazy.MAX_BAJTOW
    assert mime == f"image/{img.format.lower()}"

    maly = io.BytesIO()
    Image.new("RGB", (800, 600), (0, 0, 0)).save(maly, "PNG")
    assert obrazy.zrzut_dla_modelu(maly.getvalue()) == (maly.getvalue(), "image/png")
    assert obrazy.zrzut_dla_modelu(b"\x89PNG atrapa") == (b"\x89PNG atrapa", "image/png")  # nieczytelny bez zmian
