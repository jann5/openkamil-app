"""Dane osoby: profil konta, „Wyloguj” i „Usuń moje dane” (Ustawienia › Konto).

Na tym komputerze osobą jest właściciel: aplikacja i jego konta w Slacku i Teams (`pamiec_md.wlasciciel`).

„Usuń moje dane” usuwa: prywatną pamięć i prywatne instrukcje (z historią zmian i źródłami), prywatne listy i
panele, rozmowy (wątki, które Kamil prowadził dla tej osoby, i jej wiadomości w innych wątkach), zlecenia z kolejki, wiadomości w aplikacji, stałe
zadania, szkice, stałe zgody i własne adresy, pliki zleceń i własny folder roboczy Kamila, konta AI (wylogowanie
u dostawcy), połączenie z Microsoft Teams, skrzynki pocztowe, podłączone aplikacje, bazy i źródła wiedzy, hasła w sejfie Kamila, logowania we
wszystkich przeglądarkach Kamila i profil konta.

Żywe tablice, które ta osoba wystawiła w Slacku, przestają się odświeżać: treść z jej prywatnych list znika z wiadomości.

Zostaje wiedza zespołu: wspólna pamięć, instrukcje i listy zespołu, profil firmy, cennik, powiązania (klienci, projekty),
foldery robocze zespołów i dziennik działań bez pytania (kto co zrobił w czyim imieniu, bez treści rozmów).

„Wyloguj” wylogowuje wszystkie konta AI na tym komputerze i czyści profil konta. Pamięć i rozmowy zostają.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select

from openkamil import (
    instrukcja_kanalu,
    jezyk_wybrany,
    kontakt_z_plikow,
    listy,
    nastepny_krok,
    pamiec_wlasne,
    panele,
    pierwsze_zadanie,
    przypomnienia_listy,
    slowa_rozmow,
    specjalisci,
    tablica,
    uczenie_sposob,
    wazny_mail,
    wpisy,
    zadania_osob,
    zbieranie,
)
from openkamil.ai.api import tylko_lokalnie
from openkamil.config import ustawienia
from openkamil.db.modele import (
    DecyzjaZgody,
    DostepFaktu,
    Fakt,
    FaktEncja,
    MiejsceTeams,
    PlikProcedury,
    Procedura,
    ProwadzonyWatek,
    RozmowaAplikacji,
    Rutyna,
    Szkic,
    WersjaFaktu,
    WersjaProcedury,
    WiadomoscAplikacji,
    WiadomoscTeams,
    WlasnyAdres,
    ZdarzenieRozmowy,
    ZgodaStala,
    ZlecenieWKolejce,
    ZrodloFaktu,
)
from openkamil.kanaly import teams_historia
from openkamil.kolejka import PRACUJE
from openkamil.pamiec_api import z_okna
from openkamil.szkice import ODRZUCONY

log = logging.getLogger(__name__)

PLIK_KONTA = "konto.json"
POLA_KONTA = ("imie", "email", "firma")
WLASNY_FOLDER = "wlasne"  # komputer.katalog(None): folder roboczy Kamila poza zespołem


# --- profil konta -----------------------------------------------------------------------------------------------------
def _plik_konta() -> Path:
    return ustawienia().katalog_danych / PLIK_KONTA


def konto() -> dict[str, str]:
    try:
        d = json.loads(_plik_konta().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {k: str(d.get(k) or "") for k in POLA_KONTA}


def zapisz_konto(**pola: str | None) -> dict[str, str]:
    d = konto()
    for k in POLA_KONTA:
        if pola.get(k) is not None:
            d[k] = " ".join(str(pola[k]).split())[:160]
    p = _plik_konta()
    p.parent.mkdir(parents=True, exist_ok=True)
    tymczasowy = p.with_suffix(".tmp")
    fd = os.open(tymczasowy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    tymczasowy.replace(p)
    return d


# --- kto jest „mną” ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Ja:
    osoby: tuple[str, ...]  # klucze pamięci: "wlasciciel", "slack:T1:U1"
    w_komunikatorach: tuple[tuple[str, str, str], ...]  # (kanał, zespół, identyfikator osoby)


def ja() -> Ja:
    from openkamil import pamiec_md

    osoby = tuple(dict.fromkeys(g.osoba for g in pamiec_md.wlasciciel()))
    wk = []
    for o in osoby:
        kanal, zespol, kto = (o.split(":", 2) + ["", ""])[:3]  # osoba w Teams ma dwukropek: teams:<tenant>:29:…
        if kanal and zespol and kto:
            wk.append((kanal, zespol, kto))
    return Ja(osoby, tuple(wk))


# --- „Usuń moje dane” -------------------------------------------------------------------------------------------------
@dataclass
class Usuniete:
    fakty: int = 0
    instrukcje: int = 0
    listy: int = 0  # prywatne listy, które Kamil prowadził (listy.py)
    panele: int = 0  # prywatne panele (panele.py)
    specjalisci: int = 0  # specjaliści tylko tej osoby (specjalisci.py)
    watki: int = 0
    wiadomosci_w_rozmowach: int = 0
    wiadomosci_teams: int = 0  # historia rozmów Teams (kanaly/teams_historia.py)
    zlecenia: int = 0
    wiadomosci_w_aplikacji: int = 0
    rozmowy_w_aplikacji: int = 0  # wątki z listy w oknie aplikacji (rozmowy_aplikacji.py)
    stale_zadania: int = 0
    szkice: int = 0
    zgody: int = 0
    pliki: int = 0
    konta_ai: int = 0
    polaczenia: int = 0
    powiadomienia: int = 0
    sejf: bool = False
    przegladarki: int = 0  # profile okien przeglądarki poza aplikacją (sesje w aplikacji czyści ona sama)
    nie_udalo_sie: list[str] = field(default_factory=list)


def _usun_baze(kto: Ja, u: Usuniete) -> None:
    from openkamil import rozmowy_aplikacji
    from openkamil.rutyny import aplikacja

    osoby = kto.osoby
    with rozmowy_aplikacji.usuwanie_wszystkich() as s:
        ids = s.scalars(select(Fakt.id).where(Fakt.zakres == "osoba", Fakt.klucz.in_(osoby))).all()
        for model in (WersjaFaktu, ZrodloFaktu, FaktEncja, DostepFaktu):
            s.execute(delete(model).where(model.fakt.in_(ids)))
        pamiec_wlasne.usun(s, pamiec_wlasne.FAKT, ids)
        # Stare wersje faktów, które ktoś potem udostępnił zespołowi: prywatny tekst sprzed udostępnienia też znika.
        s.execute(delete(WersjaFaktu).where(WersjaFaktu.zakres == "osoba", WersjaFaktu.klucz.in_(osoby)))
        s.execute(delete(DostepFaktu).where(DostepFaktu.osoba.in_(osoby)))
        u.fakty = int(s.execute(delete(Fakt).where(Fakt.id.in_(ids))).rowcount or 0)

        pids = s.scalars(select(Procedura.id).where(Procedura.zakres == "osoba", Procedura.klucz.in_(osoby))).all()
        s.execute(delete(WersjaProcedury).where(WersjaProcedury.procedura.in_(pids)))
        s.execute(delete(PlikProcedury).where(PlikProcedury.procedura.in_(pids)))
        pamiec_wlasne.usun(s, pamiec_wlasne.PROCEDURA, pids)
        u.instrukcje = int(s.execute(delete(Procedura).where(Procedura.id.in_(pids))).rowcount or 0)

        u.listy = listy.usun_osoby(s, osoby)
        u.panele = panele.usun_osoby(s, osoby)
        kontakt_z_plikow.usun_osoby(s, osoby)
        u.specjalisci = specjalisci.usun_osoby(s, osoby)

        for kanal, zespol, osoba in kto.w_komunikatorach:
            zbieranie.usun_osoby(s, kanal, zespol, osoba)
            tablica.usun_osoby(s, kanal, zespol, osoba)
            if kanal == "slack":
                instrukcja_kanalu.usun_osoby(s, zespol, osoba)
                zadania_osob.usun_osoby(s, zespol, osoba)
            przypomnienia_listy.usun_osoby(s, kanal, zespol, osoba)
            watki = s.execute(
                select(ProwadzonyWatek.rozmowa, ProwadzonyWatek.watek).where(
                    ProwadzonyWatek.kanal == kanal,
                    ProwadzonyWatek.zespol == zespol,
                    ProwadzonyWatek.zlecajacy == osoba,
                )
            ).all()
            for rozmowa, watek in watki:
                miejsce = (
                    ZdarzenieRozmowy.kanal == kanal,
                    ZdarzenieRozmowy.zespol == zespol,
                    ZdarzenieRozmowy.rozmowa == rozmowa,
                    ZdarzenieRozmowy.watek == watek,
                )
                s.execute(delete(ZdarzenieRozmowy).where(*miejsce))
            u.watki += len(watki)
            s.execute(
                delete(ProwadzonyWatek).where(
                    ProwadzonyWatek.kanal == kanal,
                    ProwadzonyWatek.zespol == zespol,
                    ProwadzonyWatek.zlecajacy == osoba,
                )
            )
            # Jej wiadomości w wątkach innych osób (wspólny kanał): reszta rozmowy zostaje.
            u.wiadomosci_w_rozmowach += int(
                s.execute(
                    delete(ZdarzenieRozmowy).where(
                        ZdarzenieRozmowy.kanal == kanal,
                        ZdarzenieRozmowy.zespol == zespol,
                        ZdarzenieRozmowy.autor == osoba,
                    )
                ).rowcount
                or 0
            )

            if kanal == "teams":  # jej wiadomości z historii Teams; miejsca bez wiadomości też znikają
                u.wiadomosci_teams += int(
                    s.execute(
                        delete(WiadomoscTeams).where(WiadomoscTeams.zespol == zespol, WiadomoscTeams.autor == osoba)
                    ).rowcount
                    or 0
                )
        if u.wiadomosci_teams:
            s.execute(
                delete(MiejsceTeams).where(
                    MiejsceTeams.rodzaj != teams_historia.ZESPOL,  # nazwy zespołów nie mają wiadomości z założenia
                    MiejsceTeams.rozmowa.not_in(select(WiadomoscTeams.rozmowa).distinct()),
                )
            )

        # Kamil na tym komputerze pracuje tylko dla właściciela: wszystkie zlecenia są jego (oprócz trwającego).
        u.zlecenia = int(s.execute(delete(ZlecenieWKolejce).where(ZlecenieWKolejce.stan != PRACUJE)).rowcount or 0)
        u.wiadomosci_w_aplikacji = int(s.execute(delete(WiadomoscAplikacji)).rowcount or 0)
        u.rozmowy_w_aplikacji = int(s.execute(delete(RozmowaAplikacji)).rowcount or 0)
        slowa_rozmow.usun_wszystkie(s)
        wlasciciele = [aplikacja.WLASCICIEL, *(o for _, _, o in kto.w_komunikatorach)]
        u.stale_zadania = int(s.execute(delete(Rutyna).where(Rutyna.wlasciciel.in_(wlasciciele))).rowcount or 0)
        ostatni = s.scalar(select(func.max(Szkic.id)))
        u.szkice = int(s.execute(delete(Szkic).where(or_(Szkic.kto.in_(osoby), Szkic.osoba.in_(osoby)))).rowcount or 0)
        if ostatni is not None and s.scalar(select(func.max(Szkic.id))) != ostatni:
            # SQLite dałby nowej karcie numer usuniętej, a przyciski starych kart zostają w Slacku i Telegramie: klik
            # w dawną kartę zatwierdziłby coś innego. Pusty wiersz bez treści i bez osoby trzyma numer.
            puste = dict.fromkeys(("kto", "osoba", "narzedzie", "tytul", "podglad"), "")
            s.add(Szkic(id=ostatni, argumenty="{}", stan=ODRZUCONY, **puste))
        u.zgody = int(s.execute(delete(ZgodaStala).where(ZgodaStala.kto.in_(osoby))).rowcount or 0)
        s.execute(delete(DecyzjaZgody).where(DecyzjaZgody.kto.in_(osoby)))
        s.execute(delete(WlasnyAdres).where(WlasnyAdres.kto.in_(osoby)))
        wpisy.usun_osob(s, set(osoby))
        uczenie_sposob.usun_osob(s, set(osoby))
        jezyk_wybrany.usun_osob(s, [":".join(o) for o in kto.w_komunikatorach])
        w_komunikatorach = {osoba for _, _, osoba in kto.w_komunikatorach}
        nastepny_krok.usun_osob(s, w_komunikatorach)
        pierwsze_zadanie.usun_osob(s, w_komunikatorach)
        wazny_mail.usun_osob(s, w_komunikatorach)


def _pozegnaj_tablice(u: Usuniete) -> None:
    """Tablice tej osoby stoją jeszcze w Slacku: treść z jej prywatnych list znika, a lista zespołu dostaje dopisek."""
    try:
        czeka = tablica.pozegnaj_usuniete()
    except Exception:  # noqa: BLE001
        log.warning("usuń moje dane: tablice", exc_info=True)
        czeka = 1
    if czeka:
        u.nie_udalo_sie.append("tablice w Slacku (Kamil spróbuje jeszcze sam)")


def _usun_pliki(u: Usuniete) -> None:
    from openkamil import (
        historia_pracy,
        karty_po_restarcie,
        odebrane_zdarzenia,
        pliki_foldery,
        pliki_usuniete,
        pliki_zachowane,
        przeczytane,
    )
    from openkamil.kanaly import pamiec_plikow, slack_odebrane
    from openkamil.projekty import rejestr, wersje
    from openkamil.przechowywanie import CZEKAJACE_NA_ZGODE, KATALOGI_PLIKOW

    pamiec_plikow.zapomnij_wszystko()
    slack_odebrane.zapomnij()
    odebrane_zdarzenia.zapomnij()
    przeczytane.zapomnij()
    historia_pracy.zapomnij()
    karty_po_restarcie.zapomnij_okno()
    korzen = ustawienia().katalog_danych
    # „wyzwalacze”: zapisany tekst stron, które ta osoba kazała obserwować.
    foldery = (*KATALOGI_PLIKOW, *CZEKAJACE_NA_ZGODE, pliki_usuniete.KATALOG, "wyzwalacze")
    # Foldery rozmów prywatnych i zamkniętych (z kropką w nazwie): Kamil na tym komputerze pracuje tylko dla właściciela.
    # Strony i aplikacje zespołu też mają kropkę w nazwie folderu, ale należą do zespołu i zostają.
    prywatne = [
        f
        for f in sorted((korzen / "komputer").glob("*.*"))
        if not wersje.folder_wspolnego(f.name) or f.name.startswith(f"{WLASNY_FOLDER}.")
    ]
    wlasne = [korzen / "komputer" / WLASNY_FOLDER, *prywatne]
    znikaja = {f.resolve() for f in wlasne}
    for x in rejestr.wszystkie():
        if x.praca in znikaja:
            try:
                wersje.zapomnij(x)
            except OSError:
                log.warning("usuń moje dane: projekt %s", x.id, exc_info=True)
                u.nie_udalo_sie.append(x.nazwa)
    spisy = (pliki_zachowane.PLIK, pliki_foldery.PLIK, karty_po_restarcie.PLIK_OKNA, PLIK_KONTA)
    for p in [*(korzen / n for n in foldery), *wlasne, *(korzen / n for n in spisy)]:
        if not p.exists():
            continue
        try:
            if p.is_dir():
                u.pliki += sum(1 for q in p.rglob("*") if q.is_file())
                shutil.rmtree(p)
            else:
                p.unlink()
        except OSError:
            log.warning("usuń moje dane: %s", p.name, exc_info=True)
            u.nie_udalo_sie.append(p.name)


def _wyloguj_ai(usun: bool) -> tuple[int, list[str]]:
    from openkamil.ai.api import usluga

    n, bledy = 0, []
    us = usluga()
    for k in us.konta():
        try:
            us.wyloguj(k["dostawca"], k.get("konto"), usun)
            n += 1
        except Exception:  # noqa: BLE001  (pozostałe konta i tak wylogowujemy)
            log.warning("wylogowanie konta AI %s", k.get("dostawca"), exc_info=True)
            bledy.append(f"konto AI {k.get('dostawca')}")
    return n, bledy


def _odlacz_polaczenia(u: Usuniete) -> None:
    def proba(co: str, f) -> None:  # noqa: ANN001
        try:
            f()
            u.polaczenia += 1
        except Exception:  # noqa: BLE001
            log.warning("usuń moje dane: %s", co, exc_info=True)
            u.nie_udalo_sie.append(co)

    from openkamil import kalendarz_adres
    from openkamil.aplikacje import rdzen
    from openkamil.bazy.polaczenia import bazy
    from openkamil.ekran import kalendarz_komputera
    from openkamil.kanaly.email_kanal import email_kanal
    from openkamil.kanaly.teams_centrala import teams_centrala
    from openkamil.poczta import konta as poczta
    from openkamil.wiedza import obsidian, uslugi

    proba("e-mail jako kanał Kamila", email_kanal().odlacz_calkiem)
    if teams_centrala().tozsamosc() is not None:
        proba("Microsoft Teams", teams_centrala().odlacz)
    for a in rdzen.lista():
        proba(f"aplikacja {a.get('nazwa') or a.get('id')}", lambda a=a: rdzen.odlacz(a["id"]))
    if kalendarz_adres.sa():
        proba("kalendarze", kalendarz_adres.usun_wszystko)
    if kalendarz_komputera.sa():
        proba("terminy z kalendarza komputera", kalendarz_komputera.usun_wszystko)
    for b in bazy().lista():
        proba("baza danych", lambda b=b: bazy().usun(b.id))
    for k in poczta.lista(None):
        proba(f"skrzynka {k.adres}", lambda k=k: poczta.usun(k.id))
    for id_ in uslugi.polaczone():
        proba("źródło wiedzy", lambda id_=id_: uslugi.odlacz(id_))
    try:
        obsidian.odlacz()
    except Exception:  # noqa: BLE001
        u.nie_udalo_sie.append("notatki Obsidian")


def _usun_powiadomienia(u: Usuniete) -> None:
    """Telefony zostają sparowane (to osobna decyzja: „Odłącz”), ale adresy ich powiadomień znikają z komputera."""
    try:
        from openkamil.telefon import telefony

        u.powiadomienia = telefony().usun_push()
    except Exception:  # noqa: BLE001
        log.warning("usuń moje dane: powiadomienia telefonów", exc_info=True)
        u.nie_udalo_sie.append("powiadomienia telefonów")


def _usun_sejf(u: Usuniete) -> None:
    """Hasła Kamila trzyma aplikacja na komputer obok katalogu danych (`…/dane` i `…/sejf.json`)."""
    k = ustawienia().katalog_danych.resolve()
    if k.name != "dane":
        return
    p = k.parent / "sejf.json"
    if p.exists():
        try:
            p.unlink()
            u.sejf = True
        except OSError:
            u.nie_udalo_sie.append("sejf")


def _usun_przegladarki(u: Usuniete) -> None:
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    try:
        u.przegladarki = npz.wyczysc_przegladarki()
    except Exception:  # noqa: BLE001
        log.warning("usuń moje dane: przeglądarki", exc_info=True)
        u.nie_udalo_sie.append("logowania w przeglądarkach Kamila")


def usun_moje_dane() -> Usuniete:
    from openkamil import kopia_danych, pamiec_md

    u = Usuniete()
    kto = ja()
    u.konta_ai, bledy = _wyloguj_ai(usun=True)
    u.nie_udalo_sie += bledy
    _odlacz_polaczenia(u)
    _usun_powiadomienia(u)
    _usun_baze(kto, u)
    _pozegnaj_tablice(u)
    _usun_pliki(u)
    _usun_sejf(u)
    _usun_przegladarki(u)
    try:
        pamiec_md.odswiez_kopie(wymus=True)  # kopia .md bez prywatnej pamięci
    except Exception:  # noqa: BLE001
        log.warning("kopia pamięci po usunięciu danych", exc_info=True)
        u.nie_udalo_sie.append("kopia pamięci .md")
    try:
        kopia_danych.zapomnij()
    except Exception:  # noqa: BLE001
        log.warning("kopie danych po usunięciu danych", exc_info=True)
        u.nie_udalo_sie.append("kopie danych")
    log.info("usuń moje dane: %s", {k: v for k, v in asdict(u).items() if k != "nie_udalo_sie"})
    return u


def wyloguj() -> dict:
    n, bledy = _wyloguj_ai(usun=False)
    try:
        _plik_konta().unlink(missing_ok=True)
    except OSError:
        bledy.append("profil konta")
    return {"konta_ai": n, "nie_udalo_sie": bledy}


# --- API (Ustawienia › Konto) -----------------------------------------------------------------------------------------
router = APIRouter(prefix="/ai/dane", tags=["dane osoby"], dependencies=[Depends(tylko_lokalnie), Depends(z_okna)])


class KontoApi(BaseModel):
    imie: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=160)
    firma: str | None = Field(default=None, max_length=160)


class Potwierdzenie(BaseModel):
    potwierdzam: bool = Field(description="musi być true: człowiek kliknął „Usuń” w oknie potwierdzenia")


@router.get("/konto", response_model=KontoApi)
def czytaj_konto():
    return konto()


@router.put("/konto", response_model=KontoApi)
def zmien_konto(k: KontoApi):
    return zapisz_konto(**k.model_dump())


@router.post("/wyloguj")
def wyloguj_api():
    return wyloguj()


@router.post("/usun-moje")
def usun_moje(p: Potwierdzenie):
    if not p.potwierdzam:
        raise HTTPException(400, "Potwierdź usunięcie w oknie aplikacji.")
    return asdict(usun_moje_dane())


@router.get("/przechowywanie")
def przechowywanie():
    """Ile dni trzymamy surowe zapisy i wynik ostatnich porządków (pamięć nie wygasa)."""
    from openkamil import przechowywanie as prz

    o = ostatni.__dict__ if (ostatni := prz.ostatni()) else None
    return {"okresy": asdict(prz.Okresy.z_ustawien()), "pamiec_wygasa": False, "ostatnie_porzadki": o}
