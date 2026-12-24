"""„Tylko do mojego wglądu” wygrywa z „dla zespołu”, a sama „lista premii dla zespołu” pyta kartą. Dane fikcyjne."""

import pytest
from sqlalchemy import delete

from openkamil import dla_zespolu, listy, pamiec, pytania, szkice, zastrzezenie
from openkamil.db import sesja
from openkamil.db.modele import Lista, Szkic
from openkamil.pamiec import BladPamieci
from tests.test_listy import DM, JAN, KANAL, OLA, OLA_DM, baza, nazwy, praca, reklamacje, uzyj  # noqa: F401

OSOBA = OLA_DM.osoba
APLIKACJA = pamiec.Gdzie()

ZASTRZEZONE = [
    "start a shared team list of raises, don’t share it with anyone",
    "zaloz liste premii dla zespolu, ale tylko do mojego wgladu",
    "zrob liste podwyzek dla zespolu, nikomu nie pokazuj",
    "make a list of bonuses for the team, only I should see it",
    "start a list of layoffs for the team, keep it private",
    "Załóż listę zwolnień dla zespołu. Nie pokazuj jej Kasi",
    "lista premii dla zespołu: Kasia 1800, Tomek 1500, nikomu nie mów",
    "lista premii dla zespołu:\nKasia 1800\nTomek 1500\ntylko dla mnie",
]
# Wyraźna prośba o zespół i zastrzeżenie naraz: rzecz jest prywatna, ale nie wiadomo, o co chodziło, więc pyta karta.
SPRZECZNE = [
    "czy możesz zrobić wspólną listę zespołu, tylko do mojego wglądu?",
    "załóż wspólną listę zespołu. Zespół ma jej nie widzieć",
    "start a shared team list. Only managers can see it",
]
NIEJASNE = [
    "Lista premii dla zespołu: Kasia 1800, Tomek 1500",
    "list of bonuses for the team: Kate 1800",
    "zrób listę wydatków dla zespołu",
    "make an expense list for the team",
]


@pytest.fixture(autouse=True)
def czysto(baza):  # noqa: F811
    with sesja() as s:
        s.execute(delete(Szkic))
        s.execute(delete(Lista))


def zaloz(g, *slowa, zakres=None, **k):
    return uzyj(praca(g, DM, *slowa, **k), "lista_zaloz", nazwa="Premie", kolumny=["Kto"], zakres=zakres)


@pytest.mark.parametrize("prosba", ZASTRZEZONE)
@pytest.mark.parametrize("zakres", [None, "zespol", "osoba"])
def test_zastrzezenie_daje_liste_prywatna_bez_karty(prosba, zakres):
    t = zaloz(OLA_DM, prosba, zakres=zakres)
    uzyj(praca(OLA_DM, DM, prosba), "lista_zmien", lista="Premie", dla_zespolu=True)
    assert nazwy(JAN) == [] and nazwy(OLA_DM, DM) == ["Premie"] and szkice.czekajace(OSOBA) == []
    assert "zastrzegła" in t and "kto ją widzi" in t and "dla_zespolu" not in t


@pytest.mark.parametrize("prosba", [*NIEJASNE, *SPRZECZNE])
@pytest.mark.parametrize("zakres", [None, "zespol", "osoba"])
def test_lista_czegos_dla_zespolu_jest_prywatna_i_pyta_karta(prosba, zakres):
    assert "wystarczy kliknąć" in zaloz(OLA_DM, prosba, zakres=zakres)
    assert nazwy(JAN) == [] and nazwy(OLA_DM, DM) == ["Premie"] and len(szkice.czekajace(OSOBA)) == 1


def test_brak_zakresu_w_rozmowie_prywatnej_to_lista_osoby():
    assert "dla_zespolu" in zaloz(OLA_DM, "prowadź mi listę wydatków")
    assert nazwy(JAN) == [] and szkice.czekajace(OSOBA) == []


def test_nowsza_zgoda_znosi_zastrzezenie_a_klikniecie_wygrywa_z_oboma():
    zaloz(OLA_DM, ZASTRZEZONE[0])
    slowa = ("udostępnij tę listę zespołowi", ZASTRZEZONE[0])
    uzyj(praca(OLA_DM, DM, *slowa), "lista_zmien", lista="Premie", dla_zespolu=True)
    assert nazwy(JAN) == ["Premie"]


def test_na_otwartym_kanale_zastrzezona_lista_nie_powstaje_i_jest_droga_dalej():
    with pytest.raises(BladPamieci, match="rozmowie prywatnej"):
        zaloz(OLA, "zrób listę premii, tylko do mojego wglądu")
    assert nazwy(JAN) == []


TRESC = [
    "Załóż listę usterek: drukarka, nikt nie wie, czemu nie działa; okno w sali",
    "Załóż listę błędów: pracownicy nie widzą grafiku; logowanie nie działa",
    "make a bug list: 1. people cannot open the file 2. login slow",
    "Załóż listę awarii:\n- nikt nie widzi kamer\n- winda stoi",
    "załóż listę usterek\n1. ludzie nie mogą zobaczyć grafiku\n2. drzwi",
    "make a bug list 1. people cannot open the file 2. login slow",
    "Załóż listę usterek: nikt nie może wiedzieć, czemu winda stoi",
    "start a shared list of issues: guests can't see the menu, only staff can open the safe",
]
ZASTRZEZONE_W_TRESCI = [
    "Załóż listę premii dla zespołu: tylko do mojego wglądu",
    "Załóż listę premii dla zespołu: Ola 500, Jan 300, nikomu nie pokazuj",
    "Załóż listę premii dla zespołu:\n- Ola 500\n- Jan 300\n- nikomu nie pokazuj",
    "Załóż listę premii dla zespołu:\n- Ola 500\nludzie nie mogą widzieć tej listy",
    "zrób listę płac: nikt nie może jej widzieć",
    "make a bonus list for the team: Ann 500, only I should see it",
    "make a bonus list for the team: 1. Ann 500 2. Bob 300. people cannot see this list",
    "make a bonus list for the team: Ann 500, visible to managers only",
    "lista premii dla zespołu: Ola 500, tylko kierownicy mogą widzieć",
    "lista premii dla zespołu: Ola 500. Zespół nie może widzieć",
    "bonus list for the team: Ann 500, nobody should know",
    "lista premii dla zespołu: Kasia 1800, nikt poza mną nie może jej zobaczyć",
    "people cannot see this list",
]


@pytest.mark.parametrize("prosba", TRESC)
def test_tresc_listy_to_nie_zastrzezenie(prosba):
    assert listy.zakres(OLA, None, (prosba,)) == "zespol"


def test_lista_z_taka_trescia_powstaje_na_otwartym_kanale():
    for i, prosba in enumerate(TRESC):
        uzyj(praca(OLA, KANAL, prosba), "lista_zaloz", nazwa=f"Usterki {i}", kolumny=["Co"])
    assert len(nazwy(JAN)) == len(TRESC)


@pytest.mark.parametrize("prosba", ZASTRZEZONE_W_TRESCI)
def test_zastrzezenie_po_dwukropku_i_w_wyliczeniu_dalej_wygrywa(prosba):
    assert zastrzezenie.jest(prosba)
    assert zaloz(OLA_DM, prosba, zakres="zespol") and nazwy(JAN) == []


def test_wlasciciel_w_oknie_tez_moze_zastrzec():
    assert listy.zakres(APLIKACJA, "zespol", (ZASTRZEZONE[1],)) == "osoba"
    assert listy.zakres(APLIKACJA, "zespol", ("załóż wspólną listę zespołu",)) == "zespol"


@pytest.mark.parametrize("rzecz", ["", dla_zespolu.PROCEDURA])
@pytest.mark.parametrize(
    "prosba",
    [
        "zapamiętaj to dla zespołu, ale nikomu nie pokazuj",
        "zapisz procedurę zwolnień dla zespołu, tylko do mojego wglądu",
        "remember this for the team, but keep it private",
        "zapamiętaj: klient Nowak ma rabat 20%, nie mów nikomu",
    ],
)
def test_pamiec_i_procedury_tez_szanuja_zastrzezenie(rzecz, prosba):
    for g in (OLA_DM, OLA):
        z, uwaga = pamiec.zakres_zapisu(g, "zespol", [prosba], o_firmie=True, rzecz=rzecz)
        assert z == "osoba" and "tylko dla tej osoby" in uwaga


@pytest.mark.parametrize(
    "prosba",
    [
        "for my reference, remember for the team that invoices go out Friday",
        "only managers can see invoices, remember that for the team",
    ],
)
def test_zgoda_i_zastrzezenie_naraz_zapisuje_prywatnie_i_proponuje_udostepnienie(prosba):
    z, uwaga = pamiec.zakres_zapisu(OLA_DM, "zespol", [prosba])
    assert z == "osoba" and "zaproponuj udostępnienie" in uwaga
    assert pamiec.zakres_zapisu(OLA_DM, "zespol", ["tak, dla zespołu", prosba]) == ("zespol", None)


@pytest.mark.parametrize(
    "prosba",
    [
        "zapamiętaj dla zespołu, że ludzie nie wiedzą, gdzie jest parking",
        "zapamiętaj dla zespołu: kod do drzwi widzi tylko recepcja",
        "zapamiętaj dla zespołu, że tylko kierownicy widzą faktury",
        "zapisz dla zespołu: nikt nie wie, gdzie są klucze",
        "zapamiętaj, nie tylko dla mnie, dla całego zespołu: parking jest za biurem",
        "remember, not just for me but for the whole team: parking is behind the office",
    ],
)
def test_tresc_faktu_to_nie_zastrzezenie(prosba):
    assert pamiec.zakres_zapisu(OLA_DM, "zespol", [prosba]) == ("zespol", None)


def test_nie_tylko_dla_mnie_to_nie_prosba_o_schowanie_faktu():
    with pytest.raises(BladPamieci, match="nie widzę w słowach"):
        pamiec.tylko_dla_mnie(OLA_DM, 1, ["nie tylko dla mnie, dla całego zespołu"])


def test_zastrzezenie_sprzed_chwili_obowiazuje_do_nowszej_zgody():
    byla = "Nowak ma rabat 20%, nikomu nie mów"
    assert pamiec.zakres_zapisu(OLA_DM, "zespol", ["zapamiętaj to", byla], o_firmie=True)[0] == "osoba"
    assert pamiec.zakres_zapisu(OLA_DM, "zespol", ["zapamiętaj to dla zespołu", byla])[0] == "zespol"


@pytest.mark.parametrize(
    "slowa",
    [
        ["dopisz do reklamacji Nowaka, ale tylko do mojego wglądu"],
        ["dopisz do reklamacji premię Kasi, nikomu nie pokazuj"],
        ["add Kate's bonus to the list, only I should see it"],
        ["i jeszcze Kowalska 120 zł, keep it private", "dopisz do reklamacji Nowaka"],
    ],
)
def test_zastrzezona_rzecz_nie_trafia_na_wspolna_liste(slowa):
    reklamacje()
    with pytest.raises(BladPamieci, match="nie wskazała"):
        uzyj(praca(OLA_DM, DM, *slowa), "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Nowak"}])


def test_zastrzezenie_w_stalym_zadaniu_dotyczy_calego_zadania():
    reklamacje()
    p = praca(OLA_DM, DM, rutyna=7, zadanie="Dopisz premie z poczty do listy Reklamacje. Nikomu nie pokazuj.")
    with pytest.raises(BladPamieci, match="nie wskazała"):
        uzyj(p, "lista_zapisz", lista="Reklamacje", wiersze=[{"Klient": "Nowak"}])


def test_klikniecie_po_zastrzezeniu_wskazuje_liste():
    pytanie = pytania.Pytanie("Kto ma widzieć listę Premie?", ("Cały zespół", "Tylko ja"))
    a = pytania.Ankieta("a", (pytanie,), "slack:T1:UOLA", OSOBA, 0.0, ["Cały zespół"], zadanie="x")
    zaloz(OLA_DM, ZASTRZEZONE[0], zadanie=pytania.polecenie_wznowienia(a))
    assert nazwy(JAN) == ["Premie"]


@pytest.mark.parametrize(
    "tekst",
    [
        "lista premii dla zespołu: Kasia 1800, Tomek 1500, nikomu nie mów",
        "lista premii dla zespołu:\nKasia 1800\ntylko dla mnie",
        "zrób listę dla zespołu, tak żebym widział ją tylko ja",
        "zrób listę dla zespołu, zespół ma jej nie widzieć",
        "zrób listę dla zespołu, nie chcę żeby ktoś to widział",
        "zrób listę dla zespołu, niech to zostanie między nami",
        "zrób listę dla zespołu, to poufne",
        "zrób listę dla zespołu, poufne",
        "zrób prywatną listę dla zespołu",
        "zrób listę dla zespołu, tylko kierownicy mają ją widzieć",
        "zrób listę dla zespołu, nie udostępniaj",
        "zrób listę dla zespołu, nikt poza mną nie może jej zobaczyć",
        "zrób listę dla zespołu, na razie widoczna tylko dla mnie",
        "czy możesz zrobić listę premii dla zespołu, tylko do mojego wglądu?",
        "list of raises for the team, just for me",
        "list of raises for the team, for my eyes only",
        "list of raises for the team, don't share it",
        "list of raises for the team, don't show it to anyone",
        "list of raises for the team, don’t tell the team",
        "list of raises for the team, nobody else should see it",
        "list of raises for the team, no one can see it",
        "list of raises for the team but the team shouldn't see it",
        "list of raises for the team, hide it from them",
        "list of raises for the team, it's confidential",
        "list of raises for the team, between you and me",
        "list of raises for the team, only visible to me",
        "list of raises for the team, I don't want anyone to know",
        "list of raises for the team, only managers can see it",
        "list of raises for the team, keep it to yourself",
        "make it a private list for the team",
        "zapamiętaj dla zespołu, ale nie mów nikomu",
        "nie dla zespołu",
        "zostaw to dla mnie",
        "to ma zostać między mną a tobą",
        "tylko dla moich oczu",
        "ani słowa nikomu",
        "zapamiętaj, że Nowak ma rabat 20%, tylko kierownicy mają o tym wiedzieć",
        "shared team list of raises: Kate 1800, nobody else can see it",
        "Załóż wspólną listę zespołu: Kasia 1800\nzespół ma jej nie widzieć",
        "dont show it to anyone",
        "the team shouldnt see it",
        "niech nikt tego nie widzi",
        "żeby zespół o tym nie wiedział",
        "nikt nie może tego zobaczyć",
    ],
)
def test_rozpoznaje_zastrzezenie(tekst):
    assert zastrzezenie.jest(tekst)


@pytest.mark.parametrize(
    "tekst",
    [
        "zaloz wspolna liste zespolu: awarie, kolumny co i gdzie",
        "start a shared team list: lost and found, columns item and place",
        "nie tylko dla mnie, dla całego zespołu",
        "zapamiętaj dla zespołu, że ludzie nie wiedzą, gdzie jest parking",
        "nikt nie wie, kto ma klucze",
        "zrób listę usterek, którą widzą wszyscy",
        "udostępnij to zespołowi, nie tylko dla mnie",
        "share it with the team, not just for me",
        "nie ma być prywatna, pokaż ją zespołowi",
        "it shouldn't be private, share it with the team",
        "udostępnij zespołowi, ale nie pokazuj klientom",
        "share it with the team but don't show it to customers",
        "wspólna lista zespołu: prywatne lekcje",
        "shared team list: private lessons",
        "wspólna lista zespołu „Tylko dla mnie”",
        "only the team should see this list",
        "tylko zespół ma ją widzieć",
        "lista widoczna tylko dla zespołu",
        "czy tylko ja to widzę?",
        "who can see it? is it only me?",
        "zapamiętaj dla zespołu: klient Nowak nie chce faktur papierowych",
        "zapamiętaj dla zespołu: ta wiadomość jest poufna i przeznaczona wyłącznie dla adresata",
        "remember for the team: this message is confidential",
        "remember for the team: this is a confidential email",
        "nowa reklamacja: Nowak, 230 zł",
        "start a shared team list of lost items, don't show prices",
        "wspólna lista zespołu, nie pokazuj kwot",
        "zapamiętaj dla zespołu: nikomu nie wysłaliśmy jeszcze faktury",
        "załóż wspólną listę zespołu: klucze, tylko biuro",
        "everyone should see the list",
        "niech każdy to widzi",
        "zapamiętaj dla zespołu: nie wysyłamy paczek w piątki",
        "remember for the team: we do not send parcels on Fridays",
        "dodaj do listy Nowaka, tylko on przyniósł zdjęcie",
        "",
    ],
)
def test_zwykle_zdania_nie_sa_zastrzezeniem(tekst):
    assert not zastrzezenie.jest(tekst)
