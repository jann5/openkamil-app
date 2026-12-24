"""Zespół ze 100 procedurami: żadna nie znika po cichu. Zlecenie dostaje spis najtrafniejszych, liczbę pozostałych
i narzędzie, które przeszukuje wszystkie."""

import pytest

from openkamil import config, narzedzia, pamiec, umiejetnosci, wykonawca
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

JA = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")
DM = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA", prywatna=True)
ILE = 100
# Trzy różne prace, wszystkie za pierwszą czterdziestką alfabetu: po opisie, po odmianie słów i tylko po treści.
WLASCIWE = {
    "Zwrot towaru": ("gdy klient odsyła uszkodzony towar", "Sprawdź zdjęcia. KOD-ZWROT"),
    "Wdrożenie nowej osoby": ("pierwszy dzień w biurze", "Załóż konta i pokaż kuchnię. KOD-OSOBA"),
    "Sprawy floty": ("samochody", "Przegląd rejestracyjny umawiamy w stacji przy Długiej. KOD-FLOTA"),
}


@pytest.fixture(autouse=True)
def zespol():
    config.ustawienia.cache_clear()
    migruj()
    for i in range(ILE - len(WLASCIWE)):
        pamiec.zapisz_procedure(
            JA, f"Dokument {i:03}", f"Krok {i}.", opis=f"formularz wewnętrzny numer {i}", zakres="zespol"
        )
    for nazwa, (opis, tresc) in WLASCIWE.items():
        pamiec.zapisz_procedure(JA, nazwa, tresc, opis=opis, zakres="zespol")


def kontekst(tekst: str, watek: str = "") -> str:
    return wykonawca._kontekst(
        JA, skad=None, zlecajacy=None, internet=False, teraz=None, mcp=True, tekst=tekst, watek=watek
    )


def lista(g: Gdzie = JA, **a) -> str:
    tekst, blad = narzedzia.wywolaj(
        narzedzia.Praca(g), "narzedzia_wywolaj", {"nazwa": "procedury_lista", "argumenty": a}
    )
    assert not blad, tekst
    return tekst


PRACE = [
    ("Klient Nowak odesłał nam uszkodzone krzesło, co robimy?", "Zwrot towaru", "KOD-ZWROT"),
    ("W poniedziałek przychodzi nowa osoba, przygotuj wszystko", "Wdrożenie nowej osoby", "KOD-OSOBA"),
    ("umów przegląd rejestracyjny auta", "Sprawy floty", "KOD-FLOTA"),
]


@pytest.mark.parametrize(("zlecenie", "nazwa", "kod"), PRACE)
def test_wlasciwa_procedura_spoza_czterdziestki_jest_w_spisie_i_w_szukaniu(zlecenie, nazwa, kod):
    widoczne = [p.nazwa for p in umiejetnosci.wszystkie(JA)]
    assert widoczne.index(nazwa) >= 40 and f"- {nazwa}: " in kontekst(zlecenie)
    assert nazwa in "\n".join(lista(szukaj=zlecenie).splitlines()[:3])
    tekst, blad = narzedzia.wywolaj(narzedzia.Praca(JA), "procedura_czytaj", {"nazwa": nazwa})
    assert not blad and kod in tekst


def test_spis_mowi_ile_zostalo_i_czym_szukac():
    k = kontekst("cześć")
    razem = len(umiejetnosci.wszystkie(JA))
    spis = k.split("Procedury zespołu", 1)[1].splitlines()[1:-1]
    assert len(spis) == umiejetnosci.NAJTRAFNIEJSZE + 1
    assert f"jeszcze {razem - umiejetnosci.NAJTRAFNIEJSZE}" in spis[-1] and "procedury_lista" in spis[-1]


def test_krotka_odpowiedz_w_watku_szuka_po_rozmowie():
    assert "- Zwrot towaru: " in kontekst("tak, zrób to", watek="Ola: klient odesłał uszkodzony towar")


def test_lista_daje_wszystkie_na_kolejnych_stronach():
    razem = {p.nazwa for p in umiejetnosci.wszystkie(JA)}
    zebrane, od = set(), 1
    while od <= len(razem):
        strona = lista(od=od)
        zebrane |= {w[2:].split(" (v")[0] for w in strona.splitlines() if w.startswith("- ")}
        od += narzedzia.NA_STRONIE
        assert (f"od={od}" in strona) == (od <= len(razem))
    assert zebrane == razem
    assert "nic już nie ma" in lista(od=500)
    assert "innych" in lista(szukaj="xyzzyq")


def test_pomylona_nazwa_podpowiada_najblizsze_i_szukanie():
    tekst, blad = narzedzia.wywolaj(narzedzia.Praca(JA), "procedura_czytaj", {"nazwa": "zwroty towarów"})
    assert blad and "Zwrot towaru" in tekst and "procedury_lista" in tekst and tekst.count("Dokument") < 9


def test_osobista_nie_wychodzi_przy_szukaniu_w_kanale():
    pamiec.zapisz_procedure(DM, "Zwolnienie Bartka", "SEKRET", opis="rozstanie z pracownikiem", zakres="osoba")
    assert "Zwolnienie Bartka" in lista(DM, szukaj="rozstanie z pracownikiem")
    w_kanale = lista(szukaj="rozstanie z pracownikiem") + kontekst("rozstanie z pracownikiem")
    assert "Zwolnienie" not in w_kanale and "rozmowie prywatnej" in w_kanale


def test_maly_zespol_widzi_caly_spis_bez_zmian():
    male = umiejetnosci.wszystkie(JA)[:40]
    assert umiejetnosci.do_kontekstu(male, "zwrot") == [(p.nazwa, p.opis) for p in male]
