"""Żądania do konta: nagłówek, bez którego konto odmawia, i błędy, które mówią, co się stało."""

import io
import json
import urllib.error

import pytest

from openkamil.urzadzenia.konto import BladKonta, Konto


def test_zadanie_ma_naglowek_naszej_strony_i_klucz_sesji():
    widziane = []

    def otworz(z, timeout):
        widziane.append(z)
        return io.BytesIO(b'{"ok": true}')

    assert Konto("https://konto.test/konto", otworz).zapytaj("POST", "prosba/sprawdz", {"nr": "a"}, sesja="s") == {
        "ok": True
    }
    (z,) = widziane
    assert z.full_url == "https://konto.test/konto/prosba/sprawdz?jezyk=pl"
    # `tylkoNaszaStrona` w web/konto-worker/wspolne.js odrzuca żądania bez tego nagłówka
    assert z.get_header("X-openkamil") == "1" and z.get_header("Authorization") == "Bearer s"


def test_odmowa_i_brak_sieci_to_dwie_rozne_rzeczy():
    def odmowa(z, timeout):
        raise urllib.error.HTTPError(
            z.full_url, 410, "", {}, io.BytesIO(json.dumps({"kod": "wygasl", "detail": "Kod wygasł."}).encode())
        )

    def cisza(z, timeout):
        raise OSError

    with pytest.raises(BladKonta) as e:
        Konto("https://konto.test/", odmowa).zapytaj("GET", "stan")
    assert (e.value.status, e.value.kod, e.value.tekst) == (410, "wygasl", "Kod wygasł.")
    with pytest.raises(BladKonta) as e:
        Konto("https://konto.test/", cisza).zapytaj("GET", "stan")
    assert (e.value.status, e.value.kod) == (0, "siec")
