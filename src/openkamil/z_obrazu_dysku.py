"""OpenKamil uruchomiony prosto z pobranego obrazu dysku, a nie z folderu Aplikacje.

macOS zapomina zgody dane takiej kopii, więc każda inna wskazówka (lista w Ustawieniach, okienko z ikoną) prowadzi
donikąd. Człowiek dostaje wtedy jeden krok, wszędzie tym samym zdaniem: u Kamila, w oknie aplikacji
(desktop/teksty-aplikacji.js) i na jej ekranach (web i18n dostepMaca.ts). Zgodność pilnuje test."""

from __future__ import annotations

from openkamil.config import ustawienia
from openkamil.jezyk_okna import Dwujezyczny, z_przekladem

# „Zakończ”, bo dopóki ta kopia działa, otwarcie drugiej pokazuje znowu okno pierwszej.
KROK = z_przekladem(
    "Przeciągnij OpenKamil do folderu Aplikacje, zakończ go (⌘Q) i otwórz stamtąd. Inaczej Mac zapomni o zgodach.",
    "Drag OpenKamil to the Applications folder, quit it (⌘Q) and open it from there. Otherwise your Mac will forget "
    "the permissions.",
)


def krok() -> Dwujezyczny | None:
    """Co człowiek ma zrobić przed każdą zgodą macOS. None: OpenKamil jest na swoim miejscu."""
    return KROK if ustawienia().z_obrazu_dysku else None
