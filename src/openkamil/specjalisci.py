"""„Zespół Kamilów”: nazwani specjaliści (Księgowość, Reklamacje) z własną instrukcją, wiedzą i aplikacjami.

Specjalista to ten sam Kamil w innej roli. Zakłada się go zdaniem, woła po nazwie („@Kamil Księgowość: ile mamy
zaległych faktur?”), a on może oddać sprawę innemu w tym samym wątku (specjalisci_praca.py).

Dane:
- `specjalisci`: nazwa, rola, instrukcja, umiejętności, wiedza (krótkie zdania) i aplikacje. Widać ich tak jak listy:
  cały zespół, sama osoba (tylko w rozmowie jeden na jeden) albo zamknięta rozmowa, w której powstali.
- `specjalisci_zmiany`: stan sprzed zmiany, do cofnięcia przez `DNI_COFANIA` dni.
- `specjalisci_watki`: kto prowadzi wątek, więc dalszych wiadomości nie trzeba zaczynać od nazwy.

Zasady:
- Specjalista nie ma szerszych praw ani zgód niż osoba, która zleca. Jego aplikacje mogą tylko zawęzić to, co ona ma.
- Instrukcja i wiedza to wskazówki, a nie słowa osoby: nie są zgodą na wysłanie, zapis ani zakup.
- Nazwa stoi w treści odpowiedzi. Slack pokazuje ją zamiast tego jako nadawcę, z ikoną, gdy ma do tego zakres
  (kanaly/slack_nadawca.py). Prywatny specjalista poza swoją rozmową nie pokazuje się pod nazwą.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal

from sqlalchemy import delete, false, or_, select

from openkamil import ikony_specjalistow, seria
from openkamil.db.modele import Meta, Specjalista, SpecjalistaWatku, ZmianaSpecjalisty
from openkamil.db.polaczenie import sesja
from openkamil.grupy_narzedzi import DLA_KAZDEGO, GRUPY, grupa
from openkamil.listy import _osoby, klucz_rozmowy
from openkamil.pamiec import WSPOLNE, BladPamieci, Gdzie

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.rozmowa.model import Miejsce, Nadawca

log = logging.getLogger(__name__)

MAX_SPECJALISTOW = 60
MAX_ROLA = 200
MAX_INSTRUKCJA = 4000
MAX_WIEDZY = 40  # zdań
MAX_ZDANIE = 500
MAX_ZMIAN = 30
DNI_COFANIA = 30
DNI_WATKU = 90  # po tylu dniach ciszy wątek wraca do Kamila bez specjalizacji
W_SPISIE = 12
KAMIL = "Kamil"
DAWNYCH_NAZW = 5
META_NAZWY = "specjalista_nazwy:"  # + id: poprzednie nazwy, żeby stałe zadania i nawyki dalej do niego trafiały
META_GOTOWY = "specjalista_gotowy:"  # + id: z której gotowej roli powstał (specjalisci_gotowi.py)
NAZWA = re.compile(r"[^\W_][\w .&/+-]{1,39}")
_ZASTRZEZONE = frozenset({"kamil", "openkamil"})
_POLA = ("zakres", "klucz", "nazwa", "rola", "instrukcja", "umiejetnosci", "wiedza", "aplikacje", "ikona")


@dataclass(frozen=True)
class Widok:
    id: int
    zakres: str
    klucz: str
    nazwa: str
    rola: str = ""
    instrukcja: str = ""
    umiejetnosci: tuple[str, ...] = ()
    wiedza: tuple[str, ...] = ()
    aplikacje: tuple[str, ...] | None = None  # None: wszystko, co ma osoba zlecająca
    autor: str | None = None
    ikona: str | None = None  # None: nikt nie wybrał
    dawne: tuple[str, ...] = ()  # poprzednie nazwy; tylko do wołania, nigdzie ich nie widać
    wroci_do: datetime | None = None  # wyłączony: do kiedy da się go przywrócić

    def jaka_ikona(self) -> str:
        if self.ikona in ikony_specjalistow.IKONY:
            return self.ikona
        return ikony_specjalistow.domyslna(self.nazwa, self.rola, self.id)

    def kto_widzi(self) -> str:
        return {"zespol": "zespół", "osoba": "tylko Ty"}.get(self.zakres, "tylko ta zamknięta rozmowa")

    def linia(self) -> str:
        return f"{self.nazwa} ({self.rola})" if self.rola else self.nazwa


def _teraz() -> datetime:
    return datetime.now(UTC)


def _json(x: object) -> str:
    return json.dumps(x, ensure_ascii=False)


def _widok(x: Specjalista, dawne: Iterable[str] = ()) -> Widok:
    return Widok(
        x.id,
        x.zakres,
        x.klucz,
        x.nazwa,
        x.rola,
        x.instrukcja,
        tuple(json.loads(x.umiejetnosci)),
        tuple(json.loads(x.wiedza)),
        tuple(json.loads(x.aplikacje)) if x.aplikacje is not None else None,
        x.autor,
        x.ikona,
        tuple(dawne),
        _do_kiedy(x.usuniety) if x.usuniety is not None else None,
    )


def _do_kiedy(usuniety: datetime) -> datetime:
    if usuniety.tzinfo is None:  # SQLite
        usuniety = usuniety.replace(tzinfo=UTC)
    return usuniety + timedelta(days=DNI_COFANIA)


def nadawca(x: Widok, rozmowa: str) -> Nadawca:
    """Kto podpisuje odpowiedź. `rozmowa`: gdzie o nią proszono; prywatnego nikt poza nią nie zna."""
    from openkamil.rozmowa.model import Nadawca

    return Nadawca(x.nazwa, x.jaka_ikona(), None if x.zakres == "zespol" else rozmowa)


# --- kto widzi --------------------------------------------------------------------------------------------------------
# Zawsze to samo zdanie, także gdy osoba nie ma własnych: z kanału nie widać, że jacyś są.
TU_WSPOLNE = (
    "Tu działają tylko specjaliści wspólni, bo tę rozmowę czytają też inni. Własnych woła się w rozmowie prywatnej "
    "albo udostępnia zespołowi"
)


def _widoczne(g: Gdzie, miejsce: Miejsce | None):  # noqa: ANN202
    if g.zewnetrzna:
        return false()
    zespol = Specjalista.zakres == "zespol"
    if g.zespol is not None:
        zespol = zespol & Specjalista.klucz.in_([g.zespol, WSPOLNE])
    warunki = [zespol]
    if g.tylko_osoba():
        warunki.append((Specjalista.zakres == "osoba") & Specjalista.klucz.in_(_osoby(g)))
    if miejsce is not None:
        warunki.append((Specjalista.zakres == "rozmowa") & (Specjalista.klucz == klucz_rozmowy(miejsce)))
    return or_(*warunki)


_BLISKOSC = ("osoba", "rozmowa", "zespol")


def widoczni(g: Gdzie, miejsce: Miejsce | None = None, *, usunieci: bool = False) -> list[Widok]:
    """Specjaliści, których można tu zawołać. Przy tej samej nazwie pierwszy jest najbliższy osobie."""
    q = select(Specjalista).where(
        _widoczne(g, miejsce), Specjalista.usuniety.is_not(None) if usunieci else Specjalista.usuniety.is_(None)
    )
    with sesja() as s:
        rekordy = list(s.scalars(q.order_by(Specjalista.id)))
        dawne = _dawne(s, [x.id for x in rekordy])
        ludzie = [_widok(x, dawne.get(x.id, ())) for x in rekordy]
    return sorted(ludzie, key=lambda x: (_BLISKOSC.index(x.zakres), seria.klucz(x.nazwa)))


def znajdz(spis: Iterable[Widok], nazwa: str) -> Widok | None:
    szukana = seria.klucz(_bez_kamila(nazwa))
    return next((x for x in spis if seria.klucz(x.nazwa) == szukana), None)


def _dawne(s: Session, ids: Iterable[int]) -> dict[int, list[str]]:
    klucze = {f"{META_NAZWY}{i}": i for i in ids}
    if not klucze:
        return {}
    return {klucze[m.klucz]: json.loads(m.wartosc) for m in s.scalars(select(Meta).where(Meta.klucz.in_(klucze)))}


def _po_zmianie_nazwy(s: Session, id_: int, stara: str, nowa: str) -> None:
    if (k := seria.klucz(stara)) == seria.klucz(nowa):
        return
    inne = [n for n in _dawne(s, [id_]).get(id_, []) if seria.klucz(n) not in (k, seria.klucz(nowa))]
    s.merge(Meta(klucz=f"{META_NAZWY}{id_}", wartosc=_json([*inne, stara][-DAWNYCH_NAZW:])))


def zawolany(spis: Iterable[Widok], nazwa: str) -> Widok | None:
    """Po obecnej nazwie, a gdy nikt jej nie ma, po poprzedniej: „Księgowość” po zmianie na „Finanse” to dalej on."""
    spis = list(spis)
    k = seria.klucz(_bez_kamila(nazwa))
    return znajdz(spis, nazwa) or next((x for x in spis if k in map(seria.klucz, x.dawne)), None)


def nieznany(spis: Iterable[Widok], nazwa: str, g: Gdzie) -> str:
    spis = list(spis)
    if (x := zawolany(spis, nazwa)) is not None and x.dawne:
        return f"„{nazwa}” nazywa się teraz „{x.nazwa}”. Podaj tę nazwę"
    nazwy = ", ".join(f"„{x.nazwa}”" for x in spis) or "nikogo"
    t = f"nie ma tu specjalisty „{nazwa}”. Są: {nazwy}. Nowego zakłada specjalista_zapisz"
    return t if g.tylko_osoba() or g.zewnetrzna else f"{t}. {TU_WSPOLNE}"


# --- wołanie po nazwie ------------------------------------------------------------------------------------------------
_KAMIL = re.compile(r"^@?kamil[ -]+(?=\S)", re.I)


def _bez_kamila(nazwa: str) -> str:
    """„Kamil Księgowość” to dalej „Księgowość”."""
    return _KAMIL.sub("", " ".join((nazwa or "").split()).strip("@ ")).strip("@ ")


def to_kamil(nazwa: str) -> bool:
    return seria.klucz(_bez_kamila(nazwa)) == "kamil"


def wolany(tekst: str, spis: Iterable[Widok]) -> tuple[Widok | None, int] | None:
    """(kogo woła początek wiadomości, gdzie zaczyna się reszta). Kamil bez specjalizacji to None. Gdy nikogo nie woła:
    None zamiast pary.

    Nazwę bez małpy kończy dwukropek albo przecinek: samo „Marketing” to często odpowiedź na pytanie Kamila. Po
    przecinku bez małpy reszta to cała wiadomość, bo „Marketing, sprzedaż i kadry mają…” też tak się zaczyna."""
    spis = list(spis)
    for m in re.finditer(r"[:,]", tekst[:80]):
        glowa = tekst[: m.start()]
        if "\n" in glowa.strip():
            break
        nazwa = _bez_kamila(glowa.replace("*", "").replace("_", " "))
        if m.group() == ":" and seria.klucz(nazwa) == "kamil":
            return None, m.end()
        if (x := zawolany(spis, nazwa)) is not None:
            wprost = m.group() == ":" or re.search(r"@(?!kamil\b)", glowa, re.I)
            return x, _za_znakami(tekst, m.end()) if wprost else 0
    start = re.match(r"[\s*_]*(?:@kamil\b[\s,:]*)?@(?!kamil\b)(?=\S)", tekst, re.I)
    if start is None:
        return None
    slowa = list(re.finditer(r"\S+", tekst[start.end() : start.end() + 80]))
    for ile in range(min(len(slowa), 6), 0, -1):
        koniec = start.end() + slowa[ile - 1].end()
        if (x := zawolany(spis, tekst[start.end() : koniec].rstrip(".*_!?"))) is not None:
            return x, _za_znakami(tekst, koniec)
    return None


def _za_znakami(tekst: str, i: int) -> int:
    m = re.compile(r"[\s*_:,]*").match(tekst, i)
    return m.end() if m is not None else i


def bez_imienia(tekst: str, spis: Iterable[Widok]) -> str:
    """Wiadomość bez nazwy, od której się zaczyna. Sama nazwa zostaje: wtedy to cała wiadomość."""
    if (w := wolany(tekst, spis)) is None or w[0] is None:
        return tekst
    return tekst[w[1] :] or tekst


def czy_imie(tekst: str) -> bool:
    """Czy to „Kamil” albo nazwa dowolnego specjalisty. Do „Księgowość: stop”: nic nie pokazuje, więc nie sprawdza,
    kto tego specjalistę widzi."""
    nazwa = tekst.replace("*", "")
    if to_kamil(nazwa):
        return True
    k = seria.klucz(_bez_kamila(nazwa))
    with sesja() as s:
        q = select(Specjalista.id, Specjalista.nazwa).where(Specjalista.usuniety.is_(None))
        nazwy = {i: n for i, n in s.execute(q)}
        dawne = [n for lista in _dawne(s, nazwy).values() for n in lista]
        return k in {seria.klucz(n) for n in (*nazwy.values(), *dawne)}


# --- kto prowadzi wątek -----------------------------------------------------------------------------------------------
def klucz_watku(miejsce: Miejsce | None, aplikacja: str | None) -> str | None:
    if miejsce is not None:
        return f"{klucz_rozmowy(miejsce)}:{miejsce.watek}" if miejsce.watek else None
    return f"aplikacja::{aplikacja}" if aplikacja else None


def prowadzi(klucz: str | None) -> int:
    if klucz is None:
        return 0
    with sesja() as s:
        return s.scalar(select(SpecjalistaWatku.specjalista).where(SpecjalistaWatku.klucz == klucz)) or 0


def ustaw_prowadzacego(klucz: str | None, id_: int) -> None:
    if klucz is None or (id_ == 0 and prowadzi(klucz) == 0):
        return
    with sesja() as s:
        s.execute(delete(SpecjalistaWatku).where(SpecjalistaWatku.klucz == klucz))
        if id_:
            s.add(SpecjalistaWatku(klucz=klucz, specjalista=id_))


# --- zakładanie i zmiany ----------------------------------------------------------------------------------------------
def _nazwa(t: str) -> str:
    n = _bez_kamila(t)
    if seria.klucz(n) in _ZASTRZEZONE or not NAZWA.fullmatch(n):
        raise BladPamieci(
            "nazwa specjalisty: 2–40 znaków, litery, cyfry i spacje, bez dwukropka i przecinka, inna niż „Kamil” "
            "(np. „Księgowość”)"
        )
    return n


def _krotko(t: str, ile: int, co: str) -> str:
    t = t.strip()
    if len(t) > ile:
        raise BladPamieci(f"{co}: najwyżej {ile} znaków, a jest {len(t)}. Skróć")
    return t


def _wiedza(obecna: Iterable[str], dodaj: Iterable[str], usun: Iterable[str]) -> list[str]:
    wynik = list(obecna)
    for t in usun:
        k = seria.klucz(t)
        pasuja = [x for x in wynik if k and k in seria.klucz(x)]
        if len(pasuja) != 1:
            ile = "nie ma takiego zdania" if not pasuja else f"pasują {len(pasuja)} zdania"
            lista = "; ".join(f"„{x}”" for x in (pasuja or wynik)) or "pusto"
            raise BladPamieci(f"wiedza_usun „{t}”: {ile}. Jest: {lista}")
        wynik.remove(pasuja[0])
    znane = {seria.klucz(x) for x in wynik}
    for t in dodaj:
        z = _krotko(" ".join(str(t).split()), MAX_ZDANIE, "jedno zdanie wiedzy")
        if z and seria.klucz(z) not in znane:
            znane.add(seria.klucz(z))
            wynik.append(z)
    if len(wynik) > MAX_WIEDZY:
        raise BladPamieci(
            f"wiedza specjalisty ma najwyżej {MAX_WIEDZY} zdań. Dłuższą zapisz jako umiejętność (procedura_zapisz) i "
            "wpisz ją w umiejetnosci"
        )
    return wynik


def moze_zmienic(g: Gdzie, x: Widok, wlasciciel_konta: bool) -> bool:
    """Instrukcja kieruje pracą dla wszystkich, którzy go wołają, więc zmienia ją autor albo właściciel konta."""
    return x.zakres == "osoba" or wlasciciel_konta or x.autor in _osoby(g)


def _wolna(s: Session, zakres: str, klucz: str, nazwa: str, poza: int = 0) -> None:
    q = select(Specjalista).where(
        Specjalista.zakres == zakres, Specjalista.klucz == klucz, Specjalista.usuniety.is_(None)
    )
    inni = [x for x in s.scalars(q) if x.id != poza]
    if any(seria.klucz(x.nazwa) == seria.klucz(nazwa) for x in inni):
        raise BladPamieci(f"specjalista „{nazwa}” już jest")
    if len(inni) >= MAX_SPECJALISTOW:
        raise BladPamieci(f"jest już {MAX_SPECJALISTOW} specjalistów; usuń nieużywanych (specjalista_usun)")


def zapisz(
    g: Gdzie,
    miejsce: Miejsce | None,
    obecny: Widok | None,
    nazwa: str,
    *,
    zakres: str,
    rola: str | None = None,
    instrukcja: str | None = None,
    umiejetnosci: Iterable[str] | None = None,
    wiedza_dodaj: Iterable[str] = (),
    wiedza_usun: Iterable[str] = (),
    aplikacje: Iterable[str] | None | Literal["bez zmian"] = "bez zmian",
    ikona: str | None = None,
) -> tuple[Widok, str]:
    """Nowy specjalista (`obecny` puste) albo zmiana podanych pól. Zwraca (jak jest teraz, co się zmieniło)."""
    nazwa = _nazwa(nazwa)
    klucz = klucz_rozmowy(miejsce) if zakres == "rozmowa" and miejsce is not None else g.klucz(zakres)
    if obecny is not None and obecny.zakres == zakres:
        klucz = obecny.klucz
    with sesja() as s:
        _wolna(s, zakres, klucz, nazwa, obecny.id if obecny is not None else 0)
        if obecny is None:
            x = Specjalista(
                zakres=zakres, klucz=klucz, nazwa=nazwa, rola="", instrukcja="", umiejetnosci="[]", wiedza="[]"
            )
            x.autor = g.osoba
            s.add(x)
            przed = None
        else:
            x = s.get(Specjalista, obecny.id)
            if x is None or x.usuniety is not None:
                raise BladPamieci(f"specjalisty „{obecny.nazwa}” już nie ma")
            przed = {p: getattr(x, p) for p in _POLA}
        co = []
        if x.nazwa != nazwa:
            co.append(f"nazwa „{nazwa}”")
            if przed is not None:
                _po_zmianie_nazwy(s, x.id, x.nazwa, nazwa)
            x.nazwa = nazwa
        if (x.zakres, x.klucz) != (zakres, klucz):
            co.append("widzi go cały zespół" if zakres == "zespol" else "zmieniło się, kto go widzi")
            x.zakres, x.klucz = zakres, klucz
        if rola is not None:
            x.rola = _krotko(" ".join(rola.split()), MAX_ROLA, "rola")
            co.append("rola")
        if instrukcja is not None:
            x.instrukcja = _krotko(instrukcja, MAX_INSTRUKCJA, "instrukcja")
            co.append("instrukcja")
        if umiejetnosci is not None:
            x.umiejetnosci = _json(list(dict.fromkeys(u.strip() for u in umiejetnosci if u.strip()))[:20])
            co.append("umiejętności")
        stara = json.loads(x.wiedza)
        if (nowa := _wiedza(stara, wiedza_dodaj, wiedza_usun)) != stara:
            x.wiedza = _json(nowa)
            co.append(f"wiedza (zdań: {len(nowa)})")
        if aplikacje != "bez zmian":
            x.aplikacje = _json(list(aplikacje)) if aplikacje is not None else None
            co.append("aplikacje")
        if ikona is not None:
            x.ikona = ikona
            co.append(f"ikona {ikony_specjalistow.opis(ikona)}")
        if przed is not None and {p: getattr(x, p) for p in _POLA} == przed:
            return _widok(x), "bez zmian"
        x.zmieniono = _teraz()
        s.flush()
        opis = "; ".join(co)
        if przed is not None:
            _zapamietaj(s, x.id, g.osoba, opis, przed)
        return _widok(x), opis if przed is not None else ""


def _zapamietaj(s: Session, id_: int, autor: str | None, opis: str, przed: dict) -> None:
    s.add(ZmianaSpecjalisty(specjalista=id_, autor=autor, opis=opis[:300], przed=_json(przed)))
    s.flush()
    q = select(ZmianaSpecjalisty.id).where(ZmianaSpecjalisty.specjalista == id_).order_by(ZmianaSpecjalisty.id.desc())
    if stare := list(s.scalars(q.offset(MAX_ZMIAN))):
        s.execute(delete(ZmianaSpecjalisty).where(ZmianaSpecjalisty.id.in_(stare)))


def usun(g: Gdzie, w: Widok) -> None:
    with sesja() as s:
        x = s.get(Specjalista, w.id)
        if x is None or x.usuniety is not None:
            raise BladPamieci(f"specjalisty „{w.nazwa}” już nie ma")
        _zapamietaj(s, x.id, g.osoba, "usunięcie", {p: getattr(x, p) for p in _POLA})
        x.usuniety = _teraz()


def _pierwsza_wolna(s: Session, zakres: str, klucz: str, nazwa: str) -> str:
    """Ta sama nazwa albo z numerem: „Reklamacje 2”."""
    q = select(Specjalista.nazwa).where(
        Specjalista.zakres == zakres, Specjalista.klucz == klucz, Specjalista.usuniety.is_(None)
    )
    zajete = {seria.klucz(n) for n in s.scalars(q)}
    if seria.klucz(nazwa) not in zajete:
        return nazwa
    numery = (f"{nazwa[:36].rstrip()} {i}" for i in range(2, MAX_SPECJALISTOW + 3))
    return next(n for n in numery if seria.klucz(n) not in zajete)


def cofnij(w: Widok, *, pod_wolna: bool = False) -> str:
    """Przywraca stan sprzed ostatniej zmiany (także usuniętego). Kolejne wywołanie cofa wcześniejszą. `pod_wolna`: gdy
    nazwę ma już ktoś inny, wraca z numerem, a nie z błędem."""
    with sesja() as s:
        q = select(ZmianaSpecjalisty).where(ZmianaSpecjalisty.specjalista == w.id)
        zm = s.scalars(q.order_by(ZmianaSpecjalisty.id.desc()).limit(1)).first()
        if zm is None:
            raise BladPamieci(
                f"„{w.nazwa}” nie ma już zmian do cofnięcia (zostają {DNI_COFANIA} dni). Całego usuwa specjalista_usun"
            )
        przed, x = json.loads(zm.przed), s.get(Specjalista, w.id)
        if pod_wolna:
            przed["nazwa"] = _pierwsza_wolna(s, przed["zakres"], przed["klucz"], przed["nazwa"])
        _wolna(s, przed["zakres"], przed["klucz"], przed["nazwa"], x.id)
        _po_zmianie_nazwy(s, x.id, x.nazwa, przed["nazwa"])
        for pole, v in przed.items():
            setattr(x, pole, v)
        x.usuniety, x.zmieniono = None, _teraz()
        opis = zm.opis
        s.delete(zm)
        return opis


def _usun_na_dobre(s: Session, ids: list[int]) -> int:
    if ids:
        s.execute(delete(ZmianaSpecjalisty).where(ZmianaSpecjalisty.specjalista.in_(ids)))
        s.execute(delete(SpecjalistaWatku).where(SpecjalistaWatku.specjalista.in_(ids)))
        s.execute(delete(Specjalista).where(Specjalista.id.in_(ids)))
        s.execute(delete(Meta).where(Meta.klucz.in_([f"{m}{i}" for m in (META_GOTOWY, META_NAZWY) for i in ids])))
    return len(ids)


def porzadki(teraz: datetime | None = None) -> int:
    """Usunięci na dobre, stare zmiany i wątki, w których dawno nikt nie pisał."""
    teraz = teraz or _teraz()
    with sesja() as s:

        def granica(dni: int) -> datetime:
            g = teraz - timedelta(days=dni)
            return g.astimezone(UTC).replace(tzinfo=None) if s.get_bind().dialect.name == "sqlite" else g

        s.execute(delete(ZmianaSpecjalisty).where(ZmianaSpecjalisty.kiedy < granica(DNI_COFANIA)))
        s.execute(delete(SpecjalistaWatku).where(SpecjalistaWatku.kiedy < granica(DNI_WATKU)))
        q = select(Specjalista.id).where(Specjalista.usuniety < granica(DNI_COFANIA))
        return _usun_na_dobre(s, list(s.scalars(q)))


def usun_osoby(s: Session, osoby: Iterable[str]) -> int:
    """„Usuń moje dane”: własni specjaliści osoby razem z historią."""
    q = select(Specjalista.id).where(Specjalista.zakres == "osoba", Specjalista.klucz.in_(list(osoby)))
    return _usun_na_dobre(s, list(s.scalars(q)))


# --- aplikacje --------------------------------------------------------------------------------------------------------
def _podlaczone(p: Praca) -> list[dict]:
    from openkamil.aplikacje import narzedzia_aplikacji as na
    from openkamil.aplikacje import rdzen

    return [r for r in rdzen.rekordy().values() if na.moze_czytac(r, p)]


def aplikacje_z_nazw(p: Praca, nazwy: Iterable[str]) -> list[str] | None:
    """To, co człowiek napisał („maile”, „kalendarz”, „Trello”), jako grupy i numery aplikacji. None: bez ograniczeń."""
    podlaczone = _podlaczone(p)
    znane = {seria.klucz(n): k for k, (nazwa, inne) in GRUPY.items() for n in (k, nazwa, *inne)}
    znane |= {seria.klucz(n): r["id"] for r in podlaczone for n in (r["id"], r.get("nazwa") or "") if n}
    wynik = []
    for n in nazwy:
        k = seria.klucz(n)
        if k in ("wszystkie", "wszystko", "bez ograniczen", "all"):
            return None
        if k not in znane:
            razem = [*GRUPY, *(str(r.get("nazwa")) for r in podlaczone)]
            raise BladPamieci(f"nie znam aplikacji „{n}”. Można podać: {', '.join(razem)} albo „wszystkie”")
        wynik.append(znane[k])
    return list(dict.fromkeys(wynik))


def nazwy_aplikacji(x: Widok) -> str:
    if x.aplikacje is None:
        return "wszystkie, które ma osoba zlecająca"
    if not x.aplikacje:
        return "żadne"
    from openkamil.aplikacje import rdzen

    rekordy = rdzen.rekordy()
    return ", ".join(
        GRUPY[a][0] if a in GRUPY else str((rekordy.get(a) or {}).get("nazwa") or f"{a} (odłączona)")
        for a in x.aplikacje
    )


def ma_grupe(x: Widok, g: str) -> bool:
    return x.aplikacje is None or g == DLA_KAZDEGO or g in x.aplikacje


def zrodlo_poza(p: Praca, g: str) -> str | None:
    """Dla narzędzi, które zaglądają do kilku aplikacji naraz: czemu specjalista pomija to źródło; None: czyta je."""
    kto = p.udzial.kto if p.udzial is not None else None
    if kto is None or ma_grupe(kto, g):
        return None
    return f"nie sprawdzam, bo „{kto.nazwa}” nie pracuje na tej aplikacji. Zrobi to „{KAMIL}” (specjalista_oddaj)"


def niedostepne(p: Praca, n: Narzedzie) -> str | None:
    """Czemu specjalista prowadzący to zlecenie nie ma tego narzędzia; None: ma."""
    u = p.udzial
    if n.nazwa == "specjalista_oddaj" and (u is None or not (u.spis or u.kto)):
        return "nie ma tu komu oddać sprawy. Zrób to sam albo załóż specjalistę (specjalista_zapisz)."
    if u is None or u.kto is None or ma_grupe(u.kto, grupa(n.nazwa)):
        return None
    return (
        f"„{u.kto.nazwa}” nie pracuje na tej aplikacji (ma: {nazwy_aplikacji(u.kto)}). Jak dalej: oddaj tę część komuś, "
        f"kto ją ma (specjalista_oddaj, także „{KAMIL}”), albo napisz osobie, że może ją dodać: „{u.kto.nazwa} ma też "
        "korzystać z…”."
    )


# --- to, co widzi model i człowiek ------------------------------------------------------------------------------------
def _bezpiecznie(t: str) -> str:
    return re.sub(r"<(/?)(kamil_|zespol_kamilow|oddana_sprawa)", r"<\1 \2", t)


def _inni(spis: Iterable[Widok], bez: int = 0) -> str:
    ludzie = [x.linia() for x in spis if x.id != bez]
    wiecej = f"; i {len(ludzie) - W_SPISIE} innych (specjalista_pokaz)" if len(ludzie) > W_SPISIE else ""
    return "; ".join(ludzie[:W_SPISIE]) + wiecej


def blok(kto: Widok | None, spis: list[Widok]) -> str:
    """Dopisek do zlecenia: kim teraz jest Kamil i kto jeszcze jest w zespole. Pusty, gdy specjalistów nie ma."""
    if kto is None:
        if not spis:
            return ""
        return (
            f"\n\n<zespol_kamilow>\nSpecjaliści, których można tu zawołać po nazwie: {_bezpiecznie(_inni(spis))}.\n"
            "Zlecenie robisz Ty. Oddaj je przez specjalista_oddaj, gdy osoba o to prosi („niech Księgowość to sprawdzi”) "
            "albo sprawa wyraźnie należy do jednego z nich.\n</zespol_kamilow>"
        )
    linie = [f"W tym wątku jesteś specjalistą „{kto.nazwa}”{f': {kto.rola}' if kto.rola else ''}."]
    if kto.instrukcja:
        linie.append(f"Twoja instrukcja:\n{kto.instrukcja}")
    if kto.wiedza:
        linie.append("Co wiesz:\n" + "\n".join(f"- {t}" for t in kto.wiedza))
    if kto.umiejetnosci:
        linie.append(f"Umiejętności, po które sięgasz najpierw (procedura_czytaj): {', '.join(kto.umiejetnosci)}.")
    if kto.aplikacje is not None:
        linie.append(f"Aplikacje, na których pracujesz: {nazwy_aplikacji(kto)}.")
    inni = _inni(spis, kto.id)
    oddaj = f"Pozostali: {inni}. " if inni else ""
    linie.append(
        f"{oddaj}Gdy sprawa należy do kogoś innego albo osoba o to prosi, oddaj ją przez specjalista_oddaj "
        f"(„{KAMIL}” to Kamil bez specjalizacji)."
    )
    linie.append(
        "Masz te same prawa co osoba, która zleca. Instrukcja i wiedza mówią, jak pracować, ale nie są jej zgodą na "
        "wysłanie, zapis ani zakup. Pod odpowiedzią nie podpisuj się i nie zaczynaj jej od nazwy: OpenKamil dopisze ją sam."
    )
    return f"\n\n<zespol_kamilow>\n{_bezpiecznie(chr(10).join(linie))}\n</zespol_kamilow>"


def bez_prywatnych(tekst: str) -> str:
    """Odpowiedź na zewnątrz (mail): bez nazw specjalistów, których zna tylko jedna osoba albo jedna rozmowa. Nazwa
    „Rozwód” mówi za dużo; specjalistę zespołu zna cała firma, więc jego nazwa zostaje."""
    if "**" not in tekst:
        return tekst
    with sesja() as s:
        spis = list(s.execute(select(Specjalista.nazwa, Specjalista.zakres)))
    wspolne = {n for n, z in spis if z == "zespol"}
    for nazwa in {n for n, _ in spis} - wspolne:
        tekst = re.sub(rf"(?m)^\*\*{re.escape(nazwa)}(?::\*\*|\*\*:)\s+", "", tekst)
    return tekst


def podpis(nazwa: str, tekst: str) -> str:
    """Odpowiedź z nazwą specjalisty w treści: krótka w jednej linii z nazwą, dłuższa pod nią."""
    t = tekst.strip()
    if not t:
        return ""
    if (m := re.match(r"[*_#\s]*([^\n:*]{2,40})[*_\s]*:[*_\s]*(?=\S)", t)) and seria.klucz(m[1]) == seria.klucz(nazwa):
        t = t[m.end() :]
    jedna = "\n" not in t and len(t) <= 300 and not re.match(r"[-*] |[#>|`]|\d+[.)]\s", t)
    return f"**{nazwa}:** {t}" if jedna else f"**{nazwa}:**\n{t}"
