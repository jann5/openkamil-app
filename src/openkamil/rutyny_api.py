"""Rutyny dla aplikacji: lista z przyciskami Wstrzymaj, Wznów, Zmień i Usuń oraz nowa rutyna z formularza (tylko
z tego komputera albo przez bramkę). Właściciel komputera zarządza wszystkimi rutynami swojego Kamila.

Bez Slacka wynik idzie „W aplikacji” (rutyny/aplikacja.py): aplikacja odbiera go z /ai/rutyny/wiadomosci jako wpis
w zleceniu i powiadomienie.

Pod /ai, jak reszta API aplikacji: tę samą drogę przepuszcza bramka serwera i podgląd w trybie deweloperskim. Bramka
zna tylko GET, POST i DELETE, więc zmiana ma też wersję POST."""

from __future__ import annotations

import re
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from openkamil import cofanie, jezyk_okna, rutyny, slowa_rozmow, spotkania_okno
from openkamil.ai.api import LOKALNE, PlikNaDysku, PlikZlecenia, ProsbaApi, SzkicApi, tylko_lokalnie
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import (
    aplikacja,
    godziny_zadania,
    koniec,
    kopie,
    nieuzyte,
    pliki_zadania,
    poczatek,
    poczta_na_stronie,
    proba_reguly,
    przed_spotkaniem,
    warunki,
    zrodla_zalozenia,
)
from openkamil.rutyny.pora import CO_MINUT, Pora, rozpoznaj, strefa_komputera, strefa_tz, termin
from openkamil.zdania_serwera import tu

router = APIRouter(prefix="/ai/rutyny", tags=["rutyny"], dependencies=[Depends(tylko_lokalnie)])

NIE_MA = "Nie znalazłem tego stałego zadania."
ZA_POZNO = "Za późno na cofnięcie. Usunięte zadanie można przywrócić przez godzinę."
BEZ_KOPII = "Tego zadania nie da się skopiować. Poproś Kamila o nowe."
NIE_MA_PLIKU = "Tego pliku nie ma już w tym stałym zadaniu."
NIE_ROZUMIEM_PORY = (
    "Nie rozumiem, kiedy stałe zadanie ma działać. Napisz na przykład: „codziennie o 9”, „w dni robocze o 8:30”, "
    "„co poniedziałek o 10”, „pierwszego dnia miesiąca o 9”, „co godzinę” albo jednorazowo: „jutro o 10”, "
    "„za 15 minut”, „18.12 o 15:30”."
)
NIEPELNA_PORA = (
    "Nic nie zapisano, bo część tego pola by przepadła. Odczytałem tylko: {}. Wpisz wszystkie dni i jedną godzinę, "
    "np. „w środy i czwartki o 10”, a dla różnych godzin załóż osobne zadania."
)
NIE_ROZUMIEM_KONCA = (
    "Nie umiem policzyć końca z tych słów. Napisz na przykład: „do 31 stycznia”, „10 razy” albo „bez końca”."
)
BEZ_POCZTY = "Żeby Kamil obserwował maile, dodaj najpierw swoją skrzynkę: Ustawienia › Aplikacje i poczta."
ZLA_SCIEZKA = "Wskaż plik albo folder pełną ścieżką, np. /Users/anna/Dokumenty/raport.xlsx."
ZLA_SCIEZKA_WINDOWS = "Wskaż plik albo folder pełną ścieżką, np. C:\\Users\\Anna\\Documents\\raport.xlsx."
OBSERWUJE_STALE = "Obserwowanie działa stale. Napisz, jak często zaglądać, np. „co godzinę” albo „codziennie o 9”."


class Obserwuj(BaseModel):
    """Co Kamil ma obserwować: stronę w internecie, nowe maile właściciela albo plik (folder) na tym komputerze."""

    rodzaj: Literal["strona", "poczta", "plik"]
    adres: str | None = Field(default=None, max_length=2000)  # strona
    od: str | None = Field(default=None, max_length=120)  # poczta: nadawca (puste: każdy)
    temat: str | None = Field(default=None, max_length=120)  # poczta: słowa w temacie (puste: każdy)
    sciezka: str | None = Field(default=None, max_length=2000)  # plik albo folder


class RutynaApi(BaseModel):
    id: int
    nazwa: str
    kiedy: str  # np. „w dni robocze o 8:30”
    tresc: str
    kanal: str
    prywatna: bool
    wlasciciel: str
    strefa: str
    aktywna: bool
    nastepna: str | None = None
    terminy: list[str] = []  # do trzech najbliższych pór (ISO); [] gdy o uruchomieniu nie decyduje pora
    ostatnio: str | None = None
    wynik: str | None = None  # "ok", "blad", "bez_zmian", "zatrzymane"; pusty: uruchomienie z `ostatnio` trwa
    bledy: int = 0
    warunek: str | None = None  # np. „tylko gdy zmieni się raport.xlsx”
    obserwuje: Obserwuj | None = None  # ten sam warunek w polach: aplikacja opisuje go w swoim języku
    potwierdzenie: str | None = None  # jedno zdanie po założeniu, np. „Codziennie o 9:00 wyślę raport Tobie …”
    mail: list[str] = []  # wynik mailem na te adresy (pusta: wiadomość w Slacku, Teams albo w aplikacji)
    jednorazowe: bool = False  # np. „jutro o 10”: rusza raz
    przypomnienie: bool = False  # sam tekst w porze, bez pracy Kamila
    zrobione: bool = False  # jednorazowe, które już ruszyło
    pliki: list[str] = []  # nazwy plików, które dostaje każde uruchomienie
    ostatnie_pliki: list[PlikNaDysku] = []  # oddane poprzednim razem: następne uruchomienie pracuje dalej na nich
    # Zadanie, które prowadzi program, a nie model: „zbieranie” (pytanie do osób, zbieranie_api.py) i „zadania_z_listy”
    # (przypomnienia_api.py). Zgoda obejmuje tu konkretne osoby, treść i porę, więc zmienia się je nową kartą. „wysylka”
    # to zatwierdzona wiadomość, która wyjdzie o porze (wysylka_pozniej.py): tu zmienia się samą porę.
    program: str | None = None
    wylaczone: str | None = None  # funkcja, która je prowadzi, jest wyłączona (nowosci.py): zadanie nic nie wysyła
    kopiowalne: bool = False  # czy „Zrób kopię” ma tu sens (rutyny/kopie.py)
    minut_przed: int | None = None  # „30 min przed każdym spotkaniem”: ile minut wcześniej rusza


class MozliwosciApi(BaseModel):
    """Co da się włączyć na tym komputerze. Okno nie pokazuje przycisku, który i tak nie zadziała."""

    przed_spotkaniem: bool


MAX_ZADANIE = 20_000  # znaków opisu; tyle samo w oknie (dlugiTekst.ts)


class ZmianaRutyny(BaseModel):
    nazwa: str | None = Field(default=None, max_length=120)
    tresc: str | None = Field(default=None, max_length=MAX_ZADANIE)
    kiedy: str | None = Field(default=None, max_length=200)  # słowami, jak w rozmowie z Kamilem


class NowaRutyna(BaseModel):
    tresc: str = Field(min_length=1, max_length=MAX_ZADANIE)  # co Kamil ma robić, słowami człowieka
    # słowami, jak w rozmowie z Kamilem; przy `obserwuj` można pominąć: Kamil sprawdza wtedy co 15 minut
    kiedy: str | None = Field(default=None, max_length=200)
    nazwa: str | None = Field(default=None, max_length=120)
    # dm: prywatnie do właściciela w Slacku; kanal: na kanał w Slacku (pole kanal); mail: mailem na jego własną
    # skrzynkę; aplikacja: wpis w aplikacji z powiadomieniem. Bez wyboru: Slack, gdy jest podłączony, inaczej aplikacja.
    gdzie: Literal["dm", "kanal", "mail", "aplikacja"] | None = None
    kanal: str | None = Field(default=None, pattern=r"^[CG][A-Z0-9]{2,20}$")  # gdzie="kanal": który
    przypomnienie: bool = False  # jednorazowo: tylko przypomnij treścią, bez pracy Kamila
    obserwuj: Obserwuj | None = None  # rusza tylko po zmianie; sprawdza kod, bez modelu AI
    # rusza tyle minut przed każdym spotkaniem z Kalendarza na Macu (spotkania_okno.py); `kiedy` zostaje puste
    minut_przed: int | None = Field(default=None, ge=przed_spotkaniem.NAJMNIEJ, le=przed_spotkaniem.NAJWIECEJ)
    pliki: list[str] = Field(
        default=[], max_length=100
    )  # klucze plików z rozmowy, z których ma korzystać za każdym razem
    # rozmowa, w której powstaje: podpowiedź Kamila z tej rozmowy nie jest słowami osoby (slowa_rozmow.py)
    zlecenie: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class KanalApi(BaseModel):
    id: str
    nazwa: str


class Odebrane(BaseModel):
    ids: list[int] = Field(max_length=200)


class WiadomoscApi(BaseModel):
    """Wynik stałego zadania albo przypomnienie, które czeka na pokazanie w aplikacji."""

    id: int
    utworzono: str
    zlecenie: str | None = None  # zlecenie w aplikacji, w którym o to proszono (None: nowe zlecenie)
    rutyna: int | None = None
    tytul: str = ""
    tekst: str = ""
    pliki: list[PlikNaDysku] = []
    szkice: list[SzkicApi] = []
    formularze: list[str] = []  # Kamil czeka na dane: kafelek z polami (formularze_api.py)
    prosby: list[ProsbaApi] = []  # Kamil czeka na pomoc: kafelek z „Gotowe”
    zadania: list[int] = []  # zadanie robione bez pytania: „Zmień” i „Zatrzymaj” pod wynikiem


BEZ_WLASCICIELA = (
    "Kamil nie wie jeszcze, gdzie w Slacku wysyłać Ci wynik. Wybierz „W aplikacji” albo podłącz Slacka i wskaż swoje "
    "konto w Ustawieniach › Zespół („To ja”)."
)
BEZ_KANALU = "Wybierz kanał, na który Kamil ma pisać."
BEZ_SLACKA_NA_KANAL = (
    "Żeby Kamil pisał na kanale, podłącz Slacka i wskaż swoje konto w Ustawieniach › Zespół („To ja”)."
)
KAMILA_NIE_MA = "Kamila nie ma na tym kanale. Napisz na nim /invite @Kamil i spróbuj jeszcze raz."
CIEBIE_NIE_MA = "Nie ma Cię na kanale #{kanal}. Dołącz do niego albo wybierz inny."
BEZ_SKRZYNKI = "Żeby Kamil wysyłał wynik mailem, dodaj najpierw swoją skrzynkę: Ustawienia › Aplikacje i poczta."


def _skrzynka_wlasciciela(kto: str) -> str:
    """Adres skrzynki właściciela. Wszystkie jego skrzynki to „do siebie”, więc mail na nie idzie bez karty."""
    from openkamil import zgody
    from openkamil.poczta import konta

    try:
        skrzynka = konta.konto(None)
    except BladPamieci as e:
        raise HTTPException(409, BEZ_SKRZYNKI) from e
    for adres in konta.adresy():
        zgody.dodaj_wlasny_adres(kto, adres, "skrzynka")
    return skrzynka.adres.lower()


def _wlasciciel_w_slacku() -> tuple[str, str] | None:
    """(workspace, osoba) właściciela tego Kamila w Slacku, albo None, gdy Slack nie jest podłączony albo Kamil nie
    wie, które konto jest właściciela."""
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer
    from openkamil.zespol import zespol

    for team in (centrala().zespol(), menedzer().zespol()):
        if team and (osoba := zespol().wlasciciel("slack", team) or centrala().wlasciciel(team)):
            return team, osoba
    return None


def _nazwa_kanalu(team: str, osoba: str, kanal: str | None) -> str:
    """Nazwa kanału, na który właściciel może zlecić stałe wpisy: jest na nim Kamil i on sam."""
    from openkamil.kanaly import slack_szukaj, slack_wpis

    if not kanal:
        raise HTTPException(422, BEZ_KANALU)
    nazwa = next((k["name"] for k in slack_wpis.kanaly_kamila(team) if k["id"] == kanal), None)
    if nazwa is None:
        raise HTTPException(409, KAMILA_NIE_MA)
    if not slack_szukaj.jest_na_kanale(slack_wpis.klient(team), kanal, osoba):
        raise HTTPException(409, CIEBIE_NIE_MA.format(kanal=nazwa))
    return nazwa


def _zgoda_na_kanal(id_: int, team: str, osoba: str, kanal: str, tresc: str) -> None:
    """Właściciel kliknął „Włącz” albo „Zapisz” przy zadaniu na kanał: to jest zgoda z przycisku na te wpisy."""
    from openkamil import zgody
    from openkamil.db import sesja
    from openkamil.db.modele import Rutyna

    kto = f"slack:{team}:{osoba}"
    d = zgody.Dzialanie(
        kto,
        zgody.SLACK_WPIS,
        (f"slack:{team}:{kanal}",),
        tresc,
        rutyna=id_,
        narzedzie="rutyna",
        zespol=f"slack:{team}",
    )
    zg = zgody.udziel(d, zgody.Przycisk(kto, True))
    with sesja() as s:
        if (r := s.get(Rutyna, id_)) is not None:
            r.zgoda_id = zg.id


def _z_okna_aplikacji(request: Request) -> None:
    """Zmieniać rutyny może człowiek w oknie aplikacji (nie strona z internetu)."""
    if ustawienia().brama_sekret is not None:
        return  # bramka sprawdziła już sesję i pochodzenie żądania
    origin = request.headers.get("origin")
    if origin is not None and (urlsplit(origin).hostname or "").lower() not in LOKALNE:
        raise HTTPException(
            403, tu("Stałe zadania zmieniasz w aplikacji OpenKamil na tym komputerze albo w rozmowie z Kamilem.")
        )


def _kto(r: dict) -> str:
    return f"{r['kanal']}:{r['zespol']}:{r['wlasciciel']}"


def _z_kodami(r: dict, pole: str, tekst: str | None) -> str | None:
    """Okno pokazuje #social zamiast kodu, więc przy zapisie nazwa wraca do kodu, który tam stał. None: bez zmian."""
    from openkamil.ludzki_tekst import z_powrotem

    if tekst is None or not r.get(pole):
        return tekst
    return None if (nowy := z_powrotem(r[pole], tekst)) == r[pole] else nowy


def _api(r: dict) -> RutynaApi:
    """Zadanie dla okna aplikacji. Okno widzi właściciel tego komputera, więc plików z wyniku zadania innej osoby (nazw
    ani kluczy do otwarcia) tu nie ma; ona widzi je na swojej liście w rozmowie."""
    from openkamil.ludzki_tekst import ludzki
    from openkamil.zgody import _jest_wlascicielem

    kto = _kto(r)
    r = {**r, "tresc": ludzki(kto, r["tresc"]), "nazwa": ludzki(kto, r["nazwa"])}
    if r["kanal"] != "aplikacja" and not _jest_wlascicielem(kto):
        r = {**r, "ostatnie_pliki": []}
    if r.get("program") == "wysylka" and not r["aktywna"] and not r["zrobione"]:
        from openkamil import wysylka_pozniej

        r = {**r, "nastepna": wysylka_pozniej.zapisana_pora(r["id"])}
    return RutynaApi(**r, kopiowalne=kopie.kopiowalne(r["id"]))


def _jedna(id_: int) -> RutynaApi:
    r = rutyny.jedna(id_)
    if r is None:
        raise HTTPException(404, NIE_MA)
    return _api(r)


@router.get("", response_model=list[RutynaApi])
def lista():
    return [_api(r) for r in rutyny.lista()]


def _zdaniem(e: Exception) -> str:
    return f"{str(e)[:1].upper()}{str(e)[1:]}."


def _pliki(klucze: list[str]) -> list[Path]:
    from openkamil import pliki_zlecen

    try:
        return pliki_zadania.sprawdz(pliki_zlecen.sciezka(k) for k in klucze)
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None
    except BladPamieci as e:
        raise HTTPException(422, _zdaniem(e)) from e


# Dopiski, które pole może mieć z listy albo z odpowiedzi Kamila, a które nie są częścią pory ani końca.
_DOPISKI = re.compile(
    r",\s*przerwa(?: od \d\d\.\d\d)? \(wraca \d\d\.\d\d\)|,\s*on a break(?: from \d+ \w+)? \(back \d+ \w+\)"
    r"|,?\s*potem samo się zatrzyma|,?\s*(?:and )?then it (?:will )?stops?(?: by itself| on its own)?",
    re.I,
)
_ZAKONCZONE = re.compile(r",\s*(?:zakończone|finished)\b", re.I)
_OSTATNI_RAZ = re.compile(r"\b(jeszcze 1 raz|1 more time)\b", re.I)  # „raz” i “time” to dla `koniec` nie liczba razy


def _bez_zmian(kiedy: str, pokazane: str) -> bool:
    """W polu stoi dokładnie to, co okno samo w nie wpisało (po polsku albo po angielsku)."""

    def klucz(t: str) -> str:
        return " ".join(t.split()).strip(" .,").casefold()

    return klucz(kiedy) in (klucz(pokazane), klucz(jezyk_okna.pora(pokazane) or pokazane))


def _pora(kiedy: str, strefa: str, stara: Pora | None = None) -> Pora:
    """Stała pora („codziennie o 9”, także z końcem: „do 31 stycznia”, „10 razy”) albo jednorazowy termin („jutro o 10”,
    „za 15 minut”). `stara`: obecna pora zmienianego zadania. Pole pokazuje całą porę razem z końcem, więc jego treść
    to cała prawda: skasowany koniec znika."""
    kiedy = _DOPISKI.sub("", kiedy)
    zakonczone = _ZAKONCZONE.search(kiedy) is not None
    kiedy = _OSTATNI_RAZ.sub(
        lambda m: f"{m[1]}{'y' if m[1].lower().endswith('raz') else 's'}", _ZAKONCZONE.sub("", kiedy)
    )
    konce = koniec.znajdz(kiedy)
    bez_konca = koniec.usun(kiedy)
    teraz = rutyny._teraz()
    dzis = teraz.astimezone(strefa_tz(strefa)).date()
    if konce and not bez_konca.strip() and stara is not None and not stara.jednorazowa:
        pora = stara  # „do 31 stycznia” w polu pory: zmienia się sam koniec
    else:
        pora = godziny_zadania.z_opisu(bez_konca) or rozpoznaj(bez_konca) or termin(bez_konca, teraz, strefa)
        if pora is not None:
            if nieuzyte.sprawdz((bez_konca,), pora):
                raise HTTPException(422, NIEPELNA_PORA.format(pora.opis()))
            pora = poczatek.z_poczatkiem(pora, bez_konca, dzis)
    if pora is None:
        raise HTTPException(422, NIE_ROZUMIEM_PORY)
    if pora.jednorazowa:
        return pora
    # Dnia początku, który już minął, pole nie pokazuje, więc człowiek go nie skasował.
    if stara is not None and not pora.od and stara.od and date.fromisoformat(stara.od) <= dzis:
        pora = replace(pora, od=stara.od)
    if not konce:  # „zakończone” to dopisek o końcu: dopóki stoi w polu, koniec zostaje
        return (
            replace(pora, do=stara.do, razy=stara.razy)
            if zakonczone and stara is not None
            else replace(pora, do="", razy=0)
        )
    pierwszy = pora.nastepna(teraz, strefa).astimezone(strefa_tz(strefa)).date()
    if (wynik := konce[-1].zapis(pierwszy, dzis)) is None:
        raise HTTPException(422, NIE_ROZUMIEM_KONCA)
    if wynik[0] and date.fromisoformat(wynik[0]) < pierwszy:
        raise HTTPException(422, f"{rutyny.PRZED_KONCEM_NIC[:1].upper()}{rutyny.PRZED_KONCEM_NIC[1:]}.")
    return replace(pora, do=wynik[0], razy=wynik[1])


@router.get("/kanaly", response_model=list[KanalApi])
def kanaly():
    """Kanały Slacka, na których jest Kamil: do wyboru przy zadaniu dla zespołu."""
    from openkamil.kanaly import slack_wpis

    if (slack := _wlasciciel_w_slacku()) is None:
        return []
    return [KanalApi(id=k["id"], nazwa=k["name"]) for k in slack_wpis.kanaly_kamila(slack[0])]


@router.get("/mozliwosci", response_model=MozliwosciApi)
def mozliwosci():
    return MozliwosciApi(przed_spotkaniem=spotkania_okno.dostepne())


def _warunek(o: Obserwuj) -> dict:
    """Warunek z formularza. Właściciel wpisał go sam w oknie aplikacji, więc adres nie musi stać w rozmowie."""
    from openkamil.rutyny import narzedzia_rutyn as nr

    if o.rodzaj == "strona":
        try:
            return {"rodzaj": "strona", "adres": nr.pelny_adres(o.adres or "")}
        except BladPamieci as e:
            raise HTTPException(422, f"{str(e)[:1].upper()}{str(e)[1:]}.") from e
    if o.rodzaj == "plik":
        sciezka = Path((o.sciezka or "").strip().strip("'\"")).expanduser()
        if not (o.sciezka or "").strip() or not sciezka.is_absolute():
            raise HTTPException(422, ZLA_SCIEZKA_WINDOWS if sys.platform == "win32" else ZLA_SCIEZKA)
        if not sciezka.exists():
            raise HTTPException(422, tu(f"Nie ma pliku ani folderu {sciezka} na tym komputerze. Sprawdź, gdzie leży."))
        return {"rodzaj": "plik", "sciezka": str(sciezka), "wskazany": True}
    from openkamil.poczta import konta

    try:
        konta.konto(None)
    except BladPamieci as e:
        raise HTTPException(409, BEZ_POCZTY) from e
    pola = {k: " ".join((getattr(o, k) or "").split()) for k in ("od", "temat")}
    return {"rodzaj": "poczta", **{k: v for k, v in pola.items() if v}, **warunki.kilka_skrzynek()}


@router.get("/wiadomosci", response_model=list[WiadomoscApi])
def wiadomosci():
    """Wyniki i przypomnienia, których aplikacja jeszcze nie pokazała (przeżywają restart i zamknięte okno)."""
    from openkamil import pliki_zlecen
    from openkamil.ai.api import _prosba_api, _szkice_api
    from openkamil.ludzki_tekst import ludzki

    return [
        WiadomoscApi(
            **{k: v for k, v in w.items() if k not in ("tytul", "tekst", "pliki", "szkice", "prosby")},
            tytul=ludzki(None, w["tytul"]),
            tekst=ludzki(None, w["tekst"], narzedzia=False),
            pliki=[PlikNaDysku(**o) for p in w["pliki"] if (o := pliki_zlecen.opis(p))],
            szkice=_szkice_api(w["szkice"]),
            prosby=[pa for i in w["prosby"] if (pa := _prosba_api(i)) is not None],
        )
        for w in aplikacja.nieodebrane()
    ]


@router.post("/wiadomosci/odebrane", dependencies=[Depends(_z_okna_aplikacji)])
def wiadomosci_odebrane(o: Odebrane):
    return {"odebrane": aplikacja.odebrane(o.ids)}


def _zachowaj(id_: int, pliki: list[Path]) -> None:
    try:
        pliki_zadania.zachowaj(id_, pliki)
    except BladPamieci as e:
        raise HTTPException(422, _zdaniem(e)) from e


@router.post("/{id_}/pliki", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
async def dodaj_plik(id_: int, request: Request, nazwa: Annotated[str, Query(min_length=1, max_length=200)]):
    """Plik do każdego uruchomienia: surowa treść w ciele żądania, jak przy zleceniu. Ta sama nazwa podmienia plik."""
    from openkamil import pliki as pl

    if await run_in_threadpool(rutyny.jedna, id_) is None:
        raise HTTPException(404, NIE_MA)
    tresc = bytearray()
    async for kawalek in request.stream():
        tresc += kawalek
        if len(tresc) > pl.MAX_Z_ROZMOWY:
            break  # powie o tym `dodaj`
    try:
        await run_in_threadpool(pliki_zadania.dodaj, id_, nazwa, bytes(tresc))
    except BladPamieci as e:
        raise HTTPException(422, _zdaniem(e)) from e
    return await run_in_threadpool(_jedna, id_)


@router.post("/{id_}/pliki/usun", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
def usun_plik(id_: int, nazwa: Annotated[str, Query(min_length=1, max_length=200)]):
    pliki_zadania.usun_plik(id_, nazwa)  # drugie kliknięcie: pliku już nie ma, o to chodziło
    return _jedna(id_)


@router.post("/{id_}/pliki/do-zlecenia", response_model=PlikZlecenia, dependencies=[Depends(_z_okna_aplikacji)])
def plik_do_zlecenia(
    id_: int,
    nazwa: Annotated[str, Query(min_length=1, max_length=200)],
    zlecenie: Annotated[str, Query(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
):
    """„Uruchom teraz” robi zadanie w nowej rozmowie: ona też dostaje jego plik."""
    from openkamil import pliki_zlecen

    if (p := pliki_zadania.plik(id_, nazwa)) is None:
        raise HTTPException(404, NIE_MA_PLIKU)
    try:
        cel = pliki_zlecen.zapisz(zlecenie, p.name, p.read_bytes())
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None
    return PlikZlecenia(nazwa=cel.name, rozmiar=cel.stat().st_size, klucz=pliki_zlecen.klucz(cel))


@router.post("", response_model=RutynaApi, status_code=201, dependencies=[Depends(_z_okna_aplikacji)])
def nowa(n: NowaRutyna):
    """Rutyna z formularza albo gotowa, z aplikacji. Wynik idzie do właściciela (prywatnie w Slacku, mailem na jego
    własną skrzynkę albo w aplikacji), więc zgoda nie jest potrzebna, albo na wybrany kanał: wtedy kliknięcie
    właściciela zapisuje zgodę na te wpisy."""
    from openkamil.rutyny import narzedzia_rutyn as nr
    from openkamil.rutyny import zgody_rutyn

    slack = _wlasciciel_w_slacku()
    gdzie = n.gdzie or ("dm" if slack is not None else "aplikacja")
    if gdzie == "dm" and slack is None:
        raise HTTPException(409, BEZ_WLASCICIELA)
    if gdzie == "kanal" and slack is None:
        raise HTTPException(409, BEZ_SLACKA_NA_KANAL)
    tresc = rutyny.w_wierszach(n.tresc)
    nazwa = " ".join((n.nazwa or "").split()) or None
    kanal_nazwa = None
    if gdzie == "kanal":
        team, osoba = slack
        kanal_nazwa = _nazwa_kanalu(team, osoba, n.kanal)
        miejsce = rutyny.Gdzie("slack", team, n.kanal, False)
        strefa = nr._strefa(nr._kanal("slack"), osoba)
    elif slack is not None and gdzie != "aplikacja":
        team, osoba = slack
        kanal = nr._kanal("slack")
        miejsce = rutyny.Gdzie("slack", team, zgody_rutyn.rozmowa_prywatna(kanal, "slack", osoba) or osoba, True)
        strefa = nr._strefa(kanal, osoba)
    else:  # bez Slacka: wynik (także mail, gdy czeka na zgodę) w aplikacji
        osoba = aplikacja.WLASCICIEL
        miejsce = rutyny.Gdzie(aplikacja.KANAL, "", aplikacja.ROZMOWA, True)
        strefa = strefa_komputera()
    # Bez podłączonej skrzynki maile robi samo zadanie na stronie poczty w przeglądarce Kamila.
    na_stronie = poczta_na_stronie.wlaczona()
    nowe_maile = bool(na_stronie and n.obserwuj and n.obserwuj.rodzaj == "poczta")
    od, temat = (" ".join((x or "").split()) for x in (n.obserwuj.od, n.obserwuj.temat)) if nowe_maile else ("", "")
    if nowe_maile:
        warunek = poczta_na_stronie.warunek(od, temat)
    else:
        warunek = _warunek(n.obserwuj) if n.obserwuj else None
    if n.minut_przed is not None:
        if warunek or nowe_maile:
            raise HTTPException(422, spotkania_okno.JEDNO_NARAZ)
        if gdzie == "kanal":
            raise HTTPException(422, spotkania_okno.TYLKO_DLA_CIEBIE)
        warunek = spotkania_okno.warunek(n.minut_przed)
    pliki = _pliki(n.pliki)
    kiedy = "" if n.minut_przed is not None else (n.kiedy or "").strip()
    if nowe_maile and not warunek and not kiedy:
        pora = Pora(CO_MINUT, co=poczta_na_stronie.CO_ILE_MINUT)
    elif warunek and not kiedy:
        pora = Pora(CO_MINUT, co=nr.CO_ILE_SPRAWDZAC)
    else:
        pora = _pora(kiedy, strefa)
        if (warunek or nowe_maile) and pora.jednorazowa:
            raise HTTPException(422, OBSERWUJE_STALE)
    przypomnienie = n.przypomnienie and pora.jednorazowa
    zadanie = tresc
    if nowe_maile:
        zadanie = poczta_na_stronie.nowy_mail(tresc, od, temat)
    if mailem_ze_strony := gdzie == "mail" and na_stronie:
        zadanie, przypomnienie = poczta_na_stronie.wynik_mailem(zadanie), False
        mail = ()
    else:
        mail = (_skrzynka_wlasciciela(f"{miejsce.kanal}:{miejsce.zespol}:{osoba}"),) if gdzie == "mail" else ()
    try:
        jest = nr.juz_jest(miejsce.kanal, miejsce.zespol, osoba, miejsce.rozmowa, pora, zadanie, mail, warunek)
        if jest is not None:
            if pliki:
                _zachowaj(jest["id"], pliki)
            if kanal_nazwa:
                _zgoda_na_kanal(jest["id"], miejsce.zespol, osoba, miejsce.rozmowa, tresc)
            return _jedna(jest["id"])
    except BladPamieci as e:
        raise HTTPException(422, f"Za dużo stałych zadań: {e}.") from e
    jego = slowa_rozmow.z_rozmowy(n.zlecenie, tresc)
    try:
        id_ = rutyny.zaloz(
            wlasciciel=osoba,
            gdzie=miejsce,
            tresc=zadanie,
            pora=pora,
            nazwa=nazwa or (rutyny.nazwa_z_tresci(tresc) if zadanie != tresc else None),
            strefa=strefa,
            mail=mail,
            przypomnienie=przypomnienie,
            slowa=jego,
            warunek=warunek,
        )
    except warunki.BladWarunku as e:  # np. literówka w adresie albo brak skrzynki: tekst mówi, co zrobić
        if n.minut_przed is not None:
            raise spotkania_okno.nie_odczytal(e) from e
        raise HTTPException(422, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, NIE_ROZUMIEM_PORY) from e
    if jego:
        zrodla_zalozenia.napisane_przez_osobe(id_)
    if pliki:
        try:
            _zachowaj(id_, pliki)
        except HTTPException:  # brak miejsca: nie zostawiamy zadania, które nie ma z czego pracować
            rutyny.usun(id_)
            raise
    if kanal_nazwa:
        _zgoda_na_kanal(id_, miejsce.zespol, osoba, miejsce.rozmowa, tresc)
    r = _jedna(id_)
    if warunek and not nowe_maile:
        return r  # aplikacja sama mówi, co Kamil obserwuje (po polsku albo po angielsku)
    if kanal_nazwa:
        r.potwierdzenie = (
            f"{pora.opis()[:1].upper()}{pora.opis()[1:]} napiszę na #{kanal_nazwa} bez pytania: „{r.nazwa}”. "
            "Zmienisz to w Zaplanowanych."
        )
    elif miejsce.kanal == aplikacja.KANAL and not mail:
        r.potwierdzenie = (
            f"{pora.opis()[:1].upper()}{pora.opis()[1:]} "
            f"{'przypomnę' if przypomnienie else 'zrobię to i dam wynik'} tutaj w aplikacji, z powiadomieniem."
        )
    else:
        co = zgody_rutyn.co_przyjdzie(nazwa, przypomnienie)
        r.potwierdzenie = zgody_rutyn.potwierdzenie(pora.opis(), co, True, mail=mail, wlasne=bool(mail))
    if nowe_maile:
        r.potwierdzenie = f"{r.potwierdzenie} {poczta_na_stronie.OSOBIE_NOWE}{poczta_na_stronie.o_kartach()}"
        r.potwierdzenie += proba_reguly.dla_osoby(od, temat, tresc=False)
    if mailem_ze_strony:
        r.potwierdzenie = f"{r.potwierdzenie} {poczta_na_stronie.OSOBIE}"
    return r


@router.post("/{id_}/wstrzymaj", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
def wstrzymaj(id_: int):
    if not rutyny.wstrzymaj(id_):
        raise HTTPException(404, NIE_MA)
    return _jedna(id_)


@router.post("/{id_}/wznow", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
def wznow(id_: int):
    try:
        ok = rutyny.wznow(id_)
    except ValueError as e:
        raise HTTPException(422, f"{str(e)[:1].upper()}{str(e)[1:]}.") from e
    if not ok:
        raise HTTPException(404, NIE_MA)
    return _jedna(id_)


@router.post("/{id_}/wyslij-teraz", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
def wyslij_teraz(id_: int):
    """Zatwierdzona wiadomość nie czeka na swoją porę."""
    from openkamil import wysylka_pozniej

    try:
        ok = wysylka_pozniej.wyslij_teraz(id_)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if not ok:
        raise HTTPException(404, NIE_MA)
    return _jedna(id_)


@router.patch("/{id_}", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
@router.post("/{id_}/zmien", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
def zmien(id_: int, z: ZmianaRutyny):
    pora = None
    try:
        r = rutyny.jedna(id_) or {}
        if z.kiedy is not None and z.kiedy.strip() and not _bez_zmian(z.kiedy, r.get("kiedy") or ""):
            if r.get("przed_spotkaniem"):
                if (minut := przed_spotkaniem.minuty(z.kiedy)) is None:
                    raise ValueError(przed_spotkaniem.BEZ_STALEJ_PORY)
                rutyny.zmien_ile_wczesniej(id_, None, minut)
            else:
                pora = _pora(z.kiedy, r.get("strefa") or strefa_komputera(), rutyny.pora_zadania(id_))
        tresc, nazwa = _z_kodami(r, "tresc", z.tresc), _z_kodami(r, "nazwa", z.nazwa)
        ok = rutyny.zmien(id_, pora=pora, tresc=tresc, nazwa=nazwa, slowa=tresc or "")
    except ValueError as e:
        raise HTTPException(422, f"{str(e)[:1].upper()}{str(e)[1:]}.") from e
    if not ok:
        raise HTTPException(404, NIE_MA)
    return _jedna(id_)


@router.delete("/{id_}", dependencies=[Depends(_z_okna_aplikacji)])
def usun(id_: int):
    """`cofnij`: znak dla „Cofnij” (/przywroc), ważny godzinę. Bez niego zadania nie da się przywrócić."""
    zdjete: list = []
    znak = kopie.odloz(id_)
    if not rutyny.usun(id_, zdjete=zdjete):
        cofanie.zapomnij(znak)
        raise HTTPException(404, NIE_MA)
    return {"ok": True, "wycofane": len(zdjete), "cofnij": znak}


class Znak(BaseModel):
    znak: str = Field(min_length=32, max_length=32)


class PrzywroconaRutyna(RutynaApi):
    pyta_od_nowa: bool = False  # zadanie miało zgodę na wysyłanie; ta nie wraca, więc Kamil zapyta


@router.post("/przywroc", response_model=PrzywroconaRutyna, dependencies=[Depends(_z_okna_aplikacji)])
def przywroc(z: Znak):
    if (w := kopie.przywroc(z.znak)) is None:
        raise HTTPException(410, ZA_POZNO)
    return PrzywroconaRutyna(**_jedna(w[0]).model_dump(), pyta_od_nowa=w[1])


@router.post("/{id_}/kopia", response_model=RutynaApi, dependencies=[Depends(_z_okna_aplikacji)])
def kopia(id_: int, request: Request):
    """„Zrób kopię”: takie samo zadanie, wstrzymane, do przerobienia."""
    en = (request.headers.get("accept-language") or "").lower().startswith("en")
    _jedna(id_)
    try:
        nowe = kopie.kopia(id_, "Copy: {}" if en else "Kopia: {}")
    except BladPamieci as e:
        raise HTTPException(507, f"{str(e)[:1].upper()}{str(e)[1:]}.") from e
    if nowe is None:
        raise HTTPException(409, BEZ_KOPII)
    return _jedna(nowe)
