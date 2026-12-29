"""Udostępniony folder domowy ma w sobie Dokumenty, a macOS czeka z nimi na odpowiedź człowieka. Lista plików, karta,
cofnięcie, stałe zadanie i notatki nie stoją przez to w miejscu ani nie zatrzymują innych rozmów."""

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from openkamil import config, dysk, narzedzia, o_kliencie, szkice
from openkamil import czekanie_na_system as cz
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import plik_dla_osoby, warunki
from openkamil.wiedza import obsidian

from .test_czekanie_na_system import Okno, doczekaj, w_watku, wznowienia


@pytest.fixture
def mac(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(cz, "LIMIT_S", 0.2)
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    migruj()
    dom = tmp_path / "dom"
    for n in ("Documents/Umowy", "Praca", "Kosz"):
        (dom / n).mkdir(parents=True)
    (dom / "Documents" / "umowa.txt").write_text("treść umowy")
    (dom / "Praca" / "umowa-kopia.txt").write_text("kopia")
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(dom)]))
    monkeypatch.setattr(Path, "home", lambda: dom)
    monkeypatch.setattr(dysk, "kosz", lambda: dom / "Kosz")
    cz._wpuszczone.clear()
    o = Okno(dom / "Documents")
    o.dom = dom
    for nazwa in ("scandir", "listdir"):
        prawdziwe = getattr(os, nazwa)

        def czeka(sciezka=".", prawdziwe=prawdziwe):
            if not isinstance(sciezka, int):  # deskryptor: sprzątanie katalogu tymczasowego
                o.przejdz(sciezka)
            return prawdziwe(sciezka)

        monkeypatch.setattr(os, nazwa, czeka)
    yield o
    o.odpowiedz(True)
    doczekaj(lambda: not cz._trwajace)
    cz._gotowe.clear()
    cz._wpuszczone.clear()


def praca(watek="1", slowa=("uporządkuj umowy",)):
    return wznowienia(
        narzedzia.Praca(
            Gdzie("wlasciciel", "slack:T", autor="U", prywatna=True),
            kto="slack:T:U",
            miejsce=Miejsce("slack", "T", "D", watek),
            slowa=slowa,
        )
    )


def call(p, narz, **a):
    if narz in ("dysk_lista", "klient_sprawdz"):
        return narzedzia.wywolaj(p, narz, a)
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": narz, "argumenty": a})


def szybko(f, ile_s=3.0):
    start = time.monotonic()
    wynik = f()
    assert time.monotonic() - start < ile_s
    return wynik


def wpusc(mac):
    mac.odpowiedz(True)
    assert doczekaj(lambda: not cz._trwajace)


def test_lista_pomija_czekajacy_folder_i_mowi_co_kliknac(mac):
    p = praca()
    wynik, blad = szybko(lambda: call(p, "dysk_lista", szukaj="umowa"))
    assert not blad
    r = json.loads(wynik)
    assert [w["sciezka"] for w in r["wyniki"]] == [str(mac.dom / "Praca" / "umowa-kopia.txt")]
    assert r["bez_zgody_macos"] == [str(mac.dom / "Documents")]
    assert "kliknij „Pozwól”" in r["co_dalej"] and "„Dokumenty”" in r["co_dalej"]
    drugi = json.loads(szybko(lambda: call(p, "dysk_lista", szukaj="umowa"))[0])
    assert "kliknij" not in drugi["co_dalej"] and mac.otwarcia == 1  # prośba raz, jedno okno systemu


def test_po_zgodzie_zadanie_wraca_i_widzi_wszystko(mac):
    p = praca()
    call(p, "dysk_lista", szukaj="umowa")
    wpusc(mac)
    assert doczekaj(lambda: p.powroty) and "„Dokumenty”" in p.powroty[0][0]
    wynik = json.loads(call(praca("2"), "dysk_lista", szukaj="umowa")[0])
    assert len(wynik["wyniki"]) == 3 and "bez_zgody_macos" not in wynik


@pytest.mark.skipif(
    sys.platform == "win32", reason="odczyt i przenoszenie pliku po macowemu; okno zgody na folder jest tylko na Macu"
)
def test_otwarcie_pliku_ma_limit(mac):
    p, plik = praca(), str(mac.dom / "Documents" / "umowa.txt")
    wynik, blad = szybko(lambda: call(p, "dysk_otworz", plik=plik))
    assert blad and "kliknij „Pozwól”" in wynik
    wpusc(mac)
    assert "treść umowy" in call(p, "dysk_otworz", plik=plik)[0]


def karta_przeniesienia(mac):
    """Karta przygotowana, gdy macOS wpuszczał; potem zgoda wygasła i okno pyta od nowa."""
    mac.odpowiedz(True)
    p = praca()
    f, cel = mac.dom / "Documents" / "umowa.txt", mac.dom / "Praca" / "umowa.txt"
    wynik, blad = call(p, "dysk_zmien", akcja="przenies", plik=str(f), cel=str(cel))
    assert not blad, wynik
    return p, p.szkice[0], f, cel


def pyta_od_nowa(mac):
    assert doczekaj(lambda: not cz._trwajace)
    cz._wpuszczone.clear()
    mac._odpowiedz.clear()


@pytest.mark.skipif(
    sys.platform == "win32", reason="odczyt i przenoszenie pliku po macowemu; okno zgody na folder jest tylko na Macu"
)
@pytest.mark.usefixtures("najpierw_karta")
def test_karta_czeka_bez_blokady_i_da_sie_kliknac_jeszcze_raz(mac):
    p, karta, f, cel = karta_przeniesienia(mac)
    pyta_od_nowa(mac)
    odp = []
    t = w_watku(lambda: odp.append(szkice.zatwierdz(karta, p.kto)))
    assert doczekaj(lambda: cz._trwajace) and not dysk._cofanie.locked()
    t.join(3)
    assert not odp[0].ok and "kliknij „Pozwól”" in str(odp[0].tekst) and f.exists()
    wpusc(mac)
    assert szkice.zatwierdz(karta, p.kto).ok and cel.read_text() == "treść umowy"


@pytest.mark.skipif(
    sys.platform == "win32", reason="odczyt i przenoszenie pliku po macowemu; okno zgody na folder jest tylko na Macu"
)
@pytest.mark.usefixtures("najpierw_karta")
def test_cofniecie_czeka_bez_blokady(mac):
    p, karta, f, cel = karta_przeniesienia(mac)
    assert szkice.zatwierdz(karta, p.kto).ok and not f.exists()
    pyta_od_nowa(mac)
    odp = []
    t = w_watku(lambda: odp.append(call(p, "dysk_cofnij")))
    assert doczekaj(lambda: cz._trwajace) and not dysk._cofanie.locked()
    t.join(3)
    assert odp[0][1] and "kliknij „Pozwól”" in odp[0][0] and cel.exists()
    wpusc(mac)
    wynik, blad = call(p, "dysk_cofnij")
    assert not blad and "cofnięte w całości" in wynik and f.read_text() == "treść umowy"


def test_stale_zadanie_sprawdza_folder_z_limitem(mac):
    w = {"rodzaj": "plik", "sciezka": str(mac.dom / "Documents")}
    with pytest.raises(warunki.BladWarunku) as e:
        szybko(lambda: warunki.odcisk(w))
    assert "kliknij „Pozwól”" in str(e.value.args[0])
    wpusc(mac)
    assert warunki.odcisk(w)


def test_plik_dla_osoby_nie_mowi_ze_go_nie_ma(mac, monkeypatch):
    with pytest.raises(cz.CzekaNaZgode):
        szybko(lambda: plik_dla_osoby._plik(str(mac.dom / "Documents" / "umowa.txt")))


def test_przeglad_klienta_pomija_folder_i_wraca_po_zgodzie(mac):
    (mac.dom / "Praca" / "Hurtownia Demo oferta.txt").write_text("x")
    p = praca()
    wynik, blad = szybko(lambda: call(p, "klient_sprawdz", nazwa="Hurtownia Demo"), 10)
    assert not blad and "Hurtownia Demo oferta.txt" in wynik and "kliknij „Pozwól”" in wynik
    wpusc(mac)
    assert doczekaj(lambda: p.powroty)
    assert o_kliencie.czekanie_na_system._praca.get() is None


def test_notatki_z_czekajacego_folderu(mac):
    sejf = mac.dom / "Documents" / "Notatki"
    sejf.mkdir()
    (sejf / "Oferta.md").write_text("rabat dla piekarni")
    s = obsidian.zapisz_sejf(str(sejf))
    assert szybko(lambda: obsidian.stan(s))["notatek"] is None
    p, inna = praca(), praca("2")
    wynik, blad = szybko(lambda: call(p, "obsidian_szukaj", zapytanie="rabat"))
    assert blad and "kliknij „Pozwól”" in wynik
    assert not obsidian._blokada.locked()
    assert "nie powtarzaj" in call(inna, "obsidian_czytaj", notatka="Oferta")[0]
    wpusc(mac)
    assert obsidian.stan(s)["notatek"] == 1
    assert "Oferta.md" in call(p, "obsidian_szukaj", zapytanie="rabat")[0]


def test_okno_wyboru_pliku_nie_zaglada_do_folderow_czlowieka(mac, monkeypatch):
    from openkamil.ekran import narzedzia_ekranu as ne

    monkeypatch.setattr(ne, "_katalogi", lambda: [mac.dom])
    pobrane = mac.dom / "Downloads" / "Kamil"
    pobrane.mkdir(parents=True)
    (pobrane / "faktura.pdf").write_bytes(b"%PDF")
    (pobrane / "klucze.pdf").symlink_to(pobrane / "faktura.pdf")
    mac.folder = mac.dom / "Downloads"
    p = praca()
    assert ne._plik_do_okna(p, "faktura.pdf") == pobrane / "faktura.pdf" and not mac.otwarcia
    for nazwa in ("klucze.pdf", "nie-ma.pdf"):
        with pytest.raises(narzedzia.BladPamieci, match="nie ma pliku"):
            szybko(lambda n=nazwa: ne._plik_do_okna(p, n))
    with pytest.raises(narzedzia.BladPamieci, match="nie ma pliku brak.txt"):
        szybko(lambda: ne._sciezka({"sciezka": str(mac.dom / "Downloads" / "brak.txt")}))
    wpusc(mac)
    with pytest.raises(narzedzia.BladPamieci, match="faktura.pdf"):  # teraz widać, co jest do wyboru
        ne._plik_do_okna(p, "nie-ma.pdf")
    assert sum(t.name == "folder-czlowieka" for t in threading.enumerate()) == 0
