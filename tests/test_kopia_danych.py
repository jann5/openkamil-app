"""Uszkodzony plik z danymi: Kamil wraca z ostatniej dobrej kopii, nic nie robi drugi raz i mówi o tym człowiekowi."""

# ruff: noqa: S603, S607 (stałe polecenia testu)
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from openkamil import decyzje, jezyk_okna, kolejka, pamiec, pamiec_md, powtorki, szkice
from openkamil import kopia_danych as kd
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.db.modele import Fakt, Rutyna, Szkic, WiadomoscAplikacji, ZgodaStala, ZlecenieWKolejce
from openkamil.db.polaczenie import sesja, silnik
from openkamil.pamiec import Gdzie

pytestmark = pytest.mark.tylko_sqlite
JA = Gdzie(autor="Ja")
TERAZ = datetime.now(UTC)


@pytest.fixture(autouse=True)
def baza():
    migruj()
    yield
    pamiec_md.wylacz_kopie()


def _plik():
    return ustawienia().katalog_danych / "openkamil.db"


def _zamknij():
    silnik().dispose()
    silnik.cache_clear()


def _uszkodz(p, sposob="srodek"):
    """Tak wygląda plik po zaniku prądu: pusty, zera na początku albo śmieci w środku."""
    _zamknij()
    for k in ("-wal", "-shm"):
        p.with_name(p.name + k).unlink(missing_ok=True)
    if sposob == "pusty":
        p.write_bytes(b"")
        return
    with open(p, "r+b") as f:
        f.seek(0 if sposob == "poczatek" else 4096 * 3)
        f.write(os.urandom(4096) if sposob == "srodek" else b"\0" * 4096)


def _napraw():
    wynik = kd.napraw()
    migruj()
    kd.po_przywroceniu()
    return wynik


def _zlecenie(stan, dane=None, **k):
    with sesja() as s:
        w = ZlecenieWKolejce(
            stan=stan,
            kanal="slack",
            zespol="T1",
            rozmowa="C1",
            watek="1.0",
            wiadomosc="1.0",
            dane=json.dumps(dane or {}),
            **{"zlecajacy": "U1", **k},
        )
        s.add(w)
        s.flush()
        return w.id


def _szkic(stan="czeka"):
    with sesja() as s:
        w = Szkic(
            kto="wlasciciel",
            osoba="wlasciciel",
            narzedzie="mail",
            argumenty="{}",
            tytul="Wysłać",
            podglad="x",
            stan=stan,
        )
        s.add(w)
        s.flush()
        return w.id


def _rutyna(nazwa, pora, nastepna):
    with sesja() as s:
        s.add(
            Rutyna(
                nazwa=nazwa,
                wlasciciel="ty",
                kanal="aplikacja",
                zespol="",
                rozmowa="aplikacja",
                tresc="raport",
                pora=json.dumps(pora),
                strefa="Europe/Warsaw",
                nastepna=nastepna,
            )
        )


def _wiadomosci():
    with sesja() as s:
        return list(s.scalars(select(WiadomoscAplikacji.tekst)).all())


# --- kopia ------------------------------------------------------------------------------------------------------------
def test_raz_na_dobe_i_zostaja_dwie(tmp_path):
    pamiec.zapisz_fakt(JA, "Faktury wysyłamy do Oli.")
    pierwsza = kd.zrob(TERAZ)
    assert pierwsza.stat().st_mode & 0o777 == 0o600 and pierwsza.parent.stat().st_mode & 0o777 == 0o700
    assert kd.zrob(TERAZ + timedelta(hours=3)) is None
    druga, trzecia = (kd.zrob(TERAZ + timedelta(days=d)) for d in (1, 2))
    assert kd.kopie() == [trzecia, druga]
    assert not list(kd._folder().glob(".*"))


def test_kopia_powstaje_w_trakcie_zapisu():
    with sesja() as s:
        s.add(Fakt(zakres="zespol", klucz="*", tekst="niezatwierdzony"))
        s.flush()
        k = kd.zrob()
    with sqlite3.connect(k) as b:
        assert b.execute("SELECT count(*) FROM pamiec").fetchone() == (0,)
    b.close()


def test_uszkodzona_baza_nie_wypiera_dobrej_kopii():
    dobra = kd.zrob(TERAZ)
    _uszkodz(_plik(), "poczatek")
    with pytest.raises(sqlite3.DatabaseError):
        kd.zrob(TERAZ + timedelta(days=1))
    assert kd.kopie() == [dobra] and not list(kd._folder().glob(".*"))


def test_malo_miejsca_zostawia_poprzednia(monkeypatch):
    dobra = kd.zrob(TERAZ)
    monkeypatch.setattr(kd.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(10, 9, 1))
    assert kd.zrob(TERAZ + timedelta(days=1)) is None and kd.kopie() == [dobra]


def test_usun_moje_dane_czysci_kopie():
    f = pamiec.zapisz_fakt(JA, "Tajna sprawa Zenona", "osoba")
    kd.zrob(TERAZ - timedelta(days=1))
    with sesja() as s:
        s.delete(s.get(Fakt, f.id))
    kd.zapomnij()
    assert len(kd.kopie()) == 1
    assert not any(b"Zenona" in p.read_bytes() for p in kd._folder().rglob("*") if p.is_file())


# --- powrót -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("sposob", ["pusty", "poczatek", "srodek"])
def test_uszkodzona_baza_wraca_z_kopii(sposob):
    pamiec.zapisz_fakt(JA, "Faktury wysyłamy do Oli.")
    kd.zrob()
    _uszkodz(_plik(), sposob)
    zepsuta = _plik().read_bytes()
    assert _napraw()
    with sesja() as s:
        assert s.scalar(select(Fakt.tekst)) == "Faktury wysyłamy do Oli."
    (odlozona,) = kd._folder().glob("uszkodzona-*")
    assert (odlozona / "openkamil.db").read_bytes() == zepsuta
    assert len(_wiadomosci()) == 1 and "wróciłem do kopii" in _wiadomosci()[0]
    assert not _napraw() and len(_wiadomosci()) == 1  # następny start: cisza
    kd.zrob(datetime.now(UTC) + timedelta(days=31))
    assert not odlozona.exists()


def test_zepsuta_kopia_ustepuje_starszej_a_bez_kopii_nic_sie_nie_zmienia():
    pamiec.zapisz_fakt(JA, "Stara.")
    kd.zrob(TERAZ - timedelta(days=1))
    nowsza = kd.zrob(TERAZ)
    nowsza.write_bytes(b"x" * 9000)
    _uszkodz(_plik())
    assert _napraw()
    _uszkodz(_plik(), "poczatek")
    for p in kd.kopie():
        p.unlink()
    przed = _plik().read_bytes()
    assert not kd.napraw() and _plik().read_bytes() == przed


def test_dobra_baza_i_blokada_nie_cofaja_danych():
    kd.zrob()
    pamiec.zapisz_fakt(JA, "Nowe.")
    assert not kd.napraw()
    _zamknij()
    _plik().chmod(0)
    try:
        assert not kd.napraw()
    finally:
        _plik().chmod(0o600)


def test_powrot_przerwany_w_polowie_konczy_sie_przy_nastepnym_starcie(monkeypatch):
    pamiec.zapisz_fakt(JA, "Faktury wysyłamy do Oli.")
    kd.zrob()
    _uszkodz(_plik())
    prawdziwe = os.replace

    def pada(a, b):
        if str(b) == str(_plik()):
            raise KeyboardInterrupt
        prawdziwe(a, b)

    monkeypatch.setattr(kd.os, "replace", pada)
    with pytest.raises(KeyboardInterrupt):
        kd.napraw()
    monkeypatch.setattr(kd.os, "replace", prawdziwe)
    assert not _plik().exists()
    assert _napraw()
    with sesja() as s:
        assert s.scalar(select(func.count(Fakt.id))) == 1


def test_urwany_znacznik_nie_blokuje_startu():
    """Prąd zgasł w trakcie powrotu do kopii: znacznik jest pusty, a stare karty i tak się zamykają."""
    karta = _szkic()
    kd.zrob()
    for zapis in ("", "{", '{"kopia": null}'):
        kd._znacznik().write_text(zapis)
        kd.po_przywroceniu()
        assert not kd._znacznik().exists()
    with sesja() as s:
        assert s.get(Szkic, karta).stan == "odrzucony"


def test_nic_nie_rusza_drugi_raz_i_zgody_wracaja_do_pytania():
    czeka, pracuje, gotowe = _zlecenie("czeka"), _zlecenie("pracuje", proby=1), _zlecenie("gotowe")
    oddaje = _zlecenie("oddaje", {"tekst": "Policz faktury", "oddaj": {}}, proby=1)  # wynik czekał na łącze
    karta, wykonany = _szkic(), _szkic("wykonany")
    with sesja() as s:
        s.add(ZgodaStala(kto="wlasciciel", rodzaj="mail", odbiorcy="[]", opis="maile", zrodlo="slowa", udzielil="ja"))
    for decyzja, miejsce in (
        ("nie_pytaj", "mail:ala@firma.pl"),
        ("pytaj", "mail:ola@inna.pl"),
        ("zakaz", "slack:T1:C1"),
    ):
        decyzje.zapisz(decyzje.Wpis("wlasciciel", decyzje.WYSYLKA, miejsce, decyzja, udzielil="wlasciciel"))
    wczoraj = TERAZ - timedelta(hours=5)
    _rutyna("Raport", {"rodzaj": "codziennie", "godzina": 9}, wczoraj)
    _rutyna(
        "Oferta dla Demo", {"rodzaj": "jednorazowo", "data": (TERAZ - timedelta(days=1)).date().isoformat()}, wczoraj
    )
    _rutyna("Na później", {"rodzaj": "jednorazowo", "data": "2099-01-01"}, datetime(2099, 1, 1, tzinfo=UTC))
    _rutyna("Mail od klienta", {"rodzaj": "jednorazowo", "data": "2099-01-01"}, wczoraj)  # zagląda przed terminem
    kd.zrob()
    pozniejsza_karta = _szkic()  # wisi w Slacku, a kopia o niej nie wie
    _uszkodz(_plik())
    assert _napraw()
    with sesja() as s:
        stany = {w.id: (w.stan, w.zakonczono is not None) for w in s.scalars(select(ZlecenieWKolejce))}
        # Bez `zakonczono`: autor dostanie wiadomość, gdy podłączy się jego komunikator.
        assert stany[czeka] == stany[pracuje] == stany[oddaje] == ("przerwane", False) and stany[gotowe][0] == "gotowe"
        assert s.get(Szkic, karta).stan == "odrzucony" and s.get(Szkic, wykonany).stan == "wykonany"
        assert s.scalars(select(ZgodaStala).where(ZgodaStala.cofnieto.is_(None))).all() == []
        assert [w.decyzja for w in decyzje.czynne()] == ["pytaj", "zakaz"]  # kopia nie wie, co odwołano po niej
        r = {x.nazwa: x for x in s.scalars(select(Rutyna))}
        assert r["Raport"].aktywna and r["Raport"].nastepna.replace(tzinfo=UTC) > TERAZ
        assert not r["Oferta dla Demo"].aktywna and r["Na później"].aktywna
        assert r["Mail od klienta"].aktywna and r["Mail od klienta"].nastepna.replace(tzinfo=UTC) >= TERAZ
    assert _szkic() > pozniejsza_karta
    assert szkice.czekajace("wlasciciel") != []
    (tekst,) = _wiadomosci()
    assert "„Oferta dla Demo”" in tekst and "Na później" not in tekst and "stałą zgodę" in tekst
    assert "dalej czekam: „Mail od klienta”" in tekst


def _po_cofnieciu(zmien_nowsza=None):
    """Powrót do poprzedniej wersji: baza nowej leży obok, a na jej miejscu jest ta sprzed aktualizacji."""
    kopia = kd.zrob()
    if zmien_nowsza is not None:
        zmien_nowsza()
    _zamknij()
    obok = ustawienia().katalog_danych.parent / "aktualizacja" / "po-nieudanej"
    obok.mkdir(parents=True, exist_ok=True)
    for p in ustawienia().katalog_danych.glob("openkamil.db*"):
        os.replace(p, obok / p.name)
    shutil.copy2(kopia, _plik())
    kiedy = kd._czas(kopia, kd._KOPIA).isoformat()
    kd._znacznik().write_text(json.dumps({"kopia": kiedy, "powod": "aktualizacja"}))
    return obok


def _zmien(id_, **k):
    with sesja() as s:
        for pole, w in k.items():
            setattr(s.get(ZlecenieWKolejce, id_), pole, w)


def test_po_powrocie_lista_mowi_co_moglo_wyjsc_a_co_na_pewno_nie():
    nietkniete = _zlecenie("czeka", {"tekst": "Policz faktury"})
    ruszylo = _zlecenie("czeka", {"tekst": "Napisz do Marka"})
    skonczone = _zlecenie("pracuje", {"tekst": "Wyślij ofertę"}, proby=1)
    ciag_dalszy = _zlecenie("czeka", {"tekst": "Reszta maili", "ciag": "z1-1"})
    prywatne = _zlecenie("czeka", {"tekst": "Moja podwyżka", "prywatna": True}, zlecajacy="U2")
    rutyna = _zlecenie("pracuje", {"tekst": "Raport"}, zrodlo="rutyna")

    def nowa_wersja():
        _zmien(ruszylo, stan="pracuje", proby=1, zaczeto=TERAZ)
        _zmien(skonczone, stan="gotowe", zakonczono=TERAZ)

    _po_cofnieciu(nowa_wersja)
    kd.po_przywroceniu()
    (tekst,) = _wiadomosci()
    assert f"- „Policz faktury”: {kd.NIC_NIE_WYSZLO}\n" in tekst
    assert f"- „Napisz do Marka”: {kd.MOGLO_WYJSC}\n" in tekst
    assert f"- „Reszta maili”: {kd.MOGLO_WYJSC}\n" in tekst  # wcześniejsze kroki mogły już coś wysłać
    assert "ofertę" not in tekst and "Raport" not in tekst
    assert "podwyżka" not in tekst and kd.PRYWATNE.format(ile=1) in tekst
    with sesja() as s:
        w = {x.id: (x.stan, json.loads(x.dane).get("po_kopii"), x.blad) for x in s.scalars(select(ZlecenieWKolejce))}
        assert powtorki.po_kopii(json.loads(s.get(ZlecenieWKolejce, ciag_dalszy).dane)["ciag"])
        assert not powtorki.po_kopii(json.loads(s.get(ZlecenieWKolejce, nietkniete).dane)["ciag"])
    assert w[nietkniete][:2] == ("przerwane", "nic") and w[ruszylo][:2] == ("przerwane", "moglo")
    assert w[skonczone][0] == "gotowe" and w[rutyna] == ("przerwane", None, kd.POWOD)
    assert "Moja podwyżka" in w[prywatne][2]  # autor dostaje swoją treść w swojej rozmowie
    # W aplikacji właściciel widzi zlecenia z kanałów, a cudzego prywatnego nie widzi i nie ruszy.
    k = kolejka.KolejkaZlecen()
    assert {x["id"] for x in k.przerwane()} == {nietkniete, ruszylo, ciag_dalszy}
    assert k.dokoncz_zlecenie(prywatne, None) == kolejka.Odp(False, kolejka.DOKONCZ_TYLKO_ZLECAJACY)


@pytest.mark.parametrize("obok", ["brak", "stara", "smieci"])
def test_bez_pewnej_bazy_nowej_wersji_kazde_zlecenie_moglo_wyjsc(obok):
    id_ = _zlecenie("czeka", {"tekst": "Policz faktury"})
    baza = _po_cofnieciu() / "openkamil.db"
    if obok == "brak":
        shutil.rmtree(baza.parent)
    elif obok == "stara":  # z wcześniejszego powrotu
        os.utime(baza, (time.time() - 86400,) * 2)
    else:
        baza.write_bytes(b"x" * 8192)
    kd.po_przywroceniu()
    with sesja() as s:
        assert json.loads(s.get(ZlecenieWKolejce, id_).dane)["po_kopii"] == "moglo"


def test_dluga_lista_jest_ucieta():
    for i in range(kd.NA_LISCIE + 3):
        _zlecenie("czeka", {"tekst": f"Zlecenie {i} " + "bardzo długie " * 40})
    kd.zrob()
    _uszkodz(_plik())
    assert _napraw()
    (tekst,) = _wiadomosci()
    assert "- i jeszcze 3" in tekst and tekst.count("\n- „") == kd.NA_LISCIE and len(tekst) < 5000
    en = jezyk_okna.przetlumacz({"tekst": tekst})["tekst"]  # tak czyta ją angielskie okno
    assert "\n- and 3 more" in en and en.count("\n- “Zlecenie") == kd.NA_LISCIE
    assert not re.search("[ąćęłńóśźż„]", re.sub(r"“[^”]*”", "", en), re.I), en


def test_pamiec_po_kopii_wraca_z_plikow_md():
    zostaje = pamiec.zapisz_fakt(JA, "Faktury wysyłamy do Oli.")
    zmieni = pamiec.zapisz_fakt(JA, "Hurtownia Demo płaci w 14 dni.", encje=["klient: Hurtownia Demo"])
    zapomni = pamiec.zapisz_fakt(JA, "Biuro jest przy Długiej 5.")
    kd.zrob()
    pamiec.zmien_fakt(JA, zmieni.id, "Hurtownia Demo płaci w 30 dni.")
    pamiec.zmien_fakt(JA, zapomni.id, "")
    pamiec.zapisz_fakt(JA, "Magazyn otwieramy o 7.")
    pamiec.zapisz_fakt(JA, "Wolę spotkania rano.", "osoba")
    pamiec_md.odswiez_kopie(wymus=True)
    _uszkodz(_plik())
    assert _napraw()
    with sesja() as s:
        fakty = {f.tekst: f.zakres for f in s.scalars(select(Fakt).where(Fakt.stan == "aktualny"))}
        assert s.get(Fakt, zostaje.id).stan == "aktualny"
    assert fakty == {
        "Faktury wysyłamy do Oli.": "zespol",
        "Hurtownia Demo płaci w 30 dni.": "zespol",
        "Magazyn otwieramy o 7.": "zespol",
        "Wolę spotkania rano.": "osoba",
    }


def test_stare_pliki_md_nie_cofaja_pamieci():
    pamiec.zapisz_fakt(JA, "Pierwszy.")
    pamiec_md.odswiez_kopie(wymus=True)
    stan = json.loads(pamiec_md._plik_stanu().read_text())
    stan["zapisano"] = (TERAZ - timedelta(days=3)).isoformat()
    pamiec_md._plik_stanu().write_text(json.dumps(stan))
    pamiec.zapisz_fakt(JA, "Drugi.")
    kd.zrob()
    _uszkodz(_plik())
    assert _napraw()
    with sesja() as s:
        assert set(s.scalars(select(Fakt.tekst).where(Fakt.stan == "aktualny"))) == {"Pierwszy.", "Drugi."}


# --- prawdziwy serwer -------------------------------------------------------------------------------------------------
def test_prawdziwy_serwer_wstaje_na_uszkodzonych_danych():
    pamiec.zapisz_fakt(JA, "Faktury wysyłamy do Oli.")
    kd.zrob()
    _uszkodz(_plik())
    with socket.create_server(("127.0.0.1", 0)) as g:
        port = g.getsockname()[1]
    p = subprocess.Popen([sys.executable, "-m", "openkamil", "serwer", "--port", str(port)], env=os.environ.copy())
    try:
        koniec = time.monotonic() + 40
        while True:
            assert p.poll() is None and time.monotonic() < koniec
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/zdrowie", timeout=2) as r:
                    assert r.status == 200
                    break
            except OSError:
                time.sleep(0.2)
    finally:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    assert len(_wiadomosci()) == 1
    with sesja() as s:
        assert s.scalar(select(Fakt.tekst)) == "Faktury wysyłamy do Oli."


# --- kopia przed zmianą układu bazy przez nową wersję --------------------------------------------------------------------
def _cofnij_uklad(wersja="0017"):
    """Baza sprzed ostatniej migracji, taka jak u człowieka tuż przed aktualizacją."""
    from alembic import command
    from alembic.config import Config

    from openkamil.__main__ import KORZEN

    _zamknij()
    cfg = Config()
    cfg.set_main_option("script_location", str(KORZEN / "migrations"))
    cfg.set_main_option("sqlalchemy.url", ustawienia().url_bazy)
    command.downgrade(cfg, wersja)


def _wersja(p):
    with sqlite3.connect(p) as b:
        (w,) = b.execute("SELECT version_num FROM alembic_version").fetchone()
    b.close()
    return w


def test_przed_zmiana_ukladu_powstaje_jedna_kopia_starej_bazy():
    from openkamil.__main__ import KORZEN

    m = KORZEN / "migrations"
    pamiec.zapisz_fakt(JA, "Klient płaci w 14 dni")
    assert kd.przed_migracja(m) is None and kd.kopie() == []  # zwykły start: układ aktualny
    _cofnij_uklad()
    stara = _wersja(_plik())
    kopia = kd.przed_migracja(m)
    assert _wersja(kopia) == stara and kopia.stat().st_mode & 0o777 == 0o600
    assert kd.przed_migracja(m) is None and kd.kopie() == [kopia]  # migracja się nie udała i start jest ponawiany
    migruj()
    assert _wersja(_plik()) != stara
    with sqlite3.connect(kopia) as b:
        assert b.execute("SELECT count(*) FROM pamiec").fetchone() == (1,)
    b.close()


def _po_aktualizacji():
    """Kopia sprzed zmiany układu i baza już po niej."""
    from openkamil.__main__ import KORZEN

    _cofnij_uklad()
    kopia = kd.przed_migracja(KORZEN / "migrations")
    migruj()
    return kopia


def test_kopia_dobowa_nie_wypiera_kopii_sprzed_aktualizacji_az_kamil_skonczy_zlecenie():
    _zlecenie("gotowe", zaczeto=TERAZ - timedelta(days=1), zakonczono=TERAZ + timedelta(hours=1))  # zaczęte przed nią
    sprzed = _po_aktualizacji()
    for d in (1, 2, 3):
        dzienna = kd.zrob(TERAZ + timedelta(days=d))
    assert len(kd.kopie()) == 3 and sprzed in kd.kopie()
    _zlecenie("blad", zaczeto=TERAZ + timedelta(days=3), zakonczono=TERAZ + timedelta(days=3))
    ostatnia = kd.zrob(TERAZ + timedelta(days=4))
    assert kd.kopie() == [ostatnia, dzienna, sprzed]
    _zlecenie("gotowe", zaczeto=TERAZ + timedelta(days=4), zakonczono=TERAZ + timedelta(days=4))
    nowa = kd.zrob(TERAZ + timedelta(days=5))
    assert kd.kopie() == [nowa, ostatnia]


def test_kopia_sprzed_aktualizacji_zostaje_najdluzej_miesiac():
    sprzed = _po_aktualizacji()
    for d in (28, 29):
        kd.zrob(TERAZ + timedelta(days=d))
    assert sprzed in kd.kopie()
    kd.zrob(TERAZ + timedelta(days=32))
    assert sprzed not in kd.kopie()


def test_usun_moje_dane_czysci_kopie_sprzed_aktualizacji_i_baze_po_nieudanej():
    f = pamiec.zapisz_fakt(JA, "Tajna sprawa Zenona", "osoba")
    sprzed = _po_aktualizacji()
    assert b"Zenona" in sprzed.read_bytes()
    odlozona = ustawienia().katalog_danych.parent / "aktualizacja" / "po-nieudanej"
    odlozona.mkdir(parents=True)
    (odlozona / "openkamil.db").write_bytes(b"Zenona")
    with sesja() as s:
        s.delete(s.get(Fakt, f.id))
    kd.zapomnij()
    assert not odlozona.parent.exists() and len(kd.kopie()) == 1
    assert not any(b"Zenona" in p.read_bytes() for p in kd._folder().rglob("*") if p.is_file())


def _pelny_dysk(monkeypatch):
    monkeypatch.setattr(kd.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(10, 9, 1))


def _zla_kopia(monkeypatch):
    prawdziwa = kd._uszkodzona
    monkeypatch.setattr(kd, "_uszkodzona", lambda p: p.name == ".nowa.db" or prawdziwa(p))


def _brak_praw(_):
    kd._folder().write_text("plik zamiast folderu")


@pytest.mark.parametrize(
    ("psuj", "powod"), [(_pelny_dysk, "brak_miejsca"), (_zla_kopia, "brak_kopii"), (_brak_praw, "brak_kopii")]
)
def test_bez_kopii_start_sie_konczy_a_baza_zostaje_nietknieta(monkeypatch, capsys, psuj, powod):
    """Cała droga startu serwera: migracja nie rusza, a człowiek dostaje zdanie, co zrobić."""
    from openkamil import __main__ as m
    from openkamil import przyczyna_startu as ps

    _cofnij_uklad()
    przed = _plik().read_bytes()
    psuj(monkeypatch)
    monkeypatch.setattr(ps, "_malo_miejsca", lambda: False)
    monkeypatch.setattr(m, "migruj", lambda: pytest.fail("migracja ruszyła bez kopii"))
    monkeypatch.setattr("logging.config.dictConfig", lambda _: None)
    with socket.create_server(("127.0.0.1", 0)) as g:
        port = g.getsockname()[1]
    start = m.serwer if hasattr(m.serwer, "__wrapped__") else ps.z_przyczyna(m.serwer)
    with pytest.raises(SystemExit) as e:
        start("127.0.0.1", port)
    assert e.value.code == ps.KODY[powod] and ps.OPISY[powod] in capsys.readouterr().err
    assert _plik().read_bytes() == przed and kd.kopie() == []


def test_zepsuta_kopia_nie_liczy_sie_przy_ponownym_starcie():
    from openkamil.__main__ import KORZEN

    _cofnij_uklad()
    zla = kd._folder() / f"openkamil-{(TERAZ - timedelta(hours=1)).strftime(kd._CZAS)}.db"
    zla.parent.mkdir()
    zla.write_bytes(b"x" * 9000)
    dobra = kd.przed_migracja(KORZEN / "migrations")
    assert dobra != zla and not kd._uszkodzona(dobra)


def test_baza_z_nowszej_wersji_nie_wypiera_kopii():
    from openkamil.__main__ import KORZEN

    _zamknij()
    with sqlite3.connect(_plik()) as b:
        b.execute("UPDATE alembic_version SET version_num='9999_z_przyszlosci'")
    b.close()
    assert kd.przed_migracja(KORZEN / "migrations") is None and kd.kopie() == []


def test_powrot_z_kopii_z_pora_z_nowszej_wersji():
    wczoraj = TERAZ - timedelta(hours=5)
    _rutyna("Z polem", {"rodzaj": "codziennie", "godzina": 9, "od": "2027-01-04"}, wczoraj)
    _rutyna("Nieznana", {"rodzaj": "co_kwartal", "godzina": 9}, wczoraj)
    _rutyna("Zwykła", {"rodzaj": "codziennie", "godzina": 9}, wczoraj)
    kd.zrob()
    _uszkodz(_plik())
    assert _napraw()
    with sesja() as s:
        r = {x.nazwa: x for x in s.scalars(select(Rutyna))}
        assert r["Z polem"].aktywna and r["Z polem"].nastepna.replace(tzinfo=UTC) > TERAZ
        assert r["Zwykła"].nastepna.replace(tzinfo=UTC) > TERAZ
        assert r["Nieznana"].aktywna and r["Nieznana"].nastepna.replace(tzinfo=UTC) == wczoraj
