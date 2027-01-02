"""Logowanie z telefonu: człowiek wpisuje login, hasło i kod w zwykłe pola na swoim telefonie, a Kamil u siebie.

Telefon wysyła je raz, zaszyfrowane. Nie idzie żaden obraz, więc wystarcza słaby internet. Same pola wypełnia aplikacja
(desktop/logowanie-z-telefonu.js) na prawdziwej karcie przeglądarki; tutaj jest tylko droga między nią a telefonem.

- `login_stan` {bilet}: co jest teraz do zrobienia: hasło, kod, potwierdzenie w innym telefonie, czekanie, koniec albo
  `strona` (nie umiemy tego zrobić polami, więc telefon pokazuje stronę na żywo, zdalnie.py).
- `login_klucz` {bilet, adres, krok}: jednorazowy klucz na jedną wysyłkę, ważny WAZNOSC_KLUCZA_S.
- `login_wyslij` {bilet, nr, klucz, dane}: login i hasło albo kod, zaszyfrowane tym kluczem.

Okno aplikacji na innym komputerze umie też „Zaloguj się tutaj”: człowiek loguje się na prawdziwej stronie u siebie
i udostępnia gotowe zalogowanie (desktop/zaloguj-tutaj.js). Idzie tą samą drogą, krokiem `zalogowanie`:
- `login_strona` {bilet}: pełny adres strony na karcie Kamila, tylko do otwarcia okienka.
- `login_wyslij` z `czesc` i `czesci`: szyfrogram w częściach, bo bywa większy niż jedna wiadomość.

Czego pilnujemy:
- Hasło i kod są tylko w pamięci, przez chwilę potrzebną do wpisania. Nie ma ich w bazie, dzienniku, rozmowie ani w tym,
  co czyta model: Kamil dowiaduje się tylko, że człowiek skończył.
- Nic nie czeka w kolejce. Klucz powstaje tuż przed wysyłką i znika po pierwszym użyciu, więc wiadomość powtórzona albo
  spóźniona jest dla nas nieczytelna, także gdy ktoś później pozna klucz pary.
- Adres pochodzi z karty przeglądarki. Telefon odsyła ten, który człowiek widział, a aplikacja porównuje go ze stroną tuż
  przed wpisaniem; inny adres kończy się pytaniem od nowa.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from openkamil import telefon_api, uwaga
from openkamil.przegladarka import na_zywo, zdalnie

log = logging.getLogger(__name__)

TYPY = ("login_stan", "login_strona", "login_klucz", "login_wyslij")
WAZNOSC_KLUCZA_S = 20  # telefon bierze klucz i od razu wysyła; dłużej trwa tylko przy zerwanym połączeniu
WAZNOSC_ZALOGOWANIA_S = 120  # zalogowanie idzie w częściach, więc na słabym internecie trwa to dłużej
MAX_CZESCI, MAX_ZNAKOW = 6, 480_000  # szyfrogram zalogowania: desktop/zaloguj-tutaj.js wysyła najwyżej 320 KB treści
WYNIK_S = 600  # tyle czasu telefon, który stracił zasięg, może się dowiedzieć, że logowanie się udało
CO_ILE_S = 1.0
MAX_KLUCZY = 50
KROKI = ("haslo", "kod", "potwierdz", "czekam", "strona", "zalogowano")
ODMOWY = ("trwa", "zle_dane", "inny_adres", "inny_krok")
NIE_SPRAWDZE = "Nie mogę teraz sprawdzić strony logowania. Próbuję dalej…"


def dziala() -> bool:
    """Gdy przeglądarka Kamila jest w aplikacji (Mac i Windows). Na serwerze zostaje strona na żywo."""
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    return npz.wlaczone_w_aplikacji()


@dataclass
class _Klucz:
    nasz: ec.EllipticCurvePrivateKey
    bilet: str
    urz: str
    adres: str
    krok: str
    do: float
    do_zegar: float  # drugi termin ze zwykłego zegara: `monotonic` stoi, gdy Mac śpi

    czesci: dict[int, str] = field(default_factory=dict)  # szyfrogram zalogowania, póki nie dojdzie cały

    def wazny(self) -> bool:
        return time.monotonic() <= self.do and time.time() <= self.do_zegar


def _tekst(x: object, najwyzej: int) -> str:
    return x[:najwyzej] if isinstance(x, str) else ""


def _caly(x: object, najwyzej: int) -> str:
    """Hasła nie przycinamy: za długie traktujemy jak brak, a człowiek dowiaduje się, że dane są złe."""
    return x if isinstance(x, str) and len(x) <= najwyzej else ""


def dla_telefonu(s: dict) -> dict:
    """Stan z aplikacji dla telefonu: tylko znane pola i krótkie teksty (część z nich napisała cudza strona)."""
    krok = s.get("krok") if s.get("krok") in KROKI else "strona"
    w: dict = {"krok": krok, "adres": _tekst(s.get("adres"), 300), "host": _tekst(s.get("host"), 253)}
    w |= {k: True for k in ("mozeZapisac", "odrzucone", "niewpisane", "nowyAdres", "nieprzyjete") if s.get(k) is True}
    if krok == "haslo":  # strona, która zna już login, pyta tylko o hasło; telefon pokazuje wtedy jedno pole
        pola = s.get("pola")
        w["poleLoginu"] = not isinstance(pola, dict) or pola.get("login") is not False
        if login := _tekst(s.get("loginNaStronie"), 320):
            w["loginNaStronie"] = login
    if isinstance(s.get("zapisano"), bool):
        w["zapisano"] = s["zapisano"]
    if isinstance(s.get("do"), int | float):
        w["do"] = s["do"]
    if komunikat := _tekst(s.get("komunikat"), 200):
        w["komunikat"] = komunikat
    if krok == "potwierdz" and (numer := _tekst(s.get("numer"), 8)):
        w["numer"] = numer
    if krok == "strona":
        w["powod"] = "zagadka" if s.get("powod") == "zagadka" else "inna"
    if krok == "kod" and isinstance(s.get("kod"), dict):
        k = s["kod"]
        ile = k.get("ile")
        w["kod"] = {
            "ile": ile if type(ile) is int and 0 < ile <= 12 else 0,
            "cyfry": k.get("cyfry") is True,
            "skad": k.get("skad") if k.get("skad") in ("sms", "mail", "aplikacja") else "",
        }
    return w


def klucz_wysylki(wspolny: bytes, nr: str, pokoj: str, urz: str, bilet: str) -> bytes:
    info = f"openkamil-logowanie|{pokoj}|{urz}|{bilet}".encode()
    return HKDF(SHA256(), 32, salt=nr.encode(), info=info).derive(wspolny)


def podpis_wysylki(nr: str, adres: str, krok: str) -> bytes:
    """Adres i krok, które człowiek widział: podmiana któregokolwiek psuje szyfrogram."""
    return f"{nr}|{adres}|{krok}".encode()


def _do_logowania(pr: uwaga.Prosba) -> bool:
    """Kamil prosił o samo zalogowanie. Przy płatności albo innej prośbie człowiek działa na prawdziwej stronie."""
    from openkamil.przegladarka.narzedzia_przegladarki import LOGOWANIA

    return pr.powod in LOGOWANIA


class Logowanie:
    """`wyslij(urz, treść, tylko_teraz=True)`: odpowiedź, która nie czeka w kolejce. `pokoj`: pokój przekaźnika."""

    def __init__(self, wyslij: Callable[..., None], pokoj: Callable[[], str]):
        self._wyslij, self._pokoj = wyslij, pokoj
        # Wpisywanie trwa kilka sekund; pytanie o stan nie może na nie czekać.
        self._stany = ThreadPoolExecutor(max_workers=2, thread_name_prefix="telefon-logowanie")
        self._wysylki = ThreadPoolExecutor(max_workers=2, thread_name_prefix="telefon-haslo")
        self._zamek = threading.Lock()
        self._klucze: dict[str, _Klucz] = {}
        self._ostatni: dict[str, tuple[str, float]] = {}  # bilet -> (numer przyjętej wysyłki, kiedy)
        self._wyniki: dict[str, tuple[str, dict, float]] = {}  # bilet -> (urządzenie, wynik, kiedy)
        self._pilnowane: set[str] = set()

    def obsluz(self, urz: str, mid: str, typ: str, t: dict) -> None:
        (self._wysylki if typ == "login_wyslij" else self._stany).submit(self._odpowiedz, urz, mid, typ, t)

    def _odpowiedz(self, urz: str, mid: str, typ: str, t: dict) -> None:
        odp: dict = {"id": mid, "typ": "odpowiedz"}
        try:
            if not dziala():
                raise na_zywo.BladPodgladu(zdalnie.BRAK_OKNA, koniec=True)
            bilet = _tekst(t.get("bilet"), 64)
            if typ == "login_stan" and (w := self._wynik(bilet, urz)) is not None:
                odp["logowanie"] = w
            else:
                if not zdalnie.wolno(bilet, None):
                    raise na_zywo.BladPodgladu(na_zywo.NIE_DZIALA, koniec=True)
                try:
                    pd, pr = na_zywo.przejmij(bilet, f"urz:{urz}")
                except na_zywo.BladPodgladu:
                    if typ == "login_stan" and (w := self._wynik(bilet, urz)) is not None:  # skończyło się w tej chwili
                        odp["logowanie"] = w
                        return
                    raise
                if typ == "login_stan":
                    odp["logowanie"] = self._stan(pd, pr, urz)
                elif typ == "login_strona":
                    odp.update(self._strona(pd, pr))
                elif typ == "login_klucz":
                    odp.update(self._nowy_klucz(bilet, urz, t, _do_logowania(pr)))
                else:
                    odp.update(self._przyjmij(pd, pr, urz, t))
        except na_zywo.BladPodgladu as e:
            odp["stan_okna"] = {"koniec": e.koniec, "tekst": telefon_api.w_jezyku(str(e), t.get("jezyk"))}
        except Exception as e:  # noqa: BLE001 - treść błędu mogłaby nieść wpisane hasło, więc w dzienniku sam jego rodzaj
            log.warning("logowanie z telefonu: %s nie wyszło (%s)", typ, type(e).__name__)
            odp["stan_okna"] = {"koniec": False, "tekst": telefon_api.w_jezyku(NIE_SPRAWDZE, t.get("jezyk"))}
        finally:
            self._wyslij(urz, odp, tylko_teraz=True)

    # --- stan ---------------------------------------------------------------------------------------------------------
    def _stan(self, pd: na_zywo.Podglad, pr: uwaga.Prosba, urz: str) -> dict:
        try:
            s = na_zywo._okno().stan_logowania(pd.prosba)  # noqa: SLF001 - ta sama droga do okna
        except na_zywo.BladPodgladu:
            raise
        except Exception as e:  # noqa: BLE001 - most aplikacji bywa chwilę zajęty; telefon pyta jeszcze raz
            if na_zywo._skonczona_w_oknie(pd.prosba):  # noqa: SLF001
                raise na_zywo.BladPodgladu(na_zywo.NIE_DZIALA, koniec=True) from None
            log.warning("logowanie z telefonu: brak stanu strony (%s)", type(e).__name__)
            raise na_zywo.BladPodgladu(NIE_SPRAWDZE) from None
        w = dla_telefonu(s)
        if _tekst(s.get("tutaj"), 1) and _do_logowania(pr):  # sam znak, że można; adres daje dopiero `login_strona`
            w["tutaj"] = True
        if w["krok"] == "zalogowano" and self._dokoncz(pd, pr, urz, w):
            return self._wynik(pd.bilet, urz) or w
        with self._zamek:
            self._usun_stare()
            if o := self._ostatni.get(pd.bilet):
                w["ostatni"] = o[0]
        return w

    def _wynik(self, bilet: str, urz: str) -> dict | None:
        with self._zamek:
            granica = time.monotonic() - WYNIK_S
            for zbior in (self._wyniki, self._ostatni):
                for k in [k for k, v in zbior.items() if v[-1] < granica]:
                    del zbior[k]
            w = self._wyniki.get(bilet)
        return dict(w[1]) if w is not None and w[0] == urz else None

    def _dokoncz(self, pd: na_zywo.Podglad, pr: uwaga.Prosba, urz: str, w: dict) -> bool:
        """Człowiek jest zalogowany, więc Kamil wraca do pracy jak po „Gotowe”. Gdy prosił o coś więcej niż logowanie
        (np. płatność), sama prośba zostaje: logowanie nie jest zgodą na nic innego."""
        if not _do_logowania(pr):
            return False
        with self._zamek:
            if pd.bilet in self._wyniki:
                return True
            self._wyniki[pd.bilet] = (urz, {**w, "koniec": True}, time.monotonic())
        pr.zalogowany = True  # Kamil ma przeczytać, co się stało, a nie że ktoś coś kliknął
        try:
            na_zywo.zakoncz(pd, pr, uwaga.ZROBIONE)
        except na_zywo.BladPodgladu:  # w tej samej chwili ktoś kliknął „Gotowe” albo „Anuluj” gdzie indziej
            pr.zalogowany = False
            if pr.stan != uwaga.ZROBIONE:
                with self._zamek:
                    self._wyniki.pop(pd.bilet, None)
                raise
        return True

    def _pilnuj(self, pd: na_zywo.Podglad, pr: uwaga.Prosba, urz: str) -> None:
        """Po przyjętej wysyłce Kamil sam zauważa zalogowanie, także gdy telefon stracił w tym czasie zasięg."""
        with self._zamek:
            if pd.bilet in self._pilnowane:
                return
            self._pilnowane.add(pd.bilet)

        def petla() -> None:
            try:
                while pr.stan == uwaga.CZEKA and time.time() < pr.utworzono + uwaga.WAZNOSC_S:
                    time.sleep(CO_ILE_S)
                    try:
                        krok = self._stan(pd, pr, urz)["krok"]
                    except na_zywo.BladPodgladu as e:
                        if e.koniec:
                            return
                        continue
                    if krok not in ("czekam", "potwierdz"):  # dalej musi coś zrobić człowiek
                        return
            except Exception as e:  # noqa: BLE001
                log.warning("logowanie z telefonu: pilnowanie przerwane (%s)", type(e).__name__)
            finally:
                with self._zamek:
                    self._pilnowane.discard(pd.bilet)

        threading.Thread(target=petla, name="telefon-logowanie-pilnuj", daemon=True).start()

    # --- jedna wysyłka ------------------------------------------------------------------------------------------------
    def _strona(self, pd: na_zywo.Podglad, pr: uwaga.Prosba) -> dict:
        """Adres do otwarcia na komputerze człowieka. Bywa w nim coś tajnego, więc nie idzie przy każdym stanie."""
        s = na_zywo._okno().stan_logowania(pd.prosba) if _do_logowania(pr) else {}  # noqa: SLF001
        strona, adres = _caly(s.get("tutaj"), 8192), _tekst(s.get("adres"), 300)
        return {"strona": strona, "adres": adres} if strona and adres else {"strona": ""}

    def _usun_stare(self, bilet: str | None = None) -> None:
        for n in [n for n, v in self._klucze.items() if not v.wazny() or v.bilet == bilet]:
            del self._klucze[n]

    def _nowy_klucz(self, bilet: str, urz: str, t: dict, do_logowania: bool) -> dict:
        from openkamil.telefon import _b64

        adres, krok = _tekst(t.get("adres"), 300), t.get("krok")
        if not adres or krok not in ("haslo", "kod", *(["zalogowanie"] if do_logowania else [])):
            raise na_zywo.BladPodgladu(NIE_SPRAWDZE)
        ile = WAZNOSC_ZALOGOWANIA_S if krok == "zalogowanie" else WAZNOSC_KLUCZA_S
        do = (time.monotonic() + ile, time.time() + ile)
        k = _Klucz(ec.generate_private_key(ec.SECP256R1()), bilet, urz, adres, krok, *do)
        nr = secrets.token_urlsafe(16)
        with self._zamek:
            # Na jedną prośbę jeden ważny klucz: nowy unieważnia poprzedni.
            self._usun_stare(bilet)
            while len(self._klucze) >= MAX_KLUCZY:
                del self._klucze[next(iter(self._klucze))]
            self._klucze[nr] = k
        publiczny = k.nasz.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        return {"nr": nr, "klucz": _b64(publiczny)}

    def _czesc(self, bilet: str, urz: str, t: dict) -> dict | None:
        """Odkłada część zalogowania. Zwraca odpowiedź albo None: jest całe (w `t["dane"]`) albo trzeba zacząć od nowa."""
        nr, i, ile, dane = _tekst(t.get("nr"), 64), t.get("czesc"), t.get("czesci"), t.get("dane")
        t["dane"] = ""
        with self._zamek:
            # Ostatnia część powtórzona, bo odpowiedź na nią zginęła w drodze.
            if (o := self._ostatni.get(bilet)) and o[0] == nr:
                return {"ok": True}
            k = self._klucze.get(nr)
            if k is None or not k.wazny() or k.bilet != bilet or k.urz != urz or k.krok != "zalogowanie":
                return None
            dobra = type(i) is int and type(ile) is int and 0 <= i < ile <= MAX_CZESCI and isinstance(dane, str)
            # Ta sama część drugi raz jest w porządku, ale z inną treścią już nie.
            if (
                not dobra
                or k.czesci.get(i, dane) != dane
                or sum(map(len, k.czesci.values())) + len(dane) > MAX_ZNAKOW + len(k.czesci.get(i, ""))
            ):
                del self._klucze[nr]
                return None
            k.czesci[i] = dane
            if len(k.czesci) < ile:
                return {"ok": True, "mam": len(k.czesci)}
            t["dane"] = "".join(k.czesci[x] for x in sorted(k.czesci))
            return None

    def _otworz(self, bilet: str, urz: str, t: dict) -> tuple[str, _Klucz, dict] | None:
        """Treść wysyłki. None: klucz był już użyty, wygasł, jest do innej prośby albo ktoś coś podmienił."""
        from openkamil.telefon import _z_b64

        nr = _tekst(t.get("nr"), 64)
        with self._zamek:
            k = self._klucze.pop(nr, None)
        if k is None or not k.wazny() or k.bilet != bilet or k.urz != urz:
            return None
        try:
            ich = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _z_b64(_tekst(t.get("klucz"), 200)))
            surowe = _z_b64(_tekst(t.get("dane"), MAX_ZNAKOW if k.krok == "zalogowanie" else 8000))
            klucz = klucz_wysylki(k.nasz.exchange(ec.ECDH(), ich), nr, self._pokoj(), urz, bilet)
            tresc = json.loads(AESGCM(klucz).decrypt(surowe[:12], surowe[12:], podpis_wysylki(nr, k.adres, k.krok)))
        except (InvalidTag, ValueError):
            return None
        return (nr, k, tresc) if isinstance(tresc, dict) else None

    def _przyjmij(self, pd: na_zywo.Podglad, pr: uwaga.Prosba, urz: str, t: dict) -> dict:
        if "czesci" in t and (w := self._czesc(pd.bilet, urz, t)) is not None:
            return w
        o = self._otworz(pd.bilet, urz, t)
        if o is None:
            return {"ok": False, "powod": "pozno"}
        nr, k, tresc = o
        if k.krok == "zalogowanie":  # co w nim wolno, sprawdza aplikacja, która zna stronę na karcie
            dane = {"adres": k.adres} | {x: tresc.get(x) for x in ("ciastka", "magazyn", "cel")}
        else:
            dane = {"adres": k.adres, "login": _caly(tresc.get("login"), 320), "zapisz": tresc.get("zapisz") is True}
            dane |= {x: _caly(tresc.get(x), 1000) if x == k.krok else "" for x in ("haslo", "kod")}
        with self._zamek:
            przed = self._ostatni.get(pd.bilet)
            self._ostatni[pd.bilet] = (nr, time.monotonic())
        w: dict = {}
        try:
            okno = na_zywo._okno()  # noqa: SLF001
            w = (okno.przenies_zalogowanie if k.krok == "zalogowanie" else okno.zaloguj_przejecie)(pd.prosba, dane)
        finally:
            if w.get("ok") is not True:
                with self._zamek:
                    if przed is None:
                        self._ostatni.pop(pd.bilet, None)
                    else:
                        self._ostatni[pd.bilet] = przed
        if w.get("ok") is not True:
            return {"ok": False, "powod": w.get("powod") if w.get("powod") in ODMOWY else "zle_dane"}
        self._pilnuj(pd, pr, urz)
        return {"ok": True}
