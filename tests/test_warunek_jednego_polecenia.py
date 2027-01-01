"""Warunek, prośba, zakaz albo styl przy jednym poleceniu nie zostaje stałą zasadą. Zostaje to, co osoba sama podaje
jako zasadę. Dotyczy każdej drogi do pamięci: po rozmowie i w trakcie pracy, po polsku i po angielsku."""

from __future__ import annotations

import json

import pytest

from openkamil import narzedzia, pamiec
from openkamil import pamiec_wyciaganie as pw
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

DM = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA", prywatna=True)

# rodzaj pracy: (słowa osoby, zasada, którą model z nich robi)
RAZ = {
    "wysyłka": (
        "Wyślij Oli plan dyżurów, jak Marek go sprawdzi",
        "Plan dyżurów Kamil wysyła dopiero po sprawdzeniu przez Marka.",
    ),
    "plik": (
        "Usuń stare zdjęcia z folderu, ale najpierw pokaż mi listę",
        "Przed usunięciem zdjęć Kamil pokazuje listę.",
    ),
    "kalendarz": ("Przesuń przegląd auta na środę, byle nie przed dziesiątą", "Przeglądy auta nie przed dziesiątą."),
    "zakup": ("Zamów toner, pod warunkiem że jest na miejscu", "Toner zamawiany tylko wtedy, gdy jest na miejscu."),
    "styl": (
        "Napisz zaproszenie na piknik, bez emotek i w dwóch zdaniach",
        "Zaproszenia bez emotek, w dwóch zdaniach.",
    ),
    "en": ("Book the meeting room once Tom says yes", "Kamil books the meeting room only after Tom says yes."),
}
ZASADY = {
    "zawsze": ("Plan dyżurów zawsze wysyłaj dopiero, jak Marek go sprawdzi", "Plan dyżurów zawsze dopiero po sprawdzeniu przez Marka."),
    "od teraz": ("Od teraz przed usunięciem zdjęć pokazuj mi listę", "Przed usunięciem zdjęć Kamil pokazuje listę."),
    "zapamiętaj": ("Zapamiętaj, zaproszenia piszemy bez emotek", "Zaproszenia bez emotek."),
    "en": ("From now on book rooms only after Tom says yes", "Kamil books rooms only after Tom says yes."),
}  # fmt: skip
ZWYCZAJE = {
    "bez słowa zawsze": ("Przed usuwaniem zdjęć pokazuj mi listę", "Przed usunięciem zdjęć Kamil pokazuje listę."),
    "en": ("Show me the list before deleting photos", "Kamil shows the list before deleting photos."),
}


@pytest.fixture(autouse=True)
def baza():
    migruj()


def teksty():
    return {f.tekst for f in pamiec.fakty(DM)}


def po_rozmowie(nowa, tekst, pierwsze=None, drugie=None, **pozycja):
    """Odpowiedzi modelu na pierwsze pytanie (z pamięcią) i drugie (sama rozmowa). None: nie odpowiedział."""
    p = {"nie_zapamietywac": False, "rodzaj": "preferencja", "cytat": nowa, "tekst": tekst, "rzecz": nowa, **pozycja}
    if pierwsze is not None:
        p["tylko_to_polecenie"] = pierwsze
    pytania = []

    def model(polecenie, tresc):
        pytania.append(polecenie)
        if polecenie == pw.PROMPT_WYCIAGANIA:
            return json.dumps({"wiedza": [p]}, ensure_ascii=False)
        return json.dumps({"cytaty": [] if drugie is None else [{"nr": 1, "jedno_polecenie": drugie}]})

    return pw.wyciagnij(DM, model, tlo="", nowe=f"[UOLA] {nowa}"), pytania


def narzedziem(slowa, narzedzie="pamiec_zapisz", przeglad=False, **a):
    token, p = narzedzia.otworz(DM, slowa=(slowa,), przeglad=przeglad)
    try:
        return narzedzia.wywolaj(p, narzedzie, {"nie_zapamietywac": False, **a})
    finally:
        narzedzia.zamknij(token)


@pytest.mark.parametrize("co", list(RAZ))
@pytest.mark.parametrize(("pierwsze", "drugie"), [(True, None), (False, True), (None, True)])
def test_po_rozmowie_warunek_jednego_polecenia_nie_zostaje(co, pierwsze, drugie):
    w, _ = po_rozmowie(*RAZ[co], pierwsze, drugie)
    assert w.zapisane == [] and w.odrzucone[0][1] == pw.JEDNO_POLECENIE
    assert teksty() == set()


@pytest.mark.parametrize("co", list(ZASADY))
@pytest.mark.parametrize(("pierwsze", "drugie"), [(False, None), (None, None), (True, False), (True, None)])
def test_po_rozmowie_zasada_osoby_zostaje_takze_gdy_model_sie_myli(co, pierwsze, drugie):
    w, _ = po_rozmowie(*ZASADY[co], pierwsze, drugie)
    assert teksty() == {ZASADY[co][1]}, w.odrzucone


@pytest.mark.parametrize("co", list(ZWYCZAJE))
@pytest.mark.parametrize("drugie", [False, None])
def test_po_rozmowie_zasada_bez_slowa_zawsze_zostaje(co, drugie):
    w, pytania = po_rozmowie(*ZWYCZAJE[co], False, drugie)
    assert teksty() == {ZWYCZAJE[co][1]}, w.odrzucone
    assert pytania == [pw.PROMPT_WYCIAGANIA, pw.PROMPT_SPRAWDZENIA]


def test_zawsze_w_innym_zdaniu_nie_ratuje_warunku():
    nowa = "Faktury zawsze do Oli. A plan wyślij, jak Marek go sprawdzi"
    w, _ = po_rozmowie(nowa, "Plan po sprawdzeniu przez Marka.", True, True, cytat="plan wyślij, jak Marek go sprawdzi")
    assert w.odrzucone[0][1] == pw.JEDNO_POLECENIE and teksty() == set()


def test_warunek_nie_zastepuje_zasady_o_tym_samym_temacie():
    pamiec.zapisz_fakt(DM, "Plan dyżurów w piątki.", "osoba", rodzaj="preferencja", temat="plan dyżurów")
    po_rozmowie(*RAZ["wysyłka"], True, temat="plan dyżurów")
    assert teksty() == {"Plan dyżurów w piątki."}


def test_prosba_o_zapamietanie_jest_wazniejsza():
    slowa, tekst = RAZ["styl"]
    w, _ = po_rozmowie(
        f"{slowa}. Zapisz to sobie na później", tekst, True, True, prosba_o_zapis="Zapisz to sobie na później"
    )
    assert teksty() == {tekst}, w.odrzucone


def test_zwykly_fakt_nie_kosztuje_drugiego_pytania():
    _, pytania = po_rozmowie("Magazyn jest przy Polnej", "Magazyn firmy jest przy Polnej.", False, rodzaj="fakt")
    assert pytania == [pw.PROMPT_WYCIAGANIA] and teksty() == {"Magazyn firmy jest przy Polnej."}


@pytest.mark.parametrize("przeglad", [False, True])
@pytest.mark.parametrize("co", list(RAZ))
def test_narzedzie_nie_zapisuje_warunku_jednego_polecenia(co, przeglad):
    slowa, tekst = RAZ[co]
    a = {"tekst": tekst, "rodzaj": "preferencja", "zakres": "osoba", "przeglad": przeglad}
    wynik, _ = narzedziem(slowa, **a, tylko_to_polecenie=True)
    assert "tylko tego polecenia" in wynik and teksty() == set()
    wynik, blad = narzedziem(slowa, **a)  # bez odpowiedzi nic nie powstaje
    assert blad and narzedzia.TYLKO_TO in wynik and teksty() == set()


@pytest.mark.parametrize("co", [*ZASADY, *ZWYCZAJE])
def test_narzedzie_zapisuje_zasade(co):
    slowa, tekst = {**ZWYCZAJE, **ZASADY}[co]
    wynik, blad = narzedziem(slowa, tekst=tekst, rodzaj="preferencja", zakres="osoba", tylko_to_polecenie=False)
    assert not blad and teksty() == {tekst}, wynik


def test_poprawka_wpisu_i_procedura_tez_pytaja_a_usuniecie_dziala():
    f = pamiec.zapisz_fakt(DM, "Zaproszenia w pięciu zdaniach.", "osoba", rodzaj="preferencja")
    slowa, tekst = RAZ["styl"]
    narzedziem(slowa, "pamiec_zmien", id=f.id, tekst=tekst, tylko_to_polecenie=True)
    assert teksty() == {"Zaproszenia w pięciu zdaniach."}
    wynik, _ = narzedziem(
        slowa, "procedura_zapisz", nazwa="zaproszenia", tresc=tekst, opis="x", tylko_to_polecenie=True
    )
    assert "tylko tego polecenia" in wynik
    narzedziem("usuń to o zaproszeniach", "pamiec_zmien", id=f.id, tekst="", tylko_to_polecenie=True)
    assert teksty() == set()


def test_profil_firmy_nie_bierze_stylu_jednego_maila():
    a = {"nazwa": "firma_zmien", "argumenty": {"dane": {"podpis": "Ola"}, "tylko_to_polecenie": True}}
    token, p = narzedzia.otworz(DM, slowa=("Ten mail podpisz samym imieniem",))
    try:
        wynik, _ = narzedzia.wywolaj(p, "narzedzia_wywolaj", a)
    finally:
        narzedzia.zamknij(token)
    assert "tylko tego polecenia" in wynik


def test_kazde_narzedzie_zasad_pyta_o_jedno_polecenie():
    assert '"tylko_to_polecenie"' in pw.PROMPT_WYCIAGANIA and '"jedno_polecenie"' in pw.PROMPT_SPRAWDZENIA
    sa = {n.nazwa for n in narzedzia._wszystkie() if narzedzia.TYLKO_TO in n.parametry}
    assert {"pamiec_zapisz", "pamiec_zmien", "procedura_zapisz", "firma_zmien"} <= sa


@pytest.mark.parametrize("encja", ["#dyzury", "kanał #dyzury"])
def test_zasada_o_kanale_nie_przepada_przez_nazwe_kanalu(encja):
    slowa = "Zawsze pytaj mnie, zanim opublikujesz coś na #dyzury"
    tekst = "Przed każdą publikacją na #dyzury Kamil pyta o zgodę."
    w, _ = po_rozmowie(slowa, tekst, pierwsze=False, encje=[encja])
    assert tekst in teksty(), w.odrzucone


@pytest.mark.parametrize(
    "slowa",
    [
        "Nigdy nie drukuj tego plakatu beze mnie",
        "Wydrukuj to, ale nigdy bez mojej zgody",
        "Never print this poster without my ok",
        "Ten plakat zawsze najpierw pokaż mi",
    ],
)
@pytest.mark.parametrize("rodzaj", ["preferencja", "fakt"])
def test_nigdy_o_jednej_wskazanej_rzeczy_idzie_do_drugiego_pytania(slowa, rodzaj):
    w, pytania = po_rozmowie(slowa, "Druk plakatu dopiero po zgodzie.", pierwsze=False, drugie=True, rodzaj=rodzaj)
    assert len(pytania) == 2 and not teksty()
    assert [p for _, p in w.odrzucone] == [pw.JEDNO_POLECENIE]


@pytest.mark.parametrize("pierwsze", [True, False])
@pytest.mark.parametrize(
    "slowa", ["Od teraz zawsze mi to pokazuj przed drukiem", "From now on always show me this before printing"]
)
def test_od_teraz_wygrywa_z_pomylka_modelu(slowa, pierwsze):
    tekst = "Przed drukiem Kamil pokazuje projekt."
    po_rozmowie(slowa, tekst, pierwsze=pierwsze, drugie=True)
    assert tekst in teksty()


@pytest.mark.parametrize(
    "polecenie, zasada",
    [
        ("Zarezerwuj salę na poniedziałek.", "Zebrania z rodzicami powinny być po południu."),
        ("Book the hall for Monday.", "Meetings with parents should be in the afternoon."),
    ],
)
def test_ogolna_zasada_zaraz_po_poleceniu_zostaje(polecenie, zasada):
    _, pytania = po_rozmowie(f"{polecenie} {zasada}", zasada, pierwsze=False, drugie=False, cytat=zasada, rzecz=zasada)
    assert len(pytania) == 2 and zasada in teksty()


def test_drugie_pytanie_odroznia_jedna_rzecz_od_calego_rodzaju():
    assert "Zdanie o całym rodzaju to zasada" in pw.PROMPT_SPRAWDZENIA
    assert "także z „nigdy”" in pw.PROMPT_SPRAWDZENIA


def test_zasada_o_wskazanym_kliencie_zostaje():
    slowa = "Nigdy nie dzwoń do tego klienta w piątki"
    _, pytania = po_rozmowie(slowa, "Do klienta nie dzwonić w piątki.", pierwsze=False, drugie=False)
    assert len(pytania) == 2 and "Do klienta nie dzwonić w piątki." in teksty()


def test_uciety_cytat_tez_idzie_do_drugiego_pytania():
    cytat = "nigdy bez zgody Oli"
    _, pytania = po_rozmowie(
        f"Powieś to na tablicy, ale {cytat}.",
        "Na tablicy nic bez zgody Oli.",
        pierwsze=False,
        drugie=True,
        rodzaj="fakt",
        cytat=cytat,
    )
    assert len(pytania) == 2 and not teksty()


@pytest.mark.parametrize("pierwsze", [True, False])
@pytest.mark.parametrize(
    "polecenie, zasada",
    [
        ("Zamów herbatę.", "Zawsze bierz tę liściastą."),
        ("Wypisz rachunek dla szkoły.", "Zawsze sprawdź adres, zanim to zrobisz."),
        ("Zamów ciasto na środę.", "Nigdy nie bierz tego z orzechami."),
        ("Send Eve the rota.", "Always give it to her on paper."),
    ],
)
def test_zawsze_w_osobnym_zdaniu_po_poleceniu_zostaje_mimo_modelu(polecenie, zasada, pierwsze):
    _, pytania = po_rozmowie(f"{polecenie} {zasada}", zasada, pierwsze=pierwsze, drugie=True, cytat=zasada)
    assert zasada in teksty() and len(pytania) == 1


@pytest.mark.parametrize(
    "slowa, cytat",
    [
        ("To plakat na festyn. Nigdy nie drukuj go beze mnie.", "Nigdy nie drukuj go beze mnie."),
        ("To plakat na festyn. Nigdy nie drukuj go bez mojej zgody.", "Nigdy nie drukuj go bez mojej zgody."),
        ("Powieś to na tablicy. Ale nigdy bez zgody Oli.", "Ale nigdy bez zgody Oli."),
        ("Umów Ewę na środę, ale zawsze najpierw zapytaj mnie o porę.", "zawsze najpierw zapytaj mnie o porę"),
        ("Here's the poster. Never print it without my ok.", "Never print it without my ok."),
    ],
)
def test_osobne_zdanie_o_zgodzie_na_jedna_rzecz_rozstrzyga_drugie_pytanie(slowa, cytat):
    _, pytania = po_rozmowie(slowa, "Druk plakatu po zgodzie.", pierwsze=False, drugie=True, cytat=cytat)
    assert len(pytania) == 2 and not teksty()


def test_fakt_kto_co_zawsze_robi_nie_ginie_jako_jedno_polecenie():
    cytat = "oni to zawsze przywożą rano"
    _, pytania = po_rozmowie(
        f"Zamów pieczywo w Kłosie, {cytat}.",
        "Kłos przywozi pieczywo rano.",
        pierwsze=False,
        drugie=True,
        rodzaj="fakt",
        cytat=cytat,
    )
    assert "Kłos przywozi pieczywo rano." in teksty() and len(pytania) == 1
