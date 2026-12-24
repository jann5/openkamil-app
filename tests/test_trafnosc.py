"""Trafność wyszukiwania: narzędzia w katalogu i nazwy plików (bez modelu i sieci)."""

import re

import pytest

from openkamil import narzedzia
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.trafnosc import Nazwa, uloz

KTO = "slack:T1:U1"


def test_nazwa_wazy_wiecej_niz_wzmianka_w_opisie():
    d = [[(3.0, "poczta"), (1.0, "czyta wiadomości i kalendarz")], [(3.0, "kalendarz"), (1.0, "terminy")]]
    assert [t.numer for t in uloz("kalendarze", d)] == [1, 0]


def test_slowo_ktore_jest_wszedzie_nie_decyduje():
    d = [[(1.0, "plik faktura")], [(1.0, "plik notatka")], [(1.0, "plik umowa")]]
    t = uloz("plik umowy", d)
    assert t[0].numer == 2 and t[0].pokrycie == 1.0 and t[1].pokrycie < 0.5


@pytest.mark.parametrize("zapytanie", ["", "   ", "?!", "i na do"])
def test_puste_zapytanie_nic_nie_znajduje(zapytanie):
    assert uloz(zapytanie, [[(1.0, "plik")]]) == []


@pytest.mark.parametrize(
    ("fraza", "nazwa", "foldery", "ile"),
    [
        ("FAKT", "Faktura.csv", "", 2),
        (".xlsx", "Budżet 2026.xlsx", "", 2),
        ("umowa lokal", "Najem_lokalu-umowy_2025.pdf", "", 1),
        ("umowa kowalski", "umowa.pdf", "Klienci/Kowalski", 1),
        ("umowa kowalski", "notatka.pdf", "Umowy/Kowalski", 0),  # w samej nazwie nie ma nic z pytania
        ("umowa kowalski", "umowa.pdf", "Klienci/Nowak", 0),
        ("łódź", "Lodz plan.pdf", "", 2),
    ],
)
def test_nazwa_pliku(fraza, nazwa, foldery, ile):
    assert Nazwa(fraza).pasuje(nazwa, foldery) == ile


def _praca() -> narzedzia.Praca:
    return narzedzia.Praca(Gdzie(WLASCICIEL, "slack:T1", autor="U1"), kto=KTO)


def _szukaj(zapytanie: str) -> str:
    return narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": zapytanie})


def test_najtrafniejsze_z_katalogu_jest_pierwsze():
    z_opisem = re.findall(r"^- (\w+): ", _szukaj("historia procedury").split("Teraz niedostępne")[0], re.M)
    assert z_opisem[0] == "procedura_historia" and len(z_opisem) <= narzedzia.Z_OPISEM + 3


def test_narzedzie_widoczne_wprost_jest_wskazane(monkeypatch):
    zwykle = narzedzia.Narzedzie("latawiec_pusc", "Puść latawiec nad łąką. Reszta.", {}, lambda _p, _a: "")
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, zwykle])
    tekst = _szukaj("puść latawiec")
    assert "masz wprost" in tekst and "- latawiec_pusc: Puść latawiec nad łąką." in tekst
    assert narzedzia.BRAK_W_KATALOGU not in tekst


def test_puste_pytanie_daje_caly_katalog():
    p = _praca()
    tekst = narzedzia._szukaj_w_katalogu(p, {})
    assert all(f"- {n.nazwa}: " in tekst for n in narzedzia._katalog(p))


def test_gdy_najlepsze_jest_wylaczone_przypadkowe_go_nie_zaslaniaja(monkeypatch):
    def n(nazwa, opis, **kw):
        return narzedzia.Narzedzie(nazwa, opis, {}, lambda _p, _a: "", w_katalogu=True, **kw)

    wylaczone = n("latawiec_pusc", "Puść latawiec nad łąką.", wlaczone=lambda: False)
    inne = [n(f"inne_{i}", "Coś innego. Czasem nad łąką.") for i in range(3)]
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, wylaczone, *inne])
    tekst = _szukaj("latawiec nad łąką")
    assert "- latawiec_pusc: Puść latawiec nad łąką. Czemu nie: " in tekst and "inne_0" not in tekst
