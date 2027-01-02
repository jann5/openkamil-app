"""„Przejmij przeglądarkę” z telefonu albo przeglądarki człowieka: Kamil na serwerze i w aplikacji na Macu i Windowsie.

To ten sam podgląd na żywo co na_zywo.py, tylko obraz i ruchy idą kanałem telefonu (telefon.py), zaszyfrowane kluczem
pary. Serwer pośredniczący widzi szyfrogram, więc hasła wpisanego na stronie nie pozna ani on, ani model, ani dziennik.

- `okno_klatka` {bilet, mam?, czekaj?, najwyzej?}: obraz karty; `mam` to skrót obrazu, który urządzenie już pokazuje
  (bez zmian: sam numer). `czekaj` (ms): odpowiadamy dopiero, gdy na stronie coś się zmieni, więc na słabym łączu
  obraz wychodzi od razu po zmianie, a nie po kolejnym pytaniu. `najwyzej`: ile bajtów obrazu udźwignie łącze.
- `okno_ruch` {bilet, nr, ruch, raz?}: klik, tekst, klawisz… `nr` to numer obrazu, na którym człowiek kliknął. Ruch,
  który przeleżał w drodze (serwer był chwilę niedostępny), odpada, bo na karcie może już być co innego. `raz`: po
  zerwanym połączeniu urządzenie pyta o ten sam ruch jeszcze raz, a my go nie powtarzamy.
- `okno_koniec` {bilet, stan}: „Gotowe” albo „Anuluj”.
Prośbę przejmuje pierwsze urządzenie; drugie dostaje „już przejęte”. Osoba z zespołu bez sparowanego urządzenia wchodzi
do swojej prośby jednorazowym linkiem (goscie.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError

from openkamil import telefon_api, uwaga
from openkamil.przegladarka import goscie, na_zywo
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

TYPY = ("okno_klatka", "okno_ruch", "okno_koniec")
MAX_KLATKA = 105 * 1024  # tyle bajtów obrazu mieści jedna wiadomość do telefonu (telefon.MAX_TRESC) w base64
MIN_KLATKA = 24 * 1024  # mniejszy obraz przestaje być czytelny
WAZNOSC_KLATKI_S = 60
MAX_CZEKANIE_S = 10
PO_RUCHU_S = 1.5  # tyle po ruchu człowieka patrzymy na stronę częściej
CZESTO_S, RZADKO_S = 0.15, 0.5
STARY_RUCH = "Ten ruch za długo szedł do Kamila, więc go nie wykonałem. Spójrz na stronę i zrób go jeszcze raz."
LINK_ZAJETY = (
    "Ten link otworzono już w innym oknie, a działa on tylko raz. Kliknij jeszcze raz „Przejmij przeglądarkę” na karcie w "
    "Slacku: dostaniesz nowy."
)
BRAK_OKNA = tu("Tego nie zrobisz stąd. Przejmij przeglądarkę na komputerze, na którym działa Kamil.")


def dziala() -> bool:
    """Czy sparowane urządzenie może przejąć stronę: na serwerze i w aplikacji, bo człowiek bywa daleko od komputera."""
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    return npz.czlowiek_przejmie()


def bez_ekranu() -> bool:
    """Kamil na serwerze: człowiek nie ma okna Kamila przed sobą, więc każda prośba prowadzi na jego urządzenie."""
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    return npz.na_serwerze() and npz.wlaczone()


def wolno(bilet: str, gosc: goscie.Gosc | None) -> bool:
    """Gość wchodzi tylko do swojej prośby, a do prośby osoby z zespołu nie wchodzi urządzenie właściciela."""
    if gosc is not None:
        return bilet == gosc.bilet
    pd = na_zywo.znajdz(bilet)
    pr = uwaga.prosba(pd.prosba) if pd else None
    return pr is None or not goscie.wejdzie(pr)


class Zdalnie:
    def __init__(self, wyslij: Callable[..., None]):
        self._wyslij = wyslij
        self._klatki = ThreadPoolExecutor(
            max_workers=12, thread_name_prefix="telefon-obraz"
        )  # czekają na zmianę strony
        self._ruchy = ThreadPoolExecutor(max_workers=1, thread_name_prefix="telefon-ruch")  # litery w kolejności
        self._numery: dict[tuple[str, int], float] = {}  # (bilet, numer obrazu) -> kiedy powstał
        self._nr = 0
        self._zamek = threading.Lock()
        self._pytania: dict[str, str] = {}  # urządzenie -> jego ostatnie pytanie o obraz (starszych już nie słucha)
        self._ruszone: dict[str, float] = {}  # bilet -> kiedy człowiek ostatnio coś zrobił
        self._wykonane: dict[tuple[str, str], tuple[float, Exception | None]] = {}  # (urządzenie, raz) -> jak poszło
        self._ruch = threading.Condition()

    def obsluz(self, urz: str, mid: str, typ: str, t: dict, gosc: goscie.Gosc | None = None) -> None:
        if typ == "okno_klatka":
            with self._ruch:
                self._pytania[urz] = mid
                self._ruch.notify_all()
        (self._klatki if typ == "okno_klatka" else self._ruchy).submit(self._odpowiedz, urz, mid, typ, t, gosc)

    def _odpowiedz(self, urz: str, mid: str, typ: str, t: dict, gosc: goscie.Gosc | None = None) -> None:
        odp: dict = {"id": mid, "typ": "odpowiedz"}
        try:
            if not dziala():
                raise na_zywo.BladPodgladu(BRAK_OKNA)
            bilet = str(t.get("bilet", ""))[:64]
            if not wolno(bilet, gosc):
                raise na_zywo.BladPodgladu(na_zywo.NIE_DZIALA, koniec=True)
            pd, pr = na_zywo.przejmij(bilet, f"urz:{urz}")
            if typ == "okno_klatka":
                k = self._na_zmiane(urz, mid, pd, pr, t)
                if k is None:
                    return  # urządzenie zapytało już od nowa
                odp.update(k)
            elif typ == "okno_ruch":
                self._rusz(urz, bilet, pd, t)
                odp["ok"] = True
            else:
                k = na_zywo.Koniec.model_validate({"stan": t.get("stan")})
                odp.update({"ok": True, "stan": k.stan, "tekst": na_zywo.zakoncz(pd, pr, k.stan)})
        except na_zywo.BladPodgladu as e:
            # Nie `blad`: okno na telefonie ma też wiedzieć, czy próbować dalej.
            odp["stan_okna"] = {"koniec": e.koniec, "tekst": telefon_api.w_jezyku(str(e), t.get("jezyk"))}
        except ValidationError:
            odp["stan_okna"] = {"koniec": False, "tekst": telefon_api.w_jezyku(na_zywo.NIE_DOSZEDL, t.get("jezyk"))}
        except Exception as e:  # noqa: BLE001 - treści ruchu (np. hasła) nie wolno zapisać w dzienniku
            log.warning("przejęta przeglądarka: %s nie wyszło (%s)", typ, type(e).__name__)
            odp["stan_okna"] = {"koniec": False, "tekst": telefon_api.w_jezyku(na_zywo.NIE_WIDZE, t.get("jezyk"))}
        self._wyslij(urz, odp, tylko_teraz=True)

    def _rusz(self, urz: str, bilet: str, pd: na_zywo.Podglad, t: dict) -> None:
        raz = (urz, str(t.get("raz") or "")[:64])
        teraz = time.monotonic()
        with self._zamek:
            self._wykonane = {k: w for k, w in self._wykonane.items() if teraz - w[0] < WAZNOSC_KLATKI_S}
            znany = self._wykonane.get(raz)
        if znany:  # odpowiedź zginęła w drodze; ruchu, który mógł już dojść do strony, nie powtarzamy
            if znany[1]:
                raise znany[1]
            return
        self._sprawdz_numer(bilet, t.get("nr"))
        ruch, blad = na_zywo.Ruch.model_validate(t.get("ruch")), None
        try:
            na_zywo.rusz(pd, ruch)
        except Exception as e:
            blad = e
            raise
        finally:
            if raz[1]:
                with self._zamek:
                    self._wykonane[raz] = (time.monotonic(), blad)
        with self._ruch:
            self._ruszone = {b: kiedy for b, kiedy in self._ruszone.items() if teraz - kiedy < PO_RUCHU_S}
            self._ruszone[bilet] = time.monotonic()
            self._ruch.notify_all()

    def _na_zmiane(self, urz: str, mid: str, pd: na_zywo.Podglad, pr, t: dict) -> dict | None:  # noqa: ANN001
        """Obraz od razu albo, z `czekaj`, dopiero po zmianie na stronie. None: to pytanie jest już nieaktualne."""
        mam, czekaj, ile = str(t.get("mam", ""))[:64], t.get("czekaj"), t.get("najwyzej")
        najwyzej = max(MIN_KLATKA, min(MAX_KLATKA, ile)) if type(ile) is int else MAX_KLATKA
        if type(czekaj) is not int or czekaj <= 0:
            return self._klatka(pd, pr, mam, najwyzej)
        start = time.monotonic()
        do = start + min(czekaj / 1000, MAX_CZEKANIE_S)
        while True:
            if self._pytania.get(urz) != mid:
                return None
            if (teraz_pr := uwaga.prosba(pd.prosba)) is None or teraz_pr.stan != uwaga.CZEKA:
                raise na_zywo.BladPodgladu(na_zywo.NIE_DZIALA, koniec=True)
            k = self._klatka(pd, pr, mam, najwyzej)
            teraz = time.monotonic()
            if k.get("skrot") != mam or teraz >= do:
                return {**k, "czekal": round((teraz - start) * 1000)}
            with self._ruch:
                swiezo = teraz - self._ruszone.get(pd.bilet, 0) < PO_RUCHU_S
                self._ruch.wait(min(CZESTO_S if swiezo else RZADKO_S, max(0.01, do - teraz)))

    def _klatka(self, pd: na_zywo.Podglad, pr, mam: str, najwyzej: int = MAX_KLATKA) -> dict:  # noqa: ANN001
        k = na_zywo.obraz(pd, najwyzej)
        w: dict = {"nr": self._nowy_numer(pd.bilet), "tytul": pr.tytul, "opis": pr.opis, "barwa": pr.barwa or None}
        if "okienko" in k:
            o = k["okienko"]
            skrot = hashlib.sha256(json.dumps(o).encode()).hexdigest()[:32]
            if skrot == mam and o["typ"] == "lista":  # długa lista idzie raz, dopóki się nie zmieni
                o = {**o, "opcje": None}
            return {**w, "skrot": skrot, "okienko": o}
        skrot = hashlib.sha256(k["dane"].encode()).hexdigest()[:32]
        w.update({"strona": k["strona"], "do": k["do"], "skrot": skrot})
        if skrot != mam:
            w.update({"obraz": k["dane"], "szerokosc": k["szerokosc"], "wysokosc": k["wysokosc"]})
        return w

    def _nowy_numer(self, bilet: str) -> int:
        teraz = time.monotonic()
        with self._zamek:
            for k in [k for k, czas in self._numery.items() if teraz - czas > WAZNOSC_KLATKI_S]:
                del self._numery[k]
            self._nr += 1
            self._numery[(bilet, self._nr)] = teraz
            return self._nr

    def _sprawdz_numer(self, bilet: str, nr: object) -> None:
        with self._zamek:
            czas = self._numery.get((bilet, nr)) if type(nr) is int else None
        if czas is None or time.monotonic() - czas > WAZNOSC_KLATKI_S:
            raise na_zywo.BladPodgladu(STARY_RUCH)
