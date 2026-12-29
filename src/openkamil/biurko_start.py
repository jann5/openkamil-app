"""Biurko: gotowe zadania na jedno kliknięcie i język osoby. Wspólne dla komunikatorów (Slack, Teams), bez rysowania."""

from __future__ import annotations

import logging
import threading
import time

from sqlalchemy import select

from openkamil import biurko, jezyk, jezyk_wybrany, spotkania_okno, zadania_start
from openkamil.db import sesja
from openkamil.db.modele import ZdarzenieRozmowy

log = logging.getLogger(__name__)

JUZ_ZLECONE_S = 30.0
Z_ROZMOWAMI = ("slack", "teams")  # stąd nieobecnosc_sprawdz czyta rozmowy zespołu

_blokada = threading.Lock()
_zlecone: dict[tuple[str, str], float] = {}


def zapomnij() -> None:
    """Jak po restarcie programu (testy)."""
    with _blokada:
        _zlecone.clear()


def zadania(k: biurko.Kto, en: bool) -> list[zadania_start.Zadanie]:
    """Zadania pasujące do tego, co ta osoba ma podłączone. Osoba spoza konta AI: tylko takie, które nie sięgają do
    poczty, kalendarza ani aplikacji właściciela."""
    if not k.jest_wlascicielem:
        return zadania_start.dostepne(False, [], en, zespol=k.kanal in Z_ROZMOWAMI)
    poczta, aplikacje, umiejetnosc = False, [], None
    try:
        from openkamil.aplikacje import slack_aplikacji
        from openkamil.poczta import konta

        poczta, aplikacje = bool(konta.lista()), slack_aplikacji.widoczne(k.zapis)
    except Exception:  # noqa: BLE001  (bez tej listy zostają zadania, które działają bez niczego)
        log.warning("biurko: nie sprawdziłem podłączonych aplikacji", exc_info=True)
    try:
        umiejetnosc = _wlasna_umiejetnosc(k)
    except Exception:  # noqa: BLE001
        log.warning("biurko: nie sprawdziłem umiejętności", exc_info=True)
    zespol, kalendarz = k.kanal in Z_ROZMOWAMI, spotkania_okno.dostepne()
    return zadania_start.dostepne(poczta, aplikacje, en, umiejetnosc, zespol, kalendarz)


def _wlasna_umiejetnosc(k: biurko.Kto) -> tuple[str, str] | None:
    from openkamil import umiejetnosci
    from openkamil.pamiec import WLASCICIEL, Gdzie

    g = Gdzie(osoba=WLASCICIEL, zespol=f"{k.kanal}:{k.zespol}", prywatna=True)
    p = next((p for p in umiejetnosci.wszystkie(g) if not p.gotowa), None)
    return (p.nazwa, biurko.skrot(p.opis or p.nazwa)) if p else None


def zaproszenie(k: biurko.Kto) -> str | None:
    """Adres „Połącz swoje AI” dla osoby, która pracuje na cudzym koncie. Na serwerze zespołu nic by nie dał."""
    from openkamil.config import ustawienia
    from openkamil.zespol import zespol

    if k.jest_wlascicielem or (k.wlasciciel is None and ustawienia().polecenie_ai):
        return None
    return zespol().adres_zaproszenia(k.zespol if k.kanal == "slack" else None)


def moze_zapraszac(k: biurko.Kto) -> bool:
    """Zespół zaprasza osoba, na której koncie AI pracuje Kamil. Na serwerze zespołu zaproszenie nic by nie dało."""
    from openkamil.config import ustawienia

    return k.wlasciciel is not None and k.osoba == k.wlasciciel and not ustawienia().polecenie_ai


def pierwszy_raz(kto: str, id_: str) -> bool:
    """Podwójne kliknięcie „Zleć” to jedno zadanie. True: to pierwsze kliknięcie."""
    klucz, teraz = (kto, id_), time.monotonic()
    with _blokada:
        for stary in [x for x, kiedy in _zlecone.items() if teraz - kiedy > JUZ_ZLECONE_S]:
            del _zlecone[stary]
        drugi = klucz in _zlecone
        _zlecone.setdefault(klucz, teraz)
    return not drugi


def cofnij(kto: str, id_: str) -> None:
    """Zlecenie nie wyszło: można kliknąć jeszcze raz."""
    with _blokada:
        _zlecone.pop((kto, id_), None)


def po_angielsku(kanal: str, zespol: str, osoba: str) -> bool | None:
    """Język wybrany przez osobę, a bez wyboru z jej ostatnich wiadomości do Kamila. None: nie zdradzają go."""
    if (wybrany := jezyk_wybrany.wybrany(f"{kanal}:{zespol}:{osoba}")) is not None:
        return wybrany
    Z = ZdarzenieRozmowy
    with sesja() as s:
        slowa = s.scalars(
            select(Z.tekst)
            .where(Z.kanal == kanal, Z.zespol == zespol, Z.autor == osoba, Z.tekst.is_not(None))
            .order_by(Z.id.desc())
            .limit(10)
        ).all()
    return next((x for t in slowa if (x := jezyk._jezyk(t)) is not None), None)
