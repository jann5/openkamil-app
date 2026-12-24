"""Zwykłe API (REST albo GraphQL) z kluczem w sejfie, dla usług bez serwera MCP.

Taka aplikacja ma trzy narzędzia: `pobierz` (odczyt), `wyslij` (zmiana, karta zgody) i `usun` (tylko przycisk na karcie).
Klucz dokłada kod przy wysyłaniu: model go nie widzi, a gdyby serwer odesłał go w odpowiedzi, zostaje zamazany.
Żądania idą wyłącznie pod adres podany przy podłączaniu (ten sam host i początek ścieżki), bez przekierowań.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, quote, quote_plus, unquote, urlencode, urlsplit, urlunsplit

from openkamil.aplikacje import skutki
from openkamil.wiedza import mcp
from openkamil.wiedza.mcp import BladWiedzy

if TYPE_CHECKING:
    from openkamil.aplikacje.rdzen import Diagnoza

HOSTY = (mcp.PUBLICZNY,)
ZMIANY = ("POST", "PUT", "PATCH")
ZAKAZANE_NAGLOWKI = frozenset(
    "authorization proxy-authorization cookie host content-length content-type transfer-encoding connection".split()
)
MAX_BLEDU = 1500
_KLUCZ_W_ADRESIE = re.compile(r"key|token|secret|passw|auth|appid|signature", re.IGNORECASE)

_SCIEZKA = {"type": "string", "description": "ścieżka po adresie aplikacji, np. /contacts/123"}
_PARAMETRY = {"type": "object", "description": 'parametry po znaku ? w adresie, np. {"limit": 20}'}
_NAGLOWKI = {"type": "object", "description": "dodatkowe nagłówki, których wymaga dokumentacja (klucz dokłada się sam)"}
_TRESC = {"description": "treść żądania: obiekt albo lista (pójdzie jako JSON)"}

NARZEDZIA: list[dict] = [
    {
        "name": "pobierz",
        "title": "Pobierz dane",
        "description": "Odczyt z API: GET pod podaną ścieżkę. Z `tresc` wysyła POST, ale tylko do wyszukiwania "
        "(ścieżka kończy się na search) i do zapytań GraphQL bez mutacji. Inny odczyt przez POST: `wyslij`.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sciezka": _SCIEZKA,
                "parametry": _PARAMETRY,
                "naglowki": _NAGLOWKI,
                "tresc": {"type": "object", "description": "warunki wyszukiwania albo zapytanie GraphQL"},
            },
            "required": ["sciezka"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "wyslij",
        "title": "Zmień dane",
        "description": "Utworzenie albo zmiana przez API: POST, PUT albo PATCH. Także każde żądanie, którego nie przyjmuje "
        "`pobierz` (np. GET, który coś robi).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "metoda": {"type": "string", "enum": [*ZMIANY, "GET"]},
                "sciezka": _SCIEZKA,
                "parametry": _PARAMETRY,
                "naglowki": _NAGLOWKI,
                "tresc": _TRESC,
                "formularz": {"type": "boolean", "description": "true: wyślij treść jak formularz zamiast JSON"},
            },
            "required": ["metoda", "sciezka"],
        },
        "annotations": {"readOnlyHint": False},
    },
    {
        "name": "usun",
        "title": "Usuń",
        "description": "Usunięcie przez API: DELETE pod podaną ścieżkę.",
        "inputSchema": {
            "type": "object",
            "properties": {"sciezka": _SCIEZKA, "parametry": _PARAMETRY, "naglowki": _NAGLOWKI},
            "required": ["sciezka"],
        },
        "annotations": {"destructiveHint": True},
    },
]


# --- żądanie ----------------------------------------------------------------------------------------------------------
def pelny_adres(baza: str, sciezka: str, parametry: dict | None = None) -> str:
    """Adres żądania. Zawsze pod adresem aplikacji: klucz nie może pójść do innego hosta ani innej części serwera."""
    b, t = urlsplit(baza), str(sciezka or "").strip()
    korzen = b.path.rstrip("/")
    if "://" in t:
        u = urlsplit(t)
        if (u.scheme, u.netloc.lower()) != (b.scheme, b.netloc):
            raise BladWiedzy(f"Ta aplikacja działa tylko pod adresem {baza}. Podaj samą ścieżkę, np. /contacts.")
        pelna, pytanie = u.path or "/", u.query
    else:
        czesc, _, pytanie = t.partition("?")
        pelna = korzen + ("/" + czesc.lstrip("/") if czesc.strip("/") else czesc and "/")
    czysta = unquote(unquote(pelna))
    if ".." in czysta.split("/") or "\\" in czysta or "#" in pelna or re.search(r"[\x00-\x20\x7f]", pelna):
        raise BladWiedzy("Ścieżka ma niedozwolone znaki (spacje zapisz jako %20, bez „..” i „#”).")
    if korzen and pelna != korzen and not pelna.startswith(korzen + "/"):
        raise BladWiedzy(f"Ta aplikacja działa tylko pod adresem {baza}. Podaj ścieżkę po tym adresie.")
    pary = []
    for k, v in (parametry or {}).items():
        for x in v if isinstance(v, list) else [v]:
            if x is not None:
                pary.append((str(k), str(x).lower() if isinstance(x, bool) else str(x)))
    pytanie = "&".join(x for x in (b.query, pytanie, urlencode(pary)) if x)
    return urlunsplit((b.scheme, b.netloc, _ascii(pelna), _ascii(pytanie), ""))


def _ascii(t: str) -> str:
    """Polskie litery i inne znaki spoza ASCII zapisane tak, jak wymaga adres (`%C5%82`); reszta bez zmian."""
    return re.sub(r"[^\x00-\x7f]+", lambda m: quote(m.group()), t)


def bez_klucza_w_adresie(baza: str) -> None:
    """Adres leży w pliku otwartym tekstem i widzi go model, więc klucz ma osobne, zaszyfrowane miejsce."""
    for k, _ in parse_qsl(urlsplit(baza).query, keep_blank_values=True):
        if _KLUCZ_W_ADRESIE.search(k):
            raise BladWiedzy(
                f"W adresie jest klucz („{k}”). Podaj adres bez niego, a w polu nagłówka wpisz „?{k}”: klucz wpisany "
                "osobno trafi do sejfu i będzie dokładany do adresu."
            )


def _z_kluczem(adres: str, dostep: dict[str, str] | None) -> tuple[str, dict[str, str]]:
    """(adres, nagłówki) z kluczem. Zapis „?nazwa” oznacza klucz w parametrze adresu, reszta to nagłówki."""
    naglowki = {k: v for k, v in (dostep or {}).items() if not k.startswith("?")}
    pary = [(k[1:], v) for k, v in (dostep or {}).items() if k.startswith("?")]
    if not pary:
        return adres, naglowki
    zajete = {k.casefold() for k, _ in parse_qsl(urlsplit(adres).query, keep_blank_values=True)}
    for k, _ in pary:
        if k.casefold() in zajete:
            raise BladWiedzy(f"Parametru {k} nie podajesz: klucz dokłada się sam.")
    return adres + ("&" if urlsplit(adres).query else "?") + urlencode(pary), naglowki


_JAK_METODA = "Do zmian służy `wyslij` z właściwą metodą, do usuwania `usun`."


def _naglowki(dodatkowe: object, dostep: dict[str, str] | None) -> dict[str, str]:
    h: dict[str, str] = {}
    if dodatkowe is not None and not isinstance(dodatkowe, dict):
        raise BladWiedzy('Nagłówki podaj jako obiekt, np. {"Api-Version": "2"}.')
    zajete = ZAKAZANE_NAGLOWKI | {k.casefold() for k in dostep or {}}
    for k, v in (dodatkowe or {}).items():
        k, v = str(k).strip(), str(v)
        if skutki.podmienia_metode(k, naglowek=True) or k.casefold() in ("x-original-url", "x-rewrite-url"):
            raise BladWiedzy(f"Nagłówka {k} nie można użyć: zmienia żądanie w inne. {_JAK_METODA}")
        if k.casefold() in zajete:
            raise BladWiedzy(f"Nagłówka {k} nie ustawiasz: klucz i typ treści dokładają się same.")
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", k) or re.search(r"[\r\n\x00]", v) or len(v) > 1000:
            raise BladWiedzy(f"Nagłówek {k[:64]} ma niedozwolone znaki.")
        h[k] = v
    return h | (dostep or {})


def _tylko_czyta(adres: str, tresc: dict) -> bool:
    """Czy POST z taką treścią jest odczytem: wyszukiwanie po warunkach albo GraphQL bez mutacji."""
    if skutki.graphql(adres):
        q = tresc.get("query")
        return isinstance(q, str) and not re.search(r"\b(mutation|subscription)\b", q, re.IGNORECASE)
    return urlsplit(adres).path.rstrip("/").rsplit("/", 1)[-1].casefold() in ("search", "_search")


def zawsze_karta(narzedzie: str, adres: str, tresc: object) -> bool:
    """Usunięcie i pieniądze: tylko przycisk na karcie, bez zgody słowami."""
    return narzedzie == "usun" or skutki.nieodwracalne(adres, tresc)


def przygotuj(baza: str, narzedzie: str, a: dict) -> tuple[str, str]:
    """(metoda, pełny adres) po sprawdzeniu argumentów. Wołane też przed kartą, żeby człowiek nie dostał złej."""
    if a.get("parametry") is not None and not isinstance(a["parametry"], dict):
        raise BladWiedzy('Parametry podaj jako obiekt, np. {"limit": 20}.')
    adres = pelny_adres(baza, a.get("sciezka") or "", a.get("parametry"))
    _naglowki(a.get("naglowki"), None)
    tresc = a.get("tresc")
    pola = [k for k, _ in parse_qsl(urlsplit(adres).query, keep_blank_values=True)]
    pola += [str(k) for k in tresc] if isinstance(tresc, dict) else []
    if podmiana := next((k for k in pola if skutki.podmienia_metode(k)), None):
        raise BladWiedzy(f"Pola {podmiana} nie można użyć: zmienia żądanie w inne. {_JAK_METODA}")
    if narzedzie == "usun":
        return "DELETE", adres
    dzialanie = skutki.dzialanie_w_adresie(adres)
    if narzedzie == "pobierz":
        if skutki.graphql_w_adresie(adres):
            raise BladWiedzy("Zapytanie GraphQL podaj w `tresc` (pole query), nie w adresie. Zmiany: `wyslij`.")
        if dzialanie:
            raise BladWiedzy(
                f"„{dzialanie}” w adresie wygląda na działanie, nie odczyt. Użyj narzędzia `wyslij` z metodą z "
                "dokumentacji, także GET (człowiek zatwierdzi kartę)."
            )
        if not tresc:
            return "GET", adres
        if not isinstance(tresc, dict) or not _tylko_czyta(adres, tresc):
            raise BladWiedzy("To wygląda na zmianę, nie odczyt. Użyj narzędzia `wyslij` (człowiek zatwierdzi kartę).")
        return "POST", adres
    metoda = str(a.get("metoda") or "").upper()
    if metoda == "GET" and (dzialanie or skutki.graphql_w_adresie(adres)):
        if tresc:
            raise BladWiedzy("GET nie ma treści: podaj dane w `parametry`.")
        return metoda, adres
    if metoda not in ZMIANY:
        raise BladWiedzy("Metoda musi być jedną z: POST, PUT, PATCH. Do usuwania służy `usun`, do odczytu `pobierz`.")
    if a.get("formularz") and not isinstance(a.get("tresc") or {}, dict):
        raise BladWiedzy("Treść formularza podaj jako obiekt.")
    return metoda, adres


def zamaz(tekst: str, dostep: dict[str, str] | None) -> str:
    """Klucz odesłany przez serwer (np. w opisie błędu) nie trafia do modelu."""
    for v in (dostep or {}).values():
        for s in {v, v.split(" ", 1)[-1], quote(v, safe=""), quote_plus(v)}:
            if len(s) >= 6:
                tekst = tekst.replace(s, "[klucz]")
    return tekst


def _tekst(r: mcp.Odpowiedz) -> str:
    typ = r.naglowki.get("content-type", "").split(";")[0].strip().casefold()
    if not r.tresc:
        return "(pusta odpowiedź)"
    try:
        return json.dumps(json.loads(r.tresc), ensure_ascii=False, separators=(",", ":"))
    except ValueError:
        pass
    if typ.startswith("text/") or "xml" in typ or not typ:
        return r.tresc.decode("utf-8", "replace")
    return f"[plik {typ}, {len(r.tresc)} B: tego narzędzia używaj do danych, nie do pobierania plików]"


def wywolaj(baza: str, dostep: dict[str, str] | None, narzedzie: str, a: dict, max_wyniku: int) -> tuple[str, bool]:
    """(tekst, czy błąd). Tekst zaczyna się od kodu HTTP, żeby model wiedział, co odpowiedział serwer."""
    metoda, adres = przygotuj(baza, narzedzie, a)
    tresc = a.get("tresc") if metoda != "GET" and narzedzie != "usun" else None
    pola: dict = {"formularz": tresc or {}} if a.get("formularz") and metoda != "GET" else {"json_": tresc}
    adres, klucz = _z_kluczem(adres, dostep)
    r = mcp.zadanie(metoda, adres, HOSTY, naglowki=_naglowki(a.get("naglowki"), klucz), **pola)
    if 300 <= r.status < 400:
        cel = zamaz(r.naglowki.get("location", "")[:300], dostep)
        return f"HTTP {r.status}: serwer przenosi pod {cel or 'inny adres'}. Podaj właściwą ścieżkę.", True
    tekst = zamaz(_tekst(r), dostep)
    if r.status >= 400:
        powod = {
            401: "serwer nie przyjął klucza (właściciel może wpisać nowy: OpenKamil → Ustawienia → Aplikacje i poczta)",
            403: "ten klucz nie ma do tego uprawnień",
            404: "nie ma nic pod tą ścieżką",
            429: "za dużo zapytań, spróbuj za chwilę",
        }.get(r.status, "serwer odrzucił żądanie" if r.status < 500 else "serwer usługi ma problem po swojej stronie")
        if r.status >= 500 and narzedzie != "pobierz":
            raise mcp.BrakOdpowiedzi(f"HTTP {r.status}: {powod}.\n{tekst[:MAX_BLEDU]}\n")
        return f"HTTP {r.status}: {powod}.\n{tekst[:MAX_BLEDU]}", True
    if len(tekst) > max_wyniku:
        tekst = tekst[:max_wyniku] + "\n… (ucięte; zawęź parametrami, np. limitem albo stroną)"
    dalej = r.naglowki.get("link", "")
    if 'rel="next"' in dalej:
        tekst += f"\nNastępna strona: {zamaz(dalej[:500], dostep)}"
    return f"HTTP {r.status}\n{tekst}", False


# --- próba połączenia -------------------------------------------------------------------------------------------------
def rozpoznaj(baza: str, dostep: dict[str, str] | None, sprawdz: str | None) -> Diagnoza:
    """Próba odczytu. Mówi wprost, czy klucz naprawdę zadziałał, czy tylko serwer odpowiada."""
    from openkamil.aplikacje.rdzen import TEKSTY, Diagnoza

    def kod(d: dict[str, str] | None) -> int:
        adres, naglowki = _z_kluczem(pelny_adres(baza, sprawdz or ""), d)
        return mcp.zadanie("GET", adres, HOSTY, naglowki=naglowki).status

    try:
        s = kod(dostep)
        if s == 401:
            return Diagnoza("odrzucony" if dostep else "klucz", TEKSTY["odrzucony" if dostep else "klucz"])
        if s == 429:
            return Diagnoza("tempo", TEKSTY["tempo"])
        if s >= 500:
            return Diagnoza("awaria", TEKSTY["awaria"])
        if sprawdz and s == 403:
            return Diagnoza("brak_uprawnien", TEKSTY["brak_uprawnien"])
        if sprawdz and not 200 <= s < 300:
            return Diagnoza(
                "zly_adres", f"Ścieżka do sprawdzenia ({sprawdz}) zwróciła HTTP {s}. Sprawdź adres w dokumentacji."
            )
        if not dostep:
            return Diagnoza("ok", TEKSTY["ok"], list(NARZEDZIA))
        potwierdzony = 200 <= s < 300 and kod(None) in (401, 403)
    except BladWiedzy as e:
        return Diagnoza("niedostepny", str(e))
    if potwierdzony:
        return Diagnoza("ok", "Połączenie działa, serwer przyjął klucz.", list(NARZEDZIA))
    return Diagnoza("ok", "Serwer odpowiada. Czy przyjmuje klucz, okaże się przy pierwszym użyciu.", list(NARZEDZIA))
