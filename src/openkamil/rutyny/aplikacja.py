"""Stałe zadania i przypomnienia bez komunikatora: wynik „W aplikacji”.

`KanalAplikacji` udaje komunikator dla zegara i kolejki zleceń, ale nic nie wysyła na zewnątrz: każdą wiadomość
zapisuje w bazie (`WiadomoscAplikacji`). Aplikacja OpenKamil odbiera nieodebrane wiadomości, pokazuje je jako wpis
w zleceniu (to samo zlecenie, w którym o nie proszono, albo nowe) i powiadomienie systemowe. Zapis w bazie przeżywa
restart: wiadomość, której aplikacja nie odebrała (zamknięta), czeka na nią.

`wykonawca_aplikacji` robi zadanie tak jak okno aplikacji: na koncie właściciela, z jego pamięcią."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, update

from openkamil import pytania, uwaga
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, WiadomoscAplikacji
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Zlecenie
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANAL = "aplikacja"
ROZMOWA = "aplikacja"  # stałe zadanie założone w Zaplanowanych: wynik jako nowe zlecenie w aplikacji
WLASCICIEL = "ty"
MAX_LISTA = 50
MAX_TRESC = 400
SKAD = tu("okno aplikacji OpenKamil")
# Wiadomość -> prośby o pomoc i ich opis w treści. Okno pokazuje prośbę jako kafelek z „Gotowe”; opis w treści zostaje
# na wypadek, gdy prośby już nie ma (restart, minął jej czas).
_prosby: dict[int, list[tuple[str, str]]] = {}
_formularze: dict[int, list[tuple[str, str]]] = {}  # to samo dla formularzy


def miejsce(zlecenie: str | None) -> Miejsce:
    """Miejsce rozmowy z okna aplikacji: `zlecenie` to numer zlecenia w aplikacji (pusty: nowe zlecenie)."""
    return Miejsce(KANAL, "", zlecenie or ROZMOWA, zlecenie or ROZMOWA)


def _watek(rozmowa: str | None) -> str | None:
    """Zlecenie w aplikacji, do którego dopisać wiadomość (None: nowe zlecenie)."""
    return None if not rozmowa or rozmowa == ROZMOWA else rozmowa[:64]


def _zapisz(watek: str | None, tekst: str, rutyna_id: int | None = None) -> str:
    with sesja() as s:
        w = WiadomoscAplikacji(
            utworzono=datetime.now(UTC), watek=watek, rutyna_id=rutyna_id, tytul="", tekst=tekst, odebrana=False
        )
        s.add(w)
        s.flush()
        return str(w.id)


def _dopisz(nr: str, **zmiany: Callable[[list], list]) -> None:
    """Dopisuje do listy JSON (pliki, szkice) wiadomości nr."""
    if not nr.isdigit():
        return
    with sesja() as s:
        w = s.get(WiadomoscAplikacji, int(nr))
        if w is None:
            return
        for pole, zmiana in zmiany.items():
            setattr(w, pole, json.dumps(zmiana(json.loads(getattr(w, pole) or "[]")), ensure_ascii=False))


def _dolacz(nr: str, tekst: str) -> str:
    """Dopisuje akapit do wiadomości `nr`; gdy okno już ją pokazało, idzie nowa w tym samym zleceniu."""
    with sesja() as s:
        w = s.get(WiadomoscAplikacji, int(nr)) if nr.isdigit() else None
        if w is not None and not w.odebrana:
            w.tekst = f"{w.tekst}\n\n{tekst}".strip()
            return nr
        watek, rutyna, tytul = (w.watek, w.rutyna_id, w.tytul) if w is not None else (_watek(nr), None, "")
    nowa = _zapisz(watek, tekst, rutyna)
    with sesja() as s:
        s.get(WiadomoscAplikacji, int(nowa)).tytul = tytul
    return nowa


def _ktore(nr: str) -> str:
    """Które stałe zadanie czeka: osoba i Kamil widzą to w rozmowie, także gdy odpowiedź przyjdzie jutro."""
    with sesja() as s:
        w = s.get(WiadomoscAplikacji, int(nr)) if nr.isdigit() else None
        r = s.get(Rutyna, w.rutyna_id) if w is not None and w.rutyna_id else None
        if r is None:
            return "dokończę zadanie."
        tresc = " ".join((r.tresc or "").split())
        skrot = tresc if len(tresc) <= MAX_TRESC else tresc[:MAX_TRESC].rstrip() + "…"
        return f"dokończę zadanie „{r.nazwa}”" + ("." if tresc == r.nazwa else f": {skrot}")


class KanalAplikacji:
    """Komunikator „aplikacja”: wiadomości czekają w bazie na okno aplikacji."""

    nazwa = KANAL

    def znak_pracy(self, miejsce: Miejsce, wiadomosc: str, wlacz: bool) -> None:
        return None

    def odpisz(self, miejsce: Miejsce, tekst: str, wzmianka: str | None = None, przycisk=None) -> str | None:
        if przycisk is not None and przycisk.adres:  # przycisk akcji (np. „Dokończ”): bez adresu, wystarczy treść
            tekst = f"{tekst}\n\n{przycisk.etykieta}: {przycisk.adres}"
        if miejsce.watek.isdigit():  # odpowiedź pod wiadomością Kamila (np. pliki, uwaga): to samo zlecenie
            with sesja() as s:
                w = s.get(WiadomoscAplikacji, int(miejsce.watek))
                watek = w.watek if w is not None else None
            return _zapisz(watek, tekst)
        return _zapisz(_watek(miejsce.watek), tekst)

    def napisz(self, rozmowa: str, tekst: str) -> str | None:
        return _zapisz(_watek(rozmowa), tekst)

    def wyslij_pliki(self, miejsce: Miejsce, pliki: tuple[Path, ...]) -> str | None:
        sciezki = [str(p) for p in pliki]
        if miejsce.watek.isdigit():
            _dopisz(miejsce.watek, pliki=lambda stare: [*stare, *sciezki])
        else:
            nr = _zapisz(_watek(miejsce.watek), "")
            _dopisz(nr, pliki=lambda _stare: sciezki)
        return None

    def karta(self, miejsce: Miejsce, szkic_id: int) -> str | None:
        if miejsce.watek.isdigit():
            _dopisz(miejsce.watek, szkice=lambda stare: [*stare, szkic_id])
            return miejsce.watek
        return None

    def karta_prosby(self, miejsce: Miejsce, p: uwaga.Prosba) -> str | None:
        """Prośba o pomoc przy stałym zadaniu. Kafelek w oknie sam wraca do zadania po „Gotowe”, więc kolejka już nie."""
        p.wznow = None
        opis = f"\n{p.opis}" if p.opis else ""
        tekst = f"**{p.tytul}**{opis}\n\nGdy to zrobisz, napisz tutaj „gotowe”, a {_ktore(miejsce.watek)}"
        nr = _dolacz(miejsce.watek, tekst)
        _prosby.setdefault(int(nr), []).append((p.id, tekst))
        return nr

    def karta_pytan(self, miejsce: Miejsce, a: pytania.Ankieta) -> str | None:
        """Pytania Kamila w treści: odpowiada się zwykłą wiadomością w tym samym zleceniu. Formularz jest kafelkiem."""
        if a.formularz:
            pola = [f"- {q.tekst}{f': {q.propozycja}' if q.propozycja else ''}" for q in a.pytania]
            dol = f"Podaj te dane w jednej wiadomości, a {_ktore(miejsce.watek)}"
            tekst = "\n".join([f"**{a.tytul}**", *pola, "", dol])
            nr = _dolacz(miejsce.watek, tekst)
            _formularze.setdefault(int(nr), []).append((a.id, tekst))
            return nr
        linie = [
            f"{i}. {q.tekst}\n   Na przykład: {', '.join(f'„{o}”' for o in q.opcje)}."
            for i, q in enumerate(a.pytania, 1)
        ]
        return _dolacz(miejsce.watek, "\n".join([*linie, "", f"Odpowiedz tutaj, a {_ktore(miejsce.watek)}"]))

    def zatytuluj(self, nr: str, tytul: str) -> None:
        """Wynik zlecenia z komunikatora: w aplikacji nazywa się tak, jak prośba."""
        with sesja() as s:
            if nr.isdigit() and (w := s.get(WiadomoscAplikacji, int(nr))) is not None:
                w.tytul = tytul[:200]

    def przypisz_rutyne(self, nr: str, rutyna_id: int) -> None:
        """Wiadomość z wynikiem stałego zadania albo przypomnienia: tytuł zlecenia w aplikacji."""
        if not nr.isdigit():
            return
        with sesja() as s:
            r = s.get(Rutyna, rutyna_id)
            w = s.get(WiadomoscAplikacji, int(nr))
            if w is None:
                return
            w.rutyna_id = rutyna_id
            if r is not None:
                w.tytul = ("Przypomnienie: " if r.przypomnienie else "") + r.nazwa


def nieodebrane() -> list[dict]:
    """Wiadomości, których aplikacja jeszcze nie pokazała, najstarsze pierwsze."""
    with sesja() as s:
        wiersze = s.scalars(
            select(WiadomoscAplikacji)
            .where(WiadomoscAplikacji.odebrana.is_(False))
            .order_by(WiadomoscAplikacji.id)
            .limit(MAX_LISTA)
        ).all()
        wynik = [
            {
                "id": w.id,
                "utworzono": (w.utworzono if w.utworzono.tzinfo else w.utworzono.replace(tzinfo=UTC)).isoformat(),
                "zlecenie": w.watek,
                "rutyna": w.rutyna_id,
                "tytul": w.tytul or "",
                "tekst": w.tekst or "",
                "pliki": [Path(p) for p in json.loads(w.pliki or "[]")],
                "szkice": tuple(int(i) for i in json.loads(w.szkice or "[]")),
            }
            for w in wiersze
        ]
    for w in wynik:
        zywe = [
            (i, t)
            for i, t in _prosby.get(w["id"], ())
            if (p := uwaga.prosba(i)) and p.stan in (uwaga.CZEKA, uwaga.ZROBIONE)
        ]
        formularze = [(i, t) for i, t in _formularze.get(w["id"], ()) if pytania.czekajace((i,))]
        for _, t in (*zywe, *formularze):  # kafelek mówi to samo
            w["tekst"] = w["tekst"].replace(t, "").strip()
        w["prosby"] = tuple(i for i, _ in zywe)
        w["formularze"] = [i for i, _ in formularze]
        w["zadania"] = _zadania(w["rutyna"])
    return wynik


def _zadania(rutyna: int | None) -> list[int]:
    """Zgoda na całe stałe zadanie: pod jego wynikiem okno pokazuje „Zmień” i „Zatrzymaj”, jak karta w Slacku."""
    from openkamil import zakres
    from openkamil.pamiec import WLASCICIEL as WLASCICIEL_PAMIECI

    z = zakres.dla_rutyny(rutyna) if rutyna else None
    return [z.id] if z is not None and zakres.czyja(z.id) == WLASCICIEL_PAMIECI else []


def odebrane(ids: list[int]) -> int:
    if not ids:
        return 0
    for i in ids:
        _prosby.pop(i, None)
        _formularze.pop(i, None)
    with sesja() as s:
        return s.execute(
            update(WiadomoscAplikacji).where(WiadomoscAplikacji.id.in_(ids)).values(odebrana=True)
        ).rowcount


def wykonawca_aplikacji(katalog_pracy: Path | None = None) -> Callable[[Zlecenie], str | Odpowiedz]:
    """Stałe zadanie z aplikacji robi Kamil tak jak zlecenie z okna aplikacji: na koncie właściciela."""
    from openkamil.rutyny import czekanie
    from openkamil.wykonawca import _co_jest, wykonaj_tekst

    def wykonaj(zl: Zlecenie) -> str | Odpowiedz:
        tekst = zl.tekst
        if zl.uwagi:
            tekst += "\n\n[OpenKamil: " + " ".join(zl.uwagi) + " Tę uwagę OpenKamil sam dopisze pod Twoją odpowiedzią.]"
        if zl.nota:
            tekst += f"\n\n[OpenKamil: {zl.nota}]"
        # Dalszy ciąg po czekaniu to dalej tamta rozmowa z okna: Kamil może w niej czekać na następną rzecz.
        watek = zl.miejsce.watek if str(zl.ciag or "").startswith(czekanie.CIAG) else ROZMOWA
        w = wykonaj_tekst(
            tekst,
            "",
            None,
            katalog_pracy=katalog_pracy,
            skad=SKAD,
            zalaczniki=zl.zalaczniki,
            slowa=(zl.wlasne,),  # treść zadania układa często Kamil: zgodą są tylko słowa człowieka
            sterowanie=zl.sterowanie,
            zlecenie=zl.ciag,
            postep=zl.postep,
            wznowienie=zl.wznowienie,
            zaczynam=zl.zaczynam,
            w_kolejce=zl.w_kolejce,
            aplikacja=None if watek == ROZMOWA else watek,
        )
        if w.przerwanie is not None and zl.sterowanie is not None and hasattr(zl.sterowanie, "odloz"):
            zl.sterowanie.odloz(w.przerwanie.kiedy, w.przerwanie)  # kolejka mówi, co i kiedy, i sama wraca do zadania
            return _co_jest(w, zl)
        if zl.sterowanie is not None and hasattr(zl.sterowanie, "wynik"):
            zl.sterowanie.wynik(w.ok, None if w.ok else w.tekst)
        from openkamil.projekty import pokaz  # ma trasy z ai.api, a te sięgają tu z powrotem

        t = pokaz.z_linkami(w.tekst, w.projekty)
        if w.szkice or w.pliki or w.prosby or w.pytania:
            return Odpowiedz(t, szkice=w.szkice, pliki=w.pliki, prosby=w.prosby, pytania=w.pytania)
        return t

    return wykonaj


def zarejestruj(katalog_pracy: Path | None = None) -> None:
    """Podłącza „komunikator” aplikacji do kolejki zleceń: stałe zadania i przypomnienia z aplikacji ruszają zawsze,
    także bez Slacka i Teams."""
    from openkamil.kolejka import kolejka
    from openkamil.rozmowa.obsluga import Rozmowa

    kolejka().zarejestruj(Rozmowa(KanalAplikacji(), wykonawca_aplikacji(katalog_pracy)))


__all__ = ["KANAL", "KanalAplikacji", "miejsce", "nieodebrane", "odebrane", "wykonawca_aplikacji", "zarejestruj"]
