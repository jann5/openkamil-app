"""Pora rutyny ze słów osoby i najbliższe uruchomienie w jej strefie czasowej (openkamil.rutyny.pora)."""

from datetime import UTC, datetime

import pytest

from openkamil.rutyny.pora import (
    CO_MINUT,
    CODZIENNIE,
    DNI_ROBOCZE,
    MIESIECZNIE,
    OSTATNI,
    TYGODNIOWO,
    Pora,
    dni_pory,
    dzien_osobno,
    nic_nie_zostaje,
    rozpoznaj,
    strefa_tz,
    termin,
    wykluczone_dni,
    zmieniona,
)

W = "Europe/Warsaw"


@pytest.mark.parametrize(
    ("tekst", "pora", "opis"),
    [
        ("codziennie o 9 rano wysyłaj mi raport na maila", Pora(CODZIENNIE, 9), "codziennie o 9:00"),
        ("Codziennie o 9 wysyłaj mi raport na DM", Pora(CODZIENNIE, 9), "codziennie o 9:00"),
        ("każdego dnia o 7:45 sprawdź skrzynkę", Pora(CODZIENNIE, 7, 45), "codziennie o 7:45"),
        ("codziennie wieczorem o 8 podsumuj dzień", Pora(CODZIENNIE, 20), "codziennie o 20:00"),
        ("codziennie o 17.30 napisz, co zostało", Pora(CODZIENNIE, 17, 30), "codziennie o 17:30"),
        ("codziennie o północy zrób kopię", Pora(CODZIENNIE, 0), "codziennie o 0:00"),
        ("codziennie o dziewiątej daj raport", Pora(CODZIENNIE, 9), "codziennie o 9:00"),
        ("codziennie wieczorem o ósmej", Pora(CODZIENNIE, 20), "codziennie o 20:00"),
        ("co wieczór napisz podsumowanie", Pora(CODZIENNIE, 18), "codziennie o 18:00"),
        ("codziennie raport", Pora(CODZIENNIE, 9), "codziennie o 9:00"),
        ("w dni robocze o 8:30 lista spotkań", Pora(DNI_ROBOCZE, 8, 30), "w dni robocze o 8:30"),
        ("od poniedziałku do piątku o 16 raport", Pora(DNI_ROBOCZE, 16), "w dni robocze o 16:00"),
        ("co poniedziałek o 10 plan tygodnia", Pora(TYGODNIOWO, 10, dni=(0,)), "w poniedziałki o 10:00"),
        ("w każdy wtorek i czwartek o 16", Pora(TYGODNIOWO, 16, dni=(1, 3)), "we wtorki i czwartki o 16:00"),
        ("w piątki o 15 podsumuj tydzień", Pora(TYGODNIOWO, 15, dni=(4,)), "w piątki o 15:00"),
        ("w niedziele o 18", Pora(TYGODNIOWO, 18, dni=(6,)), "w niedziele o 18:00"),
        ("co tydzień wyślij raport", Pora(TYGODNIOWO, 9, dni=(0,)), "w poniedziałki o 9:00"),
        ("pierwszego dnia miesiąca o 9 faktury", Pora(MIESIECZNIE, 9, dzien=1), "1. dnia każdego miesiąca o 9:00"),
        ("15 dnia każdego miesiąca o 12", Pora(MIESIECZNIE, 12, dzien=15), "15. dnia każdego miesiąca o 12:00"),
        (
            "ostatniego dnia miesiąca o 17 zestawienie",
            Pora(MIESIECZNIE, 17, dzien=OSTATNI),
            "ostatniego dnia każdego miesiąca o 17:00",
        ),
        ("co godzinę sprawdź zamówienia", Pora(CO_MINUT, co=60), "co godzinę"),
        ("co 2 godziny sprawdź", Pora(CO_MINUT, co=120), "co 2 godziny"),
        ("co 30 minut sprawdź", Pora(CO_MINUT, co=30), "co 30 minut"),
    ],
)
def test_rozpoznaj(tekst, pora, opis):
    assert rozpoznaj(tekst) == pora
    assert pora.opis() == opis
    assert Pora.z_json(pora.json()) == pora


@pytest.mark.parametrize(
    "tekst",
    [
        "w poniedziałek wyślij raport",  # jednorazowo, nie rutyna
        "w niedzielę o 18 wyślij",
        "jutro o 9 przypomnij",
        "co 5 minut sprawdzaj",  # za często
        "zrób raport",
    ],
)
def test_nie_rutyna(tekst):
    assert rozpoznaj(tekst) is None


def utc(*a) -> datetime:
    return datetime(*a, tzinfo=UTC)


def test_codziennie_w_strefie_osoby():
    p = Pora(CODZIENNIE, 9)
    assert p.nastepna(utc(2026, 12, 16, 7, 59), W) == utc(2026, 12, 16, 8, 0)
    assert p.nastepna(utc(2026, 12, 16, 8, 0), W) == utc(2026, 12, 17, 8, 0)  # ściśle po
    assert p.nastepna(utc(2026, 12, 16, 8, 0), "America/New_York") == utc(2026, 12, 16, 14, 0)
    assert p.nastepna(utc(2026, 12, 16, 8, 0), "+01:00") == utc(2026, 12, 17, 8, 0)


def test_zmiana_czasu():
    p = Pora(CODZIENNIE, 9)
    assert p.nastepna(utc(2027, 3, 27, 9, 0), W) == utc(2027, 3, 28, 7, 0)  # czas letni: 9:00 to 7:00 UTC
    assert p.nastepna(utc(2027, 10, 30, 9, 0), W) == utc(2027, 10, 31, 8, 0)
    nocna = Pora(CODZIENNIE, 2, 30)  # 28.03.2027 nie ma 2:30: rusza o 3:30 czasu letniego
    assert nocna.nastepna(utc(2027, 3, 27, 12, 0), W) == utc(2027, 3, 28, 1, 30)


def test_dni_robocze_i_tygodniowo():
    p = Pora(DNI_ROBOCZE, 8, 30)
    # 18.12.2026 to piątek: po 8:30 następna jest w poniedziałek 21.12.
    assert p.nastepna(utc(2026, 12, 18, 8, 0), W) == utc(2026, 12, 21, 7, 30)
    t = Pora(TYGODNIOWO, 16, dni=(1, 3))
    assert t.nastepna(utc(2026, 12, 16, 12, 0), W) == utc(2026, 12, 17, 15, 0)  # środa -> czwartek
    assert t.nastepna(utc(2026, 12, 17, 15, 0), W) == utc(2026, 12, 22, 15, 0)  # czwartek -> wtorek


def test_miesiecznie_ostatni_i_krotki_miesiac():
    ostatni = Pora(MIESIECZNIE, 17, dzien=OSTATNI)
    assert ostatni.nastepna(utc(2027, 2, 1, 0, 0), W) == utc(2027, 2, 28, 16, 0)
    trzydziesty = Pora(MIESIECZNIE, 9, dzien=30)  # w lutym ostatni dzień
    assert trzydziesty.nastepna(utc(2027, 2, 1, 0, 0), W) == utc(2027, 2, 28, 8, 0)
    pierwszy = Pora(MIESIECZNIE, 9, dzien=1)
    assert pierwszy.nastepna(utc(2026, 12, 16, 8, 0), W) == utc(2027, 1, 1, 8, 0)


def test_co_minut_od_pelnej_godziny():
    p = Pora(CO_MINUT, co=30)
    assert p.nastepna(utc(2026, 12, 16, 10, 7), W) == utc(2026, 12, 16, 10, 30)
    h = Pora(CO_MINUT, co=60)
    assert h.nastepna(utc(2026, 12, 16, 22, 30), W) == utc(2026, 12, 16, 23, 0)  # północ w Warszawie
    assert h.nastepna(utc(2026, 12, 16, 23, 0), W) == utc(2026, 12, 17, 0, 0)


def test_zla_pora():
    with pytest.raises(ValueError):
        Pora(CO_MINUT, co=5)
    with pytest.raises(ValueError):
        Pora(TYGODNIOWO)
    with pytest.raises(ValueError):
        Pora(CODZIENNIE, 24)


def test_strefa():
    assert strefa_tz("bez-sensu") is UTC
    assert strefa_tz("-05:30").utcoffset(None).total_seconds() == -5.5 * 3600


def test_dni_robocze_w_polsce_omijaja_swieta():
    p = Pora(DNI_ROBOCZE, 9)
    po = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)  # środa po dziewiątej
    # Czwartek to Wigilia, piątek Boże Narodzenie: następny jest poniedziałek.
    assert p.nastepna(po, "Europe/Warsaw") == datetime(2026, 12, 28, 8, 0, tzinfo=UTC)
    # 1 i 6 stycznia też.
    assert p.nastepna(datetime(2026, 12, 31, 9, 0, tzinfo=UTC), "Europe/Warsaw").day == 4
    assert p.nastepna(datetime(2027, 1, 5, 9, 0, tzinfo=UTC), "Europe/Warsaw").day == 7
    # Poza Polską to zwykłe dni, a „codziennie” święta nie dotyczą.
    assert p.nastepna(po, "Europe/London").day == 24
    assert Pora(CODZIENNIE, 9).nastepna(po, "Europe/Warsaw").day == 24


@pytest.mark.parametrize(
    "tekst, opis, dni",
    [
        ("co drugi wtorek o 10", "co dwa tygodnie we wtorki o 10:00", [22, 5, 19]),
        ("co drugą środę", "co dwa tygodnie w środy o 9:00", [16, 30, 13]),
        ("w piątek co dwa tygodnie", "co dwa tygodnie w piątki o 9:00", [18, 1, 15]),
        ("co drugi tydzień we wtorki i czwartki o 8", "co dwa tygodnie we wtorki i czwartki o 8:00", [17, 29, 31]),
        ("every other week on Friday at 9", "co dwa tygodnie w piątki o 9:00", [18, 1, 15]),
        ("every other Friday at 4 pm", "co dwa tygodnie w piątki o 16:00", [18, 1, 15]),
    ],
)
def test_co_drugi_tydzien(tekst, opis, dni):
    pora = rozpoznaj(tekst)
    assert pora is not None and pora.opis() == opis and rozpoznaj(opis) == pora
    po = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)  # środa, 8:00 w Warszawie
    zapisana = pora.zakotwiczona(po, "Europe/Warsaw")
    assert Pora.z_json(zapisana.json()) == zapisana
    ruszy = []
    for _ in range(3):
        po = zapisana.nastepna(po, "Europe/Warsaw")
        ruszy.append(po.day)
    assert ruszy == dni


@pytest.mark.parametrize("tekst", ["co drugi wtorek miesiąca", "co drugi dzień", "co 3 tygodnie o 9", "biweekly at 9"])
def test_innego_rzadszego_powtarzania_nadal_nie_udajemy(tekst):
    assert rozpoznaj(tekst) is None


def test_co_tydzien_z_dniem_obok():
    assert rozpoznaj("w piątek co tydzień o 8").dni == (4,)
    assert rozpoznaj("co tydzień, w czwartek").dni == (3,)
    assert rozpoznaj("co tydzień raport o sprzedaży z piątku").dni == (0,)


@pytest.mark.parametrize(
    "slowa, opis",
    [
        ("zmień na 8:30", "codziennie o 8:30"),
        ("przesuń ten raport na godzinę 7", "codziennie o 7:00"),
        ("jednak na 8:15", "codziennie o 8:15"),
        ("przesuń z 9:00 na 9:30", "codziennie o 9:30"),
        ("zmień na 3 pozycje", None),
        ("dopisz spotkanie na 10:00", None),
        ("8:45", "codziennie o 8:45"),
        ("dodaj do raportu odjazd pociągu 7:45", None),
    ],
)
def test_nowa_godzina_po_slowie_na(slowa, opis):
    nowa = zmieniona(Pora(CODZIENNIE, 9), slowa)
    assert (nowa.opis() if nowa else None) == opis


@pytest.mark.parametrize(
    "tekst, opis",
    [
        ("codziennie 8:30 raport", "codziennie o 8:30"),
        ("codziennie o 8 30", "codziennie o 8:30"),
        ("codziennie o wpół do dziewiątej", "codziennie o 8:30"),
        ("codziennie o wpół do ósmej wieczorem", "codziennie o 19:30"),
        ("piątki 15:00", "w piątki o 15:00"),
        ("co piątek po południu", "w piątki o 15:00"),
        ("co wtorek wieczorem", "we wtorki o 18:00"),
        ("co miesiąc 15 o 9", "15. dnia każdego miesiąca o 9:00"),
        ("co miesiąc 10. o 9", "10. dnia każdego miesiąca o 9:00"),
        ("każdego 10-tego o 9", "10. dnia każdego miesiąca o 9:00"),
        ("co pół godziny", "co 30 minut"),
        ("co kwadrans", "co 15 minut"),
        ("co trzy godziny", "co 3 godziny"),
        ("w każdy weekend o 10", "w soboty i niedziele o 10:00"),
        ("w weekendy o 10", "w soboty i niedziele o 10:00"),
        ("w każdy dzień o 9", "codziennie o 9:00"),
        ("raz dziennie o 7", "codziennie o 7:00"),
        ("raz w tygodniu w piątek o 15", "w piątki o 15:00"),
        ("od poniedziałku do czwartku o 9", "w poniedziałki, wtorki, środy i czwartki o 9:00"),
        ("codziennie oprócz weekendów o 9", "w dni robocze o 9:00"),
        ("o 9 codziennie poza weekendami", "w dni robocze o 9:00"),
        ("codziennie z wyjątkiem niedziel o 8", "w poniedziałki, wtorki, środy, czwartki, piątki i soboty o 8:00"),
        ("w dni robocze oprócz piątków o 9", "w poniedziałki, wtorki, środy i czwartki o 9:00"),
        ("codziennie o 9 raport ze sprzedaży od 8:00 do 16:00", "codziennie o 9:00"),
        ("co piątek raport za okres od poniedziałku do czwartku", "w piątki o 9:00"),
    ],
)
def test_pora_powiedziana_inaczej(tekst, opis):
    pora = rozpoznaj(tekst)
    assert pora is not None and pora.opis() == opis and rozpoznaj(opis) == pora


@pytest.mark.parametrize(
    "tekst",
    [
        "codziennie o 8 i 16",
        "codziennie o 8:00 i o 16:00",
        "ostatni dzień roboczy miesiąca",
        "pierwszego dnia roboczego miesiąca o 9",
        "w dni robocze co godzinę",
        "co godzinę od 8 do 16",
        "w poniedziałki co 30 minut",
    ],
)
def test_nie_ustawiamy_po_cichu_czegos_innego(tekst):
    assert rozpoznaj(tekst) is None


@pytest.mark.parametrize(
    "tekst, opis",
    [
        ("codziennie o 16, w weekendy nie", "w dni robocze o 16:00"),
        ("codziennie o 16 ale nie w weekendy", "w dni robocze o 16:00"),
        ("codziennie o 9, w piątki nie", "w poniedziałki, wtorki, środy, czwartki, soboty i niedziele o 9:00"),
        ("codziennie o 9 bez sobót i niedziel", "w dni robocze o 9:00"),
        ("codziennie o 9, nie w soboty ani w niedziele", "w dni robocze o 9:00"),
        ("nie w poniedziałki, tylko we wtorki", "we wtorki o 9:00"),
        ("w poniedziałki nie o 8, tylko o 9", "w poniedziałki o 9:00"),
        ("every day at 4pm, skip weekends", "w dni robocze o 16:00"),
        ("every day at 9, don't send on Saturdays and Sundays", "w dni robocze o 9:00"),
        ("not on Mondays, only on Tuesdays", "we wtorki o 9:00"),
    ],
)
def test_przeczenie_przy_dniach_w_pelnej_porze(tekst, opis):
    assert rozpoznaj(tekst).opis() == opis


@pytest.mark.parametrize(
    "tekst",
    ["w weekendy nie", "nie w weekendy", "w soboty i niedziele nie", "not on weekends", "weekends off",
     "w weekendy już nie wysyłaj"],
)  # fmt: skip
def test_przeczenie_zdejmuje_dni_z_obecnej_pory(tekst):
    assert rozpoznaj(tekst) is None
    assert zmieniona(Pora(CODZIENNIE, 16), tekst).opis() == "w dni robocze o 16:00"


@pytest.mark.parametrize("tekst", ["nie w piątki", "w piątki nie", "skip Fridays", "not on fridays"])
def test_przeczenie_nie_ustawia_odwrotnosci(tekst):
    assert rozpoznaj(tekst) is None
    assert zmieniona(Pora(CODZIENNIE, 16), tekst).dni == (0, 1, 2, 3, 5, 6)
    piatki = Pora(TYGODNIOWO, 16, dni=(4,))
    assert zmieniona(piatki, tekst) is None and nic_nie_zostaje(piatki, tekst)


@pytest.mark.parametrize("tekst", ["co godzinę, ale nie w weekendy", "co miesiąc 1., nie w weekendy"])
def test_przeczenie_nie_gubi_reszty_prosby(tekst):
    assert rozpoznaj(tekst) is None and zmieniona(Pora(CODZIENNIE, 16), tekst) is None


def test_przeczenie_to_nie_jednorazowy_termin():
    assert termin("w piątki nie", datetime(2026, 12, 16, 7, 0, tzinfo=UTC), "Europe/Warsaw") is None


def test_w_piatki_nie_o_czyms_innym_to_nie_rezygnacja_z_dnia():
    assert wykluczone_dni("codziennie o 9 przypomnij o raporcie, w piątki nie robimy spotkań") == set()


# --- dołożony dzień i zakresy dni ------------------------------------------------------------------------------------

_OD_DO = ("poniedziałku", "wtorku", "środy", "czwartku", "piątku", "soboty", "niedzieli")
_NAZWY = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@pytest.mark.parametrize("od", range(7))
def test_kazdy_zakres_dni_daje_wszystkie_dni_po_polsku_i_angielsku(od):
    for do in range(7):
        dni = {(od + i) % 7 for i in range((do - od) % 7 + 1)}
        for tekst in (
            f"od {_OD_DO[od]} do {_OD_DO[do]} o 9 przypominaj o raporcie",
            f"from {_NAZWY[od]} to {_NAZWY[do]} at 9",
            f"every day from {_NAZWY[od].lower()} through {_NAZWY[do].lower()} at 9",
            f"Od {_OD_DO[od]} do {_OD_DO[do]}",
        ):
            pora = rozpoznaj(tekst)
            assert pora is not None and dni_pory(pora) == dni and pora.godzina == 9, (tekst, pora)


@pytest.mark.parametrize(
    "tekst, opis",
    [
        ("w piątki o 16 przygotuj raport sprzedaży od poniedziałku do soboty", "w piątki o 16:00"),
        ("raport od poniedziałku do soboty w piątki o 16", "w piątki o 16:00"),
        ("codziennie o 8 sprawdź sprzedaż od poniedziałku do soboty", "codziennie o 8:00"),
        ("every Friday at 5pm, sales from Monday to Saturday", "w piątki o 17:00"),
        ("od poniedziałku do środy o 9 i w soboty", "w poniedziałki, wtorki, środy i soboty o 9:00"),
        ("od poniedziałku do soboty oprócz środy o 9", "w poniedziałki, wtorki, czwartki, piątki i soboty o 9:00"),
        ("co drugi tydzień od poniedziałku do środy o 9", "co dwa tygodnie w poniedziałki, wtorki i środy o 9:00"),
    ],
)
def test_zakres_obok_innych_dni(tekst, opis):
    assert rozpoznaj(tekst).opis() == opis


@pytest.mark.parametrize(
    "tekst",
    ["move it from Monday to Saturday", "send the report from Monday to Saturday tomorrow at 9"],
)
def test_przeniesienie_i_okres_raportu_to_nie_stala_pora(tekst):
    assert rozpoznaj(tekst) is None


_BAZY = (Pora(DNI_ROBOCZE, 9, 20), Pora(TYGODNIOWO, 9, dni=(1,)))


@pytest.mark.parametrize(
    "tekst",
    [
        "w soboty też", "w soboty tez", "także w soboty", "takze w soboty", "również w soboty", "i jeszcze w soboty",
        "dodatkowo w soboty", "też w sobotę", "w soboty, też", "dodaj sobotę", "dołóż soboty", "doloz sobote",
        "dorzuć jeszcze soboty", "also on Saturdays", "add Saturday as well", "Saturdays too please",
        "add Saturdays", "on Saturdays as well", "also remind me on Saturdays",
    ],
)  # fmt: skip
def test_dolozony_dzien_sumuje_sie_z_obecnymi(tekst):
    for baza in _BAZY:
        nowa = zmieniona(baza, tekst)
        assert nowa is not None and dni_pory(nowa) == dni_pory(baza) | {5}, (tekst, baza, nowa)
        assert (nowa.godzina, nowa.minuta) == (baza.godzina, baza.minuta)


@pytest.mark.parametrize(
    "tekst",
    [
        "zmień na czwartki", "jednak w czwartki", "tylko w czwartki", "w czwartki zamiast tego",
        "przenieś też na czwartki", "change it to Thursdays", "only on Thursdays", "on Thursdays instead",
        "w czwartki, bo też tak wolę",
    ],
)  # fmt: skip
def test_zmiana_dnia_dalej_zamienia(tekst):
    for baza in _BAZY:
        assert dni_pory(zmieniona(baza, tekst)) == {3}, (tekst, baza)


@pytest.mark.parametrize("tekst", ["w soboty też nie", "bez sobót też", "w soboty już nie wysyłaj"])
def test_przeczenie_z_tez_niczego_nie_dodaje(tekst):
    for baza in _BAZY:
        assert zmieniona(baza, tekst) == baza, tekst


@pytest.mark.parametrize(
    "tekst", ["także w piątki o 10", "w piątki też o 10", "add Fridays at 10am", "Fridays too, at 10"]
)
def test_dzien_z_inna_godzina_to_osobne_zadanie(tekst):
    for baza in _BAZY:
        assert zmieniona(baza, tekst) is None, (tekst, baza)
        osobne = dzien_osobno(baza, tekst)
        assert osobne.opis() == "w piątki o 10:00", (tekst, baza, osobne)


def test_dolozony_dzien_zostawia_co_drugi_tydzien_i_nie_rusza_miesiecznego():
    co_dwa = Pora(TYGODNIOWO, 9, dni=(1,), co=2)
    assert zmieniona(co_dwa, "w czwartki też").opis() == "co dwa tygodnie we wtorki i czwartki o 9:00"
    miesieczne = Pora(MIESIECZNIE, 9)
    assert zmieniona(miesieczne, "w soboty też") is None
    assert dzien_osobno(miesieczne, "w soboty też").opis() == "w soboty o 9:00"


@pytest.mark.parametrize(
    "slowa",
    [
        "teraz w piątki, też o 9",
        "w piątki, też o 9",
        "wolę w piątki, też rano",
        "w piątki, ale też o 9",
        "on Fridays, also at 9",
        "zmień dzień na piątek, też o 9",
    ],
)
def test_tez_przy_godzinie_nie_doklada_dnia(slowa):
    assert zmieniona(rozpoznaj("we wtorki o 9"), slowa) == rozpoznaj("w piątki o 9")


@pytest.mark.parametrize(
    "slowa, dni",
    [
        ("plus soboty", {5}),
        ("plus Saturdays", {5}),
        ("and Saturdays", {5}),
        ("and on Saturdays", {5}),
        ("i w soboty", {5}),
        ("a i soboty", {5}),
        ("add Saturday and Sunday", {5, 6}),
        ("add Saturday, Sunday", {5, 6}),
        ("dodaj sobotę i niedzielę", {5, 6}),
        ("dołóż sobotę, niedzielę", {5, 6}),
        ("nie tylko w dni robocze, ale też w soboty", {5}),
        ("not only on weekdays, also on Saturdays", {5}),
    ],
)
def test_dolozenie_nie_gubi_obecnych_ani_nowych_dni(slowa, dni):
    p = zmieniona(rozpoznaj("w dni robocze o 9:20"), slowa)
    assert p is not None and dni_pory(p) == set(range(5)) | dni and p.godz == "9:20", p


def test_w_piatki_po_spojniku_w_srodku_zdania_to_zamiana():
    assert zmieniona(rozpoznaj("w dni robocze o 9:20"), "and move it to Fridays") == rozpoznaj("w piątki o 9:20")


# Skróty dni: wszędzie znaczą to samo co pełne nazwy.
SKROTY_PL = [
    ("pon", 0),
    ("pn", 0),
    ("wt", 1),
    ("śr", 2),
    ("sr", 2),
    ("czw", 3),
    ("pt", 4),
    ("sob", 5),
    ("nd", 6),
    ("niedz", 6),
]


@pytest.mark.parametrize("skrot, dzien", SKROTY_PL)
@pytest.mark.parametrize("wzor", ["co {} o 6:45", "w każdy {} o 6:45", "w kazdy {}. o 6:45", "każda {}. o 6:45"])
def test_skrot_dnia_w_stalej_porze(skrot, dzien, wzor):
    assert rozpoznaj(wzor.format(skrot)) == Pora(TYGODNIOWO, 6, 45, dni=(dzien,))


@pytest.mark.parametrize(
    "tekst, dni",
    [
        ("co pon, śr, pt o 9", {0, 2, 4}),
        ("co śr. i czw. o 9", {2, 3}),
        ("pn-pt o 9", set(range(5))),
        ("w pn–pt o 9", set(range(5))),
        ("codziennie pon-sob o 9", set(range(6))),
        ("pon-sob o 9", set(range(6))),
        ("od wt do pt o 9", {1, 2, 3, 4}),
        ("pt-pon o 9", {4, 5, 6, 0}),
        ("poniedziałek-sobota o 9", set(range(6))),
        ("mon-sat at 9am", set(range(6))),
        ("tue-fri at 9", {1, 2, 3, 4}),
        ("every day mon–sat at 9", set(range(6))),
        ("tuesday to friday at 9", {1, 2, 3, 4}),
        ("w dni robocze i w soboty o 9", set(range(6))),
        ("w dni robocze oraz w niedziele o 9", {0, 1, 2, 3, 4, 6}),
        ("w soboty i w dni robocze o 9", set(range(6))),
        ("w weekendy oraz w dni robocze o 9", set(range(7))),
        ("od poniedziałku do piątku i w soboty o 9", set(range(6))),
        ("pn-pt i w sob o 9", set(range(6))),
        ("weekdays and saturdays at 9", set(range(6))),
        ("weekdays and sat at 9", set(range(6))),
        ("on sundays and weekdays at 9am", {0, 1, 2, 3, 4, 6}),
        ("every weekday and on weekends at 9", set(range(7))),
    ],
)
def test_zakresy_skrotami_i_dni_robocze_z_weekendem(tekst, dni):
    p = rozpoznaj(tekst)
    assert p is not None and dni_pory(p) == dni and p.godz in ("9:00",), p


@pytest.mark.parametrize("tekst", ["w dni robocze o 9 i w soboty o 11", "weekdays at 9 and saturdays at 11"])
def test_dwie_godziny_to_nie_jedno_zadanie(tekst):
    assert rozpoznaj(tekst) is None


@pytest.mark.parametrize(
    "tekst",
    ["w dni robocze raport za soboty o 9", "w dni robocze o 9, w soboty nie", "raport pt. Sprzedaż w dni robocze o 9"],
)
def test_dzien_z_tresci_i_tytul_nie_dokladaja_dni(tekst):
    assert dni_pory(rozpoznaj(tekst)) == set(range(5))


@pytest.mark.parametrize("skrot, dzien", SKROTY_PL)
def test_poprawka_skrotem(skrot, dzien):
    baza = rozpoznaj("we wtorki o 9") if dzien != 1 else rozpoznaj("w piątki o 9")
    assert zmieniona(baza, f"jednak w {skrot}") == Pora(TYGODNIOWO, 9, dni=(dzien,))
    assert dni_pory(zmieniona(baza, f"dodaj {skrot}")) == dni_pory(baza) | {dzien}


def test_skrot_na_przelomie_roku_i_zmianie_czasu():
    p = rozpoznaj("co pon o 6:45")
    assert p.nastepna(datetime(2026, 12, 29, 12, tzinfo=UTC), W) == datetime(2027, 1, 4, 5, 45, tzinfo=UTC)
    assert p.nastepna(datetime(2027, 3, 23, 12, tzinfo=UTC), W) == datetime(2027, 3, 29, 4, 45, tzinfo=UTC)


@pytest.mark.parametrize(
    "slowa",
    [
        "dodaj sumę i wysyłaj w piątki",
        "wysyłaj w piątki, dodaj też sumę",
        "w piątki plus suma na końcu",
        "add the total and send on Fridays",
        "dodaj sumę w piątki",
        "wysyłaj w piątki i dodaj też sumę",
        "w piątki, bo też tak wolę",
        "wysyłaj w piątki i też sumę",
        "send it on Fridays and also the total",
    ],
)
def test_dokladanie_do_tresci_nie_dokłada_dnia(slowa):
    assert zmieniona(rozpoznaj("we wtorki o 9"), slowa) == rozpoznaj("w piątki o 9")


@pytest.mark.parametrize(
    "slowa, dni",
    [
        ("w piątki też", {4}),
        ("and on saturdays please", {5}),
        ("add Saturday and Sunday", {5, 6}),
        ("plus piątki i środy", {2, 4}),
        ("wysyłaj też w piątki", {4}),
        ("też wysyłaj w piątki", {4}),
        ("Fridays, too", {4}),
        ("also send it on Fridays", {4}),
        ("dodaj soboty do tego", {5}),
    ],
)
def test_slowo_dokladania_przy_dniu_doklada(slowa, dni):
    p = zmieniona(rozpoznaj("we wtorki o 9"), slowa)
    assert p is not None and dni_pory(p) == {1} | dni and p.godz == "9:00", p
