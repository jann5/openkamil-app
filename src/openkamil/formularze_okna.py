"""Formularz w rozmowie w aplikacji (okno i telefon).

W komunikatorze formularz jest wiadomością na czacie. Tutaj jest kafelkiem w rozmowie: najpierw przy „Kamil pracuje…”,
a po końcu pracy pod jej wynikiem. Dane z niego trafiają zawsze w jedno miejsce:
- do pracy, która jeszcze trwa albo czeka na swoją kolej;
- a gdy już się skończyła, do nowego zlecenia w tej samej rozmowie i w tej samej sesji. Robi je kolejka, więc wynik
  przychodzi także przy zamkniętym oknie, na telefonie i po ponownym uruchomieniu.

Wypełnione pola widać w rozmowie jako wiadomość osoby. To dane, a nie jej zgoda (`polecenia.py`).
Pliki z formularza leżą w załącznikach rozmowy, tak jak dołączone do wiadomości: `Ankieta.pliki` zostaje puste.
"""

from __future__ import annotations

import logging
import random
import time
from typing import TYPE_CHECKING

from sqlalchemy.exc import DBAPIError

from openkamil import formularze_w_toku, pytania
from openkamil.formularz import PLIK, po_ludzku
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import aplikacja

if TYPE_CHECKING:
    from openkamil.sterowanie import Sterowanie

log = logging.getLogger(__name__)

COFNIJ_S = 15 * 60  # tyle formularz skasowany z wiadomością czeka na „Cofnij”
DANE_PL = "Dane z formularza „{}”:"
DANE_EN = "Details from the form “{}”:"
BEZ_ROZMOWY = (
    "tej rozmowy nie ma na komputerze z Kamilem, więc formularz nie ma gdzie się pokazać. Zrób wszystko, co od tych "
    "danych nie zależy, a w odpowiedzi wypisz krótką listę tego, czego brakuje, i poproś o to w jednej wiadomości"
)

# Formularz -> zapis zlecenia, z którego powstał (`zlecenia_okna`: rozmowa, treść, wybór modelu…), i słowa osoby.
_konteksty: dict[str, dict] = {}
_odlozone: dict[str, tuple[float, str, pytania.Ankieta]] = {}  # id -> kiedy, rozmowa, formularz


# --- pokazanie ----------------------------------------------------------------------------------------------------------
def pokaz(id_: str, okno: dict, praca: int | None, wlasne: str) -> bool:
    """Formularz od razu w rozmowie, a praca `praca` (numer w kolejce) idzie dalej."""
    a = pytania.przypisz(
        id_,
        miejsce=aplikacja.miejsce(okno["zid"]),
        zadanie=pytania.zadanie_z(okno["tekst"]),
        wznow=_wznow,
        odswiez=None,
    )
    if a is None:
        return False
    a.pokazana, a.zlecenie = True, praca
    podlacz(a, {**okno, "wlasne": wlasne})
    a.zapis()
    return True


def podlacz(a: pytania.Ankieta, okno: dict) -> None:
    """Także po ponownym uruchomieniu (`karty_po_restarcie`)."""
    from openkamil import karty_po_restarcie

    _konteksty[a.id] = okno
    a.wznow = _wznow
    a.zapis = lambda: karty_po_restarcie.zapisz_formularz_okna(a, okno)


def bez_rozmowy(_id: str) -> bool:
    """Rozmowa żyje tylko w telefonie: nie ma dokąd oddać wyniku po formularzu, więc Kamil pyta zwykłym zdaniem."""
    raise BladPamieci(BEZ_ROZMOWY)


def po_pracy(praca: int | None, *, porzuc: bool = False) -> None:
    """Praca się skończyła, a jej numer może dostać inna. `porzuc`: człowiek ją zatrzymał albo skończyła się usterką."""
    if not porzuc:
        pytania.koniec_pracy(praca)  # od teraz liczy się cisza
    for a in pytania.formularze_pracy(praca):
        if porzuc:
            _usun(a)
            continue
        a.zlecenie = None
        if a.zapis is not None:
            a.zapis()


def pod_wynikiem(ids: tuple[str, ...], sterowanie: Sterowanie) -> list[str]:
    """Formularze, które stoją pod odpowiedzią i dalej czekają."""
    if sterowanie.czy_zatrzymane:
        return []
    for a in pytania.czekajace(ids):
        if a.formularz and not a.pokazana and sterowanie.przy_formularzu is not None:
            try:
                sterowanie.przy_formularzu(a.id)
            except BladPamieci:
                pytania.wycofaj(a.id)
        if a.pokazana and a.zapis is not None:
            a.zlecenie = None  # praca się skończyła
            a.zapis()  # doszła sesja, w której Kamil do niej wróci
    return [a.id for a in pytania.czekajace(ids) if a.formularz and a.pokazana]


def z_rozmowy(id_: str) -> bool:
    """Formularz z pracy zleconej w rozmowie. False: ze stałego zadania, które robi kolejka."""
    return id_ in _konteksty


def w_toku(zid: str) -> list[str]:
    """Formularze pracy, która w tej rozmowie jeszcze trwa: kafelek stoi przy „Kamil pracuje…”."""
    return [a.id for a in _z_rozmowy(zid) if a.zlecenie is not None]


def _z_rozmowy(zid: str) -> list[pytania.Ankieta]:
    return [a for a in pytania.czekajace([i for i, o in list(_konteksty.items()) if o["zid"] == zid]) if a.formularz]


# --- odpowiedź ----------------------------------------------------------------------------------------------------------
def czeka(zid: str | None) -> pytania.Ankieta | None:
    """Najnowszy formularz, który czeka w tej rozmowie, także pod wynikiem stałego zadania."""
    from openkamil import rozmowy_aplikacji

    if not zid:
        return None
    try:
        ids = [i for m in rozmowy_aplikacji.wiadomosci(zid) for i in _numery(m)]
    except DBAPIError:  # praca ma ruszyć mimo zajętej bazy, a formularze z tej rozmowy i tak pamiętamy
        log.warning("nie odczytałem rozmowy, więc szukam tylko formularzy z pamięci")
        ids = []
    wszystkie = {a.id: a for a in (*_z_rozmowy(zid), *pytania.czekajace(ids)) if a.formularz and a.miejsce is not None}
    return max(wszystkie.values(), key=lambda a: a.utworzono, default=None)


def _numery(m: dict) -> list[str]:
    lista = m.get("formularze")
    return [i for i in lista if isinstance(i, str)] if isinstance(lista, list) else []


def odpowiedz_zdaniem(zid: str | None, tekst: str, *, w_toku: bool = False) -> pytania.Ankieta | None:
    """Zwykła wiadomość zamiast wypełnienia. Pracę po niej robi ten, kto ją przyjął, a przy `w_toku` dostaje ją praca,
    która trwa. None: nic tu nie czeka."""
    a = czeka(zid)
    if a is None or a.miejsce is None:
        return None
    return pytania.odpowiedz_wiadomoscia(a.miejsce, a.kto, tekst, karta=a.id, wznow=w_toku)


def po_zdaniu(
    a: pytania.Ankieta, tekst: str, slowa: tuple[str, ...]
) -> tuple[str, tuple[str, ...], pytania.Wznowienie | None]:
    """(polecenie, słowa osoby, sesja) dla pracy, którą zaczyna wiadomość napisana zamiast wypełnienia. W formularzu
    zostaje tylko początek bardzo długiej wiadomości, więc jej całość idzie wtedy na koniec."""
    from openkamil import polecenia

    wlasne = "\n".join(t for t in (slowa[0], (_konteksty.get(a.id) or {}).get("wlasne")) if t)
    polecenie = pytania.polecenie_wznowienia(a)
    if len(tekst.strip()) > len(a.napisal):
        polecenie += f"\n\n{tekst}"
    return polecenia.zapamietaj(polecenie, wlasne), (wlasne, *slowa[1:]), a.wznowienie


def do_trwajacej(zid: str, tekst: str) -> bool:
    """Wiadomość w trakcie pracy, której formularz czeka: to odpowiedź na niego. False: zwykły dopisek."""
    if not w_toku(zid):
        return False
    return odpowiedz_zdaniem(zid, tekst, w_toku=True) is not None


def ma_plik(a: pytania.Ankieta) -> bool:
    return any(p.rodzaj == PLIK and o not in pytania.BEZ_WYBORU for p, o in zip(a.pytania, a.odpowiedzi, strict=False))


def _wznow(a: pytania.Ankieta) -> None:
    """Dane do pracy, która trwa albo czeka na kolej, a gdy jej nie ma, nowa. Błąd: formularz czeka dalej."""
    from openkamil import pliki_zlecen, polecenia, zlecenia_okna
    from openkamil.ai import api

    okno = _konteksty[a.id]
    zid = okno["zid"]
    dane = formularze_w_toku.zmiana(a, w_toku=a.zlecenie is not None)
    katalog = pliki_zlecen.wejscie(zid) if ma_plik(a) else None
    if (praca := api.praca_okna(zid)) is not None:
        if katalog is not None and praca.sterowanie.przyjmij_katalog is not None:
            praca.sterowanie.przyjmij_katalog(katalog)
        if praca.sterowanie.dopisz(dane):
            dopisz_banke(zid, banka_z_danymi(a))
            return
    if zlecenia_okna.dopisz(zid, dane, katalog):
        dopisz_banke(zid, banka_z_danymi(a))
        return
    slowa = pytania.slowa_czlowieka(a, okno.get("wlasne") or "")
    tekst = polecenia.zapamietaj(pytania.polecenie_wznowienia(a), slowa)
    nowa_praca(okno, tekst, slowa, banka_z_danymi(a), a.wznowienie)


def nowa_praca(okno: dict, tekst: str, slowa: str, banka: str, wznowienie: pytania.Wznowienie | None = None) -> None:
    """Dalszy ciąg zlecenia `okno` w tej samej rozmowie, przez kolejkę. `banka`: co widać w niej jako słowa osoby."""
    from openkamil import dlugie, kolejka, pliki_zlecen, rozmowy_aplikacji, usuniete_wiadomosci, zlecenia_okna

    zid = okno["zid"]
    k = kolejka.aktywna()
    if k is None or k.rozmowa_kanalu(aplikacja.KANAL) is None:
        raise RuntimeError("kolejka zleceń jeszcze nie działa")
    msgs = rozmowy_aplikacji.wiadomosci(zid)
    if not msgs:
        raise RuntimeError("nie ma już tej rozmowy")
    wpisy = ((m.get("id"), (m["kto"], str(m.get("tekst") or ""))) for m in msgs if m.get("kto") in ("ty", "kamil"))
    nr = _numer()
    id_ = zlecenia_okna.do_kolejki(
        zid,
        nr + 1,
        tekst=tekst,
        historia=dlugie.historia(usuniete_wiadomosci.bez_usunietych(usuniete_wiadomosci.skasowane(zid), wpisy)),
        slowa=(slowa, *okno.get("slowa", ())),
        zalaczniki=pliki_zlecen.wejscie(zid, tekst, True),
        skad=okno["skad"],
        wybor=okno["wybor"],
        wznowienie=wznowienie,
    )
    try:
        moja = [{"id": nr, "kto": "ty", "tekst": banka}] if banka else []
        rozmowy_aplikacji.dopisz_zlecenie(zid, {"msgs": [*moja, {"id": nr + 1, "kto": "pracuje", "tekst": ""}]})
    except Exception:
        zlecenia_okna.wycofaj_z_kolejki(id_)
        raise
    k.obudz()


def _numer() -> int:
    """Numer wiadomości w tym samym kształcie, jaki nadaje okno."""
    return int(time.time() * 1000) * 1000 + random.randrange(900)  # noqa: S311 - to nie sekret


def banka_z_danymi(a: pytania.Ankieta) -> str:
    """Co osoba podała, jako jej wiadomość w rozmowie. "" gdy nic (cisza) albo gdy napisała to zwykłym zdaniem."""
    pola = [
        f"- {p.tekst}: {po_ludzku(p, o, a.en)}"
        for p, o in zip(a.pytania, a.odpowiedzi, strict=False)
        if o not in pytania.BEZ_WYBORU or o == pytania.ZDECYDUJ
    ]
    if a.napisal or not pola:
        return ""
    return "\n".join([(DANE_EN if a.en else DANE_PL).format(a.tytul), *pola])


def dopisz_banke(zid: str, tekst: str) -> None:
    """Wiadomość osoby nad „Kamil pracuje…”. Dane już ma praca, więc kłopot z zapisem wiadomości niczego nie cofa."""
    from openkamil import rozmowy_aplikacji

    if tekst:
        try:
            rozmowy_aplikacji.wstaw_przed_praca(zid, {"id": _numer(), "kto": "ty", "tekst": tekst})
        except Exception:  # noqa: BLE001
            log.exception("wiadomość osoby w rozmowie %s", zid)


# --- usunięte rozmowy i wiadomości ----------------------------------------------------------------------------------------
def _zdejmij(a: pytania.Ankieta) -> None:
    a.stan = pytania.WYGASLO
    pytania.wycofaj(a.id)
    if a.zapis is not None:
        a.zapis()


def _usun(a: pytania.Ankieta) -> None:
    _zdejmij(a)
    _konteksty.pop(a.id, None)
    pytania.zwolnij(a)


def zapomnij(zid: str = "", *, tylko_w_toku: bool = False) -> None:
    """Rozmowa usunięta (bez `zid`: wszystkie). Formularz nie wraca i nie rusza po ciszy. `tylko_w_toku`: rozmowa
    zostaje, skończyła się bez wyniku praca, która pytała."""
    for a in pytania.czekajace([i for i, o in list(_konteksty.items()) if not zid or o["zid"] == zid]):
        if a.zlecenie is not None or not tylko_w_toku:
            _usun(a)
    if tylko_w_toku:
        return
    for id_, (_kiedy, rozmowa, a) in list(_odlozone.items()):
        if not zid or rozmowa == zid:
            del _odlozone[id_]
            _usun(a)


def odloz(zid: str, ids: set[str]) -> None:
    """Człowiek usunął wiadomość z formularzem. Na „Cofnij” czeka chwilę w samej pamięci programu."""
    _porzadki()
    for a in pytania.czekajace(tuple(ids)):
        if a.formularz:
            _zdejmij(a)
            _odlozone[a.id] = (time.monotonic(), zid, a)


def oddaj(zid: str, ids: set[str]) -> None:
    """„Cofnij”: formularz znów czeka, także po następnym uruchomieniu."""
    _porzadki()
    for id_ in ids & _odlozone.keys():
        _kiedy, rozmowa, a = _odlozone[id_]
        if rozmowa != zid:
            continue
        del _odlozone[id_]
        a.stan = pytania.CZEKA
        pytania.przywroc(a)
        if a.zapis is not None:
            a.zapis()


def _porzadki() -> None:
    od = time.monotonic() - COFNIJ_S
    for id_, (kiedy, _rozmowa, a) in list(_odlozone.items()):
        if kiedy < od:
            del _odlozone[id_]
            _usun(a)
