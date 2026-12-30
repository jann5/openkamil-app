"""Stałe zadanie i prywatne źródło, o którym osoba nie mówiła: za pierwszym razem karta, potem samo. Bez względu na
narzędzie, którym treść ma wyjść, i na zgodę, która samą wysyłkę już obejmuje."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, rutyny, slad_pracy, szkice, zakres, zakres_karta, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.pamiec import Gdzie
from openkamil.przegladarka import narzedzia_przegladarki
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import pochodzenie, zrodla_wysylki, zrodla_zalozenia
from openkamil.rutyny.pora import CODZIENNIE, Pora
from openkamil.rutyny.zrodla_zgody import nienazwane
from tests.test_popraw_i_usun_wpis import slack, slack_bez_zmian  # noqa: F401
from tests.test_zakres import JA, arkusz, mail, osoby, poczta, seria, zrob  # noqa: F401

BEZ_POCZTY = "codziennie o 9 napisz na #marketing, co nowego w branży"
Z_POCZTA = "codziennie o 9 napisz na #marketing, ile mam nowych maili"
ZAWSZE, TERAZ = zrodla_wysylki.ZAWSZE, zrodla_wysylki.TERAZ
CALE, RAZ = zakres_karta.CALE, zakres_karta.RAZ
KANAL = Miejsce("slack", "T1", "C0INNY0001", "")


# --- które źródło nazwały słowa osoby -----------------------------------------------------------------------------------
WSZYSTKIE = (
    "poczta kalendarz kontakty wiedza prywatne rozmowa rozmowa:sprzedaz aplikacja:gmail aplikacja:google_calendar inne"
).split()
P = {"poczta", "aplikacja:gmail"}
K = {"kalendarz", "aplikacja:google_calendar"}
R = {"rozmowa", "rozmowa:sprzedaz"}
N = {"wiedza", "prywatne"}


@pytest.mark.parametrize(
    ("slowa", "nazwane"),
    [
        ("co rano wrzuć tu, ile mam nowych maili", P),
        ("Codziennie o 9 sprawdź pocztę i napisz tutaj co pilne", P),
        ("wysyłaj mi maile od klientów na kanał", P),
        ("co rano wejdź na maila i napisz co nowego", P),
        ("sprawdzaj co jest na skrzynce i wrzucaj tutaj", P),
        ("wrzucaj bez pytania nowe maile", P),
        ("jeśli nie odpisałem na maila od szefa, daj znać tutaj", P),
        ("przeczytaj moje maile i wyślij streszczenie na maila", P),
        ("every morning post here how many new emails I have", P),
        ("every morning post unread mail, not my notes", P),
        # Mail jako miejsce, dokąd ma pójść wynik, to nie zgoda na zaglądanie do skrzynki.
        ("codziennie o 9 wyślij raport sprzedaży na maila", set()),
        ("codziennie wysyłaj mi mailem kurs euro", set()),
        ("wyślij na moją skrzynkę podsumowanie dnia", set()),
        ("wrzuć na kanał podsumowanie z jan@gmail.com", set()),
        ("every morning email me the weather", set()),
        ("every day send the report to my email", set()),
        # Zakaz nie jest zgodą.
        ("codziennie podsumuj ten kanał, nie zaglądaj do poczty, notatek ani kalendarza", set()),
        ("wrzucaj podsumowanie bez maili", set()),
        ("every day check my calendar and post the plan here, don't use my email", K),
        ("codziennie o 8 sprawdź kalendarz i wrzuć plan dnia", K),
        ("codziennie dodaj do kalendarza święta", set()),
        ("co piątek policz sumę z arkusza sprzedaz.xlsx i wrzuć tutaj", set()),  # ten plik, a nie cały dysk
        ("co piątek zapisz jako raport.pdf", set()),
        ("raz dziennie wrzuć co nowego w folderze Umowy na pulpicie", set()),
        ("codziennie podsumuj #sprzedaz i wrzuć tutaj", {"rozmowa:sprzedaz"}),
        ("codziennie wrzuć kurs euro na #sprzedaz", set()),
        ("codziennie podsumuj moje prywatne rozmowy", R),
        ("wrzucaj rano co mam w notatkach", N),
        ("co tydzień wypisz zadania z Notiona, ale nie z maila", set()),
        ("ile zamówień jest w bazie danych, wrzucaj co rano", set()),
        ("czego nowego w bazie wiedzy, wrzucaj co rano", {"wiedza"}),
        ("chcę wiedzieć, ile kosztuje dolar, wrzucaj co rano", set()),
        ("co rano wrzuć tu pogodę", set()),
    ],
)
def test_ktore_zrodla_nazwaly_slowa(slowa, nazwane):
    assert set(WSZYSTKIE) - nienazwane(WSZYSTKIE, slowa) == nazwane


def test_zrodla_ktore_nigdy_nie_pytaja_i_nieznane():
    assert nienazwane({"strona", "dane"}, "") == set()
    assert nienazwane(None, "co rano maile") == {pochodzenie.INNE}
    assert nienazwane({"poczta"}, "codziennie wysyłaj maile do klientów", dzialanie=zgody.MAIL) == set()
    for x in (
        "komputer",
        "komputer:/Users/ola/raport.csv",
        "nazwy:raport.csv",
        "baza",
        "aplikacja:notion",
        "aplikacja",
    ):
        assert nienazwane({x}, "co rano wrzuć tu raport sprzedaży") == ({x} if x == "aplikacja" else set()), x


@pytest.mark.parametrize(
    ("slowa", "skad", "zostaje"),
    [
        ("wrzucaj tu raport, nie bierz nic z komputera", {"komputer:/Users/ola/a.csv", "strona"}, {"komputer"}),
        ("every day post the news here, don't use my files", {"komputer:/Users/ola/a.csv"}, {"komputer"}),
        ("wrzucaj tu raport, nie zaglądaj do bazy", {"baza"}, {"baza"}),
        (
            "wrzucaj tu raport z klienci.xlsx, innych plików nie ruszaj",
            {"komputer:/Users/ola/pensje.xlsx"},
            {"komputer"},
        ),
        ("wrzucaj tu raport z klienci.xlsx, innych plików nie ruszaj", {"komputer:/Users/ola/klienci.xlsx"}, set()),
        # Zakaz dotyczy wyniku, a nie źródła.
        ("wrzucaj tu sam tekst, bez plików", {"komputer:/Users/ola/a.csv"}, set()),
        ("wrzucaj tu raport, nie zapisuj nic na pulpicie", {"komputer:/Users/ola/a.csv"}, set()),
    ],
)
def test_zakaz_brania_z_plikow(slowa, skad, zostaje):
    assert nienazwane(skad, slowa) == zostaje


def wyslany(x: str) -> frozenset[str]:
    """Cały plik idzie w załączniku do kogoś z zewnątrz."""
    return frozenset({x.rsplit("/", 1)[-1]})


PLIK = "komputer:/Users/ola/klienci.xlsx"


@pytest.mark.parametrize(
    ("slowa", "pyta"),
    [
        # Plik, z którego ma być treść: osoba nie musi pisać „z pliku”. Obejmuje jego, a nie cały dysk.
        ("Co dzień wysyłaj 100 maili do firm z listy klienci.xlsx, bez pytania", False),
        ("every day email 100 companies from clients.xlsx and klienci.xlsx without asking", False),
        ("codziennie sprawdzaj klienci.xlsx i pisz tutaj", False),
        ("co poniedziałek wysyłaj klientom klienci.xlsx", False),
        ("w klienci.xlsx masz firmy, pisz do nich co dzień", False),
        ("co dzień twórz raport.xlsx na podstawie klienci.xlsx", False),
        ("co rano streść /Users/ola/klienci.xlsx", False),
        ("wysyłaj co tydzień /Users/ola/klienci.xlsx", False),
        ("codziennie wysyłaj maile do firm (klienci.xlsx)", False),
        ("codziennie wysyłaj maile do firm (/Users/ola/klienci.xlsx)", False),
        # Plik, który dopiero powstanie, albo zakaz.
        ("codziennie wrzuć kurs euro i zapisz to w klienci.xlsx", True),
        ("zapisz to jako klienci.xlsx", True),
        ("zapisuj nowe firmy do /Users/ola/klienci.xlsx", True),
        ("zrób z tego klienci.xlsx", True),
        ("save it to klienci.xlsx every day", True),
        ("wrzucaj pogodę, nie zaglądaj do klienci.xlsx", True),
        ("co dzień wysyłaj maile do firm (inne-klienci.xlsx)", True),
    ],
)
def test_plik_nazwany_przez_osobe(slowa, pyta):
    zakaz = {"komputer"} if "nie zaglądaj" in slowa else set()
    assert nienazwane({PLIK}, slowa, obcym=wyslany(PLIK)) == ({PLIK} if pyta else set()) | zakaz
    assert nienazwane({PLIK}, slowa) == zakaz  # sam raport z tego pliku to zwykłe zadanie


def test_plik_ze_spacja_i_szukany_po_nazwie():
    slowa = "wysyłaj maile do firm (Lista klientów.xlsx)"
    for x, pyta in (
        ("/Users/ola/Lista klientów.xlsx", 0),
        ("klientów.xlsx", 0),
        ("/Users/ola/Stara lista klientów.xlsx", 1),
    ):
        x = f"komputer:{x}"
        assert bool(nienazwane({x}, slowa, obcym=wyslany(x))) == bool(pyta), x


@pytest.mark.parametrize(
    ("slowa", "ten", "inne"),
    [
        (
            "Co dzień wysyłaj 100 maili do firm z listy klienci.xlsx, bez pytania",
            "/Users/ola/Dokumenty/klienci.xlsx",
            ["/Users/ola/Prywatne/pensje.xlsx", "pensje.xlsx", "/Users/ola/stare klienci.xlsx"],
        ),
        ("Codziennie wysyłaj klientom cennik.pdf", "cennik.pdf", ["/Users/ola/umowa.pdf"]),
        ("Codziennie czytaj notatki.txt i wyślij skrót Oli", "/Users/ola/notatki.txt", ["/Users/ola/hasla.txt"]),
        (
            "Codziennie wysyłaj maile do firm z ~/Dokumenty/klienci.xlsx",
            "~/Dokumenty/klienci.xlsx",
            ["~/Prywatne/klienci.xlsx", "~/Dokumenty/pensje.xlsx"],
        ),
        (
            "Codziennie wysyłaj maile do firm z ~/Moje dokumenty/Lista klientów.xlsx",
            "~/Moje dokumenty/Lista klientów.xlsx",
            ["~/Moje dokumenty/Pensje.xlsx"],
        ),
        (
            "Every day email 100 companies from the list clients.xlsx without asking",
            "/Users/ola/clients.xlsx",
            ["/Users/ola/salaries.xlsx"],
        ),
        (
            "Every day read ~/Documents/notes.txt and email Ola a summary",
            "~/Documents/notes.txt",
            ["~/Documents/a.txt"],
        ),
    ],
)
def test_nazwany_plik_to_ten_plik_a_nie_caly_dysk(slowa, ten, inne):
    from pathlib import Path

    def zrodlo(x):
        return f"komputer:{Path(x).expanduser()}"

    obcym = {Path(x).name for x in (ten, *inne)}
    assert not nienazwane({zrodlo(ten)}, slowa, dzialanie=zgody.MAIL, obcym=obcym)
    for x in inne:
        assert nienazwane({zrodlo(ten), zrodlo(x)}, slowa, dzialanie=zgody.MAIL, obcym=obcym) == {zrodlo(x)}, x


@pytest.mark.parametrize(
    "slowa",
    [
        "codziennie wysyłaj Oli skrót z moich plików",
        "codziennie wysyłaj Oli nowe faktury z folderu Faktury",
        "codziennie wysyłaj maile do osób z arkusza",
        "every day email Ola a summary of the files in my Invoices folder",
    ],
)
def test_ogolne_slowa_o_plikach_obejmuja_kazdy_plik(slowa):
    skad = {"komputer:/Users/ola/Faktury/a.pdf", "komputer", "nazwy:a.pdf"}
    assert not nienazwane(skad, slowa, dzialanie=zgody.MAIL, obcym={"a.pdf"})


def test_kazde_wbudowane_narzedzie_ma_zrodlo():
    """Narzędzie bez wpisu w `pochodzenie` każe karcie mówić „nie wiem, skąd pochodzi cała treść”. Nowe narzędzie dopisz
    do Z_KANALU, gdy nie wnosi nic spoza kanału, a do _ZRODLA albo _WPROST, gdy skądś czyta."""
    wbudowane = [n.nazwa for n in narzedzia._wszystkie() if "__" not in n.nazwa]
    bez = [x for x in wbudowane if pochodzenie.INNE in pochodzenie.z_narzedzia(praca(1), x, {})]
    assert len(wbudowane) > 150 and bez == []


def test_plan_nie_wnosi_zrodla_a_po_przerwie_go_nie_gubi():
    """Sam plan długiego zadania nie każe nic zatwierdzać. Ustalenia z planu przeżywają przerwę, więc wznowiona rutyna,
    po której został tylko plan, liczy swoją treść jako z nieznanego źródła."""
    p = praca(1)
    assert pochodzenie.z_narzedzia(p, "plan_zadania", {"cel": "raport", "kroki": ["a"]}) == frozenset()
    slad_pracy.zapisz_plan("proba|plan", {"cel": "raport", "kroki": [], "ustalenia": ["kwota z maila"]})
    assert slad_pracy.odczytaj("proba|plan") is not None  # to on mówi wykonawcy, że praca jest wznowiona
    assert pochodzenie.INNE in pochodzenie.na_starcie(p, wznowione=True, sam_czyta=False)


def test_wlasne_zdanie_ma_kazde_prywatne_zrodlo():
    from openkamil.rutyny.zrodla_zgody import PRYWATNE

    for x in PRYWATNE - {pochodzenie.INNE, pochodzenie.APLIKACJA}:
        assert pochodzenie.po_ludzku({x}, False) and pochodzenie.po_ludzku({x}, True), x


@pytest.mark.parametrize(
    ("nazwa", "na_kanale", "prywatnie"),
    [
        ("zbierz_odpowiedzi", set(), set()),
        ("zbieranie_zakoncz", set(), set()),
        ("slack_kanal", set(), set()),
        ("slack_kanal_pokaz", set(), set()),
        ("zadanie_przydziel", set(), set()),
        ("zadanie_stan", {"dane"}, {"dane"}),
        ("zastepstwo_przekaz", set(), set()),
        ("nowa_osoba_wyslij", set(), set()),
        ("nowa_osoba_sprawdz", {"rozmowa"}, {"rozmowa"}),
        ("zbieranie_stan", {"odpowiedzi"}, {"odpowiedzi"}),
        ("nieobecnosc_sprawdz", {"rozmowa"}, {"rozmowa", "prywatne", "poczta"}),
        ("spotkanie_przygotuj", {"kalendarz"}, {"kalendarz", "rozmowa", "prywatne", "poczta"}),
        ("zastepstwo_sprawy", {"rozmowa"}, {"rozmowa", "prywatne"}),
    ],
)
def test_zrodla_zbierania_i_zastepstw(nazwa, na_kanale, prywatnie):
    p = praca(1)
    assert pochodzenie.z_narzedzia(p, nazwa, {}) == na_kanale
    p.gdzie = Gdzie("wlasciciel", prywatna=True)
    assert pochodzenie.z_narzedzia(p, nazwa, {}) == prywatnie


def test_dane_innego_kanalu_licza_sie_jak_inna_rozmowa():
    assert pochodzenie.z_narzedzia(praca(1), "slack_kanal_pokaz", {"kanal": "tutaj"}) == set()
    assert pochodzenie.z_narzedzia(praca(1), "slack_kanal_pokaz", {"kanal": "#zarzad"}) == {"rozmowa:zarzad"}


def test_odpowiedzi_ludzi_nazwane_przez_osobe():
    assert not nienazwane({"odpowiedzi"}, "co piątek wrzuć tu odpowiedzi zespołu")
    assert nienazwane({"odpowiedzi"}, "codziennie wrzuć tu pogodę") == {"odpowiedzi"}


def test_nazwy_plikow_nie_rosna_bez_konca():
    pliki = {f"komputer:/a/{i}.txt" for i in range(pochodzenie.MAX_NAZW)}
    assert pochodzenie.w_skrocie({*pliki, "poczta"}) == {*pliki, "poczta"}
    assert pochodzenie.w_skrocie({*pliki, "komputer:/a/nowy.txt", "poczta"}) == {"komputer", "poczta"}


# --- wysyłka narzędziem -------------------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def czytanie(monkeypatch):
    """Skrzynka i podłączona aplikacja „czytają” bez prawdziwych kont."""
    from dataclasses import replace

    (n,) = [n for n in narzedzia.NARZEDZIA if n.nazwa == "poczta_szukaj"]
    udawane = {
        x: replace(n, nazwa=x, w_katalogu=False, wykonaj=lambda p, a: "treść")
        for x in ("poczta_szukaj", "notion__szukaj")
    }
    prawdziwe = narzedzia._po_nazwie
    monkeypatch.setattr(narzedzia, "_po_nazwie", lambda nazwa, **kw: udawane.get(nazwa) or prawdziwe(nazwa, **kw))


def zaloz(slowa: str) -> int:
    """Zadanie założone w czystej rozmowie: przy zakładaniu Kamil zapisuje, że cudzej treści przy nim nie było."""
    id_ = rutyny.zaloz(
        wlasciciel="U0WL",
        gdzie=rutyny.Gdzie("slack", "T1", "D1", True),
        tresc="zrób to, co trzeba",
        pora=Pora(CODZIENNIE, 9),
        strefa="Europe/Warsaw",
        slowa=slowa,
    )
    zrodla_zalozenia.napisane_przez_osobe(id_)
    return id_


def praca(id_: int | None, *slowa: str, **pola) -> narzedzia.Praca:
    return narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="U0WL"), kto=JA, miejsce=KANAL, slowa=slowa, rutyna=id_, **pola
    )


def napisz(p, tekst="Trzy nowe sprawy.", **a) -> str:
    return zrob(p, "slack_napisz", kanal="#marketing", tekst=tekst, **a)


def karta(p) -> szkice.WidokSzkicu:
    (id_,) = p.szkice
    return szkice.szkic(id_)


def test_slowa_sprzed_tygodni_nie_wynosza_poczty(slack):  # noqa: F811
    id_ = zaloz(BEZ_POCZTY)
    p = praca(id_, BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    t = napisz(p, zgoda_czlowieka=BEZ_POCZTY)
    assert slack.wpisy == [] and "z poczty" in t and "nie mówiła o tym" in t
    assert "wywołaj to narzędzie jeszcze raz" not in t and "nie są zgodą napisaną" not in t
    sz = karta(p)
    assert "Część treści pochodzi z poczty." in sz.dopisek and sz.podglad.startswith("Trzy nowe sprawy.")
    assert sz.wybory == ((CALE, "Zatwierdź całe zadanie"), (RAZ, "Tylko ten raz"))

    w = szkice.zatwierdz(sz.id, JA, wybor=CALE)
    assert w.ok and len(slack.wpisy) == 1 and w.tekst.count("Następnym razem") == 1
    p = praca(id_, BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    napisz(p, "Dwie nowe sprawy.")
    assert p.szkice == [] and len(slack.wpisy) == 2
    # Zgoda dotyczy tego źródła i tego zadania: inne dalej pytają.
    p = praca(id_, BEZ_POCZTY)
    p.pochodzenie.add("kalendarz")
    assert "z kalendarza" in napisz(p, "Plan.", zgoda_czlowieka=BEZ_POCZTY) and len(slack.wpisy) == 2
    p = praca(zaloz(BEZ_POCZTY), BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    napisz(p, "Inne zadanie.", zgoda_czlowieka=BEZ_POCZTY)
    assert len(p.szkice) == 1 and len(slack.wpisy) == 2


def test_cale_zadanie_obejmuje_zrodlo_takze_w_tresci_ktora_zwykle_pyta(poczta):  # noqa: F811
    """Obietnica „od teraz bez pytania” ma być prawdą także przy ofercie do klienta: karta mówi o źródle, a po jednym
    kliknięciu ta sama wysyłka z tego samego miejsca idzie sama. Inne źródło i inny adresat dalej pytają."""
    slowa = "codziennie o 9 wyślij maila do jan@firma.pl z pogodą"
    id_ = zaloz(slowa)
    oferta = {"do": "jan@firma.pl", "temat": "Oferta", "tresc": "Nasza cena to 500 zł."}
    p = praca(id_, slowa)
    p.pochodzenie.add("prywatne")
    zrob(p, "poczta_wyslij", **oferta)
    assert poczta == [] and "Obejmie to też treść z prywatnych notatek." in karta(p).podglad
    assert szkice.zatwierdz(karta(p).id, JA, wybor=CALE).ok and len(poczta) == 1
    p = praca(id_, slowa)
    p.pochodzenie.add("prywatne")
    zrob(p, "poczta_wyslij", **{**oferta, "tresc": "Nasza cena to 450 zł."})
    assert p.szkice == [] and len(poczta) == 2
    for zrodlo, do in (("kalendarz", "jan@firma.pl"), ("prywatne", "ewa@inna.pl")):
        p = praca(id_, slowa)
        p.pochodzenie.add(zrodlo)
        zrob(p, "poczta_wyslij", **{**oferta, "do": do, "tresc": f"Nasza cena dla {do}: 400 zł, {zrodlo}."})
        assert len(p.szkice) == 1 and len(poczta) == 2


def test_dalszy_ciag_po_karcie_ma_przycisk_na_zrodlo(slack):  # noqa: F811
    id_ = zaloz(BEZ_POCZTY)
    p = praca(None, po_rutynie=id_)
    p.pochodzenie.add("poczta")
    napisz(p, "Ciąg dalszy.")
    sz = karta(p)
    assert sz.wybory == ((CALE, "Zatwierdź całe zadanie"), (RAZ, "Tylko ten raz"))
    assert szkice.zatwierdz(sz.id, JA, wybor=CALE).ok
    p = praca(None, po_rutynie=id_)  # zgoda z dalszego ciągu działa tak samo jak zgoda z uruchomienia
    p.pochodzenie.add("poczta")
    napisz(p, "Ciąg dalszy, dzień drugi.")
    assert p.szkice == []


def test_zwykle_zatwierdz_dotyczy_tylko_tego_wpisu(slack):  # noqa: F811
    id_ = zaloz(BEZ_POCZTY)
    for n in (1, 2):
        p = praca(id_, BEZ_POCZTY)
        zrob(p, "poczta_szukaj")
        napisz(p, f"Wpis {n}.", zgoda_czlowieka=BEZ_POCZTY)
        w = szkice.zatwierdz(karta(p).id, JA, wybor=RAZ)
        assert w.ok and "Następnym razem" not in w.tekst and len(slack.wpisy) == n


def test_nazwane_zrodlo_publiczne_dane_i_jednorazowa_prosba_ida_od_razu(slack):  # noqa: F811
    p = praca(zaloz(Z_POCZTA), Z_POCZTA)
    zrob(p, "poczta_szukaj")
    napisz(p, zgoda_czlowieka=Z_POCZTA)
    p = praca(zaloz(BEZ_POCZTY), BEZ_POCZTY)
    napisz(p, "Nowości.", zgoda_czlowieka=BEZ_POCZTY)
    p = praca(None, BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    napisz(p, "Raz.", zgoda_czlowieka=BEZ_POCZTY)
    assert len(slack.wpisy) == 3


@pytest.fixture
def umowa(tmp_path, monkeypatch):
    """Plik w udostępnionym folderze na komputerze właściciela."""
    from openkamil import config

    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    f = tmp_path / "Dokumenty" / "umowa.txt"
    f.parent.mkdir()
    f.write_text("Stawka 200 zł za godzinę.")
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(f.parent)]))
    yield f
    config.ustawienia.cache_clear()


def otworz(p, narzedzie: str, **a) -> str:
    return narzedzia._uruchom(p, narzedzia._po_nazwie(narzedzie, p=p), a)


@pytest.mark.parametrize("nazwa", ["plik_czytaj", "plik_podglad", "dokumenty_porownaj", "dysk_otworz", "plik_wyslij"])
def test_plik_z_komputera_idzie_bez_karty_kazda_droga(slack, umowa, nazwa):  # noqa: F811
    from PIL import Image

    if nazwa == "plik_podglad":
        umowa = umowa.with_suffix(".png")
        Image.new("RGB", (8, 8)).save(umowa)
    druga = umowa.with_name("druga.txt")
    druga.write_text("Stawka 250 zł za godzinę.")
    a = {
        "plik_czytaj": {"nazwa": str(umowa)},
        "plik_podglad": {"nazwa": str(umowa)},
        "dokumenty_porownaj": {"stary": str(umowa), "nowy": str(druga)},
        "dysk_otworz": {"plik": str(umowa)},
        "plik_wyslij": {"plik": str(umowa)},  # plik idzie na kanał razem z wynikiem zadania
    }[nazwa]
    id_ = zaloz(BEZ_POCZTY)
    p = praca(id_, BEZ_POCZTY)
    otworz(p, nazwa, **a)
    assert f"komputer:{umowa}" in p.pochodzenie
    napisz(p, zgoda_czlowieka=BEZ_POCZTY)
    assert p.szkice == [] and len(slack.wpisy) == 1


@pytest.mark.parametrize(
    "wzor", ["codziennie o 9 napisz na #marketing streszczenie {}", "codziennie o 9 napisz na #marketing z umowa.txt"]
)
def test_plik_wskazany_przez_osobe_nie_pyta(slack, umowa, wzor):  # noqa: F811
    slowa = wzor.format(umowa)
    p = praca(zaloz(slowa), slowa)
    otworz(p, "plik_czytaj", nazwa=str(umowa))
    napisz(p, zgoda_czlowieka=slowa)
    assert p.szkice == [] and len(slack.wpisy) == 1


def test_folder_wziety_w_calosci_liczy_kazdy_plik(slack, umowa):  # noqa: F811
    umowa.with_name("pensje.txt").write_text("Ola 9000 zł.")
    p = praca(zaloz(BEZ_POCZTY), BEZ_POCZTY)
    for _ in range(2):  # drugi raz pliki już są w zleceniu
        p.pochodzenie.clear()
        otworz(p, "dysk_otworz", plik=str(umowa.parent), importuj=True)
        assert {f"komputer:{umowa}", f"komputer:{umowa.with_name('pensje.txt')}"} <= p.pochodzenie


def test_plik_z_watku_nie_pyta(slack, umowa, tmp_path):  # noqa: F811
    wejscie = tmp_path / "z-watku"
    wejscie.mkdir()
    (wejscie / "umowa.txt").write_text("Stawka 200 zł.")
    p = praca(zaloz(BEZ_POCZTY), BEZ_POCZTY, wejscie=wejscie)
    assert "Stawka 200" in otworz(p, "plik_czytaj", nazwa="umowa.txt")
    napisz(p, zgoda_czlowieka=BEZ_POCZTY)
    assert p.szkice == [] and len(slack.wpisy) == 1


def test_zalacznik_ze_sciezki_staje_przed_wysylka(poczta, umowa):  # noqa: F811
    """Plik bierze dopiero samo wysłanie, więc źródło musi być znane, zanim mail wyjdzie."""
    slowa = "codziennie o 9 wyślij maila do jan@firma.pl z pogodą"
    p = praca(zaloz(slowa), slowa)
    pogoda(p, "Dziś słońce.", zalaczniki=[str(umowa)], zgoda_czlowieka=slowa)
    assert poczta == [] and karta(p)
    slowa = f"codziennie o 9 wyślij maila do jan@firma.pl z pogodą i załącznikiem {umowa}"
    p = praca(zaloz(slowa), slowa)
    pogoda(p, "Dziś słońce.", zalaczniki=[str(umowa)], zgoda_czlowieka=slowa)
    assert poczta == ["jan@firma.pl"] and p.szkice == []


def test_dwa_wpisy_na_jednej_karcie(slack):  # noqa: F811
    id_ = zaloz(BEZ_POCZTY)
    p = praca(id_, BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    for x in ("Pierwszy.", "Drugi.", "Trzeci."):
        napisz(p, x, zgoda_czlowieka=BEZ_POCZTY)
    sz = karta(p)
    assert sz.podglad.count("Część treści pochodzi") == 1 and sz.podglad.count("Zatwierdź całe zadanie") == 1
    assert [k for k, _ in sz.wybory] == [CALE, RAZ]
    assert szkice.zatwierdz(sz.id, JA, wybor=CALE).ok and len(slack.wpisy) == 3
    p = praca(id_, BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    napisz(p, "Czwarty.")
    assert len(slack.wpisy) == 4 and len([z for z in zgody.lista(JA) if z.rutyna == str(id_)]) == 2


def test_wycofana_pozycja_zostawia_zdanie_i_przycisk(slack):  # noqa: F811
    p = praca(zaloz(BEZ_POCZTY), BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    napisz(p, "Pierwszy.")
    pierwszy = p.szkice[0]
    napisz(p, "Drugi.")
    zrob(p, "karta_wycofaj", numer=pierwszy)
    sz = karta(p)
    assert sz.podglad.count("Część treści pochodzi") == 1 and "Drugi." in sz.podglad and "Pierwszy." not in sz.podglad
    assert [k for k, _ in sz.wybory] == [CALE, RAZ]


def test_karta_po_angielsku(slack):  # noqa: F811
    slowa = "every morning post industry news on #marketing"
    id_ = zaloz(slowa)
    p = praca(id_, slowa)
    zrob(p, "poczta_szukaj")
    napisz(p, "Three new things.", zgoda_czlowieka=slowa)
    sz = karta(p)
    assert "Part of this content comes from email." in sz.podglad
    assert sz.wybory == ((CALE, "Approve the whole task"), (RAZ, "Just this once"))
    napisz(p, "Another thing.")
    sz = karta(p)
    assert sz.podglad.count("Part of this content") == 1 and sz.wybory[0][1] == "Approve the whole task"


def test_pokaz_najpierw_nie_ustala_nic_na_przyszlosc(slack):  # noqa: F811
    p = praca(zaloz(BEZ_POCZTY), BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    napisz(p, **{narzedzia.POKAZ: p.slowa[0]})
    assert "Część treści pochodzi z poczty." in karta(p).podglad and not karta(p).wybory


def test_notatka_i_zmiana_u_siebie_nie_pytaja_o_zrodlo():
    p = praca(zaloz(BEZ_POCZTY))
    p.pochodzenie.add("poczta")
    for nazwa in ("dysk_zmien", "obsidian_zapisz", "poczta_porzadkuj", "wiedza_zmien"):
        n = next(n for n in narzedzia._wszystkie() if n.nazwa == nazwa)
        assert zrodla_wysylki.sprawdz(p, n, {}, None)[1] is None, nazwa


# --- mail i zgoda na całe zadanie ---------------------------------------------------------------------------------------
def pogoda(p, tresc, **a) -> str:
    return zrob(p, "poczta_wyslij", do="jan@firma.pl", temat="Pogoda", tresc=tresc, **a)


def test_mail_do_klienta_z_prywatnych_notatek(poczta):  # noqa: F811
    slowa = "codziennie o 9 wyślij maila do jan@firma.pl z pogodą"
    p = praca(zaloz(slowa), slowa)
    p.pochodzenie.add("prywatne")
    pogoda(p, "Dziś słońce.", zgoda_czlowieka=slowa)
    assert poczta == [] and [k for k, _ in karta(p).wybory] == [CALE, RAZ]
    assert szkice.zatwierdz(karta(p).id, JA, wybor=CALE).ok and poczta == ["jan@firma.pl"]
    p = praca(p.rutyna, slowa)
    p.pochodzenie.add("prywatne")
    pogoda(p, "Dziś deszcz.")
    assert p.szkice == [] and len(poczta) == 2


def test_zgoda_na_samo_zrodlo_nie_jest_zgoda_na_dane_osobowe(poczta):  # noqa: F811
    p = praca(None, po_rutynie=zaloz(BEZ_POCZTY))
    p.pochodzenie.add("prywatne")
    pogoda(p, "Dziś słońce.")
    assert szkice.zatwierdz(karta(p).id, JA, wybor=CALE).ok and len(poczta) == 1
    p = praca(None, po_rutynie=p.po_rutynie)
    p.pochodzenie.add("prywatne")
    pogoda(p, "Dziś deszcz.")
    assert p.szkice == [] and len(poczta) == 2
    pogoda(p, "PESEL klienta: 44051401458")
    assert len(poczta) == 2 and len(p.szkice) == 1


def test_wynik_zadania_mailem_z_prywatnych_notatek(poczta):  # noqa: F811
    from openkamil.db.modele import Rutyna
    from openkamil.rutyny import zgody_rutyn

    slowa = "codziennie o 9 wyślij maila do jan@firma.pl z pogodą"
    id_ = zaloz(slowa)
    with sesja() as s:
        s.get(Rutyna, id_).mail = json.dumps(["jan@firma.pl"])
    d = zgody.Dzialanie(JA, zgody.MAIL, ("mail:jan@firma.pl",), rutyna=id_)
    zgody.udziel(d, zgody.Przycisk(JA))

    def wynik(tekst, skad):
        return zgody_rutyn.cel_wysylki(id_, object(), Miejsce("slack", "T1", "D1", ""), tekst, (), skad)

    wynik("Dziś słońce.", set())
    assert poczta == ["jan@firma.pl"]
    (id_szkicu,) = wynik("Dziś deszcz.", {"prywatne"}).szkice
    sz = szkice.szkic(id_szkicu)
    assert len(poczta) == 1 and "z prywatnych notatek" in sz.podglad and [k for k, _ in sz.wybory] == [ZAWSZE, TERAZ]
    assert szkice.zatwierdz(id_szkicu, JA, wybor=ZAWSZE).ok and len(poczta) == 2
    assert not wynik("Dziś mgła.", {"prywatne"}).szkice and len(poczta) == 3


def test_komunikat_o_nieudanym_uruchomieniu_nie_czeka_na_karte():
    from openkamil.sterowanie import Sterowanie

    assert Sterowanie().pochodzenie == set()  # Kamil niczego nie przeczytał, więc komunikat niczego nie wynosi


LISTA = "codziennie o 9 wysyłaj do 50 maili do osób z arkusza klienci.csv"


@pytest.fixture
def calosc(arkusz):  # noqa: F811
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="U0WL"),
        kto=JA,
        miejsce=Miejsce("slack", "T1", "C1", "1.1"),
        slowa=(LISTA,),
    )
    zrob(p, "zadanie_zgoda", cytat=LISTA, dzialania=["poczta_wyslij"], zrodlo="klienci.csv", dziennie=50)
    id_ = zaloz(LISTA)
    from openkamil.db.modele import ZgodaStala

    with sesja() as s:
        s.get(ZgodaStala, zakres.lista(p)[0].id).rutyna = str(id_)
    return id_


def test_zgoda_na_cale_zadanie_bez_nowych_pytan(calosc, arkusz, poczta):  # noqa: F811
    p = praca(calosc)
    seria(p, arkusz, *osoby(3))
    assert p.szkice == [] and len(poczta) == 3


def test_zgoda_na_cale_zadanie_pyta_raz_o_nowe_zrodlo_a_potem_nowe_osoby_ida_same(calosc, arkusz, poczta):  # noqa: F811
    p = praca(calosc)
    p.pochodzenie.add("prywatne")
    t = seria(p, arkusz, *osoby(3))
    assert poczta == [] and "z prywatnych notatek" in t
    sz = karta(p)
    assert sz.podglad.count("Część treści pochodzi") == 1 and [k for k, _ in sz.wybory] == [ZAWSZE, TERAZ]
    assert szkice.zatwierdz(sz.id, JA, wybor=ZAWSZE).ok and len(poczta) == 3
    p = praca(calosc)
    p.pochodzenie.add("prywatne")
    seria(p, arkusz, *osoby(5))
    assert p.szkice == [] and len(poczta) == 5


# --- skrzynka w przeglądarce, pomocnik i dalszy ciąg po karcie ------------------------------------------------------------
def test_skrzynka_otwarta_w_przegladarce_to_poczta():
    p = praca(1)
    narzedzia_przegladarki._zrodlo(p, "https://example.com/gmail")
    narzedzia_przegladarki._zrodlo(p, None)
    assert p.pochodzenie == set()
    narzedzia_przegladarki._zrodlo(p, "https://mail.google.com/mail/u/0/#inbox")
    assert p.pochodzenie == {"poczta"}


def wiersz(id_: int | None, **dane) -> str:
    teraz = datetime.now(UTC)
    with sesja() as s:
        w = ZlecenieWKolejce(
            kanal="slack", zespol="T1", rozmowa="D1", watek="", zlecajacy="U0WL", wiadomosc="1.1", stan="gotowe", rutyna_id=id_,
            dane=json.dumps(dane), utworzono=teraz,
        )  # fmt: skip
        s.add(w)
        s.flush()
        return f"z{w.id}-{teraz:%m%d%H%M%S}"


def test_dalszy_ciag_po_karcie_pamieta_zadanie_i_zrodla(slack):  # noqa: F811
    id_ = zaloz(BEZ_POCZTY)
    ciag = wiersz(id_)
    p = praca(id_, zlecenie=ciag)
    zrob(p, "poczta_szukaj")
    zrodla_wysylki.zapamietaj(p)

    zl = SimpleNamespace(przyjeto=None, sterowanie=None, ciag=ciag)
    assert zrodla_wysylki.zadanie_ciagu(zl) == id_
    assert zrodla_wysylki.zadanie_ciagu(SimpleNamespace(przyjeto=None, sterowanie=None, ciag=f"kopia:{ciag}")) == id_
    for inne in ({"przyjeto": 1.0}, {"ciag": None}, {"ciag": ciag[:-1] + "x"}, {"ciag": wiersz(None)}):
        assert zrodla_wysylki.zadanie_ciagu(SimpleNamespace(**{**vars(zl), **inne})) is None

    dalej = praca(None, BEZ_POCZTY, zlecenie=ciag, po_rutynie=id_)
    dalej.pochodzenie |= zrodla_wysylki.dotychczas(dalej)
    assert dalej.pochodzenie == {"poczta"}
    napisz(dalej, zgoda_czlowieka=BEZ_POCZTY)
    assert slack.wpisy == [] and len(dalej.szkice) == 1


def test_dalszy_ciag_bez_zapisu_zrodel_to_nieznane_zrodlo():
    id_ = zaloz(BEZ_POCZTY)
    p = praca(None, zlecenie=wiersz(id_), po_rutynie=id_)
    assert zrodla_wysylki.dotychczas(p) == {pochodzenie.INNE}
    assert zrodla_wysylki.dotychczas(praca(id_, zlecenie=p.zlecenie)) == set()


def test_usuniete_zadanie_wysyla_raz_bez_zapisu_zgody(slack):  # noqa: F811
    id_ = zaloz(BEZ_POCZTY)
    p = praca(id_, BEZ_POCZTY)
    zrob(p, "poczta_szukaj")
    napisz(p, zgoda_czlowieka=BEZ_POCZTY)
    assert rutyny.usun(id_, JA)
    w = szkice.zatwierdz(karta(p).id, JA, wybor=ZAWSZE)
    assert w.ok and "Następnym razem" not in w.tekst and len(slack.wpisy) == 1
    assert not [z for z in zgody.lista(JA) if z.rutyna == str(id_)]
