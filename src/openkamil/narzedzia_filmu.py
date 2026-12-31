"""Narzędzia: złożenie filmu MP4, nagranie lektora głosem systemu i obejrzenie filmu.

Film powstaje dłużej, niż program AI czeka na narzędzie, więc praca idzie w tle, a narzędzie co chwilę mówi, ile już
zrobione. Kolejne wywołanie z tą samą nazwą czeka dalej na tę samą pracę. Gotowy film wraca do modelu z klatkami do
obejrzenia, żeby Kamil widział, co odda.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import logging
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import bez_usypiania, film, film_ogladanie, lektor, nagrania
from openkamil import film_dzwiek as fd
from openkamil import film_obraz as fo
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)
Wynik = str | tuple[str, bytes, str]
Zadanie = Callable[[film.Postep, Path], Wynik]
ZE_STRONAMI = {".pdf", ".pptx", ".ppt", ".odp", ".key", ".docx", ".doc", ".odt"}
MAX_TEKSTU = 400  # napis na ekranie dłuższy niż tyle jest nie do przeczytania


# --- praca w tle ---------------------------------------------------------------------------------------------------------
@dataclass
class _WTle:
    klucz: str
    postep: film.Postep
    zatrzymaj: threading.Event
    trwa: Callable[[], bool]  # czy trwa zlecenie, które o to prosiło
    koniec: threading.Event = field(default_factory=threading.Event)
    od: float = field(default_factory=time.monotonic)
    start: float | None = None  # od kiedy naprawdę pracuje, a nie czeka na inny film
    wynik: Wynik | None = None
    blad: str = ""


_prace: dict[tuple[str, str], _WTle] = {}
_lock = threading.Lock()


def _trwa_zlecenie(p: Praca) -> Callable[[], bool]:
    """Czy zlecenie, które prosiło o film, jeszcze trwa: po „Stop” albo po odpowiedzi nikt na film nie czeka."""
    from openkamil import narzedzia

    def otwarte() -> bool:
        with narzedzia._blokada:  # noqa: SLF001
            return any(x is p for x in narzedzia._sesje.values())  # noqa: SLF001

    return otwarte if otwarte() else lambda: True


def _zlec(p: Praca, nazwa: str, klucz: str, kolej: threading.Lock, zadanie: Zadanie) -> _WTle:
    """Nowa praca albo ta sama, gdy już trwa. Inne argumenty pod tą samą nazwą to poprawka: stara się zatrzymuje."""
    id_ = (str(p.katalog_wynikow()), nazwa)
    with _lock:
        # Skończone prace dawnych zleceń trzymają klatki w pamięci, a nikt już po nie nie przyjdzie.
        for k in [k for k, x in _prace.items() if x.koniec.is_set() and not x.trwa()]:
            del _prace[k]
        stara = _prace.get(id_)
        if stara is not None and stara.klucz == klucz and not stara.blad:
            return stara
        if stara is not None:
            stara.zatrzymaj.set()
        stop, trwa = threading.Event(), _trwa_zlecenie(p)
        w = _prace[id_] = _WTle(klucz, film.Postep(lambda: stop.is_set() or not trwa()), stop, trwa)

    def pracuj() -> None:
        try:
            while not kolej.acquire(timeout=0.5):
                w.postep.krok("czekam, aż skończę inny film")
            try:
                w.start = time.monotonic()
                with bez_usypiania.praca(), tempfile.TemporaryDirectory(prefix="film-") as tmp:
                    w.wynik = zadanie(w.postep, Path(tmp))
            finally:
                kolej.release()
        except film.Przerwany:
            w.blad = "praca zatrzymana"
        except BladPamieci as e:
            w.blad = str(e)
        except MemoryError:
            w.blad = "zabrakło pamięci. Zamknij duże programy albo złóż krótszy film"
        except Exception as e:
            log.exception("film albo lektor")
            w.blad = (
                f"nie udało się ({type(e).__name__}). Spróbuj jeszcze raz; gdy błąd wróci, wywołaj z tylko_podglad i "
                "sprawdź, przy którym ujęciu"
            )
        finally:
            w.koniec.set()
            if not trwa():
                with _lock:
                    if _prace.get(id_) is w:
                        del _prace[id_]

    threading.Thread(target=pracuj, name="film", daemon=True).start()
    return w


def _poczekaj(p: Praca, w: _WTle, nazwa: str, narzedzie: str, *, film_nowy: bool = True) -> Wynik:
    dopisala = getattr(p.bramka, "obudz", None)  # nowa wiadomość osoby: model czyta ją od razu, film liczy się dalej
    do = time.monotonic() + nagrania.CZEKA_NARZEDZIE_S
    while not w.koniec.wait(max(0.0, min(1.0, do - time.monotonic()))):
        if time.monotonic() < do and not (dopisala is not None and dopisala()):
            continue
        czesc, trwa = w.postep.czesc, time.monotonic() - (w.start or time.monotonic())
        ile = f" Gotowe {round(czesc * 100)}%." if czesc else ""
        if czesc > 0.12 and trwa > 5:
            ile += f" Zostało ok. {nagrania.czas(trwa * (1 - czesc) / czesc)}."
        return (
            f"„{nazwa}” {'jeszcze powstaje' if film_nowy else 'jeszcze oglądam'}: {w.postep.co}.{ile} Praca idzie w tle, ale "
            f"tylko dopóki trwa to zlecenie, więc jeszcze nie odpowiadaj: wywołaj {narzedzie} "
            + (f"z samą nazwą „{nazwa}”" if film_nowy else "z tymi samymi argumentami")
            + ", żeby poczekać dalej."
        )
    if w.blad:
        raise BladPamieci(w.blad)
    assert w.wynik is not None  # noqa: S101
    return w.wynik


def _trwajaca(p: Praca, nazwa: str) -> _WTle | None:
    with _lock:
        return _prace.get((str(p.katalog_wynikow()), nazwa))


def _klucz(a: dict, pliki: list[Path]) -> str:
    """Te same argumenty i te same pliki. Podmieniony plik pod starą nazwą to już inny film."""
    stan = [(str(x), (s := x.stat()).st_mtime_ns, s.st_size) for x in pliki]
    return json.dumps([a, stan], sort_keys=True, ensure_ascii=False, default=str)


# --- argumenty -----------------------------------------------------------------------------------------------------------
def _liczba(x: Any, pole: str, od: float, do: float) -> float | None:
    if x is None or x == "":
        return None
    try:
        w = float(str(x).replace(",", "."))
    except ValueError:
        w = float("nan")
    if not od <= w <= do:
        raise BladPamieci(f"{pole}: liczba od {od:g} do {do:g}, a jest „{x}”")
    return w


def _tekst(x: Any) -> str:
    return "\n".join(" ".join(w.split()) for w in str(x or "").strip().splitlines()).strip()


def _wybor(x: Any, pole: str, z: list[str], domyslny: str) -> str:
    w = str(x or "").strip().lower() or domyslny
    if w not in z:
        raise BladPamieci(f"{pole}: {', '.join(k for k in z if k)}, a jest „{x}”")
    return w


@dataclass
class _Mowa:
    """Lektor ujęcia albo całego filmu, zanim powstanie nagranie: gotowy plik, sam tekst albo jedno i drugie."""

    plik: Path | None
    tekst: str


@dataclass
class _Zamowienie:
    plan: film.Plan
    strony: dict[int, list[int] | None]
    mowa: dict[int, _Mowa]  # numer ujęcia; −1: cały film
    jezyk: str
    glos: str
    tempo: float
    pliki: list[Path]


def _mowa(p: Praca, a: dict, gdzie: str) -> _Mowa | None:
    tekst = str(a.get("lektor_tekst") or "").strip()
    if nazwa := str(a.get("lektor") or "").strip():
        plik = pl.znajdz(nazwa, p.katalogi())
        if not fd.ma_dzwiek(plik):
            raise BladPamieci(f"{gdzie}lektor: w „{plik.name}” nie ma dźwięku. Podaj nagranie MP3, M4A albo WAV")
        return _Mowa(plik, tekst)
    return _Mowa(None, tekst) if tekst else None


def _zamowienie(p: Praca, a: dict) -> _Zamowienie:
    surowe = a.get("ujecia")
    if not isinstance(surowe, list) or not surowe or not all(isinstance(x, dict) for x in surowe):
        raise BladPamieci("ujecia: lista ujęć po kolei, każde z plikiem albo tekstem")
    if len(surowe) > film.MAX_UJEC:
        raise BladPamieci(f"ujecia: do {film.MAX_UJEC} w jednym filmie; podziel go na części")
    ujecia: list[film.Ujecie] = []
    strony: dict[int, list[int] | None] = {}
    mowa: dict[int, _Mowa] = {}
    pliki: list[Path] = []
    for i, u in enumerate(surowe):
        gdzie = f"ujęcie {i + 1}: "
        plik = pl.znajdz(str(u["plik"]), p.katalogi()) if str(u.get("plik") or "").strip() else None
        x = film.Ujecie(
            plik,
            _tekst(u.get("tekst")),
            _liczba(u.get("sekundy"), gdzie + "sekundy", 0.3, film.MAX_S),
            _liczba(u.get("od"), gdzie + "od", 0, 24 * 3600) or 0.0,
            _liczba(u.get("do"), gdzie + "do", 0.1, 24 * 3600),
            1.0 if (g := _liczba(u.get("glosno"), gdzie + "glosno", 0, 3)) is None else g,
            caly=u.get("caly") is True,
            ruch=u.get("ruch") is not False,
            przejscie=_wybor(u.get("przejscie"), gdzie + "przejscie", ["", *film.PRZEJSCIA], ""),
            tlo=str(u.get("tlo") or "").strip(),
            nazwa=plik.name if plik else "plansza",
        )
        fo.kolor(x.tlo, "#000000")
        if x.do is not None and x.do <= x.od:
            raise BladPamieci(f"{gdzie}do ma być później niż od ({x.od:g} s)")
        if plik is None and not x.tekst:
            raise BladPamieci(f"{gdzie}podaj plik (zdjęcie, slajd, klip) albo tekst na planszę")
        if len(x.tekst) > MAX_TEKSTU:
            raise BladPamieci(
                f"{gdzie}tekst na ekranie ma {len(x.tekst)} znaków, a mieści się {MAX_TEKSTU}. Skróć go, a resztę daj "
                "lektorowi (lektor_tekst)"
            )
        if plik is not None:
            pliki.append(plik)
            if plik.suffix.lower() in ZE_STRONAMI:
                strony[i] = _numery(u.get("strony"), gdzie)
            elif nagrania.dzwiek(plik) and not film.wideo(plik):
                raise BladPamieci(f"{gdzie}„{plik.name}” to samo nagranie dźwięku: podaj je w polu lektor albo muzyka")
        if m := _mowa(p, u, gdzie):
            mowa[i] = m
        ujecia.append(x)
    if m := _mowa(p, a, ""):
        if mowa:
            raise BladPamieci("lektor: albo jeden na cały film, albo przy ujęciach, nie oba naraz")
        mowa[-1] = m
    pliki += [m.plik for m in mowa.values() if m.plik]
    muzyka = pl.znajdz(str(a["muzyka"]), p.katalogi()) if str(a.get("muzyka") or "").strip() else None
    if muzyka is not None:
        pliki.append(muzyka)
        if not fd.ma_dzwiek(muzyka):
            raise BladPamieci(f"muzyka: w „{muzyka.name}” nie ma dźwięku. Podaj MP3, M4A albo WAV")
    napisy: bool | Path | None = {"tak": True, "nie": False, "": None}.get(
        str(a.get("napisy") or "").strip().lower(), None
    )
    if napisy is None and str(a.get("napisy") or "").strip():
        napisy = pl.znajdz(str(a["napisy"]), p.katalogi())
        pliki.append(napisy)
    glosno = _liczba(a.get("muzyka_glosno"), "muzyka_glosno", 0, 3)
    plan = film.Plan(
        ujecia,
        _wybor(a.get("format"), "format", list(fo.FORMATY), "poziom"),
        _wybor(a.get("przejscie"), "przejscie", list(film.PRZEJSCIA), "przenikanie"),
        muzyka=muzyka,
        muzyka_glosno=1.0 if glosno is None else glosno,
        napisy=napisy,
        limit=_limit(p),
    )
    return _Zamowienie(plan, strony, mowa, *_glos(a, mowa.values()), pliki)


def _glos(a: dict, mowa: Any) -> tuple[str, str, float]:
    jezyk = _wybor(a.get("jezyk"), "jezyk", ["", *lektor.JEZYKI], "")
    glos = str(a.get("glos") or "").strip()
    if czytane := "\n".join(m.tekst for m in mowa if m.plik is None):
        # Jeden język na cały film, inaczej krótkie zdanie z obcą nazwą dostałoby innego lektora.
        jezyk = jezyk or lektor.jezyk_tekstu(czytane)
        lektor.wybierz(jezyk, glos)  # brak głosu wychodzi od razu, a nie w połowie pracy
    return jezyk, glos, _liczba(a.get("tempo"), "tempo", 0.6, 1.6) or 1.0


def _numery(x: Any, gdzie: str) -> list[int] | None:
    if x in (None, "", []):
        return None
    try:
        return [int(n) for n in (x if isinstance(x, list) else [x])]
    except (TypeError, ValueError):
        raise BladPamieci(f"{gdzie}strony: numery, np. [1, 2]") from None


def _limit(p: Praca) -> int:
    from openkamil.narzedzia import _limit_wysylki

    limit = _limit_wysylki(p)[0]
    if p.miejsce is None:
        return limit
    for nazwa in (p.miejsce.kanal, f"{p.miejsce.kanal}_api"):
        try:
            limit = min(limit, getattr(importlib.import_module(f"openkamil.kanaly.{nazwa}"), "MAX_WYSYLKA", limit))
        except ImportError:
            continue
    return limit


# --- film ----------------------------------------------------------------------------------------------------------------
def _film_zloz(p: Praca, a: dict) -> Wynik:
    from openkamil.narzedzia import _oddaj

    cel = p.katalog_wynikow() / pl.nazwa_pliku(str(a.get("nazwa") or ""), ".mp4")
    if not a.get("ujecia"):
        if (w := _trwajaca(p, cel.name)) is None:
            raise BladPamieci("ujecia: podaj listę ujęć; filmu o tej nazwie teraz nie składam")
    else:
        z = _zamowienie(p, a)
        if cel in z.pliki:
            raise BladPamieci(f"„{cel.name}” to jedno z ujęć tego filmu: nadaj nowemu inną nazwę")
        zadanie = _podglad(z) if a.get("tylko_podglad") is True else _zloz(z, cel)
        w = _zlec(p, cel.name, _klucz(a, z.pliki), film.KOLEJ, zadanie)
    wynik = _poczekaj(p, w, cel.name, "film_zloz")
    if w.koniec.is_set() and cel.is_file() and not isinstance(wynik, str) and wynik[0].startswith("Gotowe"):
        _oddaj(p, cel)
    return wynik


def _przygotuj(z: _Zamowienie, tmp: Path, postep: film.Postep, *, bez_glosu: bool = False) -> film.Plan:
    plan = z.plan
    for i, m in z.mowa.items():
        postep.krok("nagrywam lektora" if m.plik is None else "czytam lektora")
        if m.plik is None and bez_glosu:
            continue
        if m.plik is None:
            n = lektor.nagraj(
                m.tekst, tmp / f"lektor{i}.m4a", jezyk=z.jezyk, glos=z.glos, tempo=z.tempo, stop=postep.stop
            )
            g = film.Glos(n.plik)
        else:
            g = film.Glos(m.plik, m.tekst)
        if i < 0:
            plan.lektor = g
        else:
            plan.ujecia[i].lektor = g
    if z.strony:
        postep.krok("rysuję slajdy i strony")
        film.rozwin(plan, z.strony, tmp)
    film.uloz(plan)
    _uwagi(plan, z)
    return plan


def _uwagi(plan: film.Plan, z: _Zamowienie) -> None:
    from PIL import Image

    male = []
    for i, u in enumerate(plan.ujecia, 1):
        if u.plik is None or u.klip or not u.zdjecie:
            continue
        try:
            with Image.open(u.plik) as img:
                if max(img.size) < max(plan.cel) * 0.5:
                    male.append(f"{i} ({img.width}×{img.height} px)")
        except (OSError, ValueError):
            continue  # HEIC i uszkodzone pliki sprawdza otwarcie obrazu
    if male:
        plan.uwagi.append(f"małe zdjęcia wyjdą nieostre, lepsze byłyby większe: ujęcie {', '.join(male)}")
    na_ekranie = "".join(u.tekst for u in plan.ujecia)
    if plan.napisy is not False:
        na_ekranie += "".join(m.tekst for m in z.mowa.values())
    if brak := fo.bez_znakow(na_ekranie):
        plan.uwagi.append(
            f"czcionka filmu nie ma znaków {' '.join(brak[:10])}: usuń je z tekstów, bo wyjdą puste ramki"
        )


def _ujecia(plan: film.Plan) -> str:
    opisy = [
        f"{i}. {nagrania.czas(u.start)}-{nagrania.czas(u.koniec)} {u.nazwa}" for i, u in enumerate(plan.ujecia[:60], 1)
    ]
    reszta = len(plan.ujecia) - len(opisy)
    return "Ujęcia: " + "; ".join(opisy) + (f"; i {reszta} dalszych" if reszta else "") + "."


def _do_sprawdzenia(plan: film.Plan) -> str:
    return f" Do sprawdzenia: {'; '.join(plan.uwagi[:12])}." if plan.uwagi else ""


def _podglad(z: _Zamowienie) -> Zadanie:
    def zrob(postep: film.Postep, tmp: Path) -> Wynik:
        plan = _przygotuj(z, tmp, postep, bez_glosu=True)
        obraz = film.szkic(plan)
        czytane = any(m.plik is None for m in z.mowa.values())
        return (
            f"Podgląd bez składania filmu (człowiek go nie dostaje). Długość: {nagrania.czas(plan.sekundy)}"
            + (", a z lektorem, którego dopiero nagram, pewnie dłużej" if czytane else "")
            + f". {_ujecia(plan)}{_do_sprawdzenia(plan)} Na obrazie środek ujęć. Gdy układ jest dobry, wywołaj bez "
            "tylko_podglad.",
            obraz,
            "image/jpeg",
        )

    return zrob


def _zloz(z: _Zamowienie, cel: Path) -> Zadanie:
    def zrob(postep: film.Postep, tmp: Path) -> Wynik:
        plan = _przygotuj(z, tmp, postep)
        w = film.zloz(plan, cel, tmp, postep)
        szer, wys = plan.cel
        dzwieki = [n for n, jest in (("lektor", z.mowa), ("muzyka", plan.muzyka), ("napisy", w.napisy)) if jest]
        return (
            f"Gotowe: {cel.name}, {nagrania.czas(w.sekundy)}, {szer}×{wys}, {cel.stat().st_size / 1024**2:.1f} MB, MP4 "
            f"(otworzy się w przeglądarce, na telefonie i w komunikatorze). Ma: {', '.join(dzwieki) or 'sam obraz'}. "
            f"{_ujecia(plan)}{_do_sprawdzenia(plan)} Na obrazie klatki z gotowego pliku: obejrzyj je, zanim odpowiesz. "
            "Plik trafi do wątku razem z Twoją odpowiedzią. Poprawka: wywołaj jeszcze raz z tą samą nazwą i całą listą "
            "ujęć, plik się podmieni.",
            w.arkusz,
            "image/jpeg",
        )

    return zrob


# --- lektor --------------------------------------------------------------------------------------------------------------
def drogi_glosu(p: Praca) -> str:
    """Skąd w tej chwili może być głos i czego brakuje, żeby Kamil wybrał sam, bez pytania człowieka."""
    from openkamil.przegladarka import wybor

    czesci = []
    if sys.platform in ("darwin", "win32"):
        for j, po in lektor.JEZYKI.items():
            try:
                lista = [g for g in lektor.glosy(j) if g.krotka.lower() not in lektor.ZABAWNE]
            except BladPamieci:
                lista = []
            nazwy = ", ".join(dict.fromkeys(g.krotka for g in lista[:4]))
            if not lista:
                czesci.append(f"po {po} ten komputer nie czyta. {lektor._jak_dodac(j)}")  # noqa: SLF001
            elif lista[0].jakosc:
                czesci.append(f"lektor_nagraj czyta po {po} głosem lepszej jakości ({nazwy})")
            else:
                czesci.append(f"lektor_nagraj czyta po {po} zwykłym głosem systemu ({nazwy}), słychać, że to komputer")
    else:
        czesci.append(lektor.BEZ_GLOSU if isinstance(lektor.BEZ_GLOSU, str) else str(lektor.BEZ_GLOSU))
    strony = [x["strona"] for x in wybor.zalogowane_strony(p, "")][:12]
    czesci.append(
        f"w przeglądarce Kamila człowiek jest zalogowany na: {', '.join(strony)}; serwis z głosem działa tam z jego konta, a "
        "pobrane nagranie podasz jako dźwięk o roli mowa"
        if strony
        else "w przeglądarce Kamila nie ma zalogowanego konta, więc naturalnego głosu z serwisu na razie nie ma"
    )
    return "; ".join(czesci) + "."


def _lektor_nagraj(p: Praca, a: dict) -> Wynik:
    from openkamil.narzedzia import _oddaj

    cel = p.katalog_wynikow() / pl.nazwa_pliku(str(a.get("nazwa") or ""), ".m4a")
    tekst = str(a.get("tekst") or "").strip()
    if not tekst:
        if (w := _trwajaca(p, cel.name)) is None:
            return f"Nic nie nagrywam, bo nie ma tekstu. Skąd teraz może być głos: {drogi_glosu(p)}"
    else:
        jezyk, glos, tempo = _glos(a, [_Mowa(None, tekst)])

        def zrob(postep: film.Postep, tmp: Path) -> Wynik:
            postep.krok("nagrywam lektora")
            n = lektor.nagraj(tekst, cel, jezyk=jezyk, glos=glos, tempo=tempo, stop=postep.stop)
            inne = [g.krotka for g in lektor.glosy(jezyk) if g.krotka.lower() not in lektor.ZABAWNE and g != n.glos]
            return (
                f"Gotowe: {cel.name}, {nagrania.czas(n.sekundy)}, czyta {n.glos.krotka} po {lektor.JEZYKI[jezyk]}."
                + (f" Inne głosy: {', '.join(dict.fromkeys(inne[:8]))}." if inne else "")
                + " Plik trafi do wątku razem z Twoją odpowiedzią i ma w środku czasy zdań, więc film_zloz zrobi z niego "
                "napisy (pole lektor). Jak brzmi, oceni dopiero człowiek: Ty go nie słyszysz.\nKiedy pada które zdanie "
                "(sekundy, do zgrania z obrazem w film_scena):\n"
                + "\n".join(f"{od:.2f}-{do:.2f} {z}" for od, do, z in n.zdania)
            )

        w = _zlec(p, cel.name, _klucz(a, []), lektor.KOLEJ, zrob)
    wynik = _poczekaj(p, w, cel.name, "lektor_nagraj")
    if w.koniec.is_set() and cel.is_file():
        _oddaj(p, cel)
    return wynik


# --- oglądanie -----------------------------------------------------------------------------------------------------------
_OGLADANIE = threading.Lock()


def _film_obejrzyj(p: Praca, a: dict) -> Wynik:
    skad = str(a.get("film") or "").strip()
    if not skad:
        raise BladPamieci("film: podaj nazwę pliku zlecenia albo pełny adres pliku filmu (https://…)")
    od = _liczba(a.get("od"), "od", 0, 24 * 3600)
    do = _liczba(a.get("do"), "do", 0.1, 24 * 3600)
    if do is not None and do <= (od or 0):
        raise BladPamieci(f"do ma być później niż od ({od or 0:g} s)")
    z_linku = film_ogladanie.link(skad)
    plik = None if z_linku else pl.znajdz(skad, p.katalogi())
    if plik is not None and nagrania.dzwiek(plik) and not film.wideo(plik):
        raise BladPamieci(f"„{plik.name}” to samo nagranie dźwięku: przeczytaj je przez plik_czytaj")
    folder = p.katalog_wynikow()

    def zrob(postep: film.Postep, tmp: Path) -> Wynik:
        o = film_ogladanie.obejrzyj(
            plik or film_ogladanie.pobierz(skad, folder, postep),
            tmp,
            postep,
            od=od,
            do=do,
            z_mowa=a.get("bez_mowy") is not True,
            kolej=lambda: _po_kolei(film.KOLEJ, postep),
        )
        return o.tekst, o.arkusz, "image/jpeg"

    nazwa = plik.name if plik else skad[:120]
    # Osobny klucz: oglądanie gotowego filmu nie może zatrzymać ani podmienić jego składania.
    w = _zlec(p, f"oglądanie {nazwa}", _klucz(a, [plik] if plik else []), _OGLADANIE, zrob)
    return _poczekaj(p, w, nazwa, "film_obejrzyj", film_nowy=False)


@contextlib.contextmanager
def _po_kolei(kolej: threading.Lock, postep: film.Postep) -> Iterator[None]:
    while not kolej.acquire(timeout=0.5):
        postep.krok("czekam, aż skończę inny film")
    try:
        yield
    finally:
        kolej.release()


# --- opis dla modelu -----------------------------------------------------------------------------------------------------
_CO_CZYTA = (
    "słowa lektora. Bez pola lektor przeczyta je głos tego komputera; z nagraniem w lektor: jego dokładny tekst, z którego "
    "powstaną napisy"
)
UJECIE = {
    "type": "object",
    "properties": {
        "plik": {
            "type": "string",
            "description": "zdjęcie, zrzut, klip wideo, GIF albo PDF, PPTX, DOCX; bez pliku: plansza z tekstem",
        },
        "strony": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "które slajdy albo strony; brak: wszystkie, każda jako osobne ujęcie",
        },
        "tekst": {
            "type": "string",
            "description": "z plikiem: krótki podpis na obrazie; bez pliku: pierwszy wiersz to tytuł planszy, dalsze pod nim",
        },
        "sekundy": {
            "type": "number",
            "description": "ile trwa; brak: tyle, ile mówi lektor, długość klipu albo 4 s dla zdjęcia",
        },
        "od": {"type": "number", "description": "klip: od której sekundy"},
        "do": {"type": "number", "description": "klip: do której sekundy"},
        "glosno": {"type": "number", "description": "dźwięk klipu: 0 wycisza, 1 zwykły, do 3"},
        "caly": {"type": "boolean", "description": "true: cały obraz bez przycinania, na rozmytym tle"},
        "ruch": {"type": "boolean", "description": "false: zdjęcie stoi, bez powolnego zbliżenia"},
        "tlo": {"type": "string", "description": "kolor planszy, np. #0B7A4B"},
        "przejscie": {"type": "string", "enum": list(film.PRZEJSCIA), "description": "przejście do tego ujęcia"},
        "lektor": {"type": "string", "description": "plik z nagraniem głosu do tego ujęcia"},
        "lektor_tekst": {"type": "string", "description": _CO_CZYTA},
    },
}
_JEZYK = ({"type": "string", "enum": list(lektor.JEZYKI)}, False, "język lektora; brak: z tekstu")
_GLOS = ("string", False, "nazwa głosu systemu; brak: najlepszy w tym języku")
_TEMPO = ("number", False, "tempo lektora od 0.6 do 1.6; 1 to zwykłe")


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "film_zloz",
            "Złóż gotowe materiały w jeden plik MP4: przytnij i połącz klipy albo ujęcia nagrane przez film_scena, dodaj "
            "lektora, muzykę cichnącą pod mową i napisy. Ze zdjęć i slajdów robi prosty pokaz z przejściami. Film, który ma "
            "dopiero powstać (animacja, reklama, wyjaśnienie), robi film_scena. "
            "Dostajesz klatki gotowego filmu do obejrzenia.",
            {
                "nazwa": (
                    "string",
                    True,
                    "nazwa pliku, np. „Nowa oferta”; sama nazwa: czekaj dalej na film, który trwa",
                ),
                "ujecia": ({"type": "array", "items": UJECIE}, False, "ujęcia po kolei"),
                "format": (
                    {"type": "string", "enum": list(fo.FORMATY)},
                    False,
                    "poziom (YouTube, prezentacja), pion (telefon, rolki), kwadrat; brak: poziom",
                ),
                "przejscie": (
                    {"type": "string", "enum": list(film.PRZEJSCIA)},
                    False,
                    "między ujęciami; brak: przenikanie",
                ),
                "lektor": (
                    "string",
                    False,
                    "jedno nagranie głosu na cały film; ujęcia bez czasu dopasują się do niego",
                ),
                "lektor_tekst": ("string", False, _CO_CZYTA),
                "jezyk": _JEZYK,
                "glos": _GLOS,
                "tempo": _TEMPO,
                "muzyka": ("string", False, "plik z muzyką; zapętla się i cichnie na końcu"),
                "muzyka_glosno": ("number", False, "0 do 3; 1 to zwykłe tło"),
                "napisy": (
                    "string",
                    False,
                    "tak (nieznany tekst rozpoznam ze słuchu), nie albo plik SRT lub VTT; brak: gdy znany jest tekst lektora",
                ),
                "tylko_podglad": ("boolean", False, "true: same klatki układu w kilka sekund, bez filmu i lektora"),
            },
            _film_zloz,
            "Film z plików, które już są, składaj od razu. Krótki plan ujęć pokaż człowiekowi i poczekaj na odpowiedź tylko "
            "wtedy, gdy praca ma trwać długo albo po drodze zużyje płatne kredyty człowieka (np. obrazy albo głos robione na "
            "jego koncie w przeglądarce). Muzykę bierz od człowieka albo z miejsca, które pozwala jej użyć; o licencji "
            "napisz. Głos człowieka albo z jego usługi pobierz do plików zlecenia i podaj w polu lektor.",
            w_katalogu=True,
            pliki=True,
            skrot="Połącz i przytnij gotowe klipy, dodaj lektora, muzykę i napisy; prosty pokaz ze zdjęć i slajdów.",
        ),
        Narzedzie(
            "lektor_nagraj",
            "Przeczytaj tekst na głos do pliku audio M4A (lektor, nagranie głosowe, audio z tekstu), głosem wbudowanym w ten "
            "komputer, po polsku albo angielsku, bez internetu i opłat.",
            {
                "nazwa": ("string", True, "nazwa pliku; sama nazwa: czekaj dalej na nagranie, które trwa"),
                "tekst": (
                    "string",
                    False,
                    "co przeczytać; pusty wiersz robi dłuższą przerwę; brak: powiem, jakie głosy są teraz dostępne",
                ),
                "jezyk": _JEZYK,
                "glos": _GLOS,
                "tempo": _TEMPO,
            },
            _lektor_nagraj,
            "Skróty, daty i kwoty zapisz tak, jak mają zabrzmieć. Wynik podaje czas każdego zdania, więc scenę "
            "filmu ułóż do gotowego nagrania; film_zloz umie też sam przeczytać lektor_tekst przy ujęciu.",
            w_katalogu=True,
            pliki=True,
        ),
        Narzedzie(
            "film_obejrzyj",
            "Obejrzyj film (wideo, nagranie ekranu, reklama, instrukcja, GIF): klatki z ważnych miejsc na jednym obrazie i to, "
            "co wtedy ktoś mówi, z czasem. Z pliku zlecenia albo z adresu pliku filmu w internecie. Także fragment z bliska.",
            {
                "film": ("string", True, "nazwa pliku zlecenia albo adres pliku filmu (https://…)"),
                "od": ("number", False, "od której sekundy; brak: od początku"),
                "do": ("number", False, "do której sekundy; brak: do końca"),
                "bez_mowy": ("boolean", False, "true: same klatki, szybciej"),
            },
            _film_obejrzyj,
            "Najpierw całość, potem miejsca, o które chodzi, z od i do. W odpowiedzi podawaj czas, np. 1:25. Własny film przed "
            "oddaniem obejrzyj tak, gdy sam plik wymaga sprawdzenia dokładniej niż klatki z film_zloz. Samą rozmowę albo "
            "spotkanie, gdzie obraz nic nie wnosi, przeczytaj przez plik_czytaj.",
            w_katalogu=True,
            pliki=True,
            przynosi=True,
            czyta=True,
            skrot="Obejrzyj film z pliku albo z adresu: klatki z ważnych miejsc razem z tym, co ktoś mówi.",
        ),
    ]
