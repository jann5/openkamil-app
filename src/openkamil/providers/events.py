"""Wspólne zdarzenia. Każdy adapter zamienia strumień swojego CLI na te zdarzenia."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Event:
    kind: str  # patrz KINDS
    text: str = ""  # treść dla "text", "error", "status"
    tool: str = ""  # nazwa narzędzia dla "tool_call"/"tool_result"
    data: dict[str, Any] = field(default_factory=dict)
    session_id: str | None = None


KINDS = {
    "session",  # nowy/wznowiony identyfikator sesji natywnej dostawcy (data["session_id"])
    "text",  # fragment lub całość odpowiedzi
    "tool_call",  # model woła narzędzie (nasze MCP)
    "tool_result",  # wynik narzędzia
    "usage",  # zużycie tokenów (data)
    "limit",  # ostrzeżenie o limicie okna (data: status, resets_at, utilization)
    "auth_expired",  # logowanie wygasło lub go brak: trzeba zalogować ponownie
    "error",  # błąd dostawcy (data["category"])
    "dopisek",  # CLI wziął do rozmowy dopisek osoby wysłany w trakcie pracy (data["id"])
    "done",  # koniec tury (data["ok"]); przy dopisku na żywo po nim może przyjść kolejna tura tej samej sesji
    "raw",  # zdarzenie, którego nie znamy (nie gubimy go)
}

# „policy”: konto działa, ale firma nie pozwala na ten program albo model (administrator musi to włączyć)
# „content”: dostawca odrzucił treść tej jednej prośby albo odpowiedzi; konto, plan i firma są w porządku
# "lokalny": model na komputerze człowieka (Ollama, LM Studio) nie może teraz pracować; tekst mówi dlaczego, data["krok"]
# co zrobić.
ERROR_CATEGORIES = {"auth", "rate_limit", "overloaded", "billing", "model", "policy", "content", "lokalny", "other"}


# Kategoria z treści komunikatu dostawcy, gdy program nie podaje jej wprost. Prawdziwe komunikaty: „Your workspace is out
# of credits. Add credits to continue.” (codex 0.177), „You've hit your usage limit” (codex), „Credit balance is too low”
# (claude). Pierwszy z nich konto firmowe zwraca też po zwykłym wyczerpaniu okna 5-godzinnego: rozstrzyga wykonawca po
# odczycie okien limitu (wykonawca._przerwana_praca).
_BILLING = re.compile(
    r"out of credits|add credits|insufficient[ _](credits|quota|funds)|credit balance|billing|payment required|\b402\b",
    re.I,
)
_RATE = re.compile(
    r"rate.?limit|(usage|session|weekly|\d+-hour) limit|(hit|reached) your .{0,30}limit|too many requests|quota|\b429\b",
    re.I,
)
_AUTH = re.compile(
    r"unauthori[sz]ed|\b401\b|log(ged)?[ -]?in|sign(ed)?[ -]?in|token (expired|invalid)|not authenticated|authentication required",
    re.I,
)
# Dostawca albo sieć chwilowo nie odpowiada: samo przechodzi, więc warto spróbować za kilka minut.
_OVERLOADED = re.compile(
    r"overloaded|at capacity|high demand|(temporarily|service) unavailable|(internal )?server error|bad gateway|"
    r"gateway time-?out|stream (disconnected|closed)|error sending request|connection (reset|refused|error|closed)|"
    r"network error|\b529\b|status:? 5\d\d|"
    # Zerwany internet: program nie może się połączyć. To nie awaria, próbujemy coraz rzadziej przez kilka godzin.
    r"(unable|failed|could not) to connect|could not connect|getaddrinfo|fetch failed|socket hang up|"
    r"request timed out|\b(ENOTFOUND|ECONNRESET|ECONNREFUSED|ETIMEDOUT|EAI_AGAIN|ENETUNREACH|ENETDOWN|EHOSTUNREACH)\b",
    re.I,
)


# Konto, plan albo program nie przyjmuje wybranego modelu. Prawdziwe komunikaty: „There's an issue with the selected model
# (X). It may not exist or you may not have access to it.” (claude 2.1.296), „The 'X' model is not supported when using
# Codex with a ChatGPT account.” (codex 0.177.3).
_MODEL = re.compile(
    r"issue with the selected model|model_not_found|(invalid|unknown|unsupported) model|"
    r"\bmodel\b(?! metadata).{0,100}?\b(is not supported|(is|are) not available|is not included|does not exist|not found|"
    r"requires a newer version|do(es)? not have access)",
    re.I,
)


# Dostawca nie przyjął treści: mówi o zasadach treści albo użycia, albo że wiadomość oznaczono lub odfiltrowano. Prawdziwe
# komunikaty: „X's safeguards flagged this message”, „Output blocked by content filtering policy” (claude 2.1.296).
# Samo słowo „policy” nic nie znaczy: jest też w odesłaniach do regulaminu, w limitach i w blokadach firmy.
_CONTENT = re.compile(
    r"content[ _-]?(policy|filter|management|moderation|exclusion)|responsible[ _-]ai|"
    r"(usage|safety|acceptable[ _]use)[ _]polic(y|ies)|prompt_dlp|inline_restricted|"
    r"\b(prompt|request|input|message|response|output|content)\b.{0,60}?\b(flagged|filtered|moderat(ed|ion))\b|"
    r"\bflagged (this|your|the) (prompt|request|input|message|response|output|content)\b",
    re.I,
)


def odmowa_tresci(text: str) -> bool:
    return bool(_CONTENT.search(text))


def classify(text: str) -> str:
    for wzor, kategoria in (
        (_MODEL, "model"),
        (_BILLING, "billing"),
        (_RATE, "rate_limit"),
        (_CONTENT, "content"),
        (_AUTH, "auth"),
        (_OVERLOADED, "overloaded"),
    ):
        if wzor.search(text):
            return kategoria
    return "other"


def error_event(category: str, text: str, **data: Any) -> Event:
    if category not in ERROR_CATEGORIES:
        raise ValueError(f"nieznana kategoria błędu: {category}")
    return Event("error", text=text, data={"category": category, **data})
