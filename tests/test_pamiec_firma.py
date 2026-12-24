"""P4: profil firmy (dane, podpis, styl, warunki) z historią zmian i cennik z wersjami. Dane fikcyjne (demo-dane)."""

import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook

from openkamil import config, narzedzia, pamiec_firma, zachowanie
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce

DANE = Path(__file__).parent / "demo"
ANIA = Gdzie("slack:T1:UANIA", "slack:T1", autor="Ania")
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola")
INNY = Gdzie("slack:T2:UPIOTR", "slack:T2")
APLIKACJA = Gdzie()
MIEJSCE = Miejsce("slack", "T1", "C1", "1.1")


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def wejscie(tmp_path):
    k = tmp_path / "zalaczniki"
    k.mkdir()
    shutil.copy(DANE / "0_profil_firmy.md", k)
    shutil.copy(DANE / "2_cennik.csv", k)
    return k


def _praca(wejscie, slowa=(), g=ANIA, **kw):
    token, p = narzedzia.otworz(g, kto=g.osoba, miejsce=MIEJSCE, wejscie=wejscie, slowa=slowa, **kw)
    narzedzia.zamknij(token)
    return p


def _katalog(p, nazwa, **arg):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": arg})


def test_profil_z_pliku_demo():
    dane, reszta = pamiec_firma.z_tekstu((DANE / "0_profil_firmy.md").read_text())
    assert dane["nazwa"].startswith("Studio Przykład sp. z o.o.")
    assert dane["adres"] == "ul. Testowa 1, 00-000 Warszawa"
    assert dane["podpis"] == "Pozdrawiam, Marta Nowak, Studio Przykład, tel. 000 000 000"
    assert dane["styl"].startswith("krótko, na „Pan/Pani”")
    assert "50% zaliczki" in dane["warunki"] and "rabat 10%" in dane["rabaty"]
    assert any("Faktury kosztowe" in x for x in reszta)


def test_zmiany_wersje_i_cofanie():
    pamiec_firma.ustaw(ANIA, {"podpis": "Pozdrawiam, Ania"}, autor="Ania")
    opis = pamiec_firma.ustaw(OLA, {"podpis": "Pozdrawiam, Ola", "styl": "krótko"}, autor="Ola")
    assert pamiec_firma.profil(ANIA) == {"podpis": "Pozdrawiam, Ola", "styl": "krótko"}
    assert any("zapisano" in x for x in opis)
    assert pamiec_firma.ustaw(OLA, {"styl": "krótko"}) == ["Styl: bez zmian"]
    h = pamiec_firma.historia(ANIA, "podpis")
    assert [(x["stara"], x["nowa"], x["autor"]) for x in h] == [
        ("Pozdrawiam, Ania", "Pozdrawiam, Ola", "Ola"),
        (None, "Pozdrawiam, Ania", "Ania"),
    ]
    assert "Pozdrawiam, Ania" in pamiec_firma.cofnij(ANIA, "podpis")
    assert pamiec_firma.profil(ANIA)["podpis"] == "Pozdrawiam, Ania"
    pamiec_firma.cofnij(ANIA, "podpis")  # cofnięcie cofnięcia
    assert pamiec_firma.profil(ANIA)["podpis"] == "Pozdrawiam, Ola"
    pamiec_firma.ustaw(ANIA, {"styl": ""})
    assert "styl" not in pamiec_firma.profil(ANIA)
    with pytest.raises(BladPamieci, match="nie znam"):
        pamiec_firma.ustaw(ANIA, {"kolor": "zielony"})
    with pytest.raises(BladPamieci, match="hasło"):
        pamiec_firma.ustaw(ANIA, {"warunki": "hasło: tajne123"})
    with pytest.raises(BladPamieci, match="limit"):
        pamiec_firma.ustaw(ANIA, {"podpis": "x" * 401})


def test_zespol_nadpisuje_instalacje_a_aplikacja_widzi_wszystko():
    pamiec_firma.ustaw(APLIKACJA, {"nazwa": "Studio Przykład", "styl": "na Ty"})
    pamiec_firma.ustaw(ANIA, {"styl": "na Pan/Pani"})
    pamiec_firma.ustaw(INNY, {"telefon": "000 000 000"})
    assert pamiec_firma.profil(ANIA) == {"nazwa": "Studio Przykład", "styl": "na Pan/Pani"}
    assert pamiec_firma.profil(INNY) == {"nazwa": "Studio Przykład", "telefon": "000 000 000", "styl": "na Ty"}
    # Aplikacja: swoje dane (instalacja) wygrywają, braki uzupełnia najnowszy wpis zespołu.
    assert pamiec_firma.profil(APLIKACJA) == {"nazwa": "Studio Przykład", "telefon": "000 000 000", "styl": "na Ty"}


def test_nip_i_konto_sprawdzane_i_chronione_w_czacie():
    uwagi = pamiec_firma.ustaw(ANIA, {"nip": "123-456-32-18", "konto": "PL61 1090 1014 0000 0712 1981 2874"})
    assert not [x for x in uwagi if x.startswith("uwaga")]
    uwagi = pamiec_firma.ustaw(INNY, {"nip": "123-456-32-19", "konto": "PL61 1090 1014 0000 0712 1981 2875"})
    assert sum(x.startswith("uwaga") for x in uwagi) == 2
    with pytest.raises(BladPamieci, match="w aplikacji"):
        pamiec_firma.ustaw(ANIA, {"konto": "PL27 1140 2004 0000 3002 0135 5387"}, z_czatu=True)
    with pytest.raises(BladPamieci, match="w aplikacji"):
        pamiec_firma.cofnij(ANIA, "konto", z_czatu=True)
    assert pamiec_firma.profil(ANIA)["konto"] == "PL61 1090 1014 0000 0712 1981 2874"
    pamiec_firma.ustaw(ANIA, {"konto": "PL27 1140 2004 0000 3002 0135 5387"})  # aplikacja (człowiek) może
    assert pamiec_firma.profil(ANIA)["konto"].startswith("PL27")


def test_cennik_csv_z_wersjami_i_cofaniem(tmp_path):
    c, pominiete = pamiec_firma.importuj_cennik(ANIA, DANE / "2_cennik.csv", autor="Ania")
    assert len(c.pozycje) == 6 and not pominiete
    akt = pamiec_firma.cennik(OLA)
    assert akt.pozycje[0] == pamiec_firma.PozycjaCennikowa(
        "Strona wizytówka (do 5 podstron)", Decimal("4500.00"), "szt."
    )
    assert pamiec_firma.cennik(INNY) is None
    # Polski eksport: średnik, przecinek dziesiętny, cp1250, tytuł nad nagłówkiem, pusta i zła cena.
    p = tmp_path / "cennik 2027.csv"
    p.write_bytes(
        "Cennik usług 2027;;\n;;\nNazwa usługi;J.m.;Cena netto (zł);VAT\nStrona wizytówka;szt.;4 900,00;23%\n"
        "USŁUGI DODATKOWE;;;\nHosting;rok;abc;23%\n;szt.;100;23%\n".encode("cp1250")
    )
    c2, pominiete = pamiec_firma.importuj_cennik(ANIA, p)
    assert [(x.nazwa, x.cena, x.jednostka, x.vat) for x in c2.pozycje] == [
        ("Strona wizytówka", Decimal("4900.00"), "szt.", "23%")
    ]
    assert len(pominiete) == 3 and "bez ceny" in pominiete[0] and "nie liczba" in pominiete[1]
    assert pamiec_firma.cennik(ANIA).plik == "cennik 2027.csv"
    assert "2_cennik.csv" in pamiec_firma.cofnij_cennik(ANIA)
    assert len(pamiec_firma.cennik(ANIA).pozycje) == 6
    wersje = pamiec_firma.wersje_cennika(ANIA)
    assert [(w["cofniety"], w["aktualny"]) for w in wersje] == [(True, False), (False, True)]
    pamiec_firma.przywroc_cennik(ANIA, wersje[0]["id"])
    assert pamiec_firma.cennik(ANIA).plik == "cennik 2027.csv"


def test_cennik_xlsx_i_brak_naglowka(tmp_path):
    wb = Workbook()
    ark = wb.active
    ark.append(["Cennik"])
    ark.append(["Kod", "Produkt", "Jednostka", "Cena", "Cena brutto"])
    ark.append(["A1", "Sesja zdjęciowa", "szt.", 1600, 1968])
    ark.append(["A2", "Logo", "szt.", 2800.5, 3444.62])
    p = tmp_path / "cennik.xlsx"
    wb.save(p)
    pozycje, _ = pamiec_firma.czytaj_cennik(p)
    assert [(x.kod, x.nazwa, x.cena) for x in pozycje] == [
        ("A1", "Sesja zdjęciowa", Decimal("1600.00")),
        ("A2", "Logo", Decimal("2800.50")),
    ]
    zly = tmp_path / "zly.csv"
    zly.write_text("a,b\n1,2\n")
    with pytest.raises(BladPamieci, match="nagłówka"):
        pamiec_firma.czytaj_cennik(zly)


def test_szukanie_w_cenniku_i_pozycja_po_nazwie():
    pamiec_firma.importuj_cennik(ANIA, DANE / "2_cennik.csv")
    c = pamiec_firma.cennik(ANIA)
    assert pamiec_firma.szukaj_w_cenniku(ANIA, "kampanię w Google")[0].nazwa == "Kampania Google Ads (obsługa)"
    assert pamiec_firma.pozycja_z_cennika("Strona wizytówka", c).cena == Decimal("4500.00")
    assert pamiec_firma.pozycja_z_cennika("logo i księgę znaku", c).cena == Decimal("2800.00")
    assert pamiec_firma.pozycja_z_cennika("Pozycjonowanie", c) is None


def test_skrot_w_kontekscie_i_budzet():
    pamiec_firma.ustaw(ANIA, pamiec_firma.z_tekstu((DANE / "0_profil_firmy.md").read_text())[0])
    pamiec_firma.importuj_cennik(ANIA, DANE / "2_cennik.csv")
    linie = pamiec_firma.skrot(ANIA, "oferta dla piekarni")
    blok = zachowanie.kontekst(firma=linie)
    assert "Firma (w mailach i ofertach użyj tego podpisu" in blok
    assert "Podpis maili: Pozdrawiam, Marta Nowak" in blok and "Strona wizytówka (do 5 podstron) 4" in blok
    assert sum(len(x) for x in linie) <= pamiec_firma.BUDZET_SKROTU
    assert pamiec_firma.skrot(INNY) == [] and pamiec_firma.skrot(None) == []
    # Duży cennik: tylko pozycje pasujące do zlecenia i liczba pozostałych.
    duzy = Path(config.ustawienia().katalog_danych) / "duzy.csv"
    duzy.write_text("nazwa,cena\n" + "".join(f"Usługa numer {i},{i}00\n" for i in range(40)) + "Hosting roczny,300\n")
    pamiec_firma.importuj_cennik(ANIA, duzy)
    cennik = next(x for x in pamiec_firma.skrot(ANIA, "ile kosztuje hosting?") if x.startswith("Cennik"))
    assert cennik.startswith("Cennik netto: Hosting roczny 300,00 zł") and "innych pozycji" in cennik


def test_narzedzia_w_czacie(wejscie):
    p = _praca(wejscie, slowa=("Zapisz nasz podpis: Pozdrawiam serdecznie, Ania z Studio Przykład",))
    assert "firma_profil" in narzedzia.bezposrednie()
    tekst, blad = narzedzia.wywolaj(p, "firma_profil", {})
    assert not blad and "Profil firmy jest pusty" in tekst and "Cennika nie ma" in tekst
    tekst, blad = _katalog(p, "firma_zmien", dane={"podpis": "Pozdrawiam serdecznie, Ania, Studio Przykład"})
    assert not blad and "zapisano" in tekst
    # Wymyślony telefon: nie ma go w słowach człowieka.
    tekst, blad = _katalog(p, "firma_zmien", dane={"telefon": "+48 600 100 200"})
    assert blad and "nie ma w wiadomościach" in tekst
    # Cały profil z załączonego pliku; linie bez etykiety wracają jako podpowiedź.
    tekst, blad = _katalog(p, "firma_zmien", plik="0_profil_firmy.md")
    assert not blad and "Faktury kosztowe" in tekst and "uwaga: numer konta" in tekst
    tekst, blad = _katalog(p, "cennik_importuj", plik="2_cennik.csv")
    assert not blad and "6 pozycji" in tekst
    assert (
        "Logo i księga znaku 2\xa0800,00 zł/szt. netto"
        in narzedzia.wywolaj(p, "firma_profil", {"zapytanie": "logo"})[0]
    )
    # Konto z czatu się nie zmienia, nawet gdy człowiek je napisał (to robi się w aplikacji).
    p2 = _praca(wejscie, slowa=("nowe konto PL27 1140 2004 0000 3002 0135 5387",))
    tekst, blad = _katalog(p2, "firma_zmien", dane={"konto": "PL27 1140 2004 0000 3002 0135 5387"})
    assert blad and "w aplikacji" in tekst
    tekst, blad = _katalog(p, "firma_cofnij", klucz="cennik")
    assert not blad and "brak cennika" in tekst
    tekst, blad = _katalog(p, "firma_cofnij", klucz="podpis")
    assert not blad and "Pozdrawiam serdecznie, Ania" in tekst
    assert {"firma_zmien", "cennik_importuj", "firma_cofnij"} <= narzedzia.ZAPISUJACE


def test_przeglad_nie_zmienia_profilu(wejscie):
    p = _praca(wejscie, slowa=("styl: krótko",), przeglad=True)
    tekst, _ = _katalog(p, "firma_zmien", dane={"styl": "krótko"})
    assert "nie w przeglądzie" in tekst and pamiec_firma.profil(ANIA) == {}


def test_oferta_z_profilu_i_ostrzezenie_o_cenie(wejscie):
    p = _praca(wejscie)
    poz = [{"nazwa": "Strona wizytówka", "ilosc": 1, "jednostka": "szt.", "cena_netto": 4000}]
    tekst, blad = narzedzia.wywolaj(p, "pdf_oferta", {"klient": "Piekarnia Złoty Kłos", "pozycje": poz})
    assert blad and "brak danych firmy" in tekst
    pamiec_firma.ustaw(ANIA, pamiec_firma.z_tekstu((DANE / "0_profil_firmy.md").read_text())[0])
    pamiec_firma.importuj_cennik(ANIA, DANE / "2_cennik.csv")
    (tekst, *_), blad = narzedzia.wywolaj(p, "pdf_oferta", {"klient": "Piekarnia Złoty Kłos", "pozycje": poz})
    assert not blad and "w cenniku 4\xa0500,00 zł, w ofercie 4\xa0000,00 zł" in tekst
    from pypdf import PdfReader

    pdf = "".join(s.extract_text() for s in PdfReader(p.pliki[-1]).pages)
    assert "Studio Przykład sp. z o.o." in pdf and "NIP: 000-000-00-00" in pdf and "50% zaliczki" in pdf
    poz[0]["cena_netto"] = 4500
    (tekst, *_), _ = narzedzia.wywolaj(p, "pdf_oferta", {"klient": "Piekarnia", "pozycje": poz, "nazwa": "Oferta 2"})
    assert "Uwaga" not in tekst


def test_migracja_profilu_w_gore_i_w_dol(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    from openkamil.__main__ import KORZEN

    url = f"sqlite:///{tmp_path / 'baza.db'}"
    cfg = Config()
    cfg.set_main_option("script_location", str(KORZEN / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0009")
    s = create_engine(url)
    try:
        assert not {"firma_profil", "cennik_wersje"} & set(inspect(s).get_table_names())
    finally:
        s.dispose()
    command.upgrade(cfg, "head")
    s = create_engine(url)
    try:
        assert {"firma_profil", "firma_wersje", "cennik_wersje", "cennik_pozycje"} <= set(inspect(s).get_table_names())
    finally:
        s.dispose()


def test_stawka_vat_z_excela_jest_w_procentach(tmp_path):

    wb = Workbook()
    wb.active.append(["Nazwa", "Cena netto", "VAT"])
    for nazwa, vat in (("Szkolenie", 0.23), ("Książka", 0.05), ("Kurs", "zw."), ("Eksport", 0)):
        wb.active.append([nazwa, 100, vat])
        wb.active.cell(wb.active.max_row, 3).number_format = "0%"
    wb.save(tmp_path / "cennik.xlsx")
    pozycje, _ = pamiec_firma.czytaj_cennik(tmp_path / "cennik.xlsx")
    assert [x.vat for x in pozycje] == ["23%", "5%", "zw.", "0"]
