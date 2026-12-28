"""Czekanie na to, co strona robi sama: generuje odpowiedź, obraz albo plik, przelicza, wczytuje następny krok.

Samo wczytanie strony ma `Przegladarka.czekaj` (okno.py) i tutaj też to ono pilnuje, żeby nie patrzeć na starą stronę.
Okna nie trzymamy: blokada jest zajęta tylko na jedno spojrzenie, więc inne zlecenia pracują w tym czasie na swoich
kartach. Jedno wywołanie kończy się przed limitem czasu narzędzi u dostawców AI; dłuższe rzeczy to to samo wywołanie
jeszcze raz, bez klikania na stronie."""

from __future__ import annotations

import time
from contextlib import suppress
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import pobrania
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.przegladarka.okno import Przegladarka

NAJDLUZEJ_S = 140  # razem z odczytem na koniec mieści się w 180 s, które dostawcy dają na jedno narzędzie
NA_START_S = 5.0  # strona bywa spóźniona: „Generuję” pojawia się, a przycisk gaśnie chwilę po kliknięciu
BEZ_ODPOWIEDZI_S = 20.0
CO_ILE = ((10.0, 0.5), (60.0, 1.0), (float("inf"), 2.0))  # po tylu sekundach co tyle zaglądamy
WARUNKI = ("tekst", "zniknie", "adres", "aktywny", "pobranie", "bez_zmian")
NIE_KLIKAJ = "Nie klikaj drugi raz tego, co to uruchomiło: strona mogłaby zacząć od nowa albo policzyć to podwójnie."


def _czas(s: float) -> str:
    s = round(s)
    return f"{s} s" if s < 60 else f"{s // 60} min" + (f" {s % 60} s" if s % 60 else "")


@dataclass
class _Element:
    """Element z ostatniego odczytu. Strona bywa rysowana od nowa, więc oprócz numeru znamy jego rolę i nazwę."""

    nr: int
    znacznik: str
    rola: str
    nazwa: str

    def dla_strony(self) -> dict:
        return {"nr": self.nr, "znacznik": self.znacznik, "rola": self.rola, "nazwa": self.nazwa}

    def __str__(self) -> str:
        return f"[{self.nr}] „{self.nazwa}”" if self.nazwa else f"[{self.nr}]"


@dataclass
class _Czekanie:
    teksty: list[str] = field(default_factory=list)
    zniknie: str | _Element = ""
    adres: str = ""
    aktywny: _Element | None = None
    pobranie: bool = False
    bez_zmian: float = 0
    start: float = field(default_factory=time.monotonic)
    # to, co widać było do tej pory
    odcisk: Any = None
    zmiana: float = 0  # kiedy treść ostatnio się zmieniła; 0: ani razu
    bylo: bool = False  # element albo tekst do zniknięcia był na stronie
    brak: int = 0  # ile spojrzeń z rzędu go nie ma
    nieaktywny: bool = False
    widok: dict = field(default_factory=dict)

    @property
    def minelo(self) -> float:
        return time.monotonic() - self.start

    def pytanie(self) -> dict:
        znika = self.zniknie
        return {
            "teksty": self.teksty,
            "zniknie": znika if isinstance(znika, str) else "",
            "znika": znika.dla_strony() if isinstance(znika, _Element) else None,
            "wlacza": self.aktywny.dla_strony() if self.aktywny else None,
        }

    def spojrzenie(self, d: dict) -> str:
        """Co się stało; "": jeszcze nic z tego, na co czekamy."""
        self.widok = d
        teraz = time.monotonic()
        if self.odcisk is not None and d["odcisk"] != self.odcisk:
            self.zmiana = teraz
        self.odcisk = d["odcisk"]
        od_razu = self.minelo < 2
        if self.adres and self.adres.casefold() in d["adres"].casefold():
            return "Strona ma już ten adres" + (", i to od początku czekania." if od_razu else ".")
        for t, jest in zip(self.teksty, d["teksty"], strict=True):
            if jest:
                return (
                    f"Tekst „{t}” był na stronie od razu. Jeśli to stary napis, poczekaj na coś innego: aż zniknie "
                    "napis o pracy (zniknie), przycisk się włączy (aktywny) albo treść przestanie się zmieniać (bez_zmian)."
                    if od_razu
                    else f"Pojawił się tekst „{t}”."
                )
        return self._zniknelo(d) or self._wlaczony(d) or self._ustalo(teraz)

    def _zniknelo(self, d: dict) -> str:
        if not self.zniknie:
            return ""
        co = f"„{self.zniknie}”" if isinstance(self.zniknie, str) else str(self.zniknie)
        if d["jest"]:
            self.bylo, self.brak = True, 0
            return ""
        self.brak += 1
        if self.bylo:  # dwa razy: napis przerysowany w połowie znika na mgnienie
            return f"Zniknęło {co}." if self.brak > 1 else ""
        return (
            f"{co} nie ma na stronie od początku czekania, więc nic nie zniknęło." if self.minelo > NA_START_S else ""
        )

    def _wlaczony(self, d: dict) -> str:
        if self.aktywny is None:
            return ""
        if d["wlaczony"] is not True:  # nieaktywny albo na chwilę go nie ma
            self.nieaktywny = True
            return ""
        if self.nieaktywny:
            return f"{self.aktywny} jest już aktywny."
        return f"{self.aktywny} był aktywny przez cały czas." if self.minelo > NA_START_S else ""

    def _ustalo(self, teraz: float) -> str:
        if not self.bez_zmian:
            return ""
        if self.zmiana:
            return (
                f"Treść strony nie zmienia się od {_czas(self.bez_zmian)}."
                if teraz - self.zmiana >= self.bez_zmian
                else ""
            )
        # Zanim cokolwiek się zmieni, strona może dopiero zaczynać: cisza na początku znaczy mniej niż cisza po pracy.
        if self.minelo >= max(15.0, 3 * self.bez_zmian):
            return f"Treść strony nie zmieniła się ani razu przez {_czas(self.minelo)}."
        return ""

    def cisza(self) -> str:
        if not self.zmiana:
            return "Przez ten czas treść strony się nie zmieniła."
        return f"Treść strony zmieniła się ostatnio {_czas(time.monotonic() - self.zmiana)} temu."


def _element(p: Praca, nr: int, po_co: str) -> _Element:
    o = p.odczyt_strony
    el = o.elementy.get(nr) if o is not None and not o.okienko else None
    if o is None or el is None:
        raise BladPamieci(
            f"w ostatnim odczycie nie ma elementu [{nr}] ({po_co}). Zrób przegladarka_odczyt i weź numer z niego"
        )
    return _Element(nr, o.znacznik, str(el.get("rola") or ""), str(el.get("nazwa") or ""))


def _z_argumentow(p: Praca, a: dict) -> _Czekanie:
    teksty = [x.strip() for x in (a.get("tekst") or "").split("|") if x.strip()]
    znika: str | _Element = str(a.get("zniknie") or "").strip()
    if (numer := znika.strip("[] ")).isdigit() and znika != numer:
        znika = _element(p, int(numer), "zniknie")
    aktywny = _element(p, int(a["aktywny"]), "aktywny") if a.get("aktywny") is not None else None
    bez_zmian = max(2.0, float(a["bez_zmian"])) if a.get("bez_zmian") else 0
    c = _Czekanie(teksty, znika, (a.get("adres") or "").strip(), aktywny, bool(a.get("pobranie")), bez_zmian)
    if not any((teksty, znika, c.adres, aktywny, c.pobranie, bez_zmian, a.get("sekundy"))):
        raise BladPamieci(
            f"podaj, na co czekać: {', '.join(WARUNKI)} (kilka naraz: kończy pierwszy spełniony) albo same sekundy"
        )
    return c


def _pobrane(b: Przegladarka, karta: str) -> str:
    """Notatki okna przychodzą raz, więc to, co tu zobaczymy, odkładamy do odczytu na koniec."""
    u = pobrania.uwagi_okna(b, karta)
    pobrania.odloz(b, karta, {k: v for k, v in u.items() if k != "pobieraSie"})
    if not u.get("pobrania") or u.get("pobieraSie"):
        return ""
    udane = [n for n in u["pobrania"] if n.get("stan") not in (pobrania.ODRZUCONO, pobrania.PRZERWANO)]
    return "Pobieranie się skończyło." if udane else "Pobieranie się nie udało."


def _przerwij(p: Praca) -> str:
    k = p.bramka
    if k is None:
        return ""
    if k.czy_zatrzymane:
        return "Zadanie zatrzymano, więc nie czekam dalej."
    return "Człowiek właśnie coś dopisał, więc nie czekam dalej." if k.obudz() else ""


def _spojrz(b: Przegladarka, karta: str, c: _Czekanie) -> str:
    if c.pobranie and (koniec := _pobrane(b, karta)):
        return koniec
    d = b.js(karta, "czekanie", **c.pytanie()) or {}
    return "" if b._w_drodze(karta, d["adres"]) else c.spojrzenie(d)  # w drodze: na karcie jest jeszcze stara strona


def _po_limicie(p: Praca, b: Przegladarka, karta: str, c: _Czekanie) -> str:
    d = c.widok
    linie = [
        f"Minęło {_czas(c.minelo)}, a tego, na co czekasz, jeszcze nie ma. {c.cisza()}",
        f"Strona: {d.get('tytul') or ''} ({d.get('adres') or ''})" if d else "",
        f"Koniec tekstu na stronie: „{d['koniec']}”" if d.get("koniec") else "",
        "Możesz czekać dalej tym samym wywołaniem; numery z ostatniego odczytu są nadal ważne. " + NIE_KLIKAJ,
        "Gdy coś wygląda na błąd albo pytanie strony, zrób przegladarka_odczyt.",
        npz._uwagi(b, karta, p),
    ]
    return "\n".join(x for x in linie if x)


@npz._bez_blokady
def _czekaj(p: Praca, a: dict) -> str:
    c = _z_argumentow(p, a)
    limit = max(1.0, min(float(a.get("sekundy") or NAJDLUZEJ_S), NAJDLUZEJ_S))
    b = npz._moje(p)
    with npz._blokada:
        if not b.dziala():
            raise BladPamieci(
                "okno internetowe Kamila jest zamknięte; najpierw otwórz stronę (przegladarka_otworz z adresem)"
            )
        o = p.odczyt_strony
        swoja = o is not None and o.przegladarka == npz._ktora(b) and b._jest(o.karta)
        karta = o.karta if o is not None and swoja else npz._moja_karta(p, b)
        with suppress(OkienkoStrony):  # o okienku powie pierwsze spojrzenie
            npz._pilnuj_karty(p, b, karta)
    cisza_od, wynik = 0.0, ""
    while not wynik:
        if wynik := _przerwij(p):
            break
        try:
            with npz._blokada:
                wynik = _spojrz(b, karta, c)
            cisza_od = 0.0
        except OkienkoStrony:
            wynik = "Strona pyta w okienku i czeka na odpowiedź."
        except BladCDP:
            with npz._blokada:
                jest = b.dziala() and b._jest(karta)
            if not jest:
                wynik = "Karta, na której czekałem, się zamknęła; dalej pracujesz w tej, którą pokazuje odczyt."
            else:  # strona właśnie się zmienia
                cisza_od = cisza_od or time.monotonic()
                if time.monotonic() - cisza_od > BEZ_ODPOWIEDZI_S:
                    raise
        if wynik:
            break
        zostalo = limit - c.minelo
        if zostalo <= 0:
            if not any(a.get(k) for k in WARUNKI):
                wynik = f"Minęło {_czas(c.minelo)}."
                break
            with npz._blokada:
                npz._pilnuj_karty(p, b, karta)
                return _po_limicie(p, b, karta, c)
        time.sleep(min(zostalo, next(co for do, co in CO_ILE if c.minelo < do)))
    czas = c.minelo
    with npz._blokada:
        if not (b.dziala() and b._jest(karta)):
            karta = npz._moja_karta(p, b)
        with suppress(OkienkoStrony, BladCDP):
            b.czekaj(karta, 10)
        return f"{wynik} Czekanie: {_czas(czas)}.\n\n" + npz._odczytaj(p, b, karta)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "przegladarka_czekaj",
            "Poczekaj, aż strona skończy coś, co robi sama: generowanie tekstu, obrazu, głosu albo filmu, przeliczanie, "
            "pobieranie pliku. Podaj jeden warunek albo kilka; kończy pierwszy spełniony i dostajesz nowy odczyt. Do "
            f"{NAJDLUZEJ_S} s w jednym wywołaniu; gdy to za mało, wynik mówi, co widać, i czekasz dalej tak samo.",
            {
                "tekst": (
                    "string",
                    False,
                    "aż pojawi się ten tekst albo jeden z kilku rozdzielonych „|”, np. „Pobierz | Wystąpił błąd”",
                ),
                "zniknie": (
                    "string",
                    False,
                    "aż zniknie ten tekst (np. „Generuję”) albo element z odczytu, podany w nawiasie: „[12]”",
                ),
                "aktywny": ("integer", False, "aż ten przycisk albo pole (nr z odczytu) da się użyć"),
                "adres": ("string", False, "aż adres strony będzie zawierał ten fragment"),
                "pobranie": ("boolean", False, "true: aż plik się pobierze (albo pobieranie się nie uda)"),
                "bez_zmian": (
                    "integer",
                    False,
                    "aż treść nie zmieni się przez tyle sekund, np. 5, gdy strona dopisuje odpowiedź na oczach",
                ),
                "sekundy": ("integer", False, f"ile najwyżej czekać, do {NAJDLUZEJ_S} (domyślnie tyle)"),
            },
            _czekaj,
            "Sam na nic nie klika. Wielkość liter nie ma znaczenia, a tekst wpisany w polach się nie liczy.",
            wlaczone=npz.wlaczone,
            czyta=True,
            powtarzalne=True,
        )
    ]
