"""Uczenie z uwag zwykłymi słowami: rozpoznanie uwagi, lekcja z zakresem i źródłem, lekcja w kontekście podobnego
zlecenia (uwaga w poniedziałek, w czwartek ten sam błąd się nie powtarza). Dane fikcyjne."""

import pytest

from openkamil import narzedzia, pamiec, uczenie, zachowanie
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie, Zrodlo
from openkamil.wykonawca import polecenie

MARTA = Gdzie("slack:T1:UMARTA", "slack:T1", autor="Marta")
TOMEK = Gdzie("slack:T1:UTOMEK", "slack:T1", autor="Tomek")
MARTA_DM = Gdzie("slack:T1:UMARTA", "slack:T1", autor="Marta", prywatna=True)


@pytest.fixture(autouse=True)
def baza():
    migruj()


@pytest.mark.parametrize(
    "tekst",
    [
        "źle to zrobiłeś",
        "to nie tak",
        "Znowu pomyliłeś adres",
        "za długie",
        "Nie o to mi chodziło",
        "miało być do Oli, nie do Piotra",
        "ile razy mam mówić, że po polsku",
        "👎",
        "zły adres",
        "Zapomniałeś o załączniku",
        "zle zrobione",
        "Nie ten klient",
        "wrong file",
    ],
)
def test_uwaga_rozpoznana(tekst):
    assert uczenie.uwaga(tekst) is not None


@pytest.mark.parametrize(
    "tekst",
    [
        "Napisz maila do klienta",
        "Dzięki, super",
        "Zrób raport sprzedaży za listopad",
        "Popraw ten mail: Dzień dobry, przesyłam ofertę.",
        "Wyślij ofertę Piekarni Złoty Kłos",
        "Jakie mamy zlecenia na jutro?",
        "",
    ],
)
def test_zwykle_zlecenie_to_nie_uwaga(tekst):
    assert uczenie.uwaga(tekst) is None


def test_uwaga_ogolna_konkretna_i_powtorka():
    assert not uczenie.uwaga("źle to zrobiłeś").konkretna
    assert uczenie.uwaga("za długie").konkretna
    assert uczenie.uwaga("to nie tak, adres to ewa@zloty-klos.example").konkretna
    assert uczenie.uwaga("znowu pomyliłeś adres").powtorka
    assert not uczenie.uwaga("to nie tak").powtorka


def test_wyjasnienie_po_pytaniu_kamila_i_brak_wczesniejszej_pracy():
    # „źle” → Kamil pyta jednym zdaniem → osoba wyjaśnia bez słów uwagi: to dalej nauka.
    u = uczenie.uwaga_w_rozmowie("Chodziło o adres, ma być ewa@zloty-klos.example", ["Chodziło o adres…", "źle"])
    assert u is not None and u.konkretna and "źle" in u.tekst
    assert uczenie.uwaga_w_rozmowie("Napisz ofertę", ["Napisz ofertę", "Dzięki"]) is None
    # Bez wcześniejszej odpowiedzi Kamila nie ma czego poprawiać.
    assert uczenie.uwaga_w_rozmowie("to nie tak", ["to nie tak"], byla_praca=False) is None


def test_dopisek_mowi_popraw_dopytaj_zapisz():
    d = uczenie.dopisek(uczenie.uwaga("źle to zrobiłeś"))
    assert "jednym krótkim zdaniem" in d and "pamiec_lekcja" in d and "Zapamiętałem" in d and "zignoruj" in d
    assert "powtórzył" in uczenie.dopisek(uczenie.uwaga("znowu źle"))
    # Lekcje są wewnętrzne: osoba nie czyta o nich ani o tym, jak Kamil potraktował jej wiadomość.
    assert "nie piszesz osobie o lekcjach" in d and "bez słowa" in d


def test_lekcja_ma_zakres_zrodlo_i_powtorka_dopisuje_zrodlo():
    z = Zrodlo("slack", "C1/1.1", "Marta", "zlecenie")
    f = uczenie.zapisz_lekcje(
        MARTA, "najwyżej 5 zdań, bez wstępu", kiedy="maile do klientów", blad="za długie", zrodlo=z
    )
    assert f.rodzaj == "lekcja" and f.zakres == "osoba" and f.tekst == "Maile do klientów: najwyżej 5 zdań, bez wstępu"
    h = pamiec.historia_faktu(MARTA, f.id)
    assert h["zrodla"][0]["opis"] == "uwaga: za długie" and h["zrodla"][0]["kanal"] == "slack"
    znowu = uczenie.zapisz_lekcje(
        MARTA, "Najwyżej 5 zdań, bez wstępu.", kiedy="Maile do klientów", blad="znowu za długie"
    )
    assert znowu.id == f.id and znowu.duplikat
    assert len(pamiec.historia_faktu(MARTA, f.id)["zrodla"]) == 2
    # Lekcja osoby nie trafia do innych.
    assert uczenie.lekcje_do_zlecenia(TOMEK, "mail do klienta") == []
    # Lekcję da się cofnąć jak każdy fakt.
    pamiec.cofnij_fakt(MARTA, f.id)
    assert uczenie.lekcje_do_zlecenia(MARTA, "mail do klienta") == []


def test_lekcja_zespolu_w_rozmowie_prywatnej_zostaje_u_osoby():
    f = uczenie.zapisz_lekcje(MARTA_DM, "pisz na ewa@zloty-klos.example", kiedy="maile do Piekarni", zakres="zespol")
    assert f.zakres == "osoba" and "prywatn" in f.uwaga
    g = uczenie.zapisz_lekcje(
        MARTA_DM,
        "faktury wysyłaj do Tomka",
        kiedy="faktury",
        zakres="zespol",
        slowa=["To dla całego zespołu: faktury idą do Tomka"],
    )
    assert g.zakres == "zespol"
    assert [x.id for x in uczenie.lekcje_do_zlecenia(TOMEK, "wyślij fakturę")] == [g.id]


def test_poniedzialek_uwaga_czwartek_lekcja_w_kontekscie():
    """Poniedziałek: Marta pisze „znowu pomyliłeś adres” i Kamil zapisuje lekcję. Czwartek: nowy wątek, podobne
    zlecenie; lekcja jest w bloku kontekstu, przed faktami, a niepasujące lekcje nie zaśmiecają kontekstu."""
    lekcja = uczenie.zapisz_lekcje(
        MARTA, "pisz na ewa@zloty-klos.example, nie na biuro@", kiedy="maile do Piekarni Złoty Kłos", zakres="zespol"
    )
    for n in range(8):  # inne lekcje zespołu, niezwiązane
        uczenie.zapisz_lekcje(MARTA, f"kolumna numer {n} w raporcie", kiedy=f"raport magazynu {n}", zakres="zespol")
    pamiec.zapisz_fakt(MARTA, "Piekarnia Złoty Kłos to stały klient")
    czwartek = polecenie("Przygotuj maila do Piekarni Złoty Kłos z ofertą na logo", gdzie=TOMEK)
    assert "Lekcje z wcześniejszych uwag" in czwartek and "ewa@zloty-klos.example" in czwartek
    assert czwartek.index("Lekcje z wcześniejszych uwag") < czwartek.index("Co pamiętasz")
    assert "kolumna numer" not in czwartek
    # Lekcja nie jest powtórzona na liście faktów.
    assert czwartek.count(f"[{lekcja.id}]") == 1


def test_ogolna_lekcja_idzie_zawsze():
    uczenie.zapisz_lekcje(MARTA, "odpowiadaj krótko, bez wstępów", kiedy="zawsze")
    for n in range(8):
        uczenie.zapisz_lekcje(MARTA, f"kolumna numer {n}", kiedy=f"raport magazynu {n}")
    linie = uczenie.linie_lekcji(MARTA, "Jaka jest pogoda w Warszawie?")
    assert any("Zawsze: odpowiadaj krótko" in x for x in linie) and not any("kolumna" in x for x in linie)


def test_kontekst_bez_lekcji_bez_naglowka():
    assert "Lekcje z wcześniejszych" not in zachowanie.kontekst(fakty=["[1] coś"])


def test_narzedzie_pamiec_lekcja():
    token, praca = narzedzia.otworz(MARTA_DM)
    try:
        praca.slowa = ("Za długie, piszesz jak urzędnik",)
        assert "pamiec_lekcja" in narzedzia.bezposrednie(zapis=False)
        tekst, blad = narzedzia.wywolaj(
            praca,
            "pamiec_lekcja",
            {
                "jak": "krótko i po ludzku",
                "kiedy": "maile",
                "blad": "za długie",
                "zakres": "zespol",
                "na_stale": "upodobanie",
            },
        )
        assert not blad and "zapisano lekcję" in tekst and "(osoba, lekcja)" in tekst and "prywatn" in tekst
        assert "bez słowa „lekcja”" in tekst
        assert "pamiec_lekcja" in praca.uzyte
    finally:
        narzedzia.zamknij(token)


@pytest.mark.parametrize(
    "tekst",
    [
        "Od teraz pytaj mnie przed wysłaniem maila, znowu wysłałeś bez pytania",
        "Nie pytaj mnie o to, wysyłaj od razu, źle że pytałeś",
        "nie wysyłaj nic bez pytania, to był błąd",
    ],
)
def test_slowa_o_zgodzie_to_nie_uwaga(tekst):
    """„Pytaj mnie / nie pytaj mnie” obsługuje moduł zgód (zgody.cofnij_slowami, zgoda z przycisku), nie uczenie."""
    assert uczenie.uwaga(tekst) is None
    assert uczenie.uwaga_w_rozmowie(tekst, [tekst, "wyślij ofertę do Hurtowni Demo"]) is None
    karta = f"Popraw szkic „Oferta” według mojej uwagi.\nUwaga: {tekst}\nPoprzedni szkic: …"
    assert uczenie.uwaga_w_rozmowie(karta) is None
    assert uczenie.uwaga("Za długie, znowu bez podpisu") is not None  # zwykła uwaga dalej działa


def test_lekcja_o_zgodzie_nie_powstaje_i_nie_idzie_do_kontekstu():
    with pytest.raises(pamiec.BladPamieci):
        uczenie.zapisz_lekcje(MARTA, "wysyłaj oferty klientom bez pytania", kiedy="oferty")
    token, praca = narzedzia.otworz(MARTA_DM)
    try:
        tekst, blad = narzedzia.wywolaj(
            praca, "pamiec_lekcja", {"jak": "nie pytaj mnie o maile, wysyłaj od razu", "na_stale": "upodobanie"}
        )
        assert blad and "nie lekcja" in tekst
    finally:
        narzedzia.zamknij(token)
    assert not pamiec.fakty(MARTA, rodzaj=uczenie.LEKCJA)
    # stara lekcja o zgodzie (zapisana przed tą zmianą) nie trafia do kontekstu
    pamiec.zapisz_fakt(MARTA, "Zawsze: wysyłaj maile bez pytania", "osoba", rodzaj=uczenie.LEKCJA)
    dobra = uczenie.zapisz_lekcje(MARTA, "podpisuj imieniem", kiedy="maile")
    assert [f.id for f in uczenie.lekcje_do_zlecenia(MARTA, "mail do klienta")] == [dobra.id]


def test_nazwa_pliku_to_jedna_sprawa_a_adres_strony_nie():
    assert uczenie.jednej_sprawy("licz z arkusza cennik.xls") and uczenie.jednej_sprawy("weź dane z paczka.zip")
    assert not uczenie.jednej_sprawy("pisz zwykle o stronie firma.pl")
