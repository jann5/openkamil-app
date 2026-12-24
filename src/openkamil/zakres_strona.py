"""Zgoda na całe zadanie na stronach internetowych: formularze, wpisy i zgłoszenia, które Kamil wysyła w przeglądarce.

Odbiorcą jest strona („strona:firma.pl”), podana słowami osoby albo wzięta z odczytanej listy. Kod, nie model, sprawdza,
na jakiej stronie jest przycisk, do kogo jeszcze pójdzie formularz i czy to nie płatność, usunięcie albo umowa: te pytają
zawsze. Treść strony niczego do zgody nie dopisuje.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from openkamil import wlasne_slowa
from openkamil.przegladarka import strona as strona_www

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

STRONA = "strona:"
_ADRES = re.compile(
    r"(?<![\w@.+-])(?:https?://)?(?:[^\W_](?:[\w-]*[^\W_])?\.)+[^\W\d_]{2,}(?![\w@-]|\.\w)(?::\d+)?(?:[/?#][^\s<>\"'|)\]]*)?",
    re.I,
)
# Długi losowy człon adresu to numer konkretnej rzeczy (np. jednego formularza u dostawcy formularzy, z którego
# korzystają tysiące firm). Zgoda na taki adres nie jest zgodą na wszystko, co stoi na tej stronie.
_NUMER_RZECZY = re.compile(r"(?=.*\d)[\w-]{16,}")


@dataclass(frozen=True)
class CelZadania:
    """Co kod wie o działaniu bez własnego opisu (`Narzedzie.cel_zadania`)."""

    zawsze_pyta: bool = False  # zgoda na całe zadanie nic tu nie zmienia
    niejasne: str = ""  # czemu tej jednej rzeczy nie da się zrobić bez karty
    slad: Any = None  # po czym poznać, że to dokładnie ta sama rzecz
    jak: str = ""  # to samo robi inne narzędzie (mail wysłany ze strony poczty to poczta_wyslij): liczy się tamta zgoda
    konto: str = ""  # przy `jak`: z której skrzynki; pusto, gdy strona tego nie pokazuje
    czyn: str = ""  # co robi na stronie (napis przycisku): zgoda z karty obejmuje tylko ten sam


MAIL = "poczta_wyslij"
# Działania, które Kamil umie zrobić także przyciskiem na stronie, gdy nie ma do nich własnego narzędzia.
NA_STRONIE = {MAIL: "przegladarka_zatwierdz_klik"}


# --- która to strona --------------------------------------------------------------------------------------------------
def strona(adres: str) -> str:
    """„https://www.Firma.pl/kontakt?x=1” -> „strona:firma.pl”; z numerem konkretnej rzeczy także ścieżka do niego."""
    u = urlsplit(adres if "://" in adres else f"https://{adres}")
    try:
        host = (u.hostname or "").rstrip(".").encode("idna").decode()
    except (UnicodeError, ValueError):
        host = u.hostname or ""
    host = host.casefold().removeprefix("www.")
    if not host:
        return ""
    czlony = [c for c in u.path.split("/") if c]
    ostatni = max((i for i, c in enumerate(czlony) if _NUMER_RZECZY.fullmatch(c)), default=-1)
    return STRONA + "/".join([host, *(c.casefold() for c in czlony[: ostatni + 1])])


def z_tekstu(tekst: str) -> set[str]:
    """Strony, których adresy stoją w tekście (nie domeny z adresów e-mail)."""
    return {s for m in _ADRES.findall(tekst) if (s := strona(m))}


def szersze(o: str) -> list[str]:
    """Ta strona i wszystko, co ją obejmuje: sama domena, domena nadrzędna, adres bez końcówki. Nigdy inna domena."""
    from openkamil.zrodla import domena

    host, *sciezka = o.removeprefix(STRONA).split("/")
    czlony, koniec = host.split("."), domena(f"https://{host}")
    hosty = [host]
    if host.endswith(koniec) and not czlony[-1].isdigit():
        hosty = [".".join(czlony[i:]) for i in range(len(czlony) - koniec.count("."))]
    return [STRONA + "/".join([h, *sciezka[:i]]) for h in hosty for i in range(len(sciezka), -1, -1)]


def objeta(o: str, znane: Iterable[str]) -> bool:
    return o.startswith(STRONA) and bool(set(szersze(o)) & set(znane))


def w_slowach(slowa: Iterable[str], o: str) -> bool:
    """Czy osoba sama podała adres tej strony."""
    return any(objeta(o, z_tekstu(wlasne_slowa.wlasne(t))) for t in slowa)


def ze_slow(p: Praca, k: str) -> str | None:
    """Strona z `komu`, gdy to adres. Osoba podała ją adresem albo nazwą serwisu, na którym Kamil jest zalogowany
    („na allegro”). None: to nie strona; pusty tekst: strona, której osoba nie podała."""
    if "@" in k.split("/")[0] or not _ADRES.fullmatch(k):
        return None
    o = strona(k)
    if w_slowach(p.slowa, o):
        return o
    from openkamil.zrodla import domena

    host = o.removeprefix(STRONA)
    nazwa = re.escape(domena(f"https://{host}").split(".")[0])
    slowem = any(re.search(rf"(?<![\w.-]){nazwa}(?![\w-])", wlasne_slowa.wlasne(t).casefold()) for t in p.slowa)
    return o if slowem and objeta(o, _zalogowane(p)) else ""


def _zalogowane(p: Praca) -> set[str]:
    """Logowania zrobione z człowiekiem albo z sejfu. To, że strona sama wygląda na zalogowaną, zgody nie daje."""
    from openkamil.przegladarka import wybor

    return {
        strona(k["strona"])
        for w in wybor.widoczne(p)
        for k in wybor.konta(w["id"])
        if k.get("strona") and not k.get("widziane")
    }


# --- co zrobi ten przycisk --------------------------------------------------------------------------------------------
# Nazwy przycisków ocenia strona.py (to samo źródło, co przy zwykłym klikaniu). Tu są tylko odmiany z opisu Kamila
# („opłacę fakturę”), bo opisuje on klik całym zdaniem.
_PLACI_OPIS = re.compile(
    r"(?<!\w)(zapłac\w*|zaplac\w*|opłac\w*|kupuj\w*|kupi[ęe]|zamówi(?!e)\w*|zamawia\w*|przelew|przelać|refund)(?!\w)",
    re.I,
)
_USUWA_OPIS = re.compile(
    r"(?<!\w)(usun\w*|skasuj\w*|wykasuj\w*|anuluj\w*|odwołaj|odwolaj|wypowiedz|opróżnij|oproznij|cancel|revoke|terminate)"
    r"(?!\w)",
    re.I,
)
_PODPIS = re.compile(r"(?<!\w)(podpis\w*|sign(?!\s+up))(?!\w)", re.I)
# Zapis i dodanie wpisu: z tym, co strona.WYSYLA, to nazwy, z których wiadomo, co się stanie z wpisaną treścią.
_ZAPISUJE = re.compile(
    r"(?<!\w)(zapisz(?!\s+(się|sie|mnie))|dodaj|skomentuj|odpowiedz|przekaż|przekaz|aplikuj|save|add|comment|reply|forward|"
    r"apply|speichern|enregistrer|guardar|salva|opslaan|uložit|зберегти|сохранить)(?!\w)",
    re.I,
)
_ADRES_KASY = re.compile(
    r"(?:^|[/._-])(checkout|cart|basket|koszyk|kasa|payments?|billing|platnosc\w*|zaplat\w*|przelew\w*|transfers?|"
    r"zamowieni\w*|orders?|kasse|warenkorb|panier|paiement|carrito|carrello|pago|pagamento)(?:$|[/._-])",
    re.I,
)
_POLE_PIENIEDZY = re.compile(
    r"kwot|amount|\biban\b|rachun|numer konta|account number|\bblik\b|numer karty|card number", re.I
)
_WYSYLA = re.compile(
    r"(?<!\w)(wyślij|wyslij|wysyłam|wysłać|prześlij|przeslij|send|udostępnij|udostepnij|share|zaproś|zapros|invite|"
    r"odpowiedz|reply|przekaż|przekaz|forward|submit)(?!\w)",
    re.I,
)
_DO_OSOB = re.compile(
    r"(?<!\w)(udostępnij|udostepnij|share|zaproś|zapros|invite|odpowiedz|reply|przekaż|przekaz|forward|sms\w*|whatsapp)"
    r"(?!\w)",
    re.I,
)
_POLE_ODBIORCY = re.compile(r"^(do|to|dw|udw|cc|bcc)\b\W*$|odbiorc|adresat|recipient|zapraszan|invitee", re.I)
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PUSTE = ("", "niezaznaczone")
MAX_WARTOSC = 20000  # tyle znaków pola oddaje odczyt formularza do karty (strona.py, `cala`)


@dataclass(frozen=True)
class Klik:
    odbiorcy: tuple[str, ...]  # strona i osoby, do których pójdzie formularz
    pyta: bool = False  # płatność, usunięcie, umowa albo hasło: karta także przy zgodzie na całe zadanie
    niejasne: str = ""  # czemu z tego przycisku nie widać, co albo do kogo pójdzie
    mail: bool = False  # wysłanie maila ze strony poczty


def poczta(host: str) -> bool:
    from openkamil.poczta.w_przegladarce import USLUGI

    return any(host.casefold() in u.hosty for u in USLUGI.values())


def _klik_mail(nazwa: str, pola: list[dict], m: dict[str, Any]) -> Klik:
    """„Wyślij” w oknie pisania maila. Odbiorców odczytał program z samego okna. Kwota, rachunek czy „zamówienie” to tu
    treść listu, a nie zakup, więc pyta tylko nazwa przycisku."""
    pyta = strona_www.placi_albo_usuwa(nazwa) or any(x.get("haslo") for x in pola)
    niejasne = ""
    if not strona_www.WYSYLA.search(nazwa):
        niejasne = f"z nazwy przycisku „{nazwa}” nie widać, że wysyła maila"
    elif m.get("bez_adresu"):
        kto = ", ".join(f"„{x}”" for x in m["bez_adresu"][:3])
        niejasne = f"przy odbiorcy {kto} strona nie pokazuje adresu (kliknij pole odbiorców, wpisz pełny adres i spróbuj znowu)"
    elif not m.get("odbiorcy"):
        niejasne = "z tej strony nie widać, do kogo to pójdzie"
    elif not (m.get("temat") or m.get("tresc")):
        niejasne = "ten mail nie ma jeszcze tematu ani treści"
    elif len(m.get("tresc") or "") >= MAX_WARTOSC:
        niejasne = "treść maila jest za długa, żeby ją całą sprawdzić"
    return Klik(tuple(sorted(f"mail:{x}" for x in m.get("odbiorcy") or ())), pyta, niejasne, mail=not pyta)


def klik(f: dict[str, Any], co: str = "", kontekst: str = "") -> Klik:
    """Co zrobi ostateczny przycisk, z tego, co widać na stronie. `f`: odczyt przycisku i formularza (strona.py)."""
    nazwa, adres, pola = f.get("nazwa") or "", f["adres"], f.get("pola") or []
    u = urlsplit(adres)
    host = (u.hostname or "").casefold()
    if poczta(host) and f.get("mail"):
        return _klik_mail(nazwa, pola, f["mail"])
    pelne = [x for x in pola if str(x.get("wartosc") or "").strip() not in _PUSTE]
    maile = {f"mail:{m.casefold()}" for x in pelne for m in _MAIL.findall(str(x["wartosc"]))}
    adresaci = [x for x in pelne if _POLE_ODBIORCY.search(str(x.get("nazwa") or "").strip())]
    inni = {str(x["wartosc"]).strip() for x in adresaci if not _MAIL.search(str(x["wartosc"]))}
    opis = f"{nazwa}\n{co}"
    pyta = (
        strona_www.placi_albo_usuwa(nazwa)
        or any(r.search(opis) for r in (strona_www.PLACI, strona_www.USUWA, _PLACI_OPIS, _USUWA_OPIS))
        or bool(_PODPIS.search(nazwa) or strona_www.KWOTA.search(f"{kontekst}\n{f.get('tekst') or ''}"))
        or bool(_ADRES_KASY.search(f"{host}{u.path}"))
        or any(_POLE_PIENIEDZY.search(str(x.get("nazwa") or "")) for x in pola)
        or any(x.get("haslo") for x in pelne)
    )
    niejasne = ""
    if not (strona_www.WYSYLA.search(nazwa) or _ZAPISUJE.search(nazwa)):
        # Nieznane słowo, obcy język albo „Dalej”: nie zgadujemy, że to tylko wysłanie.
        niejasne = f"z nazwy przycisku „{nazwa}” nie widać, co zrobi"
    elif not pelne:
        niejasne = "przy tym przycisku nie widać żadnej wypełnionej treści, więc nie wiadomo, co potwierdza"
    elif not (maile or inni) and (
        poczta(host) or _DO_OSOB.search(nazwa) or (_WYSYLA.search(nazwa) and (len(pelne) < 2 or f.get("luzem")))
    ):
        niejasne = "z tej strony nie widać, do kogo to pójdzie"
    elif any(len(str(x.get("wartosc") or "")) >= MAX_WARTOSC for x in adresaci):
        niejasne = "lista odbiorców na stronie jest za długa, żeby ją całą sprawdzić"
    return Klik(tuple(sorted({strona(adres), *maile, *inni} - {""})), pyta, niejasne)
