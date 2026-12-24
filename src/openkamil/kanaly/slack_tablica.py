"""Żywa tablica w Slacku: jak wygląda, jak się ją wysyła i zmienia, i co robi kliknięcie w pole wyboru.

Co na niej jest, kiedy się odświeża i dlaczego przestaje, wie `tablica.py`. Lista z kolumną „zrobione” to pola wyboru
(najwyżej 10 w bloku, tak pozwala Slack), każda inna to zwykła tabela Slacka."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from slack_sdk.errors import SlackApiError

from openkamil import tablica
from openkamil.db.modele import Tablica
from openkamil.kanaly import slack_wpis
from openkamil.kanaly.slack_format import _ucieknij, _url, na_slacka
from openkamil.kanaly.slack_zbieranie import _cudze, _drobne, _klient, _kod, _przycisk, _tekst
from openkamil.kanaly.slack_zbieranie import znajdz as znajdz_wiadomosc
from openkamil.kanaly.slowa_kart import Lista, Slowa, w_jezyku
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny.pora import strefa_tz
from openkamil.tablica import Koniec, Obraz, Pozycja
from openkamil.zbieranie_slowa import skrot

if TYPE_CHECKING:
    from openkamil.listy import Kolumna

log = logging.getLogger(__name__)

ODHACZ, CALA = "kamil_tablica_odhacz", "kamil_tablica_cala"
W_BLOKU, NAPIS = 10, 75  # tyle pól wyboru i znaków w napisie przyjmuje Slack
W_SEKCJI = 2900
WIERSZY, KOLUMN, ZNAKOW = 99, 20, 9500  # tabela Slacka: 100 wierszy z nagłówkiem, 20 kolumn, 10 000 znaków
KOMORKA = (300, 150, 80, 40)
_ADRES = re.compile(r"^https?://\S+$")

PUSTA = "Lista jest jeszcze pusta. Gdy coś na nią trafi, pokaże się tutaj."
WSZYSTKO = "Wszystko zrobione."
NIE_Z_KANALU = "Odhaczać mogą tylko osoby z tego kanału i z firmy, więc nic nie zmieniłem."
NIE_SPRAWDZE = "Slack nie odpowiada, więc nic nie zmieniłem. Kliknij jeszcze raz za chwilę."
NIE_OTWORZE = "Nie udało się otworzyć całej listy. Kliknij jeszcze raz albo poproś o nią Kamila."
JUZ_NIE = "Ta tablica nie jest już odświeżana."
STOI = "Tablica „{}” ({}) nie jest już odświeżana: {}. Jeśli ma działać dalej, napisz mi, żebym wystawił ją od nowa."

_KONIEC = {
    "message_not_found": "usunieta",
    "channel_not_found": "kanal",
    "not_in_channel": "kanal",
    "is_archived": "kanal",
    "cant_update_message": "zmiany",
    "edit_window_closed": "zmiany",
}


def znacznik(id_: int) -> str:
    return f"kamil_tb0:{id_}"


# --- słowa --------------------------------------------------------------------------------------------------------
def _czysty(t: Tablica, tekst: str) -> str:
    """Treść z listy w jednej linii: wzmianki jako imiona, bez wołania całego kanału."""
    return re.sub(
        r"[ \t\r\n]+", " ", _cudze(slack_wpis.czytelny(t.kto, tekst))
    ).strip()  # twarda spacja w kwocie zostaje


def _dzien(d: date, dzis: date, en: bool) -> str:
    from openkamil.rutyny.narzedzia_rutyn import DNI_SKROT

    rok = "" if d.year == dzis.year else f" {d.year}" if en else f".{d.year}"
    return f"{d:%a} {d.day} {d:%b}{rok}" if en else f"{DNI_SKROT[d.weekday()]} {d:%d.%m}{rok}"


def _chwila(t: Tablica, kiedy: datetime) -> str:
    """Godzina w strefie czytającego; Slack sam zamienia ją na „dzisiaj”."""
    kiedy = kiedy if kiedy.tzinfo else kiedy.replace(tzinfo=UTC)
    lok = kiedy.astimezone(strefa_tz(t.strefa))
    return f"<!date^{int(kiedy.timestamp())}^{{date_short_pretty}}, {{time}}|{lok:%d.%m.%Y, %H:%M}>"


def _nazwa(t: Tablica, p: Pozycja, j: Slowa) -> str:
    return _czysty(t, p.tekst) or j("Pozycja {}", p.nr)


def _przy_niej(t: Tablica, o: Obraz, p: Pozycja, j: Slowa) -> list[str]:
    """Kto i na kiedy, a potem reszta kolumn. Adresy są osobno, bo w napisie pola wyboru nie da się ich kliknąć."""
    czesci = []
    if o.osoba and (p.osoba or not p.zrobione):
        czesci.append(_czysty(t, p.osoba) or j("bez osoby"))
    if p.termin and not p.zrobione:
        czesci.append(j("miało być do: {}" if p.termin < o.dzis else "do: {}", _dzien(p.termin, o.dzis, t.en)))
    for k, v in o.reszta(p):
        if not (w := _czysty(t, tablica.wartosc(k, v, t.en))) or _ADRES.match(w):
            continue
        czesci.append(f"{k.nazwa}: {w}" if k.typ in ("liczba", "kwota", "tak_nie", "data") else w)
    return czesci


def _linki(t: Tablica, o: Obraz, p: Pozycja) -> list[str]:
    return [f"<{_url(str(v))}|{_ucieknij(k.nazwa)}>" for k, v in o.reszta(p) if _ADRES.match(str(v))]


def _linia(t: Tablica, o: Obraz, p: Pozycja, j: Slowa) -> str:
    opis = [_ucieknij(skrot(x, 300)) for x in _przy_niej(t, o, p, j)] + _linki(t, o, p)
    znak = "✓" if p.zrobione else "•"
    return f"{znak} {_ucieknij(skrot(_nazwa(t, p, j), 500))}" + (f" ({' · '.join(opis)})" if opis else "")


def _sekcje(linie: Iterable[str]) -> list[dict]:
    zebrane: list[str] = []
    for x in linie:
        x = x if len(x) <= W_SEKCJI else f"{x[: W_SEKCJI - 1]}…"
        if zebrane and len(zebrane[-1]) + len(x) < W_SEKCJI:
            zebrane[-1] += f"\n{x}"
        else:
            zebrane.append(x)
    return [_tekst(x) for x in zebrane]


# --- wygląd -------------------------------------------------------------------------------------------------------
def _pola(
    t: Tablica, o: Obraz, pozycje: Sequence[Pozycja], j: Slowa, akcja: str = ODHACZ, przed: str = "kamil_tb"
) -> list[dict]:
    bloki = []
    for i in range(0, len(pozycje), W_BLOKU):
        czesc = pozycje[i : i + W_BLOKU]
        opcje = {}
        for p in czesc:
            opcja = {"text": {"type": "plain_text", "text": skrot(_nazwa(t, p, j), NAPIS)}, "value": str(p.nr)}
            if opis := " · ".join(_przy_niej(t, o, p, j)):
                opcja["description"] = {"type": "plain_text", "text": skrot(opis, NAPIS)}
            opcje[p.nr] = opcja
        pole = {"type": "checkboxes", "action_id": akcja, "options": list(opcje.values())}
        if zrobione := [opcje[p.nr] for p in czesc if p.zrobione]:
            pole["initial_options"] = zrobione
        # Stan pól w numerze bloku: po kliknięciu widać, co osoba miała przed sobą, także na starej wersji tablicy.
        stan = ",".join(f"{p.nr}{'x' if p.zrobione else ''}" for p in czesc)
        bloki.append({"type": "actions", "block_id": f"{przed}:{t.id}:{t.wersja}:{stan}", "elements": [pole]})
    return bloki


def _ze_znacznika(block_id: str, przed: str = "kamil_tb") -> tuple[int, int, dict[int, bool]] | None:
    """(numer tablicy, wersja, {wiersz: czy był zrobiony})"""
    m = re.fullmatch(rf"{przed}:(\d+):(\d+):([\dx,]+)", block_id)
    if m is None:
        return None
    return int(m[1]), int(m[2]), {int(x.rstrip("x")): x.endswith("x") for x in m[3].split(",")}


def _niepelna(t: Tablica, o: Obraz, j: Slowa) -> bool:
    """Czy na samej tablicy czegoś brakuje: wtedy jest przycisk do całości."""
    if len(o.otwarte) > tablica.OTWARTYCH or len(o.zrobione) > tablica.OSTATNICH:
        return True
    return any(
        len(_nazwa(t, p, j)) > NAPIS or len(" · ".join(_przy_niej(t, o, p, j))) > NAPIS or _linki(t, o, p)
        for p in o.pozycje
    )


def _zadania(t: Tablica, o: Obraz, j: Slowa, *, klikane: bool) -> list[dict]:
    def rysuj(pozycje: Sequence[Pozycja]) -> list[dict]:
        return _pola(t, o, pozycje, j) if klikane else _sekcje(_linia(t, o, p, j) for p in pozycje)

    otwarte, zrobione, bloki = o.otwarte, o.zrobione, []
    for nazwa, ile, pozycje in o.grupy():
        bloki += [_tekst(f"*{j(nazwa)}* ({ile})"), *rysuj(pozycje)]
    if o.pozycje and not otwarte:
        bloki.append(_tekst(j(WSZYSTKO)))
    if zrobione:
        bloki += [_tekst(f"*{j('Ostatnio zrobione')}*"), *rysuj(zrobione[: tablica.OSTATNICH])]
    if len(otwarte) > tablica.OTWARTYCH:
        bloki.append(_drobne(j("Tu widać {} najpilniejszych z {}.", tablica.OTWARTYCH, len(otwarte))))
    if klikane and _niepelna(t, o, j):
        napis = j("Cała lista ({})", len(o.pozycje))
        bloki.append({"type": "actions", "elements": [_przycisk(CALA, str(t.id), napis)]})
    return bloki


def _komorka(t: Tablica, k: Kolumna, v: object, ile: int) -> tuple[dict, int]:
    x = _czysty(t, tablica.wartosc(k, v, t.en))
    if _ADRES.match(x):
        napis = skrot(re.sub(r"^https?://(?:www\.)?", "", x), 40)
        link = {"type": "link", "url": x, "text": napis}
        return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [link]}]}, len(x)
    x = skrot(x, ile) or "–"
    return {"type": "raw_text", "text": x}, len(x)


def _tabela(t: Tablica, o: Obraz, j: Slowa) -> list[dict]:
    """Najnowsze wiersze, w kolejności z listy. Za długa: najpierw krótsze komórki, potem mniej wierszy."""
    ks = o.kolumny[:KOLUMN]
    naglowek = [{"type": "raw_text", "text": k.nazwa} for k in ks]
    wybrane = o.pozycje[-WIERSZY:]
    for ile in KOMORKA:
        wiersze, znakow = [], [sum(len(k.nazwa) for k in ks)]
        for p in wybrane:
            komorki = [_komorka(t, k, v, ile) for k, v in zip(ks, p.wartosci, strict=False)]
            wiersze.append([k for k, _ in komorki])
            znakow.append(sum(n for _, n in komorki))
        if sum(znakow) <= ZNAKOW:
            break
    while sum(znakow) > ZNAKOW and len(wiersze) > 1:
        del wiersze[0], znakow[1]
    ustawienia = [{"align": "right" if k.typ in ("liczba", "kwota") else "left", "is_wrapped": True} for k in ks]
    bloki: list[dict] = [{"type": "table", "rows": [naglowek, *wiersze], "column_settings": ustawienia}]
    if len(wiersze) < len(o.pozycje):
        ile_nr = (len(wiersze), len(o.pozycje))
        bloki.append(_drobne(j("Tu widać {} ostatnich pozycji z {}. O resztę zapytaj Kamila.", *ile_nr)))
    return bloki


def _bez_tabeli(t: Tablica, o: Obraz, j: Slowa) -> list[dict]:
    """Slack, który nie zna jeszcze tabel."""
    linie = []
    for p in o.pozycje[-WIERSZY:]:
        pary = [(k.nazwa, _czysty(t, tablica.wartosc(k, v, t.en))) for k, v in zip(o.kolumny, p.wartosci, strict=True)]
        linie.append("• " + " · ".join(f"{_ucieknij(n)}: {_ucieknij(skrot(v, 150))}" for n, v in pary if v))
    return _sekcje(linie)[:40]


def _podsumowanie(o: Obraz, j: Slowa) -> str:
    if not o.pozycje:
        return j(PUSTA)
    if not o.odhaczanie:
        return ""
    t = f"*{j('Zrobione: {} z {}', len(o.zrobione), len(o.pozycje))}*"
    return f"{t} · {j('po terminie: {}', o.po_terminie)}" if o.po_terminie else t


def bloki(t: Tablica, o: Obraz, teraz: datetime, *, zywa: bool = True, tabela: bool = True) -> list[dict]:
    j = w_jezyku(Lista(t.en))
    wynik: list[dict] = [_naglowek(t)]
    wstep = na_slacka(_cudze(slack_wpis.czytelny(t.kto, t.wstep))) if t.wstep else ""
    if gora := "\n".join(x for x in (wstep, _podsumowanie(o, j)) if x):
        wynik.append(_tekst(gora))
    if o.odhaczanie:
        wynik += _zadania(t, o, j, klikane=zywa)
    elif o.pozycje:
        wynik += _tabela(t, o, j) if tabela else _bez_tabeli(t, o, j)
    lista = _ucieknij(o.lista)
    if zywa:
        wynik.append(_drobne(j("Odświeżone: {} · Dane: lista „{}” u Kamila", _chwila(t, teraz), lista)))
    else:
        wynik.append(_drobne(j("Stan z: {} · Dane: lista „{}” · Nie jest już odświeżana", _chwila(t, teraz), lista)))
    return wynik


def _naglowek(t: Tablica) -> dict:
    return {"type": "header", "block_id": znacznik(t.id), "text": {"type": "plain_text", "text": t.tytul[:150]}}


# --- wysyłanie ----------------------------------------------------------------------------------------------------
def _z_tabela(t: Tablica, o: Obraz, teraz: datetime, wyslij: Any, **jak: Any) -> Any:
    tresc = {"text": t.tytul}  # sam tytuł: to on idzie do powiadomienia, a treść i tak się zmienia
    try:
        return wyslij(**tresc, blocks=bloki(t, o, teraz, **jak))
    except SlackApiError as e:
        if _kod(e) not in ("invalid_blocks", "invalid_blocks_format") or o.odhaczanie or not o.pozycje:
            raise
        log.warning("tablica %s: Slack nie przyjął tabeli, idzie tekst", t.id)
        return wyslij(**tresc, blocks=bloki(t, o, teraz, tabela=False, **jak))


def _miejsce(t: Tablica) -> Miejsce:
    return Miejsce("slack", t.zespol, t.rozmowa, "")


def obcy(t: Tablica) -> bool:
    """Czy na kanale są osoby spoza firmy. Bez połączenia albo odpowiedzi: wyjątek, więc tablica czeka, a nie znika."""
    from openkamil.kanaly.zewnetrzne import _slack_obcy

    _klient(t.zespol)
    try:
        return _slack_obcy(_miejsce(t), t.kto.split(":", 2)[-1], znana=True)
    except SlackApiError as e:
        if powod := _KONIEC.get(_kod(e)):
            raise Koniec(powod, slack_wpis._BLEDY.get(_kod(e), "")) from None
        raise


def wyslij(t: Tablica, o: Obraz, teraz: datetime) -> str:
    from openkamil.kanaly.slack import BEZ_PODGLADOW

    client = _klient(t.zespol)
    try:
        w = _z_tabela(t, o, teraz, lambda **p: client.chat_postMessage(channel=t.rozmowa, **p, **BEZ_PODGLADOW))
    except SlackApiError as e:
        if (kod := _kod(e)) in slack_wpis._NIEPEWNE or kod == "ratelimited":
            raise
        log.warning("tablica %s: %s", t.id, kod)
        raise Koniec("kanal", slack_wpis._BLEDY.get(kod, "Slack nie przyjął tablicy. Nic nie wystawiłem.")) from None
    return str(w["ts"])


def popraw(t: Tablica, o: Obraz, teraz: datetime, *, zywa: bool = True) -> None:
    client = _klient(t.zespol)
    try:
        _z_tabela(t, o, teraz, lambda **p: client.chat_update(channel=t.rozmowa, ts=t.wiadomosc, **p), zywa=zywa)
    except SlackApiError as e:
        if powod := _KONIEC.get(_kod(e)):
            raise Koniec(powod) from None
        raise


def znajdz(t: Tablica) -> str | None:
    return znajdz_wiadomosc(t, t.rozmowa, znacznik(t.id), tablica._utc(t.utworzono))  # type: ignore[arg-type]


def pozegnaj(t: Tablica, o: Obraz | None, teraz: datetime) -> None:
    """Ostatnia zmiana wiadomości. Bez `o` znika z niej wszystko poza tytułem, a gdy Slack nie pozwala już jej zmienić,
    znika cała."""
    if o is not None:
        popraw(t, o, teraz, zywa=False)
        return
    j = w_jezyku(Lista(t.en))
    tresc = [_naglowek(t), _tekst(j(JUZ_NIE))]
    client = _klient(t.zespol)
    try:
        try:
            client.chat_update(channel=t.rozmowa, ts=t.wiadomosc, text=t.tytul, blocks=tresc)
        except SlackApiError as e:
            if _KONIEC.get(_kod(e)) != "zmiany":
                raise
            client.chat_delete(channel=t.rozmowa, ts=t.wiadomosc)
    except SlackApiError as e:
        if powod := _KONIEC.get(_kod(e)):
            raise Koniec(powod) from None
        raise


def powiedz(t: Tablica, powod: str) -> None:
    from openkamil.kanaly.slack import rozmowa_prywatna

    client, j = _klient(t.zespol), w_jezyku(Lista(t.en))
    gdzie = j("w tej rozmowie") if t.rozmowa.startswith("D") else f"<#{t.rozmowa}>"
    tekst = j(STOI, _ucieknij(t.tytul), gdzie, j(powod))
    client.chat_postMessage(channel=rozmowa_prywatna(client, t.kto.split(":", 2)[-1]), text=tekst)


def link(t: Tablica) -> str:
    from openkamil.kanaly.slack_szukaj import _kim, link_do

    if not t.wiadomosc or (client := slack_wpis.klient(t.zespol)) is None:
        return ""
    try:
        return link_do(_kim(client), t.rozmowa, {"ts": t.wiadomosc})
    except Exception:  # noqa: BLE001  (link to wygoda, tablica stoi i bez niego)
        log.warning("tablica %s: bez linku", t.id, exc_info=True)
        return ""


# --- przyciski ----------------------------------------------------------------------------------------------------
def _moze(client: Any, t: Tablica, zespol: str, osoba: str) -> bool:
    """Osoba z tego kanału i z firmy. Kanał publiczny otworzy każdy, a odhaczać mają ci, których to dotyczy."""
    from openkamil.kanaly.slack_szukaj import _czlonek
    from openkamil.kanaly.zewnetrzne import _slack_z_zespolu

    if zespol != t.zespol:
        return False
    return _slack_z_zespolu(client, t.zespol, osoba) and (
        t.rozmowa.startswith("D") or _czlonek(client, t.rozmowa, osoba)
    )


def _dostep(client: Any, t: Tablica, zespol: str, osoba: str) -> str | None:
    try:
        return None if _moze(client, t, zespol, osoba) else NIE_Z_KANALU
    except Exception:  # noqa: BLE001  (nie wiemy, kto to, więc nic nie zmieniamy)
        log.warning("tablica %s: nie sprawdziłem osoby", t.id, exc_info=True)
        return NIE_SPRAWDZE


def _ta_sama(nr: int, rozmowa: str, ts: str) -> Tablica | None:
    """Tablica z tej wiadomości. Sam numer nie wystarcza: po powrocie do kopii danych ten sam ma nowa tablica, a
    wiadomość przekazana dalej to tylko odbitka."""
    t = tablica.jedna(nr)
    return t if t is not None and (t.rozmowa, t.wiadomosc or ts) == (rozmowa, ts) else None


def klik(body: dict, client: Any) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla

    zespol, osoba, kto = _kto(body)
    gdzie, ts, watek = _gdzie_karta(body)
    a = (body.get("actions") or [{}])[0]
    z = _ze_znacznika(str(a.get("block_id") or ""))
    t = _ta_sama(z[0], gdzie, ts) if z else None
    if z is None or t is None:
        _tylko_dla(client, gdzie, kto, watek, tablica.NIEAKTUALNA)
        return
    if (nie := _dostep(client, t, zespol, osoba)) is not None:
        tablica.przerysuj(t.id)  # pole wraca do prawdy
        _tylko_dla(client, gdzie, kto, watek, nie, Lista(t.en))
        return
    wybrane = frozenset(int(x["value"]) for x in a.get("selected_options") or [] if str(x.get("value")).isdigit())
    if zdanie := tablica.klik(t.id, kto, a["block_id"], z[2], wybrane, float(a.get("action_ts") or 0)):
        _tylko_dla(client, gdzie, kto, watek, zdanie, Lista(t.en))


def okno(t: Tablica, o: Obraz) -> dict:
    j = w_jezyku(Lista(t.en))
    linie: list[str] = []
    for nazwa, ile, pozycje in o.grupy(len(o.pozycje)):
        linie += [f"*{j(nazwa)}* ({ile})", *(_linia(t, o, p, j) for p in pozycje)]
    if o.zrobione:
        linie += [f"*{j('Zrobione')}* ({len(o.zrobione)})", *(_linia(t, o, p, j) for p in o.zrobione)]
    tresc = _sekcje(linie) or [_tekst(j(PUSTA))]
    if len(tresc) > 98:  # noqa: PLR2004
        tresc = [*tresc[:98], _drobne(j("To nie wszystko. O resztę zapytaj Kamila."))]
    return {
        "type": "modal",
        "title": {"type": "plain_text", "text": skrot(t.tytul, 24)},
        "close": {"type": "plain_text", "text": j("Zamknij")},
        "blocks": tresc,
    }


def cala(body: dict, client: Any) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla, _wartosc

    zespol, osoba, kto = _kto(body)
    gdzie, ts, watek = _gdzie_karta(body)
    nr = _wartosc(body)
    if (t := _ta_sama(int(nr), gdzie, ts) if nr.isdigit() else None) is None:
        _tylko_dla(client, gdzie, kto, watek, tablica.NIEAKTUALNA)
        return
    zdanie = _dostep(client, t, zespol, osoba)
    if zdanie is None:
        try:
            client.views_open(trigger_id=body.get("trigger_id"), view=okno(*tablica.pokaz(t.id)))
            return
        except BladPamieci as e:
            zdanie = str(e)
        except Exception:  # noqa: BLE001  (minęły 3 sekundy albo Slack nie odpowiada)
            log.warning("tablica %s: okno się nie otworzyło", t.id, exc_info=True)
            zdanie = NIE_OTWORZE
    _tylko_dla(client, gdzie, kto, watek, zdanie, Lista(t.en))


def zarejestruj(app: Any) -> None:
    @app.action(ODHACZ)
    def _odhacz(ack, body, client):  # noqa: ANN001, ANN202  (Slack Bolt podaje argumenty po nazwach)
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        klik(body, client)

    @app.action(CALA)
    def _cala(ack, body, client):  # noqa: ANN001, ANN202
        ack()
        cala(body, client)
