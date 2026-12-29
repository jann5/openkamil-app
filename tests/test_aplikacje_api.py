"""Zwykłe API z kluczem w sejfie: odczyt od razu, zmiana przez kartę, klucz tylko pod adres aplikacji i poza modelem."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia, rutyny_api, szkice
from openkamil.aplikacje import narzedzia_aplikacji as na
from openkamil.aplikacje import rdzen, rest, skutki
from openkamil.config import ustawienia
from openkamil.wiedza import mcp
from tests.test_aplikacje import call, klient_api, obcy, praca  # noqa: F401

KLUCZ = "tajny-klucz-987"


class Api:
    def __init__(self, naglowek="X-Api-Key", wartosc=KLUCZ):
        self.zadania: list[tuple[str, str, str, str]] = []
        api = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _obsluz(self):
                cialo = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                api.zadania.append((self.command, self.path, cialo, self.headers.get("Content-Type") or ""))
                sciezka = self.path.split("?")[0]
                if sciezka == "/v1/przenies":
                    return self._odp(302, {}, {"Location": "https://zly.example/?k=" + wartosc})
                if sciezka == "/v1/cisza":
                    return self.connection.close()  # żądanie doszło, odpowiedzi nie ma
                if sciezka == "/v1/awaria":
                    return self._odp(502, {"blad": "zepsute"})
                if self.headers.get(naglowek) != wartosc:
                    return self._odp(401, {"blad": "zły klucz " + str(self.headers.get(naglowek))})
                if sciezka == "/v1/me":
                    return self._odp(200, {"kto": "Ada", "echo": wartosc}, {"Link": '</v1/me?s=2>; rel="next"'})
                if sciezka == "/v1/brak":
                    return self._odp(404, {"blad": "nie ma"})
                return self._odp(200, {"ok": self.command, "tresc": cialo})

            def _odp(self, kod, d, nag=None):
                b = json.dumps(d, ensure_ascii=False).encode()
                self.send_response(kod)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                for k, v in (nag or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(b)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _obsluz

        self.serwer = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.baza = f"http://127.0.0.1:{self.serwer.server_address[1]}/v1"
        threading.Thread(target=self.serwer.serve_forever, daemon=True).start()

    def zamknij(self):
        self.serwer.shutdown()
        self.serwer.server_close()


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(mcp, "LOKALNE_HTTP", True)
    monkeypatch.setattr(na, "_pamiec", None)
    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: ("T", "U"))
    a = Api()
    yield a
    a.zamknij()


def dodaj(api, **k):
    pola = {"klucz": KLUCZ, "naglowek": "X-Api-Key", "sprawdz": "/me", "opis": "Klienci i faktury"} | k
    return rdzen.dodaj("CRM", api.baza, osoba="wlasciciel", kto="slack:T:U", rodzaj="api", **pola)


def test_odczyt_od_razu_klucz_poza_modelem_i_plikiem(api, praca):  # noqa: F811
    w, d = dodaj(api)
    assert w["polaczona"] and w["rodzaj"] == "api" and "przyjął klucz" in d.tekst
    wynik, blad = call(praca, "crm__pobierz", sciezka="/me", parametry={"limit": 5, "aktywny": True})
    assert not blad and "Ada" in wynik and "Następna strona" in wynik
    assert api.zadania[-1][:2] == ("GET", "/v1/me?limit=5&aktywny=true")
    plik = (ustawienia().katalog_danych / rdzen.PLIK).read_text()
    assert KLUCZ not in wynik + plik + json.dumps(klient_api().get("/ai/aplikacje").json())
    wynik, blad = call(praca, "crm__pobierz", sciezka="/brak")
    assert blad and "404" in wynik
    wynik, blad = call(praca, "crm__pobierz", sciezka="/przenies")
    assert blad and "302" in wynik and KLUCZ not in wynik
    assert "Klienci i faktury" in next(n for n in na.dynamiczne() if n.nazwa == "crm__pobierz").opis
    ile = len(api.zadania)
    assert "Ada" not in call(obcy(), "crm__pobierz", sciezka="/me")[0] and len(api.zadania) == ile


@pytest.mark.usefixtures("najpierw_karta")
def test_zmiana_i_usuwanie_tylko_przez_karte(api, praca):  # noqa: F811
    dodaj(api)
    ile = len(api.zadania)
    wynik, blad = call(praca, "crm__wyslij", metoda="POST", sciezka="/klienci", tresc={"imie": "Ola"})
    assert not blad and len(api.zadania) == ile
    sz = szkice.szkic(praca.szkice[-1])
    assert "(POST)" in sz.tytul and "/v1/klienci" in sz.podglad and "Ola" in sz.podglad
    assert szkice.zatwierdz(sz.id, "slack:T:U").ok
    assert api.zadania[-1][:2] == ("POST", "/v1/klienci") and "Ola" in api.zadania[-1][2]
    narz = {n.nazwa: n for n in na.dynamiczne()}
    assert not narz["crm__usun"].tylko_karta and not narz["crm__wyslij"].tylko_karta
    # Zły argument wraca do Kamila od razu, bez karty.
    wynik, blad = call(praca, "crm__wyslij", metoda="GET", sciezka="/klienci")
    assert blad and "pobierz" in wynik
    tekst, blad = rdzen.wywolaj_narzedzie("crm", "wyslij", {"metoda": "PUT", "sciezka": "/k/1", "tresc": {"a": "ż"}})
    assert not blad and api.zadania[-1][:2] == ("PUT", "/v1/k/1") and json.loads(api.zadania[-1][2]) == {"a": "ż"}
    rdzen.wywolaj_narzedzie("crm", "wyslij", {"metoda": "POST", "sciezka": "/k", "tresc": {"a": 1}, "formularz": True})
    assert api.zadania[-1][2] == "a=1" and "urlencoded" in api.zadania[-1][3]


@pytest.mark.parametrize(
    "sciezka",
    ["https://zly.example/v1/me", "/../admin", "/%2e%2e/admin", "/%252e%252e/admin", "/a b", "/a#b", "/a\r\nX: y"],
)
def test_klucz_nie_wychodzi_poza_adres_aplikacji(sciezka):
    with pytest.raises(mcp.BladWiedzy):
        rest.pelny_adres("https://api.example.com/v1", sciezka)


def test_adresy():
    f = rest.pelny_adres
    assert f("https://a.example/v1", "/x?y=1", {"z": [1, 2]}) == "https://a.example/v1/x?y=1&z=1&z=2"
    assert f("https://a.example/v1/", "https://a.example/v1/x") == "https://a.example/v1/x"
    assert f("https://a.example/v1", "") == "https://a.example/v1"
    with pytest.raises(mcp.BladWiedzy):
        f("https://a.example/v1", "https://a.example/v10/x")


@pytest.mark.parametrize(
    ("sciezka", "tresc", "czyta"),
    [
        ("/contacts/search", {"q": "Ada"}, True),
        ("/databases/1/query", {"filter": {"a": 1}}, False),  # takie miejsce bywa poleceniem SQL: przez kartę
        ("/database/query", {"query": "drop table klienci"}, False),
        ("/graphql", {"query": "{ me { id } }"}, True),
        ("/graphql", {"query": "mutation { usun(id: 1) }"}, False),
        ("/contacts", {"imie": "Ola"}, False),
    ],
)
def test_post_jako_odczyt_tylko_do_wyszukiwania(sciezka, tresc, czyta):
    a = {"sciezka": sciezka, "tresc": tresc}
    if czyta:
        assert rest.przygotuj("https://a.example", "pobierz", a)[0] == "POST"
    else:
        with pytest.raises(mcp.BladWiedzy, match="wyslij"):
            rest.przygotuj("https://a.example", "pobierz", a)


def test_naglowki_modelu_nie_podmienia_klucza():
    dostep = {"X-Api-Key": KLUCZ}
    assert rest._naglowki({"Api-Version": "2"}, dostep) == {"Api-Version": "2", "X-Api-Key": KLUCZ}
    for zly in ("x-api-key", "Authorization", "Host", "Cookie"):
        with pytest.raises(mcp.BladWiedzy):
            rest._naglowki({zly: "x"}, dostep)


def test_zapis_klucza_w_naglowku():
    f = rdzen.naglowki_klucza
    assert f("abc") == {"Authorization": "Bearer abc"}
    assert f("abc", "Authorization: Token") == {"Authorization": "Token abc"}
    assert f("ola:haslo", "Authorization: Basic") == {"Authorization": "Basic b2xhOmhhc2xv"}
    assert f("abc", "X-Api-Key") == {"X-Api-Key": "abc"}


def test_kamil_przygotowuje_a_czlowiek_wpisuje_tylko_klucz(api, praca):  # noqa: F811
    a = {"adres": api.baza, "nazwa": "CRM", "api": True, "naglowek": "X-Api-Key", "sprawdz": "/me", "opis": "Klienci"}
    p = na._podglad_podlacz(praca, a)
    assert "API CRM" in p.tytul and api.baza in p.tekst
    tekst = na._podlacz(praca, a)
    assert "Wpisz klucz" in tekst and api.zadania == []  # bez klucza nic jeszcze nie wysyłamy
    assert not rdzen.lista()[0]["polaczona"] and na.dynamiczne() == []
    assert "czeka na klucz" in na._lista(praca, {})
    k = klient_api()
    zly = k.put("/ai/aplikacje/crm/klucz", json={"klucz": "zly-klucz-1"})
    assert zly.status_code == 400 and "Nie zapisałem" in zly.json()["detail"] and zly.headers["X-Krok"] == "klucz"
    ok = k.put("/ai/aplikacje/crm/klucz", json={"klucz": KLUCZ})
    assert ok.status_code == 200 and ok.json()["aplikacja"]["polaczona"] and KLUCZ not in ok.text
    assert not call(praca, "crm__pobierz", sciezka="/me")[1]
    # Zły nowy klucz nie psuje działającego połączenia.
    assert k.put("/ai/aplikacje/crm/klucz", json={"klucz": "zly-klucz-2"}).status_code == 400
    assert rdzen.testuj("crm").stan == "ok"


def test_proba_mowi_wprost_gdy_klucza_nie_da_sie_potwierdzic(api):
    assert "przyjął klucz" in rest.rozpoznaj(api.baza, {"X-Api-Key": KLUCZ}, None).tekst
    assert rest.rozpoznaj(api.baza, {"X-Api-Key": "zly-klucz"}, "/me").stan == "odrzucony"
    assert rest.rozpoznaj(api.baza, {"X-Api-Key": KLUCZ}, "/brak").stan == "zly_adres"
    d = rest.rozpoznaj(api.baza, {"X-Api-Key": KLUCZ}, "/przenies")
    assert d.stan == "zly_adres"


# --- żądanie, które coś zmienia, nie udaje odczytu ------------------------------------------------------------------------
@pytest.mark.parametrize(
    "a",
    [
        {"sciezka": "/chat.postMessage?channel=C&text=x"},
        {"sciezka": "/chat.postMessage", "parametry": {"channel": "C"}},
        {"sciezka": "/klienci/7/delete"},
        {"sciezka": "/klienci/7%2Fdelete"},
        {"sciezka": "/klienci:cancel"},
        {"sciezka": "/sendInvoice"},
        {"sciezka": "/rest", "parametry": {"method": "photos.delete"}},
        {"sciezka": "/klienci", "parametry": {"_method": "DELETE"}},
        {"sciezka": "/klienci", "naglowki": {"X-HTTP-Method-Override": "DELETE"}},
        {"sciezka": "/klienci", "naglowki": {"X-Method-Override": "DELETE"}},
        {"sciezka": "/klienci/search", "tresc": {"q": "a", "_method": "DELETE"}},
        {"sciezka": "/graphql", "parametry": {"query": "mutation { usun(id: 1) }"}},
        {"sciezka": "/graphql?query=%7B%20me%20%7D"},
        {"sciezka": "/v1/graphql.json", "tresc": {"query": "mutation { usun(id: 1) }"}},
    ],
)
def test_pobierz_nie_zmienia_danych(a):
    with pytest.raises(mcp.BladWiedzy, match="wyslij"):
        rest.przygotuj("https://a.example/v1", "pobierz", a)


@pytest.mark.parametrize(
    "sciezka",
    ["/posts", "/post/12", "/repos/a/b/issues", "/orders/3", "/payments/12", "/users/me/settings", "/GetOrder"]
    + ["/exchangerates/rates/a/eur", "/schedule", "/store/3", "/updates", "/blog/how-to-delete-files/comments"],
)
def test_zwykly_odczyt_przechodzi(sciezka):
    assert rest.przygotuj("https://a.example/v1", "pobierz", {"sciezka": sciezka})[0] == "GET"


def test_get_ktory_cos_robi_idzie_przez_karte(api, praca):  # noqa: F811
    dodaj(api)
    ile = len(api.zadania)
    wynik, blad = call(praca, "crm__pobierz", sciezka="/chat.postMessage?text=x")
    assert blad and "wyslij" in wynik
    assert not call(praca, "crm__wyslij", metoda="GET", sciezka="/chat.postMessage?text=x")[1]
    assert len(api.zadania) == ile
    assert szkice.zatwierdz(praca.szkice[-1], "slack:T:U").ok
    assert api.zadania[-1][:2] == ("GET", "/v1/chat.postMessage?text=x")


# --- usunięcie i pieniądze: skutek z adresu i pól ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sciezka", "tresc", "karta"),
    [
        ("/refunds", {"kwota": 10}, True),
        ("/klienci/7/delete", {}, True),
        ("/platnosci/payments", {"kwota": 10}, True),
        ("/subscriptions/1/cancel", None, True),
        ("/rest", {"action": "delete", "id": 1}, True),
        ("/arkusz:batchUpdate", {"requests": [{"deleteSheet": {"sheetId": 1}}]}, True),
        ("/strony/1", {"deleted": True}, True),
        ("/graphql", {"query": "mutation { deleteUser(id: 1) { id } }"}, True),
        ("/strony/1", {"deleted": False, "tytul": "x"}, False),
        ("/klienci", {"imie": "Ola", "notatka": "delete me"}, False),
        ("/graphql", {"query": "mutation { addUser(name: 1) { id } }"}, False),
    ],
)
def test_usuniecie_i_pieniadze_to_ryzyko(sciezka, tresc, karta):
    adres = rest.pelny_adres("https://a.example/v1", sciezka)
    assert bool(skutki.skutek("wyslij", {"tresc": tresc}, adres=adres).ryzyko) is karta


def test_zgoda_slowami_nie_zwraca_pieniedzy(api, praca):  # noqa: F811
    from dataclasses import replace

    dodaj(api)
    p = replace(praca, slowa=("zwróć pieniądze klientowi Nowak i dodaj klienta Ola",))
    ile = len(api.zadania)
    zwrot = {"metoda": "POST", "sciezka": "/refunds", "tresc": {"kwota": 10}}
    call(p, "crm__wyslij", **zwrot, zgoda_czlowieka="zwróć pieniądze klientowi Nowak")
    assert len(api.zadania) == ile and len(p.szkice) == 1
    wynik, _ = narzedzia.wywolaj(
        p, "szkice_zatwierdz", {"szkice": [p.szkice[0]], "zgoda_czlowieka": "zwróć pieniądze klientowi Nowak"}
    )
    assert len(api.zadania) == ile, wynik
    # Model nie ustawi ani nie zdejmie tego znacznika sam.
    assert call(p, "crm__wyslij", **zwrot, _tylko_karta=False)[1]
    assert szkice.zatwierdz(p.szkice[0], "slack:T:U").ok and api.zadania[-1][:2] == ("POST", "/v1/refunds")


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("sciezka", ["/cisza", "/awaria"])
def test_po_zmianie_bez_odpowiedzi_najpierw_sprawdzenie(api, praca, sciezka):  # noqa: F811
    dodaj(api)
    call(praca, "crm__wyslij", metoda="POST", sciezka=sciezka, tresc={"a": 1})
    w = szkice.zatwierdz(praca.szkice[-1], "slack:T:U")
    assert w.niepewne and "narzędziem do odczytu" in w.tekst_dla_modelu  # nie pójdzie drugi raz
    assert "narzędziem do odczytu" not in w.tekst and "„sprawdź”" in w.tekst
    assert not w.ok and "Nie wiadomo, czy zmiana doszła" in w.tekst and "Spróbuj za chwilę" not in w.tekst
    wynik, blad = call(praca, "crm__pobierz", sciezka=sciezka)
    assert blad and "Nie wiadomo" not in wynik  # odczyt można ponowić bez obaw


# --- czyja to aplikacja -----------------------------------------------------------------------------------------------------
def test_klucz_do_cudzej_aplikacji_wymaga_potwierdzenia(api):
    rdzen.dodaj(
        "CRM Oli", api.baza, osoba="slack:T:U2", kto="slack:T:U2", rodzaj="api", bez_klucza=True, naglowek="X-Api-Key"
    )
    k = klient_api()
    a = k.get("/ai/aplikacje").json()["aplikacje"][0]
    assert a["cudza"] and "U2" in a["kto"]
    r = k.put(f"/ai/aplikacje/{a['id']}/klucz", json={"klucz": KLUCZ})
    assert r.status_code == 409 and "inna osoba" in r.json()["detail"] and api.zadania == []
    assert not rdzen.lista()[0]["polaczona"]
    r = k.put(f"/ai/aplikacje/{a['id']}/klucz", json={"klucz": KLUCZ, "dla_innej_osoby": True})
    assert r.status_code == 200 and r.json()["aplikacja"]["polaczona"]
    # Ten sam adres właściciel dodaje u siebie osobno, a jego zlecenia biorą jego aplikację.
    dodaj(api)
    assert [x["cudza"] for x in rdzen.lista()].count(False) == 1


# --- klucz poza adresem i poprawki przed wpisaniem klucza -----------------------------------------------------------------------
def test_klucz_w_parametrze_adresu(api, praca):  # noqa: F811
    with pytest.raises(mcp.BladWiedzy, match=r"\?appid"):
        rest.bez_klucza_w_adresie("https://a.example/v1?appid=123")
    rest.bez_klucza_w_adresie("https://a.example/v1?wersja=2")
    dostep = {"?appid": "klucz z/plusem+"}
    assert rest._z_kluczem("https://a.example/x?q=1", dostep)[0] == "https://a.example/x?q=1&appid=klucz+z%2Fplusem%2B"
    with pytest.raises(mcp.BladWiedzy):
        rest._z_kluczem("https://a.example/x?APPID=moj", dostep)
    assert "plusem" not in rest.zamaz("adres ?appid=klucz+z%2Fplusem%2B i klucz z/plusem+", dostep)
    with pytest.raises(mcp.BladWiedzy):
        rdzen.naglowek_klucza("?appid")  # serwer MCP: tylko nagłówek


def test_poprawka_aplikacji_ktora_czeka_na_klucz(api, praca):  # noqa: F811
    a = {"adres": api.baza, "nazwa": "CRM", "api": True, "naglowek": "X-Zly", "sprawdz": "/zle"}
    na._podglad_podlacz(praca, a)
    na._podlacz(praca, a)
    dobre = a | {"naglowek": "X-Api-Key", "sprawdz": "/me"}
    na._podglad_podlacz(praca, dobre)
    na._podlacz(praca, dobre)
    assert len(rdzen.lista()) == 1
    assert klient_api().put("/ai/aplikacje/crm/klucz", json={"klucz": KLUCZ}).status_code == 200
    with pytest.raises(mcp.BladWiedzy):  # działającej nie nadpisze
        na._podlacz(praca, a)


def test_polskie_litery_w_adresie(api, praca):  # noqa: F811
    dodaj(api)
    assert not call(praca, "crm__pobierz", sciezka="/miasta/Łódź?ulica=Żółta")[1]
    assert api.zadania[-1][1] == "/v1/miasta/%C5%81%C3%B3d%C5%BA?ulica=%C5%BB%C3%B3%C5%82ta"
