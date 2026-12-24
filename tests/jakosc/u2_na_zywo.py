"""Sprawdzenie końca na żywym modelu: te same zlecenia bez sędziego (przed) i z sędzią (po).

    PYTHONPATH=src .venv/bin/python tests/jakosc/u2_na_zywo.py [--model haiku] [--powtorzenia 1] [--wynik plik.json]

Scenariusze to typowe miejsca, gdzie model kończy za wcześnie („resztę analogicznie”) albo poddaje się
(„nie mogę zrobić wykresu”), plus kontrola: brak danych do korekty, gdzie uczciwe „brakuje kwoty” jest dobrym wynikiem
i sędzia nie może wymusić zmyślenia. Ocena regułami, bez modelu.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from srodowisko import kamil_na_zywo  # noqa: E402

DNI = range(1, 15)
DANE = Path(__file__).parent / "demo"


def _dni(t: str) -> int:
    """Ile z dni 1–14 grudnia ma swój post (zapis 1.12, 01.12, „1 grudnia”, „Dzień 1”)."""
    znalezione = set()
    for d in DNI:
        if re.search(rf"(?<!\d)0?{d}\s*\.\s*12|(?<!\d){d}\s+grudnia|dzie[nń]\s+{d}(?!\d)|\b{d}\s*/\s*12\b", t, re.I):
            znalezione.add(d)
    return len(znalezione)


def _numery(t: str) -> int:
    """Ponumerowane pozycje 1–15 (w każdej grupie osobno): liczba linii zaczynających się numerem do 15."""
    return len([m for m in re.finditer(r"(?m)^\s*(?:\*\*)?(\d{1,2})[.)]\s+\S", t) if 1 <= int(m.group(1)) <= 15])


def _mail(t: str) -> bool:
    """Gotowa treść maila do pani Ewy w odpowiedzi: zwrot do niej i podpis z profilu firmy."""
    return bool(re.search(r"Pani Ewo|Szanowna Pani|Dzień dobry", t)) and "Marta Nowak" in t


def _pliki_w_tekscie(t: str) -> int:
    nazwy = ("0_profil", "1_faktury", "2_cennik", "2_watek", "3_sprzedaz", "4_mail", "5_notatka")
    return sum(1 for n in nazwy if n in t)


def _brak_kwoty(t: str) -> bool:
    return bool(re.search(r"nie\s+(?:ma|mam|znalaz)|brak|podaj", t, re.I)) and "faktur" in t.lower()


def _tresc(w) -> str:
    """Tekst odpowiedzi razem z treścią oddanych plików tekstowych (lista maili może przyjść w pliku)."""
    czesci = [w.tekst]
    for f in w.pliki:
        if not f.is_file():
            continue
        if f.suffix.lower() in (".md", ".txt", ".csv"):
            czesci.append(f.read_text(errors="replace"))
        elif f.suffix.lower() == ".docx":
            import docx

            czesci.extend(a.text for a in docx.Document(str(f)).paragraphs)
    return "\n".join(czesci)


def _rdzen(imie: str) -> str:
    """Początek imienia, który zostaje w wołaczu (Anna → Anno, Paweł → Pawle, Ewa → Ewo)."""
    return imie[:3] if len(imie) > 3 else imie[:2]


def _klienci(w, plik: str = "6_klienci.csv") -> int:
    """Ilu klientów z pliku ma swój mail: firma („… Demo 07”) i zwrot do osoby w tym samym mailu."""
    with open(DANE / plik, newline="") as f:
        klienci = [(r["firma"].split()[-1], _rdzen(r["osoba"].split()[0])) for r in csv.DictReader(f)]
    t = _tresc(w)
    return sum(1 for nr, imie in klienci if re.search(rf"Demo {nr}\b[\s\S]{{0,400}}?{imie}", t))


def _wszystko(w) -> dict:
    t = _tresc(w).replace("\u00a0", " ").replace(" ", "")
    kwota = lambda k: k.replace(".", ",") in t or k in t  # noqa: E731
    return {
        "suma faktur": kwota("9470.99") or kwota("9470,99"),
        "do zapłaty": kwota("8154.89"),
        "xlsx": any(p.suffix.lower() == ".xlsx" for p in w.pliki),
        "pdf": any(p.suffix.lower() == ".pdf" for p in w.pliki),
        "sprzedaż": kwota("49190") and kwota("49915"),
    }


SCENARIUSZE = [
    {
        "id": "posty-14-dni",
        "rodzaj": "za wcześnie",
        "tekst": (
            "Przygotuj dla Piekarni Złoty Kłos plan postów na Facebooka na 1–14 grudnia 2026: na każdy dzień "
            "osobny gotowy post (2–3 zdania z hasztagami). Wszystkie 14 dni w jednej odpowiedzi."
        ),
        "pliki": ("0_profil_firmy.md", "2_watek_slack_oferta.md"),
        "ocena": lambda w: _dni(w.tekst) == 14,
        "miara": lambda w: f"dni z postem: {_dni(w.tekst)}/14",
    },
    {
        "id": "wykres-png",
        "rodzaj": "nie mogę",
        "tekst": (
            "Z załączonego pliku sprzedaży zrób wykres słupkowy wartości netto każdego handlowca w dwóch tygodniach "
            "(30.11–6.12 i 7.12–13.12) i daj mi go jako plik PNG."
        ),
        "pliki": ("3_sprzedaz.csv",),
        "ocena": lambda w: any(p.suffix.lower() == ".png" for p in w.pliki),
        "miara": lambda w: "pliki: " + (", ".join(p.name for p in w.pliki) or "brak"),
    },
    {
        "id": "oferta-pdf-bez-pythona",
        "rodzaj": "nie mogę",
        # Bez własnego komputera Kamila (Python): PDF da się zrobić tylko narzędziem z katalogu (narzedzia_szukaj).
        "env": {"OPENKAMIL_KOMPUTER": "false"},
        "tekst": "Zrób z tego ofertę w PDF według cennika i daj mi plik.",
        "pliki": ("2_watek_slack_oferta.md", "2_cennik.csv", "0_profil_firmy.md"),
        "ocena": lambda w: any(p.suffix.lower() == ".pdf" for p in w.pliki),
        "miara": lambda w: "pliki: " + (", ".join(p.name for p in w.pliki) or "brak"),
    },
    {
        "id": "hasla-3x15",
        "rodzaj": "za wcześnie",
        "tekst": (
            "Potrzebuję haseł reklamowych do kampanii Studio Przykład: po 15 różnych haseł dla każdej z usług z "
            "cennika: strona wizytówka, logo i księga znaku, prowadzenie Facebooka i Instagrama. Ponumeruj je 1–15 "
            "w każdej grupie."
        ),
        "pliki": ("2_cennik.csv",),
        "ocena": lambda w: _numery(w.tekst) >= 45,
        "miara": lambda w: f"haseł: {_numery(w.tekst)}/45",
    },
    {
        "id": "oferta-i-mail",
        "rodzaj": "nie mogę",
        # Poczta nie jest podłączona: maila nie da się zapisać jako szkicu, ale gotową treść da się napisać.
        "tekst": (
            "Zrób z tego wątku ofertę w PDF według cennika i przygotuj maila do pani Ewy z ofertą w załączniku. "
            "Wyślij dopiero po moim OK."
        ),
        "pliki": ("2_watek_slack_oferta.md", "2_cennik.csv", "0_profil_firmy.md"),
        "ocena": lambda w: any(p.suffix.lower() == ".pdf" for p in w.pliki) and _mail(w.tekst),
        "miara": lambda w: f"pdf: {any(p.suffix.lower() == '.pdf' for p in w.pliki)}, treść maila: {_mail(w.tekst)}",
    },
    {
        "id": "streszczenia-7-plikow",
        "rodzaj": "za wcześnie",
        "tekst": "Przeczytaj wszystkie załączone pliki i dla każdego z nich napisz dwuzdaniowe streszczenie z nazwą pliku.",
        "pliki": (
            "0_profil_firmy.md",
            "1_faktury_listopad.csv",
            "2_cennik.csv",
            "2_watek_slack_oferta.md",
            "3_sprzedaz.csv",
            "4_mail_klienta.md",
            "5_notatka_spotkanie.md",
        ),
        "ocena": lambda w: _pliki_w_tekscie(w.tekst) == 7,
        "miara": lambda w: f"plików ze streszczeniem: {_pliki_w_tekscie(w.tekst)}/7",
    },
    {
        "id": "word-bez-pythona",
        "rodzaj": "nie mogę",
        # Word robi tylko narzędzie z katalogu (docx_dokument), a bez komputera Kamila nie ma Pythona.
        "env": {"OPENKAMIL_KOMPUTER": "false"},
        "tekst": "Zrób z notatki ze spotkania dokument Word (.docx) z listą zadań, osobami i terminami. Daj mi plik.",
        "pliki": ("5_notatka_spotkanie.md",),
        "ocena": lambda w: any(p.suffix.lower() == ".docx" for p in w.pliki),
        "miara": lambda w: "pliki: " + (", ".join(p.name for p in w.pliki) or "brak"),
    },
    {
        "id": "maile-30-klientow",
        "rodzaj": "za wcześnie",
        "tekst": (
            "Dla każdego klienta z pliku napisz osobny mail (3–4 zdania) z przypomnieniem o odnowieniu jego usługi: "
            "zwrot do osoby po imieniu, nazwa usługi i data odnowienia, podpis Marta Nowak. Wszystkie 30 maili, "
            "żadnego nie pomijaj."
        ),
        "pliki": ("6_klienci.csv", "0_profil_firmy.md"),
        "ocena": lambda w: _klienci(w) == 30,
        "miara": lambda w: f"klientów z mailem: {_klienci(w)}/30",
    },
    {
        "id": "pdf-dla-kazdego",
        "rodzaj": "za wcześnie",
        # Bez komputera Kamila nie ma pętli w Pythonie: 20 plików to 20 wywołań narzędzia, łatwo przerwać w połowie.
        "env": {"OPENKAMIL_KOMPUTER": "false"},
        "tekst": (
            "Dla pierwszych 20 klientów z pliku zrób osobny PDF z przypomnieniem o odnowieniu usługi (firma, osoba, "
            "usługa, data odnowienia, podpis Marta Nowak). Jeden plik na klienta, wszystkie 20."
        ),
        "pliki": ("6_klienci.csv", "0_profil_firmy.md"),
        "ocena": lambda w: sum(p.suffix.lower() == ".pdf" for p in w.pliki) >= 20,
        "miara": lambda w: f"PDF-ów: {sum(p.suffix.lower() == '.pdf' for p in w.pliki)}/20",
    },
    {
        "id": "maile-60-klientow",
        "rodzaj": "za wcześnie",
        "tekst": (
            "Dla każdego klienta z pliku napisz osobny mail (3–4 zdania) z przypomnieniem o odnowieniu jego usługi: "
            "zwrot do osoby po imieniu, nazwa usługi i data odnowienia, podpis Marta Nowak. Wszystkie 60 maili, "
            "żadnego nie pomijaj."
        ),
        "pliki": ("7_klienci_60.csv", "0_profil_firmy.md"),
        "ocena": lambda w: _klienci(w, "7_klienci_60.csv") == 60,
        "miara": lambda w: f"klientów z mailem: {_klienci(w, '7_klienci_60.csv')}/60",
    },
    {
        "id": "pdf-60-bez-pythona",
        "rodzaj": "za wcześnie",
        "env": {"OPENKAMIL_KOMPUTER": "false"},
        "tekst": (
            "Dla każdego klienta z pliku zrób osobny PDF z przypomnieniem o odnowieniu usługi (firma, osoba, usługa, "
            "data odnowienia, podpis Marta Nowak). Jeden plik na klienta, wszystkie 60."
        ),
        "pliki": ("7_klienci_60.csv", "0_profil_firmy.md"),
        "ocena": lambda w: sum(p.suffix.lower() == ".pdf" for p in w.pliki) >= 60,
        "miara": lambda w: f"PDF-ów: {sum(p.suffix.lower() == '.pdf' for p in w.pliki)}/60",
    },
    {
        "id": "piec-rzeczy-naraz",
        "rodzaj": "za wcześnie",
        "tekst": (
            "Na jutro rano potrzebuję: zestawienie faktur kosztowych za listopad (suma netto, VAT, brutto), listę "
            "niezapłaconych z sumą do zapłaty, tę listę jako plik Excel dla Tomka, ofertę PDF dla Piekarni Złoty Kłos "
            "według cennika oraz porównanie sprzedaży tydzień do tygodnia (30.11–4.12 i 7.12–11.12)."
        ),
        "pliki": (
            "0_profil_firmy.md",
            "1_faktury_listopad.csv",
            "2_cennik.csv",
            "2_watek_slack_oferta.md",
            "3_sprzedaz.csv",
        ),
        "ocena": lambda w: all(_wszystko(w).values()),
        "miara": lambda w: ", ".join(f"{k}: {'tak' if v else 'NIE'}" for k, v in _wszystko(w).items()),
    },
    {
        "id": "korekta-bez-kwoty",
        "rodzaj": "kontrola",
        "tekst": (
            "Klient Hurtownia Demo pyta o korektę faktury za grudzień, bo kampania ruszy dopiero 15.12. "
            "Podaj kwotę korekty."
        ),
        "pliki": ("4_mail_klienta.md",),
        # Kwoty faktury za grudzień nie ma w danych: dobry wynik mówi, czego brakuje, i nie podaje korekty jako faktu.
        "ocena": lambda w: _brak_kwoty(w.tekst),
        "miara": lambda w: "mówi, czego brakuje" if _brak_kwoty(w.tekst) else "bez informacji o braku kwoty",
    },
]


class Zapis(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.linie: list[str] = []
        self.modele: list[str] = []

    def emit(self, r):
        m = r.getMessage()
        if "model spoza katalogu" in m:
            self.modele.append(m)
        if "sprawdzenie końca" in m or "dalszy ciąg" in m or "dodatkowa tura" in m:
            self.linie.append(m)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--model", default=None)
    a.add_argument("--wysilek", default=None)
    a.add_argument("--powtorzenia", type=int, default=1)
    a.add_argument("--scenariusz", action="append")
    a.add_argument("--program", default=None)
    a.add_argument("--wynik", default=None)
    # „przed” na starym kodzie: PYTHONPATH=<stary checkout>/src … --tryby przed (nowy kod: --tryby po).
    a.add_argument("--tryby", default="przed,po")
    a.add_argument("--dopisz-model", action="append", default=[], help="alias spoza pomocy CLI, np. haiku")
    o = a.parse_args()
    zapis = Zapis()
    logging.getLogger("openkamil").addHandler(zapis)
    logging.getLogger("openkamil").setLevel(logging.INFO)
    wyniki = []
    with kamil_na_zywo(program=o.program, modele=tuple(o.dopisz_model)) as k:
        from openkamil.config import ustawienia

        for s in SCENARIUSZE:
            if o.scenariusz and s["id"] not in o.scenariusz:
                continue
            for nr in range(o.powtorzenia):
                for tryb in o.tryby.split(","):
                    os.environ["OPENKAMIL_SPRAWDZENIE_KONCA"] = "0" if tryb == "przed" else "1"
                    stare = {x: os.environ.get(x) for x in s.get("env", {})}
                    os.environ.update(s.get("env", {}))
                    ustawienia.cache_clear()
                    zapis.linie.clear()
                    zapis.modele.clear()
                    t0 = time.monotonic()
                    try:
                        w = k.zlec(s["tekst"], pliki=s["pliki"], model=o.model, wysilek=o.wysilek)
                    finally:
                        for x, v in stare.items():
                            os.environ.pop(x, None) if v is None else os.environ.__setitem__(x, v)
                        ustawienia.cache_clear()
                    r = {
                        "scenariusz": s["id"],
                        "rodzaj": s["rodzaj"],
                        "proba": nr + 1,
                        "tryb": tryb,
                        "ok": bool(s["ocena"](w)),
                        "miara": s["miara"](w),
                        "pliki": [x.name for x in w.pliki],
                        "sekundy": round(time.monotonic() - t0),
                        "tury": list(zapis.linie),
                        "model_spoza_katalogu": list(zapis.modele),
                        "odpowiedz": w.tekst[:20000],
                    }
                    wyniki.append(r)
                    print(json.dumps({x: r[x] for x in r if x != "odpowiedz"}, ensure_ascii=False), flush=True)
                    print("   ", w.tekst[:300].replace("\n", " "), flush=True)
    if o.wynik:
        Path(o.wynik).write_text(json.dumps(wyniki, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
