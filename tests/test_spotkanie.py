"""spotkanie_przygotuj („przygotuj mnie na spotkanie”): które spotkanie, czego szukać i nic poza prywatną rozmową."""

# ruff: noqa: F811  (fixtury z innych testów)

import time

import pytest

from openkamil import narzedzia, spotkanie
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import pochodzenie
from tests.test_mac_apki import mac  # noqa: F401
from tests.test_o_kliencie import NAZWA, firma, praca  # noqa: F401
from tests.test_slack_szukaj import INNY

JA = {"nazwa": "Biuro", "adres": "biuro@firma.example", "stan": 2}
JAN = {"nazwa": "Jan Nowicki", "adres": "jan@demo.example", "stan": 2}
SALA = {"nazwa": "Sala 3", "adres": "sala3@firma.example", "stan": 2, "typ": 2}


def wydarzenie(id_, tytul, za_min, osoby=(), **inne):
    od = time.time() + za_min * 60
    return {
        "id": id_, "tytul": tytul, "od": od, "do": od + 3600, "caly_dzien": False, "miejsce": "", "notatki": "",
        "kalendarz": "Praca", "osoby": list(osoby), "powtarza": False, **inne,
    }  # fmt: skip


@pytest.fixture
def biuro(firma, mac):
    stan, _ = mac
    stan["wydarzenia"] = [wydarzenie("A", "Warunki na nowy rok", 40, [JA, JAN, SALA], miejsce="Biuro, Sala 3")]
    return stan


def przygotuj(p, **a):
    return narzedzia.wywolaj(p, "spotkanie_przygotuj", a)


def test_najblizsze_spotkanie_i_wszystko_o_firmie_uczestnika(biuro):
    biuro["wydarzenia"][0]["tytul"] = f"{NAZWA}: warunki"
    t, blad = przygotuj(praca())
    assert not blad, t
    assert f"## Spotkanie: {NAZWA}: warunki" in t and "miejsce: Biuro, Sala 3" in t
    assert "Jan Nowicki <jan@demo.example>: potwierdzone" in t and "biuro@firma.example>: osoba, która zleca" in t
    assert "sala3@" not in t  # sala to nie człowiek
    for co in ("płaci w 14 dni", "Temat: Zamówienie", "https://firma.slack.com/archives/C0OGOLNY/p", "umowa_TAJNE"):
        assert co in t, co
    assert "TAJNE cudzy" not in t  # kanał, na którym tej osoby nie ma


def test_firma_z_adresu_uczestnika_gdy_tytul_nic_nie_mowi(biuro):
    t, blad = przygotuj(praca())
    assert not blad, t
    assert "„demo.example”" in t and "Temat: Zamówienie" in t
    assert "„firma.example”" not in t  # własna firma jest w każdym mailu


@pytest.mark.parametrize("a", [{}, {"temat": NAZWA}])
def test_na_kanale_i_za_kogos_odmawia_i_mowi_gdzie(biuro, a):
    t, blad = przygotuj(praca("C0OGOLNY", prywatna=False), **a)
    assert blad and "prywatnej rozmowie" in t and "Warunki" not in t and "TAJNE" not in t
    p = praca()
    p.od_innej = f"slack:T1:{INNY}"
    t, blad = przygotuj(p, **a)
    assert blad and "TAJNE" not in t and "Warunki" not in t


def test_inna_osoba_nie_widzi_kalendarza_wlasciciela_ale_podaje_spotkanie_sama(biuro):
    p = praca("D2", osoba=f"slack:T1:{INNY}", kto=INNY)
    t, blad = przygotuj(p)
    assert blad and "temat, osoby i poczatek" in t and "Warunki" not in t and not biuro["skrypty"]
    t, blad = przygotuj(p, temat=NAZWA, osoby=["Jan <jan@demo.example>"], poczatek="jutro 10:00")
    assert not blad, t
    assert "kiedy: jutro 10:00" in t and "płaci w 14 dni" in t
    for obce in ("TAJNE dm", "TAJNE zarzad", "TAJNE osobiste", "TAJNE aplikacja", "TAJNE poczta", "umowa_TAJNE"):
        assert obce not in t, obce


def test_odwolane_odrzucone_i_calodniowe_nie_sa_najblizszym(biuro):
    nie = {**JA, "stan": 3}
    biuro["wydarzenia"] = [
        wydarzenie("O", "Odwołane", 10, stan=3),
        wydarzenie("N", "Odrzucone", 15, [nie, JAN]),
        wydarzenie("C", "Urlop Ani", 5, caly_dzien=True),
        wydarzenie("D", "Demo", 60, [JA, JAN]),
    ]
    t, blad = przygotuj(praca())
    assert not blad and "## Spotkanie: Demo" in t, t
    assert "Odwołane" not in t and "Odrzucone" not in t and "Urlop" not in t


def test_wskazane_slowem_albo_numerem_a_inne_tylko_wymienione(biuro):
    biuro["wydarzenia"] = [
        wydarzenie("A", "Budżet", 30),
        wydarzenie("B", "Demo oferta", 60 * 50, [JAN]),
        wydarzenie("C", "Demo umowa", 60 * 80, [JAN]),
    ]
    t, blad = przygotuj(praca(), szukaj="demo")
    assert not blad and "## Spotkanie: Demo oferta" in t and "Demo umowa (id: C#" in t and "Budżet" not in t
    id_ = t.split("Demo umowa (id: ")[1].split(")")[0]
    assert "## Spotkanie: Demo umowa" in przygotuj(praca(), id=id_)[0]
    t, blad = przygotuj(praca(), id="NIEMA#1")
    assert blad and "przesunięte, usunięte albo minęło" in t


def test_pusty_kalendarz_i_brak_zgody_mowia_co_dalej(biuro):
    biuro["wydarzenia"] = []
    t, blad = przygotuj(praca())
    assert blad and "nie ma żadnego spotkania" in t
    t, blad = przygotuj(praca(), szukaj="demo")
    assert blad and "podaj temat i osoby" in t
    biuro["kalendarz"] = 2
    t, blad = przygotuj(praca())
    assert blad and "Kalendarz" in t


def test_nic_o_spotkaniu_mowi_wprost(biuro):
    biuro["wydarzenia"] = [wydarzenie("Z", "Zebranie wspólnoty", 20)]
    t, blad = przygotuj(praca())
    assert not blad and "nic nie znalazłem" in t and "Nie zgaduj, kto będzie" in t


def test_adres_ze_wspolnej_skrzynki_szukany_w_calosci(biuro):
    w = {"tytul": "", "osoby": [JA, {"nazwa": "", "adres": "ola.k@gmail.com", "stan": 1}]}
    encja, nazwy, _ = spotkanie.czego_szukac(praca(), w, [], {"biuro@firma.example"})
    assert encja is None and nazwy == ["ola.k@gmail.com"]


def test_nadchodzace_pilnuje_okna(biuro):
    from datetime import UTC, datetime, timedelta

    biuro["wydarzenia"] = [wydarzenie("A", "a", -5), wydarzenie("B", "b", 10), wydarzenie("C", "c", 45)]
    teraz = datetime.now(UTC)
    assert [w["id"] for w in spotkanie.nadchodzace(teraz, teraz + timedelta(minutes=30))] == ["B"]
    biuro["kalendarz"] = 2
    with pytest.raises(BladPamieci):
        spotkanie.nadchodzace(teraz, teraz + timedelta(minutes=30))


def test_zrodla_wyniku_sa_znane_zasadom_wysylki(biuro):
    assert pochodzenie.z_narzedzia(praca(), "spotkanie_przygotuj", {}) >= {"kalendarz", "poczta", "prywatne"}


@pytest.mark.parametrize(
    ("tytul", "nazwy", "niepewne"),
    [
        ("Status", [], ["Status"]),
        ("1:1", [], []),
        ("Weekly Sync", [], ["Weekly", "Sync"]),
        ("Acme", [], ["Acme"]),
        ("Rozmowa z Acme o umowie", ["Acme"], ["Rozmowa", "umowie"]),
        ("Call z Nową Erą: umowa", ["Nową Erą"], ["Call", "umowa"]),
        ("Hurtownia Demo, warunki", ["Hurtownia Demo"], ["Hurtownia", "warunki"]),
        ("PZU: polisa floty", ["PZU"], ["polisa", "floty"]),
        ("Umowa PZU Życie na rok", ["PZU Życie"], ["Umowa", "rok"]),
        ("Umowa: Status prac", [], ["Umowa", "Status", "prac"]),
        ("Odbiór PO-2231 i eToro", ["PO-2231", "eToro"], ["Odbiór"]),
        ("", [], []),
    ],
)
def test_nazwa_z_tytulu_po_pisowni(tytul, nazwy, niepewne):
    assert spotkanie.z_tytulu(tytul) == (nazwy, niepewne)


def rozmowy(*teksty):
    from openkamil import rozmowy_aplikacji as ra

    ra.zapisz([ra.RozmowaApi(id=f"r{i}", dane={"id": f"r{i}", "tytul": "x", "msgs": [{"kto": "ty", "tekst": t}]})
               for i, t in enumerate(teksty)])  # fmt: skip


@pytest.mark.parametrize("tytul", ["Status", "Spotkanie", "Pizza", "1:1"])
def test_ogolny_tytul_nie_zbiera_obcych_spraw(biuro, tytul):
    rozmowy("Status: Pizza dla obcej firmy, spotkanie 1:1")
    biuro["wydarzenia"] = [wydarzenie("S", tytul, 20)]
    t, blad = przygotuj(praca())
    assert not blad and f"## Spotkanie: {tytul}" in t, t
    assert "obcej firmy" not in t and "Pizza w piątek" not in t and "Szukałem:" not in t
    assert "w polu tez" in t


def test_ogolny_tytul_nie_wypiera_firmy_uczestnika(biuro):
    biuro["wydarzenia"] = [wydarzenie("S", "Zamówienie", 20, [JA, {**JAN, "nazwa": ""}])]
    t, _ = przygotuj(praca())
    [szukane] = [x for x in t.splitlines() if x.startswith("Szukałem:")]
    assert "„demo.example”" in szukane and "Zamówienie" not in szukane
    assert "nie wiem, czy to nazwy: „Zamówienie”" in t


def test_nieznana_firma_z_tytulu_jest_znaleziona(biuro):
    rozmowy("Acme chce rabat 7%", "pogoda")
    biuro["wydarzenia"] = [wydarzenie("S", "Rozmowa z Acme o umowie", 20)]
    t, _ = przygotuj(praca())
    assert "„Acme”" in t and "rabat 7%" in t


def test_nazwa_podana_po_podpowiedzi_dziala(biuro):
    rozmowy("Acme chce rabat 7%")
    biuro["wydarzenia"] = [wydarzenie("S", "Acme", 20)]
    assert "nie wiem, czy to nazwy: „Acme”" in przygotuj(praca())[0]
    t, _ = przygotuj(praca(), tez=["Acme"])
    assert "rabat 7%" in t and "nie wiem, czy to nazwy" not in t


def test_slowo_z_bardzo_wielu_rozmow_nie_jest_nazwa(biuro):
    rozmowy(*[f"Zespół, sprawa {i}" for i in range(8)], "Acme rabat")
    w = {"tytul": "Rozmowa z Zespołem o Acme", "osoby": []}
    _, nazwy, niepewne = spotkanie.czego_szukac(praca(), w, [], set())
    assert "Acme" in nazwy and "Zespołem" not in nazwy and "Zespołem" in niepewne
