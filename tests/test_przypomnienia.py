"""Przypomnienia jednorazowe („przypomnij mi jutro o 10”, „za 10 minut”) i stałe zadania „W aplikacji”.

Przypomnienie to zaplanowane zadanie OpenKamila (nie `sleep` na komputerze): widać je w Zaplanowanych, da się je
odwołać, przeżywa restart i przychodzi tam, gdzie o nie proszono (wątek w Slacku albo zlecenie w aplikacji)."""

import urllib.error
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from openkamil import narzedzia, rutyny, rutyny_api, zgody
from openkamil.db import sesja
from openkamil.db.modele import WiadomoscAplikacji
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import aplikacja
from openkamil.rutyny.pora import termin
from openkamil.siec import bez_sieci as _bez_sieci
from tests.test_rutyny import START, WARSZAWA, rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

# START: śr 16.12.2026, 8:00 w Warszawie


@pytest.fixture
def aplik(zegar, monkeypatch):  # noqa: F811
    """Świat rutyn z „komunikatorem” aplikacji podłączonym do kolejki (jak w __main__), także po restarcie."""
    monkeypatch.setenv("TZ", WARSZAWA)
    uruchom = zegar.uruchom

    def z_aplikacja() -> None:
        uruchom()
        zegar.k.zarejestruj(Rozmowa(aplikacja.KanalAplikacji(), zegar.wykonawca))

    zegar.uruchom = z_aplikacja
    zegar.uruchom()
    return zegar


def w_aplikacji(slowa: str, zlecenie: str = "z1"):
    """Praca z okna aplikacji: bez miejsca w komunikatorze, z numerem zlecenia w aplikacji."""
    _, p = narzedzia.otworz(Gdzie(WLASCICIEL, "aplikacja"), slowa=(slowa,), aplikacja=zlecenie)
    return p


def wiadomosci() -> list[dict]:
    return aplikacja.nieodebrane()


# --- termin ze słów osoby ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slowa", "kiedy"),
    [
        ("przypomnij mi za 10 minut", datetime(2026, 12, 16, 8, 10)),
        ("przypomnij mi jutro o 10", datetime(2026, 12, 17, 10, 0)),
        ("w piątek o 9 daj znać", datetime(2026, 12, 18, 9, 0)),
        ("o 7:30 przypomnij", datetime(2026, 12, 17, 7, 30)),  # ta godzina dziś minęła: jutro
        ("o 21:15 przypomnij", datetime(2026, 12, 16, 21, 15)),
        ("pojutrze rano", datetime(2026, 12, 18, 9, 0)),
        ("5 stycznia o 8", datetime(2027, 1, 5, 8, 0)),
        ("za pół godziny", datetime(2026, 12, 16, 8, 30)),
    ],
)
def test_termin_ze_slow(slowa, kiedy):
    p = termin(slowa, START, WARSZAWA)
    assert p is not None and p.jednorazowa
    assert p.nastepna(START, WARSZAWA).astimezone(ZoneInfo(WARSZAWA)).replace(tzinfo=None) == kiedy


@pytest.mark.parametrize("slowa", ["przypomnij mi o spotkaniu", "dziś", "codziennie o 9", "15.12 o 10"])
def test_bez_terminu_albo_po_terminie_nic(slowa):
    assert termin(slowa, START, WARSZAWA) is None


# --- przypomnienie w Slacku: w tym samym wątku -------------------------------------------------------------------------


def test_przypomnienie_przychodzi_w_watku_slacka_bez_modelu(zegar):  # noqa: F811
    wynik, blad = wywolaj(
        praca("przypomnij mi za 10 minut o spotkaniu", rozmowa="C1", watek="5.5"),
        "przypomnienie_ustaw",
        tekst="spotkanie z Anią",
    )
    assert not blad, wynik
    assert "Ustawione przypomnienie nr 1" in wynik and "Zaplanowane" in wynik and "restart" in wynik
    (r,) = rutyny.lista()
    assert (r["kanal"], r["jednorazowe"], r["przypomnienie"], r["aktywna"]) == ("slack", True, True, True)
    assert r["kiedy"] == "w śr. 16.12 o 8:10"

    zegar.przewin(START + timedelta(minutes=5), co=timedelta(minutes=1))
    assert zegar.kanal.teksty("5.5") == []
    zegar.przewin(START + timedelta(hours=2), co=timedelta(minutes=1))
    assert zegar.kanal.teksty("5.5") == ["⏰ Przypomnienie: spotkanie z Anią"]  # raz, w wątku, w którym proszono
    assert zegar.wykonawca.zlecenia == []  # sam tekst: bez modelu AI
    (r,) = rutyny.lista()
    assert (r["aktywna"], r["zrobione"], r["nastepna"]) == (False, True, None)


def test_przypomnienie_przezywa_restart(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi jutro o 10 o fakturach"), "przypomnienie_ustaw", tekst="faktury")
    zegar.przewin(START + timedelta(hours=3))
    zegar.uruchom()  # aplikacja wyłączona i włączona: nowa kolejka i nowy zegar, ta sama baza
    zegar.przewin(START + timedelta(days=1, hours=1))  # czw 9:00 w Warszawie: jeszcze nie
    assert zegar.kanal.teksty("1.1") == []
    zegar.uruchom()
    zegar.przewin(START + timedelta(days=1, hours=3))
    assert zegar.kanal.teksty("1.1") == ["⏰ Przypomnienie: faktury"]


def test_przypomnienie_po_uspieniu_przychodzi_raz_ze_spoznieniem(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi o 9"), "przypomnienie_ustaw", tekst="telefon do banku")
    zegar.zegar.teraz = START + timedelta(hours=5)  # komputer spał od 8:00 do 13:00
    zegar.krok()
    (t,) = zegar.kanal.teksty("1.1")
    assert t.startswith("⏰ Przypomnienie: telefon do banku")
    assert "(Spóźnione: zaplanowane na 9:00, Kamil był wtedy wyłączony.)" in t
    assert "plany serwera" not in t  # bez sprzedaży serwerów przypomnienie o nich nie mówi
    zegar.przewin(START + timedelta(days=2))
    assert len(zegar.kanal.teksty("1.1")) == 1


def test_odwolane_przypomnienie_nie_przychodzi(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi za godzinę"), "przypomnienie_ustaw", tekst="przerwa")
    wynik, blad = wywolaj(praca("anuluj to przypomnienie"), "rutyna_zmien", akcja="usun")
    assert not blad, wynik
    zegar.przewin(START + timedelta(hours=3))
    assert zegar.kanal.wyslane == [] and rutyny.lista() == []


def test_nieudana_wysylka_wraca_za_chwile(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi za 10 minut"), "przypomnienie_ustaw", tekst="herbata")
    odpisz, proby = zegar.kanal.odpisz, []

    def raz_blad(*a, **kw):
        proby.append(1)
        if len(proby) == 1:
            raise ConnectionError("brak sieci")
        return odpisz(*a, **kw)

    zegar.kanal.odpisz = raz_blad
    zegar.przewin(START + timedelta(minutes=30), co=timedelta(minutes=1))
    assert zegar.kanal.teksty("1.1") == ["⏰ Przypomnienie: herbata"] and len(proby) == 2


def _bez_internetu(zegar, ile_prob=None):  # noqa: F811
    """Wysyłka do Slacka pada jak bez internetu, dopóki `siec` nie dostanie True."""
    odpisz, siec, proby = zegar.kanal.odpisz, [False], []

    def wyslij(*a, **kw):
        proby.append(1)
        if not siec[0]:
            raise urllib.error.URLError("brak sieci")
        return odpisz(*a, **kw)

    zegar.kanal.odpisz = wyslij
    return siec, proby


def test_dlugi_brak_internetu_nie_gubi_przypomnienia(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi za 10 minut"), "przypomnienie_ustaw", tekst="herbata")
    siec, proby = _bez_internetu(zegar)
    zegar.przewin(START + timedelta(hours=2), co=timedelta(minutes=1))
    assert zegar.kanal.teksty("1.1") == [] and len(proby) > 10
    zegar.uruchom()  # restart w trakcie przerwy: godzina z prośby nie może przepaść
    siec[0] = True
    zegar.przewin(START + timedelta(hours=4), co=timedelta(minutes=1))
    assert zegar.kanal.teksty("1.1") == [
        "⏰ Spóźnione przypomnienie z 8:10: herbata. Nie mogłem go wysłać wcześniej, bo komputer nie miał internetu."
    ]


def test_wylaczony_komputer_bez_sieci_po_starcie_nie_zrzuca_winy_na_internet(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi o 9"), "przypomnienie_ustaw", tekst="telefon do banku")
    siec, _ = _bez_internetu(zegar)
    zegar.zegar.teraz = START + timedelta(hours=5)  # komputer spał, po obudzeniu sieć jeszcze nie wstała
    zegar.krok()
    siec[0] = True
    zegar.przewin(START + timedelta(hours=6), co=timedelta(minutes=1))
    (t,) = zegar.kanal.teksty("1.1")
    assert "zaplanowane na 9:00, Kamil był wtedy wyłączony." in t and "internetu" not in t


def test_odmowa_komunikatora_po_kilku_probach_konczy_ponawianie(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi za 10 minut"), "przypomnienie_ustaw", tekst="herbata")
    proby = []

    def odmowa(*a, **kw):
        proby.append(1)
        raise RuntimeError("is_archived")

    zegar.kanal.odpisz = odmowa
    zegar.przewin(START + timedelta(hours=2), co=timedelta(minutes=1))
    assert len(proby) == 10


def test_brak_sieci_to_nie_odmowa_serwera():
    def rzucony(zly, owijka):
        try:
            try:
                raise zly
            except OSError:
                raise owijka from None
        except Exception as e:  # noqa: BLE001
            return e

    http = urllib.error.HTTPError("https://x", 403, "nie", None, None)
    brak = urllib.error.URLError("brak sieci")
    # Telegram i Discord owijają brak sieci własnym błędem; Slack i Teams oddają błąd urllib.
    assert _bez_sieci(brak) and _bez_sieci(rzucony(brak, RuntimeError("Nie mogę połączyć się")))
    assert not _bez_sieci(http) and not _bez_sieci(rzucony(http, RuntimeError("odmowa")))
    # Cisza po wysłaniu prośby: wiadomość mogła dojść, więc nie ponawiamy bez końca.
    assert not _bez_sieci(TimeoutError("timed out")) and not _bez_sieci(RuntimeError("is_archived"))


def test_przypomnienie_bez_terminu_albo_cykliczne_mowi_co_dalej(zegar):  # noqa: F811
    wynik, blad = wywolaj(praca("przypomnij mi o spotkaniu"), "przypomnienie_ustaw", tekst="spotkanie")
    assert blad and "Zapytaj ją jednym zdaniem, kiedy przypomnieć" in wynik and "przypomnienia_zaproponuj" in wynik
    wynik, blad = wywolaj(praca("przypominaj mi codziennie o 9"), "przypomnienie_ustaw", tekst="leki")
    assert blad and "rutyna_zaloz" in wynik
    wynik, blad = wywolaj(praca("jutro o 10 przygotuj raport"), "rutyna_zaloz", tresc="raport", nazwa="raport")
    assert blad and "przypomnienie_ustaw" in wynik
    assert rutyny.lista() == []


def test_klikniete_terminy_z_propozycji_ustawiaja_kazde_przypomnienie(zegar):  # noqa: F811
    """Terminy zaproponował Kamil (np. z umów), osoba kliknęła „Tak, …”: niczego nie przepisuje."""
    klik = praca("Tak, 21.01 o 9:00 i 26.02 o 9:00")
    for kiedy, tekst in (("2027-01-21 09:00", "ochrona"), ("2027-02-26 09:00", "internet")):
        wynik, blad = wywolaj(klik, "przypomnienie_ustaw", tekst=tekst, kiedy=kiedy)
        assert not blad, wynik
    assert len(rutyny.lista()) == 2


def test_jednorazowe_zadanie_z_modelem_rusza_raz(zegar):  # noqa: F811
    wynik, blad = wywolaj(
        praca("jutro o 9 sprawdź, czy klient odpisał"),
        "przypomnienie_ustaw",
        tekst="czy klient odpisał",
        zadanie="Sprawdź skrzynkę i napisz, czy klient odpisał.",
    )
    assert not blad, wynik
    zegar.przewin(START + timedelta(days=3))
    assert len(zegar.wykonawca.zlecenia) == 1
    assert zegar.wykonawca.zlecenia[0].tekst == "Sprawdź skrzynkę i napisz, czy klient odpisał."
    (r,) = rutyny.lista()
    assert r["zrobione"] and not r["przypomnienie"]


# --- wynik trafia tam, gdzie ustalono przy zakładaniu (kanał, wątek albo DM) -------------------------------------------


def test_stale_zadanie_z_kanalu_laduje_w_tym_kanale_a_model_wie_dokad(zegar):  # noqa: F811
    wynik, _ = wywolaj(
        praca("codziennie o 9 wrzucaj tu raport", rozmowa="C1"), "rutyna_zaloz", tresc="raport", nazwa="raport"
    )
    assert "na kanał bez pytania" in wynik
    zegar.przewin(START + timedelta(hours=2))
    assert zegar.kanal.w_rozmowie("C1") == ["Raport: 3 nowe faktury."]
    assert zegar.kanal.w_rozmowie("U_ANIA") == []  # nie do wiadomości prywatnej
    (zl,) = zegar.wykonawca.zlecenia
    # Model wie, że wynik sam pójdzie na ten kanał, i nie słyszy już „Twoja odpowiedź trafi do niej”.
    assert "na kanał <#C1>" in zl.nota and "nie wysyłaj jej osobno" in zl.nota
    assert "trafi do niej" not in zl.nota


@pytest.mark.parametrize("model_wybral", [None, "tutaj", "prywatnie"])
def test_miejsce_wyniku_ustala_kod_ze_slow_nie_model(zegar, model_wybral):  # noqa: F811
    """Krok 32 z testu: ten sam opis „na ten kanał”, a model raz daje kanał, raz DM. Wynik ląduje na kanale zawsze."""
    slowa = "codziennie o 20:45 wrzucaj na ten kanał krótkie podsumowanie dnia: kurs EUR i USD z NBP"
    a = {"tresc": "podsumowanie dnia", "nazwa": "podsumowanie dnia"} | ({"gdzie": model_wybral} if model_wybral else {})
    wynik, blad = wywolaj(praca(slowa, rozmowa="C1", watek="5.5"), "rutyna_zaloz", **a)
    assert not blad, wynik
    assert "na kanał bez pytania" in wynik
    assert ("nie „prywatnie”" in wynik) == (model_wybral == "prywatnie")  # model słyszy, że miejsce jest inne
    zegar.przewin(START + timedelta(days=1))
    assert zegar.kanal.w_rozmowie("C1") == ["Raport: 3 nowe faktury."]
    assert zegar.kanal.w_rozmowie("U_ANIA") == []


@pytest.mark.parametrize("model_wybral", ["tutaj", None])
def test_na_wyrazne_slowa_prywatnie_wynik_idzie_prywatnie(zegar, model_wybral):  # noqa: F811
    a = {"tresc": "raport", "nazwa": "raport"} | ({"gdzie": model_wybral} if model_wybral else {})
    wywolaj(praca("codziennie o 9 wysyłaj mi raport prywatnie", rozmowa="C1"), "rutyna_zaloz", **a)
    zegar.przewin(START + timedelta(hours=2))
    assert zegar.kanal.w_rozmowie("C1") == []
    assert zegar.kanal.w_rozmowie("U_ANIA") == ["Raport: 3 nowe faktury."]


@pytest.mark.parametrize("zadanie", [None, "Napisz przypomnienie o wezwaniu do zapłaty."])
def test_przypomnienie_z_watku_kanalu_wraca_do_watku_bez_wzgledu_na_wybor_modelu(zegar, zadanie):  # noqa: F811
    """Krok 33 z testu: „przypomnij mi tutaj za 8 minut” na kanale. Sam tekst albo zadanie dla modelu: ten sam wątek."""
    a = {"tekst": "wysłać Studiu Brzoza wezwanie do zapłaty"} | ({"zadanie": zadanie} if zadanie else {})
    slowa = "przypomnij mi tutaj za 8 minut, żebym wysłała Studiu Brzoza wezwanie do zapłaty"
    wynik, blad = wywolaj(praca(slowa, rozmowa="C1", watek="5.5"), "przypomnienie_ustaw", **a)
    assert not blad, wynik
    assert "w tym wątku" in wynik
    zegar.przewin(START + timedelta(hours=1), co=timedelta(minutes=1))
    (tekst,) = zegar.kanal.teksty("5.5")
    assert tekst == (
        "Raport: 3 nowe faktury." if zadanie else "⏰ Przypomnienie: wysłać Studiu Brzoza wezwanie do zapłaty"
    )
    assert zegar.kanal.w_rozmowie("U_ANIA") == [] and zegar.kanal.w_rozmowie("C1") == []


def test_stale_zadanie_z_watku_laduje_na_tym_kanale(zegar):  # noqa: F811
    wywolaj(
        praca("codziennie o 9 wrzucaj tu raport", rozmowa="C1", watek="5.5"),
        "rutyna_zaloz",
        tresc="raport",
        nazwa="raport",
    )
    zegar.przewin(START + timedelta(hours=2))
    # Codzienny wynik to nowy wpis na tym kanale (nie ginie w starym wątku) i nie idzie prywatnie.
    assert zegar.kanal.w_rozmowie("C1") == ["Raport: 3 nowe faktury."]
    assert zegar.kanal.w_rozmowie("U_ANIA") == []
    assert "na kanał <#C1> jako nowy wpis" in zegar.wykonawca.zlecenia[0].nota


def test_jednorazowe_zadanie_z_watku_kanalu_odpowiada_w_tym_watku(zegar):  # noqa: F811
    wynik, blad = wywolaj(
        praca("jutro o 9 wrzuć tu, czy klient odpisał", rozmowa="C1", watek="5.5"),
        "przypomnienie_ustaw",
        tekst="czy klient odpisał",
        zadanie="Sprawdź skrzynkę i napisz, czy klient odpisał.",
    )
    assert not blad, wynik
    zegar.przewin(START + timedelta(days=2))
    assert zegar.kanal.teksty("5.5") == ["Raport: 3 nowe faktury."]
    assert zegar.kanal.w_rozmowie("C1") == [] and zegar.kanal.w_rozmowie("U_ANIA") == []


def test_bez_zgody_na_kanal_potwierdzenie_mowi_prawde_o_miejscu(zegar, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zgody, "dla_rutyny", lambda *a, **k: None)  # w słowach osoby nie ma zgody na wpisy tutaj
    wynik, _ = wywolaj(praca("codziennie o 9 przygotuj raport", rozmowa="C1"), "rutyna_zaloz", tresc="r", nazwa="r")
    assert "na ten kanał nie wyślę go sam" in wynik and "prywatnej wiadomości" in wynik
    assert "wyślę raport na kanał" not in wynik
    wynik, _ = wywolaj(
        praca("jutro o 9 sprawdź, czy klient odpisał", rozmowa="C1", watek="5.5"),
        "przypomnienie_ustaw",
        tekst="klient",
        zadanie="Sprawdź skrzynkę.",
    )
    assert "prywatnej wiadomości, nie w tym wątku" in wynik


def test_w_uruchomieniu_stalego_zadania_slack_napisz_do_odbiorcy_wyniku_mowi_co_dalej(zegar):  # noqa: F811
    kto, kanal = "slack:T1:UANIA0001", "CKANAL001"
    wywolaj(
        praca("codziennie o 9 wrzucaj tu raport", kto=kto, rozmowa=kanal), "rutyna_zaloz", tresc="r", nazwa="raport"
    )
    (r,) = rutyny.lista()
    miejsce = Miejsce("slack", "T1", kanal, "")  # tak kolejka uruchamia stałe zadanie
    _, p = narzedzia.otworz(Gdzie(kto, "slack:T1"), kto=kto, miejsce=miejsce, rutyna=r["id"])
    for cel in ("<@UANIA0001>", f"<#{kanal}|ogolny>"):
        wynik, blad = wywolaj(p, "slack_napisz", kanal=cel, tekst="Raport: 3 nowe faktury.")
        assert blad, wynik
        assert f"nr {r['id']}" in wynik and f"<#{kanal}>" in wynik and "Nie wysyłaj go osobno" in wynik
    # Poza uruchomieniem stałego zadania to zwykłe narzędzie (karta zgody albo zgoda z wiadomości).
    _, zwykla = narzedzia.otworz(Gdzie(kto, "slack:T1"), kto=kto, miejsce=miejsce)
    wynik, _ = wywolaj(zwykla, "slack_napisz", kanal="<@UANIA0001>", tekst="hej")
    assert "stałego zadania" not in wynik


# --- bez Slacka: wszystko w aplikacji ----------------------------------------------------------------------------------


def test_przypomnienie_z_czatu_aplikacji_przychodzi_do_tego_zlecenia_i_przezywa_restart(aplik):
    wynik, blad = wywolaj(
        w_aplikacji("przypomnij mi za 10 minut o piekarniku", "z7"), "przypomnienie_ustaw", tekst="piekarnik"
    )
    assert not blad, wynik
    assert "tutaj w aplikacji, z powiadomieniem" in wynik
    (r,) = rutyny.lista()
    assert (r["kanal"], r["prywatna"]) == ("aplikacja", True)
    aplik.uruchom()  # restart przed terminem
    aplik.przewin(START + timedelta(minutes=30), co=timedelta(minutes=1))
    (w,) = wiadomosci()
    assert (w["zlecenie"], w["tekst"], w["tytul"]) == ("z7", "⏰ Przypomnienie: piekarnik", "Przypomnienie: piekarnik")
    assert aplik.kanal.wyslane == [] and aplik.kanal.nowe == []  # nic do Slacka


def test_wiadomosc_czeka_na_aplikacje_po_restarcie(aplik):
    from openkamil.app import utworz_api

    wywolaj(w_aplikacji("za 5 minut przypomnij mi o praniu", "z2"), "przypomnienie_ustaw", tekst="pranie")
    aplik.przewin(START + timedelta(minutes=10), co=timedelta(minutes=1))
    aplik.uruchom()  # aplikacja zamknięta przed odebraniem
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    (w,) = c.get("/ai/rutyny/wiadomosci").json()
    assert (w["zlecenie"], w["tekst"]) == ("z2", "⏰ Przypomnienie: pranie")
    obca = c.post("/ai/rutyny/wiadomosci/odebrane", json={"ids": [w["id"]]}, headers={"Origin": "https://zla.example"})
    assert obca.status_code == 403
    assert c.post("/ai/rutyny/wiadomosci/odebrane", json={"ids": [w["id"]]}).json() == {"odebrane": 1}
    assert c.get("/ai/rutyny/wiadomosci").json() == []


def test_stale_zadanie_z_czatu_aplikacji_bez_slacka(aplik):
    wynik, blad = wywolaj(
        w_aplikacji("codziennie o 7:45 podsumuj mi kalendarz"),
        "rutyna_zaloz",
        tresc="Podsumuj kalendarz.",
        nazwa="kalendarz",
    )
    assert not blad, wynik
    assert "Wynik pojawi się tutaj w aplikacji" in wynik
    aplik.przewin(START + timedelta(days=2))
    assert [w["tekst"] for w in wiadomosci()] == ["Raport: 3 nowe faktury."] * 2
    assert {w["tytul"] for w in wiadomosci()} == {"kalendarz"}
    wynik, blad = wywolaj(w_aplikacji("pokaż moje stałe zadania"), "rutyny_lista")
    assert not blad and "„kalendarz”" in wynik and "w aplikacji" in wynik


def test_formularz_bez_slacka_jednorazowo_i_dowolna_godzina(aplik, monkeypatch):
    from openkamil.app import utworz_api

    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: None)
    monkeypatch.setattr(rutyny, "_teraz", aplik.zegar)
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    odp = c.post("/ai/rutyny", json={"tresc": "Wyłącz piekarnik", "kiedy": "za 20 minut", "przypomnienie": True})
    assert odp.status_code == 201, odp.text
    r = odp.json()
    assert (r["kanal"], r["jednorazowe"], r["przypomnienie"]) == ("aplikacja", True, True)
    assert r["potwierdzenie"] == "W śr. 16.12 o 8:20 przypomnę tutaj w aplikacji, z powiadomieniem."
    aplik.przewin(START + timedelta(hours=1), co=timedelta(minutes=1))
    (w,) = wiadomosci()
    assert (w["zlecenie"], w["tekst"]) == (None, "⏰ Przypomnienie: Wyłącz piekarnik")  # nowe zlecenie w aplikacji
    zrobione = c.get("/ai/rutyny").json()[0]
    assert zrobione["zrobione"] and c.post(f"/ai/rutyny/{zrobione['id']}/wznow").status_code == 422


def test_zrobione_przypomnienia_znikaja_po_tygodniu(aplik):
    wywolaj(w_aplikacji("za 10 minut przypomnij"), "przypomnienie_ustaw", tekst="kawa")
    aplik.przewin(START + timedelta(hours=1))
    assert rutyny.lista()[0]["zrobione"]
    aplik.przewin(START + timedelta(days=8), co=timedelta(hours=2))
    assert rutyny.lista() == []
    with sesja() as s:  # wiadomość w aplikacji zostaje (to część zlecenia)
        assert s.query(WiadomoscAplikacji).count() == 1


def test_wynik_w_aplikacji_nie_potrzebuje_zgody(aplik):
    id_ = rutyny.zaloz(
        wlasciciel=aplikacja.WLASCICIEL,
        gdzie=rutyny.Gdzie(aplikacja.KANAL, "", aplikacja.ROZMOWA, True),
        tresc="raport",
        pora=termin("o 9", START, WARSZAWA),
        strefa=WARSZAWA,
        teraz=START,
    )
    aplik.przewin(START + timedelta(hours=2))
    (w,) = wiadomosci()
    assert (w["rutyna"], w["zlecenie"], w["tekst"]) == (id_, None, "Raport: 3 nowe faktury.")
    assert rutyna(id_).wynik == "ok"


def test_aplikacja_podlacza_sie_do_kolejki_bez_komunikatora(zegar):  # noqa: F811
    """Stopka „stałe zadania robi sam”: zadania „W aplikacji” mają swój kanał także bez Slacka i Teams."""
    assert zegar.k.rozmowa_kanalu(aplikacja.KANAL) is None
    aplikacja.zarejestruj()
    assert isinstance(zegar.k.rozmowa_kanalu(aplikacja.KANAL).kanal, aplikacja.KanalAplikacji)


def test_utc_w_wiadomosci(zegar):  # noqa: F811
    with sesja() as s:
        s.add(WiadomoscAplikacji(utworzono=datetime(2026, 12, 16, 8, tzinfo=UTC), tytul="", tekst="x", odebrana=False))
    (w,) = wiadomosci()
    assert w["utworzono"].endswith("+00:00")


def test_prosba_o_dm_innymi_slowami_nie_konczy_na_kanale(zegar):  # noqa: F811
    a = {"tresc": "raport", "nazwa": "raport", "gdzie": "prywatnie", "gdzie_slowa": "DM me the report"}
    wynik, blad = wywolaj(praca("DM me the report every day at 9", rozmowa="C1"), "rutyna_zaloz", **a)
    assert not blad and rutyna(1).prywatna, wynik
    # Słowa, których osoba nie napisała, niczego nie zmieniają: wynik zostaje na kanale, a model o tym słyszy.
    wynik, blad = wywolaj(praca("every day at 10 post the list here", rozmowa="C1"), "rutyna_zaloz", **a)
    assert not blad and not rutyna(2).prywatna and "gdzie_slowa" in wynik
