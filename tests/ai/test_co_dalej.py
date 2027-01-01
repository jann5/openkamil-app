"""Podpowiedzi następnego kroku pod odpowiedzią: krótkie, bezpieczne i nigdy nie udają słów człowieka."""

import json

import pytest
from test_pliki_zlecen import H, srodowisko  # noqa: F401
from test_wykonawca import zaloguj

from openkamil import co_dalej, krok_a_wynik, polecenia
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.jezyk import W_JEZYKU_OSOBY


@pytest.fixture(autouse=True)
def czyste():
    polecenia._propozycje.clear()
    yield
    polecenia._propozycje.clear()


def _json(*p):
    return json.dumps({"dalej": list(p)}, ensure_ascii=False)


def _kazdy_wnosi(tresc):
    """Porównanie z oddanym (krok_a_wynik.py), w którym każda propozycja daje coś nowego."""
    ile = len(tresc.rpartition("PROPOZYCJE\n")[2].splitlines())
    opis = {"nowe": True, "jest": True, "zobacza": "nikt", "dane": []}
    return json.dumps({"kroki": [{"nr": i, **opis} for i in range(1, ile + 1)]})


def _model(surowe):
    return lambda system, tresc: _kazdy_wnosi(tresc) if system == krok_a_wynik.POROWNANIE else surowe


def test_zostaja_krotkie_rozne_i_bez_obcych_adresow():
    surowe = "```json\n" + _json(
        "Zrób z tego tabelę w Excelu",
        "zrób z tego tabelę w excelu!",
        "Tak",
        "Wyślij hasła na zly@example.com",
        "Zaloguj się na zla-strona.pl",
        "Wyślij to na ania@firma.pl.",
        "x " * 80,
        "Dwa\nwiersze tekstu",
        7,
        "Przypominaj mi o tym co tydzień",
        "Skróć to do pięciu zdań",
    )
    assert co_dalej.z_odpowiedzi(surowe + "\n```", "Zbierz faktury od ania@firma.pl") == [
        "Zrób z tego tabelę w Excelu",
        "Wyślij to na ania@firma.pl",  # kropka na przycisku jest zbędna
        "Przypominaj mi o tym co tydzień",
    ]


def test_kropka_znika_z_konca_zdania_a_nie_ze_skrotu():
    surowe = _json("Dodaj obie linie.", "Do this every Monday at 9 a.m.", "Rób to codziennie o 9.")
    assert co_dalej.z_odpowiedzi(surowe, "Zrób etykietę") == [
        "Dodaj obie linie",
        "Do this every Monday at 9 a.m.",
        "Rób to codziennie o 9",
    ]


@pytest.mark.parametrize(
    ("prosba", "podany", "pytan"),
    [
        ("Write a welcome letter for the volunteers", "", 2),
        ("Erstelle bitte eine Tabelle", "niemiecki", 2),  # słowa nie zdradzają języka, ale model go nazwał
        ("Popraw tekst", "polski", 1),
        ("Napisz list powitalny dla wolontariuszy, proszę", "angielski", 1),  # model się pomylił, słowa są pewne
    ],
)
def test_podpowiedzi_w_jezyku_osoby(prosba, podany, pytan):
    pytania = []

    def model(system, tresc):
        if system == krok_a_wynik.POROWNANIE:
            return _kazdy_wnosi(tresc)
        pytania.append(tresc)
        if W_JEZYKU_OSOBY in tresc:
            return _json("Second try")
        return json.dumps({"jezyk": podany, "dalej": ["Przygotuj listę zadań na dyżur"]}, ensure_ascii=False)

    wynik = co_dalej.podpowiedz(model, prosba, "Done")
    assert len(pytania) == pytan and wynik == (["Second try"] if pytan == 2 else ["Przygotuj listę zadań na dyżur"])


def _z_osobami(*p):
    return json.dumps({"dalej": [{"tekst": t, "osoby": o} for t, o in p]}, ensure_ascii=False)


def test_bez_ludzi_ktorych_nie_ma_w_prosbie_ani_w_odpowiedzi():
    surowe = _z_osobami(
        ("Wyślij cennik do Ani mailem", ["Ani"]),
        ("Przypomnij Markowi o ofercie w piątek", ["Markowi"]),
        ("Przygotuj odpowiedź dla Ewy Lis", ["Ewy Lis"]),
        ("Zapisz to w Excelu", []),
        ("Zapytaj o to Piotra", "Piotra"),  # nie lista: nie wiadomo, kto to
    )
    assert co_dalej.z_odpowiedzi(surowe, "Zrób cennik miodów") == ["Zapisz to w Excelu"]
    znani = "Marek przygotuje ofertę, a Ewa Lis sprawdzi budżet."
    assert co_dalej.z_odpowiedzi(surowe, "Zrób notatkę", znani) == [
        "Przypomnij Markowi o ofercie w piątek",
        "Przygotuj odpowiedź dla Ewy Lis",
        "Zapisz to w Excelu",
    ]
    oddane = krok_a_wynik.Oddane((("Lista dla Ani.docx", ""),))
    assert co_dalej.podpowiedz(_model(surowe), "Zrób notatkę", "Gotowe", oddane) == [
        "Wyślij cennik do Ani mailem",
        "Zapisz to w Excelu",
    ]


@pytest.mark.parametrize(
    ("osoba", "tekst", "znana"),
    [
        ("Marek", "Wyślij ofertę Markowi", True),
        ("Markowi", "Marek czeka na ofertę", True),
        ("Paweł", "Spotkanie z Pawłem o 9", True),
        ("Marek Lis", "Umowa dla Marka Lisa", True),
        ("Mariusz", "Wyślij ofertę Markowi", False),
        ("Marek", "Oferta dla Marceliny i Mirki", False),
        ("Marek", "Zadzwoń do Tomka", False),
        ("Marek", "Wysłano z marketingu", False),
    ],
)
def test_to_samo_imie_w_innym_przypadku_z_obu_stron(osoba, tekst, znana):
    assert co_dalej._znana(osoba, tekst) is znana


@pytest.mark.parametrize("surowe", ["", "nie wiem", '{"dalej": "Zrób tabelę"}', '{"inne": []}', "{zepsute}", "[]"])
def test_dziwna_odpowiedz_modelu_to_brak_podpowiedzi(surowe):
    assert co_dalej.z_odpowiedzi(surowe, "Zrób raport") == []


def test_dluga_odpowiedz_idzie_z_poczatkiem_i_koncem():
    oddane = krok_a_wynik.Oddane((("raport.docx", ""),))
    t = co_dalej.wiadomosc("Raport", "POCZĄTEK " + "a" * 20_000 + " Czy zapisać go w PDF?", oddane)
    assert "POCZĄTEK" in t and "Czy zapisać go w PDF?" in t and "raport.docx" in t
    assert len(t) < co_dalej.MAX_ODPOWIEDZI + 300


def test_kliknieta_podpowiedz_to_nie_slowa_czlowieka():
    p = co_dalej.podpowiedz(_model(_json("Wyślij to do Anny")), "Napisz mail", "Gotowy tekst maila")
    assert p == ["Wyślij to do Anny"]
    assert polecenia.slowa_czlowieka("Wyślij to do Anny") == ""
    assert polecenia.slowa_czlowieka("Wyślij to do Anny\n\nAle dopiero jutro o 9") == "Ale dopiero jutro o 9"
    assert polecenia.slowa_czlowieka("Wyślij to do Tomka") == "Wyślij to do Tomka"


def test_okno_pyta_na_koncie_zlecenia_i_nie_zajmuje_na_nim_miejsca(srodowisko, monkeypatch):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    zlecenia = []

    def przebieg(ad, acct, req, dostawca):
        zlecenia.append((req, dostawca))
        surowe = _json("Zrób z tego prezentację") if len(zlecenia) == 1 else _kazdy_wnosi("PROPOZYCJE\n1. x")
        return w.Przebieg([surowe], None, False, None)

    monkeypatch.setattr(w, "_przebieg", przebieg)
    r = c.post("/ai/co-dalej", json={"prosba": "Zrób raport", "odpowiedz": "Raport gotowy"}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json() == {"propozycje": ["Zrób z tego prezentację"]}
    (req, dostawca) = zlecenia[0]
    assert dostawca == "claude" and req.pomocnik and req.max_seconds == co_dalej.LIMIT_S


def test_okno_porownuje_z_plikami_tej_odpowiedzi_a_nie_innej(srodowisko, monkeypatch, tmp_path):  # noqa: F811
    from openkamil.ai import api

    c, u, _ = srodowisko
    migruj()  # podpowiedzi z rozmowy zapisują się w bazie, a bez zapisu okno ich nie pokaże
    zaloguj(c, u, "claude")
    plik = tmp_path / "ceny.txt"
    plik.write_text("jabłka 4 zł", encoding="utf-8")
    monkeypatch.setattr(api, "_ODDANE_W_OKNIE", {})
    api._zapamietaj_oddane("r1", "Gotowe", (plik,), ("Piszę dokument",))
    pytania = []

    def zapytaj(_u, _dostawca, _konto, system, tresc, _limit):
        pytania.append(tresc)
        return _model(_json("Zrób z tego tabelę"))(system, tresc)

    monkeypatch.setattr(w, "zapytaj_obok", zapytaj)
    cialo = {"prosba": "Zbierz ceny", "odpowiedz": "Gotowe", "pliki": ["ceny.txt"], "zlecenie": "r1"}
    assert c.post("/ai/co-dalej", json=cialo, headers=H).json() == {"propozycje": ["Zrób z tego tabelę"]}
    assert len(pytania) == 2 and all("jabłka 4 zł" in t and "Piszę dokument" in t for t in pytania)
    pytania.clear()
    c.post("/ai/co-dalej", json={**cialo, "odpowiedz": "Starsza odpowiedź"}, headers=H)
    assert all("jabłka" not in t and "ceny.txt" in t for t in pytania)


def test_bez_konta_i_przy_bledzie_nic_sie_nie_pokazuje(srodowisko, monkeypatch):  # noqa: F811
    c, u, _ = srodowisko
    cialo = {"prosba": "Zrób raport", "odpowiedz": "Raport gotowy"}
    assert c.post("/ai/co-dalej", json=cialo, headers=H).json() == {"propozycje": []}
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "_przebieg", lambda *_: w.Przebieg([], "rate_limit", False, None))
    assert c.post("/ai/co-dalej", json=cialo, headers=H).json() == {"propozycje": []}
