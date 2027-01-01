"""„Nie, zawsze pytaj” przy jednej rzeczy cofa zgodę tylko na nią. Gdy nie widać, o którą sprawę chodzi, nie działa żadna,
dopóki osoba nie odpowie: Kamil mówi, co przestało działać, a wskazane zgody wracają takie same."""

import pytest
from sqlalchemy import delete

from openkamil import narzedzia, pytania, rutyny, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.zgody import KAZDY, SLACK_WPIS, Dzialanie, Przycisk
from tests.test_cofniecie_tematu import JAN, KANAL, aktywne, baza, grupa, zadanie  # noqa: F401

ZADANIA = {
    "parking": "napisz tu, czy parking pod biurem jest wolny",
    "kawa": "napisz tu, że kawa w kuchni jest gotowa",
    "okna": "napisz tu, żeby zamknąć okna w sali",
    "drukarka": "napisz tu, ile tuszu ma drukarka",
}
KWIATY = "napisz na <#C0SOCIAL001> „kwiaty w holu podlane” i od jutra rób to codziennie o 9:20"
CZY_KWIATY = "Czy wpis „kwiaty w holu podlane” ma iść codziennie o 9:20 bez pytania?"


@pytest.fixture
def zgody4(baza, monkeypatch):  # noqa: F811
    monkeypatch.setattr(slack_wpis, "czytelny", lambda kto, t: t.replace("<#C0SOCIAL001>", "#social"))
    with sesja() as s:
        s.execute(delete(ZlecenieWKolejce))
    return {n: zadanie(n, t) for n, t in ZADANIA.items()}  # nazwa -> (numer zadania, numer zgody)


def wiadomosc(*slowa, watek=None, rutyna=None, zadanie="", zrodlo="rozmowa"):
    with sesja() as s:
        w = ZlecenieWKolejce(
            kanal="slack", zespol="T1", rozmowa="D1", watek="", wiadomosc="", zlecajacy="U1", dane="{}", zrodlo=zrodlo,
            rutyna_id=rutyna,
        )  # fmt: skip
        s.add(w)
        s.flush()
        w.watek, w.wiadomosc = watek or f"{w.id}.1", f"{w.id}.1"
        nr, m = f"z{w.id}-{w.utworzono:%m%d%H%M%S}", Miejsce("slack", "T1", "D1", w.watek)
    g = Gdzie("wlasciciel", "slack:T1", autor="U1")
    return narzedzia.otworz(g, kto=JAN, miejsce=m, slowa=slowa, zlecenie=nr, zadanie=zadanie)[1]


def po_pytaniu(pytanie, odpowiedz, zlecenie):
    """Odpowiedź wpisana pod kartą z pytaniem: praca dostaje ją razem ze zleceniem, przy którym Kamil pytał."""
    tekst = f"{pytania.NAGLOWEK}\n- {pytanie} → {odpowiedz}\n\nZlecenie: {zlecenie}"
    return wiadomosc(f"{odpowiedz}\n{zlecenie}", watek="77.1", zadanie=tekst)


def numery(z, *nazwy):
    return {z[n][1] for n in nazwy or z}


def ocena(p, tresc="x", rutyna=None):
    return narzedzia._decyzja(p, Dzialanie(JAN, SLACK_WPIS, (KANAL,), tresc, tytul="Wpis", rutyna=rutyna), 1)


def cofnij(p, **a):
    wynik, blad = narzedzia.wywolaj(p, "zgoda_cofnij", a)
    assert not blad, wynik
    return wynik if isinstance(wynik, str) else wynik[0]


# --- odmowa przy nowej rzeczy -----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("pytanie", "odpowiedz", "zlecenie"),
    [
        (CZY_KWIATY, "Nie, zawsze pytaj.", KWIATY),
        (CZY_KWIATY, "Nie, zawsze pytaj. Od dziś, o 9:24", "zapytaj mnie na karcie, czy wpis „kwiaty w holu podlane” "
         "na <#C0SOCIAL001> ma iść codziennie o 9:20 bez pytania"),
        ("Czy przypomnienie o fakturach ma wychodzić samo?", "Nie, zawsze mnie pytaj",
         "co poniedziałek przypominaj na <#C0SOCIAL001> o fakturach"),
        (CZY_KWIATY, "Nie, pytaj mnie za każdym razem", KWIATY),
        (CZY_KWIATY, "Nie, od teraz pytaj mnie przed każdym wpisem", KWIATY),
        ("Should the post “flowers watered” go out daily without asking?", "No, always ask me first",
         "post “flowers watered” to <#C0SOCIAL001> daily at 9:20"),
        ("Do you want “invoice reminder” sent every Monday automatically?", "No. Ask me every time",
         "every Monday post “invoice reminder” to <#C0SOCIAL001>"),
    ],
)  # fmt: skip
def test_odmowa_przy_nowej_rzeczy_nie_rusza_innych_zadan(zgody4, pytanie, odpowiedz, zlecenie):
    p = po_pytaniu(pytanie, odpowiedz, zlecenie)
    assert aktywne() == numery(zgody4) and p.cofniete_zgody == []
    assert not any(rutyny.bez_slow(nr) for nr, _ in zgody4.values())
    assert "zgody nie ma" in p.nota_zgod and "zgoda_cofnij" in p.nota_zgod
    for nazwa, (_, nr) in zgody4.items():  # człowiek ma czym wskazać właściwą
        assert f"nr {nr}:" in p.nota_zgod and f"(zadanie „{nazwa}”)" in p.nota_zgod


def test_po_odmowie_nowa_rzecz_idzie_na_karte_takze_przy_szerokiej_zgodzie(zgody4):
    zgody.udziel(Dzialanie(JAN, SLACK_WPIS, (KAZDY,)), Przycisk(JAN))
    p = po_pytaniu(CZY_KWIATY, "Nie, zawsze pytaj.", KWIATY)
    assert not ocena(p, "Kwiaty w holu podlane").sam and not ocena(p, "Dziś zebranie o dziesiątej").sam
    assert len(aktywne()) == 5


def test_zgoda_na_kanal_zostaje_ale_o_odrzucona_rzecz_pyta(zgody4):
    szeroka = zgody.udziel(Dzialanie(JAN, SLACK_WPIS, (KANAL,), "x"), Przycisk(JAN)).id
    po_pytaniu(CZY_KWIATY, "Nie, zawsze pytaj.", KWIATY)
    assert szeroka in aktywne()
    nowa = wiadomosc("cześć")
    assert not ocena(nowa, "Kwiaty w holu podlane").sam
    assert ocena(nowa, "Dziś zebranie o dziesiątej").sam


# --- odmowa w sprawie, na którą zgoda jest -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("pytanie", "odpowiedz"),
    [
        ("Czy wpis o wolnym parkingu ma dalej iść bez pytania?", "Nie, zawsze pytaj."),
        ("Czy „parking pod biurem” ma iść codziennie bez pytania?", "Nie. Od teraz mnie pytaj"),
        ("Should the parking post keep going out without asking?", "No, always ask me first"),
    ],
)
def test_odpowiedz_na_pytanie_cofa_sprawe_z_pytania(zgody4, pytanie, odpowiedz):
    p = po_pytaniu(pytanie, odpowiedz, "co z tym zadaniem?")
    assert aktywne() == numery(zgody4, "kawa", "okna", "drukarka")
    assert "(zadanie „parking”)" in " ".join(p.cofniete_zgody)
    assert rutyny.bez_slow(zgody4["parking"][0]) and not rutyny.bez_slow(zgody4["kawa"][0])


NIEJASNE = [
    "Nie, zawsze pytaj",
    "od teraz pytaj mnie o to",
    "Cofam zgodę",
    "Nie rób tego bez pytania",
    "No, always ask me",
]


@pytest.mark.parametrize("tekst", NIEJASNE)
def test_niejasna_odmowa_zatrzymuje_wszystkie_takze_pozniej(zgody4, tekst):
    p = wiadomosc(tekst)
    assert aktywne() == set() and len(p.cofniete_zgody) == 4
    assert all(f"nr {nr}:" in p.nota_zgod for _, nr in zgody4.values())
    assert "zapytaj, co przywrócić" in p.nota_zgod and "numerami zgód w wroca" in p.nota_zgod
    for praca in (p, wiadomosc("cześć")):
        assert not any(ocena(praca, rutyna=str(nr)).sam for nr, _ in zgody4.values())


@pytest.mark.parametrize(
    "odpowiedz", ["tylko parking ma iść sam", "cofnij tylko kawę, okna i drukarkę", "the parking one is fine"]
)
def test_odpowiedz_przywraca_te_sama_zgode(zgody4, odpowiedz):
    wiadomosc("Cofam zgodę")
    p = wiadomosc(odpowiedz)
    nr = zgody4["parking"][1]
    assert f"zgoda nr {nr}:" in p.nota_zgod
    wynik = cofnij(p, cytat=odpowiedz, wroca=[nr])
    assert "Znowu działa bez pytania" in wynik and "Dalej pytasz o:" in wynik and "kawa" in wynik
    assert aktywne() == {nr} and ocena(wiadomosc("cześć"), rutyna=str(zgody4["parking"][0])).sam
    assert not rutyny.bez_slow(zgody4["parking"][0]) and rutyny.bez_slow(zgody4["kawa"][0])
    assert "wroca (" not in wiadomosc("co słychać?").nota_zgod  # odpowiedź już padła


@pytest.mark.parametrize(
    "slowa",
    [
        "dzięki", "zrób tabelę o parkingu", "usuń stare pliki", "możesz zrobić tabelę", "the table is fine",
        "remove the old file", "parking jest płatny", "chodziło mi tylko o tabelę",
    ],
)  # fmt: skip
def test_slowa_o_czyms_innym_nie_przywracaja_zgody_bez_karty(zgody4, slowa):
    """Numer podaje model, więc o tym, że zgoda wraca, mają mówić słowa osoby."""
    wiadomosc("Cofam zgodę")
    wynik = cofnij(wiadomosc(slowa), cytat=slowa, wroca=[zgody4["parking"][1]])
    assert "stoi karta" in wynik and aktywne() == set()


def test_zadanie_na_samych_slowach_staje_i_wraca(zgody4):
    nr, z = zgody4["kawa"]
    with sesja() as s:
        s.execute(delete(zgody.ZgodaStala).where(zgody.ZgodaStala.id == z))
    rutyny.ogranicz_slowa(nr, ["C0INNY0001"])
    wiadomosc("Nie, zawsze pytaj")
    assert rutyny.KAZDE_MIEJSCE in rutyny.bez_slow(nr)
    p = wiadomosc("kawa może iść sama")
    assert f"stałe zadanie nr {nr} „kawa”" in p.nota_zgod
    cofnij(p, cytat="kawa może iść sama", wroca_zadania=[nr])
    assert rutyny.bez_slow(nr) == {"c0inny0001"} and aktywne() == set()  # wcześniejsze ograniczenie zostało


def test_nic_nie_wraca_bez_odpowiedzi_osoby(zgody4):
    nr = zgody4["parking"][1]
    p = wiadomosc("Nie, zawsze pytaj")
    for cytat in ("Nie, zawsze pytaj", "przywróć parking"):  # ta sama odmowa i słowa, których osoba nie napisała
        assert narzedzia.wywolaj(p, "zgoda_cofnij", {"cytat": cytat, "wroca": [nr]})[1]
    p = wiadomosc("Nie, zawsze pytaj")  # to samo jeszcze raz w następnej wiadomości
    assert narzedzia.wywolaj(p, "zgoda_cofnij", {"cytat": "zawsze pytaj", "wroca": [nr]})[1]
    assert aktywne() == set()


def test_zgoda_cofnieta_wprost_nie_wraca(zgody4):
    kawa, okna = zgody4["kawa"][1], zgody4["okna"][1]
    assert zgody.cofnij(kawa, JAN)
    wiadomosc("Cofam zgodę")
    p = wiadomosc("kawa i okna mogą iść same")
    wynik, blad = narzedzia.wywolaj(p, "zgoda_cofnij", {"cytat": "kawa i okna", "wroca": [kawa, okna]})
    assert blad and f"nr {kawa}" in str(wynik) and aktywne() == set()
    cofnij(p, cytat="kawa i okna", wroca=[okna])
    assert aktywne() == {okna}


def test_nazwany_rodzaj_nie_rusza_innych(zgody4):
    wiadomosc("Nie, pytaj mnie przed każdym mailem")
    assert aktywne() == numery(zgody4)


def test_niejasna_odmowa_w_trakcie_pracy_i_odpowiedz(zgody4):
    p = wiadomosc("sprawdź pogodę")
    nota = narzedzia.nowe_slowa(p, ["Nie, zawsze pytaj"])
    assert "zgoda_cofnij" in nota and aktywne() == set()
    narzedzia.nowe_slowa(p, ["chodziło mi tylko o okna"])
    cofnij(p, cytat="chodziło mi tylko o okna", wroca=[zgody4[n][1] for n in ("parking", "kawa", "drukarka")])
    assert aktywne() == numery(zgody4, "parking", "kawa", "drukarka")
    assert ocena(p, rutyna=str(zgody4["kawa"][0])).sam and not ocena(p, rutyna=str(zgody4["okna"][0])).sam


# --- wszystko znaczy wszystko -----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tekst",
    [
        "od teraz pytaj mnie o wszystko",
        "Nie, pytaj mnie o wszystko",
        "nic nie wysyłaj bez pytania",
        "from now on ask me before you post anything",
        "No, from now on ask me about everything",
        "od teraz pytaj mnie przed wysłaniem",
        "od teraz pytaj mnie przed każdym wpisem",
    ],
)
def test_prosba_o_wszystko_cofa_wszystkie(zgody4, tekst):
    wiadomosc(tekst)
    assert aktywne() == set()
    assert all(rutyny.bez_slow(nr) for nr, _ in zgody4.values())


# --- narzędzie --------------------------------------------------------------------------------------------------------
def test_narzedzie_bez_numerow_przy_kilku_zgodach_zatrzymuje_wszystkie(zgody4):
    p = wiadomosc("Frag mich ab jetzt immer vorher")
    wynik = cofnij(p, cytat="Frag mich ab jetzt immer vorher")
    assert all(f"nr {nr}:" in wynik for _, nr in zgody4.values()) and "co przywrócić" in wynik
    assert aktywne() == set() and not ocena(p, rutyna=str(zgody4["kawa"][0])).sam
    nr = zgody4["kawa"][1]
    p2 = wiadomosc("Kaffee darf weiter")
    cofnij(p2, cytat="Kaffee darf weiter", wroca=[nr])
    assert aktywne() == {nr}


def test_narzedzie_cofa_wskazane_zadanie_albo_wszystkie(zgody4):
    p = wiadomosc("Frag mich ab jetzt immer vorher")
    cofnij(p, cytat="Frag mich ab jetzt immer vorher", zadania=[zgody4["okna"][0]])
    assert aktywne() == numery(zgody4, "parking", "kawa", "drukarka")
    cofnij(p, cytat="Frag mich ab jetzt immer vorher", wszystkie=True)
    assert aktywne() == set()


def test_narzedzie_przyjmuje_odpowiedz_z_przycisku_na_karcie(zgody4):
    klik = "Nie, pokazuj mi każdy wpis przed wysłaniem"
    tekst = f"{pytania.NAGLOWEK}\n- Czy wpis o kawie ma iść sam? → {klik}\n\nZlecenie: co z kawą?"
    p = wiadomosc("co z kawą?", watek="77.1", zadanie=tekst)
    cofnij(p, cytat=klik, numery=[zgody4["kawa"][1]])
    assert aktywne() == numery(zgody4, "parking", "okna", "drukarka")


def test_zgoda_na_nazwana_rzecz_poza_zadaniami(zgody4):
    menu = grupa("wpisy o menu")
    wiadomosc("Nie, zawsze pytaj", "wpisy o menu na <#C0SOCIAL001> wrzucaj od teraz bez pytania mnie", watek="61.1")
    assert aktywne() == numery(zgody4) and menu not in aktywne()
