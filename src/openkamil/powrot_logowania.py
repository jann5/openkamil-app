"""Dokąd dostawca (Notion, Linear, dowolna aplikacja) odsyła przeglądarkę człowieka po zalogowaniu i kto to kończy.

Na komputerze wraca prosto do Kamila pod 127.0.0.1. Na serwerze klienta ten adres wskazywałby komputer człowieka,
więc wraca na stronę panelu: ta od razu czyści pasek adresu i oddaje kod Kamilowi szyfrowanym połączeniem sparowanej
przeglądarki (POST /ai/aplikacje/powrot). Sam kod nic nie daje: do wymiany potrzebny jest sekret PKCE, który nie
wychodzi z serwera, a `stan` jest jednorazowy i musi pochodzić z logowania zaczętego przez właściciela."""

from __future__ import annotations

from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import na_serwerze


def adres(port: int | None, sciezka: str) -> str:
    """Adres powrotu, który wpisujemy u dostawcy."""
    return ustawienia().strona_telefonu if na_serwerze() else f"http://127.0.0.1:{port or 80}{sciezka}"


def dokoncz(stan: str, kod: str | None, wydawca: str | None = None, blad: str | None = None) -> str:
    """Kończy logowanie zaczęte w panelu. Zwraca nazwę tego, co się połączyło; zdanie dla człowieka w BladPamieci."""
    from openkamil.aplikacje import rdzen
    from openkamil.wiedza import uslugi

    for m, zakoncz in ((rdzen, rdzen.dokoncz_logowanie), (uslugi, uslugi.dokoncz)):
        if m.czeka_na_powrot(stan):
            return zakoncz(stan, kod, wydawca, blad)
    raise BladPamieci("To logowanie wygasło albo już zostało użyte. Zacznij je jeszcze raz.")
