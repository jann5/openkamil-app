"""Czego nie udało się przeczytać albo zrobić w komunikatorze: jeden kształt dla każdego kanału.

Wynik narzędzia to zwykły tekst dla Kamila, ale program musi umieć odróżnić „Kamila tam nie ma” (człowiek może go dodać,
a do tego czasu pomoże strona w przeglądarce) od „tej osobie nie wolno tego widzieć” (przeglądarka nie jest obejściem).
Dlatego `Brak` jest napisem z rodzajem. Komunikator podaje rodzaj i co może zrobić człowiek, reszta jest wspólna."""

from __future__ import annotations

BEZ_KAMILA = "bez_kamila"  # Kamila nie ma na tym kanale albo to inny Slack, inny zespół
UPRAWNIENIE = "uprawnienie"  # administrator nie dał Kamilowi tego zakresu
POLACZENIE = "polaczenie"  # komunikator nie jest połączony z tym komputerem
PRZERWA = "przerwa"  # komunikator prosi o chwilę przerwy
BLAD = "blad"  # nie odpowiedział albo odpowiedział czymś nieznanym
NIE_WOLNO = "nie_wolno"  # osoba, która zleca, albo ktoś czytający odpowiedź nie ma tam dostępu
NIE_MA = "nie_ma"  # usunięte albo nigdy nie istniało
ZLE_PODANE = "zle_podane"  # kanał albo link w zapisie, którego nie rozumiemy

# Strona komunikatora pokaże to samo osobie, która jest na niej zalogowana. Przy NIE_WOLNO byłaby obejściem zakazu,
# przy NIE_MA pokaże to samo „nie ma”, a PRZERWA to limit komunikatora: czekamy, bo strona byłaby jego obejściem.
_POMOZE_STRONA = frozenset({BEZ_KAMILA, UPRAWNIENIE, POLACZENIE, BLAD})


class Brak(str):
    __slots__ = ("rodzaj",)

    def __new__(cls, tekst: str, rodzaj: str) -> Brak:
        b = super().__new__(cls, tekst)
        b.rodzaj = rodzaj
        return b

    @property
    def pomoze_strona(self) -> bool:
        return self.rodzaj in _POMOZE_STRONA


def pomoze_strona(powod: object) -> bool:
    """Czy po tym powodzie warto otworzyć stronę komunikatora. Zwykły napis: nie wiadomo, więc nie."""
    return isinstance(powod, Brak) and powod.pomoze_strona
