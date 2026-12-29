"""Strona tak, jak widać ją na telefonie, tablecie i w ciemnym wyglądzie: karta Kamila udaje inny ekran.

Zmienia się tylko to, co strona wie o ekranie (rozmiar, dotyk, kolory, nazwa przeglądarki). Karta, logowania i treść
zostają. Wynik to obraz i lista rzeczy, które na tym ekranie są zepsute, więc Kamil nie zgaduje z samego obrazka."""

from __future__ import annotations

import re
import time
import weakref
from contextlib import suppress
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.aplikacja import CzlowiekMaOkno, OdmowaMostu
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony
from openkamil.przegladarka.okno import BladPrzegladarki

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.przegladarka.okno import Przegladarka

# Typowe ekrany w punktach CSS. Gęstość 2 wystarcza do obejrzenia, a obraz nie rośnie bez potrzeby.
EKRANY = {"telefon": (390, 844), "tablet": (820, 1180)}
KOMPUTER = "komputer"
KOLORY = {"jasne": "light", "ciemne": "dark", "zwykle": ""}
NAJWYZEJ_EKRANOW = 5  # cała strona na jednym obrazie: dłuższej i tak nie da się na nim przeczytać
PO_ZMIANIE_S = 0.4  # strona układa się od nowa i kończy krótkie animacje


@dataclass(frozen=True)
class Widok:
    ekran: str = KOMPUTER  # telefon | tablet | komputer | „1024 px”
    szer: int = 0  # 0: tyle, ile ma okno
    wys: int = 0
    dotyk: bool = False
    kolory: str = "zwykle"

    @property
    def zwykly(self) -> bool:
        return not self.szer and self.kolory == "zwykle"

    def opis(self) -> str:
        czesci = []
        if self.szer:
            czesci.append(f"{self.ekran}, {self.szer}×{self.wys}")
        if self.kolory != "zwykle":
            czesci.append(f"{self.kolory} kolory")
        return ", ".join(czesci) or "zwykłe okno"


@dataclass
class _Ustawiony:
    widok: Widok
    okno: Przegladarka
    praca: Any  # weakref: czyje to ustawienie, żeby po zleceniu karta wróciła do zwykłego widoku


_ustawione: dict[tuple[str, str], _Ustawiony] = {}


def jaki(b: Przegladarka, karta: str) -> Widok:
    u = _ustawione.get((npz._ktora(b), karta))
    return u.widok if u else Widok()


def dopisek(b: Przegladarka, karta: str) -> str:
    """Do odczytu: strona wygląda teraz inaczej niż na komputerze, więc w menu i w układzie też może być co innego."""
    w = jaki(b, karta)
    if w.zwykly:
        return ""
    return f"Karta jest w widoku: {w.opis()}. Zwykły przywraca przegladarka_widok z ekran={KOMPUTER} i kolory=zwykle."


# --- ustawianie -------------------------------------------------------------------------------------------------------
def _ua(ua: str, ekran: str) -> str:
    """Nazwa przeglądarki z telefonu z Androidem, z tym samym numerem Chrome co silnik: część serwisów po niej wybiera
    wersję na telefon."""
    m = re.search(r"Chrome/(\d+)", ua)
    mobile = "Mobile " if ekran == "telefon" else ""
    return (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{m[1] if m else '150'}.0.0.0 {mobile}Safari/537.36"
    )


def _polecenia(w: Widok, ua: str) -> list[tuple[str, dict]]:
    """Komplet poleceń: każde ustawia albo cofa jedną rzecz, więc ten sam ciąg prowadzi z każdego widoku do każdego."""
    wynik: list[tuple[str, dict]] = []
    if w.szer:
        ekran = {"width": w.szer, "height": w.wys, "screenWidth": w.szer, "screenHeight": w.wys}
        wynik.append(("Emulation.setDeviceMetricsOverride", {**ekran, "deviceScaleFactor": 2, "mobile": w.dotyk}))
    else:
        wynik.append(("Emulation.clearDeviceMetricsOverride", {}))
    dotyk = {"enabled": True, "maxTouchPoints": 5} if w.dotyk else {"enabled": False}
    wynik.append(("Emulation.setTouchEmulationEnabled", dotyk))
    wynik.append(("Emulation.setUserAgentOverride", _przedstaw(w, ua)))
    media = [{"name": "prefers-color-scheme", "value": KOLORY[w.kolory]}]
    wynik.append(("Emulation.setEmulatedMedia", {"features": media}))
    return wynik


def _przedstaw(w: Widok, ua: str) -> dict:
    if not w.dotyk:
        return {"userAgent": ""}
    nowy = _ua(ua, w.ekran)
    wersja = re.search(r"Chrome/(\d+)", nowy)[1]  # type: ignore[index]
    dane = {
        "brands": [{"brand": "Chromium", "version": wersja}],
        "platform": "Android",
        "platformVersion": "10",
        "architecture": "",
        "model": "",
        "mobile": w.ekran == "telefon",
    }
    return {"userAgent": nowy, "platform": "Linux armv81", "userAgentMetadata": dane}


def ustaw(b: Przegladarka, karta: str, w: Widok, p: Praca | None) -> None:
    klucz = (npz._ktora(b), karta)
    if w == jaki(b, karta):
        return
    ua = str((b.js(karta, "widok_stan") or {}).get("ua") or "")
    try:
        b.emuluj(karta, _polecenia(w, ua))
    except OdmowaMostu as e:
        if "niedostępne" in str(e):
            raise BladPamieci(
                "ta wersja aplikacji OpenKamil nie umie jeszcze pokazać strony jak na telefonie ani w ciemnych kolorach. "
                "Człowiek zaktualizuje aplikację: OpenKamil › Sprawdź aktualizacje. Do tego czasu zwykły widok pokazuje "
                "przegladarka_zrzut"
            ) from e
        raise
    if w.zwykly:
        _ustawione.pop(klucz, None)
    else:
        _ustawione[klucz] = _Ustawiony(w, b, weakref.ref(p) if p is not None else lambda: None)


def zwykly(b: Przegladarka, karta: str) -> None:
    """Przed oddaniem karty człowiekowi: on patrzy na nią na komputerze. Nieudane nie zatrzymuje oddania."""
    with suppress(BladCDP, BladPrzegladarki, BladPamieci, OkienkoStrony):
        ustaw(b, karta, Widok(), None)


def przenies(b: Przegladarka, stara: str, nowa: str, p: Praca) -> None:
    """Link z karty w widoku telefonu otworzył się w nowej: na telefonie też byłaby to strona na telefon."""
    if stara != nowa and not (w := jaki(b, stara)).zwykly:
        with suppress(BladCDP, BladPrzegladarki, BladPamieci, OkienkoStrony):
            ustaw(b, nowa, w, p)


def po_zleceniu(p: Praca) -> None:
    """Koniec zlecenia: karty wracają do zwykłego widoku. Gdy czeka zgoda na krok z tej strony, układ zostaje, bo w
    innym układzie zatwierdzony przycisk mógłby zniknąć."""
    if getattr(p, "szkice", None):
        return
    for (_, karta), u in list(_ustawione.items()):
        if u.praca() in (p, None):
            zwykly(u.okno, karta)
    zywe = {id(u.okno): u.okno for u in _ustawione.values()}
    for b in zywe.values():  # karta zamknięta: nie ma czego przywracać
        with suppress(BladCDP, BladPrzegladarki):
            jest = {k["id"] for k in b.karty()}
            for klucz in [k for k, u in _ustawione.items() if u.okno is b and k[1] not in jest]:
                del _ustawione[klucz]


# --- narzędzie --------------------------------------------------------------------------------------------------------
def _z_argumentow(teraz: Widok, a: dict) -> Widok:
    ekran, szer, kolory = a.get("ekran"), a.get("szerokosc"), a.get("kolory")
    w = teraz
    if szer is not None:
        if not 240 <= int(szer) <= 3000:
            raise BladPamieci("szerokosc: od 240 do 3000 pikseli")
        szer = int(szer)
        dotyk = ekran in EKRANY or (ekran is None and szer <= 1100)
        wys = 844 if szer <= 500 else 1180 if dotyk else 900
        w = replace(w, ekran=ekran or f"{szer} px", szer=szer, wys=wys, dotyk=dotyk)
    elif ekran == KOMPUTER:
        w = replace(w, ekran=KOMPUTER, szer=0, wys=0, dotyk=False)
    elif ekran:
        if ekran not in EKRANY:
            raise BladPamieci(f"ekran: {', '.join([*EKRANY, KOMPUTER])}, albo podaj szerokosc w pikselach")
        w = replace(w, ekran=ekran, szer=EKRANY[ekran][0], wys=EKRANY[ekran][1], dotyk=True)
    if (poziomo := a.get("poziomo")) is not None:
        if not w.szer:
            raise BladPamieci("poziomo dotyczy telefonu albo tabletu: podaj też ekran")
        if poziomo != (w.szer > w.wys):
            w = replace(w, szer=w.wys, wys=w.szer)
    if kolory:
        if kolory not in KOLORY:
            raise BladPamieci(f"kolory: {', '.join(KOLORY)}")
        w = replace(w, kolory=kolory)
    return w


def _lista(co: list) -> str:
    return ", ".join(f"„{x}”" for x in co)


def _ocena(o: dict, w: Widok) -> list[str]:
    """Co na tym ekranie przeszkadza człowiekowi. Pusto: nic takiego nie widać."""
    wynik = []
    if o.get("nieprzygotowana"):
        wynik.append(
            "Strona nie jest zrobiona na telefon (brak <meta name=viewport content=width=device-width>), więc telefon "
            "pokazuje ją całą w miniaturze."
        )
    if o.get("za_szeroka"):
        wystaje = f" Wystaje: {_lista(o['wystaje'])}." if o.get("wystaje") else ""
        wynik.append(f"Strona przewija się w bok: ma {o['za_szeroka']} px na ekranie {o['szer']} px.{wystaje}")
    if o.get("male"):
        wynik.append(f"Za małe do trafienia palcem (poniżej 24 px, takich: {o['male']}): {_lista(o['male_nazwy'])}.")
    if o.get("drobne"):
        wynik.append(f"Bardzo drobny tekst (poniżej 11 px, takich: {o['drobne']}): {_lista(o['drobne_teksty'])}.")
    if o.get("nieczytelne"):
        wynik.append(f"Tekst prawie zlewa się z tłem (takich: {o['nieczytelne']}): {_lista(o['nieczytelne_teksty'])}.")
    if w.kolory == "ciemne" and o.get("jasne_tlo"):
        wynik.append("Strona nie ma ciemnego wyglądu: tło dalej jest jasne.")
    return wynik


def _zrzut(b: Przegladarka, karta: str, w: Widok, *, cala: bool) -> tuple[bytes, str]:
    """(obraz, uwaga). Cała strona to jeden długi obraz, do kilku ekranów."""
    if not cala:
        return b.zrzut(karta), ""
    s = b.js(karta, "widok_stan") or {}
    szer, wys = int(s.get("szer") or 0), int(s.get("wys") or 0)
    calosc = int(s.get("calosc_wys") or 0)
    if calosc <= wys or not szer or not wys:
        return b.zrzut(karta), ""
    ile = min(calosc, wys * NAJWYZEJ_EKRANOW)
    dane = b.zrzut(karta, {"x": 0, "y": 0, "width": szer, "height": ile, "scale": 1 / (2 if w.szer else 1)})
    return dane, "" if ile == calosc else f" Na obrazie jest góra strony, {round(100 * ile / calosc)}% całości."


@npz._pod_blokada
def _widok(p: Praca, a: dict) -> tuple[str, bytes, str] | str:
    b = npz._moje(p)
    karta = npz._moja_karta(p, b)
    npz._pilnuj_karty(p, b, karta)
    w = _z_argumentow(jaki(b, karta), a)
    zmiana = w != jaki(b, karta)
    dawny_dotyk = jaki(b, karta).dotyk
    ustaw(b, karta, w, p)
    if zmiana:
        time.sleep(PO_ZMIANIE_S)
    b.narysuj(karta)
    o = b.js(karta, "widok_ocena", mobilny=w.dotyk, dotyk=w.dotyk) or {}
    try:
        dane, uwaga = _zrzut(b, karta, w, cala=bool(a.get("cala")))
    except (CzlowiekMaOkno, OkienkoStrony):
        raise
    except (BladCDP, BladPrzegladarki) as e:
        dane, uwaga = b"", f" Obrazu nie ma ({e}), poniżej jest to, co widać z samej strony."
    npz._zrodlo(p, o.get("adres"))
    zle = _ocena(o, w)
    opis = f"Widok: {w.opis()}. Strona „{o.get('tytul') or ''}” ({o.get('adres') or ''}).{uwaga}"
    if a.get("do_rozmowy") and dane and not p.przeglad:
        host = urlsplit(o.get("adres") or "").hostname or ""
        plik = npz._zapisz_zrzut(p, dane, o.get("adres") or f"//{host}")
        opis += f" Obraz zapisany jako „{plik.name}” i pójdzie do rozmowy z Twoją odpowiedzią."
    opis += (
        "\nDo poprawy na tym ekranie:\n" + "\n".join(f"- {x}" for x in zle)
        if zle
        else ("\nNic nie wystaje poza ekran i tekst da się przeczytać; resztę oceń na obrazie.")
    )
    if zmiana and w.dotyk != dawny_dotyk and (o.get("adres") or "").startswith("http"):
        opis += (
            "\nUkład zmienił się od razu, bez wczytywania. Serwis z osobną stroną na telefon pokaże ją dopiero po "
            "otwarciu adresu jeszcze raz (przegladarka_otworz)."
        )
    if not w.zwykly:
        opis += "\nTen widok zostaje na karcie do końca zlecenia albo do zmiany tym samym narzędziem."
    if not dane:
        return opis
    from openkamil.obrazy import zrzut_dla_modelu

    obraz, mime = zrzut_dla_modelu(dane)
    return opis, obraz, mime


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    def z(*w: str) -> dict:
        return {"type": "string", "enum": list(w)}

    return [
        Narzedzie(
            "przegladarka_widok",
            "Zobacz aktywną kartę tak, jak widać ją na telefonie, tablecie albo w ciemnych kolorach. Daje obraz i listę "
            "tego, co na tym ekranie jest zepsute: co wystaje w bok, czego nie trafi palec, jaki tekst jest nieczytelny. "
            "Dobre do sprawdzenia strony, którą robisz, i cudzej. Karta i logowania zostają, nic się nie wysyła.",
            {
                "ekran": (z(*EKRANY, KOMPUTER), False, "bez tego zostaje ekran ustawiony teraz"),
                "szerokosc": ("integer", False, "własna szerokość w pikselach, np. 320 albo 1440"),
                "poziomo": ("boolean", False, "true: telefon albo tablet obrócony na bok"),
                "kolory": (z(*KOLORY), False, "jaki wygląd ma ustawiony człowiek w systemie"),
                "cala": ("boolean", False, f"true: cała strona na jednym obrazie, do {NAJWYZEJ_EKRANOW} ekranów"),
                "do_rozmowy": ("boolean", False, "true: wyślij obraz człowiekowi razem z odpowiedzią"),
            },
            _widok,
            "Klikać i pisać możesz dalej w tym widoku; po zmianie ekranu weź nowy odczyt.",
            wlaczone=npz.wlaczone,
            czyta=True,
        )
    ]
