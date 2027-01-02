"""„Zapomnij zasadę, że masz pytać przed wysłaniem”: osoba zdejmuje zasadę, a nie ustala nowej.

To, co stoi po „że”, po dwukropku albo w cudzysłowie, mówi tylko, o którą zasadę chodzi. Nie jest więc prośbą o pytanie,
zgodą ani zakazem, w żadnym miejscu, które czyta słowa osoby. Zdejmuje ją numer z listy, a własne jednoznaczne polecenie
osoby wystarcza bez karty. Gdy program nie jest pewien, gdzie kończy się opis zasady, dalsze słowa czyta jak dotąd:
prawdziwy zakaz z tej samej wiadomości ma zostać.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openkamil.decyzje import Wpis

_CZASOWNIK = (
    r"zapomnij|zapomnie[ćc]|zapomnia[łl][ao]?|usu[ńn]|usun[ąa][ćc]|usun[ąaęe][łl][ao]?|usuwam|skasuj|skasowa[ćc]|skasowa[łl][ao]?|"
    r"kasuj[ęe]?|wykre[śs]l(?:i[ćc]|am)?|wyrzu[ćc](?:i[ćc]|am)?|wywal(?:i[ćc]|am)?|zdejmij|zdj[ąa][ćc]|zdejmuj[ęe]|anuluj[ęe]?|anulowa[ćc]|"
    r"wyma[żz]|wymaza[ćc]|znie[śs](?:[ćc])?|znosz[ęe]|cofnij|cofn[ąa][ćc]|cofam|odwo[łl]aj|odwo[łl]a[ćc]|odwo[łl]uj[ęe]|wycofaj|wycofa[ćc]|"
    r"wycofuj[ęe]|uniewa[żz]nij|uniewa[żz]niam|wy[łl][ąa]cz(?:y[ćc]|am)?|zlikwiduj|likwiduj[ęe]|"
    r"forget|remove|delete|drop|cancel|erase|scrap|discard|revoke|withdraw|lift|undo|disable|"
    r"get\s+rid\s+of|stop\s+(?:following|applying|using)|(?:przesta[ńn]|nie)\s+stos(?:uj|owa[ćc])"
)
_NIE_CHCE = (
    r"nie\s+(?:chc[ęe]|potrzebuj[ęe])(?:\s+ju[żz]|\s+wi[ęe]cej)?|(?:do\s+not|don.?t)\s+(?:want|need)(?:\s+any\s?more)?"
)
# „Zgoda” nie jest tu zasadą: jej zdjęcie to cofnięcie, które program zna od dawna.
_RZECZOWNIK = (
    r"zasad[aęeąy]?|regu[łl](?:[aęeąy]|k[aęei])?|zakaz(?:u|y|em)?|nakaz(?:u|y)?|wym[óo]g(?:u|i)?|wymagani[ea]|ograniczeni[ea]|"
    r"rules?|bans?|restrictions?|requirements?|polic(?:y|ies)"
)
_NIE_PLIK = r"(?![\w/]|\.\w)"  # „usuń zasady.docx” jest o pliku
_SLABY = (  # bez „że”, dwukropka albo cudzysłowu bywa czymś innym („usuń prośbę o płatność z maila”)
    r"pro[śs]b[aęeąy]?|poleceni[ea]|instrukcj[aęei]|ustaleni[ea]|ustawieni[ea]|wpis(?:u|y)?|zapis(?:u|y)?|notatk[aęei]|informacj[aęei]|"
    r"requests?|instructions?|orders?|settings?|preferences?|notes?|memory|entry|the\s+fact"
)
_MIEDZY = (
    r"(?:\s+(?:mi|mnie|prosz[ęe]|tylko|only|just|t[ęeąa]|t[ae]|tego|ten|moj[ąaeęi]\w*|m[óo]j|star[ąaey]\w*|poprzedni\w*|wcze[śs]niejsz\w*|"
    r"dawn\w*|wszystki\w*|sta[łl]\w*|ca[łl]\w*|swoj\w*|sw[óo]j|z|ze|swojej|pami[ęe]ci|ju[żz]|t[aą]k[ąai]\w*|"
    r"please|all|any|both|of|the|my|your|this|that|old|previous|earlier|standing|from|memory|whole|entire)){0,5}"
)
_ZE = (
    r"(?:\s*,)?\s+(?:(?:kt[óo]ra|kt[óo]ry|kt[óo]re)\s+m[óo]wi\w*\s*,?\s+)?(?:[żz]e|i[żz]|[żz]eby\w*|aby\w*|by)\b|"
    r"\s*[,(–—-]?\s*(?:which\s+says?|saying|that\s+says?)\b(?:\s+(?:that|to)\b)?|\s+(?:that|to|about|of|against)\b|"
    r"\s*:|\s*(?=[„“«\"'])|(?:\s*,)?\s+(?:o|dotycz[ąa]c\w+)\s+(?=\w*pyta)"
)
_POCZATEK = re.compile(
    rf"\b(?P<sama>{_CZASOWNIK}|{_NIE_CHCE}){_MIEDZY}\s+(?:(?P<rzecz>{_RZECZOWNIK}){_NIE_PLIK}(?:{_ZE})?|(?:{_SLABY})(?:{_ZE}))"
    rf"|\b(?P<bez>zapomnij|zapomnie[ćc]|zapomnia[łl][ao]?|forget){_MIEDZY}(?:\s*,)?\s+(?:[żz]e|[żz]eby\w*|that|to)\b",
    re.I,
)
# „Zasada, że masz pytać przed mailem, już nie obowiązuje”
_NA_KONCU = re.compile(
    rf"\b(?:{_RZECZOWNIK}|pro[śs]ba)(?:{_ZE})(?P<tresc>[^.!?;\n]{{2,300}}?)[\s,\"”)–—-]*\b"
    r"(?:ju[żz]\s+|wi[ęe]cej\s+|d[łl]u[żz]ej\s+)?(?:nie\s+obowi[ąa]zuje|przestaje\s+obowi[ąa]zywa[ćc]|(?:jest\s+)?(?:nieaktualn|niepotrzebn|zb[ęe]dn)\w+|"
    r"(?:no\s+longer|does\s*n.?t|does\s+not)\s+(?:appl(?:y|ies)|holds?|stands?)|is\s+(?:cancel+ed|void|over|gone|outdated|obsolete|no\s+longer\s+\w+))",
    re.I,
)
_SZYBKO = re.compile(
    r"zasad|regu[łl]|zakaz|nakaz|wym[óo]g|wymaga|ogranicz|zapomn|pro[śs]b|poleceni|instruk|ustale|ustawie|wpis|zapis|notat|"
    r"informac|rule|ban|restric|requir|polic|forget|request|order|setting|prefer|note|memory|entry|fact",
    re.I,
)
# „Nie zapomnij zasady”, „don't forget that”: to przypomnienie, a nie zdjęcie.
_PRZECZY = re.compile(
    r"\b(?:nie|nigdy|never|not|don.?t|cannot|can.?t|won.?t|zamiast|instead\s+of|bez|without)\s+(?:\w+\s+){0,2}$", re.I
)
_KONIEC = re.compile(r"[.!?…]+(?=[\s\"”»)]|$)|[;\n]")
_DALEJ = re.compile(
    r"(?P<laczy>\s*[,–—]\s*|\s+-\s+|\s+(?=(?:i|a|ale|oraz|lecz|tylko|natomiast|and|but|then|so)\b))"
    r"(?:(?:i|a|ale|oraz|lecz|tylko|natomiast|wi[ęe]c|potem|and|but|then|so|just|instead)\b[\s,]*)*",
    re.I,
)
_OD_TERAZ = re.compile(
    r"(?:od\s+(?:teraz|dzi[śs]|jutra)|teraz|zamiast\s+tego|poza\s+tym|za\s+to|prosz[ęe]|from\s+now\s+on|now|please|otherwise)\b[\s,]*",
    re.I,
)
_ZAKAZUJE = re.compile(r"(?:nic|niczego|nikomu|nigdzie|nigdy|nie|never|don.?t|do\s+not|nothing)\b", re.I)
_CUDZYSLOW = {"„": '”“"', "“": "”“", "«": "»", '"': '"', "'": "'"}
# „Usuń ją i nic więcej nie zmieniaj”: to o samym zdejmowaniu, więc nie ma czego zapisywać jako zakaz.
_RESZTA = re.compile(
    r"\b(?:i\s+|and\s+)?(?:(?:nic|niczego)\s+(?:wi[ęe]cej|innego|nowego|poza\s+tym)\s+nie\s+(?:zmieniaj|ruszaj|dodawaj|dopisuj|zapisuj|usuwaj|kasuj)|"
    r"nie\s+(?:zmieniaj|ruszaj|dodawaj|dopisuj|zapisuj|usuwaj|kasuj)\s+(?:nic|niczego)\s+(?:wi[ęe]cej|innego|nowego|poza\s+tym)|"
    r"(?:change|touch|save|add|remove)\s+nothing\s+(?:else|new|more)|(?:do\s+not|don.?t)\s+(?:change|touch|save|add|remove)\s+anything\s+(?:else|new|more))\b",
    re.I,
)
_Z_WYJATKIEM = re.compile(
    r"\b(?:chyba\s+[żz]e|opr[óo]cz|pr[óo]cz|poza|z\s+wyj[ąa]tkiem|tylko|je[śs]li|je[żz]eli|o\s+ile|pod\s+warunkiem|except|only|unless|if|provided|other\s+than|apart\s+from)\b",
    re.I,
)
_POD_WARUNKIEM = re.compile(
    r"\b(?:je[śs]li|je[żz]eli|o\s+ile|dop[óo]ki|dopiero|gdy\w*|kiedy|jak\s+(?:tylko|si[ęe]|ju[żz])|pod\s+warunkiem|if|unless|once|when|"
    r"as\s+long\s+as|provided)\b",
    re.I,
)
_NAJPIERW_COS = re.compile(
    r"\b(?:jak(?:by)?|w\s+razie|w\s+przypadku|zanim|po\s+tym|after|before|as\s+soon\s+as|in\s+case)\b", re.I
)
# „na razie”, „dziś”: zasada ma wrócić, a zdjęcie numerem jest na zawsze.
_NA_CHWILE = re.compile(
    r"\b(?:na\s+razie|na\s+chwil[ęe]|tym\s+razem|dzi[śs]|dzisiaj|jutro|do\s+jutra|tymczasowo|w\s+tym\s+(?:zadaniu|w[ąa]tku)|for\s+now|this\s+time|"
    r"today|temporarily|until|till|for\s+this\s+(?:task|thread))\b",
    re.I,
)


# Przed „zapomnij zasadę” może stać zwrot grzecznościowy. „Ola chce usunąć zasadę” i „usunął zasadę” to nie polecenie.
_PROSI = re.compile(
    r"^\W*(?:(?:kamil\w*|hej|cze[śs][ćc]|ok|okej|dobra|dobrze|dzi[ęe]ki|prosz[ęe]|teraz|ju[żz]|wi[ęe]c|a|i|oraz|te[żz]|jednak|mo[żz]esz|m[óo]g[łl]\w*|czy|chc[ęe]|"
    r"chcia[łl]\w*|[żz]eby[śs]|aby[śs]|trzeba|od\s+teraz|na\s+sta[łl]e|please|hey|hi|hello|ok(?:ay)?|now|and|also|can|could|would|will|you|i|want|need|"
    r"like|to|just|then|so|thanks|from\s+now\s+on|the|by[łl]a|pomy[łl]k[ai]|mistake|my)\b\W*)*$",
    re.I,
)
# „[sklep] Zapomnij zasadę…”: etykieta nie zmienia polecenia. „[Ania 10:32] …” i kilka takich linii to wklejona rozmowa.
_ETYKIETA = re.compile(r"^\s*\[(?![^\]]*\d[:.]\d)[^\]\n]{1,40}\]", re.M)
_PROSI_PYTAJAC = re.compile(r"\b(?:mo[żz]esz|m[óo]g[łl]\w*|prosz[ęe]|can|could|would|will|please)\b", re.I)
_PRZESZLY = re.compile(r"^(?:zapomnia|usun[ąaęe][łl]|skasowa[łl])", re.I)
_ZEBYS = re.compile(r"\b(?:[żz]eby[śs]|aby[śs])\W*$", re.I)
# „Zapomnij, że pisałem do Oli” nie mówi o żadnej zasadzie.
_O_ZASADZIE = re.compile(
    r"\b(?:pyta|zapyta|dopyta|zg[oó]d|potwierdz|akcept|zatwierdz|kart|zakaz|nie\s+(?:woln|mo[żz]|masz|powin)|nigdy|nic\b|nikomu|nikogo|ask|confirm|approv|"
    r"permission|consent|check\s+with|never|must|not\b|shouldn|can.?t|cannot|allowed|forbid)",
    re.I,
)


# „Zapomnij zasadę, że wysyłasz bez pytania”: zdejmowana zasada sama była zgodą.
_POZWALA = re.compile(
    r"\bbez\s+(?:moj\w+\s+)?(?:pyta|zgod|potwierdz|akcept|zatwierdz|kart)|\bnie\s+(?:\w+\s+){0,3}(?:za|do)?pyta|\bnie\s+(?:musisz|trzeba)\b|"
    r"\b(?:mo[żz]esz|wolno\s+ci|sam|samodzielnie)\b|\bwithout\s+(?:asking|(?:my\s+)?(?:permission|consent|approval|confirm))|"
    r"\b(?:not|never|don.?t|no\s+need)\s+(?:\w+\s+){0,3}(?:ask|check|confirm)|\b(?:can|may|allowed\s+to|on\s+your\s+own)\b",
    re.I,
)
_POZWALA_SLOWEM = re.compile(rf"(?:{_POZWALA.pattern})\w*(?:\s+(?:mnie|me|o\s+zgod\w*|for\s+\w+)\b)?", re.I)
_ZABRANIA = re.compile(
    r"\bnie\s+(?:(?:wolno|mo[żz]esz|masz|wysy|pisz|publik|usuw|r[óo]b|nic)\w*\s*)(?:(?!pyta).)*$|\b(?:nic|nigdy|niczego|nikomu)\b(?:(?!pyta).)*\bbez\b|"
    r"\b(?:can.?t|cannot|can\s+not|may\s+not|must\s+not|not\s+allowed|never|don.?t|not)\b(?:(?!\bask|check|confirm).)*$|"
    r"\b(?:never|not|don.?t|nothing)\b.*\bwithout\b",
    re.I,
)


@dataclass(frozen=True)
class Zdjecie:
    od: int  # początek „zapomnij zasadę…”
    tresc: tuple[int, int]  # gdzie w tekście stoi opis zdejmowanej zasady
    do: int  # koniec zdania albo początek następnej prośby
    opis: str
    mocny: bool = True  # „zasadę”, „zakaz”; a „zapomnij, że…” może być o czymkolwiek


def _nowa_prosba(t: str) -> bool:
    """Czy po przecinku albo spójniku zaczyna się już coś innego niż opis zasady: polecenie, zakaz, „od teraz…”."""
    from openkamil import wlasne_slowa

    if _OD_TERAZ.match(t) or _ZAKAZUJE.match(t):
        return True
    return any(wlasne_slowa.rozkaz(x) for x in re.findall(r"\w+", t)[:3])


def _koniec(t: str, od: int) -> int:
    koniec = m.start() if (m := _KONIEC.search(t, od)) else len(t)
    poczatek = t[od:koniec].lstrip()[:1]
    if poczatek in _CUDZYSLOW and poczatek:  # cytat zasady może mieć w środku kropkę i polecenie
        a = t.index(poczatek, od) + 1
        b = min((i for z in _CUDZYSLOW[poczatek] if (i := t.find(z, a)) >= 0), default=-1)
        if b >= 0:
            return b + 1
    for m in _DALEJ.finditer(t, od, koniec):
        if _nowa_prosba(t[m.end() : koniec]):
            return m.start()
    return koniec


@lru_cache(maxsize=256)
def zdjecia(tekst: str) -> tuple[Zdjecie, ...]:
    """Każde „zapomnij zasadę…” z tych słów, z miejscem, w którym stoi jej opis."""
    if not _SZYBKO.search(tekst):
        return ()
    wynik: list[Zdjecie] = []
    za = 0
    for m in _POCZATEK.finditer(tekst):
        if m.start() < za or _PRZECZY.search(tekst[max(0, m.start() - 40) : m.start()]):
            continue
        za = _koniec(tekst, m.end())
        wynik.append(Zdjecie(m.start(), (m.end(), za), za, tekst[m.end() : za].strip(" ,:"), m["rzecz"] is not None))
    for m in _NA_KONCU.finditer(tekst):
        if not any(z.od < m.end() and m.start() < z.do for z in wynik):
            wynik.append(Zdjecie(m.start(), m.span("tresc"), m.end(), m["tresc"].strip(" ,:")))
    return tuple(sorted(wynik, key=lambda z: z.od))


def bez_tresci(tekst: str) -> str:
    """Te same słowa bez opisów zdejmowanych zasad. Długość zostaje, więc miejsca w tekście się nie przesuwają."""
    for z in zdjecia(tekst):
        a, b = z.tresc
        tekst = tekst[:a] + " " * (b - a) + tekst[b:]
    return tekst


def bez_zdjec(tekst: str) -> str:
    """To, co osoba mówi poza zdejmowaniem zasady („…i nic więcej nie zmieniaj” też jest jeszcze o nim)."""
    ma = zdjecia(tekst)
    for z in ma:
        tekst = tekst[: z.od] + " " * (z.do - z.od) + tekst[z.do :]
    return _RESZTA.sub(lambda m: " " * len(m[0]), tekst) if ma else tekst


def jest(tekst: str) -> bool:
    return bool(zdjecia(tekst))


def zgody(tekst: str) -> list[str]:
    """Opisy, które same były zgodą („zapomnij zasadę, że wysyłasz bez pytania”): ich zdjęcie to cofnięcie zgody."""
    return [z.opis for z in zdjecia(tekst) if _POZWALA.search(z.opis) and not _ZABRANIA.search(z.opis)]


def zdjete_zgody(tekst: str) -> list[str]:
    """Na co była zgoda, którą osoba zdejmuje, już bez słów o niepytaniu."""
    return [" ".join(_POZWALA_SLOWEM.sub(" ", x).split()) for x in zgody(tekst)]


def o_zasadzie(tekst: str) -> bool:
    """Czy naprawdę chodzi o zasadę: „zapomnij, że pisałem do Oli” jest o czymś innym."""
    return any(z.mocny or _O_ZASADZIE.search(z.opis) for z in zdjecia(tekst))


def pewne(tekst: str) -> list[Zdjecie]:
    """Zdjęcia, które osoba zleca sama, teraz i bez warunku. O resztę pyta karta."""
    from openkamil import wlasne_slowa

    jej, wynik = wlasne_slowa.wlasne(tekst), []
    for z in zdjecia(tekst):
        if tekst[z.od : z.tresc[0]].strip(" ,:") not in jej or not (z.mocny or _O_ZASADZIE.search(z.opis)):
            continue
        poczatek = max((m.end() for m in _KONIEC.finditer(tekst, 0, z.od)), default=0)
        koniec = m.end() if (m := _KONIEC.search(tekst, z.do)) else len(tekst)
        przed, zdanie = tekst[poczatek : z.od], tekst[poczatek:koniec]
        if len(_ETYKIETA.findall(tekst)) == 1:
            przed = _ETYKIETA.sub("", przed)
        prosi = przed if _ZEBYS.search(przed) else re.split(r"[,–—]", przed)[-1]
        if not (
            _POD_WARUNKIEM.search(przed + " " + tekst[z.do : koniec])
            or _NAJPIERW_COS.search(przed)
            or _NA_CHWILE.search(zdanie)
            or _Z_WYJATKIEM.search(z.opis)
            or "<@" in przed  # woła kogoś innego; Kamil jest tu już jako „@Kamil”
            or not _PROSI.match(prosi)
            or (_PRZESZLY.match(tekst[z.od :]) and not _ZEBYS.search(przed))
            or ("?" in tekst[z.do : koniec] and not _PROSI_PYTAJAC.search(przed))
        ):
            wynik.append(z)
    return wynik


# --- o który zapis chodzi ---------------------------------------------------------------------------------------------
_MAILE = re.compile(r"\b(?:e-?)?mail\w*|\bpoczt\w*|\bskrzynk\w*", re.I)
_ROZMOWY = re.compile(
    r"#\w|\bkana[łl]\w*|\bchannels?\b|\bslack\w*|\bteams\w*|\btelegram\w*|\bdiscord\w*|\bwpis\w*|\bposts?\b", re.I
)
_KOMUNIKATOR = ("slack:", "teams:", "telegram:", "discord:", "#", "osoba:")
_WSZYSTKIE = re.compile(
    r"\b(?:wszystki\w+|wszelki\w+|ka[żz]d\w+|all|every|any|both|ob(?:ie|a|ydwie))\b|\b(?:zasady|regu[łl]y|zakazy|rules|bans|restrictions)\b",
    re.I,
)
_NUMER = re.compile(r"\b(?:nr|numer|no\.?|number)\s*d?(\d+)\b|\bd(\d+)\b", re.I)
_PUSTE = frozenset(
    "masz mam mnie mialem miales trzeba musisz zawsze najpierw przed kazdym kazda kazdy kazde zanim pytac pytaj pytaniu pytania zapytac "
    "zgode zgody zgoda o nie na do w z i ze zeby cos czyms moja moje moj sie always first before every each have you must should ask asking "
    "confirm approval permission me my to the a an for your with any anything something rule zasada zasade tym tego ta te it that".split()
)


def _rdzenie(t: str) -> set[str]:
    gole = "".join(_BEZ_OGONKOW.get(x, x) for x in str(t or "").casefold())
    return {x[:5] for x in re.findall(r"\w+", gole) if len(x) > 2 and x not in _PUSTE}


_BEZ_OGONKOW = dict(zip("ąćęłńóśźż", "acelnoszz", strict=True))


def _nazwy_miejsc(tekst: str) -> set[str]:
    from openkamil import zgoda_zasieg

    return {x.rpartition(":")[2].strip("#@ ").casefold() for x in zgoda_zasieg.miejsca(tekst)} - {""}


def _pasuje(opis: str, w: Wpis) -> bool:
    """Czy osoba opisała ten zapis, a nie inny albo szerszy. Te same słowa, z których powstał, wystarczą zawsze."""
    from openkamil import decyzje, zgoda_ze_slow

    gdzie, jego = _nazwy_miejsc(opis), _rdzenie(w.cytat)
    wspolne = jego & _rdzenie(opis)
    if wspolne and len(wspolne) * 3 >= len(jego) * 2 and gdzie == _nazwy_miejsc(w.cytat):
        return True
    nazwane = zgoda_ze_slow.skutki(opis)
    skutek = decyzje.WYSYLKA if w.skutek.startswith(decyzje.RODZAJ) else w.skutek
    o_tym = bool(w.temat) and bool(_rdzenie(w.temat) & _rdzenie(opis))
    if nazwane and skutek not in nazwane and not o_tym and not skutek.startswith(decyzje.NARZEDZIE):
        return False
    jego_miejsca = {x.strip("#@ ").casefold() for x in (w.nazwa, w.miejsce.rpartition(":")[2], w.miejsce)}
    if gdzie and not gdzie & (_nazwy_miejsc(w.nazwa) | jego_miejsca):
        return False
    if skutek != decyzje.WYSYLKA or gdzie:
        return True
    maile, rozmowy = bool(_MAILE.search(opis)), bool(_ROZMOWY.search(opis))
    if maile == rozmowy:
        return True
    if maile:
        return (
            w.miejsce.startswith(("mail:", "@")) or w.skutek == f"{decyzje.RODZAJ}mail" or bool(_MAILE.search(w.cytat))
        )
    return (
        w.miejsce.startswith(_KOMUNIKATOR)
        or bool(_ROZMOWY.search(w.cytat))
        or w.skutek.startswith(decyzje.RODZAJ)
        and w.skutek != f"{decyzje.RODZAJ}mail"
    )


def kaze(tekst: str, wpisy: Collection[Wpis]) -> bool:
    """Czy osoba sama każe zdjąć te zgody. To tylko zawęża, więc wystarczy, że opis do nich pasuje. O zdjęciu zakazu albo
    prośby o pytanie bez karty decyduje `wprost`."""
    from openkamil import zgoda_ze_slow

    for z in pewne(tekst):
        if numery := _numery(tekst, z):
            if all(_numer(w) in numery for w in wpisy):
                return True
            continue
        if all(_pasuje(z.opis, w) for w in wpisy) and (zgoda_ze_slow.skutki(z.opis) or not _rdzenie(z.opis)):
            return True
        slowa = _rdzenie(z.opis)
        if all(_pasuje(z.opis, w) and slowa & _rdzenie(f"{w.cytat} {w.temat} {w.nazwa}") for w in wpisy):
            return True
    return False


def _numery(tekst: str, z: Zdjecie) -> set[str]:
    return {a or b for a, b in _NUMER.findall(tekst[z.od : z.do])}


def _numer(w: Wpis) -> str:
    return str(w.zgoda or w.id)


# --- zdjęcie bez karty ------------------------------------------------------------------------------------------------
# Zdjęcie zakazu albo prośby o pytanie daje Kamilowi więcej swobody. Bez karty idzie więc tylko wtedy, gdy program rozumie
# każde słowo wiadomości i każde słowo opisu. Nie ma tu listy wyjątków („ale przy umowach…”, „żartowałem”), bo nie da się
# jej skończyć: każde nieznane słowo oznacza kartę z pełnym zakresem. Brak słowa na liście kosztuje jedną kartę.
_TEZ_O_TYM = re.compile(  # „Usuń ją z pamięci”
    rf"\b(?:{_CZASOWNIK})\s+(?:j[ąa]|go|to|je|it|them|(?:t[ęeąa]|this|that|the)\s+(?:{_RZECZOWNIK}))\b"
    r"(?:\s+(?:ca[łl]kiem|zupe[łl]nie|na\s+(?:sta[łl]e|zawsze|dobre)|(?:z|ze)\s+(?:(?:twojej|swojej|twoich|swoich)\s+)?(?:pami[ęe]ci|zasad|listy)|"
    r"(?:from\s+(?:your\s+|the\s+)?(?:memory|list|rules)|completely|entirely|permanently|for\s+good)))*",
    re.I,
)
_GRZECZNIE = re.compile(
    r"\b(?:dzi[ęe]k(?:i|uj[ęe])|prosz[ęe]|kamil\w*|od\s+teraz|na\s+sta[łl]e|ju[żz]|i\s+tyle|to\s+wszystko|ok|please|thanks|thank\s+you|"
    r"from\s+now\s+on|now|for\s+good|permanently|that.?s\s+(?:all|it)|i|and)\b",
    re.I,
)
_TO_SAMO = (  # różne słowa na to samo; „wpis” i „mail” są węższe niż „wysyłanie”, więc stoją osobno
    re.compile(r"(?:wy|roz|prze)?(?:sy[łl]|s[łl]a|[śs]l)\w*|(?:na)?pis(?:z|a[ćcnł])\w*|sen[dt]\w*|writ(?:e|ing)", re.I),
    re.compile(r"(?:usu[wnń]|(?:s|wy|po)?kas[ou])\w*|(?:delet|remov|eras)\w*", re.I),
    re.compile(r"(?:e-?)?mail\w*|poczt\w*|skrzynk\w*", re.I),
    re.compile(
        r"kana[łl]\w*|channels?|wpis\w*|post(?:y|[óo]w|em|u|s|ing|owa\w*|uj\w*)?|(?:o|wy)?publik\w*|publish\w*|pis(?:z|a[ćcnł])\w*",
        re.I,
    ),
    re.compile(r"p[łl]a[ctć]\w*|zap[łl]a\w*|pay\w*", re.I),
    re.compile(r"zmi(?:an|en)\w*|chang\w*", re.I),
    re.compile(r"plik\w*|files?", re.I),
    re.compile(r"ludzi(?:e|om|ach)?|people", re.I),
    re.compile(r"(?:wszystk|wszelk)\w*|cokolwiek|czegokolwiek|nic|niczego|everything|anything|nothing", re.I),
)
_OGOLNE = re.compile(
    r"(?:co|czego|cze|byle)?kolwiek|niczego|nic|anything|something|nothing|jak(?:ie|i)[śs]",
    re.I,
)
_PYTA = re.compile(
    r"\w*pyta\w*|zgod\w*|zgód|potwierdz\w*|akcept\w*|zatwierdz\w*|ask\w*|confirm\w*|approv\w*|permission|consent",
    re.I,
)
_ZAKAZ = re.compile(
    r"zakaz\w*|nie|nic|nikomu|nigdy|niczego|wolno|bans?|banned|never|not|don.?t|can.?t|cannot|nothing|forbid\w*", re.I
)
_ADRES = re.compile(r"<[#@!][^>\n]+>|[\w.+-]+@[\w.-]+\.\w+|(?<!\w)[#@][\w-]+")
_WYRAZ = re.compile(r"[^\W_]+(?:['’][^\W_]+)?")


_ZAKAZ_W = re.compile(rf"^(?:{_NIE_CHCE})", re.I)  # „nie chcę zasady” nie mówi o zakazie


def _jest_wyraz(wzor: re.Pattern[str], tekst: str) -> bool:
    return any(wzor.fullmatch(x) for x in _WYRAZ.findall(tekst))


def _to_samo_slowo(a: str, b: str) -> bool:
    """„Umów” i „umowy”, „wysłaniem” i „wysyłaj”: to samo, choć inaczej odmienione albo innym słowem."""
    x, y = ("".join(_BEZ_OGONKOW.get(c, c) for c in s.casefold()) for s in (a, b))
    krotszy, dluzszy = sorted((x, y), key=len)
    if x == y or len(krotszy) > 3 and dluzszy[: max(4, len(krotszy) - 2)] == krotszy[: max(4, len(krotszy) - 2)]:
        return len(dluzszy) - len(krotszy) < 4
    return any(w.fullmatch(a) and w.fullmatch(b) for w in _TO_SAMO)


_SPOIWO = re.compile(  # słowa samego „masz pytać”, które nie mówią, przed czym
    r"masz|mas|musisz|trzeba|powiniene[śs]|powinna[śs]|b[ęe]dziesz|chc[ęe]|chcia[łl]\w*|[żz]eby[śs]?|aby[śs]?|moj[aąeę]|mojej|mn[ąa]|nam|si[ęe]|"
    r"zawsze|nigdy|najpierw|wcze[śs]niej|ju[żz]|dalej|ka[żz]d\w+|razem|zanim|dotycz[ąa]c\w*|t[ęeąa]|t[ae]|tego|sta[łl][aey]|czeka[jłćs]\w*|"
    r"you|your|must|should|need|needs|have|has|had|get|got|wait|waiting|first|always|ever|every|each|time|my|our|rule|about|saying|says|i|we|"
    r"any\s?more|no|longer|already|is|are|it|this|that|if|whether",
    re.I,
)
_Z_KIM = re.compile(r"\bcheck(?:ing)?\s+(?:with|in|first|before)\b", re.I)  # „check with me”, a nie „sending a check”
# „Przed wysłaniem do mnie”, „moich plików”, „wysłaniem potwierdzenia”: słowa o pytaniu, a jednak zawężają
_A_JEDNAK = re.compile(
    r"\b(?:do|u)\s+(?:mnie|nas)\b|\bto\s+(?:me|us)\b|"
    r"\b(?:my|our|moj\w*|moich|nasz\w*)\b(?!\s+(?:\w+\s+)?(?:zgod|akcept|potwierdz|zatwierdz|approv|permission|consent|confirm|ok\b))|"
    r"(?:\w*(?:sy[łl]|s[łl]a|usu|kasow)\w*|sending|send|deleting|delete|posting|post)\s+(?:\w+\s+)?"
    r"(?:zgod\w*|zgód|potwierdze[nń]\w*|akceptacj\w*|zatwierdze[nń]\w*|zapyta[nń]\w*|permissions?|consents?|confirmations?|approvals?)\b",
    re.I,
)


def _puste(x: str) -> bool:
    from openkamil import zgoda_zrozumiana

    gole = "".join(_BEZ_OGONKOW.get(c, c) for c in x.casefold())
    return (
        gole in _PUSTE
        or x.casefold() in zgoda_zrozumiana._SPOIWO
        or any(w.fullmatch(x) for w in (_SPOIWO, _PYTA, _ZAKAZ, _OGOLNE))
    )


def _caly(tekst: str, z: Zdjecie, w: Wpis) -> bool:
    """Czy opis obejmuje cały zapis. Słowo, którego nie ma w zapisie (kanał, faktury, Acme), zawęża: osoba mówi o części
    albo o innej zasadzie."""
    if not _pasuje(z.opis, w):
        return False
    jego = f"{w.cytat} {w.nazwa} {' '.join(w.slowa_tematu)}"
    o_pytaniu, jego_pytanie = (_jest_wyraz(_PYTA, x) or bool(_Z_KIM.search(x)) for x in (z.opis, jego))
    jego_zakaz = _jest_wyraz(_ZAKAZ, jego)
    o_zakazie = not o_pytaniu and _jest_wyraz(_ZAKAZ, f"{_ZAKAZ_W.sub(' ', tekst[z.od : z.tresc[0]])} {z.opis}")
    if o_pytaniu and jego_zakaz and not jego_pytanie or o_zakazie and not jego_zakaz:
        return False
    gole = _ADRES.sub(" ", _NUMER.sub(" ", _Z_KIM.sub(" ", z.opis)))  # kanał i adres sprawdziło już `_pasuje`
    if _A_JEDNAK.search(gole) and not _A_JEDNAK.search(w.cytat):
        return False
    slowa = _WYRAZ.findall(jego) + _szersze(w)
    return all(_puste(x) or any(_to_samo_slowo(x, y) for y in slowa) for x in _WYRAZ.findall(gole))


def _szersze(w: Wpis) -> list[str]:
    """Słowa, które obejmują cały zapis, choć go tak nie nazwano: „wysyłanie” wpis na kanale, a „kanał” #social."""
    from openkamil import decyzje

    if w.skutek == decyzje.USUWANIE:
        return ["usuwanie"]
    if w.skutek != decyzje.WYSYLKA and not w.skutek.startswith(decyzje.RODZAJ):
        return []
    if w.miejsce.startswith(_KOMUNIKATOR):
        return ["wysyłanie", "kanał"]
    return ["wysyłanie", "mail"] if w.miejsce.startswith(("mail:", "@")) else ["wysyłanie"]


def _sama_prosba(tekst: str) -> bool:
    """Czy cała wiadomość mówi tylko „zapomnij tę zasadę”. Cokolwiek jeszcze (wyjątek, „zostaw ją”, „Ania pisze”, zlecenie)
    może zmieniać sens, więc wtedy pyta karta."""
    if "?" in tekst and not _PROSI_PYTAJAC.search(tekst):
        return False
    ma = zdjecia(tekst)
    if not ma:
        return False
    przed, po = tekst[: ma[0].od], bez_zdjec(tekst)[ma[0].od :]
    if len(_ETYKIETA.findall(tekst)) == 1:
        przed = _ETYKIETA.sub("", przed)
    return bool(_PROSI.match(przed)) and not re.search(r"\w", _GRZECZNIE.sub(" ", _TEZ_O_TYM.sub(" ", po)))


def wprost(tekst: str, wpisy: Collection[Wpis], inne: Collection[Wpis] = ()) -> bool:
    """Czy osoba jednoznacznie każe zdjąć właśnie te zapisy, więc karta jest zbędna. `inne`: jej pozostałe zasady; gdy opis
    pasuje także do którejś z nich, nie wiadomo, o którą chodzi."""
    zdjete = pewne(tekst)
    if not wpisy or len(zdjete) != len(zdjecia(tekst)) or not _sama_prosba(tekst):
        return False

    def ta(z: Zdjecie, w: Wpis) -> bool:
        numery = _numery(tekst, z)
        return (not numery or _numer(w) in numery) and _caly(tekst, z, w)

    for z in zdjete:
        if not all(ta(z, w) for w in wpisy):
            continue
        te = {_zakres(w) for w in wpisy}
        slowa = {" ".join(w.cytat.split()) for w in wpisy if w.cytat}  # jedno zdanie osoby bywa zapisane jako kilka
        obce = [w for w in inne if _zakres(w) not in te and " ".join(w.cytat.split()) not in slowa and ta(z, w)]
        if not obce or _WSZYSTKIE.search(tekst[z.od : z.tresc[0]]) and not _NIE_CHCE_JUZ.match(tekst[z.od :]):
            return True
    return False


_NIE_CHCE_JUZ = re.compile(_NIE_CHCE, re.I)  # „nie chcę już zasady”: to jedna, nie „zasady”


def _zakres(w: Wpis) -> tuple[str, str, str]:
    return w.skutek, w.miejsce, w.temat


def sam_opis(tekst: str, cytat: str) -> bool:
    """Czy `cytat` z tych słów mówi tylko o zdejmowaniu zasady, więc nie powstaje z niego żaden nowy zapis."""
    from openkamil import wlasne_slowa, zgoda_start

    wyrazy = re.findall(r"\w+", cytat)
    if not wyrazy or not jest(tekst):
        return False
    wzor = re.compile(r"(?<!\w)" + r"\W+".join(map(re.escape, wyrazy)) + r"(?!\w)", re.I)
    if (m := wzor.search(tekst)) is None or not any(z.od < m.end() and m.start() < z.do for z in zdjecia(tekst)):
        return False
    reszta = bez_zdjec(tekst)[m.start() : m.end()]
    return not (zgoda_start.o_pytaniu(reszta) or wlasne_slowa.zakazuje(reszta))
