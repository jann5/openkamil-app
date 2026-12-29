"""„Przywróć zgody zadaniom o kawie i oknach”: które z cofniętych zgód osoba nazwała.

Wszystko wraca tylko wtedy, gdy prośba niczego nie zawęża („przywróć zgody”, „przywróć wszystkie zgody”). Każde inne
słowo coś nazywa. Pasuje do cofniętej zgody: wraca ta jedna. Nie pasuje do żadnej: nie wraca nic ponad to, co nazwane, a
Kamil pokazuje listę do wyboru. Słowo, którego program nie zna, nigdy nie znaczy „wszystko”."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from openkamil import cofniecie_o_czym as o_czym
from openkamil import ktora_zgoda, zakres_strona, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.jezyk_okna import po_angielsku

if TYPE_CHECKING:
    from openkamil.zgoda_powrot import Zdarzenie


@dataclass(frozen=True)
class Rzecz:
    """Jedna rzecz, którą zabrało cofnięcie: zgoda, stałe zadanie albo temat, o który zgoda zaczęła pytać."""

    zgoda: int | None = None
    zadanie: int | None = None
    temat: str = ""
    opis: str = ""  # tak ją widzi osoba
    nazwa: str = ""  # opis w obu językach i nazwa zadania
    slowa: str = ""  # słowa, którymi osoba ją dała, i treść zadania
    rodzaje: frozenset[str] = frozenset()
    odbiorcy: frozenset[str] = frozenset()


@dataclass
class Wybor:
    wszystko: bool = False
    rzeczy: list[Rzecz] = field(default_factory=list)
    nieznane: list[str] = field(default_factory=list)  # nazwane, ale nie ma ich wśród cofniętych albo pasuje kilka

    @property
    def zgody(self) -> set[int]:
        return {x.zgoda for x in self.rzeczy if x.zgoda is not None and not x.temat}

    @property
    def zadania(self) -> set[int]:
        return {x.zadanie for x in self.rzeczy if x.zadanie is not None and x.zgoda is None}

    @property
    def tematy(self) -> set[tuple[int, str]]:
        return {(x.zgoda, x.temat) for x in self.rzeczy if x.zgoda is not None and x.temat}


# --- co zostało cofnięte ----------------------------------------------------------------------------------------------
def cofniete(z: Zdarzenie) -> list[Rzecz]:
    from openkamil import rutyny, zakres, zakres_wpis

    wynik: list[Rzecz] = []
    with sesja() as s:
        wiersze = {n: w for n in sorted({*z.zgody, *z.tematy}) if (w := s.get(ZgodaStala, n)) is not None}
        dane = {n: (zgody._widok(w), zakres.rodzaje_wiersza(s, w), w.rutyna or "") for n, w in wiersze.items()}
    ze_zgoda = set()
    for n, (widok, rodzaje, rutyna) in dane.items():
        nr = int(rutyna) if rutyna.isdigit() else None
        r = (rutyny.jedna(nr) or {}) if nr is not None else {}
        opis = ktora_zgoda.opis(widok)
        wspolne = {
            "zadanie": nr,
            "slowa": f"{widok.cytat or ''}\n{r.get('tresc') or ''}",
            "rodzaje": frozenset(rodzaje),
            "odbiorcy": frozenset(widok.odbiorcy),
        }
        if n in z.zgody:
            ze_zgoda.add(nr)
            wynik.append(Rzecz(n, opis=opis, nazwa=f"{opis}\n{po_angielsku(widok.opis)}", **wspolne))
        for t in sorted(z.tematy.get(n, ())):
            temat = t.removeprefix(zgody.PYTAJ_O)
            wynik.append(Rzecz(n, temat=t, opis=f"{opis}: {temat}", nazwa=temat, **{**wspolne, "slowa": ""}))
    for nr in sorted(set(z.zadania) - ze_zgoda):
        if (r := rutyny.jedna(nr)) is None:
            continue
        w = zakres_wpis.wynik_zadania(nr)
        wynik.append(
            Rzecz(
                zadanie=nr,
                opis=f"stałe zadanie „{r['nazwa'] or nr}”",
                nazwa=r["nazwa"] or "",
                slowa=r["tresc"] or "",
                rodzaje=frozenset({w[0].rodzaj}) if w is not None else frozenset(),
                odbiorcy=frozenset(w[0].odbiorcy) if w is not None else frozenset(),
            )
        )
    return wynik


def lista(rzeczy: Collection[Rzecz]) -> str:
    """Dla modelu: z numerami, którymi może wybrać."""
    tematy: dict[str, list[str]] = {}
    for x in rzeczy:
        if x.temat:
            tematy.setdefault(x.nazwa, []).append(str(x.zgoda))
    wynik = [
        f"zadanie nr {x.zadanie}: {x.opis}" if x.zgoda is None else f"zgoda nr {x.zgoda}: {x.opis}"
        for x in rzeczy
        if not x.temat
    ]
    wynik += [f"temat „{t}”, o który pytają zgody nr {', '.join(n)}" for t, n in tematy.items()]
    return "; ".join(wynik[:30])


# --- o czym mówi prośba -----------------------------------------------------------------------------------------------
_WYPELNIACZ = set(
    "przywroc przywroccie przywracam przywrocic oddaj oddaje wroc wrocmy wracamy cofnij odwolaj odkrec anuluj undo revert "
    "cancel restore reinstate bring give back put set change switch turn "
    "zgoda zgode zgody zgod zgodom zgodami pozwolenie pozwolenia pozwolen uprawnienie uprawnienia uprawnien consent consents "
    "permission permissions approval approvals "
    "to te ta tamto tamte tamta tych tym tego wszystko wszystkie wszystkich wszystkim all every everything of the my me "
    "it that this them those these i we you a an as was were is are be were how way things previous earlier before had "
    "moje moja moich mi mnie nam nasze ci ty ja mam mialem mialam mielismy dalem dalam wczesniej wczesniejsze "
    "wczesniejszych wczesniejszego poprzedni poprzednie poprzednia poprzednich poprzedniego przedtem dawne dawniej stare "
    "ostatnie ostatnio cofniete odwolane jak bylo byly byla byl co stan stanu do na znowu znow ponownie teraz juz jednak "
    "nadal dalej ma maja niech byc tak rob dzialaj prosze please kamil kamilu hej hey hi ok okej dobra dobrze dzieki "
    "thanks thank again now just so then nie pytaj bez pytania don t dont ask no sorry przepraszam pomylka oj ups "
    "czy mozesz mozna moglbys chce chcialbym chcialabym can could would like want to from od w o z i oraz and".split()
)
_BO = re.compile(r"[,;–—-]?\s*\b(?:bo|ponieważ|poniewaz|gdyż|gdyz|because|since|cause)\b.*", re.I | re.S)
_OPROCZ = re.compile(
    r"\b(?:opr[óo]cz|poza|z\s+wyj[ąa]tkiem|za\s+wyj[ąa]tkiem|minus|ale\s+(?:nie|bez|o)|bez\s+(?!pytania|zgody)|tylko\s+nie|except(?:\s+for)?|"
    r"apart\s+from|other\s+than|but\s+(?:not|keep)|not\s+(?:for|the))\b",
    re.I,
)
_ZAWEZA = re.compile(
    r"\W*(?:ale|tylko|jedynie|wyłącznie|oprócz|poza|bez|z\s+wyjątkiem|nie|only|just|but|except|not|apart)\b", re.I
)
_ROZDZIELA = re.compile(r"\s*(?:[,;&]|\b(?:i|oraz|lub|albo|a\s+także|and|or|plus)\b)\s*", re.I)
_ZADANIOM = re.compile(r"\b(?:zada(?:nie|nia|niu|niom|niach|ń)|rutyn\w*|tasks?|routines?)\b", re.I)
_NR_ZADANIA = re.compile(r"\b(?:zada\w+|rutyn\w*|tasks?|routines?)\s+(?:(?:nr|numer|no|number|#)\.?\s*)?(\d+)\b", re.I)
_NR_KOLEJNY = re.compile(r"(?:[,;&]|\b(?:i|oraz|and)\b)\s*(?:(?:nr|numer|no|number)\.?\s*)?(\d+)\b(?![:.]\d)", re.I)
_JEDNA = re.compile(r"\b(?:zgodę|zgode|pozwolenie|uprawnienie|consent|permission|approval)\b", re.I)
_KANAL = re.compile(r"<#[A-Z0-9]+(?:\|[^>]*)?>|(?<!\w)#[\w-]+")
_ZWYKLE_W_ZADANIU = re.compile(r"^(?:zadani|rutyn|stal(?:e|a|ego|ych|ym|ymi|emu)$|tasks?$|routines?$|standing|nr$|numer|number$|only$|tylko|jedynie|wylacznie|dla$|for$|about$|on$|in$|ale$|but$)")  # fmt: skip


def zdania_prosby(zdania: list[str], prosba: str) -> str:
    """Zdanie z prośbą i te po nim, które ją zawężają („Przywróć zgody. Tylko na notatki.”)."""
    if prosba not in zdania:
        return prosba
    od = zdania.index(prosba)
    return " , ".join([prosba, *(x for x in zdania[od + 1 :] if _ZAWEZA.match(x))])


def _krotko(tekst: str) -> str:
    """„przywróć zgodę księgowej” -> „księgowej”: to, czego nie rozpoznano, słowami osoby."""
    nazwane = [x for x in re.findall(r"[#@]?[\w.@-]*\w", tekst) if _nazwy(x)]
    return " ".join(nazwane or tekst.split())


def _nazwy(tekst: str) -> list[str]:
    return [x for x in o_czym.slowa(tekst) if x not in _WYPELNIACZ and not _ZWYKLE_W_ZADANIU.match(x)]


def _rodzaje(tekst: str) -> frozenset[str]:
    z = zgody.rozpoznaj(zgody.Slowa("", f"cofnij zgodę na {tekst}"))
    return z.rodzaje if z is not None else frozenset()


def _miejsca(tekst: str) -> tuple[list[str], str]:
    """(nazwane adresy, kanały i strony; reszta słów)."""
    kanaly = _KANAL.findall(tekst)
    reszta = _KANAL.sub(" ", tekst)
    maile = zgody._ADRES.findall(reszta)
    reszta = zgody._ADRES.sub(" ", reszta)
    strony = sorted(zakres_strona.z_tekstu(reszta))
    return [*kanaly, *(f"mail:{m.casefold()}" for m in maile), *strony], zakres_strona._ADRES.sub(" ", reszta)


def _tu(miejsce: str, x: Rzecz) -> bool:
    if miejsce.startswith(zakres_strona.STRONA):
        return zakres_strona.objeta(miejsce, x.odbiorcy) or any(zakres_strona.objeta(o, [miejsce]) for o in x.odbiorcy)
    if miejsce.startswith("mail:"):
        return miejsce in x.odbiorcy
    return bool(_czlony(miejsce) & _czlony(" ".join([*x.odbiorcy, x.opis])))


def _czlony(t: str) -> set[str]:
    return {c.casefold() for c in re.findall(r"[\w-]+", t)}


def _pasujace(czlon: str, rzeczy: list[Rzecz], zadaniom: bool, jedna: bool) -> list[Rzecz] | None:
    """Rzeczy, o których mówi ten człon; None: człon niczego nie nazywa."""
    miejsca, reszta = _miejsca(czlon)
    slowa = _nazwy(reszta)
    if not (miejsca or slowa):
        return None
    moje = [x for x in rzeczy if x.zadanie is not None] if zadaniom else rzeczy
    for m in miejsca:
        moje = [x for x in moje if _tu(m, x)] or [
            x for x in moje if _czlony(m) & _czlony(" ".join(_KANAL.findall(x.slowa)))
        ]
    if slowa and (rodzaje := _rodzaje(reszta)):
        moje = [x for x in moje if rodzaje & x.rodzaje]
        slowa = [x for x in slowa if not _rodzaje(x)]
    if slowa:
        for tekst in (lambda x: x.nazwa, lambda x: f"{x.nazwa}\n{x.slowa}"):  # najpierw nazwa, potem słowa osoby
            ile = [(sum(o_czym.pasuje((w,), tekst(x)) or w in o_czym.slowa(tekst(x)) for w in slowa), x) for x in moje]
            naj = max((i for i, _ in ile), default=0)
            if naj and naj * 2 >= len(slowa):
                moje = [x for i, x in ile if i == naj]
                break
        else:
            return []
    if jedna and len(moje) > 1:  # „zgodę na wpisy”: ta ogólna, a nie zgody stałych zadań
        # Temat, o który pytają od tego samego cofnięcia inne zgody, to ta sama decyzja, a nie druga zgoda.
        tematy = [x for x in moje if x.temat]
        ogolne = [x for x in moje if x.zadanie is None and not x.temat]
        if len(ogolne) == 1 or (not ogolne and len({x.temat for x in tematy}) == 1):
            return ogolne + tematy
        return []
    return moje


def _nazwane(tekst: str, rzeczy: list[Rzecz], zadaniom: bool = False) -> Wybor:
    """`wszystko`: ten tekst niczego nie nazywa."""
    numery = zgody.numery_zgod(tekst)
    zadania = {int(n) for n in _NR_ZADANIA.findall(tekst)}
    if numery or zadania:
        (numery or zadania).update(int(n) for n in _NR_KOLEJNY.findall(tekst) if int(n) not in zadania)
        moje = [x for x in rzeczy if x.zgoda in numery or x.zadanie in zadania]
        sa = {x.zgoda for x in moje} | {x.zadanie for x in moje}
        return Wybor(False, moje, [f"nr {n}" for n in sorted((numery | zadania) - sa)])
    jedna = _JEDNA.search(tekst) is not None
    w, cos = Wybor(), False
    for czlon in _ROZDZIELA.split(tekst):
        zadaniom = zadaniom or _ZADANIOM.search(czlon) is not None
        moje = _pasujace(czlon, rzeczy, zadaniom, jedna)
        if moje == [] and zadaniom:
            moje = _pasujace(czlon, [x for x in rzeczy if x.zadanie is None], False, jedna)
        if moje is None:
            continue
        cos = True
        if moje:
            w.rzeczy += [x for x in moje if x not in w.rzeczy]
        else:
            w.nieznane.append(_krotko(czlon))
    if not cos and zadaniom:  # „przywróć zgody stałym zadaniom”
        return Wybor(False, [x for x in rzeczy if x.zadanie is not None])
    if not cos and jedna and len(rzeczy) > 1:  # „przywróć zgodę”: jedną, a nie wiadomo którą
        return Wybor(False, [], [" ".join(tekst.split())])
    w.wszystko = not cos
    return w


def wybierz(prosba: str, rzeczy: list[Rzecz]) -> Wybor:
    glowne, *oprocz = _OPROCZ.split(_BO.sub("", prosba), maxsplit=1)
    w = _nazwane(glowne, rzeczy)
    if not oprocz:
        return w
    bez = _nazwane(oprocz[0], rzeczy, _ZADANIOM.search(glowne) is not None and not w.wszystko)
    if bez.nieznane or bez.wszystko:  # nie wiadomo, czego nie ruszać: nie ruszamy niczego
        return Wybor(False, [], bez.nieznane or [_krotko(oprocz[0])])
    return Wybor(False, [x for x in (rzeczy if w.wszystko else w.rzeczy) if x not in bez.rzeczy], w.nieznane)
