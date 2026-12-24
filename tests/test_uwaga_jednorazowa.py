"""Uwaga do jednej rzeczy zmienia tylko tę rzecz. Na stałe zostaje to, co przyda się dalej: „zawsze”, upodobanie, stałe
dane i uwaga powtórzona przy innej rzeczy. Dane fikcyjne."""

import json
from datetime import UTC, datetime

import pytest

from openkamil import narzedzia, pamiec, szkice, uczenie, zgoda
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, Szkic
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce

ANIA = "slack:T1:UANIA"
G = Gdzie(ANIA, "slack:T1", autor="UANIA")
APLIKACJA = Gdzie(WLASCICIEL)


@pytest.fixture(autouse=True)
def baza():
    migruj()
    przed = set(narzedzia._sesje)
    yield
    for token in set(narzedzia._sesje) - przed:  # praca z _po_popraw kończy się razem z testem
        narzedzia.zamknij(token)


def _szkic(uwaga, *, watek="1.1", tytul="Zmiana nazwy pliku", osoba=ANIA, podglad="stara.csv → koszty_stare.csv"):
    """Szkic odrzucony przez „Popraw” z uwagą, tak jak zostaje w bazie po kliknięciu."""
    slack = osoba == ANIA
    with sesja() as s:
        sz = Szkic(
            kto=osoba,
            osoba=osoba,
            narzedzie="dysk_zmien_nazwe",
            argumenty="{}",
            tytul=tytul,
            podglad=podglad,
            stan=szkice.CZEKA,
            kanal="slack" if slack else None,
            rozmowa="C1" if slack else None,
            watek=watek if slack else None,
        )
        s.add(sz)
        s.flush()
        id_ = sz.id
    r = szkice.odrzuc(id_, osoba, uwaga)
    assert r.ok
    return r.szkic


def _po_popraw(uwaga, *, watek="1.1", g=G, **k):
    """Praca Kamila po „Popraw”, jak zakłada ją wykonawca."""
    tekst = zgoda.polecenie_poprawki(_szkic(uwaga, watek=watek, osoba=g.osoba, **k), uwaga)
    m = Miejsce("slack", "T1", "C1", watek) if g is G else None
    token, p = narzedzia.otworz(g, miejsce=m, slowa=(tekst,) if m else ())
    p.uwaga = uczenie.tresc_uwagi(tekst)
    assert p.uwaga == uwaga
    return p


def _lekcja(p, jak, na_stale, **k):
    tekst, blad = narzedzia.wywolaj(p, "pamiec_lekcja", {"jak": jak, "na_stale": na_stale, **k})
    assert not blad, tekst
    return tekst


def _w_pamieci(g=G):
    return [f.tekst for f in pamiec.fakty(g)]


@pytest.mark.parametrize("powod", uczenie.POWODY)
@pytest.mark.parametrize(
    ("uwaga", "jak"),
    [
        ("nazwij go koszty_grudzień.csv", "plik kosztów ma się nazywać koszty_grudzień.csv"),
        ("ma być 4 500 zł, nie 4 800", "kwota w ofercie to 4 500 zł"),
        ("spotkanie jest 14.01, nie 15.01", "spotkanie z Hurtownią Demo jest 14.01"),
        ("change the due date to 2027-01-20", "due date is 2027-01-20"),
    ],
)
def test_jednorazowa_nazwa_kwota_i_data_nie_zostaja(uwaga, jak, powod):
    p = _po_popraw(uwaga)
    wynik = _lekcja(p, jak, powod, cytat=uwaga)
    assert wynik == uczenie.TYLKO_TA_RZECZ and p.zapamietane == []
    # Tą samą drogą nie przejdzie też zwykły fakt.
    tekst, blad = narzedzia.wywolaj(p, "pamiec_zapisz", {"tekst": jak})
    assert not blad and tekst == uczenie.TYLKO_TA_RZECZ
    assert _w_pamieci() == []


def test_poprawka_jednego_szkicu_nie_nadpisuje_stalego_faktu():
    f = pamiec.zapisz_fakt(G, "Oferta podstawowa kosztuje 4 800 zł")
    p = _po_popraw("tu daj 4 500 zł")
    tekst, _ = narzedzia.wywolaj(p, "pamiec_zmien", {"id": f.id, "tekst": "Oferta podstawowa kosztuje 4 500 zł"})
    assert tekst == uczenie.TYLKO_TA_RZECZ and _w_pamieci() == ["Oferta podstawowa kosztuje 4 800 zł"]
    narzedzia.wywolaj(p, "pamiec_zmien", {"id": f.id, "tekst": ""})  # zapomnieć wolno zawsze
    assert _w_pamieci() == []


@pytest.mark.parametrize(
    "uwaga",
    [
        "zawsze nazywaj tak pliki kosztów: koszty_miesiąc.csv",
        "od teraz koszty_miesiąc.csv",
        "always name it koszty_miesiąc.csv",
    ],
)
def test_zawsze_nazywaj_tak_zostaje(uwaga):
    p = _po_popraw(uwaga)
    wynik = _lekcja(p, "nazwa według wzoru koszty_miesiąc.csv", "zawsze", kiedy="pliki kosztów")
    assert "zapisano lekcję" in wynik and len(p.zapamietane) == 1  # aplikacja pokaże to z „Cofnij”
    assert _w_pamieci() == ["Pliki kosztów: nazwa według wzoru koszty_miesiąc.csv"]
    pamiec.cofnij_fakt(G, p.zapamietane[0])
    assert _w_pamieci() == []


def test_zawsze_musi_pasc_w_slowach_osoby_a_nie_w_szkicu():
    p = _po_popraw("nazwij go koszty_grudzień.csv", podglad="Zawsze nazywaj pliki koszty_grudzień.csv")
    assert _lekcja(p, "nazwa koszty_grudzień.csv", "zawsze", cytat="Zawsze nazywaj pliki") == uczenie.TYLKO_TA_RZECZ
    # Wcześniejsza wiadomość tej osoby w wątku wystarczy, gdy Kamil poda jej słowa.
    p.slowa = (*p.slowa, "Pliki kosztów zawsze z nazwą miesiąca, np. koszty_grudzień.csv")
    assert "zapisano" in _lekcja(
        p, "nazwa z miesiącem, np. koszty_grudzień.csv", "zawsze", cytat="zawsze z nazwą miesiąca"
    )


@pytest.mark.parametrize("uwaga", ["za długie, tylko tym razem krócej", "wolę krócej, ale tylko ten raz"])
def test_slowa_na_raz_sa_wazniejsze(uwaga):
    assert _lekcja(_po_popraw(uwaga), "pisz krócej", "upodobanie") == uczenie.TYLKO_TA_RZECZ


@pytest.mark.parametrize(
    ("uwaga", "jak", "powod"),
    [
        ("za długie", "najwyżej 2-3 zdania, bez wstępu", "upodobanie"),
        ("zły adres, ma być ewa@zloty-klos.example", "pisz na ewa@zloty-klos.example", "dane"),
    ],
)
def test_upodobanie_i_stale_dane_zostaja_od_razu(uwaga, jak, powod):
    assert "zapisano lekcję" in _lekcja(_po_popraw(uwaga), jak, powod, kiedy="maile")


def test_ta_sama_uwaga_przy_innej_rzeczy_zostaje():
    uwaga = "nazwij plik koszty_grudzień.csv"
    jak = "plik kosztów nazywaj koszty_grudzień.csv"
    assert _lekcja(_po_popraw(uwaga, watek="1.1"), jak, "nie") == uczenie.TYLKO_TA_RZECZ
    # Druga poprawka tej samej rzeczy w tym samym wątku to jeszcze nie powtórka.
    assert _lekcja(_po_popraw(uwaga, watek="1.1"), jak, "powtorka") == uczenie.TYLKO_TA_RZECZ
    assert "zapisano lekcję" in _lekcja(_po_popraw(uwaga, watek="2.2"), jak, "powtorka")


def test_powtorka_bez_dowodu_nie_wystarczy_a_znowu_tak():
    jak = "plik nazywaj koszty_grudzień.csv"
    assert _lekcja(_po_popraw("nazwij go koszty_grudzień.csv"), jak, "powtorka") == uczenie.TYLKO_TA_RZECZ
    assert "zapisano" in _lekcja(_po_popraw("znowu zła nazwa, ma być koszty_grudzień.csv"), jak, "powtorka")


def test_powtorka_w_aplikacji():
    uwaga = "nazwij plik koszty_grudzień.csv"
    jak = "plik kosztów nazywaj koszty_grudzień.csv"

    def rozmowa(id_, dzien, tekst):
        with sesja() as s:
            dane = json.dumps({"msgs": [{"kto": "ty", "tekst": tekst}, {"kto": "kamil", "tekst": "Gotowe."}]})
            kiedy = datetime.now(UTC).replace(microsecond=dzien)
            s.add(RozmowaAplikacji(id=id_, dane=dane, utworzono=kiedy, zmieniono=kiedy))

    rozmowa("b", 2, uwaga)  # tylko ta rozmowa, w której właśnie padła uwaga
    assert _lekcja(_po_popraw(uwaga, g=APLIKACJA), jak, "powtorka") == uczenie.TYLKO_TA_RZECZ
    assert "zapisano" in _lekcja(_po_popraw(uwaga, g=APLIKACJA, tytul="Nowy plik kosztów"), jak, "powtorka")


def test_popraw_a_potem_odrzuc_nie_zostawia_sladu():
    p = _po_popraw("nazwij go koszty_grudzień.csv")
    _lekcja(p, "plik ma się nazywać koszty_grudzień.csv", "dane")
    with sesja() as s:
        nowy = Szkic(
            kto=ANIA, osoba=ANIA, narzedzie="dysk_zmien_nazwe", argumenty="{}", tytul="Nazwa", podglad="x", stan="czeka"
        )
        s.add(nowy)
        s.flush()
        id_ = nowy.id
    assert szkice.odrzuc(id_, ANIA).ok
    assert _w_pamieci() == [] and uczenie.lekcje_do_zlecenia(G, "zmień nazwę pliku kosztów") == []


def test_instrukcje_oddzielaja_jedna_rzecz_od_zasady():
    u = uczenie.uwaga_w_rozmowie(zgoda.polecenie_poprawki(_szkic("nazwij go a.csv"), "nazwij go a.csv"))
    assert u.szkic and "niczego nie zapisuj" in uczenie.dopisek(u) and "nic nie zapisuj" in uczenie.PROMPT_LEKCJI
    # Zwykła uwaga w rozmowie dalej uczy.
    token, p = narzedzia.otworz(G, slowa=("za długie, bez wstępów",))
    assert "zapisano" in _lekcja(p, "bez wstępów", "upodobanie", kiedy="maile")
    narzedzia.zamknij(token)
