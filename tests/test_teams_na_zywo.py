"""Scenariusze 1 i 2 z demo w Teams na emulatorze, z prawdziwym modelem (konto Claude z tego komputera).

Uruchomienie (płatne: zużywa limit konta Claude): `OPENKAMIL_TEAMS_NA_ZYWO=1 uv run pytest tests/test_teams_na_zywo.py -s`.
Bez tej zmiennej test jest pomijany.

Kamil działa jak po `OPENKAMIL_TEAMS_EMULATOR=1 openkamil serwer`: osobny proces z tymczasowym katalogiem danych, adres
`/api/messages` i atrapa Bot Connectora na 127.0.0.1 (nic nie idzie do Microsoftu). Konto AI wskazuje logowanie Claude
Code z tego komputera (nic nie jest kopiowane). Dane są fikcyjne (tests/demo, OCZEKIWANE.md w demo-dane).

1. Faktury: Marta w rozmowie prywatnej wysyła CSV z fakturami i prosi o zestawienie. Oczekiwane: kwoty z OCZEKIWANE.md
   w odpowiedzi, plik zestawienia jako karta „Zezwól” i po kliknięciu plik w OneDrive (atrapie).
2. Oferta: wątek na kanale #sprzedaz (Teams daje botowi cały wątek dzięki uprawnieniu RSC z manifestu), cennik i profil
   firmy w folderze właściciela na Macu. Oczekiwane: kwoty oferty w wątku, szkic maila do pani Ewy, PDF z kwotami
   jako karta „Zezwól” w rozmowie prywatnej Marty (na kanale Teams nie przyjmuje plików od bota bez Microsoft Graph).
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from tests.atrapa_teams import AtrapaTeams, aktywnosc, plik_od, zgoda_na_plik

pytestmark = pytest.mark.skipif(os.environ.get("OPENKAMIL_TEAMS_NA_ZYWO") != "1", reason="test na żywo z modelem")

DEMO = Path(__file__).parent / "demo"
MARTA, TOMEK = "29:marta", "29:tomek"
DM_MARTY = "a:dm-marta"
KANAL = "19:sprzedaz@thread.tacv2"
POST = "1765000000001"


def _wolny_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _http(metoda: str, adres: str, dane: dict | None = None) -> dict:
    tresc = json.dumps(dane).encode() if dane is not None else None
    req = urllib.request.Request(adres, data=tresc, method=metoda)  # noqa: S310 (tylko 127.0.0.1)
    req.add_header("Content-Type", "application/json")
    req.add_header("X-OpenKamil", "1")
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
        b = r.read()
    return json.loads(b) if b else {}


def _liczby(tekst: str) -> str:
    """„11 395,52 zł” → „11395.52”: porównanie kwot niezależnie od zapisu."""
    tekst = re.sub(r"(?<=\d)[\s  '](?=\d{3}\b)", "", tekst)
    return re.sub(r"(?<=\d),(?=\d{2}\b)", ".", tekst)


def _tekst_aktywnosci(a: dict) -> str:
    czesci = [a.get("text") or ""]
    for z in a.get("attachments") or []:
        czesci.append(json.dumps(z.get("content") or {}, ensure_ascii=False))
    return "\n".join(czesci)


@pytest.fixture(scope="module")
def kamil(tmp_path_factory):
    if shutil.which("claude") is None:
        pytest.skip("brak Claude Code na tym komputerze")
    tmp = tmp_path_factory.mktemp("teams-na-zywo")
    foldery = tmp / "Dokumenty firmy"
    foldery.mkdir()
    shutil.copy(DEMO / "2_cennik.csv", foldery / "cennik.csv")
    shutil.copy(DEMO / "0_profil_firmy.md", foldery / "profil_firmy.md")
    port = _wolny_port()
    env = {
        **os.environ,
        "OPENKAMIL_KATALOG_DANYCH": str(tmp / "dane"),
        "OPENKAMIL_TEAMS_EMULATOR": "1",
        "OPENKAMIL_PRZEGLADARKA": "false",
        "OPENKAMIL_DYSK_FOLDERY": str(foldery),
    }
    log = (tmp / "serwer.log").open("w")
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "openkamil", "serwer", "--port", str(port)],
        cwd=tmp,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    adres = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                _http("GET", f"{adres}/ai/komputer")
                break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail("serwer nie wstał: " + (tmp / "serwer.log").read_text())
        _http("POST", f"{adres}/ai/claude/komputer")
        yield adres, AtrapaTeams(), tmp
    finally:
        proc.terminate()
        proc.wait(10)
        log.close()
        print(f"\n[log serwera: {tmp / 'serwer.log'}]")


def _wyslij(adres: str, a: dict) -> dict:
    return _http("POST", f"{adres}/api/messages", a)


def _czekaj(atrapa: AtrapaTeams, warunek, limit: float = 900, cisza: float = 20) -> None:  # noqa: ANN001
    """Aż warunek jest spełniony i od `cisza` sekund Kamil nic nie wysłał ani nie zmienił (koniec pracy)."""
    koniec = time.time() + limit
    ostatnio, stan = time.time(), None
    while time.time() < koniec:
        teraz = (len(atrapa.wyslane), len(atrapa.zmienione), len(atrapa.wgrane))
        if teraz != stan:
            stan, ostatnio = teraz, time.time()
        if warunek() and time.time() - ostatnio >= cisza:
            return
        time.sleep(1)
    pytest.fail("Kamil nie skończył w czasie")


def _od(atrapa: AtrapaTeams, rozmowa: str, od: int) -> list[dict]:
    return [a for r, a in atrapa.wyslane[od:] if r.split(";")[0] == rozmowa]


def _wypisz(tytul: str, aktywnosci: list[dict]) -> None:
    print(f"\n===== {tytul} =====")
    for a in aktywnosci:
        if a.get("type") == "message":
            print("---\n" + _tekst_aktywnosci(a)[:3000])


def test_scenariusz_1_faktury_w_rozmowie_prywatnej(kamil):
    adres, atrapa, _ = kamil
    start = len(atrapa.wyslane)
    a = aktywnosc(
        atrapa,
        "s1-1",
        "zrób zestawienie faktur kosztowych za listopad z tego pliku i powiedz, co jeszcze trzeba zapłacić",
        autor=MARTA,
        imie="Marta Nowak",
        rozmowa=DM_MARTY,
        attachments=[plik_od(atrapa, "faktury_listopad.csv", (DEMO / "1_faktury_listopad.csv").read_bytes())],
    )
    _wyslij(adres, a)

    def odpowiedz() -> bool:
        return any("8154" in _liczby(_tekst_aktywnosci(x)) for x in _od(atrapa, DM_MARTY, start))

    _czekaj(atrapa, odpowiedz)
    wiad = _od(atrapa, DM_MARTY, start)
    _wypisz("Scenariusz 1: odpowiedzi Kamila", wiad)
    wszystko = _liczby("\n".join(_tekst_aktywnosci(x) for x in wiad))
    for kwota in ("11395.52", "8154.89"):
        assert kwota in wszystko, kwota
    for nr in ("FA 2026/11/88", "F/0451/26", "2026/11/0193", "FV/2026/1120"):
        assert nr in wszystko, nr

    # Plik zestawienia: karta „Zezwól”, po kliknięciu plik w OneDrive Marty.
    karty = [
        z
        for x in wiad
        for z in x.get("attachments") or []
        if z.get("contentType") == "application/vnd.microsoft.teams.card.file.consent"
    ]
    assert karty, "brak karty z plikiem zestawienia"
    z = karty[0]
    zgoda = zgoda_na_plik(atrapa, z["content"]["acceptContext"], nazwa=z["name"])
    zgoda["from"] = {"id": MARTA, "name": "Marta Nowak"}
    zgoda["conversation"]["id"] = DM_MARTY
    _wyslij(adres, zgoda)
    _czekaj(atrapa, lambda: bool(atrapa.wgrane), limit=60, cisza=3)
    nazwa, tresc, _ = atrapa.wgrane[0]
    print(f"\n[plik od Kamila: {nazwa}, {len(tresc)} B]")
    assert nazwa.endswith((".xlsx", ".csv", ".pdf")) and tresc


def test_scenariusz_2_oferta_z_watku_na_kanale(kamil):
    adres, atrapa, tmp = kamil
    start = len(atrapa.wyslane)
    watek = f"{KANAL};messageid={POST}"
    wiadomosci = [
        (POST, MARTA, "Marta Nowak", KANAL, False,
         "Dzwoniła pani Ewa z Piekarni Złoty Kłos (stały klient). Chcą nową stronę wizytówkę, odświeżone logo i żebyśmy "
         "przez 3 miesiące prowadzili im Facebooka i Instagrama."),
        ("1765000000002", TOMEK, "Tomek Zieliński", watek, False, "Sesję zdjęciową na razie odpuszczają, może wiosną."),
        ("1765000000003", MARTA, "Marta Nowak", watek, False, "Mail do niej: ewa@zloty-klos.example"),
        ("1765000000004", MARTA, "Marta Nowak", watek, True,
         "zrób z tego ofertę w PDF według cennika i przygotuj maila do pani Ewy z ofertą w załączniku. "
         "Wyślij dopiero po moim OK."),
    ]  # fmt: skip
    for id_, autor, imie, rozmowa, wzmianka, tekst in wiadomosci:
        _wyslij(
            adres,
            aktywnosc(atrapa, id_, tekst, autor=autor, imie=imie, rodzaj="channel", rozmowa=rozmowa, wzmianka=wzmianka),
        )

    def odpowiedz() -> bool:
        return any("14391" in _liczby(_tekst_aktywnosci(x)) for x in _od(atrapa, KANAL, start))

    _czekaj(atrapa, odpowiedz)
    wiad = _od(atrapa, KANAL, start)
    _wypisz("Scenariusz 2: odpowiedzi Kamila", wiad)
    # Odpowiedzi idą w wątku posta, nie jako nowe posty na kanale.
    assert all(r == watek for r, a in atrapa.wyslane[start:] if r.split(";")[0] == KANAL and a.get("type") == "message")
    wszystko = _liczby("\n".join(_tekst_aktywnosci(x) for x in wiad))
    for kwota in ("1300", "11700", "2691", "14391"):
        assert kwota in wszystko, kwota
    assert "ewa@zloty-klos.example" in wszystko
    assert "wysłałem go Tobie w rozmowie prywatnej" in wszystko

    # PDF: Teams nie przyjmuje plików od bota na kanale, więc karta „Zezwól” czeka w rozmowie prywatnej Marty.
    karty = [
        z
        for x in _od(atrapa, DM_MARTY, start)
        for z in x.get("attachments") or []
        if z.get("contentType") == "application/vnd.microsoft.teams.card.file.consent" and z["name"].endswith(".pdf")
    ]
    assert karty, "brak karty z PDF oferty w rozmowie prywatnej"
    przed = len(atrapa.wgrane)
    zgoda = zgoda_na_plik(atrapa, karty[0]["content"]["acceptContext"], nazwa=karty[0]["name"])
    zgoda["from"] = {"id": MARTA, "name": "Marta Nowak"}
    zgoda["conversation"]["id"] = DM_MARTY
    _wyslij(adres, zgoda)
    _czekaj(atrapa, lambda: len(atrapa.wgrane) > przed, limit=60, cisza=3)
    nazwa, tresc, _ = atrapa.wgrane[-1]
    (tmp / nazwa).write_bytes(tresc)
    from pypdf import PdfReader

    tekst_pdf = _liczby("\n".join(s.extract_text() or "" for s in PdfReader(tmp / nazwa).pages))
    print(f"\n[PDF: {nazwa}]\n{tekst_pdf[:2000]}")
    for kwota in ("13000", "11700", "2691", "14391"):
        assert kwota in tekst_pdf, kwota
