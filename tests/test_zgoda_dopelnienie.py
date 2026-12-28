"""„Zawsze pytaj mnie…, szczególnie na #oferty”: kiedy nazwane miejsce zawęża prośbę, a kiedy jest tylko dopowiedzeniem.

Prośba węższa, niż osoba powiedziała, to wysyłka bez karty mimo „zawsze pytaj”, więc wątpliwość ją poszerza. W zgodzie
jest odwrotnie: wątpliwość ją zwęża."""

import pytest

from openkamil import narzedzia, zasada_pytania, zgoda_cofnij, zgoda_zasieg, zgody
from tests.test_zgoda_na_innego import (  # noqa: F401
    CZTERY,
    INNY,
    OSOBA,
    RODZAJE,
    C,
    _bez_karty,
    _gdzie,
    _zgody_na,
    bez_sieci,
    dzien,
    kamil,
    karta,
    komputer,
    napisz,
    otoczenie,
    poczta,
    powiedz,
    slowami,
    swiat,
    zespol,
)

# Miejsce jest przykładem, dodatkiem, wyjątkiem albo powodem: Kamil pyta wszędzie.
WSZEDZIE = [
    "Zawsze pytaj mnie przed każdym wpisem, szczególnie na #oferty",
    "Zawsze pytaj mnie przed wpisami, na przykład na #oferty",
    "Zawsze pytaj mnie przed każdym wpisem, także na #oferty",
    "Zawsze pytaj mnie przed każdym wpisem także na #oferty",
    "Zawsze pytaj mnie przed każdym wpisem na Slacku, w tym na #oferty",
    "Zawsze pytaj mnie, zanim cokolwiek wyślesz, zwłaszcza na #oferty",
    "Zawsze pytaj mnie zanim wyślesz cokolwiek zwłaszcza na #oferty",
    "Always ask me before every post, especially in #oferty",
    "Always ask me before every post especially in #oferty",
    "Zawsze pytaj mnie przed wpisem poza #oferty",
    "Zawsze pytaj mnie przed wpisem na każdy kanał poza #oferty",
    "Zawsze pytaj mnie przed każdym wpisem oprócz #oferty",
    "Zawsze pytaj mnie przed wpisem, chyba że to #oferty",
    "Always ask me before you post anything outside #oferty",
    "Always ask me before posting anywhere except #oferty",
    "Always ask me before posting anywhere but #oferty",
    "Always ask me before posting to channels other than #oferty",
    "Always ask me before you post, unless it's #oferty",
    "Zawsze pytaj mnie przed wysłaniem maila, nawet do ola@inna.pl",
    "Zawsze pytaj mnie przed każdym mailem, a najbardziej do ola@inna.pl",
    "Zawsze pytaj mnie przed mailem do kogoś innego niż ola@inna.pl",
    "Zawsze pytaj mnie przed mailem do wszystkich oprócz ola@inna.pl",
    "Zawsze pytaj mnie, zanim zmienisz coś poza folderem Faktury",
    "Zawsze pytaj mnie, zanim zmienisz coś w innym folderze niż Faktury",
    "Zawsze pytaj mnie przed wpisem na #oferty i wszędzie indziej",
    "Zawsze pytaj mnie przed wpisem na #oferty albo gdziekolwiek indziej",
    "Zawsze pytaj mnie przed wpisem na #oferty, ale też na inne kanały",
    "Zawsze pytaj mnie przed wpisem na #oferty, zresztą wszędzie",
    "Zawsze pytaj mnie przed wpisem (szczególnie na #oferty)",
    "Zawsze pytaj mnie przed wpisem – najważniejszy jest #oferty",
    "Zawsze pytaj mnie przed wpisem, bo ostatnio na #oferty poszło coś głupiego",
    "Zawsze pytaj mnie przed wpisem jak ten na #oferty",
    "Zawsze pytaj mnie przed każdym mailem, tak jak przy mailu do ola@inna.pl",
    "Nigdy nie wrzucaj nic na kanały, szczególnie na #oferty, bez pytania",
    "Nie wysyłaj nic poza #oferty bez pytania",
    "Never post anything, especially in #oferty, without asking me",
    "Od teraz pytaj mnie przed wpisami nie tylko na #oferty",
    "Zawsze pytaj mnie, zanim cokolwiek wyślesz. Zwłaszcza na #oferty",
    "Zawsze pytaj mnie przed wpisem na #oferty czy na innym kanale",
    "Zawsze pytaj mnie przed wysłaniem maila do klienta, nie tylko do ola@inna.pl",
    "Zawsze pytaj mnie przed zmianą w kalendarzu, szczególnie w kalendarzu Praca",
    "Zawsze pytaj mnie przed zmianą strony, głównie w Notion",
    "Always ask me before you email anyone, particularly ola@inna.pl",
    "Always ask me before you email anyone, mostly ola@inna.pl",
    "Always ask me before changing anything outside the Faktury folder",
    "Zawsze pytaj mnie przed mailami, zwłaszcza o cenach",
    "Zawsze pytaj mnie przed każdym mailem, nawet o drobiazgach",
    "Always ask me before every email, especially about prices",
    "Zawsze pytaj mnie przed wpisem na #oferty, na innych kanałach też",
    "Zawsze pytaj mnie przed wpisem na #oferty, na innych kanałach nie rób nic sam",
    "Zawsze pytaj mnie przed wpisem na #oferty, na innych kanałach nie wolno ci nic pisać",
    "Zawsze pytaj mnie przed wpisem na #oferty. Na innych kanałach też.",
    "Zawsze pytaj mnie przed wpisem na #oferty. To samo na pozostałych kanałach.",
    "Zawsze pytaj mnie przed wpisem na #oferty! Wszystkie inne kanały tak samo.",
    "Zawsze pytaj mnie przed wpisem na #oferty.\nI na reszcie kanałów.",
    "Zawsze pytaj mnie przed wpisem na #oferty. Na innych nie wrzucaj nic sam.",
    "Always ask me before you post in #oferty. Other channels too.",
    "Always ask me before you post in #oferty. Same goes for all the other channels.",
    "Always ask me before you email ola@inna.pl. And everyone else.",
    "Always ask me before you post in #oferty. That applies to every channel.",
    "Zawsze pytaj mnie przed wpisem na #oferty. Dotyczy to też innych kanałów.",
    "Zawsze pytaj mnie przed zmianą plików w folderze Faktury. W innych folderach również.",
    "Zawsze pytaj mnie przed wpisem na #oferty itd.",
    "Zawsze pytaj mnie przed wpisem na #oferty itp.",
    "Zawsze pytaj mnie przed wpisem na #oferty i tak dalej",
    "Zawsze pytaj mnie przed wpisem na #oferty i podobnych",
    "Always ask me before you post in #oferty etc.",
    "Always ask me before you post in #oferty and so on",
    "Always ask me before you post in #oferty and similar channels",
    "Always ask me before sending anything, whether in #oferty or by email",
    "Zawsze pytaj mnie, zanim cokolwiek wyślesz, czy to na #oferty, czy mailem do ola@inna.pl",
    "Zawsze pytaj mnie przed wysłaniem czegokolwiek: maila, wpisu na #oferty, wiadomości",
    "Ask me every time before you post, especially in #oferty",
    "Za każdym razem pytaj mnie przed wpisem, zwłaszcza na #oferty",
]
# Miejsce jest dopełnieniem tego, przed czym pytać: Kamil pyta tylko tam.
TYLKO_TAM = [
    ("Zawsze pytaj mnie przed wpisem na #oferty, nie na #umowy", ["#oferty"]),
    ("Od teraz pytaj mnie też przed wpisem na #oferty", ["#oferty"]),
    ("Od teraz pytaj mnie też przed wpisem na #oferty i przed każdym mailem", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty i każdym mailem", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty i #umowy", ["#oferty", "#umowy"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty, #umowy i na #kadry", ["#kadry", "#oferty", "#umowy"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty oraz przed wpisem na #umowy", ["#oferty", "#umowy"]),
    ("Zawsze pytaj mnie, zanim coś napiszesz na #oferty", ["#oferty"]),
    ("Zanim coś napiszesz na #oferty, zawsze pytaj mnie", ["#oferty"]),
    ("Pytaj mnie zawsze, gdy chcesz coś wrzucić na kanał „oferty”", ["#oferty"]),
    ('Always ask me before posting in the "oferty" channel', ["#oferty"]),
    ("Always ask me before you post anything to #oferty", ["#oferty"]),
    ("Od teraz zawsze pytaj mnie przed wysłaniem maila do ala@firma.pl", ["@ala@firma.pl"]),
    ("Zawsze pytaj mnie przed wysłaniem maila do Ani Kowalskiej", ["osoba:ani kowalskiej"]),
    ("Zawsze pytaj mnie przed zgłoszeniem na <http://localhost:8768>", ["strona:localhost:8768"]),
    ("Always ask me before submitting a request on <https://firma.example/a>", ["strona:firma.example"]),
    ("Zawsze pytaj mnie przed wpisem tylko na #oferty", ["#oferty"]),
    ("Zawsze pytaj mnie tylko przed wpisem na #oferty", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem o cenach na #social", ["#social"]),
    ("Zawsze pytaj mnie przed zmianą plików w folderze Faktury", ["folder:faktury"]),
    ("Zawsze pytaj mnie przed zmianą plików w folderze Faktury, a w folderze Oferty rób sam", ["folder:faktury"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty, ale na #umowy wrzucaj sam", ["#oferty"]),
    ("Never post in #oferty without asking me", ["#oferty"]),
    ("Cofam zgodę na wpisy na #social", ["#social"]),
    ("Zawsze pytaj mnie przed dodaniem wydarzenia do kalendarza Praca", ["kalendarz:praca"]),
    ("Nie pytaj mnie o wpisy na #umowy, ale zawsze pytaj przed wpisem na #oferty", ["#oferty"]),
    ("Wrzuć na #umowy raport i od teraz pytaj mnie przed wpisem na #oferty", ["#oferty"]),
    ("Zawsze pytaj mnie przed usunięciem plików z pulpitu", ["folder:biurko", "folder:desktop", "folder:pulpit"]),
    ("Always ask me before you email ola@inna.pl", ["@ola@inna.pl"]),
    ("Do ola@inna.pl nic nie wysyłaj bez pytania", ["@ola@inna.pl"]),
    ("Zawsze pytaj mnie przed ważnym wpisem na #oferty", ["#oferty"]),
    ("Zawsze pytaj mnie przed ostatecznym wysłaniem maila do ola@inna.pl", ["@ola@inna.pl"]),
    ("Pytaj mnie przed wpisem na #oferty, jeśli jest tam cena", ["#oferty"]),
    ("Pytaj mnie zawsze przed wpisem na #oferty, bo tam są klienci", ["#oferty"]),
    ("Zawsze pytaj mnie przed wysłaniem faktury do ola@inna.pl i do jan@inna.pl", ["@jan@inna.pl", "@ola@inna.pl"]),
    ("Pytaj mnie przed wpisem na #oferty, na innych kanałach nie musisz", ["#oferty"]),
    ("Always ask me before posting in #oferty, no need elsewhere", ["#oferty"]),
    ("Pytaj mnie zawsze, jak chcesz coś wrzucić na #oferty", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty. Na innych kanałach pisz sam.", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty. Na innych kanałach nie musisz.", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty. Na innych kanałach też nie musisz.", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty. Wrzuć też dziś raport na wszystkie kanały.", ["#oferty"]),
    ("Zawsze pytaj mnie przed wpisem na #oferty. Dzięki za wszystko.", ["#oferty"]),
    ("Always ask me before you post in #oferty. Other channels are fine.", ["#oferty"]),
    ("Ask me every time before you post in #oferty", ["#oferty"]),
    ("Zawsze pytaj mnie, zanim cokolwiek wyślesz na #oferty", ["#oferty"]),
]


@pytest.mark.parametrize("prosba", WSZEDZIE)
def test_dopowiedzenie_nie_zaweza(prosba):
    prosby = zasada_pytania.zasady(prosba)
    assert prosby and not any(x.gdzie or x.temat for x in prosby), prosby
    assert all(x.cytat == " ".join(prosba.split()) for x in prosby), "osoba widzi swoje całe słowa"


@pytest.mark.parametrize(("prosba", "gdzie"), TYLKO_TAM)
def test_dopelnienie_zaweza(prosba, gdzie):
    assert sorted({m for x in zasada_pytania.zasady(prosba) for m in x.gdzie}) == gdzie


# --- prośba opisana przez model ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cytat", "gdzie"),
    [
        ("Zawsze pytaj mnie przed wpisem na #oferty", ("#oferty",)),
        ("Zawsze pytaj mnie przed każdym wpisem, szczególnie na #oferty", ()),
        ("Zawsze pytaj mnie przed wpisem poza #oferty", ()),
        ("Frag mich immer vor jedem Beitrag, besonders in #oferty", ()),
        ("Frag mich immer vor einem Beitrag, außer in #oferty", ()),
    ],
)
def test_prosba_od_modelu_ma_to_samo_miejsce(cytat, gdzie):
    x = zgoda_cofnij._zasada({"cytat": cytat, "pytaj_przed": ["wysyłanie"]}, cytat)
    assert x is not None and x.gdzie == gdzie


# --- i to, co z tego wynika przy pracy --------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("prosba", "zostaja"),
    [
        (f"Zawsze pytaj mnie przed każdym wpisem, szczególnie na <#{INNY}>", [False, False, True, True]),
        (f"Zawsze pytaj mnie przed wpisem poza <#{INNY}>", [False, False, True, True]),
        (f"Cofam zgodę na wpisy, zwłaszcza na <#{INNY}>", [False, False, True, True]),
        (f"Cofam zgodę na wpisy poza <#{INNY}>", [False, False, True, True]),
        (f"Always ask me before posting anywhere except <#{INNY}>", [False, False, True, True]),
        (f"Zawsze pytaj mnie, zanim cokolwiek wyślesz, zwłaszcza na <#{INNY}>", [False] * 4),
        ("Zawsze pytaj mnie przed wysłaniem maila, nawet do ola@inna.pl", [True, True, False, True]),
        ("Zawsze pytaj mnie przed mailem do wszystkich oprócz ola@inna.pl", [True, True, False, True]),
    ],
)
def test_prosba_szeroka_pyta_przed_kazda_taka_rzecza(prosba, zostaja, monkeypatch):
    _zgody_na(*CZTERY)
    napisz(prosba)
    assert _bez_karty(monkeypatch, *CZTERY) == zostaja


@pytest.mark.parametrize(
    "prosba",
    [
        "Zawsze pytaj mnie, zanim zmienisz pliki na Macu",
        "Zawsze pytaj mnie przed zmianą plików",
        "Zawsze pytaj mnie, zanim zmienisz coś poza folderem Faktury",
        "Zawsze pytaj mnie, zanim ruszysz dokumenty na dysku",
        "Za każdym razem pytaj mnie, zanim zmienisz plik",
        "Always ask me before you change files",
        "Always ask me before you change files on my Mac",
        "Always ask me before you change any files on the Mac",
        "Always ask me before changing files",
        "Always ask me before you edit my files",
        "Always ask me before you touch my documents",
        "Always ask me before you change files, including the Faktury folder",
        "Always ask me before you change files, especially in the Faktury folder",
        "Ask me every time before you change a file",
        "Check with me each time before you move files",
    ],
)
def test_prosba_o_pliki_dotyczy_kazdego_folderu(prosba, monkeypatch):
    cztery = (("kanał", 0), ("mail", 0), ("plik", 0), ("plik", 1))
    _zgody_na(*cztery)
    napisz(prosba)
    reszta = "poza folderem" not in prosba  # „coś poza folderem Faktury”: „coś” to nie tylko pliki
    assert _bez_karty(monkeypatch, *cztery) == [reszta, reszta, False, False]


@pytest.mark.parametrize(
    ("narzedzie", "po_polsku", "po_angielsku"),
    [
        ("dysk_zmien", "zmianą plików", "you change files"),
        ("obsidian_zapisz", "zapisaniem notatki", "you save a note"),
        ("wiedza_zmien", "zmianą bazy wiedzy", "you change the knowledge base"),
        ("mac_kalendarz_zmien", "zmianą w kalendarzu", "you change my calendar"),
        ("poczta_porzadkuj", "porządkowaniem poczty", "you tidy up my inbox"),
    ],
)
def test_ta_sama_prosba_po_angielsku_trafia_w_to_samo(narzedzie, po_polsku, po_angielsku):
    """Narzędzie nazywa swoją czynność po polsku, a osoba może poprosić w swoim języku."""
    d = zgody.Dzialanie(OSOBA, zasada_pytania.INNE, tresc="", narzedzie=narzedzie, tytul="")
    for slowa in (f"Zawsze pytaj mnie przed {po_polsku}", f"Always ask me before {po_angielsku}"):
        napisz(slowa)
        jej = zasada_pytania.lista(OSOBA)
        assert jej, slowa
        assert zasada_pytania.kazano_pytac(d) is not None, slowa
        zasada_pytania.cofnij(OSOBA, [z.id for z in jej])


# --- druga zgoda na inne miejsce --------------------------------------------------------------------------------------
@pytest.mark.parametrize("rodzaj", ["plik", "aplikacja", "strona"])
@pytest.mark.parametrize("kolejnosc", [(0, 1), (1, 0)])
@pytest.mark.parametrize("watki", [("1800.1", "1800.1"), ("1800.1", "1801.1")])
def test_druga_zgoda_na_inne_miejsce_tez_sie_zapisuje(rodzaj, kolejnosc, watki, monkeypatch):
    for u, watek in zip(kolejnosc, watki, strict=True):
        powiedz(rodzaj, u, False, watek)
    assert _bez_karty(monkeypatch, (rodzaj, 0), (rodzaj, 1)) == [True, True]
    assert {z.cytat for z in zgody.lista(OSOBA)} == {slowami(rodzaj, u, False) for u in (0, 1)}


def _zgoda(rodzaj: str, slowa: str, **a) -> str:
    pola = {"cytat": slowa, "dzialania": [RODZAJE[rodzaj][0]], "na_stale": True, "zastepuje": [], **a}
    if rodzaj in ("plik", "aplikacja"):
        zgoda = slowa.partition(",")[0]
        nazwane = (
            [c for c, *_ in RODZAJE[rodzaj][2] if c.casefold() in zgoda.casefold()] if " poza " not in zgoda else []
        )
        nazwane = [] if "oprócz" in zgoda else nazwane
        pola["gdzie"] = [_gdzie(c) for c in nazwane] or [{"nazwa": "wszędzie"}]
    wynik, blad = narzedzia.wywolaj(napisz(slowa), "zadanie_zgoda", pola)
    assert not blad, wynik
    return wynik


def test_ta_sama_zgoda_drugi_raz_nic_nie_zmienia():
    _zgoda("plik", slowami("plik", 0, False))
    assert "już jest" in _zgoda("plik", slowami("plik", 0, False))
    assert len(zgody.lista(OSOBA)) == 1


@pytest.mark.parametrize(
    ("rodzaj", "slowa", "miejsce"),
    [
        ("plik", "Nie pytaj mnie o zmiany w folderze Oferty", "Oferty"),
        ("aplikacja", "Nie pytaj mnie o zmiany w Notion", "tylko tutaj: notion"),
        ("aplikacja", "Nie pytaj mnie o zmiany w Notion i Confluence", "tylko tutaj: notion, confluence"),
    ],
)
def test_kamil_mowi_gdzie_dziala_zgoda(rodzaj, slowa, miejsce):
    assert miejsce in _zgoda(rodzaj, slowa)


@pytest.mark.parametrize(
    ("rodzaj", "slowa", "bez_karty"),
    [
        ("plik", "Nie pytaj mnie o zmiany w plikach poza folderem Faktury", [True, False]),
        ("plik", "Nie pytaj mnie o zmiany w plikach, chyba że w folderze Faktury", [True, False]),
        ("plik", "Nie pytaj mnie o zmiany w folderze Oferty, ale w folderze Faktury pytaj", [True, False]),
        # zwykła zmiana zleconego pliku i tak nie pyta, a „szczególnie” nie jest prośbą o pytanie
        ("plik", "Nie pytaj mnie o zmiany w plikach, szczególnie w folderze Faktury", [True, True]),
        ("aplikacja", "Nie pytaj mnie o zmiany w aplikacjach oprócz Confluence", [True, False]),
        ("aplikacja", "Nie pytaj mnie o zmiany w aplikacjach, ale w Confluence pytaj", [True, False]),
        ("aplikacja", "Don't ask me about changes in apps, but ask in Confluence", [True, False]),
        ("kanał", f"Nie pytaj mnie o wpisy, tylko na <#{INNY}> pytaj", [True, False]),
        ("mail", "Nie pytaj mnie o maile, ale do ola@inna.pl pytaj", [True, False]),
        ("kanał", f"Nie pytaj mnie o wpisy poza <#{INNY}>", [True, False]),
        ("mail", "Nie pytaj mnie o maile, chyba że do ola@inna.pl", [True, False]),
    ],
)
def test_wyjatek_od_zgody_nigdy_nie_staje_sie_zgoda(rodzaj, slowa, bez_karty, monkeypatch):
    wynik = _zgoda(rodzaj, slowa, **({"grupa": "wszyscy"} if rodzaj in ("kanał", "mail") else {}))
    assert "tylko: folder Faktury" not in wynik or bez_karty[1]
    assert _bez_karty(monkeypatch, (rodzaj, 0), (rodzaj, 1)) == bez_karty


def test_wylaczone_miejsce_ktorego_nie_widac_liczy_sie_jak_wylaczone():
    slowa = "Nie pytaj mnie o wydarzenia poza kalendarzem Prywatny"
    assert zgoda_zasieg.poza_zgoda(slowa, {"tytul": "Dentysta", "kalendarz": "Prywatny"})
    assert zgoda_zasieg.poza_zgoda(slowa, {"tytul": "Dentysta"}), "kalendarza nie widać, więc karta"
    assert not zgoda_zasieg.poza_zgoda(slowa, {"tytul": "Narada", "kalendarz": "Praca"})
