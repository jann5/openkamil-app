"""„Pytaj mnie przed każdym poleceniem”: jedna karta na jedno polecenie, aż osoba tę prośbę cofnie.

Zwykle Kamil o polecenia nie pyta wcale. Gdy osoba sama o to poprosi, odpowiedź musi dać człowiek: pytanie zadane w
rozmowie model mógłby uznać za załatwione. Polecenie na Macu ma własną kartę (`narzedzia._wykonaj`). Praca w piaskownicy
nie ma karty z opisem dla człowieka, więc Kamil stawia ją narzędziem `polecenie_zgoda` i po kliknięciu powtarza polecenie.
Jedno kliknięcie przepuszcza jedno polecenie z tego samego zlecenia.
"""

from __future__ import annotations

from datetime import UTC
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import IntegrityError

from openkamil import decyzje, karta_prosby, powtorki, szkice, zasada_pytania, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.jezyk_okna import dwa

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.szkice import Podglad
    from openkamil.zgody import Zgoda

NAZWA = "polecenie_zgoda"
W_PIASKOWNICY = decyzje.NARZEDZIA_POLECEN - {"mac_polecenie", "windows_polecenie"}
ZUZYTA = "polecenie_zgoda:{}"  # Meta: to kliknięcie przepuściło już swoje polecenie


def przed(p: Praca, n: Narzedzie, a: Any) -> bool:
    """Czy to polecenie ma dostać własną kartę, choć zwykle by jej nie miało."""
    return n.nazwa in decyzje.NARZEDZIA_POLECEN and not p.przeglad and zasada_pytania.prosba_o(p, n, a) is not None


def wlaczone(p: Praca) -> bool:
    """Czy osoba prosi, żeby pytać ją przed poleceniami."""
    return not p.przeglad and _prosba(p) is not None


def stoj(p: Praca, n: Narzedzie, prosba: Zgoda | Any) -> str | None:
    """None: człowiek kliknął zgodę na to jedno polecenie."""
    if n.nazwa in W_PIASKOWNICY and _zuzyj(p, prosba):
        return None
    return (
        f"Nic nie uruchomiono. Ta osoba prosiła, żeby najpierw ją o to pytać: „{prosba.cytat}” (prośba nr {prosba.id}). "
        f"Wywołaj narzedzia_wywolaj z nazwa={NAZWA} i argumenty={{co: …}}: dostanie kartę. Po „Zatwierdź” wrócisz do zadania i uruchomisz to polecenie. Jedna "
        "karta to jedno polecenie, więc zrób w nim od razu wszystko, co się da."
    )


def _zuzyj(p: Praca, prosba: Zgoda | Any) -> bool:
    od = _utc(getattr(prosba, "utworzono", None))
    for sz in reversed(powtorki.z_tego_zlecenia(p.zlecajacy, p.zlecenie, NAZWA)):
        if sz.stan != szkice.WYKONANY or (od is not None and _utc(sz.utworzono) < od):
            continue
        try:
            with sesja() as s:
                s.add(Meta(klucz=ZUZYTA.format(sz.id), wartosc="1"))
        except IntegrityError:
            continue
        return True
    return False


def _utc(kiedy):  # noqa: ANN001, ANN202
    return kiedy.replace(tzinfo=UTC) if kiedy is not None and kiedy.tzinfo is None else kiedy


def podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.ekran import karta_polecenia
    from openkamil.pamiec import BladPamieci

    co = " ".join(str(a.get("co") or "").split())
    if len(co) < 5 or karta_polecenia.zargon(co):
        raise BladPamieci(
            "co: napisz zwykłym zdaniem, co z tego będzie miała osoba, bez nazw poleceń, plików programu i ścieżek, np. "
            "„policzę sumy z faktur za marzec i zapiszę je w arkuszu”"
        )
    wynik = szkice.Podglad(dwa("Czy mogę to zrobić?"), f"{co[:1].upper()}{co[1:400]}")
    if (prosba := _prosba(p)) is None:
        raise BladPamieci("Ta osoba nie prosi już, żeby ją pytać przed poleceniami. Uruchom je od razu, bez karty.")
    return karta_prosby.oznacz(a, wynik, karta_prosby.znacznik(p.zlecajacy, prosba, _decyzja(p)))


def _narzedzie(p: Praca) -> Narzedzie:
    from openkamil import narzedzia

    return next(x for x in narzedzia.NARZEDZIA if x.nazwa == "kod_uruchom")


def _prosba(p: Praca) -> Zgoda | None:
    return zasada_pytania.prosba_o(p, _narzedzie(p), {})


def _decyzja(p: Praca):  # noqa: ANN202
    from openkamil import decyzje_bramka

    n = _narzedzie(p)
    return decyzje_bramka.z_pracy(p, n, {}, zasada_pytania._dzialanie(p, n, {}, None)).postanowione or None


def wykonaj(p: Praca, a: dict) -> str:  # noqa: ARG001
    return "Zgoda na jedno polecenie. Uruchom je teraz i dokończ zadanie."


def narzedzie() -> Narzedzie:
    from openkamil.narzedzia import Narzedzie

    return Narzedzie(
        NAZWA,
        "Karta z pytaniem o jedno polecenie w piaskownicy (kod_uruchom, powloka_uruchom). Tylko gdy osoba prosiła, żeby "
        "pytać ją przed poleceniami, i wynik polecenia o tę kartę prosi. W każdym innym zadaniu uruchamiaj od razu.",
        {
            "co": (
                "string",
                True,
                "co z tego będzie miała osoba, zwykłym zdaniem, bez nazw poleceń, ścieżek i słów skrypt czy terminal, np. "
                "„policzę sumy z faktur za marzec”",
            )
        },
        wykonaj,
        w_katalogu=True,
        podglad=podglad,
        skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
        tylko_karta=True,
        powtarzalne=True,
    )


__all__ = ["NAZWA", "W_PIASKOWNICY", "narzedzie", "podglad", "przed", "stoj", "wlaczone"]
