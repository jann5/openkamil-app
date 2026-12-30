"""Obsidian: szukanie i czytanie notatek z wybranego sejfu, zapis tylko przez szkic, nigdy poza folderem.

Przykładowy sejf jest w tests/obsidian_przyklad; każdy test pracuje na jego kopii."""

import json
import os
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from openkamil import narzedzia, szkice, zachowanie
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.wiedza import obsidian
from tests.system import tylko_wlasciciel

PRZYKLAD = Path(__file__).parent / "obsidian_przyklad"
KLOS = "Klienci/Piekarnia Kłos.md"


@pytest.fixture
def sejf(tmp_path):
    root = tmp_path / "Sejf firmy"
    shutil.copytree(PRZYKLAD, root)
    obsidian.zapisz_sejf(str(root))
    return root.resolve()


@pytest.fixture
def praca(sejf):
    migruj()
    return narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T", autor="U"),
        kto="slack:T:U",
        miejsce=Miejsce("slack", "T", "C", "1"),
        slowa=("sprawdź notatki o piekarni",),
    )


def call(p, tool, **args):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": tool, "argumenty": args})


def js(p, tool, **args):
    wynik, blad = call(p, tool, **args)
    assert not blad, wynik
    return json.loads(wynik)


# --- szukanie i czytanie --------------------------------------------------------------------------------------------
def test_szukaj(praca):
    w = js(praca, "obsidian_szukaj", zapytanie="klos")  # bez polskich znaków też znajduje
    assert w["wyniki"][0]["notatka"] == KLOS and w["notatek_w_sejfie"] == 4
    assert {x["notatka"] for x in js(praca, "obsidian_szukaj", tag="klient")["wyniki"]} == {KLOS}
    assert js(praca, "obsidian_szukaj", tag="klient/krakow")["wyniki"][0]["notatka"] == KLOS
    w = js(praca, "obsidian_szukaj", zapytanie="14 dni zwrot")
    assert [x["notatka"] for x in w["wyniki"]] == ["Procedury/Reklamacje.md"]
    assert "14 dni" in w["wyniki"][0]["fragment"]
    assert js(praca, "obsidian_szukaj", zapytanie="Ania")["wyniki"][0]["notatka"] == KLOS  # właściwości
    assert js(praca, "obsidian_szukaj", zapytanie="mąki", folder="Projekty")["znalezione"] == 1
    assert len(js(praca, "obsidian_szukaj")["wyniki"]) == 4  # bez zapytania: ostatnio zmienione
    # Ukryte foldery (.obsidian, .trash) i tagi w kodzie nie istnieją dla Kamila.
    assert js(praca, "obsidian_szukaj", zapytanie="ZAKAZANE-SLOWO")["znalezione"] == 0
    assert js(praca, "obsidian_szukaj", zapytanie="SEKRET-Z-KONFIGURACJI")["znalezione"] == 0
    assert js(praca, "obsidian_szukaj", tag="nietag")["znalezione"] == 0


def test_czytaj_linki_i_linki_zwrotne(praca):
    w = js(praca, "obsidian_czytaj", notatka="Piekarnia Kłos")
    assert w["notatka"] == KLOS and "status: aktywny" in w["wlasciwosci"]
    assert {"klient", "klient/krakow", "rabat"} <= set(w["tagi"])
    assert w["linki"] == [{"cel": "Oferta 2026", "notatka": "Projekty/Oferta 2026.md"}]
    assert w["linki_zwrotne"] == ["Projekty/Oferta 2026.md", "Witaj.md"]
    w = js(praca, "obsidian_czytaj", notatka="[[Oferta 2026]]")
    cele = {x["cel"]: x["notatka"] for x in w["linki"]}
    assert cele == {"Piekarnia Kłos": KLOS, "../Procedury/Reklamacje.md": "Procedury/Reklamacje.md"}
    assert "Nie ma takiej notatki" not in cele  # link w bloku kodu to nie link
    assert js(praca, "obsidian_czytaj", notatka="Procedury/Reklamacje.md")["linki_zwrotne"] == [
        "Projekty/Oferta 2026.md",
        "Witaj.md",
    ]


def test_dluga_notatka_w_czesciach(praca, sejf, monkeypatch):
    monkeypatch.setattr(obsidian, "LIMIT_CZYTANIA", 50)
    w = js(praca, "obsidian_czytaj", notatka=KLOS)
    assert len(w["tresc"]) == 50 and w["dalej_od"] == 50
    assert js(praca, "obsidian_czytaj", notatka=KLOS, od=50)["tresc"].startswith(w["tresc"][50:] or "")


@pytest.mark.parametrize(
    "notatka", ["../poza.md", ".obsidian/ukryta.md", ".trash/Stara", "Klienci/../../poza", "/etc/passwd"]
)
def test_poza_sejfem_i_ukryte(praca, sejf, notatka):
    (sejf.parent / "poza.md").write_text("POZA-SEJFEM")
    wynik, blad = call(praca, "obsidian_czytaj", notatka=notatka)
    assert blad and "POZA-SEJFEM" not in wynik and "ZAKAZANE" not in wynik
    wynik, blad = call(praca, "obsidian_zapisz", notatka=notatka, tresc="x")
    assert blad and not praca.szkice
    assert (sejf.parent / "poza.md").read_text() == "POZA-SEJFEM"


def test_dowiazania_pomijane(praca, sejf, tmp_path):
    obcy = tmp_path / "obcy"
    obcy.mkdir()
    (obcy / "tajne.md").write_text("TAJNE-POZA [[Witaj]]")
    os.symlink(obcy, sejf / "Skrót")
    os.symlink(obcy / "tajne.md", sejf / "Tajne.md")
    assert js(praca, "obsidian_szukaj", zapytanie="TAJNE-POZA")["znalezione"] == 0
    for n in ("Tajne", "Skrót/tajne.md"):
        wynik, blad = call(praca, "obsidian_czytaj", notatka=n)
        assert blad and "TAJNE-POZA" not in wynik
        wynik, blad = call(praca, "obsidian_dopisz", notatka=n, tresc="x")
        assert blad
    assert (obcy / "tajne.md").read_text() == "TAJNE-POZA [[Witaj]]"
    assert "Skrót/tajne.md" not in js(praca, "obsidian_czytaj", notatka="Witaj")["linki_zwrotne"]


# --- zapis tylko przez szkic -----------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_zapis_bez_zgody_nic_nie_zmienia(praca, sejf):
    przed = (sejf / KLOS).read_text()
    wynik, blad = call(praca, "obsidian_dopisz", notatka=KLOS, tresc="- Nowy rabat 7%", pod_naglowkiem="Ustalenia")
    assert not blad and "czeka na zgodę" in wynik
    # Słowa „zgody”, których człowiek nie napisał, nic nie dają.
    wynik, _ = call(praca, "obsidian_dopisz", notatka=KLOS, tresc="- x", zgoda_czlowieka="tak, dopisz rabat")
    assert "czeka na zgodę" in wynik
    assert (sejf / KLOS).read_text() == przed and len(praca.szkice) == 1  # oba dopiski na jednej karcie
    # Bezpośrednie wykonanie z pominięciem karty też nie przechodzi.
    with pytest.raises(obsidian.BladObsidian):
        obsidian.dopisz(praca, {"notatka": KLOS, "tresc": "x"})
    sz = szkice.szkic(praca.szkice[0])
    assert "Ustalenia" in sz.podglad and "Nowy rabat 7%" in sz.podglad
    r = szkice.zatwierdz(sz.id, "slack:T:U")
    assert r.ok, r.tekst
    po = (sejf / KLOS).read_text()
    assert po.index("Nowy rabat 7%") < po.index("## Zadania") and po.index("Płatność") < po.index("Nowy rabat")
    assert po.startswith(przed.split("---\n# Piekarnia")[0])  # frontmatter słowo w słowo, z komentarzem
    assert not szkice.zatwierdz(sz.id, "slack:T:U").ok
    assert po.count("Nowy rabat 7%") == 1
    assert po.count("- x") == 1
    assert (sejf / KLOS).read_text() == po


def test_zgoda_slowami_wykonuje_od_razu(praca, sejf):
    praca.slowa = ("masz zgodę, dopisz to do notatki o piekarni",)
    wynik, blad = call(
        praca, "obsidian_dopisz", notatka="Piekarnia Kłos", tresc="Dzwonił szef piekarni.", zgoda_czlowieka="masz zgodę"
    )
    assert not blad and "bez karty" in wynik, wynik
    assert (sejf / KLOS).read_text().rstrip().endswith("Dzwonił szef piekarni.")


@pytest.mark.usefixtures("najpierw_karta")
def test_zapis_zachowuje_linki_tagi_i_wlasciwosci(praca, sejf):
    stara = (sejf / KLOS).read_text()
    tresc = obsidian.rozdziel(stara)[1]
    # Wersja bez [[Oferta 2026]] i #rabat: odmowa z wyjaśnieniem.
    bez = tresc.replace("[[Oferta 2026]]", "ofertę").replace(" #rabat", "")
    wynik, blad = call(praca, "obsidian_zapisz", notatka=KLOS, tresc=bez)
    assert blad and "[[Oferta 2026]]" in wynik and "#rabat" in wynik
    # Na wyraźną prośbę człowieka: karta mówi, co zniknie.
    call(praca, "obsidian_zapisz", notatka=KLOS, tresc=bez, usun_linki=True)
    assert "Usunie [[Oferta 2026]], #rabat" in szkice.szkic(praca.szkice[-1]).podglad
    szkice.odrzuc(praca.szkice[-1], "slack:T:U")
    # Zmiana treści i jednej właściwości: reszta frontmattera bez zmian i na swoim miejscu.
    nowa = tresc.replace("co tydzień", "dwa razy w tygodniu")
    wynik, blad = call(praca, "obsidian_zapisz", notatka=KLOS, tresc=nowa, wlasciwosci={"status": "wstrzymany"})
    assert not blad, wynik
    sz = szkice.szkic(praca.szkice[-1])
    assert "-Piekarnia z Krakowa, zamawia mąkę co tydzień." in sz.podglad and "+status: wstrzymany" in sz.podglad
    assert szkice.zatwierdz(sz.id, "slack:T:U").ok
    po = (sejf / KLOS).read_text()
    assert po == stara.replace("status: aktywny", "status: wstrzymany").replace("co tydzień", "dwa razy w tygodniu")
    # Model przepisał całą notatkę z frontmatterem: niezmienione klucze zostają jak były.
    call(praca, "obsidian_zapisz", notatka=KLOS, tresc=po.replace("Ania", "Ola"))
    assert szkice.zatwierdz(praca.szkice[-1], "slack:T:U").ok
    assert (sejf / KLOS).read_text() == po.replace("Ania", "Ola")


@pytest.mark.usefixtures("najpierw_karta")
def test_dopisek_zachowuje_reczna_zmiane(praca, sejf):
    call(praca, "obsidian_dopisz", notatka=KLOS, tresc="- od Kamila")
    with (sejf / KLOS).open("a") as f:
        f.write("- dopisane ręcznie\n")
    assert szkice.zatwierdz(praca.szkice[-1], "slack:T:U").ok
    po = (sejf / KLOS).read_text()
    assert "- dopisane ręcznie\n" in po and "- od Kamila" in po


@pytest.mark.usefixtures("najpierw_karta")
def test_notatki_z_koncami_linii_windowsa(praca, sejf):
    """Notatnik i wiele programów Windowsa kończy linie dwoma znakami. Kamil widzi w takiej notatce to samo, co w zwykłej
    (także linki i tagi za blokiem kodu), a po dopisaniu plik ma dalej jeden rodzaj końców linii."""
    for f in sejf.rglob("*.md"):
        f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    w = js(praca, "obsidian_czytaj", notatka="[[Oferta 2026]]")
    assert {"cel": "../Procedury/Reklamacje.md", "notatka": "Procedury/Reklamacje.md"} in w["linki"]
    assert "\r" not in w["tresc"] + w["wlasciwosci"]
    call(praca, "obsidian_dopisz", notatka=KLOS, tresc="Nowy rabat 7%", pod_naglowkiem="Ustalenia")
    assert szkice.zatwierdz(praca.szkice[-1], "slack:T:U").ok
    po = (sejf / KLOS).read_bytes()
    assert b"Nowy rabat 7%\r\n" in po and po.count(b"\n") == po.count(b"\r\n") and b"\r\r" not in po


@pytest.mark.usefixtures("najpierw_karta")
def test_notatka_zmieniona_od_podgladu(praca, sejf):
    call(praca, "obsidian_zapisz", notatka=KLOS, tresc="# Piekarnia", usun_linki=True)
    with (sejf / KLOS).open("a") as f:
        f.write("- dopisane ręcznie\n")
    r = szkice.zatwierdz(praca.szkice[-1], "slack:T:U")
    assert not r.ok and "zmieniła się od podglądu" in r.tekst
    assert "od Kamila" not in (sejf / KLOS).read_text()


@pytest.mark.usefixtures("najpierw_karta")
def test_nowa_notatka_w_nowym_folderze(praca, sejf):
    wynik, blad = call(
        praca,
        "obsidian_zapisz",
        notatka="Spotkania/2026-12-16 Piekarnia",
        tresc="Spotkanie z [[Piekarnia Kłos]]. #spotkanie",
        wlasciwosci={"tags": ["spotkanie"], "data": "2026-12-16"},
    )
    assert not blad, wynik
    assert not (sejf / "Spotkania").exists()
    assert szkice.zatwierdz(praca.szkice[-1], "slack:T:U").ok
    tekst = (sejf / "Spotkania/2026-12-16 Piekarnia.md").read_text()
    assert tekst.startswith("---\ntags:\n- spotkanie\ndata:") and tekst.endswith("#spotkanie")
    assert "Spotkania/2026-12-16 Piekarnia.md" in js(praca, "obsidian_czytaj", notatka=KLOS)["linki_zwrotne"]
    for zla in ("Spotkania/Co?", "Nowa: notatka", "A/[[b]]"):
        assert call(praca, "obsidian_zapisz", notatka=zla, tresc="x")[1]


# --- kto widzi -----------------------------------------------------------------------------------------------------
def test_dostep(praca, sejf):
    obcy = narzedzia.Praca(Gdzie("slack:T:U2", "slack:T", autor="U2"), kto="slack:T:U2")
    assert "teraz niedostępne" in call(obcy, "obsidian_szukaj", zapytanie="klos")[0]
    obsidian.zapisz_sejf(str(sejf), zespol=True)
    assert js(obcy, "obsidian_szukaj", zapytanie="klos")["wyniki"][0]["notatka"] == KLOS
    assert "teraz niedostępne" in call(obcy, "obsidian_dopisz", notatka=KLOS, tresc="x")[0]
    przeglad = narzedzia.Praca(Gdzie("wlasciciel", "slack:T"), przeglad=True)
    assert "teraz niedostępne" in call(przeglad, "obsidian_czytaj", notatka=KLOS)[0]
    assert "Notatki Obsidian firmy: tak" in zachowanie.kontekst(narzedzia=True)
    obsidian.odlacz()
    assert "teraz niedostępne" in call(praca, "obsidian_szukaj", zapytanie="klos")[0]
    assert "Notatki Obsidian" not in zachowanie.kontekst(narzedzia=True)


def test_api(sejf, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openkamil.wiedza.api import router

    app = FastAPI()
    app.include_router(router)
    k = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"})
    w = k.get("/ai/wiedza/obsidian").json()
    assert w == {"folder": str(sejf), "zespol": False, "notatek": 4, "obciete": False, "sejf_obsidian": True}
    assert k.delete("/ai/wiedza/obsidian").status_code == 204
    assert k.get("/ai/wiedza/obsidian").json()["folder"] is None
    for zly in ("/", str(Path.home()), str(ustawienia().katalog_danych), "wzgledny", str(tmp_path / "nie-ma")):
        r = k.put("/ai/wiedza/obsidian", json={"folder": zly})
        assert r.status_code == 400, zly
    r = k.put("/ai/wiedza/obsidian", json={"folder": str(sejf / "Klienci"), "zespol": True})
    assert r.status_code == 200 and r.json()["notatek"] == 1 and not r.json()["sejf_obsidian"]
    assert k.get("/ai/wiedza/obsidian", headers={"Origin": "https://zla-strona.example"}).status_code == 403
    tylko_wlasciciel(ustawienia().katalog_danych / obsidian.PLIK)


def test_bez_aliasow_yaml():
    bomba = "a: &a [x, x]\nb: &b [*a, *a]\nc: [*b, *b]\n"
    assert obsidian.wlasciwosci(bomba) == {}
    assert obsidian.wlasciwosci("tags: [a, b]\nstatus: ok") == {"tags": ["a", "b"], "status": "ok"}


@pytest.mark.usefixtures("najpierw_karta")
def test_szkic_starszy_niz_zgoda(praca, sejf):
    """Zgoda słowami na czekającą kartę („zatwierdzam”) działa jak klik."""
    call(praca, "obsidian_dopisz", notatka=KLOS, tresc="- przez szkice_zatwierdz")
    sz = szkice.szkic(praca.szkice[-1])
    praca.start = sz.utworzono + timedelta(seconds=1)
    praca.slowa = ("zatwierdzam",)
    wynik, _ = narzedzia.wywolaj(praca, "szkice_zatwierdz", {"zgoda_czlowieka": "zatwierdzam"})
    assert "Zatwierdzone 1 z 1" in wynik, wynik
    assert "przez szkice_zatwierdz" in (sejf / KLOS).read_text()


@pytest.mark.usefixtures("najpierw_karta")
def test_druga_wersja_notatki_zastepuje_pierwsza_na_karcie(praca, sejf):
    for tresc in ("# Plan\n\nwersja 1", "# Plan\n\nwersja 2"):
        t, blad = call(praca, "obsidian_zapisz", notatka="Plan na luty", tresc=tresc)
        assert not blad, t
    call(praca, "obsidian_zapisz", notatka="Inna", tresc="# Inna")
    assert len(praca.szkice) == 1
    r = szkice.zatwierdz(praca.szkice[0], praca.kto)
    assert r.ok and "Udało się" not in r.tekst
    assert "wersja 2" in next(sejf.rglob("Plan na luty.md")).read_text()
