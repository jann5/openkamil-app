"""Interfejs adaptera dostawcy i uruchamianie procesu CLI."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from openkamil import pamiec_procesow, procesy, straznik
from openkamil.siec_firmowa import ukryj

from . import uzycie
from .accounts import NA_WINDOWS, Account, AccountError, AccountStore
from .events import Event, error_event

log = logging.getLogger("openkamil.providers")

_URL = re.compile(r"https?://\S+")


def redact(text: str, limit: int = 500) -> str:
    """Wyjście CLI do logów i Slacka: adresy logowania i długie ciągi podobne do tokenów są ukryte."""
    text = _URL.sub("<adres>", ukryj(text))
    text = re.sub(r"[A-Za-z0-9_\-\.]{32,}", "<ukryte>", text)
    return text[-limit:]


USTAP_CO_S = 0.25  # co ile pytamy działający program, czy ma ustąpić miejsca (RunRequest.ustap)


class Busy(Exception):
    """Konto ma już działające zadanie (jedno zadanie naraz na konto, żeby nie wypalić okna limitu)."""


class DopiskiNaZywo(Protocol):
    """Dopiski osoby w trakcie pracy (openkamil.sterowanie.Sterowanie), widziane od strony procesu programu AI."""

    def podlacz(self, wyslij: Callable[[str, str], None]) -> None: ...
    def potwierdz(self, id_: object) -> bool: ...
    def koniec_tury(self) -> bool: ...
    def odlacz(self) -> None: ...


class _Wejscie:
    """Wejście działającego programu AI: pierwsze polecenie i dopiski po nim, po jednej linii, bez przeplatania."""

    def __init__(self, proc: subprocess.Popen):
        self._proc = proc
        self._lock = threading.Lock()
        self._zamkniete = False
        self._po_pierwszym = threading.Event()  # dopiski dopiero po poleceniu startowym

    def pierwsze(self, tresc: str, zamknij: bool) -> None:
        try:
            with self._lock:
                self._proc.stdin.write(tresc)
                self._proc.stdin.flush()
        except (OSError, ValueError):  # proces skończył się wcześniej (np. brak logowania): błąd przyjdzie na stdout
            zamknij = True
        finally:
            self._po_pierwszym.set()
        if zamknij:
            self.zamknij()

    def pisz(self, linia: str) -> None:
        self._po_pierwszym.wait(120)
        with self._lock:
            if self._zamkniete or self._proc.poll() is not None:
                raise OSError("program AI już nie przyjmuje wiadomości")
            self._proc.stdin.write(linia)
            self._proc.stdin.flush()

    def zamknij(self) -> None:
        with self._lock:
            if self._zamkniete:
                return
            self._zamkniete = True
            try:
                self._proc.stdin.close()
            except (OSError, ValueError):
                pass


@dataclass
class Status:
    logged_in: bool
    identity: str | None = None  # e-mail lub nazwa, jeśli CLI podaje; nigdy token
    method: str | None = None
    expires_at: str | None = None  # kiedy logowanie wygaśnie, jeśli CLI podaje
    detail: str = ""
    # False: program dostawcy nie odpowiedział (przekroczony czas, padł, nieczytelny wynik). To nie znaczy „wylogowany”.
    sprawdzone: bool = True


def _bez_odpowiedzi(dostawca: str, e: Exception) -> Status:
    log.warning("stan konta %s: nie udało się sprawdzić (%s)", dostawca, type(e).__name__)
    return Status(False, detail=f"status nie powiódł się: {type(e).__name__}", sprawdzone=False)


@dataclass
class RunRequest:
    prompt: str
    cwd: str
    # Stałe reguły pracy jako prompt systemowy (tylko u dostawców z obsluguje_system; inni dostają je w prompcie).
    system: str | None = None
    model: str | None = None
    effort: str | None = None  # wysiłek myślowy (poziom z katalogu modeli dostawcy), np. "high"
    native_session: str | None = None  # sesja natywna tego dostawcy do wznowienia
    mcp_url: str | None = None  # nasz serwer MCP (4 narzędzia)
    mcp_tools: tuple[str, ...] = ("shell", "read_file", "edit_file", "message")
    mcp_token: str | None = None  # krótkotrwały token tego jednego zadania (nie klucz bramki)
    max_seconds: int = 900
    # Czytanie internetu (wyszukiwanie i otwieranie stron) narzędziami dostawcy. Tylko do odczytu: bez powłoki i plików.
    internet: bool = False
    # Obrazy dołączone do polecenia: ścieżki gotowych kopii JPG/PNG w katalogu pracy (obrazy.na_start). Bierze je tylko
    # dostawca z przyjmuje_obrazy; inni dostają w poleceniu nazwy plików do otwarcia narzędziem.
    obrazy: tuple[str, ...] = ()
    workdir_state: dict = field(default_factory=dict)
    # Proces CLI tego zadania ruszył: kolejka zleceń trzyma go, żeby „Zatrzymaj” zatrzymało tylko to jedno zlecenie.
    przy_starcie: Callable[[subprocess.Popen], None] | None = field(default=None, repr=False, compare=False)
    # Dopiski osoby w trakcie pracy: dostawca z `na_zywo` dostaje je od razu na wejście działającego procesu.
    dopiski: DopiskiNaZywo | None = field(default=None, repr=False, compare=False)
    # Pomocnik zlecenia, które już ma miejsce na koncie: własne miejsca liczy pomocnicy.MIEJSCA, więc nie zajmuje
    # miejsca konta (inaczej zlecenie czekałoby samo na siebie).
    pomocnik: bool = False
    # Tylko obraz (grafika.py): program dostaje narzędzie do tworzenia obrazów i żadnego innego. Bierze to dostawca z
    # `robi_obrazy`.
    grafika: bool = False
    # Tu trafiają adresy, które model otworzył wbudowanym narzędziem dostawcy (odnosniki.py).
    otwarte: list[str] = field(default_factory=list, repr=False, compare=False)
    # Id sesji, gdy tylko program je poda: zlecenie z kolejki wraca do niej także po restarcie w środku przebiegu.
    przy_sesji: Callable[[str], None] | None = field(default=None, repr=False, compare=False)
    # Odciski różnych wywołań wbudowanych narzędzi dostawcy: po nich widać, że długa praca nie stoi w miejscu.
    wywolania: set[int] = field(default_factory=set, repr=False, compare=False)
    # Pytane w trakcie przebiegu: True, gdy ma teraz ustąpić miejsca krótkiej prośbie. Proces kończy się jak po limicie
    # czasu, więc wykonawca wraca potem do tej samej sesji.
    ustap: Callable[[], bool] | None = field(default=None, repr=False, compare=False)
    # Wołane, gdy model użył pierwszego narzędzia: dostawca przyjął logowanie, praca naprawdę ruszyła.
    przy_pracy: Callable[[], None] | None = field(default=None, repr=False, compare=False)


class ProviderAdapter(ABC):
    name: str = ""
    # Czy CLI przyjmuje dopisek do promptu systemowego (Claude: --append-system-prompt, Codex: developer_instructions)
    obsluguje_system = False
    # Czy CLI dostaje obrazy z RunRequest.obrazy razem z poleceniem (model widzi je od pierwszej tury)
    przyjmuje_obrazy = False
    robi_obrazy = False  # umie `RunRequest.grafika`
    # Czy dostawca ma własne czytanie internetu (`RunRequest.internet`). Bez niego zostają narzędzia Kamila: jego
    # przeglądarka i komputer, a model dowiaduje się o tym z kontekstu.
    czyta_internet = True
    # Czy CLI przyjmuje kolejne wiadomości użytkownika w trakcie pracy i potwierdza, że je wziął (Claude Code:
    # --input-format stream-json z --replay-user-messages). Inni dostają dopiski w wyniku narzędzia Kamila albo w dalszym
    # ciągu sesji.
    na_zywo = False
    # Czy CLI chowa narzędzia MCP przed modelem (model musi je sam wyszukać). Taki dostawca dostaje w instrukcji ich spis.
    narzedzia_odroczone = False
    # Pierwsze zdanie tego spisu: jak w tym programie woła się narzędzie i skąd wziąć jego pola
    menu_logowania = ""  # program pyta najpierw o sposób logowania: tytuł i pierwsza pozycja, którą Kamil zatwierdza
    naglowek_spisu = ""
    # Czy każdy tekst to cała wiadomość, a ostatnia jest odpowiedzią (wcześniejsze to komunikaty o postępie)
    cale_wiadomosci = False
    # Program tylko w wersji pobranej przez Kamila (innej, znalezionej na komputerze, nasze połączenie nie obsłuży)
    wlasny_program = False
    # Ile bajtów wyniku narzędzia program podaje modelowi, zanim go sam utnie; resztę model bierze częściami
    # (wynik_w_czesciach.py). None: program przyjmuje całe wyniki.
    limit_wyniku: int | None = None
    # Co ma włączyć administrator firmy, gdy blokuje ten program (błąd „policy”); pełne zdanie bez kropki
    zgoda_administratora = ""
    # CLI, które musi działać w osobnym kontenerze, bo nie ma zmiennej katalogu stanu (patrz AccountStore)
    needs_container_isolation = False
    # Ile zleceń naraz na jednym koncie (każde w osobnym procesie i sesji CLI). Dostawca, którego CLI czyta wspólny plik
    # konfiguracji z katalogu konta, ma tu 1. Zmienia to `ustaw_rownolegle` (ustawienie aplikacji).
    rownolegle_max = 4
    rownolegle = 2
    # Komunikaty na stderr, które oznaczają brak logowania. CLI potrafią się wtedy zawiesić na czekaniu
    # na logowanie (zaobserwowane: `agy -p` bez logowania nie kończy się sam), więc przerywamy proces.
    stderr_auth = re.compile(
        r"not logged in|not signed in|authentication required|please sign in|sign in again|log ?in again|unauthori[sz]ed",
        re.I,
    )

    def __init__(self, store: AccountStore, executable: list[str] | None = None):
        self.store = store
        self.exe = executable or [self.default_binary()]
        self._locks: dict[str, threading.BoundedSemaphore] = {}
        self._procs: dict[str, set[subprocess.Popen]] = {}
        self._guard = threading.Lock()

    # --- do zaimplementowania przez dostawcę -------------------------------------------------
    @abstractmethod
    def default_binary(self) -> str: ...
    @abstractmethod
    def login_args(self) -> list[str]: ...
    @abstractmethod
    def logout_args(self) -> list[str]: ...
    @abstractmethod
    def status_args(self) -> list[str]: ...
    @abstractmethod
    def parse_status(self, rc: int, out: str) -> Status: ...
    @abstractmethod
    def run_args(self, req: RunRequest, acct: Account) -> list[str]: ...
    @abstractmethod
    def parse_line(self, line: str) -> list[Event]: ...

    def polecenie(self, args: list[str]) -> list[str]:
        """Pełne polecenie dla wszystkiego poza logowaniem. Domyślnie sam program dostawcy."""
        return self.exe + args

    def login_args_local(self) -> list[str]:
        """Logowanie na komputerze, na którym człowiek ma przeglądarkę: CLI otwiera ją samo i kończy po powrocie na adres
        lokalny, bez żadnego kodu. Domyślnie to samo co `login_args` (Claude)."""
        return self.login_args()

    def models_args(self) -> list[str] | None:
        """Argumenty CLI, które wypisują katalog modeli. None: CLI nie ma katalogu."""
        return None

    def parse_models(self, out: str) -> list[dict] | None:  # noqa: ARG002  (hak, domyślnie brak katalogu)
        """Katalog z wyjścia CLI: [{slug, nazwa, opis, domyslny_wysilek, wysilki: [{id, opis}]}], w kolejności CLI.
        `zapisany`: wpis tylko dla wcześniej zapisanego wyboru, nie do pokazania na liście."""
        return None

    def usage_args(self) -> list[str] | None:
        """Polecenie CLI pokazujące limit planu (grok usage, agy usage). None, gdy CLI nie ma."""
        return None

    def okna_limitu(self, acct: Account) -> list[dict] | None:  # noqa: ARG002  (hak, domyślnie brak)
        """Okna limitu planu odczytane bez wydawania limitu (format jak w uzycie.py). None: program ich nie podaje."""
        return None

    def prepare(self, req: RunRequest, acct: Account) -> None:  # noqa: B027  (hak, domyślnie pusty)
        """Miejsce na pliki zlecenia (`plik_przebiegu`): zasady, lista dozwolonych narzędzi, konfiguracja MCP. Do argumentów
        idą same ścieżki: Windows przyjmuje najwyżej 32 767 znaków całego polecenia, a program dostawcy w postaci .cmd
        tylko 8191, więc nic, co rośnie z liczbą narzędzi albo zasad, nie może tam trafić (pilnuje tego
        tests/providers/test_dlugosc_polecenia.py)."""

    def extra_env(self, acct: Account) -> dict[str, str]:
        return {}

    def run_env(self, req: RunRequest) -> dict[str, str]:
        return {}

    def run_stdin(self, req: RunRequest) -> str | None:  # noqa: ARG002  (hak, domyślnie nic)
        """Polecenie dla wejścia standardowego CLI. None: wejście zamknięte, polecenie w argv.

        Argumenty zostają tylko tam, gdzie CLI nie czyta stdin: system ogranicza ich długość (Linux 128 KB na jeden,
        Windows 32 KB razem), więc wklejona umowa zatrzymałaby zlecenie, a na wspólnym komputerze każdy widzi je w `ps`.
        """
        return None

    def wiadomosc_na_zywo(self, id_: str, tekst: str) -> str:  # noqa: ARG002  (hak dostawców z na_zywo)
        """Linia na wejście działającego CLI z dopiskiem `tekst`; CLI odda `id_` w zdarzeniu „dopisek”, gdy go weźmie."""
        raise NotImplementedError

    @staticmethod
    def steruje_na_zywo(ad: ProviderAdapter, req: RunRequest) -> bool:
        return ad.na_zywo and req.dopiski is not None

    def katalog_procesu(self, req: RunRequest, acct: Account) -> str:  # noqa: ARG002  (hak)
        """Katalog, w którym rusza program. Domyślnie katalog pracy zlecenia; dostawca, którego program sam bierze
        stamtąd cudze reguły i serwery, dostaje własny pusty katalog."""
        return req.cwd

    @staticmethod
    def pusty_katalog(acct: Account) -> str:
        """Własny pusty katalog konta: najmniejsze repozytorium, jakie programy uznają, więc nie szukają reguł i serwerów
        także w katalogach nad nim."""
        katalog = acct.root / "pusty"
        for d in ("objects", "refs"):
            (katalog / ".git" / d).mkdir(parents=True, exist_ok=True, mode=0o700)
        if not (glowa := katalog / ".git" / "HEAD").exists():
            tmp = glowa.with_name(f".{uuid.uuid4().hex}")  # od razu cały plik: inne zlecenie tego konta może go czytać
            tmp.write_text("ref: refs/heads/main\n", encoding="utf-8", newline="")
            os.replace(tmp, glowa)
        return str(katalog)

    def cleanup(self, req: RunRequest, acct: Account) -> None:  # noqa: ARG002
        """Sprzątanie plików zlecenia (np. konfiguracji MCP z tokenem zadania)."""
        for plik in req.workdir_state.pop("pliki", []):
            Path(plik).unlink(missing_ok=True)

    @staticmethod
    def plik_przebiegu(req: RunRequest, acct: Account, nazwa: str, tresc: str, katalog: Path | None = None) -> str:
        """Plik tylko dla tego przebiegu, czytelny tylko dla właściciela; znika w `cleanup`. W nazwie losowy znacznik, bo na
        jednym koncie może pracować kilka zleceń naraz. `{}` w nazwie to miejsce na znacznik."""
        katalog = katalog or acct.root / "run"
        katalog.mkdir(mode=0o700, exist_ok=True)
        plik = katalog / nazwa.format(uuid.uuid4().hex)
        fd = os.open(plik, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        req.workdir_state.setdefault("pliki", []).append(str(plik))
        with open(fd, "w", encoding="utf-8", newline="") as f:
            f.write(tresc)
        return str(plik)

    # --- wspólne ---------------------------------------------------------------------------
    def _env(self, acct: Account) -> dict[str, str]:
        return self.store.env_for(acct, self.extra_env(acct))

    def login_argv(self) -> list[str]:
        return self.exe + self.login_args()

    def login_env(self, acct: Account) -> dict[str, str]:
        return self.store.do_logowania(acct, self._env(acct))

    def _krotkie(self, args: list[str], env: dict[str, str], cwd: str, timeout: int) -> subprocess.CompletedProcess:
        """Krótkie pytanie do programu dostawcy (stan, zużycie, modele). Po czasie: `subprocess.TimeoutExpired`."""
        opcje = {"env": env, "cwd": cwd, "text": True, "encoding": "utf-8", "errors": "replace"}
        if NA_WINDOWS:  # po czasie musi zejść całe drzewo: potomek trzymający wyjście zawiesiłby Kamila na zawsze
            return procesy.wykonaj(self.polecenie(args), timeout, **opcje)
        return subprocess.run(  # noqa: S603  (argv z adaptera, bez powłoki, środowisko z allowlisty)
            self.polecenie(args),
            capture_output=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            **AccountStore.opcje_procesu(),
            **opcje,
        )

    def status(self, acct: Account, timeout: int = 30) -> Status:
        try:
            p = self._krotkie(self.status_args(), self._env(acct), str(acct.home), timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            return _bez_odpowiedzi(self.name, e)
        return self.parse_status(p.returncode, ukryj((p.stdout or "") + (p.stderr or "")))

    def status_komputera(self, timeout: int = 30) -> Status:
        """Czy człowiek ma na tym komputerze własne, zalogowane CLI (domyślna konfiguracja, bez naszych katalogów kont).
        Pyta samo CLI o status; nie dotyka poświadczeń. Tylko dla dostawców dozwolonych w `SYSTEM_DOZWOLONY`."""
        try:
            p = self._krotkie(self.status_args(), self.store.system_env(self.name), str(self.store.base), timeout)
        except (OSError, subprocess.TimeoutExpired, AccountError) as e:
            return _bez_odpowiedzi(self.name, e)
        return self.parse_status(p.returncode, ukryj((p.stdout or "") + (p.stderr or "")))

    def usage_text(self, acct: Account, timeout: int = 30) -> str | None:
        args = self.usage_args()
        if not args:
            return None
        try:
            p = self._krotkie(args, self._env(acct), str(acct.home), timeout)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return redact(p.stdout or p.stderr, 2000)

    def _wyjscie(self, acct: Account, args: list[str], timeout: int) -> str:
        """Stdout krótkiego polecenia na koncie; pusty, gdy program nie odpowiedział."""
        try:
            p = self._krotkie(args, self._env(acct), str(acct.home), timeout)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return p.stdout or ""

    def models(self, acct: Account, timeout: int = 60) -> list[dict] | None:
        """Modele i poziomy wysiłku, jakie CLI daje temu kontu. Uruchamia CLI w środowisku konta, bez czytania poświadczeń."""
        args = self.models_args()
        if not args:
            return None
        try:
            p = self._krotkie(args, self._env(acct), str(acct.home), timeout)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if p.returncode != 0:
            return None
        return self.parse_models(p.stdout or "")

    def logout(self, acct: Account, timeout: int = 30) -> Status:
        """Wylogowanie przez samo CLI (unieważnia poświadczenie u dostawcy tam, gdzie CLI to robi)."""
        self._krotkie(self.logout_args(), self._env(acct), str(acct.home), timeout)
        return self.status(acct, timeout)

    def ustaw_rownolegle(self, n: int) -> None:
        """Nowe miejsca obowiązują dla kont, które jeszcze nie pracowały w tym procesie (bez podmiany w trakcie)."""
        self.rownolegle = max(1, min(int(n), self.rownolegle_max))

    def miejsca(self) -> int:
        return max(1, min(self.rownolegle, self.rownolegle_max))

    def stop(self, acct: Account) -> bool:
        """Zatrzymuje wszystkie zlecenia tego konta."""
        with self._guard:
            procs = [p for p in self._procs.get(acct.root.as_posix(), ()) if p.poll() is None]
        for p in procs:
            self.stop_proc(p)
        return bool(procs)

    @staticmethod
    def stop_proc(p: subprocess.Popen) -> bool:
        if p.poll() is not None:
            return False
        if not NA_WINDOWS:  # Windows nie umie poprosić programu bez okna, żeby skończył sam
            AccountStore.zatrzymaj_grupe(p.pid, twardo=False)
            for _ in range(20):
                if p.poll() is not None:
                    return True
                time.sleep(0.1)
        AccountStore.zatrzymaj_grupe(p.pid)
        return True

    def run(self, acct: Account, req: RunRequest) -> Iterator[Event]:
        key = acct.root.as_posix()
        lock = None
        if not req.pomocnik:
            with self._guard:
                lock = self._locks.setdefault(key, threading.BoundedSemaphore(self.miejsca()))
        if lock is not None and not lock.acquire(blocking=False):
            raise Busy(f"konto {acct.account_id} ma komplet działających zadań")
        proc: subprocess.Popen | None = None
        try:
            self.prepare(req, acct)
            argv = self.polecenie(self.run_args(req, acct))
            wejscie = self.run_stdin(req)
            zywo = req.dopiski if self.steruje_na_zywo(self, req) and wejscie is not None else None
            proc = procesy.uruchom(  # argv z adaptera, bez powłoki, środowisko z allowlisty
                pamiec_procesow.ustepujace(argv, pamiec_procesow.USTEPUJE_ZLECENIE),  # brak pamięci: ono, nie Kamil
                env={**self._env(acct), **self.run_env(req)},
                cwd=self.katalog_procesu(req, acct),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL if wejscie is None else subprocess.PIPE,
                text=True,
                encoding="utf-8",  # nie z ustawień systemu: polskie litery w poleceniu i odpowiedzi
                errors="replace",
                bufsize=1,
                **AccountStore.opcje_procesu(),
            )
            straznik.pilnuj(proc)  # zabity Kamil nie zostawia go liczącego w tle
            wej = _Wejscie(proc) if wejscie is not None else None
            if wej is not None:
                # Osobny wątek: obrazy to kilka MB, a CLI czyta wejście, równocześnie pisząc na stdout.
                threading.Thread(target=wej.pierwsze, args=(wejscie, zywo is None), daemon=True).start()
            if zywo is not None:
                zywo.podlacz(lambda id_, tekst: wej.pisz(self.wiadomosc_na_zywo(id_, tekst)))
            with self._guard:
                self._procs.setdefault(key, set()).add(proc)
            if req.przy_starcie is not None:
                req.przy_starcie(proc)
            po_czasie = threading.Event()

            def koniec_czasu() -> None:
                po_czasie.set()
                self._kill(proc)

            timer = threading.Timer(req.max_seconds, koniec_czasu)
            timer.start()
            saw_done = False
            ustapil, skonczony = threading.Event(), threading.Event()

            def pilnuj_miejsca() -> None:
                while not skonczony.wait(USTAP_CO_S):
                    # Po „done” program już kończy sam: przerwanie zgubiłoby odpowiedź.
                    if not saw_done and req.ustap():
                        ustapil.set()
                        koniec_czasu()
                        return

            if req.ustap is not None:
                threading.Thread(target=pilnuj_miejsca, daemon=True).start()
            err_buf: list[str] = []
            auth_hit = threading.Event()
            t = threading.Thread(target=self._drain, args=(proc, err_buf, self.stderr_auth, auth_hit), daemon=True)
            t.start()
            saw_error = False
            saw_auth = False
            try:
                for line in proc.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    for ev in self.parse_line(line):
                        ev.text = ukryj(ev.text)
                        if ev.kind == "dopisek" and (zywo is None or not zywo.potwierdz(ev.data.get("id"))):
                            continue  # powtórzone polecenie startowe albo cudza wiadomość: nie dopisek osoby
                        saw_done = saw_done or ev.kind == "done"
                        saw_error = saw_error or ev.kind == "error"
                        saw_auth = saw_auth or ev.kind == "auth_expired"
                        if ev.kind == "limit" and ev.data.get("okna"):
                            uzycie.zapisz(acct, ev.data["okna"])  # „ile zostało” w aplikacji, z każdego zadania
                        yield ev
                        if ev.kind == "done" and wej is not None and (zywo is None or zywo.koniec_tury()):
                            # Koniec tury i nic w drodze: zamknięte wejście kończy proces. Dopisek w drodze zaczyna
                            # w tym samym procesie kolejną turę tej samej sesji.
                            wej.zamknij()
                rc = proc.wait()
                t.join(timeout=2)
                if auth_hit.is_set() and not saw_done:
                    if not saw_auth:  # CLI mogło już zgłosić to samo na stdout (grok): bez dubli
                        yield Event("auth_expired", text="logowanie wygasło lub go brak")
                        yield error_event("auth", "logowanie wygasło lub go brak")
                    yield Event("done", data={"ok": False})
                elif po_czasie.is_set() and not saw_done:
                    # Proces przerwany po limicie czasu: wykonawca może wznowić tę samą sesję zamiast oddać pół pracy.
                    yield error_event(
                        "other",
                        "miejsce dla krótkiej prośby"
                        if ustapil.is_set()
                        else f"przekroczony limit {req.max_seconds} s",
                        limit_czasu=True,
                        ustapil=ustapil.is_set(),
                    )
                    yield Event("done", data={"ok": False, "limit_czasu": True})
                elif not saw_done:
                    msg = redact("".join(err_buf))
                    if rc not in (0,):
                        yield error_event("other", f"proces zakończył się kodem {rc}: {msg}".strip())
                    yield Event("done", data={"ok": rc == 0 and not saw_error})
            finally:
                skonczony.set()
                timer.cancel()
                if zywo is not None:
                    zywo.odlacz()  # dopiski bez potwierdzenia: dalszy ciąg tej samej sesji u wykonawcy
                if wej is not None:
                    wej.zamknij()
                if proc.poll() is None:
                    self._kill(proc)
                proc.wait()
                straznik.zwolnij(proc)
                procesy.zwolnij(proc)
                t.join(timeout=2)
                for stream in (proc.stdout, proc.stderr):
                    try:
                        stream.close()
                    except OSError:
                        pass
        finally:
            self.cleanup(req, acct)
            with self._guard:
                if proc is not None and (biezace := self._procs.get(key)) is not None:
                    biezace.discard(proc)
                    if not biezace:
                        del self._procs[key]
            if lock is not None:
                lock.release()

    @staticmethod
    def _drain(proc: subprocess.Popen, buf: list[str], auth_re, auth_hit: threading.Event) -> None:
        total = 0
        for chunk in proc.stderr:
            if total < 8000:
                buf.append(chunk)
                total += len(chunk)
            if auth_re.search(chunk) and not auth_hit.is_set():
                auth_hit.set()
                AccountStore.zatrzymaj_grupe(proc.pid)  # nie czekamy na logowanie, którego nikt nie wpisze

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        AccountStore.zatrzymaj_grupe(proc.pid)

    @staticmethod
    def json_line(line: str) -> dict | None:
        try:
            v = json.loads(line)
        except json.JSONDecodeError:
            return None
        return v if isinstance(v, dict) else None
