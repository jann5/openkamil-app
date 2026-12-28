"""Kamil sprawdza swoją pracę na kopii, a wpisy ludzi zostają co do jednego: przy próbie, przy każdej nowej wersji, przy
powrocie do starszej i przy nieudanym programie. Dotyczy wspólnych danych strony i programów z własną bazą albo plikami."""

import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from openkamil import dane_osoby, narzedzia
from openkamil.projekty import bramka, dane, narzedzia_wersji, rejestr, wersje, zapisy
from openkamil.przegladarka import narzedzia_przegladarki as npz
from tests.test_projekty_bramka import piaskownica, pytaj
from tests.test_projekty_narzedzia import HTML, Strona, dobrze, praca, srodowisko, strona, wolaj  # noqa: F401
from tests.test_przegladarka import nr

GOSCIE = {"goscie": {"dostep": "tablica", "pola": {"imie": "tekst"}}}


def projekt(nazwa="kawa"):
    return next(x for x in rejestr.wszystkie() if x.nazwa == nazwa)


def wpisz(x, imie, zbior="goscie"):
    return dane.dodaj(x.id, zbior, {"dostep": "tablica"}, {"imie": imie})["id"]


def imiona(x, zbior="goscie"):
    return sorted(w["dane"]["imie"] for w in dane.lista(x.id, zbior)["wpisy"])


# --- wspólne dane zwykłej strony --------------------------------------------------------------------------------------
def test_proba_ma_kopie_wpisow_a_nie_wpisy(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    strona(p, zbiory=GOSCIE)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    x = projekt()
    wpisz(x, "Ola"), wpisz(x, "Jan")
    zmiana = [{"stare": "Lista kaw", "nowe": "Spis kaw"}]
    dobrze(p, "kod_zmien", plik="projekty/kawa/index.html", zmiany=zmiana)
    t = dobrze(p, "projekt_uruchom", nazwa="kawa")
    assert "goscie: 2" in t and "prawdziwych wpisów to nie dotyka" in t
    proba = wersje.proba(x)
    assert b"Spis kaw" in pytaj(proba)[2] and b"Lista kaw" in pytaj(x)[2]  # ludzie mają dalej poprzednią
    for w in dane.lista(proba.id, "goscie")["wpisy"]:
        dane.usun(proba.id, "goscie", w["id"])
    wpisz(proba, "próbny")
    assert imiona(x) == ["Jan", "Ola"]
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    assert b"Spis kaw" in pytaj(x)[2] and imiona(x) == ["Jan", "Ola"]


def test_powrot_wygladu_zostawia_pozniejsze_wpisy(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    strona(p, zbiory=GOSCIE)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    x = projekt()
    wpisz(x, "Ola")
    dobrze(p, "kod_zmien", plik="projekty/kawa/index.html", zmiany=[{"stare": "Lista kaw", "nowe": "Spis kaw"}])
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    wpisz(x, "Jan")  # po zmianie
    lista = dobrze(p, "projekt_cofnij", nazwa="kawa")
    assert "goscie: 1" in lista
    t = dobrze(p, "projekt_cofnij", nazwa="kawa", kopia="poprzednia")
    assert "zostały wszystkie obecne (goscie: 2)" in t and not p.szkice
    assert b"Lista kaw" in pytaj(x)[2] and imiona(x) == ["Jan", "Ola"]
    assert "Lista kaw" in (x.sciezka / "index.html").read_text()  # dalej pracuje na tym, co mają ludzie
    dobrze(p, "projekt_cofnij", nazwa="kawa", kopia="poprzednia")  # „jednak wolę tamtą”
    assert b"Spis kaw" in pytaj(x)[2] and imiona(x) == ["Jan", "Ola"]


def test_usuniecie_wpisow_na_prosbe_i_powrot(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    strona(p, zbiory=GOSCIE)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    x = projekt()
    ola, _ = wpisz(x, "Ola"), wpisz(x, "Jan")
    t = dobrze(p, "projekt_wpisy", nazwa="kawa", zbior="goscie")
    assert f"[{ola}]" in t and "prawdziwe wpisy ludzi" in t
    a = {"nazwa": "kawa", "zbior": "goscie", "usun": ola}
    t, blad = wolaj(p, "projekt_wpisy", **a)
    (n,) = [n for n in narzedzia.NARZEDZIA if n.nazwa == "projekt_wpisy"]
    karta = n.podglad(p, dict(a))
    assert "Ola" in str(karta.tekst) and "Jan" not in str(karta.tekst)
    assert imiona(x) == ["Jan", "Ola"]  # dopóki człowiek nie zatwierdzi
    wynik = n.wykonaj(p, a)
    assert "przez 30 dni możesz to przywrócić" in wynik and imiona(x) == ["Jan"]
    kopia = wersje.lista_kopii(x)[0]["nazwa"]
    wpisz(x, "Ewa")
    wersje.cofnij_dane(x, kopia)
    assert imiona(x) == ["Jan", "Ola"]
    wersje.cofnij_dane(x, wersje.lista_kopii(x)[0]["nazwa"])  # także ten powrót da się cofnąć
    assert imiona(x) == ["Ewa", "Jan"]


# --- własny program ---------------------------------------------------------------------------------------------------
PODSTAWA = """
import http.server, json, os, sqlite3, urllib.parse
class A(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def oddaj(self, tresc, stan=200):
        b = tresc.encode(); self.send_response(stan); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.oddaj(strona())
    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
        zapisz(self.path, d); self.oddaj("ok")
def start(): http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), A).serve_forever()
"""
REZERWACJE = "".join(
    [
        PODSTAWA,
        """
b = sqlite3.connect("dane.db", check_same_thread=False, isolation_level=None)
b.execute("PRAGMA journal_mode=WAL")
b.execute("CREATE TABLE IF NOT EXISTS rezerwacje (id INTEGER PRIMARY KEY, kto TEXT, dzien TEXT)")
def strona(): return "WYGLAD-1 " + ", ".join(r[0] for r in b.execute("SELECT kto FROM rezerwacje"))
def zapisz(s, d):
    if s == "/usun": b.execute("DELETE FROM rezerwacje")
    else: b.execute("INSERT INTO rezerwacje (kto, dzien) VALUES (?, ?)", (d["kto"], d["dzien"]))
start()
""",
    ]
)
# Nowa kolumna i nazwa tabeli, stare wpisy przeniesione.
PRZENIESIONE = (
    REZERWACJE.replace("WYGLAD-1", "WYGLAD-2")
    .replace(
        "def strona()",
        """b.execute("CREATE TABLE IF NOT EXISTS terminy (id INTEGER PRIMARY KEY, osoba TEXT, dzien TEXT, telefon TEXT)")
if not b.execute("SELECT 1 FROM terminy").fetchone():
    b.execute("INSERT INTO terminy (id, osoba, dzien) SELECT id, kto, dzien FROM rezerwacje")
    b.execute("DROP TABLE rezerwacje"); b.execute("CREATE TABLE rezerwacje (id INTEGER PRIMARY KEY, kto TEXT, dzien TEXT)")
def strona()""",
    )
    .replace("SELECT kto FROM rezerwacje", "SELECT osoba FROM terminy")
)
OD_NOWA = REZERWACJE.replace("WYGLAD-1", "WYGLAD-3").replace("dane.db", "dane2.db")
KASUJE = REZERWACJE.replace("WYGLAD-1", "WYGLAD-4").replace(
    "CREATE TABLE IF NOT EXISTS rezerwacje", 'DROP TABLE IF EXISTS rezerwacje"); b.execute("CREATE TABLE rezerwacje'
)


@pytest.fixture
def aplikacja(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)

    def zrob(p, kod, nazwa="sala", **a):
        dobrze(p, "kod_zmien", plik=f"projekty/{nazwa}/s.py", tresc=kod)
        return wolaj(p, "projekt_uruchom", nazwa=nazwa, **a)

    return zrob


def kto(x):
    return pytaj(wersje.ludzi(x))[2].decode().split("</script>")[-1]


def dodaj(x, osoba, dzien="2027-01-04"):
    assert pytaj(x, "/dodaj", "POST", {"kto": osoba, "dzien": dzien})[0] == 200


@piaskownica
@pytest.mark.parametrize("prywatna", [True, False])
def test_program_z_baza_przez_dwie_zmiany(aplikacja, prywatna):
    p = praca(prywatna=prywatna)
    t, blad = aplikacja(p, REZERWACJE, start="python3 s.py")
    assert not blad, t
    x = projekt("sala")
    dodaj(wersje.proba(x), "próbny gość")
    dobrze(p, "projekt_pokaz", nazwa="sala")
    assert wersje.proba(x) is None and "próbny" not in kto(x)
    dodaj(x, "Anna Kowal"), dodaj(x, "Piotr Lis")

    t, blad = aplikacja(p, REZERWACJE.replace("WYGLAD-1", "WYGLAD-2"))  # zmiana 1
    assert not blad and "rezerwacje (dane.db): 2" in t, t
    proba = wersje.proba(x)
    assert "Anna Kowal" in pytaj(proba)[2].decode()
    pytaj(proba, "/usun", "POST", {})
    dodaj(proba, "próbny gość")
    assert kto(x) == "WYGLAD-1 Anna Kowal, Piotr Lis"
    dobrze(p, "projekt_pokaz", nazwa="sala")
    assert kto(x) == "WYGLAD-2 Anna Kowal, Piotr Lis"

    dodaj(x, "Ewa Bąk")
    t, blad = aplikacja(p, PRZENIESIONE)  # zmiana 2: inny układ danych, wpisy przeniesione
    assert not blad and "nie ma wszystkich" not in t, t
    dobrze(p, "projekt_pokaz", nazwa="sala")
    assert kto(x) == "WYGLAD-2 Anna Kowal, Piotr Lis, Ewa Bąk"


@piaskownica
@pytest.mark.parametrize(("zly", "czego"), [(OD_NOWA, "nie widzi w nim 2 wpisów"), (KASUJE, "Anna Kowal")])
def test_wersja_gubiaca_wpisy_nie_wyjdzie(aplikacja, zly, czego):
    p = praca()
    aplikacja(p, REZERWACJE, start="python3 s.py")
    dobrze(p, "projekt_pokaz", nazwa="sala")
    x = projekt("sala")
    dodaj(x, "Anna Kowal"), dodaj(x, "Piotr Lis")
    t, blad = aplikacja(p, zly)
    assert czego in t and "ALTER TABLE" in t, t  # próba mówi, czyich wpisów brakuje i co zrobić
    t, blad = wolaj(p, "projekt_pokaz", nazwa="sala")
    assert blad and czego in t, t
    assert kto(x) == "WYGLAD-1 Anna Kowal, Piotr Lis" and not wersje.zmieniany(x.id)


@piaskownica
def test_program_ktory_nie_wstaje_nic_nie_psuje(aplikacja):
    p = praca()
    aplikacja(p, REZERWACJE, start="python3 s.py")
    dobrze(p, "projekt_pokaz", nazwa="sala")
    x = projekt("sala")
    dodaj(x, "Anna Kowal")
    t, blad = aplikacja(p, "raise SystemExit('ups')")
    assert blad and "dalej poprzednią" in t, t
    assert wolaj(p, "projekt_pokaz", nazwa="sala")[1]
    assert kto(x) == "WYGLAD-1 Anna Kowal"


@piaskownica
def test_powrot_usuniecie_i_odzyskanie_programu(aplikacja):
    p = praca()
    aplikacja(p, REZERWACJE, start="python3 s.py")
    dobrze(p, "projekt_pokaz", nazwa="sala")
    x = projekt("sala")
    dodaj(x, "Anna Kowal"), dodaj(x, "Piotr Lis")
    aplikacja(p, REZERWACJE.replace("WYGLAD-1", "WYGLAD-2"))
    dobrze(p, "projekt_pokaz", nazwa="sala")
    dodaj(x, "Ewa Bąk")
    dobrze(p, "projekt_cofnij", nazwa="sala", kopia="poprzednia")
    assert kto(x) == "WYGLAD-1 Anna Kowal, Piotr Lis, Ewa Bąk"

    t = dobrze(p, "projekt_wpisy", nazwa="sala", zbior="rezerwacje")
    assert "[2]" in t and "Piotr Lis" in t
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "projekt_wpisy")
    n.wykonaj(p, {"nazwa": "sala", "zbior": "rezerwacje", "usun": "2"})
    assert kto(x) == "WYGLAD-1 Anna Kowal, Ewa Bąk"

    kopia = wersje.usun_wszystko(x)
    assert not x.sciezka.exists() and wersje.wydanie(x) is None
    wersje.cofnij_kod(x, kopia, z_danymi=True)
    assert kto(x) == "WYGLAD-1 Anna Kowal, Ewa Bąk" and (x.sciezka / "s.py").exists()


# Logowanie (skrót hasła), sesje, wpisy w JSON i wysłane pliki.
KONTA = (
    PODSTAWA
    + """
import base64, hashlib
os.makedirs("wyslane", exist_ok=True)
def czytaj():
    try: return json.load(open("konta.json"))
    except FileNotFoundError: return {"konta": {}, "wpisy": []}
def strona():
    d = czytaj(); return "WERSJA-1 " + ",".join(d["konta"]) + " " + ",".join(w["tekst"] for w in d["wpisy"]) + " " + ",".join(sorted(os.listdir("wyslane")))
def zapisz(s, d):
    b = czytaj()
    if s == "/konto": b["konta"][d["login"]] = {"skrot": hashlib.sha256(d["haslo"].encode()).hexdigest()}
    elif s == "/wpis": b["wpisy"].append({"id": len(b["wpisy"]) + 1, "tekst": d["tekst"], "kto": d["login"]})
    elif s == "/plik": open("wyslane/" + d["nazwa"], "wb").write(base64.b64decode(d["b64"]))
    elif s == "/czysc":
        b = {"konta": {}, "wpisy": []}
        for f in os.listdir("wyslane"): os.remove("wyslane/" + f)
    json.dump(b, open("konta.json", "w"))
start()
"""
)


@piaskownica
def test_program_z_logowaniem_i_plikami(aplikacja):
    p = praca()
    aplikacja(p, KONTA, nazwa="warsztat", start="python3 s.py")
    dobrze(p, "projekt_pokaz", nazwa="warsztat")
    x = projekt("warsztat")
    for login in ("ania", "piotr"):
        pytaj(x, "/konto", "POST", {"login": login, "haslo": f"tajne-{login}"})
        pytaj(x, "/wpis", "POST", {"login": login, "tekst": f"rower {login}"})
        pytaj(x, "/plik", "POST", {"nazwa": f"{login}.jpg", "b64": "/9j/4AAQSkZJRg=="})
    calosc = "WERSJA-1 ania,piotr rower ania,rower piotr ania.jpg,piotr.jpg"
    assert kto(x) == calosc
    skroty = json.loads((wersje.ludzi(x).sciezka / "konta.json").read_text())["konta"]
    for nr_ in (2, 3):
        t, blad = aplikacja(p, KONTA.replace("WERSJA-1", f"WERSJA-{nr_}"), nazwa="warsztat")
        assert not blad, t
        pytaj(wersje.proba(x), "/czysc", "POST", {})
        dobrze(p, "projekt_pokaz", nazwa="warsztat")
        assert kto(x) == calosc.replace("WERSJA-1", f"WERSJA-{nr_}")
    assert json.loads((wersje.ludzi(x).sciezka / "konta.json").read_text())["konta"] == skroty
    t = dobrze(p, "projekt_stan", nazwa="warsztat", zbior="wpisy")
    assert "rower ania" in t


@piaskownica
def test_ustawienia_programu_to_nie_wpisy(aplikacja):
    p = praca()
    dobrze(p, "kod_zmien", plik="projekty/sala/package.json", tresc='{"name": "sala", "scripts": {}}')
    t, blad = aplikacja(p, REZERWACJE, start="python3 s.py")
    assert not blad, t
    pierwsza = dobrze(p, "projekt_pokaz", nazwa="sala")
    x = projekt("sala")
    dodaj(x, "Anna Kowal")
    druga, _ = aplikacja(p, REZERWACJE.replace("WYGLAD-1", "WYGLAD-2"))
    for tekst in (
        t,
        pierwsza,
        druga,
        dobrze(p, "projekt_pokaz", nazwa="sala"),
        dobrze(p, "projekt_wpisy", nazwa="sala"),
    ):
        assert "projekt.json" not in tekst and "package.json" not in tekst, tekst
    assert "rezerwacje (dane.db): 1" in druga


def test_numer_wpisu_bez_krzyzyka(monkeypatch):
    """Wpis bez własnego klucza ma na liście numer „#3”; „usuń trzeci” przychodzi jako samo „3”."""
    zbior = SimpleNamespace(nazwa="zapisy.json", zrodlo=None, wpisy=lambda: [("#3", {"kto": "Ewa"}), ("#2", {})])
    x = SimpleNamespace(nazwa="zapisy")
    monkeypatch.setattr(narzedzia_wersji, "_do_usuniecia", lambda p, a: (x, zbior, ["3"]))
    monkeypatch.setattr(narzedzia_wersji, "_tytul", lambda x: "Zapisy")
    a = {"nazwa": "zapisy", "zbior": "zapisy.json", "usun": "3"}
    assert "Ewa" in narzedzia_wersji._podglad_wpisow(None, a).tekst
    assert a["usun"] == "#3"


# --- zapisy: rozpoznanie wpisów ---------------------------------------------------------------------------------------
def baza(k, nazwa, *polecenia):
    b = sqlite3.connect(k / nazwa)
    for s in polecenia:
        b.execute(s)
    b.commit()
    b.close()


def spis(k):
    return zapisy.wczytaj(k, [(f.name, f.stat().st_size) for f in sorted(k.iterdir())])


def test_porownanie_widzi_strate_a_nie_zmiane_ukladu(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    osoby = "INSERT INTO osoby VALUES (1, 'Anna Kowal', '601 202 303'), (2, 'Piotr Lis', '700 800 900')"
    baza(a, "x.db", "CREATE TABLE osoby (id INTEGER, imie TEXT, tel TEXT)", osoby)
    # ten sam wpis w JSON, w innej tabeli i z telefonem bez spacji
    (b / "x.json").write_text(
        json.dumps([{"n": "Anna Kowal", "t": "601202303"}, {"n": "Piotr Lis", "t": "700800900", "nowe": 1}])
    )
    assert zapisy.porownaj(spis(a), spis(b)) == []
    (b / "x.json").write_text(json.dumps([{"n": "Anna Kowal", "t": "601202303"}]))
    (strata,) = zapisy.porownaj(spis(a), spis(b))
    assert "Piotr Lis" in strata and "Anna" not in strata


def test_wygasle_sesje_to_nie_strata(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    uklad = (
        "CREATE TABLE sesje (id TEXT)",
        "CREATE TABLE osoby (imie TEXT)",
        "INSERT INTO osoby VALUES ('Anna Kowal')",
    )
    baza(a, "x.db", *uklad, "INSERT INTO sesje VALUES ('abcdefgh12345678')")
    baza(b, "x.db", *uklad)
    assert zapisy.porownaj(spis(a), spis(b)) == []


# --- przeglądarka -----------------------------------------------------------------------------------------------------
@pytest.fixture
def okno(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    a = Strona([{"rola": "button", "nazwa": "Usuń wpis", "wysyla": True, "form": 1}])
    monkeypatch.setattr(npz, "_okno", a)
    return a


def test_na_prawdziwej_stronie_kamil_pyta_i_wie_gdzie_jest(okno, monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    proba = strona(p, zbiory=GOSCIE)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    x = projekt()
    wpisz(x, "Ola")
    okno.adres = okno.dokad = proba
    assert "To kopia do prób" in narzedzia.wywolaj(p, "przegladarka_odczyt", {})[0]
    okno.adres = okno.dokad = bramka.adres(x)
    t, _ = narzedzia.wywolaj(p, "przegladarka_odczyt", {})
    assert "prawdziwymi wpisami ludzi" in t
    t, blad = narzedzia.wywolaj(p, "przegladarka_kliknij", {"nr": nr(t, "Usuń wpis")})
    assert blad and "przegladarka_zatwierdz_klik" in t and not okno.klikniete
    npz._zanim_zmieni(okno.adres), npz._zanim_zmieni(okno.adres)
    npz._zanim_zmieni(f"//{x.id}.localhost")  # okienko strony
    assert [k["wpisy"] for k in wersje.lista_kopii(x)] == [{"goscie": 1}]  # kilka kliknięć, jedna kopia
    npz._zanim_zmieni(proba)
    assert len(wersje.lista_kopii(x)) == 1


# --- „usuń moje dane” -------------------------------------------------------------------------------------------------
def test_usuniecie_danych_osoby_bierze_tez_kopie(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    strona(p, zbiory=GOSCIE)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    x = projekt()
    wpisz(x, "Ola")
    wersje.kopia(x, "próba")
    assert wersje.lista_kopii(x) and hasattr(dane_osoby, "_usun_pliki")
    wersje.zapomnij(x)
    assert wersje.lista_kopii(x) == [] and wersje.wydanie(x) is None and not dane.plik(x.id).exists()


def test_strona_html_bez_zmian(monkeypatch):
    """Pokazanie drugi raz tego samego nic nie podmienia i nie robi kopii."""
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    strona(p, tresc=HTML)
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    assert wersje.lista_kopii(projekt()) == []
