"""Paczka aplikacji Kamil dla Microsoft Teams (manifest.json i dwie ikony w jednym pliku .zip).

Bota zakłada się za darmo w Teams Developer Portal (Tools → Bot management): bez konta i subskrypcji Azure, a działa też
w innych organizacjach. Jego identyfikator aplikacji wpisuje się tutaj i w zmiennej centrali TEAMS_APP_ID, a adres
wiadomości bota to `<centrala>/teams/api/messages`. Paczkę wgrywa się w Teams Developer Portal albo w centrum
administracyjnym Teams (Zarządzaj aplikacjami → Działania → Przekaż nową aplikację).

Użycie: `python -m openkamil.kanaly.teams_manifest --app-id <GUID> --wyjscie kamil-teams.zip`

Centrala daje tę samą paczkę firmom, w których Kamila jeszcze nie ma (/teams/firma). Po każdej zmianie manifestu albo ikon:
`python -m openkamil.kanaly.teams_manifest --app-id <GUID> --wersja <nowa> --wyjscie deploy/przekaznik/teams_paczka.js`
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import zipfile
from pathlib import Path

WERSJA_MANIFESTU = "1.25"
SCHEMAT = f"https://developer.microsoft.com/en-us/json-schemas/teams/v{WERSJA_MANIFESTU}/MicrosoftTeams.schema.json"
PRYWATNOSC = "https://openkamil.com/pl/prywatnosc/"
REGULAMIN = "https://openkamil.com/pl/regulamin/"
IKONY = Path(__file__).with_name("teams_ikony")
_GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_WERSJA = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")

OPIS_KROTKI = "Pracownik AI zespołu: maile, faktury, arkusze i pliki, zawsze za Twoją zgodą."
OPIS_PELNY = (
    "Kamil to pracownik AI Twojego zespołu. Napisz do niego w rozmowie albo oznacz @Kamil na kanale, a zrobi "
    "zestawienie, odpisze na maila, sprawdzi faktury, przygotuje arkusz albo plik. Zanim cokolwiek wyśle albo zmieni, "
    "pokazuje szkic i pyta o zgodę. Kamil pracuje w aplikacji OpenKamil na Twoim komputerze, na Twoim koncie AI. "
    "OpenKamil to darmowy program z jawnym kodem."
)

# Uprawnienia do zasobów (RSC), które zatwierdza właściciel zespołu przy dodaniu Kamila, bez administratora:
# wiadomości kanału i czatu grupowego bez oznaczania @Kamil, żeby zlecający mógł pisać dalej w wątku jak w Slacku.
RSC = [
    {"name": "ChannelMessage.Read.Group", "type": "Application"},
    {"name": "ChatMessage.Read.Chat", "type": "Application"},
]


def manifest(
    app_id: str,
    *,
    wersja: str = "1.0.0",
    strona: str = "https://openkamil.com",
    prywatnosc: str = PRYWATNOSC,
    regulamin: str = REGULAMIN,
    rsc: bool = True,
) -> dict:
    """manifest.json aplikacji Kamil. `app_id`: identyfikator aplikacji bota (ten sam co TEAMS_APP_ID)."""
    if not _GUID.match(app_id):
        raise ValueError(
            "Identyfikator aplikacji bota to GUID z Teams Developer Portal, np. 11111111-2222-3333-4444-555555555555."
        )
    if not _WERSJA.match(wersja):
        raise ValueError("Wersja paczki ma postać 1.0.0.")
    for adres in (strona, prywatnosc, regulamin):
        if not adres.startswith("https://"):
            raise ValueError(f"Adres musi zaczynać się od https://: {adres}")
    m: dict = {
        "$schema": SCHEMAT,
        "manifestVersion": WERSJA_MANIFESTU,
        "version": wersja,
        "id": app_id.lower(),
        "developer": {
            "name": "OpenKamil",
            "websiteUrl": strona,
            "privacyUrl": prywatnosc,
            "termsOfUseUrl": regulamin,
        },
        "name": {"short": "Kamil", "full": "Kamil, pracownik AI (OpenKamil)"},
        "description": {"short": OPIS_KROTKI, "full": OPIS_PELNY},
        "icons": {"color": "color.png", "outline": "outline.png"},
        "accentColor": "#2D3FE0",
        "bots": [
            {
                "botId": app_id.lower(),
                "scopes": ["personal", "team", "groupChat"],
                "supportsFiles": True,  # pliki w rozmowie 1:1: od ludzi do Kamila i od Kamila (karta zgody na plik)
                "isNotificationOnly": False,
                "commandLists": [
                    {
                        "scopes": ["personal"],
                        "commands": [
                            {"title": "biurko", "description": "Twoje sprawy i gotowe zadania na jedno kliknięcie"},
                            {"title": "pomoc", "description": "Co potrafi Kamil i jak mu zlecać"},
                        ],
                    },
                    {
                        "scopes": ["team", "groupChat"],
                        "commands": [
                            {"title": "pomoc", "description": "Co potrafi Kamil i jak mu zlecać"},
                        ],
                    },
                ],
            }
        ],
        "permissions": ["identity", "messageTeamMembers"],
        "validDomains": [],
        "supportsChannelFeatures": "tier1",  # od manifestu 1.25 Teams wymaga tego pola od aplikacji działającej w zespole
    }
    if rsc:
        m["webApplicationInfo"] = {"id": app_id.lower(), "resource": f"api://botid-{app_id.lower()}"}
        m["authorization"] = {"permissions": {"resourceSpecific": RSC}}
    return m


def paczka(app_id: str, **opcje) -> bytes:
    """Plik .zip do wgrania w Teams: manifest.json, color.png (192×192) i outline.png (32×32, biały na przezroczystym)."""
    bufor = io.BytesIO()
    with zipfile.ZipFile(bufor, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest(app_id, **opcje), ensure_ascii=False, indent=2))
        z.write(IKONY / "color.png", "color.png")
        z.write(IKONY / "outline.png", "outline.png")
    return bufor.getvalue()


def modul(app_id: str, **opcje) -> str:
    """Ta sama paczka jako moduł centrali (deploy/przekaznik/teams_paczka.js)."""
    tresc = base64.b64encode(paczka(app_id, **opcje)).decode()
    return (
        "// Paczka aplikacji Kamil dla Teams (/teams/kamil-teams.zip). Plik tworzy src/openkamil/kanaly/teams_manifest.py:\n"
        "// nie zmieniaj go ręcznie. Zgodności pilnuje tests/test_teams_manifest.py.\n"
        f"export const APP_ID = '{app_id.lower()}';\n"
        f"export const PACZKA = '{tresc}';\n"
    )


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m openkamil.kanaly.teams_manifest", description=__doc__.splitlines()[0])
    p.add_argument("--app-id", required=True, help="identyfikator aplikacji bota z Teams Developer Portal (GUID)")
    p.add_argument("--wersja", default="1.0.0", help="wersja paczki; przy każdej zmianie w Teams podnieś ją")
    p.add_argument("--strona", default="https://openkamil.com")
    p.add_argument("--prywatnosc", default=PRYWATNOSC)
    p.add_argument("--regulamin", default=REGULAMIN)
    p.add_argument("--bez-rsc", action="store_true", help="na kanałach Kamil widzi tylko wiadomości z @Kamil")
    p.add_argument("--wyjscie", type=Path, default=Path("kamil-teams.zip"))
    a = p.parse_args(argv)
    try:
        opcje = {
            "wersja": a.wersja,
            "strona": a.strona,
            "prywatnosc": a.prywatnosc,
            "regulamin": a.regulamin,
            "rsc": not a.bez_rsc,
        }
        dane = modul(a.app_id, **opcje).encode() if a.wyjscie.suffix == ".js" else paczka(a.app_id, **opcje)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    a.wyjscie.write_bytes(dane)
    dalej = (
        "" if a.wyjscie.suffix == ".js" else " Wgraj go w Teams Developer Portal albo w centrum administracyjnym Teams."
    )
    print(f"Zapisano {a.wyjscie} ({len(dane) // 1024} KB).{dalej}")  # noqa: T201


if __name__ == "__main__":
    main()
