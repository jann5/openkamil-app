"""Zatwierdzona karta wykonuje się w rozmowie, w której powstała: ten sam folder, projekt i kopie plików, także gdy
zlecenie dawno się skończyło albo OpenKamil był w tym czasie wyłączony."""

import json
import shutil
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from openkamil import config, kamile, komputer, narzedzia, szkice, wysylka_pozniej
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.kanaly import zewnetrzne
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import Podglad

ANIA = "slack:T1:UANIA"
ZESPOL = "slack:T1"
WATEK = Miejsce("slack", "T1", "C1", "9.9")
ROZMOWY = {
    "prywatna": Gdzie("wlasciciel", ZESPOL, prywatna=True),
    "zamkniety kanal": Gdzie("wlasciciel", ZESPOL, widzowie=("UANIA", "UOLA")),
    "z osobami spoza zespolu": Gdzie("wlasciciel", ZESPOL, zewnetrzna=True),
    "kanal zespolu": Gdzie("wlasciciel", ZESPOL),
    "okno aplikacji": Gdzie("wlasciciel"),
}


@pytest.fixture(autouse=True)
def widziane(monkeypatch):
    """Rozmowa, w której narzędzie naprawdę się wykonało. Ono samo dopisuje do pliku w folderze tej rozmowy."""
    config.ustawienia.cache_clear()
    migruj()
    prace = []

    def wykonaj(p, a):
        with (narzedzia._folder(p) / "lista.txt").open("a") as f:
            f.write(a["co"])
        prace.append(p)
        return "dopisane"

    razem = lambda poz: Podglad(f"{len(poz)} wpisy", "\n".join(x["podglad"] for x in poz))  # noqa: E731
    n = narzedzia.Narzedzie(
        "probne",
        "x",
        {"co": ("string", True, "co")},
        wykonaj,
        podglad=lambda _p, a: Podglad(f"Dopisać {a['co']}?", f"Dopisek: {a['co']}"),
        razem=razem,
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, n])
    monkeypatch.setattr(zewnetrzne, "WOLNE", zewnetrzne.WOLNE | {"probne"})
    return prace


def praca(gdzie: Gdzie) -> narzedzia.Praca:
    p = narzedzia.Praca(gdzie, kto=ANIA if gdzie.zespol else "wlasciciel", miejsce=WATEK if gdzie.zespol else None)
    p.slowa, p.start = ("dopisz do listy",), datetime.now(UTC)
    return p


def popros(p: narzedzia.Praca, co: str = "sernik") -> int:
    wynik, _ = narzedzia.wywolaj(p, "probne", {"co": co})
    assert p.szkice, wynik
    return p.szkice[-1]


def pliki() -> dict[Path, str]:
    return {f.parent: f.read_text() for f in (config.ustawienia().katalog_danych / "komputer").rglob("lista.txt")}


def surowe(id_: int) -> dict:
    with sesja() as s:
        return json.loads(s.get(Szkic, id_).argumenty)


def stara_karta(id_: int) -> None:
    """Taka, jak zapisywał ją poprzedni OpenKamil."""
    a = surowe(id_)
    a.pop("_krag")
    with sesja() as s:
        s.get(Szkic, id_).argumenty = json.dumps(a)


@pytest.mark.parametrize("nazwa", ROZMOWY)
def test_wykonuje_sie_w_tej_samej_rozmowie(widziane, nazwa):
    p = praca(ROZMOWY[nazwa])
    tu = narzedzia._folder(p)
    r = szkice.zatwierdz(popros(p), p.zlecajacy)
    assert r.ok, r.tekst
    assert pliki() == {tu: "sernik"}
    (po,) = widziane
    assert (po.gdzie, po.miejsce) == (p.gdzie, p.miejsce)
    assert narzedzia._skad(po) == narzedzia._skad(p)


def test_foldery_rozmow_sa_rozne():
    assert len({narzedzia._folder(praca(g)) for g in ROZMOWY.values()}) == len(ROZMOWY)


@pytest.mark.parametrize("nazwa", ["prywatna", "zamkniety kanal", "z osobami spoza zespolu"])
def test_wspolna_karta_kilku_dzialan_pamieta_rozmowe(nazwa):
    p = praca(ROZMOWY[nazwa])
    popros(p, "sernik")
    id_ = popros(p, "makowiec")
    assert p.szkice == [id_], "dwa działania na jednej karcie"
    assert szkice.szkic(id_).gdzie == p.gdzie
    r = szkice.zatwierdz(id_, ANIA)
    assert r.ok, r.tekst
    assert pliki() == {narzedzia._folder(p): "sernikmakowiec"}


def test_stara_karta_mowi_ze_nie_wie_i_niczego_nie_zmienia(widziane):
    id_ = popros(praca(ROZMOWY["prywatna"]))
    stara_karta(id_)
    r = szkice.zatwierdz(id_, ANIA)
    assert not r.ok and widziane == [] and pliki() == {}
    assert "nie ma na niej, z której rozmowy pochodzi" in r.tekst and "jeszcze raz" in r.tekst


def test_stara_karta_po_angielsku_mowi_po_angielsku():
    p = praca(ROZMOWY["zamkniety kanal"])
    p.slowa = ("Please add the cheesecake to the list",)
    id_ = popros(p)
    stara_karta(id_)
    r = szkice.zatwierdz(id_, ANIA)
    assert not r.ok and "doesn’t say which conversation it came from" in r.tekst


def test_stara_karta_z_okna_aplikacji_dziala():
    """Okno aplikacji czyta jedna osoba, więc nie ma tu czego zgadywać."""
    p = praca(ROZMOWY["okno aplikacji"])
    id_ = popros(p)
    assert "_krag" not in surowe(id_)
    assert szkice.zatwierdz(id_, p.zlecajacy).ok


def test_narzedzie_nie_dostaje_zapisu_o_rozmowie():
    id_ = popros(praca(ROZMOWY["prywatna"]))
    assert surowe(id_)["_krag"] == {"prywatna": True}
    assert "_krag" not in szkice.szkic(id_).argumenty


@pytest.mark.parametrize("nazwa", ROZMOWY)
def test_wysylka_o_porze_zna_rozmowe(nazwa):
    """Zaplanowana wysyłka tworzy kartę od nowa, w chwili, gdy zlecenia dawno nie ma."""
    p = praca(ROZMOWY[nazwa])
    sz = szkice.szkic(popros(p))
    w = {k: getattr(sz, k) for k in ("kto", "osoba", "zespol", "krag", "narzedzie", "argumenty", "tytul", "podglad")}
    assert wysylka_pozniej._szkic(w).gdzie == p.gdzie
    if p.gdzie.zespol:
        del w["krag"]  # zapisana przez poprzedni OpenKamil
        assert wysylka_pozniej._szkic(w).gdzie.nieznane


def test_plik_dla_kamila_innej_osoby_to_kopia_z_chwili_karty(tmp_path):
    """Kamil może zmienić swój plik po pokazaniu karty, a pliki pracy kiedyś znikną."""
    p = praca(ROZMOWY["prywatna"])
    p.dawne = tmp_path / "dawne"
    p.dawne.mkdir()
    (p.dawne / "umowa.txt").write_text("wersja z karty")
    (kopia,) = kamile._sciezki_plikow(p, ["umowa.txt"])
    shutil.rmtree(p.dawne)
    assert Path(kopia).name == "umowa.txt" and Path(kopia).read_text() == "wersja z karty"


def test_folder_zespolu_nigdy_zamiast_nieznanego():
    with pytest.raises(narzedzia.BladPamieci, match="nie ma na niej"):
        narzedzia._folder(narzedzia.Praca(Gdzie("wlasciciel", ZESPOL, nieznane=True)))


# --- wszystkie narzędzia z kartą ---
Z_KARTA = sorted(n.nazwa for n in narzedzia.NARZEDZIA if n.podglad is not None)
# Karty dysku nie mają rozmowy: działają na ścieżkach z karty i tylko u właściciela.
PO_SCIEZKACH = {n for n in Z_KARTA if n.startswith("dysk_")}


@pytest.fixture
def szpieg(monkeypatch):
    """Każde narzędzie z kartą zapisuje, w jakiej rozmowie się wykonało, zamiast działać."""
    prace = {}

    def podstaw(n):
        return replace(
            n, wlaczone=lambda: True, nowosc=None, wykonaj=lambda p, _a: prace.setdefault(n.nazwa, p) and "ok"
        )

    monkeypatch.setattr(narzedzia, "NARZEDZIA", [podstaw(n) for n in narzedzia.NARZEDZIA])
    monkeypatch.setattr(narzedzia, "_sprawdz", lambda _n, a: a)
    return prace


@pytest.mark.parametrize("nazwa", ROZMOWY)
def test_kazde_narzedzie_z_karta_dostaje_rozmowe_karty(szpieg, nazwa):
    p = praca(ROZMOWY[nazwa])
    wykonane = [n for n in Z_KARTA if n not in PO_SCIEZKACH]
    assert len(wykonane) > 40
    for n in wykonane:
        sz = szkice.zapisz(p.gdzie, p.zlecajacy, n, {}, Podglad("Karta", "treść"), p.miejsce)
        assert szkice.zatwierdz(sz.id, p.zlecajacy, wroc=False).stan == szkice.WYKONANY, n
    inne = {n: (po.gdzie, po.miejsce) for n, po in szpieg.items() if (po.gdzie, po.miejsce) != (p.gdzie, p.miejsce)}
    assert set(szpieg) == set(wykonane) and inne == {}


@pytest.mark.parametrize("nazwa", ROZMOWY)
def test_zgoda_na_adres_dziala_tylko_w_tej_rozmowie(monkeypatch, nazwa):
    monkeypatch.setattr(komputer, "siec_lokalna", lambda: True)
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == "powloka_zezwol_adres")
    dostepne = replace(n, wlaczone=lambda: True, dla=None)
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [dostepne])
    p = praca(ROZMOWY[nazwa])
    a = {"adres": "localhost:3000", "po_co": "sklep"}
    sz = szkice.zapisz(p.gdzie, p.zlecajacy, n.nazwa, a, n.podglad(p, a), p.miejsce)
    r = szkice.zatwierdz(sz.id, p.zlecajacy, wroc=False)
    assert r.ok, r.tekst
    maja = {k for k, g in ROZMOWY.items() if komputer.adresy(narzedzia._folder(praca(g)))}
    # Zgoda dla całego zespołu działa też w jego rozmowach prywatnych i zamkniętych, nigdy odwrotnie.
    assert maja == ({nazwa, "prywatna", "zamkniety kanal"} if nazwa == "kanal zespolu" else {nazwa})
    zakres = {
        "prywatna": "z tej rozmowy prywatnej",
        "kanal zespolu": "tego zespołu",
        "okno aplikacji": "z okna aplikacji",
    }
    assert f"zleceniach {zakres.get(nazwa, 'z tej rozmowy')}. Cofniesz" in sz.podglad
