"""Trwały plan długiego zadania: cel, kroki i ustalenia, które przeżywają przerwy.

Długą pracę przerywa wiele rzeczy: skrócenie rozmowy przez program AI, limit konta, limit czasu przebiegu, restart
aplikacji. Kamil sam ocenia, że zadanie jest długie albo że osoba połączyła rzeczy w łańcuch („gdy skończysz X, zrób Y i
Z”), i zapisuje plan narzędziem `plan_zadania`. Każdy krok ma stan i wynik; nieudany nie gubi reszty i można od niego
ruszyć jeszcze raz, także następną wiadomością w tej rozmowie. Plan leży w śladzie
pracy (slad_pracy.py), więc następny przebieg i następna próba ruszają od miejsca przerwania. Człowiek widzi w jednej
wiadomości o postępie, ile zrobione, a sprawdzenie końca porównuje wynik z celem.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from openkamil import slad_pracy
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.postep import KROK_TERAZ, PLAN

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "plan_zadania"
MAX_CEL = 2000
MAX_KROKOW = 60
MAX_KROK = 300
MAX_USTALEN = 40
MAX_USTALENIE = 500
MAX_WYNIK = 300
NIEDOKONCZONY_WAZNY_S = 7 * 24 * 3600.0
# Po tylu narzędziach albo sekundach bez zapisu planu przypominamy o nim: człowiek widzi z niego, ile zrobione.
PRZYPOMNIJ_PO = 8
PRZYPOMNIJ_PO_S = 300.0


def _tekst(x: object, ile: int) -> str:
    return " ".join(str(x or "").split())[:ile]


def polacz(stary: dict, a: dict) -> dict:
    """Nowy stan planu. Pole, którego nie ma w `a`, zostaje, jak było."""
    plan = {"cel": stary.get("cel", ""), "kroki": stary.get("kroki", []), "ustalenia": stary.get("ustalenia", [])}
    if cel := _tekst(a.get("cel"), MAX_CEL):
        plan["cel"] = cel
    if isinstance(kroki := a.get("kroki"), list):
        kroki = [k if isinstance(k, dict) else {"opis": k} for k in kroki]
        dawne = {k["opis"]: k for k in stary.get("kroki", [])}
        plan["kroki"] = [
            _krok(opis, k, dawne.get(opis, {})) for k in kroki[:MAX_KROKOW] if (opis := _tekst(k.get("opis"), MAX_KROK))
        ]
    if isinstance(ustalenia := a.get("ustalenia"), list):
        plan["ustalenia"] = [u for x in ustalenia[-MAX_USTALEN:] if (u := _tekst(x, MAX_USTALENIE))]
    return plan


def _krok(opis: str, k: dict, dawny: dict) -> dict:
    """Wynik i błąd pominięte w zapisie zostają. Krok zrobiony nie ma już błędu."""
    nowy = {"opis": opis, "zrobione": k.get("zrobione") is True}
    for pole in ("wynik", "blad"):
        tekst = _tekst(k[pole], MAX_WYNIK) if pole in k else dawny.get(pole, "")
        if tekst and not (pole == "blad" and nowy["zrobione"]):
            nowy[pole] = tekst
    return nowy


def _linia_kroku(k: dict) -> str:
    if k["zrobione"]:
        return f"[x] {k['opis']}" + (f" → {k['wynik']}" if k.get("wynik") else "")
    if k.get("blad"):
        return f"[!] {k['opis']} (nie udało się: {k['blad']})"
    return f"[ ] {k['opis']}" + (f" → {k['wynik']}" if k.get("wynik") else "")


def tresc(plan: dict) -> str:
    if not plan:
        return ""
    linie = [f"Cel: {plan['cel']}", "Kroki:"]
    linie += map(_linia_kroku, plan["kroki"])
    if plan.get("ustalenia"):
        linie += ["Ustalenia:", *(f"- {u}" for u in plan["ustalenia"])]
    return "\n".join(linie)


def blok(plan: dict) -> str:
    """Dopisek do polecenia po przerwie: od czego ruszyć."""
    if not plan:
        return ""
    return (
        f"\n\n[OpenKamil: Twój zapisany plan tego zadania.\n{tresc(plan)}\nPracuj od pierwszego niezrobionego kroku, "
        "zrobionych nie powtarzaj. Plan aktualizuj przez plan_zadania.]"
    )


def klucz_watku(p: Praca) -> str | None:
    """Gdzie leży niedokończony łańcuch: wątek na kanale, w rozmowie prywatnej i w oknie aplikacji cała rozmowa."""
    if (m := p.miejsce) is not None:
        watek = "" if p.gdzie.prywatna else m.watek
        return f"plan_watku|{p.kto}|{m.kanal}:{m.zespol}:{m.rozmowa}:{watek}"
    return f"plan_watku|app|{p.aplikacja}" if p.aplikacja else None


def z_watku(p: Praca) -> str:
    """Dopisek do nowej prośby: poprzedni łańcuch w tej rozmowie utknął na którymś kroku."""
    plan = slad_pracy.plan_z(klucz_watku(p)) if not p.plan else {}
    if not plan or time.time() - plan.get("od", 0) > NIEDOKONCZONY_WAZNY_S:
        return ""
    return (
        f"\n\n[OpenKamil: w tej rozmowie został plan, w którym coś się nie udało.\n{tresc(plan)}\nGdy osoba chce "
        "spróbować jeszcze raz albo dokończyć, zapisz ten plan przez plan_zadania i zacznij od kroków [!], zrobionych "
        "nie powtarzaj. Przy innej prośbie pomiń go i nie wspominaj o nim.]"
    )


def _zapamietaj_w_watku(p: Praca, plan: dict) -> None:
    if (kl := klucz_watku(p)) is None:
        return
    if any(k.get("blad") for k in plan["kroki"]):
        slad_pracy.zapisz_plan(kl, plan | {"od": time.time()})
    elif all(k["zrobione"] for k in plan["kroki"]) and (stary := slad_pracy.plan_z(kl)):
        opisy = {k["opis"] for k in plan["kroki"]}
        if stary.get("cel") == plan["cel"] or opisy & {k["opis"] for k in stary.get("kroki", [])}:
            slad_pracy.zapisz_plan(kl, {})


def dla_sedziego(plan: dict) -> str:
    return f"\n\n[Plan, który Kamil zapisał do tego zlecenia:\n{tresc(plan)}]" if plan else ""


def linia(plan: dict, en: bool) -> str:
    """Jedna linia postępu; każda następna zastępuje poprzednią (rozmowa/postep.py)."""
    zrobione = sum(k["zrobione"] for k in plan["kroki"])
    bledy = sum(bool(k.get("blad")) for k in plan["kroki"])
    teraz = next((k["opis"] for k in plan["kroki"] if not k["zrobione"] and not k.get("blad")), "")
    if en:
        nieudane = f" Failed: {bledy}." if bledy else ""
        dalej = f"{KROK_TERAZ[1]}{teraz}" if teraz else ""
        return f"{PLAN}{zrobione} of {len(plan['kroki'])} steps done.{nieudane}{dalej}"
    nieudane = f" Nie udało się: {bledy}." if bledy else ""
    dalej = f"{KROK_TERAZ[0]}{teraz}" if teraz else ""
    return f"{PLAN}Zrobione {zrobione} z {len(plan['kroki'])}.{nieudane}{dalej}"


def przypomnienie(p: Praca) -> str:
    """Dopisek pod wynik narzędzia, gdy plan ma niezrobione kroki i od dawna go nikt nie zapisał."""
    if not p.plan or all(k["zrobione"] for k in p.plan["kroki"]):
        return ""
    if len(p.uzyte) - p.plan_od < PRZYPOMNIJ_PO and time.monotonic() - p.plan_czas < PRZYPOMNIJ_PO_S:
        return ""
    p.plan_od, p.plan_czas = len(p.uzyte), time.monotonic()
    zrobione = sum(k["zrobione"] for k in p.plan["kroki"])
    return (
        f"[OpenKamil: plan, z którego człowiek widzi postęp, pokazuje {zrobione} z {len(p.plan['kroki'])}. Jeśli "
        "któryś krok jest już zrobiony, zapisz to teraz przez plan_zadania; jeśli nie, pracuj dalej.]"
    )


def _wykonaj(p: Praca, a: dict) -> str:
    if not any(a.get(x) for x in ("cel", "kroki", "ustalenia")):
        return tresc(p.plan) or "Nie ma jeszcze planu tego zadania."
    plan = polacz(p.plan, a)
    if not plan["cel"] or not plan["kroki"]:
        raise BladPamieci("podaj cel i co najmniej jeden krok")
    if p.plan and sum(k["zrobione"] for k in plan["kroki"]) > sum(k["zrobione"] for k in p.plan["kroki"]):
        p.nowy_etap = not all(k["zrobione"] for k in plan["kroki"])  # po ostatnim kroku idzie już sama odpowiedź
    p.plan = plan
    p.plan_od, p.plan_czas = len(p.uzyte), time.monotonic()
    slad_pracy.zapisz_plan(p.slad, plan)
    slad_pracy.zapisz_plan(slad_pracy.klucz_ciagu(p.kto, p.zlecenie), plan)
    _zapamietaj_w_watku(p, plan)
    if p.postep is not None and (nowa := linia(plan, p.en)) != p.linia_planu:
        p.postep(nowa)
        p.linia_planu = nowa
    zostalo = sum(not k["zrobione"] for k in plan["kroki"])
    bledy = sum(bool(k.get("blad")) for k in plan["kroki"])
    if zostalo and zostalo == bledy:
        return (
            f"Zapisane. Nie udały się kroki: {bledy}, reszta zrobiona. Jeśli to może się jeszcze udać, spróbuj inną "
            "drogą. Jeśli nie, w odpowiedzi powiedz krok po kroku, co wyszło, co się nie udało i dlaczego, i że "
            "wystarczy napisać „spróbuj jeszcze raz”, a ruszysz od nieudanego kroku."
        )
    if bledy:
        return f"Zapisane. Zostało kroków: {zostalo}, w tym nieudanych: {bledy}. Zrób te, które od nich nie zależą."
    if zostalo:
        return f"Zapisane. Zostało kroków: {zostalo}. Pracuj dalej."
    return "Zapisane. Wszystkie kroki odhaczone: porównaj wynik z celem, popraw braki i dopiero wtedy odpowiedz."


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    krok = {
        "type": "object",
        "properties": {
            "opis": {"type": "string"},
            "zrobione": {"type": "boolean"},
            "wynik": {"type": "string", "description": "co wyszło z kroku, jednym zdaniem"},
            "blad": {"type": "string", "description": "dlaczego krok się nie udał (pusty: próbujesz od nowa)"},
        },
        "required": ["opis"],
    }
    return [
        Narzedzie(
            NAZWA,
            "Plan długiego zadania, który przetrwa przerwy: skrócenie rozmowy, limit konta AI, restart aplikacji. Załóż "
            "go sam, gdy zlecenie ma wiele etapów albo pozycji i potrwa dłużej niż kilkanaście minut, albo gdy osoba "
            "łączy rzeczy w łańcuch („gdy skończysz raport, sprawdź zaległości i napisz do Oli”): każde ogniwo to krok "
            "z własnym wynikiem, a nieudany (pole blad) nie przerywa kroków, które od niego nie zależą. Przy zwykłej "
            "krótkiej prośbie nie. Cel zapisz z warunkami, których trzeba dotrzymać, a w ustaleniach liczby, decyzje, nazwy "
            "plików i miejsce, od którego ruszać. Po każdym kroku zapisz nowy stan (bez zmian można pominąć pole). "
            "Człowiek widzi z niego postęp. Bez argumentów: pokaże zapisany plan, gdy nie pamiętasz, co zrobione.",
            {
                "cel": ("string", False, "co ma powstać i pod jakimi warunkami"),
                "kroki": (
                    {"type": "array", "items": krok, "description": "wszystkie kroki po kolei, ze stanem"},
                    False,
                    "wszystkie kroki po kolei, ze stanem",
                ),
                "ustalenia": (
                    {"type": "array", "items": {"type": "string"}},
                    False,
                    "to, czego nie wolno zgubić",
                ),
            },
            _wykonaj,
            powtarzalne=True,
        )
    ]
