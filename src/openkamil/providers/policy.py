"""Bramka warunków. Kod nie uruchomi dostawcy w trybie, którego warunki nie potwierdzono.

Tryby:
- "client_runtime": Kamil działa na serwerze klienta, a logującą się osobą jest sam klient (samodzielny hosting).
- "kamil_hosted":   my hostujemy kontener, a użytkownik loguje się własną subskrypcją.

Wartości odzwierciedlają publiczne warunki dostawców. Zmieniamy je dopiero po potwierdzeniu dostawcy, a każda zmiana
wymaga wpisu w `source`. Grok (xAI) jest wyłączony (`dodatkowe_ai`), dopóki jego warunki nie są jasne.
"""

from __future__ import annotations

from dataclasses import dataclass


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class Policy:
    client_runtime: bool
    kamil_hosted: bool
    one_account_one_requester: bool  # zlecenie osoby A nie może iść na konto osoby B
    source: str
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
    ),
    "codex": Policy(
        client_runtime=True,  # tylko kontener dedykowany osobie: „remote runtime only that user controls”
        kamil_hosted=True,
        one_account_one_requester=True,
        hosted_needs_dedicated_container=True,  # SIWC 3.1: „remote runtime only that user controls”
        source="openai.com/policies/sign-in-with-chatgpt-terms 3.1",
    ),
    "grok": Policy(
        client_runtime=True,  # oficjalny program na komputerze osoby; wyłączony do próby na żywo
        kamil_hosted=False,
        one_account_one_requester=True,
        tylko_wlasciciel=True,
        source="warunki niepotwierdzone",
    ),
    "copilot": Policy(
        client_runtime=True,  # oficjalna biblioteka i program, praca na subskrypcji zalogowanej osoby, na jej komputerze
        kamil_hosted=False,
        one_account_one_requester=True,
        tylko_wlasciciel=True,
        source="github.com/github/copilot-sdk (MIT, logowanie użytkownika) + warunki GitHub Copilot: dostęp jednej osoby",
    ),
    "gemini": Policy(
        client_runtime=True,  # tryb headless i wywołanie jako narzędzie są dozwolone (sekcja 6)
        kamil_hosted=True,
        one_account_one_requester=True,
        hosted_needs_dedicated_container=True,  # agy nie ma katalogu stanu na konto: potrzebny kontener na osobę
        source="antigravity.google/terms sekcja 6",
    ),
    "lokalny": Policy(
        client_runtime=True,
        kamil_hosted=False,  # Ollama i LM Studio działają na komputerze osoby, a nie na serwerze zespołu
        one_account_one_requester=True,
        source="model na komputerze osoby, bez dostawcy w internecie",
    ),
}


def tylko_wlasciciel(provider: str) -> bool:
    """Czy z konta tego dostawcy może korzystać wyłącznie jego właściciel (nieznany dostawca: tak)."""
    p = POLICIES.get(provider)
    return p is None or p.tylko_wlasciciel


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
