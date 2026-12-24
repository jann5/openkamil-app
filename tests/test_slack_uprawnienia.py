"""Manifest aplikacji Slacka i adres instalacji w przekaźniku proszą o to samo, poza jednym świadomym wyjątkiem (inaczej
funkcja działa tylko u części osób)."""

import re
from pathlib import Path

import yaml

from openkamil.kanaly import slack_oddaj, slack_zlec

REPO = Path(__file__).parents[1]
MANIFEST = yaml.safe_load((REPO / "src/openkamil/kanaly/slack_manifest.yml").read_text(encoding="utf-8"))


def test_te_same_uprawnienia_w_manifescie_i_przy_instalacji():
    js = (REPO / "deploy/przekaznik/slack.js").read_text(encoding="utf-8")
    lista = re.search(r"const ZAKRESY = \[(.*?)\]", js, re.S).group(1)
    przy_instalacji = re.findall(r"^\s*'([^']+)'", lista, re.M)
    w_manifescie = MANIFEST["oauth_config"]["scopes"]["bot"]
    assert len(set(w_manifescie)) == len(w_manifescie) and len(set(przy_instalacji)) == len(przy_instalacji)
    # O listę osób z rozmowy grupowej prosi na razie tylko własna aplikacja Slacka: w naszej tego uprawnienia nie ma,
    # a instalacja z zakresem spoza ustawień aplikacji kończy się błędem.
    assert set(w_manifescie) - set(przy_instalacji) == {"mpim:read"} and set(przy_instalacji) <= set(w_manifescie)
    assert {"commands", "chat:write", "chat:write.customize"} <= set(w_manifescie)


def test_skroty_i_komenda():
    skroty = MANIFEST["features"]["shortcuts"]
    assert {(x["callback_id"], x["type"]) for x in skroty} == {
        (slack_oddaj.SKROT, "message"),
        (slack_zlec.SKROT, "global"),
    }
    assert all(len(x["name"]) <= 24 and len(x["description"]) <= 150 for x in skroty)  # granice Slacka
    (komenda,) = MANIFEST["features"]["slash_commands"]
    assert komenda["command"] == slack_zlec.KOMENDA and len(komenda["command"]) <= 32
    assert komenda["should_escape"] is True  # wzmianki przychodzą jako identyfikatory
    assert MANIFEST["settings"]["interactivity"]["is_enabled"]
