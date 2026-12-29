"""Pliki dołączone na stronie w przeglądarce Kamila, które mają dożyć kliknięcia człowieka.

Przeglądarka czyta plik z dysku dopiero przy wysyłaniu formularza, a „Zatwierdź” przychodzi czasem dni po końcu zlecenia
i po restarcie, gdy plików zlecenia już nie ma. Dlatego strona dostaje kopię: leży w folderze danych, poza plikami
zleceń, więc żadna rozmowa jej nie widzi. Kopia czeka razem z kartą zgody i znika po jej rozstrzygnięciu. Sama kopia
pilnuje też, żeby wyszło dokładnie to, co człowiek zatwierdził, a nie plik poprawiony później."""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import threading
import time
from pathlib import Path

from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

KATALOG = "strona-pliki"  # w przechowywanie.CZEKAJACE_NA_ZGODE
NARZEDZIE = "przegladarka_zatwierdz_klik"
BEZ_KARTY_S = (
    24 * 3600
)  # plik na stronie, o którą nikt jeszcze nie zapytał: formularz bywa kończony w następnej rozmowie
PO_WYKONANIU_S = 15 * 60  # strona może go jeszcze wgrywać albo zapytać drugi raz
_OPIS = "opis.json"
_zamek = threading.RLock()


def _korzen() -> Path:
    return ustawienia().katalog_danych.resolve() / KATALOG


def _opisy() -> dict[str, dict]:
    wynik = {}
    for f in _korzen().glob(f"*/{_OPIS}"):
        try:
            wynik[f.parent.name] = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            wynik[f.parent.name] = {}
    return wynik


def _zapisz(numer: str, opis: dict) -> None:
    f = _korzen() / numer / _OPIS
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(opis, ensure_ascii=False), "utf-8")
    tmp.replace(f)


def _plik(numer: str, opis: dict) -> Path:
    return _korzen() / numer / "plik" / Path(str(opis.get("nazwa") or "-")).name


def przygotuj(plik: Path, karta: str, dokument: object) -> Path:
    """Kopia pliku dla strony otwartej na `karta`; `dokument` odróżnia ją od innych stron na tej samej karcie."""
    posprzataj()
    numer = secrets.token_hex(8)
    folder = _korzen() / numer
    opis = {"karta": karta, "dokument": dokument, "nazwa": plik.name, "kiedy": time.time()}
    cel = _plik(numer, opis)
    try:
        _korzen().mkdir(mode=0o700, parents=True, exist_ok=True)
        folder.mkdir(mode=0o700)
        cel.parent.mkdir(mode=0o700)
        shutil.copyfile(plik, cel)
        os.chmod(cel, 0o600)
        with _zamek:
            _zapisz(numer, opis)
    except OSError as e:
        shutil.rmtree(folder, ignore_errors=True)
        raise BladPamieci(
            f"nie udało się przygotować pliku „{plik.name}” do dołączenia ({e.strerror or e}); nic nie dołączono. Zwykle "
            "brakuje miejsca na dysku: powiedz o tym człowiekowi albo dołącz mniejszy plik"
        ) from e
    return cel


def niepotrzebny(kopia: Path) -> None:
    """Na stronie nie było pola na ten plik."""
    shutil.rmtree(kopia.parent.parent, ignore_errors=True)


def do_karty(karta: str, dokument: object, w_polach: list[str]) -> list[str]:
    """Numery kopii dołączonych na tej stronie, dla karty zgody. Kopii pliku, który dalej stoi w polu strony, już nie ma:
    błąd teraz, a nie po kliknięciu człowieka."""
    with _zamek:
        tutaj = {n: o for n, o in _opisy().items() if o.get("karta") == karta and dokument in (None, o.get("dokument"))}
        sa = {n: o for n, o in tutaj.items() if _plik(n, o).is_file()}
        nazwy = {o["nazwa"] for o in sa.values()}
        if brak := sorted({o.get("nazwa") for o in tutaj.values()} & set(w_polach) - nazwy):
            raise BladPamieci(
                f"plik „{brak[0]}” na tej stronie jest już nieaktualny, bo poprzednia karta z nim została zamknięta. Dołącz "
                "go jeszcze raz (przegladarka_dolacz_plik) i dopiero wtedy przygotuj kartę"
            )
        for n, o in sa.items():
            _zapisz(n, o | {"do": None})  # nowa karta: czas liczy się od nowa
    return sorted(sa)


def czego_brakuje(cel: dict) -> bool:
    """Karta była zrobiona z plikiem, którego już nie ma: klik wysłałby pustą stronę błędu."""
    return not all(any((_korzen() / Path(str(n)).name / "plik").glob("*")) for n in cel.get("pliki") or ())


def _trzymane() -> set[str]:
    from openkamil import szkice

    return {n for a in szkice.czekajace_argumenty(NARZEDZIE) for n in _numery(a)}


def _numery(argumenty: dict) -> list[str]:
    cel = argumenty.get("cel")
    return [str(n) for n in cel.get("pliki") or ()] if isinstance(cel, dict) else []


def po_karcie(argumenty: list[dict], *, wykonana: bool, zamknieta: bool) -> None:
    """Karta rozstrzygnięta. Wykonana: strona ma jeszcze chwilę na wgranie pliku. Odrzucona albo wygasła: plik znika od
    razu. Nieudana: formularz dalej stoi na stronie i można go poprawić, więc plik zostaje jak przed kartą."""
    numery = {n for a in argumenty for n in _numery(a)}
    if not numery or not (wykonana or zamknieta):
        return
    do = time.time() + (PO_WYKONANIU_S if wykonana else 0)
    with _zamek:
        for n, o in _opisy().items():
            if n in numery:
                _zapisz(n, o | {"do": do})
    if wykonana:
        t = threading.Timer(PO_WYKONANIU_S + 1, posprzataj)
        t.daemon = True
        t.start()
    posprzataj()


def posprzataj() -> None:
    """Zostaje to, na co czeka karta, i to, co dopiero dołączono. Po usuniętym pliku na dobę zostaje sama nazwa, żeby
    następna karta z tej samej strony wiedziała, że trzeba go dołączyć jeszcze raz."""
    if not _korzen().is_dir():
        return
    try:
        trzymane = _trzymane()
    except Exception:  # noqa: BLE001 - nie wiadomo, na co czeka karta: posprząta następnym razem
        log.warning("pliki na stronach: nie wiadomo, które czekają", exc_info=True)
        return
    teraz = time.time()
    with _zamek:
        for n, o in _opisy().items():
            if n in trzymane:
                continue
            do = o.get("do")
            if do is not None and teraz < do:
                continue
            if teraz - float(o.get("kiedy") or 0) > BEZ_KARTY_S:
                shutil.rmtree(_korzen() / n, ignore_errors=True)
            elif do is not None:
                shutil.rmtree(_korzen() / n / "plik", ignore_errors=True)
