"""Proces, który rysuje scenę, i rozmowa z nim.

Rysuje ten sam program, w którym działa aplikacja OpenKamil, uruchomiony osobno: bez okna na ekranie, z pustym profilem
w pamięci, bez kont człowieka i bez kluczy w środowisku. Karta graficzna jest włączona, więc sceny 3D idą szybko.
Klatki wracają gniazdem jako surowe obrazy, od razu do odbiorcy: nic nie zapisuje się na dysku, a gdy odbiorca nie
nadąża, rysowanie czeka.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import struct
import subprocess
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import komputer_siec
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.sceny.strona import PASEK, Strona
from openkamil.sceny.zegar import SKRYPT

if TYPE_CHECKING:
    from PIL.Image import Image

START_S = 40
WCZYTANIE_S = 60
KLATKA_S = 90  # tyle najdłużej rysuje się jedna klatka, zanim uznamy, że scena się zawiesiła
PORCJA = 60  # po tylu krokach wracamy sprawdzić, czy ktoś jeszcze czeka na film
BEZ_SILNIKA = (
    "tu, gdzie działa Kamil, nie ma programu, który rysuje sceny z kodu: jest w wersji na Maca i Windowsa. Co dalej: "
    " film z gotowych obrazów i klipów złoży film_zloz, a klatki zrobione własnym programem (np. w Pythonie) "
    "nagra film_scena z polem klatki"
)


@dataclass
class Klatka:
    nr: int
    szer: int
    wys: int
    bgra: bytearray
    teksty: list[dict[str, Any]] | None = None  # napisy na tej klatce, gdy o nie pytamy

    def obraz(self) -> Image:
        from PIL import Image as Im

        return Im.frombuffer("RGBA", (self.szer, self.wys), bytes(self.bgra), "raw", "BGRA", 0, 1).convert("RGB")


@dataclass
class Silnik:
    """`with Silnik(folder, zalaczniki) as s:` → `s.otworz(...)`, potem `s.klatki(...)`."""

    folder: Path
    zalaczniki: tuple[Path, ...] = ()
    stop: Callable[[], bool] = lambda: False
    uwagi: list[str] = field(default_factory=list)
    z_czasu: bool = False  # scena rysuje dowolną chwilę od razu, bez przechodzenia wcześniejszych

    def __post_init__(self) -> None:
        self._proces: subprocess.Popen[bytes] | None = None
        self._gniazdo: socket.socket | None = None
        self._nr = 0

    # --- start i koniec
    def __enter__(self) -> Silnik:
        program = polecenie()
        self._strona = Strona(self.folder, self.zalaczniki)
        # Sieć według zasad piaskownicy: publiczne adresy przez pośrednika albo nic, gdy właściciel ją wyłączył.
        self._siec = (
            komputer_siec.Posrednik()
            if ustawienia().komputer_internet
            else komputer_siec.Posrednik(czy_wolno=lambda _: False)
        )
        self._strona.__enter__()
        self._siec.__enter__()
        try:
            with socket.create_server(("127.0.0.1", 0)) as nasluch:
                klucz = secrets.token_urlsafe(32)
                self._proces = subprocess.Popen(  # noqa: S603 - program z ustawień aplikacji
                    program,
                    env=_srodowisko(nasluch.getsockname()[1], klucz),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._gniazdo = self._polacz(nasluch, klucz)
        except BaseException:
            self.__exit__()
            raise
        return self

    def _polacz(self, nasluch: socket.socket, klucz: str) -> socket.socket:
        nasluch.settimeout(0.5)
        kres = time.monotonic() + START_S
        while time.monotonic() < kres:
            self._sprawdz()
            try:
                g, _ = nasluch.accept()
            except TimeoutError:
                continue
            g.settimeout(5)
            with suppress(OSError, ValueError, BladPamieci):
                w, _ = self._wiadomosc(g, 5)
                if secrets.compare_digest(str(w.get("klucz")), klucz):
                    g.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    return g
            g.close()
        raise BladPamieci("program, który rysuje sceny, nie wystartował. Spróbuj jeszcze raz")

    def __exit__(self, *_: object) -> None:
        if self._gniazdo is not None:
            with suppress(OSError):
                self._gniazdo.close()
        if (p := self._proces) is not None:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self._siec.zamknij()
        self._strona.__exit__()

    @property
    def pid(self) -> int:
        return self._proces.pid if self._proces else 0

    # --- praca
    def otworz(self, plik: str, szer: int, wys: int, skala: float = 1.0) -> None:
        w = self._polecenie(
            "otworz",
            WCZYTANIE_S * 2 + 10,
            adres=self._strona.adres(plik),
            host=self._strona.host,
            siec=f"127.0.0.1:{self._siec.port}",
            szer=szer,
            wys=wys,
            pasek=PASEK,
            skala=skala,
            skrypt=("globalThis.__podglad = true;" if skala < 1 else "") + SKRYPT,
            limit=WCZYTANIE_S * 1000,
        )
        self.z_czasu = bool(w.get("zCzasu"))

    def klatki(self, numery: Iterable[int], fps: int, opis_co: int = 0) -> Iterator[Klatka]:
        """Klatki o podanych numerach (rosnąco). Scena, która żyje własnym czasem, przechodzi też klatki pośrednie."""
        chce = sorted(set(numery))
        if not chce:
            return
        kolejne = [0, *chce] if self.z_czasu and chce[0] else chce if self.z_czasu else range(chce[-1] + 1)
        zbior = set(chce)
        kroki = [[n, n * 1000 / fps, n in zbior, bool(opis_co) and n in zbior and n % opis_co == 0] for n in kolejne]
        for i in range(0, len(kroki), PORCJA):
            self._nr += 1
            self._wyslij({"id": self._nr, "co": "klatki", "kroki": kroki[i : i + PORCJA]})
            while True:
                w, dane = self._odbierz(KLATKA_S)
                if "klatka" in w:
                    yield Klatka(w["klatka"], w["szer"], w["wys"], dane, w.get("teksty"))
                elif w.get("gotowe") == self._nr:
                    self._wynik(w)
                    break

    def _polecenie(self, co: str, czas: float, **pola: Any) -> dict[str, Any]:  # noqa: ANN401
        self._nr += 1
        self._wyslij({"id": self._nr, "co": co, **pola})
        while True:
            w, _ = self._odbierz(czas)
            if w.get("gotowe") == self._nr:
                return self._wynik(w)

    def _wynik(self, w: dict[str, Any]) -> dict[str, Any]:
        self.uwagi = [str(u) for u in w.get("uwagi") or []]
        self.uwagi += [f"nie ma pliku: {b}" for b in self._strona.brak if not any(b in u for u in self.uwagi)]
        self.uwagi += [f"sieć: {o}" for o in self._siec.odmowy if o not in self.uwagi][:5]
        if blad := w.get("blad"):
            reszta = "".join(f"\n- {u}" for u in self.uwagi[:15])
            raise BladPamieci(
                f"scena się nie narysowała: {blad}{reszta}\nPopraw kod sceny i sprawdź go przez film_kadry"
            )
        return w

    # --- gniazdo
    def _sprawdz(self) -> None:
        from openkamil import film

        if self.stop():
            raise film.Przerwany
        if self._proces is not None and self._proces.poll() is not None:
            raise BladPamieci(
                "program rysujący sceny się zamknął (najczęściej zabrakło mu pamięci). Zmniejsz scenę: mniejsze tekstury, "
                "mniej obiektów albo cieni, i sprawdź ją przez film_kadry"
            )

    def _wyslij(self, w: dict[str, Any]) -> None:
        assert self._gniazdo is not None  # noqa: S101
        try:
            self._gniazdo.sendall(json.dumps(w).encode() + b"\n")
        except OSError:
            self._sprawdz()
            raise BladPamieci("program rysujący sceny przestał odpowiadać. Spróbuj jeszcze raz") from None

    def _odbierz(self, czas: float) -> tuple[dict[str, Any], bytearray]:
        assert self._gniazdo is not None  # noqa: S101
        return self._wiadomosc(self._gniazdo, czas)

    def _wiadomosc(self, g: socket.socket, czas: float) -> tuple[dict[str, Any], bytearray]:
        a, b = struct.unpack(">II", self._bajty(g, 8, czas))
        w = json.loads(self._bajty(g, a, czas))
        return w, self._bajty(g, b, czas) if b else bytearray()

    def _bajty(self, g: socket.socket, ile: int, czas: float) -> bytearray:
        dane = bytearray(ile)
        widok, mam, kres = memoryview(dane), 0, time.monotonic() + czas
        g.settimeout(0.5)
        while mam < ile:
            try:
                n = g.recv_into(widok[mam:])
            except TimeoutError:
                self._sprawdz()
                if time.monotonic() > kres:
                    raise BladPamieci(
                        f"scena zawiesiła się: przez {round(czas)} s nie dała obrazu. Sprawdź, czy w kodzie nie ma pętli "
                        "bez końca albo obietnicy, która się nie kończy, i obejrzyj ją przez film_kadry"
                    ) from None
                continue
            except OSError:
                n = 0
            if not n:
                with suppress(subprocess.TimeoutExpired):
                    if self._proces is not None:
                        self._proces.wait(2)
                self._sprawdz()
                raise BladPamieci("program rysujący sceny się rozłączył. Spróbuj jeszcze raz")
            mam += n
        return dane


def polecenie() -> list[str]:
    u = ustawienia()
    if u.rysowanie_scen is None or not u.rysowanie_scen.is_file():
        raise BladPamieci(BEZ_SILNIKA)
    kod = [str(u.rysowanie_scen_kod)] if u.rysowanie_scen_kod else []
    return [str(u.rysowanie_scen), *kod, "--rysuj-scene"]


def _srodowisko(port: int, klucz: str) -> dict[str, str]:
    """Tylko to, czego potrzebuje sam program: żadnych kluczy ani adresów, które zna Kamil."""
    zostaje = ("HOME", "TMPDIR", "TEMP", "TMP", "PATH", "LANG", "USER", "LOGNAME", "SYSTEMROOT", "WINDIR", "USERPROFILE",
               "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "DISPLAY", "XDG_RUNTIME_DIR")  # fmt: skip
    return {
        **{k: os.environ[k] for k in zostaje if k in os.environ},
        "OPENKAMIL_SCENA_PORT": str(port),
        "OPENKAMIL_SCENA_KLUCZ": klucz,
    }
