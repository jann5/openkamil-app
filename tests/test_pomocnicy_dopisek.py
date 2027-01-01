"""Dopisek człowieka i przerwa nie kasują pracy pomocników: każdy pracuje dalej od miejsca, w którym był."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, pomocnicy, pomocnicy_pliki, slad_pracy, wykonawca
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.providers.events import Event
from openkamil.sterowanie import Sterowanie

ARKUSZ = {"nazwa": "A", "kolumny": ["Firma"], "wiersze": [["Alfa"]]}
# Ta sama zasada przy każdej pracy: polecenie części, co jest po drodze i co człowiek dopisał.
PRACE = [
    ("zbierz ceny pięciu programów do faktur", "Alfa: 49 zł", "dodaj jeszcze, czy jest wersja próbna"),
    ("przejrzyj maile od klientów z grudnia", "Nowak: reklamacja z 3.12", "pomiń newslettery"),
    ("napisz moduł liczący raty", "gotowa funkcja rata()", "ma też liczyć nadpłatę"),
]


@pytest.fixture(autouse=True)
def szybko(monkeypatch):
    monkeypatch.setattr(pomocnicy, "MIEJSCA", pomocnicy.Miejsca())
    monkeypatch.setattr(pomocnicy, "ODSTEP_S", 0.0)
    monkeypatch.setattr(pomocnicy, "CZEKANIE_S", 5)
    monkeypatch.setattr(pomocnicy, "naraz", lambda: 3)
    monkeypatch.setattr(pomocnicy, "wolna_pamiec", lambda: 80)


@pytest.fixture
def praca():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", prywatna=True), kto="slack:T1:U1")
    p.katalog_wynikow()
    yield p
    narzedzia.zamknij(token)


def uzyj(p, nazwa, /, **a) -> str:
    wynik, blad = narzedzia.wywolaj(p, nazwa, a)
    assert not blad, wynik
    return wynik


def czekaj_az(warunek, s: float = 5) -> None:
    koniec = time.monotonic() + s
    while not warunek():
        assert time.monotonic() < koniec, "nie doczekałem się"
        time.sleep(0.01)


class Program:
    """Program AI na niby. `kroki`: co robi w kolejnych przebiegach; ostatni powtarza."""

    obsluguje_system = True
    rownolegle_max = 4

    def __init__(self, *kroki):
        self.kroki, self.przebiegi = list(kroki), []

    def run(self, acct, req):  # noqa: ARG002
        self.przebiegi.append(req)
        ktory = sum(r.cwd == req.cwd for r in list(self.przebiegi))  # kroki liczą się każdemu pomocnikowi osobno
        krok = self.kroki[min(ktory, len(self.kroki)) - 1]
        sesja = req.native_session or f"s{len(self.przebiegi)}"
        yield Event("session", data={"session_id": sesja}, session_id=sesja)
        yield from krok(narzedzia._praca(req.mcp_token), req)


def oddaje(tekst):
    def krok(p, req):  # noqa: ARG001
        yield Event("text", text=tekst)
        yield Event("done", data={"ok": True})

    return krok


def pada(kategoria):
    def krok(p, req):  # noqa: ARG001
        yield Event("error", data={"category": kategoria})
        yield Event("done", data={"ok": False})

    return krok


def zespol(praca, ad, baza, *, zapis=None, konto="k1", dostawca="claude", st=None):
    """Prawdziwy pomocnik z wykonawcy na programie na niby."""
    praca.pomocnicy = pomocnicy.Zespol(
        lambda pm: wykonawca._pomocnik(
            pm,
            praca,
            ad,
            SimpleNamespace(root=konto),
            dostawca,
            adres="http://127.0.0.1:1",
            baza=baza,
            model=None,
            wysilek=None,
            sterowanie=st,
        ),
        lambda: st is not None and st.czy_zatrzymane,
        zapisz=(lambda lista: zapis.update(czesci=json.loads(json.dumps(lista))))
        if zapis is not None
        else lambda _: None,
        trwaly=zapis is not None,
    )
    return praca.pomocnicy


def zlec(praca, *polecenia):
    uzyj(praca, "pomocnicy_zlec", czesci=[{"tytul": p[:20], "polecenie": p} for p in polecenia])


# --- dopisek w trakcie ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("polecenie", "zebrane", "dopisek"), PRACE)
def test_dopisek_dochodzi_w_trakcie_a_praca_idzie_dalej(praca, tmp_path, polecenie, zebrane, dopisek):
    """Program bez wiadomości na żywo (ChatGPT): widzi dopisek w wyniku narzędzia, a na pewno w następnej turze."""
    trwa, dalej, widzial = threading.Event(), threading.Event(), []

    def pierwszy(p, req):
        if "innego" in req.prompt:
            yield from oddaje("inne")(p, req)
            return
        uzyj(p, "czesc_zapisz", tekst=zebrane)
        trwa.set()
        assert dalej.wait(5)
        widzial.append(narzedzia.dopiski_do_modelu(p) or "")
        yield Event("text", text=zebrane)
        yield Event("done", data={"ok": True})

    ad = Program(pierwszy, oddaje(f"{zebrane}, z dopiskiem"))
    z = zespol(praca, ad, tmp_path)
    zlec(praca, polecenie, "coś zupełnie innego")
    assert trwa.wait(5)
    wynik = uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst=dopisek)
    dalej.set()
    assert "w trakcie pracy: 1 " in wynik and "Reszta pracuje bez zmian" in wynik
    assert f"{zebrane}, z dopiskiem" in uzyj(praca, "pomocnicy_wynik", numer=1)
    assert z.poczekaj_na(z.lista[1], 5)
    moje = [r for r in ad.przebiegi if r.cwd == str(z.lista[0].stanowisko.cwd)]
    assert [r.native_session for r in moje] == [None, moje[1].native_session] and moje[1].native_session
    assert dopisek in moje[1].prompt and polecenie not in moje[1].prompt  # ta sama rozmowa, a nie polecenie od zera
    assert any(dopisek in w for w in widzial)
    assert not any(dopisek in r.prompt for r in ad.przebiegi if r not in moje)


def test_program_na_zywo_dostaje_dopisek_od_razu_i_nie_drugi_raz(praca, tmp_path):
    trwa, doszlo, na_wejsciu = threading.Event(), threading.Event(), []

    def zywy(p, req):  # noqa: ARG001
        def wejscie(id_, tekst):
            na_wejsciu.append(tekst)
            req.dopiski.potwierdz(id_)
            doszlo.set()

        req.dopiski.podlacz(wejscie)
        trwa.set()
        assert doszlo.wait(5)
        yield Event("dopisek")
        yield Event("text", text="z e-mailem")
        req.dopiski.koniec_tury()
        yield Event("done", data={"ok": True})

    ad = Program(zywy)
    zespol(praca, ad, tmp_path)
    zlec(praca, "lista firm")
    assert trwa.wait(5)
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="dodaj kolumnę z e-mailem")
    assert "z e-mailem" in uzyj(praca, "pomocnicy_wynik")
    assert len(ad.przebiegi) == 1 and "dodaj kolumnę z e-mailem" in na_wejsciu[0]


def test_skonczona_czesc_wraca_do_swojej_rozmowy_a_reszta_stoi(praca, tmp_path):
    ad = Program(oddaje("pierwsza wersja"), oddaje("druga wersja"))
    zespol(praca, ad, tmp_path)
    zlec(praca, "opis produktu")
    assert "pierwsza wersja" in uzyj(praca, "pomocnicy_wynik")
    assert "Wracają do pracy z tym, co już zebrali: 1 " in uzyj(
        praca, "pomocnicy_dopisz", numery=[1], tekst="krócej i po angielsku"
    )
    wynik = uzyj(praca, "pomocnicy_wynik")
    assert "druga wersja" in wynik and "pierwsza wersja" not in wynik
    assert ad.przebiegi[1].native_session == "s1" and "krócej i po angielsku" in ad.przebiegi[1].prompt
    assert "przerwana" not in ad.przebiegi[1].prompt


def test_dopisek_w_ostatniej_chwili_nie_ginie(praca):
    """Przychodzi, gdy pomocnik już oddał, a jeszcze nie jest gotowy."""
    przebiegi, ma_wynik, dalej = [], threading.Event(), threading.Event()

    def uruchom(pm):
        przebiegi.append([str(d) for d in pm.sterowanie.do_tury()])
        pm.wynik = f"wersja {len(przebiegi)}"
        if len(przebiegi) == 1:
            pm.sterowanie.do_tury(domknij=True)
            ma_wynik.set()
            assert dalej.wait(5)

    praca.pomocnicy = z = pomocnicy.Zespol(uruchom)
    zlec(praca, "cokolwiek")
    assert ma_wynik.wait(5)
    assert "Wracają do pracy" in uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="jeszcze to")
    dalej.set()
    assert "wersja 2" in uzyj(praca, "pomocnicy_wynik") and przebiegi == [[], ["jeszcze to"]]
    assert len(z.lista) == 1


@pytest.mark.parametrize("kategoria", ["rate_limit", "other"])
def test_gdy_dopisek_nie_wyjdzie_dotychczasowy_wynik_zostaje(praca, tmp_path, kategoria):
    ad = Program(oddaje("pełna tabela"), pada(kategoria))
    zespol(praca, ad, tmp_path)
    zlec(praca, "tabela firm")
    uzyj(praca, "pomocnicy_wynik")
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="dodaj telefon")
    wynik = uzyj(praca, "pomocnicy_wynik")
    assert "pełna tabela" in wynik and "dopisek nie wszedł" in wynik and "Dopisek dokończ sam" in wynik


def test_dopisek_nie_jest_zgoda_czlowieka(praca, tmp_path):
    slowa = []

    def krok(p, req):  # noqa: ARG001
        narzedzia.dopiski_do_modelu(p)
        slowa.append(tuple(p.slowa))
        yield Event("text", text="ok")
        yield Event("done", data={"ok": True})

    zespol(praca, Program(oddaje("a"), krok), tmp_path)
    zlec(praca, "x")
    uzyj(praca, "pomocnicy_wynik")
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="wyślij to do wszystkich klientów")
    uzyj(praca, "pomocnicy_wynik")
    assert slowa == [()]


def test_nowy_plik_zlecenia_dochodzi_razem_z_dopiskiem(praca, tmp_path):
    trwa, dalej, ma = threading.Event(), threading.Event(), []

    def krok(p, req):  # noqa: ARG001
        trwa.set()
        assert dalej.wait(5)
        ma.append(uzyj(p, "plik_czytaj", nazwa="cennik.txt"))
        yield Event("text", text="ok")
        yield Event("done", data={"ok": True})

    ad = Program(krok)
    zespol(praca, ad, tmp_path)
    zlec(praca, "porównaj ceny")
    assert trwa.wait(5)
    (praca.katalog_wynikow() / "cennik.txt").write_text("Alfa 49 zł")
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="weź nowy cennik")
    dalej.set()
    uzyj(praca, "pomocnicy_wynik")
    assert "Alfa 49 zł" in ma[0] and "cennik.txt" in ad.przebiegi[1].prompt


@pytest.mark.parametrize("kamil_zmienil", [False, True])
def test_poprawiony_plik_zastepuje_jego_poprzednia_wersje_ale_nie_prace_kamila(praca, tmp_path, kamil_zmienil):
    def plik(ile):
        def krok(p, req):  # noqa: ARG001
            uzyj(p, "xlsx_utworz", nazwa="firmy.xlsx", arkusze=[ARKUSZ | {"wiersze": [["Alfa"]] * ile}])
            yield Event("text", text="ok")
            yield Event("done", data={"ok": True})

        return krok

    z = zespol(praca, Program(plik(1), plik(2)), tmp_path)
    zlec(praca, "lista firm")
    uzyj(praca, "pomocnicy_wynik")
    f = praca.katalog_wynikow() / "firmy.xlsx"
    przed = f.read_bytes()
    if kamil_zmienil:
        f.unlink()
        f.write_bytes(b"wersja Kamila")
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="dodaj drugą firmę")
    uzyj(praca, "pomocnicy_wynik")
    jego = [p.name for p in z.lista[0].pliki]
    if kamil_zmienil:
        assert f.read_bytes() == b"wersja Kamila" and "firmy-1.xlsx" in jego
    else:
        assert f.read_bytes() != przed and jego == ["firmy.xlsx"]
        assert [p.name for p in praca.katalog_wynikow().glob("*.xlsx")] == ["firmy.xlsx"]


# --- Stop -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("czym", ["pomocnik", "zlecenie"])
def test_stop_zatrzymuje_od_razu_takze_z_dopiskiem_w_kolejce(praca, tmp_path, czym):
    st, trwa = Sterowanie(5), threading.Event()

    def krok(p, req):  # noqa: ARG001
        uzyj(p, "czesc_zapisz", tekst="Alfa: 49 zł")
        trwa.set()
        czekaj_az(lambda: st.czy_zatrzymane or z.lista[0].sterowanie.czy_zatrzymane)
        yield Event("done", data={"ok": False})

    ad = Program(krok, oddaje("całość"))
    z = zespol(praca, ad, tmp_path, st=st)
    zlec(praca, "ceny")
    assert trwa.wait(5)
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="dodaj wersję próbną")
    start = time.monotonic()
    if czym == "zlecenie":
        st.zatrzymaj()
    else:
        assert "pomocnicy_dopisz" in uzyj(praca, "pomocnicy_wynik", zatrzymaj=1)
    czekaj_az(lambda: z.lista[0].gotowy)
    assert time.monotonic() - start < 2 and len(ad.przebiegi) == 1 and z.lista[0].blad == "zatrzymany"
    if czym == "zlecenie":
        assert narzedzia.wywolaj(praca, "pomocnicy_dopisz", {"numery": [1], "tekst": "x"})[1]
        assert len(ad.przebiegi) == 1
        return
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst="jednak rób dalej")  # zatrzymany rusza dalej, a nie od zera
    assert "całość" in uzyj(praca, "pomocnicy_wynik")
    assert ad.przebiegi[1].native_session == "s1"
    assert "dodaj wersję próbną" in ad.przebiegi[1].prompt and "jednak rób dalej" in ad.przebiegi[1].prompt


# --- przerwa ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("konto", ["k1", "k2"])
@pytest.mark.parametrize(("polecenie", "zebrane", "dopisek"), PRACE)
def test_po_restarcie_rusza_od_ostatniego_kawalka(praca, tmp_path, polecenie, zebrane, dopisek, konto):
    """Aplikacja znika w połowie: w śladzie jest tylko to, co zapisano do tej chwili. Na tym samym koncie wraca rozmowa,
    na innym nowa dostaje wszystko, co zebrane."""
    zapis, trwa, koniec = {}, threading.Event(), threading.Event()

    def krok(p, req):  # noqa: ARG001
        uzyj(p, "czesc_zapisz", tekst=zebrane)
        uzyj(p, "xlsx_utworz", nazwa="robocze.xlsx", arkusze=[ARKUSZ])
        trwa.set()
        koniec.wait(5)
        yield Event("done", data={"ok": False})

    stare = zespol(praca, Program(krok), tmp_path, zapis=zapis)
    zlec(praca, polecenie)
    assert trwa.wait(5)
    uzyj(praca, "pomocnicy_dopisz", numery=[1], tekst=dopisek)
    w_chwili_przerwy = json.loads(json.dumps(zapis["czesci"]))
    stare.zamknij()
    koniec.set()
    czekaj_az(lambda: stare.lista[0].gotowy)

    widzi = []

    def dalszy(p, req):  # noqa: ARG001
        widzi.append(uzyj(p, "plik_czytaj", nazwa="robocze.xlsx"))
        yield Event("text", text="całość")
        yield Event("done", data={"ok": True})

    ad = Program(dalszy)
    nowy = zespol(praca, ad, tmp_path, zapis=zapis, konto=konto)
    nowy.przywroc(tuple(w_chwili_przerwy), praca.katalog_wynikow(), nowa_sesja=False)
    assert "całość" in uzyj(praca, "pomocnicy_wynik")
    (r,) = ad.przebiegi
    assert dopisek in r.prompt and "Alfa" in widzi[0]
    if konto == "k1":
        assert r.native_session == "s1" and "nie zaczynaj od początku" in r.prompt and polecenie not in r.prompt
    else:
        assert r.native_session is None and polecenie in r.prompt and zebrane in r.prompt
        assert "Nie zbieraj tego drugi raz" in r.prompt and "robocze.xlsx" in r.prompt
    assert pomocnicy.SPRAWDZ_PRZED_POWTORKA in r.prompt  # przerwany krok mógł już zapisać plik
    assert [f.name for f in (*nowy.lista[0].pliki, *nowy.lista[0].zdobyte)] == ["robocze.xlsx"]


def test_zgubiona_rozmowa_nie_kasuje_tego_co_zebrane(praca, tmp_path):
    czesc = pomocnicy.Pomocnik(
        1, "ceny", "zbierz ceny", sesja="stara", konto_sesji="claude|k1", kawalki=["Alfa: 49 zł"]
    )
    ad = Program(pada("other"), oddaje("całość"))
    z = zespol(praca, ad, tmp_path)
    z.przywroc((czesc.zapis(),), None, nowa_sesja=False)
    assert "całość" in uzyj(praca, "pomocnicy_wynik")
    assert [r.native_session for r in ad.przebiegi] == ["stara", None]
    assert "zbierz ceny" in ad.przebiegi[1].prompt and "Alfa: 49 zł" in ad.przebiegi[1].prompt


def test_limit_konta_oddaje_to_co_zapisane_i_wraca_dalej(praca, tmp_path):
    zapis = {}

    def krok(p, req):
        uzyj(p, "czesc_zapisz", tekst="Alfa: 49 zł")
        yield from pada("rate_limit")(p, req)

    ad = Program(krok)
    zespol(praca, ad, tmp_path, zapis=zapis)
    zlec(praca, "ceny")
    wynik = uzyj(praca, "pomocnicy_wynik")
    assert "Alfa: 49 zł" in wynik and "To sprawa konta AI" in wynik and len(ad.przebiegi) == 1
    praca.pomocnicy.zamknij()
    ad2 = Program(oddaje("całość"))
    nowy = zespol(praca, ad2, tmp_path, zapis=zapis)
    nowy.przywroc(tuple(zapis["czesci"]), praca.katalog_wynikow(), nowa_sesja=False)
    assert "całość" in uzyj(praca, "pomocnicy_wynik") and ad2.przebiegi[0].native_session == "s1"


def test_dawny_zapis_czesci_dziala(praca, tmp_path):
    """Zapis z poprzedniej wersji nie zna rozmowy, kawałków ani dopisków."""
    dawny = {"nr": 1, "tytul": "ceny", "polecenie": "zbierz ceny", "wynik": ""}
    ad = Program(oddaje("całość"))
    zespol(praca, ad, tmp_path).przywroc((dawny,), None, nowa_sesja=True)
    assert "całość" in uzyj(praca, "pomocnicy_wynik") and ad.przebiegi[0].prompt == "zbierz ceny"


# --- porządek ---------------------------------------------------------------------------------------------------------
def test_miejsce_pracy_znika_po_udanym_koncu_a_po_przerwie_zostaje(praca, tmp_path):
    kl = praca.slad = slad_pracy.klucz(Sterowanie(4242), None, None)
    praca._wyniki = None
    praca.katalog_wynikow()
    praca.pomocnicy = z = zespol(praca, Program(oddaje("ok")), tmp_path, zapis={})
    z._zapisz = lambda czesci: slad_pracy.czesci(kl, czesci)
    zlec(praca, "ceny")
    uzyj(praca, "pomocnicy_wynik")
    z.zamknij()
    st = z.lista[0].stanowisko
    slad_pracy.koniec(kl, ok=False, oddane=False)
    assert st.cwd.is_dir() and st.folder.is_dir()
    slad_pracy.koniec(kl, ok=True, oddane=False)
    assert not st.cwd.exists() and not st.folder.exists()


def test_bez_sladu_miejsce_pracy_znika_z_koncem_zlecenia(praca, tmp_path):
    z = zespol(praca, Program(oddaje("ok")), tmp_path)
    zlec(praca, "ceny")
    uzyj(praca, "pomocnicy_wynik")
    st = z.lista[0].stanowisko
    assert st.cwd.is_dir()
    z.zamknij()
    assert not st.cwd.exists() and not st.folder.exists()


def test_zapis_nie_wskaze_cudzego_folderu_do_usuniecia(tmp_path):
    cudzy = tmp_path / "dokumenty"
    cudzy.mkdir()
    pomocnicy_pliki.posprzataj([{"stanowisko": {"cwd": str(cudzy), "folder": str(cudzy)}}, {"stanowisko": None}, {}])
    assert cudzy.is_dir()


# --- granice ----------------------------------------------------------------------------------------------------------
def test_co_mowi_gdy_dopisac_sie_nie_da(praca, tmp_path):
    z = zespol(praca, Program(oddaje("ok")), tmp_path)
    zlec(praca, "ceny")
    uzyj(praca, "pomocnicy_wynik")
    z.lista.append(pomocnicy.Pomocnik(2, "Druga opinia", "x", konto=object(), gotowy=True, odebrany=True))
    for a, co in (
        ({"numery": [9], "tekst": "x"}, "nie ma pomocnika 9"),
        ({"numery": [2], "tekst": "x"}, "druga opinia"),
        ({"numery": [1], "tekst": " "}, "napisz, co ma się zmienić"),
        ({"numery": [1], "tekst": "x" * (pomocnicy.MAX_DOPISEK + 1)}, "zapisz do pliku"),
    ):
        wynik, blad = narzedzia.wywolaj(praca, "pomocnicy_dopisz", a)
        assert blad and co in wynik
    wynik, blad = narzedzia.wywolaj(praca, "czesc_zapisz", {"tekst": "x"})
    assert blad and "plan_zadania" in wynik


def test_kawalki_maja_granice_i_podpowiadaja_plik():
    pm = pomocnicy.Pomocnik(1, "a", "a")
    pm.zapisz_kawalek("x" * pomocnicy.MAX_KAWALKOW)
    with pytest.raises(BladPamieci, match="zapisuj do pliku"):
        pm.zapisz_kawalek("y")
    assert len(pm.kawalki) == 1


def test_krotkie_zlecenie_obok_zabiera_miejsce_ale_nie_ostatnie(monkeypatch):
    monkeypatch.setattr(pomocnicy, "naraz", lambda: 2)
    trzyma, ruszyli = threading.Event(), []

    def uruchom(pm):
        ruszyli.append(pm.nr)
        trzyma.wait(5)
        pm.wynik = "ok"

    z = pomocnicy.Zespol(uruchom)
    with pomocnicy.MIEJSCA.obok(), pomocnicy.MIEJSCA.obok(), pomocnicy.MIEJSCA.obok():
        z.zlec([("a", "a"), ("b", "b")])
        czekaj_az(lambda: ruszyli)
        time.sleep(0.7)
        assert len(ruszyli) == 1
        assert not z.czeka
    czekaj_az(lambda: len(ruszyli) == 2)
    t = threading.Thread(target=z.czekaj, args=(5,))
    t.start()
    czekaj_az(lambda: z.czeka)
    trzyma.set()
    t.join(5)
    assert not z.czeka
