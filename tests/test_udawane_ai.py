"""Podstawione AI z próby serwera: idzie po planie, a liczby bierze tylko z tego, co oddały narzędzia Kamila."""

import json
import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1] / "deploy/wlasny/proba"))
import udawane_ai  # noqa: E402

STRONA = "http://10.0.0.1:5057"
KAMIL = [{"type": "namespace", "name": "mcp__kamil"}]


def _pytanie(z, *wyniki):
    wpisy = [{"role": "user", "content": [{"type": "input_text", "text": z.tekst}]}]
    return {"input": wpisy + [{"type": "function_call_output", "output": w} for w in wyniki], "tools": KAMIL}


def test_caly_plan_konczy_sie_wynikiem_policzonym_z_pliku_i_strony(tmp_path, monkeypatch, capsys):
    z = udawane_ai.Zadanie(STRONA)
    wyniki = []
    assert udawane_ai.nastepny_krok(_pytanie(z)) == ("plik_czytaj", {"nazwa": z.zalacznik})
    wyniki.append(z.tresc)
    adres = {"adres": f"{STRONA}/kurs/{z.kurs}"}
    assert udawane_ai.nastepny_krok(_pytanie(z, *wyniki)) == ("przegladarka_otworz", adres)
    wyniki.append([{"type": "input_text", "text": f"Kurs: {z.kurs / 100:.2f}"}])
    nazwa, dane = udawane_ai.nastepny_krok(_pytanie(z, *wyniki))
    monkeypatch.chdir(tmp_path)
    exec(dane["kod"], {})  # noqa: S102 - to samo, co Kamil uruchamia u siebie
    assert nazwa == "kod_uruchom" and (tmp_path / z.plik).read_text() == z.wynik
    wyniki.append(capsys.readouterr().out)
    assert udawane_ai.nastepny_krok(_pytanie(z, *wyniki))[1]["plik"] == z.plik
    assert udawane_ai.nastepny_krok(_pytanie(z, *wyniki, f"wysłano {z.plik}")) == f"{z.wynik}, w pliku {z.plik}."


@pytest.mark.parametrize(
    ("wyniki", "czego"),
    [
        (["nie ma takiego pliku"], "plik_czytaj: nie ma takiego pliku"),
        (["towar 1,100", "strona nie odpowiada"], "przegladarka_otworz: strona nie odpowiada"),
        (["towar 1,100", "Kurs: 2.00", "Permission denied"], "kod_uruchom: Permission denied"),
        (["towar 1,100", "Kurs: 2.00", "Razem: 200.00", "brak zgody"], "plik_wyslij nie przyjęło pliku: brak zgody"),
    ],
)
def test_gdy_narzedzie_zawiodlo_odpowiedz_mowi_ktore_i_co_oddalo(wyniki, czego):
    assert czego in udawane_ai.nastepny_krok(_pytanie(udawane_ai.Zadanie(STRONA), *wyniki))


def test_serwer_liczy_kroki_zadania_a_nie_dodatkowe_pytania_kamila():
    ai = udawane_ai.UdawaneAI("127.0.0.1", 0, "127.0.0.1", mow=lambda t: None)
    adres = f"http://127.0.0.1:{ai._serwer.server_address[1]}"

    def http(sciezka, dane=None):
        cialo = None if dane is None else json.dumps(dane).encode()
        with urllib.request.urlopen(urllib.request.Request(adres + sciezka, cialo), timeout=5) as r:  # noqa: S310
            return r.read().decode()

    try:
        z = udawane_ai.Zadanie(ai.strona)
        t = http("/v1/responses", _pytanie(z))
        assert '"name": "plik_czytaj"' in t and '"namespace": "mcp__kamil"' in t and "response.completed" in t
        assert "Gotowe." in http("/v1/responses", {**_pytanie(z), "tools": []})
        assert ai.kroki == ["plik_czytaj"]
        assert "237 / 100" in http("/kurs/237") and "proba:1b" in http("/api/tags")
    finally:
        ai.zamknij()
