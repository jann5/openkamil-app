"""Klucz do haseł na serwerze: sam katalog danych nic nie zdradza, a na komputerze człowieka wszystko jest jak dotąd."""

# ruff: noqa: S603 (stałe polecenia testu)
import base64
import json
import os
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from openkamil import config, kalendarz_adres, klucz_serwera
from openkamil.bazy import polaczenia
from openkamil.kanaly import telegram_lokalny
from openkamil.kanaly.slack_centrala import SlackPrzezCentrale
from openkamil.kanaly.slack_lokalny import SlackNaKomputerze
from openkamil.kanaly.teams_centrala import TeamsPrzezCentrale
from openkamil.poczta import konta
from openkamil.rutyny.zaczep import Zaczep
from openkamil.telefon import Telefony
from openkamil.urzadzenia.sejf import Sejf
from tests.system import tylko_wlasciciel

HASLO, BOT, APP, BOT2 = "haslo-skrzynki-7Q", "xoxb-1-tajny-bot", "xapp-1-tajna-aplikacja", "xoxb-2-z-przycisku"
HASLO_BAZY, TELEGRAM = "haslo-bazy-9W", "123456:token-telegrama"
KALENDARZ = "https://kalendarz.example/private-tajny8K/basic.ics"


@pytest.fixture
def dane(tmp_path, monkeypatch):
    k = tmp_path / "dane"
    k.mkdir()
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(k))
    monkeypatch.delenv("OPENKAMIL_PLIK_KLUCZA_DANYCH", raising=False)
    # Tu liczy się zapis na dysku. Prawdziwy wątek łączyłby się z „wss://x” aż do końca testów, także cudzych.
    monkeypatch.setattr(Telefony, "start", lambda self: None)
    config.ustawienia.cache_clear()
    yield k
    config.ustawienia.cache_clear()


@pytest.fixture
def serwer(dane, tmp_path, monkeypatch):
    plik = tmp_path / "maszyna" / "klucz-danych"
    plik.parent.mkdir()
    plik.write_bytes(bytes(range(32)))
    monkeypatch.setenv("OPENKAMIL_PLIK_KLUCZA_DANYCH", str(plik))
    config.ustawienia.cache_clear()
    return plik


def _telefony(dane):
    return Telefony(dane, "wss://x", "https://strona.test/start/", lambda *_a: ("", None, True), lambda: [])


def _zapisz_wszystko(dane) -> list[str]:
    """Każde miejsce, w którym Kamil trzyma hasło albo token, przez jego prawdziwy kod. Zwraca tajne teksty."""
    u = config.ustawienia()
    skrzynka = konta.Konto("", "ala@firma.example", "Ala", "imap.x.example", 993, "smtp.x.example", 465, "ala")
    konta.dodaj(skrzynka, HASLO)
    p = SimpleNamespace(zespol="T1", nazwa_zespolu="Firma", link_rozmowy=None)
    SlackNaKomputerze(u)._zapisz(BOT, APP, p)
    c = SlackPrzezCentrale(u)
    c._dane["instalacja"] = {"token_bota": BOT2, "zespol": "T1"}
    c._zapisz()
    teams = TeamsPrzezCentrale(u, c)
    teams._dane["jednorazowy"] = "kod-teams-3Z"
    teams._zapisz()
    t = _telefony(dane)
    t.paruj("Telefon")
    (urz,) = t._dane["urzadzenia"].values()
    t.push.klucz_publiczny()
    zaczep = Zaczep(dane, "wss://x")._dane()
    sejf = Sejf(dane).dane
    (dane / "baza.txt").write_text(polaczenia._szyfruj("b1", polaczenia.Dane(host="h", haslo=HASLO_BAZY)))
    (dane / "telegram.txt").write_text(telegram_lokalny._szyfruj(TELEGRAM))
    kalendarz_adres._zapisz({"slack:T1:U0ANNA": [{"id": "a" * 12, "adres": KALENDARZ}]})
    tajne = [
        KALENDARZ,
        HASLO,
        BOT,
        APP,
        BOT2,
        "kod-teams-3Z",
        urz["klucz"],
        t._dane["token"],
        c._dane["token"],
        zaczep["token"],
        sejf["klucz"],
        sejf["znak"],
        sejf["pokoje"]["prosby"]["token"],
    ]
    return [*tajne, HASLO_BAZY, TELEGRAM, "PRIVATE KEY"]


def _odczytaj_wszystko(dane) -> str:
    """To samo po restarcie, oczami Kamila."""
    u = config.ustawienia()
    return "\n".join(
        [
            konta.haslo(konta.konto(None)),
            json.dumps(SlackNaKomputerze(u)._zapisane()),
            json.dumps((c := SlackPrzezCentrale(u))._dane),
            json.dumps(TeamsPrzezCentrale(u, c)._dane),
            json.dumps((t := _telefony(dane))._dane),
            t.push.plik.name + ("PRIVATE KEY" if b"PRIVATE KEY" in klucz_serwera.czytaj(t.push.plik) else ""),
            json.dumps(Zaczep(dane, "wss://x")._dane()),
            json.dumps(Sejf(dane).dane),
            polaczenia._odszyfruj("b1", (dane / "baza.txt").read_text()).haslo,
            telegram_lokalny._odszyfruj((dane / "telegram.txt").read_text()),
            json.dumps(kalendarz_adres._wczytaj()),
        ]
    )


def _tresc(dane) -> dict[str, bytes]:
    return {str(p.relative_to(dane)): p.read_bytes() for p in dane.rglob("*") if p.is_file()}


def test_sam_katalog_danych_nic_nie_zdradza(dane, serwer, monkeypatch, tmp_path):
    klucz_serwera.przy_starcie()
    tajne = _zapisz_wszystko(dane)
    pliki = _tresc(dane)
    parowanie = {"drugie_komputery.json", "moje_komputery.json"}  # ich treść sprawdza test_drugi_komputer
    assert set(klucz_serwera.PLIKI) - parowanie <= set(pliki)
    klucz = serwer.read_bytes()
    for nazwa, tresc in pliki.items():
        for t in [t.encode() for t in tajne] + [klucz]:
            assert t not in tresc and base64.b64encode(t) not in tresc, nazwa
        if not nazwa.endswith(".txt"):
            tylko_wlasciciel(dane / nazwa)
    # Klucz nie leży obok danych w żadnym ze starych miejsc.
    assert not {"klucz-danych", "poczta/klucz"} & set(pliki)
    # Kamil z kluczem czyta po restarcie wszystko, z kluczem kogoś innego nic.
    wszystko = _odczytaj_wszystko(dane)
    assert all(t in wszystko for t in tajne)
    serwer.write_bytes(b"x" * 32)
    for czytaj in (lambda: SlackNaKomputerze(config.ustawienia())._zapisane(), lambda: _telefony(dane)):
        with pytest.raises(klucz_serwera.BladKlucza, match="nie pasuje"):
            czytaj()
    with pytest.raises(konta.BladSkrzynki):
        konta.haslo(konta.konto(None))


def test_na_komputerze_czlowieka_jest_jak_dotad(dane):
    klucz_serwera.przy_starcie()
    tajne = _zapisz_wszystko(dane)
    assert not (dane / klucz_serwera.KONTROLNY).exists()
    # Stare miejsca kluczy i stary, jawny układ plików, które czyta też starsza wersja aplikacji.
    assert len((dane / "poczta" / "klucz").read_bytes()) == 32
    assert len(base64.b64decode((dane / "klucz-danych").read_bytes())) == 32
    assert json.loads((dane / "slack.json").read_text())["token_bota"] == BOT
    assert json.loads((dane / "slack_centrala.json").read_text())["instalacja"]["token_bota"] == BOT2
    assert len(json.loads((dane / "telefon.json").read_text())["urzadzenia"]) == 1
    wszystko = _odczytaj_wszystko(dane)
    assert all(t in wszystko for t in tajne)


def test_stare_dane_z_komputera_otwieraja_sie(dane):
    """Pliki zapisane ręcznie w układzie sprzed klucza na serwerze."""
    stary = {"pokoj": "a" * 32, "token": "b" * 64, "urzadzenia": {"u1": {"klucz": "S", "nazwa": "Mój"}}}
    (dane / "telefon.json").write_text(json.dumps(stary))
    (dane / "slack.json").write_text(json.dumps({"token_bota": BOT, "token_aplikacji": APP}))
    (dane / "poczta").mkdir()
    (dane / "poczta" / "klucz").write_bytes(b"p" * 32)
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    szyfr = base64.b64encode(b"n" * 12 + AESGCM(b"p" * 32).encrypt(b"n" * 12, HASLO.encode(), b"ala@firma.example"))
    assert konta._odszyfruj("ala@firma.example", szyfr.decode()) == HASLO
    assert _telefony(dane)._dane == stary
    assert SlackNaKomputerze(config.ustawienia())._zapisane()["token_aplikacji"] == APP


def test_jawne_pliki_sprzed_klucza_szyfruje_przy_starcie(dane, serwer):
    (dane / "slack.json").write_text(json.dumps({"token_bota": BOT, "token_aplikacji": APP}))
    klucz_serwera.przy_starcie()
    assert BOT.encode() not in (dane / "slack.json").read_bytes()
    assert SlackNaKomputerze(config.ustawienia())._zapisane()["token_bota"] == BOT
    przed = _tresc(dane)
    klucz_serwera.przy_starcie()
    assert _tresc(dane) == przed


def _uruchom(dane, plik):
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    env = os.environ | {
        "OPENKAMIL_KATALOG_DANYCH": str(dane),
        "OPENKAMIL_BAZA_URL": f"sqlite:///{dane}/openkamil.db",
        "OPENKAMIL_PLIK_KLUCZA_DANYCH": str(plik),
    }
    polecenie = [sys.executable, "-m", "openkamil", "serwer", "--port", str(port)]
    return subprocess.run(polecenie, env=env, cwd=dane, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize(
    ("tresc", "zdanie"),
    [(None, "Brakuje pliku z kluczem"), (b"za krotki", "9 bajtów zamiast 32"), (b"x" * 32, "nie pasuje do danych")],
)
def test_bez_dobrego_klucza_serwer_nie_rusza_i_niczego_nie_zmienia(dane, serwer, tresc, zdanie):
    klucz_serwera.przy_starcie()
    przed = _tresc(dane)
    if tresc is None:
        serwer.unlink()
    else:
        serwer.write_bytes(tresc)
    w = _uruchom(dane, serwer)
    assert w.returncode == klucz_serwera.BladKlucza.kod, w.stderr
    assert zdanie in w.stderr and "Co dalej:" in w.stderr and "Traceback" not in w.stderr
    assert _tresc(dane) == przed
    assert serwer.exists() is (tresc is not None)


def test_folder_zamiast_pliku_mowi_co_sprawdzic(dane, serwer):
    """Docker z `--volume` robi folder o nazwie brakującego pliku."""
    serwer.unlink()
    serwer.mkdir()
    with pytest.raises(klucz_serwera.BladKlucza, match="zwykły plik"):
        klucz_serwera.przy_starcie()
