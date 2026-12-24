# ruff: noqa: S105  (atrapy tokenów, nie prawdziwe sekrety)
"""P3: Gmail i Outlook przez OAuth. Atrapa dostawcy (wymiana kodu, odświeżanie) i atrapa serwera IMAP/SMTP, która
sprawdza XOAUTH2 na prawdziwym protokole. Nic nie łączy się z Google ani Microsoftem."""

import base64
import hashlib
import json
import smtplib
import socketserver
import threading
import time
import urllib.parse

import pytest

from openkamil import config
from openkamil.pamiec import BladPamieci
from openkamil.poczta import imap, konta, oauth, smtp

TOKEN = "ya29.dostep-testowy"
ODSWIEZANIE = "1//odswiezanie-testowe"


@pytest.fixture(autouse=True)
def klienci(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_GOOGLE_CLIENT_ID", "klient-google.apps.googleusercontent.com")
    monkeypatch.setenv("OPENKAMIL_GOOGLE_CLIENT_SECRET", "GOCSPX-niejawny")
    monkeypatch.setenv("OPENKAMIL_MICROSOFT_CLIENT_ID", "11111111-2222-3333-4444-555555555555")
    config.ustawienia.cache_clear()
    oauth._stany.clear()
    oauth._dostep.clear()
    yield
    config.ustawienia.cache_clear()


def id_token(**dane) -> str:
    def b64(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    return f"{b64({'alg': 'RS256'})}.{b64(dane)}.podpis"


class Dostawca:
    """Atrapa serwera tokenów: sprawdza PKCE i zapisuje żądania."""

    def __init__(self, monkeypatch):
        self.zadania: list[dict] = []
        self.wyzwania: dict[str, str] = {}
        self.odpowiedz: dict | Exception | None = None
        monkeypatch.setattr(oauth, "_post", self.post)

    def post(self, url, dane):
        self.zadania.append({"url": url, **dane})
        if isinstance(self.odpowiedz, Exception):
            raise self.odpowiedz
        if self.odpowiedz is not None:
            return self.odpowiedz
        if dane["grant_type"] == "authorization_code":
            wyzwanie = base64.urlsafe_b64encode(hashlib.sha256(dane["code_verifier"].encode()).digest())
            assert wyzwanie.rstrip(b"=").decode() == self.wyzwania[dane["code"]], "PKCE się nie zgadza"
            adres = "jan.biuro@gmail.com" if "google" in url else "jan@firma.onmicrosoft.com"
            return {"access_token": TOKEN, "expires_in": 3599, "refresh_token": ODSWIEZANIE, "id_token": id_token(email=adres, email_verified=True)}  # fmt: skip
        return {"access_token": TOKEN + "-nowy", "expires_in": 3599}


@pytest.fixture
def dostawca(monkeypatch):
    return Dostawca(monkeypatch)


def zaloguj(d: Dostawca, kto="google", kod="kod-1", **inne) -> tuple[konta.Konto, str]:
    adres = urllib.parse.urlsplit(oauth.zacznij(kto, 8123, **inne))
    q = dict(urllib.parse.parse_qsl(adres.query))
    d.wyzwania[kod] = q["code_challenge"]
    return oauth.dokoncz(q["state"], kod)


# --- logowanie --------------------------------------------------------------------------------------------------------
def test_bez_rejestracji_nie_ma_przyciskow(monkeypatch):
    monkeypatch.delenv("OPENKAMIL_GOOGLE_CLIENT_ID")
    monkeypatch.delenv("OPENKAMIL_MICROSOFT_CLIENT_ID")
    config.ustawienia.cache_clear()
    assert oauth.dostepni() == {"google": False, "microsoft": False}
    with pytest.raises(BladPamieci, match="hasłem do aplikacji"):
        oauth.zacznij("google", 8000)


def test_adres_logowania_z_pkce_i_powrotem_na_ten_komputer():
    g = urllib.parse.urlsplit(oauth.zacznij("google", 8123))
    q = dict(urllib.parse.parse_qsl(g.query))
    assert g.netloc == "accounts.google.com" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == "http://127.0.0.1:8123/ai/poczta/oauth/powrot"
    assert "https://mail.google.com/" in q["scope"] and q["access_type"] == "offline"
    assert "client_secret" not in q and len(q["state"]) >= 24

    m = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(oauth.zacznij("microsoft", 8123)).query))
    assert m["redirect_uri"] == "http://localhost:8123/ai/poczta/oauth/powrot"
    assert "offline_access" in m["scope"] and "https://outlook.office.com/SMTP.Send" in m["scope"]


def test_powrot_daje_konto_gmail_a_stan_jest_jednorazowy(dostawca):
    adres = urllib.parse.urlsplit(oauth.zacznij("google", 8123, nazwa="Jan", podpis="Jan, Biuro"))
    q = dict(urllib.parse.parse_qsl(adres.query))
    dostawca.wyzwania["kod-1"] = q["code_challenge"]
    k, sekret = oauth.dokoncz(q["state"], "kod-1")
    assert (k.adres, k.auth, k.imap_host, k.smtp_host, k.nazwa) == ("jan.biuro@gmail.com", "google", "imap.gmail.com", "smtp.gmail.com", "Jan")  # fmt: skip
    assert json.loads(sekret) == {"refresh_token": ODSWIEZANIE}
    assert dostawca.zadania[0]["client_secret"] == "GOCSPX-niejawny"
    assert dostawca.zadania[0]["redirect_uri"] == "http://127.0.0.1:8123/ai/poczta/oauth/powrot"
    with pytest.raises(BladPamieci, match="wygasło"):
        oauth.dokoncz(q["state"], "kod-1")
    with pytest.raises(BladPamieci, match="wygasło"):
        oauth.dokoncz("obcy-stan", "kod-1")


def test_outlook_bez_sekretu_klienta(dostawca):
    k, _ = zaloguj(dostawca, "microsoft")
    assert k.auth == "microsoft" and k.smtp_host == "smtp.office365.com" and k.tls_smtp == "starttls"
    assert "client_secret" not in dostawca.zadania[0]


def test_stan_wygasa_po_10_minutach(dostawca, monkeypatch):
    adres = urllib.parse.urlsplit(oauth.zacznij("google", 8123))
    stan = dict(urllib.parse.parse_qsl(adres.query))["state"]
    teraz = time.time()
    monkeypatch.setattr(oauth.time, "time", lambda: teraz + 601)
    with pytest.raises(BladPamieci, match="wygasło"):
        oauth.dokoncz(stan, "kod")
    assert dostawca.zadania == []


def test_niepotwierdzony_adres_i_brak_tokenu_odswiezania(dostawca):
    dostawca.odpowiedz = {"access_token": "x", "refresh_token": "r", "id_token": id_token(email="a@b.pl", email_verified=False)}  # fmt: skip
    with pytest.raises(BladPamieci, match="nie jest potwierdzony"):
        zaloguj(dostawca)
    dostawca.odpowiedz = {"access_token": "x", "id_token": id_token(email="a@b.pl")}
    with pytest.raises(BladPamieci, match="tokenu odświeżania"):
        zaloguj(dostawca, kod="kod-2")


# --- token dostępu ----------------------------------------------------------------------------------------------------
def test_token_z_pamieci_odswiezany_po_wygasnieciu_i_nie_w_pliku(dostawca, monkeypatch):
    k, sekret = zaloguj(dostawca)
    k = konta.dodaj(k, sekret)
    plik = config.ustawienia().katalog_danych / "poczta" / "konta.json"
    assert ODSWIEZANIE not in plik.read_text() and TOKEN not in plik.read_text()

    assert oauth.token_dostepu(k) == TOKEN and len(dostawca.zadania) == 1  # z logowania, bez nowego żądania
    teraz = time.time()
    monkeypatch.setattr(oauth.time, "time", lambda: teraz + 3600)
    assert oauth.token_dostepu(k) == TOKEN + "-nowy"
    assert (
        dostawca.zadania[-1]["grant_type"] == "refresh_token" and dostawca.zadania[-1]["refresh_token"] == ODSWIEZANIE
    )
    assert oauth.token_dostepu(k) == TOKEN + "-nowy" and len(dostawca.zadania) == 2


def test_microsoft_wymienia_token_odswiezania_i_nowy_jest_zapisany(dostawca):
    k, sekret = zaloguj(dostawca, "microsoft")
    k = konta.dodaj(k, sekret)
    oauth._dostep.clear()
    dostawca.odpowiedz = {"access_token": "nowy-dostep", "expires_in": 3600, "refresh_token": "nowe-odswiezanie"}
    assert oauth.token_dostepu(k) == "nowy-dostep"
    assert json.loads(konta.haslo(k)) == {"refresh_token": "nowe-odswiezanie"}


def test_cofniety_dostep_mowi_co_zrobic(dostawca):
    k, sekret = zaloguj(dostawca)
    k = konta.dodaj(k, sekret)
    oauth._dostep.clear()
    dostawca.odpowiedz = BladPamieci("dostawca odrzucił logowanie (invalid_grant)")
    with pytest.raises(BladPamieci, match="Gmail nie daje już dostępu.*Ustawienia → Aplikacje i poczta"):
        oauth.token_dostepu(k)


# --- atrapa serwera IMAP/SMTP z XOAUTH2 -------------------------------------------------------------------------------
class Atrapa(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    odmowa = b"5.7.8 zly token"

    def __init__(self, obsluga, token):
        self.token = token
        self.logowania: list[str] = []
        super().__init__(("127.0.0.1", 0), obsluga)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def sprawdz(self, b64: bytes) -> bool:
        tekst = base64.b64decode(b64).decode()
        self.logowania.append(tekst)
        return tekst == oauth.xoauth2("jan.biuro@gmail.com", self.token)


class Imap(socketserver.StreamRequestHandler):
    def handle(self):
        pisz = self.wfile.write
        pisz(b"* OK atrapa\r\n")
        while linia := self.rfile.readline():
            tag, polecenie, *_ = linia.decode().split(" ", 2) + [""]
            polecenie = polecenie.strip().upper()
            if polecenie == "CAPABILITY":
                pisz(b"* CAPABILITY IMAP4rev1 AUTH=XOAUTH2\r\n" + f"{tag} OK gotowe\r\n".encode())
            elif polecenie == "AUTHENTICATE":
                pisz(b"+ \r\n")
                if self.server.sprawdz(self.rfile.readline().strip()):
                    pisz(f"{tag} OK zalogowano\r\n".encode())
                else:
                    pisz(b"+ " + base64.b64encode(b'{"status":"401"}') + b"\r\n")
                    self.rfile.readline()
                    pisz(f"{tag} NO [AUTHENTICATIONFAILED] zly token\r\n".encode())
            elif polecenie == "LOGOUT":
                pisz(b"* BYE\r\n" + f"{tag} OK gotowe\r\n".encode())
                return
            else:
                pisz(f"{tag} BAD nie\r\n".encode())


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        pisz = self.wfile.write
        pisz(b"220 atrapa ESMTP\r\n")
        while linia := self.rfile.readline():
            t = linia.decode().strip()
            if t.upper().startswith("EHLO"):
                pisz(b"250-atrapa\r\n250 AUTH XOAUTH2\r\n")
            elif t.upper().startswith("AUTH XOAUTH2 "):
                if self.server.sprawdz(t.split(" ", 2)[2].encode()):
                    pisz(b"235 2.7.0 OK\r\n")
                else:
                    pisz(b"334 " + base64.b64encode(b'{"status":"400"}') + b"\r\n")
                    self.rfile.readline()
                    pisz(b"535 " + self.server.odmowa + b"\r\n")
            elif t.upper() == "QUIT":
                pisz(b"221 bye\r\n")
                return
            else:
                pisz(b"502 nie\r\n")


def konto_atrapy(imap_port=1, smtp_port=1) -> konta.Konto:
    return konta.Konto(
        id="gmail-test", adres="jan.biuro@gmail.com", nazwa="Jan", imap_host="127.0.0.1", imap_port=imap_port,
        smtp_host="127.0.0.1", smtp_port=smtp_port, login="jan.biuro@gmail.com", tls="brak", auth="google",
    )  # fmt: skip


def test_imap_loguje_tokenem_xoauth2(dostawca):
    _, sekret = zaloguj(dostawca)
    serwer = Atrapa(Imap, TOKEN)
    try:
        with imap.Skrzynka(konto_atrapy(imap_port=serwer.server_address[1]), haslo=sekret):
            pass
        assert serwer.logowania == [oauth.xoauth2("jan.biuro@gmail.com", TOKEN)]
        serwer.token = "inny"
        with pytest.raises(BladPamieci, match="nie przyjął dostępu \\(token OAuth\\)"):
            imap.Skrzynka(konto_atrapy(imap_port=serwer.server_address[1]), haslo=sekret).__enter__()
    finally:
        serwer.shutdown()
        serwer.server_close()


def test_smtp_loguje_tokenem_xoauth2(dostawca):
    _, sekret = zaloguj(dostawca)
    serwer = Atrapa(Smtp, TOKEN)
    try:
        s = smtp._polacz_smtp(konto_atrapy(smtp_port=serwer.server_address[1]), sekret)
        smtp._zamknij(s)
        assert serwer.logowania == [oauth.xoauth2("jan.biuro@gmail.com", TOKEN)]
        serwer.token = "inny"
        with pytest.raises(BladPamieci, match="nie przyjęła logowania do .*połącz skrzynkę jeszcze raz") as e:
            smtp._polacz_smtp(konto_atrapy(smtp_port=serwer.server_address[1]), sekret)
        assert e.value.krok == "zaloguj"
        # Dobry token, ale poczta ma wyłączone wysyłanie z programów: ponowne logowanie nic nie da.
        for serwer.odmowa in (
            b"5.7.139 Authentication unsuccessful, SmtpClientAuthentication is disabled for the Tenant.",
            b"5.7.139 Authentication unsuccessful, SmtpClientAuthentication is disabled for the Mailbox.",
            b"5.7.139 Authentication unsuccessful, the request did not meet the criteria. Contact your administrator.",
        ):
            with pytest.raises(BladPamieci, match="wyłączone wysyłanie.*Authenticated SMTP") as e:
                smtp._polacz_smtp(konto_atrapy(smtp_port=serwer.server_address[1]), sekret)
            assert e.value.krok == "wlacz"
    finally:
        serwer.shutdown()
        serwer.server_close()


# --- aplikacja --------------------------------------------------------------------------------------------------------
@pytest.fixture
def api():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openkamil.ai import api as modul

    app = FastAPI()
    app.include_router(modul.router)
    return TestClient(app, base_url="http://127.0.0.1:8123", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"})


def test_api_polacz_gmail_od_przycisku_do_skrzynki(api, dostawca, monkeypatch):
    sprawdzone = []
    monkeypatch.setattr(imap, "sprawdz_polaczenie", lambda k, s: sprawdzone.append((k.adres, s)) or [])
    assert api.get("/ai/poczta/oauth").json() == {"google": True, "microsoft": True}
    r = api.post("/ai/poczta/oauth/google", json={"nazwa": "Jan", "podpis": "Jan"})
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.json()["adres"]).query))
    assert q["redirect_uri"] == "http://127.0.0.1:8123/ai/poczta/oauth/powrot"
    dostawca.wyzwania["kod-9"] = q["code_challenge"]

    r = api.get("/ai/poczta/oauth/powrot", params={"state": q["state"], "code": "kod-9"})
    assert r.status_code == 200 and "Połączono: jan.biuro@gmail.com" in r.text
    assert ODSWIEZANIE not in r.text and TOKEN not in r.text
    assert sprawdzone == [("jan.biuro@gmail.com", json.dumps({"refresh_token": ODSWIEZANIE}))]
    (s,) = api.get("/ai/poczta").json()
    assert s["auth"] == "google" and s["adres"] == "jan.biuro@gmail.com" and ODSWIEZANIE not in json.dumps(s)

    r = api.get("/ai/poczta/oauth/powrot", params={"state": q["state"], "code": "kod-9"})
    assert r.status_code == 400 and "wygasło" in r.text  # drugi raz ten sam powrót nie przejdzie


def test_api_powrot_z_bledem_i_obcy_stan_nic_nie_zapisuja(api, dostawca):
    r = api.post("/ai/poczta/oauth/microsoft")
    stan = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.json()["adres"]).query))["state"]
    r = api.get("/ai/poczta/oauth/powrot", params={"state": stan, "error": "access_denied"})
    assert r.status_code == 400 and "przerwane" in r.text and stan not in oauth._stany
    r = api.get("/ai/poczta/oauth/powrot", params={"state": "podrobiony", "code": "x"})
    assert r.status_code == 400 and dostawca.zadania == [] and konta.lista() == []


def test_api_start_tylko_z_okna_aplikacji(api):
    r = api.post("/ai/poczta/oauth/google", headers={"Origin": "https://zla.example"})
    assert r.status_code == 403 and oauth._stany == {}


@pytest.mark.parametrize(
    ("blad", "odrzucone"),
    [
        (smtplib.SMTPAuthenticationError(535, b"zle haslo"), True),
        (smtplib.SMTPNotSupportedError("brak wspolnej metody"), True),
        (smtplib.SMTPAuthenticationError(454, b"za duzo prob"), False),
        (smtplib.SMTPServerDisconnected("rozlaczyl"), False),
        (TimeoutError(), False),
        (ConnectionResetError(), False),
    ],
)
def test_do_ponownego_logowania_wysyla_tylko_prawdziwa_odmowa(blad, odrzucone):
    assert smtp._odrzucil_logowanie(blad) is odrzucone
