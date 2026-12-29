"""Wpis Kamila w Slacku po zgodzie człowieka: na kanale albo w rozmowie prywatnej z osobą (narzędzie slack_napisz).

W trakcie zlecenia narzędzie tylko zapisuje szkic. Wpis idzie dopiero po kliknięciu „Zatwierdź” (szkice.zatwierdz),
klientem Slacka tego zespołu. Klienta zapamiętuje warstwa Slacka przy każdym zdarzeniu i kliknięciu (`zapamietaj`).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from openkamil.jezyk_okna import Dwujezyczny, z_przekladem
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

NARZEDZIE = "slack_napisz"
MAX_TEKST = 3500
_ID = re.compile(r"^[CGDUW][A-Z0-9]{6,}$")
_KANAL_LINK = re.compile(r"^<#([CG][A-Z0-9]{6,})(?:\|([^>]*))?>$")
_OSOBA_LINK = re.compile(r"^<@([UW][A-Z0-9]{6,})(?:\|[^>]*)?>$")
_NAZWA = re.compile(r"^#?([^\W_][\w.-]{0,79})$")  # Slack pozwala na polskie litery: #sprzedaż
# Wzmianki całego kanału i grup: w treści od modelu zamieniamy je na zwykły tekst, żeby nikogo nie budzić.
_WZMIANKA_OSOBY = re.compile(r"<@([UW][A-Z0-9]{6,})(?:\|([^>]*))?>")
_WZMIANKA_KANALU = re.compile(r"<#([CG][A-Z0-9]{6,})(?:\|([^>]*))?>")
KOD = re.compile(r"<(?:@[UW]|#[CG])[A-Z0-9]{6,}(?:\|[^>]*)?>")  # jedno i drugie, w całości
MAX_KANALOW_W_WYNIKU = 40
KANALY_WAZNE_S = 300
_GLOSNE = re.compile(r"<!(channel|here|everyone)(?:\|[^>]*)?>|<!subteam\^[A-Z0-9]+(?:\|([^>]*))?>")


@dataclass(frozen=True)
class Cel:
    """Dokąd idzie wpis. `adres`: identyfikator albo nazwa kanału dla chat.postMessage."""

    adres: str
    etykieta: str  # do karty i wyniku: „#new-channel”, „kanał C123…”, „osoba U123…”
    osoba: bool = False

    @property
    def nazwa(self) -> str:
        """Do zdania „na kanale …”: #nazwa, a bez nazwy identyfikator (karta w Slacku pokaże go jako link z nazwą)."""
        return self.etykieta.removeprefix("kanał ").removeprefix("osoba ")

    @property
    def mrkdwn(self) -> str:
        """Do karty w Slacku: link do kanału albo osoby (Slack pokazuje nazwę); nazwa kanału jako zwykły tekst."""
        if self.osoba:
            return f"<@{self.adres}>"
        if _ID.match(self.adres):
            return f"<#{self.adres}>"
        return self.etykieta


# Nazwy kanałów i osób poznane po drodze (z linku <#C…|nazwa>, z listy kanałów, z conversations.info i users.info),
# żeby karta zgody pokazała „#social” i „@Ania Nowak”, a nie identyfikatory.
_nazwy: dict[str, str] = {}
_osoby: dict[str, str] = {}
# Klienci bez uprawnienia do nazw kanałów, z uprawnieniami z chwili odmowy: nie pytamy drugi raz, dopóki się nie zmienią.
_bez_nazw: dict[int, frozenset[str]] = {}
_listy: dict[int, tuple[float, list[dict]]] = {}  # klient -> (kiedy, kanały z conversations.list)
_niepelne: set[int] = set()  # klienci, których lista nie ma wszystkiego: bez zamkniętych albo ucięta


def _kanal(id_: str) -> Cel:
    nazwa = _nazwy.get(id_)
    return Cel(id_, f"#{nazwa}" if nazwa else f"kanał {id_}")


def _osoba(id_: str) -> Cel:
    return Cel(id_, _osoby.get(id_) or f"osoba {id_}", osoba=True)


def cel(kanal: str) -> Cel:
    """Kanał z treści wiadomości (<#C…|nazwa>, #nazwa, C…) albo osoba (<@U…>, U…)."""
    k = (kanal or "").strip()
    if m := _KANAL_LINK.match(k):
        nazwa = (m.group(2) or "").strip().lstrip("#")
        if nazwa:
            _nazwy[m.group(1)] = nazwa
        return _kanal(m.group(1))
    if m := _OSOBA_LINK.match(k):
        return _osoba(m.group(1))
    if _ID.match(k):
        return _osoba(k) if k[0] in "UW" else _kanal(k)
    if m := _NAZWA.match(k.lower()):
        return Cel(f"#{m.group(1)}", f"#{m.group(1)}")
    raise BladPamieci(
        "kanal: podaj kanał tak, jak jest w wiadomości (np. <#C0123ABCD|marketing> albo #marketing) "
        "albo osobę (<@U0123ABCD>)"
    )


def tekst_wpisu(tekst: str) -> str:
    t = (tekst or "").strip()
    if not t:
        raise BladPamieci("tekst: treść wpisu nie może być pusta")
    if len(t) > MAX_TEKST:
        raise BladPamieci(f"tekst: najwyżej {MAX_TEKST} znaków; skróć wpis")
    return _GLOSNE.sub(lambda m: f"@{m.group(1) or (m.group(2) or 'grupa').lstrip('@')}", t)


# --- klienci Slacka według zespołu ------------------------------------------------------------------------------------
_klienci: dict[str, WebClient] = {}
_ostatni: WebClient | None = None
_blokada = threading.Lock()


def zapamietaj(zespol: str | None, client: WebClient | None) -> None:
    global _ostatni
    if client is None:
        return
    with _blokada:
        if zespol:
            _klienci[zespol] = client
        _ostatni = client


def klient(zespol: str | None) -> WebClient | None:
    from openkamil.kanaly import slack_odebrane

    return slack_odebrane.z_pamiecia(_klient_zespolu(zespol), zespol)


def _klient_zespolu(zespol: str | None) -> WebClient | None:
    with _blokada:
        if zespol and zespol in _klienci:
            return _klienci[zespol]
        if len(_klienci) <= 1 and _ostatni is not None:
            return _ostatni  # jedna instalacja na tym komputerze
    try:  # Slack dodany przyciskiem: klient centrali, zanim przyszło pierwsze zdarzenie
        from openkamil.kanaly.slack_centrala import centrala

        c = centrala()
        return c.klient() if zespol is None or c.zespol() in (None, zespol) else None
    except Exception:
        log.exception("klient Slacka z centrali")
        return None


def _zespol_z(kto: str | None) -> str | None:
    """„slack:T1:U1” → „T1”."""
    czesci = (kto or "").split(":")
    return czesci[1] if len(czesci) == 3 and czesci[0] == "slack" else None


_BLEDY = {
    "not_in_channel": "Kamila nie ma na tym kanale. Dodaj go na kanale poleceniem /invite @Kamil i poproś o nowy szkic.",
    "channel_not_found": "Nie znalazłem tego kanału albo Kamil go nie widzi. Dodaj Kamila na kanale (/invite @Kamil) "
    "i poproś o nowy szkic.",
    "is_archived": "Ten kanał jest zarchiwizowany, więc nic tam nie napisałem.",
    "msg_too_long": "Wpis jest za długi dla Slacka. Poproś o krótszy szkic.",
    "restricted_action": "Ustawienia tego Slacka nie pozwalają Kamilowi pisać na tym kanale.",
    "missing_scope": tu(
        "Kamil nie ma w Slacku uprawnienia do pisania. Dodaj go do Slacka ponownie w aplikacji OpenKamil."
    ),
    "invalid_auth": tu("Połączenie Kamila ze Slackiem wygasło. Dodaj go do Slacka ponownie w aplikacji OpenKamil."),
    "token_revoked": tu("Połączenie Kamila ze Slackiem wygasło. Dodaj go do Slacka ponownie w aplikacji OpenKamil."),
}


# Slack sam uprzedza, że przy tych błędach część działania mogła się udać. Pusty kod: odpowiedź, której nie da się
# odczytać (np. strona błędu serwera).
_NIEPEWNE = {"", "internal_error", "fatal_error", "service_unavailable"}


def nie_ma_na_kanale(c: Cel, client: WebClient | None = None) -> str:
    from openkamil.kanaly import slack_dostep

    if client is not None and slack_dostep.wejdzie(client, c.adres):
        return (
            f"Kamila nie ma na kanale {c.mrkdwn}, więc szkicu nie zrobiłem. {slack_dostep.jak_wejsc(c.mrkdwn)} Gdy "
            "nie masz tu tego narzędzia, poproś osobę, żeby napisała na kanale /invite @Kamil."
        )
    return (
        f"Kamila nie ma na kanale {c.mrkdwn}, więc szkicu nie zrobiłem: wpis i tak by tam nie przeszedł. Napisz "
        f"osobie wprost, co zrobić: „Dodaj mnie na {c.mrkdwn}: napisz na kanale /invite @Kamil, potem poproś mnie "
        "jeszcze raz.”"
    )


def _kod(e: SlackApiError) -> str:
    return (e.response.get("error") if e.response is not None else None) or ""


def _bez_prawa(client: WebClient) -> bool:
    """Czy Slack odmówił już nazw kanałów i od tamtej pory nic się nie zmieniło w uprawnieniach Kamila."""
    from openkamil.kanaly import slack_nadawca

    if (wtedy := _bez_nazw.get(id(client))) is None:
        return False
    if slack_nadawca.swieze(client).zakresy == wtedy:
        return True
    _bez_nazw.pop(id(client), None)
    return False


def _zapisz_odmowe(client: WebClient) -> None:
    from openkamil.kanaly import slack_nadawca

    _bez_nazw[id(client)] = slack_nadawca.swieze(client).zakresy


def _nazwa(client: WebClient, id_: str) -> None:
    """Nazwa kanału do karty. Bez uprawnienia channels:read Slack odmawia: wtedy zostaje identyfikator."""
    if id_ in _nazwy or _bez_prawa(client):
        return
    try:
        nazwa = ((client.conversations_info(channel=id_).get("channel") or {}).get("name") or "").strip()
    except SlackApiError as e:
        if _kod(e) == "missing_scope":
            _zapisz_odmowe(client)
        return
    except Exception:
        log.exception("nazwa kanału w Slacku")
        return
    if nazwa:
        _nazwy[id_] = nazwa


def _kanaly(client: WebClient, swieze: bool = False) -> list[dict] | None:
    """Kanały, które Kamil widzi w tym Slacku (bez zarchiwizowanych), z is_member. None: Slack nie pozwala ich
    wypisać (brak uprawnienia channels:read po starej instalacji) albo nie odpowiada; wtedy nie zgadujemy.
    `swieze`: zapytaj Slacka, nawet gdy lista sprzed chwili jest pod ręką."""
    from openkamil.kanaly import slack_nadawca

    if _bez_prawa(client):
        return None
    if id(client) in _niepelne:
        slack_nadawca.swieze(client)  # po nowej zgodzie lista bez zamkniętych kanałów znika
    teraz = time.monotonic()
    if not swieze and (z := _listy.get(id(client))) and teraz - z[0] < KANALY_WAZNE_S:
        return z[1]
    kanaly: list[dict] = []
    for rodzaje in ("public_channel,private_channel", "public_channel"):
        try:
            kanaly, kursor = [], None
            for _ in range(10):
                r = client.conversations_list(types=rodzaje, exclude_archived=True, limit=1000, cursor=kursor)
                kanaly += [k for k in r.get("channels") or [] if k.get("id") and k.get("name")]
                kursor = (r.get("response_metadata") or {}).get("next_cursor")
                if not kursor:
                    break
            (_niepelne.add if kursor or rodzaje == "public_channel" else _niepelne.discard)(id(client))
            if id(client) in _niepelne:
                slack_nadawca.swieze(client)  # z tymi uprawnieniami porównamy następne
            break
        except SlackApiError as e:
            if _kod(e) == "missing_scope" and rodzaje != "public_channel":
                continue  # bez groups:read: same kanały publiczne
            if _kod(e) == "missing_scope":
                _zapisz_odmowe(client)
            else:
                log.warning("lista kanałów w Slacku: %s", _kod(e))
            return None
        except Exception:
            log.exception("lista kanałów w Slacku")
            return None
    for k in kanaly:
        _nazwy[k["id"]] = k["name"]
    _listy[id(client)] = (teraz, kanaly)
    return kanaly


def wiek_listy(client: WebClient) -> float:
    """Ile sekund temu Slack podał listę kanałów."""
    z = _listy.get(id(client))
    return time.monotonic() - z[0] if z else 0.0


def lista_niepelna(client: WebClient) -> bool:
    """Brak kanału na liście nie znaczy, że go nie ma: Slack nie pokazał zamkniętych albo jest ich za dużo."""
    return id(client) in _niepelne


def odmowa_kanalu(client: WebClient, id_: str) -> str | None:
    """Czym Slack odmawia Kamilowi czytania tego kanału. None: nie odmawia, więc Kamil na nim jest."""
    try:
        client.conversations_history(channel=id_, limit=1)
    except SlackApiError as e:
        log.warning("czy Kamil jest na kanale: %s", _kod(e))
        return _kod(e)
    except Exception:
        log.exception("czy Kamil jest na kanale")
        return ""
    _nazwa(client, id_)
    return None


def kanaly_kamila(zespol: str | None) -> list[dict]:
    """Kanały, na których jest Kamil (do wyboru w aplikacji). Pusta lista, gdy Slacka nie ma albo nie odpowiada."""
    if (client := klient(zespol)) is None:
        return []
    moje = [k for k in _kanaly(client) or [] if k.get("is_member")]
    return sorted(moje, key=lambda k: k["name"])


def brak_kanalu(c: Cel, kanaly: list[dict] | tuple[dict, ...]) -> str:
    from openkamil.kanaly import slack_kanal

    return (
        f"Kanału {c.nazwa} nie ma w tym Slacku (albo jest prywatny i nie ma na nim Kamila albo tej osoby), więc szkicu nie zrobiłem. "
        f"{slack_kanal.podpowiedz(c.nazwa, kanaly)} Gdy z prośby jasno wynika, który z nich, zrób szkic na nim; "
        "inaczej zapytaj osobę jednym zdaniem, na który kanał napisać."
    )


def sprawdz_kanal(kto: str | None, c: Cel, argumenty: dict | None = None, *, bez_kamila: bool = False) -> Cel:
    """Przed szkicem wpisu: czy kanał istnieje, czy Kamil na nim jest (inaczej wpis nie przejdzie dopiero po
    „Zatwierdź”) i jak się nazywa. Brak kanału albo Kamila: BladPamieci z tym, co Kamil ma zrobić albo powiedzieć.
    #nazwa znaleziona na liście trafia do `argumenty` jako <#C…|nazwa>, żeby wpis poszedł dokładnie tam.
    Gdy Slacka nie da się zapytać, nie blokujemy. `bez_kamila`: Kamil dopiero ma tam wejść."""
    client = klient(_zespol_z(kto))
    if client is None:
        return c
    if c.osoba:
        _nazwa_osoby(client, c.adres)
        return _osoba(c.adres)
    from openkamil.kanaly import slack_kanal

    s = slack_kanal.stan(client, (kto or "").rpartition(":")[2], c)
    if s.co == slack_kanal.BRAK:
        raise BladPamieci(brak_kanalu(s.cel, s.kanaly))
    if s.co == slack_kanal.BEZ_KAMILA and not bez_kamila:
        raise BladPamieci(nie_ma_na_kanale(s.cel, client))
    nazwa = _nazwy.get(s.cel.adres) if s.co == slack_kanal.JEST or not _ID.match(c.adres) else None
    if nazwa and argumenty is not None:
        argumenty["kanal"] = f"<#{s.cel.adres}|{nazwa}>"
    return s.cel


def _nazwa_osoby(client: WebClient, id_: str) -> None:
    if id_ in _osoby:
        return
    try:
        u = client.users_info(user=id_).get("user") or {}
    except Exception:
        log.warning("nazwa osoby w Slacku", exc_info=True)
        return
    profil = u.get("profile") or {}
    nazwa = (profil.get("display_name") or profil.get("real_name") or u.get("real_name") or u.get("name") or "").strip()
    if nazwa:
        _osoby[id_] = nazwa


MNIE = {"mnie", "ja", "mi", "do mnie"}
_ludzie: dict[int, tuple[float, list[dict]]] = {}  # klient -> (kiedy, osoby z users.list)


def _lista_ludzi(client: WebClient) -> list[dict] | None:
    """Osoby w tym Slacku (bez botów i usuniętych). None: Slack ich nie pokaże (brak uprawnienia) albo nie odpowiada."""
    teraz = time.monotonic()
    if (z := _ludzie.get(id(client))) and teraz - z[0] < KANALY_WAZNE_S:
        return z[1]
    ludzie: list[dict] = []
    kursor = None
    try:
        for _ in range(10):
            r = client.users_list(limit=1000, cursor=kursor)
            ludzie += [
                o
                for o in r.get("members") or []
                if o.get("id") and not o.get("is_bot") and not o.get("deleted") and o["id"] != "USLACKBOT"
            ]
            kursor = (r.get("response_metadata") or {}).get("next_cursor")
            if not kursor:
                break
    except Exception:
        log.warning("lista osób w Slacku", exc_info=True)
        return None
    _ludzie[id(client)] = (teraz, ludzie)
    return ludzie


def _imiona(o: dict) -> list[str]:
    p = o.get("profile") or {}
    pola = (p.get("display_name"), p.get("real_name"), o.get("real_name"), o.get("name"))
    return [n for n in dict.fromkeys(" ".join(str(x or "").split()) for x in pola) if n]


def osoba_po_imieniu(kto: str | None, kanal: str) -> str | None:
    """„@Ania Nowak” i „anna@firma.pl” → identyfikator osoby, „@mnie” → osoba, która zleca. None: to nie osoba po
    imieniu ani adresie (kanał, <@U…>)."""
    from openkamil.kanaly import slack_dostep

    k = " ".join((kanal or "").split())
    czesci = (kto or "").split(":")
    if k.casefold().lstrip("@") in MNIE and len(czesci) == 3 and czesci[2]:
        return czesci[2]
    mail = slack_dostep.MAIL.match(k)
    if not k.startswith("@") and not mail:
        return None
    szukane = k.lstrip("@").strip().casefold()
    if not szukane:
        return None
    client = klient(_zespol_z(kto))
    ludzie = _lista_ludzi(client) if client is not None else None
    if ludzie is None:
        raise BladPamieci(
            f"nie mogę teraz sprawdzić w Slacku, kto to „{k}”. Napisz na kanale (kanal: #nazwa) albo poproś osobę, "
            "która zleca, o oznaczenie jej w Slacku"
        )
    if mail:
        o = slack_dostep.po_mailu(client, ludzie, mail.group(1))
        _osoby[o["id"]] = (_imiona(o) or [mail.group(1)])[0]
        return o["id"]
    dokladne = [o for o in ludzie if any(n.casefold() == szukane for n in _imiona(o))]
    pasuja = dokladne or [o for o in ludzie if any(n.casefold().split()[0] == szukane for n in _imiona(o))]
    if len(pasuja) == 1:
        _osoby[pasuja[0]["id"]] = _imiona(pasuja[0])[0]
        return pasuja[0]["id"]
    if pasuja:
        lista = ", ".join(_imiona(o)[0] for o in pasuja[:6])
        raise BladPamieci(f"„{k}” pasuje do kilku osób w Slacku: {lista}. Podaj imię i nazwisko")
    raise BladPamieci(
        f"nie ma w tym Slacku osoby „{k}”. Podaj imię i nazwisko w mianowniku, tak jak w Slacku, albo zapytaj osobę, "
        "która zleca, o kogo chodzi"
    )


def czytelny(kto: str | None, tekst: str) -> str:
    """Treść do podglądu na karcie: <@U…> jako @Imię, <#C…> jako #nazwa. Do Slacka idzie treść bez zmian
    (Slack sam zrobi z niej wzmianki i linki)."""
    client = klient(_zespol_z(kto))
    if client is not None:
        for id_ in dict.fromkeys(m.group(1) for m in _WZMIANKA_OSOBY.finditer(tekst)):
            _nazwa_osoby(client, id_)
        for id_ in dict.fromkeys(m.group(1) for m in _WZMIANKA_KANALU.finditer(tekst)):
            if id_ not in _nazwy:
                _kanaly(client)  # lista kanałów uzupełnia nazwy
            _nazwa(client, id_)

    def osoba(m: re.Match) -> str:
        nazwa = _osoby.get(m.group(1)) or (m.group(2) or "").strip()
        return f"@{nazwa.lstrip('@')}" if nazwa else m.group(0)

    def kanal(m: re.Match) -> str:
        nazwa = (m.group(2) or "").strip().lstrip("#") or _nazwy.get(m.group(1))
        return f"#{nazwa}" if nazwa else m.group(0)

    return _WZMIANKA_KANALU.sub(kanal, _WZMIANKA_OSOBY.sub(osoba, tekst))


def bez_kodow(kto: str | None, tekst: str) -> str:
    """Tekst, który człowiek czyta poza wpisem w Slacku albo jako zwykły tekst: #social zamiast <#C…>. Czego nie da się
    nazwać, to też nie jest kodem. Tekst w dwóch językach zostaje w dwóch."""
    if isinstance(tekst, Dwujezyczny):
        return z_przekladem(_bez_kodow(kto, str(tekst), False), _bez_kodow(kto, tekst.en, True))
    return _bez_kodow(kto, tekst, False)


def _bez_kodow(kto: str | None, tekst: str, en: bool) -> str:
    if not (_WZMIANKA_KANALU.search(tekst) or _WZMIANKA_OSOBY.search(tekst)):
        return tekst
    try:
        tekst = czytelny(kto, tekst)
    except Exception:
        log.exception("nazwy ze Slacka")
    tekst = re.sub(r"(#[\w-]+)([ \t]*\((?:to kanał |the channel )?\1\))", r"\1", tekst)  # „#social (to kanał #social)”
    kanal, osoba = ("a Slack channel", "someone on Slack") if en else ("kanał na Slacku", "osoba ze Slacka")
    return _WZMIANKA_OSOBY.sub(osoba, _WZMIANKA_KANALU.sub(kanal, tekst))


def opublikuj(
    kto: str | None, kanal: str, tekst: str, po: Callable[[str, str, bool], None] | None = None, watek: str = ""
) -> str:
    """Wykonanie po zgodzie. Błąd wraca jako BladPamieci z prostym opisem (karta pokaże go po kliknięciu).
    `po`: dostaje, gdzie wpis stanął (kanał, numer wiadomości, czy w całości w jednej).
    `watek`: numer pierwszej wiadomości wątku, gdy to odpowiedź."""
    c, t = cel(kanal), tekst_wpisu(tekst)
    client = klient(_zespol_z(kto))
    if client is None:
        raise BladPamieci("Slack nie jest teraz połączony z tym komputerem. Nic nie zostało wysłane.")
    try:
        w_watku = {"thread_ts": watek} if watek else {}
        r = client.chat_postMessage(channel=c.adres, text=t, unfurl_links=False, unfurl_media=False, **w_watku)
    except SlackApiError as e:
        kod = _kod(e)
        log.warning("wpis w Slacku: %s", kod)
        if kod in _NIEPEWNE:
            raise NieWiadomo(f"Slack nie potwierdził wpisu ({c.nazwa}). Nie wiadomo, czy poszedł.") from None
        raise BladPamieci(_BLEDY.get(kod, "Slack nie przyjął wpisu. Nic nie zostało wysłane.")) from None
    if po is not None and r is not None and r.get("ts"):  # po udanej wysyłce nic nie może się wywrócić
        po(str(r.get("channel") or c.adres), str(r["ts"]), True)
    if watek:
        return f"Odpowiedź jest w wątku na kanale {c.nazwa}."
    return f"Wpis jest na kanale {c.nazwa}." if not c.osoba else "Wiadomość wysłana."


_BLEDY_ZMIANY = {
    "message_not_found": "Tego wpisu już nie ma w Slacku (ktoś go usunął). Nic nie zmieniłem.",
    "cant_update_message": "Slack nie pozwala Kamilowi poprawić tego wpisu. Nic nie zmieniłem.",
    "cant_delete_message": "Slack nie pozwala Kamilowi usunąć tego wpisu. Nic nie zmieniłem.",
    "edit_window_closed": "Ustawienia tego Slacka nie pozwalają już zmieniać tak starego wpisu. Nic nie zmieniłem.",
    "not_in_channel": "Kamila nie ma już na tym kanale. Dodaj go poleceniem /invite @Kamil. Nic nie zmieniłem.",
    "channel_not_found": "Nie znalazłem tego kanału albo Kamil go już nie widzi. Nic nie zmieniłem.",
    "is_archived": "Ten kanał jest zarchiwizowany, więc nic nie zmieniłem.",
    "msg_too_long": "Nowa treść jest za długa dla Slacka. Nic nie zmieniłem.",
}


def _zmien_wpis(zespol: str, metoda: str, **pola: str) -> None:
    client = klient(zespol or None)
    if client is None:
        raise BladPamieci("Slack nie jest teraz połączony z tym komputerem. Nic nie zmieniłem.")
    try:
        getattr(client, metoda)(**pola)
    except SlackApiError as e:
        kod = _kod(e)
        log.warning("zmiana wpisu w Slacku: %s", kod)
        if kod in _NIEPEWNE:
            raise NieWiadomo("Slack nie potwierdził zmiany. Nie wiadomo, czy weszła.") from None
        raise BladPamieci(_BLEDY_ZMIANY.get(kod, "Slack nie przyjął zmiany. Nic nie zmieniłem.")) from None


def popraw(zespol: str, adres: str, wiadomosc: str, tekst: str) -> None:
    _zmien_wpis(zespol, "chat_update", channel=adres, ts=wiadomosc, text=tekst_wpisu(tekst))


def usun(zespol: str, adres: str, wiadomosc: str) -> None:
    _zmien_wpis(zespol, "chat_delete", channel=adres, ts=wiadomosc)


def w_slacku(narzedzie: str, argumenty: dict, tekst: str) -> str:
    """Tytuł albo wynik szkicu slack_napisz w Slacku: identyfikator kanału jako link, który Slack pokaże jako #nazwę
    (bez nazwy w treści wiadomości Kamil zna tylko identyfikator, a na odczyt nazw kanałów nie ma uprawnienia)."""
    if narzedzie != NARZEDZIE:
        return tekst
    try:
        c = cel(argumenty.get("kanal") or "")
    except BladPamieci:
        return tekst
    if c.osoba or not _ID.match(c.adres):
        return tekst
    return re.sub(rf"(?<![#\w]){re.escape(c.adres)}\b", f"<#{c.adres}>", tekst)
