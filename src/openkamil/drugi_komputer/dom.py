"""Komputer, na którym Kamil pracuje: paruje laptopy, przyjmuje ich zlecenia i oddaje wyniki.

Podpina się do połączenia telefonu (`Telefony.komputery`): ten sam pokój w przekaźniku, osobny plik z parami. Laptop nie
jest telefonem: ma swoją krótką listę wiadomości (protokol.DO_DOMU) i nie dosięga ekranów aplikacji.

O tym, co się dzieje, decyduje ten komputer: on liczy zgody, on mówi, która karta jest groźna, i on pilnuje terminów.
Stan zleceń leży na dysku, więc wiadomość powtórzona po restarcie niczego nie uruchomi drugi raz."""

from __future__ import annotations

import hmac
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag

from openkamil import telefon as tel
from openkamil.sterowanie import Sterowanie
from openkamil.zdania_serwera import tu

from . import protokol as pr
from . import skrytka

log = logging.getLogger(__name__)

PLIK = "drugie_komputery.json"
MAX_PAR = 5
BEZ_UZYCIA_S = 30 * 24 * 3600  # potem laptop trzeba potwierdzić jeszcze raz, w domu albo z telefonu
PAMIEC_ZLECEN_MS = 7 * 24 * pr.GODZINA_MS
MAX_NARAZ = 2
MAX_CZEKAJACYCH = 10
MAX_WYNIK = 60_000
MAX_PODGLAD = 4000
MAX_KART = 10
POSTEP_CO_S = 3.0
WAZNOSC_WYSYLKI_S = 10 * 60
MAX_PLIKOW_RAZEM = 200 * 1024 * 1024

PRZYJETE, PYTANIE, TRWA, CZEKA = "przyjete", "pytanie", "trwa", "czeka_na_zgode"
GOTOWE, BLAD, ZATRZYMANE, WYGASLO, PRZERWANE = "gotowe", "blad", "zatrzymane", "wygaslo", "przerwane"
ZYWE = frozenset({PRZYJETE, PYTANIE, TRWA})
KONCOWE = frozenset({GOTOWE, BLAD, ZATRZYMANE, WYGASLO, PRZERWANE})

STARSZA_WERSJA = "Na tym drugim komputerze jest inna wersja OpenKamil. Zaktualizuj ją tam i spróbuj jeszcze raz."


@dataclass
class Wynik:
    tekst: str
    ok: bool = True
    pliki: list[Path] = field(default_factory=list)
    karty: list[int] = field(default_factory=list)


class Praca(Protocol):
    """Co dom umie zrobić ze zleceniem. Prawdziwa wersja: wykonanie.py."""

    def wykonaj(
        self, numer: str, z: dict, historia: str, sterowanie: Sterowanie, postep: Callable[[str], None]
    ) -> Wynik: ...

    def karta(self, numer: int) -> dict | None: ...

    def grozna(self, numer: int) -> bool: ...

    def przy_karcie(self, numer: int, f: Callable[[], None]) -> None: ...

    def rozstrzygnij(self, numer: int, tak: bool) -> dict: ...

    def wycofaj(self, numer: int, powod: str) -> None: ...

    def zapisz_plik(self, numer: str, nazwa: str, tresc: bytes) -> None: ...


@dataclass
class _Parowanie:
    kod: pr.Kod
    do: float
    moja: pr.Strona = field(default_factory=pr.Strona)
    zle: int = 0
    laptop: str = ""
    publiczny: bytes = b""
    losowa: bytes = b""
    uzgodnione: pr.Uzgodnione | None = None


@dataclass
class _Wysylka:
    nazwa: str
    rozmiar: int
    tresc: bytearray
    czas: float


class Odmowa(Exception):
    """Zdanie dla drugiego komputera i krótki kod dla programu."""

    def __init__(self, kod: str, tekst: str):
        super().__init__(tekst)
        self.kod, self.tekst = kod, tekst


class Dom:
    def __init__(self, telefony: tel.Telefony, praca: Praca, nazwa: str):
        self._telefony, self._praca = telefony, praca
        self.nazwa = pr.nazwa(nazwa, tu("Komputer w domu"))
        self._plik = skrytka.Plik(telefony.katalog / PLIK)
        self._lock = threading.RLock()
        d = self._plik.czytaj()
        self._pary: dict[str, dict] = d.get("pary") or {}
        self._odlaczone: dict[str, dict] = d.get("odlaczone") or {}
        self._pytaj = bool(d.get("pytaj_zawsze"))
        self._na_dysku = skrytka.Zlecenia(telefony.katalog / skrytka.KATALOG / "przyjete")
        self._zlecenia = self._na_dysku.wczytaj()
        self._parowanie: _Parowanie | None = None
        self._widziane: dict[str, list[str]] = {}
        self._sterowanie: dict[str, Sterowanie] = {}
        self._postep: dict[str, tuple[str, float]] = {}
        self._uruchomienie, self._kolejny = pr.nowy_numer(), 0
        self._wysylki: dict[tuple[str, str, str], _Wysylka] = {}
        self._odlaczony_wyslany: dict[str, float] = {}
        self._do_pracy = ThreadPoolExecutor(max_workers=MAX_NARAZ, thread_name_prefix="drugi-komputer")
        self._szybkie = ThreadPoolExecutor(max_workers=2, thread_name_prefix="drugi-komputer-odp")
        self._pliki = ThreadPoolExecutor(max_workers=1, thread_name_prefix="drugi-komputer-pliki")
        self._po_starcie()

    def _po_starcie(self) -> None:
        """Praca, którą przerwało zamknięcie aplikacji, nie rusza sama: nie wiadomo, co zdążyła zrobić."""
        teraz = pr.teraz_ms()
        for numer, z in list(self._zlecenia.items()):
            if z["stan"] in ZYWE:
                if z["stan"] == TRWA:
                    z.update(
                        stan=PRZERWANE,
                        tekst=tu(
                            "Aplikacja w domu uruchomiła się ponownie w trakcie tego zadania. Część mogła się już wykonać."
                        ),
                    )
                else:
                    z.update(
                        zaczete=False,
                        stan=PRZERWANE,
                        tekst=tu("Aplikacja w domu uruchomiła się ponownie, zanim zaczęła to zadanie."),
                    )
                z["koniec"] = teraz
                self._na_dysku.zapisz(numer, z)
            elif z["stan"] == CZEKA:
                self._pilnuj_kart(numer)
        self._posprzataj()

    def _posprzataj(self) -> None:
        granica = pr.teraz_ms() - PAMIEC_ZLECEN_MS
        for numer, z in list(self._zlecenia.items()):
            if z["stan"] in KONCOWE and (z.get("koniec") or z["przyjeto"]) < granica:
                del self._zlecenia[numer]
                self._na_dysku.usun(numer)

    def _zapisz(self) -> None:
        self._plik.zapisz({"pary": self._pary, "odlaczone": self._odlaczone, "pytaj_zawsze": self._pytaj})

    # --- parowanie: to, co robi okno na tym komputerze ---------------------------------------------
    def nowy_kod(self) -> dict:
        kod = pr.nowy_kod(self._telefony.pokoj())
        with self._lock:
            if len(self._pary) >= MAX_PAR:
                raise ValueError(tu(f"Najwyżej {MAX_PAR} komputerów. Odłącz któryś."))
            self._parowanie = p = _Parowanie(kod, time.monotonic() + pr.WAZNOSC_KODU_S)
        self._telefony.start()
        return {"kod": p.kod.tekst(), "wazny_s": pr.WAZNOSC_KODU_S}

    def _aktywne(self) -> _Parowanie | None:
        p = self._parowanie
        if p is not None and time.monotonic() > p.do:
            self._parowanie = p = None
        return p

    def parowanie(self) -> dict:
        with self._lock:
            p = self._aktywne()
            if p is None:
                return {"stan": "brak"}
            zostalo = max(0, int(p.do - time.monotonic()))
            if p.uzgodnione is None:
                return {"stan": "czeka", "zostalo_s": zostalo, "laptop": p.laptop}
            return {"stan": "cyfry", "zostalo_s": zostalo, "laptop": p.laptop, "cyfry": p.uzgodnione.cyfry}

    def potwierdz(self, cyfry: str, tak: bool) -> dict | None:
        """Klik „To mój laptop” albo „To nie ja”. `cyfry` z ekranu: klik dotyczy tego, co człowiek naprawdę widział."""
        with self._lock:
            p = self._aktywne()
            if p is None:
                return None
            if not tak:
                self._parowanie = None
                self._wyslij_parowanie(
                    p, pr.wiadomosc("para_nie", powod=tu("Na drugim komputerze kliknięto „To nie ja”."))
                )
                return None
            if p.uzgodnione is None or not hmac.compare_digest(p.uzgodnione.cyfry, str(cyfry)):
                return None
            urz = p.kod.urz
            self._pary[urz] = {
                "klucz": skrytka.ukryj(urz, p.uzgodnione.klucz),
                "nazwa": p.laptop,
                "dodano": int(time.time()),
                "ostatnio": int(time.time()),
            }
            self._parowanie = None
            self._zapisz()
        self._wyslij(urz, pr.wiadomosc("para_gotowe"))
        self._telefony.powiadom_o_nowym(urz)
        return self._opis_pary(urz)

    def _opis_pary(self, urz: str) -> dict:
        w = self._pary[urz]
        return {
            "id": urz,
            "nazwa": w["nazwa"],
            "dodano": w["dodano"],
            "ostatnio": w["ostatnio"],
            "do_potwierdzenia": self._dawno(w),
            "dziala": skrytka.odkryj(urz, w["klucz"]) is not None,
        }

    def lista(self) -> list[dict]:
        with self._lock:
            return [self._opis_pary(u) for u in self._pary]

    def odlacz(self, urz: str) -> bool:
        """Klucz znika od razu, praca z tego laptopa staje, a zlecenia w kolejce przepadają."""
        pokoj = self._telefony.pokoj()
        with self._lock:
            w = self._pary.pop(urz, None)
            if w is None:
                return False
            klucz = skrytka.odkryj(urz, w["klucz"])
            if klucz is not None:
                self._odlaczone[urz] = {
                    "klucz": pr.b64(tel.klucz_odlaczenia(klucz, pokoj, urz)),
                    "czas": int(time.time()),
                }
                for stary in list(self._odlaczone)[: -tel.MAX_ODLACZONYCH]:
                    del self._odlaczone[stary]
            self._widziane.pop(urz, None)
            for k in [k for k in self._wysylki if k[0] == urz]:
                del self._wysylki[k]
            self._zapisz()
            numery = [n for n, z in self._zlecenia.items() if z["urz"] == urz]
        for numer in numery:
            self._stop(numer, tu("Drugi komputer został odłączony."))
            self._wycofaj_karty(numer, tu("Drugi komputer, z którego przyszło to zadanie, został odłączony."))
        self._powiedz_odlaczony(urz)
        return True

    def potwierdz_ponownie(self, urz: str) -> bool:
        with self._lock:
            if urz not in self._pary:
                return False
            self._pary[urz]["ostatnio"] = int(time.time())
            self._zapisz()
            return True

    @property
    def pytaj_zawsze(self) -> bool:
        return self._pytaj

    def ustaw_pytaj(self, tak: bool) -> None:
        with self._lock:
            self._pytaj = bool(tak)
            self._zapisz()

    @staticmethod
    def _dawno(w: dict) -> bool:
        return time.time() - w["ostatnio"] > BEZ_UZYCIA_S

    # --- styk z połączeniem telefonu ---------------------------------------------------------------
    def potrzebne_polaczenie(self) -> bool:
        """Bez blokady: pyta o to telefon pod swoją, a my pod naszą pytamy telefon o pokój."""
        p = self._parowanie
        if self._pary or (p is not None and time.monotonic() <= p.do):
            return True
        czasy = [w["czas"] for w in list(self._odlaczone.values())]
        return bool(czasy) and time.time() - max(czasy) < tel.CZUWANIE_PO_ODLACZENIU_S

    def przyjmij(self, urz: str, dane: str) -> bool:
        """True: wiadomość była od komputera (także ta odrzucona), więc telefon nie ma się czym zajmować."""
        with self._lock:
            p = self._aktywne()
            if p is not None and p.kod.urz == urz:
                self._paruj(p, dane)
                return True
            w = self._pary.get(urz)
            klucz = skrytka.odkryj(urz, w["klucz"]) if w is not None else None
        if w is None:
            if urz not in self._odlaczone:
                return False
            self._powiedz_odlaczony(urz)
            return True
        if klucz is None:
            return True
        try:
            tresc = tel.odszyfruj(klucz, self._telefony.pokoj(), urz, pr.Z_LAPTOPA, dane)
            mid, czas, typ = pr.koperta(tresc)
        except (InvalidTag, ValueError):
            log.warning("drugi komputer: odrzucona wiadomość od %s", urz)
            return True
        if self._powtorzona(urz, mid):
            return True
        try:
            pola = self._sprawdz(w, tresc, typ, czas)
        except Odmowa as e:
            self._odpowiedz(urz, mid, blad=e)
            return True
        with self._lock:
            if urz in self._pary:
                self._pary[urz]["ostatnio"] = int(time.time())
                if typ not in ("plik", "pobierz"):
                    self._zapisz()
        if typ == "odlacz":
            self._szybkie.submit(self.odlacz, urz)
        elif typ == "zlecenie":  # od razu, po kolei: numer jest na dysku, zanim przyjdzie cokolwiek następnego
            self._obsluz(urz, mid, typ, pola)
        else:
            kolejka = self._pliki if typ in ("plik", "pobierz") else self._szybkie
            kolejka.submit(self._obsluz, urz, mid, typ, pola)
        return True

    def _powtorzona(self, urz: str, mid: str) -> bool:
        widziane = self._widziane.setdefault(urz, [])
        if mid in widziane:
            return True
        widziane.append(mid)
        del widziane[: -tel.MAX_WIDZIANYCH]
        return False

    def _sprawdz(self, w: dict, tresc: dict, typ: str, czas: int) -> dict:
        if tresc.get("protokol") != pr.PROTOKOL or typ not in pr.DO_DOMU:
            raise Odmowa("wersja", tu(STARSZA_WERSJA))
        pola, waznosc = pr.DO_DOMU[typ]
        try:
            czyste = pr.sprawdz(tresc, pola)
        except pr.NieznanaWiadomosc:
            raise Odmowa("wersja", tu(STARSZA_WERSJA)) from None
        roznica = pr.teraz_ms() - czas
        if roznica < -pr.ROZNICA_ZEGAROW_MS:
            raise Odmowa("zegar", tu("Zegary obu komputerów się różnią. Ustaw na obu automatyczną datę i godzinę."))
        if roznica > waznosc:
            raise Odmowa("po_czasie", tu("Ta wiadomość przyszła za późno, więc nic się nie wykonało."))
        if self._dawno(w) and typ not in ("odlacz", "zatrzymaj"):
            raise Odmowa(
                "potwierdz",
                tu(
                    "Ten komputer nie łączył się od 30 dni. Potwierdź go jeszcze raz na komputerze w domu albo z telefonu: "
                    "Ustawienia → Urządzenia."
                ),
            )
        return czyste

    # --- parowanie: wiadomości od laptopa ----------------------------------------------------------
    def _paruj(self, p: _Parowanie, dane: str) -> None:
        try:
            tresc = tel.odszyfruj(p.kod.klucz(), p.kod.pokoj, p.kod.urz, pr.PARA_Z_LAPTOPA, dane)
        except (InvalidTag, ValueError):
            p.zle += 1
            if p.zle >= pr.MAX_ZLYCH_KODOW:
                self._parowanie = None
                log.warning("drugi komputer: %s złych kodów, kod przepadł", p.zle)
            return
        try:
            _mid, _czas, typ = pr.koperta(tresc)
            pola = pr.sprawdz(tresc, pr.PARUJACE.get(typ, {}))
            if typ == "para_nie":
                self._parowanie = None
            elif typ == "para_hej":
                if pola["protokol"] != pr.PROTOKOL:
                    self._wyslij_parowanie(p, pr.wiadomosc("para_nie", powod=tu(STARSZA_WERSJA)))
                elif not p.laptop or p.laptop == pr.nazwa(pola["nazwa"], "Laptop"):
                    p.laptop = pr.nazwa(pola["nazwa"], "Laptop")
                    skrot = pr.skrot(p.moja.publiczny, p.moja.losowa)
                    self._wyslij_parowanie(p, pr.wiadomosc("para_skrot", skrot=pr.b64(skrot), nazwa=self.nazwa))
            elif typ == "para_klucz" and p.laptop:
                publiczny, losowa = pr.z_b64(pola["publiczny"]), pr.z_b64(pola["losowa"])
                if p.uzgodnione is None:
                    # Tylko pierwszy klucz: po odkryciu naszego nikt nie dobierze już swojego do cyfr.
                    p.uzgodnione = pr.uzgodnij(
                        p.kod,
                        p.moja,
                        dom=(p.moja.publiczny, p.moja.losowa, self.nazwa),
                        laptop=(publiczny, losowa, p.laptop),
                    )
                    p.publiczny, p.losowa = publiczny, losowa
                if (p.publiczny, p.losowa) == (publiczny, losowa):
                    moj, liczba = pr.b64(p.moja.publiczny), pr.b64(p.moja.losowa)
                    self._wyslij_parowanie(p, pr.wiadomosc("para_odkrycie", publiczny=moj, losowa=liczba))
        except ValueError:
            log.warning("drugi komputer: niezrozumiała wiadomość przy parowaniu")

    def _wyslij_parowanie(self, p: _Parowanie, tresc: dict) -> None:
        dane = tel.szyfruj(p.kod.klucz(), p.kod.pokoj, p.kod.urz, pr.PARA_Z_DOMU, tresc)
        self._telefony.surowo(p.kod.urz, dane)

    # --- wysyłanie ---------------------------------------------------------------------------------
    def _wyslij(self, urz: str, tresc: dict, *, tylko_teraz: bool = False) -> None:
        with self._lock:
            w = self._pary.get(urz)
            klucz = skrytka.odkryj(urz, w["klucz"]) if w is not None else None
        if klucz is not None:
            dane = tel.szyfruj(klucz, self._telefony.pokoj(), urz, pr.Z_DOMU, tresc)
            self._telefony.surowo(urz, dane, tylko_teraz)

    def _odpowiedz(self, urz: str, na: str, dane: dict | None = None, blad: Odmowa | None = None) -> None:
        pola = {"kod": blad.kod, "blad": blad.tekst[:1000]} if blad is not None else {"dane": dane or {}}
        self._wyslij(urz, pr.wiadomosc("odpowiedz", na=na, ok=blad is None, **pola), tylko_teraz=True)

    def _powiedz_odlaczony(self, urz: str) -> None:
        with self._lock:
            w, teraz = self._odlaczone.get(urz), time.monotonic()
            if w is None or teraz - self._odlaczony_wyslany.get(urz, -tel.ODLACZONY_CO_S) < tel.ODLACZONY_CO_S:
                return
            self._odlaczony_wyslany[urz] = teraz
        tresc = pr.wiadomosc("odlaczony")
        dane = tel.szyfruj(pr.z_b64(w["klucz"]), self._telefony.pokoj(), urz, tel.KIERUNEK_ODLACZENIA, tresc)
        if not self._telefony.surowo(urz, dane):
            with self._lock:
                self._odlaczony_wyslany.pop(urz, None)

    # --- zlecenia ----------------------------------------------------------------------------------
    def _obsluz(self, urz: str, mid: str, typ: str, t: dict) -> None:
        try:
            self._odpowiedz(urz, mid, getattr(self, f"_na_{typ}")(urz, t))
        except Odmowa as e:
            self._odpowiedz(urz, mid, blad=e)
        except Exception:
            log.exception("drugi komputer: %s", typ)
            self._odpowiedz(
                urz, mid, blad=Odmowa("blad", tu("Na komputerze w domu coś poszło nie tak. Spróbuj jeszcze raz."))
            )

    def _jego(self, urz: str, numer: object) -> dict:
        z = self._zlecenia.get(str(numer))
        if z is None or z["urz"] != urz:
            raise Odmowa("nie_ma", tu("Na komputerze w domu nie ma takiego zadania."))
        return z

    def _na_stan(self, urz: str, t: dict) -> dict:
        wspolne = {"protokol": pr.PROTOKOL, "umie": list(pr.UMIE), "nazwa": self.nazwa}
        if t.get("numer"):
            self._jego(urz, t["numer"])
            self.po_kartach(t["numer"])  # karta mogła zostać kliknięta w domu albo w telefonie
            return wspolne | {"zlecenie": self.opis(t["numer"])}
        with self._lock:
            numery = [n for n, z in self._zlecenia.items() if z["urz"] == urz][-20:]
        return wspolne | {"zlecenia": [{"numer": n, "stan": self._zlecenia[n]["stan"]} for n in numery]}

    def _na_zlecenie(self, urz: str, t: dict) -> dict:
        numer, teraz = t["numer"], pr.teraz_ms()
        slowa, pliki = t["slowa"], t.get("pliki") or []
        if not pr.to_numer(numer) or not t["tekst"].strip():
            raise Odmowa("wersja", tu(STARSZA_WERSJA))
        if not all(isinstance(s, str) and len(s) <= pr.MAX_TEKST for s in slowa) or not all(
            isinstance(n, str) for n in pliki
        ):
            raise Odmowa("wersja", tu(STARSZA_WERSJA))
        with self._lock:
            if numer in self._zlecenia:
                self._jego(urz, numer)
                return {"zlecenie": self.opis(numer)}  # ta sama wiadomość drugi raz: nic nowego nie rusza
            if not teraz < t["wazne_do"] <= teraz + pr.MAX_WAZNOSC_ZLECENIA_MS + pr.ROZNICA_ZEGAROW_MS:
                raise Odmowa("po_czasie", tu("Minął termin tego zadania, więc nic się nie wykonało."))
            if t.get("ciag"):
                self._jego(urz, t["ciag"])
            if sum(z["stan"] in ZYWE for z in self._zlecenia.values()) >= MAX_CZEKAJACYCH:
                raise Odmowa("zajety", tu("Kamil w domu ma już pełną kolejkę zadań. Poczekaj, aż któreś skończy."))
            for n in pliki:
                w = self._wysylki.get((urz, numer, n))
                if w is None or len(w.tresc) != w.rozmiar:
                    raise Odmowa("brak_plikow", tu(f"Nie dotarł plik {n[:100]}. Wyślij zadanie jeszcze raz."))
            for n in pliki:
                try:
                    self._praca.zapisz_plik(numer, n, bytes(self._wysylki.pop((urz, numer, n)).tresc))
                except ValueError as e:
                    raise Odmowa("plik", str(e)) from None
            z = {
                "urz": urz,
                "laptop": self._pary[urz]["nazwa"],
                "stan": PYTANIE if self._pytaj else PRZYJETE,
                "opis": t["tekst"],
                "slowa": slowa,
                "ciag": t.get("ciag") or "",
                "pliki_wejscia": pliki,
                "wazne_do": t["wazne_do"],
                "przyjeto": teraz,
            }
            self._zlecenia[numer] = z
            self._na_dysku.zapisz(numer, z)
            self._posprzataj()
        if z["stan"] == PRZYJETE:
            self._do_pracy.submit(self._pracuj, numer)
        return {"zlecenie": self.opis(numer)}

    def zacznij(self, numer: str) -> bool:
        """„Zacznij” na tym komputerze, gdy właściciel chce potwierdzać każde zadanie z laptopa."""
        with self._lock:
            z = self._zlecenia.get(numer)
            if z is None or z["stan"] != PYTANIE:
                return False
            z["stan"] = PRZYJETE
        self._do_pracy.submit(self._pracuj, numer)
        return True

    def _historia(self, z: dict) -> str:
        czesci: list[str] = []
        while (z := self._zlecenia.get(z.get("ciag") or "")) is not None and len(czesci) < 6:
            karty = [
                f"Karta „{k['tytul']}”: {k.get('stan_opis') or k['stan']}"
                for i in z.get("karty") or []
                if (k := self._praca.karta(i)) is not None
            ]
            czesci.append(
                "\n".join([f"Zadanie: {z['opis'][:3000]}", "", f"Kamil: {(z.get('tekst') or '')[:6000]}", *karty])
            )
        return "\n\n".join(reversed(czesci))

    def _pracuj(self, numer: str) -> None:
        with self._lock:
            z = self._zlecenia.get(numer)
            if z is None or z["stan"] != PRZYJETE:
                return
            if pr.teraz_ms() > z["wazne_do"]:
                return self._koniec(numer, WYGASLO, tu("Minął termin tego zadania, zanim Kamil mógł je zacząć."))
            z["stan"] = TRWA
            s = self._sterowanie[numer] = Sterowanie()
            historia = self._historia(z)
            self._na_dysku.zapisz(numer, z)
        self._zdarzenie(numer)
        try:
            w = self._praca.wykonaj(numer, z, historia, s, lambda krok: self._krok(numer, krok))
        except Exception:
            log.exception("drugi komputer: zadanie %s", numer)
            w = Wynik(tu("Kamil w domu nie dokończył tego zadania. Spróbuj jeszcze raz."), ok=False)
        with self._lock:
            self._sterowanie.pop(numer, None)
            self._postep.pop(numer, None)
            z["zrobione"] = list(s.zrobione())[-30:]
            z["pliki"] = [str(p) for p in w.pliki][: pr.MAX_PLIKOW]
            z["karty"] = list(w.karty)[:MAX_KART]
            if s.czy_zatrzymane:
                stan, tekst = ZATRZYMANE, z.get("powod") or tu("Zatrzymane.")
                if w.tekst:
                    tekst = f"{tekst}\n\n{w.tekst}"
            else:
                stan, tekst = (GOTOWE if w.ok else BLAD), w.tekst
                if w.ok and self._czekaja(z):
                    stan = CZEKA
            self._koniec(numer, stan, tekst)
        if stan == CZEKA:
            self._pilnuj_kart(numer)
        elif stan == ZATRZYMANE:
            self._wycofaj_karty(numer, tu("Zadanie zostało zatrzymane."))

    def _koniec(self, numer: str, stan: str, tekst: str) -> None:
        z = self._zlecenia[numer]
        z["zaczete"] = z["stan"] not in (PRZYJETE, PYTANIE)
        z.update(stan=stan, tekst=tekst[:MAX_WYNIK], koniec=pr.teraz_ms())
        self._na_dysku.zapisz(numer, z)
        self._zdarzenie(numer)

    def _krok(self, numer: str, krok: str) -> None:
        teraz = time.monotonic()
        with self._lock:
            _stary, kiedy = self._postep.get(numer, ("", -POSTEP_CO_S))
            pokaz = teraz - kiedy >= POSTEP_CO_S
            self._postep[numer] = (str(krok)[:300], teraz if pokaz else kiedy)
        if pokaz:
            self._zdarzenie(numer)

    def _przeterminuj(self) -> None:
        """Zadanie, które czekało na „Zacznij” w domu dłużej niż jego termin, przepada."""
        with self._lock:
            for numer, z in list(self._zlecenia.items()):
                if z["stan"] == PYTANIE and pr.teraz_ms() > z["wazne_do"]:
                    self._koniec(numer, WYGASLO, tu("Minął termin tego zadania, zanim ktoś kliknął „Zacznij” w domu."))

    def _wersja(self) -> list:
        """Numer migawki, brany pod tą samą blokadą co jej treść. Wiadomości idą osobnymi wątkami i mogą się wyprzedzić,
        a po nim laptop pozna starszą. Po restarcie liczenie rusza od nowa, stąd znak uruchomienia."""
        self._kolejny += 1
        return [self._uruchomienie, self._kolejny]

    def _zdarzenie(self, numer: str) -> None:
        """Znak dla laptopa, że coś się zmieniło. Treść wyniku laptop pobiera sam, a po powrocie do sieci sam pyta o
        stan, więc zgubiony znak nic nie psuje."""
        with self._lock:
            z = self._zlecenia.get(numer)
            if z is None:
                return
            postep = self._postep.get(numer, ("", 0))[0]
            dane = {"numer": numer, "stan": z["stan"], "postep": postep, "wersja": self._wersja()}
            if z["stan"] == CZEKA:  # jedna z kilku kart rozstrzygnięta: stan ten sam, a laptop ma co odświeżyć
                dane["czekaja"] = self._czekaja(z)
            # W osobnym wątku: znak idzie spod blokady, a sieć potrafi stanąć na długo.
            self._szybkie.submit(self._wyslij, z["urz"], pr.wiadomosc("zdarzenie", dane=dane), tylko_teraz=True)

    def opis(self, numer: str) -> dict:
        """Zlecenie dla laptopa: bez ścieżek z tego komputera."""
        self._przeterminuj()
        with self._lock:
            z = dict(self._zlecenia[numer])
            postep, wersja = self._postep.get(numer, ("", 0))[0], self._wersja()
        pliki = [Path(p) for p in z.get("pliki") or []]
        gotowy = {
            "numer": numer,
            "stan": z["stan"],
            "tekst": z.get("tekst") or "",
            "postep": postep,
            "wersja": wersja,
            "wazne_do": z["wazne_do"],
            "zaczete": z.get("zaczete", True),
            "zrobione": z.get("zrobione") or [],
            "pliki": [
                {"nr": i, "nazwa": p.name, "rozmiar": p.stat().st_size} for i, p in enumerate(pliki) if p.is_file()
            ],
            "karty": [k for i in z.get("karty") or [] if (k := self._karta(i)) is not None],
        }
        # Przekaźnik ma limit wielkości wiadomości: najpierw krócej wynik, potem podglądy kart (karta mówi, że jest skrót).
        while not pr.zmiesci_sie(gotowy):
            najdluzsza = max(gotowy["karty"], key=lambda k: len(k["podglad"] or ""), default=None)
            if najdluzsza is None or len(gotowy["tekst"]) >= len(najdluzsza["podglad"] or ""):
                gotowy["tekst"] = gotowy["tekst"][: len(gotowy["tekst"]) // 2]
            else:
                najdluzsza["podglad"] = najdluzsza["podglad"][: len(najdluzsza["podglad"]) // 2]
                najdluzsza["skrocona"] = True
        return gotowy

    def zadania(self) -> list[dict]:
        """Dla okna i paska na tym komputerze: kto zlecił, co trwa. Treść prośby osobno (`tresc`)."""
        self._przeterminuj()
        with self._lock:
            return [
                {"numer": n, "laptop": z["laptop"], "stan": z["stan"], "przyjeto": z["przyjeto"]}
                for n, z in self._zlecenia.items()
            ]

    def tresc(self, numer: str) -> dict | None:
        with self._lock:
            z = self._zlecenia.get(numer)
            return {"slowa": z["slowa"], "opis": z["opis"], "tekst": z.get("tekst") or ""} if z is not None else None

    # --- zatrzymanie -------------------------------------------------------------------------------
    def zatrzymaj(self, numer: str | None = None) -> int:
        """„Zatrzymaj” na tym komputerze: jedno zadanie albo wszystkie z drugich komputerów."""
        with self._lock:
            numery = [n for n, z in self._zlecenia.items() if z["stan"] in ZYWE and numer in (None, n)]
        for n in numery:
            self._stop(n, tu("Zatrzymane w domu."))
        return len(numery)

    def _stop(self, numer: str, powod: str) -> None:
        with self._lock:
            z = self._zlecenia[numer]
            if z["stan"] in (PRZYJETE, PYTANIE):
                return self._koniec(numer, ZATRZYMANE, powod)
            s = self._sterowanie.get(numer)
            if z["stan"] == TRWA:
                z.setdefault("powod", powod)
        if s is not None:
            s.zatrzymaj()

    def _na_zatrzymaj(self, urz: str, t: dict) -> dict:
        self._jego(urz, t["numer"])
        self._stop(t["numer"], tu("Zatrzymane z drugiego komputera."))
        self._wycofaj_karty(t["numer"], tu("Zadanie zostało zatrzymane."))
        return {"zlecenie": self.opis(t["numer"])}

    # --- pliki -------------------------------------------------------------------------------------
    def _na_plik(self, urz: str, t: dict) -> dict:
        """Kawałek pliku z laptopa. Plik czeka w pamięci na swoje zlecenie; bez zlecenia znika i nie trafia na dysk."""
        numer, nazwa = t["numer"], t["nazwa"]
        try:
            czesc = pr.z_b64(t["dane"])
        except ValueError:
            raise Odmowa("wersja", tu(STARSZA_WERSJA)) from None
        if not pr.to_numer(numer) or not t["rozmiar"] or Path(nazwa).name != nazwa or nazwa in (".", ".."):
            raise Odmowa("plik", tu(f"Nie mogę przyjąć pliku {nazwa[:100]}."))
        with self._lock:
            teraz = time.monotonic()
            for k in [k for k, w in self._wysylki.items() if teraz - w.czas > WAZNOSC_WYSYLKI_S]:
                del self._wysylki[k]
            w = self._wysylki.get((urz, numer, nazwa))
            if t["od"] == 0:
                razem = sum(x.rozmiar for k, x in self._wysylki.items() if k != (urz, numer, nazwa))
                if razem + t["rozmiar"] > MAX_PLIKOW_RAZEM:
                    raise Odmowa("plik", tu("Za dużo plików naraz. Wyślij je w kilku zadaniach."))
                w = self._wysylki[(urz, numer, nazwa)] = _Wysylka(nazwa, t["rozmiar"], bytearray(), teraz)
            if w is None or w.rozmiar != t["rozmiar"] or t["od"] > len(w.tresc):
                raise Odmowa("od_poczatku", tu(f"Wysyłanie pliku {nazwa[:100]} trzeba zacząć od nowa."))
            if t["od"] == len(w.tresc):  # powtórzony kawałek już mamy
                if len(w.tresc) + len(czesc) > w.rozmiar:
                    raise Odmowa("plik", tu(f"Plik {nazwa[:100]} zmienił się w trakcie wysyłania."))
                w.tresc += czesc
            w.czas = teraz
            return {"mam": len(w.tresc)}

    def _na_pobierz(self, urz: str, t: dict) -> dict:
        """Kawałek pliku, który Kamil oddał jako wynik tego zadania. Innych plików laptop nie dosięgnie."""
        pliki = self._jego(urz, t["numer"]).get("pliki") or []
        if t["plik"] >= len(pliki) or not (p := Path(pliki[t["plik"]])).is_file():
            raise Odmowa("nie_ma", tu("Tego pliku nie ma już na komputerze w domu."))
        rozmiar = p.stat().st_size
        if rozmiar > pr.MAX_PLIK:
            raise Odmowa("za_duzy", tu(f"Plik {p.name} ma ponad 50 MB. Otwórz go na komputerze w domu."))
        with p.open("rb") as f:
            f.seek(t["od"])
            czesc = f.read(pr.KAWALEK)
        return {"nazwa": p.name, "rozmiar": rozmiar, "od": t["od"], "dane": pr.b64(czesc)}

    # --- karty zgody -------------------------------------------------------------------------------
    def _karta(self, nr: int) -> dict | None:
        k = self._praca.karta(nr)
        if k is None:
            return None
        pola = ("tytul", "co", "komu", "gdzie", "podglad", "stan", "stan_opis", "wynik", "plik")
        krotka = {p: v[:MAX_PODGLAD] if isinstance(v := k.get(p), str) else v for p in pola}
        return krotka | {
            "nr": nr,
            "grozna": self._praca.grozna(nr),
            "skrocona": len(str(k.get("podglad") or "")) > MAX_PODGLAD,
            "do": self._termin(nr),
        }

    def _termin(self, nr: int) -> int:
        for z in self._zlecenia.values():
            if nr in (z.get("karty") or []):
                return z["koniec"] + pr.WAZNOSC_DECYZJI_MS
        return 0

    def _pilnuj_kart(self, numer: str) -> None:
        """Karta z zadania drugiego komputera żyje 10 minut: potem znika na obu ekranach i nic się nie wykonuje."""
        z = self._zlecenia[numer]
        czas = max(0.0, (z["koniec"] + pr.WAZNOSC_DECYZJI_MS - pr.teraz_ms()) / 1000)

        def po_czasie() -> None:
            self._wycofaj_karty(numer, tu("Minęło 10 minut bez odpowiedzi."))

        t = threading.Timer(czas, po_czasie)
        t.daemon = True
        t.start()
        for nr in z.get("karty") or []:
            self._praca.przy_karcie(nr, lambda: self._po_karcie(numer))
        self.po_kartach(numer)  # człowiek mógł kliknąć, zanim zaczęliśmy słuchać

    def _czekaja(self, z: dict) -> list[int]:
        return [i for i in z.get("karty") or [] if (k := self._praca.karta(i)) and k["stan"] == "czeka"]

    def _po_karcie(self, numer: str) -> None:
        """Klik na karcie, gdziekolwiek: w oknie w domu, w telefonie albo na laptopie."""
        if not self.po_kartach(numer):
            self._zdarzenie(numer)

    def _wycofaj_karty(self, numer: str, powod: str) -> None:
        for nr in self._zlecenia[numer].get("karty") or []:
            if (k := self._praca.karta(nr)) is not None and k["stan"] == "czeka":
                self._praca.wycofaj(nr, powod)
        self.po_kartach(numer)

    def po_kartach(self, numer: str) -> bool:
        """Wszystkie karty zadania rozstrzygnięte, gdziekolwiek: zadanie przestaje czekać (wtedy True)."""
        with self._lock:
            z = self._zlecenia.get(numer)
            if z is None or z["stan"] != CZEKA or self._czekaja(z):
                return False
            z["stan"] = GOTOWE
            self._na_dysku.zapisz(numer, z)
        self._zdarzenie(numer)
        return True

    def _na_decyzja(self, urz: str, t: dict) -> dict:
        z = self._jego(urz, t["numer"])
        nr = t["karta"]
        if nr not in (z.get("karty") or []):
            raise Odmowa("nie_ma", tu("To zadanie nie ma takiej karty."))
        if pr.teraz_ms() > self._termin(nr):
            self._wycofaj_karty(t["numer"], tu("Minęło 10 minut bez odpowiedzi."))
            raise Odmowa("po_czasie", tu("Minęło 10 minut, więc karta zniknęła i nic się nie wykonało."))
        if t["tak"] and self._praca.grozna(nr) and not t["potwierdzone_systemem"]:
            raise Odmowa(
                "potwierdz_systemem",
                tu(
                    "To działanie wymaga Touch ID albo hasła komputera. Zatwierdź je na komputerze w domu albo w telefonie."
                ),
            )
        wynik = self._praca.rozstrzygnij(nr, t["tak"])
        self.po_kartach(t["numer"])
        return {"rozstrzygniecie": wynik, "karta": self._karta(nr)}
