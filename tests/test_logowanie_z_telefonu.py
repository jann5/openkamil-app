"""Logowanie z telefonu: telefon, szyfrowany kanał i most aplikacji (atrapa). Najważniejsze: hasło nigdzie nie zostaje."""

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from openkamil import telefon, telefon_api, uwaga
from openkamil.kanaly import karty_tekstowe, slowa_kart, teams
from openkamil.kanaly import slack as kanal_slacka
from openkamil.przegladarka import logowanie_z_telefonu as lzt
from openkamil.przegladarka import na_zywo
from openkamil.przegladarka import narzedzia_przegladarki as npz

from .test_przegladarka_serwera import Urzadzenie
from .test_przejmij_przegladarke import okno  # noqa: F401 - fixture
from .test_telefon import kamil  # noqa: F401 - fixture

ADRES = "https://sklep.example"
LOGIN, HASLO, KOD = "ola.tajna@sklep.example", "Zielona-Zebra-77!", "918273"
POLA = {"krok": "haslo", "adres": ADRES, "host": "sklep.example", "mozeZapisac": True}


class Most:
    """Aplikacja po drugiej stronie mostu: kolejne stany strony i to, co kazano wpisać."""

    def __init__(self, okno):  # noqa: F811
        self.stan, self.wpisane, self.odpowiedz = dict(POLA), [], {"ok": True}
        okno.stan_logowania = lambda id_: dict(self.stan)
        okno.zaloguj_przejecie = self.zaloguj
        okno.przenies_zalogowanie = self.zaloguj

    def zaloguj(self, id_, dane):
        self.wpisane.append(dict(dane))
        if isinstance(self.odpowiedz, Exception):
            raise self.odpowiedz
        if self.odpowiedz["ok"]:
            self.stan = {"krok": "czekam", "adres": ADRES, "host": "sklep.example"}
        return self.odpowiedz


STRONA = f"{ADRES}/login?state=tajny-stan-strony"
ZALOGOWANIE = {"ciastka": [{"name": "sid", "value": HASLO, "domain": ".sklep.example"}], "magazyn": None, "cel": ""}


class Telefon(Urzadzenie):
    def czesci(self, bilet, tresc=ZALOGOWANIE, ile=3, **podmiana):
        w = self.zaszyfruj(bilet, self.klucz(bilet, krok="zalogowanie"), tresc, krok="zalogowanie", **podmiana)
        n = -(-len(w["dane"]) // ile)
        return [{**w, "dane": w["dane"][i * n : (i + 1) * n], "czesc": i, "czesci": ile} for i in range(ile)]

    def klucz(self, bilet, adres=ADRES, krok="haslo"):
        return self("login_klucz", bilet=bilet, adres=adres, krok=krok)

    def zaszyfruj(self, bilet, k, tresc, adres=ADRES, krok="haslo"):
        moj = ec.generate_private_key(ec.SECP256R1())
        ich = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), telefon._z_b64(k["klucz"]))
        klucz = lzt.klucz_wysylki(moj.exchange(ec.ECDH(), ich), k["nr"], self.p[0], self.p[1], bilet)
        iv = os.urandom(12)
        szyfrogram = iv + AESGCM(klucz).encrypt(
            iv, json.dumps(tresc).encode(), lzt.podpis_wysylki(k["nr"], adres, krok)
        )
        pub = moj.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        return {"bilet": bilet, "nr": k["nr"], "klucz": telefon._b64(pub), "dane": telefon._b64(szyfrogram)}

    def wyslij(self, bilet, tresc, krok="haslo", adres=ADRES):
        return self("login_wyslij", **self.zaszyfruj(bilet, self.klucz(bilet, adres, krok), tresc, adres, krok))


@pytest.fixture
def aplikacja(okno, kamil, monkeypatch):  # noqa: F811
    """Kamil w aplikacji na Macu: most jest, serwera Linux nie ma."""
    monkeypatch.setattr(npz, "w_aplikacji", lambda: True)
    monkeypatch.setattr(npz, "na_serwerze", lambda: False)
    monkeypatch.setattr(npz, "ustawienia", lambda: SimpleNamespace(przegladarka=True, tryb_dostawcow="client_runtime"))
    monkeypatch.setattr(lzt, "CO_ILE_S", 0.05)
    t, _ = kamil
    t.api = lambda *a, **k: None
    monkeypatch.setattr(telefon, "_telefony", t)
    return SimpleNamespace(okno=okno, most=Most(okno), t=t, ola=Telefon(t, "iPhone Oli"), obcy=Telefon(t, "Drugi"))


def bilet(a, powod="logowanie", id_="j1"):
    uwaga.zapisz(id_, powod, "Zaloguj się do sklepu.", "sklep.example", "slack:T1:U1", "")
    a.okno.stany[id_] = "czeka"
    return na_zywo.adres(id_).rpartition("/")[2]


def az(warunek, limit=3.0):
    koniec = time.time() + limit
    while not warunek() and time.time() < koniec:
        time.sleep(0.02)
    return warunek()


def test_haslo_potem_kod_i_kamil_sam_wraca_do_pracy(aplikacja):
    a, b = aplikacja, bilet(aplikacja)
    assert a.ola("ping")["umie"].count("logowanie") == 1 and "okno" in a.ola("ping")["umie"]
    assert a.ola("login_stan", bilet=b)["logowanie"] == {**POLA, "poleLoginu": True}
    assert a.ola.wyslij(b, {"login": LOGIN, "haslo": HASLO, "zapisz": True})["ok"] is True
    assert a.most.wpisane == [{"adres": ADRES, "login": LOGIN, "haslo": HASLO, "kod": "", "zapisz": True}]
    a.most.stan = {**POLA, "krok": "kod", "kod": {"ile": 6, "cyfry": True, "skad": "sms"}}
    s = a.ola("login_stan", bilet=b)["logowanie"]
    assert s["kod"] == {"ile": 6, "cyfry": True, "skad": "sms"} and s["ostatni"]
    assert a.ola.wyslij(b, {"login": "", "kod": KOD}, krok="kod")["ok"] is True
    assert a.most.wpisane[-1]["kod"] == KOD and a.most.wpisane[-1]["haslo"] == ""
    a.most.stan = {"krok": "zalogowano", "adres": ADRES, "host": "sklep.example", "zapisano": True}
    # Telefon stracił zasięg: Kamil i tak sam zauważa zalogowanie i kończy prośbę.
    assert az(lambda: a.okno.zamkniete == [("j1", "zrobione")])
    w = a.ola("login_stan", bilet=b)["logowanie"]
    assert w["krok"] == "zalogowano" and w["koniec"] is True and w["zapisano"] is True
    # Kamil czyta, że człowiek się zalogował, a nie że ktoś kliknął „Gotowe”. Zadanie dalej da się z tego wyjąć.
    pr = uwaga.prosba("j1")
    dla_kamila = uwaga.polecenie_wznowienia(pr)
    assert dla_kamila.startswith("Człowiek zalogował się z telefonu:") and "Gotowe" not in dla_kamila
    assert uwaga.zadanie_z(dla_kamila) == pr.zadanie
    # Wynik zna tylko telefon, z którego poszło hasło.
    assert a.obcy("login_stan", bilet=b)["stan_okna"]["koniec"] is True


def test_hasla_i_kodu_nie_ma_nigdzie_poza_mostem(aplikacja, tmp_path, caplog, capfd, monkeypatch):
    a, b = aplikacja, bilet(aplikacja)
    caplog.set_level("DEBUG")
    monkeypatch.setattr("openkamil.db.sesja", lambda *a, **k: pytest.fail("logowanie z telefonu nie dotyka bazy"))
    wyslane, prawdziwe = [], a.t._ws.send
    a.t._ws.send = lambda d, *x, **k: (wyslane.append(d), prawdziwe(d, *x, **k))[1]
    odp = [a.ola.wyslij(b, {"login": LOGIN, "haslo": HASLO})]
    a.most.stan = {**POLA, "odrzucone": True, "komunikat": "Nieprawidłowe hasło"}
    odp.append(a.ola("login_stan", bilet=b))
    # Most pada z treścią w błędzie, a strona odmawia: dalej nic nie wycieka.
    a.most.odpowiedz = RuntimeError(f"nie wpisano {HASLO} {LOGIN}")
    odp.append(a.ola.wyslij(b, {"login": LOGIN, "haslo": HASLO}))
    assert odp[-1]["stan_okna"] == {"koniec": False, "tekst": lzt.NIE_SPRAWDZE}
    a.most.odpowiedz = {"ok": False, "powod": HASLO}
    odp.append(a.ola.wyslij(b, {"login": LOGIN, "haslo": HASLO}))
    assert odp[-1]["ok"] is False and odp[-1]["powod"] == "zle_dane"
    a.most.odpowiedz = {"ok": True}
    a.most.stan = {**POLA, "krok": "kod"}
    odp.append(a.ola.wyslij(b, {"kod": KOD}, krok="kod"))
    a.most.stan = {"krok": "zalogowano", "adres": ADRES}
    assert az(lambda: uwaga.prosba("j1").stan == "zrobione")
    assert len(a.most.wpisane) == 4
    pliki = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    dla_modelu = uwaga.polecenie_wznowienia(uwaga.prosba("j1")) if hasattr(uwaga, "polecenie_wznowienia") else ""
    wszystko = "\n".join(
        [caplog.text, *capfd.readouterr(), pliki.decode("latin-1"), json.dumps(odp), repr(wyslane), str(dla_modelu)]
        + [repr(uwaga.prosba("j1")), repr(vars(a.t._logowanie)), repr(a.t._widziane)]
    )
    assert wyslane and pliki
    for tajne in (LOGIN, HASLO, KOD):
        assert tajne not in wszystko and telefon._b64(tajne.encode()) not in wszystko


def test_wysylka_dziala_raz_i_tylko_od_razu(aplikacja, monkeypatch):
    a, b = aplikacja, bilet(aplikacja)
    tresc = {"login": LOGIN, "haslo": HASLO}
    w = a.ola.zaszyfruj(b, a.ola.klucz(b), tresc)
    assert a.ola("login_wyslij", **w)["ok"] is True
    a.most.stan = dict(POLA)
    assert a.ola("login_wyslij", **w)["powod"] == "pozno"  # powtórzona
    stary = a.ola.klucz(b)
    nowy = a.ola.klucz(b)
    assert a.ola("login_wyslij", **a.ola.zaszyfruj(b, stary, tresc))["powod"] == "pozno"  # nowszy klucz unieważnia
    # Przeleżała w drodze. Gdy Mac śpi, `monotonic` stoi i mija tylko zwykły zegar: to też jest za późno.
    for zegar in ("monotonic", "time"):
        nowy, teraz = a.ola.klucz(b), getattr(time, zegar)
        with monkeypatch.context() as m:
            m.setattr(lzt.time, zegar, lambda teraz=teraz: teraz() + lzt.WAZNOSC_KLUCZA_S + 1)
            assert a.ola("login_wyslij", **a.ola.zaszyfruj(b, nowy, tresc))["powod"] == "pozno", zegar
    assert len(a.most.wpisane) == 1


def test_podmieniony_adres_krok_albo_prosba_psuja_wysylke(aplikacja):
    a, b = aplikacja, bilet(aplikacja)
    tresc = {"login": LOGIN, "haslo": HASLO, "kod": KOD}
    for zle in ({"adres": "https://sklep.zly.example"}, {"krok": "kod"}):
        w = a.ola.zaszyfruj(b, a.ola.klucz(b), tresc, **zle)
        assert a.ola("login_wyslij", **w)["powod"] == "pozno"
    b2 = bilet(a, id_="j2")
    w = a.ola.zaszyfruj(b, a.ola.klucz(b), tresc)
    assert a.ola("login_wyslij", **{**w, "bilet": b2})["powod"] == "pozno"
    assert a.most.wpisane == []
    a.most.odpowiedz = {"ok": False, "powod": "inny_adres"}  # strona zmieniła się między kluczem a wpisaniem
    assert a.ola.wyslij(b, {"login": LOGIN, "haslo": HASLO})["powod"] == "inny_adres"
    assert "ostatni" not in a.ola("login_stan", bilet=b)["logowanie"]


def test_drugi_telefon_i_odlaczony_nic_nie_wskoraja(aplikacja):
    a, b = aplikacja, bilet(aplikacja)
    assert a.ola("login_stan", bilet=b)["logowanie"]["krok"] == "haslo"
    for typ in lzt.TYPY:
        assert a.obcy(typ, bilet=b, adres=ADRES, krok="haslo")["stan_okna"]["koniec"] is True
    w = a.ola.zaszyfruj(b, a.ola.klucz(b), {"login": LOGIN, "haslo": HASLO})
    a.t.odlacz(a.ola.p[1])
    with pytest.raises(IndexError):  # cisza: odebrany telefon nie dostaje nawet odmowy
        a.ola("login_wyslij", **w)
    assert a.most.wpisane == []


def test_logowanie_nie_zamyka_prosby_o_cos_wiecej(aplikacja):
    a, b = aplikacja, bilet(aplikacja, powod="platnosc")
    assert a.ola.wyslij(b, {"login": LOGIN, "haslo": HASLO})["ok"] is True
    a.most.stan = {"krok": "zalogowano", "adres": ADRES}
    w = a.ola("login_stan", bilet=b)["logowanie"]
    time.sleep(0.2)
    assert w["krok"] == "zalogowano" and "koniec" not in w
    assert a.okno.zamkniete == [] and uwaga.prosba("j1").stan == "czeka"


def test_na_serwerze_karty_logowania_nie_ma(aplikacja, monkeypatch):
    a, b = aplikacja, bilet(aplikacja)
    monkeypatch.setattr(npz, "w_aplikacji", lambda: False)
    monkeypatch.setattr(npz, "na_serwerze", lambda: True)
    assert "logowanie" not in a.ola("ping")["umie"]
    assert a.ola("login_stan", bilet=b)["stan_okna"]["koniec"] is True


def test_cudza_strona_nie_przepchnie_nic_wiecej_do_telefonu():
    w = lzt.dla_telefonu(
        {"krok": "kod", "adres": 5, "komunikat": "x" * 900, "kod": {"ile": 99, "skad": "<b>"}, "haslo": HASLO}
    )
    assert w == {
        "krok": "kod",
        "adres": "",
        "host": "",
        "komunikat": "x" * 200,
        "kod": {"ile": 0, "cyfry": False, "skad": ""},
    }
    assert lzt.dla_telefonu({"krok": "cokolwiek"}) == {"krok": "strona", "adres": "", "host": "", "powod": "inna"}


def test_strona_ktora_zna_login_pyta_telefon_tylko_o_haslo():
    w = lzt.dla_telefonu(
        {"krok": "haslo", "pola": {"login": False, "haslo": True}, "loginNaStronie": "ala@example.com"}
    )
    assert w["poleLoginu"] is False and w["loginNaStronie"] == "ala@example.com"
    assert lzt.dla_telefonu({"krok": "haslo", "pola": {"login": True}})["poleLoginu"] is True


def test_za_dlugiego_hasla_nie_przycinamy():
    assert lzt._caly("x" * 1000, 1000) == "x" * 1000
    assert lzt._caly("x" * 1001, 1000) == "" == lzt._caly(None, 1000)


def test_wysylka_z_prawdziwego_kodu_telefonu_otwiera_sie_u_kamila():
    """Ten sam zapis sprawdza web/aplikacja/testy/logowanieZdalnie.test.ts: obie strony liczą klucz tak samo."""
    w = json.loads((Path(__file__).parents[1] / "web/aplikacja/testy/logowanie.wektor.json").read_text("utf-8"))
    nasz = ec.derive_private_key(int.from_bytes(telefon._z_b64(w["prywatny"]["d"])), ec.SECP256R1())
    lg = lzt.Logowanie(lambda *a, **k: None, lambda: w["pokoj"])
    wys = w["wysylka"]
    lg._klucze[wys["nr"]] = lzt._Klucz(
        nasz, wys["bilet"], w["urz"], w["adres"], w["krok"], time.monotonic() + 5, time.time() + 5
    )
    nr, _, tresc = lg._otworz(wys["bilet"], w["urz"], wys)
    assert (nr, tresc) == (wys["nr"], w["tresc"])
    assert lg._otworz(wys["bilet"], w["urz"], wys) is None  # klucz działa raz


def test_karty_w_komunikatorach_maja_drugi_przycisk_na_telefon(aplikacja, monkeypatch):
    a, b = aplikacja, bilet(aplikacja)
    p = uwaga.prosba("j1")
    link = f"#przejmij={b}"
    slack = [x for blok in kanal_slacka.bloki_prosby(p) for x in blok.get("elements", []) if "url" in x]
    assert [x["text"]["text"] for x in slack] == ["Przejmij przeglądarkę", "Zrób to na telefonie"]
    assert slack[0]["url"].startswith("http://127.0.0.1:") and slack[1]["url"].endswith(link)
    assert link in json.dumps(teams.karta_prosby(p)) and link in karty_tekstowe.karta_prosby(p).tekst
    assert "Z daleka" in slowa_kart.wskazowka_prosby(p, okno=True)
    # Osoba z zespołu nie dostaje wejścia do przeglądarki właściciela, a bez połączonego telefonu przycisku nie ma.
    p.osoba = "slack:T1:U2"
    assert slowa_kart.telefon_prosby(p) is None
    p.osoba = ""
    for u in (a.ola, a.obcy):
        a.t.odlacz(u.p[1])
    assert slowa_kart.telefon_prosby(p) is None and link not in json.dumps(kanal_slacka.bloki_prosby(p))


def test_teksty_maja_wersje_angielska():
    for x in (lzt.NIE_SPRAWDZE, na_zywo.NIE_DZIALA, na_zywo.ZAJETE, str(lzt.zdalnie.BRAK_OKNA)):
        assert telefon_api.w_jezyku(x, "en") != x


# --- gotowe zalogowanie z innego komputera („Zaloguj się tutaj”) ------------------------------------------------------


def test_zalogowanie_z_innego_komputera_idzie_w_czesciach_i_raz(aplikacja, caplog, capfd):
    a, b = aplikacja, bilet(aplikacja)
    a.most.stan = {**POLA, "tutaj": STRONA}
    stan = a.ola("login_stan", bilet=b)["logowanie"]
    assert stan["tutaj"] is True and "tajny-stan" not in json.dumps(stan)
    assert a.ola("login_strona", bilet=b)["strona"] == STRONA
    cz = a.ola.czesci(b)
    assert a.ola("login_wyslij", **cz[0])["mam"] == 1
    assert a.ola("login_wyslij", **cz[0])["mam"] == 1  # powtórzona po zerwanym połączeniu
    assert a.ola("login_wyslij", **cz[2])["mam"] == 2
    assert a.most.wpisane == []
    assert a.ola("login_wyslij", **cz[1]) | {"id": 0} == {"id": 0, "typ": "odpowiedz", "ok": True}
    assert a.most.wpisane == [{"adres": ADRES, **ZALOGOWANIE}]
    assert a.ola("login_wyslij", **cz[1])["ok"] is True  # odpowiedź zginęła: ta sama część niczego nie robi drugi raz
    assert len(a.most.wpisane) == 1
    a.most.stan = {"krok": "zalogowano", "adres": ADRES}
    assert az(lambda: uwaga.prosba("j1").stan == uwaga.ZROBIONE)  # Kamil sam wraca do pracy
    assert HASLO not in caplog.text + "".join(capfd.readouterr())


def test_zalogowanie_cudze_podmienione_spoznione_albo_za_duze_odpada(aplikacja, monkeypatch):
    a, b = aplikacja, bilet(aplikacja)

    def ostatnia(czesci, **zmiana):
        return [a.ola("login_wyslij", **{**c, **zmiana}) for c in czesci][-1]

    assert ostatnia(a.ola.czesci(b, adres="https://zly.example"))["powod"] == "pozno"
    cz = a.ola.czesci(b)
    a.ola("login_wyslij", **cz[0])
    assert a.ola("login_wyslij", **{**cz[0], "dane": "AAAA"})["powod"] == "pozno"  # inna treść tej samej części
    assert a.ola("login_wyslij", **cz[1])["powod"] == "pozno"
    for zmiana in (
        {"czesci": 7},
        {"czesci": 0},
        {"czesc": -1},
        {"czesc": True},
        {"dane": None},
        {"dane": "A" * (lzt.MAX_ZNAKOW + 1)},
    ):
        assert a.ola("login_wyslij", **{**a.ola.czesci(b)[0], **zmiana})["powod"] == "pozno", zmiana
    b2 = bilet(a, id_="j2")
    assert ostatnia(a.ola.czesci(b), bilet=b2)["powod"] == "pozno"
    assert a.obcy("login_wyslij", **a.ola.czesci(b)[0])["stan_okna"]["koniec"] is True
    cz, teraz = a.ola.czesci(b), time.monotonic
    with monkeypatch.context() as m:
        m.setattr(lzt.time, "monotonic", lambda: teraz() + lzt.WAZNOSC_ZALOGOWANIA_S + 1)
        assert ostatnia(cz)["powod"] == "pozno"
    assert a.most.wpisane == []
    a.most.odpowiedz = {"ok": False, "powod": "inny_adres"}
    assert ostatnia(a.ola.czesci(b))["powod"] == "inny_adres"


def test_zalogowanie_tylko_gdy_kamil_prosi_o_zalogowanie(aplikacja):
    a, b = aplikacja, bilet(aplikacja, powod="platnosc")
    a.most.stan = {**POLA, "tutaj": STRONA}
    assert "tutaj" not in a.ola("login_stan", bilet=b)["logowanie"]
    assert a.ola("login_strona", bilet=b)["strona"] == ""
    assert "nr" not in a.ola.klucz(b, krok="zalogowanie")
    assert "nr" in a.ola.klucz(b)


def test_strona_nie_przyjela_zalogowania(aplikacja):
    a, b = aplikacja, bilet(aplikacja)
    for c in a.ola.czesci(b):
        assert a.ola("login_wyslij", **c)["ok"] is True
    a.most.stan = {**POLA, "nieprzyjete": True}
    w = a.ola("login_stan", bilet=b)["logowanie"]
    assert w["krok"] == "haslo" and w["nieprzyjete"] is True
    assert uwaga.prosba("j1").stan == uwaga.CZEKA
