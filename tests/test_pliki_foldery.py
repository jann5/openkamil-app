"""Foldery na ekranie „Pliki”: układa człowiek w oknie albo Kamil, a każdy ruch da się cofnąć."""

import pytest

from openkamil import narzedzia, pliki_foldery, pliki_usuniete
from openkamil.config import ustawienia
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_pliki_zachowane import lista, okno, plik, porzadki  # noqa: F401

UMOWA, OFERTA, SKAN = "pliki/z1/umowa.docx", "pliki/z2/oferta.pdf", "zlecenia-aplikacji/z3/wejscie/skan.pdf"


@pytest.fixture
def pliki(okno):  # noqa: F811
    for k in (UMOWA, OFERTA, SKAN):
        plik(k)


def przenies(okno, zmiany: dict[str, str]) -> dict:  # noqa: F811
    r = okno.post("/ai/pliki/foldery", json={"zmiany": zmiany})
    assert r.status_code == 200, r.text
    return r.json()


def foldery(okno) -> dict[str, str]:  # noqa: F811
    return {k: o["folder"] for k, o in lista(okno).items() if o["folder"]}


def test_przeniesienie_zmiana_nazwy_i_cofniecie(okno, pliki):  # noqa: F811
    assert foldery(okno) == {}
    assert przenies(okno, {UMOWA: " Umowy  2026 ", SKAN: "umowy 2026"}) == {
        "wczesniej": {UMOWA: "", SKAN: ""},
        "bledy": [],
    }
    assert foldery(okno) == {UMOWA: "Umowy 2026", SKAN: "Umowy 2026"}
    w = przenies(okno, {UMOWA: "Klienci", SKAN: "Klienci", "pliki/z9/nie-ma.pdf": "Klienci"})
    assert set(foldery(okno).values()) == {"Klienci"} and len(w["bledy"]) == 1
    przenies(okno, w["wczesniej"])
    assert "Klienci" not in foldery(okno).values()
    przenies(okno, {UMOWA: "", SKAN: ""})
    assert foldery(okno) == {}


def test_ta_sama_nazwa_inna_wielkoscia_liter_to_jeden_folder(okno, pliki):  # noqa: F811
    przenies(okno, {UMOWA: "Umowy", SKAN: "UMOWY"})
    przenies(okno, {OFERTA: "umowy"})
    assert len(set(foldery(okno).values())) == 1
    przenies(okno, {UMOWA: "umowy", SKAN: "umowy", OFERTA: "umowy"})
    assert set(foldery(okno).values()) == {"umowy"}


def test_za_dluga_nazwa_niczego_nie_zmienia(okno, pliki):  # noqa: F811
    r = okno.post("/ai/pliki/foldery", json={"zmiany": {UMOWA: "x" * 61}})
    assert r.status_code == 400 and foldery(okno) == {}


def test_plik_w_folderze_nie_znika_sam_a_po_wyjeciu_znowu_tak(okno):  # noqa: F811
    plik(UMOWA, 25)
    przenies(okno, {UMOWA: "Umowy"})
    assert lista(okno)[UMOWA]["zniknie"] is None
    porzadki(10)
    assert foldery(okno) == {UMOWA: "Umowy"}
    przenies(okno, {UMOWA: ""})
    porzadki(10)
    assert lista(okno) == {}


def test_uszkodzony_zapis_nie_kasuje_plikow(okno):  # noqa: F811
    plik(UMOWA, 25)
    p = ustawienia().katalog_danych / pliki_foldery.PLIK
    p.write_text("{urwane")
    assert lista(okno)[UMOWA]["zniknie"] is None
    porzadki(10)
    assert UMOWA in lista(okno)
    assert okno.post("/ai/pliki/foldery", json={"zmiany": {UMOWA: "Umowy"}}).status_code == 500
    assert p.read_text() == "{urwane"


def test_przywrocony_plik_wraca_do_folderu(okno, pliki):  # noqa: F811
    przenies(okno, {UMOWA: "Umowy"})
    id_ = pliki_usuniete.usun(UMOWA)["id"]
    przenies(okno, {OFERTA: "Oferty"})
    pliki_usuniete.przywroc(id_)
    assert foldery(okno) == {UMOWA: "Umowy", OFERTA: "Oferty"}


# --- Kamil -----------------------------------------------------------------------------------------------------------
def kamil(p=None, **a) -> tuple[str, bool]:
    p = p or narzedzia.Praca(Gdzie(prywatna=True))
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "pliki_foldery", "argumenty": a})


def test_kamil_uklada_po_spisie_i_cofa(okno, pliki):  # noqa: F811
    spis = kamil()[0]
    assert all(k in spis for k in (UMOWA, OFERTA, SKAN)) and "jeszcze żadnego" in spis
    w, blad = kamil(przenies=[{"plik": UMOWA, "folder": "Umowy"}, {"plik": "oferta.pdf", "folder": "Oferty"}])
    assert not blad and "„Umowy”: 1" in w and "„Oferty”: 1" in w
    assert foldery(okno) == {UMOWA: "Umowy", OFERTA: "Oferty"}
    assert UMOWA in kamil(szukaj="umowy")[0] and OFERTA not in kamil(szukaj="umowy")[0]
    assert "Cofnięte: 2" in kamil(cofnij=True)[0]
    assert foldery(okno) == {}
    w, blad = kamil(cofnij=True)
    assert blad and "czego cofnąć" in w


def test_kamil_nie_cofa_tego_co_potem_ulozyl_czlowiek(okno, pliki):  # noqa: F811
    kamil(przenies=[{"plik": UMOWA, "folder": "Umowy"}])
    przenies(okno, {UMOWA: "Moje"})
    assert kamil(cofnij=True)[1] and foldery(okno) == {UMOWA: "Moje"}


def test_kilka_plikow_o_tej_nazwie_i_zadnego(okno, pliki):  # noqa: F811
    plik("pliki/z5/umowa.docx")
    for co, slowo in (("umowa.docx", "jest kilka"), ("cennik.xlsx", "nie ma")):
        w, blad = kamil(przenies=[{"plik": co, "folder": "Umowy"}])
        assert blad and slowo in w and foldery(okno) == {}


def test_tylko_wlasciciel_w_prywatnej_rozmowie(okno, pliki):  # noqa: F811
    kanal = narzedzia.Praca(Gdzie(zespol="slack:T1"), miejsce=Miejsce("slack", "T1", "C1", "1"), kto="slack:T1:U1")
    ola = narzedzia.Praca(
        Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True),
        miejsce=Miejsce("slack", "T1", "D1", "1"),
        kto="slack:T1:UOLA",
    )
    for p in (kanal, ola):
        w, _ = kamil(p)
        assert "niedostępne" in w and UMOWA not in w
