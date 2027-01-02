"""Telefon jako pilot do Kamila na komputerze: parowanie kodem QR i rozmowa przez przekaźnik w UE.

- Komputer łączy się z przekaźnikiem wychodząco (WebSocket), więc w domu nie trzeba otwierać portów.
- Każdy sparowany telefon ma własny klucz 256 bit z kodu QR. Wiadomości w obie strony są szyfrowane AES-GCM tym kluczem;
  przekaźnik widzi tylko szyfrogram i identyfikator urządzenia. Klucz jest w adresie po znaku #, więc nie trafia na serwer.
- Telefon może tylko: zapytać o stan, pobrać listę modeli konta, zlecić pracę (z wyborem konta, modelu i wysiłku),
  dołączyć do niej pliki, śledzić jej postęp, zatrzymać ją, odebrać wynik, pobrać gotowy plik Kamila oraz zatwierdzić,
  odrzucić albo poprawić szkic czekający na zgodę właściciela (jak w oknie aplikacji). Ekrany aplikacji (Pliki,
  Zaplanowane, Pamięć, Firma, Umiejętności, Zgody) działają na nim przez zamkniętą listę żądań (telefon_api.py).
  Logowania kont AI, haseł, tokenów komunikatorów i parowania telefonów na niej nie ma. Konta AI i ich poświadczenia
  nie opuszczają komputera.
- Duża odpowiedź ekranu jedzie kawałkami jak plik: komputer trzyma ją chwilę w pamięci, a telefon prosi o kolejne części.
- Pliki jadą kawałkami (MAX_KAWALEK), każdy w osobnej zaszyfrowanej wiadomości, bo przekaźnik ma limit wielkości.
  Plik z telefonu trafia do katalogu zlecenia tego telefonu (inny telefon ani okno aplikacji go nie nadpiszą),
  a Kamil czyta go jak plik dołączony w oknie aplikacji.
- Decyzja o szkicu z telefonu jest ważna kilka minut (WAZNOSC_DECYZJI_MS): kliknięcie, które przeleżało w kolejce
  przekaźnika, gdy komputer spał, nie wykona się po godzinach.
- Bez wyboru z telefonu zlecenie idzie na konto, model i wysiłek ostatnio wybrane w aplikacji na komputerze.
- Odłączenie telefonu usuwa jego klucz: od tej chwili jego wiadomości są odrzucane. Komputer zostawia sobie tylko klucz
  odłączenia (HMAC klucza pary, klucz_odlaczenia) i nim szyfruje jedną wiadomość `odlaczony`: od razu po odłączeniu
  (przekaźnik przechowa ją, gdy telefon jest zamknięty) i w odpowiedzi na każdą późniejszą wiadomość tego telefonu.
  Telefon wtedy zapomina parę i prosi o nowy kod QR. Obcy tego nie podrobi, bo klucza odłączenia nie wyliczy bez klucza
  z kodu QR, a klucz odłączenia nie odczyta ani nie podrobi zwykłych wiadomości telefonu.
- Powiadomienia (Web Push, patrz webpush.py): telefon sam je włącza i wyłącza. Komputer zapamiętuje jego subskrypcję
  i po skończonym zleceniu z tego telefonu wysyła krótkie „Kamil skończył” albo „Kamil czeka na Twoją zgodę”,
  bez treści zlecenia. Odłączenie telefonu usuwa też subskrypcję.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.exc import SQLAlchemyError

from openkamil import (
    dlugie,
    drugi_komputer,
    klucz_serwera,
    polecenia,
    samo_tak,
    slowa_rozmow,
    telefon_api,
    urzadzenia,
)
from openkamil.config import ustawienia
from openkamil.czuwanie import Czuwanie, czekaj, przerwa_po
from openkamil.odebrane_zdarzenia import UMIE as UMIE_POTWIERDZAC
from openkamil.odebrane_zdarzenia import Odebrane
from openkamil.przegladarka import goscie, logowanie_z_telefonu, na_zywo, zdalnie
from openkamil.rozmowa import spoznienie
from openkamil.telefon_na_zywo import UMIE as UMIE_NA_ZYWO
from openkamil.telefon_na_zywo import NaZywo
from openkamil.webpush import WebPush, czysta_subskrypcja
from openkamil.zdania_serwera import na_serwerze, tu
from openkamil.zmiany_rozmow import zmiany

log = logging.getLogger(__name__)

PLIK = "telefon.json"
PLIK_WYBORU = "wybor_pracy.json"  # konto, model i wysiłek ostatnio wybrane w oknie aplikacji
MAX_URZADZEN = 10
MAX_WIDZIANYCH = 500  # identyfikatory ostatnich wiadomości z każdego urządzenia (ochrona przed powtórzeniem)
WAZNOSC_MS = 3 * 24 * 3600 * 1000  # starszych wiadomości nie wykonujemy (przekaźnik trzyma kolejkę do 2 dni)
MAX_TEKST = 8000
# Pytania o stan i ruchy w oknie na żywo: po restarcie nic nie znaczą, więc potwierdzamy je bez zapisu na dysk.
# Loginu i hasła (też zaszyfrowanych) nie zapisujemy nigdy: po restarcie człowiek wpisuje je jeszcze raz.
OKNO = (*zdalnie.TYPY, *logowanie_z_telefonu.TYPY)
ULOTNE = ("ping", "slucham", "api_dalej", "modele", "szkice", "szkic", "pobierz", "push_klucz", *OKNO)
WAZNOSC_DECYZJI_MS = 10 * 60 * 1000  # zatwierdzenie, odrzucenie i poprawka szkicu z telefonu
# Przekaźnik przyjmuje wiadomość do 256 KB; szyfrogram w base64 jest o 1/3 większy od treści, więc treść do ok. 170 KB.
MAX_TRESC = 170_000
MAX_PODGLAD = 3000  # podgląd szkicu w wiadomości do telefonu (całość jest w aplikacji na komputerze)
MAX_SZKICOW = 30
# Bajty pliku w jednej wiadomości: w base64 i jako szyfrogram mieszczą się w limicie przekaźnika w obie strony.
MAX_KAWALEK = 96 * 1024
MAX_WYSYLEK = 3  # pliki z telefonów składane naraz w pamięci komputera
WAZNOSC_WYSYLKI_S = 10 * 60  # przerwana wysyłka po tym czasie znika z pamięci
MAX_POBIERANY = 50 * 1024 * 1024  # większy plik Kamila telefon zobaczy tylko w aplikacji na komputerze
MAX_POBIERANY_Z_SERWERA = 200 * 1024 * 1024  # na serwerze innej drogi do pliku nie ma, więc idzie cały
MAX_SKLADANYCH = 200 * 1024 * 1024  # tyle razem mogą ważyć pliki składane naraz w pamięci serwera
MAX_CZEKAJACYCH = 16 * 1024 * 1024  # bajty dużych odpowiedzi ekranów trzymanych naraz dla telefonów
WAZNOSC_ODPOWIEDZI_S = 2 * 60  # tyle telefon ma na dociągnięcie reszty dużej odpowiedzi
UMIE = ["api"]  # co ten komputer potrafi oprócz zleceń; starsza aplikacja tego pola nie wysyła
TEKST_POWIADOMIENIA_GOTOWE = "Kamil skończył"
TEKST_POWIADOMIENIA_ZGODA = "Kamil czeka na Twoją zgodę"
# Telefon w aplikacji po angielsku dostaje te same dwa komunikaty po angielsku (język podaje telefon przy włączaniu).
TEKSTY_POWIADOMIEN = {
    "pl": (TEKST_POWIADOMIENIA_GOTOWE, TEKST_POWIADOMIENIA_ZGODA),
    "en": ("Kamil is done", "Kamil is waiting for your approval"),
}
MAX_ODLACZONYCH = 50  # tyle odłączonych telefonów komputer jeszcze rozpoznaje (najstarsze wypadają)
# Tyle po ostatnim odłączeniu komputer trzyma połączenie z przekaźnikiem, nawet bez sparowanych telefonów, żeby
# odłączony telefon, który był wyłączony, dowiedział się o tym przy następnym otwarciu.
CZUWANIE_PO_ODLACZENIU_S = 30 * 24 * 3600
ODLACZONY_CO_S = 10  # najwyżej jedna odpowiedź `odlaczony` na tyle sekund dla jednego telefonu
KIERUNEK_ODLACZENIA = "odl"
# Serwer jednej osoby: dane parowania idą przez stronę do przeglądarki. Nieodebrane w tym czasie tracą ważność.
WAZNOSC_PAROWANIA_S = 10 * 60
NOWE_URZADZENIE = {
    "pl": "Nowe urządzenie ma dostęp do Kamila. To nie Ty? Odłącz je.",
    "en": "A new device can now use Kamil. Not you? Disconnect it.",
}
_ID_ZLECENIA = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _z_b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _numer(x: object) -> int | None:
    return x if type(x) is int and x >= 0 else None


def _numer_zlecenia(t: dict) -> int | None:
    """Numer wiadomości osoby w rozmowie z telefonu. Starszy telefon nie podaje go wprost, ale przysyła nowe wiadomości."""
    if (nr := _numer(t.get("wiadomosc"))) is not None:
        return nr
    watek = t.get("watek")
    msgs = watek.get("msgs") if isinstance(watek, dict) else None
    moje = [m.get("id") for m in msgs if isinstance(m, dict) and m.get("kto") == "ty"] if isinstance(msgs, list) else []
    return _numer(moje[-1]) if moje else None


def _wlasne(t: dict) -> str | None:
    """Co w wiadomości wpisała sama osoba, gdy resztę ułożył program. None: telefon tego nie rozróżnia."""
    return w if isinstance(w := t.get("wlasne"), str) else None


def _teraz() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def aad(pokoj: str, urzadzenie: str, kierunek: str) -> bytes:
    """Dane powiązane z szyfrogramem: wiadomości nie da się przenieść do innego pokoju, urządzenia ani odbić z powrotem."""
    return f"openkamil|{pokoj}|{urzadzenie}|{kierunek}".encode()


def klucz_odlaczenia(klucz: bytes, pokoj: str, urzadzenie: str) -> bytes:
    """Klucz tylko do wiadomości „ten telefon jest odłączony”. Wylicza go ten, kto zna klucz pary (komputer i telefon);
    z niego samego nie da się odtworzyć klucza pary (telefon liczy to samo w telefonProtokol.ts)."""
    return hmac.new(klucz, f"openkamil|odlaczony|{pokoj}|{urzadzenie}".encode(), hashlib.sha256).digest()


def szyfruj(klucz: bytes, pokoj: str, urzadzenie: str, kierunek: str, tresc: dict) -> str:
    nonce = os.urandom(12)
    return _b64(nonce + AESGCM(klucz).encrypt(nonce, json.dumps(tresc).encode(), aad(pokoj, urzadzenie, kierunek)))


def odszyfruj(klucz: bytes, pokoj: str, urzadzenie: str, kierunek: str, dane: str) -> dict:
    surowe = _z_b64(dane)
    return json.loads(AESGCM(klucz).decrypt(surowe[:12], surowe[12:], aad(pokoj, urzadzenie, kierunek)))


@dataclass
class Praca:
    """Co zlecenie z telefonu dostaje oprócz treści: wiadomości o postępie do telefonu, „Zatrzymaj” i własne słowa
    osoby (zgoda wprost w nich działa jak w oknie aplikacji)."""

    postep: Callable[[str], None] | None = None
    w_kolejce: Callable[[int], None] | None = None
    zaczynam: Callable[[], None] | None = None
    slowa: tuple[str, ...] = ()
    sterowanie: object | None = None  # openkamil.sterowanie.Sterowanie
    zalaczniki: Path | None = None  # katalog z plikami dołączonymi z telefonu do tego zlecenia
    rozmowa: Rozmowa | None = None  # wątek wspólny z oknem aplikacji, do którego trafią kroki i wynik
    dodatki: dict = field(default_factory=dict)


# (tekst, historia, wybór, praca) -> {tekst, dostawca, ok, szkice?, pliki?} albo (tekst, dostawca, ok);
# wybór: {dostawca, konto, model, wysilek} albo None
Wykonaj = Callable[[str, str, dict | None, Praca], dict | tuple[str, str | None, bool]]
Konta = Callable[[], list[dict]]
Modele = Callable[[str, str | None], list[dict]]  # (dostawca, konto) -> katalog modeli konta

_WZORY_WYBORU = {
    "dostawca": re.compile(r"^(claude|chatgpt|gemini|lokalny|copilot|cursor|grok)$"),
    "konto": re.compile(r"^[a-z0-9_-]{1,40}$"),
    "model": re.compile(r"^[A-Za-z0-9._:/@-]{1,120}$"),
    "wysilek": re.compile(r"^[a-z]{1,20}$"),
}


class Zgody:
    """Szkice czekające na zgodę właściciela komputera, tak jak w oknie aplikacji. Wyniki to słowniki w kształcie
    odpowiedzi API (SzkicApi, Rozstrzygniecie). Bez tej części (np. serwer zespołu) telefon tylko zleca."""

    def lista(self) -> list[dict]:
        raise NotImplementedError

    def jeden(self, sid: int) -> dict | None:
        raise NotImplementedError

    def zatwierdz(self, sid: int, wybor: str | None = None) -> dict:
        """`wybor`: klucz przycisku na karcie z wyborem (starsza aplikacja go nie wysyła: wtedy najwęższy)."""
        raise NotImplementedError

    def odrzuc(self, sid: int, uwaga: str | None = None) -> tuple[dict, str | None]:
        """Rozstrzygnięcie i, przy poprawce szkicu z aplikacji, polecenie dla Kamila (telefon wysyła je jako zlecenie
        w tym samym wątku). Poprawka szkicu ze Slacka albo Teams idzie w tamtej rozmowie (polecenie None)."""
        raise NotImplementedError


class Pliki:
    """Pliki zleceń z telefonu: dołączone do zlecenia (Kamil czyta ich treść) i gotowe pliki Kamila do pobrania. Błąd to
    ValueError ze zdaniem dla człowieka (telefon pokazuje je przy zleceniu). Bez tej części telefon plików nie wysyła."""

    def sprawdz(self, nazwa: str, rozmiar: int) -> None:
        """Przed wysyłką: czy Kamil przeczyta ten plik i czy mieści się w limicie (żeby nie wysyłać go na darmo)."""
        raise NotImplementedError

    def zapisz(self, zlecenie: str, nazwa: str, tresc: bytes) -> dict:
        raise NotImplementedError

    def wejscie(self, zlecenie: str) -> Path | None:
        raise NotImplementedError

    def otworz(self, klucz: str) -> Path:
        raise NotImplementedError


class Rozmowa:
    """Jedno zlecenie z telefonu w rozmowie wspólnej z oknem aplikacji: wynik zapisuje się od razu w tej rozmowie."""

    zlecenie: str

    def koniec(self) -> None:
        """Po pracy, także nieudanej (wynik jest już wtedy w rozmowie)."""
        raise NotImplementedError


class Rozmowy:
    """Te same rozmowy na telefonie i w oknie aplikacji. Bez tej części (np. serwer zespołu) telefon ma swoje."""

    def przyjmij(self, zlecenie: str, tekst: str, watek: object, uwagi: str, sterowanie: object) -> Rozmowa:
        """`watek`: rozmowa z telefonu z nową wiadomością i miejscem na odpowiedź (starszy telefon go nie wysyła)."""
        raise NotImplementedError

    def po_usunieciu_danych(self, tekst: str, t: dict) -> dict | None:
        """Zlecenie bez tego, co człowiek usunął z komputera, zanim ten telefon się o tym dowiedział. None: samo
        zlecenie jest sprzed usunięcia, więc go nie wykonujemy."""
        return t

    def wyciszona(self, zlecenie: str) -> bool:
        return False

    def usuniete(self, zlecenie: str) -> set[int]:
        """Numery skasowanych wiadomości: telefon mógł wysłać zlecenie, zanim się o nich dowiedział."""
        return set()


@dataclass
class _Wysylka:
    zlecenie: str
    nazwa: str
    rozmiar: int
    czas: float
    dane: bytearray = field(default_factory=bytearray)


def czysty_wybor(w: object) -> dict | None:
    """Wybór pracy z niezaufanego źródła: tylko znane pola w dozwolonym kształcie, bez dostawcy nic."""
    if not isinstance(w, dict):
        return None
    out = {
        k: (w.get(k) if isinstance(w.get(k), str) and wz.match(w.get(k)) else None) for k, wz in _WZORY_WYBORU.items()
    }
    return out if out["dostawca"] else None


def wczytaj_wybor(katalog: Path) -> dict | None:
    try:
        return czysty_wybor(json.loads((Path(katalog) / PLIK_WYBORU).read_text("utf-8")))
    except (OSError, ValueError):
        return None


def zapisz_wybor(katalog: Path, wybor: dict) -> dict | None:
    """Zapamiętuje wybór z okna aplikacji (konto, model, wysiłek). Zwraca to, co zapisał."""
    w = czysty_wybor(wybor)
    if w is None:
        return None
    plik = Path(katalog) / PLIK_WYBORU
    plik.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=plik.parent, prefix=".wybor-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(w, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, plik)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return w


class Telefony:
    def __init__(
        self,
        katalog: Path,
        przekaznik: str,
        strona: str,
        wykonaj: Wykonaj,
        konta: Konta,
        modele: Modele | None = None,
        zgody: Zgody | None = None,
        pliki: Pliki | None = None,
        *,
        rozmowy: Rozmowy | None = None,
        api: telefon_api.Api | None = None,
        polacz_ws=None,
        czuwanie: dict | None = None,
        push: WebPush | None = None,
    ):
        self.katalog = Path(katalog)
        self.plik = self.katalog / PLIK
        self.przekaznik, self.strona = przekaznik.rstrip("/"), strona
        self.wykonaj, self.konta, self.modele, self.zgody, self.pliki = wykonaj, konta, modele, zgody, pliki
        self.api, self.rozmowy = api, rozmowy
        self.push = push if push is not None else WebPush(self.katalog)
        self._lock = threading.RLock()
        self._dane = self._wczytaj()
        self._widziane: dict[str, list[str]] = {}
        # Zlecenia trwają minuty; katalog modeli, szkice i „Zatrzymaj” mają osobne wątki, żeby nie czekały za nimi.
        self._praca = ThreadPoolExecutor(max_workers=4, thread_name_prefix="telefon-zlecenie")
        self._szybkie = ThreadPoolExecutor(max_workers=2, thread_name_prefix="telefon-szybkie")
        # Ekran aplikacji pyta o kilka rzeczy naraz, a jedna z nich (np. limit konta) bywa wolna.
        self._ekrany = ThreadPoolExecutor(max_workers=4, thread_name_prefix="telefon-ekran")
        # Usługa push bywa wolna (do kilkunastu sekund), więc powiadomienia mają własny wątek i nikogo nie wstrzymują.
        self._powiadomienia = ThreadPoolExecutor(max_workers=2, thread_name_prefix="telefon-push")
        self._okno = zdalnie.Zdalnie(self._wyslij)  # „Przejmij przeglądarkę” z telefonu
        self._logowanie = logowanie_z_telefonu.Logowanie(self._wyslij, lambda: self._dane["pokoj"])
        self._goscie = goscie.Goscie()  # osoby z zespołu z jednorazowym wejściem do okna z jedną prośbą
        self.na_zywo = NaZywo(partial(self._wyslij, tylko_teraz=True), MAX_TRESC)  # zmiany w rozmowach od razu
        self._odlaczony_wyslany: dict[str, float] = {}  # urządzenie -> kiedy ostatnio dostało `odlaczony`
        self._sterowanie: dict[tuple[str, str], object] = {}  # (urządzenie, id zlecenia) -> Sterowanie w toku
        self._wysylki: dict[tuple[str, str], _Wysylka] = {}  # (urządzenie, id wysyłki) -> plik składany z kawałków
        self._odpowiedzi: dict[tuple[str, str], tuple[bytes, float]] = {}  # (urządzenie, id żądania) -> duża odpowiedź
        self.komputery = None  # drugie komputery tej osoby (drugi_komputer/dom.py), gdy funkcja jest włączona
        self.urzadzenia = None  # łączenie urządzeń kodem i cyframi (urzadzenia/komputer.py), gdy funkcja jest włączona
        self._ws = None
        self._odebrane = Odebrane(self.katalog, "telefon", self._potwierdz)
        self._polaczony = False
        self._watek: threading.Thread | None = None
        self._stop = threading.Event()
        self._polacz_ws = polacz_ws  # do testów: zamiast websockets.sync.client.connect
        self._czuwanie = czuwanie or {}  # do testów: krótsze czasy pingu i ciszy

    # --- zapis ----------------------------------------------------------------------------------
    def _wczytaj(self) -> dict:
        try:
            d = json.loads(klucz_serwera.czytaj(self.plik))
            if isinstance(d, dict) and "pokoj" in d:
                return d
        except (OSError, ValueError):
            pass
        return {"pokoj": secrets.token_hex(16), "token": secrets.token_hex(32), "urzadzenia": {}}

    def _zapisz(self) -> None:
        klucz_serwera.zapisz(self.plik, json.dumps(self._dane).encode())

    # --- urządzenia -----------------------------------------------------------------------------
    def paruj(self, nazwa: str = "Telefon", wlasciciel: bool = False) -> dict:
        """Nowy telefon: własny klucz i adres do zeskanowania (klucz po znaku #, nie trafia na żaden serwer).

        `wlasciciel`: urządzenie sparowane przez konto człowieka na stronie, na jego serwerze (telefon_api.py). Klucz
        jedzie do przeglądarki zaszyfrowany, a jeśli w WAZNOSC_PAROWANIA_S nikt go nie użyje, przestaje działać. O nowym
        urządzeniu wiedzą wszystkie wcześniejsze."""
        nowe = self.dodaj(nazwa, powiadom=wlasciciel, **({"wlasciciel": True} if wlasciciel else {}))
        return {"id": nowe["urz"], "adres": f"{self.strona}#para={nowe['pokoj']}.{nowe['urz']}.{nowe['klucz']}"}

    def dodaj(self, nazwa: str, *, powiadom: bool = False, **pola: object) -> dict:
        """Jeden wpis dla każdego urządzenia, skądkolwiek przyszło: ten sam klucz, limity i „Odłącz”. ValueError: lista pełna."""
        with self._lock:
            self.zrob_miejsce()
            urz, klucz = secrets.token_hex(8), _b64(os.urandom(32))
            self._dane["urzadzenia"][urz] = {
                "klucz": klucz,
                "nazwa": (nazwa or "Telefon").strip()[:40],
                "dodano": _teraz(),
                "ostatnio": None,
                **pola,
            }
            self._zapisz()
        if powiadom:
            self.powiadom_o_nowym(urz)
        self.start()
        return {"pokoj": self._dane["pokoj"], "urz": urz, "klucz": klucz}

    def zrob_miejsce(self) -> None:
        """Usuwa wpisy, z których nikt nie skorzystał na czas. ValueError: lista nadal jest pełna."""
        with self._lock:
            for u in [k for k, v in self._dane["urzadzenia"].items() if self._nieodebrane(v)]:
                del self._dane["urzadzenia"][u]
            if len(self._dane["urzadzenia"]) >= MAX_URZADZEN:
                raise ValueError(f"Najwyżej {MAX_URZADZEN} telefonów. Odłącz któryś.")

    @staticmethod
    def _nieodebrane(wpis: dict) -> bool:
        """Klucz pojechał przez stronę albo kodem do nowego urządzenia, a nikt nie skorzystał z niego na czas."""
        if not (wpis.get("wlasciciel") or wpis.get("odebrac")) or wpis.get("ostatnio"):
            return False
        return (datetime.now(UTC) - datetime.fromisoformat(wpis["dodano"])).total_seconds() > WAZNOSC_PAROWANIA_S

    def lista(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": k,
                    "nazwa": v["nazwa"],
                    "dodano": v["dodano"],
                    "ostatnio": v.get("ostatnio"),
                    "powiadomienia": bool(v.get("push")),
                }
                for k, v in self._dane["urzadzenia"].items()
            ]

    def odlacz(self, urz: str) -> bool:
        """Usuwa telefon i jego klucz, a telefonowi wysyła podpisane „odłączono” (gdy jest połączenie z przekaźnikiem)."""
        with self._lock:
            wpis = self._dane["urzadzenia"].pop(urz, None) or self._dane.get("wstrzymane", {}).pop(urz, None)
            if wpis is None:
                return False
            self._widziane.pop(urz, None)
            self._porzuc_wysylki(urz)
            odlaczone = self._dane.setdefault("odlaczone", {})
            odlaczone.pop(urz, None)
            odlaczone[urz] = {
                "klucz": _b64(klucz_odlaczenia(_z_b64(wpis["klucz"]), self._dane["pokoj"], urz)),
                "czas": int(time.time()),
            }
            for stary in list(odlaczone)[:-MAX_ODLACZONYCH]:
                del odlaczone[stary]
            self._zapisz()
        self.na_zywo.odlacz(urz)
        self._powiedz_odlaczony(urz)
        return True

    def _porzuc_wysylki(self, urz: str) -> None:
        for czekajace in (self._wysylki, self._odpowiedzi):
            for k in [k for k in czekajace if k[0] == urz]:
                del czekajace[k]

    def sa(self) -> bool:
        with self._lock:
            return bool(self._dane["urzadzenia"])

    def wpis(self, urz: str) -> dict | None:
        """Kopia wpisu urządzenia, które ma dostęp (wstrzymane go nie ma)."""
        with self._lock:
            w = self._dane["urzadzenia"].get(urz)
            return None if w is None or self._nieodebrane(w) else dict(w)

    def wpisy(self, *, wstrzymane: bool = False) -> dict[str, dict]:
        with self._lock:
            lista = self._dane.get("wstrzymane", {}) if wstrzymane else self._dane["urzadzenia"]
            return {u: dict(w) for u, w in lista.items() if wstrzymane or not self._nieodebrane(w)}

    def ustaw(self, urz: str, **pola: object) -> bool:
        """Dopisuje pola do wpisu, także wstrzymanego (None usuwa pole)."""
        with self._lock:
            w = self._dane["urzadzenia"].get(urz) or self._dane.get("wstrzymane", {}).get(urz)
            if w is None:
                return False
            w.update({k: v for k, v in pola.items() if v is not None})
            for k in [k for k, v in pola.items() if v is None]:
                w.pop(k, None)
            self._zapisz()
            return True

    def wstrzymaj(self, urz: str) -> bool:
        """Urządzenie od razu traci rozmowy i polecenia, ale nic o nim nie ginie. Wpis leży poza listą `urzadzenia`,
        więc nie wpuści go także starsza wersja Kamila."""
        with self._lock:
            wpis = self._dane["urzadzenia"].pop(urz, None)
            if wpis is None:
                return False
            self._dane.setdefault("wstrzymane", {})[urz] = wpis | {"wstrzymano": _teraz()}
            self._porzuc_wysylki(urz)  # numery widzianych wiadomości zostają: po `wznow` nic nie wykona się drugi raz
            self._zapisz()
        self.na_zywo.odlacz(urz)
        return True

    def wznow(self, urz: str) -> bool:
        """Przywraca wstrzymane urządzenie z tym samym kluczem, także ponad MAX_URZADZEN: ono już tu było."""
        with self._lock:
            wpis = self._dane.get("wstrzymane", {}).pop(urz, None)
            if wpis is None:
                return False
            wpis.pop("wstrzymano", None)
            self._dane["urzadzenia"][urz] = wpis
            self._zapisz()
        self.start()
        return True

    def powiedz_wstrzymanemu(self, urz: str, tresc: dict) -> None:
        """Jedyna wiadomość, jaką dostaje wstrzymany telefon (i `koniec`, gdy dostęp wrócił). Bez kolejki w przekaźniku: gdy śpi, usłyszy ją po obudzeniu."""
        with self._lock:
            w = self._dane["urzadzenia"].get(urz) or self._dane.get("wstrzymane", {}).get(urz)
        if w is not None:
            t = {"id": secrets.token_urlsafe(9), **tresc, "typ": "wstrzymany"}
            self._wyslij_kluczem(urz, _z_b64(w["klucz"]), t, True)

    def _powiedz_odlaczony(self, urz: str) -> None:
        """Wiadomość `odlaczony` do odłączonego telefonu, zaszyfrowana kluczem odłączenia (najwyżej co ODLACZONY_CO_S)."""
        with self._lock:
            wpis = self._dane.get("odlaczone", {}).get(urz)
            teraz = time.monotonic()
            ws = self._ws
            if wpis is None or ws is None or teraz - self._odlaczony_wyslany.get(urz, -ODLACZONY_CO_S) < ODLACZONY_CO_S:
                return
            self._odlaczony_wyslany[urz] = teraz
            tresc = {"id": secrets.token_urlsafe(9), "typ": "odlaczony", "czas": int(time.time() * 1000)}
            dane = szyfruj(_z_b64(wpis["klucz"]), self._dane["pokoj"], urz, KIERUNEK_ODLACZENIA, tresc)
        try:
            ws.send(json.dumps({"do": urz, "dane": dane}))
        except Exception:  # noqa: BLE001  (połączenie padło; telefon usłyszy to przy następnej wiadomości)
            log.info("telefon: nie wysłano wiadomości o odłączeniu do %s", urz)
            with self._lock:
                self._odlaczony_wyslany.pop(urz, None)

    def _potrzebne_polaczenie(self) -> bool:
        """Połączenie z przekaźnikiem jest potrzebne dla sparowanych telefonów i przez jakiś czas po odłączeniu."""
        if self._dane["urzadzenia"] or self._goscie.sa():
            return True
        if self.komputery is not None and self.komputery.potrzebne_polaczenie():
            return True
        if self.urzadzenia is not None and self._dane.get("wstrzymane"):  # wstrzymany telefon ma się o tym dowiedzieć
            return True
        czasy = [w.get("czas", 0) for w in self._dane.get("odlaczone", {}).values()]
        return bool(czasy) and time.time() - max(czasy) < CZUWANIE_PO_ODLACZENIU_S

    def wpusc(self, prosba: str) -> str:
        """Jednorazowy link dla osoby z zespołu do okna z jej prośbą (goscie.py). Poprzedni link przestaje działać."""
        g = self._goscie.nowy(prosba, na_zywo.bilet(prosba, nowy=True))
        with self._lock:
            pokoj = self._dane["pokoj"]
            znane = self._dane["urzadzenia"].keys() | self._dane.get("wstrzymane", {}).keys()
            for stary in [u for u in self._widziane if u not in znane and not self._goscie.daj(u)]:
                del self._widziane[stary]
            if not self.plik.exists():
                self._zapisz()  # ten sam pokój po restarcie
        self.start()
        return f"{self.strona}#pomoc={pokoj}.{g.urz}.{_b64(g.klucz)}.{g.bilet}"

    def usun_push(self) -> int:
        """Usuwa subskrypcje powiadomień wszystkich telefonów (parowanie zostaje). Zwraca, ile usunięto."""
        with self._lock:
            n = 0
            for u in self._dane["urzadzenia"].values():
                if u.pop("push", None) is not None:
                    n += 1
            if n:
                self._zapisz()
            return n

    def stan(self) -> dict:
        return {"polaczony": self._polaczony, "urzadzenia": self.lista()}

    # --- połączenie z przekaźnikiem ----------------------------------------------------------------
    def start(self) -> None:
        """Łączy z przekaźnikiem, jeśli jest choć jeden sparowany telefon albo niedawno odłączony. Wątek sam wraca po zerwaniu."""
        with self._lock:
            if not self._potrzebne_polaczenie() or (self._watek and self._watek.is_alive()):
                return
            self._stop.clear()
            self._watek = threading.Thread(target=self._petla, daemon=True, name="telefon-przekaznik")
            self._watek.start()

    def zamknij(self) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:  # noqa: BLE001  (połączenie i tak zamykamy)
                log.debug("telefon: zamknięcie połączenia z przekaźnikiem", exc_info=True)

    def _petla(self) -> None:
        if self._polacz_ws is not None:
            connect = self._polacz_ws
        else:
            from websockets.sync.client import connect

        przerwa = 1.0
        while not self._stop.is_set():
            adres = f"{self.przekaznik}/{self._dane['pokoj']}?rola=komputer&token={self._dane['token']}"
            adres += f"&umie={UMIE_POTWIERDZAC}"
            if not spoznienie.na_komputerze():
                adres += "&serwer=1"
            try:
                with connect(adres, open_timeout=15, ping_interval=None, max_size=512 * 1024) as ws:
                    self._ws, self._polaczony, przerwa = ws, True, 1.0
                    log.info("telefon: połączono z przekaźnikiem")
                    # Ping co 15 s; po uśpieniu komputera albo zmianie sieci martwe połączenie zrywa i łączy od nowa.
                    with Czuwanie(ws, "telefon", **self._czuwanie) as czuwanie:
                        with czuwanie.praca():
                            for m in self._odebrane.do_wznowienia():
                                self._przekaz(m)
                        for wiadomosc in ws:
                            with czuwanie.praca():
                                if isinstance(wiadomosc, str) and wiadomosc != "pong":
                                    self._odbierz(wiadomosc)
            except Exception as e:  # noqa: BLE001  (sieć, uśpienie komputera, przekaźnik niedostępny: próbujemy dalej)
                log.info("telefon: brak połączenia z przekaźnikiem (%s)", type(e).__name__)
            finally:
                self._ws, self._polaczony = None, False
            if czekaj(self._stop, przerwa):
                return
            przerwa = przerwa_po(przerwa)
            if not self._potrzebne_polaczenie():
                return

    def _potwierdz(self, wiadomosc: dict) -> None:
        if (ws := self._ws) is None:
            return
        try:
            ws.send(json.dumps(wiadomosc))
        except Exception:  # noqa: BLE001  (połączenie padło: wiadomość przyjdzie jeszcze raz)
            log.debug("telefon: nie wysłano potwierdzenia", exc_info=True)

    def _wyslij(self, urz: str, tresc: dict, *, tylko_teraz: bool = False) -> None:
        """`tylko_teraz`: przekaźnik nie odkłada tego dla uśpionego telefonu (miejsce w skrzynce jest dla wyników)."""
        with self._lock:
            wpis = self._dane["urzadzenia"].get(urz)
        if wpis is not None:
            klucz = _z_b64(wpis["klucz"])
        else:
            klucz = g.sesja if (g := self._goscie.daj(urz)) is not None else None
        if klucz is not None:
            self._wyslij_kluczem(urz, klucz, tresc, tylko_teraz)

    def _wyslij_kluczem(self, urz: str, klucz: bytes, tresc: dict, tylko_teraz: bool) -> None:
        ws = self._ws
        if ws is None:
            return
        dane = szyfruj(klucz, self._dane["pokoj"], urz, "k2t", przytnij(tresc))
        try:
            ws.send(json.dumps({"do": urz, "dane": dane, **({"tylko_teraz": True} if tylko_teraz else {})}))
        except Exception:  # noqa: BLE001  (połączenie padło; telefon poprosi o wynik jeszcze raz)
            log.info("telefon: nie wysłano odpowiedzi do %s", urz)

    def pokoj(self) -> str:
        """Pokój w przekaźniku, zapisany na dysku, więc ten sam po restarcie."""
        with self._lock:
            if not self.plik.exists():
                self._zapisz()
            return self._dane["pokoj"]

    def surowo(self, urz: str, dane: str, tylko_teraz: bool = False) -> bool:
        """Gotowy szyfrogram dla urządzenia z własnym protokołem. False: nie ma połączenia z przekaźnikiem."""
        ws = self._ws
        if ws is None:
            return False
        try:
            ws.send(json.dumps({"do": urz, "dane": dane, **({"tylko_teraz": True} if tylko_teraz else {})}))
        except Exception:  # noqa: BLE001  (połączenie padło; druga strona zapyta jeszcze raz)
            log.info("telefon: nie wysłano wiadomości do %s", urz)
            return False
        return True

    def powiadom_o_nowym(
        self, nowe: str, teksty: dict[str, str] = NOWE_URZADZENIE, komu: list[str] | None = None
    ) -> None:
        """Pozostałe sparowane telefony (albo `komu`) dowiadują się o nowym urządzeniu lub o prośbie o dostęp."""
        with self._lock:
            znane = [u for u in (self._dane["urzadzenia"] if komu is None else komu) if u != nowe]
        for u in znane:
            self._powiadomienia.submit(self._powiadom_o_nowym, u, nowe, teksty)

    # --- wiadomości od telefonu -------------------------------------------------------------------
    def _odbierz(self, surowa: str) -> None:
        try:
            m = json.loads(surowa)
        except ValueError:
            return
        if m.get("typ") != "wiadomosc" or not isinstance(m.get("dane"), str):
            return
        if self._odebrane.przyjmij(m, ulotne=self._ulotne(m)):
            self._przekaz(m)

    def _ulotne(self, m: dict) -> bool:
        """Bez zapisu na dysk (podgląd pyta kilka razy na sekundę). Gość żyje tylko w pamięci, więc jego ruchy też."""
        with self._lock:
            wpis = self._dane["urzadzenia"].get(str(m.get("od", "")))
        if wpis is None:
            return self._goscie.daj(str(m.get("od", ""))) is not None
        try:
            t = odszyfruj(_z_b64(wpis["klucz"]), self._dane["pokoj"], str(m["od"]), "t2k", m["dane"])
        except (InvalidTag, ValueError, KeyError):
            return True  # zły klucz: nikt tego nie wykona
        return t.get("typ") in ULOTNE or (t.get("typ") == "api" and t.get("metoda") == "GET")

    def _przekaz(self, m: dict) -> None:
        try:
            self._od_urzadzenia(str(m.get("od", "")), m)
        finally:
            self._odebrane.koniec(m)

    def _od_urzadzenia(self, urz: str, m: dict) -> None:
        with self._lock:
            wpis = self._dane["urzadzenia"].get(urz)
        if wpis is None and (g := self._goscie.daj(urz)) is not None:
            self._od_goscia(g, m["dane"])
            return
        if wpis is None and self.komputery is not None and self.komputery.przyjmij(urz, m["dane"]):
            return
        if wpis is None and self.urzadzenia is not None and self._od_wstrzymanego(urz, m["dane"]):
            return
        if wpis is None or self._nieodebrane(wpis):
            # Odłączony telefon dostaje podpisane „odłączono” (zapomni parę), nieznane urządzenie nic.
            self._powiedz_odlaczony(urz)
            return
        try:
            tresc = odszyfruj(_z_b64(wpis["klucz"]), self._dane["pokoj"], urz, "t2k", m["dane"])
        except (InvalidTag, ValueError, KeyError):
            log.warning("telefon: odrzucona wiadomość (zły klucz) od %s", urz)
            return
        if not self._swieza(urz, tresc):
            return
        if tresc.get("typ") not in OKNO:  # podgląd pyta kilka razy na sekundę: bez zapisu na dysk
            with self._lock:
                wpis["ostatnio"] = _teraz()
                self._zapisz()
        self._obsluz(urz, tresc)

    def _od_wstrzymanego(self, urz: str, dane: str) -> bool:
        """Wstrzymany telefon może tylko dowiedzieć się, że jest wstrzymany, i poprosić o przywrócenie."""
        with self._lock:
            wpis = self._dane.get("wstrzymane", {}).get(urz)
        if wpis is None:
            return False
        try:
            t = odszyfruj(_z_b64(wpis["klucz"]), self._dane["pokoj"], urz, "t2k", dane)
        except (InvalidTag, ValueError, KeyError):
            return True
        if self._swieza(urz, t) and (odp := self.urzadzenia.od_wstrzymanego(urz, t)) is not None:
            self.powiedz_wstrzymanemu(urz, {**odp, "id": str(t["id"])})
        return True

    def _od_goscia(self, g: goscie.Gosc, dane: str) -> None:
        """Gość ma tylko powitanie (kluczem z linku) i okno ze swoją prośbą (kluczem sesji). Reszta przepada."""
        for klucz in (g.sesja, g.klucz):
            try:
                t = odszyfruj(klucz, self._dane["pokoj"], g.urz, "t2k", dane) if klucz is not None else None
            except (InvalidTag, ValueError, KeyError):
                continue
            if t is not None:
                break
        else:
            log.warning("telefon: odrzucona wiadomość (zły klucz) od gościa")
            return
        if not self._swieza(g.urz, t):
            return
        if klucz is g.sesja:
            if t.get("typ") in zdalnie.TYPY:
                self._okno.obsluz(g.urz, str(t["id"]), t["typ"], t, gosc=g)
            return
        if t.get("typ") != "gosc":
            return
        odp: dict = {"id": str(t["id"]), "typ": "odpowiedz"}
        try:
            nasz = goscie.przywitaj(g, self._dane["pokoj"], _z_b64(str(t.get("klucz", ""))[:200]))
        except ValueError:
            return
        if nasz is None:
            tekst = telefon_api.w_jezyku(zdalnie.LINK_ZAJETY, t.get("jezyk"))
            odp["stan_okna"] = {"koniec": True, "tekst": tekst}
        else:
            odp["klucz"] = _b64(nasz)
        self._wyslij_kluczem(g.urz, g.klucz, odp, True)

    def _swieza(self, urz: str, tresc: dict) -> bool:
        """Odrzuca powtórzone i bardzo stare wiadomości (ktoś mógł zapisać szyfrogram i wysłać go ponownie)."""
        mid, czas = str(tresc.get("id", ""))[:64], tresc.get("czas")
        if not mid or not isinstance(czas, int) or abs(time.time() * 1000 - czas) > WAZNOSC_MS:
            return False
        widziane = self._widziane.setdefault(urz, [])
        if mid in widziane:
            return False
        widziane.append(mid)
        del widziane[:-MAX_WIDZIANYCH]
        return True

    def _obsluz(self, urz: str, t: dict) -> None:
        mid, typ = str(t["id"]), t.get("typ")
        if typ == "ping":
            pong = {"id": mid, "typ": "pong", "konta": self._konta(), "wybor": wczytaj_wybor(self.katalog)}
            umie = [*UMIE, *(["rozmowy", UMIE_NA_ZYWO] if self.rozmowy is not None else [])] if self.api else []
            if umie and zdalnie.dziala():
                umie.append("okno")
            if umie and logowanie_z_telefonu.dziala():
                umie += ["logowanie", "zalogowanie"]  # hasło z telefonu i gotowe zalogowanie z innego komputera
            if umie and self._wlasciciel_serwera(urz):  # panel właściciela serwera: poczta i zgody ustawia się tutaj
                umie.append("serwer")
                if ustawienia().wlasny_serwer:  # maszyna człowieka: okno nie odsyła do naszego panelu serwerów
                    umie.append("wlasny")
            if self.urzadzenia is not None:
                umie.append("urzadzenia")
            self._wyslij(urz, {**pong, "umie": umie, "slack": self._w_slacku()})
        elif typ == "urzadzenia" and self.urzadzenia is not None:
            self._szybkie.submit(self._o_urzadzeniach, urz, mid, t)
        elif typ == "slucham":
            if self.api is not None and self.rozmowy is not None:
                self.na_zywo.slucham(urz, t)
        elif typ in ("api", "api_dalej"):
            self._ekrany.submit(self._ekran, urz, mid, typ, t)
        elif typ in zdalnie.TYPY:
            if self.api is not None:
                self._okno.obsluz(urz, mid, typ, t)
        elif typ in logowanie_z_telefonu.TYPY:
            if self.api is not None:
                self._logowanie.obsluz(urz, mid, typ, t)
        elif typ == "modele":
            w = czysty_wybor(t)
            if w is not None:
                self._szybkie.submit(self._modele, urz, mid, w["dostawca"], w["konto"])
        elif typ in ("szkice", "szkic", "zatwierdz", "odrzuc", "popraw"):
            self._szybkie.submit(self._szkice, urz, mid, typ, t)
        elif typ in ("plik", "pobierz"):
            self._szybkie.submit(self._pliki, urz, mid, typ, t)
        elif typ in ("push_klucz", "push_wlacz", "push_wylacz"):
            self._szybkie.submit(self._powiadomienia_telefonu, urz, mid, typ, t)
        elif typ == "zatrzymaj":
            st = self._sterowanie.get((urz, str(t.get("zlecenie", ""))[:64]))
            if st is not None:
                st.zatrzymaj()
            self._wyslij(urz, {"id": mid, "typ": "odpowiedz", "ok": st is not None})
        elif typ == "dopisek":
            # Kolejna wiadomość podczas pracy trafia do zlecenia w toku, a nie jako nowe zlecenie.
            st = self._sterowanie.get((urz, str(t.get("zlecenie", ""))[:64]))
            tekst = str(t.get("tekst", "")).strip()[: dlugie.MAX_WIADOMOSC]
            ok = st is not None and bool(tekst) and self._dopisek(st, tekst, t)
            self._wyslij(urz, {"id": mid, "typ": "odpowiedz", "ok": ok})
        elif typ == "zlecenie":
            tekst = str(t.get("tekst", "")).strip()[: dlugie.MAX_WIADOMOSC]
            if not tekst:
                return
            if self.rozmowy is not None:
                aktualne = self.rozmowy.po_usunieciu_danych(tekst, t)
                if aktualne is None:
                    odmowa = telefon_api.w_jezyku(SPRZED_USUNIECIA, t.get("jezyk"))
                    self._wyslij(urz, {"id": mid, "typ": "wynik", "tekst": odmowa, "ok": False})
                    return
                t = aktualne
            historia = t.get("historia") if isinstance(t.get("historia"), list) else []
            # Wybór z telefonu, a bez niego ostatni wybór z okna aplikacji na tym komputerze.
            wybor = czysty_wybor(t.get("wybor")) or wczytaj_wybor(self.katalog)
            self._wyslij(urz, {"id": mid, "typ": "przyjete"})
            praca = self._przyjmij(urz, mid, tekst, t)
            self._praca.submit(
                self._zlecenie,
                urz,
                mid,
                tekst,
                historia[-dlugie.MAX_WPISOW :],
                wybor,
                t.get("zlecenie"),
                praca,
                _numer_zlecenia(t),
                _wlasne(t),
            )

    def _o_urzadzeniach(self, urz: str, mid: str, t: dict) -> None:
        """Lista urządzeń i podpisane decyzje. Odpowiedź zawsze wraca, żeby przycisk w telefonie nie kręcił się bez końca."""
        try:
            odp = self.urzadzenia.od_telefonu(urz, t)
        except Exception:  # noqa: BLE001
            log.exception("telefon: urządzenia")
            odp = {"kod": "awaria"}
        self._wyslij(urz, {**odp, "id": mid, "typ": "odpowiedz"})

    def _dopisek(self, sterowanie: object, tekst: str, t: dict) -> bool:
        rozmowa = (sterowanie.slad or "").removeprefix("aplikacja|")
        zmiana = slowa_rozmow.zmiana(rozmowa, _numer(t.get("wiadomosc")), tekst, _wlasne(t))
        # Kliknięta podpowiedź nie jest odpowiedzią na formularz: te odpowiedzi czyta się jak słowa osoby.
        if zmiana.slowa and self._do_formularza(sterowanie, tekst):
            return True
        return bool(sterowanie.dopisz(zmiana))

    def _do_formularza(self, sterowanie: object, tekst: str) -> bool:
        """Wiadomość w trakcie pracy, której formularz czeka, jest odpowiedzią na niego."""
        from openkamil import formularze_okna

        try:
            return self.rozmowy is not None and formularze_okna.do_trwajacej(sterowanie.slad or "", tekst)
        except Exception:  # noqa: BLE001  (wiadomość i tak dojdzie do pracy jako zwykły dopisek)
            log.exception("telefon: odpowiedź na formularz")
            return False

    def _konta(self) -> list[dict]:
        try:
            return [
                {
                    "dostawca": k["dostawca"],
                    "konto": k.get("konto"),
                    "nazwa": k["nazwa"],
                    "zalogowany": k["zalogowany"] and not k.get("wskazowka"),
                }
                for k in self.konta()
            ]
        except Exception:  # noqa: BLE001
            return []

    def _modele(self, urz: str, mid: str, dostawca: str, konto: str | None) -> None:
        modele: list[dict] = []
        if self.modele is not None:
            try:
                modele = self.modele(dostawca, konto)
            except Exception:  # noqa: BLE001  (brak konta albo CLI: telefon pokaże model z planu)
                log.info("telefon: brak katalogu modeli %s", dostawca)
        self._wyslij(urz, {"id": mid, "typ": "modele", "dostawca": dostawca, "konto": konto, "modele": modele})

    def _szkice(self, urz: str, mid: str, typ: str, t: dict) -> None:
        """Szkice z telefonu: lista, jeden, zatwierdź, odrzuć, popraw. Odpowiedź zawsze wraca (także z błędem), żeby
        przycisk na telefonie nie kręcił się w nieskończoność."""
        from openkamil import szkice

        odp: dict = {"id": mid, "typ": "odpowiedz"}
        sid = t.get("szkic")
        try:
            if self.zgody is None:
                odp["blad"] = tu("Szkice zatwierdzasz w aplikacji OpenKamil na komputerze.")
            elif typ == "szkice":
                odp["szkice"] = self.zgody.lista()[:MAX_SZKICOW]
            elif not isinstance(sid, int) or isinstance(sid, bool) or sid <= 0:
                odp["blad"] = szkice.NIE_MA
            elif typ == "szkic":
                odp["szkic"] = self.zgody.jeden(sid)
                if odp["szkic"] is None:
                    odp["blad"] = szkice.NIE_MA
            elif abs(time.time() * 1000 - t["czas"]) > WAZNOSC_DECYZJI_MS:
                odp["blad"] = (
                    "Ta decyzja za długo czekała w drodze do Kamila, więc jej nie wykonałem. "
                    "Sprawdź szkic jeszcze raz i zdecyduj teraz."
                )
            elif typ == "zatwierdz":
                wybor = t.get("wybor")
                odp["rozstrzygniecie"] = self.zgody.zatwierdz(
                    sid, **({"wybor": wybor} if isinstance(wybor, str) else {})
                )
            elif typ == "odrzuc":
                odp["rozstrzygniecie"], _ = self.zgody.odrzuc(sid)
            else:
                uwaga = str(t.get("uwaga", "")).strip()[:2000]
                if not uwaga:
                    odp["blad"] = "Napisz, co poprawić w szkicu."
                else:
                    odp["rozstrzygniecie"], odp["polecenie"] = self.zgody.odrzuc(sid, uwaga)
        except Exception:  # noqa: BLE001  (telefon dostaje prosty komunikat, szczegóły w dzienniku)
            log.exception("telefon: szkic %s (%s) nie powiódł się", sid, typ)
            odp = {"id": mid, "typ": "odpowiedz", "blad": "Nie udało się. Spróbuj jeszcze raz za chwilę."}
        self._wyslij(urz, odp)

    def _powiadomienia_telefonu(self, urz: str, mid: str, typ: str, t: dict) -> None:
        """Włączanie i wyłączanie powiadomień z telefonu. Odpowiedź zawsze wraca (także z błędem)."""
        odp: dict = {"id": mid, "typ": "odpowiedz"}
        try:
            if typ == "push_klucz":
                odp["klucz"] = self.push.klucz_publiczny()
            elif typ == "push_wlacz":
                sub = czysta_subskrypcja(t.get("subskrypcja"))
                if sub is None:
                    odp["blad"] = (
                        "Ta przeglądarka podała niepoprawny adres powiadomień. Spróbuj włączyć je jeszcze raz."
                    )
                else:
                    sub["jezyk"] = "en" if t.get("jezyk") == "en" else "pl"
                    with self._lock:
                        u = self._dane["urzadzenia"].get(urz)
                        if u is not None:
                            u["push"] = sub
                            self._zapisz()
                    odp["ok"] = True
            else:
                with self._lock:
                    u = self._dane["urzadzenia"].get(urz)
                    if u is not None and u.pop("push", None) is not None:
                        self._zapisz()
                odp["ok"] = True
        except Exception:  # noqa: BLE001  (telefon dostaje prosty komunikat, szczegóły w dzienniku)
            log.exception("telefon: powiadomienia (%s) nie powiodły się", typ)
            odp = {"id": mid, "typ": "odpowiedz", "blad": "Nie udało się. Spróbuj jeszcze raz za chwilę."}
        self._wyslij(urz, odp)

    def _powiadom_o_nowym(self, urz: str, nowe: str, teksty: dict[str, str]) -> None:
        with self._lock:
            sub = (self._dane["urzadzenia"].get(urz) or {}).get("push")
        if not sub:
            return
        tekst = teksty.get(sub.get("jezyk"), teksty["pl"])
        try:
            self.push.wyslij(
                sub, {"tytul": "OpenKamil", "tekst": tekst, "rodzaj": "urzadzenie", "tag": nowe}, pilne=True
            )
        except Exception:  # noqa: BLE001  (o nowym urządzeniu mówi też mail i lista urządzeń)
            log.exception("telefon: powiadomienie o nowym urządzeniu nie wyszło")

    def _powiadom(self, urz: str, mid: str, czeka_na_zgode: bool) -> None:
        """Krótkie powiadomienie po skończonym zleceniu. Bez treści zlecenia i odpowiedzi: usługa push widzi tylko, że
        coś przyszło, a szczegóły telefon pokazuje po otwarciu. Wysyłka jest „jak się uda”."""
        with self._lock:
            sub = (self._dane["urzadzenia"].get(urz) or {}).get("push")
        if not sub:
            return
        try:
            # Numer zlecenia z telefonu to „rozmowa.wiadomość”.
            if self.rozmowy is not None and self.rozmowy.wyciszona(mid.rpartition(".")[0]):
                return
        except Exception:  # noqa: BLE001  (bez odczytu rozmowy powiadomienie idzie jak zwykle)
            log.exception("telefon: nie wiadomo, czy rozmowa jest wyciszona")
        gotowe, zgoda = TEKSTY_POWIADOMIEN.get(sub.get("jezyk"), TEKSTY_POWIADOMIEN["pl"])
        tresc = {
            "tytul": "OpenKamil",
            "tekst": zgoda if czeka_na_zgode else gotowe,
            "rodzaj": "zgoda" if czeka_na_zgode else "gotowe",
            "tag": mid,
        }
        try:
            wynik = self.push.wyslij(sub, tresc, pilne=czeka_na_zgode)
        except Exception:  # noqa: BLE001  (powiadomienie nie może zepsuć pracy Kamila)
            log.exception("telefon: powiadomienie nie wyszło")
            return
        if wynik == "wygasla":  # telefon wypisał się w przeglądarce albo usługa push go nie zna: nie męczymy jej dalej
            with self._lock:
                u = self._dane["urzadzenia"].get(urz)
                if u is not None and u.get("push") == sub:
                    u.pop("push", None)
                    self._zapisz()

    def _katalog_zlecenia(self, urz: str, zlecenie: object) -> str | None:
        """Zlecenie z telefonu na komputerze: ta sama rozmowa co w oknie aplikacji. Na serwerze zespołu osobna dla
        każdego telefonu, więc nie trafi do cudzego wątku."""
        if not isinstance(zlecenie, str) or not _ID_ZLECENIA.match(zlecenie):
            return None
        return zlecenie if self.rozmowy is not None else f"telefon-{urz}-{zlecenie}"

    def _przyjmij(self, urz: str, mid: str, tekst: str, t: dict) -> Praca:
        """Od przyjęcia zlecenia (także gdy czeka na swoją kolej) działa „Zatrzymaj” i widać je w oknie aplikacji."""
        from openkamil.sterowanie import Sterowanie

        praca = Praca(sterowanie=Sterowanie())
        self._sterowanie[(urz, mid)] = praca.sterowanie
        zlecenie = self._katalog_zlecenia(urz, t.get("zlecenie"))
        praca.sterowanie.slad = zlecenie
        if self.rozmowy is not None and zlecenie is not None:
            try:
                uwagi = str(t.get("uwagi") or "")[:MAX_TEKST]
                praca.rozmowa = self.rozmowy.przyjmij(zlecenie, tekst, t.get("watek"), uwagi, praca.sterowanie)
            except Exception:  # noqa: BLE001  (zlecenie i tak się wykona, a telefon dostanie wynik)
                log.exception("telefon: rozmowa nie zapisała się na komputerze")
        return praca

    def _pliki(self, urz: str, mid: str, typ: str, t: dict) -> None:
        """Kawałek pliku z telefonu (`plik`) albo kawałek gotowego pliku Kamila dla telefonu (`pobierz`). Odpowiedź
        zawsze wraca, także z błędem, żeby pasek wysyłki na telefonie nie stał w miejscu."""
        odp: dict = {"id": mid, "typ": "odpowiedz"}
        try:
            if self.pliki is None:
                odp["blad"] = tu("Pliki dołączasz i pobierasz w aplikacji OpenKamil na komputerze.")
            elif typ == "plik":
                odp.update(self._kawalek_od_telefonu(urz, t))
            else:
                odp.update(self._kawalek_dla_telefonu(t))
        except ValueError as e:
            odp = {"id": mid, "typ": "odpowiedz", "blad": str(e)}
        except Exception:  # noqa: BLE001  (telefon dostaje prosty komunikat, szczegóły w dzienniku)
            log.exception("telefon: plik (%s) nie powiódł się", typ)
            odp = {"id": mid, "typ": "odpowiedz", "blad": "Nie udało się. Spróbuj jeszcze raz za chwilę."}
        self._wyslij(urz, odp)

    def _kawalek_od_telefonu(self, urz: str, t: dict) -> dict:
        przerwana = "Wysyłka pliku się przerwała. Dołącz go jeszcze raz."
        zlecenie = self._katalog_zlecenia(urz, t.get("zlecenie"))
        wid, od, rozmiar = str(t.get("wysylka", ""))[:64], t.get("od"), t.get("rozmiar")
        if zlecenie is None or not wid or not all(type(x) is int and x >= 0 for x in (od, rozmiar)):
            raise ValueError(przerwana)
        try:
            kawalek = _z_b64(str(t.get("kawalek", "")))
        except ValueError:
            raise ValueError(przerwana) from None
        teraz = time.monotonic()
        with self._lock:
            for k in [k for k, w in self._wysylki.items() if teraz - w.czas > WAZNOSC_WYSYLKI_S]:
                del self._wysylki[k]
            w = self._wysylki.get((urz, wid))
            if w is None and od == 0:
                nazwa = Path(str(t.get("nazwa", "")).replace("\\", "/")).name[:200] or "plik"
                self.pliki.sprawdz(nazwa, rozmiar)
                razem = rozmiar + sum(w.rozmiar for w in self._wysylki.values())
                if len(self._wysylki) >= MAX_WYSYLEK or razem > MAX_SKLADANYCH:
                    raise ValueError("Kamil przyjmuje teraz inne pliki. Wyślij ten za chwilę.")
                w = self._wysylki[(urz, wid)] = _Wysylka(zlecenie, nazwa, rozmiar, teraz)
            if (
                w is None
                or w.zlecenie != zlecenie
                or od != len(w.dane)
                or len(kawalek) > MAX_KAWALEK
                or len(w.dane) + len(kawalek) > w.rozmiar
                or (not kawalek and w.rozmiar)
            ):
                self._wysylki.pop((urz, wid), None)
                raise ValueError(przerwana)
            w.dane += kawalek
            w.czas = teraz
            if len(w.dane) < w.rozmiar:
                return {"ok": True}
            del self._wysylki[(urz, wid)]
        return {"ok": True, "plik": self.pliki.zapisz(w.zlecenie, w.nazwa, bytes(w.dane))}

    def _kawalek_dla_telefonu(self, t: dict) -> dict:
        od = t.get("od")
        if type(od) is not int or od < 0:
            raise ValueError("Nie ma takiego pliku.")
        p = self.pliki.otworz(str(t.get("klucz", ""))[:500])
        rozmiar = p.stat().st_size
        if rozmiar > (MAX_POBIERANY_Z_SERWERA if na_serwerze() else MAX_POBIERANY):
            raise ValueError(tu(f"Plik {p.name} ma ponad 50 MB, więc otwórz go w aplikacji OpenKamil na komputerze."))
        with p.open("rb") as f:
            f.seek(od)
            kawalek = f.read(MAX_KAWALEK)
        return {"nazwa": p.name, "rozmiar": rozmiar, "od": od, "kawalek": _b64(kawalek)}

    def _ekran(self, urz: str, mid: str, typ: str, t: dict) -> None:
        """Żądanie ekranu aplikacji (`api`) albo dalsza część dużej odpowiedzi (`api_dalej`). Odpowiedź zawsze wraca,
        także z odmową, żeby ekran na telefonie nie kręcił się w nieskończoność."""
        odp: dict = {"id": mid, "typ": "odpowiedz"}
        try:
            if typ == "api_dalej":
                odp.update(self._dalsza_czesc(urz, t))
            else:
                r = self._zapytaj_api(urz, t)
                odp.update({"status": r.status, **({"krok": r.krok} if r.krok else {})})
                tekst = r.tresc.decode("utf-8", "replace")
                if len(json.dumps(tekst)) <= MAX_TRESC - 1000:
                    odp["tresc"] = tekst
                else:
                    self._odloz(urz, mid, r.tresc)
                    odp.update(self._dalsza_czesc(urz, {"czesc": mid, "od": 0}))
        except ValueError as e:
            odp = {"id": mid, "typ": "odpowiedz", "blad": telefon_api.w_jezyku(str(e), t.get("jezyk"))}
        except Exception:  # noqa: BLE001  (telefon dostaje prosty komunikat, szczegóły w dzienniku)
            log.exception("telefon: ekran aplikacji nie odpowiedział")
            nie_wyszlo = "Nie udało się. Spróbuj jeszcze raz za chwilę."
            odp = {"id": mid, "typ": "odpowiedz", "blad": telefon_api.w_jezyku(nie_wyszlo, t.get("jezyk"))}
        self._wyslij(urz, odp)

    def _wlasciciel_serwera(self, urz: str) -> bool:
        """Oba warunki naraz: serwer jednej osoby i urządzenie sparowane przez jej konto. Telefon sparowany z komputerem
        nie dostaje niczego więcej, nawet gdy ktoś przeniesie plik z parowaniem na serwer."""
        with self._lock:
            wpis = self._dane["urzadzenia"].get(urz) or {}
        return ustawienia().serwer_osoby and wpis.get("wlasciciel") is True

    def _zapytaj_api(self, urz: str, t: dict) -> telefon_api.Odpowiedz:
        metoda, sciezka = t.get("metoda"), t.get("sciezka")
        jezyk = "en" if t.get("jezyk") == "en" else "pl"
        if self.api is None or not telefon_api.dozwolone(metoda, sciezka, self._wlasciciel_serwera(urz)):
            log.info("telefon: odmowa dla %s", str(metoda)[:10])
            if ustawienia().serwer_osoby:
                return telefon_api.blad(403, telefon_api.NIE_NA_SERWERZE, jezyk)
            return telefon_api.blad(403, telefon_api.TYLKO_NA_KOMPUTERZE, jezyk, telefon_api.NA_KOMPUTERZE)
        if metoda != "GET" and abs(time.time() * 1000 - t["czas"]) > WAZNOSC_DECYZJI_MS:
            return telefon_api.blad(
                409,
                "Ta zmiana za długo czekała w drodze do Kamila, więc jej nie zapisałem. "
                "Sprawdź, co jest teraz, i zrób ją jeszcze raz.",
                jezyk,
            )
        return self.api(metoda, sciezka, t.get("cialo"), jezyk)

    def _odloz(self, urz: str, mid: str, tresc: bytes) -> None:
        """Duża odpowiedź czeka w pamięci, aż telefon ją dociągnie. Nowsze wypychają najstarsze."""
        teraz = time.monotonic()
        with self._lock:
            for k in [k for k, (_, czas) in self._odpowiedzi.items() if teraz - czas > WAZNOSC_ODPOWIEDZI_S]:
                del self._odpowiedzi[k]
            while self._odpowiedzi and sum(len(o) for o, _ in self._odpowiedzi.values()) + len(tresc) > MAX_CZEKAJACYCH:
                del self._odpowiedzi[next(iter(self._odpowiedzi))]
            self._odpowiedzi[(urz, mid)] = (tresc, teraz)

    def _w_slacku(self) -> bool:
        """Czy stałe zadanie założone na telefonie może oddać wynik właścicielowi w Slacku (wybór w formularzu)."""
        if self.api is None:
            return False
        from openkamil.rutyny_api import _wlasciciel_w_slacku

        try:
            return _wlasciciel_w_slacku() is not None
        except Exception:  # baza zajęta albo jeszcze nie wstała: telefon pokaże wynik w aplikacji
            log.debug("Telefon: nie wiem, czy Slack jest połączony", exc_info=True)
            return False

    def _dalsza_czesc(self, urz: str, t: dict) -> dict:
        klucz, od = (urz, str(t.get("czesc", ""))[:64]), t.get("od")
        with self._lock:
            tresc, _ = self._odpowiedzi.get(klucz, (None, 0))
            if tresc is None or type(od) is not int or not 0 <= od < len(tresc):
                raise ValueError("Pobieranie się przerwało. Otwórz ten ekran jeszcze raz.")
            kawalek = tresc[od : od + MAX_KAWALEK]
            if od + len(kawalek) >= len(tresc):
                del self._odpowiedzi[klucz]
        return {"rozmiar": len(tresc), "od": od, "kawalek": _b64(kawalek)}

    def _pokazuj_czynnosci(self, urz: str, mid: str, sterowanie: object) -> None:
        """Telefon widzi, co Kamil robi w tej chwili (z użytego narzędzia), także gdy Kamil sam nic nie napisze."""
        patrza = getattr(sterowanie, "przy_czynnosci", None)
        if patrza is None:
            return
        ostatnia: list = [None]

        def pokaz(c) -> None:
            if c != ostatnia[0]:
                ostatnia[0] = c
                self._wyslij(urz, {"id": mid, "typ": "teraz", **c.zapis()}, tylko_teraz=True)

        patrza.append(pokaz)

    def _zlecenie(
        self,
        urz: str,
        mid: str,
        tekst: str,
        historia: list,
        wybor: dict | None,
        zlecenie: object,
        praca: Praca,
        wiadomosc: int | None = None,
        wlasne: str | None = None,
    ) -> None:
        from openkamil.usuniete_wiadomosci import bez_usunietych

        katalog = self._katalog_zlecenia(urz, zlecenie)
        usuniete = self.rozmowy.usuniete(katalog) if self.rozmowy is not None and katalog is not None else set()
        wpisy = bez_usunietych(usuniete, ((w.get("id"), w) for w in historia if isinstance(w, dict)))
        rozmowa = dlugie.historia((str(w.get("kto")), str(w.get("tekst", ""))) for w in wpisy)
        # Własne słowa osoby (najnowsze pierwsze), jak w oknie aplikacji: zgoda wprost w nich działa bez karty.
        wczesniej = [
            (w.get("id"), str(w["tekst"])) for w in reversed(wpisy) if w.get("kto") != "kamil" and w.get("tekst")
        ][: slowa_rozmow.Z_HISTORII]
        slowa = (
            slowa_rozmow.przyjmij(katalog, wiadomosc, tekst, wlasne),
            *slowa_rozmow.z_historii(katalog, wczesniej),
        )
        praca.postep = lambda p: self._wyslij(urz, {"id": mid, "typ": "postep", "tekst": str(p)[:500]})
        praca.w_kolejce = lambda nr: self._wyslij(urz, {"id": mid, "typ": "kolejka", "nr": int(nr)})
        praca.zaczynam = lambda: self._wyslij(urz, {"id": mid, "typ": "zaczynam"})
        self._pokazuj_czynnosci(urz, mid, praca.sterowanie)
        praca.slowa = slowa
        if praca.sterowanie is not None:
            praca.sterowanie.poprzednia = samo_tak.z_rozmowy(
                (str(w.get("kto")), str(w.get("tekst", ""))) for w in wpisy
            )
        try:
            if self.pliki is not None and katalog is not None:
                praca.zalaczniki = self.pliki.wejscie(katalog)
            w = self.wykonaj(tekst, rozmowa, wybor, praca)
            wynik = dict(zip(("tekst", "dostawca", "ok"), w, strict=True)) if isinstance(w, tuple) else dict(w)
        except Exception:  # noqa: BLE001
            log.exception("telefon: zlecenie nie powiodło się")
            wynik = {"tekst": NIE_UDALO_SIE, "dostawca": None, "ok": False}
        finally:
            self._sterowanie.pop((urz, mid), None)
            praca.sterowanie.zamknij()  # późny dopisek dostaje „nie”, a telefon wysyła go jako nowe zlecenie
            if praca.rozmowa is not None:
                praca.rozmowa.koniec()
        tresc = {
            "id": mid,
            "typ": "wynik",
            "tekst": wynik.get("tekst", ""),
            "dostawca": wynik.get("dostawca"),
            "ok": bool(wynik.get("ok")),
        }
        for k in ("szkice", "pliki", "prosby", "formularze", "wraca"):
            if wynik.get(k):
                tresc[k] = wynik[k]
        self._wyslij(urz, tresc)
        self._powiadomienia.submit(self._powiadom, urz, mid, bool(tresc.get("szkice")))


def _krotszy_szkic(sz: object) -> object:
    if isinstance(sz, dict) and isinstance(sz.get("podglad"), str) and len(sz["podglad"]) > MAX_PODGLAD:
        return {**sz, "podglad": sz["podglad"][:MAX_PODGLAD] + tu("…\n\n(Całość w aplikacji na komputerze.)")}
    return sz


def przytnij(tresc: dict) -> dict:
    """Wiadomość do telefonu mieści się w limicie przekaźnika: najpierw krótsze podglądy szkiców, potem krótszy tekst
    odpowiedzi (z dopiskiem, że całość jest na komputerze). Mała wiadomość zostaje bez zmian."""
    if len(json.dumps(tresc)) <= MAX_TRESC:
        return tresc
    t = dict(tresc)
    for k in ("szkice", "szkic"):
        if isinstance(t.get(k), list):
            t[k] = [_krotszy_szkic(x) for x in t[k]]
        elif isinstance(t.get(k), dict):
            t[k] = _krotszy_szkic(t[k])
    r = t.get("rozstrzygniecie")
    if isinstance(r, dict) and isinstance(r.get("szkic"), dict):
        t["rozstrzygniecie"] = {**r, "szkic": _krotszy_szkic(r["szkic"])}
    if len(json.dumps(t)) > MAX_TRESC and isinstance(t.get("tekst"), str):
        dopisek = tu("…\n\n(Odpowiedź jest dłuższa. Całość zobaczysz w aplikacji OpenKamil na komputerze.)")
        caly = t["tekst"]
        dlugosc = len(caly)
        while dlugosc > 0 and len(json.dumps({**t, "tekst": caly[:dlugosc] + dopisek})) > MAX_TRESC:
            dlugosc = dlugosc * 3 // 4
        t["tekst"] = caly[:dlugosc] + dopisek
    if len(json.dumps(t)) > MAX_TRESC:
        za_duza = tu("Odpowiedź jest za duża dla telefonu. Zobacz ją w aplikacji OpenKamil na komputerze.")
        if t.get("typ") == "wynik":
            return {"id": t.get("id"), "typ": "wynik", "tekst": za_duza, "dostawca": t.get("dostawca"), "ok": False}
        return {"id": t.get("id"), "typ": t.get("typ"), "blad": za_duza}
    return t


class ZgodyKomputera(Zgody):
    """Szkice właściciela tego komputera, te same co w oknie aplikacji: ta sama funkcja zatwierdza (dokładnie
    raz), a karta w Slacku albo Teams traci przyciski jak po kliknięciu w aplikacji."""

    def lista(self) -> list[dict]:
        from openkamil import szkice
        from openkamil.ai.api import _szkic_api
        from openkamil.pamiec import WLASCICIEL

        lista = [_szkic_api(sz).model_dump() for sz in szkice.czekajace(WLASCICIEL)]
        # Do telefonu idzie najwyżej MAX_SZKICOW: najpierw te, których człowiek nie ma w komunikatorze.
        return sorted(lista, key=lambda sz: sz["w_komunikatorze"])

    def jeden(self, sid: int) -> dict | None:
        from openkamil import szkice
        from openkamil.ai.api import _szkic_api
        from openkamil.pamiec import WLASCICIEL

        sz = szkice.szkic(sid)
        return _szkic_api(sz).model_dump() if sz is not None and WLASCICIEL in (sz.kto, sz.osoba) else None

    def zatwierdz(self, sid: int, wybor: str | None = None) -> dict:
        from openkamil import szkice
        from openkamil.ai.api import _po_kliknieciu, _rozstrzygniecie
        from openkamil.pamiec import WLASCICIEL

        r = szkice.zatwierdz(sid, WLASCICIEL, wybor=wybor)
        _po_kliknieciu(sid, r)
        return _rozstrzygniecie(r).model_dump()

    def odrzuc(self, sid: int, uwaga: str | None = None) -> tuple[dict, str | None]:
        from openkamil import szkice, zgoda
        from openkamil.ai.api import _po_kliknieciu, _popraw_w_slacku, _rozstrzygniecie
        from openkamil.pamiec import WLASCICIEL

        r = szkice.odrzuc(sid, WLASCICIEL, uwaga or "")
        _po_kliknieciu(sid, r, uwaga)
        if not uwaga or not r.ok or r.szkic is None:
            return _rozstrzygniecie(r).model_dump(), None
        polecenie = zgoda.polecenie_poprawki(r.szkic, uwaga)
        if r.szkic.kanal == "slack" and r.szkic.rozmowa and r.szkic.watek:
            _popraw_w_slacku(r.szkic, polecenie, uwaga)
            return _rozstrzygniecie(r).model_dump(), None
        return _rozstrzygniecie(r).model_dump(), polecenia.zapamietaj(polecenie, uwaga.strip())


class PlikiKomputera(Pliki):
    """Te same katalogi i zasady co pliki dołączane w oknie aplikacji i ekran „Pliki” (openkamil.pliki_zlecen)."""

    def sprawdz(self, nazwa: str, rozmiar: int) -> None:
        from openkamil import pliki as pl

        if rozmiar > (pl.MAX_Z_ROZMOWY if na_serwerze() else pl.MAX_ROZMIAR_WEJSCIA):
            raise ValueError(
                tu(f"Plik {nazwa} ma ponad 20 MB, a tyle przechodzi z telefonu. Dołącz go w aplikacji na komputerze.")
            )
        if not rozmiar:
            raise ValueError(f"Plik {nazwa} jest pusty.")

    def zapisz(self, zlecenie: str, nazwa: str, tresc: bytes) -> dict:
        from openkamil import pliki_zlecen

        try:
            o = pliki_zlecen.opis(pliki_zlecen.zapisz(zlecenie, nazwa, tresc))
        except pliki_zlecen.BladPliku as e:
            raise ValueError(e.komunikat) from None
        if o is None:
            raise ValueError(f"Nie udało się zapisać pliku {nazwa}. Dołącz go jeszcze raz.")
        return o

    def wejscie(self, zlecenie: str) -> Path | None:
        from openkamil import pliki_zlecen

        return pliki_zlecen.wejscie(zlecenie)

    def otworz(self, klucz: str) -> Path:
        from openkamil import pliki_zlecen

        try:
            return pliki_zlecen.sciezka(klucz)
        except pliki_zlecen.BladPliku as e:
            raise ValueError(e.komunikat) from None


class RozmowaKomputera(Rozmowa):
    def __init__(self, zlecenie: str, tekst: str, odpowiedz: int | None, uwagi: str, sterowanie: object):
        from openkamil.ai.api import zacznij_prace

        self.zlecenie, self.tekst, self.odpowiedz, self.uwagi = zlecenie, tekst, odpowiedz, uwagi
        self.praca = zacznij_prace(zlecenie, sterowanie)
        self.praca.odpowiedz = odpowiedz

    def postep(self, dalej: Callable[[str], None]) -> Callable[[str], None]:
        """Krok pracy i do rozmowy (okno aplikacji), i do telefonu."""

        def oba(krok: str) -> None:
            self.praca.postep(krok)
            dalej(krok)

        return oba

    def wynik(self, w, wybor: dict) -> None:
        from openkamil.ai.api import WynikZlecenia, czeka_na_konto, wynik_pracy, zapisz_wynik
        from openkamil.ai.logowanie import domyslna_usluga

        if self.odpowiedz is None:
            return
        self.praca.sterowanie.zamknij()
        try:
            pelny = wynik_pracy(w, domyslna_usluga(), self.praca, self.tekst, wybor)
        except Exception:  # noqa: BLE001  (sama odpowiedź i tak ma trafić do rozmowy)
            log.exception("telefon: wynik bez szczegółów w rozmowie")
            czeka = {"polacz_ponownie": w.polacz_ponownie, "czeka_na_konto": czeka_na_konto(w)}
            pelny = WynikZlecenia(tekst=w.tekst, dostawca=w.dostawca, ok=w.ok, **czeka)
        zapisz_wynik(self.zlecenie, self.odpowiedz, pelny, self.tekst, self.uwagi)

    def blad(self, tekst: str) -> None:
        from openkamil.ai.api import WynikZlecenia, zapisz_wynik

        if self.odpowiedz is not None:
            zapisz_wynik(self.zlecenie, self.odpowiedz, WynikZlecenia(tekst=tekst, dostawca=None, ok=False), "", "")

    def koniec(self) -> None:
        from openkamil.ai.api import koniec_pracy

        koniec_pracy(self.zlecenie, self.praca)


class RozmowyKomputera(Rozmowy):
    """Rozmowy z listy w oknie aplikacji (openkamil.rozmowy_aplikacji): telefon czyta je i zapisuje przez `api`, a
    zlecenie z telefonu dopisujemy od razu, więc widać je w oknie, zanim Kamil skończy."""

    def przyjmij(self, zlecenie: str, tekst: str, watek: object, uwagi: str, sterowanie: object) -> RozmowaKomputera:
        from openkamil import rozmowy_aplikacji

        odpowiedz = rozmowy_aplikacji.miejsce_na_odpowiedz(watek)
        r = RozmowaKomputera(zlecenie, tekst, odpowiedz, uwagi, sterowanie)
        if odpowiedz is not None:
            try:
                rozmowy_aplikacji.dopisz_zlecenie(zlecenie, watek)
            except Exception:  # noqa: BLE001  (praca idzie dalej, a telefon dostanie wynik i sam zapisze rozmowę)
                log.exception("telefon: zlecenie nie zapisało się w rozmowie")
        return r

    def po_usunieciu_danych(self, tekst: str, t: dict) -> dict | None:
        from openkamil import epoka_rozmow
        from openkamil.db import sesja

        epoka = t.get("epoka")
        try:
            with sesja() as s:
                kiedy = epoka_rozmow.wyczyszczono(s) // 1000
                znana = epoka if isinstance(epoka, str) else ""
                nie_wie = bool(znana) and epoka_rozmow.ocen(s, znana, 0).wyczyszczono is not None
        except SQLAlchemyError:
            log.exception("telefon: nie wiadomo, czy zlecenie jest sprzed usunięcia danych")
            return t
        if t["czas"] < kiedy:
            return None
        if not nie_wie:
            return t
        # Napisane już po usunięciu, ale w dawnej rozmowie: zostaje sama nowa wiadomość z miejscem na odpowiedź.
        nowe = {**t, "historia": []}
        if isinstance(w := t.get("watek"), dict):
            msgs = w["msgs"] if isinstance(w.get("msgs"), list) else []
            od = max((i for i, m in enumerate(msgs) if isinstance(m, dict) and m.get("kto") == "ty"), default=len(msgs))
            tytul = tekst.splitlines()[0][:60]
            nowe["watek"] = {"id": w.get("id"), "tytul": tytul, "powstalo": t["czas"], "msgs": msgs[od:]}
        return nowe

    def wyciszona(self, zlecenie: str) -> bool:
        from openkamil import rozmowy_aplikacji

        return rozmowy_aplikacji.wyciszona(zlecenie)

    def usuniete(self, zlecenie: str) -> set[int]:
        from openkamil import rozmowy_aplikacji

        return rozmowy_aplikacji.usuniete(zlecenie)


SPRZED_USUNIECIA = (
    "Ta wiadomość powstała, zanim usunięto dane z komputera, więc Kamil jej nie wykonał. "
    "Jeśli nadal tego potrzebujesz, wyślij ją jeszcze raz."
)
NIE_UDALO_SIE = "Nie udało się wykonać zlecenia. Spróbuj jeszcze raz."
_telefony: Telefony | None = None


def jest_polaczony() -> bool:
    """Czy człowiek ma połączony telefon. Samo pytanie niczego nie uruchamia."""
    return _telefony is not None and _telefony.sa()


def telefony() -> Telefony:
    """Jedna instancja na serwer (aplikacja na komputer)."""
    global _telefony
    if _telefony is None:
        from openkamil.ai.logowanie import domyslna_usluga
        from openkamil.wykonawca import wykonaj_tekst

        u = ustawienia()

        def wykonaj(tekst: str, historia: str, wybor: dict | None, praca: Praca) -> dict:
            from openkamil import formularze_okna, pliki_zlecen, przerwanie, zlecenia_okna
            from openkamil.ai.api import _prosby_api, _szkice_api

            w, r = wybor or {}, praca.rozmowa
            polecenie, slowa, wznowienie = tekst, praca.slowa, None
            skad = tu("aplikacja OpenKamil na telefonie")
            try:
                if praca.zalaczniki is not None:
                    pliki_zlecen.rozdziel(praca.zalaczniki, tekst, bool(historia))
                if r is not None and slowa and slowa[0]:
                    f = formularze_okna.odpowiedz_zdaniem(r.zlecenie, tekst)
                    if f is not None:
                        polecenie, slowa, wznowienie = formularze_okna.po_zdaniu(f, tekst, slowa)
                with zlecenia_okna.kopia(
                    r.zlecenie if r is not None else None,  # bez rozmowy na komputerze nie ma dokąd wrócić
                    r.odpowiedz if r is not None else None,
                    praca.sterowanie,
                    tekst=polecenie,
                    historia=historia,
                    slowa=slowa,
                    zalaczniki=praca.zalaczniki,
                    skad=skad,
                    wybor=w,
                    uwagi=r.uwagi if r is not None else "",
                    wznowienie=wznowienie,
                ) as kopia:
                    wynik = wykonaj_tekst(
                        polecenie,
                        historia,
                        None,
                        katalog_pracy=u.katalog_danych / "praca",
                        dostawca=w.get("dostawca"),
                        konto_ai=w.get("konto"),
                        model=w.get("model"),
                        wysilek=w.get("wysilek"),
                        skad=skad,
                        postep=praca.postep if r is None else r.postep(praca.postep),
                        w_kolejce=praca.w_kolejce,
                        zaczynam=praca.zaczynam,
                        slowa=slowa,
                        zadanie=polecenie,
                        sterowanie=praca.sterowanie,
                        zalaczniki=praca.zalaczniki,
                        aplikacja=r.zlecenie if r is not None else "",
                        zlecenie=kopia.ciag,
                        wznowienie=wznowienie,
                    )
                    if kopia.przejmij(wynik, praca.sterowanie):  # wynik przyjdzie do rozmowy, gdy praca wróci
                        wroce = {"tekst": tu(zlecenia_okna.WROCE), "dostawca": wynik.dostawca, "ok": True}
                        return wroce | {"wraca": True, "szkice": [], "pliki": [], "prosby": [], "formularze": []}
            except Exception:
                if r is not None:
                    r.blad(NIE_UDALO_SIE)
                raise
            if r is None or r.odpowiedz is None:  # rozmowa jest tylko w telefonie
                przerwanie.okno_nie_wroci(wynik)
            if r is not None:
                r.wynik(wynik, w)
            return {
                "tekst": wynik.tekst,
                "dostawca": wynik.dostawca,
                "ok": wynik.ok,
                "szkice": [s.model_dump() for s in _szkice_api(wynik.szkice)],
                "pliki": [o for p in wynik.pliki if (o := pliki_zlecen.opis(p))],
                "formularze": formularze_okna.pod_wynikiem(getattr(wynik, "pytania", ()), praca.sterowanie),
                # Człowiek pisze z telefonu, więc pomaga na stronie też z niego.
                "prosby": [p.model_dump() for p in _prosby_api(wynik.prosby, tekst)] if zdalnie.dziala() else [],
            }

        def modele(dostawca: str, konto: str | None) -> list[dict]:
            return domyslna_usluga().modele(dostawca, konto)["modele"]

        _telefony = Telefony(
            u.katalog_danych,
            u.przekaznik_url,
            u.strona_telefonu,
            wykonaj,
            lambda: domyslna_usluga().konta(),
            modele,
            # Na serwerze zespołu (brama) szkice zatwierdza się w Slacku i Teams, a pliki zleceń zostają na serwerze.
            ZgodyKomputera() if u.brama_sekret is None else None,
            PlikiKomputera() if u.brama_sekret is None else None,
            rozmowy=RozmowyKomputera() if u.brama_sekret is None else None,
            # Ekrany aplikacji na telefonie są tylko dla właściciela komputera, nie dla serwera zespołu.
            api=telefon_api.zapytaj_siebie if u.brama_sekret is None else None,
        )
        zmiany.podlacz(_telefony.na_zywo)
        if drugi_komputer.wlaczone():
            from openkamil.drugi_komputer.dom import Dom
            from openkamil.drugi_komputer.uslugi import nazwa_komputera
            from openkamil.drugi_komputer.wykonanie import PracaWDomu

            praca_w_domu = PracaWDomu(u.katalog_danych, ZgodyKomputera(), PlikiKomputera())
            _telefony.komputery = Dom(_telefony, praca_w_domu, nazwa_komputera())
        if urzadzenia.wlaczone():
            from openkamil.urzadzenia.komputer import dla

            _telefony.urzadzenia = dla(_telefony)
    return _telefony
