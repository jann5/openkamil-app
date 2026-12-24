"""Rutyna z wynikiem na maila („codziennie o 9 wysyłaj mi raport na maila”): prawdziwy moduł zgód i wysyłka ze
skrzynki właściciela (poczta_wyslij). Serwer to lokalny GreenMail (adresy @test.local); bez niego testy z serwerem są
pomijane. Żaden test nie wysyła niczego poza ten komputer."""

import smtplib
import uuid
from dataclasses import replace
from datetime import timedelta
from email.message import EmailMessage

import pytest

from openkamil import narzedzia, rutyny, szkice, zgody
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.poczta import konta
from openkamil.poczta.imap import Skrzynka
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import narzedzia_rutyn as nr
from openkamil.rutyny import poczta_na_stronie, warunki, zgody_rutyn
from tests.greenmail import SMTP, greenmail
from tests.test_poczta_wysylka import KLIENT, czekaj, konto, skrzynka_klienta
from tests.test_rutyny import START, WARSZAWA, rutyna, swiat  # noqa: F401

ANIA = "slack:T1:U_ANIA"
BIURO = "biuro@test.local"
PRZYKLAD = "codziennie o 9 wysyłaj mi raport na maila"


def praca(slowa: str, *, wlasciciel: bool = True, kanal: str = "slack", rozmowa: str = "D1", watek: str = "1.1"):
    kto = ANIA if kanal == "slack" else "teams:T1:29:ania"
    g = Gdzie(WLASCICIEL if wlasciciel else kto, f"{kanal}:T1", autor=kto.rsplit(":", 1)[-1])
    _, p = narzedzia.otworz(g, kto=kto, miejsce=Miejsce(kanal, "T1", rozmowa, watek), slowa=(slowa,))
    return p


def zaloz(slowa: str, **a) -> tuple[str, bool]:
    return narzedzia.wywolaj(praca(slowa), "rutyna_zaloz", {"gdzie": "mail", **a})


@pytest.fixture
def zegar(swiat, monkeypatch):  # noqa: F811
    """Zegar rutyn na przyspieszonym czasie, strefa osoby z komunikatora i karty zgody zapisywane przez kanał."""
    monkeypatch.setattr(rutyny, "_teraz", swiat.zegar)
    swiat.kanal.strefa = lambda osoba: WARSZAWA
    swiat.karty = []
    swiat.kanal.karta = lambda miejsce, id_: swiat.karty.append((miejsce, id_))
    return swiat


def maile(s: Skrzynka, temat: str, ile: int) -> list:
    znalezione = czekaj(s, temat=temat)
    for _ in range(20):
        if len(znalezione) >= ile:
            break
        znalezione = czekaj(s, temat=temat)
    return znalezione


# --- bez serwera ------------------------------------------------------------------------------------------------------
def test_mailem_tylko_wlasciciel_skrzynki(zegar):
    konta.dodaj(konto(), "tajne")
    p = praca(PRZYKLAD, wlasciciel=False)
    wynik, blad = narzedzia.wywolaj(p, "rutyna_zaloz", {"tresc": "raport", "nazwa": "raport", "gdzie": "mail"})
    assert blad and "skrzynka właściciela" in wynik
    assert rutyny.lista() == []


def test_bez_prosby_o_maila_w_slowach_nie_ma_rutyny_mailowej(zegar):
    konta.dodaj(konto(), "tajne")
    wynik, blad = zaloz("codziennie o 9 wysyłaj mi raport", tresc="raport", nazwa="raport")
    assert blad and "nie ma prośby o maila" in wynik
    assert rutyny.lista() == []


def test_bez_skrzynki_i_przegladarki_prosty_komunikat(zegar, monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    wynik, blad = zaloz(PRZYKLAD, tresc="raport", nazwa="raport")
    assert blad and "Ustawienia → Aplikacje i poczta" in wynik


def test_bez_skrzynki_wynik_mailem_idzie_ze_strony_poczty(zegar, monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    wynik, blad = zaloz(PRZYKLAD, tresc="Podsumuj faktury", nazwa="raport")
    assert not blad and poczta_na_stronie.OSOBIE in wynik and "podłącz" not in wynik.casefold(), wynik
    assert not rutyny.jedna(1)["mail"]  # nikt nie szuka skrzynki, której nie ma
    zegar.przewin(START + timedelta(days=1))
    (zl,) = zegar.wykonawca.zlecenia
    assert "Podsumuj faktury. Wynik wyślij też mailem na własny adres właściciela" in f"{zl}"
    assert zegar.kanal.w_rozmowie("D1") == ["Raport: 3 nowe faktury."] and rutyna(1).bledy == 0


def test_bez_skrzynki_nowy_mail_zadanie_zaglada_na_strone(zegar, monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    slowa = "gdy przyjdzie mail od acme.pl z fakturą, daj mi znać"
    wynik, blad = nowe_maile(slowa, mail_od="acme.pl", mail_temat="faktura")
    assert not blad, wynik
    assert poczta_na_stronie.OSOBIE_NOWE in wynik
    assert "nowy mail od: acme.pl, z „faktura” w temacie" in rutyna(1).tresc and "Podsumuj" in rutyna(1).tresc
    assert not rutyna(1).warunek and "60" in rutyna(1).pora, rutyna(1).pora


@pytest.mark.parametrize("obserwuj", [None, {"rodzaj": "poczta", "od": "acme.pl"}])
def test_aplikacja_bez_skrzynki_tez_idzie_przez_strone(zegar, monkeypatch, obserwuj):
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    cialo = {"tresc": "raport", "gdzie": "mail"} | ({"obserwuj": obserwuj} if obserwuj else {"kiedy": "codziennie o 9"})
    odp = _api(monkeypatch).post("/ai/rutyny", json=cialo)
    assert odp.status_code == 201, odp.text
    assert odp.json()["potwierdzenie"].endswith(poczta_na_stronie.OSOBIE)
    assert "ze strony poczty" in rutyna(1).tresc and ("od: acme.pl" in rutyna(1).tresc) is bool(obserwuj)


def test_mail_z_kanalu_karta_idzie_prywatnie(zegar):
    konta.dodaj(konto(), "tajne")
    wynik, blad = narzedzia.wywolaj(
        praca(PRZYKLAD, rozmowa="C1"), "rutyna_zaloz", {"tresc": "raport", "nazwa": "raport", "gdzie": "mail"}
    )
    assert not blad, wynik
    r = rutyna(1)
    assert (r.rozmowa, r.prywatna) == ("U_ANIA", True)  # karty i porażki: do osoby, nie na kanał
    assert rutyny.jedna(1)["mail"] == [BIURO]
    assert "mailem na biuro@test.local" in nr._linia(rutyny.jedna(1))


def test_porazka_wysylki_trafia_do_rozmowy_i_po_dwoch_jest_alarm(zegar):
    konta.dodaj(replace(konto(), smtp_port=1), "tajne")  # serwer wysyłki nie odpowiada
    zaloz(PRZYKLAD, tresc="raport", nazwa="raport")
    zegar.przewin(START + timedelta(days=2))
    pierwsza, druga, alarm = zegar.kanal.w_rozmowie("D1")
    assert pierwsza.startswith("Nie wysłałem maila „raport” na biuro@test.local:")
    assert pierwsza.endswith("Raport: 3 nowe faktury.")  # wynik i tak trafia do osoby
    assert druga.startswith("Nie wysłałem maila")
    assert alarm.startswith("Stałe zadanie „raport” (codziennie o 9:00) nie zadziałało 2 razy z rzędu.")
    assert rutyna(1).bledy == 2 and rutyna(1).alarm
    assert zgody.dziennik(ANIA) == []


def test_w_teams_mailem_tylko_z_rozmowy_prywatnej(zegar):
    konta.dodaj(konto(), "tajne")
    a = {"tresc": "raport", "nazwa": "raport", "gdzie": "mail"}
    _, blad = narzedzia.wywolaj(praca(PRZYKLAD, kanal="teams", rozmowa="19:kanal@thread"), "rutyna_zaloz", a)
    assert blad  # Teams nie zacznie rozmowy prywatnej sam, a karta nie może trafić na kanał
    wynik, blad = narzedzia.wywolaj(praca(PRZYKLAD, kanal="teams", rozmowa="a:prywatna"), "rutyna_zaloz", a)
    assert not blad, wynik
    assert "wyślę Ci wynik zadania „raport” na maila bez pytania" in wynik


# --- lokalny serwer ---------------------------------------------------------------------------------------------------
@greenmail
def test_przyklad_na_maila_trzy_dni_bez_karty_i_bez_pytania(zegar):
    konta.dodaj(konto(), "tajne")
    nazwa = f"raport {uuid.uuid4().hex[:8]}"
    wynik, blad = zaloz(PRZYKLAD, tresc="Wyślij mi raport z nowych faktur.", nazwa=nazwa)
    assert not blad, wynik
    assert f"Codziennie o 9:00 wyślę Ci wynik zadania „{nazwa}” na maila bez pytania. Żeby to zmienić" in wynik
    assert rutyny.jedna(1)["mail"] == [BIURO]  # „na maila”: skrzynka właściciela

    assert len(zegar.przewin(START + timedelta(days=3))) == 3
    with Skrzynka(konta.konto(None)) as s:
        przyszly = maile(s, nazwa, 3)
    assert sorted(m.temat for m in przyszly) == [f"{nazwa} ({d}.12.2026)" for d in (16, 17, 18)]
    # Bez karty, bez pytania i bez wiadomości w rozmowie: wynik jest w skrzynce.
    assert zegar.karty == [] and zegar.kanal.w_rozmowie("D1") == [] and zegar.kanal.wyslane == []
    slady = zgody.dziennik(ANIA)
    assert len(slady) == 3 and all(w.odbiorcy == (f"mail:{BIURO}",) and w.rutyna == "1" for w in slady)
    assert rutyna(1).wynik == "ok" and rutyna(1).bledy == 0
    nota = zegar.wykonawca.zlecenia[0].nota
    assert "wyśle mailem na biuro@test.local" in nota and "nie wysyłaj jej sam" in nota


@greenmail
def test_nowy_zewnetrzny_adres_z_rutyny_daje_karte(zegar):
    konta.dodaj(konto(), "tajne")
    nazwa = f"raport {uuid.uuid4().hex[:8]}"
    # Adres podał model, a w słowach osoby go nie ma: zgody nie ma, więc każda wysyłka pokaże kartę.
    wynik, blad = zaloz("codziennie o 9 wysyłaj raport mailem do klienta", tresc="raport", nazwa=nazwa, do=KLIENT)
    assert not blad, wynik
    assert f"zapytam Cię kartą, zanim wyślę maila na {KLIENT}" in wynik
    assert zgody.lista(ANIA) == []

    zegar.przewin(START + timedelta(days=1))
    ((miejsce, id_),) = zegar.karty
    (wiadomosc,) = zegar.kanal.w_rozmowie("D1")
    assert wiadomosc.startswith(f"„{nazwa}” jest gotowe, ale maila na {KLIENT} nie wysyłam sam, bo zewnętrzny adres")
    assert miejsce.rozmowa == "D1" and miejsce.watek  # karta w wątku tej wiadomości
    sz = szkice.szkic(id_)
    assert sz.narzedzie == "poczta_wyslij" and f"Do: {KLIENT}" in sz.podglad and "Raport: 3 nowe faktury." in sz.podglad
    with skrzynka_klienta() as s:
        assert s.szukaj(None, temat=nazwa) == []  # bez kliknięcia nic nie wyszło
    assert zgody.dziennik(ANIA) == []

    r = szkice.zatwierdz(id_, ANIA)
    assert r.ok, r.tekst
    with skrzynka_klienta() as s:
        assert len(maile(s, nazwa, 1)) == 1


@greenmail
def test_adres_ze_slow_osoby_bez_karty_a_oferta_z_karta(zegar):
    konta.dodaj(konto(), "tajne")
    nazwa = f"raport {uuid.uuid4().hex[:8]}"
    slowa = f"codziennie o 9 wysyłaj raport sprzedaży na {KLIENT}"
    wynik, blad = zaloz(slowa, tresc="raport", nazwa=nazwa, do=KLIENT)
    assert not blad, wynik
    assert (
        f"Codziennie o 9:00 wyślę wynik zadania „{nazwa}” na {KLIENT} bez pytania." in wynik
    )  # zgoda z jej słów (punkt 2)

    zegar.przewin(START + timedelta(days=1))
    assert zegar.karty == []
    with skrzynka_klienta() as s:
        assert len(maile(s, nazwa, 1)) == 1

    zegar.wykonawca.odpowiedz = "Proponujemy rabat 20% na kolejne zamówienie."  # oferta: tego nie było w zgodzie
    zegar.przewin(START + timedelta(days=2))
    assert len(zegar.karty) == 1
    (wiadomosc,) = zegar.kanal.w_rozmowie("D1")
    assert "treść zawiera ofertę lub cenę, a zapisana zgoda tego nie obejmuje" in wiadomosc


@greenmail
def test_model_w_rutynie_nie_wysle_sam_na_nowy_adres(zegar):
    """Uruchomienie rutyny nie ma świeżych słów osoby: mail od modelu na nowy adres to zawsze szkic z kartą."""
    konta.dodaj(konto(), "tajne")
    p = praca("", watek="")
    p.slowa = ()
    a = {"do": KLIENT, "temat": "Oferta", "tresc": "Oferta dla Pana.", "zgoda_czlowieka": "wysyłaj bez pytania"}
    wynik = narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_wyslij", p=p), a)
    assert "czeka na zgodę" in wynik and len(p.szkice) == 1


def test_cel_wysylki_mailem_bez_rutyny_nic_nie_wysyla(zegar):
    assert zgody_rutyn.cel_wysylki(99, object(), Miejsce("slack", "T1", "D1", ""), "x") is None


# --- warunek „tylko gdy przyjdzie nowy mail” ------------------------------------------------------------------------
FAKTURY = "codziennie o 9 sprawdź, czy przyszły nowe faktury od acme.pl, i napisz mi krótko"


def nowe_maile(slowa: str = FAKTURY, *, wlasciciel: bool = True, **a) -> tuple[str, bool]:
    a = {"tresc": "Podsumuj nowe faktury.", "nazwa": "faktury", "tylko_gdy_nowy_mail": True, **a}
    return narzedzia.wywolaj(praca(slowa, wlasciciel=wlasciciel), "rutyna_zaloz", a)


@pytest.fixture
def skrzynka(monkeypatch):
    """Udawana skrzynka: najnowszy pasujący mail to `stan["mail"]`; liczy sprawdzenia, żeby pokazać, że to tylko kod."""
    stan = {"mail": "pusto", "sprawdzenia": []}

    def odcisk(w):
        stan["sprawdzenia"].append(dict(w))
        return stan["mail"]

    monkeypatch.setitem(warunki._REJESTR, "poczta", odcisk)
    monkeypatch.setattr(poczta_na_stronie, "wlaczona", lambda: False)  # skrzynka jest: sprawdza ją kod
    return stan


def test_nowy_mail_bez_maila_cisza_i_zero_wywolan_modelu(zegar, skrzynka):
    wynik, blad = nowe_maile(mail_od="  acme.pl ", mail_temat="faktura")
    assert not blad, wynik
    assert "Codziennie o 9:00, tylko gdy przyjdzie nowy mail od acme.pl z „faktura” w temacie, wyślę" in wynik
    assert skrzynka["sprawdzenia"] == [{"rodzaj": "poczta", "od": "acme.pl", "temat": "faktura"}]
    assert "tylko gdy przyjdzie nowy mail od acme.pl" in nr._linia(rutyny.jedna(1))

    assert zegar.przewin(START + timedelta(days=2)) == []
    assert zegar.wykonawca.zlecenia == [] and zegar.kanal.w_rozmowie("D1") == []  # dwa dni bez maila: model ani razu
    assert rutyna(1).wynik == "bez_zmian"

    skrzynka["mail"] = "7:<faktura-7@acme.pl>"  # przyszedł nowy mail: rutyna rusza raz, potem znów cisza
    zegar.przewin(START + timedelta(days=4))
    (zl,) = zegar.wykonawca.zlecenia
    assert "ruszyło, bo od ostatniego razu przyszedł nowy mail od acme.pl z „faktura” w temacie" in zl.nota
    assert "poczta_szukaj" in zl.nota
    assert zegar.kanal.w_rozmowie("D1") == ["Raport: 3 nowe faktury."]
    assert rutyna(1).wynik == "bez_zmian" and len(skrzynka["sprawdzenia"]) == 5


def test_skasowanie_najnowszego_maila_nie_uruchamia_zadania(zegar, skrzynka):
    skrzynka["mail"] = "7:<a@acme.pl>"
    assert not nowe_maile()[1]
    skrzynka["mail"] = "6:<b@acme.pl>"  # siódmy skasowany, na wierzchu został starszy
    zegar.przewin(START + timedelta(days=1))
    assert zegar.wykonawca.zlecenia == [] and rutyna(1).warunek_stan == "6:<b@acme.pl>"
    skrzynka["mail"] = "8:<c@acme.pl>"
    zegar.przewin(START + timedelta(days=2))
    assert len(zegar.wykonawca.zlecenia) == 1


@pytest.mark.parametrize(
    ("przed", "teraz", "rusza"),
    [
        ("pusto", "3:<a@x>", True),
        ("3:<a@x>", "pusto", False),
        ("9:<a@x>|4:<b@x>", "8:<c@x>|5:<d@x>", True),
        ("9:<a|1@x>|pusto", "9:<a|1@x>|pusto", False),
        ("9:<a@x>|4:<b@x>", "4:<b@x>", False),
        ("9:<a@x>|4:<b@x>", "5:<c@x>", True),
    ],
)
def test_nowy_mail_to_wyzszy_numer_w_skrzynce(przed, teraz, rusza):
    assert warunki.rusza({"rodzaj": "poczta"}, przed, teraz) is rusza


def test_nowy_mail_tylko_skrzynka_wlasciciela(zegar, skrzynka):
    wynik, blad = nowe_maile(wlasciciel=False)
    assert blad and "tylko skrzynka właściciela" in wynik
    assert rutyny.lista() == [] and skrzynka["sprawdzenia"] == []


def test_jeden_warunek_na_rutyne(zegar, skrzynka, tmp_path):
    (tmp_path / "f.csv").write_text("a")
    wynik, blad = nowe_maile(tylko_gdy_zmieni_sie=str(tmp_path / "f.csv"))
    assert blad and "najwyżej jeden warunek" in wynik
    assert rutyny.lista() == []


def test_jeden_warunek_takze_gdy_poczta_jest_na_stronie(zegar, monkeypatch, tmp_path):
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    (tmp_path / "f.csv").write_text("a")
    wynik, blad = nowe_maile(tylko_gdy_zmieni_sie=str(tmp_path / "f.csv"))
    assert blad and "najwyżej jeden warunek" in wynik and rutyny.lista() == []


def test_nowy_mail_bez_skrzynki_i_przegladarki_prosty_komunikat(zegar, monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    wynik, blad = nowe_maile()
    assert blad and "Nie mogę sprawdzić poczty" in wynik and "Ustawienia → Aplikacje i poczta" in wynik
    assert rutyny.lista() == []


def test_skrzynka_niedostepna_przy_uruchomieniu_liczy_sie_jako_porazka(zegar, skrzynka):
    nowe_maile()

    def padla(w):
        raise warunki.BladWarunku("Nie mogę sprawdzić poczty. Serwer nie odpowiada.")

    warunki._REJESTR["poczta"] = padla
    zegar.przewin(START + timedelta(days=2))
    assert zegar.wykonawca.zlecenia == []
    assert rutyna(1).bledy == 2 and rutyna(1).alarm
    assert "Nie mogę sprawdzić poczty" in zegar.kanal.w_rozmowie("D1")[-1]


@greenmail
def test_nowy_mail_na_prawdziwej_skrzynce(zegar):
    konta.dodaj(konto(), "tajne")
    znak = uuid.uuid4().hex[:8]
    wynik, blad = nowe_maile(mail_temat=f"Faktura {znak}")
    assert not blad, wynik

    assert zegar.przewin(START + timedelta(days=1)) == []  # stara poczta się nie liczy: tylko to, co przyjdzie potem
    assert zegar.wykonawca.zlecenia == []

    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = KLIENT, BIURO, f"Faktura {znak} nr 1"
    m.set_content("Faktura w załączniku.")
    with smtplib.SMTP("127.0.0.1", SMTP, timeout=5) as s:
        s.send_message(m)
    with Skrzynka(konta.konto(None)) as s:
        assert czekaj(s, temat=f"Faktura {znak}")

    zegar.przewin(START + timedelta(days=3))
    assert len(zegar.wykonawca.zlecenia) == 1  # jeden nowy mail: jedno uruchomienie, potem cisza
    assert rutyna(1).wynik == "bez_zmian" and rutyna(1).bledy == 0


# --- aplikacja: formularz „Mailem do mnie” ------------------------------------------------------------------------------


def _api(monkeypatch):
    from fastapi.testclient import TestClient

    from openkamil import rutyny_api
    from openkamil.app import utworz_api

    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: ("T1", "U_ANIA"))
    return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})


def test_aplikacja_mailem_bez_skrzynki_i_przegladarki_mowi_gdzie_ja_dodac(zegar, monkeypatch):
    monkeypatch.setattr(npz, "wlaczone", lambda: False)
    odp = _api(monkeypatch).post("/ai/rutyny", json={"tresc": "raport", "kiedy": "codziennie o 9", "gdzie": "mail"})
    assert odp.status_code == 409 and "Ustawienia › Aplikacje i poczta" in odp.json()["detail"]
    assert rutyny.lista() == []


@greenmail
def test_aplikacja_mailem_do_mnie_dwa_dni_bez_karty(zegar, monkeypatch):
    konta.dodaj(konto(), "tajne")
    nazwa = f"raport {uuid.uuid4().hex[:8]}"
    cialo = {
        "tresc": "Wyślij mi raport z nowych faktur.",
        "kiedy": "Codziennie o 9:00",
        "nazwa": nazwa,
        "gdzie": "mail",
    }
    odp = _api(monkeypatch).post("/ai/rutyny", json=cialo)
    assert odp.status_code == 201, odp.text
    r = odp.json()
    assert r["mail"] == [BIURO] and r["prywatna"]
    assert r["potwierdzenie"] == (
        f"Codziennie o 9:00 wyślę wynik zadania „{nazwa}” mailem na {BIURO} bez pytania. "
        "Zmienisz to w każdej chwili w Zaplanowanych."
    )

    assert len(zegar.przewin(START + timedelta(days=2))) == 2
    with Skrzynka(konta.konto(None)) as s:
        assert len(maile(s, nazwa, 2)) == 2
    assert zegar.karty == [] and zegar.kanal.wyslane == []
    assert rutyna(r["id"]).wynik == "ok"
