"""Discord: tłumaczy zdarzenia z Gateway na zdarzenia rozmowy i wykonuje odpowiedzi rdzenia.

Ten sam rdzeń co w Slacku, Teams i Telegramie (`openkamil.rozmowa`). Tu jest tylko to, co inne w Discordzie:
- rozmowa to kanał serwera (`<id kanału>`) albo wiadomość prywatna z botem (`dm:<id rozmowy>`),
- na kanale Kamil słyszy oznaczenie @Kamil (także roli bota) i odpowiedź na swoją wiadomość. Odpowiada w wątku
  Discorda założonym z wiadomości, która go zawołała (wątek ma ten sam numer co ta wiadomość). W wątku, który już
  jest, zostaje w nim. Bez prawa do wątków odpowiada na kanale, jako odpowiedź na wiadomość,
- w wiadomościach prywatnych każda nowa wiadomość zaczyna wątek, odpowiedź na wiadomość Kamila ciągnie tamten,
- znak „pracuję” to reakcja 👀 na wiadomości zlecającej,
- karty zgody, pytań i „Wymaga uwagi” to wiadomości z przyciskami. Kliknięcie wraca jako interakcja; odpowiedź
  widzi tylko klikający. „Popraw” otwiera okienko z polem na uwagę,
- pliki: Kamil pamięta załączniki z wiadomości, które widział, i pobiera je z CDN Discorda.

Kto w ogóle może pisać do Kamila (serwery zespołu, właściciel, osoby z serwerów), sprawdza `discord_lokalny`.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from openkamil import nagrania, po_zgodzie, pytania, szkice, wysylka_plikow, zgoda
from openkamil import pliki as pl
from openkamil import pliki_rozmowy as pr
from openkamil import uwaga as prosby
from openkamil.db import sesja
from openkamil.kanaly import karty_tekstowe as kt
from openkamil.kanaly.discord_api import MAX_POBRANIE, MAX_WYSYLKA, BladDiscorda, Discord
from openkamil.kanaly.discord_format import na_discorda
from openkamil.kanaly.pamiec_plikow import PamiecPlikow
from openkamil.kanaly.slowa_kart import do_osoby, w_jezyku
from openkamil.kanaly.slowa_kart import tytul as tytul_karty
from openkamil.rozmowa import dziennik, przytoczone
from openkamil.rozmowa.model import Miejsce, Nagranie, Przycisk, Rodzaj, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rozmowa.postep import Widok
from openkamil.siec import moze_poszlo
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANAL = "discord"
DM = "dm:"
MAX_TEKST = 1900  # Discord przyjmuje 2000 znaków w wiadomości; zapas na oznaczenie osoby
MAX_PLIKOW = 10
MAX_RAZEM = 50 * 1024 * 1024
WSTECZ_S = 30 * 60  # w rozmowie prywatnej plik bywa osobną wiadomością tuż przed prośbą
PAMIEC_PLIKOW_S = 24 * 3600
ZNAK_PRACY = "👀"
WATKI = {10, 11, 12}  # wątek ogłoszeń, publiczny, prywatny
WATEK_PRYWATNY = 12
ZWYKLE = {0, 19}  # zwykła wiadomość i odpowiedź (reszta to wiadomości systemowe)
WIDZI_KANAL = 1 << 10
MAX_PAMIEC = 2000
POPRAW_TYTUL = "Co poprawić w szkicu?"
KARTA_STARA = "Ta wiadomość jest za stara, żeby ją zmienić. Napisz do Kamila jeszcze raz."
BLAD = "Coś poszło nie tak po mojej stronie. Spróbuj jeszcze raz za chwilę."
# Odpowiedzi na interakcje: wiadomość tylko dla klikającego, potwierdzenie bez zmiany, okienko.
WIADOMOSC, POTWIERDZ, OKIENKO = 4, 6, 9
TYLKO_DLA_CIEBIE = 64
GLOSOWKA = 1 << 13  # wiadomość głosowa nagrana w Discordzie


def powitanie(bot: str) -> str:
    return (
        "Cześć, jestem Kamil, pracownik AI Waszego zespołu. Napisz mi tutaj, co mam zrobić, na przykład: "
        "„Zrób listę faktur z tego miesiąca, które nie są jeszcze opłacone”.\n"
        f"Na kanale serwera oznacz mnie @{bot} albo odpowiedz na moją wiadomość; odpowiem w wątku. Zanim cokolwiek "
        "wyślę albo zmienię, pokażę szkic i zapytam o zgodę."
    )


def imie(osoba: dict, czlonek: dict | None = None) -> str | None:
    n = (czlonek or {}).get("nick") or osoba.get("global_name") or osoba.get("username") or ""
    return str(n).strip()[:80] or None


def _adres_publiczny(adres: str) -> bool:
    """Przycisk z adresem tylko do strony w internecie (nie localhost)."""
    u = urlparse(adres)
    return u.scheme == "https" and bool(u.hostname) and u.hostname not in ("localhost", "127.0.0.1", "::1")


def _guzik(g: kt.Guzik) -> dict | None:
    if g.adres and _adres_publiczny(g.adres):
        return {"type": 2, "style": 5, "label": g.etykieta[:80], "url": g.adres}
    if g.dane:
        styl = 3 if g.styl == kt.TAK else 4 if g.styl == kt.NIE else 2
        return {"type": 2, "style": styl, "label": g.etykieta[:80], "custom_id": g.dane[:100]}
    return None


def komponenty(karta: kt.Karta) -> list[dict]:
    """Przyciski karty w rzędach Discorda: najwyżej 5 rzędów po 5 przycisków. Gdy rzędów jest więcej (pytanie z wieloma
    odpowiedziami), przyciski idą po kilka w rzędzie, w tej samej kolejności."""
    rzedy = [[x for g in rzad if (x := _guzik(g))] for rzad in karta.rzedy]
    rzedy = [r for r in rzedy if r]
    if len(rzedy) > 5 or any(len(r) > 5 for r in rzedy):
        wszystkie = [g for r in rzedy for g in r][:25]
        na_rzad = max(1, -(-len(wszystkie) // 5))
        rzedy = [wszystkie[i : i + na_rzad] for i in range(0, len(wszystkie), na_rzad)][:5]
    return [{"type": 1, "components": r} for r in rzedy]


@dataclass
class PlikDc:
    rozmowa: str
    watek: str
    autor: str
    czas: float
    id: str
    nazwa: str
    rozmiar: int
    url: str
    typ: str
    wiadomosc: str = ""  # numer wiadomości, w której przyszedł
    wyslano: float | None = None  # kiedy, gdy to plik z wiadomości przytoczonej, a nie z właśnie odebranej

    @property
    def skad(self) -> pr.Pochodzenie:
        return pr.Pochodzenie(self.id, self.nazwa, self.wyslano or self.czas, self.autor, self.wiadomosc)


def _kiedy(czas: object) -> float | None:
    try:
        return datetime.fromisoformat(str(czas)).timestamp()
    except ValueError:
        return None


def przekazane(m: dict) -> list[dict]:
    """Wiadomości przekazane dalej (Discord nie mówi, czyje są); zwykła wiadomość: pusta lista."""
    return [s["message"] for s in m.get("message_snapshots") or [] if isinstance(s, dict) and s.get("message")]


def pliki_z(m: dict) -> list[tuple[str, str, int, str, str]]:
    """(id, nazwa, rozmiar, adres, typ) załączników jednej wiadomości."""
    wynik = []
    for z in m.get("attachments") or []:
        if z.get("id") and z.get("url"):
            nazwa = str(z.get("filename") or f"plik-{z['id']}")
            wynik.append(
                (str(z["id"]), nazwa, int(z.get("size") or 0), str(z["url"]), str(z.get("content_type") or ""))
            )
    return wynik


def nagrania_z(m: dict) -> tuple[Nagranie, ...]:
    """Dźwięk z wiadomości. Słowami osoby jest tylko głosówka nagrana w Discordzie: przekazana dalej to materiał."""
    glosowka = bool(int(m.get("flags") or 0) & GLOSOWKA)
    return tuple(
        Nagranie(nazwa, rozmiar, glosowka and w is m)
        for w in (m, *przekazane(m))
        for _, nazwa, rozmiar, _, _ in pliki_z(w)
        if nagrania.dzwiek(nazwa)
    )


class DiscordKanal:
    nazwa = KANAL

    def __init__(self, api: Discord, bot: dict, aplikacja: str, tresc: bool = True):
        self.api = api
        self.bot = bot  # /users/@me: id, username, global_name
        self.zespol = str(bot["id"])
        self.uzytkownik = str(bot.get("username") or "Kamil")
        self.aplikacja = aplikacja
        self.tresc = tresc  # „Message Content Intent”: bez niego Discord daje treść tylko oznaczeń i rozmów prywatnych
        self._nazwy: dict[str, str] = {}
        self.pliki = PamiecPlikow(f"discord-{self.zespol}", PlikDc, PAMIEC_PLIKOW_S, 300)
        self._kanaly: dict[str, dict] = {}  # id → typ, rodzic, serwer, nazwa, zamknięty
        self._role: dict[str, str] = {}  # serwer → rola bota (oznaczenie @Kamil bywa oznaczeniem roli)
        self._dm: dict[str, str] = {}  # osoba → rozmowa prywatna
        self._gdzie: dict[str, str] = {}  # wiadomość → kanał Discorda, w którym leży (także wątek albo dm:)
        self._moje: dict[tuple[str, str], str] = {}  # (rozmowa, wiadomość Kamila) → wątek
        self._teksty: dict[str, str] = {}  # wiadomość zlecająca → początek treści (nazwa nowego wątku)
        self._bez_watku: set[str] = set()  # tu nie da się założyć wątku: odpowiedź na kanale
        self._poprawki: dict[str, tuple[int, str]] = {}  # okienko „Popraw” → (szkic, osoba)
        self._blokada = threading.Lock()

    @property
    def powitanie(self) -> str:
        return powitanie(self.uzytkownik)

    def _pamietaj(self, slownik: dict, klucz, wartosc) -> None:  # noqa: ANN001
        with self._blokada:
            slownik[klucz] = wartosc
            if len(slownik) > MAX_PAMIEC:
                for k in list(slownik)[: MAX_PAMIEC // 4]:
                    slownik.pop(k, None)

    # --- osoby ---------------------------------------------------------------------------------------------------
    def zapamietaj_osobe(self, osoba: dict, czlonek: dict | None = None) -> None:
        if osoba.get("id") is None or not (n := imie(osoba, czlonek)):
            return
        with self._blokada:
            if self._nazwy.get(str(osoba["id"])) == n:
                return
            self._nazwy[str(osoba["id"])] = n
        try:
            from openkamil.zespol import zespol

            zespol().zapamietaj_nazwe(KANAL, self.zespol, str(osoba["id"]), n)
        except Exception:  # noqa: BLE001  (imię jest pomocnicze)
            log.debug("discord: nie zapisałem imienia", exc_info=True)

    def nazwa_osoby(self, osoba: str) -> str | None:
        with self._blokada:
            if n := self._nazwy.get(osoba):
                return n
        try:
            from openkamil.zespol import zespol

            return zespol().nazwa(KANAL, self.zespol, osoba)
        except Exception:  # noqa: BLE001
            return None

    def rozmowa_prywatna(self, osoba: str) -> str | None:
        """Rozmowa prywatna z osobą (`dm:<id>`). Discord ją otwiera, gdy osoba jest na wspólnym serwerze z Kamilem."""
        if not osoba or not osoba.isdigit():
            return None
        with self._blokada:
            if r := self._dm.get(osoba):
                return DM + r
        try:
            d = self.api.wywolaj("POST", "/users/@me/channels", recipient_id=osoba)
        except BladDiscorda as e:
            log.info("discord: rozmowa prywatna: %s %s", e.kod, e.opis)
            return None
        r = str((d or {}).get("id") or "")
        if not r:
            return None
        self._pamietaj(self._dm, osoba, r)
        return DM + r

    def zapamietaj_dm(self, osoba: str, kanal: str) -> None:
        self._pamietaj(self._dm, osoba, kanal)

    # --- kanały i wątki ------------------------------------------------------------------------------------------
    def zapamietaj_kanal(self, c: dict, serwer: str | None = None) -> None:
        if c.get("id") is None:
            return
        serwer = str(c.get("guild_id") or serwer or "") or None
        zamkniety = c.get("type") == WATEK_PRYWATNY
        for o in c.get("permission_overwrites") or []:
            if str(o.get("id")) == serwer and o.get("type") in (0, "0") and int(o.get("deny") or 0) & WIDZI_KANAL:
                zamkniety = True  # @everyone nie widzi kanału: kanał prywatny
        info = {
            "typ": c.get("type"),
            "rodzic": str(c.get("parent_id") or "") or None,
            "serwer": serwer,
            "nazwa": c.get("name"),
            "zamkniety": zamkniety,
        }
        with self._blokada:
            self._kanaly[str(c["id"])] = info

    def zapomnij_kanal(self, id_: str) -> None:
        with self._blokada:
            self._kanaly.pop(id_, None)

    def zapamietaj_role(self, serwer: str, role: list[dict]) -> None:
        for r in role or []:
            if str((r.get("tags") or {}).get("bot_id") or "") == self.zespol:
                with self._blokada:
                    self._role[serwer] = str(r["id"])

    def kanal_info(self, id_: str) -> dict | None:
        with self._blokada:
            if id_ in self._kanaly:
                return self._kanaly[id_]
        try:
            c = self.api.wywolaj("GET", f"/channels/{id_}")
        except BladDiscorda as e:
            log.debug("discord: kanał %s: %s", id_, e.kod)
            return None
        if not isinstance(c, dict):
            return None
        self.zapamietaj_kanal(c)
        with self._blokada:
            return self._kanaly.get(id_)

    def _zamkniety(self, kanal: str) -> bool:
        info = self.kanal_info(kanal) or {}
        if info.get("zamkniety"):
            return True
        if info.get("typ") in WATKI and info.get("rodzic"):
            return bool((self.kanal_info(info["rodzic"]) or {}).get("zamkniety"))
        return False

    def miejsce_kanalu(self, kanal: str, serwer: str | None) -> tuple[str, str | None]:
        """(rozmowa, wątek Discorda albo None) dla kanału, z którego przyszła wiadomość."""
        if not serwer:
            return DM + kanal, None
        info = self.kanal_info(kanal)
        if info and info.get("typ") in WATKI and info.get("rodzic"):
            return str(info["rodzic"]), kanal
        return kanal, None

    def _watek_istnieje(self, id_: str) -> bool:
        info = self.kanal_info(id_)
        return bool(info and info.get("typ") in WATKI)

    def _nazwa_watku(self, wiadomosc: str) -> str:
        with self._blokada:
            t = self._teksty.get(wiadomosc) or ""
        t = " ".join(re.sub(r"<[@#][!&]?\d+>", "", t).split())
        return (t[:80] + ("…" if len(t) > 80 else "")) or "Rozmowa z Kamilem"

    def _cel(self, miejsce: Miejsce) -> tuple[str, str | None]:
        """(kanał Discorda do wysłania, wiadomość, na którą to odpowiedź). Na kanale serwera pierwsza odpowiedź zakłada
        wątek z wiadomości, która zawołała Kamila; bez prawa do wątków odpowiedź idzie na kanale."""
        r, w = miejsce.rozmowa, miejsce.watek
        if r.startswith(DM):
            kanal = r[len(DM) :]
            return kanal, (w if w and w.isdigit() and w != kanal else None)
        if not w or w == r or not w.isdigit():
            return r, None
        with self._blokada:
            bez = w in self._bez_watku
        if bez:
            return r, w
        if self._watek_istnieje(w):
            return w, None
        try:
            t = self.api.wywolaj(
                "POST", f"/channels/{r}/messages/{w}/threads", name=self._nazwa_watku(w), auto_archive_duration=1440
            )
            if isinstance(t, dict):
                self.zapamietaj_kanal(t)
            return w, None
        except BladDiscorda as e:
            if e.kod_discorda == 160004:  # wątek z tej wiadomości już jest
                with self._blokada:
                    self._kanaly.setdefault(w, {"typ": 11, "rodzic": r, "serwer": None, "nazwa": None})
                return w, None
            log.info("discord: bez wątku (%s %s), odpowiadam na kanale", e.kod, e.opis)
            with self._blokada:
                self._bez_watku.add(w)
            return r, w

    # --- wysyłka -------------------------------------------------------------------------------------------------
    def _wyslij(
        self,
        kanal: str,
        tresc: str,
        odpowiedz: str | None = None,
        komp: list[dict] | None = None,
        osoba: str | None = None,
    ) -> str:
        pola: dict = {
            "content": tresc or "…",
            "flags": 4,  # bez podglądów linków
            "allowed_mentions": {"parse": [], "users": [osoba] if osoba else [], "replied_user": False},
            "components": komp,
        }
        if odpowiedz:
            pola["message_reference"] = {"message_id": odpowiedz, "fail_if_not_exists": False}
        r = self.api.wywolaj("POST", f"/channels/{kanal}/messages", **pola)
        nr = str((r or {}).get("id") or "")
        if nr:
            self._pamietaj(self._gdzie, nr, kanal)
        return nr

    def _tekst(self, miejsce: Miejsce, tekst: str, wzmianka: str | None, komp: list[dict] | None) -> str | None:
        kanal, odp = self._cel(miejsce)
        oznacz = wzmianka if wzmianka and wzmianka.isdigit() and not miejsce.rozmowa.startswith(DM) else None
        czesci = kt.podziel(na_discorda(tekst), MAX_TEKST) or ["…"]
        pierwsza = None
        for i, c in enumerate(czesci):
            tresc = (f"<@{oznacz}> " if oznacz and i == 0 else "") + c
            nr = self._wyslij(kanal, tresc, odp, komp if i == len(czesci) - 1 else None, oznacz if i == 0 else None)
            if nr:
                self._pamietaj(self._moje, (miejsce.rozmowa, nr), miejsce.watek)
            if pierwsza is None:
                pierwsza = nr
        return pierwsza

    def znak_pracy(self, miejsce: Miejsce, wiadomosc: str, wlacz: bool) -> None:
        """👀 na wiadomości zlecającej, zdjęte po odpowiedzi."""
        if not wiadomosc.isdigit():
            return
        with self._blokada:
            kanal = self._gdzie.get(wiadomosc)
        kanal = kanal or miejsce.rozmowa.removeprefix(DM)
        try:
            self.api.reakcja(kanal, wiadomosc, ZNAK_PRACY, wlacz)
        except Exception as e:  # noqa: BLE001  (znak pracy jest pomocniczy)
            log.debug("znak pracy w Discordzie: %s", e)

    def odpisz(
        self, miejsce: Miejsce, tekst: str, wzmianka: str | None, przycisk: Przycisk | None = None
    ) -> str | None:
        komp = None
        if przycisk is not None:
            guzik = kt.guzik_odpowiedzi(przycisk)
            if guzik is not None and (guzik.dane or _adres_publiczny(przycisk.adres)):
                komp = komponenty(kt.Karta("", ((guzik,),)))
            elif przycisk.adres:
                tekst = f"{tekst}\n\n{przycisk.etykieta}: {przycisk.adres}"
        return self._tekst(miejsce, tekst, wzmianka, komp)

    def napisz(self, rozmowa: str, tekst: str, przycisk: Przycisk | None = None) -> str | None:
        """Nowa wiadomość na kanale albo w rozmowie prywatnej (`dm:`), poza wątkiem."""
        kanal = rozmowa.removeprefix(DM)
        guzik = kt.guzik_odpowiedzi(przycisk) if przycisk is not None else None
        komp = komponenty(kt.Karta("", ((guzik,),))) if guzik is not None and guzik.dane else None
        pierwsza, czesci = None, kt.podziel(na_discorda(tekst), MAX_TEKST) or ["…"]
        for i, c in enumerate(czesci):
            pola = {"komp": komp} if komp and i == len(czesci) - 1 else {}  # przycisk pod ostatnią częścią
            try:
                nr = self._wyslij(kanal, c, **pola)
            except BladDiscorda as e:
                if i:
                    moze_poszlo(e)
                raise
            if pierwsza is None:
                pierwsza = nr
        return pierwsza

    def w_jednej(self, tekst: str) -> bool:
        """Czy `napisz` wyśle ten tekst jedną wiadomością."""
        return len(kt.podziel(na_discorda(tekst), MAX_TEKST)) <= 1

    def zmien_tekst(self, rozmowa: str, wiadomosc: str, tekst: str) -> None:
        kanal = rozmowa.removeprefix(DM)
        self.api.wywolaj("PATCH", f"/channels/{kanal}/messages/{wiadomosc}", content=na_discorda(tekst))

    def zdejmij_przycisk(self, miejsce: Miejsce, nr: str, tekst: str, wzmianka: str | None) -> None:  # noqa: ARG002
        self.api.wywolaj("PATCH", f"/channels/{self._cel(miejsce)[0]}/messages/{nr}", components=[])

    def usun_wiadomosc(self, rozmowa: str, wiadomosc: str) -> None:
        self.api.wywolaj("DELETE", f"/channels/{rozmowa.removeprefix(DM)}/messages/{wiadomosc}")

    # --- karty ---------------------------------------------------------------------------------------------------
    def _wyslij_karte(self, miejsce: Miejsce, karta: kt.Karta) -> tuple[str, str] | None:
        """(kanał, wiadomość) karty."""
        if karta.przed and not self._tekst(miejsce, karta.przed, None, None):
            return None  # bez pełnej treści nie ma karty: nikt nie zatwierdza w ciemno
        kanal, odp = self._cel(miejsce)
        nr = self._wyslij(kanal, kt.zmiesc(na_discorda(karta.tekst), MAX_TEKST), odp, komponenty(karta))
        if not nr:
            return None
        self._pamietaj(self._moje, (miejsce.rozmowa, nr), miejsce.watek)
        return (DM + kanal if miejsce.rozmowa.startswith(DM) else kanal), nr

    def zmien_karte(self, rozmowa: str, wiadomosc: str, karta: kt.Karta) -> None:
        """Ta sama wiadomość z nową treścią i przyciskami (bez przycisków: zdjęte), dla wszystkich w rozmowie."""
        with self._blokada:
            kanal = self._gdzie.get(wiadomosc)
        kanal = kanal or rozmowa.removeprefix(DM)
        self.api.wywolaj(
            "PATCH",
            f"/channels/{kanal}/messages/{wiadomosc}",
            content=kt.zmiesc(na_discorda(karta.tekst), MAX_TEKST) or "…",
            components=komponenty(karta),
        )

    def zdejmij_przyciski(self, kanal: str, wiadomosc: str) -> None:
        """Ta sama treść bez przycisków."""
        self.api.wywolaj("PATCH", f"/channels/{kanal}/messages/{wiadomosc}", components=[])

    def karta(self, miejsce: Miejsce, id_: int) -> str | None:
        """Karta zgody szkicu pod odpowiedzią; miejsce karty zapamiętane, żeby zdjąć przyciski po decyzji gdzie indziej."""
        sz = szkice.szkic(id_)
        if sz is None:
            return None
        gdzie = self._wyslij_karte(miejsce, kt.karta_zgody(sz, MAX_TEKST))
        if gdzie is None:
            return None
        zgoda.zapamietaj_karte(id_, gdzie[0], gdzie[1], KANAL)
        return gdzie[1]

    def karta_prosby(self, miejsce: Miejsce, p: prosby.Prosba) -> str | None:
        gdzie = self._wyslij_karte(miejsce, kt.karta_prosby(p))
        return gdzie[1] if gdzie else None

    def karta_pytan(self, miejsce: Miejsce, a: pytania.Ankieta) -> str | None:
        gdzie = self._wyslij_karte(miejsce, kt.karta_pytan(a, limit=MAX_TEKST))
        return gdzie[1] if gdzie else None

    def odswiez_pytania(self, a: pytania.Ankieta) -> None:
        if a.miejsce is None or not a.wiadomosc:
            return
        try:
            self.zmien_karte(a.miejsce.rozmowa, a.wiadomosc, kt.karta_pytan(a, limit=MAX_TEKST))
        except Exception as e:  # noqa: BLE001  (karta jest pomocnicza; odpowiedź już zapisana)
            log.warning("karta pytań w Discordzie: %s", e)

    def odswiez_prosbe(self, p: prosby.Prosba) -> None:
        if p.miejsce is None or not p.wiadomosc:
            return
        try:
            self.zmien_karte(p.miejsce.rozmowa, p.wiadomosc, kt.karta_prosby_zamknietej(p, self.nazwa_osoby))
        except Exception as e:  # noqa: BLE001
            log.warning("karta prośby w Discordzie: %s", e)

    def pokaz_postep(self, miejsce: Miejsce, w: Widok, nr: str | None) -> str | None:
        """Jedna wiadomość „Kamil pracuje…”: pierwsza w wątku, potem edytowana w miejscu."""
        karta = kt.karta_postepu(w, MAX_TEKST)
        if nr is None:
            gdzie = self._wyslij_karte(miejsce, karta)
            return gdzie[1] if gdzie else None
        self.zmien_karte(miejsce.rozmowa, nr, karta)
        return nr

    def usun_postep(self, miejsce: Miejsce, nr: str) -> None:
        with self._blokada:
            kanal = self._gdzie.get(nr)
        self.api.wywolaj("DELETE", f"/channels/{kanal or miejsce.rozmowa.removeprefix(DM)}/messages/{nr}")

    # --- interakcje ----------------------------------------------------------------------------------------------
    def odpowiedz(self, i: dict, typ: int, dane: dict | None = None) -> None:
        """Pierwsza odpowiedź na interakcję (Discord czeka na nią najwyżej 3 sekundy)."""
        self.api.wywolaj("POST", f"/interactions/{i['id']}/{i['token']}/callback", czas=5, type=typ, data=dane)

    def tylko_dla(self, i: dict, tekst: str) -> None:
        """Dalsza wiadomość do klikającego, widoczna tylko dla niego (do 15 minut po kliknięciu)."""
        app = str(i.get("application_id") or self.aplikacja)
        try:
            self.api.wywolaj(
                "POST",
                f"/webhooks/{app}/{i['token']}",
                content=kt.zmiesc(tekst, MAX_TEKST),
                flags=TYLKO_DLA_CIEBIE,
                allowed_mentions={"parse": []},
            )
        except BladDiscorda as e:
            log.debug("discord: wiadomość dla klikającego: %s %s", e.kod, e.opis)

    def karta_zadania(self, miejsce: Miejsce, id_: int, zdanie: str, en: bool = False) -> str | None:
        """„Od teraz sam będę…” z przyciskami Zmień i Zatrzymaj (zgoda na całe zadanie)."""
        from openkamil import zakres_przyciski

        w = self._wyslij_karte(miejsce, zakres_przyciski.karta_tekstowa(id_, zdanie, en))
        return w[1] if w else None

    def okienko_zmiany(self, i: dict, zgoda_: tuple[int, str]) -> None:
        from openkamil import zakres_przyciski as zp

        j = w_jezyku(zp.jezyk(zgoda_[0]))
        pole = {"type": 4, "custom_id": "uwaga", "style": 2, "max_length": 2000, "required": True}
        pole["placeholder"] = j(zp.PRZYKLAD)[:100]
        opis = kt._przytnij(" ".join(f"{j('Teraz:')} {zgoda_[1]}".split()), 100)  # noqa: SLF001
        etykieta = {"type": 18, "label": j(zp.CO_ZMIENIC), "description": opis, "component": pole}
        okno = {"custom_id": f"n:{zgoda_[0]}", "title": j("Zmień zadanie"), "components": [etykieta]}
        self.odpowiedz(i, OKIENKO, okno)

    def okienko_poprawki(self, i: dict, sz: szkice.WidokSzkicu, osoba: str) -> None:
        j = w_jezyku(sz)
        tytul = " ".join(tytul_karty(sz).split())
        pole = {
            "type": 4,
            "custom_id": "uwaga",
            "style": 2,
            "max_length": 2000,
            "required": True,
            "placeholder": j("Na przykład: krócej i bez załącznika"),
        }
        etykieta = {"type": 18, "label": j("Co zmienić?"), "description": tytul[:100] or None, "component": pole}
        if not etykieta["description"]:
            etykieta.pop("description")
        self.odpowiedz(i, OKIENKO, {"custom_id": f"m:{sz.id}", "title": j(POPRAW_TYTUL), "components": [etykieta]})
        self._pamietaj(self._poprawki, f"m:{sz.id}:{osoba}", (sz.id, osoba))

    # --- pliki ---------------------------------------------------------------------------------------------------
    def zapamietaj_pliki(self, rozmowa: str, watek: str, m: dict) -> None:
        teraz = time.time()
        nowe: list[PlikDc] = []
        nr, przytoczona = str(m.get("id") or ""), m.get("referenced_message") or {}
        for wiadomosc in (m, *przekazane(m), przytoczona):
            # Przekazana wiadomość nie ma autora: pliki pokazuje ten, kto ją przekazał.
            autor = str((wiadomosc.get("author") or m.get("author") or {}).get("id") or "")
            for id_, nazwa, rozmiar, url, typ in pliki_z(wiadomosc):
                p = PlikDc(rozmowa, watek, autor, teraz, id_, nazwa, rozmiar, url, typ, nr)
                if wiadomosc is przytoczona:
                    p.wiadomosc, p.wyslano = str(wiadomosc.get("id") or ""), _kiedy(wiadomosc.get("timestamp"))
                nowe.append(p)
        self.pliki.dodaj(nowe)

    def _pliki_zlecenia(self, miejsce: Miejsce, zlecajacy: str, prywatna: bool) -> list[PlikDc]:
        wynik, widziane = [], set()
        for p in reversed(self.pliki.lista()):  # ten sam plik przysłany ponownie liczy się z nowszej wiadomości
            if p.rozmowa != miejsce.rozmowa:
                continue
            if not (p.watek == miejsce.watek or (prywatna and p.autor == zlecajacy)):
                continue
            if p.id not in widziane:
                widziane.add(p.id)
                wynik.append(p)
        return wynik[::-1]

    def pobierz_pliki(self, miejsce: Miejsce, katalog: Path, zlecajacy: str, prywatna: bool) -> list[str]:
        """Pliki z wątku (i, w rozmowie prywatnej, z wcześniejszych wiadomości tej osoby) do `katalog`. Zwraca
        uwagi o plikach, których nie udało się pobrać, prostymi słowami; o dawniejszych plikach spoza wątku milczy."""
        from openkamil.kanaly.teams import _bezpieczna_nazwa

        uwagi: list[str] = []
        zajete = pr.zajete(katalog)
        razem = 0
        granica = time.time() - WSTECZ_S
        for p in pr.po_kolei(katalog, self._pliki_zlecenia(miejsce, zlecajacy, prywatna), lambda p: p.skad):
            if pr.mam(katalog, p.skad.id):
                continue
            dawny = p.watek != miejsce.watek and p.czas < granica
            limit = min(MAX_POBRANIE, pl.MAX_ROZMIAR_WEJSCIA)
            if p.rozmiar > limit:
                if not dawny:
                    uwagi.append(f"Plik {p.nazwa} jest za duży: biorę pliki do {limit // (1024 * 1024)} MB.")
                continue
            if len(zajete) >= MAX_PLIKOW:
                if not dawny:
                    uwagi.append(f"W wątku jest więcej niż {MAX_PLIKOW} plików; wziąłem {MAX_PLIKOW} najnowszych.")
                break
            try:
                tresc = self.api.pobierz(p.url, limit)
            except BladDiscorda as e:
                log.warning("pobieranie pliku z Discorda: %s %s", e.kod, e.opis)
                if not dawny:
                    uwagi.append(f"Nie udało mi się pobrać pliku {p.nazwa} z Discorda. Wyślij go jeszcze raz.")
                continue
            if razem + len(tresc) > MAX_RAZEM:
                if not dawny:
                    uwagi.append(f"Pliki w wątku mają razem ponad 50 MB; {p.nazwa} pominąłem.")
                continue
            razem += len(tresc)
            cel = katalog / _bezpieczna_nazwa(p.nazwa, zajete)
            cel.write_bytes(tresc)
            pr.dopisz(cel, p.skad)
        return uwagi

    def wyslij_pliki(self, miejsce: Miejsce, pliki: tuple[Path, ...]) -> str | None:
        """Gotowe pliki Kamila w wątku. None: pliki są w rozmowie, tekst: dlaczego nie."""
        kanal, odp = self._cel(miejsce)

        def jeden(p: Path) -> str | None:
            try:
                rozmiar = p.stat().st_size
            except OSError as e:
                log.warning("plik do Discorda: %s", e)
                return tu("pliku nie dało się odczytać na tym komputerze")
            if rozmiar > MAX_WYSYLKA:
                return f"plik {p.name} jest większy niż 25 MB, a tyle najwyżej bot może wysłać na Discordzie"
            pola: dict = {"allowed_mentions": {"parse": []}}
            if odp:
                pola["message_reference"] = {"message_id": odp, "fail_if_not_exists": False}
            try:
                r = self.api.wyslij_plik(kanal, p, **pola)
            except BladDiscorda as e:
                log.warning("plik do Discorda: %s %s", e.kod, e.opis)
                wysylka_plikow.sprawdz(e)
                if e.kod == 413 or e.kod_discorda == 40005:
                    return f"plik {p.name} jest za duży dla tego serwera Discorda (zwykle najwyżej 10 MB)"
                return "Discord nie przyjął pliku"
            if nr := str((r or {}).get("id") or ""):
                self._pamietaj(self._gdzie, nr, kanal)
                self._pamietaj(self._moje, (miejsce.rozmowa, nr), miejsce.watek)
            return None

        return wysylka_plikow.po_kolei("Discord", pliki, jeden)

    # --- wejście -------------------------------------------------------------------------------------------------
    def _oznaczono(self, m: dict) -> bool:
        if any(str(u.get("id")) == self.zespol for u in m.get("mentions") or []):
            return True
        r = m.get("referenced_message") or {}
        if str((r.get("author") or {}).get("id")) == self.zespol:
            return True
        with self._blokada:
            rola = self._role.get(str(m.get("guild_id") or ""))
        return bool(rola) and rola in [str(x) for x in m.get("mention_roles") or []]

    def _bez_oznaczenia(self, tekst: str, serwer: str | None) -> str:
        with self._blokada:
            rola = self._role.get(serwer or "")
        tekst = re.sub(rf"<@!?{self.zespol}>[\s,:]*", "", tekst)
        if rola:
            tekst = re.sub(rf"<@&{rola}>[\s,:]*", "", tekst)
        return tekst.strip()

    def watek(self, m: dict, rozmowa: str, watek_dc: str | None) -> str:
        """Pierwsza wiadomość wątku: wątek Discorda; poza nim wiadomość, na którą to odpowiedź (gdy Kamil ją zna),
        albo ta sama wiadomość."""
        if watek_dc:
            return watek_dc
        nr = str(m["id"])
        ref = m.get("message_reference") or {}
        odp = ref.get("message_id")
        if not odp or ref.get("type") not in (None, 0):  # 1: przekazana dalej, nie odpowiedź
            return nr
        odp = str(odp)
        with sesja() as s:
            w = dziennik.watek_wiadomosci(s, KANAL, self.zespol, rozmowa, odp)
        if w is None:
            with self._blokada:
                w = self._moje.get((rozmowa, odp))
        r = m.get("referenced_message") or {}
        if w is None and str((r.get("author") or {}).get("id")) == self.zespol:
            w = odp  # wiadomość Kamila spoza dziennika (np. po porządkach): wątek od niej
        return w or nr

    def zdarzenie(self, m: dict, edycja: bool = False) -> Zdarzenie | None:
        autor = m.get("author") or {}
        if m.get("id") is None or m.get("channel_id") is None:
            return None
        if not edycja and m.get("type", 0) not in ZWYKLE:
            return None
        kanal, serwer = str(m["channel_id"]), str(m.get("guild_id") or "") or None
        nr = str(m["id"])
        self._pamietaj(self._gdzie, nr, kanal)
        rozmowa, watek_dc = self.miejsce_kanalu(kanal, serwer)
        if not serwer:
            self.zapamietaj_dm(str(autor.get("id") or ""), kanal)
        wlasne = self._bez_oznaczenia(str(m.get("content") or ""), serwer)
        cudze = "\n\n".join(str(c["content"]) for c in przekazane(m) if c.get("content"))
        tekst = przytoczone.oznacz(None, cudze, wlasne)
        if edycja:
            return Zdarzenie(KANAL, self.zespol, rozmowa, None, Rodzaj.EDYCJA, nr, str(autor.get("id") or ""), tekst)
        oznaczono = self._oznaczono(m)
        if serwer and not oznaczono and not self.tresc and not tekst and not (m.get("attachments") or przekazane(m)):
            return None  # bez „Message Content Intent” Discord nie daje treści: nie ma czego zapisać
        watek = self.watek(m, rozmowa, watek_dc)
        self._pamietaj(self._teksty, nr, (wlasne or cudze)[:200])
        self.zapamietaj_pliki(rozmowa, watek, m)
        return Zdarzenie(
            KANAL,
            self.zespol,
            rozmowa,
            watek,
            Rodzaj.WIADOMOSC,
            nr,
            autor=str(autor.get("id") or "") or None,
            tekst=tekst,
            prywatna=not serwer,
            wzmianka=oznaczono,
            od_kamila=str(autor.get("id")) == self.zespol,
            od_bota=bool(autor.get("bot")) or bool(m.get("webhook_id")),
            zamknieta=bool(serwer) and self._zamkniety(kanal),
            nagrania=nagrania_z(m),
            pliki=tuple(p[1] for w in (m, *przekazane(m)) for p in pliki_z(w)),
        )


# --- wiadomości i kliknięcia -------------------------------------------------------------------------------------------
def obsluz_wiadomosc(
    m: dict, rozmowa: Rozmowa, kanal: DiscordKanal, edycja: bool = False, spoznione_od: float | None = None
) -> str:
    """Jedna wiadomość z rozmowy, do której Kamil ma dostęp. Zwraca, co z nią zrobiono (do logu i testów).
    `spoznione_od`: czekała, bo komputer był wyłączony od tej chwili (odpowiedź dostaje dopisek)."""
    if m.get("author"):
        kanal.zapamietaj_osobe(m["author"], m.get("member"))
    z = kanal.zdarzenie(m, edycja)
    if z is None:
        return "pomin"
    return str(rozmowa.przyjmij(replace(z, spoznione_od=spoznione_od) if spoznione_od else z))


def obsluz_usuniecie(d: dict, rozmowa: Rozmowa, kanal: DiscordKanal) -> str:
    """Ktoś usunął wiadomość (albo moderator kilka naraz). Discord podaje sam numer, więc autora bierzemy z dziennika;
    wiadomości, której Kamil nie zapisał, nie rusza. Jej pliki znikają z pamięci zawsze."""
    numery = {str(n) for n in [d.get("id"), *(d.get("ids") or [])] if n}
    if not numery or d.get("channel_id") is None:
        return "pomin"
    kanal.pliki.usun(lambda p: p.wiadomosc in numery)
    miejsce, _ = kanal.miejsce_kanalu(str(d["channel_id"]), str(d.get("guild_id") or "") or None)
    wynik = "pomin"
    for nr in sorted(numery):
        with sesja() as s:
            autor = dziennik.autor_wiadomosci(s, KANAL, kanal.zespol, miejsce, nr)
        if not autor or autor == kanal.zespol:
            continue
        z = Zdarzenie(
            KANAL, kanal.zespol, miejsce, None, Rodzaj.USUNIECIE, nr, autor, prywatna=not d.get("guild_id")
        )  # fmt: skip
        wynik = str(rozmowa.przyjmij(z))
    return wynik


def _osoba(i: dict) -> dict:
    return (i.get("member") or {}).get("user") or i.get("user") or {}


def obsluz_interakcje(i: dict, rozmowa: Rozmowa, kanal: DiscordKanal) -> str:
    """Kliknięcie przycisku albo okienko „Popraw”. Discord czeka na pierwszą odpowiedź najwyżej 3 sekundy, więc
    najpierw potwierdzenie, potem praca i wiadomość tylko dla klikającego."""
    osoba = _osoba(i)
    if osoba.get("id") is None:
        return "pomin"
    kanal.zapamietaj_osobe(osoba, i.get("member"))
    kto_id = str(osoba["id"])
    kto = f"{KANAL}:{kanal.zespol}:{kto_id}"

    def dla_osoby(tekst: str) -> str:
        return do_osoby(tekst, Miejsce(KANAL, kanal.zespol, str(i.get("channel_id") or ""), ""), kto_id)

    if i.get("type") == 5:
        return _okienko(i, rozmowa, kanal, kto_id, kto, dla_osoby)
    if i.get("type") != 3:
        return "pomin"
    m = i.get("message") or {}
    if not m.get("id"):
        kanal.odpowiedz(i, WIADOMOSC, {"content": dla_osoby(KARTA_STARA), "flags": TYLKO_DLA_CIEBIE})
        return "stara"
    nr, gdzie = str(m["id"]), str(m.get("channel_id") or i.get("channel_id") or "")
    if gdzie:
        kanal._pamietaj(kanal._gdzie, nr, gdzie)  # noqa: SLF001
    dane = str((i.get("data") or {}).get("custom_id") or "")

    def wykonuje(karta: kt.Karta) -> None:
        kanal.zmien_karte(gdzie, nr, karta)

    if dane.startswith(("p:", "n:")):  # okienko musi być pierwszą odpowiedzią: sprawdzenie od razu
        k = kt.klik(dane, kto, kanal.nazwa_osoby, rozmowa=gdzie)
        if k.popraw is not None:
            kanal.okienko_poprawki(i, k.popraw, kto_id)
            return "popraw"
        if k.zmien is not None:
            kanal.okienko_zmiany(i, k.zmien)
            return "zmien"
        kanal.odpowiedz(
            i, WIADOMOSC, {"content": kt.zmiesc(k.komunikat or dla_osoby(BLAD), MAX_TEKST), "flags": TYLKO_DLA_CIEBIE}
        )
        return "klik"
    kanal.odpowiedz(i, POTWIERDZ)
    try:
        k = kt.klik(dane, kto, kanal.nazwa_osoby, wykonuje, gdzie, MAX_TEKST, prywatnie=not i.get("guild_id"))
        if k.karta is not None:
            wykonuje(k.karta)
        tekst = k.komunikat
        if k.zdejmij:
            try:
                kanal.zdejmij_przyciski(gdzie, nr)
            except Exception as e:  # noqa: BLE001  (zlecenie już ruszyło; przycisk to dodatek)
                log.debug("zdjęcie przycisku w Discordzie: %s", e)
    except Exception:
        log.exception("kliknięcie w Discordzie")
        tekst = dla_osoby(BLAD)
    if tekst:
        kanal.tylko_dla(i, tekst)
    return "klik"


def wartosci_okienka(dane: dict) -> dict[str, str]:
    """Pola okienka: nowy układ (Label z jednym polem) i stary (rzędy z polami)."""
    wynik: dict[str, str] = {}
    for c in dane.get("components") or []:
        pola = [c.get("component")] if c.get("component") else (c.get("components") or [])
        for p in pola:
            if isinstance(p, dict) and p.get("custom_id"):
                wynik[str(p["custom_id"])] = str(p.get("value") or "")
    return wynik


def _zmiana_zadania(i: dict, rozmowa: Rozmowa, kanal: DiscordKanal, kto: str, dla_osoby: Callable[[str], str]) -> str:
    """Słowa z okienka „Zmień” pod zgodą na całe zadanie: nowe polecenie w wątku tej karty."""
    from openkamil import zakres_przyciski

    dane, serwer, gdzie = i.get("data") or {}, str(i.get("guild_id") or "") or None, str(i.get("channel_id") or "")
    uwaga, id_ = wartosci_okienka(dane).get("uwaga", "").strip(), str(dane["custom_id"]).removeprefix("n:")
    if not uwaga or not id_.isdigit() or not gdzie:
        kanal.odpowiedz(i, WIADOMOSC, {"content": dla_osoby(KARTA_STARA), "flags": TYLKO_DLA_CIEBIE})
        return "stara"
    kanal.odpowiedz(i, POTWIERDZ)
    gdzie_r, watek = kanal.miejsce_kanalu(gdzie, serwer)
    nr = str((i.get("message") or {}).get("id") or "")
    with kanal._blokada:  # noqa: SLF001
        watek = watek or kanal._moje.get((gdzie_r, nr)) or nr or None  # noqa: SLF001
    try:
        miejsce = Miejsce(KANAL, kanal.zespol, gdzie_r, watek)
        powod = zakres_przyciski.zmien(int(id_), kto, uwaga, miejsce, not serwer, rozmowa)
    except Exception:
        log.exception("zmiana zadania w Discordzie")
        powod = dla_osoby(BLAD)
    if powod:
        kanal.tylko_dla(i, powod)
        return "zmiana-odrzucona"
    return "zmiana"


def _okienko(
    i: dict, rozmowa: Rozmowa, kanal: DiscordKanal, kto_id: str, kto: str, dla_osoby: Callable[[str], str]
) -> str:
    """Uwaga z okienka „Popraw”: szkic odrzucony z uwagą i nowe zadanie w wątku szkicu."""
    dane = i.get("data") or {}
    klucz = str(dane.get("custom_id") or "")
    if klucz.startswith("n:"):
        return _zmiana_zadania(i, rozmowa, kanal, kto, dla_osoby)
    with kanal._blokada:  # noqa: SLF001
        czeka = kanal._poprawki.pop(f"{klucz}:{kto_id}", None)  # noqa: SLF001
    if czeka is None:
        try:
            czeka = (int(klucz.removeprefix("m:")), kto_id)  # po restarcie: szkic z okienka, osobę sprawdzi szkic
        except ValueError:
            kanal.odpowiedz(i, WIADOMOSC, {"content": dla_osoby(KARTA_STARA), "flags": TYLKO_DLA_CIEBIE})
            return "stara"
    kanal.odpowiedz(i, POTWIERDZ)
    id_, uwaga = czeka[0], wartosci_okienka(dane).get("uwaga", "")
    try:
        k, sz = kt.poprawka(id_, kto, uwaga, kanal.nazwa_osoby, str(i.get("channel_id") or ""))
    except Exception:
        log.exception("poprawka w Discordzie")
        kanal.tylko_dla(i, dla_osoby(BLAD))
        return "blad"
    gdzie = zgoda.karta(id_)
    if k.karta is not None and gdzie is not None:
        try:
            kanal.zmien_karte(gdzie[0], gdzie[1], k.karta)
        except Exception as e:  # noqa: BLE001  (decyzja już zapisana)
            log.warning("karta zgody w Discordzie: %s", e)
    if sz is None:
        if k.komunikat:
            kanal.tylko_dla(i, k.komunikat)
        return "poprawka-odrzucona"
    m = i.get("message") or {}
    serwer = str(i.get("guild_id") or "") or None
    kanal_dc = str(i.get("channel_id") or "")
    domyslna, watek_dc = kanal.miejsce_kanalu(kanal_dc, serwer) if kanal_dc else (sz.rozmowa or "", None)
    watek = sz.watek or watek_dc or (gdzie[1] if gdzie else str(m.get("id") or ""))
    miejsce = Miejsce(KANAL, kanal.zespol, sz.rozmowa or domyslna, watek)
    czyja = po_zgodzie.do_poprawki(sz, not serwer)
    rozmowa.popraw(miejsce, kto_id, zgoda.polecenie_poprawki(sz, uwaga), uwaga, **czyja)
    return "poprawka"
