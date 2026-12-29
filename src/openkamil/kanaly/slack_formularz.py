"""Formularz w Slacku: na karcie lista danych i „Wypełnij”, a pola w okienku Slacka.

Tu jest tylko rysowanie i odczyt okienka. Co wolno wpisać, kto może wysłać i co dalej, wie `formularz.py`."""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from slack_sdk.errors import SlackApiError

from openkamil import formularz, pytania, tajne_pole
from openkamil.jezyk_okna import wersja
from openkamil.kanaly import slack_wpis, slowa_kart
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from slack_bolt import App
    from slack_sdk import WebClient

log = logging.getLogger(__name__)

AKCJA_WYPELNIJ = "kamil_formularz_wypelnij"
AKCJA_ZDECYDUJ = "kamil_formularz_zdecyduj"
OKNO = "kamil_formularz_okno"
POLE = "kamil_pole"  # action_id każdego pola; blok „pole_<nr>”
MAX_NAPIS = 75  # tyle mieści opcja listy
NIE_OTWARTE = "Nie udało się otworzyć formularza. Kliknij jeszcze raz albo napisz mi te dane w tym wątku."
NIE_POBRANE = (
    "Nie udało mi się pobrać pliku z formularza, więc nic nie zapisałem. Kliknij „Wypełnij” jeszcze raz albo dołącz plik "
    "w tym wątku."
)
MAX_PLIKOW = 5
CHWILA = "%Y-%m-%d %H:%M"
NIE_ZGADUJE = "Tego Kamil nie wpisze za Ciebie. Bez tej danej poczeka."


def _tekst(t: str) -> dict:
    return {"type": "plain_text", "text": t}


def bloki(a: pytania.Ankieta) -> list[dict]:
    from openkamil.kanaly.slack import _mrkdwn

    j = slowa_kart.w_jezyku(a)
    pola = "\n".join(
        f"• {_mrkdwn(etykieta)[:300]}" + (f": *{_mrkdwn(' '.join(propozycja.split()))[:150]}*" if propozycja else "")
        for etykieta, propozycja in slowa_kart.pola_formularza(a)
    )
    return [
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f":speech_balloon: {slowa_kart.licznik_pytan(a)}"}],
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{_mrkdwn(a.tytul)}*\n{pola}"[:2950]}},
        {
            "type": "actions",
            "block_id": f"kamil_formularz_{a.id}",
            "elements": [
                {
                    "type": "button",
                    "action_id": AKCJA_WYPELNIJ,
                    "text": _tekst(j("Wypełnij")),
                    "value": a.id,
                    "style": "primary",
                },
                {
                    "type": "button",
                    "action_id": AKCJA_ZDECYDUJ,
                    "text": _tekst(slowa_kart.zdecyduj_sam(a)),
                    "value": a.id,
                },
            ],
        },
    ]


def przygotuj(a: pytania.Ankieta) -> None:
    """Lista osób pod ręką, zanim ktoś kliknie: Slack daje na otwarcie okienka 3 sekundy."""
    for p in a.pytania if a.formularz else ():
        if p.rodzaj == formularz.OSOBA and p.propozycja:
            _osoba(a, p)


def _osoba(a: pytania.Ankieta, p: pytania.Pytanie) -> str | None:
    try:
        return slack_wpis.osoba_po_imieniu(a.kto, "@" + p.propozycja.lstrip("@"))
    except BladPamieci:  # nie ma takiej osoby albo pasuje kilka: propozycja zostaje tekstem do poprawienia
        return None


def _element(a: pytania.Ankieta, p: pytania.Pytanie) -> dict:
    """Pole okienka z propozycją Kamila już wpisaną."""
    j = slowa_kart.w_jezyku(a)
    if p.rodzaj == formularz.WYBOR_KILKA:
        opcje = [{"text": _tekst(o[:MAX_NAPIS]), "value": str(i)} for i, o in enumerate(p.opcje)]
        wybrane = [o for o, tresc in zip(opcje, p.opcje, strict=True) if tresc in p.propozycja.split(formularz.KILKA)]
        element = {"type": "multi_static_select", "options": opcje, "placeholder": _tekst(j("Wybierz"))}
        return {**element, "action_id": POLE, **({"initial_options": wybrane} if wybrane else {})}
    if p.rodzaj == formularz.PLIK:
        return {"type": "file_input", "action_id": POLE, "max_files": MAX_PLIKOW}
    if p.rodzaj == formularz.OSOBA and (not p.propozycja or (id_ := _osoba(a, p))):
        element = {"type": "users_select", "action_id": POLE, "placeholder": _tekst(j("Wybierz osobę"))}
        return {**element, **({"initial_user": id_} if p.propozycja else {})}
    if p.rodzaj == formularz.DATA_GODZINA:
        chwila = {"initial_date_time": int(datetime.strptime(p.propozycja, CHWILA).timestamp())} if p.propozycja else {}  # noqa: DTZ007 (czas tego komputera)
        return {"type": "datetimepicker", "action_id": POLE, **chwila}
    if p.opcje:
        slowa = j if p.rodzaj == formularz.TAK_NIE else str
        opcje = [{"text": _tekst(slowa(o)[:MAX_NAPIS]), "value": str(i)} for i, o in enumerate(p.opcje)]
        wybrana = [opcje[p.opcje.index(p.propozycja)]] if p.propozycja in p.opcje else []
        element = {"type": "static_select", "options": opcje, "placeholder": _tekst(j("Wybierz"))}
        return {**element, "action_id": POLE, **({"initial_option": wybrana[0]} if wybrana else {})}
    if p.rodzaj == "data":
        return {"type": "datepicker", "action_id": POLE, **({"initial_date": p.propozycja} if p.propozycja else {})}
    if p.rodzaj == "godzina":
        return {"type": "timepicker", "action_id": POLE, **({"initial_time": p.propozycja} if p.propozycja else {})}
    return {
        "type": "plain_text_input",
        "action_id": POLE,
        "multiline": p.rodzaj == "dlugi_tekst",
        "max_length": pytania.MAX_WLASNA,
        **({"initial_value": p.propozycja} if p.propozycja else {}),
    }


def _haslo(a: pytania.Ankieta, i: int, p: pytania.Pytanie) -> dict:
    """Okienko Slacka przechodzi przez jego serwery, więc zamiast pola jest tu droga do Haseł Kamila."""
    from openkamil.kanaly.slack import _mrkdwn

    j = slowa_kart.w_jezyku(a)
    tresc = f"*{_mrkdwn(p.tekst)}*\n*{_mrkdwn(tajne_pole.pokaz(p.cel))}*\n{j(slowa_kart.nie_tutaj(p))}"
    if adres := tajne_pole.link(p.cel):
        tresc += f"\n<{adres}|{j('Otwórz Hasła Kamila na tym komputerze')}>"
    return {"type": "section", "block_id": f"pole_{i}", "text": {"type": "mrkdwn", "text": tresc}}


def okno(a: pytania.Ankieta, rozmowa: str, watek: str | None) -> dict:
    from openkamil.kanaly.slack import _mrkdwn

    j = slowa_kart.w_jezyku(a)
    return {
        "type": "modal",
        "callback_id": OKNO,
        "private_metadata": json.dumps({"id": a.id, "rozmowa": rozmowa, "watek": watek}),
        "title": _tekst(j("Formularz")),
        "submit": _tekst(j("Wyślij")),
        "close": _tekst(j("Anuluj")),
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*{_mrkdwn(a.tytul)}*"}},
            *(
                _haslo(a, i, p)
                if p.cel
                else {
                    "type": "input",
                    "block_id": f"pole_{i}",
                    "optional": True,  # puste pole niczego nie blokuje, Kamil dowie się, że zostało puste
                    "label": _tekst(p.tekst),
                    "element": _element(a, p),
                    **({"hint": _tekst(j(NIE_ZGADUJE))} if p.na_zewnatrz else {}),
                }
                for i, p in enumerate(a.pytania)
            ),
        ],
    }


def wartosci(a: pytania.Ankieta, view: dict) -> dict[int, str]:
    """Numer pola → to, co osoba wpisała albo wybrała."""
    stan = (view.get("state") or {}).get("values") or {}
    wynik: dict[int, str] = {}
    for i, p in enumerate(a.pytania):
        pole = (stan.get(f"pole_{i}") or {}).get(POLE) or {}
        if p.rodzaj == formularz.WYBOR_KILKA:
            numery = [str(o.get("value") or "") for o in pole.get("selected_options") or []]
            wynik[i] = formularz.KILKA.join(p.opcje[int(n)] for n in numery if n.isdigit() and int(n) < len(p.opcje))
        elif p.rodzaj == formularz.PLIK:
            wynik[i] = ", ".join(str(f.get("name") or "plik") for f in pole.get("files") or [])
        elif chwila := pole.get("selected_date_time"):
            wynik[i] = datetime.fromtimestamp(int(chwila)).strftime(CHWILA)  # noqa: DTZ006 (czas tego komputera)
        elif osoba := pole.get("selected_user"):
            wynik[i] = f"<@{osoba}>"
        elif p.opcje:
            nr = str((pole.get("selected_option") or {}).get("value") or "")
            wynik[i] = p.opcje[int(nr)] if nr.isdigit() and int(nr) < len(p.opcje) else ""
        else:
            wynik[i] = str(pole.get("selected_date") or pole.get("selected_time") or pole.get("value") or "")
    return wynik


def _z_nazwiskami(a: pytania.Ankieta, wpisane: dict[int, str], client: WebClient) -> dict[int, str]:
    """Osoba wybrana z listy: imię i nazwisko dla człowieka, a numer dla narzędzi Kamila."""
    wynik = dict(wpisane)
    for i, p in enumerate(a.pytania):
        if p.rodzaj == formularz.OSOBA and (w := wpisane.get(i, "")).startswith("<@"):
            slack_wpis._nazwa_osoby(client, w[2:-1])  # noqa: SLF001
            if nazwa := slack_wpis._osoby.get(w[2:-1]):  # noqa: SLF001
                wynik[i] = f"{nazwa} ({w})"
    return wynik


def _pliki(a: pytania.Ankieta, view: dict) -> list[dict]:
    stan = (view.get("state") or {}).get("values") or {}
    pola = [i for i, p in enumerate(a.pytania) if p.rodzaj == formularz.PLIK]
    return [f for i in pola for f in ((stan.get(f"pole_{i}") or {}).get(POLE) or {}).get("files") or []]


def _pobierz(pliki: list[dict], client: WebClient) -> Path | None:
    """Pliki z okienka do katalogu dla pracy. None: choć jeden się nie pobrał, więc formularz czeka dalej."""
    from openkamil.kanaly.slack import zapisz_pliki

    katalog = Path(tempfile.mkdtemp(prefix="formularz-"))
    try:
        zapisane, uwagi = zapisz_pliki(pliki, katalog, client.token or "")
    except Exception:
        log.exception("pliki z formularza")
        zapisane, uwagi = [], []
    if len(zapisane) == len(pliki) and not uwagi:
        return katalog
    log.warning("pliki z formularza: %d z %d", len(zapisane), len(pliki))
    shutil.rmtree(katalog, ignore_errors=True)
    return None


def zarejestruj(app: App) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla, _wartosc

    @app.action(AKCJA_WYPELNIJ)
    def wypelnij(ack, body, client):  # noqa: ANN001
        ack()
        (_, _, kto), (rozmowa, _, watek) = _kto(body), _gdzie_karta(body)
        a = pytania.ankieta(_wartosc(body))
        if (odmowa := pytania.dlaczego_nie(a, kto)) is not None:
            _tylko_dla(client, rozmowa, kto, watek, odmowa, a)
            return
        try:
            client.views_open(trigger_id=body.get("trigger_id"), view=okno(a, rozmowa, watek))
        except SlackApiError as e:
            log.warning("okno formularza: %s", e.response.get("error"))
            _tylko_dla(client, rozmowa, kto, watek, NIE_OTWARTE, a)
            return
        pytania.wypelnia(a.id)

    @app.action(AKCJA_ZDECYDUJ)
    def zdecyduj(ack, body, client):  # noqa: ANN001
        ack()
        (_, _, kto), (rozmowa, _, watek) = _kto(body), _gdzie_karta(body)
        r = formularz.zdecyduj_sam(_wartosc(body), kto)
        if not r.ok:
            _tylko_dla(client, rozmowa, kto, watek, r.tekst, r.ankieta)

    @app.view(OKNO)
    def wyslane(ack, body, view, client):  # noqa: ANN001
        try:
            meta = json.loads(view.get("private_metadata") or "{}")
            id_ = str(meta["id"])
        except (ValueError, KeyError, TypeError):
            ack()
            return
        _, _, kto = _kto(body)
        a = pytania.ankieta(id_)
        wpisane = wartosci(a, view) if a is not None else {}
        if a is not None and (zle := formularz.bledy(id_, wpisane, kto)):  # okno zostaje, z podpowiedzią przy polu
            do_wpisania = [i for i, p in enumerate(a.pytania) if not p.cel]
            if not do_wpisania:  # samo hasło: Slack pokazuje błąd tylko przy polu do wpisania
                ack()
                meta_ = meta.get("rozmowa") or "", kto, meta.get("watek")
                _tylko_dla(client, *meta_, next(iter(zle.values())), a)
                return
            przy = {i if i in do_wpisania else do_wpisania[0]: wersja(t, a.en) for i, t in zle.items()}
            ack(response_action="errors", errors={f"pole_{i}": t for i, t in przy.items()})
            return
        ack()  # zamyka okno; karta zmienia się przez odswiez_pytania ankiety
        katalog = None
        if a is not None and pytania.dlaczego_nie(a, kto) is None:
            wpisane = _z_nazwiskami(a, wpisane, client)
            if (pliki := _pliki(a, view)) and (katalog := _pobierz(pliki, client)) is None:
                _tylko_dla(client, meta.get("rozmowa") or "", kto, meta.get("watek"), NIE_POBRANE, a)
                return
        r = formularz.wyslij(id_, wpisane, kto, katalog)
        if not r.ok and katalog is not None:
            shutil.rmtree(katalog, ignore_errors=True)
        if not r.ok:
            _tylko_dla(client, meta.get("rozmowa") or "", kto, meta.get("watek"), r.tekst, r.ankieta or a)
