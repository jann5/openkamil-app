"""„Pokaż Kamilowi” w przeglądarce: co trafia do zapisu, co nigdy, i droga przez API (atrapa okna, bez Electrona)."""

import base64

import pytest
from fastapi.testclient import TestClient

from openkamil import polecenia, uwaga
from openkamil.app import utworz_api
from openkamil.przegladarka import narzedzia_przegladarki as np
from openkamil.przegladarka import pokaz_strony as ps
from openkamil.przegladarka.aplikacja import OknoAplikacji
from openkamil.przegladarka.zapis_pokazu import MAX_KROKOW, WPISANE, Zapis, adres_bez_danych

HASLO = "Tajne-Haslo-9"


def pole(nazwa: str, **a) -> dict:
    return {"rola": "textbox", "nazwa": nazwa, "miejsce": "", "poufne": False, "pole": True, **a}


@pytest.mark.parametrize(
    ("adres", "zostaje"),
    [
        ("https://ala:x@panel.example:8443/faktury/nowa?token=abc#sekcja", "https://panel.example:8443/faktury/nowa"),
        ("https://a.example/reset/9f8e7d6c5b4a39281706f5e4d3c2b1a0/krok", "https://a.example/reset/…/krok"),
        ("https://a.example/u/ala%40firma.pl", "https://a.example/u/…"),
        ("https://a.example/#/klienci/12?sesja=1", "https://a.example/#/klienci/12"),
        ("about:blank", ""),
        ("https://[zly", ""),
    ],
)
def test_adres_bez_parametrow_i_kluczy(adres, zostaje):
    assert adres_bez_danych(adres) == zostaje


def test_wpis_zostaje_bez_tresci_takze_gdy_strona_go_powtorzy():
    z = Zapis()
    z.strona("https://a.example/", "Start")
    z.klik(pole("Klient"))
    z.wpis(pole("Klient"), "Nowak ")
    z.wpis(pole("Klient"), "i syn")
    z.strona("https://a.example/szukaj/Nowak%20i%20syn", "Wyniki dla: nowak i syn")
    z.klik({"rola": "link", "nazwa": "Otwórz Nowak i syn"})
    opis = z.opis()
    assert "nowak" not in opis.lower() and "nowak" not in repr(z).lower()
    assert "pole „Klient”: coś wpisano" in opis and opis.count(WPISANE) == 3
    assert z.ile() == 2  # kliknięcie w pole i pisanie to jeden krok


@pytest.mark.parametrize(
    "e",
    [
        pole("Cokolwiek", poufne=True),
        pole("Hasło"),
        pole("Kod z SMS"),
        pole("Numer karty"),
        pole("CVV"),
        pole("Password"),
    ],
)
def test_hasla_kodu_i_karty_nie_ma_nawet_w_pamieci_pokazu(e):
    z = Zapis()
    z.wpis(e, HASLO)
    assert "coś poufnego" in z.opis() and HASLO not in str(vars(z))


def test_wybor_z_listy_waznosci_karty_i_klawiatura_na_ekranie():
    z = Zapis()
    z.wybor({"rola": "select", "nazwa": "Data ważności karty"}, "2029")
    for _ in range(4):
        z.klik({"cyfry": True})
    assert "2029" not in z.opis() and z.ile() == 2


def test_pusty_pokaz_i_dlugi_pokaz():
    z = Zapis()
    z.strona("https://a.example/", "")
    z.strona("https://a.example/?x=1", "Start")
    assert z.pusty and len(z.kroki) == 1 and z.kroki[0].dodatek == "Start"
    for i in range(MAX_KROKOW + 5):
        z.klik({"rola": "button", "nazwa": f"Dalej {i}"})
    assert len(z.kroki) == MAX_KROKOW and "pierwsze" in z.opis()


def test_ten_sam_adres_po_zalogowaniu_to_nowa_strona_a_licznik_w_tytule_nie():
    z = Zapis()
    z.strona("https://a.example/", "Zaloguj się")
    z.wpis(pole("Login"), "ala")
    z.strona("https://a.example/", "Poczta (3)")
    z.klik({"rola": "link", "nazwa": "Odebrane"})
    z.strona("https://a.example/", "Poczta (4)")
    assert [k.dodatek for k in z.kroki if k.co == "strona"] == ["Zaloguj się", "Poczta (4)"]


class Okno(OknoAplikacji):
    def __init__(self):
        super().__init__("http://127.0.0.1:1", "klucz")
        self.k: dict[str, str] = {}
        self.stany: dict[str, str] = {}
        self.ruchy: list[dict] = []
        self.pytanie: dict | None = None

    def nowa_karta(self, adres="about:blank"):
        self.k[id_ := f"k{len(self.k) + 1}"] = adres
        return id_

    def czekaj(self, *_a, **_k):
        return True

    def karty(self):
        return [{"id": i, "tytul": "Panel", "adres": a} for i, a in self.k.items()]

    def zamknij_karte(self, karta):
        self.k.pop(karta, None)

    def nawiguj(self, karta, adres):
        assert "czeka" not in self.stany.values()  # przejętej karty program nie rusza
        self.k[karta] = adres

    def przejmij(self, karta, powod, opis="", *, pokaz=True, sprawdz=False):
        self.stany[id_ := f"p{len(self.stany) + 1}"] = "czeka"
        self.na = karta
        return {"id": id_, "karta": karta}

    def stan_przejecia(self, id_):
        return self.stany[id_]

    def zakoncz_przejecie(self, id_, stan):
        self.stany[id_] = stan

    def klatka_przejecia(self, id_):
        assert self.stany[id_] == uwaga.CZEKA
        if self.pytanie:
            return {"okienko": self.pytanie}
        obraz = base64.b64encode(self.k[self.na].encode()).decode()
        return {"dane": obraz, "szerokosc": 10, "wysokosc": 10, "adres": self.k[self.na], "tytul": "Panel"}

    def wejscie_przejecia(self, id_, ruch):
        assert self.stany[id_] == uwaga.CZEKA
        self.ruchy.append(ruch)


@pytest.fixture
def okno(monkeypatch):
    o = Okno()
    o.pod: dict = {}  # co jest pod kursorem
    o.lista = {"tekst": "Dział", "opcje": [{"nr": 0, "tekst": "Biuro"}, {"nr": 1, "tekst": "Magazyn"}], "dalej": None}

    def js(_b, _karta, op, **a):
        return {
            "pokaz_rozwin": True,
            "pokaz_lista": o.lista,
            "pokaz_wybierz": a.get("dane", [0, ""])[1] == "Magazyn",
        }.get(op, o.pod)

    monkeypatch.setattr(ps, "_js", js)
    monkeypatch.setattr(ps, "_ktora", lambda _h: np.GLOWNA)
    monkeypatch.setattr(np, "czlowiek_przejmie", lambda: True)
    monkeypatch.setattr(np, "okno", lambda *_a: o)
    yield o
    for p in list(ps._pokazy.values()):
        ps._zamknij(p)


@pytest.fixture
def api():
    return TestClient(utworz_api(), base_url="http://127.0.0.1", client=("127.0.0.1", 5), headers={"X-OpenKamil": "1"})


class Osoba:
    def __init__(self, api, adres="panel.example/start"):
        self.api = api
        r = api.post("/ai/pokaz", json={"adres": adres})
        assert r.status_code == 200, r.text
        self.id = r.json()["id"]
        self.obraz()

    def post(self, co, **c):
        return self.api.post(f"/ai/pokaz/{self.id}/{co}", json=c)

    def obraz(self, mam=""):
        r = self.post("obraz", mam=mam)
        assert r.status_code == 200, r.text
        self.k = r.json()
        return self.k

    def ruch(self, **r):
        return self.post("ruch", nr=self.k["nr"], ruch=r)


def test_caly_pokaz_daje_polecenie_bez_wpisow_i_kasuje_zapis(okno, api, caplog):
    o = Osoba(api)
    assert o.k["strona"] == "panel.example" and o.k["krokow"] == 0
    assert "obraz" not in o.obraz(o.k["skrot"])  # bez zmian: nie wysyłamy drugi raz
    okno.pod = pole("Hasło", poufne=True)
    assert o.ruch(rodzaj="klik", x=0.5, y=0.5).status_code == 200
    assert o.ruch(rodzaj="tekst", tekst=HASLO).status_code == 200
    okno.pod = pole("Klient")
    o.ruch(rodzaj="tekst", tekst="Piekarnia Kłos")
    okno.pod = {"rola": "button", "nazwa": "Wystaw", "pole": False}
    o.ruch(rodzaj="klik", x=0.1, y=0.1)
    assert [r.get("tekst") for r in okno.ruchy if r["rodzaj"] == "tekst"] == [HASLO, "Piekarnia Kłos"]  # strona dostała
    assert o.obraz()["krokow"] == 3
    pokaz = ps._pokazy[o.id]
    r = o.post("koniec", stan="zrobione").json()
    assert not r["pusty"] and "„Wystaw”" in r["polecenie"] and "https://panel.example/start" in r["polecenie"]
    assert HASLO not in r["polecenie"] + caplog.text and "Kłos" not in r["polecenie"] + caplog.text
    assert not ps._pokazy and pokaz.zapis.pusty and not okno.k  # zapis i karty pokazu zniknęły
    assert "czeka" not in okno.stany.values()
    assert o.post("obraz", mam="").status_code == 410


def test_polecenie_z_pokazu_nie_jest_slowami_czlowieka(okno, api):
    o = Osoba(api)
    okno.pod = {"rola": "button", "nazwa": "Zapłać i wyślij"}
    o.ruch(rodzaj="klik", x=0.1, y=0.1)
    tekst = o.post("koniec", stan="zrobione").json()["polecenie"]
    assert polecenia.slowa_czlowieka(tekst) == ""


@pytest.mark.parametrize("stan", ["zrobione", "anulowane"])
def test_pusty_i_przerwany_pokaz_niczego_nie_wysyla(okno, api, stan):
    o = Osoba(api)
    if stan == "anulowane":
        o.ruch(rodzaj="klik", x=0.1, y=0.1)
    assert o.post("koniec", stan=stan).json() == {"pusty": True, "polecenie": None}
    assert not okno.k


def test_lista_rozwija_sie_w_oknie_a_w_zapisie_jest_wybor(okno, api):
    o = Osoba(api)
    okno.pod = {"rola": "select", "nazwa": "Dział", "lista": True}
    o.ruch(rodzaj="klik", x=0.1, y=0.1)
    assert not okno.ruchy  # natywnej listy strony nie widać na obrazie, więc pokazujemy ją sami
    lista = o.obraz()["okienko"]
    assert [x["tekst"] for x in lista["opcje"]] == ["Biuro", "Magazyn"]
    assert o.obraz(o.k["skrot"])["okienko"]["opcje"] is None
    assert o.ruch(rodzaj="okienko", okienko=lista["id"], ok=True, tekst="1").status_code == 200
    assert "okienko" not in o.obraz()
    assert "lista „Dział”: wybrano „Magazyn”" in o.post("koniec", stan="zrobione").json()["polecenie"]


def test_nowa_karta_inny_adres_i_wygasle_przejecie_nie_przerywaja_pokazu(okno, api):
    o = Osoba(api)
    okno.pod = {"rola": "link", "nazwa": "Raport"}
    o.ruch(rodzaj="klik", x=0.1, y=0.1)
    okno.k["k9"] = "https://raporty.example/r"
    assert o.obraz()["strona"] == "raporty.example"
    okno.stany = dict.fromkeys(okno.stany, "wygaslo")
    assert o.obraz()["strona"] == "raporty.example"
    assert o.post("strona", adres="inna.example").status_code == 200
    assert o.ruch(rodzaj="klik", x=0.1, y=0.1).status_code == 503  # klik w obraz sprzed zmiany strony
    assert o.obraz()["strona"] == "inna.example"
    okno.k.pop("k9")
    assert o.obraz()["strona"] == "panel.example"


def test_pytanie_strony_i_zly_ruch(okno, api):
    o = Osoba(api)
    okno.pytanie = {"id": "d1", "typ": "potwierdzenie", "tekst": "Wysłać?", "domyslny": "", "strona": "panel.example"}
    assert o.obraz()["okienko"]["tekst"] == "Wysłać?"
    o.ruch(rodzaj="okienko", okienko="d1", ok=True, tekst="")
    okno.pytanie = None
    assert o.ruch(rodzaj="klik").status_code == 422
    assert "strona zapytała „Wysłać?”: zatwierdzono" in o.post("koniec", stan="zrobione").json()["polecenie"]


def test_bez_okna_aplikacji_jest_nastepny_krok(okno, api, monkeypatch):
    monkeypatch.setattr(np, "czlowiek_przejmie", lambda: False)
    r = api.post("/ai/pokaz", json={"adres": "a.example"}, headers={"Accept-Language": "en"})
    assert r.status_code == 503 and "describe it in a chat" in r.json()["detail"]


def test_z_zewnatrz_nie_ma_pokazu(okno):
    obcy = TestClient(utworz_api(), base_url="http://127.0.0.1", client=("10.0.0.9", 5), headers={"X-OpenKamil": "1"})
    assert obcy.post("/ai/pokaz", json={"adres": "a.example"}).status_code in (401, 403)
    strona = TestClient(utworz_api(), base_url="http://127.0.0.1", client=("127.0.0.1", 5))
    assert strona.post("/ai/pokaz", json={"adres": "a.example"}).status_code == 403
