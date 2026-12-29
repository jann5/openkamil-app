"""Narzędzia „Zespołu Kamilów” (specjalisci.py): założenie i zmiana specjalisty, spis, oddanie sprawy, cofnięcie."""

from __future__ import annotations

from typing import TYPE_CHECKING

from openkamil import (
    dla_zespolu,
    ikony_specjalistow,
    jezyk,
    karta_slowem,
    karta_specjalisty,
    listy,
    listy_narzedzia,
    pamiec,
    specjalisci,
    specjalisci_gotowi,
    specjalisci_slowa,
)
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.specjalisci import KAMIL, Widok
from openkamil.specjalisci_praca import Oddanie

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

_TEKSTY = {"type": "array", "items": {"type": "string"}}
MAX_POLECENIE = 4000


def _spis(p: Praca) -> list[Widok]:
    return specjalisci.widoczni(p.gdzie, p.miejsce)


def _odswiez(p: Praca) -> None:
    """Zmiana działa od razu, także dla tego, kto prowadzi to zlecenie."""
    if (u := p.udzial) is None:
        return
    u.spis = _spis(p)
    if u.kto is not None:
        u.kto = next((x for x in u.spis if x.id == u.kto.id), u.kto)


def _wylaczony(p: Praca, nazwa: str) -> Widok | None:
    return specjalisci.znajdz(specjalisci.widoczni(p.gdzie, p.miejsce, usunieci=True), nazwa)


def _nieznany(p: Praca, nazwa: str) -> BladPamieci:
    if x := _wylaczony(p, nazwa):
        return BladPamieci(
            f"Specjalista „{x.nazwa}” jest wyłączony. Przywróci go specjalista_cofnij, z instrukcją i wiedzą, które miał"
        )
    return BladPamieci(specjalisci.nieznany(_spis(p), nazwa, p.gdzie))


def _znajdz(p: Praca, nazwa: str) -> Widok:
    if (x := specjalisci.znajdz(_spis(p), nazwa)) is None:
        raise _nieznany(p, nazwa)
    return x


def _wlasciciel(p: Praca) -> bool:
    from openkamil import zgody

    return p.gdzie.osoba == WLASCICIEL or zgody._jest_wlascicielem(p.zlecajacy)


def _do_zmiany(p: Praca, x: Widok) -> Widok:
    if not specjalisci.moze_zmienic(p.gdzie, x, _wlasciciel(p)):
        raise BladPamieci(
            f"„{x.nazwa}” jest wspólny, a zmienia go ten, kto go założył ({listy._kto(x.autor) or 'nie wiadomo kto'}), "
            "albo właściciel konta Kamila. Jak dalej: poproś tę osobę albo załóż osobnego specjalistę o innej nazwie"
        )
    return x


def _braki(p: Praca, x: Widok) -> str:
    """Umiejętności, których nie ma albo których nie widzą wszyscy, którzy mogą zawołać tego specjalistę."""
    from openkamil import seria, umiejetnosci

    if not x.umiejetnosci:
        return ""
    znane = {seria.klucz(w.nazwa) for w in umiejetnosci.dla_czytajacych(p.gdzie)[0]}
    brak = [n for n in x.umiejetnosci if seria.klucz(n) not in znane]
    return (
        f" Uwaga: nie ma tu umiejętności: {', '.join(brak)}. Zapisz je (procedura_zapisz) albo popraw." if brak else ""
    )


def _opis(x: Widok) -> str:
    linie = [
        f"{x.nazwa}{f': {x.rola}' if x.rola else ''}",
        f"Widzi: {x.kto_widzi()}. Autor: {listy._kto(x.autor) or 'nie wiadomo kto'}.",
        f"Aplikacje: {specjalisci.nazwy_aplikacji(x)}.",
        f"Ikona: {ikony_specjalistow.opis(x.jaka_ikona())}.",
    ]
    if x.umiejetnosci:
        linie.append(f"Umiejętności: {', '.join(x.umiejetnosci)}.")
    if x.instrukcja:
        linie.append(f"Instrukcja:\n{x.instrukcja}")
    if x.wiedza:
        linie.append("Wiedza:\n" + "\n".join(f"- {t}" for t in x.wiedza))
    return "\n".join(linie)


def _jak_wolac(p: Praca, x: Widok) -> str:
    if p.miejsce is None:
        return f"Woła się go tak: „{x.nazwa}: …”."
    return f"Woła się go tak: „@Kamil {x.nazwa}: …”, a w rozmowie prywatnej „{x.nazwa}: …”."


def _ikona(t: str | None) -> str | None:
    if not (t or "").strip():
        return None
    try:
        return ikony_specjalistow.znajdz(t)
    except ikony_specjalistow.NieznanaIkona as e:
        raise BladPamieci(str(e)) from e


def _pod_nazwa(p: Praca, x: Widok) -> str:
    """Czy w tym Slacku widać nazwę i ikonę przy wiadomości, a gdy nie, co z tym zrobić."""
    if p.miejsce is None:
        return ""
    if p.miejsce.kanal != "slack":
        return " W tym komunikatorze ikony nie widać: nazwa stoi na początku odpowiedzi."
    from openkamil.kanaly import slack_nadawca, slack_wpis

    try:
        client = slack_wpis.klient(p.miejsce.zespol)
        powod = slack_nadawca.przeszkoda(client, x.nazwa) if client is not None else "nie wiadomo"
    except Exception:  # noqa: BLE001 (to tylko dopisek; zapis już się udał)
        powod = "nie wiadomo"
    if powod is None:
        return f" Przy jego wiadomościach widać „{x.nazwa}{slack_nadawca.DOPISEK}” i ikonę."
    if powod == "zakres":
        return (
            " Ikony na razie nie widać, a nazwa stoi na początku odpowiedzi: Kamil nie ma w tym Slacku zgody na własną "
            "nazwę przy wiadomości. Doda ją osoba, która instalowała Kamila, gdy połączy go ze Slackiem jeszcze raz."
        )
    if powod == "osoba":
        return (
            f" Nazwa „{x.nazwa}” przypomina osobę z tego Slacka, więc pisze jako Kamil, z nazwą na początku odpowiedzi, "
            "bez ikony. Nazwa roli zamiast imienia to zmieni (nowa_nazwa)."
        )
    return ""


_TRESC = ("nowa_nazwa", "rola", "instrukcja", "wiedza_dodaj", "umiejetnosci")


def _z_nazwami(p: Praca) -> tuple[str, ...]:
    """Słowa osoby od najnowszych, z nazwą, od której zaczęła: „Księgowość: zapamiętaj…” to prośba do Księgowości."""
    slowa = listy_narzedzia._slowa(p)
    return slowa if p.udzial is None else tuple(p.udzial.z_nazwa.get(t, t) for t in slowa)


def _nie_u_wspolnego(p: Praca, x: Widok, *, pytac: bool) -> str:
    t = (
        f"nic nie zapisałem: „{x.nazwa}” czyta cały zespół, a to rozmowa "
        f"{'prywatna' if p.gdzie.prywatna else 'zamknięta'} i osoba nie napisała, że zespół ma to wiedzieć. Jak dalej: "
    )
    if pytac:
        return t + (
            "jeśli o to jej chodzi, zapytaj ją przez pytania_zadaj, co dokładnie zobaczy zespół, z odpowiedziami "
            "„Tak, dla zespołu” i „Nie, tylko dla mnie”, a potem zapisz. Gdy to sprawa tylko tej osoby, zapisz ją w "
            "jej pamięci"
        )
    return t + (
        "zrób do końca to, o co prosi, bez zapisywania u niego i bez pytania jej o zapis. Jeśli innymi słowami każe mu "
        f"coś zapamiętać albo zmienić, powiedz jej, że wystarczy napisać „{x.nazwa}: zapamiętaj…”"
    )


_ZE_WZORU = ("rola", "instrukcja", "umiejetnosci")  # tylko te pola wypełnia gotowa rola


def _od_nowa(p: Praca, a: dict) -> str:
    """Ten, kto już jest, wraca do początkowej treści gotowej roli."""
    if any(a.get(k) for k in (*_TRESC, "wiedza_usun", "aplikacje", "ikona", "zakres")):
        raise BladPamieci(
            "od_nowa przywraca początkową treść roli i nic więcej. Podaj tylko nazwa, gotowy i od_nowa, a inne zmiany "
            "zapisz potem osobno"
        )
    w, x = specjalisci_gotowi.wybierz(a["gotowy"]), _do_zmiany(p, _znajdz(p, a["nazwa"]))
    en = jezyk.pisze_po_angielsku(listy_narzedzia._slowa(p))
    x, co = specjalisci_gotowi.od_nowa(p.gdzie, p.miejsce, x, w, en=en)
    _odswiez(p)
    if co == specjalisci_gotowi.BEZ_ZMIAN:
        return f"„{x.nazwa}” ma już początkową treść, więc nic się nie zmieniło. {_opis(x)}"
    wiedza = " To, co kazano mu zapamiętać, zostało; usuwa się to przez wiedza_usun." if x.wiedza else ""
    return (
        f"„{x.nazwa}” wrócił do początkowej treści ({co}). Widzi to {x.kto_widzi()}.{wiedza} Zmianę da się cofnąć "
        f"(specjalista_cofnij).{_braki(p, x)}"
    )


def _czyj(p: Praca, a: dict, slowa: tuple[str, ...]) -> str:
    z = listy.zakres(p.gdzie, a.get("zakres"), slowa, dla_zespolu.SPECJALISTA)
    return "osoba" if z == "rozmowa" and p.miejsce is None else z


def _pyta_o_zespol(a: dict, x: Widok, slowa: tuple[str, ...]) -> bool:
    """Nowy specjalista miał być dla zespołu, a słowa osoby tego nie rozstrzygają: pyta o to karta."""
    chce = a.get("zakres") == "zespol" or any(map(dla_zespolu.niejasne, pamiec._obowiazujace(slowa)))
    return x.zakres != "zespol" and chce


def _gotowy(p: Praca, a: dict) -> str:
    """Nowy specjalista z gotowej roli. Kto już jest, zostaje taki, jakim zrobiła go firma."""
    w = specjalisci_gotowi.wybierz(a["gotowy"])
    slowa = listy_narzedzia._slowa(p)
    en = jezyk.pisze_po_angielsku(slowa)
    wlasciciel = _wlasciciel(p)
    # Sama gotowa rola nie ma w sobie niczego z tej rozmowy, więc dla zespołu można ją włączyć także z prywatnej.
    # Własne słowa albo inna nazwa: jak przy każdym specjaliście, decydują słowa osoby.
    czysta = specjalisci.znajdz([Widok(0, "", "", x.nazwa) for x in (w.pl, w.en)], a["nazwa"]) is not None and not any(
        a.get(k) for k in (*_TRESC, "aplikacje")
    )
    if czysta and a.get("zakres") == "zespol" and p.gdzie.tylko_osoba():
        zakres = "zespol"
    else:
        zakres = _czyj(p, a, slowa)
    wlasne = {k: a.get(k) or None for k in _ZE_WZORU} | {"ikona": _ikona(a.get("ikona"))}
    wlasne["wiedza_dodaj"] = a.get("wiedza_dodaj") or None
    if a.get("aplikacje") is not None:
        wlasne["aplikacje"] = specjalisci.aplikacje_z_nazw(p, a["aplikacje"]) or "bez zmian"
    x, stan = specjalisci_gotowi.wlacz(
        p.gdzie,
        p.miejsce,
        w,
        en=en,
        zakres=zakres,
        nazwa=None if czysta else a["nazwa"],
        wlasciciel=wlasciciel,
        **wlasne,
    )
    _odswiez(p)
    if not stan:
        reszta = (
            f" Nic nie zmieniłem. Zmiany w nim zapisz bez pola gotowy, z nazwa „{x.nazwa}”. Drugiego od tych spraw załóż "
            "też bez niego, pod inną nazwą i z własną instrukcją. Początkową instrukcję przywróci mu od_nowa."
        )
        return f"„{x.nazwa}” już tu jest. {_opis(x)}\n\n{_jak_wolac(p, x)}{reszta}"
    widzi = f"Widzi go {x.kto_widzi()}." if x.zakres != "osoba" else "Działa w rozmowie prywatnej tej osoby."
    if _pyta_o_zespol(a, x, slowa):
        widzi += f" {karta_specjalisty.zapytaj(p, x)}"
    if stan == specjalisci_gotowi.WROCIL:
        widzi += " Wrócił taki, jaki był przed wyłączeniem, z tym, co w nim zmieniono; powiedz to osobie."
    return (
        f"„{x.nazwa}” działa. {widzi} Zajmuje się: {x.rola}. {_jak_wolac(p, x)}{_pod_nazwa(p, x)}{_braki(p, x)}\n\n"
        f"{specjalisci_gotowi.dla_kamila(x, w, en=en, wlasciciel=wlasciciel)}\n\nPowiedz też, że każdą rzecz w nim "
        f"zmieni zwykłym zdaniem, np. „{x.nazwa}: zapamiętaj, że …”. Więcej praw niż osoba, która zleca, nie ma."
    )


def _zapisz(p: Praca, a: dict) -> str:
    if a.get("od_nowa"):
        if not (a.get("gotowy") or "").strip():
            raise BladPamieci(f"od_nowa: podaj też gotowy, czyli rolę: {specjalisci_gotowi.opis_wzorow()}")
        return _od_nowa(p, a)
    if (a.get("gotowy") or "").strip():
        if a.get("nowa_nazwa") or a.get("wiedza_usun"):
            raise BladPamieci("gotowy zakłada nowego specjalistę. Zmianę tego, który już jest, zapisz bez pola gotowy")
        return _gotowy(p, a)
    spis = _spis(p)
    ikona = _ikona(a.get("ikona"))
    obecny = specjalisci.znajdz(spis, a["nazwa"])
    slowa = listy_narzedzia._slowa(p)
    pyta = False
    if obecny is None:
        if a.get("nowa_nazwa") or a.get("wiedza_usun"):
            raise _nieznany(p, a["nazwa"])
        if not any((a.get(k) or "").strip() for k in ("rola", "instrukcja")):
            if _wylaczony(p, a["nazwa"]) or specjalisci.zawolany(spis, a["nazwa"]):
                raise _nieznany(p, a["nazwa"])
            raise BladPamieci(
                "nowy specjalista: podaj rola albo instrukcja, czyli czym się zajmuje i jak ma pracować, albo gotowy: "
                f"{specjalisci_gotowi.opis_wzorow()}"
            )
        zakres = _czyj(p, a, slowa)
    else:
        _do_zmiany(p, obecny)
        zakres = a.get("zakres") or obecny.zakres
        if zakres != obecny.zakres:
            if zakres != "zespol":
                raise BladPamieci(
                    f"„{obecny.nazwa}” widzi już {obecny.kto_widzi()}. Prywatnego załóż pod inną nazwą, a tego usuń, "
                    "jeśli nie jest potrzebny"
                )
            if not listy_narzedzia._wolno_zespolowi(p, obecny.nazwa, dla_zespolu.SPECJALISTA):
                if not any(a.get(k) for k in (*_TRESC, "wiedza_usun", "ikona")) and a.get("aplikacje") is None:
                    return karta_specjalisty.zapytaj(p, obecny)
                pyta, zakres = True, obecny.zakres  # reszta zmian od razu, o zespół pyta karta
        elif any(a.get(k) for k in _TRESC):
            ocena = specjalisci_slowa.ocena(p.gdzie, obecny, _z_nazwami(p))
            if ocena != specjalisci_slowa.TAK:
                raise BladPamieci(_nie_u_wspolnego(p, obecny, pytac=ocena == specjalisci_slowa.ZAPYTAJ))
    x, co = specjalisci.zapisz(
        p.gdzie,
        p.miejsce,
        obecny,
        a.get("nowa_nazwa") or (obecny.nazwa if obecny is not None else a["nazwa"]),
        zakres=zakres,
        rola=a.get("rola"),
        instrukcja=a.get("instrukcja"),
        umiejetnosci=a.get("umiejetnosci"),
        wiedza_dodaj=a.get("wiedza_dodaj") or (),
        wiedza_usun=a.get("wiedza_usun") or (),
        ikona=ikona,
        **({"aplikacje": specjalisci.aplikacje_z_nazw(p, a["aplikacje"])} if a.get("aplikacje") is not None else {}),
    )
    _odswiez(p)
    if x.zakres == karta_specjalisty.ZESPOL:
        karta_slowem.juz_zrobione(p, karta_specjalisty.NAZWA, "specjalista", x.id, karta_specjalisty.ZESPOL)
    if obecny is not None:
        kto = f" Widzi to teraz {x.kto_widzi()}."
        if x.zakres != "osoba" and p.gdzie.prywatna:
            kto += " Powiedz to osobie."
        widac = _pod_nazwa(p, x) if ikona or a.get("nowa_nazwa") else ""
        karta = f" {karta_specjalisty.zapytaj(p, x)}" if pyta else ""
        return f"„{x.nazwa}”: {co}.{kto}{widac} Zmianę da się cofnąć (specjalista_cofnij).{_braki(p, x)}{karta}"
    t = f"Jest nowy specjalista. {_opis(x)}\n\n{_jak_wolac(p, x)} Tak samo można zacząć treść stałego zadania."
    if _pyta_o_zespol(a, x, slowa):
        t += f" {karta_specjalisty.zapytaj(p, x)}"
    elif x.zakres == "osoba":
        t += (
            " Działa w rozmowie prywatnej tej osoby. Powiedz jej to. Gdy zechce go dla zespołu, wywołaj "
            "specjalista_zapisz z zakres zespol: jeśli potrzebna jest jej zgoda, dostanie kartę z przyciskiem."
        )
    return t + _pod_nazwa(p, x) + _braki(p, x)


def _pokaz(p: Praca, a: dict) -> str:
    if (a.get("nazwa") or "").strip():
        return _opis(_znajdz(p, a["nazwa"]))
    spis = _spis(p)
    wspolne = "" if p.gdzie.tylko_osoba() else f"\n{specjalisci.TU_WSPOLNE}."
    if not spis:
        return (
            f"Nie ma tu jeszcze specjalistów. Zakłada ich specjalista_zapisz, także z gotowej roli (pole gotowy): "
            f"{specjalisci_gotowi.opis_wzorow()}.{wspolne}"
        )
    return "\n".join(f"- {x.linia()}; widzi: {x.kto_widzi()}" for x in spis) + wspolne


def _oddaj(p: Praca, a: dict) -> str:
    u = p.udzial
    if u is None:
        raise BladPamieci("w tym zleceniu nie da się oddać sprawy. Zrób ją sam")
    if u.oddanie is not None:
        raise BladPamieci("ta sprawa jest już oddana. Zakończ swoją odpowiedź")
    if u.zostalo <= 0:
        raise BladPamieci(
            "ta sprawa była już oddawana kilka razy. Dokończ ją sam, a czego nie możesz, napisz osobie z tym, kogo ma "
            "poprosić"
        )
    from openkamil import pytania

    if pytania.czekajace(p.pytania) or pytania.karty_pracy(getattr(p.bramka, "id", None)):
        raise BladPamieci("czekasz na odpowiedzi osoby. Oddaj sprawę, gdy je dostaniesz")
    if p.pomocnicy is not None and p.pomocnicy.nieodebrani():
        raise BladPamieci("najpierw odbierz wyniki pomocników (pomocnicy_wynik), potem oddaj sprawę")
    komu = specjalisci.znajdz(u.spis, a["komu"])
    if komu is None and not specjalisci.to_kamil(a["komu"]):
        raise BladPamieci(specjalisci.nieznany(u.spis, a["komu"], p.gdzie))
    if (komu.id if komu else 0) == (u.kto.id if u.kto else 0):
        raise BladPamieci("to Ty prowadzisz tę sprawę. Zrób ją albo podaj kogoś innego")
    polecenie = a["polecenie"].strip()
    if not polecenie:
        raise BladPamieci("napisz w polecenie, co ma zrobić i co już wiadomo")
    u.oddanie = Oddanie(komu.id if komu else 0, polecenie[:MAX_POLECENIE])
    return (
        f"Oddane: {komu.nazwa if komu else KAMIL} zacznie zaraz po Tobie, w tym samym wątku. Zakończ teraz jedną "
        "odpowiedzią: tylko to, co sam zrobiłeś i co jest osobie potrzebne. Osoba zobaczy ją nad odpowiedzią następnego. "
        "Nie zapowiadaj przekazania i nie pisz za następnego. Nic nie zrobiłeś: napisz tylko „-”."
    )


def _usun(p: Praca, a: dict) -> str:
    x = _do_zmiany(p, _znajdz(p, a["nazwa"]))
    specjalisci.usun(p.gdzie, x)
    _odswiez(p)
    kogo = " Zniknął dla całego zespołu; powiedz to osobie." if x.zakres == "zespol" else ""
    return (
        f"Specjalista „{x.nazwa}” wyłączony.{kogo} Jego wątki i stałe zadania robi dalej Kamil, bez tej instrukcji. Przez "
        f"{specjalisci.DNI_COFANIA} dni wróci z tym, co miał: wystarczy, że osoba napisze „włącz {x.nazwa}” "
        "(specjalista_cofnij). Potem znika na dobre."
    )


def _cofnij(p: Praca, a: dict) -> str:
    x = specjalisci.znajdz(_spis(p), a["nazwa"]) or _wylaczony(p, a["nazwa"])
    if x is None:
        raise _nieznany(p, a["nazwa"])
    co = specjalisci.cofnij(_do_zmiany(p, x))
    _odswiez(p)
    teraz = next((y for y in _spis(p) if y.id == x.id), None)
    return f"Cofnięte: {co}." + (f" Teraz:\n{_opis(teraz)}" if teraz else " Tego specjalisty już tu nie widać.")


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    grupy = ", ".join(specjalisci.GRUPY)
    return [
        Narzedzie(
            "specjalista_zapisz",
            "Załóż albo zmień specjalistę: Kamila z nazwą, własną instrukcją, wiedzą, umiejętnościami i aplikacjami, "
            "którego zespół woła po nazwie („@Kamil Księgowość: …”). Dla stałej roli, a nie jednego zlecenia. Podaj "
            "tylko pola, które się zmieniają.",
            {
                "nazwa": ("string", True, "krótko, np. „Księgowość”; istniejąca nazwa zmienia tego specjalistę"),
                "gotowy": (
                    "string",
                    False,
                    "gotowa rola, gdy osoba chce kogoś od takich spraw, a nie mówi, jak ma pracować: "
                    f"{specjalisci_gotowi.opis_wzorow()}. Podaj ją, nazwa (tę samą) i zakres; resztę ma w sobie. Tylko "
                    "dla nowego albo z od_nowa",
                ),
                "od_nowa": (
                    "boolean",
                    False,
                    "z gotowy: ten, kto już jest, wraca do początkowej roli, instrukcji i umiejętności, gdy osoba chce "
                    "cofnąć to, co w nim pozmieniano. Nazwa i wiedza zostają",
                ),
                "nowa_nazwa": ("string", False, "gdy zmieniasz nazwę"),
                "rola": ("string", False, "jedno zdanie: czym się zajmuje; po nim inni wiedzą, co mu oddać"),
                "instrukcja": (
                    "string",
                    False,
                    "jak ma pracować: kroki, zasady, ton, czego nie robić. Zastępuje całą poprzednią",
                ),
                "wiedza_dodaj": (
                    _TEKSTY,
                    False,
                    "krótkie zdania, które ma zawsze znać, np. „Faktury płacimy w piątki.” U wspólnego tylko to, co "
                    "osoba każe mu zapamiętać: czyta to cały zespół",
                ),
                "wiedza_usun": (_TEKSTY, False, "zdania do usunięcia; wystarczy fragment"),
                "umiejetnosci": (_TEKSTY, False, "nazwy zapisanych umiejętności, po które sięga najpierw; cała lista"),
                "aplikacje": (
                    _TEKSTY,
                    False,
                    f"tylko na tych pracuje: {grupy} albo nazwa podłączonej aplikacji. Brak albo [„wszystkie”]: "
                    "wszystko, co ma osoba, która zleca. Więcej niż ona i tak nie ma",
                ),
                "ikona": (
                    "string",
                    False,
                    "obrazek przy jego wiadomościach: słowo („kalkulator”) albo emoji. Brak: dobrana do nazwy i roli",
                ),
                "zakres": (
                    "string",
                    False,
                    "„zespol” (domyślnie na kanale) albo „osoba”. W rozmowie prywatnej specjalista jest tej osoby, "
                    "chyba że sama napisze, że to dla zespołu",
                ),
            },
            _zapisz,
            pliki=True,
            zapisuje=True,
            skrot="Załóż albo zmień specjalistę wołanego po nazwie (Księgowość, Reklamacje).",
        ),
        Narzedzie(
            "specjalista_oddaj",
            "Oddaj tę sprawę innemu specjaliście w tym samym wątku. Zacznie zaraz po Twojej odpowiedzi, z tą samą "
            "prośbą osoby, Twoim poleceniem, odpowiedzią i plikami.",
            {
                "komu": ("string", True, f"nazwa specjalisty; „{KAMIL}” to Kamil bez specjalizacji"),
                "polecenie": ("string", True, "co ma zrobić, co już wiadomo i jaki ma być wynik"),
            },
            _oddaj,
            "Oddawaj na końcu swojej części. Zapytanie kogoś o jedną rzecz to nadal oddanie: wróci do Ciebie tylko, gdy "
            "on odda ją z powrotem.",
        ),
        Narzedzie(
            "specjalista_pokaz",
            "Pokaż specjalistów, których można tu zawołać. Z nazwą: jego instrukcja, wiedza i aplikacje.",
            {"nazwa": ("string", False, "brak: spis")},
            _pokaz,
            w_katalogu=True,
            czyta=True,
        ),
        Narzedzie(
            "specjalista_usun",
            "Wyłącz (usuń) specjalistę: „wyłącz Księgowość”. Wspólny znika wszystkim. Da się go przywrócić.",
            {"nazwa": ("string", True, "nazwa specjalisty")},
            _usun,
            w_katalogu=True,
            pliki=True,
            zapisuje=True,
        ),
        Narzedzie(
            "specjalista_cofnij",
            "Cofnij ostatnią zmianę specjalisty, także jego wyłączenie („włącz go z powrotem”). Kolejne wywołanie cofa "
            "wcześniejszą.",
            {"nazwa": ("string", True, "nazwa specjalisty")},
            _cofnij,
            w_katalogu=True,
            pliki=True,
            zapisuje=True,
            powtarzalne=True,
        ),
    ]
