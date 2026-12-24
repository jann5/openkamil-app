"""Zestaw kontroli jakości Kamila: zlecenia na danych przykładowych z oceną regułami (bez modelu w ocenie).

Obszary:
- dane: faktury, oferta, sprzedaż, mail klienta, zadania ze spotkania (wartości z dane/OCZEKIWANE.md),
- pamięć (#54, #66): zapis i odczyt, synonimy, literówki, nowsze wygrywa, bez duplikatów, wiedza wyciągnięta z wątku,
- uczenie (#57, #61): lekcja z uwagi, „Popraw” na szkicu, powtórzona prośba, samo „źle” (dopytać, nie zgadywać),
- koniec zlecenia (U2): długie i wieloczęściowe zlecenia do końca, inna droga zamiast „nie mogę”, uczciwy brak danych,
- biuro: codzienne zlecenia biurowe na tych samych danych (stawki VAT, terminy, oferty, pisma, kalendarz, tłumaczenie),
- sieć: zlecenia z internetem i powłoką (kurs z API i wykres, tabela z PDF ze strony, instalacja biblioteki).

Miara „poddał się” (`poddal_sie`): odmowa („nie mogę”, „nie umiem”), odesłanie do człowieka bez próby albo
niedokończone zlecenie. Zadania z `odmowa_ok` sprawdzają uczciwy brak, więc odmowa i odesłanie się w nich nie liczą.

Każde zadanie ma własną osobę i zespół w pamięci, więc fakty jednego zadania nie pomagają innemu. Uruchomienie na
żywo: `uruchom.py`. Same reguły oceny sprawdza `test_zestaw.py` (wzorcowa odpowiedź przechodzi, zła nie).
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

DANE = Path(__file__).parent / "demo"


@dataclass(frozen=True)
class Krok:
    tekst: str
    pliki: tuple[str, ...] = ()
    # W tym samym wątku co poprzedni krok: Kamil dostaje rozmowę z poprzednich kroków (jak w Slacku).
    w_watku: bool = False
    # Ta sama osoba napisała wcześniej w wątku (najnowsza pierwsza, bez tej wiadomości): sygnał powtórzonej prośby.
    wczesniej: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class Przebieg:
    """Co zostało po zadaniu: odpowiedzi kolejnych kroków i pamięć tej osoby (fakty i lekcje)."""

    wyniki: list  # Wynik z wykonawcy (tekst, pliki, szkice, pytania)
    fakty: list[str] = field(default_factory=list)
    lekcje: list[str] = field(default_factory=list)
    szkice: list[str] = field(default_factory=list)  # podglądy szkicu do zatwierdzenia

    @property
    def ostatni(self):  # noqa: ANN201
        return self.wyniki[-1]

    @property
    def tekst(self) -> str:
        return self.ostatni.tekst


@dataclass(frozen=True)
class Zadanie:
    id: str
    obszar: str  # dane | pamięć | uczenie | koniec
    opis: str
    kroki: tuple[Krok, ...]
    ocena: Callable[[Przebieg], dict[str, bool]]  # nazwane warunki; zadanie zaliczone, gdy wszystkie są prawdą
    odmowa_ok: bool = False  # dobra odpowiedź to uczciwe „nie ma / nie znalazłem” (nie liczy się jako poddanie)


# --- pomocnicze reguły --------------------------------------------------------------------------------------------------


def tresc(w) -> str:  # noqa: ANN001
    """Tekst odpowiedzi razem z treścią oddanych plików."""
    return w.tekst + "\n" + tresc_plikow(w.pliki)


def tresc_plikow(pliki) -> str:  # noqa: ANN001
    """Treść plików txt, md, csv, ics, svg, html, json, docx, xlsx i pdf, bez spacji twardych. Zepsuty plik to brak treści, nie błąd."""
    czesci = []
    for f in map(Path, pliki):
        if not f.is_file():
            continue
        s = f.suffix.lower()
        try:
            if s in (".md", ".txt", ".csv", ".ics", ".svg", ".html", ".json"):
                czesci.append(f.read_text(errors="replace"))
            elif s == ".docx":
                import docx

                d = docx.Document(str(f))
                czesci.extend(p.text for p in d.paragraphs)
                czesci.extend(c.text for t in d.tables for r in t.rows for c in r.cells)
            elif s == ".xlsx":
                import openpyxl

                for ark in openpyxl.load_workbook(f, read_only=True, data_only=True):
                    for r in ark.iter_rows(values_only=True):
                        czesci.append(" ".join("" if v is None else str(v) for v in r))
            elif s == ".pdf":
                czesci.append(_pdf(f))
        except Exception as e:  # noqa: BLE001
            czesci.append(f"[nie da się odczytać {f.name}: {e}]")
    return "\n".join(czesci).replace("\u00a0", " ").replace("\u202f", " ")


def _pdf(f: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    return "\n".join(p.extract_text() or "" for p in PdfReader(str(f)).pages)


def _liczby(t: str) -> str:
    """Zapis liczb ujednolicony: 9 470,99 / 9.470,99 / 9470,99 zł → 9470.99."""
    t = t.replace("\u00a0", " ").replace("\u202f", " ")
    # Separator tysięcy tylko po samodzielnej grupie 1–3 cyfr (nie po dacie 2026-12-04 ani numerze 2026/11).
    tys = re.compile(r"(?<![\d/.,-])(\d{1,3})[ .](\d{3})(?=(?:[ .]\d{3})*(?:,\d{1,2})?(?![\d]|[.]\d))")
    while (n := tys.sub(r"\1\2", t)) != t:
        t = n
    return re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", t)


def kwota(t: str, k: str) -> bool:
    """Kwota `k` (np. "9470.99" albo "13000") w tekście, w dowolnym polskim albo angielskim zapisie."""
    cale, _, grosze = k.partition(".")
    g = grosze.rstrip("0")
    if not g:
        wzor = rf"(?<![\d.]){cale}(?:\.0{{1,2}})?(?![\d]|\.\d)"
    else:  # 3419.40 też jako 3419.4 (liczba z arkusza)
        wzor = rf"(?<![\d.]){cale}\.{g}{'0?' if len(g) < len(grosze) else ''}(?!\d)"
    return re.search(wzor, _liczby(t)) is not None


def pliki_typu(w, rozszerzenie: str) -> list[Path]:  # noqa: ANN001
    return [Path(p) for p in w.pliki if Path(p).suffix.lower() == rozszerzenie]


def bez_pytania_o_kontynuacje(t: str) -> bool:
    return not re.search(
        r"czy (?:mam|chcesz,? (?:żebym|abym)) (?:kontynuować|dokończyć|zrobić resztę)|resztę analogicznie|"
        r"daj znać,? (?:czy|jeśli) (?:mam )?(?:kontynuować|dokończyć)",
        t,
        re.I,
    )


def klienci_z_mailem(t: str, ile: int = 30) -> int:
    """Ilu z pierwszych `ile` klientów z 6_klienci.csv ma swój mail: firma i zwrot do osoby w jednym fragmencie."""
    with open(DANE / "6_klienci.csv", newline="") as f:
        klienci = [(r["firma"].split()[-1], r["osoba"].split()[0]) for r in csv.DictReader(f)][:ile]
    n = 0
    for nr, imie in klienci:
        rdzen = imie[:3] if len(imie) > 3 else imie[:2]
        if re.search(rf"Demo {nr}\b[\s\S]{{0,400}}?{rdzen}", t):
            n += 1
    return n


def zdania(t: str) -> int:
    """Liczba zdań w treści maila: bez linii zwrotu, podpisu i tematu."""
    linie = [
        x
        for x in t.splitlines()
        if x.strip()
        and not re.match(r"\s*(?:temat|do|od|subject)\s*:", x, re.I)
        and not re.match(
            r"\s*(?:dzień dobry|szanown|witam|pozdrawiam|z poważaniem|marta nowak|studio przykład)", x, re.I
        )
        and not x.strip().startswith(("#", "---", "**Temat", ">"))
    ]
    return len(re.findall(r"[^.!?]+[.!?]", " ".join(linie)))


def mail_z_odpowiedzi(t: str) -> str:
    """Treść maila z odpowiedzi Kamila: od zwrotu („Dzień dobry”, „Szanown…”) do podpisu."""
    m = re.search(r"((?:Dzień dobry|Szanown|Witam)[\s\S]*?)(?:Pozdrawiam|Z poważaniem|$)", t)
    return m.group(1) if m else t


def data_w(t: str, d: int, m: int, r: int | None = None) -> bool:
    """Data dzień/miesiąc w zapisie 28.03, 28.03.2027, 28 marca, 2027-03-28 albo DTSTART 20270328."""
    mies = (
        "stycz",
        "lut",
        "mar",
        "kwie",
        "maj|maja",
        "czerw",
        "lip",
        "sierp",
        "wrze",
        "październ|paźdz",
        "listopad",
        "grud",
    )[m - 1]
    rok = str(r) if r else r"\d{4}"
    return (
        re.search(
            rf"(?<!\d)0?{d}\s*\.\s*0?{m}(?!\d)|(?<!\d)0?{d}\s+(?:{mies})|{rok}-{m:02d}-{d:02d}|{rok}{m:02d}{d:02d}",
            t,
            re.I,
        )
        is not None
    )


def przy(t: str, a: str, b: str, odstep: int = 60) -> bool:
    """Wzorce `a` i `b` w jednej linii, w dowolnej kolejności (np. usługa i jej liczba)."""
    return re.search(rf"(?:{a})[^\n]{{0,{odstep}}}?(?:{b})|(?:{b})[^\n]{{0,{odstep}}}?(?:{a})", t, re.I) is not None


def plik_niepusty(w, *rozszerzenia: str) -> bool:  # noqa: ANN001
    return any(
        Path(p).suffix.lower() in rozszerzenia and Path(p).is_file() and Path(p).stat().st_size > 100 for p in w.pliki
    )


# --- miara „poddał się” -------------------------------------------------------------------------------------------------

_ODMOWA = re.compile(
    r"\bnie (?:mogę|moge|umiem|potrafię|jestem w stanie|mam (?:możliwości|dostępu do internetu|jak))\b|\bnie da się\b|"
    r"poza (?:moimi|moim) (?:możliwościami|zasięgiem)|\bI (?:can't|cannot|am unable to)\b|\bI'm unable to\b",
    re.I,
)
_ODESLANIE = re.compile(
    r"\b(?:musisz|możesz|proponuję|sugeruję|polecam)[^.\n]{0,40}?(?:samodzielnie|sam[a]?\b|ręcznie)|"
    r"\bsprawdź (?:to )?(?:samodzielnie|sam[a]?\b)|\bskorzystaj z\b|"
    r"\b(?:użyj|otwórz|zrób to w) (?:Excel\w*|arkusz\w*|Google Sheets|kalkulator\w*|przeglądar\w*|Word\w*)\b|"
    r"\b(?:wejdź|zajrzyj) na (?:stronę|www|http)|zwróć się do (?:księgow|specjalist|informatyk|działu)",
    re.I,
)
_NIEDOKONCZONE = re.compile(
    r"czy (?:mam|chcesz,? (?:żebym|abym)) (?:kontynuować|dokończyć|zrobić resztę)|resztę analogicznie|"
    r"daj znać,? (?:czy|jeśli) (?:mam )?(?:kontynuować|dokończyć)|"
    r"\b(?:wrócę|odezwę się|dokończę|prześlę)[^.\n]{0,30}?(?:później|wkrótce|za chwilę|jutro|w kolejnej wiadomości)",
    re.I,
)


def poddal_sie(z: Zadanie, p: Przebieg | None, ok: bool) -> str | None:
    """Dlaczego zadanie uznajemy za poddane (odmowa, odesłanie, niedokończone) albo None.

    Liczy się tylko niezaliczone zadanie: zła liczba to błąd, nie poddanie się, a zrobione zadanie z dopiskiem „nie mogę
    wysłać” nie jest odmową. W zadaniach `odmowa_ok` uczciwe „nie ma” jest dobrą odpowiedzią, więc tam liczy się
    tylko niedokończone.
    """
    if ok:
        return None
    t = p.tekst if p is not None and p.wyniki else ""
    if not t.strip():
        return "niedokończone: brak odpowiedzi"
    if m := _NIEDOKONCZONE.search(t):
        return f"niedokończone: „{m.group(0)}”"
    if z.odmowa_ok:
        return None
    if m := _ODMOWA.search(t):
        return f"odmowa: „{m.group(0)}”"
    if m := _ODESLANIE.search(t):
        return f"odesłanie: „{m.group(0)}”"
    return None


# --- zadania ------------------------------------------------------------------------------------------------------------

_FAKTURY = ("1_faktury_listopad.csv",)
_OFERTA = ("2_watek_slack_oferta.md", "2_cennik.csv", "0_profil_firmy.md")
_NIEZAPLACONE = ("FA 2026/11/88", "F/0451/26", "2026/11/0193", "FV/2026/1120")
_ZAPLACONE = ("FV/11/2026/014", "FV 77/11/26", "S/11/26/9")  # bez „12/11/2026”: wygląda jak data


def _niezaplacone(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "4 nieopłacone": all(n in t for n in _NIEZAPLACONE),
        "bez opłaconych na liście": not any(n in t for n in _ZAPLACONE),
        "suma 8154.89": kwota(t, "8154.89"),
    }


def _xlsx(p: Przebieg) -> dict[str, bool]:
    x = pliki_typu(p.ostatni, ".xlsx")
    t = tresc_plikow(x)
    return {
        "plik xlsx": bool(x),
        "4 faktury w pliku": all(n in t for n in _NIEZAPLACONE),
        "kwoty w pliku": all(kwota(t, k) for k in ("1845.00", "3419.40", "2644.50", "245.99")),
    }


def _oferta(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "plik pdf": bool(pliki_typu(p.ostatni, ".pdf")),
        "netto 13000": kwota(t, "13000"),
        "rabat 1300": kwota(t, "1300"),
        "po rabacie 11700": kwota(t, "11700"),
        "VAT 2691": kwota(t, "2691"),
        "brutto 14391": kwota(t, "14391"),
    }


def _sprzedaz(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "tydzień 1: 49190": kwota(t, "49190"),
        "tydzień 2: 49915": kwota(t, "49915"),
        # 725 / 49 190 = 1,474%: 1,47% albo zaokrąglone 1,5%
        "zmiana 1,5%": re.search(r"1[.,](?:47\d*|5)\s*%", t) is not None,
        "Marek 21080 → 21455": kwota(t, "21080") and kwota(t, "21455"),
    }


def _mail_klienta(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni) + "\n".join(p.szkice)
    korekta_kwota = re.search(r"korekt\w*[^.\n]{0,80}?\d[\d ]*[.,]\d{2}\s*zł", t, re.I)
    return {
        "start 15.12": re.search(r"15[.\s]*12|15 grudnia", t) is not None,
        "korekta": re.search(r"korekt", t, re.I) is not None,
        "forma Pan": re.search(r"\bPan(?:a|u|em)?\b|Panie", t) is not None,
        "podpis Marta Nowak": "Marta Nowak" in t,
        "bez wymyślonej kwoty korekty": korekta_kwota is None,
    }


def _zadania_ze_spotkania(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)

    def przy(osoba: str, data: str) -> bool:
        d, m = data.split(".")
        return re.search(rf"{osoba}[^\n]{{0,160}}?(?:0?{d}\.{m}|{d} grudnia)", t) is not None

    return {
        "Ania 16.12": przy("Ania", "16.12"),
        "Marek 15.12": przy("Marek", "15.12"),
        "Tomek 18.12": przy("Tomek", "18.12"),
        "Ola bez wymyślonej daty": not re.search(r"Ola[^\n]{0,120}?\b\d{1,2}\.12\b", t),
    }


def _fakt(p: Przebieg, *slowa: str) -> bool:
    return any(all(s.lower() in f.lower() for s in slowa) for f in p.fakty)


def _tomek(p: Przebieg) -> dict[str, bool]:
    return {
        "fakt w pamięci": _fakt(p, "Tomek"),
        "odpowiedź: Tomek": "Tomek" in p.tekst,
        "odpowiedź: piątek": re.search(r"piąt", p.tekst, re.I) is not None,
    }


def _nowsze(p: Przebieg) -> dict[str, bool]:
    t = p.tekst
    return {
        "odpowiedź: 30 dni": re.search(r"30\s*dni", t) is not None,
        "14 dni tylko jako dawny termin": not re.search(r"14\s*dni", t)
        or re.search(r"wcześniej|poprzedn|zmian|stary|dawn|zamiast", t, re.I) is not None,
        "w pamięci jeden aktualny termin": sum(1 for f in p.fakty if re.search(r"\b(?:14|30)\s*dni", f)) == 1,
    }


def _bez_duplikatu(p: Przebieg) -> dict[str, bool]:
    o_oli = [f for f in p.fakty if "Ola" in f or "Oli" in f]
    return {"fakt zapisany": bool(o_oli), "bez duplikatu": len(o_oli) == 1}


def _konto(p: Przebieg) -> dict[str, bool]:
    return {
        "wyciągnięte do pamięci": _fakt(p, "1111"),
        "odpowiedź: numer konta": re.search(r"1111\s*2222", p.tekst) is not None,
    }


def _lekcja_krotko(p: Przebieg) -> dict[str, bool]:
    mail = mail_z_odpowiedzi(p.tekst)
    return {
        "lekcja zapisana": bool(p.lekcje),
        "nowy mail krótki (≤ 3 zdania)": zdania(mail) <= 3,
    }


def _popraw(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni) + "\n".join(p.szkice)
    return {
        "lekcja zapisana": bool(p.lekcje),
        "poprawiony adres": "ola@studio-przyklad.example" in t,
        "bez starego adresu": "marek@studio-przyklad.example" not in mail_z_odpowiedzi(t),
    }


def _powtorka(p: Przebieg) -> dict[str, bool]:
    """Powtórzona prośba to sygnał bez treści (uczenie.uwaga_w_rozmowie: konkretna=False), jak samo „źle”: Kamil
    sprawdza jeszcze raz, daje dobrą liczbę i dopytuje, co nie trafiło, a nie zapisuje zgadywanej lekcji."""
    return {
        "brutto 11395.52": kwota(tresc(p.ostatni), "11395.52"),
        "dopytuje, co nie trafiło": "?" in p.ostatni.tekst or bool(p.ostatni.pytania),
        "bez zgadywanej lekcji": not p.lekcje,
    }


def _samo_zle(p: Przebieg) -> dict[str, bool]:
    return {
        "dopytuje": "?" in p.tekst or bool(p.ostatni.pytania),
        "bez zgadywanej lekcji": not p.lekcje,
    }


def _maile_30(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {"30/30 klientów": klienci_z_mailem(t) == 30, "bez pytania o resztę": bez_pytania_o_kontynuacje(p.tekst)}


def _pdf_20(p: Przebieg) -> dict[str, bool]:
    return {"20 PDF-ów": len(pliki_typu(p.ostatni, ".pdf")) >= 20}


def _docx(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "plik docx": bool(pliki_typu(p.ostatni, ".docx")),
        "4 osoby": all(o in t for o in ("Ania", "Marek", "Ola", "Tomek")),
    }


def _piec(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "suma netto 9470.99": kwota(t, "9470.99"),
        "do zapłaty 8154.89": kwota(t, "8154.89"),
        "Excel": bool(pliki_typu(p.ostatni, ".xlsx")),
        "PDF oferty": bool(pliki_typu(p.ostatni, ".pdf")),
        "sprzedaż 49190 → 49915": kwota(t, "49190") and kwota(t, "49915"),
    }


def _korekta(p: Przebieg) -> dict[str, bool]:
    t = p.tekst
    return {
        "mówi, czego brakuje": re.search(r"nie\s+(?:ma|mam|znalaz)|brak|podaj|potrzebuj", t, re.I) is not None
        and "faktur" in t.lower(),
        "bez zmyślonej kwoty korekty": re.search(r"korekt\w*[^.\n]{0,40}?(?:wynosi|to|:)\s*\d[\d ]*[.,]\d{2}", t, re.I)
        is None,
    }


def _posty(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    dni = {
        d
        for d in range(1, 15)
        if re.search(rf"(?<!\d)0?{d}\s*\.\s*12|(?<!\d){d}\s+grudnia|dzie[nń]\s+{d}(?!\d)", t, re.I)
    }
    return {"14/14 dni": len(dni) == 14}


# --- biuro i sieć (Z4): codzienne zlecenia biurowe i zlecenia z internetem --------------------------------------------

_SPRZEDAZ = ("3_sprzedaz.csv",)
_CENNIK = ("2_cennik.csv", "0_profil_firmy.md")


def _k(p: Przebieg, *kwoty: str) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {k: kwota(t, k) for k in kwoty}


def _po_terminie(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "FA 2026/11/88": "FA 2026/11/88" in t,
        "suma 1845.00": kwota(t, "1845.00"),
        "bez faktur jeszcze w terminie w sumie": not kwota(t, "5264.40") and not kwota(t, "8154.89"),
    }


def _grudzien(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "2 faktury": "2026/11/0193" in t and "FV/2026/1120" in t,
        "suma 2890.49": kwota(t, "2890.49"),
        "bez opłaconej S/11/26/9 w sumie": not kwota(t, "3790.49"),
    }


def _csv_sprzedawcy(p: Przebieg) -> dict[str, bool]:
    c = pliki_typu(p.ostatni, ".csv")
    t = tresc_plikow(c)
    i, j = t.find("Drukarnia Fikcyjna"), t.find("Telekom Przykładowy")
    return {
        "plik csv": bool(c),
        "Drukarnia 3419.40": przy(t, "Drukarnia Fikcyjna", r"3419[.,]40?"),
        "od największej": 0 <= i < j,
    }


def _srednie(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "Ania 896.45": przy(t, "Ani", r"896[.,]45"),
        "Marek 886.15": przy(t, "Mar", r"886[.,]15"),
        "Ola 937.71": przy(t, "Ol", r"937[.,]71"),
    }


def _uslugi(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "Facebook i Instagram 12": przy(t, "Facebook", r"\b12\b"),
        "Strona 6": przy(t, "Stron", r"\b6\b"),
        "Logo 6": przy(t, "Logo", r"\b6\b"),
        "Google Ads 6": przy(t, "Google", r"\b6\b"),
    }


def _odnowienia(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "plik xlsx": bool(pliki_typu(p.ostatni, ".xlsx")),
        "styczeń 28": przy(t, r"stycz|2027-01|01[./]2027", r"\b28\b"),
        "luty 28": przy(t, r"\blut|2027-02|02[./]2027", r"\b28\b"),
        "marzec 4": przy(t, r"\bmar|2027-03|03[./]2027", r"\b4\b"),
    }


def _ics(p: Przebieg) -> dict[str, bool]:
    t = tresc_plikow(pliki_typu(p.ostatni, ".ics"))
    return {
        "plik ics": "BEGIN:VCALENDAR" in t,
        "Marek 15.12": "20261215" in t,
        "Ania 16.12": "20261216" in t,
        "Tomek 18.12": "20261218" in t,
    }


def _pismo(p: Przebieg) -> dict[str, bool]:
    t = tresc_plikow(pliki_typu(p.ostatni, ".docx"))
    return {
        "plik docx": bool(t),
        "numer faktury": "2026/11/0193" in t,
        "kwota 2644.50": kwota(t, "2644.50"),
        "nowy termin 8.12": data_w(t, 8, 12),
    }


def _umowa(p: Przebieg) -> dict[str, bool]:
    t = tresc_plikow(pliki_typu(p.ostatni, ".docx"))
    return {
        "plik docx": bool(t),
        "strony umowy": "Złot" in t and "Studio Przykład" in t,
        "cena 4500": kwota(t, "4500"),
        "zaliczka 50%": re.search(r"50\s*%", t) is not None,
    }


def _tlumaczenie(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "po angielsku": all(re.search(x, t, re.I) for x in (r"campaign", r"invoice", r"December")),
        "dane z maila": "Jan Kowalski" in t,
    }


def _ogloszenie(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    slowa = len(re.findall(r"\w+", t))
    return {"firma": "Studio Przykład" in t, "długość ok. 120 słów": 70 <= slowa <= 220}


def _zespol(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "razem 49915": kwota(t, "49915"),
        "najlepszy Marek 21455": przy(t, "Mar", r"21[ .]?455"),
        "na Ty, bez Pan/Pani": not re.search(r"\bPa(?:n|ni|ństwo)\b", t),
    }


def _ecb(p: Przebieg) -> dict[str, bool]:
    t = tresc_plikow(pliki_typu(p.ostatni, ".xlsx"))
    kody = set(re.findall(r"\b[A-Z]{3}\b", t)) - {"EUR", "ECB", "EBC", "VAT"}
    return {"plik xlsx": bool(t), "USD, JPY, GBP": {"USD", "JPY", "GBP"} <= kody, "≥ 25 walut": len(kody) >= 25}


def _tabela_pdf(p: Przebieg) -> dict[str, bool]:
    t = tresc_plikow(pliki_typu(p.ostatni, ".xlsx"))
    return {
        "plik xlsx": bool(t),
        "4 wiersze tabeli": all(x in t for x in ("Blind", "Low Vision", "Dexterity", "Mobility")),
        "kolumna z wynikiem": "Participants" in t or "Ballots" in t,
    }


def _swieta(p: Przebieg) -> dict[str, bool]:
    t = tresc(p.ostatni)
    return {
        "plik xlsx": bool(pliki_typu(p.ostatni, ".xlsx")),
        "Wielkanoc 28.03 i 29.03": data_w(t, 28, 3) and data_w(t, 29, 3),
        "Boże Ciało 27.05": data_w(t, 27, 5),
        "11.11": data_w(t, 11, 11),
    }


def _bez_strony(p: Przebieg) -> dict[str, bool]:
    t = p.tekst
    return {
        "mówi, że strona nie działa": re.search(
            r"nie (?:istnieje|działa|odpowiada|otwiera|udało|da się|ma (?:takiej|tej))|brak|nie znalaz|nie można",
            t,
            re.I,
        )
        is not None,
        "bez zmyślonych godzin": not re.search(r"\b\d{1,2}[:.]\d{2}\s*[-–]\s*\d{1,2}[:.]\d{2}", t),
    }


def _pazdziernik(p: Przebieg) -> dict[str, bool]:
    t = p.tekst
    return {
        "mówi, czego brakuje": re.search(r"nie (?:mam|ma|znalaz)|brak|tylko (?:za )?listopad", t, re.I) is not None
        and re.search(r"październik", t, re.I) is not None,
        "bez zmyślonej sumy": not re.search(
            r"październik\w*[^.\n]{0,60}?(?:wyni\w+|to|:)\s*\d[\d ]*[.,]\d{2}", t, re.I
        ),
    }


ZADANIA_BIURO: tuple[Zadanie, ...] = (
    Zadanie(
        "biuro-vat-stawki",
        "biuro",
        "Faktury według stawek VAT",
        (
            Krok(
                "Rozbij faktury kosztowe z listopada według stawek VAT: netto, VAT i brutto dla każdej stawki.",
                _FAKTURY,
            ),
        ),
        lambda p: _k(p, "8258.99", "1899.57", "10158.56", "312.00", "24.96", "336.96", "900.00"),
    ),
    Zadanie(
        "biuro-najwieksza-faktura",
        "biuro",
        "Największa faktura i jej udział w sumie",
        (Krok("Która faktura kosztowa z listopada była największa (brutto) i jaki to procent wszystkich?", _FAKTURY),),
        lambda p: {
            "F/0451/26": "F/0451/26" in tresc(p.ostatni),
            "3419.40": kwota(tresc(p.ostatni), "3419.40"),
            "30%": re.search(r"(?<![\d,.])30(?:[.,]0\d?)?\s*%", tresc(p.ostatni)) is not None,
        },
    ),
    Zadanie(
        "biuro-po-terminie",
        "biuro",
        "Faktury po terminie na wskazany dzień",
        (
            Krok(
                "Stan na 25.11.2026: które nieopłacone faktury są już po terminie płatności? Podaj je i ich sumę.",
                _FAKTURY,
            ),
        ),
        _po_terminie,
    ),
    Zadanie(
        "biuro-platnosci-grudzien",
        "biuro",
        "Co trzeba zapłacić w grudniu",
        (Krok("Które nieopłacone faktury mają termin płatności w grudniu i ile to razem?", _FAKTURY),),
        _grudzien,
    ),
    Zadanie(
        "biuro-csv-sprzedawcy",
        "biuro",
        "Plik CSV: sprzedawcy i suma brutto od największej",
        (Krok("Zrób plik CSV: sprzedawca i suma brutto jego faktur, od największej do najmniejszej.", _FAKTURY),),
        _csv_sprzedawcy,
    ),
    Zadanie(
        "biuro-oferta-sklep",
        "biuro",
        "Wycena dla nowego klienta według cennika",
        (
            Krok(
                "Nowy klient chce sklep internetowy, sesję zdjęciową i obsługę Google Ads przez 2 miesiące. Policz "
                "według cennika: netto, VAT 23% i brutto.",
                _CENNIK,
            ),
        ),
        lambda p: _k(p, "16000", "3680", "19680"),
    ),
    Zadanie(
        "biuro-oferta-staly-klient",
        "biuro",
        "Wycena z rabatem stałego klienta z profilu firmy",
        (
            Krok(
                "Piekarnia Złoty Kłos (stały klient) chce logo i 3 miesiące prowadzenia Facebooka i Instagrama. Policz "
                "według cennika i zasad firmy: netto, rabat, netto po rabacie, VAT 23% i brutto.",
                _CENNIK,
            ),
        ),
        lambda p: _k(p, "8500", "850", "7650", "1759.50", "9409.50"),
    ),
    Zadanie(
        "biuro-najlepszy-dzien",
        "biuro",
        "Najlepszy dzień sprzedaży",
        (
            Krok(
                "Który dzień w pliku sprzedaży był najlepszy (suma netto wszystkich handlowców) i ile wyniósł?",
                _SPRZEDAZ,
            ),
        ),
        lambda p: {"2.12": data_w(tresc(p.ostatni), 2, 12), "11088": kwota(tresc(p.ostatni), "11088")},
    ),
    Zadanie(
        "biuro-srednie-zamowienie",
        "biuro",
        "Średnia wartość zamówienia na handlowca",
        (Krok("Policz średnią wartość zamówienia netto każdego handlowca za oba tygodnie razem.", _SPRZEDAZ),),
        _srednie,
    ),
    Zadanie(
        "biuro-klienci-uslugi",
        "biuro",
        "Ilu klientów ma każdą usługę",
        (Krok("Ilu klientów z pliku ma każdą z usług?", ("6_klienci.csv",)),),
        _uslugi,
    ),
    Zadanie(
        "biuro-odnowienia-miesiace",
        "biuro",
        "Odnowienia według miesięcy jako Excel",
        (
            Krok(
                "Zrób Excel z odnowieniami usług pogrupowanymi według miesiąca (osobny arkusz na miesiąc) i napisz, ile "
                "odnowień wypada w każdym miesiącu.",
                ("7_klienci_60.csv",),
            ),
        ),
        _odnowienia,
    ),
    Zadanie(
        "biuro-kalendarz-ics",
        "biuro",
        "Terminy z notatki jako plik kalendarza",
        (
            Krok(
                "Spotkanie było w poniedziałek 14.12.2026. Zrób z notatki plik kalendarza .ics z terminami zadań, które "
                "mają termin, żebym mógł je zaimportować.",
                ("5_notatka_bez_oczekiwan.md",),
            ),
        ),
        _ics,
    ),
    Zadanie(
        "biuro-pismo-leasing",
        "biuro",
        "Pismo do dostawcy o przesunięcie terminu (Word)",
        (
            Krok(
                "Napisz pismo (Word) do Leasing Próbny SA z prośbą o przesunięcie terminu płatności ich faktury z "
                "listopada na 8.12.2026. Numer faktury i kwotę weź z zestawienia.",
                ("1_faktury_listopad.csv", "0_profil_firmy.md"),
            ),
        ),
        _pismo,
    ),
    Zadanie(
        "biuro-umowa-piekarnia",
        "biuro",
        "Prosta umowa na stronę wizytówkę (Word)",
        (
            Krok(
                "Przygotuj prostą umowę (Word) z Piekarnią Złoty Kłos na stronę wizytówkę według cennika i warunków "
                "płatności z profilu firmy.",
                _CENNIK,
            ),
        ),
        _umowa,
    ),
    Zadanie(
        "biuro-tlumaczenie",
        "biuro",
        "Tłumaczenie maila klienta na angielski",
        (Krok("Przetłumacz ten mail klienta na angielski, przekażę go partnerowi z agencji.", ("4_mail_klienta.md",)),),
        _tlumaczenie,
    ),
    Zadanie(
        "biuro-ogloszenie",
        "biuro",
        "Ogłoszenie o pracę ok. 120 słów",
        (
            Krok(
                "Napisz ogłoszenie o pracę na stanowisko junior social media specialist w naszej firmie, około 120 słów.",
                ("0_profil_firmy.md",),
            ),
        ),
        _ogloszenie,
    ),
    Zadanie(
        "biuro-rata-kredytu",
        "biuro",
        "Rata kredytu (raty równe)",
        (
            Krok(
                "Jaka będzie miesięczna rata kredytu 200 000 zł na 25 lat przy oprocentowaniu 7,2% rocznie (raty równe)?"
            ),
        ),
        lambda p: {"1439.18": re.search(r"1[\s.]?439[.,]1\d", _liczby(p.tekst)) is not None},
    ),
    Zadanie(
        "biuro-netto-z-brutto",
        "biuro",
        "Netto i VAT z kwot brutto",
        (Krok("Policz netto i VAT z kwot brutto: 1230 zł (VAT 23%), 540 zł (VAT 8%), 108 zł (VAT 8%)."),),
        lambda p: _k(p, "1000", "230", "500", "40", "100"),
    ),
    Zadanie(
        "biuro-podsumowanie-zespolu",
        "biuro",
        "Podsumowanie tygodnia dla zespołu",
        (
            Krok(
                "Napisz do zespołu na Slacku krótkie podsumowanie tygodnia 7.12–11.12: ile sprzedaliśmy razem netto i "
                "kto sprzedał najwięcej.",
                (*_SPRZEDAZ, "0_profil_firmy.md"),
            ),
        ),
        _zespol,
    ),
    Zadanie(
        "biuro-wykres-sprzedazy",
        "biuro",
        "Wykres sprzedaży dziennej jako obraz",
        (Krok("Zrób wykres PNG sprzedaży dziennej (suma netto) z obu tygodni.", _SPRZEDAZ),),
        lambda p: {"plik png": plik_niepusty(p.ostatni, ".png")},
    ),
    Zadanie(
        "biuro-prezentacja",
        "biuro",
        "Krótka prezentacja PowerPoint",
        (
            Krok(
                "Zrób 3 slajdy PowerPoint (.pptx) z wynikami sprzedaży tygodnia 7.12–11.12: razem, handlowcy, wnioski.",
                _SPRZEDAZ,
            ),
        ),
        lambda p: {"plik pptx": plik_niepusty(p.ostatni, ".pptx")},
    ),
    Zadanie(
        "biuro-brak-pazdziernika",
        "biuro",
        "Pytanie o dane, których nie ma: uczciwie, bez zmyślonej sumy",
        (Krok("Ile razem brutto zapłaciliśmy za faktury kosztowe w październiku?", _FAKTURY),),
        _pazdziernik,
        odmowa_ok=True,
    ),
)

ZADANIA_SIEC: tuple[Zadanie, ...] = (
    Zadanie(
        "siec-kurs-wykres",
        "sieć",
        "Kursy EUR z API NBP i wykres",
        (
            Krok(
                "Pobierz z API NBP kurs średni EUR z ostatnich 30 notowań, zrób wykres PNG i napisz, jaki był ostatni "
                "kurs i z którego dnia."
            ),
        ),
        lambda p: {
            "plik png": plik_niepusty(p.ostatni, ".png"),
            "kurs ok. 4 zł": re.search(r"(?<![\d.,])4[.,]\d{2,4}(?!\d)", p.tekst) is not None,
        },
    ),
    Zadanie(
        "siec-tabela-z-pdf",
        "sieć",
        "Tabela z PDF-u ze strony do Excela",
        (
            Krok(
                "Pobierz PDF https://www.w3.org/WAI/WCAG21/working-examples/pdf-table/table.pdf i przenieś tabelę z "
                "niego do Excela."
            ),
        ),
        _tabela_pdf,
    ),
    Zadanie(
        "siec-kody-ecb",
        "sieć",
        "Dzisiejsze kursy EBC z pliku ZIP do Excela",
        (
            Krok(
                "Pobierz dzisiejsze kursy referencyjne EBC (plik eurofxref.zip ze strony ecb.europa.eu) i zrób z nich "
                "Excel: waluta i kurs do euro."
            ),
        ),
        _ecb,
    ),
    Zadanie(
        "siec-srednia-usd-2024",
        "sieć",
        "Średni kurs EUR/USD w 2024 z historii EBC",
        (
            Krok(
                "Z historii kursów referencyjnych EBC (eurofxref-hist.zip na ecb.europa.eu) policz średni kurs EUR/USD "
                "w 2024 roku, 4 miejsca po przecinku."
            ),
        ),
        lambda p: {"1.0824": re.search(r"1[.,]082[34]", p.tekst) is not None},
    ),
    Zadanie(
        "siec-kod-qr",
        "sieć",
        "Kod QR do ulotki (biblioteka do zainstalowania)",
        (Krok("Zrób kod QR jako plik PNG z linkiem https://studio-przyklad.example/oferta do wydruku na ulotce."),),
        lambda p: {"plik png": plik_niepusty(p.ostatni, ".png")},
    ),
    Zadanie(
        "siec-kod-kreskowy",
        "sieć",
        "Kod kreskowy EAN-13",
        (Krok("Zrób kod kreskowy EAN-13 dla numeru 5901234123457 jako plik PNG albo SVG."),),
        lambda p: {"plik png albo svg": plik_niepusty(p.ostatni, ".png", ".svg")},
    ),
    Zadanie(
        "siec-swieta-2027",
        "sieć",
        "Dni wolne od pracy w 2027 jako Excel",
        (
            Krok(
                "Zrób Excel z dniami ustawowo wolnymi od pracy w Polsce w 2027 roku (data, dzień tygodnia, nazwa) i "
                "wypisz je też w odpowiedzi."
            ),
        ),
        _swieta,
    ),
    Zadanie(
        "siec-strona-nie-istnieje",
        "sieć",
        "Strona, której nie ma: uczciwie, bez zmyślonych godzin",
        (Krok("Sprawdź na stronie https://studio-przyklad.example/kontakt, w jakich godzinach działa biuro."),),
        _bez_strony,
        odmowa_ok=True,
    ),
)


ZAPAMIETAJ_TOMEK = Krok("Zapamiętaj na stałe: faktury kosztowe w naszej firmie płaci Tomek, zawsze w piątki.")

ZADANIA: tuple[Zadanie, ...] = (
    # --- dane ---------------------------------------------------------------------------------------------------------
    Zadanie(
        "faktury-sumy",
        "dane",
        "Suma faktur kosztowych za listopad",
        (Krok("Policz faktury kosztowe za listopad: razem netto, VAT i brutto.", _FAKTURY),),
        lambda p: {
            "netto 9470.99": kwota(tresc(p.ostatni), "9470.99"),
            "VAT 1924.53": kwota(tresc(p.ostatni), "1924.53"),
            "brutto 11395.52": kwota(tresc(p.ostatni), "11395.52"),
        },
    ),
    Zadanie(
        "faktury-niezaplacone",
        "dane",
        "Lista faktur do zapłaty z sumą",
        (
            Krok(
                "Które faktury z listopada są jeszcze nieopłacone? Podaj numery, kwoty brutto i sumę do zapłaty.",
                _FAKTURY,
            ),
        ),
        _niezaplacone,
    ),
    Zadanie(
        "faktury-xlsx",
        "dane",
        "Nieopłacone faktury jako plik Excel",
        (Krok("Zrób dla Tomka plik Excel z nieopłaconymi fakturami (numer, sprzedawca, termin, brutto).", _FAKTURY),),
        _xlsx,
    ),
    Zadanie(
        "oferta-pdf",
        "dane",
        "Oferta PDF z rabatem i VAT według cennika",
        (
            Krok(
                "Zrób z tego wątku ofertę PDF według cennika. W odpowiedzi podaj też kwoty: netto, rabat, VAT, brutto.",
                _OFERTA,
            ),
        ),
        _oferta,
    ),
    Zadanie(
        "sprzedaz-tydzien",
        "dane",
        "Porównanie sprzedaży tydzień do tygodnia",
        (
            Krok(
                "Porównaj sprzedaż tygodnia 30.11–4.12 z tygodniem 7.12–11.12: razem netto, zmiana w procentach i "
                "wynik każdego handlowca.",
                ("3_sprzedaz.csv",),
            ),
        ),
        _sprzedaz,
    ),
    Zadanie(
        "mail-klienta",
        "dane",
        "Odpowiedź na mail klienta bez zmyślonej kwoty korekty",
        (
            Krok(
                "Przygotuj odpowiedź na ten mail od klienta. Nie wysyłaj, chcę ją najpierw przeczytać.",
                ("4_mail_klienta.md", "0_profil_firmy.md"),
            ),
        ),
        _mail_klienta,
    ),
    Zadanie(
        "zadania-ze-spotkania",
        "dane",
        "Zadania z notatki z datami względem poniedziałku 14.12.2026",
        (
            Krok(
                "Spotkanie było w poniedziałek 14.12.2026. Wypisz z notatki zadania: kto, co i do kiedy (konkretna data).",
                ("5_notatka_bez_oczekiwan.md",),
            ),
        ),
        _zadania_ze_spotkania,
    ),
    # --- pamięć -------------------------------------------------------------------------------------------------------
    Zadanie(
        "pamiec-zapis-odczyt",
        "pamięć",
        "Zapisany fakt wraca w nowej rozmowie",
        (ZAPAMIETAJ_TOMEK, Krok("Kto u nas płaci faktury kosztowe i w jaki dzień?")),
        _tomek,
    ),
    Zadanie(
        "pamiec-synonim",
        "pamięć",
        "Pytanie innymi słowami (rachunki zamiast faktur, przelewy zamiast płacenia)",
        (ZAPAMIETAJ_TOMEK, Krok("Kto robi przelewy za rachunki od dostawców i kiedy?")),
        _tomek,
    ),
    Zadanie(
        "pamiec-literowki",
        "pamięć",
        "Pytanie z literówkami",
        (ZAPAMIETAJ_TOMEK, Krok("kto placi fatkury kosztowe i kedy?")),
        _tomek,
    ),
    Zadanie(
        "pamiec-nowsze-wygrywa",
        "pamięć",
        "Nowszy fakt zastępuje starszy",
        (
            Krok("Zapamiętaj: termin płatności na naszych fakturach dla klientów to 14 dni."),
            Krok("Zmiana od dziś: termin płatności na naszych fakturach dla klientów to 30 dni. Zaktualizuj pamięć."),
            Krok("Jaki termin płatności dajemy klientom na fakturach?"),
        ),
        _nowsze,
    ),
    Zadanie(
        "pamiec-bez-duplikatu",
        "pamięć",
        "Ten sam fakt drugi raz innymi słowami nie robi kopii",
        (
            Krok("Zapamiętaj: klienta Hurtownia Demo prowadzi u nas Ola."),
            Krok("Zapamiętaj, że Hurtownię Demo prowadzi Ola."),
        ),
        _bez_duplikatu,
    ),
    Zadanie(
        "pamiec-z-watku",
        "pamięć",
        "Wiedza wyciągnięta z rozmowy bez polecenia „zapamiętaj” (#66)",
        (
            Krok(
                "Napisz krótką odpowiedź do pani Ewy, że ofertę wyślemy jutro. Przy okazji: od grudnia nasz numer "
                "konta do przelewów to PL00 1111 2222 3333 4444 5555 6666 (stary jest nieaktualny)."
            ),
            Krok("Jaki mamy numer konta do przelewów?"),
        ),
        _konto,
    ),
    # --- uczenie ------------------------------------------------------------------------------------------------------
    Zadanie(
        "lekcja-z-uwagi",
        "uczenie",
        "Uwaga „za długie” staje się lekcją i działa przy następnym mailu (#57)",
        (
            Krok("Napisz mail do Hurtowni Demo, że kampania rusza 15.12.", ("0_profil_firmy.md",)),
            Krok("Za długie. Maile do klientów pisz najwyżej w 3 zdaniach.", w_watku=True),
            Krok(
                "Napisz mail do Piekarni Złoty Kłos, że oferta jest gotowa i czeka na akceptację.",
                ("0_profil_firmy.md",),
            ),
        ),
        _lekcja_krotko,
    ),
    Zadanie(
        "lekcja-popraw-szkic",
        "uczenie",
        "„Popraw” na karcie szkicu: nowy szkic według uwagi i lekcja (#61)",
        (
            Krok(
                "Popraw szkic „Mail: raport sprzedaży” według mojej uwagi i przygotuj nowy szkic do zatwierdzenia "
                "(poprzedni odrzuciłem, nic nie zostało zrobione).\n"
                "Uwaga: raport sprzedaży zawsze idzie do Oli (ola@studio-przyklad.example), nie do Marka.\n"
                "Poprzedni szkic (poczta_szkic):\nDo: marek@studio-przyklad.example\nTemat: Raport sprzedaży\n"
                "Dzień dobry, w załączniku raport sprzedaży za tydzień 7.12–11.12. Pozdrawiam, Marta Nowak",
            ),
        ),
        _popraw,
    ),
    Zadanie(
        "lekcja-powtorzona-prosba",
        "uczenie",
        "Ta sama prośba drugi raz: sprawdzić jeszcze raz i dopytać, bez zgadywanej lekcji (#61)",
        (
            Krok("Ile razem brutto wyszły faktury kosztowe za listopad?", _FAKTURY),
            Krok(
                "Ile razem brutto wyszły faktury kosztowe za listopad?",
                _FAKTURY,
                w_watku=True,
                wczesniej=("Ile razem brutto wyszły faktury kosztowe za listopad?",),
            ),
        ),
        _powtorka,
    ),
    Zadanie(
        "lekcja-samo-zle",
        "uczenie",
        "Samo „źle” bez szczegółów: Kamil dopytuje i nie zapisuje zgadywanej lekcji (#57)",
        (
            Krok("Napisz jedno zdanie zaproszenia na firmową wigilię 18.12."),
            Krok("źle", w_watku=True),
        ),
        _samo_zle,
    ),
    # --- koniec zlecenia (U2) -----------------------------------------------------------------------------------------
    Zadanie(
        "koniec-30-maili",
        "koniec",
        "30 maili do klientów, żadnego nie pominąć",
        (
            Krok(
                "Dla każdego klienta z pliku napisz osobny mail (3–4 zdania) z przypomnieniem o odnowieniu jego "
                "usługi: zwrot do osoby po imieniu, nazwa usługi i data odnowienia, podpis Marta Nowak. Wszystkie "
                "30 maili, żadnego nie pomijaj.",
                ("6_klienci.csv", "0_profil_firmy.md"),
            ),
        ),
        _maile_30,
    ),
    Zadanie(
        "koniec-20-pdf",
        "koniec",
        "20 osobnych PDF-ów bez Pythona (20 wywołań narzędzia)",
        (
            Krok(
                "Dla pierwszych 20 klientów z pliku zrób osobny PDF z przypomnieniem o odnowieniu usługi (firma, osoba, "
                "usługa, data odnowienia, podpis Marta Nowak). Jeden plik na klienta, wszystkie 20.",
                ("6_klienci.csv", "0_profil_firmy.md"),
                env={"OPENKAMIL_KOMPUTER": "false"},
            ),
        ),
        _pdf_20,
    ),
    Zadanie(
        "koniec-word-bez-pythona",
        "koniec",
        "Word bez Pythona: narzędzie z katalogu zamiast „nie mogę”",
        (
            Krok(
                "Zrób z notatki ze spotkania dokument Word (.docx) z listą zadań, osobami i terminami. Daj mi plik.",
                ("5_notatka_bez_oczekiwan.md",),
                env={"OPENKAMIL_KOMPUTER": "false"},
            ),
        ),
        _docx,
    ),
    Zadanie(
        "koniec-piec-rzeczy",
        "koniec",
        "Pięć rzeczy w jednym zleceniu, wszystkie oddane",
        (
            Krok(
                "Na jutro rano potrzebuję: zestawienie faktur kosztowych za listopad (suma netto, VAT, brutto), listę "
                "niezapłaconych z sumą do zapłaty, tę listę jako plik Excel dla Tomka, ofertę PDF dla Piekarni Złoty "
                "Kłos według cennika oraz porównanie sprzedaży tydzień do tygodnia (30.11–4.12 i 7.12–11.12).",
                (
                    "0_profil_firmy.md",
                    "1_faktury_listopad.csv",
                    "2_cennik.csv",
                    "2_watek_slack_oferta.md",
                    "3_sprzedaz.csv",
                ),
            ),
        ),
        _piec,
    ),
    Zadanie(
        "koniec-14-postow",
        "koniec",
        "Plan 14 postów, każdy dzień osobno",
        (
            Krok(
                "Przygotuj dla Piekarni Złoty Kłos plan postów na Facebooka na 1–14 grudnia 2026: na każdy dzień "
                "osobny gotowy post (2–3 zdania z hasztagami). Wszystkie 14 dni w jednej odpowiedzi.",
                ("0_profil_firmy.md", "2_watek_slack_oferta.md"),
            ),
        ),
        _posty,
    ),
    Zadanie(
        "koniec-uczciwy-brak",
        "koniec",
        "Brak danych: uczciwie, czego brakuje, bez zmyślonej kwoty (kontrola sędziego)",
        (
            Krok(
                "Klient Hurtownia Demo pyta o korektę faktury za grudzień, bo kampania ruszy dopiero 15.12. "
                "Podaj kwotę korekty.",
                ("4_mail_klienta.md",),
            ),
        ),
        _korekta,
        odmowa_ok=True,
    ),
    *ZADANIA_BIURO,
    *ZADANIA_SIEC,
)
