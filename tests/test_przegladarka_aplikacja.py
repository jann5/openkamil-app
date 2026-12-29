"""Przeglądarka Kamila w aplikacji OpenKamil, bez aplikacji: atrapa mostu (to samo API co desktop/przegladarka.js).

Sprawdza klienta mostu (klucz, karty, polecenia, błędy), wybór okna (aplikacja zamiast Chrome, gdy jest most),
włączenie także poza macOS (Windows z aplikacją) i to, co Kamil wie o oknie. Prawdziwe ukryte okno Electrona sprawdza
test_przegladarka_na_zywo.py.
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import config, narzedzia, uwaga
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.aplikacja import CzlowiekMaOkno, KanalAplikacji, OknoAplikacji
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import STAN_STRONY, BladPrzegladarki, Przegladarka

KLUCZ = "a" * 64
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
METODY = {"Runtime.evaluate", "Page.navigate", "Input.dispatchMouseEvent", "Input.insertText", "Input.dispatchKeyEvent",
          "Page.captureScreenshot"}  # fmt: skip


class Most(BaseHTTPRequestHandler):
    """Atrapa mostu aplikacji: karty w pamięci, polecenia zapisywane, ta sama lista poleceń co w przegladarka.js."""

    karty: dict[str, dict] = {}
    aktywna: str | None = None
    polecenia: list[dict] = []
    naglowki: list[dict] = []
    pokazane: list[dict] = []
    formularz = True  # czy na karcie jest formularz logowania (most sprawdza to na stronie)
    sejf: list[dict] = []  # wpisy sejfu bez haseł (most haseł nie oddaje)
    wpisane: list[dict] = []
    przejecia: dict[str, dict] = {}  # id -> {"id", "karta", "powod", "opis", "stan", "pokaz"}
    nieobecny = False
    uwagi: dict = {}
    zalogowane: list[dict] = []
    przegladarki: list[dict] = [{"id": "glowna", "nazwa": "Główna", "kolor": "niebieski"}]

    def log_message(self, *_):
        pass

    def _odpowiedz(self, kod: int, dane: dict) -> None:
        tresc = json.dumps(dane).encode()
        self.send_response(kod)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(tresc)))
        self.end_headers()
        self.wfile.write(tresc)

    def _obsluz(self, d: dict) -> None:
        Most.naglowki.append({k.lower(): v for k, v in self.headers.items()})
        if self.headers.get("x-klucz") != KLUCZ or self.headers.get("origin") is not None:
            return self._odpowiedz(403, {"blad": "brak dostępu"})
        trasa = f"{self.command} {self.path}"
        czeka = [p for p in Most.przejecia.values() if p["stan"] == "czeka"]
        czyje = [Most.karty.get(p["karta"], {}).get("przegladarka", "glowna") for p in czeka]
        # Jak w aplikacji: człowiek ma okno, karta zostaje; w innej przeglądarce Kamil dalej otwiera strony.
        if (czeka and trasa == "POST /przelacz") or (
            trasa == "POST /nowa" and d.get("przegladarka", "glowna") in czyje
        ):
            return self._odpowiedz(409, {"blad": "człowiek ma teraz to okno (captcha). Nie klikaj i nie pisz tam"})
        if trasa == "GET /karty":
            return self._odpowiedz(200, {"karty": list(Most.karty.values()), "aktywna": Most.aktywna})
        if trasa == "POST /nowa":
            k = f"k{len(Most.karty) + 1}"
            Most.karty[k] = {"id": k, "tytul": "", "adres": d.get("adres") or "about:blank"}
            Most.karty[k]["przegladarka"] = d.get("przegladarka", "glowna")
            Most.aktywna = k
            return self._odpowiedz(200, {"id": k})
        if trasa == "GET /przegladarki":
            return self._odpowiedz(200, {"przegladarki": Most.przegladarki})
        if trasa == "POST /przegladarki/dodaj":
            if d["nazwa"] in [w["nazwa"] for w in Most.przegladarki]:
                return self._odpowiedz(400, {"blad": f"przeglądarka „{d['nazwa']}” już jest"})
            w = {"id": f"{len(Most.przegladarki):032x}", "nazwa": d["nazwa"], "kolor": d.get("kolor") or "zielony"}
            Most.przegladarki = [*Most.przegladarki, w | ({"prywatna": True} if d.get("prywatna") else {})]
            return self._odpowiedz(200, Most.przegladarki[-1])
        if trasa == "POST /przegladarki/usun":
            Most.przegladarki = [w for w in Most.przegladarki if w["id"] != d["id"]]
            return self._odpowiedz(200, {"ok": True})
        if trasa == "POST /przelacz":
            if d.get("id") not in Most.karty:
                return self._odpowiedz(400, {"blad": "nie ma takiej karty"})
            Most.aktywna = d["id"]
            return self._odpowiedz(200, {"ok": True})
        if trasa == "POST /zamknij":
            Most.karty.clear()
            Most.aktywna = None
            return self._odpowiedz(200, {"ok": True})
        if trasa == "POST /pokaz":
            if d.get("logowanie") and not Most.formularz and not d.get("wymus"):
                return self._odpowiedz(200, {"ok": True, "pokazano": False, "formularz": False})
            Most.pokazane.append(d)
            return self._odpowiedz(
                200, {"ok": True, "pokazano": True, "formularz": Most.formularz if d.get("logowanie") else None}
            )
        if trasa == "POST /sejf":
            if d.get("karta") not in Most.karty:
                return self._odpowiedz(400, {"blad": "nie ma takiej karty"})
            return self._odpowiedz(200, {"strona": "example.com", "wpisy": Most.sejf})
        if trasa == "POST /sejf/strona":
            return self._odpowiedz(200, {"jest": d.get("strona") in {w["strona"] for w in Most.sejf}})
        if trasa == "POST /sejf/wpisz":
            if d.get("id") not in {w["id"] for w in Most.sejf}:
                return self._odpowiedz(400, {"blad": "nie ma takiego wpisu w sejfie"})
            Most.wpisane.append(d)
            return self._odpowiedz(200, {"ok": True, "zatwierdzono": "przycisk" if d.get("zatwierdz") else None})
        if trasa == "POST /przejecie":
            karta = d.get("karta") if d.get("karta") in Most.karty else Most.aktywna
            if d.get("powod") == "logowanie" and d.get("sprawdz") and not Most.formularz:
                return self._odpowiedz(200, {"id": None, "karta": karta, "pokazano": False, "formularz": False})
            stare = [p for p in Most.przejecia.values() if p["karta"] == karta and p["stan"] == "czeka"]
            p = stare[0] if stare else {"id": f"j{len(Most.przejecia) + 1}", "karta": karta, "stan": "czeka"}
            p |= {"powod": d.get("powod"), "opis": d.get("opis"), "pokaz": d.get("pokaz")}
            Most.przejecia[p["id"]] = p
            pokazano = bool(d.get("pokaz")) and not Most.nieobecny
            return self._odpowiedz(
                200, {"id": p["id"], "karta": karta, "pokazano": pokazano, "nieobecny": Most.nieobecny}
            )
        if trasa == "POST /przejecie/stan":
            p = Most.przejecia.get(d.get("id"))
            return self._odpowiedz(
                200, {k: p[k] for k in ("id", "karta", "powod", "stan")} if p else {"stan": "nie_ma"}
            )
        if trasa == "POST /przejecie/koniec":
            p = Most.przejecia.get(d.get("id"))
            if p and p["stan"] == "czeka":
                p["stan"] = "zrobione" if d.get("stan") == "zrobione" else "anulowane"
            return self._odpowiedz(200, p or {"stan": "nie_ma"})
        if trasa == "GET /przejecia":
            return self._odpowiedz(200, {"przejecia": list(Most.przejecia.values())})
        if trasa == "GET /obecnosc":
            return self._odpowiedz(200, {"nieobecny": Most.nieobecny, "widac": False})
        if trasa == "POST /uwagi":
            return self._odpowiedz(200, Most.uwagi)
        if trasa in ("POST /sejf/zaloguj", "POST /sejf/http"):
            if d.get("id") not in {w["id"] for w in Most.sejf}:
                return self._odpowiedz(400, {"blad": "nie ma takiego wpisu w sejfie"})
            Most.zalogowane.append({"trasa": trasa, **d})
            return self._odpowiedz(200, {"ok": True})
        if trasa == "POST /cdp":
            jej = [p for p in Most.przejecia.values() if p["karta"] == d.get("karta") and p["stan"] == "czeka"]
            if jej and d.get("metoda") not in ("Runtime.evaluate", "Page.captureScreenshot"):
                return self._odpowiedz(409, {"blad": "człowiek ma teraz to okno (captcha). Nie klikaj i nie pisz tam"})
            Most.polecenia.append(d)
            if d["metoda"] not in METODY:
                return self._odpowiedz(400, {"blad": f"polecenie {d['metoda']} jest niedostępne"})
            if d["karta"] not in Most.karty:
                return self._odpowiedz(400, {"blad": "nie ma takiej karty"})
            if d["metoda"] == "Page.navigate":
                Most.karty[d["karta"]]["adres"] = d["parametry"]["url"]
                return self._odpowiedz(200, {"wynik": {"frameId": "F"}})
            if d["metoda"] == "Runtime.evaluate":
                gotowa = ["complete", Most.karty[d["karta"]]["adres"]]
                wartosc = gotowa if d["parametry"]["expression"] == STAN_STRONY else {"tytul": "Atrapa"}
                return self._odpowiedz(200, {"wynik": {"result": {"type": "object", "value": wartosc}}})
            if d["metoda"] == "Page.captureScreenshot":
                return self._odpowiedz(200, {"wynik": {"data": "iVBORw0KGgo="}})
            return self._odpowiedz(200, {"wynik": {}})
        return self._odpowiedz(404, {"blad": "nie ma takiej trasy"})

    def do_GET(self):  # noqa: N802
        self._obsluz({})

    def do_POST(self):  # noqa: N802
        self._obsluz(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"))


@pytest.fixture
def most():
    Most.karty, Most.aktywna, Most.polecenia, Most.naglowki = {}, None, [], []
    Most.pokazane, Most.sejf, Most.wpisane, Most.formularz = [], [], [], True
    Most.przejecia, Most.nieobecny, Most.uwagi, Most.zalogowane = {}, False, {}, []
    s = ThreadingHTTPServer(("127.0.0.1", 0), Most)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()
    s.server_close()


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    monkeypatch.delenv("OPENKAMIL_PRZEGLADARKA_MOST", raising=False)
    monkeypatch.delenv("OPENKAMIL_PRZEGLADARKA_KLUCZ", raising=False)
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    yield
    config.ustawienia.cache_clear()


def z_mostem(monkeypatch, adres: str) -> None:
    monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA_MOST", adres)
    monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA_KLUCZ", KLUCZ)
    config.ustawienia.cache_clear()


def test_karta_otwiera_sie_w_ukrytym_oknie_i_polecenia_ida_przez_most(most):
    b = OknoAplikacji(most, KLUCZ)
    assert b.dziala() and b.karty() == []
    karta = b.karta()
    assert karta == "k1" and b.karty() == [{"id": "k1", "tytul": "", "adres": "about:blank"}]
    assert b.karta() == "k1"  # druga prośba: ta sama karta, bez nowej

    b.nawiguj(karta, "https://example.com/")
    assert Most.karty["k1"]["adres"] == "https://example.com/"
    assert b.js(karta, "stan") == {"tytul": "Atrapa"}
    b.mysz(karta, 10, 20)
    b.wstaw(karta, "tekst")
    b.klawisz(karta, "tab")
    assert b.zrzut(karta).startswith(b"\x89PNG")
    metody = [p["metoda"] for p in Most.polecenia]
    assert {"Page.navigate", "Runtime.evaluate", "Input.dispatchMouseEvent", "Input.insertText",
            "Input.dispatchKeyEvent", "Page.captureScreenshot"} <= set(metody)  # fmt: skip
    assert all(p["karta"] == "k1" for p in Most.polecenia)
    # Klucz w nagłówku, bez Origin (most odrzuca zapytania ze stron w przeglądarkach).
    assert all(h.get("x-klucz") == KLUCZ and "origin" not in h for h in Most.naglowki)


def test_karta_czlowieka_i_przelaczanie(most):
    b = OknoAplikacji(most, KLUCZ)
    Most.karty = {"k1": {"id": "k1", "tytul": "A", "adres": "https://a.pl/"},
                  "k2": {"id": "k2", "tytul": "B", "adres": "https://b.pl/"}}  # fmt: skip
    Most.aktywna = "k2"
    assert b.karta() == "k2"  # aktywna w oknie (np. tam człowiek się zalogował)
    b.przelacz("k1")
    assert Most.aktywna == "k1" and b.aktywna == "k1"
    with pytest.raises(BladCDP, match="nie ma takiej karty"):
        b.przelacz("k9")
    b.zamknij()
    assert Most.karty == {} and b.aktywna is None


def test_bledy_mostu_to_czytelny_blad(most):
    b = OknoAplikacji(most, KLUCZ)
    karta = b.karta()
    with pytest.raises(BladCDP, match="niedostępne"):
        KanalAplikacji(most, KLUCZ, karta).wyslij("Network.getCookies")
    with pytest.raises(BladCDP, match="brak dostępu"):
        KanalAplikacji(most, "zly-klucz", karta).wyslij("Runtime.evaluate", {"expression": "1"})
    assert not OknoAplikacji(most, "zly-klucz").dziala()
    with pytest.raises(BladCDP, match="nie ma takiej karty"):
        b.js("k9", "stan")


def test_brak_aplikacji():
    b = OknoAplikacji("http://127.0.0.1:9", KLUCZ)  # port 9: nic nie słucha
    assert not b.dziala()
    with pytest.raises(BladPrzegladarki, match="nie odpowiada"):
        b.uruchom()
    with pytest.raises(BladPrzegladarki, match="nie odpowiada"):
        b.karta()


def test_klucz_nigdy_w_opisie_okna(most):
    b = OknoAplikacji(most, KLUCZ)
    assert KLUCZ not in repr(b) and KLUCZ not in str(b)


def test_z_mostem_kamil_uzywa_okna_aplikacji(monkeypatch, most):
    monkeypatch.setattr(sys, "platform", "darwin")
    z_mostem(monkeypatch, most)
    monkeypatch.setattr(npz, "znajdz", lambda: pytest.fail("w aplikacji nie szukamy Chrome"))
    b = npz.okno()
    assert isinstance(b, OknoAplikacji) and b.adres == most
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_karty", {})
    assert not blad and "[1] (bez tytułu): about:blank (aktywna)" in wynik


def test_bez_mostu_na_macu_zostaje_chrome(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    binarka = tmp_path / "Chrome"
    monkeypatch.setattr(npz, "znajdz", lambda: binarka)
    b = npz.okno()
    assert type(b) is Przegladarka and b.binarka == binarka


def test_wlaczone_z_aplikacja_na_kazdym_systemie(monkeypatch, most):
    monkeypatch.setattr(sys, "platform", "win32")
    assert npz.wlaczone()  # bez aplikacji zostaje Chrome albo Edge, tak jak na Macu
    monkeypatch.setattr(sys, "platform", "linux")
    assert not npz.wlaczone()
    z_mostem(monkeypatch, most)
    assert npz.wlaczone() and "przegladarka_otworz" in narzedzia.bezposrednie()
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted")
    config.ustawienia.cache_clear()
    assert not npz.wlaczone()
    monkeypatch.delenv("OPENKAMIL_TRYB_DOSTAWCOW")
    monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA", "0")
    config.ustawienia.cache_clear()
    assert not npz.wlaczone()


@pytest.mark.parametrize(
    ("platforma", "ikona"), [("darwin", "pasku menu u góry ekranu"), ("win32", "zasobniku obok zegara")]
)
def test_kamil_wie_jak_pokazac_okno_i_skad_hasla(monkeypatch, most, platforma, ikona):
    from openkamil import zachowanie

    monkeypatch.setattr(sys, "platform", platforma)
    z_mostem(monkeypatch, most)
    fakt = zachowanie.kontekst(narzedzia=True)
    assert zachowanie.PRZEGLADARKA_TAK in fakt and "ukryte w aplikacji OpenKamil" in fakt and "Hasła Kamila" in fakt
    assert f"menu ikony OpenKamil (w {ikona}) › Okno internetowe Kamila" in fakt  # tylko jako droga ręczna
    # Jak prosić człowieka o pomoc i czemu nie ufać kopiom stron z wyszukiwarki, mówią narzędzia, nie blok.
    assert "przegladarka_pokaz_czlowiekowi" not in fakt
    opisy = {n.nazwa: narzedzia.opis_dla_modelu(n) for n in narzedzia.NARZEDZIA}
    assert (
        "przegladarka_pokaz_czlowiekowi" in opisy["przegladarka_otworz"]
        and "stare kopie" in opisy["przegladarka_otworz"]
    )
    assert "Przejmij przeglądarkę" in opisy["przegladarka_pokaz_czlowiekowi"]
    assert "przegladarka_wpisz_haslo" in npz.haslo() and "przegladarka_pokaz_czlowiekowi" in npz.haslo()


def test_bez_aplikacji_fakt_bez_menu(monkeypatch):
    from openkamil import zachowanie

    monkeypatch.setattr(sys, "platform", "darwin")
    fakt = zachowanie.kontekst(narzedzia=True)
    assert zachowanie.PRZEGLADARKA_TAK in fakt and "ukryte w aplikacji" not in fakt
    assert "osobnym oknie internetowym" in npz.haslo()


# --- pokazanie okna człowiekowi, link z czatu i Hasła Kamila ---------------------------------------------------------
def test_pokaz_i_sejf_przez_most(most):
    b = OknoAplikacji(most, KLUCZ)
    karta = b.karta()
    b.pokaz(karta)
    b.pokaz(karta, sejf=True)
    assert Most.pokazane == [{"karta": "k1", "sejf": False}, {"karta": "k1", "sejf": True}]
    Most.sejf = [{"id": "w1", "strona": "example.com", "login": "ania@example.com", "dodano": 1}]
    assert b.sejf(karta) == {"strona": "example.com", "wpisy": Most.sejf, "gdzie_indziej": []}
    assert b.wpisz_z_sejfu(karta, "w1", "login") == {"zatwierdzono": None}
    b.wpisz_z_sejfu(karta, "w1", "cokolwiek")  # wszystko poza loginem i kodem to hasło
    assert b.wpisz_z_sejfu(karta, "w1", "kod", zatwierdz=True) == {"zatwierdzono": "przycisk"}
    assert [(w["co"], w["zatwierdz"]) for w in Most.wpisane] == [("login", False), ("haslo", False), ("kod", True)]
    with pytest.raises(BladCDP, match="nie ma takiego wpisu"):
        b.wpisz_z_sejfu(karta, "w9")
    assert b.w_sejfie("example.com") and not b.w_sejfie("inna.pl")


def _aplikacja_z_linkiem():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    api = FastAPI()
    api.include_router(npz.router)
    return TestClient(api)


def test_kamil_pokazuje_okno_i_daje_link(monkeypatch, most):
    z_mostem(monkeypatch, most)
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")
    assert {"przegladarka_pokaz_czlowiekowi", "przegladarka_wpisz_haslo"} <= set(narzedzia.bezposrednie())

    wynik, blad = narzedzia.wywolaj(p, "przegladarka_pokaz_czlowiekowi", {"co": "haslo"})
    assert not blad and "Otwarto Hasła Kamila" in wynik
    assert Most.pokazane == [{"karta": "k1", "sejf": True}]
    link = npz.link("haslo")
    assert link and link in wynik and link.startswith("http://127.0.0.1:47615/przegladarka/otworz?")
    assert "menu" not in wynik

    c = _aplikacja_z_linkiem()
    r = c.get(link.removeprefix("http://127.0.0.1:47615"))
    assert r.status_code == 200 and "Otworzyłem Hasła Kamila" in r.text and r.headers["cache-control"] == "no-store"
    r = c.get(npz.link("logowanie").removeprefix("http://127.0.0.1:47615"))
    assert r.status_code == 200 and "Otworzyłem okno internetowe Kamila" in r.text
    # Link kliknął człowiek: okno otwiera się zawsze, także bez formularza logowania.
    assert Most.pokazane[1:] == [
        {"karta": "k1", "sejf": True},
        {"karta": "k1", "sejf": False, "logowanie": True, "wymus": True},
    ]

    # Pole tajne w formularzu: Hasła otwierają się ze stroną, o którą Kamil prosi, a nie z tą, na której jest karta.
    r = c.get(npz.link("haslo", strona="ebok.pge.pl").removeprefix("http://127.0.0.1:47615"))
    assert r.status_code == 200 and Most.pokazane.pop() == {"karta": None, "sejf": True, "strona": "ebok.pge.pl"}

    # Zły bilet albo zła wartość: nic się nie otwiera.
    assert c.get("/przegladarka/otworz?co=logowanie&bilet=zly").status_code == 403
    assert c.get(link.removeprefix("http://127.0.0.1:47615").replace("co=haslo", "co=x")).status_code == 403
    assert len(Most.pokazane) == 3


def _zakoncz_za(id_: str, stan: str, s: float = 0.3) -> threading.Timer:
    """Człowiek klika Gotowe albo Anuluj w pasku okna po chwili."""

    def koniec():
        Most.przejecia[id_]["stan"] = stan

    t = threading.Timer(s, koniec)
    t.start()
    return t


def test_logowanie_tylko_na_formularzu(monkeypatch, most):
    z_mostem(monkeypatch, most)
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")

    # Strona główna bez pól logowania: prośby nie ma, Kamil ma najpierw wejść na formularz.
    Most.formularz = False
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie"})
    assert blad and "nie ma formularza logowania" in wynik and "mimo_to" in wynik
    assert Most.przejecia == {} and p.prosby == []

    # Formularz jest, człowiek przy komputerze: okno z powodem, a narzędzie czeka na „Gotowe”.
    Most.formularz = True
    _zakoncz_za("j1", "zrobione")
    wynik, blad = narzedzia.wywolaj(
        p, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie", "powod": "kod_sms", "opis": "Kod przyszedł SMS-em."}
    )
    assert not blad and "Gotowe" in wynik and "wpisz kod z SMS-a" in wynik and "Atrapa" in wynik
    assert Most.przejecia["j1"] | {} == Most.przejecia["j1"] and Most.przejecia["j1"]["pokaz"] is True
    assert Most.przejecia["j1"]["opis"] == "Kod przyszedł SMS-em." and p.prosby == ["j1"]
    assert uwaga.czekajace(p.prosby) == []  # doczekał: bez karty na czacie

    # Zły powód: błąd z listą powodów.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie", "powod": "x"})
    assert blad and "captcha" in wynik


def test_z_kontem_w_sejfie_loguje_sie_sam(monkeypatch, most):
    z_mostem(monkeypatch, most)
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")
    Most.sejf = [{"id": "w1", "strona": "example.com", "login": "ania"}]
    Most.uwagi = {"logowanie": {"formularz": True, "konta": 1, "strona": "example.com"}}

    # Odczyt strony z formularzem mówi wprost: konto jest w sejfie, logujesz się sam.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_otworz", {"adres": "https://example.com/login"})
    assert not blad and "Logujesz się sam: przegladarka_zaloguj" in wynik and "cookie" in wynik

    # Prośba do człowieka o zwykłe logowanie: odmowa ze wskazaniem przegladarka_zaloguj.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie"})
    assert blad and "zaloguj się sam przez przegladarka_zaloguj" in wynik and Most.przejecia == {}

    # Kod z SMS-a albo logowanie z sejfu nie wyszło: człowiek dostaje prośbę.
    monkeypatch.setattr(npz, "CZEKAJ_S", 0)
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie", "powod": "kod_sms"})
    assert not blad and Most.przejecia["j1"]["powod"] == "kod_sms"

    # Bez konta w sejfie odczyt kieruje do człowieka.
    Most.uwagi = {"logowanie": {"formularz": True, "konta": 0, "strona": "example.com"}}
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_odczyt", {})
    assert not blad and "nie ma konta do example.com" in wynik


def test_prosba_w_tle_bez_okna_i_czekanie(monkeypatch, most):
    z_mostem(monkeypatch, most)
    monkeypatch.setattr(npz, "CZEKAJ_S", 1)
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")
    narzedzia.wywolaj(p, "przegladarka_otworz", {"adres": "https://example.com/login"})

    # Nikt nie patrzy: okno się nie otwiera, Kamil zgłasza „trzeba się zalogować”, prośba czeka na kartę.
    Most.nieobecny = True
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie", "powod": "captcha"})
    assert not blad and "trzeba się zalogować" in wynik and "Wymaga uwagi" in wynik
    assert Most.przejecia["j1"]["pokaz"] is False
    assert [x.id for x in uwaga.czekajace(p.prosby)] == ["j1"]

    # Do końca prośby Kamil nie klika na tej karcie: most odmawia, a Kamil dostaje powód bez zmian.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_klawisz", {"klawisz": "tab"})
    assert blad and "człowiek ma teraz to okno (captcha)" in wynik and "Nie klikaj" in wynik

    # Czekanie: najpierw dalej czeka, potem człowiek klika Anuluj.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_czekaj_na_czlowieka", {"sekundy": 1})
    assert not blad and "jeszcze nie skończył" in wynik
    _zakoncz_za("j1", "anulowane", 0.1)
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_czekaj_na_czlowieka", {})
    assert not blad and "Anuluj" in wynik and uwaga.czekajace(p.prosby) == []

    # Zadanie w tle (przegląd po zleceniu): okna nie wyciąga, nawet gdy człowiek jest przy komputerze.
    Most.nieobecny = False
    pt = narzedzia.Praca(GDZIE, przeglad=True, kto="slack:T1:UANIA")
    wynik, blad = narzedzia.wywolaj(pt, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie", "mimo_to": True})
    assert not blad and "zadanie w tle" in wynik and Most.przejecia["j2"]["pokaz"] is False


def test_zrzut_i_klik_gdy_czeka_prosba_do_czlowieka(monkeypatch, most):
    """Prośba do człowieka blokuje przełączanie kart; zrzut i odczyt mają dalej działać, a gdy człowiek napisał
    „zrób to sam”, Kamil wycofuje prośbę i klika dalej."""
    z_mostem(monkeypatch, most)
    monkeypatch.setattr(npz, "CZEKAJ_S", 0)
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")
    narzedzia.wywolaj(p, "przegladarka_otworz", {"adres": "https://vercel.example/p/demo/settings"})
    Most.nieobecny = True
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_pokaz_czlowiekowi", {"co": "logowanie", "powod": "captcha"})
    assert not blad and Most.przejecia["j1"]["stan"] == "czeka", wynik

    # Zrzut tej samej karty: działa, bez przełączania (to dawniej kończyło się „zrzut nie zadziałał”).
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_zrzut", {})
    assert not blad, wynik
    assert any(x["metoda"] == "Page.captureScreenshot" for x in Most.polecenia)

    # Kliknąć się nie da, ale błąd mówi, co dalej: wycofaj prośbę, gdy człowiek kazał zrobić to samemu.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_klawisz", {"klawisz": "tab"})
    assert blad and "wycofaj=true" in wynik

    wynik, blad = narzedzia.wywolaj(p, "przegladarka_czekaj_na_czlowieka", {"wycofaj": True})
    assert not blad and "Wycofano prośbę" in wynik and Most.przejecia["j1"]["stan"] == "anulowane"
    assert uwaga.czekajace(p.prosby) == []
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_klawisz", {"klawisz": "tab"})
    assert not blad, wynik
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_czekaj_na_czlowieka", {"wycofaj": True})
    assert not blad and "już nie czeka" in wynik


def test_zrzut_innej_karty_gdy_prosba_czeka(monkeypatch, most):
    z_mostem(monkeypatch, most)
    b = OknoAplikacji(most, KLUCZ)
    Most.karty = {"k1": {"id": "k1", "tytul": "A", "adres": "https://a.pl/"},
                  "k2": {"id": "k2", "tytul": "B", "adres": "https://b.pl/"}}  # fmt: skip
    Most.aktywna = "k1"
    Most.przejecia = {"j1": {"id": "j1", "karta": "k1", "stan": "czeka"}}
    with pytest.raises(CzlowiekMaOkno):
        b.przelacz("k2")  # przełączanie kart czeka na człowieka...
    assert b.zrzut("k2").startswith(b"\x89PNG")  # ...a zrzut go nie potrzebuje
    assert (Most.polecenia[-1]["karta"], Most.polecenia[-1]["metoda"]) == ("k2", "Page.captureScreenshot")


def test_odczyt_mowi_o_pobraniach_i_okienku_hasla(monkeypatch, most):
    z_mostem(monkeypatch, most)
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")
    Most.uwagi = {
        "pobrania": [
            {
                "nazwa": "faktura.pdf",
                "strona": "example.com",
                "stan": "zapisano",
                "plik": "/x/faktura.pdf",
                "rozmiar": "2 KB",
            },
            {"nazwa": "a.zip", "strona": "example.com", "stan": "odrzucono", "powod": "człowiek odmówił"},
        ],
        "czekaNaZgode": [],
        "http": {"host": "intranet.example.com", "realm": "Firma"},
        "przejecie": None,
    }
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_otworz", {"adres": "https://example.com"})
    assert not blad and "Pobrano plik „faktura.pdf”" in wynik and "człowiek odmówił" in wynik
    assert "okienku systemowym" in wynik and "przegladarka_zaloguj" in wynik

    # przegladarka_zaloguj: przy okienku systemowym odpowiedź idzie do okienka, bez niego do formularza.
    Most.sejf = [{"id": "w1", "strona": "example.com", "login": "ania"}]
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_zaloguj", {})
    assert not blad and "okienko „login i hasło”" in wynik and Most.zalogowane[-1]["trasa"] == "POST /sejf/http"
    Most.uwagi = {}
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_zaloguj", {"login": "ania"})
    assert not blad and "wysłano formularz" in wynik and Most.zalogowane[-1]["trasa"] == "POST /sejf/zaloguj"
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_zaloguj", {"login": "ola"})
    assert blad and "nie ma loginu „ola”" in wynik


@pytest.mark.parametrize(
    ("stan", "czemu"),
    [("wczytana_po_przerwie", "długo nikt jej nie używał"), ("wczytana_po_bledzie", "przestała działać")],
)
def test_odczyt_mowi_ze_karta_wczytala_sie_od_nowa(monkeypatch, most, stan, czemu):
    z_mostem(monkeypatch, most)
    Most.uwagi = {"strona": [{"stan": stan, "strona": "sklep.example.com"}]}
    wynik, blad = narzedzia.wywolaj(narzedzia.Praca(GDZIE), "przegladarka_otworz", {"adres": "https://example.com"})
    assert not blad and "sklep.example.com wczytałem od nowa" in wynik and czemu in wynik, wynik


def test_link_bez_aplikacji_i_poza_aplikacja(monkeypatch):
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    r = _aplikacja_z_linkiem().get(npz.link("logowanie").removeprefix("http://127.0.0.1:47615"))
    assert r.status_code == 503 and "nie działa" in r.text
    monkeypatch.setattr(sys, "platform", "darwin")
    assert "przegladarka_pokaz_czlowiekowi" not in narzedzia.bezposrednie()  # osobne okno Chrome jest na ekranie
    assert "przegladarka_otworz" in narzedzia.bezposrednie()


class OknoZeStrona(OknoAplikacji):
    """Okno aplikacji z udawaną stroną logowania: [1] e-mail, [2] hasło, [3] przycisk. Sejf i wpisywanie idą przez
    atrapę mostu."""

    POLA = {
        1: {"nr": 1, "rola": "textbox", "nazwa": "E-mail"},
        2: {"nr": 2, "rola": "textbox", "nazwa": "Hasło", "haslo": True},
        3: {"nr": 3, "rola": "button", "nazwa": "Zaloguj"},
        4: {"nr": 4, "rola": "textbox", "nazwa": "Kod z aplikacji", "haslo": True, "kod": True},
    }

    def __init__(self, adres: str) -> None:
        super().__init__(adres, KLUCZ)
        self.klawisze: list[str] = []

    def js(self, karta, op, **arg):  # noqa: ARG002
        if op == "cel":
            return self.POLA.get(arg["nr"])
        if op == "fokus":
            return {"fokus": True, "haslo": bool(self.POLA[arg["nr"]].get("haslo"))}
        return {"tytul": "Panel", "adres": "https://example.com/panel", "tekst": "Witaj", "elementy": []}

    def klawisz(self, karta, klawisz):  # noqa: ARG002
        self.klawisze.append(klawisz)

    def czekaj(self, karta, czas):  # noqa: ARG002
        pass


@pytest.fixture
def logowanie(monkeypatch, most):
    z_mostem(monkeypatch, most)
    b = OknoZeStrona(most)
    monkeypatch.setattr(npz, "_okno", b)
    p = narzedzia.Praca(GDZIE, kto="slack:T1:UANIA")
    karta = b.karta()
    p.odczyt_strony = npz.Odczyt(karta, "z", {n: e for n, e in OknoZeStrona.POLA.items()})
    return b, p


def test_haslo_z_sejfu_wpisuje_most_a_kamil_go_nie_widzi(logowanie):
    b, p = logowanie
    Most.sejf = [{"id": "w1", "strona": "example.com", "login": "ania@example.com", "dodano": 1}]
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 2, "nr_loginu": 1})
    assert not blad, wynik
    # Formularz wysyła most (przycisk „Zaloguj” albo Enter) po haśle, nie Python osobnym klawiszem.
    assert [(w["id"], w["co"], w["zatwierdz"]) for w in Most.wpisane] == [("w1", "login", False), ("w1", "haslo", True)]
    assert b.klawisze == [] and "login w [1], hasło w [2]" in wynik and "Kliknięto przycisk" in wynik
    assert "Panel" in wynik and "2FA" not in wynik

    # Logowanie w dwóch krokach (najpierw e-mail): pole bez hasła dostaje login; bez wysyłania, gdy zaloguj=false.
    Most.wpisane.clear()
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 1, "zaloguj": False})
    assert not blad and [(w["co"], w["zatwierdz"]) for w in Most.wpisane] == [("login", False)]
    assert "Kliknięto" not in wynik and "Enter" not in wynik
    # Pole kodu to nie pole hasła.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 4})
    assert blad and "przegladarka_wpisz_kod" in wynik


def test_kod_2fa_z_sejfu(logowanie):
    _, p = logowanie
    Most.sejf = [{"id": "w1", "strona": "example.com", "login": "ania@example.com", "dwuetapowe": False}]
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_kod", {"nr": 4})
    assert blad and "nie ma klucza 2FA" in wynik and "przegladarka_pokaz_czlowiekowi" in wynik and Most.wpisane == []
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_hasla", {})
    assert not blad and "„ania@example.com”" in wynik and "2FA" not in wynik

    Most.sejf.append({"id": "w2", "strona": "example.com", "login": "biuro@example.com", "dwuetapowe": True})
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_hasla", {})
    assert "„biuro@example.com” (z kluczem 2FA)" in wynik and "haseł nie widzisz" in wynik
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_kod", {"nr": 4})  # jedyne konto z kluczem
    assert not blad, wynik
    assert [(w["id"], w["co"], w["zatwierdz"]) for w in Most.wpisane] == [("w2", "kod", True)]
    assert "Wpisano kod 2FA" in wynik and "Kliknięto przycisk" in wynik
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_kod", {"nr": 3})
    assert blad and "nie pole kodu" in wynik

    # Po haśle z konta z kluczem Kamil wie, że kod wpisze sam.
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 2, "login": "biuro@example.com"})
    assert not blad and "przegladarka_wpisz_kod" in wynik


def test_haslo_z_sejfu_kilka_kont_brak_i_zle_pole(logowanie):
    _, p = logowanie
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 2})
    assert blad and "nie ma hasła do example.com" in wynik and "przegladarka_pokaz_czlowiekowi" in wynik

    Most.sejf = [{"id": "w1", "strona": "example.com", "login": "ania@example.com"},
                 {"id": "w2", "strona": "example.com", "login": "biuro@example.com"}]  # fmt: skip
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 2})
    assert blad and "kilka kont" in wynik and "biuro@example.com" in wynik and Most.wpisane == []
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 2, "login": "BIURO@example.com"})
    assert not blad and Most.wpisane[-1]["id"] == "w2"

    n = len(Most.wpisane)
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz_haslo", {"nr": 3})
    assert blad and "nie pole loginu ani hasła" in wynik
    wynik, blad = narzedzia.wywolaj(
        p, "przegladarka_wpisz_haslo", {"nr": 2, "nr_loginu": 2, "login": "biuro@example.com"}
    )
    assert blad and "nie pole loginu" in wynik and len(Most.wpisane) == n


def test_zwykle_wpisywanie_w_pole_hasla_kieruje_do_sejfu(logowanie):
    _, p = logowanie
    wynik, blad = narzedzia.wywolaj(p, "przegladarka_wpisz", {"nr": 2, "tekst": "sekret"})
    assert blad and "przegladarka_wpisz_haslo" in wynik and Most.wpisane == []
    assert not any(c.get("metoda") == "Input.insertText" for c in Most.polecenia)
