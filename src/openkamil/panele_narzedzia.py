"""Narzędzia paneli (panele.py): panel_zapisz, panel_czytaj i panel_cofnij."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import listy_slowa, odswiezanie_stan, panele, panele_licz, panele_rozmowa, podglad_plikow
from openkamil.dane_narzedzia import _SQL
from openkamil.listy_narzedzia import _DANE, _TEKSTY
from openkamil.pamiec import BladPamieci
from openkamil.rutyny.pora import strefa_tz

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.panele import Kafelek, Obraz

W_SAM_RAZ = 2  # tyle kafelków na raz nie wymaga sprawdzenia, czy to nie za dużo
W_PROBCE = 3  # wierszy kafelka w odpowiedzi po zapisie: do sprawdzenia, czy liczby mają sens
W_ODPOWIEDZI = 40
RAPORTY = {"pdf": ".pdf", "obraz": ".png"}


def _obiekt(pola: dict, *wymagane: str) -> dict:
    return {"type": "object", "properties": pola, "required": list(wymagane), "additionalProperties": False}


def _lista(pola: dict, *wymagane: str) -> dict:
    return {"type": "array", "items": _obiekt(pola, *wymagane)}


def _t(opis: str = "", **reszta: object) -> dict:
    return {"type": "string", **({"description": opis} if opis else {}), **reszta}


_KAFELKI = _lista(
    {
        "nazwa": _t("tytuł widoczny na panelu; po niej poznaję kafelek przy zmianie"),
        "nowa_nazwa": _t(),
        "rodzaj": _t(
            "liczba: jeden wiersz, kolumna z liczbą i opcjonalnie druga, z czym ją porównać; postep: liczba i cel; "
            "wykres: pierwsza kolumna to podpisy (daty RRRR-MM-DD), dalej do 4 kolumn z liczbami; tabela: to, co ma "
            "przeczytać człowiek; tekst: stałe zdanie; widok: własna strona HTML, gdy pozostałe nie wystarczą",
            enum=list(panele_licz.RODZAJE),
        ),
        "zapytanie": _t("SELECT, z :od, :do i filtrami jak w opisie. Nazwy kolumn wyniku widzi człowiek"),
        "baza": _t("nazwa podłączonej bazy z baza_lista; brak: listy Kamila"),
        "rutyna": {
            "type": "integer",
            "description": "numer stałego zadania, które przynosi te dane na listę: kafelek pokaże, kiedy ostatnio się udało",
        },
        "jednostka": _t("np. zł, szt., %"),
        "porownanie": _t("co jest w drugiej kolumnie liczby, np. „w listopadzie do tego dnia”"),
        "dobrze": _t("czy lepiej, gdy liczba rośnie, czy maleje", enum=["wiecej", "mniej"]),
        "wykres": _t(
            "linia: zmiana w czasie; slupki: kilka okresów; paski: porównanie nazw. Z dwóch kolumn z liczbami druga "
            "jest szarym tłem do porównania, np. poprzedni okres",
            enum=list(panele.WYKRESY),
        ),
        "suma": {**_TEKSTY, "description": "kolumny tabeli z sumą pod spodem"},
        "cel": {"type": "number", "description": "stały cel postępu"},
        "tekst": _t(),
        "html": _t(
            "cała strona w jednym tekście, bez sieci i plików z zewnątrz, na jasnym tle i na 360 px wysokości. Dane dostaje jako wiadomość "
            '{"typ": "dane", "dane": {"kolumny": […], "wiersze": [[…]]}} (window.addEventListener("message", …)), '
            "przy każdym odświeżeniu od nowa"
        ),
        "przycisk": _obiekt(
            {"napis": _t(), "prosba": _t("co wtedy napisze do Ciebie osoba, pełnym zdaniem")}, "napis", "prosba"
        ),
    },
    "nazwa",
)
_FILTRY = _lista(
    {
        "nazwa": _t("np. Opiekun"),
        "jako": _t("krótkie słowo z małych liter; w zapytaniach :opiekun"),
        "zapytanie": _t("SELECT DISTINCT z wartościami do wyboru"),
        "baza": _t("gdy wartości są w bazie"),
    },
    "nazwa",
    "jako",
    "zapytanie",
)


# --- wynik dla Kamila -------------------------------------------------------------------------------------------------


def _liczba(v: object, jednostka: str = "") -> str:
    if v is None:
        return "brak danych"
    return f"{v}{' ' + jednostka if jednostka else ''}"


def _wiersze(kolumny: list[str], wiersze: list[list], ile: int) -> str:
    linie = [" | ".join(kolumny), *(" | ".join("" if v is None else str(v) for v in w) for w in wiersze[:ile])]
    if len(wiersze) > ile:
        linie.append(f"… i jeszcze {len(wiersze) - ile}")
    return "\n".join(f"  {x}" for x in linie)


def wartosc(k: Mapping[str, Any], d: Any, ile: int) -> str:
    """Co widać na kafelku, tekstem."""
    if k["rodzaj"] == "tekst":
        return k["tekst"]
    if d is None:
        return "nie ma jeszcze danych"
    j = k.get("jednostka", "")
    if k["rodzaj"] == "liczba":
        t = _liczba(d["wartosc"], j)
        return (
            f"{t} ({k.get('porownanie') or 'do porównania'}: {_liczba(d['porownanie'], j)})" if "porownanie" in d else t
        )
    if k["rodzaj"] == "postep":
        return f"{_liczba(d['wartosc'], j)} z {_liczba(d.get('cel'), j)}"
    if k["rodzaj"] == "wykres":
        if not d["x"]:
            return "pusty wykres, w tym okresie nie ma danych"
        wiersze = [list(w) for w in zip(d["x"], *(s["y"] for s in d["serie"]), strict=True)]
        return f"punktów: {len(wiersze)}\n" + _wiersze(["", *(s["nazwa"] for s in d["serie"])], wiersze, ile)
    kolumny = [c if isinstance(c, str) else c["nazwa"] for c in d["kolumny"]]
    razem = d.get("razem", len(d["wiersze"]))
    t = f"wierszy: {razem}{' albo więcej' if d.get('wiecej') else ''}"
    t += "".join(f", razem {n}: {_liczba(v, j)}" for n, v in (d.get("suma") or {}).items())
    return t + ("\n" + _wiersze(kolumny, d["wiersze"], ile) if razem else "")


def _kiedy(t: datetime, o: Obraz) -> str:
    t = t.astimezone(strefa_tz(o.widok.tresc["strefa"]))
    return f"{t.day}.{t:%m.%Y} o {t.hour}:{t:%M}"


_CZEMU = {
    "baza": "baza „{co}” nie odpowiedziała",
    "lista": "nie widać już listy „{co}”",
    "zadanie": "ostatnie uruchomienie stałego zadania „{co}” nie wyszło",
    "zadanie_stoi": "stałe zadanie „{co}” jest wstrzymane",
    "odczyt": "{tekst}",
    "zapytanie": "{tekst}",
}


def _linia(k: Kafelek, o: Obraz, ile: int) -> str:
    t = f"- „{k.tresc['nazwa']}”: {wartosc(k.tresc, k.dane, ile)}"
    if isinstance(k.dane, dict) and k.dane.get("bez_kwoty"):
        t += "\n  NIEPEŁNE: są wpisy bez kwoty, nie weszły do sum ani średnich. Powiedz osobie, których brakuje."
    if k.blad:
        czemu = _CZEMU[k.blad["rodzaj"]].format(co=k.blad["co"], tekst=k.blad["tekst"])
        szczegoly = f" ({k.blad['tekst']})" if k.blad["rodzaj"] == "baza" and k.blad["tekst"] else ""
        t += f"\n  NIEŚWIEŻE: {czemu}{szczegoly}. " + (
            f"Dane są z {_kiedy(k.kiedy, o)}." if k.kiedy else "Danych brak."
        )
    return t


def _naglowek(o: Obraz) -> str:
    w = o.widok
    t = f"Panel „{w.nazwa}”, {panele.KTO_WIDZI[w.zakres]}."
    if o.okres:
        t += f" Okres: od {o.okres.od.isoformat()} do {o.okres.do.isoformat()} (bez tego dnia)."
    for f in o.filtry:
        t += f" Filtr {f['nazwa']}: {f['wybrane'] or 'wszystko'}."
    return t


# --- narzędzia --------------------------------------------------------------------------------------------------------


def _zapisz(p: Praca, a: dict) -> str:
    from openkamil.rutyny.narzedzia_rutyn import strefa_osoby

    slowa = listy_slowa.slowa(p)
    jest = next((w for w in panele.moje(p.gdzie) if _ta(w.nazwa, a["panel"])), None)
    if jest is not None:
        jest = panele.znajdz(p.gdzie, a["panel"])
    if a.get("usun_panel"):
        w = jest or panele.znajdz(p.gdzie, a["panel"])
        panele.usun(p.gdzie, w, slowa=slowa)
        panele_rozmowa.zabierz(p, w.id)
        return f"Usunięte: panel „{w.nazwa}”. Da się go przywrócić (panel_cofnij). Listy i bazy zostały bez zmian."
    if jest is not None and jest.zakres == "zespol" and a.get("zakres") == "osoba" and not a.get("nowa_nazwa"):
        jest = None  # własny panel obok panelu zespołu o tej samej nazwie, a nie zabranie go zespołowi
    if jest is None and not a.get("kafelki"):
        panele.znajdz(p.gdzie, a["panel"])  # literówka w nazwie: błąd wymienia panele, które są
    zapis = panele.zapisz(p.gdzie, jest, {**a, "_watek": panele_rozmowa.watek(p)}, slowa=slowa, strefa=strefa_osoby(p))
    o = panele.obraz(zapis.widok)
    podane = {panele.seria.klucz(k.get("nowa_nazwa") or k["nazwa"]) for k in a.get("kafelki") or []}
    zmienione = [k for k in o.kafelki if panele.seria.klucz(k.tresc["nazwa"]) in podane]
    linie = [f"Zapisane. {_naglowek(o)}"]
    if zmienione:
        linie += ["Teraz pokazuje:", *(_linia(k, o, W_PROBCE) for k in zmienione)]
        linie += _obok(p, jest, o, a) + _nadmiar(jest, zmienione)
        linie.append(_DANE + " Porównaj te liczby ze źródłem, zanim powiesz, że panel jest gotowy.")
    if stan := odswiezanie_stan.panelu(p, o):
        linie.append(stan)
    if panele_rozmowa.w_rozmowie(p):
        linie.append(panele_rozmowa.pokaz(p, o, zmienione))
    else:
        linie.append("Osoba otwiera go w aplikacji, w zakładce Panele.")
    linie.append("Zmianę da się cofnąć (panel_cofnij).")
    return "\n".join(linie)


def _listy(w: panele.Widok) -> set[int]:
    return {x for k in w.kafelki for x in (k.get("listy") or {}).values()}


def _nazwy(kafelki: list[dict]) -> str:
    return ", ".join(f"„{k['nazwa']}”" for k in kafelki)


def _obok(p: Praca, bylo: panele.Widok | None, o: Obraz, a: dict) -> list[str]:
    """To, czego osoba nie prosiła powtarzać: podobny kafelek z wcześniejszej rozmowy albo drugi taki sam panel."""
    if bylo is None:
        listy = _listy(o.widok)
        inne = [w for w in panele.moje(p.gdzie) if w.id != o.widok.id]
        if stad := [w for w in inne if panele_rozmowa.stad(p, w)]:
            w = stad[-1]
            return [
                f"UWAGA: w tej rozmowie jest już panel „{w.nazwa}”: {_nazwy(w.kafelki)}. Prośba o dodanie albo zmianę "
                f"dotyczy jego: zrób ją w „{w.nazwa}”, a nowy usuń (usun_panel). Zostaw oba, gdy są o czym innym."
            ]
        inne = [w for w in inne if _listy(w) & listy]
        return [
            f"UWAGA: osoba ma już panel „{w.nazwa}” z tych samych danych: {_nazwy(w.kafelki)}. Dwa podobne mylą: "
            f"dołóż do „{w.nazwa}” tylko to, czego tam brakuje, a nowy usuń (usun_panel). Zostaw oba, gdy są o czym innym."
            for w in inne[:W_PROBCE]
        ]
    stare = {panele.seria.klucz(k["nazwa"]) for k in bylo.kafelki}
    podane = {panele.seria.klucz(k["nazwa"]) for k in a.get("kafelki") or []}
    zostaly = [f"„{k.tresc['nazwa']}”" for k in o.kafelki if panele.seria.klucz(k.tresc["nazwa"]) in stare - podane]
    if podane <= stare or not zostaly:
        return []
    return [
        f"Z wcześniejszych zostały: {', '.join(zostaly)}. Gdy nowy kafelek któryś zastępuje, usuń stary (usun_kafelki)."
    ]


def _nadmiar(bylo: panele.Widok | None, zmienione: list[Kafelek]) -> list[str]:
    """Kto pyta o jedno, ma dostać jedno. Bez limitu: ile osoba chciała, wie tylko ten, kto czytał jej prośbę."""
    stare = {panele.seria.klucz(k["nazwa"]) for k in bylo.kafelki} if bylo else set()
    nowe = [k.tresc for k in zmienione if panele.seria.klucz(k.tresc["nazwa"]) not in stare]
    if len(nowe) <= W_SAM_RAZ:
        return []
    return [
        f"Nowe kafelki ({len(nowe)}): {_nazwy(nowe)}. Porównaj każdy z prośbą. Ten, o który osoba nie prosiła, usuń "
        "teraz (usun_kafelki) i co najwyżej zaproponuj go jednym zdaniem. Gdy prosiła o wszystkie, zostaw."
    ]


def _ta(a: str, b: str) -> bool:
    return panele.seria.klucz(a) == panele.seria.klucz(b)


def _wybor(a: dict) -> panele.Wybor:
    dzien = None
    if a.get("dzien"):
        try:
            dzien = date.fromisoformat(str(a["dzien"])[:10])
        except ValueError:
            raise BladPamieci("dzien: RRRR-MM-DD, dowolny dzień z okresu, który ma być widać") from None
    filtry = a.get("filtry") or {}
    if not isinstance(filtry, dict):
        raise BladPamieci('filtry: {"opiekun": "Anna"}, nazwa to „jako” filtra')
    return panele.Wybor(dzien, {str(k): str(v) for k, v in filtry.items() if v not in (None, "")})


def _uklad(w: panele.Widok) -> str:
    """Panel do poprawienia: te same pola, które przyjmuje panel_zapisz."""
    pola = {k: v for k, v in w.tresc.items() if k not in ("kafelki", "odswiezanie", "strefa", "watek")}
    kafelki = [{k: v for k, v in x.items() if k != "listy"} for x in w.kafelki]
    pola["filtry"] = [{k: v for k, v in x.items() if k != "listy"} for x in w.tresc["filtry"]]
    if panele.z_bazy(w.tresc):
        pola["odswiezanie"] = panele.opis_odswiezania(w.tresc)
    return json.dumps(pola | {"kafelki": kafelki}, ensure_ascii=False)


def _wybrane(kafelki: list[Kafelek], nazwy: list[str] | None) -> list[Kafelek]:
    """Tylko te kafelki, w kolejności z panelu."""
    if not nazwy:
        return kafelki
    chciane = {panele.seria.klucz(n) for n in nazwy}
    wybrane = [k for k in kafelki if panele.seria.klucz(k.tresc["nazwa"]) in chciane]
    if len(wybrane) < len(chciane):
        raise BladPamieci(f"kafelki tego panelu: {_nazwy([k.tresc for k in kafelki])}")
    return wybrane


def _pdf(p: Praca, cel: Path, o: Obraz) -> None:
    from openkamil import panele_raport

    panele_raport.zapisz(cel, o, en=p.en)


def _czytaj(p: Praca, a: dict) -> str | tuple[str, bytes, str]:
    from openkamil.narzedzia import _wskaz

    if not (a.get("panel") or "").strip():
        return panele.spis(p.gdzie, panele_rozmowa.watek(p))
    w = panele.znajdz(p.gdzie, a["panel"])
    raport = a.get("raport")
    if raport and raport not in RAPORTY:
        raise BladPamieci('raport: "pdf" albo "obraz"')
    o = panele.obraz(w, _wybor(a), odswiez=bool(a.get("odswiez")))
    o = replace(o, kafelki=_wybrane(o.kafelki, a.get("kafelki")))
    t = "\n".join([_naglowek(o), *(_linia(k, o, W_ODPOWIEDZI) for k in o.kafelki), _DANE])
    if stan := odswiezanie_stan.panelu(p, o):
        t += f"\n{stan}"
    if a.get("uklad"):
        t += f"\n\nUkład do zmiany przez panel_zapisz: {_uklad(o.widok)}"
    if not raport:
        return t
    if raport == "obraz":
        panele_rozmowa.zabierz(p, w.id)
        zapisz = panele_rozmowa.zapisz_obraz
    else:
        zapisz = _pdf
    cel = panele_rozmowa.wolny(p, a.get("plik") or w.nazwa, RAPORTY[raport])
    zapisz(p, cel, o)
    _wskaz(p, cel, "raport z panelu", samo=True)
    if panele_rozmowa.w_rozmowie(p):
        p.panele.setdefault(w.id, None)
    return podglad_plikow.dolacz(
        f"Gotowe: {cel.name}. Plik pójdzie razem z Twoją odpowiedzią; napisz w niej najważniejszą liczbę.\n{t}", [cel]
    )


def _cofnij(p: Praca, a: dict) -> str:
    g, slowa = p.gdzie, listy_slowa.slowa(p)
    if any(_ta(w.nazwa, a["panel"]) for w in panele.moje(g)):
        w = panele.znajdz(g, a["panel"])
    else:
        try:
            w = max((x for x in panele.moje(g, usuniete=True) if _ta(x.nazwa, a["panel"])), key=lambda x: x.zmieniono)
        except ValueError:
            w = panele.znajdz(g, a["panel"])
    return f"Cofnięte: {panele.cofnij(g, w, slowa=slowa)}."


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "panel_zapisz",
            "Ułóż albo zmień panel: ekran w aplikacji z liczbami, wykresami i tabelami, który sam się odświeża i na "
            "który osoba patrzy codziennie („pokazuj mi co rano sprzedaż i zaległe faktury”). Liczy się z list, które "
            "prowadzisz, i z podłączonych baz. Gdy dane są gdzie indziej (poczta, strona, arkusz, program), załóż na "
            "nie listę, ustaw stałe zadanie, które ją uzupełnia (rutyna_zaloz), i podaj jego numer w kafelku.",
            {
                "panel": ("string", True, "nazwa panelu; gdy już jest, zmieniasz go"),
                "kafelki": (
                    _KAFELKI,
                    False,
                    "nowe i zmieniane, w kolejności na ekranie; przy zmianie podaj nazwę i tylko zmieniane pola, reszta "
                    "zostaje. W zapytaniach :od i :do to początek okresu i pierwszy dzień po nim (Data >= :od AND "
                    "Data < :do), :poprz_od i :poprz_do poprzedni okres, :dzis dzisiejszy dzień. Filtr: (:opiekun IS "
                    f"NULL OR Opiekun = :opiekun). Listy w SQLite: {_SQL} Bazy we własnej odmianie SQL. Kwoty zaokrąglij "
                    "i oddaj jako liczby, nieznaną zostaw pustą: panel sam pisze 1 240,00 albo „brak danych”, "
                    "a sumę, która może być pusta, licz przez coalesce(sum(…), 0)",
                ),
                "okres": (
                    _t(enum=list(panele_licz.OKRESY)),
                    False,
                    "jaki okres osoba przełącza na ekranie; brak: miesiac",
                ),
                "filtry": (_FILTRY, False, "wybór na ekranie, bez pytania Ciebie; podane zastępują obecne"),
                "odswiezanie": (
                    "string",
                    False,
                    "kiedy czytać bazy: „codziennie o 7:00”, „o 7:00 i 13:00”, „co 30 minut”; brak: co godzinę",
                ),
                "opis": ("string", False, "jedno zdanie pod tytułem"),
                "zakres": (
                    _t(enum=["osoba", "zespol"]),
                    False,
                    "kto widzi panel; brak: w rozmowie prywatnej osoba, na kanale zespół",
                ),
                "nowa_nazwa": ("string", False, "nowa nazwa panelu"),
                "usun_kafelki": (_TEKSTY, False, "nazwy kafelków"),
                "kolejnosc": (_TEKSTY, False, "nazwy kafelków od pierwszego"),
                "nie_odczytano": (
                    _lista({"kafelek": _t(), "powod": _t("zdanie dla osoby; puste zdejmuje znak")}, "kafelek", "powod"),
                    False,
                    "w stałym zadaniu, gdy nie udało się odczytać danych: kafelek pokaże to zamiast udawać świeże",
                ),
                "usun_panel": ("boolean", False, "true: usuń cały panel"),
            },
            _zapisz,
            "Najpierw sprawdź, co jest w danych (lista_czytaj, baza_schemat). Każdy kafelek odpowiada na coś, o co osoba "
            "zapytała: na jedno pytanie zwykle wystarcza jeden albo dwa. To, co jeszcze mogłoby się przydać, "
            "zaproponuj jednym zdaniem, zamiast dokładać.",
            w_katalogu=True,
            zapisuje=True,
            powtarzalne=True,
            skrot="Ułóż albo zmień panel w aplikacji: liczby, wykresy i tabele, które same się odświeżają.",
        ),
        Narzedzie(
            "panel_czytaj",
            "Odczytaj panel: co teraz pokazuje i czy dane są świeże, także za inny okres albo z filtrem. Zrobi z niego "
            "obraz do rozmowy albo PDF, także w stałym zadaniu („wysyłaj mi to co poniedziałek”). Bez nazwy: jakie są panele.",
            {
                "panel": ("string", False, "nazwa; brak: spis paneli"),
                "dzien": ("string", False, "RRRR-MM-DD, dowolny dzień z okresu, który ma być widać; brak: bieżący"),
                "filtry": ({"type": "object"}, False, 'wartości filtrów, np. {"opiekun": "Anna"}'),
                "odswiez": ("boolean", False, "true: przeczytaj też bazy od nowa"),
                "uklad": ("boolean", False, "true: pokaż zapytania i ustawienia kafelków, przed zmianą panelu"),
                "kafelki": (
                    _TEKSTY,
                    False,
                    "tylko te kafelki, np. gdy na kanale ktoś pyta o jedną liczbę; brak: wszystkie",
                ),
                "raport": (
                    _t(enum=list(RAPORTY)),
                    False,
                    "plik do tej odpowiedzi: obraz widać od razu w rozmowie, także na telefonie; pdf do wysłania dalej",
                ),
                "plik": ("string", False, "nazwa pliku; brak: nazwa panelu"),
            },
            _czytaj,
            w_katalogu=True,
            czyta=True,
            skrot="Odczytaj panel z danymi albo zrób z niego raport: PDF lub obraz.",
        ),
        Narzedzie(
            "panel_cofnij",
            "Cofnij ostatnią zmianę panelu albo przywróć usunięty panel. Kolejne wywołanie cofa wcześniejszą zmianę.",
            {"panel": ("string", True, "nazwa panelu")},
            _cofnij,
            w_katalogu=True,
            zapisuje=True,
            powtarzalne=True,
        ),
    ]
