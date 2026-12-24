"""„Zatrzymaj” i „Zmień” pod wiadomością o zgodzie mówią o zadaniu to, co się z nim naprawdę dzieje: cofnięta albo
zastąpiona zgoda nie znaczy, że stałe zadanie stoi."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from openkamil import rutyny, zakres, zakres_przyciski, zgody
from openkamil.kanaly.slowa_kart import w_jezyku
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import Gdzie, narzedzia_rutyn
from openkamil.rutyny.pora import CODZIENNIE, JEDNORAZOWO, Pora

from . import test_zakres
from .test_zakres import JA, RozmowaNaNiby, arkusz, klik, poczta  # noqa: F401

ZLECENIA = {
    False: "codziennie o 9 wysyłaj do 2 maili do osób z arkusza klienci.csv",
    True: "every day at 9 please send up to 2 emails to the people from the sheet klienci.csv",
}


@pytest.fixture(params=[False, True], ids=["pl", "en"])
def zadanie(request, monkeypatch, poczta, arkusz):  # noqa: F811
    """Stałe zadanie z prawdziwej listy i zgoda na nie; człowiek widzi wiadomość z przyciskami."""
    en, c = request.param, test_zakres.Slack()

    class Kanal:
        def karta_zadania(self, miejsce, id_, zdanie, en_):
            return zakres_przyciski.slack_karta(c, miejsce, id_, zdanie, en_)

    monkeypatch.setattr(narzedzia_rutyn, "_kanal", lambda _nazwa: Kanal())
    nr = rutyny.zaloz(
        wlasciciel="U0WL",
        gdzie=Gdzie("slack", "T1", "C1", False),
        tresc="wyślij oferty",
        pora=Pora(CODZIENNIE, 9),
        nazwa="Oferty",
    )
    p = test_zakres.praca(ZLECENIA[en])
    pola = {"cytat": ZLECENIA[en], "dzialania": ["poczta_wyslij"], "zrodlo": "klienci.csv", "dziennie": 2}
    test_zakres.zrob(p, "zadanie_zgoda", stale_zadanie=nr, **pola)
    (z,) = zakres.lista(p)
    assert z.zgoda.rutyna == str(nr)
    return en, c, z, nr


def cofnij_zgode() -> None:
    """To, co robi „od teraz pytaj mnie”: kończy zgodę, a stałego zadania nie rusza."""
    for w in zakres.lista(test_zakres.praca()):
        assert zgody.cofnij(w.id, JA)
    assert zakres.lista(test_zakres.praca()) == []


def teams(id_: int, akcja: str, kto: str = JA, uwaga: str = "", rozmowa=None) -> str:
    dane = {"id": id_, "akcja": akcja, "uwaga": uwaga}
    odp = zakres_przyciski.teams_klik(dane, kto, Miejsce("teams", "T1", "C1", "1"), False, rozmowa)
    return str(odp["value"])


def slack(c, id_: int, osoba: str = "U0WL") -> str:
    przed = len(c.zmiany), len(c.tylko_dla)
    zakres_przyciski.slack_zatrzymaj(klik(id_, osoba), c)
    return c.zmiany[-1]["text"] if len(c.zmiany) > przed[0] else c.tylko_dla[przed[1]]


def po(en: bool, tekst: str) -> str:
    return w_jezyku(zakres_przyciski.Lista(en))(tekst)


@pytest.mark.parametrize("komunikator", ["slack", "teams"])
def test_cofnieta_zgoda_nie_zatrzymuje_zadania_ale_przycisk_tak(zadanie, komunikator):
    en, c, z, nr = zadanie
    cofnij_zgode()
    assert rutyny.jedna(nr)["aktywna"]
    t = slack(c, z.id) if komunikator == "slack" else teams(z.id, "zatrzymaj")
    if komunikator == "slack":  # odmowa po zatrzymaniu i cudze kliknięcie mają tłumaczenie z języka karty
        assert ("Stopped. The standing task “Oferty” won’t run again." in t) is en
        assert ("Zatrzymane. Stałe zadanie „Oferty” już nie ruszy." in t) is not en
    else:
        assert "Oferty" in t and ("Stopped." in t) is en
    assert not rutyny.jedna(nr)["aktywna"]
    drugi = slack(c, z.id) if komunikator == "slack" else teams(z.id, "zatrzymaj")
    assert drugi in (zakres_przyciski.STOI, po(en, zakres_przyciski.STOI))


def test_zastapiona_i_cofnieta_zgoda_dalej_zatrzymuje_swoje_zadanie(zadanie):
    en, c, z, nr = zadanie
    inaczej = ZLECENIA[en].replace(" 2 ", " 1 ")
    pola = {"cytat": inaczej, "dzialania": ["poczta_wyslij"], "zrodlo": "klienci.csv", "dziennie": 1}
    test_zakres.zrob(test_zakres.praca(inaczej), "zadanie_zgoda", stale_zadanie=nr, **pola)
    (nowa,) = zakres.lista(test_zakres.praca())
    assert nowa.id != z.id
    cofnij_zgode()
    assert "Oferty" in slack(c, z.id) and not rutyny.jedna(nr)["aktywna"]


def test_cudze_klikniecie_nic_nie_zmienia(zadanie):
    en, c, z, nr = zadanie
    cofnij_zgode()
    assert slack(c, z.id, "UOBCA") == po(en, zakres_przyciski.NIE_TWOJE)
    r = RozmowaNaNiby()
    assert teams(z.id, "zmien", "slack:T1:UOBCA", "o 10", r) == zakres_przyciski.NIE_TWOJE
    assert rutyny.jedna(nr)["aktywna"] and r.zlecone == []


@pytest.mark.parametrize("komunikator", ["slack", "teams"])
def test_zmien_przy_cofnietej_zgodzie_prowadzi_dalej(zadanie, komunikator):
    en, c, z, nr = zadanie
    cofnij_zgode()
    r = RozmowaNaNiby()
    if komunikator == "slack":
        zakres_przyciski.slack_okno(klik(z.id), c)
        okno = c.okna[0]
        assert ("“Oferty”" if en else "„Oferty”") in str(okno["blocks"]) and "klienci.csv" not in str(okno["blocks"])
        pole = zakres_przyciski.POLE
        widok = {**okno, "state": {"values": {pole: {pole: {"value": "wysyłaj o 10"}}}}}
        zakres_przyciski.slack_zmiana(klik(z.id), widok, c, r)
    else:
        teams(z.id, "zmien", uwaga="wysyłaj o 10", rozmowa=r)
    ((_, osoba, tekst, informacja),) = r.zlecone
    assert (osoba, tekst) == ("U0WL", "wysyłaj o 10")
    assert f"stałe zadanie nr {nr} dalej działa" in informacja and "już nie obowiązuje" in informacja
    assert zakres.lista(test_zakres.praca()) == []  # samo kliknięcie nie przywraca zgody


def test_zadanie_usuniete_mowi_to_wprost(zadanie):
    en, c, z, nr = zadanie
    assert rutyny.usun(nr, JA)
    assert slack(c, z.id) == po(en, zakres_przyciski.USUNIETE)
    r = RozmowaNaNiby()
    assert teams(z.id, "zmien", uwaga="o 10", rozmowa=r) == zakres_przyciski.USUNIETE and r.zlecone == []


def test_zadanie_skonczone_mowi_to_wprost(zadanie):
    from openkamil.db import sesja
    from openkamil.db.modele import Rutyna

    en, c, z, nr = zadanie
    with sesja() as s:
        w = s.get(Rutyna, nr)
        w.pora, w.aktywna, w.nastepna = Pora(JEDNORAZOWO, 9, data="2026-12-16").json(), False, None
        w.ostatnio = w.utworzono
    cofnij_zgode()
    assert slack(c, z.id) == po(en, zakres_przyciski.SKONCZONE)
    r = RozmowaNaNiby()
    assert teams(z.id, "zmien", uwaga="o 10", rozmowa=r) == zakres_przyciski.SKONCZONE and r.zlecone == []


def test_dwa_klikniecia_naraz(zadanie):
    en, _, z, nr = zadanie
    razem = Barrier(2)

    def klik_(_):
        razem.wait()
        return zakres_przyciski.zatrzymaj(z.id, JA)

    with ThreadPoolExecutor(2) as pula:
        wyniki = list(pula.map(klik_, range(2)))
    assert any(ok for ok, _ in wyniki) and not rutyny.jedna(nr)["aktywna"] and zakres.lista(test_zakres.praca()) == []
    assert all(ok or t == zakres_przyciski.STOI for ok, t in wyniki)


def test_w_aplikacji_i_w_telegramie_cofnieta_zgoda_nie_udaje_ze_zadanie_stoi(poczta, arkusz):  # noqa: F811
    from openkamil import narzedzia
    from openkamil.pamiec import WLASCICIEL

    slowa = "codziennie o 9 wysyłaj ofertę osobom z arkusza klienci.csv"
    p = narzedzia.Praca(test_zakres.Gdzie(WLASCICIEL), slowa=(slowa,))
    p.aplikacja = "abc"
    z = test_zakres.zgoda(p, slowa)
    nr = rutyny.zaloz(wlasciciel="ty", gdzie=Gdzie("aplikacja", "", "abc", True), tresc=slowa, pora=Pora(CODZIENNIE))
    zakres.po_zalozeniu(p, nr)
    assert zgody.cofnij(z.id, WLASCICIEL)
    nazwa = rutyny.jedna(nr)["nazwa"]
    assert zakres_przyciski.stan_w_aplikacji(z.id)[1] == f"„{nazwa}”"
    assert zakres_przyciski.klik_tekstowy(True, z.id, WLASCICIEL).zmien == (z.id, f"„{nazwa}”")
    polecenie, powod = zakres_przyciski.zmien_w_aplikacji(z.id, "o 10")
    assert polecenie.startswith("o 10") and powod == "" and "dalej działa" in polecenie
    klik_ = zakres_przyciski.klik_tekstowy(False, z.id, WLASCICIEL)
    assert "już nie ruszy" in klik_.karta.tekst and not rutyny.jedna(nr)["aktywna"]
    assert zakres_przyciski.stan_w_aplikacji(z.id) is None
