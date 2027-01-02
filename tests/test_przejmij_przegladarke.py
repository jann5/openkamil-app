"""„Przejmij przeglądarkę”: strona podglądu na żywo i kafelek w aplikacji (atrapa mostu, bez Electrona)."""

import base64
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import narzedzia, uwaga
from openkamil.ai.api import router as router_ai
from openkamil.przegladarka import na_zywo
from openkamil.przegladarka.aplikacja import OknoAplikacji

KTO = "slack:T1:U1"
JPEG = b"\xff\xd8\xff\xe0 obraz karty"
H = {"x-podglad": "1"}


class AtrapaOkna(OknoAplikacji):
    """Most aplikacji bez Electrona: zapamiętuje ruchy człowieka i oddaje sztuczny obraz karty."""

    def __init__(self):
        super().__init__("http://127.0.0.1:1", "klucz")
        self.stany: dict[str, str] = {}
        self.ruchy: list[dict] = []
        self.zamkniete: list[tuple[str, str]] = []

    def klatka_przejecia(self, id_):
        if self.stany.get(id_) != "czeka":
            raise RuntimeError("ta prośba jest już zamknięta")
        return {
            "dane": base64.b64encode(JPEG).decode(),
            "szerokosc": 1280,
            "wysokosc": 800,
            "adres": "https://sklep.example/login",
        }

    def wejscie_przejecia(self, id_, ruch):
        if self.stany.get(id_) != "czeka":
            raise RuntimeError("ta prośba jest już zamknięta")
        self.ruchy.append(ruch)

    def stan_przejecia(self, id_):
        return self.stany.get(id_, "nie_ma")

    def zakoncz_przejecie(self, id_, stan):
        self.zamkniete.append((id_, stan))
        self.stany[id_] = stan


@pytest.fixture
def okno(monkeypatch):
    o = AtrapaOkna()
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(na_zywo, "_podglady", {})
    monkeypatch.setattr(na_zywo, "_okno", lambda: o)
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47999")
    uwaga.ustaw_most(o.stan_przejecia, o.zakoncz_przejecie)
    yield o
    uwaga.ustaw_most(None, None)  # type: ignore[arg-type]


def klient(host: str = "127.0.0.1:47999") -> TestClient:
    app = FastAPI()
    app.include_router(na_zywo.router)
    app.include_router(router_ai)
    return TestClient(app, base_url=f"http://{host}", client=("127.0.0.1", 50000))


def prosba(okno: AtrapaOkna, id_: str = "j1") -> str:
    uwaga.zapisz(id_, "logowanie", "Zaloguj się do sklepu.", "sklep.example", KTO, "")
    okno.stany[id_] = "czeka"
    adres = na_zywo.adres(id_)
    assert adres is not None and adres.startswith("http://127.0.0.1:47999/przegladarka/na-zywo/")
    return adres.removeprefix("http://127.0.0.1:47999")


def test_pierwszy_przejmuje_widzi_karte_i_klika(okno):
    sciezka = prosba(okno)
    c = klient()
    r = c.get(sciezka)
    assert r.status_code == 200
    assert "Kamil prosi: zaloguj się" in r.text and "Zaloguj się do sklepu." in r.text
    assert "Gotowe" in r.text and "Anuluj" in r.text
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    csp = r.headers["content-security-policy"]
    assert "script-src 'nonce-" in csp and "frame-ancestors 'self'" in csp and "default-src 'none'" in csp
    assert na_zywo.CIASTKO in c.cookies

    k = c.get(sciezka + "/klatka")
    assert k.status_code == 200 and k.content == JPEG and k.headers["content-type"] == "image/jpeg"
    assert k.headers["x-szerokosc"] == "1280" and k.headers["x-strona"] == "sklep.example"

    assert c.post(sciezka + "/ruch", json={"rodzaj": "klik", "x": 0.5, "y": 0.25}, headers=H).status_code == 200
    assert c.post(sciezka + "/ruch", json={"rodzaj": "tekst", "tekst": "ania@firma.pl"}, headers=H).status_code == 200
    assert c.post(sciezka + "/ruch", json={"rodzaj": "klawisz", "klawisz": "Tab"}, headers=H).status_code == 200
    assert okno.ruchy == [
        {"rodzaj": "klik", "x": 0.5, "y": 0.25, "shift": False},
        {"rodzaj": "tekst", "tekst": "ania@firma.pl", "shift": False},
        {"rodzaj": "klawisz", "klawisz": "Tab", "shift": False},
    ]
    # Ponowne otwarcie tej samej strony w tej samej przeglądarce działa dalej (np. odświeżenie).
    assert c.get(sciezka).status_code == 200


def test_okienko_strony_dostaje_czlowiek_i_odpowiada_na_nie(okno, monkeypatch):
    sciezka = prosba(okno)
    c = klient()
    c.get(sciezka)
    o = {"id": "o1", "typ": "pole", "tekst": "Kod z SMS-a", "domyslny": "", "strona": "sklep.example", "wewn": 1}
    monkeypatch.setattr(okno, "klatka_przejecia", lambda _: {"okienko": o})
    k = c.get(sciezka + "/klatka")
    assert k.status_code == 200 and k.headers["cache-control"] == "no-store"
    assert k.json() == {"okienko": {x: o[x] for x in ("id", "typ", "tekst", "domyslny", "strona")}}
    odp = {"rodzaj": "okienko", "okienko": "o1", "ok": False, "tekst": ""}
    assert c.post(sciezka + "/ruch", json={"rodzaj": "okienko", "ok": True}, headers=H).status_code == 422
    assert c.post(sciezka + "/ruch", json=odp, headers=H).status_code == 200
    assert okno.ruchy == [{**odp, "shift": False}]


def test_drugi_nie_dostaje_ani_obrazu_ani_klikow(okno):
    sciezka = prosba(okno)
    pierwszy, drugi = klient(), klient()
    assert pierwszy.get(sciezka).status_code == 200
    r = drugi.get(sciezka)
    assert r.status_code == 410 and "już przejął" in r.text
    assert drugi.get(sciezka + "/klatka").status_code == 409
    assert drugi.post(sciezka + "/ruch", json={"rodzaj": "tekst", "tekst": "x"}, headers=H).status_code == 409
    assert drugi.post(sciezka + "/koniec", json={"stan": "zrobione"}, headers=H).status_code == 409
    assert okno.ruchy == [] and uwaga.prosba("j1").stan == uwaga.CZEKA


def test_bez_otwarcia_strony_nie_ma_obrazu(okno):
    sciezka = prosba(okno)
    assert klient().get(sciezka + "/klatka").status_code == 409  # obraz tylko po przejęciu stroną


def test_obca_strona_i_zle_ruchy_sa_odrzucane(okno):
    sciezka = prosba(okno)
    c = klient()
    c.get(sciezka)
    assert c.post(sciezka + "/ruch", json={"rodzaj": "tekst", "tekst": "x"}).status_code == 403  # bez nagłówka
    assert c.post(sciezka + "/ruch", json={"rodzaj": "klawisz", "klawisz": "F12"}, headers=H).status_code == 422
    assert c.post(sciezka + "/ruch", json={"rodzaj": "klik"}, headers=H).status_code == 422
    assert c.post(sciezka + "/ruch", json={"rodzaj": "klik", "x": 2, "y": 0}, headers=H).status_code == 422
    assert c.post(sciezka + "/ruch", json={"rodzaj": "skrypt"}, headers=H).status_code == 422
    assert c.post(sciezka + "/ruch", json={"rodzaj": "tekst", "tekst": "a" * 2001}, headers=H).status_code == 422
    assert okno.ruchy == []
    # Strona podszyta pod adres 127.0.0.1 (inna nazwa w nagłówku Host) nie dostaje nic.
    obcy = klient("zly.example")
    assert obcy.get(sciezka).status_code == 410
    assert obcy.get(sciezka + "/klatka").status_code == 409


def test_zly_bilet_i_wygasla_prosba(okno, monkeypatch):
    sciezka = prosba(okno)
    c = klient()
    r = c.get("/przegladarka/na-zywo/zgadniety-bilet")
    assert r.status_code == 410 and "nieważny" in r.text
    monkeypatch.setattr(uwaga.prosba("j1"), "utworzono", time.time() - 20 * 60)
    na_zywo._podglady[sciezka.rsplit("/", 1)[1]].utworzono = time.time() - 20 * 60  # noqa: SLF001
    assert c.get(sciezka).status_code == 410


def test_gotowe_w_podgladzie_zamyka_prosbe_i_wznawia_zlecenie(okno):
    sciezka = prosba(okno)
    zdarzenia: list[str] = []
    uwaga.przypisz(
        "j1",
        miejsce=object(),  # type: ignore[arg-type]
        zadanie="pobierz fakturę",
        wznow=lambda p: zdarzenia.append("wznow"),
        odswiez=lambda p: zdarzenia.append(f"karta:{p.stan}"),
    )
    c = klient()
    c.get(sciezka)
    r = c.post(sciezka + "/koniec", json={"stan": "zrobione"}, headers=H)
    assert r.status_code == 200 and r.json()["stan"] == "zrobione"
    assert okno.zamkniete == [("j1", "zrobione")] and zdarzenia == ["karta:zrobione", "wznow"]
    assert uwaga.prosba("j1").rozstrzygnal == KTO
    # Po końcu link już nie działa, także w tej samej przeglądarce.
    assert c.get(sciezka + "/klatka").status_code == 410
    assert c.get(sciezka).status_code == 410
    assert na_zywo.adres("j1") is None


def test_gotowe_w_samym_oknie_konczy_tez_podglad(okno):
    sciezka = prosba(okno)
    c = klient()
    c.get(sciezka)
    okno.stany["j1"] = "zrobione"  # człowiek kliknął Gotowe w pasku okna Kamila
    r = c.get(sciezka + "/klatka")
    assert r.status_code == 410
    assert uwaga.prosba("j1").stan == uwaga.ZROBIONE


def test_kafelek_w_aplikacji_gotowe_daje_polecenie_wznowienia(okno):
    prosba(okno)
    uwaga.ustaw_zadanie("j1", "pobierz fakturę ze sklepu")
    c = klient("localhost")
    r = c.get("/ai/prosby/j1")
    assert r.status_code == 200
    j = r.json()
    assert j["stan"] == "czeka" and j["adres"].startswith("/przegladarka/na-zywo/") and j["polecenie"] is None
    r = c.post("/ai/prosby/j1/koniec", json={"stan": "zrobione"}, headers={"X-OpenKamil": "1"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["stan"] == "zrobione" and j["adres"] is None
    assert "pobierz fakturę ze sklepu" in j["polecenie"] and "Gotowe" in j["polecenie"]
    assert okno.zamkniete == [("j1", "zrobione")]
    # Drugi klik niczego nie psuje: ta sama odpowiedź, bez drugiego wznowienia w moście.
    assert c.post("/ai/prosby/j1/koniec", json={"stan": "zrobione"}, headers={"X-OpenKamil": "1"}).status_code == 200
    assert okno.zamkniete == [("j1", "zrobione")]
    assert c.get("/ai/prosby/j9").status_code == 404


@pytest.mark.parametrize(("powod", "tak"), [("logowanie", True), ("platnosc", False), ("captcha", False)])
def test_kafelek_wie_czy_chodzi_o_samo_zalogowanie(okno, powod, tak):
    uwaga.zapisz("j1", powod, "Pomóż mi tutaj.", "sklep.example", KTO, "", "", "")
    okno.stany["j1"] = "czeka"
    assert klient("localhost").get("/ai/prosby/j1").json()["logowanie"] is tak


def test_kafelek_widzi_koniec_w_samym_oknie(okno):
    prosba(okno)
    c = klient("localhost")
    okno.stany["j1"] = "anulowane"
    assert c.get("/ai/prosby/j1").json()["stan"] == "anulowane"


def test_kolor_przegladarki_na_kafelku_i_nad_podgladem_tylko_gdy_jest_ich_kilka(okno):
    prosba(okno, "j1")
    uwaga.zapisz("j2", "logowanie", "Zaloguj się.", "sklep.example", KTO, "", "Firma B", "#2f9e5b")
    okno.stany["j2"] = "czeka"
    for id_, barwa in (("j1", None), ("j2", "#2f9e5b")):
        k = klient()
        kafelek = k.get(f"/ai/prosby/{id_}", headers={"X-OpenKamil": "1"}).json()
        assert kafelek["barwa"] == barwa
        strona = k.get(kafelek["adres"])
        assert strona.status_code == 200 and "__BARWA__" not in strona.text
        assert ('<div class="barwa"' in strona.text) == bool(barwa)
        assert not barwa or f'style="background:{barwa}"' in strona.text
