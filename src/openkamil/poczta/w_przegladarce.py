"""Poczta w przeglądarce Kamila: „Zaloguj się do Gmaila / Outlooka” jednym kliknięciem, bez hasła do aplikacji.

Przycisk otwiera stronę poczty na nowej karcie Kamila. Gdy przeglądarka jest już zalogowana, od razu to zapisujemy;
inaczej prosimy człowieka o pomoc (kafelek „Przejmij przeglądarkę”), a on loguje się jak zwykle (kod z telefonu,
passkey). Samemu „Gotowe” nie wierzymy: zapisujemy skrzynkę dopiero, gdy karta naprawdę pokazuje pocztę. Logowanie
zostaje w profilu przeglądarki Kamila; tu są tylko usługa, adres i data, bez haseł i tokenów. Kamil czyta maile na
tej stronie, a wysyła tylko przez przegladarka_zatwierdz_klik: karta albo ta sama zgoda, co przy poczta_wyslij.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.poczta.konta import _katalog, _zapisz_plik
from openkamil.przegladarka import wybor
from openkamil.przegladarka.przegladarki import GLOWNA
from openkamil.zdania_serwera import tu


@dataclass(frozen=True)
class Usluga:
    nazwa: str
    adres: str
    hosty: tuple[str, ...]
    reklama: str = ""  # tu trafia ktoś niezalogowany zamiast do skrzynki: strona o usłudze, bez pól logowania
    logowanie: str = ""  # stąd prosto do logowania, a zalogowaną osobę od razu do skrzynki, bez pytania
    # (bez tego adresu Kamil klika „Zaloguj się” na tej stronie)


USLUGI = {
    "gmail": Usluga(
        "Gmail",
        "https://mail.google.com/mail/",
        ("mail.google.com",),
        "workspace.google.com",
        "https://accounts.google.com/ServiceLogin?service=mail&continue={}",
    ),
    "outlook": Usluga(
        "Outlook",
        "https://outlook.office.com/mail/",
        ("outlook.office.com", "outlook.office365.com", "outlook.live.com"),
        "www.microsoft.com",
    ),
}
TYLKO_W_APLIKACJI = tu("Przeglądarka Kamila działa tylko w aplikacji OpenKamil na komputerze.")
WYLACZONA_NA_SERWERZE = (
    "Przeglądarka Kamila jest na tym serwerze wyłączona. Podłącz skrzynkę adresem i hasłem na tym samym ekranie: "
    "Ustawienia › Aplikacje i poczta."
)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

log = logging.getLogger(__name__)
_blokada = threading.Lock()
_sprawdzanie = threading.Lock()  # kafelek i okno pytają naraz: drugi czeka na wynik pierwszego
_czeka: dict[str, tuple[str, str, str]] = {}  # id prośby -> (usługa, karta, przeglądarka)
_nieudane: dict[str, str] = {}  # id prośby -> co powiedzieć człowiekowi, gdy po „Gotowe” skrzynki nadal nie widać


def _plik():
    return _katalog() / "przegladarka.json"


def _wczytaj() -> dict[str, dict]:
    try:
        d = json.loads(_plik().read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if k in USLUGI and isinstance(v, dict)} if isinstance(d, dict) else {}


def _zauwazone() -> dict[str, dict]:
    """Skrzynki, które Kamil sam zobaczył zalogowane, otwierając stronę poczty: człowiek nie klikał żadnego przycisku."""
    wynik: dict[str, dict] = {}
    for w in wybor.z_kontami(wlasciciel=True):
        for k in wybor.konta(w["id"]):
            usluga = next((u for u, x in USLUGI.items() if k.get("strona") in x.hosty), None)
            if usluga and not (wynik.get(usluga) or {}).get("adres"):
                wynik[usluga] = {"adres": k.get("login") or None}
    return wynik


def zalogowane() -> list[dict]:
    """Skrzynki zalogowane w przeglądarce Kamila: [{"usluga", "nazwa", "adres", "strona", "kiedy"}]. To poczta
    właściciela: innym osobom nie mówimy ani adresu, ani tego, że jest."""
    zauwazone, zapisane = _zauwazone(), _wczytaj()
    return [
        {
            "usluga": k,
            "nazwa": USLUGI[k].nazwa,
            "adres": v.get("adres") or None,
            "strona": USLUGI[k].adres,
            "kiedy": v.get("kiedy") or "",
        }
        for k, v in (zauwazone | {k: (zauwazone.get(k) or {}) | _pelne(v) for k, v in zapisane.items()}).items()
    ]


def zapomnij(usluga: str) -> bool:
    """Kamil przestaje traktować tę pocztę jako zalogowaną (wylogowanie robi człowiek na stronie)."""
    with _blokada:
        d = _wczytaj()
        bylo = d.pop(usluga, None) is not None
        if bylo:
            _zapisz_plik(_plik(), json.dumps(d, ensure_ascii=False, indent=1).encode())
    if usluga not in USLUGI:
        return bylo
    bylo = bylo or usluga in _zauwazone()
    for w in wybor.z_kontami(wlasciciel=True):
        for host in USLUGI[usluga].hosty:
            wybor.wylogowano(w["id"], host)
    return bylo


def wylogowano(host: str) -> None:
    """Strona tej poczty znów chce logowania: Kamil nie mówi już, że jest w niej zalogowany."""
    usluga = next((k for k, u in USLUGI.items() if host in u.hosty), None)
    with _blokada:
        d = _wczytaj()
        if usluga and d.pop(usluga, None) is not None:
            _zapisz_plik(_plik(), json.dumps(d, ensure_ascii=False, indent=1).encode())


def _pelne(v: dict) -> dict:
    return {k: x for k, x in v.items() if x}


def _zapisz(usluga: str, adres: str | None, id_: str = GLOWNA) -> dict:
    with _blokada:
        d = _wczytaj()
        d[usluga] = {"adres": adres or (d.get(usluga) or {}).get("adres"), "kiedy": datetime.now(UTC).isoformat()}
        _zapisz_plik(_plik(), json.dumps(d, ensure_ascii=False, indent=1).encode())
    wybor.zapisz_konto(id_, USLUGI[usluga].hosty[0], adres or "")
    return next(z for z in zalogowane() if z["usluga"] == usluga)


def w_skrzynce(usluga: str, adres: str, tytul: str) -> tuple[bool, str | None]:
    """Czy karta pokazuje skrzynkę (a nie logowanie czy stronę reklamową) i jaki adres e-mail widać w tytule."""
    u = urlsplit(adres or "")
    jest = (u.hostname or "").lower() in USLUGI[usluga].hosty and u.path.startswith("/mail")
    adresy = EMAIL.findall(tytul or "")  # ostatni: wcześniejszy bywa w temacie cudzego maila
    return jest, (adresy[-1].lower() if jest and adresy else None)


def reklama(adres: str) -> Usluga | None:
    """Usługa, o której opowiada ta strona, gdy to nie skrzynka ani logowanie (np. workspace.google.com/intl/pl/gmail/)."""
    u = urlsplit(adres or "")
    host = (u.hostname or "").lower()
    return next((x for k, x in USLUGI.items() if x.reklama == host and k in u.path.lower()), None)


def do_logowania(cel: str, jest: str) -> str:
    """Skrzynka z adresu `cel` nie jest zalogowana i jej strona przeniosła na reklamę (`jest`): adres logowania, które
    wraca do `cel`. Pusto: skrzynka albo logowanie już tam jest, więc zalogowanej osoby to nigdy nie rusza."""
    c, host = urlsplit(cel or ""), (urlsplit(jest or "").hostname or "").lower()
    u = next((u for u in USLUGI.values() if (c.hostname or "").lower() in u.hosty), None)
    if u is None or not u.logowanie or host != u.reklama:
        return ""
    return u.logowanie.format(quote(cel if c.path.startswith("/mail") else u.adres, safe=":/"))


def _znana(usluga: str) -> str:
    """Przeglądarka, w której ta poczta jest już zalogowana; bez niej pierwsza."""
    hosty = USLUGI[usluga].hosty
    znane = [w["id"] for w in wybor.z_kontami(wlasciciel=True) if any(wybor.zna_poczte(w["id"], h) for h in hosty)]
    return next(iter(znane), GLOWNA)


def _karta(b, karta: str) -> dict:
    return next((k for k in b.karty() if k["id"] == karta), {"adres": "", "tytul": ""})


def _do_prywatnej(b, karta: str, id_: str, adres: str):  # noqa: ANN001, ANN202
    """Człowiek dopiero się zaloguje, więc w swojej prywatnej przeglądarce: zespół nie dostanie tej poczty przy okazji.
    Gdy prywatnej nie da się otworzyć, zostaje karta, która już jest."""
    from openkamil.przegladarka import narzedzia_przegladarki as np
    from openkamil.przegladarka.cdp import BladCDP
    from openkamil.przegladarka.okno import BladPrzegladarki

    try:
        w, _ = wybor.do_wlasnej_poczty(WLASCICIEL)
        if w["id"] == id_:
            return b, karta, id_
        inne = np.okno(w["id"])
        nowa = inne.nowa_karta(adres)
        inne.czekaj(nowa, 12)
    except (BladCDP, BladPrzegladarki) as e:
        log.warning("poczta: prywatna przeglądarka się nie otworzyła (%s)", type(e).__name__)
        return b, karta, id_
    with contextlib.suppress(BladCDP, BladPrzegladarki):
        b.zamknij_karte(karta)
    wybor.zapowiedz_prywatna(w["id"])
    return inne, nowa, w["id"]


def _podpis(id_: str) -> tuple[str, str]:
    """Nazwa i kolor przeglądarki na kafelku, gdy jest ich kilka."""
    lista = wybor.z_kontami(wlasciciel=True)
    w = next((w for w in lista if w["id"] == id_), None) if len(lista) > 1 else None
    return (w["nazwa"], wybor.BARWY.get(w.get("kolor") or "", "")) if w else ("", "")


def zacznij(usluga: str, zadanie: str = "") -> dict:
    """Otwiera pocztę na karcie Kamila. Zwraca {"zalogowana": dict | None, "prosba": id | None}."""
    from openkamil import uwaga
    from openkamil.przegladarka import narzedzia_przegladarki as np

    if usluga not in USLUGI:
        raise BladPamieci("usługa: gmail albo outlook")
    u = USLUGI[usluga]
    if not np.czlowiek_przejmie():
        raise BladPamieci(WYLACZONA_NA_SERWERZE if np.na_serwerze() else TYLKO_W_APLIKACJI)
    with np._blokada:  # noqa: SLF001 - jedno okno na proces: polecenia po kolei
        id_ = _znana(usluga)
        b = np.okno(id_)
        if not isinstance(b, np.Z_CZLOWIEKIEM):
            raise BladPamieci(TYLKO_W_APLIKACJI)
        karta = b.nowa_karta(u.adres)
        b.czekaj(karta, 12)
        k = _karta(b, karta)
        jest, adres = w_skrzynce(usluga, k["adres"], k["tytul"])
        if jest:
            return {"zalogowana": _zapisz(usluga, adres, id_), "prosba": None}
        b, karta, id_ = _do_prywatnej(b, karta, id_, u.adres)
        k = _karta(b, karta)
        if logowanie := do_logowania(u.adres, k["adres"]):  # człowiek ma zobaczyć logowanie, a nie reklamę
            b.nawiguj(karta, logowanie)
            k = _karta(b, karta)
        jest, adres = w_skrzynce(usluga, k["adres"], k["tytul"])
        if jest:
            return {"zalogowana": _zapisz(usluga, adres, id_), "prosba": None}
        opis = f"Zaloguj się do {u.nazwa} i kliknij „Gotowe”, gdy zobaczysz skrzynkę."
        r = b.przejmij(karta, "logowanie", opis, pokaz=True, sprawdz=False)
    if not r["id"]:
        raise BladPamieci("Nie udało się pokazać okna logowania. Spróbuj jeszcze raz.")
    uwaga.zapisz(r["id"], "logowanie", opis, urlsplit(k["adres"]).hostname or "", "aplikacja", "", *_podpis(id_))
    if zadanie:
        uwaga.ustaw_zadanie(r["id"], zadanie)
    with _blokada:
        _czeka[r["id"]] = (usluga, karta, id_)
        _nieudane.pop(r["id"], None)
    return {"zalogowana": None, "prosba": r["id"]}


def czekajace() -> list[str]:
    """Id próśb o logowanie do poczty, których końca jeszcze nie sprawdziliśmy."""
    with _blokada:
        return list(_czeka)


def po_prosbie(id_: str, stan: str) -> dict | None:
    """Prośba o logowanie do poczty skończyła się „Gotowe”: sprawdza kartę i zapisuje skrzynkę, gdy naprawdę w niej jest.

    Zwraca zapisaną skrzynkę albo None (to nie nasza prośba, jeszcze czeka, już zapisana albo anulowana).
    BladPamieci ze zdaniem dla człowieka, gdy strona dalej chce logowania albo okna nie da się sprawdzić. Każde
    następne pytanie o tę samą prośbę dostaje to samo zdanie, żeby kafelek nie pokazał „Gotowe” bez skrzynki.
    """
    with _sprawdzanie:
        if id_ in _nieudane:
            raise BladPamieci(_nieudane[id_])
        try:
            return _po_prosbie(id_, stan)
        except BladPamieci as e:
            _nieudane[id_] = str(e)
            raise


def _po_prosbie(id_: str, stan: str) -> dict | None:
    from openkamil import uwaga
    from openkamil.przegladarka import narzedzia_przegladarki as np

    with _blokada:
        if id_ not in _czeka or stan == uwaga.CZEKA:
            return None
        usluga, karta, przegladarka = _czeka.pop(id_)
    if stan != uwaga.ZROBIONE:
        return None
    try:
        with np._blokada:  # noqa: SLF001
            b = np.okno(przegladarka)
            b.czekaj(karta, 8)
            k = _karta(b, karta)
    except Exception as e:  # noqa: BLE001 - okno mogło się zamknąć albo przestać odpowiadać
        log.warning("poczta %s: nie udało się sprawdzić karty po logowaniu (%s)", usluga, type(e).__name__)
        nazwa = USLUGI[usluga].nazwa if usluga in USLUGI else usluga
        raise BladPamieci(
            f"Nie udało się sprawdzić logowania do {nazwa}: okno przeglądarki Kamila zamknęło się albo nie "
            f"odpowiada. Kliknij „Zaloguj się do {nazwa}” jeszcze raz."
        ) from None
    jest, adres = w_skrzynce(usluga, k["adres"], k["tytul"])
    if not jest:
        nazwa = USLUGI[usluga].nazwa
        raise BladPamieci(
            f"Strona {nazwa} nadal prosi o logowanie, więc skrzynka nie jest jeszcze podłączona. "
            f"Kliknij „Zaloguj się do {nazwa}” jeszcze raz i dokończ logowanie, aż zobaczysz skrzynkę."
        )
    return _zapisz(usluga, adres, przegladarka)
