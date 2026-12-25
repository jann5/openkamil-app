"""Praca człowieka w programie otwartym przez Kamila zostaje, gdy OpenKamil się zamyka albo aktualizuje.

Zakłada to sprawdz_instalacje.py, a wykonuje wbudowany Python zainstalowanej aplikacji:  kamil.exe skrypt sprawdz_notatnik.py
Zmienne: PROBA_FOLDER=<folder na pliki próby>, PROBA_WYNIKI=<folder na zdjęcia>, PROBA_CO=
  otworz   jako dziecko działającego serwera (PROBA_SERWER=<pid>) otwiera Notatnik i plik tekstowy tym samym kodem co
           narzędzia ekran_otworz_program i ekran_otworz_plik, w obu wpisuje tekst i czeka: programy otwarte przez Kamila
           mają żywego rodzica, tak jak u człowieka;
  sprawdz  po zamknięciu aplikacji: oba programy działają i w obu jest niezapisany tekst. Na końcu je zamyka.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from pathlib import Path

NOWY = "Lista zakupów: żółty ser"
DOPISANY = "Dopisane i niezapisane: "
ZAPISANE = "Oferta z wczoraj."
LIMIT_S = 900


class Zle(Exception):
    """Wynik próby inny, niż powinien być."""


def otworz(ekran, folder: Path, otwarte: list[dict]) -> None:  # noqa: ANN001 - moduł ekranu tego systemu
    """Dopisuje do `otwarte` każdy program od razu, żeby po błędzie było wiadomo, co zamknąć."""
    if ekran.pid_aplikacji("Notatnik"):
        raise Zle("Notatnik już działa, a próba pisze tylko we własnym oknie")
    plik = folder / "Oferta żółta.txt"
    plik.write_text(ZAPISANE, encoding="utf-8")
    for skad, start, tekst in (
        ("Notatnik", lambda: ekran.otworz_program("Notatnik"), NOWY),
        (plik.name, lambda: ekran.otworz_plik(plik), DOPISANY),
    ):
        start()
        pid = ekran.pid_aplikacji("Notatnik")
        if not pid:
            raise Zle(f"{skad}: okno się nie pokazało; {ekran.otwarte_okna()}")
        # Notatnik ze Sklepu trzyma wszystko w jednym oknie z kartami: widać wtedy tylko ostatnią.
        otwarte[:] = [o for o in otwarte if o["pid"] != pid] + [{"skad": skad, "pid": pid, "tekst": tekst}]
        if skad == plik.name and plik.stem not in ekran.drzewo(pid)[0]:
            raise Zle(f"{skad}: z przodu jest inne okno; {ekran.otwarte_okna()}")
        ekran.wpisz(tekst)
        if not ma_tekst(ekran, pid, tekst):
            raise Zle(f"{skad}: tekst nie wszedł do okna; {ekran.drzewo(pid)[0]}")
    if plik.read_text(encoding="utf-8") != ZAPISANE:
        raise Zle("tekst zapisał się w pliku, więc próba nic by nie pokazała")


def ma_tekst(ekran, pid: int, tekst: str) -> bool:  # noqa: ANN001
    return any(tekst in w.wartosc for w in ekran.drzewo(pid)[1])


def sprawdz(ekran, otwarte: list[dict], pidy: list[int]) -> list[str]:  # noqa: ANN001
    """Czego człowiekowi brakuje. Pusta lista: cała jego praca została."""
    braki = []
    for o in otwarte:
        if o["pid"] not in pidy:
            braki.append(f"{o['skad']}: program zniknął razem z niezapisanym tekstem")
        elif not ma_tekst(ekran, o["pid"], o["tekst"]):
            braki.append(f"{o['skad']}: program działa, ale niezapisanego tekstu nie ma")
    return braki


def czekaj_na_koniec(pid: int) -> None:
    """Do końca serwera, najwyżej LIMIT_S. Sama próba nie może trzymać plików aplikacji, gdy ta się aktualizuje."""
    import ctypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    if uchwyt := k.OpenProcess(0x00100000, False, pid):  # SYNCHRONIZE
        k.WaitForSingleObject(ctypes.c_void_p(uchwyt), LIMIT_S * 1000)


def main() -> int:
    from openkamil import procesy
    from openkamil.ekran import system

    ekran, folder = system.modul(), Path(os.environ["PROBA_FOLDER"])
    spis = folder / "otwarte.json"
    if os.environ["PROBA_CO"] == "otworz":
        otwarte: list[dict] = []
        try:
            otworz(ekran, folder, otwarte)
            wynik = {"otwarte": otwarte}
        except Exception as e:  # noqa: BLE001 - powód czyta próba, a nie człowiek w konsoli
            wynik = {"blad": f"{type(e).__name__}: {e}"}
            for o in otwarte:
                procesy.zakoncz(o["pid"])
        tymczasowy = spis.with_suffix(".tmp")
        tymczasowy.write_text(json.dumps(wynik, ensure_ascii=False), encoding="utf-8")
        tymczasowy.replace(spis)
        if "otwarte" in wynik:
            czekaj_na_koniec(int(os.environ["PROBA_SERWER"]))
        return 0
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    otwarte = json.loads(spis.read_text(encoding="utf-8"))["otwarte"]
    time.sleep(3)  # program zamykany chwilę po aplikacji też ma wyjść na jaw
    dzialaja = [o["pid"] for o in otwarte if o["pid"] in {x.pid for x in ekran.ws.okna()}]
    try:
        with contextlib.suppress(Exception):  # samo zdjęcie do dowodów
            ekran.zrzut(Path(os.environ["PROBA_WYNIKI"]) / f"{folder.name}.png", 1280)
        braki = sprawdz(ekran, otwarte, dzialaja)
    finally:
        for pid in dzialaja:
            procesy.zakoncz(pid)
    print("\n".join(braki) or f"zostały z niezapisanym tekstem: {', '.join(o['skad'] for o in otwarte)}")
    return 1 if braki else 0


if __name__ == "__main__":
    sys.exit(main())
