"""„Oddaj Kamilowi” w Slacku: emotka przy wiadomości albo menu wiadomości → „Oddaj Kamilowi” (zasady: oddaj.py).

- Emotka działa na każdym kanale, na którym jest Kamil, bez nowych uprawnień.
- Menu wiadomości działa też tam, gdzie Kamila nie ma, i pyta, co zrobić i gdzie odpisać. Wymaga zakresu `commands` i
  skrótu `SKROT` w manifeście aplikacji. W starszej instalacji bez nich Slack nie pokazuje tej pozycji i nie przysyła
  zdarzenia, a reszta działa jak dotąd.
- Gdzie Kamila nie ma, widzi tylko tę jedną wiadomość (Slack przysyła ją z kliknięciem), bez wątku i plików. Mówi to od
  razu w oknie i podaje, co zrobić: na kanale /invite, a w rozmowie prywatnej dopisać resztę w oknie.

Przekaźnik (deploy/przekaznik/slack.js) sam odpowiada Slackowi, więc okna zmieniamy przez `views_update`, a nie przez
odpowiedź na wysłanie formularza."""

from __future__ import annotations

import json
import logging
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from slack_bolt import App
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.webhook import WebhookClient
from sqlalchemy import delete, select

from openkamil import jezyk_wybrany, kolejka, nowosci, oddaj
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ProwadzonyWatek, ZdarzenieRozmowy
from openkamil.jezyk import pisze_po_angielsku
from openkamil.kanaly import slack, slack_nadawca, slowa_kart
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa, zlecenie_w_watku
from openkamil.sterowanie import Zmiana
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANAL = slack.KANAL
SKROT = "oddaj_kamilowi"  # callback_id skrótu w manifeście
OKNO = "oddaj_kamilowi_okno"
POLE_CO, POLE_GDZIE = "co", "gdzie"
W_WATKU, PRYWATNIE = "watek", "prywatnie"
MAX_META = 2900  # Slack: do 3000 znaków w private_metadata
MAX_WATEK = 20_000
KATALOG = "oddane"
TRZYMAJ_S = 7 * 24 * 3600
NIE_MA_MNIE = ("not_in_channel", "channel_not_found", "is_archived", "restricted_action")

BRAK_DROGI = (
    "Nie udało mi się wziąć tej wiadomości, bo Slack mi jej teraz nie pokazał. Odpisz pod nią i oznacz mnie, "
    "a się nią zajmę."
)
JUZ_MAM = "Tę wiadomość już mam. Żeby coś dodać albo poprosić o więcej, napisz do mnie w jej wątku."
JUZ_PRACUJE = "Już nad tym pracuję. Żeby mnie zatrzymać, napisz „stop” w wątku tej wiadomości."
JUZ_DOPISANE = "Ta wiadomość jest już częścią pracy w tym wątku. Żeby mnie zatrzymać, napisz „stop” w wątku."
ODWOLANE = "Dobrze, zostawiam tę wiadomość."
W_PRYWATNEJ = "Tutaj nie trzeba emotki. Napisz pod tą wiadomością, co mam zrobić."
MOJA = "To moja wiadomość. Napisz w jej wątku, co mam z nią zrobić."
NIE_MA_TU = (
    "Nie ma mnie na tym kanale, więc nie mogę tu odpisać. Wpisz na kanale /invite i wybierz mnie z listy albo oddaj mi "
    "wiadomość jeszcze raz i zaznacz „Prywatnie do mnie”."
)
NIE_MA_W_PRYWATNEJ = (
    "Nie ma mnie w tej rozmowie prywatnej, więc nie mogę tu odpisać. Oddaj mi wiadomość jeszcze raz i zaznacz "
    "„Prywatnie do mnie”."
)
NIE_JESTES = (
    "Nie ma Cię już na tym kanale, więc nic tam nie piszę. Oddaj mi tę wiadomość z miejsca, w którym jesteś, albo "
    "napisz do mnie prywatnie."
)
NIE_WYSZLO = "Nie udało mi się tego przyjąć, bo Slack nie odpowiedział. Oddaj mi tę wiadomość jeszcze raz."
WYLACZONE = tu(
    "„Oddaj Kamilowi” włącza właściciel Kamila w aplikacji OpenKamil: Ustawienia › Komunikatory › Nowości do "
    "wypróbowania."
)


# --- treść wiadomości ---------------------------------------------------------------------------------------------------------
def _z_blokow(bloki: list | dict | None) -> list[str]:
    """Teksty z bloków w kolejności czytania (wiadomości aplikacji często nie mają pola `text`)."""
    if isinstance(bloki, dict):
        if bloki.get("type") == "user" and bloki.get("user_id"):
            return [f"<@{bloki['user_id']}>"]
        if bloki.get("type") == "link" and bloki.get("url"):
            return [" ".join(x for x in (bloki.get("text"), bloki["url"]) if x)]
        t = bloki.get("text")
        if bloki.get("type") == "rich_text_section":
            return ["".join(" ".join(_z_blokow(e)) for e in bloki.get("elements") or [])]
        wynik = [t] if isinstance(t, str) else _z_blokow(t) if t else []
        for pole in ("fields", "elements", "accessory"):
            if bloki.get("type") != "actions" and pole != "accessory":
                wynik += _z_blokow(bloki.get(pole))
        return wynik
    return [t for b in bloki or [] for t in _z_blokow(b)]


def tresc(m: dict, bot: str | None = None) -> str:
    """Cała treść wiadomości: tekst albo bloki, załączniki aplikacji (Jira, kalendarz, udostępniona wiadomość), pliki."""
    czesci = [m.get("text") or "\n".join(t for t in _z_blokow(m.get("blocks")) if t.strip())]
    for z in m.get("attachments") or []:
        pola = [f"{f.get('title') or ''}: {f.get('value') or ''}".strip(": ") for f in z.get("fields") or []]
        tekst = [z.get("pretext"), z.get("author_name"), z.get("title"), z.get("text"), *pola]
        czesci.append("\n".join(t for t in tekst if t) or "\n".join(_z_blokow(z.get("blocks"))) or z.get("fallback"))
    caly = slack._tekst("\n\n".join(dict.fromkeys(c.strip() for c in czesci if c and c.strip())), bot)
    if nazwy := _pliki(m):
        caly = f"{caly}\n[pliki: {', '.join(nazwy)}]".strip()
    return caly


def _skrot(t: str, ile: int) -> str:
    """Tekst ze Slacka nie może się urwać w środku wzmianki albo linku (<…>)."""
    return t if len(t) <= ile else re.sub(r"<[^>]*$", "", t[: ile - 1]).rstrip() + "…"


def _cytat(t: str, ile: int) -> str:
    return "\n".join(f"> {x}" for x in _skrot(t, ile).splitlines())


def _pliki(m: dict) -> list[str]:
    return [n for f in m.get("files") or [] if (n := f.get("name") or f.get("title"))]


def _znajdz(client: WebClient, rozmowa: str, ts: str) -> dict | None:
    """Wskazana wiadomość z numerem wątku (Slack nie podaje go przy reakcji). Błąd Slacka idzie wyżej."""
    r = client.conversations_replies(channel=rozmowa, ts=ts, limit=200)
    if m := next((m for m in r.get("messages") or [] if m.get("ts") == ts), None):
        return slack_nadawca.z_autorem(client, [m])[0]
    r = client.conversations_history(channel=rozmowa, latest=ts, oldest=ts, inclusive=True, limit=1)
    m = next((m for m in r.get("messages") or [] if m.get("ts") == ts), None)
    return slack_nadawca.z_autorem(client, [m])[0] if m else None


# --- osoby i język ------------------------------------------------------------------------------------------------------------
def _osoba(client: WebClient, id_: str | None) -> dict:
    if not id_:
        return {}
    try:
        return client.users_info(user=id_, include_locale=True).get("user") or {}
    except Exception:  # noqa: BLE001 (bez nazwiska i języka też da się pracować)
        log.info("osoba w Slacku", exc_info=True)
        return {}


def _nazwa(client: WebClient, m: dict) -> str:
    """Kto napisał wiadomość: osoba albo aplikacja."""
    if not m.get("user"):
        return m.get("username") or (m.get("bot_profile") or {}).get("name") or ""
    u = _osoba(client, m["user"])
    p = u.get("profile") or {}
    return p.get("display_name") or p.get("real_name") or u.get("real_name") or u.get("name") or ""


def _slowa_do_kamila(kanal: str, zespol: str, osoba: str) -> list[str]:
    """Ostatnie słowa tej osoby do Kamila z każdej rozmowy, od najnowszych."""
    z = ZdarzenieRozmowy
    with sesja() as s:
        return list(
            s.scalars(
                select(z.tekst)
                .where(
                    z.kanal == kanal,
                    z.zespol == zespol,
                    z.autor == osoba,
                    z.od_kamila.is_(False),
                    z.tekst.is_not(None),
                )
                .order_by(z.id.desc())
                .limit(10)
            )
        )


def _po_angielsku(client: WebClient, m: Miejsce, osoba: str, wskazana: str, jej: bool, u: dict | None = None) -> bool:
    """Język osoby, która oddaje: jej słowa do Kamila tutaj i gdzie indziej, potem jej własna wiadomość. Cudza treść
    liczy się tylko u kogoś, kto ma Slacka po angielsku. Język wybrany w ustawieniach ma pierwszeństwo."""
    if (wybrany := jezyk_wybrany.wybrany(f"{m.kanal}:{m.zespol}:{osoba}")) is not None:
        return wybrany
    with sesja() as s:
        slowa = dziennik.slowa_osoby(s, m, osoba)
    slowa += _slowa_do_kamila(m.kanal, m.zespol, osoba)
    if slowa or jej:
        return pisze_po_angielsku([*slowa, wskazana] if jej else slowa)
    u = _osoba(client, osoba) if u is None else u
    return str(u.get("locale") or "").startswith("en") and pisze_po_angielsku([wskazana])


# --- wspólne dla emotki i okna ------------------------------------------------------------------------------------------------
@dataclass
class _Oddana:
    """Wskazana wiadomość i kto ją oddaje."""

    miejsce: Miejsce
    osoba: str
    wiadomosc: str
    tresc: str
    autor: str
    en: bool
    zamknieta: bool


def _zamknieta(rozmowa: Rozmowa, kanal: str) -> bool:
    """Bez odpowiedzi Slacka traktujemy kanał jak zamknięty: wiedza z niego nie wychodzi dalej."""
    try:
        return rozmowa.kanal.zamknieta(kanal) is not False
    except Exception:  # noqa: BLE001
        log.info("nie wiem, czy kanał jest zamknięty", exc_info=True)
        return True


def _czeka_na_zgode(rozmowa: Rozmowa, miejsce: Miejsce, osoba: str) -> bool:
    """Zlecenie tej osoby zobaczy najpierw właściciel Kamila (karta w zespole)."""
    prosba = getattr(rozmowa.wykonawca, "prosba", None)
    return bool(prosba and prosba(Zlecenie(miejsce=miejsce, zlecajacy=osoba, tekst="", historia=[], prywatna=False)))


def _zlecenie(rozmowa: Rozmowa, o: _Oddana, od: str, wlasne: str = "", nr: str | None = None) -> tuple[Zlecenie, dict]:
    """Zlecenie w wątku wskazanej wiadomości i to, co trzeba cofnąć, gdy osoba się rozmyśli."""
    m, prywatna = o.miejsce, o.miejsce.rozmowa.startswith("D")
    pokaz = not (o.zamknieta and _czeka_na_zgode(rozmowa, m, o.osoba))
    tekst = oddaj.polecenie(o.en, o.autor, o.tresc, wlasne=wlasne, z_trescia=pokaz)
    with sesja() as s:
        prowadzi = dziennik.zlecajacy(s, m)
        granica = prowadzi != o.osoba and not prywatna and oddaj.zacznij_od(s, m, o.osoba, od)
        dziennik.prowadz(s, m, o.osoba, zamkniety=o.zamknieta or prywatna)
        zl = zlecenie_w_watku(
            s, m, o.osoba, nr, tekst, prywatna, slowa=wlasne, zamknieta=o.zamknieta, przyjeto=time.time()
        )
    return zl, {"nowy_watek": prowadzi is None, "nowa_granica": granica}


def _do_pracy_w_toku(rozmowa: Rozmowa, o: _Oddana, wlasne: str = "") -> tuple[int, str] | None:
    """Ta osoba ma już zlecenie w tym wątku: wiadomość trafia do niego. Zwraca numer i odpowiedź dla osoby."""
    k = kolejka.aktywna() if rozmowa.przez_kolejke() else None
    id_ = k.w_watku(o.miejsce, o.osoba) if k is not None else None
    if id_ is None:
        return None
    odp = k.dopisz(id_, Zmiana(oddaj.polecenie(o.en, o.autor, o.tresc, wlasne=wlasne), slowa=wlasne))
    if odp is None:
        return None
    k.oznacz(id_, rozmowa, o.miejsce, o.wiadomosc)
    return id_, odp


# --- emotka -------------------------------------------------------------------------------------------------------------------
def reakcja(rozmowa: Rozmowa, event: dict, zespol: str, *, dodana: bool) -> None:
    """Emotka przy wiadomości. Inne emotki znaczą to co dotąd (obsługuje je rdzeń rozmowy)."""
    gdzie, osoba = event.get("item") or {}, event.get("user") or ""
    if gdzie.get("type") != "message" or not osoba or not gdzie.get("channel") or not gdzie.get("ts"):
        return
    nazwa = oddaj.nazwa_emotki(event.get("reaction"))
    kl = oddaj.klucz(KANAL, zespol, gdzie["channel"], gdzie["ts"])
    od = str(event.get("event_ts") or f"{time.time():.6f}")
    m = Miejsce(KANAL, zespol, gdzie["channel"], gdzie["ts"])
    if dodana and nazwa == oddaj.emotka(KANAL):
        z = oddaj.Zajecie(kl, osoba, nazwa, od, time.time())
        rozmowa.uruchom(lambda: _dodana(rozmowa, m, z, event.get("item_user")))
    elif not dodana:
        # Od razu, nie w tle: zdjęcie ma zdążyć przed startem pracy.
        oddaj.zapamietaj_zdjecie(kl, osoba, od)
        z = oddaj.zajecie(kl)
        if z is not None and (z.osoba, z.emotka) == (osoba, nazwa) and oddaj.czas(z.zdarzenie) <= oddaj.czas(od):
            _zdjeta(rozmowa, m, z)


def _powiedz(rozmowa: Rozmowa, m: Miejsce, osoba: str, tekst: str, en: bool | None = None, watek: str = "") -> None:
    """Tylko dla tej osoby. W wątku tylko wtedy, gdy ten już istnieje: inaczej Slack nic by nie pokazał."""
    if not tekst:
        return
    jezyk = None if en is None else slowa_kart.Lista(en)
    slack._tylko_dla(rozmowa.kanal.client, m.rozmowa, f"{KANAL}:{m.zespol}:{osoba}", watek or None, tekst, jezyk)


def _dodana(rozmowa: Rozmowa, m: Miejsce, z: oddaj.Zajecie, autor: str | None) -> None:
    client, ja = rozmowa.kanal.client, rozmowa.kanal._ja()
    if z.osoba == ja or oddaj.odwolane(z.klucz, z.osoba, z.zdarzenie):
        return
    if m.rozmowa.startswith("D") or (ja and autor == ja):
        _powiedz(rozmowa, m, z.osoba, W_PRYWATNEJ if m.rozmowa.startswith("D") else MOJA)
        return
    kto = _osoba(client, z.osoba)
    if kto.get("is_bot"):
        return
    if (stare := oddaj.zajmij(z)) is not None:
        if stare.zdarzenie != z.zdarzenie:  # to samo zdarzenie Slack po prostu ponowił
            _powiedz(rozmowa, m, z.osoba, JUZ_MAM)
        return
    try:
        w = _znajdz(client, m.rozmowa, m.watek)
        if w is None:
            raise LookupError("Slack nie pokazał wiadomości")
        m = Miejsce(KANAL, m.zespol, m.rozmowa, w.get("thread_ts") or w["ts"])
        tekst = tresc(w, ja)
        o = _Oddana(
            miejsce=m,
            osoba=z.osoba,
            wiadomosc=w["ts"],
            tresc=tekst,
            autor=_nazwa(client, w),
            en=_po_angielsku(client, m, z.osoba, tekst, w.get("user") == z.osoba, kto),
            zamknieta=_zamknieta(rozmowa, m.rozmowa),
        )
        with oddaj.blokada:
            if not oddaj.aktualne(z):
                return
            if dopisane := _do_pracy_w_toku(rozmowa, o):
                oddaj.zmien(z, zlecenie=dopisane[0], dopisane=True, watek=m.watek)
            else:
                z, zl, k = _przygotuj(rozmowa, o, z)
        if dopisane:
            _powiedz(rozmowa, m, z.osoba, dopisane[1], o.en, m.watek)
            return
    except Exception:
        log.exception("wiadomość oddana Kamilowi")
        if oddaj.aktualne(z):
            _cofnij(m, oddaj.zajecie(z.klucz) or z)
            _powiedz(rozmowa, m, z.osoba, BRAK_DROGI)
        return
    time.sleep(oddaj.CHWILA_S)  # czas na zdjęcie emotki
    if k is not None:
        k.pusc_wstrzymane(z.zlecenie, rozmowa, zl)  # bez skutku, gdy zdjęcie emotki zabrało zlecenie z kolejki
        return
    with oddaj.blokada:
        if not oddaj.aktualne(z):
            return
        oddaj.zmien(z, zlecenie=0)
    rozmowa._zlec(zl, o.wiadomosc)


def _przygotuj(rozmowa: Rozmowa, o: _Oddana, z: oddaj.Zajecie) -> tuple:
    """Zlecenie zapisane, ale jeszcze wstrzymane: przetrwa restart, a zdjęcie emotki może je zabrać."""
    zl, cofniecie = _zlecenie(rozmowa, o, z.zdarzenie)
    k = kolejka.aktywna() if rozmowa.przez_kolejke() else None
    z = oddaj.zmien(z, watek=o.miejsce.watek, **cofniecie)
    if k is not None:
        z = oddaj.zmien(z, zlecenie=k.dodaj(rozmowa, zl, o.wiadomosc, wstrzymane_na=oddaj.CHWILA_S + 10))
    return z, zl, k


def _cofnij(m: Miejsce, z: oddaj.Zajecie) -> None:
    """Praca nie ruszyła: wątek nie jest już prowadzony przez Kamila, a wiadomość można oddać jeszcze raz."""
    with sesja() as s:
        if z.nowa_granica:
            oddaj.cofnij_poczatek(s, m, z.osoba)
        if z.nowy_watek:
            s.execute(
                delete(ProwadzonyWatek).where(
                    ProwadzonyWatek.kanal == m.kanal,
                    ProwadzonyWatek.zespol == m.zespol,
                    ProwadzonyWatek.rozmowa == m.rozmowa,
                    ProwadzonyWatek.watek == m.watek,
                    ProwadzonyWatek.zlecajacy == z.osoba,
                )
            )
    oddaj.zwolnij(z.klucz)


def _zdjeta(rozmowa: Rozmowa, m: Miejsce, z: oddaj.Zajecie) -> None:
    k = kolejka.aktywna() if rozmowa.przez_kolejke() else None
    m = Miejsce(m.kanal, m.zespol, m.rozmowa, z.watek or m.watek)
    with oddaj.blokada:
        z = oddaj.zajecie(z.klucz) or z
        zabrane = z.zlecenie is None or (
            not z.dopisane and k is not None and z.zlecenie and k.zabierz_wstrzymane(z.zlecenie) is not None
        )
        if zabrane:
            _cofnij(m, z)
    if zabrane:
        rozmowa.uruchom(lambda: _powiedz(rozmowa, m, z.osoba, ODWOLANE))
    elif k is not None and z.zlecenie and k.w_watku(m, z.osoba) == z.zlecenie:
        rozmowa.uruchom(
            lambda: _powiedz(rozmowa, m, z.osoba, JUZ_DOPISANE if z.dopisane else JUZ_PRACUJE, watek=m.watek)
        )


# --- menu wiadomości i okno ---------------------------------------------------------------------------------------------------
def _meta(**pola: object) -> str:
    """Dane okna do 3000 znaków: skracamy tylko treść wiadomości (pełną Kamil czyta ze Slacka, gdy jest na kanale)."""
    while len(zapis := json.dumps(pola, ensure_ascii=False)) > MAX_META:
        t = str(pola.get("tresc") or "")
        if not t:
            break
        pola["tresc"], pola["skrocona"] = t[: max(0, len(t) - (len(zapis) - MAX_META) - 1)], True
    return zapis


def _miedzy_ludzmi(kanal: dict) -> bool:
    """Rozmowa prywatna dwóch albo kilku osób: Kamila nie da się do niej dodać przez /invite."""
    return str(kanal.get("id") or "").startswith("D") or str(kanal.get("name") or "").startswith("mpdm-")


def _jest_na_kanale(client: WebClient, rozmowa: str) -> bool | None:
    """None: Slack nie odpowiedział, więc niczego nie zmieniamy w oknie."""
    try:
        if rozmowa.startswith("D"):
            # Opis rozmowy prywatnej wymaga im:read, którego Kamil nie ma. Czytać może tylko własne rozmowy z ludźmi.
            client.conversations_history(channel=rozmowa, limit=1)
            return True
        k = client.conversations_info(channel=rozmowa).get("channel") or {}
    except SlackApiError as e:
        return False if e.response.get("error") in NIE_MA_MNIE else None
    except Exception:  # noqa: BLE001
        log.info("czy Kamil jest na kanale", exc_info=True)
        return None
    return bool(k.get("is_member") or k.get("is_im") or k.get("is_mpim"))


def okno(
    en: bool,
    meta: str,
    autor: str,
    poczatek: str,
    *,
    gdzie: str | None = None,
    nie_ma_mnie: bool = False,
    miedzy_ludzmi: bool = False,
) -> dict:
    """Formularz. `gdzie`: miejsce odpowiedzi jest już jasne, więc o nie nie pytamy. `miedzy_ludzmi`: rozmowa prywatna."""
    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))

    def napis(t: str) -> dict:
        return {"type": "plain_text", "text": t}

    cytat = _skrot(" ".join(poczatek.split()), 200)
    opis = f"*{slack._mrkdwn(autor)}*: {cytat}" if autor else cytat
    bloki: list[dict] = [{"type": "context", "elements": [{"type": "mrkdwn", "text": opis or "…"}]}]
    if nie_ma_mnie:
        co_dalej = (
            j(
                "Nie ma mnie w tej rozmowie prywatnej, więc widzę tylko tę wiadomość, bez reszty rozmowy i plików. "
                "Odpiszę Ci prywatnie. Jeśli ważne jest coś jeszcze, dopisz to poniżej."
            )
            if miedzy_ludzmi
            else j(
                "Nie ma mnie na tym kanale, więc widzę tylko tę wiadomość, bez wątku i plików, i odpiszę Ci prywatnie. "
                "Chcesz, żebym zobaczył resztę i odpisał tutaj? Zamknij to okno, wpisz na kanale /invite, wybierz mnie "
                "z listy i oddaj mi wiadomość jeszcze raz."
            )
        )
        bloki.append({"type": "section", "text": napis(co_dalej)})
    bloki.append(
        {
            "type": "input",
            "block_id": POLE_CO,
            "optional": True,
            "label": napis(j("Co mam z tym zrobić?")),
            "hint": napis(j("Puste pole też jest w porządku: zrobię to, co wynika z wiadomości, albo zapytam.")),
            "element": {
                "type": "plain_text_input",
                "action_id": POLE_CO,
                "multiline": True,
                "max_length": 3000,
                "placeholder": napis(j("np. przygotuj odpowiedź z ceną i terminem")),
            },
        }
    )
    if gdzie is None:
        wybory = [
            {"text": napis(j("W tym wątku")), "value": W_WATKU},
            {"text": napis(j("Prywatnie do mnie")), "value": PRYWATNIE},
        ]
        bloki.append(
            {
                "type": "input",
                "block_id": POLE_GDZIE,
                "label": napis(j("Gdzie mam odpisać?")),
                "element": {
                    "type": "radio_buttons",
                    "action_id": POLE_GDZIE,
                    "options": wybory,
                    "initial_option": wybory[0],
                },
            }
        )
    return {
        "type": "modal",
        "callback_id": OKNO,
        "private_metadata": meta,
        "title": napis(j("Oddaj Kamilowi")),
        "submit": napis(j("Oddaj")),
        "close": napis(j("Anuluj")),
        "blocks": bloki,
    }


def _otworz(rozmowa: Rozmowa, client: WebClient, body: dict) -> None:
    zespol, osoba, _ = slack._kto(body)
    w, kanal = body.get("message") or {}, (body.get("channel") or {}).get("id") or ""
    ts = w.get("ts") or body.get("message_ts") or ""
    if not (osoba and kanal and ts and body.get("trigger_id")):
        return
    watek = w.get("thread_ts") or ts
    tekst, jej = tresc(w, rozmowa.kanal._ja()), w.get("user") == osoba
    en = _po_angielsku(client, Miejsce(KANAL, zespol, kanal, watek), osoba, tekst, jej)
    autor = _nazwa(client, w)
    pola = {"kanal": kanal, "watek": watek, "ts": ts, "autor": autor, "pliki": len(_pliki(w)), "en": en}
    pola |= {"adres": body.get("response_url") or "", "tresc": tekst}
    if ludzie := _miedzy_ludzmi(body["channel"]):
        pola["ludzie"] = True
    if not nowosci.wlaczona("menu"):  # pozycja menu stoi w ustawieniach aplikacji Slacka, więc widać ją mimo wyłączenia
        _odpowiedz_z_menu(rozmowa, pola, zespol, osoba, WYLACZONE)
        return
    try:
        v = client.views_open(trigger_id=body["trigger_id"], view=okno(en, _meta(**pola), autor, tekst))
    except Exception:  # noqa: BLE001  # minęły 3 sekundy albo Slack nie odpowiada: człowiek nie zostaje bez słowa
        log.info("okno „Oddaj Kamilowi” się nie otworzyło", exc_info=True)
        _odpowiedz_z_menu(rozmowa, pola, zespol, osoba, NIE_WYSZLO)
        return
    # Slack daje na otwarcie okna 3 sekundy, więc to, czy Kamil jest na kanale, sprawdzamy już po otwarciu.
    jest = _jest_na_kanale(client, kanal)
    gdzie = PRYWATNIE if jest is False else W_WATKU if jest and kanal.startswith("D") else None
    if gdzie is None:
        return
    nowe = okno(
        en, _meta(**pola, gdzie=gdzie), autor, tekst, gdzie=gdzie, nie_ma_mnie=jest is False, miedzy_ludzmi=ludzie
    )
    okienko = v.get("view") or {}
    try:
        client.views_update(view_id=okienko.get("id"), hash=okienko.get("hash"), view=nowe)
    except SlackApiError as e:  # osoba zdążyła wysłać albo zamknąć okno
        log.info("okno „Oddaj Kamilowi”: %s", e.response.get("error"))


def _odpowiedz_z_menu(rozmowa: Rozmowa, meta: dict, zespol: str, osoba: str, tekst: str) -> None:
    """Tylko dla osoby, przy wiadomości. Adres ze Slacka działa też na kanale, na którym Kamila nie ma."""
    en = bool(meta.get("en"))
    adres = str(meta.get("adres") or "")
    if adres.startswith("https://hooks.slack.com/"):
        try:
            zdanie = slowa_kart.w_jezyku(slowa_kart.Lista(en))(tekst)
            r = WebhookClient(adres).send(text=zdanie, response_type="ephemeral", replace_original=False)
            if r.status_code == 200:
                return
        except Exception:  # noqa: BLE001
            log.info("odpowiedź z menu wiadomości", exc_info=True)
    _powiedz(rozmowa, Miejsce(KANAL, zespol, meta["kanal"], meta["watek"]), osoba, tekst, en)


def _z_okna(rozmowa: Rozmowa, meta: dict, zespol: str, osoba: str, wlasne: str, gdzie: str, okno_id: str) -> None:
    kl = oddaj.klucz(KANAL, zespol, "okno", okno_id)
    z = oddaj.Zajecie(kl, osoba, "", okno_id, time.time())
    if oddaj.zajmij(z) is not None:
        return  # drugie kliknięcie albo ponowione zdarzenie
    try:
        (_prywatnie if gdzie == PRYWATNIE else _w_watku)(rozmowa, meta, zespol, osoba, wlasne)
        oddaj.zmien(z, zlecenie=0)
    except Exception as e:
        log.exception("wiadomość oddana Kamilowi z menu")
        oddaj.zwolnij(kl)
        kod = e.response.get("error") if isinstance(e, SlackApiError) else ""
        nie_ma = NIE_MA_W_PRYWATNEJ if meta.get("ludzie") else NIE_MA_TU
        _odpowiedz_z_menu(rozmowa, meta, zespol, osoba, nie_ma if kod in NIE_MA_MNIE else NIE_WYSZLO)


def _wolno_wiecej(rozmowa: Rozmowa, kanal: str, osoba: str) -> bool:
    """Czy osoba nadal czyta tę rozmowę. Okno może stać otwarte długo, a ona w tym czasie wyjść z zamkniętego kanału:
    wtedy zna tylko to, co ma w oknie. Bez odpowiedzi Slacka: wyjątek."""
    from openkamil.kanaly.slack_szukaj import _czlonek

    if kanal.startswith("D") or not _zamknieta(rozmowa, kanal):
        return True
    return _czlonek(rozmowa.kanal.client, kanal, osoba)


def _pelna(rozmowa: Rozmowa, meta: dict) -> dict | None:
    """Wiadomość prosto ze Slacka. None: Kamila tam nie ma albo Slack nie odpowiada; zostaje treść z okna."""
    try:
        return _znajdz(rozmowa.kanal.client, meta["kanal"], meta["ts"])
    except Exception:  # noqa: BLE001
        log.info("pełna treść oddanej wiadomości", exc_info=True)
        return None


def _jezyk_z_okna(meta: dict, zespol: str, osoba: str, wlasne: str) -> bool:
    """Język po wysłaniu okna: to, co osoba w nim dopisała, a bez dopisku ten, w którym okno było."""
    return jezyk_wybrany.albo(
        f"{KANAL}:{zespol}:{osoba}", lambda: pisze_po_angielsku([wlasne]) if wlasne else bool(meta.get("en"))
    )


def _w_watku(rozmowa: Rozmowa, meta: dict, zespol: str, osoba: str, wlasne: str) -> None:
    if not _wolno_wiecej(rozmowa, meta["kanal"], osoba):
        _odpowiedz_z_menu(rozmowa, meta, zespol, osoba, NIE_JESTES)
        return
    w = _pelna(rozmowa, meta)
    m = Miejsce(KANAL, zespol, meta["kanal"], meta["watek"])
    prywatna = m.rozmowa.startswith("D")
    o = _Oddana(
        miejsce=m,
        osoba=osoba,
        wiadomosc=meta["ts"],
        tresc=tresc(w, rozmowa.kanal._ja()) if w else _z_meta(meta),
        autor=meta.get("autor") or "",
        en=_jezyk_z_okna(meta, zespol, osoba, wlasne),
        zamknieta=not prywatna and _zamknieta(rozmowa, m.rozmowa),
    )
    j = slowa_kart.w_jezyku(slowa_kart.Lista(o.en))
    nota = j("{} oddaje mi tę wiadomość.", f"<@{osoba}>")
    if wlasne:
        # Prośba osoby zostaje w wątku: zespół widzi, o co chodzi, a Kamil ma ją w historii.
        nota += "\n" + _cytat(wlasne, 500)
    od = f"{time.time():.6f}"
    if (nr := rozmowa._odpisz_krotko(m, nota)) is None:
        raise RuntimeError("Slack nie przyjął wiadomości w wątku")
    if (dopisane := _do_pracy_w_toku(rozmowa, o, wlasne)) is not None:
        _powiedz(rozmowa, m, osoba, dopisane[1], o.en, m.watek)
        return
    zl, _ = _zlecenie(rozmowa, o, od, wlasne, nr)
    rozmowa._zlec(zl, o.wiadomosc)


def _z_meta(meta: dict) -> str:
    t = str(meta.get("tresc") or "")
    if meta.get("skrocona"):
        t += " […the message was longer]" if meta.get("en") else " […dalej była jeszcze treść]"
    return t


def _prywatnie(rozmowa: Rozmowa, meta: dict, zespol: str, osoba: str, wlasne: str) -> None:
    """Wynik wraca tylko do tej osoby: nowy wątek w rozmowie prywatnej, z kopią wiadomości, wątku i plików."""
    client, ja, zrodlo = rozmowa.kanal.client, rozmowa.kanal._ja(), Miejsce(KANAL, zespol, meta["kanal"], meta["watek"])
    try:
        wolno = _wolno_wiecej(rozmowa, zrodlo.rozmowa, osoba)
    except Exception:  # noqa: BLE001  (Kamila tam nie ma albo Slack nie odpowiada: zostaje treść z okna)
        log.info("nie wiem, czy osoba jest na kanale oddanej wiadomości", exc_info=True)
        wolno = None
    w = _pelna(rozmowa, meta) if wolno else None
    caly = tresc(w, ja) if w else _z_meta(meta)
    en = _jezyk_z_okna(meta, zespol, osoba, wlasne)
    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))
    watek, pliki, uwagi = "", None, []
    if w is not None:
        watek, pliki, uwagi = _z_watku(rozmowa, zrodlo, osoba, ja)
    elif wolno is False:
        uwagi = [j("Nie ma Cię już na tamtym kanale, więc biorę tylko tę wiadomość, bez reszty wątku i plików.")]
    else:
        if meta.get("pliki"):
            uwagi = [j("Nie ma mnie w tamtej rozmowie, więc nie widzę plików z tej wiadomości. Wyślij mi je tutaj.")]
        if meta["watek"] != meta["ts"]:
            uwagi.append(j("Widzę tylko tę wiadomość, bez reszty wątku. Jeśli jest ważna, wklej ją tutaj."))
    nota = "\n".join(
        [
            j("Biorę tę wiadomość z {} i odpiszę Ci tutaj.", f"<#{zrodlo.rozmowa}>")
            if not (meta.get("ludzie") or zrodlo.rozmowa.startswith("D"))
            else j("Biorę tę wiadomość i odpiszę Ci tutaj."),
            _cytat(caly, 2500),
            *uwagi,
        ]
    )
    r = client.chat_postMessage(channel=slack.rozmowa_prywatna(client, osoba), text=nota, **slack.BEZ_PODGLADOW)
    m = Miejsce(KANAL, zespol, r["channel"], r["ts"])
    autor = meta.get("autor") or ""
    # Kartę widzi właściciel Kamila, a wiadomość jest z rozmowy tej osoby: treść zostaje w jej prywatnym wątku.
    pokaz = not _czeka_na_zgode(rozmowa, m, osoba)
    tekst = oddaj.polecenie(en, autor, caly, wlasne=wlasne, watek=watek, z_trescia=pokaz)
    with sesja() as s:
        dziennik.prowadz(s, m, osoba, zamkniety=True)
        dziennik.dopisz(
            s,
            Zdarzenie(KANAL, zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, m.watek, tekst=nota, od_kamila=True),
            m.watek,
        )
        zl = zlecenie_w_watku(
            s,
            m,
            osoba,
            m.watek,
            tekst,
            True,
            slowa=wlasne,
            zamknieta=True,
            zalaczniki=pliki,
            uwagi=tuple(uwagi) if w is not None else (),
            przyjeto=time.time(),
        )
    rozmowa._zlec(zl, m.watek)


def _z_watku(rozmowa: Rozmowa, m: Miejsce, osoba: str, ja: str | None) -> tuple[str, Path | None, list[str]]:
    """Kopia wątku (tekst i pliki), bo praca idzie w innej rozmowie. Zwraca też uwagi o plikach."""
    client = rozmowa.kanal.client
    try:
        wiad = slack.wiadomosci_watku(client, m)
    except SlackApiError:
        log.info("wątek oddanej wiadomości", exc_info=True)
        return "", None, []
    nazwy: dict[str, str] = {}
    linie = []
    for w in wiad if len(wiad) > 1 else []:
        kto = "Kamil" if ja and w.get("user") == ja else ""
        if not kto:
            id_ = str(w.get("user") or w.get("bot_id") or "")
            kto = nazwy.setdefault(id_, "") or _nazwa(client, w) or "?"
            nazwy[id_] = kto
        linie.append(f"[{kto}] {tresc(w, ja)}")
    tekst = "\n".join(linie)
    if len(tekst) > MAX_WATEK:  # koniec rozmowy mówi więcej niż początek
        tekst = "[…]\n" + tekst[-MAX_WATEK:]
    pliki = slack._wiadomosci_z_plikami(client, m, osoba, False, wiad)
    if not pliki:
        return tekst, None, []
    _posprzataj()
    # Zegar Windowsa stoi nawet 15 ms, więc sam czas nie rozróżni dwóch osób oddających sprawę naraz.
    katalog = ustawienia().katalog_danych / KATALOG / f"{time.time_ns()}-{secrets.token_hex(4)}"
    katalog.mkdir(parents=True, mode=0o700)
    _, uwagi = slack.zapisz_pliki(pliki, katalog, client.token or "")
    return tekst, katalog, uwagi


def _posprzataj() -> None:
    """Kopie plików żyją tyle, co praca nad nimi; tydzień wystarcza też na czekanie na zgodę i restart."""
    korzen = ustawienia().katalog_danych / KATALOG
    for k in korzen.iterdir() if korzen.is_dir() else ():
        if k.is_dir() and not k.is_symlink() and time.time() - k.stat().st_mtime > TRZYMAJ_S:
            shutil.rmtree(k, ignore_errors=True)


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.shortcut(SKROT)
    def oddaj_wiadomosc(ack, body, client):  # noqa: ANN001
        ack()
        _otworz(rozmowa, client, body)

    @app.view(OKNO)
    def okno_wyslane(ack, body, view):  # noqa: ANN001
        ack()  # zamyka okno
        try:
            meta = json.loads(view.get("private_metadata") or "{}")
            wartosci = (view.get("state") or {}).get("values") or {}
            wlasne = ((wartosci.get(POLE_CO) or {}).get(POLE_CO) or {}).get("value") or ""
            wybor = ((wartosci.get(POLE_GDZIE) or {}).get(POLE_GDZIE) or {}).get("selected_option") or {}
            gdzie = meta.get("gdzie") or wybor.get("value") or W_WATKU
            meta["kanal"], meta["watek"], meta["ts"]
        except (ValueError, KeyError, AttributeError):
            log.warning("okno „Oddaj Kamilowi” bez danych wiadomości")
            return
        zespol, osoba, _ = slack._kto(body)
        rozmowa.uruchom(
            lambda: _z_okna(rozmowa, meta, zespol, osoba, wlasne.strip(), gdzie, str(view.get("id") or meta["ts"]))
        )
