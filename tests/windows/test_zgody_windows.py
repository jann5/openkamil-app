"""Zgoda na folder na prawdziwym Windowsie, bez udawania innego systemu: gdzie wolno, Kamil zmienia pliki sam, a gdzie
osoba prosiła o pytanie, pokazuje kartę i do kliknięcia nic nie rusza.

Każda próba idzie zwykłą drogą narzędzia aż do dysku. Błąd wypisuje zapisane decyzje i wynik wszystkich kroków."""

import json
import platform
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import decyzje, narzedzia  # noqa: E402
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, USUWANIE, WSZEDZIE, WSZYSTKO, ZAKAZ, ZMIANA, Wpis  # noqa: E402
from openkamil.pamiec import Gdzie  # noqa: E402
from openkamil.rozmowa.model import Miejsce  # noqa: E402
from tests.system import dom_czlowieka  # noqa: E402
from tests.test_dysk import call, mac  # noqa: E402, F401 (fixture: udostępniony folder i zlecenie)

WOLNO, PYTA = "Oferty Żółć", "Faktury ą b"
KLASA = "plik:"

WSZYSTKIE = {"nowy", "głębiej", "usuń", "obok", "podobna nazwa"}
W_FOLDERZE = {"nowy", "głębiej", "usuń"}

# co osoba postanowiła, co Kamil robi sam (nazwy z `kroki`), a o resztę pyta. Bez żadnej decyzji zwykłe zmiany plików w
# zleconym zadaniu idą same, więc zgodę na jeden folder widać dopiero obok prośby „o pliki pytaj”.
HISTORIE = {
    "nic": ([], WSZYSTKIE),
    "o pliki pytaj": ([(PYTAJ, ZMIANA, KLASA)], set()),
    "o pliki pytaj, ale jeden folder sam": ([(PYTAJ, ZMIANA, KLASA), (NIE_PYTAJ, ZMIANA, WOLNO)], W_FOLDERZE),
    "o jeden folder pytaj": ([(PYTAJ, ZMIANA, PYTA)], WSZYSTKIE - {"obok"}),
    "pliki sam, ale o jeden folder pytaj": (
        [(NIE_PYTAJ, ZMIANA, KLASA), (PYTAJ, ZMIANA, PYTA)],
        WSZYSTKIE - {"obok"},
    ),
    "wszystko pytaj, ale pliki sam": ([(PYTAJ, WSZYSTKO, WSZEDZIE), (NIE_PYTAJ, ZMIANA, KLASA)], WSZYSTKIE),
    "wszystko sam, ale o pliki pytaj": ([(NIE_PYTAJ, WSZYSTKO, WSZEDZIE), (PYTAJ, ZMIANA, KLASA)], set()),
    "wszystko sam, ale plików nie ruszaj": ([(NIE_PYTAJ, WSZYSTKO, WSZEDZIE), (ZAKAZ, ZMIANA, KLASA)], set()),
    "pytaj przed usuwaniem, a resztę plików sam": (
        [(PYTAJ, USUWANIE, WSZEDZIE), (NIE_PYTAJ, ZMIANA, KLASA)],
        WSZYSTKIE - {"usuń"},
    ),
}
ZAPISY = {
    "jak w Windowsie": str,
    "ukośniki w drugą stronę": lambda f: str(f).replace("\\", "/"),
    "wielkie litery": lambda f: str(f).upper(),
    "ukośnik na końcu": lambda f: str(f) + "\\",
}


@pytest.fixture
def biuro(mac, tmp_path, monkeypatch):  # noqa: F811
    root = mac[0]
    dom = dom_czlowieka(monkeypatch, tmp_path / "dom")
    (dom / ".Trash").mkdir(parents=True)  # Kosz na czas próby
    for f in (WOLNO, PYTA, WOLNO + " stare"):
        (root / f / "2026").mkdir(parents=True)
    (root / WOLNO / "stary.txt").write_text("x", encoding="utf-8")
    return root


def kroki(root: Path) -> dict[str, tuple[dict, Path, bool]]:
    """Nazwa -> zmiana, plik albo folder, po którym ją widać, i czy ma on po niej być."""

    def folder(*f: str) -> tuple[dict, Path, bool]:
        cel = root.joinpath(*f)
        return {"akcja": "folder", "cel": str(cel)}, cel, True

    stary = root / WOLNO / "stary.txt"
    return {
        "nowy": folder(WOLNO, "nowy"),
        "głębiej": folder(WOLNO, "2026", "maj"),
        "usuń": ({"akcja": "usun", "plik": str(stary)}, stary, False),
        "obok": folder(PYTA, "nowy"),
        "podobna nazwa": folder(WOLNO + " stare", "nowy"),
    }


def zlecenie(watek: str) -> narzedzia.Praca:
    return narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T", autor="U"),
        kto="slack:T:U",
        miejsce=Miejsce("slack", "T", "C", watek),
        slowa=("zajmij się tym",),
    )


def przebieg(root: Path) -> tuple[set[str], set[str], str]:
    sam, karta, opis = set(), set(), {}
    for i, (nazwa, (zmiana, slad, ma_byc)) in enumerate(kroki(root).items()):
        p = zlecenie(f"19{i:02}.1")
        wynik = call(p, "zmien", zmiany=[zmiana])
        zrobione = slad.exists() == ma_byc
        opis[nazwa] = {"wynik": str(wynik)[:600], "karty": len(p.szkice), "zrobione": zrobione}
        if zrobione and not p.szkice:
            sam.add(nazwa)
        elif p.szkice and not zrobione:
            karta.add(nazwa)
    wpisy = [(w.decyzja, w.skutek, w.miejsce) for w in decyzje.czynne()]
    return sam, karta, json.dumps([platform.version(), str(root), wpisy, opis], ensure_ascii=False, indent=1)


def ustal(root: Path, decyzja: str, skutek: str, miejsce: str, zapis=str) -> None:
    if miejsce not in (WSZEDZIE, KLASA):
        miejsce = KLASA + zapis(root / miejsce)
    decyzje.zapisz(Wpis(zlecenie("1.1").zlecajacy, skutek, miejsce, decyzja))


@pytest.mark.parametrize("historia", list(HISTORIE))
def test_folder_ze_zgoda_idzie_sam_a_folder_z_pytaj_pyta(biuro, historia):
    decyzje_osoby, chce_sam = HISTORIE[historia]
    for d in decyzje_osoby:
        ustal(biuro, *d)
    sam, karta, opis = przebieg(biuro)
    assert (sam, karta) == (chce_sam, WSZYSTKIE - chce_sam), opis


@pytest.mark.parametrize("zapis", list(ZAPISY))
def test_folder_zapisany_inaczej_to_ten_sam_folder(biuro, zapis):
    ustal(biuro, PYTAJ, ZMIANA, KLASA)
    ustal(biuro, NIE_PYTAJ, ZMIANA, WOLNO, ZAPISY[zapis])
    sam, karta, opis = przebieg(biuro)
    assert (sam, karta) == (W_FOLDERZE, WSZYSTKIE - W_FOLDERZE), opis


@pytest.mark.parametrize("zapis", list(ZAPISY))
def test_zgoda_ze_slow_osoby_dziala_tylko_w_tym_folderze(biuro, zapis):
    ustal(biuro, PYTAJ, ZMIANA, KLASA)
    slowa = f"W folderze {WOLNO} zmieniaj pliki sam, bez pytania"
    p = zlecenie("1.1")
    p.slowa = (slowa,)
    gdzie = [{"nazwa": WOLNO, "id": ZAPISY[zapis](biuro / WOLNO)}]
    pola = {"cytat": slowa, "dzialania": ["dysk_zmien"], "na_stale": True, "gdzie": gdzie}
    wynik, blad = narzedzia.wywolaj(p, "zadanie_zgoda", pola)
    assert not blad, wynik
    sam, karta, opis = przebieg(biuro)
    assert (sam, karta) == (W_FOLDERZE, WSZYSTKIE - W_FOLDERZE), f"{wynik}\n{opis}"
