"""Szukanie w pamięci firmy: odmiana, słowa bliskoznaczne, literówki, encje, rodzaj pytania i wybór faktów do
kontekstu przy dużej pamięci. Zestaw pytań na fikcyjnych danych Studia Przykład; mierzymy trafienie w pierwszej trójce."""

from datetime import UTC, datetime

import pytest

from openkamil import pamiec, pamiec_encje, pamiec_szukanie, zachowanie
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.wykonawca import polecenie

G = Gdzie("slack:T1:UMARTA", "slack:T1", autor="Marta")

FAKTY = {
    "platnosc": "Piekarnia Złoty Kłos płaci przelewem w 14 dni od wystawienia faktury",
    "ewa_mail": "Pani Ewa z Piekarni Złoty Kłos: ewa@zloty-klos.example",
    "fiolek": "Kwiaciarnia Fiołek: właściciel pan Adam Fiołek, klient od 2025 roku",
    "fiolek_tel": "Telefon do pana Adama z Kwiaciarni Fiołek: 600 100 200",
    "ksiegowa": "Faktury kosztowe wysyłamy do księgowej Oli do 5. dnia miesiąca",
    "stawka": "Stawka za godzinę projektowania to 180 zł netto",
    "urlop": "Tomek ma urlop od 23 grudnia do 2 stycznia",
    "nip": "NIP Studia Przykład: 000-000-00-00",
    "konto": "Numer konta firmowego jest w Banku Przykładowym, końcówka 4321",
    "spotkania": "Spotkania zespołu są w poniedziałki o 9:00 na Teams",
    "kurier": "Paczki wysyłamy kurierem Przykład Ekspres, odbiór o 15:00",
    "reklamacje": "Skargi klientów zbiera Marta i odpowiada w ciągu 2 dni",
    "logo": "Logo dla Piekarni Złoty Kłos projektuje Tomek",
    "strona": "Strona internetowa Fiołka stoi na serwerze Przykład Hosting",
    "umowa": "Umowa z Hurtownią Demo kończy się 31 marca 2027",
    "drukarnia": "Ulotki drukujemy w Drukarni Ołówek, zamówienia mailem",
    "kawa": "W biurze pijemy kawę z ekspresu w kuchni",
    "oferta": "Wycena dla Hurtowni Demo: 12 000 zł za identyfikację wizualną",
    "raport": "Co piątek Marta robi zestawienie godzin dla klientów",
    "siedziba": "Siedziba Studia Przykład: ul. Przykładowa 1, Warszawa",
}

PYTANIA = [
    ("w ile dni płaci piekarnia?", "platnosc"),
    ("termin zapłaty Złoty Kłos", "platnosc"),  # bliskoznaczne: zapłata ~ płatność
    ("jaki mail ma pani Ewa?", "ewa_mail"),  # rodzaj pytania: mail
    ("numer do Fiołka", "fiolek_tel"),
    ("kto jest właścicielem kwiaciarni", "fiolek"),
    ("komu wysyłamy rachunki kosztowe?", "ksiegowa"),  # rachunek ~ faktura
    ("ile kosztuje godzina pracy grafika", "stawka"),  # koszt ~ stawka
    ("kiedy Tomek ma wolne", "urlop"),  # wolne ~ urlop
    ("nasz nip", "nip"),
    ("iban firmy", "konto"),  # iban ~ konto
    ("o której zebranie zespołu?", "spotkania"),  # zebranie ~ spotkanie
    ("jak wysłać przesyłkę", "kurier"),  # przesyłka ~ kurier
    ("kto odpowiada na reklamacje", "reklamacje"),  # reklamacja ~ skarga
    ("fatkury do księgowej", "ksiegowa"),  # literówka
    ("piekarnai złoty kłos płatnosc", "platnosc"),  # literówki i bez ogonków
    ("do kiedy obowiązuje kontrakt z hurtownią", "umowa"),  # kontrakt ~ umowa
    ("witryna Fiołka hosting", "strona"),  # witryna ~ strona
    ("adres biura", "siedziba"),
    ("kosztorys dla Hurtowni Demo", "oferta"),  # kosztorys ~ wycena
    ("podsumowanie godzin w piątek", "raport"),  # podsumowanie ~ zestawienie
]


@pytest.fixture
def pamiec_firmy():
    migruj()
    ids = {k: pamiec.zapisz_fakt(G, t).id for k, t in FAKTY.items()}
    return ids


def test_zestaw_pytan_trafia_w_pierwszej_trojce(pamiec_firmy):
    chybione = []
    for pytanie, klucz in PYTANIA:
        wynik = [f.id for f in pamiec.szukaj_faktow(G, pytanie, limit=3)]
        if pamiec_firmy[klucz] not in wynik:
            chybione.append(pytanie)
    assert chybione == [], f"chybione {len(chybione)}/{len(PYTANIA)}: {chybione}"


def test_pierwsze_miejsce_w_wiekszosci(pamiec_firmy):
    pierwsze = sum(
        1
        for pytanie, klucz in PYTANIA
        if (w := pamiec.szukaj_faktow(G, pytanie, limit=1)) and w[0].id == pamiec_firmy[klucz]
    )
    assert pierwsze >= len(PYTANIA) * 0.85


def test_nie_znajduje_przypadkowych(pamiec_firmy):
    assert pamiec.szukaj_faktow(G, "rakieta kosmiczna na Marsa") == []
    # Rzadkie słowo waży więcej niż częste: „Hurtownia” jest w dwóch faktach, „kończy” w jednym.
    assert pamiec.szukaj_faktow(G, "kiedy kończy się współpraca z Hurtownią", limit=1)[0].id == pamiec_firmy["umowa"]


def test_encja_z_aliasem(pamiec_firmy):
    pamiec_encje.zapisz_encje(G, "klient", "Piekarnia Złoty Kłos", aliasy=["Kłosowa piekarnia"], zakres="zespol")
    f = pamiec.zapisz_fakt(G, "Klient prosi o faktury w PDF", encje=["Piekarnia Złoty Kłos"])
    assert f.id in [x.id for x in pamiec.szukaj_faktow(G, "co z Kłosową piekarnią?", limit=5)]


def _podwyzka():
    """Nowy fakt na ten sam temat zastępuje stary (stary zostaje w historii jako zastąpiony)."""
    pamiec.zmien_fakt(G, pamiec.szukaj_faktow(G, "stawka za godzinę", limit=1)[0].id, "")  # bez tematu: zapominamy
    stary = pamiec.zapisz_fakt(G, "Stawka za godzinę projektowania to 190 zł netto", temat="stawka godzinowa")
    nowy = pamiec.zapisz_fakt(G, "Stawka za godzinę projektowania to 200 zł netto", temat="stawka godzinowa")
    assert stary.id in nowy.zastapil


def test_stare_wersje_tylko_na_zyczenie(pamiec_firmy):
    _podwyzka()
    teraz = pamiec.szukaj_faktow(G, "stawka za godzinę")
    assert all(f.stan == pamiec.AKTUALNY for f in teraz) and "200 zł" in teraz[0].tekst
    z_historia = pamiec.szukaj_faktow(G, "stawka za godzinę", historia=True)
    stare = [f for f in z_historia if f.stan == pamiec.ZASTAPIONY]
    assert stare and "190 zł" in stare[0].tekst
    assert z_historia.index(stare[0]) > 0  # aktualna wersja przed starą


def test_kontekst_przy_duzej_pamieci_ma_fakt_do_zlecenia(pamiec_firmy):
    # 120 nowszych faktów o czym innym: blok kontekstu ma budżet, a fakt o płatności Piekarni musi i tak wejść.
    for n in range(120):
        pamiec.zapisz_fakt(G, f"Projekt wewnętrzny numer {n}: notatka z przeglądu tablicy zadań i porządków")
    blok = polecenie("Napisz przypomnienie o płatności do Piekarni Złoty Kłos", gdzie=G)
    assert "14 dni od wystawienia faktury" in blok and "ewa@zloty-klos.example" in blok
    assert "najpierw pasujące do zlecenia" in blok
    # Bez zlecenia (puste słowa) kolejność zostaje: najnowsze.
    fakty = pamiec.fakty(G)
    assert pamiec_szukanie.do_kontekstu(fakty, G, "") == fakty


def test_rodzaj_pytania_kiedy_woli_ustalenie_z_terminem():
    migruj()
    pamiec.zapisz_fakt(G, "Logo dla Hurtowni Demo robi Tomek")
    u = pamiec.zapisz_fakt(
        G,
        "Tomek wyśle Hurtowni Demo logo",
        rodzaj="ustalenie",
        kto_obiecal="Tomek",
        termin=datetime(2027, 1, 20, tzinfo=UTC),
    )
    assert pamiec.szukaj_faktow(G, "kiedy Tomek wyśle logo Hurtowni?", limit=1)[0].id == u.id


def test_narzedzie_szukaj_z_historia(pamiec_firmy):
    from openkamil import narzedzia

    _podwyzka()
    token, praca = narzedzia.otworz(G)
    try:
        tekst, blad = narzedzia.wywolaj(praca, "pamiec_szukaj", {"zapytanie": "stawka godzinowa", "historia": True})
        assert not blad and "200 zł" in tekst and "190 zł" in tekst and "(stara wersja)" in tekst
    finally:
        narzedzia.zamknij(token)


def test_naglowek_kontekstu():
    assert "najpierw pasujące" in zachowanie.kontekst(fakty=["[1] x"])
