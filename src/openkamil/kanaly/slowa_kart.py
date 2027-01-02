"""Wspólne słowa kart Kamila w komunikatorach: ta sama treść, a Slack i Teams rysują ją po swojemu.

Zasada każdej karty: najpierw to, co człowieka obchodzi (co ma powstać albo co już jest gotowe), potem jeden wyraźny
przycisk, a drobnym drukiem reszta: kto zdecydował, numer, termin. Karta nie mówi o przycisku, którego na niej nie ma.

Język karty to język osoby, która zlecała (pole `en`, ustalone przy tworzeniu), więc nie zmienia się po kliknięciu.
Tłumaczymy tylko słowa programu: treść ludzi i Kamila wstawiamy obok nich dosłownie, a dane przycisków są te same.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from openkamil import dwa_teksty, jezyk_wybrany, karta_zbiorcza, pytania, tajne_pole, zastapione, zgoda, zgody
from openkamil.db import sesja
from openkamil.jezyk import pisze_po_angielsku
from openkamil.jezyk_okna import po_angielsku, tytul_po_angielsku, wersja, wynik_po_angielsku, wzor_po_angielsku
from openkamil.kanaly import podkreslenia
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import BLAD, ODRZUCONY, WYGASL, WYKONANY, ZASTAPIONY, WidokSzkicu, klikniety
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.uwaga import Prosba

KROKI_PO_PRACY = 5  # po skończonej pracy najważniejszy jest wynik, więc z kroków zostają ostatnie
MAX_PODGLAD = 2800
# Narzędzia, których treść program formatuje przy wysyłce.
POGRUBIAJA = zgody.WPISY | {"rutyna_wpis"}

log = logging.getLogger(__name__)
Slowa = Callable[..., str]


def _po_polsku(tekst: str, *pola: object) -> str:
    return tu(tekst, *pola)


def _po_angielsku(tekst: str, *pola: object) -> str:
    tekst = tu(tekst)
    return wzor_po_angielsku(tekst).format(*pola) if pola else po_angielsku(tekst, karta=True)


@dataclass(frozen=True)
class Lista:
    """Język karty z listą (stałe zadania, aplikacje): karta bez wiersza w bazie, więc niesie go sama."""

    en: bool


def w_jezyku(karta: object) -> Slowa:
    """Słowa programu w języku karty (szkic, prośba, ankieta, licznik pracy). `pola` wchodzą w miejsca `{}` już po
    tłumaczeniu, więc treść ludzi zostaje dosłowna."""
    return _po_angielsku if getattr(karta, "en", False) else _po_polsku


def tytul(karta: WidokSzkicu | Prosba) -> str:
    """Tytuł karty: słowa programu w jej języku, a temat maila, nazwa pliku i osoby dosłownie."""
    return tytul_po_angielsku(karta.tytul) if getattr(karta, "en", False) else karta.tytul


def stan_pracy(j: Slowa, stan: str) -> str:
    """Stan pracy ze znakiem: tłumaczy się tylko to, co pogrubione."""
    return re.sub(r"(\*+)([^*]+)(\*+)", lambda m: f"{m[1]}{j(m[2])}{m[3]}", stan)


PRYWATNY = "wpisane dane widzisz tylko Ty i Kamil"
_NUMER_OSOBY = re.compile(r" \(<@\w+>\)")  # w odpowiedzi „osoba” dla Kamila; człowiek widzi samo imię i nazwisko
BEZ_FORMULARZA = "bez odpowiedzi w {} minut Kamil pracuje dalej"


ROBI_RESZTE = "Kamil w tym czasie robi resztę"


def koniec_pytan(a: pytania.Ankieta) -> tuple[str, str]:
    """Co widać na karcie po ostatniej odpowiedzi albo po ciszy: pogrubiony początek i dalszy ciąg."""
    j = w_jezyku(a)
    if pytania.ZATRZYMANO in a.odpowiedzi:
        return j("Zatrzymane."), j("Te pytania są już nieaktualne.")
    if pytania.CISZA in a.odpowiedzi or pytania.CZEKAM in a.odpowiedzi:
        return j("Pracuję dalej bez odpowiedzi."), j("Jeśli ma być inaczej, napisz to w tym wątku.")
    return j("Dzięki, mam odpowiedzi."), j("Kamil dokańcza zadanie.")


def licznik_pytan(a: pytania.Ankieta) -> str:
    """„Pytanie 1 z 2” i ile Kamil czeka."""
    j, razem = w_jezyku(a), len(a.pytania)
    if a.formularz:
        czesci = [j("Formularz")]
        if a.w_toku:
            czesci.append(j(ROBI_RESZTE))
        elif not a.czeka_bez_konca:
            czesci.append(j(BEZ_FORMULARZA, pytania.CISZA_S // 60))
        if a.prywatne:
            czesci.append(j(PRYWATNY))
        return " · ".join(czesci)
    ile = j("Pytanie {} z {}", a.nr + 1, razem) if razem > 1 else j("Pytanie")
    if a.w_toku:
        return f"{ile} · {j(ROBI_RESZTE)}"
    return f"{ile} · {j('bez odpowiedzi w {} minut Kamil wybierze sam', pytania.CISZA_S // 60)}"


def pytanie_na_karcie(a: pytania.Ankieta) -> str:
    """Bieżące pytanie, a przy formularzu jego tytuł: na liście spraw i w powiadomieniu."""
    return a.tytul if a.formularz else a.biezace.tekst if a.biezace else ""


def pola_formularza(a: pytania.Ankieta) -> list[tuple[str, str]]:
    """(etykieta, propozycja Kamila) dla każdego pola, zanim osoba je wypełni."""
    return [
        (haslo_na_karcie(a, p) if p.cel else p.tekst, "" if a.prywatne else odpowiedz_na_karcie(a, p.propozycja))
        for p in a.pytania
    ]


def zdecyduj_sam(a: pytania.Ankieta) -> str:
    """Przycisk zamiast wypełniania. Hasła Kamil sam nie wybierze, więc przy samym haśle to po prostu „Nie teraz”."""
    return w_jezyku(a)("Nie teraz" if all(p.cel for p in a.pytania) else pytania.ZDECYDUJ)


HASLO_W_APLIKACJI = tu("Hasła tu nie wpisuj. Zapisz je w aplikacji OpenKamil na komputerze, na stronie Hasła Kamila.")

KLUCZ_W_APLIKACJI = tu("Klucza tu nie wpisuj. Wpisz go w aplikacji OpenKamil: Ustawienia → Aplikacje i poczta.")


def nie_tutaj(p: pytania.Pytanie) -> str:
    return KLUCZ_W_APLIKACJI if tajne_pole.aplikacja(p.cel) else HASLO_W_APLIKACJI


def haslo_na_karcie(a: pytania.Ankieta, p: pytania.Pytanie) -> str:
    """Pole tajne: cel dużymi literami, żeby osoba widziała, do czego jest hasło, i że nie wpisuje go w rozmowie."""
    return f"{p.tekst}: {tajne_pole.pokaz(p.cel)}. {w_jezyku(a)(nie_tutaj(p))}"


def odpowiedzi_na_karcie(a: pytania.Ankieta) -> list[tuple[str, str]]:
    """(pytanie, odpowiedź) do pokazania na karcie. Formularz na kanale mówi tylko, które pola są wypełnione, a pól
    zostawionych pustych nie pokazuje: znak zrobionego przy pustym polu myli."""
    j = w_jezyku(a)
    return [
        (q.tekst, j("wypełnione") if a.prywatne and o not in pytania.BEZ_WYBORU else odpowiedz_na_karcie(a, o))
        for q, o in zip(a.pytania, a.odpowiedzi, strict=False)
        if o not in (pytania.PUSTE, *pytania.NIE_ZAPISANO)
    ]


def odpowiedz_na_karcie(a: pytania.Ankieta, odpowiedz: str) -> str:
    """„Nie wiem” i „Zdecyduj sam” to słowa programu; pozostałe odpowiedzi napisał człowiek albo Kamil."""
    return (
        w_jezyku(a)(odpowiedz)
        if odpowiedz in (*pytania.BEZ_WYBORU, *pytania.ZAPISANO)
        else _NUMER_OSOBY.sub("", odpowiedz)
    )


def po_angielsku_tu(m: Miejsce, osoba: str, *najpierw: str, wszedzie: bool = False, na_koncu: str = "") -> bool:
    """Czy ta osoba pisze po angielsku w tym wątku; reszta rozmowy liczy się dopiero, gdy wątek nie zdradza języka.
    `najpierw`: jej słowa, od których to się zaczęło (np. założenie stałego zadania). `wszedzie`: na końcu także jej
    wiadomości z innych rozmów tego komunikatora. `na_koncu`: tekst, który rozstrzyga, gdy nic innego nie zdradza.
    Język wybrany w ustawieniach ma pierwszeństwo."""
    if (wybrany := jezyk_wybrany.wybrany(f"{m.kanal}:{m.zespol}:{osoba}")) is not None:
        return wybrany
    try:
        with sesja() as s:
            watek, reszta = (dziennik.slowa_osoby(s, m, osoba, prywatna=cala) for cala in (False, True))
            gdzie_indziej = dziennik.slowa_osoby(s, m, osoba, wszedzie=True) if wszedzie else ()
            return pisze_po_angielsku([*najpierw, *watek, *reszta, *gdzie_indziej, na_koncu])
    except Exception:  # noqa: BLE001 (odpowiedź po polsku jest lepsza niż żadna)
        log.debug("język osoby", exc_info=True)
        return False


def do_osoby(tekst: str, m: Miejsce, osoba: str, *karty: object) -> str:
    """Odpowiedź na kliknięcie w języku karty. Bez karty (stary przycisk) w języku klikającego, z jego wiadomości."""
    karta = next((k for k in karty if k is not None), None)
    if karta is not None:
        return w_jezyku(karta)(tekst)
    return po_angielsku(tekst, karta=True) if po_angielsku_tu(m, osoba) else tekst


def opis(sz: WidokSzkicu) -> zgoda.Opis:
    """Tytuł i miejsce ze słów programu w języku karty; odbiorca dosłownie."""
    o, j = zgoda.opis(sz), w_jezyku(sz)
    return replace(o, co=tytul(sz), gdzie=j(o.gdzie) if o.gdzie else o.gdzie)


def podglad(sz: WidokSzkicu) -> str:
    """Sama treść, na którą człowiek się zgadza; słowo programu (`sz.dopisek`) stoi pod nią, przy przyciskach."""
    t = sz.samo_dzialanie.strip()
    return (
        t
        if len(t) <= MAX_PODGLAD
        else t[:MAX_PODGLAD].rstrip() + f"\n{w_jezyku(sz)(tu('(…dalszy ciąg w aplikacji OpenKamil)'))}"
    )


def pogrubia(sz: WidokSzkicu) -> bool:
    """Czy `**słowo**` z tej treści dojdzie do ludzi jako pogrubienie. Gdzie indziej (kod, plik, pole na stronie) gwiazdki
    zostają, bo właśnie one tam trafią."""
    return sz.narzedzie in POGRUBIAJA


def z_pogrubieniem(sz: WidokSzkicu, tekst: str) -> list[tuple[str, bool]]:
    """(kawałek treści, czy gruby)."""
    if not pogrubia(sz):
        return [(tekst, False)] if tekst else []
    czesci: list[tuple[str, bool]] = []
    zwykle = podkreslenia.pogrub(tekst, lambda s: f"\x01{s}\x02")
    for kawalek in re.split(r"(\x01[^\x02]*\x02)", zwykle):
        gruby = kawalek.startswith("\x01")
        if kawalek := kawalek.strip("\x01\x02"):
            czesci.append((kawalek, gruby))
    return czesci


def bez_gwiazdek(sz: WidokSzkicu, tekst: str) -> str:
    """Ta sama treść tam, gdzie karta nie umie pogrubić: mail i blok dosłowny."""
    return "".join(kawalek for kawalek, _ in z_pogrubieniem(sz, tekst))


def podpis(sz: WidokSzkicu) -> str:
    return w_jezyku(sz)("Czeka 7 dni · szkic nr {}", sz.id)


@dataclass(frozen=True)
class PoDecyzji:
    znak: str  # nazwa emoji w Slacku
    emoji: str
    glowa: str
    reszta: str  # wynik albo co dalej; tekst od narzędzia lub człowieka, komunikator musi go oczyścić


def wynik(sz: WidokSzkicu) -> str:
    """Wynik zatwierdzonej czynności w języku karty."""
    return wynik_po_angielsku(sz.wynik or "") if sz.en else sz.wynik or ""


def po_decyzji(sz: WidokSzkicu, uwaga: str | None = None) -> PoDecyzji:
    """Karta po kliknięciu: najpierw wynik, a gdy się nie udało, także co człowiek może zrobić dalej."""
    j, polski = w_jezyku(sz), (sz.wynik or "").strip()
    if sz.stan == WYKONANY and sz.argumenty.get(karta_zbiorcza.CZESC):
        return PoDecyzji("warning", "⚠️", j("Zrobione częściowo."), wynik(sz).strip())
    if sz.stan == WYKONANY and sz.wybory and sz.odmowa:
        return PoDecyzji("white_check_mark", "✅", f"{j(klikniety(sz))}.", wynik(sz).strip())
    if sz.stan == WYKONANY:
        return PoDecyzji(
            "white_check_mark", "✅", j("Zrobione."), "" if polski.lower() == "gotowe" else wynik(sz).strip()
        )
    if sz.stan == BLAD and polski.startswith(karta_zbiorcza.PRZERWANE):
        dalej = j("Odpisz w tej rozmowie „dokończ”, a zrobię to, czego brakuje.")
        co = karta_zbiorcza.po_awarii(sz)[0] if sz.en else polski
        return PoDecyzji("warning", "⚠️", j("Przerwane."), f"{wersja(co, sz.en)}\n{dalej}")
    if sz.stan == BLAD:
        return PoDecyzji("warning", "⚠️", *dwa_teksty.porazka_na_karcie(polski, sz.en))
    if sz.stan == ODRZUCONY and uwaga:
        return PoDecyzji(
            "pencil2", "✏️", j("Do poprawy:"), f"„{uwaga}”. {j('Nic jeszcze nie poszło, zaraz pokażę nową wersję.')}"
        )
    if sz.stan == ODRZUCONY and sz.wycofana and not sz.odmowa_slowem:
        return PoDecyzji("no_entry_sign", "🚫", j("Wycofane."), j("Z tej karty nic nie zostało zrobione."))
    if sz.stan == ODRZUCONY and sz.wybory and sz.odmowa:
        return PoDecyzji("x", "❌", f"{j(klikniety(sz))}.", dwa_teksty.po_odmowie(sz))
    if sz.stan == ODRZUCONY:
        return PoDecyzji("x", "❌", j("Odrzucone."), j("Nic nie zostało zrobione."))
    if sz.stan == WYGASL:
        return PoDecyzji("hourglass", "⌛", j("Zgoda wygasła."), wersja(dwa_teksty.wygasl(sz), sz.en))
    if sz.stan == ZASTAPIONY:
        en = dwa_teksty.po_angielsku(sz)
        return PoDecyzji("arrows_counterclockwise", "🔄", zastapione.GLOWA[en], zastapione.dokad(sz))
    return PoDecyzji("hourglass_flowing_sand", "⏳", f"{j(zgoda.stan_karty(sz))}.", "")


BEZ_WEJSCIA = (
    "Z tej rozmowy nie otworzysz przeglądarki Kamila. Napisz do niego o to samo na Slacku: tam pod prośbą jest przycisk "
    "„Przejmij przeglądarkę”. Jeśli nie macie tam Kamila, poproś osobę, do której należy, żeby zleciła mu to u siebie. "
    "Tutaj wybierz „Anuluj”."
)


def okno_prosby(p: Prosba) -> tuple[str, str] | None:
    """Główny przycisk karty (napis, link): „Przejmij przeglądarkę” albo „Połącz…”. None: na karcie go nie ma."""
    from openkamil import polacz_strona, polaczenia
    from openkamil.przegladarka import na_zywo

    if adres := na_zywo.adres(p.id):
        return w_jezyku(p)("Przejmij przeglądarkę"), adres
    if adres := polacz_strona.adres(p):
        return wersja(polaczenia.etykieta(p.usluga), p.en), adres
    return None


def telefon_prosby(p: Prosba) -> tuple[str, str] | None:
    """Drugi przycisk karty (napis, link), gdy Kamil działa na komputerze: to samo na telefonie właściciela. Część
    adresu po # nie trafia na żaden serwer, a link działa tylko na urządzeniu połączonym z tym Kamilem."""
    from openkamil import telefon
    from openkamil.config import ustawienia
    from openkamil.pamiec import WLASCICIEL
    from openkamil.przegladarka import logowanie_z_telefonu, na_zywo
    from openkamil.uwaga import CZEKA

    if not p.z_przegladarki or p.stan != CZEKA or p.osoba not in ("", WLASCICIEL):
        return None
    if not (logowanie_z_telefonu.dziala() and telefon.jest_polaczony()):
        return None
    return w_jezyku(p)("Zrób to na telefonie"), f"{ustawienia().strona_telefonu}#przejmij={na_zywo.bilet(p.id)}"


def wskazowka_prosby(p: Prosba, okno: bool) -> str:
    """Co kliknąć, po kolei. `okno`: czy na karcie jest główny przycisk (`okno_prosby`)."""
    from openkamil.przegladarka import goscie, zdalnie

    j = w_jezyku(p)
    if p.usluga and okno:
        return j("Kliknij na komputerze, na którym działa Kamil. Gdy podłączysz, sam dokończę zadanie.")
    if p.usluga:
        return j("Gdy to włączysz, sam to zauważę i dokończę zadanie.")
    if not p.z_przegladarki:
        return j("Gdy to włączysz, kliknij „Gotowe”: sprawdzę, czy już mogę, i dokończę zadanie.")
    if goscie.bez_wejscia(p):
        return j(BEZ_WEJSCIA)
    if goscie.wejdzie(p):
        return j(
            "Kliknij „Przejmij przeglądarkę”, zrób to, o co prosi, i kliknij „Gotowe”. Działa na telefonie i komputerze, "
            "bez instalowania czegokolwiek. Kamil nie zobaczy Twojego hasła, a logowanie zostaje tylko dla Twoich zadań. "
            "Masz na to 10 minut."
        )
    if zdalnie.bez_ekranu():
        return j(
            "Kliknij „Przejmij przeglądarkę” na telefonie albo komputerze, na którym masz połączonego Kamila, zrób to, o "
            "co prosi, i kliknij „Gotowe”. Kamil nie zobaczy Twojego hasła. Masz na to 10 minut."
        )
    if okno and telefon_prosby(p):
        return j(
            "„Przejmij przeglądarkę” kliknij na komputerze, na którym działa Kamil. Z daleka wybierz „Zrób to na "
            "telefonie”. Kamil nie zobaczy Twojego hasła. Masz na to 10 minut."
        )
    if okno:
        return j(
            "Kliknij „Przejmij przeglądarkę” na komputerze, na którym działa Kamil, zrób to, o co prosi, i wróć tu "
            "kliknąć „Gotowe”. Kamil nie zobaczy Twojego hasła. Masz na to 10 minut."
        )
    return j(
        "Zrób to w oknie przeglądarki Kamila na komputerze, na którym działa, i kliknij „Gotowe”. Kamil nie zobaczy "
        "Twojego hasła. Masz na to 10 minut."
    )


def kroki_po_pracy(linie: Sequence[str], j: Slowa = _po_polsku) -> list[str]:
    """Ostatnie kroki skończonej pracy; o wcześniejszych mówi jedna linia."""
    wczesniej = len(linie) - KROKI_PO_PRACY
    if wczesniej <= 1:  # jednej linii nie ma po co zamieniać na inną linię
        return list(linie)
    return [j("wcześniejsze kroki: {}", wczesniej), *linie[-KROKI_PO_PRACY:]]
