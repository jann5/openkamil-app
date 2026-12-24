"""Wiedza z rozmów: model proponuje, kod pilnuje zakresu (nigdy szerzej niż krąg osób, które widziały wątek), cytatu,
liczb, źródła i limitu 25%. Przed wygaśnięciem surowego zapisu wątek trafia do pamięci; kasowanie tylko po sukcesie.
Dane fikcyjne Studia Przykład."""

import json
from datetime import UTC, datetime

import pytest

from openkamil import pamiec
from openkamil import pamiec_wyciaganie as pw
from openkamil.__main__ import migruj
from openkamil.db.polaczenie import sesja
from openkamil.pamiec import Gdzie, Zrodlo
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie

KANAL = Gdzie("slack:T1:UMARTA", "slack:T1", autor="UMARTA")
DM = Gdzie("slack:T1:UMARTA", "slack:T1", autor="UMARTA", prywatna=True)
ZAMKNIETA = Gdzie("slack:T1:UMARTA", "slack:T1", autor="UMARTA", widzowie=("slack:T1:UTOMEK",))
TOMEK = Gdzie("slack:T1:UTOMEK", "slack:T1", autor="UTOMEK")
TOMEK_DM = Gdzie("slack:T1:UTOMEK", "slack:T1", prywatna=True)
OLA_DM = Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True)

NOWE = (
    "[UTOMEK] Rozmawiałem z panią Ewą: Piekarnia Złoty Kłos od stycznia płaci przelewem w 21 dni.\n"
    "[UTOMEK] Projekt logo wyślę jej do 20 stycznia."
)
PLATNOSC = {
    "nie_zapamietywac": False,
    "rodzaj": "fakt",
    "tekst": "Piekarnia Złoty Kłos od stycznia płaci przelewem w 21 dni.",
    "temat": "Złoty Kłos / termin płatności",
    "encje": ["Piekarnia Złoty Kłos"],
    "cytat": "Piekarnia Złoty Kłos od stycznia płaci przelewem w 21 dni",
}
LOGO = {
    "nie_zapamietywac": False,
    "rodzaj": "ustalenie",
    "tekst": "Tomek wyśle pani Ewie z Piekarni Złoty Kłos projekt logo.",
    "kto": "Tomek",
    "termin": "2027-01-20",
    "cytat": "Projekt logo wyślę jej do 20 stycznia",
}


@pytest.fixture(autouse=True)
def baza():
    migruj()


def _model(*pozycje, zapis=None):
    def model(system, tresc):
        if zapis is not None:
            zapis.append((system, tresc))
        return "```json\n" + json.dumps({"wiedza": list(pozycje)}, ensure_ascii=False) + "\n```"

    return model


def _teksty(g):
    return {f.tekst for f in pamiec.fakty(g)}


def test_nowe_wiadomosci_to_te_po_ostatniej_odpowiedzi_kamila():
    historia = "[UANIA] stare ustalenie\n[Kamil] Gotowe.\n[UTOMEK] nowa wiadomość\n[Kamil] Zrobione.\n[UOLA] najnowsza"
    tlo, nowe = pw.nowe_wiadomosci(historia, "zrób notatkę", "UMARTA")
    assert tlo.endswith("[Kamil] Zrobione.") and "stare ustalenie" in tlo
    assert nowe == "[UOLA] najnowsza\n[UMARTA] zrób notatkę"
    assert pw.nowe_wiadomosci("", "Zapamiętaj adres", "UMARTA") == ("", "[UMARTA] Zapamiętaj adres")


@pytest.mark.parametrize(
    ("tekst", "oczekiwane"),
    [
        ("Piekarnia Złoty Kłos płaci przelewem w 21 dni", True),
        ("Ustaliłem z Ewą, że logo wyślę do piątku", True),
        ("Nowy mail do księgowej: ola@studio-przyklad.test", True),
        ("Od teraz raporty robimy w piątki rano", True),
        ("dzięki, super", False),
        ("Jaki mamy termin płatności z piekarnią?", False),
        ("zrób raport z 3 arkuszy", False),
        ("@Kamil hej, jak leci?", False),  # wzmianka to nie adres mailowy
    ],
)
def test_tani_filtr_przed_przebiegiem_modelu(tekst, oczekiwane):
    assert pw.warto(f"[UMARTA] {tekst}") is oczekiwane


def test_odpowiedz_modelu_to_json_z_lista_albo_przebieg_nieudany():
    (k,) = pw.parsuj('Oto wynik:\n```json\n{"wiedza": [' + json.dumps(LOGO, ensure_ascii=False) + "]}\n```")
    assert k.rodzaj == "ustalenie" and k.kto == "Tomek" and k.termin.year == 2027
    assert pw.parsuj('{"wiedza": []}') == []
    assert pw.parsuj("Nic tu nie ma.") is None
    assert pw.parsuj('{"inne": 1}') is None


def test_zakres_nigdy_szerszy_niz_krag_osob_ktore_widzialy_watek():
    for g, zakres in ((DM, "osoba"), (ZAMKNIETA, "ograniczony"), (KANAL, "zespol")):
        w = pw.zapisz(g, pw.parsuj(json.dumps({"wiedza": [PLATNOSC]})), nowe=NOWE)
        (f,) = w.zapisane
        assert f.zakres == zakres, g
    # Zamknięta rozmowa: widzą ją jej uczestnicy w prywatnej rozmowie, nie widzi Ola ani otwarty kanał.
    assert "ograniczony" in {f.zakres for f in pamiec.fakty(TOMEK_DM)}
    assert "ograniczony" not in {f.zakres for f in pamiec.fakty(OLA_DM)}
    assert "ograniczony" not in {f.zakres for f in pamiec.fakty(TOMEK)}  # otwarty kanał
    # Rozmowa prywatna z własnymi słowami „dla zespołu”: osoba sama poszerza zakres.
    pamiec.zapisz_fakt(KANAL, "porządek")  # inny fakt, żeby nie było duplikatu w zespole
    tekst = "Zapamiętaj to dla całego zespołu: Piekarnia Złoty Kłos od stycznia płaci przelewem w 21 dni"
    w = pw.zapisz(DM, pw.parsuj(json.dumps({"wiedza": [PLATNOSC]})), nowe=f"[UMARTA] {tekst}", slowa=(tekst,))
    assert w.zapisane[0].zakres == "zespol"


def test_bez_cytatu_z_nowych_wiadomosci_i_ze_zmyslona_liczba_nie_zapisuje():
    zmyslona = {**PLATNOSC, "tekst": "Piekarnia Złoty Kłos płaci przelewem w 45 dni."}
    bez_cytatu = {**PLATNOSC, "cytat": ""}
    z_tla = {**PLATNOSC, "cytat": "faktury wysyłamy do księgowej Oli", "tekst": "Faktury wysyłamy do księgowej Oli."}
    obcy = {**PLATNOSC, "rodzaj": "lekcja"}
    karta = {**PLATNOSC, "tekst": "Karta firmowa 4111 1111 1111 1111", "temat": None}
    w = pw.zapisz(
        KANAL,
        pw.parsuj(json.dumps({"wiedza": [zmyslona, bez_cytatu, z_tla, obcy, karta]})),
        nowe=NOWE,
        caly="[UOLA] faktury wysyłamy do księgowej Oli",
    )
    assert w.zapisane == []
    powody = " | ".join(p for _, p in w.odrzucone)
    assert "liczba" in powody and "brak cytatu" in powody and "nie ma w nowych" in powody and "rodzaj" in powody
    assert pamiec.fakty(KANAL) == []


def test_daty_wyliczone_z_rozmowy_wolno_a_zmyslonej_kwoty_nie():
    nowe = "[UMARTA] Ok, to ja wyślę im poprawioną ofertę do piątku. Od stycznia płacą w 30 dni."
    oferta = {
        "nie_zapamietywac": False,
        "rodzaj": "ustalenie",
        "tekst": "Marta wyśle poprawioną ofertę do 18 grudnia 2026 r.",
        "kto": "Marta",
        "termin": "2026-12-18",
        "cytat": "to ja wyślę im poprawioną ofertę do piątku",
    }
    platnosc = {
        "nie_zapamietywac": False,
        "tekst": "Od 1.01.2027 klient płaci w 30 dni.",
        "temat": "płatność",
        "cytat": "Od stycznia płacą w 30 dni",
    }
    kwota = {
        "nie_zapamietywac": False,
        "tekst": "Od stycznia 2027 klient płaci 2000 zł w 30 dni.",
        "temat": "kwota",
        "cytat": "płacą w 30 dni",
    }
    w = pw.zapisz(KANAL, pw.parsuj(json.dumps({"wiedza": [oferta, platnosc, kwota]})), nowe=nowe)
    assert [f.tekst for f in w.zapisane] == [oferta["tekst"], platnosc["tekst"]]
    assert w.odrzucone == [(kwota["tekst"], "liczba, której nie ma w rozmowie")]
    # Bez żadnego słowa o czasie w rozmowie data też jest zmyślona.
    w = pw.zapisz(
        KANAL,
        pw.parsuj(json.dumps({"wiedza": [{**oferta, "temat": "x"}]})),
        nowe="[UMARTA] Ok, to ja wyślę im poprawioną ofertę.",
    )
    assert w.zapisane == [] and "liczba" in w.odrzucone[0][1]


def test_ustalenie_z_terminem_i_zrodlem_z_cytatem():
    zrodlo = Zrodlo("slack", "C1/171.0")
    w = pw.wyciagnij(KANAL, _model(PLATNOSC, LOGO), tlo="", nowe=NOWE, zrodlo=zrodlo)
    assert w.ok and len(w.zapisane) == 2
    (u,) = pamiec.ustalenia(KANAL)
    assert u.kto_obiecal == "Tomek" and f"{u.termin:%Y-%m-%d}" == "2027-01-20"
    (z,) = pamiec.historia_faktu(KANAL, u.id)["zrodla"]
    assert z["kanal"] == "slack" and z["miejsce"] == "C1/171.0" and "Projekt logo wyślę jej" in z["opis"]


def test_ten_sam_temat_zastepuje_stary_fakt_i_obowiazuje_limit_25_procent():
    stary = pamiec.zapisz_fakt(
        KANAL, "Piekarnia Złoty Kłos płaci przelewem w 14 dni.", temat="Złoty Kłos / termin płatności"
    )
    zapis = []
    w = pw.wyciagnij(KANAL, _model(PLATNOSC, zapis=zapis), tlo="", nowe=NOWE)
    assert w.zapisane[0].zastapil == (stary.id,)
    assert pamiec.historia_faktu(KANAL, stary.id)["stan"] == pamiec.ZASTAPIONY
    # Model widzi pamięć z tematami, żeby mógł wskazać, co się zmieniło.
    assert "temat: zloty-klos/termin-platnosci" in zapis[0][1] and "Dziś jest" in zapis[0][1]
    # Limit: jeden przebieg nie przepisze większości pamięci.
    for i in range(4):
        pamiec.zapisz_fakt(KANAL, f"Klient numer {i} ma rabat {i}0%", temat=f"rabat {i}")
    zmiany = [
        {
            "nie_zapamietywac": False,
            "rodzaj": "fakt",
            "tekst": f"Klient numer {i} nie ma już rabatu",
            "temat": f"rabat {i}",
            "cytat": f"klient {i} bez rabatu",
        }
        for i in range(4)
    ]
    nowe = "\n".join(f"[UTOMEK] klient {i} bez rabatu" for i in range(4))
    w = pw.wyciagnij(KANAL, _model(*zmiany), tlo="", nowe=nowe)
    assert len(w.zapisane) == 3 and "limit 25%" in w.odrzucone[0][1]


OFERTA = {
    "nie_zapamietywac": False,
    "rodzaj": "ustalenie",
    "tekst": "Do pani Ewy z Piekarni Złoty Kłos ma pójść projekt logo.",
    "temat": "Złoty Kłos / logo",
    "cytat": "Projekt logo wyślę jej do 20 stycznia",
}
WYNIKI = [
    (OFERTA, "Projekt logo dla Piekarni Złoty Kłos jest u pani Ewy od rana.", "Złoty Kłos / logo"),
    (PLATNOSC, "Piekarnia Złoty Kłos podpisała aneks: płaci kartą.", "Złoty Kłos / termin płatności"),
]


@pytest.mark.parametrize(("ze_slow", "po_pracy", "temat"), WYNIKI, ids=["obietnica", "fakt"])
def test_slowa_sprzed_pracy_nie_cofaja_tego_co_zapisano_po_niej(ze_slow, po_pracy, temat):
    padly = datetime.now(UTC)
    jest = pamiec.zapisz_fakt(DM, po_pracy, "osoba", temat=temat)
    w = pw.wyciagnij(DM, _model(ze_slow), tlo="", nowe=NOWE, stan_na=padly)
    assert not w.zapisane and f"[{jest.id}]" in w.odrzucone[0][1]
    assert _teksty(DM) == {po_pracy}
    # Słowa nowsze od wpisu zmieniają go jak dotąd.
    w = pw.wyciagnij(DM, _model(ze_slow), tlo="", nowe=NOWE, stan_na=datetime.now(UTC))
    assert w.zapisane[0].zastapil == (jest.id,) and _teksty(DM) == {ze_slow["tekst"]}


def test_odhaczona_obietnica_nie_otwiera_sie_ze_starych_slow():
    padly = datetime.now(UTC)
    f = pamiec.zapisz_fakt(DM, "Tomek szykuje logo dla piekarni.", "osoba", rodzaj="ustalenie", temat=OFERTA["temat"])
    pamiec.oznacz_zrobione(DM, f.id)
    pw.wyciagnij(DM, _model(OFERTA), tlo="", nowe=NOWE, stan_na=padly)
    assert [(x.id, x.zrobione) for x in pamiec.fakty(DM)] == [(f.id, True)]


def test_zlecenie_dla_asystenta_to_nie_obietnica_a_kamil_z_firmy_moze_obiecac():
    dla_asystenta = {
        **LOGO,
        "tekst": "Kamil ma wysłać pani Ewie z Piekarni Złoty Kłos projekt logo.",
        "kto": "asystent",
    }
    w = pw.wyciagnij(KANAL, _model(dla_asystenta), tlo="", nowe=NOWE)
    assert not w.zapisane and "zlecenie dla Kamila" in w.odrzucone[0][1]
    w = pw.wyciagnij(KANAL, _model({**LOGO, "kto": "Kamil"}), tlo="", nowe=NOWE)
    assert w.zapisane[0].kto_obiecal == "Kamil"


def test_przed_wygasnieciem_stary_watek_nie_cofa_nowszej_wiedzy():
    m = Miejsce("slack", "T1", "C5", "1.0")
    _watek(m, WATEK)
    nowsze = "Piekarnia Złoty Kłos podpisała aneks: płaci kartą."
    pamiec.zapisz_fakt(KANAL, nowsze, temat=PLATNOSC["temat"])
    assert pw.przenies_przed_wygasnieciem(m, model=_model(PLATNOSC))
    assert _teksty(KANAL) == {nowsze}


def test_zla_odpowiedz_modelu_to_nieudany_przebieg():
    assert not pw.wyciagnij(KANAL, lambda s, t: "Nie umiem.", tlo="", nowe=NOWE).ok


def _watek(m: Miejsce, wiadomosci, *, zamkniety=False, prowadzi="UTOMEK"):
    with sesja() as s:
        if prowadzi:
            dziennik.prowadz(s, m, prowadzi, zamkniety=zamkniety)
        for i, (autor, tekst, od_kamila) in enumerate(wiadomosci):
            z = Zdarzenie(
                m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, f"{i}.0", autor, tekst, od_kamila=od_kamila
            )
            dziennik.dopisz(s, z, m.watek)


WATEK = [
    ("UTOMEK", "Rozmawiałem z panią Ewą: Piekarnia Złoty Kłos od stycznia płaci przelewem w 21 dni.", False),
    ("UKAMIL", "Zanotowałem.", True),
    ("UTOMEK", "Projekt logo wyślę jej do 20 stycznia.", False),
]


def test_przed_wygasnieciem_watku_wiedza_trafia_do_pamieci_zespolu():
    m = Miejsce("slack", "T1", "C1", "100.0")
    _watek(m, WATEK)
    zapis = []
    assert pw.przenies_przed_wygasnieciem(m, model=_model(PLATNOSC, LOGO, zapis=zapis)) is True
    ludzie, kamil = zapis[0][1].split("<odpowiedz_kamila>")
    assert "Zanotowałem" not in ludzie and "Zanotowałem" in kamil  # słowa Kamila to nie źródło wiedzy
    assert {f.zakres for f in pamiec.fakty(TOMEK)} == {"zespol"} and len(pamiec.fakty(TOMEK)) == 2
    (f,) = [f for f in pamiec.fakty(TOMEK) if f.rodzaj == "fakt"]
    assert pamiec.historia_faktu(TOMEK, f.id)["zrodla"][0]["miejsce"] == "C1/100.0"


def test_przed_wygasnieciem_zamknieta_i_prywatna_rozmowa_nie_trafiaja_do_zespolu():
    zamkniety = Miejsce("slack", "T1", "G1", "200.0")
    _watek(zamkniety, WATEK[:1], zamkniety=True)
    assert pw.przenies_przed_wygasnieciem(zamkniety, model=_model(PLATNOSC))
    prywatny = Miejsce("slack", "T1", "D1", "300.0")
    _watek(prywatny, WATEK[2:])
    assert pw.przenies_przed_wygasnieciem(prywatny, model=_model(LOGO))
    assert _teksty(KANAL) == set()  # otwarty kanał nie widzi ani jednego, ani drugiego
    assert any("21 dni" in t for t in _teksty(TOMEK_DM)) and any("logo" in t for t in _teksty(TOMEK_DM))
    assert _teksty(OLA_DM) == set()
    # Wątek bez osoby prowadzącej: nie wiadomo, kto go widział, więc tylko piszący w nim.
    nieznany = Miejsce("slack", "T1", "C9", "400.0")
    _watek(nieznany, [("UOLA", "Kurier Przykład Ekspres odbiera paczki o 15:00.", False)], prowadzi=None)
    kurier = {
        "nie_zapamietywac": False,
        "rodzaj": "fakt",
        "tekst": "Kurier Przykład Ekspres odbiera paczki o 15:00.",
        "cytat": "Kurier Przykład Ekspres odbiera paczki",
    }
    assert pw.przenies_przed_wygasnieciem(nieznany, model=_model(kurier))
    assert any("Kurier" in t for t in _teksty(OLA_DM)) and not any("Kurier" in t for t in _teksty(TOMEK_DM))


def test_przed_wygasnieciem_kasowanie_czeka_po_nieudanym_przebiegu():
    m = Miejsce("slack", "T1", "C1", "500.0")
    _watek(m, WATEK)

    def zajete(system, tresc):
        raise RuntimeError("konto zajęte")

    assert pw.przenies_przed_wygasnieciem(m, model=zajete) is False
    assert pw.przenies_przed_wygasnieciem(m, model=lambda s, t: "bez JSON-a") is False
    pusty = Miejsce("slack", "T1", "C1", "600.0")
    _watek(pusty, [("UKAMIL", "Gotowe.", True)])
    assert pw.przenies_przed_wygasnieciem(pusty, model=zajete) is True  # nic do przeniesienia, model niepotrzebny


def test_przed_wygasnieciem_czat_prywatny_w_teams_zostaje_prywatny():
    """Czat jeden na jeden w Teams nie zaczyna się od „D”: o prywatności mówi znacznik zamkniętej rozmowy w dzienniku."""
    m = Miejsce("teams", "T1", "a:1-czat", "a:1-czat")
    _watek(m, [("UTOMEK", "Projekt logo wyślę jej do 20 stycznia.", False)], zamkniety=True)
    assert pw.przenies_przed_wygasnieciem(m, model=_model(LOGO))
    tomek_teams = Gdzie("teams:T1:UTOMEK", "teams:T1", prywatna=True)
    assert {f.zakres for f in pamiec.fakty(tomek_teams)} == {"osoba"}
    assert _teksty(Gdzie("teams:T1:UINNY", "teams:T1", autor="UINNY")) == set()  # zespół tego nie widzi


def test_co_jest_na_prowadzonej_liscie_nie_idzie_drugi_raz_do_pamieci():
    """Lista się zmienia, więc model widzi jej wiersze jako już zapisane, a tylko te, które wolno czytać w tym miejscu."""
    from openkamil import listy

    kol = listy.kolumny([{"nazwa": "Klient"}, {"nazwa": "Kwota", "typ": "kwota"}])
    dm, kanal = Miejsce("slack", "T1", "D1", "1"), Miejsce("slack", "T1", "C1", "1")

    def lista(g, miejsce, nazwa, zakres, *wiersze):
        podane = listy.z_obiektow(kol, [{"Klient": k, "Kwota": n} for k, n in wiersze])
        listy.zaloz(g, miejsce, nazwa, kol, zakres=zakres, podane=podane)

    lista(KANAL, kanal, "Reklamacje", "zespol", ("Piekarnia Złoty Kłos", 230), ("Nowak", 17))
    lista(DM, dm, "Moje", "osoba", ("Złoty Kłos, zaległość", 990))
    lista(ZAMKNIETA, kanal, "Zarząd", "rozmowa", ("Piekarnia Złoty Kłos", 555))

    t = pw.wiadomosc(KANAL, "", NOWE, miejsce=Miejsce("slack", "T1", "C2", "1"))
    assert "„Reklamacje”: Klient: Piekarnia Złoty Kłos; Kwota: 230" in t
    assert "Nowak" not in t and "990" not in t and "555" not in t
    assert "990" in pw.wiadomosc(DM, "", NOWE, miejsce=dm)
    assert "555" in pw.wiadomosc(ZAMKNIETA, "", NOWE, miejsce=kanal)
    assert "<listy>" not in pw.wiadomosc(KANAL, "", "[UTOMEK] Drukarka stoi w magazynie numer 3.")
    # Wiedza spoza wiersza dalej trafia do pamięci.
    assert pw.wyciagnij(KANAL, _model(PLATNOSC), tlo="", nowe=NOWE, miejsce=kanal).zapisane


CSV = "od teraz w plikach csv z kosztami daty zawsze tak: 22.12.2026"
CSV_PREFERENCJA = {
    "nie_zapamietywac": False,
    "rodzaj": "preferencja",
    "tekst": "Osoba chce, aby w plikach CSV z kosztami daty były zawsze zapisywane w formacie 22.12.2026.",
    "temat": "csv / format dat",
    "cytat": CSV,
}


def _zasada_csv(g=DM):
    from openkamil import uczenie

    return uczenie.zapisz_lekcje(g, "Daty zapisywać w formacie DD.MM.RRRR, np. 22.12.2026.", kiedy="pliki CSV")


def test_zasada_zapisana_w_zleceniu_nie_wraca_drugi_raz_jako_preferencja():
    padly = datetime.now(UTC)
    zasada = _zasada_csv()
    zapis = []
    faktury = {
        **CSV_PREFERENCJA,
        "tekst": "Faktury zawsze najpierw do Oli.",
        "temat": "faktury",
        "cytat": "faktury do Oli",
    }
    nowe = f"[UMARTA] {CSV}, a faktury do Oli"
    w = pw.wyciagnij(DM, _model(CSV_PREFERENCJA, faktury, zapis=zapis), tlo="", nowe=nowe, stan_na=padly)
    assert "<zasady>" in zapis[0][1] and zasada.tekst in zapis[0][1]
    assert [f.tekst for f in w.zapisane] == [faktury["tekst"]]  # druga zasada z tej samej wiadomości zostaje
    assert f"[{zasada.id}]" in w.odrzucone[0][1]


def test_nowsze_slowa_i_inna_liczba_dalej_zmieniaja_zasade():
    padly = datetime.now(UTC)
    _zasada_csv()
    inna = {
        **CSV_PREFERENCJA,
        "tekst": "W plikach CSV daty zapisywać w formacie 2026-12-22, rozdzielone średnikiem 59.",
    }
    nowe = f"[UMARTA] {CSV}, średnik 59, 2026-12-22"
    assert pw.wyciagnij(DM, _model(inna), tlo="", nowe=nowe, stan_na=padly).zapisane
    assert pw.wyciagnij(DM, _model(CSV_PREFERENCJA), tlo="", nowe=nowe, stan_na=datetime.now(UTC)).zapisane


def test_wpis_z_tego_zlecenia_nie_wraca_pod_innym_tematem():
    """Zmieniona zasada miała dwa wpisy, bo model nadał drugiemu nowy temat."""
    stary = pamiec.zapisz_fakt(
        DM, "W tabelach zawsze kolumna „kto zapłacił”.", "osoba", rodzaj="preferencja", temat="a"
    )
    padly = datetime.now(UTC)
    pamiec.zmien_fakt(DM, stary.id, "W tabelach z wydatkami kolumna „kto zatwierdził” (zamiast „kto zapłacił”).")
    pamiec.zapisz_fakt(DM, "Ola dzwoni do Pensjonatu Zorza w czwartek.", "osoba", temat="b")
    nowe = (
        "[UMARTA] w tabelach z wydatkami kto zatwierdził zamiast kto zapłacił, Ola i Marek dzwonią do Zorzy w czwartek"
    )

    def kandydat(rodzaj, tekst, temat):
        return {"nie_zapamietywac": False, "rodzaj": rodzaj, "tekst": tekst, "temat": temat, "cytat": nowe[9:]}

    powtorki = (
        kandydat("preferencja", "W tabelach z wydatkami dawać kolumnę „kto zatwierdził” zamiast „kto zapłacił”.", "c"),
        kandydat("fakt", "Ola dzwoni do Pensjonatu Zorza w czwartek.", "d"),
    )
    nowosci = (
        kandydat("fakt", "Marek dzwoni do Pensjonatu Zorza w czwartek.", "e"),
        kandydat("preferencja", "Tabele z wydatkami zawsze wysyłać Markowi.", "f"),
    )
    w = pw.wyciagnij(DM, _model(*powtorki, *nowosci), tlo="", nowe=nowe, stan_na=padly)
    assert [f.tekst for f in w.zapisane] == [k["tekst"] for k in nowosci]
    assert [powod[:29] for _, powod in w.odrzucone] == ["już zapisane w tym zleceniu ["] * 2


def test_zasada_z_cudzej_rozmowy_prywatnej_nie_trafia_do_przebiegu():
    _zasada_csv(OLA_DM)
    assert "<zasady>" not in pw.wiadomosc(DM, "", f"[UMARTA] {CSV}")
    assert "<zasady>" not in pw.wiadomosc(KANAL, "", f"[UMARTA] {CSV}")


def test_w_rozmowie_prywatnej_model_nie_dostaje_numeru_konta():
    t = pw.wiadomosc(DM, "[UMARTA] wcześniej\n[Kamil] Gotowe.", f"[UMARTA] {CSV}")
    assert "UMARTA" not in t and t.count("[osoba]") == 2
    assert "[UTOMEK] Projekt" in pw.wiadomosc(KANAL, "", NOWE)  # na kanale trzeba wiedzieć, kto pisał
    obietnica = {**LOGO, "tekst": "[osoba] wyśle pani Ewie projekt logo.", "kto": "[osoba]"}
    f = pw.wyciagnij(DM, _model(obietnica), tlo="", nowe=NOWE).zapisane[0]
    assert (f.tekst, f.kto_obiecal) == ("Ta osoba wyśle pani Ewie projekt logo.", "ta osoba")


def test_model_widzi_wynik_pracy_ale_nie_bierze_z_niego_wiedzy():
    zapis = []
    wynik = "Gotowe: umowa dla firmy Demo Budowa w załączniku, kaucja 4 700 zł do sprawdzenia."
    z_wyniku = {
        "nie_zapamietywac": False,
        "rodzaj": "fakt",
        "tekst": "Demo Budowa ma kaucję 4 700 zł.",
        "cytat": "umowa dla firmy Demo Budowa, kaucja 4 700 zł",
    }
    zmyslona_liczba = {**PLATNOSC, "tekst": "Piekarnia Złoty Kłos ma kaucję 4 700 zł."}
    w = pw.wyciagnij(
        KANAL, _model(z_wyniku, zmyslona_liczba, PLATNOSC, zapis=zapis), tlo="", nowe=NOWE, odpowiedz=wynik
    )
    assert f"<odpowiedz_kamila>\n{wynik}\n</odpowiedz_kamila>" in zapis[0][1]
    assert [f.tekst for f in w.zapisane] == [PLATNOSC["tekst"]] and len(w.odrzucone) == 2
    assert "<odpowiedz_kamila>" not in pw.wiadomosc(KANAL, "", NOWE)
