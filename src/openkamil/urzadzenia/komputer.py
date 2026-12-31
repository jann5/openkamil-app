"""Łączenie urządzeń na tym komputerze: wpuszczanie, wstrzymanie, odłączanie i podpisane decyzje zaufanych urządzeń.

Kto ma dostęp, mówi tylko lista w `telefon.json`. Konto może najwyżej kogoś wstrzymać (ktoś „wylogował” urządzenie bez
podpisu), a usuwa dopiero okno na tym komputerze albo decyzja podpisana przez zaufane urządzenie. Awaria konta nie
zmienia nic.

Zaufane jest urządzenie, które wpuszczono kodem QR albo cyframi, i starszy telefon, którego klucz podpisu potwierdził
człowiek w oknie albo inne zaufane urządzenie. Starszy telefon bez tego działa jak dotąd, tylko o innych nie decyduje.

Jedno urządzenie ma jeden wpis. Połączone drugi raz poznajemy po jego kluczu podpisu albo po numerze na koncie, nigdy po
nazwie. Dawny wpis znika, a wstrzymane urządzenie po samym połączeniu dalej jest wstrzymane."""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path

from openkamil.czuwanie import czekaj

from . import okno, wpuszczanie
from . import protokol as p
from .konto import BladKonta, Konto
from .poczekalnia import Poczekalnia
from .sejf import Sejf, Zegar
from .zalozone import Zalozone

log = logging.getLogger(__name__)

STAN_CO_S = 60
WAZNOSC_DECYZJI_S = 10 * 60  # prosto z urządzenia
WAZNOSC_PRZEZ_KONTO_S = 60 * 24 * 3600  # odłączenie zlecone, gdy komputer był wyłączony
WSTRZYMANY_CO_S = 10
PRZYPOMNIENIE_CO_S = 10 * 60
DECYZJE = ("wpusc", "odrzuc", "wstrzymaj", "wznow", "odlacz", "klucz")
_NUMER = re.compile(r"^[0-9a-f]{32}$")
_ID_KONTA = re.compile(r"^[\w-]{1,80}$")

PROSBA_O_DOSTEP = {
    "pl": "Nowe urządzenie prosi o dostęp do Kamila",
    "en": "A new device is asking for access to Kamil",
}
PROSBA_O_POWROT = {
    "pl": "Wstrzymane urządzenie prosi o przywrócenie dostępu",
    "en": "A suspended device is asking to get access back",
}


def skrot_klucza(klucz: str) -> str:
    return p.skrot("openkamil-podpis", klucz).hex()


class Komputer:
    def __init__(
        self,
        telefony,
        *,
        konto: Konto,
        nazwa: Callable[[], str] = lambda: "",
        sejf: Sejf | None = None,
        zegar: Callable[[], float] | None = None,
        polacz_ws=None,
        katalog: Path | None = None,
    ):
        self.telefony, self.konto, self._nazwa = telefony, konto, nazwa
        self.sejf = sejf or Sejf(katalog or telefony.katalog)
        self.zegar = zegar or Zegar()
        self._lock = threading.RLock()  # zawsze przed zamkiem telefonów, nigdy odwrotnie
        self._zmiana = threading.Lock()  # usunięcie konta i zmiana maila po kolei, także przy dwóch kliknięciach naraz
        self._wpust = ""
        self._logowanie: dict | None = None
        self._ostatnio: dict[tuple[str, str], float] = {}
        self._prosza: set[str] = set()  # wstrzymane urządzenia, które poprosiły o powrót
        self._stop = threading.Event()
        self._watek: threading.Thread | None = None
        self.zalozone = Zalozone(self)
        self._czeka: dict | None = None  # zmiana, na którą czeka konto; każde okno ma ją pokazać
        self.kody = wpuszczanie.Kody(self.sejf, self.zegar, self._dodaj)
        self.prosby = wpuszczanie.Prosby(
            self.sejf, self.zegar, self._dodaj, self._sprawdz_prosbe, self._do_prosby, self._prosba_czeka
        )
        self._polacz_ws = polacz_ws
        self._pokoj_kodu = self._poczekalnia("kod", self._od_kodu, self.kody.zyje)
        self._pokoj_prosb = self._poczekalnia("prosby", self.prosby.przyjmij, self._na_koncie)

    def _poczekalnia(self, ktora: str, odbierz, potrzebna) -> Poczekalnia:
        pokoj = self.sejf.dane["pokoje"][ktora]
        return Poczekalnia(ktora, self.telefony.przekaznik, pokoj, odbierz, potrzebna, self._polacz_ws)

    def _nowy_adres_prosb(self) -> None:
        """Po „To nie ja” i po zejściu z konta: kto poznał stary adres, nie zapcha już tej drogi. Nowy zna tylko konto."""
        with self._lock:
            stary = self._pokoj_prosb
            self.prosby.przerwij()  # odpowiedź idzie jeszcze starym pokojem
            self.sejf.nowy_pokoj_prosb()
            self._pokoj_prosb = self._poczekalnia("prosby", self.prosby.przyjmij, self._na_koncie)
        stary.zamknij()

    # --- życie ----------------------------------------------------------------------------------
    def start(self) -> None:
        self.zalozone.start()
        with self._lock:
            if not self.sejf.dane["konto"] or (self._watek and self._watek.is_alive()):
                return
            self._stop.clear()
            self._watek = threading.Thread(target=self._pilnuj, daemon=True, name="urzadzenia-konto")
            self._watek.start()
        self._pokoj_prosb.start()

    def zamknij(self) -> None:
        self.zalozone.zamknij()
        self._stop.set()
        self._pokoj_kodu.zamknij()
        self._pokoj_prosb.zamknij()

    def _na_koncie(self) -> bool:
        k = self.sejf.dane["konto"]
        return bool(k and not k.get("wylogowany"))

    def _pilnuj(self) -> None:
        while self.sejf.dane["konto"]:
            try:
                self.sprawdz_konto()
            except BladKonta as e:
                log.info("urządzenia: konto nie odpowiedziało (%s)", e.kod)
            except Exception:  # noqa: BLE001  (następna próba za minutę)
                log.exception("urządzenia: sprawdzenie konta")
            if czekaj(self._stop, STAN_CO_S):
                return

    def _co_najwyzej(self, urz: str, co: str, sekundy: float) -> bool:
        teraz = self.zegar()
        with self._lock:
            if teraz - self._ostatnio.get((urz, co), -sekundy) < sekundy:
                return False
            self._ostatnio[(urz, co)] = teraz
            return True

    # --- wpuszczanie ----------------------------------------------------------------------------
    def kod(self) -> dict:
        """Nowy kod QR; poprzedni od razu przestaje działać. Otwiera też zapas na prośbę z cyframi."""
        self.telefony.zrob_miejsce()
        fragment = self.kody.nowy()
        self.prosby.otworz_okno()
        self._pokoj_kodu.start()
        self._wpust = ""
        if self._na_koncie():
            threading.Thread(target=self._przygotuj_wpust, daemon=True, name="urzadzenia-wpust").start()
        return {"adres": f"{self.telefony.strona}#{fragment}", "wazny_s": wpuszczanie.KOD_WAZNY_S}

    def _przygotuj_wpust(self) -> None:
        """Jednorazowe wejście na konto dla urządzenia z kodu. Bez niego urządzenie też się połączy, tylko bez konta."""
        try:
            self._wpust = str(self._konto("POST", "wpust", {}).get("wpust", ""))
        except BladKonta as e:
            log.info("urządzenia: kod bez wejścia na konto (%s)", e.kod)

    def _od_kodu(self, urz: str, dane: str) -> None:
        self._pokoj_kodu.wyslij(urz, self.kody.przyjmij(dane))

    def _do_prosby(self, urz: str, dane: str) -> None:
        self._pokoj_prosb.wyslij(urz, dane)

    def _dodaj(self, gosc: p.Gosc, konto: dict | None) -> dict:
        """Jeden wpis na urządzenie: to, które wraca, dostaje nowy klucz, a jego dawny wpis znika razem ze starym.

        Kod QR działa dla każdego, kto go zeskanuje, więc wstrzymanemu nie oddaje dostępu: nowy wpis też jest wstrzymany i
        prosi o powrót. Cyfry wpisuje człowiek przy konkretnym urządzeniu, więc są zgodą także na powrót."""
        from openkamil.telefon import MAX_URZADZEN  # telefon.py sam sięga do tego pakietu

        podpis = p.b64(gosc.podpis)
        pola: dict = {"podpis": podpis, "uprawnione": True, "odebrac": True}
        with self._lock:
            if konto is not None:
                pola.update(konto_id=str(konto["id"]), z_konta=True)
            z_dostepem, bez_dostepu = (
                {
                    u: w
                    for u, w in self.telefony.wpisy(wstrzymane=wstrzymane).items()
                    if podpis in _podpisy(w) or (konto is not None and w.get("konto_id") == str(konto["id"]))
                }
                for wstrzymane in (False, True)
            )
            if z_dostepem and len(self.telefony.wpisy()) - len(z_dostepem) >= MAX_URZADZEN:
                raise wpuszczanie.Pelno  # po przywracaniu bywa ich więcej, niż wolno dodać
            for u in z_dostepem:  # przed dodaniem, bo na pełnej liście to jego miejsce
                self.odlacz(u)
            try:
                nazwa = p.czysta_nazwa((konto or {}).get("nazwa")) or p.czysta_nazwa(gosc.nazwa)
                w = self.telefony.dodaj(nazwa, **pola)
            except ValueError:
                raise wpuszczanie.Pelno from None
            wstrzymany = konto is None and bool(bez_dostepu) and not z_dostepem
            if wstrzymany:
                self._zostaw_wstrzymany(w["urz"], list(bez_dostepu.values())[-1])
            for u in bez_dostepu:
                self.odlacz(u)
            if konto is not None:
                self._obsluzone(konto)  # dawne odłączenie na koncie nowego wpisu nie dotyczy
            if not wstrzymany:
                self.telefony.powiadom_o_nowym(w["urz"])
        wynik = {**w, "komputer": self.sejf.komputer, "nazwa": self._nazwa()}
        if konto is None:
            if self._wpust and not wstrzymany:
                wynik["wpust"] = self._wpust
            self._wpust = ""
        return wynik

    def _zostaw_wstrzymany(self, urz: str, dawny: dict) -> None:
        """`urz` to urządzenie, któremu wstrzymano dostęp (`dawny`): o powrót prosi człowieka przy tym komputerze."""
        w = self.telefony.wpis(urz) or {}
        self.wstrzymaj(urz)
        zostaje = {k: w.get(k) or dawny.get(k) for k in ("konto_id", "z_konta", "ostatnio")}
        # Bez `odebrac`, bo po przywróceniu wpis zniknąłby jako nieodebrany na czas.
        self.telefony.ustaw(urz, odebrac=None, **zostaje)
        self.od_wstrzymanego(urz, {"typ": "popros"})

    def _sprawdz_prosbe(self, nr: str) -> dict | None:
        try:
            d = self._konto("POST", "prosba/sprawdz", {"nr": nr})
        except BladKonta as e:
            log.info("urządzenia: prośba bez potwierdzenia konta (%s)", e.kod)
            return None
        return d if isinstance(d.get("id"), str) and _ID_KONTA.match(d["id"]) else None

    def _prosba_czeka(self, pr: wpuszczanie.Prosba) -> None:
        self._powiadom(pr.nr[:16], PROSBA_O_DOSTEP)

    def _powiadom(self, kogo_nie: str, teksty: dict[str, str]) -> None:
        zaufane = [u for u, w in self.telefony.wpisy().items() if w.get("uprawnione")]
        self.telefony.powiadom_o_nowym(kogo_nie, teksty, zaufane)

    def wpusc(self, nr: str, cyfry: str) -> dict:
        with self._lock:
            return self.prosby.wpusc(nr, cyfry)

    def to_nie_ja(self, nr: str) -> dict:
        """Kończy prośbę i sesję tamtego urządzenia na koncie. Zaufanych urządzeń nie rusza."""
        if not self.prosby.odrzuc(nr):
            return {"ok": False, "kod": "nie_czeka"}
        wylogowane = True
        try:
            self._konto("POST", "prosba/to-nie-ja", {"nr": nr})
        except BladKonta as e:
            log.info("urządzenia: nie zakończono sesji obcego urządzenia (%s)", e.kod)
            wylogowane = False
        self._nowy_adres_prosb()  # dopiero teraz, żeby tamto urządzenie nie zdążyło odczytać go z konta
        self._podaj_adres()
        self._pokoj_prosb.start()
        return {"ok": True, "wylogowane": wylogowane}

    # --- wstrzymanie, powrót, odłączenie, zaufanie: z okna i z podpisanych decyzji -----------------------
    def wstrzymaj(self, urz: str) -> bool:
        self.telefony.powiedz_wstrzymanemu(urz, {})
        return self.telefony.wstrzymaj(urz)

    def wznow(self, urz: str) -> bool:
        self._prosza.discard(urz)
        if not self.telefony.wznow(urz):
            return False
        self.telefony.powiedz_wstrzymanemu(
            urz, {"koniec": True}
        )  # otwarty telefon wraca od razu, nie po kilku minutach
        return True

    def odlacz(self, urz: str) -> bool:
        self._prosza.discard(urz)
        return self.telefony.odlacz(urz)

    def odlacz_na_dobre(self, urz: str) -> bool:
        """„Odłącz” w oknie: tu od razu, a potem także na koncie, żeby urządzenie nie zostało na nim zalogowane."""
        w = self.telefony.wpis(urz) or self.telefony.wpisy(wstrzymane=True).get(urz) or {}
        id_konta = w.get("konto_id")
        if not self.odlacz(urz):
            return False
        if id_konta and self._na_koncie():
            try:
                self.odlacz_na_koncie(id_konta)
                self._konto("POST", "usuniete", {"id": id_konta})
            except BladKonta as e:
                log.info("urządzenia: konto nie odłączyło urządzenia (%s)", e.kod)
        return True

    def zaufaj(self, urz: str, skrot: str) -> bool:
        """Od teraz ten telefon może wpuszczać i odłączać inne. `skrot` to klucz, który człowiek widział na liście."""
        with self._lock:
            w = self.telefony.wpis(urz)
            czeka = (w or {}).get("podpis_czeka")
            if not czeka or skrot_klucza(czeka) != skrot:
                return False
            return self.telefony.ustaw(urz, podpis=czeka, podpis_czeka=None, uprawnione=True)

    def lista(self) -> list[dict]:
        out = []
        for wstrzymane in (False, True):
            for u, w in self.telefony.wpisy(wstrzymane=wstrzymane).items():
                czeka = w.get("podpis_czeka")
                out.append(
                    {
                        "id": u,
                        "nazwa": w["nazwa"],
                        "dodano": w["dodano"],
                        "ostatnio": w.get("ostatnio"),
                        "zaufane": bool(w.get("uprawnione")),
                        "wstrzymane": wstrzymane,
                        "prosi": wstrzymane and u in self._prosza,
                        "konto": w.get("konto_id"),
                        "klucz_czeka": skrot_klucza(czeka) if czeka else None,
                    }
                )
        return out

    # --- od połączonych urządzeń ------------------------------------------------------------------
    def od_telefonu(self, urz: str, t: dict) -> dict:
        co = t.get("co")
        w = self.telefony.wpis(urz) or {}
        if co == "lista":
            odp = {"ok": True, "komputer": self.sejf.komputer, "ten": urz, "zaufane": bool(w.get("uprawnione"))}
            if w.get("uprawnione"):
                odp |= {"urzadzenia": self.lista(), "prosby": self.prosby.lista()}
            return odp
        if co == "klucz":
            return self._nowy_podpis(urz, w, t.get("klucz"))
        if co == "konto":
            return self._zglasza_konto(urz, w, t.get("konto"))
        if co == "decyzja":
            return self.decyzja(urz, t.get("decyzja"))
        return {"kod": "nieznane"}

    def _nowy_podpis(self, urz: str, w: dict, klucz: object) -> dict:
        try:
            p.z_publicznego(p.z_b64(klucz, p.DL_KLUCZA))
        except p.Zle:
            return {"kod": "klucz"}
        with self._lock:
            dawne = self._inne_wpisy(urz, lambda x: klucz in _podpisy(x))
            if self._omija_wstrzymanie(urz, dawne):
                self.telefony.ustaw(urz, podpis_czeka=None if w.get("podpis") == klucz else klucz)
                return {"kod": "wstrzymany"}
            for u in dawne:
                self.odlacz(u)
        if w.get("uprawnione") and w.get("podpis") == klucz:
            return {"ok": True, "zaufane": True}
        self.telefony.ustaw(urz, podpis_czeka=klucz)
        return {"ok": True, "zaufane": False}

    def _zglasza_konto(self, urz: str, w: dict, id_konta: object) -> dict:
        """Który wpis na koncie to ten telefon. Raz podany się nie zmienia: skradziony telefon nie ucieknie tak przed
        „Odłącz” na koncie."""
        if not isinstance(id_konta, str) or not _ID_KONTA.match(id_konta):
            return {"kod": "konto"}
        if w.get("konto_id") == id_konta:
            return {"ok": True}
        if w.get("konto_id"):
            return {"kod": "inne_konto"}
        try:
            odlaczone = self._konto("GET", "stan").get("odlaczone") or []
        except BladKonta:
            return {"kod": "siec"}
        with self._lock:
            inne = self._inne_wpisy(urz, lambda x: x.get("konto_id") == id_konta)
            if self._omija_wstrzymanie(urz, inne):
                return {"kod": "wstrzymany"}
            if inne:
                return {"kod": "zajete"}
            for x in odlaczone:  # odłączenie sprzed połączenia tego telefonu już go nie dotyczy
                if isinstance(x, dict) and x.get("id") == id_konta:
                    self._obsluzone({"id": id_konta, "odlaczone": x.get("kiedy"), "podpis": x.get("podpis")})
            self.telefony.ustaw(urz, konto_id=id_konta)
        return {"ok": True}

    def _inne_wpisy(self, urz: str, czyj: Callable[[dict], bool]) -> dict[str, dict]:
        wszystkie = {**self.telefony.wpisy(), **self.telefony.wpisy(wstrzymane=True)}
        return {u: x for u, x in wszystkie.items() if u != urz and czyj(x)}

    def _omija_wstrzymanie(self, urz: str, dawne: dict[str, dict]) -> bool:
        """Połączyło się kodem albo linkiem, a dopiero teraz widać, że to urządzenie, któremu wstrzymano dostęp. Wraca na
        listę jako wstrzymane. Konto, które kłamie, też najwyżej kogoś tak wstrzyma: usuwane wpisy nie miały dostępu."""
        w = self.telefony.wpis(urz)
        if w is None or w.get("z_konta") or not dawne or not all(x.get("wstrzymano") for x in dawne.values()):
            return False
        if not any(w["dodano"] > x["wstrzymano"] for x in dawne.values()):
            return False  # człowiek wstrzymał tylko dawny wpis, gdy ten już działał
        self._zostaw_wstrzymany(urz, list(dawne.values())[-1])
        for u in dawne:
            self.odlacz(u)
        return True

    def od_wstrzymanego(self, urz: str, t: dict) -> dict | None:
        """Wstrzymany telefon może tylko poprosić o powrót. None: niedawno już to usłyszał."""
        if t.get("typ") == "popros":
            if self._co_najwyzej(urz, "popros", PRZYPOMNIENIE_CO_S):
                self._prosza.add(urz)
                self._powiadom(urz, PROSBA_O_POWROT)
            return {"poproszono": True}
        return {} if self._co_najwyzej(urz, "wstrzymany", WSTRZYMANY_CO_S) else None

    def _podpisana(self, tekst: object, waznosc_s: float) -> tuple[dict, str] | None:
        """Decyzja z ważnym podpisem zaufanego, niewstrzymanego urządzenia, dla tego komputera i na czas. Bez zużycia numeru."""
        try:
            d, tresc, podpis = p.przeczytaj_decyzje(tekst)
            w = self.telefony.wpis(d.get("kto")) if isinstance(d.get("kto"), str) else None
            klucz = p.z_b64((w or {}).get("podpis"), p.DL_KLUCZA) if (w or {}).get("uprawnione") else None
        except p.Zle:
            return None
        czas, numer = d.get("czas"), d.get("numer")
        if (
            klucz is None
            or d.get("co") not in DECYZJE
            or d.get("komputer") != self.sejf.komputer
            or not isinstance(d.get("kogo"), str)
            or not isinstance(numer, str)
            or not _NUMER.match(numer)
            or type(czas) is not int
            or not -WAZNOSC_DECYZJI_S * 1000 <= time.time() * 1000 - czas <= waznosc_s * 1000
            or not p.podpis_pasuje(klucz, tresc, podpis)
        ):
            return None
        return d, numer

    def decyzja(self, od: str, tekst: object) -> dict:
        """Decyzja prosto z urządzenia, jego szyfrowanym kanałem."""
        with self._lock:
            if (x := self._podpisana(tekst, WAZNOSC_DECYZJI_S)) is None or x[0]["kto"] != od:
                return {"kod": "podpis"}
            d, numer = x
            if not self.sejf.zuzyj(numer, d["czas"]):
                return {"kod": "powtorka"}
            co, kogo = d["co"], d["kogo"]
            if co == "wpusc":
                cyfry = d.get("cyfry")
                return self.prosby.wpusc(kogo, cyfry) if isinstance(cyfry, str) else {"kod": "zle_cyfry"}
            if co != "odrzuc":
                ok = {
                    "wstrzymaj": self.wstrzymaj,
                    "wznow": self.wznow,
                    "odlacz": self.odlacz,
                    "klucz": lambda u: self.zaufaj(u, str(d.get("klucz", ""))),
                }[co](kogo)
                return {"ok": True} if ok else {"ok": False, "kod": "nie_ma"}
        return self.to_nie_ja(kogo)  # pyta konto, więc bez zamka

    # --- konto ------------------------------------------------------------------------------------
    def _do_usuniecia(self) -> dict | None:
        """Konto tego komputera, a po zejściu z niego to ostatnie, które sam założył: usunąć je może dalej."""
        k = self.sejf.dane["konto"]
        if k and (self._na_koncie() or self.zalozone.tutaj(k) is not False):
            return k
        return next((s for s in reversed(self._slady()) if self.zalozone.tutaj(s)), k)

    def _slady(self) -> list[dict]:
        """Konta, z których ten komputer zszedł, a które sam założył albo mógł założyć. Ostatnie na końcu."""
        slady = self.sejf.dane.get("zszedl")
        return slady if isinstance(slady, list) else []

    def _wpis(self, id_: object = None, mail: object = None) -> dict | None:
        """Konto albo ślad po nim: po numerze, który ten komputer ma na tym koncie, albo po mailu."""
        wpisy = [*([self.sejf.dane["konto"]] if self.sejf.dane["konto"] else []), *reversed(self._slady())]
        return next((w for w in wpisy if (w["id"] == id_ if id_ else w["mail"] == mail)), None)

    def _slady_z(self, konto: dict | None) -> list[dict]:
        """Ślady razem z kontem, z którego ten komputer właśnie schodzi. Po cudzym nic nie zostaje."""
        slady = self._slady()
        if not konto or self.sejf.dane.get("zalozyl") is False or self.zalozone.tutaj(konto) is False:
            return slady
        return [*(s for s in slady if s["id"] != konto["id"]), {x: konto[x] for x in ("sesja", "id", "mail")}]

    def _konto(
        self, metoda: str, sciezka: str, cialo: dict | None = None, jezyk: str = "pl", k: dict | None = None
    ) -> dict:
        if not (k := k or self.sejf.dane["konto"]):
            raise BladKonta(401, "zaloguj")
        return self.konto.zapytaj(metoda, sciezka, cialo, sesja=k["sesja"], jezyk=jezyk)

    def lista_konta(self) -> dict:
        d = self._konto("GET", "moje")
        if self._widzi(d):  # po znaku życia prośba czeka już na człowieka tutaj, a nie na datę
            d = self._konto("GET", "moje")
            self._widzi(d)
        return d

    def _widzi(self, d: dict) -> bool:
        """Co konto mówi o sobie. True: ten komputer dał mu właśnie znak i odpowiedź jest już nieaktualna."""
        self._zapamietaj_mail(d.get("mail"))
        z = d.get("zmiana")
        self._czeka = z if isinstance(z, dict) and z.get("co") in ("usun", "mail") else None
        return self.zalozone.zauwaz(z, d.get("mail"))

    def _konto_zyje(self) -> bool:
        try:
            self._konto("GET", "stan")
        except BladKonta as e:
            if e.kod == "zaloguj":
                return False
            raise
        return True

    def _zapamietaj_mail(self, mail: object) -> None:
        """Mail konta mógł się zmienić na innym komputerze."""
        with self._lock:
            k = self.sejf.dane["konto"]
            if k and isinstance(mail, str) and mail and mail != k["mail"]:
                self.sejf.ustaw(konto={**k, "mail": mail}, mail=mail)

    def odlacz_na_koncie(self, id_konta: str) -> None:
        self._konto("POST", f"urzadzenia/{id_konta}/odlacz", {})

    def wyloguj_wszedzie(self) -> None:
        """Kończy wszystkie sesje, także tego komputera. Urządzenia z konta od razu czekają na potwierdzenie w oknie."""
        self._konto("POST", "wyloguj-wszedzie", {})
        try:
            self.sprawdz_konto()
        except BladKonta as e:  # wylogowano, a kogo wstrzymać, komputer dowie się przy następnym sprawdzeniu
            log.info("urządzenia: konto nie podało listy odłączonych (%s)", e.kod)

    def sprawdz_konto(self) -> None:
        """Kogo odłączono na koncie. Najpierw ważne podpisy, bo ich autor mógł zostać zaraz potem wylogowany."""
        try:
            s = self._konto("GET", "stan")
        except BladKonta as e:
            if e.status != 401:
                raise
            if e.kod == "zaloguj" and (self.sejf.dane["konto"] or {}).get("usuwane"):
                self._po_usunieciu()  # odpowiedź na usunięcie zginęła po drodze, ale konta już nie ma
                return
            # Klucz sesji wygasł: nikogo to nie odłącza, człowiek zaloguje się jeszcze raz.
            s = {"zalogowane": False, "odlaczony": e.odlaczony}
        else:
            self._widzi(s)
            if self._zmiana.acquire(blocking=False):  # konto dalej jest, więc przerwane usunięcie do niego nie doszło
                try:
                    self._oznacz_usuwane(False, (self.sejf.dane["konto"] or {}).get("id", ""))
                finally:
                    self._zmiana.release()
        with self._lock:
            if not (k := self.sejf.dane["konto"]):
                return
            wylogowany = s.get("zalogowane") is False
            zszedl = wylogowany and not k.get("wylogowany")
            odlaczony = s.get("odlaczony") is True
            if (bool(k.get("wylogowany")), bool(k.get("odlaczony"))) != (wylogowany, odlaczony):
                self.sejf.ustaw(konto={**k, "wylogowany": wylogowany, "odlaczony": odlaczony})
            czyje = {
                w["konto_id"]: u
                for lista in (self.telefony.wpisy(), self.telefony.wpisy(wstrzymane=True))
                for u, w in lista.items()
                if w.get("konto_id")
            }
            usuniete, reszta = [], []
            for x in s.get("odlaczone") or []:
                if not isinstance(x, dict) or not isinstance(x.get("id"), str):
                    continue
                znak = self.sejf.dane["obsluzone"].get(x["id"], "")
                if znak == _znak(x.get("kiedy"), x.get("podpis")):
                    continue
                urz = czyje.get(x["id"])
                d = self._podpisana(x.get("podpis"), WAZNOSC_PRZEZ_KONTO_S) if urz and x.get("podpis") else None
                if d and d[0]["co"] == "odlacz" and d[0]["kogo"] == urz and self.sejf.zuzyj(d[1], d[0]["czas"]):
                    self.odlacz(urz)
                    usuniete.append(x)
                elif not znak.startswith(_znak(x.get("kiedy"), None)):
                    # To samo odłączenie z innym, nieważnym podpisem nic nie robi: ten, kto ma cudzą skrzynkę, wstrzymywałby
                    # tak w kółko urządzenie, które właściciel przywrócił.
                    reszta.append((urz, x))
            for urz, x in reszta:
                if urz:
                    self.wstrzymaj(urz)
                self._obsluzone({"id": x["id"], "odlaczone": x.get("kiedy"), "podpis": x.get("podpis")})
        if zszedl:
            self._nowy_adres_prosb()
        if self._na_koncie():
            self._podaj_adres()
            self._pokoj_prosb.start()
        for x in usuniete:
            self._konto("POST", "usuniete", {"id": x["id"]})
            self._obsluzone({"id": x["id"], "odlaczone": x.get("kiedy"), "podpis": x.get("podpis")})

    def _obsluzone(self, konto: dict) -> None:
        with self.sejf.lock:
            if konto.get("odlaczone"):
                self.sejf.dane["obsluzone"][str(konto["id"])] = _znak(konto["odlaczone"], konto.get("podpis"))
                self.sejf.zapisz()

    def wyslij_kod_konta(self, mail: str, jezyk: str = "pl") -> dict:
        d = self.konto.zapytaj("POST", "kod", {"email": mail, "jezyk": jezyk, "warunki": True}, jezyk=jezyk)
        self._logowanie = {"proba": str(d.get("proba", ""))}
        return {"wazny_s": int(d.get("wazny_s") or 0), "nowy_za_s": int(d.get("nowy_za_s") or 0)}

    def zaloguj_na_konto(self, kod: str, jezyk: str = "pl") -> dict:
        tylko_okno = okno.tryb() is not None  # Kamil pracuje gdzie indziej, więc nie ma tu kogo prosić o dostęp
        urz = {
            "znak": self.sejf.dane["znak"],
            "rodzaj": "komputer",
            "nazwa": self._nazwa(),
            "kamil": not tylko_okno,
            # Konto zapamięta go tylko wtedy, gdy to logowanie je zakłada (web/konto-worker/zmiany.js).
            "klucz": p.b64(p.publiczny(self.sejf.klucz_zgody())),
        }
        cialo = {"proba": (self._logowanie or {}).get("proba", ""), "kod": kod, "urzadzenie": urz}
        d = self.konto.zapytaj("POST", "wejscie", cialo, jezyk=jezyk)
        nowe = {"sesja": str(d["sesja"]), "id": str(d["urzadzenie"]), "mail": str(d["mail"])}
        with self._lock:
            # To samo konto poznajemy po numerze tego komputera, bo mail mógł się w międzyczasie zmienić.
            inne = (self.sejf.dane.get("mail") or nowe["mail"]) != nowe["mail"] and self.sejf.dane.get(
                "numer_na_koncie"
            ) != nowe["id"]
            if inne:  # numery urządzeń z poprzedniego konta nic już nie znaczą
                for lista in (self.telefony.wpisy(), self.telefony.wpisy(wstrzymane=True)):
                    for u in lista:
                        self.telefony.ustaw(u, konto_id=None)
            self.sejf.ustaw(
                konto=nowe,
                zszedl=[s for s in self._slady_z(self.sejf.dane["konto"]) if s["id"] != nowe["id"]],
                mail=nowe["mail"],
                numer_na_koncie=nowe["id"],
                **({"obsluzone": {}} if inne else {}),
            )
            self._logowanie = self._czeka = None
        self.zalozone.po_zalogowaniu()
        if inne:
            self._nowy_adres_prosb()
        if tylko_okno:
            self.zglos_okno()
            return {"mail": nowe["mail"]}
        self._podaj_adres()
        self.start()
        self._pokoj_prosb.start()
        return {"mail": nowe["mail"]}

    # --- zmiana maila i usunięcie konta -------------------------------------------------------------
    def _zgoda(self, co: str, mail: str, konto: dict | None = None) -> dict:
        """Podpis pod jednorazowym numerem od konta. Pusta, gdy konto założył inny komputer: wtedy o tym, co dalej, mówi konto."""
        try:
            numer = str(self._konto("POST", "zgoda", {"co": co}, k=konto).get("numer", ""))
        except BladKonta as e:
            if e.kod == "na_komputerze":
                return {}
            raise
        k = konto or self.sejf.dane["konto"] or {}
        podpis = p.podpisz_dla_konta(self.sejf.klucz_zgody(), co, k.get("id", ""), numer, mail)
        return {"numer": numer, "podpis": podpis}

    def zmien_mail(self, nowy: str, jezyk: str = "pl") -> dict:
        """Człowiek potwierdził w oknie. Kod idzie na nowy adres, a stary działa, dopóki nikt tego kodu nie poda."""
        nowy = unicodedata.normalize("NFC", nowy).strip().lower()  # tak samo zapisuje go konto, a podpis ma się zgadzać
        with self._zmiana:
            d = self._konto("POST", "mail", {"nowy": nowy, "jezyk": jezyk, **self._zgoda("mail", nowy)}, jezyk)
        return {"wazny_s": int(d.get("wazny_s") or 0)}

    def potwierdz_mail(self, kod: str, jezyk: str = "pl") -> dict:
        with self._zmiana:
            d = self._konto("POST", "mail/kod", {"kod": kod}, jezyk)
        self._zapamietaj_mail(d.get("mail"))
        return {"mail": d.get("mail"), "czeka": d.get("czeka")}

    def odwolaj_zmiane(self) -> None:
        self._konto("POST", "zmiana/odwolaj", {})
        self._czeka = None

    def usun_konto(self, jezyk: str = "pl", mail: str = "") -> dict:
        """Człowiek potwierdził w oknie. Rozmowy i pliki zostają, a urządzenia wpuszczone przez konto tracą dostęp.
        `mail`: konto, które widział w pytaniu. Ten komputer może znać ich kilka, więc usuwa to jedno albo żadne."""
        k = self._do_usuniecia()
        if not k:
            raise BladKonta(401, "zaloguj")
        if mail and k["mail"] != mail:
            raise BladKonta(409, "inne_konto")
        ktore = k["id"]
        with self._zmiana:
            k = self._wpis(ktore)
            if not k:
                return {"usuniete": True, "czeka": None}  # drugie kliknięcie w tej samej chwili
            zaczete = bool(k.get("usuwane"))  # poprzednia odpowiedź zginęła
            try:
                d = self._usun_na_koncie(jezyk, k)
            except BladKonta as e:
                if e.status and not (zaczete and e.kod == "zaloguj"):
                    raise
                try:  # odpowiedź mogła zginąć już po usunięciu: wtedy konto nas nie zna
                    d = self._usun_na_koncie(jezyk, k)
                except BladKonta as e2:
                    k = self._wpis(ktore)
                    if e2.kod != "zaloguj" or (k and not k.get("usuwane")):
                        raise
                    d = {"usuniete": True}
            if d.get("usuniete"):
                self._po_usunieciu(ktore)
            else:
                self._oznacz_usuwane(False, ktore)
        return {"usuniete": bool(d.get("usuniete")), "czeka": d.get("czeka")}

    def _usun_na_koncie(self, jezyk: str, k: dict) -> dict:
        zgoda = self._zgoda("usun", k["mail"], k)
        self._oznacz_usuwane(True, k["id"])
        try:
            return self._konto("POST", "usun-konto", {"jezyk": jezyk, **zgoda}, jezyk, k)
        except BladKonta as e:
            if e.status:
                self._oznacz_usuwane(False, k["id"])
            raise

    def _oznacz_usuwane(self, usuwane: bool, id_: str) -> None:
        with self._lock:
            if not (w := self._wpis(id_)) or bool(w.get("usuwane")) == usuwane:
                return
            nowy = {**w, "usuwane": usuwane}
            if w is self.sejf.dane["konto"]:
                self.sejf.ustaw(konto=nowy)
            else:
                self.sejf.ustaw(zszedl=[nowy if s is w else s for s in self._slady()])

    def _po_usunieciu(self, id_: str | None = None) -> None:
        """`id_`: które konto zniknęło. Urządzenia i mail należą do ostatniego, na którym był ten komputer."""
        with self._lock:
            ostatnie = self.sejf.dane.get("numer_na_koncie") or (self.sejf.dane["konto"] or {}).get("id")
            slady = [s for s in self._slady() if s["id"] != (id_ or ostatnie)]
            if id_ and ostatnie and id_ != ostatnie:
                if w := self._wpis(id_):
                    self.zalozone.zapomnij(w["mail"])
                self.sejf.ustaw(zszedl=slady)
                return
            self.zalozone.zapomnij(self.sejf.dane.get("mail"))
            for wstrzymane in (False, True):
                for u, w in self.telefony.wpisy(wstrzymane=wstrzymane).items():
                    if w.get("z_konta"):
                        self.odlacz(u)
                    else:  # połączone kodem QR z tym komputerem, a nie przez konto
                        self.telefony.ustaw(u, konto_id=None)
            self.sejf.ustaw(konto=None, zszedl=slady, mail=None, numer_na_koncie=None, obsluzone={})
            self._czeka = None
        self._nowy_adres_prosb()

    # --- gdy ten komputer jest oknem innego (okno.py) ----------------------------------------------
    def zglos_okno(self) -> bool:
        """Na koncie ten komputer przestaje być miejscem, w którym pracuje Kamil, i staje się jednym z urządzeń. Po
        powrocie `_podaj_adres` zgłosi go znowu, bo zapamiętany adres znika."""
        if not self._na_koncie():
            return True
        try:
            self._konto("POST", "to-urzadzenie", {"kamil": False})
        except BladKonta as e:
            log.info("urządzenia: konto nie wie jeszcze, że to tylko okno (%s)", e.kod)
            return e.status == 401
        with self._lock:
            if k := self.sejf.dane["konto"]:
                self.sejf.ustaw(konto={x: v for x, v in k.items() if x != "adres"})
        return True

    def pilnuj_okna(self) -> None:
        self.zalozone.start()

        def zglaszaj() -> None:
            while not self.zglos_okno():
                if czekaj(self._stop, STAN_CO_S):
                    return

        threading.Thread(target=zglaszaj, daemon=True, name="urzadzenia-okno").start()

    def kto_na_koncie(self) -> dict | None:
        k = self.sejf.dane["konto"]
        return {"id": k["id"], "mail": k["mail"]} if k and self._na_koncie() else None

    def konto_okna(self, metoda: str, sciezka: str, cialo: dict | None) -> dict:
        """Konto w imieniu okna. Klucz sesji zna tylko ten program."""
        if sciezka == "wyloguj":
            self.wyloguj_z_konta()
            return {}
        try:
            d = self._konto(metoda, sciezka, cialo)
        except BladKonta as e:
            if e.status == 401:
                self._oznacz_wylogowany(e.odlaczony)
            raise
        if sciezka == "wyloguj-wszedzie":
            self._oznacz_wylogowany()
        if (metoda, sciezka) == ("GET", "moje") and self._widzi(d):
            d = self._konto(metoda, sciezka)
            self._widzi(d)
        return d

    def _oznacz_wylogowany(self, odlaczony: bool = False) -> None:
        with self._lock:
            if k := self.sejf.dane["konto"]:
                self.sejf.ustaw(konto={**k, "wylogowany": True, "odlaczony": odlaczony})

    def _podaj_adres(self) -> None:
        """Bez adresu urządzenia z konta nie wiedzą, gdzie prosić. Gdy konto nie odpowie, spróbujemy przy następnym sprawdzeniu."""
        k, adres = self.sejf.dane["konto"], self.adres()
        if not k or k.get("adres") == adres:
            return
        try:
            self._konto("POST", "to-urzadzenie", {"kamil": True, "adres": adres})
        except BladKonta as e:
            log.info("urządzenia: konto nie zapisało adresu komputera (%s)", e.kod)
            return
        with self._lock:  # w tym czasie ktoś mógł zejść z konta albo wejść na inne
            if (teraz := self.sejf.dane["konto"]) and teraz["sesja"] == k["sesja"]:
                self.sejf.ustaw(konto={**teraz, "adres": adres})

    def wyloguj_z_konta(self) -> None:
        """Ten komputer schodzi z konta. Połączone urządzenia działają dalej. Konto, które sam założył, może tu dalej usunąć."""
        try:
            self._konto("POST", "wyloguj", {})
        except BladKonta as e:
            log.info("urządzenia: konto nie potwierdziło wylogowania (%s)", e.kod)
        with self._lock:
            if k := self.sejf.dane["konto"]:
                self.sejf.ustaw(konto=None, zszedl=self._slady_z(k))
            self._czeka = None
        self._nowy_adres_prosb()

    def adres(self) -> str:
        """Gdzie urządzenie z tego konta ma prosić o dostęp i jaki klucz ma ten komputer."""
        return ".".join((self.sejf.dane["pokoje"]["prosby"]["pokoj"], self.sejf.komputer, p.b64(self.sejf.publiczny)))

    def stan(self) -> dict:
        k = self.sejf.dane["konto"]
        return {
            "konto": k["mail"] if k and not k.get("wylogowany") else None,
            "urzadzenia": self.lista(),
            "prosby": self.prosby.lista(),
            "kod_s": int(self.kody.zostalo()),
            "zmiana": self._czeka if self._na_koncie() else None,
            "usuniecia": self.zalozone.usuniecia,
            "zalozone": self.zalozone.wylogowane(),
        }


def _podpisy(wpis: dict) -> set[str]:
    """Po kluczu podpisu poznajemy urządzenie, bo ma go od pierwszego otwarcia Kamila. Nazwa się powtarza."""
    return {k for k in (wpis.get("podpis"), wpis.get("podpis_czeka")) if k}


def _znak(kiedy: object, podpis: object) -> str:
    return f"{kiedy}|{podpis or ''}"


def dla(telefony) -> Komputer:
    from openkamil.config import ustawienia
    from openkamil.drugi_komputer.uslugi import nazwa_komputera

    return Komputer(telefony, konto=Konto(ustawienia().konto_url), nazwa=nazwa_komputera)
