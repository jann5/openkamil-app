"""Jedna karta na wiele zmian z jednego zlecenia.

Porządek w folderze, pięć wydarzeń w kalendarzu albo trzy krótkie maile to dla człowieka jedna decyzja. Gdy narzędzie
z polem `razem` zapisuje w tym samym zleceniu kolejny szkic, dołącza on do karty, która już czeka: powstaje nowa karta z
pełną listą, a poprzednia znika. Człowiek klika więc zawsze to, co widzi; karty raz pokazanej nikt nie uzupełnia.

- Pozycje leżą w argumentach szkicu (`_pozycje`): argumenty jednego działania, jego tytuł i podgląd.
- `razem` buduje wspólny podgląd i może usunąć z listy pozycję, którą nowsza zastępuje. `lista` to wersja dla każdego
  narzędzia: pełne podglądy pod sobą, a gdy nie mieszczą się na karcie, zostają osobne karty (nikt nie zgadza się na
  treść, której nie widział).
- Każda pozycja ma stały numer, który Kamil dostaje w wyniku. Poprawiona wersja podaje go w polu `zamiast` i zajmuje
  miejsce starej; bez tego obie zostałyby na karcie i jedno kliknięcie wysłałoby obie.
- Po „Zatwierdź” pozycje idą po kolei. Ta, która się nie uda, nie zatrzymuje reszty i jest nazwana w wyniku.
  Dziennik mówi, które już poszły, więc po awarii w połowie nikt nie zgaduje i nic nie idzie drugi raz.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from openkamil import karta_prosby, po_zgodzie, siec, szkice
from openkamil.jezyk_okna import (
    Dwujezyczny,
    dwa,
    polacz,
    tytul_po_angielsku,
    wersja,
    wynik_po_angielsku,
    z_bledu,
    z_przekladem,
)
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.rutyny import zrodla_wysylki

if TYPE_CHECKING:
    from openkamil.szkice import Podglad, WidokSzkicu

log = logging.getLogger(__name__)

Razem = Callable[[list[dict]], "Podglad | None"]

KLUCZ = "_pozycje"
TYLKO_KARTA = "_tylko_karta"  # znacznik z podglądu: zgoda słowami nie wystarcza; jedna taka pozycja obejmuje całą kartę
ZAMIAST = "zamiast"  # argument każdego narzędzia, które bywa na karcie (także karty z wcześniejszej wiadomości)
OPIS_ZAMIAST = (
    "Gdy poprawiasz coś, co już czeka na karcie: numer tamtej pozycji (jest w wyniku wcześniejszego wywołania). Nowa "
    "wersja zajmie jej miejsce. Bez numeru zostaną obie i po kliknięciu pójdą obie. 0: osobna sprawa, tamta karta zostaje."
)
OPIS_ZAMIAST_KROTKI = "Gdy poprawiasz kartę, która już czeka: jej numer, a nowa ją zastąpi. 0: osobna sprawa."
DZIENNIK = "_dziennik"  # w argumentach szkicu: które pozycje już poszły, zapisywane przed każdą następną
NIEPEWNY = "_niepewny"  # w argumentach szkicu z jednym działaniem: nie udało się, ale mogło dojść do skutku
NR = "_nr"  # w argumentach działania z `osobno`: numer jego pozycji na karcie
CZESC = "_czesc"  # w argumentach szkicu: część pozycji się nie udała, Kamil ma do tego wrócić
CALA_LISTA = dwa("Cała lista zmian.txt")
MAX_KARTA = 2500  # znaków podglądu, które mieszczą się na karcie w każdym komunikatorze
MAX_ZROBIONE = 1200  # znaków listy zrobionych w wyniku; szkice.MAX_WYNIK obejmuje też to, co nie wyszło
_blokada = threading.Lock()


class Czesciowo(Dwujezyczny):
    """Wynik jednego działania z karty, z którego coś się nie udało: karta mówi „Zrobione częściowo”, nie „Zrobione”."""

    @classmethod
    def z(cls, tekst: str) -> Czesciowo:
        t = cls(tekst)
        t.en = str(wersja(tekst, True))
        return t


def pozycja(
    argumenty: dict,
    tytul: str,
    podglad: str,
    nr: int | None = None,
    komu: str | None = None,
    dokad: str | None = None,
) -> dict:
    x = {"argumenty": argumenty, "tytul": tytul, "podglad": podglad, "nr": nr}
    return {**x, **{k: v for k, v in (("komu", komu), ("dokad", dokad)) if v}}


def pozycje(sz: WidokSzkicu) -> list[dict]:
    """Działania na karcie; zwykły szkic to jedna pozycja."""
    if isinstance(sz.argumenty.get(KLUCZ), list):
        # Jedno wywołanie może dać od razu wiele pozycji (seria maili): mają wtedy wspólny numer, numer szkicu.
        return [x if x.get("nr") else {**x, "nr": sz.id} for x in sz.argumenty[KLUCZ]]
    a = {k: v for k, v in sz.argumenty.items() if k != po_zgodzie.KLUCZ}
    return [
        pozycja(
            a,
            sz.tytul,
            karta_prosby.bez_noty(zrodla_wysylki.bez_noty(sz.samo_dzialanie, a), a),
            sz.id,
            sz.komu,
            sz.dokad,
        )
    ]


def wspolna(id_: int) -> bool:
    """Czy na tej karcie jest teraz więcej niż jedno działanie."""
    sz = szkice.szkic(id_)
    return sz is not None and len(pozycje(sz)) > 1


# Karta w takim stanie niczego nie zaczęła, więc każda jej pozycja jest w tym samym stanie.
NIC_NIE_ZROBIONE = (szkice.CZEKA, szkice.ODRZUCONY, szkice.WYGASL, szkice.ZASTAPIONY)


def numer(jedno: WidokSzkicu) -> int:
    """Numer pozycji dla działania z `osobno`."""
    return jedno.argumenty.get(NR) or jedno.id


def osobno(sz: WidokSzkicu) -> list[WidokSzkicu]:
    """Działania z karty jako osobne szkice, każde z własnym stanem: zrobione, nieudane (wolno powtórzyć), czekające albo
    `ZATWIERDZONY`, gdy nie wiadomo, czy zdążyło się zrobić."""
    przerwana = sz.stan == szkice.BLAD and (sz.wynik or "").startswith(PRZERWANE)
    if KLUCZ not in sz.argumenty:
        niepewny = sz.stan == szkice.BLAD and bool(sz.argumenty.get(NIEPEWNY))
        return [dataclasses.replace(sz, stan=szkice.ZATWIERDZONY) if przerwana or niepewny else sz]
    d = sz.argumenty.get(DZIENNIK) or {}
    zrobione, nieudane, teraz = d.get("zrobione") or [], d.get("nieudane") or [], d.get("teraz", 0)
    niepewne = d.get("niepewne") or []

    def stan(i: int) -> str:
        if i in niepewne:
            return szkice.ZATWIERDZONY
        if sz.stan in NIC_NIE_ZROBIONE or (sz.stan == szkice.BLAD and not przerwana):
            return sz.stan
        if i in nieudane or (przerwana and i > teraz):
            return szkice.BLAD
        return szkice.WYKONANY if i in zrobione or sz.stan == szkice.WYKONANY else szkice.ZATWIERDZONY

    return [
        dataclasses.replace(
            sz,
            argumenty={**x["argumenty"], NR: x.get("nr")},
            tytul=x["tytul"],
            podglad=x["podglad"],
            stan=stan(i),
            komu=x.get("komu"),
            dokad=x.get("dokad"),
        )
        for i, x in enumerate(pozycje(sz))
    ]


def ile(n: int, jeden: str, kilka: str, wiele: str, en: tuple[str, str] = ("", "")) -> str:
    """„1 zmiana”, „3 zmiany”, „12 zmian”; `en`: to samo po angielsku („change”, „changes”)."""
    pl = f"1 {jeden}" if n == 1 else f"{n} {kilka if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else wiele}"
    return z_przekladem(pl, f"{n} {en[n != 1]}") if en[0] else pl


def tytul(x: dict, zdanie: bool = False) -> str:
    """Tytuł pozycji w obu językach; `zdanie`: bez pytajnika, do wyniku."""
    pl, en = x["tytul"], tytul_po_angielsku(x["tytul"])
    return z_przekladem(pl.rstrip("?"), en.rstrip("?")) if zdanie else z_przekladem(pl, en)


def lista(poz: list[dict]) -> Podglad | None:
    """Podglądy wszystkich pozycji pod sobą; None, gdy nie mieszczą się na jednej karcie."""
    tekst = polacz(*(polacz(f"{i}. ", tytul(x), "\n", x["podglad"]) for i, x in enumerate(poz, start=1)), sep="\n\n")
    if max(len(tekst), len(tekst.en)) > MAX_KARTA:
        return None
    return szkice.Podglad(ile(len(poz), "działanie", "działania", "działań") + " na jednej karcie", tekst)


def na_kartach(czekaja: list[int]) -> list[dict]:
    """Pozycje z kart zlecenia, które wciąż czekają na kliknięcie."""
    karty = (szkice.szkic(i) for i in czekaja)
    return [x for k in karty if k is not None and k.stan == szkice.CZEKA for x in pozycje(k)]


def sprawdz_zamiast(czekaja: list[int], narzedzie: str, surowe: object) -> int | None:
    """Numer pozycji do zastąpienia. Zły numer to błąd, zanim cokolwiek powstanie."""
    if surowe in (None, ""):
        return None
    moje = [i for i in czekaja if (k := szkice.szkic(i)) and k.narzedzie == narzedzie]
    poz = na_kartach(moje)
    if str(surowe).strip() in {str(x.get("nr")) for x in poz}:
        return int(str(surowe))
    jest = "; ".join(f"nr {x.get('nr')} „{x['tytul']}”" for x in poz[-20:]) or "żadna"
    raise BladPamieci(
        f"{ZAMIAST}: pozycja nr {surowe} nie czeka już na karcie z tego zlecenia (czekają: {jest}). Jeśli człowiek "
        "zdążył ją zatwierdzić, nie rób tego drugi raz"
    )


def _odchudz(stary: WidokSzkicu, zostaja: list[dict], czekaja: list[int], razem: Razem) -> bool:
    """Zdejmuje z czekającej karty zastąpione pozycje. False: karta jest już rozstrzygnięta."""
    if not zostaja:
        if not szkice.usun_czekajacy(stary.id):
            return False
        czekaja.remove(stary.id)
        return True
    x = zostaja[0]
    podglad = szkice.Podglad(x["tytul"], x["podglad"]) if len(zostaja) == 1 else razem(zostaja)
    if podglad is None:
        return False
    podglad = zrodla_wysylki.z_wyborem(karta_prosby.z_wyborem(podglad, zostaja), zostaja)
    nowy = szkice.zastap([stary.id], _argumenty(zostaja, po_zgodzie.polacz(stary.argumenty, {})), podglad)
    if nowy is None:
        return False
    from openkamil import zakres_karta  # tu: zakres_karta importuje ten moduł

    zakres_karta.odswiez(nowy)
    czekaja[czekaja.index(stary.id)] = nowy.id
    return True


def _argumenty(poz: list[dict], droga: dict) -> dict:
    tylko = {TYLKO_KARTA: True} if any(x["argumenty"].get(TYLKO_KARTA) for x in poz) else {}
    return {KLUCZ: poz, **tylko, **droga}


def zdejmij(czekaja: list[int], nr: int, razem: Razem, argumenty: dict | None = None) -> bool:
    """Pozycja, którą zastąpiło działanie wykonane już bez karty (albo na osobnej karcie). `argumenty`: tylko ta jedna
    z kilku o tym samym numerze (seria z jednego wywołania ma wspólny numer)."""
    with _blokada:
        for id_ in list(czekaja):
            stary = szkice.szkic(id_)
            if stary is None or stary.stan != szkice.CZEKA:
                continue
            poz = pozycje(stary)
            zostaja = [x for x in poz if x.get("nr") != nr or argumenty not in (None, x["argumenty"])]
            if len(zostaja) != len(poz):
                return _odchudz(stary, zostaja, czekaja, razem)
    return False


def dolacz(
    sz: WidokSzkicu, czekaja: list[int], razem: Razem, zamiast: int | None = None
) -> tuple[WidokSzkicu, Podglad | None]:
    """Łączy nowy szkic z kartą tego samego narzędzia z tego zlecenia (`czekaja`: numery kart zlecenia, zmieniane w
    miejscu). `zamiast`: numer pozycji, którą nowa zastępuje. Zwraca kartę, którą zobaczy człowiek, i jej wspólny
    podgląd (None: bez łączenia)."""
    with _blokada:
        karty = [
            k for i in czekaja if (k := szkice.szkic(i)) and k.stan == szkice.CZEKA and k.narzedzie == sz.narzedzie
        ]
        karty.sort(key=lambda k: all(x.get("nr") != zamiast for x in pozycje(k)))  # najpierw karta z poprawianą pozycją
        polaczona = None
        for stary in karty:
            nowe = pozycje(sz)
            stare = pozycje(stary)
            poz = [  # powtórka to nie drugie działanie
                x
                for x in stare
                if x["argumenty"] not in [n["argumenty"] for n in nowe] and (zamiast is None or x.get("nr") != zamiast)
            ] + nowe
            podglad = razem(poz)  # może zdjąć z listy pozycję, którą nowa zastępuje
            zostaja = [x for x in poz if x not in nowe]
            if podglad is None or polaczona is not None:
                if len(zostaja) != len(stare):
                    _odchudz(stary, zostaja, czekaja, razem)
                continue
            droga = po_zgodzie.polacz(stary.argumenty, sz.argumenty)
            if not zostaja:  # zostało tylko nowe działanie: zwykła karta, nie „lista” z jedną pozycją
                if not szkice.usun_czekajacy(stary.id):
                    continue
                szkice.uzupelnij(sz.id, droga)
                czekaja[czekaja.index(stary.id)] = sz.id
                polaczona = (szkice.szkic(sz.id) or sz, None)
                continue
            podglad = zrodla_wysylki.z_wyborem(karta_prosby.z_wyborem(podglad, poz), poz)
            nowy = szkice.zastap([stary.id, sz.id], _argumenty(poz, droga), podglad)
            if nowy is None:  # poprzednia karta jest już rozstrzygnięta: nowa zostaje osobno
                continue
            czekaja[czekaja.index(stary.id)] = nowy.id
            polaczona = (nowy, podglad)
        if polaczona is not None:
            return polaczona
        czekaja.append(sz.id)
        return sz, None


class WszystkieTakSamo(BladPamieci):
    """Powód, który zatrzyma też każdą następną pozycję (np. skrzynka nie przyjmuje hasła): reszty nie zaczynamy. Limit
    dostawcy („na dziś dość”) rozpoznaje `zakres_ciag.limit_dostawcy` z treści błędu, dla każdego narzędzia."""

    def __init__(self, powod: str | BladPamieci) -> None:
        z = powod if isinstance(powod, BladPamieci) else BladPamieci()
        super().__init__(*(z.args or (powod,)), dla_modelu=z.dla_modelu, nie_ruszylo=z.nie_ruszylo, brak=z.brak)
        self.stan, self.krok = getattr(powod, "stan", None), getattr(powod, "krok", "")


def _nazwami(tytuly: list[str]) -> str:
    widac = len(tytuly)
    while widac > 1 and len("; ".join(tytuly[:widac])) > MAX_ZROBIONE:
        widac -= 1
    reszta = [dwa(" i jeszcze {}", len(tytuly) - widac)] if widac < len(tytuly) else []
    return polacz("- ", polacz(*tytuly[:widac], sep="; "), *reszta)


def wykonaj(
    sz: WidokSzkicu, jedno: Callable[[WidokSzkicu], str], wroc: bool = True, stoi: Callable[[], bool] | None = None
) -> str:
    """Pozycje po kolei. Wszystkie nieudane: błąd; część nieudana: wynik mówi, co zrobione i co pominięte. `stoi`:
    człowiek dopisał coś w trakcie, więc następna nie rusza, dopóki Kamil tego nie przeczyta."""
    if KLUCZ not in sz.argumenty:
        return jedno(sz)
    from openkamil import dwa_teksty
    from openkamil.narzedzia import blad_programu
    from openkamil.zakres_ciag import limit_dostawcy

    zrobione, pominiete, poszly, nie_poszly, niepewne = [], [], [], [], []

    def dziennik(teraz: int) -> None:
        d = {"teraz": teraz, "zrobione": poszly, "nieudane": nie_poszly, "niepewne": niepewne}
        szkice.uzupelnij(sz.id, {DZIENNIK: d})

    pelne = []  # „pominięte” ze wskazówkami dla modelu; na karcie ich nie ma
    nieznany = dopisek = False
    chwilowe = True  # każda pozycja nie doszła z powodu, który zaraz może minąć
    poz = pozycje(sz)
    for i, x in enumerate(poz):
        if i and stoi is not None and stoi():
            dopisek, dalsze = True, list(range(i, len(poz)))
            nie_poszly += dalsze
            glowa = dwa("- Pozostałych ({}) nie zaczynałem: w trakcie przyszła nowa wiadomość.", len(dalsze))
            pominiete.append(glowa)
            pelne.append(
                f"{glowa[:-1]} człowieka. Najpierw ją uwzględnij. Jeśli reszta ma iść, wywołaj narzędzie jeszcze raz tylko "
                f"dla tych:\n{_nazwami([poz[j]['tytul'].rstrip('?') for j in dalsze])}"
            )
            break
        try:
            dziennik(i)
            wynik = jedno(dataclasses.replace(sz, argumenty=x["argumenty"], tytul=x["tytul"], podglad=x["podglad"]))
            wynik = wynik or dwa("gotowe")
            zrobione.append(polacz("- ", tytul(x, True), ": ", z_przekladem(wynik, wynik_po_angielsku(wynik))))
            poszly.append(i)
            continue
        except NieWiadomo as e:
            chwilowe = False
            powod, nieznany = dwa_teksty.niepewny(sz, e), True
            niepewne.append(i)
            pelny = e.dla_modelu or f"{e} {dwa_teksty.SPRAWDZ}"
        except BladPamieci as e:
            if not i and wroc and e.nie_ruszylo:  # nic nie wyszło: cała karta wraca do czekających
                szkice.uzupelnij(sz.id, {DZIENNIK: None})
                raise
            powod, pelny = z_bledu(e), e.dla_modelu or str(e)
            chwilowe = chwilowe and siec.chwilowe(e)
            te_same = isinstance(e, WszystkieTakSamo) or limit_dostawcy(pelny) is not None
            if te_same and (dalsze := list(range(i + 1, len(poz)))):
                nie_poszly += [i, *dalsze]
                reszta = dwa("- Pozostałych ({}) nie zaczynałem: ten sam powód.", len(dalsze))
                opis = polacz("- ", tytul(x, True), ": ", powod, "\n", reszta)
                pominiete.append(opis)
                pelne.append(opis)
                break
        except Exception as e:  # noqa: BLE001  (jedna nieudana pozycja nie zatrzymuje reszty)
            log.warning("pozycja karty %s (%s)", sz.id, sz.narzedzie, exc_info=True)
            chwilowe = chwilowe and siec.chwilowe(e)
            if siec.bez_sieci(e):
                powod = pelny = dwa_teksty.bez_sieci(sz)
            else:
                powod, pelny, nieznany = dwa_teksty.nieznany_blad(sz), blad_programu(e), True
                niepewne.append(i)
        pominiete.append(polacz("- ", tytul(x, True), ": ", powod))
        pelne.append(f"- {x['tytul'].rstrip('?')}: {pelny}")
        nie_poszly.append(i)
    # Po ostatniej pozycji też zostaje ślad, która się nie udała: powtorki.py pozwala powtórzyć tylko ją.
    dziennik(len(poz))
    if len("\n".join(zrobione)) > MAX_ZROBIONE:  # długa lista: same nazwy, bo wynik karty ma swój limit
        zrobione = [_nazwami([tytul(poz[i], True) for i in poszly])]
    if not pominiete:
        return polacz(*zrobione, sep="\n")
    dalej = f"\n{dwa_teksty.co_dalej(sz, wroc)}" if nieznany else ""
    if not zrobione:
        blad = dwa_teksty.BladDzialania(polacz("\n", polacz(*pominiete, sep="\n"), dalej), "\n" + "\n".join(pelne))
        if chwilowe:
            blad.czekaj = 60  # siec.za_ile
        raise blad
    razem = len(poszly) + len(nie_poszly)

    def calosc(nieudane: list[str], koniec: str = "") -> str:
        glowa = dwa("Udało się {} z {}. Nie wyszło:", len(poszly), razem)
        lista_ = polacz(*nieudane, sep="\n")
        return polacz(glowa, "\n", lista_, koniec, "\n", dwa("Zrobione:"), "\n", polacz(*zrobione, sep="\n"))

    szkice.uzupelnij(sz.id, {CZESC: True, **({dwa_teksty.DLA_MODELU: calosc(pelne)} if nieznany or dopisek else {})})
    return calosc(pominiete, dalej)


PRZERWANE = "Aplikacja zamknęła się w trakcie."  # po tym karta poznaje, że część rzeczy mogła się zdążyć zrobić


def po_awarii(sz: WidokSzkicu) -> tuple[str, str]:
    """Co wiadomo o karcie, której wykonanie przerwało zamknięcie aplikacji: dla człowieka i dla modelu."""
    poczatek = PRZERWANE
    if sz.narzedzie == "dysk_zmien":
        kroki = len(sz.argumenty.get("_slad") or [])
        cofanie = " To, co się zmieniło, cofnie dysk_cofnij z numerem tej karty." if kroki else ""
        return (
            polacz(
                dwa(PRZERWANE),
                dwa("Nie wiem, które pliki zdążyły się zmienić."),
                *([dwa("To, co się zmieniło, cofnę, gdy napiszesz „cofnij”.")] if kroki else []),
                sep=" ",
            ),
            f"{poczatek} Zajrzyj do folderu i dokończ to, czego brakuje.{cofanie}",
        )
    poz, d = pozycje(sz), sz.argumenty.get(DZIENNIK) or {}
    teraz = d.get("teraz", 0)
    gotowe, niepewna = d.get("zrobione") or [], list(d.get("niepewne") or [])
    nieudane = [i for i in d.get("nieudane") or [] if i not in niepewna]
    niepewna += [teraz] if teraz < len(poz) and teraz not in (*gotowe, *nieudane, *niepewna) else []

    def nazwy(numery: list[int]) -> str:
        return polacz(*(tytul(poz[i], True) for i in numery if i < len(poz)), sep="; ")

    czesci = [
        (dwa("Zrobione"), ", nie powtarzaj", gotowe),
        (dwa("Nie wiadomo, czy zdążyło pójść"), "; sprawdź, zanim powtórzysz", niepewna),
        (dwa("Nie wyszło"), "", nieudane),
        (dwa("Jeszcze nie ruszone"), "", [i for i in range(teraz + 1, len(poz))]),
    ]
    return (
        polacz(dwa(PRZERWANE), *(polacz("\n", co, ": ", nazwy(n), ".") for co, _, n in czesci if n)),
        poczatek + "".join(f"\n{co}{rada}: {nazwy(n)}." for co, rada, n in czesci if n),
    )
