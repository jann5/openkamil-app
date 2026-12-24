"""Ekrany aplikacji na komputer idą z nagłówkiem no-cache: po aktualizacji okno nie pokazuje starych ekranów."""

from fastapi.testclient import TestClient

from openkamil.app import utworz_api
from openkamil.config import ustawienia


def test_ekrany_bez_pamieci_podrecznej(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><title>ok</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "a.js").write_text("1")
    monkeypatch.setenv("OPENKAMIL_KATALOG_UI", str(tmp_path))
    ustawienia.cache_clear()
    try:
        klient = TestClient(utworz_api())
        for adres in ("/", "/assets/a.js"):
            r = klient.get(adres)
            assert r.status_code == 200
            assert r.headers["cache-control"] == "no-cache"
        assert "cache-control" not in {k.lower() for k in klient.get("/zdrowie").headers}
    finally:
        ustawienia.cache_clear()
