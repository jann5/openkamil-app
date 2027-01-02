"""Telegram: tłumaczy wiadomości z Bot API na zdarzenia rozmowy i wykonuje odpowiedzi rdzenia.

Ten sam rdzeń co w Slacku i Teams (`openkamil.rozmowa`). Tu jest tylko to, co inne w Telegramie:
- rozmowa prywatna z botem: każda nowa wiadomość zaczyna wątek; odpowiedź na wiadomość Kamila ciągnie tamten wątek,
- grupa zespołu: Kamil słyszy tylko oznaczenie @bot, odpowiedź na swoją wiadomość i polecenia (tryb prywatności
  botów Telegrama, domyślnie włączony). Wątek to łańcuch odpowiedzi: Kamil odpowiada na wiadomość, która go zaczęła,
- znak „pracuję” to reakcja 👀 na wiadomości zlecającej,
- karty zgody, pytań i „Wymaga uwagi” to wiadomości z przyciskami pod spodem (inline keyboard); kliknięcie wraca
  jako `callback_query`. „Popraw” prosi o uwagę odpowiedzią na wiadomość Kamila (ForceReply),
- pliki: bot pobiera do 20 MB (getFile) i wysyła do 50 MB (sendDocument). Telegram nie daje botom historii, więc
  Kamil pamięta pliki z wiadomości, które widział (i z wiadomości, na którą ktoś odpowiedział, oznaczając Kamila).

Kto w ogóle może pisać do Kamila (właściciel, grupy zespołu), sprawdza `telegram_lokalny` przed tym modułem.
"""

from __future__ import annotations

import html
import logging
import re
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlparse

from openkamil import nagrania, obrazy, po_zgodzie, pytania, szkice, wysylka_plikow, zgoda
from openkamil import pliki as pl
from openkamil import pliki_rozmowy as pr
from openkamil import uwaga as prosby
from openkamil.db import sesja
from openkamil.kanaly import karty_tekstowe as kt
from openkamil.kanaly.pamiec_plikow import PamiecPlikow
from openkamil.kanaly.slowa_kart import do_osoby, w_jezyku
from openkamil.kanaly.slowa_kart import tytul as tytul_karty
from openkamil.kanaly.telegram_api import MAX_POBRANIE, MAX_WYSYLKA, BladTelegrama, Telegram
from openkamil.kanaly.telegram_format import bez_znacznikow, na_telegram, tabele
from openkamil.rozmowa import dziennik, przytoczone
from openkamil.rozmowa.model import Miejsce, Nagranie, Przycisk, Rodzaj, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rozmowa.postep import Widok
from openkamil.siec import moze_poszlo
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANAL = "telegram"
MAX_TEKST = 3800  # Telegram przyjmuje 4096 znaków; zapas na znaczniki HTML
MAX_PLIKOW = 10
MAX_RAZEM = 50 * 1024 * 1024
WSTECZ_S = 30 * 60  # w rozmowie prywatnej plik bywa osobną wiadomością tuż przed prośbą
PAMIEC_PLIKOW_S = 24 * 3600
ZNAK_PRACY = "👀"
MAX_PAMIEC = 2000  # tyle wysłanych wiadomości pamięta swój wątek
CZAS_KLIKU_S = 4.0  # tyle czekamy z odpowiedzią na kliknięcie; dłuższe wykonanie kończy się w tle
POPRAW = "Napisz w odpowiedzi na tę wiadomość, co poprawić w szkicu „{}”."
KARTA_STARA = "Ta wiadomość jest za stara, żeby ją zmienić. Napisz do Kamila jeszcze raz."


def powitanie(bot: str) -> str:
    return (
        "Cześć, jestem Kamil, pracownik AI Waszego zespołu. Napisz mi tutaj, co mam zrobić, na przykład: "
        "„Zrób listę faktur z tego miesiąca, które nie są jeszcze opłacone”.\n"
        f"W grupie zespołu oznacz mnie @{bot} albo odpowiedz na moją wiadomość. Zanim cokolwiek wyślę albo zmienię, "
        "pokażę szkic i zapytam o zgodę."
    )


def imie(osoba: dict) -> str | None:
    n = " ".join(x for x in (osoba.get("first_name"), osoba.get("last_name")) if x).strip()
    return (n or osoba.get("username") or "")[:80] or None


def prywatny(chat: dict) -> bool:
    return chat.get("type") == "private"


def _widoczne(tekst: str) -> int:
    """Ile znaków z limitu Telegrama zajmie ten tekst po sformatowaniu (znaczniki się nie liczą)."""
    return kt.dlugosc(bez_znacznikow(na_telegram(tekst)))


def przekazal(m: dict) -> str | None:
    """Skąd jest wiadomość przekazana dalej (autor albo nazwa rozmowy; „” gdy nieznane). None: zwykła wiadomość."""
    o = m.get("forward_origin")
    if not isinstance(o, dict):
        return None
    chat = o.get("sender_chat") or o.get("chat") or {}
    return imie(o.get("sender_user") or {}) or str(o.get("sender_user_name") or chat.get("title") or "")


@dataclass
class PlikTg:
    rozmowa: str
    watek: str
    autor: str
    czas: float
    file_id: str
    nazwa: str
    rozmiar: int
    rodzaj: str  # dokument, zdjecie, audio, wideo, glos
    wiadomosc: str = ""  # numer wiadomości, w której przyszedł
    wyslano: float | None = None  # kiedy, gdy to plik z wiadomości przytoczonej, a nie z właśnie odebranej

    @property
    def skad(self) -> pr.Pochodzenie:
        return pr.Pochodzenie(self.file_id, self.nazwa, self.wyslano or self.czas, self.autor, self.wiadomosc)


def pliki_z(m: dict) -> list[tuple[str, str, int, str]]:
    """(file_id, nazwa, rozmiar, rodzaj) plików jednej wiadomości. Zdjęcie: największa wersja."""
    nr = m.get("message_id")
    wynik: list[tuple[str, str, int, str]] = []
    if d := m.get("document"):
        wynik.append((d["file_id"], d.get("file_name") or f"plik-{nr}", int(d.get("file_size") or 0), "dokument"))
    if zdj := m.get("photo"):
        z = max(zdj, key=lambda p: (p.get("file_size") or 0, p.get("width") or 0))
        wynik.append((z["file_id"], f"zdjecie-{nr}.jpg", int(z.get("file_size") or 0), "zdjecie"))
    for pole, rodzaj, domyslna in (
        ("audio", "audio", "nagranie-{}.mp3"),
        ("video", "wideo", "film-{}.mp4"),
        ("voice", "glos", "glosowka-{}.ogg"),  # Telegram nagrywa zawsze OGG
        ("video_note", "glos", "kolko-{}.mp4"),
    ):
        if d := m.get(pole):
            nazwa = d.get("file_name") or domyslna.format(nr)
            wynik.append((d["file_id"], nazwa, int(d.get("file_size") or 0), rodzaj))
    return wynik


def nagrania_z(m: dict) -> tuple[Nagranie, ...]:
    """Dźwięk z wiadomości. Słowami osoby jest tylko głosówka, którą sama nagrała: przekazana dalej to materiał."""
    swoja = przekazal(m) is None
    return tuple(
        Nagranie(nazwa, rozmiar, rodzaj == "glos" and swoja)
        for w in (m, *(m.get("album") or []))
        for _, nazwa, rozmiar, rodzaj in pliki_z(w)
        if nagrania.dzwiek(nazwa)
    )


def _adres_publiczny(adres: str) -> bool:
    """Telegram przyjmuje w przycisku tylko adres z internetu (nie localhost)."""
    u = urlparse(adres)
    return u.scheme == "https" and bool(u.hostname) and u.hostname not in ("localhost", "127.0.0.1", "::1")


def _klawiatura(karta: kt.Karta) -> dict:
    rzedy = []
    for rzad in karta.rzedy:
        r = []
        for g in rzad:
            if g.adres and _adres_publiczny(g.adres):
                r.append({"text": g.etykieta[:64], "url": g.adres})
            elif g.dane:
                r.append({"text": g.etykieta[:64], "callback_data": g.dane[:64]})
        if r:
            rzedy.append(r)
    return {"inline_keyboard": rzedy}


def _klawiatura_akcji(przycisk: Przycisk | None) -> dict | None:
    guzik = kt.guzik_odpowiedzi(przycisk) if przycisk is not None else None
    return _klawiatura(kt.Karta("", ((guzik,),))) if guzik is not None and guzik.dane else None


class TelegramKanal:
    nazwa = KANAL

    def __init__(self, api: Telegram, bot: dict):
        self.api = api
        self.bot = bot  # getMe: id, username, first_name
        self.zespol = str(bot["id"])
        self.uzytkownik = str(bot.get("username") or "")
        self._nazwy: dict[str, str] = {}
        self.pliki = PamiecPlikow(f"telegram-{self.zespol}", PlikTg, PAMIEC_PLIKOW_S, 300)
        self._tematy: dict[tuple[str, str], int] = {}  # (czat, wątek) → temat forum (message_thread_id)
        self._czesci: dict[tuple[str, str], str] = {}  # wiadomość Kamila → wątek, pod którym wyszła
        self._poprawki: dict[tuple[str, str], tuple[int, str]] = {}  # prośba o uwagę → (szkic, osoba)
        self._zmiany: dict[tuple[str, str], tuple[int, str, str]] = {}  # „co zmienić?” → (zgoda, osoba, wątek)
        self._blokada = threading.Lock()

    @property
    def powitanie(self) -> str:
        return powitanie(self.uzytkownik or "Kamil")

    # --- osoby ---------------------------------------------------------------------------------------------------
    def zapamietaj_osobe(self, osoba: dict) -> None:
        if osoba.get("id") is None or not (n := imie(osoba)):
            return
        with self._blokada:
            if self._nazwy.get(str(osoba["id"])) == n:
                return
            self._nazwy[str(osoba["id"])] = n
        try:
            from openkamil.zespol import zespol

            zespol().zapamietaj_nazwe(KANAL, self.zespol, str(osoba["id"]), n)
        except Exception:  # noqa: BLE001  (imię jest pomocnicze)
            log.debug("telegram: nie zapisałem imienia", exc_info=True)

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
        """W Telegramie rozmowa prywatna z botem ma numer osoby (działa, gdy osoba choć raz napisała do Kamila)."""
        return osoba or None

    def w_grupie(self, grupa: str, osoba: str, czas: float | None = None) -> bool | None:
        """None: Telegram nie chce powiedzieć (Kamil nie jest administratorem grupy)."""
        reszta = {} if czas is None else {"czas": czas}
        try:
            c = self.api.wywolaj("getChatMember", **reszta, chat_id=int(grupa), user_id=int(osoba)) or {}
        except BladTelegrama as e:
            if e.kod is None or e.kod == 429 or e.kod >= 500:
                raise
            return None
        if c.get("status") == "restricted":
            return c.get("is_member") is not False
        return c.get("status") not in ("left", "kicked")

    def czyta(self, rozmowa: str, osoba: str) -> bool:
        """Czy ta osoba nadal jest w grupie. W zwykłej grupie Telegram często tego nie mówi, więc liczy się pewne „nie”."""
        return self.w_grupie(rozmowa, osoba) is not False

    # --- wysyłka -------------------------------------------------------------------------------------------------
    def _temat(self, rozmowa: str, watek: str | None) -> int | None:
        if not watek:
            return None
        with self._blokada:
            return self._tematy.get((rozmowa, watek))

    def _wyslij(
        self,
        rozmowa: str,
        tekst_html: str,
        watek: str | None,
        klawiatura: dict | None = None,
        wymus_odpowiedz: dict | None = None,
    ) -> str:
        pola: dict = {
            "chat_id": rozmowa,
            "text": tekst_html,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "message_thread_id": self._temat(rozmowa, watek),
            "reply_markup": klawiatura or wymus_odpowiedz,
        }
        if watek and watek.isdigit():
            pola["reply_parameters"] = {"message_id": int(watek), "allow_sending_without_reply": True}
        try:
            r = self.api.wywolaj("sendMessage", **pola)
        except BladTelegrama as e:
            if e.kod != 400 or "entities" not in e.opis.lower():
                raise
            # Znaczniki, których Telegram nie przyjął: ta sama treść bez formatowania.
            pola.pop("parse_mode")
            pola["text"] = bez_znacznikow(tekst_html)
            r = self.api.wywolaj("sendMessage", **pola)
        nr = str((r or {}).get("message_id") or "")
        self._pamietaj_watek(rozmowa, nr, watek)
        return nr

    def _pamietaj_watek(self, rozmowa: str, wiadomosc: str, watek: str | None) -> None:
        """Każda wiadomość Kamila należy do swojego wątku (części odpowiedzi, „Kamil pracuje…”, karty, pliki), więc
        „Odpowiedz” pod nią trafia do tej samej pracy, a nie zaczyna nowej. `watek`: wiadomość, pod którą wyszła."""
        if not wiadomosc or not watek:
            return
        with self._blokada:
            self._czesci[(rozmowa, wiadomosc)] = self._czesci.get((rozmowa, watek), watek)
            if len(self._czesci) > MAX_PAMIEC:
                for k in list(self._czesci)[: MAX_PAMIEC // 4]:
                    self._czesci.pop(k, None)

    def _wzmianka(self, osoba: str | None) -> str:
        if not osoba or not osoba.lstrip("-").isdigit():
            return ""
        n = self.nazwa_osoby(osoba) or "Ty"
        return f'<a href="tg://user?id={osoba}">{html.escape(n)}</a>, '

    def _tekst(
        self, rozmowa: str, watek: str | None, tekst: str, wzmianka: str | None, klawiatura: dict | None
    ) -> str | None:
        czesci = kt.podziel(tabele(tekst), MAX_TEKST, _widoczne) or ["…"]
        pierwsza = None
        for i, c in enumerate(czesci):
            tresc = (self._wzmianka(wzmianka) if i == 0 else "") + na_telegram(c)
            try:
                nr = self._wyslij(rozmowa, tresc, watek, klawiatura if i == len(czesci) - 1 else None)
            except BladTelegrama as e:
                if i:
                    moze_poszlo(e)
                raise
            pierwsza = pierwsza or nr
        return pierwsza

    def znak_pracy(self, miejsce: Miejsce, wiadomosc: str, wlacz: bool) -> None:
        """👀 na wiadomości zlecającej, zdjęte po odpowiedzi."""
        if not wiadomosc.isdigit():
            return
        reakcja = [{"type": "emoji", "emoji": ZNAK_PRACY}] if wlacz else []
        try:
            self.api.wywolaj("setMessageReaction", chat_id=miejsce.rozmowa, message_id=int(wiadomosc), reaction=reakcja)
        except Exception as e:  # noqa: BLE001  (znak pracy jest pomocniczy)
            log.debug("znak pracy w Telegramie: %s", e)

    def odpisz(
        self, miejsce: Miejsce, tekst: str, wzmianka: str | None, przycisk: Przycisk | None = None
    ) -> str | None:
        klawiatura = None
        if przycisk is not None:
            guzik = kt.guzik_odpowiedzi(przycisk)
            if guzik is not None and (guzik.dane or _adres_publiczny(przycisk.adres)):
                klawiatura = _klawiatura(kt.Karta("", ((guzik,),)))
            elif przycisk.adres:
                tekst = f"{tekst}\n\n{przycisk.etykieta}: {przycisk.adres}"
        return self._tekst(miejsce.rozmowa, miejsce.watek, tekst, wzmianka, klawiatura)

    def napisz(self, rozmowa: str, tekst: str, przycisk: Przycisk | None = None) -> str | None:
        return self._tekst(rozmowa, None, tekst, None, _klawiatura_akcji(przycisk))

    def zdejmij_przycisk(self, miejsce: Miejsce, nr: str, tekst: str, wzmianka: str | None) -> None:  # noqa: ARG002
        pola = {"chat_id": miejsce.rozmowa, "message_id": int(nr), "reply_markup": {"inline_keyboard": []}}
        self.api.wywolaj("editMessageReplyMarkup", **pola)

    def w_jednej(self, tekst: str) -> bool:
        """Czy `napisz` wyśle ten tekst jedną wiadomością."""
        return len(kt.podziel(tabele(tekst), MAX_TEKST, _widoczne)) <= 1

    def zmien_tekst(self, rozmowa: str, wiadomosc: str, tekst: str) -> None:
        pola = {
            "chat_id": rozmowa,
            "message_id": int(wiadomosc),
            "text": na_telegram(tabele(tekst)),
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        try:
            self.api.wywolaj("editMessageText", **pola)
        except BladTelegrama as e:
            opis = e.opis.lower()
            if "not modified" in opis:
                return
            if e.kod != 400 or "entities" not in opis:
                raise
            pola.pop("parse_mode")
            pola["text"] = bez_znacznikow(str(pola["text"]))
            self.api.wywolaj("editMessageText", **pola)

    def usun_wiadomosc(self, rozmowa: str, wiadomosc: str) -> None:
        self.api.wywolaj("deleteMessage", chat_id=rozmowa, message_id=int(wiadomosc))

    # --- karty ---------------------------------------------------------------------------------------------------
    def _wyslij_karte(self, miejsce: Miejsce, karta: kt.Karta) -> str | None:
        if karta.przed:
            nr = self._tekst(miejsce.rozmowa, miejsce.watek, karta.przed, None, None)
            if not nr:  # bez pełnej treści nie ma karty: nikt nie zatwierdza w ciemno
                return None
        tresc = na_telegram(kt.zmiesc(karta.tekst, MAX_TEKST))
        return self._wyslij(miejsce.rozmowa, tresc, miejsce.watek, _klawiatura(karta)) or None

    def zmien_karte(self, rozmowa: str, wiadomosc: str, karta: kt.Karta) -> None:
        """Ta sama wiadomość z nową treścią i przyciskami (bez przycisków: zdjęte), dla wszystkich w rozmowie."""
        pola = {
            "chat_id": rozmowa,
            "message_id": int(wiadomosc),
            "text": na_telegram(kt.zmiesc(karta.tekst, MAX_TEKST)),
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": _klawiatura(karta),
        }
        try:
            self.api.wywolaj("editMessageText", **pola)
        except BladTelegrama as e:
            opis = e.opis.lower()
            if "not modified" in opis:
                return
            if e.kod != 400 or "entities" not in opis:
                raise
            pola.pop("parse_mode")
            pola["text"] = bez_znacznikow(str(pola["text"]))
            self.api.wywolaj("editMessageText", **pola)

    def zdejmij_przyciski(self, rozmowa: str, wiadomosc: str) -> None:
        """Ta sama treść bez przycisków."""
        pusta = {"inline_keyboard": []}
        self.api.wywolaj("editMessageReplyMarkup", chat_id=rozmowa, message_id=int(wiadomosc), reply_markup=pusta)

    def karta(self, miejsce: Miejsce, id_: int) -> str | None:
        """Karta zgody szkicu pod odpowiedzią; miejsce karty zapamiętane, żeby zdjąć przyciski po decyzji gdzie indziej."""
        sz = szkice.szkic(id_)
        if sz is None:
            return None
        nr = self._wyslij_karte(miejsce, kt.karta_zgody(sz, MAX_TEKST))
        if nr:
            zgoda.zapamietaj_karte(id_, miejsce.rozmowa, nr, KANAL)
        return nr

    def karta_prosby(self, miejsce: Miejsce, p: prosby.Prosba) -> str | None:
        return self._wyslij_karte(miejsce, kt.karta_prosby(p))

    def karta_pytan(self, miejsce: Miejsce, a: pytania.Ankieta) -> str | None:
        return self._wyslij_karte(miejsce, kt.karta_pytan(a, limit=MAX_TEKST))

    def odswiez_pytania(self, a: pytania.Ankieta) -> None:
        if a.miejsce is None or not a.wiadomosc:
            return
        try:
            self.zmien_karte(a.miejsce.rozmowa, a.wiadomosc, kt.karta_pytan(a, limit=MAX_TEKST))
        except Exception as e:  # noqa: BLE001  (karta jest pomocnicza; odpowiedź już zapisana)
            log.warning("karta pytań w Telegramie: %s", e)

    def odswiez_prosbe(self, p: prosby.Prosba) -> None:
        if p.miejsce is None or not p.wiadomosc:
            return
        try:
            self.zmien_karte(p.miejsce.rozmowa, p.wiadomosc, kt.karta_prosby_zamknietej(p, self.nazwa_osoby))
        except Exception as e:  # noqa: BLE001
            log.warning("karta prośby w Telegramie: %s", e)

    def pokaz_postep(self, miejsce: Miejsce, w: Widok, nr: str | None) -> str | None:
        """Jedna wiadomość „Kamil pracuje…”: pierwsza w wątku, potem edytowana w miejscu."""
        karta = kt.karta_postepu(w, MAX_TEKST)
        if nr is None:
            return self._wyslij_karte(miejsce, karta)
        self.zmien_karte(miejsce.rozmowa, nr, karta)
        return nr

    def usun_postep(self, miejsce: Miejsce, nr: str) -> None:
        self.api.wywolaj("deleteMessage", chat_id=miejsce.rozmowa, message_id=int(nr))

    def zapytaj_o_poprawke(self, rozmowa: str, karta: str, sz: szkice.WidokSzkicu, osoba: str) -> None:
        """„Popraw”: prośba o uwagę, na którą osoba odpowiada (Telegram od razu ustawia odpowiedź na tę wiadomość)."""
        j = w_jezyku(sz)
        tekst = self._wzmianka(osoba) + html.escape(j(POPRAW, " ".join(tytul_karty(sz).split())[:200]))
        wymus = {"force_reply": True, "selective": True, "input_field_placeholder": j("Co zmienić?")}
        nr = self._wyslij(rozmowa, tekst, karta, wymus_odpowiedz=wymus)
        if nr:
            with self._blokada:
                self._poprawki[(rozmowa, nr)] = (sz.id, osoba)

    def karta_zadania(self, miejsce: Miejsce, id_: int, zdanie: str, en: bool = False) -> str | None:
        """„Od teraz sam będę…” z przyciskami Zmień i Zatrzymaj (zgoda na całe zadanie)."""
        from openkamil import zakres_przyciski

        return self._wyslij_karte(miejsce, zakres_przyciski.karta_tekstowa(id_, zdanie, en))

    def zapytaj_o_zmiane(self, rozmowa: str, karta: str, zgoda_: tuple[int, str], osoba: str) -> None:
        """„Zmień”: odpowiedź na tę wiadomość to nowe polecenie do zadania, w wątku, w którym ono powstało."""
        from openkamil import zakres_przyciski as zp

        id_, opis = zgoda_
        j = w_jezyku(zp.jezyk(id_))
        tekst = self._wzmianka(osoba) + html.escape(f"{j(zp.CO_ZMIENIC)} {j('Teraz:')} {' '.join(opis.split())[:600]}")
        wymus = {"force_reply": True, "selective": True, "input_field_placeholder": j(zp.PRZYKLAD)[:64]}
        nr = self._wyslij(rozmowa, tekst, karta, wymus_odpowiedz=wymus)
        with self._blokada:
            if nr:
                self._zmiany[(rozmowa, nr)] = (id_, osoba, self._czesci.get((rozmowa, karta)) or karta)

    # --- pliki ---------------------------------------------------------------------------------------------------
    def zapamietaj_pliki(self, rozmowa: str, watek: str, m: dict) -> None:
        """Pliki z wiadomości (z całego albumu i z wiadomości, na którą odpowiada) do pamięci: Telegram nie daje botom historii."""
        teraz = time.time()
        nowe: list[PlikTg] = []
        nr, przytoczona = str(m.get("message_id") or ""), m.get("reply_to_message") or {}
        for wiadomosc in (m, *(m.get("album") or []), przytoczona):
            autor = str((wiadomosc.get("from") or {}).get("id") or "")
            for file_id, nazwa, rozmiar, rodzaj in pliki_z(wiadomosc):
                p = PlikTg(rozmowa, watek, autor, teraz, file_id, nazwa, rozmiar, rodzaj, nr)
                if wiadomosc is przytoczona:
                    p.wiadomosc, p.wyslano = str(wiadomosc.get("message_id") or ""), wiadomosc.get("date")
                nowe.append(p)
        self.pliki.dodaj(nowe)

    def _pliki_zlecenia(self, miejsce: Miejsce, zlecajacy: str, prywatna: bool) -> list[PlikTg]:
        wynik, widziane = [], set()
        for p in reversed(self.pliki.lista()):  # ten sam plik przysłany ponownie liczy się z nowszej wiadomości
            if p.rozmowa != miejsce.rozmowa:
                continue
            if not (p.watek == miejsce.watek or (prywatna and p.autor == zlecajacy)):
                continue
            if p.file_id not in widziane:
                widziane.add(p.file_id)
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
            if p.rozmiar > MAX_POBRANIE:
                if not dawny:
                    uwagi.append(f"Plik {p.nazwa} ma ponad 20 MB, a Telegram daje botom pobrać najwyżej 20 MB.")
                continue
            if len(zajete) >= MAX_PLIKOW:
                if not dawny:
                    uwagi.append(f"W wątku jest więcej niż {MAX_PLIKOW} plików; wziąłem {MAX_PLIKOW} najnowszych.")
                break
            try:
                info = self.api.wywolaj("getFile", file_id=p.file_id)
                tresc = self.api.pobierz(
                    str((info or {}).get("file_path") or ""), min(MAX_POBRANIE, pl.MAX_ROZMIAR_WEJSCIA)
                )
            except BladTelegrama as e:
                log.warning("pobieranie pliku z Telegrama: %s %s", e.kod, e.opis)
                if not dawny:
                    uwagi.append(f"Nie udało mi się pobrać pliku {p.nazwa} z Telegrama. Wyślij go jeszcze raz.")
                continue
            if razem + len(tresc) > MAX_RAZEM:
                if not dawny:
                    uwagi.append(f"Pliki w wątku mają razem ponad 50 MB; {p.nazwa} pominąłem.")
                continue
            if p.rodzaj == "zdjecie" and (wykryte := obrazy.rozszerzenie(tresc)):
                p = replace(p, nazwa=Path(p.nazwa).stem + wykryte)
            razem += len(tresc)
            cel = katalog / _bezpieczna_nazwa(p.nazwa, zajete)
            cel.write_bytes(tresc)
            pr.dopisz(cel, p.skad)
        return uwagi

    def wyslij_pliki(self, miejsce: Miejsce, pliki: tuple[Path, ...]) -> str | None:
        """Gotowe pliki Kamila jako dokumenty w wątku. None: pliki są w rozmowie, tekst: dlaczego nie."""

        def jeden(p: Path) -> str | None:
            try:
                rozmiar = p.stat().st_size
            except OSError as e:
                log.warning("plik do Telegrama: %s", e)
                return tu("pliku nie dało się odczytać na tym komputerze")
            if rozmiar > MAX_WYSYLKA:
                return f"plik {p.name} jest większy niż 50 MB, a tyle najwyżej bot może wysłać w Telegramie"
            pola: dict = {"chat_id": miejsce.rozmowa, "message_thread_id": self._temat(miejsce.rozmowa, miejsce.watek)}
            if miejsce.watek and miejsce.watek.isdigit():
                pola["reply_parameters"] = {"message_id": int(miejsce.watek), "allow_sending_without_reply": True}
            try:
                r = self.api.wyslij_plik("sendDocument", "document", p, **pola)
            except BladTelegrama as e:
                log.warning("plik do Telegrama: %s %s", e.kod, e.opis)
                wysylka_plikow.sprawdz(e)
                return str(e).rstrip(".").lower() if e.kod == 413 else "Telegram nie przyjął pliku"
            self._pamietaj_watek(miejsce.rozmowa, str((r or {}).get("message_id") or ""), miejsce.watek)
            return None

        return wysylka_plikow.po_kolei("Telegram", pliki, jeden)

    # --- wejście -------------------------------------------------------------------------------------------------
    def _oznaczono(self, m: dict) -> bool:
        # Telegram liczy pozycje w UTF-16 (emoji to dwa znaki), a Python w całych znakach.
        tekst = (m.get("text") or m.get("caption") or "").encode("utf-16-le")
        bot = self.uzytkownik.lower()
        cudza = przekazal(m) is not None  # oznaczenie w przekazanej wiadomości nie woła Kamila
        for e in [] if cudza else m.get("entities") or m.get("caption_entities") or []:
            od = 2 * e.get("offset", 0)
            kawalek = tekst[od : od + 2 * e.get("length", 0)].decode("utf-16-le", "ignore").lower()
            if e.get("type") == "mention" and bot and kawalek == f"@{bot}":
                return True
            if e.get("type") == "text_mention" and str((e.get("user") or {}).get("id")) == self.zespol:
                return True
            if e.get("type") == "bot_command" and bot and kawalek.endswith(f"@{bot}"):
                return True
        r = m.get("reply_to_message") or {}
        return str((r.get("from") or {}).get("id")) == self.zespol and not r.get("forum_topic_created")

    def _bez_oznaczenia(self, tekst: str) -> str:
        if self.uzytkownik:
            tekst = re.sub(rf"@{re.escape(self.uzytkownik)}\b[\s,:]*", "", tekst, flags=re.IGNORECASE)
        return tekst.strip()

    def _tresc(self, m: dict) -> str:
        """Tekst wiadomości; przekazany dalej jest oznaczony jako cudzy."""
        tekst = m.get("text") or m.get("caption") or ""
        od = przekazal(m)
        return self._bez_oznaczenia(tekst) if od is None else przytoczone.oznacz(od, tekst)

    def watek(self, m: dict) -> str:
        """Pierwsza wiadomość wątku: tej, na którą odpowiada (gdy Kamil ją zna), albo ta sama wiadomość."""
        rozmowa, nr = str(m["chat"]["id"]), str(m["message_id"])
        r = m.get("reply_to_message") or {}
        if r.get("message_id") is None or r.get("forum_topic_created"):
            return nr
        odp = str(r["message_id"])
        with sesja() as s:
            w = dziennik.watek_wiadomosci(s, KANAL, self.zespol, rozmowa, odp)
        if w is None:
            with self._blokada:
                w = self._czesci.get((rozmowa, odp))
        if w is None and str((r.get("from") or {}).get("id")) == self.zespol:
            w = odp  # wiadomość Kamila spoza dziennika (np. po porządkach): wątek od niej
        return w or nr

    def zdarzenie(self, m: dict, edycja: bool = False) -> Zdarzenie | None:
        chat, autor = m.get("chat") or {}, m.get("from") or {}
        if chat.get("id") is None or m.get("message_id") is None:
            return None
        rozmowa, nr = str(chat["id"]), str(m["message_id"])
        if edycja:
            return Zdarzenie(
                KANAL,
                self.zespol,
                rozmowa,
                None,
                Rodzaj.EDYCJA,
                nr,
                str(autor.get("id") or ""),
                self._tresc(m),
            )
        watek = self.watek(m)
        if m.get("is_topic_message") and m.get("message_thread_id"):
            with self._blokada:
                self._tematy[(rozmowa, watek)] = int(m["message_thread_id"])
        self.zapamietaj_pliki(rozmowa, watek, m)
        return Zdarzenie(
            KANAL,
            self.zespol,
            rozmowa,
            watek,
            Rodzaj.WIADOMOSC,
            nr,
            autor=str(autor.get("id") or "") or None,
            tekst=self._tresc(m),
            prywatna=prywatny(chat),
            wzmianka=self._oznaczono(m),
            od_kamila=str(autor.get("id")) == self.zespol,
            od_bota=bool(autor.get("is_bot")) or bool(m.get("sender_chat")),
            zamknieta=not prywatny(chat),  # grupa: wiedza tylko dla jej członków
            nagrania=nagrania_z(m),
            pliki=tuple(nazwa for w in (m, *(m.get("album") or [])) for _, nazwa, _, _ in pliki_z(w)),
        )


# --- wiadomości i kliknięcia -------------------------------------------------------------------------------------------
def obsluz_wiadomosc(
    m: dict, rozmowa: Rozmowa, kanal: TelegramKanal, edycja: bool = False, spoznione_od: float | None = None
) -> str:
    """Jedna wiadomość z rozmowy, do której Kamil ma dostęp. Zwraca, co z nią zrobiono (do logu i testów).
    `spoznione_od`: czekała, bo komputer był wyłączony od tej chwili (odpowiedź dostaje dopisek)."""
    if m.get("from"):
        kanal.zapamietaj_osobe(m["from"])
    if not edycja and (wynik := _poprawka(m, rozmowa, kanal) or _zmiana_zadania(m, rozmowa, kanal)) is not None:
        return wynik
    z = kanal.zdarzenie(m, edycja)
    if z is None:
        return "pomin"
    return str(rozmowa.przyjmij(replace(z, spoznione_od=spoznione_od) if spoznione_od else z))


def _poprawka(m: dict, rozmowa: Rozmowa, kanal: TelegramKanal) -> str | None:
    """Odpowiedź na prośbę „co poprawić?” od osoby, która kliknęła Popraw: uwaga do szkicu i nowe zadanie."""
    r = m.get("reply_to_message") or {}
    if r.get("message_id") is None or przekazal(m) is not None:
        return None
    klucz = (str(m["chat"]["id"]), str(r["message_id"]))
    osoba = str((m.get("from") or {}).get("id") or "")
    with kanal._blokada:  # noqa: SLF001
        czeka = kanal._poprawki.get(klucz)  # noqa: SLF001
        if czeka is None or czeka[1] != osoba:
            return None
        kanal._poprawki.pop(klucz, None)  # noqa: SLF001
    id_, uwaga = czeka[0], kanal._bez_oznaczenia(m.get("text") or m.get("caption") or "")  # noqa: SLF001
    kto = f"{KANAL}:{kanal.zespol}:{osoba}"
    k, sz = kt.poprawka(id_, kto, uwaga, kanal.nazwa_osoby, klucz[0])
    gdzie = zgoda.karta(id_)
    if k.karta is not None and gdzie is not None:
        try:
            kanal.zmien_karte(gdzie[0], gdzie[1], k.karta)
        except Exception as e:  # noqa: BLE001  (decyzja już zapisana)
            log.warning("karta zgody w Telegramie: %s", e)
    rozmowa_tg = klucz[0]
    if sz is None:
        if k.komunikat:
            kanal.odpisz(Miejsce(KANAL, kanal.zespol, rozmowa_tg, str(m["message_id"])), k.komunikat, None)
        return "poprawka-odrzucona"
    watek = sz.watek or (gdzie[1] if gdzie else str(m["message_id"]))
    miejsce = Miejsce(KANAL, kanal.zespol, sz.rozmowa or rozmowa_tg, watek)
    czyja = po_zgodzie.do_poprawki(sz, prywatny(m["chat"]))
    rozmowa.popraw(miejsce, osoba, zgoda.polecenie_poprawki(sz, uwaga), uwaga, **czyja)
    return "poprawka"


def _zmiana_zadania(m: dict, rozmowa: Rozmowa, kanal: TelegramKanal) -> str | None:
    """Odpowiedź na „Co zmienić?” od osoby, która kliknęła Zmień pod zgodą na całe zadanie."""
    from openkamil import zakres_przyciski

    r = m.get("reply_to_message") or {}
    uwaga = kanal._bez_oznaczenia(m.get("text") or m.get("caption") or "").strip()  # noqa: SLF001
    if r.get("message_id") is None or przekazal(m) is not None or not uwaga:
        return None
    klucz, osoba = (str(m["chat"]["id"]), str(r["message_id"])), str((m.get("from") or {}).get("id") or "")
    with kanal._blokada:  # noqa: SLF001
        czeka = kanal._zmiany.get(klucz)  # noqa: SLF001
        if czeka is None or czeka[1] != osoba:
            return None
        kanal._zmiany.pop(klucz, None)  # noqa: SLF001
    miejsce = Miejsce(KANAL, kanal.zespol, klucz[0], czeka[2])
    kto = f"{KANAL}:{kanal.zespol}:{osoba}"
    if powod := zakres_przyciski.zmien(czeka[0], kto, uwaga, miejsce, prywatny(m["chat"]), rozmowa):
        kanal.odpisz(miejsce, powod, None)
        return "zmiana-odrzucona"
    return "zmiana"


def obsluz_klik(cq: dict, kanal: TelegramKanal, czekaj: float = CZAS_KLIKU_S) -> str | None:
    """Kliknięcie przycisku pod wiadomością Kamila. Zwraca komunikat dla klikającego (odpowiedź na kliknięcie)."""
    from openkamil import zakres_przyciski

    m, osoba = cq.get("message") or {}, cq.get("from") or {}
    if not m.get("message_id") or osoba.get("id") is None:
        gdzie = Miejsce(KANAL, kanal.zespol, str((m.get("chat") or {}).get("id") or osoba.get("id") or ""), "")
        stara = do_osoby(KARTA_STARA, gdzie, str(osoba.get("id") or ""))
        kanal.api.wywolaj("answerCallbackQuery", callback_query_id=cq.get("id"), text=stara, show_alert=True)
        return stara
    kanal.zapamietaj_osobe(osoba)
    rozmowa, nr, kto_id = str(m["chat"]["id"]), str(m["message_id"]), str(osoba["id"])
    kto = f"{KANAL}:{kanal.zespol}:{kto_id}"

    def wykonuje(karta: kt.Karta) -> None:
        kanal.zmien_karte(rozmowa, nr, karta)

    wynik: list[str | None] = []
    gotowe = threading.Event()

    def praca() -> None:
        tekst: str | None = None
        try:
            k = kt.klik(
                str(cq.get("data") or ""),
                kto,
                kanal.nazwa_osoby,
                wykonuje,
                rozmowa,
                MAX_TEKST,
                prywatnie=rozmowa == kto_id,
            )
            if k.popraw is not None:
                kanal.zapytaj_o_poprawke(rozmowa, nr, k.popraw, kto_id)
                tekst = w_jezyku(k.popraw)("Napisz w odpowiedzi na moją wiadomość, co zmienić.")
            if k.zmien is not None:
                kanal.zapytaj_o_zmiane(rozmowa, nr, k.zmien, kto_id)
                j = w_jezyku(zakres_przyciski.jezyk(k.zmien[0]))
                tekst = j("Napisz w odpowiedzi na moją wiadomość, co zmienić.")
            if k.karta is not None:
                wykonuje(k.karta)
            tekst = tekst or k.komunikat
            if k.zdejmij:
                try:
                    kanal.zdejmij_przyciski(rozmowa, nr)
                except Exception as e:  # noqa: BLE001  (zlecenie już ruszyło; przycisk to dodatek)
                    log.debug("zdjęcie przycisku w Telegramie: %s", e)
        except Exception:
            log.exception("kliknięcie w Telegramie")
            tekst = "Coś poszło nie tak po mojej stronie. Spróbuj jeszcze raz za chwilę."
            tekst = do_osoby(tekst, Miejsce(KANAL, kanal.zespol, rozmowa, ""), kto_id)
        wynik.append(tekst)
        gotowe.set()

    threading.Thread(target=praca, name="telegram-klik", daemon=True).start()
    gotowe.wait(czekaj)
    tekst = wynik[0] if wynik else None
    try:
        kanal.api.wywolaj(
            "answerCallbackQuery",
            callback_query_id=cq.get("id"),
            text=(tekst or "")[:200] or None,
            show_alert=bool(tekst and len(tekst) > 90),
        )
    except Exception as e:  # noqa: BLE001  (Telegram sam zdejmie kręciołek po chwili)
        log.debug("odpowiedź na kliknięcie: %s", e)
    return tekst
