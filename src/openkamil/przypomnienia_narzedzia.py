"""Narzędzie Kamila do pilnowania terminów z listy (`przypomnienia_listy.py`): zakłada je zawsze kartą zgody.

Kto jest kim na liście, ustala tu kod na danych Slacka. Na karcie widać każdą osobę, która będzie dostawać wiadomości,
i to, czyje zadania zobaczy tylko ten, kto o przypominanie prosi."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from openkamil import listy, rutyny, tablica, zgody
from openkamil import przypomnienia_listy as pl
from openkamil.jezyk_okna import dwa, polacz, wersja
from openkamil.pamiec import BladPamieci
from openkamil.przypomnienia_listy import Osoba, Zgoda
from openkamil.rutyny import nieuzyte, poczatek
from openkamil.rutyny.pora import CO_MINUT, Pora, rozpoznaj, strefa_tz
from openkamil.szkice import Podglad
from openkamil.tablica import Koniec, Obraz, Uklad
from openkamil.tablica_narzedzia import _uklad
from openkamil.zbieranie_narzedzia import _data, _klient, _konto, _po_angielsku, _pyta

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

PRZYPOMINAJ = "lista_przypominaj"
KIEDY = "w dni robocze o 9"
MAX_OSOB, MAX_DNI = 30, 14
POMIN = {"pomiń", "pomin", "nikt", "skip"}


# --- kto jest kim -------------------------------------------------------------------------------------------------
@dataclass
class _Ludzie:
    """Osoby z listy rozpoznane w Slacku. `nie`: osoby, do których nie wolno pisać, z powodem."""

    osoby: dict[str, tuple[str, set[str]]] = field(default_factory=dict)  # id -> (imię, zapisy na liście)
    pomin: set[str] = field(default_factory=set)
    nie: dict[str, str] = field(default_factory=dict)  # imię -> powód


def _numer(client: Any, kto: str, x: str) -> str:
    from openkamil.kanaly import slack_wpis

    if m := slack_wpis._OSOBA_LINK.match(x):
        return m.group(1)
    if slack_wpis._ID.match(x) and x[0] in "UW":
        return x
    if slack_wpis._lista_ludzi(client) is None:
        raise BladPamieci(
            "Slack nie pokazuje mi teraz spisu osób. Niech ten, kto prosi, oznaczy tę osobę w wiadomości (@)"
        )
    id_ = slack_wpis.osoba_po_imieniu(kto, x if x.startswith("@") else f"@{x}")
    if id_ is None:
        raise BladPamieci(f"nie wiem, kto to „{x}”")
    return id_


def _kto_to(a: dict) -> dict[str, str]:
    """„Ania = @Anna Nowak” z pola kto_to: imię z listy -> osoba w Slacku albo „pomiń”."""
    wynik = {}
    for x in a.get("kto_to") or []:
        lewa, znak, prawa = str(x).partition("=")
        if not (znak and lewa.strip() and prawa.strip()):
            raise BladPamieci("kto_to: każda pozycja to „imię z listy = @Imię Nazwisko” albo „imię z listy = pomiń”")
        wynik[pl.nazwa(lewa)] = " ".join(prawa.split())
    return wynik


def _zapisy(client: Any, u: dict) -> set[str]:
    """Jak tę osobę można zapisać na liście. Samo imię tylko wtedy, gdy nikt inny w Slacku takiego nie ma."""
    from openkamil.kanaly import slack_wpis

    def pierwsze(o: dict) -> set[str]:
        return {pl.nazwa(n).split()[0] for n in slack_wpis._imiona(o) if pl.nazwa(n)}

    inni = [o for o in slack_wpis._lista_ludzi(client) or [] if o["id"] != u.get("id")]
    zajete = {x for o in inni for x in pierwsze(o) | {pl.nazwa(n) for n in slack_wpis._imiona(o)}}
    return ({pl.nazwa(n) for n in slack_wpis._imiona(u)} | pierwsze(u)) - zajete - {""}


def _rozpoznaj(p: Praca, kto: str, a: dict, na_liscie: list[str], komu: list[str], dostep: tuple[str, str]) -> _Ludzie:
    from openkamil.kanaly import slack_przypomnienia, slack_wpis

    client, wynik, bledy = _klient(p.miejsce.zespol), _Ludzie(), []
    jawne = _kto_to(a)
    wybrani: dict[str, set[str]] = {}
    for x in komu:
        wybrani.setdefault(_numer(client, kto, x), set()).add(pl.nazwa(x))
    znalezieni = {k: set(v) for k, v in wybrani.items()}
    imiona = {pl.nazwa(n).split()[0] for i in wybrani for n in slack_wpis._imiona(_konto(client, i))}
    for x in na_liscie:
        kim = jawne.get(pl.nazwa(x), x)
        if kim.casefold() in POMIN:
            wynik.pomin.add(pl.nazwa(x))
            continue
        try:
            id_ = _numer(client, kto, kim)
        except BladPamieci as e:
            # Gdy przypominamy tylko wybranym, nieznane imię obok nie przeszkadza, chyba że może chodzić o wybranego.
            if not wybrani or pl.nazwa(x).split()[0] in imiona:
                bledy.append(f"- „{x}”: {e}")
            continue
        if not wybrani or id_ in wybrani:
            znalezieni.setdefault(id_, set()).add(pl.nazwa(x))
    if bledy:
        raise BladPamieci(
            "nie wiem, kto to na tej liście:\n" + "\n".join(bledy) + "\nPodaj to w polu kto_to, np. „Ania = @Anna "
            "Nowak” albo „Ania = <@U…>”. Gdy to nie jest osoba ze Slacka, daj „Ania = pomiń”: jej zadania zobaczy tylko ten, kto prosi"
        )
    for id_, nazwy in znalezieni.items():
        u = _konto(client, id_)
        imie = (slack_wpis._imiona(u) or [id_])[0]
        try:
            powod = slack_przypomnienia.konto(p.miejsce.zespol, id_) or slack_przypomnienia.w_rozmowie(dostep, id_)
        except Exception as e:
            raise BladPamieci(f"nie mogę teraz sprawdzić w Slacku osoby {imie}. Spróbuj za chwilę") from e
        nazwy |= _zapisy(client, u)
        if powod:
            wynik.nie[imie] = powod
            wynik.pomin |= nazwy
        else:
            wynik.osoby[id_] = (imie, nazwy)
    return wynik


# --- karta --------------------------------------------------------------------------------------------------------
def _pora(kiedy: str, teraz: datetime, strefa: str) -> Pora:
    pora = rozpoznaj(kiedy)
    if pora is None:
        raise BladPamieci(
            "kiedy: podaj stałą porę, np. „w dni robocze o 9” albo „w poniedziałki o 8”. Jednorazowe przypomnienie "
            "ustawia przypomnienie_ustaw"
        )
    if pora.rodzaj == CO_MINUT:
        raise BladPamieci("kiedy: najczęściej raz dziennie, np. „w dni robocze o 9”. Częściej ludziom nie przypominam")
    if o_reszcie := nieuzyte.odmowa(kiedy, pora, "dwa osobne przypomnienia"):
        raise BladPamieci(o_reszcie)
    if (pora := poczatek.z_poczatkiem(pora, kiedy, teraz.astimezone(strefa_tz(strefa)).date())) is None:
        raise BladPamieci(poczatek.BEZ_DATY)
    return pora.zakotwiczona(teraz, strefa)


def _wyglad(w: listy.Widok, a: dict) -> Uklad:
    u = _uklad(w, a)
    brak = []
    if not u.zrobione:
        brak.append("kolumny do odhaczania (tak/nie), np. „Zrobione”; gdy jest ich kilka, podaj pole zrobione")
    if not u.termin:
        brak.append("kolumny z datą, np. „Do kiedy”; gdy jest ich kilka, podaj pole termin")
    if brak:
        raise BladPamieci(
            f"na liście „{w.nazwa}” nie mam: " + " oraz ".join(brak) + ". Brakującą dodasz przez lista_zmien "
            "(dodaj_kolumny), a daty wpiszesz przez lista_zapisz"
        )
    return u


def _teksty(a: dict, pole: str) -> list[str]:
    return [" ".join(str(x).split()) for x in a.get(pole) or [] if str(x).strip()]


def _na_liscie(o: Obraz) -> list[str]:
    """Imiona z niezrobionych zadań, każde raz."""
    return list(dict.fromkeys(x for p in o.otwarte for x in pl.imiona(p.osoba)))


def _ile(o: Obraz, osoby: Iterable[Osoba]) -> dict[str, int]:
    osoby = list(osoby)
    czyje = [pl.czyje(p, osoby)[0] for p in o.otwarte if p.termin]
    return {x.id: sum(x in c for c in czyje) for x in osoby}


def podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.rutyny.narzedzia_rutyn import _kanal, _strefa, bez_daty_konca

    kto = _pyta(p)
    pyta = kto.split(":", 2)[-1]
    w = listy.znajdz(p.gdzie, p.miejsce, str(a.get("lista") or ""))
    u = _wyglad(w, a)
    dni = 1 if a.get("dni") is None else int(a["dni"])
    if not 0 <= dni <= MAX_DNI:
        raise BladPamieci(f"dni: od 0 (w dniu terminu) do {MAX_DNI}")
    strefa, teraz = _strefa(_kanal(p.miejsce.kanal), pyta), rutyny._teraz()
    kiedy = str(a.get("kiedy") or "").strip()
    kiedy, bez_konca = bez_daty_konca(p, kiedy, "Przypomnieniom z listy", domyslne=KIEDY)
    pora = _pora(kiedy, teraz, strefa)
    o = tablica.podejrzyj(w.id, u, strefa, p.en)
    komu = _teksty(a, "komu")
    wszystko = bool(a.get("wszystko_do_mnie")) or not (u.osoba or komu)
    if komu and (wszystko or not u.osoba):
        raise BladPamieci(
            "komu: działa z listą, która ma kolumnę z osobą (pole osoba), i bez wszystko_do_mnie. Dodaj kolumnę, np. "
            "„Kto” (lista_zmien), i wpisz w niej osoby albo zostaw samo wszystko_do_mnie: o całej liście przypomnę "
            "temu, kto prosi"
        )
    ludzie = _Ludzie()
    if not wszystko:
        ludzie = _rozpoznaj(p, kto, a, _na_liscie(o), komu, u.dostep)
        if not ludzie.osoby:
            powody = "; ".join(f"{k}: {v}" for k, v in ludzie.nie.items())
            raise BladPamieci(
                (f"do tych osób nie mogę pisać ({powody})" if powody else "przy zadaniach nie ma żadnej osoby")
                + ". Wpisz osoby na liście (lista_zapisz), podaj je w polu komu albo daj wszystko_do_mnie: o całej "
                "liście przypomnę wtedy tylko temu, kto prosi"
            )
        if len(ludzie.osoby) > MAX_OSOB:
            raise BladPamieci(
                f"na tej liście jest {len(ludzie.osoby)} osób, a przypominam najwyżej {MAX_OSOB}. Podaj komu"
            )
    z = Zgoda(
        lista=w.id,
        uklad=u,
        osoby=tuple(Osoba(i, imie, tuple(sorted(nazwy))) for i, (imie, nazwy) in ludzie.osoby.items()),
        dni=dni,
        pyta=pyta,
        tylko=bool(komu),
        wszystko=wszystko,
        pomin=tuple(sorted(ludzie.pomin)),
        en=p.en,
    )
    sa = bool(pl.moje("slack", p.miejsce.zespol, pyta, w.id))
    a.clear()  # po kliknięciu liczy się tylko to, co ustalił kod i co widać na karcie
    a.update(
        lista=w.nazwa,
        komu=[x.imie for x in z.osoby],
        _zgoda=z.json(),
        _pora=pora.json(),
        _strefa=strefa,
        _pyta=kto,
        _zespol=p.miejsce.zespol,
    )
    linie = [dwa("Lista: {}", w.nazwa), *_o_osobach(o, z, ludzie)]
    linie.append(
        dwa("Kiedy: {}, pierwszy raz {}", _po_angielsku(pora.opis()), _data(pora.nastepna(teraz, strefa), strefa))
    )
    if bez_konca:
        linie.append(dwa("Bez daty końca. Nie ustawiam: {}", bez_konca))
    od = {0: dwa("w dniu terminu"), 1: dwa("dzień przed terminem")}.get(dni) or dwa("{} dni przed terminem", dni)
    linie.append(dwa("O zadaniu przypominam: {}, a potem dalej, aż będzie odhaczone, najdłużej 14 dni po terminie", od))
    if bez := sum(x.termin is None for x in o.otwarte):
        linie.append(dwa("Zadania bez terminu, o których nie przypomnę: {}", bez))
    linie.append(dwa("W wiadomości będzie widać kolumny: {}", ", ".join(u.kolumny)))
    if w.zakres == "osoba" and any(x.id != pyta for x in z.osoby):
        linie.append(
            dwa(
                "Ta lista jest prywatna. Każda z tych osób zobaczy z niej tylko swoje zadania i będzie mogła je odhaczyć."
            )
        )
    if sa:
        linie.append(dwa("Zastąpi to Twoje dotychczasowe przypominanie z tej listy."))
    return Podglad(
        "Przypominać o zadaniach z tej listy?",
        polacz(polacz(*linie, sep="\n"), _zasady(z), sep="\n\n"),
        komu=", ".join(x.imie for x in z.osoby) or None,
    )


def _o_osobach(o: Obraz, z: Zgoda, ludzie: _Ludzie) -> list:
    if z.wszystko:
        return [
            dwa(
                "Przypominam tylko Tobie, o wszystkich zadaniach z terminem ({})",
                sum(p.termin is not None for p in o.otwarte),
            )
        ]
    ile = _ile(o, z.osoby)
    linie = [
        dwa("Komu, w nawiasie zadania z terminem: {}", ", ".join(f"{x.imie} ({ile[x.id]})" for x in z.osoby)),
    ]
    if ludzie.nie:
        nie = polacz(*(polacz(imie, " (", _po_angielsku(powod), ")") for imie, powod in ludzie.nie.items()), sep=", ")
        linie.append(dwa("Do tych osób nie napiszę: {}", nie))
    if z.tylko:
        linie.append(dwa("Zadania pozostałych osób pomijam."))
    else:
        bez = sum(not pl.czyje(p, z.osoby)[0] for p in o.otwarte if p.termin)
        linie.append(dwa("Zadania bez osoby albo osób, do których nie piszę, pokażę tylko Tobie (teraz: {})", bez))
    return linie


def _zasady(z: Zgoda):  # noqa: ANN202
    if all(x.id == z.pyta for x in z.osoby):
        return dwa(
            "Najwyżej jedna wiadomość dziennie. Gdy nic nie jest pilne, nie piszę. Nowe zadania z listy wchodzą same."
        )
    return dwa(
        "Każda osoba dostaje prywatnie najwyżej jedną wiadomość dziennie, tylko o swoich zadaniach i z informacją, że to "
        "na Twoją prośbę. Gdy nic nie jest pilne, nie piszę. Kto nie chce, wyłączy to u siebie, a ja Ci o tym powiem. "
        "Nowe zadania tych osób wchodzą same. Nowa osoba, inna pora albo inna lista to nowa zgoda."
    )


def _skutek(p: Praca, a: dict) -> zgody.Skutek:
    """Przypominanie samemu sobie to zwykły krok. Innych ludzi zlecenie ma nazwać: z imienia, razem albo listą."""
    z = Zgoda.z_warunku(a["_zgoda"])
    return (
        zgody.do_ludzi(*inni, takze=(str(a["lista"]),))
        if z and (inni := [zgody.imiona(x.imie, *x.nazwy) for x in z.osoby if x.id != z.pyta])
        else zgody.BEZ_RYZYKA
    )


def wykonaj(p: Praca, a: dict) -> str:
    from dataclasses import replace

    from openkamil.kanaly.slack import rozmowa_prywatna

    teraz, zespol, pora = rutyny._teraz(), a["_zespol"], Pora.z_json(a["_pora"])
    z = Zgoda.z_warunku(a["_zgoda"])
    try:
        if z is None:
            raise Koniec("zakres")
        tablica.podejrzyj(z.lista, z.uklad, a["_strefa"], z.en)
    except Koniec:
        raise BladPamieci(
            "Ta lista zniknęła albo zmieniła się od czasu karty, więc nic nie założyłem. Poproś jeszcze raz."
        ) from None
    stare = pl.moje("slack", zespol, z.pyta, z.lista)
    id_ = rutyny.zaloz(
        wlasciciel=z.pyta,
        gdzie=rutyny.Gdzie("slack", zespol, rozmowa_prywatna(_klient(zespol), z.pyta), True),
        tresc=wersja(dwa("Przypominam o zadaniach z listy „{}”", a["lista"]), z.en),
        nazwa=wersja(dwa("Terminy z listy: {}", a["lista"]), z.en),
        pora=pora,
        strefa=a["_strefa"],
        warunek=replace(z, start=int(teraz.timestamp())).json(),
        teraz=teraz,
    )
    for x in stare:
        rutyny.usun(x, a["_pyta"])
    return (
        f"Przypominanie z listy „{a['lista']}” ustawione (stałe zadanie nr {id_}, osoby: {len(z.osoby) or 1}). Pierwszy "
        f"raz {_data(pora.nastepna(teraz, a['_strefa']), a['_strefa'])}. Wstrzymuje się je i usuwa tak jak każde stałe "
        "zadanie." + (" Poprzednie przypominanie z tej listy jest usunięte." if stare else "")
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import LISTA_TEKSTOW, Narzedzie

    return [
        Narzedzie(
            PRZYPOMINAJ,
            "Pilnuje terminów z listy: o stałej porze każda osoba dostaje w Slacku prywatnie swoje niezrobione zadania, "
            "którym zbliża się termin, z polami do odhaczenia. Zlecone wprost ustawia od razu. Jedno przypomnienie dla "
            "samej osoby, bez listy, to przypomnienie_ustaw.",
            {
                "lista": ("string", True, "nazwa listy z zadaniami; nie ma jej jeszcze: najpierw lista_zaloz"),
                "kiedy": ("string", False, f"stała pora, np. „w poniedziałki o 8”; domyślnie „{KIEDY}”"),
                "dni": ("integer", False, f"ile dni przed terminem zacząć, 0 do {MAX_DNI}; domyślnie 1"),
                "komu": (
                    LISTA_TEKSTOW,
                    False,
                    "tylko te osoby, „@Imię Nazwisko” albo „@mnie”; brak: wszystkie z listy",
                ),
                "wszystko_do_mnie": ("boolean", False, "true: o całej liście przypominaj tylko temu, kto prosi"),
                "kto_to": (
                    LISTA_TEKSTOW,
                    False,
                    "gdy imię z listy jest niejasne: „Ania = @Anna Nowak”, „biuro = pomiń”",
                ),
                "osoba": ("string", False, "kolumna z osobą odpowiedzialną"),
                "termin": ("string", False, "kolumna z datą, do kiedy; brak: jedyna kolumna z datą"),
                "zrobione": ("string", False, "kolumna do odhaczania (tak/nie albo do wyboru); brak: jedyna tak/nie"),
                "zrobione_gdy": ("string", False, "przy kolumnie do wyboru: wartość, która znaczy zrobione"),
                "kolumny": (LISTA_TEKSTOW, False, "które kolumny widać w wiadomości; brak: wszystkie"),
            },
            wykonaj,
            podglad=podglad,
            skutek=_skutek,
            wraca=False,
            kanal="slack",
            skrot="Pilnuje terminów z listy: przypomina każdej osobie prywatnie o jej zadaniach, odhaczanie kliknięciem.",
            nowosc="przypomnienia",
        )
    ]
