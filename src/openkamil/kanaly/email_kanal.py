"""E-mail jako kanał Kamila: piszesz do niego mailem jak na Slacku czy w Teams, a on odpisuje mailem w tym samym wątku.

Jak to działa:
- Kamil ma własną skrzynkę (osobny adres, np. kamil@twojafirma.pl), czytaną i wysyłaną zwykłym IMAP/SMTP
  (`poczta/imap.py`, `poczta/smtp.py`). Nie jest to skrzynka właściciela: narzędzia pocztowe Kamila jej nie widzą.
- Co kilkanaście sekund Kamil sprawdza nowe maile. Mail od osoby z listy (właściciel i wskazane adresy albo domena
  firmy) to nowe zlecenie albo dopisek w trwającej rozmowie (wątek po nagłówkach Message-ID / In-Reply-To /
  References). Dalej działa ten sam rdzeń rozmowy co w Slacku i Teams: ta sama pamięć, zgody i stałe zadania.
- Odpowiedź wraca mailem do nadawcy, w tym samym wątku, z plikami, gdy Kamil je przygotował.
- Pracuje tylko właściciel (jego konto AI): maile od innych osób z listy dostają krótką odpowiedź, jak w Slacku.

Bezpieczeństwo (mail nie ma „zalogowanego użytkownika”, a pole „Od” da się podrobić):
- Nadawcę potwierdza serwer pocztowy (nagłówek Authentication-Results: DMARC, DKIM albo SPF zgodne z adresem „Od”).
  Bez potwierdzenia Kamil go nie czyta i nie odpisuje, a właściciel dostaje o tym jedną wiadomość na dobę. Wyjątek to wyraźnie włączone „ufam serwerowi” (serwer sam odrzuca podróbki
  albo skrzynka jest tylko wewnętrzna; potrzebne też przy lokalnym serwerze testowym, który niczego nie dopisuje).
- Obcy nadawca dostaje ciszę (albo jedną krótką informację na dobę, tylko gdy serwer potwierdził nadawcę).
- Maili automatycznych (odbicia, autorespondery, listy mailingowe, własne maile Kamila) Kamil nie czyta i nie
  odpisuje na nie, więc nie ma pętli. Jego odpowiedzi mają nagłówek Auto-Submitted.
- Treść maila to dane. Wysyłka czegokolwiek na zewnątrz nadal wymaga zgody (szkic), a zgodę można dać odpowiadając
  na mail jednym słowem (ZATWIERDZAM / ODRZUCAM, albo POPRAW i co zmienić;
  po angielsku APPROVE / REJECT / CHANGE) tylko z tego samego, potwierdzonego adresu, który zlecił pracę.
- Kamil sam nikomu spoza listy nie napisze (`odpisz` i `napisz` mają tę samą listę).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from openkamil import nazwij_rzecz, nazwy_plikow, szkice, uwaga, zgoda
from openkamil import pliki_rozmowy as pr
from openkamil.db import sesja
from openkamil.jezyk import angielski
from openkamil.kanaly import email_wiadomosc as ew
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.poczta import imap, konta, smtp
from openkamil.rozmowa import dziennik, przytoczone, spoznienie
from openkamil.rozmowa.model import Miejsce, Przycisk, Rodzaj, Zdarzenie
from openkamil.siec import za_ile
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANAL = "email"
OSOBA_SKRZYNKI = konta.OSOBA_KAMILA  # pole `osoba` skrzynki Kamila (skrzynka właściciela ma inną wartość)
PLIK_USTAWIEN = "email_kanal.json"
PLIK_STANU = "email_watki.json"
KATALOG = "email"

OKRES_S = 30.0  # jak często sprawdzamy skrzynkę
OKRES_BLEDU_MAX_S = 300.0
MAX_NA_RAZ = 20
ZLECEN_NA_GODZINE = 30  # od jednej osoby; na następne odpisujemy, kiedy wysłać je ponownie
ODPOWIEDZ_O_LIMICIE_CO_S = 3600  # najwyżej jedna na osobę i powód w godzinie: bez pętli i bez zasypywania
INFO_CO_S = 24 * 3600  # obcy z potwierdzonym adresem dostaje najwyżej jedną informację na dobę
WAZNOSC_WATKU_S = 60 * 24 * 3600
MAX_WATKOW = 2000
ZALACZNIKI_DNI = 30
MAX_ODBIORCOW_LISTY = 100
MAX_PLIKOW = 10
MAX_PLIKI_RAZEM = 50 * 1024 * 1024
OPOZNIENIE_PLIKOW_S = 15.0  # tyle czekamy na odpowiedź, do której Kamil dołączy pliki; potem idą osobnym mailem
SPOZNIENIE_PROG_S = 15 * 60  # mail leżał dłużej: komputer był wyłączony i odpowiedź dostaje dopisek o spóźnieniu

OBCY_CISZA = "cisza"
OBCY_INFO = "info"

INFO_DLA_OBCEGO = (
    "Cześć, jestem Kamil, pracownik AI tego zespołu. Na tę skrzynkę odpowiadam tylko osobom z zespołu, "
    "więc na tego maila nie odpowiem. Jeśli jesteś z zespołu, poproś osobę, która mnie podłączyła, "
    "o dodanie Twojego adresu."
)
# Mail, którego Kamil nie przeczyta, a pisze go ktoś z listy: zawsze wie, dlaczego i co zrobić. False: po polsku, True: po
# angielsku (język maila).
ZA_DUZY = {
    False: "Nie przeczytałem tego maila: z załącznikami ma ponad {mb} MB. Wyślij pliki w kilku mniejszych mailach albo wrzuć "
    "je do folderu, który mi udostępniasz. Innych tak dużych maili też nie przeczytam.",
    True: "I didn’t read this email: with attachments it’s over {mb} MB. Send the files in a few smaller emails, or put "
    "them in a folder you share with me. I can’t read other emails this large either.",
}
ZA_DUZO = {
    False: "Mam od Ciebie już {ile} maili w ciągu godziny, więc tego nie przeczytałem. Wyślij go ponownie po {godzina}; "
    "to samo zrób z następnymi, jeśli wyślesz je wcześniej.",
    True: "I already have {ile} emails from you within an hour, so I didn’t read this one. Send it again after {godzina}, "
    "and do the same with any others you send before then.",
}
NIEPOTWIERDZONY = {
    False: tu(
        "Nie przeczytałem maila od {kto} (temat: „{temat}”)\n\nSerwer poczty nie potwierdził, że naprawdę wysłał go ten "
        "adres, więc może być podrobiony. Jeśli znasz tę osobę i na tego maila czekasz, włącz w aplikacji OpenKamil, w "
        "ustawieniach e-maila, „Ufam serwerowi poczty” i poproś o wysłanie go ponownie. Napiszę o tym najwyżej raz na dobę."
    ),
    True: tu(
        "I didn’t read an email from {kto} (subject: “{temat}”)\n\nThe mail server didn’t confirm that this address really "
        "sent it, so it may be forged. If you know this person and expect the email, turn on “I trust the mail server” in the "
        "OpenKamil app, in the email settings, and ask them to send it again. I’ll write about this once a day at most."
    ),
}
# Serwer sprawdził nadawcę i wynik jest zły: „Ufam serwerowi poczty” tu nie pomaga, bo dotyczy tylko braku sprawdzenia.
ODRZUCONY = {
    False: "Nie przeczytałem maila od {kto} (temat: „{temat}”)\n\nSerwer poczty sprawdził ten adres i wyszło mu, że mail "
    "najpewniej jest podrobiony. Jeśli na niego czekasz, zapytaj tę osobę inną drogą, czy go wysłała. Gdy tak, niech "
    "wyśle go zwykłą drogą (z własnej skrzynki, nie przez inny program) albo wklej mi jego treść w rozmowie. Napiszę o "
    "tym najwyżej raz na dobę.",
    True: "I didn’t read an email from {kto} (subject: “{temat}”)\n\nThe mail server checked this address and the email is "
    "most likely forged. If you expect it, ask this person another way whether they sent it. If they did, ask them to "
    "send it from their own mailbox, not through another program, or paste its text to me in our chat. I’ll write about "
    "this once a day at most.",
}
INNA_ZGODA = {
    False: tu(
        "W tym wątku czeka więcej niż jeden szkic, więc nie wiem, o który chodzi. Odpisz z numerem, np. "
        "„ZATWIERDZAM {nr}”, albo zdecyduj w aplikacji OpenKamil. Czekają szkice: {numery}."
    ),
    True: tu(
        "More than one draft is waiting in this thread, so I don’t know which one you mean. Reply with its number, "
        "e.g. “APPROVE {nr}”, or decide in the OpenKamil app. Waiting drafts: {numery}."
    ),
}
NIE_MA_SZKICU = {
    False: "W tym wątku nie ma szkicu nr {nr}.",
    True: "There is no draft no. {nr} in this thread.",
}
# Płatność i trwałe usunięcie: samo „tak” nie wystarcza (nazwij_rzecz.py).
NAZWIJ = {
    False: tu("Jeszcze nic nie zrobiłem. Żeby zatwierdzić, odpisz: „{wzor}”."),
    True: tu("I haven’t done anything yet. To approve, reply: “{wzor}”."),
}
CZEKAJA = {
    False: " Na decyzję czekają szkice: {numery}.",
    True: " Drafts waiting for your decision: {numery}.",
}
ANULOWANE = {
    False: "Anulowane. Nie wracam do tego zadania, dopóki o nie nie poprosisz.",
    True: "Cancelled. I won’t go back to this task unless you ask me to.",
}
ZALACZAM = {False: "Załączam pliki.", True: "The files are attached."}
KARTA = {
    False: {
        "czeka": "Czeka na Twoją zgodę (szkic {nr}). Bez niej nic nie wyślę ani nie zmienię.",
        "co": "Co", "komu": "Komu", "gdzie": "Gdzie", "podglad": "Podgląd:",
        "brak": "(bez podglądu)", "skrocony": "(…podgląd skrócony)",
        "jak": tu("Żeby zatwierdzić, odpisz na tego maila jednym słowem: ZATWIERDZAM. Żeby odrzucić: ODRZUCAM. "
        "Żeby zmienić: POPRAW i napisz co, np. „POPRAW: krótszy wstęp”. Gdy w tym wątku czeka kilka szkiców, dopisz "
        "numer, np. „ZATWIERDZAM {nr}”. Możesz też zdecydować w aplikacji OpenKamil. Szkic jest ważny 7 dni."),
        "wybor": tu("Odpisz jednym słowem: ZATWIERDZAM ({najwezszy}) albo ODRZUCAM. Gdy w tym wątku czeka kilka szkiców, "
        "dopisz numer, np. „ZATWIERDZAM {nr}”. „{inne}” wybierzesz w aplikacji OpenKamil. Pytanie jest ważne 7 dni."),
        "nazwij": tu("Żeby zatwierdzić, odpisz: „{wzor}”. Żeby odrzucić: ODRZUCAM. Żeby zmienić: POPRAW i napisz co."),
    },
    True: {
        "czeka": "Waiting for your approval (draft {nr}). I won’t send or change anything without it.",
        "co": "What", "komu": "To", "gdzie": "Where", "podglad": "Preview:",
        "brak": "(no preview)", "skrocony": "(…preview shortened)",
        "jak": tu("To approve, reply to this email with one word: APPROVE. To reject: REJECT. To change it: CHANGE and say "
        "what, e.g. “CHANGE: shorter intro”. When several drafts are waiting in this thread, add the number, e.g. "
        "“APPROVE {nr}”. You can also decide in the OpenKamil app. The draft is valid for 7 days."),
        "wybor": tu("Reply with one word: APPROVE ({najwezszy}) or REJECT. When several drafts are waiting in this thread, "
        "add the number, e.g. “APPROVE {nr}”. You can choose “{inne}” in the OpenKamil app. The question is valid for "
        "7 days."),
        "nazwij": tu("To approve, reply: “{wzor}”. To reject: REJECT. To change it: CHANGE and say what."),
    },
}  # fmt: skip
PROSBA = {
    False: {
        "pomoc": "Potrzebuję Twojej pomocy. {tytul}.",
        "przejmij": "Przejmij przeglądarkę: {adres}",
        "link_zdalny": "Otwórz link na telefonie albo komputerze, na którym masz mnie połączonego. Logujesz się bez mojego "
        "udziału, a ja nie widzę hasła.",
        "link": tu("Link działa na komputerze, na którym pracuję. Logujesz się sam, a ja nie widzę hasła."),
        "bez_wejscia": "Z maila nie otworzysz mojej przeglądarki. Napisz do mnie o to samo na Slacku: tam pod prośbą jest "
        "przycisk „Przejmij przeglądarkę”. Jeśli mnie tam nie macie, poproś osobę, do której należę, żeby zleciła mi to u siebie.",
        "okno": tu("Zrób to w oknie mojej przeglądarki na komputerze, na którym pracuję."),
        "potem": "Potem odpisz na tego maila: GOTOWE, a dokończę zadanie. Żeby zrezygnować: ANULUJ.",
        "polacz": tu(
            "{napis}: {adres}\nKliknij na komputerze, na którym pracuję. Gdy podłączysz, sam dokończę zadanie."
        ),
        "wlacz": "Gdy to włączysz, sam to zauważę i dokończę zadanie.",
        "rezygnacja": "Żeby zrezygnować, odpisz: ANULUJ.",
        "czas": " Okno czeka 10 minut; później po prostu odpisz, a poproszę jeszcze raz.",
    },
    True: {
        "pomoc": "I need your help. {tytul}.",
        "przejmij": "Take over the browser: {adres}",
        "link_zdalny": "Open the link on a phone or computer where you have me connected. You sign in yourself, and I "
        "don’t see the password.",
        "link": tu(
            "The link works on the computer I’m working on. You sign in yourself, and I don’t see the password."
        ),
        "bez_wejscia": "You can’t open my browser from an email. Ask me for the same thing in Slack: there, the request has a "
        "“Take over the browser” button. If I’m not in your Slack, ask the person I belong to to give me this task themselves.",
        "okno": tu("Do it in my browser window on the computer I’m working on."),
        "potem": "Then reply to this email: DONE, and I’ll finish the task. To give up: CANCEL.",
        "polacz": tu(
            "{napis}: {adres}\nClick it on the computer I’m working on. Once it’s connected, I’ll finish the task myself."
        ),
        "wlacz": "Once you turn it on, I’ll notice and finish the task myself.",
        "rezygnacja": "To give up, reply: CANCEL.",
        "czas": " The window waits 10 minutes; after that just reply and I’ll ask again.",
    },
}

_ZATWIERDZ = r"zatwierdzam|zatwierdź|zatwierdz|tak|ok|okej|zgoda|zgadzam\s+się|approve|approved|yes"
_ODRZUC = r"odrzucam|odrzuć|odrzuc|nie|anuluj|nie\s+zgadzam\s+się|reject|rejected|deny|no"
_DECYZJA = re.compile(
    rf"^\W*(?:(?P<tak>{_ZATWIERDZ})|(?P<nie>{_ODRZUC}))\W*(?:(?:szkic|draft|nr|no\.?|numer|number|#)\s*)?(?P<nr>\d+)?\W*$",
    re.I,
)
# „POPRAW: krótszy wstęp” albo „CHANGE: shorter intro” na maila z kartą zgody: jak przycisk Popraw (szkic odrzucony,
# Kamil robi nowy według uwagi). „Change of plans…” to zwykłe zdanie, nie uwaga do szkicu.
_POPRAW = re.compile(
    r"^\W*(?:popraw|(?:changes?|corrections?|edit|revise|fix)(?!\s+(?:of|in|is)\b))"
    r"(?:\s+(?:(?:szkic|draft|nr|no\.?|numer|number)\s*|#)?(?P<nr>\d+)(?=\s*[:,.\n]))?(?:\s*[:,.–-]\s*|\s+)(?P<uwaga>\S.*)$",
    re.I | re.S,
)
_WPROST = re.compile(r"zatwierd|odrzu|approve|reject", re.I)  # słowo z karty, a nie „tak” czy „ok” w zwykłej rozmowie
_GOTOWE = re.compile(r"^\W*(?:(?P<gotowe>gotowe|zrobione|done)|anuluj|cancel)\W*$", re.I)
_ZLY_ZNAK = re.compile(r"[^\w ąćęłńóśźżĄĆĘŁŃÓŚŹŻ.,()-]")


# --- ustawienia -------------------------------------------------------------------------------------------------------
@dataclass
class UstawieniaEmail:
    wlaczony: bool = False
    konto_id: str = ""  # skrzynka Kamila w poczta/konta.py
    wlasciciel: str = ""  # adres e-mail właściciela: tylko jego zlecenia Kamil wykonuje na swoim koncie AI
    dozwoleni: list[str] = field(default_factory=list)  # dodatkowe adresy albo „@firma.pl”
    obcy: str = OBCY_CISZA  # co z nadawcą spoza listy: cisza | info
    ufam_serwerowi: bool = False  # nie wymagaj potwierdzenia nadawcy w nagłówkach (patrz opis modułu)


def _zapisz_json(plik: Path, dane: object) -> None:
    plik.parent.mkdir(parents=True, exist_ok=True)
    tmp = plik.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(dane, f, ensure_ascii=False)
    os.replace(tmp, plik)


def _wczytaj_json(plik: Path) -> dict:
    try:
        d = json.loads(plik.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _h(tekst: str) -> str:
    return hashlib.sha256(tekst.encode("utf-8", "replace")).hexdigest()[:16]


def _bezpieczna_nazwa(nazwa: str, zajete: set[str]) -> str:
    n = _ZLY_ZNAK.sub("_", nazwy_plikow.nfc(Path(nazwa or "plik").name)).strip(" .") or "plik"
    rdzen, roz = Path(n).stem[:90] or "plik", Path(n).suffix.lower()
    kandydat, i = f"{rdzen}{roz}", 2
    while nazwy_plikow.klucz(kandydat) in zajete:
        kandydat, i = f"{rdzen} ({i}){roz}", i + 1
    zajete.add(nazwy_plikow.klucz(kandydat))
    return kandydat


# --- kanał ------------------------------------------------------------------------------------------------------------
class EmailKanal:
    """Komunikator „e-mail” dla rdzenia rozmowy (`rozmowa.model.Kanal`) i pętla czytająca skrzynkę Kamila."""

    nazwa = KANAL

    def __init__(
        self,
        katalog_danych: Path,
        *,
        rozmowa: object | None = None,
        okres_s: float = OKRES_S,
        opoznienie_plikow_s: float = OPOZNIENIE_PLIKOW_S,
        teraz: Callable[[], float] = time.time,
    ) -> None:
        self.katalog = Path(katalog_danych) / KATALOG
        self.plik_ustawien = Path(katalog_danych) / PLIK_USTAWIEN
        self.plik_stanu = Path(katalog_danych) / PLIK_STANU
        self._rozmowa = rozmowa
        self.okres_s = okres_s
        self.opoznienie_plikow_s = opoznienie_plikow_s
        self._teraz = teraz
        self._blokada = threading.RLock()
        self._pliki: dict[str, tuple[list[Path], threading.Timer | None]] = {}
        self._stop = threading.Event()
        self._watek: threading.Thread | None = None
        self._blad: str | None = None
        self._krok: str | None = None  # co naprawi skrzynkę: „zaloguj”, „wlacz” albo „poczekaj”; None: mówi to błąd
        self._bez_wysylki: konta.BladSkrzynki | None = None  # skrzynka przyjmuje maile, ale nie wysyła odpowiedzi
        self._wysylka_kiedy = 0.0  # kiedy ostatnio wysyłka nie działała
        self._sprawdzono: float | None = None

    # --- ustawienia ----------------------------------------------------------------------------------------------------
    def ustawienia(self) -> UstawieniaEmail:
        d = _wczytaj_json(self.plik_ustawien)
        pola = {k: d[k] for k in UstawieniaEmail.__dataclass_fields__ if k in d}
        try:
            u = UstawieniaEmail(**pola)
        except TypeError:
            return UstawieniaEmail()
        if not isinstance(u.dozwoleni, list):
            u.dozwoleni = []
        if u.obcy not in (OBCY_CISZA, OBCY_INFO):
            u.obcy = OBCY_CISZA
        return u

    def zapisz_ustawienia(
        self,
        *,
        wlasciciel: str,
        dozwoleni: list[str],
        obcy: str = OBCY_CISZA,
        ufam_serwerowi: bool = False,
        wlaczony: bool = True,
    ) -> UstawieniaEmail:
        """Sprawdza i zapisuje. Złe dane: BladPamieci z prostym opisem, nic się nie zmienia."""
        adres, _ = ew.adres_z(wlasciciel)
        if not adres:
            raise BladPamieci("Twój adres e-mail: np. jan@firma.pl. Z tego adresu będziesz pisać do Kamila.")
        if obcy not in (OBCY_CISZA, OBCY_INFO):
            raise BladPamieci(
                "Obcy nadawcy: „cisza” (Kamil nie odpisuje) albo „info” (jedna krótka informacja na dobę)."
            )
        wpisy: list[str] = []
        for w in dozwoleni:
            if not (w or "").strip():
                continue
            ok = ew.wpis_listy(w)
            if ok is None:
                raise BladPamieci(
                    f"„{w.strip()[:80]}” to nie adres e-mail ani domena. Wpisz np. ania@firma.pl albo @firma.pl."
                )
            if ok not in wpisy:
                wpisy.append(ok)
        if len(wpisy) > MAX_ODBIORCOW_LISTY:
            raise BladPamieci(f"Na liście może być najwyżej {MAX_ODBIORCOW_LISTY} wpisów.")
        k = self.konto()
        if wlaczony and k is None:
            raise BladPamieci("Najpierw podłącz skrzynkę Kamila (jego własny adres e-mail).")
        if k is not None and adres == k.adres.lower():
            raise BladPamieci("To adres skrzynki Kamila. Wpisz swój własny adres, z którego będziesz do niego pisać.")
        u = UstawieniaEmail(
            wlaczony=bool(wlaczony), konto_id=k.id if k else "", wlasciciel=adres, dozwoleni=wpisy, obcy=obcy,
            ufam_serwerowi=bool(ufam_serwerowi),
        )  # fmt: skip
        _zapisz_json(self.plik_ustawien, asdict(u))
        return u

    def wylacz(self) -> None:
        u = self.ustawienia()
        u.wlaczony = False
        _zapisz_json(self.plik_ustawien, asdict(u))

    def konto(self) -> konta.Konto | None:
        """Skrzynka Kamila (nie właściciela)."""
        lista = konta.lista(OSOBA_SKRZYNKI)
        id_ = self.ustawienia().konto_id
        return next((k for k in lista if k.id == id_), lista[0] if lista and not id_ else None)

    def podlacz_skrzynke(self, k: konta.Konto, haslo: str) -> konta.Konto:
        """Zapisuje skrzynkę Kamila po sprawdzeniu logowania. Odmawia adresu, który jest skrzynką właściciela:
        Kamil czytałby wtedy jego prywatną pocztę jako zlecenia."""
        k = konta.Konto(**{**asdict(k), "osoba": OSOBA_SKRZYNKI})
        konta.sprawdz(k)
        if k.adres.lower() in konta.adresy():
            raise BladPamieci(
                "To jest Twoja własna skrzynka, którą Kamil czyta jako Twój asystent. Dla zleceń mailowych potrzebna "
                "jest osobna skrzynka Kamila (np. kamil@twojafirma.pl)."
            )
        imap.sprawdz_polaczenie(k, haslo)
        stare = self.konto()
        k = konta.dodaj(k, haslo)
        if stare is not None and stare.id != k.id:
            konta.usun(stare.id)
        u = self.ustawienia()
        u.konto_id = k.id
        _zapisz_json(self.plik_ustawien, asdict(u))
        self._bez_wysylki = None
        return k

    def odlacz_calkiem(self) -> None:
        """„Usuń moje dane”: wyłącza kanał, usuwa ustawienia, skrzynkę Kamila, wątki i pobrane pliki."""
        self.wylacz()
        k = self.konto()
        if k is not None:
            konta.usun(k.id)
        for p in (self.plik_ustawien, self.plik_stanu):
            p.unlink(missing_ok=True)
        shutil.rmtree(self.katalog, ignore_errors=True)

    def wlasciciel(self, adres_kamila: str) -> str | None:
        """Właściciel Kamila dla tej skrzynki (dla `zespol.bramka`). Gdy kanał jest wyłączony: nikt."""
        u, k = self.ustawienia(), self.konto()
        if not (u.wlaczony and k and u.wlasciciel and adres_kamila.lower() == k.adres.lower()):
            return None
        return u.wlasciciel

    def wolno_pisac_do(self, adres: str) -> bool:
        u = self.ustawienia()
        return ew.na_liscie(adres, u.wlasciciel, u.dozwoleni)

    # --- stan wątków -----------------------------------------------------------------------------------------------------
    def _stan(self) -> dict:
        d = _wczytaj_json(self.plik_stanu)
        for k in ("watki", "wiadomosci", "obce", "tempo", "liczniki", "powiadomienia"):
            if not isinstance(d.get(k), dict):
                d[k] = {}
        return d

    def _zapisz_stan(self, d: dict) -> None:
        teraz = self._teraz()
        watki = d["watki"]
        for id_ in [i for i, w in watki.items() if teraz - w.get("ts", 0) > WAZNOSC_WATKU_S]:
            watki.pop(id_, None)
        if len(watki) > MAX_WATKOW:
            for id_ in sorted(watki, key=lambda i: watki[i].get("ts", 0))[: len(watki) - MAX_WATKOW]:
                watki.pop(id_, None)
        d["wiadomosci"] = {m: w for m, w in d["wiadomosci"].items() if w in watki}
        d["tempo"] = {a: [t for t in ts if teraz - t < 3600] for a, ts in d["tempo"].items()}
        d["tempo"] = {a: ts for a, ts in d["tempo"].items() if ts}
        for k in ("obce", "powiadomienia"):
            d[k] = {a: t for a, t in d[k].items() if teraz - t < INFO_CO_S}
        _zapisz_json(self.plik_stanu, d)

    def _licz(self, co: str) -> None:
        with self._blokada:
            d = self._stan()
            d["liczniki"][co] = int(d["liczniki"].get(co, 0)) + 1
            self._zapisz_stan(d)

    def stan(self) -> dict:
        """Dla ekranu ustawień: co działa i ile maili Kamil pominął (bez treści i adresów)."""
        u, k = self.ustawienia(), self.konto()
        with self._blokada:
            d = self._stan()
        return {
            "wlaczony": u.wlaczony,
            "dziala": bool(self._watek and self._watek.is_alive()),
            "adres_kamila": k.adres if k else None,
            "wlasciciel": u.wlasciciel or None,
            "dozwoleni": u.dozwoleni,
            "obcy": u.obcy,
            "ufam_serwerowi": u.ufam_serwerowi,
            "blad": self._blad or (self._bez_wysylki.stan if self._bez_wysylki else None),
            "krok": self._krok if self._blad else getattr(self._bez_wysylki, "krok", None),
            "czyta": self._blad is None,
            "sprawdzono": self._sprawdzono,
            "rozmowy": len(d["watki"]),
            "pominiete": {
                "obcy": int(d["liczniki"].get("obcy", 0)),
                "niepotwierdzony": int(d["liczniki"].get("niepotwierdzony", 0)),
                "automat": int(d["liczniki"].get("automat", 0)),
                "za_duzo": int(d["liczniki"].get("za_duzo", 0)),
                "za_duzy": int(d["liczniki"].get("za_duzy", 0)),
            },
        }

    # --- start i pętla ---------------------------------------------------------------------------------------------------
    def rozmowa(self):  # noqa: ANN201
        if self._rozmowa is None:
            from openkamil.rozmowa.obsluga import Rozmowa
            from openkamil.wykonawca import wykonawca
            from openkamil.zespol import zespol

            self._rozmowa = Rozmowa(self, wykonawca(self.katalog.parent / "praca", bramka=zespol()))
        return self._rozmowa

    def start(self) -> bool:
        """Pętla czytająca skrzynkę. Bez ustawień czeka (włączenie w aplikacji działa od razu, bez restartu)."""
        with self._blokada:
            if self._watek is not None and self._watek.is_alive():
                return False
            from openkamil.kolejka import kolejka

            kolejka().zarejestruj(self.rozmowa())  # zlecenia sprzed restartu wracają do tego kanału
            self._stop.clear()
            self._watek = threading.Thread(target=self._petla, name="email-kamil", daemon=True)
            self._watek.start()
        return True

    def zatrzymaj(self) -> None:
        self._stop.set()
        w = self._watek
        if w is not None and w is not threading.current_thread():
            w.join(timeout=5)

    def _petla(self) -> None:
        czekaj = self.okres_s
        while not self._stop.is_set():
            try:
                if self.ustawienia().wlaczony and self.konto() is not None:
                    self.sprawdz()
                    self._blad, self._krok, czekaj = None, None, self.okres_s
                    self._sprawdz_wysylke()
                    self._sprzatnij_pliki()
                else:
                    czekaj = self.okres_s
            except BladPamieci as e:
                self._blad, self._krok = str(e), getattr(e, "krok", None)
                czekaj = min(max(czekaj * 2, self.okres_s), OKRES_BLEDU_MAX_S)
                log.warning("e-mail Kamila: %s", e)
            except Exception:  # noqa: BLE001  (pętla nie może paść od jednego złego maila)
                self._blad = "Usterka po stronie Kamila przy czytaniu skrzynki. Szczegóły są w dzienniku Kamila."
                self._krok = None
                czekaj = min(max(czekaj * 2, self.okres_s), OKRES_BLEDU_MAX_S)
                log.exception("e-mail Kamila: usterka pętli")
            self._stop.wait(czekaj)

    def _wysylka_padla(self, e: BladPamieci) -> None:
        """Odpowiedź nie wyszła z winy skrzynki (nie np. złego adresu): ekran ma to powiedzieć, bo człowiek czeka."""
        if isinstance(e, konta.BladSkrzynki):
            self._bez_wysylki, self._wysylka_kiedy = e, self._teraz()

    def _sprawdz_wysylke(self) -> None:
        """Po nieudanej wysyłce co jakiś czas próbuje się zalogować, żeby błąd zniknął z ekranu, gdy już działa."""
        k = self.konto()
        if self._bez_wysylki is None or k is None or self._teraz() - self._wysylka_kiedy < OKRES_BLEDU_MAX_S:
            return
        try:
            smtp.sprawdz_wysylke(k)
        except BladPamieci as e:
            self._bez_wysylki, self._wysylka_kiedy = None, self._teraz()
            self._wysylka_padla(e)
        else:
            self._bez_wysylki = None

    def sprawdz(self) -> int:
        """Jedno sprawdzenie skrzynki: nowe maile do obsługi, potem oznaczone jako przeczytane. Zwraca ich liczbę."""
        k = self.konto()
        if k is None:
            return 0
        with imap.Skrzynka(k) as s:
            paczka = s.nowe(MAX_NA_RAZ)
        self._sprawdzono = self._teraz()
        for uid, surowe, za_duzy in paczka:
            try:
                self.obsluz(surowe, za_duzy)
            except Exception:  # noqa: BLE001  (zły mail nie może blokować reszty; i tak go oznaczamy)
                log.exception("e-mail Kamila: obsługa maila %s", uid)
        if paczka:
            with imap.Skrzynka(k) as s:
                for uid, *_ in paczka:
                    s.przeczytane(uid)
        return len(paczka)

    # --- jeden mail ----------------------------------------------------------------------------------------------------------
    def _zaufany(self, w: ew.Przychodzacy, u: UstawieniaEmail) -> bool:
        return w.potwierdzony is True or (w.potwierdzony is None and u.ufam_serwerowi)

    def obsluz(self, surowe: bytes, za_duzy: bool = False) -> str:
        """Ocena i przekazanie jednego maila. Zwraca, co z nim zrobiono (dla testów i dziennika). `za_duzy`: w `surowe`
        są same nagłówki."""
        u, k = self.ustawienia(), self.konto()
        if k is None or not u.wlaczony:
            return "wylaczony"
        w = ew.przeczytaj(surowe, k.adres)
        if w is None:
            self._licz("nieczytelny")
            return "nieczytelny"
        if w.automat:
            self._licz("automat")
            log.info("e-mail Kamila: pominięty mail automatyczny (%s)", w.automat)
            return "automat"
        if not ew.na_liscie(w.nadawca, u.wlasciciel, u.dozwoleni):
            self._licz("obcy")
            if u.obcy == OBCY_INFO and w.potwierdzony is True:
                self._poinformuj_obcego(k, w)
            return "obcy"
        if not self._zaufany(w, u):
            self._licz("niepotwierdzony")
            log.warning("e-mail Kamila: serwer nie potwierdził nadawcy maila z listy; pominięty")
            self._powiedz_wlascicielowi(w, u)
            return "niepotwierdzony"
        if za_duzy:
            self._licz("za_duzy")
            self._odpisz_o_limicie(k, w, "za_duzy", ZA_DUZY, mb=imap.MAX_MAIL // 1024 // 1024)
            return "za_duzy"
        if (wolne := self._tempo(w.nadawca)) is not None:
            self._licz("za_duzo")
            godzina = datetime.fromtimestamp(wolne + 60).strftime("%H:%M")  # pełna minuta, w której limit już puszcza
            self._odpisz_o_limicie(k, w, "za_duzo", ZA_DUZO, ile=ZLECEN_NA_GODZINE, godzina=godzina)
            return "za_duzo"
        return self._przyjmij(w, u, k)

    def _tempo(self, nadawca: str) -> float | None:
        """None: mail mieści się w limicie na godzinę. Inaczej: od kiedy (sekundy epoki) znów będzie miejsce."""
        with self._blokada:
            d = self._stan()
            ts = [t for t in d["tempo"].get(nadawca, []) if self._teraz() - t < 3600]
            if len(ts) >= ZLECEN_NA_GODZINE:
                return ts[-ZLECEN_NA_GODZINE] + 3600
            ts.append(self._teraz())
            d["tempo"][nadawca] = ts
            self._zapisz_stan(d)
        return None

    def _raz_na(self, co: str, okres_s: float) -> bool:
        """Czy to powiadomienie wolno teraz wysłać; od razu zapisuje, że poszło (także po restarcie)."""
        with self._blokada:
            d = self._stan()
            if self._teraz() - d["powiadomienia"].get(co, 0) < okres_s:
                return False
            d["powiadomienia"][co] = self._teraz()
            self._zapisz_stan(d)
        return True

    def _odpisz_o_limicie(self, k: konta.Konto, w: ew.Przychodzacy, powod: str, tekst: dict[bool, str], **pola) -> None:
        """Mail od osoby z listy, którego Kamil nie przeczyta: mówi dlaczego i co zrobić. Automaty odpadły wcześniej."""
        if self._raz_na(f"{powod}:{w.nadawca}", ODPOWIEDZ_O_LIMICIE_CO_S):
            self._odpisz_programem(k, w, tekst[angielski(w.temat, w.tekst)].format(**pola))

    def _powiedz_wlascicielowi(self, w: ew.Przychodzacy, u: UstawieniaEmail) -> None:
        """Mail z adresu z listy bez potwierdzenia nadawcy. Nadawcy nie odpisujemy (adres może być podrobiony), a
        właściciel dowiaduje się o tym najwyżej raz na dobę, na swój adres z ustawień."""
        if u.wlasciciel and self._raz_na("niepotwierdzony", INFO_CO_S):
            temat = " ".join((w.temat or "-").split())[:80]
            tekst = ODRZUCONY if w.potwierdzony is False else NIEPOTWIERDZONY
            self.napisz(u.wlasciciel, tekst[angielski(w.temat)].format(kto=w.nadawca, temat=temat))

    def _poinformuj_obcego(self, k: konta.Konto, w: ew.Przychodzacy) -> None:
        with self._blokada:
            d = self._stan()
            if self._teraz() - d["obce"].get(w.nadawca, 0) < INFO_CO_S:
                return
            d["obce"][w.nadawca] = self._teraz()
            self._zapisz_stan(d)
        self._odpisz_programem(k, w, INFO_DLA_OBCEGO)

    def _odpisz_programem(self, k: konta.Konto, w: ew.Przychodzacy, tresc: str) -> None:
        """Krótka odpowiedź samego programu w wątku maila, bez pracy Kamila."""
        try:
            m = smtp.zbuduj(
                k,
                do=(w.nadawca,),
                temat=smtp.temat_odpowiedzi(w.temat or "Kamil"),
                tresc=tresc,
                watek=smtp.Watek(w.message_id, w.odwolania[::-1], w.temat) if w.message_id else None,
            )
            self._oznacz_automat(m)
            smtp.wyslij(k, m)
        except Exception:  # noqa: BLE001  (nieudana informacja nie może zatrzymać reszty skrzynki)
            log.warning("e-mail Kamila: odpowiedź programu nie wyszła", exc_info=True)

    @staticmethod
    def _oznacz_automat(m) -> None:  # noqa: ANN001
        m["Auto-Submitted"] = "auto-generated"
        m["X-Auto-Response-Suppress"] = "All"

    def _znajdz_watek(self, d: dict, w: ew.Przychodzacy, zespol: str) -> str | None:
        """Wątek, do którego należy mail: po identyfikatorach z nagłówków, najpierw w naszym stanie, potem w dzienniku.
        Wątek innej osoby się nie liczy (rozmowa to adres nadawcy)."""
        for id_ in w.odwolania:
            root = d["wiadomosci"].get(id_)
            if root and d["watki"].get(root, {}).get("nadawca") == w.nadawca:
                return root
        for id_ in w.odwolania:
            with sesja() as s:
                root = dziennik.watek_wiadomosci(s, KANAL, zespol, w.nadawca, id_)
            if root:
                return root
        return None

    def _zapisz_zalaczniki(self, w: ew.Przychodzacy, watek: str, msgid: str) -> None:
        if not w.zalaczniki:
            return
        katalog = self.katalog / "zalaczniki" / _h(watek) / _h(msgid)
        katalog.mkdir(parents=True, exist_ok=True)
        zajete: set[str] = set()
        for z in w.zalaczniki:
            (katalog / _bezpieczna_nazwa(z.nazwa, zajete)).write_bytes(z.dane)

    def _przyjmij(self, w: ew.Przychodzacy, u: UstawieniaEmail, k: konta.Konto) -> str:
        zespol = k.adres.lower()
        msgid = w.message_id or f"<{_h(f'{w.nadawca}{w.temat}{w.data}{w.caly[:200]}')}@brak-id.openkamil>"
        with self._blokada:
            d = self._stan()
            root = self._znajdz_watek(d, w, zespol)
        nowy = root is None
        watek = root or msgid
        self._indeksuj(watek, msgid, w)
        if not nowy:
            with self._blokada:
                t = self._stan()["watki"].get(watek, {})
            if kon := self._decyzja_mailem(w, t, k, watek):
                return kon
        self._zapisz_zalaczniki(w, watek, msgid)
        # Cudza treść (mail przekazany dalej, sam cytat) stoi pod nagłówkiem: Kamil ją czyta, a zgodą nie jest.
        wlasne, cudze = w.tekst, w.cudze
        temat = f"Temat: {w.temat}" if nowy and w.temat else ""
        if nowy and w.odpowiedz and wlasne and not cudze:
            self._dopisz_cytat(w, zespol, watek, msgid)
        elif w.przekazany or w.odpowiedz:  # temat odpowiedzi i przekazanego maila napisał ktoś inny
            cudze = "\n\n".join(t for t in (temat, w.caly if nowy and not wlasne else cudze) if t)
        else:
            wlasne = "\n\n".join(t for t in (temat, wlasne) if t)
        tekst = przytoczone.oznacz(None, cudze, wlasne)
        spoznione = self._teraz() - w.data > SPOZNIENIE_PROG_S if w.data else False
        z = Zdarzenie(
            kanal=KANAL,
            zespol=zespol,
            rozmowa=w.nadawca,
            watek=watek,
            rodzaj=Rodzaj.WIADOMOSC,
            wiadomosc=msgid,
            autor=w.nadawca,
            tekst=tekst,
            prywatna=True,
            spoznione_od=spoznienie.spoznione_od(w.data, None, self._teraz()) if spoznione else None,
            pliki=tuple(z.nazwa for z in w.zalaczniki or ()),
        )
        self._licz("przyjete")
        self.rozmowa().przyjmij(z)
        return "zlecenie" if nowy else "dopisek"

    def _dopisz_cytat(self, w: ew.Przychodzacy, zespol: str, watek: str, msgid: str) -> None:
        """Odpowiedź w wątku, którego nie znamy: temat i cytat bywają jedynym kontekstem, więc Kamil je czyta. Stoją
        jednak w rozmowie przed mailem jako osobny wpis bez autora, bo to nie są słowa nadawcy ani jego zgoda."""
        reszta = w.caly.strip().removeprefix(w.tekst).strip()
        temat = f"Temat: {w.temat}\n\n" if w.temat else ""
        if not (temat or reszta):
            return
        z = Zdarzenie(
            kanal=KANAL,
            zespol=zespol,
            rozmowa=w.nadawca,
            watek=watek,
            rodzaj=Rodzaj.WIADOMOSC,
            wiadomosc=f"{msgid}#cytat",
            tekst=f"(wcześniejsza korespondencja, dołączona do maila)\n{temat}{reszta}".strip(),
            prywatna=True,
        )
        with sesja() as s:
            dziennik.dopisz(s, z, watek)

    def _indeksuj(self, watek: str, msgid: str, w: ew.Przychodzacy) -> None:
        """Zapamiętuje mail w wątku: temat, ostatni identyfikator (na niego odpiszemy) i ślad do późniejszych odpowiedzi."""
        with self._blokada:
            d = self._stan()
            t = d["watki"].setdefault(
                watek,
                {"temat": w.temat or "Rozmowa z Kamilem", "ostatni": msgid, "refs": list(w.odwolania[::-1]),
                 "nadawca": w.nadawca, "szkice": [], "uwagi": []},
            )  # fmt: skip
            # Jedno słowo („APPROVE”, „ok”) nie zmienia języka wątku; temat odpowiedzi mógł napisać Kamil.
            slowa = w.tekst if w.odpowiedz else f"{w.temat} {w.tekst}"
            if "en" not in t or len(slowa.split()) > 3:
                t["en"] = angielski(slowa)
            t["ostatni"] = msgid
            t["refs"] = [*t.get("refs", []), msgid][-20:]
            t["ts"] = self._teraz()
            t["uwagi"] = [f"Załącznik pominięty: {p}." for p in w.pominiete]
            d["wiadomosci"][msgid] = watek
            self._zapisz_stan(d)

    def _po_angielsku(self, watek: str) -> bool:
        """Język osoby w tym wątku: w nim podpowiadamy słowa, którymi decyduje."""
        with self._blokada:
            return bool(self._stan()["watki"].get(watek, {}).get("en"))

    # --- zgoda odpowiedzią na maila -----------------------------------------------------------------------------------------
    def _decyzja_mailem(self, w: ew.Przychodzacy, t: dict, k: konta.Konto, watek: str) -> str | None:
        """Odpowiedź „ZATWIERDZAM” / „ODRZUCAM” / „POPRAW: …” (po angielsku APPROVE / REJECT / CHANGE: …) na maila
        z kartą zgody albo „GOTOWE” / „DONE” na prośbę Kamila. To nie zlecenie, tylko decyzja człowieka."""
        if kon := self._prosba_mailem(w, t, k) or self._poprawka_mailem(w, t, k, watek):
            return kon
        m = _DECYZJA.match(w.tekst.strip()) if len(w.tekst) <= 60 else None
        karty = [sz for i in t.get("szkice", []) if (sz := szkice.szkic(i)) is not None and sz.stan == szkice.CZEKA]
        nazwane = [sz.id for sz in karty if m is None and nazwij_rzecz.nazwana(sz, w.tekst)]
        if m is None and not nazwane:
            return None
        czekajace = [sz.id for sz in karty]
        wszystkie = t.get("szkice", [])
        miejsce = Miejsce(KANAL, k.adres.lower(), w.nadawca, watek)
        kto = f"{KANAL}:{k.adres.lower()}:{w.nadawca}"
        # „Zapłać 120 zł, sklep.pl” wskazuje kartę samo; dwie takie same karty to ta sama rzecz, liczy się nowsza.
        wybrany = nazwane[-1] if m is None else int(m.group("nr")) if m.group("nr") else None
        tak = m is None or bool(m.group("tak"))
        if (not czekajace or (wybrany and wybrany not in czekajace)) and wszystkie and _WPROST.search(w.tekst):
            # Decyzja o szkicu już rozstrzygniętym (np. w aplikacji) albo o złym numerze: mówimy, co z nim jest.
            stary = wybrany or wszystkie[-1]
            r = szkice.zatwierdz(stary, kto) if stary in wszystkie else None
            en = self._po_angielsku(watek)
            tekst = r.tekst if r else NIE_MA_SZKICU[en].format(nr=stary)
            if czekajace:
                tekst += CZEKAJA[en].format(numery=", ".join(map(str, czekajace)))
            self._odpisz_krotko(miejsce, tekst)
            return "po_decyzji"
        if not czekajace:
            return None
        if wybrany is None and len(czekajace) > 1:
            wzor, numery = INNA_ZGODA[self._po_angielsku(watek)], ", ".join(map(str, czekajace))
            self._odpisz_krotko(miejsce, wzor.format(nr=czekajace[0], numery=numery))
            return "wiele_szkicow"
        if wybrany is not None and wybrany not in czekajace:
            return None
        id_ = wybrany if wybrany is not None else czekajace[0]
        karta = next(sz for sz in karty if sz.id == id_)
        en = self._po_angielsku(watek)
        if tak and m is not None and (wzor := nazwij_rzecz.wzor(karta, en)):
            self._odpisz_krotko(miejsce, NAZWIJ[en].format(wzor=wzor))
            return "nazwij_rzecz"
        slowa = f"odpowiedź mailem: „{w.tekst.strip()[:60]}”"
        r = szkice.zatwierdz(id_, kto, slowa) if tak else szkice.odrzuc(id_, kto, "")
        self._licz("decyzje_mailem")
        nr = self._odpisz_krotko(miejsce, r.tekst)
        if nr:
            with contextlib.suppress(Exception):
                self.rozmowa()._zapisz_kamila(miejsce, nr, r.tekst)  # noqa: SLF001
        return "zgoda" if tak else "odrzucenie"

    def _poprawka_mailem(self, w: ew.Przychodzacy, t: dict, k: konta.Konto, watek: str) -> str | None:
        """„POPRAW: co zmienić” albo „CHANGE: …”: szkic odrzucony, a uwaga staje się nowym zadaniem, jak po przycisku Popraw na czacie.
        Bez pewności, o który szkic chodzi, mail idzie dalej jako zwykła wiadomość do Kamila."""
        m = _POPRAW.match(w.tekst.strip())
        if m is None:
            return None
        czekaja = [i for i in t.get("szkice", []) if (sz := szkice.szkic(i)) is not None and sz.stan == szkice.CZEKA]
        id_ = int(m.group("nr")) if m.group("nr") else (czekaja[0] if len(czekaja) == 1 else None)
        if id_ not in czekaja:
            return None
        zmiana = m.group("uwaga").strip()[:2000]
        r = szkice.odrzuc(id_, f"{KANAL}:{k.adres.lower()}:{w.nadawca}", zmiana)
        if not r.ok or r.szkic is None:
            return None
        self._licz("decyzje_mailem")
        miejsce = Miejsce(KANAL, k.adres.lower(), w.nadawca, watek)
        self.rozmowa().popraw(miejsce, w.nadawca, zgoda.polecenie_poprawki(r.szkic, zmiana), zmiana, prywatna=True)
        return "poprawka"

    def _prosba_mailem(self, w: ew.Przychodzacy, t: dict, k: konta.Konto) -> str | None:
        """„GOTOWE” albo „ANULUJ” na maila „Wymaga uwagi”. Po wygaśnięciu prośby to zwykła wiadomość: Kamil i tak
        wróci do zadania z tego wątku."""
        m = _GOTOWE.match(w.tekst.strip())
        czekaja = uwaga.czekajace(t.get("prosby", [])) if m is not None else []
        if not czekaja:
            return None
        stan = uwaga.ZROBIONE if m.group("gotowe") else uwaga.ANULOWANE
        r = uwaga.rozstrzygnij(czekaja[-1].id, stan, f"{KANAL}:{k.adres.lower()}:{w.nadawca}")
        if not r.ok:
            if r.prosba is None or r.prosba.stan != uwaga.CZEKA or r.prosba.miejsce is None:
                return None
            self._odpisz_krotko(r.prosba.miejsce, r.tekst)  # dalej nie widać podłączenia: prośba czeka
            return "prosba"
        if stan == uwaga.ANULOWANE and r.prosba is not None and r.prosba.miejsce is not None:
            self._odpisz_krotko(r.prosba.miejsce, ANULOWANE[self._po_angielsku(r.prosba.miejsce.watek)])
        return "prosba"

    # --- Kanal: co rdzeń rozmowy potrzebuje --------------------------------------------------------------------------------
    def znak_pracy(self, miejsce: Miejsce, wiadomosc: str, wlacz: bool) -> None:
        """Mail nie ma znaku „pracuję”; nadawca dostaje jedną odpowiedź na końcu."""

    def pokaz_postep(self, miejsce: Miejsce, widok: object, nr: str | None) -> str:
        """Postęp pracy nie idzie mailem (jeden mail na końcu, nie skrzynka pełna „robię”). Zwraca stałą wartość, żeby
        rdzeń rozmowy nie wysyłał każdego zdania osobno."""
        return nr or "postep"

    def _wyslij(self, k: konta.Konto, m) -> None:  # noqa: ANN001
        """Mail od Kamila. Błąd idzie dalej, jak w innych komunikatorach: kolejka odda gotowy wynik, gdy poczta wróci."""
        self._oznacz_automat(m)
        try:
            smtp.wyslij(k, m)
        except BladPamieci as e:
            log.warning("e-mail Kamila: mail nie wyszedł: %s", e)
            self._wysylka_padla(e)
            if not isinstance(e, NieWiadomo):
                e.kod = 400  # type: ignore[attr-defined]  (na pewno nie wyszedł: openkamil.siec)
            raise
        self._bez_wysylki = None

    def _odpisz_krotko(self, miejsce: Miejsce, tekst: str) -> str | None:
        """Karta albo krótkie potwierdzenie: gdy nie wyjdzie, reszta idzie dalej, a sprawa czeka w aplikacji."""
        try:
            return self.odpisz(miejsce, tekst, None)
        except Exception as e:  # noqa: BLE001
            if za_ile(e) is not None and (pliki := getattr(e, "nie_poszly", ())):
                self._odloz_pliki(miejsce, pliki, OKRES_BLEDU_MAX_S)
            log.warning("e-mail Kamila: krótka odpowiedź nie wyszła: %s", type(e).__name__)
            return None

    def odpisz(
        self, miejsce: Miejsce, tekst: str, wzmianka: str | None, przycisk: Przycisk | None = None
    ) -> str | None:
        k = self.konto()
        if k is None or not self.wolno_pisac_do(miejsce.rozmowa):
            log.warning("e-mail Kamila: odpowiedź do adresu spoza listy pominięta")
            return None
        if przycisk is not None and przycisk.adres:  # przycisk akcji (np. „Dokończ”): bez adresu, wystarczy treść
            tekst = f"{tekst}\n\n{przycisk.etykieta}: {przycisk.adres}"
        with self._blokada:
            pliki, licznik = self._pliki.pop(miejsce.watek, ([], None))
            if licznik is not None:
                licznik.cancel()
            t = self._stan()["watki"].get(miejsce.watek, {})
        tresc = ew.zwykly_tekst(tekst) or ZALACZAM[bool(t.get("en"))]
        temat = t.get("temat") or "Rozmowa z Kamilem"
        if t.get("ostatni"):  # pierwszy mail wątku, który zaczyna Kamil, nie jest odpowiedzią
            temat = smtp.temat_odpowiedzi(temat)
        try:
            m = smtp.zbuduj(
                k,
                do=(miejsce.rozmowa,),
                temat=temat,
                tresc=tresc,
                zalaczniki=tuple(pliki),
                watek=smtp.Watek(t.get("ostatni", ""), tuple(t.get("refs", [])[:-1]), t.get("temat") or temat)
                if t.get("ostatni")
                else None,
            )
            self._wyslij(k, m)
        except Exception as e:
            e.nie_poszly = tuple(pliki)  # type: ignore[attr-defined]  (miały wyjść w tym mailu)
            raise
        nr = str(m["Message-ID"])
        with self._blokada:
            d = self._stan()
            tt = d["watki"].setdefault(
                miejsce.watek,
                {"temat": temat, "ostatni": nr, "refs": [], "nadawca": miejsce.rozmowa, "szkice": [], "uwagi": []},
            )
            tt["ostatni"] = nr
            tt["refs"] = [*tt.get("refs", []), nr][-20:]
            tt["ts"] = self._teraz()
            d["wiadomosci"][nr] = miejsce.watek
            self._zapisz_stan(d)
        return nr

    def napisz(self, rozmowa: str, tekst: str) -> str | None:
        """Nowy mail poza wątkiem (np. wynik stałego zadania). Tylko do osoby z listy; wątek zaczyna ten mail."""
        k = self.konto()
        if k is None or not self.wolno_pisac_do(rozmowa):
            return None
        pierwsza = next((x.strip() for x in (tekst or "").splitlines() if x.strip()), "wiadomość")
        m = smtp.zbuduj(k, do=(rozmowa,), temat=f"Kamil: {pierwsza[:70]}", tresc=ew.zwykly_tekst(tekst) or "-")
        self._wyslij(k, m)
        nr = str(m["Message-ID"])
        with self._blokada:
            d = self._stan()
            d["watki"][nr] = {
                "temat": str(m["Subject"]), "ostatni": nr, "refs": [nr], "nadawca": rozmowa.lower(),
                "szkice": [], "uwagi": [], "ts": self._teraz(), "en": angielski(tekst),
            }  # fmt: skip
            d["wiadomosci"][nr] = nr
            self._zapisz_stan(d)
        return nr

    # --- pliki -----------------------------------------------------------------------------------------------------------------
    def wyslij_pliki(self, miejsce: Miejsce, pliki: tuple[Path, ...]) -> str | None:
        """Pliki Kamila czekają chwilę na odpowiedź, do której je dołączymy (rdzeń wysyła je przed tekstem). Gdy
        odpowiedź nie przyjdzie, wychodzą osobnym mailem w tym samym wątku. None: przyjęte, tekst: dlaczego nie."""
        razem = 0
        gotowe: list[Path] = []
        for p in pliki:
            try:
                razem += p.stat().st_size
            except OSError:
                return f"nie widzę pliku {p.name}"
            gotowe.append(p)
        if razem > smtp.MAX_ZALACZNIKI:
            return f"pliki mają razem {razem // 1024**2} MB, a mail przyjmie do {smtp.MAX_ZALACZNIKI // 1024**2} MB"
        self._odloz_pliki(miejsce, gotowe, self.opoznienie_plikow_s)
        return None

    def _odloz_pliki(self, miejsce: Miejsce, pliki: Sequence[Path], za_s: float) -> None:
        with self._blokada:
            stare, licznik = self._pliki.get(miejsce.watek, ([], None))
            if licznik is not None:
                licznik.cancel()
            licznik = threading.Timer(za_s, self._pliki_same, (miejsce,))
            licznik.daemon = True
            self._pliki[miejsce.watek] = ([*stare, *pliki], licznik)
            licznik.start()

    def _pliki_same(self, miejsce: Miejsce) -> None:
        with self._blokada:
            czeka = self._pliki.get(miejsce.watek)
        if not czeka or not czeka[0]:
            return
        try:
            self.odpisz(miejsce, ZALACZAM[self._po_angielsku(miejsce.watek)], None)
        except Exception as e:  # noqa: BLE001
            log.warning("e-mail Kamila: pliki nie wyszły: %s", type(e).__name__)
            if (za := za_ile(e)) is not None:  # poczta nie działa: pliki czekają, aż wróci
                self._odloz_pliki(miejsce, getattr(e, "nie_poszly", ()), max(za, self.opoznienie_plikow_s))

    def pobierz_pliki(self, miejsce: Miejsce, katalog: Path, zlecajacy: str, prywatna: bool) -> list[str]:
        """Załączniki z maili tego wątku do katalogu zlecenia. Zwraca uwagi o plikach, których Kamil nie otworzy."""
        uwagi: list[str] = []
        with self._blokada:
            t = self._stan()["watki"].get(miejsce.watek, {})
            uwagi += t.get("uwagi", [])
            maile = {_h(m): m for m in (miejsce.watek, *t.get("refs", []))}  # folder maila -> jego numer
        zrodlo = self.katalog / "zalaczniki" / _h(miejsce.watek)
        zajete = pr.zajete(katalog)
        razem = 0

        def skad(p: Path) -> pr.Pochodzenie:
            mail = maile.get(p.parent.name, "")
            return pr.Pochodzenie(f"{p.parent.name}/{p.name}", p.name, p.stat().st_mtime, miejsce.rozmowa, mail)

        pliki = [p for p in sorted(zrodlo.rglob("*")) if p.is_file() and not p.is_symlink()] if zrodlo.is_dir() else []
        for plik in pr.po_kolei(katalog, pliki, skad):
            if pr.mam(katalog, skad(plik).id):
                continue
            if len(zajete) >= MAX_PLIKOW:
                uwagi.append(f"W wątku jest więcej niż {MAX_PLIKOW} plików; wziąłem {MAX_PLIKOW} najnowszych.")
                break
            rozmiar = plik.stat().st_size
            if razem + rozmiar > MAX_PLIKI_RAZEM:
                uwagi.append(f"Pliki w wątku mają razem ponad {MAX_PLIKI_RAZEM // 1024**2} MB; {plik.name} pominąłem.")
                continue
            razem += rozmiar
            cel = katalog / _bezpieczna_nazwa(plik.name, zajete)
            shutil.copy2(plik, cel)
            pr.dopisz(cel, skad(plik))
        return uwagi

    def _sprzatnij_pliki(self) -> None:
        """Załączniki starsze niż ZALACZNIKI_DNI znikają (wątek może wrócić: wtedy Kamil poprosi o plik jeszcze raz)."""
        granica = self._teraz() - ZALACZNIKI_DNI * 86400
        korzen = self.katalog / "zalaczniki"
        for d in korzen.iterdir() if korzen.is_dir() else ():
            with contextlib.suppress(OSError):
                if d.stat().st_mtime < granica:
                    shutil.rmtree(d, ignore_errors=True)

    # --- karta zgody -------------------------------------------------------------------------------------------------------------
    def karta(self, miejsce: Miejsce, id_: int) -> str | None:
        """Szkic do zgody jako mail: co, komu, gdzie i podgląd. Decyzja: odpowiedź jednym słowem albo aplikacja."""
        sz = szkice.szkic(id_)
        if sz is None:
            return None
        o = zgoda.opis(sz)
        k = KARTA[self._po_angielsku(miejsce.watek)]
        from openkamil.kanaly import slowa_kart

        podglad = slowa_kart.bez_gwiazdek(sz, sz.samo_dzialanie.strip()) or k["brak"]
        if len(podglad) > 4000:
            podglad = f"{podglad[:4000].rstrip()}\n{k['skrocony']}"
        linie = [k["czeka"].format(nr=sz.id), "", f"{k['co']}: {o.co}"]
        if o.komu:
            linie.append(f"{k['komu']}: {o.komu}")
        if o.gdzie:
            linie.append(f"{k['gdzie']}: {o.gdzie}")
        jak = k["jak"].format(nr=sz.id)
        if len(sz.wybory) > 1:  # mail nie ma przycisków, a zgoda bez wyboru znaczy najwęższą możliwość
            *inne, najwezszy = [napis for _, napis in sz.wybory]
            jak = k["wybor"].format(nr=sz.id, najwezszy=najwezszy.lower(), inne=" / ".join(inne))
        if wzor := nazwij_rzecz.wzor(sz, self._po_angielsku(miejsce.watek)):
            jak = k["nazwij"].format(wzor=wzor)
        linie += ["", k["podglad"], podglad, "", *([sz.dopisek, ""] if sz.dopisek else []), jak]
        with self._blokada:
            d = self._stan()
            t = d["watki"].setdefault(
                miejsce.watek,
                {"temat": f"Kamil: {sz.tytul[:100]}", "ostatni": "", "refs": [], "nadawca": miejsce.rozmowa,
                 "szkice": [], "uwagi": [], "ts": self._teraz()},
            )  # fmt: skip
            if id_ not in t["szkice"]:
                t["szkice"] = [*t["szkice"], id_][-20:]
            self._zapisz_stan(d)
        nr = self._odpisz_krotko(miejsce, "\n".join(linie))
        if nr:
            zgoda.zapamietaj_karte(id_, miejsce.rozmowa, nr)
        return nr

    def karta_prosby(self, miejsce: Miejsce, p: uwaga.Prosba) -> str | None:
        """„Wymaga uwagi” jako mail: co ma zrobić człowiek, gdzie, i jak dać znać, że gotowe."""
        from openkamil.kanaly.slowa_kart import okno_prosby
        from openkamil.przegladarka import goscie, zdalnie

        k = PROSBA[self._po_angielsku(miejsce.watek)]
        linie = [k["pomoc"].format(tytul=p.tytul)]
        if p.opis:
            linie += ["", p.opis]
        linie.append("")
        okno = okno_prosby(p)
        if p.usluga:
            linie += [k["polacz"].format(napis=okno[0], adres=okno[1]) if okno else k["wlacz"], k["rezygnacja"]]
        elif okno:
            linie += [k["przejmij"].format(adres=okno[1]), k["link_zdalny" if zdalnie.bez_ekranu() else "link"]]
        elif goscie.bez_wejscia(p):
            linie += [k["bez_wejscia"], k["rezygnacja"]]
        elif p.z_przegladarki:
            linie.append(k["okno"])
        if not p.usluga and not goscie.bez_wejscia(p):
            linie.append(k["potem"] + (k["czas"] if p.z_przegladarki else ""))
        nr = self._odpisz_krotko(miejsce, "\n".join(linie))
        if nr:
            with self._blokada:
                d = self._stan()
                t = d["watki"][miejsce.watek]
                t["prosby"] = [*t.get("prosby", []), p.id][-20:]
                self._zapisz_stan(d)
        return nr


_kanal: EmailKanal | None = None
_kanal_blokada = threading.Lock()


def email_kanal() -> EmailKanal:
    """Jeden na proces: katalog danych z ustawień aplikacji."""
    global _kanal
    with _kanal_blokada:
        if _kanal is None:
            from openkamil.config import ustawienia

            _kanal = EmailKanal(Path(ustawienia().katalog_danych))
        return _kanal
