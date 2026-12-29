"""Późniejsze słowa osoby wygrywają ze starszymi: odmowa cofa zgodę, dopóki ta sama osoba nie pozwoli od nowa."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import formularze_w_toku, narzedzia, pytania, szkice, zgody
from openkamil.pozniejsza_odmowa import odmowa
from tests.test_pisanie_z_aplikacji import slack  # noqa: F401
from tests.test_samo_tak import praca

ZLECENIE = "Wyślij od razu na #marketing wpis, że lista gotowa"
CYTAT = "Wyślij od razu"
pytestmark = pytest.mark.usefixtures("slack")


def wyslij(p, cytat=CYTAT, tekst="Lista gotowa.", kanal="#marketing"):
    return narzedzia.wywolaj(p, "slack_napisz", {"kanal": kanal, "tekst": tekst, narzedzia.ZGODA: cytat})[0]


def dzialanie(rodzaj=zgody.SLACK_WPIS, odbiorcy=("C1",), tytul="Wpis na #marketing"):
    return zgody.Dzialanie("wlasciciel", rodzaj, odbiorcy, tytul=tytul)


def po_karcie(odpowiedz, co="Jaki plik?", zlecenie=ZLECENIE, znak="-", napisane=""):
    """Praca wznowiona po odpowiedzi na karcie: słowa z karty stoją nad zleceniem."""
    napisal = f"\n{pytania.NAPISAL}\n„{napisane}”\n" if napisane else ""
    zadanie = f"{pytania.NAGLOWEK}\n{znak} {co} → {odpowiedz}{napisal}{pytania.ZLECENIE}{zlecenie}"
    return replace(praca(f"{napisane or odpowiedz}\n{zlecenie}"), zadanie=zadanie)


# --- co jest odmową ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "t",
    [
        "nie wysyłaj nic", "Nic nie wysyłaj", "nie wysyłaj tego", "jednak nie wysyłaj", "stop", "Stop!", "nie rób tego",
        "poczekaj", "wstrzymaj się z tym", "anuluj", "jednak nie", "zostaw to", "nieważne", "nie publikuj tego jeszcze",
        "Nie wrzucaj na #marketing", "przygotuj plik, ale nic nie wysyłaj", "nie chcę, żebyś to wysyłał",
        "don't send anything", "Don't post it", "do not post this yet", "never mind", "cancel that", "hold on",
        "hold off on sending", "please stop", "nie wysyłaj żadnych wiadomości", "tylko przygotuj, nie wysyłaj",
    ],
)  # fmt: skip
def test_odmowa_po_zleceniu(t):
    d = dzialanie()
    assert odmowa(praca(ZLECENIE), d, CYTAT) is None
    p = praca(ZLECENIE)
    p.slowa_na_start = (ZLECENIE,)
    p.slowa = (ZLECENIE, t)  # dopisek w trakcie
    assert odmowa(p, d, CYTAT) == t
    assert odmowa(po_karcie(t), d, CYTAT) == t
    assert odmowa(praca(f"{ZLECENIE}\n\n{t}"), d, CYTAT) == t  # po restarcie: jedna wiadomość, od najstarszej
    assert odmowa(praca("zrób to teraz", t, ZLECENIE), d, CYTAT) == t  # w następnych wiadomościach


@pytest.mark.parametrize(
    "t",
    [
        "PDF", "nie Excel, PDF", "nie, PDF", "bez wykresu", "nie chcę Excela", "nie wysyłaj maila", "nie pisz po angielsku",
        "wyślij bez załącznika", "nie wysyłaj na #sales", "czemu jeszcze nie wysłałeś?", "nie wysłałeś jeszcze", "tak",
        "ok, dawaj", "nie zapomnij wysłać", "nie wysyłaj do Ani", "don't send an email", "not Excel, PDF",
        "no chart please", "why didn't you send it?", "dodaj, że nie ma parkingu", "nie używaj emotek", "do not use emoji",
        "nie musisz pytać, wyślij", "nie, wyślij to na #marketing", "nie czekaj, wysyłaj", "dopisz, że nie wysyłamy w weekendy", "add that we don't ship on Sundays",
    ],
)  # fmt: skip
def test_to_nie_jest_odmowa_tego_wpisu(t):
    p = praca(ZLECENIE)
    p.slowa_na_start = (ZLECENIE,)
    p.slowa = (ZLECENIE, t)
    assert odmowa(p, dzialanie(), CYTAT) is None
    assert odmowa(po_karcie(t), dzialanie(), CYTAT) is None


@pytest.mark.parametrize(
    ("co", "odpowiedz", "odmawia"),
    [
        ("Jaki plik?", "nie", True), ("Dodać wykres?", "nie", False), ("Dodać wykres?", "Nie", False),
        ("Wysłać to na #marketing?", "Nie", True), ("Wysłać to na #marketing?", "nie teraz", True),
        ("Wysłać to na #marketing?", "Tak", False), ("Nie wysyłać tego jeszcze?", "Tak", True),
        ("Should I post it to #marketing?", "No", True), ("Add a chart?", "no", False),
        ("Wysłać mailem do Ani?", "nie", False),
    ],
)  # fmt: skip
def test_nie_zalezy_od_pytania(co, odpowiedz, odmawia):
    for znak in "-•":  # „• ”: odpowiedź już raz użyta, odmowa zostaje odmową
        assert bool(odmowa(po_karcie(odpowiedz, co, znak=znak), dzialanie(), CYTAT)) is odmawia


def test_wlasne_kroki_bez_ryzyka_zostaja_bez_pytania():
    p = po_karcie("nie wysyłaj nic")
    d = dzialanie()
    assert odmowa(p, replace(d, skutek=zgody.BEZ_RYZYKA), CYTAT) is None
    assert odmowa(p, replace(d, skutek=zgody.Skutek(ryzyko=frozenset({zgody.R_LUDZIE}))), CYTAT)


# --- zgoda od nowa ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("t", ["dobra, jednak wyślij", "wyślij to", "ok, wrzuć na #marketing", "ok, send it now"])
def test_nowe_pozwolenie_wygrywa_z_odmowa(t):
    p = praca(ZLECENIE)
    p.slowa_na_start = (ZLECENIE,)
    p.slowa = (ZLECENIE, "nie wysyłaj nic", t)
    teraz = datetime.now(UTC)
    p.czasy = {"nie wysyłaj nic": teraz, t: teraz + timedelta(seconds=5)}
    assert odmowa(p, dzialanie(), CYTAT) is None
    p.czasy = {"nie wysyłaj nic": teraz + timedelta(seconds=9), t: teraz}
    assert odmowa(p, dzialanie(), CYTAT) == "nie wysyłaj nic"


def test_zapisana_zgoda_liczy_sie_od_slow_a_nie_od_zapisu():
    p, d = po_karcie("nie wysyłaj nic"), dzialanie()
    p.start = datetime.now(UTC)
    przed, po = p.start - timedelta(days=2), p.start + timedelta(minutes=1)
    assert odmowa(p, d, od=lambda: [("wysyłaj sam", przed)])
    assert odmowa(p, d, od=lambda: [(CYTAT, po)])  # model zapisał zgodę po odmowie, ale ze starszych słów
    assert odmowa(p, d, od=lambda: [(None, po)]) is None  # kliknięcie na karcie po odmowie


def test_dawna_odmowa_nie_rusza_nowego_zlecenia_ani_stalej_zgody():
    d, stala = dzialanie(), [("wpisy sam", datetime.now(UTC) - timedelta(days=9))]
    assert odmowa(praca(ZLECENIE, "nie wysyłaj nic"), d, CYTAT) is None
    assert odmowa(praca("Zrób raport", "nie wysyłaj nic"), d, od=lambda: stala) is None


# --- prawdziwe narzędzia ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("t", ["nie wysyłaj nic", "stop", "nie", "don't send anything"])
def test_odmowa_w_trakcie_trzyma_kazde_nastepne_wywolanie(slack, t):  # noqa: F811
    p = praca(ZLECENIE)
    p.slowa_na_start = p.slowa
    p.bramka.dopisz(t)
    narzedzia.nowe_slowa(p, p.bramka.odbierz())
    for _ in range(3):
        w = wyslij(p)
    assert slack.wpisy == [] and t in w


@pytest.mark.parametrize("t", ["nie wysyłaj nic", "stop", "nie"])
def test_po_wznowieniu_i_po_karcie_nic_nie_wychodzi(slack, t):  # noqa: F811
    p = po_karcie(t)
    assert t in wyslij(p) and t in wyslij(p) and slack.wpisy == []
    [sz] = szkice.czekajace("wlasciciel")
    assert szkice.zatwierdz(sz.id, "wlasciciel").ok and len(slack.wpisy) == 1  # klik na karcie to nowe pozwolenie


@pytest.mark.parametrize("sposob", ["wpisane", "w wątku", "w toku"])
@pytest.mark.parametrize("t", ["nie wysyłaj nic", "stop", "no, don't send it"])
def test_prawdziwa_karta_z_pytaniem(slack, sposob, t):  # noqa: F811
    """Ta sama odmowa wpisana w karcie, napisana w wątku zamiast kliknięcia i doręczona w trakcie pracy."""
    a = pytania.Ankieta("a1", (pytania.Pytanie("Jaki plik?", ("Excel", "PDF")),), "wlasciciel", "wlasciciel", 0.0)
    a.zadanie, a.w_toku = ZLECENIE, sposob == "w toku"
    if sposob == "w wątku":
        a.napisal = t
    else:
        a.odpowiedzi.append(t)
    if a.w_toku:
        p = replace(praca(ZLECENIE), zadanie=ZLECENIE)
        p.slowa_na_start = p.slowa
        z = formularze_w_toku.zmiana(a)
        z.pokazana = 0.0
        narzedzia.nowe_slowa(p, [z])
    else:
        p = replace(praca(pytania.slowa_czlowieka(a, ZLECENIE)), zadanie=pytania.polecenie_wznowienia(a))
    for _ in range(3):
        wyslij(p)
    assert slack.wpisy == [] and odmowa(p, dzialanie(), CYTAT) == t


def test_odpowiedz_na_inne_pytanie_nie_dodaje_karty(slack):  # noqa: F811
    wyslij(po_karcie("PDF"))
    assert len(slack.wpisy) == 1


def narzedzie(nazwa, zrobione, d):
    return replace(
        next(x for x in narzedzia.NARZEDZIA if x.nazwa == nazwa),
        podglad=lambda p, a: narzedzia.Podglad("Rzecz do zrobienia", "Lista gotowa."),
        wykonaj=lambda p, a: zrobione.append(a) or "zrobione",
        dzialanie=lambda p, a: d,
        parametry={},
        schemat_wejscia=None,
        skutek=None,
        bez_karty=None,
        doslownie=None,
        w_zakresie="",
        cel_zadania=None,
        razem=None,
    )


@pytest.mark.parametrize("nazwa", sorted(narzedzia.ZA_ZGODA))
@pytest.mark.parametrize(
    ("ryzyko", "zlecenie", "odmowa_"),
    [
        (None, ZLECENIE, "nie wysyłaj nic"),
        (zgody.R_LUDZIE, ZLECENIE, "stop"),
        (zgody.R_USUWANIE, "Usuń od razu folder Raporty", "jednak nie usuwaj tego folderu"),
        (zgody.R_DOSTEP, "Udostępnij od razu folder Raporty", "nie udostępniaj tego"),
    ],
)
def test_kazde_narzedzie_ze_skutkiem_slucha_odmowy(nazwa, ryzyko, zlecenie, odmowa_):
    """Każde narzędzie z kartą: odmowa na karcie zatrzymuje je po wznowieniu, a odpowiedź na pytanie nie."""
    d = zgody.Dzialanie("wlasciciel", zgody.SLACK_WPIS, ("slack:T1:C0MARKET1",), "Lista gotowa.")
    if ryzyko is not None:
        k = zgody.Skutek(ryzyko=frozenset({ryzyko}), rzecz=(("Raporty",),) if "Raporty" in zlecenie else ())
        d = zgody.Dzialanie("wlasciciel", zgody.ZMIANA, narzedzie=nazwa, skutek=k)
    zrobione = []
    n = narzedzie(nazwa, zrobione, d)
    cytat = " ".join(zlecenie.split()[:3])
    p = po_karcie(odmowa_, zlecenie=zlecenie)
    for _ in range(2):
        narzedzia._wykonaj(p, n, {narzedzia.ZGODA: cytat})
    assert zrobione == [] and p.szkice and all(szkice.szkic(i).stan == szkice.CZEKA for i in p.szkice)
    if not n.tylko_karta and not n.najpierw_karta and "Raporty" in zlecenie:
        w = narzedzia._wykonaj(po_karcie("PDF", zlecenie=zlecenie), n, {narzedzia.ZGODA: cytat})
        assert "czeka na zgodę" not in w
