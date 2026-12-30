"""Wejście: `openkamil serwer` (API + bot), `openkamil migruj` (schemat bazy), `openkamil podlacz slack|ai` (kreatory),
`openkamil brama` (bramka hostingu: kontener na gościa)."""

import argparse
import sys
import threading
from pathlib import Path

import uvicorn

from openkamil.config import Ustawienia, ustawienia
from openkamil.przyczyna_startu import z_przyczyna

# Katalog repozytorium (src/openkamil/__main__.py -> repo). W obrazie Dockera to /app. W spakowanym programie aplikacji
# na komputer (PyInstaller) migracje leżą w katalogu rozpakowanych zasobów.
KORZEN = Path(getattr(sys, "_MEIPASS", "")) if hasattr(sys, "_MEIPASS") else Path(__file__).resolve().parents[2]


def migruj() -> None:
    from alembic import command
    from alembic.config import Config

    ustawienia().katalog_danych.mkdir(parents=True, exist_ok=True)
    cfg = Config()
    cfg.set_main_option("script_location", str(KORZEN / "migrations"))
    cfg.set_main_option("sqlalchemy.url", ustawienia().url_bazy.replace("%", "%%"))  # configparser
    command.upgrade(cfg, "head")


def _pilnuj_rodzica() -> None:
    """Aplikacja na komputer: gdy aplikacja (proces rodzica) zniknie, także po awarii, serwer kończy pracę."""
    import os
    import time

    rodzic = os.getppid()

    if sys.platform == "win32":
        # Windows nie przepina sierot do innego rodzica: czekamy, aż proces aplikacji się zakończy.
        import ctypes

        from openkamil import zamykanie

        jadro = ctypes.windll.kernel32
        uchwyt = jadro.OpenProcess(0x00100000, False, rodzic)  # SYNCHRONIZE
        if not uchwyt:  # nie da się pilnować rodzica: serwer działa dalej, aplikacja zatrzyma go przy zamknięciu
            return

        def pilnuj() -> None:
            jadro.WaitForSingleObject(uchwyt, 0xFFFFFFFF)  # INFINITE
            zamykanie.popros()
    else:

        def pilnuj() -> None:
            while os.getppid() == rodzic:
                time.sleep(2)
            os._exit(0)

    threading.Thread(target=pilnuj, daemon=True, name="rodzic").start()


def _rusz_prace(u: Ustawienia) -> None:
    """Wszystko, co Kamil robi sam z siebie: zlecenia z kolejki, stałe zadania, komunikatory i połączone urządzenia.
    Nowa rzecz działająca w tle rusza tutaj, bo komputer, który jest tylko oknem innego, nie może robić nic."""
    from openkamil.kanaly.slack_lokalny import menedzer
    from openkamil.kolejka import kolejka

    # Zlecenia z bazy: kilka naraz i wznowienie tych, które przerwał restart. Rusza przed komunikatorami, żeby żadne
    # zlecenie nie ominęło kolejki; zlecenia czekają, aż ich komunikator się zarejestruje.
    kolejka().start()
    from openkamil.rutyny import aplikacja
    from openkamil.rutyny.harmonogram import harmonogram

    # Stałe zadania i przypomnienia „W aplikacji”: działają także bez Slacka i Teams (wynik czeka w aplikacji).
    aplikacja.zarejestruj(u.katalog_danych / "praca")

    # Rutyny o stałej porze („codziennie o 9 wyślij mi raport”): zegar wkłada je do kolejki bez pytania osoby.
    harmonogram().start()
    if u.brama_sekret is None:
        from openkamil.rutyny.zaczep import zaczep

        zaczep().start()  # zadania ruszane sygnałem z innego programu (webhook); bez nich nie łączy się nigdzie
    from openkamil.przechowywanie import porzadki_w_tle

    # Raz na dobę: surowe zapisy starsze niż ustawione dni znikają, wiedza z nich zostaje w pamięci (pamięć nie wygasa).
    porzadki_w_tle().start()
    if sys.platform == "linux":
        from openkamil import komputer_linux

        komputer_linux.posprzataj(u.katalog_danych, 0)  # katalogi programów Kamila przerwanych restartem serwera
    elif sys.platform == "win32":
        from openkamil import komputer, komputer_windows

        def przygotuj_komputer() -> None:
            komputer_windows.posprzataj(u.katalog_danych, 0)
            komputer.dostepny()  # pierwsza próba dopisuje uprawnienia i trwa kilka sekund: lepiej teraz niż w rozmowie

        threading.Thread(target=przygotuj_komputer, name="komputer-przygotuj", daemon=True).start()
    # Slack z .env (serwer zespołu) albo podłączony w aplikacji; Kamil wykonuje zlecenia na koncie AI człowieka.
    menedzer().start()
    from openkamil.kanaly import slack_biurko, teams_biurko

    slack_biurko.pilnuj()  # zakładka główna w Slacku odświeża się, gdy coś się zmieni
    teams_biurko.pilnuj()  # to samo z kartą Biurka w rozmowie prywatnej w Teams
    # E-mail: Kamil czyta swoją skrzynkę i odpisuje w wątku, gdy w aplikacji włączono kanał (bez ustawień czeka).
    from openkamil.kanaly.email_kanal import email_kanal

    email_kanal().start()
    # Sparowane telefony: Kamil łączy się z przekaźnikiem i odbiera od nich zlecenia.
    if u.brama_sekret is None:
        from openkamil.kanaly.slack_centrala import centrala
        from openkamil.telefon import telefony

        telefony().start()
        if (urzadzenia := telefony().urzadzenia) is not None:  # None, gdy łączenie urządzeń jest wyłączone
            urzadzenia.start()
        # Komputery w domu, z którymi ten jest połączony. None, gdy funkcja jest wyłączona (drugi_komputer/).
        from openkamil.drugi_komputer import uslugi as komputery

        if (moj_laptop := komputery.laptop()) is not None:
            moj_laptop.start()
        # Slack dodany przyciskiem „Dodaj do Slacka”: wiadomości przychodzą z centrali przez przekaźnik.
        # Teams dodane przyciskiem „Dodaj do Teams”: na tym samym połączeniu z pokojem, więc dołącza, zanim ono ruszy.
        from openkamil.kanaly.teams_centrala import teams_centrala

        teams = teams_centrala()
        centrala().start()
        teams.start()
        # Telegram podłączony w aplikacji (token bota z @BotFather): Kamil sam pyta Telegram o nowe wiadomości.
        from openkamil.kanaly.telegram_lokalny import menedzer as telegram

        telegram().start()
        # Discord podłączony w aplikacji (token prywatnego bota z Developer Portal): Kamil sam łączy się z Gateway.
        from openkamil.kanaly.discord_lokalny import menedzer as discord

        discord().start()


@z_przyczyna
def serwer(host: str, port: int) -> None:
    import os
    from logging.config import dictConfig

    from openkamil.logi import konfiguracja_uvicorna

    dictConfig(konfiguracja_uvicorna())  # od początku, żeby kłopoty przy starcie też miały datę
    z_aplikacja = os.environ.get("OPENKAMIL_PILNUJ_RODZICA") == "1"
    if z_aplikacja and sys.platform == "win32":
        from openkamil import zamykanie

        zamykanie.wlacz()  # przed wszystkim, co uruchamia programy
    if z_aplikacja:
        _pilnuj_rodzica()
    u = ustawienia()
    u.katalog_danych.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        from openkamil import windows

        windows.wlacz(u.katalog_danych)
    from openkamil import epoka_rozmow, klucz_serwera, kopia_danych, pamiec_md

    klucz_serwera.przy_starcie()  # serwer bez klucza do haseł albo z cudzym nie rusza i niczego nie zmienia
    kopia_danych.napraw()  # uszkodzony plik z danymi: wraca ostatnia dobra kopia
    kopia_danych.przed_migracja(KORZEN / "migrations")  # aktualizacja zmieni bazę: najpierw kopia
    with kopia_danych.zmiana_ukladu(KORZEN / "migrations"):
        migruj()
    kopia_danych.po_przywroceniu()  # przed kolejką i zegarem, żeby nic ze starej kopii nie poszło drugi raz
    epoka_rozmow.przy_starcie()  # po nim, żeby telefon poznał, że rozmowy na komputerze pochodzą ze starszej kopii
    pamiec_md.wlacz_kopie()  # kopia pamięci w plikach .md (katalog danych, folder pamiec/) po każdej zmianie

    from openkamil.urzadzenia import okno

    kamil_tutaj = okno.tryb() is None  # inaczej pracuje na innym komputerze, a tu jest tylko jego okno
    if kamil_tutaj:
        _rusz_prace(u)
    else:
        okno.pilnuj_konta()
    from openkamil import narzedzia
    from openkamil.app import api

    if host in ("127.0.0.1", "localhost", "0.0.0.0", ""):  # noqa: S104 (tylko porównanie)
        # Programy AI na tym komputerze łączą się z narzędziami Kamila (pamięć, procedury, katalog) pod tym adresem.
        narzedzia.ustaw_adres(f"http://127.0.0.1:{port}")
    from openkamil.projekty import bramka

    if kamil_tutaj:
        threading.Thread(target=bramka.przy_starcie, name="projekty-start", daemon=True).start()
    from openkamil.zmiany_rozmow import zmiany

    # `zmiany.zamknij`: okno czekające na zmiany rozmów nie wstrzymuje zamknięcia.
    if z_aplikacja and sys.platform == "win32":
        zamykanie.uruchom(api, przy_koncu=zmiany.zamknij, host=host, port=port, log_config=konfiguracja_uvicorna())
        return

    class Serwer(uvicorn.Server):
        def handle_exit(self, sig, frame) -> None:
            zmiany.zamknij()
            super().handle_exit(sig, frame)

    serwer = Serwer(uvicorn.Config(api, host=host, port=port, log_config=konfiguracja_uvicorna()))
    try:
        serwer.run()
    except KeyboardInterrupt:
        pass
    if not serwer.started:
        sys.exit(3)  # jak uvicorn.run: nie wstał, np. zajęty port


def main() -> None:
    p = argparse.ArgumentParser(prog="openkamil")
    sub = p.add_subparsers(dest="polecenie", required=True)
    s = sub.add_parser("serwer")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    sub.add_parser("migruj")
    br = sub.add_parser(
        "brama", help="bramka hostingu: kontener z Kamilem dla każdego gościa (tylko na naszym serwerze)"
    )
    br.add_argument("--host", default="127.0.0.1")
    br.add_argument("--port", type=int, default=8080)
    k = sub.add_parser("podlacz", help="podepnij Kamila do Slacka albo konta AI (kreator krok po kroku)")
    k.add_argument("kanal", choices=["slack", "teams", "ai"])
    pol = sub.add_parser("polacz", help="kod QR i link do rozmowy z Kamilem, gdy działa na Twoim własnym serwerze")
    pol.add_argument("--json", action="store_true", help=argparse.SUPPRESS)  # dla instalatora
    sk = sub.add_parser("skrypt", help=argparse.SUPPRESS)  # komputer Kamila: plik startowy w piaskownicy
    sk.add_argument("plik")
    a = p.parse_args()
    if a.polecenie == "skrypt":
        from openkamil.komputer import wykonaj_plik

        wykonaj_plik(a.plik)
    elif a.polecenie == "polacz":
        from openkamil.polacz_w_terminalu import polacz

        raise SystemExit(polacz(a.json))
    elif a.polecenie == "migruj":
        migruj()
    elif a.polecenie == "brama":
        from openkamil.logi import konfiguracja_uvicorna

        uvicorn.run(
            "openkamil.brama:utworz_brame",
            factory=True,
            host=a.host,
            port=a.port,
            proxy_headers=False,
            log_config=konfiguracja_uvicorna(),  # bez ?kod= z linku dostępu w dzienniku
        )
    elif a.polecenie == "podlacz":
        if a.kanal == "teams":
            raise SystemExit(
                "Teams podłączasz w aplikacji OpenKamil: Ustawienia → Komunikatory → Microsoft Teams → „Dodaj do Teams”."
            )
        if a.kanal == "ai":
            from openkamil.podlaczenie_ai import podlacz_ai

            raise SystemExit(0 if podlacz_ai() else 1)
        from openkamil.podlaczenie import podlacz_slack

        raise SystemExit(0 if podlacz_slack() else 1)
    else:
        serwer(a.host, a.port)


if __name__ == "__main__":
    main()
