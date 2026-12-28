"""Narzędzie osobne_zlecenie: Kamil zakłada z rozmowy osobną pracę, a jej wynik wraca tam, gdzie człowiek sobie życzy.

Nowe zlecenie jest zwykłym zleceniem tej samej osoby w kolejce: ma własny wątek (albo rozmowę na liście w aplikacji),
„Zatrzymaj”, wraca po restarcie i ma te same zgody. Zgodą wprost są w nim tylko słowa człowieka z tej wiadomości,
a nie treść, którą ułożył Kamil.

Wynik trafia tylko do rozmowy, w której padła prośba, do rozmowy prywatnej osoby, która zleca, albo do aplikacji
właściciela. Na inny kanał i do innych ludzi nowe zlecenie pisze zwykłymi narzędziami, więc tam pyta ten sam wspólny
mechanizm zgód."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import kolejka as kol
from openkamil import pliki, pliki_zlecen
from openkamil.dawne_rozmowy import _konta, _skrot, _wlasciciel
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, ZlecenieWKolejce
from openkamil.jezyk_okna import dwa, wersja
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

TU, PRYWATNIE, APLIKACJA = "tu", "prywatnie", "aplikacja"
KOMUNIKATORY = {"slack": "Slacku", "teams": "Teams", "telegram": "Telegramie", "discord": "Discordzie"}
MAX_ZLECEN = 5  # z jednej prośby; więcej to już stałe zadanie albo praca na części w jednym zleceniu
MAX_NAZWA = 60
MIN_ZADANIE = 15
ZNAK = "osobne zlecenie z rozmowy"  # w nocie nowego zlecenia: z niego nie powstają następne
_NR = re.compile(r"z(\d+)-")
_zapis = threading.Lock()

BEZ_KOLEJKI = "Tutaj nie założę osobnego zlecenia, bo kolejka zleceń nie działa. Zrób to w tej rozmowie."
JUZ_OSOBNE = (
    "To już jest osobne zlecenie, więc nie zakładam z niego następnych. Zrób tę pracę tutaj; większą podziel na części."
)
ZA_DUZO = (
    f"Z tej prośby powstało już {MAX_ZLECEN} osobnych zleceń i na tym koniec. Resztę zrób tutaj albo połącz w jedno "
    "zlecenie, a osobie powiedz, co już ruszyło."
)


def _odcisk(p: Praca, zadanie: str, gdzie: str) -> str:
    """Ta sama praca po restarcie albo limicie woła narzędzie drugi raz: po tym poznajemy, że zlecenie już jest."""
    czyje = p.zlecenie or f"{uuid.uuid4()}"
    tresc = json.dumps([czyje, " ".join(zadanie.split()), gdzie], ensure_ascii=False)
    return hashlib.sha256(tresc.encode()).hexdigest()[:12]


def _wiersze_po(p: Praca) -> list[dict]:
    """Zlecenia założone po tym, z którego Kamil teraz pracuje."""
    if (m := _NR.search(p.zlecenie or "")) is None:
        return []
    z = ZlecenieWKolejce
    with sesja() as s:
        return [json.loads(d) for d in s.scalars(select(z.dane).where(z.id > int(m.group(1))).limit(500))]


def _osobne(p: Praca) -> bool:
    if (m := _NR.search(p.zlecenie or "")) is None:
        return False
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, int(m.group(1)))
        return w is not None and ZNAK in (json.loads(w.dane).get("nota") or "")


def _nota(p: Praca, odcisk: str) -> str:
    return (
        f"To {ZNAK} (sprawa {p.zlecenie or '-'}/{odcisk}). Tamtej rozmowy tu nie widać: wszystko, co potrzebne, jest w "
        "treści zadania i w plikach. Zrób tylko to zadanie, resztą zajmuje się tamta rozmowa, a wynik podaj tutaj."
    )


def _pliki(p: Praca, nazwy: list[str]) -> list[Path]:
    katalogi = p.katalogi()
    znalezione = [pliki.znajdz(n, katalogi) for n in dict.fromkeys(n.strip() for n in nazwy if n.strip())]
    if len(znalezione) > pliki_zlecen.MAX_PLIKOW:
        raise BladPamieci(f"do jednego zlecenia wejdzie najwyżej {pliki_zlecen.MAX_PLIKOW} plików")
    if sum(f.stat().st_size for f in znalezione) > pliki_zlecen.MAX_RAZEM:
        raise BladPamieci(
            f"te pliki mają razem ponad {pliki_zlecen.MAX_RAZEM // (1024 * 1024)} MB. Podaj mniej plików albo zrób tę "
            "część tutaj"
        )
    return znalezione


def _skopiuj(zid: str, z: list[Path]) -> Path | None:
    """Pliki do katalogu nowego zlecenia: katalog tego, z którego powstało, znika po odpowiedzi."""
    if not z:
        return None
    k = pliki_zlecen.katalog_wejscia(zid)
    k.mkdir(parents=True, exist_ok=True)
    for f in z:
        shutil.copy2(f, k / f.name)
    return k


# --- komunikatory --------------------------------------------------------------------------------------------------------


def _konto_na_wynik(p: Praca, gdzie: str) -> tuple[str, str, str]:
    """(komunikator, zespół, osoba): do kogo pisać prywatnie. Zawsze osoba, która zleca."""
    konta = [x for x in _konta(p) if x[0] in KOMUNIKATORY and (gdzie == PRYWATNIE or x[0] == gdzie)]
    k = kol.aktywna()
    if polaczone := [x for x in konta if k is not None and k.rozmowa_kanalu(x[0]) is not None]:
        return polaczone[0]
    gdzie_to = "żadnym połączonym komunikatorze" if gdzie == PRYWATNIE else KOMUNIKATORY[gdzie]
    raise BladPamieci(
        f"nie mam jak napisać prywatnie do tej osoby w {gdzie_to}. Załóż zlecenie z gdzie={TU} "
        "i powiedz osobie, gdzie zobaczy wynik"
    )


def _w_komunikatorze(p: Praca, zadanie: str, nazwa: str, odcisk: str, z: list[Path], gdzie: str) -> str:
    k = kol.aktywna()
    osoba_tu = (p.kto or "").split(":", 2)[-1]
    if gdzie == TU:
        kanal, zespol, osoba, prywatna = p.miejsce.kanal, p.miejsce.zespol, osoba_tu, p.gdzie.prywatna
    else:
        (kanal, zespol, osoba), prywatna = _konto_na_wynik(p, gdzie), True
    rozmowa = k.rozmowa_kanalu(kanal)
    if rozmowa is None:
        raise BladPamieci(f"komunikator {kanal} nie jest teraz połączony")
    cel = p.miejsce.rozmowa if gdzie == TU else rozmowa.kanal.rozmowa_prywatna(osoba)
    if not cel:
        raise BladPamieci(
            f"w {KOMUNIKATORY.get(kanal, kanal)} mogę pisać prywatnie dopiero, gdy osoba sama napisze do mnie pierwszą "
            f"wiadomość. Załóż zlecenie z gdzie={TU} i powiedz jej o tym"
        )
    # Po angielsku tylko z tego, co wiemy o tej osobie; na kanale nota nie zdradza nic poza nazwą zadania.
    nota = str(wersja(dwa("Robię to osobno: {}. Wynik napiszę tutaj.", nazwa), p.en))
    jako = getattr(rozmowa.kanal, "napisz_jako", None) if gdzie == TU else None
    nr = jako(p.miejsce, nota) if jako is not None else rozmowa.kanal.napisz(cel, nota)
    if not nr:
        raise BladPamieci("wiadomość, która zaczyna nowe zlecenie, nie wyszła")
    tu = Miejsce(kanal, zespol, cel, nr)
    if (prawdziwe := getattr(rozmowa.kanal, "prawdziwe", None)) is not None:
        tu = prawdziwe(tu)
    with sesja() as s:
        zamkniety = prywatna or dziennik.zamkniety(s, p.miejsce)
        dziennik.prowadz(s, tu, osoba, zamkniety=zamkniety)
    rozmowa._zapisz_kamila(tu, nr, nota)
    rozmowa.wznow(
        tu,
        osoba,
        None,
        zadanie,
        prywatna,
        wiadomosc=nr,
        zalaczniki=_skopiuj(f"o{odcisk}", z),
        od_innej=p.od_innej,
        slowa=_slowa(p),
        informacja=_nota(p, odcisk),
    )
    gdzie_to = (
        "w nowym wątku tej rozmowy" if gdzie == TU else f"w rozmowie prywatnej w {KOMUNIKATORY.get(kanal, kanal)}"
    )
    if (klient := getattr(rozmowa.kanal, "client", None)) is not None and kanal == "slack":
        from openkamil.kanaly.slack_zlec import _link

        if adres := _link(klient, tu):
            return f"{gdzie_to} ({adres})"
    return gdzie_to


def _slowa(p: Praca) -> str:
    return p.slowa[0] if p.slowa else ""


# --- aplikacja -----------------------------------------------------------------------------------------------------------


def do_kolejki(zid: str, d: dict[str, Any]) -> None:
    """Praca w rozmowie z aplikacji, którą od początku prowadzi kolejka. `d`: `kolejka.zapisz` razem z polem `okno`."""
    from openkamil import zlecenia_okna
    from openkamil.rutyny import aplikacja

    with sesja() as s:
        w = ZlecenieWKolejce(
            stan=kol.CZEKA,
            zrodlo=zlecenia_okna.ZRODLO,
            kanal=aplikacja.KANAL,
            zespol="",
            rozmowa=zid,
            watek=zid,
            wiadomosc=zid,
            zlecajacy=aplikacja.WLASCICIEL,
            dane="{}",
            proby=0,
            utworzono=kol._teraz(),
        )
        s.add(w)
        s.flush()
        d["ciag"] = kol._nowy_ciag(w)
        w.dane = json.dumps(d, ensure_ascii=False)
    if (k := kol.aktywna()) is not None:
        k.obudz()


def _w_aplikacji(p: Praca, zadanie: str, nazwa: str, odcisk: str, z: list[Path]) -> str:
    """Nowa rozmowa na liście w aplikacji i jej zlecenie w kolejce, tak jak praca z okna przejęta przez kolejkę."""
    from openkamil import rozmowy_aplikacji
    from openkamil.rutyny import aplikacja

    zid, teraz = f"o{odcisk}", int(time.time() * 1000)
    # Słowa człowieka stoją w rozmowie jako jego, a treść od Kamila jako Kamila: późniejsze wiadomości biorą zgodę
    # wprost tylko z tych pierwszych.
    msgs: list[dict[str, Any]] = [{"id": teraz, "kto": "ty", "tekst": _slowa(p)}] if _slowa(p).strip() else []
    msgs.append({"id": teraz + 1, "kto": "kamil", "tekst": str(wersja(dwa("Robię to osobno: {}", zadanie), p.en))})
    msgs.append({"id": teraz + 2, "kto": "pracuje"})
    rozmowy_aplikacji.dopisz_zlecenie(
        zid,
        {
            "powstalo": teraz,
            "tytul": nazwa,
            "kanal": aplikacja.KANAL,
            "dostep": "ja",
            "osoby": [aplikacja.WLASCICIEL],
            "wlasciciel": aplikacja.WLASCICIEL,
            "msgs": msgs,
        },
    )
    zl = Zlecenie(
        aplikacja.miejsce(zid),
        aplikacja.WLASCICIEL,
        zadanie,
        [],
        True,
        zalaczniki=_skopiuj(zid, z),
        slowa=_slowa(p),
        nota=_nota(p, odcisk),
        od_innej=p.od_innej,
    )
    d = json.loads(kol.zapisz(zl, zid))
    d["okno"] = {
        "zid": zid,
        "odpowiedz": teraz + 2,
        "tekst": zadanie,
        "historia": "",
        "slowa": [],
        "skad": aplikacja.SKAD,
        "wybor": dict.fromkeys(("dostawca", "konto", "model", "wysilek")),
        "uwagi": "",
    }
    do_kolejki(zid, d)
    return tu("w nowej rozmowie na liście w aplikacji OpenKamil")


# --- narzędzie -----------------------------------------------------------------------------------------------------------


def zaloz(p: Praca, a: dict) -> str:
    zadanie = (a.get("zadanie") or "").strip()
    if len(zadanie) < MIN_ZADANIE:
        raise BladPamieci(
            "`zadanie` musi mówić samo za siebie: co zrobić, na jakich danych i co ma być wynikiem. Nowe zlecenie nie "
            "widzi tej rozmowy"
        )
    gdzie = (a.get("gdzie") or TU).strip().lower()
    if gdzie not in (TU, PRYWATNIE, APLIKACJA, *KOMUNIKATORY):
        raise BladPamieci(
            f"nieznane gdzie={gdzie}. Wynik wróci tu ({TU}), w wiadomości prywatnej ({PRYWATNIE}) albo do aplikacji "
            f"({APLIKACJA}). Gdy ma trafić na inny kanał albo do kogoś, załóż zlecenie z gdzie={TU} i wpisz to w zadanie"
        )
    if p.aplikacja is not None and gdzie == TU:
        gdzie = APLIKACJA
    if gdzie == APLIKACJA and not _wlasciciel(p):
        raise BladPamieci(
            f"aplikację OpenKamil ma tylko właściciel tego Kamila. Dla tej osoby wybierz gdzie={TU} albo {PRYWATNIE}"
        )
    if kol.aktywna() is None:
        return BEZ_KOLEJKI
    if _osobne(p):
        return JUZ_OSOBNE
    odcisk = _odcisk(p, zadanie, gdzie)
    nazwa = _skrot(a.get("nazwa") or zadanie, MAX_NAZWA)
    z = _pliki(p, list(a.get("pliki") or []))
    with _zapis:
        moje = [d.get("nota") or "" for d in _wiersze_po(p) if f"(sprawa {p.zlecenie or '-'}/" in (d.get("nota") or "")]
        if any(f"/{odcisk})" in n for n in moje) or _jest_w_aplikacji(odcisk):
            return f"To zlecenie („{nazwa}”) już ruszyło wcześniej, więc nie zakładam drugiego takiego samego."
        if max(len(moje), len(p.osobne)) >= MAX_ZLECEN:
            return ZA_DUZO
        if gdzie == APLIKACJA:
            dokad = _w_aplikacji(p, zadanie, nazwa, odcisk, z)
        else:
            dokad = _w_komunikatorze(p, zadanie, nazwa, odcisk, z, gdzie)
        p.osobne.append(nazwa)
    return (
        f"Założone osobne zlecenie „{nazwa}”: wynik przyjdzie {dokad}. Kamil zrobi je tam sam, więc tutaj tej części "
        "nie rób i nic w jej sprawie nie wysyłaj. Powiedz osobie jednym zdaniem, co ruszyło i gdzie będzie wynik."
    )


def _jest_w_aplikacji(odcisk: str) -> bool:
    with sesja() as s:
        return s.get(RozmowaAplikacji, f"o{odcisk}") is not None


def _z_rozmowy(p: Praca) -> bool:
    if p.rutyna is not None or p.pomocnik or p.przeglad:
        return False
    return p.aplikacja is not None or (p.miejsce is not None and p.miejsce.kanal in KOMUNIKATORY)


def narzedzia() -> list[Narzedzie]:
    from openkamil.historia_narzedzie import bez_ryzyka
    from openkamil.narzedzia import LISTA_TEKSTOW, Narzedzie

    return [
        Narzedzie(
            "osobne_zlecenie",
            "Załóż osobne zlecenie: Kamil zrobi je obok, we własnym wątku, a ta rozmowa idzie dalej. Wynik wraca tam, "
            "gdzie osoba sobie życzy: tutaj, w wiadomości prywatnej do niej albo w aplikacji.",
            {
                "zadanie": (
                    "string",
                    True,
                    "całe zadanie własnymi słowami, zrozumiałe bez tej rozmowy: co zrobić, dane i nazwy, które tu "
                    "padły, co ma być wynikiem i dla kogo; bez prośby o założenie zlecenia",
                ),
                "nazwa": ("string", False, "krótka nazwa na liście, do 60 znaków"),
                "gdzie": (
                    "string",
                    False,
                    "gdzie ma przyjść wynik: tu (domyślnie, w nowym wątku tej rozmowy), prywatnie (do osoby, która "
                    "zleca), slack, teams, telegram albo discord (prywatnie w tym komunikatorze), aplikacja (tylko "
                    "właściciel)",
                ),
                "pliki": (LISTA_TEKSTOW, False, "nazwy plików z tej rozmowy potrzebne do tego zadania"),
            },
            zaloz,
            "Osoba chce, żeby coś szło osobno albo obok, prosi o kilka niezależnych rzeczy naraz albo chce wynik w innym "
            "miejscu niż ta rozmowa. Na stałą porę jest stałe zadanie, a zwykłą prośbę zrób po prostu tutaj.",
            dla=_z_rozmowy,
            poza_dla="Osobne zlecenie zakłada się tylko z rozmowy z człowiekiem. Zrób tę pracę tutaj.",
            powtarzalne=True,
            **bez_ryzyka(),
        )
    ]
