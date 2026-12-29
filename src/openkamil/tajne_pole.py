"""Pole tajne w formularzu: login i hasło do jednej strony albo klucz do jednej podłączonej usługi.

Hasła nie ma w formularzu, w rozmowie, w bazie ani u modelu. Osoba wpisuje je w oknie aplikacji, a ono oddaje je wprost
do Haseł Kamila (szyfruje je system). Formularz pyta potem same Hasła Kamila, czy wpis do tej strony już jest, i Kamil
dostaje tylko „zapisane” albo odmowę. Dlatego to samo pole działa w Slacku i na telefonie: tam prowadzi do okna aplikacji.

Każde pole ma cel (`cel`: adres strony). Formularz pokazuje go dużymi literami, a hasło działa tylko pod tym adresem,
więc cudza treść nie wyłudzi hasła „do czegoś”.

Klucz do usługi ma cel `aplikacja:<id>@<ostatnie połączenie>`. Okno oddaje go wprost do podłączonych aplikacji
(`aplikacje.rdzen.wpisz_klucz`: sprawdza i szyfruje), a nazwa i adres na formularzu pochodzą z zapisanej aplikacji, nie od
modelu. Moment ostatniego połączenia odróżnia nowy klucz od starego, który usługa odrzuciła.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

RODZAJ = "tajne"
_HOST = re.compile(r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:[a-z]{2,}|xn--[a-z0-9-]+)")
_APLIKACJA = "aplikacja:"
BEZ_CELU = (
    "podaj jedno: „strona” (adres strony, do której jest to hasło, np. „ebok.pge.pl”) albo „aplikacja” (id usługi z "
    "aplikacja_podlacz, do której jest to klucz). Osoba musi widzieć, dokąd to wpisuje"
)
NIE_NA_KLUCZ = (
    "aplikacja „{}” nie czeka na klucz: nie ma jej na liście albo loguje się inaczej. Sprawdź ją w aplikacje_lista, a "
    "nową usługę dodaj przez aplikacja_podlacz"
)
CUDZY_KLUCZ = (
    "klucz do {} wpisuje właściciel OpenKamila przy usłudze, którą sam podłączył, więc od tej osoby go nie zbierasz. Zrób "
    "to, co nie wymaga tej usługi, i powiedz, czego brakuje"
)
BEZ_SEJFU = tu(
    "Haseł Kamila nie ma na tym serwerze, są w aplikacji na komputerze. Otwórz stronę logowania i użyj "
    "przegladarka_pokaz_czlowiekowi (co=logowanie): człowiek zaloguje się sam. Pozostałe pola możesz zadać formularzem"
)
CUDZE = (
    "Hasła Kamila należą do właściciela tego komputera, więc od innej osoby hasła nie zbierasz. Zrób to, co nie wymaga "
    "logowania, i powiedz, że zalogować może właściciel"
)
JUZ_JEST = (
    "hasło do {} jest już w Hasłach Kamila, więc nie proś o nie. Zaloguj się przez przegladarka_zaloguj, a gdy strona go "
    "nie przyjmie, pokaż człowiekowi okno: przegladarka_pokaz_czlowiekowi (co=haslo)"
)


def cel(strona: object) -> str:
    """„https://www.ebok.pge.pl/logowanie” → „ebok.pge.pl”. Pusty tekst: to nie jest adres strony. Litery spoza ASCII
    zostają zapisane jako xn--…, więc adres podrobiony podobną literą nie wygląda jak prawdziwy."""
    t = str(strona or "").strip().lower()
    try:
        host = urlsplit(t if "://" in t else f"https://{t}").hostname or ""
        host = host.encode("idna").decode()
    except ValueError:
        return ""
    host = host.removeprefix("www.").rstrip(".")
    return host if _HOST.fullmatch(host) else ""


def cel_klucza(id_: object) -> str:
    """Cel pola dla klucza do podłączonej usługi. Pusty tekst: takiej usługi nie ma albo nie używa klucza."""
    from openkamil.aplikacje import rdzen

    r = rdzen.rekord(str(id_ or "").strip())
    if r is None or r.get("logowanie") != rdzen.KLUCZ:
        return ""
    return f"{_APLIKACJA}{r['id']}@{r.get('polaczono') or ''}"


def aplikacja(cel: str) -> str:
    """Id usługi, gdy pole prosi o klucz. Pusty tekst: to hasło do strony."""
    return cel.removeprefix(_APLIKACJA).partition("@")[0] if cel.startswith(_APLIKACJA) else ""


def pokaz(cel: str) -> str:
    """Cel dużymi literami, tak jak widzi go osoba."""
    from openkamil.aplikacje import rdzen

    if not (id_ := aplikacja(cel)):
        return cel.upper()
    r = rdzen.rekord(id_) or {}
    host = urlsplit(str(r.get("adres") or "")).hostname or ""
    return " · ".join(x for x in (str(r.get("nazwa") or id_), host) if x).upper()


def _okno():  # noqa: ANN202
    from openkamil.przegladarka import narzedzia_przegladarki as npz
    from openkamil.przegladarka.aplikacja import OknoAplikacji

    b = npz.okno() if npz.w_aplikacji() else None
    return b if isinstance(b, OknoAplikacji) else None


def sprawdz(p: Praca, strona: str) -> None:
    """Czy w tej pracy wolno poprosić o hasło do `strona`. Powód odmowy mówi Kamilowi, co zrobić zamiast tego."""
    from openkamil.aplikacje import rdzen
    from openkamil.ekran.narzedzia_ekranu import wlasciciela

    if id_ := aplikacja(strona):
        r = rdzen.rekord(id_)
        if r is None or not wlasciciela(p) or rdzen.cudza(r):
            raise BladPamieci(CUDZY_KLUCZ.format(pokaz(strona)))
        return
    if _okno() is None:
        raise BladPamieci(BEZ_SEJFU)
    if not wlasciciela(p):
        raise BladPamieci(CUDZE)
    if zapisane(strona):
        raise BladPamieci(JUZ_JEST.format(strona))


def zapisane(strona: str) -> bool:
    """Czy w Hasłach Kamila jest wpis do tej strony, a przy kluczu: czy po pytaniu ktoś wpisał działający. Gdy aplikacja
    nie odpowiada: nie."""
    from openkamil.aplikacje import rdzen
    from openkamil.przegladarka.cdp import BladCDP

    if id_ := aplikacja(strona):
        r = rdzen.rekord(id_)
        return r is not None and rdzen.gotowa(r) and cel_klucza(id_) != strona
    try:
        b = _okno()
        return b is not None and b.w_sejfie(strona)
    except (BladCDP, BladPamieci):
        log.warning("nie sprawdziłem Haseł Kamila: aplikacja nie odpowiada")
        return False


def link(strona: str) -> str | None:
    """Adres, który na komputerze z Kamilem otwiera okno Haseł z wpisaną stroną."""
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    return None if aplikacja(strona) else npz.link("haslo", strona=strona)
