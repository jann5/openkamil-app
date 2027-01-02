"""Prośba o pomoc na stronie z rozmowy w aplikacji (okno i telefon).

Na czacie do zadania wraca karta prośby. W aplikacji robiło to okno, i tylko z otwartą rozmową: kto pomógł Kamilowi i
zamknął okno, zostawiał go z niedokończoną pracą. Teraz koniec pomocy („Gotowe” na kafelku, w pasku okna przeglądarki
Kamila albo na stronie z linku) zauważa serwer i sam wraca do zadania, raz na prośbę:
- dokłada go do pracy, która w tej rozmowie trwa albo czeka na swoją kolej;
- a gdy jej nie ma, daje kolejce nowe zlecenie w tej samej rozmowie, z tym samym wyborem modelu.

Oknu zostaje to, czego serwer nie zrobi: rozmowa, której nie ma na tym komputerze, i powrót, który się nie udał.
"""

from __future__ import annotations

import logging
from functools import partial

from openkamil import formularze_okna, uwaga

log = logging.getLogger(__name__)

GOTOWE_PL = "Gotowe, zrobione w przeglądarce Kamila."  # te same słowa co w oknie (i18n/pl/przejmij.ts)
GOTOWE_EN = "Done, finished in Kamil’s browser."
MAX_OSTATNICH = 200

# Rozmowa -> zlecenie, pod którego wynikiem stoi „Zaloguj się do Gmaila / Outlooka”: prośba powstaje dopiero po kliknięciu.
_do_poczty: dict[str, dict] = {}


def po_pracy(okno: dict, ids: tuple[str, ...] | list[str], poczta: bool = False) -> None:
    """Praca w rozmowie się skończyła, a te prośby dalej czekają na człowieka. `okno`: zapis zlecenia (zlecenia_okna)
    i `wlasne`, słowa osoby."""
    for id_ in ids:
        _podlacz(id_, okno)
    _do_poczty.pop(okno["zid"], None)
    if poczta:
        _do_poczty[okno["zid"]] = okno
        for stara in list(_do_poczty)[:-MAX_OSTATNICH]:
            _do_poczty.pop(stara, None)


def logowanie_do_poczty(id_: str, zid: str, en: bool) -> None:
    """Kliknięte pod wynikiem w rozmowie. Bez zapisu tego zlecenia (po restarcie) do zadania wraca okno."""
    if (okno := _do_poczty.get(zid)) is not None:
        _podlacz(id_, okno, en)


def _podlacz(id_: str, okno: dict, en: bool | None = None) -> None:
    uwaga.przypisz_rozmowie(
        id_,
        rozmowa=okno["zid"],
        zadanie=uwaga.zadanie_z(okno["tekst"]),
        slowa=okno.get("wlasne") or "",
        wznow=partial(_wznow, okno),
        en=en,
    )


def _wznow(okno: dict, p: uwaga.Prosba) -> None:
    """Błąd: polecenie powrotu dostanie okno, gdy człowiek wejdzie w rozmowę."""
    from openkamil import polecenia, rozmowy_aplikacji, zlecenia_okna
    from openkamil.ai import api
    from openkamil.poczta import w_przegladarce
    from openkamil.sterowanie import Zmiana

    zid = okno["zid"]
    w_przegladarce.po_prosbie(p.id, p.stan)  # „Gotowe” bez skrzynki to jeszcze nie koniec logowania
    if rozmowy_aplikacji.usunieta(zid):
        return
    polecenie = uwaga.polecenie_wznowienia(p)
    banka = GOTOWE_EN if p.en else GOTOWE_PL
    zmiana = Zmiana(polecenie, slowa="")  # kliknięcie to nie słowa osoby
    praca = api.praca_okna(zid)
    if (praca is not None and praca.sterowanie.dopisz(zmiana)) or zlecenia_okna.dopisz(zid, zmiana):
        formularze_okna.dopisz_banke(zid, banka)
        return
    slowa = p.slowa or ""
    formularze_okna.nowa_praca(okno, polecenia.zapamietaj(polecenie, slowa), slowa, banka)
