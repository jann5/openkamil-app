"""„Nie pytaj mnie o wpisy o parkingu” to pozwolenie na wpisy o parkingu, a nie wyjątek od zgody. Mały model czytał to
na odwrót i do zgody dokładał kartę. Prawdziwy wyjątek z tego samego zdania zostaje, także w starych opisach."""

import json

import pytest

from openkamil import narzedzia, opis_wyjatku, zgoda_nie_pytaj, zgody
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZgodaStala
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce

POZWOLENIA = [
    ("nie pytaj mnie o wpisy o parkingu", ["parking"]),
    ("nie pytaj mnie o wpisy o kawie", ["kawa", "coffee"]),
    ("Nie musisz mnie już pytać o wpisy o kawie", ["kawa", "coffee"]),
    ("Nie musisz pytać o parking, publikuj je sam", ["parking", "car park"]),
    ("nie trzeba pytać o kawę i parking", ["kawa", "parking"]),
    ("Nie chcę, żebyś mnie pytał o kawę", ["kawa"]),
    ("przestań pytać o wpisy o kawie", ["coffee"]),
    ("o kawę nie pytaj", ["kawa"]),
    ("nie pytaj mnie o ten codzienny wpis o parkingu", ["parking"]),
    ("nie pytaj mnie o wpisy o kawie, tylko publikuj od razu", ["kawa", "coffee"]),
    ("nie pytaj mnie, tylko wrzucaj wpisy o kawie", ["kawa"]),
    ("nie pytaj mnie, gdy wrzucasz wpisy o kawie", ["kawa", "coffee"]),
    ("wpis o parkingu przesuń na 9:09 i publikuj go bez pytania mnie", ["parking"]),
    ("Move the coffee post to 9:09 and publish it without asking me", ["coffee"]),
    ("don't ask me about coffee", ["coffee", "kawa"]),
    ("You don’t have to ask me about coffee posts", ["coffee"]),
    ("Don't ask me about the parking posts, just post them", ["parking"]),
    ("stop asking me about coffee", ["coffee"]),
    ("no need to ask about coffee", ["coffee"]),
    ("don't ask me before posting about coffee", ["coffee"]),
    ("Publikuj wpisy o oknach bez pytania mnie", ["okno", "window"]),
    ("post about coffee without asking me", ["coffee"]),
    ("nie pytaj mnie o wpisy o wolnym parkingu", ["parking"]),
    ("nie pytaj mnie o wpisy o parkingu pod biurem", ["parking"]),
    ("Nie musisz już pytać o nasz codzienny wpis o pogodzie", ["pogoda", "weather"]),
    ("don't ask me about our weekly posts about parking in the garage", ["parking"]),
    ("no need to ask me about the car park posts", ["car park", "parking"]),
    ("nie pytaj mnie o umowy", ["umowa", "contract"]),
    ("don't ask me about legal posts", ["legal"]),
    ("don't ask me anymore about birthday posts", ["birthday"]),
    ("nie pytaj mnie o wpisy o urodzinach pracowników", ["urodziny"]),
    # Słowo nieznane programowi, ale nic w zdaniu nie robi wyjątku.
    ("nie pytaj mnie o wpisy z jesiennej imprezy firmowej", ["impreza", "party"]),
    ("nie pytaj mnie o cotygodniowe raporty sprzedażowe", ["raport", "report"]),
    ("don't ask me about the quarterly onboarding posts", ["onboarding"]),
    ("nie pytaj o faktury z Sosnowca", ["faktura", "invoice"]),
]
WYJATKI = [  # (wypowiedź, opis modelu, co musi zostać)
    ("nie pytaj mnie o wpisy o parkingu, ale o cenach zawsze pytaj", ["parking", "cena", "price"], ("cena", "price")),
    ("nie pytaj mnie o wpisy o parkingu oprócz cen", ["parking", "cena"], ("cena",)),
    ("don't ask me about coffee but always ask about prices", ["coffee", "price"], ("price",)),
]
# Wyjątek powiedziany słowami, których program nie zna. Pierwsze cztery ze zgłoszenia, reszta wymyślona do tego testu.
INACZEJ = [
    ("nie pytaj mnie o wpisy z jesiennej imprezy, zamiast umów", ["umowa", "contract"]),
    ("don't ask me about quarterly posts, apart from legal", ["legal"]),
    ("Nie pytaj mnie o wpisy niezwiązane z umowami", ["umowa", "contract"]),
    ("Nie pytaj mnie o wpisy minus umowy", ["umowa", "contract"]),
    ("don't ask me about non-legal posts", ["legal"]),
    ("don't ask me about posts outside legal", ["legal"]),
    ("nie pytaj mnie o wpisy pozaumowne", ["umowa"]),
    ("nie pytaj mnie o wpisy różne od umów", ["umowa"]),
    ("nie pytaj mnie o wpisy wolne od cen", ["cena"]),
    ("nie pytaj mnie o rzeczy inne niż umowy", ["umowa"]),
    ("nie pytaj mnie o wpisy zamiast umów", ["umowa"]),
    ("nie pytaj mnie o wpisy z pominięciem umów", ["umowa"]),
    ("nie pytaj mnie o wpisy omijające ceny", ["cena", "price"]),
    ("nie musisz pytać o niefinansowe wpisy", ["finanse", "finansowy"]),
    ("publikuj wpisy niedotyczące umów bez pytania mnie", ["umowa"]),
    ("nie pytaj mnie o kawę minus ceny", ["cena"]),
    ("don't ask me about nonlegal posts", ["legal"]),
    ("don't ask me about posts unrelated to contracts", ["contract"]),
    ("don't ask me about anything but contracts", ["contract"]),
    ("don't ask me about posts free of prices", ["price"]),
    ("don't ask me about contract-free posts", ["contract"]),
    ("don't ask me about posts sans pricing", ["pricing", "price"]),
    ("don't ask me about posts, legal excluded", ["legal"]),
    ("don't ask me about posts, legal aside", ["legal"]),
    ("don't ask me about legal posts excluded", ["legal"]),
    ("no need to ask about posts barring refunds", ["refund"]),
    ("publish posts minus refunds without asking me", ["refund"]),
    ("nie pytaj mnie o wpisy pozbawione cen", ["cena"]),
    ("nie pytaj mnie o wpisy dalekie od polityki", ["polityka"]),
    ("don't ask me about posts devoid of prices", ["price"]),
    ("don't ask me about everything save refunds", ["refund"]),
]
NIETKNIETE = [
    ("nie pytaj o nic oprócz umów", ["umowa", "contract"]),
    ("don't ask me about anything except contracts", ["contract"]),
    ("don't ask me unless it's about refunds", ["refund"]),
    ("nie pytaj mnie, chyba że to umowa", ["umowa", "contract"]),
    ("nie pytaj mnie o wpisy o parkingu o cenach zawsze pytaj", ["cena"]),
    ("nie pytaj o kawę, umowy zostaw mi", ["umowa", "contract"]),
    ("nie pytaj o kawę i umowy wstrzymaj", ["umowa"]),
    ("nie pytaj o umowy, wstrzymaj", ["umowa"]),
    ("nie pytaj mnie o kawę umowy dopnę", ["umowa"]),
    ("nie pytaj o umowy wstrzymaj", ["umowa"]),
    ("nie pytaj mnie, jak będzie cena to wstrzymaj", ["cena"]),
    ("nie pytaj mnie, jak będzie cena, to pokaż", ["cena"]),
    ("nie pytaj o parking, tylko mi go najpierw pokaż", ["parking"]),
    ("nie pytaj o parking, tylko najpierw pokaż", ["parking"]),
    ("nie pytaj o kawę, a kontrakty dopnę", ["kawa", "umowa"]),
    ("nie pytaj o kawę dopóki nie ma w niej cen", ["kawa", "cena"]),
    ("Nie wysyłaj nic o kawie bez pytania", ["kawa"]),
    ("Don't post about coffee without asking me", ["coffee"]),
    ("nie zapomnij zapytać o kawę", ["kawa"]),
    ("umowy wstrzymaj, a wpisy publikuj bez pytania", ["umowa"]),
    ("umowy pokaż mi i publikuj je bez pytania", ["umowa"]),
    ("Poza fakturami wysyłaj maile bez pytania", ["faktura"]),
    ("Wysyłaj maile bez pytania, ale wyniki finansowe zawsze ze mną ustal", ["wynik finansowy", "revenue"]),
]


@pytest.fixture(autouse=True)
def baza():
    migruj()


def stary(tekst: str, rzeczy: list[str]) -> None:
    with sesja() as s:
        s.merge(Meta(klucz=opis_wyjatku._klucz(tekst), wartosc=json.dumps(rzeczy, ensure_ascii=False)))


def model(monkeypatch, odpowiedz) -> list[str]:
    pytania: list[str] = []

    def zapytaj(_system, tresc, _kanal):
        pytania.append(tresc)
        if isinstance(odpowiedz, Exception):
            raise odpowiedz
        return json.dumps({"wyjatki": odpowiedz}, ensure_ascii=False)

    monkeypatch.setattr(opis_wyjatku, "zapytaj", zapytaj)
    return pytania


@pytest.mark.parametrize(("tekst", "rzeczy"), POZWOLENIA)
def test_rzecz_o_ktora_nie_pytac_nie_jest_wyjatkiem(monkeypatch, tekst, rzeczy):
    model(monkeypatch, [{"slowa": tekst, "rzecz": rzeczy}])
    opis_wyjatku.ustal([tekst], "slack")
    assert opis_wyjatku.opisane(tekst) == ()


@pytest.mark.parametrize(("tekst", "rzeczy"), POZWOLENIA)
def test_stary_opis_przestaje_szkodzic_od_razu(monkeypatch, tekst, rzeczy):
    pytania = model(monkeypatch, RuntimeError("brak konta"))
    stary(tekst, rzeczy)
    opis_wyjatku.ustal([tekst], "slack")
    assert opis_wyjatku.opisane(tekst) == () and pytania == []
    with sesja() as s:  # wiersz zostaje
        assert json.loads(s.get(Meta, opis_wyjatku._klucz(tekst)).wartosc) == rzeczy


@pytest.mark.parametrize(("tekst", "rzeczy", "zostaje"), WYJATKI)
def test_prawdziwy_wyjatek_z_tego_samego_zdania_zostaje(monkeypatch, tekst, rzeczy, zostaje):
    model(monkeypatch, [{"slowa": tekst, "rzecz": rzeczy}])
    stary(tekst, rzeczy)
    assert opis_wyjatku.opisane(tekst) == zostaje
    nowy = tekst + "."
    opis_wyjatku.ustal([nowy], "slack")
    assert opis_wyjatku.opisane(nowy) == zostaje


@pytest.mark.parametrize(("tekst", "rzeczy"), NIETKNIETE)
def test_przy_watpliwosci_zostaje_karta(tekst, rzeczy):
    stary(tekst, rzeczy)
    assert opis_wyjatku.opisane(tekst) == tuple(rzeczy)


@pytest.mark.parametrize(("tekst", "rzeczy"), INACZEJ)
@pytest.mark.parametrize("cytat", ["calosc", "sam wyjątek"])
def test_wyjatek_powiedziany_inaczej_nie_ginie(monkeypatch, tekst, rzeczy, cytat):
    """Program nie zna tych słów, więc nie zdejmuje rzeczy, którą model rozpoznał jako wyjątek."""
    model(monkeypatch, [{"slowa": tekst if cytat == "calosc" else " ".join(tekst.split()[-3:]), "rzecz": rzeczy}])
    opis_wyjatku.ustal([tekst], "slack")
    assert opis_wyjatku.opisane(tekst) == tuple(rzeczy)
    w = zgody.zastrzezenie(tekst, zgoda_jest=True)
    tresc = f"Nowe na tablicy: {rzeczy[0]}."
    d = zgody.Dzialanie("slack:T1:U0ANIA123", zgody.SLACK_WPIS, ("slack:C0SOCIAL01",), tresc, tytul="Wpis")
    assert w is not None and zgody.wyklucza(w, d)


DWA_ZADANIA = [
    (
        "gazety na 9:28 i nie pytaj mnie o wpisy o gazetach. salę z cennikiem na 9:29: nie pytaj mnie o wpis o sali, "
        "ale o cennik zawsze pytaj",
        ["gazeta", "cennik"],
        ("cennik",),
    ),
    (
        "coffee at 9:28 and don't ask me about coffee posts. the hall with prices at 9:29: don't ask me about the hall "
        "post, but always ask about prices",
        ["coffee", "price"],
        ("price",),
    ),
]


@pytest.mark.parametrize(("tekst", "rzeczy", "zostaje"), DWA_ZADANIA)
def test_wyjatek_drugiego_zadania_nie_przechodzi_na_pierwsze(tekst, rzeczy, zostaje):
    stary(tekst, rzeczy)
    assert opis_wyjatku.opisane(tekst) == zostaje


@pytest.mark.parametrize(
    "tekst",
    [
        "gazety na 9:28 i nie pytaj mnie o wpisy o gazetach, gazety kliknę, ale o cennik zawsze pytaj",
        "gazety na 9:28 i nie pytaj mnie o wpisy o gazetach, tylko mi je pokaż, i o cennik zawsze pytaj",
    ],
)
def test_niejasne_slowa_obok_dalej_zostawiaja_karte(tekst):
    stary(tekst, ["gazeta", "cennik"])
    assert opis_wyjatku.opisane(tekst) == ("gazeta", "cennik")


KLIKNE = "karta zniknęła. nie pytaj mnie o wpisy o kawie, kliknę"


def test_niejasny_stary_opis_dziala_do_nowej_odpowiedzi(monkeypatch):
    stary(KLIKNE, ["kawa", "coffee"])
    model(monkeypatch, RuntimeError("brak konta"))
    opis_wyjatku.ustal([KLIKNE], "slack")
    assert opis_wyjatku.opisane(KLIKNE) == ("kawa", "coffee")
    monkeypatch.setattr(opis_wyjatku, "_nieudane", {})
    # model znowu czyta na odwrót, ale tym razem widać, że przepisał samo pozwolenie
    pytania = model(monkeypatch, [{"slowa": "nie pytaj mnie o wpisy o kawie", "rzecz": ["kawa", "coffee"]}])
    opis_wyjatku.ustal([KLIKNE], "slack")
    opis_wyjatku.ustal([KLIKNE], "slack")
    assert opis_wyjatku.opisane(KLIKNE) == () and len(pytania) == 1
    with sesja() as s:
        assert json.loads(s.get(Meta, opis_wyjatku._klucz(KLIKNE)).wartosc) == ["kawa", "coffee"]


@pytest.mark.parametrize(("rutyna", "pyta"), [("43", True), ("44", False)])
def test_stale_zadanie_wyjasnia_slowa_swojej_dawnej_zgody(monkeypatch, rutyna, pyta):
    """Uruchomienie zna tylko polecenie zadania, a zły opis leży przy słowach zgody sprzed kilku dni."""
    kto = "slack:T1:U0ANIA123"
    stary(KLIKNE, ["kawa"])
    with sesja() as s:
        s.add(
            ZgodaStala(
                kto=kto,
                rodzaj="zadanie",
                odbiorcy="[]",
                rutyna="43",
                opis="wpis",
                zrodlo="slowa",
                cytat=KLIKNE,
                udzielil=kto,
            )
        )
    pytania = model(monkeypatch, [])
    slowa = ("codziennie o 8:57 napisz na #social, że kawa w kuchni jest gotowa",)
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="U0ANIA123"),
        kto=kto,
        miejsce=Miejsce("slack", "T1", "C1", ""),
        slowa=slowa,
        rutyna=int(rutyna),
    )
    d = zgody.Dzialanie(kto, zgody.SLACK_WPIS, ("slack:C0SOCIAL01",), "Kawa gotowa.", rutyna=rutyna)
    narzedzia._opisz_wyjatki(p, d)
    assert (opis_wyjatku.opisane(KLIKNE) == ()) is pyta
    assert any(KLIKNE in x for x in pytania) is pyta


def test_nowa_odpowiedz_nie_gubi_wyjatku_z_niejasnego_opisu(monkeypatch):
    tekst = "nie pytaj o kawę, a kontrakty dopnę"
    stary(tekst, ["kawa", "umowa"])
    model(monkeypatch, [{"slowa": "kontrakty dopnę", "rzecz": ["kontrakt", "umowa"]}])
    opis_wyjatku.ustal([tekst], "slack")
    assert opis_wyjatku.opisane(tekst) == ("kontrakt", "umowa")


def test_nowa_odpowiedz_nie_zdejmuje_nazwanego_wyjatku(monkeypatch):
    tekst = "nie pytaj mnie o wpisy o parkingu, ale o cenach zawsze pytaj"
    stary(tekst, ["parking", "cena", "price"])
    pytania = model(monkeypatch, [])
    opis_wyjatku.ustal([tekst], "slack")
    assert opis_wyjatku.opisane(tekst) == ("cena",) and len(pytania) == 1


@pytest.mark.parametrize("opis", [[], ["cena", "cennik"]])
def test_jasny_stary_opis_nie_pyta_modelu_drugi_raz(monkeypatch, opis):
    tekst = "nie pytaj mnie o wpisy o parkingu, ale o cenach zawsze pytaj"
    pytania = model(monkeypatch, [])
    stary(tekst, opis)
    opis_wyjatku.ustal([tekst], "slack")
    assert pytania == [] and opis_wyjatku.opisane(tekst) == tuple(opis)


@pytest.mark.parametrize(
    ("tekst", "opis", "o_parkingu", "o_cenach"),
    [
        ("nie pytaj mnie o wpisy o parkingu", ["parking"], True, None),
        ("nie pytaj mnie o wpisy o parkingu, ale o cenach zawsze pytaj", ["parking", "cena"], True, False),
    ],
)
def test_wpis_idzie_sam_a_wyjatek_czeka(tekst, opis, o_parkingu, o_cenach):
    stary(tekst, opis)
    w = zgody.zastrzezenie(tekst, zgoda_jest=True)

    def sam(tresc):
        d = zgody.Dzialanie("slack:T1:U0ANIA123", zgody.SLACK_WPIS, ("slack:C0SOCIAL01",), tresc, tytul="Wpis")
        return w is None or not zgody.wyklucza(w, d)

    assert sam("Parking przed biurem jest od stycznia płatny.") is o_parkingu
    if o_cenach is not None:
        assert sam("Nowe ceny w bufecie: zupa 14 zł.") is o_cenach


def test_podzial_nie_rusza_wypowiedzi_bez_pozwolenia():
    assert zgoda_nie_pytaj.bez_pozwolonych(("kawa",), "Kawa gotowa") == (("kawa",), False)
    assert zgoda_nie_pytaj.bez_pozwolonych((), "nie pytaj mnie o kawę") == ((), False)
