"""Szkielet działa: ustawienia, migracje, API zdrowia, bot bez tokenów."""

import re

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect

from openkamil import bez_usypiania
from openkamil.__main__ import migruj
from openkamil.app import utworz_api
from openkamil.bot import utworz_bota
from openkamil.config import Ustawienia, ustawienia
from openkamil.db import silnik


@pytest.mark.tylko_sqlite
def test_domyslnie_sqlite_w_katalogu_danych(tmp_path):
    u = ustawienia()
    assert u.url_bazy == f"sqlite:///{tmp_path / 'dane' / 'openkamil.db'}"
    assert not u.slack_wlaczony


def test_migracje_tworza_schemat():
    migruj()
    assert "meta" in inspect(silnik()).get_table_names()
    assert "alembic_version" in inspect(silnik()).get_table_names()


def test_migracje_sa_powtarzalne():
    migruj()
    migruj()


@pytest.mark.tylko_sqlite
def test_sqlite_w_trybie_wal():
    migruj()
    with silnik().connect() as c:
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"


def test_baza_odpowiada():
    migruj()
    with silnik().connect() as c:
        assert c.exec_driver_sql("SELECT 1").scalar() == 1


def test_zdrowie():
    migruj()
    r = TestClient(utworz_api()).get("/zdrowie")
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "wersja": "0.1.0",
        "baza": True,
        "slack": False,
        "pracuje": False,
        "uruchomienie": None,
    }
    with bez_usypiania.praca():
        assert TestClient(utworz_api()).get("/zdrowie").json()["pracuje"] is True


def test_zdrowie_pokazuje_znak_aplikacji(monkeypatch):
    """Po tym znaku aplikacja na komputer odróżnia swojego Kamila od Kamila z innego konta na tym samym porcie."""
    monkeypatch.setenv("OPENKAMIL_URUCHOMIENIE", "znak-1")
    assert TestClient(utworz_api()).get("/zdrowie").json()["uruchomienie"] == "znak-1"


def test_openapi_dla_typow_aplikacji_bez_publicznej_mapy():
    """Opis API do typów aplikacji powstaje w kodzie; serwer nie podaje go pod /openapi.json ani /docs."""
    api = utworz_api()
    schemat = api.openapi()
    assert "/zdrowie" in schemat["paths"]
    assert "Zdrowie" in schemat["components"]["schemas"]
    c = TestClient(api, base_url="http://localhost", client=("127.0.0.1", 1))
    for adres in ("/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"):
        assert c.get(adres).status_code == 404, adres


def test_dziennik_dostepu_bez_kodow_z_adresu():
    """?kod= z linku dostępu bramki i kody OAuth nie trafiają do dziennika uvicorna (tylko „***”)."""
    import logging

    from openkamil.logi import BezSekretowWAdresie, bez_sekretow, konfiguracja_uvicorna

    assert bez_sekretow("/ai/wejdz?kod=tajny123") == "/ai/wejdz?kod=***"
    assert (
        bez_sekretow("/ai/poczta/oauth/powrot?state=s1&code=c2&scope=mail")
        == "/ai/poczta/oauth/powrot?state=***&code=***&scope=mail"
    )
    assert bez_sekretow("/ai/szkice?barcode=1&KOD=x") == "/ai/szkice?barcode=1&KOD=***"
    r = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1", "GET", "/ai/wejdz?kod=tajny123", "1.1", 303),
        None,
    )
    assert BezSekretowWAdresie().filter(r) and "tajny123" not in r.getMessage() and "kod=***" in r.getMessage()
    k = konfiguracja_uvicorna()
    assert k["loggers"]["uvicorn.access"]["filters"] == ["bez_sekretow"]
    # Pytanie aplikacji co dwie sekundy nie zapełnia dziennika, ale błąd w nim widać.
    for status, widac in ((200, False), (500, True)):
        r.args = ("127.0.0.1:1", "GET", "/ai/drugi-komputer/pasek", "1.1", status)
        assert BezSekretowWAdresie().filter(r) is widac


def test_ostrzezenie_kamila_ma_w_dzienniku_date_i_modul():
    """Raport o problemie jest z dziennika: bez daty nie wiadomo, który błąd jest z chwili kłopotu."""
    import subprocess
    import sys

    kod = (
        "import logging; from logging.config import dictConfig; from openkamil.logi import konfiguracja_uvicorna\n"
        "dictConfig(konfiguracja_uvicorna()); logging.getLogger('openkamil.proba').warning('kłopot %s', 1)\n"
        "logging.getLogger('openkamil.proba').info('szczegół'); logging.getLogger('uvicorn.error').info('start')"
    )
    w = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, check=True)  # noqa: S603
    data = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d "
    assert re.search(rf"^{data}WARNING openkamil\.proba: kłopot 1$", w.stderr, re.M)
    assert re.search(rf"^{data}INFO openkamil\.proba: szczegół$", w.stderr, re.M)  # przebieg pracy też, raz
    assert re.search(rf"^{data}INFO: +start$", w.stderr, re.M) and w.stderr.count("\n") == 3


def test_bot_bez_tokenow_nie_startuje():
    assert utworz_bota(Ustawienia()) is None


def test_bot_z_tokenami_powstaje():
    u = Ustawienia(slack_bot_token=SecretStr("xoxb-test"), slack_app_token=SecretStr("xapp-test"))
    assert u.slack_wlaczony
    assert utworz_bota(u) is not None


def test_tokeny_nie_wyciekaja_w_repr():
    u = Ustawienia(slack_bot_token=SecretStr("xoxb-tajne"), slack_app_token=SecretStr("xapp-tajne"))
    assert "tajne" not in repr(u)


def test_testy_nie_wychodza_do_internetu():
    import socket

    with pytest.raises(RuntimeError, match="nie mogą wychodzić do sieci"):
        socket.create_connection(("93.184.216.34", 443), timeout=1)


@pytest.mark.tylko_sqlite
def test_przerwana_migracja_nie_zostawia_polowy_bazy(tmp_path):
    """Proces zginie w połowie pierwszej migracji (człowiek zamknie aplikację): baza zostaje pusta, a następny start
    migruje od zera. Wcześniej zostawały tabele bez wpisu wersji i każdy start kończył się „table … already exists”."""
    import shutil

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    from openkamil.__main__ import KORZEN

    katalog = tmp_path / "migracje"
    shutil.copytree(KORZEN / "migrations", katalog, ignore=shutil.ignore_patterns("__pycache__"))
    glowa = max(p.stem.split("_")[0] for p in (katalog / "versions").glob("[0-9]*.py"))
    (katalog / "versions" / "9999_awaria.py").write_text(
        "import sqlalchemy as sa\nfrom alembic import op\n\n"
        f"revision = '9999'\ndown_revision = '{glowa}'\nbranch_labels = None\ndepends_on = None\n\n\n"
        "def upgrade():\n"
        "    op.create_table('na_chwile', sa.Column('id', sa.Integer, primary_key=True))\n"
        "    raise RuntimeError('proces zginął')\n"
    )
    url = f"sqlite:///{tmp_path / 'baza.db'}"

    def konfiguracja(skrypty):
        cfg = Config()
        cfg.set_main_option("script_location", str(skrypty))
        cfg.set_main_option("sqlalchemy.url", url)
        return cfg

    with pytest.raises(RuntimeError, match="proces zginął"):
        command.upgrade(konfiguracja(katalog), "head")
    silnik_testu = create_engine(url)
    try:
        assert inspect(silnik_testu).get_table_names() == []
    finally:
        silnik_testu.dispose()

    command.upgrade(konfiguracja(KORZEN / "migrations"), "head")
    silnik_testu = create_engine(url)
    try:
        assert "meta" in inspect(silnik_testu).get_table_names()
    finally:
        silnik_testu.dispose()
