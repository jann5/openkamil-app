"""Po przerwie to, co ma już kartę, nie idzie drugi raz samo: karta czeka, działanie zrobione albo urwane w trakcie.
Narzędzia próbne o różnych skutkach, bo ochrona siedzi w jednym miejscu (`narzedzia._wykonaj`), nie w narzędziach."""

import json
import re
import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from openkamil import config, kolejka, narzedzia, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Szkic, ZlecenieWKolejce
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.szkice import Podglad

ANIA = "slack:T1:UANIA"
WATEK = Miejsce("slack", "T1", "D1", "1700000000.0001")
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA", prywatna=True)
KAZAL = "zrób to od razu, masz moją zgodę"
CYTAT = {narzedzia.ZGODA: KAZAL}
POKAZ = "najpierw mi to pokaż"
BYLO = "Spotkanie z klientem jest jutro o 10 w sali na parterze, weź umowę."
NOWE = "Hej, jutro o 10:00 widzimy się z klientem na dole. Pamiętaj o umowie."

# nazwa: (rodzaj działania albo None, pola narzędzia)
SKUTKI = {
    "poczta": (zgody.MAIL, {}),
    "wpis_na_kanale": (zgody.SLACK_WPIS, {}),
    "platnosc": (zgody.PLATNOSC, {"tylko_karta": True}),
    "wyslanie_formularza": (None, {"tylko_karta": True}),
    "akcja_w_aplikacji": (None, {}),
    "klikniecie_na_ekranie": (None, {"powtarzalne": True}),
}


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def probne(monkeypatch):
    zrobione: list[tuple[str, dict]] = []
    narzedzia_probne = {}
    for nazwa, (rodzaj, pola) in SKUTKI.items():

        def wykonaj(_p, a, nazwa=nazwa):
            zrobione.append((nazwa, a))
            return "zrobione"

        def dzialanie(p, a, nazwa=nazwa, rodzaj=rodzaj):
            return zgody.Dzialanie(p.zlecajacy, rodzaj, (f"cel:{a['do']}",), a["tekst"], narzedzie=nazwa)

        narzedzia_probne[nazwa] = narzedzia.Narzedzie(
            nazwa,
            "x",
            {"do": ("string", True, "komu"), "tekst": ("string", True, "co")},
            wykonaj,
            podglad=lambda _p, a: Podglad(f"Zrobić dla {a['do']}?", a["tekst"]),
            dzialanie=dzialanie if rodzaj else None,
            **pola,
        )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, *narzedzia_probne.values()])
    return narzedzia_probne, zrobione


def proba(ponownie=False, slowa=(KAZAL,), zlecenie="z1"):
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=slowa, zlecenie=zlecenie)
    p.ponownie = ponownie
    return p


def karty():
    with sesja() as s:
        return [(x.id, x.stan) for x in s.query(Szkic).order_by(Szkic.id)]


def przed_przerwa(n, stan):
    """Pierwsza próba: karta, która czeka, została wykonana albo utknęła między wysłaniem a zapisem wyniku."""
    p = proba(slowa=(f"przygotuj to, ale {POKAZ}",))
    narzedzia._uruchom(p, n, {"do": "marek", "tekst": BYLO, "najpierw_pokaz": POKAZ})
    ((nr, _),) = karty()
    if stan == szkice.WYKONANY:
        assert szkice.zatwierdz(nr, ANIA).ok
    elif stan == szkice.ZATWIERDZONY:
        with sesja() as s:
            s.get(Szkic, nr).stan = stan
    return nr


@pytest.mark.parametrize("stan", [szkice.CZEKA, szkice.WYKONANY, szkice.ZATWIERDZONY])
@pytest.mark.parametrize("skutek", SKUTKI)
@pytest.mark.parametrize("tekst", [BYLO, NOWE], ids=["tak_samo", "innymi_slowami"])
def test_po_przerwie_nie_ma_drugiego_wykonania_ani_drugiej_karty(probne, skutek, stan, tekst):
    narz, zrobione = probne
    nr = przed_przerwa(narz[skutek], stan)
    bylo = len(zrobione)

    p = proba(ponownie=True)
    wynik = narzedzia._uruchom(p, narz[skutek], {"do": "marek", "tekst": tekst, **CYTAT})

    if stan == szkice.CZEKA:
        # Słowa człowieka mogą zatwierdzić tę samą, czekającą kartę; drugiej karty i drugiego wykonania nie ma.
        ((ta_sama, teraz),) = karty()
        assert ta_sama == nr and len(zrobione) == (teraz == szkice.WYKONANY), wynik
        if teraz == szkice.CZEKA:
            assert p.szkice == [nr]  # czekająca karta wraca pod nową odpowiedź
        return
    assert len(zrobione) == bylo, wynik
    nowe = karty()[1:]
    assert karty()[0] == (nr, stan)
    if nowe:  # tylko narzędzia „zawsze karta” przy tych samych danych: decyduje człowiek, który widzi ostrzeżenie
        assert SKUTKI[skutek][1].get("tylko_karta") and tekst == BYLO
        ((druga, _),) = nowe
        assert "w tym zleceniu" in szkice.szkic(druga).podglad


@pytest.mark.parametrize("skutek", SKUTKI)
def test_po_przerwie_mozna_swiadomie_zrobic_jeszcze_raz_przez_karte(probne, skutek):
    narz, zrobione = probne
    przed_przerwa(narz[skutek], szkice.WYKONANY)

    p = proba(ponownie=True)
    narzedzia._uruchom(p, narz[skutek], {"do": "marek", "tekst": NOWE, "najpierw_pokaz": "true", **CYTAT})

    assert len(zrobione) == 1 and len(karty()) == 2
    (nowa,) = p.szkice
    assert "w tym zleceniu" in szkice.szkic(nowa).podglad  # człowiek wie, zanim kliknie
    assert szkice.zatwierdz(nowa, ANIA).ok and len(zrobione) == 2


@pytest.mark.parametrize("skutek", ["poczta", "wpis_na_kanale"])
def test_inny_odbiorca_po_przerwie_nie_jest_powtorka(probne, skutek):
    narz, zrobione = probne
    przed_przerwa(narz[skutek], szkice.WYKONANY)
    p = proba(ponownie=True, slowa=(f"napisz też do oli, ale {POKAZ}",))
    narzedzia._uruchom(p, narz[skutek], {"do": "ola", "tekst": NOWE, "najpierw_pokaz": POKAZ})
    assert len(karty()) == 2


def test_w_zwyklej_pracy_powtarzalne_narzedzie_dziala_jak_dotad(probne):
    narz, zrobione = probne
    n = narz["klikniecie_na_ekranie"]
    for _ in range(2):
        narzedzia._uruchom(proba(), n, {"do": "marek", "tekst": BYLO, **CYTAT})
    assert len(zrobione) == 2


def test_nowe_zlecenie_po_przerwie_nie_patrzy_na_karty_innego(probne):
    narz, zrobione = probne
    n = narz["klikniecie_na_ekranie"]
    przed_przerwa(n, szkice.WYKONANY)
    narzedzia._uruchom(proba(ponownie=True, zlecenie="z2"), n, {"do": "marek", "tekst": BYLO, **CYTAT})
    assert len(zrobione) == 2


# --- dalsze, inne kroki po przerwie: stojąca zgoda działa, gdy model świadomie potwierdzi ------------------------------

KROKI = {
    "ten_sam_cel": [("marek", "wiersz 1: kawa"), ("marek", "wiersz 2: krzesła"), ("marek", "wiersz 3: remont dachu"),
                    ("marek", "wiersz 4: ubezpieczenie auta")],
    "rozne_cele": [("a", "Faktura 1"), ("b", "Oferta dachu"), ("c", "Życzenia"), ("d", "Umowa najmu")],
}  # fmt: skip


def jak_model(p, n, do, tekst, **pola) -> tuple[str, str]:
    """Wywołanie jak przez model: gdy narzędzie każe potwierdzić, że to inna sprawa, przepisuje numery z odpowiedzi.
    Zwraca pierwszą i ostatnią odpowiedź."""
    argumenty = {"do": do, "tekst": tekst, **CYTAT, **pola}
    pierwsza = ostatnia = str(narzedzia._uruchom(p, n, dict(argumenty)))
    if m := re.search(r'inna_sprawa_niz="([\d,]+)"', pierwsza):
        ostatnia = str(narzedzia._uruchom(p, n, {**argumenty, "inna_sprawa_niz": m[1]}))
    return pierwsza, ostatnia


@pytest.mark.parametrize("kroki", KROKI.values(), ids=KROKI)
@pytest.mark.parametrize("skutek", ["wpis_na_kanale", "akcja_w_aplikacji", "klikniecie_na_ekranie"])
def test_cztery_rozne_kroki_przerwa_po_dwoch(probne, skutek, kroki):
    narz, zrobione = probne
    p = proba()
    for do, tekst in kroki[:2]:
        jak_model(p, narz[skutek], do, tekst)
    assert len(zrobione) == 2

    p = proba(ponownie=True)
    for do, tekst in kroki[2:]:
        pierwsza, _ = jak_model(p, narz[skutek], do, tekst)
        if "inna_sprawa_niz" in pierwsza:  # model widzi wszystkie dawne kroki, nie tylko jeden
            assert kroki[0][1] in pierwsza and kroki[1][1] in pierwsza

    assert len(zrobione) == 4
    assert [stan for _, stan in karty()].count(szkice.CZEKA) == 0


@pytest.mark.parametrize("kroki", KROKI.values(), ids=KROKI)
def test_po_przerwie_potwierdzony_inny_krok_idzie_zwykla_droga_zgody(probne, kroki):
    """Poczta i tak idzie na kartę: po przerwie ma to być zwykła karta, bez ostrzeżenia o dawnych krokach."""
    narz, zrobione = probne
    p = proba()
    for do, tekst in kroki[:2]:
        jak_model(p, narz["poczta"], do, tekst)
    bylo = len(karty()), len(zrobione)

    p = proba(ponownie=True)
    for do, tekst in kroki[2:]:
        jak_model(p, narz["poczta"], do, tekst)

    assert (len(karty()), len(zrobione)) == (bylo[0] + 2, bylo[1])
    for nr, _ in karty():
        assert "przed przerwą" not in szkice.szkic(nr).podglad


@pytest.mark.parametrize(
    "stan, tekst, czemu",
    [
        (szkice.ZATWIERDZONY, NOWE, "wynik wcześniejszego kroku jest nieznany"),
        (szkice.WYKONANY, BYLO, "to dokładnie te same dane"),
    ],
)
def test_samo_potwierdzenie_nie_wystarcza_gdy_nie_da_sie_odroznic(probne, stan, tekst, czemu):
    narz, zrobione = probne
    n = narz["klikniecie_na_ekranie"]
    nr = przed_przerwa(n, stan)
    bylo = len(zrobione)

    wynik = narzedzia._uruchom(
        proba(ponownie=True), n, {"do": "marek", "tekst": tekst, "inna_sprawa_niz": str(nr), **CYTAT}
    )

    assert len(zrobione) == bylo and len(karty()) == 1
    assert czemu in wynik and "najpierw_pokaz=true" in wynik


def test_potwierdzenie_musi_objac_wszystkie_dawne_karty(probne):
    narz, zrobione = probne
    n = narz["akcja_w_aplikacji"]
    for do, tekst in KROKI["ten_sam_cel"][:2]:
        jak_model(proba(), n, do, tekst)
    pierwsza = karty()[0][0]

    wynik = narzedzia._uruchom(
        proba(ponownie=True), n, {"do": "marek", "tekst": NOWE, "inna_sprawa_niz": str(pierwsza), **CYTAT}
    )

    assert len(zrobione) == 2 and "Tym razem nic" in wynik


def test_karta_po_przerwie_mowi_co_bylo_i_nie_twierdzi_ze_to_to_samo(probne):
    narz, _ = probne
    n = narz["akcja_w_aplikacji"]
    for do, tekst in KROKI["ten_sam_cel"][:2]:
        jak_model(proba(), n, do, tekst)

    p = proba(ponownie=True)
    narzedzia._uruchom(p, n, {"do": "marek", "tekst": "wiersz 3: remont dachu", "najpierw_pokaz": "true", **CYTAT})

    (nowa,) = p.szkice
    karta = szkice.szkic(nowa).podglad
    assert "wiersz 1: kawa" in karta and "wiersz 2: krzesła" in karta
    assert "to samo już zrobiłem" not in karta and "drugi raz" not in karta


def test_pole_potwierdzenia_jest_tylko_w_przerwanej_pracy(probne):
    narz, _ = probne
    n = narz["poczta"]
    assert "inna_sprawa_niz" in narzedzia._schemat(proba(ponownie=True), n)["properties"]
    assert "inna_sprawa_niz" not in narzedzia._schemat(proba(), n)["properties"]


# --- kolejka: karta bez numeru zlecenia i znak „to kolejna próba” ------------------------------------------------------


@pytest.fixture
def kolejki():
    utworzone: list[kolejka.KolejkaZlecen] = []

    def nowa(start=True):
        k = kolejka.KolejkaZlecen(naraz=2)
        kolejka._ustaw(k)
        utworzone.append(k)
        if start:
            k.start()
        return k

    yield nowa
    for k in utworzone:
        k.zatrzymaj()
    koniec = time.monotonic() + 5
    while any(k.w_toku() for k in utworzone) and time.monotonic() < koniec:
        time.sleep(0.02)
    kolejka._ustaw(None)


def czekaj_az(warunek):
    koniec = time.monotonic() + 10
    while not warunek():
        assert time.monotonic() < koniec
        time.sleep(0.02)


def zlecenie_w_toku(k, kanal, argumenty=None):
    """Zlecenie, które pracowało, gdy aplikacja zniknęła; `argumenty`: karta, którą zdążyło zostawić."""
    miejsce = Miejsce("slack", "T1", "D1", "6.1")
    r = Rozmowa(kanal, lambda z: "nie dojdzie")
    id_ = k.dodaj(r, Zlecenie(miejsce, "UANIA", "wyślij ofertę", [], True), "6.1")
    assert k._zajmij(id_)
    if argumenty is not None:
        with sesja() as s:
            s.add(
                Szkic(
                    kto=ANIA,
                    osoba=ANIA,
                    narzedzie="slack_wyslij",
                    argumenty=argumenty,
                    tytul="Oferta",
                    podglad="…",
                    stan=szkice.CZEKA,
                    kanal="slack",
                    rozmowa="D1",
                    watek="6.1",
                    utworzono=datetime.now(UTC),
                )
            )
    return id_


def stan_zlecenia(id_):
    with sesja() as s:
        return s.get(ZlecenieWKolejce, id_).stan


def rozmowa(kanal, widzial):
    """Wykonawca zapamiętuje, czy zlecenie doszło do niego jako kolejna próba."""
    return Rozmowa(kanal, lambda z: widzial.append((z, z.sterowanie.ponownie)) or "gotowe")


def po_starcie(kolejki, kanal, widzial):
    k = kolejki(start=False)
    k.zarejestruj(rozmowa(kanal, widzial))
    k.start()
    return k


def test_karta_ktorej_nowa_proba_by_nie_poznala_zatrzymuje_ponowny_start(kolejki):
    from .test_kolejka_trwala import Kanal

    kanal, widzial = Kanal(), []
    id_ = zlecenie_w_toku(kolejki(start=False), kanal, argumenty="{}")

    k = po_starcie(kolejki, kanal, widzial)
    czekaj_az(lambda: kanal.teksty("6.1") == [kolejka.PRZERWANE_KARTA])
    time.sleep(0.3)
    assert stan_zlecenia(id_) == "przerwane" and widzial == []
    with sesja() as s:
        assert s.query(Szkic).one().argumenty == "{}"  # sam start nie zmienia starych danych

    assert k.dokoncz_zlecenie(id_, ANIA).ok
    czekaj_az(lambda: widzial)
    assert widzial[0][1] is True
    with sesja() as s:
        assert json.loads(s.query(Szkic).one().argumenty)  # karta ma już numer tego zlecenia


def test_ponowny_start_i_dokoncz_napisane_w_watku_to_kolejna_proba(kolejki):
    from .test_kolejka_trwala import Kanal

    kanal, widzial = Kanal(), []
    id_ = zlecenie_w_toku(kolejki(start=False), kanal)
    k = po_starcie(kolejki, kanal, widzial)
    czekaj_az(lambda: stan_zlecenia(id_) == "gotowe")
    assert widzial[0][1] is True

    miejsce = Miejsce("slack", "T1", "D1", "6.2")
    pierwsze = Zlecenie(miejsce, "UANIA", "wyślij i zrób raport", [], True)
    r = rozmowa(kanal, widzial)
    stare = k.dodaj(r, pierwsze, "6.2", wstrzymane_na=60)
    with sesja() as s:
        s.get(ZlecenieWKolejce, stare).stan = kolejka.PRZERWANE
    widzial.clear()
    k.dodaj(r, replace(pierwsze, tekst="dokończ"), "6.3")
    czekaj_az(lambda: widzial)
    assert widzial[0][1] is True


def test_zwykle_zlecenie_nie_jest_kolejna_proba(kolejki):
    from .test_kolejka_trwala import Kanal

    kanal, widzial = Kanal(), []
    k = po_starcie(kolejki, kanal, widzial)
    miejsce = Miejsce("slack", "T1", "D1", "7.1")
    k.dodaj(rozmowa(kanal, widzial), Zlecenie(miejsce, "UANIA", "policz", [], True), "7.1")
    czekaj_az(lambda: widzial)
    assert widzial[0][1] is False


def znaki(kanal, widzial):
    return Rozmowa(kanal, lambda z: widzial.append((z.sterowanie.ponownie, z.sterowanie.po_czekaniu)) or "gotowe")


def zmien_dane(id_, **pola):
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        w.dane = json.dumps(json.loads(w.dane) | pola)


@pytest.mark.parametrize("po_restarcie", [False, True], ids=["sam_limit", "limit_po_restarcie"])
def test_zwykla_przerwa_na_limit_nie_robi_z_pracy_kolejnej_proby(kolejki, po_restarcie):
    """Po limicie albo przeciążeniu wraca ta sama sesja modelu. Przerwa po restarcie pamięta o restarcie."""
    from openkamil import przerwanie

    from .test_kolejka_trwala import Kanal

    kanal, widzial = Kanal(), []
    k = kolejki(start=False)
    id_ = zlecenie_w_toku(k, kanal)
    if po_restarcie:
        zmien_dane(id_, po_restarcie=True)
    with sesja() as s:
        zl, _ = kolejka.odczytaj(s.get(ZlecenieWKolejce, id_))
    r = znaki(kanal, widzial)
    k._odloz(id_, r, zl, przerwanie.Przerwanie(przerwanie.PRZECIAZENIE, "Claude"))
    with sesja() as s:
        s.get(ZlecenieWKolejce, id_).nie_przed = None

    k.zarejestruj(r)
    k.start()
    czekaj_az(lambda: widzial)

    assert widzial[0] == (po_restarcie, True)
