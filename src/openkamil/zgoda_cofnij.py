"""Narzędzie `zgoda_cofnij`: osoba prosi, żeby Kamil znowu pytał, a kod jej słów nie rozpoznał („Frag mich ab jetzt
immer vorher”). Model tylko cofa, nigdy nie daje zgody, a cytat musi być w wiadomości tej osoby."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from openkamil import cofniecie_o_czym as o_czym
from openkamil import nastepny_krok, zgoda_a_czekajace, zgody
from openkamil.jezyk import _jezyk
from openkamil.jezyk_obcy import obcy
from openkamil.jezyk_okna import dwa, po_angielsku, polacz, wersja, z_przekladem
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "zgoda_cofnij"


def nota(slowa: zgody.Slowa) -> str:
    """Dopisek na start: wiadomość jest w języku, którego kod nie zna, a osoba ma co cofnąć."""
    if not (obcy(slowa.tekst) or (_jezyk(slowa.tekst) is None and len(slowa.tekst.split()) > 2)):
        return ""
    aktywne = zgody.lista(slowa.kto)
    if not aktywne and not _zadania(slowa.kto):
        return ""
    if aktywne:
        co = "; ".join(f"nr {z.id}: {z.opis}" for z in aktywne[:10]) + ("; i inne" if len(aktywne) > 10 else "")
    else:
        co = "jej stałe zadania wysyłają wyniki bez pytania"
    return (
        f"\n\n[OpenKamil: tej wiadomości nie umiem sam ocenić, a osoba ma zgody stałe ({co}). Tylko gdy prosi w niej, "
        f"żeby ją od teraz pytać albo cofnąć zgodę, zacznij od {NAZWA}. W każdym innym razie o zgodach nic nie pisz.]"
    )


def nota_tematu(zamiar: zgody.Zamiar | None) -> str:
    """Kod porównuje słowa, więc nie widzi, że „invoices” to zadanie „Faktury”. Model to widzi i ma numery."""
    if zamiar is None or not zamiar.temat:
        return ""
    return f" Jeśli któraś z nich też jest o tym ({', '.join(zamiar.temat)}), cofnij ją: {NAZWA} z jej numerem."


_OGOLNE_W_OPISIE = re.compile(
    r"^(?:pisa|wysyl|wpis|mail|wiadomosc|odbior|takze|innych|rozmow|zadani|stale|slack|publik|robi)"
)


def po_odpowiedzi(p: Praca | None, odpowiedz: str) -> str:
    """Lista cofniętych zgód, gdy było ich kilka, a odpowiedź którąś przemilczała: człowiek ma wiedzieć o każdej."""
    if p is None or p.pomocnik or len(cofniete := list(dict.fromkeys(p.cofniete_zgody))) < 2:
        return ""
    if all(_wspomniana(opis, odpowiedz) for opis in cofniete):
        return ""
    wiersze = [polacz("\n• ", z_przekladem(x, po_angielsku(x, podpis=True))) for x in cofniete]
    return str(wersja(polacz(dwa("Cofnięte zgody, od teraz o to pytam:"), *wiersze), p.en))


def _wspomniana(opis: str, odpowiedz: str) -> bool:
    nazwa = re.search(r"\(zadanie „(.+)”\)$", opis)
    slowa = [x for x in o_czym.slowa(nazwa[1] if nazwa else opis) if len(x) > 3 and not _OGOLNE_W_OPISIE.match(x)]
    return bool(slowa) and all(o_czym.pasuje((x,), odpowiedz) for x in slowa)


def _zadania(kto: str) -> bool:
    from openkamil import rutyny

    return any(r["aktywna"] for r in rutyny.lista(kto))


def _slowa(tekst: str) -> str:
    # Języki bez odstępów (japoński, chiński) porównujemy tak samo: bez znaków przestankowych.
    return " ".join(re.sub(r"[^\w\s]", " ", str(tekst or "").casefold()).split())


def _cofnij(p: Praca, a: dict[str, Any]) -> str:
    s = zgody.Slowa.z_pracy(p, cale=True)
    if s is None:
        raise BladPamieci("zgodę cofa tylko osoba, która ją dała, w swojej wiadomości albo przyciskiem w aplikacji")
    cytat = _slowa(a["cytat"])
    na_start = p.slowa_na_start or p.slowa
    # Bez dawnych wiadomości z wątku; kliknięta propozycja liczy się tak samo, bo zgodę tylko cofa.
    teraz = (p.slowa[0], *(t for t in p.slowa[1:] if t not in na_start), *nastepny_krok.wybor(p))
    zrodlo = next((t for t in teraz if cytat and cytat in _slowa(t)), None)
    if zrodlo is None:
        raise BladPamieci("cytat: przepisz dosłownie słowa z tej wiadomości, którymi osoba prosi, żeby ją pytać")
    numery = {int(n) for n in a.get("numery") or ()}
    if obce := numery - {z.id for z in zgody.lista(s.kto)}:
        raise BladPamieci(
            f"numery: ta osoba nie ma czynnej zgody nr {', '.join(map(str, sorted(obce)))}. Listę daje zgody_lista"
        )
    zdjete = zgody.cofnij_opisane(zgody.Slowa(s.kto, zrodlo, s.rozmowa), numery)
    cofniete = [z.opis for z in zdjete]
    p.cofniete_zgody += cofniete
    if cofniete:
        zostaja = "; ".join(f"nr {z.id}: {z.opis}" for z in zgody.lista(s.kto)[:10])
        return (
            f"Cofnięte: {'; '.join(cofniete)}. Od teraz o to pytasz. Powiedz osobie jednym zdaniem, co cofnięto"
            + (f": wymień wszystkie {len(cofniete)}." if len(cofniete) > 1 else ".")
            + (f" Bez zmian zostaje: {zostaja}." if zostaja else "")
            + zgoda_a_czekajace.nota(p, zgoda_a_czekajace.czekajace(zdjete))
        )
    return (
        "Ta osoba nie miała zgód do cofnięcia. Od teraz także jej stałe zadania pytają przed wysłaniem. Powiedz jej to."
        + zgoda_a_czekajace.nota(p, zgoda_a_czekajace.czekajace_osoby(s.kto))
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Cofnij zgodę stałą, gdy osoba w tej wiadomości prosi, żeby ją znowu pytać, w dowolnym języku. Tylko cofa: "
            "zgody tym nie dasz. Zwykłe „nie wysyłaj tego jeszcze” to nie cofnięcie, wtedy po prostu nie wysyłaj.",
            {
                "cytat": ("string", True, "słowa osoby z tej wiadomości, dosłownie, którymi prosi o pytanie"),
                "numery": (
                    {"type": "array", "items": {"type": "integer"}, "maxItems": 50},
                    False,
                    "numery tych zgód, o których mówi osoba (zgody_lista). Puste tylko wtedy, gdy ma pytać o wszystko: "
                    "cofa każdą jej zgodę",
                ),
            },
            _cofnij,
            dla=lambda p: bool(p.slowa),
            poza_dla="zgodę cofa tylko osoba, która ją dała, w swojej wiadomości",
        )
    ]
