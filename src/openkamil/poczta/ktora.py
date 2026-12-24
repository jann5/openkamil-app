"""Z której skrzynki, gdy podłączonych jest kilka: ta sama nazwa firmy co przy przeglądarce i żadnego wyboru po cichu.

Jedna skrzynka: nic do wybierania i nic nowego nie widać. Przy kilku skrzynka nosi nazwę przeglądarki, w której ta
osoba ma to samo konto albo konto w tej samej domenie („Firma A”); nazwa jest liczona, nigdzie jej nie zapisujemy.
Bez wskazania bierzemy skrzynkę, którą podaje zgoda na całe zadanie albo przeglądarka tej rozmowy. Gdy i tego nie ma,
narzędzie niczego nie czyta ani nie wysyła, tylko pokazuje listę: mail od złej firmy jest gorszy niż jedno pytanie.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from openkamil.pamiec import BladPamieci
from openkamil.poczta import konta, odkryj

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

# Domeny, w których adres może mieć każdy: sama domena nie mówi, czyja to firma.
WSPOLNE = frozenset(odkryj.ZNANE) | {
    *("outlook.com", "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com", "mac.com", "yahoo.com"),
    *("proton.me", "protonmail.com", "gmx.com", "gmx.net", "gmx.de", "web.de", "aol.com", "zoho.com", "gazeta.pl"),
}
OPIS_POLA = (
    "adres skrzynki albo nazwa firmy z poczta_skrzynki; potrzebne, gdy podłączonych jest kilka i z rozmowy nie wynika, "
    "o którą chodzi"
)


def _domena(adres: str) -> str:
    d = adres.rpartition("@")[2].casefold()
    return "" if d in WSPOLNE else d


def _przegladarki() -> list[dict]:
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    try:
        # Osobna przeglądarka osoby z zespołu to jej konta: na karcie przy firmowej skrzynce nie ma jej co pokazywać.
        return [w for w in npz.przegladarki() if not w.get("osoba")]
    except Exception:  # noqa: BLE001 - bez listy przeglądarek skrzynka pokazuje sam adres
        log.debug("lista przeglądarek niedostępna", exc_info=True)
        return []


def przegladarka(adres: str) -> dict | None:
    """Przeglądarka tej samej firmy: z tym samym kontem, a gdy takiej nie ma, z kontem w tej domenie. Gdy pasuje kilka
    albo przeglądarka jest tylko jedna: None."""
    from openkamil.przegladarka import wybor

    lista = _przegladarki()
    if len(lista) < 2:
        return None
    loginy = {w["id"]: {str(k.get("login") or "").casefold() for k in wybor.konta(w["id"])} for w in lista}
    pasuja = [w for w in lista if adres.casefold() in loginy[w["id"]]]
    if not pasuja and (d := _domena(adres)):
        pasuja = [w for w in lista if any(x.endswith(f"@{d}") for x in loginy[w["id"]])]
    return pasuja[0] if len(pasuja) == 1 else None


def firma(adres: str) -> str:
    """Nazwa firmy przy skrzynce, np. „Firma A”. Pusto: nieznana, domyślna „Główna” albo prywatna (karta z tą nazwą
    bywa w kanale)."""
    from openkamil.przegladarka.przegladarki import NAZWA_GLOWNEJ

    if len(konta.lista()) < 2:
        return ""
    w = przegladarka(adres)
    return "" if w is None or w.get("prywatna") or w["nazwa"] == NAZWA_GLOWNEJ else w["nazwa"]


def podpis(adres: str) -> str:
    """„jan@firma-a.pl (Firma A)” na kartę i do wyniku; bez znanej firmy sam adres."""
    return f"{adres} ({f})" if (f := firma(adres)) else adres


def _lista(wsrod: list[konta.Konto]) -> str:
    return ", ".join(podpis(k.adres) for k in wsrod)


def po_nazwie(wsrod: list[konta.Konto], nazwa: str) -> konta.Konto | None:
    """Skrzynka po nazwie firmy albo samej domenie. Kilka pasujących: błąd z ich adresami."""
    szukana = " ".join(nazwa.split()).strip("„”\"'").casefold().removeprefix("@")
    pasuja = [k for k in wsrod if szukana == k.adres.rpartition("@")[2].casefold()]
    if not pasuja and len(wsrod) > 1:
        pasuja = [k for k in wsrod if (w := przegladarka(k.adres)) and w["nazwa"].casefold() == szukana]
    if len(pasuja) > 1:
        raise BladPamieci(f"„{nazwa}” to kilka skrzynek: {_lista(pasuja)}. Podaj adres jednej z nich")
    return pasuja[0] if pasuja else None


def _z_rozmowy(p: Praca, narzedzie: str, wsrod: list[konta.Konto]) -> konta.Konto | None:
    from openkamil import zakres
    from openkamil.przegladarka import wybor

    if narzedzie:
        ze_zgody = {z.konto.casefold() for z in zakres.zakresy(p) if z.konto and narzedzie in z.narzedzia}
        if len(ze_zgody) == 1 and (k := next((k for k in wsrod if k.adres.casefold() in ze_zgody), None)):
            return k
    if id_ := (p.przegladarka or {}).get("id") or wybor.zapamietany(p):
        pasuja = [k for k in wsrod if (w := przegladarka(k.adres)) and w["id"] == id_]
        if len(pasuja) == 1:
            return pasuja[0]
    return None


def dla(p: Praca, a: dict, narzedzie: str = "") -> konta.Konto:
    """Skrzynka dla tego działania. Wybraną wpisuje do argumentów, żeby po kliknięciu karty poszło z tej samej."""
    wsrod = konta.lista()
    if a.get("skrzynka") or len(wsrod) < 2:
        k = konta.konto(a.get("skrzynka"))
    elif (k := _z_rozmowy(p, narzedzie, wsrod)) is None:
        raise BladPamieci(_jak_wybrac(p, wsrod))
    if a.get("skrzynka") or len(wsrod) > 1:
        a["skrzynka"] = k.adres
    return k


def dla_wyniku(adresy: list[str]) -> konta.Konto:
    """Skrzynka, z której wychodzi wynik stałego zadania. Wysyła go program, więc nie ma kogo zapytać: do siebie idzie
    z tej samej skrzynki, na którą ma dojść, a do innych z pierwszej, jak do tej pory. Na karcie widać z której."""
    do = {a.casefold() for a in adresy}
    swoje = [k for k in konta.lista() if k.adres.casefold() in do]
    return swoje[0] if len(swoje) == 1 else konta.konto(None)


def _jak_wybrac(p: Praca, wsrod: list[konta.Konto]) -> str:
    tekst = (
        f"podłączonych skrzynek jest kilka, a nie wiadomo, o którą chodzi; niczego nie zrobiono. Są: {_lista(wsrod)}. "
        "Numer maila (uid) jest z tej skrzynki, przy której stał w wyniku. Gdy z tego, co napisał człowiek, z wątku maila "
        "albo z ustaleń w rozmowie wynika, o którą chodzi, powtórz z polem skrzynka. "
    )
    if p.rutyna is not None:
        return tekst + (
            f"To stałe zadanie, nikt teraz nie odpowie: gdy jego treść nie wskazuje innej, weź {wsrod[0].adres} (z niej "
            "szło do tej pory) i napisz w wyniku jednym zdaniem, z której to poszło."
        )
    return tekst + "Inaczej zapytaj człowieka raz, z której to zrobić."
