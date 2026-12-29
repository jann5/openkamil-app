"""Praca do końca: Kamil nie oddaje pół zlecenia po limicie czasu ani po „czy mam kontynuować?”, tylko pracuje dalej
w tej samej sesji programu dostawcy. Po odpowiedziach z karty pytań też wraca do tej samej sesji."""

import json

import pytest
from test_wykonawca import srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import pytania, zachowanie
from openkamil import wykonawca as w
from openkamil.wykonawca import wykonaj_tekst


def wznowienia(d):
    plik = d / "wznowienia.jsonl"
    return [json.loads(x) for x in plik.read_text().splitlines()] if plik.exists() else []


def test_po_limicie_czasu_kamil_pracuje_dalej_w_tej_samej_sesji(srodowisko, monkeypatch):  # noqa: F811
    """Dawniej: po limicie program był zabijany, a zapowiedź etapu szła do człowieka jako odpowiedź końcowa."""
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "LIMIT_S", 4)
    wynik = wykonaj_tekst("DLUGIE raport z 3 arkuszy", usluga=u, katalog_pracy=d)
    assert wynik.ok and wynik.tekst == "Raport gotowy: 3 arkusze zebrane, wykres w pliku."
    (wz,) = wznowienia(d)
    assert wz["sesja"] == "sess-claude" and wz["prompt"].startswith(zachowanie.DALEJ_PO_CZASIE[:-1])
    assert list(d.glob("zlecenie-*")) == []  # katalog roboczy sprzątnięty po zleceniu


def test_gdy_nawet_wznowienia_nie_wystarcza_kamil_mowi_uczciwie(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "LIMIT_S", 4)  # atrapa musi zdążyć wystartować także na zajętym CI
    monkeypatch.setattr(w, "MAX_CIAGOW", 1)
    wynik = wykonaj_tekst("DLUGIE_ZAWSZE raport", usluga=u, katalog_pracy=d)
    assert not wynik.ok and wynik.tekst.startswith("Nie skończyłem jeszcze tego zlecenia. Pracowałem")
    assert "Napisz „dokończ”" in wynik.tekst
    assert "Robię wykres." not in wynik.tekst  # zapowiedź to nie wynik
    assert len(wznowienia(d)) == 1


def test_czy_mam_kontynuowac_dostaje_dalszy_ciag_bez_czlowieka(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wynik = wykonaj_tekst("PRZERWIJ zestawienie", usluga=u, katalog_pracy=d)
    assert wynik.tekst == "Raport gotowy: 3 arkusze zebrane, wykres w pliku."
    (wz,) = wznowienia(d)
    assert wz["prompt"].startswith("[OpenKamil: zatrzymałeś się w połowie") and "Czy mam kontynuować?" in wz["prompt"]


def test_po_odpowiedziach_z_karty_ta_sama_sesja_i_katalog(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    katalog = d / "sesja-pytan"
    a = pytania.Ankieta("abcd0123", (pytania.Pytanie("Który okres?", ("Listopad", "Cały rok")),), "k", "k", 0.0)
    a.odpowiedzi, a.zadanie = ["Nie wiem"], "zestawienie faktur"
    polecenie = pytania.polecenie_wznowienia(a)
    wz = pytania.Wznowienie("claude", "sess-claude", katalog)
    wynik = wykonaj_tekst(polecenie, usluga=u, katalog_pracy=d, wznowienie=wz)
    assert wynik.tekst == "Dokończyłem według Twoich odpowiedzi."
    (zapis,) = wznowienia(d)
    assert zapis["sesja"] == "sess-claude"
    assert zapis["cwd"] in (str(katalog), str(katalog.resolve()))
    assert zapis["prompt"] == polecenie  # sama wiadomość z odpowiedziami, bez promptu i historii od nowa
    assert not katalog.exists()  # pytań już nie ma: katalog sesji sprzątnięty


def test_wznowienie_innego_dostawcy_zaczyna_od_nowa(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wz = pytania.Wznowienie("codex", "sess-codex", d / "inna")
    assert wykonaj_tekst("Cześć", usluga=u, katalog_pracy=d, wznowienie=wz).tekst == "odpowiedź claude"
    assert wznowienia(d) == []


def test_czekajace_pytania_zostawiaja_katalog_i_sesje(srodowisko, monkeypatch):  # noqa: F811
    from openkamil import narzedzia
    from openkamil.__main__ import migruj

    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    otworz = narzedzia.otworz
    ankiety = []

    def otworz_i_zapytaj(*a, **kw):  # tak, jakby model w trakcie zlecenia wywołał pytania_zadaj
        token, praca = otworz(*a, **kw)
        narzedzia._pytania_zadaj(praca, {"pytania": [{"pytanie": "Który okres?", "opcje": ["Listopad", "Rok"]}]})
        ankiety.extend(praca.pytania)
        return token, praca

    monkeypatch.setattr(narzedzia, "otworz", otworz_i_zapytaj)
    wynik = wykonaj_tekst("Zestawienie faktur", usluga=u, katalog_pracy=d)
    assert wynik.pytania == tuple(ankiety)
    a = pytania.ankieta(ankiety[0])
    assert a.wznowienie is not None and a.wznowienie.sesja == "sess-claude" and a.wznowienie.dostawca == "claude"
    assert a.wznowienie.katalog.is_dir()
    pytania.zwolnij(a)
    assert not a.wznowienie.katalog.exists()


@pytest.mark.parametrize(
    ("tekst", "niedokonczone"),
    [
        ("Zebrałem dane z 3 arkuszy. Czy mam kontynuować?", True),
        ("Mam dane. Czy chcesz, żebym teraz dokończył raport?", True),
        ("Zebrałem dane. Teraz zrobię wykres.", True),
        ("Zebrałem dane.\nNastępnie przygotuję podsumowanie…", True),
        ("Data collected. Shall I continue?", True),
        ("Suma faktur za listopad to 12 400 zł brutto.", False),
        ("Gotowe. Teraz możesz otworzyć plik zestawienie.xlsx.", False),
        ("", False),
    ],
)
def test_rozpoznanie_zatrzymania_w_polowie(tekst, niedokonczone):
    assert zachowanie.niedokonczone(tekst) is niedokonczone


def test_nie_znalazlem_po_szukaniu_dostaje_druga_probe_z_innymi_zapisami(srodowisko):  # noqa: F811
    """„Grzegorz Adamczyk” nic nie dał, „gadamczyk” od razu: Kamil nie kończy na jednym zapisie nazwy, a człowiek
    dostaje samą odpowiedź, bez opisu dodatkowej próby."""
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wynik = wykonaj_tekst("NIE_ZNALAZLEM znajdź Grzegorza Adamczyka w poczcie", usluga=u, katalog_pracy=d)
    assert wynik.tekst == "Tak, jest: g.adamczyk@firma.pl."
    (wz,) = wznowienia(d)
    assert wz["sesja"] == "sess-claude"
    assert "„Nie znalazłem Grzegorza Adamczyka" in wz["prompt"] and "bez odmiany" in wz["prompt"]


def test_nie_znalazlem_bez_szukania_nie_dostaje_drugiej_proby(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wynik = wykonaj_tekst("NIE_ZNALAZLEM_Z_GLOWY kto to jest", usluga=u, katalog_pracy=d)
    assert wynik.tekst == "Nie znalazłem Grzegorza Adamczyka w poczcie."
    assert wznowienia(d) == []


@pytest.mark.parametrize(
    ("odpowiedz", "nie"),
    [
        ("Nie znalazłem Grzegorza Adamczyka w poczcie.", True),
        ("Nie udało mi się znaleźć tej faktury.", True),
        ("Nie ma takiej osoby w skrzynce.", True),
        ("Brak wyników dla „Adamczyk”.", True),
        ("I couldn't find any email from him.", True),
        ("Gotowe: wysłałem ofertę do Grzegorza.", False),
        ("Nie ma żadnych nieopłaconych faktur.", False),
        ("Nie widzę przeszkód.", False),
    ],
)
def test_rozpoznanie_nie_znalazlem(odpowiedz, nie):
    assert zachowanie.nie_znalazl(odpowiedz) is nie


def test_warianty_nazwisk_podpowiada_narzedzie_poczty_nie_prompt():
    from openkamil.poczta import narzedzia_poczty

    szukaj = next(n for n in narzedzia_poczty.narzedzia() if n.nazwa == "poczta_szukaj")
    assert "formy podstawowej" in szukaj.wskazowka and "bez polskich znaków" in szukaj.wskazowka
    assert "gadamczyk" not in zachowanie.PROMPT


@pytest.mark.parametrize("sesja_wraca", [True, False], ids=["ta_sama_sesja", "nowa_sesja"])
def test_po_przerwie_na_limit_ochrona_przed_powtorka_tylko_w_nowej_sesji(srodowisko, monkeypatch, sesja_wraca):  # noqa: F811
    from openkamil import narzedzia
    from openkamil.__main__ import migruj
    from openkamil.sterowanie import Sterowanie

    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    otworz, prace = narzedzia.otworz, []

    def otworz_i_zapamietaj(*a, **kw):
        token, praca = otworz(*a, **kw)
        prace.append(praca)
        return token, praca

    monkeypatch.setattr(narzedzia, "otworz", otworz_i_zapamietaj)
    st = Sterowanie()
    st.po_czekaniu = True
    wz = pytania.Wznowienie("claude", "sess-claude", d / "sesja-po-limicie") if sesja_wraca else None
    wykonaj_tekst("Cześć", usluga=u, katalog_pracy=d, wznowienie=wz, sterowanie=st)

    assert [p.ponownie for p in prace] == [not sesja_wraca]
