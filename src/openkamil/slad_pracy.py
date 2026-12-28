"""Ślad niedokończonej pracy: gotowe pliki i zapisy, o których wie następna próba tego samego zlecenia.

Gdy aplikacja uruchomi się ponownie albo skończy się limit konta AI, zlecenie rusza jeszcze raz („Dokończ”, automatyczne
ponowienie po restarcie). Bez śladu nowa próba dostawała pusty folder i Kamil robił gotowe pliki od nowa, a wiersz listy
dopisywał drugi raz.

Ślad to mały plik `<katalog danych>/niedokonczone/<skrót klucza>.json`: nazwa folderu w `pliki/`, nazwy plików, które
powstały, a człowiek ich jeszcze nie ma (i które z nich Kamil już wskazał), to, co zapisały narzędzia działające bez karty (`Narzedzie.zapisuje`), i
części rozdane pomocnikom: gotowe z wynikiem, reszta z poleceniem (pomocnicy.Zespol.przywroc). Gdy sprawa zmieniła
prowadzącego, jest tu też, kto ją ma i co zrobił poprzednik (specjalisci_praca.py).

Każde działanie bez karty, które może zmienić coś na zewnątrz (przeglądarka, ekran, powłoka, skrypt, nowe narzędzie),
ma tu dwa zapisy: „zaczynam” przed i wynik po. Gdy program zginie pomiędzy, następna próba dostaje to jako niepewne i
najpierw sprawdza stan u celu, zamiast wysłać albo zamówić drugi raz. Ślad niczego nie blokuje.
Działania z kartą mają własny zapis: powtorki.py. Ślad powstaje z pierwszym plikiem, zapisem albo działaniem, znika po
udanym końcu pracy (następna wiadomość w wątku znów zaczyna od czysta). Osierocone ślady usuwa `przechowywanie`.

W oknie aplikacji i na telefonie klucz to cała rozmowa, więc po „Zatrzymaj” następna wiadomość bywa o czymś zupełnie
innym. Zatrzymana praca leży wtedy w śladzie osobno (`zatrzymana`, `zatrzymane`): nowe zlecenie ma własny folder i pustą
listę zapisów, a o tamtym wie tylko tyle, co zostało i że wolno po to sięgnąć, gdy człowiek do tamtego wraca.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import threading
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from openkamil import historia_pracy, plan_zadania, pomocnicy_pliki
from openkamil.config import ustawienia

log = logging.getLogger(__name__)
KATALOG = "niedokonczone"
MAX_NAZW = 40
MAX_ZAPISOW = 60
MAX_ZATRZYMANYCH = 3  # tyle ostatnich zatrzymanych prac jednej rozmowy pamiętamy
MAX_ZROBIONYCH = 40  # tyle ostatnich skończonych działań; niepewnych nie przycinamy
ZACZETE, NIEPEWNE, ZROBIONE = "zaczete", "niepewne", "zrobione"
ODMOWA = "odmowa"  # nic się nie wykonało: ten zapis znika, a wcześniejsze niepewne zostają
_BLOKADA = threading.Lock()  # narzędzia działają też naraz, a każde dopisuje do tego samego śladu

PRZERWANA = "poprzednia próba tego zlecenia została przerwana, ale"
PRZEJETA = "część tej sprawy zrobił już poprzedni specjalista:"
DOPISEK = (
    "\n\n[OpenKamil: {co} jej pliki są nadal w folderze wyników "
    "(w kod_uruchom i powloka_uruchom: do_watku/): {pliki}. Sprawdź je i użyj, nie twórz ich od nowa. {wracaja}]"
)
ODDANE = "Osoba już je dostała."
CZESC_ODDANA = "Osoba już dostała: {pliki}."
WSKAZANE = "Z odpowiedzią pójdą, bo są już wskazane: {pliki}."
ZOSTAJA = "Do człowieka jeszcze nie wskazane: {pliki}; te, które są wynikiem, wskaż przez plik_wyslij."
DOPISEK_ZAPISY = (
    "\n\n[OpenKamil: {co} to już jest zapisane. Nie rób tego drugi raz, zrób tylko resztę{calosc}:\n{zapisy}]"
)
DOPISEK_NIEPEWNE = (
    "\n\n[OpenKamil: {co} te działania zaczęły się i nie mam potwierdzenia, czy doszły do skutku:\n{lista}\nZanim "
    "cokolwiek z tego powtórzysz, sprawdź stan u celu (odczytaj stronę, skrzynkę, plik albo listę). Powtórz tylko to, co "
    "na pewno nie doszło. Gdy nie da się tego ustalić, nie powtarzaj: napisz to człowiekowi wprost i zapytaj.]"
)
DOPISEK_DZIALANIA = (
    "\n\n[OpenKamil: {co} te działania już się wykonały (po strzałce wynik):\n{lista}\nGdy któreś coś wysłało, "
    "zamówiło, zapisało albo zmieniło, nie rób go drugi raz. Samo przejście po stronie, żeby wrócić w to samo miejsce, "
    "jest w porządku. Gdy nie wiesz, co po nim zostało, najpierw sprawdź stan u celu.]"
)
DOPISEK_CZESCI = (
    "\n\n[OpenKamil: poprzednia próba tego zlecenia została przerwana, ale części rozdane pomocnikom zostały. {stan} Nie "
    "zlecaj ich drugi raz: odbierz wyniki przez pomocnicy_wynik.{inne}]"
)
ZATRZYMANA = (
    "\n\n[OpenKamil: poprzednią pracę w tej rozmowie człowiek sam zatrzymał. Zostało po niej:\n{co}\nSięgnij po to tylko "
    "wtedy, gdy ta wiadomość wraca do tamtej pracy (np. „dokończ” albo „jednak to zrób”): weź gotowe, zamiast robić je "
    "drugi raz, zrób resztę i oddaj całość. Gdy prosi o coś innego, zrób tylko to, o co prosi, a tamto zostaw.]"
)


@dataclass(frozen=True)
class Zapis:
    narzedzie: str
    odcisk: str  # powtorki.odcisk argumentów
    wynik: str  # pierwsze zdanie wyniku
    kiedy: str  # czas tego komputera, ISO

    @property
    def godzina(self) -> str:
        t = datetime.fromisoformat(self.kiedy)
        return f"{t.hour}:{t:%M}"


@dataclass(frozen=True)
class Dzialanie:
    narzedzie: str
    co: str  # zdanie dla modelu: co i gdzie
    kiedy: str  # czas tego komputera, ISO
    stan: str = ZACZETE
    wynik: str = ""
    id: str = ""

    @property
    def godzina(self) -> str:
        t = datetime.fromisoformat(self.kiedy)
        return f"{t.hour}:{t:%M}"

    @property
    def linia(self) -> str:
        return f"- {self.godzina} {self.co}" + (f" -> {self.wynik}" if self.wynik else "")


def _o_dzialaniach(dzialania: tuple[Dzialanie, ...], co: str) -> str:
    tekst = ""
    for wzor, niepewne in ((DOPISEK_NIEPEWNE, True), (DOPISEK_DZIALANIA, False)):
        if linie := [d.linia for d in dzialania if (d.stan != ZROBIONE) is niepewne]:
            ile = len(linie) - MAX_NAZW
            starsze = [f"(i {ile} wcześniejszych)"] if ile > 0 else []
            tekst += wzor.format(co=co, lista="\n".join([*starsze, *linie[-MAX_NAZW:]]))
    return tekst


@dataclass(frozen=True)
class Slad:
    folder: Path | None = None
    pliki: tuple[Path, ...] = ()  # zrobione, a jeszcze nieoddane w wątku
    zapisy: tuple[Zapis, ...] = ()
    czesci: tuple[dict, ...] = ()  # pomocnicy.Zespol: `wynik` jest pusty, gdy część trzeba dokończyć
    wybrane: dict[Path, str] = field(default_factory=dict)  # z `pliki`: wskazane do odpowiedzi -> powód
    oddane: frozenset[str] = frozenset()  # nazwy plików, które osoba już dostała
    plan: dict = field(default_factory=dict)  # plan długiego zadania (plan_zadania.py)
    dzialania: tuple[Dzialanie, ...] = ()

    def o_czesciach(self, *, czekaja: bool = False) -> str:
        """Dla nowej sesji, która nie pamięta, co rozdała. Wznowiona po prostu odbiera wyniki. `czekaja`: ta wiadomość
        może być o czymś innym, więc niedokończone ruszą dopiero, gdy Kamil sięgnie po wyniki."""
        gotowe, reszta, stoja = _wedlug_stanu(self.czesci)
        dalej = (
            "Ruszą dalej, gdy sięgniesz po wyniki" if czekaja else "Robią się teraz dalej, od miejsca, w którym stanęły"
        )
        stan = " ".join(
            x
            for x in (
                gotowe and f"Gotowe: {gotowe}.",
                reszta and f"{dalej}: {reszta}.",
                stoja
                and f"Zatrzymane albo nieudane: {stoja} (gdy potrzebne, ruszysz je dalej przez pomocnicy_dopisz).",
            )
            if x
        )
        inne = " Jeśli ta wiadomość jest o czymś innym, zostaw je." if czekaja else ""
        return DOPISEK_CZESCI.format(stan=stan, inne=inne) if stan else ""

    def dopisek(self, *, przejeta: bool = False) -> str:
        """`przejeta`: sprawę zaczął inny specjalista (specjalisci_praca.py), a nie przerwana próba."""
        co, calosc = (PRZEJETA, "") if przejeta else (PRZERWANA, ", a w odpowiedzi podaj całość")
        zapisy = "\n".join(f"- {z.wynik} ({z.narzedzie}, {z.godzina})" for z in self.zapisy)
        o_zapisach = DOPISEK_ZAPISY.format(co=co, calosc=calosc, zapisy=zapisy) if zapisy else ""
        o_dzialaniach = _o_dzialaniach(self.dzialania, co)
        return self._o_plikach(co) + o_zapisach + o_dzialaniach + plan_zadania.blok(self.plan)

    def _o_plikach(self, co: str) -> str:
        if not (pliki := _widoczne(self.folder)):
            return ""
        nazwy = {p.name for p in pliki}
        wskazane = {p.name for p in self.wybrane} & nazwy
        ma = (nazwy & self.oddane) - wskazane
        losy = ((CZESC_ODDANA, ma), (WSKAZANE, wskazane), (ZOSTAJA, nazwy - ma - wskazane))
        stan = ODDANE if ma == nazwy else " ".join(t.format(pliki=_wylicz(n)) for t, n in losy if n)
        return DOPISEK.format(co=co, pliki=_wylicz(nazwy), wracaja=stan)


@dataclass(frozen=True)
class Zatrzymane:
    """Co zostało po pracach, które człowiek zatrzymał w tej rozmowie."""

    pliki: tuple[Path, ...] = ()
    nieoddane: frozenset[str] = frozenset()  # nazwy plików, których człowiek jeszcze nie dostał
    zapisy: tuple[Zapis, ...] = ()
    czesci: tuple[dict, ...] = ()
    nazwy: dict[str, str] = field(default_factory=dict)  # nazwa pliku -> nazwa kopii obok plików nowego zlecenia
    plan: dict = field(default_factory=dict)
    dzialania: tuple[Dzialanie, ...] = ()

    def dopisek(self, *, pomocnicy: bool = True) -> str:
        linie = []
        for czeka, slowo in ((False, "już dostał"), (True, "jeszcze nie dostał (oddasz przez plik_wyslij)")):
            if nazwy := [n for x, n in self.nazwy.items() if (x in self.nieoddane) is czeka]:
                linie.append(f"- wśród plików z wcześniejszych wiadomości, człowiek je {slowo}: {_wylicz(nazwy)}")
        linie += [f"- już zapisane: {z.wynik} ({z.narzedzie}, {z.godzina})" for z in self.zapisy]
        for d in self.dzialania[-MAX_NAZW:]:
            stan = "już wykonane" if d.stan == ZROBIONE else "niepewne, sprawdź u celu przed powtórką"
            linie.append(f"- {stan}: {d.linia.removeprefix('- ')}")
        gotowe, reszta, stoja = _wedlug_stanu(self.czesci) if pomocnicy else ("", "", "")
        if gotowe:
            linie.append(f"- gotowe części u pomocników (weźmiesz przez pomocnicy_wynik): {gotowe}")
        if reszta:
            linie.append(f"- niedokończone części u pomocników (ruszą dalej przez pomocnicy_wynik): {reszta}")
        if stoja:
            linie.append(
                f"- zatrzymane albo nieudane części u pomocników (ruszą dalej przez pomocnicy_dopisz): {stoja}"
            )
        if self.plan:
            linie.append(f"- plan tamtego zadania:\n{plan_zadania.tresc(self.plan)}")
        return ZATRZYMANA.format(co="\n".join(linie)) if linie else ""


def _wedlug_stanu(czesci: Iterable[dict]) -> tuple[str, str, str]:
    """Części gotowe, niedokończone i te, które ruszą tylko wtedy, gdy Kamil tak zdecyduje (`stoi`)."""
    grupy: tuple[list[str], list[str], list[str]] = ([], [], [])
    for c in czesci:
        grupy[0 if c["wynik"] else 2 if c.get("stoi") else 1].append(f"{c['nr']} „{c['tytul']}”")
    gotowe, reszta, stoja = (", ".join(g) for g in grupy)
    return gotowe, reszta, stoja


def _widoczne(folder: Path | None) -> list[Path]:
    return [f for f in folder.iterdir() if f.is_file() and not f.name.startswith(".")] if folder is not None else []


def _wylicz(nazwy: Iterable[str]) -> str:
    lista = sorted(nazwy)
    return ", ".join(lista[:MAX_NAZW]) + (f" i {len(lista) - MAX_NAZW} więcej" if len(lista) > MAX_NAZW else "")


def klucz(sterowanie: object | None, kto: str | None = None, miejsce: object | None = None) -> str | None:
    """Które to zlecenie. Okno aplikacji i telefon podają klucz same (`Sterowanie.slad`), kolejka ma numer zlecenia;
    osoba i wątek są w kluczu, żeby ten sam numer w nowej bazie nie otworzył cudzego folderu."""
    if (wlasny := getattr(sterowanie, "slad", None)) is not None:
        return str(wlasny)
    nr = getattr(sterowanie, "id", None)
    return None if nr is None else f"kolejka|{nr}|{kto}|{miejsce}"


def klucz_ciagu(kto: str | None, ciag: str | None) -> str | None:
    """Plan leży też pod numerem ciągu zlecenia: powrót po programie w tle i „dokończ” to nowe zlecenie z tym samym.
    `kto` None: właściciel w oknie aplikacji."""
    return f"ciag|{kto or ''}|{ciag}" if ciag else None


def plan_z(kl: str | None) -> dict:
    d = _wczytaj(kl).get("plan") if kl is not None else None
    return d if isinstance(d, dict) else {}


def _plik(kl: str) -> Path:
    return ustawienia().katalog_danych / KATALOG / f"{hashlib.sha256(kl.encode()).hexdigest()[:40]}.json"


def _wczytaj(kl: str) -> dict:
    try:
        d = json.loads(_plik(kl).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("nieczytelny ślad pracy", exc_info=True)
        return {}


def _zmien(kl: str, d: dict) -> None:
    """Zapis nie może zatrzymać pracy: bez śladu zlecenie idzie dalej, tylko „Dokończ” zacznie od początku."""
    p = _plik(kl)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False))
            f.flush()
            os.fsync(f.fileno())  # „zaczynam” ma przetrwać także nagłe zgaśnięcie komputera
        os.replace(tmp, p)
    except OSError:
        log.warning("nie zapisano śladu pracy", exc_info=True)


def odczytaj(kl: str | None) -> Slad | None:
    return _slad(_wczytaj(kl)) if kl is not None else None


def _slad(d: dict) -> Slad | None:
    if not d:
        return None
    folder, gotowe, zapisy, czesci, wybrane, plan, dzialania = None, (), (), (), {}, {}, ()
    ma = d.get("oddane")
    oddane = frozenset(str(n) for n in ma) if isinstance(ma, list) else frozenset()
    try:
        if d.get("folder"):
            k = ustawienia().katalog_danych / "pliki" / Path(d["folder"]).name
            if k.is_dir() and not k.is_symlink():
                folder, gotowe = k, tuple(p for n in d["pliki"] if (p := k / Path(n).name).is_file())
                powody = d.get("wybrane") if isinstance(d.get("wybrane"), dict) else {}
                wybrane = {p: str(powody[p.name]) for p in gotowe if p.name in powody}
        zapisy = tuple(Zapis(**z) for z in d.get("zapisy") or [])
        czesci = tuple(c for c in d.get("czesci") or [] if c["nr"] and c["tytul"] and c["polecenie"] and "wynik" in c)
        plan = dict(d.get("plan") or {})
        dzialania = tuple(Dzialanie(**x) for x in d.get("dzialania") or [])
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("nieczytelny ślad pracy", exc_info=True)
    jest = folder is not None or zapisy or czesci or plan or dzialania
    return Slad(folder, gotowe, zapisy, czesci, wybrane, oddane, plan, dzialania) if jest else None


def zatrzymane(kl: str | None) -> Zatrzymane | None:
    """Prace zatrzymane przez człowieka. Nowsza przykrywa starszą, a to, co przejęło już obecne zlecenie, jest jego."""
    if kl is None or not isinstance(prace := (d := _wczytaj(kl)).get("zatrzymane"), list):
        return None
    pliki: dict[str, tuple[Path, bool]] = {}
    zapisy: list[Zapis] = []
    czesci: dict[int, dict] = {}
    plan: dict = {}
    dzialania: list[Dzialanie] = []
    for s in (_slad(x) for x in prace if isinstance(x, dict)):
        if s is None:
            continue
        pliki |= {f.name: (f, f in s.pliki or f.name not in s.oddane) for f in _widoczne(s.folder)}
        zapisy += s.zapisy
        dzialania += s.dzialania
        plan = s.plan or plan
        z_folderu = {"zatrzymana": True, "folder": str(s.folder or "")}
        czesci |= {c["nr"]: c | z_folderu for c in s.czesci}
    if (teraz := _slad(d)) is not None:
        for c in teraz.czesci:
            czesci.pop(c["nr"], None)
        if teraz.folder is not None:
            pliki = {n: x for n, x in pliki.items() if not (teraz.folder / n).is_file()}
    if not (pliki or zapisy or czesci or plan or dzialania):
        return None
    return Zatrzymane(
        tuple(f for f, _ in pliki.values()),
        frozenset(n for n, (_, czeka) in pliki.items() if czeka),
        tuple(zapisy),
        tuple(czesci.values()),
        plan=plan,
        dzialania=tuple(dzialania),
    )


def _po_oddaniu(d: dict, oddane: bool | Iterable[str]) -> dict:
    """Pliki, które właśnie doszły do osoby (True: wszystkie), nie czekają już na oddanie."""
    if oddane is False or not d.get("folder"):
        return d
    pliki = [str(n) for n in d.get("pliki") or []]
    if oddane is True:
        s = _slad(d)
        doszly = {*pliki, *(f.name for f in _widoczne(s.folder if s else None))}
    else:
        doszly = set(oddane)
    wybrane = d.get("wybrane") if isinstance(d.get("wybrane"), dict) else {}
    return d | {
        "pliki": [n for n in pliki if n not in doszly],
        "wybrane": {n: p for n, p in wybrane.items() if n not in doszly},
        "oddane": sorted({*(d.get("oddane") or []), *doszly}),
    }


def zatrzymana(kl: str | None, *, oddane: bool | Iterable[str]) -> None:
    """Człowiek zatrzymał pracę w oknie albo na telefonie: to, co po niej zostało, nie należy do następnej wiadomości.
    `oddane`: nazwy plików, które mimo to do niego doszły (True: wszystkie)."""
    if kl is None:
        return
    historia_pracy.koniec(kl, historia_pracy.ZATRZYMANE, oddane)
    with _BLOKADA:
        d = _wczytaj(kl)
        praca = {
            k: d.pop(k)
            for k in ("folder", "pliki", "zapisy", "czesci", "plan", "dzialania", "wybrane", "oddane")
            if k in d
        }
        praca = _po_oddaniu(praca, oddane)
        if (s := _slad(praca)) is not None and (_widoczne(s.folder) or s.zapisy or s.czesci or s.plan or s.dzialania):
            d["zatrzymane"] = [*(d.get("zatrzymane") or []), praca][-MAX_ZATRZYMANYCH:]
        if d:
            _zmien(kl, d)
    if not d:
        koniec(kl, ok=True, oddane=oddane)


def zapisz(
    kl: str | None,
    folder: Path,
    pliki: Iterable[Path] = (),
    wybrane: Mapping[Path, str] | None = None,
) -> None:
    """`pliki`: wszystko, co powstało i nie doszło jeszcze do osoby; `wybrane`: co z tego idzie z odpowiedzią."""
    if kl is None:
        return
    with _BLOKADA:
        stan = {
            "folder": folder.name,
            "pliki": [x.name for x in pliki if x.parent == folder],
            "wybrane": {x.name: powod for x, powod in (wybrane or {}).items() if x.parent == folder},
        }
        _zmien(kl, _wczytaj(kl) | stan)


def zapisano(kl: str | None, narzedzie: str, odcisk: str, wynik: str) -> None:
    """Narzędzie bez karty coś zapisało: następna próba tego zlecenia ma o tym wiedzieć."""
    if kl is None or not wynik:
        return
    z = Zapis(narzedzie, odcisk, wynik, datetime.now().isoformat(timespec="seconds"))
    with _BLOKADA:
        d = _wczytaj(kl)
        _zmien(kl, d | {"zapisy": [*(d.get("zapisy") or []), asdict(z)][-MAX_ZAPISOW:]})


def zaczynam(kl: str | None, narzedzie: str, co: str) -> str | None:
    """Przed działaniem bez karty, które może coś zmienić na zewnątrz. Zwraca numer do `rozstrzygnij`."""
    if kl is None:
        return None
    nowe = Dzialanie(narzedzie, co, datetime.now().isoformat(timespec="seconds"), id=secrets.token_hex(6))
    with _BLOKADA:
        d = _wczytaj(kl)
        _zmien(kl, d | {"dzialania": [*(d.get("dzialania") or []), asdict(nowe)]})
    return nowe.id


def rozstrzygnij(kl: str | None, id_: str | None, stan: str | None, wynik: str = "") -> None:
    """Po działaniu. `ZROBIONE`: wiadomo, że się wykonało. `NIEPEWNE`: błąd, przy którym mogło dojść do skutku.
    `ODMOWA`: narzędzie odmówiło przed działaniem. None: wykonało się, a wynik jest już w `zapisy`. Udane działanie
    zamyka też wcześniejsze niepewne o tej samej treści; odmowa nic o nich nie mówi."""
    if kl is None or id_ is None:
        return
    with _BLOKADA:
        d = _wczytaj(kl)
        lista = [x for x in d.get("dzialania") or [] if isinstance(x, dict)]
        if (ten := next((x for x in lista if x.get("id") == id_), None)) is None:
            return
        if stan not in (NIEPEWNE, ODMOWA):
            udane = (ten.get("narzedzie"), ten.get("co"))
            lista = [x for x in lista if x.get("stan") != NIEPEWNE or (x.get("narzedzie"), x.get("co")) != udane]
        if stan in (None, ODMOWA):
            lista.remove(ten)
        else:
            ten.update(stan=stan, wynik=wynik)
        zrobione = [x for x in lista if x.get("stan") == ZROBIONE][:-MAX_ZROBIONYCH]
        _zmien(kl, d | {"dzialania": [x for x in lista if x not in zrobione]})


def zapisz_plan(kl: str | None, plan: dict) -> None:
    if kl is None:
        return
    with _BLOKADA:
        _zmien(kl, _wczytaj(kl) | {"plan": plan})


def czesci(kl: str | None, lista: list[dict]) -> None:
    """Stan części rozdanych pomocnikom, po każdej zmianie w całości. Części zatrzymanej pracy, po które Kamil jeszcze
    nie sięgnął, zostają przy niej."""
    if kl is None:
        return
    lista = [c for c in lista if not c.get("zatrzymana")]
    with _BLOKADA:
        _zmien(kl, _wczytaj(kl) | {"czesci": lista})


def przekazanie(kl: str | None) -> dict:
    """Sprawa oddana innemu specjaliście (specjalisci_praca.py) i jeszcze nieskończona."""
    d = _wczytaj(kl).get("przekazanie") if kl is not None else None
    return d if isinstance(d, dict) else {}


def zapisz_przekazanie(kl: str | None, d: Mapping[str, object]) -> None:
    if kl is None:
        return
    with _BLOKADA:
        _zmien(kl, _wczytaj(kl) | {"przekazanie": dict(d)})


def przenies_zapisy(stary: str | None, nowy: str | None) -> None:
    """Zlecenie zmienia miejsce (dostep_na_starcie.py), a miejsce jest w kluczu. Idzie z nim tylko to, co już zapisało
    i zrobiło, żeby nie zrobiło tego drugi raz. Pliki i części powstały z rozmowy, do której osoba nie ma już dostępu."""
    if stary is None or nowy is None or stary == nowy:
        return
    with _BLOKADA:
        d = _wczytaj(stary)
        if idzie := {k: d[k] for k in ("zapisy", "dzialania") if d.get(k)}:
            _zmien(nowy, _wczytaj(nowy) | idzie)


def koniec(kl: str | None, *, ok: bool, oddane: bool | Iterable[str]) -> None:
    """Koniec próby. Udana: ślad znika. Nieudana: folder i zapisy zostają dla następnej próby, a pliki już oddane w wątku
    (`oddane`: ich nazwy, True: wszystkie) nie wrócą drugi raz."""
    if kl is None:
        return
    historia_pracy.koniec(kl, historia_pracy.GOTOWE if ok else historia_pracy.BLAD, oddane)
    if ok:
        d = _wczytaj(kl)
        for praca in (d, *(d.get("zatrzymane") or [])):
            pomocnicy_pliki.posprzataj(praca.get("czesci") or [])
        try:
            _plik(kl).unlink(missing_ok=True)
        except OSError:
            log.warning("nie usunięto śladu pracy", exc_info=True)
    elif oddane:
        with _BLOKADA:
            if d := _wczytaj(kl):
                _zmien(kl, _po_oddaniu(d, oddane))
