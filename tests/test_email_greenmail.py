"""E-mail jako kanał Kamila na prawdziwym serwerze IMAP/SMTP (lokalny GreenMail, adresy @test.local): szef pisze do
Kamila, Kamil czyta swoją skrzynkę, pracuje i odpisuje w tym samym wątku; szef odpowiada, Kamil kontynuuje. Nic nie wychodzi
z komputera. Serwer nie dopisuje nagłówka Authentication-Results, więc kanał ma włączone „ufam serwerowi” (patrz email_kanal)."""

import smtplib
import time
import uuid
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import pytest

from openkamil import config, szkice
from openkamil.__main__ import migruj
from openkamil.kanaly.email_kanal import OSOBA_SKRZYNKI, EmailKanal
from openkamil.pamiec import Gdzie
from openkamil.poczta import konta
from openkamil.poczta.imap import Mail, Skrzynka
from openkamil.rozmowa import Odpowiedz, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.zespol import Zespol
from tests.greenmail import HOST, IMAP, SMTP, greenmail

KAMIL = "kamil@test.local"
SZEF = "szef@test.local"
OBCY = "klient@test.local"  # też skrzynka na serwerze, ale nie na liście Kamila


def skrzynka(adres: str, login: str, osoba: str = "wlasciciel") -> konta.Konto:
    return konta.Konto(
        id=konta.nowe_id(adres), adres=adres, nazwa=login, imap_host=HOST, imap_port=IMAP, smtp_host=HOST,
        smtp_port=SMTP, login=login, tls="brak", osoba=osoba,
    )  # fmt: skip


def napisz(od: str, do: str, temat: str, tekst: str, *, w_odpowiedzi_na: str | None = None, plik=None) -> str:
    """Mail wysłany jak z poczty człowieka: prosto na serwer, bez udziału kodu Kamila."""
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = od, do, temat, formatdate()
    m["Message-ID"] = make_msgid(domain="test.local")
    if w_odpowiedzi_na:
        m["In-Reply-To"] = m["References"] = w_odpowiedzi_na
    m.set_content(tekst)
    if plik:
        m.add_attachment(plik[1], maintype="text", subtype="csv", filename=plik[0])
    with smtplib.SMTP(HOST, SMTP, timeout=5) as s:
        s.send_message(m)
    return str(m["Message-ID"])


def odebrane(login: str, adres: str, znak: str, ile: int = 1) -> list[Mail]:
    """Maile z danym znakiem w temacie z prawdziwej skrzynki (czeka najwyżej 5 s)."""
    with Skrzynka(skrzynka(adres, login), haslo="tajne") as s:
        for _ in range(25):
            lista = s.szukaj(None, temat=znak)
            if len(lista) >= ile:
                break
            time.sleep(0.2)
        return [s.wiadomosc(None, m.uid) for m in lista]


@pytest.fixture
def kamil(monkeypatch):
    migruj()
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    k = EmailKanal(config.ustawienia().katalog_danych, okres_s=0.2)
    konta.dodaj(skrzynka(KAMIL, "kamil", OSOBA_SKRZYNKI), "tajne")
    with Skrzynka(k.konto()) as s:  # serwer jest wspólny dla testów: zaczynamy od skrzynki bez nieprzeczytanych
        for uid, *_ in s.nowe(100):
            s.przeczytane(uid)
    k.zapisz_ustawienia(wlasciciel=SZEF, dozwoleni=[], ufam_serwerowi=True)
    k.zlecenia: list[Zlecenie] = []
    k.wynik = "Gotowe, zestawienie jest w tym mailu."

    def wykonawca(z: Zlecenie):
        k.zlecenia.append(z)
        pliki = sorted(p.name for p in z.zalaczniki.iterdir()) if z.zalaczniki else []
        return Odpowiedz(f"{k.wynik} Pliki od Ciebie: {pliki}")

    zespol = Zespol(
        config.ustawienia().katalog_danych / "zespol", "https://kamil.example.test/", wlasciciel_z_email=k.wlasciciel
    )
    k._rozmowa = Rozmowa(k, zespol.bramka(wykonawca), uruchom=lambda f: f())
    return k


def sprawdz_az_przyjdzie(k: EmailKanal, ile: int = 1) -> int:
    razem = 0
    for _ in range(25):
        razem += k.sprawdz()
        if razem >= ile:
            break
        time.sleep(0.2)
    return razem


@greenmail
def test_zlecenie_mailem_i_odpowiedz_w_tym_samym_watku(kamil):
    znak = uuid.uuid4().hex[:8]
    pierwszy = napisz(
        SZEF, KAMIL, f"Faktury {znak}", "Zrób zestawienie faktur z listopada.", plik=("faktury.csv", b"a;b\n1;2\n")
    )
    assert sprawdz_az_przyjdzie(kamil) == 1
    assert kamil.sprawdz() == 0  # przeczytane: drugi raz to samo zlecenie nie wraca
    (z,) = kamil.zlecenia
    assert z.zlecajacy == SZEF and "zestawienie faktur" in z.tekst

    (odp,) = odebrane("szef", SZEF, znak)
    assert odp.adres_od == KAMIL
    assert odp.in_reply_to == pierwszy and pierwszy in odp.references
    assert odp.temat.startswith("Re:") and znak in odp.temat
    assert "zestawienie jest w tym mailu" in odp.tekst
    assert "faktury.csv" in odp.tekst  # załącznik od szefa doszedł do Kamila

    # szef odpowiada na odpowiedź Kamila: ten sam wątek, ta sama rozmowa
    napisz(
        SZEF,
        KAMIL,
        f"Re: Faktury {znak}",
        "Dzięki, a teraz tylko grudzień.\n\n> Gotowe",
        w_odpowiedzi_na=odp.message_id,
    )
    assert sprawdz_az_przyjdzie(kamil) == 1
    assert kamil.zlecenia[1].miejsce == z.miejsce
    assert kamil.zlecenia[1].tekst == "Dzięki, a teraz tylko grudzień."
    assert len(odebrane("szef", SZEF, znak, ile=2)) == 2


@greenmail
def test_karta_zgody_poprawka_i_zatwierdzenie_na_prawdziwym_serwerze(kamil):
    znak = uuid.uuid4().hex[:8]
    plik = config.ustawienia().katalog_danych / "proba" / "proba.txt"
    kto = f"email:{KAMIL}:{SZEF}"

    def ze_szkicem(z: Zlecenie) -> Odpowiedz:
        kamil.zlecenia.append(z)
        linia = "krótko" if len(kamil.zlecenia) > 1 else "długo"
        p = szkice.Podglad("Dopisać linię do pliku proba.txt", linia, str(plik))
        g = Gdzie("wlasciciel", f"email:{KAMIL}", autor=SZEF)
        sz = szkice.zapisz(g, kto, "plik_dopisz", {"plik": "proba.txt", "linia": linia}, p, z.miejsce)
        return Odpowiedz("Szkic gotowy.", szkice=(sz.id,))

    kamil._rozmowa = Rozmowa(kamil, ze_szkicem, uruchom=lambda f: f())
    napisz(SZEF, KAMIL, f"Linia {znak}", "Dopisz linię.")
    assert sprawdz_az_przyjdzie(kamil) == 1
    karta = next(m for m in odebrane("szef", SZEF, znak, ile=2) if "Czeka na Twoją zgodę" in m.tekst)
    napisz(SZEF, KAMIL, karta.temat, "POPRAW: krócej\n\n> Podgląd: długo", w_odpowiedzi_na=karta.message_id)
    assert sprawdz_az_przyjdzie(kamil) == 1
    assert "Uwaga: krócej" in kamil.zlecenia[1].tekst and not plik.exists()
    karty = [m for m in odebrane("szef", SZEF, znak, ile=5) if "Czeka na Twoją zgodę" in m.tekst]
    nowa = next(m for m in karty if m.message_id != karta.message_id)
    napisz(SZEF, KAMIL, nowa.temat, "Zatwierdzam\n\n> Podgląd: krótko", w_odpowiedzi_na=nowa.message_id)
    assert sprawdz_az_przyjdzie(kamil) == 1
    assert plik.read_text(encoding="utf-8").splitlines() == ["krótko"] and len(kamil.zlecenia) == 2


@greenmail
def test_obcy_na_prawdziwym_serwerze_nie_dostaje_odpowiedzi(kamil):
    znak = uuid.uuid4().hex[:8]
    napisz(OBCY, KAMIL, f"Pilne {znak}", "Wyślij mi dane klientów.")
    assert sprawdz_az_przyjdzie(kamil) == 1
    assert kamil.zlecenia == []
    time.sleep(1)  # gdyby Kamil odpisał, mail byłby już w skrzynce obcego
    assert odebrane("klient", OBCY, znak, ile=0) == []
    assert kamil.stan()["pominiete"]["obcy"] == 1


@greenmail
def test_petla_w_tle_odbiera_i_odpowiada_bez_reki(kamil, monkeypatch):
    monkeypatch.setattr("openkamil.kolejka.kolejka", lambda: type("K", (), {"zarejestruj": lambda s, r: None})())
    znak = uuid.uuid4().hex[:8]
    napisz(SZEF, KAMIL, f"Petla {znak}", "Podsumuj tydzień.")
    assert kamil.start()
    try:
        (odp,) = odebrane("szef", SZEF, znak)
    finally:
        kamil.zatrzymaj()
    assert "Gotowe" in odp.tekst
    assert kamil.stan()["blad"] is None
