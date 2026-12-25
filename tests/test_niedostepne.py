"""Wyłączone narzędzie nie znika bez śladu: Kamil widzi, czemu go nie ma i jak człowiek je włączy, a o brakującą
możliwość prosi kartą (popros_o_mozliwosc) zamiast pisać „nie mogę”."""

import pytest

from openkamil import czego_brakuje, narzedzia, uwaga
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.poczta import narzedzia_poczty
from openkamil.przegladarka import narzedzia_przegladarki as npz

WLASCICIEL = Gdzie("wlasciciel", "slack:T1", autor="U0WL")
KTO = "slack:T1:U0WL"


def _wylaczone_w(modul: str):
    def wlaczone() -> bool:
        return False

    wlaczone.__module__ = modul
    return wlaczone


@pytest.fixture(autouse=True)
def czysto(monkeypatch):
    monkeypatch.setattr(uwaga, "_prosby", {})
    notatki = narzedzia.Narzedzie(
        "notatki_czytaj",
        "Czytaj notatki z sejfu Obsidian.",
        {},
        lambda _p, _a: "treść",
        w_katalogu=True,
        wlaczone=_wylaczone_w("openkamil.wiedza.obsidian"),
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, notatki])


def _praca(**kw) -> narzedzia.Praca:
    return narzedzia.Praca(WLASCICIEL, kto=KTO, **kw)


def test_szukaj_pokazuje_wylaczone_z_droga_wlaczenia():
    tekst = narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": "notatki obsidian"})
    assert "Teraz niedostępne" in tekst and "notatki_czytaj" in tekst
    assert "Wiedza › Źródła wiedzy" in tekst and "popros_o_mozliwosc" in tekst
    assert "sam tego nie wyślesz" not in tekst


def test_szukaj_bez_trafien_daje_drogi_dalej_a_nie_kopiuj_wklej():
    tekst = narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": "zzqx wwvk"})
    assert tekst == narzedzia.BRAK_W_KATALOGU
    assert "popros_o_mozliwosc" in tekst and "przegladarka_zatwierdz_klik" in tekst
    assert tekst.index("popros_o_mozliwosc") < tekst.index("do skopiowania")  # kopiuj-wklej dopiero na końcu


def test_opisz_i_wywolaj_mowia_czemu_nie_zamiast_nieznane():
    p = _praca()
    assert "Wiedza › Źródła wiedzy" in narzedzia._opisz(p, {"nazwa": "notatki_czytaj"})
    assert "teraz niedostępne" in narzedzia._wywolaj(p, {"nazwa": "notatki_czytaj", "argumenty": {}})
    tekst, blad = narzedzia.wywolaj(p, "notatki_czytaj", {})
    assert blad and "teraz niedostępne" in tekst
    tekst, blad = narzedzia.wywolaj(p, "nie_ma_takiego", {})
    assert blad and "nieznane narzędzie" in tekst


def test_powod_dla_poczty_mowi_co_kliknac_bez_uwag_dla_modelu(monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    n = narzedzia.Narzedzie("x", "x", {}, lambda _p, _a: "", wlaczone=_wylaczone_w(narzedzia_poczty.__name__))
    powod = n.niedostepne(_praca())
    assert "Ustawienia › Aplikacje i poczta" in powod
    assert "poproś" not in powod and "Twoją odpowiedzią" not in powod  # ten tekst widzi człowiek na karcie


@pytest.mark.parametrize("a", [{"usluga": "poczta"}, {"usluga": "gmail", "jak": "Połącz"}])
def test_z_przegladarka_nikt_nie_prosi_o_podlaczenie_poczty(monkeypatch, a):
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: True)
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    p = _praca()
    tekst = narzedzia._popros_o_mozliwosc(p, a)
    assert "Karty nie ma" in tekst and "https://mail.google.com" in tekst and p.prosby == []
    tekst, _ = narzedzia.wywolaj(p, "poczta_szukaj", {"od": "Jan"})
    assert "https://mail.google.com" in tekst and "podłącz skrzynkę" not in tekst
    monkeypatch.setattr(npz, "wlaczone", lambda: False)  # bez przeglądarki zostaje karta
    narzedzia._popros_o_mozliwosc(p, a)
    assert len(uwaga.czekajace(p.prosby)) == 1


def test_kazde_wylaczane_narzedzie_ma_droge_wlaczenia():
    for n in narzedzia._wszystkie():
        if n.wlaczone is not None and n.wlaczone.__module__.startswith("openkamil."):
            assert n.wlaczone.__module__ in czego_brakuje.BRAKI, n.nazwa


def test_powody_przegladu_i_odczytu():
    zapis = next(n for n in narzedzia.NARZEDZIA if n.zapisuje and n.wlaczone is None)
    assert "nie w przeglądzie" in zapis.niedostepne(_praca(przeglad=True))
    assert "tylko czyta" in zapis.niedostepne(_praca(zapis=False))
    assert zapis.niedostepne(_praca()) is None and zapis.dostepne(_praca())


def test_popros_o_mozliwosc_tworzy_jedna_karte_bez_przegladarki(monkeypatch):
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: True)
    p = _praca()
    tekst = narzedzia._popros_o_mozliwosc(p, {"narzedzie": "notatki_czytaj", "po_co": "streszczenie notatek"})
    assert "karta „Wymaga uwagi”" in tekst and "Nie pisz, że tego nie zrobisz" in tekst
    narzedzia._popros_o_mozliwosc(p, {"narzedzie": "notatki_czytaj"})
    [pr] = uwaga.czekajace(p.prosby)
    assert not pr.z_przegladarki and pr.tytul == "Kamil potrzebuje Twojej pomocy"
    assert "Wiedza › Źródła wiedzy" in pr.opis
    pr.zadanie = "streść notatki"
    wznow = uwaga.polecenie_wznowienia(pr)
    assert "narzedzia_szukaj" in wznow and "streść notatki" in wznow


def test_popros_o_mozliwosc_od_innej_osoby_mowi_kogo_poprosic(monkeypatch):
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: False)
    p = _praca()
    narzedzia._popros_o_mozliwosc(p, {"narzedzie": "notatki_czytaj"})
    [pr] = uwaga.czekajace(p.prosby)
    assert "tylko właściciel Kamila" in pr.opis and "Otwórz w aplikacji" not in pr.opis


def test_popros_o_mozliwosc_gdy_narzedzie_juz_dziala_nie_prosi():
    p = _praca()
    tekst = narzedzia._popros_o_mozliwosc(p, {"narzedzie": "narzedzia_szukaj"})
    assert "działa już" in tekst and p.prosby == []


def test_popros_o_mozliwosc_bez_drogi_mowi_co_podac():
    with pytest.raises(BladPamieci, match="Podaj co"):
        narzedzia._popros_o_mozliwosc(_praca(), {"co": "dostęp"})
    tekst = narzedzia._popros_o_mozliwosc(_praca(przeglad=True), {"co": "x", "jak": "y"})
    assert "przeglądzie" in tekst


def test_mozliwosc_rozstrzyga_bez_mostu_przegladarki():
    zakonczone = []
    uwaga.ustaw_most(lambda _i: "nie_ma", lambda i, s: zakonczone.append((i, s)))
    try:
        pr = uwaga.mozliwosc("dostęp do skrzynki", "Połącz pocztę.", KTO, "")
        assert uwaga.sprawdz_teraz() == 0  # nie pyta mostu o prośbę bez okna
        r = uwaga.rozstrzygnij(pr.id, uwaga.ZROBIONE, KTO)
        assert r.ok and zakonczone == []
    finally:
        uwaga.ustaw_most(None, None)  # type: ignore[arg-type]


def test_blad_programu_daje_zdanie_dla_czlowieka_bez_rad_o_aktualizacji():
    tekst = narzedzia.blad_programu(RuntimeError("x"))
    assert "nie u Ciebie" in tekst and "nie radź aktualizacji ani ponownego uruchomienia" in tekst


def test_karty_mozliwosci_bez_przejmij_przegladarke(monkeypatch):
    from openkamil.kanaly import slack, teams

    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:1")
    pr = uwaga.mozliwosc("foldery na Macu", "Udostępnij folder domowy.", KTO, "")
    bloki = str(slack.bloki_prosby(pr))
    assert "Przejmij" not in bloki and "Gotowe" in bloki and "Udostępnij folder domowy." in bloki
    karta = str(teams.karta_prosby(pr))
    assert "Przejmij" not in karta and "Gotowe" in karta
    z_okna = uwaga.zapisz("j1", "logowanie", "", "bank.example", KTO, "")
    assert "Przejmij" in str(slack.bloki_prosby(z_okna))
