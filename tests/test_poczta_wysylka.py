"""P2: wysyłka maila i porządki w skrzynce przez model zgód. Wszystko na lokalnym GreenMail (adresy @test.local);
testy z serwerem idą tylko z OPENKAMIL_TEST_GREENMAIL=1 (CI na tym komputerze nie dzieli skrzynki z innymi
przebiegami). Żaden test nie wysyła niczego poza ten komputer."""

import smtplib
import time
import uuid
from email.message import EmailMessage
from types import SimpleNamespace

import pytest

from openkamil import config, narzedzia, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.poczta import konta, narzedzia_poczty, smtp
from openkamil.poczta.imap import Skrzynka
from openkamil.rozmowa.model import Miejsce
from tests.greenmail import IMAP, SMTP, greenmail

JA = "slack:T1:U0WL"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="U0WL")
WATEK = Miejsce("slack", "T1", "C1", "1700000000.0001")
KLIENT = "klient@test.local"


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


def konto(adres="biuro@test.local", login="biuro", **inne) -> konta.Konto:
    return konta.Konto(
        id=konta.nowe_id(adres),
        adres=adres,
        nazwa="Biuro Testowe",
        imap_host="127.0.0.1",
        imap_port=IMAP,
        smtp_host="127.0.0.1",
        smtp_port=SMTP,
        login=login,
        tls="brak",
        **inne,
    )


def praca(*slowa: str) -> narzedzia.Praca:
    p = narzedzia.Praca(GDZIE, kto=JA, miejsce=WATEK, slowa=slowa)
    p.wejscie = p.katalog_wynikow().parent / f"wej-{uuid.uuid4().hex[:6]}"
    p.wejscie.mkdir()
    return p


def wyslij(p: narzedzia.Praca, **a) -> str:
    return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_wyslij", p=p), a)


def test_karta_maila_mowi_do_kogo_i_z_ktorej_skrzynki(monkeypatch):
    monkeypatch.setattr(konta, "konto", lambda skrzynka: konto())
    a = {"do": KLIENT, "dw": "ola@test.local", "temat": "Oferta", "tresc": "Dzień dobry"}
    p = narzedzia_poczty._podglad_maila(praca(), dict(a))
    assert (p.komu, p.dokad) == (f"{KLIENT}, ola@test.local", "skrzynka biuro@test.local")
    p = narzedzia_poczty._podglad_maila(praca(), {**a, "szkic_w_skrzynce": True})
    assert "nic nie wyjdzie" in p.dokad


def skrzynka_klienta() -> Skrzynka:
    return Skrzynka(konto(KLIENT, "klient"), haslo="tajne")


def czekaj(s: Skrzynka, ile: int = 1, **kryteria):
    maile = []
    for _ in range(25):  # najwyżej 5 s: test nie może wisieć na skrzynce
        maile = s.szukaj(None, **kryteria)
        if len(maile) >= ile:
            return maile
        time.sleep(0.2)
    return maile


# --- bez serwera ------------------------------------------------------------------------------------------------------
def test_adresy_tylko_poprawne_i_bez_powtorzen():
    assert smtp.adresy("Jan <jan@firma.pl>, ola@firma.pl; JAN@firma.pl") == ("jan@firma.pl", "ola@firma.pl")
    with pytest.raises(BladPamieci, match="to nie jest adres"):
        smtp.adresy("jan(at)firma.pl")


def test_temat_nie_dopisze_naglowka_a_podpis_raz():
    m = smtp.zbuduj(konto(podpis="Pozdrawiam\nBiuro"), do=("a@test.local",), temat="Hej\r\nBcc: x@zly.pl", tresc="T")
    assert m["Subject"] == "Hej Bcc: x@zly.pl" and m["Bcc"] is None
    assert m.get_body().get_content().count("Pozdrawiam") == 1
    m = smtp.zbuduj(konto(podpis="Pozdrawiam"), do=("a@test.local",), temat="X", tresc="Dzięki.\nPozdrawiam")
    assert m.get_body().get_content().count("Pozdrawiam") == 1


def test_wykonanie_przyjmie_tylko_przygotowane_zalaczniki(tmp_path):
    obcy = tmp_path / "hasla.txt"
    obcy.write_text("x")
    with pytest.raises(BladPamieci, match="nie jest przygotowanym plikiem"):
        narzedzia_poczty._zalaczniki({"zalaczniki": [str(obcy)]})


def test_zalacznik_tylko_z_plikow_zlecenia():
    konta.dodaj(konto(), "tajne")
    a = {"do": KLIENT, "temat": "X", "tresc": "Y", "zalaczniki": ["/etc/passwd"]}
    wynik, blad = narzedzia.wywolaj(praca("wyślij"), "poczta_wyslij", a)
    assert blad and "nie ma pliku „passwd”" in wynik


def test_za_duzo_zalacznikow_mowi_jak_je_wyslac():
    konta.dodaj(konto(), "tajne")
    a = {"do": KLIENT, "temat": "X", "tresc": "Y", "zalaczniki": [f"{i}.pdf" for i in range(11)]}
    wynik, blad = narzedzia.wywolaj(praca("wyślij"), "poczta_wyslij", a)
    assert blad and "jest 11" in wynik and "ZIP" in wynik and "kilku mailach" in wynik


def test_narzedzia_wysylki_tylko_dla_wlasciciela():
    konta.dodaj(konto(), "tajne")
    inna = narzedzia.Praca(Gdzie("slack:T1:U0INNA", "slack:T1", autor="U0INNA"), kto="slack:T1:U0INNA")
    assert not any(n.nazwa in ("poczta_wyslij", "poczta_porzadkuj") and n.dostepne(inna) for n in narzedzia.NARZEDZIA)
    assert narzedzia._po_nazwie("poczta_wyslij", p=praca()) is not None


# --- lokalny serwer ---------------------------------------------------------------------------------------------------
@greenmail
def test_nowy_zewnetrzny_odbiorca_dostaje_karte_a_mail_z_pdf_wychodzi_po_kliknieciu():
    konta.dodaj(konto(podpis="Biuro Testowe"), "tajne")
    znak = uuid.uuid4().hex[:8]
    p = praca("wyślij klientowi ofertę w PDF")
    (p.wejscie / "oferta.pdf").write_bytes(b"%PDF-1.4 oferta " + znak.encode())

    wynik = wyslij(
        p, do=KLIENT, temat=f"Oferta {znak}", tresc="Dzień dobry,\nw załączniku oferta.", zalaczniki=["oferta.pdf"]
    )
    assert "czeka na zgodę" in wynik and "zewnętrzny adres" in wynik
    (sz,) = [szkice.szkic(i) for i in p.szkice]
    assert sz.tytul == f"Wysłać maila do {KLIENT}: Oferta {znak}"
    assert "Załączniki: oferta.pdf" in sz.podglad and "Biuro Testowe" in sz.podglad
    with skrzynka_klienta() as s:
        assert s.szukaj(None, tekst=znak) == []  # nic nie wyszło przed kliknięciem

    (p.wejscie / "oferta.pdf").write_bytes(b"podmieniony")  # po karcie plik w zleceniu się zmienił: wyjdzie ten z karty
    r = szkice.zatwierdz(sz.id, JA)
    assert r.ok and f"Wysłano z biuro@test.local do {KLIENT}" in r.tekst
    with skrzynka_klienta() as s:
        (m,) = czekaj(s, temat=znak)
        pelny = s.wiadomosc(None, m.uid)
        assert [z.nazwa for z in pelny.zalaczniki] == ["oferta.pdf"]
        assert s.zalacznik(None, m.uid, 1)[1] == b"%PDF-1.4 oferta " + znak.encode()
    with Skrzynka(konta.konto(None)) as s:  # kopia w wysłanych
        assert czekaj(s, temat=znak) or s.szukaj(s.folder("sent").nazwa, temat=znak)


@greenmail
def test_wysylaj_bez_pytania_wysyla_od_razu_a_cofniecie_dziala_natychmiast():
    konta.dodaj(konto(), "tajne")
    znak = uuid.uuid4().hex[:8]
    wynik = wyslij(
        praca(f"wysyłaj maile do {KLIENT} bez pytania"),
        do=KLIENT,
        temat=f"Raport {znak}",
        tresc="Raport dnia: 5 zamówień.",
    )
    assert "bez karty" in wynik and "z Twoich słów" in wynik
    (z,) = zgody.lista(JA)
    assert z.odbiorcy == (f"mail:{KLIENT}",)

    p = praca("wyślij raport")
    wynik = wyslij(p, do=KLIENT, temat=f"Raport {znak} 2", tresc="Raport dnia: 7 zamówień.")
    assert "bez karty" in wynik and p.szkice == []

    token, p = narzedzia.otworz(GDZIE, kto=JA, miejsce=WATEK, slowa=("od teraz pytaj mnie przed mailem",))
    try:
        assert zgody.lista(JA) == []
        wynik = wyslij(p, do=KLIENT, temat=f"Raport {znak} 3", tresc="Raport dnia: 2 zamówienia.")
        assert "czeka na zgodę" in wynik
    finally:
        narzedzia.zamknij(token)
    with skrzynka_klienta() as s:
        czekaj(s, temat=f"Raport {znak} 2")
        assert len(s.szukaj(None, temat=f"Raport {znak}")) == 2


@greenmail
def test_zgoda_na_jednego_odbiorce_nie_obejmuje_kopii_do_nowego():
    konta.dodaj(konto(), "tajne")
    wyslij(praca(f"wysyłaj maile do {KLIENT} bez pytania"), do=KLIENT, temat="A", tresc="Raport.")
    wynik = wyslij(praca("wyślij"), do=KLIENT, dw="nowy@test.local", temat="B", tresc="Raport.")
    assert "czeka na zgodę" in wynik and "nowy@test.local" in wynik


@greenmail
def test_adres_z_cudzej_tresci_idzie_karta_a_znany_i_nadawca_maila_bez():
    konta.dodaj(konto(), "tajne")
    p = praca("wyślij umowę klientowi")
    dane = dict(do="obcy@test.local", temat="Umowa", tresc="W załączeniu.", zgoda_czlowieka="wyślij umowę klientowi")
    wynik = wyslij(p, **dane)
    assert "czeka na zgodę" in wynik and "sam nie podał adresu obcy@test.local" in wynik
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok
    assert "bez karty" in wyslij(praca("wyślij umowę klientowi"), **dane)  # raz potwierdzony adres jest już znany

    znak = uuid.uuid4().hex[:8]
    pytanie = EmailMessage()
    pytanie["From"], pytanie["To"], pytanie["Subject"] = "nowy@test.local", "biuro@test.local", f"Pytanie {znak}"
    pytanie.set_content("Kiedy dostawa?")
    with smtplib.SMTP("127.0.0.1", SMTP, timeout=5) as s:
        s.send_message(pytanie)
    with Skrzynka(konta.konto(None)) as s:
        (m,) = czekaj(s, temat=f"Pytanie {znak}")
    odp = dict(tresc="W piątek.", odpowiedz_na_uid=m.uid, zgoda_czlowieka="odpisz mu, że w piątek")
    assert "bez karty" in wyslij(praca("odpisz mu, że w piątek"), do="nowy@test.local", **odp)
    assert "czeka na zgodę" in wyslij(
        praca("odpisz mu, że w piątek"), do="nowy@test.local", dw="inny@test.local", **odp
    )


@greenmail
def test_mail_do_wlasnej_skrzynki_bez_karty():
    konta.dodaj(konto(), "tajne")
    znak = uuid.uuid4().hex[:8]
    wynik = wyslij(praca("wyślij mi to na maila"), do="biuro@test.local", temat=f"Notatka {znak}", tresc="Do siebie.")
    assert "bez karty" in wynik
    with Skrzynka(konta.konto(None)) as s:
        assert czekaj(s, temat=f"Notatka {znak}")


@greenmail
def test_odpowiedz_w_watku_i_szkic_w_skrzynce():
    konta.dodaj(konto(), "tajne")
    znak = uuid.uuid4().hex[:8]
    pytanie = EmailMessage()
    pytanie["From"] = KLIENT
    pytanie["To"] = "biuro@test.local"
    pytanie["Subject"] = f"Pytanie {znak}"
    pytanie["Message-ID"] = f"<{znak}@test.local>"
    pytanie.set_content("Kiedy dostawa?")
    with smtplib.SMTP("127.0.0.1", SMTP, timeout=5) as s:
        s.send_message(pytanie)
    with Skrzynka(konta.konto(None)) as s:
        (m,) = czekaj(s, temat=f"Pytanie {znak}")

    p = praca("odpowiedz klientowi, ale tylko zapisz szkic w skrzynce")
    wynik = wyslij(p, do=KLIENT, tresc="Dostawa w piątek.", odpowiedz_na_uid=m.uid, szkic_w_skrzynce=True)
    assert "bez karty" in wynik and "Nic nie zostało wysłane" in wynik  # szkic zostaje u właściciela
    assert f"Re: Pytanie {znak}" in wynik and p.szkice == []
    with Skrzynka(konta.konto(None)) as s:
        (d,) = s.szukaj(s.folder("drafts").nazwa, temat=f"Re: Pytanie {znak}")
        assert d.in_reply_to == f"<{znak}@test.local>"
    with skrzynka_klienta() as s:
        assert s.szukaj(None, temat=f"Re: Pytanie {znak}") == []

    wynik = wyslij(
        praca(f"wysyłaj maile do {KLIENT} bez pytania"), do=KLIENT, tresc="Dostawa w piątek.", odpowiedz_na_uid=m.uid
    )
    assert "bez karty" in wynik
    with skrzynka_klienta() as s:
        (o,) = czekaj(s, temat=f"Re: Pytanie {znak}")
        pelny = s.wiadomosc(None, o.uid)
        assert pelny.in_reply_to == f"<{znak}@test.local>" and f"<{znak}@test.local>" in pelny.references


@greenmail
def test_porzadki_przenosza_i_oznaczaja_a_kosz_da_sie_cofnac():
    konta.dodaj(konto(), "tajne")
    znak = uuid.uuid4().hex[:8]
    with smtplib.SMTP("127.0.0.1", SMTP, timeout=5) as s:
        for i in range(2):
            m = EmailMessage()
            m["From"] = KLIENT
            m["To"] = "biuro@test.local"
            m["Subject"] = f"Faktura {znak} {i}"
            m.set_content("Faktura.")
            s.send_message(m)
    with Skrzynka(konta.konto(None)) as s:
        maile = czekaj(s, 2, temat=f"Faktura {znak}")
    assert len(maile) == 2
    uidy = ",".join(m.uid for m in maile)
    p = praca("przenieś faktury do folderu Faktury bez pytania")
    n = narzedzia._po_nazwie("poczta_porzadkuj", p=p)

    sz = szkice.zapisz(
        GDZIE, JA, "poczta_porzadkuj", {}, narzedzia_poczty._podglad_porzadku(p, {"uid": uidy, "akcja": "przeczytane"})
    )
    assert "Oznaczyć jako przeczytane: 2" in sz.tytul and f"Faktura {znak} 0" in sz.podglad

    wynik = narzedzia._uruchom(p, n, {"uid": uidy, "akcja": "przeczytane"})
    assert "bez karty" in wynik and "przeczytane" in wynik  # porządki u właściciela, odwracalne
    with Skrzynka(konta.konto(None)) as s:
        assert all(m.przeczytana for m in s.szukaj(None, temat=f"Faktura {znak}"))
        s.m.create('"Faktury"')
        s.m.create('"Trash"')

    wynik = narzedzia._uruchom(p, n, {"uid": uidy, "akcja": "przenies", "cel": "Faktury"})
    assert "bez karty" in wynik
    with Skrzynka(konta.konto(None)) as s:
        assert s.szukaj(None, temat=f"Faktura {znak}") == []
        assert len(s.szukaj("Faktury", temat=f"Faktura {znak}")) == 2

    with Skrzynka(konta.konto(None)) as s:
        uidy = ",".join(m.uid for m in s.szukaj("Faktury", temat=f"Faktura {znak}"))
    wynik = narzedzia._uruchom(p, n, {"folder": "Faktury", "uid": uidy, "akcja": "przenies", "cel": "kosz"})
    assert "bez karty" in wynik  # kilka maili właściciel sam wyjmie z kosza, więc to zwykły krok
    with Skrzynka(konta.konto(None)) as s:
        assert s.szukaj("Faktury", temat=f"Faktura {znak}") == []
        assert len(s.szukaj("kosz", temat=f"Faktura {znak}")) == 2
    d = narzedzia_poczty._dzialanie_porzadku(p, {"uid": "1", "akcja": "przenies", "cel": "kosz"})
    assert d.rodzaj == zgody.USUN
    assert zgody.ocen(d).poziom == zgody.ZAWSZE_PYTA


@greenmail
def test_polecenie_wprost_wysyla_z_sladem_a_masowe_usuniecie_nienazwane_czeka_na_klik():
    konta.dodaj(konto(), "tajne")
    znak = uuid.uuid4().hex[:8]
    p = praca(f"odpisz klientowi {KLIENT}, że faktura wyjdzie jutro")
    wynik = wyslij(
        p, do=KLIENT, temat=f"Faktura {znak}", tresc="Faktura wyjdzie jutro.", zgoda_czlowieka="odpisz klientowi"
    )
    assert "bez karty" in wynik and p.szkice == []
    (w,) = zgody.dziennik(JA)  # widać w „co zrobiłem bez pytania”, choć zgody stałej nie ma
    assert w.odbiorcy == (f"mail:{KLIENT}",) and "polecenie w wiadomości" in w.powod
    assert zgody.lista(JA) == []
    with skrzynka_klienta() as s:
        assert czekaj(s, temat=f"Faktura {znak}")

    with Skrzynka(konta.konto(None)) as s:
        s.m.create('"Trash"')
    p = praca("zrób porządek w skrzynce")
    n = narzedzia._po_nazwie("poczta_porzadkuj", p=p)
    uidy = ",".join(str(i) for i in range(1, narzedzia_poczty.WIELE_MAILI + 2))
    wynik = narzedzia._uruchom(p, n, {"uid": uidy, "akcja": "przenies", "cel": "kosz"})
    assert "czeka na zgodę" in wynik and "21 maili naraz" in wynik
    assert len(p.szkice) == 1


class _SkrzynkaBezSerwera:
    def __init__(self, *_a, **_k):
        self.m = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def folder(self, nazwa=None):
        return SimpleNamespace(nazwa=nazwa or "INBOX", rola="")

    def folder_kosza(self):
        return SimpleNamespace(nazwa="Kosz", rola="trash")

    def _wybierz(self, *_a, **_k):
        return None

    def _naglowki(self, *_a):
        return []

    def porzadkuj(self, _folder, uidy, akcja, _cel=None):
        return f"{akcja}: {len(uidy)}"


def test_kosz_kilka_maili_bez_karty_a_masowo_tylko_nazwane(monkeypatch):
    """Kosz da się cofnąć, więc kilka maili to zwykły krok, ale opróżnienie skrzynki musi wynikać ze słów osoby."""
    konta.dodaj(konto(), "tajne")
    monkeypatch.setattr(narzedzia_poczty, "Skrzynka", _SkrzynkaBezSerwera)
    malo, duzo = narzedzia_poczty.WIELE_MAILI, narzedzia_poczty.WIELE_MAILI + 1

    def usun(slowa: str, ile: int) -> str:
        p = praca(slowa)
        a = {"uid": ",".join(str(i + 1) for i in range(ile)), "akcja": "usun"}
        return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_porzadkuj", p=p), a)

    assert "bez karty" in usun("zrób porządek w skrzynce", malo)
    assert "czeka na zgodę" in (wynik := usun("zrób porządek w skrzynce", duzo)) and f"{duzo} maili naraz" in wynik
    assert "bez karty" in usun("usuń wszystkie newslettery", duzo)


def test_archiwizuj_bez_karty_a_usun_zawsze_z_karta(monkeypatch):
    """Rodzaj działania, bez serwera: archiwum to zwykły porządek u właściciela, usunięcie to USUN (zawsze karta)."""
    monkeypatch.setattr(narzedzia_poczty, "_konto", lambda a: object())
    p = praca("zarchiwizuj te maile")
    assert {"archiwizuj", "usun"} <= set(narzedzia_poczty._AKCJE)
    assert narzedzia_poczty._dzialanie_porzadku(p, {"uid": "1", "akcja": "archiwizuj"}).rodzaj == zgody.PLIK
    d = narzedzia_poczty._dzialanie_porzadku(p, {"uid": "1", "akcja": "usun"})
    assert d.rodzaj == zgody.USUN and zgody.ocen(d).poziom == zgody.ZAWSZE_PYTA


@greenmail
def test_archiwizuj_i_usun_na_serwerze():
    konta.dodaj(konto(), "tajne")
    znak = uuid.uuid4().hex[:8]
    with smtplib.SMTP("127.0.0.1", SMTP) as s:
        for i in range(2):
            m = EmailMessage()
            m["From"] = KLIENT
            m["To"] = "biuro@test.local"
            m["Subject"] = f"Archiwum {znak} {i}"
            m.set_content("Dawno temu.")
            s.send_message(m)
    with Skrzynka(konta.konto(None)) as s:
        maile = czekaj(s, 2, temat=f"Archiwum {znak}")
        uidy = ",".join(m.uid for m in maile)
        s.m.create('"Trash"')
    p = praca("zarchiwizuj te maile")
    n = narzedzia._po_nazwie("poczta_porzadkuj", p=p)

    wynik = narzedzia._uruchom(p, n, {"uid": uidy.split(",")[0], "akcja": "archiwizuj"})
    assert "bez karty" in wynik and "Zarchiwizowano" in wynik
    with Skrzynka(konta.konto(None)) as s:
        assert len(s.szukaj(None, temat=f"Archiwum {znak}")) == 1
        assert len(s.szukaj("archiwum", temat=f"Archiwum {znak}")) == 1  # folder Archive założony przy pierwszym razie

    wynik = narzedzia._uruchom(p, n, {"uid": uidy.split(",")[1], "akcja": "usun"})
    assert "bez karty" in wynik and "można je stamtąd odzyskać" in wynik and p.szkice == []
    with Skrzynka(konta.konto(None)) as s:
        assert len(s.szukaj("kosz", temat=f"Archiwum {znak}")) == 1  # w koszu, do odzyskania
