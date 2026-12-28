"""Narzędzia Kamila do zadań przydzielanych ludziom w Slacku (zadania_osob.py, kanaly/slack_zadania.py)."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from openkamil import listy, zadania_osob, zgody
from openkamil.jezyk_okna import dwa, polacz
from openkamil.pamiec import BladPamieci
from openkamil.pamiec_tekst import bez_ogonkow
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import Podglad
from openkamil.zadania_osob import STANY, Karta, Zadanie
from openkamil.zbieranie_narzedzia import _dokad, _kanalu, _klient, _osoby, _pyta
from openkamil.zbieranie_slowa import skrot

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)
PRZYDZIEL, STAN = "zadanie_przydziel", "zadanie_stan"
MAX_ZADAN, MAX_TRESC = 15, 1000
_ZADANIA = {
    "type": "array",
    "minItems": 1,
    "maxItems": MAX_ZADAN,
    "items": {
        "type": "object",
        "properties": {
            "zadanie": {"type": "string", "description": "co jest do zrobienia, zrozumiale bez reszty rozmowy"},
            "osoba": {"type": "string", "description": "„@Imię Nazwisko”, jedna; puste: weźmie, kto pierwszy kliknie"},
            "termin": {"type": "string", "description": "RRRR-MM-DD; puste: bez terminu"},
        },
        "required": ["zadanie"],
        "additionalProperties": False,
    },
}


# --- przydział ----------------------------------------------------------------------------------------------------
def _zadania(p: Praca, podane: object, pyta: str) -> list[dict]:
    from openkamil.kanaly.slack_wpis import MNIE

    if not isinstance(podane, list) or not podane:
        raise BladPamieci(
            'zadania: [{"zadanie": "Wysłać ofertę do Bauhub", "osoba": "@Ania Nowak", "termin": "2027-01-08"}]'
        )
    if len(podane) > MAX_ZADAN:
        raise BladPamieci(
            f"zadania: najwyżej {MAX_ZADAN} naraz, a jest {len(podane)}. Resztę przydziel następnym razem"
        )
    znane: dict[str, dict] = {}
    wynik = []
    for x in podane:
        x = x if isinstance(x, dict) else {"zadanie": x}
        tekst, kto = " ".join(str(x.get("zadanie") or "").split()), str(x.get("osoba") or "").strip()
        if not tekst:
            raise BladPamieci("zadania: każde potrzebuje treści w polu zadanie")
        if len(tekst) > MAX_TRESC:
            raise BladPamieci(f"zadania: treść ma najwyżej {MAX_TRESC} znaków. Szczegóły wyślij w wątku pod zadaniem")
        try:
            termin = str(listy.wartosc(listy.Kolumna("termin", "data"), x.get("termin")) or "")
        except ValueError as e:
            raise BladPamieci(f"termin zadania „{skrot(tekst, 60)}”: {e}") from e
        if kto and kto not in znane:
            ludzie = _osoby(p, [f"<@{pyta}>" if kto.casefold().lstrip("@") in MNIE else kto], pyta)
            if len(ludzie) != 1 or ludzie[0].get("kanal"):
                raise BladPamieci("zadania: jedno zadanie ma jedną osobę. Dla kilku osób podaj kilka zadań")
            if ludzie[0].get("obcy"):
                raise BladPamieci(
                    f"„{ludzie[0]['imie']}” jest spoza zespołu, a zadania widzi i odhacza zespół. Napisz do tej osoby "
                    "zwykłą wiadomość"
                )
            znane[kto] = ludzie[0]
        o = znane.get(kto) or {"id": "", "imie": ""}
        wynik.append({"zadanie": tekst, "osoba": o["id"], "imie": o["imie"][:80].strip(), "termin": termin})
    return wynik


def _sprawdz_miejsce(p: Praca, cel: dict, zadania: list[dict]) -> None:
    from openkamil.kanaly.slack_szukaj import _czlonkowie

    if not cel["rozmowa"]:
        if any(not z["osoba"] for z in zadania):
            raise BladPamieci("zadanie prywatne potrzebuje osoby. Bez osoby może być tylko na kanale")
        return
    if cel["obcy"]:
        raise BladPamieci(
            f"na kanale {cel['nazwa']} są osoby spoza zespołu, więc nie przydzielę tam zadań. Przydziel je prywatnie "
            "(kanal: „prywatnie”)"
        )
    try:
        ludzie, wszyscy = _czlonkowie(_klient(p.miejsce.zespol), cel["rozmowa"])
    except Exception as e:
        raise BladPamieci(f"nie mogę teraz sprawdzić, kto jest na kanale {cel['nazwa']}. Spróbuj za chwilę") from e
    brak = dict.fromkeys(z["imie"] for z in zadania if z["osoba"] and z["osoba"] not in ludzie)
    if brak and wszyscy:
        raise BladPamieci(
            f"na kanale {cel['nazwa']} nie ma: {', '.join(brak)}, więc nie zobaczą zadania. Przydziel im je prywatnie "
            "(kanal: „prywatnie”) albo zaproponuj osobie dodanie ich do kanału (slack_kanal)"
        )


def _gdzie_lista(p: Praca, cel: dict, nazwa: str) -> dict:
    """Lista, na której staną zadania: wskazana albo jedna na kanał. Kanał zamknięty ma swoją, widoczną tylko na nim."""
    m = p.miejsce
    if not cel["rozmowa"]:
        zakres, domyslna = "osoba", "Assigned tasks" if p.en else "Przydzielone zadania"
    else:
        try:
            k = _klient(m.zespol).conversations_info(channel=cel["rozmowa"]).get("channel") or {}
        except Exception as e:
            raise BladPamieci(f"nie mogę teraz sprawdzić kanału {cel['nazwa']}. Spróbuj za chwilę") from e
        zakres = (
            "zespol" if k.get("is_private") is False or k.get("is_channel") and not k.get("is_private") else "rozmowa"
        )
        domyslna = f"{'Tasks' if p.en else 'Zadania'} #{cel['nazwa'].lstrip('#')}"[:80]  # tyle ma nazwa listy
    tam = Miejsce(m.kanal, m.zespol, cel["rozmowa"] or m.rozmowa, "")
    w = None
    if nazwa:
        w = next((x for x in listy.moje(p.gdzie, m) if listy.seria.klucz(x.nazwa) == listy.seria.klucz(nazwa)), None)
    w = w or zadania_osob.znajdz_liste(p.gdzie, zakres, tam, nazwa or domyslna)
    if w is not None:
        zadania_osob.uklad(w)
    return {
        "id": w.id if w else 0,
        "nazwa": w.nazwa if w else nazwa or domyslna,
        "zakres": zakres,
        "rozmowa": tam.rozmowa,
    }


def podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.slack_kanaly_narzedzia import z_zespolu

    kto = _pyta(p)
    pyta = kto.split(":", 2)[-1]
    z_zespolu(p, _klient(p.miejsce.zespol), pyta)
    zadania = _zadania(p, a.get("zadania"), pyta)
    cel = _dokad(p, str(a.get("kanal") or "tutaj"), pyta)
    _sprawdz_miejsce(p, cel, zadania)
    lista = _gdzie_lista(p, cel, " ".join(str(a.get("lista") or "").split()))
    a.clear()  # dalej liczy się tylko to, co ustalił kod
    a.update(
        kanal=cel["nazwa"] or "prywatnie",
        zadania=[
            {k: v for k, v in (("zadanie", z["zadanie"]), ("osoba", z["imie"]), ("termin", z["termin"])) if v}
            for z in zadania
        ],
        _pyta=kto,
        _skad=[p.miejsce.rozmowa, p.miejsce.watek],
        _cel=cel,
        _zadania=zadania,
        _lista=lista,
        _en=bool(p.en),
    )
    linie = []
    for z in zadania:
        kogo = z["imie"] or dwa("kto pierwszy weźmie")
        linie.append(
            dwa("{}: {} (do {})", kogo, z["zadanie"], z["termin"]) if z["termin"] else polacz(kogo, ": ", z["zadanie"])
        )
    return Podglad("Przydzielić te zadania?", polacz(*linie, sep="\n"), dokad=cel["nazwa"] or None)


def _skutek(p: Praca, a: dict) -> zgody.Skutek:
    """W tej samej rozmowie to zwykła odpowiedź. Prywatnie do ludzi i na inny kanał: zlecenie ma ich nazwać."""
    cel = a["_cel"]
    if cel["rozmowa"] and cel["rozmowa"] == p.miejsce.rozmowa:
        return zgody.BEZ_RYZYKA
    pyta = a["_pyta"].split(":", 2)[-1]
    ludzie = list(dict.fromkeys(zgody.imiona(z["imie"]) for z in a["_zadania"] if z["osoba"] not in ("", pyta)))
    grupy = [*ludzie, *([_kanalu(cel["nazwa"])] if cel["rozmowa"] else [])]
    return zgody.do_ludzi(*grupy) if grupy else zgody.BEZ_RYZYKA


def _wyslij(a: dict, w: listy.Widok, nr: int, z: dict) -> tuple[str, bool]:
    """(link albo powód, czy zadanie zostaje). Gdy nie wiadomo, czy wiadomość doszła, zostaje: lista jest prawdą."""
    from slack_sdk.errors import SlackApiError

    from openkamil.kanaly import slack_wpis, slack_zadania
    from openkamil.kanaly.slack_szukaj import _kim, link_do

    zespol, pyta = a["_pyta"].split(":", 2)[1:]
    cel = a["_cel"]
    k = Karta(zespol, cel["rozmowa"], "", z["osoba"], z["imie"], pyta, a["_en"], zadania_osob.nowy_token())
    termin = listy.date.fromisoformat(z["termin"][:10]) if z["termin"] else None
    zadanie = Zadanie(w.id, nr, w.nazwa, z["zadanie"], z["imie"], termin, zadania_osob.DO_ZROBIENIA, k)
    try:
        rozmowa, ts = slack_zadania.wyslij(zadanie, cel["watek"])
    except SlackApiError as e:
        if (kod := slack_wpis._kod(e)) in slack_wpis._NIEPEWNE:
            return "Slack nie potwierdził wiadomości, więc sprawdź, czy jest", True
        log.warning("zadanie: wiadomość nie wyszła: %s", kod)
        return slack_wpis._BLEDY.get(kod, f"Slack nie przyjął wiadomości (błąd: {kod})"), False
    except (OSError, TimeoutError):
        return "Slack nie potwierdził wiadomości, więc sprawdź, czy jest", True
    skrot_ = zadania_osob.skrot_karty(slack_zadania.karta(zadanie))
    client = _klient(zespol)
    try:
        link = link_do(_kim(client), rozmowa, {"ts": ts, **({"thread_ts": cel["watek"]} if cel["watek"] else {})})
    except Exception:  # noqa: BLE001  (bez linku zadanie działa tak samo)
        link = ""
    zadania_osob.zapamietaj(w.id, nr, replace(k, rozmowa=rozmowa, ts=ts, widac=skrot_), link)
    return link, True


def wykonaj(p: Praca, a: dict) -> str:
    from openkamil import tablica
    from openkamil.slack_kanaly_narzedzia import kanal, miejsce_karty, z_zespolu

    kto, cel, zadania, opis = a["_pyta"], a["_cel"], a["_zadania"], a["_lista"]
    zespol, pyta = kto.split(":", 2)[1:]
    miejsce_karty(p, a)
    z_zespolu(p, _klient(zespol), pyta)  # po karcie mogło minąć sporo czasu
    if cel["rozmowa"]:
        kanal(p, cel["rozmowa"], pyta)
    tam = Miejsce("slack", zespol, opis["rozmowa"], "")
    w = zadania_osob.znajdz_liste(p.gdzie, opis["zakres"], tam, opis["nazwa"])
    if opis["id"]:
        w = next((x for x in listy.moje(p.gdzie, p.miejsce) if x.id == opis["id"]), w)
        if w is None:
            raise BladPamieci(f"listy „{opis['nazwa']}” już nie ma, więc nic nie przydzieliłem. Zacznij od nowa")
    nowa = w is None
    if w is None:
        w = zadania_osob.zaloz_liste(p.gdzie, opis["zakres"], tam, opis["nazwa"], a["_en"])
    numery = zadania_osob.dopisz(
        w, kto, [{"zadanie": z["zadanie"], "osoba": z["imie"], "termin": z["termin"]} for z in zadania]
    )
    sa, nie, wycofane = [], [], []
    for nr, z in zip(numery, zadania, strict=True):
        co, zostaje = _wyslij(a, w, nr, z)
        opis_z = f"{z['imie'] or 'kto pierwszy weźmie'}: {skrot(z['zadanie'], 120)}"
        if zostaje:
            sa.append(f"- {nr}. {opis_z}{f' ({co})' if co else ''}")
        else:
            nie.append(f"- {opis_z}. {co}")
            wycofane.append(nr)
    if wycofane:
        zadania_osob.wycofaj(w.id, kto, wycofane)
    if not sa:
        if nowa:
            listy.usun(p.gdzie, w)
        raise BladPamieci("żadne zadanie nie wyszło, więc lista jest bez zmian:\n" + "\n".join(nie))
    tablica.po_zmianie_listy(w.id)
    gdzie = f"na {cel['nazwa']}" if cel["rozmowa"] else "w rozmowach prywatnych"
    wynik = [
        f"Przydzielone {gdzie}, wiadomości z przyciskami już tam są:",
        *sa,
        *(["Nie przydzielone:", *nie] if nie else []),
        f"Stan jest na liście „{w.nazwa}” i zmienia się po kliknięciu, po {STAN} i po zapisie na liście. "
        "Gdy ktoś skończy albo nie może, osoba, która zleca, dostanie wiadomość prywatną. Przypominanie o terminach "
        "to lista_przypominaj, widok całości na kanale to tablica_wystaw: zaproponuj je, jeśli mają sens.",
    ]
    return "\n".join(wynik)


# --- stan ---------------------------------------------------------------------------------------------------------
def _opis(z: Zadanie) -> str:
    termin = f", do {z.termin.isoformat()}" if z.termin else ""
    return f"- „{z.nazwa_listy}” nr {z.nr}: {skrot(z.tekst, 120)} ({z.imie or 'bez osoby'}{termin}, {STANY[z.stan]})"


def _ktore(p: Praca, a: dict, osoba: str) -> Zadanie:
    wszystkie = zadania_osob.widoczne(p.gdzie, p.miejsce, osoba)
    if lista := str(a.get("lista") or "").strip():
        wszystkie = [z for z in wszystkie if listy.seria.klucz(z.nazwa_listy) == listy.seria.klucz(lista)]
    szukane = str(a.get("zadanie") or "").strip()
    if szukane.lstrip("#").isdigit():
        pasuje = [z for z in wszystkie if z.nr == int(szukane.lstrip("#"))]
    else:
        slowa = bez_ogonkow(szukane).split()
        pasuje = [z for z in wszystkie if slowa and all(s in bez_ogonkow(z.tekst) for s in slowa)]
    if len(pasuje) > 1:  # ta sama nazwa: najpierw jeszcze otwarte, potem zadania tej osoby
        for zawez in (lambda z: z.stan in (0, 1), lambda z: z.karta.osoba == osoba):
            pasuje = [z for z in pasuje if zawez(z)] or pasuje
    if len(pasuje) == 1:
        return pasuje[0]
    co = "pasuje kilka zadań, podaj numer i listę" if pasuje else "nie widać tu takiego zadania"
    lista_z = pasuje or [z for z in wszystkie if z.stan in (0, 1)]
    raise BladPamieci(
        f"{co}:\n" + "\n".join(map(_opis, lista_z[:20]))
        if lista_z
        else f"{co}. Zadania z kanału zamkniętego zmienia się na nim, a prywatne w rozmowie prywatnej. Zwykły wiersz "
        "listy zmienia lista_zapisz"
    )


def stan(p: Praca, a: dict) -> str:
    from openkamil import tablica
    from openkamil.kanaly import slack_zadania
    from openkamil.slack_kanaly_narzedzia import z_zespolu

    kto = _pyta(p)
    osoba = kto.split(":", 2)[-1]
    z_zespolu(p, _klient(p.miejsce.zespol), osoba)
    chciany = bez_ogonkow(str(a.get("stan") or "")).strip()
    nowy = next((i for i, s in enumerate(STANY) if bez_ogonkow(s) == chciany), None)
    if nowy is None:
        raise BladPamieci(f"stan: jeden z: {', '.join(STANY)}")
    z = _ktore(p, a, osoba)
    if not zadania_osob.zmien(z, nowy, kto):
        return f"Bez zmian, tak już jest: {_opis(z).lstrip('- ')}."
    slack_zadania.odswiez(z.lista, z.nr)
    tablica.po_zmianie_listy(z.lista)
    if (teraz := zadania_osob.jedno(z.lista, z.nr)) is None:
        return "Stan zmieniony na liście."
    slack_zadania.powiadom(teraz, osoba)
    wie = nowy in (zadania_osob.ZROBIONE, zadania_osob.NIE_DA) and z.karta.zlecil not in ("", osoba)
    return f"Zmienione na liście i pod wiadomością: {_opis(teraz).lstrip('- ')}." + (
        " Osoba, która to zleciła, dostała o tym wiadomość prywatną." if wie else ""
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    parametry: dict[str, Any] = {
        "zadania": (_ZADANIA, True, "każde osobno, z jedną osobą"),
        "kanal": (
            "string",
            False,
            "„tutaj” (domyślnie; w rozmowie prywatnej: prywatnie do każdej osoby), „#kanał” albo „prywatnie”",
        ),
        "lista": ("string", False, "nazwa listy, na której mają stanąć; puste: osobna lista tego kanału"),
    }
    return [
        Narzedzie(
            PRZYDZIEL,
            "Przydziela zadania ludziom ze Slacka: każda osoba dostaje wiadomość z przyciskami Biorę, Zrobione i Nie "
            "mogę, a wszystkie zadania z osobą, terminem i stanem są na liście. Do pracy, którą ma zrobić człowiek, "
            "np. po spotkaniu albo z projektu. Samą wiadomość wysyła slack_napisz, a pytanie do wielu osób "
            "zbierz_odpowiedzi.",
            parametry,
            wykonaj,
            podglad=podglad,
            skutek=_skutek,
            wraca=False,
            kanal="slack",
            skrot="Przydziela ludziom zadania w Slacku: wiadomość z przyciskami, termin i stan na liście.",
        ),
        Narzedzie(
            STAN,
            "Zmienia stan przydzielonego zadania, gdy ktoś mówi o nim w rozmowie („oferta wysłana”, „nie dam rady”). "
            "Poprawia listę i wiadomość z przyciskami. Inna osoba do zadania: oznacz je jako „nie da się” i przydziel "
            f"od nowa ({PRZYDZIEL}).",
            {
                "zadanie": ("string", True, "numer albo słowa z treści zadania"),
                "stan": ("string", True, "do zrobienia | w toku | zrobione | nie da się"),
                "lista": ("string", False, "nazwa listy, gdy zadań o tym numerze jest kilka"),
            },
            stan,
            w_katalogu=True,
            skutek=zgody.BEZ_RYZYKA,
            kanal="slack",
        ),
    ]
