"""Czy czekająca karta zgody naprawdę stoi w komunikatorze.

Decyzję podejmuje się tam, gdzie toczy się rozmowa, więc aplikacja i telefon nie powtarzają karty, którą człowiek ma już
w Slacku, Teams, Telegramie, Discordzie albo w mailu. Karta nie może jednak zniknąć bez śladu: sam zapis, że powstała w
Slacku, nie wystarczy. Kanał zapisuje ją dopiero po udanej wysyłce (`zgoda.zapamietaj_karte`), a kliknąć da się ją tylko,
gdy ten komunikator jest dalej podłączony. W każdej wątpliwości karta zostaje w aplikacji."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime

from sqlalchemy import or_, select

from openkamil import zgoda
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.szkice import CZEKA, WidokSzkicu

log = logging.getLogger(__name__)

KANALY = ("slack", "teams", "telegram", "discord", "email")
# Tyle komunikator może nie odpowiadać, zanim uznamy go za rozłączony (start aplikacji, krótka przerwa w sieci), i tyle
# karta ma na dotarcie po końcu pracy.
ZWLOKA_S = 60

_blokada = threading.Lock()
_bez_polaczenia: dict[tuple[str, str | None], float] = {}  # (komunikator, workspace): od kiedy widzimy go rozłączonego


def stoi_w_komunikatorze(sz: WidokSzkicu) -> bool:
    """Człowiek ma tę kartę w komunikatorze (albo zaraz ją tam dostanie), więc aplikacja jej nie powtarza."""
    if sz.stan != CZEKA or (gdzie := _komunikator(sz)) is None:
        return False
    try:
        if zgoda.karta(sz.id) is not None:
            return not zgoda.karta_zamknieta(sz.id) and _podlaczony(*gdzie)
        return _w_drodze(sz) and _podlaczony(*gdzie)
    except Exception:  # noqa: BLE001  (nie wiadomo, czy dotarła: lepiej pokazać ją drugi raz niż zgubić)
        log.warning("nie sprawdzono, czy karta %s dotarła do komunikatora", sz.id, exc_info=True)
        return False


def _komunikator(sz: WidokSzkicu) -> tuple[str, str | None] | None:
    """(komunikator, workspace Slacka) karty. Prośba innej osoby nie ma własnej rozmowy: jej karta idzie do właściciela
    tym samym komunikatorem, z którego napisała ta osoba."""
    kanal = sz.kanal or next((k for x in (sz.kto, sz.zespol) if (k := (x or "").partition(":")[0]) in KANALY), None)
    if kanal not in KANALY:
        return None
    workspace = next((x.split(":")[1] for x in (sz.zespol, sz.kto) if (x or "").startswith("slack:")), None)
    return kanal, workspace if kanal == "slack" else None


def _w_drodze(sz: WidokSzkicu) -> bool:
    """Karta powstaje w trakcie pracy, a wychodzi dopiero z odpowiedzią."""
    utworzono = sz.utworzono if sz.utworzono.tzinfo else sz.utworzono.replace(tzinfo=UTC)
    if (datetime.now(UTC) - utworzono).total_seconds() < ZWLOKA_S:
        return True
    if not (sz.kanal and sz.rozmowa):
        return False
    z = ZlecenieWKolejce
    q = select(z.id).where(z.stan == "pracuje", z.kanal == sz.kanal, z.rozmowa == sz.rozmowa)
    if sz.watek:
        q = q.where(or_(z.watek == sz.watek, z.watek == ""))
    with sesja() as s:
        return s.scalars(q.limit(1)).first() is not None


def _podlaczony(kanal: str, zespol: str | None) -> bool:
    dziala, teraz = _dziala(kanal, zespol), time.monotonic()
    with _blokada:
        if dziala:
            _bez_polaczenia.pop((kanal, zespol), None)
            return True
        return teraz - _bez_polaczenia.setdefault((kanal, zespol), teraz) < ZWLOKA_S


def _dziala(kanal: str, zespol: str | None) -> bool:
    if kanal == "slack":
        return _slack_dziala(zespol)
    if kanal == "teams":
        from openkamil.kanaly import teams

        return teams.aktywny_kanal() is not None
    if kanal == "email":
        from openkamil.kanaly.email_kanal import email_kanal

        stan = email_kanal().stan()
        return bool(stan["wlaczony"] and stan["dziala"])
    from openkamil.kanaly import karty_tekstowe

    return karty_tekstowe.podlaczony(kanal)


def _slack_dziala(zespol: str | None) -> bool:
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer

    # Slack dodany przyciskiem może mieć token, a mimo to nie dostawać kliknięć (`problem`: brak łącza, inny komputer).
    c = centrala()
    dodany = c.klient() is not None and c.stan()["problem"] is None
    for m, dziala in ((c, dodany), (menedzer(), menedzer().klient() is not None)):
        if dziala and (zespol is None or (z := m.zespol()) is None or z == zespol):
            return True
    return False
