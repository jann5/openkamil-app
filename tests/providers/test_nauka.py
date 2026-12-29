"""Zdanie „{firma} może uczyć się na Twoich rozmowach”: każdy dostawca ma sprawdzoną odpowiedź ze źródłem i datą."""

from datetime import date

import pytest

from openkamil.ai import logowanie
from openkamil.providers import policy


def test_nowy_dostawca_bez_tej_informacji_nie_przechodzi():
    with pytest.raises(TypeError, match="nauka"):
        policy.Policy(client_runtime=True, kamil_hosted=False, one_account_one_requester=True, source="x")
    with pytest.raises(TypeError, match="zrodlo.*sprawdzone"):
        policy.Nauka(domyslnie=True)
    assert {p for p, _, _ in (logowanie.DOSTAWCY | logowanie.DODATKOWI).values()} <= set(policy.POLICIES)


@pytest.mark.parametrize("dostawca", policy.POLICIES)
def test_zrodlo_data_i_firma(dostawca):
    n = policy.POLICIES[dostawca].nauka
    assert n.zrodlo.startswith("https://") and date(2026, 12, 28) <= n.sprawdzone
    assert bool(n.firma) == n.domyslnie, "nazwa firmy jest potrzebna tylko tam, gdzie zdanie się pokazuje"
    assert n.wylacznik is None or (n.domyslnie and n.wylacznik.startswith("https://"))


def test_przy_kim_zdanie_sie_pokazuje():
    na_ekranie = {d: n["firma"] for d in policy.POLICIES if (n := policy.nauka_na_ekran(d))}
    assert na_ekranie == {"codex": "OpenAI", "copilot": "GitHub", "gemini": "Google", "grok": "SpaceXSI"}
    assert policy.nauka_na_ekran("nieznany") is None
