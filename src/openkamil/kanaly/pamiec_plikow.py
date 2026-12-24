"""Pliki, które ludzie przysłali w rozmowie, pamiętane także po ponownym uruchomieniu OpenKamil.

Telegram i Teams nie dają botowi historii rozmowy, a Discord daje ją osobno, więc kanał sam pamięta, jaki plik przyszedł
i skąd go pobrać. Bez zapisu na dysku zlecenie wznowione po restarcie wracało bez swojego pliku. Zapisujemy opis pliku
i adres do pobrania, nie treść: zaszyfrowane kluczem danych aplikacji (adres z Teams sam otwiera plik), prawa tylko dla
właściciela, najwyżej na `czas_s`. Gdy adres szybko wygasa (Teams), obok leży kopia pliku, tak długo jak jego
opis. Folder sprzątają „Przechowywanie danych” i „Usuń moje dane”.

Dysk jest dodatkiem: gdy zapis się nie uda, pliki dalej są w pamięci i praca idzie dalej."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import weakref
from collections.abc import Callable, Iterable
from dataclasses import asdict
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger(__name__)

FOLDER = "pliki-rozmow"
AAD = b"openkamil-pliki-rozmow"
WOLNE_MIEJSCE = 2 * 1024**3  # tyle dysku zostaje człowiekowi; przy mniejszym zapasie nie odkładamy kopii
_wszystkie: weakref.WeakSet[PamiecPlikow] = weakref.WeakSet()


class PamiecPlikow[T]:
    """`typ`: dataclass z polem `czas` (kiedy przyszedł, sekundy) i samymi prostymi wartościami."""

    def __init__(self, nazwa: str, typ: type[T], czas_s: float, ile: int, kopie_razem: int = 0):
        self.nazwa = re.sub(r"[^\w-]", "_", nazwa)
        self.typ = typ
        self.czas_s = czas_s
        self.ile = ile
        self.kopie_razem = kopie_razem  # bajty; najstarsze kopie ustępują nowym (`typ` ma wtedy pole `adres`)
        self._pliki: list[T] | None = None  # None: jeszcze nieodczytane z dysku
        self._blokada = threading.Lock()
        _wszystkie.add(self)

    def dodaj(self, nowe: Iterable[T]) -> None:
        nowe = list(nowe)
        if not nowe:
            return
        with self._blokada:
            self._pliki = self._wazne()[-self.ile :] + nowe
            self._zapisz()

    def usun(self, ktore: Callable[[T], bool]) -> None:
        """Np. pliki z wiadomości, którą człowiek usunął: następne zlecenie już ich nie dostanie."""
        with self._blokada:
            przed = self._wazne()
            zostaja = [p for p in przed if not ktore(p)]
            if len(zostaja) < len(przed):
                self._pliki = zostaja
                self._zapisz()

    def lista(self) -> list[T]:
        """Od najstarszego, bez plików starszych niż `czas_s`."""
        with self._blokada:
            return self._wazne()

    def zapomnij(self) -> None:
        with self._blokada:
            self._pliki = []
            try:
                self._plik().unlink(missing_ok=True)
                shutil.rmtree(self._folder_kopii(), ignore_errors=True)
            except OSError:
                log.warning("pliki rozmów: nie udało się usunąć zapisu %s", self.nazwa, exc_info=True)

    # --- kopie -------------------------------------------------------------------------------------------------------
    def kopia(self, adres: str) -> Path | None:
        p = self._kopia(adres)
        return p if p.is_file() else None

    def zapisz_kopie(self, adres: str, tresc: bytes) -> None:
        """Kopia pliku, który jest na liście. Bez miejsca na dysku albo po usunięciu wiadomości: nic nie zapisuje."""
        with self._blokada:
            if len(tresc) > self.kopie_razem or all(p.adres != adres for p in self._wazne()):  # type: ignore[attr-defined]
                return
            p = self._kopia(adres)
            tmp = p.with_suffix(".tmp")
            try:
                p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if shutil.disk_usage(p.parent).free < WOLNE_MIEJSCE + len(tresc):
                    log.warning("pliki rozmów: mało miejsca na dysku, nie odkładam kopii")
                    return
                if not self._sprzataj_kopie(p, len(tresc)):
                    return  # nowsze pliki zajmują całe miejsce na kopie
                with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                    f.write(tresc)
                os.replace(tmp, p)
            except OSError:
                log.warning("pliki rozmów: nie udało się odłożyć kopii", exc_info=True)
                tmp.unlink(missing_ok=True)

    def posprzataj(self) -> None:
        """Kopie plików, których czas minął, gdy w rozmowie nic nowego nie przyszło."""
        with self._blokada:
            self._sprzataj_kopie()

    def _folder_kopii(self) -> Path:
        return self._plik().with_suffix(".kopie")

    def _kopia(self, adres: str) -> Path:
        return self._folder_kopii() / hashlib.sha256(adres.encode()).hexdigest()

    def _sprzataj_kopie(self, nowa: Path | None = None, rozmiar: int = 0) -> bool:
        """Zostają kopie plików z listy, od najnowszych, dopóki mieszczą się w limicie. `nowa`: kopia, która zaraz
        powstanie; zwraca, czy jest dla niej miejsce."""
        if not self.kopie_razem or not self._folder_kopii().is_dir():
            return False
        zostaja: set[Path] = set()
        wolne = self.kopie_razem
        try:
            for p in reversed(self._wazne()):
                k = self._kopia(p.adres)  # type: ignore[attr-defined]
                if k in zostaja or not (k == nowa or k.is_file()):
                    continue
                ile = rozmiar if k == nowa else k.stat().st_size
                if ile <= wolne:
                    wolne -= ile
                    zostaja.add(k)
            for k in self._folder_kopii().iterdir():
                if k not in zostaja:
                    k.unlink(missing_ok=True)
        except OSError:
            log.warning("pliki rozmów: nie udało się posprzątać kopii %s", self.nazwa, exc_info=True)
        return nowa in zostaja

    # --- dysk --------------------------------------------------------------------------------------------------------
    def _plik(self) -> Path:
        from openkamil.config import ustawienia

        return Path(ustawienia().katalog_danych) / FOLDER / f"{self.nazwa}.dane"

    def _wazne(self) -> list[T]:
        if self._pliki is None:
            self._pliki = self._wczytaj()
        granica = time.time() - self.czas_s
        return [p for p in self._pliki if p.czas >= granica]  # type: ignore[attr-defined]

    def _wczytaj(self) -> list[T]:
        from openkamil.bazy.polaczenia import _klucz

        try:
            surowe = base64.b64decode(self._plik().read_bytes())
            wpisy = json.loads(AESGCM(_klucz()).decrypt(surowe[:12], surowe[12:], AAD))
            return [self.typ(**w) for w in wpisy]
        except FileNotFoundError:
            return []
        except Exception:  # noqa: BLE001  (inny klucz, uszkodzony plik, starszy układ: zlecenie idzie dalej)
            log.warning("pliki rozmów: zapisu %s nie da się odczytać, zaczynam od nowa", self.nazwa, exc_info=True)
            return []

    def _zapisz(self) -> None:
        from openkamil.bazy.polaczenia import _klucz

        self._sprzataj_kopie()
        try:
            p = self._plik()
            p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            nonce = secrets.token_bytes(12)
            tresc = json.dumps([asdict(x) for x in self._pliki or []], ensure_ascii=False).encode()  # type: ignore[call-overload]
            tmp = p.with_suffix(".tmp")
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(base64.b64encode(nonce + AESGCM(_klucz()).encrypt(nonce, tresc, AAD)))
            os.replace(tmp, p)
        except Exception:  # noqa: BLE001  (plik jest w pamięci; zlecenie idzie dalej)
            log.warning("pliki rozmów: nie udało się zapisać %s", self.nazwa, exc_info=True)


def posprzataj() -> None:
    for p in list(_wszystkie):
        p.posprzataj()


def zapomnij_wszystko() -> None:
    """„Usuń moje dane”: także z pamięci działającej aplikacji."""
    zapomnij_kanal("")


def zapomnij_kanal(kanal: str) -> None:
    """Odłączony komunikator: jego pliki znikają z pamięci i z dysku, także gdy bot akurat nie działał."""
    from openkamil.config import ustawienia

    for p in list(_wszystkie):
        if p.nazwa.startswith(kanal):
            p.zapomnij()
    for zapis in (Path(ustawienia().katalog_danych) / FOLDER).glob(f"{kanal}*"):
        try:
            shutil.rmtree(zapis) if zapis.is_dir() else zapis.unlink(missing_ok=True)
        except OSError:
            log.warning("pliki rozmów: nie udało się usunąć zapisu %s", zapis.name, exc_info=True)
