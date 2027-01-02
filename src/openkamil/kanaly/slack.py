"""Slack: tłumaczy zdarzenia Bolt na zdarzenia rozmowy i wykonuje odpowiedzi rdzenia.

Wszystkie wiadomości przychodzą jako zdarzenie `message` (DM, kanały, wątki). `app_mention` tylko potwierdzamy,
bo ta sama wiadomość przychodzi też jako `message`; dzięki temu zlecenie powstaje raz.
"""

import contextlib
import html
import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlparse

from slack_bolt import App
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError, SlackRequestError

from openkamil import (
    karta_zbiorcza,
    kopie_karty,
    nagrania,
    nazwy_plikow,
    po_zgodzie,
    przeczytane,
    pytania,
    szkice,
    telefon,
    wysylka_plikow,
    zgoda,
)
from openkamil import pliki as pl
from openkamil import pliki_rozmowy as pr
from openkamil import uwaga as prosby
from openkamil.jezyk_okna import dwa, wersja
from openkamil.kanaly import (
    slack_biurko,
    slack_formularz,
    slack_nadawca,
    slack_odebrane,
    slack_rozmowa,
    slack_wpis,
    slowa_kart,
)
from openkamil.kanaly.slack_format import na_slacka
from openkamil.odebrane_zdarzenia import ZAPISANA
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import goscie
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import AKCJA_DOKONCZ as AKCJA_DOKONCZ_PRZYCISKU
from openkamil.rozmowa.model import AKCJA_NAPRAW as AKCJA_NAPRAW_PRZYCISKU
from openkamil.rozmowa.model import AKCJA_PANEL as AKCJA_PANEL_PRZYCISKU
from openkamil.rozmowa.model import AKCJA_PROJEKT as AKCJA_PROJEKT_PRZYCISKU
from openkamil.rozmowa.model import Kontekst, Miejsce, Nagranie, Przycisk, Rodzaj, Wpis, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rozmowa.postep import SLOWA_STANU, Stan, Widok
from openkamil.siec import POGUBIONE_SLACKA, bez_sieci
from openkamil.szkice import BLAD, CZEKA, WYGASL, Rozstrzygniecie, WidokSzkicu
from openkamil.wazny_mail import Mail
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANAL = "slack"
ZNAK_PRACY = "hourglass_flowing_sand"  # ⏳
NIE_DO_ZMIANY = ("message_not_found", "cant_update_message", "channel_not_found", "is_archived")
# Przycisk z adresem: Slack otwiera stronę w przeglądarce i dodatkowo zgłasza kliknięcie, które tylko potwierdzamy.
AKCJA_PRZYCISKU = "kamil_przycisk"
AKCJA_DOKONCZ = "kamil_dokoncz"  # „Dokończ” pod komunikatem o przerwanym zleceniu; wartość to numer zlecenia
AKCJA_PANEL = "kamil_panel"  # „Otwórz panel” pod odpowiedzią; wartość to numer panelu
AKCJA_NAPRAW = "kamil_napraw"  # „Napraw” przy tym, co się rozłączyło (wartość to cel z naprawy.py)
AKCJA_PROJEKT = "kamil_projekt"  # „Otwórz na komputerze: …” na kanale; wartość to id projektu
# Karta zgody pod odpowiedzią Kamila (A1). Wartość przycisku to numer szkicu.
AKCJA_ZATWIERDZ, AKCJA_ODRZUC, AKCJA_POPRAW = "kamil_zatwierdz", "kamil_odrzuc", "kamil_popraw"
AKCJA_WYBOR = "kamil_wybor_"  # + numer przycisku na karcie z wyborem; wartość: „<szkic>:<klucz>”
OKNO_POPRAW = "kamil_popraw_okno"
# Karta „Wymaga uwagi” (Kamil czeka na człowieka w oknie przeglądarki). Wartość przycisku to id prośby.
AKCJA_PROSBA_WEJDZ = "kamil_prosba_wejdz"  # osoba z zespołu: link do okna dostaje dopiero po kliknięciu, tylko ona
AKCJA_PROSBA_GOTOWE, AKCJA_PROSBA_ANULUJ, AKCJA_PROSBA_OKNO = (
    "kamil_prosba_gotowe",
    "kamil_prosba_anuluj",
    "kamil_prosba_okno",
)
AKCJA_PROSBA_TELEFON = "kamil_prosba_telefon"  # to samo na telefonie właściciela
POLE_UWAGI = "uwaga"
# Karta pytań: przyciski odpowiedzi (wartość: ankieta, nr pytania, odpowiedź) i pole własnej odpowiedzi (Enter wysyła).
# Identyfikatory bloków zmieniają się z każdym pytaniem, więc Slack czyści pole przy przejściu do następnego.
AKCJA_PYTANIE = "kamil_pytanie_"
AKCJA_ZATRZYMAJ = "kamil_zatrzymaj"
AKCJA_PYTANIE_TEKST = "kamil_pytanie_tekst"
_BLOK_PYTANIA = re.compile(r"^kamil_pytania_(?:tekst_)?([0-9a-f]{8})_(\d+)$")
# Podtypy, które są zwykłą nową wiadomością osoby. Reszta (dołączenia, zmiany tematu itd.) nie trafia do Kamila.
_NOWA = {None, "file_share", "thread_broadcast", "me_message"}
# Pliki z wątku do zlecenia: rozsądne granice, żeby jeden wątek nie zapchał dysku ani czasu zlecenia. Reszta nie
# przepada: Kamil dobierze ją później (rozmowa_szukaj, pobierz=[numer]) albo człowiek da folder lub ZIP.
MAX_PLIKOW = 30
MAX_WYSYLKA = 1024**3  # jeden plik od Kamila: Slack przyjmuje pliki do 1 GB
MAX_RAZEM = 300 * 1024 * 1024
PRYWATNA_WSTECZ_S = 30 * 60  # w rozmowie prywatnej plik bywa osobną wiadomością tuż przed prośbą
PRYWATNA_LISTA_S = 7 * 24 * 3600  # starszych nie pobieramy, ale Kamil widzi ich nazwy („porównaj z wczorajszym”)
TLO_KANALU = 15  # tyle ostatnich wiadomości kanału przed wątkiem Kamil dostaje jako tło
TLO_KANALU_S = 24 * 3600  # i tylko z tego okna czasu (starsza rozmowa na kanale to zwykle inna sprawa)
TLO_PO_WATKU_S = 120  # wątek starszy niż tyle: tło dostaje też wiadomości kanału napisane już po jego rozpoczęciu
PO_WATKU = "(na kanale, już po rozpoczęciu tego wątku)"
WATEK_STRONY = 5  # do ~1000 wiadomości wątku
WATEK_WAZNY_S = 60.0  # tyle wątek pobrany dla kontekstu czeka na pobranie plików tego samego zlecenia
_HOSTY_PLIKOW = (".slack.com", ".slack-edge.com")
_ZLY_ZNAK = re.compile(r"[^\w ąćęłńóśźżĄĆĘŁŃÓŚŹŻ.,()-]")
BRAK_FILES_READ = tu(
    "Slack nie dał mi pobrać pliku {nazwa}: Kamil nie ma jeszcze uprawnienia do czytania plików. Właściciel musi "
    "dodać Kamila do Slacka ponownie (aplikacja OpenKamil → Slack → Dodaj do Slacka → Zezwól)."
)
BRAK_FILES_WRITE = "Kamil nie ma jeszcze w Slacku uprawnienia do wysyłania plików; trzeba dodać go do Slacka ponownie"


def _tekst(tekst: str | None, bot: str | None) -> str:
    """Wzmiankę Kamila zapisujemy czytelnie jako @Kamil. Inne wzmianki zostają jak są."""
    t = tekst or ""
    return t.replace(f"<@{bot}>", "@Kamil") if bot else t


def _nagrania(event: dict) -> tuple[Nagranie, ...]:
    """Dźwięk z wiadomości. Głosówką jest tylko nagranie zrobione w Slacku przez autora tej wiadomości: przekazana
    cudza głosówka to zwykłe nagranie, nie jego słowa."""
    wynik = []
    for f in event.get("files") or []:
        nazwa = f.get("name") or f.get("title") or ""
        w_slacku = f.get("subtype") in ("slack_audio", "slack_video")
        if nagrania.dzwiek(nazwa) or w_slacku:
            swoje = bool(event.get("user")) and f.get("user") == event.get("user")
            wynik.append(Nagranie(nazwa, int(f.get("size") or 0), w_slacku and swoje))
    return tuple(wynik)


def zdarzenie_z_wiadomosci(event: dict, bot: str | None, zespol: str, bot_id: str | None = None) -> Zdarzenie | None:
    """`bot_id`: po nim poznajemy słowa Kamila wysłane pod nazwą specjalisty (Slack nie podaje wtedy `user`)."""
    rozmowa = event.get("channel", "")
    prywatna = event.get("channel_type") == "im"
    zamknieta = event.get("channel_type") in ("group", "mpim")  # kanał prywatny, rozmowa kilku osób
    podtyp = event.get("subtype")
    if podtyp in _NOWA or podtyp == "bot_message":
        ts = event["ts"]
        autor = event.get("user") or (bot if bot_id and event.get("bot_id") == bot_id else event.get("bot_id"))
        od_kamila = bool(bot) and autor == bot
        return Zdarzenie(
            kanal=KANAL,
            zespol=zespol,
            rozmowa=rozmowa,
            watek=event.get("thread_ts") or ts,
            rodzaj=Rodzaj.WIADOMOSC,
            wiadomosc=ts,
            autor=autor,
            tekst=_tekst(event.get("text"), bot),
            prywatna=prywatna,
            wzmianka=bool(bot) and f"<@{bot}>" in (event.get("text") or ""),
            od_kamila=od_kamila,
            od_bota=not od_kamila and (podtyp == "bot_message" or bool(event.get("bot_id"))),
            zamknieta=zamknieta,
            nagrania=_nagrania(event),
            pliki=tuple(f.get("name") or f.get("title") or "plik" for f in event.get("files") or []),
        )
    if podtyp == "message_changed":
        nowa, stara = event.get("message") or {}, event.get("previous_message") or {}
        if nowa.get("subtype") == "tombstone":  # usunięta wiadomość z odpowiedziami w wątku: Slack zgłasza ją tak
            return Zdarzenie(
                kanal=KANAL,
                zespol=zespol,
                rozmowa=rozmowa,
                watek=nowa.get("thread_ts") or nowa.get("ts"),
                rodzaj=Rodzaj.USUNIECIE,
                wiadomosc=nowa["ts"],
                autor=stara.get("user"),
                prywatna=prywatna,
            )
        if nowa.get("text") == stara.get("text"):
            return None  # Slack zgłasza też zmiany licznika odpowiedzi; to nie jest edycja treści
        return Zdarzenie(
            kanal=KANAL,
            zespol=zespol,
            rozmowa=rozmowa,
            watek=nowa.get("thread_ts") or nowa.get("ts"),
            rodzaj=Rodzaj.EDYCJA,
            wiadomosc=nowa["ts"],
            autor=nowa.get("user"),
            tekst=_tekst(nowa.get("text"), bot),
            prywatna=prywatna,
        )
    if podtyp == "message_deleted":
        stara = event.get("previous_message") or {}
        return Zdarzenie(
            kanal=KANAL,
            zespol=zespol,
            rozmowa=rozmowa,
            watek=stara.get("thread_ts") or event.get("deleted_ts"),
            rodzaj=Rodzaj.USUNIECIE,
            wiadomosc=event["deleted_ts"],
            autor=stara.get("user"),
            prywatna=prywatna,
        )
    return None


def zdarzenie_z_reakcji(event: dict, zespol: str, dodana: bool) -> Zdarzenie | None:
    item = event.get("item") or {}
    if item.get("type") != "message":
        return None
    return Zdarzenie(
        kanal=KANAL,
        zespol=zespol,
        rozmowa=item.get("channel", ""),
        watek=None,  # Slack nie podaje wątku przy reakcji; rdzeń dopasuje go z dziennika
        rodzaj=Rodzaj.REAKCJA_DODANA if dodana else Rodzaj.REAKCJA_USUNIETA,
        wiadomosc=item["ts"],
        autor=event.get("user"),
        reakcja=event.get("reaction"),
    )


# Odpowiedzi Kamila bez rozwiniętych podglądów linków: źródła mają być linkiem, nie trzema dużymi kartami.
BEZ_PODGLADOW = {"unfurl_links": False, "unfurl_media": False}


WYSYLAM_PLIK = "Wysyłam plik: {}"


def rozmowa_prywatna(klient, osoba: str) -> str:  # noqa: ANN001  (slack_sdk.WebClient)
    """Dokąd napisać prywatnie do tej osoby: numer rozmowy, a zanim go poznamy, numer osoby (slack_rozmowa.py)."""
    return slack_rozmowa.rozmowa_prywatna(klient, osoba)


class SlackKanal:
    nazwa = KANAL
    wlasny_nadawca = True  # miejsce może przyjść ze specjalistą, pod którego nazwą pisać (slack_nadawca.py)

    def __init__(self, client: WebClient):
        self.client = client if isinstance(client, slack_rozmowa.Klient) else slack_rozmowa.Klient(client)
        self._bot: str | None = None
        self._adres = ""  # adres tego Slacka, do linków do wiadomości
        # Wątek pobrany dla kontekstu zlecenia czeka chwilę na pobranie plików z tego samego wątku (jedno czytanie
        # Slacka zamiast dwóch). Zlecenia idą równolegle, więc pod blokadą i po kluczu wątku.
        self._watki: dict[tuple[str, str], tuple[float, list[dict]]] = {}
        self._blokada = threading.Lock()

    def _odloz_watek(self, miejsce: Miejsce, wiad: list[dict]) -> None:
        teraz = time.monotonic()
        with self._blokada:
            self._watki = {k: v for k, v in self._watki.items() if teraz - v[0] < WATEK_WAZNY_S}
            self._watki[(miejsce.rozmowa, miejsce.watek)] = (teraz, wiad)

    def _wez_watek(self, miejsce: Miejsce) -> list[dict] | None:
        with self._blokada:
            zapis = self._watki.pop((miejsce.rozmowa, miejsce.watek), None)
        return zapis[1] if zapis and time.monotonic() - zapis[0] < WATEK_WAZNY_S else None

    def _ja(self) -> str | None:
        """Identyfikator Kamila w tym Slacku (żeby jego wiadomości w historii były podpisane „Kamil”)."""
        if self._bot is None:
            try:
                r = self.client.auth_test()
                self._bot, self._adres = r.get("user_id") or "", r.get("url") or ""
            except SlackApiError as e:
                log.warning("kim jest Kamil w Slacku: %s", e.response.get("error") if e.response is not None else e)
                self._bot = ""
        return self._bot or None

    def zamknieta(self, rozmowa: str) -> bool | None:
        """Kanał prywatny albo rozmowa kilku osób. None: Slack tego nie powiedział."""
        k = self.client.conversations_info(channel=rozmowa).get("channel") or {}
        if k.get("is_private") or k.get("is_mpim"):
            return True
        return False if k.get("is_private") is False else None

    def czyta(self, rozmowa: str, osoba: str) -> bool | None:
        """Czy ta osoba nadal widzi tę rozmowę; otwarty kanał widzi każdy z zespołu. None: Slack nie podał całej listy
        osób. Bez uprawnienia: BrakUprawnienia."""
        from openkamil.dostep_na_starcie import BrakUprawnienia
        from openkamil.kanaly.slack_szukaj import _czlonkowie

        try:
            if self.zamknieta(rozmowa) is False:
                return True
            osoby, wszyscy = _czlonkowie(self.client, rozmowa)
        except SlackApiError as e:
            kod = e.response.get("error") if e.response is not None else None
            if kod in ("channel_not_found", "not_in_channel", "is_archived"):
                return True  # Kamil też tam nie napisze: wynik i tak pójdzie prywatnie, z powodem (oddawanie.py)
            if kod == "missing_scope":
                chce, ma = (
                    {z.strip() for z in str(e.response.get(k) or "").split(",")} - {""} for k in ("needed", "provided")
                )
                # Starsza instalacja nie ma mpim:read. Z rozmowy kilku osób w Slacku nie da się wyjść, więc wynik zostaje.
                if chce - ma == {"mpim:read"}:
                    return True
                raise BrakUprawnienia(frozenset(chce - ma)) from e
            raise
        return True if osoba in osoby else False if osoby and wszyscy else None

    def kontekst(self, miejsce: Miejsce, prywatna: bool) -> Kontekst:
        """Cały wątek ze Slacka (także wiadomości sprzed oznaczenia Kamila) i, na kanale, ostatnie wiadomości przed
        wątkiem. W rozmowie prywatnej tło bierze rdzeń rozmowy z dziennika."""
        try:
            wiad = wiadomosci_watku(self.client, miejsce)
        except SlackApiError as e:
            log.warning("wątek ze Slacka: %s", e.response.get("error") if e.response is not None else e)
            return kontekst(self.client, miejsce, prywatna, self._ja(), watek=[], adres=self._adres)
        self._odloz_watek(miejsce, wiad)
        wynik = kontekst(self.client, miejsce, prywatna, self._ja(), watek=wiad, adres=self._adres)
        przeczytane.watek(miejsce, wiad, self._ja(), self._adres)
        return wynik

    def znak_pracy(self, miejsce: Miejsce, wiadomosc: str, wlacz: bool) -> None:
        metoda = self.client.reactions_add if wlacz else self.client.reactions_remove
        try:
            metoda(channel=miejsce.rozmowa, timestamp=wiadomosc, name=ZNAK_PRACY)
        except SlackApiError as e:
            # Znak pracy jest pomocniczy; jego brak nie może zatrzymać zlecenia.
            log.warning("znak pracy w Slacku: %s", e.response.get("error"))
        except Exception as e:  # noqa: BLE001  (brak sieci tym bardziej nie może zabrać gotowej odpowiedzi)
            log.warning("znak pracy w Slacku: %s", type(e).__name__)

    def odpisz(
        self, miejsce: Miejsce, tekst: str, wzmianka: str | None, przycisk: Przycisk | None = None
    ) -> str | None:
        def wyslij(p: slack_nadawca.Podpis):  # noqa: ANN202
            t = na_slacka(p.tekst(tekst))
            tresc = f"<@{wzmianka}> {t}" if wzmianka else t
            dodatki = {"blocks": bloki_z_przyciskiem(tresc, przycisk)} if przycisk else {}
            return self.client.chat_postMessage(
                channel=miejsce.rozmowa, thread_ts=miejsce.watek, text=tresc, **BEZ_PODGLADOW, **dodatki, **p.pola
            )

        return slack_nadawca.wyslij_tekst(self.client, miejsce, tekst, wyslij)

    def zdejmij_przycisk(self, miejsce: Miejsce, nr: str, tekst: str, wzmianka: str | None) -> None:
        self.schowaj_kroki(miejsce, nr, tekst, wzmianka)  # ta sama treść, bez bloku z przyciskami

    def pokaz_kroki(
        self, miejsce: Miejsce, nr: str, tekst: str, wzmianka: str | None, osoba: str, kroki: list[str]
    ) -> bool:
        from openkamil.kanaly import slack_krok

        return slack_krok.pokaz(self.client, miejsce, nr, tekst, wzmianka, osoba, kroki)

    def schowaj_kroki(self, miejsce: Miejsce, nr: str, tekst: str, wzmianka: str | None) -> None:
        from openkamil.kanaly import slack_krok

        slack_krok.schowaj(self.client, miejsce, nr, tekst, wzmianka)

    def pokaz_zadania(
        self, rozmowa: str, watek: str | None, osoba: str, zadania: tuple, en: bool, powitanie: bool = False
    ) -> str | None:
        from openkamil.kanaly import slack_start

        return slack_start.pokaz(self.client, rozmowa, watek, osoba, zadania, en, powitanie)

    def zawolaj(self, osoba: str) -> str:
        return f"<@{osoba}>"

    def pokaz_wazny(self, zespol: str, rozmowa: str, mail: Mail) -> tuple[str, str] | None:  # noqa: ARG002
        from openkamil.kanaly import slack_wazny

        return slack_wazny.pokaz(self.client, rozmowa, mail)

    def jezyk_osoby(self, zespol: str, osoba: str) -> bool:
        """Czy po angielsku, zanim ta osoba cokolwiek napisała (powitanie)."""
        return slack_biurko.jezyk_osoby(self.client, zespol, osoba)

    def odpisz_w_kolejce(self, miejsce: Miejsce, tekst: str, id_: int, najpierw: bool, en: bool) -> str | None:
        from openkamil.kanaly import slack_krok

        return slack_krok.o_kolejce(self.client, miejsce, tekst, id_, najpierw, en)

    def ruszylo_z_kolejki(self, miejsce: Miejsce, nr: str, tekst: str) -> None:
        from openkamil.kanaly import slack_krok

        slack_krok.bez_przyciskow(self.client, miejsce, nr, tekst)

    def napisz(self, rozmowa: str, tekst: str, przycisk: Przycisk | None = None) -> str | None:
        tresc = na_slacka(tekst)
        bloki = {"blocks": bloki_z_przyciskiem(tresc, przycisk)} if przycisk is not None else {}
        return self.client.chat_postMessage(channel=rozmowa, text=tresc, **bloki, **BEZ_PODGLADOW).get("ts")

    def napisz_jako(self, miejsce: Miejsce, tekst: str) -> str | None:
        """Nowa wiadomość w rozmowie, pod nazwą specjalisty z `miejsce`."""

        def wyslij(p: slack_nadawca.Podpis):  # noqa: ANN202
            return self.client.chat_postMessage(
                channel=miejsce.rozmowa, text=na_slacka(p.tekst(tekst)), **BEZ_PODGLADOW, **p.pola
            )

        return slack_nadawca.wyslij_tekst(self.client, miejsce, tekst, wyslij)

    def wyslij_pliki(self, miejsce: Miejsce, pliki: tuple[Path, ...]) -> str | None:
        """Gotowe pliki do wątku (files.getUploadURLExternal + completeUploadExternal). None: są w wątku."""
        zapowiedz: list[tuple[str, str]] = []
        powod = self._nadaj_pliki(miejsce, pliki, zapowiedz)
        if powod is not None and not getattr(powod, "niepewne", ()):
            for rozmowa, ts in zapowiedz:  # pliku nie ma, więc zapowiedź też znika
                with contextlib.suppress(Exception):
                    self.client.chat_delete(channel=rozmowa, ts=ts)
        return powod

    def _do_plikow(self, miejsce: Miejsce, pliki: tuple[Path, ...], zapowiedz: list[tuple[str, str]]) -> Miejsce:
        """Plik chce numeru rozmowy. Gdy znamy tylko osobę, podaje go Slack w odpowiedzi na krótką zapowiedź."""
        osoba = miejsce.rozmowa
        numer = slack_rozmowa.numer(self.client, osoba)
        if slack_rozmowa.to_osoba(numer):
            en = slack_biurko.jezyk_osoby(self.client, miejsce.zespol, osoba)
            tekst = wersja(dwa(WYSYLAM_PLIK, ", ".join(p.name for p in pliki)), en)
            watek = {"thread_ts": miejsce.watek} if miejsce.watek else {}
            r = self.client.chat_postMessage(channel=osoba, text=str(tekst), **watek, **BEZ_PODGLADOW)
            numer = str(r.get("channel") or osoba)
            if ts := r.get("ts"):
                zapowiedz.append((numer, ts))
        return miejsce if numer == osoba else replace(miejsce, rozmowa=numer)

    def _nadaj_pliki(self, miejsce: Miejsce, pliki: tuple[Path, ...], zapowiedz: list[tuple[str, str]]) -> str | None:
        for p in pliki:
            try:
                rozmiar = p.stat().st_size
            except OSError as e:
                log.warning("pliki do wątku: %s", e)
                return tu("pliku nie dało się odczytać na tym komputerze")
            if rozmiar > MAX_WYSYLKA:
                return f"plik {p.name} jest większy niż 1 GB, a tyle Slack przyjmuje w jednym pliku"
        try:
            miejsce = self._do_plikow(miejsce, pliki, zapowiedz)
            r = slack_nadawca.nadaj(
                self.client,
                miejsce,
                lambda podpis: self.client.files_upload_v2(
                    channel=miejsce.rozmowa,
                    thread_ts=miejsce.watek,
                    file_uploads=[{"file": str(p), "filename": p.name, "title": p.name} for p in pliki],
                    **podpis.pola,
                ),
            )
            wyslano = len(r.get("files") or []) if r is not None else 0
            log.info("pliki do wątku w Slacku: wysłano %d z %d", wyslano, len(pliki))
        except SlackApiError as e:
            kod = e.response.get("error") if e.response is not None else None
            log.warning("pliki do wątku w Slacku: %s", kod)
            if kod in POGUBIONE_SLACKA or (getattr(e.response, "status_code", None) or 0) >= 500:
                return wysylka_plikow.NieDoszly.z("Slack", "", niepewne=pliki)
            if kod == "missing_scope":
                return BRAK_FILES_WRITE
            if kod == "not_in_channel":
                return "Kamila nie ma na tym kanale"
            return "Slack nie przyjął pliku"
        except SlackRequestError as e:  # sama treść nie weszła na serwer, więc w wątku nic nie ma
            log.warning("pliki do wątku w Slacku: %s", str(e)[:200])
            return "Slack nie przyjął pliku"
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as e:
            log.warning("pliki do wątku w Slacku: %s", type(e).__name__)
            if bez_sieci(e):
                return "nie mam teraz połączenia: Slack"
            return wysylka_plikow.NieDoszly.z("Slack", "", niepewne=pliki)
        except OSError as e:
            log.warning("pliki do wątku: %s", e)
            return tu("pliku nie dało się odczytać na tym komputerze")
        return None

    def czas_wiadomosci(self, wiadomosc: str) -> float | None:
        """Numer wiadomości w Slacku to jej czas."""
        return _czas_ts(wiadomosc)

    def pobierz_pliki(self, miejsce: Miejsce, katalog: Path, zlecajacy: str, prywatna: bool) -> list[str]:
        """Pliki z wiadomości wątku (i, w rozmowie prywatnej, z wiadomości tuż przed nią) do `katalog`.
        Zwraca uwagi o plikach, których nie udało się pobrać, prostymi słowami."""
        return pobierz_pliki(
            self.client, miejsce, katalog, zlecajacy, prywatna, watek=self._wez_watek(miejsce), kamil=self._ja()
        )

    def _karta(self, miejsce: Miejsce, tekst: str, bloki: list[dict]):  # noqa: ANN202
        return slack_nadawca.nadaj(
            self.client,
            miejsce,
            lambda p: self.client.chat_postMessage(
                channel=miejsce.rozmowa, thread_ts=miejsce.watek, text=tekst, blocks=bloki, **p.pola
            ),
        )

    def karta(self, miejsce: Miejsce, id_: int) -> str | None:
        """Karta zgody szkicu w wątku: co, komu, gdzie, podgląd i Zatwierdź / Odrzuć / Popraw."""
        sz = szkice.szkic(id_)
        if sz is None:
            return None
        r = self._karta(
            miejsce,
            f"{slowa_kart.w_jezyku(sz)('Czeka na Twoją zgodę:')} {_w_slacku(sz, slowa_kart.opis(sz).co)}",
            bloki_karty(sz),
        )
        ts = r.get("ts")
        if ts:
            gdzie = r.get("channel") or miejsce.rozmowa
            zgoda.zapamietaj_karte(id_, gdzie, ts, KANAL)
            if slack_rozmowa.to_osoba(sz.rozmowa) and gdzie != sz.rozmowa:
                szkice.przenies(id_, gdzie)
        return ts

    def karta_prosby(self, miejsce: Miejsce, p: prosby.Prosba) -> str | None:
        """Karta „Wymaga uwagi”: czemu Kamil prosi o pomoc, Przejmij przeglądarkę (podgląd na żywo), Gotowe, Anuluj."""
        j = slowa_kart.w_jezyku(p)
        return self._karta(miejsce, f"{j('Wymaga uwagi:')} {slowa_kart.tytul(p)}", bloki_prosby(p)).get("ts")

    def karta_pytan(self, miejsce: Miejsce, a: pytania.Ankieta) -> str | None:
        """Karta z pytaniami Kamila w wątku: bieżące pytanie, odpowiedzi do kliknięcia, „Nie wiem” i własna odpowiedź."""
        slack_formularz.przygotuj(a)
        return self._karta(miejsce, tekst_pytan(a), bloki_pytan(a)).get("ts")

    def odswiez_pytania(self, a: pytania.Ankieta) -> None:
        """Po odpowiedzi: ta sama karta pokazuje następne pytanie albo komplet odpowiedzi."""
        if a.miejsce is None or not a.wiadomosc:
            return
        try:
            self.client.chat_update(
                channel=a.miejsce.rozmowa, ts=a.wiadomosc, text=tekst_pytan(a), blocks=bloki_pytan(a)
            )
        except SlackApiError as e:
            log.warning("karta pytań w Slacku: %s", e.response.get("error"))

    def pokaz_postep(self, miejsce: Miejsce, w: Widok, nr: str | None) -> str | None:
        """Żywa wiadomość „Kamil pracuje…”: pierwsza w wątku, potem edytowana w miejscu (nowe zdania, licznik)."""
        tresc = {"text": na_slacka(w.tekst()), "blocks": bloki_postepu(w)}
        if nr is None:
            r = self.client.chat_postMessage(channel=miejsce.rozmowa, thread_ts=miejsce.watek, **BEZ_PODGLADOW, **tresc)
            return r.get("ts")
        try:
            self.client.chat_update(channel=miejsce.rozmowa, ts=nr, **tresc)
        except SlackApiError as e:
            # Nieudana zmiana idzie wyżej (zostałoby „pracuje”), chyba że tej wiadomości nie ma albo nie da się ruszyć.
            if e.response.get("error") not in NIE_DO_ZMIANY:
                raise
        return nr

    def usun_postep(self, miejsce: Miejsce, nr: str) -> None:
        self.client.chat_delete(channel=miejsce.rozmowa, ts=nr)

    def odswiez_prosbe(self, p: prosby.Prosba) -> None:
        """Prośba zamknięta (na czacie, w pasku okna albo po 10 minutach): karta traci przyciski."""
        if p.miejsce is None or not p.wiadomosc:
            return
        j = slowa_kart.w_jezyku(p)
        try:
            self.client.chat_update(
                channel=p.miejsce.rozmowa,
                ts=p.wiadomosc,
                text=f"{j(prosby.STAN_PO_LUDZKU.get(p.stan, p.stan))}: {slowa_kart.tytul(p)}",
                blocks=bloki_prosby_zamknietej(p),
            )
        except SlackApiError as e:
            log.warning("karta prośby w Slacku: %s", e.response.get("error"))

    def rozmowa_prywatna(self, osoba: str) -> str:
        return rozmowa_prywatna(self.client, osoba)

    def prawdziwe(self, miejsce: Miejsce) -> Miejsce:
        """Miejsce zapisane jako numer osoby: ta sama rozmowa pod swoim numerem, gdy Slack już go podał."""
        numer = slack_rozmowa.zapisany(self.client, miejsce.rozmowa)
        return miejsce if numer == miejsce.rozmowa else replace(miejsce, rozmowa=numer)

    def pokaz_ponow(self, miejsce: Miejsce, nr: str, *tresc) -> bool:  # noqa: ANN002
        from openkamil.kanaly import slack_ponow

        return slack_ponow.pokaz(self.client, miejsce, nr, *tresc)

    def strefa(self, osoba: str) -> str | None:
        """Strefa czasowa osoby z jej profilu w Slacku (np. "Europe/Warsaw"), dla pory rutyny."""
        try:
            return (self.client.users_info(user=osoba).get("user") or {}).get("tz") or None
        except SlackApiError as e:
            log.warning("strefa czasowa w Slacku: %s", e.response.get("error") if e.response is not None else e)
            return None

    def karta_rutyn(self, miejsce: Miejsce, moje: list[dict], en: bool = False) -> str | None:
        """Karta „Twoje rutyny” w wątku, z przyciskami Wstrzymaj albo Wznów i Usuń przy każdej."""
        from openkamil.rutyny import slack_rutyn

        return slack_rutyn.karta(self.client, miejsce.rozmowa, miejsce.watek, moje, en)

    def karta_aplikacji(self, miejsce: Miejsce, aplikacje: list[dict], en: bool = False) -> str | None:
        """Karta „Aplikacje Kamila” w wątku, z przyciskami Sprawdź i Odłącz przy każdej."""
        from openkamil.aplikacje import slack_aplikacji

        return slack_aplikacji.karta(self.client, miejsce.rozmowa, miejsce.watek, aplikacje, en)

    def karta_zadania(self, miejsce: Miejsce, id_: int, zdanie: str, en: bool = False) -> str | None:
        """„Od teraz sam będę…” w wątku, z przyciskami Zmień i Zatrzymaj (zgoda na całe zadanie)."""
        from openkamil import zakres_przyciski

        return zakres_przyciski.slack_karta(self.client, miejsce, id_, zdanie, en)


# --- pliki z wątku -----------------------------------------------------------------------------------------------------
Pobierz = Callable[[str, str, int], bytes]  # (adres, token, limit bajtów) -> treść


def _pobierz_http(adres: str, token: str, limit: int) -> bytes:
    """Plik Slacka z tokenem bota. Tylko https na hostach Slacka; przekierowania też tylko tam."""

    class _TylkoSlack(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201, N802
            if not _host_slacka(newurl):
                raise OSError("przekierowanie poza Slacka")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    if not _host_slacka(adres):
        raise OSError("adres pliku spoza Slacka")
    req = urllib.request.Request(adres, headers={"Authorization": f"Bearer {token}"})  # noqa: S310  tylko https Slacka
    with urllib.request.build_opener(_TylkoSlack).open(req, timeout=60) as r:
        tresc = r.read(limit + 1)
        if "text/html" in (r.headers.get("Content-Type") or ""):
            raise PermissionError("Slack zwrócił stronę logowania zamiast pliku")
    if len(tresc) > limit:
        raise OSError("plik większy niż pozwala limit")
    return tresc


def _host_slacka(adres: str) -> bool:
    u = urlparse(adres)
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h[1:] or host.endswith(h) for h in _HOSTY_PLIKOW)


def _bezpieczna_nazwa(nazwa: str, zajete: set[str]) -> str:
    n = _ZLY_ZNAK.sub("_", nazwy_plikow.nfc(Path(nazwa or "plik").name)).strip(" .") or "plik"
    rdzen, roz = Path(n).stem[:90] or "plik", Path(n).suffix.lower()
    kandydat, i = f"{rdzen}{roz}", 2
    while nazwy_plikow.klucz(kandydat) in zajete:
        kandydat, i = f"{rdzen} ({i}){roz}", i + 1
    zajete.add(nazwy_plikow.klucz(kandydat))
    return kandydat


def _wpis(m: dict, bot: str | None) -> Wpis | None:
    """Wiadomość ze Slacka jako wpis rozmowy. Dołączenie do kanału i podobne zdarzenia systemowe pomijamy."""
    if not m.get("ts") or (m.get("subtype") not in _NOWA and m.get("subtype") != "bot_message"):
        return None
    tekst = _tekst(m.get("text"), bot)
    nazwy = [f.get("name") or f.get("title") for f in m.get("files") or [] if f.get("name") or f.get("title")]
    if nazwy:
        tekst = f"{tekst} [pliki: {', '.join(nazwy)}]".strip()
    if not tekst:
        return None
    if bot and m.get("user") == bot and (kto := slack_nadawca.specjalista(m)):
        tekst = f"*{kto}:* {tekst}"  # w rozmowie widać go jako nadawcę, a model ma wiedzieć, kto to pisał
    autor = m.get("user") or m.get("bot_id")
    return Wpis(wiadomosc=m["ts"], autor=autor, tekst=tekst, od_kamila=bool(bot) and m.get("user") == bot)


def wiadomosci_watku(client: WebClient, miejsce: Miejsce, strony: int = WATEK_STRONY) -> list[dict]:
    """Wszystkie wiadomości wątku ze Slacka (200 na stronę), od najstarszej. Błąd pierwszej strony idzie wyżej
    (SlackApiError). Gdy dalsza nie przyjdzie, bo Slack prosi o przerwę, zostaje to, co już jest."""
    wiad: list[dict] = []
    kursor = None
    for _ in range(strony):
        try:
            r = client.conversations_replies(channel=miejsce.rozmowa, ts=miejsce.watek, limit=200, cursor=kursor)
        except SlackApiError as e:
            if not wiad:
                raise
            log.warning("dalsza część wątku ze Slacka: %s", e.response.get("error") if e.response is not None else e)
            break
        wiad += r.get("messages") or []
        kursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not kursor:
            break
    po_kolei = sorted({m.get("ts"): m for m in wiad}.values(), key=lambda m: float(m.get("ts") or 0))
    return slack_nadawca.z_autorem(client, po_kolei)


def kontekst(
    client: WebClient,
    miejsce: Miejsce,
    prywatna: bool,
    bot: str | None,
    watek: list[dict] | None = None,
    adres: str = "",
) -> Kontekst:
    """`watek`: wiadomości wątku już pobrane ze Slacka (None: pobierz). `adres`: tego Slacka, do linków."""
    from openkamil.kanaly.slack_szukaj import Kim, link_do

    kim = Kim(adres=adres.rstrip("/"))

    def wpisy(wiad: list[dict]) -> list[Wpis]:
        return [replace(w, link=link_do(kim, miejsce.rozmowa, m)) for m in wiad if (w := _wpis(m, bot)) is not None]

    if watek is None:
        try:
            watek = wiadomosci_watku(client, miejsce)
        except SlackApiError as e:
            # Bez wątku ze Slacka Kamil pracuje na tym, co zapisał w dzienniku; zlecenie idzie dalej.
            log.warning("wątek ze Slacka: %s", e.response.get("error") if e.response is not None else e)
            watek = []
    tlo: list[dict] = []
    if not prywatna:
        try:
            r = client.conversations_history(
                channel=miejsce.rozmowa,
                latest=miejsce.watek,
                oldest=f"{max(0.0, float(miejsce.watek) - TLO_KANALU_S):.6f}",
                inclusive=False,
                limit=TLO_KANALU,
            )
            # Slack podaje od najnowszej
            tlo = slack_nadawca.z_autorem(client, list(reversed(r.get("messages") or [])))
        except (SlackApiError, ValueError) as e:
            log.warning("tło kanału przed wątkiem: %s", e)
    po = _kanal_po_watku(client, miejsce) if not prywatna else []
    return Kontekst(
        watek=tuple(wpisy(watek)),
        tlo=(*wpisy(tlo), *(replace(w, tekst=f"{PO_WATKU} {w.tekst}") for w in wpisy(po))),
    )


def _kanal_po_watku(client: WebClient, miejsce: Miejsce) -> list[dict]:
    """Starszy wątek: co pisano na kanale już po jego rozpoczęciu (bez Kamila, np. klient przesunął termin).
    Ostatnie TLO_KANALU wiadomości, od najstarszej. Świeży wątek tego nie potrzebuje (to samo co tło przed nim)."""
    try:
        if time.time() - float(miejsce.watek) < TLO_PO_WATKU_S:
            return []
        r = client.conversations_history(
            channel=miejsce.rozmowa, oldest=miejsce.watek, inclusive=False, limit=TLO_KANALU
        )
    except (SlackApiError, ValueError) as e:
        log.warning("kanał po rozpoczęciu wątku: %s", e)
        return []
    return slack_nadawca.z_autorem(client, list(reversed(r.get("messages") or [])))


def _czas_ts(ts: object) -> float | None:
    try:
        return float(str(ts))
    except ValueError:
        return None


def _skad(f: dict) -> pr.Pochodzenie:
    """Pochodzenie pliku Slacka. Pola `_…` dokładamy sami, z wiadomości, w której plik przyszedł."""
    return pr.Pochodzenie(
        id=str(f.get("id") or ""),
        nazwa=f.get("name") or f.get("title") or "plik",
        kiedy=_czas_ts(f.get("_ts")),
        autor=str(f.get("_autor") or f.get("user") or ""),
        wiadomosc=str(f.get("_wiadomosc") or ""),
    )


def _wiadomosci_z_plikami(
    client: WebClient, miejsce: Miejsce, zlecajacy: str, prywatna: bool, watek: list[dict] | None = None
) -> list[dict]:
    """Pliki z rozmowy, od najnowszej wiadomości, każdy z tym, kiedy, w której wiadomości i od kogo przyszedł. Ten sam
    plik przysłany ponownie liczy się z nowszej wiadomości."""
    wiad: list[dict] = list(watek) if watek is not None else wiadomosci_watku(client, miejsce, 5)  # do ~1000
    if prywatna:
        # Rozmowa prywatna: każda wiadomość to osobny wątek, a plik bywa wysłany chwilę przed prośbą.
        try:
            r = client.conversations_history(
                channel=miejsce.rozmowa,
                latest=miejsce.watek,
                oldest=f"{max(0.0, float(miejsce.watek) - PRYWATNA_LISTA_S):.6f}",
                inclusive=False,
                limit=100,
            )
            wiad += [
                m
                for m in r.get("messages") or []
                if m.get("user") == zlecajacy and m.get("thread_ts") in (None, m.get("ts"))
            ]
        except (SlackApiError, ValueError) as e:
            log.warning("pliki sprzed prośby w rozmowie prywatnej: %s", e)
    widziane: set[str] = set()
    wynik = []
    for m in sorted(wiad, key=lambda m: -(_czas_ts(m.get("ts")) or 0)):
        for f in m.get("files") or []:
            if f.get("id") and f["id"] not in widziane:
                widziane.add(f["id"])
                ts = m.get("ts")
                wynik.append({**f, "_ts": ts, "_wiadomosc": ts, "_autor": m.get("user") or f.get("user")})
    return wynik


def pobierz_pliki(
    client: WebClient,
    miejsce: Miejsce,
    katalog: Path,
    zlecajacy: str,
    prywatna: bool,
    pobierz: Pobierz | None = None,
    watek: list[dict] | None = None,
    kamil: str | None = None,
) -> list[str]:
    """`watek`: wiadomości wątku już pobrane ze Slacka przed tym zleceniem (None: pobierz). `kamil`: jego numer w tym
    Slacku, żeby jego własne pliki były na liście podpisane „Kamil”."""
    try:
        pliki = _wiadomosci_z_plikami(client, miejsce, zlecajacy, prywatna, watek)
    except SlackApiError as e:
        log.warning("pliki z wątku w Slacku: %s", e.response.get("error") if e.response is not None else e)
        return ["Nie udało mi się sprawdzić plików w tym wątku, bo Slack nie pokazał mi wiadomości."]
    teraz, starsze = [], []
    poczatek = _czas_ts(miejsce.watek) or 0
    for f in pliki:
        if kamil and f["_autor"] == kamil:
            f["_autor"] = pr.KAMIL
        dawny = prywatna and (_czas_ts(f["_ts"]) or 0) < poczatek - PRYWATNA_WSTECZ_S
        (starsze if dawny and f.get("mode") not in ("tombstone", "hidden_by_limit") else teraz).append(f)
    pr.niepobrane(katalog, [(_skad(f), f) for f in starsze])
    return zapisz_pliki(teraz, katalog, client.token or "", pobierz)[1]


def zapisz_pliki(
    pliki: list[dict], katalog: Path, token: str, pobierz: Pobierz | None = None
) -> tuple[list[str], list[str]]:
    """Pliki Slacka (obiekty `files`) do katalogu zlecenia: (zapisane nazwy, uwagi dla Kamila i osoby).

    Te same granice dla plików z wątku i znalezionych później: liczba, rozmiar jednego pliku i wszystkich razem.
    Każdy rodzaj pliku trafia do pracy: czego plik_czytaj nie przeczyta, to otworzy program (kod_uruchom).
    Plik, który już leży w katalogu, nie jest pobierany drugi raz: poznajemy go po numerze, a gdy nie znamy pochodzenia
    pliku na dysku, po nazwie i rozmiarze. Dwa różne pliki o tej samej nazwie zostają oba."""
    pobierz = pobierz or _pobierz_http
    uwagi: list[str] = []
    zapisane: list[str] = []
    obecne = {nazwy_plikow.klucz(f.name): f for f in katalog.iterdir() if f.is_file()} if katalog.is_dir() else {}
    zajete: set[str] = set(obecne)
    razem = 0
    pominiete: list[str] = []
    for f in pr.po_kolei(katalog, pliki, _skad):
        nazwa = f.get("name") or f.get("title") or "plik"
        if jest := pr.mam(katalog, str(f.get("id") or "")):
            zapisane.append(jest)
            continue
        roz = Path(nazwa).suffix.lower()
        rozmiar = int(f.get("size") or 0)
        adres = f.get("url_private_download") or f.get("url_private")
        if f.get("mode") in ("tombstone", "hidden_by_limit") or f.get("file_access") == "file_not_found":
            uwagi.append(f"Plik {nazwa} nie jest już dostępny w Slacku.")
            continue
        if f.get("mode") == "external" or f.get("is_external"):
            link = f.get("external_url") or f.get("permalink") or adres
            gdzie = f": {link}" if link else ""
            uwagi.append(
                f"Plik {nazwa} to link do innej usługi{gdzie}. Otworzę go w przeglądarce, jeśli będzie potrzebny."
            )
            continue
        if f.get("filetype") in ("quip", "canvas") or str(f.get("mimetype") or "").startswith("application/vnd.slack"):
            link = f.get("permalink") or adres
            gdzie = f": {link}" if link else ""
            uwagi.append(
                f"{nazwa} to kanwa Slacka, a nie plik{gdzie}. Otworzę ją w przeglądarce, jeśli będzie potrzebna, "
                "albo wklej mi jej treść."
            )
            continue
        if not adres:
            uwagi.append(f"Slack nie podał mi adresu pliku {nazwa}. Wyślij go jeszcze raz w tym wątku.")
            continue
        if len(zapisane) >= MAX_PLIKOW:
            pominiete.append(nazwa)
            continue
        if rozmiar > pl.MAX_Z_ROZMOWY:
            uwagi.append(
                f"Plik {nazwa} ma {rozmiar // (1024 * 1024)} MB, a z wątku biorę pliki do "
                f"{pl.MAX_Z_ROZMOWY // (1024 * 1024)} MB. Podziel go albo wrzuć do folderu, który mi udostępniasz."
            )
            continue
        if razem + rozmiar > MAX_RAZEM:
            pominiete.append(nazwa)
            continue
        juz = obecne.get(nazwy_plikow.klucz(_bezpieczna_nazwa(nazwa, set())))
        if juz is not None and not pr.znany(juz) and rozmiar and juz.stat().st_size == rozmiar:
            zapisane.append(juz.name)
            continue
        try:
            tresc = pobierz(adres, token, pl.MAX_Z_ROZMOWY)
        except PermissionError:
            uwagi.append(BRAK_FILES_READ.format(nazwa=nazwa))
            continue
        except Exception as e:  # noqa: BLE001  sieć, limit, przekierowanie
            log.warning("pobieranie pliku ze Slacka: %s", e)
            uwagi.append(f"Nie udało mi się pobrać pliku {nazwa} ze Slacka. Wyślij go jeszcze raz albo daj link.")
            continue
        if roz not in (".txt", ".md", ".csv", ".html", ".htm") and tresc[:15].lstrip().lower().startswith(
            (b"<!doctype html", b"<html")
        ):
            uwagi.append(BRAK_FILES_READ.format(nazwa=nazwa))
            continue
        razem += len(tresc)
        cel = katalog / _bezpieczna_nazwa(nazwa, zajete)
        cel.write_bytes(tresc)
        pr.dopisz(cel, _skad(f))
        zapisane.append(cel.name)
    if pominiete:
        uwagi.append(
            f"Wziąłem {len(zapisane)} plików z wątku (do {MAX_PLIKOW} plików i {MAX_RAZEM // (1024 * 1024)} MB naraz); "
            f"jeszcze nie pobrałem: {', '.join(pominiete[:10])}{' i innych' if len(pominiete) > 10 else ''}. "
            "Dobiorę je, gdy będą potrzebne, albo spakuj je do ZIP-a."
        )
    return zapisane, uwagi


# --- postęp pracy -------------------------------------------------------------------------------------------------------
STANY_POSTEPU = {s: f":{znak}: *{napis}*" for s, (znak, _, napis) in SLOWA_STANU.items()}


def bloki_postepu(w: Widok) -> list[dict]:
    """Zdania Kamila (zrobione ✓, bieżące ▸), a pod nimi stan i czas pracy małą czcionką.

    Bieżące zdanie idzie osobnym blokiem: Slack zwija długi blok („Show more”), a wtedy chowałby
    akurat to, co Kamil robi teraz. Zwinąć mogą się najwyżej zrobione kroki."""
    j = slowa_kart.w_jezyku(w)
    bloki: list[dict] = []
    zrobione, biezace = list(w.linie), None
    if zrobione and w.stan in (Stan.PRACUJE, Stan.PRZERWANE, Stan.WSTRZYMANE):  # ▸: ten krok nie jest skończony
        biezace = zrobione.pop()
    if zrobione and w.stan in (
        Stan.ODPOWIEDZ,
        Stan.GOTOWE,
        Stan.PYTA,
    ):  # praca skończona: teraz liczy się wynik pod spodem
        tekst = "\n".join(f"✓  {na_slacka(t)}" for t in slowa_kart.kroki_po_pracy(zrobione, j))
        bloki.append({"type": "context", "elements": [{"type": "mrkdwn", "text": tekst[-3000:]}]})
    elif zrobione:
        linie = [f"✓  {na_slacka(t)}" for t in zrobione]
        while len(linie) > 1 and len("\n".join(linie)) > 3000:  # po długiej pracy odpadają całe najstarsze zdania
            linie.pop(0)
        bloki.append({"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(linie)[-3000:]}})
    if biezace is not None:
        bloki.append({"type": "section", "text": {"type": "mrkdwn", "text": f"▸  {na_slacka(biezace)}"[:3000]}})
    if w.stan is Stan.ODPOWIEDZ:
        stan = w.po_pracy()
    else:
        stan = slowa_kart.stan_pracy(j, STANY_POSTEPU[w.stan]) + (f"  ·  {w.minuty} min" if w.minuty else "")
        stan += f"  ·  {na_slacka(w.teraz)}" if w.teraz else ""
    if stan:
        bloki.append({"type": "context", "elements": [{"type": "mrkdwn", "text": stan}]})
    if w.zatrzymaj is not None and w.stan is Stan.PRACUJE:
        bloki.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "action_id": AKCJA_ZATRZYMAJ,
                        "text": {"type": "plain_text", "text": j("Zatrzymaj")},
                        "value": str(w.zatrzymaj),
                        "style": "danger",
                    }
                ],
            }
        )
    return bloki


# --- karta zgody --------------------------------------------------------------------------------------------------------
def _mrkdwn(t: str) -> str:
    """Tekst od modelu w karcie: bez wzmianek i linków-pułapek Slacka (<!channel>, <@U…>, <http…|…>)."""
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _w_slacku(sz: WidokSzkicu, tekst: str) -> str:
    """Kanał wpisu jako link (Slack pokaże #nazwę zamiast identyfikatora)."""
    for x in karta_zbiorcza.pozycje(sz):
        tekst = slack_wpis.w_slacku(sz.narzedzie, x["argumenty"], tekst)
    return tekst


_LINK_OSOBY_LUB_KANALU = re.compile(r"<([#@])([A-Z0-9]+)(?:\|[^>]*)?>")


def _elementy(mrkdwn: str) -> list[dict]:
    """Oczyszczony tekst (`_mrkdwn`) jako elementy rich_text: linki do kanałów i osób zostają, a `*`, `_`, `~` i „`”
    z treści maila, notatki czy nazwy pliku to zwykłe znaki, nie formatowanie."""
    wynik, koniec = [], 0
    for m in _LINK_OSOBY_LUB_KANALU.finditer(mrkdwn):
        wynik.append({"type": "text", "text": html.unescape(mrkdwn[koniec : m.start()])})
        wynik.append(
            {"type": "channel", "channel_id": m[2]} if m[1] == "#" else {"type": "user", "user_id": m[2]},
        )
        koniec = m.end()
    wynik.append({"type": "text", "text": html.unescape(mrkdwn[koniec:])})
    return [x for x in wynik if x.get("text") != ""]


def _pogrubione(tekst: str) -> dict:
    return {"type": "text", "text": tekst, "style": {"bold": True}}


def _akapit(*elementy: dict) -> dict:
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": list(elementy)}]}


def _cytat(czesci: str | list[tuple[str, bool]]) -> dict:
    czesci = [(czesci, False)] if isinstance(czesci, str) else czesci
    elementy = [_pogrubione(t) if gruby else {"type": "text", "text": t} for t, gruby in czesci]
    return {"type": "rich_text", "elements": [{"type": "rich_text_quote", "elements": elementy}]}


def co_komu_gdzie(sz: WidokSzkicu) -> list[dict]:
    """Co Kamil chce zrobić, komu i gdzie: elementy rich_text na kartę w rozmowie i na Biurko."""
    o, j = slowa_kart.opis(sz), slowa_kart.w_jezyku(sz)
    komu = _mrkdwn(o.komu) if o.komu else None
    if sz.narzedzie == slack_wpis.NARZEDZIE:
        with contextlib.suppress(BladPamieci):  # link do kanału albo osoby: Slack pokaże nazwę
            cele = [slack_wpis.cel(x["argumenty"].get("kanal") or "").mrkdwn for x in karta_zbiorcza.pozycje(sz)]
            komu = ", ".join(dict.fromkeys(cele))
    tresc = _elementy(_w_slacku(sz, _mrkdwn(o.co)))
    if komu:
        tresc += [_pogrubione(f"\n{j('Komu')}: "), *_elementy(komu)]
    if o.gdzie:
        tresc += [_pogrubione(f"\n{j('Gdzie')}: "), *_elementy(_mrkdwn(o.gdzie))]
    return tresc


def bloki_karty(sz: WidokSzkicu) -> list[dict]:
    """Co Kamil chce zrobić i komu, podgląd, jeden wyraźny przycisk. Reszta drobnym drukiem.

    Cała treść to rich_text, nie mrkdwn ani blok kodu: człowiek czyta mail jak mail, a Slack niczego w nim nie zamieni
    na formatowanie, link ani wzmiankę."""
    j, podglad = slowa_kart.w_jezyku(sz), slowa_kart.podglad(sz)
    naglowek = [{"type": "emoji", "name": "raised_hand"}, _pogrubione(f" {j('Czeka na Twoją zgodę')}\n")]
    return [
        _akapit(*naglowek, *co_komu_gdzie(sz)),
        *([_cytat(slowa_kart.z_pogrubieniem(sz, podglad))] if podglad else []),
        *([_akapit(*_elementy(_mrkdwn(sz.dopisek)))] if sz.dopisek else []),
        {
            "type": "actions",
            "block_id": f"kamil_szkic_{sz.id}",
            "elements": _przyciski_karty(sz),
        },
        {"type": "context", "elements": [{"type": "mrkdwn", "text": slowa_kart.podpis(sz)}]},
    ]


def _przyciski_karty(sz: WidokSzkicu) -> list[dict]:
    j = slowa_kart.w_jezyku(sz)

    def przycisk(akcja: str, napis: str, wartosc: str = str(sz.id), **styl: str) -> dict:
        tekst = {"type": "plain_text", "text": napis}
        return {"type": "button", "action_id": akcja, "text": tekst, **styl, "value": wartosc}

    if sz.wybory:  # karta z wyborem: każda możliwość ma swój przycisk; własna odmowa: nie ma czego poprawiać
        mozliwosci = [
            przycisk(f"{AKCJA_WYBOR}{i}", napis, f"{sz.id}:{klucz}") for i, (klucz, napis) in enumerate(sz.wybory)
        ]
        popraw = [] if sz.odmowa else [przycisk(AKCJA_POPRAW, j("Popraw"))]
        return [*mozliwosci, przycisk(AKCJA_ODRZUC, sz.odmowa or j("Odrzuć")), *popraw]
    return [
        przycisk(AKCJA_ZATWIERDZ, j("Zatwierdź"), style="primary"),
        przycisk(AKCJA_ODRZUC, j("Odrzuć")),
        przycisk(AKCJA_POPRAW, j("Popraw")),
    ]


def _kto_po_ludzku(kto: str | None, j: slowa_kart.Slowa) -> str:
    """„slack:T1:U1” → wzmianka osoby; właściciel w aplikacji → „w aplikacji OpenKamil”."""
    if kto and kto.startswith("slack:") and kto.count(":") == 2:
        return f"<@{kto.rsplit(':', 1)[1]}>"
    return j("w aplikacji OpenKamil")


def bloki_rozstrzygniete(sz: WidokSzkicu, kto: str | None, uwaga: str | None = None) -> list[dict]:
    """Karta po kliknięciu: bez przycisków, najpierw wynik, a drobnym drukiem czego dotyczył i kto zdecydował."""
    d, j, nazwa = slowa_kart.po_decyzji(sz, uwaga), slowa_kart.w_jezyku(sz), slowa_kart.tytul(sz)
    reszta = (
        d.reszta if len(d.reszta) <= 2900 else f"{d.reszta[:2900].rstrip()}\n{j('(…całość w aplikacji OpenKamil)')}"
    )
    tresc = [{"type": "emoji", "name": d.znak}, _pogrubione(f" {d.glowa}")]
    if reszta:
        tresc += _elementy(("\n" if "\n" in reszta else " ") + _w_slacku(sz, _mrkdwn(reszta)))
    tytul = _w_slacku(sz, _mrkdwn(nazwa))
    decyzja = "" if kto == "" or sz.stan == WYGASL else f"{j('decyzja:')} {_kto_po_ludzku(kto, j)}  ·  "
    zwykly = tytul == _mrkdwn(nazwa)  # bez linku do kanału: `*` z nazwy pliku ma zostać gwiazdką
    return [
        _akapit(*tresc),
        {
            "type": "context",
            "elements": [
                {"type": "plain_text", "text": nazwa, "emoji": False}
                if zwykly and nazwa
                else {"type": "mrkdwn", "text": tytul or "Kamil"},
                {"type": "mrkdwn", "text": decyzja + j("szkic nr {}", sz.id)},
            ],
        },
    ]


def zmien_karte(
    client: WebClient, rozmowa: str, wiadomosc: str, sz: WidokSzkicu, kto: str | None, uwaga: str | None = None
) -> None:
    if not rozmowa:  # kliknięcie w zakładce głównej: karta stoi w rozmowie, a odpowiedź na Biurku
        slack_biurko.po_decyzji(client, sz, kto, uwaga)
        return
    try:
        pokaz_rozstrzygniete(client, rozmowa, wiadomosc, sz, kto, uwaga)
    except SlackApiError as e:
        log.warning("karta zgody w Slacku: %s", e.response.get("error"))
        kopie_karty.zgas(sz, kto, uwaga, slack=client)  # ta jedna się nie zmieniła, a pozostałe mają stracić przyciski
        return
    if sz.stan in szkice.BEZ_PRZYCISKOW:
        zgoda.zamknij_karte(sz.id)
        kopie_karty.zgas(sz, kto, uwaga, poza=(rozmowa, wiadomosc), slack=client)


def pokaz_rozstrzygniete(
    client: WebClient, rozmowa: str, wiadomosc: str, sz: WidokSzkicu, kto: str | None, uwaga: str | None = None
) -> None:
    """Jedna wiadomość z kartą: wynik zamiast przycisków."""
    j = slowa_kart.w_jezyku(sz)
    client.chat_update(
        channel=rozmowa,
        ts=wiadomosc,
        text=f"{j(zgoda.stan_karty(sz))}: {_w_slacku(sz, slowa_kart.tytul(sz))}",
        blocks=bloki_rozstrzygniete(sz, kto, uwaga),
    )


# --- karta „Wymaga uwagi” ---------------------------------------------------------------------------------------------
WEJSCIE = "Otwórz przeglądarkę Kamila i zrób to, o co prosi. {}"
WEJSCIE_UWAGA = (
    "Tylko Ty widzisz tę wiadomość, a link działa raz, przez 10 minut: nie przesyłaj go dalej. Gdy chcesz to zrobić na "
    "innym urządzeniu, kliknij tam „Przejmij przeglądarkę” jeszcze raz."
)


def bloki_wejscia(p: prosby.Prosba, adres: str) -> list[dict]:
    """Odpowiedź na „Przejmij przeglądarkę” osoby z zespołu: jednorazowy link do jej okna."""
    j = slowa_kart.w_jezyku(p)
    gdzie = f"*{_mrkdwn(p.strona)}*" if p.strona else ""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": j(WEJSCIE, gdzie).strip()}},
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "action_id": AKCJA_PROSBA_OKNO,
                    "text": {"type": "plain_text", "text": j("Otwórz przeglądarkę Kamila")},
                    "url": adres,
                    "style": "primary",
                }
            ],
        },
        {"type": "context", "elements": [{"type": "mrkdwn", "text": j(WEJSCIE_UWAGA)}]},
    ]


def bloki_prosby(p: prosby.Prosba) -> list[dict]:
    j = slowa_kart.w_jezyku(p)
    tekst = f":raised_hand: *{j('Wymaga uwagi.')}* {_mrkdwn(slowa_kart.tytul(p))}"
    if p.opis:
        tekst += f"\n{_mrkdwn(p.opis)}"
    przyciski: list[dict] = []
    okno = slowa_kart.okno_prosby(p)
    if okno:
        przyciski.append(
            {
                "type": "button",
                "action_id": AKCJA_PROSBA_OKNO,
                "text": {"type": "plain_text", "text": okno[0][:75]},
                "url": okno[1],
                "style": "primary",
            }
        )
    elif goscie.wejdzie(p):
        przyciski.append(
            {
                "type": "button",
                "action_id": AKCJA_PROSBA_WEJDZ,
                "text": {"type": "plain_text", "text": j("Przejmij przeglądarkę")},
                "value": p.id,
                "style": "primary",
            }
        )
    if telefon := slowa_kart.telefon_prosby(p):
        przyciski.append(
            {
                "type": "button",
                "action_id": AKCJA_PROSBA_TELEFON,
                "text": {"type": "plain_text", "text": telefon[0]},
                "url": telefon[1],
            }
        )
    przyciski += [
        {
            "type": "button",
            "action_id": AKCJA_PROSBA_GOTOWE,
            "text": {"type": "plain_text", "text": j("Gotowe")},
            "value": p.id,
        },
        {
            "type": "button",
            "action_id": AKCJA_PROSBA_ANULUJ,
            "text": {"type": "plain_text", "text": j("Anuluj")},
            "value": p.id,
        },
    ]
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": tekst[:2900]}},
        {"type": "actions", "block_id": f"kamil_prosba_{p.id}", "elements": przyciski},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": slowa_kart.wskazowka_prosby(p, okno=bool(okno)),
                }
            ],
        },
    ]


def bloki_prosby_zamknietej(p: prosby.Prosba) -> list[dict]:
    znak = {prosby.ZROBIONE: ":white_check_mark:", prosby.ANULOWANE: ":x:"}.get(p.stan, ":hourglass:")
    j = slowa_kart.w_jezyku(p)
    stan = j(prosby.STAN_PO_LUDZKU.get(p.stan, p.stan))
    przez = f" ({_kto_po_ludzku(p.rozstrzygnal, j)})" if p.rozstrzygnal else ""
    dalej = f" {j('Kamil dokańcza zadanie.')}" if p.stan == prosby.ZROBIONE else ""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"{znak} *{stan}*{przez}.{dalej}"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": _mrkdwn(slowa_kart.tytul(p))[:300]}]},
    ]


# --- karta pytań --------------------------------------------------------------------------------------------------------
def tekst_pytan(a: pytania.Ankieta) -> str:
    """Treść powiadomienia (i wersja dla czytników ekranu) karty pytań."""
    p, j = a.biezace, slowa_kart.w_jezyku(a)
    if p is None:
        return " ".join(slowa_kart.koniec_pytan(a))
    return f"{j('Kamil pyta:')} {slowa_kart.pytanie_na_karcie(a)}"


def _przycisk_pytania(a: pytania.Ankieta, i: int, etykieta: str, styl: str | None = None) -> dict:
    b = {
        "type": "button",
        "action_id": f"{AKCJA_PYTANIE}{i}",
        "text": {"type": "plain_text", "text": slowa_kart.odpowiedz_na_karcie(a, etykieta)[: pytania.MAX_OPCJA]},
        "value": json.dumps({"a": a.id, "n": a.nr, "o": etykieta}, ensure_ascii=False),
    }
    if styl:
        b["style"] = styl
    return b


def bloki_pytan(a: pytania.Ankieta) -> list[dict]:
    """Jedno pytanie naraz. Wyżej, drobnym drukiem, pytania z odpowiedziami; po ostatnim: komplet bez przycisków."""
    p, j = a.biezace, slowa_kart.w_jezyku(a)
    if a.formularz and p is not None:
        return slack_formularz.bloki(a)
    bloki: list[dict] = []
    if p is None:
        poczatek, dalej = slowa_kart.koniec_pytan(a)
        bloki.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f":white_check_mark: *{poczatek}* {dalej}",
                },
            }
        )
    else:
        licznik = slowa_kart.licznik_pytan(a)
        bloki.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f":speech_balloon: {licznik}"}]})
        bloki.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{_mrkdwn(p.tekst)}*"}})
    zrobione = [
        f":heavy_check_mark: {_mrkdwn(q)[:200]} *{_mrkdwn(o)[:300]}*" for q, o in slowa_kart.odpowiedzi_na_karcie(a)
    ]
    if zrobione:
        bloki.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(zrobione)[:2900]}]})
    if p is None:
        return bloki
    opcje = [_przycisk_pytania(a, i, o) for i, o in enumerate(p.opcje)]
    stale = [_przycisk_pytania(a, len(p.opcje) + i, o) for i, o in enumerate(pytania.STALE)]
    bloki.append({"type": "actions", "block_id": f"kamil_pytania_{a.id}_{a.nr}", "elements": opcje + stale})
    bloki.append(
        {
            "type": "input",
            "block_id": f"kamil_pytania_tekst_{a.id}_{a.nr}",
            "dispatch_action": True,
            "optional": True,
            "label": {"type": "plain_text", "text": j("Albo odpowiedz własnymi słowami")},
            "element": {
                "type": "plain_text_input",
                "action_id": AKCJA_PYTANIE_TEKST,
                "max_length": pytania.MAX_WLASNA,
                "dispatch_action_config": {"trigger_actions_on": ["on_enter_pressed"]},
                "placeholder": {"type": "plain_text", "text": j("Wpisz i naciśnij Enter")},
            },
        }
    )
    return bloki


def odpowiedz_z_klikniecia(body: dict) -> tuple[str, int, str] | None:
    """(ankieta, nr pytania, odpowiedź) z kliknięcia przycisku albo Enter w polu własnej odpowiedzi."""
    akcja = (body.get("actions") or [{}])[0]
    if akcja.get("action_id") == AKCJA_PYTANIE_TEKST:
        m = _BLOK_PYTANIA.match(str(akcja.get("block_id") or ""))
        if m is None:
            return None
        return m.group(1), int(m.group(2)), str(akcja.get("value") or "")
    try:
        v = json.loads(akcja.get("value") or "")
        return str(v["a"]), int(v["n"]), str(v["o"])
    except (ValueError, KeyError, TypeError):
        return None


def odswiez_karte(client: WebClient | None, id_: int, kto: str | None, uwaga: str | None = None) -> None:
    """Szkic rozstrzygnięty poza Slackiem (w aplikacji): karta w wątku traci przyciski i pokazuje wynik."""
    if client is None or (gdzie := zgoda.karta(id_)) is None or (sz := szkice.szkic(id_)) is None:
        return
    if sz.kanal not in (None, KANAL):  # karta w innym komunikatorze (np. Teams)
        return
    zmien_karte(client, gdzie[0], gdzie[1], sz, kto, uwaga)


def wygrany(r: Rozstrzygniecie) -> bool:
    """Czy to kliknięcie rozstrzygnęło szkic (także zatwierdzenie, po którym wykonanie się nie udało)."""
    return r.ok or (r.stan == BLAD and r.szkic is not None and not r.tekst.startswith("Nic nie zrobiłem"))


def _kto(body: dict) -> tuple[str, str, str]:
    """(zespół, osoba, kto) z kliknięcia; `kto` w tym samym zapisie co przy zleceniu: slack:<team>:<user>."""
    u = body.get("user") or {}
    zespol = (body.get("team") or {}).get("id") or u.get("team_id") or ""
    osoba = u.get("id") or ""
    return zespol, osoba, f"{KANAL}:{zespol}:{osoba}"


def _gdzie_karta(body: dict) -> tuple[str, str, str | None]:
    """(rozmowa, wiadomość karty, wątek) z kliknięcia przycisku."""
    c, m = body.get("container") or {}, body.get("message") or {}
    rozmowa = c.get("channel_id") or (body.get("channel") or {}).get("id") or ""
    ts = c.get("message_ts") or m.get("ts") or ""
    return rozmowa, ts, c.get("thread_ts") or m.get("thread_ts")


def _wartosc(body: dict) -> str:
    return str((body.get("actions") or [{}])[0].get("value") or "")


def _numer(body: dict) -> int | None:
    try:
        return int(_wartosc(body).partition(":")[0])
    except ValueError:
        return None


def jezyk_listy(body: dict, tytul: str) -> slowa_kart.Lista:
    """Język klikniętej karty z listą, poznany po jej tekście: karta nie zmienia języka po kliknięciu."""
    tekst = str((body.get("message") or {}).get("text") or "")
    return slowa_kart.Lista(tekst.startswith(slowa_kart.wzor_po_angielsku(tytul).partition("{}")[0]))


def _tylko_dla(
    client: WebClient,
    rozmowa: str,
    kto: str,
    watek: str | None,
    tekst: str,
    karta: object | None = None,
    bloki: list[dict] | None = None,
) -> None:
    """Uprzejma odpowiedź widoczna tylko dla klikającego, w języku karty; sama karta zostaje bez zmian."""
    if not rozmowa:  # kliknięcie w zakładce głównej: nie ma rozmowy, w której dałoby się to napisać
        slack_biurko.powiedz(client, kto, tekst)
        return
    _, zespol, osoba = kto.split(":", 2)
    tekst = slowa_kart.do_osoby(tekst, Miejsce(KANAL, zespol, rozmowa, watek or ""), osoba, karta)
    try:
        client.chat_postEphemeral(
            channel=rozmowa,
            user=osoba,
            text=tekst,
            **({"thread_ts": watek} if watek else {}),
            **({"blocks": bloki} if bloki else {}),
        )
    except SlackApiError as e:
        log.warning("odpowiedź tylko dla klikającego: %s", e.response.get("error"))


def okno_poprawki(sz: WidokSzkicu, rozmowa: str, wiadomosc: str, watek: str | None) -> dict:
    j = slowa_kart.w_jezyku(sz)
    return {
        "type": "modal",
        "callback_id": OKNO_POPRAW,
        "private_metadata": json.dumps({"id": sz.id, "rozmowa": rozmowa, "karta": wiadomosc, "watek": watek}),
        "title": {"type": "plain_text", "text": j("Popraw szkic")},
        "submit": {"type": "plain_text", "text": j("Popraw")},
        "close": {"type": "plain_text", "text": j("Anuluj")},
        "blocks": [
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": _w_slacku(sz, _mrkdwn(slowa_kart.tytul(sz))[:300])}],
            },
            {
                "type": "input",
                "block_id": POLE_UWAGI,
                "label": {"type": "plain_text", "text": j("Co zmienić?")},
                "element": {
                    "type": "plain_text_input",
                    "action_id": POLE_UWAGI,
                    "multiline": True,
                    "max_length": 2000,
                    "placeholder": {"type": "plain_text", "text": j("np. rabat 15% zamiast 10%, termin do piątku")},
                },
            },
        ],
    }


def bloki_z_przyciskiem(tresc: str, przycisk: Przycisk) -> list[dict]:
    """Tekst odpowiedzi i jeden główny przycisk pod nim. `text` wiadomości zostaje jako treść powiadomienia."""
    akcje = {
        AKCJA_DOKONCZ_PRZYCISKU: AKCJA_DOKONCZ,
        AKCJA_NAPRAW_PRZYCISKU: AKCJA_NAPRAW,
        AKCJA_PROJEKT_PRZYCISKU: AKCJA_PROJEKT,
        AKCJA_PANEL_PRZYCISKU: AKCJA_PANEL,
    }
    if przycisk.akcja in akcje:  # akcja w Kamilu, nie link: kliknięcie wraca jako block_actions
        guzik = {
            "type": "button",
            "action_id": akcje[przycisk.akcja],
            "text": {"type": "plain_text", "text": przycisk.etykieta[:75]},
            "value": przycisk.wartosc,
            "style": "primary",
        }
    else:
        guzik = {
            "type": "button",
            "action_id": AKCJA_PRZYCISKU,
            "text": {"type": "plain_text", "text": przycisk.etykieta[:75]},
            "url": przycisk.adres,
            "style": "primary",
        }
    return [
        *({"type": "section", "text": {"type": "mrkdwn", "text": t}} for t in _na_sekcje(tresc)),
        {"type": "actions", "elements": [guzik]},
    ]


def _na_sekcje(tresc: str, limit: int = 3000) -> list[str]:
    """Slack mieści w sekcji 3000 znaków: dłuższa odpowiedź idzie w kilku, cięta między akapitami, a nie urwana."""
    sekcje = []
    while len(tresc) > limit:
        ciecie = max(tresc.rfind("\n", 0, limit), 0) or max(tresc.rfind(" ", 0, limit), 0) or limit
        sekcje.append(tresc[:ciecie])
        tresc = tresc[ciecie:].lstrip("\n ")
    return [*sekcje, tresc]


def _zespol(body: dict, event: dict) -> str:
    return event.get("team") or body.get("team_id") or ""


def nazwa_z_profilu(event: dict) -> str | None:
    """Imię autora z samej wiadomości (Slack dokłada `user_profile`): bez uprawnienia do listy osób."""
    p = event.get("user_profile") or {}
    return p.get("display_name") or p.get("real_name") or p.get("name") or None


def _zapamietaj_nazwe(zespol: str, event: dict) -> None:
    if not (osoba := event.get("user")) or not (n := nazwa_z_profilu(event)):
        return
    try:
        from openkamil.zespol import zespol as zespol_

        zespol_().zapamietaj_nazwe(KANAL, zespol, osoba, n)
    except Exception:  # noqa: BLE001  (imię jest pomocnicze; jego brak nie może zatrzymać zlecenia)
        log.debug("slack: nie zapisałem imienia", exc_info=True)


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    slack_wpis.zapamietaj(None, app.client)

    @app.middleware
    def zapamietaj_klienta(context, next):  # noqa: ANN001, A002
        # Klient Slacka tego zespołu do wpisów po zgodzie (slack_napisz): kliknięcie przychodzi tą samą drogą.
        slack_wpis.zapamietaj(context.get("team_id"), context.get("client") or app.client)
        if (client := context.get("client")) is not None:
            context["client"] = slack_odebrane.z_pamiecia(client, context.get("team_id"))
        next()

    @app.event("message")
    def wiadomosc(body, event, context):  # noqa: ANN001
        przeczytane.zdarzenie(event, context.bot_user_id)
        z = zdarzenie_z_wiadomosci(event, context.bot_user_id, _zespol(body, event), context.bot_id)
        if z is not None:
            _zapamietaj_nazwe(z.zespol, event)
            if od := context.get(spoznienie.KONTEKST):  # czekała w przekaźniku: komputer był wyłączony
                z = replace(z, spoznione_od=od)
            rozmowa.przyjmij(z)
        if (zapisana := context.get(ZAPISANA)) is not None:  # przyszła z przekaźnika: jej kopia może zniknąć
            zapisana()

    @app.event(re.compile(r"^(channel|group)_left$"))
    def kamil_wyszedl(body, event, context):  # noqa: ANN001
        # Własna aplikacja Slacka (Socket Mode); przez centralę robi to slack_centrala. Bez obsługi Slack ponawiałby.
        slack_odebrane.wyszedl(_zespol(body, event), event, context.bot_user_id or "")

    @app.event("app_home_opened")
    def pierwsze_otwarcie(body, event, client):  # noqa: ANN001
        przeczytane.prywatna_z(event.get("channel"), event.get("user"))
        if event.get("tab") == "home" and event.get("user"):
            slack_biurko.otwarte(client, _zespol(body, event), event["user"], event.get("channel"))
        if event.get("tab") == "messages" and event.get("user") and event.get("channel"):
            rozmowa.powitaj(_zespol(body, event), event["user"], event["channel"])

    @app.action(AKCJA_PRZYCISKU)
    def przycisk(ack):  # noqa: ANN001
        ack()  # stronę otwiera sam Slack; bez potwierdzenia pokazałby przy przycisku ostrzeżenie

    def _klik(body: dict, client: WebClient, zatwierdz: bool, wybor: str | None = None) -> None:
        id_, (_, _, kto), (rozmowa_, karta_, watek) = _numer(body), _kto(body), _gdzie_karta(body)
        if id_ is None:
            return
        r = szkice.zatwierdz(id_, kto, wybor=wybor) if zatwierdz else szkice.odrzuc(id_, kto)
        if wygrany(r) and r.szkic is not None:
            zmien_karte(client, rozmowa_, karta_, r.szkic, kto)
            return
        _tylko_dla(client, rozmowa_, kto, watek, r.tekst, r.szkic or szkice.szkic(id_))
        sz = r.szkic
        # Szkic rozstrzygnięty gdzie indziej (np. w aplikacji), a karta jeszcze z przyciskami: pokaż jego stan.
        if (
            sz is not None
            and kto in (sz.kto, sz.osoba)
            and sz.stan in szkice.BEZ_PRZYCISKOW
            and (not zgoda.karta_zamknieta(sz.id) or zgoda.ma_kopie(sz.id))
        ):
            zmien_karte(client, rozmowa_, karta_, sz, None)

    @app.action(AKCJA_ZATWIERDZ)
    def zatwierdz(ack, body, client):  # noqa: ANN001
        ack()  # najpierw potwierdzenie (Slack czeka 3 s), potem wykonanie
        _klik(body, client, zatwierdz=True)

    @app.action(re.compile(rf"^{AKCJA_WYBOR}\d+$"))
    def wybierz(ack, body, client):  # noqa: ANN001
        ack()
        _klik(body, client, zatwierdz=True, wybor=_wartosc(body).partition(":")[2])

    @app.action(AKCJA_ODRZUC)
    def odrzuc(ack, body, client):  # noqa: ANN001
        ack()
        _klik(body, client, zatwierdz=False)

    @app.action(AKCJA_POPRAW)
    def popraw(ack, body, client):  # noqa: ANN001
        ack()
        id_, (_, _, kto), (rozmowa_, karta_, watek) = _numer(body), _kto(body), _gdzie_karta(body)
        sz = szkice.szkic(id_) if id_ is not None else None
        if sz is None or sz.stan != CZEKA or kto not in (sz.kto, sz.osoba):
            _tylko_dla(client, rozmowa_, kto, watek, szkice._dlaczego_nie(sz, kto, id_).tekst, sz)
            return
        try:
            client.views_open(trigger_id=body.get("trigger_id"), view=okno_poprawki(sz, rozmowa_, karta_, watek))
        except SlackApiError as e:
            log.warning("okno poprawki: %s", e.response.get("error"))
            _tylko_dla(
                client,
                rozmowa_,
                kto,
                watek,
                "Nie udało się otworzyć okna. Napisz w tym wątku, co poprawić, a szkic odrzuć.",
                sz,
            )

    def _prosba(body: dict, client: WebClient, stan: str) -> None:
        (_, _, kto), (rozmowa_, _, watek) = _kto(body), _gdzie_karta(body)
        id_ = str(((body.get("actions") or [{}])[0]).get("value") or "")
        r = prosby.rozstrzygnij(id_, stan, kto)  # karta i wznowienie: przez odswiez_prosbe i wznow prośby
        if not r.ok:
            _tylko_dla(client, rozmowa_, kto, watek, r.tekst, r.prosba or prosby.prosba(id_))

    @app.action(AKCJA_PROSBA_GOTOWE)
    def prosba_gotowe(ack, body, client):  # noqa: ANN001
        ack()
        _prosba(body, client, prosby.ZROBIONE)

    @app.action(AKCJA_PROSBA_ANULUJ)
    def prosba_anuluj(ack, body, client):  # noqa: ANN001
        ack()
        _prosba(body, client, prosby.ANULOWANE)

    @app.action(AKCJA_PROSBA_TELEFON)
    @app.action(AKCJA_PROSBA_OKNO)
    def prosba_okno(ack):  # noqa: ANN001
        ack()  # okno otwiera link (na tym komputerze); bez potwierdzenia Slack pokazałby ostrzeżenie

    @app.action(AKCJA_PROSBA_WEJDZ)
    def prosba_wejdz(ack, body, client):  # noqa: ANN001
        ack()
        (_, _, kto), (rozmowa_, _, watek) = _kto(body), _gdzie_karta(body)
        r = prosby.sprawdz(_wartosc(body), kto)
        if not r.ok or r.prosba is None or not goscie.wejdzie(r.prosba):
            tekst = prosby.NIE_MA if r.ok else r.tekst
            _tylko_dla(client, rozmowa_, kto, watek, tekst, r.prosba)
            return
        adres = telefon.telefony().wpusc(r.prosba.id)
        _tylko_dla(client, rozmowa_, kto, watek, WEJSCIE_UWAGA, r.prosba, bloki_wejscia(r.prosba, adres))

    @app.action(AKCJA_ZATRZYMAJ)
    def zatrzymaj(ack, body, client):  # noqa: ANN001
        ack()  # najpierw potwierdzenie (Slack czeka 3 s); wiadomość o postępie zmieni się, gdy praca stanie
        from openkamil import kolejka

        id_, (_, _, kto), (rozmowa_, _, watek) = _numer(body), _kto(body), _gdzie_karta(body)
        if id_ is None:
            return
        _tylko_dla(client, rozmowa_, kto, watek, kolejka.kolejka().zatrzymaj_zlecenie(id_, kto).tekst)

    @app.action(AKCJA_DOKONCZ)
    def dokoncz(ack, body, client):  # noqa: ANN001
        ack()
        from openkamil import kolejka

        id_, (_, _, kto), (rozmowa_, karta_, watek) = _numer(body), _kto(body), _gdzie_karta(body)
        if id_ is None:
            return
        r = kolejka.kolejka().dokoncz_zlecenie(id_, kto)
        if r.ok and rozmowa_:  # zlecenie ruszyło: komunikat traci przycisk, żeby nie kliknąć drugi raz
            bez_przycisku(body, client, rozmowa_, karta_, r.tekst)
            return
        _tylko_dla(client, rozmowa_, kto, watek, r.tekst)

    def bez_przycisku(body, client, rozmowa_, karta_, dopisek):  # noqa: ANN001
        tekst = ((body.get("message") or {}).get("text") or "").strip() or dopisek
        try:
            client.chat_update(
                channel=rozmowa_,
                ts=karta_,
                text=tekst,
                blocks=[
                    {"type": "section", "text": {"type": "mrkdwn", "text": tekst[:3000]}},
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"_{dopisek}_"}]},
                ],
            )
        except SlackApiError as e:
            log.warning("komunikat po kliknięciu: %s", e.response.get("error"))

    @app.action(AKCJA_NAPRAW)
    def napraw(ack, body, client):  # noqa: ANN001
        ack()
        from openkamil import naprawy

        (zespol, osoba, kto), (rozmowa_, karta_, watek) = _kto(body), _gdzie_karta(body)
        r = naprawy.napraw(_wartosc(body), kto, prywatnie=(rozmowa_ or "").startswith("D"))
        if r.dziala and rozmowa_:
            m = Miejsce(KANAL, zespol, rozmowa_, watek or "")
            bez_przycisku(body, client, rozmowa_, karta_, slowa_kart.do_osoby(r.tekst, m, osoba))
            return
        _tylko_dla(client, rozmowa_, kto, watek, r.tekst)

    @app.action(AKCJA_PROJEKT)
    def otworz_projekt(ack, body, client):  # noqa: ANN001
        ack()
        from openkamil.projekty import dla_innych

        (zespol, osoba, kto), (rozmowa_, _, watek) = _kto(body), _gdzie_karta(body)
        en = slowa_kart.po_angielsku_tu(Miejsce(KANAL, zespol, rozmowa_, watek or ""), osoba)
        _tylko_dla(client, rozmowa_, kto, watek, dla_innych.klik(_wartosc(body), kto, en))

    @app.action(AKCJA_PANEL)
    def panel(ack, body, client):  # noqa: ANN001
        ack()
        from openkamil import panele_rozmowa

        (_, _, kto), (rozmowa_, _, watek) = _kto(body), _gdzie_karta(body)
        _tylko_dla(client, rozmowa_, kto, watek, panele_rozmowa.otworz(_wartosc(body), kto))

    @app.action(re.compile(f"^{AKCJA_PYTANIE}"))
    def pytanie(ack, body, client):  # noqa: ANN001
        ack()  # najpierw potwierdzenie (Slack czeka 3 s); karta zmienia się przez odswiez_pytania ankiety
        (_, _, kto), (rozmowa_, _, watek) = _kto(body), _gdzie_karta(body)
        if (o := odpowiedz_z_klikniecia(body)) is None:
            return
        r = pytania.odpowiedz(o[0], o[1], o[2], kto)
        if not r.ok:
            _tylko_dla(client, rozmowa_, kto, watek, r.tekst, r.ankieta or pytania.ankieta(o[0]))

    @app.view(OKNO_POPRAW)
    def popraw_wyslane(ack, body, view, client):  # noqa: ANN001
        ack()  # zamyka okno
        try:
            meta = json.loads(view.get("private_metadata") or "{}")
            id_ = int(meta["id"])
        except (ValueError, KeyError, TypeError):
            return
        uwaga = (((view.get("state") or {}).get("values") or {}).get(POLE_UWAGI) or {}).get(POLE_UWAGI) or {}
        uwaga = (uwaga.get("value") or "").strip()
        zespol, osoba, kto = _kto(body)
        rozmowa_, karta_, watek = meta.get("rozmowa") or "", meta.get("karta") or "", meta.get("watek")
        r = szkice.odrzuc(id_, kto, uwaga)
        if not wygrany(r) or r.szkic is None:
            _tylko_dla(client, rozmowa_, kto, watek, r.tekst, r.szkic or szkice.szkic(id_))
            return
        sz = r.szkic
        zmien_karte(client, rozmowa_, karta_, sz, kto, uwaga or None)
        if uwaga:
            m = Miejsce(KANAL, zespol, sz.rozmowa or rozmowa_, sz.watek or watek or karta_)
            czyja = po_zgodzie.do_poprawki(sz, slack_rozmowa.prywatna(m.rozmowa))
            rozmowa.popraw(m, osoba, zgoda.polecenie_poprawki(sz, uwaga), uwaga, **czyja)

    @app.event("app_mention")
    def wzmianka():
        pass  # obsłużone przez zdarzenie `message`

    from openkamil.kanaly import (
        slack_krok,
        slack_oddaj,
        slack_ponow,
        slack_start,
        slack_ustawienia,
        slack_wazny,
        slack_zlec,
    )

    slack_formularz.zarejestruj(app)  # „Wypełnij” pod prośbą o kilka danych
    slack_oddaj.zarejestruj(app, rozmowa)  # „Oddaj Kamilowi” z menu wiadomości
    slack_zlec.zarejestruj(app, rozmowa)  # `/kamil` i skrót „Zleć Kamilowi”
    slack_ustawienia.zarejestruj(app, rozmowa)  # okno `/kamil ustawienia`
    slack_krok.zarejestruj(app, rozmowa)  # następny krok pod odpowiedzią i przyciski kolejki
    slack_ponow.zarejestruj(app, rozmowa)  # „Wyślij plik jeszcze raz”, gdy załącznik nie doszedł
    slack_start.zarejestruj(app, rozmowa)  # trzy zadania na powitanie
    slack_wazny.zarejestruj(app, rozmowa)  # „Przygotuj odpowiedź” i „Pomiń” na karcie ważnego maila

    @app.event("reaction_added")
    def reakcja_dodana(body, event):  # noqa: ANN001
        if (z := zdarzenie_z_reakcji(event, _zespol(body, event), dodana=True)) is not None:
            rozmowa.przyjmij(z)
        slack_oddaj.reakcja(rozmowa, event, _zespol(body, event), dodana=True)

    @app.event("reaction_removed")
    def reakcja_usunieta(body, event):  # noqa: ANN001
        if (z := zdarzenie_z_reakcji(event, _zespol(body, event), dodana=False)) is not None:
            rozmowa.przyjmij(z)
        slack_oddaj.reakcja(rozmowa, event, _zespol(body, event), dodana=False)

    from openkamil.rutyny import slack_rutyn

    slack_rutyn.zarejestruj(app)  # przyciski karty „Twoje rutyny”: Wstrzymaj, Wznów, Usuń
    from openkamil.aplikacje import slack_aplikacji

    slack_aplikacji.zarejestruj(app)  # przyciski karty „Aplikacje Kamila”: Sprawdź, Odłącz
    from openkamil import zakres_przyciski

    zakres_przyciski.zarejestruj_slack(app, rozmowa)  # przyciski zgody na całe zadanie: Zmień, Zatrzymaj
    slack_biurko.zarejestruj(app, rozmowa)  # zakładka główna: gotowe zadania na jedno kliknięcie
    from openkamil.kanaly import slack_zbieranie

    slack_zbieranie.zarejestruj(app, rozmowa)  # odpowiedzi na pytanie zadane kilku osobom
    from openkamil.kanaly import slack_tablica

    slack_tablica.zarejestruj(app)  # żywa tablica: odhaczanie i „Cała lista”
    from openkamil.kanaly import slack_przypomnienia

    slack_przypomnienia.zarejestruj(app)  # zadania z listy, którym zbliża się termin
    from openkamil.kanaly import slack_zadania

    slack_zadania.zarejestruj(app)  # zadania przydzielone osobom
