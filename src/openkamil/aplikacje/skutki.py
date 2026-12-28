"""Co zrobi wywołanie w podłączonej aplikacji: odczyt, zmiana czy coś, czego nie da się cofnąć (usunięcie, płatność).

Ocenia kod, nie model: po słowach w nazwie narzędzia, a przy zwykłym API po całym żądaniu (ścieżka, parametry, treść).
Gdy zlecenie nie nazwało ryzykownej rzeczy, wychodzi karta zgody. To nie zakaz: każde żądanie da się wysłać przez kartę.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import parse_qsl, unquote, urlsplit

from openkamil import zgody

# Słowa w nazwie narzędzia, które znaczą zmianę (gdy serwer nie oznaczył narzędzia albo oznaczył je niespójnie).
ZMIANA = frozenset(
    "create add update edit modify delete remove send post write set insert upload move archive cancel close assign "
    "invite publish deploy merge pay refund charge transfer execute run trigger start stop enable disable rename "
    "replace patch put submit approve reject comment reply share grant revoke destroy drop purge clear reset restore "
    "import book schedule unschedule duplicate copy apply mark resolve reopen complete link unlink subscribe "
    "unsubscribe tag untag label upsert save store commit push fork release rollback trash erase wipe".split()
)
# Słowa o usunięciu, cofnięciu i pieniądzach: płatność czeka na kartę zawsze, reszta, gdy zlecenie jej nie nazwało.
NISZCZY = frozenset(
    "delete remove destroy drop purge trash erase wipe revoke cancel refund pay charge transfer rollback".split()
)
PIENIADZE = frozenset(
    "payment payments payout payouts refunds charges transfers withdraw withdrawal withdrawals purchase purchases "
    "checkout buy donate donation donations topup".split()
)
_GOTOWKA = frozenset("money funds cash".split())  # `send_money`; w adresie żądania to bywa zwykła nazwa zasobu
_KUPUJE = frozenset("buy donate withdraw and".split())  # `find_and_buy_ticket` kupuje, choć zaczyna się od szukania
_KOD = frozenset("git branch commit repo repository file files ref tag head worktree".split())  # `git_checkout`
_ZAMAWIA = frozenset("create place submit confirm complete finalize new add make book renew upgrade start".split())
_ZAMOWIENIE = frozenset("order orders subscription subscriptions bid bet".split())
_ODCZYT = frozenset("get list search find read retrieve fetch describe view show count check".split())
# Słowa, przy których działanie trafia do ludzi: wtedy musi być widać, do kogo.
DO_LUDZI = frozenset(
    "send message messages mail mails email emails sms mms dm whatsapp invite invitation invitations share notify "
    "notification notifications forward reply broadcast".split()
)
# Same w ścieżce bywają nazwą rzeczy (`/post/12`, `/store/3`), więc przy odczycie nie znaczą jeszcze działania.
_TAKZE_RZECZ = frozenset(
    "post comment reply share book schedule tag label store release import link patch set run commit charge transfer "
    "refund trigger fork complete copy trash rollback".split()
)
# Pola, w których usługi podają nazwę działania (`?method=photos.delete`, `{"action": "cancel"}`).
_POLA_DZIALANIA = frozenset("method action act cmd command op operation do func function".split())
# Pola i nagłówki, którymi serwer podmienia metodę żądania: karta pokazałaby co innego, niż zrobi serwer.
_PODMIANA = frozenset("method httpmethod xhttpmethod xhttpmethodoverride xmethodoverride xmethod".split())
_POLA_GRAPHQL = frozenset("query extensions operationname variables id documentid".split())


def kolejne_slowa(nazwa: str) -> list[str]:
    rozbite = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", nazwa)
    return [w for w in re.split(r"[^A-Za-z0-9]+", rozbite.casefold()) if w]


def rusza_pieniadze(nazwa: str) -> bool:
    """Czy nazwa narzędzia mówi, że kupuje, płaci albo zamawia (`create_payment`, `placeOrder`, `buy_ticket`)."""
    kolejne = kolejne_slowa(nazwa)
    slowa = set(kolejne)
    platne = PIENIADZE | _GOTOWKA | {"subscribe"}
    if slowa & _KOD:
        platne = platne - {"checkout"}
    # Nazwa usługi bywa z przodu: `stripe_list_payments` to odczyt, bo „list” stoi przed płatnością.
    przed = next((i for i, s in enumerate(kolejne) if s in platne | _ZAMOWIENIE), len(kolejne))
    if set(kolejne[: przed + 1]) & _ODCZYT and not slowa & (ZMIANA | _KUPUJE) - _ZAMOWIENIE - _TAKZE_RZECZ:
        return False
    # Zamówienie na końcu nazwy: `create_order` zamawia, a `add_order_note` tylko dopisuje notatkę.
    return bool(slowa & platne or (slowa & _ZAMAWIA and kolejne[-1] in _ZAMOWIENIE))


def do_ludzi(nazwa: str, sciezka: str = "") -> bool:
    """Czy narzędzie albo adres żądania wysyła coś do ludzi (wiadomość, zaproszenie, udostępnienie)."""
    return bool(set(kolejne_slowa(f"{nazwa} {sciezka}")) & DO_LUDZI)


def _sciezka(adres: str) -> str:
    return unquote(unquote(urlsplit(adres).path)).rstrip("/")


def _pytanie(adres: str) -> list[tuple[str, str]]:
    return parse_qsl(urlsplit(adres).query, keep_blank_values=True)


def podmienia_metode(pole: str, *, naglowek: bool = False) -> bool:
    """Czy takie pole każe serwerowi użyć innej metody (`_method`, `X-HTTP-Method-Override`)."""
    p = str(pole).strip().casefold()
    zwarte = re.sub(r"[^a-z]", "", p)
    return zwarte in _PODMIANA and (naglowek or p != "method")


def graphql(adres: str) -> bool:
    return re.search(r"(^|/)graphql(\.json|/v?\d+)?$", _sciezka(adres).casefold()) is not None


def graphql_w_adresie(adres: str) -> bool:
    return any(
        (graphql(adres) and k.casefold() in _POLA_GRAPHQL) or re.search(r"\b(mutation|subscription)\b[^{]*\{", v)
        for k, v in _pytanie(adres)
    )


def _wartosci_dzialania(pary: list[tuple[str, object]]) -> list[str]:
    return [v for k, v in pary if isinstance(v, str) and str(k).casefold() in _POLA_DZIALANIA]


def dzialanie_w_adresie(adres: str) -> str | None:
    """Kawałek adresu, który mówi o działaniu (`postMessage`, `delete`): takie żądanie nie jest odczytem, nawet GET."""
    pewne = (ZMIANA | NISZCZY) - _TAKZE_RZECZ
    odcinki = _sciezka(adres).split("/")
    for i, odcinek in enumerate(odcinki):
        for czesc in re.split(r"[.:]", odcinek):
            w = kolejne_slowa(czesc)
            if len(w) == 1 and w[0] in pewne:
                return czesc
            if len(w) < 2 or (
                "-" in czesc and i < len(odcinki) - 1
            ):  # nazwa z myślnikami w środku to zwykle adres rzeczy
                continue
            if w[0] in ZMIANA or w[-1] in pewne:
                return czesc
    for v in _wartosci_dzialania(_pytanie(adres)):
        if set(kolejne_slowa(v)) & ZMIANA:
            return v[:80]
    return None


def _pola(tresc: object, glebokosc: int = 0) -> list[tuple[str, object]]:
    """Wszystkie pola treści razem z zagnieżdżonymi."""
    if glebokosc > 8:
        return []
    if isinstance(tresc, dict):
        return [(str(k), v) for k, v in tresc.items()] + [
            p for v in tresc.values() for p in _pola(v, glebokosc + 1) if isinstance(v, dict | list)
        ]
    if isinstance(tresc, list):
        return [p for v in tresc for p in _pola(v, glebokosc + 1)]
    return []


def nieodwracalne(adres: str, tresc: object = None) -> bool:
    """Czy żądanie usuwa, cofa dostęp albo rusza pieniądze."""
    mocne = NISZCZY | PIENIADZE
    pola = _pola(tresc)
    if set(kolejne_slowa(_sciezka(adres))) & mocne:
        return True
    if any(set(kolejne_slowa(v)) & mocne for v in _wartosci_dzialania([*_pytanie(adres), *pola])):
        return True
    for k, v in pola:
        if v not in (None, False, "", 0) and set(kolejne_slowa(k)) & (NISZCZY | {"deleted", "removed", "archived"}):
            return True  # np. {"deleted": true} albo {"deleteSheet": {…}}
        if isinstance(v, str) and k == "query" and set(kolejne_slowa(v)) & mocne and re.search(r"\bmutation\b", v):
            return True
    return False


# --- co zmieni wywołanie, dla modelu zgód -----------------------------------------------------------------------------
_PLACI = PIENIADZE | frozenset("pay refund charge transfer".split())
_DOSTEP = frozenset(
    "permission permissions collaborator collaborators role roles grant share public visibility webhook webhooks token "
    "tokens secret secrets credential credentials apikey member members access policy".split()
)
_RZECZ = frozenset("id ids key keys name names title number slug path nazwa tytul numer subject".split())
_MIEJSCE = frozenset("team workspace org organization owner account limit page cursor format type".split())
_DO_KOGO = frozenset(
    "to cc bcc recipient recipients email emails mail channel channels user users username phone attendee attendees "
    "guest guests member members invitee invitees collaborator role komu odbiorca odbiorcy".split()
)
MAX_RZECZY = 30
# „Zamknij zgłoszenie 12” zleca zamknięcie, ale nie usunięcie: liczy się tylko przy narzędziu, które samo tak się nazywa.
_KONCZY = {
    "close": "zamknij zamknac zamykaj close",
    "archive": "zarchiwizuj zarchiwizowac archiwizuj archive",
    "end": "zakoncz zakonczyc end",
    "terminate": "zakoncz zakonczyc rozwiaz rozwiazac terminate",
    "revoke": "odbierz odebrac wycofaj wycofac revoke",
}


def _wartosci(v: object) -> list[str]:
    if isinstance(v, bool) or v is None:
        return []
    if isinstance(v, dict):
        return [x for k, y in v.items() if set(kolejne_slowa(str(k))) & (_RZECZ | _DO_KOGO) for x in _wartosci(y)]
    if isinstance(v, list):
        return [x for y in v for x in _wartosci(y)]
    t = " ".join(str(v).split())
    return [t] if 0 < len(t) <= 120 else []


def _nazwy(v: str) -> tuple[str, ...]:
    """„anna.nowak@firma.pl” człowiek nazwie też „Anna Nowak” albo „Anna”, a „/klienci/ala” samym „ala”."""
    if "@" in v:
        return (v, *zgody.imiona(re.sub(r"[._+-]+", " ", v.split("@")[0])))
    return (v, *zgody.imiona(v.rstrip("/").rsplit("/", 1)[-1].lstrip("#@")))


def _nazwane_pola(pola: list[tuple[str, object]], pasuje: Callable[[set[str]], bool]) -> list[tuple[str, ...]]:
    wartosci = dict.fromkeys(x for k, v in pola if pasuje(set(kolejne_slowa(k))) for x in _wartosci(v))
    return [_nazwy(x) for x in wartosci]


def skutek(
    nazwa: str, argumenty: dict, *, niszczy: bool = False, adres: str = "", czyja: str = zgody.SWOJE
) -> zgody.Skutek:
    """Skutek działania w podłączonej aplikacji: z jego nazwy, adresu i pól, nigdy z opisu od serwera albo od modelu."""
    tresc = argumenty.get("tresc") if adres else argumenty
    pola, czyny = _pola(tresc), kolejne_slowa(nazwa)
    if adres:
        czyny += [s for s in kolejne_slowa(_sciezka(adres)) if not s.isdigit()]
        pola += list(_pytanie(adres))
    czyny += [s for v in _wartosci_dzialania(pola) for s in kolejne_slowa(v)]
    if isinstance(q := dict(pola).get("query"), str) and re.search(r"\bmutation\b", q):
        czyny += kolejne_slowa(q)
    slowa = set(czyny)
    if slowa & _PLACI or rusza_pieniadze(nazwa):
        return zgody.Skutek(frozenset({zgody.R_PLATNOSC}), czyje=czyja)
    if niszczy or slowa & NISZCZY or (adres and nieodwracalne(adres, tresc)):
        o_czym = (slowa - ZMIANA - NISZCZY - _MIEJSCE) | _RZECZ
        rzecz = _nazwane_pola(pola, lambda k: bool(k & o_czym) and not (k & _MIEJSCE and not k & slowa))
        if adres:
            ostatni = _sciezka(adres).rsplit("/", 1)[-1]
            rzecz = [_nazwy(ostatni)] if ostatni else []
        czyny = tuple(x for k, v in _KONCZY.items() if k in slowa for x in v.split())
        return replace(zgody.usuwa(*rzecz[:MAX_RZECZY], czyje=czyja), czyny=czyny)
    if slowa & (_DOSTEP | DO_LUDZI):
        ludzie = tuple(_nazwane_pola(pola, lambda k: bool(k & _DO_KOGO))[:MAX_RZECZY])
        if slowa & _DOSTEP:
            return zgody.Skutek(frozenset({zgody.R_DOSTEP}), ludzie, czyja)
        return zgody.do_ludzi(*ludzie, czyje=czyja)
    return zgody.Skutek(czyje=czyja)
