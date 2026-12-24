"""Człowiek poprawia czekającą kartę następną wiadomością: nowa ją zastępuje, a kliknięcie w starą nic nie robi."""

import dataclasses
import threading

import pytest

from openkamil import config, karta_zbiorcza, narzedzia, po_zgodzie, szkice, zastapione, zgoda
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.kanaly import karty_tekstowe, slack, slowa_kart, teams
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import CZEKA, ODRZUCONY, WYKONANY, ZASTAPIONY, Podglad

ANIA, OLEK = "slack:T1:UANIA", "slack:T1:UOLEK"
KANAL = Miejsce("slack", "T1", "C1", "1.1")


@pytest.fixture
def zrobione(monkeypatch):
    """Dwa narzędzia próbne; lista tego, co naprawdę się wykonało, i kart odświeżonych w komunikatorze."""
    config.ustawienia.cache_clear()
    migruj()
    poszlo, odswiezone = [], []

    def wykonaj(_p, a):
        if a["co"] == "pad":
            raise BladPamieci("serwer nie odpowiada")
        poszlo.append(a["co"])
        return f"zrobiłem {a['co']}"

    def podglad(_p, a):
        if a["co"] == "zły":
            raise BladPamieci("zła data")
        return Podglad(f"Zrobić {a['co']}?", a["co"])

    def razem(poz):
        return Podglad(f"{len(poz)} działania", "\n".join(x["podglad"] for x in poz))

    wspolne = {"parametry": {"co": ("string", True, "co")}, "wykonaj": wykonaj, "podglad": podglad}
    monkeypatch.setattr(
        narzedzia,
        "NARZEDZIA",
        [
            *narzedzia.NARZEDZIA,
            narzedzia.Narzedzie("probne_jedno", "x", **wspolne),
            narzedzia.Narzedzie("probne_razem", "x", **wspolne, razem=razem),
        ],
    )
    monkeypatch.setattr(narzedzia, "pokaz_wynik_na_karcie", lambda id_, _kto: odswiezone.append(id_))
    return poszlo, odswiezone


_nr = iter(range(1, 10_000))


def praca(slowa="zmień datę na piątek", *, kto=ANIA, miejsce=KANAL, osoba=None, **pola):
    """Nowa wiadomość, czyli nowe zlecenie."""
    gdzie = Gdzie(osoba or kto, "slack:T1", autor=kto.rpartition(":")[2])
    p = narzedzia.Praca(gdzie, kto=kto, miejsce=miejsce, slowa=(slowa,), **pola)
    p.zlecenie = f"z{next(_nr)}"
    return p


def zrob(p, co, narzedzie="probne_jedno", **pola):
    wynik, blad = narzedzia.wywolaj(p, narzedzie, {"co": co, **pola})
    return wynik if not blad else f"BŁĄD: {wynik}"


def stan(id_):
    return szkice.szkic(id_).stan


def test_poprawka_w_nastepnej_wiadomosci_zastepuje_karte(zrobione):
    poszlo, odswiezone = zrobione
    pierwsza = praca("pokaż mi wpis")
    zrob(pierwsza, "czwartek")
    (stara,) = pierwsza.szkice

    p = praca()
    wynik = zrob(p, "piątek")  # Kamil najpierw widzi, co czeka
    assert f"nr {stara}" in wynik and "czwartek" in wynik and "zamiast" in wynik and not p.szkice
    wynik = zrob(p, "piątek", zamiast=stara)
    (nowa,) = p.szkice
    assert f"Zastąpiła kartę nr {stara}" in wynik and (stan(stara), stan(nowa)) == (ZASTAPIONY, CZEKA)
    assert odswiezone == [stara]

    r = szkice.zatwierdz(stara, ANIA)  # spóźnione kliknięcie
    assert not r.ok and "Nic nie zrobiłem" in r.tekst and f"szkic nr {nowa}" in r.tekst and "piątek" in r.tekst
    assert not szkice.odrzuc(stara, ANIA).ok and stan(nowa) == CZEKA and poszlo == []
    assert szkice.zatwierdz(nowa, ANIA).ok and poszlo == ["piątek"]
    assert "już zrobiona" in szkice.zatwierdz(stara, ANIA).tekst and poszlo == ["piątek"]


def test_nowa_wersja_mowi_jezykiem_starej_karty(zrobione):
    pierwsza = praca("post in the channel that we close at 6 pm, show me first")
    zrob(pierwsza, "6 pm")
    (stara,) = pierwsza.szkice
    p = praca("sorry, 7pm")  # samo to zdanie nie zdradza języka
    assert not p.en and szkice.szkic(stara).en
    zrob(p, "7 pm", zamiast=stara)
    assert szkice.szkic(p.szkice[0]).en and p.jezyk_karty is None
    po = slowa_kart.po_decyzji(szkice.szkic(stara))
    assert po.glowa == "Replaced by a newer card." and str(p.szkice[0]) in po.reszta
    r = szkice.zatwierdz(stara, ANIA)
    assert "didn’t do anything" in r.tekst and f"draft no. {p.szkice[0]}" in r.tekst


def test_osobna_sprawa_zostaje_a_kamil_pyta_raz(zrobione):
    pierwsza = praca()
    zrob(pierwsza, "raport")
    p = praca("i jeszcze zaproszenie")
    assert "Nic jeszcze nie zrobiłem" in zrob(p, "zaproszenie", zamiast=0)  # zgadł 0, nie widząc karty
    assert "czeka na zgodę" in zrob(p, "zaproszenie", zamiast=0)
    assert "czeka na zgodę" in zrob(p, "drugie")  # już zdecydował: bez pytania
    assert stan(pierwsza.szkice[0]) == CZEKA and len(p.szkice) == 2


def test_inne_narzedzie_tez_zastepuje(zrobione):
    pierwsza = praca()
    zrob(pierwsza, "mail")
    p = praca("jednak wpis zamiast maila")
    zrob(p, "wpis", "probne_razem", zamiast=pierwsza.szkice[0])
    assert stan(pierwsza.szkice[0]) == ZASTAPIONY and stan(p.szkice[0]) == CZEKA


def test_poprawka_poprawki_prowadzi_do_najnowszej(zrobione):
    p1 = praca()
    zrob(p1, "a")
    p2 = praca()
    zrob(p2, "b", zamiast=p1.szkice[0])
    p3 = praca()
    zrob(p3, "c", zamiast=p2.szkice[0])
    assert f"szkic nr {p3.szkice[0]}" in szkice.zatwierdz(p1.szkice[0], ANIA).tekst
    # Kamil wskazał kartę, której już nie ma: dowiaduje się, która jest aktualna, i nic nie powstaje.
    p4 = praca()
    wynik = zrob(p4, "d", zamiast=p1.szkice[0])
    assert "BŁĄD" in wynik and f"nr {p3.szkice[0]}" in wynik and not p4.szkice


def test_najnowsza_wygasla_mowi_co_zrobic(zrobione):
    p1 = praca()
    zrob(p1, "a")
    p2 = praca()
    zrob(p2, "b", zamiast=p1.szkice[0])
    with sesja() as s:
        s.get(Szkic, p2.szkice[0]).stan = szkice.WYGASL
    odp = szkice.zatwierdz(p1.szkice[0], ANIA).tekst
    assert "wygasła" in odp and "przygotuj jeszcze raz" in odp
    # Kamil wskazał wygasłą: wolno zrobić to od nowa, bez jej numeru.
    wynik = zrob(praca(), "c", zamiast=p2.szkice[0])
    assert "BŁĄD" in wynik and "wygasła" in wynik and "bez jej numeru" in wynik and zrobione[0] == []


def test_karta_innej_osoby_i_innej_rozmowy_zostaje(zrobione):
    olka, inna = praca(kto=OLEK), praca(miejsce=dataclasses.replace(KANAL, rozmowa="C2"))
    zrob(olka, "olka")
    zrob(inna, "inna")
    p = praca()
    wynik = zrob(p, "moja")
    assert "Zrobić olka?" in wynik and "innych osób" in wynik and "inna" not in wynik.replace("innych", "")
    for nr in (olka.szkice[0], inna.szkice[0]):
        assert "BŁĄD" in zrob(p, "moja", zamiast=nr) and stan(nr) == CZEKA
    assert "czeka na zgodę" in zrob(p, "moja", zamiast=0)


@pytest.mark.parametrize(
    ("miejsce", "nowe", "ta_sama"),
    [
        (Miejsce("telegram", None, "77", "1"), Miejsce("telegram", None, "77", "2"), True),  # nowa wiadomość na czacie
        (Miejsce("teams", "t", "a:1", "1"), Miejsce("teams", "t", "a:1", "2"), True),
        (Miejsce("discord", "g", "5", "1"), Miejsce("discord", "g", "6", "1"), False),
    ],
)
def test_rozmowa_prywatna_bez_watku(zrobione, miejsce, nowe, ta_sama):
    def prywatnie(m):
        p = praca(miejsce=m)
        p.gdzie = dataclasses.replace(p.gdzie, prywatna=True)
        return p

    zrob(prywatnie(miejsce), "a")
    assert bool(zastapione.wczesniejsze(prywatnie(nowe))) is ta_sama


def test_inny_watek_kanalu_to_inna_rozmowa(zrobione):
    p1 = praca()
    zrob(p1, "a")
    p2 = praca(miejsce=dataclasses.replace(KANAL, watek="2.2"))
    assert not zastapione.wczesniejsze(p2)


def test_rozmowa_w_aplikacji(zrobione):
    p1 = praca(miejsce=None, aplikacja="okno1")
    zrob(p1, "a")
    p2, inna = (praca(miejsce=None, aplikacja=x) for x in ("okno1", "okno2"))
    assert not zastapione.wczesniejsze(inna)
    zrob(p2, "b", zamiast=p1.szkice[0])
    assert stan(p1.szkice[0]) == ZASTAPIONY


def test_stale_zadanie_i_praca_bez_slow_czlowieka_nie_ruszaja_kart(zrobione):
    p1 = praca()
    zrob(p1, "a")
    for p in (praca(slowa=""), praca(rutyna=object())):
        assert zastapione.wczesniejsze(p) == []
    assert "czeka na zgodę" in zrob(praca(slowa=""), "b") and stan(p1.szkice[0]) == CZEKA


def test_gdy_nowa_nie_powstala_stara_dziala_dalej(zrobione):
    poszlo, odswiezone = zrobione
    p1 = praca()
    p_wczesniej = praca()
    zrob(p1, "a")
    (stara,) = p1.szkice
    assert "powstała już po tej wiadomości" in zrob(p_wczesniej, "b", zamiast=stara) and stan(stara) == CZEKA
    p = praca()
    assert "zła data" in zrob(p, "zły", zamiast=stara)
    assert stan(stara) == CZEKA and zastapione.KLUCZ not in szkice.szkic(stara).argumenty and odswiezone == []
    assert szkice.zatwierdz(stara, ANIA).ok and poszlo == ["a"]
    # Kliknięta w międzyczasie: nowa nie powstaje, a Kamil wie, co się stało.
    wynik = zrob(p, "b", zamiast=stara)
    assert "wykonana" in wynik and not p.szkice


def test_zgoda_w_slowach_robi_nowa_wersje_i_zamyka_stara(zrobione):
    poszlo, _ = zrobione
    p1 = praca()
    zrob(p1, "czwartek")
    p = praca("zmień na piątek i wyślij, masz zgodę")
    zrob(p, "piątek", zamiast=p1.szkice[0], **{narzedzia.ZGODA: "zmień na piątek i wyślij, masz zgodę"})
    assert poszlo == ["piątek"] and "już zrobiona" in szkice.zatwierdz(p1.szkice[0], ANIA).tekst
    assert stan(p1.szkice[0]) == ZASTAPIONY


def test_nieudane_wykonanie_oddaje_stara_karte(zrobione):
    p1 = praca()
    zrob(p1, "czwartek")
    p = praca("popraw i wyślij, masz zgodę")
    zrob(p, "pad", zamiast=p1.szkice[0], **{narzedzia.ZGODA: "popraw i wyślij, masz zgodę"})
    assert stan(p1.szkice[0]) == CZEKA and not p.szkice


def test_jedna_pozycja_ze_wspolnej_karty(zrobione):
    poszlo, _ = zrobione
    p1 = praca()
    for co in "abc":
        zrob(p1, co, "probne_razem")
    (stara,) = p1.szkice
    nr = {x["tytul"]: x["nr"] for x in karta_zbiorcza.pozycje(szkice.szkic(stara))}
    p = praca("b ma być inne")
    wynik = zrob(p, "B2", "probne_razem", zamiast=nr["Zrobić b?"])
    (nowa,) = p.szkice
    assert "„Zrobić a?”" in wynik and "„Zrobić c?”" in wynik and stan(stara) == ZASTAPIONY
    assert not szkice.zatwierdz(stara, ANIA).ok
    assert szkice.zatwierdz(nowa, ANIA).ok and sorted(poszlo) == ["B2", "a", "c"]


def test_klikniecie_w_tej_samej_chwili(zrobione):
    """Najwyżej jedna wersja działa, ktokolwiek był pierwszy."""
    poszlo, _ = zrobione
    for i in range(6):
        poszlo.clear()
        p1 = praca()
        zrob(p1, f"stare{i}")
        (stara,) = p1.szkice
        p = praca()
        start = threading.Barrier(2)

        def klik(stara=stara, start=start):
            start.wait()
            szkice.zatwierdz(stara, ANIA)

        t = threading.Thread(target=klik)
        t.start()
        start.wait()
        zrob(p, f"nowe{i}", zamiast=stara)
        t.join()
        for id_ in p.szkice:
            szkice.zatwierdz(id_, ANIA)
        assert len(poszlo) == 1, poszlo


def test_klik_w_trakcie_wymiany_zostawia_karte(zrobione, monkeypatch):
    p1 = praca()
    zrob(p1, "a")
    (stara,) = p1.szkice
    kliki = []
    dawny = szkice.zapisz

    def zapisz(*a, **k):
        kliki.append(szkice.zatwierdz(stara, ANIA))
        return dawny(*a, **k)

    monkeypatch.setattr(szkice, "zapisz", zapisz)
    zrob(praca(), "b", zamiast=stara)
    (r,) = kliki
    assert not r.ok and "zaraz pojawi się" in r.tekst and r.szkic.stan == CZEKA  # komunikator nie zdejmie przycisków


def test_restart_w_trakcie_wymiany(zrobione):
    p1 = praca()
    for co in "ab":
        zrob(p1, co, "probne_razem")
    (stara,) = p1.szkice
    nr = karta_zbiorcza.pozycje(szkice.szkic(stara))[0]["nr"]
    pole = {"przed": zastapione._ostatni(), "nr_starej": nr, "narzedzie": "probne_razem", "zlecenie": "zx"}

    def przerwij():
        szkice._rozstrzygnij(stara, ANIA, ZASTAPIONY)
        szkice.uzupelnij(stara, {zastapione.KLUCZ: pole})

    szkice._rozstrzygnij(stara, ANIA, ZASTAPIONY)  # koniec programu, zanim zapisał, co powstaje
    szkice.po_restarcie()
    assert stan(stara) == CZEKA
    przerwij()
    szkice.po_restarcie()
    assert stan(stara) == CZEKA
    przerwij()
    nowe = praca()
    nowe.zlecenie = "zx"
    zrob(nowe, "a2", "probne_razem")
    for _ in range(2):  # drugi start nic nie dokłada
        szkice.po_restarcie()
        assert stan(stara) == ZASTAPIONY
        assert sorted(x.tytul for x in szkice.czekajace(ANIA)) == ["Zrobić a2?", "Zrobić b?"]


def test_czlowiek_rezygnuje_w_nastepnej_wiadomosci(zrobione):
    _, odswiezone = zrobione
    p1 = praca()
    zrob(p1, "a")
    (stara,) = p1.szkice

    def wycofaj(p, **pola):
        return narzedzia.wywolaj(
            p, "narzedzia_wywolaj", {"nazwa": "karta_wycofaj", "argumenty": {"numer": stara, **pola}}
        )[0]

    p = praca("Dobra, jednak nie wysyłaj tego wpisu.")
    assert "nie zabieram" in wycofaj(p) and "nie zabieram" in wycofaj(p, slowa="usuń to") and stan(stara) == CZEKA
    assert "Wycofane" in wycofaj(p, slowa="jednak nie wysyłaj tego wpisu") and stan(stara) == ODRZUCONY
    assert odswiezone == [stara]


def test_karta_mowi_to_samo_w_kazdym_komunikatorze(zrobione):
    p1 = praca()
    zrob(p1, "czwartek")
    p = praca()
    zrob(p, "piątek", zamiast=p1.szkice[0])
    sz, nowa = szkice.szkic(p1.szkice[0]), p.szkice[0]
    assert zgoda.stan_po_ludzku(sz.stan) == "Zastąpiona nowszą"
    d = slowa_kart.po_decyzji(sz)
    assert d.glowa == "Zastąpiona nowszą." and f"szkic nr {nowa}" in d.reszta
    for karta in (
        slack.bloki_rozstrzygniete(sz, "", None),
        teams.karta_rozstrzygnieta(sz, None, None, lambda _o: ""),
        karty_tekstowe._po_decyzji(sz, None, None, None),
    ):
        t = str(karta)
        assert "Zastąpiona nowszą" in t and f"szkic nr {nowa}" in t and "Zatwierdź" not in t
    r = szkice.zatwierdz(sz.id, ANIA)
    assert "Nic nie zrobiłem" in r.tekst and f"szkic nr {nowa}" in r.tekst
    assert "nowsza karta" in po_zgodzie.informacja([(sz, {"plan": "wyślij link"})])
    assert "wyślij link" not in po_zgodzie.informacja([(sz, {"plan": "wyślij link"})])


def test_kazde_narzedzie_z_karta_przyjmuje_numer_poprawianej(zrobione):
    for n in narzedzia._wszystkie():
        assert (karta_zbiorcza.ZAMIAST in n.schemat()["properties"]) == (n.podglad is not None), n.nazwa


def test_wykonana_nie_wraca(zrobione):
    p1 = praca()
    zrob(p1, "a")
    assert szkice.zatwierdz(p1.szkice[0], ANIA).ok and stan(p1.szkice[0]) == WYKONANY
    p = praca()
    assert "czeka na zgodę" in zrob(p, "b")  # nic nie czeka, więc nie pyta


def test_klik_w_karte_sprzed_wspolnej_prowadzi_do_poprawionej(zrobione):
    """Rzeczy z dawnej karty przeszły na wspólną, a tę człowiek poprawił: nawet najstarsza karta wie, gdzie jest aktualna."""
    p1 = praca()
    zrob(p1, "czwartek")
    szkice.uzupelnij(p1.szkice[0], {szkice.POPRZEDNIE: [0]})
    p = praca()
    zrob(p, "piątek", zamiast=p1.szkice[0])
    r = szkice.zatwierdz(0, ANIA)
    assert not r.ok and not zrobione[0] and f"„Zrobić piątek” (szkic nr {p.szkice[0]})" in r.tekst
