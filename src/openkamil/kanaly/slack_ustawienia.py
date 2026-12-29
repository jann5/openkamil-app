"""Ustawienia Kamila w Slacku: `/kamil ustawienia`, `/kamil model opus 5.6` (albo `/model opus 5.6`) i to samo okno z
zakładki Biurko, a obok nich zużycie limitów AI (`/usage`).

Komenda z wartością zmienia od razu. Sama nazwa, wartość niepełna albo nieznana otwiera okno z listą. Co da się ustawić
i kto może to zrobić, mówi spis (ustawienia_osoby.py); tu jest tylko okno Slacka. Odpowiedź widzi tylko ta osoba.

Slack daje na otwarcie okna 3 sekundy, a stan kont AI podaje program dostawcy, czasem dłużej. Wtedy najpierw otwiera się
okno „Sprawdzam…”, a treść wchodzi do niego chwilę później."""

from __future__ import annotations

import hashlib
import html
import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as ZaDlugo
from dataclasses import dataclass, replace
from typing import Any

from slack_bolt import App
from slack_sdk import WebClient

from openkamil import biurko, biurko_start, podpowiedz_serwera, ustawienia_osoby
from openkamil.jezyk_okna import wersja
from openkamil.jezyk_okna import z_przekladem as _z
from openkamil.kanaly import slack, slack_biurko, slack_zlec
from openkamil.kanaly.slack_zlec import Prosba
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.ustawienia_osoby import AI, MODEL, THINKING, Opcja, Stan, Ustawienie, Wpis

log = logging.getLogger(__name__)

KANAL = slack.KANAL
OKNO = "ustawienia_kamila_okno"
AKCJA_WYBOR = "ustawienia_wybor"  # AI i model: po zmianie okno od razu pokazuje pasujące listy
AKCJA_POLE = "ustawienia_pole"
AKCJA_ZLEC = "ustawienia_zlec"
AKCJA_POLACZ = "ustawienia_polacz"
AKCJA_SERWER = "ustawienia_serwer"
NA_OKNO_S = 1.2  # po tylu sekundach bez danych otwieramy okno „Sprawdzam…”, żeby zdążyć przed Slackiem
NA_DANE_S = 60.0
MAX_POL = 10  # tyle pól wyboru mieści Slack w jednym bloku; dłuższa lista to menu
MAX_LISTY = 100  # opcji w jednej liście albo w jednej jej grupie
MAX_RAZEM = 500  # opcji we wszystkich grupach: całe okno mieści się w 250 kB
MAX_GUZIKA = 1900

TYTUL = _z("Ustawienia Kamila", "Kamil settings")
ZAPISZ, ZAMKNIJ, ANULUJ = _z("Zapisz", "Save"), _z("Zamknij", "Close"), _z("Anuluj", "Cancel")
SPRAWDZAM = _z("Sprawdzam, co masz do wyboru…", "Checking what you can choose from…")
SPRAWDZAM_ZUZYCIE = _z("Sprawdzam zużycie limitów…", "Checking your usage…")
BEZ_ZUZYCIA = _z(
    "Nie udało mi się teraz sprawdzić zużycia limitów. Spróbuj jeszcze raz za chwilę.",
    "I couldn’t check your usage right now. Try again in a moment.",
)
WIDAC = _z("Teraz: {}.", "Now: {}.")
KTORE = _z(
    "Do „{}” pasuje więcej niż jedna pozycja. Wybierz ją z listy.",
    "“{}” matches more than one choice. Pick it from the list.",
)
NIE_MA = _z("Nie mam na liście „{}”. Wybierz z tego, co jest.", "“{}” isn’t on the list. Pick from what’s there.")
TO_ZLECENIE = _z("To zwykłe zadanie, zrób je", "It’s a regular task, do it")
POLACZ = _z("Połącz swoje AI", "Connect your AI")
CALA_DOBE = _z("Kamil całą dobę", "Kamil around the clock")
BEZ_OKNA = _z(
    "Okno się nie otworzyło, bo Slack nie odpowiedział na czas. Spróbuj jeszcze raz albo napisz wartość od razu, na "
    "przykład `/kamil model opus`.",
    "The window didn’t open because Slack didn’t answer in time. Try again, or type the value right away, for example "
    "`/kamil model opus`.",
)
BEZ_OKNA_Z_BIURKA = _z(
    "Okno ustawień się nie otworzyło, bo Slack nie odpowiedział na czas. Kliknij jeszcze raz.",
    "The settings window didn’t open because Slack didn’t answer in time. Click again.",
)
JUZ_TAK = _z("{}: tak już jest ustawione ({}).", "{}: it’s already set that way ({}).")

BIORE = _z("Biorę to. Odpiszę Ci w naszej rozmowie prywatnej.", "On it. I’ll reply in our direct messages.")

_pula = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ustawienia")


@dataclass(frozen=True)
class Skad:
    """Co okno musi pamiętać między kliknięciami (private_metadata)."""

    co: str = ""  # jedno ustawienie; puste: wszystkie
    skad: str = ""
    adres: str = ""  # response_url komendy
    biurko: bool = False
    uwaga: str = ""
    wpis: str = ""  # cały wpis po `/kamil`, gdyby to jednak było zlecenie; pamięta go przycisk „To zwykłe zadanie”
    en: bool = False

    def zapis(self) -> str:
        # Slack mieści tu 3000 znaków, a wpis człowieka bywa dłuższy.
        return json.dumps({k: v for k, v in self.__dict__.items() if k != "wpis"}, ensure_ascii=False)

    @classmethod
    def z(cls, view: dict) -> Skad:
        try:
            sk = cls(**json.loads(view.get("private_metadata") or "{}"))
        except (TypeError, ValueError):
            return cls()
        guziki = (e for b in view.get("blocks") or () if b.get("type") == "actions" for e in b.get("elements") or ())
        return replace(
            sk, wpis=next((str(g.get("value") or "") for g in guziki if g.get("action_id") == AKCJA_ZLEC), "")
        )


# --- okno -------------------------------------------------------------------------------------------------------------
def _napis(t: str, ile: int = 75) -> dict:
    return {"type": "plain_text", "text": t if len(t) <= ile else f"{t[: ile - 1].rstrip()}…"}


def _tekst(t: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": t[:3000]}}


def _okno(tresc: list[dict], sk: Skad, *, zapis: bool = False) -> dict:
    return {
        "type": "modal",
        "callback_id": OKNO,
        "private_metadata": sk.zapis(),
        "title": _napis(wersja(TYTUL, sk.en), 24),
        **({"submit": _napis(wersja(ZAPISZ, sk.en), 24)} if zapis else {}),
        "close": _napis(wersja(ANULUJ if zapis else ZAMKNIJ, sk.en), 24),
        "blocks": tresc,
    }


def _opcje(s: Stan, u: Ustawienie, sk: Skad) -> list[Opcja]:
    """To, co mieści się w polu. Gdy lista jest dłuższa, obecna wartość i tak na niej zostaje."""
    opcje, teraz = u.opcje(s), u.teraz(s)
    if u.id == MODEL and sk.co != MODEL and s.konto is not None:  # obok jest wybór konta, więc tylko jego modele
        opcje = [o for o in opcje if o.id.startswith(f"{s.konto.id}|")]
    wynik: list[Opcja] = []
    grupy = list(dict.fromkeys(o.grupa for o in opcje))[:MAX_LISTY]
    ile = min(MAX_LISTY, MAX_RAZEM // max(1, len(grupy)))
    for grupa in grupy:
        w_grupie = [o for o in opcje if o.grupa == grupa]
        if len(w_grupie) > ile:
            w_grupie = sorted(w_grupie, key=lambda o: o.id not in teraz)[:ile]
        wynik += w_grupie
    return wynik


def _pole(s: Stan, u: Ustawienie, sk: Skad, opcje: list[Opcja]) -> dict:
    """Jedno ustawienie z zaznaczoną obecną wartością. Do 10 opcji widać je wszystkie naraz, dłuższa lista to menu."""
    en, teraz = sk.en, u.teraz(s)
    grupy = list(dict.fromkeys(o.grupa for o in opcje))
    menu = len(opcje) > MAX_POL or len(grupy) > 1
    gotowe = {o.id: {"text": _napis(wersja(o.nazwa, en)), "value": o.id or "-"} for o in opcje}
    wybrane = [gotowe[o.id] for o in opcje if o.id in teraz]
    odswieza = u.id in (AI, MODEL) and sk.co != u.id
    element: dict[str, Any] = {"action_id": AKCJA_WYBOR if odswieza else AKCJA_POLE}
    if u.wiele:
        element["type"] = "multi_static_select" if menu else "checkboxes"
        if wybrane:
            element["initial_options"] = wybrane
    else:
        element["type"] = "static_select" if menu else "radio_buttons"
        if wybrane:
            element["initial_option"] = wybrane[0]
    if len(grupy) > 1:
        element["option_groups"] = [
            {"label": _napis(wersja(g, en)), "options": [gotowe[o.id] for o in opcje if o.grupa == g]} for g in grupy
        ]
    else:
        element["options"] = list(gotowe.values())
    # Slack pamięta wybór pola po `block_id`: po zmianie AI albo modelu pole z nową listą musi być nowym polem.
    od = {MODEL: s.konto.id if s.konto else "", THINKING: f"{s.konto and s.konto.id}|{s.model}"}.get(u.id, "")
    znak = hashlib.sha256(od.encode()).hexdigest()[:12] if od else ""
    return {
        "type": "input",
        "block_id": f"{u.id}:{znak}",
        "label": _napis(wersja(u.nazwa, en), 150),
        "element": element,
        "optional": u.wiele,
        **({"hint": _napis(wersja(u.opis, en), 1000)} if u.opis else {}),
        **({"dispatch_action": True} if odswieza else {}),
    }


def okno(s: Stan, sk: Skad) -> dict:
    """Pola tego, co osoba może zmienić, a pod nimi obecne wartości tego, co ustawia ktoś inny."""
    ktore = [u for u in ustawienia_osoby.USTAWIENIA if sk.co == u.id]  # nazwane wprost: zawsze coś o nim mówimy
    ktore = ktore or ustawienia_osoby.dostepne(s)
    bloki: list[dict] = []
    if sk.uwaga:
        bloki.append(_tekst(sk.uwaga))
    if sk.wpis and len(sk.wpis) <= MAX_GUZIKA:
        guzik = {
            "type": "button",
            "action_id": AKCJA_ZLEC,
            "text": _napis(wersja(TO_ZLECENIE, sk.en)),
            "value": sk.wpis,
        }
        bloki.append({"type": "actions", "elements": [guzik]})
    pola, powody = [], {}
    for u in ktore:
        powod, opcje = ustawienia_osoby.czemu_nie(s, u), []
        if powod is None and not (opcje := _opcje(s, u, sk)):  # Slack nie przyjmuje pustej listy
            powod = ustawienia_osoby.BEZ_LISTY_MODELI
        if powod is None:
            pola.append(_pole(s, u, sk, opcje))
        else:
            powody.setdefault(str(wersja(powod, sk.en)), []).append(u)
    bloki += pola
    for powod, ustawione in powody.items():
        wiersze = [
            f"*{wersja(u.nazwa, sk.en)}:* {wersja(ustawienia_osoby.ile_teraz(s, u), sk.en)}"
            for u in ustawione
            if u.teraz(s)
        ]
        bloki.append(_tekst("\n".join([*wiersze, powod])))
    bez_ai = {u.id for x in powody.values() for u in x if u in ustawienia_osoby.dostepne(s)}
    if AI in bez_ai and (adres := biurko_start.zaproszenie(s.k)):
        guzik = {
            "type": "button",
            "action_id": AKCJA_POLACZ,
            "text": _napis(wersja(POLACZ, sk.en)),
            "url": adres,
        }
        bloki.append({"type": "actions", "elements": [guzik]})
    if podpowiedz_serwera.staly_przycisk(s.k.zespol, s.k.osoba):  # stałe wejście do serwera, tylko dla właściciela
        guzik = {
            "type": "button",
            "action_id": AKCJA_SERWER,
            "text": _napis(wersja(CALA_DOBE, sk.en)),
            "url": podpowiedz_serwera.adres(),
        }
        bloki.append({"type": "actions", "elements": [guzik]})
    return _okno(bloki, sk, zapis=bool(pola))


def _wybrane(view: dict) -> dict[str, frozenset[str]]:
    """Co zaznaczono w oknie: ustawienie i identyfikatory opcji. Pole bez wyboru się nie liczy, poza polami „kilka naraz”,
    gdzie puste znaczy: nic nie zaznaczono."""
    wynik: dict[str, frozenset[str]] = {}
    for blok, pola in ((view.get("state") or {}).get("values") or {}).items():
        id_ = blok.partition(":")[0]
        for p in pola.values():
            if p.get("type") in ("checkboxes", "multi_static_select"):
                wynik[id_] = frozenset(o["value"] for o in p.get("selected_options") or ())
            elif w := p.get("selected_option"):
                wynik[id_] = frozenset({"" if w["value"] == "-" else w["value"]})
    return wynik


# --- otwarcie ---------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Odpowiedz:
    """Albo okno do pokazania, albo gotowe zdanie."""

    okno: dict | None = None
    tekst: str = ""


def _policz(p: Prosba, wpis: Wpis, sk: Skad, caly: str) -> _Odpowiedz:
    """Komenda z jednoznaczną wartością zmienia od razu; każda inna kończy się oknem."""
    s, u = ustawienia_osoby.stan(KANAL, p.zespol, p.osoba), wpis.ustawienie
    if u is None:
        if wpis.wartosc:
            uwaga = wersja(NIE_MA, sk.en).format(html.escape(wpis.wartosc, quote=False))
            sk = replace(sk, uwaga=uwaga, wpis=caly)
        return _Odpowiedz(okno(s, sk))
    if not wpis.wartosc or ustawienia_osoby.czemu_nie(s, u) is not None:
        return _Odpowiedz(okno(s, sk))
    wszystko = u.wiele and wpis.wartosc.casefold() in u.wszystkie
    opcje = u.opcje(s) if wszystko else ustawienia_osoby.pasujace(s, u, wpis.wartosc)
    if u.wiele and opcje and not wszystko:  # przy „kilka naraz” sama nazwa nie mówi, czy włączyć, czy wyłączyć
        return _Odpowiedz(okno(s, sk))
    if not wszystko and len(opcje) != 1:
        uwaga = wersja(KTORE if opcje else NIE_MA, sk.en).format(html.escape(wpis.wartosc, quote=False))
        return _Odpowiedz(okno(s, replace(sk, uwaga=uwaga, wpis=caly)))
    cel = frozenset(o.id for o in opcje)
    w = ustawienia_osoby.zmien(s.k, {u.id: cel})
    en = slack_zlec.jezyk_wybrany.albo(s.k.zapis, lambda: sk.en)  # po zmianie języka już w nowym
    if w.tekst:
        return _Odpowiedz(tekst=str(wersja(w.tekst, en)))
    teraz = wersja(ustawienia_osoby.ile_teraz(s, u), en)
    return _Odpowiedz(tekst=wersja(JUZ_TAK, en).format(wersja(u.nazwa, en), teraz))


def z_komendy(rozmowa: Rozmowa, client: WebClient, p: Prosba, wpis: Wpis, trigger_id: str) -> None:
    sk = Skad(
        co=wpis.ustawienie.id if wpis.ustawienie else "",
        skad=p.skad,
        adres=p.adres,
        en=slack_zlec.po_angielsku(rozmowa, p),
    )
    _pokaz(rozmowa, client, p, sk, trigger_id, lambda: _policz(p, wpis, sk, p.tekst))


def zuzycie_z_komendy(rozmowa: Rozmowa, client: WebClient, p: Prosba, trigger_id: str) -> None:
    """`/usage`. Dostawca odpowiada czasem dopiero po kilkunastu sekundach: wtedy wynik wchodzi do okna."""
    sk = Skad(skad=p.skad, adres=p.adres, en=slack_zlec.po_angielsku(rozmowa, p))

    def policz() -> _Odpowiedz:
        s = ustawienia_osoby.stan(KANAL, p.zespol, p.osoba)
        return _Odpowiedz(tekst=str(wersja(ustawienia_osoby.zuzycie(s, lambda t: slack_zlec._data(t, "")), sk.en)))

    _pokaz(rozmowa, client, p, sk, trigger_id, policz, czekaj=SPRAWDZAM_ZUZYCIE, blad=BEZ_ZUZYCIA)


def z_biurka(rozmowa: Rozmowa, client: WebClient, zespol: str, osoba: str, trigger_id: str) -> None:
    p = Prosba(zespol, osoba)
    sk = Skad(biurko=True, en=slack_zlec.po_angielsku(rozmowa, p))
    _pokaz(rozmowa, client, p, sk, trigger_id, lambda: _policz(p, Wpis(None), sk, ""))


def _pokaz(
    rozmowa: Rozmowa,
    client: WebClient,
    p: Prosba,
    sk: Skad,
    trigger_id: str,
    policz: Callable[[], _Odpowiedz],
    *,
    czekaj: str = SPRAWDZAM,
    blad: str | None = None,
) -> None:
    """`blad`: zdanie, gdy się nie uda; puste: o ustawieniach."""
    liczy = _pula.submit(policz)
    otwarte = ""
    try:
        try:
            o = liczy.result(timeout=NA_OKNO_S)
        except ZaDlugo:
            r = client.views_open(trigger_id=trigger_id, view=_okno([_tekst(wersja(czekaj, sk.en))], sk))
            otwarte = str((r.get("view") or {}).get("id") or "")
            o = liczy.result(timeout=NA_DANE_S)
        if o.okno is None and not otwarte:
            _powiedz(rozmowa, client, p, sk, o.tekst)
            return
        widok = o.okno or _okno([_tekst(o.tekst)], sk)
        if otwarte:
            client.views_update(view_id=otwarte, view=widok)
        else:
            client.views_open(trigger_id=trigger_id, view=widok)
    except Exception:  # noqa: BLE001  (Slack albo program dostawcy nie odpowiada: człowiek nie zostaje bez słowa)
        log.warning("okno ustawień", exc_info=True)
        if blad is not None:
            co = blad
        elif otwarte or (liczy.done() and liczy.exception() is not None):
            co = ustawienia_osoby.NIE_SPRAWDZONE
        else:
            co = BEZ_OKNA_Z_BIURKA if sk.biurko else BEZ_OKNA
        tekst = str(wersja(co, sk.en))
        if otwarte:
            try:
                client.views_update(view_id=otwarte, view=_okno([_tekst(tekst)], sk))
                return
            except Exception:  # noqa: BLE001
                log.info("okno ustawień: aktualizacja", exc_info=True)
        _powiedz(rozmowa, client, p, sk, tekst)


def _powiedz(rozmowa: Rozmowa, client: WebClient, p: Prosba, sk: Skad, tekst: str) -> None:
    """Tylko tej osobie: przy komendzie, na jej Biurku albo w rozmowie prywatnej z Kamilem."""
    if sk.biurko:
        slack_biurko.powiedz(client, f"{KANAL}:{p.zespol}:{p.osoba}", tekst)
        return
    slack_zlec._tylko_jej(rozmowa, p, tekst)


def _zapisz(rozmowa: Rozmowa, client: WebClient, p: Prosba, sk: Skad, wybrane: dict[str, frozenset[str]]) -> None:
    k = biurko.kto(KANAL, p.zespol, p.osoba)
    w = ustawienia_osoby.zmien(k, wybrane)
    if w.tekst:
        en = slack_zlec.jezyk_wybrany.albo(k.zapis, lambda: sk.en)
        _powiedz(rozmowa, client, p, sk, str(wersja(w.tekst, en)))


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.action(slack_biurko.AKCJA_USTAWIENIA)
    def otworz(ack, body, client):  # noqa: ANN001
        ack()
        zespol, osoba, _ = slack._kto(body)
        if osoba and body.get("trigger_id"):
            z_biurka(rozmowa, client, zespol, osoba, body["trigger_id"])

    @app.action(AKCJA_WYBOR)
    def wybor(ack, body, client):  # noqa: ANN001
        """Inne AI ma inne modele, a inny model inne poziomy Thinking. Nic się jeszcze nie zapisuje."""
        ack()
        zespol, osoba, _ = slack._kto(body)
        view = body.get("view") or {}
        if not (osoba and view.get("id")):
            return
        szkic = {id_: next(iter(w)) for id_, w in _wybrane(view).items() if id_ in (AI, MODEL) and w}
        try:
            s = ustawienia_osoby.stan(KANAL, zespol, osoba, szkic)
            client.views_update(view_id=view["id"], hash=view.get("hash"), view=okno(s, Skad.z(view)))
        except Exception:  # noqa: BLE001  (okno zostaje, jak było; przy zapisie i tak sprawdzamy, co do czego pasuje)
            log.info("okno ustawień: nowe listy", exc_info=True)

    @app.action(AKCJA_POLE)
    def pole(ack):  # noqa: ANN001
        ack()

    @app.action(AKCJA_POLACZ)
    def polacz(ack):  # noqa: ANN001  (przycisk z adresem: otwiera go sam Slack)
        ack()

    @app.action(AKCJA_SERWER)
    def serwer(ack):  # noqa: ANN001  (jak wyżej: stronę serwera otwiera sam Slack)
        ack()

    @app.action(AKCJA_ZLEC)
    def zlec(ack, body, client):  # noqa: ANN001
        """Wpis wyglądał na ustawienie, a był zadaniem: rusza bez przepisywania."""
        ack()
        zespol, osoba, _ = slack._kto(body)
        view, tekst = body.get("view") or {}, slack._wartosc(body)
        if not (osoba and tekst):
            return
        sk = Skad.z(view)
        p = Prosba(zespol, osoba, tekst=tekst, cytat=tekst, skad=sk.skad, adres=sk.adres)
        try:
            client.views_update(
                view_id=view.get("id"), view=_okno([_tekst(wersja(BIORE, sk.en))], replace(sk, wpis=""))
            )
        except Exception:  # noqa: BLE001
            log.info("okno ustawień: zlecenie", exc_info=True)
        rozmowa.uruchom(lambda: slack_zlec._przyjmij(rozmowa, p, str(view.get("id") or f"{time.time_ns()}")))

    @app.view(OKNO)
    def wyslane(ack, body, client, view):  # noqa: ANN001
        ack()  # zamyka okno
        zespol, osoba, _ = slack._kto(body)
        if osoba:
            sk = Skad.z(view)
            p = Prosba(zespol, osoba, skad=sk.skad, adres=sk.adres)
            rozmowa.uruchom(lambda: _zapisz(rozmowa, client, p, sk, _wybrane(view)))
