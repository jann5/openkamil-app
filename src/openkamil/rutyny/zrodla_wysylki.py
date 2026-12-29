"""Stałe zadanie wysyła coś narzędziem (wpis, wiadomość, mail, aplikacja, strona): czy osoba mówiła o tym, skąd jest treść.

Zgoda na wysyłkę mówi, dokąd i co wolno wysłać. Nie mówi, że Kamil może przy okazji wynieść coś z poczty, notatek albo
prywatnej rozmowy, jeśli przy zakładaniu zadania nie było o tym mowy. Taka treść za pierwszym razem staje na zwykłej
karcie tego narzędzia, a „Zatwierdź i dalej bez pytania” zapisuje to źródło w zgodzie tego zadania. Obejmuje to każdą
drogę: słowa sprzed tygodni, zgodę stałą i zgodę na całe zadanie. Jednorazowych próśb to nie dotyczy.

Które źródła są prywatne i nazwane, mówi `zrodla_zgody`, a skąd jest treść, `pochodzenie`. Wpisu z samego wyniku zadania
pilnuje `zgody_rutyn.cel_wysylki`."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from openkamil import zgody
from openkamil.db import sesja
from openkamil.jezyk_okna import dwa, polacz, wersja, z_przekladem
from openkamil.rutyny import pochodzenie, zrodla_zalozenia
from openkamil.rutyny.zrodla_zgody import nienazwane
from openkamil.szkice import WYBOR

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.rozmowa.model import Zlecenie
    from openkamil.szkice import Podglad, WidokSzkicu

log = logging.getLogger(__name__)

KLUCZ = "_zrodla"  # w argumentach działania na karcie: na jakie źródła zgodzi się „dalej bez pytania”
ZAWSZE, TERAZ = "zawsze", "teraz"

# Zmiany u samej osoby: na jej komputerze, w jej notatkach, skrzynce i ustawieniach Kamila. Nic nie wychodzi do ludzi,
# chyba że działanie ma innego odbiorcę (np. zaproszenie na spotkanie).
_U_SIEBIE = re.compile(
    r"(?:dysk_|obsidian_|mac_|wiedza_|aplikacja_|przegladarki_|baza_)|"
    r"(?:poczta_porzadkuj|poczta_podpis|konto_ai_zgoda|zadanie_zrodla|zadanie_zgoda_karta|polecenie_zgoda|powloka_zezwol_adres|wpis_usun|ekran_zatwierdz_i_zapisz|kanal_wiedza_wlacz)$"
)
_ZE_ZGODY = "narzedzie:"  # odbiorca w zgodzie na źródło dla całego narzędzia (zadanie ma już zgodę na całość)


@dataclass(frozen=True)
class Zatrzymane:
    """Wysyłka, w której jest prywatne źródło spoza słów osoby."""

    decyzja: zgody.Decyzja
    zapis: dict[str, Any] = field(default_factory=dict)  # co zapisze „dalej bez pytania”; puste: bez tego przycisku
    calosc: dict[str, Any] = field(default_factory=dict)  # co zapisze „całe zadanie” (zakres_karta.py), gdy karta je ma

    @property
    def zrodla(self) -> frozenset[str]:
        return self.decyzja.zrodla

    @property
    def dla_modelu(self) -> str:
        skad = pochodzenie.po_ludzku(self.zrodla, False) or "ze źródła, którego nie umiem nazwać"
        return (
            f" Część treści pochodzi {skad}, a ta osoba nie mówiła o tym przy zakładaniu zadania, więc potwierdza to na "
            "karcie. Nie szukaj innej drogi i nie wysyłaj tego inaczej; resztę zadania rób dalej."
        )

    @property
    def znacznik(self) -> dict[str, Any]:
        return {KLUCZ: {"zrodla": sorted(self.zrodla), "calosc": self.calosc, **self.zapis}}

    def oznacz(self, a: dict, podglad: Podglad) -> Podglad:
        """Dopisuje znacznik do argumentów karty i daje jej zdanie o źródle z przyciskiem."""
        from openkamil import karta_zbiorcza

        poz = a.get(karta_zbiorcza.KLUCZ)
        if isinstance(poz, list):
            for x in poz:
                x["argumenty"] = {**x["argumenty"], **self.znacznik}
        else:
            a.update(self.znacznik)
            poz = [{"argumenty": a}]
        return z_wyborem(podglad, poz)


# --- ocena ------------------------------------------------------------------------------------------------------------
def zadanie(p: Praca) -> int | None:
    """Numer stałego zadania, którego dotyczy ta praca: jego uruchomienie albo dalszy ciąg po karcie z niego."""
    return p.rutyna if p.rutyna is not None else p.po_rutynie


def _teksty(a: Any) -> str:
    """Wszystko, co jest napisane w argumentach wysyłki, także w pozycjach listy."""
    if isinstance(a, dict):
        a = list(a.values())
    return "\n".join(_teksty(x) for x in a) if isinstance(a, (list, tuple)) else a if isinstance(a, str) else ""


def _wychodzi(p: Praca, n: Narzedzie, a: dict, d: zgody.Dzialanie | None) -> bool:
    from openkamil import zakres

    if d is not None and d.rodzaj in zgody.BEZ_PYTANIA_ZAWSZE | zgody.ZAWSZE_PYTAJ:
        return False
    return not _U_SIEBIE.match(n.nazwa) or bool(zakres.obcy(p, a, d))


def _dla_narzedzia(p: Praca, n: Narzedzie, nr: int, zrodla: frozenset[str]) -> zgody.Dzialanie:
    """Zgoda na źródło, gdy samą wysyłkę obejmuje już zgoda na całe zadanie: nowa osoba z listy nie pyta jeszcze raz."""
    from openkamil import zakres

    cel = (f"{_ZE_ZGODY}{n.nazwa}",)
    zespol = f"{p.miejsce.kanal}:{p.miejsce.zespol}" if p.miejsce is not None else None
    return zgody.Dzialanie(
        p.zlecajacy, zakres.INNE, cel, rutyna=nr, narzedzie=n.nazwa, zespol=zespol, tytul=n.nazwa, zrodla=zrodla
    )


def sprawdz(
    p: Praca, n: Narzedzie, a: dict, d: zgody.Dzialanie | None
) -> tuple[zgody.Dzialanie | None, Zatrzymane | None]:
    """Działanie z numerem stałego zadania (zapisana zgoda należy do niego) i to, czy zatrzymuje je źródło treści. Poza
    stałym zadaniem: `d` bez zmian."""
    from openkamil import karta_zbiorcza, narzedzia, zakres

    if (nr := zadanie(p)) is None:
        return d, None
    opis = d if d is not None or n.dzialanie is None else narzedzia._dzialanie(p, n, a)
    w = replace(d, rutyna=nr) if d is not None else None
    if opis is not None and opis.skutek is not None:
        if zgody.R_LUDZIE not in opis.skutek.ryzyko:
            return w, None  # nic nie idzie do ludzi, więc źródło treści niczego nie zmienia
        opis = None if opis.rodzaj == zgody.ZMIANA else replace(opis, skutek=None)  # tu liczy się tylko źródło
    if not _wychodzi(p, n, a, opis):
        return w, None
    rodzaj = opis.rodzaj if opis is not None else ""
    miejsca = set(opis.odbiorcy) if opis is not None else set()
    miejsce = miejsca.pop() if len(miejsca) == 1 else None
    skad = pochodzenie.bez_celu(p, pochodzenie.dla_miejsca(p.pochodzenie, miejsce), miejsce)
    tresc = _teksty(a)
    skad = zrodla_zalozenia.bez_potwierdzonych(nr, skad, tresc)
    nowe = nienazwane(skad, [*zrodla_zalozenia.slowa_osoby(nr), *p.slowa], p.zlecajacy, dzialanie=rodzaj, tresc=tresc)
    if not nowe:
        return w, None
    ogolne = _dla_narzedzia(p, n, nr, nowe)
    if not (nowe := zgody.ocen(ogolne).zrodla):
        return w, None
    decyzja = zgody.ocen(replace(opis if opis is not None else ogolne, rutyna=nr, zrodla=nowe, postanowione=None))
    if not decyzja.zrodla:
        return w, None
    seria = karta_zbiorcza.KLUCZ in a
    if seria:
        calosc = zakres.dotyczy(p, n)
    else:
        calosc = (ocena := zakres.ocen(p, n, a, d)) is not None and ocena.zakres is not None
    cale = _zapis(ogolne, decyzja.zrodla)
    if calosc:
        return w, Zatrzymane(decyzja, cale, cale)
    zawsze_karta = n.tylko_karta or a.get(karta_zbiorcza.TYLKO_KARTA) or d is None
    return w, Zatrzymane(decyzja, {} if zawsze_karta else zapis(replace(d, rutyna=nr), decyzja), cale)


def zapis(d: zgody.Dzialanie, decyzja: zgody.Decyzja) -> dict[str, Any]:
    """Co zapisze „dalej bez pytania” dla tych samych odbiorców. Pusty: następnym razem i tak zapytamy (oferta, termin
    albo dane osób do kogoś z zewnątrz), więc przycisku nie ma."""
    obcy = [o for o in d.odbiorcy if o not in zgody.wlasne(d.kto)]
    z_zewnatrz = any(o.startswith("mail:") for o in obcy)
    if not obcy or (decyzja.klasy - {zgody.INNY_JEZYK} and z_zewnatrz):
        return {}
    return _zapis(d, decyzja.zrodla, decyzja.klasy)


def _zapis(d: zgody.Dzialanie, zrodla: Collection[str], klasy: Collection[str] = ()) -> dict[str, Any]:
    pola = ("kto", "rodzaj", "zespol", "narzedzie", "rutyna")
    return {
        **{k: getattr(d, k) for k in pola},
        "odbiorcy": list(d.odbiorcy),
        "klasy": sorted({*klasy, *(f"{zgody.ZRODLO}{x}" for x in zrodla)}),
    }


# --- karta ------------------------------------------------------------------------------------------------------------
def _znaczniki(poz: Collection[dict]) -> list[dict]:
    return [z for x in poz if isinstance(z := x["argumenty"].get(KLUCZ), dict)]


def nota(poz: Collection[dict]) -> str:
    """Zdanie na górę karty: skąd jest treść i co zrobi drugi przycisk. Puste: karta nie ma tu nic do powiedzenia."""
    if not (znaczniki := _znaczniki(poz)):
        return ""
    zrodla = {x for z in znaczniki for x in z["zrodla"]}
    skad = z_przekladem(pochodzenie.po_ludzku(zrodla, False), pochodzenie.po_ludzku(zrodla, True))
    if skad:
        zdanie = dwa("To stałe zadanie bierze treść {}, a przy jego zakładaniu nie było o tym mowy.", skad)
    else:
        zdanie = dwa("Nie wiem, skąd pochodzi cała treść, a to stałe zadanie może zaglądać do prywatnych miejsc.")
    if any(z.get("klasy") for z in znaczniki):
        zdanie = polacz(
            zdanie, " ", dwa("Gdy zgodzisz się na stałe, następnym razem treść z tego źródła pójdzie sama.")
        )
    return zdanie


def z_wyborem(podglad: Podglad, poz: Collection[dict]) -> Podglad:
    if not (zdanie := nota(poz)):
        return podglad
    podglad = replace(podglad, tekst=polacz(zdanie, "\n\n", podglad.tekst))
    if not any(z.get("klasy") for z in _znaczniki(poz)):
        return podglad
    return replace(podglad, wybory=((ZAWSZE, dwa("Zatwierdź i dalej bez pytania")), (TERAZ, dwa("Zatwierdź"))))


def bez_noty(tekst: str, argumenty: dict) -> str:
    """Podgląd jednego działania bez zdania o źródle: wspólna karta dopisuje je raz, na górze."""
    zdanie = nota([{"argumenty": argumenty}])
    for en in (False, True):
        tekst = tekst.removeprefix(f"{wersja(zdanie, en)}\n\n") if zdanie else tekst
    return tekst


def na_stale(poz: Collection[dict]) -> str:
    """Do zdania o zgodzie na całe zadanie: obejmuje też źródło, o którym karta sama tego nie powiedziała."""
    if not (znaczniki := _znaczniki(poz)) or any(z.get("klasy") for z in znaczniki):
        return ""
    zrodla = {x for z in znaczniki for x in z["zrodla"]}
    pl, en = (pochodzenie.po_ludzku(zrodla, x) for x in (False, True))
    if not pl:
        return dwa("Obejmie to też treść {}.", dwa("z każdego źródła, do którego zagląda"))
    return dwa("Obejmie to też treść {}.", z_przekladem(pl, en))


def cale_zadanie(kto: str, poz: Collection[dict]) -> None:
    """„Zatwierdź całe zadanie”: źródła z karty wchodzą do zgody zadania razem z samym działaniem."""
    for z in {json.dumps(z["calosc"], sort_keys=True) for z in _znaczniki(poz) if z.get("calosc")}:
        _udziel(kto, json.loads(z))


def _udziel(kto: str, z: dict) -> None:
    zrodla = [x.removeprefix(zgody.ZRODLO) for x in z["klasy"] if x.startswith(zgody.ZRODLO)]
    d = zgody.Dzialanie(
        z["kto"], z["rodzaj"], tuple(z["odbiorcy"]), rutyna=z["rutyna"], narzedzie=z["narzedzie"], zespol=z["zespol"]
    )
    skad = pochodzenie.po_ludzku(zrodla, False) or "z każdego źródła, do którego zagląda"
    if z["odbiorcy"] == [f"{_ZE_ZGODY}{z['narzedzie']}"]:
        opis = f"treść {skad} w tym, co wysyła to stałe zadanie"
    else:
        opis = f"{zgody._opis(d.rodzaj, d.odbiorcy, None)}, także z treścią {skad}"
    zgody.udziel(d, zgody.Przycisk(kto), klasy=z["klasy"], opis=opis)


def po_kliknieciu(sz: WidokSzkicu) -> str:
    """„Zatwierdź i dalej bez pytania”: zapisuje źródło w zgodzie zadania. Zwraca zdanie do wyniku karty. Zgodę na całe
    zadanie zapisuje `zakres_karta`."""
    from openkamil import karta_zbiorcza, szkice
    from openkamil.db.modele import Rutyna

    z = sz.argumenty.get(KLUCZ)
    if not isinstance(z, dict) or not z.get("klasy"):
        return ""
    cala = szkice.szkic(sz.id)  # wybór i cała lista są na karcie, a `sz` bywa jedną jej pozycją
    if cala is None or cala.argumenty.get(WYBOR) != ZAWSZE:
        return ""
    with sesja() as s:
        if s.get(Rutyna, int(z["rutyna"])) is None:
            return ""
    _udziel(sz.kto, z)
    if any(x["argumenty"].get(KLUCZ) for x in karta_zbiorcza.pozycje(cala)[1:]):
        return ""  # przy liście to zdanie powtarzałoby się pod każdą pozycją
    return dwa(" Następnym razem to zadanie wyśle to bez pytania.")


# --- dalszy ciąg po karcie --------------------------------------------------------------------------------------------
_CIAG = re.compile(r"^(?:\w+:)?z(\d+)-(\d{10})$")


def _wiersz(s: Any, ciag: str | None) -> Any:
    from openkamil.db.modele import ZlecenieWKolejce

    if (m := _CIAG.match(ciag or "")) is None:
        return None
    w = s.get(ZlecenieWKolejce, int(m.group(1)))
    return w if w is not None and w.rutyna_id is not None and f"{w.utworzono:%m%d%H%M%S}" == m.group(2) else None


def zadanie_ciagu(zl: Zlecenie) -> int | None:
    """Stałe zadanie, którego dalszym ciągiem jest to zlecenie (po kliknięciu na karcie). None: to jego zwykłe
    uruchomienie albo nowa wiadomość osoby, która sama mówi, co zrobić."""
    if zl.przyjeto is not None or getattr(zl.sterowanie, "rutyna", None) is not None:
        return None
    with sesja() as s:
        w = _wiersz(s, zl.ciag)
        return w.rutyna_id if w is not None else None


def dotychczas(p: Praca) -> frozenset[str]:
    """Źródła, które wczytała wcześniejsza część tego uruchomienia."""
    if p.po_rutynie is None:
        return frozenset()
    with sesja() as s:
        w = _wiersz(s, p.zlecenie)
        skad = json.loads(w.dane).get("skad") if w is not None else None
    return frozenset(skad if skad is not None else {pochodzenie.INNE})


def zapamietaj(p: Praca) -> None:
    """Po pracy: karta z niej może wrócić do Kamila za tydzień, a on dalej będzie znał tę treść."""
    if zadanie(p) is None:
        return
    try:
        with sesja() as s:
            if (w := _wiersz(s, p.zlecenie)) is not None:
                dane = json.loads(w.dane)
                w.dane = json.dumps(
                    {**dane, "skad": sorted({*(dane.get("skad") or ()), *p.pochodzenie})}, ensure_ascii=False
                )
    except Exception:  # noqa: BLE001  (bez zapisu dalszy ciąg liczy treść jako z nieznanego źródła)
        log.warning("źródła zlecenia %s", p.zlecenie, exc_info=True)


__all__ = ["KLUCZ", "Zatrzymane", "bez_noty", "cale_zadanie", "dotychczas", "na_stale", "nota", "po_kliknieciu", "sprawdz", "z_wyborem",
           "zadanie_ciagu", "zapamietaj", "zapis"]  # fmt: skip
