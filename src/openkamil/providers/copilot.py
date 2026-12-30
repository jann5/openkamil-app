"""GitHub Copilot CLI (`copilot`). Logowanie robi sam program (`copilot login`, przeglądarka), a pracę, modele, stan konta i
limit czyta most z oficjalną biblioteką (copilot_most.py). Zamknięcie sprawdzone na prawdziwym programie 1.0.129 z
podstawionym modelem, błędy na podstawionym programie; na prawdziwym koncie jeszcze nie sprawdzone.

Konto należy do jednej osoby (warunki GitHuba: nie udostępniaj swojego dostępu), patrz `Policy.tylko_wlasciciel`."""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from .accounts import Account, ZostalyPliki, usun
from .base import ProviderAdapter, RunRequest, Status
from .events import Event, classify, error_event, odmowa_tresci

# Blokada firmy to zdanie o firmie albo o jej ustawieniach. Samo słowo „policy” nic nie znaczy: tak samo piszą o zasadach
# treści i o limitach, a wtedy administrator nie ma czego włączyć.
_FIRMA = re.compile(
    r"denied by .{0,30}\bpolicy|\bpolicy settings?\b|"
    r"(organi[sz]ation|enterprise|administrator|admin)\b.{0,40}\bpolic(y|ies)\b|(disabled|restricted|blocked|not (enabled|allowed)) by (your|the) (organi[sz]ation|enterprise|admin)|"
    r"(organi[sz]ation|enterprise|administrator).{0,60}(disabled|restrict|block|not (enabled|allow))",
    re.I,
)
# Konto GitHub bez Copilota albo z planem, który tego nie obejmuje. Prawdziwe komunikaty programu 1.0.129.
_PLAN = re.compile(
    r"not[ -]licensed|subscription does not include|need a copilot subscription|trials have been (temporarily )?paused",
    re.I,
)


def _most() -> list[str]:
    """Polecenie mostu. W spakowanej aplikacji uruchamia go ten sam program (desktop/kamil_wejscie.py)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "copilot-most"]
    return [sys.executable, "-I", "-B", str(Path(__file__).with_name("copilot_most.py"))]


def _kategoria(j: dict) -> str:
    """Kategoria błędu z pól biblioteki, a dopiero potem z treści (program sam zastrzega, że lista kodów jest otwarta)."""
    rodzaj, kod, opis = (str(j.get(k) or "") for k in ("rodzaj", "kod", "opis"))
    status = j.get("status")
    z_tresci = classify(opis)
    if rodzaj in ("quota", "rate_limit") or "quota" in kod or "rate_limit" in kod or status == 429:
        return "rate_limit"  # miesięczna pula zapytań planu też odnawia się sama, w dniu z `okna`
    if status == 402:
        return "billing"
    if j.get("tresc") or odmowa_tresci(kod) or odmowa_tresci(opis):
        return "content"  # przed „policy”: o zasadach treści biblioteka pisze czasem tym samym rodzajem błędu
    if z_tresci in ("rate_limit", "billing"):
        return z_tresci
    if rodzaj == "policy" or (_FIRMA.search(opis) and rodzaj != "authentication"):
        return "policy"
    if _PLAN.search(kod) or _PLAN.search(opis):
        return "billing"
    if "model" in kod:
        return "model"
    if rodzaj == "authentication" or j.get("naprawa") in ("sign_in", "switch_account") or status == 401:
        return "auth"
    if rodzaj == "capacity" or (isinstance(status, int) and status >= 500):
        return "overloaded"
    return "billing" if status == 403 and z_tresci == "other" else z_tresci


def okna(j: dict) -> list[dict]:
    """Pula zapytań planu na „ile zostało”. Plan bez limitu nie ma czego pokazać."""
    pule = j.get("okna") or {}
    for nazwa in ("premium_interactions", "chat"):
        p = pule.get(nazwa)
        if not isinstance(p, dict) or p.get("bez_limitu") or not isinstance(p.get("zostalo"), (int, float)):
            continue
        reset = None
        try:
            chwila = datetime.fromisoformat(str(p.get("reset")).replace("Z", "+00:00"))
            reset = int((chwila if chwila.tzinfo else chwila.replace(tzinfo=UTC)).timestamp())
        except ValueError:
            pass
        return [{"nazwa": "miesiac", "procent": max(0, min(100, round(100 - p["zostalo"]))), "reset": reset}]
    return []


class CopilotAdapter(ProviderAdapter):
    name = "copilot"
    obsluguje_system = True
    cale_wiadomosci = True
    czyta_internet = False
    wlasny_program = True
    zgoda_administratora = "Administrator GitHuba w Twojej firmie musi włączyć „Copilot CLI” w ustawieniach organizacji (Copilot, Policies)"

    def default_binary(self) -> str:
        return "copilot"

    def polecenie(self, args: list[str]) -> list[str]:
        return [*_most(), "--program", self.exe[0], *args]

    def _env(self, acct: Account) -> dict[str, str]:
        # Logowanie zostaje w katalogu tego konta, a nie we wspólnym pęku kluczy: ten sam wpis czytałby `copilot` człowieka.
        plik = acct.state_dir / "settings.json"
        try:
            ust = json.loads(plik.read_text("utf-8")) if plik.exists() else {}
        except ValueError:
            ust = {}
        if not isinstance(ust, dict) or ust.get("storeTokenPlaintext") is not True:
            ust = {**(ust if isinstance(ust, dict) else {}), "storeTokenPlaintext": True}
            tmp = plik.with_suffix(".tmp")
            tmp.write_text(json.dumps(ust), "utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, plik)
        return {**super()._env(acct), "COPILOT_DISABLE_KEYTAR": "1"}

    def login_args(self) -> list[str]:
        return ["login", "--device-code"]

    def login_args_local(self) -> list[str]:
        return ["login", "--web-flow"]

    def logout_args(self) -> list[str]:
        return []

    def logout(self, acct: Account, timeout: int = 30) -> Status:
        """Program nie ma wylogowania poza rozmową, więc kasujemy katalog, w którym trzyma logowanie i swoje rozmowy."""
        if not usun(acct.state_dir):
            raise ZostalyPliki(f"{acct.provider}: nie da się usunąć zapisanego logowania")
        acct.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        return self.status(acct, timeout)

    def status_args(self) -> list[str]:
        return ["status"]

    def parse_status(self, rc: int, out: str) -> Status:
        for j in map(self.json_line, out.splitlines()):
            if j and j.get("typ") == "status":
                return Status(bool(j.get("zalogowany")), identity=j.get("kto") or None, method="GitHub")
            if j and j.get("typ") == "blad" and _kategoria(j) == "auth":
                return Status(False)
        return Status(False, detail="brak odpowiedzi programu", sprawdzone=False)

    def models_args(self) -> list[str]:
        return ["modele"]

    def parse_models(self, out: str) -> list[dict] | None:
        for j in map(self.json_line, out.splitlines()):
            if j and j.get("typ") == "modele":
                return [
                    {
                        "slug": m["id"],
                        "nazwa": m["nazwa"],
                        "opis": None,
                        "poziom": None,
                        "domyslny_wysilek": m.get("domyslny"),
                        "wysilki": [{"id": w, "opis": None} for w in m.get("wysilki") or []],
                    }
                    for m in j["modele"]
                    # Model wyłączony przez firmę albo z regulaminem, którego nikt jeszcze nie przyjął: nie zadziała.
                    if m.get("stan") in (None, "enabled")
                ]
        return None

    def usage_args(self) -> list[str]:
        return ["limit"]

    def okna_limitu(self, acct: Account) -> list[dict]:
        for j in map(self.json_line, self._wyjscie(acct, self.usage_args(), 40).splitlines()):
            if j and j.get("typ") == "okna":
                return okna(j)
        return []

    def run_args(self, req: RunRequest, acct: Account) -> list[str]:  # noqa: ARG002
        return ["praca"]

    def run_stdin(self, req: RunRequest) -> str:
        return json.dumps(
            {
                "polecenie": req.prompt,
                "katalog": req.cwd,
                "system": req.system,
                "model": req.model,
                "wysilek": req.effort,
                "rozmowa": req.native_session,
                "mcp_url": req.mcp_url,
                "mcp_token": req.mcp_token,
                "narzedzia": list(req.mcp_tools),
            }
        )

    def parse_line(self, line: str) -> list[Event]:
        j = self.json_line(line)
        typ = j.get("typ") if j else None
        if typ == "sesja":
            return [Event("session", data={"session_id": j["id"]}, session_id=j["id"])]
        if typ == "tekst":
            return [Event("text", text=j["tekst"])]
        if typ == "narzedzie":
            return [Event("tool_call", tool=j["nazwa"], data={"builtin": bool(j.get("obce"))})]
        if typ == "wynik":
            return [Event("tool_result", tool=j["nazwa"], data={"is_error": bool(j.get("blad"))})]
        if typ == "zuzycie":
            dane = {"input_tokens": j["wejscie"], "output_tokens": j["wyjscie"], "cache_read_tokens": j["z_pamieci"]}
            return [Event("usage", data=dane)]
        if typ == "blad":
            kategoria, opis = _kategoria(j), str(j.get("opis") or "")
            blad = error_event(kategoria, opis)
            return [Event("auth_expired", text=opis), blad] if kategoria == "auth" else [blad]
        if typ == "koniec":
            return [Event("done", data={"ok": bool(j.get("ok"))})]
        return [Event("raw", text=line[:500])]
