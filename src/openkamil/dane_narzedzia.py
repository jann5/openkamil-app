"""Narzędzia do pracy na kilku listach naraz (dane.py): dane_policz i dane_zmien. Zmianę cofa lista_cofnij."""

from __future__ import annotations

from typing import TYPE_CHECKING

from openkamil import dane, listy, listy_slowa, odswiezanie_stan, podglad_plikow, seria, szablony
from openkamil import pliki as pl
from openkamil.listy_narzedzia import _DANE, _TEKSTY, _kto_widzi, _tablica, _uwagi
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from collections.abc import Sequence

    from openkamil.narzedzia import Narzedzie, Praca

_PLIKI = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "plik": {"type": "string", "description": "nazwa pliku ze zlecenia albo pełna ścieżka"},
            "arkusz": {"type": "string", "description": "gdy jest ich kilka"},
            "jako": {"type": "string", "description": "nazwa tabeli w SQL; brak: nazwa pliku bez końcówki"},
        },
        "required": ["plik"],
        "additionalProperties": False,
    },
}


def _pliki(p: Praca, a: dict, teksty: Sequence[str]) -> list[dane.Plik]:
    podane = a.get("pliki") or []
    podane = podane if isinstance(podane, list) else [podane]
    if len(podane) > dane.MAX_PLIKOW:
        raise BladPamieci(f"pliki: najwyżej {dane.MAX_PLIKOW} naraz")
    kolumny = {seria.klucz(x) for t in teksty for x in dane.CUDZYSLOW.findall(t)}  # po nich poznaję wiersz nagłówka
    wynik = []
    for x in podane:
        x = {"plik": x} if isinstance(x, str) else x
        if not isinstance(x, dict) or not x.get("plik"):
            raise BladPamieci('pliki: [{"plik": "wyciag.csv", "jako": "wyciag"}]')
        plik = pl.znajdz(x["plik"], p.katalogi())
        lista = seria.wczytaj(plik, x.get("arkusz") or "", kolumny, z_ukrytymi=True)
        wynik.append(dane.Plik(dane.nazwa_tabeli(x.get("jako"), plik.name), lista))
    return wynik


def _uwagi_plikow(pliki: Sequence[dane.Plik]) -> list[str]:
    return [u for x in pliki for u in x.lista.uwagi]


def _policz(p: Praca, a: dict) -> str | tuple[str, bytes, str]:
    from openkamil.narzedzia import _oddaj

    sql = a["zapytanie"].strip()
    pliki = _pliki(p, a, [sql])
    nazwa = (a.get("plik") or "").strip()
    w = dane.policz(p.gdzie, p.miejsce, sql, pliki, ile=listy.MAX_WIERSZY if nazwa else listy.W_ODPOWIEDZI)
    if not nazwa:
        return f"{listy.tekstem(w.wynik)}\n\n{_DANE}{_uwagi(_uwagi_plikow(pliki))}"
    cel = p.katalog_wynikow() / pl.nazwa_pliku(nazwa, ".xlsx")
    sumy = listy.do_xlsx(cel, w.do_pliku, w.wynik, [str(s) for s in a.get("sumy") or []])
    _oddaj(p, cel)
    razem = "".join(f", {k}: {pl.liczba(v)}" for k, v in sumy.items())
    t = f"Gotowe: {cel.name}, {listy.ile_wierszy(len(w.wynik.wiersze))}{razem}. Plik pójdzie do wątku z odpowiedzią."
    if w.wynik.wiecej:
        t += f" Uwaga: plik ma pierwsze {listy.MAX_WIERSZY} wierszy, wynik jest dłuższy."
    return podglad_plikow.dolacz(t + _uwagi(_uwagi_plikow(pliki)), [cel])


def _zmien(p: Praca, a: dict) -> str:
    polecenia = a["polecenia"]
    polecenia = [polecenia] if isinstance(polecenia, str) else polecenia
    if not isinstance(polecenia, list) or not all(isinstance(x, str) and x.strip() for x in polecenia) or not polecenia:
        raise BladPamieci("polecenia: lista tekstów, w każdym jedno INSERT, UPDATE albo DELETE")
    if len(polecenia) > dane.MAX_POLECEN:
        raise BladPamieci(f"polecenia: najwyżej {dane.MAX_POLECEN} naraz")
    pliki = _pliki(p, a, polecenia)
    proba = bool(a.get("proba"))
    slowa = listy_slowa.slowa(p)
    if not proba and szablony.pilnowane(p):  # które listy ruszą te polecenia, wie dopiero próba
        zmienione = dane.zmien(p.gdzie, p.miejsce, polecenia, pliki, slowa=slowa, proba=True).listy
        if zmienione:
            szablony.chron(p, *(x.widok for x in zmienione))
    with odswiezanie_stan.zapisuje(p):
        w = dane.zmien(p.gdzie, p.miejsce, polecenia, pliki, slowa=slowa, proba=proba)
    uwagi = _uwagi(w.uwagi, _uwagi_plikow(pliki))
    if not w.listy:
        return f"Nic się nie zmieniło: żaden wiersz nie pasuje albo już tak było. Sprawdź warunki przez dane_policz.{uwagi}"
    linie = [
        f"- „{x.widok.nazwa}”: {x.opis}. Na liście: {listy.ile_wierszy(x.ile)}."
        + ("" if proba else f"{_kto_widzi(p, x.widok)}{_tablica(x.widok.id)}")
        for x in w.listy
    ]
    if proba:
        return "\n".join(["Próba, nic nie jest zapisane. Tak by się zmieniło:", *linie]) + uwagi
    if len(linie) > 1:
        koniec = "Cofnięcie (lista_cofnij) na dowolnej z tych list przywraca wszystkie naraz."
    else:
        koniec = "Zmianę da się cofnąć (lista_cofnij)."
    return "\n".join(["Zapisane:", *linie, koniec]) + uwagi


_SQL = (
    'Nazwy list i kolumn w cudzysłowie ("Faktury", "Kwota"), teksty w apostrofach, daty to RRRR-MM-DD, tak/nie to '
    "'tak' i 'nie'."
)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "dane_policz",
            "Połącz kilka list, które prowadzisz, i pliki z tabelami (Excel, CSV, PDF) i policz na nich jednym zapytaniem: "
            "kto zamówił, a nie zapłacił, sprzedaż według opiekuna klienta, czego brakuje na jednej liście wobec "
            "drugiej. Wynik w tekście albo jako Excel. Jedną listę liczy lista_czytaj, a jeden plik tabela_policz. "
            "Dane z bazy połączysz, gdy najpierw zapiszesz je do pliku (baza_zapytanie z do_pliku).",
            {
                "zapytanie": (
                    "string",
                    True,
                    f"SELECT w SQLite, także WITH i JOIN. Tabele to wszystkie listy, które tu widać, i podane pliki. {_SQL} "
                    "Kwoty z rachunku zaokrąglij: round(…, 2)",
                ),
                "pliki": (_PLIKI, False, "pliki z tabelami do połączenia"),
                "plik": ("string", False, "nazwa pliku: wynik idzie do wątku jako Excel"),
                "sumy": (_TEKSTY, False, "kolumny wyniku z wierszem Razem w pliku"),
            },
            _policz,
            "Zanim połączysz po nazwie albo numerze, sprawdź, czy po obu stronach są zapisane tak samo, i powiedz "
            "człowiekowi, czego nie dało się dopasować.",
            w_katalogu=True,
            pliki=True,
            czyta=True,
            skrot="Połącz kilka list i plików z tabelami i policz na nich jednym zapytaniem.",
        ),
        Narzedzie(
            "dane_zmien",
            "Zmień wiele wierszy naraz według reguły, także na kilku listach i na podstawie pliku: oznacz jako opłacone "
            "faktury, które są na wyciągu, przenieś zamknięte sprawy do archiwum, podnieś ceny o 5%, usuń powtórki. "
            "Wszystko albo nic, a jedno cofnięcie przywraca wszystkie zmienione listy. Kilka znanych wierszy "
            "zapisuje lista_zapisz, a kolumny zmienia lista_zmien.",
            {
                "polecenia": (
                    _TEKSTY,
                    True,
                    "polecenia SQLite wykonywane po kolei, każde osobno: INSERT, UPDATE albo DELETE na listach, które tu "
                    f"widać. {_SQL} W INSERT wymień kolumny; numer wiersza nadaje lista. Pliki są tylko do odczytu. Kwoty "
                    "z rachunku zaokrąglij: round(…, 2)",
                ),
                "pliki": (_PLIKI, False, "pliki z tabelami, z których korzystają polecenia"),
                "proba": ("boolean", False, "true: tylko pokaż, co by się zmieniło, bez zapisu"),
            },
            _zmien,
            "Gdy reguła obejmuje dużo wierszy albo dopasowanie jest niepewne, zacznij od proba: true i sprawdź liczby.",
            w_katalogu=True,
            pliki=True,
            zapisuje=True,
            powtarzalne=True,
            skrot="Zmień wiele wierszy według reguły na jednej albo kilku listach naraz, także na podstawie pliku.",
        ),
    ]
