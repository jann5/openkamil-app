"""Paczka aplikacji Kamil dla Teams: manifest z plikami, limity długości i ikony w rozmiarach wymaganych przez Teams."""

import base64
import io
import json
import re
import struct
import zipfile
from pathlib import Path

import pytest

from openkamil.kanaly.teams_manifest import main, manifest, paczka

APP = "11111111-2222-3333-4444-555555555555"
CENTRALA = Path(__file__).parents[1] / "deploy/przekaznik"


def rozmiar_png(dane: bytes) -> tuple[int, int]:
    assert dane[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", dane[16:24])


def test_manifest_bota_z_plikami_i_trzema_zakresami():
    m = manifest(APP)
    bot = m["bots"][0]
    assert m["id"] == bot["botId"] == APP
    assert bot["supportsFiles"] is True
    assert set(bot["scopes"]) == {"personal", "team", "groupChat"}
    assert m["manifestVersion"] in m["$schema"]
    # Limity Teams: krótka nazwa 30, pełna 100, krótki opis 80, pełny 4000 znaków.
    assert len(m["name"]["short"]) <= 30 and len(m["name"]["full"]) <= 100
    assert len(m["description"]["short"]) <= 80 and len(m["description"]["full"]) <= 4000
    assert "darmowy program z jawnym kodem" in m["description"]["full"]


def test_pola_ktorych_wymaga_katalog_teams(tmp_path):
    """Bez nich Teams odrzuca paczkę (30.12.2026): manifest co najmniej 1.25 z `supportsChannelFeatures` i działające adresy."""
    wyjscie = tmp_path / "kamil.zip"
    main(["--app-id", APP, "--wyjscie", str(wyjscie)])
    for m in (manifest(APP), json.loads(zipfile.ZipFile(wyjscie).read("manifest.json"))):
        assert m["manifestVersion"] == "1.25"
        assert m["$schema"].endswith("/teams/v1.25/MicrosoftTeams.schema.json")
        assert m["supportsChannelFeatures"] == "tier1"
        assert m["developer"]["privacyUrl"] == "https://openkamil.com/pl/prywatnosc/"
        assert m["developer"]["termsOfUseUrl"] == "https://openkamil.com/pl/regulamin/"


def test_centrala_daje_innym_firmom_aktualna_paczke():
    """Po zmianie manifestu albo ikon trzeba odświeżyć deploy/przekaznik/teams_paczka.js (polecenie w teams_manifest.py)."""
    js = (CENTRALA / "teams_paczka.js").read_text(encoding="utf-8")
    app_id, tresc = re.findall(r"^export const \w+ = '([^']+)';$", js, re.M)
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(tresc)))
    m = json.loads(z.read("manifest.json"))
    nowa = zipfile.ZipFile(io.BytesIO(paczka(app_id, wersja=m["version"])))
    assert {n: z.read(n) for n in z.namelist()} == {n: nowa.read(n) for n in nowa.namelist()}


def test_rsc_daje_watki_bez_oznaczania_i_da_sie_je_wylaczyc():
    m = manifest(APP)
    assert m["webApplicationInfo"]["resource"] == f"api://botid-{APP}"
    nazwy = {p["name"] for p in m["authorization"]["permissions"]["resourceSpecific"]}
    assert nazwy == {"ChannelMessage.Read.Group", "ChatMessage.Read.Chat"}
    bez = manifest(APP, rsc=False)
    assert "authorization" not in bez and "webApplicationInfo" not in bez


@pytest.mark.parametrize(
    ("app_id", "opcje"),
    [
        ("nie-guid", {}),
        (APP, {"wersja": "1.0"}),
        (APP, {"prywatnosc": "http://openkamil.com/prywatnosc"}),
    ],
)
def test_zle_dane_sa_odrzucane(app_id, opcje):
    with pytest.raises(ValueError):
        manifest(app_id, **opcje)


def test_paczka_ma_manifest_i_ikony_w_rozmiarach_teams():
    z = zipfile.ZipFile(io.BytesIO(paczka(APP)))
    assert sorted(z.namelist()) == ["color.png", "manifest.json", "outline.png"]
    assert json.loads(z.read("manifest.json"))["bots"][0]["botId"] == APP
    assert rozmiar_png(z.read("color.png")) == (192, 192)
    assert rozmiar_png(z.read("outline.png")) == (32, 32)


def test_polecenie_zapisuje_paczke(tmp_path, capsys):
    wyjscie = tmp_path / "kamil.zip"
    main(["--app-id", APP, "--wersja", "1.2.3", "--bez-rsc", "--wyjscie", str(wyjscie)])
    m = json.loads(zipfile.ZipFile(wyjscie).read("manifest.json"))
    assert m["version"] == "1.2.3" and "authorization" not in m
    assert "Zapisano" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="GUID"):
        main(["--app-id", "zly", "--wyjscie", str(wyjscie)])
