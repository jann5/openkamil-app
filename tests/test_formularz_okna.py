"""Formularz w rozmowie w aplikacji i na telefonie: dane trafiają do pracy, która trwa, albo same ją wznawiają."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import (
    formularz,
    formularze_api,
    formularze_okna,
    karty_po_restarcie,
    narzedzia,
    pliki_zlecen,
    polecenia,
    pytania,
    rozmowy_aplikacji,
    telefon_api,
    uwaga,
    wykonawca,
)
from openkamil import kolejka as kol
from openkamil.__main__ import migruj
from openkamil.ai import api
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, ZlecenieWKolejce
from openkamil.jezyk_okna import JezykOkna
from openkamil.pamiec import Gdzie
from openkamil.przerwanie import Przerwanie
from openkamil.pytania import Wznowienie
from openkamil.rozmowa import Rozmowa
from openkamil.rutyny import aplikacja
from openkamil.wykonawca import Wynik

from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401

H = {"X-OpenKamil": "1"}
POLA = [
    {"etykieta": "Nazwa firmy klienta", "propozycja": "Lipa Sp. z o.o."},
    {"etykieta": "Podpisanie", "rodzaj": "data"},
    {"etykieta": "Forma", "rodzaj": "wybor", "opcje": ["Najem", "Dzierżawa"], "propozycja": "Najem"},
]
PROSBA = "przygotuj umowę najmu dla Lipy"


class Kamil:
    """Zamiast modelu: pyta formularzem i zapisuje, z czym zaczęła się każda praca."""

    def __init__(self, tmp_path):
        self.prace: list[dict] = []
        self.pola: list[dict] | None = POLA
        self.tmp = tmp_path
        self.czeka = threading.Event()  # druga część pracy, która od danych nie zależy
        self.czeka.set()
        self.pyta = threading.Event()
        self.w_trakcie: list[str] = []
        self.slowa_w_trakcie: list[str] = []
        self.odpowiedz_narzedzia = ("", False)
        self.wyjatek: Exception | None = None
        self.przerwanie: Przerwanie | None = None

    def __call__(self, tekst, historia, _kontekst=None, _u=None, _katalog=None, **k):
        self.prace.append({"tekst": tekst, "historia": historia, **k})
        st = k["sterowanie"]
        if k.get("wznowienie") is not None or "Dane z Twojego formularza" in tekst or self.pola is None:
            return Wynik("Umowa gotowa.", "claude")
        token, p = narzedzia.otworz(
            Gdzie("wlasciciel", None, autor="wlasciciel"), aplikacja=k["aplikacja"], slowa=k["slowa"], bramka=st
        )
        try:
            argumenty = {"tytul": "Dane do umowy", "pola": self.pola}
            self.odpowiedz_narzedzia = narzedzia.wywolaj(
                p, "narzedzia_wywolaj", {"nazwa": "formularz_zadaj", "argumenty": argumenty}
            )
            self.pyta.set()
            if self.wyjatek is not None:
                raise self.wyjatek
            assert self.czeka.wait(10)
            for d in st.do_tury():
                self.w_trakcie.append(str(d))
                self.slowa_w_trakcie.append(d.slowa)
            st.po_turze(True)
            ids = tuple(a.id for a in pytania.czekajace([*p.pytania, *p.formularze]))
            for i in ids:
                pytania.ankieta(i).wznowienie = Wznowienie("claude", "sesja-1", self.tmp)
            return Wynik("Czekam na dane.", "claude", pytania=ids, przerwanie=self.przerwanie)
        finally:
            narzedzia.zamknij(token)


@pytest.fixture
def okno(kolejka, monkeypatch, tmp_path):  # noqa: F811
    kamil = Kamil(tmp_path)
    monkeypatch.setattr(wykonawca, "wykonaj_tekst", kamil)
    monkeypatch.setattr(aplikacja, "_formularze", {})
    k = kolejka()
    k.zarejestruj(Rozmowa(aplikacja.KanalAplikacji(), lambda zl: "ok"))
    a = FastAPI()
    for r in (api.router, formularze_api.router, rozmowy_aplikacji.router):
        a.include_router(r)
    a.add_middleware(JezykOkna)
    c = TestClient(a, base_url="http://localhost", client=("127.0.0.1", 1), headers=H)
    yield c, kamil, k
    kamil.czeka.set()
    formularze_okna.zapomnij()
    for x in list(pytania._ankiety.values()):  # noqa: SLF001
        pytania.wycofaj(x.id)


def rozmowa(zid: str, *msgs: dict) -> None:
    rozmowy_aplikacji.dopisz_zlecenie(zid, {"tytul": "Umowa", "msgs": list(msgs)})


def zlec(c, zid: str, tekst: str = PROSBA, nr: int = 1, **k) -> dict:
    rozmowa(zid, {"id": nr, "kto": "ty", "tekst": tekst}, {"id": nr + 1, "kto": "pracuje", "tekst": ""})
    r = c.post("/ai/zlecenie", json={"tekst": tekst, "zlecenie": zid, "odpowiedz": nr + 1, **k})
    assert r.status_code == 200, r.text
    return r.json()


def w_tle(c, zid: str) -> tuple[threading.Thread, dict]:
    wynik: dict = {}
    t = threading.Thread(target=lambda: wynik.update(zlec(c, zid)))
    t.start()
    return t, wynik


def msgs(zid: str) -> list[dict]:
    return rozmowy_aplikacji.wiadomosci(zid)


def wiersze(zid: str) -> list[tuple[str, dict]]:
    with sesja() as s:
        return [(w.stan, json.loads(w.dane)) for w in s.query(ZlecenieWKolejce).filter_by(rozmowa=zid).all()]


# --- po końcu pracy -----------------------------------------------------------------------------------------------------
def test_formularz_pod_wynikiem_i_kamil_sam_konczy_w_tej_samej_sesji(okno):
    c, kamil, _ = okno
    w = zlec(c, "f-1", historia=[])
    (id_,) = w["formularze"]
    assert "pracuj dalej" in kamil.odpowiedz_narzedzia[0]
    f = c.get(f"/ai/formularze/{id_}").json()
    assert (f["tytul"], f["stan"]) == ("Dane do umowy", "czeka")
    assert [(p["nazwa"], p["rodzaj"], p["propozycja"], p["odpowiedz"]) for p in f["pola"]] == [
        ("Nazwa firmy klienta", "tekst", "Lipa Sp. z o.o.", None),
        ("Podpisanie", "data", "", None),
        ("Forma", "wybor", "Najem", None),
    ]
    assert msgs("f-1")[-1]["formularze"] == [id_]

    zle = c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "Lipa", 1: "32.13.2026"}}).json()
    assert not zle["ok"] and [b["pole"] for b in zle["bledy"]] == [1] and zle["formularz"]["stan"] == "czeka"

    r = c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "Lipa S.A.", 1: "31.12.2026", 2: "Najem"}}).json()
    assert r["ok"] and r["formularz"]["stan"] == "gotowe" and r["formularz"]["pola"][1]["odpowiedz"] == "2026-12-31"
    czekaj_az(lambda: msgs("f-1")[-1].get("tekst") == "Umowa gotowa.")
    ty, _kamil, dane, wynik = msgs("f-1")
    assert dane["kto"] == "ty" and dane["tekst"].startswith("Dane z formularza „Dane do umowy”:")
    assert "- Podpisanie: 31.12.2026" in dane["tekst"] and wynik["kto"] == "kamil" and ty["tekst"] == PROSBA
    druga = kamil.prace[1]
    assert druga["wznowienie"].sesja == "sesja-1" and PROSBA in druga["tekst"] and "Lipa S.A." in druga["tekst"]
    assert druga["slowa"][0] == PROSBA  # wypełnione pola to dane, a nie słowa osoby


def test_wyslany_dwa_razy_robi_prace_raz(okno):
    c, kamil, _ = okno
    (id_,) = zlec(c, "f-2")["formularze"]
    cialo = {"wartosci": {0: "Lipa"}}
    wyniki = []
    razem = [threading.Thread(target=lambda: wyniki.append(c.post(f"/ai/formularze/{id_}", json=cialo).json()))] * 1
    razem.append(threading.Thread(target=lambda: wyniki.append(c.post(f"/ai/formularze/{id_}", json=cialo).json())))
    for t in razem:
        t.start()
    for t in razem:
        t.join()
    assert sorted(r["ok"] for r in wyniki) == [False, True]
    czekaj_az(lambda: msgs("f-2")[-1].get("tekst") == "Umowa gotowa.")
    assert len(kamil.prace) == 2 and sum(m["kto"] == "ty" for m in msgs("f-2")) == 2


def test_zdecyduj_sam(okno):
    c, kamil, _ = okno
    (id_,) = zlec(c, "f-3")["formularze"]
    assert c.post(f"/ai/formularze/{id_}", json={"decyduj": True}).json()["ok"]
    czekaj_az(lambda: len(kamil.prace) == 2 and msgs("f-3")[-1].get("tekst") == "Umowa gotowa.")
    assert "Lipa Sp. z o.o." in kamil.prace[1]["tekst"]


def test_zwykle_zdanie_zamiast_wypelniania(okno):
    c, kamil, _ = okno
    (id_,) = zlec(c, "f-4")["formularze"]
    w = zlec(c, "f-4", "Lipa S.A., podpisujemy jutro, wyślij ją klientowi", nr=11)
    assert w["tekst"] == "Umowa gotowa."
    druga = kamil.prace[1]
    assert druga["wznowienie"].sesja == "sesja-1" and PROSBA in druga["tekst"] and "podpisujemy jutro" in druga["tekst"]
    assert "wyślij ją klientowi" in druga["slowa"][0] and PROSBA in druga["slowa"][0]  # to napisała sama osoba
    f = c.get(f"/ai/formularze/{id_}").json()
    assert f["stan"] == "gotowe" and f["zdaniem"]
    assert not c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "Lipa"}}).json()["ok"]
    assert [m["kto"] for m in msgs("f-4")].count("ty") == 2  # bez drugiej wiadomości o tym samym


def test_cisza_rusza_z_zalozeniem_i_bez_dopisywania_za_osobe(okno):
    c, kamil, _ = okno
    (id_,) = zlec(c, "f-5")["formularze"]
    a = pytania.ankieta(id_)
    assert a.budzik is not None
    assert pytania.bez_odpowiedzi(id_, a.nr)
    czekaj_az(lambda: msgs("f-5")[-1].get("tekst") == "Umowa gotowa.")
    assert [m["kto"] for m in msgs("f-5")] == ["ty", "kamil", "kamil"]
    assert kamil.prace[1]["slowa"][0] == PROSBA


# --- w trakcie pracy ----------------------------------------------------------------------------------------------------
def test_odpowiedz_w_trakcie_trafia_do_tej_samej_pracy(okno):
    c, kamil, _ = okno
    kamil.czeka.clear()
    t, wynik = w_tle(c, "f-6")
    assert kamil.pyta.wait(5)
    postep = c.get("/ai/zlecenie/f-6/postep").json()
    (id_,) = postep["formularze"]
    assert postep["pracuje"]
    assert c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "Lipa S.A."}}).json()["ok"]
    assert [m["kto"] for m in msgs("f-6")] == ["ty", "ty", "pracuje"]
    assert c.get("/ai/zlecenie/f-6/postep").json()["formularze"] == []
    kamil.czeka.set()
    t.join(10)
    assert wynik["formularze"] == [] and len(kamil.prace) == 1
    assert "Lipa S.A." in kamil.w_trakcie[0] and kamil.slowa_w_trakcie == [""]


def test_zdanie_w_trakcie_jest_odpowiedzia(okno):
    c, kamil, _ = okno
    kamil.czeka.clear()
    t, wynik = w_tle(c, "f-7")
    assert kamil.pyta.wait(5)
    (id_,) = c.get("/ai/zlecenie/f-7/postep").json()["formularze"]
    assert c.post("/ai/zlecenia/f-7/dopisek", json={"tekst": "to dla Lipa S.A."}).json()["ok"]
    assert c.get(f"/ai/formularze/{id_}").json()["zdaniem"]
    kamil.czeka.set()
    t.join(10)
    assert len(kamil.prace) == 1 and "Lipa S.A." in kamil.w_trakcie[0]
    assert kamil.slowa_w_trakcie == ["to dla Lipa S.A."] and wynik["formularze"] == []


def test_zatrzymana_praca_zabiera_swoj_formularz(okno):
    c, kamil, _ = okno
    kamil.czeka.clear()
    t, wynik = w_tle(c, "f-8")
    assert kamil.pyta.wait(5)
    (id_,) = c.get("/ai/zlecenie/f-8/postep").json()["formularze"]
    c.post("/ai/zlecenie/f-8/zatrzymaj")
    kamil.czeka.set()
    t.join(10)
    assert wynik["formularze"] == [] and c.get(f"/ai/formularze/{id_}").status_code == 404
    assert karty_po_restarcie._odczytaj_okno() == {}  # noqa: SLF001


def test_praca_ktora_padla_zabiera_swoj_formularz(okno):
    c, kamil, _ = okno
    kamil.wyjatek = RuntimeError("program AI padł")
    with pytest.raises(RuntimeError):
        zlec(c, "f-9")
    assert formularze_okna.w_toku("f-9") == [] and formularze_okna.czeka("f-9") is None


def test_praca_wstrzymana_do_odnowienia_limitu_bierze_dane_z_formularza(okno):
    c, kamil, _ = okno
    kamil.przerwanie = Przerwanie("limit", "konto-1", kiedy=time.time() + 3600, ruszyla=True)
    assert zlec(c, "f-10")["wraca"]
    (id_,) = c.get("/ai/zlecenie/f-10/postep").json()["formularze"]
    assert c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "Lipa S.A."}}).json()["ok"]
    ((stan, d),) = wiersze("f-10")
    assert stan == kol.CZEKA and "Lipa S.A." in json.dumps(d, ensure_ascii=False)
    assert [m["kto"] for m in msgs("f-10")][:2] == ["ty", "ty"]


# --- ponowne uruchomienie, usuwanie -------------------------------------------------------------------------------------
def test_formularz_przezywa_ponowne_uruchomienie(okno):
    c, kamil, _ = okno
    (id_,) = zlec(c, "f-11")["formularze"]
    pytania._ankiety.clear()  # noqa: SLF001
    uwaga._prosby.clear()  # noqa: SLF001
    formularze_okna._konteksty.clear()  # noqa: SLF001
    assert c.get(f"/ai/formularze/{id_}").status_code == 404
    karty_po_restarcie._przywroc_okno()  # noqa: SLF001
    a = pytania.ankieta(id_)
    assert a.budzik is not None and a.pytania[0].propozycja == "Lipa Sp. z o.o."
    assert c.post(f"/ai/formularze/{id_}", json={"wartosci": {1: "2026-12-31"}}).json()["ok"]
    czekaj_az(lambda: msgs("f-11")[-1].get("tekst") == "Umowa gotowa.")
    assert kamil.prace[1]["wznowienie"].sesja == "sesja-1" and kamil.prace[1]["slowa"][0] == PROSBA
    assert karty_po_restarcie._odczytaj_okno() == {}  # noqa: SLF001


def test_usunieta_wiadomosc_zabiera_formularz_a_cofnij_go_oddaje(okno):
    c, _, _ = okno
    (id_,) = zlec(c, "f-12")["formularze"]
    karty_po_restarcie.odloz_okno("f-12", {id_})
    assert c.get(f"/ai/formularze/{id_}").status_code == 404 and formularze_okna.czeka("f-12") is None
    karty_po_restarcie.oddaj_okno("f-12", {id_})
    assert c.get(f"/ai/formularze/{id_}").json()["stan"] == "czeka"
    assert id_ in karty_po_restarcie._odczytaj_okno()  # noqa: SLF001
    karty_po_restarcie.zapomnij_rozmowe("f-12")
    assert c.get(f"/ai/formularze/{id_}").status_code == 404


def test_gdy_kolejka_nie_przyjmie_formularz_czeka_dalej(okno, monkeypatch):
    c, kamil, _ = okno
    (id_,) = zlec(c, "f-13")["formularze"]
    with monkeypatch.context() as m:
        m.setattr(rozmowy_aplikacji, "dopisz_zlecenie", lambda *_: 1 / 0)
        r = c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "Lipa S.A."}}).json()
    assert not r["ok"] and r["formularz"]["stan"] == "czeka" and wiersze("f-13") == []
    assert c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "Lipa S.A."}}).json()["ok"]
    czekaj_az(lambda: msgs("f-13")[-1].get("tekst") == "Umowa gotowa.")
    assert len(kamil.prace) == 2


# --- granice ------------------------------------------------------------------------------------------------------------
def test_bez_rozmowy_na_komputerze_kamil_pyta_zdaniem(okno):
    c, kamil, _ = okno
    r = c.post("/ai/zlecenie", json={"tekst": PROSBA, "zlecenie": "f-14"}).json()  # starsze okno: bez miejsca na wynik
    tekst, blad = kamil.odpowiedz_narzedzia
    assert blad and "krótką listę" in tekst and r["formularze"] == []


def test_plik_z_rozmowy(okno):
    c, kamil, _ = okno
    kamil.pola = [{"etykieta": "Wzór umowy", "rodzaj": "plik"}]
    (id_,) = zlec(c, "f-15")["formularze"]
    brak = c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "wzor.txt"}, "zlecenie": "f-15"}).json()
    assert not brak["ok"] and "wzor.txt" in brak["bledy"][0]["blad"]
    pliki_zlecen.zapisz("f-15", "wzor.txt", b"wzor")
    assert c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "wzor.txt"}, "zlecenie": "f-15"}).json()["ok"]
    czekaj_az(lambda: msgs("f-15")[-1].get("tekst") == "Umowa gotowa.")
    assert (kamil.prace[1]["zalaczniki"] / "wzor.txt").read_bytes() == b"wzor"
    assert "wzor.txt" in kamil.prace[1]["tekst"]


def test_plik_podany_w_trakcie_pracy_ktora_zaczela_sie_bez_plikow(okno):
    c, kamil, _ = okno
    kamil.pola, przyjete = [{"etykieta": "Wzór umowy", "rodzaj": "plik"}], []
    kamil.czeka.clear()
    t, _ = w_tle(c, "f-16")
    assert kamil.pyta.wait(5)
    api.praca_okna("f-16").sterowanie.przyjmij_katalog = przyjete.append
    (id_,) = c.get("/ai/zlecenie/f-16/postep").json()["formularze"]
    pliki_zlecen.zapisz("f-16", "wzor.txt", b"wzor")
    assert c.post(f"/ai/formularze/{id_}", json={"wartosci": {0: "wzor.txt"}, "zlecenie": "f-16"}).json()["ok"]
    kamil.czeka.set()
    t.join(10)
    assert przyjete == [pliki_zlecen.katalog_wejscia("f-16")]


def test_formularza_z_komunikatora_nie_widac_w_oknie(okno):
    from openkamil.rozmowa.model import Miejsce

    c, _, _ = okno
    a = pytania.zapisz(formularz.sprawdz_pola(POLA), "slack:T1:U1", "slack:T1:U1", tytul="Dane")
    pytania.przypisz(a.id, miejsce=Miejsce("slack", "T1", "D1", "1.1"), zadanie="x", wznow=lambda _: None, odswiez=None)
    for r in (c.get(f"/ai/formularze/{a.id}"), c.post(f"/ai/formularze/{a.id}", json={"decyduj": True})):
        assert r.status_code == 404
    assert a.stan == pytania.CZEKA


def test_wypelnianie_daje_wiecej_czasu(okno, monkeypatch):
    c, _, _ = okno
    (id_,) = zlec(c, "f-17")["formularze"]
    byl = pytania.ankieta(id_).budzik
    assert c.post(f"/ai/formularze/{id_}/wypelniam").json() == {"ok": True}
    assert pytania.ankieta(id_).budzik is not byl


def test_po_angielsku(okno):
    c, _, _ = okno
    r = c.get("/ai/formularze/nie-ma", headers={"Accept-Language": "en", "X-OpenKamil-Jezyk": "en"})
    assert r.status_code == 404
    a = pytania.zapisz(formularz.sprawdz_pola(POLA), "wlasciciel", "wlasciciel", True, "Contract details")
    a.odpowiedzi, a.stan = ["Lipa", pytania.PUSTE, "Najem"], pytania.GOTOWE
    assert formularze_okna.banka_z_danymi(a).splitlines() == [
        "Details from the form “Contract details”:",
        "- Nazwa firmy klienta: Lipa",
        "- Forma: Najem",
    ]


@pytest.mark.parametrize(("en", "dzien"), [(False, "16.01.2027 09:30"), (True, "16 Jan 2027 09:30")])
def test_date_osoba_widzi_po_swojemu_a_kamil_jednoznacznie(en, dzien):
    pole = {"etykieta": "Start", "rodzaj": "data_godzina"}
    a = pytania.zapisz(formularz.sprawdz_pola([pole]), "wlasciciel", "wlasciciel", en, "Dane")
    a.odpowiedzi, a.stan = ["2027-01-16 09:30"], pytania.GOTOWE
    assert formularze_okna.banka_z_danymi(a).endswith(f"- Start: {dzien}")
    assert "2027-01-16 09:30" in pytania.polecenie_wznowienia(a)


@pytest.mark.parametrize("wzor", [formularze_okna.DANE_PL, formularze_okna.DANE_EN])
def test_wiadomosc_z_danymi_nie_jest_zgoda(wzor):
    assert polecenia.slowa_czlowieka(wzor.format("Dane") + "\n- Wysłać od razu: Tak") == ""


def test_telefon_moze_wypelnic():
    for metoda, sciezka in (("GET", "/formularze/ab-1"), ("POST", "/formularze/ab-1"), ("GET", "/formularze/osoby")):
        assert telefon_api.dozwolone(metoda, sciezka, False)
    assert telefon_api.dozwolone("POST", "/formularze/ab-1/wypelniam", False)
    assert not telefon_api.dozwolone("DELETE", "/formularze/ab-1", False)


# --- stałe zadanie ------------------------------------------------------------------------------------------------------
def test_formularz_stalego_zadania_jest_kafelkiem(okno):
    c, _, _ = okno
    rozmowa("f-18", {"id": 1, "kto": "ty", "tekst": "co miesiąc raport"})
    k = aplikacja.KanalAplikacji()
    a = pytania.zapisz(formularz.sprawdz_pola(POLA), "wlasciciel", "wlasciciel", tytul="Dane do raportu")
    m, ruszyly = aplikacja.miejsce("f-18"), []
    nr = k.odpisz(m, "Brakuje mi kilku danych.")
    pytania.przypisz(a.id, miejsce=m, zadanie="raport", wznow=ruszyly.append, odswiez=None)
    nr = k.karta_pytan(type(m)(m.kanal, m.zespol, m.rozmowa, nr), a)
    (w,) = aplikacja.nieodebrane()
    assert (w["tekst"], w["formularze"]) == ("Brakuje mi kilku danych.", [a.id])
    aplikacja.odebrane([int(nr)])
    rozmowa("f-18", {"id": 5, "kto": "kamil", "tekst": w["tekst"], "formularze": [a.id]})
    assert formularze_okna.czeka("f-18") is a
    assert c.post(f"/ai/formularze/{a.id}", json={"wartosci": {0: "Lipa"}}).json()["ok"] and ruszyly == [a]


def test_migracja_i_rozmowa_bez_wiadomosci():
    migruj()
    assert rozmowy_aplikacji.wiadomosci("nie-ma") == [] and formularze_okna.czeka(None) is None
    assert not rozmowy_aplikacji.wstaw_przed_praca("nie-ma", {"id": 1})
    with sesja() as s:
        assert s.get(RozmowaAplikacji, "nie-ma") is None
