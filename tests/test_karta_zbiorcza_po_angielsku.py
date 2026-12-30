"""Karta z wieloma zmianami po angielsku: widać angielskie słowa programu, treść ludzi zostaje
dosłowna, a kliknięcie robi dokładnie to samo co na polskiej karcie."""

import re
import sys
from types import SimpleNamespace

import pytest

from openkamil import dysk, narzedzia, szkice, zakres_seria
from openkamil.jezyk_okna import dwa
from openkamil.kanaly import slowa_kart
from openkamil.pamiec import BladPamieci
from openkamil.poczta import smtp

from . import test_seria_maili as maile
from . import test_wiele_zmian
from .test_seria_maili import baza, wyslane  # noqa: F401
from .test_wiele_zmian import biurko, probne  # noqa: F401

pytestmark = pytest.mark.usefixtures("najpierw_karta")

POLSKIE = re.compile(
    r"[ąćęłńóśźż]|\b(z|(?-i:i)|dla|jest|nie|bez|folderu|plik|maile|zmian[ay]?|wiersz|Temat|Udało|Zrobione|dziennie)\b",
    re.I,
)


@pytest.fixture(params=[False, True], ids=["pl", "en"])
def en(request, monkeypatch):
    monkeypatch.setattr(narzedzia.Praca, "en", property(lambda _p: request.param))
    return request.param


def tylko_program(tekst: str, *tresc: str) -> str:
    for t in sorted(tresc, key=len, reverse=True):
        tekst = tekst.replace(t, "")
    return tekst


def sprawdz(en: bool, tekst: str, *tresc: str) -> None:
    """Karta jest cała w jednym języku; `tresc` to słowa ludzi, które mają być na niej dosłownie."""
    for t in tresc:
        assert t in tekst, t
    assert bool(POLSKIE.search(tylko_program(tekst, *tresc))) is not en, tylko_program(tekst, *tresc)


ZMIANY_PO_ANGIELSKU = "changes on the computer" if sys.platform == "win32" else "changes on the Mac"


def test_zmiany_na_macu(biurko, en):  # noqa: F811
    p = test_wiele_zmian.praca()
    (biurko / "stary.txt").write_text("jeden\ndwa\n")
    (biurko / "nowy.txt").write_text("jeden\ntrzy\n")
    zmiany = [
        {"akcja": "folder", "cel": str(biurko / "Zażółć")},
        *test_wiele_zmian.porzadek(biurko, 4),
        {"akcja": "nadpisz", "plik": str(biurko / "nowy.txt"), "cel": str(biurko / "stary.txt")},
        {"akcja": "usun", "plik": str(biurko / "IMG_09.txt")},
    ]
    wynik, blad = test_wiele_zmian.zmien(p, zmiany=zmiany)
    assert not blad, wynik
    sz = szkice.szkic(p.szkice[0])
    assert (ZMIANY_PO_ANGIELSKU in slowa_kart.tytul(sz)) is en
    sprawdz(en, sz.podglad, "bałagan", "Zażółć", "Dokument 3.txt", "IMG_09.txt", "Faktury", "Umowy", "Dokument")
    (biurko / "IMG_00.txt").unlink()  # jedna rzecz się nie uda
    r = szkice.zatwierdz(sz.id, p.kto)
    assert r.ok and (biurko / "stary.txt").read_text() == "jeden\ntrzy\n" and not (biurko / "IMG_09.txt").exists()
    assert (biurko / "Faktury" / "Dokument 3.txt").exists() and (biurko / "Zażółć").is_dir()
    po = szkice.szkic(sz.id)
    sprawdz(en, slowa_kart.po_decyzji(po).reszta, "Zażółć", "IMG_00.txt")
    assert ("Done: 6 of 7." in po.wynik) is en and ("Udało się 6 z 7." in po.wynik) is not en


def test_odpowiedz_po_kliknieciu_jest_w_jednym_jezyku(biurko, en, monkeypatch):  # noqa: F811
    """Dymek i odpowiedź mailem po zatwierdzeniu: tytuł i wynik razem, nie pół na pół, także gdy narzędzie oddaje
    zwykły polski napis."""
    p = test_wiele_zmian.praca()
    wynik, blad = test_wiele_zmian.zmien(p, zmiany=[{"akcja": "usun", "plik": str(biurko / "IMG_09.txt")}])
    assert not blad, wynik
    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", lambda *_: "Zapisano w programie Pages.")
    r = szkice.zatwierdz(p.szkice[0], p.kto)
    assert r.tekst.endswith("Saved in the app Pages." if en else "Zapisano w programie Pages.")
    sprawdz(en, r.tekst, "IMG_09.txt")


def test_dluga_lista_na_macu_i_plik_obok(biurko, en):  # noqa: F811
    for i in range(120):
        (biurko / f"skan-{i:03}.txt").write_text("x")
    zmiany = [
        {
            "akcja": "przenies",
            "plik": str(biurko / f"skan-{i:03}.txt"),
            "cel": str(biurko / "Skany" / f"Faktura {i}.txt"),
        }
        for i in range(120)
    ]
    p = test_wiele_zmian.praca()
    assert not test_wiele_zmian.zmien(p, zmiany=zmiany)[1]
    (plik,) = p.pliki
    assert plik.name == ("Full list of changes.txt" if en else "Cała lista zmian.txt")
    podglad = szkice.szkic(p.szkice[0]).podglad
    assert plik.name in podglad and "Faktura 119.txt" in plik.read_text()
    for t in (podglad, plik.read_text()):
        sprawdz(en, t.replace("Cała lista zmian.txt", ""), "bałagan", "Skany", "Faktura")


def test_przerwane_zmiany_na_macu(biurko, en, monkeypatch):  # noqa: F811
    p = test_wiele_zmian.praca()
    test_wiele_zmian.zmien(p, zmiany=test_wiele_zmian.porzadek(biurko))
    prawdziwe, ile = dysk._wykonaj, []

    def przerwij(z, slad):
        ile.append(1)
        if len(ile) == 5:
            raise KeyboardInterrupt
        return prawdziwe(z, slad)

    monkeypatch.setattr(dysk, "_wykonaj", przerwij)
    with pytest.raises(KeyboardInterrupt):
        szkice.zatwierdz(p.szkice[0], p.kto)
    (sz,) = szkice.po_restarcie()
    r = slowa_kart.po_decyzji(sz)
    assert r.glowa == ("Stopped." if en else "Przerwane.") and ("“finish”" in r.reszta) is en
    sprawdz(en, r.reszta)


def test_wspolna_karta_innych_narzedzi(probne, en, monkeypatch):  # noqa: F811
    zrobione = probne()
    p = test_wiele_zmian.praca()
    for t in ("raz", "zły", "trzy"):
        test_wiele_zmian.wpis(p, t)
    sz = szkice.szkic(p.szkice[0])
    assert slowa_kart.tytul(sz) == ("3 actions on one card" if en else "3 działania na jednej karcie")
    szkice.zatwierdz(sz.id, p.kto)
    assert zrobione == ["raz", "trzy"]
    r = slowa_kart.po_decyzji(szkice.szkic(sz.id))
    assert r.glowa == ("Partly done." if en else "Zrobione częściowo.")
    assert ("Done: 2 of 3. These failed:" in r.reszta) is en and ("can’t be done" if en else "nie da się") in r.reszta


def test_seria_maili(baza, wyslane, en):  # noqa: F811
    p = maile.praca()
    w = [*maile.TROJE, ["Omega", "", "5 zł"]]
    maile.seria(p, w)
    sz = szkice.szkic(p.szkice[0])
    t = slowa_kart.tytul(sz)
    assert t.startswith("Send 3 emails, each with" if en else "Wysłać 3 maile, każdy z") and "Rozliczenie Alfa" in t
    tresc = [f"Dzień dobry,\ndo zapłaty: {x[2]}." for x in w[:3]] + [f"Rozliczenie {x[0]}" for x in w[:3]]
    sprawdz(en, sz.podglad, *tresc)
    assert szkice.zatwierdz(sz.id, maile.JA).ok
    assert [x[0] for x in wyslane] == ["alfa@test.local", "beta@test.local", "zuk@test.local"]
    assert "do zapłaty: 20,50 zł" in wyslane[1][2]  # sam mail nie zmienia języka


def test_dluga_seria_i_jeden_nieudany(baza, wyslane, en, monkeypatch):  # noqa: F811
    p, udaje = maile.praca(), smtp.wyslij

    def bez_drugiego(k, m):
        if m["To"].startswith("f2@"):
            raise BladPamieci("serwer nie zna adresu")
        return udaje(k, m)

    monkeypatch.setattr(smtp, "wyslij", bez_drugiego)
    w = [[f"Firma {i}", f"f{i}@test.local", f"{i} zł"] for i in range(1, 61)]
    maile.seria(p, w, tresc="Dzień dobry {Kwota}\n" + "x " * 600)
    sz = szkice.szkic(p.szkice[0])
    assert ("First email:" in sz.podglad) is en
    assert ("Pierwszy mail:" in sz.podglad) is not en
    szkice.zatwierdz(sz.id, maile.JA)
    assert len(wyslane) == 59
    assert ("Done: 59 of 60." in szkice.szkic(sz.id).wynik) is en


def test_reszta_serii_na_wspolnej_karcie_bez_wlasnego_podgladu():
    """Część serii poza zgodą na całe zadanie: jedna karta, a za długa ma pełną listę w pliku obok."""
    poz = [
        {"tytul": "Wysłać maila do a@b.pl: Zażółć", "podglad": dwa("Po co: {}", "Zrobione. " * 200)} for _ in range(3)
    ]
    k = zakres_seria._karta(SimpleNamespace(razem=None), poz)
    assert k.tytul == "3 działania na jednej karcie"
    assert k.calosc == "\n\n".join(f"Wysłać maila do a@b.pl: Zażółć\nPo co: {'Zrobione. ' * 200}" for _ in range(3))
    assert (
        k.tekst == k.calosc[: len(k.tekst)]
        and k.calosc.en.count("Send an email to a@b.pl: Zażółć\nWhy: Zrobione. ") == 3
    )
    assert k.tekst.en == k.calosc.en[: len(k.tekst.en)] and "Po co" not in k.calosc.en
