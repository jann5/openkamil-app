"""Rutyny i moduł zgód (model zgód, punkt 2): założenie rutyny wyraźnymi słowami osoby to zgoda na jej stałe
działanie, a każde uruchomienie sprawdza ją przed wysyłką (`zgody.ocen`).

Zgoda nigdy nie powstaje z argumentu modelu: tylko ze słów osoby (`Praca.slowa`, kładzie je warstwa rozmowy). Obejmuje
tylko odbiorców z tych słów (ona sama, ten kanał, jej skrzynka, wpisany adres); inny odbiorca dostaje kartę.

Wynik mailem („codziennie o 9 wysyłaj mi raport na maila”) wychodzi ze skrzynki właściciela tą samą drogą co
poczta_wyslij: szkic z podglądem, ocena zgody, a bez zgody karta Zatwierdź / Odrzuć w rozmowie prywatnej."""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from openkamil import niewypelnione, odmowa_w_rozmowach, zakres_wpis, zgody
from openkamil.db import sesja
from openkamil.jezyk_okna import dwa, wersja, z_bledu, z_przekladem
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import aplikacja, wpis_na_kanal, zrodla_wysylki, zrodla_zalozenia
from openkamil.rutyny.pochodzenie import ZEWNATRZ, dla_miejsca, tresci
from openkamil.rutyny.zrodla_zgody import nienazwane

log = logging.getLogger(__name__)

RODZAJE = {
    ("slack", True): zgody.SLACK_DM,
    ("slack", False): zgody.SLACK_WPIS,
    ("teams", True): zgody.TEAMS_DM,
    ("teams", False): zgody.TEAMS_WPIS,
    ("telegram", True): zgody.TELEGRAM_DM,
    ("telegram", False): zgody.TELEGRAM_WPIS,
    ("discord", True): zgody.DISCORD_DM,
    ("discord", False): zgody.DISCORD_WPIS,
}

MAIL_CZEKA = (
    "„{}” jest gotowe, ale maila na {} nie wysyłam sam, bo {}. Sprawdź go na karcie poniżej: "
    "„Zatwierdź” wyśle go od razu."
)
MAIL_I_KARTY = "Wynik stałego zadania poszedł mailem. Pod tą wiadomością jest to, co czeka na Twoją decyzję."
MAIL_NIE_WYSZEDL = "Nie wysłałem maila „{}” na {}: {} Wynik masz tutaj:"


def rodzaj(kanal: str, prywatna: bool) -> str:
    return RODZAJE.get((kanal, prywatna), f"{kanal}_{'dm' if prywatna else 'wpis'}")


def odbiorca(kanal: str, zespol: str, rozmowa: str, wlasciciel: str, prywatna: bool) -> str:
    """Rozmowa prywatna: sama osoba ("slack:T1:U1"). Kanał: ten kanał ("slack:T1:C1")."""
    return f"{kanal}:{zespol}:{wlasciciel if prywatna else rozmowa}"


def przy_zalozeniu(
    rutyna_id: int,
    p: Any,
    *,
    kanal: str,
    zespol: str,
    rozmowa: str,
    prywatna: bool,
    tresc: str,
    kiedy: str,
    co: str,
    mail: tuple[str, ...] = (),
) -> tuple[int | None, str]:
    """Zgoda stała ze słów osoby (`zgody.dla_rutyny`) i jedno zdanie potwierdzenia. Zwraca (id zgody, zdanie).
    `mail`: wynik idzie mailem na te adresy, więc zgoda dotyczy maili, nie wpisów."""
    osoba = p.zlecajacy.split(":", 2)[-1]
    if mail:
        r, odbiorcy = zgody.MAIL, [f"mail:{a}" for a in mail]
    else:
        r, odbiorcy = rodzaj(kanal, prywatna), [odbiorca(kanal, zespol, rozmowa, osoba, prywatna)]
    zg = None
    if (slowa := zgody.Slowa.z_pracy(p)) is not None:
        try:
            if {zgody.odbiorca(o) for o in odbiorcy} - zgody.wlasne(slowa.kto):
                zgody.opisz_wyjatki([slowa.tekst], kanal, zgoda_jest=True)
            zg = zgody.dla_rutyny(rutyna_id, slowa, r, odbiorcy, tresc)
        except Exception:  # noqa: BLE001  (bez zgody każde uruchomienie zapyta kartą: bezpiecznie)
            log.exception("zgoda dla rutyny %s", rutyna_id)
    if zg is not None and set(zg.odbiorcy) >= {zgody.odbiorca(o) for o in odbiorcy}:
        return zg.id, zgody.potwierdzenie(zg, kiedy=kiedy, co=co)
    if (w := zakres_wpis.wynik_zadania(rutyna_id)) is not None and zgody.ocen(w[0]).sam:
        # Zgodę na całe zadanie osoba dała w tej rozmowie wcześniej: zdanie mówi to, co program naprawdę zrobi.
        z = next(iter(zakres_wpis.jako_zgody(w[0])), None)
        if z is not None:
            return None, zgody.potwierdzenie(replace(z, rodzaj=r, odbiorcy=w[0].odbiorcy), kiedy=kiedy, co=co)
    return (zg.id if zg is not None else None), potwierdzenie(kiedy, co, prywatna, mail=mail)


def co_przyjdzie(nazwa: str | None, przypomnienie: bool = False) -> str:
    """Dopełnienie do „wyślę …” i „przygotuję …”. Nazwa zadania to często polecenie („Sprawdź tę listę”), więc stoi
    w cudzysłowie, a odmienia się słowo przed nią."""
    if przypomnienie:
        return f"przypomnienie „{nazwa}”" if nazwa else "przypomnienie"
    return f"wynik zadania „{nazwa}”" if nazwa else "wynik"


def potwierdzenie(kiedy: str, co: str, prywatna: bool, *, mail: tuple[str, ...] = (), wlasne: bool = False) -> str:
    """Zdanie, gdy zgoda ze słów nie obejmuje wszystkich odbiorców: wynik będzie, a wysyłkę pokaże karta. Z `wlasne`
    adresy to skrzynka samej osoby: mail idzie bez pytania."""
    if mail and wlasne:
        zdanie = " ".join(x for x in (kiedy.strip(), "wyślę", co.strip(), "mailem na", ", ".join(mail)) if x)
        return f"{zdanie[:1].upper()}{zdanie[1:]} bez pytania. Zmienisz to w każdej chwili w Zaplanowanych."
    if mail:
        poczatek = " ".join(x for x in (kiedy.strip(), "przygotuję", co.strip()) if x)
        return (
            f"{poczatek[:1].upper()}{poczatek[1:]} i za każdym razem zapytam Cię kartą, zanim wyślę maila na "
            f"{', '.join(mail)}, bo tego adresu nie było w Twojej wiadomości. Zmienisz to w każdej chwili: napisz "
            "„pokaż moje stałe zadania”."
        )
    if not prywatna:
        # Bez zgody na wpisy w tym miejscu wynik idzie prywatnie (cel_wysylki): zdanie mówi to wprost, nie „na kanał”.
        poczatek = " ".join(x for x in (kiedy.strip(), "przygotuję", co.strip()) if x)
        return (
            f"{poczatek[:1].upper()}{poczatek[1:]}, ale na ten kanał nie wyślę go sam, bo w Twojej wiadomości nie było "
            "zgody na wpisy tutaj: wynik dostaniesz w prywatnej wiadomości, z przyciskiem, którym wyślesz go na kanał. "
            "Zmienisz to w każdej chwili: napisz „pokaż moje stałe zadania”."
        )
    zdanie = " ".join(x for x in (kiedy.strip(), "wyślę", co.strip(), "Tobie w prywatnej wiadomości") if x)
    return (
        f"{zdanie[:1].upper()}{zdanie[1:]} bez pytania. Zmienisz to w każdej chwili: napisz „pokaż moje stałe zadania” "
        "albo „przestań wysyłać …”."
    )


def cofnij(rutyna_id: int, kto: str = "rutyna") -> None:
    """Usunięcie rutyny cofa jej zgody."""
    try:
        zgody.cofnij_rutyne(rutyna_id, kto)
    except Exception:  # noqa: BLE001
        log.exception("cofnięcie zgód rutyny %s", rutyna_id)


# --- wynik z uruchomienia ---------------------------------------------------------------------------------------------
@dataclass
class Cel:
    """Gdzie i co naprawdę wysłać. `po(nr)`: wywołaj po wysłaniu (ślad „co zrobiłem bez pytania”).
    Pusty `tekst`: wynik już poszedł mailem, w rozmowie nic. `szkice`: karty zgody pod wiadomością.
    `ok=False`: uruchomienie liczy się jako porażka (alarm po dwóch z rzędu)."""

    miejsce: Miejsce
    tekst: str
    po: Callable[[str | None], None]
    szkice: tuple[int, ...] = ()
    ok: bool = True
    blad: str | None = None
    w_aplikacji: bool = False  # komunikatorem nie da się dojść do osoby: wynik czeka w aplikacji
    czeka: bool = False  # zadanie innej osoby bez rozmowy prywatnej: wynik czeka na nią w kolejce
    wpis: bool | int = True  # wynik jest na kanale; numer: czeka na karcie; False: dostała go tylko osoba
    cofnij: Callable[[], None] | None = None  # wiadomość z kartą nie wyszła: następna próba zrobi nową kartę


W_APLIKACJI = (
    "Wynik „{}” jest gotowy, ale nie mam jak Ci go wysłać. Przeczytaj go tutaj. Żebym mógł pisać, wyślij mi "
    "{} dowolną wiadomość prywatną."
)
# Zadanie osoby z zespołu: aplikację widzi tylko właściciel komputera, więc bez treści i nazwy zadania.
ZNAK_CZEKANIA = "Mam gotowy wynik Twojego stałego zadania{}. Napisz do mnie prywatnie, a wyślę go tam."
CZEKA_NA_OSOBE = "Wynik stałego zadania osoby z zespołu{} czeka, aż napisze do mnie prywatnie ({}). Dostanie go wtedy."
_GDZIE_PISAC = {
    "slack": z_przekladem("w Slacku", "in Slack"),
    "teams": z_przekladem("w Teams", "in Teams"),
    "telegram": z_przekladem("na Telegramie", "on Telegram"),
    "discord": z_przekladem("na Discordzie", "on Discord"),
}


def _nic(_nr: str | None) -> None:
    return None


def cel_wysylki(
    rutyna_id: int,
    kanal: Any,
    m: Miejsce,
    tekst: str,
    pliki: tuple[Path, ...] = (),
    pochodzenie: Collection[str] | None = None,
    opisane: Collection[str] | None = None,
    do_osoby: bool = False,
) -> Cel | None:
    """Przed wysyłką wyniku rutyny: zgoda z modułu zgód. Bez niej wpis czeka na karcie w rozmowie prywatnej osoby,
    która założyła zadanie, a mail na swojej. Bez rozmowy prywatnej wynik właściciela komputera zostaje w aplikacji,
    a wynik innej osoby czeka na nią (`czeka`). `pochodzenie`: źródła
    treści spoza kanału (rutyny/pochodzenie.py); pusty zbiór: kanał już to wszystko widział, None: nie wiadomo.
    `opisane`: co jest w wyniku według modelu (rutyna_co_w_wyniku), tylko dokłada powody do pytania.
    `do_osoby`: `m` to rozmowa prywatna tej osoby według samego uruchomienia (kolejka zapisuje to przy starcie i przy
    przeniesieniu z kanału, dostep_na_starcie.py). Zadanie mogło w trakcie pracy zmienić miejsce, więc jego obecny
    zapis nie mówi, czym jest `m`: każde inne miejsce niż rozmowa prywatna przechodzi zwykłą ocenę zgody.
    None: nie wysyłaj nic (zadanie usunięte)."""
    from openkamil import rutyny
    from openkamil.db.modele import Rutyna

    with sesja() as s:
        r = s.get(Rutyna, rutyna_id)
        if r is None:
            return None  # rutynę usunięto w trakcie pracy: jej zgody są cofnięte, wynik przepada
        wlasciciel, prywatna, nazwa, mail, strefa = r.wlasciciel, r.prywatna, r.nazwa, rutyny.adresy_mail(r), r.strefa
        do_osoby = do_osoby or (prywatna and m.rozmowa == r.rozmowa)
    if mail:
        cel = _mailem(
            rutyna_id,
            m,
            tekst,
            pliki,
            wlasciciel=wlasciciel,
            nazwa=nazwa,
            adresy=mail,
            strefa=strefa,
            pochodzenie=pochodzenie,
            opisane=opisane,
        )
        if cel.ok and zakres_wpis.widza_inni(rutyna_id):
            zakres_wpis.liczby_prywatnie(rutyna_id, kanal, m, wlasciciel)
        return cel
    if m.kanal == "aplikacja":
        # Wynik w aplikacji widzi tylko właściciel tego komputera: nic nie wychodzi na zewnątrz, zgoda niepotrzebna.
        przypisz = getattr(kanal, "przypisz_rutyne", None)
        return Cel(m, tekst, lambda nr: przypisz(nr, rutyna_id) if nr and przypisz is not None else None)
    if do_osoby:
        # Rozmowa prywatna to wiadomość do samej osoby: bez pytania zawsze, ślad w dzienniku. Zadanie z kanału
        # (`prywatna` False) oddaje tu wynik, którego kanał nie widział.
        return Cel(m, tekst, _slad(rutyna_id, m, wlasciciel, True, tekst), wpis=prywatna)
    d = _wpis(rutyna_id, m, wlasciciel, False, tekst)
    cala_praca = pochodzenie
    if pochodzenie is not None:  # poprzedni wynik i plik, które na tym kanale już były, nic tu nie ujawniają
        pochodzenie = dla_miejsca(pochodzenie, d.odbiorcy[0])
    try:
        skad = zrodla_zalozenia.bez_potwierdzonych(rutyna_id, pochodzenie, tekst)
        slowa = zrodla_zalozenia.slowa_osoby(rutyna_id)
        nowe = nienazwane(skad, slowa, d.kto, dzialanie=d.rodzaj, tresc=tekst, praca=cala_praca)
        d = replace(
            d,
            widziane=pochodzenie is not None and not tresci(pochodzenie),
            obcy_czytaja=pochodzenie is None or ZEWNATRZ in pochodzenie,
            zrodla=nowe,
            opisane=opisane,
        )
        decyzja = odmowa_w_rozmowach.pilnuj(rutyna_id, d, niewypelnione.pilnuj(d, zgody.ocen(d)))
    except Exception:  # noqa: BLE001  (bez oceny nie piszemy na kanał)
        log.exception("ocena wpisu rutyny %s", rutyna_id)
        decyzja = None
    if decyzja is not None and decyzja.sam:

        def po(nr: str | None) -> None:
            _zapisz_slad(d, decyzja, nr)
            zakres_wpis.liczby_prywatnie(rutyna_id, kanal, m, wlasciciel)

        return Cel(m, tekst, po)
    dm = rozmowa_prywatna(kanal, m.kanal, wlasciciel)
    en = rutyny.pisze_po_angielsku(rutyna_id, m, wlasciciel)
    if dm is None:
        if not zgody._jest_wlascicielem(f"{m.kanal}:{m.zespol}:{wlasciciel}"):
            log.warning("rutyna %s: brak zgody i rozmowy prywatnej z osobą, wynik na nią czeka", rutyna_id)
            return Cel(m, "", _nic, czeka=True)
        gdzie = _GDZIE_PISAC.get(m.kanal, z_przekladem("w komunikatorze", "in the messenger"))
        log.warning("rutyna %s: brak zgody na kanał i brak rozmowy prywatnej, wynik w aplikacji", rutyna_id)
        cel = _na_karte(rutyna_id, m, aplikacja.miejsce(None), wlasciciel, nazwa, d, decyzja, pliki, pochodzenie, en)
        uwaga = wersja(dwa(W_APLIKACJI, nazwa, gdzie), en)
        return replace(cel, tekst=f"{uwaga}\n\n{cel.tekst}", w_aplikacji=True)
    gdzie_karta = replace(m, rozmowa=dm, watek="") if getattr(kanal, "karta", None) is not None else None
    cel = _na_karte(rutyna_id, m, gdzie_karta, wlasciciel, nazwa, d, decyzja, pliki, pochodzenie, en)
    return replace(
        cel,
        miejsce=replace(m, rozmowa=dm),
        po=lambda _nr: zakres_wpis.liczby_prywatnie(rutyna_id, kanal, m, wlasciciel),
    )


def _na_karte(
    rutyna_id: int,
    m: Miejsce,
    gdzie: Miejsce | None,
    wlasciciel: str,
    nazwa: str,
    d: zgody.Dzialanie,
    decyzja: zgody.Decyzja | None,
    pliki: tuple[Path, ...],
    pochodzenie: Collection[str] | None,
    en: bool,
) -> Cel:
    """Wpis, którego Kamil sam nie wyśle: karta z przyciskiem. `gdzie` None albo karty nie da się zrobić: sam tekst."""
    from openkamil.kanaly.slowa_kart import MAX_PODGLAD

    pola = {
        "nazwa": nazwa,
        "kanal": wpis_na_kanal.nazwa_kanalu(m, d.kto, en),
        "powod": wpis_na_kanal.powod(decyzja, pochodzenie, en),
    }
    if gdzie is not None:
        try:
            watek, wzmianka = watek_zadania(rutyna_id, m)
            karta = wpis_na_kanal.karta(
                rutyna_id,
                m,
                gdzie,
                wlasciciel,
                d.tresc,
                pliki,
                watek=watek,
                wzmianka=wzmianka,
                decyzja=decyzja,
                skad=pochodzenie,
                en=en,
            )
        except Exception:  # noqa: BLE001  (osoba i tak dostaje cały wpis)
            log.warning("karta z wpisem rutyny %s", rutyna_id, exc_info=True)
        else:
            uwaga = wpis_na_kanal.CZEKA[en].format(**pola)
            if len(d.tresc) > MAX_PODGLAD:  # komunikator skraca kartę, a człowiek ma widzieć, co wysyła
                uwaga = f"{uwaga}\n\n{d.tresc}"
            return Cel(gdzie, uwaga, _nic, szkice=(karta.id,), wpis=karta.id, cofnij=karta.cofnij)
    return Cel(m, f"{wpis_na_kanal.BEZ_KARTY[en].format(**pola)}\n\n{d.tresc}", _nic, wpis=False)


def watek_zadania(rutyna_id: int, m: Miejsce | None = None) -> tuple[str, str | None]:
    """Wątek, w którym założono jednorazowe zadanie („za godzinę sprawdź i napisz tutaj”), i komu dać znać
    (właściciel, gdy to nie rozmowa prywatna). Pusty wątek: wynik idzie nową wiadomością w rozmowie.
    `m`: dokąd idzie wynik; wątek z innego kanału tam nie istnieje."""
    from openkamil.db.modele import Rutyna

    with sesja() as s:
        r = s.get(Rutyna, rutyna_id)
        if r is None or not r.watek:
            return "", None
        if m is not None and m.rozmowa != r.rozmowa:
            return "", None
        return r.watek, None if r.prywatna else r.wlasciciel


def miejsce_alarmu(
    rutyna_id: int | None, kanal: Any, m: Miejsce, osoba: str, tekst: str, prywatnie: bool = True
) -> Miejsce | None:
    """Gdzie napisać, że zadanie z kanału nie działa: prywatnie do osoby, a na kanale tylko przy ważnej zgodzie na
    wpisy tego zadania. Inaczej w aplikacji, gdy to zadanie właściciela komputera. None: nie ma jak do niej dojść.

    Bez `rutyna_id`: wynik zlecenia, którego nie dało się oddać w miejscu prośby, więc kanał odpada. `prywatnie`:
    False, gdy rozmowa prywatna też już zawiodła."""
    if prywatnie and (dm := rozmowa_prywatna(kanal, m.kanal, osoba)):
        return replace(m, rozmowa=dm, watek="")
    try:
        if rutyna_id is not None and zgody.ocen(_wpis(rutyna_id, m, osoba, False, tekst)).sam:
            return m
    except Exception:  # noqa: BLE001  (bez oceny nie piszemy na kanał)
        log.exception("ocena alarmu rutyny %s", rutyna_id)
    if zgody._jest_wlascicielem(f"{m.kanal}:{m.zespol}:{osoba}"):
        return aplikacja.miejsce(None)
    log.warning("%s: nie ma jak dojść do osoby, która o to prosiła", f"rutyna {rutyna_id}" if rutyna_id else "wynik")
    return None


def zdanie_na_kanal(
    rutyna_id: int, kanal: Any, m: Miejsce, osoba: str, tekst: str, *, wolaj: bool = True
) -> str | None:
    """Zdanie OpenKamila o wyniku, bez treści i bez nazwy zadania, tam, gdzie zadanie pisze. Tylko przy ważnej zgodzie
    na jego wpisy. `wolaj`: ze wzmianką osoby, gdy to wątek z jej prośbą. None: nie wolno albo nie wyszło."""
    d = replace(_wpis(rutyna_id, m, osoba, False, tekst), widziane=True)  # samo zdanie niczego nie zdradza
    decyzja = zgody.ocen(d)
    if not decyzja.sam:
        return None
    watek, wzmianka = watek_zadania(rutyna_id)
    if watek:
        nr = kanal.odpisz(replace(m, watek=watek), tekst, wzmianka if wolaj else None)
    else:
        nr = kanal.napisz(m.rozmowa, tekst)
    if nr:
        _zapisz_slad(d, decyzja, nr)
    return nr


def znak_czekania(rutyna_id: int, kanal: Any, m: Miejsce, osoba: str, po_ludzku: Callable[[str], str] = str) -> None:
    """Wynik zadania innej osoby czeka, bo nie da się do niej pisać prywatnie. Znak dostaje tam, gdzie założyła
    zadanie, jeśli wolno tam pisać. Inaczej właściciel komputera czyta w aplikacji tylko, że coś na nią czeka. W obu
    miejscach bez treści i bez nazwy zadania."""
    from openkamil.db.modele import Rutyna

    with sesja() as s:
        r = s.get(Rutyna, rutyna_id)
        prywatna = r is None or r.prywatna  # zadanie z rozmowy prywatnej: właśnie tam nie da się pisać
    if not prywatna:
        tekst = po_ludzku(dwa(ZNAK_CZEKANIA, _imie(m, osoba)))
        try:
            if zdanie_na_kanal(rutyna_id, kanal, m, osoba, tekst):
                return
        except Exception:  # noqa: BLE001  (wtedy wie o tym chociaż właściciel komputera)
            log.warning("znak o czekającym wyniku rutyny %s", rutyna_id, exc_info=True)
    tekst = CZEKA_NA_OSOBE.format(_imie(m, osoba), m.kanal.capitalize())
    aplikacja.KanalAplikacji().napisz(aplikacja.miejsce(None).rozmowa, tekst)


def _imie(m: Miejsce, osoba: str) -> str:
    from openkamil.zespol import zespol

    try:
        nazwa = zespol().nazwa(m.kanal, m.zespol, osoba)
    except Exception:  # noqa: BLE001  (bez imienia wiadomość dalej mówi, co zrobić)
        nazwa = None
    return f" ({nazwa})" if nazwa else ""


def _wpis(rutyna_id: int, m: Miejsce, wlasciciel: str, prywatna: bool, tekst: str) -> zgody.Dzialanie:
    return zgody.Dzialanie(
        f"{m.kanal}:{m.zespol}:{wlasciciel}",
        rodzaj(m.kanal, prywatna),
        (odbiorca(m.kanal, m.zespol, m.rozmowa, wlasciciel, prywatna),),
        tekst,
        rutyna=rutyna_id,
        narzedzie="rutyna",
        zespol=f"{m.kanal}:{m.zespol}",
    )


def _slad(rutyna_id: int, m: Miejsce, wlasciciel: str, prywatna: bool, tekst: str) -> Callable[[str | None], None]:
    try:
        d = _wpis(rutyna_id, m, wlasciciel, prywatna, tekst)
        decyzja = zgody.ocen(d)
    except Exception:  # noqa: BLE001
        log.exception("ślad wpisu rutyny %s", rutyna_id)
        return _nic
    return lambda nr: _zapisz_slad(d, decyzja, nr)


def _zapisz_slad(d: zgody.Dzialanie, decyzja: zgody.Decyzja, nr: str | None) -> None:
    if not nr:
        return
    try:
        zgody.zapisz_slad(d, decyzja, wynik="wysłane")
    except Exception:  # noqa: BLE001  (ślad to dziennik; wpis już poszedł)
        log.exception("ślad wpisu rutyny")


# --- wynik mailem -----------------------------------------------------------------------------------------------------
def _mailem(
    rutyna_id: int,
    m: Miejsce,
    tekst: str,
    pliki: tuple[Path, ...],
    *,
    wlasciciel: str,
    nazwa: str,
    adresy: list[str],
    strefa: str,
    pochodzenie: Collection[str] | None,
    opisane: Collection[str] | None = None,
) -> Cel:
    """Mail ze skrzynki właściciela: do siebie albo z ważną zgodą wychodzi bez karty (ślad w dzienniku), inaczej
    szkic z kartą w rozmowie prywatnej rutyny (`m`). Porażka wysyłki trafia do rozmowy i liczy się do alarmu."""
    from openkamil import narzedzia, rutyny, specjalisci, szkice
    from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
    from openkamil.poczta import ktora, narzedzia_poczty
    from openkamil.rutyny.pora import strefa_tz

    kto = f"{m.kanal}:{m.zespol}:{wlasciciel}"
    komu = ", ".join(adresy)
    # Rutynę z mailem zakłada tylko właściciel skrzynki (narzedzia_rutyn), więc mail wychodzi w jego imieniu.
    p = narzedzia.Praca(Gdzie(WLASCICIEL, f"{m.kanal}:{m.zespol}", autor=wlasciciel), kto=kto, miejsce=m)
    dzien = rutyny._teraz().astimezone(strefa_tz(strefa))  # zegar rutyn (w testach przyspieszony)
    a: dict[str, Any] = {"do": komu, "temat": f"{nazwa} ({dzien:%d.%m.%Y})"}
    a["tresc"] = specjalisci.bez_prywatnych(tekst)
    if pliki:
        p._wyniki = pliki[0].parent  # pliki z tego uruchomienia rutyny: tylko one mogą pójść jako załączniki
        a["zalaczniki"] = [f.name for f in pliki]
    en = rutyny.pisze_po_angielsku(rutyna_id, m, wlasciciel)
    try:
        a["skrzynka"] = ktora.dla_wyniku(adresy).adres
        podglad = narzedzia_poczty._podglad_maila(p, a)
        slowa = zrodla_zalozenia.slowa_osoby(rutyna_id)
        skad = zrodla_zalozenia.bez_potwierdzonych(rutyna_id, pochodzenie, tekst)
        obcym = {f.name for f in pliki} if zgody.z_zewnatrz(kto, map(zgody.odbiorca, adresy)) else ()
        d = replace(
            narzedzia_poczty._dzialanie_maila(p, a),
            rutyna=rutyna_id,
            narzedzie="rutyna",
            zrodla=nienazwane(skad, slowa, kto, dzialanie=zgody.MAIL, obcym=obcym, tresc=tekst, praca=pochodzenie),
            opisane=opisane,
        )
        decyzja = odmowa_w_rozmowach.pilnuj(rutyna_id, d, niewypelnione.pilnuj(d, zgody.ocen(d)))
        if decyzja.zrodla:
            podglad = zrodla_wysylki.Zatrzymane(decyzja, zrodla_wysylki.zapis(d, decyzja)).oznacz(a, podglad)
        sz = szkice.zapisz(p.gdzie, kto, "poczta_wyslij", a, podglad, m, en=en)
    except BladPamieci as e:
        return _nie_wyszedl(m, nazwa, komu, z_bledu(e), tekst, en)
    except Exception:  # noqa: BLE001
        log.exception("mail z rutyny %s", rutyna_id)
        return _nie_wyszedl(m, nazwa, komu, dwa("usterka po stronie Kamila."), tekst, en)
    if not decyzja.sam:
        return Cel(m, str(wersja(dwa(MAIL_CZEKA, nazwa, komu, decyzja.powod), en)), _nic, szkice=(sz.id,))
    wynik = szkice.zatwierdz(sz.id, kto, f"rutyna nr {rutyna_id}, bez pytania: {decyzja.powod}", wroc=False)
    if not wynik.ok:
        return _nie_wyszedl(m, nazwa, komu, wynik.tekst, tekst, en)
    zgody.zapisz_slad(d, decyzja, wynik=wynik.tekst, szkic=sz.id)
    return Cel(m, "", _nic)


def _nie_wyszedl(m: Miejsce, nazwa: str, komu: str, blad: str, tekst: str, en: bool) -> Cel:
    pl, po_en = (" ".join(str(wersja(blad, w)).split()).rstrip(".") + "." for w in (False, True))
    blad = z_przekladem(pl, po_en)
    uwaga = wersja(dwa(MAIL_NIE_WYSZEDL, nazwa, komu, blad), en)
    return Cel(m, f"{uwaga}\n\n{tekst}", _nic, ok=False, blad=blad)


def rozmowa_prywatna(kanal: Any, nazwa_kanalu: str, osoba: str) -> str | None:
    """Rozmowa prywatna Kamila z osobą. Slack otwiera ją sam (a w ostateczności przyjmuje identyfikator osoby);
    Teams tylko tam, gdzie osoba już pisała, więc bez gotowej rozmowy None."""
    otworz = getattr(kanal, "rozmowa_prywatna", None)
    if otworz is not None:
        try:
            if r := otworz(osoba):
                return r
        except Exception:  # noqa: BLE001
            log.warning("rozmowa prywatna z %s", osoba, exc_info=True)
    return osoba if nazwa_kanalu == "slack" else None
