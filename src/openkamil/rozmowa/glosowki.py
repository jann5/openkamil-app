"""Głosówka albo nagranie w wiadomości do Kamila (Slack, Teams, Telegram, Discord): Kamil najpierw słucha, potem pracuje.

- Głosówka (nagrana w komunikatorze przez tę samą osobę) to jej słowa: po przepisaniu działa jak napisana wiadomość.
- Wysłane nagranie (spotkanie, rozmowa z klientem) to materiał z cudzymi słowami. Nigdy nie jest poleceniem ani zgodą;
  Kamil czyta je przez plik_czytaj. Bez słowa od osoby robi z niego notatkę z ustaleniami i zadaniami."""

import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from openkamil import mowa, nagrania
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Nagranie, Zlecenie
from openkamil.zdania_serwera import tu

DLUGIE_S = 300
NOTATKA = (
    "Zrób notatkę z nagrania {nazwy} jako dokument: o czym było (2-3 zdania), co ustalono, lista zadań: kto, co, do "
    "kiedy, i sprawy otwarte, każde z minutą nagrania. Czego w nagraniu nie ma, tego nie dopowiadaj; niepewne nazwiska, "
    "kwoty i terminy zaznacz do sprawdzenia. Pisz w języku tej rozmowy, a gdy osoba nic jeszcze nie napisała, w języku "
    "nagrania."
)
NOTA_GLOSOWKA = (
    "Osoba powiedziała to w głosówce, a OpenKamil przepisał ją automatycznie: nazwiska, kwoty i adresy mogły zostać "
    "przesłyszane."
)
NOTA_NAGRANIE = "Nagranie {nazwy} jest już przepisane: czytasz je przez plik_czytaj."
NIE_SLYSZE = "Nie słyszę słów w tej głosówce. Nagraj ją jeszcze raz bliżej mikrofonu albo napisz, co mam zrobić."
NIE_MAM = "Nie udało mi się odsłuchać tego nagrania. Wyślij je jeszcze raz (najlepiej MP3 albo M4A) albo napisz, co mam zrobić."
POBIERAM = tu(
    "Pobieram rozpoznawanie mowy (ok. 1,6 GB, tylko za pierwszym razem). Zaraz potem odsłucham nagranie; głos zostaje "
    "na tym komputerze."
)
SLUCHAM = tu("Słucham nagrania ({ile}). Przepisuję je na tym komputerze, więc zajmie to kilka minut.")


def _sam(t: str) -> str:
    return re.sub(r"\W+", "", t).lower()


def znajdz(n: Nagranie, katalog: Path) -> tuple[Path | None, bool]:
    """Plik tej wiadomości w katalogu zlecenia i czy to na pewno on.

    W katalogu leżą też nagrania z innych wiadomości wątku, a każda głosówka Slacka nazywa się tak samo. Rozpoznajemy ją
    po rozmiarze w bajtach. Gdy pasują dwa różne pliki, bierzemy nowszy, ale nie uznajemy go za słowa osoby."""
    roz, rdzen = Path(n.nazwa).suffix.lower(), _sam(Path(n.nazwa).stem)
    pliki = [p for p in katalog.iterdir() if p.is_file() and p.suffix.lower() == roz]
    if n.rozmiar:
        pliki = [p for p in pliki if p.stat().st_size == n.rozmiar]
    else:
        pliki = [p for p in pliki if _sam(re.sub(r" \(\d+\)$", "", p.stem)) == rdzen] or [
            p for p in pliki if _sam(p.stem) == rdzen
        ]
    if not pliki:
        return None, False
    pewne = bool(n.rozmiar) and len({p.read_bytes() for p in pliki}) == 1
    return max(pliki, key=lambda p: p.stat().st_mtime_ns), pewne


def _krotkie(p: Path) -> bool:
    s = nagrania.dlugosc(p)
    return s is not None and s <= DLUGIE_S


def posluchaj(
    zl: Zlecenie, powiedz: Callable[[str], None] | None = None, *, prosba: bool = False
) -> tuple[Zlecenie, str | None, str | None]:
    """(zlecenie po odsłuchaniu, słowa z głosówek do historii wątku, odpowiedź zamiast pracy).

    `prosba`: pisze ktoś, za kogo najpierw zgadza się właściciel komputera. Słuchamy wtedy tylko krótkiej głosówki, żeby
    właściciel wiedział, o co ta osoba prosi. Długie nagranie i pobieranie modelu mowy czekają na jego zgodę."""
    katalog = zl.zalaczniki
    moje = [(n, *znajdz(n, katalog)) for n in zl.nagrania] if katalog is not None else []
    znalezione = [(n, p, pewne) for n, p, pewne in moje if p is not None]
    if not znalezione:
        return zl, None, (None if zl.tekst else NIE_MAM)
    od_razu = [p for n, p, pewne in znalezione if not prosba or (n.glosowka and pewne and _krotkie(p))]
    if prosba and not mowa.mowa().na_dysku():
        od_razu = []
    if powiedz is not None and od_razu:
        ile = sum(nagrania.dlugosc(p) or 0 for p in od_razu)
        if not mowa.mowa().na_dysku():
            powiedz(POBIERAM)
        elif ile > DLUGIE_S:
            powiedz(SLUCHAM.format(ile=nagrania.czas(ile)))
    stop = getattr(zl.sterowanie, "zatrzymane", None)
    slowa, material, uwagi, cisza = [], [], [], False
    for n, p, pewne in znalezione:
        if p not in od_razu:
            material.append(p.name)
            continue
        try:
            z = nagrania.przepisz(p, stop=stop)
        except BladPamieci as e:
            if stop is not None and stop.is_set():
                break  # osoba zatrzymała zlecenie: koniec ogłosi wykonawca
            uwagi.append(f"{str(e)[:1].upper()}{str(e)[1:]}.")
            continue
        if not isinstance(z, nagrania.Zapis) or not z.zdania:
            cisza = True
            if not n.glosowka:
                uwagi.append(nagrania.CISZA.format(nazwa=p.name))
        elif n.glosowka and pewne:
            slowa.append(z.tekst)
        else:
            material.append(p.name)
    glos = "\n\n".join(slowa) or None
    tekst = "\n\n".join(t for t in (zl.tekst, glos) if t)
    nota = [zl.nota] if zl.nota else []
    if glos:
        nota.append(NOTA_GLOSOWKA)
    if material:
        if not prosba:
            nota.append(NOTA_NAGRANIE.format(nazwy=", ".join(material)))
    od_programu = bool(material) and not tekst  # nasze zdanie z nazwą cudzego pliku: to nie słowa osoby
    if od_programu:
        tekst = NOTATKA.format(nazwy=", ".join(material))
    zl = replace(
        zl,
        tekst=tekst,
        tekst_programu=zl.tekst_programu or od_programu,
        slowa=None if zl.slowa is None else "\n\n".join(t for t in (zl.slowa, glos) if t),
        nota=" ".join(nota) or None,
        uwagi=(*zl.uwagi, *uwagi),
    )
    if tekst or (stop is not None and stop.is_set()):
        return zl, glos, None
    return zl, None, NIE_SLYSZE if cisza and not uwagi else NIE_MAM
