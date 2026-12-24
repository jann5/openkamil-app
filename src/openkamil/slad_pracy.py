"""Ślad niedokończonej pracy: gotowe pliki i zapisy, o których wie następna próba tego samego zlecenia.

Gdy aplikacja uruchomi się ponownie albo skończy się limit konta AI, zlecenie rusza jeszcze raz („Dokończ”, automatyczne
ponowienie po restarcie). Bez śladu nowa próba dostawała pusty folder i Kamil robił gotowe pliki od nowa, a wiersz listy
dopisywał drugi raz.

Ślad to mały plik `<katalog danych>/niedokonczone/<skrót klucza>.json`: nazwa folderu w `pliki/`, nazwy plików, które
miały trafić do wątku, a jeszcze nie trafiły, to, co zapisały narzędzia działające bez karty (`Narzedzie.zapisuje`), i
części rozdane pomocnikom: gotowe z wynikiem, reszta z poleceniem (pomocnicy.Zespol.przywroc). Gdy sprawa zmieniła
prowadzącego, jest tu też, kto ją ma i co zrobił poprzednik (specjalisci_praca.py).
Działania z kartą mają własny zapis: powtorki.py. Ślad powstaje z pierwszym plikiem albo zapisem, znika po udanym końcu
pracy (następna wiadomość w wątku znów zaczyna od czysta). Osierocone ślady usuwa `przechowywanie`.

W oknie aplikacji i na telefonie klucz to cała rozmowa, więc po „Zatrzymaj” następna wiadomość bywa o czymś zupełnie
innym. Zatrzymana praca leży wtedy w śladzie osobno (`zatrzymana`, `zatrzymane`): nowe zlecenie ma własny folder i pustą
listę zapisów, a o tamtym wie tylko tyle, co zostało i że wolno po to sięgnąć, gdy człowiek do tamtego wraca.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from openkamil.config import ustawienia

log = logging.getLogger(__name__)
KATALOG = "niedokonczone"
MAX_NAZW = 40
MAX_ZAPISOW = 60
MAX_ZATRZYMANYCH = 3  # tyle ostatnich zatrzymanych prac jednej rozmowy pamiętamy
_BLOKADA = threading.Lock()  # narzędzia działają też naraz, a każde dopisuje do tego samego śladu

PRZERWANA = "poprzednia próba tego zlecenia została przerwana, ale"
PRZEJETA = "część tej sprawy zrobił już poprzedni specjalista:"
DOPISEK = (
    "\n\n[OpenKamil: {co} jej gotowe pliki są nadal w folderze wyników "
    "(w kod_uruchom i powloka_uruchom: do_watku/): {pliki}. Sprawdź je i użyj, nie twórz ich od nowa. {wracaja}]"
)
WRACAJA = "Do wątku trafią razem z Twoją odpowiedzią, bez wysyłania ich jeszcze raz."
ODDANE = "Osoba już je dostała."
DOPISEK_ZAPISY = (
    "\n\n[OpenKamil: {co} to już jest zapisane. Nie rób tego drugi raz, zrób tylko resztę{calosc}:\n{zapisy}]"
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
class Slad:
    folder: Path | None = None
    pliki: tuple[Path, ...] = ()  # gotowe, a jeszcze nieoddane w wątku
    zapisy: tuple[Zapis, ...] = ()
    czesci: tuple[dict, ...] = ()  # pomocnicy.Zespol: `wynik` jest pusty, gdy część trzeba zrobić od nowa

    def o_czesciach(self, *, czekaja: bool = False) -> str:
        """Dla nowej sesji, która nie pamięta, co rozdała. Wznowiona po prostu odbiera wyniki. `czekaja`: ta wiadomość
        może być o czymś innym, więc niedokończone ruszą dopiero, gdy Kamil sięgnie po wyniki."""
        gotowe, reszta = (
            ", ".join(f"{c['nr']} „{c['tytul']}”" for c in self.czesci if bool(c["wynik"]) is jest)
            for jest in (True, False)
        )
        od_nowa = "Ruszą od nowa, gdy sięgniesz po wyniki" if czekaja else "Robią się teraz od nowa"
        stan = " ".join(x for x in (gotowe and f"Gotowe: {gotowe}.", reszta and f"{od_nowa}: {reszta}.") if x)
        inne = " Jeśli ta wiadomość jest o czymś innym, zostaw je." if czekaja else ""
        return DOPISEK_CZESCI.format(stan=stan, inne=inne) if stan else ""

    def dopisek(self, *, przejeta: bool = False) -> str:
        """`przejeta`: sprawę zaczął inny specjalista (specjalisci_praca.py), a nie przerwana próba."""
        co, calosc = (PRZEJETA, "") if przejeta else (PRZERWANA, ", a w odpowiedzi podaj całość")
        zapisy = "\n".join(f"- {z.wynik} ({z.narzedzie}, {z.godzina})" for z in self.zapisy)
        return self._o_plikach(co) + (DOPISEK_ZAPISY.format(co=co, calosc=calosc, zapisy=zapisy) if zapisy else "")

    def _o_plikach(self, co: str) -> str:
        if not (pliki := _widoczne(self.folder)):
            return ""
        lista = _wylicz(p.name for p in pliki)
        return DOPISEK.format(co=co, pliki=lista, wracaja=WRACAJA if self.pliki else ODDANE)


@dataclass(frozen=True)
class Zatrzymane:
    """Co zostało po pracach, które człowiek zatrzymał w tej rozmowie."""

    pliki: tuple[Path, ...] = ()
    nieoddane: frozenset[str] = frozenset()  # nazwy plików, których człowiek jeszcze nie dostał
    zapisy: tuple[Zapis, ...] = ()
    czesci: tuple[dict, ...] = ()
    nazwy: dict[str, str] = field(default_factory=dict)  # nazwa pliku -> nazwa kopii obok plików nowego zlecenia

    def dopisek(self, *, pomocnicy: bool = True) -> str:
        linie = []
        for czeka, slowo in ((False, "już dostał"), (True, "jeszcze nie dostał (oddasz przez plik_wyslij)")):
            if nazwy := [n for x, n in self.nazwy.items() if (x in self.nieoddane) is czeka]:
                linie.append(f"- wśród plików z wcześniejszych wiadomości, człowiek je {slowo}: {_wylicz(nazwy)}")
        linie += [f"- już zapisane: {z.wynik} ({z.narzedzie}, {z.godzina})" for z in self.zapisy]
        for jest, slowo in ((True, "gotowe"), (False, "niedokończone")) if pomocnicy else ():
            if czesci := ", ".join(f"{c['nr']} „{c['tytul']}”" for c in self.czesci if bool(c["wynik"]) is jest):
                linie.append(f"- {slowo} części u pomocników (weźmiesz przez pomocnicy_wynik): {czesci}")
        return ZATRZYMANA.format(co="\n".join(linie)) if linie else ""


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
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        log.warning("nie zapisano śladu pracy", exc_info=True)


def odczytaj(kl: str | None) -> Slad | None:
    return _slad(_wczytaj(kl)) if kl is not None else None


def _slad(d: dict) -> Slad | None:
    if not d:
        return None
    folder, gotowe, zapisy, czesci = None, (), (), ()
    try:
        if d.get("folder"):
            k = ustawienia().katalog_danych / "pliki" / Path(d["folder"]).name
            if k.is_dir() and not k.is_symlink():
                folder, gotowe = k, tuple(p for n in d["pliki"] if (p := k / Path(n).name).is_file())
        zapisy = tuple(Zapis(**z) for z in d.get("zapisy") or [])
        czesci = tuple(c for c in d.get("czesci") or [] if c["nr"] and c["tytul"] and c["polecenie"] and "wynik" in c)
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("nieczytelny ślad pracy", exc_info=True)
    return Slad(folder, gotowe, zapisy, czesci) if folder is not None or zapisy or czesci else None


def zatrzymane(kl: str | None) -> Zatrzymane | None:
    """Prace zatrzymane przez człowieka. Nowsza przykrywa starszą, a to, co przejęło już obecne zlecenie, jest jego."""
    if kl is None or not isinstance(prace := (d := _wczytaj(kl)).get("zatrzymane"), list):
        return None
    pliki: dict[str, tuple[Path, bool]] = {}
    zapisy: list[Zapis] = []
    czesci: dict[int, dict] = {}
    for s in (_slad(x) for x in prace if isinstance(x, dict)):
        if s is None:
            continue
        pliki |= {f.name: (f, f in s.pliki) for f in _widoczne(s.folder)}
        zapisy += s.zapisy
        z_folderu = {"zatrzymana": True, "folder": str(s.folder or "")}
        czesci |= {c["nr"]: c | z_folderu for c in s.czesci}
    if (teraz := _slad(d)) is not None:
        for c in teraz.czesci:
            czesci.pop(c["nr"], None)
        if teraz.folder is not None:
            pliki = {n: x for n, x in pliki.items() if not (teraz.folder / n).is_file()}
    if not (pliki or zapisy or czesci):
        return None
    return Zatrzymane(
        tuple(f for f, _ in pliki.values()),
        frozenset(n for n, (_, czeka) in pliki.items() if czeka),
        tuple(zapisy),
        tuple(czesci.values()),
    )


def zatrzymana(kl: str | None, *, oddane: bool) -> None:
    """Człowiek zatrzymał pracę w oknie albo na telefonie: to, co po niej zostało, nie należy do następnej wiadomości."""
    if kl is None:
        return
    with _BLOKADA:
        d = _wczytaj(kl)
        praca = {k: d.pop(k) for k in ("folder", "pliki", "zapisy", "czesci") if k in d}
        if oddane and "pliki" in praca:
            praca["pliki"] = []
        if (s := _slad(praca)) is not None and (_widoczne(s.folder) or s.zapisy or s.czesci):
            d["zatrzymane"] = [*(d.get("zatrzymane") or []), praca][-MAX_ZATRZYMANYCH:]
        if d:
            _zmien(kl, d)
    if not d:
        koniec(kl, ok=True, oddane=oddane)


def zapisz(kl: str | None, folder: Path, pliki: list[Path] | tuple[Path, ...] = ()) -> None:
    if kl is None:
        return
    with _BLOKADA:
        _zmien(kl, _wczytaj(kl) | {"folder": folder.name, "pliki": [x.name for x in pliki if x.parent == folder]})


def zapisano(kl: str | None, narzedzie: str, odcisk: str, wynik: str) -> None:
    """Narzędzie bez karty coś zapisało: następna próba tego zlecenia ma o tym wiedzieć."""
    if kl is None or not wynik:
        return
    z = Zapis(narzedzie, odcisk, wynik, datetime.now().isoformat(timespec="seconds"))
    with _BLOKADA:
        d = _wczytaj(kl)
        _zmien(kl, d | {"zapisy": [*(d.get("zapisy") or []), asdict(z)][-MAX_ZAPISOW:]})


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
    """Zlecenie zmienia miejsce (dostep_na_starcie.py), a miejsce jest w kluczu. Idzie z nim tylko to, co już zapisało,
    żeby nie zapisało tego drugi raz. Pliki i części powstały z rozmowy, do której osoba nie ma już dostępu."""
    if stary is None or nowy is None or stary == nowy:
        return
    with _BLOKADA:
        if zapisy := _wczytaj(stary).get("zapisy"):
            _zmien(nowy, _wczytaj(nowy) | {"zapisy": zapisy})


def koniec(kl: str | None, *, ok: bool, oddane: bool) -> None:
    """Koniec próby. Udana: ślad znika. Nieudana: folder i zapisy zostają dla następnej próby, a pliki już oddane w wątku
    nie wrócą drugi raz."""
    if kl is None:
        return
    if ok:
        try:
            _plik(kl).unlink(missing_ok=True)
        except OSError:
            log.warning("nie usunięto śladu pracy", exc_info=True)
    elif oddane and (s := odczytaj(kl)) is not None and s.folder is not None:
        zapisz(kl, s.folder)
