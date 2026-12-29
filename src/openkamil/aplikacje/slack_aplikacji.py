"""Karta „Aplikacje Kamila” w Slacku: każda podłączona aplikacja z przyciskami Sprawdź i Odłącz.

Przycisk to decyzja człowieka, więc działa bez modelu AI. Kod sprawdza, kto kliknął: odłączyć może tylko osoba, która
aplikację podłączyła; test także inni, gdy aplikację widzi zespół. Pozostali dostają odpowiedź widoczną tylko dla nich.
Klucze i logowanie dodaje się tylko w aplikacji OpenKamil na komputerze, nigdy w Slacku."""

from __future__ import annotations

import logging
from typing import Any

from openkamil.aplikacje import rdzen
from openkamil.kanaly.slowa_kart import Lista, w_jezyku
from openkamil.pamiec import WLASCICIEL
from openkamil.wiedza.mcp import BladWiedzy

log = logging.getLogger(__name__)

AKCJA_TESTUJ = "kamil_aplikacja_testuj"
AKCJA_ODLACZ = "kamil_aplikacja_odlacz"
NA_KARCIE = 20  # Slack przyjmuje do 50 bloków; każda aplikacja to dwa
TYTUL = "Podłączone aplikacje: {}"
NIE_TWOJA = "To nie Twoja aplikacja albo już jej nie ma. Napisz „pokaż podłączone aplikacje”, żeby zobaczyć aktualne."


def _przycisk(akcja: str, id_: str, etykieta: str, styl: str | None = None) -> dict:
    b: dict[str, Any] = {
        "type": "button",
        "action_id": akcja,
        "value": id_,
        "text": {"type": "plain_text", "text": etykieta},
    }
    if styl:
        b["style"] = styl
    return b


def stan_po_ludzku(w: dict, en: bool = False) -> str:
    j = w_jezyku(Lista(en))
    if w.get("wylaczona"):
        return j("wyłączona: Kamil z niej nie korzysta")
    if w["polaczona"]:
        stan = j("działa")
    elif w["wygaslo"]:
        stan = j("logowanie wygasło: zaloguj ponownie w aplikacji OpenKamil")
    elif w["logowanie"] == "klucz":
        stan = j("czeka na klucz: OpenKamil → Ustawienia → Aplikacje i poczta → Wpisz klucz")
    else:
        stan = j("czeka na zalogowanie w aplikacji OpenKamil")
    test = w.get("test") or {}
    if w["polaczona"] and test and not test.get("ok"):
        stan = f"{j('nie działa')}\n{j(str(test.get('tekst')))}"
    return stan


def widzi_zespol(w: dict, en: bool = False) -> str:
    return f" · {w_jezyku(Lista(en))('widzi zespół')}" if w["zespol"] else ""


def tekst_listy(aplikacje: list[dict], en: bool = False) -> str:
    j = w_jezyku(Lista(en))
    return j(TYTUL, len(aplikacje)) if aplikacje else j("Nie ma podłączonych aplikacji.")


def stopka(aplikacje: list[dict], na_karcie: int, en: bool = False) -> list[str]:
    j, reszta = w_jezyku(Lista(en)), len(aplikacje) - na_karcie
    wiecej = [j("I jeszcze {}.", reszta)] if reszta > 0 else []
    nowa = "Nową aplikację podłączysz w OpenKamil: Ustawienia → Aplikacje i poczta, albo poproś Kamila o to tutaj."
    return [*wiecej, j(nowa)]


def bloki_listy(aplikacje: list[dict], uwaga: str | None = None, en: bool = False) -> list[dict]:
    j = w_jezyku(Lista(en))
    naglowek = f"*{j('Aplikacje Kamila')}*" if aplikacje else j("Nie ma podłączonych aplikacji.")
    bloki: list[dict] = [{"type": "section", "text": {"type": "mrkdwn", "text": naglowek}}]
    for w in aplikacje[:NA_KARCIE]:
        wiersz = f"*{w['nazwa']}*{widzi_zespol(w, en)}\n{stan_po_ludzku(w, en)}"
        bloki.append({"type": "section", "text": {"type": "mrkdwn", "text": wiersz[:3000]}})
        odlacz = _przycisk(AKCJA_ODLACZ, w["id"], j("Odłącz"), "danger")
        odlacz["confirm"] = {
            "title": {"type": "plain_text", "text": j("Odłączyć aplikację?")},
            "text": {
                "type": "plain_text",
                "text": j("Kamil przestanie korzystać z {}; logowanie i klucz zostaną usunięte.", w["nazwa"])[:300],
            },
            "confirm": {"type": "plain_text", "text": j("Odłącz")},
            "deny": {"type": "plain_text", "text": j("Zostaw")},
            "style": "danger",
        }
        bloki.append(
            {
                "type": "actions",
                "block_id": f"kamil_aplikacja_{w['id']}"[:255],
                "elements": [_przycisk(AKCJA_TESTUJ, w["id"], j("Sprawdź")), odlacz],
            }
        )
    pod_lista = " ".join([*([uwaga] if uwaga else []), *stopka(aplikacje, NA_KARCIE, en)])
    bloki.append({"type": "context", "elements": [{"type": "mrkdwn", "text": pod_lista[:3000]}]})
    return bloki


def karta(client: Any, rozmowa: str, watek: str | None, aplikacje: list[dict], en: bool = False) -> str | None:
    r = client.chat_postMessage(
        channel=rozmowa,
        text=tekst_listy(aplikacje, en),
        blocks=bloki_listy(aplikacje, en=en),
        **({"thread_ts": watek} if watek else {}),
    )
    return r.get("ts")


def _wlasciciel_slacka() -> str | None:
    from openkamil.rutyny_api import _wlasciciel_w_slacku

    w = _wlasciciel_w_slacku()
    return f"slack:{w[0]}:{w[1]}" if w else None


def osoba_klikajacego(kto: str) -> str:
    """Tożsamość w zapisie aplikacji: właściciel Kamila w komunikatorze to ta sama osoba co w oknie aplikacji."""
    kanal, _, reszta = (kto or "").partition(":")
    if kanal == "slack":
        return WLASCICIEL if kto == _wlasciciel_slacka() else kto
    zespol_, _, osoba = reszta.partition(":")
    if not zespol_ or not osoba:
        return kto
    from openkamil.zespol import zespol

    return WLASCICIEL if zespol().wlasciciel(kanal, zespol_) == osoba else kto


def moze_odlaczyc(r: dict, kto: str) -> bool:
    return r.get("kto") == kto or r.get("osoba") == osoba_klikajacego(kto)


def widoczne(kto: str) -> list[dict]:
    osoba = osoba_klikajacego(kto)
    rek = [r for r in rdzen.rekordy().values() if r.get("osoba") == osoba or (r.get("zespol") and rdzen.gotowa(r))]
    return sorted((rdzen.widok(r) for r in rek), key=lambda w: w["nazwa"].casefold())


def zmien(odlacz: bool, r: dict, kto: str, en: bool = False) -> str | None:
    """Zdanie do stopki karty w jej języku albo None, gdy ta osoba nie może tego zrobić."""
    nazwa, j = r.get("nazwa") or r["id"], w_jezyku(Lista(en))
    if odlacz:
        if not moze_odlaczyc(r, kto):
            return None
        rdzen.odlacz(r["id"])
        return j("Odłączyłem {}.", nazwa)
    if not (moze_odlaczyc(r, kto) or r.get("zespol")):
        return None
    d = rdzen.testuj(r["id"])
    if d.stan == "ok":
        return j("{}: połączenie działa.", nazwa)
    return j("{}: połączenie nie działa. {}", nazwa, j(d.tekst))


def klik(body: dict, client: Any, akcja: str) -> bool:
    """Przycisk z karty. True: zrobione i karta odświeżona."""
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla, jezyk_listy

    (_, _, kto), (rozmowa, karta_, watek) = _kto(body), _gdzie_karta(body)
    jezyk = jezyk_listy(body, TYTUL)
    id_ = str(((body.get("actions") or [{}])[0]).get("value") or "")
    r = rdzen.rekord(id_) if id_ else None
    try:
        zdanie = (
            zmien(akcja == AKCJA_ODLACZ, r, kto, jezyk.en)
            if r is not None and akcja in (AKCJA_TESTUJ, AKCJA_ODLACZ)
            else None
        )
    except BladWiedzy as e:
        j = w_jezyku(jezyk)
        zdanie = j("Nie udało się: {}", j(str(e)))
    if zdanie is None:
        _tylko_dla(client, rozmowa, kto, watek, NIE_TWOJA, jezyk)
        return False
    lista, en = widoczne(kto), jezyk.en
    try:
        client.chat_update(
            channel=rozmowa, ts=karta_, text=tekst_listy(lista, en), blocks=bloki_listy(lista, zdanie, en)
        )
    except Exception:  # noqa: BLE001  (działanie już się wykonało; nieodświeżona karta to drobiazg)
        log.warning("karta aplikacji: nie odświeżyłem", exc_info=True)
    return True


def _obsluga(akcja: str):
    def obsluz(ack, body, client):  # noqa: ANN001  (Slack Bolt podaje argumenty po nazwach)
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        klik(body, client, akcja)

    return obsluz


def zarejestruj(app: Any) -> None:
    for akcja in (AKCJA_TESTUJ, AKCJA_ODLACZ):
        app.action(akcja)(_obsluga(akcja))
