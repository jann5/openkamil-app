"""Zlecenie czeka na konto AI: czy konto już wróciło i prywatna wiadomość do właściciela.

Kolejka zleceń (kolejka.py) trzyma zlecenie i rusza sama, gdy konto jest połączone. Co czyta człowiek: przerwanie.py."""

from __future__ import annotations

import logging

from openkamil.config import ustawienia
from openkamil.rozmowa.model import Przycisk

log = logging.getLogger(__name__)


def wybrane(kanal: str) -> tuple[str | None, str | None]:
    """(dostawca, konto), które człowiek wybrał dla tego komunikatora: na nim idzie też wszystko, co Kamil robi z tą
    rozmową obok zlecenia, żeby jej treść nie trafiła do innej firmy AI. (None, None): nie wybierał."""
    from openkamil.ai.komunikatory import wczytaj
    from openkamil.narzedzia import KOMUNIKATORY

    u = wczytaj(ustawienia().katalog_danych, kanal) if kanal in KOMUNIKATORY else None
    return (u.wybor.dostawca, u.wybor.konto) if u is not None else (None, None)


def dla_innych(kanal: str) -> tuple[str, str | None] | None:
    """Prośba kogoś innego niż właściciel. None: idzie zwykłą kartą na wybrane konto. (nazwa wybranego, nazwa innego):
    z wybranego korzysta tylko właściciel, więc zrobi to inne połączone konto, a bez niego (None) nie ma na czym."""
    from openkamil.ai.logowanie import DOSTAWCY, domyslna_usluga

    u = domyslna_usluga()
    wybor = wybrane(kanal)
    na = u.konto_dla_innej(*wybor)
    if na is None:
        return DOSTAWCY[wybor[0] or u.konto_do_pracy()[0]][1], None
    return (na[2], DOSTAWCY[na[0]][1]) if na[2] else None


def gotowe(kanal: str) -> bool:
    """Czy konto, na którym poszłoby teraz zlecenie z tego komunikatora, jest połączone. Bierze bieżący wybór
    właściciela, więc wystarczy też przełączyć komunikator na inne konto."""
    from openkamil.ai.logowanie import domyslna_usluga

    try:
        return domyslna_usluga().konto_do_pracy(*wybrane(kanal)) is not None
    except Exception:  # noqa: BLE001  (sprawdzimy znowu za chwilę, zlecenie dalej czeka)
        log.exception("sprawdzenie konta AI dla czekających zleceń")
        return False


def mozna_sprobowac(kanal: str) -> bool:
    """Człowiek pisze „już”: czy próba ma teraz sens. Poza połączonym kontem także to, które dostawca wcześniej odrzucił,
    a jego program znów mówi, że jest zalogowane (człowiek zalogował się poza Kamilem): rozstrzyga jedna próba."""
    from openkamil.ai.logowanie import domyslna_usluga

    if gotowe(kanal):
        return True
    try:
        return domyslna_usluga().odrzucone_a_zalogowane(*wybrane(kanal)) is not None
    except Exception:  # noqa: BLE001  (powiemy, że konto dalej czeka; kolejka i tak sprawdza je sama)
        log.exception("sprawdzenie odrzuconego konta AI")
        return False


def napisz_wlascicielowi(kanal: str, zespol: str, osoba: str, tekst: str, przycisk: Przycisk | None = None) -> bool:
    """Prywatna wiadomość do właściciela w jego komunikatorze. False: nie da się (wtedy instrukcja idzie do wątku)."""
    try:
        if kanal == "slack":
            from openkamil.kanaly.slack import SlackKanal, rozmowa_prywatna
            from openkamil.kanaly.slack_centrala import centrala
            from openkamil.kanaly.slack_lokalny import menedzer

            for zrodlo in (centrala(), menedzer()):
                klient = zrodlo.klient()
                if klient is None or zrodlo.zespol() != zespol:
                    continue
                return bool(SlackKanal(klient).napisz(rozmowa_prywatna(klient, osoba), tekst, przycisk))
        elif kanal == "teams":
            from openkamil.kanaly.teams import aktywny_kanal

            k = aktywny_kanal()
            rozmowa = k.rozmowa_prywatna(osoba) if k is not None else None
            return bool(rozmowa and k.napisz(rozmowa, tekst, przycisk))
        elif kanal in ("telegram", "discord"):
            from openkamil.kanaly import discord_lokalny, telegram_lokalny

            k = (telegram_lokalny if kanal == "telegram" else discord_lokalny).menedzer().kanal()
            rozmowa = k.rozmowa_prywatna(osoba) if k is not None and k.zespol == zespol else None
            return bool(rozmowa and k.napisz(rozmowa, tekst, przycisk))
    except Exception:  # noqa: BLE001  (zostaje instrukcja w wątku)
        log.warning("prywatna wiadomość do właściciela o koncie AI nie doszła", exc_info=True)
    return False
