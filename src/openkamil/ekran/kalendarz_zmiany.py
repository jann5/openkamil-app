"""Zmiany w Kalendarzu na Macu właściciela: jedno wydarzenie albo cała lista z jednego wywołania, na jednej karcie.

Zanim powstanie karta, program zagląda do kalendarza. Dzięki temu:
- karta mówi zwykłymi słowami, którego wydarzenia dotyczy, jak było i jak będzie, a nie podaje technicznego numeru,
- brak zgody macOS, zła nazwa kalendarza i kalendarz tylko do odczytu wychodzą od razu, nie po kliknięciu,
- to, co już jest w kalendarzu, nie trafia tam drugi raz (np. gdy z ośmiu wizyt weszło pięć i lista idzie jeszcze raz),
- nakładające się terminy są nazwane na karcie.

Usuwanie zawsze czeka na kliknięcie. W wydarzeniu cyklicznym zmiana dotyczy tylko wskazanego dnia, chyba że osoba chce
także wszystkich następnych.
"""

from __future__ import annotations

import re
import subprocess  # noqa: S404 - tylko /usr/bin/osascript ze stałym skryptem
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from openkamil import karta_zbiorcza, zgody
from openkamil.dwa_teksty import BladDzialania
from openkamil.ekran import mac_apki
from openkamil.ekran import zgody_mac as zm
from openkamil.ekran.narzedzia_ekranu import brak_zgody
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz, termin_wydarzenia, wersja, z_przekladem
from openkamil.karta_zbiorcza import KLUCZ
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NARAZ = 100
NAZWANYCH = 10
GDZIE = "Kalendarz na tym Macu"
DNI = ("pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz.")
AKCJE = {
    "dodaj": "Dodać do kalendarza",
    "zmien": "Zmienić w kalendarzu",
    "usun": "Usunąć z kalendarza",
    "zapros": "Wysłać zaproszenia na",
}
GRUPY = (
    ("usun", "Do usunięcia ({}):"),
    ("dodaj", "Nowe ({}):"),
    ("zmien", "Zmiany ({}):"),
    ("zapros", "Zaproszenia ({}):"),
)
NIE_DLA_GOSCI = {"akcja", "id", "dalsze", "przypomnienie", "kalendarz"}  # same takie zmiany widzi tylko właściciel
ZNAK = "#"  # id wydarzenia cyklicznego: „numer#początek”, bo wszystkie powtórzenia mają w macOS ten sam numer

_WSPOLNE = (
    'ObjC.import("EventKit"); ObjC.import("Contacts");'
    + mac_apki._STAN
    + """
function data(x) { return $.NSDate.dateWithTimeIntervalSince1970(x); }
function pusty(x) { return !x || x.isNil(); }
function znajdz(s, id, od) {
  if (od === null || od === undefined) {
    var e = s.calendarItemWithIdentifier(id);
    return pusty(e) ? null : e;
  }
  var w = s.eventsMatchingPredicate(s.predicateForEventsWithStartDateEndDateCalendars(data(od - 1), data(od + 1), $()));
  for (var i = 0; i < w.count; i++) {
    var x = w.objectAtIndex(i);
    if (napis(x.calendarItemIdentifier) === id && Math.abs(x.startDate.timeIntervalSince1970 - od) < 1) return x;
  }
  return null;
}
function goscie(e) {
  var u = e.attendees, w = [];
  if (!pusty(u)) for (var i = 0; i < u.count; i++) {
    var o = u.objectAtIndex(i), adres = pusty(o.URL) ? "" : napis(o.URL.absoluteString).replace(/^mailto:/i, "");
    if (!o.isCurrentUser) w.push(adres.indexOf("@") > 0 ? adres : napis(o.name) || adres);
  }
  return w;
}
function opis(e) {
  return { id: napis(e.calendarItemIdentifier), tytul: napis(e.title), od: e.startDate.timeIntervalSince1970,
           do: e.endDate.timeIntervalSince1970, caly_dzien: e.allDay, miejsce: napis(e.location),
           kalendarz: napis(e.calendar.title), zapis: e.calendar.allowsContentModifications,
           powtarza: e.hasRecurrenceRules, goscie: goscie(e) };
}
"""
)

_SPRAWDZ = (
    _WSPOLNE
    + """
function run(argv) {
  var a = JSON.parse(argv[0]), st = stan("k");
  if (st !== 3) return JSON.stringify({ stan: st });
  var s = $.EKEventStore.alloc.init, kal = s.calendarsForEntityType(0), lista = [];
  for (var i = 0; i < kal.count; i++) {
    var c = kal.objectAtIndex(i);
    lista.push({ nazwa: napis(c.title), zapis: c.allowsContentModifications });
  }
  var jest = a.id.map(function (x) { var e = znajdz(s, x.id, x.od); return e ? opis(e) : null; });
  var obok = a.okna.map(function (o) {
    var w = s.eventsMatchingPredicate(s.predicateForEventsWithStartDateEndDateCalendars(data(o[0]), data(o[1]), $()));
    var wynik = [];
    for (var i = 0; i < w.count && i < 200; i++) wynik.push(opis(w.objectAtIndex(i)));
    return wynik;
  });
  var dom = s.defaultCalendarForNewEvents;
  return JSON.stringify({ kalendarze: lista, jest: jest, obok: obok, domyslny: pusty(dom) ? "" : napis(dom.title) });
}
"""
)

_ZAPISZ = (
    _WSPOLNE
    + """
function run(argv) {
  var a = JSON.parse(argv[0]), st = stan("k");
  if (st !== 3) return JSON.stringify({ stan: st });
  var s = $.EKEventStore.alloc.init, e, blad = Ref(), zakres = a.dalsze ? 1 : 0;
  if (a.id) {
    e = znajdz(s, a.id, a.wystapienie);
    if (!e) return JSON.stringify({ blad: "nie ma już tego wydarzenia" });
    if (a.bylo_od !== undefined && Math.abs(e.startDate.timeIntervalSince1970 - a.bylo_od) >= 1)
      return JSON.stringify({ blad: "to wydarzenie ma już inny termin niż na karcie, więc nic nie zmieniłem" });
  } else {
    e = $.EKEvent.eventWithEventStore(s);
    e.calendar = s.defaultCalendarForNewEvents;
  }
  if (a.akcja === "usun") {
    var skad = napis(e.calendar.title);
    if (!s.removeEventSpanCommitError(e, zakres, true, blad)) return JSON.stringify({ blad: napis(blad[0].localizedDescription) });
    return JSON.stringify({ id: a.id, uid: "", kalendarz: skad });
  }
  if (a.kalendarz) {
    var kal = s.calendarsForEntityType(0), c = null;
    for (var i = 0; i < kal.count; i++) {
      var k = kal.objectAtIndex(i);
      if (napis(k.title) === a.kalendarz && (!c || k.allowsContentModifications)) c = k;
    }
    if (!c) return JSON.stringify({ blad: "nie ma kalendarza " + a.kalendarz });
    e.calendar = c;
  }
  if (a.tytul !== undefined) e.title = a.tytul;
  if (a.od !== undefined) e.startDate = data(a.od);
  if (a.do !== undefined) e.endDate = data(a.do);
  if (a.caly_dzien !== undefined) e.allDay = a.caly_dzien;
  if (a.miejsce !== undefined) e.location = a.miejsce;
  if (a.notatki !== undefined) e.notes = a.notatki;
  if (a.przypomnienie !== undefined) e.alarms = $([$.EKAlarm.alarmWithRelativeOffset(-60 * a.przypomnienie)]);
  if (a.co !== undefined) {
    var koniec = a.co.do ? $.EKRecurrenceEnd.recurrenceEndWithEndDate(data(a.co.do)) : $();
    e.addRecurrenceRule($.EKRecurrenceRule.alloc.initRecurrenceWithFrequencyIntervalEnd(a.co.rodzaj, a.co.ile, koniec));
  }
  if (a.akcja !== "zapros" && !s.saveEventSpanCommitError(e, zakres, true, blad)) return JSON.stringify({ blad: napis(blad[0].localizedDescription) });
  return JSON.stringify({ id: napis(e.calendarItemIdentifier), uid: napis(e.calendarItemExternalIdentifier),
                          kalendarz: napis(e.calendar.title) });
}
"""
)

# Zaproszeni: program Kalendarz (EventKit nie dopisuje uczestników). Wydarzenie po identyfikatorze iCalendar.
_ZAPROS = """
on run argv
  set u to item 1 of argv
  tell application id "com.apple.iCal"
    repeat with c in calendars
      set w to (every event of c whose uid is u)
      if (count of w) > 0 then
        set ev to item 1 of w
        repeat with i from 2 to count of argv
          make new attendee at end of attendees of ev with properties {email:(item i of argv)}
        end repeat
        return "ok"
      end if
    end repeat
  end tell
  return "brak"
end run
"""


# --- czas i powtarzanie -----------------------------------------------------------------------------------------------
def kiedy(w: dict) -> Dwujezyczny:
    """„wt. 22.12.2026, 10:00–11:00”: dzień tygodnia pozwala człowiekowi od razu zauważyć pomyloną datę."""
    t = _kiedy(w)
    return z_przekladem(t, termin_wydarzenia(t) or t)


def _godziny(w: dict) -> Dwujezyczny:
    """Sama pora wydarzenia, bez pierwszego dnia."""
    t = kiedy(w)
    return z_przekladem(t.split(", ", 1)[-1], t.en.split(", ", 2)[-1])


def _kiedy(w: dict) -> str:
    od, do = (datetime.fromtimestamp(w[k]).astimezone() for k in ("od", "do"))

    def dzien(t: datetime) -> str:
        return f"{DNI[t.weekday()]} {t:%d.%m.%Y}"

    if w.get("caly_dzien"):
        ostatni = do - timedelta(seconds=1)  # północ to koniec poprzedniego dnia
        zakres = dzien(od) if ostatni.date() <= od.date() else f"{dzien(od)} – {dzien(ostatni)}"
        return f"{zakres}, cały dzień"
    if od.date() == do.date():
        return f"{dzien(od)}, {od:%H:%M}–{do:%H:%M}"
    return f"{dzien(od)}, {od:%H:%M} – {dzien(do)}, {do:%H:%M}"


_CO_ILE = re.compile(
    r"(codziennie|co\s+(?:(\d{1,2})\s+)?(dzie[nń]|dni|tydzie[nń]|tygodni\w*|miesi[aą]c\w*|miesi[eę]cy|rok\w?|lata?))"
)
_RODZAJ = {"d": 0, "t": 1, "m": 2, "r": 3, "l": 3}


def _powtarzanie(co: str, do: str | None) -> dict:
    m = _CO_ILE.fullmatch(" ".join(co.lower().split()))
    if m is None or int(m.group(2) or 1) == 0:
        raise BladPamieci(
            "powtarzaj: codziennie, co tydzień, co 2 tygodnie, co miesiąc albo co rok. Dla kilku dni w tygodniu dodaj "
            "osobne wydarzenie na każdy dzień, każde z „co tydzień”"
        )
    d = {"rodzaj": 0 if m.group(1) == "codziennie" else _RODZAJ[m.group(3)[0]], "ile": int(m.group(2) or 1)}
    if do:
        dzien = mac_apki._czas(do, "powtarzaj_do").replace(hour=0, minute=0, second=0, microsecond=0)
        d["do"] = _przesun(dzien, timedelta(days=1, seconds=-1)).timestamp()
    return d


def _przesun(t: datetime, o: timedelta) -> datetime:
    """Tak liczy kalendarz: doba w dniu zmiany czasu ma 23 albo 25 godzin, a „tydzień później o 10:00” to nadal 10:00."""
    return (t.astimezone().replace(tzinfo=None) + o).astimezone()


def _bez_godziny(s: object) -> bool:
    return len(str(s).strip()) <= len("2026-12-22")


def _czas_wydarzenia(a: dict, bylo: dict | None) -> dict:
    """Początek, koniec i „cały dzień” po zmianie. Sam nowy początek przesuwa całe wydarzenie, z tą samą długością."""
    d: dict = {}
    if a.get("caly_dzien") is not None:
        d["caly_dzien"] = bool(a["caly_dzien"])
    elif a.get("od") and bylo and bylo["caly_dzien"] and not _bez_godziny(a["od"]):
        d["caly_dzien"] = False  # wydarzenie całodniowe dostało godzinę
    caly = d.get("caly_dzien", bool(bylo and bylo["caly_dzien"]))
    if a.get("od"):
        d["od"] = mac_apki._czas(a["od"], "od").timestamp()
    if a.get("do"):
        do = mac_apki._czas(a["do"], "do")
        if caly and (do.hour, do.minute) == (0, 0):
            do = _przesun(do, timedelta(days=1, seconds=-1))  # „urlop do 24.12” obejmuje też 24.12
        d["do"] = do.timestamp()
    elif "od" in d:
        dlugosc = timedelta(days=1, seconds=-1) if caly else timedelta(hours=1)
        if bylo and bool(bylo["caly_dzien"]) == caly:
            b_od, b_do = (datetime.fromtimestamp(bylo[k]) for k in ("od", "do"))
            dlugosc = b_do - b_od
        d["do"] = _przesun(datetime.fromtimestamp(d["od"]), dlugosc).timestamp()
    od = d.get("od", bylo["od"] if bylo else None)
    if "do" in d and od is not None and d["do"] <= od:
        raise BladPamieci("„do” musi być po „od”")
    return d


# --- z argumentów do listy zmian ----------------------------------------------------------------------------------------
def _adresy(a: dict) -> list[str]:
    adresy = [x.strip() for x in str(a.get("zaproszeni") or "").replace(";", ",").split(",") if x.strip()]
    for x in adresy:
        if "@" not in x or " " in x:
            raise BladPamieci(f"„{x}” to nie adres e-mail. Zaproszeni: adresy oddzielone przecinkami")
    return adresy


def _id(s: str) -> dict:
    """Numer z mac_kalendarz; przy cyklicznym także początek tego jednego powtórzenia."""
    numer, _, od = str(s).strip().partition(ZNAK)
    try:
        return {"id": numer, "od": float(od) if od else None}
    except ValueError:
        raise BladPamieci("id przepisz dokładnie z mac_kalendarz") from None


def _jedno(a: dict) -> dict:
    """Sprawdzone pola jednego wydarzenia, jeszcze bez zaglądania do kalendarza."""
    a = {k: v for k, v in a.items() if v is not None and v != ""}
    if nieznane := set(a) - set(POLA):
        raise BladPamieci(f"nieznane pola: {', '.join(sorted(map(str, nieznane)))}; znane: {', '.join(POLA)}")
    akcja = a.setdefault("akcja", "zmien" if a.get("id") else "dodaj")
    if akcja not in AKCJE:
        raise BladPamieci("akcja: dodaj, zmien, usun albo zapros")
    if akcja == "dodaj" and not (a.get("tytul") and a.get("od")):
        raise BladPamieci("do nowego wydarzenia podaj co najmniej tytul i od")
    if akcja == "dodaj" and a.get("id"):
        raise BladPamieci("nowe wydarzenie nie ma id; istniejące zmienia akcja=zmien")
    if akcja != "dodaj" and not a.get("id"):
        raise BladPamieci("podaj id wydarzenia z mac_kalendarz")
    if akcja == "usun":  # reszta pól niczego tu nie zmienia, a na karcie wyglądałaby jak zmiana
        return {k: a[k] for k in ("akcja", "id", "dalsze") if k in a}
    if akcja == "zapros":
        a = {k: a[k] for k in ("akcja", "id", "zaproszeni") if k in a}
    if akcja == "zmien" and not set(a) - {"akcja", "id", "dalsze"}:
        raise BladPamieci(
            "nic do zmiany: podaj tytul, od, do, miejsce, notatki, kalendarz, przypomnienie albo caly_dzien"
        )
    if akcja == "zapros" and not _adresy(a):
        raise BladPamieci("podaj zaproszeni: adresy e-mail oddzielone przecinkami")
    if a.get("powtarzaj") and akcja != "dodaj":
        raise BladPamieci("powtarzaj działa przy nowym wydarzeniu: usuń stare i dodaj nowe z powtarzaj")
    if a.get("powtarzaj_do") and not a.get("powtarzaj"):
        raise BladPamieci("powtarzaj_do wymaga powtarzaj, np. co tydzień")
    if "przypomnienie" in a:
        try:
            a["przypomnienie"] = int(a["przypomnienie"])
            if a["przypomnienie"] < 0:
                raise ValueError
        except (TypeError, ValueError):
            raise BladPamieci("przypomnienie: liczba minut przed początkiem, np. 60") from None
    if a.get("powtarzaj"):
        _powtarzanie(str(a["powtarzaj"]), a.get("powtarzaj_do"))
    _adresy(a)
    if akcja == "dodaj":
        _czas_wydarzenia(a, None)
    return a


def _wszystkie(a: dict) -> list[dict]:
    """Lista z wywołania. Pola obok listy (np. kalendarz) obowiązują każde wydarzenie, które nie ma własnego."""
    lista = a.get("wydarzenia")
    if lista is None:
        return [_jedno(a)]
    wspolne = {k: v for k, v in a.items() if k != "wydarzenia"}
    if not lista or not all(isinstance(x, dict) for x in lista):
        raise BladPamieci('wydarzenia: lista obiektów, np. [{"tytul": "Wizyta", "od": "2026-12-22T10:00"}]')
    if len(lista) > NARAZ:
        raise BladPamieci(
            f"najwyżej {NARAZ} wydarzeń naraz; resztę podaj w następnym wywołaniu, trafi na tę samą kartę"
        )
    gotowe, zle = [], []
    for i, x in enumerate(lista, start=1):
        try:
            gotowe.append(_jedno({**wspolne, **x}))
        except BladPamieci as e:
            zle.append(f"{i}. „{x.get('tytul') or x.get('id') or 'bez tytułu'}”: {str(e).rstrip('.')}")
    _razem_bledy(zle)
    return gotowe


def _razem_bledy(zle: list[str]) -> None:
    if zle:
        reszta = f"; i {len(zle) - NAZWANYCH} dalszych" if len(zle) > NAZWANYCH else ""
        raise BladPamieci("; ".join(zle[:NAZWANYCH]) + reszta)


def _kalendarz(nazwa: str, kalendarze: list[dict]) -> str:
    pasuja = [k for k in kalendarze if k["nazwa"].casefold() == nazwa.strip().casefold()]
    dobre = [k["nazwa"] for k in kalendarze if k["zapis"]]
    if any(k["zapis"] for k in pasuja):
        return next(k["nazwa"] for k in pasuja if k["zapis"])
    co = f"kalendarz „{nazwa}” jest tylko do odczytu" if pasuja else f"nie ma kalendarza „{nazwa}”"
    raise BladPamieci(f"{co}. Zapisać można w: {', '.join(dobre) or 'żadnym'}")


def _obok(w: dict, inne: list[dict]) -> list[str]:
    """Wydarzenia z tego samego czasu; całodniowe (urodziny, święta) niczego nie zajmują."""
    if w.get("caly_dzien"):
        return []
    return [
        polacz(x["tytul"] or dwa("bez tytułu"), " (", _godziny(x), ")")
        for x in inne
        if not x.get("caly_dzien") and x["od"] < w["do"] and w["od"] < x["do"]
    ]


def _to_samo(a: dict, b: dict) -> bool:
    return abs(a["od"] - b["od"]) < 1 and " ".join(a["tytul"].casefold().split()) == " ".join(
        b["tytul"].casefold().split()
    )


def _przygotuj(lista: list[dict]) -> tuple[list[dict], list[str]]:
    """Pozycje karty i nazwy tego, co już jest w kalendarzu. Do kalendarza zaglądamy raz, choćby wydarzeń było sto."""
    numery = [_id(a["id"]) if a.get("id") else None for a in lista]
    nowe = {i: _czas_wydarzenia(a, None) for i, a in enumerate(lista) if a["akcja"] == "dodaj"}
    pytaj = {"id": [x for x in numery if x], "okna": [[nowe[i]["od"], nowe[i]["do"]] for i in nowe]}
    w = mac_apki._uruchom(_SPRAWDZ, pytaj, zm.KALENDARZ)
    jest = iter(w["jest"])
    stare = [next(jest) if x else None for x in numery]
    obok = dict(zip(nowe, w["obok"], strict=True))
    zle: list[str] = []
    for i, (a, b) in enumerate(zip(lista, stare, strict=True)):
        nazwa = f"{i + 1}. „{a.get('tytul') or (b or {}).get('tytul') or a.get('id')}”: " if len(lista) > 1 else ""
        try:
            a.pop("_domyslny", None)
            if a["akcja"] == "dodaj" and not a.get("kalendarz") and w.get("domyslny"):
                a["_domyslny"] = w["domyslny"]  # tu trafi, gdy nikt nie podał kalendarza: zgoda ma znać to miejsce
            if a.get("kalendarz"):
                a["kalendarz"] = _kalendarz(str(a["kalendarz"]), w["kalendarze"])
            if a.get("id"):
                nowe[i] = _istniejace(a, b)
        except BladPamieci as e:
            zle.append(nazwa + str(e).rstrip("."))
    _razem_bledy(zle)
    przesuniete = [i for i in nowe if lista[i]["akcja"] == "zmien" and {"od", "do"} & set(nowe[i])]
    if przesuniete:  # nowy termin znamy dopiero po odczytaniu starego
        okna = [[(stare[i] or {}) | nowe[i]] for i in przesuniete]
        w = mac_apki._uruchom(_SPRAWDZ, {"id": [], "okna": [[x["od"], x["do"]] for [x] in okna]}, zm.KALENDARZ)
        obok |= dict(zip(przesuniete, w["obok"], strict=True))
    return _pozycje(lista, stare, nowe, obok)


def _istniejace(a: dict, b: dict | None) -> dict:
    if b is None:
        raise BladPamieci(
            "nie ma wydarzenia o tym id. Znajdź je przez mac_kalendarz (szukaj) i przepisz id w całości, razem z tym, "
            f"co stoi po {ZNAK}"
        )
    if b["powtarza"] and ZNAK not in str(a["id"]) and a["akcja"] != "zapros":
        raise BladPamieci(
            f"to wydarzenie się powtarza: podaj id tego dnia z mac_kalendarz, razem z tym, co stoi po {ZNAK}"
        )
    if not b["zapis"]:
        raise BladPamieci(f"„{b['tytul']}” jest w kalendarzu „{b['kalendarz']}”, który jest tylko do odczytu")
    return _czas_wydarzenia(a, b) if a["akcja"] == "zmien" else {}


def _pozycje(
    lista: list[dict], stare: list[dict | None], nowe: dict[int, dict], obok: dict[int, list[dict]]
) -> tuple[list[dict], list[str]]:
    # Stary termin tych wydarzeń się zwolni: niczego nie zajmują.
    zwolnione = [(x["id"], x["od"]) for i, x in enumerate(stare) if x and (i in obok or lista[i]["akcja"] == "usun")]
    poz, juz, w_liscie = [], [], []
    po_zmianie: dict[str, dict] = {}  # zaproszenie na wydarzenie przesuwane na tej samej karcie pokazuje nowy termin
    for i, a in enumerate(lista):
        b = stare[i]
        teraz = {"tytul": "", "caly_dzien": False, **(b or {}), **nowe.get(i, {})}
        teraz["tytul"] = str(a.get("tytul") or teraz["tytul"])
        sasiedzi = [x for x in obok.get(i, []) if (x["id"], x["od"]) not in zwolnione]
        if a["akcja"] == "dodaj" and any(_to_samo(teraz, x) for x in [*obok[i], *w_liscie]):
            juz.append(f"{teraz['tytul']}, {kiedy(teraz)}")
            continue
        arg = {k: v for k, v in a.items() if k not in ("od", "do", "caly_dzien")}
        arg |= {"_czas": nowe.get(i, {}), "_bylo": b}
        if (goscie := (b or {}).get("goscie")) and (
            a["akcja"] == "usun" or a["akcja"] == "zmien" and set(a) - NIE_DLA_GOSCI
        ):
            arg["_odbiorcy"] = goscie  # z tego pola zgoda na całe zadanie wie, że zmiana wyjdzie do ludzi
        if a["akcja"] == "zapros":
            arg["_bylo"] = po_zmianie.get(a["id"], b)
        elif a["akcja"] == "zmien":
            po_zmianie[a["id"]] = teraz
        if i in obok and (zajete := _obok(teraz, sasiedzi + w_liscie)):
            arg["_zajete"] = zajete[:3]
        if a["akcja"] == "dodaj" and teraz["do"] < datetime.now().timestamp():
            arg["_minelo"] = True
        if a["akcja"] != "usun" and i in obok:
            w_liscie.append({**teraz, "id": ""})
        poz.append(_pozycja(arg))
    return poz, juz


# --- co widzi człowiek -------------------------------------------------------------------------------------------------
def _teraz(a: dict) -> dict:
    """Wydarzenie po zmianie, a przy usuwaniu i zaproszeniach takie, jakie jest."""
    w = {**(a.get("_bylo") or {}), **a["_czas"]}
    return {**w, "tytul": a.get("tytul") or w.get("tytul") or dwa("bez tytułu")}


def _nazwa(a: dict) -> str:
    b = a.get("_bylo") or _teraz(a)
    return polacz(b["tytul"] or dwa("bez tytułu"), ", ", kiedy(b))


def _goscie(a: dict) -> str:
    """Komu kalendarz może sam wysłać tę zmianę: człowiek ma to wiedzieć, zanim kliknie."""
    ile = len(kto := a.get("_odbiorcy") or [])
    if not ile:
        return ""
    dalsi = [dwa(" i jeszcze {}", ile - NAZWANYCH)] if ile > NAZWANYCH else []
    return dwa("Są zaproszeni ({}): kalendarz może im o tym napisać", polacz(", ".join(kto[:NAZWANYCH]), *dalsi))


def _uwagi(a: dict) -> list[str]:
    t = [g] if (g := _goscie(a)) else []
    if a.get("_zajete"):
        t.append(dwa("W tym czasie jest już: {}", polacz(*a["_zajete"], sep="; ")))
    if a.get("_minelo"):
        t.append(dwa("Ten termin już minął"))
    if (a.get("_bylo") or {}).get("powtarza") and a["akcja"] != "zapros":
        t.append(
            dwa("Powtarza się: dotyczy tego dnia i wszystkich następnych")
            if a.get("dalsze")
            else dwa("Powtarza się: dotyczy tylko tego dnia")
        )
    return t


def _szczegoly(a: dict) -> list[str]:
    """Pola, które człowiek podał albo zmienia, poza tytułem i czasem."""
    b = a.get("_bylo")
    if b and a["akcja"] in ("usun", "zapros"):  # człowiek ma poznać, o które wydarzenie chodzi
        a = {**a, "miejsce": b["miejsce"], "kalendarz": b["kalendarz"]}
    t = [
        dwa(n, a[k])
        for k, n in (("miejsce", "Miejsce: {}"), ("kalendarz", "Kalendarz: {}"), ("notatki", "Notatki: {}"))
        if a.get(k)
    ]
    if "przypomnienie" in a:
        t.append(dwa("Przypomnienie: {}", _wczesniej(a["przypomnienie"])))
    if a.get("powtarzaj"):
        co = z_przekladem(str(a["powtarzaj"]), _co_ile_en(str(a["powtarzaj"])))
        do = a.get("powtarzaj_do")
        t.append(dwa("Powtarza się: {}, do {}", co, do) if do else dwa("Powtarza się: {}, bez końca", co))
    if adresy := _adresy(a):
        t.append(dwa("Zaproszeni: {}", ", ".join(adresy)))
    return t


def _co_ile_en(co: str) -> str:
    d = _powtarzanie(co, None)
    okres = ("day", "week", "month", "year")[d["rodzaj"]]
    return f"every {okres}" if d["ile"] == 1 else f"every {d['ile']} {okres}s"


def _wczesniej(minut: int) -> Dwujezyczny:
    if minut == 0:
        return z_przekladem("o czasie", "at the start")
    for ile, slowo, en in ((1440, "dni", "day"), (60, "godz.", "hour")):
        if minut % ile == 0:
            n = minut // ile
            pl = f"{n} {'dzień' if slowo == 'dni' and n == 1 else slowo} wcześniej"
            return z_przekladem(pl, f"{n} {en}{'s' * (n != 1)} before")
    return z_przekladem(f"{minut} min wcześniej", f"{minut} min before")


def _pozycja(a: dict) -> dict:
    b, teraz = a.get("_bylo"), _teraz(a)
    wiersze = [dwa("Tytuł: {}", teraz["tytul"])]
    if b and a["akcja"] == "zmien" and teraz["tytul"] != b["tytul"]:
        wiersze[0] = dwa("Tytuł: {} → {}", b["tytul"], teraz["tytul"])
    if b and a["akcja"] == "zmien" and kiedy(b) != kiedy(teraz):
        wiersze += [dwa("Było: {}", kiedy(b)), dwa("Będzie: {}", kiedy(teraz))]
    else:
        wiersze.append(dwa("Kiedy: {}", kiedy(teraz)))
    wiersze += _szczegoly(a)
    if a.get("zaproszeni"):
        wiersze.append(dwa("Kalendarz wyśle im zaproszenie przez konto tego kalendarza."))
    wiersze += [polacz("⚠️ ", u, ".") for u in _uwagi(a)]
    komu = ", ".join(_adresy(a)) or None
    return karta_zbiorcza.pozycja(
        a, f"{AKCJE[a['akcja']]}: {_nazwa(a)}?"[:200], polacz(*wiersze, sep="\n"), komu=komu, dokad=GDZIE
    )


def _w_wierszu(t: str) -> Dwujezyczny:
    """Notatki i miejsce z kilku linii w jednym wierszu."""
    return z_przekladem(" ".join(t.split()), " ".join(wersja(t, True).split()))


def _linia(a: dict) -> Dwujezyczny:
    """Jedno wydarzenie w jednym wierszu wspólnej karty."""
    b, teraz = a.get("_bylo"), _teraz(a)
    t = [kiedy(teraz), ": ", teraz["tytul"]]
    if b and a["akcja"] == "zmien":
        t = [_nazwa(a)]
        t += [" → ", kiedy(teraz)] if kiedy(b) != kiedy(teraz) else []
        t += [dwa(", nowy tytuł: {}", teraz["tytul"])] if teraz["tytul"] != b["tytul"] else []
    for x in _szczegoly(a):
        t += [" · ", _w_wierszu(x)]
    for u in _uwagi(a):
        t += ["\n   ⚠️ ", u]
    return polacz(*t)


def razem(poz: list[dict]) -> Podglad | None:
    """Wspólna karta: co dojdzie, co się zmieni i co zniknie, każde wydarzenie w jednym wierszu, po kolei według czasu."""
    from openkamil import dysk

    if any("_czas" not in x["argumenty"] for x in poz):  # czeka karta sprzed tej wersji: zostaje osobno
        return None
    linie: list[tuple[str, bool]] = []
    for akcja, naglowek in GRUPY:
        w_grupie = sorted(
            (x["argumenty"] for x in poz if x["argumenty"]["akcja"] == akcja), key=lambda a: _teraz(a)["od"]
        )
        if w_grupie:
            linie += [("", False)] * bool(linie) + [(dwa(naglowek, len(w_grupie)), False)]
            linie += [(polacz("• ", _linia(a)), True) for a in w_grupie]
    tekst, calosc = dysk.na_karte(linie)
    usuwa = sum(x["argumenty"]["akcja"] == "usun" for x in poz)
    tytul = "Kalendarz: " + karta_zbiorcza.ile(len(poz), "wydarzenie", "wydarzenia", "wydarzeń")
    adresy = dict.fromkeys(x for p in poz for x in _adresy(p["argumenty"]))
    return Podglad(
        tytul + (f", do usunięcia: {usuwa}" if usuwa else ""),
        tekst,
        komu=", ".join(adresy) or None,
        dokad=GDZIE,
        calosc=calosc,
    )


def podglad(p: Praca, a: dict) -> Podglad:
    poz, juz = _przygotuj(_wszystkie(a))
    jest = f"Już jest w kalendarzu, więc nie dodaję drugi raz: {'; '.join(juz[:NAZWANYCH])}" if juz else ""
    jest += f" i {len(juz) - NAZWANYCH} dalszych" if len(juz) > NAZWANYCH else ""
    if not poz:
        raise BladPamieci(f"{jest}. Gdy osoba chce drugie takie samo, daj mu inny tytul")
    a.clear()
    zajete = sum(bool(x["argumenty"].get("_zajete")) for x in poz)
    uwagi = [f"{jest}. Powiedz o tym człowiekowi." if jest else ""]
    if zajete:
        uwagi.append("Karta pokazuje, które terminy nakładają się na inne: napisz o tym człowiekowi jednym zdaniem.")
    if len(poz) == 1:
        x = poz[0]
        a.update(x["argumenty"])
        return Podglad(x["tytul"], x["podglad"], komu=x.get("komu"), dokad=GDZIE, dla_modelu=" ".join(uwagi).strip())
    a[KLUCZ] = poz
    karta = razem(poz)
    assert karta is not None  # noqa: S101 - pozycje powstały przed chwilą
    uwagi.append(
        f"Na karcie z tego wywołania: {len(poz)}. Numer pozycji obejmuje całą tę listę: gdy poprawiasz choć jedno "
        f"wydarzenie, podaj w {karta_zbiorcza.ZAMIAST} ten numer i całą listę jeszcze raz."
    )
    return Podglad(
        karta.tytul, karta.tekst, komu=karta.komu, dokad=GDZIE, calosc=karta.calosc, dla_modelu=" ".join(uwagi).strip()
    )


# --- po kliknięciu --------------------------------------------------------------------------------------------------------
_WYNIK = {
    "dodaj": "Dodano wydarzenie w kalendarzu „{}”.",
    "zmien": "Zmieniono wydarzenie w kalendarzu „{}”.",
    "zapros": "Wydarzenie w kalendarzu „{}”.",
}


def wykonaj(p: Praca, a: dict) -> str:
    """Jedno wydarzenie: zapis przez EventKit, potem zaproszeni przez program Kalendarz."""
    if "_czas" not in a:  # karta sprzed tej wersji: dane w dawnym kształcie, sprawdzamy je teraz
        poz, juz = _przygotuj([_jedno({k: v for k, v in a.items() if k in POLA})])
        if not poz:
            return f"To już jest w kalendarzu: {juz[0]}."
        a = poz[0]["argumenty"]
    akcja, b = a["akcja"], a.get("_bylo")
    d: dict = {"akcja": akcja}
    if a.get("id"):
        i = _id(a["id"])
        # Zaproszenie dotyczy całej serii, a wskazany dzień mógł się przed chwilą przesunąć na tej samej karcie.
        d |= {"id": i["id"], "wystapienie": None if akcja == "zapros" else i["od"], "dalsze": bool(a.get("dalsze"))}
        if b and (akcja == "usun" or {"od", "do"} & set(a["_czas"])):
            d["bylo_od"] = b["od"]
    if akcja in ("dodaj", "zmien"):
        d |= a["_czas"]
        d |= {k: str(a[k]) for k in ("tytul", "miejsce", "notatki", "kalendarz") if a.get(k) is not None}
        if "przypomnienie" in a:
            d["przypomnienie"] = a["przypomnienie"]
        if a.get("powtarzaj"):
            d["co"] = _powtarzanie(str(a["powtarzaj"]), a.get("powtarzaj_do"))
    w = mac_apki._uruchom(_ZAPISZ, d, zm.KALENDARZ)
    if akcja == "usun":
        return dwa("Usunięto z kalendarza „{}”.", w["kalendarz"])
    tekst, nie_wszystko = dwa(_WYNIK[akcja], w["kalendarz"]), False
    if akcja == "zmien" and (goscie := _goscie(a)):
        tekst = polacz(tekst, " ", goscie, ".")
    if adresy := _adresy(a):
        tekst, wyszlo = _zapros(tekst, w, adresy)
        if not wyszlo and akcja == "zapros":  # nic innego ta karta nie robiła
            raise BladDzialania(tekst, str(tekst))
        nie_wszystko = not wyszlo
    if akcja == "dodaj":  # numer tylko dla modelu: zdanie z nazwą narzędzia nie trafia na kartę (dwa_teksty)
        ident = f"{w['id']}{ZNAK}{int(a['_czas']['od'])}" if a.get("powtarzaj") else w["id"]
        tekst = polacz(tekst, dwa("Do mac_kalendarz_zmien: id={}.", ident), sep=" ")
    return karta_zbiorcza.Czesciowo.z(tekst) if nie_wszystko else tekst


def _zapros(tekst: str, w: dict, adresy: list[str]) -> tuple[str, bool]:
    """Zdanie do wyniku i czy zaproszenia są w wydarzeniu."""
    if zm.stan(zm.ZAPROSZENIA) is False:
        dalej = dwa("Potem mac_kalendarz_zmien z akcja=zapros, id={} i tymi samymi adresami.", w["id"])
        return polacz(
            tekst, dwa("Zaproszeń jeszcze nie wysłałem: {}", brak_zgody(zm.ZAPROSZENIA)), dalej, sep=" "
        ), False
    try:
        r = subprocess.run(  # noqa: S603
            ["/usr/bin/osascript", "-e", _ZAPROS, w["uid"], *adresy],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        r = None
    if r is None or r.returncode or r.stdout.strip() != "ok":
        powod = dwa("program Kalendarz nie odpowiedział") if r is None else (r.stderr or r.stdout).strip()[-300:]
        return polacz(
            tekst,
            dwa("Zaproszeń nie dodałem ({}).", powod),
            dwa("Kalendarz tego konta może nie przyjmować zaproszonych (np. kalendarz „Na tym Macu”)."),
            dwa("Pomoże inny kalendarz (iCloud, Google, Exchange) albo zaproszenie wysłane mailem."),
            sep=" ",
        ), False
    zaproszeni = dwa("Zaproszeni: {}.", ", ".join(adresy))
    return polacz(tekst, zaproszeni, dwa("Kalendarz wyśle zaproszenia przez konto kalendarza."), sep=" "), True


# --- narzędzie ------------------------------------------------------------------------------------------------------------
POLA: dict[str, tuple[str, str]] = {
    "akcja": ("string", "dodaj (domyślnie), zmien, usun albo zapros (dodaj zaproszonych); trzy ostatnie z id"),
    "id": ("string", "id wydarzenia z mac_kalendarz, przepisane w całości"),
    "tytul": ("string", "tytuł"),
    "od": ("string", "początek, np. 2026-12-22T10:00; przy zmien samo od przesuwa całe wydarzenie"),
    "do": ("string", "koniec (przy dodaj domyślnie godzina po początku); przy całodniowym ostatni dzień"),
    "caly_dzien": ("boolean", "wydarzenie całodniowe"),
    "miejsce": ("string", "miejsce albo link do spotkania"),
    "notatki": ("string", "notatki"),
    "kalendarz": ("string", "nazwa kalendarza (domyślnie domyślny kalendarz)"),
    "przypomnienie": ("integer", "ile minut przed początkiem Mac ma przypomnieć, np. 60"),
    "powtarzaj": ("string", "przy dodaj: codziennie, co tydzień, co 2 tygodnie, co miesiąc albo co rok"),
    "powtarzaj_do": ("string", "ostatni dzień powtarzania, np. 2027-06-30; bez tego bez końca"),
    "dalsze": ("boolean", "cykliczne: true zmienia albo usuwa także wszystkie następne, nie tylko ten dzień"),
    "zaproszeni": ("string", "adresy e-mail oddzielone przecinkami; adresy z mac_kontakty"),
}


def _skutek(p: Praca, a: dict) -> zgody.Skutek:
    """Dodanie i zmiana terminu to zwykły krok. Usuwane wydarzenie i zapraszane osoby zlecenie ma nazwać."""
    zmiany = [x["argumenty"] for x in a[KLUCZ]] if KLUCZ in a else [a]
    skutki, ile_znika = [], sum(x.get("akcja") == "usun" for x in zmiany)
    for x in zmiany:
        if x.get("akcja") == "usun":
            w = _teraz(x)
            hurtem = _HURTEM if ile_znika > 1 or x.get("dalsze") else _JEDNO
            skutki.append(zgody.usuwa((*zgody.wyrazy_rzeczy(str(w["tytul"])), *hurtem), czyje=zgody.WLASCICIELA))
        elif adresy := [*_adresy(x), *(x.get("_odbiorcy") or ())]:
            osoby = [zgody.imiona(m, re.sub(r"[._-]+", " ", m.split("@")[0])) for m in adresy]
            # „przełóż spotkanie z klientem”: o zmianie terminu kalendarz sam pisze do zaproszonych na to spotkanie
            nazwa = zgody.wyrazy_rzeczy(str(_teraz(x)["tytul"])) if x.get("_odbiorcy") else ()
            ogolne = (*_JEDNO, *_HURTEM)
            przesuwa = any(_PRZESUWA.search(t) for t in p.slowa)  # „umów spotkanie” nie każe ruszać innego
            nazwa = (*(n for n in nazwa if n.casefold() not in ogolne), *(ogolne if nazwa and przesuwa else ()))
            skutki.append(zgody.do_ludzi(*osoby, takze=nazwa, czyje=zgody.WLASCICIELA))
    return zgody.razem([zgody.Skutek(czyje=zgody.WLASCICIELA), *skutki])


_PRZESUWA = re.compile(r"\b(?:przesu|prze[lł]|prze[kn]|zmie[nń]|odwo[lł]|move|reschedul|postpone|change|cancel)", re.I)
_JEDNO = ("spotkanie", "wydarzenie", "termin", "wizyta", "meeting", "event", "appointment")
_HURTEM = ("wszystkie", "wszystko", "spotkania", "wydarzenia", "terminy", "wizyty", "all", "meetings", "events")


def narzedzie(na_macu: str, **opcje: Any) -> Narzedzie:
    from openkamil.narzedzia import Narzedzie

    lista = {
        "type": "array",
        "items": {"type": "object", "properties": {k: {"type": t, "description": o} for k, (t, o) in POLA.items()}},
    }
    return Narzedzie(
        "mac_kalendarz_zmien",
        "Dodaj, przesuń, zmień albo usuń wydarzenia w Kalendarzu na Macu właściciela (jedno albo całą listę naraz, także "
        "cykliczne i z przypomnieniem) i zaproś osoby (adresy e-mail). Zlecone zmiany robi od razu. " + na_macu,
        {
            "wydarzenia": (
                lista,
                False,
                f"kilka wydarzeń w jednym wywołaniu (do {NARAZ}), każde z polami jak niżej; pole podane obok listy "
                "dotyczy wszystkich",
            ),
            **{k: (t, False, o) for k, (t, o) in POLA.items()},
        },
        wykonaj,
        "Kilka wizyt, zmian albo grafik podaj od razu listą w polu wydarzenia. Program sam sprawdza, czy termin jest "
        "wolny i czy wydarzenia już nie ma, więc nie musisz tego robić wcześniej.",
        podglad=podglad,
        skutek=_skutek,
        razem=razem,
        w_zakresie="zmieniać kalendarz",
        **opcje,
    )
