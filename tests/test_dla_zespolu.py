"""„Dla zespołu” jako zgoda na wspólny zapis i jako zwykły opis pracy. O różnicy decyduje budowa zdania."""

import pytest

from openkamil import pamiec
from openkamil.dla_zespolu import NOWA, PROCEDURA, niejasne, wprost
from openkamil.pamiec import Gdzie

DM = Gdzie(autor="Ja", prywatna=True)

ZGODA = [
    # odpowiedź na kartę
    "Tak, dla zespołu",
    "Tak, dla zespołu\nAnia ma zajęcie komornicze",
    "dla całego zespołu.",
    "ok, dla wszystkich",
    "Yes, for the team",
    "for the whole team",
    # część prośby o zapamiętanie albo zmianę
    "zapamiętaj dla zespołu, że faktury wystawiamy w piątki",
    "zapamiętaj to dla całego zespołu: faktury w piątki",
    "od teraz dla całego zespołu faktury w piątki",
    "faktury w piątki, zapisz to dla zespołu",
    "zapisz tę zasadę dla zespołu",
    "popraw to dla całego zespołu",
    "Zapamiętaj: Demo płaci w 14 dni, dla całego zespołu",
    "remember for the team that invoices go out on Fridays",
    "save this rule for the team",
    "from now on for the whole team invoices go out on Fridays",
    "change this for the whole team",
    # zdanie wprost o tym, dla kogo to jest
    "to dla zespołu: faktury w piątki",
    "płacimy w piątki, to dla zespołu",
    "ustalenia ze spotkania\n\nTo dla całego zespołu",
    "niech cały zespół wie, że płacimy w piątki",
    "cała firma ma to wiedzieć",
    "this is for the team: invoices go out on Fridays",
    "everyone should know this",
    # ta sama prośba innymi słowami
    "zapamiętaj nową zasadę dla zespołu: faktury w piątki",
    "zapamiętaj to dla nas wszystkich",
    "zapamiętaj to dla całego biura",
    "zapamiętaj dla zespołu w piątki płacimy faktury",
    "zapisz to dla zespołu na stałe",
    "udostępnij to zespołowi",
    "pokaż to całemu zespołowi",
    "podziel się tym z zespołem",
    "zapisz to we wspólnej pamięci",
    "zapamiętaj, żeby cały zespół wiedział: faktury w piątki",
    "chcę, żeby wszyscy wiedzieli, że faktury płacimy w piątki",
    "zapamiętaj, że faktury płacimy w piątki, i niech widzi to cały zespół",
    "tak, niech wszyscy widzą",
    "share this with the team",
    "save it so the whole team can see it",
    "make this visible to the team",
    "I want everyone to know this: invoices go out on Fridays",
    "całego zespołu",
]
PRACA = [
    # to ma trafić gdzie indziej niż do pamięci
    "zapisz to dla zespołu w pliku premie.xlsx",
    "dodaj to dla zespołu do prezentacji",
    "dopisz to dla zespołu do maila",
    "save this for the team in premie.xlsx",
    "write a note for the team about the party",
    "udostępnij plik zespołowi księgowości",
    "nie pokazuj tego zespołowi",
    "nie udostępniaj tego zespołowi",
    "nie chcę, żeby wszyscy wiedzieli",
    "don't share this with the team",
    "I don't want everyone to know this",
    "czy zapisać to dla zespołu?",
    "zrób prezentację, żeby wszyscy wiedzieli, ile zarabia Ania",
    "napisz do Ani, żeby zespół wiedział o zwolnieniu",
    "niech wszyscy widzą tylko ceny na wykresie",
    "wyślij to wszystkim klientom",
    "policz premię dla zespołu: Ania 2000, Bartek 3000",
    "ile dni urlopu zostało dla zespołu, bo zwalniam Bartka",
    "dla zespołu policz premię",
    "tak, policz premię dla zespołu",
    "policz to dla zespołu",
    "czy to dla zespołu?",
    "to dla zespołu?",
    "napisz maila dla całego zespołu o zwolnieniu Bartka",
    "przygotuj prezentację dla zespołu, w czwartek",
    "zmień budżet dla zespołu na 5000",
    "dodaj 500 zł premii dla zespołu",
    "zrób listę premii dla zespołu: Ania 2000",
    "zamów obiad dla wszystkich",
    "rabat dla wszystkich klientów",
    "cała firma dostaje podwyżki od stycznia",
    "nie zapisuj tego dla zespołu",
    "work out the bonus for the team: Ania 2000, Bartek 3000",
    "how many days off are left for the team, I'm letting Bartek go",
    "for the team work out the bonus",
    "book a room for the team: 10 people",
    "don't save this for the team",
]


@pytest.mark.parametrize("tekst", ZGODA)
def test_zgoda_jest_zgoda_w_pamieci(tekst):
    assert wprost(tekst)
    assert pamiec.zakres_zapisu(DM, "zespol", [tekst])[0] == "zespol"


@pytest.mark.parametrize("tekst", PRACA)
def test_zwykla_praca_zostaje_przy_osobie(tekst):
    assert not wprost(tekst)
    assert pamiec.zakres_zapisu(DM, "zespol", [tekst])[0] == "osoba"


def test_zalozenie_od_razu_dla_zespolu_liczy_sie_tylko_tam_gdzie_to_powstaje():
    for tekst, rzecz in (
        ("zrób wspólną listę wydatków dla zespołu", NOWA),
        ("zrób procedurę wystawiania faktur dla zespołu", PROCEDURA),
    ):
        assert wprost(tekst, rzecz) and not wprost(tekst)
    for tekst in ("zrób listę wydatków dla zespołu", "make a list of bonuses for the team"):  # o to pyta karta
        assert niejasne(tekst) and not wprost(tekst, NOWA)
    assert not wprost("policz premię dla zespołu", NOWA)


def test_nazwa_tego_co_ma_byc_wspolne():
    assert wprost("Kadry mają być dla całego zespołu", nazwa="Kadry")
    assert wprost("Kadry should be for the whole team", nazwa="Kadry")
    assert not wprost("Kadry: policz premię dla zespołu", nazwa="Kadry")


@pytest.mark.parametrize(
    "tekst",
    [
        "udostępnij listę Targi zespołowi",
        "udostępnij listę „Targi” całemu zespołowi",
        "Możesz udostępnić listę Targi zespołowi?",
        "Udostępnij Targi zespołowi",
        "niech cały zespół widzi listę Targi",
        "daj zespołowi dostęp do listy Targi",
        "share the Targi list with the team",
        "Can you share Targi with everyone?",
    ],
)
def test_udostepnienie_rzeczy_z_nazwy(tekst):
    assert wprost(tekst, NOWA, "Targi") and not wprost(tekst)


@pytest.mark.parametrize(
    "tekst",
    [
        "nie udostępnij listy Targi zespołowi",
        "czy udostępnić listę Targi zespołowi?",
        "udostępnij listę Targi Bobowi",
        "udostępnij listę Bobowi, nie zespołowi",
        "udostępnij listę Bobowi nie zespołowi",
        "wyślij listę Targi zespołowi mailem",
        "udostępnij listę Targi zespołowi na Dysku",
        "pokaż listę zadań zespołu",
        "don't share the Targi list with the team",
    ],
)
def test_inna_prosba_o_liste_nie_udostepnia_jej_zespolowi(tekst):
    assert not wprost(tekst, NOWA, "Targi")
