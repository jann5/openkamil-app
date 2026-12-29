"""Zadanie dla osoby w Slacku: wiadomość z przyciskami i kliknięcia. Co jest na liście, trzyma zadania_osob.py."""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from slack_sdk.errors import SlackApiError

from openkamil import zadania_osob
from openkamil.kanaly import slack_wpis
from openkamil.kanaly.slack_format import _ucieknij
from openkamil.kanaly.slack_zbieranie import _cudze, _drobne, _klient, _kod, _przycisk, _tekst
from openkamil.kanaly.slowa_kart import Lista, Slowa, w_jezyku
from openkamil.pamiec import BladPamieci
from openkamil.rutyny.pora import strefa_tz
from openkamil.zadania_osob import DO_ZROBIENIA, NIE_DA, W_TOKU, ZROBIONE, Zadanie
from openkamil.zbieranie_slowa import skrot

log = logging.getLogger(__name__)
BIORE, ZROBILAM, NIE_MOGE, OTWORZ = "kamil_zad_biore", "kamil_zad_zrobione", "kamil_zad_nie", "kamil_zad_otworz"
_NA_STAN = {BIORE: W_TOKU, ZROBILAM: ZROBIONE, NIE_MOGE: NIE_DA, OTWORZ: DO_ZROBIENIA}
MAX_TEKST = 1500
NIEAKTUALNE = "To zadanie jest już nieaktualne. Aktualną listę pokaże Kamil: zapytaj go o zadania."
NIE_TWOJE = "Stan tego zadania zmienia osoba, która je dostała, albo ta, która je przydzieliła."
NIE_SPRAWDZE = "Slack nie odpowiada, więc nic nie zmieniłem. Kliknij jeszcze raz za chwilę."
NIE_Z_KANALU = "To zadanie jest dla osób z tego kanału i z firmy. Nic nie zmieniłem."
USUNIETE = "To zadanie usunięto z listy."


def _dzis() -> date:
    return datetime.now(strefa_tz("Europe/Warsaw")).date()


def _stan(j: Slowa, z: Zadanie) -> str:
    return {
        DO_ZROBIENIA: j("do zrobienia"),
        W_TOKU: j("w toku"),
        ZROBIONE: j("zrobione"),
        NIE_DA: j("nie da się"),
    }[z.stan]


def _tresc(z: Zadanie) -> str:
    return _ucieknij(
        skrot(" ".join(_cudze(slack_wpis.czytelny(f"slack:{z.karta.zespol}:", z.tekst)).split()), MAX_TEKST)
    )


def karta(z: Zadanie) -> dict:
    """{text, blocks}: to samo dla nowej wiadomości i dla zmiany."""
    from openkamil.kanaly.slack_tablica import _dzien

    en = z.karta.en
    j = w_jezyku(Lista(en))
    dla = f"<@{z.osoba}>" if z.osoba else _ucieknij(z.imie)
    zadanie = _tresc(z)
    skreslone = f"~{zadanie}~" if z.stan == ZROBIONE and "~" not in zadanie else zadanie
    opis = [j("Dla: {}", dla) if dla else j("Dla: kto pierwszy weźmie")]
    if z.termin:
        opis.append(j("Termin: {}", _dzien(z.termin, _dzis(), en)))
    opis.append(j("Stan: {}", _stan(j, z)))
    if z.karta.zlecil and z.karta.zlecil != z.osoba:
        opis.append(j("Zleca: {}", f"<@{z.karta.zlecil}>"))
    znak = {ZROBIONE: "✓ ", NIE_DA: "✕ "}.get(z.stan, "")
    w = z.wartosc
    if z.stan in (ZROBIONE, NIE_DA):
        guziki = [_przycisk(OTWORZ, w, j("Otwórz ponownie"))]
    elif not dla:
        guziki = [_przycisk(BIORE, w, j("Biorę"), "primary")]
    else:
        biore = [_przycisk(BIORE, w, j("Biorę"))] if z.stan == DO_ZROBIENIA else []
        guziki = [*biore, _przycisk(ZROBILAM, w, j("Zrobione"), "primary"), _przycisk(NIE_MOGE, w, j("Nie mogę"))]
    return {
        "text": j("Zadanie dla {}: {}", dla, zadanie) if dla else j("Zadanie do wzięcia: {}", zadanie),
        "blocks": [
            _tekst(f"{znak}*{skreslone}*" if "*" not in zadanie else f"{znak}{skreslone}"),
            _drobne(" · ".join(opis)),
            {"type": "actions", "elements": guziki},
        ],
    }


def wyslij(z: Zadanie, watek: str) -> tuple[str, str]:
    """(rozmowa, wiadomość). Pusta rozmowa na karcie: prywatnie do osoby."""
    from openkamil.kanaly.slack import BEZ_PODGLADOW, rozmowa_prywatna

    client = _klient(z.karta.zespol)
    gdzie = z.karta.rozmowa or rozmowa_prywatna(client, z.osoba)
    w = client.chat_postMessage(channel=gdzie, **karta(z), **({"thread_ts": watek} if watek else {}), **BEZ_PODGLADOW)
    return str(w.get("channel") or gdzie), str(w["ts"])


def odswiez(lista: int, nr: int | None = None, *, koniecznie: bool = False) -> None:
    """Wiadomości, które pokazują co innego niż lista. Program sprawdza to po każdej zmianie listy."""
    for n, z in zadania_osob.z_listy(lista).items():
        if nr is not None and n != nr:
            continue
        k = z.karta if z is not None else zadania_osob.karty(lista).get(n)
        if k is None or not k.ts:
            continue
        j = w_jezyku(Lista(k.en))
        tresc = karta(z) if z is not None else {"text": j(USUNIETE), "blocks": [_tekst(j(USUNIETE))]}
        if (widac := zadania_osob.skrot_karty(tresc)) == k.widac and not koniecznie:
            continue
        try:
            _klient(k.zespol).chat_update(channel=k.rozmowa, ts=k.ts, **tresc)
        except SlackApiError as e:
            log.info("zadanie %s:%s: wiadomość bez zmian: %s", lista, n, _kod(e))
            if _kod(e) in ("message_not_found", "channel_not_found", "is_archived"):
                zadania_osob.zapomnij(lista, n)
            continue
        except Exception:  # noqa: BLE001  (stan jest na liście, wiadomość dogoni go przy następnej zmianie)
            log.warning("zadanie %s:%s: wiadomość bez zmian", lista, n, exc_info=True)
            continue
        if z is None:
            zadania_osob.zapomnij(lista, n)
        else:
            zadania_osob.narysowane(lista, n, k.token, widac)


def powiadom(z: Zadanie, kto: str) -> None:
    """Osoba, która przydzieliła zadanie, dowiaduje się o końcu prywatnie, chyba że sama to zaznaczyła."""
    from openkamil.kanaly.slack import BEZ_PODGLADOW, rozmowa_prywatna

    zlecil = z.karta.zlecil
    if z.stan not in (ZROBIONE, NIE_DA) or not zlecil or zlecil == kto:
        return
    j = w_jezyku(Lista(z.karta.en))
    co, kim = _ucieknij(skrot(" ".join(_cudze(z.tekst).split()), 200)), f"<@{kto}>"
    tekst = (
        j("Zrobione: „{}”. Zaznacza to {}.", co, kim)
        if z.stan == ZROBIONE
        else j("Nie da się: „{}”. Zaznacza to {}. Napisz, komu przydzielić to zadanie zamiast tego.", co, kim)
    )
    try:
        client = _klient(z.karta.zespol)
        client.chat_postMessage(channel=rozmowa_prywatna(client, zlecil), text=tekst, **BEZ_PODGLADOW)
    except Exception:  # noqa: BLE001  (stan i tak jest na liście i pod wiadomością)
        log.warning("zadanie %s:%s: nie powiadomiłem osoby, która je przydzieliła", z.lista, z.nr, exc_info=True)


# --- kliknięcia ---------------------------------------------------------------------------------------------------
def _z_przycisku(wartosc: str, rozmowa: str, ts: str) -> Zadanie | None:
    """Zadanie z tej wiadomości. Po powrocie do kopii danych pod tym samym numerem może być inne, stąd znak losowy."""
    czesci = wartosc.split(":")
    if len(czesci) != 3 or not all(x.isdigit() for x in czesci[:2]):  # noqa: PLR2004
        return None
    z = zadania_osob.jedno(int(czesci[0]), int(czesci[1]))
    pasuje = z is not None and (z.karta.token, z.karta.rozmowa, z.karta.ts) == (czesci[2], rozmowa, ts)
    return z if pasuje else None


def _nie_wolno(client: Any, z: Zadanie, akcja: str, zespol: str, osoba: str) -> str | None:
    from openkamil.kanaly.slack_szukaj import _czlonek
    from openkamil.kanaly.zewnetrzne import _slack_z_zespolu

    try:
        swoj = zespol == z.karta.zespol and _slack_z_zespolu(client, zespol, osoba)
        if not swoj or not (z.karta.rozmowa.startswith("D") or _czlonek(client, z.karta.rozmowa, osoba)):
            return NIE_Z_KANALU
    except Exception:  # noqa: BLE001  (nie wiemy, kto to, więc nic nie zmieniamy)
        log.warning("zadanie %s:%s: nie sprawdziłem osoby", z.lista, z.nr, exc_info=True)
        return NIE_SPRAWDZE
    if akcja == BIORE and not z.imie:
        return None
    # Na liście wpisano inną osobę niż na karcie: jej numeru nie znamy, więc stan zmienia zlecający albo Kamil.
    moga = {z.osoba} if akcja == BIORE else {z.osoba, z.karta.zlecil}
    return None if osoba in moga - {""} else NIE_TWOJE


def klik(body: dict, client: Any, akcja: str) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla, _wartosc

    zespol, osoba, kto = _kto(body)
    gdzie, ts, watek = _gdzie_karta(body)
    z = _z_przycisku(_wartosc(body), gdzie, ts)
    if z is None:
        _tylko_dla(client, gdzie, kto, watek, NIEAKTUALNE)
        return
    jezyk = Lista(z.karta.en)
    if (nie := _nie_wolno(client, z, akcja, zespol, osoba)) is not None:
        _tylko_dla(client, gdzie, kto, watek, nie, jezyk)
        return
    bierze = None
    if akcja == BIORE and not z.imie:
        from openkamil.zbieranie_narzedzia import _konto

        bierze = (osoba, (slack_wpis._imiona(_konto(client, osoba)) or [osoba])[0][:80])
    try:
        zmienione = zadania_osob.zmien(z, _NA_STAN[akcja], kto, bierze)
    except BladPamieci:
        odswiez(z.lista, z.nr, koniecznie=True)
        _tylko_dla(client, gdzie, kto, watek, NIEAKTUALNE, jezyk)
        return
    odswiez(z.lista, z.nr, koniecznie=not zmienione)
    if zmienione:
        from openkamil import tablica

        tablica.po_zmianie_listy(z.lista)
        if (teraz := zadania_osob.jedno(z.lista, z.nr)) is not None:
            powiadom(teraz, osoba)


def zarejestruj(app: Any) -> None:
    def _podepnij(akcja: str) -> None:
        @app.action(akcja)
        def _klik(ack, body, client):  # noqa: ANN001, ANN202  (Slack Bolt podaje argumenty po nazwach)
            ack()  # najpierw potwierdzenie (Slack czeka 3 s)
            klik(body, client, akcja)

    for akcja in _NA_STAN:
        _podepnij(akcja)
