"""Biblioteki filmów i zdjęć bez x264 i x265: te same wersje na każdym systemie i podmiana bez zostawiania starych."""

import re
import runpy
from pathlib import Path

import pytest

DESKTOP = Path(__file__).parents[1] / "desktop"
PODMIEN = runpy.run_path(str(DESKTOP / "media_podmien.py"))
ZERA = "0" * 32
SUMA = "1306a7df8fab62262dd7797a8fb9f1cc"
FFMPEG = ("avcodec-61", "avdevice-61", "avfilter-10", "avformat-61", "avutil-59", "swresample-5", "swscale-8")


def test_wersje_i_wylaczone_kodery_sa_te_same_co_na_macu():
    mac, reszta = (
        (DESKTOP / p).read_text("utf-8").replace("\\\n", " ") for p in ("biblioteki_bez_gpl.sh", "media_bez_gpl.sh")
    )
    wersje = re.findall(r"^((?:FFMPEG|LIBHEIF|LIBDE265)(?:_SHA)?=\S+)", mac, re.M)
    assert len(wersje) == 6
    assert wersje == re.findall(r"^((?:FFMPEG|LIBHEIF|LIBDE265)(?:_SHA)?=\S+)", reszta, re.M)
    wylaczone = [re.search(r"for o in (X265 [^;]+);", t)[1].split() for t in (mac, reszta)]
    assert wylaczone[0] == wylaczone[1]


@pytest.fixture
def pakiet(tmp_path):
    """Pakiet av dla Windowsa tak, jak kładzie go uv, i nasze biblioteki z zerami w miejscu sumy."""
    biblioteki, nasze = tmp_path / "site-packages", tmp_path / "nasze"
    (biblioteki / "av.libs").mkdir(parents=True)
    (biblioteki / "av-15.1.0.dist-info").mkdir()
    nasze.mkdir()
    wiersze = ["av/__init__.py,sha256=abc,1"]
    for nazwa in (*FFMPEG, "libx264-165", "libx265"):
        (biblioteki / "av.libs" / f"{nazwa}-{SUMA}.dll").write_bytes(b"stara")
        wiersze.append(f"av.libs/{nazwa}-{SUMA}.dll,sha256=abc,5")
    (biblioteki / "av-15.1.0.dist-info" / "RECORD").write_text("\n".join(wiersze) + "\n", "utf-8")
    for nazwa in FFMPEG:
        (nasze / f"{nazwa}-{ZERA}.dll").write_bytes(f"MZ avutil-59-{ZERA}.dll KERNEL32.dll".encode())
    return biblioteki, nasze


def test_nasze_biblioteki_wchodza_pod_nazwy_z_pakietu_a_reszta_znika(pakiet):
    biblioteki, nasze = pakiet
    z_pamieci_uv = biblioteki.parent / "uv.dll"
    z_pamieci_uv.hardlink_to(biblioteki / "av.libs" / f"avcodec-61-{SUMA}.dll")
    for _ in range(2):  # drugi raz na tym samym środowisku daje to samo
        assert PODMIEN["podmien"](biblioteki, "av", nasze) == len(FFMPEG)
        pliki = {p.name: p.read_bytes() for p in (biblioteki / "av.libs").iterdir()}
        assert set(pliki) == {f"{n}-{SUMA}.dll" for n in FFMPEG}
        assert set(pliki.values()) == {f"MZ avutil-59-{SUMA}.dll KERNEL32.dll".encode()}
        spis = (biblioteki / "av-15.1.0.dist-info" / "RECORD").read_text("utf-8")
        assert "x26" not in spis
        assert spis.count("av.libs/") == len(FFMPEG)
        assert spis.startswith("av/__init__.py,sha256=abc,1\n")
    assert z_pamieci_uv.read_bytes() == b"stara"


def test_inna_seria_w_pakiecie_zatrzymuje_budowe_i_niczego_nie_rusza(pakiet):
    biblioteki, nasze = pakiet
    (nasze / f"avcodec-61-{ZERA}.dll").rename(nasze / f"avcodec-60-{ZERA}.dll")
    with pytest.raises(SystemExit, match="avcodec-61"):
        PODMIEN["podmien"](biblioteki, "av", nasze)
    assert (biblioteki / "av.libs" / f"libx264-165-{SUMA}.dll").exists()


@pytest.mark.parametrize(
    ("nazwa", "klucz"),
    [
        ("libavcodec-b09587ce.so.61.19.101", "libavcodec.so.61"),
        ("libavcodec.so.61", "libavcodec.so.61"),
        ("libheif-38671ca2.so.1.23.7", "libheif.so.1"),
        (f"libheif-{SUMA}.dll", "libheif"),
        (f"libde265-0-{SUMA}.dll", "libde265-0"),
        ("python312.dll", None),
    ],
)
def test_nazwy_bibliotek(nazwa, klucz):
    assert PODMIEN["klucz"](nazwa) == klucz
