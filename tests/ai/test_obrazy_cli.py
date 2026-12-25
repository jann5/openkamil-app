"""Obraz z wiadomości trafia do wywołania CLI: Claude dostaje go w wiadomości stream-json na stdin, Codex jako
--image=<kopia w katalogu pracy>. CLI to atrapa z testów; nic nie idzie do prawdziwego modelu."""

import base64
import io
import json
from pathlib import Path

from helpers import fake_adapter, new_store
from PIL import Image
from test_wykonawca import srodowisko, zaloguj  # noqa: F401  (fixture i logowanie atrapy)

from openkamil.providers import RunRequest
from openkamil.wykonawca import wykonaj_tekst


def kolor(w=400, h=300) -> Image.Image:
    return Image.new("RGB", (w, h), (200, 30, 30))


def zapisz(p, img, fmt):
    img.save(p, fmt)
    return p


def otworz(dane: bytes) -> Image.Image:
    return Image.open(io.BytesIO(dane))


def test_proces_claude_dostaje_wiadomosc_z_obrazem_na_stdin(tmp_path):
    """Cała droga przez run(): atrapa CLI czyta stdin i zapisuje, co dostała."""
    store = new_store()
    ad = fake_adapter("claude", store)
    acct = store.account("claude", "ania", owner="U_A")
    jpg = zapisz(tmp_path / "paragon.jpg", kolor(), "JPEG")
    r = RunRequest(prompt="Podsumuj paragon", cwd=str(tmp_path), obrazy=(str(jpg),), max_seconds=60)
    evs = list(ad.run(acct, r))
    assert "odpowiedź claude" in "".join(e.text or "" for e in evs if e.kind == "text")
    w = json.loads((acct.state_dir / "ostatnie_wejscie.json").read_text())
    assert base64.b64decode(w["message"]["content"][1]["source"]["data"]) == jpg.read_bytes()


# --- wykonawca: obraz z wiadomości trafia do wywołania CLI ----------------------------------------------------------
def test_wykonawca_daje_obraz_claude_i_codex(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    wejscie = d / "zalaczniki"
    wejscie.mkdir()
    zapisz(wejscie / "IMG_1.webp", kolor(), "WEBP")

    zaloguj(c, u, "claude")
    w = wykonaj_tekst("Co jest na zdjęciu?", usluga=u, katalog_pracy=d, zalaczniki=wejscie)
    assert w.ok
    stan = u.store.account("claude", "lokalny", "lokalny").state_dir
    tresc = json.loads((stan / "ostatnie_wejscie.json").read_text())["message"]["content"]
    assert "Obrazy z tej wiadomości są dołączone do niej i widzisz je: IMG_1.webp, 400×300 px" in tresc[0]["text"]
    assert tresc[1]["source"]["media_type"] == "image/jpeg"
    assert otworz(base64.b64decode(tresc[1]["source"]["data"])).format == "JPEG"  # WEBP zamieniony na JPG

    zaloguj(c, u, "chatgpt")
    w = wykonaj_tekst("Co jest na zdjęciu?", usluga=u, katalog_pracy=d, zalaczniki=wejscie, dostawca="chatgpt")
    assert w.ok and w.dostawca == "chatgpt"
    stan = u.store.account("codex", "lokalny", "lokalny").state_dir
    a = json.loads((stan / "ostatnie_argumenty.json").read_text())
    obraz = [x for x in a if x.startswith("--image=")]
    assert len(obraz) == 1 and Path(obraz[0]).parts[-2:] == ("obrazy", "IMG_1.jpg")
    assert a[-2:] == [obraz[0], "-"]
    assert "widzisz je: IMG_1.webp" in (stan / "ostatnie_wejscie.txt").read_text("utf-8")
