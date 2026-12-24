"""Mail nie wyszedł: człowiek czyta, co się stało, że treść nie przepadła i co ma zrobić, także w angielskim oknie."""

import re
import smtplib
from email.message import EmailMessage

import pytest

from openkamil import config, jezyk_okna, narzedzia, siec
from openkamil.pamiec import BladPamieci, Gdzie, NieWiadomo
from openkamil.poczta import konta, narzedzia_poczty, smtp

ADRES = "biuro@test.local"


@pytest.fixture(autouse=True)
def skrzynka():
    config.ustawienia.cache_clear()
    k = konta.Konto(konta.nowe_id(ADRES), ADRES, "Biuro", "127.0.0.1", 1, "127.0.0.1", 1, "biuro", tls="brak")
    return konta.dodaj(k, "haslo")


class Serwer:
    def __init__(self, logowanie=None, wysylka=None, odrzuceni=None):
        self.logowanie, self.wysylka, self.odrzuceni = logowanie, wysylka, odrzuceni or {}

    def has_extn(self, _):
        return True

    def login(self, *_):
        if self.logowanie:
            raise self.logowanie

    def send_message(self, _):
        if self.wysylka:
            raise self.wysylka
        return self.odrzuceni

    def quit(self):
        pass


def _mail() -> EmailMessage:
    m = EmailMessage()
    m["To"] = "ania@firma.pl"
    return m


ZLE_HASLO = smtplib.SMTPAuthenticationError(535, b"5.7.8 Bad credentials")
WYLACZONE = smtplib.SMTPAuthenticationError(535, b"5.7.139 SmtpClientAuthentication is disabled for the Tenant.")
PRZYPADKI = [
    (Serwer(ZLE_HASLO), "zaloguj", "nie przyjęła hasła do biuro@test.local.*Ustawienia.*wpisz hasło.*wyślij ponownie"),
    (Serwer(WYLACZONE), "wlacz", "Poproś osobę, która prowadzi.*Authenticated SMTP.*wyślij ponownie"),
    (Serwer(smtplib.SMTPServerDisconnected("x")), "poczekaj", "przerwał logowanie.*Za kilka minut"),
    (
        Serwer(None, smtplib.SMTPRecipientsRefused({"x@y.pl": (550, b"5.1.1 no user")})),
        None,
        "adresy: x@y.pl.*literówki",
    ),
    (Serwer(None, smtplib.SMTPRecipientsRefused({"x@y.pl": (451, b"4.7.1 greylisted")})), None, "chwilowo.*Za kilka"),
    (Serwer(None, smtplib.SMTPDataError(451, b"4.3.0 later")), None, "chwilowo go nie przyjęła.*Za kilka minut"),
    (
        Serwer(None, smtplib.SMTPRecipientsRefused({"x@y.pl": (550, b"5.4.5 Daily user sending limit exceeded.")})),
        None,
        "dziś więcej.*Jutro napisz.*powód „550 5.4.5 Daily user sending limit exceeded”",
    ),
    (Serwer(None, smtplib.SMTPDataError(421, b"4.7.0 Try again later")), None, "za dużo poszło ich naraz.*Za godzinę"),
    (Serwer(None, smtplib.SMTPDataError(552, b"5.3.4 too big")), None, "jest za duży.*załączniki pominąć"),
    (
        Serwer(None, smtplib.SMTPDataError(554, b"5.7.1 Rejected. Looks like: spam.")),
        None,
        "bez zmian nic nie da.*554 5.7.1 Rejected; Looks like; spam”",
    ),
]


@pytest.mark.parametrize("serwer, krok, tekst", PRZYPADKI)
def test_czlowiek_wie_co_sie_stalo_i_co_zrobic(serwer, krok, tekst, skrzynka, monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: serwer)
    with pytest.raises(BladPamieci, match=tekst) as e:
        smtp.wyslij(skrzynka, _mail())
    t = str(e.value)
    assert t.startswith("Mail nie wyszedł") and "Treść mam." in t and getattr(e.value, "krok", None) == krok
    # Kolejka z tego wie, czy oddać gotowy wynik później, czy poczta odmówiła na stałe.
    pewna = "literówki" in t or "bez zmian" in t or "za duży" in t
    assert (siec.za_ile(e.value) is None) is pewna
    # Ekran ustawień mówi o skrzynce, nie o losie jednego maila.
    assert "Mail nie wyszedł" not in getattr(e.value, "stan", "") and "Treść" not in getattr(e.value, "stan", "")
    en = jezyk_okna.po_angielsku(t)
    assert en.startswith("The email didn’t go out") and not re.search(r"[ąćęłńóśźż]", en), en


def test_urwane_wysylanie_nie_udaje_ze_mail_na_pewno_nie_wyszedl(skrzynka, monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: Serwer(None, smtplib.SMTPServerDisconnected("x")))
    with pytest.raises(NieWiadomo, match="Nie wiem, czy mail wyszedł.*Treść mam") as e:
        smtp.wyslij(skrzynka, _mail())
    assert jezyk_okna.po_angielsku(str(e.value)).startswith("I don’t know if the email went out")


def test_sprawdzenie_skrzynki_nie_mowi_o_mailu(skrzynka, monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: Serwer(ZLE_HASLO))
    with pytest.raises(konta.BladSkrzynki) as e:
        smtp.sprawdz_wysylke(skrzynka)
    assert "Mail nie wyszedł" not in str(e.value) and "Treść mam" not in str(e.value)


def test_wynik_nazywa_adres_do_ktorego_mail_nie_doszedl(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: Serwer(odrzuceni={"zly@firma.pl": (550, b"no user")}))
    monkeypatch.setattr(smtp, "odloz", lambda *a: "Wysłane")
    a = {"do": "ania@firma.pl, zly@firma.pl", "temat": "Oferta", "tresc": "Dzień dobry"}
    wynik = narzedzia_poczty.wyslij(narzedzia.Praca(Gdzie()), a)
    assert "do ania@firma.pl:" in wynik and "Nie doszedł do: zly@firma.pl" in wynik
    assert "Nie doszedł" not in narzedzia_poczty.wyslij(narzedzia.Praca(Gdzie()), {**a, "do": "ania@firma.pl"})
