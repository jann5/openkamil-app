"""Dawne rozpoznawanie zgód wzorami zdań, tylko dla testów zapisów sprzed `decyzje_zgody`.

W programie zdanie osoby czyta teraz model i zapisuje `zgoda_zapisz` (`zgoda_start`). Zgody i prośby zapisane dawniej
dalej obowiązują, więc testy, które je sprawdzają, tworzą je tymi samymi funkcjami, które tworzyły je w wydanych
wersjach. Włącza je `conftest.dawne_wzory` dla plików z listy `PLIKI`.
"""

from __future__ import annotations

import contextlib
from dataclasses import replace

from openkamil import narzedzia, wlasne_slowa, zasada_pytania, zgoda_cofnij, zgoda_prawda, zgody
from openkamil.narzedzia import Praca

PLIKI = frozenset(
    {
        "test_bez_pytan_o_skrypty",
        "test_bez_pytan_windows",
        "test_cofniecie_o_czym",
        "test_cofniecie_tematu",
        "test_dawne_prosby",
        "test_decyzje_dawne",
        "test_jedna_decyzja",
        "test_ktora_zgoda",
        "test_pamiec_o_pytaniu",
        "test_poczta_wysylka",
        "test_porzadek_poczty",
        "test_zawsze_pytaj",
        "test_zgoda_a_czekajace",
        "test_zgoda_czyja",
        "test_zgoda_dopelnienie",
        "test_zgoda_mowi_prawde",
        "test_zgoda_na_innego",
        "test_zgoda_przy_czym_stoi",
        "test_zgoda_wyjatek",
        "test_zgody_narzedzia",
        "test_zgody_w_kazdym_jezyku",
        "test_zlecone_bez_karty",
    }
)

# Te sprawdzają samo narzędzie zapisu: dawny wzór zapisałby zgodę drugi raz albo szerzej, niż powiedziała osoba.
BEZ_WZOROW = frozenset(
    {"test_ta_sama_zgoda_drugi_raz_nic_nie_zmienia", "test_wyjatek_od_zgody_nigdy_nie_staje_sie_zgoda"}
)

_nowa_decyzja = narzedzia._decyzja


def wlacz(monkeypatch) -> None:
    monkeypatch.setattr(narzedzia, "_o_pytaniu", _o_pytaniu)
    monkeypatch.setattr(narzedzia, "_decyzja", _decyzja)
    monkeypatch.setattr(narzedzia, "_nie_pytaj", _nie_pytaj, raising=False)


def _o_pytaniu(p: Praca, tekst: str | None = None) -> str:
    p.sprawa_cofnieta = False
    s = zgody.Slowa.z_pracy(p, cale=True)
    t = tekst if tekst is not None else s.tekst if s is not None else ""
    zamiar = zgody.rozpoznaj(narzedzia.zgoda_dopelnienie.bez_dopowiedzen(t)) if s is not None else None
    if zamiar is not None and zamiar.intencja == zgody.STALA:
        p.pytaj_teraz = False
    cofniete = narzedzia._cofnij_slowami(p, tekst)
    if not cofniete and s is not None and (zamiar is None or zamiar.intencja != zgody.COFNIJ):
        cofniete = zgoda_prawda.na_start(p, t) or (zgoda_cofnij.nota(replace(s, tekst=t)) if zamiar is None else "")
    return cofniete + _nie_pytaj(p, tekst) + zasada_pytania.ze_slow(p, tekst, razem=bool(cofniete))


def _nie_pytaj(p: Praca, tekst: str | None = None) -> str:
    """„Nie pytaj” w wiadomości tego zlecenia zapisuje zgodę od razu, dla wszystkich narzędzi tak samo. „Pytaj mnie przed
    usuwaniem” wyłącza z niej ten skutek. Oddaje dopisek dla modelu, żeby osoba usłyszała, co Kamil zrozumiał."""
    s = zgody.Slowa.z_pracy(p)
    if s is None or p.od_innej:
        return ""
    if tekst is not None:
        s = replace(s, tekst=wlasne_slowa.wlasne(tekst))
    try:
        if o_co := zgody.wylacz_ryzyko(s):
            p.pytaj_o |= frozenset(o_co)
        if (n := zgody.nie_pytaj(s)) is None:
            return ""
        z = zgody.zapisz_nie_pytaj(s.kto, n, zgody.watek_pracy(p), p.miejsce.zespol if p.miejsce else None)
    except Exception:  # noqa: BLE001  (zlecenie idzie dalej, najwyżej z kartą)
        narzedzia.log.warning("nie zapisano „nie pytaj”", exc_info=True)
        return ""
    p.pytaj_teraz = False
    if z is None:
        return ""
    return (
        f"\n\n[OpenKamil: osoba powiedziała, żeby nie pytać. Zapisane jako zgoda nr {z.id}: {z.opis}. Powiedz jej jednym "
        "zdaniem, co zrozumiałeś i czego to dotyczy, a w tym zadaniu wybieraj sam i rób do końca. Płatności i cudzych "
        "rzeczy ta zgoda nie obejmuje. Cofnie ją słowami „od teraz pytaj mnie” albo w "
        + narzedzia.tu("aplikacji („Na co Kamil ma zgodę”)")
        + ".]"
    )


def _decyzja(p: Praca, d: zgody.Dzialanie, szkic_id: int, *, karta: bool = True) -> zgody.Decyzja:
    s = zgody.Slowa.z_pracy(p)
    zamiar = zgody.rozpoznaj(s) if s is not None else None
    tylko_tu = zgody.nie_pytaj(s)
    stale = tylko_tu is None or tylko_tu.na_stale or bool(tylko_tu.rzecz)
    if d.skutek is None and s is not None and zamiar is not None and zamiar.intencja == zgody.STALA and stale:
        with contextlib.suppress(zgody.BladZgody):
            z = zgody.udziel(d, s)
            return zgody.Decyzja(True, zgody.BEZ_PYTANIA, f"zgoda stała nr {z.id} z Twoich słów", z.id)
    return _nowa_decyzja(p, d, szkic_id, karta=karta)
