"""Łączenie konta AI osoby (subskrypcja) przez oficjalne CLI dostawcy. Patrz `logowanie.py` i `api.py`.

Publiczne API dla reszty serwera: `status(dostawca, osoba) -> StanKonta`."""

from openkamil.ai.logowanie import StanKonta, status

__all__ = ["StanKonta", "status"]
