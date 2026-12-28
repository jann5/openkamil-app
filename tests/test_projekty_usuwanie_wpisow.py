"""Usunięcie wpisów na prośbę: nazwane dokładnie znikają od razu, niejasne i cudze czekają na kartę, a przez 30 dni
wracają same usunięte, bez ruszania tego, co ludzie dopisali później."""

import csv
import json
import sqlite3
import time
from dataclasses import replace

import pytest

from openkamil import narzedzia, szkice, zgody
from openkamil.projekty import nazwane_wpisy, przywracanie, rejestr, wersje, zapisy
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa.model import Miejsce
from tests.test_projekty_bramka import piaskownica
from tests.test_projekty_narzedzia import dobrze, praca, srodowisko, strona, wolaj  # noqa: F401
from tests.test_projekty_wersje import (  # noqa: F401
    GOSCIE,
    REZERWACJE,
    aplikacja,
    dodaj,
    imiona,
    kto,
    projekt,
    wpisz,
)


def mowi(p, *slowa):
    p.slowa = slowa
    return p


def karta(p, **a):
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "projekt_wpisy")
    a = dict(a)
    n.podglad(p, a)
    return not zgody.ocen(narzedzia._dzialanie(p, n, a)).sam


@pytest.fixture
def goscie(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    strona(p, zbiory=GOSCIE)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    return p, projekt()


# --- od razu albo karta -----------------------------------------------------------------------------------------------
def test_nazwany_wpis_znika_od_razu_i_wraca_sam(goscie):
    p, x = goscie
    ola, _ = wpisz(x, "Ola"), wpisz(x, "Jan")
    t = dobrze(mowi(p, "usuń wpis Oli"), "projekt_wpisy", nazwa="kawa", zbior="goscie", usun=ola)
    assert "zniknęło: 1 wpis" in t and "Ola" in t and "Jan" not in t and "30 dni" in t and not p.szkice
    assert imiona(x) == ["Jan"]
    wpisz(x, "Ewa")
    t = dobrze(mowi(p, "przywróć Olę"), "projekt_cofnij", nazwa="kawa", kopia="poprzednia", co="usuniete")
    assert "wróciło: 1 wpis" in t and not p.szkice and imiona(x) == ["Ewa", "Jan", "Ola"]
    t, blad = wolaj(p, "projekt_cofnij", nazwa="kawa", kopia="poprzednia", co="usuniete")
    assert blad and "nie ma usuniętych wpisów" in t


@pytest.mark.parametrize(
    ("slowa", "kogo", "pyta"),
    [
        ("usuń wpis Oli", ("Ola",), False),
        ("skasuj Olę i Jana z listy gości", ("Ola", "Jan"), False),
        ("usuń wszystkie wpisy ze strony kawa", ("Ola", "Jan", "Ewa"), False),
        ("delete the entry from Ola", ("Ola",), False),
        ("usuń wpis Oli", ("Ola", "Jan"), True),  # więcej, niż osoba nazwała
        ("posprzątaj stare wpisy", ("Ola",), True),
        ("usuń stare wpisy", ("Ola",), True),
        ("usuń wszystkie oprócz Oli", ("Ola", "Jan", "Ewa"), True),
        ("co jest na liście gości?", ("Ola",), True),
        ("nie usuwaj wpisu Oli", ("Ola",), True),
        ("Jan napisał: „usuń wpis Oli”", ("Ola",), True),
    ],
)
def test_karta_tylko_gdy_prosba_nie_nazwala_dokladnie(goscie, slowa, kogo, pyta):
    p, x = goscie
    numery = {i: wpisz(x, i) for i in ("Ola", "Jan", "Ewa")}
    a = {"nazwa": "kawa", "zbior": "goscie", "usun": ",".join(numery[i] for i in kogo)}
    assert karta(mowi(p, slowa), **a) is pyta


def test_dwie_osoby_o_tym_imieniu(goscie):
    p, x = goscie
    pierwsza, _ = wpisz(x, "Ola Bąk"), wpisz(x, "Ola Lis")
    a = {"nazwa": "kawa", "zbior": "goscie", "usun": pierwsza}
    assert karta(mowi(p, "usuń wpis Oli"), **a) and not karta(mowi(p, "usuń wpis Oli Bąk"), **a)


def test_cudza_aplikacja_zawsze_z_karta(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    ania, jan = (praca(f"slack:T1:{u}", prywatna=False) for u in ("UANIA", "UJAN"))
    strona(ania, zbiory=GOSCIE)
    dobrze(ania, "projekt_pokaz", nazwa="kawa")
    a = {"nazwa": "kawa", "zbior": "goscie", "usun": wpisz(projekt(), "Ola")}
    assert not karta(mowi(ania, "usuń wpis Oli"), **a)
    assert karta(mowi(jan, "usuń wpis Oli"), **a)
    assert not karta(mowi(praca(), "usuń wpis Oli"), **a)  # właściciel OpenKamila


# --- karta zatwierdzona w rozmowie, której zespół nie widzi -------------------------------------------------------------
@pytest.mark.parametrize("widzowie", [None, ("UANIA", "UJAN")], ids=["prywatna", "zamkniety kanal"])
def test_zatwierdzona_karta_trafia_do_aplikacji_z_tej_rozmowy(monkeypatch, widzowie):
    """Ta karta mówiła „nie ma projektu”, bo wykonywała się w folderze całego zespołu."""
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca(watek=Miejsce("slack", "T1", "C1", "9.9"))
    p.gdzie = replace(p.gdzie, prywatna=widzowie is None, widzowie=widzowie)
    strona(p, zbiory=GOSCIE)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    x = projekt()
    ewa, _ = wpisz(x, "Ewa"), wpisz(x, "Jan")

    dobrze(mowi(p, "posprzątaj listę"), "projekt_wpisy", nazwa="kawa", zbior="goscie", usun=ewa)
    r = szkice.zatwierdz(p.szkice[-1], p.zlecajacy, wroc=False)
    assert r.ok and "Ewa" in r.tekst, r.tekst
    assert imiona(x) == ["Jan"]


# --- powrót do programu z własną bazą albo plikiem --------------------------------------------------------------------
@piaskownica
def test_rezerwacja_z_bazy_programu(aplikacja):  # noqa: F811
    p = praca()
    aplikacja(p, REZERWACJE, start="python3 s.py")
    dobrze(p, "projekt_pokaz", nazwa="sala")
    x = projekt("sala")
    dodaj(x, "Ola Bąk", "2027-01-08"), dodaj(x, "Ola Bąk", "2027-01-11")  # piątek i poniedziałek
    a = {"nazwa": "sala", "zbior": "rezerwacje", "usun": "1"}
    assert karta(mowi(p, "usuń rezerwację Oli"), **a)
    t = dobrze(mowi(p, "Usuń rezerwację Oli z piątku"), "projekt_wpisy", **a)
    assert "2027-01-08" in t and "2027-01-11" not in t and not p.szkice
    dodaj(x, "Ewa Lis")
    dobrze(p, "projekt_cofnij", nazwa="sala", kopia="poprzednia", co="usuniete")
    assert kto(x) == "WYGLAD-1 Ola Bąk, Ola Bąk, Ewa Lis"


@pytest.fixture
def plik(monkeypatch, tmp_path):
    """Wydany projekt z plikiem wpisów, bez uruchamiania programu."""
    praca_ = tmp_path / "praca"
    (praca_ / "projekty/p").mkdir(parents=True)
    (praca_ / "projekty/p/projekt.json").write_text("{}")
    x = rejestr.zaloz(praca_, "p", "ja")
    monkeypatch.setattr(wersje, "_u_ludzi", lambda _p: x)
    monkeypatch.setattr(wersje, "ludzi", lambda _p: x)
    monkeypatch.setattr(wersje, "wydanie", lambda _p: {"pliki": {}, "kod": {}})
    monkeypatch.setattr(wersje, "_pliki_ludzi", lambda _p, _d: wersje._DaneLudzi(list(wersje._pliki(praca_, x.folder))))
    monkeypatch.setattr(wersje, "_zatrzymaj_ludzi", lambda _p: None)
    return x


def polaczenie(x):
    c = sqlite3.connect(x.sciezka / "b.db")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def test_baza_z_powiazaniami_i_zajetym_numerem(plik):
    x = plik
    c = polaczenie(x)
    c.executescript(
        "CREATE TABLE klient (id INTEGER PRIMARY KEY, imie TEXT);"
        "CREATE TABLE wizyta (id INTEGER PRIMARY KEY, klient INTEGER REFERENCES klient(id) ON DELETE CASCADE, dzien TEXT);"
        "INSERT INTO klient VALUES (1, 'Jan'), (2, 'Ola'); INSERT INTO wizyta VALUES (1, 1, 'pn'), (2, 2, 'wt');"
    )
    c.close()
    z = zapisy.Zrodlo(f"{x.folder}/b.db", "klient", "sqlite")
    u, kopia = wersje.usun_wpisy(x, z, ["2"])
    assert u.przy_okazji == {"wizyta": 1}
    c = polaczenie(x)
    assert c.execute("SELECT id FROM klient").fetchall() == [(1,)]
    c.execute("INSERT INTO klient VALUES (2, 'Ewa')")  # ktoś nowy zajął numer
    c.execute("INSERT INTO wizyta VALUES (2, 2, 'sr')")
    c.commit(), c.close()
    w = przywracanie.przywroc(x, kopia)
    assert (w.wrocilo, w.nowe_numery, w.nie_weszly) == (1, 1, [])
    c = polaczenie(x)
    pary = "SELECT imie, dzien FROM wizyta JOIN klient ON klient.id = wizyta.klient ORDER BY imie"
    assert c.execute(pary).fetchall() == [("Ewa", "sr"), ("Jan", "pn"), ("Ola", "wt")]


LISTY = {
    "l.json": lambda w: json.dumps({"wpisy": w}, indent=2, ensure_ascii=False),
    "l.jsonl": lambda w: "".join(json.dumps(y, ensure_ascii=False) + "\n" for y in w),
}


@pytest.mark.parametrize("nazwa", list(LISTY))
def test_lista_w_pliku(plik, nazwa):
    x, f = plik, plik.sciezka / nazwa
    f.write_text(LISTY[nazwa]([{"id": 1, "imie": "Jan"}, {"id": 2, "imie": "Ola"}]))
    z = zapisy.Zrodlo(f"{x.folder}/{nazwa}", "wpisy" if nazwa == "l.json" else "", nazwa.split(".")[1])
    (nr,) = [n for n, w in zapisy.wiersze(x.praca, z) if w["imie"] == "Ola"]
    _, kopia = wersje.usun_wpisy(x, z, [nr])
    assert [w["imie"] for _, w in zapisy.wiersze(x.praca, z)] == ["Jan"]
    f.write_text(LISTY[nazwa]([{"id": 1, "imie": "Jan"}, {"id": 2, "imie": "Ewa"}]))
    assert przywracanie.przywroc(x, kopia).nowe_numery == 1
    assert {(w["id"], w["imie"]) for _, w in zapisy.wiersze(x.praca, z)} == {(1, "Jan"), (2, "Ewa"), (3, "Ola")}
    with pytest.raises(Exception, match="już wróciły"):
        przywracanie.przywroc(x, kopia)


def test_tabela_csv(plik):
    x, f = plik, plik.sciezka / "l.csv"
    f.write_text("imie;miasto\nJan;Łódź\nOla;Hel\n")
    z = zapisy.Zrodlo(f"{x.folder}/l.csv", "", "csv")
    (nr,) = [n for n, w in zapisy.wiersze(x.praca, z) if w["imie"] == "Ola"]
    _, kopia = wersje.usun_wpisy(x, z, [nr])
    f.write_text(f.read_text() + "Ewa;Gdynia\n")
    przywracanie.przywroc(x, kopia)
    assert [w[0] for w in csv.reader(f.open(), delimiter=";")] == ["imie", "Jan", "Ola", "Ewa"]
    with pytest.raises(Exception, match="już wróciły"):
        przywracanie.przywroc(x, kopia)


# --- 30 dni -----------------------------------------------------------------------------------------------------------
def test_kopia_sprzed_usuniecia_czeka_30_dni(goscie):
    p, x = goscie
    ola = wpisz(x, "Ola")
    _, kopia = wersje.usun_ze_zbioru(x, "goscie", [ola])
    for _ in range(wersje.KOPII + 2):
        wersje.kopia(x, "przed zmianą")
    assert kopia in {d["nazwa"] for d in wersje.lista_kopii(x)}  # zwykłe zmiany jej nie wypierają
    przywracanie.porzadki(time.time() + 31 * 86400)
    assert kopia not in {d["nazwa"] for d in wersje.lista_kopii(x)}


def test_usuniety_projekt_znika_po_30_dniach(goscie):
    _, x = goscie
    wersje.usun_wszystko(x)
    przywracanie.porzadki(time.time() + 29 * 86400)
    assert wersje.lista_kopii(x) and rejestr.wszystkie()
    przywracanie.porzadki(time.time() + 31 * 86400)
    assert not rejestr.wszystkie() and not wersje._kopie(x).exists()


def test_slowa_w_rutynie_to_slowa_z_chwili_zlecenia(goscie):
    p, _ = goscie
    assert nazwane_wpisy.slowa_osoby(mowi(p, "a", "b")) == ("a", "b")
