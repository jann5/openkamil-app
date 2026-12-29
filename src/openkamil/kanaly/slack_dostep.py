"""Co Kamil robi w Slacku dzięki trzem uprawnieniom: wchodzi sam na kanał publiczny (channels:join), znajduje osobę po
adresie e-mail (users:read.email) i rozumie grupy typu @marketing (usergroups:read).

Bez uprawnienia nic się nie psuje: podpowiedzi o wejściu nie ma, a adres i grupa kończą się zdaniem, co podać zamiast
nich."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

from openkamil.kanaly import slack_nadawca, slack_wpis
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

WEJSCIE, MAILE, GRUPY = "channels:join", "users:read.email", "usergroups:read"
MAIL = re.compile(r"^@?([\w.+-]+@[\w-]+(?:\.[\w-]+)+)$")
_GRUPA_LINK = re.compile(r"^<!subteam\^([A-Z0-9]+)(?:\|[^>]*)?>$")

_grupy: dict[int, tuple[float, list[dict]]] = {}  # klient -> (kiedy, grupy z osobami)


def ma(client: Any, zakres: str) -> bool:
    return slack_nadawca.ma(client, zakres)


# --- wejście na kanał publiczny -----------------------------------------------------------------------------------
def wejdzie(client: Any, id_: str) -> bool:
    """Czy Kamil może sam wejść na ten kanał: jest publiczny i Slack dał mu uprawnienie."""
    if not slack_wpis._ID.match(id_) or not ma(client, WEJSCIE):
        return False
    return any(k["id"] == id_ and k.get("is_private") is False for k in slack_wpis._kanaly(client) or [])


def jak_wejsc(kanal: str = "") -> str:
    """Zdanie dla modelu, gdy Kamila nie ma na kanale publicznym, na który może wejść."""
    return (
        f"To kanał publiczny, więc możesz wejść na niego sam: wywołaj slack_kanal (kanal: {kanal or 'ten kanał'}, "
        "dolacz: true), a potem zrób swoje jeszcze raz."
    )


def po_wejsciu(client: Any) -> None:
    """Listy kanałów sprzed wejścia mówiłyby jeszcze, że Kamila tam nie ma."""
    from openkamil.kanaly import slack_kanal

    slack_wpis._listy.pop(id(client), None)
    for klucz in [k for k in slack_kanal._wspolne if k[0] == id(client)]:
        slack_kanal._wspolne.pop(klucz, None)


# --- osoba po adresie ---------------------------------------------------------------------------------------------
def po_mailu(client: Any, ludzie: list[dict], adres: str) -> dict:
    """Osoba z tym adresem w profilu. Tylko cały, ten sam adres: podobny to ktoś inny."""
    szukany = adres.casefold()

    def pasujace(osoby: list[dict]) -> list[dict]:
        return [o for o in osoby if str((o.get("profile") or {}).get("email") or "").casefold() == szukany]

    pasuja = pasujace(ludzie)
    if not pasuja:
        if not ma(client, MAILE):
            raise BladPamieci(
                f"Slack nie pokazuje Kamilowi adresów e-mail, więc nie wiem, kto to {adres}. Podaj „@Imię Nazwisko”"
            )
        if not any((o.get("profile") or {}).get("email") for o in ludzie):
            slack_wpis._ludzie.pop(id(client), None)  # lista sprzed zgody na adresy
        pasuja = pasujace(slack_wpis._lista_ludzi(client) or [])
    if len(pasuja) == 1:
        return pasuja[0]
    raise BladPamieci(f"nie ma w tym Slacku osoby z adresem {adres}. Podaj „@Imię Nazwisko” albo sprawdź adres")


# --- grupy osób ---------------------------------------------------------------------------------------------------
def _lista_grup(client: Any) -> list[dict] | None:
    teraz = time.monotonic()
    if (z := _grupy.get(id(client))) and teraz - z[0] < slack_wpis.KANALY_WAZNE_S:
        return z[1]
    if not ma(client, GRUPY):
        return None
    try:
        r = client.usergroups_list(include_users=True)
    except Exception:  # noqa: BLE001  (bez grup zostają osoby i kanały)
        log.warning("grupy osób w Slacku", exc_info=True)
        return None
    _grupy[id(client)] = (teraz, [g for g in r.get("usergroups") or [] if g.get("id") and g.get("handle")])
    return _grupy[id(client)][1]


def grupa(client: Any, podana: str) -> tuple[str, list[str], str] | None:
    """(@nazwa, osoby, numer) dla „@marketing” i <!subteam^S…>. None: to nie grupa albo Slack grup nie pokazuje."""
    k = " ".join(podana.split())
    m = _GRUPA_LINK.match(k)
    if m is None and not k.startswith("@"):
        return None
    grupy = _lista_grup(client)
    if m is not None and grupy is None:
        raise BladPamieci(
            "Slack nie pokazuje Kamilowi, kto jest w tej grupie. Podaj osoby jako „@Imię Nazwisko” albo ich kanał: „#nazwa”"
        )
    szukana = k.lstrip("@").casefold()
    for g in grupy or []:
        if g["id"] == m.group(1) if m else szukana in (g["handle"].casefold(), str(g.get("name") or "").casefold()):
            return f"@{g['handle']}", [str(u) for u in g.get("users") or []], g["id"]
    if m is not None:
        raise BladPamieci("tej grupy nie ma już w tym Slacku. Podaj osoby jako „@Imię Nazwisko”")
    return None
