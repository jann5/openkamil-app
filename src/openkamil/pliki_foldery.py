"""Foldery na ekranie „Pliki”: człowiek albo Kamil układa pliki ze zleceń w nazwane foldery.

Folder to tylko nazwa przy pliku: plik na dysku nie zmienia miejsca, więc rozmowy, cofanie i pobieranie działają jak
wcześniej. Folder powstaje z pierwszym plikiem i znika z ostatnim. Pliki w folderach nie znikają same po
`przechowuj_pliki_dni` (`pliki_zachowane`): kto coś odłożył do folderu, chce to tam znaleźć.

Zapis: `<katalog danych>/pliki-foldery.json`: {"pliki": {klucz: folder}, "cofnij": {klucz: folder przed zmianą Kamila}}.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from typing import TYPE_CHECKING

from openkamil import pliki_usuniete, pliki_zlecen
from openkamil.config import ustawienia
from openkamil.pliki_zlecen import BladPliku
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

NARZEDZIE = "pliki_foldery"
PLIK = "pliki-foldery.json"
MAX_NAZWA = 60
MAX_POKAZ = 60
_blokada = threading.Lock()


def _zapisane() -> dict[str, dict[str, str]]:
    """OSError albo ValueError: zapisu nie da się odczytać."""
    try:
        d = json.loads((ustawienia().katalog_danych / PLIK).read_text(encoding="utf-8"))
    except FileNotFoundError:
        d = {}
    if not isinstance(d, dict):
        raise ValueError(PLIK)
    return {
        pole: {k: v for k, v in (d.get(pole) or {}).items() if isinstance(k, str) and isinstance(v, str)}
        for pole in ("pliki", "cofnij")
    }


def pliki_w_folderach() -> dict[str, str]:
    """Klucz pliku i jego folder. OSError albo ValueError, gdy zapisu nie da się odczytać (porządki wtedy stoją)."""
    return _zapisane()["pliki"]


def bez_bledu() -> dict[str, str]:
    try:
        return pliki_w_folderach()
    except (OSError, ValueError):
        log.warning("nie odczytano folderów plików", exc_info=True)
        return {}


def nazwa(tekst: str) -> str:
    n = " ".join("".join(c if c.isprintable() else " " for c in tekst).split())
    if len(n) > MAX_NAZWA:
        raise BladPliku(400, "Nazwa folderu jest za długa. Wybierz krótszą.")
    return n


def przenies(zmiany: dict[str, str], kamil: bool = False) -> tuple[dict[str, str], list[str]]:
    """{klucz: folder}; pusty folder wyjmuje plik z folderu. Zwraca, gdzie pliki były wcześniej (do „Cofnij”), i zdania
    dla człowieka o plikach, których już nie ma. `kamil`: tę zmianę cofa potem narzędzie Kamila."""
    bledy, dobre = [], {}
    for k, folder in zmiany.items():
        try:
            pliki_zlecen.sciezka(k)
            dobre[k] = nazwa(folder)
        except BladPliku as e:
            if e.status == 400:
                raise
            bledy.append(e.komunikat)
    dane = ustawienia().katalog_danych
    with _blokada:
        try:
            wszystko = _zapisane()
        except (OSError, ValueError) as e:  # nie nadpisujemy zapisu, z którego może da się jeszcze coś odzyskać
            log.warning("nie odczytano folderów plików", exc_info=True)
            raise BladPliku(500, "Nie udało się odczytać folderów. Spróbuj jeszcze raz.") from e
        foldery = wszystko["pliki"]
        # „umowy” i „Umowy” to ten sam folder: zostaje pisownia, która już jest. Zmiana wielkości liter całego folderu
        # przenosi wszystkie jego pliki, więc wtedy obowiązuje nowa.
        pisownia = {f.casefold(): f for k, f in foldery.items() if k not in dobre}
        dobre = {k: pisownia.setdefault(f.casefold(), f) for k, f in dobre.items()}
        wczesniej = {k: foldery.get(k, "") for k, f in dobre.items() if foldery.get(k, "") != f}
        if wczesniej:
            foldery |= {k: dobre[k] for k in wczesniej}
            # Plik w ostatnio usuniętych może wrócić, wtedy wraca do swojego folderu.
            foldery = {k: f for k, f in foldery.items() if f and ((dane / k).is_file() or pliki_usuniete.jest(k))}
            obok = dane / f".{PLIK}.nowy"
            try:
                obok.write_text(
                    json.dumps({"pliki": foldery, "cofnij": wczesniej if kamil else {}}, ensure_ascii=False),
                    encoding="utf-8",
                )
                os.replace(obok, dane / PLIK)
            except OSError as e:
                log.warning("nie zapisano folderów plików", exc_info=True)
                raise BladPliku(500, "Nie udało się tego zapisać. Sprawdź, czy na dysku jest wolne miejsce.") from e
    return wczesniej, list(dict.fromkeys(bledy))


# --- narzędzie Kamila ------------------------------------------------------------------------------------------------
def _dla(p: Praca) -> bool:
    from openkamil import dawne_rozmowy

    return dawne_rozmowy._prywatnie(p) and dawne_rozmowy._wlasciciel(p)


def _spis(szukaj: str) -> str:
    from openkamil.pamiec_tekst import bez_ogonkow

    slowa = bez_ogonkow(szukaj).split()
    pasuja = [o for o in pliki_zlecen.lista() if all(s in bez_ogonkow(f"{o['nazwa']} {o['folder']}") for s in slowa)]
    if not pasuja:
        return "Nie ma takich plików na ekranie Pliki. Spróbuj krótszego słowa albo wywołaj bez argumentów."
    linie = [
        f"- {o['klucz']} · {datetime.fromtimestamp(o['zmieniono']):%d.%m.%Y} · "
        f"{'zrobiony przez Kamila' if o['od'] == 'kamil' else 'od osoby'} · folder: {o['folder'] or 'brak'}"
        for o in pasuja[:MAX_POKAZ]
    ]
    if len(pasuja) > MAX_POKAZ:
        linie.append(f"…i {len(pasuja) - MAX_POKAZ} starszych: zawęź polem szukaj.")
    foldery = sorted({o["folder"] for o in pasuja if o["folder"]})
    return "\n".join(
        [*linie, f"Foldery: {', '.join(foldery) or 'jeszcze żadnego'}.", "Ułożysz je polem przenies, od razu."]
    )


def _klucz_z(co: str, po_nazwie: dict[str, list[str]]) -> str:
    from openkamil.pamiec import BladPamieci as Blad

    if "/" in co:
        return co
    pasuja = po_nazwie.get(co.casefold(), [])
    if len(pasuja) != 1:
        ile = "jest kilka" if pasuja else "nie ma"
        raise Blad(f"Plików „{co}” {ile} na ekranie Pliki. Podaj w polu plik cały początek linii ze spisu.")
    return pasuja[0]


def _wykonaj(p: Praca, a: dict) -> str:
    from openkamil.pamiec import BladPamieci as Blad

    try:
        if a.get("cofnij"):
            poprzednio = _zapisane()["cofnij"]
            if not poprzednio:
                raise Blad(
                    "Nie ma już czego cofnąć: potem ktoś zmieniał foldery w aplikacji albo nic nie było ułożone. "
                    "Pojedyncze pliki przełożysz polem przenies."
                )
            zmienione, bledy = przenies(poprzednio)
            return " ".join([f"Cofnięte: {len(zmienione)} plików wróciło tam, gdzie były.", *bledy])
        if not (lista := a.get("przenies")):
            return _spis(str(a.get("szukaj") or ""))
        po_nazwie: dict[str, list[str]] = {}
        for o in pliki_zlecen.wszystkie():
            po_nazwie.setdefault(o["nazwa"].casefold(), []).append(o["klucz"])
        zmiany = {_klucz_z(str(x["plik"]).strip(), po_nazwie): str(x.get("folder") or "") for x in lista}
        zmienione, bledy = przenies(zmiany, kamil=True)
    except BladPliku as e:
        raise Blad(e.komunikat) from None
    except Blad:
        raise
    except (OSError, ValueError) as e:
        raise Blad("Nie udało się odczytać folderów. Spróbuj jeszcze raz.") from e
    teraz = bez_bledu()
    ile: dict[str, int] = {}
    for k in zmienione:
        ile[teraz.get(k, "")] = ile.get(teraz.get(k, ""), 0) + 1
    gdzie = ", ".join(f"„{f}”: {n}" if f else f"poza folderami: {n}" for f, n in sorted(ile.items()))
    wynik = f"Ułożone ({gdzie}). Widać to na ekranie Pliki." if zmienione else "Te pliki już tam są, nic nie zmieniłem."
    return " ".join([wynik, *(["Cofniesz to polem cofnij."] if zmienione else []), *bledy])


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NARZEDZIE,
            tu(
                "Foldery na ekranie Pliki w aplikacji OpenKamil, gdzie leżą pliki ze wszystkich zleceń tej osoby. Bez "
                "argumentów daje spis plików z folderami; „poukładaj mi pliki” to spis, a potem jedno wywołanie z "
                "przenies. Na dysku nic nie zmienia miejsca i nic nie jest usuwane. Pliki komputera porządkuje dysk_zmien."
            ),
            {
                "szukaj": ("string", False, "spis tylko tych, które mają te słowa w nazwie albo w folderze"),
                "przenies": (
                    {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "plik": {"type": "string", "description": "początek linii ze spisu albo sama nazwa"},
                                "folder": {
                                    "type": "string",
                                    "description": "nazwa folderu, nowego albo tego, który jest; puste: wyjmij",
                                },
                            },
                            "required": ["plik", "folder"],
                        },
                    },
                    False,
                    "wszystkie pliki naraz; zmiana nazwy folderu to przeniesienie jego plików do nowego",
                ),
                "cofnij": ("boolean", False, "true: cofa ostatnie ułożenie"),
            },
            _wykonaj,
            w_katalogu=True,
            powtarzalne=True,
            dla=_dla,
            poza_dla="pliki z ekranu Pliki układa tylko ich właściciel w swojej prywatnej rozmowie",
        )
    ]
