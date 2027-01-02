"""Programy dostawców na prawdziwym Windowsie: pobranie, start i strona logowania. Bez żadnego konta i bez Gita.

Logowania nikt nie kończy: test sprawdza, że program podał adres strony dostawcy, i zamyka go."""

import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil.ai import instalator, programy  # noqa: E402
from openkamil.ai.logowanie import PROGRAMY, zbuduj_adaptery  # noqa: E402
from openkamil.providers.accounts import AccountStore  # noqa: E402
from openkamil.providers.login import PtyLogin  # noqa: E402

STRONY = {
    "claude": ("claude.ai", "claude.com", "anthropic.com"),
    "codex": ("auth.openai.com",),
    "gemini": ("accounts.google.com",),
    "grok": ("accounts.x.ai",),
    "cursor": ("cursor.com",),
}


@pytest.fixture(autouse=True)
def bez_internetu():
    """Zastępuje blokadę z conftest.py tylko w tym pliku, a on działa tylko na Windowsie: program trzeba pobrać."""


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return tmp_path_factory.mktemp("Józef Żółć ąę")


@pytest.mark.parametrize("dostawca", list(STRONY))
def test_pobranie_stan_i_logowanie(folder, dostawca, monkeypatch):
    windows = os.environ["SYSTEMROOT"]
    # Komputer bez Git for Windows: tylko to, co ma każdy Windows.
    monkeypatch.setenv(
        "PATH", rf"{windows}\System32;{windows};{windows}\System32\Wbem;{windows}\System32\WindowsPowerShell\v1.0"
    )
    cli = folder / "cli"
    program = instalator.zainstaluj(dostawca, PROGRAMY[dostawca], cli)
    assert programy.dziala(Path(program), 60), program
    store = AccountStore(folder / "konta")
    ad = zbuduj_adaptery(store, cli)[dostawca]
    assert Path(ad.exe[0]).is_file(), ad.exe
    acct = store.account(dostawca, "proba", "wlasciciel")
    stan = ad.status(acct, 60)
    assert not stan.logged_in, stan
    login = PtyLogin(ad.exe + ad.login_args_local(), ad.login_env(acct), str(acct.home), ad.menu_logowania)
    login.start()
    try:
        adres = login.wait_for_url(60)
        assert adres, login.safe_tail()
        assert (urlsplit(adres).hostname or "").endswith(STRONY[dostawca]), urlsplit(adres).hostname
        time.sleep(5)  # przeglądarka zakłada profil zaraz po starcie
        assert not list(acct.home.rglob("User Data")), "przeglądarka ruszyła z pustym profilem w folderze konta"
    finally:
        login.cancel()
