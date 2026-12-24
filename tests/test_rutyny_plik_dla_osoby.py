"""„Wyślij mi ten plik, gdy się zmieni” od osoby, która nie jest właścicielem (rutyny/plik_dla_osoby.py): jedna stała
zgoda właściciela na karcie, potem kod wysyła sam ten plik, bez modelu."""

import json
import os
from datetime import timedelta

import pytest
from slack_sdk.errors import SlackApiError
from sqlalchemy import select

from openkamil import config, dysk, kopia_danych, narzedzia, po_zgodzie, rutyny, szkice, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, WiadomoscAplikacji
from openkamil.jezyk_okna import po_angielsku, wynik_po_angielsku
from openkamil.kanaly import discord_lokalny, email_kanal, slack_wpis, teams, telegram_lokalny, zewnetrzne
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.rutyny import odbiorca_pliku
from tests.test_rutyny import START, swiat  # noqa: F401

SZEF = "slack:T1:U_SZEF"
NARZEDZIE = "rutyna_plik_dla_osoby"


class Slack:
    """Slack na niby w zakresie sprawdzania odbiorcy: konta, skład kanału i chwilowa awaria."""

    def __init__(self):
        self.konta: dict[str, dict] = {"U_SZEF": {}, "U_BOB": {}}  # pola nadpisujące zwykłe konto z firmy
        self.na_kanale = {"U_SZEF", "U_BOB"}
        self.awaria = False

    def users_info(self, user):
        if self.awaria:
            raise OSError("sieć")
        return {"user": {"id": user, "team_id": "T1", **self.konta.get(user, {})}}

    def users_list(self, **_):
        return {"members": [self.users_info(u)["user"] for u in self.konta]}

    def conversations_info(self, channel):
        return {"channel": {"id": channel, "is_ext_shared": False}}

    def conversations_members(self, **_):
        return {"members": sorted(self.na_kanale)}


@pytest.fixture
def mac(swiat, tmp_path, monkeypatch):  # noqa: F811
    """Świat rutyn z udostępnionym folderem właściciela; wysłane pliki zbiera komunikator na niby."""
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    monkeypatch.setattr(rutyny, "_teraz", swiat.zegar)
    root = tmp_path / "Dokumenty"
    root.mkdir()
    (root / "cennik.csv").write_text("a;1\n")
    (tmp_path / "prywatny.txt").write_text("sekret")
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(root)]))
    swiat.root = root
    swiat.pliki = []
    swiat.blad_pliku = None

    def wyslij_pliki(miejsce, pliki):
        if swiat.blad_pliku is None:
            swiat.pliki.append((miejsce.rozmowa, miejsce.watek, [(f.name, f.read_text()) for f in pliki]))
        return swiat.blad_pliku

    swiat.kanal.wyslij_pliki = wyslij_pliki
    swiat.slack = Slack()
    monkeypatch.setattr(slack_wpis, "klient", lambda _zespol: swiat.slack)
    monkeypatch.setattr(zewnetrzne, "_znani", {})
    return swiat


def prosba(*, od: str | None = "U_BOB", rozmowa: str = "D2"):
    """Zlecenie po zgodzie właściciela na prośbę innej osoby: jego konto, żadnych jego słów."""
    m = Miejsce("slack", "T1", rozmowa, "1.1")
    _, p = narzedzia.otworz(Gdzie(WLASCICIEL, "slack:T1"), kto=SZEF, miejsce=m)
    p.od_innej = od
    return p


def poproś(p, sciezka):
    return narzedzia.wywolaj(p, NARZEDZIE, {"sciezka": str(sciezka)})


def czekajace():
    return [s for s in szkice.czekajace(SZEF) if s.narzedzie == NARZEDZIE]


def zmien(f, tresc):
    f.write_text(tresc)
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def przesun(mac, minuty=20):
    mac.zegar.teraz += timedelta(minutes=minuty)
    return mac.krok()


def test_bez_klikniecia_nic_nie_rusza_a_po_nim_idzie_sam_plik_bez_modelu(mac):
    plik = mac.root / "cennik.csv"
    wynik, blad = poproś(prosba(), plik)
    assert not blad, wynik
    assert rutyny.lista() == []  # sama karta niczego nie zakłada
    (sz,) = czekajace()
    assert (
        dysk.po_ludzku(plik) in sz.podglad
        and str(plik) not in sz.podglad
        and "<@U_BOB>" in sz.podglad
        and "bez pytania" in sz.podglad
    )
    # Dla kogo i dokąd ustala kod; model podaje tylko ścieżkę, dopisanych argumentów narzędzie nie przyjmuje.
    assert narzedzia.wywolaj(prosba(), NARZEDZIE, {"sciezka": str(plik), "_dla": "U_EWA"})[1]
    assert (sz.argumenty["_dla"], sz.argumenty["_rozmowa"]) == ("U_BOB", "D2")

    szkice.zatwierdz(sz.id, SZEF)
    (r,) = rutyny.lista()
    assert r["kiedy"] == "co 15 minut"
    assert przesun(mac) == 0 and mac.pliki == []  # bez zmiany cisza

    zmien(plik, "a;2\n")
    przesun(mac)
    assert mac.pliki == [("D2", "1.1", [("cennik.csv", "a;2\n")])]
    assert mac.wykonawca.zlecenia == []  # zero wywołań modelu
    (slad,) = zgody.dziennik(SZEF)
    assert slad.odbiorcy == ("slack:T1:U_BOB",)
    przesun(mac)
    assert len(mac.pliki) == 1  # ta sama wersja nie idzie drugi raz


def test_nieudana_wysylka_wraca_za_kwadrans(mac):
    plik = mac.root / "cennik.csv"
    poproś(prosba(), plik)
    szkice.zatwierdz(czekajace()[0].id, SZEF)
    zmien(plik, "a;3\n")
    mac.blad_pliku = "usterka po mojej stronie"
    przesun(mac)
    assert mac.pliki == []
    mac.blad_pliku = None
    przesun(mac)
    assert [p[2] for p in mac.pliki] == [[("cennik.csv", "a;3\n")]]


def test_cofniete_udostepnienie_zatrzymuje_wysylke(mac):
    plik = mac.root / "cennik.csv"
    poproś(prosba(), plik)
    szkice.zatwierdz(czekajace()[0].id, SZEF)
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text("[]")
    zmien(plik, "a;4\n")
    przesun(mac)
    assert mac.pliki == []
    with sesja() as s:
        assert s.get(Rutyna, 1).wynik == "blad"


def test_tylko_udostepniony_plik_i_tylko_dla_zatwierdzonej_prosby(mac, tmp_path):
    for sciezka in (tmp_path / "prywatny.txt", mac.root, mac.root / "nie-ma.csv", mac.root / ".." / "prywatny.txt"):
        wynik, blad = poproś(prosba(), sciezka)
        assert blad, sciezka
    # Zwykłe zlecenie właściciela nie ma tego narzędzia: on zakłada stałe zadanie słowami.
    wynik, blad = poproś(prosba(od=None), mac.root / "cennik.csv")
    assert blad
    assert czekajace() == [] and rutyny.lista() == []
    # rutyna_zaloz przy prośbie innej osoby odsyła do karty i tak samo dla pliku, który jest, i którego nie ma.
    odpowiedzi = {
        narzedzia.wywolaj(prosba(), "rutyna_zaloz", {"tresc": "x", "nazwa": "x", "tylko_gdy_zmieni_sie": str(f)})
        for f in (mac.root / "cennik.csv", mac.root / "nie-ma.csv")
    }
    assert len(odpowiedzi) == 1 and NARZEDZIE in next(iter(odpowiedzi))[0]


def test_na_kanale_karta_mowi_ze_plik_zobacza_inni(mac):
    poproś(prosba(rozmowa="C1"), mac.root / "cennik.csv")
    (sz,) = czekajace()
    assert "zobaczą wszyscy" in sz.podglad


def test_start_bez_zmian_po_restarcie(mac):
    plik = mac.root / "cennik.csv"
    poproś(prosba(), plik)
    szkice.zatwierdz(czekajace()[0].id, SZEF)
    zmien(plik, "a;5\n")
    mac.uruchom()
    mac.zegar.teraz = START + timedelta(minutes=30)
    mac.krok()
    assert len(mac.pliki) == 1


def test_po_powrocie_do_kopii_danych_pliki_nie_ida_dopoki_wlasciciel_nie_wznowi(mac):
    """Kopia bazy może pamiętać wysyłanie, które właściciel już usunął, więc po powrocie do niej stoi."""
    plik = mac.root / "cennik.csv"
    poproś(prosba(), plik)
    szkice.zatwierdz(czekajace()[0].id, SZEF)
    kopia_danych._folder().mkdir(parents=True, exist_ok=True)
    kopia_danych._znacznik().write_text(json.dumps({"kopia": START.isoformat()}), encoding="utf-8")

    kopia_danych.po_przywroceniu()

    zmien(plik, "a;5\n")
    przesun(mac)
    assert mac.pliki == []
    with sesja() as s:
        (tekst,) = s.scalars(select(WiadomoscAplikacji.tekst)).all()
    assert "Wstrzymałem wysyłanie plików" in tekst and "cennik.csv" in tekst
    assert rutyny.wznow(1)
    przesun(mac)
    assert [w[2] for w in mac.pliki] == [[("cennik.csv", "a;5\n")]]


def zalozone(mac, rozmowa="D2"):
    """Plik po zgodzie właściciela, już zmieniony, więc następny krok powinien go wysłać."""
    plik = mac.root / "cennik.csv"
    wynik, blad = poproś(prosba(rozmowa=rozmowa), plik)
    assert not blad, wynik
    assert szkice.zatwierdz(czekajace()[0].id, SZEF).ok
    zmien(plik, "a;6\n")
    return plik


def stan():
    with sesja() as s:
        r = s.get(Rutyna, 1)
        return r.aktywna, r.wynik


def pisze(osoba, rozmowa, tekst):
    with sesja() as s:
        dziennik.dopisz(s, Zdarzenie("slack", "T1", rozmowa, "0.1", Rodzaj.WIADOMOSC, "0.1", osoba, tekst), "0.1")


def test_zdanie_pod_plikiem_i_powod_wstrzymania_sa_w_jezyku_osoby(mac, monkeypatch):
    pod_plikiem, prawdziwe = [], mac.kanal.odpisz
    monkeypatch.setattr(mac.kanal, "odpisz", lambda m, x, *a: (pod_plikiem.append(x), prawdziwe(m, x, *a))[1])
    pisze("U_BOB", "D2", "Please send me this price list whenever it changes, thank you.")
    pisze("U_SZEF", "U_SZEF", "Can you check what is on my calendar for tomorrow, please?")
    plik = zalozone(mac)
    przesun(mac)
    assert len(mac.pliki) == 1
    assert pod_plikiem == ["The file “cennik.csv” has changed. The current version is above."]
    mac.slack.konta.update(U_BOB={"deleted": True})
    zmien(plik, "a;7\n")
    przesun(mac)
    (tekst,) = mac.kanal.w_rozmowie("U_SZEF")
    assert "I paused sending the file “cennik.csv” to <@U_BOB>" in tekst and "no longer has an active account" in tekst


@pytest.mark.parametrize(
    ("rozmowa", "zmiana", "powod"),
    [
        ("D2", lambda s: s.konta.update(U_BOB={"deleted": True}), "nie ma już aktywnego konta"),
        ("D2", lambda s: s.konta.update(U_BOB={"is_restricted": True}), "nie ma już aktywnego konta"),
        ("C1", lambda s: s.na_kanale.discard("U_BOB"), "nie ma już na tym kanale"),
        ("C1", lambda s: (s.na_kanale.add("U_GOSC"), s.konta.update(U_GOSC={"is_restricted": True})), "spoza Twojej"),
    ],
    ids=["wylaczone-konto", "zostal-gosciem", "usuniety-z-kanalu", "gosc-na-kanale"],
)
def test_gdy_odbiorca_lub_rozmowa_juz_nie_pasuje_zadanie_staje_i_wlasciciel_dostaje_powod_raz(
    mac, rozmowa, zmiana, powod
):
    plik = zalozone(mac, rozmowa)
    zmiana(mac.slack)
    przesun(mac)
    assert mac.pliki == [] and stan() == (False, "blad")
    zmien(plik, "a;7\n")
    przesun(mac)
    (tekst,) = mac.kanal.w_rozmowie("U_SZEF")
    assert powod in tekst and "cennik.csv" in tekst and "<@U_BOB>" in tekst
    assert mac.pliki == [] and mac.kanal.w_rozmowie(rozmowa) == []


def test_bez_uprawnienia_slacka_mowi_gdzie_poprosic_a_nie_zeby_wznowic(mac, monkeypatch):
    zalozone(mac, "C1")

    def odmowa(**_):
        raise SlackApiError("x", {"ok": False, "error": "missing_scope", "needed": "mpim:read"})

    monkeypatch.setattr(mac.slack, "conversations_members", odmowa)
    przesun(mac)
    (tekst,) = mac.kanal.w_rozmowie("U_SZEF")
    assert mac.pliki == [] and stan() == (False, "blad")
    assert tekst.endswith("albo na kanale. Niech tam poprosi. To zadanie możesz usunąć w Zaplanowanych.")
    assert "wznów" not in tekst and "jeszcze raz" not in tekst
    en = po_angielsku(tekst)
    assert en.startswith("I paused sending the file “cennik.csv” to <@U_BOB>. Reason: Slack") and "Niech" not in en
    wynik, blad = poproś(prosba(rozmowa="C1"), mac.root / "cennik.csv")
    assert blad and "Niech tam poprosi." in wynik
    nie = wynik_po_angielsku(f"Nie założyłem tego wysyłania: {odbiorca_pliku.BEZ_UPRAWNIENIA}.")
    assert nie.startswith("I didn’t set up this sending: Slack") and nie.endswith("They should ask there.")
    assert not poproś(prosba(), mac.root / "cennik.csv")[1]  # prywatnie działa mimo braku uprawnienia


def test_chwilowy_blad_sieci_nie_wstrzymuje_tylko_ponawia_za_kwadrans(mac):
    zalozone(mac)
    mac.slack.awaria = True
    przesun(mac)
    assert mac.pliki == [] and stan() == (True, "blad")
    mac.slack.awaria = False
    przesun(mac)
    assert [w[2] for w in mac.pliki] == [[("cennik.csv", "a;6\n")]] and stan() == (True, "ok")


@pytest.mark.parametrize("usun", [False, True], ids=["wstrzymane", "usuniete"])
@pytest.mark.parametrize("restart", [False, True], ids=["od-razu", "po-restarcie"])
def test_wstrzymane_i_usuniete_zadanie_nie_wysyla(mac, usun, restart):
    zalozone(mac)
    assert (rutyny.usun if usun else rutyny.wstrzymaj)(1)
    if restart:
        mac.uruchom()
    przesun(mac)
    assert mac.pliki == []


def test_wstrzymaj_klikniete_w_trakcie_sprawdzania_zatrzymuje_wysylke(mac):
    zalozone(mac)
    users_info = mac.slack.users_info

    def users_info_z_kliknieciem(user):
        rutyny.wstrzymaj(1)
        return users_info(user)

    mac.slack.users_info = users_info_z_kliknieciem
    przesun(mac)
    assert mac.pliki == []


def test_plik_podmieniony_na_dowiazanie_po_zgodzie_nie_wychodzi(mac, tmp_path):
    plik = zalozone(mac)
    plik.unlink()
    plik.symlink_to(tmp_path / "prywatny.txt")
    przesun(mac)
    assert mac.pliki == [] and stan()[1] == "blad"


def test_po_powrocie_z_innej_karty_na_karcie_jest_prawdziwa_osoba_a_bez_niej_nie_ma_narzedzia(mac):
    plik = mac.root / "cennik.csv"
    wynik, blad = poproś(prosba(od=po_zgodzie.INNA_OSOBA), plik)
    assert blad and czekajace() == [], wynik


def test_w_teams_karta_podaje_imie_a_kanalu_nie_da_sie_sprawdzic(mac, monkeypatch):
    class Teams:
        def obcy(self, _rozmowa, _zespol):
            return False

        def nazwa_osoby(self, osoba):
            return {"29:bob": "Bob Kowalski"}.get(osoba)

    monkeypatch.setattr(teams, "aktywny_kanal", Teams)
    plik = mac.root / "cennik.csv"
    for rozmowa, od in (("a:bob", "29:bob"), ("19:kanal", "29:bob"), ("a:kto", "29:kto")):
        m = Miejsce("teams", "T1", rozmowa, "1")
        _, p = narzedzia.otworz(Gdzie(WLASCICIEL, "teams:T1"), kto="teams:T1:29:szef", miejsce=m)
        p.od_innej = od
        wynik, blad = poproś(p, plik)
        assert blad == (rozmowa == "19:kanal"), wynik
    karty = [s.podglad for s in szkice.czekajace("teams:T1:29:szef")]
    assert any("Dla: Bob Kowalski" in k for k in karty)
    assert any("imienia nie znam" in k for k in karty)


@pytest.mark.parametrize(
    ("modul", "klasa", "kanal", "rozmowa"),
    [
        (telegram_lokalny, "TelegramNaKomputerze", "telegram", "-100"),
        (discord_lokalny, "DiscordNaKomputerze", "discord", "700"),
    ],
    ids=["telegram", "discord"],
)
def test_telegram_i_discord_pytaja_o_te_sama_liste_dostepu(mac, monkeypatch, modul, klasa, kanal, rozmowa):
    k = getattr(modul, klasa)(config.ustawienia(), mac.wykonawca, "http://127.0.0.1:1", uruchom=lambda f: f())
    monkeypatch.setattr(modul, "menedzer", lambda: k)
    m = Miejsce(kanal, "", rozmowa, "1")
    with pytest.raises(odbiorca_pliku.Niewiadomo):  # niepodłączony: nie wiadomo, więc spróbujemy później
        odbiorca_pliku.odmowa(m, "5")
    k.odbiera = True
    k._dane.update(grupy={"-100": "Biuro"}, osoby={"-100": ["5"]})
    assert odbiorca_pliku.odmowa(m, "5") is None
    k._dane["osoby"] = {}  # wyszedł z grupy albo serwer usunął Kamila
    assert odbiorca_pliku.odmowa(m, "5") == odbiorca_pliku.BEZ_DOSTEPU


def test_poczta_pyta_o_liste_adresow(mac, monkeypatch):
    class Poczta:
        dozwolone = {"bob@firma.pl"}

        def ustawienia(self):
            return email_kanal.UstawieniaEmail(wlaczony=True)

        def wolno_pisac_do(self, adres):
            return adres in self.dozwolone

    monkeypatch.setattr(email_kanal, "email_kanal", Poczta)
    m = Miejsce("email", "", "bob@firma.pl", "1")
    assert odbiorca_pliku.odmowa(m, "bob@firma.pl") is None
    assert odbiorca_pliku.odmowa(m, "ktos@obcy.pl") == odbiorca_pliku.BEZ_DOSTEPU
