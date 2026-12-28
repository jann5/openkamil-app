"""Kamil uczy się z uwag pisanych zwykłymi słowami („źle to zrobiłeś”, „to nie tak”, „znowu pomyliłeś adres”,
„za długie”).

1. `uwaga(tekst)` rozpoznaje uwagę do wcześniejszej pracy Kamila, także taką, która nie mówi, co poprawić.
2. `dopisek(...)` mówi Kamilowi w tym zleceniu: popraw; gdy nie wiesz co, porównaj swoją odpowiedź z tym, co osoba
   napisała albo zrobiła potem, a jak dalej nie wiesz, zapytaj jednym zdaniem; potem zapisz lekcję, jeśli uwaga
   przyda się przy innych rzeczach. Uwaga do jednej rzeczy zmienia tylko tę rzecz (`na_stale`).
3. Lekcja to fakt z rodzajem „lekcja”: ma zakres (osoba albo zespół), źródło, historię i cofanie jak każdy fakt.
   W rozmowie prywatnej trafia do pamięci osoby (zasada kodu z `pamiec.zakres_zapisu`).
4. `lekcje_do_zlecenia(g, tekst)` wybiera lekcje pasujące do nowego zlecenia; idą do kontekstu przed faktami.
5. Sygnały bez słów uwagi: „Popraw” na karcie szkicu, 👎 przy odpowiedzi Kamila (Kamil pyta jednym zdaniem, co
   poprawić), ta sama prośba drugi raz pod rząd. Podobne zlecenie trzeci raz: Kamil proponuje zapisać procedurę.

Uczenie nie dotyka zgód (zgody są tylko w module zgód) i niczego nie usuwa: lekcja jest zwykłym faktem do cofnięcia.
Słowa o zgodzie („wysyłaj bez pytania”, „od teraz pytaj mnie”) to nie uwaga ani lekcja: obsługuje je `zgody`
(`zgody.rozpoznaj`, `zgody.cofnij_slowami`, zgoda tylko z przycisku albo słów osoby). Lekcji o zgodzie nie zapisze
ani model, ani przegląd, a stara taka lekcja nie trafia do kontekstu.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING

from openkamil import pamiec, pamiec_o_pytaniu, pamiec_tekst, przypiete, zgody
from openkamil.pamiec import Gdzie, WidokFaktu, Zrodlo

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

LEKCJA = "lekcja"
MAX_LEKCJI_W_KONTEKSCIE = 6
BUDZET_LEKCJI = 1500  # znaków w bloku kontekstu

# Uwaga do pracy Kamila. Celowo szeroko: fałszywe trafienie kosztuje tylko dopisek, który model może zignorować.
_UWAGA = re.compile(
    r"(?<!\w)(?:[zź]le|b[lł][eę]dn\w*|niepoprawn\w*|nieprawid[lł]ow\w*)(?!\w)"
    r"|\bnie tak\b|\bto nie to\b|\bnie o to\b|\bnie to mia[lł]\w*|\bnie (?:ten|ta|to|te|tego|tej) \w+"
    r"|pomyli[lł]\w*|pomy[lł]k\w*|\bb[lł][aąeę]d\w*|\bpopraw\w*|\bzn[oó]w\w*|\bznowu\b"
    r"|\bza (?:d[lł]ug|kr[oó]tk|ogóln|ogoln|formaln|sztywn|du[zż]|ma[lł]|wcze[sś]n|p[oó][zź]n)\w*"
    r"|\bzbyt \w+|mia[lł]o by[cć]|powinno by[cć]|powiniene[sś]|mia[lł]e[sś]"
    r"|przecie[zż] (?:m[oó]wi[lł]\w*|pisa[lł]\w*|prosi[lł]\w*)|ile razy|zapomnia[lł]e[sś]|pomin[aą][lł]e[sś]"
    r"|nie zrobi[lł]e[sś]|nie dzia[lł]a|bez sensu|nie rozumiesz|kiepsk\w*|s[lł]ab\w*|do niczego|\bz[lł][yaeo]\b"
    r"|\bz[lł]ego\b|\bz[lł]ej\b|\bz[lł]ym\b|\bnie podoba\w*|👎"
    r"|\b(?:wrong|not right|you messed|too long|too short|again\?)\b",
    re.I,
)
# Uwaga, która sama mówi, jak ma być („miało być…”, „za długie”, adres, liczba): da się z niej od razu wyciągnąć lekcję.
_KONKRETNA = re.compile(
    r"mia[lł]o by[cć]|powinno by[cć]|powiniene[sś]|zamiast|\btylko\b|\bza \w+|\bzbyt \w+|\S+@\S+\.\w+|\d"
    r"|\bpo (?:polsku|angielsku)|\bna (?:ty|pan|pani)\b|\bpodpis\w*|\bnie (?:ten|ta|to|te|tego|tej) \w+",
    re.I,
)
# Prośba o poprawienie cudzego tekstu („popraw ten mail: …”) to zlecenie, nie uwaga do Kamila.
_CUDZY_TEKST = re.compile(
    r"^\s*(?:popraw|sprawd[zź]|przeredaguj)\w*\s+(?:ten|t[eę]|to|m[oó]j|nasz)\b[^\n]{0,60}:", re.I
)


@dataclass(frozen=True)
class Uwaga:
    tekst: str
    konkretna: bool  # mówi, co poprawić; inaczej Kamil wnioskuje z rozmowy albo dopytuje
    powtorka: bool  # „znowu”, „ile razy”: ten sam błąd drugi raz
    szkic: bool = False  # „Popraw” na karcie: uwaga do jednego konkretnego szkicu


def o_zgodzie(tekst: str) -> bool:
    """Słowa o zgodzie na działanie bez pytania albo o jej cofnięciu: sprawa modułu zgód, nie uczenia."""
    z = zgody.rozpoznaj(tekst or "", czyjakolwiek=True)
    # „Zawsze pytaj mnie o kolory” mówi, jak pracować. Zgód dotyczy dopiero, gdy samo o zgodzie wspomina.
    return z is not None and not (z.rzecz and not z.rodzaje and not pamiec_o_pytaniu.O_ZGODZIE.search(z.cytat))


def daje_zgode(tekst: str) -> bool:
    """Czy to słowa, które pozwalają działać bez pytania, albo decyzja o jednej rzeczy z tej rozmowy: tego pamięć nie
    trzyma. Stała prośba „zawsze pytaj mnie przed…” zostaje, bo tylko dokłada pytanie (pamiec_o_pytaniu.py)."""
    z = zgody.rozpoznaj(tekst or "", czyjakolwiek=True)
    return z is not None and (z.intencja == zgody.STALA or z.raz) and o_zgodzie(tekst)


def uwaga(tekst: str) -> Uwaga | None:
    """Uwaga do wcześniejszej pracy Kamila albo None. Działa na samych słowach; o tym, czy była wcześniejsza praca,
    decyduje wołający (historia wątku albo rozmowy prywatnej)."""
    t = (tekst or "").strip()
    if not t or len(t) > 1500 or _CUDZY_TEKST.search(t) or not _UWAGA.search(t) or o_zgodzie(t):
        return None
    return Uwaga(
        t,
        konkretna=bool(_KONKRETNA.search(t)),
        powtorka=bool(re.search(r"\bzn[oó]w\w*|\bznowu\b|ile razy|kolejny raz|again", t, re.I)),
    )


# Reakcje, które znaczą „źle” (Slack: nazwa bez dwukropków, odcień skóry po „::”; Teams: dislike).
ZLE_REAKCJE = frozenset({"-1", "thumbsdown", "thumbs_down", "dislike", "x", "no_entry_sign", "angry", "rage"})
PYTANIE_PO_REAKCJI = (
    "Widzę 👎 przy mojej odpowiedzi. Co mam poprawić? Wystarczy jedno zdanie, zapamiętam to na przyszłość."
)
# Treść zadania po „Popraw” na karcie szkicu (zgoda.polecenie_poprawki).
_POPRAWKA = re.compile(r"^Popraw szkic „[^\n]*” według mojej uwagi[^\n]*\nUwaga: (.+?)\nPoprzedni szkic", re.S)
_WPIS = re.compile(r"^\[([^\]\n]+)\] ", re.M)
_REAKCJE_WPISU = re.compile(r"reakcje: ([^()]*)\)\s*$")
# Osoba mówi, że tak ma być dalej, albo jak lubi mieć robione.
_NA_DLUZEJ = re.compile(
    r"\bzawsze\b|\bnigdy\b|zapami[eę]t|\bod (?:teraz|dzi[sś]|dzisiaj|jutra)\b|na przysz[lł]o[sś][cć]|w przysz[lł]o[sś]ci"
    r"|nast[eę]pny(?:m|ch) raz|za ka[zż]dym razem|\bdomy[sś]lnie\b|\bstandardowo\b|\bwol(?:[eę]|imy)\b|\blubi(?:[eę]|my)\b"
    r"|\bu nas\b|\b(?:always|never|remember|from now on|going forward|in (?:the )?future|next time|every time"
    r"|by default|i prefer|we prefer|i like|i don['’]?t like)\b",
    re.I,
)
# Osoba mówi wprost, że to na raz: ważniejsze niż wszystko inne.
_NA_RAZ = re.compile(
    r"\btylko (?:tym razem|ten raz|teraz|dzi[sś]|tutaj|tu)\b|\btym razem\b|\bna ten raz\b|\bjednorazowo\b|\bwyj[aą]tkowo\b"
    r"|\bnie (?:zawsze|zapami[eę]tuj|zapisuj tego)\b|\b(?:just this once|only this time|this time|one[- ]off|don['’]?t remember)\b",
    re.I,
)
# Wartość jednej sprawy: kwota, data, numer z ukośnikiem. Nazwę pliku poznajemy po rozszerzeniu (_koncowki).
_WARTOSC = re.compile(
    r"\d(?:[\d .,]*\d)?\s?(?:z[lł]\b|pln\b|eur\b|usd\b|gbp\b|€|\$|£)|[€$£]\s?\d|\b\d{1,6}/\d{4}\b|\b\d{1,2}\.\d{2}(?:\.\d{2,4})?\b|\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{1,2} (?:stycz|lut|mar[zc]|kwie[ct]|maj|czerw|lip|sierp|wrze|pa[zź]dz|listop|grud)\w*",
    re.I,
)
_PLIK = re.compile(r"(?<![@/\w.-])[\w-]+(?:\.[\w-]+)*(\.\w{2,5})\b(?!@)")
PROG_POWTORKI = 0.6  # ta sama prośba drugi raz (część wspólna rdzeni słów)
PROG_PROCEDURY = 0.5
PODOBNYCH_DO_PROCEDURY = 2  # dwa wcześniejsze wątki z podobną prośbą: przy trzecim Kamil proponuje procedurę


def zla_reakcja(nazwa: str | None) -> bool:
    return (nazwa or "").strip(":").split("::")[0].lower() in ZLE_REAKCJE


def _ostatni_wpis_kamila(historia: str) -> str | None:
    """Ostatnia wiadomość w rozmowie (tekst `dziennik.dla_modelu`), jeśli napisał ją Kamil."""
    wpisy = list(_WPIS.finditer(historia or ""))
    if not wpisy or wpisy[-1].group(1) != "Kamil":
        return None
    return historia[wpisy[-1].end() :].strip()


def _podobne(a: str, b: str) -> float:
    za, zb = pamiec_tekst.zbior(a), pamiec_tekst.zbior(b)
    if len(za) < 3 or len(zb) < 3:
        return 0.0
    return len(za & zb) / len(za | zb)


def uwaga_w_rozmowie(
    tekst: str, slowa: Iterable[str] = (), *, byla_praca: bool = True, historia: str = ""
) -> Uwaga | None:
    """Uwaga w tej wiadomości albo sygnał, że poprzednia praca nie trafiła:
    - „Popraw” na karcie szkicu (odrzucony szkic z uwagą),
    - wyjaśnienie wcześniejszej uwagi („źle” → Kamil dopytał → osoba wyjaśnia),
    - odpowiedź na pytanie Kamila po 👎 albo nowa wiadomość po 👎 przy ostatniej odpowiedzi Kamila,
    - ta sama prośba drugi raz pod rząd.

    `slowa`: wiadomości tej osoby, najnowsza pierwsza (pierwsza to ta wiadomość). `byla_praca`: w rozmowie jest
    wcześniejsza odpowiedź Kamila; bez niej nie ma czego poprawiać. `historia`: rozmowa w postaci dla modelu."""
    if (m := _POPRAWKA.search(tekst or "")) is not None:
        if o_zgodzie(m.group(1)):
            return None
        u = uwaga(m.group(1))
        return Uwaga(
            f"Odrzucony szkic, uwaga: {m.group(1).strip()}",
            konkretna=True,
            powtorka=bool(u and u.powtorka),
            szkic=True,
        )
    if not byla_praca or o_zgodzie(tekst):
        return None
    if (u := uwaga(tekst)) is not None:
        return u
    t = (tekst or "").strip()
    poprzednie = list(slowa)[1:2]  # tylko wiadomość tuż przed tą; dawna uwaga to już inna sprawa
    for wczesniej in poprzednie:
        if (u := uwaga(wczesniej)) is not None and not u.konkretna:
            # Osoba wcześniej napisała tylko „źle”, Kamil dopytał, a teraz przychodzi wyjaśnienie.
            return Uwaga(f"{u.tekst}\n{t}", konkretna=True, powtorka=u.powtorka)
    if (kamil := _ostatni_wpis_kamila(historia)) is not None:
        if kamil.startswith(PYTANIE_PO_REAKCJI):
            return Uwaga(f"👎 przy odpowiedzi Kamila; wyjaśnienie: {t}", konkretna=True, powtorka=False)
        if (r := _REAKCJE_WPISU.search(kamil)) and any(zla_reakcja(n) for n in re.findall(r":([^:\s]+):", r.group(1))):
            return Uwaga(f"👎 przy odpowiedzi Kamila, potem: {t}", konkretna=bool(_KONKRETNA.search(t)), powtorka=False)
    for wczesniej in poprzednie:
        if _podobne(t, wczesniej) >= PROG_POWTORKI:
            return Uwaga(f"Osoba powtórzyła prośbę: {t}", konkretna=False, powtorka=False)
    return None


def tresc_uwagi(tekst: str) -> str | None:
    """Sama uwaga człowieka z zadania po „Popraw”, bez podglądu szkicu (to nie są jego słowa). None: inne zlecenie."""
    m = _POPRAWKA.search(tekst or "")
    return m.group(1).strip() if m else None


def poprawka_karty(tekst: str, narzedzie: str) -> bool:
    """Czy to zadanie po „Popraw” na karcie z tego narzędzia."""
    return tresc_uwagi(tekst) is not None and f"\nPoprzedni szkic ({narzedzie}):" in tekst


def na_dluzej(tekst: str) -> bool:
    """Czy osoba sama mówi, że tak ma być także przy następnych rzeczach."""
    return bool(_NA_DLUZEJ.search(tekst or "")) and not _NA_RAZ.search(tekst or "")


def jednej_sprawy(tekst: str) -> bool:
    """Czy treść trzyma się jednej rzeczy: ma nazwę pliku, kwotę, datę albo numer dokumentu."""
    return bool(_WARTOSC.search(tekst or "")) or any(
        m.group(1).lower() in _koncowki() for m in _PLIK.finditer(tekst or "")
    )


@lru_cache(1)
def _koncowki() -> frozenset[str]:
    from openkamil import nagrania, obrazy, wspolne

    return frozenset(
        {".xlsm", ".xml", ".html", ".eml", ".zip", *obrazy.OBRAZY, *nagrania.DZWIEK}.union(*wspolne.TYPY.values())
    )


def padlo(cytat: str, slowa: Iterable[str]) -> bool:
    """Czy te słowa stoją w wiadomościach osoby (całymi wyrazami, bez względu na wielkość liter i przecinki)."""
    c = " ".join(re.findall(r"\w+", (cytat or "").lower()))
    return bool(c) and any(f" {c} " in f" {' '.join(re.findall(r'\w+', (t or '').lower()))} " for t in slowa)


def powtorzona(
    osoba: str, uwaga_osoby: str, *, watek: tuple[str, str, str, str | None] | None = None, autor: str | None = None
) -> bool:
    """Czy ta osoba miała już taką samą uwagę przy innej rzeczy: na karcie innego szkicu albo w innym wątku. Patrzymy
    w to, co OpenKamil i tak trzyma (szkice i rozmowy), więc nie powstaje drugi, niewidoczny zapis uwag.
    `watek`: (kanał, zespół, rozmowa, wątek) tej pracy; ta sama rzecz poprawiana dwa razy to nie powtórka."""
    if len(pamiec_tekst.zbior(uwaga_osoby)) < 3:
        return False
    from sqlalchemy import select

    from openkamil import szkice
    from openkamil.db import sesja
    from openkamil.db.modele import RozmowaAplikacji, Szkic

    od = datetime.now(UTC) - timedelta(days=60)
    with sesja() as s:
        karty = s.execute(
            select(Szkic.uwaga, Szkic.tytul, Szkic.rozmowa, Szkic.watek)
            .where(Szkic.osoba == osoba, Szkic.uwaga.is_not(None), Szkic.utworzono >= od)
            .where(Szkic.uwaga.not_like(f"{szkice.WYCOFANE}%"))
            .order_by(Szkic.id.desc())
            .limit(200)
        ).all()
        # Najświeżej zmieniona rozmowa w aplikacji to ta, w której właśnie padła uwaga.
        okna = (
            s.scalars(
                select(RozmowaAplikacji.dane)
                .where(RozmowaAplikacji.zmieniono >= od)
                .order_by(RozmowaAplikacji.zmieniono.desc())
                .offset(1)
                .limit(50)
            ).all()
            if watek is None and osoba == pamiec.WLASCICIEL
            else ()
        )
    takie = [k for k in karty if _podobne(k.uwaga, uwaga_osoby) >= PROG_POWTORKI]
    if watek is not None:
        if any((k.rozmowa, k.watek) != (watek[2], watek[3]) for k in takie):
            return True
        return podobne_zlecenia(watek[0], watek[1], autor, uwaga_osoby, watek=watek[3]) > 0
    if len({k.tytul for k in takie}) > 1:  # w aplikacji szkic nie ma wątku: różne tytuły to różne rzeczy
        return True
    return any(_podobne(t, uwaga_osoby) >= PROG_POWTORKI for dane in okna for t in _moje_wiadomosci(dane))


def _moje_wiadomosci(dane: str) -> list[str]:
    """Wiadomości człowieka z zapisu rozmowy w aplikacji."""
    try:
        wpisy = json.loads(dane).get("msgs") or []
    except (ValueError, AttributeError):
        return []
    return [str(w.get("tekst") or "") for w in wpisy if isinstance(w, dict) and w.get("kto") == "ty"]


# Po czym widać, że uwaga przyda się przy innych rzeczach (argument `na_stale` narzędzia pamiec_lekcja).
POWODY = ("zawsze", "powtorka", "upodobanie", "dane", "nie")
TYLKO_TA_RZECZ = (
    "to uwaga do tej jednej rzeczy, więc w pamięci nic nie zostało. Popraw tę rzecz i oddaj ją; o pamięci pisz "
    "tylko, gdy osoba prosiła o zapamiętanie. Uwaga zapisze się, gdy ta osoba powie, że tak ma być dalej (podaj wtedy jej słowa w polu cytat), albo gdy "
    "powtórzy ją przy innej rzeczy. Jeśli wynika z niej ogólny sposób pracy, zapisz sam sposób, bez nazwy pliku, "
    "kwoty i daty z tej sprawy."
)


def na_stale(tresc: str, powod: str, wiadomosc: str, *, cytat: str = "", slowa: Iterable[str] = (), znowu=None) -> bool:  # noqa: ANN001
    """Czy uwaga ma zostać na następne zlecenia. Model podaje powód, a kod sprawdza to, co da się sprawdzić:
    słowa osoby („zawsze”, „od teraz”) i powtórkę. Upodobanie i stałe dane wystarczą same, o ile treść nie niesie
    nazwy pliku, kwoty ani daty z jednej sprawy. `znowu`: funkcja sprawdzająca powtórkę (czyta bazę, więc na końcu)."""
    if _NA_RAZ.search(wiadomosc or "") or powod == "nie":
        return False
    if na_dluzej(wiadomosc) or (na_dluzej(cytat) and padlo(cytat, (wiadomosc, *slowa))):
        return True
    if powod in ("upodobanie", "dane") and not jednej_sprawy(tresc):
        return True
    return bool(znowu and znowu())


def pytac_po_reakcji(s, z, zlecajacy: str | None) -> bool:  # noqa: ANN001
    """👎 osoby przy odpowiedzi Kamila w rozmowie, w której ta osoba może odpisać (prowadzi wątek albo to rozmowa
    prywatna), i Kamil jeszcze o to nie pytał. `s`: sesja bazy, `z`: zdarzenie reakcji już w dzienniku."""
    from openkamil.rozmowa import dziennik
    from openkamil.rozmowa.model import Rodzaj

    if z.rodzaj is not Rodzaj.REAKCJA_DODANA or not zla_reakcja(z.reakcja) or z.od_kamila or z.od_bota:
        return False
    if not (z.prywatna or (zlecajacy and z.autor == zlecajacy)):
        return False
    wpisy = [w for w in dziennik.historia(s, z.miejsce) if not w.usunieta]
    cel = next((w for w in wpisy if w.wiadomosc == z.wiadomosc), None)
    if cel is None or not cel.od_kamila:
        return False
    po = wpisy[wpisy.index(cel) + 1 :]
    return not any(w.od_kamila and w.tekst.startswith(PYTANIE_PO_REAKCJI) for w in po)


def podobne_zlecenia(
    kanal: str, zespol: str, autor: str | None, tekst: str, *, watek: str | None, dni: int = 60
) -> int:
    """W ilu innych wątkach (z ostatnich `dni`) ta osoba prosiła o coś podobnego."""
    return len(podobne_watki(kanal, zespol, autor, tekst, watek=watek, dni=dni))


def podobne_watki(
    kanal: str, zespol: str, autor: str | None, tekst: str, *, watek: str | None, dni: int = 60
) -> frozenset[str]:
    """Inne wątki (z ostatnich `dni`), w których ta osoba prosiła o coś podobnego."""
    if not (kanal and zespol and autor) or len(pamiec_tekst.zbior(tekst)) < 3:
        return frozenset()
    from sqlalchemy import select

    from openkamil.db import sesja
    from openkamil.db.modele import ZdarzenieRozmowy as Z

    od = datetime.now(UTC) - timedelta(days=dni)
    with sesja() as s:
        wiersze = s.execute(
            select(Z.watek, Z.tekst)
            .where(Z.kanal == kanal, Z.zespol == zespol, Z.autor == autor, Z.rodzaj == "wiadomosc")
            .where(Z.od_kamila.is_(False), Z.zapisano >= od)
            .order_by(Z.id.desc())
            .limit(500)
        ).all()
    return frozenset(w for w, t in wiersze if w and w != watek and t and _podobne(t, tekst) >= PROG_PROCEDURY)


def w_rytmie(p: Praca, tekst: str, autor: str | None) -> str:
    """Dopisek, gdy ta osoba prosi o tę pracę w stałym rytmie („co poniedziałek raport”): Kamil może zaproponować kartą
    stałe zadanie. Pusty, gdy rytmu nie ma, było go widać już wcześniej albo takie zadanie jest."""
    from openkamil.rutyny import narzedzia_rutyn, rytm

    prosba = tekst.split("\n\n[OpenKamil:")[0]  # bez uwag OpenKamila doklejonych do wiadomości
    try:
        p.rytm = rytm.z_prosby(
            prosba,
            miejsce=p.miejsce,
            autor=autor,
            w_oknie=p.miejsce is None and p.aplikacja is not None,
            strefa=lambda: narzedzia_rutyn.strefa_osoby(p),
        )
    except Exception:  # noqa: BLE001  (propozycja to dodatek: zlecenie idzie dalej)
        log.exception("rytm próśb")
    p.prosba_rytmu = prosba if p.rytm is not None else ""
    return rytm.dopisek(p.rytm) if p.rytm is not None else ""


def propozycja_procedury(g: Gdzie | None, tekst: str, podobnych: int) -> str:
    """Dopisek od trzeciego podobnego zlecenia, gdy nie ma pasującej procedury. O to, żeby pytanie padło raz i wtedy,
    gdy na osobę nic nie czeka, dba uczenie_sposob."""
    if g is None or podobnych < PODOBNYCH_DO_PROCEDURY:
        return ""
    rdz = pamiec_tekst.zbior(tekst)
    if any(len(rdz & pamiec_tekst.zbior(f"{p.nazwa} {p.opis}")) >= 2 for p in pamiec.procedury(g)):
        return ""
    return (
        "\n\n[OpenKamil: ta osoba prosi o podobną rzecz co najmniej trzeci raz. Zrób zlecenie jak zwykle. Jeśli to się "
        "da robić zawsze tak samo, podaj narzędziem procedura_zaproponuj pytanie, czy zapisać ten sposób na następne "
        "razy: zada je OpenKamil, w odpowiedzi go nie pisz. Procedurę zapisz narzędziem procedura_zapisz dopiero wtedy, gdy osoba się zgodzi; program albo szablon, "
        "którego użyłeś, dołącz w polu pliki, żeby następnym razem nie pisać go od nowa.]"
    )


def dopisek(u: Uwaga) -> str:
    """Instrukcja doklejana do zlecenia, w którym padła uwaga. Model może ją zignorować, jeśli to jednak nowe zlecenie."""
    kroki = [
        "1. Popraw to, czego dotyczy uwaga, i oddaj poprawioną wersję.",
        "2. Ustal, co było źle. Gdy uwaga tego nie mówi, porównaj swoją wcześniejszą odpowiedź z tym, co osoba "
        "napisała albo zrobiła potem (jej poprawiona wersja, inny adres, skrócony tekst). Gdy dalej nie wiesz, nie "
        "zgaduj: zapytaj jednym krótkim zdaniem, co poprawić, i na tym skończ.",
        "3. Uwaga tylko do tej jednej rzeczy (nazwa tego pliku, kwota, data albo treść tego dokumentu) zmienia tylko "
        "ją: niczego nie zapisuj. Gdy przyda się przy innych rzeczach (osoba mówi „zawsze” albo „od teraz”, powtarza "
        "uwagę, pokazuje, jak lubi mieć robione, albo podaje stałe dane firmy lub klienta), zapisz lekcję narzędziem "
        "pamiec_lekcja: kiedy ma zastosowanie (np. „maile do klientów”, „oferty”, „zawsze”) i jedno zdanie, jak robić "
        "następnym razem. Zakres „osoba” dla gustu tej osoby (długość, ton), „zespol” dla faktów firmy (adres, nazwa, "
        "cena, kto za co odpowiada).",
        "4. Po zapisaniu dopisz na końcu odpowiedzi jedno zdanie: „Zapamiętałem: …”. Lekcje to Twoja wewnętrzna "
        "pamięć: nie piszesz osobie o lekcjach ani o tym, że czegoś nie zapisałeś.",
    ]
    if u.powtorka:
        kroki.insert(0, "Osoba pisze, że ten błąd się powtórzył: sprawdź lekcje w <kamil_kontekst> i pamiec_szukaj.")
    return (
        "\n\n[OpenKamil: ta wiadomość wygląda na uwagę do Twojej wcześniejszej pracy w tej rozmowie. Jeśli to jednak "
        "nowe zlecenie, zignoruj ten dopisek bez słowa: osoba go nie widzi, więc nie tłumacz, jak potraktowałeś jej "
        "wiadomość.\n" + "\n".join(kroki) + "]"
    )


BEZ_LEKCJI_O_ZGODZIE = (
    "to jest zgoda na działanie bez pytania albo decyzja o jednej rzeczy, nie lekcja. Zgodę daje tylko osoba: "
    "przyciskiem albo własnymi słowami w rozmowie. Nic nie zapisano."
)


def _tekst_lekcji(kiedy: str, jak: str) -> str:
    kiedy = " ".join((kiedy or "").split()).rstrip(":.")
    jak = " ".join((jak or "").split())
    if not kiedy or pamiec_tekst.bez_ogonkow(kiedy).lower() in ("zawsze", "kazde zlecenie", "wszystko"):
        return f"Zawsze: {jak}"
    return f"{kiedy[0].upper()}{kiedy[1:]}: {jak}"


def zapisz_lekcje(
    g: Gdzie,
    jak: str,
    *,
    kiedy: str = "",
    blad: str = "",
    zakres: str = "osoba",
    slowa: Iterable[str] = (),
    zrodlo: Zrodlo | None = None,
    limit: pamiec.LimitPrzegladu | None = None,
) -> WidokFaktu:
    """Lekcja z uwagi. Ten sam błąd drugi raz nie robi drugiej lekcji: dopisuje źródło (lekcja waży wtedy więcej).
    W rozmowie prywatnej zakres zespołu wymaga słów osoby, że to dla zespołu."""
    zakres, uwaga_zakresu = pamiec.zakres_zapisu(g, zakres if zakres in ("osoba", "zespol") else "osoba", slowa)
    tekst = _tekst_lekcji(kiedy, jak)
    if daje_zgode(tekst):
        raise pamiec.BladPamieci(BEZ_LEKCJI_O_ZGODZIE)
    if blad.strip():
        zrodlo = replace(zrodlo or Zrodlo(), opis=f"uwaga: {' '.join(blad.split())}"[:300])
    f = pamiec.zapisz_fakt(g, tekst, zakres, rodzaj=LEKCJA, zrodlo=zrodlo, limit=limit)
    return replace(f, uwaga=uwaga_zakresu) if uwaga_zakresu else f


def _waga(f: WidokFaktu, rdz: set[str]) -> float:
    tekst = pamiec_tekst.zbior(f.tekst)
    wspolne = len(rdz & tekst)
    ogolna = f.tekst.startswith("Zawsze:")
    return (3.0 if ogolna else 0.0) + wspolne * 2.0 + (0.5 if f.zakres == "osoba" else 0.0)


def lekcje_do_zlecenia(g: Gdzie | None, tekst: str, limit: int = MAX_LEKCJI_W_KONTEKSCIE) -> list[WidokFaktu]:
    """Lekcje pasujące do zlecenia: ogólne („Zawsze: …”) i te, których słowa padają w zleceniu, także przez encje
    (lekcja o Hurtowni Demo przy zleceniu o „Hurtowni Demo”). Gdy lekcji jest mało, idą wszystkie."""
    if g is None:
        return []
    wszystkie = [f for f in pamiec.fakty(g, rodzaj=LEKCJA) if not daje_zgode(f.tekst)]  # zgody tylko z modułu zgód
    if len(wszystkie) <= limit:
        return przypiete.najpierw(wszystkie)
    rdz = set(pamiec_tekst.zbior(tekst))
    from openkamil import pamiec_encje

    encji = pamiec_encje.fakty_encji_z_tekstu(g, tekst)
    ocena = [
        (
            _waga(f, rdz)
            + (2.0 if f.id in encji else 0.0)
            + (3.0 if pamiec_o_pytaniu.o_pytaniu(f.tekst) else 0.0)
            + (100.0 if f.przypiety else 0.0),
            f,
        )
        for f in wszystkie
    ]
    pasujace = [p for p in ocena if p[0] > 0.5]
    pasujace.sort(key=lambda p: (-p[0], -p[1].id))
    return [f for _, f in pasujace[: max(limit, sum(f.przypiety for f in wszystkie))]]


def linie_lekcji(g: Gdzie | None, tekst: str) -> list[str]:
    """Linie do bloku kontekstu, w budżecie znaków."""
    linie, uzyte = [], 0
    for f in lekcje_do_zlecenia(g, tekst):
        linia = f"[{f.id}] {f.tekst}{f.dopisek()}"
        if uzyte + len(linia) > BUDZET_LEKCJI:
            break
        linie.append(linia)
        uzyte += len(linia)
    return linie


PROMPT_LEKCJI = """Jesteś Kamil w trybie przeglądu po uwadze człowieka. Dostajesz wcześniejszą rozmowę, ostatnią \
wiadomość człowieka (uwagę do Twojej pracy) i swoją odpowiedź na nią. Twoja odpowiedź w tym trybie nie trafia do nikogo.

Ustal, co było źle w Twojej wcześniejszej pracy. Uwaga może tego nie mówić („źle to zrobiłeś”): wtedy porównaj swoją \
wcześniejszą odpowiedź z tym, co człowiek napisał albo zrobił potem (jego poprawiona wersja, inny adres, krótszy tekst).
- Uwaga tylko do tej jednej rzeczy (nazwa tego pliku, kwota, data albo treść tego dokumentu): nic nie zapisuj.
- Gdy wiesz, co było źle, i przyda się to przy innych rzeczach (osoba mówi „zawsze” albo „od teraz”, powtarza uwagę, \
pokazuje, jak lubi mieć robione, podaje stałe dane): zapisz jedną lekcję narzędziem pamiec_lekcja (kiedy ma zastosowanie i jedno zdanie, jak \
robić następnym razem). Zakres "osoba" dla gustu tej osoby, "zespol" dla faktów firmy.
- Lekcja już jest w <kamil_kontekst> i to ten sam błąd: zapisz ją jeszcze raz tymi samymi słowami (dopisze źródło).
- Gdy nie da się ustalić, co było źle: nic nie zapisuj. Nie zgaduj.
- Nie zapisuj haseł, kodów ani numerów kart.
Na koniec odpowiedz jednym słowem: gotowe."""
