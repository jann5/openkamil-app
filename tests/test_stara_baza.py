"""Aktualizacja bez historii repo: mała, zmyślona baza ze starej wersji i powrót do poprzedniej wersji.

`aktualizacja/stara-baza.sql` przechodzi przez wszystkie migracje, a obrazy danych obok pokazują, co po nowej wersji
zastaje poprzednia. Prawdziwy kod starych wersji uruchamiają test_aktualizacja_danych i test_aktualizacja_z_p, ale tylko
tam, gdzie jest pełna historia repo; te próby idą wszędzie, także w płytkiej kopii i na Windowsie."""

import re
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from openkamil import config, pamiec
from openkamil import przyczyna_startu as ps
from openkamil.__main__ import migruj
from tests.test_aktualizacja_danych import (
    OBRAZ,
    REPO,
    ZLA_MIGRACJA,
    Dane,
    Serwer,
    _bez_terminow,
    _ostatnia_migracja,
    pliki,
    ubylo,
    wiersze,
)

pytestmark = pytest.mark.tylko_sqlite

STARA_BAZA = OBRAZ.with_name("stara-baza.sql")
OBRAZY = [OBRAZ, OBRAZ.with_name("dane-p.zip")]
MIGRACJE = [r.revision for r in reversed(list(ScriptDirectory(str(REPO / "migrations")).walk_revisions()))]
WERSJA = re.compile(r"^-- wersja (\d+)$", re.M)

# Kolumny, które w zwykłym użyciu są puste: coś jeszcze się nie stało albo nikt tego nie podał.
BEZ_WARTOSCI = {
    ("dziennik_bez_pytania", "rutyna"),
    ("firma_wersje", "stara"),
    ("listy", "usunieta"),
    ("panele", "usuniety"),
    ("pamiec", "zastapiony_przez"),
    ("pamiec_wersje", "temat"),
    ("rutyny", "nastepna"),
    ("rutyny", "warunek"),
    ("rutyny", "warunek_stan"),
    ("specjalisci", "usuniety"),
    ("szkice", "plik"),
    ("szkice", "uwaga"),
    ("tablice", "nastepna"),
    ("teams_wiadomosci", "pliki"),
    ("zbierania_odpowiedzi", "powod"),
    ("zbierania_odpowiedzi", "wybor"),
    ("zbierania_rundy", "watek"),
    ("zgody", "cofnal"),
    ("zgody", "cofnieto"),
    ("zgody", "rutyna"),
    ("zgody", "wazna_do"),
    ("zgody", "zespol"),
}


def _odcinki() -> dict[str, str]:
    _, *reszta = WERSJA.split(STARA_BAZA.read_text("utf-8"))
    return dict(zip(reszta[::2], reszta[1::2], strict=True))


def _sql(baza: Path, polecenia: str) -> None:
    with sqlite3.connect(baza) as b:
        b.executescript(polecenia)
    b.close()


def _uklad(baza: Path) -> tuple[str, dict[str, str]]:
    """Wersja bazy i polecenia, które zakładają jej tabele i indeksy."""
    with sqlite3.connect(baza) as b:
        (wersja,) = b.execute("SELECT version_num FROM alembic_version").fetchone()
        co = b.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
    b.close()
    return wersja, {n: " ".join(s.split()) for n, s in co}


def _do_wersji(baza: Path, wersja: str) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(REPO / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{baza}".replace("%", "%%"))
    command.upgrade(cfg, wersja)


@pytest.fixture
def baza() -> Path:
    """Baza z dawnej wersji w miejscu, w którym szuka jej program."""
    katalog = config.ustawienia().katalog_danych
    katalog.mkdir(parents=True, exist_ok=True)
    plik = katalog / "openkamil.db"
    assert not plik.exists()
    _sql(plik, _odcinki()["0006"])
    return plik


# --- wszystkie migracje na starej bazie ---------------------------------------------------------------------------------
def test_stara_baza_jest_taka_jaka_zakladaly_dawne_migracje(baza, tmp_path):
    wzor = tmp_path / "wzor.db"
    _do_wersji(wzor, "0006")
    assert _uklad(baza) == _uklad(wzor)


def test_stara_baza_przechodzi_wszystkie_migracje_naraz(baza):
    przed = wiersze(baza)
    migruj()
    po = wiersze(baza)
    assert _uklad(baza)[0] == MIGRACJE[-1]
    assert ubylo(przed, po) == [] and {t: len(po[t]) for t in przed} == {t: len(w) for t, w in przed.items()}
    fakty = [f.tekst for f in pamiec.fakty(pamiec.Gdzie("wlasciciel", "slack:T1", autor="UANIA"))]
    assert "Klient Zielony Dom płaci w 14 dni" in fakty
    migruj()  # drugi start niczego już nie zmienia
    assert wiersze(baza) == po


def test_wiersze_z_kazdej_wersji_dochodza_do_ostatniej(baza, tmp_path):
    """Człowiek, który wgrywał każdą wersję po kolei: co zapisała jedna, zostaje po wszystkich następnych."""
    odcinki = _odcinki()
    del odcinki["0006"]
    assert not set(odcinki) - set(MIGRACJE)
    for wersja in MIGRACJE[MIGRACJE.index("0006") + 1 :]:
        przed = wiersze(baza)
        _do_wersji(baza, wersja)
        po = wiersze(baza)
        assert ubylo(przed, po) == [] and all(len(po[t]) == len(w) for t, w in przed.items()), wersja
        _sql(baza, odcinki.pop(wersja, ""))
    assert not odcinki
    po = wiersze(baza)
    assert [t for t, w in po.items() if not w] == []  # nowa tabela dostaje wiersz w stara-baza.sql
    puste = {(t, k) for t, w in po.items() for k in w[0] if all(x[k] is None for x in w)}
    assert puste <= BEZ_WARTOSCI  # nowa kolumna też dostaje tam wartość

    dane = SimpleNamespace(katalog=baza.parent, baza=baza)
    for _ in range(2):
        with Serwer(dane, tmp_path, REPO / "src") as s:
            assert s.wstal(), s.log.read_text("utf-8")[-3000:]
    trwale = (
        "pamiec",
        "encje",
        "procedury",
        "zgody",
        "firma_profil",
        "cennik_pozycje",
        "rutyny",
        "listy",
        "specjalisci",
    )
    assert ubylo({t: po[t] for t in trwale}, wiersze(baza)) == []


# --- powrót do poprzedniej wersji bez jej kodu ----------------------------------------------------------------------------
@pytest.fixture(params=OBRAZY, ids=["publiczna", "p"])
def dane(request, monkeypatch) -> Dane:
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    d = Dane(config.ustawienia().katalog_danych, request.param)
    _bez_terminow(d)
    return d


def _kopia_programu(dokad: Path) -> Path:
    for co in ("src", "migrations"):
        shutil.copytree(REPO / co, dokad / co, ignore=shutil.ignore_patterns("__pycache__"))
    return dokad / "src"


def _bez_nowszych(dane: Dane, dokad: Path) -> Path:
    """Program, który zna bazę tylko do wersji z obrazu: tak nowsze dane widzi każda starsza wersja."""
    src = _kopia_programu(dokad)
    for m in MIGRACJE[MIGRACJE.index(_uklad(dane.baza)[0]) + 1 :]:
        (plik,) = (dokad / "migrations" / "versions").glob(f"{m}_*.py")
        plik.unlink()
    return src


def test_nieudana_aktualizacja_zostawia_poprzedniej_wersji_dokladnie_to_co_miala(dane, tmp_path):
    uklad, na_dysku = _uklad(dane.baza), pliki(dane.katalog)
    nowa = _kopia_programu(tmp_path / "nowa")
    zla = ZLA_MIGRACJA.replace("{ostatnia}", _ostatnia_migracja())
    (nowa.parent / "migrations" / "versions" / "9000_zla.py").write_text(zla, "utf-8")
    for _ in range(2):
        with Serwer(dane, tmp_path, nowa) as s:
            assert not s.wstal()
            assert s.p.returncode == ps.KODY["migracja"], s.log.read_text("utf-8")[-3000:]
        assert _uklad(dane.baza) == uklad and wiersze(dane.baza) == dane.przed
        assert na_dysku.items() <= pliki(dane.katalog).items()


def test_starsza_wersja_na_nowszych_danych_mowi_co_zrobic_i_niczego_nie_rusza(dane, tmp_path):
    starsza = _bez_nowszych(dane, tmp_path / "starsza")
    migruj()
    uklad, po, na_dysku = _uklad(dane.baza), wiersze(dane.baza), pliki(dane.katalog)
    with Serwer(dane, tmp_path, starsza) as s:
        assert not s.wstal()
        log = s.log.read_text("utf-8")
        assert s.p.returncode == ps.KODY["nowsze_dane"] and ps.OPISY["nowsze_dane"] in log, log[-3000:]
    assert (_uklad(dane.baza), wiersze(dane.baza), pliki(dane.katalog)) == (uklad, po, na_dysku)


def test_kopia_sprzed_aktualizacji_oddaje_baze_poprzedniej_wersji(dane, tmp_path):
    """Po nieudanej aktualizacji wraca baza z kopii, którą nowa wersja sama zrobiła przed migracją."""
    uklad = _uklad(dane.baza)
    for _ in range(2):  # drugi raz: człowiek próbuje tej samej aktualizacji jeszcze raz
        with Serwer(dane, tmp_path, REPO / "src") as s:
            assert s.wstal(), s.log.read_text("utf-8")[-3000:]
        assert _uklad(dane.baza)[0] == MIGRACJE[-1]
        for p in dane.katalog.glob("openkamil.db*"):
            p.unlink()
        kopia = min((dane.katalog / "kopie-danych").glob("openkamil-*.db"))
        shutil.copyfile(kopia, dane.baza)
        assert _uklad(dane.baza) == uklad and wiersze(dane.baza) == dane.przed


def test_poprzednia_wersja_umie_dalej_zapisywac_w_bazie_po_nowej(dane):
    """Wycofanie to dawny kod z nowymi migracjami (WYDANIA.md): pisze po staremu, więc nowa kolumna bez wartości
    domyślnej albo zabrana stara zatrzymałaby mu pracę."""
    migruj()
    with sqlite3.connect(dane.baza) as b:
        for tabela, lista in dane.przed.items():
            for w in lista:
                kolumny, znaki = ", ".join(w), ", ".join("?" * len(w))
                ten_sam = " AND ".join(f"{k} IS ?" for k in w)
                b.execute(f'DELETE FROM "{tabela}" WHERE {ten_sam}', list(w.values()))  # noqa: S608
                b.execute(f'INSERT INTO "{tabela}" ({kolumny}) VALUES ({znaki})', list(w.values()))  # noqa: S608
    b.close()
    assert ubylo(dane.przed, wiersze(dane.baza)) == []
