"""Rdzeń rozmowy: przyjmuje zdarzenie z dowolnego komunikatora, zapisuje je i, gdy trzeba, zleca pracę."""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from openkamil import (
    jezyk_wybrany,
    nastepny_krok,
    pierwsze_zadanie,
    pliki_rozmowy,
    podpowiedz_serwera,
    poprawka,
    specjalisci,
    uczenie,
    wysylka_plikow,
    zbieranie,
)
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.jezyk import pisze_po_angielsku
from openkamil.jezyk_okna import Dwujezyczny, dwa, po_angielsku, wersja, z_przekladem
from openkamil.oddawanie import NaOsobe, NieOddane
from openkamil.rozmowa import dziennik, glosowki, ponow_pliki, przytoczone, slowa_stop, spoznienie
from openkamil.rozmowa.model import (
    Jako,
    Kanal,
    Kontekst,
    Miejsce,
    Nadawca,
    Odpowiedz,
    Przycisk,
    Rodzaj,
    Wpis,
    Zdarzenie,
    Zlecenie,
    jako,
)
from openkamil.rozmowa.postep import Postep, Stan
from openkamil.rozmowa.reguly import Decyzja, decyzja
from openkamil.rutyny import czekanie
from openkamil.siec import bez_sieci, moglo_dojsc, za_ile
from openkamil.sterowanie import Zmiana, zadanie_z_reszty

if TYPE_CHECKING:
    from openkamil import pytania, uwaga
    from openkamil.kolejka import KolejkaZlecen

log = logging.getLogger(__name__)
_POWITANIA = Lock()
ZGASZONE_KARTY = "Zatrzymane: nie wrócę już do tego zadania."

Wykonawca = Callable[[Zlecenie], str | Odpowiedz]
Uruchom = Callable[[Callable[[], None]], object]

PUSTE_ZLECENIE = "Jestem. Napisz, co mam zrobić."
POWITANIE = z_przekladem(
    "Cześć, jestem Kamil, pracownik AI Waszego zespołu. Napisz mi tutaj, co mam zrobić, na przykład: "
    "„Zrób listę faktur z tego miesiąca, które nie są jeszcze opłacone”.\n"
    "Na kanale dodaj mnie poleceniem /invite @Kamil i oznacz mnie, gdy czegoś potrzebujesz. "
    "Zanim cokolwiek wyślę albo zmienię, pokażę szkic i zapytam o zgodę.",
    "Hi, I’m Kamil, your team’s AI worker. Tell me here what to do, for example: "
    "“List this month’s invoices that haven’t been paid yet”.\n"
    "To use me in a channel, add me with /invite @Kamil and mention me when you need something. "
    "Before I send or change anything, I’ll show you a draft and ask for your approval.",
)
BLAD = (
    "Nie dokończyłem tego zlecenia: coś zepsuło się po mojej stronie. Twoja wiadomość i pliki są bezpieczne. "
    "Napisz tutaj „dokończ”, a najpierw sprawdzę, co już zrobiłem, i zrobię resztę."
)
# Informacja dla modelu przy następnej wiadomości po błędzie. Błąd mógł wypaść po wysłaniu albo zapisie.
NOTA_PO_BLEDZIE = (
    "Poprzednie zlecenie w tej rozmowie przerwał błąd programu, więc nie wiadomo, co zdążyło się wykonać. Jeśli "
    "człowiek prosi o dokończenie albo o to samo: najpierw sprawdź, co już zrobiono (pliki, wpisy, wysłane "
    "wiadomości, szkice czekające na zgodę), nie powtarzaj niczego, co już coś wysłało, zapisało albo zmieniło, "
    "zrób resztę i powiedz, co było zrobione wcześniej."
)
_WZMIANKA = re.compile(r"^\s*@Kamil\b[\s,:]*", re.IGNORECASE)
W_KOLEJCE = "Mam to. Najpierw kończę wcześniejsze zlecenie; to jest w kolejce jako nr {nr} i zacznę zaraz po nim."
SAME_PLIKI = "Mam {pliki}. Napisz, co mam z tym zrobić."


def _po_imieniu(tekst: str) -> str:
    """„Księgowość: stop” to „stop”: po nazwie woła się specjalistów (specjalisci.py)."""
    m = re.match(r"([^\n:,]{2,60})[:,](.*)", tekst.strip(), re.DOTALL)
    if m is None:
        return tekst
    reszta = m[2].strip()
    steruje = slowa_stop.cala_wiadomosc(reszta) or slowa_stop.pauza(reszta) or slowa_stop.dalej(reszta) is not None
    # O imię pytamy bazę dopiero, gdy po nim stoi słowo sterujące: zwykłe zdania też mają przecinki i dwukropki.
    return reszta if steruje and specjalisci.czy_imie(m[1]) else tekst


def _czy_stop(tekst: str) -> bool:
    """„stop”, a także „Księgowość: stop” i „Kamil, stop”."""
    return slowa_stop.cala_wiadomosc(tekst) or slowa_stop.cala_wiadomosc(_po_imieniu(tekst))


def _moze_byc_opisem(z: Zdarzenie, zl: Zlecenie) -> bool:
    """Czy wiadomość może być odpowiedzią na „Czym się zajmujesz?”: same jej słowa, poza wątkiem i nie „stop”."""
    w_watku = any(w.wiadomosc != z.wiadomosc for w in zl.historia)
    return not (w_watku or z.pliki or not zl.tekst or przytoczone.bez(zl.tekst) != zl.tekst or _czy_stop(zl.tekst))


WYNIK_NIE_DOSZEDL = "komunikator nie przyjął wiadomości z wynikiem."
# Zlecenia czekają w kolejce konta AI (wykonawca), więc wątków jest więcej niż równoległych prac.
WATKI = 16
# Komunikatory z rozmową prywatną, w której każda wiadomość bez „Odpowiedz” to nowy wątek (poprawka.py).
KOMUNIKATORY = frozenset({"slack", "teams", "telegram", "discord"})
# Samo „?”, „!!” albo „…” to ponaglenie bez treści: nie ma o co pytać modelu ani czego robić osobno.
_PONAGLENIE = re.compile(r"[?!.…\s]+")


def _nota_po_bledzie(zl: Zlecenie, historia: list) -> str | None:
    """`zl.nota`, a gdy ostatnią odpowiedzią Kamila był błąd, także informacja, że trzeba najpierw sprawdzić stan.

    W rozmowie prywatnej „dokończ” bywa nową wiadomością (osobny wątek), więc wtedy patrzymy na wcześniejsze wątki
    w dzienniku: tło z komunikatora nie ma odpowiedzi pisanych w wątkach."""
    od_kamila = [w for w in historia if w.od_kamila]
    if not od_kamila and zl.prywatna:
        try:
            with sesja() as s:
                od_kamila = [w for w in dziennik.wczesniej(s, zl.miejsce) if w.od_kamila]
        except Exception:  # noqa: BLE001 (bez dziennika zlecenie idzie bez tej informacji)
            log.exception("czy poprzednie zlecenie przerwał błąd")
    if not od_kamila or not any(b in od_kamila[-1].tekst for b in (BLAD, po_angielsku(BLAD))):
        return zl.nota
    return "\n".join(n for n in (zl.nota, NOTA_PO_BLEDZIE) if n)


def _tresc(zl: Zlecenie, odpowiedz: str | Odpowiedz) -> str:
    """Słowa Kamila bez zmian; sam tekst to wiadomość programu, więc idzie w języku osoby, która zlecała."""
    from openkamil import kolejka

    return odpowiedz.tekst if isinstance(odpowiedz, Odpowiedz) else kolejka.po_ludzku(odpowiedz, zl)


def _nadawca(odpowiedz: str | Odpowiedz) -> Nadawca | None:
    return odpowiedz.nadawca if isinstance(odpowiedz, Odpowiedz) else None


def _z_wznowieniem(zl: Zlecenie, wynik: str | Odpowiedz) -> str | Odpowiedz:
    """„Zatrzymałem…” z przyciskiem „Wznów”: kto zmienił zdanie, wraca do tej samej pracy bez pisania od nowa."""
    from openkamil import kolejka

    st = zl.sterowanie
    if not getattr(st, "czy_zatrzymane", False) or getattr(st, "wycofane", False) or getattr(st, "id", None) is None:
        return wynik
    # Po „czekaj” wraca się słowem „dalej” (tak mówi sama odpowiedź), więc nie ma przycisku, który by po nim został.
    if st.rutyna is not None or not zl.miejsce.watek or st.wstrzymane:
        return wynik
    odp = wynik if isinstance(wynik, Odpowiedz) else Odpowiedz(_tresc(zl, wynik))
    if odp.przycisk is not None or not odp.tekst:
        return wynik
    p = kolejka.przycisk_wznow(st.id)
    return replace(odp, przycisk=replace(p, etykieta=kolejka.po_ludzku(p.etykieta, zl, podpis=True)))


def _uwagi(zl: Zlecenie) -> str:
    from openkamil import kolejka

    return "\n".join(f"{kolejka.po_ludzku('Uwaga:', zl)} {kolejka.po_ludzku(u, zl)}" for u in zl.uwagi)


def _nie_doszedl(zl: Zlecenie, powod: str, pliki: tuple[Path, ...]) -> str:
    from openkamil import kolejka

    return wersja(wysylka_plikow.dla_czlowieka(powod, pliki), kolejka.zleca_po_angielsku(zl))


def _na_pozniej(zl: Zlecenie, powod: str, pliki: tuple[Path, ...]) -> tuple[tuple[Path, ...], str]:
    from openkamil import kolejka

    zostaly, uwaga = wysylka_plikow.na_pozniej(powod, pliki)
    return zostaly, wersja(uwaga, kolejka.zleca_po_angielsku(zl))


def _odpowiedziano(zl: Zlecenie) -> None:
    if (f := getattr(zl.sterowanie, "odpowiedziano", None)) is not None:
        f()


def _ze_spoznieniem(zl: Zlecenie, tekst: str) -> str:
    """Dopiski na początku odpowiedzi: spóźniona (komputer był wyłączony), pominięte pory stałego zadania. Sam dopisek bez odpowiedzi nie
    idzie: wołamy to dopiero, gdy Kamil ma coś do powiedzenia."""
    from openkamil import kolejka

    pominiete = getattr(zl.sterowanie, "pominiete", None)
    dopiski = [
        zl.spoznienie,
        *(kolejka.POMINIETE[powod].format(ile=n) for powod, n in (pominiete() if pominiete else {}).items()),
    ]
    return "\n\n".join(t for t in (*(kolejka.po_ludzku(d, zl) for d in dopiski if d), tekst) if t)


def _z_serwerem(zl: Zlecenie, m: Miejsce, prywatna: bool, tekst: str):
    """Treść do wysłania. Zadanie spóźnione przez wyłączony komputer dostaje czasem jedno zdanie o serwerze
    (podpowiedz_serwera.py): tylko u właściciela, poza historią, i nigdy odpowiedź na wiadomość."""
    from openkamil import kolejka

    return podpowiedz_serwera.przy_zdarzeniu(
        bool(getattr(zl.sterowanie, "serwer", False)),
        m,
        zl.zlecajacy,
        prywatna,
        tekst,
        lambda z: kolejka.po_ludzku(z, zl),
    )


def zlecenie_w_watku(
    s, miejsce: Miejsce, zlecajacy: str, nr: str | None, tekst: str, prywatna: bool, **pola: object
) -> Zlecenie:
    """Zlecenie w istniejącym wątku bez nowej wiadomości osoby, z historią z dziennika.

    Prośba innej osoby jest w jej rozmowie: prywatna pamięć i wcześniejsze rozmowy właściciela konta tam nie idą."""
    from openkamil.po_zgodzie import INNA_OSOBA

    prywatna = prywatna and pola.get("od_innej") in (None, zlecajacy, INNA_OSOBA)
    historia = dziennik.historia(s, miejsce)
    # Wykonawca bierze historię bez ostatniego wpisu (to bieżące zlecenie), więc dokładamy je na końcu.
    historia.append(Wpis(wiadomosc=f"popraw-{nr or 'x'}", autor=zlecajacy, tekst=tekst))
    return Zlecenie(miejsce=miejsce, zlecajacy=zlecajacy, tekst=tekst, historia=historia, prywatna=prywatna, **pola)


def wykonawca_tymczasowy(z: Zlecenie) -> str:
    """Do czasu wpięcia wykonawcy Kamil uczciwie mówi, że jeszcze nie pracuje."""
    return "Mam to zlecenie, ale wykonawca zadań nie jest jeszcze podłączony, więc niczego nie zrobiłem."


def _do_decyzji(ids: tuple[int, ...]) -> list[int]:
    """Karty, na których jest jeszcze o czym decydować. Między zapisaniem karty a odpowiedzią rzecz bywa już zrobiona
    (osoba zgodziła się słowami) albo rozstrzygnięta w innym oknie: przyciski pytałyby wtedy o coś, co się stało.
    O wyniku mówi odpowiedź."""
    from openkamil import szkice

    return [i for i in ids if (sz := szkice.szkic(i)) is None or sz.stan == szkice.CZEKA]


class Rozmowa:
    def __init__(self, kanal: Kanal, wykonawca: Wykonawca = wykonawca_tymczasowy, uruchom: Uruchom | None = None):
        self.kanal = kanal
        self.wykonawca = wykonawca
        self.uruchom = uruchom or ThreadPoolExecutor(max_workers=WATKI, thread_name_prefix="zlecenie").submit
        # Bez własnego `uruchom` zlecenia idą przez trwałą kolejkę serwera, gdy ta działa (openkamil.kolejka).
        self._przez_kolejke = uruchom is None

    def powitaj(self, zespol: str, osoba: str, rozmowa: str) -> bool:
        """Pierwsze otwarcie rozmowy prywatnej z Kamilem: Kamil przedstawia się raz na osobę."""
        klucz = f"powitanie:{self.kanal.nazwa}:{zespol}:{osoba}"
        # Instalacja w centrali i otwarcie zakładki przychodzą prawie naraz: blokada i klucz w bazie gwarantują jedno
        # powitanie, także gdy drugie zdarzenie przyjdzie z innego wątku.
        with _POWITANIA:
            try:
                with sesja() as s:
                    if s.get(Meta, klucz) is not None:
                        return False
                    s.add(Meta(klucz=klucz, wartosc=rozmowa))
            except IntegrityError:
                log.info("powitanie %s już wysłane", klucz)
                return False
        # Komunikator może mieć własne słowa powitania (np. jak dodać Kamila na kanał w Teams).
        pytanie = pierwsze_zadanie.powitanie(self.kanal, zespol, osoba)
        try:
            self.kanal.napisz(rozmowa, pytanie or self._zwykle_powitanie(zespol, osoba))
        except Exception:
            # Nic nie doszło, więc nikt nie został przywitany ani o nic zapytany: następna próba albo otwarcie rozmowy wita.
            with sesja() as s:
                s.execute(delete(Meta).where(Meta.klucz == klucz))
            if pytanie:
                pierwsze_zadanie.cofnij(self.kanal.nazwa, zespol, osoba)
            raise
        return True

    def _zwykle_powitanie(self, zespol: str, osoba: str) -> str:
        tekst = getattr(self.kanal, "powitanie", POWITANIE)
        jezyk_osoby = getattr(self.kanal, "jezyk_osoby", None)
        try:
            return str(wersja(tekst, bool(jezyk_osoby and jezyk_osoby(zespol, osoba))))
        except Exception:  # noqa: BLE001  (powitanie w złym języku jest lepsze niż żadne)
            log.warning("powitanie: nie znam języka osoby", exc_info=True)
            return str(tekst)

    def przyjmij(self, z: Zdarzenie) -> Decyzja:
        with sesja() as s:
            watek = z.watek or dziennik.watek_wiadomosci(s, z.kanal, z.zespol, z.rozmowa, z.wiadomosc)
            if watek is None:
                return Decyzja.POMIN
            z = replace(z, watek=watek)
            miejsce = z.miejsce
            prowadzi = dziennik.zlecajacy(s, miejsce)
            d = decyzja(z, prowadzi)
            if d is Decyzja.POMIN:
                return d
            poprawka = z.rodzaj in (Rodzaj.EDYCJA, Rodzaj.USUNIECIE)
            stare = None
            if poprawka:  # treść sprzed tej zmiany
                wpisy = dziennik.historia(s, miejsce)
                stare = next((w.tekst for w in wpisy if w.wiadomosc == z.wiadomosc and not w.usunieta), None)
            nowe = dziennik.dopisz(s, z, watek)
            if d is Decyzja.DOPISZ:
                if nowe and uczenie.pytac_po_reakcji(s, z, prowadzi):
                    self.uruchom(lambda: self._zapytaj_po_reakcji(miejsce, z.autor))
            elif not nowe:
                return Decyzja.POMIN  # ponowione zdarzenie: zlecenie już przyjęte
        # Odpowiedź, na którą Kamil czeka w tym wątku („wróć, gdy Ola odpisze”), budzi go.
        if nowe and z.rodzaj is Rodzaj.WIADOMOSC and not (z.od_kamila or z.od_bota or z.prywatna):
            czekanie.odpowiedz(z)
        tekst = _WZMIANKA.sub("", z.tekst or "").strip()
        # Po prywatnej wiadomości da się już pisać do tej osoby: wyniki, które na to czekały, wychodzą.
        if nowe and z.rodzaj is Rodzaj.WIADOMOSC and z.prywatna and z.autor and not (z.od_kamila or z.od_bota):
            from openkamil import kolejka

            if self._przez_kolejke and (k := kolejka.aktywna()) is not None:
                k.osoba_napisala(z.kanal, z.zespol, z.autor)
        if zbieranie.z_rozmowy(self, z, tekst):  # odpowiedź na pytanie zadane kilku osobom to nie zlecenie
            return Decyzja.DOPISZ
        if d is Decyzja.DOPISZ:
            if poprawka:
                self._poprawka_w_toku(z, stare)
            return d
        if self._do_zlecenia_w_toku(z, tekst) or self._na_karte_pytan(z, tekst):
            return Decyzja.DOPISZ
        with sesja() as s:
            # Rozmowa prywatna też jest zamknięta: wiedza z niej nie trafia do zespołu (także przed wygaśnięciem).
            dziennik.prowadz(s, miejsce, z.autor or "", zamkniety=z.zamknieta or z.prywatna)
            zl = Zlecenie(
                miejsce=miejsce,
                zlecajacy=z.autor or "",
                tekst=tekst,
                historia=dziennik.historia(s, miejsce),
                prywatna=z.prywatna,
                spoznienie=spoznienie.dopisek_odpowiedzi(z.spoznione_od) if z.spoznione_od else None,
                nagrania=z.nagrania,
                nota=z.nota,
                przyjeto=time.time(),
            )
        if z.spoznione_od:  # o serwerze odpowiedź nie mówi; aplikacja policzy, ile próśb czekało
            podpowiedz_serwera.prosba_czekala(z.spoznione_od, z.wiadomosc)
        if not self._moze_poprawka(z, zl) and not self._moze_opis_pracy(z, zl):
            self._zlec(zl, z.wiadomosc)
        return Decyzja.ZLECENIE

    def _moze_opis_pracy(self, z: Zdarzenie, zl: Zlecenie) -> bool:
        """Pierwsza wiadomość po powitaniu z pytaniem „Czym się zajmujesz?”. True: osobno ustalimy, czy to odpowiedź na
        nie (wtedy osoba dostaje trzy zadania do kliknięcia), czy zwykłe zlecenie (wtedy rusza)."""
        from openkamil import kolejka

        k = kolejka.aktywna() if self._przez_kolejke else None
        if k is None or not (z.prywatna and z.autor) or not pierwsze_zadanie.czeka(z.miejsce, z.autor):
            return False
        if z.nagrania:  # jeszcze bez słów: po odsłuchaniu Kamil ma wiedzieć, o co pytał
            self._zlec(replace(zl, nota="\n".join(n for n in (zl.nota, pierwsze_zadanie.NOTA) if n)), z.wiadomosc)
            return True
        if not _moze_byc_opisem(z, zl):
            return False
        na_ile = poprawka.LIMIT_S + 15  # zapisane od razu, żeby restart w czasie oceny niczego nie zgubił
        nowe = k.dodaj(self, zl, z.wiadomosc, wstrzymane_na=na_ile)
        self.uruchom(lambda: self._ocen_opis_pracy(k, z, zl, nowe, na_ile))
        return True

    def _ocen_opis_pracy(
        self, k: KolejkaZlecen, z: Zdarzenie, zl: Zlecenie, nowe: int, na_ile: float, przy_okazji: str = ""
    ) -> None:
        self._znak_pracy(zl, z.wiadomosc, True)
        try:
            pierwsze_zadanie.po_wiadomosci(self, k, z, zl, nowe, na_ile, przy_okazji)
        finally:
            if k.w_watku(z.miejsce, z.autor) is None:  # ruszyło zwykłe zlecenie: znak zdejmie ono
                self._znak_pracy(zl, z.wiadomosc, False)

    def _moze_poprawka(self, z: Zdarzenie, zl: Zlecenie) -> bool:
        """Wiadomość prywatna, gdy inne zlecenie tej osoby z tej rozmowy jeszcze trwa. Odpowiedź w istniejącym wątku
        dotyczy tylko jego spraw: pracy z innego wątku nie rusza, choćby model tak uznał (praca z tego wątku dostała ją
        już wcześniej, `_do_zlecenia_w_toku`). Kartę z pytaniami w innym wątku zostawia: czy to odpowiedź na nią,
        rozstrzyga Kamil w tym zleceniu (`karta_slowem.lista_pytan`).
        Ponaglenie bez treści (`_PONAGLENIE`) idzie do tej pracy od razu.
        True: załatwione tutaj albo osobno (poza wątkiem zdarzeń komunikatora) ustalimy, czy to zmiana do niego, i albo
        ją tam przekażemy, albo zlecimy."""
        from openkamil import kolejka, pytania

        k = kolejka.aktywna() if self._przez_kolejke else None
        if k is None or not (z.prywatna and z.autor) or z.nagrania:
            return False
        w_watku = any(w.wiadomosc != z.wiadomosc for w in zl.historia)
        # Dopisek przeniósłby sam tekst, więc wiadomość z plikami pracy w toku nie zmienia.
        trwajace = [] if w_watku or z.pliki or z.kanal not in KOMUNIKATORY else k.w_rozmowie(z.miejsce, z.autor)
        if not trwajace:
            return False
        if _PONAGLENIE.fullmatch(zl.tekst):
            ids = [id_ for id_, _ in trwajace]
            if not self._dopisz_do_trwajacej(k, z, zl.tekst, ids):  # właśnie oddają wynik: po nim, nie obok
                po = replace(zl, nota="\n".join(x for x in (zl.nota, poprawka.PO_ODDANIU) if x))
                k.dodaj(self, po, z.wiadomosc, po=ids)
            return True
        czeka = tuple(pytania.opis(a) for a in pytania.czekaja_w_rozmowie(z.miejsce, f"{z.kanal}:{z.zespol}:{z.autor}"))
        pod = ""
        if z.watek != z.wiadomosc:  # „Odpowiedz” pod czymś innym: model ma wiedzieć pod czym
            pod = "\n".join([w.tekst[:300] for w in zl.historia if w.wiadomosc != z.wiadomosc][:3])
        # Kamil wciąż nie wie, czym ta osoba się zajmuje: praca w toku tego pytania nie kasuje.
        opis = pierwsze_zadanie.czeka(z.miejsce, z.autor) and _moze_byc_opisem(z, zl)
        zwolnij = [k.wstrzymaj_na_ocene(id_) for id_, _ in trwajace]  # od razu: nic starego nie wychodzi
        # Zapisane w kolejce od razu, żeby restart w czasie oceny niczego nie zgubił; rusza po ocenie.
        nowe = k.dodaj(self, zl, z.wiadomosc, wstrzymane_na=(1 + opis) * poprawka.LIMIT_S + 15)
        self.uruchom(lambda: self._rozstrzygnij_poprawke(k, z, zl, nowe, trwajace, czeka, pod, zwolnij, opis))
        return True

    def _rozstrzygnij_poprawke(
        self,
        k: KolejkaZlecen,
        z: Zdarzenie,
        zl: Zlecenie,
        nowe: int,
        otwarte: list[tuple[int, str]],
        czeka: tuple[str, ...],
        pod: str,
        zwolnij: list[Callable[[], None]],
        opis: bool = False,
    ) -> None:
        """Zmiana: znika wstrzymane zlecenie `nowe`, a słowa idą do pracy w toku. Inaczej `nowe` rusza; przy `opis`
        najpierw sprawdzamy, czy to odpowiedź na „Czym się zajmujesz?”."""
        informacja, dopisane, zabrane, niepewne = "", [], None, False
        znaki: list[str] = []  # np. „?” dopisane w czasie oceny: ich znak pracy przechodzi dalej razem ze słowami
        try:
            ocena = poprawka.rozstrzygnij(zl.tekst, otwarte, z.kanal, pod, czeka)
            if ocena.numery and (zabrane := k.zabierz_wstrzymane(nowe, znaki)) is not None:
                dopisane = [(id_, odp) for id_ in ocena.numery if (odp := k.dopisz(id_, zabrane)) is not None]
                informacja = poprawka.PO_ODDANIU
            elif ocena.niepewne:
                niepewne = True
                informacja = poprawka.NIEPEWNE.format(zlecenia="\n".join(f"- {t[:300]}" for _, t in otwarte))
        except Exception:
            log.exception("poprawka do trwającego zlecenia")
        finally:
            for f in zwolnij:  # dopiero po dopisaniu: praca, która czekała, widzi już nowe słowa
                f()
        if dopisane:
            for id_, _ in dopisane:
                k.oznacz(id_, self, z.miejsce, z.wiadomosc)
            for nr in znaki:
                k.oznacz(dopisane[0][0], self, z.miejsce, nr, przenies=False)
            self._potwierdz(z.miejsce, dopisane[0][1])
        elif zabrane is not None:  # tamta praca skończyła się w międzyczasie: to jednak osobne zlecenie
            nota = "\n".join(x for x in (zl.nota, informacja) if x)
            po = replace(zl, tekst=zabrane, nota=nota or None)
            osobne = k.dodaj(self, po, z.wiadomosc, po=ocena.numery)
            for nr in znaki:
                k.oznacz(osobne, self, z.miejsce, nr, przenies=False)
        elif opis and not niepewne:
            self._ocen_opis_pracy(k, z, zl, nowe, poprawka.LIMIT_S + 15, informacja)
        else:
            k.pusc_wstrzymane(nowe, self, zl, informacja)

    def _dopisz_do_trwajacej(self, k: KolejkaZlecen, z: Zdarzenie, tekst: str, ids: list[int]) -> bool:
        """Słowa do najnowszej z prac `ids`, która je jeszcze przyjmie. False: żadna."""
        for id_ in reversed(ids):
            if (odp := k.dopisz(id_, tekst)) is not None:
                k.oznacz(id_, self, z.miejsce, z.wiadomosc)
                self._potwierdz(z.miejsce, odp)
                return True
        return False

    def _zapytaj_po_reakcji(self, miejsce: Miejsce, osoba: str) -> None:
        """👎 przy odpowiedzi Kamila: jedno pytanie, co poprawić. Odpowiedź osoby to uwaga, z której powstaje lekcja."""
        from openkamil.kanaly.slowa_kart import po_angielsku_tu

        self.napisz_w_watku(miejsce, str(wersja(dwa(uczenie.PYTANIE_PO_REAKCJI), po_angielsku_tu(miejsce, osoba))))

    def napisz_w_watku(self, miejsce: Miejsce, tekst: str) -> bool:
        """Wiadomość od Kamila poza zleceniem. Trafia do dziennika, więc odpowiedź osoby ma do czego się odnosić."""
        try:
            nr = self.kanal.odpisz(miejsce, tekst, None)
            if not nr:
                return False
            with sesja() as s:
                z = Zdarzenie(
                    miejsce.kanal,
                    miejsce.zespol,
                    miejsce.rozmowa,
                    miejsce.watek,
                    Rodzaj.WIADOMOSC,
                    nr,
                    tekst=tekst,
                    od_kamila=True,
                )
                dziennik.dopisz(s, z, miejsce.watek)
            return True
        except Exception:
            log.exception("wiadomość w wątku poza zleceniem")
            return False

    def _do_zlecenia_w_toku(self, z: Zdarzenie, tekst: str) -> bool:
        """Wiadomość osoby w wątku, w którym jej zlecenie czeka albo trwa: „stop” zatrzymuje je, a reszta trafia do
        niego jako dopisek (bez drugiego zlecenia obok). W rozmowie prywatnej samo „stop” zatrzymuje ostatnie
        zlecenie tej osoby, bo tam każda wiadomość zaczyna nowy wątek. Bez kolejki (testy, narzędzia): jak dawniej."""
        from openkamil import kolejka, pytania

        k = kolejka.aktywna() if self._przez_kolejke else None
        if k is None or not z.autor or not (tekst or z.pliki):
            return False
        miejsce, slowa = z.miejsce, przytoczone.bez(tekst)
        stop = _czy_stop(slowa)
        pauza = not stop and slowa_stop.pauza(_po_imieniu(slowa))
        dalej = None if stop or pauza or z.pliki else slowa_stop.dalej(_po_imieniu(slowa))
        kto = f"{miejsce.kanal}:{miejsce.zespol}:{z.autor}"
        id_, gdzie_indziej = k.w_watku(miejsce, z.autor, w_tle=stop, na_zgode=pauza), False
        if id_ is None and (stop or pauza) and z.prywatna:
            cala = replace(miejsce, watek="")
            id_, gdzie_indziej = k.w_watku(cala, z.autor, w_tle=stop, na_zgode=pauza), True
        if id_ is None:
            if dalej is not None:
                return self._dalej(z, k, dalej)
            return stop and self._zgas_karty(z)
        if dalej is not None and k.wznow_po(id_, dalej):  # „dalej”, zanim praca zdążyła stanąć
            return True
        if z.nagrania and not (stop or pauza):
            return False  # dopisek przeniósłby sam tekst, a nagranie by przepadło: osobne zlecenie go wysłucha
        if stop or pauza:
            r = (k.wstrzymaj_zlecenie if pauza else k.zatrzymaj_zlecenie)(id_, kto)
            # W wątku zlecenia odpowiedzią jest sam koniec pracy („Zatrzymałem…”); gdzie indziej krótka informacja.
            if not r.ok or gdzie_indziej:
                self._odpisz_krotko(miejsce, r.tekst)
            return True
        # Karta z pytaniami czeka na tę pracę: słowa w jej wątku to odpowiedź, a praca dostaje je razem z kliknięciami.
        if not z.pliki and any(not a.formularz for a in pytania.karty_pracy(id_)) and self._na_karte_pytan(z, tekst):
            k.oznacz(id_, self, miejsce, z.wiadomosc)
            return True
        dopisek: str = tekst
        uwagi: list[str] = []
        if z.pliki:
            uwagi = k.dociagnij_pliki(id_)  # o plikach, których nie dało się pobrać
            gdzie = "Zajrzyj do załączników tego zlecenia i powiedz, jeśli któregoś brakuje."
            if uwagi:
                gdzie = f"{' '.join(uwagi)} {gdzie}"
            opis = f"{tekst}\n(Dosłane pliki: {', '.join(z.pliki)}. {gdzie})".strip()
            dopisek = Zmiana(opis, slowa=tekst)
        odp = k.dopisz(id_, dopisek)
        if odp is None:
            return False  # zlecenie właśnie się skończyło: to nowe zlecenie
        k.oznacz(id_, self, miejsce, z.wiadomosc)
        self._potwierdz(miejsce, odp, *(k.jak_zlecajacy(id_, u, tekst) for u in uwagi))
        return True

    def _dalej(self, z: Zdarzenie, k, zmiana: str) -> bool:  # noqa: ANN001 (kolejka)
        """„dalej” po „czekaj” albo „stop”: to samo zlecenie idzie dalej od miejsca, w którym stanęło. False: nie ma
        do czego wracać, więc to zwykła wiadomość."""
        miejsce = z.miejsce
        znalezione = k.do_wznowienia(miejsce, z.autor, cala_rozmowa=z.prywatna)
        if znalezione is None:
            return False
        id_, watek = znalezione
        r = k.dokoncz_slowem(id_, f"{miejsce.kanal}:{miejsce.zespol}:{z.autor}", zmiana)
        if not r.ok:
            return False
        if watek == miejsce.watek:
            k.oznacz(id_, self, miejsce, z.wiadomosc)  # widać po znaku pracy, bez gotowych zdań
        else:
            self._odpisz_krotko(miejsce, r.tekst)  # praca stoi w innym wątku: tam przyjdzie wynik
        return True

    def _zgas_karty(self, z: Zdarzenie) -> bool:
        """„Stop” w wątku karty, gdy praca już się skończyła: Kamil nie dokańcza jej po ciszy."""
        from openkamil import pytania
        from openkamil.kanaly.slowa_kart import po_angielsku_tu

        if not pytania.zatrzymaj_w_miejscu(z.miejsce, f"{z.kanal}:{z.zespol}:{z.autor}"):
            return False
        en = po_angielsku_tu(z.miejsce, z.autor, z.tekst)
        self._odpisz_krotko(z.miejsce, str(wersja(dwa(ZGASZONE_KARTY), en)))
        return True

    def _poprawka_w_toku(self, z: Zdarzenie, stare: str | None) -> None:
        """Osoba poprawiła albo usunęła wiadomość, gdy jej zlecenie w tym wątku czeka albo trwa: to jej nowsze słowa,
        więc trafiają do zlecenia jak dopisek. Usunięta wiadomość, od której zlecenie się zaczęło, zatrzymuje je."""
        from openkamil import kolejka

        k = kolejka.aktywna() if self._przez_kolejke else None
        if k is None or not z.autor:
            return
        miejsce = z.miejsce
        id_ = k.w_watku(miejsce, z.autor)
        if id_ is None:
            return
        usunieta = z.rodzaj is Rodzaj.USUNIECIE
        nowe = "" if usunieta else _WZMIANKA.sub("", z.tekst or "").strip()
        stare = _WZMIANKA.sub("", stare or "").strip()
        if not usunieta and " ".join(nowe.split()) == " ".join(stare.split()):
            return
        if (usunieta and k.wiadomosc_zlecenia(id_) == z.wiadomosc) or _czy_stop(przytoczone.bez(nowe)):
            # Kto usunął prośbę, nie chce do niej wracać: bez „Wznów”.
            r = k.zatrzymaj_zlecenie(id_, f"{miejsce.kanal}:{miejsce.zespol}:{z.autor}", wycofane=usunieta)
            if not r.ok:
                self._odpisz_krotko(miejsce, r.tekst)
            return
        if usunieta:
            pliki = ", ".join(pliki_rozmowy.nazwy_z(z.wiadomosc, z.autor))
            if not stare and not pliki:
                return
            poczatek = stare if len(stare) <= 40 else f"{stare[:40]}…"
            opis = (
                f"Usunięta wiadomość, która zaczynała się od „{poczatek}”. Nie rób tego, o co w niej chodziło, "
                "i nie korzystaj z tego, co w niej było."
                if stare
                else "Usunięta wiadomość z plikami. Nie korzystaj z nich."
            ) + (f" Pliki z tej wiadomości: {pliki}." if pliki else "")
        elif stare:
            opis = f"Poprawiona wiadomość. Było: „{stare[:1500]}”. Teraz obowiązuje: „{nowe[:3000]}”."
        else:
            opis = f"Poprawiona wcześniejsza wiadomość w wątku. Teraz obowiązuje: „{nowe[:3000]}”."
        zmiana = Zmiana(opis, slowa=nowe, cofa=stare)
        odp = k.dopisz(id_, zmiana)
        if odp is not None:
            if not usunieta:  # poprawka wcześniejszej wiadomości: bloku postępu nie przenosimy
                k.oznacz(id_, self, miejsce, z.wiadomosc, przenies=False)
            self._potwierdz(miejsce, odp)
        elif nowe:  # zlecenie właśnie się skończyło: poprawka staje się osobnym zadaniem
            tekst = zadanie_z_reszty([zmiana])
            self.wznow(miejsce, z.autor, None, tekst, z.prywatna, wiadomosc=z.wiadomosc, slowa=nowe)

    def _na_karte_pytan(self, z: Zdarzenie, tekst: str) -> bool:
        """Kamil czeka na odpowiedzi z karty pytań, a zlecający pisze w wątku: wiadomość jest odpowiedzią (albo
        dopiskiem) i Kamil dokańcza to samo zadanie, zamiast zaczynać nowe obok czekającej karty. Samo „stop” nie,
        a przekazana cudza wiadomość nie jest odpowiedzią tej osoby. Poza wątkiem karty wiadomość
        jest zawsze osobnym zleceniem (`karta_slowem.lista_pytan`): prośba nie może przepaść jako „odpowiedź”."""
        from openkamil import pytania

        wlasne = przytoczone.bez(tekst)
        if z.pliki and not z.nagrania:  # dosłany plik też jest odpowiedzią na pytanie; nagranie idzie do odsłuchania
            opis = f"(Dosłane pliki: {', '.join(z.pliki)}.)"
            tekst, wlasne = f"{tekst}\n{opis}".strip(), f"{wlasne}\n{opis}".strip()
        if not z.autor or not wlasne or _czy_stop(wlasne):
            return False
        if z.nagrania:
            return False  # karta wzięłaby sam tekst; po odsłuchaniu wraca tu `_glos_na_karte`
        kto = f"{z.kanal}:{z.zespol}:{z.autor}"
        return pytania.odpowiedz_wiadomoscia(z.miejsce, kto, tekst) is not None

    def _glos_na_karte(self, zl: Zlecenie) -> bool:
        """Odpowiedź na kartę pytań powiedziana w głosówce działa jak napisana: w wątku karty idzie na nią od razu, a
        poza nim to osobne zlecenie. Z nagraniem do przeczytania też, bo karta nie przeniesie pliku."""
        from openkamil import pytania

        m = zl.miejsce
        if not zl.zlecajacy or not zl.tekst or not all(n.glosowka for n in zl.nagrania) or _czy_stop(zl.tekst):
            return False
        kto = f"{m.kanal}:{m.zespol}:{zl.zlecajacy}"
        return pytania.odpowiedz_wiadomoscia(m, kto, zl.tekst) is not None

    def _potwierdz(self, miejsce: Miejsce, odp: str, *uwagi: str) -> None:
        """To, co osoba musi wiedzieć po dopisku (przeszkoda, plik, który nie doszedł), z przyciskiem, gdy da się nim od
        razu usunąć przeszkodę. Zwykle nie ma nic: przyjęcie widać po znaku pracy, bez gotowych zdań."""
        przycisk = getattr(odp, "przycisk", None)
        tekst = odp if przycisk is None else odp.krotko  # type: ignore[attr-defined]
        if razem := " ".join(x for x in (tekst, *uwagi) if x):
            self._odpisz_krotko(miejsce, razem, przycisk)

    def _odpisz_krotko(self, miejsce: Miejsce, tekst: str, przycisk: Przycisk | None = None) -> str | None:
        """Numer wiadomości; None, gdy nie wyszła."""
        z_przyciskiem = () if przycisk is None else (przycisk,)
        nr = self.kanal.odpisz(miejsce, tekst, None, *z_przyciskiem)
        if nr:
            self._zapisz_kamila(miejsce, nr, tekst)
        return nr

    def popraw(
        self,
        miejsce: Miejsce,
        zlecajacy: str,
        tekst: str,
        uwaga: str,
        prywatna: bool = False,
        od_innej: str | None = None,
    ) -> None:
        """„Popraw” na karcie zgody: szkic już odrzucony, uwaga staje się nowym zadaniem w tym samym wątku.
        `od_innej`: czyja to rozmowa prywatna, gdy karta powstała z prośby innej osoby.

        Kamil najpierw pisze w wątku, co poprawia (ślad dla zespołu i dla historii), potem pracuje jak przy zleceniu."""
        from openkamil import po_zgodzie

        miejsce = self._prawdziwe(miejsce)
        with sesja() as s:
            slowa = [uwaga, *dziennik.slowa_osoby(s, miejsce, zlecajacy, prywatna=prywatna)]
        kto = f"{miejsce.kanal}:{miejsce.zespol}:{zlecajacy}"
        en = jezyk_wybrany.albo(kto, lambda: pisze_po_angielsku(slowa))
        poprawiam = "Poprawiam szkic według uwagi:"
        nota = f"{po_angielsku(poprawiam) if en else poprawiam} „{uwaga.strip()[:500]}”"

        inne = po_zgodzie.przejmij(miejsce, zlecajacy)
        self.wznow(miejsce, zlecajacy, nota, tekst, prywatna, slowa=uwaga.strip(), informacja=inne, od_innej=od_innej)

    def wznow(
        self,
        miejsce: Miejsce,
        zlecajacy: str,
        nota: str | None,
        tekst: str,
        prywatna: bool = False,
        *,
        wznowienie: object | None = None,
        wiadomosc: str | None = None,
        zalaczniki: Path | None = None,
        gotowe: tuple[Path, ...] = (),
        od_innej: str | None = None,
        tekst_programu: bool = False,
        slowa: str = "",
        informacja: str | None = None,
        ciag: str | None = None,
        sam: bool = False,
        przy_dodaniu: Callable[[int], None] | None = None,
    ) -> None:
        """Nowe zadanie w tym samym wątku bez nowej wiadomości osoby (Popraw na karcie zgody, Gotowe na prośbie,
        komplet odpowiedzi na karcie pytań, dane od Kamila innej osoby). `zalaczniki`: pliki, które Kamil dostaje
        do tego zadania (np. od Kamila innej osoby); trafiają obok plików z wątku. `gotowe`: pliki, które już są
        gotowe (np. z zadania w tle); Kamil wybiera, co z nich wysłać. `od_innej`: kto zgłosił zlecenie, które
        właściciel konta zatwierdził kartą (`zlecajacy` to wtedy właściciel). `informacja`: co wiadomo od programu (np.
        wynik działania zatwierdzonego na karcie); Kamil to czyta, ale to nie są słowa osoby ani jej zgoda.
        `slowa`: co z `tekst` napisał sam człowiek (uwaga, wpisana odpowiedź, jego zlecenie). Tylko to liczy się do
        zgody; bez tego pola nic, bo resztę składa OpenKamil, często z cudzej treści (szkic, dane, wynik programu).
        `tekst_programu`: `tekst` napisał OpenKamil, więc też nie liczy się do zgody. `ciag`: numer zlecenia,
        którego to dalszy ciąg (powtorki.py). `sam`: zadanie ruszyło samo, nikt teraz na nie nie czeka.

        Kamil najpierw pisze w wątku krótką notę (ślad dla zespołu i dla historii; z `dwa` w języku osoby), potem pracuje jak przy zleceniu.
        Bez noty (karta pytań sama mówi, że Kamil dokańcza) znak pracy idzie na `wiadomosc`."""
        from openkamil.kanaly.slowa_kart import po_angielsku_tu

        if isinstance(nota, Dwujezyczny):  # czyta ją osoba, która o to prosiła, a nie ta, która kliknęła zgodę
            nota = str(wersja(nota, po_angielsku_tu(miejsce, od_innej or zlecajacy, slowa)))
        nr, w_watku = wiadomosc, None
        if nota:
            try:
                nr = w_watku = self.kanal.odpisz(miejsce, nota, None)
            except Exception as e:
                # Kliknięcia nie da się powtórzyć (karta jest już zamknięta), więc przerwa w łączu nie może zabrać pracy.
                # Pewna odmowa (np. nie ma już tego wątku) to co innego: wynik też nie miałby dokąd trafić.
                if not (self.przez_kolejke() and (bez_sieci(e) or za_ile(e) is not None or moglo_dojsc(e))):
                    raise
                log.warning("nota w wątku nie wyszła, praca i tak rusza: %s", type(e).__name__)
        with sesja() as s:
            if w_watku:
                dziennik.dopisz(
                    s,
                    Zdarzenie(
                        miejsce.kanal,
                        miejsce.zespol,
                        miejsce.rozmowa,
                        miejsce.watek,
                        Rodzaj.WIADOMOSC,
                        w_watku,
                        tekst=nota,
                        od_kamila=True,
                    ),
                    miejsce.watek,
                )
            zl = zlecenie_w_watku(
                s,
                miejsce,
                zlecajacy,
                nr,
                tekst,
                prywatna,
                wznowienie=wznowienie,
                zalaczniki=zalaczniki,
                gotowe=gotowe,
                od_innej=od_innej,
                tekst_programu=tekst_programu,
                slowa=slowa,
                nota=informacja,
                ciag=ciag,
                sam=sam,
            )
        przy = {"przy_dodaniu": przy_dodaniu} if przy_dodaniu else {}
        self._zlec(zl, nr or miejsce.watek or "", **przy)

    def przez_kolejke(self) -> bool:
        from openkamil import kolejka

        return self._przez_kolejke and kolejka.aktywna() is not None

    def _zlec(self, zl: Zlecenie, wiadomosc: str, przy_dodaniu: Callable[[int], None] | None = None) -> None:
        """Do trwałej kolejki (kilka naraz, wznowienie po restarcie), a bez niej od razu w wątku."""
        from openkamil import kolejka

        k = kolejka.aktywna() if self._przez_kolejke else None
        if k is not None:
            przy = {"przy_dodaniu": przy_dodaniu} if przy_dodaniu else {}
            k.dodaj(self, zl, wiadomosc, **przy)
        else:
            self.uruchom(lambda: self._wykonaj(zl, wiadomosc))

    def _wykonaj(self, zl: Zlecenie, wiadomosc: str) -> None:
        katalog: Path | None = None
        postep: Postep | None = None
        try:
            # Bez wątku (uruchomienie rutyny): nie ma rozmowy wokół ani plików; wynik pójdzie nową wiadomością.
            zl = self._dopelnij(zl) if zl.miejsce.watek else self._bez_watku(zl)
            zl, katalog, postep = self._przygotuj(zl, wiadomosc)
            if not zl.tekst and not zl.nagrania and katalog is not None and any(katalog.iterdir()):
                d = pliki_rozmowy.podziel(katalog)
                nazwy = (d.nowe if d else ()) or sorted(p.name for p in katalog.iterdir())
                self._odpisz(zl, SAME_PLIKI.format(pliki=", ".join(nazwy)))
                return
            self._prowadz_zlecenie(zl, wiadomosc, postep)
        except NieOddane as e:
            st = zl.sterowanie
            if getattr(st, "przechowa", False):  # praca jest zrobiona: kolejka odda ją, gdy łącze wróci
                log.warning("odpowiedź czeka na oddanie: %s", e)
                st.nieoddane = e
                st.po_oddaniu = postep.dogon if postep is not None else None
                return
            log.exception("nie udało się odpisać w wątku")
            self._wynik_nie_doszedl(zl)
        except Exception:
            # Komunikator nie przyjął odpowiedzi. Bez cichej porażki: zostaje ślad w logu serwera.
            log.exception("nie udało się odpisać w wątku")
            self._wynik_nie_doszedl(zl)
        finally:
            if postep is not None:
                postep.zakoncz(Stan.PRZERWANE)  # bez skutku, gdy stan już zamknięty
            if katalog is not None:
                shutil.rmtree(katalog, ignore_errors=True)
                pliki_rozmowy.zapomnij(katalog)

    @staticmethod
    def _wynik_nie_doszedl(zl: Zlecenie) -> None:
        if getattr(zl.sterowanie, "rutyna", None) is not None and not zl.sterowanie.doszlo:
            # Wynik nie doszedł: zmiana, o której miał być, zostaje do następnego razu, a dwa razy z rzędu to alarm.
            zl.sterowanie.oddane = None
            zl.sterowanie.wynik(False, WYNIK_NIE_DOSZEDL)

    def _znak_pracy(self, zl: Zlecenie, wiadomosc: str, wlacz: bool) -> None:
        """Znak pracy jest pomocniczy: jego usterka nie może zatrzymać zlecenia ani zabrać gotowej odpowiedzi."""
        if wiadomosc:
            try:
                self.kanal.znak_pracy(zl.miejsce, wiadomosc, wlacz)
            except Exception as e:  # noqa: BLE001
                log.warning("znak pracy: %s", e)

    def _bez_watku(self, zl: Zlecenie) -> Zlecenie:
        """Uruchomienie rutyny: nie ma wątku, z którego widać, kto czyta tę rozmowę. Pytamy komunikator, potem dziennik;
        gdy nikt nie wie, rozmowa jest zamknięta, więc jej wiedza i pliki nie wychodzą poza nią."""
        if zl.prywatna or zl.zamknieta:
            return zl
        zamknieta = None
        sprawdz = getattr(self.kanal, "zamknieta", None)
        if sprawdz is not None:
            try:
                zamknieta = sprawdz(zl.miejsce.rozmowa)
            except Exception:  # noqa: BLE001 (bez odpowiedzi komunikatora zostaje dziennik)
                log.info("nie wiem z komunikatora, czy rozmowa jest zamknięta", exc_info=True)
        if zamknieta is None:
            with sesja() as s:
                zamknieta = dziennik.zamknieta_rozmowa(s, zl.miejsce)
        return replace(zl, zamknieta=zamknieta is not False)

    def _dopelnij(self, zl: Zlecenie) -> Zlecenie:
        """Rozmowa wokół zlecenia, żeby Kamil wiedział, o co chodzi.

        - Wątek: wiadomości napisane, zanim ktoś oznaczył Kamila, są tylko w komunikatorze (dziennik zapisuje wątek
          od chwili, gdy Kamil w nim pracuje). Dociągamy je, gdy komunikator to umie.
        - Tło: na kanale ostatnie wiadomości przed wątkiem (od komunikatora), w rozmowie prywatnej wcześniejsze wątki
          z dziennika (każda wiadomość do Kamila zaczyna tam osobny wątek).
        Błąd komunikatora nie zatrzymuje zlecenia: Kamil pracuje wtedy na tym, co jest w dzienniku."""
        historia, tlo = zl.historia, list(zl.tlo)
        pobierz = getattr(self.kanal, "kontekst", None)
        if pobierz is not None:
            try:
                k: Kontekst = pobierz(zl.miejsce, zl.prywatna)
                historia = dziennik.polacz(historia, k.watek)
                tlo = tlo or list(k.tlo)
            except Exception:
                log.exception("rozmowa wokół zlecenia z komunikatora")
        if zl.prywatna and not tlo:
            try:
                with sesja() as s:
                    tlo = dziennik.wczesniej(s, zl.miejsce)
            except Exception:
                log.exception("wcześniejsza rozmowa prywatna")
        zamknieta = zl.zamknieta
        if not zl.prywatna and not zamknieta:  # także po Popraw, Gotowe i odpowiedziach na pytania
            with sesja() as s:
                zamknieta = dziennik.zamkniety(s, zl.miejsce)
        nota = _nota_po_bledzie(zl, historia)
        return replace(zl, historia=historia, tlo=tuple(tlo), zamknieta=zamknieta, nota=nota)

    def _spis_plikow(self, zl: Zlecenie, wiadomosc: str, katalog: Path) -> None:
        """Od której wiadomości zaczęło się zlecenie: po niej poznajemy, które pliki przyszły teraz, a które wcześniej.
        Zadanie wznowione bez nowej wiadomości (Popraw, odpowiedzi z karty) dotyczy ostatniej wiadomości tej osoby."""
        jej = [w.wiadomosc for w in zl.historia if w.autor == zl.zlecajacy and not w.wiadomosc.startswith("popraw-")]
        biezaca = wiadomosc if zl.przyjeto or wiadomosc in jej or not jej else jej[-1]
        czas = getattr(self.kanal, "czas_wiadomosci", None)
        od = (czas(biezaca) if czas is not None else None) or zl.przyjeto
        pliki_rozmowy.zacznij(katalog, biezaca, zl.zlecajacy, od)

    def _przygotuj(self, zl: Zlecenie, wiadomosc: str = "") -> tuple[Zlecenie, Path | None, Postep]:
        """Przed pracą: pliki z wątku do katalogu załączników (gdy komunikator to umie), znak „w kolejce” i żywa
        wiadomość „Kamil pracuje…” (rusza, gdy praca naprawdę się zacznie).

        Katalog jest tymczasowy; usuwa go `_wykonaj` po odpowiedzi. Gotowe pliki Kamila leżą gdzie indziej."""
        from openkamil import kolejka, po_tle

        katalog: Path | None = None
        uwagi: list[str] = list(zl.uwagi)
        pobierz = getattr(self.kanal, "pobierz_pliki", None) if zl.miejsce.watek else None
        if pobierz is not None:
            katalog = Path(tempfile.mkdtemp(prefix="zalaczniki-"))
            z_watku: Counter[str] = Counter()  # uwagi już powiedziane: przy dosłanym pliku liczą się nowe
            self._spis_plikow(zl, wiadomosc, katalog)
            try:
                z_watku.update(pobierz(zl.miejsce, katalog, zl.zlecajacy, zl.prywatna))
                uwagi += z_watku.elements()
            except Exception:
                log.exception("pliki z wątku")
                uwagi.append("Nie udało mi się sprawdzić plików w tym wątku (usterka po mojej stronie).")
            if zl.zalaczniki is not None and zl.zalaczniki.is_dir():
                # Pliki dane do zadania (np. od Kamila innej osoby) obok plików z wątku.
                pliki_rozmowy.daj_do_zadania(katalog, zl.zalaczniki)
            if zl.sterowanie is not None and hasattr(zl.sterowanie, "dociagnij"):
                # Pliki dosłane w trakcie pracy trafiają do tego samego katalogu (także gdy na starcie był pusty).
                def dociagnij(m=zl.miejsce, k=katalog, kto=zl.zlecajacy, pr=zl.prywatna) -> list[str]:
                    teraz = Counter(pobierz(m, k, kto, pr))
                    nowe = list((teraz - z_watku).elements())
                    z_watku.clear()
                    z_watku.update(teraz)
                    return nowe

                zl.sterowanie.dociagnij = dociagnij
            elif not any(katalog.iterdir()) and not pliki_rozmowy.sa_na_liscie(katalog):
                shutil.rmtree(katalog, ignore_errors=True)
                pliki_rozmowy.zapomnij(katalog)
                katalog = None
        if katalog is not None and hasattr(zl.sterowanie, "daj_pliki"):
            zl.sterowanie.daj_pliki = partial(pliki_rozmowy.daj_do_zadania, katalog)
        miejsce = zl.miejsce
        postep = Postep(self.kanal, miejsce, lambda nr, tekst: self._zapisz_kamila(miejsce, nr, tekst))
        postep.zatrzymaj = getattr(zl.sterowanie, "id", None)
        postep.en = kolejka.zleca_po_angielsku(zl)
        if (w_kolejce := postep.zatrzymaj) is not None and miejsce.watek:
            postep.utrwal = lambda zapis: kolejka.zapisz_postep(w_kolejce, zapis)
            if zapis := kolejka.postep_zapisany(w_kolejce):
                postep.przedtem = zapis["s"]
                if zapis["zywa"] or zapis.get("wroci"):
                    postep.przejmij(zapis["nr"], zapis["linie"])
                if zapis.get("wroci"):  # po przerwie bywają pod nią nowe wiadomości: schodzi na dół
                    postep.przenies()
        prywatna = bool(zl.prywatna)
        if not miejsce.watek:
            # Rutyna pracuje w tle bez wiadomości „Kamil pracuje…”: osoba dostaje sam wynik.
            return replace(zl, uwagi=tuple(uwagi)), katalog, postep
        if hasattr(zl.sterowanie, "przenies_postep"):
            zl.sterowanie.przenies_postep = postep.przenies
        if (patrza := getattr(zl.sterowanie, "przy_czynnosci", None)) is not None:
            w_jezyku = "en" if postep.en else "pl"
            # Na kanale czytają też inni: nazwa pliku, strona i szukane słowa zostają w rozmowie prywatnej.
            patrza.append(lambda c: postep.czynnosc(c.tekst(w_jezyku, szczegol=prywatna)))
        zl = replace(
            zl,
            zalaczniki=katalog or zl.zalaczniki,
            uwagi=tuple(uwagi),
            w_kolejce=lambda nr: self._w_kolejce(zl, nr, getattr(zl.sterowanie, "id", None)),
            postep=postep.dodaj,
            zaczynam=postep.start,
            w_tle=po_tle.PoTle(self, zl),
        )
        if hasattr(zl.sterowanie, "przy_formularzu") and getattr(zl.sterowanie, "rutyna", None) is None:
            zl.sterowanie.przy_formularzu = partial(self._formularz_od_razu, zl)
        return zl, katalog, postep

    def _w_kolejce(self, zl: Zlecenie, nr: int, zlecenie: int | None = None) -> None:
        from openkamil import kolejka

        if zl.sam or getattr(zl.sterowanie, "rutyna", None) is not None:
            return  # nikt na nic teraz nie czeka: „jest w kolejce” byłoby tylko szumem na kanale
        k = kolejka.aktywna()
        if zlecenie is not None and k is not None and k.zapowiedziane(zlecenie):
            return  # osoba już wie, że zlecenie czeka; druga wiadomość z innym numerem tylko myli
        self.kanal.odpisz(zl.miejsce, kolejka.po_ludzku(W_KOLEJCE.format(nr=nr), zl), None)

    def zlec_gotowe(self, zespol: str, osoba: str, rozmowa: str, nota: str, polecenie: str) -> None:
        """Gotowe zadanie z przycisku poza wątkiem (Biurko): nota otwiera nowy wątek w rozmowie prywatnej osoby, a praca
        idzie zwykłą drogą. Polecenie napisał program, więc nie liczy się jako słowa osoby do zgody."""
        nr = self.kanal.napisz(rozmowa, nota)
        if not nr:
            raise RuntimeError("wiadomość z zadaniem nie wyszła")
        m = Miejsce(self.kanal.nazwa, zespol, rozmowa, nr)
        self._zapisz_kamila(m, nr, nota)
        with sesja() as s:
            dziennik.prowadz(s, m, osoba, zamkniety=True)
            zl = zlecenie_w_watku(s, m, osoba, nr, polecenie, True, tekst_programu=True)
        self._zlec(zl, nr)

    def _prawdziwe(self, m: Miejsce) -> Miejsce:
        """Pod jakim numerem ta rozmowa jest w zdarzeniach komunikatora. Do osoby można pisać na jej własny numer, ale
        jej odpowiedzi przychodzą z numerem rozmowy."""
        f = getattr(self.kanal, "prawdziwe", None)
        return m if f is None else f(m)

    def _zapisz_kamila(self, m: Miejsce, nr: str, tekst: str | None) -> None:
        """Wiadomość Kamila w trakcie pracy do historii wątku (Kamil widzi ją przy kolejnym zleceniu). None: usunięta."""
        m = self._prawdziwe(m)
        rodzaj = Rodzaj.USUNIECIE if tekst is None else Rodzaj.WIADOMOSC
        with sesja() as s:
            dziennik.dopisz(
                s,
                Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, rodzaj, nr, tekst=tekst, od_kamila=True),
                m.watek,
            )

    def _prowadz_zlecenie(self, zl: Zlecenie, wiadomosc: str, postep: Postep | None = None) -> None:
        if not zl.tekst and not zl.nagrania:
            self._odpisz(zl, PUSTE_ZLECENIE)
            return
        self._znak_pracy(zl, wiadomosc, True)
        try:
            wynik = None
            if zl.nagrania:
                zl, wynik = self._posluchaj(zl, wiadomosc, postep)
            if wynik is None:
                wynik = zbieranie.przed_zleceniem(self, zl, wiadomosc)
            if wynik is None:
                wynik = self.wykonawca(zl)
        except Exception:
            log.exception("zlecenie nie powiodło się")
            wynik = BLAD
        finally:
            self._znak_pracy(zl, wiadomosc, False)
        if wynik is BLAD and zl.sterowanie is not None and hasattr(zl.sterowanie, "wynik"):
            zl.sterowanie.wynik(False, "błąd po stronie Kamila")
        if hasattr(zl.sterowanie, "domknij") and not zl.sterowanie.odlozone:  # odłożone wróci i weźmie dopiski
            zl.sterowanie.domknij()
        wynik = _z_wznowieniem(zl, wynik)
        if postep is not None:
            # Stan zamykamy przed wynikiem: gdy odpowiedź jest w wątku, nic nad nią już nie „pracuje”.
            pyta = isinstance(wynik, Odpowiedz) and bool(wynik.pytania)
            # Zatrzymane, przerwane (limit, płatność, awaria…) albo nieudane: to nie jest skończona praca.
            zatrzymane = bool(
                getattr(zl.sterowanie, "czy_zatrzymane", False)
                or getattr(zl.sterowanie, "odlozone", False)
                or getattr(zl.sterowanie, "ok", None) is False
            )
            if wynik is BLAD or zatrzymane:
                wstrzymane = getattr(zl.sterowanie, "wstrzymane", False)
                postep.zakoncz(Stan.WSTRZYMANE if wstrzymane else Stan.PRZERWANE)
                wroci = wstrzymane or getattr(zl.sterowanie, "odlozone", False)
                if wroci and postep.nr is not None and postep.utrwal is not None:
                    w = postep.widok()  # wróci sama: dalszy ciąg przejmie tę wiadomość zamiast stawiać drugą
                    zapis = {"nr": postep.nr, "s": w.minuty * 60, "linie": list(w.linie), "zywa": False}
                    postep.utrwal({**zapis, "wroci": True})
            elif pyta:
                postep.zakoncz(Stan.PYTA)
            else:
                _zakoncz_z_kartami(postep, wynik)
        if getattr(zl.sterowanie, "odlozone", False):
            # Uwagi o plikach pójdą z właściwą odpowiedzią, gdy praca się skończy.
            zl = replace(zl, uwagi=())
        doszla: bool | None = False
        try:
            self._odpisz(zl, wynik)
            doszla = True
        except NieOddane:
            if getattr(zl.sterowanie, "przechowa", False):
                doszla = None  # odpowiedź jeszcze dojdzie: wiadomość o pracy poprawimy razem z nią
            raise
        finally:
            if postep is not None and doszla is not None:
                postep.po_odpowiedzi(doszla)

    def _posluchaj(self, zl: Zlecenie, wiadomosc: str, postep: Postep | None) -> tuple[Zlecenie, str | None]:
        """Głosówki i nagrania z tej wiadomości jako tekst. Słowa z głosówki trafiają też do historii wątku."""
        from openkamil import kolejka, po_tle

        prosba = getattr(self.wykonawca, "prosba", None)
        zlecone = zl
        powiedz = None if postep is None else lambda t: postep.dodaj(kolejka.po_ludzku(t, zlecone))
        zl, glos, odpowiedz = glosowki.posluchaj(zl, powiedz, prosba=prosba is not None and prosba(zl))
        zl = replace(zl, w_tle=po_tle.PoTle(self, zl))  # zadanie w tle wraca z tym, co osoba powiedziała
        if glos and wiadomosc and zl.miejsce.watek:
            m = zl.miejsce
            with sesja() as s:
                dziennik.dopisz(
                    s,
                    Zdarzenie(
                        m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.EDYCJA, wiadomosc, zl.zlecajacy, tekst=zl.tekst
                    ),
                    m.watek,
                )
        if glos and odpowiedz is None and "plik_czytaj" not in (zl.nota or "") and self._glos_na_karte(zl):
            odpowiedz = ""  # Kamil dokańcza zadanie z karty: tutaj nie ma już nic do powiedzenia
        return zl, odpowiedz

    def _odpisz(self, zl: Zlecenie, odpowiedz: str | Odpowiedz) -> None:
        if not zl.miejsce.watek:
            self._odpisz_nowa(zl, odpowiedz)
            return
        zl = replace(zl, miejsce=self._prawdziwe(zl.miejsce))
        wzmianka = None if zl.prywatna else zl.zlecajacy
        tekst = _tresc(zl, odpowiedz)
        pliki = odpowiedz.pliki if isinstance(odpowiedz, Odpowiedz) else ()
        log.info("odpowiedź w wątku: %s, plików %d", type(odpowiedz).__name__, len(pliki))
        powod, dopisek = None, ""
        bez_plikow, zostaly = tekst, ()  # gdy i tekst nie wyjdzie: pliki, które na pewno nie poszły, pójdą razem z nim
        if pliki:
            # Najpierw pliki, potem tekst: odpowiedź nie może mówić „w załączniku”, gdy pliku w wątku nie ma.
            if (powod := self._wyslij_pliki(zl.miejsce, pliki, zl.zlecajacy, _nadawca(odpowiedz))) is not None:
                dopisek = f"{_nie_doszedl(zl, powod, pliki)}\n\n"
                tekst = f"{dopisek}{tekst}"
                zostaly, uwaga = _na_pozniej(zl, powod, pliki)
                bez_plikow = "\n\n".join(t for t in (uwaga, bez_plikow) if t)
        if zl.uwagi:
            tekst, bez_plikow = f"{tekst}\n\n{_uwagi(zl)}", f"{bez_plikow}\n\n{_uwagi(zl)}"
        przycisk = isinstance(odpowiedz, Odpowiedz) and odpowiedz.przycisk is not None
        if not re.sub(r"[\s\u200b-\u200d\u2060\ufeff]", "", tekst or "") and not przycisk:
            # Kamil nie ma nic do powiedzenia (np. „cicho siedź”, sprawy prywatne w wątku): milczy. Sama wzmianka
            # bez treści to pusta wiadomość w wątku.
            self._karty(zl, odpowiedz)
            return
        tekst = _ze_spoznieniem(zl, tekst)
        gdzie = self._jako(zl.miejsce, _nadawca(odpowiedz))
        try:
            with _z_serwerem(zl, zl.miejsce, zl.prywatna, tekst) as wysylane:
                if isinstance(odpowiedz, Odpowiedz) and odpowiedz.przycisk is not None:
                    nr = self.kanal.odpisz(gdzie, wysylane, wzmianka, przycisk=odpowiedz.przycisk)
                else:
                    nr = self.kanal.odpisz(gdzie, wysylane, wzmianka)
        except Exception as e:
            cala = odpowiedz if isinstance(odpowiedz, Odpowiedz) else Odpowiedz("")
            zostaly = (*zostaly, *getattr(e, "nie_poszly", ()))  # mail: pliki idą razem z tekstem
            raise NieOddane(replace(cala, tekst=bez_plikow, pliki=zostaly), e) from e
        if nr:
            if przycisk:
                from openkamil import kolejka

                if (k := kolejka.aktywna()) is not None:
                    k.zapamietaj_przycisk(odpowiedz.przycisk, gdzie, nr, wysylane, wzmianka)
            _odpowiedziano(zl)
            zl = replace(zl, miejsce=self._prawdziwe(zl.miejsce))
            m = zl.miejsce
            with sesja() as s:
                dziennik.dopisz(
                    s,
                    Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, nr, tekst=tekst, od_kamila=True),
                    m.watek,
                )
        self._karty(zl, odpowiedz)
        if nr and powod is not None and not przycisk:  # „Wyślij plik jeszcze raz” zamiast propozycji następnego kroku
            bez = (wysylane.replace(dopisek, "", 1), tekst.replace(dopisek, "", 1))
            if ponow_pliki.po_porazce(self, zl, zl.miejsce, nr, *bez, wzmianka, powod, pliki):
                return
        if nr:
            nastepny_krok.po_odpowiedzi(self, zl, odpowiedz, nr, tekst)

    def _odpisz_nowa(self, zl: Zlecenie, odpowiedz: str | Odpowiedz) -> None:
        """Wynik bez wątku (rutyna): nowa wiadomość w rozmowie, a pliki i karty w jej wątku."""
        tekst = _tresc(zl, odpowiedz)
        wynik = odpowiedz.tekst if isinstance(odpowiedz, Odpowiedz) else odpowiedz
        if zl.uwagi:
            tekst = f"{tekst}\n\n{_uwagi(zl)}"
        # Przycisk akcji („Dokończ”) nie ma adresu: wtedy wystarczy treść.
        if isinstance(odpowiedz, Odpowiedz) and odpowiedz.przycisk is not None and odpowiedz.przycisk.adres:
            tekst = f"{tekst}\n\n{odpowiedz.przycisk.etykieta}: {odpowiedz.przycisk.adres}"
        if not re.sub(r"[\s\u200b-\u200d\u2060\ufeff]", "", tekst or ""):
            return  # nic do powiedzenia: rutyna milczy
        tekst = _ze_spoznieniem(zl, tekst)
        m, zrodlo, prywatnie = zl.miejsce, zl.miejsce, zl.prywatna
        po = None
        cala, od_nowa = odpowiedz, True
        watek, wzmianka, cofnij, mailem = "", None, None, False
        if (rutyna := getattr(zl.sterowanie, "rutyna", None)) is not None:
            from openkamil import kolejka
            from openkamil.rutyny.zgody_rutyn import MAIL_I_KARTY, cel_wysylki, watek_zadania

            pliki = odpowiedz.pliki if isinstance(odpowiedz, Odpowiedz) else ()
            # Zgoda; bez niej wpis czeka na karcie u osoby, która założyła zadanie.
            st = zl.sterowanie
            cel = cel_wysylki(rutyna, self.kanal, m, tekst, pliki, st.pochodzenie, st.opisane, zl.prywatna)
            if cel is None:
                return  # zadanie usunięte w trakcie pracy
            zl.sterowanie.wpis, zl.sterowanie.gotowe_pliki = cel.wpis, pliki
            if cel.czeka:  # cudze zadanie, a nie ma jak pisać do tej osoby: wynik czeka na nią w kolejce
                if zl.sterowanie.cisza is None:
                    zl.sterowanie.oddane = wynik
                calosc = cala if isinstance(cala, Odpowiedz) else Odpowiedz(cala)
                if zl.uwagi:
                    calosc = replace(calosc, tekst=f"{calosc.tekst}\n\n{_uwagi(zl)}")
                raise NieOddane(calosc, NaOsobe())
            if cel.w_aplikacji:
                if cel.szkice:
                    odpowiedz = odpowiedz if isinstance(odpowiedz, Odpowiedz) else Odpowiedz(odpowiedz)
                    odpowiedz = replace(odpowiedz, szkice=odpowiedz.szkice + cel.szkice)
                with _z_serwerem(zl, cel.miejsce, True, cel.tekst) as wysylane:
                    self._zostaw_w_aplikacji(zl, rutyna, cel.miejsce, wysylane, odpowiedz)
                if zl.sterowanie.cisza is None:
                    zl.sterowanie.oddane = wynik
                return
            if not cel.ok:
                zl.sterowanie.wynik(False, cel.blad)
            if zl.sterowanie.cisza is None:  # przy ciszy idą tylko uwagi, a to nie jest wynik zadania
                zl.sterowanie.oddane = wynik
            if not cel.tekst:  # wynik poszedł mailem; w rozmowie tylko karty z pracy, jeśli są
                zl.sterowanie.doszlo = True
                if not (
                    isinstance(odpowiedz, Odpowiedz) and (odpowiedz.szkice or odpowiedz.prosby or odpowiedz.pytania)
                ):
                    return
                cel.tekst, odpowiedz = kolejka.po_ludzku(MAIL_I_KARTY, zl), replace(odpowiedz, pliki=())
                mailem = True
            # Bez przekierowania: jednorazowe z wątku wraca do tego wątku.
            if cel.miejsce.rozmowa == m.rozmowa and cel.wpis is not False:
                watek, wzmianka = watek_zadania(rutyna, m)
            m, tekst, po = cel.miejsce, cel.tekst, cel.po
            # Zdanie o serwerze tylko przy wyniku, który zostaje w prywatnej rozmowie zadania.
            prywatnie = prywatnie and not mailem and m.rozmowa == zrodlo.rozmowa
            # Zgoda i miejsce są sprawdzane na nowo przy każdej próbie, więc ponawiamy tylko zwykły wpis: mail już
            # poszedł, a karta z mailem czeka w aplikacji. Kartę z wpisem można cofnąć i zrobić od nowa.
            cofnij = cel.cofnij
            od_nowa = not mailem and (not cel.szkice or cofnij is not None) and cel.ok
            if cel.szkice:  # mail albo wpis czeka na zgodę: karta w rozmowie
                odpowiedz = odpowiedz if isinstance(odpowiedz, Odpowiedz) else Odpowiedz(tekst)
                # Pliki maila są w szkicu; pliki wpisu człowiek ma obejrzeć w tym samym wątku.
                pliki = odpowiedz.pliki if cofnij is not None else ()
                odpowiedz = replace(odpowiedz, tekst=tekst, szkice=odpowiedz.szkice + cel.szkice, pliki=pliki)
            if isinstance(odpowiedz, Odpowiedz) and (cel.szkice or mailem or not cel.ok):
                odpowiedz = replace(odpowiedz, nadawca=None)  # to słowa programu, nie specjalisty
        gdzie = self._jako(replace(m, watek=watek), _nadawca(odpowiedz))
        try:
            with _z_serwerem(zl, m, prywatnie, tekst) as wysylane:
                if watek:  # odpowiedź w wątku, w którym o to proszono (pliki i karty też tam)
                    nr = self.kanal.odpisz(gdzie, wysylane, wzmianka)
                elif isinstance(gdzie, Jako):
                    nr = self.kanal.napisz_jako(gdzie, wysylane)
                else:
                    nr = self.kanal.napisz(m.rozmowa, wysylane)
        except Exception as e:
            if not od_nowa:
                raise
            if cofnij is not None:
                cofnij()
            cala = cala if isinstance(cala, Odpowiedz) else Odpowiedz(cala)
            reszta = f"{cala.tekst}\n\n{_uwagi(zl)}" if zl.uwagi else cala.tekst
            raise NieOddane(replace(cala, tekst=reszta), e) from e
        if po is not None:
            po(nr)
        if not nr:
            if rutyna is not None:
                zl.sterowanie.oddane = None  # nie wiadomo, czy doszło: następnym razem nie uznajemy tego za znane
            return
        _odpowiedziano(zl)
        m = self._prawdziwe(replace(m, watek=watek or nr))
        with sesja() as s:
            dziennik.dopisz(
                s,
                Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, nr, tekst=tekst, od_kamila=True),
                m.watek,
            )
        zl = replace(zl, miejsce=m)
        pliki = odpowiedz.pliki if isinstance(odpowiedz, Odpowiedz) else ()
        if pliki and (powod := self._wyslij_pliki(m, pliki, zl.zlecajacy, _nadawca(odpowiedz))) is not None:
            if not ponow_pliki.po_porazce(self, zl, m, nr, wysylane, tekst, wzmianka, powod, pliki):
                self._odpisz_krotko(m, _nie_doszedl(zl, powod, pliki))
        self._karty(zl, odpowiedz)

    def oddaj_inaczej(self, zl: Zlecenie, odpowiedz: Odpowiedz, prywatnie: bool) -> bool:
        """Gotowy wynik, którego nie da się oddać w miejscu prośby: w rozmowie prywatnej osoby, która zleciła, albo
        (`prywatnie` False lub nie ma takiej rozmowy) w aplikacji, gdy to jej komputer. False: nie ma jak do niej dojść,
        a nikt inny wyniku nie zobaczy."""
        from openkamil.rutyny import aplikacja, zgody_rutyn

        osoba = zl.od_innej or zl.zlecajacy  # praca na koncie właściciela za jego zgodą: wynik jest dla proszącego
        cel = zgody_rutyn.miejsce_alarmu(None, self.kanal, zl.miejsce, osoba, "", prywatnie)
        if cel is None:
            return False
        if cel.kanal == aplikacja.KANAL:
            tekst, p = odpowiedz.tekst, odpowiedz.przycisk
            if p is not None and p.adres:
                tekst = f"{tekst}\n\n{p.etykieta}: {p.adres}"
            with _z_serwerem(zl, cel, True, _ze_spoznieniem(zl, tekst)) as wysylane:
                self._zostaw_w_aplikacji(zl, None, cel, wysylane, odpowiedz, tytul=" ".join(zl.wlasne.split()))
        else:
            self._odpisz(replace(zl, miejsce=cel, zlecajacy=osoba, prywatna=True), odpowiedz)
        return True

    def _zostaw_w_aplikacji(
        self, zl: Zlecenie, rutyna: int | None, m: Miejsce, tekst: str, odpowiedz: str | Odpowiedz, tytul: str = ""
    ) -> None:
        """Wynik, którego komunikator nie ma jak dostarczyć: czeka w aplikacji, z plikami i kartami."""
        from openkamil.rutyny.aplikacja import KanalAplikacji

        aplikacja = KanalAplikacji()
        nr = aplikacja.napisz(m.rozmowa, tekst)
        if rutyna is not None:
            aplikacja.przypisz_rutyne(nr, rutyna)
        elif tytul:
            aplikacja.zatytuluj(nr, tytul)
        if isinstance(odpowiedz, Odpowiedz):
            if odpowiedz.pliki:
                aplikacja.wyslij_pliki(replace(m, watek=nr), odpowiedz.pliki)
            for id_ in _do_decyzji(odpowiedz.szkice):
                aplikacja.karta(replace(m, watek=nr), id_)
            w_oknie = Rozmowa(aplikacja, self.wykonawca)  # pytania i prośby też czekają w aplikacji
            w_oknie._karty(replace(zl, miejsce=replace(m, watek=nr)), replace(odpowiedz, szkice=()))
        _odpowiedziano(zl)

    def _jako(self, m: Miejsce, nadawca: Nadawca | None) -> Miejsce:
        """Dokąd wysłać. Komunikator, który umie podpisać wiadomość specjalistą, dostaje go razem z miejscem."""
        return jako(m, nadawca) if getattr(self.kanal, "wlasny_nadawca", False) is True else m

    def _wyslij_pliki(
        self, miejsce: Miejsce, pliki: tuple[Path, ...], kto: str | None = None, nadawca: Nadawca | None = None
    ) -> str | None:
        """None: pliki są w wątku. Tekst: dlaczego nie (prostymi słowami), z losem każdego pliku (`NieDoszly`)."""
        wyslij = getattr(self.kanal, "wyslij_pliki", None)
        if wyslij is None:
            return "ten komunikator nie przyjmuje jeszcze plików od Kamila"
        try:
            powod = wyslij(self._jako(miejsce, nadawca), pliki)
        except Exception:
            log.exception("pliki do wątku")
            return "usterka po mojej stronie"
        w_watku = pliki if powod is None else getattr(powod, "w_watku", ())
        if w_watku:
            from openkamil import pliki_oddane

            pliki_oddane.oddane(self._prawdziwe(miejsce), w_watku, kto or "")
        return powod

    def _karty(self, zl: Zlecenie, odpowiedz: str | Odpowiedz) -> None:
        # Karta zgody pod odpowiedzią: jedna wiadomość na szkic, żeby każdą dało się rozstrzygnąć osobno.
        karta = getattr(self.kanal, "karta", None)
        if isinstance(odpowiedz, Odpowiedz) and odpowiedz.szkice and karta is not None:
            for id_ in _do_decyzji(odpowiedz.szkice):
                try:
                    karta(self._jako(zl.miejsce, _nadawca(odpowiedz)), id_)
                except Exception:
                    log.exception("nie udało się pokazać karty zgody szkicu %s", id_)
        if isinstance(odpowiedz, Odpowiedz) and odpowiedz.prosby:
            self._karty_prosb(zl, odpowiedz.prosby, odpowiedz.nadawca)
        if isinstance(odpowiedz, Odpowiedz) and odpowiedz.pytania:
            self._karty_pytan(zl, odpowiedz.pytania, odpowiedz.nadawca)

    def wznow_po_pytaniach(self, zl: Zlecenie, a: pytania.Ankieta) -> None:
        """Komplet odpowiedzi na karcie: Kamil dokańcza zlecenie `zl`, w którym zapytał."""
        from openkamil import formularze_w_toku, pytania

        if formularze_w_toku.dopisz(a):
            return  # praca jeszcze trwa: dane trafiły do niej, a nie do drugiej obok
        self.wznow(
            zl.miejsce,
            zl.zlecajacy,
            None,
            pytania.polecenie_wznowienia(a),
            zl.prywatna,
            wznowienie=a.wznowienie,
            wiadomosc=a.wiadomosc,
            zalaczniki=a.pliki,
            od_innej=zl.od_innej,
            tekst_programu=zl.tekst_programu,
            slowa=pytania.slowa_czlowieka(a, zl.wlasne),
            ciag=zl.ciag,
        )

    def wznow_po_prosbie(self, zl: Zlecenie, p: uwaga.Prosba) -> None:
        """„Gotowe” na karcie prośby: Kamil dokańcza zlecenie `zl`, w którym poprosił o pomoc."""
        from openkamil import uwaga

        self.wznow(
            zl.miejsce,
            zl.zlecajacy,
            None,  # klik widać na karcie, a pracę po „Kamil pracuje…”
            uwaga.polecenie_wznowienia(p),
            zl.prywatna,
            od_innej=zl.od_innej,
            tekst_programu=zl.tekst_programu,
            slowa=zl.wlasne,
            ciag=zl.ciag,
        )

    def _karty_pytan(self, zl: Zlecenie, ids: tuple[str, ...], nadawca: Nadawca | None = None) -> None:
        """Karta z pytaniami pod odpowiedzią: jedno pytanie naraz, odpowiedzi do kliknięcia, „Nie wiem” i własna
        odpowiedź. Po ostatniej odpowiedzi Kamil pracuje dalej w tej samej sesji programu dostawcy."""
        from openkamil import karty_po_restarcie, pytania

        for id_ in ids:
            if (a := pytania.ankieta(id_)) is not None and a.pokazana and a.stan == pytania.CZEKA:
                karty_po_restarcie.zapamietaj(zl, a)  # człowiek widzi ją od dawna, doszła tylko sesja pracy
                continue
            try:
                self._karta_pytan(zl, id_, nadawca)
            except Exception:
                log.exception("nie udało się pokazać karty pytań %s", id_)
            if (a := pytania.ankieta(id_)) is not None and a.wznow is not None:
                karty_po_restarcie.zapamietaj(zl, a)

    def _karta_pytan(self, zl: Zlecenie, id_: str, nadawca: Nadawca | None = None) -> pytania.Ankieta | None:
        from openkamil import pytania

        karta = getattr(self.kanal, "karta_pytan", None)
        a = pytania.przypisz(
            id_,
            miejsce=zl.miejsce,
            # Zlecenie po odpowiedziach to dalszy ciąg tego samego zadania: Kamil dostaje oryginalne, nie odpowiedzi.
            zadanie=pytania.zadanie_z(zl.tekst),
            wznow=partial(self.wznow_po_pytaniach, zl),
            odswiez=getattr(self.kanal, "odswiez_pytania", None),
            na_kanale=not zl.prywatna,
        )
        if a is not None and karta is not None:
            a.wiadomosc = karta(self._jako(zl.miejsce, nadawca), a)
        return a

    def _formularz_od_razu(self, zl: Zlecenie, id_: str) -> bool:
        """Formularz albo karta z pytaniami w wątku jeszcze w trakcie pracy: człowiek odpowiada, a Kamil robi to, co od
        odpowiedzi nie zależy."""
        from openkamil import karty_po_restarcie

        if getattr(self.kanal, "karta_pytan", None) is None:
            return False
        try:
            a = self._karta_pytan(zl, id_)
        except Exception:
            log.exception("karta %s nie wyszła w trakcie pracy, pójdzie z odpowiedzią", id_)
            return False
        if a is None:
            return False
        a.pokazana = True
        karty_po_restarcie.zapamietaj(zl, a)
        return True

    def _karty_prosb(self, zl: Zlecenie, ids: tuple[str, ...], nadawca: Nadawca | None = None) -> None:
        """Karta „Wymaga uwagi” pod odpowiedzią: Kamil czeka na człowieka (logowanie, kod, captcha…). Gotowe wznawia
        pracę w tym wątku, także gdy człowiek kliknie Gotowe w pasku okna przeglądarki."""
        from openkamil import karty_po_restarcie, uwaga

        karta = getattr(self.kanal, "karta_prosby", None)
        odswiez = getattr(self.kanal, "odswiez_prosbe", None)
        wznow = partial(self.wznow_po_prosbie, zl)

        for id_ in ids:
            p = uwaga.przypisz(id_, miejsce=zl.miejsce, zadanie=zl.tekst, wznow=wznow, odswiez=odswiez, slowa=zl.wlasne)
            if p is None:
                continue
            try:
                if karta is not None:
                    p.wiadomosc = karta(self._jako(zl.miejsce, nadawca), p)
            except Exception:
                log.exception("nie udało się pokazać karty prośby %s", id_)
            if p.wznow is not None:  # kafelek w oknie aplikacji wraca do zadania sam
                karty_po_restarcie.zapamietaj(zl, p)


def _zakoncz_z_kartami(postep: Postep, wynik: str | Odpowiedz) -> None:
    """Bez karty o końcu pracy mówi sama odpowiedź. Z kartą: czeka, a po jej rozstrzygnięciu pasek mówi, co
    naprawdę się stało. Liczy się stan kart, nie słowa odpowiedzi, więc działa dla każdej karty i komunikatora."""
    from openkamil import szkice, uwaga

    karty = wynik.szkice if isinstance(wynik, Odpowiedz) else ()
    otwarte = (szkice.CZEKA, szkice.ZATWIERDZONY)  # zatwierdzony: właśnie się wykonuje
    zgody = [i for i in karty if (sz := szkice.szkic(i)) is not None and sz.stan in otwarte]
    prosby = [p.id for p in uwaga.czekajace(wynik.prosby)] if isinstance(wynik, Odpowiedz) else []
    if not zgody and not prosby:
        postep.zakoncz(Stan.ODPOWIEDZ)
        return
    postep.zakoncz(Stan.ZGODA if zgody else Stan.POMOC)
    if postep.nr is not None:
        w = postep.widok()
        zapis = {"nr": postep.nr, "minuty": w.minuty, "linie": list(w.linie), "en": postep.en, "karty": zgody}
        for i in zgody:
            szkice.zapamietaj_pasek(i, zapis)
    _sluchaj_kart(postep, zgody, prosby)


def odtworz_pasek(id_: int) -> None:
    """Po restarcie aplikacji nikt nie pilnuje paska nad kartą: odtwarzamy go z zapisu i ustawiamy stan z kart."""
    from openkamil import kolejka, szkice

    d, sz, k = szkice.pasek(id_), szkice.szkic(id_), kolejka.aktywna()
    r = k.rozmowa_kanalu(sz.kanal) if d and sz and sz.kanal and k else None
    if r is None:
        return
    miejsce = Miejsce(sz.kanal, (sz.zespol or "").removeprefix(f"{sz.kanal}:"), sz.rozmowa, sz.watek)
    postep = Postep.z_zapisu(r.kanal, miejsce, d["nr"], d["minuty"], d["linie"])
    postep.en = bool(d.get("en"))
    if postep.zywa:
        _sluchaj_kart(postep, d["karty"], [], sluchaj=False)


def _sluchaj_kart(postep: Postep, zgody: list[int], prosby: list[int], *, sluchaj: bool = True) -> None:
    """Pasek nad kartami: gdy wszystkie są rozstrzygnięte, mówi, co się stało."""
    from openkamil import po_zgodzie, szkice, uwaga

    otwarte = (szkice.CZEKA, szkice.ZATWIERDZONY)
    zamkniete: list[str] = []  # stany próśb, które człowiek już zamknął

    def po_karcie() -> None:
        rozstrzygniete = [sz for i in zgody if (sz := szkice.szkic(i)) is not None]
        stany = {sz.stan for sz in rozstrzygniete}
        if stany & set(otwarte):
            return
        wykonane = stany & {szkice.WYKONANY, szkice.BLAD}
        if len(zamkniete) < len(prosby):
            postep.po_karcie(Stan.POMOC)
        elif wykonane and any(map(po_zgodzie.jest_ciag, rozstrzygniete)):
            postep.po_karcie(Stan.KROK)  # karta była krokiem: Kamil wraca do zadania pod spodem (po_zgodzie.py)
        elif szkice.BLAD in stany:
            postep.po_karcie(Stan.NIEUDANE)
        elif szkice.WYKONANY in stany:
            postep.po_karcie(Stan.GOTOWE)
        elif szkice.WYGASL in stany:  # po zrobionej: „nic nie zrobione” byłoby nieprawdą
            postep.po_karcie(Stan.WYGASLA)
        elif stany == {szkice.ZASTAPIONY}:
            postep.po_karcie(Stan.KROK)  # nowsza karta jest pod spodem
        elif stany == {szkice.ODRZUCONY} and all(sz.wycofana for sz in rozstrzygniete):
            postep.po_karcie(Stan.WYCOFANE)
        elif stany:
            postep.po_karcie(Stan.ODRZUCONE)
        elif uwaga.WYGASLO in zamkniete:
            postep.po_karcie(Stan.PRZERWANE)
        else:
            postep.po_karcie(Stan.KROK if uwaga.ZROBIONE in zamkniete else Stan.ODRZUCONE)

    def po_prosbie(stan: str) -> None:
        zamkniete.append(stan)
        po_karcie()

    for i in zgody if sluchaj else ():
        szkice.przy_rozstrzygnieciu(i, po_karcie)
    for id_ in prosby:
        uwaga.przy_koncu(id_, po_prosbie)
    po_karcie()  # karta rozstrzygnięta, zanim zaczęliśmy słuchać
