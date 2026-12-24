"""Wysyłka maila przez SMTP i odkładanie kopii (wysłane, szkice) przez IMAP APPEND.

Nie decyduje, czy wysłać: to robi model zgód w narzędziu `poczta_wyslij` (szkic z kartą albo zgoda stała).
Tu tylko budowa wiadomości (odpowiedź w wątku: In-Reply-To i References, załączniki, podpis) i samo wysłanie.
"""

from __future__ import annotations

import imaplib
import logging
import mimetypes
import re
import smtplib
import ssl
import time
from collections.abc import Iterable
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, getaddresses, make_msgid
from pathlib import Path

from openkamil import naprawy
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.poczta import konta, oauth
from openkamil.poczta import podpis as podpisy
from openkamil.poczta.imap import CZAS, Mail, Skrzynka, _cytuj, _powod
from openkamil.poczta.konta import Konto
from openkamil.poczta.oryginal import Oryginal, temat_przekazania

log = logging.getLogger(__name__)

MAX_ODBIORCOW = 50
MAX_ZALACZNIKI = 20 * 1024 * 1024  # większość serwerów przyjmuje 20-25 MB po zakodowaniu
MAX_TRESC = 50_000
_ADRES = re.compile(r"^[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z0-9-]{2,63}$|^[^@\s<>\"',;]{1,64}@localhost$")
# Serwery, które same odkładają kopię do wysłanych (APPEND dałby duplikat).
SAME_ODKLADAJA = ("smtp.gmail.com", "smtp.office365.com", "smtp-mail.outlook.com")


def adresy(tekst: str | list[str] | None) -> tuple[str, ...]:
    """„Jan <jan@firma.pl>, ola@firma.pl” → („jan@firma.pl”, „ola@firma.pl”). Zły adres: błąd z nazwą adresu."""
    czesci = [str(c).replace(";", ",") for c in (tekst if isinstance(tekst, list) else [tekst or ""])]
    pary = getaddresses(czesci)
    if any(c.strip(" ,\n") for c in czesci) and not any(a for _, a in pary):
        raise BladPamieci(f"nie rozumiem adresów „{', '.join(czesci)[:120]}”; podaj je po przecinku")
    wynik: list[str] = []
    for nazwa, adres in pary:
        adres = adres.strip()
        if not adres and not nazwa:
            continue
        if not _ADRES.match(adres):
            raise BladPamieci(f"„{(adres or nazwa)[:80]}” to nie jest adres e-mail")
        if adres.lower() not in (w.lower() for w in wynik):
            wynik.append(adres)
    if len(wynik) > MAX_ODBIORCOW:
        raise BladPamieci(f"najwyżej {MAX_ODBIORCOW} odbiorców w jednym mailu")
    return tuple(wynik)


@dataclass(frozen=True)
class Watek:
    """Na co odpowiadamy: z tego bierze się temat „Re:” i nagłówki wątku."""

    message_id: str
    references: tuple[str, ...]
    temat: str
    nadawca: str = ""

    @classmethod
    def z_maila(cls, m: Mail) -> Watek:
        return cls(m.message_id, m.references, m.temat, m.adres_od)


def temat_odpowiedzi(temat: str) -> str:
    t = " ".join((temat or "").split())
    return t if re.match(r"^(re|odp|aw|sv)\s*:", t, re.I) else f"Re: {t}".strip()


def z_podpisem(k: Konto, tresc: str, oryginal: Oryginal | None = None) -> str:
    tresc = (tresc or "").replace("\r\n", "\n").strip()
    return podpisy.dopisz(tresc, k.podpis, znak=oryginal is None or not oryginal.pod_spodem)


def zbuduj(
    k: Konto,
    *,
    do: tuple[str, ...],
    dw: tuple[str, ...] = (),
    udw: tuple[str, ...] = (),
    temat: str,
    tresc: str,
    zalaczniki: tuple[Path, ...] = (),
    watek: Watek | None = None,
    oryginal: Oryginal | None = None,
) -> EmailMessage:
    if not do:
        raise BladPamieci("podaj co najmniej jednego odbiorcę")
    temat = " ".join((temat or "").split())[:300]  # bez nowych linii: nie da się dopisać nagłówka
    if watek is not None and not temat:
        temat = temat_odpowiedzi(watek.temat)
    if oryginal is not None and oryginal.przekazany and not temat:
        temat = temat_przekazania(oryginal.mail.temat)
    if not temat:
        raise BladPamieci("temat maila jest pusty")
    tresc = (tresc or "").replace("\r\n", "\n").strip()
    if not tresc and not (oryginal is not None and oryginal.przekazany):
        raise BladPamieci("treść maila jest pusta")
    if len(tresc) > MAX_TRESC:
        raise BladPamieci(f"treść maila ma ponad {MAX_TRESC} znaków")
    tresc = z_podpisem(k, tresc, oryginal)
    m = EmailMessage()
    m["From"] = formataddr((k.nazwa, k.adres)) if k.nazwa else k.adres
    m["To"] = ", ".join(do)
    if dw:
        m["Cc"] = ", ".join(dw)
    if udw:
        m["Bcc"] = ", ".join(udw)  # send_message zdejmuje Bcc przed wysłaniem; zostaje tylko w kopii w wysłanych
    m["Subject"] = temat
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=k.adres.rsplit("@", 1)[1])
    if watek is not None and watek.message_id:
        m["In-Reply-To"] = watek.message_id
        m["References"] = " ".join([*watek.references, watek.message_id][-20:])
    razem = sum(z.stat().st_size for z in zalaczniki)
    if oryginal is not None and oryginal.pod_spodem and razem <= MAX_ZALACZNIKI:
        razem += oryginal.wloz(m, tresc, MAX_ZALACZNIKI - razem)
    else:
        m.set_content(tresc)
    for z in zalaczniki:
        dane = z.read_bytes()
        if razem > MAX_ZALACZNIKI:
            raise BladPamieci("załączniki mają razem ponad 20 MB; wyślij mniej albo podaj link")
        typ, _ = mimetypes.guess_type(z.name)
        glowny, pod = (typ or "application/octet-stream").split("/", 1)
        m.add_attachment(dane, maintype=glowny, subtype=pod, filename=z.name)
    return m


def _odrzucil_logowanie(e: OSError) -> bool:
    """Serwer odpowiedział i nie przyjął logowania. Zerwane połączenie i kody 4xx („spróbuj później”) to nie to."""
    if isinstance(e, smtplib.SMTPResponseException):
        return not 400 <= e.smtp_code < 500
    return isinstance(e, smtplib.SMTPException) and not isinstance(e, smtplib.SMTPServerDisconnected)


def _polacz_smtp(k: Konto, haslo: str) -> smtplib.SMTP:
    tls = k.tls_smtp
    try:
        if tls == "ssl":
            s: smtplib.SMTP = smtplib.SMTP_SSL(
                k.smtp_host, k.smtp_port, timeout=CZAS, context=ssl.create_default_context()
            )
        else:
            s = smtplib.SMTP(k.smtp_host, k.smtp_port, timeout=CZAS)
            if tls == "starttls":
                s.starttls(context=ssl.create_default_context())
    except (OSError, smtplib.SMTPException, ssl.SSLError) as e:
        raise konta.BladSkrzynki(f"Nie łączę się z serwerem wysyłki {k.smtp_host}: {_powod(e)}.", "poczekaj") from None
    try:
        if k.auth != "haslo":  # Gmail/Outlook przez OAuth: token zamiast hasła (XOAUTH2)
            s.ehlo_or_helo_if_needed()
            s.auth("XOAUTH2", oauth.odpowiedz_smtp(k.login, oauth.token_dostepu(k, haslo)))
        elif s.has_extn("auth"):
            s.login(k.login, haslo)
    except BladPamieci:
        _zamknij(s)
        raise
    except OSError as e:  # także SMTPException: w Pythonie to rodzaj OSError
        _zamknij(s)
        if not _odrzucil_logowanie(e):  # rozłączył albo prosi, żeby poczekać: hasło może być dobre
            raise konta.BladSkrzynki(
                f"Serwer wysyłki {k.smtp_host} przerwał logowanie: {_powod(e)}.", "poczekaj"
            ) from None
        if konta.dostep_wylaczony(e):  # hasło jest dobre: ponowne logowanie niczego nie zmieni
            raise konta.BladSkrzynki(
                f"Skrzynka {k.adres} ma wyłączone wysyłanie z innych programów. Poproś osobę, która prowadzi Waszą "
                f"pocztę, o włączenie go dla {k.adres} (w Microsoft 365 to ustawienie „Authenticated SMTP”).",
                "wlacz",
            ) from None
        raise konta.BladSkrzynki(
            f"Poczta nie przyjęła {'hasła' if k.auth == 'haslo' else 'logowania'} do {k.adres}. W aplikacji OpenKamil, "
            f"Ustawienia → Aplikacje i poczta, {'wpisz hasło' if k.auth == 'haslo' else 'połącz skrzynkę'} jeszcze raz.",
            "zaloguj",
        ) from None
    return s


def _zaloguj(k: Konto) -> smtplib.SMTP:
    with naprawy.pilnuj(f"poczta:{k.id}"):
        return _polacz_smtp(k, konta.haslo(k))


def sprawdz_wysylke(k: Konto) -> None:
    """Logowanie na serwer wysyłki bez wysyłania czegokolwiek. Gdy się nie uda: BladPamieci z powodem."""
    _zamknij(_zaloguj(k))


# Człowiek czyta to po kliknięciu „Zatwierdź”: ma wiedzieć, że treść nie przepadła i jak wysłać ją jeszcze raz.
_PONOW = {
    "zaloguj": "Treść mam. Potem napisz „wyślij ponownie”.",
    "wlacz": "Treść mam. Potem napisz „wyślij ponownie”, a gdy to pilne, poproś, żebym zapisał mail w szkicach albo wysłał "
    "go ze strony poczty w mojej przeglądarce.",
    "poczekaj": "Treść mam. Za kilka minut napisz „wyślij ponownie”.",
}


def _chwilowa(kod: object) -> bool:
    return isinstance(kod, int) and 400 <= kod < 500


def _powod_serwera(kod: object, tekst: bytes | str) -> str:
    """Odpowiedź serwera w jednym zdaniu, nie kilku."""
    t = tekst.decode(errors="replace") if isinstance(tekst, bytes) else str(tekst)
    t = re.sub(r"[.!?:;]+\s+", "; ", " ".join(t.split()))[:200].rstrip(" .;")
    return f"{kod} {t}".removeprefix("None ")


def _na_pozniej(blad: BladPamieci, odpowiedzi: Iterable[tuple[object, str]]) -> BladPamieci:
    """Dopisuje do błędu, za ile sekund ta sama wiadomość ma szansę przejść (siec.za_ile). Bez tego: odmowa na stałe."""
    from openkamil.zakres_ciag import limit_dostawcy

    odpowiedzi = list(odpowiedzi)
    if za := next((x for _, powod in odpowiedzi if (x := limit_dostawcy(powod)) is not None), None):
        blad.czekaj = min(za.total_seconds(), 3600)  # type: ignore[attr-defined]
    elif all(kod is None or _chwilowa(kod) for kod, _ in odpowiedzi):
        blad.czekaj = 300  # type: ignore[attr-defined]
    return blad


def _limit(k: Konto, powody: Iterable[str]) -> str | None:
    """Skrzynka wysłała już tyle, ile pozwala dostawca. Powód serwera zostaje w tekście: po nim zadanie na jedną zgodę
    poznaje, że resztę ma wysłać później (zakres_ciag)."""
    from openkamil.zakres_ciag import DOBA, limit_dostawcy  # tu, nie na górze: narzędzia poczty importują ten moduł

    powod, za = next(((x, y) for x in powody if (y := limit_dostawcy(x)) is not None), ("", None))
    if za is None:
        return None
    if za >= DOBA:
        co, kiedy = "nie przyjmie dziś więcej wiadomości, bo wyczerpał się jej dobowy limit", "Jutro"
    else:
        co, kiedy = "nie przyjmie na razie więcej wiadomości, bo za dużo poszło ich naraz", "Za godzinę"
    return (
        f"Mail nie wyszedł: poczta {k.adres} {co}. Treść mam. {kiedy} napisz „wyślij ponownie”. "
        f"Poczta podała powód „{powod}”."
    )


def _odrzuceni(k: Konto, odbiorcy: dict) -> str:
    if limit := _limit(k, (_powod_serwera(*o) for o in odbiorcy.values())):
        return limit
    kto = ", ".join(odbiorcy)
    if all(_chwilowa(o[0]) for o in odbiorcy.values()):
        return f"Mail nie wyszedł: poczta chwilowo nie przyjmuje wiadomości do: {kto}. {_PONOW['poczekaj']}"
    return (
        f"Mail nie wyszedł: poczta nie przyjmuje wiadomości na te adresy: {kto}. Treść mam. Sprawdź literówki i napisz "
        "mi poprawny adres."
    )


def _odmowa(k: Konto, e: smtplib.SMTPException) -> str:
    kod = getattr(e, "smtp_code", None)
    powod = _powod_serwera(kod, getattr(e, "smtp_error", "") or str(e))
    if limit := _limit(k, (powod,)):
        return limit
    if kod is None or _chwilowa(kod):
        return f"Mail nie wyszedł: poczta {k.adres} chwilowo go nie przyjęła. {_PONOW['poczekaj']}"
    if kod == 552 or "5.3.4" in powod:
        return (
            f"Mail nie wyszedł: jest za duży dla poczty {k.adres}. Treść mam. Napisz, które załączniki pominąć albo "
            "zastąpić linkiem."
        )
    # Powód serwera zostaje: bez niego ani Kamil, ani osoba od poczty nie wie, co poprawić.
    return (
        f"Mail nie wyszedł: poczta {k.adres} odmówiła wysłania tej wiadomości i ponowna próba bez zmian nic nie da. "
        f"Treść mam. Poczta podała powód „{powod}”."
    )


def wyslij(k: Konto, m: EmailMessage) -> tuple[str, ...]:
    """Wysyła i odkłada kopię do wysłanych. Zwraca odbiorców, których serwer przyjął."""
    try:
        s = _zaloguj(k)
    except konta.BladSkrzynki as e:
        raise konta.BladSkrzynki(
            f"Mail nie wyszedł. {e} {_PONOW.get(e.krok, _PONOW['zaloguj'])}", e.krok, e.stan
        ) from None
    try:
        odrzuceni = s.send_message(m)
    except smtplib.SMTPRecipientsRefused as e:
        log.warning("odbiorcy odrzuceni przez %s: %s", k.smtp_host, str(e.recipients)[:500])
        raise _na_pozniej(
            BladPamieci(_odrzuceni(k, e.recipients)), ((o[0], _powod_serwera(*o)) for o in e.recipients.values())
        ) from None
    except smtplib.SMTPServerDisconnected as e:  # mogło się urwać już po przyjęciu treści
        log.warning("wysyłka przez %s urwana: %s", k.smtp_host, str(e)[:500])
        raise NieWiadomo(
            f"Nie wiem, czy mail wyszedł: poczta {k.adres} rozłączyła się w trakcie wysyłania. Treść mam."
        ) from None
    except smtplib.SMTPException as e:
        log.warning("wysyłka przez %s odmówiona: %s", k.smtp_host, str(e)[:500])
        kod = getattr(e, "smtp_code", None)
        powod = _powod_serwera(kod, getattr(e, "smtp_error", "") or str(e))
        raise _na_pozniej(BladPamieci(_odmowa(k, e)), [(kod, powod)]) from None
    finally:
        _zamknij(s)
    wszyscy = [a for _, a in getaddresses(m.get_all("To", []) + m.get_all("Cc", []) + m.get_all("Bcc", []))]
    przyjeci = tuple(a for a in wszyscy if a not in (odrzuceni or {}))
    if k.smtp_host.lower() not in SAME_ODKLADAJA:
        try:
            odloz(k, m, "sent")
        except Exception:  # noqa: BLE001  (mail już wyszedł; brak kopii to nie błąd wysyłki)
            log.warning("kopia maila do wysłanych", exc_info=True)
    return przyjeci


def odloz(k: Konto, m: EmailMessage, rola: str) -> str:
    """APPEND do folderu wysłanych albo szkiców. Zwraca nazwę folderu."""
    with Skrzynka(k) as s:
        f = s.folder_albo_nowy("sent" if rola == "sent" else "drafts")
        flagi = "(\\Seen)" if rola == "sent" else "(\\Draft \\Seen)"
        typ, dane = s.m.append(_cytuj(f.surowa), flagi, imaplib.Time2Internaldate(time.time()), m.as_bytes())
        s._ok(typ, dane, f"zapis w {f.nazwa}")
        return f.nazwa


def _zamknij(s: smtplib.SMTP) -> None:
    try:
        s.quit()
    except Exception:  # noqa: BLE001
        log.debug("zamykanie SMTP", exc_info=True)
