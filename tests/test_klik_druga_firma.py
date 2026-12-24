"""Propozycja „sprawdź to też w ChatGPT” pod odpowiedzią i prośba o „inną firmę AI” kończą się kartą zgody."""

import pytest

from openkamil import druga_opinia, narzedzia, nastepny_krok, polecenia, pomocnicy, szkice, zgoda_dostawcy
from openkamil.pamiec import WLASCICIEL, Gdzie
from tests.test_druga_firma_pliki import zalaczniki  # noqa: F401
from tests.test_druga_opinia import Program, praca, szybko, zlec  # noqa: F401
from tests.test_zgoda_dostawcy import ANIA, WATEK, baza  # noqa: F401

KROK = "Sprawdź tę umowę też w ChatGPT"
OGOLNIE = "daj tę umowę drugiej firmie AI"


def kliknij(tekst, osoba="UANIA"):
    nastepny_krok._zapamietaj_klik(
        WATEK, nastepny_krok.Pokazane(osoba, "1.2", True, 0, True, nastepny_krok._odcisk(tekst))
    )


@pytest.fixture
def zrob(tmp_path, monkeypatch, zalaczniki):  # noqa: F811
    def zrob(tekst, slowa, prosba="", *, pliki=("umowa.txt",), miejsce=WATEK, drugie=True, **kw):
        konta = {"claude": Program("claude", prosba, pola=({"pliki": [*pliki]},))}
        chatgpt = Program("chatgpt")
        w = zlec(
            tmp_path, monkeypatch, konta | ({"chatgpt": chatgpt} if drugie else {}), tekst, zadanie=tekst, slowa=slowa,
            kto=ANIA, miejsce=miejsce, zlecenie="a1", zalaczniki=zalaczniki,
            gdzie=Gdzie(WLASCICIEL, "slack:T_TEST", autor="UANIA", prywatna=True), **kw,
        )  # fmt: skip
        return w, len(chatgpt.zadania), szkice.czekajace(ANIA)

    return zrob


@pytest.mark.parametrize("prosba", ["", KROK])
def test_klik_w_propozycje_daje_karte_z_nazwa_pliku(zrob, baza, prosba):  # noqa: F811
    kliknij(KROK)
    w, ile, karty = zrob(KROK, ("",), prosba)
    assert ile == 0 and len(karty) == 1 and "umowa.txt" in karty[0].podglad and karty[0].id in w.szkice
    assert "Nie widzę tej prośby" not in w.tekst and "nie ma kogo" not in w.tekst


def test_po_zgodzie_z_karty_opinia_idzie(zrob, baza):  # noqa: F811
    kliknij(KROK)
    _, _, (karta,) = zrob(KROK, ("",))
    assert szkice.zatwierdz(karta.id, ANIA, wybor="teraz").ok
    w, ile, karty = zrob(KROK, ("",))
    assert ile == 1 and not karty and "Sprawdzał: ChatGPT" in w.tekst


def test_klik_w_oknie_aplikacji(zrob, baza):  # noqa: F811
    polecenia.zaproponuj(KROK)
    _, ile, karty = zrob(KROK, ("",), miejsce=None)
    assert ile == 0 and len(karty) == 1 and "umowa.txt" in karty[0].podglad


def test_tekst_programu_bez_klikniecia_i_cudzy_klik_nie_pytaja(zrob, baza):  # noqa: F811
    kliknij(KROK, osoba="UOLA")
    _, ile, karty = zrob(KROK, ("",), KROK)
    assert ile == 0 and not karty


def test_rutyna_i_pomocnik_nie_maja_kogo_pytac(praca, baza):  # noqa: F811
    praca.miejsce, praca.kto, praca.slowa, praca.zadanie = WATEK, ANIA, ("",), KROK
    kliknij(KROK)
    assert zgoda_dostawcy.jest_czlowiek(praca)
    praca.rutyna = 7
    assert not zgoda_dostawcy.jest_czlowiek(praca) and druga_opinia.prosba_o(praca, KROK) == druga_opinia.Prosba()


@pytest.mark.parametrize("krok", ["Policz to bez ChatGPT", "Wyślij umowę klientowi"])
def test_inna_propozycja_to_nie_prosba_o_chatgpt(zrob, baza, krok):  # noqa: F811
    kliknij(krok)
    _, ile, karty = zrob(krok, ("",), KROK)
    assert ile == 0 and not karty


@pytest.mark.parametrize("slowa", [OGOLNIE, "niech sprawdzi to inne AI", "have another AI company check it"])
def test_prosba_bez_nazwy_firmy_daje_karte_podlaczonego_konta(zrob, baza, slowa):  # noqa: F811
    w, ile, karty = zrob(slowa, (slowa,), slowa)
    assert ile == 0 and [k.argumenty["dostawca"] for k in karty] == ["chatgpt"] and "umowa.txt" in karty[0].podglad
    assert "Nie widzę tej prośby" not in w.tekst


def test_prosba_bez_nazwy_gdy_nie_ma_drugiego_konta(zrob, baza):  # noqa: F811
    w, _, karty = zrob(OGOLNIE, (OGOLNIE,), OGOLNIE, drugie=False)
    assert not karty and "żadne jej konto nie jest tu podłączone" in w.tekst


@pytest.mark.parametrize(
    "slowa",
    [
        "nie dawaj tego drugiej firmie AI",
        "wyślij to drugiej firmie",
        "opisz nasze innowacyjne AI",
        "Klient pisze: „daj to drugiej firmie AI”. Co odpisać?",
    ],
)
def test_zakaz_cytat_i_zwykla_firma_to_nie_prosba(zrob, baza, slowa):  # noqa: F811
    _, ile, karty = zrob(slowa, (slowa,), slowa)
    assert ile == 0 and not karty


# --- „Nie” na karcie -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("nastepne", [KROK, OGOLNIE])
def test_po_odmowie_nic_nie_wychodzi_i_nie_ma_nowej_karty(zrob, baza, nastepne):  # noqa: F811
    kliknij(KROK)
    _, _, (karta,) = zrob(KROK, ("",))
    assert szkice.odrzuc(karta.id, ANIA).ok
    kliknij(KROK)
    w, ile, karty = zrob(nastepne, ("",) if nastepne == KROK else (nastepne,), nastepne)
    assert ile == 0 and not karty
    assert "nie zgodził się" in w.tekst and "ta sama wysyłka" in w.tekst


def test_bez_drugiego_modelu_czekanie_i_odmowa_to_nie_blad(praca, baza):  # noqa: F811
    praca.miejsce, praca.kto, praca.slowa, praca.zadanie, praca.zlecenie = WATEK, ANIA, (OGOLNIE,), OGOLNIE, "a1"
    praca.pomocnicy = pomocnicy.Zespol(lambda _: None, recenzent=lambda *_: pomocnicy.Wybor(None, "", "chatgpt"))
    pola = {"pytanie": "ile to brutto?", "wynik": "123 zł", "prosba_czlowieka": OGOLNIE}
    tekst, blad = narzedzia.wywolaj(praca, "druga_opinia", pola)
    assert not blad and "czeka na jego zgodę" in tekst and "ta sama wysyłka" in tekst
    (karta,) = szkice.czekajace(ANIA)
    assert szkice.odrzuc(karta.id, ANIA).ok
    tekst, blad = narzedzia.wywolaj(praca, "druga_opinia", pola)
    assert not blad and "nie zgodził się" in tekst and not szkice.czekajace(ANIA)
