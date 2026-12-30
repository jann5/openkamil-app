"""Czy stałe zadanie czytało cudzą treść, czyli coś, co mogło podsunąć plik, adresata albo zdanie do wysłania.

Pliki, programy i skrypty potrzebne do zadania idą bez karty, dopóki o tym, co wziąć, decyduje polecenie osoby. Gdy w tej
samej pracy była cudza treść (strona, mail, wiadomość, plik od kogoś), bez karty idzie tylko to, co osoba nazwała albo
już zatwierdziła na karcie. Nie porównujemy nazw z tą treścią: „dołącz umowę z pulpitu” nie podaje żadnej.

Ślad leży razem ze źródłami pracy (`Praca.pochodzenie`): `pochodzenie.OBCA` dokłada się tam, gdzie samo źródło tego nie
mówi. Dzięki temu przetrwa restart i dalszy ciąg po karcie, a Kamil, pomocnik i specjalista mają jeden wspólny."""

from __future__ import annotations

import ast
import ctypes
import os
import re
import sys
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import SQLAlchemyError

from openkamil import nazwy_plikow, sciezki
from openkamil.rutyny.pochodzenie import INNE, KOMPUTER, NAZWY, OBCA, PRZERWA, ROZMOWY, bez_miejsca, rodzaj, z_narzedzia

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.rozmowa.model import Wpis

# Własne rzeczy osoby: kontakty, notatki, jej dane i pliki. Reszta źródeł (także ekran i programy, czyli samo
# „komputer”) może pokazać słowa kogoś innego.
_WLASNE = frozenset({NAZWY, "kontakty", "prywatne", "dane", PRZERWA})

# Narzędzia bez własnego źródła (`pochodzenie.Z_KANALU`), które pokazują słowa innych ludzi albo coś z sieci.
CZYTA_CUDZE = frozenset(
    "pamiec_szukaj pamiec_lista pamiec_o pamiec_encja pamiec_historia pamiec_ustalenia historia_pracy kanal_wiedza "
    "ustalenia_z_rozmowy notatka_z_nagrania film_obejrzyj procedura_czytaj procedura_wczytaj procedura_historia "
    "tablica_stan zespol_zlecenie zrodla_sprawdz cennik_importuj projekt_uruchom projekt_pokaz".split()
) | {*ROZMOWY}
# Narzędzia ze źródłem „dane”, które same nikogo nie cytują: zapisują to, co podał Kamil.
BEZ_CUDZYCH = frozenset("lista_zaloz panel_zapisz pdf_oferta szablon_zapisz".split())
# Pokazują profil firmy albo nazwę i kolumny listy: czy to cudze, mówi znak przy wpisie (`pamiec_wlasne`).
Z_PROFILU = frozenset({"firma_profil", "firma_zmien"})
Z_LISTY = frozenset({"lista_kto_widzi", "lista_zapisz", "lista_zmien"})
# Program, który używa tylko tych bibliotek, nie ma czym zajrzeć do sieci ani uruchomić drugiego programu.
_BEZ_SIECI = frozenset(
    "__future__ base64 bisect calendar collections copy csv dataclasses datetime decimal difflib docx enum fitz fractions "
    "functools glob hashlib heapq io itertools json locale math matplotlib numpy openpyxl operator os pandas pathlib PIL "
    "pptx pypdf random re reportlab seaborn shutil statistics string sys tempfile textwrap time typing unicodedata uuid "
    "warnings xlsxwriter zipfile zoneinfo".split()
)
_WYKONUJE = re.compile(
    r"eval|exec\w*|compile|getattr|globals|locals|vars|system|popen|spawn\w*|posix_spawn\w*|fork\w*|modules"
)
_Z_SIECI = re.compile(r":/|www\.|FOLDER_ZESPOLU")  # pandas.read_csv("https://…") albo pliki, które zostawili inni
_SKAD_POBRANY = b"com.apple.metadata:kMDItemWhereFroms"


def cudze(zrodlo: str) -> bool:
    """Czy treść z tego źródła mógł napisać ktoś inny niż osoba, która zleca."""
    return not (rodzaj(zrodlo) in _WLASNE or zrodlo.startswith(f"{KOMPUTER}:"))


def przy_cudzej(zrodlo: str, wszystkie: Collection[str]) -> bool:
    """Czy obok tego źródła była cudza treść, która mogła je podsunąć. Samo sobie nic nie podsuwa."""
    return any(x != zrodlo and cudze(x) for x in bez_miejsca(wszystkie))


# --- skąd wiadomo -----------------------------------------------------------------------------------------------------
def _bez_sieci(kod: Any) -> bool:
    if not isinstance(kod, str) or not kod.strip():
        return False
    try:
        drzewo = ast.parse(kod)
    except (SyntaxError, ValueError):
        return False
    for x in ast.walk(drzewo):
        if isinstance(x, ast.Import) and any(a.name.split(".")[0] not in _BEZ_SIECI for a in x.names):
            return False
        if isinstance(x, ast.ImportFrom) and (x.level or (x.module or "").split(".")[0] not in _BEZ_SIECI):
            return False
        nazwy = [x.id] if isinstance(x, ast.Name) else [x.attr] if isinstance(x, ast.Attribute) else []
        nazwy += [a.name for a in x.names] if isinstance(x, ast.ImportFrom) else []
        if any(
            n.startswith("__") or (n != "compile" or isinstance(x, ast.Name)) and _WYKONUJE.fullmatch(n) for n in nazwy
        ):
            return False  # re.compile wolno
        if isinstance(x, ast.Constant) and isinstance(x.value, (str, bytes)):
            napis = x.value if isinstance(x.value, str) else x.value.decode("latin-1")
            if _Z_SIECI.search(napis):
                return False
    return True


def _z_innej_reki(p: Praca) -> bool:
    """W plikach tej rozmowy leży coś, co przysłał ktoś inny niż osoba, która zleca."""
    from openkamil import pliki_rozmowy

    if p.wejscie is None or not p.wejscie.is_dir():
        return False
    for f in p.wejscie.iterdir():
        if (skad := pliki_rozmowy.pochodzenie(f)) is None or pliki_rozmowy.od_zlecajacego(f):
            continue
        # W oknie aplikacji pisze tylko osoba, więc plik bez autora jest jej; w komunikatorze nie wiadomo czyj.
        if skad.autor != pliki_rozmowy.KAMIL and (skad.autor or (p.miejsce is not None and not skad.do_zadania)):
            return True
    return False


def _pokazuje_cudze(p: Praca, nazwa: str, a: dict, skad: Collection[str]) -> bool:
    if nazwa in CZYTA_CUDZE:
        return a.get("co") not in ("osoby", "kanaly")  # same nazwy, bez treści rozmów
    if nazwa == "kod_uruchom":
        from openkamil.rutyny import co_czyta_program

        return bool(a.get("uslugi")) or not _bez_sieci(kod := a.get("kod")) or co_czyta_program.cudzy_plik(p, str(kod))
    if nazwa in Z_PROFILU | Z_LISTY:
        return _cudzy_wpis(p, nazwa)
    return "dane" in skad and nazwa not in BEZ_CUDZYCH


def _cudzy_wpis(p: Praca, nazwa: str) -> bool:
    from openkamil import listy, pamiec_wlasne

    try:
        if nazwa in Z_PROFILU:
            return pamiec_wlasne.cudza_firma(p)
        return pamiec_wlasne.cudze_listy(p.gdzie, listy.moje(p.gdzie, p.miejsce))  # błąd narzędzia wymienia wszystkie
    except (SQLAlchemyError, ValueError, KeyError):  # nie wiadomo, skąd to jest
        return True


def po_narzedziu(p: Praca, nazwa: str, argumenty: Any, skad: Collection[str]) -> frozenset[str]:
    """Ślad, który to wywołanie zostawia w źródłach pracy. Pusty: źródło samo o tym mówi albo nie było tam nic cudzego."""
    a = argumenty if isinstance(argumenty, dict) else {}
    if OBCA in p.pochodzenie or not (_pokazuje_cudze(p, nazwa, a, skad) or _z_innej_reki(p)):
        return frozenset()
    return frozenset({OBCA})


def przed_krokiem(p: Praca) -> None:
    """Pliki z komputera, które ta praca widziała, zanim zaczęło się to wywołanie (razem z wywołaniami pomocników)."""
    p.wczesniej_z_dysku = frozenset(x for x in p.pochodzenie if x.startswith(f"{KOMPUTER}:"))


def po_pliku(p: Praca, nowe: Collection[str]) -> frozenset[str]:
    """Nie wiadomo, skąd osoba ma plik na dysku, więc jego treść może wskazać następne źródło. Pliki wzięte jednym
    wywołaniem niczego sobie nie podsuwają, a to, co osoba nazwała, i tak idzie bez karty."""
    from openkamil.rutyny.zrodla_zgody import PRYWATNE

    if not p.wczesniej_z_dysku or OBCA in p.pochodzenie:
        return frozenset()
    znane = {_ten_plik(x) for x in p.wczesniej_z_dysku}
    inne = any(x == NAZWY or rodzaj(x) in PRYWATNE and _ten_plik(x) not in znane for x in nowe)
    return frozenset({OBCA}) if inne else frozenset()


def _ten_plik(zrodlo: str) -> str:
    miejsce = zrodlo.removeprefix(f"{KOMPUTER}:")
    if miejsce == zrodlo or not (miejsce.startswith("~") or sciezki.pelna(miejsce)):
        return zrodlo
    return nazwy_plikow.klucz(sciezki.prawdziwa(miejsce))


def z_folderu(p: Praca, folder: Path, f: Path) -> None:
    """Praca wzięła plik z folderu, w którym leżą też pliki innych i to, co Kamil zapisał dawniej z cudzej treści."""
    from openkamil import pamiec_wlasne

    try:
        gora = f.resolve().relative_to(folder.resolve()).parts[:1]
        obcy = pamiec_wlasne.cudze_w_folderze(p, folder, set(gora))
    except (NotImplementedError, OSError, SQLAlchemyError, ValueError):
        obcy = True
    if obcy:
        p.pochodzenie.add(OBCA)


def na_starcie(p: Praca) -> frozenset[str]:
    """Cudza treść, którą zadanie ma od początku: zdarzenie, które je uruchomiło, plik od kogoś albo to, co Kamil czytał
    w rozmowie, w której osoba je zakładała."""
    from openkamil import przeczytane
    from openkamil.db import sesja
    from openkamil.db.modele import Rutyna
    from openkamil.rutyny import zrodla_wysylki, zrodla_zalozenia

    if (nr := zrodla_wysylki.zadanie(p)) is None:
        return frozenset()
    with sesja() as s:
        r = s.get(Rutyna, nr)
        zdarzenie = r is not None and bool(r.warunek)
    # Dalszy ciąg po karcie toczy się już w rozmowie, więc mogą w niej być cudze wiadomości.
    w_rozmowie_ = p.rutyna is None and przeczytane.cudze_w_rozmowie(p)
    jest = zdarzenie or w_rozmowie_ or zrodla_zalozenia.po_cudzej_tresci(nr) or _z_innej_reki(p)
    return frozenset({OBCA}) if jest else frozenset()


def z_kontekstu(p: Praca, wiadomosc: str) -> None:
    """To, co Kamil dostał razem ze zleceniem: wpisy w pamięci, umiejętności i instrukcja kanału. Same trafiają do
    każdej pracy, więc wpis kogoś innego zostawia taki sam ślad jak przeczytana strona."""
    from openkamil import pamiec_wlasne
    from openkamil.rutyny import zrodla_wysylki

    zadanie = zrodla_wysylki.zadanie(p) is not None
    if p.czytal_cudze or (zadanie and OBCA in p.pochodzenie):
        return
    try:
        jest = pamiec_wlasne.cudze_w_kontekscie(p, wiadomosc)
    except (SQLAlchemyError, ValueError, KeyError):  # nie wiadomo, skąd są te wpisy
        jest = True
    if not jest:
        return
    p.czytal_cudze = True
    if zadanie:
        p.pochodzenie.add(OBCA)
        if p.rutyna is not None:
            zrodla_wysylki.zapamietaj(p)


def w_rozmowie(p: Praca, nazwa: str, argumenty: Any) -> None:
    """Zwykła rozmowa, w której osoba może zaraz założyć zadanie: to, co Kamil tu przeczytał, mogło trafić do polecenia."""
    while p.rodzic is not None:  # pomocnik czyta dla Kamila
        p = p.rodzic
    if p.czytal_cudze:
        return
    a = argumenty if isinstance(argumenty, dict) else {}
    skad = frozenset() if nazwa in ROZMOWY else z_narzedzia(p, nazwa, a)
    p.czytal_cudze = _pokazuje_cudze(p, nazwa, a, skad) or any(cudze(x) for x in skad - {INNE})


def z_wiadomosci(p: Praca, teksty: Iterable[str], *, wokol: bool = False) -> None:
    """Wiadomość, którą osoba przekazała albo wkleiła, to cudza treść jak przeczytana strona: na starcie i dosłana w
    trakcie. `wokol`: cudza treść jest w rozmowie dołączonej do zlecenia (`wsrod_wpisow`). Plik, który osoba sama
    dołączyła, tu nie należy."""
    from openkamil import przeczytane
    from openkamil.rozmowa import przytoczone
    from openkamil.rutyny import zrodla_wysylki

    while p.rodzic is not None:
        p = p.rodzic
    if any(przytoczone.bez(t) != t for t in teksty):
        przeczytane.przekazana(p)
    elif not wokol:
        return
    if zrodla_wysylki.zadanie(p) is None:
        p.czytal_cudze = True
    else:
        p.pochodzenie.add(OBCA)


def wsrod_wpisow(wpisy: Iterable[Wpis], zlecajacy: str | None) -> bool:
    """Czy wśród wiadomości, które Kamil dostaje razem ze zleceniem (wątek, tło kanału, wcześniejsza rozmowa prywatna),
    jest coś od kogoś innego niż osoba, która zleca, albo coś, co tylko przekazała dalej."""
    from openkamil.rozmowa import przytoczone

    return any(
        w.autor != zlecajacy or przytoczone.bez(w.tekst) != w.tekst
        for w in wpisy
        if w.tekst and not (w.od_kamila or w.usunieta)
    )


def przy_zakladaniu(p: Praca, pliki_zadania: Collection[str] = ()) -> bool:
    """`pliki_zadania`: pliki z dysku, które zadanie już ma. Każde uruchomienie zna je od początku, więc następny plik po
    nich i tak dostanie kartę."""
    from openkamil import przeczytane

    # Plik z komputera przeczytany wcześniej też: nie wiadomo, skąd osoba go ma, a jego treść mogła trafić do polecenia
    # zadania. Plik dołączony do zadania dopiero tym wywołaniem niczego w nim nie podsunął.
    wczesniej = set(map(_ten_plik, p.wczesniej_z_dysku))
    teraz = {_ten_plik(x) for x in p.pochodzenie if x.startswith(f"{KOMPUTER}:")}
    if teraz <= wczesniej:
        wczesniej -= set(map(_ten_plik, pliki_zadania))
    z_pracy = bool(wczesniej) or any(map(cudze, p.pochodzenie))
    return p.czytal_cudze or z_pracy or _z_innej_reki(p) or przeczytane.cudze_w_rozmowie(p)


def z_sieci(f: Path) -> bool:
    """Czy system zapisał przy pliku, że ktoś go przysłał albo że jest pobrany: z przeglądarki, z maila, przez AirDrop."""
    try:
        if sys.platform == "darwin":
            return ctypes.CDLL(None).getxattr(os.fsencode(f), _SKAD_POBRANY, None, ctypes.c_size_t(0), 0, 0) > 0
        if sys.platform == "win32":
            return Path(f"{f}:Zone.Identifier").exists()
    except (OSError, AttributeError, ValueError):
        return True
    return False


__all__ = [
    "BEZ_CUDZYCH",
    "CZYTA_CUDZE",
    "cudze",
    "na_starcie",
    "po_narzedziu",
    "po_pliku",
    "przed_krokiem",
    "przy_cudzej",
    "przy_zakladaniu",
    "w_rozmowie",
    "wsrod_wpisow",
    "z_folderu",
    "z_kontekstu",
    "z_sieci",
    "z_wiadomosci",
]
