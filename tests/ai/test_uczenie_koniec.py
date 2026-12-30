"""Sprawdzenie końca zlecenia: tani model ocenia, czy Kamil zrobił całe zlecenie. Pominięty punkt albo „nie mogę”
bez próby innej drogi dostaje dalszą turę w tej samej sesji; krótka rozmowa nie kosztuje dodatkowego przebiegu."""

import json

import pytest
from test_wykonawca import srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import narzedzia, wykonawca
from openkamil import uczenie_koniec as k
from openkamil.__main__ import migruj
from openkamil.przegladarka import slad_stron
from openkamil.wykonawca import wykonaj_tekst


def wczytaj(d, nazwa):
    plik = d / nazwa
    return [json.loads(x) for x in plik.read_text().splitlines()] if plik.exists() else []


def test_pominiety_punkt_dostaje_dalsza_ture_i_wynik_jest_pelny(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wynik = wykonaj_tekst("POMIN_PUNKT 1) zestaw faktury 2) zrób wykres", usluga=u, katalog_pracy=d)
    assert wynik.ok and wynik.tekst == "Gotowe: punkt 1 i punkt 2 (wykres) zrobione."
    (wz,) = wczytaj(d, "wznowienia.jsonl")
    assert wz["sesja"] == "sess-claude"
    assert wz["prompt"].startswith(k.ZNACZNIK) and "Brakuje: punkt 2: wykres" in wz["prompt"]
    sedziowie = wczytaj(d, "sedzia.jsonl")
    assert len(sedziowie) == 2  # ocena, dalsza tura, ocena po niej: oddane
    pierwszy = sedziowie[0]
    assert "Zrobiłem punkt 1." in pierwszy["prompt"] and "zrób wykres" in pierwszy["prompt"]
    assert "mcp__kamil" not in " ".join(pierwszy["args"])  # sędzia bez narzędzi
    assert list(d.glob("zlecenie-*")) == []


def test_nie_moge_bez_proby_dostaje_ture_z_inna_droga(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zal = d / "zalaczniki"
    zal.mkdir()
    (zal / "sprzedaz.csv").write_text("data,netto\n")
    tekst = "NIE_MOGE_BEZ_PROBY zestawienie sprzedaży z pliku"
    wynik = wykonaj_tekst(tekst, usluga=u, katalog_pracy=d, zalaczniki=zal)
    assert wynik.tekst.startswith("Sprawdziłem narzędzia i poszedłem inną drogą")
    (wz,) = wczytaj(d, "wznowienia.jsonl")
    assert "nie da się zrobić" in wz["prompt"] and "narzedzia_szukaj" in wz["prompt"]
    assert "Nie odsyłaj człowieka" in wz["prompt"]
    assert "Załączniki z wątku, które Kamil mógł przeczytać: sprzedaz.csv" in wczytaj(d, "sedzia.jsonl")[0]["prompt"]


def test_najwyzej_dwie_dodatkowe_tury(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wynik = wykonaj_tekst("POMIN_PUNKT SEDZIA_ZAWSZE raport oraz wykres", usluga=u, katalog_pracy=d)
    assert wynik.ok and wynik.tekst == "Gotowe: punkt 1 i punkt 2 (wykres) zrobione."
    assert len(wczytaj(d, "wznowienia.jsonl")) == k.MAX_TUR
    assert len(wczytaj(d, "sedzia.jsonl")) == k.MAX_TUR


def test_nieczytelny_werdykt_zostawia_wynik(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wynik = wykonaj_tekst("POMIN_PUNKT SEDZIA_BELKOT raport oraz wykres", usluga=u, katalog_pracy=d)
    assert wynik.tekst == "Zrobiłem punkt 1."
    assert wczytaj(d, "wznowienia.jsonl") == [] and len(wczytaj(d, "sedzia.jsonl")) == 1


def test_krotka_rozmowa_bez_sedziego(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    assert wykonaj_tekst("Cześć", usluga=u, katalog_pracy=d).tekst == "odpowiedź claude"
    assert wczytaj(d, "sedzia.jsonl") == []


def test_wylaczone_zmienna(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setenv("OPENKAMIL_SPRAWDZENIE_KONCA", "0")
    wynik = wykonaj_tekst("POMIN_PUNKT 1) faktury 2) wykres", usluga=u, katalog_pracy=d)
    assert wynik.tekst == "Zrobiłem punkt 1." and wczytaj(d, "sedzia.jsonl") == []


def test_inny_dostawca_dostaje_prompt_sedziego_w_tresci(srodowisko, monkeypatch):  # noqa: F811
    """Bez promptu systemowego zasady sędziego idą w treści; domyślny werdykt fałszywki: oddane."""
    c, u, d = srodowisko
    zaloguj(c, u, "chatgpt")
    monkeypatch.setattr(u.adaptery["codex"], "obsluguje_system", False)
    wynik = wykonaj_tekst("Zestaw faktury za listopad oraz policz VAT", usluga=u, katalog_pracy=d, dostawca="chatgpt")
    assert wynik.ok and wynik.tekst == "odpowiedź codex"
    sedziowie = wczytaj(d, "sedzia.jsonl")
    assert len(sedziowie) <= 1  # bez sesji (gdy CLI jej nie podało) sędzia nie ma czego wznawiać
    for s in sedziowie:
        assert s["prompt"].startswith(k.PROMPT[:40])


def test_sedzia_i_dalsza_tura_wiedza_ze_strona_czeka_na_logowanie(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    migruj()
    zaloguj(c, u, "claude")
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:1")
    monkeypatch.setattr(wykonawca, "_przeglad", lambda *_a, **_k: None)
    otworz = narzedzia.otworz

    def z_otwarta_strona(*a, **k):
        token, praca = otworz(*a, **k)
        slad_stron.odczytano(praca, "glowna", "K1", "https://crm.example.com/", logowanie=True)
        return token, praca

    monkeypatch.setattr(narzedzia, "otworz", z_otwarta_strona)
    wykonaj_tekst("POMIN_PUNKT 1) faktury 2) wykres", usluga=u, katalog_pracy=d)
    gdzie = "crm.example.com w przeglądarce Kamila"
    assert f"nie otworzyły: {gdzie}: pokazuje logowanie i nadal" in wczytaj(d, "sedzia.jsonl")[0]["prompt"]
    assert f"Na zalogowanie czeka: {gdzie}." in wczytaj(d, "wznowienia.jsonl")[0]["prompt"]


# --- czysta logika ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tekst", "odpowiedz", "uzyte", "warto"),
    [
        ("Cześć", "Cześć! W czym pomóc?", (), False),
        ("Ile to 2+2?", "4", (), False),
        ("Sprawdź cennik", "Niestety nie mogę otworzyć tej strony.", (), True),
        ("Napisz maila", "Mogę to przygotować, jeśli chcesz.", (), True),
        ("Zrób zestawienie", "Proszę wkleić treść pliku.", (), True),
        ("Ile faktur?", "8", ("plik_czytaj",), True),
        ("Ile faktur?", "8", ("postep",), False),
        ("Zestaw faktury oraz zrób wykres", "Zestawienie gotowe.", (), True),
        ("1) faktury\n2) wykres", "Gotowe.", (), True),
        ("Zrób 1) faktury 2) wykres", "Gotowe.", (), True),
        ("Zestawienie", "", ("plik_czytaj",), False),
    ],
)
def test_warto_sprawdzic(tekst, odpowiedz, uzyte, warto):
    assert k.warto_sprawdzic(tekst, odpowiedz, uzyte) is warto


@pytest.mark.parametrize(
    ("tekst", "oczekiwany"),
    [
        ('{"stan": "oddane", "brakuje": "", "za_wczesnie": false}', k.Werdykt("oddane")),
        ('Werdykt:\n{"stan": "Kontynuuj", "brakuje": "wykres"}', k.Werdykt("kontynuuj", "wykres")),
        ('{"stan": "zablokowane", "brakuje": "x", "za_wczesnie": true}', k.Werdykt("zablokowane", "x", True)),
        ('{"stan": "zablokowane", "za_wczesnie": "tak"}', k.Werdykt("zablokowane")),
        ('{"stan": "gotowe"}', None),
        ("nie wiem", None),
        ("", None),
        ('{"stan": "oddane"} a potem {"stan": "czeka"}', k.Werdykt("czeka")),
    ],
)
def test_odczytaj(tekst, oczekiwany):
    assert k.odczytaj(tekst) == oczekiwany


def test_dalej_tylko_przy_brakach_albo_poddaniu_sie_za_wczesnie():
    assert k.Werdykt("kontynuuj").dalej
    assert k.Werdykt("zablokowane", za_wczesnie=True).dalej
    assert not k.Werdykt("zablokowane").dalej  # uczciwe „brakuje konta”: bez dalszej tury
    assert not k.Werdykt("czeka").dalej and not k.Werdykt("oddane").dalej


def test_blad_sedziego_nie_psuje_zlecenia():
    def zepsuty(system, tresc):
        raise RuntimeError("CLI padło")

    assert k.ocen(zepsuty, "x") is None


def test_wiadomosc_pokazuje_slad_pracy_i_przycina():
    t = k.wiadomosc(
        "Zrób ofertę" + "x" * 5000,
        "Oferta gotowa",
        uzyte=["plik_czytaj", "plik_czytaj", "szkic_zapisz"],
        narzedzia=["plik_czytaj", "narzedzia_szukaj"],
        szkice=1,
        pliki=["oferta.pdf"],
        historia="wcześniej",
    )
    assert "plik_czytaj, szkic_zapisz" in t and "narzedzia_szukaj znajduje kolejne" in t
    assert "Szkice czekające na zatwierdzenie człowieka: 1" in t and "oferta.pdf" in t
    assert t.startswith("Wcześniej w rozmowie") and len(t) < 7000


def test_sedzia_widzi_co_kamil_odpisal_w_trakcie():
    t = k.wiadomosc(
        "Zrób raport", "Raport gotowy.", uzyte=(), narzedzia=(), szkice=0, pliki=(), w_trakcie=["8 stycznia to piątek."]
    )
    assert "- 8 stycznia to piątek." in t and "załatwione" in t
    assert t.index("załatwione") < t.index("Odpowiedź Kamila:")
    assert "załatwione" not in k.wiadomosc("Zrób raport", "Raport.", uzyte=(), narzedzia=(), szkice=0, pliki=())


def test_dluga_odpowiedz_pokazuje_poczatek_i_koniec_z_przerwa():
    maile = "\n\n".join(f"{i}. Mail do klienta {i:02d} " + "treść " * 80 for i in range(1, 31))
    t = k.wiadomosc("Napisz 30 maili", maile, uzyte=(), narzedzia=(), szkice=0, pliki=())
    assert "1. Mail do klienta 01" in t and "30. Mail do klienta 30" in t
    assert "pominiętych tylko w tym podglądzie" in t and "to nie jest brak" in t
    assert len(t) < k.ODPOWIEDZ_ZNAKI + 1000
    krotka = k.wiadomosc("Napisz mail", "Krótki mail.", uzyte=(), narzedzia=(), szkice=0, pliki=())
    assert "pominiętych" not in krotka


def test_bez_strony_z_logowaniem_slad_i_notatka_nic_o_niej_nie_mowia():
    t = k.wiadomosc("Sprawdź CRM", "Zaloguj się w CRM i napisz „gotowe”.", uzyte=(), narzedzia=(), szkice=0, pliki=())
    assert t.endswith("Strony, które wymagają logowania albo się nie otworzyły: żadne")
    w = k.Werdykt("zablokowane", "nie otworzył strony", True)
    assert "Na zalogowanie czeka" not in k.notatka(w, "Zaloguj się.")
    z = k.notatka(w, "Zaloguj się.", logowanie="crm.example.com w oknie „Główna”")
    assert z.startswith(k.ZNACZNIK) and "zostaw w odpowiedzi prośbę o zalogowanie" in z and z.count("]") == 1


def test_notatki_zaczynaja_sie_znacznikiem_i_mowia_co_zrobic():
    n = k.notatka(k.Werdykt("kontynuuj", "punkt 3"), "Zrobiłem 1 i 2.")
    assert n.startswith(k.ZNACZNIK) and "Brakuje: punkt 3" in n and "bez pytania, czy kontynuować" in n
    z = k.notatka(k.Werdykt("zablokowane", "nie szukał", True), "Nie mogę.")
    assert z.startswith(k.ZNACZNIK) and "narzedzia_szukaj" in z and "czego konkretnie brakuje" in z
