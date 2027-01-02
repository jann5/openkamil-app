"""Narzędzie `zgoda_cofnij`: osoba prosi, żeby Kamil znowu pytał, a kod jej słów nie rozpoznał („Frag mich ab jetzt
immer vorher”). Model tylko cofa, nigdy nie daje zgody, a cytat musi być w wiadomości tej osoby.
Wyjątek: po niejasnej odmowie wracają te zgody, które osoba wskazała w odpowiedzi (`zgoda_przywrocenie`)."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from openkamil import cofniecie_o_czym as o_czym
from openkamil import (
    decyzje_dawne,
    ktora_zgoda,
    nastepny_krok,
    pytania,
    wlasne_slowa,
    zasada_pytania,
    zdjecie_zasady,
    zgoda_a_czekajace,
    zgoda_dopelnienie,
    zgoda_powrot,
    zgoda_przywrocenie,
    zgoda_z_podpowiedzi,
    zgoda_zasieg,
    zgody,
)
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
        co = "; ".join(f"nr {z.id}: {ktora_zgoda.opis(z)}" for z in aktywne[:10]) + (
            "; i inne" if len(aktywne) > 10 else ""
        )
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
    if p is None or p.pomocnik:
        return ""
    if p.przywrocone_zgody:
        wrocily = list(dict.fromkeys(p.przywrocone_zgody))
        t = "" if all(_wspomniana(x, odpowiedz) for x in wrocily) else _lista(dwa("Znowu robię bez pytania:"), wrocily)
        return str(wersja(t, p.en)) if t else ""
    if len(cofniete := list(dict.fromkeys(p.cofniete_zgody))) < 2:
        return ""
    if all(_wspomniana(opis, odpowiedz) for opis in cofniete):
        return _jak_wrocic(p, odpowiedz)
    t = str(wersja(_lista(dwa("Cofnięte zgody, od teraz o to pytam:"), cofniete), p.en))
    return "\n\n".join(x for x in (t, _jak_wrocic(p, odpowiedz)) if x)


def _lista(naglowek: str, opisy: list[str]) -> str:
    return polacz(naglowek, *(polacz("\n• ", z_przekladem(x, po_angielsku(x, podpis=True))) for x in opisy))


def _jak_wrocic(p: Praca, odpowiedz: str) -> str:
    """Jedno zdanie, którym osoba przywróci dokładnie to, co było, chyba że odpowiedź już je podała."""
    if not p.droga_powrotu or re.search(r"przywróć zgody|restore (?:my )?(?:consents|permissions)", odpowiedz, re.I):
        return ""
    return str(wersja(zgoda_powrot.JAK, p.en))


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
    teraz += tuple(calosc for _, calosc in zgoda_z_podpowiedzi.z_dopiskiem(p))
    teraz += tuple(odp for _, odp in pytania.wszystkie_pary(p.zadanie or ""))  # odpowiedź przyciskiem na karcie
    zrodlo = next((t for t in teraz if cytat and cytat in _slowa(t)), None)
    if zrodlo is None:
        raise BladPamieci("cytat: przepisz dosłownie słowa z tej wiadomości, którymi osoba prosi, żeby ją pytać")
    wroca, wroca_zadania = ({int(n) for n in a.get(k) or ()} for k in ("wroca", "wroca_zadania"))
    if wroca or wroca_zadania:
        if a.get("numery") or a.get("zadania") or a.get("wszystkie"):
            raise BladPamieci("wroca: cofnięcie innych zgód zrób osobnym wywołaniem")
        return zgoda_przywrocenie.przywroc(p, s.kto, zrodlo, a["cytat"], wroca, wroca_zadania)
    if a.get("przywroc"):
        return _przywroc(p, s.kto, zrodlo, a)
    with zgoda_powrot.zapamietaj(p, s.kto, zrodlo):
        t = _cofnij_teraz(p, a, s, zrodlo)
    return t + zgoda_powrot.dopisek(p, bool(a.get("wszystkie")))


def _przywroc(p: Praca, kto: str, zrodlo: str, a: dict[str, Any]) -> str:
    """Powrót na prośbę osoby. Nie daje nowej zgody: oddaje tylko to, co zabrało ostatnie cofnięcie."""
    if not zgoda_powrot.sprawdz_prosbe(p, a["cytat"]):
        raise BladPamieci("cytat: w tych słowach osoba nie prosi o powrót do poprzednich zgód")
    numery, zadania = ({int(n) for n in a.get(k) or ()} for k in ("numery", "zadania"))
    t = zgoda_powrot.z_narzedzia(p, kto, zrodlo, numery, zadania)
    return t[:1].upper() + t[1:]


def _zasada(a: dict[str, Any], zrodlo: str) -> zasada_pytania.Zasada | None:
    """Prośba z opisu modelu, zawężona do miejsc, które osoba nazwała w tych słowach („#social”)."""
    cytat = str(a.get("cytat") or "")
    x, wszystkie = _z_opisu(a, zrodlo), zgoda_zasieg.miejsca(cytat)
    if x is None or not wszystkie:
        return x
    gdzie = zgoda_dopelnienie.miejsca_wprost(cytat)  # „szczególnie na #social” prośby nie zawęża
    nazwy = {w for g in wszystkie for w in o_czym.slowa(g)}

    def bez_nazw(slowa: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(t for t in slowa if not set(o_czym.slowa(t)) <= nazwy and not zgoda_dopelnienie.o_zakresie(t))

    if not gdzie:
        return replace(x, temat=bez_nazw(x.temat), rzecz=bez_nazw(x.rzecz))
    return replace(x, gdzie=gdzie, temat=bez_nazw((*x.temat, *x.rzecz)), rzecz=())


def _z_opisu(a: dict[str, Any], zrodlo: str) -> zasada_pytania.Zasada | None:
    """O co pytać, gdy osoba powiedziała to w języku, którego kod nie rozumie. Może tylko dołożyć kartę."""
    skutki = {
        zasada_pytania.SKUTKI_PYTANIA[x] for x in a.get("pytaj_przed") or () if x in zasada_pytania.SKUTKI_PYTANIA
    }
    slowa = _slowa(zrodlo)
    temat = tuple(dict.fromkeys(t for x in a.get("temat") or () if (t := _slowa(x)) and t in slowa))
    if not skutki and not temat:
        return None
    na_stale = not a.get("tylko_to_zadanie")
    cytat = " ".join(zrodlo.split())[:300]
    if skutki:
        return zasada_pytania.Zasada(na_stale, frozenset(skutki), temat=temat, cytat=cytat)
    return zasada_pytania.Zasada(na_stale, rzecz=temat, cytat=cytat)


def _cofnij_teraz(p: Praca, a: dict[str, Any], s: zgody.Slowa, zrodlo: str) -> str:
    from openkamil import rutyny

    numery = {int(n) for n in a.get("numery") or ()}
    prosby = numery & {z.id for z in zasada_pytania.jej(s.kto)}
    numery -= prosby
    if obce := numery - {z.id for z in zgody.lista(s.kto)}:
        raise BladPamieci(
            f"numery: ta osoba nie ma czynnej zgody nr {', '.join(map(str, sorted(obce)))}. Listę daje zgody_lista"
        )
    zadania = {int(n) for n in a.get("zadania") or ()}
    if obce := zadania - {r["id"] for r in rutyny.lista(s.kto)}:
        raise BladPamieci(f"zadania: ta osoba nie ma stałego zadania nr {', '.join(map(str, sorted(obce)))}")
    slowa = zgody.Slowa(s.kto, zrodlo, s.rozmowa)
    cytat = str(a.get("cytat") or "")
    te = [w for w in decyzje_dawne.widoki(zasada_pytania.klucze(s.kto)) if w.zgoda in prosby] if prosby else []
    if prosby and zgoda_z_podpowiedzi.zdjecie_na_karte(p, zrodlo, cytat, te):
        karta = zgoda_z_podpowiedzi.na_karte(p, "prosby", numery=sorted(prosby))
        if not numery and not zadania:
            return karta
    elif prosby:
        zdjete = zasada_pytania.cofnij(s.kto, prosby)
        juz_nie = "O to już zawsze nie pytasz: " + "; ".join(f"„{z.cytat}” ({z.opis})" for z in zdjete) + "."
        juz_nie += " Zgody ani inne prośby się nie zmieniły. Powiedz jej to jednym zdaniem."
        if not numery and not zadania:
            return juz_nie
    if not numery and not zadania and zdjecie_zasady.sam_opis(zrodlo, cytat):
        if not zdjecie_zasady.zgody(wlasne_slowa.wlasne(zrodlo)):
            raise BladPamieci(
                "cytat: w tych słowach osoba tylko zdejmuje zasadę, więc żadnej zgody nie cofaj i nowej prośby nie "
                "zapisuj. Podaj numer tej zasady z zgody_lista, a wpis w pamięci usuń pamiec_zmien z pustą treścią"
            )
    if (x := _zasada(a, zrodlo)) is not None and not numery and not zadania and not a.get("wszystkie"):
        z = zasada_pytania.zapisz_dla(p, s.kto, zrodlo, [x])
        return zasada_pytania.nota(*z).strip() if z else "Ta prośba jest już zapisana i działa. Powiedz jej to."
    if (numery or zadania) and any(x.gdzie for x in zasada_pytania.zasady(zrodlo)):
        numery, zostaja = zgody.tylko_w_miejscu(numery, zrodlo)
        if not numery and not zadania:
            return (
                "Nic nie cofnięto: osoba mówi tylko o jednym miejscu, a te zgody obejmują więcej "
                f"({'; '.join(ktora_zgoda.opis(z) for z in zostaja)}). Prośba o pytanie w tym jednym miejscu jest już "
                "zapisana i działa. Powiedz jej to jednym zdaniem."
            )
    if numery or zadania:
        zdjete = zgody.cofnij_opisane(slowa, numery, zadania)
    elif a.get("wszystkie") or (w := ktora_zgoda.z_rozmowy(p, zrodlo)) is None:
        zdjete = zgody.cofnij_opisane(slowa)
    elif w.sprawa is not None:
        zdjete = ktora_zgoda.cofnij(slowa, w)
        zadania = {w.sprawa.zadanie} - {None}
    elif w.nowe:
        return ktora_zgoda.wykonaj(p, slowa, w).strip()
    else:
        return f"Cofnięte: {zgoda_przywrocenie.powiedz(p, slowa, w.wszystkie)}"
    p.pytaj_teraz = False  # już wiadomo, o którą zgodę chodziło
    cofniete = [ktora_zgoda.opis(z) for z in zdjete]
    p.cofniete_zgody += cofniete
    if cofniete:
        zostaja = "; ".join(f"nr {z.id}: {ktora_zgoda.opis(z)}" for z in zgody.lista(s.kto)[:10])
        return (
            f"Cofnięte: {'; '.join(cofniete)}. Od teraz o to pytasz. Powiedz osobie jednym zdaniem, co cofnięto"
            + (f": wymień wszystkie {len(cofniete)}." if len(cofniete) > 1 else ".")
            + (f" Bez zmian zostaje: {zostaja}." if zostaja else "")
            + zgoda_a_czekajace.nota(p, zgoda_a_czekajace.czekajace(zdjete))
        )
    if zadania:
        nazwy = ", ".join(f"nr {n} „{(rutyny.jedna(n) or {}).get('nazwa', '')}”" for n in sorted(zadania))
        return f"Od teraz stałe zadanie {nazwy} pokazuje kartę przed wysyłką. Inne bez zmian. Powiedz to osobie."
    return (
        "Ta osoba nie miała zgód do cofnięcia. Od teraz także jej stałe zadania pytają przed wysłaniem. Powiedz jej to."
        + zgoda_a_czekajace.nota(p, zgoda_a_czekajace.czekajace_osoby(s.kto))
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Cofnij zgodę stałą, gdy osoba w tej wiadomości prosi, żeby ją znowu pytać, w dowolnym języku. Gdy zaraz "
            "potem chce powrotu do tego, co było, podaj przywroc=true: wróci dokładnie stan sprzed cofnięcia. Nowej "
            "zgody tym nie dasz. Zwykłe „nie wysyłaj tego jeszcze” to nie cofnięcie, wtedy po prostu nie wysyłaj.",
            {
                "cytat": (
                    "string",
                    True,
                    "słowa osoby z tej wiadomości, dosłownie, którymi prosi o pytanie, o powrót albo mówi, co przywrócić",
                ),
                "numery": (
                    {"type": "array", "items": {"type": "integer"}, "maxItems": 50},
                    False,
                    "numery zgód, o których mówi osoba, albo próśb „zawsze pytaj”, których już nie chce (zgody_lista). "
                    "Odmowa przy jednej rzeczy dotyczy tylko jej zgody. Gdy nie wiesz której, zostaw puste: staną "
                    "wszystkie, a Ty zapytasz, co przywrócić",
                ),
                "zadania": (
                    {"type": "array", "items": {"type": "integer"}, "maxItems": 50},
                    False,
                    "numery stałych zadań, które mają od teraz pytać przed wysyłką (rutyny_lista), a przy przywroc=true: "
                    "tych, którym osoba oddaje zgodę",
                ),
                "pytaj_przed": (
                    {"type": "array", "items": {"enum": list(zasada_pytania.SKUTKI_PYTANIA)}},
                    False,
                    "osoba chce, żeby zawsze pytać ją przed takimi rzeczami: zapisze się na stałe, a zgody na inne "
                    "rzeczy zostaną",
                ),
                "temat": (
                    {"type": "array", "items": {"type": "string"}, "maxItems": 10},
                    False,
                    "o czym ma to być, słowami z jej wiadomości („umowy”, „Rechnungen”); puste, gdy o wszystkim",
                ),
                "tylko_to_zadanie": ("boolean", False, "true, gdy prosi o to tylko w tym zadaniu"),
                "przywroc": (
                    "boolean",
                    False,
                    "true: osoba chce odwrócić ostatnie cofnięcie; numery i zadania tylko wtedy, gdy mówi o części zgód",
                ),
                "wszystkie": (
                    "boolean",
                    False,
                    "true tylko wtedy, gdy osoba wprost chce, żeby pytać ją o wszystko: cofa każdą jej zgodę",
                ),
                "wroca": (
                    {"type": "array", "items": {"type": "integer"}, "maxItems": 50},
                    False,
                    "po niejasnej odmowie, gdy osoba odpowiedziała, co ma znowu działać: numery tych zgód; cytat to jej odpowiedź",
                ),
                "wroca_zadania": (
                    {"type": "array", "items": {"type": "integer"}, "maxItems": 50},
                    False,
                    "tak samo numery stałych zadań, które mają znowu wysyłać same",
                ),
            },
            _cofnij,
            dla=lambda p: bool(p.slowa),
            poza_dla="zgodę cofa tylko osoba, która ją dała, w swojej wiadomości",
        )
    ]
