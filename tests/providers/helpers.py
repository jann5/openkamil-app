import atexit
import functools
import shlex
import shutil
import sys
import tempfile
import threading
import traceback
from pathlib import Path

import pytest

from openkamil.providers import AccountStore, AgyAdapter, ClaudeAdapter, CodexAdapter

HERE = Path(__file__).parent
FAKE = [sys.executable, str(HERE / "fakes" / "fake_provider.py")]
PROVIDERS_SRC = HERE.parents[1] / "src" / "openkamil" / "providers"

KIND = {"claude": "claude", "codex": "codex", "gemini": "agy"}
ADAPTERS = {"claude": ClaudeAdapter, "codex": CodexAdapter, "gemini": AgyAdapter}


def new_store() -> AccountStore:
    d = Path(tempfile.mkdtemp(prefix="kamil-test-"))
    atexit.register(shutil.rmtree, d, ignore_errors=True)
    return AccountStore(d / "konta")


def fake_adapter(provider: str, store: AccountStore):
    return ADAPTERS[provider](store, executable=FAKE + [KIND[provider]])


def atrapa_copilota(katalog: Path) -> list[str]:
    """Udawany `copilot` jako jeden plik do uruchomienia: biblioteka dostaje ścieżkę programu, a nie polecenie."""
    plik = Path(katalog) / "copilot"
    program = shlex.join([sys.executable, "-I", str(HERE / "fakes" / "fake_copilot.py")])
    plik.write_text(f'#!/bin/sh\nexec {program} "$@"\n')
    plik.chmod(0o755)
    return [str(plik)]


def atrapa_groka() -> list[str]:
    return [sys.executable, "-I", str(HERE / "fakes" / "fake_grok.py")]


def login_fake(adapter, acct, code="GOOD-CODE"):
    from openkamil.providers import PtyLogin

    lg = PtyLogin(adapter.login_argv(), adapter.login_env(acct), str(acct.home))
    lg.start()
    url = lg.wait_for_url(10)
    lg.submit_code(code)
    rc = lg.wait_done(10)
    return lg, url, rc


def home_tmp() -> Path:
    """Katalog tymczasowy POD KATALOGIEM DOMOWYM. Docker na tym komputerze (Colima) udostępnia kontenerom tylko dom,
    a montowanie ścieżki spoza niego po cichu tworzy pusty katalog w maszynie wirtualnej (test wtedy niczego nie dowodzi)."""
    base = Path.home() / ".kamil-test-mounts"
    base.mkdir(exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="t-", dir=base))
    atexit.register(shutil.rmtree, d, ignore_errors=True)
    return d


def w_limicie(sekundy: float):
    """Test z własnym limitem czasu (bez wtyczek pytest): biegnie w osobnym wątku, a gdy przekroczy limit, kończy
    się błędem ze stosem wątku testu. Zawieszony proces czy `waitpid` nie blokuje wtedy całego przebiegu CI."""

    def dekorator(test):
        @functools.wraps(test)
        def owiniety(*args, **kwargs):
            wynik: dict = {}

            def bieg():
                try:
                    test(*args, **kwargs)
                except BaseException as e:  # noqa: BLE001 - przekazujemy dalej w wątku testu
                    wynik["blad"] = e

            watek = threading.Thread(target=bieg, daemon=True, name=f"test-{test.__name__}")
            watek.start()
            watek.join(sekundy)
            if watek.is_alive():
                ramka = sys._current_frames().get(watek.ident)
                stos = "".join(traceback.format_stack(ramka)) if ramka else "(brak stosu)"
                pytest.fail(f"{test.__name__}: przekroczony limit {sekundy:g} s. Stos testu:\n{stos}", pytrace=False)
            if "blad" in wynik:
                raise wynik["blad"]

        return owiniety

    return dekorator
