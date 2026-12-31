"""Które wpisy, które same trafiają do każdego zlecenia, i które pliki w folderze są na pewno z własnych słów osoby.

Pamięć i opisy umiejętności widać w kontekście, zanim Kamil użyje pierwszego narzędzia. Wpis kogoś innego albo zapisany
w pracy, w której Kamil czytał cudzą treść, może tam podsunąć plik, adresata albo zdanie do wysłania. Znak własnego
wpisu powstaje tylko przy zapisie i obejmuje tę osobę i to brzmienie: każda poprawka go unieważnia. Wpis bez znaku, także
sprzed tej wersji, liczy się jak cudzy, bo nie wiadomo, skąd jest. Tak samo profil firmy, listy i pliki, które Kamil
zostawia w folderze między zleceniami. Cennik zawsze liczy się jak cudzy: to plik, często od dostawcy."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from openkamil.db import sesja
from openkamil.db.modele import Meta

if TYPE_CHECKING:
    from openkamil.listy import Widok
    from openkamil.narzedzia import Praca
    from openkamil.pamiec import Gdzie

FAKT, PROCEDURA, FIRMA, LISTA, PLIK = "f", "p", "o", "l", "w"
MAX_PLIKOW, MAX_BAJTOW = 300, 50 * 1024 * 1024  # więcej nie sprawdzamy, więc liczy się jak cudze
_SLOWO = re.compile(r"[^\W\d_]{3}")  # sam numer (NIP, konto, telefon) niczego nie podsunie
_KLUCZ = "pamiec_wlasne:{}{}"


def _znak(g: Gdzie, tekst: str) -> str:
    return hashlib.sha256("\0".join((g.osoba, g.autor or "", tekst)).encode()).hexdigest()


def _z_aplikacji(tekst: str) -> str:
    """Zmiana z ekranu Firma: robi ją właściciel, a zleca potem także ze swojego konta w Slacku."""
    return hashlib.sha256(f"aplikacja\0{tekst}".encode()).hexdigest()


def _krotko(*czesci: str) -> str:
    return hashlib.sha256("\0".join(czesci).encode()).hexdigest()[:40]


def zapisz(s: Session, co: str, id_: int | str, g: Gdzie, tekst: str) -> None:
    s.merge(Meta(klucz=_KLUCZ.format(co, id_), wartosc=_znak(g, tekst)))


def usun(s: Session, co: str, numery: Collection[int | str]) -> None:
    s.execute(delete(Meta).where(Meta.klucz.in_([_KLUCZ.format(co, x) for x in numery])))


def jest(s: Session, co: str, id_: int, g: Gdzie, tekst: str) -> bool:
    m = s.get(Meta, _KLUCZ.format(co, id_))
    return m is not None and m.wartosc == _znak(g, tekst)


def _cudze(co: str, g: Gdzie, wpisy: Collection[tuple[int | str, str]]) -> bool:
    if not wpisy:
        return False
    klucze = {_KLUCZ.format(co, id_): _znak(g, tekst) for id_, tekst in wpisy}
    with sesja() as s:
        znaki = dict(s.execute(select(Meta.klucz, Meta.wartosc).where(Meta.klucz.in_(klucze))).all())
    return any(znaki.get(k) != znak for k, znak in klucze.items())


def z_pracy(p: Praca) -> bool:
    """Czy to, co Kamil teraz zapisze, może być tylko z własnych słów osoby: nic cudzego w tej pracy nie było."""
    from openkamil import pliki
    from openkamil.rozmowa import przytoczone
    from openkamil.rutyny import obca_tresc

    while p.rodzic is not None:
        p = p.rodzic
    # `material` policzono na starcie: plik i przekazana wiadomość mogły dojść dopiero w trakcie pracy.
    if p.wejscie is not None and pliki.lista([p.wejscie]):
        return False
    dopiski = [str(z) for z in getattr(p.bramka, "dopiski", None) or ()]
    if any(przytoczone.bez(t) != t for t in dopiski):
        return False
    if p.miejsce is not None and p.miejsce.kanal != "slack" and not p.gdzie.prywatna:
        return False  # tylko na Slacku wiemy, czyje wiadomości Kamil tu widział
    if any(x.startswith("komputer:") for x in p.pochodzenie):
        return False  # plik z dysku: nie wiadomo, skąd osoba go ma
    return not (p.material or p.gdzie.zewnetrzna or obca_tresc.przy_zakladaniu(p))


# --- profil firmy i listy ---------------------------------------------------------------------------------------------
def zapisz_firme(s: Session, zespol: str, klucz: str, g: Gdzie | None, wartosc: str) -> None:
    """`g` None: zmiana z aplikacji."""
    znak = _z_aplikacji(wartosc) if g is None else _znak(g, wartosc)
    s.merge(Meta(klucz=_KLUCZ.format(FIRMA, _krotko(zespol, klucz)), wartosc=znak))


def cudza_firma(p: Praca, wiadomosc: str | None = None) -> bool:
    """Czy w profilu firmy albo cenniku jest coś, co nie jest na pewno od osoby, która zleca. `wiadomosc`: liczy się
    tylko to, co w niej widać."""
    from openkamil import pamiec_firma, zgody

    c = pamiec_firma.cennik(p.gdzie)
    if c is not None and any(wiadomosc is None or x.krotko() in wiadomosc for x in c.pozycje):
        return True
    wpisy = {
        _KLUCZ.format(FIRMA, _krotko(w.zespol, w.klucz)): w.wartosc
        for w in pamiec_firma.wpisy(p.gdzie)
        if _SLOWO.search(w.wartosc) and (wiadomosc is None or pamiec_firma.poczatek(w.wartosc) in wiadomosc)
    }
    if not wpisy:
        return False
    with sesja() as s:
        znaki = dict(s.execute(select(Meta.klucz, Meta.wartosc).where(Meta.klucz.in_(wpisy))).all())
    wlasciciel = zgody._jest_wlascicielem(p.zlecajacy)
    return any(
        znaki.get(k) != _znak(p.gdzie, t) and not (wlasciciel and znaki.get(k) == _z_aplikacji(t))
        for k, t in wpisy.items()
    )


def _opis_listy(w: Widok) -> str:
    return "\0".join((w.nazwa, w.opis or "", *(k.opis() for k in w.kolumny)))


def zapisz_liste(p: Praca, w: Widok) -> None:
    with sesja() as s:
        zapisz(s, LISTA, w.id, p.gdzie, _opis_listy(w))


def cudze_listy(g: Gdzie, listy: Collection[Widok]) -> bool:
    """Czy nazwę, opis albo kolumny którejś z tych list mógł ułożyć ktoś inny."""
    return _cudze(LISTA, g, [(w.id, _opis_listy(w)) for w in listy])


# --- pliki w folderze -------------------------------------------------------------------------------------------------
def _numer_pliku(folder: Path, sciezka: str) -> str:
    from openkamil import nazwy_plikow

    return _krotko(folder.name, nazwy_plikow.klucz(sciezka))


def zapisz_pliki(p: Praca, folder: Path, pliki: dict[str, str]) -> None:
    """Praca bez cudzej treści zostawiła te pliki w folderze (ścieżka -> skrót treści)."""
    if not pliki or not z_pracy(p):
        return
    with sesja() as s:
        for sciezka, skrot in pliki.items():
            zapisz(s, PLIK, _numer_pliku(folder, sciezka), p.gdzie, f"{sciezka}\0{skrot}")


def cudze_w_folderze(p: Praca, folder: Path, gora: set[str] | None = None) -> bool:
    """Czy w folderze jest plik, którego nie zostawiła na pewno własna praca tej osoby. `gora`: tylko te nazwy z
    najwyższego poziomu."""
    from openkamil import narzedzia, stanowiska

    kopia = narzedzia._klucz_kopii(p._wyniki) if p._wyniki is not None else None
    with stanowiska.zastane(folder, kopia, gora) as pliki:
        if any(rozmiar < 0 for _, rozmiar, _ in pliki) or len(pliki) > MAX_PLIKOW:
            return True
        if not pliki or sum(rozmiar for _, rozmiar, _ in pliki) > MAX_BAJTOW:
            return bool(pliki)
        numery = {_KLUCZ.format(PLIK, _numer_pliku(folder, x)) for x, _, _ in pliki}
        with sesja() as s:
            ze_znakiem = set(s.scalars(select(Meta.klucz).where(Meta.klucz.in_(numery))))
        if numery - ze_znakiem:
            return True  # bez czytania treści
        return any(_cudze(PLIK, p.gdzie, [(_numer_pliku(folder, x), f"{x}\0{skrot()}")]) for x, _, skrot in pliki)


def cudze_w_kontekscie(p: Praca, wiadomosc: str) -> bool:
    """Czy w tym, co Kamil dostał razem ze zleceniem, jest wpis, który nie jest na pewno od tej osoby. Liczy się tylko
    to, co się tam zmieściło: po resztę sięga narzędziem, a ono zostawia własny ślad."""
    from openkamil import instrukcja_kanalu, listy, pamiec, umiejetnosci

    g = p.gdzie
    if g.zewnetrzna:
        return False  # osoby spoza firmy nie mają tam pamięci (kanaly/zewnetrzne.py)
    fakty = [(f.id, f.tekst) for f in pamiec.fakty(g) if f.tekst in wiadomosc]
    procedury = [
        (x.id, x.opis)
        for x in umiejetnosci.dla_czytajacych(g)[0]
        if not x.gotowa and f"{x.nazwa}: {x.opis}" in wiadomosc
    ]
    if _cudze(FAKT, g, fakty) or _cudze(PROCEDURA, g, procedury) or cudza_firma(p, wiadomosc):
        return True
    m = p.miejsce
    if cudze_listy(g, [w for w in listy.moje(g, m) if f"„{w.nazwa}” (" in wiadomosc]):
        return True
    if m is None or instrukcja_kanalu.do_kontekstu(g, m) is None:
        return False
    i = instrukcja_kanalu.odczytaj(m.zespol, m.rozmowa)
    return i is not None and i.kto != p.zlecajacy
