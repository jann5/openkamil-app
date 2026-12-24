"""To samo działanie w jednym zleceniu nie dzieje się drugi raz: rozstrzyga zapis w szkicach, nie pamięć modelu."""

import dataclasses
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from openkamil import config, karta_zbiorcza, kolejka, narzedzia, powtorki, szkice, zgoda, zgody
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Szkic, ZlecenieWKolejce
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.szkice import Podglad

ANIA = "slack:T1:UANIA"
WATEK = Miejsce("slack", "T1", "D1", "1700000000.0001")
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA", prywatna=True)
KAZAL = "napisz do Marka, że spotkanie jest o 10"
CYTAT = {narzedzia.ZGODA: KAZAL}
TRESC = "Cześć Marku, spotkanie jest jutro o 10 w sali na parterze."
INACZEJ = "Cześć Marku! Spotkanie jest jutro o 10, w sali na parterze."


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def napisz(monkeypatch):
    wyslane = []

    def wyslij(_p, a):
        if a["tekst"] == "zepsute":
            raise narzedzia.BladPamieci("nie ma takiego kanału")
        wyslane.append(a)
        return f"wysłane do {a['do']}"

    n = narzedzia.Narzedzie(
        "probna_wiadomosc",
        "x",
        {"do": ("string", True, "do kogo"), "tekst": ("string", True, "treść")},
        wyslij,
        podglad=lambda _p, a: Podglad(f"Wysłać do {a['do']}?", a["tekst"]),
        dzialanie=lambda p, a: zgody.Dzialanie(
            p.zlecajacy, zgody.SLACK_DM, (f"slack:T1:{a['do']}",), a["tekst"], narzedzie="probna_wiadomosc"
        ),
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, n])
    return n, wyslane


def proba(zlecenie="z1", slowa=(KAZAL,)):
    """Jedno podejście do zlecenia: każdy powrót po przerwie to nowa praca z tym samym numerem."""
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=slowa, zlecenie=zlecenie)


def szkicow():
    with sesja() as s:
        return s.query(Szkic).count()


def test_po_powrocie_ta_sama_wiadomosc_nie_idzie_drugi_raz(napisz):
    n, wyslane = napisz
    a = {"do": "marek", "tekst": TRESC, **CYTAT}
    assert "wysłane do marek" in narzedzia._uruchom(proba(), n, a)
    druga = narzedzia._uruchom(proba(), n, {**a, "tekst": TRESC + "  \n"})  # odstępy nic nie zmieniają
    assert "To już zrobione w tym zleceniu o " in druga and "wysłane do marek" in druga
    assert "najpierw_pokaz=true" in druga  # droga, gdy człowiek naprawdę chce drugi raz
    assert len(wyslane) == 1 and szkicow() == 1
    assert "_zlecenie" not in wyslane[0]  # narzędzie nie widzi naszego zapisu


def test_nowe_zlecenie_i_inny_odbiorca_ida_normalnie(napisz):
    n, wyslane = napisz
    a = {"do": "marek", "tekst": TRESC, **CYTAT}
    narzedzia._uruchom(proba("z1"), n, a)
    narzedzia._uruchom(proba("z2"), n, a)  # człowiek kazał jeszcze raz w nowej wiadomości
    narzedzia._uruchom(proba("z1"), n, {**a, "do": "ola"})
    narzedzia._uruchom(proba(None), n, a)  # bez numeru zlecenia nic nie zgadujemy
    assert [x["do"] for x in wyslane] == ["marek", "marek", "ola", "marek"]


def test_czlowiek_moze_zatwierdzic_powtorke_na_karcie(napisz):
    n, wyslane = napisz
    a = {"do": "marek", "tekst": TRESC}
    narzedzia._uruchom(proba(), n, {**a, **CYTAT})
    p = proba()
    assert "czeka na zgodę" in narzedzia._uruchom(p, n, {**a, "najpierw_pokaz": True})
    sz = szkice.szkic(p.szkice[0])
    assert sz.podglad.startswith("Uwaga: to samo już zrobiłem w tym zleceniu o ") and TRESC in sz.podglad
    assert len(wyslane) == 1
    assert szkice.zatwierdz(sz.id, ANIA).ok and len(wyslane) == 2


def test_po_powrocie_do_kopii_kazda_wysylka_czeka_na_karte(napisz):
    """Kopia danych nie wie, co już wyszło: ani słowa z wiadomości, ani zgoda stała nie wysyłają bez człowieka."""
    n, wyslane = napisz
    a = {"do": "marek", "tekst": TRESC, **CYTAT}
    d = zgody.Dzialanie(ANIA, zgody.SLACK_DM, ("slack:T1:marek",), TRESC, narzedzie="probna_wiadomosc")
    zgody.udziel(d, zgody.Przycisk(ANIA))
    p = proba(powtorki.PO_KOPII + "z1")
    assert "czeka na zgodę" in narzedzia._uruchom(p, n, a) and wyslane == []
    sz = szkice.szkic(p.szkice[0])
    assert sz.podglad.startswith(powtorki.MOGLO_WYJSC) and TRESC in sz.podglad
    assert szkice.zatwierdz(sz.id, ANIA).ok and len(wyslane) == 1
    assert "To już zrobione" in narzedzia._uruchom(proba(powtorki.PO_KOPII + "z1"), n, a)


def test_ostrzezenie_na_karcie_jest_w_jezyku_osoby(napisz):
    n, _ = napisz
    a = {"do": "marek", "tekst": TRESC}
    slowa = ("Please write to Mark that the meeting is at 10",)
    p = proba(powtorki.PO_KOPII + "z1", slowa)
    narzedzia._uruchom(p, n, a)
    podglad = szkice.szkic(p.szkice[0]).podglad
    assert powtorki.MOGLO_WYJSC not in podglad and "backup" in podglad.split("\n\n")[0]
    assert podglad.endswith(TRESC)  # treść wiadomości zostaje, jaka była


def test_zapis_z_kopii_dalej_chroni_przed_powtorka(napisz):
    n, wyslane = napisz
    a = {"do": "marek", "tekst": TRESC, **CYTAT}
    narzedzia._uruchom(proba("z1"), n, a)  # wysłane, zanim powstała kopia
    assert "To już zrobione" in narzedzia._uruchom(proba(powtorki.PO_KOPII + "z1"), n, a) and len(wyslane) == 1


def test_wiadomosc_napisana_od_nowa_po_przerwie_tez_jest_rozpoznana(napisz):
    n, wyslane = napisz
    narzedzia._uruchom(proba(), n, {"do": "marek", "tekst": TRESC, **CYTAT})
    druga = narzedzia._uruchom(proba(), n, {"do": "marek", "tekst": INACZEJ, **CYTAT})
    assert "To już wysłane w tym zleceniu o " in druga and TRESC in druga and len(wyslane) == 1


@pytest.mark.parametrize(
    "pierwsza,druga",
    [
        (TRESC, "Marku, wyślij mi proszę numer zamówienia."),
        ("Przypominam o fakturze 12, termin mija w piątek.", "Przypominam o fakturze 13, termin mija w piątek."),
    ],
)
def test_inna_wiadomosc_do_tej_samej_osoby_idzie(napisz, pierwsza, druga):
    n, wyslane = napisz
    for tekst in (pierwsza, druga):
        narzedzia._uruchom(proba(), n, {"do": "marek", "tekst": tekst, **CYTAT})
    assert [x["tekst"] for x in wyslane] == [pierwsza, druga]


def test_podobne_wiadomosci_w_jednym_ciagu_ida(napisz):
    n, wyslane = napisz
    p = proba()
    for tekst in (TRESC, INACZEJ):
        narzedzia._uruchom(p, n, {"do": "marek", "tekst": tekst, **CYTAT})
    assert len(wyslane) == 2


def test_dzialanie_urwane_w_trakcie_najpierw_trzeba_sprawdzic(napisz):
    n, wyslane = napisz
    a = {"do": "marek", "tekst": TRESC, **CYTAT}
    narzedzia._uruchom(proba(), n, a)
    with sesja() as s:
        s.query(Szkic).update({"stan": szkice.ZATWIERDZONY, "wynik": None})
    druga = narzedzia._uruchom(proba(), n, a)
    assert "nie znam wyniku" in druga and "sprawdź odczytem" in druga and len(wyslane) == 1


def test_nieudane_wolno_powtorzyc(napisz):
    n, wyslane = napisz
    a = {"do": "marek", "tekst": "zepsute", **CYTAT}
    for _ in range(2):
        assert "nie ma takiego kanału" in narzedzia._uruchom(proba(), n, a)
    assert wyslane == [] and szkicow() == 2


def test_karta_ktora_czeka_nie_ma_blizniaczki(napisz):
    n, wyslane = napisz
    a = {"do": "marek", "tekst": TRESC}
    karty = []
    for tekst in (TRESC, TRESC, INACZEJ):
        p = proba(slowa=("x",))
        wynik = narzedzia._uruchom(p, n, {**a, "tekst": tekst})
        karty.append(p.szkice)
    assert "już czeka na zgodę" in wynik
    assert karty[0] == karty[1] == karty[2] and szkicow() == 1 and wyslane == []


@pytest.mark.parametrize("najpierw_bez_numeru", [True, False])
def test_poprawiona_wersja_po_przerwie_zajmuje_miejsce_karty_ktora_czeka(napisz, najpierw_bez_numeru):
    """Poprawka to nie powtórka: ochrona przed drugą wysyłką nie zatrzymuje nowej treści, gdy Kamil wskazał kartę."""
    n, wyslane = napisz
    p = proba(slowa=("pokaż mi najpierw wiadomość do Marka",))
    narzedzia._uruchom(p, n, {"do": "marek", "tekst": TRESC})
    (stara,) = p.szkice
    poprawka = {"do": "marek", "tekst": TRESC.replace("na parterze", "na piętrze")}

    p = proba(slowa=("jednak na piętrze",))
    if najpierw_bez_numeru:
        wynik = narzedzia._uruchom(p, n, poprawka)
        assert "już czeka na zgodę" in wynik and f"zamiast={stara}" in wynik  # droga dalej
    narzedzia._uruchom(p, n, {**poprawka, "zamiast": stara})
    (nowa,) = p.szkice
    assert "na piętrze" in szkice.szkic(nowa).podglad and not szkice.zatwierdz(stara, ANIA).ok
    assert szkice.zatwierdz(nowa, ANIA).ok and [x["tekst"] for x in wyslane] == [poprawka["tekst"]]


def test_narzedzie_powtarzalne_dziala_za_kazdym_razem(napisz):
    n, wyslane = napisz
    n = dataclasses.replace(n, powtarzalne=True)
    for _ in range(2):
        narzedzia._uruchom(proba(), n, {"do": "marek", "tekst": TRESC, **CYTAT})
    assert len(wyslane) == 2


def test_numer_zlecenia_przezywa_restart_i_dalszy_ciag():
    zl = Zlecenie(WATEK, "UANIA", "zrób raport", [], prywatna=True)

    def w_kolejce(id_, zlecenie):
        return ZlecenieWKolejce(
            id=id_,
            kanal="slack",
            zespol="T1",
            rozmowa="D1",
            watek="1.1",
            zlecajacy="UANIA",
            dane=kolejka.zapisz(zlecenie, "1.1"),
            utworzono=datetime(2026, 12, 22, 0, 30, tzinfo=UTC),
        )

    pierwszy, po_restarcie = (kolejka.odczytaj(w_kolejce(7, zl))[0].ciag for _ in range(2))
    assert pierwszy == po_restarcie == "z7-1222003000"
    # praca po karcie to wciąż to samo zlecenie
    assert kolejka.odczytaj(w_kolejce(9, dataclasses.replace(zl, ciag=pierwszy)))[0].ciag == pierwszy


def test_dokoncz_napisane_w_watku_to_dalszy_ciag_tej_samej_pracy():
    k = kolejka.KolejkaZlecen()
    zl = Zlecenie(
        dataclasses.replace(WATEK, watek="1700000000.0077"), "UANIA", "wyślij i zrób raport", [], prywatna=True
    )

    def ciag(z):
        id_ = k.dodaj(SimpleNamespace(), z, "1")
        with sesja() as s:
            return id_, kolejka.odczytaj(s.get(ZlecenieWKolejce, id_))[0].ciag

    def stan(id_, nowy):
        with sesja() as s:
            s.get(ZlecenieWKolejce, id_).stan = nowy

    id_, pierwszy = ciag(zl)
    stan(id_, kolejka.PRZERWANE)
    drugie, dalszy = ciag(dataclasses.replace(zl, tekst="dokończ"))
    assert dalszy == pierwszy
    # ktoś inny w tym samym wątku i zadanie po skończonej pracy to nowe zlecenia
    stan(drugie, kolejka.PRZERWANE)
    assert ciag(dataclasses.replace(zl, zlecajacy="UMAREK"))[1] != pierwszy
    stan(drugie, kolejka.GOTOWE)
    assert ciag(dataclasses.replace(zl, tekst="napisz jeszcze raz"))[1] != pierwszy


def test_co_juz_zrobione_wynika_z_zapisu_tego_zlecenia(napisz):
    n, _ = napisz
    for komu, zlecenie in (("marek", "z1"), ("ola", "z1"), ("jan", "z2")):
        narzedzia._uruchom(proba(zlecenie), n, {"do": komu, "tekst": TRESC, **CYTAT})
    narzedzia._uruchom(proba("z1"), n, {"do": "ewa", "tekst": "zepsute", **CYTAT})  # nieudane nie jest zrobione
    assert powtorki.zrobione(ANIA, "z1") == ("wysłane do marek", "wysłane do ola")
    assert powtorki.zrobione("slack:T1:UMAREK", "z1") == () and powtorki.zrobione(ANIA, None) == ()


@pytest.mark.parametrize(
    ("wynik", "krotko"),
    [
        ("Wpis jest na kanale #oferty.\nLink: https://x.test/a/b", "Wpis jest na kanale #oferty"),
        ("Zapisane: /Users/ania/Moje pliki/oferta v2.docx. Otwórz go.", "Zapisane: oferta v2.docx"),
        ("Dodane 24.12 o 9:30. Zaproszenia poszły.", "Dodane 24.12 o 9:30"),
        ("x" * 300, "x" * 139 + "…"),
    ],
)
def test_opis_zrobionego_jest_krotki(wynik, krotko):
    assert powtorki.krotko(wynik) == krotko


def test_odcisk_pomija_puste_pola_i_nasze_klucze():
    assert powtorki.odcisk({"a": "x  y", "b": None, "_zlecenie": {"id": "z1"}}) == powtorki.odcisk({"a": "x y"})
    assert powtorki.odcisk({"a": "x"}) != powtorki.odcisk({"a": "y"})


# --- wspólna karta: kilka działań, jedno kliknięcie ---------------------------------------------------------------------
@pytest.fixture
def wspolna(napisz, monkeypatch):
    n, wyslane = napisz
    n = dataclasses.replace(n, razem=karta_zbiorcza.lista)
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA[:-1], n])
    return n, wyslane


def karta_z(n, *wpisy):
    p = proba()
    for do, tekst in wpisy:
        narzedzia._uruchom(p, n, {"do": do, "tekst": tekst})
    (id_,) = p.szkice
    return id_


def test_po_wspolnej_karcie_kazde_dzialanie_pamieta_swoj_wynik(wspolna):
    n, wyslane = wspolna
    id_ = karta_z(n, ("marek", TRESC), ("ola", "zepsute"))
    assert powtorki.numer(szkice.szkic(id_)) == "z1"  # dalszy ciąg po karcie to wciąż to samo zlecenie
    assert szkice.zatwierdz(id_, ANIA).ok
    assert "To już zrobione w tym zleceniu" in narzedzia._uruchom(proba(), n, {"do": "marek", "tekst": TRESC, **CYTAT})
    assert "Nie udało się" in narzedzia._uruchom(proba(), n, {"do": "ola", "tekst": "zepsute", **CYTAT})
    assert [x["do"] for x in wyslane] == ["marek"]


def test_wspolna_karta_przerwana_zamknieciem_aplikacji(wspolna):
    n, wyslane = wspolna
    id_ = karta_z(n, ("marek", TRESC), ("ola", "druga sprawa"), ("jan", "trzecia sprawa"))
    with sesja() as s:
        s.get(Szkic, id_).stan = szkice.ZATWIERDZONY
    szkice.uzupelnij(id_, {karta_zbiorcza.DZIENNIK: {"teraz": 1, "zrobione": [0], "nieudane": []}})
    szkice.po_restarcie()
    wyniki = [
        narzedzia._uruchom(proba(), n, {"do": do, "tekst": tekst, **CYTAT})
        for do, tekst in (("marek", TRESC), ("ola", "druga sprawa"), ("jan", "trzecia sprawa"))
    ]
    assert "To już zrobione" in wyniki[0]
    assert "nie znam wyniku" in wyniki[1]  # mogło zdążyć pójść: najpierw sprawdzenie
    assert "wysłane do jan" in wyniki[2] and [x["do"] for x in wyslane] == ["jan"]


def test_slowa_zatwierdzaja_tylko_swoje_dzialanie_z_czekajacej_karty(wspolna):
    n, wyslane = wspolna
    id_ = karta_z(n, ("marek", TRESC), ("ola", "druga sprawa"))
    p = proba()
    assert "wysłane do marek" in narzedzia._uruchom(p, n, {"do": "marek", "tekst": TRESC, **CYTAT})
    assert [x["do"] for x in wyslane] == ["marek"] and szkice.szkic(id_) is None
    (nowa,) = p.szkice
    assert [x["argumenty"]["do"] for x in karta_zbiorcza.pozycje(szkice.szkic(nowa))] == ["ola"]
    assert szkice.zatwierdz(nowa, ANIA).ok and [x["do"] for x in wyslane] == ["marek", "ola"]


def test_powtorzone_wywolanie_nie_dopisuje_drugiej_pozycji(wspolna):
    n, _ = wspolna
    p = proba()
    for do in ("marek", "ola", "marek"):
        assert "czeka na zgodę" in narzedzia._uruchom(p, n, {"do": do, "tekst": "ta sama sprawa"})
    (id_,) = p.szkice
    assert sorted(x["argumenty"]["do"] for x in karta_zbiorcza.pozycje(szkice.szkic(id_))) == ["marek", "ola"]


def test_wspolna_karta_mowi_komu_i_gdzie(wspolna, monkeypatch):
    n, _ = wspolna
    n = dataclasses.replace(
        n, podglad=lambda _p, a: Podglad("Wysłać?", a["tekst"], komu=a["do"].title(), dokad="Telegram")
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA[:-1], n])
    o = zgoda.opis(szkice.szkic(karta_z(n, ("marek", "jedno"), ("ola", "drugie"))))
    assert (o.komu, o.gdzie) == ("Marek, Ola", "Telegram")
