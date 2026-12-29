"""Narzędzia: wykres, prezentacja PPTX i podgląd pliku.

Wykres i prezentacja wracają do modelu razem z obrazem gotowego pliku, więc Kamil widzi, co odda, i poprawia to przed
odpowiedzią. `plik_podglad` pokazuje tak samo każdy inny plik zlecenia; niczego nie wysyła do rozmowy.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import obrazy, podglad_plikow, prezentacje, wykresy
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)
ODDANIE = (
    "Plik jest u Ciebie; gdy to on jest wynikiem dla człowieka, wskaż go przez plik_wyslij. Poprawka: wywołaj jeszcze raz "
    "z tą samą nazwą, plik się podmieni."
)
WYKRES = {
    "type": "object",
    "properties": wykresy.SCHEMAT_DANYCH,
    "required": ["typ", "kategorie", "serie"],
}


def _wykres(p: Praca, a: dict) -> tuple[str, bytes, str]:
    from openkamil.narzedzia import _oddaj

    d = wykresy.dane(a.get("dane"))
    tytul = " ".join(str(a.get("tytul") or "").split())
    if not tytul:
        raise BladPamieci("tytul: podaj, co widać na wykresie")
    cel = a.get("cel")
    if cel is not None and d.typ in (wykresy.KOLO, wykresy.PUNKTY):
        raise BladPamieci("cel: działa przy słupkach, linii i obszarze")
    sciezka = p.katalog_wynikow() / pl.nazwa_pliku(a.get("nazwa") or tytul[:60], ".png")
    wykresy.png(
        d,
        sciezka,
        tytul=tytul,
        podtytul=" ".join(str(a.get("podtytul") or "").split()),
        zrodlo=" ".join(str(a.get("zrodlo") or "").split()),
        cel=float(cel) if isinstance(cel, int | float) else None,
    )
    _oddaj(p, sciezka)
    o = obrazy.przygotuj(sciezka)
    return f"Gotowe: {sciezka.name} (obraz obok). {wykresy.fakty(d).rstrip('.')}. {ODDANIE}", o.dane, o.mime


def _prezentacja(p: Praca, a: dict) -> str | tuple[str, bytes, str]:
    from openkamil.narzedzia import _oddaj

    def plik(nazwa: str) -> Path:
        return pl.znajdz(nazwa, p.katalogi())

    def obraz(nazwa: str) -> Path:
        f = plik(nazwa)
        if not obrazy.obraz(f):
            raise BladPamieci(f"„{f.name}” to nie obraz: na slajd wchodzi PNG, JPG, WEBP, HEIC, GIF, TIFF albo BMP")
        return f

    sciezka = p.katalog_wynikow() / pl.nazwa_pliku(a.get("nazwa") or "", ".pptx")
    ile = prezentacje.zrob(
        sciezka,
        a.get("slajdy"),
        kolor=str(a.get("kolor") or ""),
        logo=obraz(a["logo"]) if a.get("logo") else None,
        szablon=plik(a["szablon"]) if a.get("szablon") else None,
        plik=obraz,
    )
    _oddaj(p, sciezka)
    tekst = f"Gotowe: {sciezka.name}, slajdów: {ile}. {_uwagi(sciezka)}"
    if any(isinstance(s.get("wykres"), dict) and s["wykres"].get("typ") == wykresy.KOLO for s in a["slajdy"]):
        tekst += (
            " Wykres kołowy widać w PowerPoincie, Keynote i Google Slides, ale nie w szybkim podglądzie na iPhonie i "
            "Macu; gdy odbiorca obejrzy plik w poczcie, bezpieczniejsze są słupki poziome."
        )
    return podglad_plikow.dolacz(f"{tekst} {ODDANIE}", [sciezka])


def _podglad(p: Praca, a: dict) -> str | tuple[str, bytes, str]:
    plik = pl.znajdz(a.get("nazwa") or "", p.katalogi())
    strony = a.get("strony") or None
    if strony is not None and (not isinstance(strony, list) or not all(type(s) is int for s in strony)):
        raise BladPamieci("strony: lista numerów, np. [7, 8]")
    g = podglad_plikow.podglad(plik, strony)
    tekst = f"{plik.name}: {podglad_plikow.opis(plik, g)}"
    if plik.suffix.lower() == ".pptx":
        tekst += f" {_uwagi(plik)}"
    return f"{tekst} Do rozmowy nic nie wysłano.", g.dane, g.mime


def _uwagi(plik: Path) -> str:
    try:
        uwagi = prezentacje.sprawdz(plik)
    except Exception:  # nietypowy plik od człowieka: obraz slajdów i tak jest, brakuje tylko uwag
        log.exception("sprawdzenie układu prezentacji")
        return "Układu nie dało się sprawdzić programem: oceń go z obrazu."
    if not uwagi:
        return "Układ sprawdzony: teksty mieszczą się w polach, nic nie wystaje poza slajd."
    return "Do poprawy: " + "; ".join(uwagi[:12]) + (f"; i {len(uwagi) - 12} innych" if len(uwagi) > 12 else "") + "."


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    slajdy = {"type": "array", "items": prezentacje.SLAJD}
    return [
        Narzedzie(
            "wykres_utworz",
            "Zrób wykres PNG z podanych liczb: słupki, linia, obszar, koło, punkty. Dostajesz gotowy obraz do obejrzenia i "
            "policzone fakty (największa, najmniejsza, suma, zmiana), a plik do wskazania w plik_wyslij.",
            {
                "tytul": ("string", True, "najlepiej wniosek, np. „Czerwiec był najlepszym miesiącem”"),
                "dane": (WYKRES, True, "liczby i rodzaj wykresu"),
                "podtytul": ("string", False, "co i za jaki okres, np. „Sprzedaż netto, styczeń do czerwca 2026”"),
                "zrodlo": ("string", False, "skąd są liczby"),
                "cel": ("number", False, "pozioma linia odniesienia: cel, limit albo średnia"),
                "nazwa": ("string", False, "nazwa pliku; brak: z tytułu"),
            },
            _wykres,
            "Dużo surowych danych najpierw przelicz w kod_uruchom. Nietypowy wykres (mapa ciepła, pudełkowy, kilka osi) "
            "zrób tam przez matplotlib.",
            pliki=True,
        ),
        Narzedzie(
            "prezentacja_utworz",
            "Zrób prezentację PPTX 16:9 ze slajdów opisanych treścią: punkty, duże liczby, kolumny, tabela, wykres, obraz, "
            "notatki prelegenta. Układ, wielkość tekstu i kolory dobiera kod; wykresy i tabele da się potem edytować. "
            "Dostajesz obraz gotowych slajdów i listę miejsc, które się nie mieszczą.",
            {
                "nazwa": ("string", True, "nazwa pliku, np. „Wyniki 2026”"),
                "slajdy": (slajdy, True, "slajdy po kolei; na jednym najwyżej dwie części, np. wykres i punkty"),
                "kolor": ("string", False, "główny kolor firmy, np. #0B7A4B; brak: niebieski"),
                "logo": ("string", False, "nazwa pliku z logo, trafi na pierwszy slajd"),
                "szablon": (
                    "string",
                    False,
                    "nazwa pliku PPTX firmy: prezentacja weźmie z niego tło, kolory i czcionki (stare slajdy znikną)",
                ),
            },
            _prezentacja,
            "Jeden slajd to jedna myśl. Liczby bierz z plików i wyników programów. Obejrzyj podgląd i popraw slajd, który "
            "wygląda źle, zanim oddasz plik.",
            pliki=True,
        ),
        Narzedzie(
            "plik_podglad",
            "Zobacz plik zlecenia tak, jak zobaczy go człowiek: PPTX, PDF (także skan), Word, Excel albo obraz. Do sześciu "
            "stron na jednym obrazie, jedna strona w dużym powiększeniu. Tylko dla Ciebie: nic nie wysyła do rozmowy.",
            {
                "nazwa": ("string", True, "nazwa pliku ze zlecenia"),
                "strony": (
                    {"type": "array", "items": {"type": "integer"}},
                    False,
                    "numery stron albo slajdów, np. [3]; brak: pierwsze sześć, a w arkuszu początek każdej karty",
                ),
            },
            _podglad,
            "Przydaje się przed oddaniem pliku z kod_uruchom i przy skanie: gdy plik_czytaj nie ma jego tekstu albo ma w nim niepewne liczby.",
            pliki=True,
            czyta=True,
        ),
    ]
