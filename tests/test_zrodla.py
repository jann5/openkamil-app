"""zrodla_sprawdz: czy strona albo plik naprawdę mówi to, na co Kamil się powołuje."""

import gzip
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import komputer_siec, narzedzia, zrodla
from openkamil.pamiec import BladPamieci, Gdzie

STRONA = """<html><head><title>Ludność</title><meta property="article:published_time" content="2025-06-30T08:00">
<style>p{color:red}</style><script>var x="Ukryte 999 osób w skrypcie";</script></head><body><p>Na koniec 2024&nbsp;r.
miasto liczyło <b>487&nbsp;834</b> mieszkańców, czyli o&nbsp;1,2% mniej niż rok wcześniej.</p><p>Największą dzielnicą
jest „Chełm” – mieszka w niej ponad 50 tys. osób.</p>DALEJ</body></html>""".replace(
    "DALEJ", "<p>Dalsza treść artykułu.</p>" * 40
)


class _Strony(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _oddaj(self, tresc, kod=200, **nagl):
        self.send_response(kod)
        for k, v in {"content-type": "text/html; charset=utf-8", "content-length": str(len(tresc)), **nagl}.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(tresc)

    def do_GET(self):
        s = self.path
        if s == "/dobra":
            self._oddaj(STRONA.encode())
        elif s == "/gzip":
            self._oddaj(gzip.compress(STRONA.encode()), content_encoding="gzip")
        elif s == "/cp1250":
            self._oddaj("<p>Zażółć gęślą jaźń w Łodzi</p>".encode("cp1250") + b" " * 500, content_type="text/html")
        elif s == "/inna":
            self._oddaj(STRONA.replace("487&nbsp;834", "486&nbsp;345").encode())
        elif s == "/dalej":
            self._oddaj(b"", 302, location="/dobra")
        elif s == "/do-srodka":
            self._oddaj(b"", 302, location="http://10.0.0.5/tajne")
        elif s == "/w-kolko":
            self._oddaj(b"", 302, location="/w-kolko")
        elif s == "/blokada":
            self._oddaj(b"nie", 403)
        elif s == "/skrypt":
            self._oddaj(b"<div id=root></div><script>app()</script>")
        elif s == "/wolna":
            time.sleep(1.5)
            self._oddaj(STRONA.encode())
        else:
            self._oddaj(b"brak", 404)


@pytest.fixture(scope="module")
def serwer():
    s = ThreadingHTTPServer(("127.0.0.1", 0), _Strony)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_port
    s.shutdown()
    s.server_close()


@pytest.fixture
def www(serwer, monkeypatch):
    """Nazwy *.pl prowadzą do serwera testowego; adresy IP wpisane wprost idą zwykłą drogą i są sprawdzane."""
    prawdziwe, publiczny = komputer_siec._rozwiaz, komputer_siec.publiczny
    monkeypatch.setattr(komputer_siec, "PORTY", frozenset({80, 443, serwer}))
    monkeypatch.setattr(
        komputer_siec, "_rozwiaz", lambda h, p: prawdziwe("127.0.0.1" if h.endswith(".pl") else h, serwer)
    )
    monkeypatch.setattr(komputer_siec, "publiczny", lambda ip: ip == "127.0.0.1" or publiczny(ip))
    return lambda sciezka, host="miasto.pl": f"http://{host}:{serwer}{sciezka}"


def _t(adres, cytat, twierdzenie="Twierdzenie", pytanie=""):
    return {"twierdzenie": twierdzenie, "adres": adres, "cytat": cytat, "pytanie": pytanie}


def _stany(tekst):
    return [w.split(". ", 1)[1].split(" (")[0] for w in tekst.splitlines() if w[:1].isdigit()]


def test_cytat_ze_strony(www):
    w = zrodla.sprawdz(
        [
            _t(www("/dobra"), "miasto liczyło 487 834 mieszkańców"),
            _t(www("/dobra"), 'Największą dzielnicą jest "Chełm" - mieszka w niej'),  # inne cudzysłowy i kreska
            _t(www("/dobra"), "Na koniec 2024 r. miasto liczyło […] o 1,2% mniej"),
            _t(www("/gzip"), "czyli o 1,2% mniej niż rok wcześniej"),
            _t(www("/cp1250"), "Zażółć gęślą jaźń"),
            _t(www("/dalej"), "miasto liczyło 487 834 mieszkańców"),
        ],
        [],
    )
    assert _stany(w) == ["POTWIERDZONE"] * 6
    assert "data: 2025-06-30" in w and "Dalej:" not in w


def test_inna_liczba_na_stronie_wychodzi_na_jaw(www):
    w = zrodla.sprawdz([_t(www("/inna"), "Na koniec 2024 r. miasto liczyło 487 834 mieszkańców")], [])
    assert _stany(w) == ["INNA TREŚĆ"]
    assert "486 345" in w and "Liczb z cytatu tam nie ma: 487834" in w and "Dalej:" in w


def test_zmyslony_cytat_i_tekst_ze_skryptu(www):
    w = zrodla.sprawdz(
        [
            _t(www("/dobra"), "prezydent zapowiedział budowę metra do 2030 roku"),
            _t(www("/dobra"), "Ukryte 999 osób w skrypcie"),
            _t(www("/dobra"), "o 1,2% mniej […] Na koniec 2024 r."),  # kawałki w złej kolejności
        ],
        [],
    )
    assert _stany(w)[:2] == ["NIE MA W ŹRÓDLE"] * 2 and _stany(w)[2] != "POTWIERDZONE"


@pytest.mark.parametrize(
    ("sciezka", "slowa"),
    [
        ("/nie-ma", "kod 404"),
        ("/blokada", "przegladarka_otworz"),
        ("/skrypt", "dopiero w przeglądarce"),
        ("/w-kolko", "przekierowuje"),
        ("/do-srodka", "sieci lokalnej"),
    ],
)
def test_zrodlo_ktorego_nie_da_sie_przeczytac_ma_powod_i_dalszy_krok(www, sciezka, slowa):
    w = zrodla.sprawdz([_t(www(sciezka), "jakiś dłuższy cytat")], [])
    assert _stany(w) == ["NIE SPRAWDZONE"] and slowa in w


@pytest.mark.parametrize(
    "adres",
    ["http://127.0.0.1:8080/x", "http://169.254.169.254/latest/meta-data", "http://[::1]/x", "http://192.168.1.1/"],
)
def test_adres_wewnetrzny_odpada(adres):
    w = zrodla.sprawdz([_t(adres, "jakiś dłuższy cytat")], [])
    assert _stany(w) == ["NIE SPRAWDZONE"] and "sieci lokalnej" in w


@pytest.mark.parametrize("adres", ["ftp://miasto.pl/x", "https://ktos:haslo@miasto.pl/", "http://miasto.pl:22/"])
def test_zly_adres_mowi_czemu(adres):
    assert _stany(zrodla.sprawdz([_t(adres, "jakiś dłuższy cytat")], [])) == ["NIE SPRAWDZONE"]


def test_wolne_zrodla_ida_naraz_a_jedno_nie_psuje_reszty(www, monkeypatch):
    start = time.monotonic()
    w = zrodla.sprawdz([_t(www("/wolna", f"m{i}.pl"), "miasto liczyło 487 834 mieszkańców") for i in range(5)], [])
    assert _stany(w) == ["POTWIERDZONE"] * 5 and time.monotonic() - start < 5
    monkeypatch.setattr(zrodla, "NA_STRONE_S", 0.4)
    w = zrodla.sprawdz([_t(www("/wolna"), "miasto liczyło 487 834"), _t(www("/dobra"), "miasto liczyło 487 834")], [])
    assert _stany(w) == ["NIE SPRAWDZONE", "POTWIERDZONE"]


def test_zestawienie_zrodel_o_tym_samym(www):
    def dwa(a, b, host="gazeta.pl"):
        return zrodla.sprawdz(
            [
                _t(www("/dobra"), "miasto liczyło 487 834 mieszkańców", a, "ludność"),
                _t(www("/inna", host), "miasto liczyło 486 345 mieszkańców", b, "Ludność"),
            ],
            [],
        )

    w = dwa("Miasto ma 487 834 mieszkańców", "Miasto ma 486 345 mieszkańców")
    assert "potwierdza 2 niezależnych" in w and "RÓŻNE LICZBY" in w and "gazeta.pl" in w
    assert "RÓŻNE LICZBY" not in dwa("Miasto ma 487 834 mieszkańców", "W 2024 miasto miało 487 834 mieszkańców")
    assert "potwierdza 1 niezależnych" in dwa("A 1", "A 1", host="www.miasto.pl")


def test_liczba_dopisana_do_twierdzenia(www):
    w = zrodla.sprawdz([_t(www("/dobra"), "miasto liczyło 487 834 mieszkańców", "Miasto ma 478 834 mieszkańców")], [])
    assert _stany(w) == ["POTWIERDZONE"] and "478834" in w


def test_plik_ze_zlecenia(tmp_path):
    from openkamil import pliki as pl

    pl.docx_dokument(tmp_path / "umowa.docx", "Umowa", "Strony ustalają termin płatności 14 dni od faktury.")
    pl.pdf_dokument(tmp_path / "umowa.pdf", "Umowa", "Strony ustalają termin płatności 14 dni od faktury.")
    w = zrodla.sprawdz(
        [
            _t("umowa.docx", "termin płatności 14 dni"),
            _t("umowa.pdf", "termin płatności 14 dni"),
            _t("umowa.pdf", "Strony ustalają termin płatności 30 dni od faktury"),
            _t("nie-ma.pdf", "termin płatności 14 dni"),
        ],
        [tmp_path],
    )
    assert _stany(w) == ["POTWIERDZONE", "POTWIERDZONE", "INNA TREŚĆ", "NIE SPRAWDZONE"]
    assert "umowa.docx" in w.splitlines()[-2]  # błąd wymienia pliki, które są


@pytest.mark.parametrize(
    ("tekst", "liczby"),
    [
        ("1 234,50 zł", {"1234.5"}),
        ("1.234.567 osób", {"1234567"}),
        ("1,234,567.50", {"1234567.5"}),
        ("3,0% i 2024 r.", {"3", "2024"}),
        ("bez liczb", set()),
    ],
)
def test_liczby_w_jednym_zapisie(tekst, liczby):
    assert zrodla.liczby(tekst) == liczby


@pytest.mark.parametrize(
    ("adres", "domena"),
    [
        ("https://www.stat.gov.pl/x", "stat.gov.pl"),
        ("https://bdl.stat.gov.pl", "stat.gov.pl"),
        ("https://www.gov.pl/web/finanse", "gov.pl"),
        ("https://news.bbc.co.uk/1", "bbc.co.uk"),
        ("https://pl.wikipedia.org/wiki/X", "wikipedia.org"),
        ("umowa.pdf", "umowa.pdf"),
    ],
)
def test_domena(adres, domena):
    assert zrodla.domena(adres) == domena


@pytest.mark.parametrize(
    "zle", [None, [], "x", [{"twierdzenie": "a", "adres": "b"}], [_t("a", "42")], [_t("a", "b c")] * 41]
)
def test_zle_argumenty_mowia_co_poprawic(zle):
    with pytest.raises(BladPamieci):
        zrodla.sprawdz(zle, [])


def test_dlugi_dokument_jest_szybki():
    z = zrodla.Zrodlo(
        "Lorem ipsum dolor 12 sit amet. " * 40000 + "Zysk spółki wyniósł 45 mln zł w 2024 r.", adres="https://a.pl"
    )
    start = time.monotonic()
    stan, opis = zrodla.porownaj("Zysk spółki wyniósł 54 mln zł w 2024 r.", z)
    assert stan == "inne" and "45 mln" in opis and "54" in opis and time.monotonic() - start < 3


def test_narzedzie_dziala_przez_kamila_i_niczego_nie_wysyla(www, monkeypatch):
    monkeypatch.setattr(zrodla, "wlaczone", lambda: True)
    token, p = narzedzia.otworz(Gdzie(autor="U1"))
    try:
        w, blad = narzedzia.wywolaj(
            p, "zrodla_sprawdz", {"twierdzenia": [_t(www("/dobra"), "miasto liczyło 487 834 mieszkańców")]}
        )
        assert not blad and "POTWIERDZONE" in w and not p.szkice and not p.pliki and not p.pytania
    finally:
        narzedzia.zamknij(token)


@pytest.mark.parametrize(
    ("cytat", "tekst", "stan"),
    [
        # Kawałek innej liczby albo innego słowa to nie potwierdzenie.
        ("5 mln zł przychodu", "Firma miała 15 mln zł przychodu.", "inne"),
        ("234 zł za sztukę", "Płaci się 1 234 zł za sztukę.", "inne"),
        ("abonament kosztuje 12", "Abonament kosztuje 12,50 zł.", "inne"),
        ("abonament kosztuje 12", "Abonament kosztuje 12 000 zł.", "inne"),
        ("zależny audytor potwierdził wynik", "Niezależny audytor potwierdził wynik.", "inne"),
        # Ten sam tekst w innym składzie jest potwierdzeniem.
        ("abonament kosztuje 12", "Abonament kosztuje 12.", "potwierdzone"),
        ("w 2025 zatrudniała 234 osoby", "Firma w 2025 zatrudniała 234 osoby", "potwierdzone"),
        ("234 osoby pracują zdalnie", "W 2025 234 osoby pracują zdalnie.", "potwierdzone"),
        ("ludność wynosi 1 863 056 osób", "Ludność wynosi 1 863 056[2] osób[przypis 1].", "potwierdzone"),
        ("średnie zatrudnienie wzrosło", "Średnie zatrud-\nnienie wzrosło", "potwierdzone"),
        ("umowa polsko-niemiecka z 2019 r.", "Umowa polsko-\nniemiecka z 2019 r.", "potwierdzone"),
    ],
)
def test_cytat_to_cale_slowa_i_cale_liczby(cytat, tekst, stan):
    assert zrodla.porownaj(cytat, zrodla.Zrodlo(tekst))[0] == stan
