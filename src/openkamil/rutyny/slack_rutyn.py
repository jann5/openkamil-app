"""Karta „Twoje rutyny” w Slacku: każda rutyna z przyciskami Wstrzymaj albo Wznów i Usuń.

Przycisk to decyzja człowieka, więc działa bez modelu AI. Kod sprawdza, kto kliknął: rutynę zmienia tylko jej
właściciel (inni na kanale dostają uprzejmą odpowiedź widoczną tylko dla nich, a karta zostaje bez zmian)."""

from __future__ import annotations

import logging
from typing import Any

from openkamil import czekajace_karty, rutyny
from openkamil.kanaly.slowa_kart import Lista, w_jezyku

log = logging.getLogger(__name__)

AKCJA_WSTRZYMAJ = "kamil_rutyna_wstrzymaj"
AKCJA_WZNOW = "kamil_rutyna_wznow"
AKCJA_USUN = "kamil_rutyna_usun"
NA_KARCIE = 20  # Slack przyjmuje do 50 bloków; każda rutyna to dwa
TYTUL = "Twoje stałe zadania: {}"
NIE_TWOJA = "To nie Twoje stałe zadanie albo już go nie ma. Napisz „pokaż moje stałe zadania”, żeby zobaczyć aktualne."


def _przycisk(akcja: str, id_: int, etykieta: str, styl: str | None = None) -> dict:
    b: dict[str, Any] = {
        "type": "button",
        "action_id": akcja,
        "value": str(id_),
        "text": {"type": "plain_text", "text": etykieta},
    }
    if styl:
        b["style"] = styl
    return b


def opis(w: dict, en: bool = False) -> str:
    """Pora, miejsce i stan zadania w jednej linii; ta sama w Slacku i w Teams."""
    from openkamil.rutyny import przebieg
    from openkamil.rutyny.narzedzia_rutyn import _kiedy, _nastepnie

    j = w_jezyku(Lista(en))
    gdzie = j("prywatnie" if w["prywatna"] else "na kanał")
    terminy = w.get("terminy") or []  # każdy tłumaczony osobno: listy z przecinkami słownik nie zna
    pory = ", ".join(j(_kiedy(t, w["strefa"])) for t in terminy) if len(terminy) > 1 else j(_nastepnie(w))
    stan = j("następnie {}", pory) if w["aktywna"] else j("wstrzymane")
    if w["aktywna"] and w["kiedy"] == rutyny.NIECZYTELNA:
        stan = j("teraz nie rusza")
    bledy = f" · {j('ostatnio nie wyszło {} razy z rzędu', w['bledy'])}" if w["bledy"] else ""
    if not bledy and (cicho := przebieg.cicho(w)):
        bledy = f" · {j(cicho.removeprefix(', '))}"
    warunek = f", {j(w['warunek'])}" if w["warunek"] else ""
    return f"{j(w['kiedy'])}, {gdzie}{warunek} · {stan}{bledy} · {j('nr {}', w['id'])}"


def tekst_listy(moje: list[dict], en: bool = False) -> str:
    """Tekst powiadomienia (Slack pokazuje go tam, gdzie nie ma bloków)."""
    j = w_jezyku(Lista(en))
    return j(TYTUL, len(moje)) if moje else j("Nie masz już żadnych stałych zadań.")


def stopka(moje: list[dict], na_karcie: int, en: bool = False) -> list[str]:
    j, reszta = w_jezyku(Lista(en)), len(moje) - na_karcie
    wiecej = [j("I jeszcze {}. Napisz numer stałego zadania, żeby nim sterować.", reszta)] if reszta > 0 else []
    return [*wiecej, j("Możesz też pisać słowami, np. „przestań wysyłać raport” albo „zmień raport na 8:30”.")]


def bloki_listy(moje: list[dict], uwaga: str | None = None, en: bool = False) -> list[dict]:
    j = w_jezyku(Lista(en))
    if not moje:
        bloki: list[dict] = [
            {"type": "section", "text": {"type": "mrkdwn", "text": j("Nie masz już żadnych stałych zadań.")}}
        ]
    else:
        bloki = [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{j('Twoje stałe zadania')}*"}}]
    for w in moje[:NA_KARCIE]:
        bloki.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{w['nazwa']}*\n{opis(w, en)}"[:3000]}})
        przelacz = (
            _przycisk(AKCJA_WSTRZYMAJ, w["id"], j("Wstrzymaj"))
            if w["aktywna"]
            else _przycisk(AKCJA_WZNOW, w["id"], j("Wznów"), "primary")
        )
        usun = _przycisk(AKCJA_USUN, w["id"], j("Usuń"), "danger")
        usun["confirm"] = {
            "title": {"type": "plain_text", "text": j("Usunąć stałe zadanie?")},
            "text": {
                "type": "plain_text",
                "text": j("„{}” zniknie na dobre, razem ze zgodą na wysyłkę.", w["nazwa"])[:300],
            },
            "confirm": {"type": "plain_text", "text": j("Usuń")},
            "deny": {"type": "plain_text", "text": j("Zostaw")},
            "style": "danger",
        }
        bloki.append({"type": "actions", "block_id": f"kamil_rutyna_{w['id']}", "elements": [przelacz, usun]})
    pod_lista = " ".join([*([uwaga] if uwaga else []), *stopka(moje, NA_KARCIE, en)])
    bloki.append({"type": "context", "elements": [{"type": "mrkdwn", "text": pod_lista}]})
    return bloki


def karta(client: Any, rozmowa: str, watek: str | None, moje: list[dict], en: bool = False) -> str | None:
    r = client.chat_postMessage(
        channel=rozmowa,
        text=tekst_listy(moje, en),
        blocks=bloki_listy(moje, en=en),
        **({"thread_ts": watek} if watek else {}),
    )
    return r.get("ts")


_ZMIANY = {
    AKCJA_WSTRZYMAJ: (rutyny.wstrzymaj, "Wstrzymałem „{}”."),
    AKCJA_WZNOW: (rutyny.wznow, "Wznowiłem „{}”."),
    AKCJA_USUN: (rutyny.usun, "Usunąłem „{}”."),
}


def po_zmianie(zdanie: str, nazwa: str, zdjete: list) -> tuple[str, *tuple[object, ...]]:
    """Co przycisk mówi osobie: zdanie do tłumaczenia i jego pola. `zdjete`: karty, które zniknęły razem z zadaniem."""
    return (f"{zdanie} {czekajace_karty.ZDJETE}", nazwa, len(zdjete)) if zdjete else (zdanie, nazwa)


def klik(body: dict, client: Any, akcja: str) -> bool:
    """Zmiana z przycisku. True: rutyna zmieniona i karta odświeżona."""
    from openkamil.kanaly import slack_biurko
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _numer, _tylko_dla, jezyk_listy

    id_, (_, _, kto), (rozmowa, karta_, watek) = _numer(body), _kto(body), _gdzie_karta(body)
    if id_ is None or akcja not in _ZMIANY:
        return False
    przed, jezyk = rutyny.jedna(id_), jezyk_listy(body, TYTUL)
    zmien, zdanie = _ZMIANY[akcja]
    zdjete: list = []
    try:
        zmieniona = przed is not None and zmien(id_, kto, *([zdjete] if akcja == AKCJA_USUN else []))
    except ValueError as e:  # np. wznowienie przypomnienia, którego termin już minął
        _tylko_dla(client, rozmowa, kto, watek, f"Nie udało się: {e}.", jezyk)
        return False
    if not zmieniona:
        _tylko_dla(client, rozmowa, kto, watek, NIE_TWOJA, jezyk)
        return False
    if not rozmowa:  # zakładka główna: zamiast karty odświeża się Biurko
        slack_biurko.powiedz(client, kto, *po_zmianie(zdanie, przed["nazwa"], zdjete))
        return True
    moje = rutyny.lista(kto)
    try:
        client.chat_update(
            channel=rozmowa,
            ts=karta_,
            text=tekst_listy(moje, jezyk.en),
            blocks=bloki_listy(moje, w_jezyku(jezyk)(*po_zmianie(zdanie, przed["nazwa"], zdjete)), jezyk.en),
        )
    except Exception:  # noqa: BLE001  (zmiana już jest; nieodświeżona karta to drobiazg)
        log.warning("karta rutyn: nie odświeżyłem", exc_info=True)
    return True


def _obsluga(akcja: str):
    def obsluz(ack, body, client):  # noqa: ANN001  (Slack Bolt podaje argumenty po nazwach)
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        klik(body, client, akcja)

    return obsluz


def zarejestruj(app: Any) -> None:
    for akcja in _ZMIANY:
        app.action(akcja)(_obsluga(akcja))
