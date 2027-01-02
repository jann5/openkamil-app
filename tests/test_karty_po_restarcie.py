"""Karty z pytaniami i prośbami o możliwość działają także po ponownym uruchomieniu aplikacji."""

import json

import pytest

from openkamil import czego_brakuje, karty_po_restarcie, polaczenia, pytania, uwaga
from openkamil import kolejka as kol
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa import Odpowiedz, Rozmowa, Zlecenie
from openkamil.rozmowa.model import Miejsce
from tests.test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401
from tests.test_oddawanie import Zrywany, brak_sieci, szybko  # noqa: F401

M = Miejsce("slack", "T1", "D1", "1.1")
ANIA = "slack:T1:U1"
DWA = [
    {"pytanie": "Za jaki okres?", "opcje": ["Listopad", "Cały rok"]},
    {"pytanie": "W jakim pliku?", "opcje": ["Excel", "PDF"]},
]


class ZKartami(Zrywany):
    def __init__(self, *bledy):
        super().__init__(*bledy)
        self.karty, self.zmiany = [], []

    def karta_pytan(self, miejsce, a):  # noqa: ARG002
        self.karty.append(a.id)
        return "2.2"

    def karta_prosby(self, miejsce, p):  # noqa: ARG002
        self.karty.append(p.id)
        return "2.3"

    def odswiez_pytania(self, a):
        self.zmiany.append((a.wiadomosc, list(a.odpowiedzi)))

    def odswiez_prosbe(self, p):
        self.zmiany.append((p.wiadomosc, p.stan))


@pytest.fixture(autouse=True)
def czysta_pamiec():
    yield
    pytania._ankiety.clear()  # noqa: SLF001
    uwaga._prosby.clear()  # noqa: SLF001


def pytajacy(tmp_path, zlecenia, prosba=False):
    def wykonawca(z):
        zlecenia.append(z)
        if len(zlecenia) > 1:
            return "Zestawienie gotowe."
        if prosba:
            return Odpowiedz("Potrzebuję poczty.", prosby=(uwaga.mozliwosc("poczta", "Podłącz ją.", ANIA, ANIA).id,))
        a = pytania.zapisz(pytania.sprawdz(DWA), ANIA, ANIA)
        pytania.zapamietaj_sesje(a.id, pytania.Wznowienie("claude", "s1", tmp_path / "sesja", "lokalny"))
        return Odpowiedz("Mam dwa pytania.", pytania=(a.id,))

    return wykonawca


def zlec(k, kanal, wykonawca):
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    zl = Zlecenie(miejsce=M, zlecajacy="U1", tekst="zrób zestawienie", historia=[], prywatna=True)
    return k.dodaj(r, zl, "1.1")


def dane(id_):
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        return w.stan, json.loads(w.dane)


def restart(k, kanal=None, wykonawca=None):
    k.zatrzymaj()
    pytania._ankiety.clear()  # noqa: SLF001
    uwaga._prosby.clear()  # noqa: SLF001
    nowa = kol.KolejkaZlecen(naraz=2)
    kol._ustaw(nowa)  # noqa: SLF001
    nowa.start()
    if kanal is not None:
        nowa.zarejestruj(Rozmowa(kanal, wykonawca))
    return nowa


def test_pytania_po_restarcie_pamietaja_odpowiedz_i_sesje(kolejka, tmp_path):  # noqa: F811
    k0 = kolejka()
    kanal, zlecenia = ZKartami(), []
    wykonawca = pytajacy(tmp_path, zlecenia)
    id_ = zlec(k0, kanal, wykonawca)
    czekaj_az(lambda: dane(id_)[0] == kol.GOTOWE)
    (nr,) = kanal.karty
    assert pytania.odpowiedz(nr, 0, "Listopad", ANIA).ok

    k = restart(k0, kanal, wykonawca)
    try:
        assert pytania.odpowiedz(nr, 0, "Cały rok", ANIA).tekst == "To pytanie ma już odpowiedź."
        assert not pytania.odpowiedz(nr, 1, "PDF", "slack:T1:U2").ok  # dalej tylko osoba, która zleciła
        assert pytania.odpowiedz(nr, 1, "Excel", ANIA).ok
        assert kanal.zmiany[-1] == ("2.2", ["Listopad", "Excel"])
        czekaj_az(lambda: len(zlecenia) == 2)
        z = zlecenia[1]
        assert "→ Listopad" in z.tekst and "→ Excel" in z.tekst and z.prywatna
        assert pytania.zadanie_z(z.tekst) == "zrób zestawienie" and z.wlasne == "zrób zestawienie"
        assert z.wznowienie.sesja == "s1" and z.wznowienie.katalog == tmp_path / "sesja"
        assert z.ciag == zlecenia[0].ciag
        assert karty_po_restarcie.POLE not in dane(id_)[1]  # odpowiedź z karty liczy się raz, także po kolejnym starcie
    finally:
        k.zatrzymaj()


def test_wiadomosc_zamiast_klikniecia_po_restarcie(kolejka, tmp_path):  # noqa: F811
    k0 = kolejka()
    kanal, zlecenia = ZKartami(), []
    wykonawca = pytajacy(tmp_path, zlecenia)
    id_ = zlec(k0, kanal, wykonawca)
    czekaj_az(lambda: dane(id_)[0] == kol.GOTOWE)
    k = restart(k0, kanal, wykonawca)
    try:
        assert pytania.odpowiedz_wiadomoscia(M, ANIA, "listopad, w Excelu") is not None
        czekaj_az(lambda: len(zlecenia) == 2)
        assert "„listopad, w Excelu”" in zlecenia[1].tekst
    finally:
        k.zatrzymaj()


@pytest.mark.parametrize("stan", [uwaga.ZROBIONE, uwaga.ANULOWANE])
def test_prosba_o_mozliwosc_po_restarcie(kolejka, tmp_path, stan):  # noqa: F811
    k0 = kolejka()
    kanal, zlecenia = ZKartami(), []
    wykonawca = pytajacy(tmp_path, zlecenia, prosba=True)
    id_ = zlec(k0, kanal, wykonawca)
    czekaj_az(lambda: dane(id_)[0] == kol.GOTOWE)
    k = restart(k0, kanal, wykonawca)
    try:
        assert uwaga.rozstrzygnij(kanal.karty[0], stan, ANIA).ok
        assert kanal.zmiany == [("2.3", stan)]
        if stan == uwaga.ZROBIONE:
            czekaj_az(lambda: len(zlecenia) == 2)
            assert "poczta" in zlecenia[1].tekst and "zrób zestawienie" in zlecenia[1].tekst
        assert karty_po_restarcie.POLE not in dane(id_)[1]
        assert len(zlecenia) == (2 if stan == uwaga.ZROBIONE else 1)
    finally:
        k.zatrzymaj()


def test_po_restarcie_gotowe_bez_podlaczenia_dalej_czeka(kolejka, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(polaczenia, "nadal_brakuje", lambda czego: czego_brakuje.uslugi(czego) if czego else None)
    k0 = kolejka()
    kanal, zlecenia = ZKartami(), []

    def wykonawca(z):
        zlecenia.append(z)
        p = uwaga.mozliwosc("Obsidian", "Wskaż sejf.", ANIA, ANIA, czego="obsidian")
        return Odpowiedz("Potrzebuję notatek.", prosby=(p.id,))

    id_ = zlec(k0, kanal, wykonawca)
    czekaj_az(lambda: dane(id_)[0] == kol.GOTOWE)
    k = restart(k0, kanal, wykonawca)
    try:
        r = uwaga.rozstrzygnij(kanal.karty[0], uwaga.ZROBIONE, ANIA)
        assert not r.ok and "obsidian" in r.tekst and kanal.zmiany == [] and len(zlecenia) == 1
        assert uwaga.rozstrzygnij(kanal.karty[0], uwaga.ANULOWANE, ANIA).ok
    finally:
        k.zatrzymaj()


def test_pytania_przy_odpowiedzi_ktora_czekala_na_siec(kolejka, tmp_path):  # noqa: F811
    """Nie było łącza, aplikacja się wyłączyła, a po powrocie wychodzi odpowiedź razem z działającą kartą."""
    k0 = kolejka()
    kanal, zlecenia = ZKartami(*[brak_sieci() for _ in range(500)]), []
    wykonawca = pytajacy(tmp_path, zlecenia)
    id_ = zlec(k0, kanal, wykonawca)
    czekaj_az(lambda: dane(id_)[0] == kol.ODDAJE and karty_po_restarcie.POLE in dane(id_)[1])
    assert kanal.karty == []
    dziala = ZKartami()
    k = restart(k0, dziala, wykonawca)
    try:
        czekaj_az(lambda: dane(id_)[0] == kol.GOTOWE)
        (nr,) = dziala.karty
        assert pytania.odpowiedz(nr, 0, "Listopad", ANIA).ok and pytania.odpowiedz(nr, 1, "PDF", ANIA).ok
        czekaj_az(lambda: len(zlecenia) == 2)
    finally:
        k.zatrzymaj()


def test_stara_karta_znika_z_zapisu_razem_z_katalogiem_sesji(kolejka, tmp_path, monkeypatch):  # noqa: F811
    k0 = kolejka()
    kanal, zlecenia = ZKartami(), []
    (tmp_path / "sesja").mkdir()
    id_ = zlec(k0, kanal, pytajacy(tmp_path, zlecenia))
    czekaj_az(lambda: dane(id_)[0] == kol.GOTOWE)
    monkeypatch.setattr(pytania, "WAZNOSC_S", -1)
    k = restart(k0)
    try:
        assert pytania.odpowiedz(kanal.karty[0], 0, "Listopad", ANIA).tekst == pytania.NIE_MA
        assert karty_po_restarcie.POLE not in dane(id_)[1] and not (tmp_path / "sesja").exists()
    finally:
        k.zatrzymaj()


def test_po_weekendzie_pytanie_dalej_czeka_a_poza_watkiem_karty_nic_nie_zamyka_samo():
    a = pytania.zapisz(pytania.sprawdz(DWA), ANIA, ANIA)
    pytania.przypisz(a.id, miejsce=M, zadanie="z", wznow=lambda _: None, odswiez=None)
    a.utworzono -= 3 * 24 * 3600
    obok = Miejsce("slack", "T1", "D1", "9.9")
    assert pytania.odpowiedz_wiadomoscia(obok, ANIA, "zrób coś innego") is None
    assert a in pytania.czekaja_w_rozmowie(obok, ANIA) and a not in pytania.czekaja_w_rozmowie(M, ANIA)
    assert pytania.odpowiedz_wiadomoscia(M, ANIA, "listopad") is a


def test_zalogowany_z_telefonu_po_restarcie_dalej_wraca_jako_zalogowany(monkeypatch, tmp_path):
    zapis = {}
    monkeypatch.setattr(karty_po_restarcie, "_odczytaj_okno", lambda: dict(zapis))
    monkeypatch.setattr(karty_po_restarcie, "_podmien_okno", lambda d: (zapis.clear(), zapis.update(d)))
    monkeypatch.setattr(karty_po_restarcie, "porzadki_okna", lambda *_: None)
    for i, zalogowany in enumerate((True, False)):
        p = uwaga.zapisz(f"jLogowanie{i}", "logowanie", "Zaloguj się", "sklep.example", ANIA, ANIA)
        p.zadanie, p.usluga, p.stan, p.zalogowany = "zrób zestawienie", "sklep", uwaga.ZROBIONE, zalogowany
        karty_po_restarcie._zapisz_okno(p)  # noqa: SLF001
        uwaga._prosby.pop(p.id)  # noqa: SLF001
    zapis["jLogowanie1"].pop("zalogowany")  # zapis ze starszej wersji
    assert karty_po_restarcie._przywroc_okno() == 2  # noqa: SLF001
    assert [uwaga.prosba(f"jLogowanie{i}").zalogowany for i in (0, 1)] == [True, False]
