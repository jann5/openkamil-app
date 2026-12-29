"""Gdy brakujące narzędzie ma inną działającą drogę, Kamil ją dostaje i robi zadanie, a człowiek nie widzi karty z prośbą
o podłączenie. Gdy innej drogi nie ma, karta powstaje jak zawsze."""

import sys

import pytest

from openkamil import inna_droga, narzedzia, polaczenia, uwaga
from openkamil.aplikacje import rdzen
from openkamil.ekran import narzedzia_ekranu
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.poczta import konta, narzedzia_poczty
from openkamil.przegladarka import narzedzia_przegladarki as npz

KTO = "slack:T1:U0WL"
GMAIL = "https://mail.google.com"
BRAKI = "Teraz niedostępne"


@pytest.fixture(autouse=True)
def swiat(monkeypatch):
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    monkeypatch.setattr(narzedzia.zgody, "_jest_wlascicielem", lambda kto: kto == KTO)
    monkeypatch.setattr(rdzen, "rekordy", lambda: {"hubspot": {"id": "hubspot", "nazwa": "HubSpot"}})


def _praca(wlasciciel=True, **kw) -> narzedzia.Praca:
    if wlasciciel:
        return narzedzia.Praca(Gdzie("wlasciciel", "slack:T1", autor="U0WL"), kto=KTO, **kw)
    return narzedzia.Praca(Gdzie("slack:T1:U0ANIA123", "slack:T1", autor="U0ANIA123"), kto="slack:T1:U0ANIA123", **kw)


def _popros(p, **a) -> str:
    tekst, _ = narzedzia.wywolaj(p, "popros_o_mozliwosc", a)
    return tekst


# --- prośba opisana samymi słowami --------------------------------------------------------------------------------------
O_SKRZYNKE = [
    ("podłączenie skrzynki pocztowej", "otwórz Ustawienia › Aplikacje i poczta i podłącz skrzynkę"),
    ("skrzynka pocztowa", "Dodaj ją w ustawieniach."),
    ("dostęp do Twojej firmowej poczty", "Zaloguj mnie."),
    ("wysłanie maila z fakturą", "Otwórz w aplikacji OpenKamil Ustawienia › Aplikacje i poczta i dodaj konto."),
    ("możliwość wysłania faktury", "Podłącz swoją skrzynkę Gmail albo Outlook."),
    ("Gmail", "Kliknij Połącz."),
    ("connecting your mailbox", "open Settings › Apps and email and connect a mailbox"),
    ("mailbox access", "Sign in."),
    ("access to your work email", "Let me in."),
    ("sending the invoice", "Connect your email account in the app."),
    ("sending an email", "In the OpenKamil app, open Settings › Apps and email and add an account."),
]


@pytest.mark.parametrize("co, jak", O_SKRZYNKE)
def test_opisana_prosba_o_skrzynke_daje_droge_a_nie_karte(co, jak):
    p = _praca()
    tekst = _popros(p, co=co, jak=jak, po_co="wysłać mail")
    assert GMAIL in tekst and "Karty nie ma" in tekst and p.prosby == []


@pytest.mark.parametrize("co, jak", O_SKRZYNKE)
def test_ta_sama_prosba_bez_przegladarki_albo_o_druga_skrzynke_dalej_jest_karta(monkeypatch, co, jak):
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    p = _praca()
    assert "karta „Wymaga uwagi”" in _popros(p, co=co, jak=jak) and len(p.prosby) == 1
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    monkeypatch.setattr(konta, "lista", lambda: [object()])
    monkeypatch.setattr(polaczenia, "stan", lambda _u: [])
    p = _praca()
    assert "karta „Wymaga uwagi”" in _popros(p, co=co, jak=jak) and len(p.prosby) == 1


PRAWDZIWE = [
    ("dostęp do Notion", "Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i połącz konto."),
    ("strona Ustalenia w Notion", "Udostępnij ją integracji Kamila."),
    ("Notion access", "Open Knowledge › Knowledge sources and connect an account. Email me if it fails."),
    ("HubSpot", "Otwórz Ustawienia › Aplikacje i poczta i połącz HubSpot."),
    ("foldery na Macu", "Kliknij ikonę OpenKamil na górnym pasku Maca › Pliki na Macu i wybierz folder."),
    ("dostęp do folderu Umowy", "Udostępnij folder na adres kamil@gmail.com albo wyślij link mailem."),
    ("access to the Contracts folder", "Share it with kamil@gmail.com or send me the link by email."),
    ("plik umowy", "Wyślij mi ten plik tutaj albo mailem."),
    ("the signed contract", "Upload the file here or forward the email with it."),
    ("adres e-mail klienta", "Podaj go w tym wątku."),
    ("Dropbox", "Zaloguj się mailem w Dropboksie i udostępnij plik."),
    ("Dropbox", "Log in with your email and share the file."),
    ("zgoda szefa", "Poproś szefa, żeby podpisał umowę i odesłał ją mailem."),
    ("dostęp do bazy zamówień", "Dodaj bazę w Wiedza › Źródła wiedzy."),
]


@pytest.mark.parametrize("co, jak", PRAWDZIWE)
@pytest.mark.parametrize("wlasciciel", [True, False])
def test_prawdziwa_prosba_od_razu_ma_karte(co, jak, wlasciciel):
    p = _praca(wlasciciel)
    assert "karta „Wymaga uwagi”" in _popros(p, co=co, jak=jak)
    [pr] = uwaga.czekajace(p.prosby)
    assert pr.opis == jak and pr.strona == co


def test_gdy_czlowiek_ma_zrobic_co_innego_karta_jest_za_drugim_razem():
    """Dostęp do cudzej wspólnej skrzynki nadaje człowiek: Kamil zna już drogę przez stronę i mówi, że to nie to."""
    p, a = _praca(), {"co": "dostęp do skrzynki biuro", "jak": "Nadaj mi do niej uprawnienia w panelu firmy."}
    assert "usluga=inne" in _popros(p, **a, usluga="inne") and p.prosby == []
    assert "karta „Wymaga uwagi”" in _popros(p, **a, usluga="inne") and len(p.prosby) == 1


def test_powtorzona_prosba_o_skrzynke_dalej_daje_droge():
    p, (co, jak) = _praca(), O_SKRZYNKE[0]
    for _ in range(3):
        assert GMAIL in _popros(p, co=co, jak=jak)
    assert p.prosby == []


@pytest.mark.parametrize("usluga", ["skrzynka pocztowa", "firmowa skrzynka Gmail", "konto e-mail", "work inbox"])
def test_usluga_nazwana_po_swojemu_tez_jest_poczta(usluga):
    p = _praca()
    assert GMAIL in _popros(p, usluga=usluga, co="wysyłka", jak="Podłącz.") and p.prosby == []


@pytest.mark.parametrize(
    "jak",
    [
        "Otwórz Ustawienia › Aplikacje i poczta i podłącz konto.",
        "Open Settings › Apps and email and connect the account.",
        "Otwórz Wiedza › Źródła wiedzy i kliknij Połącz.",
    ],
)
def test_podlaczenie_bez_nazwy_kaze_wskazac_czego(jak):
    p = _praca()
    tekst = _popros(p, co="konto firmy", jak=jak)
    assert "usluga" in tekst and "narzedzie" in tekst and p.prosby == []
    # Aplikacja spoza listy, nazwana wprost, dostaje kartę jak dotąd.
    assert "karta „Wymaga uwagi”" in _popros(p, co="konto firmy", jak=jak, usluga="Google Drive")


@pytest.mark.parametrize("co, jak", [O_SKRZYNKE[0], O_SKRZYNKE[6]])
def test_innej_osobie_skrzynka_nic_nie_da_wiec_karty_nie_ma(co, jak):
    p = _praca(wlasciciel=False)
    tekst = _popros(p, co=co, jak=jak)
    assert "Karty nie ma" in tekst and GMAIL not in tekst and p.prosby == []


# --- wyszukiwanie --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("zapytanie", ["wyślij mail z załącznikiem", "send email attachment", "poczta", "gmail"])
def test_szukanie_poczty_pokazuje_droge_a_nie_brak(zapytanie):
    tekst = narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": zapytanie})
    droga = tekst.index("Zrobisz to od razu inną drogą")
    braki = tekst.find(BRAKI)
    czesc = tekst[droga : braki if braki > droga else None]
    assert GMAIL in czesc and "poczta_" in czesc and "popros_o_mozliwosc" not in czesc
    assert tekst.count("Pocztę robisz w swojej przeglądarce") == 1  # wspólna droga stoi raz
    assert braki < 0 or "\n- poczta_" not in tekst[braki:]
    assert "Nie ma takiego narzędzia" not in tekst


@pytest.mark.parametrize("zapytanie", ["gmail", "email", "send email attachment", "mailbox"])
def test_droga_uslugi_nazwanej_wprost_stoi_pierwsza(zapytanie):
    tekst = narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": zapytanie})
    assert tekst.startswith("Zrobisz to od razu inną drogą")


def test_szukanie_uslugi_bez_innej_drogi_dalej_pokazuje_brak():
    tekst = narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": "notatki obsidian"})
    assert "inną drogą, bez proszenia" not in tekst
    assert "popros_o_mozliwosc" in tekst and "obsidian_szukaj" in tekst[tekst.index(BRAKI) :]


def test_druga_usluga_z_zapytania_nie_ginie_za_droga_poczty():
    tekst = narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": "gmail salesforce"})
    assert tekst.startswith("Zrobisz to od razu") and "Jeśli chodzi też o coś innego" in tekst
    assert "innym słowem" in tekst and "salesforce" not in tekst.lower()
    assert "coś innego" not in narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": "gmail"})


def test_szukanie_poczty_bez_przegladarki_dalej_pokazuje_brak(monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    tekst = narzedzia._szukaj_w_katalogu(_praca(), {"zapytanie": "wyślij mail z załącznikiem"})
    assert "inną drogą, bez proszenia" not in tekst
    braki = tekst[tekst.index(BRAKI) :]
    assert "popros_o_mozliwosc" in braki and "\n- poczta_" in braki and "podłącz skrzynkę" in braki


def test_szukanie_od_innej_osoby_nie_daje_drogi_przez_poczte_wlasciciela():
    tekst = narzedzia._szukaj_w_katalogu(_praca(wlasciciel=False), {"zapytanie": "wyślij mail z załącznikiem"})
    assert "inną drogą, bez proszenia" not in tekst and GMAIL not in tekst


def test_opis_i_wywolanie_wylaczonego_narzedzia_daja_sama_droge():
    p = _praca()
    n = next(x for x in narzedzia._wszystkie() if x.wlaczone is narzedzia_poczty.wlaczone and x.w_katalogu)
    for tekst in (narzedzia._opisz(p, {"nazwa": n.nazwa}), narzedzia._wywolaj(p, {"nazwa": n.nazwa, "argumenty": {}})):
        assert GMAIL in tekst and "niedostępne" not in tekst


def _mac(monkeypatch):
    monkeypatch.setattr(narzedzia_ekranu, "wlaczone", lambda: True)
    podmienione = [
        narzedzia.replace(n, wlaczone=lambda: True, dla=None) if n.nazwa.startswith("mac_kalendarz") else n
        for n in narzedzia.NARZEDZIA
    ]
    monkeypatch.setattr(narzedzia, "NARZEDZIA", podmienione)


@pytest.mark.skipif(sys.platform == "win32", reason="program Kalendarz jest na Macu; Windows ma windows_kalendarz")
def test_na_macu_kalendarz_ma_te_sama_zasade(monkeypatch):
    """Druga rzecz z tą samą zasadą: zamiast karty „Nic nie trzeba podłączać” Kamil wie, czym czytać kalendarz."""
    _mac(monkeypatch)
    p = _praca()
    for nazwa in ("kalendarz", "kalendarz_podlacz"):
        tekst = _popros(p, narzedzie=nazwa)
        assert "mac_kalendarz" in tekst and "Karty nie ma" in tekst and p.prosby == []
    tekst = narzedzia._szukaj_w_katalogu(p, {"zapytanie": "podłącz kalendarz"})
    assert "mac_kalendarz_zmien (oba" in tekst
    assert "- kalendarz_podlacz:" not in tekst


def test_droga_jest_tylko_gdy_naprawde_dziala(monkeypatch):
    monkeypatch.setattr(narzedzia_ekranu, "wlaczone", lambda: True)  # ekran jest, a Kalendarza w tym zleceniu nie ma
    monkeypatch.setattr(narzedzia, "_po_nazwie", lambda *_a, **_k: None)
    for n in narzedzia._wszystkie():
        droga = inna_droga.narzedzia(n, _praca())
        assert not droga or n.wlaczone is narzedzia_poczty.wlaczone, n.nazwa


def test_przeglad_po_zleceniu_o_nic_nie_prosi_jak_dotad():
    p = _praca(przeglad=True)
    assert "nie prosisz człowieka" in _popros(p, co=O_SKRZYNKE[0][0], jak=O_SKRZYNKE[0][1]) and p.prosby == []


def test_pusta_prosba_dalej_mowi_czego_brakuje():
    with pytest.raises(BladPamieci, match="Podaj co"):
        narzedzia._popros_o_mozliwosc(_praca(), {})
