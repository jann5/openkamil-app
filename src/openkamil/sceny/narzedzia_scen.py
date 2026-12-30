"""Narzędzia: film z własnej sceny napisanej kodem i jej kadry do obejrzenia.

Kamil pisze scenę jak zwykłą stronę, ogląda klatki, poprawia i nagrywa. Pliki sceny zostają w folderze pracy, więc
poprawka po tygodniu zmienia scenę, a nie zaczyna od nowa.
"""

from __future__ import annotations

import fnmatch
import hashlib
import io
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import film, nagrania
from openkamil import film_dzwiek as fd
from openkamil import film_obraz as fo
from openkamil import narzedzia_filmu as nf
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci
from openkamil.projekty import pliki
from openkamil.projekty.narzedzia_projektow import _korzen
from openkamil.sceny import fakty, nagranie
from openkamil.sceny.nagranie import Dzwiek, Scena
from openkamil.sceny.strona import BIBLIOTEKI

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

FOLDER = "filmy"
BOK_KADRU = 1568  # większy obraz model i tak zmniejsza
ROLE = ("efekt", "mowa", "muzyka")
MAX_KADROW = 24
PODGLAD = 0.5  # plansza pokazuje klatki i tak małe, a rysują się kilka razy szybciej
OBRAZY = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


# --- argumenty -----------------------------------------------------------------------------------------------------------
def _scena(p: Praca, a: dict, *, film_: bool) -> Scena:
    strona = str(a.get("strona") or "").strip().replace("\\", "/").removeprefix("./")
    klatki = str(a.get("klatki") or "").strip().replace("\\", "/").removeprefix("./")
    if bool(strona) == bool(klatki):
        raise BladPamieci(
            f"strona: podaj plik HTML sceny z folderu pracy, np. {FOLDER}/<nazwa>/index.html (zapisze go kod_zmien)"
            + (" albo klatki: gotowe obrazy po kolei, np. filmy/<nazwa>/klatki/*.png" if film_ else "")
        )
    fps = int(nf._liczba(a.get("fps"), "fps", 1, 60) or 30)  # noqa: SLF001
    if fps not in nagranie.FPS:
        raise BladPamieci(f"fps: {', '.join(map(str, nagranie.FPS))}, a jest „{a.get('fps')}”")
    folder = _korzen(p, strona or klatki, zmiana=False)
    szer, wys = fo.FORMATY[nf._wybor(a.get("format"), "format", list(fo.FORMATY), "poziom")]  # noqa: SLF001
    sekundy = nf._liczba(a.get("sekundy"), "sekundy", 0.1, film.MAX_S)  # noqa: SLF001
    lista: list[str] = []
    if strona:
        if not pliki.jest_plik(folder, strona):
            raise BladPamieci(f"nie ma pliku „{strona}” w folderze pracy. Zapisz scenę przez kod_zmien z „tresc”")
        if sekundy is None and not film_:  # podgląd fragmentu nie musi znać długości całości
            sekundy = _koniec_pytania(a)
        if sekundy is None:
            raise BladPamieci("sekundy: ile trwa cała scena")
    else:
        lista = _lista_klatek(folder, klatki)
        sekundy = sekundy or len(lista) / fps
    return Scena(folder, strona, szer, wys, fps, sekundy, p.do_programu() + tuple(p.katalogi()), lista)


def _chwile(a: dict) -> list[float]:
    x = a.get("chwile")
    lista = x if isinstance(x, list) else [] if x is None or x == "" else [x]
    return [nf._liczba(t, "chwile", 0, film.MAX_S) or 0.0 for t in lista]  # noqa: SLF001


def _koniec_pytania(a: dict) -> float | None:
    """Ostatnia chwila, o którą pyta podgląd bez długości sceny."""
    do = nf._liczba(a.get("do"), "do", 0.05, film.MAX_S)  # noqa: SLF001
    lista = _chwile(a) or ([do] if do else [])
    return max(lista) + 0.1 if lista else None


def _lista_klatek(folder: Path, wzor: str) -> list[str]:
    gdzie, _, nazwa = wzor.rpartition("/")
    if "*" not in nazwa and pliki.jest_folder(folder, wzor):
        gdzie, nazwa = wzor, "*"
    lista = [
        f"{gdzie}/{n}" if gdzie else n
        for n, _ in pliki.przejdz(folder, gdzie, limit=200_000)
        if "/" not in n and fnmatch.fnmatch(n, nazwa) and n.lower().endswith(OBRAZY)
    ]
    if not lista:
        raise BladPamieci(f"klatki: nie ma obrazów pasujących do „{wzor}”. Podaj np. {FOLDER}/<nazwa>/klatki/*.png")
    return sorted(lista, key=lambda n: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", n)])


def _dzwieki(p: Praca, a: dict, s: Scena, tmp: Path) -> list[Dzwiek]:
    wynik = []
    for i, d in enumerate(a.get("dzwieki") or [], 1):
        gdzie = f"dźwięk {i}: "
        if not isinstance(d, dict) or not str(d.get("plik") or "").strip():
            raise BladPamieci(f"{gdzie}podaj plik")
        glosno = nf._liczba(d.get("glosno"), gdzie + "glosno", 0, 4)  # noqa: SLF001
        x = Dzwiek(
            _plik_dzwieku(p, str(d["plik"]).strip(), s, tmp, i),
            nf._liczba(d.get("start"), gdzie + "start", 0, film.MAX_S) or 0.0,  # noqa: SLF001
            nf._liczba(d.get("od"), gdzie + "od", 0, 24 * 3600) or 0.0,  # noqa: SLF001
            nf._liczba(d.get("do"), gdzie + "do", 0.05, 24 * 3600),  # noqa: SLF001
            1.0 if glosno is None else glosno,
            nf._wybor(d.get("rola"), gdzie + "rola", list(ROLE), "efekt"),  # noqa: SLF001
        )
        if not fd.ma_dzwiek(x.plik):
            raise BladPamieci(f"{gdzie}w „{d['plik']}” nie ma dźwięku. Podaj MP3, M4A albo WAV")
        wynik.append(x)
    if sum(x.rola == "muzyka" for x in wynik) > 1:
        raise BladPamieci("dzwieki: jedna muzyka w tle; pozostałe utwory podaj jako efekt ze start, od i do")
    return wynik


def _plik_dzwieku(p: Praca, nazwa: str, s: Scena, tmp: Path, i: int) -> Path:
    """Z folderu pracy (tam zapisują programy Kamila) albo z plików zlecenia (lektor, załączniki, pobrane)."""
    try:
        with pliki.otworz(s.folder, nazwa.removeprefix("./")) as f:
            cel = tmp / f"d{i}{Path(nazwa).suffix}"
            with cel.open("wb") as g:
                shutil.copyfileobj(f, g)
            return cel
    except OSError:
        return pl.znajdz(nazwa, p.katalogi())


def _odcisk(s: Scena, a: dict) -> str:
    """Wszystko, z czego powstaje obraz. Zmieniony plik sceny to nowy film, a nie dalszy ciąg starego."""
    h = hashlib.sha256()
    if s.strona:
        folder = s.strona.rpartition("/")[0]
        stany = [(n, st) for n, st in pliki.przejdz(s.folder, folder, limit=50_000) if folder or not n.count("/")]
    else:
        stany = [(n, (s.folder / n).lstat()) for n in s.klatki]
    for n, st in stany:
        h.update(f"{n}\0{st.st_mtime_ns}\0{st.st_size}\n".encode())
    for k in s.zalaczniki:
        for x in sorted(k.iterdir()) if k.is_dir() else []:
            if x.is_file() and not x.name.lower().endswith(".mp4"):
                h.update(f"{x.name}\0{x.stat().st_mtime_ns}\n".encode())
    return h.hexdigest()


def _ile_potrwa(s: Scena, na_klatke: float, pelny: bool) -> str:
    if not pelny:
        return f"To podgląd w połowie rozmiaru, {na_klatke * 1000:.0f} ms na klatkę; jedna chwila da pełny rozmiar."
    return (
        f"Jedna klatka w pełnym rozmiarze powstaje w {na_klatke * 1000:.0f} ms, więc cały film (klatek: {s.ile}) w ok. "
        f"{nagrania.czas(max(1, s.ile * na_klatke * 1.3))}."
    )


def _ile_trwalo(sekundy: float) -> str:
    return f"; to nagranie zajęło {nagrania.czas(max(1, sekundy))}, następne zajmie podobnie" if sekundy < 600 else ""


def _o_glosie(p: Praca, s: Scena) -> str:
    if any(d.rola == "mowa" for d in s.dzwieki):
        return ""
    return f" Lektora w filmie nie ma i nie musi być. Gdyby był potrzebny: {nf.drogi_glosu(p)}"


def _uwagi(uwagi: list[str]) -> str:
    return "\nStrona zgłosiła:\n" + "\n".join(f"- {u}" for u in uwagi[:15]) if uwagi else ""


# --- narzędzia -----------------------------------------------------------------------------------------------------------
def _film_kadry(p: Praca, a: dict) -> nf.Wynik:
    if str(a.get("strona") or "").strip() == "studio":
        return _opis_studia()
    s = _scena(p, a, film_=False)
    if not (lista := _chwile(a)):
        od = nf._liczba(a.get("od"), "od", 0, film.MAX_S) or 0.0  # noqa: SLF001
        do = min(s.sekundy, nf._liczba(a.get("do"), "do", 0.05, film.MAX_S) or s.sekundy)  # noqa: SLF001
        if do <= od:
            raise BladPamieci(f"do ma być później niż od, a scena trwa {s.sekundy:g} s")
        lista = [od + (i + 0.5) * (do - od) / film.NA_ARKUSZU for i in range(film.NA_ARKUSZU)]
    if len(lista) > MAX_KADROW:
        raise BladPamieci(f"chwile: do {MAX_KADROW} naraz")
    if za := [t for t in lista if t > s.sekundy]:
        raise BladPamieci(f"chwile: {za[0]:g} s jest już po końcu sceny ({s.sekundy:g} s)")
    numery = sorted({min(s.ile - 1, round(t * s.fps)) for t in lista})

    def zrob(postep: film.Postep, tmp: Path) -> nf.Wynik:
        k = nagranie.kadry(s, numery, postep, 1.0 if len(numery) == 1 else PODGLAD)
        kadry, na_klatke = k.obrazy, k.s_na_klatke
        if len(kadry) == 1:
            img = kadry[0][1]
            img.thumbnail((BOK_KADRU, BOK_KADRU))
            b = io.BytesIO()
            img.save(b, "JPEG", quality=90)
            obraz, co = b.getvalue(), f"Kadr z {kadry[0][0]:.2f} s"
        else:
            obraz = film.arkusz(kadry)
            co = f"{len(kadry)} klatek z czasem: " + ", ".join(f"{t:.1f}" for t, _ in kadry) + " s"
        return (
            f"{co}. Widzisz to tylko Ty. {_ile_potrwa(s, na_klatke, len(kadry) == 1)}"
            f"{fakty.Fakty(fakty.napisy(k.teksty, s.szer, s.wys, czas=False)).tekst('Zmierzone na tych klatkach')}"
            f"{_uwagi(k.uwagi)}",
            obraz,
            "image/jpeg",
        )

    klucz = nf._klucz({**a, "odcisk": _odcisk(s, a)}, [])  # noqa: SLF001
    w = nf._zlec(p, f"kadry {s.strona}", klucz, film.KOLEJ, zrob)  # noqa: SLF001
    return nf._poczekaj(p, w, s.strona, "film_kadry", film_nowy=False)  # noqa: SLF001


def _opis_studia() -> str:
    """Komentarze i nagłówki z samego modułu: opis nie rozjedzie się z tym, co działa."""
    kod = (BIBLIOTEKI / "studio.js").read_text(encoding="utf-8")
    czesci = []
    for m in re.finditer(r"/\*\*((?:(?!\*/).)*)\*/\n(?:[ ]*(export (?:async )?(?:const|function) [^\n]*))?", kod, re.S):
        opis = "\n".join(re.sub(r"^\s*\* ?", "", w) for w in m[1].strip().splitlines())
        naglowek = re.sub(r"\) =>.*", ")", (m[2] or "").removeprefix("export ")).rstrip(" {")
        czesci.append(opis + (f"\n  {naglowek}" if naglowek else ""))
    krzywe = ", ".join(re.findall(r"^  (\w+): \(x\)", kod, re.M))
    return "Moduł 'studio':\n\n" + "\n\n".join(czesci) + f"\n\nkrzywe: {krzywe} (krzywe.plynnie domyślnie)"


def _film_scena(p: Praca, a: dict) -> nf.Wynik:
    from openkamil.narzedzia import _oddaj

    cel = p.katalog_wynikow() / pl.nazwa_pliku(str(a.get("nazwa") or ""), ".mp4")
    if not a.get("strona") and not a.get("klatki"):
        if (w := nf._trwajaca(p, cel.name)) is None:  # noqa: SLF001
            raise BladPamieci("strona: podaj plik sceny; filmu o tej nazwie teraz nie nagrywam")
    else:
        s = _scena(p, a, film_=True)
        s.limit = nf._limit(p)  # noqa: SLF001
        odcisk = _odcisk(s, a)

        def zrob(postep: film.Postep, tmp: Path) -> nf.Wynik:
            s.dzwieki = _dzwieki(p, a, s, tmp)
            n = nagranie.nagraj(s, odcisk, cel, tmp, postep)
            glosno = f", głośność {fd.w_db(n.glosnosc):.0f} dB" if n.glosnosc else ""
            wznowione = f" Z przerwanego nagrania wzięte gotowe klatki: {n.z_poprzednich}." if n.z_poprzednich else ""
            return (
                f"Gotowe: {cel.name}, {nagrania.czas(n.sekundy)}, {s.szer}×{s.wys}, {s.fps} kl./s, "
                f"{cel.stat().st_size / 1024**2:.1f} MB, MP4, {'dźwięki: ' + str(len(s.dzwieki)) if s.dzwieki else 'bez dźwięku'}"
                f"{glosno}.{wznowione}{n.fakty.tekst()}\n"
                f"Na obrazie {n.na_arkuszu}. Obejrzyj to jak widz, który widzi film pierwszy raz: co się urywa, stoi, "
                "jest puste albo niepotrzebne? Zmień kod sceny (kod_zmien) i nagraj pod tą samą nazwą, plik się podmieni"
                f"{_ile_trwalo(n.trwalo_s)}. Fragment z bliska pokaże film_kadry z od i do. Do wątku idzie ostatnia wersja, "
                f"razem z Twoją odpowiedzią.{_o_glosie(p, s)}{_uwagi(n.uwagi)}",
                n.arkusz,
                "image/jpeg",
            )

        klucz = nf._klucz({**a, "odcisk": odcisk}, [])  # noqa: SLF001
        w = nf._zlec(p, cel.name, klucz, film.KOLEJ, zrob)  # noqa: SLF001
    wynik = nf._poczekaj(p, w, cel.name, "film_scena")  # noqa: SLF001
    if w.koniec.is_set() and cel.is_file() and not isinstance(wynik, str):
        _oddaj(p, cel)
    return wynik


# --- opis dla modelu -----------------------------------------------------------------------------------------------------
_STRONA = f"plik HTML sceny w folderze pracy, np. {FOLDER}/<nazwa>/index.html"
_FORMAT = (
    {"type": "string", "enum": list(fo.FORMATY)},
    False,
    "poziom 1920×1080, pion 1080×1920, kwadrat 1080×1080; tyle pikseli ma okno strony; brak: poziom",
)
_FPS = ({"type": "integer", "enum": list(nagranie.FPS)}, False, "klatki na sekundę; brak: 30")


_DOBRY_FILM = """Pierwsze nagranie to zwykle szkic. Wynik pokazuje arkusz z całego filmu i pomiary. Co na nim sprawdzić:
- czy widać to, o co człowiek prosił, i czy film opowiada to od początku do końca;
- czy ujęcia się łączą, czy obraz gdzieś niechcący gaśnie, stoi albo jest pusty;
- czy każdy napis da się przeczytać, nic go nie zasłania i nie wychodzi poza kadr;
- czy dźwięk zgadza się z obrazem.
Życzenie człowieka co do treści, stylu, tempa i napisów jest ważniejsze niż ta lista i pomiary.
"""
_POD_REKA = """W każdej scenie działa od razu:
- kroje w CSS, na canvasie i w 3D: Inter 400/600/800, Space Grotesk 400/700, Outfit 300/500/800, Unbounded 500/800, Bebas \
Neue 400, Fraunces 400/700, Caveat 400/700, Great Vibes 400, JetBrains Mono 400/700;
- moduły: 'three' (też 'three/addons/…'), 'cannon-es' i 'studio', które rysuje 3D jak aparat w studiu. Całość w \
<script type="module">:
import { THREE, studio, material, rzecz, kostka, napis, ruch, droga } from 'studio';
const s = studio({ tlo: '#dfe5ea', kamera: { z: [0, 2, 9], na: [0, .8, 0], mm: 50, przyslona: .05 }, slonce: { skad: [-4, 6, 3] } });
const a = s.dodaj(rzecz(kostka(1, 1, 1, .1), material('#2f6f9f', { szorstki: .4 }), { z: [-1.6, .5, 0] }));
const n = s.dodaj(await napis('Łąka', { kroj: 'Fraunces-700', wysokosc: .9, material: material('#f4f1ea') }));
s.film((t) => { a.position.x = ruch(t, 0, 2, -4, -1.8); a.rotation.y = t; s.kamera.z = droga(t, [[0, [2, 2, 9]], [4, [-1, 1.4, 7]]]); });
Jest w nim więcej: tło w gradiencie, niebo, lampy i odbijane panele, obraz (ekspozycja, kontrast, poświata, winieta, ziarno), \
material z metalem, szkłem, lakierem, światłem, nierównością i własnym glsl, bryły plyta (Shape albo ścieżka SVG), toczona, \
rura, litery napisu osobno w n.litery, krzywe ruchu i fizyka() (spadanie, zderzenia). Wszystkie pola: film_kadry ze strona: studio."""


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "film_scena",
            "Zrób film (animacja, reklama, rolka, wyjaśnienie, zaproszenie, czołówka) z własnej sceny napisanej kodem: HTML, "
            "CSS, SVG, canvas, WebGL i 3D na karcie graficznej, z dowolną biblioteką, krojem pisma, zdjęciami i modelami. "
            "Pod ręką bez instalowania i sieci: three.js, studio 3D (miękkie światło i cienie, głębia ostrości, rozmycie ruchu, "
            "materiały, litery 3D, fizyka) i kroje z polskimi literami. "
            "Każda klatka rysuje się po kolei w dokładnym czasie i trafia do MP4 z dźwiękiem. Przyjmuje też gotowe klatki z "
            "własnego programu, np. w Pythonie.",
            {
                "nazwa": ("string", True, "nazwa pliku filmu; sama nazwa: czekaj dalej na film, który powstaje"),
                "strona": ("string", False, _STRONA),
                "sekundy": ("number", False, "ile trwa film; przy klatkach brak: tyle, ile jest klatek"),
                "format": _FORMAT,
                "fps": _FPS,
                "klatki": ("string", False, f"zamiast strony: obrazy po kolei, np. {FOLDER}/<nazwa>/klatki/*.png"),
                "dzwieki": (
                    {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "plik": {
                                    "type": "string",
                                    "description": "plik z folderu pracy albo zlecenia, np. z lektor_nagraj",
                                },
                                "start": {"type": "number", "description": "od której sekundy filmu"},
                                "od": {"type": "number", "description": "od której sekundy nagrania"},
                                "do": {"type": "number", "description": "do której sekundy nagrania"},
                                "glosno": {"type": "number", "description": "0 do 4; 1: tak, jak w pliku"},
                                "rola": {
                                    "type": "string",
                                    "enum": list(ROLE),
                                    "description": "mowa: muzyka pod nią cichnie; muzyka: tło całego filmu; brak: efekt",
                                },
                            },
                            "required": ["plik"],
                        },
                    },
                    False,
                    "ścieżka dźwiękowa ułożona w czasie",
                ),
            },
            _film_scena,
            f"Scenę zapisz przez kod_zmien w {FOLDER}/<nazwa>/ i zostaw tam: późniejsza poprawka zmieni tylko jej część. Czas "
            "strony idzie z numeru klatki: requestAnimationFrame, performance.now, Date, setTimeout i animacje CSS działają "
            "zwyczajnie i niczego nie gubią. Gdy zdefiniujesz window.klatka = (sekunda, numer) => {…}, która rysuje dowolną "
            "chwilę, kadry z końca filmu są od razu; może być async. Scena, która sama coś przygotowuje, może podać "
            "window.gotowe (Promise). Strona widzi pliki z folderu pracy, załączniki pod zalaczniki/ i publiczny internet; "
            "inne biblioteki zainstaluj obok sceny (npm install przez kod_uruchom).\n" + _DOBRY_FILM + _POD_REKA,
            w_katalogu=True,
            pliki=True,
            skrot="Zrób film z własnej sceny w kodzie: animacja, 3D, typografia, każda klatka w dokładnym czasie, z dźwiękiem.",
        ),
        Narzedzie(
            "film_kadry",
            "Zobacz scenę filmu bez nagrywania, zwykle w kilka sekund: jeden kadr w dużym rozmiarze albo plansza klatek z czasem, "
            "z całości lub fragmentu, razem z błędami strony i czytelnością napisów. Obraz widzisz tylko Ty.",
            {
                "strona": ("string", True, _STRONA + "; studio: opis wszystkich pól studia 3D"),
                "sekundy": ("number", False, "ile trwa cała scena; przy chwile albo do można pominąć"),
                "chwile": (
                    {"type": "array", "items": {"type": "number"}},
                    False,
                    "sekundy do pokazania; jedna: duży kadr; brak: 12 równo z całości albo z od do",
                ),
                "od": ("number", False, "początek fragmentu, np. jednego przejścia"),
                "do": ("number", False, "koniec fragmentu"),
                "format": _FORMAT,
                "fps": _FPS,
            },
            _film_kadry,
            "Plansza całości pokazuje przebieg, od i do ruch z bliska (np. pół sekundy przejścia), a jedna chwila szczegóły. "
            "Podgląd jest tani, więc kilka wersji pomysłu można porównać, zanim powstanie film.",
            w_katalogu=True,
            czyta=True,
        ),
    ]
