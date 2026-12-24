"""Ekran „Listy”: podgląd, szukanie, Excel, poprawki człowieka i „Cofnij”. Dane fikcyjne."""

from base64 import b64decode
from dataclasses import replace
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from openkamil import config, listy
from openkamil.__main__ import migruj
from openkamil.app import utworz_api
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce

JA = Gdzie(WLASCICIEL)
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")
KANAL = Miejsce("slack", "T1", "C1", "1.1")
KOLUMNY = [
    {"nazwa": "Klient"},
    {"nazwa": "Kwota", "typ": "kwota"},
    {"nazwa": "Data", "typ": "data"},
    {"nazwa": "Status", "typ": "wybor", "opcje": ["nowe", "w toku", "załatwione"]},
    {"nazwa": "Pilne", "typ": "tak_nie"},
]
WIERSZE = [
    {"Klient": "Łąkowa Zofia", "Kwota": "1 230,50 zł", "Data": "3.12.2026", "Status": "nowe", "Pilne": True},
    {"Klient": "Nowak 50%", "Kwota": 100, "Data": "2026-12-05", "Status": "załatwione"},
    {"Klient": "Adamska", "Data": "2026-11-05"},
]


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    atrapa = type(
        "Z",
        (),
        {
            "osoby": lambda _s: [],
            "wlasciciel": lambda _s, *_a: None,
            "nazwa": lambda _s, *a: {"UOLA": "Ola"}.get(a[2]),
        },
    )()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: atrapa)


@pytest.fixture
def okno():
    with TestClient(
        utworz_api(), base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"}
    ) as c:
        yield c


def zaloz(g=OLA, nazwa="Reklamacje", zakres="zespol", *, klucz=(), miejsce=KANAL):
    ks = listy.kolumny(KOLUMNY)
    w, _ = listy.zaloz(g, miejsce, nazwa, ks, zakres=zakres, klucz=klucz, podane=listy.z_obiektow(ks, WIERSZE))
    return w.id


def klienci(o):
    return [w["pola"]["Klient"] for w in o.json()["wiersze"]]


def test_pusty_spis(okno):
    assert okno.get("/ai/listy").json() == {"listy": [], "usuniete": [], "dni_cofania": listy.DNI_COFANIA}


def test_okno_widzi_listy_zespolu_i_wlasciciela_ale_nie_cudze(okno):
    zaloz()
    zaloz(JA, "Moje", "osoba")
    cudza = zaloz(replace(OLA, prywatna=True), "Sekrety Oli", "osoba")
    zamknieta = zaloz(replace(OLA, widzowie=("slack:T1:UOLA",)), "Zarząd", "rozmowa")
    assert {(x["nazwa"], x["zakres"]) for x in okno.get("/ai/listy").json()["listy"]} == {
        ("Reklamacje", "zespol"),
        ("Moje", "osoba"),
    }
    for id_ in (cudza, zamknieta):
        assert okno.get(f"/ai/listy/{id_}").status_code == 404
        assert okno.get(f"/ai/listy/{id_}/excel").status_code == 404
        assert okno.post(f"/ai/listy/{id_}/wiersz", json={"pola": {"Klient": "X"}}).status_code == 404
        assert okno.post(f"/ai/listy/{id_}/wiersz/usun", json={"nr": 1}).status_code == 404
        assert okno.post(f"/ai/listy/{id_}/usun").status_code == 404
        assert okno.post(f"/ai/listy/{id_}/cofnij", json={"zmiana": 1}).status_code == 404


def test_obca_strona_nie_czyta_list(okno):
    zaloz()
    assert okno.get("/ai/listy", headers={"origin": "https://obca.example"}).status_code == 403


def test_wiersze_od_najnowszych_z_osoba_i_porzadkiem(okno):
    id_ = zaloz()
    o = okno.get(f"/ai/listy/{id_}")
    assert klienci(o) == ["Adamska", "Nowak 50%", "Łąkowa Zofia"]
    assert o.json()["razem"] == 3
    assert o.json()["wiersze"][2]["pola"] == {
        "Klient": "Łąkowa Zofia", "Kwota": "1230.5", "Data": "2026-12-03", "Status": "nowe", "Pilne": True,
    }  # fmt: skip
    assert {w["kto"] for w in o.json()["wiersze"]} == {"Ola"}
    assert klienci(okno.get(f"/ai/listy/{id_}?sortuj=Klient")) == ["Adamska", "Łąkowa Zofia", "Nowak 50%"]
    # Puste zawsze na końcu, w obie strony.
    assert klienci(okno.get(f"/ai/listy/{id_}?sortuj=Kwota")) == ["Nowak 50%", "Łąkowa Zofia", "Adamska"]
    assert klienci(okno.get(f"/ai/listy/{id_}?sortuj=Kwota&malejaco=1")) == ["Łąkowa Zofia", "Nowak 50%", "Adamska"]
    czesc = okno.get(f"/ai/listy/{id_}?ile=2")
    assert (len(czesc.json()["wiersze"]), czesc.json()["razem"]) == (2, 3)


@pytest.mark.parametrize(
    ("szukaj", "kto"),
    [
        ("lakowa", ["Łąkowa Zofia"]),
        ("zofia nowe", ["Łąkowa Zofia"]),
        ("50%", ["Nowak 50%"]),
        ("_", []),
        ("1230,50", ["Łąkowa Zofia"]),
        ("3.12.2026", ["Łąkowa Zofia"]),
        ("tak", ["Łąkowa Zofia"]),
        ("x' OR 1=1 --", []),
        ('"', []),
    ],
)
def test_szukanie(okno, szukaj, kto):
    id_ = zaloz()
    o = okno.get(f"/ai/listy/{id_}", params={"szukaj": szukaj})
    assert o.status_code == 200
    assert klienci(o) == kto
    assert o.json()["razem"] == len(kto)


def test_excel_ma_wszystkie_wiersze_z_typami(okno):
    id_ = zaloz(nazwa="Reklamacje: grudzień")
    o = okno.get(f"/ai/listy/{id_}/excel")
    assert "Reklamacje-%20grudzie%C5%84.xlsx" in o.headers["content-disposition"]
    w = [[c.value for c in r] for r in load_workbook(BytesIO(o.content)).active.iter_rows()]
    assert w[0] == ["Klient", "Kwota", "Data", "Status", "Pilne"]
    assert [r[0] for r in w[1:4]] == ["Łąkowa Zofia", "Nowak 50%", "Adamska"]
    assert w[1][1] == 1230.5
    o = okno.get(f"/ai/listy/{id_}/excel", params={"szukaj": "nowak"})
    assert [r[0].value for r in load_workbook(BytesIO(o.content)).active.iter_rows(min_row=2, max_row=2)] == [
        "Nowak 50%"
    ]
    # Panel serwera dostaje ten sam plik tekstem, bo tam odpowiedzi jadą zaszyfrowane.
    p = okno.get(f"/ai/listy/{id_}/plik", params={"szukaj": "nowak"}).json()
    assert p["nazwa"] == "Reklamacje- grudzień.xlsx"
    assert load_workbook(BytesIO(b64decode(p["base64"]))).active["A2"].value == "Nowak 50%"


def test_dopisz_popraw_usun_i_cofnij(okno):
    id_ = zaloz()
    o = okno.post(
        f"/ai/listy/{id_}/wiersz", json={"pola": {"Klient": "Zięba", "Kwota": "1 000,20", "Data": "2.1.2027"}}
    )
    assert o.status_code == 200
    nr = o.json()["nr"]
    w = okno.get(f"/ai/listy/{id_}").json()["wiersze"][0]
    assert (w["nr"], w["pola"]["Kwota"], w["pola"]["Data"], w["kto"]) == (nr, "1000.2", "2027-01-02", None)

    o = okno.post(f"/ai/listy/{id_}/wiersz", json={"nr": nr, "pola": {"Status": "w toku"}, "bylo": {"Status": None}})
    assert okno.get(f"/ai/listy/{id_}").json()["wiersze"][0]["pola"]["Status"] == "w toku"
    assert okno.post(f"/ai/listy/{id_}/cofnij", json={"zmiana": o.json()["zmiana"]}).status_code == 200
    assert okno.get(f"/ai/listy/{id_}").json()["wiersze"][0]["pola"]["Status"] is None

    o = okno.post(f"/ai/listy/{id_}/wiersz/usun", json={"nr": nr})
    assert okno.get(f"/ai/listy/{id_}").json()["razem"] == 3
    assert okno.post(f"/ai/listy/{id_}/wiersz/usun", json={"nr": nr}).status_code == 404  # drugie kliknięcie
    assert okno.post(f"/ai/listy/{id_}/cofnij", json={"zmiana": o.json()["zmiana"]}).status_code == 200
    assert klienci(okno.get(f"/ai/listy/{id_}"))[0] == "Zięba"


def test_cofnij_nie_rusza_pozniejszej_pracy_kamila(okno):
    id_ = zaloz()
    zmiana = okno.post(f"/ai/listy/{id_}/wiersz", json={"nr": 1, "pola": {"Klient": "Inna"}}).json()["zmiana"]
    w = listy.znajdz(OLA, KANAL, "Reklamacje")
    listy.zapisz(OLA, w, listy.z_obiektow(w.kolumny, [{"Klient": "Od Kamila"}]), slowa=())
    o = okno.post(f"/ai/listy/{id_}/cofnij", json={"zmiana": zmiana})
    assert o.status_code == 409
    assert "ktoś zmienił tę listę później" in o.json()["detail"]
    assert klienci(okno.get(f"/ai/listy/{id_}")) == ["Od Kamila", "Adamska", "Nowak 50%", "Inna"]


def test_numer_do_cofniecia_nalezy_do_zapisu_z_okna(okno, monkeypatch):
    """Kamil dopisuje coś zaraz po zapisie z okna, zanim okno dostanie odpowiedź: „Cofnij” nie może ruszyć jego wiersza."""
    id_ = zaloz()
    zapisz = listy.zapisz_z_numerem

    def a_zaraz_potem_kamil(g, w, *a, **k):
        wynik = zapisz(g, w, *a, **k)
        zapisz(OLA, w, listy.z_obiektow(w.kolumny, [{"Klient": "Od Kamila"}]), slowa=())
        return wynik

    monkeypatch.setattr(listy, "zapisz_z_numerem", a_zaraz_potem_kamil)
    odswiezone: list[int] = []
    monkeypatch.setattr("openkamil.tablica.po_zmianie_listy", odswiezone.append)
    o = okno.post(f"/ai/listy/{id_}/wiersz", json={"pola": {"Klient": "Z okna"}}).json()
    assert {w["nr"]: w["pola"]["Klient"] for w in okno.get(f"/ai/listy/{id_}").json()["wiersze"]}[o["nr"]] == "Z okna"
    assert okno.post(f"/ai/listy/{id_}/cofnij", json={"zmiana": o["zmiana"]}).status_code == 409
    assert klienci(okno.get(f"/ai/listy/{id_}"))[:2] == ["Od Kamila", "Z okna"]
    assert odswiezone == [id_]


def test_zmiana_w_tym_samym_czasie_nie_ginie(okno):
    id_ = zaloz()
    w = listy.znajdz(OLA, KANAL, "Reklamacje")
    listy.zapisz(OLA, w, listy.z_obiektow(w.kolumny, [{listy.NR: 1, "Status": "załatwione"}]), slowa=())
    o = okno.post(f"/ai/listy/{id_}/wiersz", json={"nr": 1, "pola": {"Status": "w toku"}, "bylo": {"Status": "nowe"}})
    assert (o.status_code, "Status" in o.json()["detail"]) == (409, True)
    # Inne pole tego samego wiersza można poprawić: nikt go nie ruszał.
    dobre = {
        "nr": 1,
        "pola": {"Klient": "Z", "Status": "załatwione"},
        "bylo": {"Klient": "Łąkowa Zofia", "Status": "nowe"},
    }
    assert okno.post(f"/ai/listy/{id_}/wiersz", json=dobre).status_code == 200


@pytest.mark.parametrize(
    ("pola", "slowo"),
    [
        ({"Kwota": "sto"}, "samą kwotę"),
        ({"Data": "jutro"}, "wpisz datę"),
        ({"Data": "31.02.2026"}, "wpisz datę"),
        ({"Status": "inne"}, "wybierz jedną"),
        ({"Klient": "x" * 4001}, "za długi"),
        ({"Klient": "  "}, "choć jedno pole"),
        ({"Nieznana": "x"}, "nie ma już"),
    ],
)
def test_zle_wartosci_mowia_co_wpisac(okno, pola, slowo):
    id_ = zaloz()
    o = okno.post(f"/ai/listy/{id_}/wiersz", json={"pola": pola})
    assert o.status_code in (409, 422)
    assert slowo in o.json()["detail"]
    assert "lista_" not in o.json()["detail"]
    assert okno.get(f"/ai/listy/{id_}").json()["razem"] == 3
    en = okno.post(f"/ai/listy/{id_}/wiersz", json={"pola": pola}, headers={"accept-language": "en"}).json()["detail"]
    assert en.isascii() or "“" in en
    assert en != o.json()["detail"]


def test_kolumna_po_ktorej_kamil_poznaje_wiersz(okno):
    id_ = zaloz(klucz=["Klient"])
    o = okno.post(f"/ai/listy/{id_}/wiersz", json={"pola": {"Klient": "ADAMSKA", "Kwota": "5"}})
    assert (o.status_code, "już wiersz" in o.json()["detail"]) == (409, True)
    assert okno.post(f"/ai/listy/{id_}/wiersz", json={"pola": {"Kwota": "5"}}).status_code == 422
    assert okno.post(f"/ai/listy/{id_}/wiersz", json={"nr": 1, "pola": {"Klient": "Adamska"}}).status_code == 409
    assert okno.post(f"/ai/listy/{id_}/wiersz", json={"nr": 3, "pola": {"Klient": "adamska"}}).status_code == 200


def test_zapis_bez_zmian_nie_ma_czego_cofac(okno):
    id_ = zaloz()
    o = okno.post(f"/ai/listy/{id_}/wiersz", json={"nr": 3, "pola": {"Klient": "Adamska"}})
    assert o.json() == {"nr": 3, "zmiana": None}


def test_usuniecie_i_powrot_listy_od_razu_widac_na_kanale(okno, monkeypatch):
    ruszone = []
    monkeypatch.setattr("openkamil.tablica.po_zmianie_listy", ruszone.append)
    id_ = zaloz()
    okno.post(f"/ai/listy/{id_}/usun")
    assert ruszone == [id_]
    okno.post(f"/ai/listy/{id_}/przywroc")
    assert ruszone == [id_, id_]


def test_usun_liste_i_przywroc(okno):
    id_ = zaloz()
    assert okno.post(f"/ai/listy/{id_}/usun").status_code == 200
    assert okno.post(f"/ai/listy/{id_}/usun").status_code == 404
    s = okno.get("/ai/listy").json()
    assert (s["listy"], [x["nazwa"] for x in s["usuniete"]]) == ([], ["Reklamacje"])
    nowa = zaloz()
    o = okno.post(f"/ai/listy/{id_}/przywroc")
    assert (o.status_code, "już nowa lista" in o.json()["detail"]) == (409, True)
    okno.post(f"/ai/listy/{nowa}/usun")
    assert okno.post(f"/ai/listy/{id_}/przywroc").json()["wierszy"] == 3
    # Kamil po przywróceniu nie „cofa” usunięcia drugi raz: ostatniej zmiany już nie ma.
    with pytest.raises(listy.BladPamieci, match="nie ma już zmian"):
        listy.cofnij(OLA, listy.znajdz(OLA, KANAL, "Reklamacje"))
