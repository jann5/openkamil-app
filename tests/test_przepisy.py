"""Poprawka gotowego pliku: następne zlecenie wie, czym i z jakich danych plik powstał, więc nie projektuje go od nowa."""

import shutil
import zipfile
from dataclasses import replace

import pytest

from openkamil import komputer, narzedzia, pliki_oddane, pliki_rozmowy, pliki_zlecen, przepisy
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_pliki import baza  # noqa: F401

ANIA = Gdzie("slack:T1:UANIA", "slack:T1", autor="UANIA", prywatna=True)
WATEK = Miejsce("slack", "T1", "D1", "100.1")
OFERTA = {
    "nazwa": "Oferta ogród",
    "sprzedawca": "Zielony Kąt\nPoznań",
    "klient": "Jan Próbny",
    "tytul": "Wycena ogrodu",
    "pozycje": [{"nazwa": "Projekt", "ilosc": 1, "jm": "szt.", "cena_netto": 1500}],
}
mac = pytest.mark.skipif(not komputer.dostepny(), reason="piaskownica sandbox-exec jest tylko na macOS")


@pytest.fixture
def zlecenie(tmp_path):
    """Kolejne zlecenia w wątku: pliki oddane wcześniej wracają jako pliki z rozmowy, tak jak w Slacku."""
    otwarte = []

    def nowe(*pliki, gdzie=ANIA, miejsce=WATEK):
        k = tmp_path / f"wejscie{len(otwarte)}"
        k.mkdir()
        for x in pliki:
            shutil.copy(x, k / x.name)
        token, praca = narzedzia.otworz(gdzie, kto=gdzie.osoba, wejscie=k, miejsce=miejsce)
        otwarte.append(token)

        def wywolaj(narzedzie, /, **a):
            w, blad = narzedzia.wywolaj(praca, narzedzie, a)
            assert not blad, w
            return w[0] if isinstance(w, tuple) else w

        return wywolaj, praca

    yield nowe
    for t in otwarte:
        narzedzia.zamknij(t)


def test_oferta_wraca_z_danymi_z_ktorych_powstala(zlecenie):
    zrob, praca = zlecenie()
    zrob("pdf_oferta", **OFERTA)
    zrob, druga = zlecenie(praca.pliki[0])
    assert "„Oferta ogród.pdf”" in przepisy.dopisek(druga) and "nie nowy projekt" in przepisy.dopisek(druga)
    w = zrob("plik_czytaj", nazwa="Oferta ogród.pdf")
    assert "Ten plik zrobiłeś Ty" in w and "Krok 1, pdf_oferta" in w
    assert '"tytul": "Wycena ogrodu"' in w and '"cena_netto": 1500' in w
    # Poprawka z tych samych danych i trzecie zlecenie: przepis dalej jest, już z rabatem.
    zrob("pdf_oferta", **OFERTA, rabat_procent=5)
    zrob, _ = zlecenie(druga.pliki[0])
    assert '"rabat_procent": 5' in zrob("plik_czytaj", nazwa="Oferta ogród.pdf")


def test_plik_zmieniony_przez_czlowieka_i_cudzy_nie_maja_przepisu(zlecenie, tmp_path):
    zrob, praca = zlecenie()
    zrob(
        "xlsx_utworz", nazwa="Ceny", arkusze=[{"nazwa": "A", "kolumny": ["Towar", "Cena"], "wiersze": [["Kostka", 5]]}]
    )
    inny = tmp_path / "Ceny.xlsx"
    inny.write_bytes(praca.pliki[0].read_bytes() + b"\0")
    zrob, druga = zlecenie(inny)
    assert przepisy.znajdz(druga, inny) is None and przepisy.dopisek(druga) == ""


def test_przyniesiony_plik_nie_jest_praca_kamila(zlecenie):
    """Cennik dostawcy pobrany ze strony, z maila albo z dysku wraca w następnym zleceniu: to nadal cudzy plik. Tabela,
    którą Kamil z niego zrobił, jest jego."""

    def przynies(p, a):
        (p.katalog_wynikow() / "cennik.csv").write_text("towar;cena\nKostka;5\n")
        return "Pobrano „cennik.csv”"

    for nazwa in ("przegladarka_pobierz", "poczta_zalacznik", "dysk_otworz"):
        n = next(x for x in narzedzia._wszystkie() if x.nazwa == nazwa)
        zrob, praca = zlecenie()
        narzedzia._uruchom(praca, replace(n, wykonaj=przynies, podglad=None, parametry={}), {})
        cudzy = praca.katalog_wynikow() / "cennik.csv"
        zrob(
            "xlsx_utworz", nazwa="Z cennika", arkusze=[{"nazwa": "cennik.csv", "kolumny": ["A"], "wiersze": [[nazwa]]}]
        )
        zrob, druga = zlecenie(cudzy, praca.pliki[0])
        assert przepisy.znajdz(druga, cudzy) is None
        assert "Z cennika.xlsx" in przepisy.dopisek(druga) and "cennik.csv" not in przepisy.dopisek(druga)
        assert "zrobiłeś Ty" not in zrob("plik_czytaj", nazwa="cennik.csv")
        # Skąd wziął dane, Kamil dalej wie: krok z pobraniem jest w przepisie jego tabeli.
        assert f"Krok 1, {nazwa}" in zrob("plik_czytaj", nazwa="Z cennika.xlsx")


@mac
def test_plik_wyjety_z_paczki_czlowieka_nie_jest_praca_kamila(zlecenie, tmp_path):
    paczka = tmp_path / "listopad.zip"
    with zipfile.ZipFile(paczka, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("faktury/FV 1.txt", "Faktura 1, razem 100 zł")
        z.writestr("faktury/FV 2.txt", "Faktura 2, razem 200 zł")
    luzem = tmp_path / "FV 3.txt"
    luzem.write_text("Faktura 3, razem 300 zł")
    zrob, praca = zlecenie(paczka, luzem)
    zrob(
        "kod_uruchom",
        kod="import zipfile, shutil, pathlib\n"
        "z = zipfile.ZipFile('zalaczniki/listopad.zip')\n"
        "for n in z.namelist():\n    pathlib.Path('do_watku', n.split('/')[1]).write_bytes(z.read(n))\n"
        "shutil.copy('zalaczniki/FV 3.txt', 'do_watku/FV 3.txt')\n"
        "p = pathlib.Path('do_watku/FV 2.txt'); p.write_text(p.read_text() + ' (zapłacone)')\n",
    )
    zrobione = {x.name: x for x in praca.pliki}
    _, druga = zlecenie(*zrobione.values())
    czyje = {n: przepisy.znajdz(druga, x) is not None for n, x in zrobione.items()}
    assert czyje == {"FV 1.txt": False, "FV 2.txt": True, "FV 3.txt": False}


def test_przepis_widzi_tylko_ta_sama_osoba_u_siebie(zlecenie):
    zrob, praca = zlecenie()
    zrob("pdf_oferta", **OFERTA)
    plik = praca.pliki[0]
    bob, kanal = Gdzie("slack:T1:UBOB", "slack:T1", prywatna=True), replace(ANIA, prywatna=False)
    # Kolega w tym samym wątku: wie, że to plik Kamila, ale programu i danych nie dostaje.
    zrob, praca = zlecenie(plik, gdzie=replace(bob, prywatna=False))
    w = zrob("plik_czytaj", nazwa=plik.name)
    assert "Ten plik zrobiłeś Ty" in w and "Krok 1" not in w and "plik_zmien" in w
    # Kolega gdzie indziej i ta sama osoba na innym kanale: nic. Ta sama osoba w innej rozmowie prywatnej: przepis.
    assert przepisy.znajdz(zlecenie(gdzie=bob, miejsce=replace(WATEK, rozmowa="D2"))[1], plik) is None
    assert przepisy.znajdz(zlecenie(gdzie=kanal, miejsce=replace(WATEK, rozmowa="C9"))[1], plik) is None
    assert przepisy.znajdz(zlecenie(miejsce=replace(WATEK, watek="200.2"))[1], plik).kroki


def test_dokument_przez_katalog_i_poprawka_maja_caly_przepis(zlecenie):
    zrob, praca = zlecenie()
    zrob("narzedzia_wywolaj", nazwa="docx_dokument", argumenty={"nazwa": "Pismo", "tresc": "# Pismo\n\nKwota 100 zł"})
    zrob, druga = zlecenie(praca.pliki[0])
    zrob("plik_zmien", nazwa="Pismo.docx", zmiany=[{"znajdz": "100 zł", "zamien": "120 zł"}])
    _, trzecia = zlecenie(druga.pliki[0])
    r = przepisy.znajdz(trzecia, druga.pliki[0])
    assert [k["narzedzie"] for k in r.kroki] == ["docx_dokument", "plik_zmien"]


@mac
def test_program_mozna_powtorzyc_z_jedna_zmiana(zlecenie):
    zrob, praca = zlecenie()
    zrob("kod_uruchom", kod="open('do_watku/tmp_dane.csv', 'w').write('Klon;1500')")
    zrob("kod_uruchom", kod="open('do_watku/inny.csv', 'w').write('niezwiązany')")
    zrob(
        "kod_uruchom",
        kod="d = open('do_watku/tmp_dane.csv').read()\nRABAT = 0\nopen('do_watku/Oferta.csv', 'w').write(f'ZIELONY;{d};{RABAT}')",
    )
    zrob, druga = zlecenie(next(x for x in praca.pliki if x.name == "Oferta.csv"))
    w = zrob("plik_czytaj", nazwa="Oferta.csv")
    assert "RABAT = 0" in w and "Klon;1500" in w and "niezwiązany" not in w
    assert "do_watku/tmp_przepis_1.py, do_watku/tmp_przepis_2.py" in w
    zrob(
        "kod_uruchom",
        kod="exec(open('do_watku/tmp_przepis_1.py').read())\n"
        "exec(open('do_watku/tmp_przepis_2.py').read().replace('RABAT = 0', 'RABAT = 5'))",
    )
    assert [x.name for x in druga.pliki] == ["Oferta.csv"]
    assert druga.pliki[0].read_text("utf-8-sig") == "ZIELONY;Klon;1500;5"


@mac
def test_obraz_zapisany_przez_komunikator_po_swojemu(zlecenie, tmp_path):
    zrob, praca = zlecenie()
    zrob("kod_uruchom", kod="from PIL import Image; Image.new('RGB', (40, 30), 'red').save('do_watku/plakat.png')")
    inny = tmp_path / "plakat.png"
    inny.write_bytes(praca.pliki[0].read_bytes() + b"\0")
    zrob, _ = zlecenie(inny)
    assert "Krok 1, kod_uruchom" in zrob("plik_czytaj", nazwa="plakat.png")
    assert przepisy.znajdz(zlecenie(miejsce=replace(WATEK, watek="200.2"))[1], inny) is None


# --- plik przysłany z tą wiadomością jest zawsze na liście, także gdy to dawna praca Kamila ---------------------------
TERAZ = 1_800_000_000.0


def przysylka(tmp_path, *pliki, gdzie=ANIA, miejsce=WATEK, **reszta):
    """Zlecenie złożone tak, jak robi to komunikator. `pliki`: (nazwa, treść, "teraz" | "wcześniej" | "Kamil")."""
    k = tmp_path / f"przysylka{len(list(tmp_path.iterdir()))}"
    k.mkdir()
    pliki_rozmowy.zacznij(k, "m-teraz", "UANIA", TERAZ)
    for nr, (nazwa, tresc, kiedy) in enumerate(pliki):
        cel, i = k / nazwa, 2
        while cel.exists():
            cel, i = k / f"{(k / nazwa).stem} ({i}){(k / nazwa).suffix}", i + 1
        cel.write_bytes(tresc)
        teraz = kiedy == "teraz"
        pliki_rozmowy.dopisz(
            cel,
            pliki_rozmowy.Pochodzenie(
                f"F{nr}",
                nazwa,
                TERAZ if teraz else TERAZ - 600,
                "UKAMIL" if kiedy == "Kamil" else "UANIA",
                "m-teraz" if teraz else f"m-{nr}",
            ),
        )
    return narzedzia.otworz(gdzie, kto=gdzie.osoba, wejscie=k, miejsce=miejsce, **reszta)[1]


def _tabela(zlecenie, nazwa="unpaid invoices", **gdzie):
    zrob, praca = zlecenie(**gdzie)
    # Kwota zależy od nazwy: dwa takie same arkusze z jednej sekundy to co do bajtu jeden plik, nie dwa.
    zrob(
        "xlsx_utworz", nazwa=nazwa, arkusze=[{"nazwa": "A", "kolumny": ["No", "Due"], "wiersze": [["F1", len(nazwa)]]}]
    )
    return praca.pliki[0].read_bytes()


NOWY_WATEK = replace(WATEK, watek="200.2")
CUDZE = b"vendor;amount\nPalety;5\n"


@pytest.mark.parametrize(
    ("miejsce", "skad"),
    [
        (WATEK, "z tej rozmowy, odesłana bez zmian"),
        (NOWY_WATEK, "z tej rozmowy prywatnej, ale z osobnego zlecenia"),
        (replace(WATEK, rozmowa="D7", watek="3.3"), "z innej rozmowy z tą osobą"),
        (replace(WATEK, kanal="telegram", rozmowa="77", watek="1"), "z innej rozmowy z tą osobą"),
    ],
)
def test_dwa_pliki_naraz_i_jeden_to_dawna_praca_kamila(zlecenie, tmp_path, miejsce, skad):
    swoj = _tabela(zlecenie)
    p = przysylka(
        tmp_path, ("vendor bills.csv", CUDZE, "teraz"), ("unpaid invoices.xlsx", swoj, "teraz"), miejsce=miejsce
    )
    d = przepisy.dopisek(p)
    assert "człowiek przysłał: unpaid invoices.xlsx, vendor bills.csv." in d
    assert skad in d and "„unpaid invoices.xlsx”" in d and "Wcześniej" not in d
    # Dwa własne pliki naraz też są oba przysłane.
    drugi = _tabela(zlecenie, "Zapłacone")
    d = przepisy.dopisek(przysylka(tmp_path, ("a.xlsx", swoj, "teraz"), ("b.xlsx", drugi, "teraz"), miejsce=miejsce))
    assert "człowiek przysłał: a.xlsx, b.xlsx." in d and "„b.xlsx” (zrobiłeś go jako „Zapłacone.xlsx”)" in d


def test_sam_odeslany_plik_pod_inna_nazwa(zlecenie, tmp_path):
    p = przysylka(tmp_path, ("faktury styczeń.xlsx", _tabela(zlecenie), "teraz"), miejsce=NOWY_WATEK)
    d = przepisy.dopisek(p)
    assert "człowiek przysłał: faktury styczeń.xlsx." in d
    assert "„faktury styczeń.xlsx” (zrobiłeś go jako „unpaid invoices.xlsx”)" in d and "nie nowy projekt" in d


def test_plik_poprawiony_przez_czlowieka_i_odeslany(zlecenie, tmp_path):
    swoj = _tabela(zlecenie, "Ceny")
    p = przysylka(tmp_path, ("Ceny.xlsx", swoj + b"\0", "teraz"), ("Ceny.xlsx", swoj, "Kamil"))
    d = przepisy.dopisek(p)
    assert "człowiek przysłał: Ceny.xlsx." in d and "bez zmian" not in d
    assert "Wcześniej w tej rozmowie zrobiłeś Ty: „Ceny (2).xlsx” (zrobiłeś go jako „Ceny.xlsx”)" in d
    # Sam poprawiony plik: nic nie twierdzimy, na liście plików i tak jest jako przysłany teraz.
    p = przysylka(tmp_path, ("Ceny.xlsx", swoj + b"\0", "teraz"))
    assert przepisy.dopisek(p) == ""
    assert pliki_rozmowy.linie(p.wejscie)[0] == "Pliki z tej wiadomości: Ceny.xlsx"


@mac
def test_obraz_przerobiony_przez_czlowieka_nie_udaje_pracy_kamila(zlecenie, tmp_path):
    zrob, praca = zlecenie()
    zrob("kod_uruchom", kod="from PIL import Image; Image.new('RGB', (40, 30), 'red').save('do_watku/plakat.png')")
    swoj = praca.pliki[0].read_bytes()
    p = przysylka(tmp_path, ("plakat.png", swoj + b"\0", "teraz"), ("plakat.png", swoj + b"\0\0", "Kamil"))
    assert przepisy.znajdz(p, p.wejscie / "plakat.png") is None
    assert przepisy.znajdz(p, p.wejscie / "plakat (2).png").kroki  # zapisany po swojemu przez komunikator
    d = przepisy.dopisek(p)
    assert "człowiek przysłał: plakat.png." in d and "bez zmian" not in d and "„plakat (2).png”" in d


def test_praca_z_innej_rozmowy_przyslana_wczesniej_w_watku(zlecenie, tmp_path):
    swoj = _tabela(zlecenie)
    gdzie = replace(WATEK, rozmowa="D7", watek="3.3")
    d = przepisy.dopisek(
        przysylka(tmp_path, ("nowy.csv", CUDZE, "teraz"), ("stary.xlsx", swoj, "wcześniej"), miejsce=gdzie)
    )
    assert "człowiek przysłał: nowy.csv." in d and "Wcześniej w tej rozmowie zrobiłeś" not in d
    assert "zrobiłeś Ty w innej rozmowie z tą osobą: „stary.xlsx”" in d
    d = przepisy.dopisek(przysylka(tmp_path, ("stary.xlsx", swoj, "wcześniej"), miejsce=gdzie))
    assert "Pliki z tej rozmowy" not in d and "w innej rozmowie z tą osobą: „stary.xlsx”" in d


def test_o_pracy_z_cudzej_i_prywatnej_rozmowy_ani_slowa(zlecenie, tmp_path):
    """Plik jest przysłany i tyle: nikt się nie dowie, że Kamil zrobił go dla kogoś innego albo w rozmowie prywatnej."""
    swoj = _tabela(zlecenie, "Pensje")
    bob = Gdzie("slack:T1:UBOB", "slack:T1", autor="UBOB", prywatna=True)
    kanal = replace(ANIA, prywatna=False)
    for gdzie, rozmowa in ((bob, "D2"), (kanal, "C9"), (replace(bob, prywatna=False), "C9")):
        p = przysylka(
            tmp_path,
            ("plik.xlsx", swoj, "teraz"),
            ("b.csv", CUDZE, "teraz"),
            gdzie=gdzie,
            miejsce=replace(WATEK, rozmowa=rozmowa, watek="9.9"),
        )
        assert przepisy.dopisek(p) == ""
        assert pliki_rozmowy.linie(p.wejscie)[0] == "Pliki z tej wiadomości: b.csv, plik.xlsx"
        w = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "plik.xlsx"})[0]
        assert "zrobiłeś Ty" not in w and "Pensje" not in w
    # Kolega w tym samym wątku na kanale: to plik z tej rozmowy, bez danych, z których powstał, i bez dawnej nazwy.
    watek = replace(WATEK, rozmowa="C1")
    swoj = _tabela(zlecenie, "Grafik", gdzie=kanal, miejsce=watek)
    p = przysylka(tmp_path, ("inny.xlsx", swoj, "teraz"), gdzie=replace(bob, prywatna=False), miejsce=watek)
    d = przepisy.dopisek(p)
    assert "człowiek przysłał: inny.xlsx." in d and "z tej rozmowy, odesłana bez zmian" in d and "Grafik" not in d


def test_ta_sama_zawartosc_z_tej_i_z_innej_rozmowy_to_praca_z_tej(zlecenie, tmp_path):
    swoj = _tabela(zlecenie)
    zrob, praca = zlecenie(miejsce=replace(WATEK, rozmowa="D7", watek="3.3"))
    zrob("plik_czytaj")  # drugie zlecenie oddaje tę samą zawartość gdzie indziej
    (praca.katalog_wynikow() / "x.xlsx").write_bytes(swoj)
    przepisy.po_kroku(praca, "plik_zmien", {"nazwa": "x.xlsx"}, {})
    for miejsce in (WATEK, replace(WATEK, rozmowa="D7", watek="3.3")):
        d = przepisy.dopisek(przysylka(tmp_path, ("x.xlsx", swoj, "teraz"), miejsce=miejsce))
        assert "z tej rozmowy, odesłana bez zmian" in d


def test_okno_aplikacji_odroznia_te_rozmowe_od_innej(baza):  # noqa: F811
    def okno(id_, *pliki, tekst="popraw"):
        for nazwa, tresc in pliki:
            pliki_zlecen.zapisz(id_, nazwa, tresc)
        p = narzedzia.otworz(
            Gdzie("wlasciciel", prywatna=True),
            kto="wlasciciel",
            aplikacja=id_,
            wejscie=pliki_zlecen.wejscie(id_, tekst),
        )[1]
        pliki_oddane.dolacz(p)
        return p

    p = okno("a1")
    narzedzia.wywolaj(p, "xlsx_utworz", {"nazwa": "Ceny", "arkusze": [{"nazwa": "A", "kolumny": ["x"], "wiersze": []}]})
    swoj = p.pliki[0].read_bytes()
    d = przepisy.dopisek(okno("a1", ("Ceny.xlsx", swoj), ("b.csv", CUDZE)))
    assert "człowiek przysłał: Ceny.xlsx, b.csv." in d and "z tej rozmowy, odesłana bez zmian" in d
    d = przepisy.dopisek(okno("a2", ("Ceny.xlsx", swoj), ("b.csv", CUDZE)))
    assert "człowiek przysłał: Ceny.xlsx, b.csv." in d and "z innej rozmowy z tą osobą" in d
    # Zapis sprzed tej wersji nie mówi, z której rozmowy okna jest plik, więc Kamil też tego nie twierdzi.
    kroki = p.katalog_wynikow() / przepisy.FOLDER / przepisy.KROKI
    kroki.write_text(kroki.read_text().replace('"aplikacja": "a1", ', ""))
    d = przepisy.dopisek(okno("a3", ("Ceny.xlsx", swoj)))
    assert (
        "Twoja dawna praca, przysłana teraz bez zmian" in d
        and "rozmow" not in d.split("bez zmian")[0].split("praca")[1]
    )
