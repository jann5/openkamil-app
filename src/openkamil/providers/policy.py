"""Bramka warunków. Kod nie uruchomi dostawcy w trybie, którego warunki nie potwierdzono.

Tryby:
- "client_runtime": Kamil działa na serwerze klienta, a logującą się osobą jest sam klient (samodzielny hosting).
- "kamil_hosted":   my hostujemy kontener, a użytkownik loguje się własną subskrypcją.

Wartości odzwierciedlają warunki dostawców i ich potwierdzenia. Każda zmiana wymaga wpisu w `source`.
Grok i Cursor: tylko na komputerze osoby i tylko na jej własne prośby.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class Nauka:
    """Czy na planie osobistym dostawca domyślnie uczy modele na rozmowach. Liczy się to, co pisze sam dostawca: gdy
    osoba dopiero wybiera albo dokument nie podaje stanu początkowego, `domyslnie` to False i na ekranie nic nie ma."""

    domyslnie: bool
    zrodlo: str  # strona dostawcy, na której to stoi
    sprawdzone: date
    firma: str = ""  # kto się uczy: ta nazwa trafia do zdania na ekranie
    wylacznik: str | None = None  # strona, na której osoba to wyłącza albo dowie się, gdzie jest wyłącznik


@dataclass(frozen=True)
class Policy:
    client_runtime: bool
    kamil_hosted: bool
    one_account_one_requester: bool  # zlecenie osoby A nie może iść na konto osoby B
    source: str
    # Bez wartości domyślnej: nowy dostawca bez sprawdzonej odpowiedzi nie da się nawet zapisać w POLICIES.
    nauka: Nauka
    # Hosting u nas wymaga kontenera dedykowanego jednej osobie (jej konto, jej proces, nic wspólnego z innymi).
    hosted_needs_dedicated_container: bool = False
    # Z konta korzysta tylko jego właściciel: prośba innej osoby nie idzie na nie nawet za jego zgodą na karcie. Taka
    # osoba dostaje inną drogę (własne konto albo inne połączone AI, które na to pozwala), patrz zespol.py.
    tylko_wlasciciel: bool = False


POLICIES: dict[str, Policy] = {
    "claude": Policy(
        client_runtime=True,
        kamil_hosted=True,
        one_account_one_requester=True,
        source="code.claude.com/docs/en/legal-and-compliance: niezmodyfikowane binarium, logowanie użytkownika",
        nauka=Nauka(
            # „We give you the choice…”: nowa osoba wybiera przy zakładaniu konta, stanu początkowego dokument nie podaje.
            domyslnie=False,
            zrodlo="https://code.claude.com/docs/en/data-usage",
            sprawdzone=date(2026, 12, 28),
        ),
    ),
    "codex": Policy(
        client_runtime=True,  # tylko kontener dedykowany osobie: „remote runtime only that user controls”
        kamil_hosted=True,
        one_account_one_requester=True,
        hosted_needs_dedicated_container=True,  # SIWC 3.1: „remote runtime only that user controls”
        source="openai.com/policies/sign-in-with-chatgpt-terms 3.1",
        nauka=Nauka(
            # „On personal workspaces with ChatGPT Free, Plus, or Pro, data sharing is enabled by default.”
            domyslnie=True,
            zrodlo="https://help.openai.com/en/articles/7730893-data-controls-in-chatgpt",
            sprawdzone=date(2026, 12, 28),
            firma="OpenAI",
            wylacznik="https://chatgpt.com/settings/data-controls",
        ),
    ),
    "grok": Policy(
        client_runtime=True,  # oficjalny program na komputerze osoby
        kamil_hosted=False,
        one_account_one_requester=True,
        tylko_wlasciciel=True,
        source="niezmieniony program na komputerze osoby",
        nauka=Nauka(
            # „We may use your content and interactions with Grok… to train our models”, z możliwością rezygnacji (opt out).
            domyslnie=True,
            zrodlo="https://spacexsi.com/legal/faq#does-spacexsi-use-my-content-for-model-training",
            sprawdzone=date(2026, 12, 28),
            firma="SpaceXSI",
            wylacznik="https://spacexsi.com/legal/faq#how-do-i-select-whether-my-content-is-used-for-model-training",
        ),
    ),
    "cursor": Policy(
        client_runtime=True,  # od 30.11.2026 ten sam program co Grok, na planie Cursora
        kamil_hosted=False,
        one_account_one_requester=True,
        tylko_wlasciciel=True,
        source="docs.grok.com/build/agents-window/account/pricing/legacy-cursor-plans",
        # Zasady jak przy Groku.
        nauka=Nauka(
            # „We do not use Inputs or Suggestions to train our models… unless… you’ve explicitly agreed”.
            domyslnie=False,
            zrodlo="https://cursor.com/privacy",
            sprawdzone=date(2026, 12, 28),
        ),
    ),
    "copilot": Policy(
        client_runtime=True,  # oficjalna biblioteka i program, praca na subskrypcji zalogowanej osoby, na jej komputerze
        kamil_hosted=False,
        one_account_one_requester=True,
        tylko_wlasciciel=True,
        source="github.com/github/copilot-sdk (MIT, logowanie użytkownika) + warunki GitHub Copilot: dostęp jednej osoby",
        nauka=Nauka(
            # Free, Pro i Pro+: „will be used to train and improve our AI models unless they opt out”, od 24.04.2026.
            domyslnie=True,
            zrodlo="https://github.blog/news-insights/company-news/updates-to-github-copilot-interaction-data-usage-policy/",
            sprawdzone=date(2026, 12, 28),
            firma="GitHub",
            wylacznik="https://github.com/settings/copilot",
        ),
    ),
    "gemini": Policy(
        client_runtime=True,  # niezmieniony program w trybie headless, z własnymi agentami i serwerami MCP (pkt 6)
        kamil_hosted=True,
        one_account_one_requester=True,
        hosted_needs_dedicated_container=True,  # agy nie ma katalogu stanu na konto: potrzebny kontener na osobę
        tylko_wlasciciel=True,  # pkt 6 zakazuje dzielenia jednego konta między ludzi
        source="antigravity.google/terms pkt 6, sprawdzone 28.12.2026: dozwolony niezmieniony program w trybie headless i "
        "przez Agent Client Protocol, z własnymi agentami i serwerami MCP; zakazane branie tokenów, zmienianie programu i "
        "wspólna pula kont",
        nauka=Nauka(
            # „If you don’t want your Interactions used in this way, navigate to settings to change your preference”.
            # Wyłącznik jest w samym programie i zapisuje się na koncie, więc link prowadzi do jego opisu.
            domyslnie=True,
            zrodlo="https://antigravity.google/terms",
            sprawdzone=date(2026, 12, 28),
            firma="Google",
            wylacznik="https://antigravity.google/docs/settings/?tab=cli#data-collection-settings",
        ),
    ),
    "lokalny": Policy(
        client_runtime=True,
        kamil_hosted=False,  # Ollama i LM Studio działają na komputerze osoby, a nie na serwerze zespołu
        one_account_one_requester=True,
        source="model na komputerze osoby, bez dostawcy w internecie",
        nauka=Nauka(
            domyslnie=False,  # rozmowa nie wychodzi z komputera
            zrodlo="https://docs.ollama.com/faq",
            sprawdzone=date(2026, 12, 28),
        ),
    ),
}


def tylko_wlasciciel(provider: str) -> bool:
    """Czy z konta tego dostawcy może korzystać wyłącznie jego właściciel (nieznany dostawca: tak)."""
    p = POLICIES.get(provider)
    return p is None or p.tylko_wlasciciel


def nauka_na_ekran(provider: str) -> dict[str, str | None] | None:
    """Do zdania przed logowaniem: kto może uczyć się na rozmowach i gdzie to wyłączyć. None: nic nie pokazujemy."""
    p = POLICIES.get(provider)
    return {"firma": p.nauka.firma, "wylacznik": p.nauka.wylacznik} if p is not None and p.nauka.domyslnie else None


def check(provider: str, mode: str, requester: str, account_owner: str, dedicated_container: bool = False) -> None:
    p = POLICIES.get(provider)
    if p is None:
        raise PolicyError(f"nieznany dostawca: {provider}")
    if mode == "client_runtime" and not p.client_runtime:
        raise PolicyError(f"{provider}: tryb client_runtime niedozwolony ({p.source})")
    if mode == "kamil_hosted" and not p.kamil_hosted:
        raise PolicyError(f"{provider}: hosting przez Kamila wstrzymany ({p.source})")
    if mode not in ("client_runtime", "kamil_hosted"):
        raise PolicyError(f"nieznany tryb: {mode}")
    if mode == "kamil_hosted" and p.hosted_needs_dedicated_container and not dedicated_container:
        raise PolicyError(f"{provider}: hosting wymaga kontenera dedykowanego jednej osobie ({p.source})")
    if p.one_account_one_requester and requester != account_owner:
        raise PolicyError(f"{provider}: zlecenie osoby {requester} nie może iść na konto osoby {account_owner}")
