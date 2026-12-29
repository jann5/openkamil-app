"""Wyłączenie aplikacji bez odłączania: logowanie i klucz zostają, a Kamil przestaje z niej korzystać.

Wyłączyć można od razu, bo nic nie ginie i da się to odwrócić. Włączyć: przełącznikiem w oknie albo tutaj, przez zwykłą
zgodę, bo oddaje to Kamilowi dostęp, który człowiek mu zabrał. Narzędzia wyłączonej aplikacji zostają w katalogu z
powodem (`wlaczona` jest ich `wlaczone`, a zdanie stoi w czego_brakuje.BRAKI pod nazwą tego modułu)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from openkamil.aplikacje import rdzen
from openkamil.jezyk_okna import dwa
from openkamil.szkice import Podglad
from openkamil.wiedza.mcp import BladWiedzy

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca


JAK_WLACZYC = "Włączy ją aplikacja_wlacz albo człowiek w Ustawienia › Aplikacje i poczta."


def wlaczona(id_: str) -> Callable[[], bool]:
    """Warunek `wlaczone` narzędzi tej aplikacji, sprawdzany za każdym razem od nowa."""

    def jest() -> bool:
        r = rdzen.rekord(id_)
        return r is None or not r.get("wylaczona")

    return jest


def zamiast_prosby(p: Praca, usluga: str) -> str:
    """Prośba o podłączenie aplikacji, która jest tylko wyłączona: nie trzeba się logować drugi raz. Pusto: podłączać."""
    from openkamil.aplikacje import narzedzia_aplikacji as na
    from openkamil.polaczenia import APLIKACJA

    r = rdzen.rekord(usluga.removeprefix(APLIKACJA)) if usluga.startswith(APLIKACJA) else None
    if r is None or not r.get("wylaczona") or not rdzen.polaczona(r) or not na.wlasciciel(r, p):
        return ""
    return (
        f"{r.get('nazwa')} jest podłączona, tylko człowiek ją wyłączył. Nie proś o podłączenie: wywołaj aplikacja_wlacz "
        f"z aplikacja={r['id']}, a człowiek zatwierdzi to jednym kliknięciem."
    )


def _swoja(p: Praca, a: dict) -> dict:
    from openkamil.aplikacje import narzedzia_aplikacji as na

    r = na._znajdz(a["aplikacja"], p)
    if not na.wlasciciel(r, p):
        raise BladWiedzy(f"{r.get('nazwa')} włącza i wyłącza tylko osoba, która ją podłączyła. Poproś ją o to.")
    return r


def _wylacza(a: dict) -> bool:
    return a.get("wlacz") is False


def _podglad(p: Praca, a: dict) -> Podglad:
    r = _swoja(p, a)
    nazwa = r.get("nazwa")
    if not rdzen.polaczona(r):
        raise BladWiedzy(
            f"{nazwa} nie jest teraz połączona, więc samo włączenie nic nie da. Wywołaj popros_o_mozliwosc z "
            f"usluga={r['id']}: człowiek zaloguje się jednym przyciskiem."
        )
    if not r.get("wylaczona"):
        raise BladWiedzy(f"{nazwa} jest już włączona. Jej narzędzia znajdziesz w narzedzia_szukaj.")
    a["_id"] = r["id"]
    return Podglad(
        dwa("Włączyć {}?", nazwa),
        dwa("Kamil znowu będzie korzystać z {}. Każda zmiana w niej dalej czeka na Twoją zgodę.", nazwa),
    )


def _wykonaj(p: Praca, a: dict) -> str:
    if _wylacza(a):
        r = _swoja(p, a)
        if r.get("wylaczona"):
            return f"{r.get('nazwa')} była już wyłączona."
        rdzen.ustaw(r["id"], wlaczona=False)
        return (
            f"Wyłączyłem {r.get('nazwa')}. Logowanie zostało, więc włączysz ją jednym zdaniem albo przełącznikiem w "
            "Ustawienia › Aplikacje i poczta."
        )
    if not (id_ := a.get("_id")):
        raise BladWiedzy("Potrzebna karta zatwierdzenia.")
    w = rdzen.ustaw(id_, wlaczona=True)
    return f"{w['nazwa']} jest znowu włączona. Jej narzędzia znajdziesz w narzedzia_szukaj."


def narzedzia() -> list[Narzedzie]:
    from openkamil.aplikacje import narzedzia_aplikacji as na
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "aplikacja_wlacz",
            "Wyłącz podłączoną aplikację na jakiś czas albo włącz ją z powrotem. Wyłączona zostaje zalogowana, tylko Ty z "
            "niej nie korzystasz: tak zrób, gdy człowiek mówi „nie używaj na razie…”. Gdy chce zabrać dostęp na dobre, "
            "użyj aplikacja_odlacz.",
            {
                "aplikacja": na.APLIKACJA,
                "wlacz": ("boolean", True, "false: wyłącz (od razu, bez pytania); true: włącz z powrotem (po zgodzie)"),
            },
            _wykonaj,
            w_katalogu=True,
            powtarzalne=True,
            podglad=_podglad,
            bez_karty=_wylacza,
            dla=na._ma_swoje,
        )
    ]
