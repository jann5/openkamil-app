"""Zlecenie, którego kawałek stoi na zgodzie systemu (Mac, Windows), wraca samo, gdy zgoda już jest.

Praca kończy się jak zwykle: robi resztę i odpowiada. Obok zostaje w kolejce wiersz `na_zgode`, którego dyspozytor nie
rusza: przetrwa restart, nie ma limitu czasu ani prób. Strażnik pyta `dostepy.czekanie`, a gdy zgoda jest, puszcza
dalszy ciąg w tym samym wątku, bez wiadomości o wznowieniu. Nowa wiadomość w wątku działa jak zwykle i czekania nie
kasuje; „stop” zamyka także je.

Dalszy ciąg to ten sam wiersz: jeden zapis zmienia czekanie w zlecenie, więc nagłe wyłączenie nie zostawi obu. Kamil
dostaje rozmowę z tej chwili (swoją pierwszą odpowiedź i to, co osoba napisała później), a zlecenie z okna albo telefonu
także to samo konto AI, model i miejsce na wynik.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Collection, Iterable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select, update

from openkamil import dostepy, po_tle
from openkamil import kolejka as kol
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa import przytoczone

if TYPE_CHECKING:
    from openkamil.kolejka import KolejkaZlecen
    from openkamil.rozmowa.model import Zlecenie

log = logging.getLogger(__name__)

NA_ZGODE = "na_zgode"  # stan wiersza
ZRODLO = "zgoda"
CO_SPRAWDZAC_S = 15.0
PO = "slowa_do"  # ostatnia wiadomość osoby, która jest już w słowach zlecenia: przy następnym powrocie liczą się nowsze
NR = "zlecenie_nr"  # numer wiadomości ze zleceniem w rozmowie z okna: skasowana nie wraca także przy drugiej zgodzie
NOTA = (
    "[OpenKamil: zgoda systemu, na którą czekał kawałek tego zadania, już jest. Dokończ tylko ten kawałek: niczego, co "
    "już poszło albo powstało, nie rób drugi raz. Najpierw przeczytaj rozmowę, także to, co osoba napisała po zleceniu: "
    "jeśli coś zmieniła albo odwołała, to obowiązuje. Gdy nie ma już czego kończyć, powiedz to jednym krótkim zdaniem. "
    "To nie jest wiadomość od osoby i nie trzeba jej pisać o wznowieniu.]"
)


def _numer(praca: object) -> int | None:
    """Numer zlecenia w kolejce, dla którego pracuje `praca` (narzedzia.Praca); pomocnik pracuje dla głównego."""
    while (rodzic := getattr(praca, "rodzic", None)) is not None:
        praca = rodzic
    st = getattr(praca, "bramka", None)
    return getattr(st, "id", None) or getattr(st, "zlecenie_z_okna", None)


def _czekajace(s, id_rodzica: int | None = None) -> list[tuple[ZlecenieWKolejce, dict]]:
    wiersze = s.scalars(select(ZlecenieWKolejce).where(ZlecenieWKolejce.stan == NA_ZGODE)).all()
    pary = [(w, json.loads(w.dane)) for w in wiersze]
    return [(w, d) for w, d in pary if id_rodzica is None or d.get("rodzic") == id_rodzica]


def zapisz(k: KolejkaZlecen, praca: object, rodzaje: Collection[str]) -> bool:
    """False: nie ma czego wznowić (praca spoza kolejki albo stałe zadanie, które i tak ruszy o następnej porze)."""
    id_ = _numer(praca)
    if id_ is None or not rodzaje:
        return False
    with k._lock, sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        if w is None or w.rutyna_id is not None:
            return False
        for x, d in _czekajace(s, id_):  # kolejne wołania tej samej pracy sumują rodzaje
            d["rodzaje"] = sorted({*d["rodzaje"], *rodzaje})
            x.dane = json.dumps(d, ensure_ascii=False)
            return True
        zl, wiadomosc = kol.odczytaj(w)
        # Dalszy ciąg czyta wątek od nowa, więc zostaje samo zlecenie: bez historii, sesji programu AI i not tej próby.
        czysty = replace(zl, historia=[], tlo=(), uwagi=(), gotowe=(), wznowienie=None, spoznienie=None, nagrania=())
        d = json.loads(kol.zapisz(replace(czysty, nota=None), wiadomosc))
        d.update(rodzaje=sorted(set(rodzaje)), rodzic=id_)
        rodzic = json.loads(w.dane)
        if okno := rodzic.get("okno"):  # zlecenie z okna albo telefonu: rozmowa, miejsce na wynik, konto AI i model
            d["okno"] = {k: v for k, v in okno.items() if k != "oddane"} | {"uwagi": ""}
        d.update({x: rodzic[x] for x in (PO, NR) if x in rodzic})
        s.add(
            ZlecenieWKolejce(
                stan=NA_ZGODE,
                zrodlo=ZRODLO,
                kanal=w.kanal,
                zespol=w.zespol,
                rozmowa=w.rozmowa,
                watek=w.watek,
                wiadomosc=w.wiadomosc,
                zlecajacy=w.zlecajacy,
                dane=json.dumps(d, ensure_ascii=False),
                utworzono=kol._teraz(),
            )
        )
    return True


def zdejmij(k: KolejkaZlecen, praca: object, rodzaj: str) -> None:
    """Zgoda przyszła jeszcze w trakcie tej pracy i Kamil już z niej korzysta: po tym rodzaju nie ma po co wracać."""
    if (id_ := _numer(praca)) is None:
        return
    with k._lock, sesja() as s:
        for x, d in _czekajace(s, id_):
            zostaja = [r for r in d["rodzaje"] if r != rodzaj]
            if zostaja:
                x.dane = json.dumps({**d, "rodzaje": zostaja}, ensure_ascii=False)
            else:
                s.delete(x)


def zamknij(k: KolejkaZlecen, id_rodzica: int) -> None:
    """Zlecenie zatrzymane: jego dalszy ciąg też nie wraca."""
    with k._lock, sesja() as s:
        for x, _ in _czekajace(s, id_rodzica):
            x.stan, x.zakonczono = kol.ZATRZYMANE, kol._teraz()


def porzuc_rozmowe(kanal: str, rozmowa: str) -> None:
    z = ZlecenieWKolejce
    with sesja() as s:
        s.execute(delete(z).where(z.stan == NA_ZGODE, z.kanal == kanal, z.rozmowa == rozmowa))


def _to_polecenie(polecenie: str, wiadomosc: str) -> bool:
    """Okno dopisuje czasem wybrane narzędzia pod spodem, a w rozmowie zostaje sama wiadomość."""
    return bool(wiadomosc) and (polecenie == wiadomosc or polecenie.startswith(f"{wiadomosc}\n"))


def pilnuj(k: KolejkaZlecen) -> None:
    """Z pętli kolejki, co CO_SPRAWDZAC_S sekund i w osobnym wątku: pytanie systemu potrafi trwać."""
    teraz = time.monotonic()
    watek = k._watek_zgod
    if teraz - k._zgody_kiedy < CO_SPRAWDZAC_S or (watek is not None and watek.is_alive()):
        return
    k._zgody_kiedy = teraz
    k._watek_zgod = threading.Thread(target=sprawdz, args=(k,), name="zgody-czekajacych", daemon=True)
    k._watek_zgod.start()


def sprawdz(k: KolejkaZlecen) -> None:
    try:
        pytaj = getattr(dostepy, "czekanie", None)
        if pytaj is None:
            return
        zestawy: dict[tuple[str, ...], list[int]] = {}
        with sesja() as s:
            for w, d in _czekajace(s):
                rodzic = s.get(ZlecenieWKolejce, d.get("rodzic"))
                if rodzic is not None and rodzic.stan in (kol.PRACUJE, kol.CZEKA, kol.W_OKNIE, kol.ODDAJE):
                    continue  # tamta próba jeszcze trwa: najpierw niech skończy
                if rodzic is not None and rodzic.stan == kol.ZATRZYMANE:
                    w.stan, w.zakonczono = kol.ZATRZYMANE, kol._teraz()
                    continue
                zestawy.setdefault(tuple(d["rodzaje"]), []).append(w.id)
        for rodzaje, wiersze in zestawy.items():
            co = pytaj(list(rodzaje))
            if co == "koniec":  # właściciel odmówił: czekanie znika po cichu, wynik częściowy już ma
                with sesja() as s:
                    z = ZlecenieWKolejce
                    s.execute(
                        update(z)
                        .where(z.id.in_(wiersze), z.stan == NA_ZGODE)
                        .values(stan=kol.ZATRZYMANE, zakonczono=kol._teraz())
                    )
            elif co == "jest":
                for id_ in wiersze:
                    try:
                        _wznow(k, id_)
                    except Exception:
                        log.exception("wznowienie po zgodzie systemu, zlecenie %s", id_)
    except Exception:
        log.exception("zgody systemu czekających zleceń")


def _wznow(k: KolejkaZlecen, id_: int) -> None:
    from openkamil import rozmowy_aplikacji

    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        if w is None or w.stan != NA_ZGODE:  # w międzyczasie „stop”
            return
        kanal, okno = w.kanal, json.loads(w.dane).get("okno")
    if k.rozmowa_kanalu(kanal) is None:  # komunikator jeszcze się nie podłączył: następny obieg
        return
    if okno and rozmowy_aplikacji.usunieta(okno["zid"]):
        with sesja() as s:
            s.execute(delete(ZlecenieWKolejce).where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == NA_ZGODE))
        return
    # Rozmowę aplikacji zmienia się tylko przez `_zapisujac`: nikt nie dopisze nic między jej odczytem a tym zapisem.
    with rozmowy_aplikacji._zapisujac() if okno else sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        if w is None or w.stan != NA_ZGODE:
            return
        ruszylo = _z_okna(s, w) if okno else _z_watku(s, w)
    if ruszylo:
        k.obudz()


def _pusc(s, w: ZlecenieWKolejce, zrodlo: str, wiadomosc: str, d: dict) -> bool:
    """Jeden zapis: czekanie staje się zwykłym zleceniem. False: ktoś był szybszy („stop”, drugi strażnik)."""
    z = ZlecenieWKolejce
    zmiana = update(z).where(z.id == w.id, z.stan == NA_ZGODE)
    nowe = {"stan": kol.CZEKA, "zrodlo": zrodlo, "wiadomosc": wiadomosc, "utworzono": kol._teraz()}
    r = s.execute(
        zmiana.values(dane=json.dumps(d, ensure_ascii=False), **nowe).execution_options(synchronize_session=False)
    )
    return r.rowcount == 1


def _polecenie(zl: Zlecenie) -> str:
    return zl.tekst if zl.tekst.startswith(NOTA) else po_tle.dalszy_ciag(NOTA, zl)  # drugie czekanie z rzędu


def _slowa(zl: Zlecenie, pozniejsze: Iterable[str]) -> str:
    """Słowa osoby od najstarszej: późniejsze „nie wysyłaj” ma cofnąć zgodę ze zlecenia (pozniejsza_odmowa)."""
    nowe = przytoczone.slowa(pozniejsze)
    return "\n\n".join(x for x in (zl.wlasne, *nowe) if x)


def _z_watku(s, w: ZlecenieWKolejce) -> bool:
    from openkamil import oddaj
    from openkamil.rozmowa.obsluga import zlecenie_w_watku
    from openkamil.rutyny import aplikacja, czekanie

    d, zl = json.loads(w.dane), kol.odczytaj(w)[0]
    pola: dict[str, Any] = {
        "zalaczniki": zl.zalaczniki,
        "od_innej": zl.od_innej,
        "tekst_programu": zl.tekst_programu,
        "ciag": zl.ciag,
    }
    if w.kanal == aplikacja.KANAL and (dotad := czekanie._rozmowa_aplikacji(w.watek)):
        pola["nota"] = czekanie.NOTA_ROZMOWY.format(rozmowa=dotad).strip()
    nowe = zlecenie_w_watku(s, zl.miejsce, zl.zlecajacy, None, _polecenie(zl), zl.prywatna, slowa=zl.wlasne, **pola)
    wpisy = oddaj.do_kamila(zl.miejsce, zl.zlecajacy, nowe.historia[:-1])
    od = max((i for i, x in enumerate(wpisy) if x.wiadomosc == (d.get(PO) or w.wiadomosc)), default=None)
    pozniej = (
        []
        if od is None
        else [x for x in wpisy[od + 1 :] if x.autor == zl.zlecajacy and not x.od_kamila and not x.usunieta and x.tekst]
    )
    nowe = replace(nowe, slowa=_slowa(zl, (x.tekst for x in pozniej)))
    dane = json.loads(kol.zapisz(nowe, w.watek))
    dane[PO] = pozniej[-1].wiadomosc if pozniej else d.get(PO) or w.wiadomosc
    return _pusc(s, w, "rozmowa", w.watek, dane)


def _z_okna(s, w: ZlecenieWKolejce) -> bool:
    """Zlecenie z okna albo telefonu wraca do swojej rozmowy: wynik stanie w niej na końcu."""
    from openkamil import dlugie, formularze_okna, rozmowy_aplikacji, samo_tak, slowa_rozmow, zlecenia_okna
    from openkamil.usuniete_wiadomosci import bez_usunietych

    d, zl = json.loads(w.dane), kol.odczytaj(w)[0]
    o = d["okno"]
    if zlecenia_okna.trwa(s, o["zid"]):
        return False  # osoba zleciła tam coś jeszcze: najpierw niech to się skończy
    msgs, usuniete = rozmowy_aplikacji.w_zapisie(s, o["zid"])
    if msgs and not d.get("obieg") and any(m.get("id") == o["odpowiedz"] and m.get("kto") == "pracuje" for m in msgs):
        # Okno nie zapisało jeszcze pierwszej odpowiedzi. Jeden obieg, bo zamknięte okno nie zapisze jej nigdy.
        w.dane = json.dumps({**d, "obieg": True}, ensure_ascii=False)
        return False
    pytanie = o["pytanie"] if "pytanie" in o else samo_tak.z_historii(o.get("historia") or "")
    if msgs:
        od = _miejsce_zlecenia(msgs, o, d.get(NR), usuniete)
        if od is None:
            s.delete(w)  # osoba usunęła to zlecenie z rozmowy
            return False
        if od >= 0 and msgs[od].get("kto") == "ty":
            d[NR] = msgs[od].get("id")
        od = next((i for i, m in enumerate(msgs) if d.get(PO) is not None and m.get("id") == d[PO]), od)
        wpisy = bez_usunietych(usuniete, ((m.get("id"), m) for m in msgs if m.get("tekst")))
        o["historia"] = dlugie.historia((m["kto"], str(m["tekst"])) for m in wpisy if m.get("kto") in ("ty", "kamil"))
        pozniej = [m for m in msgs[od + 1 :] if m.get("kto") == "ty" and any(m is x for x in wpisy)]
        d["slowa"] = _slowa(zl, slowa_rozmow.z_historii(o["zid"], ((m.get("id"), str(m["tekst"])) for m in pozniej), s))
        if pozniej:
            pytanie, d[PO] = None, pozniej[-1].get("id")
        o["odpowiedz"] = formularze_okna._numer()
    # Samo „tak” ze zlecenia odpowiada na to, o co Kamil pytał przed nim, a nie na jego późniejszą odpowiedź.
    o["pytanie"] = pytanie
    d["tekst"] = _polecenie(zl)
    for x in ("rodzaje", "rodzic", "obieg"):
        d.pop(x, None)
    if not _pusc(s, w, zlecenia_okna.ZRODLO, w.watek, d):
        return False
    if msgs:
        rozmowy_aplikacji.dopisz_w_zapisie(s, o["zid"], {"id": o["odpowiedz"], "kto": "pracuje", "tekst": ""})
    return True


def _miejsce_zlecenia(msgs: list[dict], o: dict, znany: int | None, usuniete: set[int]) -> int | None:
    """Gdzie w rozmowie stoi to zlecenie, a gdy nie ma go tam wcale, jego odpowiedź. None: osoba je usunęła.

    Okno numeruje najpierw odpowiedź, a potem zlecenie („Popraw” i formularz odwrotnie), i liczy po kolei. Po drugiej
    stronie odpowiedzi stoi więc sąsiednim numerem poprzednie zlecenie: nie wolno wziąć go za skasowane."""
    if znany is not None:
        if znany in usuniete:
            return None
        if (i := next((i for i, m in enumerate(msgs) if m.get("id") == znany), None)) is not None:
            return i
    nr, tekst = o["odpowiedz"], str(o.get("tekst") or "")
    odp = next((i for i, m in enumerate(msgs) if m.get("id") == nr), None)
    ludzi = {m["id"]: i for i, m in enumerate(msgs[:odp]) if m.get("kto") == "ty" and m.get("id") not in usuniete}
    wyzej, nizej = ludzi.get(nr + 1), ludzi.get(nr - 1)

    def to_samo(i: int) -> bool:
        return _to_polecenie(tekst, str(msgs[i].get("tekst") or ""))

    if wyzej is not None and (nizej is None or to_samo(wyzej) or not to_samo(nizej)):
        return wyzej
    if nizej is not None:
        dalej = msgs[nizej + 1 : odp]
        ma_swoja = any(m.get("kto") == "kamil" and (odp is not None or m.get("id") == nr - 2) for m in dalej)
        if to_samo(nizej) and not ma_swoja or nr + 1 not in usuniete and (to_samo(nizej) or not ma_swoja):
            return nizej
    if usuniete & {nr - 1, nr + 1}:
        return None
    return -1 if odp is None else odp
