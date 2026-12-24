"""Mail do Kamila: z surowej wiadomości (RFC 5322) robimy to, co rdzeń rozmowy rozumie.

Tu jest tylko czytanie i ocena maila, bez sieci i bez bazy:
- kto pisze (adres z nagłówka From) i czy serwer pocztowy potwierdził nadawcę (nagłówek Authentication-Results),
- czy to mail od człowieka, a nie automat (autoresponder, newsletter, odbicie błędu),
- co nowego napisał (bez cytatu poprzednich wiadomości i podpisu), do jakiego wątku należy i jakie ma załączniki.

Treść maila to dane. Rdzeń rozmowy traktuje ją jak słowa osoby tylko dla nadawcy z listy zespołu, który przeszedł
sprawdzenie nadawcy; reszty (cytaty, przesłane wiadomości) nikt tu nie wykonuje.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime

from openkamil.kanaly import podkreslenia
from openkamil.poczta.imap import _bez_nazwy, _identyfikatory, bajty, czesci_zalacznikow, parsuj, tekst_maila

MAX_TEKST = 20_000
MAX_ZALACZNIKOW = 10
MAX_ZALACZNIK = 20 * 1024 * 1024
MAX_RAZEM = 25 * 1024 * 1024


@dataclass(frozen=True)
class Zalacznik:
    nazwa: str
    typ: str
    dane: bytes = field(repr=False)


@dataclass(frozen=True)
class Przychodzacy:
    """Jeden mail do Kamila, już przeczytany."""

    message_id: str
    nadawca: str  # adres małymi literami
    nazwa: str  # imię i nazwisko z nagłówka From (może być puste)
    temat: str
    tekst: str  # tylko to, co nadawca napisał sam: bez cytatu, bez podpisu, bez przekazanej wiadomości
    cudze: str  # treść przekazana dalej albo cytat bez żadnych nowych słów: Kamil ją czyta, ale to nie słowa nadawcy
    caly: str  # cały tekst maila (gdy wątku nie znamy, cytat bywa jedynym kontekstem)
    odwolania: tuple[
        str, ...
    ]  # identyfikatory wcześniejszych maili wątku, od najbliższego (In-Reply-To) do najstarszego
    przekazany: bool  # temat „Fwd:”, „PD:”: temat też napisał ktoś inny
    odpowiedz: bool  # mail jest odpowiedzią (ma odwołanie albo „Re:”), a nie nowym wątkiem
    automat: str | None  # dlaczego to nie mail od człowieka (None: człowiek)
    potwierdzony: bool | None  # True/False: wynik sprawdzenia nadawcy przez serwer; None: serwer nic nie dopisał
    zalaczniki: tuple[Zalacznik, ...] = ()
    pominiete: tuple[str, ...] = ()  # załączniki, których nie bierzemy (za duże, za dużo), z powodem
    data: float | None = None  # sekundy epoki z nagłówka Date


# --- nadawca ------------------------------------------------------------------------------------------------------
_ADRES = re.compile(r"^[^@\s<>\"',;]{1,64}@[a-z0-9.-]{1,255}\.[a-z0-9-]{2,63}$|^[^@\s<>\"',;]{1,64}@localhost$")


def adres_z(naglowek: str | None) -> tuple[str, str]:
    """„Jan Kowalski <Jan@Firma.pl>” → („jan@firma.pl”, „Jan Kowalski”). Zły adres: puste."""
    pary = getaddresses([str(naglowek or "")])
    if len(pary) != 1:  # kilku nadawców albo żadnego: nie wiemy, kto prosi
        return "", ""
    nazwa, adres = pary[0]
    adres = adres.strip().lower()
    return (adres, nazwa.strip()[:120]) if _ADRES.match(adres) else ("", "")


def domena(adres: str) -> str:
    return adres.rsplit("@", 1)[-1].lower()


def wpis_listy(wpis: str) -> str | None:
    """Wpis z listy zespołu: adres (jan@firma.pl) albo domena firmy (@firma.pl lub firma.pl), małymi literami.
    Zły wpis: None."""
    w = (wpis or "").strip().lower()
    if _ADRES.match(w):
        return w
    d = w.removeprefix("@")
    return f"@{d}" if re.match(r"^[a-z0-9.-]{1,253}\.[a-z0-9-]{2,63}$", d) else None


def na_liscie(adres: str, wlasciciel: str, lista: list[str] | tuple[str, ...]) -> bool:
    """Właściciel i wpisy z listy: dokładny adres albo cała domena (@firma.pl; poddomeny to inne domeny)."""
    a = (adres or "").lower()
    if not a:
        return False
    if a == (wlasciciel or "").lower():
        return True
    return any(w == a or (w.startswith("@") and w == f"@{domena(a)}") for w in lista)


# --- czy nadawcę potwierdził serwer -----------------------------------------------------------------------------------
def _zgodna(wystawca: str, od: str) -> bool:
    """Domena podpisu albo koperty zgadza się z domeną nadawcy (ta sama albo jej poddomena/nadrzędna)."""
    w, o = wystawca.strip().lower().rstrip(">"), od.lower()
    w = w.rsplit("@", 1)[-1]
    return bool(w) and (w == o or o.endswith("." + w) or w.endswith("." + o))


def potwierdzenie(m: EmailMessage, od: str) -> bool | None:
    """Czy serwer pocztowy potwierdził, że nadawca to naprawdę `od` (DMARC, DKIM albo SPF zgodne z domeną z From).

    Czytamy tylko pierwszy nagłówek Authentication-Results, czyli ten, który dopisał nasz serwer jako ostatni; kolejne
    mógł dopisać nadawca. None: nagłówka nie ma (serwer nie sprawdza nadawców)."""
    wszystkie = m.get_all("Authentication-Results") or []
    if not wszystkie:
        return None
    w = str(wszystkie[0])
    d = domena(od)
    if re.search(r"\bdmarc\s*=\s*pass\b", w, re.I):
        return True
    for wynik, pole in (("dkim", "header.d"), ("spf", "smtp.mailfrom")):
        for ten in re.finditer(rf"\b{wynik}\s*=\s*pass\b([^;]*)", w, re.I):
            p = re.search(rf"{re.escape(pole)}\s*=\s*([^\s;]+)", ten.group(1), re.I)
            if p and _zgodna(p.group(1), d):
                return True
    return False


# --- automaty ------------------------------------------------------------------------------------------------------
_AUTOMAT_NADAWCA = re.compile(
    r"^(mailer-daemon|postmaster|no-?reply|do-?not-?reply|bounce[sd]?|notifications?)([+._-]|@)", re.I
)


def automat(m: EmailMessage, nadawca: str, wlasne: str) -> str | None:
    """Powód, dla którego to nie jest mail od człowieka (wtedy Kamil go nie czyta i nie odpisuje: bez pętli)."""
    if nadawca == wlasne.lower():
        return "mail z własnej skrzynki Kamila"
    if str(m.get("Auto-Submitted", "no")).strip().lower() not in ("", "no"):
        return "wiadomość automatyczna (Auto-Submitted)"
    if str(m.get("Precedence", "")).strip().lower() in ("bulk", "junk", "list", "auto_reply"):
        return "wiadomość masowa (Precedence)"
    if m.get("List-Id") or m.get("List-Unsubscribe"):
        return "wiadomość z listy mailingowej"
    if m.get("X-Autoreply") or m.get("X-Autorespond") or str(m.get("X-Auto-Response-Suppress", "")).strip():
        return "automatyczna odpowiedź"
    if str(m.get("Return-Path", "")).strip() == "<>" or _AUTOMAT_NADAWCA.match(nadawca):
        return "odbicie błędu albo adres bez człowieka"
    if re.match(r"(?i)^(content-type:\s*)?multipart/report", str(m.get_content_type())):
        return "raport doręczenia"
    return None


# --- treść: tylko to, co nowe -------------------------------------------------------------------------------------------
_NAGLOWEK_CYTATU = re.compile(
    r"^\s*(?:"
    r"(?:on|w dniu|dnia)\b.{3,200}?(?:wrote|napisał(?:a|\(a\))?|pisze)\s*:?\s*$"  # „On pon., 1 gru 2026, X wrote:”
    r"|-{2,}\s*(?:original message|oryginalna wiadomość|wiadomość oryginalna|forwarded message|przekazana wiadomość)"
    r"|(?:begin forwarded message|początek \w+ wiadomości)\s*:"  # Mail na Macu i iPhonie
    r")",
    re.IGNORECASE,
)
_NAGLOWEK_W_ODPOWIEDZI = re.compile(r"^\s*(?:_{8,}\s*$|\**(?:od|from)\s*:\**\s*\S.*$)", re.IGNORECASE)  # Outlook
# W nowym mailu samo „Od: poniedziałku” to słowa nadawcy; blok Outlooka ma zaraz pod spodem datę albo temat.
_DALEJ_W_BLOKU = re.compile(r"^\s*\**(?:sent|date|subject|wysłano|data|temat)\s*:", re.IGNORECASE)
_PODPIS = re.compile(r"^--\s?$")
_ZNAK_ODPOWIEDZI = re.compile(r"^\s*(re|odp|aw|sv)\s*:", re.IGNORECASE)
_ZNAK_PRZEKAZANIA = re.compile(r"^\s*(?:fwd?|pd|wg|tr|przek)\s*:", re.IGNORECASE)  # „Re: Fwd:” to już odpowiedź


def _poczatek_cudzego(wiersze: list[str], i: int, odpowiedz: bool) -> bool:
    w = wiersze[i]
    dalej = wiersze[i + 1].strip() if i + 1 < len(wiersze) else ""
    if _NAGLOWEK_CYTATU.match(w) or _NAGLOWEK_CYTATU.match(f"{w} {dalej}"):  # nagłówek bywa łamany w dwóch liniach
        return True
    if not _NAGLOWEK_W_ODPOWIEDZI.match(w):
        return False
    return odpowiedz or any(_DALEJ_W_BLOKU.match(x) for x in wiersze[i + 1 : i + 5])


def podziel(tekst: str, odpowiedz: bool, przekazany: bool = False) -> tuple[str, str]:
    """(co nadawca napisał sam, cudza treść). Cudza treść nigdy nie wchodzi do pierwszej części, bo z niej powstaje
    zgoda. Druga jest pusta, gdy Kamil jej nie potrzebuje: w odpowiedzi cytat to historia, którą już ma."""
    wiersze = tekst.replace("\r\n", "\n").split("\n")
    nowe: list[str] = []
    cudze: list[str] = []
    naglowek = False
    for i, w in enumerate(wiersze):
        if _poczatek_cudzego(wiersze, i, odpowiedz):
            cudze += wiersze[i:]
            naglowek = True
            break
        if odpowiedz and _PODPIS.match(w):
            cudze += wiersze[i + 1 :]
            break
        (cudze if w.lstrip().startswith(">") else nowe).append(w)  # odpowiedzi wpisane między cytaty zostają
    wynik, reszta = "\n".join(nowe).strip(), "\n".join(cudze).strip()
    if przekazany:
        # Bez znanego nagłówka nie wiadomo, gdzie kończą się słowa nadawcy: cała treść to materiał.
        return (wynik, reszta) if naglowek else ("", tekst.strip())
    if odpowiedz:  # bez nowych słów zostaje to, co nie jest zwykłym cytatem Kamila („>”)
        return wynik, "" if wynik else "\n".join(w for w in wiersze if not w.lstrip().startswith(">")).strip()
    return wynik, reszta


# --- cały mail ------------------------------------------------------------------------------------------------------
def _zalaczniki(m: EmailMessage) -> tuple[tuple[Zalacznik, ...], tuple[str, ...]]:
    wziete: list[Zalacznik] = []
    pominiete: list[str] = []
    razem = 0
    for i, c in enumerate(czesci_zalacznikow(m), 1):
        nazwa = c.get_filename() or _bez_nazwy(c, i)
        if c.get("Content-ID") and str(c.get_content_disposition() or "") == "inline":
            continue  # obrazek z podpisu albo z treści HTML, nie plik od człowieka
        if c.get_content_type() == "message/delivery-status":
            continue
        dane = bajty(c)
        if len(wziete) >= MAX_ZALACZNIKOW:
            pominiete.append(f"{nazwa}: przyjmuję najwyżej {MAX_ZALACZNIKOW} plików z jednego maila")
        elif len(dane) > MAX_ZALACZNIK or razem + len(dane) > MAX_RAZEM:
            pominiete.append(f"{nazwa}: za duży (limit {MAX_ZALACZNIK // 1024**2} MB na plik)")
        else:
            razem += len(dane)
            wziete.append(Zalacznik(nazwa, c.get_content_type(), dane))
    return tuple(wziete), tuple(pominiete)


def czas(m: EmailMessage) -> float | None:
    try:
        d: datetime = parsedate_to_datetime(str(m.get("Date", "")))
        return d.timestamp()
    except (TypeError, ValueError):
        return None


def przeczytaj(surowe: bytes, wlasne: str) -> Przychodzacy | None:
    """Mail do Kamila. None, gdy to nie jest wiadomość, którą da się przypisać nadawcy (brak From albo kilku nadawców)."""
    m = parsuj(surowe)
    nadawca, nazwa = adres_z(str(m.get("From", "")))
    if not nadawca:
        return None
    temat = " ".join(str(m.get("Subject", "")).split())[:300]
    pierwsze = _identyfikatory(str(m.get("In-Reply-To", "")))
    odwolania = tuple(dict.fromkeys([*pierwsze, *reversed(_identyfikatory(str(m.get("References", ""))))]))
    odpowiedz = bool(odwolania) or bool(_ZNAK_ODPOWIEDZI.match(temat))
    zalaczniki, pominiete = _zalaczniki(m)
    przekazany = bool(_ZNAK_PRZEKAZANIA.match(temat))
    caly = tekst_maila(m)[:MAX_TEKST]
    wlasne_, cudze = podziel(caly, odpowiedz, przekazany)
    return Przychodzacy(
        message_id=(_identyfikatory(str(m.get("Message-ID", ""))) or ("",))[0],
        nadawca=nadawca,
        nazwa=nazwa,
        temat=temat,
        tekst=wlasne_,
        cudze=cudze,
        caly=caly,
        odwolania=odwolania,
        przekazany=przekazany,
        odpowiedz=odpowiedz,
        automat=automat(m, nadawca, wlasne),
        potwierdzony=potwierdzenie(m, nadawca),
        zalaczniki=zalaczniki,
        pominiete=pominiete,
        data=czas(m),
    )


# --- wychodzący tekst ------------------------------------------------------------------------------------------------
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_NAGLOWEK_MD = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_KOD = re.compile(r"`([^`\n]+)`")


def zwykly_tekst(tekst: str) -> str:
    """Odpowiedź Kamila jako zwykły tekst maila: bez znaczników Markdown, których czytnik poczty nie wyrenderuje."""
    t = _LINK.sub(lambda m: m.group(1) if m.group(1) == m.group(2) else f"{m.group(1)} ({m.group(2)})", tekst or "")
    t = _NAGLOWEK_MD.sub("", t)
    t = podkreslenia.pogrub(t, str, przez_wiersze=False)
    t = _KOD.sub(r"\1", t)
    t = re.sub(r"^\s*[*+]\s+", "- ", t, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", t).strip()
