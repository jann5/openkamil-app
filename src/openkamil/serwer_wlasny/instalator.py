"""Instalacja i aktualizacja: jedna droga dla obu. Drugi raz na tych samych danych to aktualizacja.

Kod 0 dopiero wtedy, gdy Kamil działa i jest połączony. Przerwaną w połowie następne uruchomienie najpierw cofa."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

from openkamil.serwer_wspolny.aktualizacja import Aktualizacja, NieWstala
from openkamil.serwer_wspolny.centrala import BladSieci, Centrala
from openkamil.serwer_wspolny.kontener import BladDockera, Kontener
from openkamil.serwer_wspolny.obraz import Obraz, ZlyObraz

from . import wydanie
from .maszyna import Klopot, Maszyna, dane, skrot
from .skrzynka import Skrzynka
from .terminal import mow

DYSK_NA_BAJT = 4  # pobrane warstwy, rozpakowany obraz i miejsce na poprzednią wersję
STABILNA_PIERWSZA_S = 10
WSTAJE_S = 600  # domowy serwer na wolnym dysku potrzebuje więcej niż nasza maszyna
CZEKAM_NA_START_S = 60  # tyle polecenie czeka na Kamila, który właśnie wstaje


class Zmiana(Aktualizacja):
    """Aktualizacja, która zostawia człowiekowi dziennik nieudanego startu."""

    def __init__(self, maszyna: Maszyna):
        super().__init__(maszyna.kontener(), maszyna.stan, maszyna.zapisz_stan)
        self.dziennik = maszyna.katalog / "ostatni-blad.log"
        self.wstaje_s = WSTAJE_S
        if not self.stan.get("obraz"):
            self.stabilna_s = STABILNA_PIERWSZA_S  # nie ma do czego wracać, a zaraz i tak czekamy na połączenie

    def cofnij(self) -> bool:
        if (self.stan.get("aktualizacja") or {}).get("etap") == "start" and self.k.stan() != "brak":
            with open(self.dziennik, "wb") as f:
                subprocess.run([self.k.program, "logs", "--tail", "200", self.k.nazwa], stdout=f, stderr=f)
        if self.stan.get("obraz"):
            return super().cofnij()
        self.k.usun()  # pierwsza instalacja: pobrany obraz zostaje, następna próba zacznie od niego
        self._etap(None)
        return False


def klopot(e: Exception) -> Klopot:
    """Każdy znany błąd na powód z kontraktu i zdanie dla człowieka."""
    powod = getattr(e, "powod", "")
    if isinstance(e, BladSieci):
        return Klopot(
            "brak_sieci",
            "Nie udało się pobrać Kamila. Sprawdź internet na tym serwerze i uruchom to jeszcze raz.",
            "Downloading Kamil failed. Check this server’s internet connection and run this again.",
        )
    if powod in ("zly_podpis", "stara_wersja"):
        return Klopot(
            "zly_podpis",
            "Pobrany plik nie ma naszego podpisu albo jest starszy niż to, co już masz. Niczego nie wgrałem.",
            "The downloaded file is not signed by us or is older than what you have. Nothing was installed.",
        )
    if powod == "malo_dysku":
        return Klopot("brak_miejsca", "Skończyło się miejsce na dysku.", "The disk is full.")
    if powod in ("brak_klucza_danych", "zly_klucz"):
        return Klopot(
            "brak_klucza",
            "Są tu dane Kamila, ale nie ma do nich klucza (/var/lib/openkamil/klucz-danych). Przywróć ten plik ze swojej "
            "kopii. Danych nie ruszam.",
            "Kamil’s data is here, but its key (/var/lib/openkamil/klucz-danych) is missing. Restore that file from your "
            "backup. The data was not touched.",
        )
    if isinstance(e, NieWstala):
        if e.wrocila:
            return Klopot(
                "nie_wstal",
                "Nowa wersja się nie uruchomiła, więc wróciła poprzednia i działa. Dziennik: "
                "/var/lib/openkamil/ostatni-blad.log",
                "The new version did not start, so the previous one is back and running. Log: "
                "/var/lib/openkamil/ostatni-blad.log",
            )
        return Klopot(
            "nie_wstal",
            f"Kamil się nie uruchomił ({powod}). Dziennik: /var/lib/openkamil/ostatni-blad.log. Dane zostały.",
            f"Kamil did not start ({powod}). Log: /var/lib/openkamil/ostatni-blad.log. Your data is still here.",
        )
    if isinstance(e, BladDockera):
        return Klopot(
            "docker_nie_dziala",
            f"Docker odmówił ({powod}). Sprawdź: docker version",
            f"Docker refused ({powod}). Check: docker version",
        )
    return Klopot("inny", "Coś poszło nie tak.", "Something went wrong.")


ZNANE = (BladSieci, BladDockera, ZlyObraz, NieWstala)


def sprawdz_czy_docker_dziala(k: Kontener) -> None:
    """Przy wyłączonym Dockerze kontenera nie widać, a to nie znaczy, że go nie ma."""
    try:
        k.docker("version", "--format", "{{.Server.Version}}")
    except BladDockera:
        raise Klopot(
            "docker_nie_dziala",
            "Docker na tym serwerze nie działa, więc Kamil też nie. Włączysz go: sudo systemctl start docker",
            "Docker is not running on this server, so neither is Kamil. To start it: sudo systemctl start docker",
        ) from None


def stan_po_starcie(k: Kontener) -> str:
    """Stan Kamila, a gdy właśnie wstaje, to chwilę później. Docker sprawdza zdrowie co kilkanaście sekund, więc długo mówi
    „wstaje” o Kamilu, który już pracuje. Dlatego pytamy też samego Kamila. Po czasie zostaje `wstaje`."""
    if (stan := k.stan()) != "wstaje":
        return stan
    mow("Kamil się uruchamia, chwilę czekam.", "Kamil is starting, waiting a moment.")
    do = time.monotonic() + CZEKAM_NA_START_S
    while stan == "wstaje" and time.monotonic() < do:
        try:
            if k.w_srodku("zdrowie", czas=30)["dziala"] is True:
                return "dziala"
        except (BladDockera, ValueError, KeyError):
            pass  # jeszcze nie odpowiada
        time.sleep(2)
        stan = k.stan()
    return stan


class Instalator:
    def __init__(self, maszyna: Maszyna, skrzynka: Skrzynka | None = None):
        self.m, self.skrzynka = maszyna, skrzynka
        self.c = Centrala(maszyna.ustawienia["adres"])

    def _krok(self, stan: str, pl: str = "", en: str = "", **pola: object) -> None:
        if pl:
            mow(pl, en)
        if self.skrzynka:
            self.skrzynka.powiedz(stan, **pola)

    def instaluj(self, narzedzia: Path) -> None:
        """Każdy znany błąd wychodzi jako Klopot."""
        try:
            self._instaluj(narzedzia)
        except ZNANE as e:
            raise klopot(e) from e

    def _instaluj(self, narzedzia: Path) -> None:
        self._krok("instaluje", "Sprawdzam ten komputer.", "Checking this computer.", krok="sprawdzam")
        self.m.sprawdz()
        if not shutil.which("docker"):
            self._krok("instaluje", krok="docker")
            self.m.doinstaluj_dockera()
        k = self.m.sprawdz_dockera()
        self.m.zaloz()
        k.sprawdz_klucz()
        w = wydanie.najnowsze(self.c, dane("podpisujacy"), self.m.stan["numer"], self.m.robocze)
        self.m.zainstaluj_polecenie(narzedzia.read_bytes())
        self.m.dobierz_pamiec()
        self.wgraj(w)

    def wgraj(self, w: wydanie.Wydanie) -> None:
        k = self.m.kontener()
        k.sprawdz_klucz()
        if self.m.stan.get("aktualizacja"):  # ktoś przerwał poprzednią w połowie
            Zmiana(self.m).cofnij()
        if not k.ma_obraz(w.obraz):
            self.m.sprawdz_dysk(k, w.rozmiar * DYSK_NA_BAJT)
            self._krok(
                "instaluje",
                f"Pobieram Kamila {w.wersja} ({w.rozmiar >> 20} MB). To najdłuższy krok.",
                f"Downloading Kamil {w.wersja} ({w.rozmiar >> 20} MB). This is the longest step.",
                krok="pobieram",
                procent=0,
            )
            wydanie.pobierz_obraz(k, w, self._postep)
        self._krok("instaluje", krok="wgrywam")
        self.m.zamkniecia(k)
        k = self.m.kontener()
        self._krok(
            "uruchamia", "Uruchamiam Kamila. To potrwa kilka minut.", "Starting Kamil. This takes a few minutes."
        )
        k.przygotuj()
        self.m.oznacz_klucz(k)
        Zmiana(self.m).wykonaj(Obraz(w.wersja, w.numer, w.obraz, w.rozmiar, w.obraz.rpartition(":")[2]))

    def _postep(self, procent: int) -> None:
        if procent % 10 == 0:
            mow(f"  {procent}%", f"  {procent}%")
        self._krok("instaluje", krok="pobieram", procent=procent)

    def sparuj(self) -> dict:
        """{adres, wazne_do}. Kamil odpowiada dopiero, gdy naprawdę widzi przekaźnik."""
        self._krok("uruchamia", "Łączę się z openkamil.com.", "Connecting to openkamil.com.")
        k = self.m.kontener()
        a = [k.program, "exec", k.nazwa, "openkamil", "polacz", "--json"]
        try:
            r = subprocess.run(a, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
            if r.returncode == 0:
                return json.loads(r.stdout)
            powod = (r.stderr.decode("utf-8", "replace").strip().splitlines() or [""])[-1]
        except (OSError, ValueError, subprocess.TimeoutExpired):
            powod = "nie_odpowiada"
        if powod == "za_duzo_urzadzen":
            raise Klopot(
                "inny",
                "Kamil działa, ale ma już połączonych tyle urządzeń, ile się da. Odłącz któreś w jego ustawieniach.",
                "Kamil is running but already has the maximum number of devices. Disconnect one in its settings.",
            )
        raise Klopot(
            "bez_polaczenia",
            "Kamil działa, ale nie może połączyć się z openkamil.com. Sprawdź internet na tym serwerze, potem: "
            "sudo openkamil polacz",
            "Kamil is running but cannot reach openkamil.com. Check this server’s internet connection, then: "
            "sudo openkamil polacz",
        )

    def aktualizuj(self) -> str | None:
        """Nowe narzędzia ma wgrać wołający (zwraca ich plik), bo to one wiedzą, jak wgrać nowy obraz. None: gotowe."""
        sprawdz_czy_docker_dziala(self.m.kontener())
        try:
            w = wydanie.najnowsze(self.c, dane("podpisujacy"), self.m.stan["numer"], self.m.robocze)
            if w.narzedzia != skrot(self.m.narzedzia):
                nowe = self.m.robocze / "narzedzia.pyz"
                wydanie.pobierz_narzedzia(self.c, w, nowe)
                self.m.zainstaluj_polecenie(nowe.read_bytes())
                return str(self.m.narzedzia)
            if w.obraz == self.m.stan.get("obraz") and stan_po_starcie(self.m.kontener()) == "dziala":
                mow(f"Masz najnowszą wersję ({w.wersja}).", f"You have the newest version ({w.wersja}).")
                return None
            self.wgraj(w)
        except ZNANE as e:
            raise klopot(e) from e
        mow(f"Gotowe: Kamil {w.wersja} działa.", f"Done: Kamil {w.wersja} is running.")
        return None
