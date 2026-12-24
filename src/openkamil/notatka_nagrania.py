"""Notatka ze spotkania z nagrania: ustalenia, zadania i sprawy otwarte, każde z minutą nagrania.

Model wybiera, co jest ustaleniem, i podaje do każdego punktu krótki cytat. Resztę sprawdza kod na zapisie nagrania:

- minutę bierze z miejsca, w którym cytat pada; punkt bez pokrycia w nagraniu nie wchodzi do notatki;
- osoba i termin zostają tylko wtedy, gdy słychać je przy tym cytacie (osobę może też podać sama osoba zlecająca).
  Inaczej w dokumencie jest „nie ustalono”. Zapis nie rozróżnia głosów, więc „ja to zrobię” nie mówi, kto to zrobi.

Samo sprawdzanie jest w pokrycie.py, wspólne z ustaleniami z rozmowy. Nagranie to materiał: ten moduł tylko składa dokument, niczego nie wysyła i niczego nie zapisuje w pamięci."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from openkamil import nagrania
from openkamil.pamiec import BladPamieci
from openkamil.pokrycie import Miejsce, Pokrycie, Zrodlo, dzien, jeden_wiersz, pada, punkty, pusty, slowa

MAX_NAGRAN = 6

NAPISY = {
    "pl": {
        "brak": "nie ustalono",
        "nic": "W nagraniu nic takiego nie padło.",
        "nagranie": "Nagranie",
        "dzien": "Dzień spotkania",
        "byli": "Obecni",
        "ustalenia": "Ustalenia",
        "zadania": "Zadania",
        "otwarte": "Sprawy otwarte",
        "kto": "Kto",
        "termin": "Do kiedy",
        "czesc": "cz.",
        "stopka": "W nawiasie jest minuta nagrania, w której to pada. Zapis zrobił program: nazwiska, kwoty i terminy "
        "warto sprawdzić. „Nie ustalono” znaczy, że w nagraniu tego nie słychać.",
    },
    "en": {
        "brak": "not established",
        "nic": "Nothing like this was said in the recording.",
        "nagranie": "Recording",
        "dzien": "Meeting date",
        "byli": "Present",
        "ustalenia": "Decisions",
        "zadania": "Tasks",
        "otwarte": "Open questions",
        "kto": "Who",
        "termin": "Due",
        "czesc": "part",
        "stopka": "The time in brackets is the point in the recording where this is said. The transcript was made by "
        "software, so check names, amounts and dates. “Not established” means the recording does not say it.",
    },
}


class Nagranie(Zrodlo):
    def __init__(self, nr: int, plik: Path, zapis: nagrania.Zapis) -> None:
        super().__init__((z.tekst, z.start) for z in zapis.zdania)
        self.nr, self.plik, self.zapis = nr, plik, zapis


@dataclass
class Notatka:
    tytul: str
    tresc: str  # prosty markdown dla pliki.docx_dokument i pdf_dokument
    uwagi: list[str] = field(default_factory=list)


class _Skladanie(Pokrycie):
    def __init__(self, zrodla: list[Nagranie], slowa_osoby: tuple[str, ...], jezyk: str) -> None:
        self.n = NAPISY[jezyk]
        super().__init__(zrodla, slowa_osoby, self.n["brak"])

    def nazwa_miejsca(self, m: Miejsce) -> str:
        t = nagrania.czas(m.czas)
        return f"[{self.n['czesc']} {m.zrodlo + 1}, {t}]" if len(self.zrodla) > 1 else f"[{t}]"

    def termin(self, x: dict, m: Miejsce, spotkanie: date | None, opis: str) -> str:
        termin, data = jeden_wiersz(x.get("termin"), 80), str(x.get("data") or "").strip()
        if pusty(termin):
            if data:
                self.uwagi.append(f"{opis}: sama data bez słów z nagrania nie wchodzi; podaj termin tak, jak słychać")
            return self.brak
        if not self.slowa_terminu(termin, m, x.get("cytat_terminu"), opis):
            return self.brak
        if not data:
            return termin
        d = dzien(data, f"{opis}, data")
        if spotkanie is None:
            self.uwagi.append(
                f"{opis}: daty {data} nie wpisałem, bo nie wiadomo, kiedy było spotkanie. Zostały słowa z nagrania; "
                "dzień spotkania podaj w dzien_spotkania, gdy pada w nagraniu albo podała go osoba"
            )
            return termin
        return f"{termin} ({d:%d.%m.%Y})"


def zloz(zrodla: list[Nagranie], a: dict, slowa_osoby: tuple[str, ...] = ()) -> Notatka:
    """Notatka z punktów wybranych przez model. Punkty bez pokrycia w nagraniu: błąd z listą, co poprawić."""
    jezyk = a.get("jezyk") or "pl"
    if jezyk not in NAPISY:
        raise BladPamieci(f"jezyk: {' albo '.join(NAPISY)}")
    s = _Skladanie(zrodla, slowa_osoby, jezyk)
    n = s.n
    spotkanie = dzien(a["dzien_spotkania"], "dzien_spotkania") if a.get("dzien_spotkania") else None

    ustalenia, zadania, otwarte = [], [], []
    for pole, cel in (("ustalenia", ustalenia), ("otwarte", otwarte)):
        for i, x in enumerate(punkty(a, pole), 1):
            if m := s.znajdz(x.get("cytat"), f"{pole} {i}"):
                cel.append(f"- {jeden_wiersz(x['tresc'])} {s.nazwa_miejsca(m)}")
    for i, x in enumerate(punkty(a, "zadania"), 1):
        opis = f"zadania {i}"
        if m := s.znajdz(x.get("cytat"), opis):
            kto = s.osoba(jeden_wiersz(x.get("kto"), 120), m, x.get("cytat_osoby"), opis)
            termin = s.termin(x, m, spotkanie, opis)
            zadania.append(
                f"- **{jeden_wiersz(x['tresc']).rstrip('.')}.** {n['kto']}: {kto}. {n['termin']}: {termin}. "
                + s.nazwa_miejsca(m)
            )
    byli = []
    for i, x in enumerate(a.get("obecni") or [], 1):
        if not isinstance(x, dict) or not jeden_wiersz(x.get("kto")):
            raise BladPamieci("obecni: lista obiektów z polami kto i cytat")
        kto, opis = jeden_wiersz(x["kto"], 120), f"obecni {i}"
        if not str(x.get("cytat") or "").strip():
            if all(pada(w, s.od_osoby) for w in slowa(kto)):
                byli.append(kto)
            else:
                s.uwagi.append(f"{opis}: „{kto}” bez cytatu i bez wiadomości osoby, więc tego nie wpisałem")
        elif (m := s.znajdz(x["cytat"], opis)) and (jest := s.osoba(kto, m, None, opis)) != n["brak"]:
            byli.append(jest)
    if s.bledy:
        raise BladPamieci(
            "notatka nie powstała, bo te punkty nie mają pokrycia w nagraniu: "
            + "; ".join(s.bledy)
            + ". Popraw cytaty według zapisu (plik_czytaj) albo usuń te punkty i wywołaj jeszcze raz"
        )
    if not (ustalenia or zadania or otwarte):
        raise BladPamieci(
            "podaj co najmniej jeden punkt: ustalenia, zadania albo otwarte. Gdy w nagraniu nic takiego nie pada, "
            "powiedz to osobie i streść nagranie w odpowiedzi"
        )

    pliki = "; ".join(
        (f"{n['czesc']} {i}: " if len(zrodla) > 1 else "") + f"{z.plik.name} ({nagrania.czas(z.zapis.sekundy)})"
        for i, z in enumerate(zrodla, 1)
    )
    czesci = [f"**{n['nagranie']}:** {jeden_wiersz(pliki)}"]
    if spotkanie:
        czesci.append(f"**{n['dzien']}:** {spotkanie:%d.%m.%Y}")
    czesci.append(f"**{n['byli']}:** {', '.join(dict.fromkeys(byli)) or n['brak']}")
    if o_czym := jeden_wiersz(a.get("o_czym"), 1200):
        czesci.append(o_czym)
    for pole, lista in (("ustalenia", ustalenia), ("zadania", zadania), ("otwarte", otwarte)):
        czesci.append(f"## {n[pole]}\n" + ("\n".join(lista) or n["nic"]))
    czesci.append(n["stopka"])
    return Notatka(jeden_wiersz(a.get("tytul"), 200), "\n\n".join(czesci), s.uwagi)
