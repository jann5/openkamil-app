"""`openkamil podlacz slack`: podpięcie Kamila do Slacka przy instalacji u siebie, w trzech krokach.

Na serwerze OpenKamil w UE zamiast tego jest jeden przycisk „Dodaj do Slacka” (MVP_TECH.md, punkt 8a).
U siebie Slack wymaga własnej aplikacji, więc kreator robi za człowieka wszystko, co się da:
1. otwiera Slacka z gotowymi ustawieniami Kamila (manifest w linku), zostaje wybrać workspace i kliknąć;
2. prosi o dwa tokeny, mówiąc dokładnie, gdzie kliknąć; tokeny nie pokazują się na ekranie;
3. sprawdza oba tokeny w Slacku, zapisuje je w .env i podaje link do rozmowy z Kamilem.
"""

import json
import os
import urllib.parse
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from getpass import getpass
from pathlib import Path

import yaml
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

MANIFEST = Path(__file__).parent / "kanaly" / "slack_manifest.yml"
NOWA_APLIKACJA = "https://api.slack.com/apps?new_app=1&manifest_json="


def link_nowej_aplikacji() -> str:
    """Link, który otwiera w Slacku tworzenie aplikacji z gotowym manifestem Kamila."""
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    tekst = json.dumps(manifest, separators=(",", ":"), ensure_ascii=False)
    # Dwukropek, przecinek i ukośnik są w tej części adresu dozwolone, a zakodowane zajmują trzy razy więcej miejsca.
    return NOWA_APLIKACJA + urllib.parse.quote(tekst, safe=":,/")


@dataclass
class Polaczenie:
    zespol: str
    nazwa_zespolu: str
    bot: str
    link_rozmowy: str


class BladPolaczenia(Exception):
    """Komunikat dla człowieka: co jest nie tak i co zrobić."""


def sprawdz_tokeny(token_bota: str, token_aplikacji: str, adres_api: str | None = None) -> Polaczenie:
    """Sprawdza oba tokeny w Slacku. Nie zapisuje niczego."""
    if not token_bota.startswith("xoxb-"):
        raise BladPolaczenia("Token bota zaczyna się od xoxb-. Skopiuj „Bot User OAuth Token” z OAuth & Permissions.")
    if not token_aplikacji.startswith("xapp-"):
        raise BladPolaczenia(
            "Token aplikacji zaczyna się od xapp-. Wygeneruj go w Basic Information → App-Level Tokens."
        )
    opcje = {"base_url": adres_api} if adres_api else {}
    try:
        kto = WebClient(token=token_bota, **opcje).auth_test()
        bot = WebClient(token=token_bota, **opcje).bots_info(bot=kto["bot_id"])["bot"]
    except SlackApiError as e:
        raise BladPolaczenia(
            f"Slack nie przyjął tokenu bota ({e.response.get('error')}). Sprawdź, czy aplikacja jest zainstalowana "
            "w workspace (Install to Workspace) i czy skopiowany jest cały token."
        ) from e
    try:
        WebClient(**opcje).apps_connections_open(app_token=token_aplikacji)
    except SlackApiError as e:
        raise BladPolaczenia(
            f"Slack nie przyjął tokenu aplikacji ({e.response.get('error')}). Token musi mieć uprawnienie "
            "connections:write, a aplikacja włączony Socket Mode (manifest Kamila to włącza)."
        ) from e
    zespol = kto["team_id"]
    return Polaczenie(
        zespol=zespol,
        nazwa_zespolu=kto.get("team") or zespol,
        bot=kto["user_id"],
        link_rozmowy=f"https://slack.com/app_redirect?app={bot['app_id']}&team={zespol}",
    )


def zapisz_env(sciezka: Path, wartosci: dict[str, str]) -> None:
    """Dopisuje albo podmienia zmienne w .env, zostawia resztę pliku. Plik czytelny tylko dla właściciela."""
    linie = sciezka.read_text(encoding="utf-8").splitlines() if sciezka.exists() else []
    zostaje = [linia for linia in linie if linia.split("=", 1)[0].strip() not in wartosci]
    nowe = zostaje + [f"{k}={v}" for k, v in wartosci.items()]
    sciezka.touch(mode=0o600, exist_ok=True)
    os.chmod(sciezka, 0o600)
    sciezka.write_text("\n".join(nowe) + "\n", encoding="utf-8")


def podlacz_slack(
    sciezka_env: Path = Path(".env"),
    pisz: Callable[[str], None] = print,
    pytaj_o_sekret: Callable[[str], str] = getpass,
    otworz: Callable[[str], object] = webbrowser.open,
    adres_api: str | None = None,
) -> Polaczenie | None:
    link = link_nowej_aplikacji()
    pisz("Podpinam Kamila do Slacka. To zajmie około 2 minut.\n")
    pisz("Krok 1 z 3. Otwieram Slacka z gotowymi ustawieniami Kamila.")
    pisz("  Wybierz workspace, kliknij Next, Create, potem Install to Workspace i Allow.")
    pisz(f"  Jeśli przeglądarka się nie otworzyła, wejdź tutaj:\n  {link}\n")
    otworz(link)
    for proba in range(3):
        pisz("Krok 2 z 3. W ustawieniach aplikacji otwórz OAuth & Permissions i skopiuj Bot User OAuth Token.")
        token_bota = pytaj_o_sekret("  Wklej token (xoxb-…, nie będzie widoczny): ").strip()
        pisz("Krok 3 z 3. Otwórz Basic Information → App-Level Tokens → Generate Token and Scopes,")
        pisz("  dodaj uprawnienie connections:write, kliknij Generate i skopiuj token.")
        token_aplikacji = pytaj_o_sekret("  Wklej token (xapp-…, nie będzie widoczny): ").strip()
        pisz("Sprawdzam w Slacku…")
        try:
            p = sprawdz_tokeny(token_bota, token_aplikacji, adres_api)
        except BladPolaczenia as e:
            pisz(f"Nie udało się: {e}")
            if proba < 2:
                pisz("Spróbujmy jeszcze raz.\n")
            continue
        zapisz_env(sciezka_env, {"SLACK_BOT_TOKEN": token_bota, "SLACK_APP_TOKEN": token_aplikacji})
        pisz(f"\nGotowe. Kamil jest w workspace „{p.nazwa_zespolu}”. Tokeny zapisałem w {sciezka_env}.")
        pisz("Uruchom Kamila: docker compose up -d   (albo: openkamil serwer)")
        pisz(f"Potem napisz do niego w Slacku „cześć”: {p.link_rozmowy}")
        pisz("Na koniec połącz konto AI: docker compose exec kamil openkamil podlacz ai   (albo: openkamil podlacz ai)")
        pisz("Na kanale dodaj go poleceniem /invite @Kamil i oznaczaj, gdy ma coś zrobić.")
        return p
    pisz("\nNie podpiąłem Slacka. Nic nie zostało zapisane. Uruchom kreator ponownie, gdy tokeny będą pod ręką.")
    return None
