"""Otwarta karta jako plik PDF w plikach zlecenia: faktura z panelu, potwierdzenie, regulamin, długi artykuł.

Zapisuje się dokładnie ta karta, więc razem z tym, co widać po zalogowaniu, i bez wczytywania strony od nowa. Kamil
robi to dla siebie: nic nie wychodzi do ludzi. Wynik mówi, od czego PDF się zaczyna, na czym kończy i czego w nim nie
ma, żeby nie trzeba było zgadywać, czy strona jest cała."""

from __future__ import annotations

import html
import io
import re
import time
import unicodedata
from contextlib import suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import widok
from openkamil.przegladarka.aplikacja import OdmowaMostu
from openkamil.przegladarka.cdp import BladCDP

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.przegladarka.okno import Przegladarka

A4 = (8.27, 11.69)  # cale
MARGINES = 0.4
NAJWIECEJ_EKRANOW = 60  # strona, która doczytuje się bez końca, też musi się kiedyś skończyć
PRZEWIJANIE_S = 20.0
OBRAZY_S = 8.0
NAJMNIEJ = 0.1  # mocniej przeglądarka nie zmniejsza
PIONOWO_OD = 0.7  # gdy w pionie trzeba by zmniejszyć mocniej, kartka idzie w poziomie
CZYTELNE_PKT = 5.0  # drobniejszych liter z wydruku nikt nie przeczyta
_MALE = "font-size:10px;color:#555;width:100%;margin:0 0.4in;display:flex;justify-content:space-between"


def _parametry(poziomo: bool, naglowek: str) -> dict:
    """Ustawienia druku. `naglowek`: adres strony do nagłówka i stopki, pusty: czyste kartki."""
    wynik = {
        "landscape": poziomo,
        "scale": 1,
        "printBackground": True,
        "preferCSSPageSize": True,
        "paperWidth": A4[0],
        "paperHeight": A4[1],
        **{f"margin{b}": MARGINES for b in ("Top", "Bottom", "Left", "Right")},
    }
    if naglowek:
        wynik |= {
            "displayHeaderFooter": True,
            "marginTop": 0.6,
            "marginBottom": 0.6,
            "headerTemplate": f'<div style="{_MALE}"><span class="title"></span><span class="date"></span></div>',
            "footerTemplate": f'<div style="{_MALE}"><span>{html.escape(naglowek[:150])}</span>'
            '<span><span class="pageNumber"></span>/<span class="totalPages"></span></span></div>',
        }
    return wynik


def _znaki(tekst: str) -> str:
    """Same litery i cyfry: w PDF odstępy i łamanie wierszy są inne niż na stronie."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", tekst)).casefold()


def _przeczytaj(dane: bytes) -> tuple[int, str, float]:
    """(ile stron, tekst, szerokość najwęższej kartki w calach). Tekst służy tylko do sprawdzenia i opisu, więc jego błąd nie psuje pliku."""
    from pypdf import PdfReader

    strony = PdfReader(io.BytesIO(dane)).pages
    teksty = []
    for s in strony:
        try:
            teksty.append(s.extract_text() or "")
        except Exception:  # noqa: BLE001 - nietypowa czcionka na jednej kartce
            teksty.append("")
    szer = min((float(s.mediabox.width) / 72 for s in strony), default=0.0)
    return len(strony), "\n".join(teksty), szer


def _brakuje(probki: list[str], tekst: str) -> list[str]:
    calosc = _znaki(tekst)
    return [x for x in probki if (z := _znaki(x)[:24]) and z not in calosc]


def _doczytaj(b: Przegladarka, karta: str) -> tuple[list[str], bool]:
    """Przechodzi stronę do końca, żeby wczytała obrazy i dalsze części. (kawałki tekstu z każdego ekranu, czy koniec)."""
    probki: dict[str, None] = {}
    koniec, do = False, time.monotonic() + PRZEWIJANIE_S
    for krok in range(NAJWIECEJ_EKRANOW):
        r = b.js(karta, "druk_przewin", krok=krok) or {}
        b.narysuj(karta)
        probki |= dict.fromkeys(b.js(karta, "druk_probka") or [])
        if r.get("koniec"):
            time.sleep(0.3)  # dalsza część dochodzi zwykle chwilę po dojściu do końca
            if koniec := bool((b.js(karta, "druk_przewin", krok=krok) or {}).get("koniec")):
                break
        if time.monotonic() > do:
            break
    do = time.monotonic() + OBRAZY_S
    while b.js(karta, "druk_obrazy") and time.monotonic() < do:
        time.sleep(0.25)
    return list(probki), koniec


def _szerokosc(kartka: float) -> int:
    """Ile pikseli strony mieści się na kartce o tej szerokości (cale), między marginesami."""
    return round((kartka - 2 * MARGINES) * 96)


def _uloz(b: Przegladarka, karta: str, szer: int, media: str) -> None:
    ekran = {"width": szer, "height": 1000, "deviceScaleFactor": 0, "mobile": False}
    b.emuluj(karta, [("Emulation.setDeviceMetricsOverride", ekran), ("Emulation.setEmulatedMedia", {"media": media})])
    b.narysuj(karta)
    time.sleep(widok.PO_ZMIANIE_S)


def _na_szerokosc_kartki(b: Przegladarka, karta: str, *, poziomo: bool) -> None:
    """Strona ma do końca zapisu szerokość kartki: sama ułoży się do niej (menu, wykresy, tabele) jeszcze przed
    drukowaniem, a paski, które przyklejają się dopiero wtedy, widać w porę. Cofa to _na_szerokosc_okna."""
    with suppress(BladCDP):  # bez tego PDF też powstanie, najwyżej z paskiem na każdej kartce
        try:
            _uloz(b, karta, _szerokosc(A4[1 if poziomo else 0]), "print")
            b.js(karta, "druk_waskie")
        finally:
            b.emuluj(karta, [("Emulation.setEmulatedMedia", {"media": ""})])
            b.narysuj(karta)


@dataclass
class Uklad:
    """Jak strona mieści się na kartce: `skala` 1 to zwykła wielkość, `litera` w punktach, `cala`: nic nie ucięte."""

    skala: float = 1.0
    litera: float = 10.0
    cala: bool = True
    tasmy: int = 0


def _zmiesc(b: Przegladarka, karta: str, kartka: float, media: str = "print") -> Uklad:
    """Zmniejszenie, przy którym cała szerokość strony jest na kartce szerokości `kartka` cali. Szersza strona układa
    się inaczej (inne menu, inne kolumny), więc mierzymy ją od nowa, aż się zmieści."""
    miejsce = szer = _szerokosc(kartka)
    wynik = Uklad()
    with suppress(BladCDP):
        try:
            for proba in range(6):
                _uloz(b, karta, szer, media)
                r = b.js(karta, "druk_szerokosc") or {}
                trzeba, okno = int(r.get("trzeba") or 0), int(r.get("okno") or szer)
                cala = trzeba <= okno + 1
                skala = miejsce / szer
                wynik = Uklad(skala, float(r.get("litera") or 14) * 0.75 * skala, cala, int(r.get("tasmy") or 0))
                if cala or skala <= NAJMNIEJ:
                    break
                if r.get("tylko_uciete") and proba > 2:  # przy szerokości okna na pewno było widać wszystko
                    trzeba = max(trzeba, int(r.get("ekran") or 0))
                szer = min(max(trzeba, szer + 1), int(miejsce / NAJMNIEJ))
        finally:
            b.emuluj(karta, [("Emulation.setEmulatedMedia", {"media": ""})])
    return wynik


def _na_szerokosc_okna(b: Przegladarka, karta: str) -> None:
    with suppress(BladCDP):
        b.emuluj(karta, [("Emulation.clearDeviceMetricsOverride", {})])
        b.narysuj(karta)  # strona wraca do układu okna, zanim ktoś z niej skorzysta


def _drukuj(b: Przegladarka, karta: str, parametry: dict) -> bytes:
    try:
        dane = b.do_pdf(karta, parametry, npz.MAX_POBRANIE)
    except OdmowaMostu as e:
        if "niedostępne" in str(e):
            raise BladPamieci(
                "ta wersja aplikacji OpenKamil nie umie jeszcze zapisać karty jako PDF. Człowiek zaktualizuje aplikację: "
                "OpenKamil › Sprawdź aktualizacje. Do tego czasu: przegladarka_odczyt daje tekst strony, a "
                "przegladarka_zrzut jej obraz; gdy na stronie jest link do PDF, pobierze go przegladarka_pobierz"
            ) from e
        raise
    if not dane.startswith(b"%PDF"):
        raise BladCDP("przeglądarka nie oddała pliku PDF")
    return dane


def _o_szerokosci(u: Uklad, sama_obrocona: bool) -> list[str]:
    arkusz = (
        "Gdy ktoś ma to czytać albo liczyć, daj te dane jako arkusz: gdy strona ma eksport do pliku, weź go "
        "(przegladarka_pobierz), a gdy nie ma, przepisz tabelę z przegladarka_odczyt."
    )
    wynik = []
    if not u.cala:
        wynik.append(
            f"UCIĘTE: strona jest szersza niż to, co mieści się na kartce, i w PDF brakuje prawej części. {arkusz}"
        )
    elif u.litera < CZYTELNE_PKT:
        wynik.append(
            f"ZA DROBNE: strona jest dużo szersza od kartki. Nic nie ucięto, ale litery mają około {u.litera:.1f} "
            f"punktu i z wydruku nie da się ich przeczytać, tylko po powiększeniu na ekranie. {arkusz}"
        )
    elif sama_obrocona:
        wynik.append("Kartki są w poziomie, bo strona jest szeroka.")
    if u.tasmy:
        wynik.append(
            "Rząd kafelków do przesuwania w bok jest w PDF tylko od początku; reszta kafelków jest na stronie."
        )
    return wynik


def _wydruk(b: Przegladarka, karta: str, parametry: dict, media: str = "print") -> tuple[bytes, int, str, Uklad, bool]:
    """(plik, ile kartek, tekst, układ, czy w poziomie). Cała szerokość strony ma być na kartce, bo to, co wystaje,
    przeglądarka ucina bez śladu, np. ostatnie cyfry kwot."""
    poziomo = bool(parametry["landscape"])
    u = _zmiesc(b, karta, A4[1 if poziomo else 0], media)
    if not poziomo and u.skala < PIONOWO_OD:
        poziomo, u = True, _zmiesc(b, karta, A4[1], media)
    emulacja = [("Emulation.setEmulatedMedia", {"media": "screen" if media == "screen" else ""})]
    for druga in (False, True):
        b.emuluj(karta, emulacja)
        b.narysuj(karta)
        dane = _drukuj(b, karta, {**parametry, "landscape": poziomo, "scale": round(u.skala, 4)})
        kartek, tekst, kartka = _przeczytaj(dane)
        # Strona może mieć własny rozmiar kartki (etykieta, A5, poziomy raport): mierzymy wtedy do niego.
        inna = kartka - A4[1 if poziomo else 0]
        if druga or kartka < 2 * MARGINES + 0.5 or abs(inna) < 0.1 or (inna > 0 and u.skala == 1):
            break
        u = _zmiesc(b, karta, kartka, media)
    return dane, kartek, tekst, u, poziomo and kartka > A4[0] + 0.1


def _zapisz_karte(b: Przegladarka, karta: str, parametry: dict, tresc: int) -> tuple[bytes, int, str, list[str], list]:
    """(plik, ile kartek, tekst, uwagi, czego brakuje). Strona po zapisie wygląda i działa jak przed nim."""
    uwagi = []
    try:
        probki, koniec = _doczytaj(b, karta)
        _na_szerokosc_kartki(b, karta, poziomo=bool(parametry["landscape"]))
        b.js(karta, "druk_rozwin")
        b.narysuj(karta)
        dane, kartek, tekst, uklad, poziomo = _wydruk(b, karta, parametry)
        brak = _brakuje(probki, tekst)
        # Style do druku potrafią schować prawie wszystko: wtedy lepsza jest strona taka, jak na ekranie.
        if (tresc > 40 and len(_znaki(tekst)) < 20) or (len(brak) > 2 and len(brak) * 2 > len(probki)):
            media = {"features": [{"name": "prefers-color-scheme", "value": ""}]}
            try:
                b.emuluj(karta, [("Emulation.setEmulatedMedia", {"media": "screen", **media})])
                dane2, kartek2, tekst2, uklad2, poziomo2 = _wydruk(b, karta, parametry, "screen")
                if len(_znaki(tekst2)) > len(_znaki(tekst)):
                    dane, kartek, tekst, brak = dane2, kartek2, tekst2, _brakuje(probki, tekst2)
                    uklad, poziomo = uklad2, poziomo2
                    uwagi.append("Strona chowa treść przy drukowaniu, więc PDF jest w wyglądzie z ekranu.")
            finally:
                with suppress(BladCDP):
                    b.emuluj(karta, [("Emulation.setEmulatedMedia", {"media": "", **media})])
    finally:
        with suppress(BladCDP):
            b.js(karta, "druk_cofnij")
        _na_szerokosc_okna(b, karta)
    if len(brak) * 4 < len(probki):  # menu i przyciski, które strona sama pomija w druku
        brak = []
    uwagi += _o_szerokosci(uklad, poziomo and not parametry["landscape"])
    if not koniec:
        uwagi.append("Strona doczytuje się bez końca albo jest bardzo długa: w PDF jest to, co zdążyło się wczytać.")
    return dane, kartek, tekst, uwagi, brak


def _nazwa(podana: str, tytul: str, adres: str) -> str:
    for n in (podana, tytul, urlsplit(adres).hostname or ""):
        n = re.sub(r"\.pdf$", "", re.sub(r'[\x00-\x1f/\\:*?"<>|]+', "-", n.strip()), flags=re.I)
        if n := n.strip(" .-")[:100].strip():
            return n
    return "strona"


def _kawalek(tekst: str, *, koniec: bool = False) -> str:
    t = " ".join(tekst.split())
    if len(t) <= 160:
        return t
    return "…" + t[-160:] if koniec else t[:160] + "…"


@npz._pod_blokada
def _do_pdf(p: Praca, a: dict) -> str:
    from openkamil.narzedzia import _rozmiar, _wskaz

    b = npz._moje(p)
    if not b.dziala():
        raise BladPamieci("okno internetowe Kamila jest zamknięte; najpierw przegladarka_otworz ze stroną do zapisania")
    karta = npz._moja_karta(p, b)
    npz._pilnuj_karty(p, b, karta)
    s = b.js(karta, "druk_start") or {}
    adres = str(s.get("adres") or "")
    npz._zrodlo(p, adres)
    if s.get("typ") == "application/pdf" or re.search(r"\.pdf$", urlsplit(adres).path, re.I):
        nazwa = _nazwa(a["nazwa"], "", "") + ".pdf" if a.get("nazwa") else ""
        return "Na karcie jest już PDF, więc biorę oryginał.\n" + npz._pobierz(p, {**a, "nr": None, "nazwa": nazwa})
    if not s.get("tresc") and adres in ("", "about:blank"):
        raise BladPamieci("karta jest pusta; najpierw przegladarka_otworz ze stroną do zapisania")
    w = widok.jaki(b, karta)
    try:
        if not w.zwykly:  # na kartce ma być zwykła strona, nie wersja na telefon
            widok.ustaw(b, karta, widok.Widok(), p)
            time.sleep(widok.PO_ZMIANIE_S)
        parametry = _parametry(bool(a.get("poziomo")), adres if a.get("naglowek") else "")
        dane, kartek, tekst, uwagi, brak = _zapisz_karte(b, karta, parametry, int(s.get("tresc") or 0))
    finally:
        with suppress(BladCDP, BladPamieci):
            widok.ustaw(b, karta, w, p)
    k = p.katalog_wynikow()
    nazwa = _nazwa(a.get("nazwa") or "", str(s.get("tytul") or ""), adres)
    plik, n = k / f"{nazwa}.pdf", 2
    while plik.exists():
        plik, n = k / f"{nazwa} ({n}).pdf", n + 1
    plik.write_bytes(dane)

    if s.get("plik"):
        uwagi.append(
            f"Na stronie jest osadzony dokument, którego wydruk strony nie obejmuje: {s['plik'][:300]}. Gdy chodzi o "
            "niego, weź oryginał: przegladarka_pobierz z adres."
        )
    if s.get("obce"):
        uwagi.append("Część strony to ramka z innego serwisu; w PDF jest tylko tyle, ile jej widać na ekranie.")
    if brak:
        uwagi.append(
            f"W PDF nie widzę {len(brak)} z kawałków tekstu, które były na ekranie, np. „{brak[0]}”. Sprawdź "
            "plik_podglad, czy to coś ważnego (strona może pokazywać tylko część listy naraz albo chować menu w druku)."
        )
    if not tekst.strip():
        uwagi.append("W PDF nie ma tekstu, tylko obraz: obejrzyj go przez plik_podglad.")
    ile = f"{kartek} str., {_rozmiar(len(dane))}"
    wynik = [f"Karta „{s.get('tytul') or adres}” ({adres[:200]}) zapisana jako „{plik.name}” ({ile})."]
    if tekst.strip():
        wynik.append(f"Zaczyna się: „{_kawalek(tekst)}”\nKończy się: „{_kawalek(tekst, koniec=True)}”")
    wynik += uwagi
    if a.get("do_rozmowy") and not p.przeglad:
        _wskaz(p, plik, "strona zapisana dla człowieka", samo=True)
        wynik.append("Plik pójdzie do tej rozmowy razem z Twoją odpowiedzią (plik_wyslij już niepotrzebny).")
    else:
        wynik.append(
            f"Plik jest w plikach zlecenia, nic nie wysłano. Obejrzysz go przez plik_podglad, a człowiekowi wyślesz "
            f"przez plik_wyslij z plik=„{plik.name}”."
        )
    return "\n".join(wynik)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "przegladarka_do_pdf",
            "Zapisz (wydrukuj) otwartą kartę do pliku PDF: fakturę, potwierdzenie, umowę, artykuł, cennik, cały raport. "
            "Bierze stronę taką, jaka jest teraz na karcie, z zalogowaniem, od góry do dołu, także część z własnym "
            "paskiem przewijania i całą szerokość tabel. Zastępuje przycisk „Drukuj” na stronie. Plik trafia do plików zlecenia.",
            {
                "nazwa": ("string", False, "nazwa pliku; bez niej tytuł strony"),
                "poziomo": ("boolean", False, "true: kartka w poziomie; bardzo szeroka strona sama idzie w poziomie"),
                "naglowek": ("boolean", False, "true: na każdej kartce tytuł, data, adres strony i numer kartki"),
                "do_rozmowy": ("boolean", False, "true: wyślij plik człowiekowi razem z odpowiedzią"),
            },
            _do_pdf,
            "Najpierw otwórz stronę i sprawdź odczytem, że widać na niej to, co ma być w pliku.",
            wlaczone=npz.wlaczone,
            czyta=True,
            przynosi=True,
        )
    ]
