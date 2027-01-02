"""Zlecenie z okna aplikacji i z telefonu przeżywa restart i przerwę tak samo jak zlecenie z komunikatora.

Dopóki program robi je od razu (bez kolejki), w tabeli kolejki leży jego kopia (`W_OKNIE`), której dyspozytor nie
rusza. Koniec pracy ją kasuje. Gdy program zniknął w trakcie albo praca stanęła z powodu, który mija sam (limit,
przeciążenie, czas, awaria), kopia staje się zwykłym zleceniem w kolejce na kanale „aplikacja”: rusza sama, a wynik
wraca do tej samej rozmowy.

Tylko zlecenia z rozmową zapisaną na tym komputerze (albo serwerze): rozmowy, która żyje wyłącznie w telefonie, nie ma
dokąd oddać wyniku.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from openkamil import formularze_okna, kolejka_zgody
from openkamil import kolejka as kol
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, ZlecenieWKolejce
from openkamil.przerwanie import KONTO, godzina
from openkamil.pytania import Wznowienie
from openkamil.rozmowa.model import Zlecenie
from openkamil.rutyny import aplikacja
from openkamil.sterowanie import Sterowanie
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

ZRODLO = "okno"
PO_RESTARCIE = "Uruchomiłem się ponownie i wracam do tego zadania. Zacznę, gdy tylko zwolni się miejsce."
CZEKA_NA_GODZINE = "Czekam i wrócę do tego zadania sam {}."
CZEKA_NA_MIEJSCE = "To zadanie czeka na wolne miejsce. Zacznę sam."
CZEKA_NA_KONTO_AI = "Czekam na wolne miejsce na koncie AI (jako nr {}). Zacznę sam."
WROCE = "Stanąłem na chwilę. Wrócę do tego sam i dopiszę wynik w tej rozmowie."
ZATRZYMANE = "Zatrzymane na Twoją prośbę: nie wrócę już do tego zlecenia."
NIE_DOKONCZYLEM = "Nie dokończyłem tego zadania. Kliknij „Dokończ”, a sprawdzę, co jest już zrobione, i zrobię resztę."

_zywe: set[int] = set()  # kopie zleceń, które ten proces właśnie robi


def zywe(id_: int) -> bool:
    """To zlecenie robi teraz ten proces, więc to nie ślad po poprzednim."""
    return id_ in _zywe


class Kopia:
    """Kopia zlecenia na czas pracy. `ciag`: numer zlecenia wspólny z dalszymi próbami (powtorki.py). `okno`: co okno
    wie o zleceniu, dla formularza, który z niego powstanie (formularze_okna.py)."""

    def __init__(self, id_: int | None = None, ciag: str | None = None, zid: str = "", okno: dict | None = None):
        self.id, self.ciag, self.zid, self.okno = id_, ciag, zid, okno or {}
        self.przekazana = False

    def przejmij(self, w: object, sterowanie: Sterowanie) -> bool:
        """Praca stanęła z powodu, który mija sam: od teraz prowadzi ją kolejka. False: nie ma czego przekazać."""
        p = getattr(w, "przerwanie", None)
        k = kol.aktywna()
        if self.id is None or k is None or not k.dziala or sterowanie.czy_zatrzymane or not _minie_samo(p):
            return False
        with sesja() as s:
            wiersz = s.get(ZlecenieWKolejce, self.id)
            rozmowa = k.rozmowa_kanalu(aplikacja.KANAL)
            if wiersz is None or wiersz.stan != kol.W_OKNIE or rozmowa is None:
                return False
            wiersz.stan = kol.PRACUJE
            zl = kol.odczytaj(wiersz)[0]
        self.przekazana = k._odloz(self.id, rozmowa, zl, p)[0] == kol.CZEKA
        if self.przekazana:
            k.obudz()
        return self.przekazana


def _minie_samo(p) -> bool:  # noqa: ANN001 - przerwanie.Przerwanie
    """Konto AI ma w oknie własny powrót (po połączeniu), a to, co wymaga człowieka, zostaje z „Dokończ”."""
    return p is not None and p.sama and p.powod not in KONTO and (bool(p.kiedy) or p.odstep_s(1) is not None)


@contextmanager
def kopia(
    zid: str | None,
    odpowiedz: int | None,
    sterowanie: Sterowanie,
    *,
    tekst: str,
    historia: str,
    slowa: tuple[str, ...],
    zalaczniki: Path | None,
    skad: str,
    wybor: dict,
    nota: str = "",
    uwagi: str = "",
    wznowienie: Wznowienie | None = None,
) -> Iterator[Kopia]:
    """Praca zlecona w oknie albo na telefonie. Przy zwykłym końcu i przy błędzie kopia znika; zostaje, gdy program
    zniknął w trakcie (wtedy podnosi ją kolejka po starcie) albo gdy kolejka ją przejęła."""
    k = _zapisz(zid, odpowiedz, tekst, historia, slowa, zalaczniki, skad, wybor, nota, uwagi, wznowienie)
    if k.id is None:
        sterowanie.przy_formularzu = formularze_okna.bez_rozmowy
        yield k
        return
    wlasne = slowa[0] if slowa else ""
    sterowanie.przy_formularzu = lambda f: formularze_okna.pokaz(f, k.okno, k.id, wlasne)
    sterowanie.okno = lambda: {**k.okno, "wlasne": wlasne}
    _zywe.add(k.id)
    sterowanie.zlecenie_z_okna = k.id  # czekanie na zgodę systemu wie, do czego wrócić (kolejka_zgody)
    sterowanie.przy_sesji = lambda w: kol.kolejka()._zapisz_sesje(k.id, w)
    sterowanie.przy_postepie = lambda odcisk: kol.kolejka()._zapisz_postep(k.id, odcisk)
    sterowanie.przy_zmianie = lambda zmiany: kol.kolejka()._zapisz_zmiany(k.id, zmiany)
    sterowanie.przy_zatrzymaniu = lambda: kol.zapisz_zatrzymanie(k.id)
    try:
        yield k
    except Exception:
        _usun(k)
        formularze_okna.po_pracy(k.id, porzuc=True)
        raise
    else:
        _usun(k)
        if not k.przekazana:
            formularze_okna.po_pracy(k.id, porzuc=sterowanie.czy_zatrzymane)
    finally:
        _zywe.discard(k.id)
        if sterowanie.czy_zatrzymane:
            kolejka_zgody.zamknij(kol.kolejka(), k.id)


def do_kolejki(
    zid: str,
    odpowiedz: int,
    *,
    tekst: str,
    historia: str,
    slowa: tuple[str, ...],
    zalaczniki: Path | None,
    skad: str,
    wybor: dict,
    wznowienie: Wznowienie | None = None,
) -> int:
    """Praca w rozmowie z aplikacji, której nie zleca teraz okno ani telefon (dane z formularza, pomoc na stronie). Robi ją kolejka."""
    zapis = (zid, odpowiedz, tekst, historia, slowa, zalaczniki, skad, wybor, "", "", wznowienie)
    k = _zapisz(*zapis, stan=kol.CZEKA)
    if k.id is None:
        raise RuntimeError("zlecenie nie zapisało się w kolejce")
    return k.id


def wycofaj_z_kolejki(id_: int) -> None:
    _usun(Kopia(id_))


def _zapisz(
    zid: str | None,
    odpowiedz: int | None,
    tekst: str,
    historia: str,
    slowa: tuple[str, ...],
    zalaczniki: Path | None,
    skad: str,
    wybor: dict,
    nota: str,
    uwagi: str,
    wznowienie: Wznowienie | None = None,
    *,
    stan: str | None = None,  # None: praca już trwa w oknie
) -> Kopia:
    if not zid or odpowiedz is None:
        return Kopia()
    zl = Zlecenie(
        aplikacja.miejsce(zid),
        aplikacja.WLASCICIEL,
        tekst,
        [],
        True,
        zalaczniki=zalaczniki,
        slowa=slowa[0] if slowa else "",
        nota=nota or None,
        wznowienie=wznowienie,
    )
    d = json.loads(kol.zapisz(zl, zid))
    d["okno"] = {
        "zid": zid,
        "odpowiedz": odpowiedz,
        "tekst": tekst,
        "historia": historia,
        "slowa": list(slowa[1:]),
        "skad": skad,
        "wybor": {k: wybor.get(k) for k in ("dostawca", "konto", "model", "wysilek")},
        "uwagi": uwagi,
    }
    teraz, od_razu = kol._teraz(), stan is None
    try:
        with sesja() as s:
            z = ZlecenieWKolejce
            if od_razu:
                s.execute(delete(z).where(z.zrodlo == ZRODLO, z.rozmowa == zid, z.stan == kol.W_OKNIE))
            w = z(
                stan=stan or kol.W_OKNIE,
                zrodlo=ZRODLO,
                kanal=aplikacja.KANAL,
                zespol="",
                rozmowa=zid,
                watek=zid,
                wiadomosc=zid,
                zlecajacy=aplikacja.WLASCICIEL,
                dane="{}",
                proby=1 if od_razu else 0,
                utworzono=teraz,
                zaczeto=teraz if od_razu else None,
            )
            s.add(w)
            s.flush()
            d["ciag"] = kol._nowy_ciag(w)
            w.dane = json.dumps(d, ensure_ascii=False)
            return Kopia(w.id, d["ciag"], zid, d["okno"])
    except Exception:  # noqa: BLE001 - bez kopii zlecenie i tak ma się zrobić, tylko bez powrotu po restarcie
        log.exception("kopia zlecenia z okna")
        return Kopia()


def _usun(k: Kopia) -> None:
    if k.przekazana:
        return
    try:
        with sesja() as s:
            s.execute(delete(ZlecenieWKolejce).where(ZlecenieWKolejce.id == k.id))
    except Exception:  # noqa: BLE001 - wynik jest ważniejszy niż porządek w kopiach
        log.exception("usunięcie kopii zlecenia %s", k.id)


# --- praca wznowiona przez kolejkę -----------------------------------------------------------------------------------


def wykonaj(o: dict, zl: Zlecenie, sterowanie: Sterowanie) -> None:
    """Zlecenie z okna albo telefonu, które prowadzi już kolejka: ta sama praca co w oknie, wynik w tej samej
    rozmowie. Przerwę, która minie sama, oddaje kolejce przez `sterowanie.odloz`."""
    from openkamil import samo_tak
    from openkamil.ai import api
    from openkamil.ai.logowanie import domyslna_usluga
    from openkamil.wykonawca import wykonaj_tekst

    zid = o["zid"]
    u = domyslna_usluga()
    praca = api.zacznij_prace(zid, sterowanie)
    praca.odpowiedz = o.get("odpowiedz")
    sterowanie.poprzednia = samo_tak.z_historii(o.get("historia") or "")
    if "pytanie" in o:  # po zgodzie systemu historia jest nowsza niż „tak” ze zlecenia (kolejka_zgody)
        sterowanie.poprzednia = o["pytanie"]
    sterowanie.przy_formularzu = lambda f: formularze_okna.pokaz(f, o, sterowanie.id, zl.wlasne)
    sterowanie.okno = lambda: {**o, "wlasne": zl.wlasne}
    try:
        w = wykonaj_tekst(
            f"{zl.tekst}\n\n[OpenKamil: {zl.nota}]" if zl.nota else zl.tekst,
            o.get("historia") or "",
            None,
            u,
            ustawienia().katalog_danych / "praca",
            dostawca=o["wybor"].get("dostawca"),
            konto_ai=o["wybor"].get("konto"),
            model=o["wybor"].get("model"),
            wysilek=o["wybor"].get("wysilek"),
            skad=o.get("skad"),
            slowa=(zl.wlasne, *o.get("slowa", ())),
            zadanie=zl.tekst,
            zalaczniki=zl.zalaczniki,
            aplikacja=zid,
            postep=praca.postep,
            w_kolejce=lambda nr: praca.postep(tu(CZEKA_NA_KONTO_AI, nr)),
            sterowanie=sterowanie,
            zlecenie=zl.ciag,
            wznowienie=zl.wznowienie,
        )
        if not sterowanie.czy_zatrzymane and _minie_samo(w.przerwanie):
            sterowanie.odloz(w.przerwanie.kiedy, w.przerwanie)
            return
        wynik = api.wynik_pracy(w, u, praca, o["tekst"], o["wybor"])
        oddaj(o, zl, wynik)
        formularze_okna.po_pracy(sterowanie.id, porzuc=sterowanie.czy_zatrzymane)
    finally:
        # Bez `koniec_pracy`: sterowanie zamyka kolejka, która bierze z niego spóźnione dopiski.
        if api._PRACE_OKNA.get(zid) is praca:
            del api._PRACE_OKNA[zid]


def oddaj(o: dict, zl: Zlecenie, wynik) -> None:  # noqa: ANN001 - ai.api.WynikZlecenia
    """Wynik na miejsce „Kamil pracuje…”, na końcu rozmowy. Gdy tego miejsca już nie ma, jako nowa wiadomość."""
    from openkamil import rozmowy_aplikacji

    zid = o["zid"]
    if not rozmowy_aplikacji.wpisz_wynik(zid, o["odpowiedz"], wynik, o["tekst"], o.get("uwagi") or "", na_koniec=True):
        if not rozmowy_aplikacji.usunieta(zid):
            aplikacja.KanalAplikacji().napisz(zid, wynik.tekst)
    o["oddane"] = True


def zamknij(o: dict, zl: Zlecenie, tekst: str, *, zatrzymane: bool = False) -> None:
    """Koniec bez wyniku od modelu (zatrzymanie, przerwanie): rozmowa nie zostaje z „Kamil pracuje…”."""
    from openkamil.ai.api import WynikZlecenia

    formularze_okna.zapomnij(o["zid"], tylko_w_toku=True)
    # Po zatrzymaniu nie proponujemy „Dokończ”: to człowiek chciał przestać.
    w = WynikZlecenia(tekst=kol.po_ludzku(tu(tekst), zl), dostawca=None, ok=False, zatrzymane=zatrzymane)
    try:
        oddaj(o, zl, w)
    except Exception:  # noqa: BLE001
        log.exception("zamknięcie zlecenia z okna %s", o.get("zid"))


def wynik_juz_jest(s: Session, o: dict) -> bool:
    """Rozmowa ma już odpowiedź w miejscu „Kamil pracuje…”: tej pracy nie robimy drugi raz."""
    x = s.get(RozmowaAplikacji, o["zid"])
    if x is None:
        return False
    try:
        msgs = json.loads(x.dane).get("msgs") or []
    except ValueError:
        return False
    # Starsza strona na telefonie zapisuje w tym miejscu samo „wrócę do tego”: to jeszcze nie jest wynik.
    return any(
        isinstance(m, dict)
        and m.get("id") == o["odpowiedz"]
        and m.get("kto") != "pracuje"
        and not str(m.get("tekst") or "").startswith(tu(WROCE))
        for m in msgs
    )


# --- to, czego okno pyta, gdy zlecenie czeka w kolejce ------------------------------------------------------------------


def _w_kolejce(s: Session, zid: str | None = None):
    z = ZlecenieWKolejce
    q = select(z).where(z.zrodlo == ZRODLO, z.stan.in_((kol.CZEKA, kol.PRACUJE)))
    try:
        return s.scalars((q.where(z.rozmowa == zid) if zid else q).order_by(z.id.desc())).all()
    except DBAPIError:  # okno pyta o to co chwilę: bez odczytu odpowiadamy jak o zleceniu, którego nie ma
        log.warning("kolejka zleceń z okna niedostępna (zajęta baza albo brak migracji?)")
        return []


def trwa(s: Session, zid: str) -> bool:
    """W tej rozmowie coś się właśnie robi albo zaraz ruszy."""
    from openkamil.ai import api

    z = ZlecenieWKolejce
    stany = (kol.W_OKNIE, kol.CZEKA, kol.PRACUJE)
    q = select(z.id).where(z.zrodlo == ZRODLO, z.rozmowa == zid, z.stan.in_(stany)).limit(1)
    return api.praca_okna(zid) is not None or s.scalar(q) is not None


def rozmowy_w_kolejce() -> list[str]:
    with sesja() as s:
        return [w.rozmowa for w in _w_kolejce(s)]


def dopisz(zid: str, tekst: str, zalaczniki: Path | None = None) -> bool:
    """Wiadomość w rozmowie, której zlecenie czeka w kolejce: dołącza do niego. False: nie ma takiego. `zalaczniki`:
    katalog rozmowy, gdy pierwszy plik przyszedł dopiero teraz."""
    with sesja() as s:
        id_ = next((w.id for w in _w_kolejce(s, zid)), None)
    k = kol.aktywna()
    if id_ is None or k is None:
        return False
    if zalaczniki is not None:
        k.zmien_dane(id_, lambda d: d.update(zalaczniki=str(zalaczniki)))
    return k.dopisz(id_, tekst) is not None


def powod(zid: str) -> str | None:
    """Dlaczego zlecenie z tej rozmowy teraz czeka; None: nie ma takiego."""
    with sesja() as s:
        w = next(iter(_w_kolejce(s, zid)), None)
        if w is None:
            return None
        d, kiedy = json.loads(w.dane), kol._naiwna_utc(w.nie_przed)
    if kiedy is not None and kiedy > kol._teraz():
        return tu(CZEKA_NA_GODZINE, godzina(kol._do_minuty(kiedy), kol._teraz()))
    return tu(PO_RESTARCIE if d.get("po_restarcie") else CZEKA_NA_MIEJSCE)


def zatrzymaj(zid: str) -> bool:
    """„Zatrzymaj” przy zleceniu, które prowadzi kolejka: nie ruszy i nie wróci po restarcie."""
    z = ZlecenieWKolejce
    with sesja() as s:
        w = next(iter(_w_kolejce(s, zid)), None)
        if w is None:
            return False
        r = s.execute(delete(z).where(z.id == w.id, z.stan == kol.CZEKA))
        if r.rowcount != 1:  # właśnie ruszyło
            k = kol.aktywna()
            return k is not None and k.zatrzymaj_zlecenie(w.id, None, wycofane=True).ok
        id_, zl, d = w.id, kol.odczytaj(w)[0], json.loads(w.dane)
    formularze_okna.po_pracy(id_, porzuc=True)
    if zl.wznowienie is not None:
        shutil.rmtree(zl.wznowienie.katalog, ignore_errors=True)
    zamknij(d["okno"], zl, ZATRZYMANE, zatrzymane=True)
    return True


def porzuc(zid: str) -> None:
    """Rozmowa usunięta: jej zlecenie nie czeka, nie pracuje i nie wraca po restarcie."""
    z = ZlecenieWKolejce
    kolejka_zgody.porzuc_rozmowe(aplikacja.KANAL, zid)
    with sesja() as s:
        s.execute(delete(z).where(z.zrodlo == ZRODLO, z.rozmowa == zid, z.stan.in_((kol.CZEKA, kol.W_OKNIE))))
        w_toku = s.scalars(select(z.id).where(z.zrodlo == ZRODLO, z.rozmowa == zid, z.stan == kol.PRACUJE)).all()
    k = kol.aktywna()
    for id_ in w_toku:
        kol.zapisz_zatrzymanie(id_)
        if k is not None:
            k.zatrzymaj_zlecenie(id_, None, wycofane=True)
