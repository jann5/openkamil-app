"""Karty, które czekają na człowieka (pytania i prośby o możliwość), po ponownym uruchomieniu aplikacji.

Szkice do zgody mają swoją tabelę. Pytania (pytania.py) i prośby (uwaga.py) żyją w pamięci programu, więc po restarcie
karta dalej wisiałaby na czacie, a kliknięcie nic by nie dało. Dlatego czekająca karta jest też zapisana przy zleceniu,
z którego powstała: znika razem z nim (porządki, „Usuń moje dane”) i nie potrzebuje własnej tabeli.

Prośba z okna aplikacji („Połącz…” pod odpowiedzią) nie ma zlecenia w kolejce, a kafelek z nią zostaje w rozmowie. Czeka
więc w małym pliku w katalogu danych, dopóki Kamil nie wróci do zadania.

Prośby z okna przeglądarki zostają tylko w pamięci: po restarcie nie ma już okna, które człowiek miałby przejąć.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil import formularze_okna, pytania, uwaga
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce

if TYPE_CHECKING:
    from openkamil.rozmowa.model import Zlecenie

    Karta = pytania.Ankieta | uwaga.Prosba

log = logging.getLogger(__name__)

POLE = "karty"  # w `dane` zlecenia: id karty -> jej zapis
PLIK_OKNA = "prosby-okna.json"  # w katalogu danych: id prośby z okna aplikacji -> jej zapis
OBOK_OKNA = f".{PLIK_OKNA}.nowy"  # nowa treść, zanim zastąpi starą
COFNIJ_S = 15 * 60  # tyle prośba skasowana z wiadomością czeka na „Cofnij”
_plik = threading.Lock()
_odlozone: dict[str, tuple[float, str, uwaga.Prosba]] = {}  # id -> kiedy, stan sprzed usunięcia, prośba


def _zapis(k: Karta, slowa: str) -> dict:
    from openkamil import kolejka

    d = {
        "kto": k.kto,
        "osoba": k.osoba,
        "utworzono": k.utworzono,
        "en": k.en,
        "miejsce": asdict(k.miejsce) if k.miejsce is not None else None,
        "zadanie": k.zadanie,
        "wiadomosc": k.wiadomosc,
        "slowa": slowa,
    }
    if isinstance(k, pytania.Ankieta):
        return {
            **d,
            "pytania": [
                [p.tekst, list(p.opcje), *([p.rodzaj, p.propozycja, p.na_zewnatrz, p.cel] if p.rodzaj else [])]
                for p in k.pytania
            ],
            "tytul": k.tytul,
            "na_kanale": k.na_kanale,
            "pliki": str(k.pliki) if k.pliki is not None else None,
            "odpowiedzi": list(k.odpowiedzi),
            **({"przekazane": k.przekazane} if k.przekazane else {}),
            **({"zuzyte": k.zuzyte} if k.zuzyte else {}),
            "wznowienie": kolejka._sesja_ai(k.wznowienie),  # noqa: SLF001
        }
    return {**d, "co": k.strona, "jak": k.opis, "usluga": k.usluga, "bylo": list(k.bylo), "czego": k.czego}


def _zmien(zlecenie: int, zmiana: Callable[[dict], None]) -> None:
    from openkamil import kolejka

    k = kolejka.aktywna()
    if k is None:
        return
    try:
        k.zmien_dane(zlecenie, zmiana)
    except Exception:  # noqa: BLE001 - karta działa dalej z pamięci, tylko nie przetrwa restartu
        log.warning("zapis karty przy zleceniu %s", zlecenie, exc_info=True)


def zapamietaj(zl: Zlecenie, k: Karta, od_razu: bool = True) -> None:
    """Karta czeka na człowieka: zapis przy zleceniu `zl`, a potem po każdej odpowiedzi i po jej zamknięciu.
    `od_razu=False`: zapis już jest (start aplikacji)."""
    id_ = getattr(zl.sterowanie, "id", None)
    if id_ is None or (isinstance(k, uwaga.Prosba) and k.z_przegladarki):
        return
    slowa = zl.wlasne

    def zmiana(d: dict) -> None:
        karty = d.setdefault(POLE, {})
        if k.stan == pytania.CZEKA:  # ten sam stan ma czekająca prośba
            karty[k.id] = _zapis(k, slowa)
        else:
            karty.pop(k.id, None)
        if not karty:
            del d[POLE]

    k.zapis = lambda: _zmien(id_, zmiana)
    if od_razu:
        k.zapis()


def przenies(zl: Zlecenie, z: int, na: int) -> None:
    """Czekające karty zlecenia `z` przechodzą na jego dalszy ciąg `na`, także w zapisie dla restartu."""
    from openkamil.sterowanie import Sterowanie

    for k in pytania.przenies(z, na):
        if k.miejsce is None:
            continue
        zapamietaj(replace(zl, sterowanie=Sterowanie(na)), k)
        _zmien(z, functools.partial(_usun, id_=k.id))


def _usun(d: dict, id_: str) -> None:
    if (karty := d.get(POLE)) is not None:
        karty.pop(id_, None)
        if not karty:
            del d[POLE]


def przywroc() -> int:
    """Start aplikacji: czekające karty wracają do pamięci. Zwraca, ile ich jest."""
    from openkamil import kolejka

    ile = 0
    with sesja() as s:
        wiersze = s.scalars(select(ZlecenieWKolejce).where(ZlecenieWKolejce.dane.contains(f'"{POLE}": {{'))).all()
        for w in wiersze:
            d = json.loads(w.dane)
            karty = d.get(POLE)
            if not isinstance(karty, dict):  # to samo słowo w treści zlecenia
                continue
            for id_, zapis in list(karty.items()):
                try:
                    k = _karta(id_, zapis)
                    czeka = w.stan in (kolejka.ODDAJE, kolejka.CZEKA_NA_OSOBE)
                    if k.miejsce is None and not czeka:  # karta wyszła przy innym zleceniu
                        del karty[id_]
                        continue
                    if time.time() - k.utworzono > pytania.WAZNOSC_S:
                        del karty[id_]
                        if isinstance(k, pytania.Ankieta):
                            pytania.zwolnij(k)
                        continue
                    _podlacz(w, k, zapis)
                    ile += 1
                except Exception:  # noqa: BLE001 - jeden zły zapis nie zatrzymuje startu
                    log.warning("karta %s zlecenia %s nie wróciła", id_, w.id, exc_info=True)
            if not karty:
                del d[POLE]
            w.dane = json.dumps(d, ensure_ascii=False)
    try:
        ile += _przywroc_okno()
    except Exception:  # noqa: BLE001 - jeden zły zapis nie zatrzymuje startu
        log.warning("prośby z okna aplikacji nie wróciły", exc_info=True)
    if ile:
        log.info("karty, które czekają na człowieka: %s", ile)
    return ile


def _karta(id_: str, z: dict) -> Karta:
    from openkamil.kolejka import sesja_z_zapisu
    from openkamil.rozmowa.model import Miejsce

    wspolne = {
        "en": z["en"],
        "miejsce": Miejsce(**z["miejsce"]) if z["miejsce"] else None,
        "zadanie": z["zadanie"],
        "wiadomosc": z["wiadomosc"],
    }
    if "pytania" not in z:
        kto = (z["kto"], z["osoba"], z["utworzono"])
        usluga = {"usluga": z.get("usluga") or "", "bylo": tuple(z.get("bylo") or ())}  # starszy zapis ich nie ma
        usluga["czego"] = z.get("czego") or ""
        return uwaga.Prosba(id_, uwaga.MOZLIWOSC, z["jak"], z["co"], *kto, slowa=z["slowa"], **usluga, **wspolne)
    return pytania.Ankieta(
        id_,
        tuple(pytania.Pytanie(t, tuple(o), *pole) for t, o, *pole in z["pytania"]),
        z["kto"],
        z["osoba"],
        z["utworzono"],
        odpowiedzi=list(z["odpowiedzi"]),
        przekazane=int(z.get("przekazane") or 0),
        zuzyte=int(z.get("zuzyte") or 0),
        tytul=z.get("tytul") or "",
        na_kanale=bool(z.get("na_kanale")),
        pliki=Path(z["pliki"]) if z.get("pliki") else None,
        wznowienie=sesja_z_zapisu(z["wznowienie"]),
        **wspolne,
    )


def _podlacz(w: ZlecenieWKolejce, k: Karta, z: dict) -> None:
    from openkamil import kolejka
    from openkamil.sterowanie import Sterowanie

    zl, _ = kolejka.odczytaj(w)
    ankieta = isinstance(k, pytania.Ankieta)
    w_toku = ankieta and k.miejsce is not None and w.stan == kolejka.CZEKA  # praca ruszy dalej i dostanie odpowiedź
    if ankieta and (k.formularz or w_toku):
        k.zlecenie, k.pokazana, k.w_toku = w.id, k.miejsce is not None, w_toku
    if k.miejsce is not None:  # bez miejsca: odpowiedź z tą kartą sama jeszcze czeka na oddanie (oddawanie.py)
        zl = replace(zl, miejsce=k.miejsce, slowa=z["slowa"])

        def rozmowa():  # noqa: ANN202 - komunikator podłącza się po starcie, więc szukamy go dopiero przy kliknięciu
            r = kolejka.kolejka().rozmowa_kanalu(zl.miejsce.kanal)
            if r is None:
                raise RuntimeError(f"komunikator {zl.miejsce.kanal} nie jest podłączony")
            return r

        def wznow(karta: Karta) -> None:
            (rozmowa().wznow_po_pytaniach if ankieta else rozmowa().wznow_po_prosbie)(zl, karta)

        def odswiez(karta: Karta) -> None:
            f = getattr(rozmowa().kanal, "odswiez_pytania" if ankieta else "odswiez_prosbe", None)
            if f is not None:
                f(karta)

        k.wznow, k.odswiez = wznow, odswiez
        if not ankieta:
            k.mozna_wznowic = lambda: (
                (q := kolejka.aktywna()) is not None and q.rozmowa_kanalu(k.miejsce.kanal) is not None
            )
    zapamietaj(replace(zl, sterowanie=Sterowanie(w.id)), k, od_razu=False)
    (pytania if ankieta else uwaga).przywroc(k)
    if not ankieta:
        from openkamil.rutyny import aplikacja

        aplikacja.przywroc_prosbe(k)


# --- okno aplikacji -----------------------------------------------------------------------------------------------------
def _plik_okna() -> Path:
    return ustawienia().katalog_danych / PLIK_OKNA


def _odczytaj_okno(teraz: float | None = None) -> dict[str, dict]:
    try:
        d = json.loads(_plik_okna().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("nie odczytano próśb z okna aplikacji", exc_info=True)
        return {}
    if not isinstance(d, dict):
        return {}
    od = (teraz or time.time()) - uwaga.TRZYMAMY_S
    return {k: z for k, z in d.items() if isinstance(z, dict) and z.get("utworzono", 0) > od}


def _podmien_okno(d: dict[str, dict]) -> None:
    """Cały plik od nowa, tylko dla konta, na którym działa Kamil: są w nim słowa osoby. Wołać z `_plik`."""
    cel = _plik_okna()
    if not d:
        cel.unlink(missing_ok=True)
        return
    cel.parent.mkdir(parents=True, exist_ok=True)
    obok = cel.with_name(OBOK_OKNA)
    obok.unlink(missing_ok=True)  # prawa daje dopiero utworzenie pliku
    with os.fdopen(os.open(obok, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(obok, cel)


def _zapisz_okno(p: uwaga.Prosba) -> None:
    """Zostaje prośba, po której Kamil ma jeszcze wrócić do zadania. Reszta znika z pliku."""
    try:
        with _plik:
            czeka = p.stan == uwaga.CZEKA or (p.stan == uwaga.ZROBIONE and bool(p.usluga) and not p.odebrana)
            d = _odczytaj_okno()
            d.pop(p.id, None)
            if czeka and p.miejsce is None and p.utworzono > time.time() - uwaga.TRZYMAMY_S:
                stan = {"stan": p.stan, "podlaczona": p.podlaczona, "rozmowa": p.rozmowa, "zalogowany": p.zalogowany}
                d[p.id] = {**_zapis(p, p.slowa or ""), **stan}
            _podmien_okno(d)
    except OSError:  # prośba działa dalej z pamięci, tylko nie przetrwa restartu
        log.warning("zapis prośby z okna aplikacji", exc_info=True)


def zapisz_formularz_okna(a: pytania.Ankieta, okno: dict) -> None:
    """Formularz z rozmowy w aplikacji zostaje w pliku, dopóki czeka: praca, z której powstał, już się mogła skończyć."""
    try:
        with _plik:
            d = _odczytaj_okno()
            d.pop(a.id, None)
            if a.stan == pytania.CZEKA:
                miejsce = {"rozmowa": okno["zid"], "okno": okno, "zlecenie": a.zlecenie}
                d[a.id] = {**_zapis(a, okno.get("wlasne") or ""), **miejsce}
            _podmien_okno(d)
    except OSError:  # formularz działa dalej z pamięci, tylko nie przetrwa restartu
        log.warning("zapis formularza z okna aplikacji", exc_info=True)


def porzadki_okna(teraz: float | None = None, rozmowa: str = "") -> None:
    """Słowa osoby nie zostają na dysku dłużej niż prośba: znikają po `uwaga.TRZYMAMY_S` i razem z usuniętą rozmową."""
    _zapomnij_odlozone(rozmowa)
    try:
        with _plik:
            _plik_okna().with_name(OBOK_OKNA).unlink(missing_ok=True)  # po zapisie przerwanym w połowie
            try:
                bylo = _plik_okna().read_text(encoding="utf-8")
            except FileNotFoundError:
                return
            except UnicodeDecodeError:
                bylo = ""  # nic już z niego nie wróci, więc też znika
            zostaje = {k: z for k, z in _odczytaj_okno(teraz).items() if not rozmowa or z.get("rozmowa") != rozmowa}
            if json.dumps(zostaje, ensure_ascii=False) != bylo:
                _podmien_okno(zostaje)
    except OSError:
        log.warning("porządki w prośbach z okna aplikacji", exc_info=True)


def zapomnij_rozmowe(id_: str) -> None:
    """Człowiek usunął rozmowę w oknie: jej prośby znikają z pamięci i z pliku."""
    formularze_okna.zapomnij(id_)
    uwaga.wycofaj([p.id for p in uwaga.z_rozmowy(id_)])
    porzadki_okna(rozmowa=id_)  # także zapis, który po starcie nie wrócił do pamięci


def _zapomnij_odlozone(rozmowa: str = "") -> None:
    """Te z usuniętej rozmowy i te, na których „Cofnij” jest już za późno."""
    od = time.monotonic() - COFNIJ_S
    for id_, (kiedy, _stan, p) in list(_odlozone.items()):
        if kiedy < od or (rozmowa and p.rozmowa == rozmowa):
            _odlozone.pop(id_, None)


def odloz_okno(rozmowa: str, ids: set[str]) -> None:
    """Człowiek usunął wiadomość, z którą zeszły kafelki tych próśb: znikają z pamięci i z pliku. Na „Cofnij” czekają
    chwilę w samej pamięci programu."""
    formularze_okna.odloz(rozmowa, ids)
    for p in uwaga.z_rozmowy(rozmowa) if ids else []:
        stan = p.stan
        if p.id in ids and uwaga.wycofaj([p.id]):
            _odlozone[p.id] = (time.monotonic(), stan, p)


def oddaj_okno(rozmowa: str, ids: set[str]) -> None:
    """„Cofnij”: kafelek znów działa, także po następnym uruchomieniu aplikacji."""
    formularze_okna.oddaj(rozmowa, ids)
    _zapomnij_odlozone()
    for id_ in ids & _odlozone.keys():
        _kiedy, stan, p = _odlozone[id_]
        if p.rozmowa != rozmowa:
            continue
        del _odlozone[id_]
        p.stan = stan
        uwaga.przywroc(p)
        if p.zapis is not None:
            p.zapis()


def zapamietaj_okno(id_: str) -> None:
    """Prośba z okna aplikacji ma już treść zadania: zapis teraz i po każdej zmianie."""
    from openkamil import rozmowy_aplikacji, slowa_rozmow

    p = uwaga.prosba(id_)
    if p is None or p.z_przegladarki or p.miejsce is not None or not p.zadanie:
        return
    if rozmowy_aplikacji.usunieta(p.rozmowa):  # człowiek usunął rozmowę, zanim Kamil skończył
        uwaga.wycofaj([p.id])
        return
    p.slowa = slowa_rozmow.z_rozmowy(
        p.rozmowa, p.zadanie
    )  # po restarcie nie będzie już wiadomo, co napisał sam człowiek
    p.zapis = lambda: _zapisz_okno(p)
    p.zapis()


def _przywroc_okno() -> int:
    porzadki_okna()
    with _plik:
        zapisane = _odczytaj_okno()
    ile = 0
    for id_, z in zapisane.items():
        try:
            p = _karta(id_, z)
            if "okno" in z:
                p.pokazana, p.zlecenie = True, z.get("zlecenie")
                formularze_okna.podlacz(p, z["okno"])
                pytania.przywroc(p)
                ile += 1
                continue
            p.stan, p.podlaczona, p.rozmowa = z["stan"], z["podlaczona"], z["rozmowa"]
            p.zalogowany = bool(z.get("zalogowany"))  # zapis ze starszej wersji tego nie ma
        except (KeyError, TypeError, ValueError):
            log.warning("prośba %s z okna aplikacji nie wróciła", id_, exc_info=True)
            continue
        p.zapis = lambda p=p: _zapisz_okno(p)
        uwaga.przywroc(p)
        ile += 1
    return ile


def zapomnij_okno() -> None:
    """„Usuń moje dane”: prośby znikają z pamięci, a sam plik usuwa dane_osoby.py."""
    formularze_okna.zapomnij()
    uwaga.wycofaj([p.id for p in uwaga.z_okna()])
    _odlozone.clear()
    porzadki_okna()
