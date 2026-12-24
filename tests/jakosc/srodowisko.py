"""Kamil na żywo do testów jakości: prawdziwy program dostawcy na koncie z tego komputera, osobny katalog danych.

Nic nie trafia do prawdziwej bazy Kamila ani do ludzi: dane w katalogu tymczasowym (OPENKAMIL_KATALOG_DANYCH),
serwer narzędzi na losowym porcie 127.0.0.1, bez Slacka i bez poczty. Konto AI: zalogowany program człowieka
(„Użyj konta z tego komputera”), bez kopiowania poświadczeń.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

DANE = Path(__file__).parent / "demo"


@dataclass
class Kamil:
    usluga: object
    katalog: Path
    dostawca: str

    def zlec(self, tekst: str, *, pliki: tuple[str, ...] = (), historia: str = "", **kw):
        """Jedno zlecenie. `pliki`: nazwy z tests/jakosc/demo, które idą jako załączniki wątku."""
        from openkamil.wykonawca import wykonaj_tekst

        zal = None
        if pliki:
            zal = Path(tempfile.mkdtemp(prefix="zalaczniki-", dir=self.katalog))
            for n in pliki:
                shutil.copy(DANE / n, zal / n)
        try:
            return wykonaj_tekst(
                tekst,
                historia,
                usluga=self.usluga,
                katalog_pracy=self.katalog / "praca",
                dostawca=self.dostawca,
                zalaczniki=zal,
                **kw,
            )
        finally:
            # Po zleceniu Kamil w tle przegląda pracę i wyciąga wiedzę z wątku na tym samym koncie AI. Następne
            # zlecenie czeka na koniec, jak w kolejce konta (inaczej trafia na zajęte konto, a pamięć nie jest gotowa).
            for t in threading.enumerate():
                if t.name == "kamil-przeglad":
                    t.join(timeout=300)
            if zal is not None:
                shutil.rmtree(zal, ignore_errors=True)


def _serwer_narzedzi() -> None:
    import uvicorn
    from fastapi import FastAPI

    from openkamil import narzedzia

    app = FastAPI()
    app.include_router(narzedzia.router)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True, name="jakosc-narzedzia").start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    narzedzia.ustaw_adres(f"http://127.0.0.1:{port}")


@contextmanager
def kamil_na_zywo(dostawca: str = "claude", program: str | None = None, modele: tuple[str, ...] = ()):
    """Kamil z prawdziwym CLI (`program`, domyślnie z PATH). Po wyjściu katalog danych znika.

    `modele`: aliasy, które CLI przyjmuje, choć nie wypisuje ich w pomocy (Claude Code: haiku), dopisane do katalogu
    konta, żeby `--model` naprawdę doszedł do CLI zamiast cichego powrotu do modelu z planu."""
    katalog = Path(tempfile.mkdtemp(prefix="kamil-jakosc-"))
    os.environ["OPENKAMIL_KATALOG_DANYCH"] = str(katalog / "dane")
    os.environ.pop("OPENKAMIL_BAZA_URL", None)
    # Bez okna przeglądarki Kamila: testy jakości nie logują się nigdzie i nie otwierają stron logowania.
    os.environ["OPENKAMIL_PRZEGLADARKA"] = "false"
    sys.path.insert(0, str(Path(__file__).parents[1] / "providers"))
    from openkamil.__main__ import migruj
    from openkamil.ai.logowanie import LogowanieAi
    from openkamil.config import ustawienia
    from openkamil.providers.accounts import AccountStore
    from openkamil.providers.claude import ClaudeAdapter

    ustawienia.cache_clear()
    migruj()
    _serwer_narzedzi()
    sciezka = program or shutil.which("claude")
    if dostawca != "claude" or not sciezka:
        raise SystemExit("Na żywo: potrzebny zalogowany program claude (PATH albo --program).")
    store = AccountStore(katalog / "konta")
    ad = ClaudeAdapter(store, executable=[sciezka])
    if modele:
        z_pomocy = ad.parse_models

        def parse_models(out: str):
            lista = z_pomocy(out) or []
            wysilki = lista[0]["wysilki"] if lista else []
            return lista + [
                {"slug": m, "nazwa": m.capitalize(), "opis": None, "domyslny_wysilek": None, "wysilki": wysilki}
                for m in modele
                if all(x["slug"] != m for x in lista)
            ]

        ad.parse_models = parse_models
    u = LogowanieAi(store, {"claude": ad})
    u.uzyj_komputera("claude")
    try:
        yield Kamil(u, katalog, dostawca)
    finally:
        u.zamknij()
        # Gdyby coś jednak otworzyło program z katalogu testu (przeglądarka, serwer pomocniczy): zamknąć przed sprzątaniem.
        subprocess.run(["pkill", "-f", str(katalog.resolve())], check=False)  # noqa: S603, S607
        shutil.rmtree(katalog, ignore_errors=True)
