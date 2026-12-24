"""Osoba pisze „wycofaj wszystko, co czeka na zatwierdzenie”: Kamil widzi wszystkie jej karty, zdejmuje te, których nie
chce, i mówi, co zostało. Nic przy tym nie wychodzi, a cudzych kart nie ma w spisie ani w liczbie."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from openkamil import config, czekajace_karty, karta_zbiorcza, narzedzia, po_zgodzie, rutyny, rutyny_api, szkice, zgoda
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic, ZlecenieWKolejce
from openkamil.kanaly import slack, slowa_kart, teams
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import slack_rutyn, teams_rutyn
from openkamil.rutyny.pora import CODZIENNIE, Pora
from openkamil.szkice import CZEKA, ODRZUCONY, WYKONANY, Podglad

ANIA, BARTEK = "slack:T1:UANIA", "slack:T1:UBARTEK"
DM, INNY_DM, KANAL = "D1", "D9", "C1"
PROSBA = "Usuń wszystkie wpisy, które czekają na zatwierdzenie."
SLOWA = "wszystkie wpisy, które czekają na zatwierdzenie"


@pytest.fixture(autouse=True)
def slad(monkeypatch):
    """Co wyszło naprawdę i które karty w komunikatorze zostały odświeżone."""
    config.ustawienia.cache_clear()
    migruj()
    wyszlo, odswiezone = [], []
    wspolne = {
        "parametry": {"co": ("string", True, "co")},
        "wykonaj": lambda _p, a: wyszlo.append(a["co"]) or "poszło",
        "podglad": lambda _p, a: Podglad(f"Wpis: {a['co']}", f"Treść: {a['co']}", dokad="kanał #ekipa"),
    }
    razem = lambda poz: Podglad(f"{len(poz)} wpisy", "\n".join(x["podglad"] for x in poz))  # noqa: E731
    nowe = [
        narzedzia.Narzedzie("probne", "x", **wspolne),
        narzedzia.Narzedzie("probne_razem", "x", **wspolne, razem=razem),
    ]
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, *nowe])
    monkeypatch.setattr(narzedzia, "pokaz_wynik_na_karcie", lambda id_, kto: odswiezone.append((id_, kto)))
    monkeypatch.setattr(czekajace_karty, "_w_tle", lambda f: f())
    return wyszlo, odswiezone


def praca(*slowa: str, kto: str = ANIA, rozmowa: str = DM, prywatna: bool = True, **pola) -> narzedzia.Praca:
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor=kto.rsplit(":", 1)[1], prywatna=prywatna),
        kto=kto,
        miejsce=Miejsce("slack", "T1", rozmowa, "9.9"),
        **pola,
    )
    p.slowa = slowa
    p.start = datetime.now(UTC)
    return p


def karta(co: str, narzedzie: str = "probne", **pola) -> int:
    """Karta z wcześniejszej pracy."""
    p = praca("zrób wpis", **pola)
    wynik, _ = narzedzia.wywolaj(p, narzedzie, {"co": co})
    if not p.szkice:  # raz na zlecenie pyta, czy to zmiana wcześniejszej karty: nie, osobna sprawa
        wynik, _ = narzedzia.wywolaj(p, narzedzie, {"co": co, "zamiast": 0})
    assert p.szkice, wynik
    return p.szkice[-1]


def wycofaj(p, **argumenty):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "karta_wycofaj", "argumenty": argumenty})


def stany(*numery: int) -> list[str]:
    return [szkice.szkic(n).stan for n in numery]


def zadanie(nazwa: str = "Wpis dla ekipy") -> int:
    return rutyny.zaloz(
        wlasciciel="UANIA",
        gdzie=rutyny.Gdzie("slack", "T1", DM, True),
        tresc="napisz wpis",
        pora=Pora(CODZIENNIE, 9),
        nazwa=nazwa,
    )


def w_kolejce(nr: int) -> tuple[int, str]:
    """Uruchomienie stałego zadania w kolejce i numer jego pracy."""
    with sesja() as s:
        w = ZlecenieWKolejce(
            kanal="slack", zespol="T1", rozmowa=DM, watek="1", wiadomosc="1", zlecajacy="UANIA", dane="{}", rutyna_id=nr
        )
        s.add(w)
        s.flush()
        return w.id, f"z{w.id}-{w.utworzono:%m%d%H%M%S}"


# --- spis ---------------------------------------------------------------------------------------------------------------
def test_spis_ma_karty_ze_wszystkich_rozmow_a_cudzych_nie_zdradza(slad):
    nr = zadanie()
    a = karta("poniedziałek")
    b = karta("wtorek", rozmowa=INNY_DM)
    c = karta("środa", rutyna=nr, zlecenie="z5-1222100000")
    cudza = karta("sekret Bartka", kto=BARTEK)
    with sesja() as s:
        s.execute(update(Szkic).where(Szkic.id == b).values(utworzono=datetime.now(UTC) - timedelta(days=2)))
    wynik, blad = wycofaj(praca("co czeka na moją zgodę?"))
    assert not blad and "3 działania" in wynik
    wiersze = {n: next(w for w in wynik.splitlines() if w.startswith(f"- nr {n}:")) for n in (a, b, c)}
    assert "„Wpis: poniedziałek”" in wiersze[a] and "dokąd: kanał #ekipa" in wiersze[a] and "dziś" in wiersze[a]
    assert "w tej rozmowie" in wiersze[a] and "w innej rozmowie w Slacku" in wiersze[b] and "dziś" not in wiersze[b]
    assert f"ze stałego zadania nr {nr} „Wpis dla ekipy”" in wiersze[c]
    assert wynik.index(f"nr {b}:") < wynik.index(f"nr {a}:")  # od najstarszej
    assert "Bartka" not in wynik and f"nr {cudza}:" not in wynik
    assert slad == ([], []) and stany(a, b, c, cudza) == [CZEKA] * 4


def test_pusty_spis_to_zwykla_odpowiedz():
    karta("sekret", kto=BARTEK)
    wynik, blad = wycofaj(praca("co czeka?"))
    assert not blad and wynik == "Na zgodę tej osoby nic teraz nie czeka."


def test_na_kanale_widac_tylko_karty_z_tego_kanalu():
    tu = karta("na kanale", rozmowa=KANAL, prywatna=False)
    prywatna = karta("tajne z DM")
    p = praca(PROSBA, rozmowa=KANAL, prywatna=False)
    wynik, _ = wycofaj(p)
    assert f"nr {tu}:" in wynik and "tajne" not in wynik
    assert "czeka jeszcze: 1 działanie" in wynik and "rozmowie prywatnej" in wynik
    wynik, blad = wycofaj(p, numery=[prywatna], slowa=SLOWA)
    assert blad and "tajne" not in wynik and "w innej rozmowie" in wynik
    wynik, _ = wycofaj(p, wszystkie=True, slowa=SLOWA)
    assert stany(tu, prywatna) == [ODRZUCONY, CZEKA] and "tajne" not in wynik and "czeka jeszcze" in wynik


def test_praca_na_prosbe_innej_osoby_nie_widzi_kart_wlasciciela():
    a = karta("moje")
    for p in (praca(), praca("x", przeglad=True)):
        wynik, blad = wycofaj(p)
        assert blad and "moje" not in wynik
        wynik, blad = wycofaj(p, numery=[a], slowa="x")
        assert blad and "moje" not in wynik
    assert stany(a) == [CZEKA]


def test_dlugi_spis_konczy_sie_liczba_reszty(monkeypatch):
    monkeypatch.setattr(czekajace_karty, "MAX_POZYCJI", 2)
    for i in range(5):
        karta(f"wpis {i}")
    wynik, _ = wycofaj(praca("co czeka?"))
    assert "5 działań" in wynik and "jeszcze 3 działania" in wynik and "wpis 4" not in wynik


# --- wycofanie ----------------------------------------------------------------------------------------------------------
def test_wybrane_znikaja_a_wynik_mowi_co_zostalo(slad):
    a, b, c = karta("a"), karta("b", rozmowa=INNY_DM), karta("c")
    wynik, blad = wycofaj(praca("Wycofaj a i b, tamto zostaw"), numery=[a, b], slowa="wycofaj a i b")
    assert not blad and "Wycofane: 2 działania" in wynik and "Dalej czeka na zgodę: 1 działanie" in wynik
    assert f"nr {c} „Wpis: c”" in wynik and stany(a, b, c) == [ODRZUCONY, ODRZUCONY, CZEKA]
    assert slad == ([], [(a, ANIA), (b, ANIA)])


def test_wszystkie_razem_z_kartami_ze_stalych_zadan(slad):
    nr = zadanie()
    numery = [karta(f"w{i}", rozmowa=(DM, INNY_DM)[i % 2], rutyna=(None, nr)[i % 3 == 0]) for i in range(12)]
    cudza = karta("Bartka", kto=BARTEK)
    wynik, blad = wycofaj(praca(PROSBA), wszystkie=True, slowa=SLOWA)
    assert not blad and "Wycofane: 12 działań" in wynik and "nic już nie czeka" in wynik
    assert stany(*numery) == [ODRZUCONY] * 12 and stany(cudza) == [CZEKA] and slad[0] == []
    assert sorted(i for i, _ in slad[1]) == numery
    wynik, blad = wycofaj(praca(PROSBA), wszystkie=True, slowa=SLOWA)  # drugi raz: spokojna prawda
    assert not blad and wynik.startswith("Nic nie wycofałem.") and "nic już nie czeka" in wynik


def test_wszystkie_nie_rusza_kart_z_tej_pracy():
    stara = karta("stara")
    p = praca(PROSBA)
    narzedzia.wywolaj(p, "probne", {"co": "nowa"})
    wynik, _ = wycofaj(p, wszystkie=True, slowa=SLOWA)
    assert stany(stara, p.szkice[-1]) == [ODRZUCONY, CZEKA] and "„Wpis: nowa” (karta z tej pracy)" in wynik


def test_bez_slow_osoby_karta_zostaje():
    a, b = karta("a"), karta("b")
    p = praca("Dzięki, a co z pogodą?", PROSBA)  # starsza wiadomość nie jest dzisiejszą prośbą
    for pola in ({"wszystkie": True}, {"numery": [a, b]}, {"numery": [a], "slowa": SLOWA}):
        assert "nie zabieram" in wycofaj(p, **pola)[0]
    assert stany(a, b) == [CZEKA, CZEKA]


def test_dopisek_w_trakcie_pracy_tez_jest_prosba():
    a = karta("a")
    p = praca("Zrób raport")
    p.slowa_na_start = p.slowa
    p.slowa = (*p.slowa, "i wycofaj ten wpis, który czeka")
    assert "Wycofane: 1 działanie" in wycofaj(p, numer=a, slowa="wycofaj ten wpis")[0] and stany(a) == [ODRZUCONY]


def test_stale_zadanie_widzi_spis_ale_nic_nie_zdejmuje():
    nr, a = zadanie(), karta("a")
    p = praca(rutyna=nr)
    assert f"nr {a}:" in wycofaj(p)[0]
    wynik, blad = wycofaj(p, wszystkie=True, slowa="usuń wszystkie")
    assert blad and "nie ma wiadomości od osoby" in wynik and stany(a) == [CZEKA]


def test_nieznany_cudzy_i_rozstrzygniety_numer(slad):
    a, b, cudza = karta("a"), karta("b"), karta("sekret", kto=BARTEK)
    assert szkice.zatwierdz(b, ANIA).ok
    p = praca(PROSBA)
    wynik, _ = wycofaj(p, numery=[a, b, cudza, 98765], slowa=SLOWA)
    assert "Wycofane: 1 działanie" in wynik and f"nr {b} „Wpis: b” już nie czeka" in wynik
    assert f"nr {cudza}: wśród czekających kart tej osoby nie ma" in wynik and "nr 98765: wśród" in wynik
    assert "sekret" not in wynik and stany(a, b, cudza) == [ODRZUCONY, WYKONANY, CZEKA] and slad[0] == ["b"]
    assert wycofaj(p, numery=[a], wszystkie=True)[1]


def test_jedna_pozycja_ze_wspolnej_karty(slad):
    p1 = praca("trzy wpisy")
    for co in "abc":
        narzedzia.wywolaj(p1, "probne_razem", {"co": co})
    (wspolna,) = p1.szkice
    nr = [x["nr"] for x in karta_zbiorcza.pozycje(szkice.szkic(wspolna))]
    p = praca("Tego b nie chcę")
    assert "na jednej karcie z nr" in wycofaj(p)[0]
    wynik, _ = wycofaj(p, numery=[nr[1]], slowa="tego b nie chcę")
    assert "Wycofane: 1 działanie" in wynik and "Dalej czeka na zgodę: 2 działania" in wynik
    czekaja = [x["tytul"] for sz in szkice.czekajace(ANIA) for x in karta_zbiorcza.pozycje(sz)]
    assert czekaja == ["Wpis: a", "Wpis: c"] and stany(wspolna) == [ODRZUCONY] and slad[0] == []


# --- klik w tej samej chwili --------------------------------------------------------------------------------------------
def test_klik_zatwierdz_wygral_z_wycofaniem(slad, monkeypatch):
    a, b = karta("a"), karta("b")
    prawdziwe = szkice.wycofaj

    def po_kliku(id_, kto, powod):
        if id_ == a:
            assert szkice.zatwierdz(a, ANIA).ok
        return prawdziwe(id_, kto, powod)

    monkeypatch.setattr(szkice, "wycofaj", po_kliku)
    wynik, blad = wycofaj(praca(PROSBA), wszystkie=True, slowa=SLOWA)
    assert not blad and "Wycofane: 1 działanie" in wynik and "Nie wycofane:" in wynik and "poszło" in wynik
    assert slad[0] == ["a"] and stany(a, b) == [WYKONANY, ODRZUCONY]


def test_wycofanie_wygralo_z_klikiem(slad):
    a = karta("a")
    wycofaj(praca(PROSBA), wszystkie=True, slowa=SLOWA)
    w = szkice.zatwierdz(a, ANIA)
    assert not w.ok and "wycofany" in w.tekst and slad[0] == []


# --- usunięte stałe zadanie ---------------------------------------------------------------------------------------------
def test_usuniete_zadanie_zabiera_swoje_karty(slad):
    nr, inne = zadanie(), zadanie("Inne")
    moja = karta("z zadania", rutyna=nr, zlecenie="z1-1222100000")
    z_kolejki = karta("sprzed znacznika", zlecenie=w_kolejce(nr)[1])
    inna, zwykla = karta("z innego", rutyna=inne, zlecenie="z2-1222100000"), karta("z prośby")
    wynik, blad = narzedzia.wywolaj(praca("usuń to zadanie"), "rutyna_zmien", {"numer": nr, "akcja": "usun"})
    assert not blad and "karty czekające na zgodę: 2" in wynik and "czeka jeszcze: 2 działania" in wynik, wynik
    assert stany(moja, z_kolejki, inna, zwykla) == [ODRZUCONY, ODRZUCONY, CZEKA, CZEKA] and slad[0] == []
    assert szkice.szkic(moja).wycofana == czekajace_karty.BEZ_ZADANIA


@pytest.mark.parametrize("en", [False, True])
def test_usuniecie_przyciskiem_mowi_ile_kart_zniknelo(en):
    zdania = {False: "czekały na zgodę, wycofane: 1.", True: "waiting for approval, withdrawn: 1."}
    a = karta("a", rutyna=(nr := zadanie()), zlecenie="z1-1222100000")
    odp = teams_rutyn.klik({"id": nr, "akcja": teams_rutyn.USUN, "en": en}, ANIA)
    assert zdania[en] in json.dumps(odp, ensure_ascii=False) and stany(a) == [ODRZUCONY]
    tekst, *pola = slack_rutyn.po_zmianie("Usunąłem „{}”.", "Wpis", [szkice.szkic(a)])
    assert slowa_kart.w_jezyku(slowa_kart.Lista(en))(tekst, *pola).endswith(zdania[en])
    assert slack_rutyn.po_zmianie("Usunąłem „{}”.", "Wpis", []) == ("Usunąłem „{}”.", "Wpis")


def test_usuniecie_w_aplikacji_oddaje_liczbe_kart():
    a = karta("a", rutyna=(nr := zadanie()), zlecenie="z1-1222100000")
    odp = rutyny_api.usun(nr)
    assert odp.pop("cofnij") and odp == {"ok": True, "wycofane": 1} and stany(a) == [ODRZUCONY]


def test_wstrzymanie_zadania_nie_rusza_kart():
    a = karta("a", rutyna=(nr := zadanie()), zlecenie="z1-1222100000")
    assert rutyny.wstrzymaj(nr, ANIA) and stany(a) == [CZEKA]


def test_numer_po_usunietym_zadaniu_nie_zabiera_starej_karty():
    nr = zadanie()
    stara = karta("z dawnego", rutyna=nr, zlecenie="z1-1222100000")
    with sesja() as s:
        s.execute(update(Rutyna).where(Rutyna.id == nr).values(utworzono=datetime.now(UTC) + timedelta(seconds=5)))
    assert "z usuniętego stałego zadania" in wycofaj(praca("co czeka?"))[0]
    zdjete: list = []
    assert rutyny.usun(nr, zdjete=zdjete) and zdjete == [] and stany(stara) == [CZEKA]


def test_zadanie_usuniete_w_trakcie_uruchomienia():
    nr = zadanie()
    w, ciag = w_kolejce(nr)
    assert czekajace_karty.zdejmij_przebiegu(w) == []
    rutyny.usun(nr)
    a = karta("z ostatniego", rutyna=nr, zlecenie=ciag)
    assert [sz.id for sz in czekajace_karty.zdejmij_przebiegu(w)] == [a] and stany(a) == [ODRZUCONY]


# --- co widzi człowiek i co wie Kamil -----------------------------------------------------------------------------------
@pytest.mark.parametrize("en", [False, True])
def test_wycofana_karta_nie_ma_przyciskow_i_mowi_prawde(en):
    sz = szkice.zapisz(
        Gdzie("wlasciciel", "slack:T1"), ANIA, "probne", {"co": "a"}, Podglad("Wpis", "Treść"), None, en=en
    )
    assert szkice.wycofaj(sz.id, ANIA, szkice.NA_SLOWA)
    sz = szkice.szkic(sz.id)
    assert slowa_kart.po_decyzji(sz).glowa == ("Withdrawn." if en else "Wycofane.")
    for wyglad in (
        json.dumps(slack.bloki_rozstrzygniete(sz, None), ensure_ascii=False),
        json.dumps(teams.karta_rozstrzygnieta(sz, None), ensure_ascii=False),
    ):
        assert ("Withdrawn" if en else "Wycofane") in wyglad and "zatwierdz" not in wyglad and "wycofane:" not in wyglad
    assert zgoda.stan_karty(sz) == "Wycofane"


def test_kamil_wie_ze_to_nie_byla_odmowa_kliknieciem():
    a = karta("a")
    szkice.wycofaj(a, ANIA, szkice.NA_SLOWA)
    b = karta("b")
    szkice.wycofaj(b, ANIA, czekajace_karty.BEZ_ZADANIA)
    assert not szkice.szkic(a).zdjal_program and szkice.szkic(b).zdjal_program
    assert "człowiek wycofał to w wiadomości" in po_zgodzie.informacja([(szkice.szkic(a), {})])
