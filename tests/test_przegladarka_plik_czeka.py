"""Plik dołączony na stronie czeka razem z kartą, a strona błędu po kliknięciu to nigdy „Zrobione”."""

import shutil
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia, przechowywanie, szkice
from openkamil.przegladarka import dolaczone, po_kliknieciu
from openkamil.przegladarka.cdp import BladCDP

from .system import tylko_wlasciciel
from .test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, okno, wywolaj  # noqa: F401  (fikstura)

BRAK = object()


# --- prawda po kliknięciu, bez przeglądarki ---------------------------------------------------------------------------
class Okno:
    def __init__(self, *stany, karty=("K1",), w_drodze=()):
        self.stany, self._karty, self.droga = list(stany), karty, list(w_drodze)

    def karty(self):
        return [{"id": k, "adres": "x"} for k in self._karty]

    def js(self, karta, op):  # noqa: ARG002
        s = self.stany.pop(0) if len(self.stany) > 1 else self.stany[0]
        if isinstance(s, Exception):
            raise s
        return {"siec": s}

    def _w_drodze(self, karta, adres):  # noqa: ARG002
        return self.droga.pop(0) if self.droga else False


PRZED = po_kliknieciu.Chwila(1.0, 100.0, frozenset({"K1"}))


def stan(**k):
    return {"adres": "https://a.test/x", "dokument": 1.0, "odpowiedz": 200, "kod_bledu": "", "prosby": []} | k


def prosba(odpowiedz, od=200.0, swoj=True, adres="https://a.test/api/zgloszenie"):
    return {"adres": adres, "od": od, "odpowiedz": odpowiedz, "swoj": swoj}


@pytest.mark.parametrize(
    ("s", "zle"),
    [
        (stan(), False),
        (stan(dokument=2.0), False),
        (stan(dokument=2.0, odpowiedz=503), "503"),
        (stan(odpowiedz=404), False),  # ta strona była taka już przed kliknięciem
        (stan(dokument=2.0, adres="chrome-error://chromewebdata/", kod_bledu="ERR_EMPTY_RESPONSE"), "ERR_EMPTY"),
        (stan(dokument=2.0, adres="chrome-error://chromewebdata/", odpowiedz=0), "błąd"),
        (stan(prosby=[prosba(201)]), False),
        (stan(prosby=[prosba(500)]), "500"),
        (stan(prosby=[prosba(0)]), "nie dostała odpowiedzi"),
        (stan(prosby=[prosba(500, od=50.0)]), False),  # sprzed kliknięcia
        (stan(prosby=[prosba(0, swoj=False)]), False),
        (stan(prosby=[prosba(0, adres="https://a.test/analytics/zdarzenie")]), False),
        ({}, False),
    ],
)
def test_co_stalo_sie_po_kliknieciu(s, zle):
    x = po_kliknieciu.klopot(Okno(s), "K1", PRZED)
    assert (zle in x.opis) if zle else x is None


def test_blad_na_nowej_karcie_i_serwer_ktory_nie_odpowiada(monkeypatch):
    monkeypatch.setattr(po_kliknieciu.time, "sleep", lambda _s: None)
    b = Okno(stan(), stan(dokument=9.0, odpowiedz=500), karty=("K1", "K2"))
    assert "500" in po_kliknieciu.klopot(b, "K1", PRZED).opis
    wolny = Okno(stan(), stan(), stan(dokument=2.0, odpowiedz=502), w_drodze=(True, True))
    assert "502" in po_kliknieciu.klopot(wolny, "K1", PRZED, 5).opis  # doczekał się odpowiedzi
    wieczny = Okno(stan(), w_drodze=[True] * 10**6)
    assert "nie odpowiedział" in po_kliknieciu.klopot(wieczny, "K1", PRZED, 0.05).opis
    with pytest.raises(BladCDP):  # wyżej staje się „nie wiadomo”
        po_kliknieciu.klopot(Okno(BladCDP("zerwane")), "K1", PRZED)


# --- kopia pliku ------------------------------------------------------------------------------------------------------
@pytest.fixture
def baza():
    from openkamil.__main__ import migruj

    migruj()


def kopia(tmp_path, tresc="umowa", karta="K1", dokument=1.0):
    f = tmp_path / "umowa.pdf"
    f.write_text(tresc)
    return dolaczone.przygotuj(f, karta, dokument)


def karta_zgody(numery):
    podglad = szkice.Podglad("Kliknąć", "x")
    argumenty = {"nr": 1, "co": "wyślę", "cel": {"pliki": numery}}
    return szkice.zapisz(GDZIE, ANIA, dolaczone.NARZEDZIE, argumenty, podglad, WATEK).id


@pytest.mark.usefixtures("baza")
def test_kopia_czeka_z_karta_i_znika_po_niej(tmp_path, monkeypatch):
    k = kopia(tmp_path)
    assert k.name == "umowa.pdf"
    tylko_wlasciciel(k)
    tylko_wlasciciel(k.parent.parent.parent)
    numery = dolaczone.do_karty("K1", 1.0, ["umowa.pdf"])
    assert len(numery) == 1 and dolaczone.do_karty("K2", 1.0, []) == [] == dolaczone.do_karty("K1", 5.0, [])
    id_ = karta_zgody(numery)
    czas = time.time
    monkeypatch.setattr(dolaczone.time, "time", lambda: czas() + 5 * 24 * 3600)
    dolaczone.posprzataj()  # pięć dni i restart później
    assert k.is_file() and not dolaczone.czego_brakuje({"pliki": numery})
    szkice.odrzuc(id_, ANIA)
    assert not k.exists() and dolaczone.czego_brakuje({"pliki": numery})


@pytest.mark.usefixtures("baza")
def test_dwie_karty_na_jeden_plik_i_plik_po_wykonanej(tmp_path, monkeypatch):
    k = kopia(tmp_path)
    numery = dolaczone.do_karty("K1", 1.0, [])
    druga = karta_zgody(numery)
    dolaczone.po_karcie([{"cel": {"pliki": numery}}], wykonana=False, zamknieta=True)
    assert k.is_file()  # druga karta dalej czeka
    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", lambda *_a: "Kliknięto.")
    assert szkice.zatwierdz(druga, ANIA, wroc=False).ok
    assert k.is_file()  # strona może jeszcze wgrywać
    czas = time.time
    monkeypatch.setattr(dolaczone.time, "time", lambda: czas() + dolaczone.PO_WYKONANIU_S + 2)
    dolaczone.posprzataj()
    assert not k.exists()
    with pytest.raises(ValueError, match="Dołącz go jeszcze raz"):  # strona dalej ma ten plik w polu
        dolaczone.do_karty("K1", 1.0, ["umowa.pdf"])
    kopia(tmp_path)
    assert len(dolaczone.do_karty("K1", 1.0, ["umowa.pdf"])) == 1


@pytest.mark.usefixtures("baza")
def test_kopia_bez_karty_nie_lezy_w_nieskonczonosc(tmp_path, monkeypatch):
    k = kopia(tmp_path)
    czas = time.time
    monkeypatch.setattr(dolaczone, "_trzymane", lambda: 1 / 0)  # nie wiadomo, na co czeka karta
    monkeypatch.setattr(dolaczone.time, "time", lambda: czas() + dolaczone.BEZ_KARTY_S + 1)
    dolaczone.posprzataj()
    assert k.is_file()
    monkeypatch.setattr(dolaczone, "_trzymane", set)
    dolaczone.posprzataj()
    assert not k.parent.parent.exists()
    assert dolaczone.KATALOG in przechowywanie.CZEKAJACE_NA_ZGODE  # to samo usuwa „usuń moje dane”


# --- na żywo: prawdziwa przeglądarka i serwer próbny -------------------------------------------------------------------
class Formularz(BaseHTTPRequestHandler):
    dostane: list[bytes] = []

    def log_message(self, *_):
        pass

    def _odpowiedz(self, tresc: str, kod: int = 200):
        dane = tresc.encode()
        self.send_response(kod)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):  # noqa: N802
        jak = self.path.strip("/")
        gdzie = 'target="_blank"' if jak == "nowa-karta" else ""
        sama = (
            ""
            if jak != "skrypt"
            else (
                "<script>document.forms[0].onsubmit = (z) => { z.preventDefault(); "
                "setTimeout(() => fetch('/zerwij', {method: 'POST', body: new FormData(z.target)}).catch(() => 0), 2500); }</script>"
            )
        )
        self._odpowiedz(
            f'<!doctype html><title>Zgłoszenie</title><form method=post enctype="multipart/form-data" action="/{jak}" {gdzie}>'
            f"<label>Plik <input type=file name=plik></label><button>Wyślij zgłoszenie</button></form>{sama}"
        )

    def do_POST(self):  # noqa: N802
        Formularz.dostane.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if self.path == "/zerwij":
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        if self.path == "/wolno":
            time.sleep(12)
        self._odpowiedz("", 500) if self.path in ("/500", "/nowa-karta") else self._odpowiedz(
            "<title>Przyjęte</title>Mamy to."
        )


@pytest.fixture
def formularz():
    Formularz.dostane = []
    s = ThreadingHTTPServer(("127.0.0.1", 0), Formularz)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/"
    s.shutdown()


def przygotuj_karte(tmp_path, adres):
    """Zlecenie: strona, plik z wątku, karta. Na końcu folder zlecenia znika, jak po prawdziwym zleceniu."""
    wejscie = tmp_path / "zalaczniki-x"
    wejscie.mkdir(exist_ok=True)
    (wejscie / "umowa.pdf").write_bytes(b"%PDF-1.4 tresc umowy")
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, wejscie=wejscie)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=adres)
    assert not blad, odczyt
    odczyt, blad = wywolaj(p, "przegladarka_dolacz_plik", plik="umowa.pdf")
    assert not blad, odczyt
    tekst, blad = wywolaj(
        p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij zgłoszenie"), co="wyślę zgłoszenie z umową"
    )
    assert not blad and "czeka na zgodę" in tekst, tekst
    shutil.rmtree(wejscie)
    return p.szkice[-1]


def test_plik_dochodzi_raz_takze_po_wolnym_serwerze_na_zywo(okno, formularz, tmp_path):  # noqa: F811, ARG001
    for n, jak in enumerate(("dobrze", "wolno"), start=1):
        id_ = przygotuj_karte(tmp_path, formularz + jak)
        r = szkice.zatwierdz(id_, ANIA)
        assert r.ok and "Przyjęte" in r.tekst, r.tekst
        assert not szkice.zatwierdz(id_, ANIA).ok
        assert len(Formularz.dostane) == n and b"tresc umowy" in Formularz.dostane[-1]
        assert b'filename="umowa.pdf"' in Formularz.dostane[-1]


@pytest.mark.parametrize("jak", ["zerwij", "500", "nowa-karta", "skrypt"])
def test_blad_po_kliknieciu_to_nie_zrobione_na_zywo(okno, formularz, tmp_path, jak):  # noqa: F811, ARG001
    r = szkice.zatwierdz(przygotuj_karte(tmp_path, formularz + jak), ANIA)
    assert not r.ok and r.niepewne and "Zrobione" not in r.tekst and "nie wiem, czy to doszło" in r.tekst, r.tekst
    assert "Najpierw sprawdź" in r.dla_modelu
    # Chrome sam ponawia prośbę, gdy serwer zerwał połączenie otwarte na zapas (na Windowsie zdarza się to prawie zawsze).
    # Drugie kliknięcie dałoby nowy znacznik formularza, a ponowienie ma te same bajty.
    # „skrypt” wysyła swoją prośbę na ten sam zrywany adres, więc Chrome ponawia ją tak samo.
    assert len(set(Formularz.dostane)) == 1 and (len(Formularz.dostane) == 1 or jak in ("zerwij", "skrypt"))


def test_plik_ktory_zniknal_mimo_wszystko_na_zywo(okno, formularz, tmp_path, monkeypatch):  # noqa: F811
    id_ = przygotuj_karte(tmp_path, formularz + "dobrze")
    (numer,) = szkice.szkic(id_).argumenty["cel"]["pliki"]
    (dolaczone._korzen() / numer / "plik" / "umowa.pdf").unlink()
    with monkeypatch.context() as m:
        m.setattr(dolaczone, "czego_brakuje", lambda _cel: False)  # zniknął dopiero w chwili kliknięcia
        r = szkice.zatwierdz(id_, ANIA)
    assert not r.ok and Formularz.dostane == [], r.tekst
    # Okno aplikacji nie mówi, jaki to błąd, więc tam zostaje „nie wiem”.
    assert ("Nic nie wysłano" in r.tekst and not r.niepewne) or (r.niepewne and "nie wiem" in r.tekst), r.tekst
    id_ = przygotuj_karte(tmp_path, formularz + "dobrze")
    (numer,) = szkice.szkic(id_).argumenty["cel"]["pliki"]
    shutil.rmtree(dolaczone._korzen() / numer)
    r = szkice.zatwierdz(id_, ANIA)
    assert not r.ok and "nic nie kliknięto" in r.tekst and Formularz.dostane == [], r.tekst
