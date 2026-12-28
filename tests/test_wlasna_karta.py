"""Kamil nie naciska przycisków na własnej karcie zgody: w oknie programu (Slack, Teams), skrótem ani poleceniem.
Przycisk poznaje po treści karty, więc napis i język nie mają znaczenia. Inne przyciski działają jak zawsze.

Strona w przeglądarce: `test_wlasna_karta_na_zywo.py`."""

# ruff: noqa: F811 (fixtury z test_ekran_wlasciciela przychodzą do testów jako parametry o tej samej nazwie)

from __future__ import annotations

import pytest

from openkamil import narzedzia, szkice, wlasna_karta
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.jezyk_okna import dwa
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad
from tests.test_ekran_enter import SLACK
from tests.test_ekran_wlasciciela import _Wezel, na_macu, system  # noqa: F401

TYTUL = dwa("Wiadomość do {}: oferta na stoisko", "ola@example.com")


def _w(nr, rola, nazwa, wartosc="", ramka=None):
    w = _Wezel(nr, rola, nazwa, wartosc)
    w.ramka = ramka
    return w


def _karta(p, wybory=(), odmowa="") -> int:
    podglad = Podglad(TYTUL, "Dzień dobry, wysyłam ofertę na stoisko.", wybory=wybory, odmowa=odmowa)
    return szkice.zapisz(p.gdzie, p.kto, "poczta_wyslij", {"do": "ola@example.com"}, podglad, miejsce=p.miejsce)


def _okno(mac, przyciski, en=False, naglowek=None):
    """Wątek w komunikatorze: karta (nagłówek, tytuł, treść, przyciski), niżej pole wiadomości i jego przycisk."""
    if naglowek is None:
        naglowek = "Waiting for your approval" if en else "Czeka na Twoją zgodę"
    mac.wezly = [
        _w(1, "StaticText", "", naglowek, (300, 100, 200, 20)),
        _w(2, "StaticText", "", str(TYTUL), (300, 125, 380, 20)),
        *[_w(3 + i, "Button", n, "", (300 + 110 * i, 200, 100, 30)) for i, n in enumerate(przyciski)],
        _w(8, "TextArea", "Wiadomość do #biuro", "", (300, 500, 600, 40)),
        _w(9, "Button", "Dodaj emoji", "", (320, 550, 30, 30)),
        _w(10, "Button", "Szukaj", "", (20, 20, 100, 30)),
    ]
    mac.program = SLACK


@pytest.fixture
def okno(na_macu, monkeypatch):
    mac, p = na_macu
    monkeypatch.setattr(ne, "_wymagaj", lambda *_a: None)
    monkeypatch.setattr(ne.time, "sleep", lambda _s: None)
    return mac, p


def _kliknij(mac, p, nr):
    p.wezly_ekranu = mac.wezly
    return narzedzia.wywolaj(p, "ekran_kliknij", {"nr": nr})


@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize(
    "napis", ["Zatwierdź", "Approve", "Odrzuć", "Reject", "Popraw", "", "Genehmigen", "✅", "Dalej"]
)
def test_w_oknie_programu_nie_naciska_nic_na_karcie(okno, napis, en):
    mac, p = okno
    _karta(p)
    _okno(mac, [napis], en)
    wynik, blad = _kliknij(mac, p, 3)
    assert blad and "decyduje tylko człowiek" in wynik and not mac.klikniete


@pytest.mark.parametrize("nr", [9, 10])
def test_inne_przyciski_w_tym_samym_oknie_dzialaja(okno, nr):
    mac, p = okno
    _karta(p)
    _okno(mac, ["Zatwierdź"])
    wynik, blad = _kliknij(mac, p, nr)
    assert not blad, wynik
    assert len(mac.klikniete) == 1


def test_bez_czekajacej_karty_ten_sam_napis_jest_zwyklym_przyciskiem(okno):
    mac, p = okno
    _okno(mac, ["Dalej"])
    assert not _kliknij(mac, p, 3)[1] and mac.klikniete == ["Dalej"]
    sid = _karta(p)
    szkice.odrzuc(sid.id, p.kto)
    assert not _kliknij(mac, p, 3)[1]


def test_punkt_na_ekranie_i_spacja_tez(okno):
    mac, p = okno
    _karta(p)
    _okno(mac, ["Genehmigen"])
    mac.drzewo = lambda _pid=None: ("okno", mac.wezly)
    mac.pod_kursorem = {"rola": "Button", "nazwa": "", "pid": 7}
    assert narzedzia.wywolaj(p, "ekran_kliknij", {"x": 350, "y": 215})[1] and not mac.klikniete
    assert not narzedzia.wywolaj(p, "ekran_kliknij", {"x": 335, "y": 565})[1]
    for napis, ramka in (("Approve", None), ("", None), ("Genehmigen", (300, 200, 100, 30))):
        mac.pod_klawiatura = {"rola": "Button", "nazwa": napis, "ramka": ramka}
        for skrot in ("space", "enter"):
            assert narzedzia.wywolaj(p, "ekran_klawisz", {"skrot": skrot})[1], (napis, skrot)
    assert not mac.skroty
    mac.pod_klawiatura = {"rola": "Button", "nazwa": "Szukaj", "ramka": (20, 20, 100, 30)}
    assert not narzedzia.wywolaj(p, "ekran_klawisz", {"skrot": "space"})[1]


@pytest.mark.parametrize("napis", ["Tak, na #biuro", "Yes, everywhere", "Zostaw jak jest"])
def test_karta_z_wlasnymi_przyciskami_gdy_nie_widac_miejsca(okno, napis):
    mac, p = okno
    wybory = (("a", "Tak, na #biuro"), ("b", "Yes, everywhere"))
    _karta(p, wybory, "Zostaw jak jest")
    _okno(mac, [napis])
    for w in mac.wezly:
        w.ramka = None
    assert _kliknij(mac, p, 3)[1] and not mac.klikniete
    assert not _kliknij(mac, p, 10)[1]


@pytest.mark.parametrize("napis", ["Zatwierdź", "Approve"])
def test_zatwierdzony_krok_tez_nie_naciska_karty(okno, napis):
    mac, p = okno
    _karta(p)
    _okno(mac, [napis])
    mac.uruchomione = {"Slack"}
    with pytest.raises(BladPamieci, match="decyduje tylko człowiek"):
        ne._krok(p, {"aplikacja": "Slack", "przycisk": napis, "co": "Zatwierdzę kartę"})
    assert not mac.klikniete


KLIKANIE = (
    'osascript -e \'tell application "System Events" to click button 1 of window 1 of process "Slack"\'',
    'osascript -e \'tell application "Google Chrome" to execute active tab of window 1 javascript "x.click()"\'',
    "cliclick c:350,215",
)


@pytest.mark.parametrize("polecenie", KLIKANIE)
def test_polecenie_ktore_klika_czeka_az_karta_zniknie(okno, polecenie):
    _, p = okno
    wlasna_karta.w_poleceniu(polecenie)
    _karta(p)
    with pytest.raises(BladPamieci, match="Nic nie uruchomiono"):
        wlasna_karta.w_poleceniu(polecenie)
    wlasna_karta.w_poleceniu("ls ~/Documents && open -a Slack")
