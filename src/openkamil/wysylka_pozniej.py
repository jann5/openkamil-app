"""„Napisz teraz, wyślij jutro o 8”: gotowa, zatwierdzona wiadomość czeka i sama wychodzi o porze.

Treść i zgoda powstają od razu, tą samą kartą co zwykła wysyłka (albo słowami człowieka). Zatwierdzenie nie wysyła, tylko
zakłada jednorazowe zadanie w „Zaplanowane”, które prowadzi program, bez modelu: w porze wykonuje dokładnie to, co było na
karcie. Kto chce inaczej, zmienia tam porę, wstrzymuje albo usuwa. Co wysłać, mówi samo narzędzie (`Narzedzie.pozniej`),
więc mail, seria maili i wiadomość w każdym komunikatorze działają tak samo.

- Wychodzi raz: numer szkicu z tej wysyłki zapisujemy przed wykonaniem, a szkic wykonuje się tylko raz.
- Bez internetu próbuje dalej. Gdy pora minęła dawno (komputer był wyłączony), nie wysyła, tylko pyta kartą.
- Pewna porażka (np. odłączona skrzynka): powód i ta sama treść na nowej karcie. Niepewna: prośba o sprawdzenie."""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import or_, select

from openkamil import karta_prosby, karta_zbiorcza, po_zgodzie, powtorki, szkice, zakres_karta, zakres_raport, zbieranie
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.jezyk_okna import dwa, polacz, wersja, wynik_po_angielsku, z_bledu, z_przekladem
from openkamil.pamiec import BladDoPoprawki, BladPamieci
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import pora_en, warunki, zrodla_wysylki
from openkamil.rutyny.pora import CO_MINUT, JEDNORAZOWO, NAJDALEJ, Pora, strefa_tz
from openkamil.siec import bez_sieci

if TYPE_CHECKING:
    from openkamil.jezyk_okna import Dwujezyczny
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.rozmowa.obsluga import Rozmowa
    from openkamil.szkice import Podglad, WidokSzkicu

log = logging.getLogger(__name__)

RODZAJ = "wysylka"  # rodzaj warunku stałego zadania
POLE = "wyslij_o"  # argument narzędzia, które coś wysyła
ODLOZONE = "_odlozone"  # w argumentach zatwierdzonego szkicu: numer pozycji w Zaplanowanych; jeszcze nie wyszło
KLUCZ = "_wyslij_o"  # w argumentach szkicu: kiedy i dokąd wrócić z wynikiem
OPIS = (
    "Tylko gdy człowiek chce, żeby wyszło później, np. „wyślij to jutro o 8”: dzień i godzina w jego czasie, "
    "RRRR-MM-DD GG:MM. Treść i zgodę załatwiasz teraz jak zwykle, a o tej porze program wyśle ją sam i da znać. Nie "
    "zakładaj do tego stałego zadania ani przypomnienia. Bez tego pola: od razu po zgodzie."
)
ZAPAS = timedelta(minutes=5)  # tyle trzymamy zajętą porę; po awarii w środku zegar wróci tu sam
NAJPOZNIEJ = timedelta(hours=2)  # później niż tyle po porze nie wychodzi samo: „dzień dobry” o 23 to nie to
SPOZNIONE = timedelta(minutes=3)

NIECZYTELNA = (
    f"{POLE} („{{}}”): nie umiem z tego odczytać dnia i godziny. Nic nie zapisano. Wywołaj jeszcze raz z {POLE} = "
    "RRRR-MM-DD GG:MM, w czasie tej osoby"
)
MINELA_JUZ = (
    f"{POLE} ({{}}) już minęło, teraz jest {{}}. Nic nie zapisano. Wywołaj jeszcze raz z późniejszą porą albo bez tego "
    "pola, gdy ma wyjść od razu"
)
ZA_DALEKO = f"{POLE}: najdalej za rok. Nic nie zapisano. Podaj bliższą porę albo ustaw przypomnienie na tamten dzień"
BEZ_ROZMOWY = (
    f"tu nie ma rozmowy, do której program wróciłby z wynikiem, więc nie ustawię wysyłki na później. Wywołaj to samo bez "
    f"{POLE}, ze słowami osoby o tej porze w polu najpierw_pokaz: karta poczeka, a człowiek kliknie ją, gdy zechce"
)
SZKIC_CZY_WYSYLKA = (
    f"szkic w skrzynce i {POLE} wykluczają się: szkic nigdzie nie wychodzi. Wywołaj jeszcze raz bez szkic_w_skrzynce, "
    f"gdy mail ma wyjść o porze, albo bez {POLE}, gdy ma zostać szkicem"
)
TRESC_BEZ_ZMIAN = (
    "Ta treść jest już zatwierdzona, więc zmienisz tu tylko porę. Żeby wyszło coś innego, usuń to i poproś Kamila o nową "
    "wiadomość."
)
JUZ_BYLO = (
    "Ta wiadomość miała już swoją porę i drugi raz sama nie wyjdzie. Żeby wysłać ją jeszcze raz, poproś o to Kamila i "
    "podaj nową porę."
)
RAZ = "Ta wiadomość wychodzi jeden raz, więc wybierz jeden dzień i godzinę."

_ZNACZNIKI = frozenset(  # należą do tamtej karty: druga nie ma wracać do zadania, liczyć powtórek ani ruszać zgód
    {
        KLUCZ,
        ODLOZONE,
        po_zgodzie.KLUCZ,
        powtorki.KLUCZ,
        zakres_raport.KLUCZ,
        zakres_karta.KLUCZ,
        zrodla_wysylki.KLUCZ,
        karta_prosby.KLUCZ,
        szkice.WYBOR,
        szkice.POPRZEDNIE,
        karta_zbiorcza.DZIENNIK,
        karta_zbiorcza.CZESC,
        karta_zbiorcza.NIEPEWNY,
        karta_zbiorcza.NR,
    }
)


def _teraz() -> datetime:
    return datetime.now(UTC)


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


# --- pora i karta ---------------------------------------------------------------------------------------------------


def _godzina_zadania(p: Praca, n: Narzedzie, a: dict, pora: Pora, teraz: datetime, strefa: str) -> bool:
    """„Dziś też” przy stałym zadaniu: godziny nie ma w tych słowach, ale osoba ustaliła ją wcześniej dla tego zadania i
    zgodziła się na nie w tej rozmowie. Dzień musi być z jej słów, a bez dnia w słowach to dziś."""
    from openkamil import rutyny, zakres
    from openkamil.rutyny import narzedzia_rutyn, terminy

    slowa = narzedzia_rutyn._biezace(p)
    godziny = {g for t in slowa for g in terminy.godziny(t)}
    if godziny and pora.godzina not in godziny:
        return False
    dni = {x.pora.data for t in slowa for x in terminy.znajdz(t, teraz, strefa) if x.pora is not None}
    if pora.data not in (dni or {teraz.astimezone(strefa_tz(strefa)).date().isoformat()}):
        return False
    numery = {int(z.zgoda.rutyna) for z in zakres._pasujace(p, n, a) if (z.zgoda.rutyna or "").isdigit()}
    for nr in numery:
        w = rutyny.pora_zadania(nr)
        stale = w is not None and w.rodzaj not in (JEDNORAZOWO, CO_MINUT)
        if stale and (pora.godzina, pora.minuta) in w.pory_dnia and rutyny.jedna(nr)["aktywna"]:
            return True
    return False


def ustal(p: Praca, n: Narzedzie, a: dict, kiedy: object) -> tuple[dict | None, bool]:
    """(kiedy wysłać i dokąd wrócić z wynikiem, czy godzina jest ze słów tej osoby). Pora, której osoba nie podała, nie
    jest błędem: widzi ją wtedy na karcie i zatwierdza razem z treścią."""
    kiedy = " ".join(str(kiedy or "").split())
    if not kiedy:
        return None, True
    if str(a.get("szkic_w_skrzynce") or "").strip().lower() in ("true", "1"):
        raise BladDoPoprawki(SZKIC_CZY_WYSYLKA)
    from openkamil.rutyny import aplikacja, narzedzia_rutyn, terminy

    if (m := p.miejsce) is None:
        if p.aplikacja is None:
            raise BladPamieci(BEZ_ROZMOWY)
        m, osoba = aplikacja.miejsce(p.aplikacja), aplikacja.WLASCICIEL
        prywatna = True
    else:
        osoba = p.zlecajacy.split(":", 2)[-1]
        prywatna = narzedzia_rutyn._moja_prywatna(p, m)
    teraz, strefa = _teraz(), narzedzia_rutyn.strefa_osoby(p)
    tz = strefa_tz(strefa)
    model = terminy.od_modelu(kiedy, teraz, strefa)
    pewna = True
    try:
        pora = narzedzia_rutyn._wskazany_termin(p, {"kiedy": kiedy}, teraz, strefa)[0]
    except BladPamieci:
        pora = None
    if pora is None:
        if model is None:
            raise BladDoPoprawki(NIECZYTELNA.format(kiedy[:60]))
        lok = model[0].astimezone(tz)
        pora = Pora(JEDNORAZOWO, lok.hour, lok.minute, data=lok.date().isoformat())
        pewna = _godzina_zadania(p, n, a, pora, teraz, strefa)
    try:
        chwila = _utc(pora.nastepna(teraz, strefa))
    except ValueError:
        raise BladDoPoprawki(MINELA_JUZ.format(pora.opis(), f"{teraz.astimezone(tz):%H:%M, %d.%m}")) from None
    if chwila - teraz > NAJDALEJ:
        raise BladDoPoprawki(ZA_DALEKO)
    dane = {
        "o": chwila.isoformat(),
        "pora": pora.json(),
        "strefa": strefa,
        "miejsce": [m.kanal, m.zespol, m.rozmowa, m.watek or ""],
        "osoba": osoba,
        "prywatna": prywatna,
    }
    return dane, pewna


def _kiedy(pora: str) -> Dwujezyczny:
    p = Pora.z_json(pora)
    return z_przekladem(p.opis(), pora_en.opis(p))


def _linia(dane: dict) -> Dwujezyczny:
    return dwa("Wyjdzie: {}.", _kiedy(dane["pora"]))


def oznacz(a: dict, podglad: Podglad, dane: dict) -> Podglad:
    """Dopisuje porę do argumentów szkicu i na początek karty. Seria nosi ją przy każdej wiadomości: połączona z inną
    kartą zachowuje swoją porę."""
    linia = _linia(dane)
    a[KLUCZ] = dane
    for x in a[karta_zbiorcza.KLUCZ] if isinstance(a.get(karta_zbiorcza.KLUCZ), list) else ():
        x["argumenty"][KLUCZ] = dane
        x["uwagi"] = [linia, *(x.get("uwagi") or [])]
    calosc = polacz(linia, "\n\n", podglad.calosc) if podglad.calosc else podglad.calosc
    return replace(podglad, tekst=polacz(linia, "\n\n", podglad.tekst), calosc=calosc)


# --- po zatwierdzeniu -----------------------------------------------------------------------------------------------


def _czyste(argumenty: dict) -> dict:
    czyste = {k: v for k, v in argumenty.items() if k not in _ZNACZNIKI}
    if isinstance(poz := czyste.get(karta_zbiorcza.KLUCZ), list):
        czyste[karta_zbiorcza.KLUCZ] = [_czysta_pozycja(x) for x in poz]
    return czyste


def _czysta_pozycja(x: dict) -> dict:
    czysta = {**x, "argumenty": _czyste(x["argumenty"])}
    if dane := x["argumenty"].get(KLUCZ):
        linia = _linia(dane)
        czysta["podglad"] = _bez_linii(x["podglad"], dane)
        czysta["uwagi"] = [u for u in x.get("uwagi") or [] if u not in (str(linia), linia.en)]
    return czysta


def _bez_linii(tekst: str, dane: dict) -> str:
    """Treść bez „Wyjdzie: …”: porę można jeszcze zmienić, a stoi ona osobno."""
    linia = _linia(dane)
    for t in (str(linia), linia.en):
        tekst = tekst.replace(f"{t}\n\n", "").replace(f"{t}\n", "")
    return tekst.strip()


def odloz_cala(sz: WidokSzkicu) -> str | None:
    """Karta z kilkoma wiadomościami na tę samą porę to jedna pozycja w Zaplanowanych. None: każda osobno."""
    poz = sz.argumenty.get(karta_zbiorcza.KLUCZ)
    pory = [x["argumenty"].get(KLUCZ) for x in poz] if isinstance(poz, list) else []
    if not pory or not pory[0] or any(d != pory[0] for d in pory):
        return None
    return odloz(replace(sz, argumenty={**sz.argumenty, KLUCZ: pory[0]}))


def odloz(sz: WidokSzkicu) -> str | None:
    """Zatwierdzona wiadomość z porą: zapis w Zaplanowanych. None: bez pory albo pora właśnie minęła, więc niech idzie."""
    dane = sz.argumenty.get(KLUCZ)
    if not isinstance(dane, dict):
        return None
    from openkamil import rutyny

    teraz, chwila = _teraz(), datetime.fromisoformat(dane["o"])
    kiedy = _kiedy(dane["pora"])
    if teraz - chwila > NAJPOZNIEJ:
        raise BladPamieci(
            polacz(
                dwa("Umówiona pora ({}) dawno minęła, więc nic nie wyszło.", kiedy),
                dwa("Napisz „wyślij teraz” albo podaj nową porę."),
                sep=" ",
            )
        )
    if chwila <= teraz:
        return None
    warunek = {
        "rodzaj": RODZAJ,
        "narzedzie": sz.narzedzie,
        "argumenty": _czyste(sz.argumenty),
        "tytul": sz.tytul,
        "podglad": _bez_linii(sz.samo_dzialanie, dane),
        "plik": sz.plik,
        "komu": sz.komu,
        "dokad": sz.dokad,
        "kto": sz.kto,
        "osoba": sz.osoba,
        "zespol": sz.zespol,
        "krag": sz.krag,
        "kanal": sz.kanal,
        "en": sz.en,
    }
    kanal, zespol, rozmowa, watek = dane["miejsce"]
    try:
        id_ = rutyny.zaloz(
            wlasciciel=dane["osoba"],
            gdzie=rutyny.Gdzie(kanal, zespol, rozmowa, dane["prywatna"]),
            tresc=warunek["podglad"] or sz.tytul,
            pora=Pora.z_json(dane["pora"]),
            nazwa=sz.tytul.rstrip("?"),
            strefa=dane["strefa"],
            warunek=warunek,
            watek=watek or None,
            teraz=teraz,
        )
    except ValueError:  # minęła w tej sekundzie
        return None
    if karta_zbiorcza.NR not in sz.argumenty:
        szkice.uzupelnij(sz.id, {ODLOZONE: id_})
    return polacz(
        dwa("Zaplanowane, wyjdzie {}.", kiedy),
        dwa("Zmienisz porę albo odwołasz to w zakładce Zaplanowane (nr {}).", id_),
        sep=" ",
    )


# --- zegar ----------------------------------------------------------------------------------------------------------


def z_rutyny(r: Rutyna) -> dict | None:
    w = warunki.z_tekstu(r.warunek)
    return w if (w or {}).get("rodzaj") == RODZAJ else None


def sprawdz_zmiane(r: Rutyna, pora: Pora | None, tresc: str | None) -> None:
    """Zgoda obejmowała tę treść i jedno wysłanie, więc w Zaplanowanych zmienia się tylko porę, dopóki czeka."""
    if tresc is not None and tresc.strip() not in ("", r.tresc.strip()):
        raise ValueError(TRESC_BEZ_ZMIAN)
    if pora is None:
        return
    if not pora.jednorazowa:
        raise ValueError(RAZ)
    if r.ostatnio is not None or json.loads(r.warunek_stan or "{}").get("szkic"):
        raise ValueError(JUZ_BYLO)
    r.warunek_stan = None


def zapisana_pora(id_: int) -> str | None:
    """Pora wstrzymanej wiadomości: „Wznów” przywróci właśnie ją, więc okno ją pokazuje i pozwala zmienić."""
    with sesja() as s:
        r = s.get(Rutyna, id_)
        pora = _utc(r.nastepna) if r is not None else None
        return pora.isoformat() if pora else None


def wyslij_teraz(id_: int) -> bool:
    """„Wyślij teraz” w Zaplanowanych: ta sama zatwierdzona treść wychodzi przy najbliższym tiku zegara, także
    wstrzymana albo po porze. ValueError (`JUZ_BYLO`), gdy już wyszła albo właśnie wychodzi."""
    with sesja() as s:
        r = s.get(Rutyna, id_)
        if r is None or z_rutyny(r) is None:
            return False
        if r.ostatnio is not None or json.loads(r.warunek_stan or "{}").get("szkic"):
            raise ValueError(JUZ_BYLO)
        teraz = _teraz()
        lok = teraz.astimezone(strefa_tz(r.strefa))
        r.pora = Pora(JEDNORAZOWO, lok.hour, lok.minute, data=lok.date().isoformat()).json()
        r.aktywna, r.nastepna, r.bledy = True, teraz, 0
        r.warunek_stan = json.dumps(
            {"kliknieto": datetime.now(UTC).isoformat()}
        )  # wygrywa z wcześniejszym „nie wysyłaj”
        return True


_zegary: defaultdict[int, threading.Lock] = defaultdict(threading.Lock)


def krok(rozmowa: Rozmowa, id_: int, plan: datetime, teraz: datetime) -> int:
    """Woła harmonogram. Pora jest zajęta na `ZAPAS`, więc drugi zegar nic nie wyśle, a po awarii ten wróci tu sam."""
    if not zbieranie._zmien(Rutyna, id_, Rutyna.nastepna == plan, Rutyna.aktywna.is_(True), nastepna=teraz + ZAPAS):
        return 0
    zbieranie._w_tle(lambda: _prowadz(rozmowa, id_, _utc(plan), teraz))
    return 1


def _prowadz(rozmowa: Rozmowa, id_: int, plan: datetime, teraz: datetime) -> None:
    if not _zegary[id_].acquire(blocking=False):
        return
    try:
        _wyslij(rozmowa, id_, plan, teraz)
    except Exception:
        log.exception("wysyłka o porze %s", id_)
    finally:
        _zegary[id_].release()


def _stan(id_: int, **zmiana: Any) -> dict | None:
    """Stan wysyłki po zmianie; None, gdy ktoś ją właśnie usunął albo wstrzymał."""
    with sesja() as s:
        r = s.get(Rutyna, id_)
        if r is None or not r.aktywna:
            return None
        stan = {**json.loads(r.warunek_stan or "{}"), **zmiana}
        r.warunek_stan = json.dumps(stan, ensure_ascii=False)
        return stan


def _wyslij(rozmowa: Rozmowa, id_: int, plan: datetime, teraz: datetime) -> None:
    with sesja() as s:
        r = s.get(Rutyna, id_)
        w = z_rutyny(r) if r is not None else None
        if w is None or not r.aktywna:
            return
        m = Miejsce(r.kanal, r.zespol, r.rozmowa, r.watek or "")
        w["miejsce"] = [m.kanal, m.zespol, m.rozmowa, m.watek] if w["kanal"] else None
        wzmianka, strefa = None if r.prywatna else r.wlasciciel, r.strefa
        umowione = datetime.fromisoformat(json.loads(r.warunek_stan or "{}").get("umowione") or plan.isoformat())
    stan = _stan(id_, umowione=umowione.isoformat())
    if stan is None:
        return
    dawno = teraz - umowione > NAJPOZNIEJ
    kiedy = spoznienie.godzina(umowione.astimezone(strefa_tz(strefa)), teraz)
    tytul = _tytul(w)
    sz = szkice.szkic(stan["szkic"]) if stan.get("szkic") else None

    if sz is None:
        try:
            sz = _szkic(w)
        except BladPamieci as e:  # za dużo kart czeka: spróbuje znowu, a gdy pora minie, powie czemu
            if dawno:
                tekst = polacz(dwa("Nie wyszło: {}.", tytul), dwa("Powód: {}.", z_bledu(e)), sep=" ")
                _oddaj(rozmowa, id_, m, wzmianka, w, tekst, teraz, ok=False)
            return
        if _stan(id_, szkic=sz.id) is None:
            szkice.usun_czekajacy(sz.id)
            return
    if sz.stan == szkice.CZEKA:
        if dawno:
            tekst = polacz(
                dwa("Nie wyszło: {}.", tytul),
                dwa("Miało wyjść {}, ale komputer był wtedy wyłączony albo bez internetu.", kiedy),
                dwa("Jeśli ma pójść teraz, kliknij „Zatwierdź”."),
                sep=" ",
            )
            _oddaj(rozmowa, id_, m, wzmianka, w, tekst, teraz, ok=False, karta=sz.id)
            return
        if _stan(id_) is None:  # usunięte albo wstrzymane w ostatniej chwili
            szkice.usun_czekajacy(sz.id)
            return
        if slowa := _odmowa(id_, sz, stan.get("kliknieto")):
            tekst = polacz(
                dwa("Nie wysłałem: {}.", tytul),
                dwa("Później padło od Ciebie: „{}”.", slowa),
                dwa("Jeśli ma pójść, kliknij „Zatwierdź”."),
                sep=" ",
            )
            _oddaj(rozmowa, id_, m, wzmianka, w, tekst, teraz, ok=False, karta=sz.id)
            return
        wynik = szkice.zatwierdz(sz.id, w["kto"], "zatwierdzone wcześniej, wysyłka o ustalonej porze", wroc=False)
        if wynik.chwilowe:  # na pewno nie doszło: za chwilę jeszcze raz
            szkice.zapomnij_nieudany(sz.id)
            _stan(id_, szkic=None)
            return
        sz = szkice.szkic(sz.id)
    if sz is None or sz.stan == szkice.ZATWIERDZONY:
        return  # ktoś jeszcze pracuje: zegar zajrzy tu znowu
    _opowiedz(rozmowa, id_, m, wzmianka, w, sz, teraz, umowione, kiedy, tytul)


def _odmowa(id_: int, sz: WidokSzkicu, kliknieto: str | None) -> str | None:
    """Słowa osoby, która po zatwierdzeniu, a przed porą, napisała, żeby tego nie wysyłać (odmowa_w_rozmowach.py)."""
    from openkamil import narzedzia, odmowa_w_rozmowach

    try:
        dzialania = narzedzia.dzialania_szkicu(sz)
    except Exception:  # noqa: BLE001  (np. odłączona skrzynka: powód poda sama wysyłka)
        log.warning("co wysyła %s", id_, exc_info=True)
        return None
    od = datetime.fromisoformat(kliknieto) if kliknieto else None
    return next((x for d in dzialania if (x := odmowa_w_rozmowach.wysylki(id_, d, od))), None)


def _opowiedz(
    rozmowa: Rozmowa,
    id_: int,
    m: Miejsce,
    wzmianka: str | None,
    w: dict,
    sz: WidokSzkicu,
    teraz: datetime,
    umowione: datetime,
    kiedy: Dwujezyczny,
    tytul: Dwujezyczny,
) -> None:
    """Szkic jest rozstrzygnięty. Stan szkicu to prawda, więc po nieudanej wiadomości zegar opowie to jeszcze raz."""
    wynik = sz.wynik or ""
    if sz.stan == szkice.WYKONANY:
        if sz.argumenty.get(karta_zbiorcza.CZESC):
            tekst = polacz(tytul, ":\n", wynik, "\n", dwa("Napisz „dokończ”, a wrócę do tego."))
        elif teraz - umowione > SPOZNIONE:
            tekst = polacz(dwa("Wysłane: {}.", tytul), dwa("Miało wyjść {}, poszło z opóźnieniem.", kiedy), sep=" ")
        else:
            tekst = dwa("Wysłane o ustalonej porze: {}.", tytul)
        _oddaj(rozmowa, id_, m, wzmianka, w, tekst, teraz, ok=True)
        return
    if sz.stan != szkice.BLAD:  # odrzucone albo wygasło: człowiek zdecydował
        _koniec(id_, teraz, ok=False)
        return
    przerwane = wynik.startswith((karta_zbiorcza.PRZERWANE, wynik_po_angielsku(karta_zbiorcza.PRZERWANE)))
    if sz.argumenty.get(karta_zbiorcza.NIEPEWNY) or przerwane or _czesc_poszla(sz):
        tekst = polacz(tytul, ": ", wynik)
        _oddaj(rozmowa, id_, m, wzmianka, w, tekst, teraz, ok=False)
        return
    rada = dwa("Gdy to naprawisz, kliknij „Zatwierdź” na karcie, a ta sama treść wyjdzie od razu.")
    tekst = polacz(tytul, ": ", wynik, "\n", rada)
    stan = _stan(id_)
    if stan is None:
        return
    karta = stan.get("karta")
    if not karta:
        try:
            karta = _szkic(w).id
            _stan(id_, karta=karta)
        except BladPamieci:
            tekst = polacz(tytul, ": ", wynik)
    _oddaj(rozmowa, id_, m, wzmianka, w, tekst, teraz, ok=False, karta=karta)


def _czesc_poszla(sz: WidokSzkicu) -> bool:
    d = sz.argumenty.get(karta_zbiorcza.DZIENNIK) or {}
    return bool(d.get("zrobione") or d.get("niepewne"))


def _tytul(w: dict) -> Dwujezyczny:
    return karta_zbiorcza.tytul(w, True)


def _szkic(w: dict) -> WidokSzkicu:
    """Ta sama treść jako nowy szkic: wysyła go ta sama droga co po kliknięciu."""
    podglad = szkice.Podglad(w["tytul"], w["podglad"], w.get("plik"), w.get("komu"), w.get("dokad"), jeden_jezyk=True)
    miejsce = Miejsce(*w["miejsce"]) if w.get("miejsce") else None
    return szkice.zapisz(
        szkice.z_kregu(w["osoba"], w["zespol"], w.get("krag")),
        w["kto"],
        w["narzedzie"],
        w["argumenty"],
        podglad,
        miejsce,
        en=bool(w.get("en")),
    )


def _oddaj(
    rozmowa: Rozmowa,
    id_: int,
    m: Miejsce,
    wzmianka: str | None,
    w: dict,
    tekst: str,
    teraz: datetime,
    *,
    ok: bool,
    karta: int | None = None,
) -> None:
    """Wiadomość tam, gdzie o wysyłkę proszono. Bez łączności zegar spróbuje jeszcze raz; odmowa komunikatora kończy
    sprawę, bo wynik i tak widać w Zaplanowanych, a karta czeka w aplikacji."""
    kanal, tekst = rozmowa.kanal, str(wersja(tekst, bool(w.get("en"))))
    try:
        nr = kanal.odpisz(m, tekst, wzmianka) if m.watek else kanal.napisz(m.rozmowa, tekst)
    except Exception as e:  # noqa: BLE001  (np. brak sieci albo usunięty kanał)
        log.warning("wynik wysyłki %s: %s", id_, type(e).__name__)
        if not bez_sieci(e):
            _koniec(id_, teraz, ok=ok)
        return
    _koniec(id_, teraz, ok=ok)
    watek = nr if m.kanal == "aplikacja" else m.watek or nr
    if nr and (przypisz := getattr(kanal, "przypisz_rutyne", None)) is not None:
        przypisz(nr, id_)
    if karta is not None and watek:
        try:
            kanal.karta(Miejsce(m.kanal, m.zespol, m.rozmowa, watek), karta)
        except Exception:
            log.warning("karta wysyłki %s nie doszła, czeka w aplikacji", id_, exc_info=True)
    try:
        rozmowa._zapisz_kamila(Miejsce(m.kanal, m.zespol, m.rozmowa, watek or ""), nr, tekst)
    except Exception:
        log.warning("nie zapisano wyniku wysyłki %s w rozmowie", id_, exc_info=True)


def _koniec(id_: int, teraz: datetime, *, ok: bool) -> None:
    zbieranie._zmien(
        Rutyna, id_, aktywna=False, nastepna=None, ostatnio=teraz, bledy=0 if ok else 1, wynik="ok" if ok else "blad"
    )


# --- pliki, które mają doczekać wysyłki -----------------------------------------------------------------------------


def _teksty(x: object) -> list[str]:
    if isinstance(x, str):
        return [x]
    wartosci = x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()
    return [t for v in wartosci for t in _teksty(v)]


_SCIEZKA = re.compile(r"^(/|[A-Za-z]:[\\/])[^\n]{1,1000}$")


def trzymane() -> set[Path] | None:
    """Pliki (z każdym folderem nad nimi), z których skorzysta czekająca wysyłka albo jej ponowna karta: sprzątanie ich
    nie rusza. None: nie udało się sprawdzić."""
    try:
        with sesja() as s:
            q = select(Rutyna).where(or_(Rutyna.ostatnio.is_(None), Rutyna.ostatnio > _teraz() - szkice.WAZNOSC))
            wysylki = [w for r in s.scalars(q) if (w := z_rutyny(r))]
        teksty = [t for w in wysylki for t in (*_teksty(w["argumenty"]), w.get("plik") or "")]
        pliki = {x for t in teksty if _SCIEZKA.match(t) for x in (Path(t), Path(t).resolve())}
    except Exception:
        log.exception("pliki czekających wysyłek")
        return None
    return pliki | {k for p in pliki for k in p.parents}


warunki.zarejestruj(RODZAJ, lambda _w: "", lambda _w: "gotowa wiadomość, wyjdzie sama")
