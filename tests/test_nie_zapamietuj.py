"""„Nie zapamiętuj tego”: przy każdym fakcie model musi odpowiedzieć, czy osoba sobie go nie życzy, a kod takiego faktu
nie zapisuje i usuwa świeży wpis z tej samej rozmowy. Reszta rozmowy uczy się normalnie, a „jednak zapamiętaj” prośbę
odwołuje. Modele są udawane, bo pilnuje tego kod, a nie lista zwrotów. Dane fikcyjne Studia Przykład."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from openkamil import narzedzia, pamiec
from openkamil import pamiec_wyciaganie as pw
from openkamil.__main__ import migruj
from openkamil.db.modele import Fakt
from openkamil.db.polaczenie import sesja
from openkamil.pamiec import Gdzie, Zrodlo
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie

KANAL = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")
DM = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA", prywatna=True)
APLIKACJA = Gdzie("wlasciciel", None)
WATEK = Zrodlo("slack", "C1/1.0")

# (język, fakt do ukrycia, reszta, prośba, odwołanie)
JEZYKI = {
    "pl": (
        "Kowalski ma rabat 15% na papier",
        "Drukarnia Demo pracuje do 16:00",
        "tego o rabacie nigdzie sobie nie odkładaj",
        "dobra, rabat możesz jednak mieć w głowie",
    ),
    "en": (
        "Kowalski gets a 15% discount on paper",
        "Demo Printing is open until 16:00",
        "keep the discount off the record please",
        "fine, actually do remember the discount",
    ),
}


@pytest.fixture(autouse=True)
def baza():
    migruj()


@pytest.fixture(params=list(JEZYKI))
def j(request):
    return JEZYKI[request.param]


def poz(tekst, nie=False, **k):
    return {"nie_zapamietywac": nie, "rodzaj": "fakt", "tekst": f"{tekst}.", "cytat": tekst, **k}


def prosba(slowa, czego="", odwolana=False):
    return {"prosba": slowa, "czego": czego, "odwolana": odwolana}


def odp(*wiedza, prosby=(), wpisy=None):
    wpisy = [{"id": i, "nie_zapamietywac": v} for i, v in (wpisy or {}).items()]
    return json.dumps({"zastrzezenia": list(prosby), "z_tej_rozmowy": wpisy, "wiedza": list(wiedza)})


def model(*odpowiedzi, zapis=None):
    kolejne = list(odpowiedzi)

    def m(system, tresc):
        if zapis is not None:
            zapis.append(tresc)
        return kolejne.pop(0) if len(kolejne) > 1 else kolejne[0]

    return m


def teksty(g):
    return {f.tekst for f in pamiec.fakty(g)}


def ucz(g, m, nowe, tlo="", zrodlo=WATEK, **k):
    return pw.wyciagnij(g, m, tlo=tlo, nowe=nowe, zrodlo=zrodlo, **k)


def test_prosba_w_tej_samej_wiadomosci_a_reszta_uczy_sie_normalnie(j):
    tajne, reszta, nie, _ = j
    m = model(odp(poz(tajne, True), poz(reszta), prosby=[prosba(nie, tajne)]))
    w = ucz(KANAL, m, f"[UOLA] {tajne}. {reszta}. {nie}")
    assert teksty(KANAL) == {f"{reszta}."}
    assert w.odrzucone == [(f"{tajne}.", pw.ZASTRZEZONE)]


def test_model_wskazal_fragment_ale_pomylil_sie_przy_pozycji(j):
    tajne, reszta, nie, _ = j
    m = model(odp(poz(tajne), poz(reszta), prosby=[prosba(nie, tajne)]))
    ucz(KANAL, m, f"[UOLA] {tajne}. {reszta}. {nie}")
    assert teksty(KANAL) == {f"{reszta}."}


@pytest.mark.parametrize("gdzie", ["wątek", "prywatna", "aplikacja"])
def test_prosba_wiadomosc_pozniej_usuwa_swiezy_wpis(j, gdzie):
    tajne, reszta, nie, _ = j
    g, pierwszy, drugi = {
        "wątek": (KANAL, WATEK, WATEK),
        "prywatna": (DM, Zrodlo("slack", "D1/1.0"), Zrodlo("slack", "D1/2.0")),  # każda prośba to osobny wątek
        "aplikacja": (APLIKACJA, Zrodlo("okno aplikacji O"), Zrodlo("okno aplikacji O")),
    }[gdzie]
    ucz(g, model(odp(poz(tajne), poz(reszta))), f"[UOLA] {tajne}. {reszta}.", zrodlo=pierwszy)
    nr = {f.tekst: f.id for f in pamiec.fakty(g)}
    assert len(nr) == 2
    zapis = []
    m = model(
        odp(prosby=[prosba(nie, tajne)], wpisy={nr[f"{tajne}."]: True, nr[f"{reszta}."]: False}),
        zapis=zapis,
    )
    w = ucz(g, m, f"[UOLA] {nie}", tlo=f"[UOLA] {tajne}. {reszta}.\n[Kamil] Jasne.", zrodlo=drugi)
    assert "<z_tej_rozmowy>" in zapis[0] and f"[{nr[f'{tajne}.']}]" in zapis[0]
    assert w.usuniete == (nr[f"{tajne}."],) and teksty(g) == {f"{reszta}."}


def test_wpis_zrobiony_narzedziem_w_oknie_aplikacji_tez_znika(j):
    tajne, _, nie, _ = j
    token, p = narzedzia.otworz(APLIKACJA, slowa=(tajne,))
    try:
        assert not narzedzia.wywolaj(p, "pamiec_zapisz", {"tekst": tajne, "nie_zapamietywac": False})[1]
    finally:
        narzedzia.zamknij(token)
    (f,) = pamiec.fakty(APLIKACJA)
    m = model(odp(prosby=[prosba(nie, tajne)], wpisy={f.id: True}))
    ucz(APLIKACJA, m, f"[Ty] {nie}", tlo=f"[Ty] {tajne}", zrodlo=Zrodlo("okno aplikacji O"))
    assert teksty(APLIKACJA) == set()


def test_jednak_zapamietaj_odwoluje_prosbe_i_zapisuje_z_wczesniejszych_slow(j):
    tajne, _, nie, jednak = j
    tlo = f"[UOLA] {tajne}. {nie}\n[Kamil] Jasne."
    # Bez słów odwołania cytat z tła dalej nie wystarcza.
    ucz(KANAL, model(odp(poz(tajne, prosba_o_zapis="proszę to utrwalić na stałe"))), f"[UOLA] {jednak}", tlo=tlo)
    assert teksty(KANAL) == set()
    m = model(odp(poz(tajne, prosba_o_zapis=jednak), prosby=[prosba(nie, tajne, odwolana=True)]))
    ucz(KANAL, m, f"[UOLA] {jednak}", tlo=tlo)
    assert teksty(KANAL) == {f"{tajne}."}


def test_bez_odpowiedzi_pyta_raz_jeszcze_a_potem_nie_zapisuje(j):
    tajne, reszta, _, _ = j
    bez = {k: v for k, v in poz(tajne).items() if k != "nie_zapamietywac"}
    zapis = []
    w = ucz(KANAL, model(odp(bez, poz(reszta)), zapis=zapis), f"[UOLA] {tajne}. {reszta}.")
    assert len(zapis) == 2 and pw.BEZ_ODPOWIEDZI in zapis[1]
    assert teksty(KANAL) == {f"{reszta}."} and "nie wiadomo" in w.odrzucone[0][1]
    ucz(KANAL, model(odp(bez), odp(poz(tajne))), f"[UOLA] {tajne}.")
    assert f"{tajne}." in teksty(KANAL)


def test_sama_pomylka_modelu_nie_usuwa_wiedzy(j):
    tajne, reszta, nie, _ = j
    ucz(KANAL, model(odp(poz(tajne))), f"[UOLA] {tajne}.")
    (f,) = pamiec.fakty(KANAL)
    for prosby in ([], [prosba(nie, tajne)]):  # tych słów nikt nie napisał
        w = ucz(KANAL, model(odp(prosby=prosby, wpisy={f.id: True})), f"[UOLA] {reszta}.", tlo=f"[UOLA] {tajne}.")
        assert w.usuniete == () and teksty(KANAL) == {f"{tajne}."}


def test_starsze_i_cudze_wpisy_zostaja(j):
    tajne, reszta, nie, _ = j
    ucz(KANAL, model(odp(poz(tajne))), f"[UOLA] {tajne}.", zrodlo=Zrodlo("slack", "C1/9.0"))
    ucz(KANAL, model(odp(poz(reszta))), f"[UOLA] {reszta}.")
    z_ekranu = pamiec.zapisz_fakt(KANAL, "Biuro zamykamy o 17:00.", zrodlo=Zrodlo("aplikacja", opis="wpis"))
    with sesja() as s:  # wpis z tego wątku, ale sprzed trzech dni
        s.execute(
            update(Fakt).where(Fakt.tekst == f"{reszta}.").values(utworzono=datetime.now(UTC) - timedelta(days=3))
        )
    wszystkie = {f.id: True for f in pamiec.fakty(KANAL)}
    zapis = []
    w = ucz(KANAL, model(odp(prosby=[prosba(nie)], wpisy=wszystkie), zapis=zapis), f"[UOLA] {nie}")
    assert "<z_tej_rozmowy>" not in zapis[0] and w.usuniete == () and len(teksty(KANAL)) == 3
    ucz(APLIKACJA, model(odp(prosby=[prosba(nie)], wpisy=wszystkie)), f"[Ty] {nie}", zrodlo=Zrodlo("aplikacja"))
    assert z_ekranu.id in {f.id for f in pamiec.fakty(KANAL)}


def test_usuniety_wpis_oddaje_miejsce_temu_co_zastapil(j):
    tajne, reszta, nie, _ = j
    stary = pamiec.zapisz_fakt(KANAL, reszta, temat="wspólny temat")
    w = ucz(KANAL, model(odp(poz(tajne, temat="wspólny temat"))), f"[UOLA] {tajne}.")
    assert w.zapisane[0].zastapil == (stary.id,)
    m = model(odp(prosby=[prosba(nie, tajne)], wpisy={w.zapisane[0].id: True}))
    ucz(KANAL, m, f"[UOLA] {nie}", tlo=f"[UOLA] {tajne}.")
    assert teksty(KANAL) == {reszta}


def test_dlugi_watek_dalej_pokazuje_prosbe_z_poczatku(j):
    _, reszta, nie, _ = j
    tlo = f"[UOLA] {nie}\n" + "\n".join(f"[Kamil] {'odpowiedź ' * 60}\n[UOLA] dalej {i}" for i in range(40))
    zapis = []
    ucz(KANAL, model(odp(), zapis=zapis), f"[UOLA] {reszta}.", tlo=tlo)
    assert nie in zapis[0] and len(zapis[0]) < 15000
    assert nie in pw.slowa_ludzi(tlo) and "[Kamil]" not in pw.slowa_ludzi(tlo)[:300]


def test_przed_wygasnieciem_prosba_z_innej_czesci_watku(j):
    tajne, reszta, nie, _ = j
    m = Miejsce("slack", "T1", "C1", "7.0")
    wiadomosci = [f"{tajne}. {reszta}.", *["bla " * 700] * 4, nie]
    with sesja() as s:
        dziennik.prowadz(s, m, "UOLA", zamkniety=False)
        for i, t in enumerate(wiadomosci):
            dziennik.dopisz(
                s, Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, f"{i}.0", "UOLA", t), m.watek
            )
    zapis = []

    def udawany(system, tresc):
        zapis.append(tresc)
        nowe = tresc.split("NOWE wiadomości ludzi:")[1]
        nr = {f.tekst: f.id for f in pamiec.fakty(KANAL)}
        return odp(
            *([poz(tajne), poz(reszta)] if tajne in nowe else []),
            prosby=[prosba(nie, tajne)] if nie in nowe else [],
            wpisy={i: nie in nowe and t == f"{tajne}." for t, i in nr.items()},
        )

    assert pw.przenies_przed_wygasnieciem(m, model=udawany)
    assert len(zapis) > 1 and teksty(KANAL) == {f"{reszta}."}


def test_pamiec_nie_przeczy_temu_co_kamil_powiedzial(j):
    """Osoba przeczytała „nic z tego nie zapisuję”, więc sprawdzenie po odpowiedzi nie dopisuje reszty po cichu."""
    tajne, reszta, nie, _ = j
    zapis = []
    m = model(
        odp(poz(tajne, True), poz(reszta, kamil_obiecal_nie_zapisac=True), prosby=[prosba(nie, tajne)]), zapis=zapis
    )
    w = ucz(KANAL, m, f"[UOLA] {nie} {tajne}. {reszta}.", odpowiedz="Nic z tego nie zapisuję.")
    assert "<odpowiedz_kamila>\nNic z tego nie zapisuję.\n</odpowiedz_kamila>" in zapis[0]
    assert teksty(KANAL) == set() and (f"{reszta}.", pw.OBIECANE) in w.odrzucone
    # Bez takiej obietnicy reszta uczy się dalej normalnie.
    ucz(KANAL, model(odp(poz(reszta, kamil_obiecal_nie_zapisac=False))), f"[UOLA] {reszta}.", odpowiedz="Jasne.")
    assert teksty(KANAL) == {f"{reszta}."}


def test_przed_wygasnieciem_tez_widac_odpowiedz_kamila(j):
    tajne, reszta, nie, _ = j
    m = Miejsce("slack", "T1", "C1", "8.0")
    with sesja() as s:
        dziennik.prowadz(s, m, "UOLA", zamkniety=False)
        zd = Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, "1.0", "UOLA", f"{nie} {reszta}.")
        dziennik.dopisz(s, zd, m.watek)
        moja = Zdarzenie(
            m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, "2.0", None, "Nic z tego nie zapisuję."
        )
        dziennik.dopisz(s, replace(moja, od_kamila=True), m.watek)
    zapis = []
    udawany = model(odp(poz(reszta, kamil_obiecal_nie_zapisac=True)), zapis=zapis)
    assert pw.przenies_przed_wygasnieciem(m, model=udawany)
    assert "Nic z tego nie zapisuję." in zapis[0] and teksty(KANAL) == set()


@pytest.mark.parametrize("przeglad", [False, True], ids=["zlecenie", "przegląd"])
def test_narzedzia_pamieci_pytaja_o_zgode(j, przeglad):
    tajne, reszta, _, _ = j

    def zapisz(**a):
        token, p = narzedzia.otworz(KANAL, slowa=(tajne,), przeglad=przeglad)
        try:
            return narzedzia.wywolaj(p, "pamiec_zapisz", a)
        finally:
            narzedzia.zamknij(token)

    wynik, blad = zapisz(tekst=tajne, nie_zapamietywac=True)
    assert not blad and wynik.startswith("Nie zapisano") and teksty(KANAL) == set()
    wynik, blad = zapisz(tekst=reszta)
    # Przegląd w tle nie ma kto poprawić, więc musi odpowiedzieć; w rozmowie zapis widać od razu pod odpowiedzią.
    assert blad is przeglad and (teksty(KANAL) == set()) is przeglad
    assert not przeglad or "nie_zapamietywac" in wynik
    zapisz(tekst=reszta, nie_zapamietywac=False, tylko_to_polecenie=False)
    assert teksty(KANAL) == {reszta}


def test_kazde_narzedzie_zapisujace_wiedze_ma_to_pytanie():
    maja = {n.nazwa for n in narzedzia.NARZEDZIA if narzedzia.NIE_CHCE in n.parametry}
    assert maja == {"pamiec_zapisz", "pamiec_lekcja", "pamiec_zmien", "procedura_zapisz", "pamiec_encja"}


def test_usuniecie_z_pamieci_dziala_mimo_prosby(j):
    f = pamiec.zapisz_fakt(KANAL, j[0])
    token, p = narzedzia.otworz(KANAL, slowa=(j[2],))
    try:
        assert not narzedzia.wywolaj(p, "pamiec_zmien", {"id": f.id, "nie_zapamietywac": True})[1]
    finally:
        narzedzia.zamknij(token)
    assert teksty(KANAL) == set()
