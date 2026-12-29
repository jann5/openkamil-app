"""Kilka list i plików naraz: łączenie, liczenie, zmiana według reguły, wspólne cofnięcie, prywatność. Dane fikcyjne."""

import pytest
from openpyxl import load_workbook

from openkamil import dane, listy, narzedzia
from openkamil.pamiec import BladPamieci, Gdzie
from tests.test_listy import DM, JAN, JAN_DM, OLA, OLA_DM, baza, praca, uzyj  # noqa: F401

FAKTURY = [
    {"nazwa": "Numer"},
    {"nazwa": "Klient"},
    {"nazwa": "Brutto", "typ": "kwota"},
    {"nazwa": "Termin", "typ": "data"},
    {"nazwa": "Status", "typ": "wybor", "opcje": ["wysłana", "opłacona"]},
    {"nazwa": "Pilne", "typ": "tak_nie"},
]
WPLATY = [{"nazwa": "Faktura"}, {"nazwa": "Kwota", "typ": "kwota"}, {"nazwa": "Data wpłaty", "typ": "data"}]


def faktury(p=None, nazwa="Faktury", **k):
    wiersze = [
        {"Numer": "FV/1", "Klient": "Łąkowa Zofia", "Brutto": 1230.5, "Termin": "2026-12-01", "Status": "wysłana"},
        {"Numer": "FV/2", "Klient": "Nowak", "Brutto": 100, "Termin": "2026-12-05", "Status": "wysłana", "Pilne": True},
        {"Numer": "FV/3", "Klient": "Żuk", "Brutto": 0.1, "Termin": "2026-12-09", "Status": "wysłana"},
    ]
    a = {"nazwa": nazwa, "kolumny": FAKTURY, "klucz": ["Numer"], "wiersze": wiersze} | k
    return uzyj(p or praca(OLA), "lista_zaloz", **a)


def wplaty(p=None):
    wiersze = [
        {"Faktura": "FV/1", "Kwota": 1230.5, "Data wpłaty": "2026-11-30"},
        {"Faktura": "FV/3", "Kwota": 0.1, "Data wpłaty": "2026-12-20"},
    ]
    return uzyj(p or praca(OLA), "lista_zaloz", nazwa="Wpłaty", kolumny=WPLATY, wiersze=wiersze)


def policz(zapytanie, p=None, **a):
    return uzyj(p or praca(OLA), "dane_policz", zapytanie=zapytanie, **a).split("\n\n")[0].splitlines()


def zmien(*polecenia, p=None, **a):
    return uzyj(p or praca(OLA), "dane_zmien", polecenia=list(polecenia), **a)


def cofnij(lista, p=None, **a):
    return uzyj(p or praca(OLA), "lista_cofnij", lista=lista, **a)


OPLACONE = """UPDATE "Faktury" SET "Status" = 'opłacona' WHERE "Numer" IN (SELECT "Faktura" FROM "Wpłaty")"""
STATUSY = 'SELECT "Numer", "Status" FROM "Faktury" ORDER BY 1'


# --- liczenie ---------------------------------------------------------------------------------------------------------


def test_laczy_listy_i_liczy():
    faktury(), wplaty()
    w = policz(
        'SELECT f."Klient", f."Brutto" FROM "Faktury" f LEFT JOIN "Wpłaty" w ON w."Faktura" = f."Numer" '
        'WHERE w."Faktura" IS NULL'
    )
    assert w == ["Klient | Brutto", "Nowak | 100"]
    assert policz('WITH x AS (SELECT sum("Kwota") AS k FROM "Wpłaty") SELECT round(k, 2) AS k FROM x')[1] == "1230.6"
    assert policz('SELECT count(*) AS n FROM "Faktury" WHERE "Klient" LIKE \'%lakowa%\'')[1] == "1"


def test_laczy_liste_z_plikiem_i_oddaje_excela(tmp_path):
    faktury()
    plik = tmp_path / "wyciąg grudzień.csv"
    plik.write_text("Tytuł;% prowizji;Kwota\nFV/2;1,5;100,00 zł\nFV/9;2;12,30 zł\n", encoding="utf-8")
    p = praca(OLA, wejscie=tmp_path)
    z = (
        'SELECT w."Tytuł", w."% prowizji", w."Kwota", f."Klient" FROM wyciag w '
        'LEFT JOIN "Faktury" f ON f."Numer" = w."Tytuł" ORDER BY 1'
    )
    pliki = [{"plik": plik.name, "jako": "wyciag"}]
    assert policz(z, p, pliki=pliki)[1:] == ["FV/2 | 1.5 | 100 | Nowak", "FV/9 | 2 | 12.3 | "]
    t = uzyj(p, "dane_policz", zapytanie=z, pliki=pliki, plik="Zestawienie", sumy=["Kwota"])
    assert "Zestawienie.xlsx" in t and "112,3" in t
    ws = load_workbook(p.katalog_wynikow() / "Zestawienie.xlsx").active
    assert ws["C2"].value == 100 and "0.00" in ws["C2"].number_format
    # bez „jako” tabela nazywa się jak plik
    assert policz('SELECT count(*) AS n FROM "wyciąg grudzień"', p, pliki=[{"plik": plik.name}])[1] == "2"


def test_blad_mowi_jakie_tabele_i_kolumny_sa():
    faktury(), wplaty()
    with pytest.raises(BladPamieci, match=r'"Wpłaty" \("Faktura", "Kwota" kwota'):
        policz('SELECT * FROM "Zamówienia"')
    with pytest.raises(BladPamieci, match=r'"Numer"'):
        policz('SELECT "Nr faktury" FROM "Faktury"')


@pytest.mark.parametrize(
    "z",
    [
        OPLACONE,
        'DROP TABLE "Faktury"',
        "ATTACH DATABASE '/tmp/x.db' AS x",
        "PRAGMA table_info('Faktury')",
        "CREATE TABLE x (a)",
        "BEGIN",
    ],
)
def test_liczenie_niczego_nie_zmienia(z):
    faktury(), wplaty()
    with pytest.raises(BladPamieci, match="tylko odczyt"):
        policz(z)


def test_za_dlugie_zapytanie_samo_sie_konczy(monkeypatch):
    monkeypatch.setattr(listy, "LIMIT_ZAPYTANIA_S", 0.2)
    faktury()
    bez_konca = "WITH RECURSIVE x(a) AS (SELECT 1 UNION ALL SELECT a + 1 FROM x) SELECT count(*) FROM x"
    with pytest.raises(BladPamieci, match="uprość"):
        policz(bez_konca)
    with pytest.raises(BladPamieci, match="uprość"):
        zmien(f'DELETE FROM "Faktury" WHERE 1 < ({bez_konca})')  # noqa: S608


# --- zmiana -----------------------------------------------------------------------------------------------------------


def test_zmienia_kilka_list_naraz_i_jedno_cofniecie_przywraca_wszystkie():
    faktury(), wplaty()
    przed = policz(STATUSY), policz('SELECT * FROM "Wpłaty" ORDER BY _wiersz')
    t = zmien(OPLACONE, 'DELETE FROM "Wpłaty" WHERE "Kwota" < 1', 'INSERT INTO "Wpłaty" ("Faktura") VALUES (\'FV/2\')')
    assert "Status: wysłana → opłacona" in t and "usunięte: 1 wiersz (nr 2)" in t and "wszystkie naraz" in t
    assert policz(STATUSY)[1:] == ["FV/1 | opłacona", "FV/2 | wysłana", "FV/3 | opłacona"]
    assert policz('SELECT _wiersz, "Faktura" FROM "Wpłaty" ORDER BY 1')[1:] == ["1 | FV/1", "3 | FV/2"]
    t = cofnij("Wpłaty")
    assert "„Wpłaty”" in t and "„Faktury”" in t
    po = policz(STATUSY), policz('SELECT * FROM "Wpłaty" ORDER BY _wiersz')
    assert po[0] == przed[0] and [w.split(" | ")[:4] for w in po[1]] == [w.split(" | ")[:4] for w in przed[1]]
    # następne cofnięcie sięga już wcześniejszej zmiany, a bez niej mówi, że nie ma czego cofać
    with pytest.raises(BladPamieci, match="nie ma już zmian"):
        cofnij("Faktury")


def test_pozniejsza_zmiana_nie_ginie_przy_cofaniu():
    faktury(), wplaty()
    zmien(OPLACONE, 'DELETE FROM "Wpłaty"')
    uzyj(praca(JAN), "lista_zapisz", lista="Wpłaty", wiersze=[{"Faktura": "FV/7", "Kwota": 5}])
    with pytest.raises(BladPamieci, match="później.*„Wpłaty”|„Wpłaty”.*późniejszą"):
        cofnij("Faktury")
    assert "FV/1 | opłacona" in policz(STATUSY)
    assert "FV/7" in "".join(policz('SELECT * FROM "Wpłaty"'))
    cofnij("Faktury", tylko_ta=True)
    assert "FV/1 | wysłana" in policz(STATUSY)
    cofnij("Wpłaty")  # Jan
    cofnij("Wpłaty", tylko_ta=True)
    assert len(policz('SELECT * FROM "Wpłaty"')) == 3


def test_proba_niczego_nie_zapisuje():
    faktury(), wplaty()
    t = zmien(OPLACONE, proba=True)
    assert "Próba, nic nie jest zapisane" in t and "zmienione: 2" in t
    assert "opłacona" not in "".join(policz(STATUSY))
    with pytest.raises(BladPamieci, match="nie ma już zmian"):
        cofnij("Faktury")


def test_blad_w_jednym_poleceniu_niczego_nie_zapisuje():
    faktury(), wplaty()
    for zle, powod in (
        ('UPDATE "Wpłaty" SET "Kwota" = \'dużo\' WHERE _wiersz = 1', "to nie liczba"),
        ('UPDATE "Faktury" SET "Status" = \'zgubiona\'', "do wyboru: wysłana, opłacona"),
        ('UPDATE "Faktury" SET "Numer" = \'FV/2\' WHERE "Numer" = \'FV/1\'', "ma już wiersz 2"),
        ('INSERT INTO "Faktury" ("Klient") VALUES (\'Bez numeru\')', "po tym poznaję wiersz"),
        ('INSERT INTO "Wpłaty" SELECT * FROM "Wpłaty"', "bez gwiazdki"),
        ('UPDATE "Faktury" SET _wiersz = 9', "się nie zmienia"),
        ('ALTER TABLE "Faktury" ADD COLUMN x', "lista_zmien"),
        ('UPDATE "Faktury" SET "Klient" = \'x\'; DELETE FROM "Wpłaty"', "jedno polecenie"),
    ):
        with pytest.raises(BladPamieci, match=powod):
            zmien(OPLACONE, zle)
        assert "opłacona" not in "".join(policz(STATUSY)), zle


def test_nowe_wiersze_z_pliku_i_ten_sam_klucz(tmp_path):
    faktury(), wplaty()
    (tmp_path / "nowe.csv").write_text("Nr;Kto;Razem\nfv/1;;50\nFV/8;Wrona;20\n", encoding="utf-8")
    p = praca(OLA, wejscie=tmp_path)
    t = zmien(
        'INSERT INTO "Faktury" ("Numer", "Klient", "Brutto") SELECT "Nr", "Kto", round("Razem" * 1.23, 2) FROM nowe',
        p=p,
        pliki=[{"plik": "nowe.csv"}],
    )
    assert "dopisane: 1 wiersz (nr 4)" in t and "zmienione: 1" in t
    w = policz('SELECT "Numer", "Klient", "Brutto" FROM "Faktury" ORDER BY _wiersz')
    assert w[1] == "FV/1 | Łąkowa Zofia | 61.5" and w[4] == "FV/8 | Wrona | 24.6"
    with pytest.raises(BladPamieci, match="tylko do odczytu"):
        zmien("DELETE FROM nowe", p=p, pliki=[{"plik": "nowe.csv"}])


def test_grosze_po_rachunku():
    faktury()
    zmien('UPDATE "Faktury" SET "Brutto" = "Brutto" + 0.2 WHERE "Numer" = \'FV/3\'')
    assert policz('SELECT "Brutto" FROM "Faktury" WHERE "Numer" = \'FV/3\'')[1] == "0.3"
    assert "round(…, 2)" in zmien('UPDATE "Faktury" SET "Brutto" = "Brutto" / 3')


def test_nic_nie_pasuje_i_sam_odczyt():
    faktury()
    assert "Nic się nie zmieniło" in zmien('DELETE FROM "Faktury" WHERE "Numer" = \'nie ma\'')
    with pytest.raises(BladPamieci, match="dane_policz"):
        zmien(STATUSY)


def test_zmiana_w_trakcie_liczenia_nie_ginie(monkeypatch):
    faktury(), wplaty()
    prawdziwe, ile = dane._policz_zmiany, []

    def w_tym_czasie_jan(*a):
        plany = prawdziwe(*a)
        if not ile:
            ile.append(1)
            uzyj(praca(JAN), "lista_zapisz", lista="Faktury", wiersze=[{"Numer": "FV/3", "Klient": "Żuk i syn"}])
        return plany

    monkeypatch.setattr(dane, "_policz_zmiany", w_tym_czasie_jan)
    zmien('UPDATE "Faktury" SET "Klient" = upper("Klient")')
    assert policz('SELECT "Klient" FROM "Faktury" ORDER BY _wiersz')[1:] == ["ŁĄKOWA ZOFIA", "NOWAK", "ŻUK I SYN"]


# --- kto co widzi -----------------------------------------------------------------------------------------------------


def test_prywatna_lista_tylko_u_swojej_osoby():
    faktury()
    uzyj(praca(OLA_DM, DM), "lista_zaloz", nazwa="Moje premie", kolumny=FAKTURY, zakres="osoba")
    z = 'SELECT count(*) AS n FROM "Moje premie"'
    assert policz(z, praca(OLA_DM, DM))[1] == "0"
    for p in (praca(OLA), praca(JAN), praca(JAN_DM, DM)):
        with pytest.raises(BladPamieci) as e:
            policz(z, p)
        assert "Moje premie" not in str(e.value).replace("no such table: Moje premie", "")
        with pytest.raises(BladPamieci):
            zmien('DELETE FROM "Moje premie"', p=p)


def test_osoba_spoza_zespolu_nie_widzi_list():
    faktury()
    gosc = Gdzie("slack:T1:UGOSC", "slack:T1", autor="UGOSC", zewnetrzna=True)
    with pytest.raises(BladPamieci, match="Nie widać tu żadnej listy") as e:
        policz(STATUSY, praca(gosc))
    assert "Faktury" not in str(e.value)


def test_ta_sama_nazwa_prywatna_i_wspolna():
    faktury()
    p = praca(OLA_DM, DM)
    faktury(p, zakres="osoba", wiersze=[{"Numer": "P/1", "Klient": "Moja", "Brutto": 1, "Status": "wysłana"}])
    assert policz(STATUSY, p)[1:] == ["P/1 | wysłana"]
    assert policz('SELECT count(*) AS n FROM "Faktury (zespołu)"', p)[1] == "3"


def test_z_rozmowy_prywatnej_do_listy_zespolu_tylko_gdy_osoba_ja_wskazala():
    faktury()
    p = praca(OLA_DM, DM, "przelicz mi to proszę")
    z = 'INSERT INTO "Faktury" ("Numer", "Klient") VALUES (\'FV/5\', \'Sekret\')'
    with pytest.raises(BladPamieci, match="widzi cały zespół"):
        zmien(z, p=p)
    assert "Widzi to cały zespół" in zmien(z, p=praca(OLA_DM, DM, "dopisz do listy Faktury klienta Sekret"))


def test_cofanie_nie_rusza_listy_ktorej_tu_nie_widac():
    faktury()
    p = praca(OLA_DM, DM, "przenieś to na listę Faktury")
    uzyj(p, "lista_zaloz", nazwa="Moje", kolumny=FAKTURY, zakres="osoba", wiersze=[{"Numer": "M/1", "Klient": "A"}])
    zmien('INSERT INTO "Faktury" ("Numer", "Klient") SELECT "Numer", "Klient" FROM "Moje"', 'DELETE FROM "Moje"', p=p)
    with pytest.raises(BladPamieci, match="nie widać") as e:
        cofnij("Faktury")
    assert "Moje" not in str(e.value)
    cofnij("Faktury", p)
    assert policz('SELECT "Numer" FROM "Moje"', p)[1:] == ["M/1"] and len(policz(STATUSY)) == 4


def test_narzedzia_sa_w_katalogu_i_maja_grupe():
    n = {x.nazwa: x for x in narzedzia.NARZEDZIA}
    assert n["dane_policz"].w_katalogu and n["dane_policz"].czyta
    assert n["dane_zmien"].w_katalogu and n["dane_zmien"].zapisuje and "dane_zmien" in narzedzia.ZAPISUJACE
