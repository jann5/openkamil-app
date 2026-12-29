"""Znak, po którym okno i telefon poznają, że rozmowy na komputerze pochodzą ze starszej kopii.

Urządzenie zdejmuje ze swojej listy rozmowę, której nie ma już na komputerze: ktoś ją usunął. Po powrocie do starszej
kopii danych (naprawa, cofnięta aktualizacja, Time Machine, przeniesiony folder) brakuje też rozmów, których nikt nie
usuwał, i wtedy jedyny ich egzemplarz może być na telefonie.

Każdy start Kamila zaczyna nową epokę i zapisuje, na której wersji skończyła się poprzednia. Urządzenie podaje epokę,
którą zna, i najnowszą wersję, jaką widziało (`ocen`):
- epoka jest w spisie, a wersja się w niej mieści: ta sama historia, brak rozmowy znaczy „usunięta”;
- epoki nie ma albo urządzenie widziało wersję późniejszą niż jej koniec: komputer wrócił do starszych danych.
  Urządzenie niczego nie usuwa, łączy swoje rozmowy z tymi z komputera i odsyła brakujące;
- „Usuń moje dane” było później niż ostatnia wizyta urządzenia: czyści swoje rozmowy i nic nie wraca.

Wszystko leży w bazie razem z rozmowami (tabela `meta`), więc wraca do starszego stanu razem z nimi, i bez migracji:
starsza wersja aplikacji nie zna tych wpisów i zostawia je w spokoju."""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from openkamil.db.modele import Meta

_EPOKA = "rozmowy_epoka:"  # + kolejny numer; wartość „znak|ostatnia wersja” (pusta: trwa)
_NAJWYZSZA = "rozmowy_najwyzsza"  # najnowsza wersja rozmowy usuniętej z bazy: z samych rozmów już jej nie widać
_WYCZYSZCZONO = "rozmowy_wyczyszczono"  # „numer pierwszej epoki po usunięciu danych|wersja z tej chwili”
ILE = 500  # tyle startów Kamila wstecz; urządzenie nieużywane dłużej łączy rozmowy tak jak po powrocie do kopii


@dataclass(frozen=True)
class Ocena:
    ta_sama: bool
    wyczyszczono: int | None = None  # wersja (mikrosekundy) z chwili „Usuń moje dane”, o którym urządzenie nie wie


def _wartosc(s: Session, klucz: str) -> str:
    m = s.get(Meta, klucz)
    return m.wartosc if m is not None else ""


def _ustaw(s: Session, klucz: str, wartosc: str) -> None:
    m = s.get(Meta, klucz)
    if m is None:
        s.add(Meta(klucz=klucz, wartosc=wartosc))
    else:
        m.wartosc = wartosc
    s.flush()


def _ostatnia(s: Session) -> Meta | None:
    return s.scalar(select(Meta).where(Meta.klucz.startswith(_EPOKA)).order_by(Meta.klucz.desc()).limit(1))


def _numer(m: Meta) -> int:
    return int(m.klucz.removeprefix(_EPOKA))


def _liczba(tekst: str) -> int:
    return int(tekst) if tekst.isascii() and tekst.isdigit() else 0


def najwyzsza(s: Session) -> int:
    """Najnowsza wersja rozmowy, jaką ta baza komukolwiek podała."""
    from openkamil.rozmowy_aplikacji import RozmowaAplikacji, wersja_liczba

    w_bazie = s.scalar(select(func.max(RozmowaAplikacji.zmieniono)))
    return max(_liczba(_wartosc(s, _NAJWYZSZA)), wersja_liczba(w_bazie) if w_bazie else 0)


def nowa(s: Session) -> Meta:
    from openkamil.rozmowy_aplikacji import _nowa_wersja, wersja_liczba

    stara = _ostatnia(s)
    if stara is not None:
        stara.wartosc = f"{stara.wartosc.partition('|')[0]}|{najwyzsza(s)}"
    else:  # aplikacja sprzed epok nie zapisywała, że coś usunięto, więc brak starszej rozmowy znaczy „usunięta”
        po_usunieciu(s, wersja_liczba(_nowa_wersja()))
    nr, znak = (_numer(stara) + 1 if stara is not None else 1), secrets.token_hex(4)
    m = Meta(klucz=f"{_EPOKA}{nr:08d}", wartosc=f"{znak}|")
    s.add(m)
    s.flush()
    if nr > ILE:
        s.execute(delete(Meta).where(Meta.klucz.startswith(_EPOKA), Meta.klucz <= f"{_EPOKA}{nr - ILE:08d}"))
    return m


def biezaca(s: Session) -> str:
    return (_ostatnia(s) or nowa(s)).wartosc.partition("|")[0]


def przy_starcie() -> None:
    """Przed pierwszym pytaniem okna i telefonu, w tym samym miejscu co porządki po powrocie do kopii."""
    from openkamil.db import sesja

    with sesja() as s:
        nowa(s)


def po_usunieciu(s: Session, wersja: int) -> None:
    if wersja > _liczba(_wartosc(s, _NAJWYZSZA)):
        _ustaw(s, _NAJWYZSZA, str(wersja))


def wyczysc(s: Session, wersja: int) -> None:
    """„Usuń moje dane”. `wersja`: z tej chwili, późniejsza od wszystkich dotychczasowych."""
    po_usunieciu(s, wersja)
    _ustaw(s, _WYCZYSZCZONO, f"{_numer(nowa(s))}|{wersja}")


def wyczyszczono(s: Session) -> int:
    """Wersja z chwili ostatniego „Usuń moje dane”; 0: nie było."""
    return _liczba(_wartosc(s, _WYCZYSZCZONO).partition("|")[2])


def ocen(s: Session, epoka: str, widziane: int) -> Ocena:
    """`epoka`: znak znany urządzeniu (pusty: jeszcze żadnego), `widziane`: najnowsza wersja rozmowy, jaką ma."""
    biezaca(s)
    m = (
        s.scalar(select(Meta).where(Meta.klucz.startswith(_EPOKA), Meta.wartosc.startswith(f"{epoka}|")))
        if epoka.isalnum()
        else None
    )
    pierwsza, _, kiedy = _wartosc(s, _WYCZYSZCZONO).partition("|")
    if kiedy and (_numer(m) < int(pierwsza) if m is not None else 0 < widziane <= int(kiedy)):
        return Ocena(ta_sama=False, wyczyszczono=int(kiedy))
    if m is not None:
        koniec = m.wartosc.partition("|")[2]
        return Ocena(ta_sama=not koniec or widziane <= int(koniec))
    return Ocena(ta_sama=not epoka and widziane <= najwyzsza(s))
