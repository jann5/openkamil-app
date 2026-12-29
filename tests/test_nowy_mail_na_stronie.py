"""„Gdy przyjdzie nowy mail” bez podłączonej skrzynki: listę na stronie poczty czyta kod, a model rusza po zmianie.

Strony poczty są lokalne (127.0.0.1) i udają różne układy; żaden test nie wchodzi na prawdziwą pocztę."""

import json
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from openkamil import rutyny
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import Przegladarka
from openkamil.rutyny import poczta_na_stronie as pns
from openkamil.rutyny import warunki
from openkamil.rutyny.pora import CO_MINUT, Pora
from tests.okno_na_zywo import brak_okna
from tests.test_przegladarka_na_zywo import BINARKA, pytestmark  # noqa: F401
from tests.test_rutyny import START, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_poczta import _api, nowe_maile, zegar  # noqa: F401

GMAIL = "mail.google.com"
W = {"rodzaj": "poczta", "strona": True}


def mail(nr, tekst="Faktura", *maile):
    return {"id": f"m{nr}", "tekst": tekst, "maile": list(maile)}


class Okno:
    """Ukryte okno: `lista` to wiersze na stronie poczty."""

    def __init__(self):
        self.aktywna, self.lista, self.host, self.otwarte, self.zamkniete = "praca", [], GMAIL, [], []
        self.inne, self.karta, self.psuje = None, 0, False  # Outlook: druga karta listy i ta, która jest wybrana

    def nowa_karta(self, adres):
        self.aktywna = f"k{len(self.otwarte)}"
        self.otwarte.append(adres)
        return self.aktywna

    def js(self, _karta, op, przelacz=None):
        assert op == "lista_maili"
        if przelacz is not None and not self.psuje:
            self.karta = przelacz
        wiersze, karty = (self.lista, self.inne)[self.karta], [self.karta == 0, self.karta == 1]
        return {
            "adres": f"https://{self.host}/mail/u/0/",
            "wiersze": wiersze,
            "karty": [] if self.inne is None else karty,
        }

    def zamknij_karte(self, karta):
        self.zamkniete.append(karta)


@pytest.fixture
def okno(monkeypatch):
    b = Okno()
    pns._ostatnie.clear()
    pns._puste.clear()
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    monkeypatch.setattr(npz, "w_aplikacji", lambda: True)
    monkeypatch.setattr(npz, "okno", lambda *_a: b)
    monkeypatch.setattr(wybor, "z_kontami", lambda **_k: [{"id": "glowna"}])
    monkeypatch.setattr(wybor, "konta", lambda _id: [{"strona": GMAIL, "login": ""}, {"strona": "facebook.com"}])
    monkeypatch.setattr(pns, "SWIEZE_S", -1.0)  # zawsze od nowa, także gdy zegar nie zdążył drgnąć
    monkeypatch.setattr(pns, "CZAS_STRONY_S", 0.05)
    monkeypatch.setattr(pns, "CZAS_KARTY_S", 0.05)
    # Bez przerw tylko ten plik: kolejka i czekanie w testach muszą oddawać czas innym wątkom.
    monkeypatch.setattr(pns, "time", SimpleNamespace(monotonic=time.monotonic, sleep=lambda _s: None))
    return b


def test_nowy_mail_na_stronie_rusza_zadanie_a_cisza_nic_nie_kosztuje(zegar, okno):  # noqa: F811
    okno.lista = [mail(2), mail(1)]
    wynik, blad = nowe_maile("gdy przyjdzie nowy mail, daj mi znać")
    assert not blad and pns.OSOBIE_NOWE in wynik, wynik
    assert "15" in rutyna(1).pora and warunki.z_tekstu(rutyna(1).warunek) == W
    zegar.przewin(START + timedelta(hours=3))
    assert zegar.wykonawca.zlecenia == []
    okno.lista = [mail(3, "Acme Faktura 7"), mail(2), mail(1)]
    zegar.przewin(START + timedelta(hours=6))
    (zl,) = zegar.wykonawca.zlecenia
    assert "Acme Faktura 7" in f"{zl}" and "poczta_szukaj" not in f"{zl}"
    assert "Acme" not in (rutyna(1).warunek_stan or "")  # w bazie same skróty
    assert okno.aktywna == "praca" and len(okno.zamkniete) == len(okno.otwarte) > 5


def test_aplikacja_tez_zaklada_z_lista_maili(zegar, okno, monkeypatch):  # noqa: F811
    okno.lista = [mail(1)]
    cialo = {"tresc": "raport", "gdzie": "aplikacja", "obserwuj": {"rodzaj": "poczta", "od": "acme.pl"}}
    odp = _api(monkeypatch).post("/ai/rutyny", json=cialo)
    assert odp.status_code == 201, odp.text
    assert warunki.z_tekstu(rutyna(1).warunek) == W | {"od": "acme.pl"} and "15" in rutyna(1).pora
    assert odp.json()["obserwuje"]["od"] == "acme.pl" and pns.OSOBIE_NOWE in odp.json()["potwierdzenie"]


@pytest.mark.parametrize(
    ("przed", "teraz", "rusza"),
    [
        ([2, 1], [2, 1], False),
        ([2, 1], [3, 2, 1], True),
        ([3, 2, 1], [2, 1, 0], False),  # skasowany albo zarchiwizowany: z dołu wchodzi stary
        ([9, 2, 1], [9, 3, 2, 1], True),  # przypięty na górze nie zasłania nowego
        ([2, 1], [6, 5, 4, 3], True),  # przyszło więcej, niż mieści lista
    ],
)
def test_nowy_to_ten_nad_znanymi(okno, przed, teraz, rusza):
    okno.lista = [mail(i) for i in przed]
    stan = warunki.odcisk(W)
    okno.lista = [mail(i) for i in teraz]
    assert warunki.rusza(W, stan, warunki.odcisk(W)) is rusza


@pytest.mark.parametrize(
    ("w", "nowy", "rusza"),
    [
        ({"temat": "faktura"}, mail(3, "Ania Obiad"), False),
        ({"temat": "FAKTURA"}, mail(3, "Ania Faktura za maj"), True),
        ({"od": "acme.pl"}, mail(3, "Ania", "ania@inna.pl"), False),
        ({"od": "acme.pl"}, mail(3, "Biuro", "biuro@acme.pl"), True),
        ({"od": "acme.pl"}, mail(3, "Biuro"), True),  # strona nie pokazuje adresów: rozstrzyga model
        ({"od": "Ania"}, mail(3, "Anna Nowak", "an@inna.pl"), True),  # imię: rozstrzyga model
    ],
)
def test_odsiewa_tylko_pewne(okno, w, nowy, rusza):
    okno.lista = [mail(1)]
    stan = warunki.odcisk(W | w)
    okno.lista = [nowy, mail(1)]
    assert warunki.rusza(W, stan, warunki.odcisk(W | w)) is rusza


@pytest.mark.parametrize("co", ["pusto", "wylogowana", "zapomniana"])
def test_bez_listy_model_zaglada_sam_co_godzine(okno, monkeypatch, co):
    okno.lista = [mail(1)]
    stan = warunki.odcisk(W)
    if co == "pusto":
        okno.lista = []
    elif co == "wylogowana":
        okno.host = "accounts.google.com"
    else:
        monkeypatch.setattr(wybor, "konta", lambda _id: [])
    godzina = datetime(2026, 1, 5, 9, 0)
    monkeypatch.setattr(pns, "_teraz", lambda: godzina)
    assert not warunki.rusza(W, stan, warunki.odcisk(W))  # raz mogła się tylko długo wczytywać
    drugi = warunki.odcisk(W)
    assert warunki.rusza(W, stan, drugi)
    assert not warunki.rusza(W, drugi, warunki.odcisk(W))
    godzina += timedelta(hours=1)
    assert warunki.rusza(W, drugi, warunki.odcisk(W))


def test_zajeta_przegladarka_czeka_do_nastepnego_razu(okno, monkeypatch):
    okno.lista = [mail(1)]
    stan = warunki.odcisk(W)
    okno.lista = [mail(2), mail(1)]
    monkeypatch.setattr(pns, "CZAS_OKNA_S", 0.01)
    trzyma, puszcza = threading.Event(), threading.Event()

    def praca():
        with npz._blokada:
            trzyma.set()
            puszcza.wait(5)

    watek = threading.Thread(target=praca)
    watek.start()
    trzyma.wait(5)
    zajete = [warunki.odcisk(W) for _ in range(3)]
    puszcza.set()
    watek.join()
    assert not any(warunki.rusza(W, stan, z) for z in zajete)
    assert warunki.rusza(W, stan, warunki.odcisk(W))  # nic nie zginęło


def test_okno_nie_odpowiada_nie_jest_zmiana(okno, monkeypatch):
    okno.lista = [mail(1)]
    stan = warunki.odcisk(W)

    def nie(*_a):
        raise BladCDP("okno zamknięte")

    monkeypatch.setattr(okno, "nowa_karta", nie)
    assert not warunki.rusza(W, stan, warunki.odcisk(W))


def test_bez_znanej_poczty_i_poza_aplikacja_po_staremu(okno, monkeypatch):
    monkeypatch.setattr(wybor, "konta", lambda _id: [{"strona": "facebook.com"}])
    assert pns.warunek() is None
    monkeypatch.undo()
    monkeypatch.setattr(npz, "wlaczone_w_aplikacji", lambda: False)
    assert pns.warunek() is None


def test_dawny_warunek_skrzynki_dziala_po_staremu():
    assert warunki.rusza({"rodzaj": "poczta"}, "1:a", "2:b") and not warunki.rusza({"rodzaj": "poczta"}, "1:a", "1:a")


# --- Outlook: „Priorytetowe” i „Inne” ---------------------------------------------------------------------------------
@pytest.fixture
def outlook(okno, monkeypatch):
    okno.host, okno.lista, okno.inne = "outlook.live.com", [mail(2), mail(1)], [mail(11, "Sklep Rabat")]
    monkeypatch.setattr(wybor, "konta", lambda _id: [{"strona": okno.host, "login": ""}])
    return okno


@pytest.mark.parametrize("wybrana", [0, 1])
def test_mail_z_karty_inne_tez_rusza(outlook, wybrana):
    outlook.karta = wybrana  # poczta pamięta, na której karcie człowiek ją zostawił
    stan = warunki.odcisk(W)
    assert outlook.karta == wybrana and not warunki.rusza(W, stan, warunki.odcisk(W)) and pns.o_kartach() == ""
    outlook.karta = 1 - wybrana
    assert warunki.odcisk(W) == stan
    outlook.inne = [mail(12, "Urząd Decyzja"), *outlook.inne]
    teraz = warunki.odcisk(W)
    assert warunki.rusza(W, stan, teraz) and "Urząd Decyzja" in pns.nota(stan, teraz)
    assert "Rabat" not in pns.nota(stan, teraz) and "Priorytetowe" not in pns.nota(stan, teraz)


def test_pusta_karta_inne_to_nie_brak_karty(outlook):
    outlook.inne = []
    stan = warunki.odcisk(W)
    assert pns.o_kartach() == "" and not warunki.rusza(W, stan, warunki.odcisk(W))
    outlook.inne = [mail(12)]
    assert warunki.rusza(W, stan, warunki.odcisk(W))


@pytest.mark.parametrize("co", ["psuje", "jedna"])
def test_bez_karty_inne_osoba_wie_ze_widac_tylko_priorytetowe(zegar, outlook, co):  # noqa: F811
    outlook.psuje, outlook.inne = co == "psuje", outlook.inne if co == "psuje" else None
    wynik, blad = nowe_maile("gdy przyjdzie nowy mail, daj mi znać")
    assert not blad and (pns.TYLKO_PRIORYTETOWE if co == "psuje" else pns.JEDNA_LISTA) in wynik, wynik
    stan = warunki.odcisk(W)
    drugi = warunki.odcisk(W)
    # Karty nie da się otworzyć: raz na godzinę zagląda model i sam mówi, gdy też jej nie widzi.
    assert (pns.NOTA_KART in pns.nota(stan, drugi)) is (co == "psuje")


# --- zadania założone, zanim nowe maile zaczął sprawdzać kod ----------------------------------------------------------
def dawne(tresc="Podsumuj go.", **kw):
    id_ = zaloz(pora=Pora(CO_MINUT, co=60), slowa="gdy przyjdzie nowy mail")
    rutyny.zmien(id_, tresc=pns.nowy_mail(tresc, **kw))
    return id_


def test_dawne_zadanie_przechodzi_na_kod_bez_podwojnego_uruchomienia(zegar, okno):  # noqa: F811
    okno.lista = [mail(2), mail(1)]
    id_ = dawne(od="acme.pl", temat="faktura")
    przed = rutyna(id_)
    zegar.przewin(START + timedelta(hours=1, minutes=5))
    assert len(zegar.wykonawca.zlecenia) == 1  # jeszcze raz zagląda model: od poprzedniego razu mogło coś przyjść
    r = rutyna(id_)
    assert warunki.z_tekstu(r.warunek) == W | {"od": "acme.pl", "temat": "faktura"} and pns.to_strona(r.warunek_stan)
    pola = ("tresc", "pora", "kanal", "zespol", "rozmowa", "prywatna", "mail", "zgoda_id", "wlasciciel", "nazwa")
    assert [getattr(r, x) for x in pola] == [getattr(przed, x) for x in pola]
    zegar.przewin(START + timedelta(hours=6))
    assert len(zegar.wykonawca.zlecenia) == 1
    okno.lista = [mail(3, "Acme Faktura 7"), *okno.lista]
    zegar.przewin(START + timedelta(hours=9))
    assert len(zegar.wykonawca.zlecenia) == 2


@pytest.mark.parametrize("co", ["zmieniona", "dwie", "nie widać", "inna przeglądarka", "Outlook"])
def test_niepewne_dawne_zadanie_dziala_po_staremu(zegar, okno, monkeypatch, co):  # noqa: F811
    okno.lista = [mail(1)]
    id_ = dawne()
    if co == "zmieniona":
        rutyny.zmien(id_, tresc="Zajrzyj na pocztę i na Allegro, czy jest coś nowego.")
    elif co == "dwie":
        monkeypatch.setattr(wybor, "konta", lambda _id: [{"strona": GMAIL}, {"strona": "outlook.live.com"}])
    elif co == "nie widać":
        okno.lista = []
    elif co == "inna przeglądarka":
        wybor.przekaz_rutynie(id_, "druga")
    else:
        okno.host = "outlook.live.com"
        monkeypatch.setattr(wybor, "konta", lambda _id: [{"strona": okno.host}])
    zegar.przewin(START + timedelta(hours=3, minutes=5))
    assert len(zegar.wykonawca.zlecenia) == 3 and rutyna(id_).warunek is None
    assert ("„Inne”" in f"{zegar.wykonawca.zlecenia[0]}") is (co in ("dwie", "Outlook"))


# --- prawdziwa przeglądarka, lokalne strony --------------------------------------------------------------------------
def _gmail(maile, godz):
    w = "".join(
        f'<tr role="row" tabindex="-1"><td><div role="checkbox"></div></td><td><span email="{od}" name="{kto}">{kto}</span></td>'
        f'<td><span data-thread-id="#t{i}" data-legacy-last-message-id="m{i}">{temat}</span> - <span>Dzień dobry</span></td>'
        f'<td><span title="pełna data">{godz}</span></td></tr>'
        for i, od, kto, temat in maile
    )
    return (
        '<ul><li>Odebrane 3</li><li>Wysłane</li></ul><div role="main"><table><tbody>' + w + "</tbody></table></div>"
        "<ul><li>Czat z Anią 9:05</li></ul>"
    )


def _outlook(maile, godz):
    return '<div role="listbox">' + "".join(
        f'<div><div role="option" aria-label="Nieprzeczytane {kto} {temat} {godz}"><div>{kto}</div><div>{temat}</div>'
        f"<div>{godz}</div></div></div>"
        for _i, _od, kto, temat in maile
    )


def _webmail(maile, godz):
    return "<table><tr><th>Od</th><th>Temat</th><th>Data</th></tr>" + "".join(
        f"<tr><td>{kto}</td><td><a href='#'>{temat}</a></td><td>{godz}</td></tr>" for _i, _od, kto, temat in maile
    )


@pytest.fixture
def strona(tmp_path, monkeypatch):
    if BINARKA is None:
        brak_okna("okno Chrome: tylko macOS i Windows z Chrome, Edge, Brave albo Chromium")
    s = SimpleNamespace(html="")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):  # noqa: N802
            dane = f'<!doctype html><html lang="pl"><meta charset="utf-8"><body>{s.html}</body></html>'.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(dane)))
            self.end_headers()
            self.wfile.write(dane)

    serwer = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=serwer.serve_forever, daemon=True).start()
    flagi = ("--headless=new", "--disable-background-networking", "--disable-component-update", "--disable-sync")
    b = Przegladarka(BINARKA, tmp_path / "profil", flagi)
    monkeypatch.setattr(npz, "okno", lambda *_a: b)
    monkeypatch.setattr(pns, "skrzynki", lambda: [("glowna", "127.0.0.1")])
    monkeypatch.setattr(pns, "_adres", lambda _id, _h: f"http://127.0.0.1:{serwer.server_port}/")
    monkeypatch.setattr(pns, "SWIEZE_S", -1.0)  # zawsze od nowa, także gdy zegar nie zdążył drgnąć
    monkeypatch.setattr(pns, "CZAS_STRONY_S", 6.0)
    pns._ostatnie.clear()
    pns._puste.clear()
    yield s
    b.zamknij()
    serwer.shutdown()
    serwer.server_close()


def test_lista_maili_w_roznych_ukladach_na_zywo(strona):
    stare = [(i, f"o{i}@acme.pl", f"Osoba {i}", f"Faktura {i}") for i in (3, 2, 1)]
    nowy = (4, "ola@inna.pl", "Ola", "Umowa 12")
    for uklad in (_gmail, _outlook, _webmail):
        strona.html = uklad(stare, "9:05")
        stan = warunki.odcisk(W)
        (wiersze,) = json.loads(stan.removeprefix("strona:")).values()
        assert len(wiersze) == 3, (uklad.__name__, pns._ostatnie)
        for data in ("22 gru", "wczoraj", "Dec 22", "22.12.2026", "wt. 14:20", "9:05 PM"):  # sama data to nie nowy mail
            strona.html = uklad(stare, data)
            assert warunki.odcisk(W) == stan, (uklad.__name__, data, pns._ostatnie)
        strona.html = uklad([nowy, *stare], "10:15")
        teraz = warunki.odcisk(W)
        assert warunki.rusza(W, stan, teraz) and "Umowa 12" in pns.nota(stan, teraz), uklad.__name__
        assert "Faktura 3" not in pns.nota(stan, teraz)
    strona.html = "<h1>Zaloguj się</h1><input type=password><ul><li>Pomoc</li></ul>"
    assert json.loads(warunki.odcisk(W).removeprefix("strona:")) == {}


def test_outlook_dwie_karty_na_zywo(strona, monkeypatch):
    """Karty listy stoją przy niej; wstążka i okienko z dwiema kartami gdzie indziej nie mogą ich udawać."""
    monkeypatch.setattr(pns, "_dzieli_liste", lambda _h: True)

    def html(wazne, inne):
        return (
            '<div role="tablist"><button role="tab" aria-selected="true">Start</button><button role="tab" '
            'onclick="document.body.innerHTML=1">Widok</button></div><main><div><div role="tablist">'
            '<button role="tab" onclick="karta(0)">Priorytetowe</button><button role="tab" onclick="karta(1)">Inne'
            '</button></div><div id="lista"></div></div></main>'
            f"<script>const L={json.dumps([_outlook(wazne, '9:05'), _outlook(inne, '9:05') if inne else 'Pusto'])};"
            "function karta(n){document.querySelectorAll('main [role=tab]').forEach((x,i)=>x.setAttribute("
            "'aria-selected',i===n));setTimeout(()=>{document.getElementById('lista').innerHTML=L[n]},300)};karta(0)"
            "</script>"
        )

    wazne, inne = [(1, "", "Ola", "Umowa"), (2, "", "Jan", "Spotkanie")], [(3, "", "Sklep", "Rabat")]
    strona.html = html(wazne, [])
    assert [len(x) for x in json.loads(warunki.odcisk(W).removeprefix("strona:")).values()] == [2, 0]
    strona.html = html(wazne, inne)
    stan = warunki.odcisk(W)
    assert [len(x) for x in json.loads(stan.removeprefix("strona:")).values()] == [2, 1]
    strona.html = html(wazne, [(4, "", "Urząd", "Decyzja"), *inne])
    teraz = warunki.odcisk(W)
    assert warunki.rusza(W, stan, teraz) and "Urząd Decyzja" in pns.nota(stan, teraz)
