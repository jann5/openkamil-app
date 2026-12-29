"""Strona, z której Kamil korzysta, się nie otwiera: jeden konkretny następny krok zamiast listy możliwości.

Ten sam krok idzie do wyniku narzędzia, do narzędzi poczty bez podłączonej skrzynki i do sprawdzenia końca. Dawniej wynik
wymieniał kilka poczt do wyboru, a Kamil nie wiedział, która jest tej osoby, więc oddawał plik i pytał o skrzynkę.
Krok powstaje z tego, co wiadomo o przeglądarkach i co w tym zleceniu już próbowano, nigdy ze słów Kamila."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from openkamil.przegladarka import slad_stron, wybor, zgoda_skrzynki

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)
INNYCH = 5  # tyle innych zalogowanych stron wymieniamy


@dataclass(frozen=True)
class Krok:
    tekst: str
    adres: str = ""  # co otworzyć; pusty: nie ma nowej strony do otwarcia (czeka logowanie, trzeba poszukać adresu)
    okno: str = ""
    zalogowana: bool = False


def krok(p: Praca, host: str) -> Krok | None:
    """Co zrobić, gdy `host` się nie otwiera. None: strona spoza pamięci albo wszystkiego już próbowano."""
    if wybor.strona_poczty(host):
        return _poczta(p, host)
    return _strona(p, host) if wybor.pamieta(p, host) else None


def po_martwej(p: Praca | None, *, poczta: bool = False) -> tuple[str, Krok] | None:
    """(strona, która się w tym zleceniu nie otworzyła; następny krok). `poczta`: tylko strony poczty."""
    for s in list(p.strony.values()) if p is not None else ():
        if s.kod and (not poczta or wybor.strona_poczty(s.host)):
            try:
                if k := krok(p, s.host):
                    return s.adres, k
            except Exception:  # noqa: BLE001 - przeglądarka mogła się zamknąć; reszta pracy ma iść i bez podpowiedzi
                log.debug("następny krok po martwej stronie: nie wiadomo", exc_info=True)
    return None


def do_notatki(p: Praca) -> str:
    """Pierwszy krok dalszej tury po sprawdzeniu końca. Pusto: żadna strona go nie wymaga."""
    znane = po_martwej(p)
    if znane is None or not _zostalo(p, _host(znane[0]), znane[1]):
        return ""
    return f"{znane[0]} się nie otwiera i nie otwieraj jej ponownie. {znane[1].tekst}"


def dla_sedziego(p: Praca, host: str) -> str:
    k = krok(p, host)
    if k is None or not _zostalo(p, host, k):
        return ""
    stan = "jest tam już zalogowane" if k.zalogowana else "tego jeszcze nie próbowano"
    return f" Droga, którą wskazało narzędzie, a której Kamil nie zrobił: otworzyć {k.adres}{_w(k.okno)} ({stan})."


def _zostalo(p: Praca, host: str, k: Krok) -> bool:
    """Czy Kamil na martwej stronie stanął. Gdy po niej otworzył coś innego, sam wie, dokąd doszedł, i drogi mu nie
    dyktujemy."""
    po = p.probowane_strony[p.probowane_strony.index(host) + 1 :] if host in p.probowane_strony else []
    dokad = (urlsplit(k.adres).hostname or "").casefold()
    return bool(dokad) and not slad_stron.probowano(p, dokad) and not set(po) & set(slad_stron.gdzie_indziej(p, host))


def _host(netloc: str) -> str:
    return (urlsplit(f"//{netloc}").hostname or "").casefold()


def _w(okno: str) -> str:
    return f" w „{okno}”" if okno else ""


def _otworz(adres: str, okno: str = "", *, swoja: bool = False) -> str:
    pola = f"adres={adres}" + (f", przegladarka={okno}" if okno else "")
    return f"Otwórz teraz: przegladarka_otworz z {pola}{f', skrzynka={zgoda_skrzynki.SWOJA}' if swoja else ''}."


def wskazana(p: Praca, host: str) -> bool:
    """Czy osoba w tym zleceniu sama wskazała tę pocztę (adres strony albo nazwa usługi). Adresy e-mail się nie liczą:
    ktos@gmail.com to odbiorca, a nie skrzynka, w której pracujemy."""
    from openkamil.poczta.w_przegladarce import EMAIL, USLUGI

    teraz = [s for s in p.slowa if s not in p.wczesniejsze] or [p.zadanie]
    tekst = EMAIL.sub(" ", " ".join(teraz)).casefold()
    usluga = next((u for u in USLUGI.values() if host in u.hosty), None)
    return any(n.casefold() in tekst for n in ((usluga.nazwa, *usluga.hosty) if usluga else (host,)))


def _padla(p: Praca, host: str) -> bool:
    return any(s.kod and wybor.ta_sama_poczta(s.host, host) for s in list(p.strony.values()))


# --- poczta: każda skrzynka tej osoby służy do tego samego ---------------------------------------------------------------
def _poczta(p: Praca, host: str) -> Krok | None:
    from openkamil.poczta.w_przegladarce import USLUGI
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    if wskazana(p, host):
        return Krok(
            "Tę skrzynkę ta osoba wskazała sama, więc inna jej nie zastąpi: przygotuj wszystko, co się da bez niej (treść, "
            "plik), napisz wprost, że ta strona teraz się nie otwiera, a inną pocztę tylko zaproponuj jednym zdaniem."
        )
    dzialaja = [k for k in wybor.poczty(p, host) if not k.get("nie_dziala") and not _padla(p, str(k["strona"]))]
    if dzialaja:
        k, *reszta = dzialaja
        tez = f" Zalogowane są też: {', '.join(map(wybor.opis_poczty, reszta))}." if reszta else ""
        adres, okno = wybor.do_otwarcia(k), str(k.get("w") or "")
        return Krok(
            f"{_otworz(adres, okno)} Ta poczta jest już zalogowana ({wybor.opis_poczty(k)}): zrób to w niej, a w "
            f"odpowiedzi napisz, z której skrzynki.{tez}",
            adres,
            okno,
            zalogowana=True,
        )
    czeka = [s for s in list(p.strony.values()) if not s.kod and wybor.strona_poczty(s.host)]
    if s := next((s for s in czeka if s.karta), None):
        return Krok(
            f"{slad_stron.gdzie(s)} jest już otwarta i pokazuje logowanie: rób to tam, innej poczty nie otwieraj. "
            f"Logowanie: {npz.jak_zaloguje()}."
        )
    nowe = [u for u in USLUGI.values() if not any(_padla(p, h) or slad_stron.probowano_poczty(p, h) for h in u.hosty)]
    u = next((u for u in USLUGI.values() if any(s.host in u.hosty for s in czeka)), None) or next(iter(nowe), None)
    if u is None:
        return None
    okno = next((w["nazwa"] for w in wybor.prywatne(p.gdzie.osoba)), "")
    inne = ", ".join(f"{x.nazwa} {x.adres}" for x in nowe if x is not u)
    return Krok(
        f"{_otworz(u.adres, okno, swoja=True)} Innej zalogowanej poczty tu nie ma, więc zacznij od tej ({u.nazwa}), bez "
        "pytania, która to skrzynka. Gdy pokaże logowanie, wynik powie, jak o nie poprosić; w prośbie dodaj, że gdy ta "
        "osoba korzysta z innej poczty, wystarczy, że napisze z jakiej. Plik albo treść do skopiowania możesz dać tylko "
        "obok tej prośby, nie zamiast niej. Gdy z rozmowy już wiesz, że jej poczta jest gdzie indziej "
        f"({f'{inne}, ' if inne else ''}inna na swojej stronie), otwórz od razu tamtą.",
        u.adres,
        okno,
    )


# --- każda inna zapamiętana strona ----------------------------------------------------------------------------------------
def _strona(p: Praca, host: str) -> Krok:
    dzialaja = [x for x in wybor.zalogowane_strony(p, host) if not _padla(p, x["strona"])]
    spis = ", ".join(f"{x['adres']}{_w(x['w'])}" for x in dzialaja[:INNYCH])
    obok = f" Zalogowane są też: {spis}. Gdy któraś służy do tego samego, zrób to w niej." if spis else ""
    if x := next((x for x in dzialaja if x["ta_firma"] and not slad_stron.probowano(p, x["strona"])), None):
        return Krok(
            f"{_otworz(x['adres'], x['w'])} To strona tej samej firmy i jest tam już zalogowane: poszukaj tego samego "
            f"stamtąd.{obok if len(dzialaja) > 1 else ''}",
            x["adres"],
            x["w"],
            zalogowana=True,
        )
    glowna = wybor.strona_firmy(host)
    if glowna and not slad_stron.probowano(p, glowna):
        adres = f"https://{glowna}"
        return Krok(
            f"{_otworz(adres)} To główna strona tej samej firmy: wejdź z niej do tej samej usługi (adres mógł się zmienić), "
            f"a gdy jej tam nie ma, poszukaj obecnego adresu w internecie.{obok}",
            adres,
        )
    return Krok(
        "Poszukaj teraz w internecie obecnego adresu tej strony i go otwórz (mogła się przenieść), a przez narzedzia_szukaj "
        f"sprawdź, czy tych samych danych nie masz w podłączonych aplikacjach.{obok}"
    )
