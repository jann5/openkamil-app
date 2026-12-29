"""Dwa przełączniki, o które człowiek prosi własnymi słowami: wpis pamięci widoczny w każdym zleceniu i umiejętność
wyłączona bez usuwania. Oba cofa ten sam przełącznik."""

from __future__ import annotations

from typing import TYPE_CHECKING

from openkamil import przypiete, umiejetnosci

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca


def _tylko_w_zleceniu(p: Praca) -> None:
    from openkamil.pamiec import BladPamieci

    if p.przeglad:
        raise BladPamieci("w przeglądzie po zleceniu tego nie zmieniasz; robi to osoba w zleceniu")


def _przypnij(p: Praca, a: dict) -> str:
    _tylko_w_zleceniu(p)
    return przypiete.przypnij(p.gdzie, a["id"], a.get("przypiety", True) is not False)


def _przelacz(p: Praca, a: dict) -> str:
    _tylko_w_zleceniu(p)
    return umiejetnosci.przelacz_nazwana(p.gdzie, a["nazwa"], a["wlaczona"] is not False)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "pamiec_przypnij",
            "Przypnij wpis z pamięci, żeby był w każdym zleceniu, także gdy nie pasuje do jego słów (osoba chce, żebyś "
            "o czymś zawsze pamiętał), albo go odepnij. Czego jeszcze nie ma w pamięci, najpierw zapisz.",
            {
                "id": ("integer", True, "numer faktu, ustalenia albo lekcji"),
                "przypiety": ("boolean", False, "false: odepnij; wpis zostaje w pamięci"),
            },
            _przypnij,
            w_katalogu=True,
        ),
        Narzedzie(
            "procedura_przelacz",
            "Wyłącz procedurę (umiejętność), własną albo gotową, żeby z niej nie korzystać, bez usuwania; albo włącz ją "
            "z powrotem. Wyłączone wypisuje procedury_lista.",
            {
                "nazwa": ("string", True, "nazwa procedury"),
                "wlaczona": ("boolean", True, "false: wyłącz, true: włącz"),
            },
            _przelacz,
            w_katalogu=True,
        ),
    ]
