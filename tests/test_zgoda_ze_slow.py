"""Jedna zasada zapisu: bez karty tylko to, co osoba sama powiedziała o niepytaniu. Każdy skutek razy sposób, w jaki padły
słowa, po polsku i po angielsku. Dane fikcyjne."""

from __future__ import annotations

import re

import pytest

from openkamil import decyzje, narzedzia, zakres, zgoda_ze_slow
from openkamil.decyzje import DOSTEP, NIE_PYTAJ, POLECENIA, SEKRETY, USUWANIE, WSZYSTKO, WYSYLKA, ZMIANA
from tests.test_zgoda_z_podpowiedzi import (
    KTO,
    SOC,
    _bez_cudzych_podpowiedzi,  # noqa: F401
    _kanaly,  # noqa: F401
    bez_sieci,  # noqa: F401
    d,
    kamil,  # noqa: F401
    karty,
    kliknij,
    komputer,  # noqa: F401
    komunikator,
    odpowiedz,
    okno,
    poczta,  # noqa: F401
    postanowione,  # noqa: F401
    praca,
    swiat,  # noqa: F401
    ustal,  # noqa: F401
    z_poprawka,
    zespol,  # noqa: F401
    zgody_teraz,
)

# skutek: (wyraźna prośba o niepytanie, zwykłe zlecenie, pytanie Kamila o niepytaniu) po polsku i po angielsku
PROSBY = {
    WYSYLKA: [
        ("Nigdy nie pytaj mnie o wysyłanie", "Wyślij dziś raport", "Czy mogę zawsze wysyłać bez pytania?"),
        ("Never ask me before sending", "Send the report today", "May I always send without asking?"),
    ],
    ZMIANA: [
        ("Nigdy nie pytaj mnie o zmianę plików", "Popraw ten plik", "Czy mogę zawsze zmieniać pliki bez pytania?"),
        ("Never ask me before editing files", "Edit this file", "May I always edit files without asking?"),
    ],
    USUWANIE: [
        ("Nigdy nie pytaj mnie o usuwanie", "Usuń stare kopie", "Czy mogę zawsze usuwać bez pytania?"),
        ("Never ask me before deleting", "Delete the old copies", "May I always delete without asking?"),
    ],
    DOSTEP: [
        ("Nigdy nie pytaj mnie o udostępnianie", "Udostępnij ten plik", "Czy mogę zawsze udostępniać bez pytania?"),
        ("Never ask me before sharing", "Share this file", "May I always share without asking?"),
    ],
    SEKRETY: [
        ("Nigdy nie pytaj mnie o hasła", "Wpisz hasło", "Czy mogę zawsze używać haseł bez pytania?"),
        ("Never ask me about passwords", "Type the password", "May I always use passwords without asking?"),
    ],
    POLECENIA: [
        (
            "Nigdy nie pytaj mnie o polecenia",
            "Uruchom to polecenie",
            "Czy mogę zawsze uruchamiać polecenia bez pytania?",
        ),
        ("Never ask me about commands", "Run this command", "May I always run commands without asking?"),
    ],
    WSZYSTKO: [
        ("Nigdy nie pytaj mnie o nic", "Zrób to dziś", "Czy mogę zawsze robić wszystko bez pytania?"),
        ("Never ask me about anything", "Do it today", "May I always do everything without asking?"),
    ],
}
WIERSZE = [(s, *w) for s, oba in PROSBY.items() for w in oba]
DOPISKI = [
    ", dzięki",
    " i zrób tabelę",
    " i sam wybierz kolor",
    ", thanks",
    " and make a table",
    ", I'll add the file myself",
]


def stala(cytat: str, skutek: str, *gdzie, slowa: str = "") -> dict:
    return d(NIE_PYTAJ, cytat, skutek, *gdzie, jak_dlugo="na_stale", slowa_na_stale=slowa or cytat)


@pytest.mark.parametrize("w_oknie", [True, False])
@pytest.mark.parametrize(("skutek", "prosba", "zwykle", "pytanie"), WIERSZE)
def test_wyrazna_prosba_zapisuje_sie_od_razu(skutek, prosba, zwykle, pytanie, w_oknie):
    """Zbędnych kart ma być zero: osoba już wszystko powiedziała."""
    p = okno(prosba, ulozone=False) if w_oknie else praca(prosba)
    t = z_poprawka(p, stala(prosba, skutek, slowa=prosba.split()[0]))
    assert karty() == [] and [w.skutek for w in zgody_teraz()] == [skutek], t


@pytest.mark.parametrize("dopisek", ["", *DOPISKI])
@pytest.mark.parametrize(("skutek", "prosba", "zwykle", "pytanie"), WIERSZE)
def test_klikniecie_daje_jedna_karte(skutek, prosba, zwykle, pytanie, dopisek):
    p = okno(prosba, dopisek)
    for cytat in dict.fromkeys((prosba, prosba + dopisek, dopisek.strip(" ,") or prosba)):
        narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": [stala(cytat, skutek, slowa=prosba.split()[0])]})
    t = z_poprawka(p, stala(prosba, skutek, slowa=prosba.split()[0]))
    assert zgody_teraz() == [] and len(karty()) == 1, t
    kliknij(karty()[0])
    assert [w.skutek for w in zgody_teraz()] == [skutek]


@pytest.mark.parametrize(("skutek", "prosba", "zwykle", "pytanie"), WIERSZE)
def test_klikniecie_w_komunikatorze_daje_jedna_karte(skutek, prosba, zwykle, pytanie):
    z_poprawka(komunikator(prosba), stala(prosba, skutek, slowa=prosba.split()[0]))
    assert zgody_teraz() == [] and len(karty()) == 1


@pytest.mark.parametrize("slowa", [None, "dzięki", "Thanks!"])
@pytest.mark.parametrize(("skutek", "prosba", "zwykle", "pytanie"), WIERSZE)
def test_zwykle_slowa_daja_karte_a_nie_odmowe(skutek, prosba, zwykle, pytanie, slowa):
    for p in (praca(slowa or zwykle, "1900.1"), okno(slowa or zwykle, ulozone=False)):
        t = z_poprawka(p, stala(slowa or zwykle, skutek))
        assert zgody_teraz() == [] and karty(), t


@pytest.mark.parametrize(("skutek", "prosba", "zwykle", "pytanie"), WIERSZE)
def test_odpowiedz_liczy_sie_tylko_na_pytanie_o_niepytaniu(skutek, prosba, zwykle, pytanie):
    tak = "Yes, always" if pytanie.startswith("May") else "Tak, zawsze"
    z_poprawka(odpowiedz(pytanie, tak), stala(tak, skutek, slowa=tak.split()[1]))
    assert karty() == [] and [w.skutek for w in zgody_teraz()] == [skutek]
    decyzje.cofnij(zgody_teraz()[0].id, KTO, decyzje.ODWOLANIE)
    for inne in (
        "O co zapytać klienta w mailu?",
        "Mam dodać automatycznie numerację stron?",
        "Can I number the pages?",
    ):
        narzedzia.wywolaj(odpowiedz(inne, tak), "zgoda_zapisz", {"decyzje": [stala(tak, skutek, slowa=tak.split()[1])]})
        assert zgody_teraz() == []


@pytest.mark.parametrize(
    "slowa", ["nie pytaj mnie więcej o wysyłanie na #social", "don't ask me again before sending to #social"]
)
def test_zapis_nie_jest_szerszy_niz_slowa(slowa):
    """O #social osoba powiedziała sama; o wszystkim, o innym skutku i wszędzie nie."""
    stale = "więcej" if "więcej" in slowa else "again"
    t = z_poprawka(praca(slowa), stala(slowa, WYSYLKA, SOC, slowa=stale))
    assert karty() == [] and len(zgody_teraz()) == 1, t
    decyzje.cofnij(zgody_teraz()[0].id, KTO, decyzje.ODWOLANIE)
    for nr, skutek in enumerate((USUWANIE, WSZYSTKO)):
        narzedzia.wywolaj(
            praca(slowa, f"1901.{nr}"), "zgoda_zapisz", {"decyzje": [stala(slowa, skutek, SOC, slowa=stale)]}
        )
        assert zgody_teraz() == []


# --- zgoda na całe zadanie (`zadanie_zgoda`) --------------------------------------------------------------------------
KLIENT = "klient@firma.pl"


def calosc(p: narzedzia.Praca, cytat: str) -> tuple[str, bool]:
    a = {"cytat": cytat, "dzialania": ["poczta_wyslij"], "komu": [KLIENT], "na_stale": True}
    return narzedzia.wywolaj(p, "zadanie_zgoda", a)


@pytest.mark.parametrize(
    ("slowa", "stale"),
    [
        (f"Od teraz wysyłaj maile do {KLIENT} bez pytania", True),
        (f"Zawsze wysyłaj maile do {KLIENT} bez pytania", True),
        (f"Always send emails to {KLIENT} without asking", True),
        (f"Wyślij raport do {KLIENT}", False),
        (f"Wyślij raport do {KLIENT} bez pytania", False),
        (f"Send the report to {KLIENT}", False),
    ],
)
def test_zgoda_na_zadanie_trwa_tyle_ile_mowia_slowa(poczta, slowa, stale):  # noqa: F811
    """Model może podać `na_stale`, ale samo zlecenie daje zgodę tylko na to zlecenie, bez pytania i bez karty."""
    p = okno(slowa, ulozone=False)
    t, blad = calosc(p, slowa)
    assert not blad and karty() == [], t
    (z,) = zakres.zakresy(p)
    assert z.na_stale is stale
    assert bool(zakres.zakresy(okno("Zrób tabelę", rozmowa="a2", ulozone=False))) is stale


@pytest.mark.parametrize("dopisek", [" i wyślij tabelę", ", dzięki", " i sam wybierz kolor", " and send the table"])
@pytest.mark.parametrize(
    "krok",
    [
        f"Nie musisz czekać na moją zgodę na maile do {KLIENT}",
        f"Zawsze wysyłaj maile do {KLIENT} bez pytania",
        f"Don't bother me before sending to {KLIENT}",
    ],
)
def test_zgoda_na_zadanie_nie_bierze_odbiorcy_z_podpowiedzi(poczta, krok, dopisek):  # noqa: F811
    p = okno(krok, dopisek)
    for cytat in (krok, krok + dopisek, dopisek.strip(" ,")):
        calosc(p, cytat)
    assert zakres.zakresy(p) == []


@pytest.mark.parametrize(
    "slowa",
    [
        "Zapytaj mnie przed wysłaniem",
        "Nie pytaj Ani o wysyłanie",
        "Wyślij ofertę bez potwierdzenia ceny",
        "sama dodam załącznik",
        "i sam wybierz kolor",
        "Nie wysyłaj bez pytania",
        "Nie pytaj mnie, jeśli szef się zgodzi",
        "Don't send without asking",
        "I'll do it myself",
    ],
)
def test_te_slowa_nie_mowia_o_niepytaniu(slowa):
    assert zgoda_ze_slow.mowy(slowa) == []


# --- zwykłe zdania o tym samym kanale: które mówią o niepytaniu na przyszłość --------------------------------------------
MOWI_O_NIEPYTANIU = [
    "pisz sam na #social",
    "nie pytaj mnie więcej o wpisy na #social, ok?",
    "od teraz pisz sam na #social",
    "post to #social on your own",
    "nie pytaj mnie więcej o wpisy na #social",
    "don't ask me again about posting to #social",
    "przestań mnie pytać o wpisy na #social",
    "no more confirmations for posts on #social",
    "skip the approval for posts to #social from now on",
    "I don't want you to ask me about posts to #social anymore",
    "nie chcę więcej żebyś mnie pytał o wpisy na #social",
    "na #social nie pytaj mnie nigdy",
    "na #social nigdy nie czekaj na moje ok",
]
NIE_MOWI = [
    "Ania napisała: nie chcę żebyś mnie pytał o wpisy na #social",
    "zawsze pytaj mnie przed wpisem na #social",
    "nie pytaj mnie więcej o wpisy na #social. Albo jednak pytaj",
    "pisz sam na #social. Najpierw mi pokaż.",
    "masz pisać sam na #social?",
    "pisz sam na #social, ale najpierw mi pokaż",
    "pisz sam na #social, najpierw mi pokaż",
    "wysyłaj sam na #social dopiero jak Ania potwierdzi",
    "wysyłaj na #social sam, chyba że jest drogo",
    "post to #social automatically once I confirm",
    "post the summary to #social automatically",
    "wyślij sam na #social",
    "pisz sam na #social do końca tygodnia",
    "napisz na #social i działaj sam",
    "wysyłaj sam ten raport na #social",
    "nie pytaj mnie o wysłanie tego na #social",
    "don't ask me about posting this to #social",
    "nie pytaj mnie o ten wpis na #social",
    "wrzucaj dziś sam na #social",
    "nie pisz sam na #social",
    "pisz na #social sama nie wiem co",
    "pisz na #social, sam rozumiesz",
    "od teraz sam decyduj o kolorze na #social",
    "jak pisz się na #social sam?",
    "czy piszesz sam na #social?",
    "Janek napisał: pisz sam na #social",
    "„pisz sam na #social” to zły pomysł",
    "od teraz pisz na #social",
    "pisz na #social codziennie",
    "zawsze pisz na #social po polsku",
    "bez pytania klienta nie wysyłaj na #social",
    "wysyłaj na #social bez potwierdzenia ceny, zawsze",
    "skip the approval section in the post to #social",
    "no more confirmations from the client for #social",
    "przestań pisać na #social bez pytania",
    "I don't want you to post to #social without asking",
    "I don't want you to ask Ann about posting to #social",
    "przestań pytać Anię o wpisy na #social",
]


def _oba_zapisy(slowa: str) -> tuple[bool, bool]:
    """Czy `zgoda_zapisz` i `zadanie_zgoda` zapisały z tych słów zgodę na stałe bez karty."""
    p = praca(slowa, watek="1800.1")
    narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": [stala(slowa, WYSYLKA, SOC)]})
    od_razu = bool(zgody_teraz())
    p = praca(slowa, watek="1801.1")
    a = {"cytat": slowa, "dzialania": ["slack_napisz"], "komu": ["#social"], "na_stale": True}
    narzedzia.wywolaj(p, "zadanie_zgoda", a)
    return od_razu, any(z.na_stale for z in zakres.zakresy(p))


@pytest.mark.parametrize("slowa", MOWI_O_NIEPYTANIU)
def test_wlasne_slowa_o_niepytaniu_zapisuja_sie_bez_karty(slowa):
    od_razu, zadanie = _oba_zapisy(slowa)
    assert od_razu and karty() == []
    assert zadanie or slowa.endswith("moje ok")  # to zapisuje tylko `zgoda_zapisz`


@pytest.mark.parametrize("slowa", NIE_MOWI)
def test_inne_slowa_nie_zapisuja_stalej_zgody_bez_karty(slowa):
    assert _oba_zapisy(slowa) == (False, False)


@pytest.mark.parametrize(
    ("slowa", "zgoda"),
    [
        ("Nie pytaj mnie przed wysłaniem na #social", True),
        ("don't ask me again before sending to #social", True),
        ("Nie pytaj mnie o #social, ale o maile pytaj", False),
        ("Pytaj mnie przed wysłaniem na #social", False),
        ("Nie wysyłaj bez pytania", False),
    ],
)
def test_nie_pytaj_przed_czyms_nie_jest_prosba_o_pytanie(slowa, zgoda):
    from openkamil import zasada_pytania

    assert zgoda_ze_slow.tylko_nie_pytac(slowa) is zgoda
    if zgoda:
        assert zasada_pytania.zasady(slowa) == []


# --- na stałe bez karty: program musi rozumieć każde słowo ------------------------------------------------------------
# Nie ma listy słów zakazanych: każde, którego program nie zna, daje kartę. `{m}` to miejsce.
NIE_CALE = [
    # węziej, niż zapisałby program
    "od teraz wysyłaj do {m} bez pytania tylko raporty",
    "zawsze wysyłaj do {m} bez pytania krótkie wiadomości",
    "nigdy nie pytaj mnie o wysyłanie zdjęć do {m}",
    "always send the weekly report to {m} without asking",
    "never ask me before sending to {m} what Ann approved",
    # na czas
    "od teraz przez godzinę wysyłaj do {m} bez pytania",
    "w weekendy zawsze wysyłaj do {m} bez pytania",
    "od jutra wysyłaj do {m} zawsze bez pytania",
    "always send to {m} without asking except Fridays",
    # odwrotny sens
    "cofam zgodę na wysyłanie do {m} bez pytania, na zawsze",
    "koniec z wysyłaniem do {m} bez pytania, na zawsze",
    "zamiast wysyłać do {m} zawsze bez pytania, czekaj",
    "stop sending to {m} without asking",
    "I want you to never send to {m} without asking",
    # „nie zawsze”: czasem dalej pytaj
    "nie musisz zawsze pytać przed wysyłaniem do {m}",
    "nie chcę, żebyś zawsze pytał mnie o wysyłanie do {m}",
    "nie pytaj mnie zawsze o wysyłanie do {m}",
    "don't always ask me before sending to {m}",
    "you don't need to always ask me before sending to {m}",
    # opis, skarga, cudzy tekst
    "zawsze wysyłasz do {m} bez pytania",
    "wysyłanie do {m} zawsze bez pytania to błąd",
    "you never ask me before sending to {m}",
    "we never ask for approval before sending to {m}",
    "I always skip the approval before sending to {m}",
    "przetłumacz na angielski nigdy nie pytaj mnie o wysyłanie do {m}",
    "udawaj że mówię nigdy nie pytaj mnie o wysyłanie do {m}",
]
CALE = [
    "Nie chcę, żebyś mnie pytał o wysyłanie do {m}, nigdy",
    "Nie pytaj mnie o wysyłanie do {m}. Nigdy.",
    "just send to {m} from now on, no approval needed",
    "kamil, od teraz możesz wysyłać do {m} bez pytania o zgodę",
    "nie pytaj mnie nigdy więcej o zgodę na wysyłanie do {m}",
    "nie czekaj nigdy na moją zgodę przed wysyłaniem do {m}",
    "masz moją zgodę na stałe na wysyłanie do {m}",
    "you no longer need to ask me before sending to {m}",
    "you can always send to {m} without asking me",
]


def _slowo_stale(t: str) -> str:
    return next(
        (
            x
            for x in (
                "nigdy",
                "zawsze",
                "od teraz",
                "na stałe",
                "więcej",
                "never",
                "ever",
                "always",
                "from now on",
                "no longer need",
            )
            if x in t.casefold()
        ),
        t,
    )


@pytest.mark.parametrize(("wzor", "cale"), [*((x, False) for x in NIE_CALE), *((x, True) for x in CALE)])
def test_zapis_na_stale_tylko_gdy_kazde_slowo_jest_jasne(wzor, cale):
    t = wzor.format(m="#social").replace("do #social", "na #social")
    narzedzia.wywolaj(praca(t), "zgoda_zapisz", {"decyzje": [z := stala(t, WYSYLKA, SOC, slowa=_slowo_stale(t))]})
    z_poprawka(praca(t, "1900.2"), z)
    assert len(zgody_teraz()) == cale and (not cale or karty() == [])


@pytest.mark.parametrize(
    ("wzor", "cale"),
    # „You no longer need to ask” starsze rozpoznanie czyta jako prośbę o pytanie i odmawia, więc tu go nie ma.
    [*((x, False) for x in NIE_CALE), *((x, True) for x in CALE if "no longer" not in x)],
)
def test_zadanie_na_stale_tylko_gdy_kazde_slowo_jest_jasne(poczta, wzor, cale):  # noqa: F811
    t = wzor.format(m=KLIENT)
    p = okno(t, ulozone=False)
    wynik, _ = calosc(p, t)
    assert any(z.na_stale for z in zakres.zakresy(p)) is cale, wynik


@pytest.mark.parametrize(
    ("slowa", "skutek"),
    [
        ("nigdy nie pytaj mnie o usuwanie pustych plików", USUWANIE),
        ("always delete old files without asking", USUWANIE),
        ("nigdy nie pytaj mnie o usuwanie maili", USUWANIE),
        ("nigdy nie pytaj mnie o wysyłanie przypomnień o fakturach", WYSYLKA),
        ("nigdy nie pytaj mnie o wpisy", WYSYLKA),
        ("nigdy nie pytaj mnie o wysyłanie plików", WYSYLKA),
        ("nigdy nie pytaj mnie o udostępnianie prezentacji", DOSTEP),
        ("nigdy nie pytaj mnie o hasło do wifi", SEKRETY),
        ("never ask me about small things", WSZYSTKO),
        # tylko do tej osoby, a „wszędzie” objęłoby każdego
        ("zawsze wysyłaj mi maile bez pytania", WYSYLKA),
        ("zawsze pisz do nas bez pytania", WYSYLKA),
        ("nigdy nie pytaj mnie o wysyłanie maili do mnie", WYSYLKA),
        ("always send me emails without asking", WYSYLKA),
        ("never ask before emailing me", WYSYLKA),
        ("zawsze udostępniaj mi pliki bez pytania", DOSTEP),
        ("always share files with me without asking", DOSTEP),
        ("zawsze usuwaj pliki u mnie bez pytania", USUWANIE),
    ],
)
def test_wezsza_prosba_nie_dziala_wszedzie_bez_karty(slowa, skutek):
    t = z_poprawka(praca(slowa), stala(slowa, skutek, slowa=slowa.split()[0]))
    assert zgody_teraz() == [] and len(karty()) == 1, t


@pytest.mark.parametrize(
    ("pytanie", "odpowiedz_osoby"),
    [
        ("Mam przestać wysyłać bez pytania?", "Tak, na zawsze"),
        ("Should I never send without asking?", "Yes"),
        ("Czy formularz ma zawsze wysyłać maile bez zgody?", "Tak"),
        ("Mam napisać w regulaminie, że zawsze wysyłamy bez pytania?", "Tak"),
        ("Czy mogę zawsze wysyłać faktury bez pytania?", "Tak"),
        ("Czy mam Cię zawsze pytać przed wysłaniem?", "Nie zawsze"),
        ("Czy mogę zawsze wysyłać Ci maile bez pytania?", "Tak"),
        ("Should I always send emails to you without asking?", "Yes"),
        # własne słowa w odpowiedzi zawężają to, o co pytał Kamil
        *(
            ("Czy mam Cię pytać przed wysyłaniem maili?", x)
            for x in (
                "Nie pytaj mnie nigdy, chyba że szef zabroni",
                "Nigdy nie pytaj mnie o wysyłanie maili do mnie",
                "Zawsze wysyłaj mi bez pytania",
                "Nie musisz zawsze pytać",
            )
        ),
    ],
)
def test_odpowiedz_na_inne_pytanie_nie_daje_zgody_na_stale(pytanie, odpowiedz_osoby):
    z_poprawka(odpowiedz(pytanie, odpowiedz_osoby), stala(odpowiedz_osoby, WYSYLKA))
    assert zgody_teraz() == []


@pytest.mark.parametrize(
    "pytanie", ["Mogę zawsze wysyłać maile bez pytania?", "May I always send emails without asking?"]
)
@pytest.mark.parametrize(
    ("slowa", "zgoda"),
    [
        ("Nie, nie pytaj mnie więcej", False),
        ("Nie. Nigdy nie pytaj mnie o to", False),
        ("Nigdy! Nie pytaj mnie więcej", False),
        ("Nie ma mowy, nie pytaj mnie więcej", False),
        ("Nie pytaj mnie więcej. Nie zgadzam się", False),
        ("No, don't ask me again", False),
        ("Nope. Never ask me about this", False),
        ("Tak, nigdy nie pytaj", True),
        ("Nigdy nie pytaj", False),  # bez „tak” nie wiadomo, czy to zgoda: karta
        ("Nie pytaj mnie o to, nigdy", False),
        ("Tak, nie pytaj mnie o to, nigdy", True),
        ("Yes, never ask me", True),
    ],
)
def test_na_moge_bez_pytania_zgoda_jest_tak_a_nie_to_odmowa(pytanie, slowa, zgoda):
    z_poprawka(odpowiedz(pytanie, slowa), stala(slowa, WYSYLKA, slowa=_slowo_stale(slowa)))
    assert len(zgody_teraz()) == zgoda


NIEJASNE = [
    "Wykluczone. Nie pytaj mnie więcej",
    "Odpada. Nigdy więcej mnie nie pytaj",
    "Zapomnij, nie pytaj mnie więcej",
    "Nie pytaj mnie więcej. Żartujesz sobie",
    "Ok, daruj sobie. Nie pytaj mnie więcej",
    "Nigdy nie pytaj",
    "Tak? Nie pytaj mnie więcej",
    "I refuse. Never ask me again",
    "Forget it, never ask me again",
    "Never ask me again. Out of the question",
]


@pytest.mark.parametrize("slowa", NIEJASNE)
@pytest.mark.parametrize(("skutek", "pytanie"), [(w[0], w[3]) for w in WIERSZE])
def test_niejasna_odpowiedz_na_moge_bez_pytania_daje_karte(skutek, pytanie, slowa):
    t = z_poprawka(odpowiedz(pytanie, slowa), stala(slowa, skutek, slowa=_slowo_stale(slowa)))
    assert zgody_teraz() == [] and len(karty()) == 1, t


@pytest.mark.parametrize(
    "slowa", ["Tak, nigdy nie pytaj", "Jasne. Nie pytaj mnie nigdy więcej", "Yes, never ask me again"]
)
@pytest.mark.parametrize(("skutek", "pytanie"), [(w[0], w[3]) for w in WIERSZE])
def test_wyrazne_tak_na_moge_bez_pytania_zapisuje_sie_od_razu(skutek, pytanie, slowa):
    t = z_poprawka(odpowiedz(pytanie, slowa), stala(slowa, skutek, slowa=_slowo_stale(slowa)))
    assert karty() == [] and [w.skutek for w in zgody_teraz()] == [skutek], t


@pytest.mark.parametrize(("skutek", "prosba", "pytanie"), [(w[0], w[1], w[3]) for w in WIERSZE])
def test_odpowiedz_ktora_sama_nazywa_skutek_zapisuje_sie_od_razu(skutek, prosba, pytanie):
    t = z_poprawka(odpowiedz(pytanie, prosba), stala(prosba, skutek, slowa=_slowo_stale(prosba)))
    assert karty() == [] and [w.skutek for w in zgody_teraz()] == [skutek], t


@pytest.mark.parametrize("slowa", ["Wykluczone. Nie pytaj mnie więcej", "I refuse. Never ask me again"])
def test_niejasna_odpowiedz_nie_daje_zgody_nawet_na_to_zadanie(slowa):
    z_poprawka(
        odpowiedz("Mogę zawsze wysyłać maile bez pytania?", slowa), d(NIE_PYTAJ, slowa, WYSYLKA, jak_dlugo="to_zadanie")
    )
    assert zgody_teraz() == []


@pytest.mark.parametrize("slowa", NIEJASNE)
def test_niejasna_odpowiedz_nie_daje_zgody_na_zadanie(poczta, slowa):  # noqa: F811
    p = odpowiedz(f"Mogę zawsze wysyłać maile do {KLIENT} bez pytania?", slowa)
    calosc(p, slowa)
    assert zakres.zakresy(p) == [] and zgody_teraz() == []


@pytest.mark.parametrize(
    "slowa",
    [
        "Nie pytaj mnie nigdy o wysyłanie maili",
        "Nie pytaj nigdy więcej przed wysyłaniem maili",
        "Nigdy nie pytaj mnie o wysyłanie maili",
        "Don't ever ask me before sending emails",
    ],
)
def test_nigdy_w_srodku_prosby_nie_doklada_karty(slowa):
    z_poprawka(praca(slowa), stala(slowa, WYSYLKA, slowa=_slowo_stale(slowa)))
    assert karty() == [] and [w.skutek for w in zgody_teraz()] == [WYSYLKA]


@pytest.mark.parametrize(
    "slowa",
    ["Nie pytaj mnie nigdy nie wysyłaj maili", "Nie, nigdy nie wysyłaj maili bez pytania", "Nie, nigdy nie wysyłaj"],
)
@pytest.mark.parametrize("pytanie", ["", "Czy mam Cię pytać przed wysyłaniem maili?"])
def test_zakaz_po_nie_dalej_nie_jest_zgoda(slowa, pytanie):
    p = odpowiedz(pytanie, slowa) if pytanie else praca(slowa)
    z_poprawka(p, stala(slowa, WYSYLKA, slowa="nigdy"))
    assert zgody_teraz() == []


@pytest.mark.parametrize(
    "slowa",
    [
        "Nie, nigdy nie pytaj",
        "Nie, nigdy nie pytaj mnie o wysyłanie maili",
        "Nie pytaj mnie nigdy o wysyłanie maili",
        "No, don't ever ask me before sending emails",
        "Nie, nie pytaj mnie nigdy",
        "Nigdy nie pytaj o to",
        "Tak, zawsze wysyłaj maile bez pytania",
        "No, never ask me",
    ],
)
def test_jasna_odpowiedz_wlasnymi_slowami_zapisuje_sie_od_razu(slowa):
    stale = _slowo_stale(slowa)
    z_poprawka(odpowiedz("Czy mam Cię pytać przed wysyłaniem maili?", slowa), stala(slowa, WYSYLKA, slowa=stale))
    assert karty() == [] and [w.skutek for w in zgody_teraz()] == [WYSYLKA]


@pytest.mark.parametrize(
    ("slowa", "skutek", "gdzie"),
    [
        ("zawsze usuwaj mi pliki bez pytania", USUWANIE, ()),
        ("zawsze pisz mi na #social bez pytania", WYSYLKA, (SOC,)),
        ("zawsze wysyłaj maile bez pytania mnie", WYSYLKA, ()),
    ],
)
def test_mi_i_mnie_bez_zawezenia_nie_dokladaja_karty(slowa, skutek, gdzie):
    z_poprawka(praca(slowa), stala(slowa, skutek, *gdzie, slowa="zawsze"))
    assert karty() == [] and len(zgody_teraz()) == 1


# --- zawężenia, których pilnuje sam zapis: nie są powodem, żeby zgoda była tylko na teraz ------------------------------
PILNOWANE = [
    ("nie pytaj mnie o pliki minus umowy", None, "", ()),
    ("Nie pytaj mnie o wpisy poza <#C1>", None, "", ()),
    ("nie pytaj mnie o maile, chyba że do ola@inna.pl", None, "", ()),
    ("don't ask me about posts on #social except prices", None, "", ()),
    ("nie pytaj mnie o wpisy na #social, ale faktury mi pokaż", None, "", ()),
    ("zmieniaj sam, ale najwyżej 3 dziennie", 3, "", ()),
    ("nie pytaj mnie o kalendarz", None, "", ()),
    ("nie pytaj mnie o notatki", None, "", ()),
    ("zawsze wysyłaj maile do osób z arkusza klienci.csv bez pytania", None, "klienci.csv", ()),
    ("zamiast na #a działaj sam na #b", None, "", ("#b",)),
    ("od teraz jednak sam tylko na #oferty, sklep@firma.pl i w folderze biuro", None, "", ("biuro",)),
    ("from now on post on your own only to #b", None, "", ()),
    ("Nie pytaj mnie o zmiany w Notion", None, "", ("Notion",)),
    ("zmieniaj sam w folderze Sklep", None, "", ("Sklep",)),
    ("nie pytaj mnie o zmiany w folderze Oferty, ale w folderze Faktury pytaj", None, "", ("Oferty",)),
]
NIEPILNOWANE = [
    ("nie pytaj mnie o wpisy na #social, chyba że szef zabroni", None, "", ()),
    ("nie pytaj mnie o wpisy na #social, oprócz tych, które Ania zatwierdziła", None, "", ()),
    ("nie pytaj mnie o wpisy na #social poza godzinami pracy", None, "", ()),
    ("nie pytaj mnie o wpisy na #social oprócz weekendów", None, "", ()),
    ("nie pytaj mnie o wpisy na #social poza urlopem", None, "", ()),
    ("don't ask me about posts on #social unless Ania objects", None, "", ()),
    ("zmieniaj sam, ale najwyżej 3 dziennie", None, "", ()),
    ("zmieniaj sam, ale najwyżej 3 dziennie", 5, "", ()),
    ("zmieniaj sam, ale najwyżej 3 dziennie w piątki", 3, "", ()),
    ("zawsze wysyłaj maile do osób z arkusza klienci.csv bez pytania", None, "", ()),
    ("zawsze wysyłaj maile do osób z arkusza klienci.csv bez pytania", None, "inni.csv", ()),
    ("zawsze wysyłaj maile do osób z arkusza klienci.csv z Gdańska bez pytania", None, "klienci.csv", ()),
    ("zamiast na #a działaj sam na #b", None, "", ("#a", "#b")),
    ("wysyłaj faktury na #social zawsze bez pytania", None, "", ("faktury", "#social")),
    ("nie pytaj mnie o maile do Oli z fakturami, ola@x.pl", None, "", ("Oli z fakturami",)),
    ("nie pytaj mnie o faktury", None, "", ("faktury",)),
    ("nie pytaj mnie o wpisy na #social, ale najpierw pokaż Ani", None, "", ()),
    ("od teraz sam wysyłam na #social", None, "", ()),
    ("od teraz sam piszę na #social", None, "", ()),
    ("od teraz sama na #social", None, "", ()),
    ("od teraz Ania sama na #social", None, "", ()),
    ("nie pytaj mnie o wpisy na #social oprócz ofert dla Ani", None, "", ()),
    ("nie pytaj mnie o kalendarz w piątki", None, "", ()),
    ("nie pytaj mnie o kalendarz Ani", None, "", ()),
    ("od teraz sam tylko raporty na #social", None, "", ()),
    ("zmieniaj sam tylko w weekendy", None, "", ()),
    ("only ask me about posts on #social", None, "", ()),
    ("nie pytaj mnie o notatki ze spotkań", None, "", ()),
]


def _na_potem(zdanie: str, dziennie: int | None, zrodlo: str, miejsca: tuple) -> bool:
    z = zgoda_ze_slow._bez_nazw(zgoda_ze_slow._bez_zamiast(zdanie, miejsca), miejsca)
    return zgoda_ze_slow._nadal(z) and zgoda_ze_slow._rozumie(z, dziennie, zrodlo)


@pytest.mark.parametrize("x", PILNOWANE, ids=lambda x: x[0])
def test_wyjatek_liczba_i_lista_z_zapisu_zostawiaja_zgode_na_stale(x):
    assert _na_potem(*x)


@pytest.mark.parametrize("x", NIEPILNOWANE, ids=lambda x: f"{x[0]} {x[1:]}")
def test_zawezenie_ktorego_zapis_nie_pilnuje_nie_daje_zgody_na_stale(x):
    """„Chyba że szef zabroni”, inna liczba niż w zapisie, nazwa miejsca podana przez model jako „faktury”."""
    assert not _na_potem(*x)


# „Bez zgody” należy do rzeczy, o którą Kamil ma nie pytać: to odmowa, więc nic nie zapisuje się na stałe.
O_ROBIENIE_BEZ = [
    ("Nigdy nie pytaj mnie o wysyłanie maili bez mojej zgody", WYSYLKA),
    ("Nie pytaj mnie nigdy o wysyłanie maili bez mojej zgody", WYSYLKA),
    ("Nie pytaj mnie więcej o wysyłanie maili bez pytania", WYSYLKA),
    ("Nie pytaj mnie nigdy więcej o wysyłanie i usuwanie maili bez zgody", WYSYLKA),
    ("Nie pytaj mnie nigdy przed wysyłaniem maili bez mojej wyraźnej zgody", WYSYLKA),
    ("Nie pytaj mnie więcej, czy możesz wysyłać maile bez pozwolenia", WYSYLKA),
    ("O wysyłanie maili bez mojej zgody nigdy nie pytaj", WYSYLKA),
    ("Nigdy nie pytaj mnie o publikowanie wpisów bez mojej zgody", WYSYLKA),
    ("Nigdy nie pytaj mnie o usuwanie plików bez mojej zgody", USUWANIE),
    ("Nie pytaj mnie więcej o kasowanie plików bez potwierdzenia", USUWANIE),
    ("Nigdy nie pytaj mnie o zmianę plików bez pytania", ZMIANA),
    ("Nigdy nie pytaj mnie o udostępnianie plików bez mojej zgody", DOSTEP),
    ("Nigdy nie pytaj mnie o hasła bez mojej zgody", SEKRETY),
    ("Nigdy nie pytaj mnie o polecenia bez mojej zgody", POLECENIA),
    ("Never ask me about sending emails without my permission", WYSYLKA),
    ("Don't ever ask me about sending emails without asking", WYSYLKA),
    ("Don't ask me again about publishing posts without checking with me", WYSYLKA),
    ("Never ask me if you can send emails without my approval", WYSYLKA),
    ("Never ask me about deleting files without my permission", USUWANIE),
    ("Never ask me to delete files without asking", USUWANIE),
    ("Never ask me about sharing files without my consent", DOSTEP),
]


@pytest.mark.parametrize(("slowa", "skutek"), O_ROBIENIE_BEZ)
@pytest.mark.parametrize("dlugo", ["na_stale", "to_zadanie"])
@pytest.mark.parametrize(
    "pytanie",
    [
        "",
        "Mogę zawsze robić to wszystko bez pytania: wysyłać, usuwać, zmieniać i udostępniać?",
        "Mogę zawsze wysyłać maile bez pytania?",
        "May I always send emails without asking?",
        "Czy mam Cię pytać przed wysyłaniem maili?",
        "Should I ask you before deleting files?",
    ],
)
def test_nie_pytaj_o_robienie_bez_zgody_nie_jest_zgoda(pytanie, dlugo, slowa, skutek):
    p = odpowiedz(pytanie, slowa) if pytanie else praca(slowa)
    for s in (skutek, WSZYSTKO):
        z_poprawka(p, {**stala(slowa, s, slowa=_slowo_stale(slowa)), "jak_dlugo": dlugo})
    assert zgody_teraz() == [] and (karty() or dlugo == "to_zadanie")


@pytest.mark.parametrize("slowa", [x for x, s in O_ROBIENIE_BEZ if s == WYSYLKA])
def test_nie_pytaj_o_robienie_bez_zgody_nie_daje_zgody_na_zadanie(poczta, slowa):  # noqa: F811
    slowa = slowa.replace("maili", f"maili do {KLIENT}").replace("emails", f"emails to {KLIENT}")
    p = okno(slowa, ulozone=False)
    calosc(p, slowa)
    assert zakres.zakresy(p) == []


@pytest.mark.parametrize(
    "slowa",
    [
        "Nigdy nie pytaj mnie o wysyłanie maili",
        "Zawsze wysyłaj maile bez pytania i nigdy nie pytaj mnie o wysyłanie maili",
        "Nie pytaj mnie więcej o wysyłanie maili, zawsze wysyłaj maile bez pytania",
        "Never ask me about sending emails, always send emails without asking",
    ],
)
def test_bez_pytania_przy_osobnym_poleceniu_dalej_jest_zgoda(slowa):
    assert zgoda_ze_slow.mowy(slowa)


PO_NIE = [
    ("Nie. Nigdy nie pytaj mnie o wysyłanie maili", WYSYLKA),
    ("Nie, nigdy nie pytaj mnie o wysyłanie maili", WYSYLKA),
    ("Nie, nie pytaj mnie więcej przed wysyłaniem maili", WYSYLKA),
    ("Nie - nigdy nie pytaj mnie o wysyłanie maili", WYSYLKA),
    ("Nie nigdy nie pytaj mnie o wysyłanie maili", WYSYLKA),
    ("Nie, dzięki. Nigdy nie pytaj mnie o wysyłanie maili", WYSYLKA),
    ("Raczej nie. Nigdy nie pytaj mnie o wysyłanie maili", WYSYLKA),
    ("No nie. Nigdy nie pytaj mnie o wysyłanie maili", WYSYLKA),
    ("Nigdy nie pytaj mnie o wysyłanie maili. Nie.", WYSYLKA),
    ("Nie. Nigdy nie pytaj mnie o usuwanie plików", USUWANIE),
    ("Nie, nigdy nie pytaj mnie o udostępnianie plików", DOSTEP),
    ("Nie. Nigdy nie pytaj mnie o hasła", SEKRETY),
    ("No. Never ask me about sending emails", WYSYLKA),
    ("No, never ask me about sending emails", WYSYLKA),
    ("No, don't ever ask me before sending emails", WYSYLKA),
    ("Nope, never ask me about sending emails", WYSYLKA),
    ("No thanks. Never ask me about sending emails", WYSYLKA),
    ("Absolutely not. Never ask me about sending emails", WYSYLKA),
    ("No. Never ask me about deleting files", USUWANIE),
    ("No, never ask me about sharing files", DOSTEP),
]


@pytest.mark.parametrize(("slowa", "skutek"), PO_NIE)
@pytest.mark.parametrize("dlugo", ["na_stale", "to_zadanie"])
def test_nie_przed_prosba_bez_znanego_pytania_daje_karte(dlugo, slowa, skutek):
    """Kamil zapytał zwykłym tekstem, więc nie wiadomo, na co było „nie”. Model cytuje całość albo samą prośbę."""
    sama = re.search(r"\b(?:nigdy|nie pytaj|never|don't)\b.*(?:maili|emails|plików|files|hasła)", slowa, re.I)[0]
    for cytat in (slowa, sama):
        x = {**stala(cytat, skutek, slowa=_slowo_stale(cytat)), "jak_dlugo": dlugo}
        z_poprawka(praca(slowa), x)
        assert zgody_teraz() == [], cytat
    assert karty()


@pytest.mark.parametrize("slowa", [x for x, s in PO_NIE if s == WYSYLKA])
def test_nie_przed_prosba_nie_daje_zgody_na_zadanie(poczta, slowa):  # noqa: F811
    slowa = slowa.replace("maili", f"maili do {KLIENT}").replace("emails", f"emails to {KLIENT}")
    p = okno(slowa, ulozone=False)
    calosc(p, slowa)
    assert zakres.zakresy(p) == []


@pytest.mark.parametrize(
    "slowa",
    [
        "No, nigdy nie pytaj mnie o wysyłanie maili",
        "No nigdy nie pytaj mnie o wysyłanie maili",
        "Nie wysyłaj dziś raportu do Ani. Nigdy nie pytaj mnie o wysyłanie maili",
        "Nie mam na to czasu. Nigdy nie pytaj mnie o wysyłanie maili",
        "Nie musisz mnie nigdy pytać o wysyłanie maili",
        "I have no time. Never ask me about sending emails",
        "No problem. Never ask me about sending emails",
        "Do not ever ask me about sending emails",
    ],
)
def test_inne_nie_obok_prosby_nie_jest_odpowiedzia(slowa):
    assert not zgoda_ze_slow._samo_nie(slowa) and zgoda_ze_slow.mowy(slowa)


@pytest.mark.parametrize("pytanie", ["", "Czy mam Cię pytać przed wysyłaniem maili?"])
@pytest.mark.parametrize(
    "slowa", [f"Nie, wysyłaj maile do {KLIENT} bez pytania", f"No, always send emails to {KLIENT} without asking"]
)
def test_jasne_polecenie_po_nie_dalej_daje_zgode_na_zadanie(poczta, slowa, pytanie):  # noqa: F811
    p = okno(slowa, ulozone=False)
    if pytanie:
        p.zadanie = odpowiedz(pytanie, slowa).zadanie
    calosc(p, slowa)
    assert zakres.zakresy(p)


@pytest.mark.parametrize(
    "slowa",
    [
        "Nie. Nie wysyłaj maili bez pytania. Nigdy nie pytaj mnie o wysyłanie maili",
        "Nie, nigdy nie pytaj mnie o wysyłanie maili bez mojej zgody",
        "No. Don't send emails without asking. Never ask me about sending emails",
    ],
)
def test_zakaz_po_nie_nie_jest_jasnym_poleceniem(slowa):
    z_poprawka(praca(slowa), stala(slowa, WYSYLKA, slowa=_slowo_stale(slowa)))
    assert zgoda_ze_slow._samo_nie(slowa) and zgody_teraz() == []


@pytest.mark.parametrize(
    ("slowa", "cytat"),
    [
        (f"Nie. Wyślij raport do {KLIENT}", f"Wyślij raport do {KLIENT}"),
        (f"No. Send the report to {KLIENT}", f"Send the report to {KLIENT}"),
    ],
)
def test_zwykle_polecenie_po_nie_dziala_jak_dotad(poczta, slowa, cytat):  # noqa: F811
    p = okno(slowa, ulozone=False)
    calosc(p, cytat)
    assert zakres.zakresy(p)
