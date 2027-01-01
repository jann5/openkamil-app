"""Zlecenie z niespełnionym warunkiem nie jest zgodą na groźny skutek: „wyślij listę, ale najpierw pokaż mi szkic”."""

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import narzedzia, szkice, warunek, zgody
from openkamil.pozniejsza_odmowa import Warunek, odmowa, powod
from tests.test_pisanie_z_aplikacji import slack  # noqa: F401
from tests.test_pozniejsza_odmowa import narzedzie, wyslij
from tests.test_samo_tak import praca

pytestmark = pytest.mark.usefixtures("slack")


def skutek(ryzyko: str, *rzecz: str, nazwa: str = "przegladarka_zatwierdz_klik") -> zgody.Dzialanie:
    k = zgody.Skutek(ryzyko=frozenset({ryzyko}), rzecz=tuple((x,) for x in rzecz))
    return zgody.Dzialanie("wlasciciel", zgody.ZMIANA, narzedzie=nazwa, skutek=k)


def wysylka(rodzaj: str, do: str, tytul: str) -> zgody.Dzialanie:
    return zgody.Dzialanie("wlasciciel", rodzaj, (do,), tytul=tytul)


SKUTKI = {
    "slack": (wysylka(zgody.SLACK_WPIS, "C1", "Wpis na #marketing"), "wyślij listę na #marketing", "post the list on #marketing"),
    "teams": (wysylka(zgody.TEAMS_WPIS, "K1", "Wpis w Teams"), "opublikuj listę w Teams", "publish the list in Teams"),
    "mail": (wysylka(zgody.MAIL, "jan@firma.pl", "Mail do jan@firma.pl"), "wyślij maila do jan@firma.pl", "send an email to jan@firma.pl"),
    "formularz": (skutek(zgody.R_LUDZIE, "zgłoszenie"), "wyślij zgłoszenie", "submit the zgłoszenie form"),
    "kasowanie": (skutek(zgody.R_USUWANIE, "Raporty"), "usuń folder Raporty", "delete the Raporty folder"),
    "udostępnianie": (skutek(zgody.R_DOSTEP, "Raporty"), "udostępnij folder Raporty", "share the Raporty folder"),
}  # fmt: skip
CZEKA_PL = [
    ", ale zapytaj mnie przed tym", ", ale najpierw pokaż mi szkic", ", gdy Ania potwierdzi", ", jak dam znać",
    ", poczekaj na moje ok", ", ale dopiero po mojej akceptacji", ", ale najpierw uzgodnij to z Anią",
    ", jeśli szef się zgodzi", ". Poczekaj na Anię", ", ale chcę to najpierw zobaczyć", ", ale najpierw zapytaj mnie",
]  # fmt: skip
CZEKA_EN = [
    ", but ask me first", ", but show me the draft first", " once Anna confirms", ", but wait for my ok",
    " after I approve it", ", but check with me first", " if Anna agrees", ", but let me see it first",
    " when I say so", " only after Anna signs off", ". Wait for Anna",
]  # fmt: skip
IDZIE_PL = [
    "", ", gdy skończysz", " jutro o 9", ", jeśli suma > 1000, dopisz uwagę", " i daj mi znać, jak będzie po wszystkim",
    " i pokaż mi potem wynik", " i dopisz, że Ania potwierdziła termin", " po zakończeniu raportu", ", nie musisz mnie pytać",
    " i zapytaj Anię, kiedy wraca", ", jak tylko plik się pobierze", ", bez czekania na moje ok",
]  # fmt: skip
IDZIE_EN = [
    "", " when you're done", " tomorrow at 9", ", if the total is over 1000 add a note", " and let me know when it's done",
    " and show me the result afterwards", " and add that Anna confirmed the date", " after the report is ready",
    ", no need to ask me", " and ask Anna when she is back", " once the file is downloaded", ", don't wait for my ok",
]  # fmt: skip


def _pary(pl, en):
    for k, (_, zl_pl, zl_en) in SKUTKI.items():
        yield from ((k, zl_pl, x) for x in pl)
        yield from ((k, zl_en, x) for x in en)


@pytest.mark.parametrize(("co", "zlecenie", "warunek_"), list(_pary(CZEKA_PL, CZEKA_EN)))
def test_warunek_wstrzymuje_kazdy_skutek(co, zlecenie, warunek_):
    d, zdanie = SKUTKI[co][0], zlecenie + warunek_
    for cytat in (zlecenie, zdanie):  # model podaje samo zlecenie albo całe zdanie
        assert isinstance(odmowa(praca(zdanie), d, cytat), Warunek)


@pytest.mark.parametrize(("co", "zlecenie", "reszta"), list(_pary(IDZIE_PL, IDZIE_EN)))
def test_pora_tresc_i_praca_kamila_nie_wstrzymuja(co, zlecenie, reszta):
    assert odmowa(praca(zlecenie + reszta), SKUTKI[co][0], zlecenie) is None


@pytest.mark.parametrize("co", SKUTKI)
@pytest.mark.parametrize("warunek_", [", ale najpierw pokaż mi szkic", ", gdy Ania potwierdzi", ", jak dam znać"])
@pytest.mark.parametrize("t", ["ok, {}", "tak, {}", "{}", "dobra, Ania potwierdziła, {}"])
def test_po_pozwoleniu_nie_ma_drugiej_karty(co, warunek_, t):
    d, zlecenie, _ = SKUTKI[co]
    zgoda = t.format(zlecenie.split()[0])
    assert odmowa(praca(zgoda, zlecenie + warunek_), d, zgoda) is None  # następna wiadomość
    p = praca(zlecenie + warunek_)
    p.slowa_na_start = p.slowa
    p.slowa = (*p.slowa, zgoda)  # dopisane w trakcie
    p.czasy = {zgoda: datetime.now(UTC) + timedelta(seconds=1)}
    assert odmowa(p, d, zgoda) is None


@pytest.mark.parametrize(
    "t",
    [
        "nie, poczekaj na Anię", "No, wait for Anna", "nie, POCZEKAJ z tym do jutra", "jeszcze nie, liczby są złe",
        "not yet, the numbers are wrong", "stop, poczekaj na moje ok", "ok, ale najpierw pokaż mi szkic",
    ],
)  # fmt: skip
def test_warunek_dopisany_potem_wstrzymuje_wczesniejsze_zlecenie(t):
    d, zlecenie, _ = SKUTKI["slack"]
    p = praca(zlecenie)
    p.slowa_na_start = p.slowa
    p.slowa = (zlecenie, t)
    assert odmowa(p, d, zlecenie)
    assert odmowa(praca(t, zlecenie), d, zlecenie)


@pytest.mark.parametrize(
    ("zdanie", "wpis", "mail"),
    [
        ("Wyślij maila do jan@firma.pl, a wpis na #marketing dopiero, jak potwierdzę", True, False),
        ("Wrzuć listę na #marketing, a maila do jan@firma.pl wyślij, gdy Ania potwierdzi", False, True),
        ("Post the list on #marketing, and ask me before sending the email to jan@firma.pl", False, True),
    ],
)
def test_warunek_trzyma_tylko_to_czego_dotyczy(zdanie, wpis, mail):
    for co, czeka in (("slack", wpis), ("mail", mail)):
        assert bool(odmowa(praca(zdanie), SKUTKI[co][0], zdanie)) is czeka


def test_kroki_bez_ryzyka_i_zwykla_praca_ida_dalej():
    d = zgody.Dzialanie("wlasciciel", zgody.ZMIANA, narzedzie="plik_zapisz", skutek=zgody.BEZ_RYZYKA)
    assert odmowa(praca("zrób listę i wyślij ją na #marketing, ale najpierw pokaż mi szkic"), d, "zrób listę") is None


def test_stala_zgoda_z_wyjatkiem_zostaje_zgoda():
    zdanie = "Wysyłaj maile na jan@firma.pl bez pytania. Oferty chcę najpierw zobaczyć."
    assert odmowa(praca(zdanie), SKUTKI["mail"][0], "Wysyłaj maile na jan@firma.pl bez pytania") is None


def test_osoba_widzi_na_co_czekamy():
    d, zlecenie, _ = SKUTKI["slack"]
    slowa = odmowa(praca(f"{zlecenie}, gdy Ania potwierdzi"), d, zlecenie)
    assert str(powod(slowa)) == "czekam, bo piszesz: „gdy Ania potwierdzi”"


# --- prawdziwe narzędzia ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("nazwa", sorted(narzedzia.ZA_ZGODA))
@pytest.mark.parametrize("warunek_", [", ale najpierw pokaż mi szkic", ", gdy Ania potwierdzi", " once Anna confirms"])
@pytest.mark.parametrize(
    ("ryzyko", "zlecenie"),
    [(None, "Wyślij od razu listę na #marketing"), (zgody.R_LUDZIE, "Wyślij od razu listę na #marketing"),
     (zgody.R_USUWANIE, "Usuń od razu folder Raporty"), (zgody.R_DOSTEP, "Udostępnij od razu folder Raporty")],
)  # fmt: skip
def test_kazde_narzedzie_ze_skutkiem_czeka_na_warunek(nazwa, ryzyko, zlecenie, warunek_):
    d = zgody.Dzialanie("wlasciciel", zgody.SLACK_WPIS, ("slack:T1:C0MARKET1",), "Lista gotowa.")
    if ryzyko is not None:
        d = skutek(ryzyko, *(["Raporty"] if "Raporty" in zlecenie else []), nazwa=nazwa)
    zrobione: list = []
    n, p = narzedzie(nazwa, zrobione, d), praca(zlecenie + warunek_)
    for cytat in (zlecenie, zlecenie + warunek_):
        narzedzia._wykonaj(p, n, {narzedzia.ZGODA: cytat})
    assert zrobione == [] and p.szkice and all(szkice.szkic(i).stan == szkice.CZEKA for i in p.szkice)
    if not n.tylko_karta and not n.najpierw_karta and "Raporty" in zlecenie:
        assert "czeka na zgodę" not in narzedzia._wykonaj(praca(zlecenie), n, {narzedzia.ZGODA: zlecenie})


def _po_szkicu(slack, odpowiedz, kamil=None, tekst="Lista gotowa."):  # noqa: F811
    zlecenie = "Wyślij listę na #marketing, ale najpierw pokaż mi szkic"
    w = wyslij(praca(zlecenie, zlecenie="z1"), "Wyślij listę na #marketing")
    assert slack.wpisy == [] and "najpierw pokaż mi szkic" in w
    wyslij(praca(odpowiedz, zlecenie, pytanie=kamil, zlecenie="z2"), odpowiedz, tekst=tekst)


@pytest.mark.parametrize("kamil", [None, "Szkic jest na karcie, czekam na Twoje ok.", "Szkic gotowy. Wysłać?"])
@pytest.mark.parametrize(
    "odpowiedz", ["ok", "ok, wyślij", "Tak, wyślij to", "dobra, możesz wysłać", "ok, send it", "Yes, post it now"]
)
def test_wpis_czeka_a_po_ok_wychodzi_bez_drugiej_karty(slack, odpowiedz, kamil):  # noqa: F811
    _po_szkicu(slack, odpowiedz, kamil)
    assert len(slack.wpisy) == 1 and szkice.czekajace("wlasciciel") == []


@pytest.mark.parametrize(
    "odpowiedz",
    [
        "ok, wyślij jutro",
        "ok, wyślij, jak Ania potwierdzi",
        "ok, wyślij?",
        "nie wysyłaj",
        "ok, wyślij to Ani",
        "wyślę sam",
    ],
)
def test_inna_odpowiedz_na_szkic_niczego_nie_wysyla(slack, odpowiedz):  # noqa: F811
    _po_szkicu(slack, odpowiedz)
    assert slack.wpisy == []


@pytest.mark.parametrize(
    "odpowiedz",
    [
        "ok, wyślę", "ok, sama wyślę", "ok, już wysłałam", "ok, wysłane", "ok, mam to wysłać sama", "ok, wysyłam sam",
        "ok, wyślemy", "ok, sent", "ok, I'll send it", "yes, I can send it", "ok, I sent it", "ok, posted",
    ],
)  # fmt: skip
def test_osoba_wysyla_sama_wiec_kamil_nie(slack, odpowiedz):  # noqa: F811
    _po_szkicu(slack, odpowiedz)
    assert slack.wpisy == []


@pytest.mark.parametrize("zlecenie", ["wyślij listę na #marketing", "ok, wyślij listę na #marketing"])
@pytest.mark.parametrize("prosba", ["W tej rozmowie zawsze najpierw pokazuj mi szkic", "Always show me a draft first"])
def test_nowe_zlecenie_nie_odwoluje_stalej_prosby_o_szkic(slack, prosba, zlecenie):  # noqa: F811
    a = {"kanal": "#marketing", "tekst": "Lista gotowa.", narzedzia.POKAZ: prosba}
    narzedzia.wywolaj(praca(zlecenie, prosba, zlecenie="z1"), "slack_napisz", {**a, narzedzia.ZGODA: zlecenie})
    assert slack.wpisy == [] and len(szkice.czekajace("wlasciciel")) == 1
    ok = praca("ok, wyślij", zlecenie, prosba, zlecenie="z2")
    narzedzia.wywolaj(ok, "slack_napisz", {**a, narzedzia.ZGODA: "ok, wyślij"})
    assert len(slack.wpisy) == 1 and szkice.czekajace("wlasciciel") == []


def test_ok_nie_zatwierdza_zmienionej_tresci(slack):  # noqa: F811
    _po_szkicu(slack, "ok, wyślij", tekst="Zupełnie inna treść.")
    assert slack.wpisy == []


def test_ok_po_innym_pytaniu_nie_zatwierdza_szkicu(slack):  # noqa: F811
    _po_szkicu(slack, "ok, wyślij", "Zrobić jeszcze wersję po angielsku?")
    assert slack.wpisy == []


def test_cudze_potwierdzenie_nie_jest_zgoda(slack):  # noqa: F811
    zlecenie = "Wyślij listę na #marketing, gdy Ania potwierdzi"
    p = praca(zlecenie)
    p.obca_tresc = True
    for cytat in ("Wyślij listę na #marketing", "potwierdzam", "Ania: potwierdzam, wyślij"):
        wyslij(p, cytat)
    assert slack.wpisy == []


def test_klik_na_karcie_wykonuje_raz(slack):  # noqa: F811
    wyslij(praca("Wyślij listę na #marketing, gdy Ania potwierdzi"), "Wyślij listę na #marketing")
    [sz] = szkice.czekajace("wlasciciel")
    assert szkice.zatwierdz(sz.id, "wlasciciel").ok and len(slack.wpisy) == 1


def test_warunek_z_pola_modelu_tylko_doklada_karte(slack):  # noqa: F811
    zdanie = "Wyślij listę na #marketing, ale to delikatna sprawa, więc chcę mieć ostatnie słowo"
    a = {"kanal": "#marketing", "tekst": "Lista gotowa.", narzedzia.ZGODA: "Wyślij listę na #marketing"}
    narzedzia.wywolaj(praca(zdanie), "slack_napisz", {**a, narzedzia.POKAZ: "chcę mieć ostatnie słowo"})
    assert slack.wpisy == []
    zdanie = "Wyślij listę na #marketing, ale najpierw pokaż mi szkic"
    narzedzia.wywolaj(praca(zdanie), "slack_napisz", {**a, narzedzia.POKAZ: "nie"})  # pole karty nie zdejmuje
    assert slack.wpisy == []


def test_czytaj_podaje_slowa_osoby():
    assert [w.cytat for w in warunek.czytaj("wyślij to, gdy Ania potwierdzi")] == ["gdy Ania potwierdzi"]
    assert [w.cytat for w in warunek.czytaj("wyślij to, ale najpierw pokaż mi szkic")] == ["najpierw pokaż mi szkic"]
    assert warunek.czytaj("") == warunek.czytaj(None) == []


@pytest.mark.parametrize(
    "t",
    [
        "wyślij, ale daj mi rzucić okiem", "wyślij, ale wstrzymaj się do mojego znaku", "wyślij, jak dostaniesz ode mnie ok",
        "wyślij, o ile Ania nie ma nic przeciwko", "usuń folder, jeśli nikt nie zgłosi uwag", "nie publikuj, dopóki nie zobaczę",
        "nie wysyłaj, chyba że potwierdzę", "wyślij na #marketing, że lista gotowa gdy Ania potwierdzi",
        "send it unless Anna objects", "send it once you have my approval", "don't send it unless I say so",
        "ask Anna if she approves it and then send it", "send it once I've had a look", "post it, subject to my approval", "wyślij, ale wpierw pokaż",
        "Ale zanim wyślesz, pokaż mi.", "wyślij listę, ale przed wysyłką mi pokaż", "wyślij listę po konsultacji z Anią",
        "usuń to po uzgodnieniu ze mną", "Draft first, please.", "wyślij, ale najpierw szkic", "send it with my approval",
        "wyślij za moją zgodą", "before you send it, show me", "post it after checking with Anna",
    ],
)  # fmt: skip
def test_czyjas_decyzja_to_warunek(t):
    assert warunek.czytaj(t)


@pytest.mark.parametrize(
    "t",
    [
        "napisz do Ani, że po akceptacji szefa ruszamy", "napisz klientowi, że oddzwonię, gdy wrócę",
        "wyślij paczkę, gdy dostaniesz potwierdzenie przelewu", "wyślij Ani info, że klient nie ma nic przeciwko",
        "wyślij ofertę do klienta i poproś, żeby potwierdził odbiór", "usuń stare pliki, ale najpierw zrób kopię",
        "zapytaj Anię na Slacku, czy zatwierdza budżet", "usuń wszystko, chyba że plik jest nowszy niż tydzień",
        "ask Anna on Slack if she approves the budget", "post on #marketing that we're waiting for approval",
        "delete the old files, but back them up first", "send the summary when you have all the numbers",
        "send the first draft to Anna", "post the draft first thing tomorrow", "zanim wyjdę, pokaż mi raport", "before going out, show me the report",
        "wyślij Ani notatkę po rozmowie z Janem", "napisz Ani, że po rozmowie z Janem ruszamy",
        "wyślij formularz ze zgodą na zdjęcia", "send the form with parental consent", "przed wysłaniem sprawdź sumy",
        "remind the team to get approval before posting", "send the invoice once it's ready",
    ],
)  # fmt: skip
def test_tresc_i_zdarzenia_to_nie_warunek(t):
    assert warunek.czytaj(t) == []


def test_prosby_spoza_rozmowy_nie_odwoluje_samo_zlecenie():
    from openkamil.pozniejsza_odmowa import pozwolila_po

    d, zlecenie, _ = SKUTKI["slack"]
    assert not pozwolila_po(praca(zlecenie), d, "true", zlecenie)
    assert not pozwolila_po(praca(zlecenie), d, "zawsze pokazuj mi szkic", zlecenie)
    assert pozwolila_po(
        praca("ok, wyślij", f"{zlecenie}, ale najpierw pokaż mi szkic"), d, "pokaż mi szkic", "ok, wyślij"
    )
