"""Co stało się z plikami, które Kamil oddaje w rozmowie: doszły, nie doszły albo nie wiadomo.

Cisza po wysłaniu to nie to samo co odmowa: plik mógł już dojść, a powtórzenie dałoby go drugi raz. Tak samo gdy z trzech
plików nie przyszedł jeden, człowiek ma wiedzieć, którego brakuje, a nie słyszeć, że nie poszły wszystkie."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from openkamil.jezyk_okna import Dwujezyczny, po_angielsku, polacz, wersja, wzor_po_angielsku, z_przekladem
from openkamil.pamiec import NieWiadomo
from openkamil.siec import bez_sieci, moglo_dojsc
from openkamil.zdania_serwera import tu

NIE_DOSZLY = tu(
    "Uwaga: nie udało mi się wysłać pliku do wątku ({powod}). Plik {nazwy} jest zapisany w OpenKamil na komputerze, "
    "na którym pracuję."
)
# Na początku wiadomości, która dalej mówi o załączniku.
BEZ_ZALACZNIKA = tu(
    "Uwaga: załącznika tu nie ma, bo plik nie doszedł ({powod}). Jest w OpenKamil na komputerze, na którym pracuję, na "
    "ekranie Pliki: {nazwy}."
)
NIEPEWNE = (
    "Uwaga: nie wiem, czy doszło: {nazwy}. {kto} tego nie potwierdził, a drugi raz nie wysyłam, żeby nie było podwójnie. "
    "Zajrzyj do {gdzie} i jeśli czegoś brakuje, poproś mnie o to jeszcze raz."
)


class NieDoszly(str):
    """Powód prostymi słowami i los każdego pliku."""

    poszly: tuple[Path, ...]
    niepewne: tuple[Path, ...]
    nie_poszly: tuple[Path, ...]
    komunikator: str
    prywatnie: str = ""  # dlaczego pliki poszły do rozmowy prywatnej, a nie do tego wątku

    @property
    def w_watku(self) -> tuple[Path, ...]:
        """Pliki, które są albo mogą być w tym wątku (nie w rozmowie prywatnej)."""
        return () if self.prywatnie else (*self.poszly, *self.niepewne)

    @classmethod
    def z(cls, komunikator: str, powod: str, *, poszly=(), niepewne=(), nie_poszly=()) -> NieDoszly:
        n = cls(powod or f"{komunikator} nie potwierdził, czy plik doszedł")
        n.komunikator = komunikator
        n.poszly, n.niepewne, n.nie_poszly = tuple(poszly), tuple(niepewne), tuple(nie_poszly)
        return n


class BrakLacza(Exception):
    """Komunikator jest nieosiągalny: następnych plików nie ma co próbować."""


def sprawdz(e: Exception) -> None:
    """Po błędzie komunikatora: cisza to NieWiadomo, brak sieci to BrakLacza, a zwykła odmowa wraca do wołającego."""
    if moglo_dojsc(e):
        raise NieWiadomo(str(e)) from None
    if bez_sieci(e):
        raise BrakLacza(str(e)) from None


def po_kolei(komunikator: str, pliki: tuple[Path, ...], wyslij: Callable[[Path], str | None]) -> NieDoszly | None:
    """Każdy plik osobno. `wyslij` oddaje None (doszedł) albo powód odmowy; NieWiadomo: mógł dojść."""
    poszly, niepewne, nie_poszly = [], [], []
    powod = ""
    for i, p in enumerate(pliki):
        try:
            odmowa = wyslij(p)
        except NieWiadomo:  # serwer milczy: przy następnym pliku też kazałby czekać
            niepewne.append(p)
            nie_poszly += pliki[i + 1 :]
            powod = powod or (f"{komunikator} przestał odpowiadać" if nie_poszly else "")
            break
        except BrakLacza:
            nie_poszly += pliki[i:]
            powod = powod or f"nie mam teraz połączenia: {komunikator}"
            break
        if odmowa is None:
            poszly.append(p)
        else:
            nie_poszly.append(p)
            powod = powod or odmowa
    if not niepewne and not nie_poszly:
        return None
    return NieDoszly.z(komunikator, powod, poszly=poszly, niepewne=niepewne, nie_poszly=nie_poszly)


def _zdanie(wzor: str, **pola: str) -> Dwujezyczny:
    """Zdanie w obu językach. Nazwy plików wchodzą dosłownie, tłumaczone są tylko słowa programu."""
    return z_przekladem(
        wzor.format(**pola), wzor_po_angielsku(wzor).format(**{k: wersja(v, True) for k, v in pola.items()})
    )


def dla_czlowieka(powod: str, pliki: tuple[Path, ...]) -> Dwujezyczny:
    """Zdanie do rozmowy, po polsku i po angielsku. Zwykły tekst zamiast NieDoszly: nie poszedł żaden plik."""
    slowa = z_przekladem(str(powod), po_angielsku(str(powod)))
    if not isinstance(powod, NieDoszly):
        return _zdanie(NIE_DOSZLY, powod=slowa, nazwy=", ".join(p.name for p in pliki))
    nie, moze = powod.nie_poszly, powod.niepewne
    zdania = []
    if powod.prywatnie and powod.poszly:
        w_prywatnej = z_przekladem(powod.prywatnie, po_angielsku(powod.prywatnie))
        zdania.append(polacz(", ".join(p.name for p in powod.poszly), ": ", w_prywatnej, "."))
    if nie:
        zdania.append(_zdanie(NIE_DOSZLY, powod=slowa, nazwy=", ".join(p.name for p in nie)))
    if moze:
        gdzie = "rozmowy prywatnej ze mną" if powod.prywatnie else "tej rozmowy"
        zdania.append(
            _zdanie(
                NIEPEWNE,
                nazwy=", ".join(p.name for p in moze),
                kto=powod.komunikator,
                gdzie=z_przekladem(gdzie, po_angielsku(gdzie)),
            )
        )
    return polacz(*zdania, sep="\n\n")


def w_wiadomosci(powod: str, pliki: tuple[Path, ...]) -> Dwujezyczny:
    """To samo na początku wiadomości, która dalej mówi o załączniku."""
    if isinstance(powod, NieDoszly) and (powod.poszly or powod.niepewne):
        return dla_czlowieka(powod, pliki)  # część jest albo mogła dojść: los każdego pliku osobno
    slowa = z_przekladem(str(powod), po_angielsku(str(powod)))
    return _zdanie(BEZ_ZALACZNIKA, powod=slowa, nazwy=", ".join(p.name for p in pliki))


def na_pozniej(powod: str, pliki: tuple[Path, ...]) -> tuple[tuple[Path, ...], Dwujezyczny | str]:
    """Gdy odpowiedź też nie wyszła i pójdzie później: pliki, które na pewno nie poszły (pójdą razem z nią), i zdanie o
    pozostałych. Te, które mogły dojść, drugi raz nie idą."""
    if not isinstance(powod, NieDoszly):
        return pliki, ""
    reszta = NieDoszly.z(powod.komunikator, str(powod), poszly=powod.poszly, niepewne=powod.niepewne)
    reszta.prywatnie = powod.prywatnie
    return powod.nie_poszly, dla_czlowieka(reszta, pliki)
