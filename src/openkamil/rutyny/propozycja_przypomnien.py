"""Terminy, które zaproponował Kamil („mam przypomnieć o tych umowach?”), na jednej karcie.

Termin zwykłego przypomnienia musi paść w słowach osoby, więc na samo „tak” po propozycji napisanej w odpowiedzi nie dało
się nic ustawić i człowiek przepisywał daty. Tu każdy termin i tekst zapisuje karta: klik albo „tak” ustawia dokładnie
to, co na niej stoi, a model niczego już nie podaje. Na karcie są tylko przypomnienia dla tej osoby: „tak” nie wysyła nic
do nikogo innego."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from openkamil import rutyny, zgody
from openkamil.jezyk_okna import dwa, po_angielsku, polacz
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import aplikacja, terminy
from openkamil.rutyny.pora import JEDNORAZOWO, NAJDALEJ, Pora, strefa_tz
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "przypomnienia_zaproponuj"
MAX_NARAZ = 20
MAX_TEKST = 300
LISTA = "_lista"

ZLY_TERMIN = (
    "pozycja {nr} („{tekst}”): pole kiedy („{kiedy}”) ma mieć pełną datę i godzinę w czasie osoby, RRRR-MM-DD GG:MM, np. "
    "„2026-12-22 09:00”. Godzinę wybierz sam (rano w dzień roboczy), człowiek zobaczy ją na karcie"
)
MINAL = (
    "pozycja {nr} („{tekst}”): {kiedy} już minął, teraz jest {teraz}. Podaj późniejszy termin albo pomiń tę pozycję i "
    "powiedz o niej osobie"
)
ZA_DALEKO = (
    "pozycja {nr} („{tekst}”): {kiedy} jest dalej niż za rok, a tak daleko przypomnień nie ustawiam. Pomiń ją na karcie i "
    "powiedz o niej osobie jednym zdaniem"
)


def _linia(pora: Pora, tekst: str):  # noqa: ANN202
    kiedy = dwa(pora.opis())
    kiedy.en = po_angielsku(pora.opis(), podpis=True)
    return polacz("• ", kiedy, f": {tekst}")


def _pozycje(a: dict, strefa: str, teraz: datetime) -> list[tuple[Pora, str]]:
    lista = a.get("przypomnienia")
    if not isinstance(lista, list) or not lista:
        raise BladPamieci("podaj w polu przypomnienia listę: przy każdym kiedy i tekst")
    if len(lista) > MAX_NARAZ:
        raise BladPamieci(f"na jednej karcie mieści się {MAX_NARAZ} przypomnień; zacznij od najbliższych terminów")
    wynik: dict[tuple[str, str], tuple[Pora, str]] = {}
    for nr, x in enumerate(lista, 1):
        x = x if isinstance(x, dict) else {}
        tekst, kiedy = (" ".join(str(x.get(k) or "").split()) for k in ("tekst", "kiedy"))
        if not tekst or len(tekst) > MAX_TEKST:
            raise BladPamieci(f"pozycja {nr}: podaj tekst, o czym przypomnieć, najwyżej {MAX_TEKST} znaków")
        chwila = terminy.od_modelu(kiedy, teraz, strefa) if terminy.pelna_data(kiedy) else None
        if chwila is None:
            raise BladPamieci(ZLY_TERMIN.format(nr=nr, tekst=tekst[:60], kiedy=kiedy[:40]))
        lok = chwila[0].astimezone(strefa_tz(strefa))
        pora = Pora(JEDNORAZOWO, lok.hour, lok.minute, data=lok.date().isoformat())
        if chwila[0] <= teraz:
            o_teraz = f"{teraz.astimezone(strefa_tz(strefa)):%H:%M, %d.%m.%Y}"
            raise BladPamieci(MINAL.format(nr=nr, tekst=tekst[:60], kiedy=kiedy, teraz=o_teraz))
        if chwila[0] - teraz > NAJDALEJ:
            raise BladPamieci(ZA_DALEKO.format(nr=nr, tekst=tekst[:60], kiedy=kiedy))
        wynik.setdefault((pora.json(), tekst), (pora, tekst))
    return sorted(wynik.values(), key=lambda w: (w[0].data, w[0].godzina, w[0].minuta))


def podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.rutyny import narzedzia_rutyn as nr

    m = nr._miejsce(p)
    w_aplikacji = m.kanal == aplikacja.KANAL
    osoba = aplikacja.WLASCICIEL if w_aplikacji else p.zlecajacy.split(":", 2)[-1]
    strefa = nr.strefa_komputera() if w_aplikacji else nr._strefa(nr._kanal(m.kanal), osoba)
    lista = _pozycje(a, strefa, rutyny._teraz())
    a.update(
        _kanal=m.kanal,
        _zespol=m.zespol,
        _rozmowa=m.rozmowa,
        _watek=None if w_aplikacji else m.watek,
        _prywatna=True if w_aplikacji else nr._moja_prywatna(p, m),
        _osoba=osoba,
        _strefa=strefa,
    )
    a[LISTA] = [{"pora": pora.json(), "tekst": tekst} for pora, tekst in lista]
    gdzie = dwa("Przyjdą tutaj, w aplikacji.") if w_aplikacji else dwa("Przyjdą tutaj, w tym wątku.")
    tytul = dwa("Ustawić przypomnienie?") if len(lista) == 1 else dwa("Ustawić przypomnienia ({})?", len(lista))
    return Podglad(
        tytul,
        polacz(
            *(_linia(*x) for x in lista), polacz("\n", gdzie, " ", dwa("Do nikogo innego nic nie wyślę.")), sep="\n"
        ),
        dla_modelu=(
            "Nie przepisuj terminów w odpowiedzi, są na karcie. Zapytaj jednym zdaniem, czy je ustawić. Gdy osoba odpisze "
            "„tak”, zatwierdź tę kartę przez szkice_zatwierdz; gdy chce inaczej, pokaż nową kartę tym samym narzędziem."
        ),
    )


def wykonaj(_p: Praca, a: dict) -> str:
    """Po kliknięciu albo „tak”: ustawia to, co zapisała karta. Termin, który minął, zanim osoba się zgodziła, wymienia."""
    from openkamil.rutyny import narzedzia_rutyn as nr

    gdzie = rutyny.Gdzie(a["_kanal"], a["_zespol"], a["_rozmowa"], bool(a["_prywatna"]))
    ustawione, minely, reszta, pelno = [], [], [], False
    for x in a[LISTA]:
        pora, tekst = Pora.z_json(x["pora"]), x["tekst"]
        linia = _linia(pora, tekst)
        if pelno:
            reszta.append(linia)
            continue
        try:
            if nr.juz_jest(gdzie.kanal, gdzie.zespol, a["_osoba"], gdzie.rozmowa, pora, tekst) is None:
                rutyny.zaloz(
                    wlasciciel=a["_osoba"],
                    gdzie=gdzie,
                    tresc=tekst,
                    pora=pora,
                    nazwa=rutyny.nazwa_z_tresci(tekst),
                    strefa=a["_strefa"],
                    watek=a["_watek"],
                    przypomnienie=True,
                )
            ustawione.append(linia)
        except BladPamieci:  # limit zadań tej osoby: reszta też się nie zmieści
            pelno = True
            reszta.append(linia)
        except ValueError:
            minely.append(linia)
    if not ustawione and not reszta:
        raise BladPamieci(dwa("Te terminy już minęły, więc nic nie ustawiłem. Napisz, kiedy przypomnieć."))
    if not ustawione:
        raise BladPamieci(
            dwa(
                "Masz już za dużo stałych zadań, więc nic nie ustawiłem. Usuń któreś w zakładce Zaplanowane i napisz do mnie."
            )
        )
    t = [dwa("Przypomnę:"), *ustawione]
    if minely:
        t += [dwa("Tych nie ustawiłem, bo termin już minął. Napisz, kiedy przypomnieć:"), *minely]
    if reszta:
        t += [
            dwa("Tych nie ustawiłem, bo masz już za dużo stałych zadań. Usuń któreś w zakładce Zaplanowane:"),
            *reszta,
        ]
    t.append(dwa("Zmienisz je albo usuniesz w zakładce Zaplanowane."))
    return polacz(*t, sep="\n")


def narzedzie() -> Narzedzie:
    from openkamil.narzedzia import Narzedzie
    from openkamil.rutyny import narzedzia_rutyn as nr

    return Narzedzie(
        NAZWA,
        "Zaproponuj przypomnienia, których terminy wybrałeś ty: z umów, faktur, notatek, listy zadań. Zawsze, gdy chcesz "
        "zapytać „czy ustawić przypomnienia?”, wywołaj to przed odpowiedzią, zamiast pytać samym tekstem. Człowiek "
        "dostaje jedną kartę ze wszystkimi terminami i odpowiada „tak” albo klika; do tej chwili nic nie jest ustawione. "
        "Przychodzą tylko do tej osoby. Gdy to ona podała termin, jest przypomnienie_ustaw.",
        {
            "przypomnienia": (
                {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "kiedy": {
                                "type": "string",
                                "description": "data i godzina w czasie osoby, RRRR-MM-DD GG:MM; licz ją z danych, "
                                "z zapasem na to, co trzeba zrobić",
                            },
                            "tekst": {
                                "type": "string",
                                "description": "o czym przypomnieć, zrozumiale także za pół roku, np. „wypowiedz umowę "
                                "z Netia do 31.03, inaczej przedłuży się o rok”",
                            },
                        },
                        "required": ["kiedy", "tekst"],
                    },
                },
                True,
                f"wszystkie naraz, najwyżej {MAX_NARAZ}, najdalej za rok",
            ),
        },
        wykonaj,
        "Dopóki człowiek się nie zgodzi, nie pisz, że przypomnienia są ustawione.",
        podglad=podglad,
        wraca=False,
        najpierw_karta=True,
        skutek=zgody.Skutek(wybor="to propozycja Kamila, a nie Twoje zlecenie, więc wybierasz na karcie"),
        dla=lambda p: not nr._w_tle(p),
        poza_dla="nie w pracy w tle ani w stałym zadaniu: tam jest rutyna_zaproponuj.",
        skrot="Jedna karta z terminami, o których Kamil proponuje przypomnieć; ustawia je „tak” albo klik.",
    )
