"""„Mój Chrome”: Kamil pracuje w przeglądarce człowieka tylko na jego prośbę, w swoich kartach i jednym połączeniem.

Udawana przeglądarka to serwer WebSocket z poleceniami DevTools. Prawdziwą (osobny, tymczasowy profil i lokalna strona)
sprawdza ostatni test, gdy podano OPENKAMIL_WLASNA_NA_ZYWO.
"""

import contextlib
import http.server
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest
from websockets.sync.server import serve

from openkamil.pamiec import Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wlasna, wybor
from openkamil.przegladarka.okno import STAN_STRONY, BladPrzegladarki
from openkamil.przegladarka.przegladarki import GLOWNA
from tests.test_przegladarka import wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture (czyści ustawienia i bazę)
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import otworz, zlecenie

CHROME = wlasna.program("moj-chrome")
PROSBA = "zrób to w moim Chrome, tam jestem zalogowany"


class Chrome:
    """Przeglądarka człowieka: dwie jego karty, licznik okienek o zgodę i spis poleceń."""

    def __init__(self, katalog: Path):
        self.katalog = katalog
        self.karty = {
            "bank": {"type": "page", "title": "Mój bank", "url": "https://bank.example/"},
            "poczta": {"type": "page", "title": "Skrzynka", "url": "https://poczta.example/"},
        }
        self.pytania = 0
        self.zgoda = True
        self.zwloka = 0.0
        self.polecenia: list[tuple[str, dict]] = []
        self.widoczna = "visible"
        self.sesje: dict[str, str] = {}
        self.polaczenia: list = []
        self.serwer = serve(self._obsluga, "127.0.0.1", 0, process_request=self._pytanie)
        threading.Thread(target=self.serwer.serve_forever, daemon=True).start()
        katalog.mkdir(parents=True, exist_ok=True)
        port = self.serwer.socket.getsockname()[1]
        (katalog / "DevToolsActivePort").write_text(f"{port}\n/devtools/browser/abc")

    def _pytanie(self, polaczenie, zadanie):
        assert zadanie.path == "/devtools/browser/abc"
        self.pytania += 1
        time.sleep(self.zwloka)
        return None if self.zgoda else polaczenie.respond(403, "nie")

    def _obsluga(self, ws):
        self.polaczenia.append(ws)
        with contextlib.suppress(Exception):
            for tekst in ws:
                m = json.loads(tekst)
                karta = self.sesje.get(m.get("sessionId", ""), "")
                self.polecenia.append((m["method"], {**m["params"], **({"karta": karta} if karta else {})}))
                ws.send(json.dumps({"id": m["id"], "result": self._wynik(m["method"], m["params"], karta)}))

    def _wynik(self, metoda, a, karta):
        if metoda == "Target.getTargets":
            return {"targetInfos": [{"targetId": k, **v} for k, v in self.karty.items()]}
        if metoda == "Target.createTarget":
            id_ = f"kamil{len(self.karty)}"
            self.karty[id_] = {"type": "page", "title": "", "url": a["url"]}
            return {"targetId": id_}
        if metoda == "Target.attachToTarget":
            id_ = f"s{len(self.sesje)}"
            self.sesje[id_] = a["targetId"]
            return {"sessionId": id_}
        if metoda == "Page.close":
            del self.karty[karta]
            return {}
        if metoda == "Page.navigate":
            self.karty[karta]["url"] = a["url"]
            return {}
        if metoda == "Runtime.evaluate":
            if a["expression"] == STAN_STRONY:
                return {"result": {"value": ["complete", self.karty[karta]["url"]]}}
            if a["expression"] == "document.visibilityState":
                return {"result": {"value": self.widoczna}}
            strona = {"tytul": "Strona", "adres": self.karty[karta]["url"], "tekst": "treść", "elementy": []}
            return {"result": {"value": strona}}
        return {}

    def metody(self):
        return [m for m, _ in self.polecenia]


@pytest.fixture
def chrome(monkeypatch, tmp_path, okna):  # noqa: ARG001 - okna: przeglądarki Kamila to atrapy
    c = Chrome(tmp_path / "chrome-czlowieka")
    atrapa = npz._nowe_okno
    monkeypatch.setattr(wlasna.Program, "katalog", lambda _: c.katalog)
    monkeypatch.setattr(wlasna.Program, "jest", lambda x: x.id == CHROME.id)
    monkeypatch.setattr(wlasna, "ZGODA_S", 5)
    monkeypatch.setattr(
        npz, "_nowe_okno", lambda id_: wlasna.WlasnaPrzegladarka(CHROME) if id_ == CHROME.id else atrapa(id_)
    )
    yield c
    if b := npz._inne.get(CHROME.id):
        b.zamknij()
    c.serwer.shutdown()


def wybierz(p, prosba=PROSBA, nazwa="Mój Chrome", **a):
    return wywolaj(p, "przegladarki_wybierz", nazwa=nazwa, prosba_czlowieka=prosba, **a)


# --- kiedy wolno ------------------------------------------------------------------------------------------------------
def test_bez_prosby_czlowieka_nie_ma_nawet_pytania_o_zgode(chrome, okna):
    p = zlecenie(slowa=("sprawdź fakturę w systemie", "nie używaj mojego chrome"))
    for prosba in (None, "", "sprawdź fakturę w systemie", "zrób to w moim Chrome", "używaj mojego chrome"):
        tekst, blad = wybierz(p, prosba)
        assert blad and "prosba_czlowieka" in tekst and "zapytaj" in tekst
    assert otworz(p, przegladarka="Mój Chrome")[1]  # boczne wejście: też nie
    assert chrome.pytania == 0 and chrome.polecenia == []
    assert not otworz(p)[1] and list(okna) == [GLOWNA]  # „Mój Chrome” nie robi z jednej przeglądarki kilku


def test_tylko_wlasciciel_i_nie_w_stalym_zadaniu(chrome):
    obcy = zlecenie(gdzie=Gdzie("kolega", "slack:T1", autor="UKOLEGA"), slowa=(PROSBA,))
    rutyna = zlecenie(slowa=(PROSBA,))
    rutyna.rutyna = 7
    for p in (obcy, rutyna):
        tekst, blad = wybierz(p)
        assert blad and "nie ma przeglądarki" in tekst
        assert "Mój Chrome" not in wywolaj(p, "przegladarki_lista")[0]
    assert chrome.pytania == 0


def test_lista_mowi_o_niej_wlascicielowi(chrome):  # noqa: ARG001
    tekst, blad = wywolaj(zlecenie(), "przegladarki_lista")
    assert not blad and "„Mój Chrome”" in tekst and "na prośbę człowieka" in tekst and "Jest jedna" in tekst


# --- praca ------------------------------------------------------------------------------------------------------------
def test_pracuje_w_swoim_oknie_i_nie_widzi_kart_czlowieka(chrome, okna):
    p = zlecenie(slowa=(PROSBA,))
    tekst, blad = wybierz(p)
    assert not blad and "na kontach człowieka" in tekst and "tej rozmowy" in tekst
    tekst, blad = otworz(p, "https://sklep.example/zamowienia")
    assert not blad and tekst.startswith("Przeglądarka: „Mój Chrome”") and okna == {}
    tekst, _ = wywolaj(p, "przegladarka_karty")
    assert "sklep.example" in tekst and "bank" not in tekst and "Skrzynka" not in tekst
    nowa = next(a for m, a in chrome.polecenia if m == "Target.createTarget")
    assert nowa["newWindow"] and nowa["background"]
    ruszone = {a["targetId"] for m, a in chrome.polecenia if m in ("Target.attachToTarget", "Target.activateTarget")}
    assert not ruszone & {"bank", "poczta"}
    assert "Browser.setDownloadBehavior" not in chrome.metody() and "Browser.close" not in chrome.metody()
    assert chrome.pytania == 1  # wiele poleceń, jedna zgoda

    b = npz.okno(CHROME.id)
    with pytest.raises(BladPrzegladarki, match="karta człowieka"):
        b.js("bank", "odczyt", znacznik="x", maks=1)


def test_okienko_strony_kamil_widzi_i_odpowiada_a_kart_czlowieka_nie_slucha(chrome):
    p = zlecenie(slowa=(PROSBA,))
    wybierz(p)
    otworz(p, "https://sklep.example/zamowienia")
    b = npz.okno(CHROME.id)
    sesja = next(s for s, k in chrome.sesje.items() if k == b.aktywna)

    def okienko(sesja, typ, tekst):
        d = {"type": typ, "message": tekst, "url": "https://sklep.example/", "defaultPrompt": ""}
        m = {"method": "Page.javascriptDialogOpening", "sessionId": sesja, "params": d}
        chrome.polaczenia[-1].send(json.dumps(m))
        time.sleep(0.05)

    okienko("obca", "confirm", "Przelać 5000 zł?")
    okienko(sesja, "alert", "Zapisano zmiany")
    tekst, blad = wywolaj(p, "przegladarka_odczyt")
    assert not blad and "„Zapisano zmiany”" in tekst and "Przelać" not in tekst, tekst
    okienko(sesja, "confirm", "Pokazać też zakończone?")
    tekst, blad = wywolaj(p, "przegladarka_odczyt")
    assert not blad and "„Pokazać też zakończone?”" in tekst and "[2] przycisk „Anuluj”" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=2)
    assert not blad, tekst
    odpowiedzi = [a for m, a in chrome.polecenia if m == "Page.handleJavaScriptDialog"]
    assert [(a["accept"], a["karta"]) for a in odpowiedzi] == [(True, b.aktywna), (False, b.aktywna)]
    assert set(chrome.sesje.values()) == {b.aktywna} and chrome.pytania == 1


def test_karta_otwarta_z_karty_kamila_jest_jego(chrome):
    p = zlecenie(slowa=(PROSBA,))
    wybierz(p)
    otworz(p, "https://sklep.example/")
    moja = npz.okno(CHROME.id).aktywna
    chrome.karty["nowa"] = {"type": "page", "title": "Regulamin", "url": "https://sklep.example/r", "openerId": moja}
    chrome.karty["obca"] = {"type": "page", "title": "Zdjęcia", "url": "https://x.example/", "openerId": "bank"}
    tekst, _ = wywolaj(p, "przegladarka_karty")
    assert "Regulamin" in tekst and "Zdjęcia" not in tekst


def test_nowa_karta_i_zamykanie_tylko_swoich(chrome):
    p = zlecenie(slowa=(PROSBA,))
    wybierz(p)
    otworz(p, "https://sklep.example/zamowienia")
    tekst, blad = otworz(p, "https://sklep.example/faktury", nowa_karta=True)
    assert not blad and "w nowej karcie" in tekst, tekst
    nowe = [a for m, a in chrome.polecenia if m == "Target.createTarget"]
    assert len(nowe) == 2 and all(a["newWindow"] and a["background"] for a in nowe)  # nie w oknie człowieka
    for zostaje in ("zamowienia", "To była ostatnia"):
        tekst, blad = wywolaj(p, "przegladarka_zamknij_karte")
        assert not blad and zostaje in tekst and "bank" not in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_zamknij_karte")
    assert blad and "nie ma czego zamykać" in tekst
    assert list(chrome.karty) == ["bank", "poczta"]
    with pytest.raises(BladPrzegladarki, match="karta człowieka"):
        npz.okno(CHROME.id).zamknij_karte("bank")
    assert list(chrome.karty) == ["bank", "poczta"]


def test_okno_wychodzi_na_wierzch_tylko_gdy_karta_jest_schowana(chrome):
    p = zlecenie(slowa=(PROSBA,))
    wybierz(p)
    otworz(p)
    b = npz.okno(CHROME.id)
    b.przelacz(b.aktywna)
    assert "Target.activateTarget" not in chrome.metody()
    chrome.widoczna = "hidden"
    b.przelacz(b.aktywna)
    assert "Target.activateTarget" in chrome.metody()


def test_nastepna_wiadomosc_w_rozmowie_i_powrot_do_przegladarki_kamila(chrome, okna):
    wybierz(zlecenie(slowa=(PROSBA,)))
    assert otworz(zlecenie(slowa=("a teraz drugie",)))[0].startswith("Przeglądarka: „Mój Chrome”")
    assert not otworz(zlecenie(gdzie=Gdzie("kolega", "slack:T1", autor="U2")))[1] and list(okna) == [GLOWNA]
    p = zlecenie()
    assert wybor.do_rutyny(p) == ""  # stałe zadanie z tej rozmowy pracuje u Kamila
    wywolaj(p, "przegladarki_wybierz", nazwa="Główna")
    assert "Mój Chrome" not in otworz(zlecenie())[0]


# --- zgoda i rozłączenie ----------------------------------------------------------------------------------------------
def test_odmowa_brak_odpowiedzi_i_wylaczone_sterowanie_mowia_co_dalej(chrome, monkeypatch):
    p = zlecenie(slowa=(PROSBA,))
    chrome.zgoda = False
    tekst, blad = wybierz(p)
    assert blad and "odmówił" in tekst and p.przegladarka is None

    chrome.zgoda, chrome.zwloka = True, 0.8
    monkeypatch.setattr(wlasna.WlasnaPrzegladarka.polacz, "__defaults__", (0.2,))
    tekst, blad = wybierz(p)
    assert blad and "Zezwalaj" in tekst and p.przegladarka is None

    chrome.serwer.shutdown()  # przeglądarka zamknięta, plik z portem został
    monkeypatch.setattr(wlasna.WlasnaPrzegladarka.polacz, "__defaults__", (15.0,))  # Windows: odmowa portu po ok. 2 s
    tekst, blad = wybierz(p)
    assert blad and "chrome://inspect/#remote-debugging" in tekst
    (chrome.katalog / "DevToolsActivePort").unlink()
    tekst, blad = wybierz(p)
    assert blad and "chrome://inspect/#remote-debugging" in tekst and "swojej przeglądarce" in tekst


def test_brak_prawa_do_pliku_na_macu(chrome, monkeypatch):  # noqa: ARG001
    def odmowa(*_a, **_k):
        raise PermissionError(1, "Operation not permitted")

    p = zlecenie(slowa=(PROSBA,))
    monkeypatch.setattr(Path, "read_text", odmowa)
    with pytest.raises(BladPrzegladarki, match="Pliki i foldery"):
        npz.okno(CHROME.id).polacz()
    assert p.przegladarka is None


def test_przerwany_dostep_nie_pyta_sam_o_nowa_zgode(chrome):
    p = zlecenie(slowa=(PROSBA,))
    wybierz(p)
    otworz(p)
    chrome.polaczenia[-1].close()  # człowiek kliknął „Anuluj” na pasku o sterowaniu
    for _ in range(2):
        tekst, blad = wywolaj(p, "przegladarka_odczyt")
        assert blad and "przegladarki_wybierz" in tekst
    assert chrome.pytania == 1
    assert not wybierz(p)[1] and chrome.pytania == 2
    assert "poczta.example.com" in wywolaj(p, "przegladarka_karty")[0]  # jego karta została


def test_po_bezczynnosci_dostep_sam_sie_konczy(chrome, monkeypatch):
    monkeypatch.setattr(wlasna, "BEZCZYNNOSC_S", 2)
    wybierz(zlecenie(slowa=(PROSBA,)))
    b = npz.okno(CHROME.id)
    for _ in range(6):  # razem dłużej niż limit, a każda przerwa dużo krótsza
        time.sleep(0.5)
        b.karty()  # używana: żyje
    assert b.dziala()
    koniec = time.monotonic() + 20
    while b.dziala() and time.monotonic() < koniec:
        time.sleep(0.05)
    assert not b.dziala() and list(chrome.karty) == ["bank", "poczta"]


def test_usuniecie_danych_i_przegladarek_nie_rusza_przegladarki_czlowieka(chrome):
    wybierz(zlecenie(slowa=(PROSBA,)))
    for nazwa, a in (("przegladarki_zmien", {"nowa_nazwa": "X"}), ("przegladarki_usun", {})):
        argumenty = {"nazwa": "Mój Chrome", **a}
        tekst, blad = wywolaj(zlecenie(), "narzedzia_wywolaj", nazwa=nazwa, argumenty=argumenty)
        assert blad and "własna przeglądarka człowieka" in tekst
    b = npz.okno(CHROME.id)
    npz.wyczysc_przegladarki()
    assert not b.dziala() and chrome.katalog.is_dir() and "Browser.close" not in chrome.metody()


# --- prawdziwa przeglądarka -------------------------------------------------------------------------------------------
STRONA = b"""<!doctype html><html lang="pl"><meta charset="utf-8"><title>Lokalna</title>
<input aria-label="Nazwa" id="n"><button onclick="document.title='Zapisano '+n.value">Zapisz</button>
<a href="/druga" target="_blank">Druga</a></html>"""


@pytest.mark.skipif(not os.environ.get("OPENKAMIL_WLASNA_NA_ZYWO"), reason="podaj ścieżkę programu przeglądarki")
def test_na_zywo(tmp_path, monkeypatch):
    class Lokalna(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(STRONA)

    www = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Lokalna)
    threading.Thread(target=www.serve_forever, daemon=True).start()
    adres = f"http://127.0.0.1:{www.server_port}/"
    profil = tmp_path / "profil"
    argv = [
        os.environ["OPENKAMIL_WLASNA_NA_ZYWO"],
        f"--user-data-dir={profil}",
        "--remote-debugging-port=0",
        "--no-first-run",
        "--headless=new",
        "--use-mock-keychain",
        adres + "karta-czlowieka",
    ]
    proces = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
    monkeypatch.setattr(wlasna.Program, "katalog", lambda _: profil)
    b = wlasna.WlasnaPrzegladarka(CHROME)
    try:
        koniec = time.monotonic() + 30
        while not (profil / "DevToolsActivePort").exists() and time.monotonic() < koniec:
            time.sleep(0.2)
        time.sleep(1)
        b.polacz(10)
        karta = b.karta()
        b.nawiguj(karta, adres)
        assert [k["adres"] for k in b.karty()] == [adres]
        d = b.js(karta, "odczyt", znacznik="z", maks=50)
        el = {e["nazwa"]: e["nr"] for e in d["elementy"]}
        for nazwa in ("Nazwa", "Zapisz"):
            e = b.js(karta, "cel", znacznik="z", nr=el[nazwa])
            b.mysz(karta, e["x"], e["y"])
            if nazwa == "Nazwa":
                b.wstaw(karta, "zażółć")
        assert b.js(karta, "stan")["tytul"] == "Zapisano zażółć"
        assert b.zrzut(karta).startswith(b"\x89PNG")
        e = b.js(karta, "cel", znacznik="z", nr=el["Druga"])
        b.mysz(karta, e["x"], e["y"])
        time.sleep(1)
        assert sorted(k["adres"] for k in b.karty()) == [adres, adres + "druga"]
        b.zamknij()
        assert proces.poll() is None  # przeglądarka człowieka działa dalej
        b.polacz(10)
        assert len(b.karty()) == 2
        b.nawiguj(karta, adres + "trzecia")
        assert b.historia(karta, -1) and b.js(karta, "stan")["adres"] == adres
        nowa = b.nowa_karta("about:blank")
        b.nawiguj(nowa, adres + "obok")
        b.zamknij_karte(nowa)
        b.zamknij_karte(karta)
        assert [k["adres"] for k in b.karty()] == [adres + "druga"]
        assert any("karta-czlowieka" in x["url"] for x in b.polecenie("Target.getTargets")["targetInfos"])
    finally:
        b.zamknij()
        proces.terminate()
        proces.wait(10)
        www.shutdown()
