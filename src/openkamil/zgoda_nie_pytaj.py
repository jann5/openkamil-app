"""Rzecz, o którą osoba każe NIE pytać, nie jest wyjątkiem od zgody: „nie pytaj mnie o wpisy o parkingu”.

Mały model czytał takie zdanie na odwrót i dokładał kartę do tego, na co właśnie była zgoda. Tu program sam znajduje
części wypowiedzi, które tylko pozwalają, i zdejmuje z opisu modelu to, co stoi wyłącznie w nich. Prawdziwy wyjątek
z tego samego zdania („…, ale o cenach zawsze pytaj”) zostaje, a gdy nie da się rozstrzygnąć, zostaje karta.

Wyjątek można powiedzieć na tyle sposobów („minus umowy”, „niezwiązane z umowami”, “non-legal”), że program nie zna ich
wszystkich. Dlatego nie szuka wyjątków, tylko sprawdza, czy między „nie pytaj” a rzeczą stoją same obojętne słowa. Każde
nieznane słowo przy słowie, które coś wyłącza (oprócz, minus, bez, niezwiązane), znaczy „niejasne” i rzecz zostaje w
opisie (`_wprost`). Bez takiego słowa nieznane słowo jest zwykłym opisem rzeczy."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache

from openkamil import cofniecie_o_czym as o_czym
from openkamil import wlasne_slowa, zgoda_o_czym, zgoda_wyjatek

_ZE = re.compile(r",\s*(?=(?:że|żeby\w*|aby\w*|by[mś]?)\b)", re.I)
_ADRES_LUB_KANAL = re.compile(r"<[^>\s]*>|\S+@\S+|https?://\S+|#[\w-]+")
_CZESCI = re.compile(
    r"[,;:!?()\n–—«»„”\"]|\.(?=\s|$)|\s-\s|"
    r"(?<!about\s)(?<!for\s)(?<!of\s)(?<!post\s)(?<!send\s)\ba\b|\b(?:ale|lecz|jednak|natomiast|i|oraz|ani|lub|albo|and|or|nor|but|however|though)\b|"
    # od tych słów zaczyna się wyjątek albo warunek
    r"(?=\b(?:oprócz|oprocz|prócz|procz|poza|minus|wyjąwszy|za\s+wyjątkiem|z\s+wyjątkiem|wyłączając|pomijając|chyba|dopóki|póki|"
    r"dopiero|jeśli|jesli|jeżeli|jezeli|gdy|gdyby|kiedy|czy|jak|jeżeliby|tylko|jedynie|zanim|aż|że\s+chyba|któr\w+|"
    r"except|excluding|unless|until|till|if|when|whenever|whether|besides|apart|other\s+than|only|once|while|which|before|"
    r"with\s+the\s+exception)\b)",
    re.I,
)
_LISTA = re.compile(r"\s*(?:,|i|oraz|ani|lub|albo|and|or|nor)\s*", re.I)
_PRZY_CZYM = set(  # „nie pytaj mnie, gdy wrzucasz wpisy o kawie”, “don't ask me before posting about coffee”
    "gdy kiedy czy jak jesli jezeli zanim if when whenever whether before".split()
)
_NIE = set("nie nigdy przestan przestancie dont not never stop neednt no".split())
_PYTAJ = re.compile(r"^(?:pytaj(?:cie)?|(?:za|do|s)?pytac|(?:za|do)pytuj|dopytuj|dopytywac|pytal[ae]?|asks?|asking)$")
_KAZDE_PYTANIE = re.compile(r"^(?:za|do|s|wy)?pyt\w*$|^ask\w*$")
_MIEDZY = set(  # „nie musisz mnie już więcej pytać”, „nie chcę, żebyś mnie pytał”, “you don't have to keep asking”
    "mnie nas mi juz wiecej tez nigdy nie ciagle znowu znow za kazdym razem musisz musicie trzeba potrzeba potrzebujesz "
    "potrzeby ma chce zebys zebyscie abys bys mozesz powinienes wcale o to need needs to have ever even bother keep me "
    "us again always want you should".split()
)
_BEZ = re.compile(
    r"\bbez\s+(?:\w+\s+){0,2}?(?:pyt|zgod|potwierdz|akcept|zatwierdz)\w*|"
    r"\bwithout\s+(?:\w+\s+){0,3}?(?:ask|check|confirm|approv|permission|consent)\w*"
)
_ZNAKI = set(  # to, przy czym zwykle stoi wyjątek
    "oprocz procz poza minus wyjawszy wyjatkiem wyjatek wyjatki wyjatkowo wylaczajac pomijajac chyba dopoki poki dopiero jesli jezeli "
    "gdy gdyby kiedy jak tylko jedynie zanim az bez except excluding exception exceptions unless until till if when "
    "whenever besides apart other only once while which before without wait hold leave keep skip avoid "
    "mi mna moj moja moje moich mojej sam sama osobiscie recznie myself mine my i ill id zawsze always".split()
)
_ZAIMKI = set("go je jej jego ich nich nim nia niego niej nimi im it its them they this that these those te ten ta to "
              "tym tych tej tego one".split())  # fmt: skip
_GO = set("go je ja it them".split())
_NIEGROZNE = set(  # „tak, publikuj je sam od razu”
    "tak ok okej okay yes yeah sure dobra dobrze jasne kamil prosze dzieki dziekuje please thanks thank you just sam "
    "sama samo sami od razu po prostu smialo juz go ahead them it je go to te ten ta w na do z o u the on in to a an "
    "wszystko wszystkie wpis wpisy wpisow post posts maile mail maila mailem email emails wiadomosc wiadomosci "
    "zadanie zadania task yourself right away tylko zawsze always".split()
)
_WSTRZYMAJ = re.compile(  # „o umowy nie pytaj, wstrzymaj”: polecenie, którego nie zna `wlasne_slowa.rozkaz`
    r"^\w{2,}[aeiuy]j(?:cie|my)?$|^(?:pomin|odloz|odrzuc|zostaw|zablokuj|zatrzym|wstrzym|cofnij|anuluj|zrob|daj|"
    r"hold|stop|pause|cancel|block|delete|drop|save|draft|queue)\w*$"
)
_ZENSKI = re.compile(r"^\w{2,}[dgknrstw]i?ej$")  # „z jesiennej imprezy firmowej” to nie „wstrzymaj”
_ILE_NAZW = 4  # dłuższa część bez przecinków może kryć drugie polecenie
_KONCOWKI = re.compile(r"(?:iach|iami|ach|ami|iom|iem|ie|om|em|es|ow|a|e|i|y|o|u|s)$")


_ODWRACA = set(
    "no non nor not nie ni ani nothing nic niczego else others other innych inne inny bez without never nigdy".split()
)
_ZWYKLE = re.compile(  # „ten nasz nowy codzienny wpis o parkingu przesuń na 9”
    r"^(?:codzienn|dzienn|tygodniow|miesieczn|cotygodniow|now[yeai]|nowych|nowego|nowej|nasz|twoj|kolejn|zwykl|"
    r"przesu|przenie|zmie|ustaw|jeszcze|zbyt|automatyczn|"
    r"new$|our$|your$|anymore$|usual$|regular$|monthly$|automat|move$|change$|set$|reschedul|shift$)"
)
_PRZYIMKI = set("w we na do dla z ze od po przy o in on at to for from of with about".split())
_MIEJSCE = set("pod nad obok przy under near behind inside".split())  # „o parkingu pod biurem”
_RODZAJNIKI = {"the", "a", "an", "our", "your"}
_PRZYDAWKA = re.compile(r"^(?!nie|bez|poza)\w{3,}(?:ych|ich|ym|im)$")  # „o wolnym parkingu”
_PRZYMIOTNIK = re.compile(  # „z jesiennej imprezy firmowej”, „cotygodniowe raporty”: opis rzeczy, nie następna rzecz
    r"^(?!nie|bez|poza)(?:\w{3,}(?:ych|ich|ym|im|ego|emu)|\w{4,}ej|\w{6,}owe)$"
)
_PRZECZY = re.compile(r"^(?:nie|non|un|bez|poza|anti|anty|ex)\w{3}")  # „pozaumowne”, “nonlegal”
_WYLACZA = re.compile(  # słowa, które robią wyjątek; bez żadnego z nich nieznane słowo jest zwykłym opisem rzeczy
    r"^(?:o?procz|minus|poza|bez|zamiast|wyjawszy|wyjat\w*|wylacz\w*|pomij\w*|pomin\w*|omij\w*|omin\w*|ale|lecz|jednak|"
    r"pozbaw\w*|dalek\w*|brak\w*|chyba|tylko|jedynie|wolne|dopoki|poki|dopiero|jesli|jezeli|gdy|gdyby|zanim|az|"
    r"exclud\w*|except\w*|unless|until|till|without|outside|beyond|apart|aside|besides|other|instead|but|only|if|when|"
    r"before|irrelevant|devoid|void|far|lack\w*|minus|sans|skip\w*|omit\w*|avoid\w*|free|save|barring|less)$"
)


def _wylacza(x: str) -> bool:
    return x in _ODWRACA or bool(_WYLACZA.match(x) or _PRZECZY.match(x))


@dataclass(frozen=True)
class _Podzial:
    pozwala: tuple[tuple[str, ...], ...]  # „nie pytaj mnie o wpisy o parkingu”
    lista: tuple[str, ...]  # „…, kawę i okna”: samo słowo po „nie pytaj o…”; rzecz, gdy model tak ją nazwał
    dalej: bool  # po pozwoleniu stoi jeszcze coś niejasnego („…, dopnę”)
    reszta: tuple[tuple[str, ...], ...]  # wszystko, co nie jest samym pozwoleniem ani „publikuj je sam”

    @property
    def wyjatkowe(self) -> tuple[tuple[str, ...], ...]:
        return tuple(c for c in self.reszta if _znaczy_wyjatek(c))

    @property
    def odsyla(self) -> bool:
        """„…, tylko najpierw mi go pokaż”: wyjątek może mówić o rzeczy z pozwolenia, choć jej nie nazywa."""
        return any(set(c) & _ZAIMKI or not zgoda_wyjatek.ma_rzecz(" ".join(c)) for c in self.wyjatkowe)


def _znaczy_wyjatek(c: tuple[str, ...]) -> bool:
    return any(
        x in _ZNAKI | _NIE | zgoda_wyjatek._NAJPIERW
        or _KAZDE_PYTANIE.match(x)
        or zgoda_wyjatek._POKAZ.match(x)
        or zgoda_wyjatek._OCENIA.match(x)
        for x in c
    )


def _pozwolenie(c: list[str]) -> tuple[list[str], bool] | None:
    """Reszta słów części bez samego „nie pytaj” albo „bez pytania” i czy to było „nie pytaj o…”."""
    for i, x in enumerate(c):
        if x not in _NIE:
            continue
        k = i + 1
        while k < len(c) and c[k] in _MIEDZY:
            k += 1
        if k < len(c) and _PYTAJ.match(c[k]):
            return [*c[:i], *c[k + 1 :]], True
        if c[k : k + 2] == ["check", "with"]:
            return [*c[:i], *c[k + 2 :]], True
        return None  # „nie wysyłaj…”, „nie zapomnij zapytać”
    zdanie = " ".join(c)
    m = _BEZ.search(zdanie)
    return (f"{zdanie[: m.start()]} {zdanie[m.end() :]}".split(), False) if m else None


def bez_slow_zgody(tekst: str) -> str:
    """Wypowiedź bez samych słów zgody („bez pytania”, „nie pytaj mnie”): to, co zostało, może być odmową."""
    czesci = []
    for x in _CZESCI.split(_ADRES_LUB_KANAL.sub(" ", tekst)):
        c = o_czym.slowa(x or "")
        while (p := _pozwolenie(c)) is not None:
            c = p[0]
        czesci.append(" ".join(c))
    return ", ".join(x for x in czesci if x)


def _samo_pozwolenie(c: list[str]) -> bool | None:
    """Czy ta część tylko pozwala: jedno „nie pytaj” i żadnego drugiego polecenia. True: „nie pytaj o…”."""
    if (p := _pozwolenie(c)) is None:
        return None
    zostalo, o_pytaniu = p
    n = _bez_polecenia(zostalo)
    return o_pytaniu if n is not None and len(n) <= _ILE_NAZW and not _zlepione(zostalo) else None


def _zlepione(c: list[str]) -> bool:
    """„O kawę umowy dopnę”: trzy nazwy pod rząd, bo zapis zgody gubi nową linię. Może to być drugie polecenie."""
    pod_rzad = 0
    for x in c:
        nazwa = (
            x not in zgoda_o_czym._PUSTE | _NIEGROZNE | _MIEJSCE
            and not o_czym._WYSYLKI.match(x)
            and not _publikuje(x)
            and not _PRZYMIOTNIK.match(x)
        )
        pod_rzad = pod_rzad + 1 if nazwa else 0
        if pod_rzad > 2:
            return True
    return False


def _bez_polecenia(zostalo: list[str]) -> list[str] | None:
    """Nazwy w tych słowach. None: stoi tu też inne polecenie albo znak wyjątku."""
    zostalo = [x for x in zostalo if x not in {"mnie", "me", "nas", "us", "juz", "wiecej", "nigdy", "zawsze", "always"}]
    if _znaczy_wyjatek(tuple(zostalo)):
        return None
    if any(
        (wlasne_slowa.rozkaz(x) or (_WSTRZYMAJ.match(x) and not _ZENSKI.match(x)))
        and not _publikuje(x)
        and x not in _NIEGROZNE
        for x in zostalo
    ):
        return None
    return [x for x in zostalo if x not in zgoda_o_czym._PUSTE | _NIEGROZNE and not _publikuje(x) and not _cyfry(x)]


def _publikuje(x: str) -> bool:
    return bool(o_czym._WYSYLA.match(x) or x in {"post", "email", "mail", "message", "puszczaj", "pusc", "dawaj"})


def _cyfry(x: str) -> bool:
    return any(z.isdigit() for z in x)


def _kaze_publikowac(c: list[str]) -> bool:
    """„(nie pytaj mnie,) tylko wrzucaj wpisy o kawie”: ta sama zgoda powiedziana drugi raz."""
    c = c[1:] if c[0] in {"tylko", "just"} else c
    if not c or not _publikuje(c[0]) or not wlasne_slowa.rozkaz(c[0]):
        return False
    return (n := _bez_polecenia(c)) is not None and len(n) <= 1


def _niegrozna(c: list[str]) -> bool:
    pora = zgoda_o_czym._KIEDY - _NIE - {"dopoki"}
    if not all(x in _NIEGROZNE or x in pora or _publikuje(x) or _cyfry(x) for x in c):
        return False
    return any(_publikuje(x) and wlasne_slowa.rozkaz(x) for x in c) or not set(c) & (_ZNAKI | _ZAIMKI)


@lru_cache(maxsize=512)
def _podziel(tekst: str) -> _Podzial:
    s = _ADRES_LUB_KANAL.sub(" ", _ZE.sub(" ", tekst))
    pozwala: list[tuple[str, ...]] = []
    wyliczone: list[str] = []
    niejasne = False
    reszta: list[tuple[str, ...]] = []
    lista, przy_czym, koniec = False, False, 0  # czy poprzednia część to „nie pytaj o…”, więc „i kawę” ją ciągnie
    granice = [(m.start(), m.end()) for m in _CZESCI.finditer(s)] + [(len(s), len(s))]
    miedzy = ""
    for start, dalej in granice:
        c = o_czym.slowa(s[koniec:start])
        if c:
            jedna = [x for x in c if x not in {"o", "about", "na", "tez", "the"}]
            if (o_pytaniu := _samo_pozwolenie(c)) is not None:
                if (
                    set(c) & _GO
                    and reszta
                    and not _znaczy_wyjatek(reszta[-1])
                    and not any(map(_WSTRZYMAJ.match, reszta[-1]))
                ):
                    pozwala.append(reszta.pop())  # „wpis o parkingu przesuń na 9 i publikuj go bez pytania”
                pozwala.append(tuple(c))
                lista, przy_czym = o_pytaniu, o_pytaniu and not _bez_polecenia(_pozwolenie(c)[0])
            elif (
                przy_czym
                and c[0] in _PRZY_CZYM
                and re.fullmatch(r"[\s,]*", miedzy)
                and (any(map(_publikuje, c)) and "to" not in c or c[:2] in (["if", "its"], ["if", "it"]))
                and (n := _bez_polecenia(c[1:])) is not None
                and len(n) <= _ILE_NAZW
            ):
                pozwala.append(tuple(c))
                przy_czym = False
            elif pozwala and _kaze_publikowac(c):
                pozwala.append(tuple(c))
                lista = przy_czym = False
            elif (
                lista
                and _LISTA.fullmatch(miedzy)
                and len(jedna) == 1
                and not _znaczy_wyjatek(tuple(c))
                and _bez_polecenia(jedna) is not None
            ):
                if c[0] in {"o", "about"}:
                    pozwala.append(tuple(c))
                else:
                    wyliczone.append(jedna[0])
            else:
                lista = przy_czym = False
                if not _niegrozna(c):
                    reszta.append(tuple(c))
                    niejasne = niejasne or bool(pozwala) and not _znaczy_wyjatek(tuple(c))
            miedzy = ""
        miedzy += s[start:dalej]
        koniec = dalej
    return _Podzial(tuple(pozwala), tuple(wyliczone), niejasne, tuple(reszta))


def _rdzen(x: str) -> str:
    r = _KONCOWKI.sub("", x)
    return r if len(r) >= 3 else x


def _w_pozwoleniu(fraza: str, p: _Podzial) -> bool:
    slowa = {_rdzen(x) for c in p.pozwala for x in c}
    calosc = " ".join(x for c in p.pozwala for x in c)
    return all(_rdzen(x) in slowa or o_czym.pasuje((x,), calosc) for x in fraza.split())


def _obojetne(x: str) -> bool:
    if x in _ODWRACA:
        return False
    zwykle = x in zgoda_o_czym._PUSTE | _NIEGROZNE | _PRZY_CZYM or _ZWYKLE.match(x) or o_czym._WYSYLKI.match(x)
    return bool(zwykle or _publikuje(x) or _cyfry(x))


def _miejsca(fraza: str, c: list[str]) -> list[tuple[int, int]]:
    """Gdzie w tych słowach stoi rzecz, w dowolnej odmianie."""
    f = fraza.split()
    return [
        (i, i + len(f))
        for i in range(len(c) - len(f) + 1)
        if f and all(_rdzen(x) == _rdzen(y) or o_czym.pasuje((x,), y) for x, y in zip(f, c[i:], strict=False))
    ]


def _stoi_wprost(c: list[str], od: int, do: int) -> bool:
    """Czy pozwolenie mówi właśnie o tej rzeczy: „o wpisy o [parkingu] pod biurem”, a nie „o wpisy minus [umowy]”,
    „niezwiązane z [umowami]” ani “[legal] posts excluded”."""
    przed = c[:od]
    if przed and _PRZYDAWKA.match(przed[-1]):
        przed = przed[:-1]
    if not all(map(_obojetne, przed)):
        return False
    po = [x for x in c[do:] if x not in _RODZAJNIKI]
    gdzie = _PRZYIMKI | _MIEJSCE
    return not set(c[od:do]) & _ODWRACA and all(
        _obojetne(x)
        or x in {"nigdy", "never", "anymore"} | _MIEJSCE
        or (x.endswith("ow") and not _PRZECZY.match(x))
        or (i > 0 and po[i - 1] in gdzie and not _PRZECZY.match(x))
        for i, x in enumerate(po)
    )


def _wprost(czesci: Collection[tuple[str, ...]], frazy: Collection[str]) -> tuple[set[str], bool]:
    """Rzeczy, na które te pozwolenia wprost pozwalają, i czy poza nimi nie ma w nich niczego niejasnego: wtedy także
    „coffee” przy „kawa” to ta sama rzecz, a nie wyjątek."""
    jasne: set[str] = set()
    niejasne: set[str] = set()
    calosc = True
    for czesc in czesci:
        c = (_pozwolenie(list(czesc)) or (list(czesc),))[0]
        if not any(map(_wylacza, c)):  # „nie pytaj o wpisy z imprezy firmowej”: nic tu nie robi wyjątku
            jasne |= {f for f in frazy if _miejsca(f, c)}
            continue
        nieznane = {i for i, x in enumerate(c) if not _obojetne(x)}
        miejsca = [(f, od, do) for f in frazy for od, do in _miejsca(f, c)]
        pewne = [(od, do) for _, od, do in miejsca if _stoi_wprost(c, od, do)]
        for od, do in pewne:
            nieznane -= set(range(od, do)) | ({od - 1} if od and _PRZYDAWKA.match(c[od - 1]) else set())
        for f, od, do in miejsca:
            inaczej = not any(_rdzen(x) == _rdzen(y) for x, y in zip(f.split(), c[od:do], strict=False))
            if (od, do) in pewne or (inaczej and any(a <= od and do <= b for a, b in pewne)):
                jasne.add(f)  # także „parking” przy “car park”, gdy model podał obie nazwy
            else:
                niejasne.add(f)
        if len(nieznane) == 1 and not pewne:
            x = c[next(iter(nieznane))]  # sama nazwa rzeczy, którą model podał inaczej
            if len(x) > 3 and not _PRZECZY.match(x) and not any(_rdzen(y) in x for f in frazy for y in f.split()):
                continue
        calosc = calosc and not nieznane
    return jasne - niejasne, calosc and not niejasne


def _w_czesci(fraza: str, czesci: Collection[tuple[str, ...]]) -> bool:
    """Luźniej niż w pozwoleniu: „cena” przy „cennik” wystarczy, żeby wyjątek został."""
    return any(x[:3] == y[:3] or o_czym.pasuje((x,), y) for x in fraza.split() if len(x) > 2 for c in czesci for y in c)


def bez_pozwolonych(frazy: Collection[str], tekst: str) -> tuple[tuple[str, ...], bool]:
    """Rzeczy z opisu, które naprawdę mogą być wyjątkiem, i czy któraś z nich jest niepewna (warto zapytać od nowa)."""
    frazy = tuple(frazy)
    p = _podziel(str(tekst or ""))
    if not frazy or not p.pozwala:
        return frazy, bool(frazy) and any((x := _pozwolenie(list(c))) and _bez_polecenia(x[0]) for c in p.reszta)
    rzeczy = tuple((x,) for x in p.lista if any(_w_pozwoleniu(f, _Podzial(((x,),), (), False, ())) for f in frazy))
    obce = tuple((x,) for x in p.lista if (x,) not in rzeczy)
    p = _Podzial(p.pozwala + rzeczy, (), p.dalej or bool(obce), p.reszta + obce)
    wprost, calosc = _wprost(p.pozwala, frazy)
    if not p.reszta:  # całe zdanie tylko pozwala, więc także „coffee” przy „kawa” nie jest wyjątkiem
        zostaja_f = () if calosc else tuple(f for f in frazy if f not in wprost)
        return zostaja_f, bool(zostaja_f)
    nazwane = [f for f in frazy if _w_czesci(f, p.wyjatkowe)]
    zostaja: list[str] = []
    zdjete = niepewne = False
    for f in frazy:
        if f in nazwane:
            zostaja.append(f)
        elif f in wprost and nazwane and not p.odsyla and _tylko_zapowiada(f, p):
            zdjete = True  # „gazety na 9:28 i nie pytaj o wpisy o gazetach. …, ale o cennik zawsze pytaj”
        elif f in wprost and not _w_czesci(f, p.reszta):
            # Zdejmujemy, gdy wyjątku nie ma w ogóle albo dotyczy czegoś innego, co sam nazywa.
            if not p.dalej and (not p.wyjatkowe or (nazwane and not p.odsyla)):
                zdjete = True
            else:
                zostaja.append(f)
                niepewne = True
        else:
            zostaja.append(f)
            niepewne = niepewne or _w_czesci(f, p.reszta)
    bez_przydzialu = any(not _w_czesci(f, p.reszta) and not _w_pozwoleniu(f, p) for f in zostaja)
    return tuple(zostaja), niepewne or (bez_przydzialu and (zdjete or not nazwane))


def _tylko_zapowiada(fraza: str, p: _Podzial) -> bool:
    """Czy reszta wypowiedzi poza wyjątkiem nazywa tylko rzeczy, o których mowa w pozwoleniach albo w wyjątku, bez
    żadnej nowej czynności: „gazety na 9:28”, „salę z cennikiem na 9:29”."""
    nazwy = [x for c in (*p.pozwala, *p.wyjatkowe) for x in c]
    znane, rdzenie = " ".join(nazwy), set(map(_rdzen, nazwy))
    obok = [c for c in p.reszta if c not in p.wyjatkowe]
    return all(_obojetne(x) or o_czym.pasuje((x,), znane) or _rdzen(x) in rdzenie for c in obok for x in c) and (
        not p.dalej or bool(obok)
    )


def cytat_pozwala(cytat: str, tekst: str, frazy: Collection[str] = ()) -> bool:
    """Model jako „wyjątek” przepisał samo pozwolenie, a reszta wypowiedzi nie może do niego odsyłać. `frazy`: jak
    nazwał rzecz z tego wyjątku."""
    p = _podziel(str(tekst or ""))
    c = " ".join(o_czym.slowa(cytat))
    czesci = [x for x in p.pozwala if f" {c} " in f" {' '.join(x)} "]
    return bool(c and czesci) and not p.odsyla and _wprost(czesci, [f for f in frazy if f])[1]


def stoi_niejasno(frazy: Collection[str], cytat: str, tekst: str) -> bool:
    """„Publikuj wpisy niedotyczące umów bez pytania”: samo pozwolenie, ale przy rzeczy stoi słowo, którego nie znamy."""
    p, c = _podziel(str(tekst or "")), " ".join(o_czym.slowa(cytat))
    return any(
        _pozwolenie(list(x)) is not None and any(_miejsca(f, list(x)) for f in frazy) and not _wprost([x], frazy)[1]
        for x in (*p.pozwala, *p.reszta)
        if c and f" {c} " in f" {' '.join(x)} "
    )


def nazwane_w_wyjatku(frazy: Collection[str], tekst: str) -> tuple[str, ...]:
    """Rzeczy ze starego opisu, które stoją w samym wyjątku („o cenach zawsze pytaj”): nowa odpowiedź ich nie zdejmie."""
    p = _podziel(str(tekst or ""))
    return tuple(f for f in frazy if _w_czesci(f, p.wyjatkowe))
