"""Podpis pod mailami: ustawiany w oknie albo zdaniem, bez ponownego logowania i bez powtórzonego nazwiska."""

# ruff: noqa: F811  (fixtury z innych testów poczty)

import pytest

from openkamil import narzedzia, szkice
from openkamil.jezyk_okna import po_angielsku
from openkamil.pamiec import BladPamieci
from openkamil.poczta import konta, podpis, porzadek, smtp
from tests.test_poczta import api  # noqa: F401
from tests.test_poczta_wysylka import JA, KLIENT, baza, konto, praca  # noqa: F401
from tests.test_porzadek_poczty import JA as SKRZYNKA
from tests.test_porzadek_poczty import Atrapa, mail, skrzynka  # noqa: F401

ANNA = "Anna Kowalska\nBiuro Rachunkowe\ntel. 600 000 000"


def test_czysty_bez_kreski_i_pustych_brzegow():
    assert podpis.czysty("\r\n-- \r\nAnna  \r\n\r\n\r\n\r\nBiuro\r\n\r\n") == "Anna\n\nBiuro"
    assert podpis.czysty(None) == podpis.czysty(" \n--\n ") == ""
    with pytest.raises(BladPamieci, match="najwyżej 2000 znaków"):
        podpis.czysty("a" * 2001)


@pytest.mark.parametrize(
    ("tresc", "wynik"),
    [
        ("Dzień dobry,\nwysyłam.\n\nPozdrawiam", "Dzień dobry,\nwysyłam.\n\nPozdrawiam\n\n-- \n" + ANNA),
        ("Wysyłam.\n\nPozdrawiam,\nAnna Kowalska\n", "Wysyłam.\n\nPozdrawiam,\n\n-- \n" + ANNA),
        ("Wysyłam.\n\nPozdrawiam\n\nanna kowalska,\nBiuro Rachunkowe", "Wysyłam.\n\nPozdrawiam\n\n-- \n" + ANNA),
        ("Szukam osoby: Anna Kowalska, czy pracuje?", "Szukam osoby: Anna Kowalska, czy pracuje?\n\n-- \n" + ANNA),
        ("Hej\n\n" + ANNA, "Hej\n\n" + ANNA),
        ("Anna Kowalska", "Anna Kowalska\n\n-- \n" + ANNA),
    ],
)
def test_dopisz_nazwisko_jest_raz(tresc, wynik):
    assert podpis.dopisz(tresc, ANNA) == wynik


def test_dopisz_bez_podpisu_nic_nie_zmienia():
    assert podpis.dopisz("Hej\n", " ") == "Hej\n"


def test_znajduje_podpis_z_gmaila_bez_linkow_i_dopisku_telefonu():
    stopka = "\n\nPozdrawiam,\n\n-- \nAnna Kowalska\nwww.biuro.test <https://biuro.test/>\n[image: logo]"
    maile = [f"Dzień dobry,\nsprawa numer {i}.{stopka}" for i in range(4)]
    maile[1] += "\n\nWysłano z iPhone'a"
    assert podpis.z_maili(maile) == "Anna Kowalska\nwww.biuro.test"


def test_ten_sam_list_do_wielu_osob_i_same_pozdrowienia_to_nie_podpis():
    assert podpis.z_maili(["Zapraszam na święta.\nW piątek o 12.\nPozdrawiam"] * 9) == ""
    assert podpis.z_maili(["Tak, zgoda.\nPozdrawiam", "Wyślę jutro.\nPozdrawiam", "Nie da się.\nPozdrawiam"]) == ""
    assert podpis.z_maili(["Jeden mail.\nAnna Kowalska"]) == podpis.z_maili([]) == ""


def test_odpowiedzi_bez_podpisu_nie_przeszkadzaja_a_klauzula_zostaje():
    klauzula = f"\nZ poważaniem\n{ANNA}\n--\nTa wiadomość jest poufna."
    maile = [f"Treść {i}{klauzula}" for i in range(3)] + [f"Dobrze, zrobię {i}." for i in range(5)]
    assert podpis.z_maili(maile) == f"{ANNA}\n--\nTa wiadomość jest poufna."


# --- skrzynka ---------------------------------------------------------------------------------------------------------
def test_ponowne_logowanie_zostawia_podpis_i_nazwe():
    konta.dodaj(konto(podpis=ANNA), "stare")
    ponownie = konto()
    ponownie = type(ponownie)(**{**vars(ponownie), "nazwa": "", "podpis": ""})
    k = konta.dodaj(ponownie, "nowe")
    assert (k.podpis, k.nazwa, konta.haslo(k)) == (ANNA, "Biuro Testowe", "nowe")
    assert konta.lista()[0].podpis == ANNA


def test_zmiana_nie_rusza_hasla_ani_reszty():
    k = konta.dodaj(konto(), "tajne")
    z = konta.zmien(k.id, podpis=f"--\n{ANNA}\n")
    assert (z.podpis, z.nazwa, z.adres) == (ANNA, k.nazwa, k.adres) and konta.haslo(z) == "tajne"
    z = konta.zmien(k.id, nazwa=" Anna \n Kowalska ")
    assert (z.podpis, z.nazwa) == (ANNA, "Anna Kowalska")
    assert konta.zmien(k.id, podpis="").podpis == ""
    with pytest.raises(BladPamieci, match="usunięta"):
        konta.zmien("nie-ma", podpis="x")


def test_mail_wychodzi_z_podpisem():
    k = konta.dodaj(konto(podpis=ANNA), "tajne")
    m = smtp.zbuduj(k, do=(KLIENT,), temat="Oferta", tresc="Wysyłam ofertę.\n\nPozdrawiam\nAnna Kowalska")
    tekst = m.get_body().get_content()
    assert tekst.count("Anna Kowalska") == 1 and tekst.rstrip().endswith("Pozdrawiam\n\n-- \n" + ANNA)


# --- okno aplikacji ---------------------------------------------------------------------------------------------------
def test_okno_zapisuje_i_usuwa_podpis(api):
    k = konta.dodaj(konto(), "tajne")
    r = api.patch(f"/ai/poczta/{k.id}", json={"podpis": f"{ANNA}\n\n", "nazwa": "Anna"})
    assert r.status_code == 200 and (r.json()["podpis"], r.json()["nazwa"]) == (ANNA, "Anna")
    assert "tajne" not in r.text and api.get("/ai/poczta").json()[0]["podpis"] == ANNA
    assert api.patch(f"/ai/poczta/{k.id}", json={"podpis": ""}).json()["podpis"] == ""
    assert konta.lista()[0].nazwa == "Anna"
    r = api.patch(f"/ai/poczta/{k.id}", json={"podpis": "a" * 2500})
    assert r.status_code == 400 and "Skróć go" in r.json()["detail"]
    assert api.patch("/ai/poczta/nie-ma", json={"podpis": "x"}).status_code == 404


def test_obca_strona_nie_zmieni_podpisu_ani_go_nie_przeczyta(api):
    k = konta.dodaj(konto(podpis=ANNA), "tajne")
    obca = {"Origin": "https://zla.example"}
    assert api.patch(f"/ai/poczta/{k.id}", json={"podpis": "x"}, headers=obca).status_code == 403
    assert api.get(f"/ai/poczta/{k.id}/podpis", headers=obca).status_code == 403
    assert konta.lista()[0].podpis == ANNA


def test_okno_znajduje_podpis_w_wyslanych_i_niczego_nie_zapisuje(api, skrzynka):
    wyslane = [
        mail(od=SKRZYNKA, do=f"k{i}@klient.test", dni=i + 1, tresc=f"Sprawa {i} załatwiona.\n\nPozdrawiam\n{ANNA}")
        for i in range(3)
    ]
    skrzynka(wyslane=wyslane)
    [k] = konta.lista()
    assert api.get(f"/ai/poczta/{k.id}/podpis").json() == {"podpis": ANNA}
    assert konta.lista()[0].podpis == ""
    skrzynka(wyslane=wyslane[:1])
    assert api.get(f"/ai/poczta/{k.id}/podpis").json() == {"podpis": ""}
    assert api.get("/ai/poczta/nie-ma/podpis").status_code == 404


def test_bez_wyslanych_pusto_a_awaria_to_blad(api, skrzynka, monkeypatch):
    skrzynka()
    [k] = konta.lista()
    monkeypatch.setattr(Atrapa, "pudla", {"inbox": []})
    assert api.get(f"/ai/poczta/{k.id}/podpis").json() == {"podpis": ""}
    monkeypatch.setattr(porzadek, "styl", lambda _k: (_ for _ in ()).throw(BladPamieci("Połączenie przerwane.")))
    r = api.get(f"/ai/poczta/{k.id}/podpis")
    assert (r.status_code, r.json()["detail"]) == (400, "Połączenie przerwane.")


# --- zdaniem do Kamila ------------------------------------------------------------------------------------------------
def ustaw(p, tekst):
    return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_podpis", p=p), {"podpis": tekst})


def test_podpis_podany_doslownie_zapisuje_sie_od_razu():
    konta.dodaj(konto(), "tajne")
    p = praca(f"ustaw mi taki podpis pod mailami:\n{ANNA}")
    assert "Podpis zapisany" in ustaw(p, ANNA)
    assert konta.lista()[0].podpis == ANNA and not p.szkice


@pytest.mark.usefixtures("najpierw_karta")
def test_wymyslony_podpis_czeka_na_karcie_po_polsku_i_angielsku():
    konta.dodaj(konto(podpis="Stary podpis"), "tajne")
    p = praca("ustaw mi ładny podpis pod mailami")
    ustaw(p, ANNA)
    assert konta.lista()[0].podpis == "Stary podpis" and len(p.szkice) == 1
    s = szkice.szkic(p.szkice[0])
    assert ANNA in s.podglad and "Dotychczasowy podpis:\nStary podpis" in s.podglad
    assert po_angielsku(s.tytul, karta=True) == "Set the signature for emails from biuro@test.local"
    w = szkice.zatwierdz(p.szkice[0], JA)
    assert "Podpis zapisany." in w.tekst and konta.lista()[0].podpis == ANNA
    assert "Signature saved. From now on it’s under every email from" in po_angielsku(w.tekst, karta=True)


@pytest.mark.usefixtures("najpierw_karta")
def test_usuniecie_i_taki_sam_podpis():
    konta.dodaj(konto(podpis=ANNA), "tajne")
    p = praca("usuń podpis pod mailami")
    with pytest.raises(BladPamieci, match="dokładnie taki"):
        ustaw(p, ANNA)
    ustaw(p, "")
    w = szkice.zatwierdz(p.szkice[0], JA)
    assert "Usunięto podpis." in w.tekst and konta.lista()[0].podpis == ""


def test_skrzynki_i_styl_mowia_o_podpisie(skrzynka):
    skrzynka(
        wyslane=[
            mail(od=SKRZYNKA, do=f"k{i}@klient.test", tresc=f"Sprawa {i} jest załatwiona.\n{ANNA}") for i in range(3)
        ]
    )
    p = praca("jak piszę maile?")
    t = narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_styl", p=p), {})
    assert "poczta_podpis" in t and "tel. 600 000 000" in t
    assert "bez podpisu pod mailami" in narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_skrzynki", p=p), {})
    konta.zmien(konta.lista()[0].id, podpis=ANNA)
    t = narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_styl", p=p), {})
    assert "jest ustawiony" in t and "poczta_podpis" not in t
