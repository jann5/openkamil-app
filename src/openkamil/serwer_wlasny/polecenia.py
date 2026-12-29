"""Polecenie `openkamil` na maszynie człowieka. Kody wyjścia: 0 dobrze, 1 coś nie wyszło, 2 złe wywołanie, 130 przerwane."""

from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from openkamil.serwer_wspolny import klucz_danych
from openkamil.serwer_wspolny.centrala import BladSieci
from openkamil.serwer_wspolny.kontener import BladDockera, Kontener
from openkamil.serwer_wspolny.obraz import ZlyObraz

from . import wydanie
from .instalator import ZNANE, Instalator, Zmiana, klopot, sprawdz_czy_docker_dziala, stan_po_starcie
from .maszyna import Klopot, Maszyna, dane
from .skrzynka import Skrzynka, ZlyKod
from .terminal import m, mow, ustaw_jezyk

PO_ANGIELSKU = {
    "connect": "polacz",
    "logs": "logi",
    "update": "aktualizuj",
    "backup": "kopia",
    "restore": "przywroc",
    "uninstall": "odinstaluj",
}
CZAS_KOPII_S = 4 * 3600
CZEKAM_NA_SIEC_S = 15  # tyle po starcie Kamil dostaje na połączenie z openkamil.com


class Przerwano(BaseException):
    """Ctrl+C albo zamykany system. Nie Exception, żeby żaden `except` po drodze tego nie zjadł."""


def _przerwij(*_: object) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # drugie Ctrl+C nie przerywa sprzątania
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Przerwano


def _przerywalne() -> None:
    """Zerwane SSH nie przerywa zmiany, a Ctrl+C i zamykany system cofają ją do końca."""
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGINT, _przerwij)
    signal.signal(signal.SIGTERM, _przerwij)


def _pomoc() -> str:
    return m(
        """openkamil: Kamil na tym serwerze

  status                 czy działa, czy jest połączony, czy jest nowsza wersja
  polacz                 kod QR i link do połączenia telefonu albo przeglądarki
  logi [-f]              dziennik; -f pokazuje na bieżąco
  start | stop | restart
  aktualizuj             nowsza wersja; gdy nie wstanie, wraca poprzednia
  kopia [PLIK]           kopia danych do pliku
  przywroc PLIK [--klucz PLIK]
                         dane z kopii; obecne zostają obok
  odinstaluj             usuwa Kamila, dane zostają
  odinstaluj --razem-z-danymi""",
        """openkamil: Kamil on this server

  status                 is it running and connected, is there a newer version
  connect                QR code and link to connect a phone or a browser
  logs [-f]              log; -f follows it
  start | stop | restart
  update                 newer version; if it does not start, the previous one comes back
  backup [FILE]          copy of the data to a file
  restore FILE [--klucz KEYFILE]
                         data from a backup; the current data is kept aside
  uninstall              removes Kamil, keeps the data
  uninstall --razem-z-danymi
                         removes Kamil together with the data""",
    )


# --- instalacja ---------------------------------------------------------------------------------------------------------
def instaluj(maszyna: Maszyna, wejscie=None) -> int:
    """Kod jednorazowy przychodzi pierwszą linią wejścia; pusta linia znaczy instalację bez okna."""
    kod = (wejscie or sys.stdin).readline(200).strip()
    inst = Instalator(maszyna)
    if kod:
        try:
            skrzynka = Skrzynka(inst.c, kod)
            skrzynka.zajmij()
        except ZlyKod as e:
            _powiedz_o_kodzie(e.powod)
            return 2
        except BladSieci:
            mow(
                "Nie udało się połączyć z openkamil.com. Sprawdź internet i spróbuj jeszcze raz.",
                "Could not reach openkamil.com. Check the internet connection and try again.",
                blad=True,
            )
            return 1
        inst.skrzynka = skrzynka
    _przerywalne()
    powod = "inny"
    try:
        inst.instaluj(Path(sys.argv[0]))
        _uprzedz_o_starcie()
        if inst.skrzynka is None:
            powod = ""
            return _polacz(maszyna)
        para = inst.sparuj()
        doszlo = inst.skrzynka.zakoncz(
            "polaczony",
            nazwa=platform.node()[:40],
            adres=para["adres"],
            wazne_do=para["wazne_do"],
            wersja=_wersja(maszyna),
        )
        powod = ""
        if not doszlo:  # okno zamknięte albo skrzynka wygasła: Kamil działa, więc parujemy tutaj
            return _polacz(maszyna)
        mow(
            "\nGotowe. Kamil działa i czeka w oknie OpenKamil.",
            "\nDone. Kamil is running and waiting in the OpenKamil window.",
        )
        return 0
    except Klopot as e:
        powod = e.powod
        mow("\n" + e.pl, "\n" + e.en, blad=True)
        return 1
    except (Przerwano, KeyboardInterrupt):
        powod = "przerwano"
        mow(
            "\nPrzerwane. Możesz uruchomić to jeszcze raz, zacznie od tego, co już jest.",
            "\nInterrupted. You can run this again, it will continue from what is already here.",
            blad=True,
        )
        _cofnij(maszyna)
        return 130
    finally:
        if powod and inst.skrzynka:
            inst.skrzynka.zakoncz("blad", powod=powod, najdluzej_s=20)
        elif not powod:
            _pozegnanie()


def _powiedz_o_kodzie(powod: str) -> None:
    pl, en = {
        "zuzyty": ("Ten kod był już użyty.", "This code has already been used."),
        "wygasl": ("Ten kod wygasł, działa przez 15 minut.", "This code has expired, it works for 15 minutes."),
    }.get(powod, ("Ten kod nie działa.", "This code does not work."))
    mow(
        f"{pl} Weź nowe polecenie z okna OpenKamil. Niczego tu nie zmieniłem.",
        f"{en} Get a new command from the OpenKamil window. Nothing was changed here.",
        blad=True,
    )


def _uprzedz_o_starcie() -> None:
    if shutil.which("systemctl"):
        a = ["systemctl", "is-enabled", "docker.service", "docker.socket"]
        r = subprocess.run(a, stdin=subprocess.DEVNULL, capture_output=True)
        if b"enabled" not in r.stdout.split():
            mow(
                "Docker nie włącza się tu sam po restarcie komputera, więc Kamil też nie wstanie. "
                "Żeby wstawał: sudo systemctl enable docker",
                "Docker does not start by itself after a reboot here, so neither will Kamil. "
                "To change that: sudo systemctl enable docker",
            )


def _pozegnanie() -> None:
    mow(
        "Na tym serwerze masz polecenie openkamil: status, polacz, logi, aktualizuj, kopia, stop, start, odinstaluj.\n"
        "Prąd, internet i kopie zapasowe są po Twojej stronie. Kopię robi: sudo openkamil kopia",
        "This server now has the openkamil command: status, connect, logs, update, backup, stop, start, uninstall.\n"
        "Power, internet and backups are up to you. To make a backup: sudo openkamil backup",
    )


def _cofnij(maszyna: Maszyna) -> None:
    """Przerwana w połowie zmiana: poprzednia wersja wraca od razu, a nie dopiero przy następnym poleceniu."""
    if maszyna.stan.get("aktualizacja") and maszyna.stan.get("obraz"):
        mow("Wracam do poprzedniej wersji.", "Going back to the previous version.")
        Zmiana(maszyna).cofnij()


# --- codzienne ----------------------------------------------------------------------------------------------------------
def _wersja(maszyna: Maszyna) -> str:
    return str(maszyna.stan.get("wersja") or "")


def _uruchom(a: list[str]) -> int:
    return subprocess.run(a).returncode


def _polacz(maszyna: Maszyna) -> int:
    k = maszyna.kontener()
    terminal = ["--tty"] if sys.stdout.isatty() else []
    return _uruchom([k.program, "exec", *terminal, k.nazwa, "openkamil", "polacz"])


def _status(maszyna: Maszyna) -> int:
    k = maszyna.kontener()
    sprawdz_czy_docker_dziala(k)
    wstawal = k.stan() == "wstaje"
    stan, wersja = stan_po_starcie(k), _wersja(maszyna)
    pl, en = {
        "dziala": ("działa", "running"),
        "wstaje": (
            "dalej się uruchamia. Sprawdź za minutę: sudo openkamil status",
            "still starting. Check again in a minute: sudo openkamil status",
        ),
        "stoi": ("zatrzymany (sudo openkamil start)", "stopped (sudo openkamil start)"),
        "brak": ("nie ma go (sudo openkamil start)", "missing (sudo openkamil start)"),
        "zly_klucz": ("nie wstaje: klucz nie pasuje do danych", "not starting: the key does not match the data"),
        "pada": ("nie może się uruchomić (sudo openkamil logi)", "keeps failing (sudo openkamil logs)"),
    }.get(stan, ("nie odpowiada (sudo openkamil logi)", "not responding (sudo openkamil logs)"))
    mow(f"Kamil {wersja}: {pl}", f"Kamil {wersja}: {en}")
    if maszyna.stan.get("aktualizacja"):
        mow(
            "Ostatnia aktualizacja została przerwana. Dokończy to: sudo openkamil start",
            "The last update was interrupted. To recover: sudo openkamil start",
        )
    polaczony = False
    if stan == "dziala":
        with contextlib.suppress(BladDockera, ValueError, KeyError):
            do = time.monotonic() + (CZEKAM_NA_SIEC_S if wstawal else 0)
            while (siec := k.w_srodku("lacznosc"))["urzadzen"] and not siec["polaczony"] and time.monotonic() < do:
                time.sleep(1)
            polaczony = siec["polaczony"]
            if siec["urzadzen"]:
                mow(
                    f"Urządzenia: {siec['urzadzen']}, "
                    + ("jest połączenie" if polaczony else "brak połączenia z openkamil.com"),
                    f"Devices: {siec['urzadzen']}, " + ("connected" if polaczony else "no connection to openkamil.com"),
                )
            else:
                polaczony = True  # nie ma z kim się łączyć: to nie awaria
                mow("Urządzenia: żadne (sudo openkamil polacz)", "Devices: none (sudo openkamil connect)")
            if not k.w_srodku("polaczone")["ai"]:
                mow("Konto AI: niepołączone, zrobisz to w OpenKamil", "AI account: not connected, do it in OpenKamil")
        with contextlib.suppress(BladDockera, ValueError, KeyError):
            if not k.w_srodku("programy")["dziala"]:
                _bez_programow(maszyna.stan.get("apparmor") == "unconfined")
    with contextlib.suppress(BladSieci, ZlyObraz, OSError):
        w = wydanie.najnowsze(Instalator(maszyna).c, dane("podpisujacy"), maszyna.stan["numer"], maszyna.robocze)
        if w.numer > maszyna.stan["numer"]:
            mow(
                f"Jest nowsza wersja {w.wersja}: sudo openkamil aktualizuj",
                f"Version {w.wersja} is out: sudo openkamil update",
            )
    mow(
        f"Dane: wolumen Dockera {k.wolumen}. Klucz do haseł: {k.klucz}",
        f"Data: Docker volume {k.wolumen}. Password key: {k.klucz}",
    )
    return 0 if stan == "dziala" and polaczony else 1


def _bez_programow(bez_profilu: bool) -> None:
    """Czego Kamil tu nie zrobi, dlaczego i jak to zmienić."""
    if bez_profilu:
        mow(
            "Programy i strony: Kamil ich tu nie uruchomi, bo ten system nie przyjął naszego profilu AppArmor. Co zrobić: "
            "zainstaluj pakiet apparmor (Ubuntu i Debian: sudo apt install apparmor), potem sudo openkamil restart",
            "Programs and pages: Kamil cannot run them here, because this system did not accept our AppArmor profile. "
            "What to do: install the apparmor package (Ubuntu and Debian: sudo apt install apparmor), then "
            "sudo openkamil restart",
        )
        return
    mow(
        "Programy i strony: Kamil ich tu nie uruchomi, bo ten system nie pozwala zamknąć ich w osobnym miejscu. Co "
        "zrobić: sudo openkamil restart. Gdy to nie pomoże, sprawdź sysctl user.max_user_namespaces: zero znaczy, że "
        "system tego zabrania",
        "Programs and pages: Kamil cannot run them here, because this system does not allow closing them in a separate "
        "space. What to do: sudo openkamil restart. If that does not help, check sysctl user.max_user_namespaces: zero "
        "means the system forbids it",
    )


def _start(maszyna: Maszyna) -> int:
    maszyna.zablokuj()
    k = maszyna.kontener()
    if maszyna.stan.get("aktualizacja"):
        if not Zmiana(maszyna).cofnij():
            raise klopot(BladDockera("start"))
    elif not maszyna.stan.get("obraz"):
        raise _bez_kamila()
    elif k.stan() == "brak":
        k.uruchom(maszyna.stan["obraz"])
    else:
        k.docker("start", k.nazwa)
    mow("Kamil się uruchamia.", "Kamil is starting.")
    return 0


def _bez_kamila() -> Klopot:
    return Klopot(
        "inny",
        "Nie ma tu Kamila. Zainstalujesz go: curl -fsSL https://openkamil.com/serwer.sh | bash",
        "Kamil is not installed here. To install: curl -fsSL https://openkamil.com/serwer.sh | bash",
    )


def _stop(maszyna: Maszyna) -> int:
    maszyna.zablokuj()
    maszyna.kontener().zatrzymaj()
    mow("Kamil zatrzymany. Włączysz go: sudo openkamil start", "Kamil stopped. To start it: sudo openkamil start")
    return 0


def _restart(maszyna: Maszyna) -> int:
    maszyna.zablokuj()
    k = maszyna.kontener()
    przed = maszyna.stan.get("apparmor")
    if maszyna.stan.get("obraz") and not maszyna.stan.get("aktualizacja"):
        maszyna.zamkniecia(k)  # właściciel mógł właśnie doinstalować to, czego brakowało
    if maszyna.stan.get("apparmor") != przed:
        k.usun()  # kontener trzyma profil, z którym powstał; dane są w wolumenie
    else:
        k.zatrzymaj()
    maszyna.zwolnij()
    return _start(maszyna)


def _logi(maszyna: Maszyna, na_biezaco: bool) -> int:
    k = maszyna.kontener()
    return _uruchom([k.program, "logs", "--tail", "200", *(["--follow"] if na_biezaco else []), k.nazwa])


def _aktualizuj(maszyna: Maszyna) -> int:
    maszyna.zablokuj()
    if not maszyna.stan.get("obraz") and not maszyna.narzedzia.is_file():
        raise _bez_kamila()
    _przerywalne()
    try:
        nowe = Instalator(maszyna).aktualizuj()
    except Przerwano:
        mow("\nPrzerwane.", "\nInterrupted.", blad=True)
        _cofnij(maszyna)
        return 130
    if nowe:  # blokada puszcza przy zamianie programu, a nowe narzędzia wezmą ją same
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        os.execv(sys.executable, [sys.executable, "-I", nowe, "aktualizuj"])
    return 0


# --- kopie --------------------------------------------------------------------------------------------------------------
def _czynnosc(k: Kontener, co: str, obraz: str, wejscie=None, wyjscie=None) -> dict:
    """W działającym Kamilu, a gdy stoi, obok niego."""
    with k.czynnosc(co, None if k.stan() == "dziala" and co != "odtworz" else obraz) as a:
        r = subprocess.run(
            a,
            stdin=wejscie or subprocess.DEVNULL,
            stdout=wyjscie or subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=CZAS_KOPII_S,
        )
        if r.returncode:
            raise BladDockera((r.stderr.decode("utf-8", "replace").strip().splitlines() or [""])[-1][:60])
    return {} if wyjscie else json.loads(r.stdout)


def _zla_kopia(powod: str) -> Klopot:
    pl, en = {
        "malo_dysku": ("Za mało miejsca na dysku.", "Not enough disk space."),
        "nowsza_kopia": (
            "Ta kopia jest z nowszej wersji Kamila. Najpierw: sudo openkamil aktualizuj",
            "This backup is from a newer Kamil. First run: sudo openkamil update",
        ),
        "zla_kopia": ("Ten plik nie jest całą kopią Kamila.", "This file is not a complete Kamil backup."),
    }.get(powod, (f"Nie wyszło ({powod}).", f"It did not work ({powod})."))
    return Klopot("inny", pl, en)


def _kopia(maszyna: Maszyna, gdzie: str | None) -> int:
    maszyna.zablokuj()
    if not (obraz := maszyna.stan.get("obraz")):
        raise _bez_kamila()
    cel = Path(gdzie or time.strftime("openkamil-kopia-%Y-%m-%d-%H%M.tar.gz")).absolute()
    if cel.exists() or not cel.parent.is_dir():
        raise Klopot("inny", f"Nie zapiszę do {cel}: plik już jest albo nie ma folderu.", f"Cannot write to {cel}.")
    k = maszyna.kontener()
    mow("Robię kopię i sprawdzam, czy da się ją otworzyć.", "Making a backup and checking that it opens.")
    try:
        fd = os.open(cel, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        with os.fdopen(fd, "r+b") as f:
            _czynnosc(k, "kopia", obraz, wyjscie=f)
            f.seek(0)
            _czynnosc(k, "sprawdz", obraz, wejscie=f)
            os.fsync(f.fileno())
            if (uid := os.environ.get("SUDO_UID", "")).isdigit():  # kopia ma należeć do człowieka, nie do roota
                os.fchown(f.fileno(), int(uid), int(os.environ.get("SUDO_GID", "-1")))
    except BaseException as e:
        cel.unlink(missing_ok=True)
        if isinstance(e, OSError):
            raise _zla_kopia("malo_dysku" if e.errno == 28 else type(e).__name__) from None
        if isinstance(e, BladDockera):
            raise _zla_kopia(e.powod) from None
        raise
    mow(
        f"Gotowe: {cel} ({cel.stat().st_size >> 20} MB)\n"
        "To są Twoje rozmowy, pamięć i pliki, niezaszyfrowane. Przenieś je na inny komputer albo dysk.\n"
        f"Hasła w kopii otwiera tylko klucz {k.klucz}. Zapisz go raz, osobno od kopii.\n"
        "Kopia nie ma logowania do AI ani połączonych urządzeń.",
        f"Done: {cel} ({cel.stat().st_size >> 20} MB)\n"
        "It holds your conversations, memory and files, unencrypted. Move it to another computer or disk.\n"
        f"Passwords inside open only with the key {k.klucz}. Save it once, separately from the backup.\n"
        "The backup has no AI sign-ins and no connected devices.",
    )
    return 0


def _przywroc(maszyna: Maszyna, plik: str, klucz: str | None) -> int:
    """Kopia wchodzi do nowego wolumenu. Obecny znika z drogi dopiero, gdy Kamil wstał na nowym, i nie jest kasowany."""
    maszyna.zablokuj()
    if not (obraz := maszyna.stan.get("obraz")) or maszyna.stan.get("aktualizacja"):
        raise _bez_kamila()
    stary = maszyna.kontener()
    do_hasel = klucz_danych.odczytaj(Path(klucz) if klucz else stary.klucz)
    if do_hasel is None:
        raise Klopot(
            "brak_klucza", "Nie mogę odczytać klucza (ma mieć 32 bajty).", "Cannot read the key (it must be 32 bytes)."
        )
    nazwa = f"openkamil-dane-{int(time.time())}"
    nowy_klucz = maszyna.katalog / f"klucz-{nazwa}"
    klucz_danych.zapisz(nowy_klucz, do_hasel)
    nowy, ruszony = maszyna.kontener(wolumen=nazwa, klucz=nowy_klucz), False
    _przerywalne()
    mow("Sprawdzam i rozpakowuję kopię.", "Checking and unpacking the backup.")
    try:
        nowy.przygotuj()
        with open(plik, "rb") as f:
            wynik = _czynnosc(nowy, "odtworz", obraz, wejscie=f)
        mow("Uruchamiam Kamila na tych danych.", "Starting Kamil with this data.")
        ruszony = True
        nowy.uruchom(obraz)
        zmiana = Zmiana(maszyna)
        zmiana.k = nowy
        if not zmiana._wstal():
            raise BladDockera(nowy.stan())
    except BaseException as e:
        if ruszony:
            nowy.usun()
            stary.uruchom(obraz)
        if nazwa in nowy._lista("volume", "ls"):
            nowy.docker("volume", "rm", nazwa)
        nowy_klucz.unlink(missing_ok=True)
        mow(
            "Nic się nie zmieniło: Kamil ma te dane, co przedtem.",
            "Nothing changed: Kamil has the same data as before.",
            blad=True,
        )
        if isinstance(e, OSError):
            raise Klopot("inny", f"Nie mogę odczytać {plik}.", f"Cannot read {plik}.") from None
        if isinstance(e, BladDockera) and e.powod == "zly_klucz":
            raise Klopot(
                "brak_klucza",
                "Ten klucz nie pasuje do kopii. Podaj klucz z tamtego serwera: --klucz PLIK",
                "This key does not match the backup. Give the key from that server: --klucz KEYFILE",
            ) from None
        if isinstance(e, BladDockera):
            raise _zla_kopia(e.powod) from None
        raise
    maszyna.stan.update(wolumen=nazwa, klucz=nowy_klucz.name)
    maszyna.stan.setdefault("odlozone", []).append([stary.wolumen, stary.klucz.name])
    maszyna.zapisz_stan()
    mow(
        f"Gotowe: Kamil ma dane z {wynik['czas'][:10]}. Połącz go od nowa: sudo openkamil polacz\n"
        f"Poprzednie dane leżą w wolumenie {stary.wolumen}. Gdy nie będą potrzebne: docker volume rm {stary.wolumen}",
        f"Done: Kamil has the data from {wynik['czas'][:10]}. Connect it again: sudo openkamil connect\n"
        f"The previous data is in the volume {stary.wolumen}. When you no longer need it: docker volume rm {stary.wolumen}",
    )
    return 0


# --- koniec -------------------------------------------------------------------------------------------------------------
def _odinstaluj(maszyna: Maszyna, z_danymi: bool) -> int:
    maszyna.zablokuj()
    if z_danymi:
        slowo = m("usuwam", "delete")
        mow(
            f"To skasuje na zawsze rozmowy, pamięć, pliki i klucz Kamila. Żeby potwierdzić, wpisz: {slowo}",
            f"This permanently deletes Kamil’s conversations, memory, files and key. To confirm, type: {slowo}",
        )
        try:
            with open("/dev/tty") as t:
                zgoda = t.readline().strip() == slowo
        except OSError:
            zgoda = False
        if not zgoda:
            mow("Niczego nie usunąłem.", "Nothing was deleted.")
            return 1
    maszyna.odinstaluj(z_danymi)
    if z_danymi:
        mow("Kamil i jego dane usunięte. Docker został.", "Kamil and its data are gone. Docker was left in place.")
    else:
        mow(
            f"Kamil usunięty. Dane zostały w {maszyna.katalog} i wolumenie {maszyna.kontener().wolumen}: ponowna instalacja "
            "je znajdzie. Docker też został.",
            f"Kamil removed. Its data is still in {maszyna.katalog} and the volume {maszyna.kontener().wolumen}: installing "
            "again will find it. Docker was left in place too.",
        )
    return 0


def main(argv: list[str]) -> int:
    co, reszta = PO_ANGIELSKU.get(argv[0], argv[0]) if argv else "", argv[1:]
    maszyna = Maszyna()
    if co == "instaluj" and len(reszta) <= 1:
        ustaw_jezyk(reszta[0] if reszta else None)
        return instaluj(maszyna)
    wywolania = {
        ("status", 0): lambda: _status(maszyna),
        ("polacz", 0): lambda: _polacz(maszyna),
        ("logi", 0): lambda: _logi(maszyna, False),
        ("start", 0): lambda: _start(maszyna),
        ("stop", 0): lambda: _stop(maszyna),
        ("restart", 0): lambda: _restart(maszyna),
        ("aktualizuj", 0): lambda: _aktualizuj(maszyna),
        ("kopia", 0): lambda: _kopia(maszyna, None),
        ("kopia", 1): lambda: _kopia(maszyna, reszta[0]),
        ("przywroc", 1): lambda: _przywroc(maszyna, reszta[0], None),
        ("odinstaluj", 0): lambda: _odinstaluj(maszyna, False),
    }
    if (co, reszta) == ("logi", ["-f"]):
        zrob = lambda: _logi(maszyna, True)  # noqa: E731
    elif (co, reszta) == ("odinstaluj", ["--razem-z-danymi"]):
        zrob = lambda: _odinstaluj(maszyna, True)  # noqa: E731
    elif co == "przywroc" and len(reszta) == 3 and reszta[1] == "--klucz":
        zrob = lambda: _przywroc(maszyna, reszta[0], reszta[2])  # noqa: E731
    elif reszta and reszta[0].startswith("-") or not (zrob := wywolania.get((co, len(reszta)))):
        print(_pomoc())
        return 0 if co in ("", "pomoc", "help", "-h", "--help") else 2
    if not maszyna.nasza:
        mow(_bez_kamila().pl, _bez_kamila().en, blad=True)
        return 1
    try:
        return zrob()
    except Klopot as e:
        mow(e.pl, e.en, blad=True)
    except ZNANE as e:
        mow(klopot(e).pl, klopot(e).en, blad=True)
    except (Przerwano, KeyboardInterrupt):
        return 130
    return 1
