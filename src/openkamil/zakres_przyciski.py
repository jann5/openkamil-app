"""Informacja „Od teraz sam będę…” z przyciskami „Zmień” i „Zatrzymaj” (każdy komunikator i rozmowa w aplikacji).

To nie jest pytanie: praca rusza od razu, a przyciski czekają, aż człowiek będzie ich chciał. Działają bez modelu AI:
„Zatrzymaj” kończy zgodę w tej samej chwili (także w połowie wysyłki) i wstrzymuje stałe zadanie, a „Zmień” oddaje
Kamilowi własne słowa osoby jako nowe polecenie w tym samym wątku. Klika tylko osoba, której to zadanie."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from openkamil import polecenia, zakres
from openkamil.jezyk_okna import dwa, polacz, wersja
from openkamil.kanaly.slowa_kart import Lista, w_jezyku
from openkamil.pamiec import WLASCICIEL
from openkamil.rozmowa.model import Miejsce

if TYPE_CHECKING:
    from openkamil.kanaly import karty_tekstowe as kt
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)
AKCJA_ZMIEN, AKCJA_ZATRZYMAJ, OKNO = "kamil_zadanie_zmien", "kamil_zadanie_zatrzymaj", "kamil_zadanie_okno"
POLE = "zmiana"
NIE_TWOJE = "Tym zadaniem steruje osoba, która je zleciła."
STOI = "To zadanie jest już zatrzymane. Żeby ruszyło, napisz mi to w tej rozmowie."
USUNIETE = "To stałe zadanie jest usunięte. Nic z niego już nie ruszy."
SKONCZONE = "To zadanie jest już skończone. Nic więcej z niego nie ruszy."
CO_ZMIENIC, PRZYKLAD = "Co zmienić?", "np. najwyżej 50 dziennie, bez firmy Kowalski, tylko do końca stycznia"


def jezyk(id_: object) -> Lista:
    """Język karty: ten, w którym pisała osoba zlecająca. Dane przycisków są takie same w obu językach."""
    return Lista(str(id_).isdigit() and zakres.po_angielsku(int(str(id_))))


# --- decyzja człowieka, bez komunikatora ------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Stan:
    """Co stoi za wiadomością o zgodzie, pod którą ktoś kliknął. Cofnięta zgoda nie znaczy, że zadanie stoi."""

    zgody: list[zakres.Zakres]  # spod wiadomości i te, które przejęły jej zadanie; najnowsze pierwsze, także cofnięte
    numer: int | None  # stałe zadanie, które na nich działało
    zadanie: dict | None  # przy `numer` puste: zadanie usunięte

    @property
    def wazne(self) -> list[zakres.Zakres]:
        return [z for z in self.zgody if z.zgoda.aktywna]

    @property
    def czemu_nic(self) -> str:
        """Gdy nie ma już czego zatrzymać ani zmienić."""
        if self.numer is not None and self.zadanie is None:
            return USUNIETE
        if self.zadanie is not None:
            return SKONCZONE if self.zadanie["zrobione"] else STOI
        po_terminie = not self.wazne and self.zgody[0].zgoda.cofnieto is None
        return SKONCZONE if po_terminie else STOI


def _stan(id_: int, kto: str) -> _Stan | None:
    """None: to nie jest zadanie tej osoby."""
    from openkamil import rutyny

    moje = zakres.od_zgody(id_, kto)
    if not moje:
        return None
    numer = next((int(z.zgoda.rutyna) for z in moje if (z.zgoda.rutyna or "").isdigit()), None)
    return _Stan(moje, numer, rutyny.jedna(numer) if numer is not None else None)


def _moje(id_: int, kto: str) -> tuple[zakres.Zakres | None, str]:
    """Zgoda, którą można zmienić (ważna, a przy działającym stałym zadaniu także ostatnia cofnięta), i powód, gdy nie
    ma czego."""
    stan = _stan(id_, kto)
    if stan is None:
        return None, NIE_TWOJE
    if stan.wazne:
        return stan.wazne[0], ""
    if stan.zadanie is not None and stan.zadanie["aktywna"]:
        return next(z for z in stan.zgody if z.zgoda.rutyna), ""
    return None, stan.czemu_nic


def zatrzymaj(id_: int, kto: str) -> tuple[bool, str]:
    """(czy coś zatrzymane, zdanie dla osoby). Kończy zgodę i wstrzymuje stałe zadanie, każde niezależnie od tego,
    w jakim stanie jest to drugie."""
    from openkamil import rutyny, zgody

    stan = _stan(id_, kto)
    if stan is None:
        return False, NIE_TWOJE
    cofniete = [z for z in stan.wazne if zgody.cofnij(z.id, kto)]
    z, r = (cofniete or stan.zgody)[0], stan.zadanie
    stanelo = r is not None and (r["aktywna"] or rutyny.czeka_uruchomienie(r["id"]))
    # Także przy wstrzymanym: odwołuje uruchomienie, które jeszcze czeka w kolejce.
    # Stałe zadanie z aplikacji należy do tej samej osoby, tylko pod inną nazwą niż jej zgoda (zakres.osoba).
    if r is not None and not rutyny.wstrzymaj(r["id"], None if kto == WLASCICIEL else kto):
        r, stanelo = None, False
    if cofniete:
        ile = zakres.ile_razem(z)
        t = dwa("Zatrzymane. Zrobione do tej pory: {}.", ile) if ile else dwa("Zatrzymane. Nic jeszcze nie poszło.")
        if r is not None:
            skonczone = r["zrobione"] and not stanelo
            zdanie_ = "Stałe zadanie „{}” było już skończone." if skonczone else "Stałe zadanie „{}” też stoi."
            t = polacz(t, " ", dwa(zdanie_, r["nazwa"]))
    elif stanelo:
        t = dwa("Zatrzymane. Stałe zadanie „{}” już nie ruszy.", r["nazwa"])
    else:
        return False, stan.czemu_nic
    t = polacz(t, " ", dwa("Żeby ruszyło, napisz mi to w tej rozmowie."))
    return True, str(wersja(t, bool(z.en)))


def _informacja(z: zakres.Zakres) -> str:
    start = "Osoba kliknęła „Zmień” przy zgodzie na całe zadanie nr"
    if not z.zgoda.aktywna:
        nr = z.zgoda.rutyna
        return (
            f"{start} {z.id} i napisała powyższe słowa. Ta zgoda już nie obowiązuje, ale stałe zadanie nr {nr} dalej "
            "działa. Zmień je w stałych zadaniach zgodnie z tymi słowami. Nową zgodę (zadanie_zgoda, "
            f"stale_zadanie={nr}) zapisz tylko, jeśli te słowa same o to proszą: bez niej wysyłanie staje na karcie."
        )
    return (
        f"{start} {z.id} i napisała powyższe słowa. Obecny zakres: {z.zgoda.opis}. Jego pola w zadanie_zgoda: "
        f"{zakres.pola(z)}. Zapisz go od nowa tym narzędziem w całości: zmień tylko to, o czym pisze, resztę przepisz. "
        "Cytatem może być też jej wcześniejsze polecenie z tej rozmowy. Jeśli zmienia się pora albo treść stałego "
        "zadania, zmień je też w stałych zadaniach. Kto już dostał, tego pominę sam. Nie pytaj o potwierdzenie."
    )


def _obecnie(z: zakres.Zakres) -> str:
    """Co stoi przy „Teraz:” w okienku zmiany: zakres zgody, a gdy ta już nie obowiązuje, nazwa stałego zadania."""
    from openkamil import rutyny

    if not z.zgoda.aktywna and (r := rutyny.jedna(int(z.zgoda.rutyna))) is not None:
        return f"“{r['nazwa']}”" if z.en else f"„{r['nazwa']}”"
    return z.en or z.zgoda.opis


def stan_w_aplikacji(id_: int) -> tuple[zakres.Zakres, str] | None:
    """(zgoda, co na niej widać), póki jest co zatrzymać: ważna zgoda albo działające po niej stałe zadanie."""
    z, _ = _moje(id_, WLASCICIEL)
    if z is None:
        return None
    return z, z.zgoda.opis if z.zgoda.aktywna else _obecnie(z)


def zmien_w_aplikacji(id_: int, uwaga: str) -> tuple[str, str]:
    """(polecenie, które aplikacja wyśle w tej samej rozmowie; powód, gdy się nie da). Słowami osoby jest tylko `uwaga`."""
    z, powod = _moje(id_, WLASCICIEL)
    if z is None:
        return "", powod
    slowa = uwaga.strip()
    return polecenia.zapamietaj(f"{slowa}\n\n[OpenKamil: {_informacja(z)}]", slowa), ""


def zmien(id_: int, kto: str, uwaga: str, miejsce: Miejsce, prywatna: bool, rozmowa: Rozmowa) -> str:
    """Słowa osoby idą jako nowe polecenie w wątku; co to za zadanie, Kamil dostaje jako informację. Zwraca powód, gdy
    się nie da."""
    z, powod = _moje(id_, kto)
    if z is None:
        return powod
    rozmowa.wznow(
        miejsce,
        kto.split(":", 2)[2],
        dwa("Zmieniam zadanie: „{}”", uwaga[:500]),
        uwaga,
        prywatna,
        slowa=uwaga,  # wpisane w okienku: z nich Kamil może zapisać nową zgodę
        informacja=_informacja(z),
    )
    return ""


# --- Slack ------------------------------------------------------------------------------------------------------------
def _przycisk(akcja: str, id_: int, napis: str, styl: str | None = None) -> dict:
    b = {"type": "button", "action_id": akcja, "value": str(id_), "text": {"type": "plain_text", "text": napis}}
    return {**b, "style": styl} if styl else b


def bloki(id_: int, zdanie: str, en: bool = False) -> list[dict]:
    from openkamil.kanaly.slack import _mrkdwn

    j = w_jezyku(Lista(en))
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": _mrkdwn(zdanie)[:3000]}},
        {
            "type": "actions",
            "block_id": f"kamil_zadanie_{id_}",
            "elements": [
                _przycisk(AKCJA_ZMIEN, id_, j("Zmień")),
                _przycisk(AKCJA_ZATRZYMAJ, id_, j("Zatrzymaj"), "danger"),
            ],
        },
    ]


def slack_karta(client: Any, miejsce: Miejsce, id_: int, zdanie: str, en: bool = False) -> str | None:
    r = client.chat_postMessage(
        channel=miejsce.rozmowa, thread_ts=miejsce.watek, text=zdanie, blocks=bloki(id_, zdanie, en)
    )
    return r.get("ts")


def _okno(z: zakres.Zakres, rozmowa: str, watek: str | None) -> dict:
    from openkamil.kanaly.slack import _mrkdwn

    j = w_jezyku(Lista(bool(z.en)))
    pole = {
        "type": "plain_text_input",
        "action_id": POLE,
        "multiline": True,
        "max_length": 2000,
        "placeholder": {"type": "plain_text", "text": j(PRZYKLAD)},
    }
    return {
        "type": "modal",
        "callback_id": OKNO,
        "private_metadata": json.dumps({"id": z.id, "rozmowa": rozmowa, "watek": watek}),
        "title": {"type": "plain_text", "text": j("Zmień zadanie")},
        "submit": {"type": "plain_text", "text": j("Zmień")},
        "close": {"type": "plain_text", "text": j("Anuluj")},
        "blocks": [
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": f"{j('Teraz:')} {_mrkdwn(_obecnie(z))}"[:1000]}],
            },
            {
                "type": "input",
                "block_id": POLE,
                "label": {"type": "plain_text", "text": j(CO_ZMIENIC)},
                "element": pole,
            },
        ],
    }


def slack_zatrzymaj(body: dict, client: Any) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _numer, _tylko_dla

    id_, (_, _, kto), (rozmowa, karta, watek) = _numer(body), _kto(body), _gdzie_karta(body)
    if id_ is None:
        return
    ok, tekst = zatrzymaj(id_, kto)
    if not ok:
        _tylko_dla(client, rozmowa, kto, watek, tekst, jezyk(id_))
        return
    bylo = ((body.get("message") or {}).get("text") or "").strip()
    nowe = [{"type": "section", "text": {"type": "mrkdwn", "text": f":octagonal_sign: *{tekst}*"}}]
    if bylo:
        nowe.append({"type": "context", "elements": [{"type": "mrkdwn", "text": bylo[:2000]}]})
    try:
        client.chat_update(channel=rozmowa, ts=karta, text=tekst, blocks=nowe)
    except Exception:  # noqa: BLE001  (zadanie już stoi; człowiek musi to jednak zobaczyć)
        log.warning("karta zadania: nie odświeżyłem", exc_info=True)
        _tylko_dla(client, rozmowa, kto, watek, tekst, jezyk(id_))


def slack_okno(body: dict, client: Any) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _numer, _tylko_dla

    id_, (_, _, kto), (rozmowa, _, watek) = _numer(body), _kto(body), _gdzie_karta(body)
    if id_ is None:
        return
    z, powod = _moje(id_, kto)
    if z is None:
        _tylko_dla(client, rozmowa, kto, watek, powod, jezyk(id_))
        return
    try:
        client.views_open(trigger_id=body.get("trigger_id"), view=_okno(z, rozmowa, watek))
    except Exception:  # noqa: BLE001
        log.warning("okno zmiany zadania", exc_info=True)
        blad = "Nie udało się otworzyć okna. Napisz w tym wątku, co zmienić."
        _tylko_dla(client, rozmowa, kto, watek, blad, jezyk(id_))


def slack_zmiana(body: dict, view: dict, client: Any, rozmowa: Rozmowa) -> None:
    from openkamil.kanaly.slack import KANAL, _kto, _tylko_dla

    try:
        meta = json.loads(view.get("private_metadata") or "{}")
        id_, gdzie, watek = int(meta["id"]), str(meta["rozmowa"]), meta.get("watek")
    except (ValueError, KeyError, TypeError):
        return
    pole = (((view.get("state") or {}).get("values") or {}).get(POLE) or {}).get(POLE) or {}
    uwaga = (pole.get("value") or "").strip()
    zespol, osoba, kto = _kto(body)
    if not uwaga or not watek:
        return
    if powod := zmien(id_, kto, uwaga, Miejsce(KANAL, zespol, gdzie, watek), gdzie.startswith("D"), rozmowa):
        _tylko_dla(client, gdzie, kto, watek, powod, jezyk(id_))


def zarejestruj_slack(app: Any, rozmowa: Rozmowa) -> None:
    @app.action(AKCJA_ZATRZYMAJ)
    def stoj(ack, body, client):  # noqa: ANN001  (Slack Bolt podaje argumenty po nazwach)
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        slack_zatrzymaj(body, client)

    @app.action(AKCJA_ZMIEN)
    def okno(ack, body, client):  # noqa: ANN001
        ack()
        slack_okno(body, client)

    @app.view(OKNO)
    def zmiana(ack, body, view, client):  # noqa: ANN001
        ack()  # zamyka okno
        slack_zmiana(body, view, client, rozmowa)


# --- Telegram i Discord -----------------------------------------------------------------------------------------------
def karta_tekstowa(id_: int, zdanie: str, en: bool = False) -> kt.Karta:
    from openkamil.kanaly import karty_tekstowe as kt

    j = w_jezyku(Lista(en))
    return kt.Karta(zdanie, ((kt.Guzik(j("Zmień"), f"n:{id_}"), kt.Guzik(j("Zatrzymaj"), f"w:{id_}", styl=kt.NIE)),))


def klik_tekstowy(zmiana: bool, id_: int, kto: str) -> kt.Klik:
    """„Zatrzymaj” działa od razu, a „Zmień” najpierw pyta w komunikatorze, co zmienić (`Klik.zmien`)."""
    from openkamil.kanaly import karty_tekstowe as kt

    if zmiana:
        z, powod = _moje(id_, kto)
        return kt.Klik(powod) if z is None else kt.Klik(zmien=(z.id, _obecnie(z)))
    ok, tekst = zatrzymaj(id_, kto)
    return kt.Klik(karta=kt.Karta(f"🛑 **{tekst}**")) if ok else kt.Klik(tekst)


# --- Teams ------------------------------------------------------------------------------------------------------------
def teams_karta(id_: int, zdanie: str, en: bool = False) -> dict:
    from openkamil.kanaly import teams

    j = w_jezyku(Lista(en))
    pole = {
        "type": "Input.Text",
        "id": teams.POLE_UWAGI,
        "label": j(CO_ZMIENIC),
        "isMultiline": True,
        "maxLength": 2000,
        "placeholder": j(PRZYKLAD),
    }
    wyslij = teams._wykonaj(j("Wyślij zmianę"), teams.ZADANIE, {"id": id_, "akcja": "zmien"})
    zmien_ = {
        "type": "Action.ShowCard",
        "title": j("Zmień"),
        "card": {"type": "AdaptiveCard", "body": [pole], "actions": [wyslij]},
    }
    stop = teams._wykonaj(j("Zatrzymaj"), teams.ZADANIE, {"id": id_, "akcja": "zatrzymaj"}, "destructive")
    return teams._karta([teams._surowy(zdanie)], [zmien_, stop])


def teams_klik(dane: dict, kto: str, miejsce: Miejsce, prywatna: bool, rozmowa: Rozmowa) -> dict:
    from openkamil.kanaly import teams

    try:
        id_ = int(dane.get("id"))
    except (TypeError, ValueError):
        return teams.odpowiedz_tekstem(NIE_TWOJE)
    if dane.get("akcja") == "zatrzymaj":
        ok, tekst = zatrzymaj(id_, kto)
        return teams.odpowiedz_karta(teams._karta([teams._surowy(tekst)])) if ok else teams.odpowiedz_tekstem(tekst)
    uwaga = str(dane.get(teams.POLE_UWAGI) or "").strip()
    if not uwaga:
        return teams.odpowiedz_tekstem("Napisz, co zmienić, i kliknij „Wyślij zmianę”.")
    return teams.odpowiedz_tekstem(zmien(id_, kto, uwaga, miejsce, prywatna, rozmowa) or "Już zmieniam.")
