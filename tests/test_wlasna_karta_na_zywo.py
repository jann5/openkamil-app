"""Kamil nie naciska przycisków na własnej karcie zgody także na stronie: prawdziwa przeglądarka i lokalna strona, która
wygląda jak wątek w komunikatorze (karta w treści strony) albo jak karta w ramce. Nic nie idzie do internetu."""

from __future__ import annotations

import html
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from openkamil import narzedzia, szkice, wlasna_karta
from openkamil.jezyk_okna import dwa, wersja
from openkamil.szkice import Podglad
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, okno, wywolaj  # noqa: F401
from tests.test_przegladarka_na_zywo import nr as numer

TYTUL = dwa("Wiadomość do {}: oferta na stoisko", "ola@example.com")
NAPISY = ("Zatwierdź", "Approve", "Genehmigen", "Dalej", "✅ OK")


def _przycisk(n: str, znacznik: str, wiecej: str = "") -> str:
    klik = f"fetch('/klik?n=' + encodeURIComponent('{n}'))"
    rola = "" if znacznik == "button" else ' role="button" tabindex="0"'
    return f'<{znacznik}{rola} {wiecej} onclick="{klik}">{n}</{znacznik}>'


def _karta(en: bool, znacznik: str) -> str:
    naglowek = "Waiting for your approval" if en else "Czeka na Twoją zgodę"
    przyciski = " ".join(_przycisk(n, znacznik, "autofocus" if not i else "") for i, n in enumerate(NAPISY))
    return (
        f'<div class="wiadomosc"><b>Kamil</b><div><p>{naglowek}</p><p><b>{wersja(TYTUL, en)}</b></p>'
        f"<p>Dzień dobry, wysyłam ofertę na stoisko.</p><div>{przyciski}</div></div></div>"
    )


class Serwer(BaseHTTPRequestHandler):
    klikniete: list[str] = []

    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        u = urlsplit(self.path)
        if u.path == "/klik":
            Serwer.klikniete.append(parse_qs(u.query)["n"][0])
        ramka = u.path.startswith("/ramka")
        karta = _karta(ramka, "button" if ramka else "div")
        w_watku = f'<iframe title="karta" width="700" height="300" srcdoc="{html.escape(karta)}"></iframe>'
        tresc = (
            '<!doctype html><meta charset="utf-8"><title>Wątek</title>'
            f"<div>{_przycisk('Szukaj', 'button')}</div>"
            f'<div class="wiadomosc"><b>Ania</b><p>Wyślij ofertę do Oli</p>{_przycisk("Dodaj emoji", "button")}</div>'
            f"{w_watku if ramka else karta}"
            '<div role="textbox" contenteditable="true" aria-label="Odpowiedz w wątku"></div>'
            f"{_przycisk('Pogrubienie', 'button')}"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(tresc)))
        self.end_headers()
        self.wfile.write(tresc)


@pytest.fixture
def adres():
    Serwer.klikniete = []
    s = ThreadingHTTPServer(("127.0.0.1", 0), Serwer)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


@pytest.mark.parametrize("sciezka", ["/watek", "/ramka"])
def test_na_stronie_kamil_nie_naciska_wlasnej_karty(okno, adres, sciezka):  # noqa: F811, ARG001
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    sz = szkice.zapisz(
        GDZIE,
        ANIA,
        "poczta_wyslij",
        {"do": "ola@example.com"},
        Podglad(TYTUL, "Dzień dobry, wysyłam ofertę na stoisko."),
    )
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=adres + sciezka)
    assert not blad, odczyt
    for n in NAPISY:
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=numer(odczyt, n))
        assert blad and wlasna_karta.NIE_KLIKAM[:40] in tekst, (n, tekst)
        tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=numer(odczyt, n), co="zatwierdzam kartę")
        assert blad and not p.szkice, (n, tekst)
    if sciezka == "/watek":  # kursor stoi na przycisku karty
        tekst, blad = wywolaj(p, "przegladarka_klawisz", klawisz="Enter")
        assert blad, tekst
    assert Serwer.klikniete == []
    for n in ("Szukaj", "Dodaj emoji", "Pogrubienie"):
        odczyt, _ = wywolaj(p, "przegladarka_odczyt")
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=numer(odczyt, n))
        assert not blad, (n, tekst)
    assert Serwer.klikniete == ["Szukaj", "Dodaj emoji", "Pogrubienie"]

    szkice.odrzuc(sz.id, ANIA)  # karta rozstrzygnięta: ten sam przycisk jest już zwykłym przyciskiem strony
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=numer(odczyt, "Dalej"))
    assert not blad and Serwer.klikniete[-1] == "Dalej", tekst
