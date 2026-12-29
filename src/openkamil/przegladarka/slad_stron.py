"""Co przeglądarka naprawdę zobaczyła w tym zleceniu, dla sprawdzenia końca (uczenie_koniec.py): która strona czeka na
zalogowanie i która się nie otworzyła.

Bez tego sędzia widzi same nazwy narzędzi. „Zaloguj się w tym oknie” brało się wtedy za poddanie się, a „strona nie
działa” za brak próby. Fakt powstaje i znika tylko z wyniku przeglądarki, nigdy ze słów Kamila."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from openkamil.przegladarka import wybor, zgoda_skrzynki

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca


log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Strona:
    host: str  # do czego Kamil chciał wejść (Gmail), a nie gdzie stoi formularz (accounts.google.com)
    przegladarka: str
    okno: str = ""  # nazwa przeglądarki, gdy jest ich kilka
    karta: str = ""  # pusta: karta pokazuje już co innego albo jest zamknięta
    kod: str = ""  # niepusty: strona się nie otworzyła, z tym błędem
    adres: str = ""


def _host(adres: str) -> str:
    return (urlsplit(adres or "").hostname or "").casefold()


def _usun(p: Praca, host: str) -> None:
    for k in [k for k in p.strony if wybor.ta_sama_poczta(k, host)]:
        del p.strony[k]


def odczytano(p: Praca, id_: str, karta: str, adres: str, *, cel: str = "", logowanie: bool = False) -> None:
    """Odczyt karty. `cel`: adres, który miał się otworzyć; pusty, gdy to dalszy ciąg tej samej strony (kliknięcie,
    odświeżenie, człowiek się zalogował)."""
    host = _host(adres)
    if not host:
        return
    tutaj = next((s for s in p.strony.values() if (s.przegladarka, s.karta) == (id_, karta) and not s.kod), None)
    if not logowanie:
        if tutaj and not cel:
            _usun(p, tutaj.host)
        zamknieto(p, id_, karta)
        for h in {host, _host(cel)} - {""}:
            _usun(p, h)
        return
    # Kolejny krok tego samego logowania (hasło po loginie, konto firmowe) stoi często pod innym adresem.
    chce = tutaj.host if tutaj and not cel else _host(zgoda_skrzynki.cel_poczty(adres)) or _host(cel) or host
    zamknieto(p, id_, karta)
    _usun(p, chce)
    p.strony[chce] = Strona(chce, id_, wybor.nazwa(p), karta)


def zamknieto(p: Praca, id_: str, karta: str) -> None:
    """Karta zniknęła albo pokazuje inną stronę: logowanie dalej jest potrzebne, tylko już go nie widać."""
    for k, s in list(p.strony.items()):
        if (s.przegladarka, s.karta) == (id_, karta):
            p.strony[k] = replace(s, karta="")


def zapisz_probe(p: Praca, adres: str) -> None:
    """Przeglądarka próbowała tej strony, z dowolnym skutkiem (bez internetu się nie liczy)."""
    if (host := _host(adres)) and host not in p.probowane_strony:
        p.probowane_strony.append(host)


def probowano(p: Praca, host: str) -> bool:
    return host.removeprefix("www.") in {h.removeprefix("www.") for h in p.probowane_strony}


def probowano_poczty(p: Praca, host: str) -> bool:
    return any(wybor.ta_sama_poczta(h, host) for h in p.probowane_strony)


def gdzie_indziej(p: Praca, host: str) -> list[str]:
    """Strony, których w tym zleceniu próbowano poza `host`; przy poczcie tylko inne poczty."""
    inne = [h for h in p.probowane_strony if not wybor.ta_sama_poczta(h, host)]
    return [h for h in inne if wybor.strona_poczty(h)] if wybor.strona_poczty(host) else inne


def nie_otwarto(p: Praca, id_: str, adres: str, kod: str) -> None:
    if host := _host(adres):
        zapisz_probe(p, adres)
        _usun(p, host)
        p.strony[host] = Strona(host, id_, wybor.nazwa(p), kod=kod, adres=urlsplit(adres).netloc.rpartition("@")[2])


def gdzie(s: Strona) -> str:
    return s.host + (f" w oknie „{s.okno}”" if s.okno else " w przeglądarce Kamila")


def _zalogowane_obok(p: Praca, s: Strona) -> str:
    """Gdzie to samo da się zrobić bez czekania na człowieka."""
    try:
        obok = [w["nazwa"] for w in wybor.znajace(p, s.host) if w["id"] != s.przegladarka]
        inne = wybor.inne_poczty(p, s.host) if wybor.strona_poczty(s.host) else []
    except Exception:  # noqa: BLE001 - przeglądarka mogła się zamknąć; sprawdzenie końca ma ruszyć i bez tego
        log.debug("gdzie indziej zalogowana: nie wiadomo", exc_info=True)
        return ""
    tekst = f" Ta sama strona jest zalogowana w przeglądarce: {', '.join(f'„{n}”' for n in obok)}." if obok else ""
    if inne:
        tekst += f" Zalogowana jest inna poczta: {', '.join(inne)}."
    return tekst or " Nigdzie indziej nie jest zalogowana."


def _co_dalej(p: Praca, s: Strona) -> str:
    """Czy po martwej stronie Kamil próbował gdzie indziej i co mu jeszcze zostało. Bez tego sędzia widział samą martwą
    stronę i brał plik zastępczy za oddaną pracę."""
    from openkamil.przegladarka import dalsza_droga

    try:
        if wybor.strona_poczty(s.host) and dalsza_droga.wskazana(p, s.host):
            return " Tę skrzynkę człowiek wskazał sam, więc inna jej nie zastępuje: nie każ otwierać innej."
        co = "poczty" if wybor.strona_poczty(s.host) else "strony"
        inne = gdzie_indziej(p, s.host)
        proby = f"W tym zleceniu otwierano też: {', '.join(inne[-5:])}." if inne else ""
        droga = dalsza_droga.dla_sedziego(p, s.host)
    except Exception:  # noqa: BLE001 - jak wyżej: sprawdzenie końca ma ruszyć i bez tego
        log.debug("co dalej po martwej stronie: nie wiadomo", exc_info=True)
        return ""
    return f" {proby or f'Innej {co} w przeglądarce w tym zleceniu nie próbowano.'}{droga}"


def dla_sedziego(p: Praca) -> list[str]:
    linie = []
    for s in list(p.strony.values()):
        if s.kod:
            linie.append(f"{s.adres}: przeglądarka próbowała, strona się nie otworzyła ({s.kod}).{_co_dalej(p, s)}")
            continue
        stan = "pokazuje logowanie i nadal go wymaga" if s.karta else "wymaga logowania (jego karty już nie widać)"
        linie.append(f"{gdzie(s)}: {stan}.{_zalogowane_obok(p, s)}")
    return linie


def czeka_na_logowanie(p: Praca) -> str:
    return ", ".join(gdzie(s) for s in list(p.strony.values()) if not s.kod)
