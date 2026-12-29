"""Kto otworzy to, co Kamil zbudował, i co działa u wszystkich.

Strona i aplikacja z projektu żyją na komputerze, na którym jest OpenKamil: otworzy je jego właściciel, a koleżanka z
kanału ani telefon już nie. Kamil dowiaduje się tego z wyniku narzędzia, zanim zbuduje coś, do czego nikt inny nie wejdzie.
Na kanale przycisk widzą wszyscy, więc zamiast ślepego linku jest akcją: właścicielowi otwiera stronę, a innym mówi, co
zamiast tego. Podpowiedzi pod odpowiedzią nie każą rozsyłać linku, który u nikogo nie zadziała."""

from __future__ import annotations

import importlib
import logging
import os
import re
import subprocess
import sys
from typing import TYPE_CHECKING

from openkamil import komputer
from openkamil.pamiec import WLASCICIEL

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

# Link, który działa tylko na jednym komputerze.
_TUTAJ = re.compile(r"https?://(?:localhost|127\.0\.0\.1|\[::1\]|[a-z0-9-]+\.localhost)(?::\d+)?(?:[/?#]|\b)", re.I)
# Propozycja, która ma sens dopiero wtedy, gdy inni wejdą pod ten link.
_ROZSYLA = re.compile(
    r"\b(?:link\w*|zapro(?:si|sz|ś)\w*|zaproszeni\w*|roze[sś]lij|rozsy[lł]\w*|udost[eę]pni\w*|kod\w* qr|qr"
    r"|invit\w*|share|sharing|url)\b",
    re.I,
)
_WSPOLNA = re.compile(r"\b(?:wsp[oó]ln\w+|shared|zip)\b", re.I)  # „Załóż wspólną listę i udostępnij ją zespołowi”


def link_publiczny() -> bool:
    """Czy Kamil umie dziś wystawić stronę w internecie. Usługa linków jest osobną częścią i bywa wyłączona."""
    try:
        return bool(importlib.import_module("openkamil.link_narzedzia").wlaczone())
    except ImportError:
        return False


# --- dla Kamila -------------------------------------------------------------------------------------------------------
def droga_dla_kilku() -> str:
    """Co działa od razu u każdego: jedno zdanie do wyniku narzędzia."""
    link = (
        " Strona w internecie to link_wystaw."
        if link_publiczny()
        else " Publicznego linku teraz nie ma, więc go nie obiecuj ani nie proponuj rozsyłania tego."
    )
    return (
        "Gdy mają z tego korzystać też inni, każdy u siebie (zapisy, dyżury, zgłoszenia, wspólne wpisy), zaproponuj od razu "
        "to, co działa u wszystkich: wspólną listę zespołu (lista_zaloz), do której każdy dopisuje się, pisząc do Ciebie, "
        "a na Slacku także zebranie odpowiedzi od osób (zbierz_odpowiedzi)." + link
    )


def kto_otworzy(p: Praca) -> str:
    """Do wyniku pierwszego uruchomienia: zanim Kamil dokończy coś, co miało być dla wszystkich."""
    if not komputer.siec_lokalna():
        kto = "nikt z ludzi: działa na serwerze bez publicznego adresu, więc dostaną tylko obraz"
    elif p.gdzie.osoba == WLASCICIEL:
        kto = "tylko ta osoba, na komputerze, na którym jest OpenKamil; z telefonu i z innych komputerów nikt"
    else:
        kto = "tylko właściciel OpenKamila na swoim komputerze; osoba, która o to prosi, dostanie sam obraz"
    return f"Kto to otworzy: {kto}. {droga_dla_kilku()}"


# --- przycisk na kanale -----------------------------------------------------------------------------------------------
def klik(id_: str, kto: str, en: bool = False) -> str:
    """Kliknięty „Otwórz na komputerze: …” w rozmowie kilku osób. Zwraca to, co zobaczy tylko klikający."""
    from openkamil import zgody
    from openkamil.pamiec import BladPamieci
    from openkamil.projekty import pokaz, rejestr, wersje

    x = rejestr.po_id(id_) if re.fullmatch(r"[a-z0-9-]{1,63}", id_ or "") else None
    if x is None or not x.pokazany or not wersje.istnieje(x):
        return (
            "This project is gone. Tell Kamil what to build again."
            if en
            else "Tego projektu już nie ma. Napisz do Kamila, co ma zrobić od nowa."
        )
    try:
        tytul = rejestr.ustawienia_projektu(wersje.ludzi(x)).tytul
    except BladPamieci:
        tytul = x.nazwa
    if not zgody._jest_wlascicielem(kto):
        return (
            f"“{tytul}” only opens on the OpenKamil owner’s computer, so it won’t open for you. The picture above shows "
            "what it looks like. If you want to sign up or add something from your own computer or phone, ask Kamil here "
            "to start a shared list for the team."
            if en
            else f"„{tytul}” otwiera się tylko na komputerze właściciela OpenKamila, więc u Ciebie się nie otworzy. "
            "Jak wygląda, widać na obrazie powyżej. Gdy chcesz się dopisać albo coś dodać ze swojego komputera lub "
            "telefonu, poproś tu Kamila o wspólną listę dla zespołu."
        )
    adres = pokaz.adres(x)
    if adres and komputer.siec_lokalna() and _otworz(adres):
        return (
            f"Opened “{tytul}” in the browser on your computer with OpenKamil. This link only works there: {adres}"
            if en
            else f"„{tytul}” jest otwarte w przeglądarce na Twoim komputerze z OpenKamilem. Link, który działa tylko tam: "
            f"{adres}"
        )
    return (
        f"I couldn’t open “{tytul}” for you. Open this link on your computer with OpenKamil: {adres}"
        if en
        else f"Nie udało się samo otworzyć „{tytul}”. Otwórz ten link na swoim komputerze z OpenKamilem: {adres}"
    )


def _otworz(adres: str) -> bool:
    """Domyślna przeglądarka właściciela. Adres składa program, nigdy treść z rozmowy."""
    try:
        if sys.platform == "win32":
            os.startfile(adres)  # noqa: S606 - własny adres http://localhost
            return True
        program = "/usr/bin/open" if sys.platform == "darwin" else "xdg-open"
        return subprocess.run([program, adres], capture_output=True, timeout=3).returncode == 0  # noqa: S603
    except (OSError, subprocess.SubprocessError) as e:
        log.info("strona projektu się nie otworzyła: %s", type(e).__name__)
        return False


# --- podpowiedzi pod odpowiedzią --------------------------------------------------------------------------------------
def tylko_tutaj(odpowiedz: str) -> bool:
    return bool(_TUTAJ.search(odpowiedz or ""))


def do_podpowiedzi(odpowiedz: str) -> str:
    """Fakt dla modelu, który układa następne kroki. "": odpowiedź nie ma linku z tego komputera."""
    if not tylko_tutaj(odpowiedz):
        return ""
    return (
        "KTO OTWORZY LINK Z ODPOWIEDZI\nTylko ten człowiek na swoim komputerze. U innych osób i na telefonie nie zadziała, "
        "więc krok, który go komuś wysyła albo na niego zaprasza, nic nie da. Dla kilku osób działa wspólna lista w Kamilu"
        + (" albo wystawienie strony pod publicznym linkiem." if link_publiczny() else ".")
    )


def bez_rozsylania(kroki: list[str], odpowiedz: str) -> list[str]:
    """Kroki bez tych, które każą rozesłać link działający na jednym komputerze."""
    if link_publiczny() or not tylko_tutaj(odpowiedz):
        return kroki
    return [k for k in kroki if _WSPOLNA.search(k) or not _ROZSYLA.search(k)]


__all__ = ["bez_rozsylania", "do_podpowiedzi", "droga_dla_kilku", "klik", "kto_otworzy", "link_publiczny"]
