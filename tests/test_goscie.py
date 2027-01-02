"""Osoba z zespołu bez sparowanego urządzenia: jednorazowe wejście ze Slacka do okna z jej prośbą, w jej przeglądarce."""

import base64
import json
import os

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from slack_sdk import WebClient

from openkamil import config, pamiec_procesow, telefon, uwaga, zespol
from openkamil.bot import utworz_bota
from openkamil.kanaly import karty_tekstowe, slowa_kart, teams
from openkamil.kanaly import slack as kanal_slacka
from openkamil.kanaly.email_kanal import EmailKanal
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.przegladarka import goscie, na_zywo, wybor, zdalnie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.przegladarki import GLOWNA
from openkamil.rozmowa import Odpowiedz
from openkamil.rozmowa.model import Miejsce

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_przegladarka_serwera import Urzadzenie, na_serwerze, przejecie  # noqa: F401 - fixture
from .test_przegladarki_wybor import baza, most, okna, otworz, w_aplikacji, wywolaj, zlecenie  # noqa: F401 - fixture
from .test_przejmij_przegladarke import okno  # noqa: F401 - fixture
from .test_telefon import kamil, od_telefonu, odpowiedzi, teraz_ms  # noqa: F401 - fixture
from .test_zgoda import WATEK, bloki, przyciski
from .test_zgoda import slack as slack  # noqa: F401 - fixture

KTO = "slack:T1:U1"


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class Gosc:
    """Przeglądarka osoby z zespołu, tak jak web/aplikacja/src/onboarding/pomoc.ts."""

    def __init__(self, t, adres):
        self.t = t
        pokoj, urz, klucz, self.bilet = adres.partition("#pomoc=")[2].split(".")
        self.p = (pokoj, urz, base64.urlsafe_b64decode(klucz + "="))
        self.moja = ec.generate_private_key(ec.SECP256R1())
        self.pub = self.moja.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        self.sesja = None

    def wyslij(self, klucz_, typ, **dane):
        self.t._ws.wyslane.clear()
        od_telefonu(self.t, *self.p[:2], klucz_, {"id": os.urandom(6).hex(), "czas": teraz_ms(), "typ": typ, **dane})

    def powitaj(self):
        self.wyslij(self.p[2], "gosc", klucz=b64(self.pub))
        o = odpowiedzi(self.t, *self.p, 1)[0]
        if "klucz" in o:
            ich = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), telefon._z_b64(o["klucz"]))
            info = f"openkamil-gosc|{self.p[0]}|{self.p[1]}".encode()
            self.sesja = HKDF(SHA256(), 32, salt=self.p[2], info=info).derive(self.moja.exchange(ec.ECDH(), ich))
        return o

    def __call__(self, typ, **dane):
        self.wyslij(self.sesja, typ, **{"bilet": self.bilet, **dane})
        return odpowiedzi(self.t, *self.p[:2], self.sesja, 1)[0]

    def cisza(self):
        return odpowiedzi(self.t, *self.p[:2], self.sesja or self.p[2], 1, limit=0.3) == []


@pytest.fixture
def prosba(przejecie):  # noqa: F811
    okno_, telefon_wlasciciela, _ = przejecie
    uwaga.zapisz("j1", "logowanie", "Zaloguj się do sklepu.", "sklep.example", KTO, KTO)
    okno_.stany["j1"] = "czeka"
    return telefon_wlasciciela.t, okno_, telefon_wlasciciela


def test_osoba_z_zespolu_pomaga_bez_parowania(prosba, caplog):
    t, okno_, _ = prosba
    caplog.set_level("DEBUG")
    g = Gosc(t, t.wpusc("j1"))
    assert "klucz" in g.powitaj()
    k = g("okno_klatka")
    assert k["strona"] == "sklep.example" and k["obraz"]
    assert g("okno_ruch", nr=k["nr"], ruch={"rodzaj": "tekst", "tekst": "tajne-haslo-9"})["ok"] is True
    assert g("okno_koniec", stan="zrobione")["ok"] is True
    assert okno_.zamkniete == [("j1", "zrobione")] and len(okno_.ruchy) == 1
    assert "tajne-haslo-9" not in caplog.text and b64(g.p[2]) not in caplog.text


def test_gosc_ma_tylko_swoje_okno(prosba):
    t, okno_, wlasciciel = prosba
    uwaga.zapisz("j2", "logowanie", "Bank.", "bank.example", KTO, WLASCICIEL)
    okno_.stany["j2"] = "czeka"
    cudzy = na_zywo.bilet("j2")
    g = Gosc(t, t.wpusc("j1"))
    for typ in ("okno_klatka", "ping", "api", "zlecenie"):  # kluczem z linku można się tylko przywitać
        g.wyslij(g.p[2], typ, bilet=g.bilet)
        assert g.cisza()
    g.powitaj()
    for typ in ("ping", "api", "api_dalej", "zlecenie", "szkice", "zatwierdz", "gosc", "push"):
        g.wyslij(g.sesja, typ, bilet=g.bilet, metoda="GET", sciezka="/szkice", tekst="x", szkic=1)
        assert g.cisza(), typ
    assert g("okno_klatka", bilet=cudzy)["stan_okna"]["koniec"] is True
    # Telefon właściciela nie wchodzi do okna osoby z zespołu, nawet gdy zna bilet.
    assert wlasciciel("okno_klatka", bilet=g.bilet)["stan_okna"]["koniec"] is True
    assert "obraz" in wlasciciel("okno_klatka", bilet=cudzy)
    assert "obraz" in g("okno_klatka")


def test_link_dziala_raz_a_nowe_klikniecie_uniewaznia_stary(prosba):
    t, _, _ = prosba
    adres = t.wpusc("j1")
    pierwszy, drugi = Gosc(t, adres), Gosc(t, adres)
    odp = pierwszy.powitaj()["klucz"]
    assert pierwszy.powitaj()["klucz"] == odp  # odpowiedź zginęła po drodze: ta sama przeglądarka pyta jeszcze raz
    zajety = drugi.powitaj()["stan_okna"]
    assert zajety == {"koniec": True, "tekst": zdalnie.LINK_ZAJETY}
    assert "obraz" in pierwszy("okno_klatka")
    nowy = Gosc(t, t.wpusc("j1"))
    pierwszy.wyslij(pierwszy.sesja, "okno_klatka", bilet=pierwszy.bilet)
    assert pierwszy.cisza()
    nowy.powitaj()
    assert "obraz" in nowy("okno_klatka")


def test_zly_klucz_i_wygasly_link_milcza(prosba, monkeypatch):
    t, _, _ = prosba
    g = Gosc(t, t.wpusc("j1"))
    for zly in ("", "AAAA", b64(b"\x04" + bytes(64))):
        g.wyslij(g.p[2], "gosc", klucz=zly)
        assert g.cisza()
    monkeypatch.setattr(goscie, "WAZNOSC_S", -1)
    g = Gosc(t, t.wpusc("j1"))
    g.wyslij(g.p[2], "gosc", klucz=b64(g.pub))
    assert g.cisza() and not t._goscie.sa()


def test_kto_wchodzi_linkiem_a_kto_sparowanym_urzadzeniem(prosba, monkeypatch):
    p = uwaga.prosba("j1")
    assert goscie.wejdzie(p) and na_zywo.adres("j1") is None  # w karcie nie ma adresu, który mógłby kliknąć ktoś inny
    assert "bez instalowania" in slowa_kart.wskazowka_prosby(p, True)
    wlasciciel = uwaga.zapisz("j3", "logowanie", "x", "a.example", KTO, WLASCICIEL)
    assert not goscie.wejdzie(wlasciciel)
    monkeypatch.setattr(pamiec_procesow, "LINUX", False)
    assert not goscie.wejdzie(p)  # na komputerze właściciela bez zmian


# --- osobna przeglądarka ----------------------------------------------------------------------------------------------
KTO_OBCY = "slack:T1:UKOLEGA"
OBCY = Gdzie(KTO_OBCY, "slack:T1", autor="UKOLEGA")


@pytest.fixture
def osobne(okna, na_serwerze, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zespol.Zespol, "nazwa", lambda self, *a: "Kasia")
    return okna


def test_osobna_przegladarka_jest_tylko_dla_tej_osoby(osobne):
    p = zlecenie(OBCY, kto=KTO_OBCY)
    assert not otworz(p)[1] and list(osobne) == [GLOWNA]  # bez logowania pracuje w firmowej
    w = wybor.osobna(p)
    assert (
        w["nazwa"] == "Kasia" and wybor.osobna(p)["id"] == w["id"] and w["id"] in [x["id"] for x in wybor.widoczne(p)]
    )
    assert [x["id"] for x in wybor.widoczne(zlecenie())] == [GLOWNA] and wybor.osobna(zlecenie()) is None
    with pytest.raises(Exception, match="jednej osoby"):
        npz._zmien(p, {"nazwa": "Kasia", "prywatna": False})


def test_logowanie_przenosi_strone_do_osobnej_przegladarki(osobne):
    p = zlecenie(OBCY, kto=KTO_OBCY)
    otworz(p, adres="sklep.example.com/logowanie")
    zdanie = npz._w_osobnej(p)
    w = wybor.osobna(p)
    assert "Kasia" in zdanie and osobne[w["id"]].adres == osobne[GLOWNA].adres
    assert npz._w_osobnej(p) == "" and npz._ktora(npz._moje(p)) == w["id"]
    wlasciciel = zlecenie()
    assert not otworz(wlasciciel)[1]
    assert npz._w_osobnej(wlasciciel) == ""


def test_wlasna_poczta_i_logowania_osoby_zostaja_w_jej_osobnej(osobne):
    p = zlecenie(OBCY, kto=KTO_OBCY)
    w, _ = wybor.do_wlasnej_poczty(OBCY.osoba, "Kasia")
    assert w["osoba"] == OBCY.osoba and wybor.do_wlasnej_poczty(OBCY.osoba) == (w, False)
    assert wybor.osobna(p)["id"] == w["id"] and wybor.czyje() == {w["id"]: OBCY.osoba}  # jedna, nie druga prywatna
    wybor.zapisz_konto(w["id"], "mail.google.com", "kasia@firma.example")
    assert wybor.dla(zlecenie(OBCY, kto=KTO_OBCY), "mail.google.com")["id"] == w["id"]  # następnym razem od razu tam
    assert wybor.dla(zlecenie(OBCY, kto=KTO_OBCY), "sklep.example.com")["id"] == GLOWNA
    assert wybor.wolno_do_skrzynki(p, w["id"], "mail.google.com")
    # właściciel ani inna osoba nie widzą tej przeglądarki, jej kont ani poczty
    trzecia = Gdzie("slack:T1:UTRZECI", "slack:T1", autor="UTRZECI")
    assert not wybor.wolno_do_skrzynki(zlecenie(trzecia), w["id"], "mail.google.com")
    assert [x["id"] for x in wybor.widoczne(zlecenie(trzecia))] == [GLOWNA]
    assert [x["id"] for x in wybor.z_kontami(wlasciciel=True)] == [GLOWNA] == [x["id"] for x in wybor.z_kontami()]
    assert "kasia" not in wybor.do_kontekstu(wlasciciel=True) + wybor.do_kontekstu()


# --- Slack ------------------------------------------------------------------------------------------------------------
def test_link_dostaje_tylko_klikajacy(slack, kamil, okno, na_serwerze, monkeypatch):  # noqa: F811
    t, _ = kamil
    monkeypatch.setattr(telefon, "telefony", lambda: t)
    kto = f"slack:{ZESPOL}:{ANIA}"

    def wykonawca(_z):
        uwaga.zapisz("j1", "logowanie", "Zaloguj się.", "sklep.example", kto, kto)
        okno.stany["j1"] = "czeka"
        return Odpowiedz("Potrzebuję pomocy.", prosby=("j1",))

    slack.app = utworz_bota(
        config.ustawienia(),
        wykonawca=wykonawca,
        uruchom=lambda f: f(),
        client=WebClient(token="xoxb-test", base_url=slack.atrapa.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    slack.wyslij("pobierz fakturę ze sklepu")
    karta = slack.atrapa.wyslane()[1]
    pr = przyciski(bloki(karta))
    assert [x["text"]["text"] for x in pr] == ["Przejmij przeglądarkę", "Gotowe", "Anuluj"]
    assert "url" not in pr[0] and "#p" not in json.dumps(bloki(karta))

    def klik(osoba):
        slack.interakcja(
            {
                "type": "block_actions",
                "team": {"id": ZESPOL},
                "user": {"id": osoba, "team_id": ZESPOL},
                "container": {"type": "message", "channel_id": "D1", "message_ts": "9.9", "thread_ts": WATEK},
                "channel": {"id": "D1"},
                "message": {"ts": "9.9", "thread_ts": WATEK},
                "actions": [{"action_id": pr[0]["action_id"], "block_id": "b", "value": "j1", "type": "button"}],
            }
        )
        return slack.wywolania("chat.postEphemeral")[-1]

    obcy = klik(BARTEK)
    assert obcy["user"] == BARTEK and "blocks" not in obcy and "osoba, która zleciła" in obcy["text"]
    moje = klik(ANIA)
    link = przyciski(bloki(moje))[0]
    assert moje["user"] == ANIA and moje["thread_ts"] == WATEK and link["action_id"] == kanal_slacka.AKCJA_PROSBA_OKNO
    assert "klucz" in Gosc(t, link["url"]).powitaj()
    uwaga.rozstrzygnij("j1", uwaga.ANULOWANE, kto)
    po = klik(ANIA)
    assert "blocks" not in po and "już zamknięta" in po["text"]


# --- Teams, Discord, Telegram i mail ----------------------------------------------------------------------------------
@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize("kto", ["teams:T1:U1", "discord:1:2", "telegram:1", "email:ania@firma.example"])
def test_bez_linku_ktory_nie_zadziala_jest_zdanie_co_zrobic(przejecie, kto, en, monkeypatch, tmp_path):  # noqa: F811
    p = uwaga.zapisz("j1", "logowanie", "Zaloguj się.", "sklep.example", kto, kto, en=en)
    assert goscie.bez_wejscia(p) and not goscie.wejdzie(p)
    monkeypatch.setattr(EmailKanal, "_po_angielsku", lambda *_: en)
    monkeypatch.setattr(EmailKanal, "_odpisz_krotko", lambda _s, _m, tekst: maile.append(tekst))
    maile = []
    EmailKanal(tmp_path).karta_prosby(Miejsce("email", "k@x.example", "a@x.example", "<m1@x>"), p)
    for karta in (json.dumps(teams.karta_prosby(p), ensure_ascii=False), karty_tekstowe.karta_prosby(p).tekst, *maile):
        assert "Slack" in karta and "OpenUrl" not in karta and "#przejmij" not in karta
        assert ("Take over the browser" if en else "Przejmij przeglądarkę") in karta
        assert "10 min" not in karta and "GOTOWE" not in karta
    assert len(maile) == 1


def test_wlasciciel_w_kazdym_komunikatorze_ma_swoj_link(przejecie):  # noqa: F811
    p = uwaga.zapisz("j1", "logowanie", "Zaloguj się.", "sklep.example", "teams:T1:U1", WLASCICIEL)
    assert not goscie.bez_wejscia(p) and "#przejmij=" in na_zywo.adres("j1")
    assert "#przejmij=" in json.dumps(teams.karta_prosby(p))


def test_kamil_nie_obiecuje_przycisku_ktorego_nie_bedzie(w_aplikacji, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zdalnie, "bez_ekranu", lambda: True)
    p = zlecenie(Gdzie("teams:T1:U1", "teams:T1", autor="U1"), kto="teams:T1:U1")
    otworz(p)
    tekst, blad = wywolaj(p, "przegladarka_pokaz_czlowiekowi", co="logowanie", powod="captcha", mimo_to=True)
    assert not blad and "Nie obiecuj przycisku" in tekst and goscie.bez_wejscia(uwaga.prosba(p.prosby[-1]))
