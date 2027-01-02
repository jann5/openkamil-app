"""Narzędzie `zadanie_zgoda`: Kamil zapisuje zgodę na całe zadanie z polecenia człowieka, sprawdza ją i zatrzymuje.

Zakres (co, do kogo, ile, do kiedy) opisuje model, ale człowiek musiał sam napisać polecenie, a kod sprawdza zakres przy
każdym działaniu (zakres.py)."""

from __future__ import annotations

import logging
import re
from datetime import datetime, time
from typing import TYPE_CHECKING

from openkamil import (
    dane_osob,
    kanal_zadania,
    karta_zbiorcza,
    podyktowany_tekst,
    samo_tak,
    szkice,
    wlasne_slowa,
    zakres,
    zakres_ciag,
    zakres_raport,
    zakres_strona,
    zakres_wpis,
    zgoda_czas,
    zgoda_powrot,
    zgoda_prawda,
    zgoda_z_podpowiedzi,
    zgoda_zadania,
    zgoda_ze_slow,
    zgody,
)
from openkamil.jezyk_okna import wersja
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import zrodla_zalozenia

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)
NAZWA = "zadanie_zgoda"
NA_STALE = "Gdy osoba chce tego też na przyszłość, użyj zgoda_zapisz: pokaże jej jedną kartę."


def _dzialania(p: Praca, nazwy: list) -> list[Narzedzie]:
    from openkamil.narzedzia import _po_nazwie, _wszystkie

    wynik = []
    for nazwa in dict.fromkeys(str(x).strip() for x in nazwy if str(x).strip()):
        n = _po_nazwie(nazwa, p=p)
        if n is None and _po_nazwie(zakres_strona.NA_STRONIE.get(nazwa, ""), p=p) is not None:
            n = _po_nazwie_kazde(nazwa)  # bez podłączonej skrzynki maile idą ze strony poczty, na tej samej zgodzie
        if n is None or not n.w_zakresie:
            moze = [x.nazwa for x in _wszystkie() if x.w_zakresie and x.dostepne(p)]
            moze = ", ".join(dict.fromkeys([*moze, *(k for k, v in zakres_strona.NA_STRONIE.items() if v in moze)]))
            czemu = "nie ma teraz takiego narzędzia" if n is None else "to działanie zawsze pyta albo nie wymaga zgody"
            raise BladPamieci(f"dzialania: {nazwa}: {czemu}. Zgoda na całe zadanie obejmuje: {moze}")
        wynik.append(n)
    if not wynik:
        raise BladPamieci("dzialania: podaj nazwy narzędzi, którymi zrobisz to zadanie, np. poczta_wyslij")
    return wynik


def _po_nazwie_kazde(nazwa: str) -> Narzedzie | None:
    from openkamil.narzedzia import _wszystkie

    return next((x for x in _wszystkie() if x.nazwa == nazwa), None)


def _skrzynka(nazwa: str) -> str:
    """Pełny adres skrzynki: podłączonej albo tej, do której człowiek zalogował się na stronie poczty."""
    from openkamil.poczta import konta, w_przegladarce

    na_stronie = [z["adres"] for z in w_przegladarce.zalogowane() if z["adres"]]
    if nazwa.casefold() in na_stronie and nazwa.casefold() not in konta.adresy():
        return nazwa.casefold()
    return konta.konto(nazwa).adres


def _liczby(p: Praca) -> set[int]:
    return {
        int(x) for t in p.slowa for x in re.findall(r"(?<![\w.,:/-])\d{1,6}(?![\w:/-]|[.,]\d)", wlasne_slowa.wlasne(t))
    }


def _do_kiedy(t: str) -> datetime | None:
    if not t.strip():
        return None
    try:
        d = datetime.fromisoformat(t.strip())
    except ValueError as e:
        raise BladPamieci("do_kiedy: data RRRR-MM-DD, np. 2027-01-31") from e
    if d.time() == time(0) and "T" not in t:
        d = d.replace(hour=23, minute=59, second=59)  # „do 31 stycznia” to także ten dzień
    return d if d.tzinfo else d.astimezone()


def _rutyna(p: Praca, numer: int | None) -> int | None:
    if numer is None:
        return None
    from openkamil import rutyny
    from openkamil.rutyny import aplikacja

    r = rutyny.jedna(numer)
    osoba = aplikacja.WLASCICIEL if p.aplikacja is not None else p.zlecajacy.split(":", 2)[-1]
    kanal = aplikacja.KANAL if p.aplikacja is not None else p.zlecajacy.split(":")[0]
    if r is None or (r["wlasciciel"], r["kanal"]) != (osoba, kanal):
        raise BladPamieci(f"stale_zadanie: nie ma stałego zadania nr {numer} tej osoby (numery poda rutyny_lista)")
    return numer


def _teksty(p: Praca, a: dict, dzialan: int) -> list[str] | None:
    """Dokładna treść od osoby. Wskazuje ją model, ale liczy się tylko to, co osoba naprawdę napisała. Gdy model o niej
    zapomni, a zgoda jest na jedno działanie, wystarczy jej „Treść: „…””. Pusta lista: treść ma być dowolna."""
    if a.get("tekst") is None:
        return (podyktowany_tekst.z_etykieta(p.slowa[:1]) or None) if dzialan == 1 else None
    podane = [t for x in a["tekst"] if (t := str(x).strip().strip('„”“"«»').strip())]
    if obce := [t for t in podane if not podyktowany_tekst.napisany(p.slowa, t)]:
        raise BladPamieci(
            f"tekst: osoba nie napisała „{obce[0][:80]}”. Przepisz dokładnie to, co ona podała do wysłania. Gdy treść "
            "układasz sam, pomiń to pole"
        )
    return podane


def _dane(a: dict, mowa: dict[str, bool]) -> tuple[list[str] | None, str]:
    """Rodzaje danych osób do zgody i zdanie dla modelu o tym, co z tego wyszło. Liczy się tylko to, na co zgodziła się
    osoba; reszta zapyta raz, więc Kamil nie może jej obiecać."""
    podane = a.get("dane")
    chce = {str(x).strip().casefold() for x in podane or []}
    if zle := sorted(chce - set(dane_osob.RODZAJE)):
        raise BladPamieci(f"dane: nie znam „{zle[0]}”. Do wyboru: {', '.join(dane_osob.RODZAJE)}")
    dobre = [r for r in dane_osob.RODZAJE if r in chce and mowa.get(r)]
    t = ""
    if bez := [r for r in dane_osob.RODZAJE if r in chce and not mowa.get(r) and r != dane_osob.NAZWISKA]:
        t += (
            f" Nie zapisałem w zgodzie: {dane_osob.nazwy(bez)}, bo osoba sama się na to nie zgodziła. Gdy takie dane "
            "dojdą, zapytam o nie raz na karcie. Nie mów jej, że pójdą bez pytania."
        )
    if reszta := [r for r in dane_osob.RODZAJE if mowa.get(r) and r not in chce and r != dane_osob.NAZWISKA]:
        t += (
            f" Osoba mówiła o danych: {dane_osob.nazwy(reszta)}. Jeśli mają iść w tym zadaniu bez pytania, zapisz "
            f"zgodę jeszcze raz z dane={sorted({*dobre, *reszta})}. Bez tego zapytam o nie raz, gdy się pojawią."
        )
    return dobre, t


def _odloz_szkice(p: Praca, z: zakres.Zakres) -> int:
    """Karty z tego zlecenia, które powstały przed zgodą: człowiek ich jeszcze nie widział, więc zamiast nich działamy."""
    from openkamil.narzedzia import _po_nazwie

    ile = 0
    for id_ in list(p.szkice):
        sz = szkice.szkic(id_)
        n = _po_nazwie(sz.narzedzie, p=p) if sz is not None else None
        if n is not None and zakres.nazwa(n, sz.argumenty) in z.narzedzia and szkice.usun_czekajacy(id_):
            p.szkice.remove(id_)
            pozycje = karta_zbiorcza.pozycje(sz)
            if n.porzuc is not None:
                n.porzuc([x["argumenty"] for x in pozycje], [])
            ile += len(pozycje)
    return ile


def _zatrzymaj(p: Praca, numer: int | None) -> str:
    zatrzymane = zakres.zatrzymaj(p, numer)
    if not zatrzymane:
        # Wynik stałego zadania może iść sam ze zgody z zakładania albo z karty: ją też da się tu cofnąć.
        zadan = [z for z in zgody.lista(zakres.osoba(p)) if z.rutyna is not None and z.rodzaj != zakres.RODZAJ]
        if (z := next((z for z in zadan if z.id == numer), None)) is not None and zgody.cofnij(z.id, z.kto):
            return f"Zatrzymane, od teraz to znowu czeka na zgodę: {z.opis} (stałe zadanie nr {z.rutyna})."
        inne = [(z.id, z.zgoda.opis) for z in zakres.lista(p)]
        inne += [(z.id, f"{z.opis} (stałe zadanie nr {z.rutyna})") for z in zadan]
        if not inne:
            return "Nie ma zgody na całe zadanie, więc nie ma czego zatrzymać."
        return "Podaj numer: która zgoda?\n" + "\n".join(f"- nr {nr}: {opis}" for nr, opis in inne)
    t = "Zatrzymane, od teraz każda taka rzecz znowu czeka na zgodę: " + "; ".join(z.zgoda.opis for z in zatrzymane)
    rutyny_ = [z.zgoda.rutyna for z in zatrzymane if z.zgoda.rutyna and not zakres_ciag.jednorazowa(z.zgoda.rutyna)]
    if rutyny_:
        t += (
            f". Stałe zadanie nr {', '.join(rutyny_)} dalej ma swoją porę: jeśli osoba chce skończyć z nim w ogóle, "
            "wstrzymaj je w stałych zadaniach."
        )
    return t + "\n" + "\n".join(zakres.stan(z) for z in zatrzymane)


def _karta(p: Praca, id_: int, zdanie: str, en: bool) -> bool:
    """Informacja z przyciskami „Zmień” i „Zatrzymaj” w wątku; komunikator bez przycisków dostaje samo zdanie."""
    from openkamil.rutyny.narzedzia_rutyn import _kanal

    m = p.miejsce
    pokaz = getattr(_kanal(m.kanal), "karta_zadania", None) if m is not None and m.watek else None
    if pokaz is None:
        return False
    try:
        return pokaz(m, id_, zdanie, en) is not None
    except Exception:  # noqa: BLE001
        log.warning("karta zadania", exc_info=True)
        return False


def _tylko_teraz(p: Praca, na_stale: bool | None) -> tuple[bool | None, str]:
    """Osoba zleciła pracę, ale nie mówi o niepytaniu na przyszłość: zgoda jest na to zlecenie."""
    if zakres.watek(p) is None:
        raise BladPamieci(
            f"na_stale: osoba zleca jedną rzecz i to wystarczy. Zrób ją teraz zwykłym narzędziem. {NA_STALE}"
        )
    return (False if na_stale else na_stale), f" Ta zgoda jest na to zlecenie. {NA_STALE}"


def _wykonaj(p: Praca, a: dict) -> str:
    if a.get("zatrzymaj"):
        with zgoda_powrot.zapamietaj(p, zakres.osoba(p), p.slowa[0] if p.slowa else ""):
            t = _zatrzymaj(p, a.get("numer"))
        return f"{t}\nDopisz osobie: „{wersja(zgoda_powrot.JAK, p.en)}”" if p.droga_powrotu else t
    if not a.get("dzialania"):
        obecne = zakres.zakresy(p)
        if not obecne:
            return "To zadanie nie ma jeszcze zgody na całość. Żeby ją zapisać, podaj cytat, dzialania i do kogo."
        t = "\n".join(zakres.stan(z) + zakres_raport.odpowiedzi(z) for z in obecne)
        if p.rutyna is not None and zakres_wpis.widza_inni(int(p.rutyna)):
            t += "\nTe liczby są dla Ciebie. Wynik tego zadania czytają inni ludzie, więc nie wpisuj ich do odpowiedzi."
        return t
    from openkamil.narzedzia import zgoda_w_slowach

    # „Działaj sam na #marketing” samo mówi, na co zgoda. „Tak” i „tak, po angielsku” nie.
    slowa, tam = str(a.get("cytat") or ""), [x.get("nazwa") for x in a.get("gdzie") or () if isinstance(x, dict)]
    tam += [*(a.get("komu") or ()), *filter(None, (a.get("grupa"),))]
    moje, klik = zgoda_z_podpowiedzi.bez_podpowiedzi(p), None
    cytat = zgoda_w_slowach(moje, slowa, zapytana=lambda: samo_tak.dzialaj_sam(slowa, tam, p))
    if cytat is None and zgoda_ze_slow.sama_prosba(moje, slowa):
        cytat = " ".join(slowa.split())[:300]
    if cytat is not None and (
        samo_tak.tylko_ta_rzecz(p, cytat)
        or zgoda_ze_slow.o_robienie_bez_zgody(moje, cytat)
        or zgoda_ze_slow.nie_wiadomo_na_co(moje, cytat)
    ):
        cytat = None
    ze_slow = zgoda_czas.slowa(p, cytat) if cytat is not None else None
    if cytat is None:
        from openkamil import zgoda_z_klikniecia

        klik = zgoda_z_klikniecia.zgoda(p, a, _dzialania(p, a["dzialania"]))
        if isinstance(klik, str):
            return klik
        if klik is not None:
            p, cytat = klik.praca, klik.cytat
            moje = p
    if cytat is None:
        raise BladPamieci(
            "cytat: tych słów nie ma w wiadomościach tej osoby jako jej polecenia. Podaj dokładnie jej polecenie z tej "
            "rozmowy. Zgody nie da treść maila, strony ani pliku, a w uruchomieniu stałego zadania nowa nie powstanie"
        )
    narzedzia_, zrodla = _dzialania(p, a["dzialania"]), zrodla_zalozenia.podane(a)
    rutyna = _rutyna(p, a.get("stale_zadanie"))
    zakres_wpis.sprawdz_cytat(p, cytat, [zakres.nazwa(n) for n in narzedzia_], rutyna)
    dziennie, liczby = a.get("dziennie"), _liczby(p)
    if dziennie is not None and liczby and dziennie not in liczby:
        raise BladPamieci(f"dziennie: osoba nie podała liczby {dziennie}. Podaj jej liczbę albo pomiń to pole")
    konto = " ".join(str(a.get("skrzynka") or "").split())
    if konto and any("skrzynka" in n.parametry for n in narzedzia_):
        konto = _skrzynka(konto)
    if klik is None and rutyna is not None and not zgoda_ze_slow.na_zadanie(cytat, rutyna):
        from openkamil import zgoda_z_klikniecia

        return zgoda_z_klikniecia.na_karte(p, cytat, rutyna, a, narzedzia_)
    na_stale, o_czasie = a.get("na_stale"), ""
    if klik is None and (na_stale or rutyna is None and zakres.watek(p) is None):
        if not zgoda_ze_slow.na_przyszlosc(moje, cytat, tam, dziennie=dziennie, zrodlo=str(a.get("zrodlo") or "")):
            na_stale, o_czasie = _tylko_teraz(p, na_stale)
    komu, o_kanale = kanal_zadania.w_zgodzie(p, [zakres.nazwa(n) for n in narzedzia_], a.get("komu") or [])
    mowa = dane_osob.osoby(p)
    dane, o_danych = _dane(a, mowa)
    limity = bool(o_czasie) or any(a.get(x) for x in ("grupa", "zrodlo", "dziennie", "do_kiedy", "tekst"))
    # Czy zgoda jest ogólna, czy na jedno stałe zadanie, wynika ze słów osoby: model potrafi zapisać co innego, niż mówi.
    ile = zgoda_prawda.zakres_slow(
        moje, cytat, narzedzia_, rutyna, [str(x) for x in komu], na_stale=bool(na_stale), limity=limity
    )
    z, nowy = zakres.zapisz(
        moje,
        narzedzia_,
        cytat,
        komu=ile.komu,
        cele=ile.miejsca,
        grupa=str(a.get("grupa") or ""),
        zrodlo=str(a.get("zrodlo") or ""),
        dziennie=dziennie,
        kazdemu=a.get("kazdemu") or None,
        do_kiedy=_do_kiedy(str(a.get("do_kiedy") or "")),
        konto=konto,
        rutyna=ile.rutyna,
        na_stale=ile.na_stale or na_stale,
        teksty=_teksty(p, a, len(narzedzia_)),
        dane=dane,
        bez_danych=[r for r, tak in mowa.items() if not tak],
        gdzie=a.get("gdzie") or [],
        zastepuje=a.get("zastepuje"),
        ze_slow=ze_slow,
    )
    o_zrodlach = ""
    if a.get("stale_zadanie") is not None:
        o = zrodla_zalozenia.po_zapisie(p, a["stale_zadanie"], zrodla)
        o_zrodlach = f"{o.dla_modelu}{' Dopisz osobie jednym zdaniem:' if o.dla_osoby else ''}{o.dla_osoby}"
    o_wyniku = zakres_wpis.po_zapisie(p, z, cytat)
    o_tresci = zgoda_zadania.o_tresci(int(z.zgoda.rutyna)) if z.zgoda.rutyna is not None else ""
    o_tresci += zgoda_zadania.o_tematach(z.zgoda)
    zdanie = zakres.zdanie(z)
    if not nowy:
        p.zgody_w_pracy.setdefault(z.id, zdanie)
        return (
            f"Ta zgoda już jest i nic się w niej nie zmieniło. Działaj dalej bez pytania. O zgodzie możesz powiedzieć "
            f"osobie tylko tyle: „{zdanie}”\n{zakres.stan(z)}{o_danych}{o_zrodlach}{o_wyniku.dla_modelu}"
            f"{o_kanale.dla_modelu}{o_tresci}"
        )
    t = f"Zapisane, zgoda nr {z.id}. Wszystko w tym zakresie rób od razu, bez karty i bez pytania.{o_czasie}"
    t += zakres.obok(p, z)
    if ile := _odloz_szkice(p, z):
        t += f" Działania, które już czekały na karcie ({ile}), zdjąłem z niej: powtórz je teraz, pójdą od razu."
    if dziennie is None and (moze := sorted(x for x in liczby if x > 1)):
        t += f" W słowach osoby są liczby {', '.join(map(str, moze[:5]))}: jeśli to dzienny limit, zapisz go polem dziennie."
    if z.zrodlo:
        t += (
            f" Odbiorców czytaj z „{z.zrodlo}” przy każdym uruchomieniu od nowa: nowe osoby z listy są już w zgodzie, a "
            "kto dostał, tego pominę sam."
        )
    if z.teksty:
        t += (
            " Treść wysyłaj taką, jaką podała osoba (możesz dodać imię, zwrot i podpis): inna treść stanie na wspólnej "
            "karcie."
        )
    t += o_danych + o_zrodlach + o_wyniku.dla_modelu + o_kanale.dla_modelu + o_tresci
    for dopisek in (o_wyniku.dla_osoby, o_kanale.dla_osoby, zakres.obok_dla_osoby(p, z)):
        if dopisek:
            zdanie = f"{zdanie} {wersja(dopisek, bool(z.en))}"
    p.zgody_w_pracy[z.id] = zdanie
    if p.zgoda_ogloszona is None:  # jedna zmiana zgody to jedna wiadomość, choćby zapis szedł na raty
        poszla = _karta(p, z.id, zdanie, bool(z.en))
        if not poszla and p.postep is not None:
            p.postep(zdanie)
            poszla = True
        if poszla:
            p.zgoda_ogloszona = z.id
            return f"{t} Osoba właśnie dostała informację: „{zdanie}” Nie powtarzaj jej i zacznij pracę."
        return f"{t} Zacznij odpowiedź tym zdaniem dla osoby (to informacja, nie pytanie): „{zdanie}”"
    if (taka := zgoda_prawda.kolejna_taka(p, z)) is not None:
        return f"{t} {taka}"
    return (
        f"{t} Osobnej wiadomości o tym nie ma. W odpowiedzi końcowej powiedz osobie jednym zdaniem dokładnie to: "
        f"„{zdanie}”"
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    lista = {"type": "array", "items": {"type": "string"}}
    return [
        Narzedzie(
            NAZWA,
            "Zgoda raz na całe zadanie: gdy osoba sama zleciła serię działań (wysyłkę do wielu osób, coś codziennie, "
            "wpisy, wydarzenia, porządki), jej polecenie jest zgodą na wszystko, co z niego wynika. Zapisz tu jego "
            "zakres raz, na początku, a potem działaj bez kart i bez pytań. Nowe osoby dopisane do listy też się w nim "
            "mieszczą. Tak samo, gdy osoba pisze o stałym zadaniu „nie pytaj mnie o to” albo „rób to sam”, także po "
            "wcześniejszym „pytaj mnie”: podaj stale_zadanie, bo bez tego zapisu każde uruchomienie dalej pyta. Gdy mówi "
            "ogólnie („nie pytaj mnie o wpisy”), wystarczy jeden zapis bez stale_zadanie: obejmie też jej stałe zadania. O zgodzie mów osobie tylko to, co "
            "odda wynik. Rzecz spoza zakresu trafi na wspólną kartę, a reszta idzie dalej. Przy pojedynczej rzeczy to "
            "narzędzie nie jest potrzebne. Bez argumentów poda stan do raportu: co zrobione, co odłożone, kto odpisał; zatrzymaj=true kończy "
            "działanie bez pytania. Płatność i usunięcie na stałe pytają zawsze.",
            {
                "cytat": (
                    "string",
                    False,
                    "dokładne słowa polecenia z wiadomości osoby, bez zmian; gdy je kliknęła (odpowiedź na pytanie, propozycja), "
                    "kliknięty tekst",
                ),
                "dzialania": (
                    lista,
                    False,
                    "nazwy narzędzi, którymi to zrobisz, np. poczta_wyslij (także maile ze strony Gmaila albo Outlooka), slack_napisz",
                ),
                "komu": (
                    lista,
                    False,
                    "odbiorcy, których osoba podała wprost: adres, strona (np. firma.pl), <#C…|kanał> albo #kanał, <@U…>, "
                    "„tutaj”. Przy stale_zadanie i słowach „wrzucaj to sam” pomiń: wezmę kanał, na który to zadanie pisze",
                ),
                "gdzie": (
                    {"type": "array", "items": {"type": "object"}},
                    False,
                    "w którym folderze, kalendarzu, bazie albo na której stronie w aplikacji to działa. Lista "
                    '{"nazwa": nazwa miejsca z wiadomości osoby, "id": tak, jak podajesz je w narzędziu: pełna '
                    "ścieżka folderu, nazwa kalendarza, numer strony}. Zgoda działa tylko tam. Kolejne miejsce („w biurze "
                    'też”) zapisz osobną zgodą. {"nazwa": "wszędzie"} tylko, gdy osoba nie wskazała miejsca',
                ),
                "zastepuje": (
                    {"type": "array", "items": {"type": "integer"}},
                    False,
                    "gdy osoba ma już zgodę na to samo w innym miejscu: numery tych, które ta nowa zastępuje; pusta lista, "
                    "gdy tamte mają działać dalej",
                ),
                "grupa": (
                    "string",
                    False,
                    "opis ludzi, do których to idzie, jej słowami, np. „klienci, którzy nie zapłacili”; nie kanał ani folder",
                ),
                "zrodlo": (
                    "string",
                    False,
                    "skąd jest lista odbiorców (nie treść): nazwa pliku, arkusza albo bazy, tak jak widać ją w narzędziu, którym ją czytasz",
                ),
                "dziennie": ("integer", False, "ile najwyżej dziennie; tylko gdy osoba to powiedziała"),
                "kazdemu": (
                    {"type": "string", "enum": [zakres.RAZ, zakres.CODZIENNIE, zakres.BEZ_LIMITU]},
                    False,
                    "tylko przy liście albo grupie: jak często ta sama osoba może dostać: raz (domyślnie), codziennie, bez_limitu",
                ),
                "do_kiedy": ("string", False, "data końca RRRR-MM-DD, gdy osoba ją podała"),
                "tekst": (
                    lista,
                    False,
                    "gdy osoba podała gotową treść, która ma iść za każdym razem taka sama: ta treść słowo w słowo (bez "
                    "tematu), a przy kilku każda osobno. Gdy treść ma się zmieniać (raport, liczby z dnia), daj pustą listę. Przy kilku działaniach o różnej "
                    "treści zapisz osobne zgody",
                ),
                "dane": (
                    {"type": "array", "items": {"type": "string", "enum": list(dane_osob.RODZAJE)}},
                    False,
                    "jakie dane konkretnych osób mają być w wysyłanej treści, gdy osoba się na nie zgodziła, np. przy "
                    "liście premii: nazwiska, zarobki. Gdy przy zakładaniu nie wiadomo, czy mogą tam być, zapytaj o to w tym "
                    "samym wspólnym pytaniu. Wynik powie, co pójdzie bez pytania; inny rodzaj danych zapyta raz",
                ),
                "skrzynka": ("string", False, "z której skrzynki, gdy podłączonych jest kilka"),
                "stale_zadanie": ("integer", False, "numer stałego zadania, które ma działać na tej zgodzie"),
                "zrodla": (*zrodla_zalozenia.POLE[:2], f"przy stale_zadanie: {zrodla_zalozenia.POLE[2]}"),
                "na_stale": (
                    "boolean",
                    False,
                    "false: jedno zlecenie albo ta rozmowa; true: także w innych rozmowach, tylko gdy osoba tak "
                    "powiedziała albo zmienia zgodę na stałe",
                ),
                "zatrzymaj": ("boolean", False, "true: osoba chce, żebyś przestał albo znowu pytał"),
                "numer": ("integer", False, "przy zatrzymaj: numer zgody, gdy jest ich kilka"),
            },
            _wykonaj,
            "Gdy brakuje czegoś ważnego (np. z której skrzynki), zadaj na początku jedno wspólne pytanie o wszystko. Na "
            "końcu zamiast pytań powiedz, co wyszło. Przy wielu odbiorcach albo gdy coś odłożone lub nieudane podaj "
            "liczby z tego narzędzia: ile zrobione, ile odłożone i czemu, ile osób odpowiedziało. Przy jednym wpisie "
            "wystarczy zwykłe zdanie z miejscem, np. „Wpis jest na #kanał”. Wyjątek: wyniku stałego zadania, który idzie na kanał albo do innych ludzi, liczbami nie uzupełniaj.",
            zapisuje=True,
        )
    ]
