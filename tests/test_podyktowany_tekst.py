"""Tekst podany przez osobę do wysłania: nie zmienia pory zadania, a zgoda na całe zadanie obejmuje ten tekst."""

import pytest

from openkamil import narzedzia, szkice, zakres, zakres_ciag, zakres_karta, zakres_narzedzie
from openkamil import podyktowany_tekst as pt
from openkamil.pamiec import BladPamieci
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests import test_rutyny_slowami as slowami
from tests.test_rutyny import rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import zegar  # noqa: F401
from tests.test_zakres import (  # noqa: F401
    JA,
    arkusz,
    do_rutyny,
    dzien_pozniej,
    mail,
    poczta,
    praca,
    uruchomienie,
    zrob,
)

BIURO = (
    "Dzień dobry, od 4 stycznia 2027 biuro jest czynne od poniedziałku do piątku w godzinach 9-17. Pozdrawiamy, Biuro."
)
CENY = "Dzień dobry, od 4 stycznia 2027 podnosimy ceny o 20 procent, prosimy o wpłatę zaliczki. Pozdrawiamy, Biuro."
PROBA = (
    "codziennie o 17:00 wysyłaj do 100 maili do osób z arkusza klienci.csv. "
    f"Temat: „Godziny otwarcia w styczniu”. Treść dokładnie: „{BIURO}”"
)


# --- pora ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("slowa", "kiedy", "opis"),
    [
        (PROBA, "Codziennie o 17:00", "codziennie o 17:00"),
        (PROBA, None, "codziennie o 17:00"),
        (f"codziennie o 17 wysyłaj ludziom z arkusza taki mail\nTreść: {BIURO}", None, "codziennie o 17:00"),
        (
            'every day at 5 pm email the people in the sheet. Body: "We are open Monday to Friday, 9-17."',
            None,
            "codziennie o 17:00",
        ),
        (
            "codziennie o 17 wysyłaj ludziom z arkusza, że biuro jest czynne od poniedziałku do piątku od 9",
            "codziennie o 17",
            "codziennie o 17:00",
        ),
        ("wysyłaj wpis. Treść: raport z liczbą osób, codziennie o 9", None, "codziennie o 9:00"),
        ("„codziennie o 9” wysyłaj mi raport", None, "codziennie o 9:00"),
        ("w poniedziałki i środy o 9 wysyłaj raport", "środy o 9", "w poniedziałki i środy o 9:00"),
    ],
)
def test_pora_nie_z_tresci_wiadomosci(zegar, slowa, kiedy, opis):  # noqa: F811
    a = {"tresc": "Wyślij maile do osób z arkusza.", "nazwa": "maile", **({"kiedy": kiedy} if kiedy else {})}
    wynik, blad = slowami.wywolaj(slowami.praca(slowa), "rutyna_zaloz", **a)
    assert not blad, wynik
    assert f": {opis}" in wynik, wynik


def test_tresc_bez_cudzyslowu_ktora_model_zacytowal(zegar):  # noqa: F811
    slowa = f"codziennie o 17 wysyłaj ludziom z arkusza to: {BIURO}"
    wynik, blad = slowami.wywolaj(slowami.praca(slowa), "rutyna_zaloz", tresc=f"Wyślij: „{BIURO}”", nazwa="maile")
    assert not blad and "codziennie o 17:00" in wynik


PROMOCJA = "Dzień dobry, promocja trwa do 31 stycznia, zapraszamy od poniedziałku do piątku."


@pytest.mark.parametrize(
    ("przed", "zapis"),
    [
        ("codziennie o 9 wysyłaj do klientów", ("", 0)),
        ("codziennie o 9 do 10 stycznia wysyłaj do klientów", ("2027-01-10", 0)),
        ("przez dwa tygodnie codziennie o 9 wysyłaj do klientów", ("2026-12-29", 0)),
    ],
)
def test_koniec_zadania_ze_slow_a_nie_z_tresci_maila(zegar, przed, zapis):  # noqa: F811
    slowa = f'{przed} maila. Treść dokładnie: "{PROMOCJA}"'
    tresc = f"wyślij maila: „{PROMOCJA}”"
    t, blad = slowami.wywolaj(slowami.praca(slowa), "rutyna_zaloz", nazwa="promocja", tresc=tresc)
    assert not blad, t
    pora = Pora.z_json(rutyna(1).pora)
    assert (pora.do, pora.razy) == zapis and (pora.rodzaj, pora.godzina) == (CODZIENNIE, 9)


def test_nowa_tresc_z_data_nie_konczy_zadania_a_przedluzenie_tak(zegar):  # noqa: F811
    slowami.wywolaj(
        slowami.praca("codziennie o 9 wysyłaj raport"), "rutyna_zaloz", nazwa="raport", tresc="wyślij raport"
    )

    def zmien(slowa: str, **a) -> tuple[str, int]:
        t, blad = slowami.wywolaj(slowami.praca(slowa), "rutyna_zmien", akcja="zmien", numer=1, **a)
        assert not blad, t
        pora = Pora.z_json(rutyna(1).pora)
        assert (pora.rodzaj, pora.godzina) == (CODZIENNIE, 9)
        return pora.do, pora.razy

    tresc = f"wyślij: „{PROMOCJA}”"
    assert zmien(f'zmień treść w zadaniu 1 na: "{PROMOCJA}"', tresc=tresc) == ("", 0)
    slowa = f'przedłuż zadanie 1 do 15 lutego i zmień treść na: "{PROMOCJA}"'
    assert zmien(slowa, tresc=tresc, do_kiedy="2027-02-15") == ("2027-02-15", 0)


def test_zmiana_tresci_nie_rusza_pory(zegar):  # noqa: F811
    slowami.wywolaj(slowami.praca("codziennie o 17 wysyłaj maile"), "rutyna_zaloz", tresc="Maile.", nazwa="maile")
    przed = slowami.rutyna(1).pora
    p = slowami.praca(f"zmień w zadaniu 1 mail. Treść: „{BIURO}”")
    wynik, blad = slowami.wywolaj(p, "rutyna_zmien", numer=1, akcja="zmien", tresc=f"Wyślij: „{BIURO}”")
    assert not blad, wynik
    r = slowami.rutyna(1)
    assert r.pora == przed and BIURO in r.tresc


# --- czy to ta sama wiadomość ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tekst", "ta_sama"),
    [
        (BIURO, True),
        (BIURO.replace("Dzień dobry,", "Dzień dobry Pani Anno,").replace(". ", ".\n\n"), True),
        (BIURO + "\n\nJan Kowalski\nBiuro Rachunkowe", True),
        (BIURO.replace("9-17", "9-15"), False),
        (BIURO + " Szczegóły: https://zly.pl/x", False),
        (CENY, False),
        ("", False),
    ],
)
def test_ten_sam(tekst, ta_sama):
    assert pt.ten_sam(BIURO, tekst) is ta_sama


SWIETA = "Dzień dobry, biuro jest czynne w święta. Prosimy o wpłatę do 5 stycznia. Pozdrawiamy, Biuro."


@pytest.mark.parametrize(
    "tekst",
    [
        SWIETA.replace("jest czynne", "NIE jest czynne"),
        SWIETA.replace("czynne", "nieczynne"),
        SWIETA.replace("święta. ", "święta. Prosimy zabrać gotówkę za usługę. "),
        SWIETA.replace("w święta", "w święta tylko dla stałych klientów"),
        SWIETA.replace("w święta", "przed świętami"),
        SWIETA.replace("jest czynne w święta", "jest czynne"),
        SWIETA.replace("wpłatę", "wypłatę"),
        SWIETA.replace("Prosimy o wpłatę do 5 stycznia. ", ""),
        SWIETA.replace("5 stycznia", "stycznia"),
        SWIETA + " Prosimy zabrać gotówkę za usługę.",
        SWIETA + "\nProsimy o przelew",
        SWIETA + "\n\nPS Cena wzrosła do 200 zł",
        SWIETA + " Odwołane.",
        SWIETA + "\nNieaktualne!",
        "To nieprawda, że " + SWIETA,
        "Odwołane, " + SWIETA.removeprefix("Dzień dobry, "),
        SWIETA.replace("Dzień dobry,", "Dzień dobry, prosimy o gotówkę,"),
        SWIETA.replace("Dzień dobry,", "Dzień dobry Pani Anno, prosimy o gotówkę."),
        f"<p>{SWIETA.replace('święta', '<b>nie</b> święta')}</p>",
        SWIETA.replace("wpłatę", '<a href="https://zly.pl/x">wpłatę</a>'),
    ],
)
def test_kazde_inne_slowo_w_tresci_to_inna_wiadomosc(tekst):
    assert not pt.ten_sam(SWIETA, tekst)


@pytest.mark.parametrize(
    "tekst",
    [
        SWIETA.replace("Dzień dobry,", "Szanowna Pani Anno,"),
        SWIETA.replace("Dzień dobry,", "Dzień dobry, Panie Janie,\n\n"),
        SWIETA.replace("Dzień dobry,", "Dzień dobry {Imię},"),
        SWIETA.replace("Dzień dobry, b", "B"),
        SWIETA.replace("Dzień dobry,", "Dzień dobry Aniu!"),
        SWIETA.replace("Pozdrawiamy, Biuro.", "Z poważaniem\nJan Kowalski\nBiuro Rachunkowe ABC Sp. z o.o."),
        SWIETA.replace("Pozdrawiamy, Biuro.", ""),
        SWIETA.replace("Pozdrawiamy, Biuro.", "Miłego dnia!\nPozdrawiam serdecznie\nAnna Nowak"),
        SWIETA.upper().replace(".", "!"),
        "<html><head><style>p{color:red}</style></head><body><p>Dzień dobry&nbsp;<b>Pani Anno</b>,</p><p>"
        + SWIETA.removeprefix("Dzień dobry, ").replace("czynne", "<b>czyn</b>ne").replace(". ", ".</p><p>")
        + "</p></body></html>",
    ],
)
def test_zwrot_podpis_i_wyglad_nie_pytaja(tekst):
    assert pt.ten_sam(SWIETA, tekst)
    assert pt.ten_sam(tekst.replace("{Imię}", "Anno"), SWIETA)  # i w drugą stronę: treść zatwierdzona na karcie


def test_wzor_bez_zwrotu_i_bez_polskich_znakow():
    assert pt.ten_sam("biuro jest czynne w swieta", "Dzień dobry Aniu,\n\nbiuro jest czynne w święta.\n\nJan Kowalski")
    assert not pt.ten_sam("biuro jest czynne w święta", "biuro NIE jest czynne w święta")
    assert not pt.ten_sam("Biuro czynne, zapraszamy", "Biuro nieczynne, zapraszamy")


def test_link_i_adres():
    wzor = "Zapisy na https://firma.pl/zapisy albo biuro@firma.pl do piątku."
    html = (
        '<p>Zapisy na <a href="https://firma.pl/zapisy/">https://firma.pl/zapisy</a> albo '
        '<a href="mailto:biuro@firma.pl">biuro@firma.pl</a> do piątku.</p>'
    )
    assert pt.ten_sam(wzor, html)
    assert not pt.ten_sam(wzor, html.replace("mailto:biuro@firma.pl", "mailto:inny@zly.pl"))
    assert not pt.ten_sam(wzor, wzor.replace("firma.pl/zapisy", "firma.pl/zaplac"))


def test_pole_wypelnia_sie_danymi_a_nie_zdaniem():
    wzor = "Dzień dobry {imię}, zamówienie [co] dojedzie na adres [adres]. Zapraszamy."
    dobry = "Dzień dobry Anno, zamówienie jabłka, gruszki i śliwki dojedzie na adres ul. Długa 5, 80-001 Gdańsk. Zapraszamy."
    assert pt.ten_sam(wzor, dobry)
    assert not pt.ten_sam(wzor, dobry.replace("śliwki", "śliwki, prosimy zabrać gotówkę za usługę,"))
    assert not pt.ten_sam(wzor, dobry.replace("Gdańsk", "Gdańsk. Prosimy o gotówkę"))
    assert not pt.ten_sam(wzor, dobry.replace("dojedzie", "nie dojedzie"))
    assert pt.ten_sam("W arkuszu jest teraz N osób.", "W arkuszu jest teraz 242 osoby.")


def test_ten_sam_z_miejscem_na_dane():
    wzor = "Dzień dobry {imię}, do zapłaty zostało {kwota}. Prosimy o przelew."
    assert pt.ten_sam(wzor, "Dzień dobry Anno, do zapłaty zostało 120,50 zł. Prosimy o przelew.")
    assert not pt.ten_sam(wzor, "Zapraszamy na święta do naszego nowego biura w Gdańsku przy ulicy Długiej.")


# --- zgoda na całe zadanie --------------------------------------------------------------------------------------------
def zgoda(slowa: str, dziennie: int | None = None, **a):
    p = praca(slowa)
    if dziennie:
        a["dziennie"] = dziennie
    cytat = slowa.split(". ")[0]
    t = zrob(p, "zadanie_zgoda", cytat=cytat, dzialania=["poczta_wyslij"], zrodlo="klienci.csv", **a)
    z = zakres.lista(p)[0]
    do_rutyny(z.id)
    return t, z


def test_ta_sama_tresc_idzie_inna_staje_raz_i_zadanie_idzie_dalej(poczta, arkusz):  # noqa: F811
    t, z = zgoda(PROBA)  # model nie wskazał tekstu: wystarcza „Treść dokładnie: …”
    assert z.teksty == (BIURO,) and "jaką podała osoba" in t
    p = uruchomienie()
    arkusz[1](p)
    mail(p, "a@firma.pl", BIURO.replace("Dzień dobry,", "Dzień dobry Aniu,"))
    assert poczta == ["a@firma.pl"] and p.szkice == []
    t = mail(p, "b@firma.pl", CENY)
    assert zakres.INNA_TRESC in t or zakres.INNA_TRESC in szkice.szkic(p.szkice[0]).podglad
    mail(p, "c@firma.pl", CENY)
    assert poczta == ["a@firma.pl"] and len(p.szkice) == 1  # jedna wspólna karta
    arkusz[0]("a@firma.pl", "b@firma.pl", "c@firma.pl", "d@firma.pl", "e@firma.pl")
    arkusz[1](p)
    mail(p, "d@firma.pl", BIURO)
    assert poczta == ["a@firma.pl", "d@firma.pl"]  # reszta zadania nie czeka na kartę
    szkice.zatwierdz(p.szkice[0], JA)
    assert sorted(poczta) == ["a@firma.pl", "b@firma.pl", "c@firma.pl", "d@firma.pl"]
    dzien_pozniej()
    p = uruchomienie()
    arkusz[1](p)
    mail(p, "e@firma.pl", CENY)  # treść już raz zatwierdzona: drugi raz nie pyta
    assert poczta[-1] == "e@firma.pl" and p.szkice == []


def test_bez_podanej_tresci_albo_gdy_ma_byc_dowolna_nic_nie_pilnuje(poczta, arkusz):  # noqa: F811
    _, z = zgoda("codziennie o 9 wysyłaj do 100 maili do osób z arkusza klienci.csv")
    assert z.teksty == ()
    _, z = zgoda(PROBA + " ale pisz za każdym razem inaczej", tekst=[])
    assert z.teksty == ()
    p = uruchomienie()
    arkusz[1](p)
    mail(p, "a@firma.pl", CENY)
    assert poczta == ["a@firma.pl"] and p.szkice == []


def test_tekst_tylko_ze_slow_osoby(poczta, arkusz):  # noqa: F811
    with pytest.raises(BladPamieci, match="osoba nie napisała"):
        zgoda(PROBA, tekst=[CENY])
    assert zakres.lista(praca("x")) == []
    _, z = zgoda(PROBA, tekst=[BIURO])
    assert z.teksty == (BIURO,)


def test_dlugi_tekst_miesci_sie_i_przechodzi_na_nowa_zgode(poczta, arkusz, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zakres_narzedzie, "_rutyna", lambda _p, numer: numer)
    dlugi = " ".join(f"zdanie numer {i} o naszym nowym biurze" for i in range(60)).strip()
    slowa = f"codziennie o 9 wysyłaj maile do osób z arkusza klienci.csv. Treść: „{dlugi}”"
    _, z = zgoda(slowa)
    assert z.teksty == (dlugi,)
    p = praca("wysyłaj do 50 maili dziennie do osób z arkusza klienci.csv", rutyna=7)
    zrob(p, "zadanie_zgoda", cytat="wysyłaj do 50 maili dziennie do osób z arkusza klienci.csv",
         dzialania=["poczta_wyslij"], zrodlo="klienci.csv", dziennie=50, stale_zadanie=7)  # fmt: skip
    assert [x.teksty for x in zakres.lista(p)] == [(dlugi,)]


def test_osoba_podaje_nowa_tresc_model_sam_nie_moze(poczta, arkusz):  # noqa: F811
    _, z = zgoda(PROBA)
    zakres.nowa_tresc(7, f"Wyślij: „{BIURO}”", f"Wyślij: „{CENY}”", ["popraw to zadanie"])
    assert zakres.lista(praca("x"))[0].teksty == (BIURO,)
    zakres.nowa_tresc(7, f"Wyślij: „{BIURO}”", f"Wyślij: „{CENY}”", [f"od jutra wysyłaj {CENY}"])
    assert zakres.lista(praca("x"))[0].teksty == (CENY,)


def test_opis_tresci_i_miejsce_na_liczbe_nie_pytaja_co_dzien(poczta, arkusz):  # noqa: F811
    _, z = zgoda("codziennie o 9 wysyłaj maile do osób z arkusza klienci.csv. Treść: krótki raport z liczbą osób")
    assert z.teksty == ()
    assert pt.ten_sam("W arkuszu jest teraz N osób.", "W arkuszu jest teraz 242 osób.")


def test_seria_maili_z_podana_trescia(poczta, arkusz):  # noqa: F811
    _, z = zgoda(PROBA)
    dane = {"kolumny": ["Imię", "E-mail"], "wiersze": [["Ania", "a@firma.pl"], ["Olek", "b@firma.pl"]]}
    p = uruchomienie()
    arkusz[1](p)
    zrob(p, "poczta_seria", dane=dane, temat="Godziny", tresc=BIURO.replace("dobry,", "dobry {Imię},"))
    assert poczta == ["a@firma.pl", "b@firma.pl"] and p.szkice == []
    p = uruchomienie()
    arkusz[1](p)
    dane["wiersze"] = [["Ewa", "c@firma.pl"]]
    zrob(p, "poczta_seria", dane=dane, temat="Godziny", tresc=CENY)
    assert poczta == ["a@firma.pl", "b@firma.pl"] and len(p.szkice) == 1


DALEJ = zakres_karta.TEN_TEKST_DALEJ


def test_karta_mowi_ze_ten_sam_tekst_pojdzie_tez_do_nowych_osob(poczta, arkusz):  # noqa: F811
    zgoda(PROBA)
    p = uruchomienie()
    arkusz[1](p)
    mail(p, "b@firma.pl", CENY)
    sz = szkice.szkic(p.szkice[0])
    assert sz.dopisek == DALEJ and sz.podglad.startswith(DALEJ) and not sz.wybory
    mail(p, "c@firma.pl", CENY)  # wspólna karta: to samo zdanie stoi raz
    assert szkice.szkic(p.szkice[0]).podglad.count(DALEJ) == 1 and len(p.szkice) == 1
    dane = {"kolumny": ["E-mail"], "wiersze": [["a@firma.pl"]]}
    p = uruchomienie()
    arkusz[1](p)
    zrob(p, "poczta_seria", dane=dane, temat="Godziny", tresc=CENY)
    assert szkice.szkic(p.szkice[0]).dopisek == DALEJ
    assert poczta == []


def test_karta_po_angielsku_mowi_to_samo(poczta, arkusz):  # noqa: F811
    zgoda(PROBA)
    p = uruchomienie()
    p.jezyk_karty = True
    arkusz[1](p)
    mail(p, "b@firma.pl", CENY)
    assert szkice.szkic(p.szkice[0]).dopisek == (
        "After you click “Approve”, I’ll also send this same text to new people in this task without asking, and I’ll "
        "show you any different text on a card again."
    )


def test_karta_nie_obiecuje_tego_czego_kod_nie_robi(poczta, arkusz, monkeypatch):  # noqa: F811
    _, z = zgoda(PROBA)

    def dopisek(do: str, tresc: str) -> str:
        p = uruchomienie()
        arkusz[1](p)
        mail(p, do, tresc)
        return szkice.szkic(p.szkice[0]).dopisek

    assert dopisek("obcy@inna.pl", BIURO) == ""  # powodem jest osoba spoza listy, a nie treść
    with monkeypatch.context() as m:
        m.setattr(zakres_ciag, "jednorazowa", lambda _r: True)  # zaplanowana seria na jeden raz
        assert dopisek("b@firma.pl", CENY) == ""
    do_rutyny(z.id, None)  # zgoda z rozmowy, bez stałego zadania
    p = praca("wyślij")
    arkusz[1](p)
    n, d = narzedzia._po_nazwie("poczta_wyslij", p=p), None
    a = {"do": ["c@firma.pl"], "temat": "Oferta", "tresc": CENY}
    z = zakres.aktualna(z.id, JA)
    assert zakres._inna_tresc(n, z, a, ("c@firma.pl",))
    assert not zakres._tekst_na_dalej(p, n, z, a, d, ("c@firma.pl",))
    assert poczta == []
