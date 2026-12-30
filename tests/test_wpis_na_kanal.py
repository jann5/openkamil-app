"""Wynik stałego zadania z kanału: treść, którą kanał już widział, idzie tam sama, a obca czeka na karcie z przyciskiem.

Rozstrzyga to, skąd Kamil wziął treść i kto ją przeczyta, a nie słowa we wpisie."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from openkamil import czekajace_karty, kolejka, narzedzia, oddawanie, przechowywanie, rutyny, szkice, zgody
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce, Odpowiedz
from openkamil.rutyny import pochodzenie, przebieg, wpis_na_kanal, zgody_rutyn, zrodla_zalozenia
from tests.test_kolejka_trwala import czekaj_az
from tests.test_rutyny import rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil, zrob  # noqa: F401

ANIA = "slack:T1:U_ANIA"
C = "C0SOCIAL01"
KANAL = Miejsce("slack", "T1", C, "")
USTALENIA = "Ustalenia z dziś: oferta dla sklepu za 1200 zł, umowa do podpisu, termin do piątku."


@pytest.fixture
def zespol(kamil, monkeypatch):  # noqa: F811
    """Kanał #social z kartami i narzędzia, które „czytają” pocztę, dysk i rozmowy bez prawdziwych kont."""
    kamil.karty = []
    kamil.kanal.karta = lambda m, id_: kamil.karty.append((m, id_))
    kamil.pliki = []
    kamil.kanal.wyslij_pliki = lambda m, pliki: kamil.pliki.append((m, [f.name for f in pliki]))
    monkeypatch.setitem(slack_wpis._nazwy, C, "social")
    prawdziwe = narzedzia._po_nazwie
    udawane = {
        n.nazwa: n
        for n in narzedzia.NARZEDZIA
        if n.nazwa == "poczta_szukaj" or (n.nazwa == "rozmowa_szukaj" and n.kanal == "slack")
    }

    def po_nazwie(nazwa, **kw):
        n = udawane.get(nazwa)
        return prawdziwe(nazwa, **kw) if n is None else replace(n, w_katalogu=False, wykonaj=lambda p, a: "treść")

    monkeypatch.setattr(narzedzia, "_po_nazwie", po_nazwie)
    return kamil


def zadanie(zgoda: bool = True, slowa: str = "codziennie o 9 wrzucaj tu krótko, co dziś ustaliliśmy") -> int:
    id_ = zaloz(rutyny.Gdzie("slack", "T1", C, False), nazwa="ustalenia", slowa=slowa)
    zrodla_zalozenia.napisane_przez_osobe(id_)  # założone w rozmowie bez cudzej treści
    if zgoda:
        zgody.udziel(zgody_rutyn._wpis(id_, KANAL, "U_ANIA", False, ""), zgody.Przycisk(ANIA))
    return id_


def czytaj(nazwa: str, tekst: str = USTALENIA, **a):
    def praca(p, _):
        wynik = zrob(p, nazwa, **a)
        assert wynik[1] is False, wynik[0]
        return tekst

    return praca


def karta(zespol) -> szkice.WidokSzkicu:  # noqa: F811
    m, id_ = zespol.karty[-1]
    assert m.rozmowa == "U_ANIA"  # rozmowa prywatna z osobą, która założyła zadanie
    return szkice.szkic(id_)


def kliknij(sz: szkice.WidokSzkicu, wybor: str = wpis_na_kanal.TERAZ) -> szkice.WidokSzkicu:
    szkice.zatwierdz(sz.id, ANIA, wybor=wybor)
    return szkice.szkic(sz.id)


# --- treść z tego samego kanału ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tekst",
    [
        USTALENIA,
        "Wysyłamy ofertę z rabatem 15%.",
        "Podpisujemy umowę z drukarnią.",
        "Obiecaliśmy, że oddamy projekt, a termin mija w piątek.",
        "Telefon do Marka: 601 202 303.",
    ],
)
def test_podsumowanie_kanalu_idzie_na_ten_kanal_bez_pytania(zespol, tekst):
    zadanie()
    for n in range(3):
        zespol.gra(czytaj("rozmowa_szukaj", tekst, dni=1))
        dzien(zespol, n)
    assert zespol.kanal.w_rozmowie(C) == [tekst] * 3
    assert zespol.kanal.w_rozmowie("U_ANIA") == [] and zespol.karty == []


@pytest.mark.parametrize(
    "a", [{}, {"kanal": "tutaj"}, {"kanal": C}, {"kanal": f"<#{C}|social>"}, {"kanal": "#social"}, {"kanal": "social"}]
)
def test_ten_kanal_podany_na_rozne_sposoby(zespol, a):
    zadanie()
    zespol.gra(czytaj("rozmowa_szukaj", **a))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == [USTALENIA] and zespol.karty == []


# --- treść, której kanał nie widzi ------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("nazwa", "a", "skad"),
    [
        ("poczta_szukaj", {}, "część treści pochodzi z poczty"),
        ("rozmowa_szukaj", {"kanal": "D1"}, "część treści pochodzi z innej rozmowy"),
        ("rozmowa_szukaj", {"kanal": "wszystkie"}, "z innej rozmowy"),
        ("rozmowa_szukaj", {"link": "https://x.slack.com/archives/C9ZARZAD1/p1700000000000100"}, "z innej rozmowy"),
        ("rozmowa_szukaj", {"kanal": "#zarzad"}, "z innej rozmowy"),
    ],
)
def test_tresc_spoza_kanalu_czeka_na_karcie_z_przyciskiem(zespol, nazwa, a, skad):
    zadanie()
    zespol.gra(czytaj(nazwa, **a))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == []
    (wiadomosc,) = zespol.kanal.w_rozmowie("U_ANIA")
    assert wiadomosc.startswith("„ustalenia” jest gotowe. Nie wysłałem tego sam na #social, bo część treści ")
    assert skad in wiadomosc and "poniżej" not in wiadomosc
    assert "od nowa" not in wiadomosc and "zgody nr" not in wiadomosc and "zgodzie nr" not in wiadomosc
    sz = karta(zespol)
    assert sz.tytul == "Wysłać ten wpis na #social?" and sz.podglad.startswith(USTALENIA)
    assert sz.wybory == (("zawsze", "Wyślij i dalej bez pytania"), ("teraz", "Wyślij na kanał"))
    assert sz.odmowa == "Nie wysyłaj"

    polecen = len(zespol.polecenia)
    po = kliknij(sz)
    assert (po.stan, po.wynik) == (szkice.WYKONANY, "Wysłane na #social.")
    assert zespol.kanal.w_rozmowie(C) == [USTALENIA]  # dokładnie to, co było na karcie
    assert len(zespol.polecenia) == polecen  # bez ponownej pracy modelu

    dzien(zespol, 1)  # „Wyślij na kanał” dotyczy tylko tego wpisu
    assert len(zespol.kanal.w_rozmowie(C)) == 1 and len(zespol.karty) == 2


NIC_WAZNEGO = "Dziś trzy nowe wiadomości."


def test_nienazwane_prywatne_zrodlo_pyta_raz_takze_bez_oferty_i_umowy(zespol):
    zadanie()
    zespol.gra(czytaj("poczta_szukaj", NIC_WAZNEGO))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == [] and "z poczty" in karta(zespol).podglad
    kliknij(karta(zespol), wpis_na_kanal.ZAWSZE)
    dzien(zespol, 1)
    assert zespol.kanal.w_rozmowie(C) == [NIC_WAZNEGO] * 2 and len(zespol.karty) == 1
    zespol.gra(czytaj("rozmowa_szukaj", NIC_WAZNEGO, kanal="#zarzad"))  # inne prywatne miejsce: pytamy raz o nie
    dzien(zespol, 2)
    assert len(zespol.kanal.w_rozmowie(C)) == 2 and len(zespol.karty) == 2


def test_zrodlo_nazwane_przy_zakladaniu_idzie_samo(zespol):
    zadanie(slowa="co rano wrzuć tu, ile mam nowych maili")
    zespol.gra(czytaj("poczta_szukaj", NIC_WAZNEGO))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == [NIC_WAZNEGO] and zespol.karty == []


def test_wyslij_i_dalej_bez_pytania(zespol):
    id_ = zadanie()
    zespol.gra(czytaj("poczta_szukaj"))
    dzien(zespol)
    po = kliknij(karta(zespol), wpis_na_kanal.ZAWSZE)
    assert po.wynik == "Wysłane na #social. Następne wpisy tego zadania pójdą tam bez pytania."
    dzien(zespol, 1)
    dzien(zespol, 2)
    assert zespol.kanal.w_rozmowie(C) == [USTALENIA] * 3 and len(zespol.karty) == 1
    assert rutyna(id_).zgoda_id in {z.id for z in zgody.lista(ANIA)}

    zespol.gra(czytaj("poczta_szukaj", "PESEL klienta: 44051401458"))  # nowy rodzaj danych osób: pyta raz
    dzien(zespol, 3)
    assert len(zespol.kanal.w_rozmowie(C)) == 3 and len(zespol.karty) == 2
    assert [k for k, _ in karta(zespol).wybory] == ["zawsze", "teraz"]
    assert "numery PESEL albo dokumentów" in karta(zespol).podglad
    kliknij(karta(zespol), wpis_na_kanal.ZAWSZE)
    dzien(zespol, 4)
    assert len(zespol.kanal.w_rozmowie(C)) == 5 and len(zespol.karty) == 2


def test_nie_wysylaj_niczego_nie_wysyla(zespol):
    zadanie()
    zespol.gra(czytaj("poczta_szukaj"))
    dzien(zespol)
    szkice.odrzuc(karta(zespol).id, ANIA)
    assert zespol.kanal.w_rozmowie(C) == []


def test_bez_zgody_na_kanal_pierwszy_wpis_na_karcie(zespol):
    zadanie(zgoda=False)
    zespol.gra(czytaj("rozmowa_szukaj"))
    dzien(zespol)
    (wiadomosc,) = zespol.kanal.w_rozmowie("U_ANIA")
    assert "nie mam jeszcze Twojej zgody na wpisy tam" in wiadomosc
    kliknij(karta(zespol), wpis_na_kanal.ZAWSZE)
    dzien(zespol, 1)
    assert zespol.kanal.w_rozmowie(C) == [USTALENIA] * 2


def test_puste_miejsce_w_tresci_czeka_na_karcie_mimo_zgody(zespol):
    zadanie()
    pusty = "Ustalenia z dziś: spotkanie z [imię klienta] w piątek."
    zespol.gra(czytaj("rozmowa_szukaj", pusty, dni=1))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == []
    (wiadomosc,) = zespol.kanal.w_rozmowie("U_ANIA")
    assert "sam na #social, bo w treści zostały puste miejsca: [imię klienta]." in wiadomosc
    sz = karta(zespol)
    assert sz.wybory == (("teraz", "Wyślij na kanał"),)  # zgoda na następne wpisy już jest
    kliknij(sz)
    assert zespol.kanal.w_rozmowie(C) == [pusty]
    zespol.gra(czytaj("rozmowa_szukaj", dni=1))
    dzien(zespol, 1)
    assert zespol.kanal.w_rozmowie(C) == [pusty, USTALENIA]  # następny, już pełny, idzie sam


def test_puste_miejsce_po_angielsku(zespol):
    zadanie(slowa="every day at 9 post here what we agreed on today")
    zespol.gra(czytaj("rozmowa_szukaj", "Today we meet [client name].", dni=1))
    dzien(zespol)
    (wiadomosc,) = zespol.kanal.w_rozmowie("U_ANIA")
    assert "myself because the text still has blanks to fill in: [client name]." in wiadomosc


def test_karta_po_angielsku_gdy_osoba_pisze_po_angielsku(zespol):
    zadanie(slowa="every day at 9 post here what we agreed on today")
    zespol.gra(czytaj("poczta_szukaj", "We send the offer: 1200 zł, oferta."))
    dzien(zespol)
    (wiadomosc,) = zespol.kanal.w_rozmowie("U_ANIA")
    assert "is ready. I did not post it to #social myself because" in wiadomosc and "from email" in wiadomosc
    sz = karta(zespol)
    assert sz.tytul == "Post this to #social?" and [n for _, n in sz.wybory] == [
        "Post and stop asking",
        "Post to channel",
    ]
    assert kliknij(sz).wynik == "Posted to #social."


# --- kto to przeczyta -------------------------------------------------------------------------------------------------
def praca_w(gdzie: Gdzie, id_: int) -> narzedzia.Praca:
    _, p = narzedzia.otworz(gdzie, kto=ANIA, rutyna=id_, miejsce=KANAL)
    return p


def test_osoby_z_zewnatrz_na_kanale_dalej_pytamy(zespol):
    """Kanał współdzielony z klientem: nowa oferta to obietnica wobec kogoś z zewnątrz, także z treści tego kanału."""
    id_ = zadanie()
    p = praca_w(Gdzie("U_ANIA", "slack:T1", zewnetrzna=True), id_)
    skad = pochodzenie.na_starcie(p, wznowione=False, sam_czyta=False)
    assert skad == {pochodzenie.ZEWNATRZ}
    cel = zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, USTALENIA, (), skad)
    assert cel.miejsce.rozmowa == "U_ANIA" and "są osoby spoza zespołu" in cel.tekst
    assert [k for k, _ in szkice.szkic(cel.wpis).wybory] == ["teraz"]  # następna oferta też zapyta


def test_mail_do_kogos_z_zewnatrz_dalej_pyta(zespol):
    d = zgody.Dzialanie(ANIA, zgody.MAIL, ("mail:klient@example.com",), "Oferta: 1200 zł.")
    zgody.udziel(replace(d, tresc="raport"), zgody.Przycisk(ANIA))
    decyzja = zgody.ocen(d)
    assert not decyzja.sam and "ofertę lub cenę" in decyzja.powod


def test_nieznane_pochodzenie_pyta(zespol):
    id_ = zadanie()
    assert "nie wiem, skąd pochodzi" in zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, USTALENIA).tekst
    assert zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, USTALENIA, (), set()).wpis is True


# --- skąd jest treść --------------------------------------------------------------------------------------------------
def test_zrodla_liczy_kod_po_narzedziach(zespol):
    p = praca_w(Gdzie("U_ANIA", "slack:T1"), zadanie())
    z = pochodzenie.z_narzedzia
    assert z(p, "pamiec_szukaj", {"czego": "x"}) == set()
    assert z(p, "pamiec_szukaj", {"takze_prywatne": True}) == {"prywatne"}
    # Specjaliści widoczni na kanale są wspólni, więc oddanie sprawy nie kosztuje pytania o zgodę na wpis.
    assert {n.nazwa for n in narzedzia._wszystkie() if n.nazwa.startswith("specjalista_")} <= pochodzenie.Z_KANALU
    assert z(p, "specjalista_oddaj", {"komu": "Marketing"}) == z(p, "specjalista_pokaz", {}) == set()
    w_dm = praca_w(Gdzie("U_ANIA", "slack:T1", prywatna=True), zadanie())
    assert z(w_dm, "specjalista_pokaz", {}) == {"prywatne"}
    assert z(p, "dysk_czytaj", {}) == {"komputer"}
    assert z(p, "czegos_nie_znamy", {}) == {pochodzenie.INNE}  # nieznane narzędzie to obce źródło
    assert z(p, "notion__szukaj", {}) == {"aplikacja:notion"}
    assert z(p, "rozmowa_szukaj", {"kanal": "#Sprzedaz"}) == {"rozmowa:sprzedaz"}
    assert z(p, "powloka_uruchom", {}) == {"dane"}
    assert z(p, "rozmowa_szukaj", "zepsute") == {"rozmowa"}
    assert pochodzenie.na_starcie(p, wznowione=True, sam_czyta=False) == {pochodzenie.INNE}
    assert pochodzenie.na_starcie(p, wznowione=False, sam_czyta=True) == {pochodzenie.INNE}
    assert pochodzenie.po_ludzku({"poczta", "strona"}, False) == "z poczty i z przeglądarki"


def test_lista_narzedzi_kanalu_to_prawdziwe_nazwy():
    assert pochodzenie.Z_KANALU <= {n.nazwa for n in narzedzia._wszystkie()}


def test_notatka_z_poczty_nie_udaje_tresci_kanalu(zespol):
    zadanie()

    def z_notatka(p, _):
        zrob(p, "poczta_szukaj")
        zrob(p, "rutyna_notatka", tekst="klient chce ofertę za 1200 zł")
        return "Dzień dobry."

    zespol.gra(z_notatka)
    dzien(zespol)
    kliknij(karta(zespol))
    assert zespol.kanal.w_rozmowie(C) == ["Dzień dobry."]
    zespol.gra(czytaj("rozmowa_szukaj"))  # ma notatkę z poczty w poleceniu, więc dalej pyta
    dzien(zespol, 1)
    assert len(zespol.kanal.w_rozmowie(C)) == 1 and len(zespol.karty) == 2


def test_nastepne_uruchomienie_nie_zna_wpisu_ktory_nie_wyszedl(zespol):
    id_ = zadanie()
    zespol.gra(czytaj("poczta_szukaj", "Oferta dla Nowaka: 1200 zł."))
    dzien(zespol)
    zespol.gra(czytaj("rozmowa_szukaj"))
    dzien(zespol, 1)
    assert "Nowaka" not in zespol.polecenia[1] and "nie trafił na kanał" in zespol.polecenia[1]
    assert zespol.kanal.w_rozmowie(C) == [USTALENIA]
    przebieg.zapisz(id_, wynik="Oferta dla Nowaka", wpis=zespol.karty[0][1], pochodzenie={"poczta"})
    kliknij(szkice.szkic(zespol.karty[0][1]))  # po kliknięciu kanał już ją widział
    dzien(zespol, 2)
    assert "Nowaka" in zespol.polecenia[2]


def test_stary_zapis_bez_pochodzenia_liczy_sie_jako_obcy(zespol):
    id_ = zadanie(zgoda=False)
    przebieg._nadpisz(id_, {"notatka": "x"})
    assert przebieg.pochodzenie(id_) == {pochodzenie.INNE}
    przebieg._nadpisz(id_, {"wynik": "x"})
    assert przebieg.pochodzenie(id_) == set()


# --- pliki, brak łącza, usunięte zadanie ------------------------------------------------------------------------------
def test_pliki_ida_z_wpisem_po_kliknieciu(zespol, tmp_path):
    id_ = zadanie()
    f = tmp_path / "zestawienie.xlsx"
    f.write_bytes(b"x")
    cel = zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, USTALENIA, (f,), {"poczta"})
    f.unlink()  # pliki pracy znikają, a karta czeka
    sz = szkice.szkic(cel.wpis)
    assert "Pliki: zestawienie.xlsx" in sz.podglad
    (kopia,) = sz.argumenty["_pliki"]
    assert Path(kopia).parent.parent.name in przechowywanie.CZEKAJACE_NA_ZGODE
    assert kliknij(sz).stan == szkice.WYKONANY
    ((m, nazwy),) = zespol.pliki
    assert nazwy == ["zestawienie.xlsx"] and m.rozmowa == C and m.watek


def test_plik_spoza_kopii_nie_wychodzi(zespol, tmp_path):
    id_ = zadanie()
    sz = szkice.szkic(zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, USTALENIA, (), {"poczta"}).wpis)
    obcy = tmp_path / "tajne.txt"
    obcy.write_text("x")
    szkice.uzupelnij(sz.id, {"_pliki": [str(obcy)]})
    assert kliknij(sz).stan == szkice.BLAD
    assert zespol.kanal.w_rozmowie(C) == [] and zespol.pliki == []


def test_bez_lacza_zostaje_jedna_karta_i_to_samo_pochodzenie(zespol, monkeypatch):
    """Wiadomość z kartą nie wyszła: każda próba robi nową kartę, a po powrocie łącza czeka dokładnie jedna."""
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0,))
    monkeypatch.setattr(kolejka, "TIK", 0.02)
    zadanie()
    zespol.gra(czytaj("poczta_szukaj"))
    dobry, proby = zespol.kanal.napisz, []

    def zrywa(rozmowa, tekst):
        proby.append(rozmowa)
        return bez_sieci() if len(proby) < 5 else dobry(rozmowa, tekst)

    zespol.kanal.napisz = zrywa
    dzien(zespol)
    czekaj_az(lambda: len(zespol.karty) == 1)
    assert set(proby) == {"U_ANIA"} and len(proby) == 5 and len(zespol.polecenia) == 1
    (sz,) = szkice.czekajace(ANIA)
    assert sz.id == zespol.karty[0][1] and "z poczty" in zespol.kanal.w_rozmowie("U_ANIA")[0]
    czekaj_az(lambda: przebieg.odczytaj(1).get("wpis") == sz.id)


def test_wynik_oddany_pozniej_pamieta_pochodzenie():
    p = oddawanie.paczka(Odpowiedz("x"), "gotowe", None, pochodzenie=["poczta"])
    assert oddawanie.Paczka(**vars(p)).pochodzenie == ["poczta"]
    assert oddawanie.paczka(Odpowiedz("x"), "gotowe", None).pochodzenie is None


def test_usuniete_zadanie_wycofuje_karte_i_klik_nic_nie_wysyla(zespol):
    id_ = zadanie()
    sz = szkice.szkic(zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, USTALENIA, (), {"poczta"}).wpis)
    rutyny.usun(id_)
    klik = szkice.zatwierdz(sz.id, ANIA, wybor=wpis_na_kanal.ZAWSZE)
    assert not klik.ok and klik.stan == szkice.ODRZUCONY and "został wycofany" in klik.tekst
    assert szkice.szkic(sz.id).wycofana == czekajace_karty.BEZ_ZADANIA
    assert zespol.kanal.w_rozmowie(C) == [] and zgody.lista(ANIA) == []


def test_klik_tuz_przed_usunieciem_zadania_wpis_idzie_ale_zgody_nie_ma(zespol, monkeypatch):
    """Klik wygrał z usuwaniem: ten jeden wpis człowiek zatwierdził, ale zadania, którego dotyczy „zawsze”, już nie ma."""
    id_ = zadanie()
    sz = szkice.szkic(zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, USTALENIA, (), {"poczta"}).wpis)
    monkeypatch.setattr(czekajace_karty, "zdejmij_zadania", lambda *_a: [])
    rutyny.usun(id_)
    po = kliknij(sz, wpis_na_kanal.ZAWSZE)
    assert zespol.kanal.w_rozmowie(C) == [USTALENIA] and "przy następnym znowu zapytam" in po.wynik
    assert zgody.lista(ANIA) == []


def test_dlugi_wpis_osoba_widzi_w_calosci_przed_kliknieciem(zespol):
    id_ = zadanie()
    dlugi = "Oferta. " + "ustalenie " * 400
    cel = zgody_rutyn.cel_wysylki(id_, zespol.kanal, KANAL, dlugi, (), {"poczta"})
    assert cel.tekst.endswith(dlugi)


# --- wynik w języku, którego kod nie zna ------------------------------------------------------------------------------
PO_NIEMIECKU = (
    "Guten Tag zusammen, heute haben wir mit dem Kunden über den neuen Laden gesprochen und alles ist fertig."
)


def z_poczty(tekst: str, *w_tresci: str):
    """Wynik z poczty, na którą ta osoba już się zgodziła; opis treści tylko, gdy model go podał."""

    def praca(p, _):
        zrob(p, "poczta_szukaj")
        if w_tresci:
            assert zrob(p, "rutyna_co_w_wyniku", w_tresci=list(w_tresci))[1] is False
        return tekst

    return praca


def test_inny_jezyk_pyta_raz_a_po_kliknieciu_idzie_sam(zespol):
    zadanie()
    zespol.gra(z_poczty(PO_NIEMIECKU))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == []
    sz = karta(zespol)
    assert "zawsze" in dict(sz.wybory)
    kliknij(sz, wpis_na_kanal.ZAWSZE)
    ile = len(zespol.karty)
    for n in (1, 2):
        zespol.gra(z_poczty(PO_NIEMIECKU))
        dzien(zespol, n)
    assert len(zespol.karty) == ile and zespol.kanal.w_rozmowie(C) == [PO_NIEMIECKU] * 3


def test_opis_modelu_zaostrza_wynik_w_innym_jezyku(zespol):
    zadanie()
    zespol.gra(z_poczty(PO_NIEMIECKU, "umowa"))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == []
    assert "z poczty" in zespol.kanal.w_rozmowie("U_ANIA")[0]


def test_wynik_oddany_pozniej_pamieta_opis():
    p = oddawanie.paczka([Odpowiedz("x")], "gotowe", None, pochodzenie=["poczta"], opisane=["umowa"])
    assert oddawanie.Paczka(**vars(p)).opisane == ["umowa"]
