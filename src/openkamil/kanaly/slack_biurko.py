"""Biurko: zakładka główna Kamila w Slacku. Rysuje dane z biurko.py i odświeża je po zmianie.

Przyciski to te same akcje co na kartach w rozmowie (Zatwierdź, Odrzuć, Popraw, Zatrzymaj, Dokończ, Wstrzymaj, Wznów),
więc o zgodzie decyduje ten sam kod. Kliknięcie w zakładce nie ma rozmowy, do której dałoby się odpisać: odpowiedź
staje na górze Biurka (`powiedz`). Nowa jest tylko akcja „Zleć” przy gotowym zadaniu.

Slack bez włączonej zakładki (starsza instalacja) nigdy nie przysyła jej otwarcia, więc nic się tam nie zmienia; na
`not_enabled` Biurko milknie. Odświeżanie: tylko niedawno otwarte Biurka, tylko gdy zmienił się widok, nie częściej niż co
kilka sekund, a po odmowie Slacka z przerwą.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from slack_sdk.errors import SlackApiError
from sqlalchemy import select

from openkamil import biurko, biurko_start, jezyk_wybrany, nowosci, specjalisci_gotowi, szkice, zadania_start
from openkamil.biurko import Biurko, Gdzie
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.kanaly import slack_wpis, slowa_kart
from openkamil.ludzki_tekst import do_slacka
from openkamil.rutyny.pora import strefa_tz
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from slack_bolt import App
    from slack_sdk import WebClient

    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

KANAL = "slack"
AKCJA_ZLEC = "kamil_biurko_zlec"
AKCJA_USTAWIENIA = "kamil_biurko_ustawienia"  # otwiera okno `/kamil ustawienia` (slack_ustawienia.py)
AKCJA_WLACZ = "kamil_biurko_wlacz_"  # + rola: w jednym rzędzie przycisków każdy musi mieć własny identyfikator
AKCJA_ZAPROS = "kamil_biurko_zapros"
OKNO_ZAPROS, POLE_OSOBY = "kamil_zapros", "osoby"
MAX_BLOKOW = 100  # tyle przyjmuje views.publish
MAX_SZKICOW, MAX_SPRAW, MAX_PRACY, MAX_STALYCH, MAX_GOTOWYCH, MAX_PROSB = 5, 5, 6, 6, 8, 5
MAX_PODGLAD = 700  # dłuższy szkic czyta się i zatwierdza w rozmowie, gdzie karta pokazuje całość
MAX_PLIKOW = 4

CO_ILE_S = 5.0
CISZA_S = 60.0  # bez żadnej zmiany w bazie widok liczymy ponownie dopiero po tym czasie
ODSTEP_S = 10.0  # najczęściej tyle razy publikujemy jedno Biurko bez kliknięcia
OTWARTE_S = 12 * 3600.0  # Biurko nieotwierane dłużej odświeży się przy otwarciu
NOTA_S = 600.0
PROFIL_S = 24 * 3600.0
JEZYK_S = 300.0
PRZERWA_S = 60.0
STREFA = "Europe/Warsaw"

_OSOBA_LUB_KANAL = re.compile(r"&lt;([@#][A-Z0-9]+)(?:\|[^&]*)?&gt;")

NIEAKTUALNE = "Tego zadania już nie ma na liście. Wybierz inne z listy poniżej."
JUZ = "To zadanie jest już zlecone. Wynik przyjdzie w zakładce Messages."
ZLECONE = "Zlecone: „{}”. Wynik przyjdzie w zakładce Messages."
NOTA_ZADANIA = "Twoje zlecenie: {}"
ZAPROS = "Zaproś zespół"
ZAPROS_OPIS = "Niech każdy ma swojego Kamila. Wybierasz osoby, a ja piszę do nich wiadomość z jednym przyciskiem."
ZAPROSZONO = "Zaproszenie wysłane: {}."
ZAPROSZONO_WCZESNIEJ = "Zaproszenie dostały już dzisiaj: {}."
ZAPROSZONO_SPOZA = "Tych osób nie zaprosiłem, bo to goście, boty albo osoby spoza zespołu: {}."
ZAPROSZONO_BEZ = "Slack nie przyjął wiadomości do: {}. Kliknij „Zaproś zespół” jeszcze raz."
ZAPROS_BEZ_OKNA = "Slack nie otworzył okna. Kliknij „Zaproś zespół” jeszcze raz."
NIE_WYSZLO = "Nie udało się tego zlecić, bo Slack teraz nie odpowiada. Kliknij jeszcze raz za chwilę."


WYLACZONE = tu(
    "Biurko włącza właściciel Kamila w aplikacji OpenKamil: Ustawienia › Komunikatory › Nowości do wypróbowania."
)
STOI = ("wyłączone",)  # `puls`, gdy Biurko jest wyłączone


@dataclass
class _Osoba:
    """Pamięć procesu o jednym Biurku. Po restarcie zostaje to, co w Meta: rozmowa prywatna, otwarcie i skrót widoku."""

    zespol: str
    osoba: str
    blokada: threading.Lock = field(default_factory=threading.Lock)
    dm: str = ""
    otwarto: float = 0.0  # zegar ścienny
    skrot: str = ""
    opublikowano: float = -1e9  # poniżej: zegar monotoniczny
    policzono: float = -1e9
    puls: tuple | None = None
    przerwa_do: float = -1e9
    nota: str = ""
    nota_do: float = -1e9
    profil: tuple[str, bool | None] | None = None  # strefa, czy po angielsku (None: profil nie mówi)
    profil_do: float = -1e9
    en: bool = False
    en_do: float = -1e9
    patrzy: biurko.Kto | None = None
    patrzy_do: float = -1e9

    @property
    def kto(self) -> str:
        return f"{KANAL}:{self.zespol}:{self.osoba}"

    @property
    def klucz(self) -> str:
        return f"biurko:{self.kto}"


_blokada = threading.Lock()
_osoby: dict[tuple[str, str], _Osoba] = {}
_wylaczone: set[str] = set()  # zespoły, których Slack nie ma włączonej zakładki głównej
_adresy: dict[str, str] = {}  # zespół → https://firma.slack.com/
_pilnuje: threading.Thread | None = None


def zapomnij() -> None:
    """Jak po restarcie programu (testy)."""
    with _blokada:
        for x in (_osoby, _wylaczone, _adresy):
            x.clear()
    biurko_start.zapomnij()


# --- pamięć o otwartych Biurkach --------------------------------------------------------------------------------------
def _osoba(zespol: str, osoba: str) -> _Osoba:
    with _blokada:
        o = _osoby.get((zespol, osoba))
        if o is None:
            o = _osoby[(zespol, osoba)] = _Osoba(zespol, osoba)
            with sesja() as s:
                m = s.get(Meta, o.klucz)
                _wczytaj(o, m.wartosc if m else "")
        return o


def _wczytaj(o: _Osoba, zapis: str) -> None:
    try:
        d = json.loads(zapis or "{}")
        o.dm, o.otwarto, o.skrot = str(d.get("dm") or ""), float(d.get("otwarto") or 0), str(d.get("skrot") or "")
    except (ValueError, TypeError, AttributeError):
        log.warning("biurko: nieczytelny zapis %s", o.klucz)


def _zapisz(o: _Osoba) -> None:
    wartosc = json.dumps({"dm": o.dm, "otwarto": round(o.otwarto), "skrot": o.skrot})
    with sesja() as s:
        s.merge(Meta(klucz=o.klucz, wartosc=wartosc))


def _niedawne() -> list[_Osoba]:
    """Biurka otwarte w ostatnich godzinach, także sprzed restartu."""
    with sesja() as s:
        klucze = list(s.scalars(select(Meta.klucz).where(Meta.klucz.startswith(f"biurko:{KANAL}:"))))
    wszystkie = [_osoba(*k.split(":", 3)[2:]) for k in klucze if k.count(":") == 3]
    return [o for o in wszystkie if time.time() - o.otwarto < OTWARTE_S]


# --- co się dzieje ----------------------------------------------------------------------------------------------------
def otwarte(client: WebClient, zespol: str, osoba: str, dm: str | None = None) -> None:
    """Osoba otworzyła zakładkę główną. Sama zakładka pokazuje poprzedni widok, dopóki nie przyjdzie nowy."""
    _wylaczone.discard(zespol)
    o = _osoba(zespol, osoba)
    o.otwarto, o.dm = time.time(), dm or o.dm
    o.przerwa_do = o.patrzy_do = -1e9
    _zapisz(o)
    if o.skrot and time.monotonic() - o.opublikowano < CISZA_S:
        _odswiez(client, o)
    else:
        _odswiez(client, o, zawsze=True)


def powiedz(client: WebClient, kto: str, tekst: str, *pola: object) -> None:
    """Odpowiedź na kliknięcie w zakładce: jedno zdanie na górze Biurka, a pod nim nowy stan."""
    _, zespol, osoba = kto.split(":", 2)
    o = _osoba(zespol, osoba)
    _nota(o, slowa_kart.w_jezyku(slowa_kart.Lista(_po_angielsku(client, o)))(tekst, *pola))
    _odswiez(client, o, zawsze=True)


def _nota(o: _Osoba, tekst: str) -> None:
    o.nota, o.nota_do = tekst, time.monotonic() + NOTA_S


def po_decyzji(client: WebClient, sz: szkice.WidokSzkicu, kto: str | None, uwaga: str | None = None) -> None:
    """Szkic rozstrzygnięty na Biurku: karta w rozmowie traci przyciski, a wynik widać tutaj. Bez `kto` (szkic
    rozstrzygnięto wcześniej gdzie indziej) odpowiedź już jest na Biurku."""
    from openkamil.kanaly.slack import odswiez_karte

    odswiez_karte(client, sz.id, kto, uwaga)
    if kto is None or kto.count(":") != 2:
        return
    d = slowa_kart.po_decyzji(sz, uwaga)
    _, zespol, osoba = kto.split(":", 2)
    o = _osoba(zespol, osoba)
    _nota(o, f"{d.glowa} {biurko.skrot(d.reszta, 600)}" if d.reszta else d.glowa)
    _odswiez(client, o, zawsze=True)


def _puls() -> tuple:
    """Wyłączone Biurko (nowosci.py) nie liczy niczego w tle: otwarte zmienia się raz na jedno zdanie."""
    return biurko.puls() if nowosci.wlaczona("biurko") else STOI


# --- publikowanie -----------------------------------------------------------------------------------------------------
def _odswiez(client: WebClient, o: _Osoba, zawsze: bool = False) -> bool:
    """True: Slack ma aktualny widok. `zawsze`: po otwarciu i kliknięciu, także gdy widok się nie zmienił."""
    with o.blokada:  # dwa kliknięcia naraz: drugi widok liczy się po pierwszym, więc starszy nie nadpisze nowszego
        try:
            o.puls = _puls()
            o.policzono = time.monotonic()
            widok = {"type": "home", "blocks": _widok(client, o)}
            skrot = hashlib.sha256(json.dumps(widok, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
            if skrot == o.skrot and not zawsze:
                return True
            client.views_publish(user_id=o.osoba, view=widok)
        except SlackApiError as e:
            _odmowa(o, e)
            return False
        except Exception as e:  # noqa: BLE001  (brak sieci: spróbujemy za chwilę, praca Kamila idzie dalej)
            log.warning("biurko: nie odświeżyłem (%s)", type(e).__name__, exc_info=log.isEnabledFor(logging.DEBUG))
            _przerwij(o, PRZERWA_S)
            return False
        o.opublikowano = time.monotonic()
        if skrot != o.skrot:
            o.skrot = skrot
            _zapisz(o)
        return True


def _przerwij(o: _Osoba, ile: float) -> None:
    o.przerwa_do, o.skrot = time.monotonic() + ile, ""  # Slack nie ma tego widoku, więc następny idzie na pewno


def _odmowa(o: _Osoba, e: SlackApiError) -> None:
    powod = e.response.get("error") if e.response is not None else None
    if powod == "not_enabled":  # aplikacja Slacka bez zakładki głównej: wszystko inne działa jak dotąd
        log.info("biurko: zakładka główna wyłączona w aplikacji Slacka zespołu %s", o.zespol)
        _wylaczone.add(o.zespol)
        return
    try:
        ile = float((getattr(e.response, "headers", None) or {}).get("Retry-After") or 0)
    except (TypeError, ValueError):
        ile = 0.0
    log.warning("biurko: Slack nie przyjął widoku: %s", powod)
    _przerwij(o, max(ile, PRZERWA_S))


def tik() -> int:
    """Jedno przejście po otwartych Biurkach. Zwraca, ile widoków liczyliśmy od nowa."""
    otwarte_ = [o for o in _niedawne() if o.zespol not in _wylaczone]
    if not otwarte_:
        return 0
    puls, ile = _puls(), 0
    for o in otwarte_:
        teraz = time.monotonic()
        if teraz < o.przerwa_do or teraz - o.opublikowano < ODSTEP_S:
            continue
        if o.puls == puls and (puls == STOI or teraz - o.policzono < CISZA_S):
            continue
        client = slack_wpis.klient(o.zespol)
        if client is None:
            continue
        ile += 1
        _odswiez(client, o)
    return ile


def pilnuj() -> None:
    """Wątek w tle, jeden na program. Rusza razem z serwerem, a nie z rejestracją przycisków."""
    global _pilnuje

    def petla() -> None:
        while True:
            time.sleep(CO_ILE_S)
            try:
                tik()
            except Exception:  # noqa: BLE001  (np. baza zajęta: następne przejście za chwilę)
                log.warning("biurko: odświeżanie", exc_info=True)

    with _blokada:
        if _pilnuje is None or not _pilnuje.is_alive():
            _pilnuje = threading.Thread(target=petla, name="biurko-slack", daemon=True)
            _pilnuje.start()


# --- język, strefa, linki ---------------------------------------------------------------------------------------------
def po_angielsku_z_profilu(u: dict) -> bool | None:
    """Slack nie ma polskiego interfejsu, więc angielski Slack w Polsce nic nie mówi o języku osoby. None: nie wiadomo."""
    strefa = str(u.get("tz") or "")
    return None if not strefa else False if strefa in (STREFA, "Poland") else bool(u.get("locale")) or None


def _profil(client: WebClient, o: _Osoba) -> tuple[str, bool | None]:
    if o.profil is None or time.monotonic() > o.profil_do:
        try:
            u = client.users_info(user=o.osoba, include_locale=True).get("user") or {}
            o.profil, o.profil_do = (str(u.get("tz") or STREFA), po_angielsku_z_profilu(u)), time.monotonic() + PROFIL_S
        except Exception as e:  # noqa: BLE001  (bez profilu zostaje polski i nasza strefa)
            log.debug("biurko: profil osoby: %s", e)
            o.profil, o.profil_do = o.profil or (STREFA, None), time.monotonic() + JEZYK_S
    return o.profil


def _po_angielsku(client: WebClient, o: _Osoba) -> bool:
    """Język wybrany przez osobę, potem z jej ostatnich wiadomości do Kamila, a u nowej z profilu w Slacku."""
    if (wybrany := jezyk_wybrany.wybrany(f"{KANAL}:{o.zespol}:{o.osoba}")) is not None:
        return wybrany
    if time.monotonic() < o.en_do:
        return o.en
    en = biurko_start.po_angielsku(KANAL, o.zespol, o.osoba)
    if en is None:
        en = _profil(client, o)[1]
    o.en, o.en_do = bool(en), time.monotonic() + JEZYK_S
    return o.en


def jezyk_osoby(client: WebClient, zespol: str, osoba: str) -> bool:
    return _po_angielsku(client, _osoba(zespol, osoba))


def _patrzy(o: _Osoba) -> biurko.Kto:
    """Kto patrzy. Dopóki nie wiadomo, czyje jest konto AI, sprawdzenie pyta Slacka o listę osób, więc nie co chwilę."""
    if o.patrzy is None or o.patrzy.wlasciciel or time.monotonic() > o.patrzy_do:
        o.patrzy, o.patrzy_do = biurko.kto(KANAL, o.zespol, o.osoba), time.monotonic() + JEZYK_S
    return o.patrzy


def _adres_zespolu(client: WebClient, zespol: str) -> str:
    if zespol not in _adresy:
        try:
            _adresy[zespol] = str(client.auth_test().get("url") or "")
        except Exception as e:  # noqa: BLE001  (bez adresu linki prowadzą do samej rozmowy)
            log.debug("biurko: adres Slacka: %s", e)
            return ""
    return _adresy[zespol]


def _link(client: WebClient, o: _Osoba, g: Gdzie | None) -> str | None:
    if g is None or not g.rozmowa:
        return None
    rozmowa = g.rozmowa
    if rozmowa.startswith(("U", "W")):  # karta poszła na identyfikator osoby: to jej rozmowa z Kamilem
        if not o.dm:
            return None
        rozmowa = o.dm
    adres = _adres_zespolu(client, o.zespol)
    if not adres or not g.wiadomosc:
        return f"https://app.slack.com/client/{o.zespol}/{rozmowa}"
    link = f"{adres.rstrip('/')}/archives/{rozmowa}/p{g.wiadomosc.replace('.', '')}"
    return f"{link}?thread_ts={g.watek}&cid={rozmowa}" if g.watek else link


# --- rysowanie --------------------------------------------------------------------------------------------------------
def _czysty(tekst: str) -> str:
    """Słowa ludzi w mrkdwn: bez linków i wołania całego kanału. Osoba i kanał zostają nazwą (zakładka nikogo nie
    powiadamia)."""
    from openkamil.kanaly.slack import _mrkdwn

    return _OSOBA_LUB_KANAL.sub(r"<\1>", _mrkdwn(tekst))


def _sekcja(tekst: str, guzik: dict | None = None) -> dict:
    b: dict[str, Any] = {"type": "section", "text": {"type": "mrkdwn", "text": tekst[:3000]}}
    if guzik:
        b["accessory"] = guzik
    return b


def _drobne(tekst: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": tekst[:2000]}]}


def _naglowek(tekst: str) -> dict:
    return {"type": "header", "text": {"type": "plain_text", "text": tekst[:150], "emoji": False}}


def _guzik(akcja: str, etykieta: str, wartosc: str, **reszta: Any) -> dict:
    tekst = {"type": "plain_text", "text": etykieta[:75]}
    return {"type": "button", "action_id": akcja, "text": tekst, "value": wartosc, **reszta}


def _otworz(j: slowa_kart.Slowa, link: str | None, napis: str = "Otwórz w rozmowie") -> str:
    return f"<{link}|{j(napis)}>" if link else ""


def _z_linkiem(tekst: str, link: str | None) -> str:
    czysty = _czysty(tekst)
    if not link:
        return czysty
    return f"{czysty} <{link}|↗>" if "<" in czysty else f"<{link}|{czysty}>"  # wzmianka nie mieści się w linku


def _o(kiedy: datetime, strefa: str) -> str:
    """Godzina w strefie patrzącego, a w inny dzień także data; Slack sam to tłumaczy."""
    tam = kiedy.astimezone(strefa_tz(strefa))
    if tam.date() == datetime.now(tam.tzinfo).date():
        return f"<!date^{int(kiedy.timestamp())}^{{time}}|{tam:%H:%M}>"
    return f"<!date^{int(kiedy.timestamp())}^{{date_short_pretty}}, {{time}}|{tam:%d.%m, %H:%M}>"


def _widok(client: WebClient, o: _Osoba) -> list[dict]:
    en = _po_angielsku(client, o)
    nota = o.nota if time.monotonic() < o.nota_do else ""
    if not nowosci.wlaczona("biurko"):
        return [_sekcja(_czysty(x)) for x in (nota, slowa_kart.w_jezyku(slowa_kart.Lista(en))(WYLACZONE)) if x]
    strefa = _profil(client, o)[0]
    k = _patrzy(o)
    return bloki(
        biurko.zbierz(k, strefa),
        biurko_start.zadania(k, en),
        en=en,
        strefa=strefa,
        link=lambda g: _link(client, o, g),
        nota=nota,
        zaproszenie=biurko_start.zaproszenie(k),
        zaprasza=biurko_start.moze_zapraszac(k),
        gotowi=specjalisci_gotowi.na_biurku(k, en),
    )


def bloki(
    b: Biurko,
    zadania_: list[zadania_start.Zadanie],
    *,
    en: bool = False,
    strefa: str = STREFA,
    link=lambda g: None,  # noqa: ANN001
    nota: str = "",
    zaproszenie: str | None = None,
    zaprasza: bool = False,
    gotowi: specjalisci_gotowi.NaBiurku | None = None,
) -> list[dict]:
    """Od tego, co czeka na osobę, po gotowe zadania. Części bez treści nie ma; nowa osoba widzi tylko, od czego
    zacząć."""
    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))
    gora = [_sekcja(_czysty(nota)), {"type": "divider"}] if nota else []
    if b.puste:
        gora += [
            _naglowek(j("Od czego zaczniemy?")),
            _sekcja(j("Kliknij gotowe zadanie albo napisz własnymi słowami w zakładce Messages, co mam zrobić.")),
        ]
    czesci = [
        _czeka(b, j, link),
        _prosby(b, j, link),
        _praca(b, j, link, strefa),
        _stale(b, j, en),
        _gotowe(b, j, link, strefa),
    ]
    gotowi = gotowi or specjalisci_gotowi.NaBiurku()
    dol = [
        *_start(b, zadania_, j, gotowi),
        *_dzialaja(gotowi, j),
        *_gotowi(gotowi, j, en),
        *_zaproszenie(zaproszenie, j),
        *([{"type": "divider"}, _sekcja(j(ZAPROS_OPIS), _guzik(AKCJA_ZAPROS, j(ZAPROS), "1"))] if zaprasza else []),
        {"type": "actions", "elements": [_guzik(AKCJA_USTAWIENIA, j("Ustawienia"), "ustawienia")]},
    ]
    miejsce = MAX_BLOKOW - len(gora) - len(dol)
    srodek: list[dict] = []
    for czesc in czesci:  # limity części mieszczą się w 100 blokach; to tylko bezpiecznik
        srodek += czesc[: max(0, miejsce - len(srodek))]
    return [*gora, *srodek, *dol]


def _jeszcze(j: slowa_kart.Slowa, ile: int, wzor: str = "I jeszcze {}.") -> list[dict]:
    return [_drobne(j(wzor, ile))] if ile > 0 else []


def _czeka(b: Biurko, j: slowa_kart.Slowa, link) -> list[dict]:  # noqa: ANN001
    if not b.zgody and not b.sprawy:
        return [] if b.puste else [_drobne(j("Nic nie czeka na Twoją decyzję."))]
    wynik = [_naglowek(j("Czeka na Ciebie"))]
    for i, z in enumerate(b.zgody[:MAX_SZKICOW]):
        wynik += [*([{"type": "divider"}] if i else []), *_szkic(z.szkic, link(z.gdzie))]
    wynik += _jeszcze(
        j, len(b.zgody) - MAX_SZKICOW, "I jeszcze {} do zatwierdzenia. Pokażą się tutaj, gdy zdecydujesz o tych."
    )
    for s in b.sprawy[:MAX_SPRAW]:
        wynik += _od_zespolu(s, link(s.gdzie)) if s.zbierane else [_sprawa(s, j, link(s.gdzie))]
    return wynik + _jeszcze(j, len(b.sprawy) - MAX_SPRAW)


def _szkic(sz: szkice.WidokSzkicu, adres: str | None) -> list[dict]:
    """Szkic do zgody. Długiego nie zatwierdza się w ciemno: Biurko pokazuje początek i prowadzi do całej karty."""
    from openkamil.kanaly.slack import _akapit, _cytat, _przyciski_karty, co_komu_gdzie

    j, podglad = slowa_kart.w_jezyku(sz), slowa_kart.podglad(sz)
    wynik = [_akapit(*co_komu_gdzie(sz))]
    if len(podglad) > MAX_PODGLAD and adres:
        poczatek = podglad[:MAX_PODGLAD].rsplit(None, 1)[0]
        return [
            *wynik,
            _cytat(slowa_kart.z_pogrubieniem(sz, f"{poczatek}…")),
            _sekcja(f"*{_otworz(j, adres, 'Przeczytaj całość i zdecyduj')}*"),
        ]
    if podglad:
        wynik.append(_cytat(slowa_kart.z_pogrubieniem(sz, podglad)))
    if sz.dopisek:
        wynik.append(_akapit({"type": "text", "text": sz.dopisek}))
    wynik.append({"type": "actions", "block_id": f"kamil_szkic_{sz.id}", "elements": _przyciski_karty(sz)})
    return [*wynik, _drobne(_otworz(j, adres))] if adres else wynik


def _od_zespolu(s: biurko.Sprawa, adres: str | None) -> list[dict]:
    """Pytanie od innej osoby z tymi samymi przyciskami, które ma w rozmowie."""
    from openkamil.kanaly.slack_zbieranie import bloki_pytania

    return bloki_pytania(*s.zbierane, na_biurku=lambda j: _otworz(j, adres, "Odpowiedz własnymi słowami"))


def _sprawa(s: biurko.Sprawa, j: slowa_kart.Slowa, adres: str | None) -> dict:
    from openkamil.kanaly.slack import AKCJA_DOKONCZ

    if s.rodzaj == "przerwane":
        tekst = f"*{j('Przerwane, zanim skończyłem')}*\n{_z_linkiem(_tytul(s.tytul, j), adres)}"
        return _sekcja(tekst, _guzik(AKCJA_DOKONCZ, j("Dokończ"), str(s.zlecenie)))
    glowa = "Mam pytanie" if s.rodzaj == "pytanie" else "Potrzebuję Twojej pomocy"
    napis = "Odpowiedz w rozmowie" if s.rodzaj == "pytanie" else "Otwórz w rozmowie"
    return _sekcja("\n".join(x for x in (f"*{j(glowa)}*", _czysty(do_slacka(s.tytul)), _otworz(j, adres, napis)) if x))


def _tytul(tytul: str, j: slowa_kart.Slowa) -> str:
    return j(tytul) if tytul == "bez treści" else do_slacka(tytul)


def _prosby(b: Biurko, j: slowa_kart.Slowa, link) -> list[dict]:  # noqa: ANN001
    if not b.prosby:
        return []
    return [
        _naglowek(j("Czeka na zgodę")),
        _drobne(j("O tych prośbach decyduje {}, bo pracuję na koncie AI tej osoby.", f"<@{b.kto.wlasciciel}>")),
        *(_sekcja(_z_linkiem(_tytul(p.tytul, j), link(p.gdzie))) for p in b.prosby[:MAX_PROSB]),
        *_jeszcze(j, len(b.prosby) - MAX_PROSB),
    ]


def _praca(b: Biurko, j: slowa_kart.Slowa, link, strefa: str) -> list[dict]:  # noqa: ANN001
    if not b.praca:
        return []
    from openkamil.kanaly.slack import AKCJA_ZATRZYMAJ

    wynik = [_naglowek(j("Teraz robię" if any(p.stan != "czeka" for p in b.praca) else "W kolejce"))]
    for p in b.praca[:MAX_PRACY]:
        if p.na_konto:
            stan = j("czeka na połączenie konta AI")
        elif p.nie_przed:
            stan = j("ruszy po {}", _o(p.nie_przed, strefa))
        elif p.stan == "czeka":
            stan = j("czeka w kolejce")
        elif p.stan == "oddaje":
            stan = j("gotowe, wysyłam wynik")
        else:
            stan = j("pracuję od {}", _o(p.od, strefa)) if p.od else j("pracuję")
        if p.dla:
            stan += f" · {j('dla {}', f'<@{p.dla}>')}"
        guzik = _guzik(AKCJA_ZATRZYMAJ, j("Zatrzymaj"), str(p.id)) if p.zatrzymam else None
        wynik.append(_sekcja(f"{_z_linkiem(_tytul(p.tytul, j), link(p.gdzie))}\n_{stan}_", guzik))
    return wynik + _jeszcze(j, len(b.praca) - MAX_PRACY, "I jeszcze {} w kolejce.")


def _stale(b: Biurko, j: slowa_kart.Slowa, en: bool) -> list[dict]:
    if not b.stale:
        return []
    from openkamil.rutyny.slack_rutyn import AKCJA_WSTRZYMAJ, AKCJA_WZNOW, opis

    wynik = [_naglowek(j("Stałe zadania"))]
    for w in b.stale[:MAX_STALYCH]:
        akcja, etykieta = (AKCJA_WSTRZYMAJ, "Wstrzymaj") if w["aktywna"] else (AKCJA_WZNOW, "Wznów")
        stan = _czysty(do_slacka(opis(w, en)))
        if w["id"] in b.zebrano:
            stan += f"\n{j('Mam odpowiedź od {} z {} osób.', *b.zebrano[w['id']])}"
        wynik.append(_sekcja(f"*{_czysty(do_slacka(w['nazwa']))}*\n{stan}", _guzik(akcja, j(etykieta), str(w["id"]))))
    reszta = len(b.stale) - MAX_STALYCH
    return wynik + _jeszcze(j, reszta, "I jeszcze {}. Napisz „pokaż moje stałe zadania”, żeby zobaczyć wszystkie.")


def _gotowe(b: Biurko, j: slowa_kart.Slowa, link, strefa: str) -> list[dict]:  # noqa: ANN001
    if not b.gotowe:
        return []
    linie = []
    for g in b.gotowe[:MAX_GOTOWYCH]:
        szczegoly = [_o(g.kiedy, strefa)]
        if g.dla:
            szczegoly.append(j("dla {}", f"<@{g.dla}>"))
        if g.mailem:
            szczegoly.append(j("wysłane mailem"))
        if g.pliki:
            nazwy = ", ".join(_czysty(n) for n in g.pliki[:MAX_PLIKOW])
            wiecej = f" +{len(g.pliki) - MAX_PLIKOW}" if len(g.pliki) > MAX_PLIKOW else ""
            szczegoly.append(j("pliki: {}", nazwy + wiecej))
        linie.append(_sekcja(f"{_z_linkiem(_tytul(g.tytul, j), link(g.gdzie))}\n{' · '.join(szczegoly)}"))
    return [_naglowek(j("Dzisiaj gotowe")), *linie, *_jeszcze(j, len(b.gotowe) - MAX_GOTOWYCH)]


def _do_zlecenia(z: zadania_start.Zadanie, j: slowa_kart.Slowa) -> dict:
    return _sekcja(f"*{_czysty(z.nazwa)}*\n{_czysty(do_slacka(z.wynik))}", _guzik(AKCJA_ZLEC, j("Zleć"), z.id[:2000]))


def _start(
    b: Biurko, zadania_: list[zadania_start.Zadanie], j: slowa_kart.Slowa, gotowi: specjalisci_gotowi.NaBiurku
) -> list[dict]:
    wynik = [] if b.puste else [_naglowek(j("Zacznij jednym kliknięciem"))]
    if not b.kto.jest_wlascicielem and b.kto.wlasciciel:
        wynik.append(
            _drobne(j("Pracuję tu na koncie AI {}, więc najpierw zapytam o zgodę tę osobę.", f"<@{b.kto.wlasciciel}>"))
        )
    for nazwa, proby in gotowi.nowi:
        wynik += [_drobne(j(specjalisci_gotowi.NA_PROBE, _czysty(nazwa))), *(_do_zlecenia(z, j) for z in proby)]
    if gotowi.nowi:
        wynik.append(_drobne(j(specjalisci_gotowi.INNE_ZADANIA)))
    return [*wynik, *(_do_zlecenia(z, j) for z in zadania_[: zadania_start.ILE])]


def _dzialaja(gotowi: specjalisci_gotowi.NaBiurku, j: slowa_kart.Slowa) -> list[dict]:
    """Kto już pracuje, jak go zawołać, zmienić i wyłączyć. Zostaje także po dniach próby."""
    sg, ludzie = specjalisci_gotowi, [replace(x, nazwa=_czysty(x.nazwa)) for x in gotowi.dzialaja]
    wroca = [_drobne(sg.jak_wroca([_czysty(n) for n in gotowi.wylaczeni], j))] if gotowi.wylaczeni else []
    if not ludzie:
        return [_naglowek(j(sg.TWOI)), *wroca] if wroca else []
    linie = [
        f"*{x.nazwa if x.wspolny else j(sg.TYLKO_TY, x.nazwa)}*{f': {_czysty(x.rola)}' if x.rola else ''}"
        for x in ludzie[: sg.NA_LISCIE]
    ]
    wiecej = _jeszcze(j, len(ludzie) - sg.NA_LISCIE, sg.WIECEJ_LUDZI)
    return [_naglowek(j(sg.TWOI)), _sekcja("\n".join(linie)), *wiecej, _drobne(sg.jak_z_nimi(ludzie, j)), *wroca]


def _gotowi(gotowi: specjalisci_gotowi.NaBiurku, j: slowa_kart.Slowa, en: bool) -> list[dict]:
    """Role do włączenia. Kto ma już specjalistę, wie, co to jest: dostaje same przyciski w jednym rzędzie."""
    if not gotowi.do_wlaczenia:
        return []
    glowa = [_naglowek(j(specjalisci_gotowi.TYTUL)), _drobne(j(specjalisci_gotowi.CO_TO))]
    if gotowi.pierwsi:
        return glowa + [
            _sekcja(f"*{t.nazwa}*\n{t.opis}", _guzik(AKCJA_WLACZ + w.klucz, j("Włącz"), w.klucz))
            for w in gotowi.do_wlaczenia
            for t in [w.tresc(en)]
        ]
    guziki = [_guzik(AKCJA_WLACZ + w.klucz, j("Włącz: {}", w.tresc(en).nazwa), w.klucz) for w in gotowi.do_wlaczenia]
    return [*glowa, {"type": "actions", "elements": guziki}]


def _zaproszenie(adres: str | None, j: slowa_kart.Slowa) -> list[dict]:
    from openkamil.kanaly.slack import AKCJA_PRZYCISKU

    if not adres:
        return []
    polacz = {
        "type": "button",
        "action_id": AKCJA_PRZYCISKU,
        "text": {"type": "plain_text", "text": j("Połącz swoje AI")},
        "url": adres,
    }
    pytanie = j("Chcesz, żebym pracował od razu, na Twoim koncie Claude albo ChatGPT?")
    return [{"type": "divider"}, _sekcja(pytanie, polacz)]


# --- gotowe zadania ---------------------------------------------------------------------------------------------------
def zlec(client: WebClient, rozmowa: Rozmowa, zespol: str, osoba: str, id_: str) -> bool:
    """„Zleć”: nowy wątek w rozmowie prywatnej osoby. Podwójne kliknięcie to jedno zadanie."""
    o = _osoba(zespol, osoba)
    k, en = biurko.kto(KANAL, zespol, osoba), _po_angielsku(client, o)
    z = specjalisci_gotowi.zadanie(k, id_, en) or next((x for x in biurko_start.zadania(k, en) if x.id == id_), None)
    if z is None:
        powiedz(client, o.kto, NIEAKTUALNE)
        return False
    if not biurko_start.pierwszy_raz(o.kto, id_):
        powiedz(client, o.kto, JUZ)
        return False
    try:
        if not o.dm:
            from openkamil.kanaly.slack import rozmowa_prywatna

            o.dm = rozmowa_prywatna(client, osoba)
        nota = slowa_kart.w_jezyku(slowa_kart.Lista(o.en))(NOTA_ZADANIA, z.polecenie)
        rozmowa.zlec_gotowe(zespol, osoba, o.dm, nota, z.polecenie)
    except Exception:  # noqa: BLE001  (nic nie ruszyło: osoba dowiaduje się o tym i może kliknąć jeszcze raz)
        log.warning("biurko: nie zleciłem gotowego zadania", exc_info=True)
        biurko_start.cofnij(o.kto, id_)
        powiedz(client, o.kto, NIE_WYSZLO)
        return False
    powiedz(client, o.kto, ZLECONE, z.nazwa)
    return True


def wlacz(client: WebClient, zespol: str, osoba: str, klucz: str) -> None:
    """„Włącz” przy gotowym specjaliście."""
    o = _osoba(zespol, osoba)
    en = _po_angielsku(client, o)
    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))
    _nota(o, specjalisci_gotowi.z_biurka(biurko.kto(KANAL, zespol, osoba), klucz, j, en))
    _odswiez(client, o, zawsze=True)


def okno_zaproszenia(j: slowa_kart.Slowa) -> dict:
    """Wybór osób to lista samego Slacka, więc działa też bez uprawnienia do listy osób."""
    from openkamil.kanaly.slack_zaproszenia import MAX_NARAZ

    def napis(tekst: str) -> dict:
        return {"type": "plain_text", "text": tekst}

    return {
        "type": "modal",
        "callback_id": OKNO_ZAPROS,
        "title": napis(j(ZAPROS)),
        "submit": napis(j("Wyślij zaproszenie")),
        "close": napis(j("Anuluj")),
        "blocks": [
            {
                "type": "input",
                "block_id": POLE_OSOBY,
                "label": napis(j("Kogo zaprosić?")),
                "hint": napis(j("Każda osoba dostanie ode mnie prywatną wiadomość z Twoim imieniem i przyciskiem.")),
                "element": {
                    "type": "multi_users_select",
                    "action_id": POLE_OSOBY,
                    "placeholder": napis(j("Wybierz osoby")),
                    "max_selected_items": MAX_NARAZ,
                },
            }
        ],
    }


def zapros(client: WebClient, zespol: str, osoba: str, wybrane: list[str]) -> None:
    """Zaproszenia po kliknięciu właściciela; co z nich wyszło, stoi na górze Biurka."""
    from openkamil.kanaly import slack_zaproszenia

    o = _osoba(zespol, osoba)
    if not biurko_start.moze_zapraszac(biurko.kto(KANAL, zespol, osoba)):
        return
    w = slack_zaproszenia.zapros(client, zespol, osoba, wybrane)
    j = slowa_kart.w_jezyku(slowa_kart.Lista(_po_angielsku(client, o)))
    zdania = (
        (ZAPROSZONO, w.wyslane),
        (ZAPROSZONO_WCZESNIEJ, w.wczesniej),
        (ZAPROSZONO_SPOZA, w.spoza),
        (ZAPROSZONO_BEZ, w.nie_wyszlo),
    )
    _nota(o, " ".join(j(zdanie, ", ".join(f"<@{x}>" for x in kto)) for zdanie, kto in zdania if kto))
    _odswiez(client, o, zawsze=True)


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.action(AKCJA_ZAPROS)
    def zapros_(ack, body, client):  # noqa: ANN001
        ack()
        from openkamil.kanaly.slack import _kto

        zespol, osoba, _ = _kto(body)
        if not osoba or not biurko_start.moze_zapraszac(biurko.kto(KANAL, zespol, osoba)):
            return
        o = _osoba(zespol, osoba)
        try:
            j = slowa_kart.w_jezyku(slowa_kart.Lista(_po_angielsku(client, o)))
            client.views_open(trigger_id=body.get("trigger_id"), view=okno_zaproszenia(j))
        except Exception:  # noqa: BLE001  (minęły 3 sekundy albo Slack nie odpowiada)
            log.info("biurko: okno zaproszenia się nie otworzyło", exc_info=True)
            powiedz(client, o.kto, ZAPROS_BEZ_OKNA)

    @app.view(OKNO_ZAPROS)
    def zaproszenie_wyslane(ack, body, view, client):  # noqa: ANN001
        ack()  # zamyka okno
        from openkamil.kanaly.slack import _kto

        zespol, osoba, _ = _kto(body)
        pole = (((view.get("state") or {}).get("values") or {}).get(POLE_OSOBY) or {}).get(POLE_OSOBY) or {}
        if osoba and (wybrane := pole.get("selected_users")):
            rozmowa.uruchom(lambda: zapros(client, zespol, osoba, wybrane))

    @app.action(re.compile(f"^{AKCJA_WLACZ}"))
    def wlacz_(ack, body, client):  # noqa: ANN001
        ack()
        from openkamil.kanaly.slack import _kto, _wartosc

        zespol, osoba, _ = _kto(body)
        if osoba:
            wlacz(client, zespol, osoba, _wartosc(body))

    @app.action(AKCJA_ZLEC)
    def zlec_(ack, body, client):  # noqa: ANN001
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        from openkamil.kanaly.slack import _kto, _wartosc

        zespol, osoba, _ = _kto(body)
        if osoba:
            zlec(client, rozmowa, zespol, osoba, _wartosc(body))
