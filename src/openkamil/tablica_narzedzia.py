"""Narzędzia Kamila do żywej tablicy (`tablica.py`): jedno wystawia albo zmienia (zawsze kartą), dwa pokazują i kończą.

Kto zobaczy listę, sprawdza kod na danych Slacka, zanim powstanie karta. Na karcie widać, co stanie na kanale teraz i co
będzie się na nim pojawiać samo."""

from __future__ import annotations

from typing import TYPE_CHECKING

from openkamil import listy, nowosci, tablica, ustalenia, zgody
from openkamil.db.modele import Tablica
from openkamil.jezyk_okna import dwa, polacz
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import Podglad
from openkamil.tablica import Uklad
from openkamil.zbieranie_narzedzia import _data, _dokad, _klient, _pyta
from openkamil.zbieranie_slowa import skrot

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

WYSTAW, STAN, ZAMKNIJ = "tablica_wystaw", "tablica_stan", "tablica_zamknij"
BEZ = {"bez", "nie", "none", "-"}
MAX_TYTUL = 150
PRZYKLADOW = 3


# --- co pokazać ---------------------------------------------------------------------------------------------------
def _nazwa(a: dict, pole: str) -> str:
    return " ".join(str(a.get(pole) or "").split())


def _jedyna(ks: list[listy.Kolumna], typ: str) -> str:
    takie = [k.nazwa for k in ks if k.typ == typ]
    return takie[0] if len(takie) == 1 else ""


def _zrobione(w: listy.Widok, a: dict) -> tuple[str, str]:
    """(kolumna, wartość przy kolumnie do wyboru). Pusta kolumna: tablica jest zwykłą tabelą."""
    nazwa = _nazwa(a, "zrobione")
    if nazwa.casefold() in BEZ:
        return "", ""
    if not nazwa:
        return _jedyna(list(w.kolumny), "tak_nie"), ""
    k = listy._kolumna(w.kolumny, nazwa)
    if k.typ == "tak_nie":
        return k.nazwa, ""
    if k.typ != "wybor":
        raise BladPamieci(
            f"zrobione: „{k.nazwa}” to nie jest kolumna tak/nie ani do wyboru, więc nie da się jej odhaczać. Dodaj "
            "taką kolumnę (lista_zmien, dodaj_kolumny) albo podaj „bez”: wtedy stanie zwykła tabela"
        )
    gdy = _nazwa(a, "zrobione_gdy")
    if (opcja := next((o for o in k.opcje if o.casefold() == gdy.casefold()), None)) is None:
        raise BladPamieci(f"zrobione_gdy: podaj, która wartość „{k.nazwa}” znaczy zrobione: {', '.join(k.opcje)}")
    return k.nazwa, opcja


def _uklad(w: listy.Widok, a: dict) -> Uklad:
    podane = [listy._kolumna(w.kolumny, k) for k in a.get("kolumny") or [] if str(k).strip()]
    ks = list(dict.fromkeys(podane)) or list(w.kolumny)
    zrobione, gdy = _zrobione(w, a)
    osoba, termin = _nazwa(a, "osoba"), _nazwa(a, "termin")
    if osoba.casefold() in BEZ:
        osoba = ""
    elif osoba:
        osoba = listy._kolumna(w.kolumny, osoba).nazwa
    else:  # lista z ustaleń (ustalenia.py) ma stałe nazwy kolumn
        osoba = next(
            (n["kolumny"][1] for n in ustalenia.NAPISY.values() if n["kolumny"][1] in {k.nazwa for k in ks}), ""
        )
    if termin.casefold() in BEZ:
        termin = ""
    elif termin:
        k = listy._kolumna(w.kolumny, termin)
        if k.typ != "data":
            raise BladPamieci(
                f"termin: „{k.nazwa}” nie jest kolumną z datą. Zmień jej typ na data (lista_zmien, zmien_kolumny) "
                "albo podaj „bez”"
            )
        termin = k.nazwa
    elif zrobione:
        termin = _jedyna(ks, "data")
    nazwy = list(dict.fromkeys([*(k.nazwa for k in ks), *(x for x in (osoba, termin, zrobione) if x)]))
    if len(nazwy) > 20:  # noqa: PLR2004
        raise BladPamieci("kolumny: na tablicy mieści się 20. Wybierz te, które są potrzebne na kanale")
    if not [x for x in nazwy if x not in (osoba, termin, zrobione)]:
        raise BladPamieci("kolumny: dodaj tę, która mówi, o jaką pozycję chodzi, np. nazwę zadania")
    return Uklad(tuple(nazwy), zrobione, gdy, osoba, termin, (w.zakres, w.klucz))


# --- gdzie --------------------------------------------------------------------------------------------------------
def _gdzie(p: Praca, a: dict, pyta: str) -> tuple[str, str]:
    """(numer rozmowy, #nazwa albo puste, gdy prywatnie)"""
    from openkamil.kanaly.slack import rozmowa_prywatna

    cel = _dokad(p, str(a.get("kanal") or "tutaj"), pyta)
    if not cel["rozmowa"]:
        m = p.miejsce
        tu = m.rozmowa.startswith("D") and p.zlecajacy == f"{m.kanal}:{m.zespol}:{pyta}"
        return (m.rozmowa if tu else rozmowa_prywatna(_klient(m.zespol), pyta)), ""
    if cel["obcy"]:
        raise BladPamieci(
            f"na kanale {cel['nazwa']} są albo mogą być osoby spoza firmy, a listy są tylko dla zespołu. Wybierz "
            "kanał bez gości albo wystaw tablicę prywatnie (kanal: prywatnie)"
        )
    return cel["rozmowa"], cel["nazwa"]


def _na_kanale(p: Praca, pyta: str, zespol: str, rozmowa: str, nazwa: str) -> None:
    """Na kanał pisze tylko ten, kto na nim jest: przy karcie i jeszcze raz po kliknięciu, bo mógł w tym czasie wyjść."""
    from openkamil.kanaly.slack_szukaj import _czlonek

    if rozmowa.startswith("D"):
        return
    try:
        jest = _czlonek(_klient(zespol), rozmowa, pyta)
    except BladPamieci:
        raise
    except Exception as e:
        raise BladPamieci(f"nie mogę teraz sprawdzić, kto jest na kanale {nazwa}. Spróbuj za chwilę") from e
    if not jest:
        raise BladPamieci(
            f"osoba, która prosi, nie jest na kanale {nazwa}, więc nie wystawi tam tablicy ani jej nie zmieni. Niech "
            f"najpierw do niego dołączy. Zakończyć własną tablicę może i bez tego ({ZAMKNIJ})"
        )


def _sprawdz_zakres(w: listy.Widok, m: Miejsce, prywatnie: bool) -> None:
    if tablica.dla_kanalu(w.zakres, w.klucz, m) or (prywatnie and w.zakres == "osoba"):
        return
    if w.zakres == "osoba":
        raise BladPamieci(
            f"lista „{w.nazwa}” jest prywatna, a tablicę zobaczyłby cały kanał. Jeśli osoba sama napisze, że lista ma "
            "być dla zespołu, udostępnij ją (lista_zmien, dla_zespolu) i wystaw jeszcze raz. Inaczej wystaw ją "
            "prywatnie (kanal: prywatnie)"
        )
    raise BladPamieci(
        f"lista „{w.nazwa}” należy do jednej zamkniętej rozmowy, więc tablica z niej może stać tylko tam (kanal: "
        "tutaj, w tamtej rozmowie). Na inny kanał nadaje się lista dla zespołu (lista_zmien, dla_zespolu)"
    )


# --- karta --------------------------------------------------------------------------------------------------------
def podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.kanaly import slack_wpis
    from openkamil.rutyny.narzedzia_rutyn import _kanal, _strefa

    kto = _pyta(p)
    pyta = kto.split(":", 2)[-1]
    w = listy.znajdz(p.gdzie, p.miejsce, str(a.get("lista") or ""))
    stara = _wybrana(p, a["numer"]) if a.get("numer") is not None else None
    if stara is not None:
        if stara.lista != w.id:
            raise BladPamieci(f"tablica nr {stara.id} pokazuje inną listę. Dla tej wystaw nową, bez pola numer")
        rozmowa, nazwa = stara.rozmowa, _nazwa_miejsca(stara)
        _na_kanale(p, pyta, stara.zespol, rozmowa, nazwa)
    else:
        rozmowa, nazwa = _gdzie(p, a, pyta)
    m = Miejsce("slack", p.miejsce.zespol, rozmowa, "")
    _sprawdz_zakres(w, m, rozmowa.startswith("D"))
    if stara is None:
        _bez_drugiej(w.id, w.nazwa, m)
    u = _uklad(w, a)
    tytul = " ".join(slack_wpis.tekst_wpisu(_nazwa(a, "tytul") or w.nazwa).split())
    wstep = slack_wpis.tekst_wpisu(str(a["wstep"])) if str(a.get("wstep") or "").strip() else ""
    if len(tytul) > MAX_TYTUL or len(wstep) > tablica.MAX_WSTEP:
        raise BladPamieci(f"tytul: najwyżej {MAX_TYTUL} znaków, wstep: najwyżej {tablica.MAX_WSTEP}")
    strefa = stara.strefa if stara else _strefa(_kanal(p.miejsce.kanal), pyta)
    o = tablica.podejrzyj(w.id, u, strefa, p.en)
    a.clear()  # po kliknięciu liczy się tylko to, co ustalił kod i co widać na karcie
    a.update(
        lista=w.nazwa,
        tytul=tytul,
        wstep=wstep,
        _lista=w.id,
        _uklad=u.json(),
        _pyta=kto,
        _zespol=m.zespol,
        _rozmowa=rozmowa,
        _nazwa=nazwa,
        _strefa=strefa,
        _en=p.en,
        _numer=stara.id if stara else None,
    )

    def czysty(t: str) -> str:
        return slack_wpis.czytelny(p.kto, t)

    linie = [dwa("Tytuł: {}", czysty(tytul))]
    if wstep:
        linie.append(dwa("Wstęp: {}", czysty(wstep)))
    linie.append(dwa("Dane z listy: {}", w.nazwa))
    linie.append(dwa("Kolumny, które będzie widać: {}", ", ".join(u.kolumny)))
    if o.odhaczanie:
        linie.append(dwa("Do zrobienia: {}, zrobione: {}", len(o.otwarte), len(o.zrobione)))
        co = u.zrobione + (f": {u.zrobione_gdy}" if u.zrobione_gdy else "")
        linie.append(dwa("Odhaczać może każda osoba z firmy na tym kanale. Zmienia to na liście: {}", co))
    else:
        linie.append(dwa("Pozycji: {}, bez odhaczania", len(o.pozycje)))
    if o.termin:
        linie.append(dwa("Termin: {}", u.termin))
    if przyklady := [skrot(" ".join(czysty(x.tekst).split()), 80) for x in (o.otwarte or o.pozycje)[:PRZYKLADOW]]:
        linie.append(dwa("Teraz zobaczą na przykład: {}", "; ".join(x for x in przyklady if x)))
    zasady = dwa(
        "To jedna wiadomość, którą Kamil poprawia, gdy zmieni się lista. Nowe i zmienione pozycje w tych kolumnach "
        "pokażą się same, bez pytania Cię za każdym razem. Inne kolumny, tytuł albo kanał to nowa zgoda. Gdy "
        "tablica przestanie się odświeżać, Kamil napisze Ci prywatnie."
    )
    pytanie = "Zmienić tę tablicę?" if stara else "Wystawić żywą tablicę?"
    return Podglad(pytanie, polacz(polacz(*linie, sep="\n"), zasady, sep="\n\n"), dokad=nazwa or None)


def _skutek(p: Praca, a: dict) -> zgody.Skutek:
    """Tablica tutaj, prywatna albo już stojąca to zwykły krok. Na innym kanale zobaczą ją nowi ludzie."""
    if a["_numer"] or a["_rozmowa"] == p.miejsce.rozmowa or a["_rozmowa"].startswith("D"):
        return zgody.BEZ_RYZYKA
    return zgody.do_ludzi((a["_nazwa"], a["_nazwa"].lstrip("#")))


def _bez_drugiej(lista: int, nazwa: str, m: Miejsce) -> None:
    w_tym_miejscu = (Tablica.zespol == m.zespol, Tablica.rozmowa == m.rozmowa, Tablica.lista == lista)
    if jest := tablica.zywe(*w_tym_miejscu):
        raise BladPamieci(
            f"lista „{nazwa}” ma już tam żywą tablicę (nr {jest[0].id}) i odświeża się ona sama. Żeby zmienić tytuł "
            f"albo kolumny, podaj numer: {jest[0].id}. Żeby postawić ją niżej na kanale, najpierw ją zakończ "
            f"({ZAMKNIJ})"
        )


def wykonaj(p: Praca, a: dict) -> str:
    from openkamil.kanaly import slack_tablica

    m, u = Miejsce("slack", a["_zespol"], a["_rozmowa"], ""), Uklad.z_json(a["_uklad"])
    pola = {"tytul": a["tytul"], "wstep": a["wstep"], "uklad": u}
    gdzie = a["_nazwa"] or "w rozmowie prywatnej"
    _na_kanale(p, a["_pyta"].split(":", 2)[-1], m.zespol, m.rozmowa, gdzie)
    if a["_numer"]:
        if tablica.zmien(a["_numer"], kto=a["_pyta"], **pola):
            return f"Tablica nr {a['_numer']} zmieniona: {gdzie}."
        return f"Zmiana tablicy nr {a['_numer']} zapisana. Slack teraz nie odpowiada, więc pokaże się za kilka minut."
    _bez_drugiej(a["_lista"], a["lista"], m)
    t = tablica.wystaw(miejsce=m, kto=a["_pyta"], lista=a["_lista"], en=bool(a["_en"]), strefa=a["_strefa"], **pola)
    if t.stan != tablica.ZYWA:
        return (
            f"Slack nie potwierdził, czy tablica nr {t.id} doszła. Za kilka minut to sprawdzę i jeśli jej nie ma, "
            "wystawię ją. Nie trzeba prosić drugi raz."
        )
    adres = slack_tablica.link(t)
    wynik = f"Tablica nr {t.id} stoi: {gdzie}." + (f" Link: {adres}" if adres else "")
    if t.rozmowa.startswith("D"):
        return wynik
    return f"{wynik} Żeby nie uciekła w górę, przypnij ją: menu wiadomości (trzy kropki), Przypnij do kanału."


# --- stan i koniec ------------------------------------------------------------------------------------------------
def _nazwa_miejsca(t: Tablica) -> str:
    from openkamil.kanaly import slack_wpis

    return "" if t.rozmowa.startswith("D") else slack_wpis.czytelny(t.kto, f"<#{t.rozmowa}>")


def _swoje(p: Praca) -> list[Tablica]:
    """Tablice, którymi ta osoba rządzi: zamówione przez nią, a dla właściciela komputera także cudze, ale tylko z
    kanałów, na których sam jest. Prywatna tablica i zamknięty kanał innych osób nie są jego."""
    from openkamil import pamiec_md
    from openkamil.kanaly.slack_szukaj import jest_na_kanale

    kto = _pyta(p)
    wszystkie = tablica.wszystkie(Tablica.kanal == "slack", Tablica.zespol == p.miejsce.zespol)
    if kto not in {x.osoba for x in pamiec_md.wlasciciel()}:
        return [t for t in wszystkie if t.kto == kto]
    cudze = {t.rozmowa for t in wszystkie if t.kto != kto and not t.rozmowa.startswith("D")}
    client = _klient(p.miejsce.zespol) if cudze else None
    jego = {r for r in cudze if jest_na_kanale(client, r, kto.split(":", 2)[-1])}
    return [t for t in wszystkie if t.kto == kto or t.rozmowa in jego]


def _wybrana(p: Praca, numer: object) -> Tablica:
    zywe = [t for t in _swoje(p) if t.stan != tablica.ZAMKNIETA]
    if numer is None:
        tu = [t for t in zywe if t.rozmowa == p.miejsce.rozmowa]
        if len(tu or zywe) == 1:
            return (tu or zywe)[0]
        if not zywe:
            raise BladPamieci("ta osoba nie ma żywej tablicy. Nową wystawia tablica_wystaw")
        raise BladPamieci(f"podaj numer tablicy; pokaże je {STAN}")
    if (t := next((t for t in zywe if t.id == int(numer)), None)) is not None:  # type: ignore[call-overload]
        return t
    if any(t.id == int(numer) for t in tablica.zywe(Tablica.rozmowa == p.miejsce.rozmowa)):  # type: ignore[call-overload]
        raise BladPamieci(
            f"tablicę nr {numer} zamówiła inna osoba, więc zmienia ją i kończy ona albo właściciel Kamila. Odhaczać i "
            "zmieniać samą listę można bez tego"
        )
    raise BladPamieci(f"nie ma żywej tablicy nr {numer}; pokaże je {STAN}")


def _linia(t: Tablica, listy_: dict[int, str]) -> str:
    from openkamil.kanaly import slack_tablica

    gdzie = _nazwa_miejsca(t) or "prywatnie"
    if t.stan == tablica.ZAMKNIETA:
        stan = f"nie odświeża się: {tablica.POWODY.get(t.powod, t.powod)}"
        if tablica.czeka_na_dopisek(t):
            stan += "; na kanale jeszcze tego nie widać, program ponawia sam"
    elif t.stan == tablica.WYSYLA:
        stan = "Slack nie potwierdził jeszcze, czy doszła; program to sprawdza"
    else:
        stan = f"żywa, odświeżona {_data(tablica._utc(t.odswiezono), t.strefa)}" if t.odswiezono else "żywa"
        if t.bledy:
            stan += f"; ostatnie próby odświeżenia nieudane: {t.bledy}, program ponawia sam"
        if adres := slack_tablica.link(t):
            stan += f", {adres}"
    lista = f"lista „{listy_[t.lista]}”" if t.lista in listy_ else "lista, której tu nie widać"
    stoi = nowosci.przerwa("tablica") if t.stan == tablica.ZYWA else ""
    return f"- nr {t.id}: „{t.tytul}”, {gdzie}, {lista}; {stan}{'.' if stoi else ''}{stoi}"


def stan(p: Praca, a: dict) -> str:
    from openkamil.rutyny.narzedzia_rutyn import _moja_prywatna

    m = p.miejsce
    tablice = tablica.wszystkie(Tablica.kanal == "slack", Tablica.zespol == m.zespol, Tablica.rozmowa == m.rozmowa)
    if _moja_prywatna(p, m):
        tablice += [t for t in _swoje(p) if t.id not in {x.id for x in tablice}]
    if not tablice:
        return f"Nie ma tu żadnej tablicy. Nową, z dowolnej listy, wystawia {WYSTAW}."
    nazwy = {x.id: x.nazwa for x in listy.moje(p.gdzie, m)}
    zywe = [t for t in tablice if t.stan != tablica.ZAMKNIETA]
    return "\n".join(["Tablice:", *(_linia(t, nazwy) for t in [*zywe, *(t for t in tablice if t not in zywe)][:20])])


def zamknij(p: Praca, a: dict) -> str:
    t = _wybrana(p, a.get("numer"))
    tablica.zamknij(t.id)
    if (po := tablica.jedna(t.id)) is not None and tablica.czeka_na_dopisek(po):
        return (
            f"Tablica nr {t.id} („{t.tytul}”) nie będzie już odświeżana, a lista jest bez zmian. Slack teraz nie "
            "odpowiada, więc na kanale jeszcze tego nie widać. Dopisek pojawi się sam, gdy wróci połączenie. Nie trzeba "
            "prosić drugi raz."
        )
    return (
        f"Tablica nr {t.id} („{t.tytul}”) nie będzie już odświeżana. Na kanale został jej ostatni stan z dopiskiem, a "
        "lista jest bez zmian."
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import LISTA_TEKSTOW, Narzedzie

    return [
        Narzedzie(
            WYSTAW,
            "Wystawia na kanale Slacka żywą tablicę: jedną wiadomość z listą, którą prowadzisz (lista_zaloz), która "
            "sama się odświeża. Status projektu, zadania zespołu, wyniki tygodnia. Zadania ludzie odhaczają kliknięciem. "
            "Potem zmieniasz już tylko listę, bez nowych wiadomości. Z numerem zmienia wygląd stojącej tablicy.",
            {
                "lista": ("string", True, "nazwa listy z danymi; nie ma jej jeszcze: najpierw lista_zaloz"),
                "kanal": ("string", False, "„tutaj” (domyślnie), „#kanał” albo „prywatnie”"),
                "tytul": ("string", False, "nagłówek tablicy; brak: nazwa listy"),
                "wstep": ("string", False, "jedno, dwa zdania pod tytułem, stałe"),
                "kolumny": (LISTA_TEKSTOW, False, "które kolumny widać, w tej kolejności; brak: wszystkie"),
                "zrobione": (
                    "string",
                    False,
                    "kolumna do odhaczania (tak/nie albo do wyboru); brak: jedyna tak/nie; „bez”: zwykła tabela",
                ),
                "zrobione_gdy": ("string", False, "przy kolumnie do wyboru: wartość, która znaczy zrobione"),
                "osoba": ("string", False, "kolumna z osobą odpowiedzialną"),
                "termin": (
                    "string",
                    False,
                    "kolumna z datą, do kiedy; brak: jedyna kolumna z datą; „bez”: bez terminów",
                ),
                "numer": ("integer", False, "tylko przy zmianie tytułu, wstępu albo kolumn stojącej tablicy"),
            },
            wykonaj,
            podglad=podglad,
            skutek=_skutek,
            wraca=False,
            kanal="slack",
            skrot="Żywa tablica na kanale Slacka: jedna wiadomość z listą, sama się odświeża, zadania odhacza się kliknięciem.",
            nowosc="tablica",
        ),
        Narzedzie(
            STAN,
            "Żywe tablice w tej rozmowie, a prywatnie wszystkie tej osoby: gdzie stoją, kiedy odświeżone i czemu któraś "
            "przestała.",
            {},
            stan,
            w_katalogu=True,
            czyta=True,
            kanal="slack",
        ),
        Narzedzie(
            ZAMKNIJ,
            "Kończy odświeżanie żywej tablicy. Tylko gdy osoba o to prosi. Lista zostaje.",
            {"numer": ("integer", False, "numer tablicy; potrzebny, gdy jest ich kilka")},
            zamknij,
            w_katalogu=True,
            zapisuje=True,
            kanal="slack",
        ),
    ]
