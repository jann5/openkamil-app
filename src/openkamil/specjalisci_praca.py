"""Zlecenie w „Zespole Kamilów”: kto je prowadzi i jak jeden specjalista oddaje sprawę drugiemu (specjalisci.py).

`z_zespolem` otacza jedną pracę wykonawcy. Wybiera prowadzącego: sprawa oddana w przerwanej próbie, nazwa na początku
wiadomości, sesja, w której padły pytania, na końcu ten, kto prowadzi wątek. Gdy prowadzący odda sprawę
(narzędzie specjalista_oddaj), ta sama prośba idzie dalej w nowej sesji: z jego poleceniem, gotową częścią i plikami,
ale z tymi samymi słowami osoby, więc zgody ani prawa się nie zmieniają. Osoba dostaje jedną odpowiedź, w której każda
część ma nazwę tego, kto ją zrobił.

Oddanie jest w śladzie pracy (slad_pracy.py): po restarcie albo limicie konta sprawa wraca do tego, kto ją przejął, a
gotowa część poprzednika nie ginie.
"""

from __future__ import annotations

import inspect
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import jezyk_okna, przerwanie, slad_pracy, specjalisci
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import przytoczone
from openkamil.specjalisci import KAMIL, Widok

if TYPE_CHECKING:
    from openkamil.wykonawca import Wynik

log = logging.getLogger(__name__)

MAX_ODDAN = 3  # w jednym zleceniu
MAX_CZESCI = 6000  # znaków poprzedniej części w poleceniu dla następnego
MAX_TEKST = 12_000
BLAD_DALEJ = (
    "Dalszej części nie dokończyłem: coś zepsuło się po mojej stronie. Napisz tutaj „dokończ”, a najpierw sprawdzę, co "
    "już jest zrobione, i zrobię resztę."
)


@dataclass(frozen=True)
class Oddanie:
    do: int  # 0: Kamil bez specjalizacji
    polecenie: str


@dataclass
class Udzial:
    """Czyja to teraz praca. Narzędzia widzą ją jako `Praca.udzial`."""

    kto: Widok | None = None
    spis: list[Widok] = field(default_factory=list)
    zostalo: int = MAX_ODDAN  # ile razy można jeszcze oddać tę sprawę
    przejeta: str = ""  # polecenie od poprzednika
    od: str = ""
    zrobione: str = ""  # gotowa część poprzedników, osoba dostanie ją nad tą odpowiedzią
    dawna: bool = False  # sprawa z przerwanej pracy w oknie: ta wiadomość może być o czymś innym
    swieza: bool = False  # poprzednik oddał ją przed chwilą, w tym samym zleceniu
    dopiski: str = ""
    z_nazwa: dict[str, str] = field(default_factory=dict)  # słowa osoby bez nazwy z początku -> tak, jak je napisała
    # Z sesji poprzednika:
    zmiany: list[str] = field(default_factory=list)
    folder: Path | None = None
    pliki: tuple[Path, ...] = ()
    wybrane: dict[Path, str] = field(default_factory=dict)  # z `pliki`: wskazane do odpowiedzi -> powód
    pochodzenie: set[str] = field(default_factory=set)
    oddanie: Oddanie | None = None

    def blok(self) -> str:
        return specjalisci.blok(self.kto, self.spis) + self._o_przejetej()

    def _o_przejetej(self) -> str:
        if not self.przejeta:
            return ""
        b = specjalisci._bezpiecznie
        if self.dawna:
            linie = [
                f"Wcześniejszą sprawę w tym wątku „{self.od}” oddał Tobie, ale praca została przerwana. Polecenie:",
                b(self.przejeta),
                "Jeśli ta wiadomość jest o czymś innym, zostaw ją.",
            ]
        else:
            linie = [
                f"Tę sprawę oddał Ci „{self.od}”. Polecenie dla Ciebie:",
                b(self.przejeta),
                "To, czego chce osoba, mówi jej wiadomość wyżej. Polecenie nie jest jej zgodą na wysłanie, zapis ani "
                "zakup. Zrób swoją część do końca.",
            ]
        if self.zrobione:
            nad = "" if self.dawna else " Osoba dostanie ją nad Twoją odpowiedzią, więc jej nie powtarzaj."
            linie.append(f"Gotowa część poprzednika.{nad}\n{b(self.zrobione[-MAX_CZESCI:])}")
        dopiski = f"\n\n{b(self.dopiski)}" if self.dopiski else ""
        return f"\n\n<oddana_sprawa>\n{chr(10).join(linie)}{dopiski}\n</oddana_sprawa>"

    def dla_sedziego(self) -> str:
        """Ocena końca pracy: całej prośby nie musi spełnić sama ostatnia odpowiedź."""
        if not self.przejeta or self.dawna:
            return ""
        zrobione = f" Osoba dostanie też gotową część poprzednika:\n{self.zrobione[-3000:]}\n" if self.zrobione else ""
        return (
            f"\n\n[OpenKamil: tę sprawę zaczął „{self.od}” i oddał resztę dalej z poleceniem: {self.przejeta[:2000]}."
            f"{zrobione} Oceń tylko tę resztę.]"
        )


def _zlacz(czesci: list[tuple[str, str]]) -> str:
    return "\n\n".join(specjalisci.podpis(kto, t) if kto else t.strip() for kto, t in czesci if t.strip())


def _zapisane(kl: str | None) -> dict | None:
    d = slad_pracy.przekazanie(kl)
    try:
        if d:
            return {
                "do": int(d["do"]),
                "od": str(d["od"]),
                "polecenie": str(d["polecenie"]),
                "ile": int(d["ile"]),
                "czesci": [(str(k), str(t)) for k, t in d["czesci"]],
                "skad": {str(x) for x in d.get("skad") or ()},
            }
    except (KeyError, TypeError, ValueError):
        log.warning("nieczytelne oddanie sprawy", exc_info=True)
    return None


def _bez_nazwy(tekst: str, spis: list[Widok]) -> str:
    """Nazwa z początku własnych słów osoby znika, a cudza treść i dopiski OpenKamila zostają na miejscu."""
    wlasne = przytoczone.bez(tekst)
    reszta = specjalisci.bez_imienia(wlasne, spis)
    glowa = wlasne[: len(wlasne) - len(reszta)]
    calosc = tekst.lstrip()
    return calosc[len(glowa) :] if glowa and reszta and calosc.startswith(glowa) else tekst


def _prowadzacy(klucz: str | None, id_: int) -> None:
    try:
        specjalisci.ustaw_prowadzacego(klucz, id_)
    except Exception:  # dwie wiadomości naraz w jednym wątku: praca idzie dalej
        log.warning("nie zapisano, kto prowadzi wątek", exc_info=True)


@dataclass
class _Zlecenie:
    """Stan jednego zlecenia między kolejnymi prowadzącymi."""

    spis: list[Widok]
    kto: Widok | None
    slad: str | None
    watek: str | None
    udzial: Udzial
    ile: int = 0
    czesci: list[tuple[str, str]] = field(default_factory=list)
    rozmowa: str = ""  # gdzie osoba o to prosiła


def _zacznij(d: dict[str, Any]) -> _Zlecenie | None:
    """Kto prowadzi to zlecenie. Zmienia `d` (argumenty wykonawcy): bez nazwy na początku i bez cudzej sesji."""
    from openkamil import wykonawca

    usluga = d.get("usluga") or wykonawca.domyslna_usluga()
    if not wykonawca.pelny_kamil(usluga):
        return None
    g = d.get("gdzie") or Gdzie(autor=d.get("zlecajacy"), prywatna=True)
    if g.zewnetrzna:
        return None
    miejsce, ster, wznowienie = d.get("miejsce"), d.get("sterowanie"), d.get("wznowienie")
    spis = specjalisci.widoczni(g, miejsce)
    po_id = {x.id: x for x in spis}
    slad = slad_pracy.klucz(ster, d.get("kto"), miejsce)
    watek = None
    if getattr(ster, "rutyna", None) is None:
        watek = specjalisci.klucz_watku(miejsce, d.get("aplikacja"))
    oddana = _zapisane(slad)
    # Kolejka wraca do tego samego zlecenia, a w oknie następna wiadomość może być już o czymś innym.
    dawna = getattr(ster, "slad", None) is not None
    wolany = specjalisci.wolany(przytoczone.bez(d["tekst"]), spis)
    if oddana is not None and not dawna:
        kto = po_id.get(oddana["do"])
    elif wolany is not None:
        kto = wolany[0]
    elif wznowienie is not None:
        kto = po_id.get(wznowienie.specjalista)
    else:
        kto = po_id.get(specjalisci.prowadzi(watek))
    if wznowienie is not None and wznowienie.specjalista != (kto.id if kto else 0):
        d["wznowienie"] = None  # sesja kogoś innego: od nowa, z historią
    z_nazwa: dict[str, str] = {}
    if spis:
        d["tekst"] = _bez_nazwy(d["tekst"], spis)
        cale = d.get("slowa") or ()
        d["slowa"] = tuple(_bez_nazwy(s, spis) for s in cale)
        for bez, s in zip(d["slowa"], cale, strict=True):
            if bez != s:
                z_nazwa.setdefault(bez, s)
        d["zadanie"] = _bez_nazwy(d.get("zadanie") or "", spis)
    z = _Zlecenie(spis, kto, slad, watek, Udzial(kto, spis, z_nazwa=z_nazwa))
    z.rozmowa = miejsce.rozmowa if miejsce is not None else ""
    if oddana is not None and (not dawna or oddana["do"] == (kto.id if kto else 0)):
        u = z.udzial
        u.przejeta, u.od, u.dawna, u.zrobione = oddana["polecenie"], oddana["od"], dawna, _zlacz(oddana["czesci"])
        u.pochodzenie = oddana["skad"]
        if not dawna:
            z.ile, z.czesci = oddana["ile"], oddana["czesci"]
            u.zostalo = MAX_ODDAN - z.ile
    return z


def _nastepny(z: _Zlecenie, ster: object, nota_dopisku: Callable[[list[str]], str], w: Wynik) -> None:
    """Sprawa przechodzi dalej: zapis w śladzie i praca dla tego, kto ją przejmuje."""
    u, oddanie = z.udzial, z.udzial.oddanie
    assert oddanie is not None  # noqa: S101
    nazwa = z.kto.nazwa if z.kto else (KAMIL if z.czesci else "")
    if w.tekst.strip(" .-–—\n"):  # „-”: nic nie zrobił, tylko oddał
        z.czesci.append((nazwa, w.tekst[:MAX_TEKST]))
    z.ile += 1
    z.spis = u.spis
    od, z.kto = z.kto.nazwa if z.kto else KAMIL, next((x for x in u.spis if x.id == oddanie.do), None)
    zapis = {"do": oddanie.do, "od": od, "polecenie": oddanie.polecenie, "ile": z.ile, "czesci": z.czesci}
    zapis["skad"] = sorted(u.pochodzenie)  # po restarcie nadal wiadomo, że treść jest np. z poczty
    slad_pracy.zapisz_przekazanie(z.slad, zapis)
    slad_pracy.czesci(z.slad, [])  # części pomocników poprzednika są już w jego odpowiedzi
    zmiany = [x for x in getattr(ster, "dopiski", None) or [] if getattr(x, "dostarczona", True)]
    log.info("zlecenie: sprawa oddana dalej, %d raz", z.ile)
    z.udzial = Udzial(
        z.kto,
        z.spis,
        MAX_ODDAN - z.ile,
        przejeta=oddanie.polecenie,
        od=od,
        zrobione=_zlacz(z.czesci),
        swieza=True,
        dopiski=nota_dopisku(zmiany) if zmiany else "",
        z_nazwa=u.z_nazwa,
        zmiany=zmiany,
        folder=u.folder,
        pliki=u.pliki,
        wybrane=u.wybrane,
        pochodzenie=u.pochodzenie,
    )


def _zloz(z: _Zlecenie, w: Wynik, ster: object) -> Wynik:
    """Jedna odpowiedź: części poprzedników, a pod nimi ostatnia, każda z nazwą."""
    nazwa = z.kto.nazwa if z.kto else (KAMIL if z.czesci else "")
    if not nazwa:
        return w
    p = w.przerwanie
    if p is not None:
        czesc = _zlacz([*z.czesci, (nazwa, p.czesc)])[:MAX_TEKST]
        w.przerwanie = p = replace(
            p,
            czesc=czesc,
            ruszyla=p.ruszyla or bool(z.czesci),
            karty=len(w.szkice),
            pliki=przerwanie.lista(x.name for x in w.pliki),
        )
        w.tekst = p.tekst_bez_kolejki(przerwanie.godzina(p.kiedy) if p.kiedy else None)
    elif not w.ok:
        w.tekst = "\n\n".join(x for x in (_zlacz(z.czesci), w.tekst) if x)
    else:
        w.tekst = _zlacz([*z.czesci, (nazwa, w.tekst)])
        if z.czesci and getattr(ster, "cisza", None):
            ster.cisza = None  # ostatni nie miał nic nowego, ale poprzednik miał
    if z.kto is not None and not z.czesci and (p.czesc if p is not None else w.ok):
        w.nadawca = specjalisci.nadawca(z.kto, z.rozmowa)
    return w


def z_zespolem(f: Callable[..., Wynik]) -> Callable[..., Wynik]:
    argumenty = inspect.signature(f)

    @wraps(f)
    def g(*a, **k) -> Wynik:
        from openkamil import wykonawca

        d = dict(argumenty.bind(*a, **k).arguments)
        try:
            z = _zacznij(d)
        except Exception:
            log.exception("zespół Kamilów: zlecenie idzie bez specjalistów")
            z = None
        if z is None:
            return f(*a, **k)
        ster = d.get("sterowanie")
        d["zlecenie"] = d.get("zlecenie") or f"j{secrets.token_hex(8)}"  # wspólne dla wszystkich prowadzących
        razem: dict[str, tuple] = {"szkice": (), "pliki": (), "prosby": (), "pamiec": ()}
        while True:
            _prowadzacy(z.watek, z.kto.id if z.kto else 0)
            przejete = set(z.udzial.wybrane)
            try:
                w = f(**d, udzial=z.udzial)
            except Exception:
                if not (z.udzial.swieza and (z.czesci or any(razem.values()))):
                    raise
                log.exception("zlecenie: przejęta sprawa skończyła się błędem")
                w = wykonawca.Wynik(jezyk_okna.jak_osoba(BLAD_DALEJ, *(d.get("slowa") or (d["tekst"],))), ok=False)
                przejete = set()
            # Plik wskazany przez poprzednika, którego ten prowadzący już nie wskazuje, zostaje u nas.
            razem["pliki"] = tuple(x for x in razem["pliki"] if x not in przejete or x in w.pliki)
            for pole, dotad in razem.items():
                razem[pole] = tuple(dict.fromkeys((*dotad, *getattr(w, pole))))
                setattr(w, pole, razem[pole])
            if getattr(ster, "czy_zatrzymane", False):
                if w.szkice and w.tekst in (wykonawca.ZATRZYMANE, wykonawca.WSTRZYMANE):
                    w.tekst = wykonawca.po_zatrzymaniu(ster, szkice=True)
                return w
            if z.udzial.oddanie is None or w.pytania or z.ile >= MAX_ODDAN:
                return _zloz(z, w, ster)
            _nastepny(z, ster, wykonawca.nota_dopisku, w)
            d |= {"wznowienie": None, "zaczynam": None, "w_kolejce": None}

    return g
