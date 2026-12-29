"""Czekanie na zdarzenie spoza rozmowy: plik, strona, sygnał z innego programu albo sama pora.

To druga połowa czekania (czekanie.py): tam odpowiedź w wątku i mail, tu reszta świata. Zapis leży w warunku czekania
pod kluczem `co`, więc lista, „Usuń”, restart i termin działają tak samo dla każdego zdarzenia. Sprawdza kod, bez
modelu AI, a Kamil przez ten czas nie zajmuje miejsca w kolejce. Programy w tle wracają same (po_tle.py); tu są tylko
pokazywane na liście."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil import czekanie_na_system
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.jezyk_okna import dwa, z_bledu
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.rutyny import warunki
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

PLIK, STRONA, SYGNAL, CZAS = "plik", "strona", "sygnal", "czas"
BRAK, W_TOKU = "brak", "w_toku"
SPOKOJ_S = 20.0  # tyle plik musi stać bez zmian: inaczej ktoś go jeszcze zapisuje
CO_ILE = {PLIK: timedelta(minutes=1), STRONA: timedelta(minutes=15), SYGNAL: timedelta(minutes=15)}

JEDNO_ZDARZENIE = "czekasz na jedno zdarzenie naraz: podaj tylko plik, strona, sygnal, tylko_czas albo mail"
PLIK_NIE_TUTAJ = "na pliki z komputera da się czekać tylko w zleceniu właściciela tego komputera"
PLIK_PELNA_SCIEZKA = "podaj pełną ścieżkę pliku albo folderu (od / albo ~)"
NIE_MA_FOLDERU = tu("nie ma folderu {folder} na tym komputerze, więc plik się tam nie pojawi; sprawdź ścieżkę")
PODAJ_PORE = "przy tylko_czas podaj w polu kiedy, do której pory czekać"
NIEZNANA_PORA = "nie rozumiem pory z pola kiedy; podaj datę i godzinę jako „RRRR-MM-DD GG:MM” albo np. „za 2 godziny”"

JEST = {
    PLIK: "Jest plik, na który czekałem. Wracam do sprawy.",
    STRONA: "Strona, na którą czekałem, się zmieniła. Wracam do sprawy.",
    SYGNAL: "Przyszedł sygnał, na który czekałem. Wracam do sprawy.",
    CZAS: "Minął czas, na który czekałem. Wracam do sprawy.",
}
NOTY = {
    PLIK: "plik albo folder {sciezka}, na który czekałeś, pojawił się albo zmienił. Przeczytaj go z dysku.",
    STRONA: (
        "strona {adres}, na którą czekałeś, się zmieniła. Obie wersje masz w załącznikach strona_przed.txt i "
        "strona_teraz.txt, o ile dało się je zapisać."
    ),
    SYGNAL: "inny program wysłał sygnał, na który czekałeś. Treść, jeśli była, jest w załącznikach sygnal_N.txt.",
    CZAS: "minął czas, który miałeś odczekać.",
}


def klucz_zrodla(co: dict | None) -> dict | None:
    """To samo czekanie co poprzednio? Tajny klucz sygnału się nie liczy."""
    return None if not co else {k: v for k, v in co.items() if k != "klucz"}


# --- zakładanie -----------------------------------------------------------------------------------------------------


def z_argumentow(p: Praca, a: dict) -> dict | None:
    """Zdarzenie, na które model chce czekać, albo None (odpowiedź w wątku lub mail)."""
    plik = str(a.get("plik") or "").strip()
    adres = str(a.get("strona") or "").strip()
    if plik.startswith(("http://", "https://")):
        plik, adres = "", adres or plik
    sygnal, czas = bool(a.get("sygnal")), bool(a.get("tylko_czas"))
    mail = bool(a.get("mail_od") or a.get("mail_temat"))
    if sum(map(bool, (plik, adres, sygnal, czas, mail))) > 1:
        raise BladPamieci(JEDNO_ZDARZENIE)
    if plik:
        return _plik(p, plik)
    if adres:
        from openkamil.rutyny import narzedzia_rutyn

        return {"rodzaj": STRONA, "adres": narzedzia_rutyn._adres_strony(p, adres)}  # noqa: SLF001
    if sygnal:
        return _sygnal(p)
    if czas:
        if not " ".join(str(a.get("kiedy") or "").split()):
            raise BladPamieci(PODAJ_PORE)
        return {"rodzaj": CZAS}
    return None


def _plik(p: Praca, sciezka: str) -> dict:
    if p.gdzie.osoba != WLASCICIEL or p.gdzie.zewnetrzna or p.od_innej:
        raise BladPamieci(PLIK_NIE_TUTAJ)
    plik = Path(sciezka).expanduser()
    if not plik.is_absolute():
        raise BladPamieci(PLIK_PELNA_SCIEZKA)
    if not plik.parent.is_dir():
        raise BladPamieci(NIE_MA_FOLDERU.format(folder=plik.parent))
    return {"rodzaj": PLIK, "sciezka": str(plik)}


def _sygnal(p: Praca) -> dict:
    from openkamil.rutyny import narzedzia_rutyn as n

    if ustawienia().brama_sekret is not None:
        raise BladPamieci(n.SYGNAL_NIE_TUTAJ)
    if not (n._w_aplikacji(p) or n._moja_prywatna(p, n._miejsce(p))):  # noqa: SLF001
        raise BladPamieci(n.SYGNAL_PRYWATNIE)
    return {"rodzaj": SYGNAL, "klucz": secrets.token_hex(16)}


# --- sprawdzanie ----------------------------------------------------------------------------------------------------


def _odcisk_pliku(co: dict, spokoj_s: float) -> str:
    p = Path(co["sciezka"])
    try:  # o Biurko, Dokumenty i Pobrane macOS może pytać człowieka; zegar stałych zadań nie czeka na odpowiedź
        czekanie_na_system.wejdz(p, odmowa=False)
    except BladPamieci as e:
        raise warunki.BladWarunku(z_bledu(e)) from e
    try:
        st = p.stat()
        if p.is_dir():
            wpisy = warunki._wpisy(p)  # noqa: SLF001  (bez plików tymczasowych i pobierań w toku)
            ostatnia = max((m for _, _, m in wpisy), default=0)
            stan = hashlib.sha256(json.dumps(wpisy).encode()).hexdigest()[:32]
        else:
            ostatnia, stan = st.st_mtime_ns, f"{st.st_size}:{st.st_mtime_ns}"
    except FileNotFoundError:
        return BRAK
    except OSError as e:
        raise warunki.BladWarunku(
            dwa("Nie mogę sprawdzić „{}”: nie ma go albo nie mam do niego dostępu.", p.name or p)
        ) from e
    return W_TOKU if 0 <= time.time() - ostatnia / 1e9 < spokoj_s else stan


def odcisk(co: dict) -> str:
    rodzaj = co["rodzaj"]
    if rodzaj == PLIK:
        return _odcisk_pliku(co, SPOKOJ_S)
    if rodzaj == CZAS:
        return CZAS
    return warunki.odcisk(co)


def stan_poczatkowy(co: dict) -> str:
    """Stan przy zakładaniu: plik zapisany przed chwilą już jest, a nie dopiero się pojawi."""
    return _odcisk_pliku(co, 0) if co["rodzaj"] == PLIK else odcisk(co)


def rusza(co: dict, przed: str | None, teraz: str) -> bool:
    if co["rodzaj"] == PLIK:  # samo skasowanie to nie jest plik, na który ktoś czeka
        return teraz not in (BRAK, W_TOKU) and teraz != przed
    if co["rodzaj"] == SYGNAL:
        return int(teraz) > int(przed or 0)
    return przed != teraz


def co_ile(co: dict) -> timedelta | None:
    """Jak często zaglądać. None: dopiero o terminie."""
    return CO_ILE.get(co["rodzaj"])


def zalaczniki(id_: int, co: dict, przed: str | None, teraz: str) -> Path | None:
    if co["rodzaj"] == STRONA:
        return warunki.wersje_strony(id_, przed, teraz)
    if co["rodzaj"] == SYGNAL:
        return warunki.nowe_sygnaly(id_, co, przed, teraz)
    return None


def nota(co: dict) -> str:
    return NOTY[co["rodzaj"]].format(**co)


def opis(co: dict) -> str:
    """Na co czeka, słowami (listy stałych zadań)."""
    if co["rodzaj"] == PLIK:
        p = Path(co["sciezka"])
        if p.is_dir():
            return f"gdy coś się zmieni w folderze „{p.name}”"
        return f"gdy pojawi się albo zmieni plik „{p.name}”"
    if co["rodzaj"] == STRONA:
        return f"gdy zmieni się strona {warunki._krotko(co['adres'])}"  # noqa: SLF001
    if co["rodzaj"] == SYGNAL:
        return "gdy inny program wyśle sygnał"
    return "gdy minie ustalony czas"


def o_zalozeniu(co: dict, adres: str | None) -> str:
    """Dopisek dla modelu po założeniu czekania."""
    if co["rodzaj"] == PLIK and Path(co["sciezka"]).is_file():
        return (
            " Ten plik już teraz istnieje, więc obudzi Cię dopiero jego zmiana. Jeśli chodziło o to, żeby po prostu "
            "był, nie czekaj, tylko zrób swoje od razu i usuń to czekanie."
        )
    if co["rodzaj"] == SYGNAL and adres:
        return f" Adres sygnału (podaj go tej osobie, nie publikuj): {adres}"
    return ""


# --- programy w tle -------------------------------------------------------------------------------------------------


def programy_w_tle(kto: str | None) -> str:
    """Linie listy o programach, na których koniec Kamil czeka. `kto`: kanał:zespół:osoba, None: właściciel."""
    from openkamil import po_tle

    with sesja() as s:
        wiersze = s.scalars(select(ZlecenieWKolejce).where(ZlecenieWKolejce.stan == po_tle.W_TLE)).all()
        opisy = [
            str(json.loads(w.dane).get("opis") or "")
            for w in wiersze
            if kto is None or kto == f"{w.kanal}:{w.zespol}:{w.zlecajacy}"
        ]
    return "".join(
        f"\n- program w tle „{o}”: wrócę do wątku, gdy skończy; zatrzyma go „stop” napisane w tamtym wątku"
        for o in opisy
    )
