"""Panele: liczby, wykresy i tabele, na które człowiek patrzy codziennie, np. sprzedaż i zaległe faktury.

Kamil układa panel raz, na zwykłą prośbę. Potem liczy go program, bez modelu: z list (listy.py), z podłączonych baz
(bazy/) i z tego, co na listę przynosi stałe zadanie.

- Listy czytamy przy każdym otwarciu, bazy o porze odświeżania. Każdy kafelek pamięta ostatni udany odczyt i jego
  godzinę. Gdy następny się nie uda, dane zostają, a kafelek mówi, czego i kiedy nie udało się odczytać.
- Okres i filtry zmienia człowiek na ekranie. To te same zapytania z innymi wartościami (panele_licz.py).
- Panel liczy się oczami tego, kto go ogląda: panel zespołu widzi tylko listy zespołu i bazy udostępnione zespołowi,
  a prywatny to, co jego właściciel.
- Każdą zmianę da się cofnąć przez `listy.DNI_COFANIA` dni.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from collections import defaultdict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple

from sqlalchemy import delete, false, or_, select

from openkamil import dane, listy, listy_slowa, pamiec, panele_licz, rutyny, seria
from openkamil.bazy import silniki, sql
from openkamil.bazy.polaczenia import BladBazy, bazy
from openkamil.db.modele import Lista, Panel, WersjaPanelu
from openkamil.db.polaczenie import sesja
from openkamil.listy import _json, _teraz, _utc
from openkamil.pamiec import WLASCICIEL, WSPOLNE, BladPamieci, Gdzie
from openkamil.rutyny.pora import CO_MINUT, Pora, strefa_tz

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from openkamil.panele_licz import Okres

log = logging.getLogger(__name__)

PANEL = r"(?:panel|pulpit|dashboard)\w*"  # do dla_zespolu.wprost: „panel sprzedaży dla zespołu”
MAX_PANELI = 100
MAX_KAFELKOW = 16
MAX_FILTROW = 4
MAX_WERSJI = 50
MAX_HTML = 200_000
NAPRAWA = timedelta(minutes=15)  # po nieudanym odczycie bazy próbujemy znowu tak szybko
ROWNOLEGLE = 4  # baz naraz
PROBY = 3
CO_GODZINE = Pora(CO_MINUT, co=60)
WYKRESY = ("linia", "slupki", "paski")
KTO_WIDZI = {"osoba": "widzi go tylko ta osoba", "zespol": "widzi go cały zespół"}
_JAKO = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
_OPCJE = ":"  # tak zaczyna się w wynikach miejsce na wartości filtra; nazwa kafelka nigdy
_ZAPIS = threading.Lock()
_W_TLE = threading.Lock()


@dataclass(frozen=True)
class Widok:
    id: int
    zakres: str
    klucz: str
    zespol: str | None
    nazwa: str
    tresc: dict[str, Any]
    wyniki: dict[str, Any]
    autor: str | None
    nastepna: datetime | None
    zmieniono: datetime
    usuniety: datetime | None = None

    @property
    def kafelki(self) -> list[dict]:
        return self.tresc["kafelki"]


@dataclass(frozen=True)
class Wybor:
    """Co człowiek wybrał na ekranie: dzień z okresu, który chce zobaczyć (None: bieżący), i wartości filtrów."""

    dzien: date | None = None
    filtry: Mapping[str, str] = field(default_factory=dict)


# --- kto widzi --------------------------------------------------------------------------------------------------------


def _widoczne(g: Gdzie):  # noqa: ANN202
    if g.zewnetrzna:
        return false()
    zespol = Panel.zakres == "zespol"
    if g.zespol is not None:
        zespol = zespol & Panel.klucz.in_([g.zespol, WSPOLNE])
    if not g.tylko_osoba():
        return zespol
    return or_(zespol, (Panel.zakres == "osoba") & Panel.klucz.in_(listy._osoby(g)))


def _widok(x: Panel) -> Widok:
    nastepna, usuniety = x.nastepna and _utc(x.nastepna), x.usuniety and _utc(x.usuniety)
    tresc, wyniki = json.loads(x.tresc), json.loads(x.wyniki)
    return Widok(
        x.id, x.zakres, x.klucz, x.zespol, x.nazwa, tresc, wyniki, x.autor, nastepna, _utc(x.zmieniono), usuniety
    )


def moje(g: Gdzie, *, usuniete: bool = False) -> list[Widok]:
    """Panele widoczne w tym zleceniu, po nazwie."""
    q = select(Panel).where(_widoczne(g), Panel.usuniety.is_not(None) if usuniete else Panel.usuniety.is_(None))
    with sesja() as s:
        return sorted((_widok(x) for x in s.scalars(q)), key=lambda w: (seria.klucz(w.nazwa), w.id))


def spis(g: Gdzie, watek: str = "") -> str:
    """`watek`: ślad tej rozmowy (panele_rozmowa.py); po nim widać, o którym panelu mowa w „dodaj porównanie”."""
    panele = moje(g)
    t = "\n".join(
        f"- „{w.nazwa}”{' (z tej rozmowy)' if watek and w.tresc.get('watek') == watek else ''}: {KTO_WIDZI[w.zakres]}. Kafelki: {', '.join(k['nazwa'] for k in w.kafelki)}."
        for w in panele
    )
    t = t or "Nie widać tu żadnego panelu. Nowy zakłada panel_zapisz."
    if g.tylko_osoba() or g.zewnetrzna:
        return t
    return t + "\nTu widać tylko panele zespołu, bo tę rozmowę czytają też inni."


def znajdz(g: Gdzie, nazwa: str, *, usuniete: bool = False) -> Widok:
    panele = moje(g, usuniete=usuniete)
    pasuja = [w for w in panele if seria.klucz(w.nazwa) == seria.klucz(nazwa)]
    if g.tylko_osoba():  # w rozmowie prywatnej bliższy jest własny panel
        pasuja.sort(key=lambda w: w.zakres != "osoba")
    if pasuja:
        return pasuja[0]
    nazwy = ", ".join(f"„{w.nazwa}”" for w in panele)
    raise BladPamieci(f"nie widać tu panelu „{nazwa}”. " + (f"Są: {nazwy}" if nazwy else "Nowy zakłada panel_zapisz"))


def _zakres(g: Gdzie, chciany: str | None, slowa: Iterable[str], nazwa: str) -> str:
    """Czyj będzie panel. W rozmowie prywatnej panel zespołu powstaje tylko na słowa osoby, tak jak wspólna lista."""
    if chciany not in (None, "", "osoba", "zespol"):
        raise BladPamieci('zakres to "osoba" albo "zespol"')
    if g.zewnetrzna:
        raise BladPamieci("tę rozmowę czytają osoby spoza zespołu, więc panelu tu nie ma")
    if chciany == "osoba" and not g.tylko_osoba():
        raise BladPamieci(
            "tę rozmowę czytają też inni. Panel tylko dla jednej osoby powstaje w rozmowie prywatnej z Tobą"
        )
    if g.zespol is None:
        return chciany or "osoba"
    slowa = tuple(slowa)
    zakres, _ = pamiec.zakres_zapisu(g, chciany or "zespol", slowa, rzecz=PANEL)
    if zakres == "osoba" and chciany == "zespol" and g.tylko_osoba():
        raise BladPamieci(
            f"nic nie zapisałem: to rozmowa prywatna, a osoba nie powiedziała, że panel „{nazwa}” ma widzieć zespół. "
            "Zapytaj ją (pytania_zadaj) albo zrób panel tylko dla niej (zakres osoba)"
        )
    if zakres == "ograniczony" or (zakres == "osoba" and not g.tylko_osoba()):
        raise BladPamieci(
            "nic nie zapisałem: panel jest jednej osoby albo całego zespołu, a to rozmowa zamknięta. Zaproponuj osobie, "
            "żeby poprosiła o niego w rozmowie prywatnej z Tobą, albo na otwartym kanale, gdy ma go widzieć zespół"
        )
    return zakres


def _wolno_zmienic(g: Gdzie, w: Widok, slowa: Iterable[str]) -> None:
    if w.zakres != "zespol":
        return
    if listy_slowa.wolno(g, listy.Widok(0, "zespol", "", w.nazwa, "", (), (), w.zmieniono), slowa):
        return
    raise BladPamieci(
        f"nic nie zmieniłem: panel „{w.nazwa}” widzi cały zespół, a w tej rozmowie osoba nie wskazała tego panelu. "
        f"Zapytaj ją przez pytania_zadaj, z nazwą panelu „{w.nazwa}” i z tym, że zmianę zobaczy cały zespół, albo zrób "
        "jej własny panel (zakres osoba)"
    )


def _oczy(w: Widok) -> Gdzie:
    return _oczy_zakresu(w.zakres, w.klucz, w.zespol if w.zakres == "osoba" else w.klucz)


def _oczy_zakresu(zakres: str, klucz: str, zespol: str | None) -> Gdzie:
    return Gdzie(klucz, zespol, prywatna=True) if zakres == "osoba" else Gdzie("", zespol)


# --- układanie treści -------------------------------------------------------------------------------------------------


def _tekst(v: object, co: str, ile: int) -> str:
    t = " ".join(str(v or "").split())
    if len(t) > ile:
        raise BladPamieci(f"{co}: najwyżej {ile} znaków")
    return t


def _teksty(v: object) -> list[str]:
    return [str(x) for x in ([v] if isinstance(v, str) else v or []) if str(x).strip()]


def _pola_kafelka(k: dict) -> dict:
    """Kafelek po zmianie: tylko znane pola, każde sprawdzone."""
    rodzaj = k.get("rodzaj")
    if rodzaj not in panele_licz.RODZAJE:
        raise BladPamieci(f"rodzaj to jeden z: {', '.join(panele_licz.RODZAJE)}")
    w: dict[str, Any] = {"nazwa": k["nazwa"], "rodzaj": rodzaj}
    if rodzaj in panele_licz.Z_ZAPYTANIEM:
        w["zapytanie"] = str(k.get("zapytanie") or "").strip().rstrip(";").strip()
        if not w["zapytanie"]:
            raise BladPamieci("podaj zapytanie (SELECT)")
        panele_licz.sprawdz_zapis_liczb(w["zapytanie"])
        if k.get("baza"):
            w["baza"] = _tekst(k["baza"], "baza", 60)
    elif not str(k.get("tekst") or "").strip():
        raise BladPamieci("podaj tekst")
    if k.get("rutyna"):
        w["rutyna"] = int(k["rutyna"])
    for pole, ile in (("jednostka", 12), ("porownanie", 60)):
        if k.get(pole):
            w[pole] = _tekst(k[pole], pole, ile)
    if k.get("dobrze"):
        if k["dobrze"] not in ("wiecej", "mniej"):
            raise BladPamieci('dobrze to "wiecej" albo "mniej"')
        w["dobrze"] = k["dobrze"]
    if rodzaj == "tekst":
        w["tekst"] = str(k["tekst"]).strip()[:4000]
    if rodzaj == "wykres":
        w["wykres"] = k.get("wykres") or "linia"
        if w["wykres"] not in WYKRESY:
            raise BladPamieci(f"wykres to jeden z: {', '.join(WYKRESY)}")
    if rodzaj == "postep" and k.get("cel") is not None:
        w["cel"] = panele_licz._liczba(k["cel"])
    if rodzaj == "tabela" and k.get("suma"):
        w["suma"] = _teksty(k["suma"])
    if rodzaj == "widok":
        w["html"] = str(k.get("html") or "")
        if not w["html"].strip() or len(w["html"]) > MAX_HTML:
            raise BladPamieci(f"podaj html (cała strona w jednym tekście, do {MAX_HTML} znaków)")
    if p := k.get("przycisk"):
        if not isinstance(p, dict) or not p.get("napis") or not p.get("prosba"):
            raise BladPamieci('przycisk: {"napis": "Poproś o przypomnienia", "prosba": "co masz wtedy zrobić"}')
        w["przycisk"] = {"napis": _tekst(p["napis"], "napis", 40), "prosba": str(p["prosba"]).strip()[:1000]}
    return w


def _z_listami(x: dict, stary: Mapping[str, Any] | None) -> dict:
    """To samo zapytanie dalej czyta te same listy, także gdy ktoś zmienił im nazwy."""
    if stary and "listy" in stary and all(x.get(p) == stary.get(p) for p in ("zapytanie", "baza")):
        x["listy"] = stary["listy"]
    return x


def _nazwa(v: object, co: str) -> str:
    n = " ".join(str(v or "").split())
    if not listy.NAZWA.match(n):
        raise BladPamieci(f"{co}: od 2 do 80 znaków, zaczyna się literą albo cyfrą, bez cudzysłowu")
    return n


def _kafelki(stare: list[dict], a: Mapping[str, Any]) -> list[dict]:
    """Kafelki po zmianie: podane pola zastępują obecne, reszta zostaje. Błędy wszystkich naraz."""
    wynik = {seria.klucz(k["nazwa"]): k for k in stare}
    bledy = []
    for nazwa in _teksty(a.get("usun_kafelki")):
        if wynik.pop(seria.klucz(nazwa), None) is None:
            bledy.append(f"usun_kafelki: nie ma kafelka „{nazwa}”; są: {', '.join(k['nazwa'] for k in stare)}")
    for x in a.get("kafelki") or []:
        try:
            if not isinstance(x, dict):
                raise BladPamieci("każdy kafelek to obiekt z nazwą i rodzajem")
            kl = seria.klucz(x.get("nazwa"))
            podane = {p: v for p, v in x.items() if p != "nowa_nazwa"}
            podane["nazwa"] = wynik[kl]["nazwa"] if kl in wynik else _nazwa(x.get("nazwa"), "nazwa kafelka")
            if x.get("nowa_nazwa"):
                podane["nazwa"] = _nazwa(x["nowa_nazwa"], "nazwa kafelka")
            wynik[kl] = _z_listami(_pola_kafelka(wynik.get(kl, {}) | podane), wynik.get(kl))
        except (BladPamieci, ValueError, TypeError) as e:
            nazwa = x.get("nazwa") if isinstance(x, dict) else x
            bledy.append(f"„{nazwa}”: {e}")
    kafelki = list(wynik.values())
    if kolejnosc := [seria.klucz(n) for n in _teksty(a.get("kolejnosc"))]:
        kafelki.sort(key=lambda k: kolejnosc.index(kl) if (kl := seria.klucz(k["nazwa"])) in kolejnosc else 99)
    if len({seria.klucz(k["nazwa"]) for k in kafelki}) < len(kafelki):
        bledy.append("dwa kafelki mają tę samą nazwę")
    if len(kafelki) > MAX_KAFELKOW:
        bledy.append(f"na panelu mieści się {MAX_KAFELKOW} kafelków. Resztę daj na drugi panel")
    if bledy:
        raise BladPamieci("nic nie zapisałem. " + "; ".join(bledy))
    if not kafelki:
        raise BladPamieci("panel potrzebuje choć jednego kafelka. Cały panel usuwa usun_panel: true")
    return kafelki


def _filtry(podane: object) -> list[dict]:
    if not isinstance(podane, list) or len(podane) > MAX_FILTROW:
        raise BladPamieci(f"filtry: lista, najwyżej {MAX_FILTROW}")
    wynik = []
    for x in podane:
        if not isinstance(x, dict) or not x.get("nazwa") or not x.get("jako") or not x.get("zapytanie"):
            raise BladPamieci('filtry: [{"nazwa": "Opiekun", "jako": "opiekun", "zapytanie": "SELECT DISTINCT …"}]')
        if not _JAKO.match(str(x["jako"])) or x["jako"] in panele_licz.CZASOWE:
            raise BladPamieci(f"filtr „{x['nazwa']}”: jako to krótkie słowo z małych liter bez polskich znaków")
        f = {"nazwa": _tekst(x["nazwa"], "nazwa filtra", 40), "jako": x["jako"]}
        f["zapytanie"] = str(x["zapytanie"]).strip().rstrip(";").strip()
        wynik.append(f | ({"baza": _tekst(x["baza"], "baza", 60)} if x.get("baza") else {}))
    if len({f["jako"] for f in wynik}) < len(wynik):
        raise BladPamieci("filtry: każdy ma inne jako")
    return wynik


def pory(tekst: str) -> list[dict]:
    """„codziennie o 7:00”, „co 30 minut”, „o 7:00 i 13:00” → pory do zapisania."""
    from openkamil.rutyny.pora import rozpoznaj

    godziny = re.findall(r"\d{1,2}:\d{2}", tekst)
    if len(godziny) < 2 and (pora := rozpoznaj(tekst)) is not None:
        znalezione = [pora]
    else:
        dni = "w dni robocze" if re.search(r"robocz|weekday", tekst.casefold()) else "codziennie"
        znalezione = [p for g in godziny if (p := rozpoznaj(f"{dni} o {g}"))]
    if not znalezione or any(p.jednorazowa for p in znalezione):
        raise BladPamieci(
            "odswiezanie: na przykład „codziennie o 7:00”, „w dni robocze o 8:00 i 14:00” albo „co 30 minut”"
        )
    return [json.loads(p.json()) for p in znalezione]


def _pory(tresc: Mapping[str, Any]) -> list[Pora]:
    return [Pora.z_json(_json(p)) for p in tresc.get("odswiezanie") or []] or [CO_GODZINE]


def opis_odswiezania(tresc: Mapping[str, Any]) -> str:
    return " i ".join(p.opis() for p in _pory(tresc))


def z_bazy(tresc: Mapping[str, Any]) -> bool:
    return any(x.get("baza") for x in (*tresc["kafelki"], *tresc.get("filtry", [])))


def _nastepna(tresc: Mapping[str, Any], *, blad: bool = False) -> datetime | None:
    if not z_bazy(tresc):
        return None
    teraz = _teraz()
    termin = min(p.nastepna(teraz, tresc["strefa"]) for p in _pory(tresc))
    return min(termin, teraz + NAPRAWA) if blad else termin


# --- liczenie ---------------------------------------------------------------------------------------------------------


def _typ(x: Mapping[str, Any], osoba: str) -> str:
    return bazy().po_nazwie(x["baza"], osoba).typ if x.get("baza") else "sqlite"


def rodzaj_okresu(tresc: Mapping[str, Any]) -> str | None:
    """Okres, który człowiek przełącza na ekranie. None: żadne zapytanie nie patrzy na daty okresu."""
    czasowe = tuple(n for n in panele_licz.CZASOWE if n != "dzis")
    uzyte = any(panele_licz.uzywane(x.get("zapytanie", ""), czasowe) for x in (*tresc["kafelki"], *tresc["filtry"]))
    return (tresc.get("okres") or "miesiac") if uzyte else None


def okres(tresc: Mapping[str, Any], dzien: date | None = None) -> Okres:
    dzis = _teraz().astimezone(strefa_tz(tresc["strefa"])).date()
    return panele_licz.okres(rodzaj_okresu(tresc) or "miesiac", dzis, dzien)


def _znak(x: Mapping[str, Any]) -> str:
    """Skrót tego, od czego zależą dane kafelka: po zmianie zapytania stary wynik już do niego nie pasuje."""
    pola = {p: x.get(p) for p in ("rodzaj", "zapytanie", "baza", "suma", "cel", "jednostka", "listy")}
    return hashlib.sha256(_json(pola).encode()).hexdigest()[:16]


def _miejsce(x: Mapping[str, Any]) -> str:
    return _OPCJE + x["jako"] if "jako" in x else x["nazwa"]


def _dane(x: Mapping[str, Any], w: panele_licz.Surowe) -> Any:
    return panele_licz.opcje(w) if "jako" in x else panele_licz.dane(x, w)


def _z_list(oczy: Gdzie, zadania: list[dict], wartosci: Mapping[str, object]) -> dict[str, Any]:
    """Wynik albo błąd każdego zapytania na listach. Zapisuje w `x["listy"]`, które listy czyta."""
    if not zadania:
        return {}
    widoki = listy.moje(oczy)
    znane, naturalne = {w.id for w in widoki}, {n: w.id for n, w in dane._z_nazwami(widoki)}
    grupy: dict[tuple, list[dict]] = defaultdict(list)
    wynik: dict[str, Any] = {}
    for x in zadania:
        stale = x.get("listy") or {}
        if brak := [n for n, id_ in stale.items() if id_ not in znane]:
            wynik[_miejsce(x)] = _Brak(f"nie widać już listy „{brak[0]}”", "lista", brak[0])
        else:
            grupy[tuple(sorted((n, id_) for n, id_ in stale.items() if naturalne.get(n) != id_))].append(x)
    for stale, grupa in grupy.items():
        with closing(dane.Kopia(widoki, (), [x["zapytanie"] for x in grupa], zapis=False, stale=dict(stale))) as k:
            typy = {t.nazwa: t for t in k.typy()}
            sumy: list[tuple[dict, str, panele_licz.Surowe]] = []
            for x in grupa:
                k.czytane.clear()
                listy._ogranicz(k.c, k._pozwol)
                try:
                    gotowe = panele_licz.wstaw(x["zapytanie"], wartosci)
                    w = k.wykonaj(gotowe, lambda c: listy._wynik(c, listy.MAX_WIERSZY))
                    surowe = panele_licz.Surowe(w.kolumny, w.wiersze, w.wiecej, typy)
                    wynik[_miejsce(x)] = _dane(x, surowe)
                    if "jako" not in x and panele_licz.sumuje(gotowe):
                        sumy.append((wynik[_miejsce(x)], gotowe, surowe))
                    x.setdefault(
                        "listy", {t.nazwa: t.widok.id for n, t in k.tabele.items() if t.widok and n in k.czytane}
                    )
                except BladPamieci as e:
                    wynik[_miejsce(x)] = _Brak(str(e))
            _zaznacz_bez_kwoty(k, sumy)
    return wynik


def _zaznacz_bez_kwoty(k: dane.Kopia, sumy: list[tuple[dict, str, panele_licz.Surowe]]) -> None:
    """Dopisuje `bez_kwoty` do wyników, w których suma albo średnia pominęła puste kwoty. Kopia list jest już zbędna."""
    k.c.set_authorizer(None)
    zmienione = 0
    for t in k.tabele.values() if sumy else ():
        for x in t.kolumny:
            if panele_licz.kwotowa(x):
                kol = dane._q(x.nazwa)
                zmienione += k.c.execute(f"UPDATE {dane._q(t.nazwa)} SET {kol} = 1 WHERE {kol} IS NULL").rowcount  # noqa: S608
    if not zmienione:
        return
    listy._ogranicz(k.c, k._pozwol)
    for wynik, gotowe, surowe in sumy:
        try:
            w = k.wykonaj(gotowe, lambda c: listy._wynik(c, listy.MAX_WIERSZY))
        except BladPamieci:
            continue
        if panele_licz.bez_kwoty(surowe, panele_licz.Surowe(w.kolumny, w.wiersze)):
            wynik["bez_kwoty"] = True


class _Brak(NamedTuple):
    """Czego nie udało się odczytać. `tekst` jest dla Kamila, człowiek dostaje zdanie z ekranu dobrane po `rodzaj`."""

    tekst: str
    rodzaj: str = "zapytanie"
    co: str = ""


def _z_baz(osoba: str, zadania: list[dict], wartosci: Mapping[str, object]) -> dict[str, Any]:
    """Odczyty z baz: jedna baza po kolei, różne naraz."""

    def odczytaj(x: dict) -> Any:
        try:
            pol = bazy().po_nazwie(x["baza"], osoba)
            polecenie = sql.rozbierz(panele_licz.wstaw(x["zapytanie"], wartosci, pol.typ), pol.typ)
            if not polecenie.odczyt:
                return _Brak("zapytanie: tylko odczyt (SELECT albo WITH)")
            w = silniki.odczytaj(pol, polecenie)
            return _dane(x, panele_licz.Surowe(w.kolumny, [tuple(r) for r in w.wiersze], w.ucieto))
        except BladBazy as e:
            return _Brak(str(e), "baza", x["baza"])
        except BladPamieci as e:
            return _Brak(str(e))

    grupy: dict[str, list[dict]] = defaultdict(list)
    for x in zadania:
        grupy[x["baza"]].append(x)
    if not grupy:
        return {}
    with ThreadPoolExecutor(min(ROWNOLEGLE, len(grupy)), thread_name_prefix="panele") as pula:
        czesci = pula.map(lambda grupa: [(_miejsce(x), odczytaj(x)) for x in grupa], grupy.values())
        return dict(p for czesc in czesci for p in czesc)


def _policz(oczy: Gdzie, zadania: list[dict], wartosci: Mapping[str, object]) -> dict[str, Any]:
    z_list = _z_list(oczy, [x for x in zadania if not x.get("baza")], wartosci)
    return z_list | _z_baz(oczy.osoba, [x for x in zadania if x.get("baza")], wartosci)


def _zadania(tresc: Mapping[str, Any]) -> list[dict]:
    return [x for x in (*tresc["kafelki"], *tresc["filtry"]) if x.get("zapytanie")]


def _wartosci(tresc: Mapping[str, Any], o: Okres, filtry: Mapping[str, object]) -> dict[str, object]:
    return panele_licz.daty(o) | {f["jako"]: filtry.get(f["jako"]) for f in tresc["filtry"]}


def _wpis(x: Mapping[str, Any], wynik: Any, o: Okres, stary: Mapping[str, Any] | None) -> dict[str, Any]:
    """Co zapamiętać po odczycie. Nieudany zostawia ostatnie dobre dane i ich godzinę."""
    kiedy = _teraz().isoformat(timespec="seconds")
    stary = stary if stary and stary["q"] == _znak(x) else {}
    if isinstance(wynik, _Brak):
        return {**stary, "q": _znak(x), "blad": {**wynik._asdict(), "kiedy": kiedy}}
    return {"q": _znak(x), "od": o.od.isoformat(), "kiedy": kiedy, "dane": wynik}


# --- zapis ------------------------------------------------------------------------------------------------------------


def _czyj(g: Gdzie, w: Widok | None, zakres: str) -> tuple[str, str | None, Gdzie]:
    """Klucz, zespół i oczy panelu po tej zmianie. Panel zespołu widzi tylko to, co zespół."""
    if zakres == "osoba":
        if w is not None and w.zakres == "osoba":
            return w.klucz, w.zespol, _oczy(w)
        return g.osoba, g.zespol, _oczy_zakresu("osoba", g.osoba, g.zespol)
    klucz = w.klucz if w is not None and w.zakres == "zespol" else g.zespol or WSPOLNE
    return klucz, None, _oczy_zakresu("zespol", klucz, g.zespol)


def _klucz_zespolu(tresc: Mapping[str, Any], obecny: str) -> str:
    """W aplikacji widać listy wszystkich zespołów, a panel zespołu pokazuje dane tylko jednego."""
    numery = {id_ for x in _zadania(tresc) for id_ in (x.get("listy") or {}).values()}
    with sesja() as s:
        klucze = set(s.scalars(select(Lista.klucz).where(Lista.id.in_(numery)))) - {WSPOLNE}
    if len(klucze) > 1:
        raise BladPamieci(
            "nic nie zapisałem: te listy należą do różnych zespołów. Zrób osobny panel dla każdego zespołu"
        )
    return klucze.pop() if klucze else obecny


def _sprawdz_zadania(g: Gdzie, kafelki: list[dict], stare: list[dict]) -> None:
    """Kafelek może mówić, że dane przynosi stałe zadanie: tylko takie, które ta osoba sama widzi."""
    byly = {k.get("rutyna") for k in stare}
    widac = {r["id"] for r in rutyny.lista(None if g.osoba == WLASCICIEL else g.osoba)}
    for k in kafelki:
        if (nr := k.get("rutyna")) and nr not in byly and nr not in widac:
            raise BladPamieci(f"„{k['nazwa']}”: nie widać tu stałego zadania nr {nr}. Numery daje rutyny_lista")


class Zapis(NamedTuple):
    widok: Widok
    nowy: bool


def zapisz(g: Gdzie, w: Widok | None, a: Mapping[str, Any], *, slowa: Iterable[str], strefa: str) -> Zapis:
    """Nowy panel (`w` None) albo zmiana: podane pola zastępują obecne. Najpierw liczy zmienione kafelki, a gdy któryś
    nie działa, nic nie zapisuje i mówi o wszystkich naraz."""
    slowa = tuple(slowa)
    nazwa = _nazwa((a.get("nowa_nazwa") if w else None) or (w.nazwa if w else a.get("panel")), "nazwa panelu")
    if w is None or (a.get("zakres") and a["zakres"] != w.zakres):
        zakres = _zakres(g, a.get("zakres"), slowa, nazwa)
    else:
        zakres = w.zakres
    if w is not None:
        _wolno_zmienic(g, w, slowa)
    for _ in range(PROBY):
        if (zapisany := _sprobuj(g, w, a, zakres, nazwa, strefa)) is not None:
            return Zapis(zapisany, w is None)
        w = znajdz_numer(g, w.id) if w else None
    raise BladPamieci(f"nic nie zapisałem: ktoś właśnie zmienia panel „{nazwa}”. Spróbuj jeszcze raz za chwilę")


def _nowa_tresc(w: Widok | None, a: Mapping[str, Any], strefa: str) -> dict[str, Any]:
    tresc: dict[str, Any] = json.loads(_json(w.tresc)) if w else {"strefa": strefa, "filtry": [], "kafelki": []}
    if w is None and a.get("_watek"):  # skąd jest panel; dokłada to program (panele_rozmowa.py), nie model
        tresc["watek"] = a["_watek"]
    if a.get("opis") is not None:
        tresc["opis"] = _tekst(a["opis"], "opis", 300)
    if a.get("okres"):
        if a["okres"] not in panele_licz.OKRESY:
            raise BladPamieci(f"okres to jeden z: {', '.join(panele_licz.OKRESY)}")
        tresc["okres"] = a["okres"]
    if a.get("odswiezanie"):
        tresc["odswiezanie"] = pory(str(a["odswiezanie"]))
    if a.get("filtry") is not None:
        stare = {f["jako"]: f for f in tresc["filtry"]}
        tresc["filtry"] = [_z_listami(f, stare.get(f["jako"])) for f in _filtry(a["filtry"])]
    tresc["kafelki"] = _kafelki(tresc["kafelki"], a)
    return tresc


def _sprobuj(g: Gdzie, w: Widok | None, a: Mapping[str, Any], zakres: str, nazwa: str, strefa: str) -> Widok | None:
    tresc = _nowa_tresc(w, a, strefa)
    _sprawdz_zadania(g, tresc["kafelki"], w.kafelki if w else [])
    klucz, zespol, oczy = _czyj(g, w, zakres)
    inne_oczy = w is None or w.zakres != zakres
    zadania = _zadania(tresc)
    stare = {} if inne_oczy else {v["q"]: v for v in w.wyniki.values()}
    for x in zadania:
        if x.get("baza") and _znak(x) not in stare:
            bazy().po_nazwie(x["baza"], g.osoba if zakres == "osoba" else "")  # cudzej ani niewspólnej bazy tu nie ma
    o = okres(tresc)
    do_policzenia = [x for x in zadania if _znak(x) not in stare]
    if inne_oczy:
        for x in do_policzenia:
            x.pop("listy", None)
    policzone = _policz(oczy, do_policzenia, _wartosci(tresc, o, {}))
    if bledy := [f"„{x['nazwa']}”: {v.tekst}" for x in do_policzenia if isinstance(v := policzone[_miejsce(x)], _Brak)]:
        uwaga = " Panel zespołu widzi tylko listy zespołu i bazy udostępnione zespołowi." if zakres == "zespol" else ""
        raise BladPamieci("nic nie zapisałem. " + " ".join(f"{b.rstrip('.')}." for b in bledy) + uwaga)
    wyniki = {}
    for x in zadania:
        n = _miejsce(x)
        wyniki[n] = _wpis(x, policzone[n], o, None) if n in policzone else stare[_znak(x)]
    _nie_odczytano(tresc, wyniki, a.get("nie_odczytano"))
    if zakres == "zespol":
        klucz = _klucz_zespolu(tresc, klucz)
    return _zapisz_panel(
        g, w, Panel(zakres=zakres, klucz=klucz, zespol=zespol, nazwa=nazwa, tresc=_json(tresc)), tresc, wyniki
    )


def _nie_odczytano(tresc: Mapping[str, Any], wyniki: dict[str, Any], podane: object) -> None:
    """Stałe zadanie mówi, że dziś nie miało skąd wziąć danych do kafelka. Pusty powód zdejmuje znak."""
    nazwy = {seria.klucz(k["nazwa"]): k["nazwa"] for k in tresc["kafelki"]}
    for x in podane or []:
        nazwa = nazwy.get(seria.klucz(x.get("kafelek"))) if isinstance(x, dict) else None
        if nazwa is None:
            raise BladPamieci(
                f'nie_odczytano: [{{"kafelek": "…", "powod": "…"}}]; kafelki: {", ".join(nazwy.values())}'
            )
        wpis = {p: v for p, v in wyniki.get(nazwa, {"q": ""}).items() if p != "blad"}
        if powod := _tekst(x.get("powod"), "powod", 200):
            wpis["blad"] = {
                "tekst": powod,
                "rodzaj": "odczyt",
                "co": "",
                "kiedy": _teraz().isoformat(timespec="seconds"),
            }
        wyniki[nazwa] = wpis


def _stan(x: Panel) -> str:
    pola = {p: getattr(x, p) for p in ("nazwa", "zakres", "klucz", "zespol")}
    return _json({**pola, "tresc": json.loads(x.tresc)})


def _zajeta(s: Session, p: Panel, id_: int | None) -> bool:
    q = select(Panel.nazwa).where(
        Panel.zakres == p.zakres, Panel.klucz == p.klucz, Panel.usuniety.is_(None), Panel.id != (id_ or 0)
    )
    return seria.klucz(p.nazwa) in {seria.klucz(n) for n in s.scalars(q)}


def _zapisz_panel(g: Gdzie, w: Widok | None, p: Panel, tresc: dict, wyniki: dict) -> Widok | None:
    with _ZAPIS, sesja() as s:
        if _zajeta(s, p, w.id if w else None):
            raise BladPamieci(f"nic nie zapisałem: panel „{p.nazwa}” już jest. Zmień go albo wybierz inną nazwę")
        if w is None:
            if len(list(s.scalars(select(Panel.id).where(Panel.usuniety.is_(None))))) >= MAX_PANELI:
                raise BladPamieci(f"paneli jest już {MAX_PANELI}. Usuń niepotrzebne (panel_zapisz z usun_panel)")
            x = Panel(autor=g.osoba)
            s.add(x)
        else:
            x = s.get(Panel, w.id, with_for_update=True)
            if x is None or x.usuniety or _utc(x.zmieniono) != w.zmieniono:
                return None
            if _stan(x) != _stan(p):  # samo nie_odczytano niczego w panelu nie zmienia, więc nie ma czego cofać
                _zapamietaj(s, x, g.osoba, "zmiana")
        x.nazwa, x.zakres, x.klucz, x.zespol, x.tresc = p.nazwa, p.zakres, p.klucz, p.zespol, p.tresc
        x.wyniki, x.nastepna, x.zmieniono = _json(wyniki), _nastepna(tresc), _teraz()
        s.flush()
        return _widok(x)


def _zapamietaj(s: Session, x: Panel, autor: str, opis: str) -> None:
    s.add(WersjaPanelu(panel=x.id, autor=autor, kiedy=_teraz(), opis=opis, przed=_stan(x)))
    s.flush()
    stare = select(WersjaPanelu.id).where(WersjaPanelu.panel == x.id).order_by(WersjaPanelu.id.desc())
    if za_duzo := list(s.scalars(stare.offset(MAX_WERSJI))):
        s.execute(delete(WersjaPanelu).where(WersjaPanelu.id.in_(za_duzo)))


def znajdz_numer(g: Gdzie, id_: int, *, usuniete: bool = False) -> Widok:
    for w in moje(g, usuniete=usuniete):
        if w.id == id_:
            return w
    raise BladPamieci("tego panelu już nie ma")


def usun(g: Gdzie, w: Widok, *, slowa: Iterable[str]) -> None:
    _wolno_zmienic(g, w, slowa)
    with _ZAPIS, sesja() as s:
        x = s.get(Panel, w.id, with_for_update=True)
        if x is not None and x.usuniety is None:
            x.usuniety, x.nastepna, x.zmieniono, x.autor = _teraz(), None, _teraz(), x.autor or g.osoba


def cofnij(g: Gdzie, w: Widok, *, slowa: Iterable[str]) -> str:
    """Usunięty panel wraca, a istniejący wraca do stanu sprzed ostatniej zmiany. Kolejne wywołanie cofa wcześniejszą."""
    _wolno_zmienic(g, w, slowa)
    with _ZAPIS, sesja() as s:
        x = s.get(Panel, w.id, with_for_update=True)
        if x is None:
            raise BladPamieci("tego panelu już nie ma")
        if x.usuniety is not None:
            if _zajeta(s, x, x.id):
                raise BladPamieci(f"nic nie przywróciłem: jest już inny panel „{x.nazwa}”. Najpierw zmień mu nazwę")
            x.usuniety, opis = None, f"panel „{x.nazwa}” wrócił"
        else:
            q = select(WersjaPanelu).where(WersjaPanelu.panel == x.id).order_by(WersjaPanelu.id.desc()).limit(1)
            if (wersja := s.scalar(q)) is None:
                raise BladPamieci(
                    f"przy panelu „{x.nazwa}” nie ma już zmian do cofnięcia. Cały panel usuwa panel_zapisz z usun_panel"
                )
            stan = json.loads(wersja.przed)
            x.nazwa, x.zakres, x.klucz, x.zespol = (stan[p] for p in ("nazwa", "zakres", "klucz", "zespol"))
            x.tresc = _json(stan["tresc"])
            if _zajeta(s, x, x.id):
                raise BladPamieci(f"nic nie cofnąłem: jest już inny panel „{x.nazwa}”. Najpierw zmień mu nazwę")
            s.delete(wersja)
            opis = f"panel „{x.nazwa}” jest taki jak przed ostatnią zmianą"
        x.zmieniono = _teraz()
        x.nastepna = _nastepna(json.loads(x.tresc))
        s.flush()
        w = _widok(x)
    _odczytaj(w, wszystko=False)
    return opis


# --- odczyt -----------------------------------------------------------------------------------------------------------


@dataclass
class Kafelek:
    """Kafelek do pokazania. `kiedy`: z której chwili są dane, `blad`: czemu nie są świeższe."""

    tresc: dict[str, Any]
    dane: Any = None
    kiedy: datetime | None = None
    blad: dict[str, Any] | None = None


@dataclass
class Obraz:
    widok: Widok
    okres: Okres | None
    kafelki: list[Kafelek]
    filtry: list[dict[str, Any]]  # nazwa, jako, opcje, wybrane
    odczytano: datetime
    nastepna: datetime | None


def _wybrane(w: Widok, filtry: Mapping[str, str]) -> dict[str, object]:
    """Wartości z filtrów: tylko takie, które są do wyboru."""
    wynik = {}
    for f in w.tresc["filtry"]:
        if (v := filtry.get(f["jako"])) in (None, ""):
            continue
        opcje = {str(o): o for o in w.wyniki.get(_miejsce(f), {}).get("dane") or []}
        if v not in opcje:
            raise BladPamieci(f"filtr „{f['nazwa']}”: nie ma „{v}”. Do wyboru: {', '.join(list(opcje)[:20])}")
        wynik[f["jako"]] = opcje[v]
    return wynik


def _inne_niz_zwykle(x: Mapping[str, Any], wartosci: Mapping[str, object], zwykle: Mapping[str, object]) -> bool:
    zmienione = tuple(n for n, v in wartosci.items() if v != zwykle[n])
    return bool(zmienione) and bool(panele_licz.uzywane(x["zapytanie"], zmienione))


def _odczytaj(w: Widok, *, wszystko: bool) -> Widok:
    """Zwykły widok (bieżący okres, bez filtrów): listy zawsze, bazy tylko nieodczytane jeszcze w tym okresie albo
    `wszystko`. Zapamiętuje, co się zmieniło."""
    o = okres(w.tresc)

    def czeka(x: dict) -> bool:
        wpis = w.wyniki.get(_miejsce(x))
        nieaktualny = not wpis or wpis["q"] != _znak(x) or (wpis.get("od") != o.od.isoformat() and "blad" not in wpis)
        return wszystko or not x.get("baza") or nieaktualny

    zadania = [x for x in _zadania(w.tresc) if czeka(x)]
    policzone = _policz(_oczy(w), zadania, _wartosci(w.tresc, o, {}))
    nowe = dict(w.wyniki)
    for x in zadania:
        n = _miejsce(x)
        stary = w.wyniki.get(n) or {}
        wpis = _wpis(x, policzone[n], o, stary)
        if (blad := stary.get("blad")) and blad["rodzaj"] == "odczyt" and stary["q"] == _znak(x):
            wpis.setdefault("blad", blad)  # to zgłosiło stałe zadanie i ono (albo nowy wpis na liście) to zdejmuje
        nowe[n] = wpis
    bazy_zawiodly = any(x.get("baza") and "blad" in nowe[_miejsce(x)] for x in zadania)
    z_baz = any(x.get("baza") for x in zadania)
    with _ZAPIS, sesja() as s:
        x = s.get(Panel, w.id)
        if x is not None and x.usuniety is None and x.tresc == _json(w.tresc):
            if z_baz:
                x.nastepna = _nastepna(w.tresc, blad=bazy_zawiodly)
            if z_baz or {n: v.get("dane") for n, v in nowe.items()} != {n: v.get("dane") for n, v in w.wyniki.items()}:
                x.wyniki = _json(nowe)
            s.flush()
            return replace(_widok(x), wyniki=nowe)
    return replace(w, wyniki=nowe)


def _stale_zadanie(k: Mapping[str, Any]) -> dict | None:
    if not k.get("rutyna"):
        return None
    return rutyny.jedna(k["rutyna"]) or dict.fromkeys(("aktywna", "ostatnio", "wynik", "nastepna")) | {"nazwa": ""}


def _z_zadania(k: Kafelek, r: Mapping[str, Any], zmiana_listy: datetime | None) -> None:
    """Dane przynosi stałe zadanie, więc są tak świeże jak jego ostatnie udane uruchomienie."""
    ostatnio = datetime.fromisoformat(r["ostatnio"]) if r["ostatnio"] else None
    if r["wynik"] in ("ok", "bez_zmian"):
        k.kiedy = ostatnio
    else:
        k.kiedy = zmiana_listy
        if r["wynik"] and k.blad is None and (zmiana_listy is None or (ostatnio and ostatnio > zmiana_listy)):
            k.blad = {"rodzaj": "zadanie", "co": r["nazwa"], "tekst": "", "kiedy": r["ostatnio"]}
    if not r["aktywna"] and k.blad is None and not r.get("zrobione"):
        k.blad = {"rodzaj": "zadanie_stoi", "co": r["nazwa"], "tekst": "", "kiedy": r["ostatnio"]}


def obraz(w: Widok, wybor: Wybor | None = None, *, odswiez: bool = False) -> Obraz:
    """Panel do pokazania. `odswiez`: człowiek kliknął „Odśwież”, więc czytamy też bazy."""
    w = _odczytaj(w, wszystko=odswiez)
    wybor = wybor or Wybor()
    zwykly, o = okres(w.tresc), okres(w.tresc, wybor.dzien)
    filtry = _wybrane(w, wybor.filtry)
    zwykle, wartosci = _wartosci(w.tresc, zwykly, {}), _wartosci(w.tresc, o, filtry)
    inne = [x for x in w.kafelki if x.get("zapytanie") and _inne_niz_zwykle(x, wartosci, zwykle)]
    teraz = _teraz()
    policzone = _policz(_oczy(w), inne, wartosci)
    zmiany = {x.id: _utc(x.zmieniono) for x in listy.moje(_oczy(w))}
    kafelki, terminy = [], [w.nastepna] if w.nastepna else []
    for x in w.kafelki:
        wpis = w.wyniki.get(x["nazwa"]) or {}
        k = Kafelek(x, wpis.get("dane"), blad=wpis.get("blad"))
        k.kiedy = datetime.fromisoformat(wpis["kiedy"]) if "kiedy" in wpis else None
        zmiana_listy = max((zmiany[id_] for id_ in (x.get("listy") or {}).values() if id_ in zmiany), default=None)
        r = _stale_zadanie(x)
        if k.blad and k.blad["rodzaj"] == "odczyt":
            zgloszono = datetime.fromisoformat(k.blad["kiedy"])
            nowsze = [zmiana_listy, datetime.fromisoformat(r["ostatnio"]) if r and r["ostatnio"] else None]
            if any(t and t > zgloszono for t in nowsze):
                k.blad = None
            else:
                k.kiedy = zmiana_listy or k.kiedy
        if x["nazwa"] in policzone:
            wynik = policzone[x["nazwa"]]
            if isinstance(wynik, _Brak):  # dane innego okresu wyglądałyby tu jak te wybrane
                k.dane, k.kiedy, k.blad = None, None, {**wynik._asdict(), "kiedy": teraz.isoformat()}
            else:
                k.dane = wynik
                k.kiedy = teraz if x.get("baza") else k.kiedy
        if r is not None:
            if k.blad is None:
                _z_zadania(k, r, zmiana_listy)
            if r["nastepna"]:
                terminy.append(datetime.fromisoformat(r["nastepna"]))
        kafelki.append(k)
    opcje = [
        {**{p: f[p] for p in ("nazwa", "jako")}, "opcje": w.wyniki.get(_miejsce(f), {}).get("dane") or []}
        | {"wybrane": None if f["jako"] not in filtry else str(filtry[f["jako"]])}
        for f in w.tresc["filtry"]
    ]
    kiedy = [k.kiedy for k in kafelki if k.kiedy and k.blad is None and (k.tresc.get("baza") or k.tresc.get("rutyna"))]
    return Obraz(
        w, o if rodzaj_okresu(w.tresc) else None, kafelki, opcje, min(kiedy, default=teraz), min(terminy, default=None)
    )


# --- zegar, porządki --------------------------------------------------------------------------------------------------


def krok(teraz: datetime) -> int:
    """Z zegara stałych zadań: bazy, na które przyszła pora, czytamy w tle. Zwraca, ile paneli czeka."""
    with sesja() as s:
        q = select(Panel.id).where(Panel.nastepna <= _dla_bazy(s, teraz), Panel.usuniety.is_(None))
        numery = list(s.scalars(q.order_by(Panel.nastepna)))
    if not numery or not _W_TLE.acquire(blocking=False):
        return len(numery)

    def praca() -> None:
        try:
            for id_ in numery:
                _odswiez_w_tle(id_)
        finally:
            _W_TLE.release()

    threading.Thread(target=praca, name="panele", daemon=True).start()
    return len(numery)


def _odswiez_w_tle(id_: int) -> None:
    with sesja() as s:
        x = s.get(Panel, id_)
        w = _widok(x) if x is not None and x.usuniety is None else None
    if w is None:
        return
    try:
        _odczytaj(w, wszystko=True)
    except Exception:  # jeden zepsuty panel nie zatrzymuje reszty
        log.exception("panel %s", id_)
        with _ZAPIS, sesja() as s:
            if (x := s.get(Panel, id_)) is not None:
                x.nastepna = _teraz() + NAPRAWA


def _dla_bazy(s: Session, t: datetime) -> datetime:
    return t.astimezone(UTC).replace(tzinfo=None) if s.get_bind().dialect.name == "sqlite" else t


def _usun_na_dobre(s: Session, numery: list[int]) -> int:
    s.execute(delete(WersjaPanelu).where(WersjaPanelu.panel.in_(numery)))
    return s.execute(delete(Panel).where(Panel.id.in_(numery))).rowcount


def porzadki(teraz: datetime | None = None) -> int:
    """Po `listy.DNI_COFANIA` dniach znikają usunięte panele i stare wersje."""
    with sesja() as s:
        granica = _dla_bazy(s, (teraz or _teraz()) - timedelta(days=listy.DNI_COFANIA))
        s.execute(delete(WersjaPanelu).where(WersjaPanelu.kiedy < granica))
        return _usun_na_dobre(s, list(s.scalars(select(Panel.id).where(Panel.usuniety < granica))))


def usun_osoby(s: Session, osoby: Iterable[str]) -> int:
    """„Usuń moje dane”: prywatne panele osoby razem z wersjami."""
    q = select(Panel.id).where(Panel.zakres == "osoba", Panel.klucz.in_(list(osoby)))
    return _usun_na_dobre(s, list(s.scalars(q)))
