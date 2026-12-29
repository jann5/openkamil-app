"""Docker Compose: klucz do haseł w osobnym wolumenie. To samo co Kontener.przygotuj(), tylko z wnętrza kontenera."""

import sys
from pathlib import Path

from openkamil.serwer_wspolny import klucz_danych


def main(klucz: Path = Path(klucz_danych.W_KONTENERZE), dane: Path = Path("/dane")) -> int:
    if klucz_danych.odczytaj(klucz) is None and (dane / "openkamil.db").exists():
        print(
            "Są tu dane Kamila, a nie ma do nich klucza. Przywróć wolumen „klucz” z kopii. Danych nie ruszam.\n"
            "Kamil’s data is here but its key is missing. Restore the “klucz” volume from a backup. The data was not touched.",
            file=sys.stderr,
        )
        return klucz_danych.KOD_ZLEGO_KLUCZA
    klucz_danych.zaloz(klucz)
    return 0


if __name__ == "__main__":
    sys.exit(main())
