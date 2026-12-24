"""Mail, który idzie pod spodem nowego: przekazany dalej w całości albo zacytowany w odpowiedzi.

Oryginał dołącza program, nie model, więc nic w nim nie zmienia ani nie skraca: tekst, wygląd (HTML z obrazkami w
treści), a przy przekazaniu także załączniki. Podgląd na karcie zapisuje kopię maila obok załączników wychodzących i z
niej powstaje wysyłka. Po kliknięciu, nawet jutro, wychodzi więc to, co było na karcie, także gdy ktoś w tym czasie
zarchiwizował albo usunął mail w skrzynce.

Treść oryginału pisał ktoś inny: to nigdy nie jest zgoda właściciela. Gdy trafia do nowych osób, liczy się do klas
treści (oferta, umowa, dane osobowe) tak samo jak to, co pisze Kamil.
"""

from __future__ import annotations

import html
import logging
import mimetypes
import os
import re
import secrets
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses
from pathlib import Path

from openkamil import jezyk
from openkamil.pamiec import BladPamieci
from openkamil.poczta import imap
from openkamil.poczta.imap import Mail

log = logging.getLogger(__name__)

KLUCZ = "_oryginal"  # w argumentach karty: kopia maila i co z nią zrobić; wpisuje to podgląd, nie model
PRZEKAZ, CYTAT, WATEK = "przekaz", "cytat", "watek"  # WATEK: odpowiedź bez cytatu, kopia tylko dla nagłówków
PLIK = "oryginal.eml"
NA_KARCIE = 1500  # tyle przekazanej treści widać na karcie

_MIESIACE = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_PRZEKAZANY = re.compile(r"^(?:fwd?|pd|wg|tr)\s*:", re.I)
_LINK = re.compile(r"(https?://[^\s<>\"]*[^\s<>\".,;:!?)\]'])")


@dataclass(frozen=True)
class Oryginal:
    jak: str
    m: EmailMessage
    mail: Mail
    z_zalacznikami: bool = True

    @property
    def przekazany(self) -> bool:
        return self.jak == PRZEKAZ

    @property
    def pod_spodem(self) -> bool:
        return self.jak in (PRZEKAZ, CYTAT)

    @property
    def tekst(self) -> str:
        return _czysty(imap.tekst_maila(self.m))

    # -- to, co widać na karcie
    def zalaczniki(self) -> list[tuple[str, int]]:
        return [(n, len(imap.bajty(c))) for n, c in self._czesci()]

    def na_karcie(self, tresc: str) -> str:
        """Początek przekazanego maila dokładnie tak, jak wyjdzie."""
        t = f"{self._wstep(self._po_angielsku(tresc))}\n\n{self.tekst}".strip()
        return t if len(t) <= NA_KARCIE else t[:NA_KARCIE].rsplit(" ", 1)[0] + " …"

    def _czesci(self) -> list[tuple[str, EmailMessage]]:
        """Załączniki do przekazania; obrazki wstawione w treść idą razem z nią."""
        if not self.przekazany or not self.z_zalacznikami:
            return []
        w_tresci = imap.wstawione(self.m) if self._html() else set()
        czesci = [c for c in imap.czesci_zalacznikow(self.m) if imap.cid(c) not in w_tresci]
        return [(_nazwa(c, i), c) for i, c in enumerate(czesci, 1)]

    # -- treść nowego maila
    def _po_angielsku(self, tresc: str) -> bool:
        return jezyk.pisze_po_angielsku([tresc, self.mail.temat, self.tekst[:2000]])

    def _wstep(self, en: bool) -> str:
        """Linie nad oryginałem. Zna je `porzadek.bez_cytatu`, więc Kamil nie weźmie ich potem za słowa autora."""
        od, kiedy = _czysty(self.mail.od), _kiedy(self.mail.data, en)
        if not self.przekazany:
            if not kiedy:
                return f"{od} {'wrote' if en else 'pisze'}:"
            return f"On {kiedy}, {od} wrote:" if en else f"W dniu {kiedy}, {od} pisze:"
        pola = (
            ("From" if en else "Od", od),
            ("Date" if en else "Data", kiedy),
            ("Subject" if en else "Temat", _czysty(self.mail.temat)),
            ("To" if en else "Do", _czysty(", ".join(self.mail.do))),
            ("Cc" if en else "DW", _czysty(", ".join(self.mail.kopia))),
        )
        znak = "Forwarded message" if en else "Wiadomość przekazana dalej"
        return "\n".join([f"---------- {znak} ----------", *(f"{n}: {w}" for n, w in pola if w)])

    def _html(self) -> str:
        czesc = self.m.get_body(preferencelist=("html",))
        if czesc is None:
            return ""
        try:
            t = czesc.get_content()
        except (LookupError, ValueError):
            t = (czesc.get_payload(decode=True) or b"").decode("utf-8", "replace")
        return _wnetrze(_czysty(t))

    def wloz(self, m: EmailMessage, tresc: str, najwiecej: int) -> int:
        """Wpisuje do nowego maila treść z oryginałem pod spodem. Zwraca, ile bajtów zajęły obrazki i załączniki."""
        en = self._po_angielsku(tresc)
        wstep, tekst = self._wstep(en), self.tekst
        if not self.przekazany:
            tekst = "\n".join(f">{x}" if x.startswith(">") else f"> {x}".rstrip() for x in tekst.split("\n"))
        zwykly = f"{wstep}\n{'' if not self.przekazany else chr(10)}{tekst}".rstrip()
        m.set_content(f"{tresc}\n\n{zwykly}" if tresc else zwykly)
        czesci = self._czesci()
        zajete = sum(len(imap.bajty(c)) for _, c in czesci)
        wyglad = self._html()
        obrazki = self._obrazki() if wyglad else []
        z_obrazkami = zajete + sum(len(d) for _, d in obrazki)
        if z_obrazkami > najwiecej:
            if self.przekazany:
                raise BladPamieci(
                    "ten mail ma z załącznikami ponad 20 MB i większość poczt go nie przyjmie. Przekaż go z "
                    "bez_zalacznikow=true, a duże pliki daj jako link albo weź tylko potrzebne (poczta_zalacznik)"
                )
            wyglad = ""  # w odpowiedzi wystarczy tekst: odbiorca ma ten mail u siebie
        if wyglad:
            self._wloz_wyglad(m, tresc, wstep, wyglad, obrazki)
            zajete = z_obrazkami
        for nazwa, c in czesci:
            if c.get_content_maintype() == "message":
                m.add_attachment(c.get_payload(0), filename=nazwa)
            else:
                glowny, pod = c.get_content_type().split("/", 1)
                kodowanie = c.get_param("charset")
                inne = {"params": {"charset": kodowanie}} if glowny == "text" and isinstance(kodowanie, str) else {}
                m.add_attachment(imap.bajty(c), maintype=glowny, subtype=pod, filename=nazwa, **inne)
        return zajete

    def _wloz_wyglad(self, m: EmailMessage, tresc: str, wstep: str, wyglad: str, obrazki: list) -> None:
        gora = f"<div>{_na_html(tresc)}</div><br>\n" if tresc else ""
        ramka = f"<div>{wyglad}</div>"
        if not self.przekazany:
            styl = "margin:0 0 0 .8ex;border-left:1px solid #ccc;padding-left:1ex"
            ramka = f'<blockquote type="cite" style="{styl}">{wyglad}</blockquote>'
        m.add_alternative(
            f'<html><head><meta charset="utf-8"></head><body>{gora}<div>{_na_html(wstep)}</div>'
            f"{'<br>' if self.przekazany else ''}\n{ramka}</body></html>",
            subtype="html",
        )
        strona = m.get_payload()[-1]
        for c, dane in obrazki:
            nazwa = _nazwa(c, 1)
            strona.add_related(dane, "image", c.get_content_subtype(), cid=f"<{imap.cid(c)}>", filename=nazwa)
            strona.get_payload()[-1].replace_header("Content-Disposition", f'inline; filename="{_ascii(nazwa)}"')

    def _obrazki(self) -> list[tuple[EmailMessage, bytes]]:
        w_tresci = imap.wstawione(self.m)
        jeden = {imap.cid(c): c for c in imap.liscie(self.m) if c.get_content_maintype() == "image"}
        return [(c, imap.bajty(c)) for id_, c in jeden.items() if id_ in w_tresci]


# --- kopia na czas karty ----------------------------------------------------------------------------------------------
def przygotuj(
    a: dict, katalog: Path, skrzynka: str, pobierz: Callable[[str | None, str], bytes], moje: Collection[str]
) -> Oryginal | None:
    """Mail z `przekaz_uid` albo `odpowiedz_na_uid`. Zapisuje kopię i dopisuje ją do argumentów karty."""
    dalej, odp = (str(a.get(x) or "").strip() for x in ("przekaz_uid", "odpowiedz_na_uid"))
    if dalej and odp:
        raise BladPamieci("podaj albo przekaz_uid (mail idzie dalej), albo odpowiedz_na_uid (odpowiedź), nie oba naraz")
    byl = a.pop(KLUCZ, None) or {}
    if not dalej and not odp:
        return None
    skad = [skrzynka, str(a.get("folder") or ""), dalej or odp]
    if byl.get("skad") == skad and (kopia := _kopia(byl, katalog)) is not None:  # poprawiona karta: ten sam mail
        os.utime(kopia.parent)  # porządki (przechowywanie.py) liczą wiek od teraz
        m = imap.parsuj(kopia.read_bytes())
    else:
        surowe = pobierz(a.get("folder"), dalej or odp)
        m = imap.parsuj(surowe)
        if odp and _bez_zalacznikow(m):
            try:
                surowe = m.as_bytes()
            except Exception:  # noqa: BLE001  (nagłówek, którego Python nie umie zapisać: kopia zostaje cała)
                log.info("kopia maila z załącznikami, bo nie da się go złożyć od nowa", exc_info=True)
        kopia = katalog / secrets.token_hex(8) / PLIK
        kopia.parent.mkdir(parents=True)
        kopia.write_bytes(surowe)
    o = Oryginal(PRZEKAZ if dalej else WATEK, m, imap.mail_z_wiadomosci(m), not a.get("bez_zalacznikow"))
    if odp and (_dla_swoich(a, o, moje) if a.get("cytat") is None else a["cytat"]):
        o = Oryginal(CYTAT, o.m, o.mail)
    a[KLUCZ] = {"plik": str(kopia), "skad": skad, "jak": o.jak}
    return o


def z_kopii(a: dict, katalog: Path) -> Oryginal | None:
    """Ten sam mail po kliknięciu. None: karta bez oryginału albo sprzed tej funkcji."""
    zapis = a.get(KLUCZ)
    if not zapis:
        return None
    kopia = _kopia(zapis, katalog)
    if kopia is None:
        raise BladPamieci("nie mam już kopii maila, który miał iść pod spodem. Poproś mnie o tę wysyłkę jeszcze raz.")
    m = imap.parsuj(kopia.read_bytes())
    return Oryginal(str(zapis.get("jak")), m, imap.mail_z_wiadomosci(m), not a.get("bez_zalacznikow"))


def _kopia(zapis: dict, katalog: Path) -> Path | None:
    p = Path(str(zapis.get("plik") or "")).resolve()
    return p if p.name == PLIK and p.parent.parent == katalog.resolve() and p.is_file() else None


def _adresy(pola: Collection[str]) -> set[str]:
    """Adresy z każdego pola osobno: przy pustym albo zepsutym polu Python oddaje jeden pusty adres za wszystkie."""
    return {x.lower() for pole in pola if pole.strip() for _, x in getaddresses([pole])}


def uczestnicy(o: Oryginal, moje: Collection[str]) -> set[str]:
    znani = _adresy([str(o.m.get(x) or "") for x in ("From", "Reply-To", "To", "Cc")])
    return (znani - {""}) | {x.lower() for x in moje}


def nowi(a: dict, o: Oryginal, moje: Collection[str]) -> bool:
    """Czy wśród odbiorców jest ktoś, kto nie był w tamtym mailu, więc może go nie znać. Nieczytelny adres to nowy."""
    return bool(_adresy([str(a.get(x) or "") for x in ("do", "dw", "udw")]) - uczestnicy(o, moje))


def _dla_swoich(a: dict, o: Oryginal, moje: Collection[str]) -> bool:
    return not nowi(a, o, moje)


def temat_przekazania(temat: str) -> str:
    t = " ".join((temat or "").split())
    return t if _PRZEKAZANY.match(t) else f"Fwd: {t}".strip()


# --- drobiazgi --------------------------------------------------------------------------------------------------------
def _bez_zalacznikow(m: EmailMessage) -> bool:
    """Do odpowiedzi załączniki nie wracają, więc kopia nie musi ich trzymać. True: coś odpadło."""
    if m.get_content_type() != "multipart/mixed" or not isinstance(m.get_payload(), list):
        return False
    zostaje = [c for c in m.get_payload() if c.get_content_disposition() != "attachment"]
    if len(zostaje) == len(m.get_payload()):
        return False
    m.set_payload(zostaje)
    return True


def _czysty(t: str) -> str:
    """Bez znaków, których nie da się zapisać (mail z zepsutym kodowaniem)."""
    return t.encode("utf-8", "replace").decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def _ascii(nazwa: str) -> str:
    return re.sub(r"[^\w .()-]", "_", nazwa, flags=re.ASCII)


def _nazwa(c: EmailMessage, nr: int) -> str:
    nazwa = " ".join(_czysty(c.get_filename() or "").split())
    if nazwa:
        return nazwa
    if c.get_content_maintype() == "message":
        temat = c.get_payload(0).get("Subject") if c.is_multipart() else None
        return f"{' '.join(_czysty(str(temat or 'mail')).split())[:80]}.eml"
    return f"zalacznik-{nr}{mimetypes.guess_extension(c.get_content_type()) or ''}"


def _kiedy(d: datetime | None, en: bool) -> str:
    if d is None:
        return ""
    d = d.astimezone()
    godzina = f"{d.hour}:{d.minute:02}"
    return (
        f"{d.day} {_MIESIACE[d.month - 1]} {d.year} at {godzina}"
        if en
        else f"{d.day}.{d.month:02}.{d.year} o {godzina}"
    )


def _na_html(tekst: str) -> str:
    """Zwykły tekst jako HTML: te same linie, a adresy stron da się kliknąć."""
    czesci = []
    for i, x in enumerate(_LINK.split(tekst)):
        x = html.escape(x)
        czesci.append(f'<a href="{x}">{x}</a>' if i % 2 else x.replace("\n", "<br>\n"))
    return "".join(czesci)


def _wnetrze(strona: str) -> str:
    """Zawartość maila HTML do wstawienia w inny: style i treść, bez skryptów i bez ramy całej strony."""
    strona = re.sub(r"<script\b.*?(?:</script\s*>|$)", "", strona, flags=re.S | re.I)
    poczatek = re.search(r"<body\b[^>]*>", strona, re.I)
    if poczatek:
        glowa, cialo = strona[: poczatek.start()], strona[poczatek.end() :]
    else:
        g = re.search(r"</head\s*>", strona, re.I)
        glowa, cialo = (strona[: g.start()], strona[g.end() :]) if g else ("", strona)
    style = "".join(re.findall(r"<style\b.*?</style\s*>", glowa, re.S | re.I))
    cialo = re.sub(r"<!doctype[^>]*>|</?(?:html|body)\b[^>]*>", "", cialo, flags=re.I)
    return (style + cialo).strip() if cialo.strip() else ""
