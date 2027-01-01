"""`openkamil podlacz ai`: konto AI na serwerze zespołu z terminala, na udawanych programach dostawców."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from helpers import fake_adapter, new_store

from openkamil import podlaczenie_ai as p
from openkamil.ai import logowanie
from openkamil.ai.komunikatory import UstawieniaKanalu, WyborPracy, wczytaj, zapisz
from openkamil.ai.logowanie import PROGRAMY, BladAi, LogowanieAi
from openkamil.config import ustawienia
from openkamil.providers import login
from openkamil.teksty_en import ZDANIA
from openkamil.zespol import Zespol

CMD = "docker compose exec kamil openkamil podlacz ai"


def usluga(store) -> LogowanieAi:
    return LogowanieAi(store, {x: fake_adapter(x, store) for x in ("claude", "codex")})


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.setattr(ustawienia(), "polecenie_ai", CMD)
    store = new_store()

    class S:
        u = usluga(store)
        serwer = usluga(store)  # działający serwer: drugi proces na tych samych danych
        zespol = Zespol(tmp_path, "https://example.test")
        katalog = ustawienia().katalog_danych
        tekst = ""

        def uruchom(self, odpowiedzi=(), kody=(), czekaj=lambda _s: None):
            wyjscie: list[str] = []

            def z(lista):
                it = iter(lista)

                def nastepna(pytanie):
                    wyjscie.append(pytanie)
                    o = next(it, EOFError())
                    if isinstance(o, BaseException):
                        raise o
                    return o

                return nastepna

            wynik = p.podlacz_ai(wyjscie.append, z(odpowiedzi), z(kody), czekaj, usluga=self.u, zespol_=self.zespol)
            self.tekst = "\n".join(wyjscie)
            return wynik

    s = S()
    s.zespol.zapamietaj("slack", "T1", "UANIA")
    s.zespol.zapamietaj_nazwe("slack", "T1", "UANIA", "Ania")
    s.zespol.zapamietaj("slack", "T1", "UBARTEK")
    yield s
    s.u.zamknij()
    s.serwer.zamknij()


def numer(s, imie: str) -> str:
    return str([o["id"] for o in s.zespol.osoby()].index(imie) + 1)


def test_claude_od_zera_do_gotowego_z_poprawka_kodu_i_wyborem_wlasciciela(s):
    assert s.serwer.konto_do_pracy() is None
    assert s.uruchom(["1", numer(s, "UANIA")], ["", "PONOW", "GOOD-CODE"]) is True
    assert "https://auth.example.test/authorize" in s.tekst
    assert "Kod nie został przyjęty" in s.tekst and "Kod jest pusty" in s.tekst
    assert "GOOD-CODE" not in s.tekst
    assert s.zespol.wlasciciel("slack", "T1") == "UANIA"
    assert s.tekst.rstrip().endswith("ruszą same w ciągu minuty.")
    # Działający serwer widzi nowe konto bez ponownego uruchamiania.
    assert s.serwer.konto_do_pracy()[0] == "claude"


def test_chatgpt_kodem_urzadzenia(s):
    konto = s.u.store.account("codex", "lokalny", "lokalny")
    konto.state_dir.mkdir(parents=True, exist_ok=True)
    (konto.state_dir / "tryb_urzadzenia").touch()

    def zatwierdz(_s):
        (konto.state_dir / "zatwierdzone").touch()

    # Katalog konta już jest, więc lista mówi „wygasło” i podpowiada właśnie to konto.
    assert s.uruchom(["", numer(s, "UBARTEK")], czekaj=zatwierdz) is True
    assert "UP5P-ZPTY3" in s.tekst and "Bezpieczeństwo" in s.tekst
    assert s.serwer.konto_do_pracy()[0] == "chatgpt"


def test_wygasle_konto_serwer_i_polecenie_widza_to_samo(s):
    assert s.uruchom(["1", "1"], ["GOOD-CODE"])
    _, _, acct = s.serwer.konto_do_pracy()
    s.serwer.oznacz_wygasle("claude", acct)
    assert s.u.konto_do_pracy() is None  # drugi proces też wie
    assert s.uruchom([""], ["GOOD-CODE"]) is True  # Enter bierze wygasłe konto, właściciel już jest
    assert "połączenie wygasło" in s.tekst
    assert s.serwer.konto_do_pracy()[0] == "claude"


def test_komunikator_wskazujacy_martwe_konto_przechodzi_na_nowe(s):
    zapisz(s.katalog, "slack", UstawieniaKanalu(wybor=WyborPracy(dostawca="chatgpt", konto="lokalny")))
    assert s.uruchom(["1", "1"], ["GOOD-CODE"])
    assert wczytaj(s.katalog, "slack").wybor.dostawca == "claude"
    assert "Zlecenia z Slack" in s.tekst or "Slack" in s.tekst


def test_bez_nikogo_w_slacku_mowi_co_zrobic(s, tmp_path):
    s.zespol = Zespol(tmp_path / "pusty", "https://example.test")
    assert s.uruchom(["1"], ["GOOD-CODE"]) is False
    assert "„cześć”" in s.tekst and CMD in s.tekst and "Brakuje jeszcze właściciela" in s.tekst


@pytest.mark.parametrize("przerwa", [EOFError(), KeyboardInterrupt()])
def test_przerwane_logowanie_sprzata_i_podaje_polecenie(s, przerwa):
    assert s.uruchom(["1"], [przerwa]) is False
    assert s.tekst.rstrip().endswith(CMD)
    assert s.u.konta() == [] and not s.u._sesje


def test_niepelny_kod_mozna_wkleic_jeszcze_raz(s):
    assert s.uruchom(["1", numer(s, "UANIA")], ["NIEPELNY", "GOOD-CODE"]) is True
    assert "Kod nie został przyjęty. Skopiuj cały kod" in s.tekst and "nie odpowiedział" not in s.tekst


def test_wygasly_kod_konczy_logowanie_i_mowi_co_wpisac(s):
    """Program Claude po takim kodzie się kończy, więc prośba o kolejny kod prowadziłaby donikąd."""
    assert s.uruchom(["1"], ["WYGASLY"]) is False
    assert "Claude nie przyjął tego kodu. Mógł wygasnąć" in s.tekst and "accepted" not in s.tekst
    assert s.tekst.rstrip().endswith(CMD) and s.u.konta() == [] and not s.u._sesje


BEZ_SIECI = """
import sys, urllib.error
from pathlib import Path
from openkamil.ai import instalator
from openkamil.ai.logowanie import KLASY, LogowanieAi
from openkamil.podlaczenie_ai import podlacz_ai
from openkamil.providers import AccountStore
from openkamil.zespol import Zespol

def zainstaluj(*_a):
    raise urllib.error.URLError("brak sieci")

instalator.zainstaluj = zainstaluj
d = Path(sys.argv[1])
store = AccountStore(d / "konta")
brak = {p: KLASY[p](store, executable=[str(d / "brak" / p)]) for p in ("claude", "codex")}
u = LogowanieAi(store, brak, katalog_instalacji=d)
podlacz_ai(pytaj=lambda _p: "1", usluga=u, zespol_=Zespol(d, "https://example.test"))
u.zamknij()
"""


def test_brak_sieci_nie_wypisuje_sladu_bledu_w_oknie(tmp_path):
    """Osobny proces: pytest sam podpina dziennik, więc w nim ślad na ekranie nigdy by się nie pokazał."""
    r = subprocess.run(  # noqa: S603  (własny Python, stały tekst)
        [sys.executable, "-c", BEZ_SIECI, str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "OPENKAMIL_KATALOG_DANYCH": str(tmp_path), "PYTHONIOENCODING": "utf-8"},
    )
    assert "Nie udało się pobrać programu Claude. Sprawdź internet." in r.stdout, r.stderr
    assert "Traceback" not in r.stdout + r.stderr


@pytest.mark.parametrize(
    ("system", "pl", "en"),
    [
        ("darwin", "Komputer nie uruchomił programu Claude", "The computer didn’t start the {}"),
        ("linux", "Komputer nie uruchomił programu Claude", "The computer didn’t start the {}"),
        ("win32", "Windows nie pozwolił uruchomić programu Claude", "Windows didn’t let the {}"),
    ],
)
def test_program_ktory_nie_ruszyl_nie_zrzuca_winy_na_cudzy_system(s, monkeypatch, system, pl, en):
    def start(_self):
        raise OSError("brak wolnych terminali")

    monkeypatch.setattr(login.PtyLogin, "start", start)
    monkeypatch.setattr(logowanie, "sys", SimpleNamespace(platform=system))
    with pytest.raises(BladAi) as e:
        s.u.start("claude")
    assert str(e.value).startswith(pl)
    assert ZDANIA[str(e.value).replace("Claude", "{}")].startswith(en)


def test_blad_logowania_mowi_co_sie_stalo_i_co_wpisac(s, monkeypatch):
    def start(*_a, **_k):
        raise BladAi(502, "Nie udało się pobrać programu Claude: Brak połączenia.")

    monkeypatch.setattr(s.u, "start", start)
    assert s.uruchom(["1"]) is False
    assert "Brak połączenia" in s.tekst and s.tekst.rstrip().endswith(CMD)


@pytest.mark.parametrize(
    ("blad", "wynik", "slowa"),
    [
        ("auth", False, "odrzucił to logowanie"),
        ("billing", False, "czy plan jest opłacony"),
        ("overloaded", False, "za kilka minut"),
        ("rate_limit", True, "wyczerpany limit"),
    ],
)
def test_wynik_proby_konta(s, monkeypatch, blad, wynik, slowa):
    monkeypatch.setattr(s.u, "proba", lambda *_a: blad)
    assert s.uruchom(["1", "1"], ["GOOD-CODE"]) is wynik
    assert slowa in s.tekst and (wynik or CMD in s.tekst)


def test_serwer_zauwaza_program_pobrany_przez_polecenie(tmp_path, monkeypatch):
    store = new_store()
    monkeypatch.setenv("PATH", str(tmp_path))
    serwer = LogowanieAi(
        store, {x: fake_adapter(x, store) for x in ("claude", "codex")}, katalog_instalacji=tmp_path / "programy"
    )
    ad = serwer.adaptery["claude"]
    ad.exe = ["claude"]
    assert not serwer._zainstalowany(ad)
    program = tmp_path / "programy" / "bin" / PROGRAMY["claude"]
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    assert serwer._zainstalowany(ad) and ad.exe == [str(program)]
    serwer.zamknij()


@pytest.mark.parametrize("dostawca", ["claude", "codex"])
def test_program_dostawcy_na_linuksie_pisze_tylko_w_katalogu_danych(monkeypatch, dostawca):
    """Obraz serwera jest tylko do odczytu: dom i ustawienia programu muszą leżeć na trwałym woluminie."""
    from openkamil.providers import accounts

    monkeypatch.setattr(accounts.sys, "platform", "linux")
    store = new_store()
    konto = store.account(dostawca, "lokalny", "lokalny")
    env = store.env_for(konto)
    katalogi = [env["HOME"], env["CLAUDE_CONFIG_DIR" if dostawca == "claude" else "CODEX_HOME"]]
    assert all(store.base in accounts.Path(k).parents for k in katalogi)
