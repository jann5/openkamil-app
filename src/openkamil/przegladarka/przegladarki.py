"""Lista przeglądarek Kamila bez aplikacji („Główna”, „Firma A”, „Prywatne”), każda z osobnym, trwałym profilem.

W aplikacji OpenKamil listę i sesje trzyma sama aplikacja (desktop/przegladarki.js), a Kamil pyta o nie przez most.
Tu jest to samo dla `kamil serwer` z wiersza poleceń: plik `przegladarki.json` w katalogu danych i jeden katalog
profilu na przeglądarkę. Nazwa i kolor to tylko podpis; logowania zależą od stałego, losowego id. Pierwsza przeglądarka
zostaje na profilu sprzed tej funkcji.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import time
import unicodedata
from pathlib import Path

from openkamil.przegladarka.okno import BladPrzegladarki

GLOWNA = "glowna"
NAZWA_GLOWNEJ = "Główna"
PLIK = "przegladarki.json"
PROFIL = "przegladarka-profil"  # profil pierwszej przeglądarki; następne: przegladarka-profil-<id>
NAJWIECEJ = 20
NAJWIECEJ_OSOB = 200  # osobne przeglądarki osób z zespołu (na serwerze) nie zabierają miejsca firmowym
NAZWA_MAX = 40
# Te same odcienie co w aplikacji (desktop/przegladarki.js): kropka albo kreska obok nazwy.
BARWY = {
    "niebieski": "#3b6cf0",
    "zielony": "#2f9e5b",
    "pomaranczowy": "#e8862e",
    "fioletowy": "#8a5cf0",
    "rozowy": "#e0559b",
    "turkusowy": "#1f9aa8",
    "czerwony": "#d9453c",
    "szary": "#7d879f",
}
KOLORY = tuple(BARWY)
_LOSOWE_ID = re.compile(r"[0-9a-f]{32}")


def _id_ok(id_: object) -> bool:
    return id_ == GLOWNA or (isinstance(id_, str) and _LOSOWE_ID.fullmatch(id_) is not None)


def oczysc(tekst: object) -> str:
    znaki = "".join(" " if unicodedata.category(z) in ("Cc", "Cf") else z for z in str(tekst or ""))
    return " ".join(znaki.split())


def katalog_profilu(katalog: Path, id_: str) -> Path:
    """Zły identyfikator to błąd: nigdy nie wchodzimy wtedy do profilu innej przeglądarki."""
    if not _id_ok(id_):
        raise BladPrzegladarki("zły identyfikator przeglądarki")
    return katalog / (PROFIL if id_ == GLOWNA else f"{PROFIL}-{id_}")


def profile_na_dysku(katalog: Path) -> list[Path]:
    """Katalogi profili wszystkich przeglądarek, także zdjętych z listy."""
    return [
        p
        for p in sorted(katalog.glob(f"{PROFIL}*"))
        if p.is_dir() and (p.name == PROFIL or _LOSOWE_ID.fullmatch(p.name.removeprefix(f"{PROFIL}-")))
    ]


def _skasuj(profil: Path) -> None:
    """Cały profil z logowaniami. Przeglądarka, która się dopiero kończy, sama kasuje swoje pliki: plik, który zniknie
    w trakcie, przerywa rmtree i reszta by została, więc kasujemy do skutku."""
    for _ in range(50):
        try:
            return shutil.rmtree(profil)
        except FileNotFoundError:
            if not profil.exists():
                return
            time.sleep(0.05)
    shutil.rmtree(profil)


def _prywatna(wpis: dict, tak: bool) -> dict:
    """Prywatna: korzysta z niej tylko właściciel komputera, nie zespół. Pole jest we wpisie tylko, gdy tak jest."""
    wpis.pop("prywatna", None)
    if tak:
        wpis["prywatna"] = True
    return wpis


def brak(lista: list[dict]) -> BladPrzegladarki:
    nazwy = ", ".join(f"„{w['nazwa']}”" for w in lista)
    return BladPrzegladarki(f"nie ma takiej przeglądarki. Są: {nazwy}. Wybierz jedną z nich albo dodaj nową")


class Lista:
    def __init__(self, katalog: Path) -> None:
        self.katalog = Path(katalog)
        self._plik = self.katalog / PLIK

    def _odzyskaj(self) -> list[dict]:
        """Lista zginęła albo jest uszkodzona, a logowania są dalej na dysku: przeglądarki wracają z nazwą zastępczą."""
        lista = [{"id": GLOWNA, "nazwa": NAZWA_GLOWNEJ, "kolor": KOLORY[0]}]
        for p in profile_na_dysku(self.katalog):
            if p.name != PROFIL:
                id_ = p.name.removeprefix(f"{PROFIL}-")
                lista.append({"id": id_, "nazwa": f"Odzyskana {len(lista)}", "kolor": self._kolor(lista)})
        return lista

    def lista(self) -> list[dict]:
        try:
            surowe = json.loads(self._plik.read_text(encoding="utf-8"))["przegladarki"]
            if not isinstance(surowe, list):
                raise TypeError
        except (OSError, ValueError, KeyError, TypeError):
            return self._odzyskaj()
        lista: list[dict] = []
        for w in surowe:
            if not isinstance(w, dict):
                continue
            nazwa = oczysc(w.get("nazwa"))[:NAZWA_MAX]
            if nazwa and _id_ok(w.get("id")) and all(x["id"] != w["id"] for x in lista):
                kolor = w.get("kolor")
                wpis = {"id": w["id"], "nazwa": nazwa, "kolor": kolor if kolor in KOLORY else KOLORY[0]}
                if isinstance(w.get("osoba"), str) and w["osoba"]:
                    wpis["osoba"] = w["osoba"]
                lista.append(_prywatna(wpis, w.get("prywatna") is True))
        if all(w["id"] != GLOWNA for w in lista):
            lista.insert(0, {"id": GLOWNA, "nazwa": NAZWA_GLOWNEJ, "kolor": KOLORY[0]})
        return lista

    def _zapisz(self, lista: list[dict]) -> None:
        self.katalog.mkdir(parents=True, exist_ok=True)
        tymczasowy = self._plik.with_name(f"{PLIK}.{os.getpid()}.tmp")
        with os.fdopen(os.open(tymczasowy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump({"wersja": 1, "przegladarki": lista}, f, ensure_ascii=False, indent=1)
        tymczasowy.replace(self._plik)

    @staticmethod
    def _kolor(lista: list[dict]) -> str:
        return min(KOLORY, key=lambda k: sum(w["kolor"] == k for w in lista))

    @staticmethod
    def _nazwa(tekst: object, lista: list[dict], id_: str | None = None) -> str:
        nazwa = oczysc(tekst)
        if not nazwa:
            raise BladPrzegladarki("podaj nazwę przeglądarki, np. nazwę firmy")
        if len(nazwa) > NAZWA_MAX:
            raise BladPrzegladarki(f"nazwa przeglądarki może mieć najwyżej {NAZWA_MAX} znaków")
        for w in lista:
            if w["id"] != id_ and w["nazwa"].lower() == nazwa.lower():
                raise BladPrzegladarki(f"przeglądarka „{w['nazwa']}” już jest; użyj jej albo podaj inną nazwę")
        return nazwa

    @staticmethod
    def _sprawdz_kolor(kolor: str) -> str:
        if kolor not in KOLORY:
            raise BladPrzegladarki(f"nie ma koloru „{oczysc(kolor)}”; są: {', '.join(KOLORY)}")
        return kolor

    def znajdz(self, id_: str) -> dict:
        """Wpis o tym id. Nieznane albo usunięte: błąd z listą dostępnych, nigdy zamiana na inną przeglądarkę."""
        lista = self.lista()
        for w in lista:
            if w["id"] == id_:
                return w
        raise brak(lista)

    def profil(self, id_: str) -> Path:
        return katalog_profilu(self.katalog, self.znajdz(id_)["id"])

    def osobna(self, osoba: str, nazwa: str) -> dict:
        """Przeglądarka tylko tej osoby z zespołu, z jej logowaniami. Powstaje przy pierwszej potrzebie."""
        lista = self.lista()
        if w := next((w for w in lista if w.get("osoba") == osoba), None):
            return w
        if sum("osoba" in w for w in lista) >= NAJWIECEJ_OSOB:
            raise BladPrzegladarki(f"osobnych przeglądarek osób z zespołu jest już {NAJWIECEJ_OSOB}; usuń nieużywaną")
        zajete = {w["nazwa"].lower() for w in lista}
        nazwa = oczysc(nazwa)[: NAZWA_MAX - 4].strip() or "Osoba z zespołu"
        wolna = next(
            n for i in range(1, len(lista) + 2) if (n := nazwa if i == 1 else f"{nazwa} {i}").lower() not in zajete
        )
        wpis = {"id": secrets.token_hex(16), "nazwa": wolna, "kolor": self._kolor(lista), "osoba": osoba}
        self._zapisz([*lista, wpis])
        return wpis

    def dodaj(self, nazwa: str, kolor: str | None = None, prywatna: bool = False) -> dict:
        lista = self.lista()
        if sum("osoba" not in w for w in lista) >= NAJWIECEJ:
            raise BladPrzegladarki(f"można mieć najwyżej {NAJWIECEJ} przeglądarek; usuń nieużywaną")
        wpis = {
            "id": secrets.token_hex(16),
            "nazwa": self._nazwa(nazwa, lista),
            "kolor": self._sprawdz_kolor(kolor) if kolor else self._kolor(lista),
        }
        self._zapisz([*lista, _prywatna(wpis, prywatna)])
        return wpis

    def zmien(self, id_: str, nazwa: str | None = None, kolor: str | None = None, prywatna: bool | None = None) -> dict:
        """Nowa nazwa, kolor albo to, kto z niej korzysta. Logowania zostają, bo profil zależy tylko od id."""
        lista = self.lista()
        wpis = next((w for w in lista if w["id"] == id_), None)
        if wpis is None:
            raise brak(lista)
        if nazwa is not None:
            wpis["nazwa"] = self._nazwa(nazwa, lista, id_)
        if kolor is not None:
            wpis["kolor"] = self._sprawdz_kolor(kolor)
        if prywatna is not None:
            _prywatna(wpis, prywatna)
        self._zapisz(lista)
        return wpis

    def usun(self, id_: str) -> None:
        """Zdejmuje przeglądarkę z listy i kasuje jej profil (jej okno musi być już zamknięte)."""
        profil = self.profil(id_)
        if id_ == GLOWNA:
            raise BladPrzegladarki("pierwszej przeglądarki nie da się usunąć; można zmienić jej nazwę")
        self._zapisz([w for w in self.lista() if w["id"] != id_])
        try:
            _skasuj(profil)
        except OSError as e:
            raise BladPrzegladarki(
                f"przeglądarka zniknęła z listy, ale jej danych nie udało się skasować ({profil.name}): zamknij jej okno "
                "i skasuj ten folder w danych Kamila"
            ) from e

    def wyczysc(self) -> None:
        """„Usuń moje dane”: profile wszystkich przeglądarek i sama lista (okna muszą być już zamknięte)."""
        for p in profile_na_dysku(self.katalog):
            _skasuj(p)
        self._plik.unlink(missing_ok=True)
