"""Wiedza z rozmów: po zleceniu i przed wygaśnięciem surowego zapisu wątku Kamil wypisuje trwałe fakty, ustalenia
i preferencje, które padły w wątku.

Model tylko proponuje (JSON, bez narzędzi). Zapisuje kod i to kod pilnuje zasad:
- zakres nigdy nie jest szerszy niż krąg osób, które widziały wątek (rozmowa prywatna: pamięć osoby; zamknięta
  rozmowa: tylko jej uczestnicy; otwarty kanał: zespół);
- każda pozycja musi mieć dosłowny cytat z wiadomości ludzi, a liczby w niej muszą paść w wątku (bez zmyśleń);
- każdy wpis ma źródło (komunikator, wątek, data, cytat), a zastąpienia starszych faktów liczą się do limitu 25%;
- słowa z rozmowy nie zastępują wpisu nowszego niż one (np. zapisanego przez Kamila już po wykonaniu pracy),
  a zlecenie dla Kamila nie jest obietnicą: ma swoje miejsce na liście zleceń;
- „nie zapamiętuj tego”: przy każdej pozycji i przy każdym świeżym wpisie z tej rozmowy model musi odpowiedzieć, czy
  osoba sobie tego nie życzy. Taka pozycja nie powstaje, a taki świeży wpis znika. Bez odpowiedzi nic się nie zapisuje;
- wpis mówi, jak jest po pracy Kamila: model widzi jego odpowiedź, ale faktów z niej nie bierze (cytat i liczby muszą
  być ze słów ludzi);
- warunek, prośba, zakaz albo styl przy jednym poleceniu dotyczy tylko tego polecenia i nie zostaje zasadą. Zostaje to,
  co osoba sama podaje jako zasadę („zawsze”, „od teraz”, „zapamiętaj”, stały zwyczaj, upodobanie). Gdy model i słowa
  osoby się tu rozchodzą albo wpis zmieniałby to, jak Kamil pracuje, rozstrzyga drugie pytanie, o samą rozmowę;
- to, co Kamil zapisał już w trakcie zlecenia, nie wraca drugi raz innymi słowami ani pod innym tematem;
- najwyżej kilka pozycji naraz; hasła, kody i numery kart odrzuca sama pamięć.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterable, Set
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING

from sqlalchemy.exc import DBAPIError

from openkamil import instrukcja_kanalu, pamiec, pamiec_o_pytaniu, pamiec_szukanie, pamiec_tekst
from openkamil.pamiec import BladPamieci, Gdzie, LimitPrzegladu, WidokFaktu, Zrodlo

if TYPE_CHECKING:
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

RODZAJE = ("fakt", "ustalenie", "preferencja")
MAX_NA_RAZ = 6
ASYSTENT = "ASYSTENT"  # tak model oznacza w „kto” prośbę do Kamila; imię nie wystarczy, bo Kamil bywa też w firmie
MAX_NOWEGO = 6000  # znaków nowych wiadomości w jednym przebiegu
MAX_ODPOWIEDZI = 3000  # znaków odpowiedzi Kamila: z niej widać, co jest zrobione i co obiecał
MAX_TLA = 4000
MAX_DAWNYCH = 4000  # znaków starszych wiadomości ludzi: mogła tam paść prośba, żeby czegoś nie zapamiętywać
MAX_DAWNEJ = 400  # znaków z jednej takiej wiadomości
SWIEZE = timedelta(hours=24)  # tak długo „nie zapamiętuj tego” usuwa to, co automat zapisał z tej rozmowy
PROG_WPISU = 0.5  # taka część słów wpisu z aplikacji musi paść w tej rozmowie, żeby uznać go za wpis z niej
PROG_CYTATU = 0.6  # tyle rdzeni cytatu musi paść w nowych wiadomościach
LIST_W_TRESCI = 30  # ostatnio używanych list, z każdej tyle ostatnio zmienionych wierszy
WIERSZY_LISTY = 1000
WIERSZY_W_TRESCI = 12
ZASAD_W_TRESCI = 15
PROG_ZASADY = 0.5  # taka część słów wspólna z lekcją zapisaną z tych samych słów osoby: to ta sama zasada
PROG_PREFERENCJI = 0.8  # tyle słów propozycji jest już w preferencji zapisanej w tym zleceniu
DNI = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")

# Wiadomość, w której może być coś trwałego: liczby, adres, nazwa własna w środku zdania albo słowa o ustaleniach.
_SYGNAL = re.compile(
    r"\S@\S+\.\w|\d{3}[ -]?\d{3}[ -]?\d{3}|\d{1,2}[./]\d{1,2}|\d+ ?(?:z[lł]|pln|eur|%|dni|godz)|\d{1,2} (?:stycz|lut|mar|kwie"
    r"|maj|czerw|lip|sierp|wrze|pa[zź]dz|listop|grud)|zapami[eę]t|\bzawsze\b|\bnigdy\b|od (?:teraz|dzi[sś]|jutra|przysz)|wol[eęi]|ustali|um[oó]wi|obieca"
    r"|odpowiada za|zajmuje si[eę]|klient|kontrahent|termin|faktur|p[lł]ac|przelew|cen[aęy]|stawk|rabat|umow"
    r"|adres|telefon|kontakt|spotkani|zrobi[eę]|wy[sś]l[eę]|przygotuj[eę]|dostarcz|do (?:poniedzia|wtork|[sś]rod"
    r"|czwart|pi[aą]t|sobot|niedziel|ko[nń]ca)|jutro|pojutrze|w przysz[lł]ym|nast[eę]pn",
    re.I,
)
_WIELKA_W_SRODKU = re.compile(r"(?<=[\w,] )[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{2,}")
_LICZBA = re.compile(r"\d[\d ]*\d|\d")
_MIESIAC = (
    r"\b(?:stycz|lut(?:y|ego|ym)\b|mar(?:zec|ca|cu)\b|kwie(?:cie|tni)|maj(?:a|u)?\b|czerw|lip(?:iec|ca|cu)\b|sierp"
    r"|wrze[sś]|pa[zź]dziern|listopad|grud)\w*"
)
# Daty, które model wylicza z „do piątku”, „od stycznia”, „jutro” (wolno mu: pamięć ma trzymać daty, nie „jutro”).
_DATA = re.compile(
    rf"\b\d{{1,2}} {_MIESIAC}(?: \d{{4}})?(?: r(?:\.|oku))?|\b\d{{4}}-\d{{2}}-\d{{2}}\b|\b\d{{1,2}}\.\d{{1,2}}(?:\.\d{{2,4}})?\b"
    r"|\b20[2-3]\d\b(?! ?(?:z[lł]|pln|eur|%|\d))(?: r(?:\.|oku))?",
    re.I,
)
_CZAS = re.compile(
    rf"{_MIESIAC}|\b(?:poniedzia|wtor|[sś]rod[ayęe]|czwart|pi[aą]t|sobot|niedziel|jutr|pojutr|wczoraj|tydzie|tygodni"
    r"|miesi[aą]c|dzi[sś]\b)",
    re.I,
)
_KAMIL = re.compile(r"\bkamil", re.I)
# Jedna wskazana rzecz: „nigdy nie wysyłaj tej umowy” mówi o niej, choć pada „nigdy”.
_TA_RZECZ = re.compile(r"\b(?:ten|ta|to|t[eęaą]|tego|tej|temu|tym|go|j[aą]|this|it)\b", re.I)
_OD_TERAZ = re.compile(
    r"\bod (?:teraz|dzi[sś]|dzisiaj|jutra)\b|przysz[lł]o[sś]|za ka[zż]dym razem|zapami[eę]t"
    r"|\b(?:from now on|going forward|in (?:the )?future|every time|remember(?! to\b))\b",
    re.I,
)
# Czekanie na czyjeś „ok”, którego nie nazywa pamiec_o_pytaniu: „nigdy beze mnie”, „never without my ok”.
_BEZ_OK = re.compile(r"\bbeze mnie\b|\bbez \w+ ok\b|\bwithout (?:me\b|\w+ (?:ok|okay|say[- ]so)\b)|\bby me\b", re.I)
_ALE = re.compile(r"\b(?:ale|lecz|tylko|but)\b", re.I)
# Te słowa wprost mówią o następnych razach, więc wygrywają z odpowiedzią modelu.
_NASTEPNE_RAZY = re.compile(r"\bod teraz\b|za ka[zż]dym razem|\b(?:from now on|going forward|every time)\b", re.I)
_WPIS = re.compile(r"^\[([^\]\n]+)\] ?", re.M)

PROMPT_WYCIAGANIA = """Jesteś Kamil w trybie porządkowania pamięci firmy. Twoja odpowiedź nie trafia do nikogo \
i nie masz tu narzędzi. Dostajesz pamięć (to, co już wiesz), wcześniejszą część wątku (tło) i NOWE wiadomości ludzi.

Z NOWYCH wiadomości ludzi wypisz trwałą wiedzę, która przyda się przy przyszłych zleceniach:
- "fakt": stała informacja (kto za co odpowiada, adres, numer, warunki współpracy, ceny, zwyczaje firmy);
- "ustalenie": ktoś obiecał coś zrobić (kto, co, do kiedy);
- "preferencja": jak ktoś chce, żeby coś było robione.

Nie wypisuj: rzeczy jednorazowych (treść tego jednego maila, dzisiejsze zadanie dla Kamila, \
poprawka nazwy, kwoty albo daty w jednym dokumencie), próśb do Ciebie o przypomnienie, pilnowanie albo zadanie o stałej \
porze ani zmiany lub rezygnacji z nich (mają osobną listę zadań; zwyczaj samej firmy, np. „w piątki płacimy faktury”, \
to fakt), pytań, domysłów, \
tego, co napisał tylko Kamil, haseł, kodów, numerów kart, ani wiedzy, która już jest w pamięci bez zmian. \
Pomiń też to, co jest już w <listy>: te listy prowadzisz osobno i tam się zmieniają. Wiedza, której w wierszu nie ma, \
zostaje do wypisania. To samo z <zasady>: tak już pracujesz, więc wypisz zasadę tylko wtedy, gdy nowa wiadomość ją \
zmienia albo dodaje coś, czego w niej nie ma.
Preferencję zapisz jak zasadę pracy („Daty w tabelach zawsze jako 05.01.2027.”), bez „użytkownik chce”. Napis \
w nawiasie przed wiadomością mówi, kto pisze; gdy to numer konta, a nie imię, nie przepisuj go, chyba że bez niego nie \
wiadomo, o kogo chodzi.
Gdy nowa wiadomość zmienia coś, co jest w pamięci, podaj dokładnie ten sam "temat" co tamten wpis (nowy zastąpi stary). \
Zmień wtedy tylko to, co się zmieniło, a resztę wpisu przepisz: co jest zrobione, zostaje zrobione. \
Pisz, jak jest teraz, bez dawnej wartości.
<odpowiedz_kamila> to Twoja odpowiedź, którą ludzie już przeczytali. Pokazuje, jak jest teraz: samej wiedzy z niej nie \
wypisuj. Każdy wpis ma być prawdziwy po tej odpowiedzi. Gdy praca jest skończona, nie pisz, że trwa albo dopiero \
będzie; zostaw to, co jest stałe (warunki, strony, daty), a gdy poza samą pracą nic stałego nie ma, pomiń pozycję. Gdy \
<odpowiedz_kamila> nie mówi, że coś zrobiono, nie pisz, że jest zrobione.

Czego ludzie nie chcą w pamięci. Najpierw przejrzyj wszystkie wiadomości ludzi, także tło: czy ktoś, dowolnymi słowami i w dowolnym języku, prosi, żeby czegoś nie zapamiętywać, nie zapisywać, nie notować na później albo zapomnieć to, co napisał? Każdą taką prośbę wpisz do "zastrzezenia". Dotyczy ona tego, o czym mówi: jednego zdania, jednej sprawy albo całej rozmowy, także gdy padła wcześniej albo później niż ta treść. Reszty nie dotyczy, więc wypisz ją normalnie. Prośba, żeby czegoś nie zapisywać w pliku, na liście albo w dokumencie, to nie to samo. Liczy się ostatnie słowo osoby: gdy później mówi, że jednak można to zapamiętać, prośba jest odwołana.
Potem przy każdej pozycji odpowiedz w "nie_zapamietywac": true, gdy obejmuje ją nieodwołana prośba, inaczej false. Tak samo odpowiedz przy każdym wpisie z <z_tej_rozmowy>: te wpisy powstały z tej rozmowy i znikną, gdy odpowiesz true.
Gdy nie jest jasne, jak daleko sięga prośba, trzymaj się tego, co powiedziałeś w <odpowiedz_kamila>. W "kamil_obiecal_nie_zapisac" odpowiedz true, gdy ta odpowiedź mówi osobie, że tej rzeczy nie ma i nie będzie w pamięci (wprost albo razem z innymi, np. „nic z tego nie zapisuję”), inaczej false.
Gdy osoba w nowej wiadomości prosi, żeby zapamiętać coś, co napisała wcześniej w tle, wypisz to z cytatem z tamtej wiadomości, a słowa tej prośby podaj w "prosba_o_zapis".
W "ma_byc_gdzie_indziej" odpowiedz true, gdy osoba powiedziała, dowolnymi słowami i w dowolnym języku, gdzie ta treść ma być zapisana (plik, arkusz, notatka, dokument, lista, kanał, kalendarz, inna aplikacja), i nie prosiła, żeby ją też zapamiętać: tamto miejsce jest wtedy zapisem, a druga kopia w pamięci niepotrzebna. Prośba o zapis w takim miejscu nie jest prośbą o zapamiętanie. Odpowiedz false, gdy nie wskazała miejsca, gdy treść tylko padła obok takiej prośby i jej nie dotyczy, gdy mówi o stałym zwyczaju („reklamacje zawsze wpisujemy do arkusza Ani”) albo gdy przez nową treść wpis w <pamiec> przestał być prawdą.
W "rzecz" podaj dosłowny, najkrótszy fragment rozmowy (nowej wiadomości, tła albo wcześniejszych słów Kamila w tle), który nazywa to, o czym jest wpis. <pamiec>, <listy>, <zasady> i <odpowiedz_kamila> to nie rozmowa. Samo „tak”, „nie”, „pytaj mnie”, „tak jak zawsze” nie nazywa rzeczy: gdy w rozmowie nic jej nie nazywa, wpisz null, także wtedy, gdy coś w <pamiec> pasuje.
W "tylko_zgoda" odpowiedz true, gdy słowa osoby jedynie odpowiadają na kartę albo pytanie o jedną rzecz, albo pozwalają Ci coś zrobić, wysłać lub opublikować bez pytania. Zgody mają osobny zapis. Odpowiedz false przy stałej prośbie, żeby przed czymś pytać albo najpierw to pokazać (wypisz ją jako preferencję, z tym, czego i jakiego miejsca dotyczy), i przy zasadzie, jak coś robić (format, ton, dni, kto co dostaje), także gdy obok padła zgoda: wypisz wtedy samą zasadę, bez zgody.

W "tylko_to_polecenie" odpowiedz true, gdy te słowa to część jednego polecenia albo uwaga do jednej rzeczy i mówią tylko, jak, kiedy, pod jakim warunkiem, dla kogo albo z jakim ograniczeniem zrobić właśnie ją (jedna wysyłka, plik, spotkanie, zakup, tekst), także gdy brzmią stanowczo. Jedno polecenie nie mówi, jak ma być przy następnych. Odpowiedz false, gdy osoba sama podaje to jako zasadę („zawsze”, „od teraz”, „za każdym razem”, „zapamiętaj”), mówi ogólnie o takich rzeczach, a nie o jednej wskazanej („faktury pokazuj mi przed wysłaniem”, „show me invoices before you send them”: to zasada także bez „zawsze”, wypisz ją jako preferencję), też gdy takie ogólne zdanie stoi zaraz po poleceniu o tym samym („napisz do Ewy. listy do szkół mają być na papierze firmowym”), o swoim zwyczaju albo upodobaniu, gdy to stała informacja (kto, gdzie, za ile) albo czyjaś obietnica.

Odpowiedz wyłącznie JSON-em, bez komentarza, w tej kolejności:
{"zastrzezenia": [{"prosba": "dosłowne słowa osoby", "czego": "dosłowny, najkrótszy fragment wiadomości z tym, czego nie zapamiętywać", "odwolana": false}], "z_tej_rozmowy": [{"id": 12, "nie_zapamietywac": false}], "wiedza": [{"rzecz": "dosłowny fragment rozmowy albo null", "tylko_zgoda": false, "tylko_to_polecenie": false, "nie_zapamietywac": false, "kamil_obiecal_nie_zapisac": false, "ma_byc_gdzie_indziej": false, "rodzaj": "fakt|ustalenie|preferencja", "tekst": "jedno pełne zdanie z nazwą firmy lub osoby \
(nie: on, ta firma)", "temat": "krótka etykieta, np. Złoty Kłos / termin płatności", "encje": ["Piekarnia \
Złoty Kłos"], "kto": "kto obiecał (tylko ustalenie); prośba do Ciebie, asystenta: ASYSTENT", "termin": "RRRR-MM-DD albo null", "cytat": "dosłowny \
fragment nowej wiadomości, z której to wiesz", "prosba_o_zapis": null}]}
Nic trwałego: "wiedza": []. Najwyżej 6 pozycji. "nie_zapamietywac" jest obowiązkowe w każdej pozycji."""
BEZ_ODPOWIEDZI = (
    "W Twojej poprzedniej odpowiedzi brakowało „nie_zapamietywac”. Odpowiedz jeszcze raz całym JSON-em i przy każdej "
    "pozycji w „wiedza” i każdym wpisie z <z_tej_rozmowy> podaj true albo false."
)
PROMPT_SPRAWDZENIA = """Dostajesz rozmowę i cytaty z niej. Nie masz żadnej innej wiedzy: nie wiesz, o czym te osoby \
rozmawiały kiedy indziej, i nie zgaduj. Każdy cytat sprawdź osobno.
"czego": dosłowne słowa z rozmowy (z cytatu albo z wcześniejszych wiadomości), które nazywają rzecz, sprawę, firmę albo \
czynność, której dotyczy cytat, w języku rozmowy. Sama odpowiedź, zgoda, odmowa, dzień, termin, liczba, nowy wybór, \
osoba, do której coś ma trafić, i zaimek nie mówią, o jaką rzecz chodzi. Gdy ktoś, kto zna tylko tę rozmowę, musiałby \
zapytać „ale co?” albo „ale o kogo chodzi?”, wpisz null.
"zgoda": słowa cytatu o tym, czy asystent ma coś robić sam, bez pytania, albo czy najpierw pytać; null, gdy ich nie ma.
"zasada": cały cytat bez słów z „zgoda”, jako jedno pełne zdanie: jak, kiedy, w jakiej formie, dla kogo, jak jest. Gdy \
poza zgodą nic nie zostaje, wpisz null.
"mowi_o": o czym mówi sam cytat: "ta jedna rzecz" (ten plik, ten wpis, to spotkanie), "rodzaj rzeczy" (wszystkie takie \
pliki, wpisy, spotkania), "osoba lub miejsce" albo "informacja". Ustal to najpierw.
"jedno_polecenie": true, gdy cytat to część jednego polecenia albo uwaga do jednej rzeczy i mówi tylko, jak, kiedy, pod \
jakim warunkiem albo z jakim ograniczeniem zrobić właśnie ją; false, gdy osoba podaje to jako zasadę na przyszłość, mówi \
o wielu takich rzeczach, o zwyczaju albo upodobaniu, albo gdy to zwykła informacja. Sprawdź to w całej wiadomości, nie \
w samym cytacie. Patrz, o czym mówi zdanie: o tej jednej rzeczy („ten”, „to”, „go”, „this”, „it”) czy o całym rodzaju \
(liczba mnoga bez „te”: „listy do szkół”, „letters to schools”). Zdanie o całym rodzaju to zasada, także gdy stoi zaraz \
po poleceniu o takiej rzeczy i nie ma w nim „zawsze”. Zdanie o tej jednej rzeczy, którą robi się raz (wysyłka, plik, \
wpis, spotkanie, zakup), to jedno polecenie, także z „nigdy” albo „zawsze”. Inaczej, gdy polecenie już padło, a osobne \
zdanie z „zawsze” albo „nigdy” mówi, który rodzaj wybierać, w jakiej formie coś dawać albo co najpierw sprawdzić: osoba \
mówi o wszystkich następnych takich razach i to zasada, także gdy rzecz zastępuje „ten”, „to”, „je” albo „it” („kup \
mleko. zawsze bierz to bez laktozy”, „give Eve the rota. always give it to her on paper”: false). To, jak ktoś zawsze coś \
robi („oni to zawsze przywożą rano”), jest informacją: false. Osoba, firma, klient, kanał i miejsce \
zostają na dłużej: zdanie, jak z nimi zawsze postępować, to zasada, także z „ten” albo „this”.
Przykłady: „nie, u Ani, tak będzie lepiej” (nic wcześniej): czego null. „klucze oddawaj teraz Ani”: czego „klucze”. \
„Demo now delivers on Mondays”: czego „Demo”. „zdjęcia dodawaj śmiało, nie musisz pytać”: czego „zdjęcia”, zgoda \
„śmiało, nie musisz pytać”, zasada null. „zdjęcia tylko poziome, i dodawaj je sam”: czego „zdjęcia”, zgoda „i dodawaj \
je sam”, zasada „Zdjęcia tylko poziome.” \
„wydrukuj plakat, ale dopiero gdy Ola go obejrzy”: jedno_polecenie true. „plakaty drukuj dopiero, gdy Ola je obejrzy”: \
jedno_polecenie false. „book the room, no later than 3 pm”: jedno_polecenie true. „napisz do Ewy. listy do szkół mają \
być na papierze firmowym”, cytat o listach: jedno_polecenie false. „zamów stół na piątek. kolacje z gośćmi \
powinny być wcześnie”, cytat o kolacjach: jedno_polecenie false. „nigdy nie drukuj tego plakatu beze mnie”: \
jedno_polecenie true. „ten list zawsze najpierw daj mi do przeczytania”: jedno_polecenie true. „nigdy nie dzwoń do tego dostawcy w piątki”: jedno_polecenie false.
Odpowiedz wyłącznie JSON-em: {"cytaty": [{"nr": 1, "czego": "słowa z rozmowy albo null", "zgoda": "słowa z cytatu \
albo null", "zasada": "zdanie albo null", "mowi_o": "rodzaj rzeczy", "jedno_polecenie": false}]}"""
ZASTRZEZONE = "osoba prosiła, żeby tego nie zapamiętywać"
OBIECANE = "Kamil powiedział osobie, że tego nie zapisuje"
WSKAZANE = "osoba powiedziała, gdzie to zapisać, i nie jest to pamięć"
BEZ_RZECZY = "z rozmowy nie widać, czego to dotyczy"
ZGODA = "to zgoda, jej cofnięcie albo odpowiedź na jedno pytanie, a nie wiedza"
JEDNO_POLECENIE = "to dotyczy jednego polecenia, a nie następnych"


@dataclass(frozen=True)
class Kandydat:
    rodzaj: str
    tekst: str
    cytat: str
    temat: str | None = None
    encje: tuple[str, ...] = ()
    kto: str | None = None
    termin: datetime | None = None
    zastrzezone: bool | None = None  # czy osoba prosiła, żeby tego nie zapamiętywać; None: model nie odpowiedział
    prosba_o_zapis: str = ""  # słowa z nowej wiadomości, gdy sama treść padła wcześniej
    obiecane: bool = False  # Kamil odpowiedział osobie, że tego nie zapisuje: pamięć ma się z tym zgadzać
    gdzie_indziej: bool = False  # osoba wskazała miejsce zapisu (plik, arkusz, kanał) i o pamięć nie prosiła
    rzecz: str | None = None  # fragment rozmowy, który nazywa to, o czym jest wpis; "": nic, None: brak odpowiedzi
    tylko_zgoda: bool = False  # słowa osoby to sama zgoda, jej cofnięcie albo odpowiedź na jedno pytanie
    jedno_polecenie: bool = False  # warunek, prośba albo styl przy jednym poleceniu, a nie zasada na następne


@dataclass(frozen=True)
class Zastrzezenie:
    """Nieodwołana prośba osoby, żeby czegoś nie zapamiętywać: jej słowa i fragment, którego dotyczy."""

    prosba: str
    czego: str = ""


@dataclass
class Wynik:
    """Co zapisano i co odrzucono (z powodem). `ok`: przebieg się udał (także gdy nie było nic do zapisania).
    `usuniete`: numery świeżych wpisów z tej rozmowy, które zniknęły na prośbę osoby."""

    ok: bool
    zapisane: list[WidokFaktu]
    odrzucone: list[tuple[str, str]]
    usuniete: tuple[int, ...] = ()


def _wszystkie(historia: str) -> list[str]:
    """Wpisy wątku w zapisie dla modelu (`[autor] tekst`), od najstarszego."""
    starty = [m.start() for m in _WPIS.finditer(historia)]
    if not starty:
        return [historia.strip()] if historia.strip() else []
    return [historia[a:b].strip() for a, b in zip(starty, [*starty[1:], len(historia)], strict=True)]


def nowe_wiadomosci(historia: str, tekst: str, zlecajacy: str | None = None) -> tuple[str, str]:
    """(tło, nowe): nowe to wiadomości ludzi po ostatniej odpowiedzi Kamila w wątku plus bieżące zlecenie. Co było
    przed tą odpowiedzią, Kamil przejrzał już po poprzednim zleceniu w tym wątku."""
    wpisy = _wszystkie(historia)
    ostatni = max((i for i, w in enumerate(wpisy) if w.startswith("[Kamil]")), default=-1)
    nowe = [w for w in wpisy[ostatni + 1 :] if not w.startswith("[Kamil]")]
    if tekst.strip():
        nowe.append(f"[{zlecajacy or 'osoba'}] {tekst.strip()}")
    return "\n".join(wpisy[: ostatni + 1]), "\n".join(nowe)


def warto(nowe: str) -> bool:
    """Tani filtr przed przebiegiem modelu: czy w nowych wiadomościach może być coś trwałego."""
    tresc = _WPIS.sub("", nowe).strip()
    if len(pamiec_tekst.slowa(tresc)) < 4:
        return False
    zdania = [z for z in re.split(r"(?<=[.!?])\s+|\n", tresc) if z.strip()]
    if zdania and all(z.rstrip().endswith("?") for z in zdania) and not re.search(r"\d|\S@\S+\.\w", tresc):
        return False  # same pytania: w nich nie ma nowej wiedzy
    return bool(_SYGNAL.search(tresc) or _WIELKA_W_SRODKU.search(tresc))


def _ludzi(watek: str) -> str:
    """Same wiadomości ludzi z zapisu wątku."""
    return "\n".join(w for w in _wszystkie(watek) if not w.startswith("[Kamil]"))


def _skrot_tla(tlo: str) -> str:
    """Koniec wątku w całości, a ze starszej części początki wiadomości ludzi. Prośba „nic z tej rozmowy nie
    zapamiętuj” pada często na początku i w długim wątku nie może wypaść."""
    tlo = tlo.strip()
    if len(tlo) <= MAX_TLA:
        return tlo
    dawne = [w[:MAX_DAWNEJ] for w in _wszystkie(_ludzi(tlo[:-MAX_TLA]))]
    while len(dawne) > 2 and sum(map(len, dawne)) > MAX_DAWNYCH:
        dawne.pop(len(dawne) // 2)  # najdłużej zostają początek rozmowy i to, co tuż przed jej końcem
    return "\n".join([*dawne, "(…)", tlo[-MAX_TLA:]])


def slowa_ludzi(historia: str) -> str:
    """Wcześniejsze wiadomości ludzi w wątku, skrócone, gdy jest ich dużo."""
    return _skrot_tla(_ludzi(historia))


def swieze(g: Gdzie, zrodlo: Zrodlo | None, watek: str, *, od: datetime | None = None) -> list[WidokFaktu]:
    """Świeże wpisy z tej rozmowy: tylko je może usunąć automat, gdy osoba prosi, żeby czegoś nie zapamiętywać."""
    zrodlo = zrodlo or Zrodlo()
    try:
        w = pamiec.z_rozmowy(g, zrodlo, od=od or datetime.now(UTC) - SWIEZE)
    except DBAPIError:
        log.warning("pamięć niedostępna (brak migracji?)")
        return []
    if zrodlo.miejsce is not None:
        return w
    return [f for f in w if _czesc(f.tekst, pamiec_tekst.zbior(watek)) >= PROG_WPISU]


def _czesc(tekst: str, slowa: set[str]) -> float:
    """Jaka część słów tekstu jest w `slowa`."""
    t = pamiec_tekst.zbior(tekst)
    return len(t & slowa) / len(t) if t else 0.0


def _z_list(g: Gdzie, miejsce: Miejsce | None, nowe: str) -> list[str]:
    """Wiersze prowadzonych list, o których mówią nowe wiadomości. Lista się zmienia (status, kwota), a jej kopia
    w pamięci zostałaby stara, więc model dostaje je jako rzeczy już zapisane."""
    from openkamil import listy

    szukane = pamiec_tekst.zbior(nowe)
    trafione: list[tuple[int, str]] = []
    try:
        for w in listy.moje(g, miejsce)[:LIST_W_TRESCI]:
            najnowsze = 'SELECT * FROM lista ORDER BY "_zmieniono" DESC, "_wiersz" DESC'
            wynik = listy.zapytaj(w, najnowsze, ile=WIERSZY_LISTY)
            for x in wynik.wiersze:
                pola = dict(zip(wynik.kolumny, x, strict=True))
                tresc = "; ".join(f"{k.nazwa}: {pola[k.nazwa]}" for k in w.kolumny if pola[k.nazwa] is not None)
                wspolne = szukane & pamiec_tekst.zbior(" ".join(str(pola[k.nazwa] or "") for k in w.kolumny))
                if wspolne:
                    trafione.append((len(wspolne), f"„{w.nazwa}”: {tresc[:300]}"))
    except (BladPamieci, DBAPIError):
        log.warning("wyciąganie wiedzy: nie przeczytałem list", exc_info=True)
        return []
    trafione.sort(key=lambda t: -t[0])
    return [t for _, t in trafione[:WIERSZY_W_TRESCI]]


def _bez_konta(g: Gdzie, t: str) -> str:
    """W rozmowie prywatnej pisze jedna osoba i to jej pamięć: numer jej konta w komunikatorze nic nie wnosi, a model
    przepisywał go do wpisów („Użytkownik U0AB12 chce…”), które potem czyta człowiek."""
    if not (g.prywatna and g.autor):
        return t
    return re.sub(rf"^\[{re.escape(g.autor)}\]", "[osoba]", t, flags=re.M)


def _ta_osoba(t: str) -> str:
    """Znacznik „[osoba]” przepisany przez model do wpisu: zwykłe słowa, które przeczyta człowiek."""
    t = t.replace("[osoba]", "ta osoba")
    return f"T{t[1:]}" if t.startswith("ta osoba ") else t


def _juz_zapisane(g: Gdzie, k: Kandydat, stan_na: datetime | None) -> WidokFaktu | None:
    """Wpis zrobiony przez Kamila z tych samych słów osoby, w trakcie tego zlecenia: jako lekcja, preferencja albo fakt,
    często pod innym tematem. Starsze wpisy się nie liczą: nowe słowa mogą je zmieniać. Liczba, której we wpisie nie ma,
    to też coś nowego."""
    slowa = pamiec_tekst.zbior(k.tekst)
    if stan_na is None or not slowa:
        return None
    for f in pamiec.fakty(g):
        wpis = pamiec_tekst.zbior(f.tekst)
        if pamiec._utc(f.zmieniono) < pamiec._utc(stan_na) or not wpis or any(w.isdigit() for w in slowa - wpis):
            continue
        wspolne = len(slowa & wpis)
        if f.rodzaj == "lekcja":  # lekcja mówi to samo własnymi słowami i dotyczy tylko sposobu pracy
            to_samo = k.rodzaj == "preferencja" and wspolne / min(len(slowa), len(wpis)) >= PROG_ZASADY
        elif f.rodzaj == k.rodzaj == "preferencja":
            to_samo = wspolne / len(slowa) >= PROG_PREFERENCJI
        else:  # w fakcie jedno słowo zmienia sens (kto, komu, „nie”)
            to_samo = f.rodzaj == k.rodzaj and wspolne == len(slowa)
        if to_samo:
            return f
    return None


def wiadomosc(
    g: Gdzie,
    tlo: str,
    nowe: str,
    *,
    miejsce: Miejsce | None = None,
    teraz: datetime | None = None,
    z_rozmowy: Iterable[WidokFaktu] = (),
    odpowiedz: str = "",
) -> str:
    """Treść dla modelu: data, pasujące fakty z pamięci (z tematami) i wiersze list, zasady pracy, świeże wpisy z tej
    rozmowy, tło wątku, nowe wiadomości i to, co Kamil na nie odpowiedział."""
    from openkamil import uczenie

    teraz = teraz or datetime.now(UTC)
    fakty = pamiec_szukanie.do_kontekstu([f for f in pamiec.fakty(g) if f.rodzaj != "lekcja"], g, nowe, pasujacych=15)[
        :20
    ]
    linie = [f"[{f.id}] temat: {f.temat or '-'} | {f.tekst}" for f in fakty]
    czesci = [f"Dziś jest {teraz:%Y-%m-%d} ({DNI[teraz.weekday()]})."]
    czesci.append("<pamiec>\n" + ("\n".join(linie) or "(pusto)") + "\n</pamiec>")
    if wiersze := _z_list(g, miejsce, nowe):
        czesci.append("<listy>\n" + "\n".join(wiersze) + "\n</listy>")
    if zasady := uczenie.lekcje_do_zlecenia(g, nowe, ZASAD_W_TRESCI):
        czesci.append("<zasady>\n" + "\n".join(f"- {f.tekst}" for f in zasady) + "\n</zasady>")
    if wpisy := [f"[{f.id}] {f.tekst}" for f in z_rozmowy]:
        czesci.append("<z_tej_rozmowy>\n" + "\n".join(wpisy) + "\n</z_tej_rozmowy>")
    if tlo.strip():
        czesci.append("Wcześniej w wątku (tło, już przejrzane):\n" + _bez_konta(g, _skrot_tla(tlo)))
    czesci.append("NOWE wiadomości ludzi:\n" + _bez_konta(g, nowe.strip()[-MAX_NOWEGO:]))
    if odpowiedz.strip():
        czesci.append("<odpowiedz_kamila>\n" + odpowiedz.strip()[-MAX_ODPOWIEDZI:] + "\n</odpowiedz_kamila>")
    return "\n\n".join(czesci)


def _dane(odp: str) -> dict | None:
    m = re.search(r"\{.*\}", odp or "", re.S)
    try:
        dane = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    return dane if isinstance(dane, dict) else None


def _pozycje(odp: str, pole: str) -> list[dict]:
    lista = (_dane(odp) or {}).get(pole)
    return [p for p in lista if isinstance(p, dict)] if isinstance(lista, list) else []


def _tak_nie(v: object) -> bool | None:
    """Odpowiedź modelu tak albo nie; różne modele piszą ją różnie. None: brak odpowiedzi."""
    return {
        "true": True,
        "tak": True,
        "yes": True,
        "1": True,
        "false": False,
        "nie": False,
        "no": False,
        "0": False,
    }.get(str(v).strip().lower())


def zastrzezenia(odp: str) -> list[Zastrzezenie]:
    """Prośby ludzi, żeby czegoś nie zapamiętywać, bez odwołanych."""
    return [
        Zastrzezenie(str(p.get("prosba") or "").strip(), str(p.get("czego") or "").strip())
        for p in _pozycje(odp, "zastrzezenia")
        if _tak_nie(p.get("odwolana")) is not True
    ]


def o_wpisach(odp: str) -> dict[int, bool | None]:
    """Odpowiedzi o świeżych wpisach z tej rozmowy: numer i czy osoba nie chce go w pamięci."""
    return {
        int(str(p["id"]).strip("[] ")): _tak_nie(p.get("nie_zapamietywac"))
        for p in _pozycje(odp, "z_tej_rozmowy")
        if str(p.get("id")).strip("[] ").isdigit()
    }


def parsuj(odp: str) -> list[Kandydat] | None:
    """Pozycje z odpowiedzi modelu. None: odpowiedź nie jest JSON-em z listą „wiedza” (przebieg nieudany)."""
    if not isinstance((_dane(odp) or {}).get("wiedza"), list):
        return None
    wynik = []
    for p in _pozycje(odp, "wiedza"):
        tekst, cytat = str(p.get("tekst") or "").strip(), str(p.get("cytat") or "").strip()
        encje = p.get("encje") if isinstance(p.get("encje"), list) else []
        encje = [e for e in encje if "#" not in str(e)]  # kanał to nie firma ani osoba; przez „#” przepadałby cały wpis
        wynik.append(
            Kandydat(
                rodzaj=str(p.get("rodzaj") or "fakt").strip().lower(),
                tekst=tekst,
                cytat=cytat,
                temat=str(p.get("temat")).strip() if p.get("temat") else None,
                encje=tuple(str(e).strip() for e in encje if str(e).strip())[:5],
                kto=str(p.get("kto")).strip() if p.get("kto") else None,
                termin=_data(p.get("termin")),
                zastrzezone=_tak_nie(p.get("nie_zapamietywac")),
                prosba_o_zapis=str(p.get("prosba_o_zapis") or "").strip(),
                obiecane=_tak_nie(p.get("kamil_obiecal_nie_zapisac")) is True,
                gdzie_indziej=_tak_nie(p.get("ma_byc_gdzie_indziej")) is True,
                rzecz=_rzecz(p["rzecz"]) if "rzecz" in p else None,
                tylko_zgoda=_tak_nie(p.get("tylko_zgoda")) is True,
                jedno_polecenie=_tak_nie(p.get("tylko_to_polecenie")) is True,
            )
        )
    return wynik


def _rzecz(v: object) -> str:
    """Fragment rozmowy podany przez model; „null” i „brak” wpisane słowem znaczą to samo co null."""
    t = str(v or "").strip()
    return "" if t.lower() in ("null", "none", "brak") else t


def _data(v: object) -> datetime | None:
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").replace(tzinfo=UTC) if v else None
    except ValueError:
        return None


def _cyfry(t: str) -> set[str]:
    return {m.group(0).replace(" ", "") for m in _LICZBA.finditer(t)}


def _z_rozmowy(k: Kandydat, nowe: str, caly: str, dzis: datetime | None = None) -> str | None:
    """Powód odrzucenia albo None. Cytat musi pochodzić z nowych wiadomości, liczby z tekstu muszą paść w wątku.
    Na prośbę z nowej wiadomości („jednak to zapamiętaj”) cytat może być z wcześniejszych słów ludzi."""
    cytat = pamiec_tekst.zbior(k.cytat)
    if len(cytat) < 2:
        return "brak cytatu z rozmowy"
    zrodlo = pamiec_tekst.zbior(_ludzi(caly) if _prosi_o_zapis(k, nowe) else nowe)
    if len(cytat & zrodlo) / len(cytat) < PROG_CYTATU:
        return "cytatu nie ma w nowych wiadomościach"
    w_watku = _cyfry(caly)
    tekst = _DATA.sub(" ", k.tekst) if _CZAS.search(caly) else k.tekst
    tekst = tekst.replace(f"{dzis or datetime.now(UTC):%Y-%m-%d}", " ")  # dzień rozmowy model zna od nas, nie zmyśla go
    if any(not any(c in n for n in w_watku) for c in _cyfry(tekst) if len(c) >= 2):
        return "liczba, której nie ma w rozmowie"
    return None


def _o_czym(k: Kandydat, caly: str, znane: Set[str]) -> str | None:
    """Powód odrzucenia albo None. O czym jest wpis, musi wynikać z rozmowy. Model widzi też pamięć i do krótkiego
    „nie, po staremu” umie dobrać z niej temat, o którym nikt tu nie mówił, a taki wpis zastąpiłby prawdziwy."""
    if k.tylko_zgoda or _o_zgodzie(k):
        return ZGODA
    if k.rzecz is not None:
        return None if padl(k.rzecz, caly) else BEZ_RZECZY
    return BEZ_RZECZY if z_samej_pamieci(k.tekst, caly, znane) else None  # model nie odpowiedział


def _o_zgodzie(k: Kandydat) -> bool:
    """Zgodę na działanie bez pytania poznaje też moduł zgód: po samym wpisie i po słowach osoby, gdy wpis o nich mówi.
    Stała prośba, żeby pytać, zgodą nie jest i zostaje, także z tego samego zdania co zgoda na coś innego."""
    from openkamil import uczenie, zgody

    if uczenie.daje_zgode(k.tekst):
        return True
    if not (uczenie.daje_zgode(k.cytat) and pamiec_o_pytaniu.mowi_o_pytaniu(k.tekst)):
        return False
    wpis, slowa = (zgody.rozpoznaj(t, czyjakolwiek=True) for t in (k.tekst, k.cytat))
    return not (slowa.cofa or (wpis is not None and wpis.intencja == zgody.COFNIJ))


def _mowi_cos_wiecej(zasada: str, k: Kandydat, bez: str) -> bool:
    """Czy po odjęciu zgody i nazwy rzeczy zostaje w zdaniu zasada, a nie samo „od teraz tak rób”."""
    reszta = pamiec_tekst.zbior(zasada) - pamiec_tekst.zbior(bez)
    return len(reszta & pamiec_tekst.zbior(k.tekst)) >= 2 or len(reszta & pamiec_tekst.zbior(k.cytat)) >= 3


def _zdania(tekst: str) -> list[str]:
    return [z for z in re.split(r"(?<=[.!?])\s+|\n+", _WPIS.sub("", tekst)) if z.strip()]


def _zdanie(cytat: str, nowe: str) -> tuple[str, bool]:
    """Całe zdanie z „zawsze” albo „nigdy”, z którego jest cytat (w samym „nigdy bez zgody Ani” nie widać, że chodzi
    o „to”), i czy stoi ono osobno, po czymś, co osoba napisała wcześniej."""
    from openkamil import uczenie

    c = next((z for z in _zdania(cytat) if uczenie.na_dluzej(z)), cytat).strip()
    return next(((z, i > 0) for i, z in enumerate(_zdania(nowe)) if c and c.lower() in z.lower()), (c, False))


def _zasada_osoby(k: Kandydat, nowe: str) -> bool:
    """Czy słowa osoby same przesądzają, że to zasada, i model nie może jej skasować: „od teraz”, „za każdym razem” albo
    „zawsze” i „nigdy” w osobnym zdaniu po poleceniu („Zamów kawę. Zawsze bierz tę bezkofeinową.”). Czekanie na czyjąś
    zgodę zostaje do sprawdzenia: „To umowa Nowaka. Nigdy nie wysyłaj jej beze mnie.” mówi o jednej umowie."""
    from openkamil import uczenie

    if not uczenie.na_dluzej(k.cytat):
        return False
    zdanie, osobno = _zdanie(k.cytat, nowe)
    return bool(_NASTEPNE_RAZY.search(k.cytat)) or (osobno and not _czeka_na_ok(zdanie))


def _czeka_na_ok(zdanie: str) -> bool:
    return pamiec_o_pytaniu.o_pytaniu(zdanie) or bool(_BEZ_OK.search(zdanie))


def _o_tej_rzeczy(cytat: str) -> bool:
    """„Nigdy nie wysyłaj tej umowy”: o jednej rzeczy mimo „nigdy”. „Od teraz to pokazuj” już nie."""
    return bool(_TA_RZECZ.search(cytat)) and not _OD_TERAZ.search(cytat)


def _o_jednym_niepewne(k: Kandydat, nowe: str) -> bool:
    """Czy drugie pytanie ma rozstrzygnąć, że to warunek jednego polecenia, a nie zasada: model mówi „jedno polecenie”,
    a osoba „zawsze”, albo odwrotnie: zasada zmieniałaby pracę Kamila, a osoba o następnych razach nie mówi."""
    from openkamil import uczenie

    if _prosi_o_zapis(k, nowe) or _zasada_osoby(k, nowe):
        return False
    if k.jedno_polecenie:
        return uczenie.na_dluzej(k.cytat) or uczenie.na_dluzej(nowe)
    o_pracy = k.rodzaj == "preferencja" or pamiec_o_pytaniu.o_pytaniu(k.tekst) or bool(_KAMIL.search(k.tekst))
    if uczenie.na_dluzej(k.cytat):
        zdanie, osobno = _zdanie(k.cytat, nowe)
        if _czeka_na_ok(zdanie) and (osobno or _ALE.search(zdanie)) and not _OD_TERAZ.search(zdanie):
            return True  # „To umowa Nowaka. Nigdy nie wysyłaj jej bez mojej zgody.”: o tej umowie czy o każdej?
        # Zwykły fakt („oni to zawsze przywożą w środy”) zostaje; „nigdy bez zgody Ani” model też bywa, że nazwie faktem.
        return _o_tej_rzeczy(zdanie) and (o_pracy or _czeka_na_ok(zdanie))
    return o_pracy


def _jedno_polecenie(k: Kandydat, odp: dict) -> bool:
    """Rozstrzygnięcie po drugim pytaniu. Bez odpowiedzi zostaje pierwsze zdanie modelu, chyba że osoba sama mówi
    w cytacie „zawsze”."""
    from openkamil import uczenie

    if (drugie := _tak_nie(odp.get("jedno_polecenie"))) is not None:
        return drugie
    return k.jedno_polecenie and not uczenie.na_dluzej(k.cytat)


def _sprawdzone(
    model: Model, kandydaci: list[Kandydat], rozmowa: str, znane: Set[str], nowe: str = ""
) -> list[Kandydat]:
    """Przy pozycjach niepewnych (temat jak z pamięci, zgoda obok zasady, warunek jednego polecenia) model dostaje
    drugie pytanie: same słowa osoby, bez pamięci i bez treści wpisu. Wtedy nie ma skąd wziąć tematu, o którym nikt
    nie mówił."""
    kandydaci = [replace(k, jedno_polecenie=k.jedno_polecenie and not _zasada_osoby(k, nowe)) for k in kandydaci]
    w_rozmowie = pamiec_tekst.zbior(rozmowa)
    temat_niepewny = {
        i
        for i, k in enumerate(kandydaci[:MAX_NA_RAZ])
        if not k.tylko_zgoda
        and k.zastrzezone is False
        and (
            _o_zgodzie(k)
            or len((pamiec_tekst.zbior(k.tekst) - w_rozmowie) & znane) >= 2
            or (k.rzecz is not None and not padl(k.rzecz, rozmowa))
        )
    }
    raz_niepewne = {
        i
        for i, k in enumerate(kandydaci[:MAX_NA_RAZ])
        if not k.tylko_zgoda and k.zastrzezone is False and _o_jednym_niepewne(k, nowe)
    }
    niepewne = sorted(temat_niepewny | raz_niepewne)
    if not niepewne:
        return kandydaci
    cytaty = "\n".join(f"{nr}. {_WPIS.sub('', kandydaci[i].cytat)}" for nr, i in enumerate(niepewne, 1))
    odp = model(PROMPT_SPRAWDZENIA, f"Rozmowa:\n{rozmowa}\n\nCytaty:\n{cytaty}")
    odpowiedzi = {str(o.get("nr")).strip(". "): o for o in _pozycje(odp, "cytaty")}
    wynik = list(kandydaci)
    for nr, i in enumerate(niepewne, 1):
        k, o = kandydaci[i], odpowiedzi.get(str(nr), {})
        if i in raz_niepewne:
            k = wynik[i] = replace(k, jedno_polecenie=_jedno_polecenie(k, o))
        if i not in temat_niepewny:
            continue
        czego, zasada = _rzecz(o.get("czego")), _rzecz(o.get("zasada"))
        if czego and not padl(czego, rozmowa) and padl(czego, k.tekst):
            czego = k.cytat  # nazwał to samo co wpis, choć pamięci nie widział, tylko w innym języku niż rozmowa
        if _o_zgodzie(k) and padl(zasada, rozmowa) and _mowi_cos_wiecej(zasada, k, f"{czego} {o.get('zgoda') or ''}"):
            k = replace(k, tekst=zasada, cytat=zasada)
        # Bez odpowiedzi: „rzecz” z pierwszego pytania już się nie liczy, a gdy jej nie było, rozstrzyga kod.
        wynik[i] = replace(k, rzecz=czego if o or k.rzecz is not None else None)
    return wynik


def padl(cytat: str, rozmowa: str) -> bool:
    """Czy te słowa stoją w rozmowie; drobna różnica w odmianie nie szkodzi."""
    return _czesc(cytat, pamiec_tekst.zbior(rozmowa)) >= PROG_CYTATU


def znane_slowa(g: Gdzie, bez: Iterable[int] = ()) -> frozenset[str]:
    """Słowa wpisów, które są już w pamięci. `bez`: numery wpisów z tej samej pracy, bo te powstały z rozmowy."""
    pomin = set(bez)
    return frozenset(w for f in pamiec.fakty(g) if f.id not in pomin for w in pamiec_tekst.zbior(f.tekst))


def z_samej_pamieci(tekst: str, rozmowa: str, znane: Set[str]) -> bool:
    """Czy wpis ma więcej słów wziętych z innych wpisów w pamięci niż z rozmowy, czyli temat, którego w niej nie było."""
    wpis, watek = pamiec_tekst.zbior(tekst), pamiec_tekst.zbior(rozmowa)
    return len((wpis - watek) & znane) > len(wpis & watek)


def _prosi_o_zapis(k: Kandydat, nowe: str) -> bool:
    """Czy osoba w nowej wiadomości naprawdę napisała prośbę, na którą powołuje się model."""
    from openkamil import uczenie

    return uczenie.padlo(k.prosba_o_zapis, [_WPIS.sub("", nowe)])


def _objete(k: Kandydat, prosby: Iterable[Zastrzezenie]) -> bool:
    """Czy pozycja mówi o fragmencie, który model sam wskazał w prośbie „nie zapamiętuj”, choć przy pozycji
    odpowiedział „nie”. Fragment dużo dłuższy od cytatu to zwykle cała wiadomość, więc nic nie przesądza."""
    cytat = pamiec_tekst.zbior(k.cytat)
    for z in prosby:
        czego = pamiec_tekst.zbior(z.czego)
        if cytat and czego and len(czego) <= 2 * len(cytat) and len(cytat & czego) / len(cytat) >= 0.8:
            return True
    return False


def _zapomniany(g: Gdzie, k: Kandydat, zrodlo: Zrodlo | None, stan_na: datetime | None) -> WidokFaktu | None:
    """Ten sam wpis z tej rozmowy, który człowiek kazał zapomnieć już po tych słowach: automat go nie przywraca."""
    if stan_na is None:
        return None
    for f in pamiec.z_rozmowy(g, zrodlo or Zrodlo(), stany=(pamiec.ZAPOMNIANY,)):
        if pamiec._utc(f.zmieniono) >= pamiec._utc(stan_na) and pamiec_tekst.duplikat(f.tekst, k.tekst):
            return f
    return None


def zapisz(
    g: Gdzie,
    kandydaci: Iterable[Kandydat],
    *,
    nowe: str,
    caly: str = "",
    zrodlo: Zrodlo | None = None,
    slowa: Iterable[str] = (),
    stan_na: datetime | None = None,
    prosby: Iterable[Zastrzezenie] = (),
    miejsce: Miejsce | None = None,
    slowa_od: datetime | None = None,
) -> Wynik:
    """Zapis propozycji modelu według zasad z opisu modułu. Zakres: „zespół” przycięty przez `pamiec.zakres_zapisu`
    do kręgu osób, które widziały wątek. `stan_na`: kiedy padły ostatnie z tych słów. `prosby`: czego ludzie nie chcą
    w pamięci. `miejsce` i `slowa_od` (kiedy padły pierwsze z tych słów; bez tego `stan_na`): instrukcja tego kanału,
    także odwołana już po tych słowach, nie trafia do pamięci."""
    prosby = tuple(prosby)
    slowa = tuple(slowa)
    limit = LimitPrzegladu.dla(g)
    zapisane: list[WidokFaktu] = []
    odrzucone: list[tuple[str, str]] = []
    caly = f"{caly}\n{nowe}"
    znane = znane_slowa(g)  # przed tym przebiegiem
    for k in list(kandydaci)[:MAX_NA_RAZ]:
        k = replace(k, tekst=_ta_osoba(k.tekst), kto=_ta_osoba(k.kto) if k.kto else None)
        if k.rodzaj not in RODZAJE:
            odrzucone.append((k.tekst, f"nieznany rodzaj {k.rodzaj!r}"))
            continue
        if not k.tekst:
            continue
        if k.rodzaj == "ustalenie" and (k.kto or "").upper() == ASYSTENT:
            odrzucone.append((k.tekst, "zlecenie dla Kamila, nie obietnica"))
            continue
        if k.zastrzezone or _objete(k, prosby):
            odrzucone.append((k.tekst, ZASTRZEZONE))
            continue
        if k.obiecane:
            odrzucone.append((k.tekst, OBIECANE))
            continue
        if k.gdzie_indziej:
            odrzucone.append((k.tekst, WSKAZANE))
            continue
        if k.jedno_polecenie and not _prosi_o_zapis(k, nowe):
            odrzucone.append((k.tekst, JEDNO_POLECENIE))
            continue
        if k.zastrzezone is None:
            odrzucone.append((k.tekst, "nie wiadomo, czy osoba chce to w pamięci"))
            continue
        if (powod := _z_rozmowy(k, nowe, caly, stan_na) or _o_czym(k, caly, znane)) is not None:
            odrzucone.append((k.tekst, powod))
            continue
        if (wpis := _juz_zapisane(g, k, stan_na)) is not None:
            odrzucone.append((k.tekst, f"już zapisane w tym zleceniu [{wpis.id}]"))
            continue
        if not _prosi_o_zapis(k, nowe) and (byl := _zapomniany(g, k, zrodlo, stan_na)) is not None:
            odrzucone.append((k.tekst, f"człowiek kazał to zapomnieć [{byl.id}]"))
            continue
        if instrukcja_kanalu.powtorzona(g, miejsce, k.tekst, slowa_od or stan_na):
            odrzucone.append((k.tekst, "zasada kanału: jej miejsce to instrukcja kanału"))
            continue
        zakres, _ = pamiec.zakres_zapisu(g, "zespol", slowa[:1])  # zapis automatyczny: tylko prośba z tej wiadomości
        z = zrodlo or Zrodlo()
        opis = f"z rozmowy {datetime.now(UTC):%Y-%m-%d}: „{k.cytat[:160]}”"
        try:
            f = pamiec.zapisz_fakt(
                g,
                k.tekst,
                zakres,
                rodzaj=k.rodzaj,
                temat=k.temat,
                encje=k.encje,
                zrodlo=Zrodlo(z.kanal, z.miejsce, z.autor, opis, wlasne=z.wlasne),
                kto_obiecal=k.kto if k.rodzaj == "ustalenie" else None,
                termin=k.termin if k.rodzaj == "ustalenie" else None,
                limit=limit,
                stan_na=stan_na,
            )
        except BladPamieci as e:
            odrzucone.append((k.tekst, str(e)))
            continue
        zapisane.append(f)
    return Wynik(True, zapisane, odrzucone)


Model = Callable[[str, str], str]  # (instrukcja, wiadomość) -> odpowiedź modelu


def wyciagnij(
    g: Gdzie,
    model: Model,
    *,
    tlo: str,
    nowe: str,
    miejsce: Miejsce | None = None,
    zrodlo: Zrodlo | None = None,
    slowa: Iterable[str] = (),
    stan_na: datetime | None = None,
    swieze_od: datetime | None = None,
    odpowiedz: str = "",
    slowa_od: datetime | None = None,
) -> Wynik:
    """Jeden przebieg: model proponuje, kod sprawdza i zapisuje. Błąd modelu albo zły JSON: `ok=False`.
    Gdy model pominie „nie_zapamietywac”, pytamy go jeszcze raz; bez odpowiedzi pozycja nie trafia do pamięci.
    `odpowiedz`: co Kamil odpisał na te wiadomości; pamięć nie może temu przeczyć."""
    wpisy = swieze(g, zrodlo, f"{tlo}\n{nowe}", od=swieze_od)
    tresc = wiadomosc(g, tlo, nowe, miejsce=miejsce, z_rozmowy=wpisy, odpowiedz=odpowiedz)
    odp = model(PROMPT_WYCIAGANIA, tresc)
    kandydaci = parsuj(odp)
    if kandydaci is not None and not _pelna(odp, kandydaci, wpisy):
        druga = model(PROMPT_WYCIAGANIA, f"{tresc}\n\n{BEZ_ODPOWIEDZI}")
        if (nowi := parsuj(druga)) is not None:
            odp, kandydaci = druga, nowi
    if kandydaci is None:
        log.warning("wyciąganie wiedzy: odpowiedź modelu to nie JSON")
        return Wynik(False, [], [])
    prosby = zastrzezenia(odp)
    usuniete = _usun(g, wpisy, o_wpisach(odp), prosby, _ludzi(f"{tlo}\n{nowe}"))
    rozmowa = f"{_bez_konta(g, _skrot_tla(tlo))}\n{_bez_konta(g, nowe)}".strip()
    kandydaci = _sprawdzone(model, kandydaci, rozmowa, znane_slowa(g), _bez_konta(g, nowe))
    w = zapisz(
        g,
        kandydaci,
        nowe=nowe,
        caly=tlo,
        zrodlo=zrodlo,
        slowa=slowa,
        stan_na=stan_na,
        prosby=prosby,
        miejsce=miejsce,
        slowa_od=slowa_od,
    )
    w.usuniete = usuniete
    log.info(
        "wiedza z rozmowy: zapisano %d, odrzucono %d, usunięto na prośbę %d",
        len(w.zapisane),
        len(w.odrzucone),
        len(usuniete),
    )
    return w


def _pelna(odp: str, kandydaci: list[Kandydat], wpisy: list[WidokFaktu]) -> bool:
    """Czy model odpowiedział o każdej pozycji i każdym świeżym wpisie, czy osoba chce je w pamięci."""
    o = o_wpisach(odp)
    return all(k.zastrzezone is not None for k in kandydaci) and all(o.get(f.id) is not None for f in wpisy)


def _usun(
    g: Gdzie, wpisy: list[WidokFaktu], odpowiedzi: dict[int, bool | None], prosby: list[Zastrzezenie], ludzie: str
) -> tuple[int, ...]:
    """Świeże wpisy, których osoba nie chce w pamięci. Tylko te pokazane modelowi i tylko gdy słowa takiej prośby
    naprawdę padły: sama pomyłka modelu nie usunie wiedzy."""
    slowa = pamiec_tekst.zbior(ludzie)
    if not any(_czesc(z.prosba, slowa) >= PROG_CYTATU for z in prosby):
        return ()
    usuniete = []
    for f in wpisy:
        if odpowiedzi.get(f.id):
            try:
                pamiec.wycofaj(g, f.id)
            except BladPamieci:
                continue  # ktoś usunął go w międzyczasie
            usuniete.append(f.id)
    return tuple(usuniete)


def _kawalki(linie: list[str], rozmiar: int = MAX_NOWEGO) -> list[str]:
    kawalki, biezacy = [], ""
    for linia in linie:
        if biezacy and len(biezacy) + len(linia) > rozmiar:
            kawalki.append(biezacy)
            biezacy = ""
        biezacy = f"{biezacy}\n{linia}" if biezacy else linia[:rozmiar]
    return [*kawalki, biezacy] if biezacy else kawalki


def przenies_przed_wygasnieciem(miejsce, *, model: Model | None = None, osoba: str | None = None) -> bool:  # noqa: ANN001
    """Przed skasowaniem surowego zapisu wątku: przenosi z niego trwałą wiedzę do pamięci (pamięć nie wygasa).

    Zwraca True, gdy wątek można skasować: wiedza przeniesiona albo nie było czego przenosić. False: przebieg się
    nie udał (brak konta AI, konto zajęte, zła odpowiedź); kasowanie ma poczekać do następnej próby.
    `osoba`: czyja pamięć przy rozmowie prywatnej (domyślnie osoba, która prowadziła wątek)."""
    from openkamil.db.polaczenie import sesja
    from openkamil.kanaly import slack_rozmowa
    from openkamil.rozmowa import dziennik, przytoczone

    with sesja() as s:
        wpisy = dziennik.historia(s, miejsce)
        prowadzi = dziennik.zlecajacy(s, miejsce)
        zamkniety = dziennik.zamkniety(s, miejsce)
        slowa_od, stan_na = dziennik.kiedy_pisali(s, miejsce)
    ludzi = [w for w in wpisy if not w.od_kamila and not w.usunieta and w.tekst.strip()]
    if not ludzi:
        return True
    autor = prowadzi or ludzi[0].autor or "?"
    prywatna = miejsce.kanal == "slack" and slack_rozmowa.prywatna(miejsce.rozmowa)
    if zamkniety and {w.autor for w in ludzi} <= {autor}:
        prywatna = True  # rozmowa jeden na jeden (np. czat prywatny w Teams) albo pisała tylko jedna osoba
    widzowie = None
    if not prywatna and (zamkniety or prowadzi is None):
        # Nie wiadomo, kto widział wątek, albo rozmowa jest zamknięta: wiedza tylko dla osób, które w nim pisały.
        widzowie = tuple(sorted({f"{miejsce.kanal}:{miejsce.zespol}:{w.autor}" for w in ludzi if w.autor}))
    g = Gdzie(
        osoba or f"{miejsce.kanal}:{miejsce.zespol}:{autor}",
        f"{miejsce.kanal}:{miejsce.zespol}",
        autor=autor,
        prywatna=prywatna,
        widzowie=widzowie,
    )
    if model is None:
        from openkamil import wykonawca

        model = partial(wykonawca.zapytaj_krotko, kanal=miejsce.kanal)
    zrodlo = Zrodlo(miejsce.kanal, f"{miejsce.rozmowa}/{miejsce.watek}", None, None)
    slowa = przytoczone.slowa(w.tekst for w in reversed(ludzi) if w.autor == autor)
    odpowiedzi = "\n".join(w.tekst.strip()[:500] for w in wpisy if w.od_kamila and not w.usunieta)
    start = datetime.now(UTC)
    wczesniej: list[str] = []
    try:
        # Prośba „nie zapamiętuj” bywa w innej części wątku niż to, czego dotyczy: kolejna część dostaje poprzednie
        # jako tło i widzi wpisy, które z nich powstały.
        for kawalek in _kawalki([f"[{w.autor or '?'}] {w.tekst}" for w in ludzi]):
            if not wyciagnij(
                g,
                model,
                tlo="\n".join(wczesniej),
                nowe=kawalek,
                miejsce=miejsce,
                zrodlo=zrodlo,
                slowa=slowa,
                stan_na=stan_na,
                swieze_od=start,
                odpowiedz=odpowiedzi,
                slowa_od=slowa_od,
            ).ok:
                return False
            wczesniej.append(kawalek)
    except Exception:
        log.exception("przeniesienie wiedzy przed wygaśnięciem wątku")
        return False
    return True
