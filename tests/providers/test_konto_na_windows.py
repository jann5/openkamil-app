"""Konto dostawcy na Windowsie z podstawionym systemem: przeglądarka z profilem człowieka i sprzątanie folderu konta."""

import os
import shutil

import pytest

from openkamil.providers import accounts
from openkamil.providers.accounts import AccountStore

PROFIL = {"USERPROFILE": r"C:\Users\Józef", "LOCALAPPDATA": r"C:\Users\Józef\AppData\Local", "APPDATA": r"C:\R"}


@pytest.mark.parametrize("dostawca", ["claude", "codex", "grok", "cursor", "copilot", "gemini"])
def test_logowanie_na_windows_otwiera_przegladarke_z_profilem_czlowieka(tmp_path, monkeypatch, dostawca):
    """Przeglądarka dziedziczy profil po programie dostawcy: z katalogiem konta byłaby pusta."""
    monkeypatch.setattr(accounts, "NA_WINDOWS", True)
    monkeypatch.setenv("HOME", "/dom/z/gita")
    for k, v in PROFIL.items():
        monkeypatch.setenv(k, v)
    store = AccountStore(tmp_path / "konta")
    acct = store.account(dostawca, "proba", "U1")
    praca = store.env_for(acct)
    logowanie = store.do_logowania(acct, praca)
    assert praca["USERPROFILE"] == str(acct.home)  # zwykła praca dalej w katalogu konta
    if stan := store.STATE_ENV[dostawca]:
        assert {k: logowanie[k] for k in PROFIL} == PROFIL and logowanie["HOME"] == "/dom/z/gita"
        assert logowanie[stan] == str(acct.state_dir)  # logowanie i tak zapisuje się przy koncie
    else:  # bez osobnego katalogu stanu konta rozdziela tylko profil: środowisko konta zostaje, stronę otwiera Kamil
        assert logowanie == praca | {"PATH": str(acct.home)}


def test_w_profilu_konta_zaden_program_nie_otworzy_przegladarki(tmp_path, monkeypatch):
    """Albo program działa w profilu człowieka, albo nie ma polecenia, którym otwiera się stronę, i robi to Kamil."""
    system = tmp_path / "System32"
    system.mkdir()
    for n in ("rundll32", "rundll32.exe", "cmd.exe", "explorer.exe", "powershell.exe"):
        (system / n).write_text("")
        (system / n).chmod(0o755)
    monkeypatch.setattr(accounts, "NA_WINDOWS", True)
    for k, v in {**PROFIL, "PATH": str(system)}.items():
        monkeypatch.setenv(k, v)
    store = AccountStore(tmp_path / "konta")
    for dostawca in store.STATE_ENV:
        acct = store.account(dostawca, "proba", "U1")
        env = store.do_logowania(acct, store.env_for(acct))
        w_profilu_czlowieka = all(env[k] == v for k, v in PROFIL.items())
        assert store.strone_otwiera_kamil(acct) is not w_profilu_czlowieka, dostawca
        if not w_profilu_czlowieka:
            assert not any(shutil.which(p.name, path=env["PATH"]) for p in system.iterdir()), dostawca


def test_logowanie_poza_windows_bez_zmian(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "NA_WINDOWS", False)
    store = AccountStore(tmp_path / "konta")
    acct = store.account("codex", "proba", "U1")
    assert store.do_logowania(acct, store.env_for(acct)) == store.env_for(acct)
    gemini = store.account("gemini", "proba", "U1")
    assert not store.strone_otwiera_kamil(gemini)
    assert store.do_logowania(gemini, store.env_for(gemini)) == store.env_for(gemini)


def test_usuwanie_konta_pomija_znikajace_i_ponawia_zajete(tmp_path, monkeypatch):
    store = AccountStore(tmp_path / "konta")
    acct = store.account("claude", "proba", "U1")
    for n in ("znika", "zajety", "zwykly"):
        (acct.home / n).write_text("x", encoding="utf-8")
    prawdziwe, proby = os.unlink, {}

    def unlink(p, *a, **k):
        n = os.path.basename(p)
        proby[n] = proby.get(n, 0) + 1
        if n == "zajety" and proby[n] < 3:
            raise PermissionError(13, "zajęty", str(p))
        prawdziwe(p, *a, **k)
        if n == "znika" and proby[n] == 1:
            raise FileNotFoundError(2, "zniknął", str(p))

    monkeypatch.setattr(os, "unlink", unlink)
    store.wipe(acct)
    assert not acct.root.exists() and proby["zajety"] == 3


def test_konto_z_zajetym_plikiem_zostaje_na_liscie(tmp_path, monkeypatch):
    store = AccountStore(tmp_path / "konta")
    acct = store.account("claude", "proba", "U1")
    (acct.state_dir / "zajety").write_text("x", encoding="utf-8")
    (acct.home / "zwykly").write_text("x", encoding="utf-8")
    prawdziwe, usun = os.unlink, accounts.usun

    def unlink(p, *a, **k):
        if os.path.basename(p) == "zajety":
            raise PermissionError(13, "zajęty", str(p))
        prawdziwe(p, *a, **k)

    monkeypatch.setattr(os, "unlink", unlink)
    monkeypatch.setattr(accounts, "usun", lambda p: usun(p, 0.1))
    with pytest.raises(accounts.ZostalyPliki):
        store.wipe(acct)
    assert (acct.root / "OWNER").exists() and not acct.home.exists()
