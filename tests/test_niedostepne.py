"""Wyłączone narzędzie nie znika bez śladu: Kamil widzi, czemu go nie ma i jak człowiek je włączy, a o brakującą
możliwość prosi kartą (popros_o_mozliwosc) zamiast pisać „nie mogę”."""

import pytest

from openkamil import czego_brakuje, narzedzia, polaczenia, uwaga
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


def test_kazde_wylaczane_narzedzie_ma_wpis_o_braku():
    """Bez wpisu Kamil dostaje samo „wyłączone”, a człowiek kartę, która do niczego nie prowadzi."""
    moduly = {n.wlaczone.__module__: n.nazwa for n in narzedzia._wszystkie() if n.wlaczone is not None}
    bez_wpisu = {m: n for m, n in moduly.items() if m.startswith("openkamil.") and m not in czego_brakuje.BRAKI}
    assert not bez_wpisu


KAZE_WLACZYC = ("włącz", "ustawie", "podłącz", "połącz", "kliknij", "gotowe", "otwórz w aplikacji")
SCHOWANE = {"openkamil.drugi_komputer"}  # funkcje, których w wydaniu nie widać: ich przełącznik jest tylko w config.py
NIE_NA_WINDOWSIE = {"openkamil.projekty", "openkamil.komputer_windows"}  # tam jeszcze nie działają, więc też schowane


def _schowane() -> list[narzedzia.Narzedzie]:
    return [n for n in narzedzia._wszystkie() if n.wlaczone is not None and n.wlaczone.__module__ in SCHOWANE]


def test_schowana_funkcja_nie_kaze_sie_wlaczyc():
    assert {m for m, b in czego_brakuje.BRAKI.items() if b.niewydane} == SCHOWANE | NIE_NA_WINDOWSIE
    for modul in SCHOWANE | NIE_NA_WINDOWSIE:
        brak = czego_brakuje.modulu(modul)
        assert not brak.do_podlaczenia
        for wlasciciel in (True, False):
            tekst = str(brak.dla_czlowieka(wlasciciel)).lower()
            assert not any(x in tekst for x in KAZE_WLACZYC), tekst
        assert "Jak włączyć" not in brak.dla_modelu and str(brak.krok) in brak.dla_modelu


@pytest.mark.parametrize("prywatna", [True, False])
@pytest.mark.parametrize("wlasciciel", [True, False])
def test_schowana_funkcja_nie_daje_karty(monkeypatch, wlasciciel, prywatna):
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: wlasciciel)
    p = narzedzia.Praca(Gdzie("wlasciciel", "slack:T1", autor="U0WL", prywatna=prywatna), kto=KTO)
    assert _schowane()
    for n in _schowane():
        assert not n.wlaczone()
        powod = n.brak().dla_modelu
        assert powod in narzedzia._popros_o_mozliwosc(
            p, {"narzedzie": n.nazwa, "co": "drugi komputer", "jak": "Włącz."}
        )
        assert p.prosby == []
        assert narzedzia.wywolaj(p, n.nazwa, {}) == (powod, True)
    tekst = narzedzia._szukaj_w_katalogu(p, {"zapytanie": "drugi komputer"})
    assert tekst.count(powod) == 1 and "drugi_komputer" not in tekst


@pytest.mark.parametrize("gdzie", [Gdzie("wlasciciel", "slack:T1", prywatna=True), Gdzie()])  # wiadomość i aplikacja
@pytest.mark.parametrize("wlasciciel", [True, False])
@pytest.mark.parametrize(
    "kw, praca",
    [
        ({"dla": lambda _p: False}, {}),
        ({"kanal": "slack"}, {}),
        ({"zapisuje": True}, {"zapis": False}),
        ({"wlaczone": _wylaczone_w("openkamil.bez_wpisu")}, {}),
        *(({"wlaczone": _wylaczone_w(m)}, {}) for m in sorted(czego_brakuje.BRAKI)),
    ],
)
def test_karta_sam_na_sam_nie_odsyla_do_prywatnej_rozmowy(monkeypatch, kw, praca, wlasciciel, gdzie):
    n = _dodaj(monkeypatch, **kw)
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: wlasciciel)
    zdanie = n.czemu_nie(narzedzia.Praca(gdzie, kto=KTO, **praca))
    assert "prywatnej" not in str(zdanie) and "private" not in zdanie.en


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


# --- karta mówi do człowieka, a „Gotowe” bez podłączenia jej nie zamyka ---------------------------------------------


def _dodaj(monkeypatch, **kw) -> narzedzia.Narzedzie:
    n = narzedzia.Narzedzie("proba_narzedzia", "Próba.", {}, lambda _p, _a: "treść", w_katalogu=True, **kw)
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, n])
    return n


def _karta(monkeypatch, wlasciciel=True, p=None, nazwa="proba_narzedzia", **a) -> uwaga.Prosba:
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: wlasciciel)
    p = p or _praca()
    narzedzia._popros_o_mozliwosc(p, {"narzedzie": nazwa, **a})
    [pr] = uwaga.czekajace(p.prosby)
    return pr


DLA_KAMILA = ("Jak dalej", "nie w tym zleceniu", "zleca ktoś inny", "przeglądzie", "narzedzi")


@pytest.mark.parametrize("wlasciciel", [True, False])
@pytest.mark.parametrize("modul", sorted(czego_brakuje.BRAKI))
def test_najpierw_czy_wlaczone_potem_dla_kogo(monkeypatch, modul, wlasciciel):
    """Każdy wyłączony program: karta mówi, co podłączyć, choć narzędzie i tak nie jest dla tej osoby."""
    n = _dodaj(monkeypatch, wlaczone=_wylaczone_w(modul), dla=lambda _p: False)
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    brak = czego_brakuje.modulu(modul).tu()
    assert n.niedostepne(_praca()) == brak.dla_modelu
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda _kto: wlasciciel)
    na_karcie = str(n.czemu_nie(_praca()))
    assert na_karcie == str(brak.dla_czlowieka(wlasciciel)) and str(brak.fakt) in na_karcie
    assert not any(x in na_karcie for x in DLA_KAMILA)


@pytest.mark.parametrize(
    "kw, praca, slowa",
    [
        ({"dla": lambda _p: False}, {}, "Poproś właściciela"),
        ({"dla": lambda _p: False, "poza_dla": "tylko w zleceniu z telefonu, wywołaj x_y"}, {}, "Poproś właściciela"),
        ({"kanal": "slack"}, {}, "tylko w rozmowie w: Slack"),
        ({"zapisuje": True}, {"zapis": False}, "tylko czyta"),
    ],
)
def test_kazdy_inny_powod_tez_jest_zdaniem_dla_czlowieka(monkeypatch, kw, praca, slowa):
    _dodaj(monkeypatch, **kw)
    pr = _karta(monkeypatch, wlasciciel=False, p=_praca(**praca), co="dane", jak="Wywołaj inne narzędzie.")
    assert slowa in pr.opis and "Wywołaj" not in pr.opis and "x_y" not in pr.opis
    assert not any(x in pr.opis for x in DLA_KAMILA)
    # Tu nie ma czego podłączać, więc „Gotowe” puszcza pracę dalej.
    assert uwaga.rozstrzygnij(pr.id, uwaga.ZROBIONE, KTO).ok


@pytest.mark.parametrize("modul", ["openkamil.wiedza.obsidian", "openkamil.zrodla"])  # z przyciskiem i bez niego
@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize("wlasciciel", [True, False])
def test_gotowe_bez_podlaczenia_zostawia_karte_i_mowi_czego_nie_widac(monkeypatch, wlasciciel, en, modul):
    jest = []

    def wlaczone() -> bool:
        return bool(jest)

    wlaczone.__module__ = modul
    monkeypatch.setattr(polaczenia, "stan", lambda _usluga: list(jest))
    _dodaj(monkeypatch, wlaczone=wlaczone)
    pr = _karta(monkeypatch, wlasciciel, _praca(slowa=("Summarize my notes, please",) if en else ("streść notatki",)))
    for _ in range(2):
        r = uwaga.rozstrzygnij(pr.id, uwaga.ZROBIONE, KTO)
        assert not r.ok and pr.stan == uwaga.CZEKA
        assert ("I still can’t see it" if en else "Nadal tego nie widzę") in r.tekst
        assert ("„Gotowe”" in r.tekst) is not en
        assert ("tylko właściciel" in r.tekst) is (not wlasciciel and not en)
    jest.append("sejf")
    r = uwaga.rozstrzygnij(pr.id, uwaga.ZROBIONE, KTO)
    assert r.ok and pr.stan == uwaga.ZROBIONE


def test_anuluj_zamyka_karte_takze_bez_podlaczenia(monkeypatch):
    pr = _karta(monkeypatch, nazwa="notatki_czytaj")
    assert uwaga.rozstrzygnij(pr.id, uwaga.ANULOWANE, KTO).ok and pr.stan == uwaga.ANULOWANE


def test_cudze_gotowe_nie_zdradza_czego_brakuje(monkeypatch):
    pr = _karta(monkeypatch, nazwa="notatki_czytaj")
    r = uwaga.rozstrzygnij(pr.id, uwaga.ZROBIONE, "slack:T1:UOBCY")
    assert not r.ok and "tylko osoba" in r.tekst and pr.stan == uwaga.CZEKA


def test_blad_sprawdzenia_nie_zatrzymuje_pracy(monkeypatch):
    _dodaj(monkeypatch, wlaczone=_wylaczone_w("openkamil.dysk"))
    pr = _karta(monkeypatch)

    def pada(_nazwa):
        raise OSError("dysk")

    monkeypatch.setattr(narzedzia, "nadal_brakuje", pada)
    pr.czego = "proba_narzedzia"
    assert uwaga.rozstrzygnij(pr.id, uwaga.ZROBIONE, KTO).ok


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
