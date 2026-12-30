"""Komputer, z którego człowiek zleca: łączy się z domem, wysyła zadania i odbiera wyniki.

Łączy się z przekaźnikiem tak jak telefon (rola „telefon”), więc przekaźnik się nie zmienia. Każde sparowane „w domu” ma
własne połączenie, które wraca samo.

Zlecenie leży na dysku od chwili wysłania. Dopóki dom go nie potwierdzi, idzie jeszcze raz pod tym samym numerem, a dom
ten sam numer wykonuje tylko raz. Zlecenie z plikami czeka, aż dom się odezwie: pliki idą kawałkami, każdy z potwierdzeniem."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidTag

from openkamil import nazwy_plikow
from openkamil import telefon as tel
from openkamil.czuwanie import Czuwanie, czekaj, przerwa_po
from openkamil.zdania_serwera import tu

from . import protokol as pr
from . import skrytka

log = logging.getLogger(__name__)

PLIK = "moje_komputery.json"
MAX_PAR = 5
CZAS_ODPOWIEDZI_S = 20.0
POWTORZ_PAROWANIE_S = 3.0
DOPYTAJ_CO_S = 20.0
PONOW_PO_S = 15.0
NIEZNANY_POKOJ = 4404
DO_POWTORZENIA = frozenset({"nie_slucha", "cisza", "od_poczatku", "brak_plikow", "zajety"})

WYSYLANE = "wysylane"  # dom jeszcze nie potwierdził
ZYWE = frozenset({WYSYLANE, "przyjete", "pytanie", "trwa"})


class Blad(Exception):
    """Zdanie dla człowieka (i Kamila) po tej stronie oraz krótki kod dla programu."""

    def __init__(self, kod: str, tekst: str):
        super().__init__(tekst)
        self.kod, self.tekst = kod, tekst


@dataclass
class _Para:
    """Parowanie w toku. Klucz pary zapisujemy dopiero po kliknięciu po obu stronach."""

    kod: pr.Kod
    do: float
    moja: pr.Strona = field(default_factory=pr.Strona)
    stan: str = "laczy"  # laczy -> cyfry -> czeka_na_dom -> gotowe | blad
    dom: str = ""
    skrot: bytes = b""
    uzgodnione: pr.Uzgodnione | None = None
    klikniete: bool = False
    dom_potwierdzil: bool = False
    blad: str = ""


class _Lacze:
    """Połączenie z pokojem jednego domu."""

    def __init__(
        self, adres: str, na_wiadomosc: Callable[[str], None], na_stan: Callable[[], None], polacz_ws, czuwanie
    ):
        self._adres, self._na_wiadomosc, self._na_stan = adres, na_wiadomosc, na_stan
        self._polacz_ws, self._czuwanie = polacz_ws, czuwanie or {}
        self._ws = None
        self._stop = threading.Event()
        self.dom_wlaczony = False
        self.nieznany_pokoj = False
        self._watek = threading.Thread(target=self._petla, daemon=True, name="drugi-komputer-lacze")
        self._watek.start()

    @property
    def polaczone(self) -> bool:
        return self._ws is not None

    def wyslij(self, dane: str) -> bool:
        ws = self._ws
        if ws is None:
            return False
        try:
            ws.send(json.dumps({"dane": dane}))
        except Exception:  # noqa: BLE001  (połączenie padło; pętla wróci, a zlecenie pójdzie jeszcze raz)
            return False
        return True

    def zamknij(self) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:  # noqa: BLE001  (i tak zamykamy)
                log.debug("drugi komputer: zamknięcie połączenia", exc_info=True)

    def _petla(self) -> None:
        connect = self._polacz_ws
        if connect is None:
            from websockets.sync.client import connect

        przerwa = 1.0
        while not self._stop.is_set():
            try:
                with connect(self._adres, open_timeout=15, ping_interval=None, max_size=512 * 1024) as ws:
                    self._ws, przerwa = ws, 1.0
                    with Czuwanie(ws, "drugi-komputer", **self._czuwanie) as czuwanie:
                        for w in ws:
                            with czuwanie.praca():
                                if isinstance(w, str) and w != "pong":
                                    self._odbierz(w)
            except Exception as e:  # noqa: BLE001  (sieć, uśpienie, przekaźnik niedostępny: próbujemy dalej)
                self.nieznany_pokoj = getattr(getattr(e, "rcvd", None), "code", None) == NIEZNANY_POKOJ
                log.info("drugi komputer: brak połączenia (%s)", type(e).__name__)
            finally:
                self._ws, self.dom_wlaczony = None, False
            self._na_stan()
            if czekaj(self._stop, przerwa):
                return
            przerwa = przerwa_po(przerwa)

    def _odbierz(self, surowa: str) -> None:
        try:
            m = json.loads(surowa)
        except ValueError:
            return
        if m.get("typ") == "stan":
            self.dom_wlaczony = m.get("komputer") == "online"
            self._na_stan()
        elif m.get("typ") == "wiadomosc" and isinstance(m.get("dane"), str):
            self.dom_wlaczony = True
            self._na_wiadomosc(m["dane"])


class Laptop:
    def __init__(self, katalog: Path, przekaznik: str, nazwa: str, *, polacz_ws=None, czuwanie: dict | None = None):
        self._katalog = Path(katalog)
        self._przekaznik = przekaznik.rstrip("/")
        self.nazwa = pr.nazwa(nazwa, "Laptop")
        self._polacz_ws, self._czuwanie = polacz_ws, czuwanie
        self._plik = skrytka.Plik(self._katalog / PLIK)
        self._pary: dict[str, dict] = self._plik.czytaj().get("pary") or {}
        self._na_dysku = skrytka.Zlecenia(self._katalog / skrytka.KATALOG / "wyslane")
        self._zlecenia = self._na_dysku.wczytaj()
        self._zmiana = threading.Condition(threading.RLock())
        self._lacza: dict[str, _Lacze] = {}
        self._para: _Para | None = None
        self._pytania: dict[str, dict | None] = {}
        self._wysylane: set[str] = set()
        self._jeszcze_raz: set[str] = set()
        self._wersje: dict[tuple[str, str], list] = {}  # ostatnia przyjęta migawka z domu: (numer, co)
        self.przy_kartach: Callable[[str], None] | None = None  # stan kart zadania mógł się zmienić
        self._robotnicy = ThreadPoolExecutor(max_workers=3, thread_name_prefix="drugi-komputer")
        self._posprzataj()

    # --- połączenia --------------------------------------------------------------------------------
    def start(self) -> None:
        """Łączy z każdym sparowanym domem. Bez pary nie ma żadnego połączenia."""
        with self._zmiana:
            for urz, w in self._pary.items():
                if skrytka.odkryj(urz, w["klucz"]) is not None:
                    self._polacz_z(w["pokoj"], urz)

    def _polacz_z(self, pokoj: str, urz: str) -> _Lacze:
        lacze = self._lacza.get(urz)
        if lacze is None:
            adres = f"{self._przekaznik}/{pokoj}?rola=telefon&urzadzenie={urz}"
            lacze = self._lacza[urz] = _Lacze(
                adres,
                lambda dane: self._odbierz(urz, dane),
                lambda: self._stan_lacza(urz),
                self._polacz_ws,
                self._czuwanie,
            )
        return lacze

    def zamknij(self) -> None:
        with self._zmiana:
            lacza, self._lacza = list(self._lacza.values()), {}
            self._para = None
        for x in lacza:
            x.zamknij()

    def _rozlacz(self, urz: str) -> None:
        with self._zmiana:
            lacze = self._lacza.pop(urz, None)
        if lacze is not None:
            lacze.zamknij()

    def _stan_lacza(self, urz: str) -> None:
        """Połączenie wróciło albo dom się włączył: niepotwierdzone zlecenia idą jeszcze raz, a o trwające pytamy."""
        with self._zmiana:
            lacze = self._lacza.get(urz)
            self._zmiana.notify_all()
            if lacze is None:
                return
            p = self._para
            if p is not None and p.kod.urz == urz and lacze.nieznany_pokoj and p.stan == "laczy":
                p.stan, p.blad = "blad", tu("Ten kod już nie działa. Zrób nowy na drugim komputerze.")
            if urz not in self._pary or not lacze.dom_wlaczony:
                return
            numery = [
                n for n, z in self._zlecenia.items() if z["urz"] == urz and z["stan"] in ZYWE | {"czeka_na_zgode"}
            ]
        for n in numery:
            self._robotnicy.submit(self._dopilnuj, n)

    # --- parowanie ---------------------------------------------------------------------------------
    def polacz(self, tekst_kodu: str) -> dict:
        try:
            kod = pr.odczytaj_kod(tekst_kodu)
        except pr.BladKodu as e:
            raise Blad("kod", tu(str(e))) from None
        with self._zmiana:
            if len(self._pary) >= MAX_PAR:
                raise Blad("za_duzo", tu(f"Najwyżej {MAX_PAR} komputerów. Odłącz któryś."))
            if kod.urz in self._pary:
                raise Blad("kod", tu("Ten kod został już użyty. Zrób nowy na drugim komputerze."))
            self._przerwij_parowanie()
            self._para = _Para(kod, time.monotonic() + pr.WAZNOSC_KODU_S)
            self._polacz_z(kod.pokoj, kod.urz)
        threading.Thread(target=self._pilnuj_parowania, args=(self._para,), daemon=True, name="parowanie").start()
        return self.parowanie()

    def parowanie(self) -> dict:
        with self._zmiana:
            p = self._para
            if p is None:
                return {"stan": "brak"}
            d = {"stan": p.stan, "dom": pr.nazwa(p.dom, tu("Drugi komputer"))}
            if p.stan == "cyfry" and p.uzgodnione is not None:
                d["cyfry"] = p.uzgodnione.cyfry
            if p.blad:
                d["blad"] = p.blad
            return d

    def potwierdz(self, cyfry: str, tak: bool) -> dict:
        """Klik „Cyfry są te same” albo „Są inne”. Bez niego para nie powstanie, choćby dom już kliknął."""
        with self._zmiana:
            p = self._para
            if p is None or p.uzgodnione is None or p.uzgodnione.cyfry != str(cyfry) or p.stan != "cyfry":
                return self.parowanie()
            if tak:
                p.klikniete, p.stan = True, "czeka_na_dom"
                if p.dom_potwierdzil:
                    self._zapisz_pare(p)
                return self.parowanie()
            self._wyslij_parowanie(p, pr.wiadomosc("para_nie", powod=""))
            if p.dom_potwierdzil:
                self._wyslij_kluczem(p.kod.pokoj, p.kod.urz, p.uzgodnione.klucz, pr.wiadomosc("odlacz"))
            p.stan, p.blad = "blad", tu("Cyfry były inne, więc komputery się nie połączyły. Zrób nowy kod.")
        self._rozlacz(p.kod.urz)
        return self.parowanie()

    def anuluj_parowanie(self) -> None:
        with self._zmiana:
            self._przerwij_parowanie()

    def _przerwij_parowanie(self) -> None:
        p, self._para = self._para, None
        if p is not None and p.kod.urz not in self._pary:
            if p.stan != "blad":
                self._wyslij_parowanie(p, pr.wiadomosc("para_nie", powod=""))
            self._rozlacz(p.kod.urz)

    def _pilnuj_parowania(self, p: _Para) -> None:
        """Powtarza swój krok, aż dom odpowie. Powtórzenie niczego nie zmienia: dom liczy tylko pierwszy klucz."""
        while True:
            with self._zmiana:
                if self._para is not p or p.stan in ("gotowe", "blad"):
                    return
                if time.monotonic() > p.do:
                    p.stan, p.blad = "blad", tu("Minęło 10 minut. Zrób nowy kod na drugim komputerze.")
                    break
                if p.stan == "laczy":
                    self._krok_parowania(p)
                self._zmiana.wait(POWTORZ_PAROWANIE_S)
        self._rozlacz(p.kod.urz)

    def _krok_parowania(self, p: _Para) -> None:
        if not p.skrot:
            self._wyslij_parowanie(p, pr.wiadomosc("para_hej", nazwa=self.nazwa))
        else:
            moj, liczba = pr.b64(p.moja.publiczny), pr.b64(p.moja.losowa)
            self._wyslij_parowanie(p, pr.wiadomosc("para_klucz", publiczny=moj, losowa=liczba))

    def _wyslij_parowanie(self, p: _Para, tresc: dict) -> None:
        lacze = self._lacza.get(p.kod.urz)
        if lacze is not None:
            lacze.wyslij(tel.szyfruj(p.kod.klucz(), p.kod.pokoj, p.kod.urz, pr.PARA_Z_LAPTOPA, tresc))

    def _paruj(self, p: _Para, dane: str) -> None:
        if p.uzgodnione is not None:
            try:
                tresc = tel.odszyfruj(p.uzgodnione.klucz, p.kod.pokoj, p.kod.urz, pr.Z_DOMU, dane)
            except (InvalidTag, ValueError):
                pass
            else:
                if tresc.get("typ") == "para_gotowe":
                    p.dom_potwierdzil = True
                    if p.klikniete:
                        self._zapisz_pare(p)
                return
        try:
            tresc = tel.odszyfruj(p.kod.klucz(), p.kod.pokoj, p.kod.urz, pr.PARA_Z_DOMU, dane)
            _mid, _czas, typ = pr.koperta(tresc)
            pola = pr.sprawdz(tresc, pr.PARUJACE_Z_DOMU.get(typ, {}))
            if typ == "para_nie":
                p.stan, p.blad = "blad", pola["powod"]
            elif typ == "para_skrot" and not p.skrot:
                if pola["protokol"] != pr.PROTOKOL:
                    p.stan, p.blad = "blad", tu("Na drugim komputerze jest inna wersja OpenKamil. Zaktualizuj ją tam.")
                    return
                p.skrot, p.dom = pr.z_b64(pola["skrot"]), pola["nazwa"]
                self._krok_parowania(p)
            elif typ == "para_odkrycie" and p.skrot and p.uzgodnione is None:
                publiczny, losowa = pr.z_b64(pola["publiczny"]), pr.z_b64(pola["losowa"])
                if pr.skrot(publiczny, losowa) != p.skrot:
                    p.stan = "blad"
                    p.blad = tu(
                        "Ktoś mógł podmienić połączenie, więc je przerwałem. Zrób nowy kod na drugim komputerze."
                    )
                    return
                p.uzgodnione = pr.uzgodnij(
                    p.kod,
                    p.moja,
                    dom=(publiczny, losowa, p.dom),
                    laptop=(p.moja.publiczny, p.moja.losowa, self.nazwa),
                )
                p.stan = "cyfry"
        except (InvalidTag, ValueError):
            log.warning("drugi komputer: niezrozumiała wiadomość przy parowaniu")

    def _zapisz_pare(self, p: _Para) -> None:
        assert p.uzgodnione is not None  # noqa: S101  (dla sprawdzania typów; stan „cyfry” to gwarantuje)
        self._pary[p.kod.urz] = {
            "pokoj": p.kod.pokoj,
            "klucz": skrytka.ukryj(p.kod.urz, p.uzgodnione.klucz),
            "nazwa": pr.nazwa(p.dom, tu("Drugi komputer")),
            "dodano": int(time.time()),
        }
        p.stan = "gotowe"
        self._zapisz()

    def _zapisz(self) -> None:
        self._plik.zapisz({"pary": self._pary})

    # --- lista i odłączanie ------------------------------------------------------------------------
    def lista(self) -> list[dict]:
        with self._zmiana:
            return [
                {
                    "id": urz,
                    "nazwa": w["nazwa"],
                    "dodano": w["dodano"],
                    "wlaczony": (x := self._lacza.get(urz)) is not None and x.dom_wlaczony,
                    "dziala": skrytka.odkryj(urz, w["klucz"]) is not None,
                }
                for urz, w in self._pary.items()
            ]

    def sa(self) -> bool:
        return bool(self._pary)

    def odlacz(self, urz: str) -> bool:
        with self._zmiana:
            if urz not in self._pary:
                return False
            self._wyslij(urz, pr.wiadomosc("odlacz"))
            self._zapomnij(urz)
        self._rozlacz(urz)
        return True

    def _zapomnij(self, urz: str) -> None:
        self._pary.pop(urz, None)
        self._zapisz()
        for numer, z in self._zlecenia.items():
            if z["urz"] == urz and z["stan"] in ZYWE | {"czeka_na_zgode"}:
                self._ustaw(numer, stan="przerwane", tekst=tu("Komputery zostały odłączone."), karty=[])
                self._daj_znac_o_kartach(numer)
        self._zmiana.notify_all()

    # --- wysyłanie i odbiór ------------------------------------------------------------------------
    def _wyslij(self, urz: str, tresc: dict) -> bool:
        w = self._pary.get(urz)
        klucz = skrytka.odkryj(urz, w["klucz"]) if w is not None else None
        return klucz is not None and self._wyslij_kluczem(w["pokoj"], urz, klucz, tresc)

    def _wyslij_kluczem(self, pokoj: str, urz: str, klucz: bytes, tresc: dict) -> bool:
        lacze = self._lacza.get(urz)
        return lacze is not None and lacze.wyslij(tel.szyfruj(klucz, pokoj, urz, pr.Z_LAPTOPA, tresc))

    def _odbierz(self, urz: str, dane: str) -> None:
        with self._zmiana:
            p = self._para
            if urz not in self._pary:
                if p is not None and p.kod.urz == urz:
                    self._paruj(p, dane)
                    self._zmiana.notify_all()
                return
            w = self._pary[urz]
            klucz = skrytka.odkryj(urz, w["klucz"])
        if klucz is None:
            return
        try:
            tresc = tel.odszyfruj(klucz, w["pokoj"], urz, pr.Z_DOMU, dane)
        except (InvalidTag, ValueError):
            self._moze_odlaczony(urz, w["pokoj"], klucz, dane)
            return
        try:
            _mid, _czas, typ = pr.koperta(tresc)
            pola = pr.sprawdz(tresc, pr.Z_DOMU_TYPY[typ])
        except (pr.NieznanaWiadomosc, KeyError):
            log.warning("drugi komputer: nieznana wiadomość z domu")
            return
        if typ == "odpowiedz":
            with self._zmiana:
                if pola["na"] in self._pytania:
                    self._pytania[pola["na"]] = pola
                    self._zmiana.notify_all()
        elif typ == "zdarzenie":
            self._zdarzenie(urz, pola["dane"])

    def _moze_odlaczony(self, urz: str, pokoj: str, klucz: bytes, dane: str) -> None:
        try:
            k = tel.klucz_odlaczenia(klucz, pokoj, urz)
            tresc = tel.odszyfruj(k, pokoj, urz, tel.KIERUNEK_ODLACZENIA, dane)
        except (InvalidTag, ValueError):
            return
        if tresc.get("typ") != "odlaczony":
            return
        with self._zmiana:
            self._zapomnij(urz)
        self._rozlacz(urz)

    def zapytaj(self, urz: str, typ: str, *, czas_s: float | None = None, **pola: object) -> dict:
        """Wysyła i czeka na odpowiedź domu. Blad, gdy dom odmówił albo nie odpowiada."""
        tresc = pr.wiadomosc(typ, **pola)
        with self._zmiana:
            w = self._pary.get(urz)
            if w is None:
                raise Blad("odlaczony", tu("Ten komputer nie jest już połączony."))
            lacze = self._lacza.get(urz)
            if lacze is None or not lacze.dom_wlaczony:
                raise self._nie_slucha(w["nazwa"])
            self._pytania[tresc["id"]] = None
            try:
                if not self._wyslij(urz, tresc):
                    raise self._nie_slucha(w["nazwa"])
                self._zmiana.wait_for(
                    lambda: self._pytania[tresc["id"]] is not None, timeout=czas_s or CZAS_ODPOWIEDZI_S
                )
                odp = self._pytania[tresc["id"]]
            finally:
                del self._pytania[tresc["id"]]
        if odp is None:  # wysłane, ale bez odpowiedzi: dom mógł to dostać i zrobić
            raise Blad("cisza", self._nie_slucha(w["nazwa"]).tekst)
        if not odp["ok"]:
            raise Blad(odp.get("kod") or "blad", odp.get("blad") or tu("Drugi komputer odmówił."))
        return odp.get("dane") or {}

    @staticmethod
    def _nie_slucha(nazwa: str) -> Blad:
        return Blad(
            "nie_slucha",
            tu(f"Komputer „{nazwa}” nie odpowiada: jest wyłączony, uśpiony, bez internetu albo bez OpenKamil."),
        )

    # --- zlecenia ----------------------------------------------------------------------------------
    def zlec(
        self,
        urz: str,
        tekst: str,
        slowa: list[str],
        *,
        pliki: list[Path] | None = None,
        ciag: str = "",
        wazne_ms: int = pr.WAZNOSC_ZLECENIA_MS,
        skad: dict | None = None,
    ) -> str:
        """Zapisuje i wysyła. Wraca od razu z numerem, także gdy dom śpi."""
        pliki = pliki or []
        nazwy = self._sprawdz_pliki(pliki)
        numer = pr.nowy_numer()
        z = {
            "urz": urz,
            "komputer": self._nazwa_pary(urz),
            "opis": tekst,
            "slowa": slowa,
            "ciag": ciag,
            "pliki_wejscia": nazwy,
            "wazne_do": pr.teraz_ms() + min(wazne_ms, pr.MAX_WAZNOSC_ZLECENIA_MS),
            "utworzono": pr.teraz_ms(),
            "stan": WYSYLANE,
            "skad": skad or {},
        }
        if len(tekst) > pr.MAX_TEKST or len(slowa) > pr.MAX_SLOW or not pr.zmiesci_sie(self._tresc_zlecenia(numer, z)):
            raise Blad("za_dlugie", tu("Opis zadania jest za długi. Dołącz długi tekst jako plik."))
        with self._zmiana:
            if urz not in self._pary:
                raise Blad("odlaczony", tu("Ten komputer nie jest już połączony."))
            if pliki:
                katalog = self._katalog_plikow(numer)
                katalog.mkdir(parents=True, exist_ok=True, mode=0o700)
                for p, n in zip(pliki, nazwy, strict=True):
                    shutil.copyfile(p, katalog / n)
            self._zlecenia[numer] = z
            self._na_dysku.zapisz(numer, z)
            self._posprzataj()
        self._robotnicy.submit(self._dopilnuj, numer)
        return numer

    @staticmethod
    def _sprawdz_pliki(pliki: list[Path]) -> list[str]:
        if len(pliki) > pr.MAX_PLIKOW:
            raise Blad("pliki", tu(f"Najwyżej {pr.MAX_PLIKOW} plików w jednym zadaniu. Spakuj je w jeden plik ZIP."))
        nazwy: list[str] = []
        zajete: set[str] = set()
        for p in pliki:
            if not p.is_file():
                raise Blad("pliki", tu(f"Nie ma pliku {p.name}."))
            if not 0 < p.stat().st_size <= pr.MAX_PLIK:
                raise Blad("pliki", tu(f"Plik {p.name} jest pusty albo ma ponad 50 MB."))
            n, i = p.name, 2
            while nazwy_plikow.klucz(n) in zajete:
                n, i = f"{p.stem} ({i}){p.suffix}", i + 1
            nazwy.append(n)
            zajete.add(nazwy_plikow.klucz(n))
        return nazwy

    def _katalog_plikow(self, numer: str) -> Path:
        return self._katalog / skrytka.KATALOG / "do-wyslania" / numer

    @staticmethod
    def _tresc_zlecenia(numer: str, z: dict) -> dict:
        pola: dict = {"numer": numer, "tekst": z["opis"], "slowa": z["slowa"], "wazne_do": z["wazne_do"]}
        if z["ciag"]:
            pola["ciag"] = z["ciag"]
        if z["pliki_wejscia"]:
            pola["pliki"] = z["pliki_wejscia"]
        return pr.wiadomosc("zlecenie", **pola)

    def _ustaw(self, numer: str, **pola: object) -> None:
        with self._zmiana:
            self._zlecenia[numer].update(pola)
            self._na_dysku.zapisz(numer, self._zlecenia[numer])
            self._zmiana.notify_all()

    def _dopilnuj(self, numer: str) -> None:
        """Jeden krok dla jednego zlecenia: dosłanie albo pytanie o stan. Drugi wątek z tym samym zleceniem odpada."""
        with self._zmiana:
            if numer in self._wysylane:
                self._jeszcze_raz.add(numer)  # znak przyszedł w trakcie pytania: odpowiedź mogła być sprzed zmiany
                return
            self._wysylane.add(numer)
            self._jeszcze_raz.discard(numer)
        try:
            self._krok(numer)
        except Blad as e:
            if e.kod in DO_POWTORZENIA:
                self._za_chwile(numer)
            else:
                with self._zmiana:
                    # Pytanie mogło przegrać z odłączeniem albo zatrzymaniem: tamten koniec zostaje, a to już nie błąd.
                    if self._zlecenia[numer]["stan"] in ZYWE | {"czeka_na_zgode"}:
                        self._ustaw(numer, stan="blad", kod=e.kod, tekst=e.tekst)
        except Exception:
            log.exception("drugi komputer: zlecenie %s", numer)
        finally:
            with self._zmiana:
                self._wysylane.discard(numer)
                ponow = numer in self._jeszcze_raz
                self._jeszcze_raz.discard(numer)
                self._zmiana.notify_all()
            if ponow and self._lacza:
                self._robotnicy.submit(self._dopilnuj, numer)

    def _za_chwile(self, numer: str) -> None:
        def jeszcze_raz() -> None:
            if (z := self._zlecenia.get(numer)) is not None and z["stan"] == WYSYLANE and self._lacza:
                self._dopilnuj(numer)

        t = threading.Timer(PONOW_PO_S, jeszcze_raz)
        t.daemon = True
        t.start()

    def _krok(self, numer: str) -> None:
        z = self._zlecenia[numer]
        if z["stan"] != WYSYLANE:
            self._przyjmij_opis(numer, self.zapytaj(z["urz"], "stan", numer=numer))
            return
        if pr.teraz_ms() > z["wazne_do"]:
            self._skasuj_pliki(numer)
            self._ustaw(
                numer, stan="wygaslo", tekst=tu("Drugi komputer nie odezwał się na czas, więc zadanie przepadło.")
            )
            return
        lacze = self._lacza.get(z["urz"])
        if lacze is None or not lacze.dom_wlaczony:
            # Dom śpi: zadanie bez plików poczeka w przekaźniku, także po zamknięciu laptopa. Z plikami poczeka tutaj.
            if (
                not z["pliki_wejscia"]
                and not z.get("w_kolejce")
                and self._wyslij(z["urz"], self._tresc_zlecenia(numer, z))
            ):
                self._ustaw(numer, w_kolejce=True)
            return
        for n in z["pliki_wejscia"]:
            self._wyslij_plik(z["urz"], numer, n)
        pola = {k: v for k, v in self._tresc_zlecenia(numer, z).items() if k not in ("id", "czas", "typ", "protokol")}
        odp = self.zapytaj(z["urz"], "zlecenie", **pola)
        self._skasuj_pliki(numer)
        self._przyjmij_opis(numer, odp)

    def _wyslij_plik(self, urz: str, numer: str, nazwa: str) -> None:
        p = self._katalog_plikow(numer) / nazwa
        rozmiar, od = p.stat().st_size, 0
        with p.open("rb") as f:
            while od < rozmiar:
                f.seek(od)
                dane = pr.b64(f.read(pr.KAWALEK))
                od = self.zapytaj(urz, "plik", numer=numer, nazwa=nazwa, rozmiar=rozmiar, od=od, dane=dane)["mam"]

    def _skasuj_pliki(self, numer: str) -> None:
        shutil.rmtree(self._katalog_plikow(numer), ignore_errors=True)

    def _nieaktualne(self, numer: str, co: str, wersja: object) -> bool:
        """Czy ta migawka jest starsza od już przyjętej. Bez numeru (starszy program w domu) przyjmujemy każdą."""
        match wersja, self._wersje.get((numer, co)):
            case [str(start), int(nr)], [ostatni_start, ostatni_nr] if start == ostatni_start and nr < ostatni_nr:
                return True
            case [str(), int()], _:
                self._wersje[numer, co] = wersja
        return False

    def _przyjmij_opis(self, numer: str, odp: dict) -> None:
        o = odp.get("zlecenie")
        if isinstance(o, dict) and o.get("numer") == numer:
            pola = ("stan", "tekst", "postep", "zaczete", "zrobione", "pliki", "karty")
            with self._zmiana:
                if self._zlecenia[numer]["urz"] not in self._pary:
                    return  # odpowiedź sprzed odłączenia: zadanie jest już przerwane i nikt go dalej nie dopilnuje
                if self._nieaktualne(numer, "opis", o.get("wersja")):
                    return
                # Znak z nowszym krokiem mógł wyprzedzić ten opis: reszta opisu jest potrzebna, krok już nie.
                stary_krok = self._nieaktualne(numer, "postep", o.get("wersja"))
                byly = self._zlecenia[numer].get("karty")
                self._ustaw(numer, **{k: o[k] for k in pola if k in o and not (k == "postep" and stary_krok)})
            if byly or o.get("karty"):
                self._daj_znac_o_kartach(numer)

    def _daj_znac_o_kartach(self, numer: str) -> None:
        f = self.przy_kartach
        if f is None:
            return

        def powiedz() -> None:
            try:
                f(numer)
            except Exception:
                log.exception("drugi komputer: karty zadania %s", numer)

        self._robotnicy.submit(powiedz)

    def _zdarzenie(self, urz: str, dane: dict) -> None:
        numer, stan = dane.get("numer"), dane.get("stan")
        with self._zmiana:
            z = self._zlecenia.get(numer) if isinstance(numer, str) else None
            if z is None or z["urz"] != urz or not isinstance(stan, str):
                return
            if not self._nieaktualne(numer, "postep", dane.get("wersja")):
                z["postep"] = str(dane.get("postep") or "")[:300]
            self._zmiana.notify_all()
            czekaja = [k["nr"] for k in z.get("karty") or [] if k["stan"] == "czeka"]
            if stan == z["stan"] and dane.get("czekaja", czekaja) == czekaja:
                return
        self._robotnicy.submit(self._dopilnuj, numer)

    def zadanie(self, numer: str) -> dict | None:
        with self._zmiana:
            z = self._zlecenia.get(numer)
            if z is None:
                return None
            # Po odłączeniu nie ma już pary, a człowiek dalej ma widzieć, który to był komputer.
            komputer = self._nazwa_pary(z["urz"]) if z["urz"] in self._pary else z.get("komputer")
            return {**z, "numer": numer, "komputer": komputer or tu("Drugi komputer")}

    def zadania(self) -> list[dict]:
        with self._zmiana:
            return sorted((self.zadanie(n) for n in self._zlecenia), key=lambda z: z["utworzono"], reverse=True)

    def zapamietaj(self, numer: str, **pola: object) -> None:
        """Dopisek tej strony przy zadaniu (np. kto już widział wynik). Dom o nim nie wie."""
        self._ustaw(numer, **pola)

    def odbierz_raz(self, numer: str) -> bool:
        """Wynik trafia do rozmowy sam tylko raz: True dostaje pierwszy, kto po niego przyszedł, także po restarcie."""
        with self._zmiana:
            z = self._zlecenia.get(numer)
            if z is None or z["stan"] in ZYWE or z.get("oddane"):
                return False
            self._ustaw(numer, oddane=True)
            return True

    def katalog_wyniku(self, numer: str) -> Path:
        """Miejsce na pliki z zadania po tej stronie. Znika razem z wpisem o zadaniu, po 7 dniach."""
        return self._katalog / skrytka.KATALOG / "wyniki" / numer

    def _nazwa_pary(self, urz: str) -> str:
        return (self._pary.get(urz) or {}).get("nazwa") or tu("Drugi komputer")

    def wlaczony(self, urz: str, czas_s: float = 0) -> bool:
        """Czy dom słucha. Tuż po starcie aplikacji połączenie dopiero wstaje, stąd krótkie czekanie."""

        def slucha() -> bool:
            return (x := self._lacza.get(urz)) is not None and x.dom_wlaczony

        with self._zmiana:
            return self._zmiana.wait_for(slucha, timeout=czas_s)

    def czekaj(
        self,
        numer: str,
        czas_s: float,
        *,
        stop: Callable[[], bool] = lambda: False,
        postep: Callable[[str], None] | None = None,
    ) -> dict:
        """Czeka, aż zadanie przestanie się toczyć (wynik, karta zgody albo koniec), najwyżej `czas_s`."""
        koniec, dopytaj, ostatni = time.monotonic() + czas_s, time.monotonic() + DOPYTAJ_CO_S, ""
        while True:
            with self._zmiana:
                z = self._zlecenia[numer]
                krok = z.get("postep") or ostatni  # pusty krok to brak wieści, nie nowy krok
                teraz = time.monotonic()
                if z["stan"] not in ZYWE or teraz >= koniec or stop():
                    return self.zadanie(numer) or {}
                if krok == ostatni:
                    self._zmiana.wait(min(1.0, koniec - teraz))
                    krok = ostatni
            if krok != ostatni:
                ostatni = krok
                if postep is not None:
                    postep(krok)
            if time.monotonic() >= dopytaj:  # znak od domu mógł zginąć
                dopytaj = time.monotonic() + DOPYTAJ_CO_S
                self._robotnicy.submit(self._dopilnuj, numer)

    def zatrzymaj(self, numer: str) -> dict:
        z = self._zlecenia[numer]
        if z["stan"] not in ZYWE | {"czeka_na_zgode"}:
            return self.zadanie(numer) or {}
        try:
            self._przyjmij_opis(numer, self.zapytaj(z["urz"], "zatrzymaj", numer=numer))
        except Blad as e:
            if z["stan"] == WYSYLANE:
                # Dom mógł go jeszcze nie dostać. Odwołanie idzie za nim w tej samej kolejce, a my już go nie dosyłamy.
                self._wyslij(z["urz"], pr.wiadomosc("zatrzymaj", numer=numer))
                self._skasuj_pliki(numer)
                self._ustaw(numer, stan="zatrzymane", tekst=tu("Zatrzymane, zanim drugi komputer zaczął."))
            elif e.kod in ("nie_slucha", "cisza"):
                self._wyslij(z["urz"], pr.wiadomosc("zatrzymaj", numer=numer))
                raise
            else:
                raise
        return self.zadanie(numer) or {}

    def zdecyduj(self, numer: str, karta: int, tak: bool, *, potwierdzone_systemem: bool = False) -> dict:
        """Klik człowieka na karcie. Nic tu nie czeka w kolejce: gdy dom nie słucha, odpowiedzi nie ma."""
        z = self._zlecenia[numer]
        odp = self.zapytaj(
            z["urz"],
            "decyzja",
            czas_s=90,
            numer=numer,
            karta=karta,
            tak=tak,
            potwierdzone_systemem=potwierdzone_systemem,
        )
        self._robotnicy.submit(self._dopilnuj, numer)
        return odp

    def pobierz(self, numer: str, nr: int, katalog: Path) -> Path:
        """Plik z wyniku zadania. Zapis pod nową nazwą, gdy taka już jest."""
        z = self._zlecenia[numer]
        czesci, od, nazwa = bytearray(), 0, ""
        while True:
            k = self.zapytaj(z["urz"], "pobierz", numer=numer, plik=nr, od=od)
            rozmiar, czesc = int(k["rozmiar"]), pr.z_b64(str(k["dane"]))
            nazwa = nazwa or Path(str(k["nazwa"]).replace("\\", "/")).name
            if (
                rozmiar > pr.MAX_PLIK
                or (not czesc and od < rozmiar)
                or k["od"] != od
                or len(czesci) + len(czesc) > rozmiar
            ):
                raise Blad("plik", tu("Plik zmienił się w trakcie pobierania. Spróbuj jeszcze raz."))
            czesci += czesc
            od += len(czesc)
            if od >= rozmiar:
                break
        if nazwa in ("", ".", ".."):
            nazwa = "plik"
        katalog.mkdir(parents=True, exist_ok=True)
        cel, i = katalog / nazwa, 2
        while cel.exists():
            cel, i = katalog / f"{Path(nazwa).stem} ({i}){Path(nazwa).suffix}", i + 1
        cel.write_bytes(czesci)
        return cel

    def _posprzataj(self) -> None:
        granica = pr.teraz_ms() - 7 * 24 * pr.GODZINA_MS
        for numer, z in list(self._zlecenia.items()):
            if z["utworzono"] < granica:
                del self._zlecenia[numer]
                for co in ("opis", "postep"):
                    self._wersje.pop((numer, co), None)
                self._na_dysku.usun(numer)
                self._skasuj_pliki(numer)
                shutil.rmtree(self.katalog_wyniku(numer), ignore_errors=True)
