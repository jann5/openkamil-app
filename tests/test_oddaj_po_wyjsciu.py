"""„Oddaj Kamilowi” z menu: osoba, która wyszła z zamkniętego kanału z otwartym oknem, nie dostaje z niego nic nowego."""

import pytest

from .test_oddaj_kamilowi import (  # noqa: F401
    ANIA,
    BARTEK,
    FAKTURA,
    PYTANIE,
    biuro,
    dla_osoby,
    dm,
    kolejka,
    menu,
    slack,
    wyslij_okno,
)


@pytest.fixture
def wyszla(dm):  # noqa: F811
    dm.klient.kanaly = [{"id": "C1", "is_private": True, "is_member": True}]
    v = menu(dm)
    stara = dm.klient.odpowiedz
    dm.klient.odpowiedz = lambda m, a: (
        {"ok": True, "members": [BARTEK]} if m == "conversations.members" else stara(m, a)
    )
    return dm, v


def test_prywatnie_dostaje_tylko_to_co_miala_w_oknie(wyszla):
    b, v = wyszla
    wyslij_okno(b, v, "podsumuj", "prywatnie")
    (z,) = b.zlecenia
    assert FAKTURA["text"] in z.tekst and PYTANIE["text"] not in z.tekst
    assert not z.zalaczniki
    (nota,) = [a["text"] for a in b.klient.wyslane() if "Biorę tę wiadomość" in a["text"]]
    assert "Nie ma Cię już na tamtym kanale" in nota


def test_w_watku_nic_nie_powstaje(wyszla):
    b, v = wyszla
    wyslij_okno(b, v, "podsumuj", "watek")
    assert b.zlecenia == [] and not [a for a in b.klient.wyslane() if a.get("channel") == "C1"]
    (zdanie,) = dla_osoby(b)
    assert "Nie ma Cię już na tym kanale" in zdanie


@pytest.mark.parametrize("gdzie", ["prywatnie", "watek"])
def test_na_kanale_otwartym_i_gdy_nadal_tam_jest_bez_zmian(dm, gdzie):  # noqa: F811
    dm.klient.kanaly = [{"id": "C1", "is_private": gdzie == "watek", "is_member": True}]
    wyslij_okno(dm, menu(dm), "podsumuj", gdzie)
    (z,) = dm.zlecenia
    assert gdzie == "watek" or PYTANIE["text"] in z.tekst


def test_bez_odpowiedzi_slacka_nic_z_zamknietego_kanalu(wyszla):
    b, v = wyszla
    stara = b.klient.odpowiedz
    b.klient.odpowiedz = lambda m, a: {"ok": False, "error": "internal_error"} if m.endswith("members") else stara(m, a)
    wyslij_okno(b, v, "podsumuj", "watek")
    assert b.zlecenia == [] and "Slack nie odpowiedział" in dla_osoby(b)[0]
    wyslij_okno(b, v, "podsumuj", "prywatnie")
    (z,) = b.zlecenia
    assert PYTANIE["text"] not in z.tekst
