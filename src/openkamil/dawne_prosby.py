"""Prośby „zawsze pytaj mnie przed…”, które dotąd były tylko w pamięci.

Od wersji, w której pamięć nie decyduje już o pytaniu (pamiec_o_pytaniu.py), taki wpis sam niczego by nie zatrzymał. Raz,
przy pierwszym zleceniu po aktualizacji, przechodzą więc do trwałego zapisu (zasada_pytania.py) z datą wpisu: późniejsza
zgoda na to samo dalej wygrywa. Osoba dostaje jedną wiadomość z listą i sama mówi, których już nie chce. Usunięcie wpisu
z pamięci też kończy prośbę."""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from dataclasses import replace
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from openkamil import zasada_pytania as zp
from openkamil import zgody
from openkamil.db import sesja
from openkamil.db.modele import Fakt, Meta, ZgodaStala
from openkamil.jezyk_okna import dwa, polacz, wersja
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

META = "dawne_prosby"  # jest: wpisy z tej instalacji już przejrzane
DO_POKAZANIA = "do_pokazania"  # w `klasy`: osoba jeszcze nie widziała listy
_blokada = threading.Lock()

# --- co w pamięci jest taką prośbą ------------------------------------------------------------------------------------
_PYTAC = (
    r"(?:(?:za|s|do)?pyta(?:j|c|ni|l|\b)\w*|poka(?:z|zuj|zyw)\w*|potwierdz\w*|zgod\w*|(?:za)?akcept\w*|zatwierdz\w*|pozwol\w*|"
    r"ask\w*|show\w*|confirm\w*|approv\w*|permission\w*|consent\w*|check with|"
    r"frag(?:e|en|t|st|\b)\w*|gefragt|zustimmung|erlaubnis|pregunt\w*|permiso|demand(?:e|er|ez)\b|autorisation|"
    r"(?:за|с|по)?пит(?:ай|ати|ув)\w*|спр(?:ос|аш)\w*|дозвол\w*|разреш\w*)"
)
_PROSBA = re.compile(rf"\b(?!\w*pytani){_PYTAC}")  # „pytania od klientów” to nie prośba
_PRZED = re.compile(
    r"\b(?:przed(?: tym(?:,)? (?:jak|zanim))?|zanim|before|bevor|vor|antes de(?: que)?|avant(?: de| que)?|перед|прежде чем|перш ніж)\b"
)
_BEZ = re.compile(rf"\b(?:bez|without|ohne|sin|sans|без)\s+(?:\w+\s+){{0,3}}?{_PYTAC}")
_PRZECZENIE = re.compile(
    r"\b(?:nie|nic|nigdy|zadn\w+|niczego|nikomu|not|never|nothing|don t|dont|nicht|nichts|nie(?:mals)?|kein\w*|no|nunca|nada|ne|jamais|не|ніколи|никогда|нічого|ничего)\b"
)
# „nie pytaj”, „nie trzeba pytać”, „no need to ask”: to jest rezygnacja z pytania.
_NIE_PYTAJ = re.compile(
    r"\b(?:nie|przestan|no need to|not|never|stop|don t|dont|nicht|не)\s+(?:\w+\s+){0,2}?"
    r"(?:(?:za|s)?pyta\w*|ask\w*|frag\w*|пит\w*|спр\w*|pokaz\w*|show\w*)"
)
# „klient pyta przed zakupem”, „pytaj o budżet przed przygotowaniem”: ktoś inny pyta albo pytanie jest o dane do pracy.
_KTOS_PYTA = re.compile(r"\b(?:pyta|pytaja|pytal\w*|zapytal\w*|spytal\w*|asks|asked)\b")
_KAMIL = re.compile(r"\b(?:kamil\w*|asystent\w*|assistant|agent\w*)\b")
_O_DANE = re.compile(
    rf"\b{_PYTAC}\s+(?:\w+\s+)?(?:o|about|for)\s+(?!(?:\w+\s+)?(?:zgod|potwierdz|akcept|pozwol|zatwierdz|zdani|to\b|permission|consent|approv|confirm))"
)
# Pora albo krok pracy, a nie działanie, które wychodzi poza Kamila.
_NIE_DZIALANIE = re.compile(
    r"^(?:\W|kazd\w+|the|a|an|any|every|each)*\s*(?:\d|poludni|spotkan|rozmow|zakoncz|rozpocz|zacz|przygotow|swiet|weekend|urlop|"
    r"wyjazd|terminem|koncem|poczatk|meeting|noon|start|finish|begin|prepar|lunch|kolacj|obiad|pon\w*dzial)"
)
_OBCE_SKUTKI = (
    (zp.R_LUDZIE, re.compile(r"\b(?:ver|ab)?s(?:end|chick)\w*|\bgesendet|\bveroffentl\w*|\bmails?\b|\benvi\w+|\benvoy\w+|\bpubli\w+|\bнад[іи]?с\w+|\bв[іи]дправ\w+|\bотправ\w+|\bпубл\w+")),
    (zp.R_USUWANIE, re.compile(r"\b(?:ge)?l(?:o|ö|oe)sch\w*|\bborr\w+|\belimin\w+|\bsupprim\w+|\bвидал\w+|\bудал\w+")),
)  # fmt: skip
_ZDANIE = re.compile(r"(?<=[.!?;…])\s+|\n+")


_KTO_INNY = re.compile(r"\b(?:be|byc|zostac) (?:asked|\w*pytan\w*)")
# „dopiero po mojej akceptacji”, „maile wymagają zgody Jana”, „najpierw pokaż, potem wyślij”.
_PO_ZGODZIE = re.compile(
    rf"\b(?:(?:dopiero|tylko|wylacznie|only|erst|solo|seulement)\s+(?:po|za|after|with|nach|mit|con|avec)|wymaga\w*|requires?|needs?|"
    rf"najpierw|first)\s+(?:\w+\s+){{0,3}}?{_PYTAC}"
)


def _bez_akcentow(t: str) -> str:
    """Ta sama długość co na wejściu, żeby wycinki dało się brać z oryginału. Cyrylica zostaje („й” to nie „и”)."""

    def znak(c: str) -> str:
        m = c.lower()
        m = m if len(m) == 1 else c
        return {"ł": "l", "’": " ", "'": " "}.get(m) or (unicodedata.normalize("NFD", m)[0] if m < "\u0400" else m)

    return "".join(map(znak, t))


def rozpoznaj(tekst: str) -> zp.Zasada | None:
    """Czy wpis mówi „najpierw mnie zapytaj” i przed czym. Wpisy bywają o osobie („Jan chce, żeby pytać go przed…”),
    w każdej formie i w innych językach, więc wzór jest szerszy niż dla wiadomości: osoba zobaczy listę i zdejmie zbędne."""
    trafione = [x for z in _ZDANIE.split(tekst or "") if z.strip() and (x := _ze_zdania(" ".join(z.split())))]
    if not trafione:
        return None
    cytat = " ".join(tekst.split())[:300]
    if any(not (x.rodzaje or x.rzecz) for x in trafione):
        return zp.Zasada(True, cytat=cytat)

    def razem(pole: str) -> tuple[str, ...]:
        return tuple(dict.fromkeys(y for x in trafione for y in getattr(x, pole)))

    # „Przed wpisem na #social. Przed każdym mailem też”: miejsce z jednego zdania nie zawęża drugiego.
    gdzie = razem("gdzie") if all(x.gdzie for x in trafione) else ()
    return zp.Zasada(True, frozenset(razem("rodzaje")), razem("rzecz"), razem("temat"), cytat, gdzie)


def _ze_zdania(zdanie: str) -> zp.Zasada | None:
    t = _bez_akcentow(zdanie)
    if (bez := _BEZ.search(t)) is not None:
        if not _PRZECZENIE.search(t[: bez.start()]) and not _PRZECZENIE.search(t[bez.end() :]):
            return None  # „raporty wysyłaj bez pytania”: to zgoda, a tych pamięć nie daje
        return _przed(zdanie[: bez.start()].strip(" ,") or zdanie[bez.end() :])
    if _NIE_PYTAJ.search(t) or _O_DANE.search(t):
        return None
    prosba, przed = _PROSBA.search(t), _PRZED.search(t)
    if przed is None:
        if (po := _PO_ZGODZIE.search(t)) is not None:  # musi być o czymś, co robi Kamil: „umowa wymaga zgody zarządu”
            x = _przed(zdanie[: po.start()] + " " + zdanie[po.end() :])
            return x if x.rodzaje else None
        return zp.zasada_pytania(zdanie) if prosba is not None and zp._ZAWSZE.search(zdanie) else None
    if prosba is None or (_KTOS_PYTA.search(t) and not _KAMIL.search(t) and not _KTO_INNY.search(t)):
        return None
    reszta = (przed.end(), len(t))
    if przed.start() < prosba.start() and prosba.start() > przed.end():  # „przed wysłaniem oferty zawsze pytaj”
        reszta = (przed.end(), prosba.start())
    if _NIE_DZIALANIE.match(t[slice(*reszta)].strip()):
        return None
    return _przed(zdanie[slice(*reszta)])


_ZBEDNE = re.compile(
    r"\b(?:zawsze|always|immer|siempre|toujours|завжди|всегда|nie|nigdy|nic|niczego|not|never|don.t|nicht|nichts)\b",
    re.I,
)


_ZMIANY = re.compile(r"\b(?:zmian|edycj|modyf|chang|edit)\w*")


def _przed(czym: str) -> zp.Zasada:
    """To samo zdaniem, które kod rozumie z wiadomości. Czego nie umie zawęzić, obejmuje wszystko, co wychodzi dalej."""
    czym = " ".join(_ZBEDNE.sub(" ", czym).split()).strip(" ,.;:")
    x = zp.zasada_pytania(f"Zawsze pytaj mnie przed {czym}")
    skutki = zp._skutki_slowem(zp._slowa_gole(czym)) | {r for r, w in _OBCE_SKUTKI if w.search(_bez_akcentow(czym))}
    if x is None or (skutki and not x.rodzaje):
        return zp.Zasada(True, frozenset(skutki))
    if x.rodzaje:  # „przed każdą zmianą i wysyłką”: zmiany to więcej niż wysyłka
        return zp.Zasada(True) if _ZMIANY.search(_bez_akcentow(czym)) else replace(x, rzecz=())
    return x if _znany_jezyk(czym) else zp.Zasada(True)


def _znany_jezyk(t: str) -> bool:
    from openkamil.jezyk_obcy import obcy

    return not obcy(t)


# --- raz po aktualizacji ----------------------------------------------------------------------------------------------
def przenies(kto: str) -> None:
    """Woła je początek każdego zlecenia, także stałego zadania: nic nie może wyjść, zanim te prośby zaczną działać."""
    with _blokada:
        try:
            with sesja() as s:
                if s.get(Meta, META) is not None:
                    return
                wpisy = [
                    (f.id, f.zakres, f.klucz, f.autor, f.tekst, zgody._utc(f.zmieniono))
                    for f in s.scalars(select(Fakt).where(Fakt.stan == "aktualny").order_by(Fakt.id))
                ]
            ile = sum(_przenies(*w) for w in wpisy)
            with sesja() as s:
                s.add(Meta(klucz=META, wartosc=str(ile)))
        except IntegrityError:  # drugi proces zrobił to samo w tej chwili
            log.info("dawne prośby przejrzał już inny proces")
        except Exception:  # noqa: BLE001  (zlecenie idzie dalej, następne spróbuje jeszcze raz)
            log.warning("nie przejrzano dawnych próśb w pamięci (%s)", kto, exc_info=True)


def _przenies(nr: int, zakres: str, klucz: str, autor: str | None, tekst: str, kiedy: object) -> bool:
    if (x := rozpoznaj(tekst)) is None:
        return False
    osoba = klucz if zakres == "osoba" else (autor or zgody.SWOBODA_KTO)
    czyja = osoba if zakres == "ograniczony" else klucz  # wpis dla wybranych osób nie pokaże się reszcie zespołu
    z = zp.zapisz(czyja, x, None, udzielil=osoba, kiedy=kiedy, wpis=nr)
    if z is None:
        return False
    with sesja() as s:
        w = s.get(ZgodaStala, z.id)
        w.klasy = json.dumps(sorted({*json.loads(w.klasy or "[]"), DO_POKAZANIA}))
    return True


# --- jedna wiadomość --------------------------------------------------------------------------------------------------
def po_odpowiedzi(p: Praca | None) -> str:
    """Lista dla tej osoby, raz. W kanale idzie do niej prywatnie, bo wpis może być tylko jej; oddaje wtedy pusty tekst."""
    if p is None or p.pomocnik or p.przeglad or p.rutyna is not None or not p.slowa or p.od_innej:
        return ""
    try:
        if not (nowe := [z for z in zp.jej(p.zlecajacy) if DO_POKAZANIA in z.klasy]):
            return ""
        t = str(wersja(_wiadomosc(nowe[::-1]), p.en))
        if not p.gdzie.tylko_osoba():
            from openkamil import konto_czeka

            m = p.miejsce
            if m is None or not konto_czeka.napisz_wlascicielowi(m.kanal, m.zespol, p.zlecajacy.split(":")[-1], t):
                return ""  # spróbuje przy następnym zleceniu; do tego czasu prośby i tak działają
            t = ""
        with sesja() as s:
            for z in nowe:
                w = s.get(ZgodaStala, z.id)
                w.klasy = json.dumps(sorted(set(json.loads(w.klasy or "[]")) - {DO_POKAZANIA}))
        return t
    except Exception:  # noqa: BLE001  (odpowiedź na zlecenie jest ważniejsza)
        log.warning("nie pokazano dawnych próśb", exc_info=True)
        return ""


def _wiadomosc(prosby: list[zgody.Zgoda]) -> str:
    return polacz(
        dwa("Przy okazji, raz po aktualizacji: w pamięci mam Twoje prośby, żeby najpierw Cię pytać."),
        *(dwa("\n• prośba nr {}: „{}”", z.id, z.cytat) for z in prosby),
        "\n",
        tu(
            dwa(
                "Dalej ich pilnuję. Jeśli na coś z tego dostałem później zgodę, robię to bez pytania. Których już nie "
                "chcesz? Napisz mi ich numery albo cofnij je w aplikacji, w „Na co Kamil ma zgodę”."
            )
        ),
    )
