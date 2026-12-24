"""Kilka skrzynek naraz: nazwa firmy z przeglądarki i żadnego wyboru po cichu. Bez serwera poczty i bez sieci."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, szkice
from openkamil.pamiec import BladPamieci
from openkamil.poczta import konta, ktora, narzedzia_poczty, smtp
from openkamil.poczta.imap import Mail
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from openkamil.przegladarka.przegladarki import GLOWNA
from openkamil.rutyny import warunki
from tests.test_poczta import WATEK, WLASCICIEL, konto
from tests.test_przegladarka import wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture

A, B = "jan@firma-a.pl", "jan@firma-b.pl"


@pytest.fixture
def firmy(baza, monkeypatch, tmp_path):  # noqa: ARG001
    """Trzy przeglądarki i dwie skrzynki. {nazwa: id przeglądarki}"""
    monkeypatch.setattr(wybor, "_plik", lambda: tmp_path / wybor.PLIK)
    lista = npz.Lista(tmp_path)
    monkeypatch.setattr(npz, "_lista", lambda: lista)
    monkeypatch.setattr(npz, "w_aplikacji", lambda: False)
    ids = {n: lista.dodaj(n)["id"] for n in ("Firma A", "Firma B")}
    wybor.zapisz_konto(ids["Firma A"], "outlook.office.com", A)
    wybor.zapisz_konto(ids["Firma B"], "panel.example", "biuro@firma-b.pl")  # inne konto w tej samej domenie
    for adres in (A, B):
        konta.dodaj(konto(adres), "x")
    return ids


@pytest.fixture
def serwer(monkeypatch):
    """Wysłane i przejrzane skrzynki zamiast połączeń. Zepsute: serwer nie odpowiada."""
    ruch = {"wyslane": [], "szukane": [], "zepsute": set()}

    class Atrapa:
        def __init__(self, k):
            self.k = k

        def szukaj(self, *_a, **_k):
            ruch["szukane"].append(self.k.adres)
            return []

    @contextmanager
    def skrzynka(k, **_):
        if k.adres in ruch["zepsute"]:
            raise BladPamieci("serwer nie odpowiada")
        yield Atrapa(k)

    monkeypatch.setattr(narzedzia_poczty, "Skrzynka", skrzynka)
    monkeypatch.setattr("openkamil.poczta.imap.Skrzynka", skrzynka)

    def wyslij(k, m):
        ruch["wyslane"].append((k.adres, str(m["To"])))
        return [str(m["To"])]

    monkeypatch.setattr(smtp, "wyslij", wyslij)
    return ruch


def praca(**k) -> narzedzia.Praca:
    return narzedzia.Praca(WLASCICIEL, kto="slack:T1:U0WL", miejsce=WATEK, **k)


def z_katalogu(p, nazwa, **a):
    """Rzadsze narzędzia model woła przez katalog."""
    return wywolaj(p, "narzedzia_wywolaj", nazwa=nazwa, argumenty=a)


def mail(p, **a):
    return wywolaj(p, "poczta_wyslij", do="klient@example.com", temat="Oferta", tresc="Dzień dobry", **a)


# --- nazwa firmy ------------------------------------------------------------------------------------------------------
def test_skrzynka_nosi_nazwe_przegladarki_z_tym_samym_kontem_albo_domena(firmy):
    assert ktora.podpis(A) == f"{A} (Firma A)" and ktora.podpis(B) == f"{B} (Firma B)"
    tekst, _ = z_katalogu(praca(), "poczta_skrzynki")
    assert ": Firma A" in tekst and ": Firma B" in tekst
    wybor.zapisz_konto(firmy["Firma A"], "inna", "x@firma-b.pl")  # teraz domena pasuje do dwóch: nie zgadujemy
    assert ktora.podpis(B) == B


def test_wspolna_domena_nic_nie_mowi_o_firmie(firmy):
    wybor.zapisz_konto(firmy["Firma A"], "gmail", "ktos@gmail.com")
    konta.dodaj(konto("jan@gmail.com"), "x")
    assert ktora.firma("jan@gmail.com") == ""
    wybor.zapisz_konto(firmy["Firma B"], "gmail", "Jan@Gmail.com")  # to samo konto już tak
    assert ktora.firma("jan@gmail.com") == "Firma B"


def test_nazwy_prywatnej_i_glownej_nie_ma_na_karcie(firmy):
    npz.zmien_przegladarke(firmy["Firma A"], prywatna=True)
    assert ktora.firma(A) == ""
    npz.zmien_przegladarke(firmy["Firma A"], prywatna=False)
    wybor.zapomnij(firmy["Firma A"])
    wybor.zapisz_konto(GLOWNA, "poczta", A)
    assert ktora.firma(A) == "" and ktora.przegladarka(A)["id"] == GLOWNA


def test_jedna_skrzynka_bez_zmian(firmy, serwer):
    konta.usun(konta.konto(B).id)
    p = praca()
    tekst, blad = mail(p)
    sz = szkice.szkic(p.szkice[-1])
    assert not blad and sz.dokad == f"skrzynka {A}" and "skrzynka" not in sz.argumenty
    assert "Firma" not in z_katalogu(p, "poczta_skrzynki")[0]


# --- wybór ------------------------------------------------------------------------------------------------------------
def test_bez_wskazania_nic_nie_wychodzi_i_widac_droge_dalej(firmy, serwer):
    p = praca()
    tekst, blad = mail(p)
    assert blad and not p.szkice and f"{A} (Firma A), {B} (Firma B)" in tekst and "powtórz z polem skrzynka" in tekst
    for n, a in (("poczta_czytaj", {}), ("poczta_zalacznik", {"nr": 1}), ("poczta_porzadkuj", {"akcja": "archiwizuj"})):
        tekst, blad = (wywolaj if n == "poczta_czytaj" else z_katalogu)(p, n, uid="7", **a)
        assert blad and "jest kilka" in tekst, n
    tekst, _ = mail(praca(rutyna=5))
    assert f"weź {A}" in tekst and "zapytaj" not in tekst


@pytest.mark.parametrize("nazwa", ["Firma B", "„firma b”", "firma-b.pl", "@firma-b.pl", B.upper()])
def test_nazwa_firmy_zamiast_adresu_i_karta_z_ta_sama_skrzynka(firmy, serwer, nazwa):
    p = praca()
    _, blad = mail(p, skrzynka=nazwa)
    sz = szkice.szkic(p.szkice[-1])
    assert not blad and sz.dokad == f"skrzynka {B} (Firma B)" and sz.argumenty["skrzynka"] == B
    npz.zmien_przegladarke(firmy["Firma B"], "Klient")  # nazwa zmieniona, zanim człowiek kliknął
    szkice.zatwierdz(sz.id, "slack:T1:U0WL")
    assert serwer["wyslane"] == [(B, "klient@example.com")]


def test_przegladarka_rozmowy_wskazuje_skrzynke(firmy, serwer):
    p = praca()
    wybor.zapamietaj(p, firmy["Firma B"])
    mail(p)
    assert szkice.szkic(p.szkice[-1]).argumenty["skrzynka"] == B
    mail(p)  # to samo drugi raz: nadal jedna karta
    assert len(set(p.szkice)) == 1


def test_dwie_skrzynki_jednej_firmy_i_nieznana_nazwa(firmy):
    konta.dodaj(konto("biuro@firma-b.pl"), "x")
    with pytest.raises(BladPamieci, match="to kilka skrzynek: .*biuro@firma-b.pl"):
        konta.konto("firma-b.pl")
    with pytest.raises(BladPamieci, match="Nie ma takiej skrzynki"):
        konta.konto("Firma C")


def test_bez_listy_przegladarek_zostaje_sam_adres(firmy, monkeypatch):
    def padla():
        raise RuntimeError("aplikacja zamknięta")

    monkeypatch.setattr(npz, "przegladarki", padla)
    assert ktora.podpis(A) == A and konta.konto(B).adres == B


# --- szukanie i pilnowanie --------------------------------------------------------------------------------------------
def test_szukanie_bez_wskazania_przeglada_wszystkie(firmy, serwer):
    tekst, blad = wywolaj(praca(), "poczta_szukaj", od="klient")
    assert not blad and serwer["szukane"] == [A, B] and "(Firma A)" in tekst and "(Firma B)" in tekst
    serwer["zepsute"].add(A)
    tekst, blad = wywolaj(praca(), "poczta_szukaj", od="klient")
    assert not blad and f"Skrzynki {A} nie przeszukałem: serwer nie odpowiada" in tekst and "(Firma B)" in tekst
    serwer["zepsute"].add(B)
    assert wywolaj(praca(), "poczta_szukaj", od="klient")[1]
    serwer["zepsute"].clear()
    serwer["szukane"].clear()
    wywolaj(praca(), "poczta_szukaj", od="klient", skrzynka="Firma B")
    assert serwer["szukane"] == [B]


def test_przy_kazdym_mailu_widac_z_ktorej_jest_skrzynki(firmy, serwer, monkeypatch):  # noqa: ARG001
    def maile(s, *_a, **_k):
        reszta = {"do": [], "kopia": [], "data": None, "message_id": "", "in_reply_to": "", "references": ""}
        return [Mail(uid=str(n), folder="INBOX", od="klient@example.com", temat=f"Nr {n}", **reszta) for n in (1, 2)]

    @contextmanager
    def skrzynka(k, **_):
        yield SimpleNamespace(k=k, szukaj=maile.__get__(k), watek=maile.__get__(k))

    monkeypatch.setattr(narzedzia_poczty, "Skrzynka", skrzynka)
    tekst, _ = wywolaj(praca(), "poczta_szukaj", od="klient")
    for podpis in (f"{A} (Firma A)", f"{B} (Firma B)"):
        assert tekst.count(f"Skrzynka: {podpis}") == 2
    tekst, _ = wywolaj(praca(), "poczta_czytaj", uid="1", skrzynka="Firma B")
    assert tekst.count(f"Skrzynka: {B} (Firma B)") == 2 and A not in tekst
    konta.usun(next(k.id for k in konta.lista() if k.adres == B))
    assert "Skrzynka:" not in wywolaj(praca(), "poczta_szukaj", od="klient")[0]


def test_nowy_mail_na_drugiej_skrzynce_tez_rusza_zadanie(firmy, serwer):
    w = {"rodzaj": "poczta", "od": "klient"}
    assert warunki.odcisk({**w, **warunki.kilka_skrzynek()}) == "pusto|pusto" and serwer["szukane"] == [A, B]
    serwer["szukane"].clear()
    assert warunki.odcisk(w) == "pusto" and serwer["szukane"] == [A]  # dawny warunek: bez zmian
    nowy = warunki.kilka_skrzynek()
    konta.usun(konta.konto(A).id)
    assert warunki.odcisk({**w, **nowy}) == "pusto" and warunki.kilka_skrzynek() == {}


def test_okno_dostaje_nazwe_firmy(firmy):
    from openkamil.ai.api import poczta_lista

    assert [(s.adres, s.firma) for s in poczta_lista()] == [(A, "Firma A"), (B, "Firma B")]
