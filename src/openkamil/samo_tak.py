"""Samo „tak” jest zgodą tylko na to, o co Kamil przed chwilą zapytał tę osobę, i tylko raz.

„Tak”, „ok”, „jasne”, „zrób to”, „tak, po angielsku” nie mówią, co ma się stać. Dopisane w trakcie pracy albo w odpowiedzi
na inne pytanie nie mogą więc niczego wysłać, zmienić ani usunąć. Liczą się, gdy tuż przed nimi czekała karta z tą samą
treścią i odbiorcą albo Kamil zapytał o nie słowami. Słowa, które same nazywają skutek („tak, wyślij to Ani”), działają
bez tego. Pilnuje tego `narzedzia.zgoda_w_slowach`, jedno miejsce dla wszystkich narzędzi.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING, Any

from openkamil import powtorki, pytania, szkice, wlasne_slowa, zgody
from openkamil.rozmowa import przytoczone
from openkamil.wlasne_slowa import _CZYTANIE, _TAK, _ZAPRZECZENIA, _norm, _rozkaz, _wyrazy

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.szkice import WidokSzkicu

# Zgoda bez nazwy tego, co ma się stać.
_OGOLNE = set(
    "zrob rob zrobcie dzialaj dzialajcie dawaj lec lecimy jedz dalej kontynuuj ruszaj zaczynaj zatwierdz potwierdz "
    "wporzadku do proceed continue start approve confirm".split()
)
_OBOK = wlasne_slowa._PRZY_ODPOWIEDZI | set(
    "no a i to juz teraz masz mam moja moje pelna ze wiec super swietnie sam sama z tym w porzadku jak najbardziej bardzo "
    "great all right perfect good fine sounds you have my permission may can with absolutely definitely".split()
)
# Rozkazy, których nie poznaje `wlasne_slowa`, bo tam rozstrzyga reszta zdania.
_CZYNY = set(
    "ship drop push release launch ping deploy install know idzie leci zadzwon przelej podpisz wywal schick schicke sende senden loesch losche envia envie envialo manda "
    "mandalo envoie envoyez".split()
)
_BEZOKOLICZNIK = re.compile(r"\w{2,}(?:[aeiuy]c|sc)$")  # „możesz wysłać”
_OKOLICZNOSC = set(  # „po angielsku”, „na jutro”, „w Excelu”: odpowiedź na pytanie, a nie polecenie
    "po na w we do za z ze od o przed dzis dzisiaj jutro pojutrze in on at by to for with as today tomorrow".split()
)


_SAM = re.compile(r"\b(?:sam|sama|samodzielnie|bez pytania|nie pytaj|on your own|without asking|don t ask|yourself)\b")
_TEZ = set("tez takze rowniez also too".split())
_PRZY_SAM = set("samodzielnie bez pytania nie pytaj mnie on your own without asking don t ask me yourself".split())


def _nazywa_skutek(wyrazy: Iterable[str]) -> bool:
    return any(
        (_rozkaz(x) or x in _CZYNY or (_BEZOKOLICZNIK.fullmatch(x) and not _CZYTANIE.match(x)))
        and x not in _OGOLNE | _OBOK | _TAK
        for x in wyrazy
    )


def _wlasne(tekst: str) -> list[str]:
    return [x.tekst for x in _wyrazy(tekst)[0] if x.wlasny and x.tekst != "kamil"]


def _gole(wyrazy: list[str]) -> bool:
    if set(wyrazy) <= _TAK | _OGOLNE | _OBOK:
        return True
    # „Excel i PDF”, „niech będzie”: krótkie słowa bez polecenia, czyli odpowiedź na jakieś pytanie.
    return not _nazywa_skutek(wyrazy) and (len(wyrazy) <= 3 or wyrazy[0] in _TAK | _OKOLICZNOSC)


def gole(wiadomosc: str, cytat: str) -> bool:
    """Czy te słowa z wiadomości nie mówią, co ma się stać. „Dopisz to do listy, masz zgodę” mówi: polecenie stoi w tej
    samej linijce. Osobna linijka to osobna wypowiedź (po karcie z pytaniami odpowiedzi stoją nad zleceniem)."""
    if not _gole([x.tekst for x in _wyrazy(cytat, cytat=True)[0]]):
        return False
    linie = [x for x in str(wiadomosc).split("\n") if wlasne_slowa.zgoda(x, cytat)]
    return not any(_nazywa_skutek(_wlasne(x)) for x in linie)


def _dokad(miejsca: Collection[str], wypowiedz: str) -> bool:
    """„Ok, to na #social”: osoba sama wskazuje miejsce, a to jest cała jej wypowiedź. „Tak, na #social” tylko odpowiada
    na pytanie, a „ok, to na #social, ale najpierw pokaż” i „ok, to na #social?” to jeszcze nie zgoda."""
    nazwy = [str(x).rpartition("|")[2].strip("<>#@/ ").casefold() for x in miejsca]
    w = _wlasne(wypowiedz)
    if not nazwy or not all(nazwy) or not w or w[0] not in _TAK:
        return False
    nazwa = rf"(?:<#\w+\|)?#?(?:{'|'.join(re.escape(x) for x in nazwy)})>?"
    m = re.fullmatch(
        r"(?P<tak>[\w\s,]*?)[,\s]\s*(?:to|then|w takim razie|niech będzie)\s+(?:na|do|on|in|to)\s+"
        rf"(?P<gdzie>{nazwa}(?:(?:\s*,\s*|\s+(?:i|oraz|and)\s+)(?:(?:na|do|on|in|to)\s+)?{nazwa})*)[\s.!]*",
        wypowiedz.strip().casefold(),
    )
    if m is None or not {_norm(x) for x in re.findall(r"\w+", m["tak"])} <= _TAK | _OGOLNE | _OBOK:
        return False
    return all(re.search(rf"(?<![\w-]){re.escape(x)}(?![\w-])", m["gdzie"]) for x in nazwy)


def _o_jednej_rzeczy(p: Praca, cytat: str) -> bool:
    """Kamil pytał właśnie o wysłanie albo o coś, co pokazał: odpowiedź dotyczy tej jednej rzeczy, a nie całej pracy."""
    for pytanie, odpowiedz in _rozloz(p)[0]:
        slowa = " ".join(_norm(x) for x in re.findall(r"\w+", pytanie))
        if wlasne_slowa.zgoda(odpowiedz, cytat) and (
            _o_skutku(pytanie, None) or _pokazane(pytanie) or ("?" in pytanie and _O_KARTE.search(slowa))
        ):
            return True
    return False


_TO = set("to ten ta te tego ja go it that this".split())


def tylko_ta_rzecz(p: Praca, cytat: str) -> bool:
    """„Jasne, wyślij to na #social, tylko ten jeden raz” po pytaniu o jedną rzecz: zgoda na nią, a nie na przyszłość.
    „Tak, i wrzucaj tam raport codziennie” oraz „od teraz działaj sam na #social” mówią o czymś więcej."""
    from openkamil.zgoda_prawda import _JEDNORAZOWO

    w = [x.tekst for x in _wyrazy(cytat, cytat=True)[0]]
    if not w or _SAM.search(" ".join(w)) or not (w[0] in _TAK or _TO & set(w)):
        return False
    raz = _JEDNORAZOWO.search(cytat) is not None or bool({"send", "post", "publish", "share"} & set(w))
    return raz and _o_jednej_rzeczy(p, cytat)


def dzialaj_sam(cytat: str, miejsca: Collection[str] = (), p: Praca | None = None) -> bool:
    """„Od teraz działaj sam na #marketing”: zgoda na samodzielną pracę, która mówi, gdzie albo przy czym. Do takiej
    zgody „w folderze biuro też” dokłada nazwane miejsce, a „ok, to na #social” samo je wskazuje, chyba że Kamil pytał
    właśnie o jedną rzecz: wtedy te słowa zgadzają się tylko na nią."""
    w = [x.tekst for x in _wyrazy(cytat, cytat=True)[0]]
    if bool(_SAM.search(" ".join(w))) and not set(w) <= _TAK | _OGOLNE | _OBOK | _PRZY_SAM:
        return True
    if not miejsca or (p is not None and _o_jednej_rzeczy(p, cytat)):
        return False
    cale = [cytat]
    if p is not None:
        cale = [x for t in p.slowa for x in t.split("\n") if wlasne_slowa.zgoda(x, cytat)]
    if _TEZ & set(w) or "as well" in " ".join(w):
        nazwy = [re.split(r"[/\\]", str(x).strip("#/ "))[-1] for x in miejsca]
        if (
            all(nazwy)
            and cale
            and zgody.nazwane_w([(x,) for x in nazwy], cytat)
            and not any(_zastrzega(x) for x in cale)
        ):
            return True
    return any(_dokad(miejsca, x) for x in cale)


def _zastrzega(wypowiedz: str) -> bool:
    from openkamil import tak_na_pytanie

    return "?" in wypowiedz or bool(tak_na_pytanie._WARUNEK.search(wypowiedz))


def _samo(tekst: str) -> bool:
    """Cała wypowiedź to „tak”, bez warunku, poprawki i pytania."""
    w = _wlasne(tekst)
    return bool(w) and set(w) <= _TAK | _OGOLNE | _OBOK and wlasne_slowa.zgoda(tekst, " ".join(w))


_KAZDA = re.compile(r"(?:wszystk|cal[aeyo]|calosc|obie|oba$|obydw|obu$|kazd|all$|both|every|each)")


def nie_mowi_ktora(tekst: str) -> bool:
    """„Tak”, „ok, wyślij”: przy kilku czekających kartach nie wiadomo, o którą chodzi. „Wszystkie”, „ten do Ani” mówi."""
    w = _wlasne(tekst)
    znane = _TAK | _OGOLNE | _OBOK | _SPOSOB
    return bool(w) and not any(_KAZDA.match(x) for x in w) and all(x in znane or _nazywa_skutek([x]) for x in w)


# --- o co Kamil zapytał -----------------------------------------------------------------------------------------------
def z_watku(wpisy: Iterable[Any], osoba: str) -> str | None:
    """Ostatnia wiadomość Kamila w komunikatorze, `wpisy` bez bieżącej. Tylko odpowiedź dla tej osoby, na którą nic
    jeszcze nie napisała: pytanie zadane komuś innemu nie jest pytaniem do niej."""
    w = [x for x in wpisy if not x.usunieta]
    i = next((n for n in range(len(w) - 1, -1, -1) if w[n].od_kamila), None)
    if i is None or any(x.autor == osoba for x in w[i:] if not x.od_kamila):
        return None
    przed = next((x for x in reversed(w[:i]) if not x.od_kamila and x.autor), None)
    return w[i].tekst if przed is not None and przed.autor == osoba else None


def przed_slowami(wpisy: list[Any], osoba: str, slowa: str) -> list[Any]:
    """Wątek sprzed wiadomości, w której osoba napisała `slowa`. Pusty, gdy to nie jest dokładnie jedna jej wiadomość:
    wtedy nie wiadomo, na co odpowiadała."""
    moje = [i for i, x in enumerate(wpisy) if x.autor == osoba and not x.od_kamila and not x.usunieta]
    i = next((i for i in reversed(moje) if slowa and przytoczone.bez(wpisy[i].tekst).strip() == slowa.strip()), None)
    return [] if i is None else wpisy[:i]


def z_rozmowy(wpisy: Iterable[tuple[str, str]]) -> str | None:
    """To samo z rozmowy w aplikacji: (kto, tekst), „kamil” albo człowiek."""
    ostatni = next(reversed(list(wpisy)), None)
    return ostatni[1] if ostatni is not None and ostatni[0] == "kamil" else None


def z_historii(historia: str) -> str | None:
    """To samo z rozmowy zapisanej do pracy, którą po restarcie podnosi kolejka (`dlugie.historia`)."""
    czesci = re.split(r"(?:^|\n)\[(Kamil|Ty)\] ", historia or "")
    return czesci[-1] if len(czesci) > 2 and czesci[-2] == "Kamil" else None


_WYSYLA = re.compile(
    r"(?:wysl|wysyl|przesl|przesyl|wrzuc|opublik|publik|napis|wstaw|zamiesc|umiesc|send|post|publish|share)"
)
_WSTEP_PYTANIA = set(
    "czy mam moge to go ja je ta te wiec no chcesz zebym teraz juz tak tez od razu should shall can may i do you want me "
    "it this now ok gotowe".split()
)
_ALBO = set("czy lub albo or".split())
_W_CUDZYSLOWIE = re.compile(r"„([^”]*)”|“([^”]*)”|«([^»]*)»|\"([^\"]*)\"|```(.*?)```", re.S)
_CYTAT = re.compile(r"(?:^[ \t]*(?:>|&gt;).*(?:\n|\Z))+", re.M)


def _zwykly(tekst: str) -> str:
    """Bez formatowania i z pojedynczymi odstępami; interpunkcja, liczby i wielkość liter zostają."""
    t = re.sub(r"^[ \t]*(?:>|&gt;)", "", str(tekst or ""), flags=re.M)
    return " ".join(re.sub(r"[*_~`]", "", t).split())


def _pyta_o_wysylke(reszta: str) -> bool:
    """Jedno pytanie, i to „wysłać?”. „Poprawić coś przed wysłaniem?” i „wysłać czy poprawić?” to inne pytania."""
    if reszta.count("?") != 1:
        return False
    reszta = re.sub(r":\s*…\s*\?", "?", reszta)  # „Wysłać na #marketing: „treść”?”: cytat stoi w środku pytania
    zdanie = re.split(r"[.!:;\n]", reszta[: reszta.index("?")])[-1]
    w = [_norm(x) for x in re.findall(r"[\w'’]+", zdanie)]
    k = next((n for n, x in enumerate(w) if _WYSYLA.match(x)), None)
    return k is not None and set(w[:k]) <= _WSTEP_PYTANIA and not set(w[k:]) & (_ALBO | _ZAPRZECZENIA)


def _odbiorca(o: str, d: zgody.Dzialanie, tekst: str) -> bool:
    """Czy pytanie nazwało na pewno tego odbiorcę: adres, numer, #kanał albo imię i nazwisko. Samo imię nie wystarcza."""
    from openkamil import zakres, zakres_wpis

    for n in (zakres._cel(o).removeprefix("mail:"), zakres_wpis._nazwa_kanalu(o, d.kto)):
        if n and re.search(rf"(?<![\w.@-]){re.escape(n.casefold())}(?![\w@-]|\.\w)", tekst.casefold()):
            return True
    nazwa = d.tytul.partition("odbiorca: ")[2].split() if len(d.odbiorcy) == 1 else []
    return len(nazwa) > 1 and zgody.nazwane_w([zgody.imiona(x) or (x,) for x in nazwa], tekst)


def _o_to(pytanie: str, d: zgody.Dzialanie) -> bool:
    """Czy w pytaniu stoi ta sama treść i ci sami odbiorcy. Skrócona albo zmieniona treść to już inna rzecz."""
    obcy = set(d.odbiorcy) - zgody.wlasne(d.kto)
    tresc, _, dalej = d.tresc.partition("\n") if d.rodzaj == zgody.MAIL else ("", "", d.tresc)
    if not obcy or not _zwykly(dalej):
        return False
    reszta = _W_CUDZYSLOWIE.sub(" … ", _CYTAT.sub(" … ", pytanie))
    calosc = _zwykly(pytanie)
    return (
        _zwykly(dalej) in _pokazane(pytanie)
        and _pyta_o_wysylke(reszta)
        and all(_zwykly(x) in calosc for x in (tresc, *d.zalaczniki) if x.strip())
        and all(_odbiorca(o, d, reszta) for o in obcy)
    )


_O_KARTE = re.compile(  # „zatwierdzasz?”, „pasuje?”, „może być?”: pytanie o to, co leży na karcie
    r"\b(?:zatwierdz|potwierdz|kart|card|approv|confirm|pasuj|moze (?:tak )?byc|zgadz|zgod|look|sounds|okay\b|ok\b)"
)


def _o_co_innym(p: Praca, karta: WidokSzkicu) -> bool:
    """Kamil skończył innym pytaniem („dodać też wykres?”): „tak” odpowiada na nie, a nie na kartę."""
    odpowiedzi, _ = _rozloz(p)
    if any(_pokazuje_inne(q, karta) for q, o in odpowiedzi if o == odpowiedzi[0][1]):
        return True
    k = _zwykly(p.poprzednia or "")
    if "?" not in k or _zwykly(karta.tytul) in k:
        return False
    w = " ".join(_norm(x) for x in re.findall(r"\w+", " ".join(re.findall(r"[^.!?:;]*\?", k))))
    return not (_O_KARTE.search(w) or any(_WYSYLA.match(x) for x in w.split()))


# --- „tak, wyślij” w odpowiedzi na pytanie ----------------------------------------------------------------------------
_POPRAWIA = re.compile(r"(?:popraw|zmien|zmian|podmien|edyt|edit|updat|chang|fix|replac)")
_SPOSOB = set(  # nie zmieniają, o co chodzi: „tak, wyślij to teraz szybko”
    "szybko szybciutko natychmiast niezwlocznie koniecznie smialo spokojnie dzis dzisiaj jutro zaraz potem taka taki takie "
    "tak ten te ta prosze wersje wersja tresc tekst quickly immediately asap this version text today tomorrow".split()
)


def _rozloz(p: Praca) -> tuple[list[tuple[str, str]], list[str]]:
    """Jedyne miejsce, które wie, co z `p.slowa` jest odpowiedzią na pytanie Kamila: pary (pytanie, co ta osoba na nie
    napisała), od najnowszej, i reszta jej słów, czyli zlecenie i dopiski. Odpowiedź przychodzi z okienka karty, z wątku
    pod kartą albo jako zwykła wiadomość (`p.poprzednia`), w toku, po wznowieniu i po restarcie."""
    from openkamil import pozniejsza_odmowa
    from openkamil.rozmowa import przytoczone

    wynik: list[tuple[str, str]] = []
    karty, zlecenie = pozniejsza_odmowa._z_kart(p.zadanie or "")
    znane = {k for k, _ in karty}
    w_toku = [x for z in reversed(p.karty) for x in pozniejsza_odmowa._z_kart(str(z))[0]]
    po_wznowieniu = bool(znane - {k for k, _ in w_toku})  # ostatnia wiadomość Kamila jest wtedy młodsza niż zlecenie
    karty += [x for x in w_toku if x[0] not in znane]
    for _, lista in karty:
        wynik += [(q, x.tekst) for x in lista for q in x.pytania or (x.pytanie,)]
    reszta = list(p.slowa)
    if karty and reszta:
        surowe = "\n".join(k for k, _ in karty)
        polecenie = {x for t in (zlecenie, *przytoczone.slowa((zlecenie,))) for x in t.split("\n")}
        odpowiedzi = {x for _, o in wynik for x in o.split("\n")}
        blok, zostaje, nieznane = [], [], False
        for t in reszta[0].split("\n"):
            if not t.strip() or t in polecenie:
                zostaje.append(t)
            elif t in odpowiedzi:
                blok.append(t)
            elif re.search(rf"(?:^|→ |„){re.escape(t)}”?$", surowe, re.M):  # odpowiedź w kilku linijkach albo z „→”
                blok.append(t)
                nieznane = True
            elif na := [q for q, o in wynik if wlasne_slowa.ta_odpowiedz(t, (o,)) == o]:
                wynik += [(q, t) for q in na]  # wpisane „tak, popraw to” karta zapisuje jako propozycję „Tak”
            else:
                zostaje.append(t)
        if nieznane:
            na = [q for q, o in wynik if not (_wlasne(o) and _wlasne(o)[0] in wlasne_slowa._NIE)]
            wynik += [(q, "\n".join(blok)) for q in dict.fromkeys(na or [""])]
        reszta[0] = "\n".join(zostaje).strip()
    if p.poprzednia and reszta and reszta[0] and not po_wznowieniu:
        wynik.append((p.poprzednia, reszta[0]))
        reszta[0] = ""
    return wynik, reszta


def _o_skutku(pytanie: str, d: zgody.Dzialanie | None) -> bool:
    """Czy Kamil pytał o zrobienie takiej rzeczy, a nie o język albo format."""
    reszta = _W_CUDZYSLOWIE.sub(" … ", _CYTAT.sub(" … ", pytanie))
    zdania = re.split(r"(?<=[.!?;])(?=\s)|\n", reszta)  # kropka w „raport.pdf” i w adresie nie kończy zdania
    pytajace = [z for z in zdania if "?" in z] or zdania
    w = [_norm(x) for z in pytajace for x in re.findall(r"[\w'’]+", z)]
    poprawka = d is not None and d.narzedzie == "wpis_popraw"
    return any(_WYSYLA.match(x) or (poprawka and _POPRAWIA.match(x)) for x in w)


def _sama_mowi_komu(odpowiedz: str, d: zgody.Dzialanie) -> bool:
    nazwa = re.split(r"odbiorca: |: |grupie |wpis na ", d.tytul)[-1].strip()
    obcy = set(d.odbiorcy) - zgody.wlasne(d.kto)
    return all(_odbiorca(o, d, odpowiedz) for o in obcy) or (
        len(obcy) == 1 and bool(nazwa) and zgody.nazwane_w([zgody.imiona(nazwa)], odpowiedz)
    )


def _osobne_polecenie(odpowiedz: str, cytat: str, pytanie: str, d: zgody.Dzialanie | None) -> bool:
    """„Tak. I zrób drugi wpis o wakacjach i wrzuć na #biuro”: te słowa same mówią, co i dokąd, więc nie są odpowiedzią
    na pytanie. „Tak, wyślij to teraz” niczego nie dodaje. Gdy Kamil pytał o coś innego i niczego nie pokazał („po
    angielsku?”), wystarczy, że osoba sama powie dokąd."""
    slowa_pytania = " ".join(_norm(x) for x in re.findall(r"\w+", pytanie))
    # Nieznane pytanie nigdy nie znaczy „własne polecenie”.
    o_tym = not pytanie.strip() or _o_skutku(pytanie, d) or bool(_pokazane(pytanie) or _O_KARTE.search(slowa_pytania))
    if o_tym and d is not None and not _sama_mowi_komu(odpowiedz, d):
        return False
    skutki = {x.tekst for x in _wyrazy(cytat, cytat=True)[0] if _nazywa_skutek([x.tekst])}
    znane = _TAK | _OGOLNE | _OBOK | _OKOLICZNOSC | _SPOSOB | {_norm(x) for x in re.findall(r"[\w'’]+", pytanie)}
    for czesc in re.split(r"[,.;:!\n]+", odpowiedz):
        w = [_norm(x) for x in re.findall(r"[\w'’]+", re.sub(r"[#@][\w-]+|[\w.+-]+@[\w.-]+", " ", czesc))]
        if not skutki & set(w):
            continue
        pierwszy = next(x for x in w if x in skutki)
        dodane = len({x for x in w if x != pierwszy and x not in znane})
        if dodane > 1 or (not o_tym and (dodane or re.search(r"[#@]\w", czesc))):
            return True
    return False


_COS = set(  # „tak, wyślij tę wiadomość zespołowi”: dalej nie wiadomo, co i dokąd
    "wiadomosc wpis post tekst tresc mail maila mejla meila raport plik wersja wszystkim zespolowi ekipie im jemu jej ludziom "
    "message mail email file report team everyone everybody them all".split()
)
_ADRES = re.compile(r"[#@]\w|<[#@]|https?:")


def _sama_odpowiedz(slowa: str, p: Praca, d: zgody.Dzialanie | None) -> bool:
    """„Tak, wyślij”: odpowiedź, a nie polecenie, bo nie mówi ani co, ani dokąd. Samo „wyślij” jest poleceniem, gdy ta
    osoba w tym zadaniu sama nazwała odbiorcę. „Wyślij to Ani” i „tak, wyślij to na #marketing” mówią dokąd."""
    obcy = set(d.odbiorcy) - zgody.wlasne(d.kto) if d is not None else set()
    if (_sama_mowi_komu(slowa, d) if d is not None and obcy else _ADRES.search(slowa)) or not (w := _wlasne(slowa)):
        return False
    znane = _TAK | _OGOLNE | _OBOK | _OKOLICZNOSC | _SPOSOB | _COS
    dodane = {x for x in w if x not in znane and not _nazywa_skutek([x])}
    if w[0] in _TAK:
        return len(dodane) < 2
    return bool(obcy) and not dodane and d is not None and not any(_sama_mowi_komu(t, d) for t in p.slowa)


_PORA = re.compile(
    r"(?:jutro|pojutrze|potem|pozniej|niedlugo|wkrotce|kiedy|gdy|gdyby|moze$|chyba|raczej|tomorrow|later|soon|when|maybe|perhaps|"
    r"poniedzial|wtor|srod|czwart|piatek|piatk|sobot|niedziel|rano|wieczor|poludni|obiad|obiedzi)"
)
_POCHWALA = re.compile(r"(?:swietn|dobr|fajn|ladn|idealn|pieknie|bomba|nice|love|cool|lovely|excellent)")


def bez_zastrzezen(odpowiedz: str, pytanie: str, d: zgody.Dzialanie, wybrana: bool = False) -> bool:
    """Czy „tak, wyślij” zgadza się na to, co pokazano, takie, jakie jest, tam i teraz. Warunek, poprawka, inny odbiorca,
    pora, wątpliwość i cudze słowa („Ania pisze: tak, wyślij”) znaczą co innego. W części ze skutkiem każde słowo musi
    być znane; obok wolno dopisać zwykłe zdanie, byle nic nie kazało. `wybrana`: gotowa odpowiedź z karty, więc
    jej słowa są Kamila i mogą opisywać rzecz inaczej niż pytanie."""
    from openkamil import tak_na_pytanie

    warunek = tak_na_pytanie._WARUNEK.search(odpowiedz) or re.search(r"\bjak\b(?! naj)", odpowiedz, re.I)
    if "?" in odpowiedz or warunek or tak_na_pytanie._przeczy(odpowiedz):
        return False
    adresy = [x.casefold() for x in re.findall(r"[#@][\w-]+|[\w.+-]+@[\w.-]+\w", odpowiedz)]
    if any(a not in pytanie.casefold() for a in adresy) and not _sama_mowi_komu(odpowiedz, d):
        return False
    nazwa = re.split(r"odbiorca: |: |grupie |wpis na ", d.tytul)[-1].strip()
    slowa_pytania = {_norm(x) for x in re.findall(r"[\w'’]+", pytanie)}
    znane = _TAK | _OGOLNE | _OBOK | _OKOLICZNOSC | _SPOSOB | _COS | slowa_pytania
    znane |= {_norm(x) for x in zgody.imiona(nazwa)} | {"now"}
    pierwsza = True
    for czesc in re.split(r"[,.;:!\n→–—]+", odpowiedz):
        w = [_norm(x) for x in re.findall(r"[\w'’]+", re.sub(r"[#@][\w-]+|[\w.+-]+@[\w.-]+", " ", czesc))]
        if not w:
            continue
        # Skutek to wysłanie albo to, co nazwało pytanie („Usunąć…?” „tak, usuń”). „Dopisz datę” to nowe polecenie.
        skutki = {
            x for x in w if _WYSYLA.match(x) or (_nazywa_skutek([x]) and any(q[:4] == x[:4] for q in slowa_pytania))
        }
        obce = [x for x in w if x not in znane and x not in skutki]
        if any(_PORA.match(x) for x in w) or any(_POPRAWIA.match(x) or wlasne_slowa.rozkaz(x) for x in obce):
            return False
        if wybrana and not any(x.isdigit() for x in obce):
            continue
        if obce and (skutki or (pierwsza and not any(_POCHWALA.match(x) for x in w))):
            return False
        pierwsza = False
    return True


def wypowiedzi(p: Praca, cytat: str) -> list[str]:
    """Wypowiedzi osoby, w których stoją te słowa zgody. Samo „wyślij” nad zleceniem jest całą odpowiedzią na kartę."""
    pasuja = [t for t in p.slowa if wlasne_slowa.zgoda(t, cytat)]
    return pasuja or [o for _, o in _rozloz(p)[0] if wlasne_slowa.zgoda(o, cytat) and not gole(o, cytat)]


def z_pytania(p: Praca, cytat: str, d: zgody.Dzialanie | None) -> list[tuple[str, str]] | None:
    """Pytania Kamila o taką rzecz, na które odpowiadają słowa zgody. None: te słowa to własne polecenie tej osoby.
    Pusto: to odpowiedź, ale Kamil o nic takiego nie pytał. „Tak, wyślij” zgadza się na to, co pokazało pytanie, a nie na
    cokolwiek, co model potem wyśle."""
    pary, reszta = _rozloz(p)
    pary = [(q, o) for q, o in pary if wlasne_slowa.zgoda(o, cytat)]
    zwiazane = [(q, o) for q, o in pary if not _osobne_polecenie(o, cytat, q, d)]
    if {o for _, o in pary} - {o for _, o in zwiazane}:
        return None
    wlasne = []
    for t in reszta:
        if wlasne_slowa.zgoda(t, cytat):  # po restarcie kilka wiadomości stoi w jednej: akapit to osobna wypowiedź
            akapity = [x for x in re.split(r"\n\s*\n", t) if wlasne_slowa.zgoda(x, cytat)] or [t]
            wlasne += [x for x in akapity if not gole(x, cytat)]
    if any(not _sama_odpowiedz(x, p, d) for x in wlasne):
        return None  # to samo stoi w jej zleceniu
    return zwiazane


def gole_albo_z_pytania(p: Praca, wiadomosci: Iterable[str], cytat: str, d: zgody.Dzialanie | None) -> bool:
    """Czy te słowa nabierają znaczenia dopiero przy pytaniu Kamila, więc trzeba sprawdzić, o co pytał."""
    return all(gole(t, cytat) for t in wiadomosci) or z_pytania(p, cytat, d) is not None


def _linie(tekst: str) -> list[str]:
    return [x for x in (_zwykly(y).strip('„”“"«» ') for y in str(tekst or "").split("\n")) if x]


def _pokazane(pytanie: str) -> list[str]:
    """Co stoi w pytaniu w cudzysłowie albo w cytacie."""
    kawalki, reszta = [], pytanie
    for wzor in (_CYTAT, _W_CUDZYSLOWIE):
        for m in wzor.finditer(reszta):
            kawalki.append(_zwykly(next((x for x in m.groups() if x is not None), m[0]) if m.groups() else m[0]))
        reszta = wzor.sub(" … ", reszta)
    return kawalki


def _pyta_o(pytanie: str) -> list[str]:
    """Które z pokazanych treści Kamil chce wysłać: „Poprzednia: „Y” była zła. Wysłać: „X”?” pyta tylko o X. Kilka
    treści, a pytanie nie mówi o której: o żadną."""
    pokazane = _pokazane(pytanie)
    if len(set(pokazane)) < 2:
        return pokazane
    cytaty: list[str] = []

    def schowaj(m: re.Match) -> str:
        cytaty.append(_zwykly(next((x for x in m.groups() if x is not None), "")))
        return f"\x00{len(cytaty) - 1}\x00"

    pyta = [x for x in re.split(r"(?<=[.!?])\s+|\n+", _W_CUDZYSLOWIE.sub(schowaj, pytanie)) if x.rstrip().endswith("?")]
    w_pytaniu = [cytaty[int(n)] for x in pyta for n in re.findall(r"\x00(\d+)\x00", x)]
    if w_pytaniu:
        return w_pytaniu
    return [] if len(set(_do_wyslania(pytanie))) > 1 else pokazane


def _ta_rzecz(pytanie: str, odpowiedz: str, d: zgody.Dzialanie | None) -> bool:
    """Czy pytanie pokazało dokładnie tę treść i załączniki, a ono albo odpowiedź nazwały wszystkich odbiorców."""
    if d is None or _znak(d)[1:] == ((), "", ()):
        return False
    temat, _, tresc = d.tresc.partition("\n") if d.rodzaj == zgody.MAIL else ("", "", d.tresc)
    linie, szukane = _linie(pytanie), _linie(tresc)
    if not szukane:
        return False
    cale = any(linie[i : i + len(szukane)] == szukane for i in range(len(linie) - len(szukane) + 1))
    calosc = _zwykly(pytanie)
    return (
        (_zwykly(tresc) in _pyta_o(pytanie) or (cale and _zwykly(tresc) not in _pokazane(pytanie)))
        and all(_zwykly(x) in calosc for x in (temat, *d.zalaczniki) if x.strip())
        and all(_odbiorca(o, d, f"{pytanie}\n{odpowiedz}") for o in set(d.odbiorcy) - zgody.wlasne(d.kto))
    )


_PO_DWUKROPKU = re.compile(r":\s*(?:„([^”]*)”|“([^”]*)”|\"([^\"]*)\")")  # „Wysłać na #marketing: „X”?”


def _do_wyslania(pytanie: str) -> list[str]:
    return [_zwykly(x) for m in _PO_DWUKROPKU.findall(pytanie) for x in m if x.strip()]


def _pokazuje_inne(pytanie: str, karta: WidokSzkicu) -> bool:
    """Pytanie pokazało treść, a na karcie leży co innego."""
    na_karcie = _zwykly(f"{karta.tytul}\n{karta.podglad}")
    return _o_skutku(pytanie, None) and any(x not in na_karcie for x in _do_wyslania(pytanie))


def inna_tresc(pytanie: str, d: zgody.Dzialanie) -> bool:
    """Pytanie pokazało treść, a wyjść ma co innego."""
    pokazane = _do_wyslania(pytanie)
    tresc = d.tresc.partition("\n")[2] if d.rodzaj == zgody.MAIL else d.tresc
    return bool(pokazane) and _zwykly(tresc) not in pokazane


def _czekala(p: Praca, karta: WidokSzkicu) -> bool:
    from openkamil.narzedzia import _z_tej_rozmowy

    return karta.utworzono < p.start and _z_tej_rozmowy(p, karta)


def na_karte(p: Praca, karta: WidokSzkicu | None) -> bool:
    """Czy „tak” z wiadomości tego zlecenia odpowiada na tę kartę: czekała już w tej rozmowie."""
    return karta is not None and _czekala(p, karta) and not _o_co_innym(p, karta)


_SAMA_TO_ZROBI = {"ja", "mam", "sam", "sama"}


def _niech_idzie(tekst: str) -> bool:
    """„Ok, wyślij”, „tak, możesz to już wysłać”: zgoda na to, co właśnie pokazała karta. Każde inne słowo (odbiorca,
    poprawka, pora, warunek) mówi już o czymś więcej."""
    from openkamil import tak_na_pytanie

    w = _wlasne(tekst)
    wysyla = {x for x in w if _WYSYLA.match(x)}
    if not wysyla or w[0] not in _TAK or _zastrzega(tekst) or tak_na_pytanie._przeczy(tekst):
        return False
    # „Ok, wyślę”, „ok, już wysłałam”, „ok, mam to wysłać sama”, „yes, I can send it”: wysyła ta osoba, a nie Kamil.
    if not all(_rozkaz(x) or (_BEZOKOLICZNIK.fullmatch(x) and "mozesz" in w) for x in wysyla):
        return False
    if _SAMA_TO_ZROBI & set(w) or ("i" in w and {"can", "may", "have"} & set(w)):
        return False
    return set(w) - wysyla <= _TAK | _OGOLNE | _OBOK | {"now"} and wlasne_slowa.zgoda(tekst, " ".join(w))


def czekajaca(p: Praca, nazwa: str, slad: str) -> WidokSzkicu | None:
    """Karta z tą samą treścią, na którą ta osoba właśnie odpisała „tak”: zatwierdza się ona, a nie jej kopia, więc nikt
    jej potem nie kliknie drugi raz."""
    if not p.slowa or not (_samo(p.slowa[0]) or _niech_idzie(p.slowa[0])):
        return None
    te = [s for s in szkice.czekajace(p.zlecajacy) if s.narzedzie == nazwa and _czekala(p, s)]
    return powtorki.taki_sam([s for s in te if powtorki.KLUCZ in s.argumenty], slad)


def _znak(d: zgody.Dzialanie) -> tuple:
    return (d.rodzaj, d.odbiorcy, d.tresc, d.zalaczniki)


def zapytana(p: Praca, d: zgody.Dzialanie | None, karta: WidokSzkicu | None = None, cytat: str | None = None) -> bool:
    """Czy „tak” tej osoby odpowiada na pytanie o dokładnie to działanie i jeszcze niczego takiego nie zrobiło.
    `cytat`: słowa zgody, gdy są w nich „tak, wyślij”, a nie samo „tak”."""
    if d is not None and _znak(d) in p.tak_zuzyte:
        return False
    idzie = d is not None and d.rodzaj not in zgody.ZAWSZE_PYTAJ and _niech_idzie(p.slowa[0] if p.slowa else "")
    if p.slowa and (_samo(p.slowa[0]) or idzie):
        if na_karte(p, karta):
            return True
        if not idzie and d is not None and p.poprzednia is not None and _o_to(p.poprzednia, d):
            return True
    if d is None:
        return False
    nazwane = cytat and not all(gole(t, cytat) for t in wypowiedzi(p, cytat))
    if nazwane and (zwiazane := z_pytania(p, cytat, d)) is not None:
        zwiazane = [(q, o) for q, o in zwiazane if bez_zastrzezen(o, q, d)]
        if not zwiazane:
            return False
        return (karta is not None and _czekala(p, karta) and not _o_co_innym(p, karta)) or any(
            _ta_rzecz(q, o, d) for q, o in zwiazane
        )
    return any(_samo(napisane or o) and _o_to(q, d) for q, o, napisane in pytania.z_karty(p.zadanie or ""))


def zuzyj(p: Praca, d: zgody.Dzialanie | None) -> None:
    if d is not None:
        p.tak_zuzyte.add(_znak(d))


def puste(p: Praca, cytat: str) -> bool:
    """Osoba napisała te słowa jako zgodę, ale nie nazwała nimi skutku (powód dla modelu, czemu jest karta)."""
    pasuja = [t for t in p.slowa if wlasne_slowa.zgoda(t, cytat)]
    return bool(pasuja) and gole_albo_z_pytania(p, pasuja, cytat, None)


_ZASTAP = re.compile(r"(?:zastap|zastep|podmien|nadpis|replac|overwrit)\w*")
_WGRAJ = re.compile(r"(?:wgra|wczyta|zaktualiz|updat|upload|load)\w*")
_O_WERSJI = re.compile(  # „zastąp starą wersję tą z pliku” nie dodaje niczego do „zastąp ją”
    r"(?:star|now|obecn|poprzedni|wersj|procedur|plik|paczk)\w{0,3}|nia|the|old|new|current|existing|one|version|procedure|file"
)


def _kaze_zastapic(odpowiedz: str, nazwa: str, *, wgraj: bool = False) -> bool:
    """„Tak, zastąp ją”: cała wypowiedź każe zastąpić tę procedurę. „Zapisz pod inną nazwą”, „zastąp urlopy”, „zastąp ją
    jutro” i „zastąp ją. Nie, czekaj” mówią coś jeszcze, więc zgodą nie są. `wgraj`: „wgraj ją” znaczy tu to samo."""
    w = _wlasne(odpowiedz)
    czyny = {x for x in w if _ZASTAP.fullmatch(x) or (wgraj and _WGRAJ.fullmatch(x))}
    znane = _TAK | _OGOLNE | _OBOK | _TO | czyny | {_norm(x) for x in re.findall(r"\w+", nazwa)}
    return (
        bool(czyny)
        and all(x in znane or _O_WERSJI.fullmatch(x) for x in w)
        and not _zastrzega(odpowiedz)
        and wlasne_slowa.zgoda(odpowiedz, " ".join(w))
    )


def zapytana_o_zmiane(p: Praca, nazwa: str, inne: Iterable[str] = ()) -> bool:
    """To samo dla zmiany, która nie ma karty (nowa wersja procedury). Samo „tak” liczy się, gdy Kamil zapytał, nazywając
    ją. „Tak, zastąp ją” samo mówi, co ma się stać, więc brzmienie pytania nie ma znaczenia, byle nie dotyczyło którejś z
    `inne`."""

    def nazywa(pytanie: str, n: str) -> bool:
        return bool(re.search(rf"(?<!\w){re.escape(_zwykly(n).casefold())}(?!\w)", _zwykly(pytanie).casefold()))

    k = p.poprzednia
    if k is not None and p.slowa and k.count("?") == 1 and _zwykly(nazwa).casefold() in _zwykly(k).casefold():
        albo = _ALBO & {_norm(x) for x in re.findall(r"\w+", k)}
        if _samo(p.slowa[0]) or _kaze_zastapic(p.slowa[0], nazwa, wgraj=not albo):
            return True
    obce = [n for n in inne if n != nazwa]
    pary, reszta = _rozloz(p)
    return any(
        _kaze_zastapic(o, nazwa) and (nazywa(q, nazwa) or not any(nazywa(q, n) for n in obce))
        for q, o in (*pary, *(("", x) for x in reszta))
    )


DLA_MODELU = (
    " Te słowa nie mówią, co ma się stać, a ta osoba nie była pytana o dokładnie tę treść i tego odbiorcę, więc nie są "
    "zgodą na to. Karta jest już gotowa i wystarczy na niej jedno kliknięcie: nie pytaj o to drugi raz, rób dalej resztę "
    "zadania. Jeśli ta osoba wcześniej sama wprost kazała zrobić właśnie to, wywołaj narzędzie jeszcze raz z tymi samymi "
    "danymi i tamtymi jej słowami: pójdzie od razu, bez karty."
)
