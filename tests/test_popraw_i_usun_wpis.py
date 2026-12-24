"""Własny wpis Kamila da się poprawić i usunąć: zmienia się ta sama wiadomość, a nie pojawia się druga."""

import pytest
from slack_sdk.errors import SlackApiError

from openkamil import dwa_teksty, narzedzia, szkice, wpisy
from openkamil.db import sesja
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.sterowanie import Sterowanie
from tests.test_pisanie_z_aplikacji import Slack
from tests.test_pisanie_z_aplikacji import slack as slack_bez_zmian  # noqa: F401

SLOWA = "Napisz na #marketing, że kino plenerowe w piątek o 20"
TRESC = "Kino plenerowe w piątek o 20."
NOWA = "Kino plenerowe w piątek o 21."
ANIA = "slack:T1:U0ANIA123"


class SlackZeZmianami(Slack):
    def __init__(self):
        super().__init__()
        self.zmiany: list[tuple[str, str, str]] = []
        self.skasowane: list[tuple[str, str]] = []
        self.blad: str | None = None

    def _moze_blad(self):
        if self.blad:
            raise SlackApiError("x", {"ok": False, "error": self.blad})

    def chat_update(self, channel, ts, text):
        self._moze_blad()
        self.zmiany.append((channel, ts, text))

    def chat_delete(self, channel, ts):
        self._moze_blad()
        self.skasowane.append((channel, ts))


@pytest.fixture
def slack(slack_bez_zmian, monkeypatch):  # noqa: F811
    from openkamil.kanaly import slack_wpis

    s = SlackZeZmianami()
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: s if zespol == "T1" else None)
    return s


def praca(*slowa: str, st: Sterowanie | None = None, kto: str = "wlasciciel") -> narzedzia.Praca:
    pola = {"dopiski": st.odbierz, "bramka": st} if st else {}
    return narzedzia.Praca(Gdzie(kto, prywatna=True), slowa=slowa or (SLOWA,), **pola)


def w_kanale(rozmowa: str, *slowa: str) -> narzedzia.Praca:
    """Prośba właściciela z otwartego kanału: odpowiedź i kartę czytają też inni."""
    miejsce = Miejsce("slack", "T1", rozmowa, "1.0")
    return narzedzia.Praca(Gdzie("wlasciciel", "slack:T1"), miejsce=miejsce, slowa=slowa or (SLOWA,))


def napisz(tekst: str = TRESC, p: narzedzia.Praca | None = None) -> str:
    p = p or praca()
    wynik, blad = narzedzia.wywolaj(
        p, "slack_napisz", {"kanal": "#marketing", "tekst": tekst, narzedzia.ZGODA: p.slowa[0]}
    )
    assert not blad, wynik
    return wynik


def popraw(p: narzedzia.Praca, tekst: str = NOWA, **pola):
    return narzedzia.wywolaj(p, "wpis_popraw", {"tekst": tekst, **pola})


def usun(p: narzedzia.Praca, **pola):
    return narzedzia.wywolaj(p, "wpis_usun", pola)


def test_popraw_zmienia_ten_sam_wpis_zamiast_pisac_drugi(slack):
    assert "Numer tego wpisu to 1" in napisz()
    slowa = "Popraw ten wpis: kino o 21"
    wynik, blad = popraw(praca(slowa), **{narzedzia.ZGODA: slowa})
    assert not blad and "Poprawiłem wpis na kanale #marketing" in wynik, wynik
    assert slack.zmiany == [("C0MARKET1", "100.1", NOWA)]
    assert len(slack.wpisy) == 1
    assert wpisy.moje("wlasciciel")[0].tresc == NOWA


def test_bez_prostej_prosby_poprawka_czeka_na_karcie(slack):
    napisz()
    p = praca("nie, o 21")
    wynik, blad = popraw(p)
    assert not blad and "czeka na zgodę" in wynik and slack.zmiany == []
    sz = szkice.szkic(p.szkice[0])
    assert sz.tytul == "Poprawić wpis na kanale #marketing (Slack)"
    assert f"Było:\n{TRESC}" in sz.podglad and f"Będzie:\n{NOWA}" in sz.podglad
    assert szkice.zatwierdz(sz.id, p.zlecajacy).ok
    assert slack.zmiany == [("C0MARKET1", "100.1", NOWA)] and len(slack.wpisy) == 1


def test_usun_to_usuwa_wpis_i_nie_ma_czego_usuwac_drugi_raz(slack):
    napisz()
    wynik, blad = usun(praca("usuń to"), **{narzedzia.ZGODA: "usuń to"})
    assert not blad and "Usunąłem wpis na kanale #marketing" in wynik, wynik
    assert slack.skasowane == [("C0MARKET1", "100.1")] and wpisy.moje("wlasciciel") == []
    wynik, blad = usun(praca("usuń to"), **{narzedzia.ZGODA: "usuń to"})
    assert blad and "nie mam zapisanego" in wynik and len(slack.skasowane) == 1


def test_usuniecie_bez_slow_czlowieka_tylko_z_karta(slack):
    napisz()
    p = praca("hmm, to chyba było niepotrzebne")
    wynik, blad = usun(p)
    assert not blad and "czeka na zgodę" in wynik and slack.skasowane == []
    assert szkice.szkic(p.szkice[0]).tytul == "Usunąć wpis na kanale #marketing (Slack)"
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok
    assert slack.skasowane == [("C0MARKET1", "100.1")]


def test_kilka_wpisow_kamil_dostaje_liste_i_wybiera_numerem(slack):
    napisz()
    napisz("Jutro przegląd o 9.")
    p = praca("usuń to")
    wynik, blad = usun(p, **{narzedzia.ZGODA: "usuń to"})
    assert blad and "wpis=2" in wynik and "wpis=1" in wynik and TRESC in wynik and slack.skasowane == []
    assert not usun(p, wpis=1, **{narzedzia.ZGODA: "usuń to"})[1]
    assert slack.skasowane == [("C0MARKET1", "100.1")]
    assert [w.nr for w in wpisy.moje("wlasciciel")] == [2]


def test_wpis_z_karty_tez_da_sie_poprawic_a_karta_nie_pokazuje_nazw_narzedzi(slack):
    p = praca()
    wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": "#marketing", "tekst": TRESC})
    assert not blad and slack.wpisy == []
    r = szkice.zatwierdz(p.szkice[0], p.zlecajacy)
    assert r.ok and "wpis_popraw" not in r.tekst and "wpis_usun" not in r.tekst, r.tekst
    (w,) = wpisy.moje("wlasciciel")
    assert (w.adres, w.wiadomosc, w.tresc) == ("C0MARKET1", "100.1", TRESC)
    zdanie = "Numer tego wpisu to 1: gdy trzeba go zmienić albo zdjąć, użyj wpis_popraw albo wpis_usun."
    assert dwa_teksty.bez_wskazowek(f"Gotowe. {zdanie}", narzedzia.nazwy()) == "Gotowe."


def test_cudzego_wpisu_nie_rusza(slack):
    napisz()
    assert wpisy.moje(ANIA) == []
    p = praca("usuń to", kto=ANIA)
    wynik, blad = usun(p, wpis=1, **{narzedzia.ZGODA: "usuń to"})
    assert blad and slack.skasowane == [] and p.szkice == [], wynik


def test_dopisek_w_ostatniej_chwili_zatrzymuje_usuniecie(slack):
    napisz()
    st = Sterowanie()
    p = praca("usuń to", st=st)
    st.dopisz("czekaj, zostaw")
    wynik, blad = usun(p, **{narzedzia.ZGODA: "usuń to"})
    assert not blad and wynik.startswith("Nie wysłano") and "czekaj, zostaw" in wynik
    assert slack.skasowane == []


def test_slack_odmawia_to_wpis_zostaje_a_czlowiek_wie_dlaczego(slack):
    napisz()
    slack.blad = "edit_window_closed"
    wynik, blad = popraw(praca("popraw na 21"), **{narzedzia.ZGODA: "popraw na 21"})
    assert "nie pozwalają już zmieniać" in wynik and "Zrobione" not in wynik, wynik
    assert wpisy.moje("wlasciciel")[0].tresc == TRESC


def test_dluga_tresc_miesci_sie_w_bazie_i_usuniecie_danych_ja_zabiera(slack):
    napisz("Plan tygodnia: " + "bardzo długi punkt „z cudzysłowem”\n" * 80)
    (w,) = wpisy.moje("wlasciciel")
    assert w.tresc.startswith("Plan tygodnia") and w.tresc.endswith("…")
    with sesja() as s:
        wpisy.usun_osob(s, {"wlasciciel"})
    assert wpisy.moje("wlasciciel") == []


def test_teams_przez_przekaznik_mowi_ze_usunac_nie_umie():
    from openkamil.kanaly import teams_centrala, teams_wpis
    from openkamil.pamiec import BladPamieci

    with pytest.raises(BladPamieci, match="nie umie usuwać"):
        teams_wpis._zmiana(lambda: teams_centrala._LaczeCentrali.usun(None, "s", "r", "1"))  # noqa: SLF001


def test_na_kanale_nie_widac_wpisu_zleconego_prywatnie_ani_na_liscie_ani_na_karcie_ani_po_numerze(slack):
    napisz()
    for pola in ({}, {"wpis": 1}):
        p = w_kanale("C0OGOLNY", "usuń to")
        wynik, blad = usun(p, **pola, **{narzedzia.ZGODA: "usuń to"})
        assert blad and "prywatnie albo w aplikacji" in wynik and TRESC not in wynik, wynik
        wynik, blad = popraw(w_kanale("C0OGOLNY", "popraw to"), **pola)
        assert blad and TRESC not in wynik and p.szkice == [], wynik
    assert slack.skasowane == [] and slack.zmiany == []


def test_wpis_stojacy_na_tym_kanale_da_sie_poprawic(slack):
    napisz()
    wynik, blad = usun(w_kanale("C0MARKET1", "usuń to"), **{narzedzia.ZGODA: "usuń to"})
    assert not blad and slack.skasowane == [("C0MARKET1", "100.1")], wynik


def test_wpis_zlecony_z_tej_rozmowy_da_sie_w_niej_poprawic_a_inne_sa_tylko_zasloniete(slack):
    napisz("Prywatna notka o premii.")  # zlecony w aplikacji
    napisz(TRESC, w_kanale("C0OGOLNY"))  # zlecony z kanału, przez kartę albo słowa: to samo wykonanie
    assert [w.tresc for w in wpisy.moje("wlasciciel")][0] == TRESC
    wynik, blad = usun(w_kanale("C0OGOLNY", "usuń to"), wpis=1)
    assert blad and TRESC in wynik and "premii" not in wynik and "prywatnie" in wynik, wynik
    assert usun(w_kanale("C0INNY", "usuń to"))[1]
    p = w_kanale("C0OGOLNY", "nie, o 21")
    wynik, blad = popraw(p)
    assert not blad and "czeka na zgodę" in wynik, wynik
    sz = szkice.szkic(p.szkice[0])
    assert TRESC in sz.podglad and "premii" not in sz.podglad
    assert szkice.zatwierdz(sz.id, p.zlecajacy).ok
    assert slack.zmiany == [("C0MARKET1", "100.2", NOWA)]


def test_usuniecie_wycofuje_czekajace_karty_tego_wpisu_i_mowi_to_modelowi(slack):
    napisz()
    czeka = praca("zmień ten wpis")
    assert "czeka na zgodę" in popraw(czeka)[0]
    wynik, blad = usun(praca("usuń to"), **{narzedzia.ZGODA: "usuń to"})
    assert not blad, wynik
    assert "Żadna karta do tego wpisu już nie czeka" in wynik
    assert szkice.czekajace("wlasciciel") == [] and slack.zmiany == []
    assert not szkice.zatwierdz(czeka.szkice[0], "wlasciciel").ok and slack.zmiany == []


def test_karta_usuniecia_pokazuje_czlowiekowi_sam_fakt(slack):
    napisz()
    p = praca("zdejmij to")
    assert "czeka na zgodę" in usun(p)[0]
    wynik = szkice.zatwierdz(p.szkice[0], "wlasciciel")
    assert wynik.ok and wynik.tekst.strip().endswith("Usunąłem wpis na kanale #marketing."), wynik.tekst
    assert szkice.szkic(p.szkice[0]).wynik == "Usunąłem wpis na kanale #marketing."


@pytest.mark.parametrize("narzedzie", ["wpis_popraw", "wpis_usun"])
@pytest.mark.parametrize("blad", [None, "cant_update_message", "is_archived", "cos_innego"])
def test_karta_po_angielsku(slack, monkeypatch, narzedzie, blad):
    """Karta poprawki i usunięcia, wynik kliknięcia i odmowa Slacka są w jednym języku; treść wpisu zostaje dosłowna."""
    from openkamil.kanaly import slowa_kart

    monkeypatch.setattr(narzedzia.Praca, "en", property(lambda _p: True))
    napisz()
    p = praca("change it")
    wynik, zle = popraw(p) if narzedzie == "wpis_popraw" else usun(p)
    assert not zle, wynik
    sz = szkice.szkic(p.szkice[0])
    karta = f"{slowa_kart.tytul(sz)}\n{sz.podglad}\n{slowa_kart.opis(sz)}"
    assert "the post in the channel #marketing (Slack)" in karta and TRESC in karta
    slack.blad = blad
    r = szkice.zatwierdz(sz.id, sz.kto)
    assert r.ok is (blad is None)
    for t in (karta, r.tekst, slowa_kart.po_decyzji(szkice.szkic(sz.id)).reszta):
        program = t.replace(TRESC, "").replace(NOWA, "")
        assert not set("ąćęłńóśźż") & set(program.lower()) and "wpis" not in program, program
