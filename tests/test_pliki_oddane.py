"""Pliki, które Kamil oddał wcześniej: następne zlecenie w tej rozmowie ma je pod ręką, a z innych je pobierze."""

import os
import re
import shutil

import pytest

from openkamil import komputer, narzedzia, pliki_oddane, pliki_rozmowy, pliki_zlecen, przepisy, rozmowy_aplikacji
from openkamil.config import ustawienia
from openkamil.rozmowa.model import Miejsce
from tests.test_dawne_rozmowy import OLA, SZEF, aplikacja, baza, ola, szukaj, telegram, watek  # noqa: F401

mac = pytest.mark.skipif(not komputer.dostepny(), reason="piaskownica sandbox-exec jest tylko na macOS")


@pytest.fixture(autouse=True)
def czysto(baza):  # noqa: F811
    for k in ("pliki", pliki_zlecen.KATALOG):
        shutil.rmtree(ustawienia().katalog_danych / k, ignore_errors=True)
    yield
    for k in ("pliki", pliki_zlecen.KATALOG):
        shutil.rmtree(ustawienia().katalog_danych / k, ignore_errors=True)


def gotowy(folder, nazwa, tresc="1"):
    k = ustawienia().katalog_danych / "pliki" / folder
    k.mkdir(parents=True, exist_ok=True)
    (k / nazwa).write_text(tresc, encoding="utf-8")
    return k / nazwa


def w_oknie(id_, *odpowiedzi):
    """Rozmowa z okna: każda odpowiedź to pliki, które Kamil w niej oddał."""
    msgs = []
    for pliki in odpowiedzi:
        msgs += [{"kto": "ty", "tekst": "zrób to"}, {"kto": "kamil", "tekst": "gotowe", "pliki": [pliki_zlecen.opis(f) for f in pliki]}]  # fmt: skip
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaApi(id=id_, dane={"id": id_, "tytul": "Praca", "msgs": msgs})])


def oddaj(plik, rozmowa, nr, kto, kanal="telegram"):
    pliki_oddane.oddane(Miejsce(kanal, "B1", rozmowa, nr), (plik,), kto)


def pod_reka(p):
    pliki_oddane.dolacz(p)
    return narzedzia.pl.lista(p.katalogi())


def znak(tekst, nazwa):
    return re.search(rf"\[(p[0-9a-f]{{8}})\] „{re.escape(nazwa)}”", tekst).group(1)


@pytest.mark.parametrize("ta_sama_godzina", [False, True])
def test_nastepna_wiadomosc_w_oknie_ma_najnowsza_wersje(tmp_path, ta_sama_godzina):
    pliki = [gotowy("1", "ceny.csv", "stare"), gotowy("2", "ceny.csv", "nowe"), gotowy("2", "opis.txt")]
    if ta_sama_godzina:
        for f in pliki:
            os.utime(f, (1_800_000_000, 1_800_000_000))
    w_oknie("a1", pliki[:1], pliki[1:])
    p = aplikacja(aplikacja="a1")
    assert pod_reka(p) == ["ceny.csv", "opis.txt"]
    assert (p.dawne / "ceny.csv").read_text() == "nowe"
    assert "„ceny.csv”" in przepisy.dopisek(p)
    # To kopia: praca na niej nie rusza pliku, który człowiek już ma.
    (p.dawne / "ceny.csv").write_text("zepsute")
    assert (ustawienia().katalog_danych / "pliki/2/ceny.csv").read_text() == "nowe"
    assert pod_reka(aplikacja(aplikacja="a2")) == [] and pod_reka(aplikacja(aplikacja="")) == []


def test_wersja_kamila_nie_zaslania_pliku_od_czlowieka():
    pliki_zlecen.zapisz("a1", "ceny.csv", b"od czlowieka")
    w_oknie("a1", [gotowy("1", "ceny.csv", "z kolumna")])
    p = aplikacja(aplikacja="a1", wejscie=pliki_zlecen.wejscie("a1"))
    assert pod_reka(p) == ["ceny (2).csv", "ceny.csv"]
    assert narzedzia.pl.znajdz("ceny.csv", p.katalogi()).read_text() == "od czlowieka"
    assert "poprawioną oddaj jako „ceny.csv”" in przepisy.dopisek(p)
    # Katalog człowieka zostaje taki, jaki był, a ten sam plik nie kładzie się drugi raz.
    assert [f.name for f in pliki_zlecen.wejscie("a1").iterdir()] == ["ceny.csv"]
    assert pod_reka(p) == ["ceny (2).csv", "ceny.csv"]


def test_poprawka_wraca_pod_wlasciwa_nazwa():
    token, praca = narzedzia.otworz(aplikacja().gdzie, aplikacja="a1")
    narzedzia.wywolaj(
        praca,
        "xlsx_utworz",
        {"nazwa": "Ceny", "arkusze": [{"nazwa": "A", "kolumny": ["Towar"], "wiersze": [["Kostka"]]}]},
    )
    narzedzia.zamknij(token)
    pliki_zlecen.zapisz("a1", "Ceny.xlsx", b"wzor od czlowieka")
    w_oknie("a1", praca.pliki)
    token, druga = narzedzia.otworz(aplikacja().gdzie, aplikacja="a1", wejscie=pliki_zlecen.wejscie("a1"))
    pliki_oddane.dolacz(druga)
    w, blad = narzedzia.wywolaj(
        druga, "plik_zmien", {"nazwa": "Ceny (2).xlsx", "zmiany": [{"znajdz": "Kostka", "zamien": "Cegła"}]}
    )
    assert not blad, w
    assert [f.name for f in druga.pliki] == ["Ceny.xlsx"]
    folder = druga.dawne
    narzedzia.zamknij(token)
    assert not folder.exists()  # kopie znikają po zleceniu


@mac
def test_program_widzi_pliki_z_rozmowy():
    w_oknie("a1", [gotowy("1", "ceny.csv", "17")])
    p = aplikacja(aplikacja="a1")
    pliki_oddane.dolacz(p)
    w, blad = narzedzia.wywolaj(p, "kod_uruchom", {"kod": "print(open('zalaczniki/ceny.csv').read() * 2)"})
    assert not blad and "1717" in (w[0] if isinstance(w, tuple) else w)


def test_komunikator_watek_i_ostatnia_doba_prywatnie(monkeypatch):
    oddaj(gotowy("1", "grupa.csv"), "-5", "7", SZEF)
    oddaj(gotowy("2", "prywatny.csv"), SZEF, "8", SZEF)
    oddaj(gotowy("3", "oli.csv"), OLA, "9", OLA)
    assert pod_reka(telegram(rozmowa="-5", prywatna=False, nr="7")) == ["grupa.csv"]
    assert pod_reka(telegram(rozmowa="-5", prywatna=False, nr="70")) == []  # inny wątek grupy
    assert pod_reka(telegram(nr="80")) == ["prywatny.csv"]  # nowa wiadomość, nie odpowiedź
    monkeypatch.setattr(pliki_oddane, "PRYWATNIE_WSTECZ", -pliki_oddane.PRYWATNIE_WSTECZ)
    assert pod_reka(telegram(nr="80")) == [] and pod_reka(telegram(nr="8")) == ["prywatny.csv"]


def test_plik_z_innej_rozmowy_da_sie_znalezc_i_pobrac():
    w_oknie("a1", [gotowy("1", "ceny-paliw.csv", "paliwo\nbenzyna")])
    pliki_zlecen.zapisz("a1", "notatka.txt", b"od osoby")
    p = aplikacja(aplikacja="a2")
    t = szukaj(p, czego="ceny paliw")  # tych słów nie ma w rozmowie, są w nazwie pliku
    assert "zrobiłeś Ty" in t and "od osoby" in t and "pobierz" in t
    w = szukaj(p, pobierz=[znak(t, "ceny-paliw.csv"), "p00000000"])
    assert "„ceny-paliw.csv” jest w plikach zlecenia" in w and "Nie znam: p00000000" in w
    assert "benzyna" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "ceny-paliw.csv"})[0]
    # Znak z cudzego albo poprzedniego zlecenia nic nie daje.
    assert "Nie znam" in szukaj(aplikacja(), pobierz=[znak(t, "ceny-paliw.csv")])


def test_plik_usuniety_z_dysku():
    f = gotowy("1", "ceny.csv")
    w_oknie("a1", [f])
    p = aplikacja()
    z = znak(szukaj(p), "ceny.csv")
    f.unlink()
    assert "nie ma już na dysku" in szukaj(p, pobierz=[z])
    assert pod_reka(aplikacja(aplikacja="a1")) == []


def test_inna_osoba_widzi_tylko_pliki_o_ktore_prosila():
    w_oknie("a1", [gotowy("1", "TAJNE-okno.csv")])
    watek("-5", "3", (OLA, "Jaki rabat dla palet?"), ("kamil", "Palety 5 procent"), (SZEF, "a marża?"))
    watek(SZEF, "1", (SZEF, "rabat szefa"), ("kamil", "gotowe"))
    oddaj(gotowy("2", "TAJNE-marza.csv"), "-5", "3", SZEF)
    oddaj(gotowy("3", "TAJNE-szefa.csv"), SZEF, "1", SZEF)
    oddaj(gotowy("4", "palety.csv"), "-5", "3", OLA)
    t = szukaj(ola())
    assert "palety.csv" in t and "TAJNE" not in t
    # Na kanale widać pliki tego kanału i nic więcej; właściciel u siebie widzi wszystko.
    t = szukaj(telegram(rozmowa="-5", prywatna=False))
    assert "TAJNE-marza" in t and "szefa.csv" not in t and "okno" not in t
    t = szukaj(aplikacja())
    assert all(n in t for n in ("TAJNE-okno", "TAJNE-marza", "TAJNE-szefa", "palety"))


def test_zapis_nie_zatrzymuje_odpowiedzi(tmp_path):
    obcy = tmp_path / "obcy.csv"
    obcy.write_text("1")
    oddaj(obcy, SZEF, "1", SZEF)  # plik spoza folderów zleceń
    oddaj(ustawienia().katalog_danych / "pliki" / "brak" / "x.csv", SZEF, "1", SZEF)
    zepsuty = gotowy("1", "a.csv")
    oddaj(zepsuty, SZEF, "1", SZEF)
    (zepsuty.parent / pliki_oddane.FOLDER / pliki_oddane.ZAPIS).write_text("{")
    assert pliki_oddane.z_komunikatorow() == {}
    oddaj(zepsuty, SZEF, "1", SZEF)
    oddaj(gotowy("1", "b.csv"), SZEF, "1", SZEF)
    assert {f.sciezka.name for f in pliki_oddane.z_komunikatorow()[("telegram", "B1", SZEF, "1")]} == {
        "a.csv",
        "b.csv",
    }


# --- obok plików od człowieka: co przyszło teraz, a co Kamil oddał wcześniej ------------------------------------------
def w_aplikacji(id_, tekst):
    """Zlecenie tak, jak składa je okno: pliki człowieka z podziałem na wiadomości i wcześniejsze pliki Kamila."""
    p = aplikacja(aplikacja=id_, wejscie=pliki_zlecen.wejscie(id_, tekst, True))
    pliki_oddane.dolacz(p)
    return p


def test_nowy_plik_czlowieka_o_tej_samej_nazwie_wygrywa_z_plikiem_kamila():
    w_oknie("a1", [gotowy("1", "ceny.csv", "wersja kamila")])
    pliki_zlecen.zapisz("a1", "ceny.csv", b"od czlowieka")
    p = w_aplikacji("a1", "popraw ten")
    # Nazwa z rozmowy prowadzi do pliku człowieka: przy czytaniu, w programie i na liście.
    assert "od czlowieka" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "ceny.csv"})[0]
    assert "wersja kamila" in narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": "ceny (2).csv"})[0]
    linie = pliki_rozmowy.linie(p.wejscie, p.dawne)
    assert linie[0] == "Pliki z tej wiadomości: ceny.csv"
    assert re.fullmatch(
        r"Wcześniejsze pliki w rozmowie \(od najnowszego\): "
        r"ceny \(2\)\.csv \(w rozmowie: ceny\.csv, \d\d\.\d\d\.\d{4} \d\d:\d\d, od Kamil\)",
        linie[1],
    )
    assert narzedzia.wywolaj(p, "plik_czytaj", {})[0].splitlines() == linie  # i nie „Twoje gotowe pliki”
    assert pliki_rozmowy.podpisane(p.wejscie, p.dawne) == ["ceny (2).csv (z wcześniejszej wiadomości)", "ceny.csv"]
    d = przepisy.dopisek(p)
    assert "człowiek przysłał: ceny.csv." in d and "Wcześniej w tej rozmowie zrobiłeś Ty: „ceny (2).csv”" in d


def test_bez_nowego_pliku_poprawka_dotyczy_pliku_kamila():
    w_oknie("a1", [gotowy("1", "ceny.csv", "stare")], [gotowy("2", "opis.txt", "x")])
    p = w_aplikacji("a1", "popraw ten")
    assert p.wejscie is None
    linie = pliki_rozmowy.linie(p.wejscie, p.dawne)
    assert linie[0] == "Pliki z tej wiadomości: brak" and linie[1].count("od Kamil") == 2
    assert "które zrobiłeś Ty: „" in przepisy.dopisek(p)
    # Plik od człowieka z poprzedniej wiadomości też jest wcześniejszy, razem z plikami Kamila, od najnowszego.
    pliki_zlecen.zapisz("a1", "wzor.txt", b"w")
    w_aplikacji("a1", "zerknij")
    p = w_aplikacji("a1", "a teraz popraw")
    linie = pliki_rozmowy.linie(p.wejscie, p.dawne)
    assert linie[0] == "Pliki z tej wiadomości: brak"
    assert all(n in linie[1] for n in ("wzor.txt", "ceny.csv", "opis.txt"))


def test_odeslany_plik_kamila_nie_kladzie_sie_drugi_raz():
    w_oknie("a1", [gotowy("1", "ceny.csv", "wersja kamila")])
    pliki_zlecen.zapisz("a1", "ceny.csv", b"wersja kamila")
    p = w_aplikacji("a1", "tu jeszcze popraw")
    assert pliki_rozmowy.linie(p.wejscie, p.dawne) == ["Pliki z tej wiadomości: ceny.csv"]


def test_plik_pobrany_z_innej_rozmowy_nie_udaje_pliku_z_tej():
    w_oknie("a1", [gotowy("1", "ceny-paliw.csv", "paliwo")])
    w_oknie("a2", [gotowy("2", "opis.txt", "x")])
    p = w_aplikacji("a2", "weź ceny paliw")
    szukaj(p, pobierz=[znak(szukaj(p, czego="ceny paliw"), "ceny-paliw.csv")])
    linie = narzedzia.wywolaj(p, "plik_czytaj", {})[0].splitlines()
    assert "opis.txt" in linie[1] and "ceny-paliw" not in linie[1]
    assert linie[2] == "Pozostałe pliki zlecenia: ceny-paliw.csv"
