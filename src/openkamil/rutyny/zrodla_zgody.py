"""Na jakie prywatne źródła zgadzają się słowa, którymi osoba założyła stałe zadanie.

Pliki, programy, skrypty, bazy i strony potrzebne do zadania obejmuje już zgoda na miejsce i rodzaj wpisu: kto kazał
wrzucać raport na kanał, ten wie, że Kamil go z czegoś zrobi. Osobno liczą się źródła osobiste (`osobiste`): poczta,
kalendarz, kontakty, prywatne notatki i inne rozmowy. Gdy zadanie czytało cudzą treść, pyta o każde prywatne źródło,
którego osoba nie nazwała (`obca_tresc`).

„Co rano wrzuć tu, ile mam nowych maili” obejmuje pocztę, ale nie notatki ani prywatną rozmowę. Źródło, którego osoba
nie nazwała, za pierwszym razem pokazuje karta, a „dalej bez pytania” zapisuje je w zgodzie (`zrodlo:<nazwa>` w
`zgody.Zgoda.klasy`). Działa tak samo dla każdej drogi, którą treść wychodzi: wpisu z wyniku zadania i każdego narzędzia
wysyłki. W razie wątpliwości źródło liczy się jako nienazwane: to jedno pytanie więcej, a nie cudza tajemnica na kanale.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Collection
from functools import cache

from openkamil import sciezki, wlasne_slowa, zgody
from openkamil.rutyny import obca_tresc
from openkamil.rutyny.pochodzenie import APLIKACJA, INNE, KOMPUTER, NAZWY, PRZERWA, ROZMOWA, bez_miejsca, rodzaj

log = logging.getLogger(__name__)

PRZEDROSTEK = zgody.ZRODLO  # „zrodlo:poczta” obok klas treści w zapisanej zgodzie
PRYWATNE = frozenset(
    {"poczta", KOMPUTER, "kalendarz", "kontakty", "wiedza", "prywatne", "odpowiedzi", "baza", ROZMOWA, APLIKACJA, INNE}
)

OSOBISTE = PRYWATNE - {KOMPUTER, "baza", APLIKACJA}
# Aplikacje, w których leży cudza albo prywatna korespondencja, kalendarz, kontakty lub notatki. Reszta to narzędzia pracy.
_APLIKACJE_OSOBISTE = re.compile(
    r"mail|outlook|inbox|imap|calendar|kalendarz|contacts|kontakty|people|slack|teams|telegram|discord|whatsapp|messenger|"
    r"signal|imessage|sms|chat|obsidian|evernote|onenote|notes|notatki|keep|bear|workspace|m?365|graph"
)

# Rdzenie słów po `wlasne_slowa._norm` (małe litery, bez polskich znaków).
_RDZENIE = {
    "poczta": re.compile(r"(?:mail|mejl|poczt|skrzyn|inbox|gmail|outlook|korespondenc)"),
    "komputer": re.compile(
        r"(?:folder|katalog|dysk|pulpit|komputer|laptop|desktop|computer|disk|drive|download|pobran)"
    ),
    "kalendarz": re.compile(r"(?:kalendarz|calendar|terminarz|spotkan|spotkac|meeting|appointment)"),
    "kontakty": re.compile(r"(?:kontakt(?:y|ow|ach|ami)$|contacts$)"),
    "wiedza": re.compile(r"(?:notat|notes|obsidian|wiedz[aye]$|wiki|knowledge|vault|zapisk)"),
    "prywatne": re.compile(r"(?:notat|notes|zapisk|pamiec|memory|memories)"),
    "odpowiedzi": re.compile(r"(?:odpowiedz|ankiet|statusy$|statusow$|answers$|repl(?:y|ies)$|responses$|survey)"),
    "baza": re.compile(r"(?:baz[aeyo]?$|bazie$|bazach$|sql|database|db$|postgres|mysql)"),
}
# Plik bywa źródłem („z arkusza”) albo wynikiem („zrób z tego excela”), więc liczy się dopiero ze wskazaniem, że skądś.
_PLIK = re.compile(
    r"(?:plik|arkusz|excel|xls|csv|dokument|pdf|word|docx|file|document|spreadsheet|sheet|program|aplikacj)"
)
_SPOTKANIE = re.compile(r"(?:spotka|meeting|appointment)")
_DYSKI = frozenset({"docs", "drive", "dropbox", "onedrive", "sharepoint"})
_KONCOWKA = (
    r"\.(?:xls[xm]?|csv|pdf|docx?|txt|md|pptx?|ods|odt|rtf|json|xml|html?|pages|numbers|key|jpe?g|png|heic|zip|eml)"
    r"\b(?!/)"
)


@cache
def _wzory_sciezek(windows: bool) -> tuple[re.Pattern, re.Pattern, re.Pattern]:
    """Plik ze ścieżką, w której nazwa ma spację; każdy inny plik; sam folder. Na Windowsie ścieżka zaczyna się też od
    dysku („C:/Users/…”) albo serwera („//firma/dokumenty”), a tekst ma już same „/” (`sciezki.ukosniki`)."""
    poczatek = r"(?:~|[A-Za-z]:|//?[\w.-]+)" if windows else r"(?:~|/[\w.-]+)"
    # Folder w ścieżce może mieć spację w środku: „~/Moje dokumenty/”.
    foldery = rf"(?:(?<=[\s(„\"'])|^){poczatek}/(?:[^\s/,;~](?:[^/\n,;~]*[^\s/,;~])?/)*"
    # „~/Dokumenty/Lista klientów.xlsx”, ale nie „~/Faktury i zapisz do raport.xlsx”.
    ze_spacja = (
        rf"{foldery}[^\s/,;~](?:(?!\s(?:i|oraz|a|and|or|lub|albo|do|to|into|na|on|w|we|in|jako|as|potem|then)\s)"
        rf"[^/\n,;~])*?{_KONCOWKA}"
    )
    return (
        re.compile(ze_spacja, re.I),
        re.compile(rf"(?:{foldery}[^\s,;/]*?)?[\w-]+{_KONCOWKA}", re.I),
        re.compile(rf"(?:(?<=\s)|^){poczatek}/[^\s,;]+"),
    )


_ZNAK_PLIKU = "plikosoby"  # w miejscu nazwy pliku podanej przez osobę: „plikosoby0”, „plikosoby1”
# „z listy klienci.xlsx”
_ZESTAW = re.compile(r"(?:list|tabel|zestawien|spis|wykaz|rejestr|baz|zalacznik|table|attachment)")
_WYNIKOWE = set("do into to onto jako as".split())  # „dopisz do raport.xlsx”, „zapisz jako raport.pdf”
_ZAIMKI = set("tego tej tych nich niego niej tym this that these it them".split())  # „zrób z tego raport.xlsx”
_LACZNIKI = set("i oraz a and or lub albo z ze od from do to into w we in na on jako as".split())
_OPIS = set("o nazwie nazwa nazywa sie pod named called name".split())  # „z pliku o nazwie klienci.xlsx”
_ADRES = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LINK = re.compile(r"<?https?://([^\s/|>]+)[^\s|>]*(?:\|([^>]*))?>?", re.I)
_KANAL_SLACK = re.compile(r"<#([A-Z0-9]+)(?:\|([^>]*))?>")

_ZRODLOWE = set("z ze od from of wedlug wg podstawie about o".split())  # „z arkusza”, „na podstawie pliku”
_W_SRODKU = set("w we in inside within".split())
_DO = set("do into to onto".split())
_NA = set("na on".split())
_DROGA = set("na to by via per przez through as jako".split())
_DO_ADRESATA = re.compile(  # „na maila”, „na skrzynkę”; „na poczcie” i „na maile” to już źródło
    r"(?:e?mail|e?maila|mejla|poczte|skrzynke|inbox|mailbox|gmaila?|outlooka?|dysk|pulpit|komputer|desktop|kalendarz|calendar)$"
)
_MOJE = set("moj moja moje moj moim mojej moich mojego swoj swoja swoje my the a an our nasz nasza nasze your this ten te ta tej "
            "tym tego sluzbowy sluzbowa sluzbowe sluzbowej firmowy firmowa firmowe firmowej prywatny prywatna prywatne "
            "prywatnej kanal kanale kanalu kanaly channel nowy nowa nowe jeden krotki krotka krotkie".split())  # fmt: skip
_KOMU = set("mi mu jej im nam me him her them us tu tutaj here".split())
_PATRZY = re.compile(
    r"(?:zajrz|zaglad|wejd|wchodz|spojrz|patrz|zerk|look|check|read|open|otworz|przejrz|przegl|sprawdz|zbierz|zbieraj|pobierz"
    r"|wez|bierz|wyciag|gather|collect|fetch|pull|take|get|find)"
)
_UZYWA = re.compile(r"(?:uzyw|uzyj|korzyst|skorzyst|rusza|rusz|dotyk|use$|using$|touch)")
_TWORZY = re.compile(
    r"(?:zrob|rob|przygotuj|przygotow|stworz|tworz|utworz|wygeneruj|generuj|napisz|pisz|wyslij|wysylaj|przeslij|przesylaj|"
    r"podeslij|podsylaj|wrzuc|dodaj|dodawaj|zapis|wpis|dopis|make|create|generate|write|send|forward|post|save|add|put|prepare|"
    r"build|draft|note$)"
)
_ZAPISUJE = re.compile(r"(?:dodaj|dodawaj|zapis|wpis|dopis|save|add$|put$)")
_PYTAJNE = set("co ile czego ktore jakie czy what how which".split())  # „wrzuć, co mam w notatkach”: źródło
_WYSYLA = re.compile(r"(?:napisz|pisz|wyslij|wysylaj|przeslij|przesylaj|podeslij|podsylaj|write|send|forward)")
_ODDAJE = re.compile(  # „wysyłaj klientom cennik.pdf”: plik już jest; „zrób raport.pdf”: dopiero powstanie
    r"(?:wyslij|wysylaj|przeslij|przesylaj|podeslij|podsylaj|wrzuc|dolacz|zalacz|send|forward|post$|attach|share)"
)
_ZBIOR = re.compile(r"(?:wszystk|inn|moj|moich|moim|prywatn|nasz|swoi|kazd|all$|my$|other|private|our$|every|direct)")
_ROZMOWY = re.compile(r"(?:rozmow|rozmaw|wiadomosc|kanal|czat|channel|conversation|message|chat|dm|dms)")
_KOMUNIKATOR = re.compile(r"(?:slack|teams|telegram|discord)")
_OGOLNE = {"google", "microsoft", "ms", "mcp", "server", "api", "app", "com", "pl", "io", "the"}

_ZDANIA = re.compile(r"[.!?;\n]+")
_CZESCI = re.compile(r"[,:()–—]|\s-\s")
_WYRAZ = re.compile(r"[\w'’#-]+")
_PRZECZY_DO_KONCA = set("nigdy ani never nor".split())
_PO_NIE = {
    "z",
    "ze",
    "w",
    "we",
    "do",
    "na",
    "od",
    "from",
    "in",
    "to",
    "chce",
    "wolno",
    "powinienes",
    "moze",
    "mozesz",
    "trzeba",
}
_PO_NOT = {
    "have",
    "has",
    "get",
    "got",
    "know",
    "receive",
    "received",
    "forget",
    "wait",
    "ask",
    "hesitate",
    "yet",
    "been",
}
_BEZ = set("bez oprocz poza procz pomijajac without except excluding besides ignore ignoruj pomin pomijaj".split())


def _tokeny(czesc: str) -> list[str]:
    return [w for m in _WYRAZ.finditer(czesc) if (w := wlasne_slowa._norm(m.group()).strip("-"))]


def _czasownik(w: str) -> bool:
    return wlasne_slowa._rozkaz(w) or bool(wlasne_slowa._CZYTANIE.match(w) or _TWORZY.match(w) or _PATRZY.match(w))


def _przeczace(t: list[str], z_poprzedniej: bool) -> set[int]:
    """Miejsca w części zdania, które osoba wyłącza: „nie zaglądaj do poczty”, „bez notatek”, „don't use my files”."""
    wynik: set[int] = set()
    dalej = z_poprzedniej and not any(_czasownik(w) for w in t)
    for i, w in enumerate(t):
        if w in wlasne_slowa._PRZECIWNE:
            dalej = False
            continue
        nast = next((x for x in t[i + 1 :] if x not in wlasne_slowa._WTRACENIA or x in _PO_NIE), "")
        if w == "nie":
            zakaz = _czasownik(nast) or nast in _PO_NIE or nast.endswith("c")
            dalej = dalej or (zakaz and nast not in wlasne_slowa._NIE_ZAKAZ)
        elif w in ("dont", "not", "cannot", "cant"):
            po_czasie = i > 0 and t[i - 1] in {"have", "has", "had", "did", "was", "were", "is", "are"}
            dalej = dalej or not (nast in _PO_NOT or po_czasie)
        elif w in _PRZECZY_DO_KONCA:
            dalej = True
        elif w in _BEZ and nast not in wlasne_slowa._NIE_ZAKAZ and not nast.startswith(("pyta", "kart", "zgod", "ask")):
            wynik |= set(range(i, i + 4))
        if dalej:
            wynik.add(i)
    return wynik


def _przyimek(t: list[str], i: int) -> tuple[str, int]:
    """Przyimek przed słowem, z pominięciem „mój”, „ten”, „służbowy”: („na”, jego miejsce)."""
    j = i - 1
    while j >= 0 and t[j] in _MOJE:
        j -= 1
    return (t[j], j) if j >= 0 else ("", -1)


def _dokad(t: list[str], i: int) -> bool:
    """Słowo mówi, dokąd albo czym wysłać, a nie skąd wziąć treść: „na maila”, „mailem”, „do notatek”, „wyślij maila”."""
    w, nast = t[i], t[i + 1] if i + 1 < len(t) else ""
    if nast in {"od", "from"}:
        return False
    if any(_PATRZY.match(x) for x in t[max(0, i - 4) : i]):
        return False
    if w in {"mailem", "mailowo", "mejlem", "emailem"} or (
        w in {"mail", "email"} and nast in _KOMU - {"tu", "tutaj", "here"}
    ):
        return True
    przed, j = _przyimek(t, i)
    if (przed in _DROGA and _DO_ADRESATA.match(w)) or przed in {"by", "via", "per"} or przed in _DO:
        return True
    if przed in _W_SRODKU | _NA:
        znane = przed in _W_SRODKU or bool(_rodzaje_wyrazu(w, nast))
        przedtem = t[max(0, j - 4) : max(j, 0)]
        return not _PYTAJNE & set(przedtem) and any((_ZAPISUJE if znane else _TWORZY).match(x) for x in przedtem)
    tutaj = False
    while j >= 0 and t[j] in _KOMU | _MOJE:
        tutaj = tutaj or t[j] in {"tu", "tutaj", "here"}
        j -= 1
    if j < 0:
        return False
    if any(_RDZENIE[k].match(w) for k in ("poczta", "odpowiedzi")):
        # „prześlij tu maile” to treść ze skrzynki, „wyślij Oli maila” to droga
        return nast not in {"z", "ze"} and not tutaj and bool(_WYSYLA.match(t[j]))
    return bool(_TWORZY.match(t[j]))


def _rola_pliku(t: list[str], i: int) -> bool | None:
    """Plik nazwany przez osobę: True, gdy z niego ma być treść („z listy klienci.xlsx”), False, gdy dopiero ma powstać
    („zapisz to w raport.xlsx”). None: zdanie tego nie mówi."""
    czyn = next((w for w in reversed(t[:i]) if _czasownik(w) or _ODDAJE.match(w)), "")
    tworzy = bool(_TWORZY.match(czyn)) and not _ODDAJE.match(czyn)
    bierze = bool(_PATRZY.match(czyn) or wlasne_slowa._CZYTANIE.match(czyn))
    j, zestaw = i - 1, False
    while j >= 0 and i - j <= 5:
        w = t[j]
        if w in _WYNIKOWE and (zestaw or j == i - 1):
            return False
        if w in _ZRODLOWE and (zestaw or j == i - 1):
            return True
        if w in _W_SRODKU | _NA and (zestaw or j == i - 1):
            return False if tworzy else True if bierze or not czyn else None
        if w in _ZAIMKI and not zestaw:
            break
        if not (_PLIK.match(w) or _ZESTAW.match(w)):
            if w not in _MOJE and (_czasownik(w) or j < i - 2):
                break
        else:
            zestaw = True
        j -= 1
    if tworzy:
        return False
    return True if bierze or _ODDAJE.match(czyn) else None


def _o_tym_pliku(t: list[str], i: int) -> bool:
    """Słowo tylko opisuje plik nazwany obok: „z arkusza klienci.xlsx”, „klienci.xlsx na pulpicie”. Nie mówi wtedy o
    żadnym innym pliku."""
    if _PLIK.match(t[i]) or _ZESTAW.match(t[i]):
        obce = 0
        for w in t[i + 1 : i + 6]:
            if w.startswith(_ZNAK_PLIKU):
                return True
            if w in _MOJE | _OPIS or _PLIK.match(w) or _ZESTAW.match(w):
                continue
            obce += 1  # „z arkusza sprzedaży sprzedaz.xlsx”
            if obce > 1 or w in _LACZNIKI or _czasownik(w) or _ODDAJE.match(w):
                return False
        return False
    if not _RDZENIE[KOMPUTER].match(t[i]):
        return False
    for j in range(i - 1, max(-1, i - 8), -1):
        if t[j].startswith(_ZNAK_PLIKU):
            return True
        miejsce = _RDZENIE[KOMPUTER].match(t[j]) or (_RDZENIE[KOMPUTER].match(t[j - 1]) and t[j] not in _LACZNIKI)
        if not (miejsce or t[j] in _MOJE | _ZRODLOWE | _W_SRODKU | _NA):
            return False
    return False


def _nazwa_w_tekscie(nazwa: str, tekst: str) -> bool:
    """Czy w wysyłanym tekście (po `_norm`) jest nazwa pliku z dysku. Jedno zwykłe słowo („faktury”) to nie dowód."""
    nazwa = _wyrazy(nazwa)
    rdzen, kropka, _ = nazwa.rpartition(".")
    rdzen = rdzen if kropka else nazwa
    szukane = {nazwa} if kropka else set()
    if len(rdzen) >= 8 and re.search(r"[\s_\d-]", rdzen):
        szukane.add(rdzen)
    return any(re.search(rf"(?<!\w){re.escape(x)}(?!\w)", tekst) for x in szukane if x in tekst)


def _wyrazy(tekst: str) -> str:
    return " ".join(wlasne_slowa._norm(tekst).split())


def _ta_sama_sciezka(a: str, b: str) -> bool:
    x, y = (unicodedata.normalize("NFC", sciezki.prawdziwa(s)).casefold() for s in (a, b))
    return x == y


def _rodzaje_wyrazu(w: str, nast: str) -> set[str]:
    znalezione = {k for k, wzor in _RDZENIE.items() if wzor.match(w)}
    if "baza" in znalezione and nast.startswith("wiedz"):
        znalezione.discard("baza")
    return znalezione


def _pasuje(rdzen: str, w: str) -> bool:
    return w.lstrip("#").startswith(rdzen[:-1] if len(rdzen) > 4 else rdzen) if len(rdzen) > 2 else w == rdzen


def osobiste(zrodlo: str) -> bool:
    """Źródło, o które Kamil pyta, gdy osoba go nie nazwała. Reszta to zwykła droga do wyniku zadania."""
    r = rodzaj(zrodlo)
    if r == APLIKACJA:
        return ":" not in zrodlo or bool(_APLIKACJE_OSOBISTE.search(wlasne_slowa._norm(zrodlo.partition(":")[2])))
    return r in OSOBISTE


class Nazwane:
    """Źródła, które padły we własnych słowach osoby."""

    def __init__(self, slowa: str, kto: str | None = None, *, mail: bool = False) -> None:
        """`mail`: chodzi o wysłanie maila, więc „odpisuj na maile” i „wyślij maila” też wskazują pocztę."""
        self.rodzaje: set[str] = set()
        self.wylaczone: set[str] = set()  # „nie bierz nic z komputera”, „don't use my files”
        self._wyrazy: set[str] = set()  # nazwy kanałów i aplikacji wskazane jako źródło
        self._pliki: set[str] = set()  # pliki, o których mówiła, poza tymi, które dopiero mają powstać
        slowa = wlasne_slowa.wlasne(slowa)
        self._tekst = _wyrazy(slowa)
        for wersja in _wersje(slowa, kto):
            self._czytaj(wersja, mail)

    def _czytaj(self, tekst: str, mail: bool) -> None:
        for m in _LINK.finditer(tekst):  # osoba sama podała adres: „notion.so/…”
            self._wyrazy |= {x for x in wlasne_slowa._norm(m.group(1)).split(".") if x}
        tekst = _LINK.sub(lambda m: f" {m.group(2) or ''} ", tekst)
        tekst = _ADRES.sub(" ", tekst)
        podane: list[str] = []

        def znak(m: re.Match) -> str:
            podane.append(m.group())
            return f" {_ZNAK_PLIKU}{len(podane) - 1} "

        def ze_spacja(m: re.Match) -> str:
            nazwa = m.group().rsplit("/", 1)[1]
            return m.group() if any(_czasownik(w) or _ODDAJE.match(w) for w in _tokeny(nazwa)) else znak(m)

        plik_ze_spacja, plik, folder = _wzory_sciezek(sciezki.windows())
        tekst = plik_ze_spacja.sub(ze_spacja, sciezki.ukosniki(tekst))
        tekst = plik.sub(znak, tekst)
        tekst = folder.sub(" folderze ", tekst)
        tekst = re.sub(r"\be-mail", "mail", tekst, flags=re.I)
        for zdanie in _ZDANIA.split(tekst):
            zakaz = False
            for czesc in _CZESCI.split(zdanie):
                if not (t := _tokeny(czesc)):
                    continue
                poza = _przeczace(t, zakaz)
                zakaz = len(t) - 1 in poza
                self._z_czesci(t, poza, mail, podane)

    def _z_czesci(self, t: list[str], poza: set[int], mail: bool, podane: list[str]) -> None:
        poza = poza | {j for i in poza if self._zakaz(t, i) for j in range(max(0, i - 4), i - 1)}  # „maili nie czytaj”
        for i, w in enumerate(t):
            if i in poza:
                self._wylacz(t, i)
                continue
            if w.startswith(_ZNAK_PLIKU):
                if _rola_pliku(t, i) is not False:  # ten plik, a nie cały komputer
                    self._pliki.add(podane[int(w.removeprefix(_ZNAK_PLIKU))])
                continue
            nast = t[i + 1] if i + 1 < len(t) else ""
            rodzaje = _rodzaje_wyrazu(w.removeprefix("e") if w.startswith("email") else w, nast)
            if mail and "poczta" in rodzaje:
                self.rodzaje.add("poczta")
            if _dokad(t, i) or _o_tym_pliku(t, i):
                continue
            przed, _ = _przyimek(t, i)
            if _SPOTKANIE.match(w) and przed in _ZRODLOWE:
                rodzaje.discard("kalendarz")  # „notatka ze spotkania” nie mówi o kalendarzu
            self._wyrazy.add(w)
            self.rodzaje |= rodzaje
            patrzy = any(_PATRZY.match(x) or wlasne_slowa._CZYTANIE.match(x) for x in t[max(0, i - 3) : i])
            if _PLIK.match(w) and (przed in _ZRODLOWE | _W_SRODKU or patrzy):
                self.rodzaje.add("komputer")
            if _ROZMOWY.match(w) and any(_ZBIOR.match(x) for x in t[max(0, i - 2) : i + 2]):
                self.rodzaje.add(ROZMOWA)
            if _KOMUNIKATOR.match(w) and (przed in _ZRODLOWE or patrzy or przed in _NA):
                self.rodzaje.add(ROZMOWA)

    @staticmethod
    def _bierze(w: str) -> bool:
        return bool(_PATRZY.match(w) or _UZYWA.match(w) or wlasne_slowa._CZYTANIE.match(w))

    def _zakaz(self, t: list[str], i: int) -> bool:
        """„(tego) nie czytaj” na końcu zdania: zakaz stoi za rzeczą, której dotyczy."""
        return i == len(t) - 1 and i > 1 and t[i - 1] == "nie" and self._bierze(t[i]) and t[i].endswith("j")

    def _wylacz(self, t: list[str], i: int) -> None:
        """Zakaz brania treści. „Bez plików” i „nie zapisuj na pulpicie” mówią o wyniku, a nie o źródle."""
        bierze = _przyimek(t, i)[0] in _ZRODLOWE
        if bierze or any(self._bierze(x) for x in t[max(0, i - 4) : i + 4]):
            self.wylaczone |= _rodzaje_wyrazu(t[i], "") | ({KOMPUTER} if _PLIK.match(t[i]) else set())

    def zabrania(self, zrodlo: str) -> bool:
        r = KOMPUTER if rodzaj(zrodlo) == NAZWY else rodzaj(zrodlo)
        return r in self.wylaczone and not self.obejmuje(zrodlo)

    def obejmuje(self, zrodlo: str) -> bool:
        r = rodzaj(zrodlo)
        nazwa = zrodlo.split(":", 1)[1] if ":" in zrodlo else ""
        if r in self.rodzaje:
            return True
        if r == KOMPUTER:
            return bool(nazwa) and any(self._ten_plik(x, nazwa) for x in self._pliki)
        if r == ROZMOWA:
            return bool(nazwa) and wlasne_slowa._norm(nazwa) in {w.lstrip("#") for w in self._wyrazy}
        if r != APLIKACJA:
            return False
        czesci = [x for x in re.split(r"[\W_]+", wlasne_slowa._norm(nazwa)) if x]
        wazne = [x for x in czesci if x not in _OGOLNE] or czesci
        if any(_pasuje(x, w) for x in wazne for w in self._wyrazy):
            return True
        # „gmail” to poczta, „google_calendar” to kalendarz: osoba nazywa rzecz, nie aplikację.
        wlasciwe = {k for x in wazne for k in _rodzaje_wyrazu(x, "")}
        if any(_KOMUNIKATOR.match(x) for x in wazne):
            wlasciwe.add(ROZMOWA)
        if any(_PLIK.match(x) or x in _DYSKI for x in wazne):
            wlasciwe.add("komputer")  # „z tego arkusza”: arkusz może leżeć na komputerze albo w Google
        return bool(wlasciwe & self.rodzaje)

    def szuka_pliku(self) -> bool:
        """Osoba nazwała plik, więc lista i szukanie na dysku to tylko droga do niego."""
        return bool(self._pliki)

    def zna_nazwe(self, nazwa: str) -> bool:
        return _wyrazy(nazwa) in self._tekst or any(self._ten_plik(x, nazwa) for x in self._pliki)

    def _ten_plik(self, podany: str, wziety: str) -> bool:
        """`wziety`: pełna ścieżka przeczytanego pliku albo sama jego nazwa."""
        if sciezki.z_folderem(podany):
            return _ta_sama_sciezka(podany, wziety)
        podany, nazwa = _wyrazy(podany), _wyrazy(sciezki.nazwa(wziety))
        if nazwa in (podany, podany.rsplit(".", 1)[0]):
            return True
        return nazwa.endswith(f" {podany}") and nazwa in self._tekst  # „Lista klientów.xlsx”: nazwa ze spacją


_ZAMIAST = re.compile(r"\b(?:zamiast|tylko|wyłącznie|już|instead|only|just|anymore|no longer|stop)\b", re.I)


def zaweza(slowa: str) -> bool:
    """Osoba zmienia, skąd ma być treść: „już bez maili”, „tylko z kalendarza”. Wtedy wcześniejsze słowa nie dokładają
    źródeł. „Przestaw na 10, bez pytania” niczego nie zawęża."""
    if _ZAMIAST.search(slowa):
        return True
    przeczy = wlasne_slowa._ZAPRZECZENIA | wlasne_slowa._BEZ
    bez = re.sub(
        r"[\w'’]+", lambda m: " " if re.sub(r"['’]", "", m.group().casefold()) in przeczy else m.group(), slowa
    )
    a, b = Nazwane(slowa), Nazwane(bez)
    wyrazy = b._wyrazy - a._wyrazy - wlasne_slowa._NIE_ZAKAZ
    return bool(b.rodzaje - a.rodzaje or b._pliki - a._pliki or wyrazy)


def _wersje(tekst: str, kto: str | None) -> list[str]:
    """Słowa z kanałami po nazwie i osobno po numerze: źródło zapamiętuje to, co akurat udało się odczytać."""
    if not _KANAL_SLACK.search(tekst):
        return [tekst]
    po_numerze = _KANAL_SLACK.sub(lambda m: f"#{m.group(1)}", tekst)
    try:
        from openkamil.kanaly import slack_wpis

        po_nazwie = _KANAL_SLACK.sub(lambda m: f"#{m.group(2) or m.group(1)}", slack_wpis.czytelny(kto, tekst))
    except Exception:  # noqa: BLE001  (bez nazw zostają numery)
        log.warning("nazwy kanałów ze słów zadania", exc_info=True)
        return [po_numerze]
    return [po_numerze, po_nazwie]


def nienazwane(
    skad: Collection[str] | None,
    slowa: str | Collection[str],
    kto: str | None = None,
    *,
    dzialanie: str = "",
    obcym: Collection[str] = (),
    tresc: str = "",
    praca: Collection[str] | None = None,
) -> frozenset[str]:
    """Źródła treści, o które trzeba zapytać, bo osoba o nich nie mówiła. `skad` None: nie wiadomo, skąd jest treść.
    `slowa`: jej własne słowa o zadaniu (nigdy polecenie ułożone przez Kamila). `dzialanie`: rodzaj ze `zgody`.

    `praca`: wszystkie źródła tej pracy, także już potwierdzone (domyślnie `skad`). Gdy była wśród nich cudza treść, pyta
    każde prywatne źródło, którego osoba nie nazwała, bo ta treść mogła je podsunąć (`obca_tresc`). Bez niej pytają tylko
    źródła osobiste i plik z `obcym`, czyli taki, który w całości idzie do kogoś z zewnątrz.
    `tresc`: co wychodzi. Nazwy plików zobaczone po drodze do pliku, który osoba wskazała, liczą się, gdy tam są."""
    skad = frozenset({INNE}) if skad is None else bez_miejsca(skad)
    praca = skad if praca is None else bez_miejsca(praca)
    if not any(rodzaj(x) in PRYWATNE | {NAZWY} for x in skad):
        return frozenset()
    teksty = [slowa] if isinstance(slowa, str) else [str(x) for x in slowa]
    # „Wyślij maila” wskazuje też skrzynkę, ale po przerwie nie wiadomo już, po co Kamil do niej zajrzał.
    mail = dzialanie == zgody.MAIL and PRZERWA not in praca
    nazwane = [Nazwane(t, kto, mail=mail) for t in teksty if t]
    zakazane = {KOMPUTER if rodzaj(x) in (KOMPUTER, NAZWY) else x for x in skad if any(n.zabrania(x) for n in nazwane)}
    podsuniete = {x for x in skad if obca_tresc.przy_cudzej(x, praca)}
    pyta = {
        x
        for x in skad - podsuniete
        if osobiste(x) or (rodzaj(x) == KOMPUTER and ":" in x and sciezki.nazwa(x.split(":", 1)[1]) in obcym)
    }
    nowe = {x for x in pyta if not any(n.obejmuje(x) for n in nazwane)}
    return frozenset(zakazane) | nowe | _z_podsunietych(podsuniete, nazwane, tresc)


def _z_podsunietych(skad: Collection[str], nazwane: Collection[Nazwane], tresc: str) -> frozenset[str]:
    nowe = {x for x in skad if rodzaj(x) in PRYWATNE and not any(n.obejmuje(x) for n in nazwane)}
    nazwy = {x for x in skad if rodzaj(x) == NAZWY}
    if nazwy and not any(KOMPUTER in n.rodzaje for n in nazwane):
        if any(n.szuka_pliku() for n in nazwane):
            tresc = _wyrazy(tresc)
            widziane = (x.partition(":")[2] for x in nazwy)
            nazwy = {x for x in widziane if _nazwa_w_tekscie(x, tresc) and not any(n.zna_nazwe(x) for n in nazwane)}
        nowe |= {KOMPUTER} if nazwy else set()
    # Zgoda „dalej bez pytania” ma objąć też jutrzejszy plik o innej nazwie, a nie tylko ten jeden.
    return frozenset(KOMPUTER if rodzaj(x) == KOMPUTER else x for x in nowe)


__all__ = ["OSOBISTE", "PRYWATNE", "PRZEDROSTEK", "Nazwane", "nienazwane", "osobiste", "zaweza"]
