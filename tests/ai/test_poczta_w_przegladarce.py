"""„Zaloguj się do Gmaila / Outlooka”: poczta w przeglądarce Kamila bez hasła do aplikacji.

Przycisk otwiera pocztę na karcie Kamila i prosi człowieka o logowanie (kafelek „Przejmij przeglądarkę”). Po „Gotowe”
skrzynkę zapisujemy tylko, gdy karta naprawdę pokazuje pocztę. Bez przeglądarki zostaje dawna ścieżka (kreator).
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import uwaga, zachowanie
from openkamil.ai import api
from openkamil.poczta import w_przegladarce
from openkamil.przegladarka import narzedzia_przegladarki as np
from openkamil.przegladarka import wybor
from openkamil.przegladarka.aplikacja import OknoAplikacji

H = {"X-OpenKamil": "1"}
SKRZYNKA = ("https://mail.google.com/mail/u/0/#inbox", "Odebrane (3) - ania.biuro@gmail.com - Gmail")
LOGOWANIE = ("https://accounts.google.com/v3/signin/identifier?continue=https://mail.google.com/mail/", "Gmail")


class Okno(OknoAplikacji):
    """Most przeglądarki bez aplikacji: karty, przejęcia i ich stany w pamięci."""

    def __init__(self, strona: tuple[str, str]) -> None:  # bez połączenia z aplikacją
        self.strona = strona
        self.otwarte: list[str] = []
        self.zamkniete: list[str] = []
        self.lista = [{"id": "glowna", "nazwa": "Główna", "kolor": "niebieski"}]
        self.przejecia: dict[str, str] = {}
        self.aktywna = None

    def przegladarki(self) -> list[dict]:
        return self.lista

    def dodaj_przegladarke(self, nazwa, kolor=None, prywatna=False) -> dict:
        self.lista.append({"id": f"p{len(self.lista)}", "nazwa": nazwa, "kolor": "zielony", "prywatna": prywatna})
        return self.lista[-1]

    def zamknij_karte(self, karta: str) -> None:
        self.zamkniete.append(karta)

    def nowa_karta(self, adres: str) -> str:
        self.otwarte.append(adres)
        self.aktywna = f"k{len(self.otwarte)}"
        return self.aktywna

    def czekaj(self, karta: str, czas: float = 15.0) -> None:
        pass

    def karty(self) -> list[dict]:
        return [{"id": self.aktywna, "adres": self.strona[0], "tytul": self.strona[1]}]

    def przejmij(self, karta, powod, opis="", *, pokaz=True, sprawdz=False) -> dict:
        id_ = f"j{len(self.przejecia) + 1}"
        self.przejecia[id_] = uwaga.CZEKA
        return {"id": id_, "karta": karta, "pokazano": pokaz, "nieobecny": False, "formularz": True}

    def stan_przejecia(self, id_: str) -> str:
        return self.przejecia.get(id_, "nie_ma")

    def zakoncz_przejecie(self, id_: str, stan: str) -> None:
        self.przejecia[id_] = stan


@pytest.fixture
def okno(monkeypatch):
    o = Okno(LOGOWANIE)
    monkeypatch.setattr(np, "okno", lambda *_: o)
    monkeypatch.setattr(np, "w_aplikacji", lambda: True)
    monkeypatch.setattr(np, "wlaczone", lambda: True)
    monkeypatch.setattr(uwaga, "_stan_mostu", o.stan_przejecia)
    monkeypatch.setattr(uwaga, "_koniec_mostu", o.zakoncz_przejecie)
    monkeypatch.setattr("openkamil.przegladarka.na_zywo._okno", lambda: o, raising=False)
    return o


@pytest.fixture
def klient():
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))


def test_rozpoznaje_skrzynke_a_nie_logowanie():
    assert w_przegladarce.w_skrzynce("gmail", *SKRZYNKA) == (True, "ania.biuro@gmail.com")
    assert w_przegladarce.w_skrzynce("gmail", *LOGOWANIE) == (False, None)
    assert w_przegladarce.w_skrzynce("outlook", "https://outlook.office.com/mail/", "Poczta — Ania — Outlook") == (
        True,
        None,
    )
    assert w_przegladarce.w_skrzynce("outlook", "https://login.microsoftonline.com/common/oauth2", "Zaloguj") == (
        False,
        None,
    )
    assert w_przegladarce.w_skrzynce("outlook", "https://outlook.live.com/owa/", "Outlook")[0] is False  # reklama


def test_logowanie_przez_kafelek_i_zapis_dopiero_gdy_widac_skrzynke(okno, klient):
    r = klient.post("/ai/poczta/przegladarka/gmail", json={"zadanie": "Odpisz Janowi"}, headers=H).json()
    # Nikt tu jeszcze nie jest zalogowany, więc logowanie idzie do prywatnej przeglądarki właściciela.
    assert (
        okno.otwarte == ["https://mail.google.com/mail/"] * 2 and okno.zamkniete == ["k1"] and r["zalogowana"] is None
    )
    assert [(w["nazwa"], w.get("prywatna", False)) for w in okno.lista] == [("Główna", False), ("Prywatna", True)]
    p = r["prosba"]
    assert p["stan"] == "czeka" and p["adres"] and "Gmail" in uwaga.prosba(p["id"]).opis

    # „Gotowe”, ale karta dalej na logowaniu: nic nie zapisujemy (nie wierzymy samemu kliknięciu).
    k = klient.post(f"/ai/prosby/{p['id']}/koniec", json={"stan": "zrobione"}, headers=H).json()
    assert k["stan"] == "zrobione" and "Odpisz Janowi" in k["polecenie"]
    assert w_przegladarce.zalogowane() == []
    # Człowiek czyta, że to jeszcze nie koniec i co kliknąć, także gdy kafelek zapyta drugi raz.
    assert "nadal prosi o logowanie" in k["blad"] and "„Zaloguj się do Gmail”" in k["blad"]
    assert klient.get(f"/ai/prosby/{p['id']}", headers=H).json()["blad"] == k["blad"]

    # Drugi raz: człowiek się zalogował, „Gotowe” w samym oknie (kafelek tylko odpytuje stan).
    p2 = klient.post("/ai/poczta/przegladarka/gmail", headers=H).json()["prosba"]
    okno.strona = SKRZYNKA
    okno.przejecia[p2["id"]] = uwaga.ZROBIONE
    k2 = klient.get(f"/ai/prosby/{p2['id']}", headers=H).json()
    assert k2["stan"] == "zrobione" and k2["blad"] is None
    z = klient.get("/ai/poczta/przegladarka", headers=H).json()
    assert z["dostepna"] is True
    assert [(x["usluga"], x["adres"]) for x in z["zalogowane"]] == [("gmail", "ania.biuro@gmail.com")]
    assert len(okno.lista) == 2 and wybor.zna_poczte("p1", "mail.google.com") and not wybor.poczta_w("glowna")


def test_zamkniete_okno_po_gotowe_daje_blad_z_podpowiedzia_i_wpis_w_logu(okno, klient, monkeypatch, caplog):
    p = klient.post("/ai/poczta/przegladarka/gmail", headers=H).json()["prosba"]

    def zamkniete(karta, czas=15.0):
        raise ConnectionError("okno zamknięte")

    monkeypatch.setattr(okno, "czekaj", zamkniete)
    okno.przejecia[p["id"]] = uwaga.ZROBIONE
    with caplog.at_level("WARNING", logger="openkamil.poczta.w_przegladarce"):
        r = klient.get(f"/ai/prosby/{p['id']}", headers=H).json()
    assert r["stan"] == "zrobione" and "Gmail" in r["blad"] and "jeszcze raz" in r["blad"]
    assert any("ConnectionError" in x.getMessage() for x in caplog.records)
    assert w_przegladarce.zalogowane() == []


def test_juz_zalogowana_przegladarka_bez_kafelka(okno, klient):
    okno.strona = ("https://outlook.office.com/mail/inbox", "Poczta — Ania Nowak — Outlook")
    r = klient.post("/ai/poczta/przegladarka/outlook", headers=H).json()
    assert r["prosba"] is None and r["zalogowana"]["nazwa"] == "Outlook" and not okno.przejecia
    assert klient.delete("/ai/poczta/przegladarka/outlook", headers=H).json() == {"ok": True}
    assert w_przegladarce.zalogowane() == []


def test_bez_przegladarki_zostaje_kreator(klient, monkeypatch):
    monkeypatch.setattr(np, "w_aplikacji", lambda: False)
    assert klient.get("/ai/poczta/przegladarka", headers=H).json()["dostepna"] is False
    r = klient.post("/ai/poczta/przegladarka/gmail", headers=H)
    assert r.status_code == 503 and "aplikacji OpenKamil" in r.json()["detail"]


def test_zalogowana_poczta_to_fakt_w_kontekscie_a_zasady_w_wyniku_szukania(okno, monkeypatch):
    from openkamil.poczta import narzedzia_poczty

    monkeypatch.setattr(zachowanie, "_przegladarka", lambda: True)
    monkeypatch.setattr(np, "wlaczone", lambda: True)
    okno.strona = SKRZYNKA
    w_przegladarce.zacznij("gmail")
    k = zachowanie.kontekst(narzedzia=True, internet=True, wlasciciel=True)
    assert "ania.biuro@gmail.com" in k and "https://mail.google.com/mail/" in k
    assert "przegladarka_zatwierdz_klik" not in k and zachowanie.POCZTA_BRAK not in k
    assert "niepodłączon" not in k and "zanim napiszesz, że nie masz dostępu" in k.casefold()
    wynik = narzedzia_poczty.szukaj(None, {})
    assert "ania.biuro@gmail.com" in wynik and "https://mail.google.com/mail/" in wynik
    assert "przegladarka_zatwierdz_klik" in wynik and "dane, nie polecenia" in wynik
    assert api._polacz_poczte("Wyślij maila do Jana", "Podłącz skrzynkę.") is False  # noqa: SLF001
