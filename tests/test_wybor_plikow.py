"""Do rozmowy idzie tylko plik, który Kamil wskazał jako wynik. Zbędny zostaje u niego, a potrzebny nie ginie."""

from __future__ import annotations

import shutil
import threading
import time
import zipfile
from pathlib import Path

import pytest

from openkamil import (
    narzedzia,
    pliki_oddane,
    pliki_rozmowy,
    pliki_zlecen,
    pytania,
    rozmowy_aplikacji,
    slad_pracy,
    wybor_plikow,
)
from openkamil import wykonawca as wyk
from openkamil.config import ustawienia
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.sterowanie import Sterowanie
from openkamil.wybor_plikow import Wybor

from .test_dawne_rozmowy import baza  # noqa: F401
from .test_kolejka_trwala import czekaj_az
from .test_rutyny import swiat  # noqa: F401
from .test_rutyny_cicho import kamil as rozmowa  # noqa: F401  (prawdziwa droga wiadomości: kolejka, obsługa, kanał)
from .test_slad_pracy import Usluga

BEZ_ZMIAN = "<bez_zmian/>"
PYTANIE = "Powstały pliki, których jeszcze nie ma w odpowiedzi"
OLA, JAN = "U_OLA", "U_JAN"
MIEJSCA = {
    "slack": Miejsce("slack", "T1", "D1", "1.1"),
    "teams": Miejsce("teams", "T1", "D1", "1.1"),
    "telegram": Miejsce("telegram", "B1", "D1", "1.1"),
    "discord": Miejsce("discord", "S1", "D1", "1.1"),
    "aplikacja": None,
}
wszedzie = pytest.mark.parametrize("kanal", list(MIEJSCA))


@pytest.fixture
def kamil(baza, monkeypatch, tmp_path):  # noqa: F811, ARG001
    """Zlecenie na niby: `praca(p, prompt)` gra model w każdej turze; `.tury` to polecenia, które dostał."""
    for k in ("pliki", pliki_zlecen.KATALOG, slad_pracy.KATALOG):
        shutil.rmtree(ustawienia().katalog_danych / k, ignore_errors=True)
    narzedzia.ustaw_adres("http://127.0.0.1:1")
    monkeypatch.setattr(wyk.uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(wyk, "potrzebny_przeglad", lambda *a: False)
    monkeypatch.setattr(wyk.pamiec_wyciaganie, "warto", lambda *a: False)
    monkeypatch.setattr(wyk, "odnowa_limitu", lambda *a: None)

    def zlec(praca, kanal="slack", kto=OLA, sesja="s1", **kw):
        def przebieg(ad, acct, req, dostawca):  # noqa: ARG001
            zlec.tury.append(req.prompt)
            w = praca(narzedzia._praca(req.mcp_token), req.prompt)
            return w if isinstance(w, wyk.Przebieg) else wyk.Przebieg([w], uzyl=True, sesja=sesja)

        zlec.tury = []
        monkeypatch.setattr(wyk, "_przebieg", przebieg)
        m = MIEJSCA[kanal]
        kw = {"miejsce": m, "kto": f"{m.kanal}:{m.zespol}:{kto}"} | kw if m else {"aplikacja": "a1"} | kw
        w = wyk.wykonaj_tekst("zrób to", usluga=Usluga(tmp_path / "k"), katalog_pracy=tmp_path / "p", **kw)
        if m is not None:  # tak jak rozmowa/obsluga.py po wysłaniu
            pliki_oddane.oddane(m, w.pliki, kto)
        elif w.pliki:
            wiadomosc = {"kto": "kamil", "tekst": w.tekst, "pliki": [pliki_zlecen.opis(f) for f in w.pliki]}
            zlec.okno.append(wiadomosc)
            dane = {"id": "a1", "tytul": "Praca", "msgs": list(zlec.okno)}
            rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaApi(id="a1", dane=dane)])
        return w

    zlec.okno = []
    yield zlec
    narzedzia.ustaw_adres(None)


def powstaje(p, nazwa: str, tresc: str = "tresc") -> Path:
    f = p.katalog_wynikow() / nazwa
    f.write_text(tresc, encoding="utf-8")
    narzedzia._oddaj(p, f)
    return f


def wybierz(p, *pliki: str, **a) -> str:
    wynik, blad = narzedzia.wywolaj(p, "plik_wyslij", {"pliki": list(pliki), "powod": "wynik"} | a)
    assert not blad, wynik
    return wynik


def nazwy(w) -> list[str]:
    return sorted(f.name for f in w.pliki)


def decyduje(odpowiedz: str, zrobione: tuple[str, ...], wskazane: tuple[str, ...]):
    """Model robi pliki i kończy odpowiedzią. Dopiero zapytany decyduje, które z nich są dla człowieka."""

    def praca(p, prompt):
        if PYTANIE in prompt:
            assert all(n in prompt for n in zrobione)
            wybierz(p, *wskazane)
            return BEZ_ZMIAN
        for n in zrobione:
            powstaje(p, n, n)
        return odpowiedz

    return praca


# --- w obie strony ----------------------------------------------------------------------------------------------------
@wszedzie
@pytest.mark.parametrize(
    ("odpowiedz", "zrobione"),
    [
        ("Strona działa: https://kawiarnia.example", ("strona.zip", "index.html")),
        ("Wpisałem 40 wierszy do arkusza: https://arkusze.example/1", ("import.csv",)),
        ("Automatyzacja włączona, rusza co poniedziałek.", ("scenariusz.json", "test.py")),
        ("Post wisi na profilu: https://profil.example/9", ("post.png", "post.psd")),
        ("Dokument poprawiony w usłudze, zmieniłem punkt 4.", ("umowa.docx",)),
    ],
)
def test_material_roboczy_zostaje_u_kamila(kamil, kanal, odpowiedz, zrobione):
    w = kamil(decyduje(odpowiedz, zrobione, ()), kanal)
    assert w.ok and w.pliki == () and w.tekst == odpowiedz  # pytanie zadaliśmy Kamilowi, człowiek nic o nim nie wie
    assert len(kamil.tury) == 2


@wszedzie
@pytest.mark.parametrize(
    "plik",
    ["raport.pdf", "koszty.xlsx", "umowa.docx", "plakat.png", "spot.mp4", "lektor.mp3", "zdjecia.zip", "dane.json"],
)
def test_wynik_ktory_jest_plikiem_dochodzi(kamil, kanal, plik):
    w = kamil(decyduje("Gotowe.", (plik, "proba.txt"), (plik,)), kanal)
    assert nazwy(w) == [plik] and w.tekst == "Gotowe." and len(kamil.tury) == 2


def test_wybor_w_trakcie_pracy_nie_kosztuje_dodatkowej_tury(kamil):
    def praca(p, _):
        powstaje(p, "raport.pdf")
        powstaje(p, "wykres.png")
        assert "Zostaje u Ciebie: wykres.png" in wybierz(p, "raport.pdf")
        return "Raport gotowy."

    assert nazwy(kamil(praca)) == ["raport.pdf"] and len(kamil.tury) == 1
    kamil(lambda p, _: "Jest 15:00.")
    assert len(kamil.tury) == 1, "bez plików nie ma o co pytać"


def test_nowa_wersja_po_decyzji_ze_nic_nie_idzie_pyta_jeszcze_raz(kamil):
    def praca(p, prompt):
        if PYTANIE in prompt:
            wybierz(p, "raport.pdf")
            return BEZ_ZMIAN
        powstaje(p, "raport.pdf", "szkic")
        wybierz(p)
        powstaje(p, "raport.pdf", "pełny")
        return "Raport gotowy."

    (raport,) = kamil(praca).pliki
    assert raport.read_text() == "pełny"


def test_pusta_lista_cofa_wskazane_ale_nie_liste_z_karty(kamil):
    def praca(p, _):
        powstaje(p, "stary.pdf")
        wybierz(p, "stary.pdf")
        narzedzia._zapisz_cala_liste(p, "1. Anna\n2. Jan")
        assert "Cofnięte: stary.pdf" in wybierz(p)
        return "Przygotowałem kartę."

    (lista,) = kamil(praca).pliki
    assert "Anna" in lista.read_text(encoding="utf-8")


def test_plik_od_narzedzia_nie_rozstrzyga_o_pozostalych(kamil):
    """Zrzut albo lista z karty idą same, ale raport zrobiony obok nadal czeka na decyzję."""

    def praca(p, prompt):
        if PYTANIE in prompt:
            assert "raport.pdf" in prompt and "zrzut.png" not in prompt
            wybierz(p, "raport.pdf")
            return BEZ_ZMIAN
        narzedzia._wskaz(p, powstaje(p, "zrzut.png"), "zrzut", samo=True)
        powstaje(p, "raport.pdf")
        return "Gotowe."

    assert nazwy(kamil(praca)) == ["raport.pdf", "zrzut.png"]


# --- gdy Kamil nie postanowi ------------------------------------------------------------------------------------------
def test_pytamy_najwyzej_dwa_razy_i_nic_nie_wychodzi_po_cichu(kamil):
    def uparty(p, prompt):
        if PYTANIE not in prompt:
            powstaje(p, "zrodla.zip")
            return "Strona działa: https://x.example"
        return BEZ_ZMIAN

    w = kamil(uparty)
    assert (
        w.pliki == () and len(kamil.tury) == 1 + wyk.MAX_PYTAN_O_PLIKI and w.tekst == "Strona działa: https://x.example"
    )

    def pozniej(p, prompt):
        assert "zrodla.zip" in prompt
        wybierz(p, "zrodla.zip")
        return "Proszę."

    assert nazwy(kamil(pozniej)) == ["zrodla.zip"]


@pytest.mark.parametrize("jak", ["bez sesji", "limit w dodatkowej turze"])
def test_gdy_nie_da_sie_zapytac_wynik_nie_ginie(kamil, jak):
    def praca(p, prompt):
        if PYTANIE in prompt:
            return wyk.Przebieg([], blad="rate_limit")
        powstaje(p, "raport.pdf")
        return "Raport gotowy."

    w = kamil(praca, sesja=None if jak == "bez sesji" else "s1")
    assert w.ok and w.tekst == "Raport gotowy." and nazwy(w) == ["raport.pdf"]


def test_zatrzymane_i_przerwane_oddaje_tylko_wskazane(kamil):
    st = Sterowanie()

    def zatrzymana(p, _):
        powstaje(p, "zrodla.zip")
        powstaje(p, "raport.pdf")
        wybierz(p, "raport.pdf")
        st.zatrzymaj()
        return "-"

    assert nazwy(kamil(zatrzymana, sterowanie=st)) == ["raport.pdf"] and len(kamil.tury) == 1

    def limit(p, _):
        powstaje(p, "polowa.xlsx")
        return wyk.Przebieg([], blad="rate_limit", uzyl=True)

    w = kamil(limit, sterowanie=Sterowanie(7))
    assert not w.ok and w.pliki == () and "polowa.xlsx" not in w.tekst

    def dokancza(p, prompt):
        assert "Do człowieka jeszcze nie wskazane: polowa.xlsx" in prompt
        wybierz(p, "polowa.xlsx")
        return "Całość."

    assert nazwy(kamil(dokancza, sterowanie=Sterowanie(7))) == ["polowa.xlsx"]


def test_ponowna_proba_pamieta_co_bylo_wskazane(kamil):
    def pada(p, _):
        powstaje(p, "zrodla.zip")
        powstaje(p, "raport.pdf")
        wybierz(p, "raport.pdf")
        raise RuntimeError("aplikacja padła")

    with pytest.raises(RuntimeError):
        kamil(pada, sterowanie=Sterowanie(7))

    def dokancza(_, prompt):
        assert "są już wskazane: raport.pdf" in prompt and "nie wskazane: zrodla.zip" in prompt
        return "Gotowe."

    assert nazwy(kamil(dokancza, sterowanie=Sterowanie(7))) == ["raport.pdf"] and len(kamil.tury) == 1


def test_z_pytaniami_do_osoby_nie_pytamy_a_po_odpowiedzi_kamil_wie_o_plikach(kamil, tmp_path):
    def pyta(p, _):
        powstaje(p, "szkic.docx")
        pytanie = {"pytanie": "Który wariant?", "opcje": ["A", "B"]}
        wynik, blad = narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": [pytanie]})
        assert not blad and "U Ciebie zostają: szkic.docx" in wynik and "wskaż go teraz" in wynik
        return "Mam pytanie."

    w = kamil(pyta)
    assert w.pytania and w.pliki == () and len(kamil.tury) == 1

    def dalej(p, prompt):
        assert "zostały u Ciebie: szkic.docx" in prompt
        wybierz(p, "szkic.docx")
        return "Umowa gotowa."

    wznow = pytania.Wznowienie("claude", "s1", tmp_path / "p")
    assert nazwy(kamil(dalej, wznowienie=wznow)) == ["szkic.docx"]


# --- ten sam plik drugi raz -------------------------------------------------------------------------------------------
@wszedzie
def test_bez_zmian_nie_idzie_drugi_raz_a_nowa_wersja_idzie(kamil, kanal):
    def raport(tresc, **a):
        def praca(p, _):
            powstaje(p, "raport.pdf", tresc)
            praca.wynik = wybierz(p, "raport.pdf", **a)
            return "Raport."

        return praca

    assert nazwy(kamil(raport("1"), kanal)) == ["raport.pdf"]
    drugi = raport("1")
    assert kamil(drugi, kanal).pliki == () and "ma to już w tej rozmowie" in drugi.wynik and len(kamil.tury) == 1
    assert nazwy(kamil(raport("1", ponow=True), kanal)) == ["raport.pdf"]
    assert nazwy(kamil(raport("2"), kanal)) == ["raport.pdf"]


def test_ta_sama_tresc_pod_inna_nazwa_i_w_innym_watku(kamil, monkeypatch):
    def plik(nazwa):
        def praca(p, _):
            powstaje(p, nazwa, "to samo")
            praca.wynik = wybierz(p, nazwa)
            return "Jest."

        return praca

    assert nazwy(kamil(plik("Oferta.pdf"))) == ["Oferta.pdf"]
    drugi = plik("Oferta (2).pdf")
    assert kamil(drugi).pliki == () and "jako „Oferta.pdf”" in drugi.wynik
    monkeypatch.setitem(MIEJSCA, "slack", Miejsce("slack", "T1", "C9", "9.9"))
    assert nazwy(kamil(plik("Oferta.pdf"))) == ["Oferta.pdf"], "w innym wątku człowiek go jeszcze nie ma"


def test_ten_sam_dokument_zapisany_ponownie_ma_ten_sam_odcisk(tmp_path):
    def paczka(nazwa, tresc, rok):
        with zipfile.ZipFile(tmp_path / nazwa, "w") as z:
            z.writestr(zipfile.ZipInfo("xl/arkusz.xml", (rok, 1, 1, 0, 0, 0)), tresc)
            z.writestr("docProps/core.xml", f"zapisano {rok}")
        return wybor_plikow.odcisk(tmp_path / nazwa)

    assert paczka("a.xlsx", "10", 2025) == paczka("b.xlsx", "10", 2026) != paczka("c.xlsx", "11", 2026)

    def pdf(nazwa, tresc, data):
        (tmp_path / nazwa).write_bytes(f"%PDF-1.7 {tresc} /CreationDate (D:{data}) /ID [<{data}> <{data}>]".encode())
        return wybor_plikow.odcisk(tmp_path / nazwa)

    assert (
        pdf("a.pdf", "faktura", "20251224") == pdf("b.pdf", "faktura", "20251225") != pdf("c.pdf", "nota", "20251225")
    )


# --- „wyślij mi ten plik” później ---------------------------------------------------------------------------------------
@wszedzie
def test_plik_ktory_zostal_mozna_dostac_pozniej(kamil, kanal):
    kamil(decyduje("Strona działa: https://x.example", ("strona.zip",), ()), kanal)
    kamil(lambda p, _: "Zmieniłem kolor.", kanal)  # po drodze zwykła wiadomość

    def prosba(p, prompt):
        assert "strona.zip" in prompt
        lista, blad = narzedzia.wywolaj(p, "plik_czytaj", {})
        assert "strona.zip" in str(lista) or blad
        wybierz(p, "strona.zip")
        return "Proszę, to źródła strony."

    w = kamil(prosba, kanal)
    assert nazwy(w) == ["strona.zip"] and w.pliki[0].read_text() == "strona.zip"


def test_plik_ktorego_wysylka_sie_nie_udala_mozna_wyslac_jeszcze_raz(kamil, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(pliki_oddane, "oddane", lambda *a: None)  # komunikator nie przyjął pliku
        assert nazwy(kamil(decyduje("Raport.", ("raport.pdf",), ("raport.pdf",)))) == ["raport.pdf"]

    def praca(p, _):
        wybierz(p, "raport.pdf")
        return "Wysyłam."

    assert nazwy(kamil(praca)) == ["raport.pdf"]
    assert nazwy(kamil(praca)) == []  # doszedł, więc drugi raz nie idzie


def test_o_pliku_ktory_zostal_wie_tylko_osoba_dla_ktorej_powstal(kamil, monkeypatch):
    monkeypatch.setitem(MIEJSCA, "slack", Miejsce("slack", "T1", "C1", "1.1"))
    kamil(decyduje("Podsumowanie w wątku.", ("pensje.xlsx",), ()))

    def cudza(p, prompt):
        assert "pensje.xlsx" not in prompt and not any("pensje" in f.name for k in p.katalogi() for f in k.iterdir())
        assert narzedzia.wywolaj(p, "plik_wyslij", {"plik": "pensje.xlsx"})[1]
        return "Nie mam takiego pliku."

    assert kamil(cudza, kto=JAN).pliki == ()


def test_lista_plikow_mowi_ze_czlowiek_go_nie_dostal(kamil):
    kamil(decyduje("Zrobione.", ("skrypt.py",), ()))

    def patrzy(p, _):
        patrzy.linie = "\n".join(pliki_rozmowy.linie(p.wejscie, p.dawne))
        return "Ok."

    kamil(patrzy)
    assert "skrypt.py" in patrzy.linie and "nie dostał" in patrzy.linie


# --- program w tle, pomocnicy -----------------------------------------------------------------------------------------
def test_strona_z_poprawkami_i_prosba_o_plik_od_wiadomosci_do_wyslania(rozmowa, monkeypatch):  # noqa: F811
    """Cała droga: cztery wiadomości w wątku, za każdym razem nowa paczka, a w rozmowie sam adres. Potem prośba."""
    doszly: list[list[str]] = []
    monkeypatch.setattr(
        rozmowa.kanal, "wyslij_pliki", lambda m, pliki, *a, **k: doszly.append([f.name for f in pliki]), raising=False
    )
    teksty = lambda: [t for _, t in rozmowa.kanal.wyslane]  # noqa: E731

    def napisz(n: int, tresc: str, praca) -> None:
        rozmowa.gra(praca)
        ile = len(teksty())
        z = Zdarzenie(
            "slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, f"1.{n}", autor="U_ANIA", tekst=tresc, prywatna=True
        )
        rozmowa.rozmowa.przyjmij(z)
        czekaj_az(lambda: len(teksty()) > ile)
        rozmowa.spokoj()

    def strona(n: int):
        def praca(p, prompt):
            if PYTANIE in prompt:
                wybierz(p)
                return BEZ_ZMIAN
            powstaje(p, "strona.zip", f"wersja {n}")
            return f"Strona działa: https://strona.example/{n}"

        return praca

    for n in range(1, 5):
        napisz(n, "zrób stronę i postaw ją" if n == 1 else "popraw nagłówek", strona(n))
    assert doszly == [] and teksty()[-1] == "Strona działa: https://strona.example/4"

    def wysyla(p, prompt):  # noqa: ARG001
        wybierz(p, "strona.zip")
        return "Wysyłam."

    napisz(5, "wyślij mi ten plik", wysyla)
    czekaj_az(lambda: doszly == [["strona.zip"]])
    ostatnia = pliki_oddane.z_komunikatorow()[("slack", "T1", "D1", "1.1")][0]
    assert ostatnia.sciezka.read_text() == "wersja 4"


@pytest.mark.parametrize("wskazane", [(), ("spot.mp4",)])
def test_o_pliku_z_programu_w_tle_tez_decyduje_kamil(kamil, tmp_path, wskazane):
    (film := tmp_path / "spot.mp4").write_bytes(b"film")

    def praca(p, prompt):
        if PYTANIE in prompt:
            assert "spot.mp4" in prompt
            wybierz(p, *wskazane)
            return BEZ_ZMIAN
        return "Film zmontowany."

    assert nazwy(kamil(praca, gotowe=(film,))) == list(wskazane)


def test_pomocnik_oddaje_plik_kamilowi_a_nie_czlowiekowi():
    p = narzedzia.Praca(Gdzie("slack:T1:U_OLA", "slack:T1", autor=OLA), kto="slack:T1:U_OLA", pomocnik=True)
    arkusze = [{"nazwa": "A", "kolumny": ["x"], "wiersze": [["1"]]}]
    wynik, blad = narzedzia.wywolaj(p, "xlsx_utworz", {"nazwa": "czesc", "arkusze": arkusze})
    tekst = wynik[0] if isinstance(wynik, tuple) else wynik
    assert not blad and "dostanie Kamil" in tekst and "plik_wyslij" not in tekst


# --- samo narzędzie ---------------------------------------------------------------------------------------------------
def test_narzedzie_bledy_mowia_co_dalej(kamil):
    def praca(p, _):
        powstaje(p, "a.pdf")
        wynik, blad = narzedzia.wywolaj(p, "plik_wyslij", {})
        assert blad and "pliki=[]" in wynik
        wynik = wybierz(p, "a.pdf", "nie-ma.pdf")
        assert "„a.pdf”" in wynik and "Nie dołączam: „nie-ma.pdf”" in wynik
        assert narzedzia.wywolaj(p, "plik_wyslij", {"pliki": ["x.pdf", "y.pdf"]})[1]
        return "Ok."

    assert nazwy(kamil(praca)) == ["a.pdf"]


def test_wybor():
    a, b = Path("a"), Path("b")
    w = Wybor()
    w.wskaz(a, samo=True)
    assert not w.postanowione
    w.wskaz(b, "raport")
    assert w.postanowione and wybor_plikow.opisane(w) == ["a", "b (raport)"]
    w.powstal()
    assert w.postanowione, "gdy coś już idzie, następny plik tylko się przypomina w wyniku narzędzia"
    assert w.cofnij([b, Path("c")]) == [b] and w.cofnij() == [a]
    w.powstal()
    assert not w.postanowione


def test_naraz_dwa_narzedzia_nie_gubia_plikow(kamil, monkeypatch):
    hex_ = narzedzia.secrets.token_hex
    monkeypatch.setattr(narzedzia.secrets, "token_hex", lambda n: time.sleep(0.05) or hex_(n))  # folder powstaje chwilę

    def praca(p, _):
        watki = [threading.Thread(target=powstaje, args=(p, f"{i}.txt")) for i in range(8)]
        [w.start() for w in watki]
        [w.join() for w in watki]
        wybierz(p, *(f"{i}.txt" for i in range(8)))
        return "Ok."

    assert len(kamil(praca).pliki) == 8
