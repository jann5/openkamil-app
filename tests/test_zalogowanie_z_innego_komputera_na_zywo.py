"""„Zaloguj się tutaj” od początku do końca: laptop z oknem OpenKamil i osobny komputer, na którym pracuje Kamil.

Oba komputery to osobne programy z osobnymi danymi, między nimi jest przekaźnik (tests/przekaznik_probny.py), a strony
próbne stoją na tym Macu pod adresami *.example. Człowiek pisze zlecenie, klika „Zaloguj się tutaj”, loguje się na stronie
w okienku i klika „Udostępnij Kamilowi”. Najważniejsze jest znowu to, czego po próbie nie ma: hasła nigdzie, a zalogowania
nigdzie poza przeglądarką Kamila. Potrzebny zbudowany ekran aplikacji: OPENKAMIL_DIST_PROBY=<katalog dist>.
"""

import contextlib
import functools
import json
import os
import ssl
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from fastapi.testclient import TestClient

from openkamil import config, epoka_rozmow, narzedzia, telefon, telefon_api, uwaga
from openkamil.__main__ import migruj
from openkamil.przegladarka import na_zywo
from openkamil.przegladarka import narzedzia_przegladarki as npz

from .okno_na_zywo import electron, pierwsza_linia
from .przekaznik_probny import Przekaznik
from .test_logowanie_z_telefonu_na_zywo import _strona, popros, slady
from .test_przegladarka_na_zywo import _aplikacja, pytestmark, wywolaj  # noqa: F401 - pytestmark
from .test_telefon import H, para

LOGIN, HASLO = "ola.nowak@example.com", "Żółta-Łódka 77!&"
# To, co strona daje po zalogowaniu: tyle samo warte co hasło.
TRWALE, SESYJNE, ZAPISANE = "trwale-7c1f0a9be4", "sesyjne-93d2aa61f0", "zapisane-5be8c07d12"  # gitleaks:allow (wymyślone ciasteczka atrapy strony)
SEKRETY = (TRWALE, SESYJNE, ZAPISANE)
EKRAN = os.environ.get("OPENKAMIL_DIST_PROBY", "")
ZRZUTY = os.environ.get("OPENKAMIL_ZRZUTY", "")
# Ta sama próba po angielsku: OPENKAMIL_JEZYK_PROBY=en.
JEZYK = os.environ.get("OPENKAMIL_JEZYK_PROBY", "pl")
PO_ANGIELSKU = {
    "Zaloguj się tutaj": "Sign in here",
    "Udostępnij Kamilowi": "Share with Kamil",
    "Anuluj": "Cancel",
    "Kamil czeka, aż się zalogujesz.": "Kamil is waiting for you to sign in.",
    "Zaloguj przez Konto Próbne": "Continue with Test Account",
    "Zaloguj przez": "Continue with",
    "Zaloguj się do sklepu": "Sign in to the shop",
    "Zaloguj się na": "Sign in to",
    "Zaloguj się do notatek": "Sign in to notes",
    "Zaloguj się do kalendarza": "Sign in to the calendar",
    "Zaloguj się do banku": "Sign in to the bank",
    "Masz 3 zamówienia": "You have 3 orders",
    "Masz 3 notatki": "You have 3 notes",
    "Masz 3 spotkania": "You have 3 meetings",
    "Masz 3": "You have 3",
    "Twoje konto": "Your account",
    "Hasło <": "Password <",
    "E-mail": "Email",
    ">Zaloguj<": ">Sign in<",
    "Saldo": "Balance",
    "Sprawdź moje konto.": "Check my account.",
    "Potrzebuję Twojego zalogowania.": "I need you to sign in.",
    "Mac w biurze": "Office Mac",
}


def tr(tekst: str) -> str:
    if JEZYK == "en":
        for pl, en in PO_ANGIELSKU.items():
            tekst = tekst.replace(pl, en)
    return tekst


def _tls(katalog: Path) -> ssl.SSLContext:
    """Certyfikat na czas próby; oba programy przyjmują go przez --ignore-certificate-errors."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    klucz = ec.generate_private_key(ec.SECP256R1())
    nazwa = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "proba.example")])
    teraz = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(nazwa)
        .issuer_name(nazwa)
        .public_key(klucz.public_key())
        .serial_number(1)
        .not_valid_before(teraz - timedelta(days=1))
        .not_valid_after(teraz + timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("*.example")]), critical=False)
        .sign(klucz, hashes.SHA256())
    )
    plik = katalog / "tls.pem"
    plik.write_bytes(
        klucz.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        + cert.public_bytes(serialization.Encoding.PEM)
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(plik)
    return ctx


FORMULARZ = """<form method="post" action="/login"><p><label>E-mail <input name="login" type="email" autocomplete="username"></label></p>
<p><label>Hasło <input name="haslo" type="password" autocomplete="current-password"></label></p><button>Zaloguj</button></form>"""
# Zalogowanie w pamięci strony (localStorage), razem z dużymi zapisanymi danymi: paczka idzie w kilku częściach.
W_PAMIECI = """<form id="f"><p><label>E-mail <input name="login" type="email"></label></p><p><label>Hasło <input name="haslo" type="password"></label></p>
<button>Zaloguj</button></form><script>
const kawalek = () => Array.from(crypto.getRandomValues(new Uint8Array(37500)), (b) => b.toString(16).padStart(2, '0')).join('');
const los = () => kawalek() + kawalek();
document.getElementById('f').addEventListener('submit', async (e) => { e.preventDefault();
  const r = await fetch('/wejdz', { method: 'POST', body: new URLSearchParams(new FormData(e.target)) });
  localStorage.setItem('token', await r.text()); localStorage.setItem('notatki', los()); location.assign('/konto'); });</script>"""
Z_PAMIECI = """<div id="t"></div><script>
fetch('/moje', { headers: { Authorization: localStorage.getItem('token') || '' } }).then(async (r) => r.ok ? (document.getElementById('t').innerHTML = await r.text()) : location.replace('/login'));
</script>"""
OKIENKO = """<button id="z">Zaloguj przez Konto Próbne</button><script>
document.getElementById('z').onclick = () => window.open('https://konto.example/login', 'logowanie', 'width=480,height=600');
addEventListener('message', (e) => e.origin === 'https://konto.example' && location.assign('/wroc'));</script>"""
# Strona wiąże zalogowanie z tym komputerem: klucz jest tylko w karcie, w której ktoś się logował (sessionStorage).
Z_KLUCZEM = FORMULARZ.replace("<form ", """<form onsubmit="sessionStorage.setItem('klucz', '1')" """)
TYLKO_TU = "<p>Saldo: 1 200 zł</p><script>if (!sessionStorage.getItem('klucz')) location.replace('/login');</script>"
KONTO = "<p>Masz 3 zamówienia.</p>"


class Strony(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    opoznienie = 0.0
    hasla: list[str] = []

    def log_message(self, *_):
        pass

    def _daj(self, html="", kod=200, ciastka=(), **naglowki):
        time.sleep(Strony.opoznienie)
        dane = tr(html).encode()
        self.send_response(kod)
        for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(dane)), **naglowki}.items():
            self.send_header(k, v)
        for c in ciastka:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(dane)

    def _ma(self, *wartosci) -> bool:
        return all(w in (self.headers.get("Cookie") or "") for w in wartosci)

    def do_GET(self):  # noqa: N802
        kto, s = self.headers["Host"].split(".")[0], self.path.split("?")[0]
        do_loginu = functools.partial(self._daj, kod=303, Location="/login")
        if kto == "sklep":
            if s == "/login":
                return self._daj(_strona("Zaloguj się do sklepu", FORMULARZ))
            return self._daj(_strona("Twoje konto", KONTO)) if self._ma(TRWALE, SESYJNE) else do_loginu()
        if kto == "notatki":
            if s == "/moje":
                ok = self.headers.get("Authorization") == ZAPISANE
                return self._daj("<p>Masz 3 notatki.</p>" if ok else "", 200 if ok else 401)
            return self._daj(
                _strona("Zaloguj się do notatek", W_PAMIECI) if s == "/login" else _strona("Notatki", Z_PAMIECI)
            )
        if kto == "kalendarz":
            if s == "/login":
                return self._daj(_strona("Zaloguj się do kalendarza", OKIENKO))
            if s == "/wroc":
                return self._daj("", 303, [f"k={SESYJNE}; Path=/; Secure; HttpOnly; SameSite=Lax"], Location="/konto")
            return self._daj(_strona("Kalendarz", "<p>Masz 3 spotkania.</p>")) if self._ma(SESYJNE) else do_loginu()
        if kto == "konto":
            koniec = "<script>opener.postMessage('ok', 'https://kalendarz.example'); close();</script>"
            return self._daj(_strona("Konto Próbne", FORMULARZ) if s == "/login" else koniec)
        if kto == "bank":
            if s == "/login":
                return self._daj(_strona("Zaloguj się do banku", Z_KLUCZEM))
            return self._daj(_strona("Twoje konto", TYLKO_TU)) if self._ma(TRWALE) else do_loginu()
        return self._daj("Nie ma", 404)

    def do_POST(self):  # noqa: N802
        d = parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())
        Strony.hasla.append(d["haslo"][0])
        if self.path == "/wejdz":
            return self._daj(ZAPISANE)
        ciastka = [
            f"stale={TRWALE}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=864000",
            f"s={SESYJNE}; Path=/; Secure; HttpOnly",
        ]
        return self._daj("", 303, ciastka, Location="/konto")


class Ekran(SimpleHTTPRequestHandler):
    """Ekran aplikacji na laptopie i jedyne pytanie, na które odpowiada tu tutejszy program: gdzie pracuje Kamil."""

    okno: dict = {}

    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        if not self.path.startswith("/ai/"):
            return super().do_GET()
        dane = json.dumps(Ekran.okno if self.path == "/ai/okno" else {}).encode()
        self.send_response(200 if self.path == "/ai/okno" else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)


class Laptop:
    """Drugi Electron. `kod` robi to, co człowiek: klika i pisze w oknie aplikacji albo w okienku logowania."""

    def __init__(self, dane: Path, ekran: str, flagi):
        self.dane = dane
        dane.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ELECTRON_", "OPENKAMIL_"))}
        self.proces = subprocess.Popen(  # noqa: S603 - Electron z testu i nasz skrypt
            [str(electron()), str(Path(__file__).with_name("laptop_probny.js")), f"--dane={dane}", f"--ekran={ekran}"]
            + list(flagi),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=(dane / "stderr.log").open("w"),
            env=env,
            text=True,
            encoding="utf-8",
        )
        assert pierwsza_linia(self.proces, 60), "laptop nie wstał"

    def __call__(self, co, **reszta):
        self.proces.stdin.write(json.dumps({"co": co, **reszta}) + "\n")
        self.proces.stdin.flush()
        odp = json.loads(self.proces.stdout.readline())
        assert "blad" not in odp, odp
        return odp["wynik"]

    def kod(self, kod, gdzie="aplikacja"):
        return self("kod", gdzie=gdzie, kod=kod)

    def tekst(self, gdzie="aplikacja") -> str:
        with contextlib.suppress(AssertionError):  # strona właśnie się zmienia
            return self.kod("document.body ? document.body.innerText : ''", gdzie) or ""
        return ""

    def czekaj(self, *slowa, gdzie="aplikacja", limit=30) -> str:
        koniec, slowa = time.time() + limit, [tr(s) for s in slowa]
        while True:
            t = self.tekst(gdzie)
            if any(s in t for s in slowa):
                return next(s for s in slowa if s in t)
            assert time.time() < koniec, f"nie ma {slowa} w: {t[-900:]}"
            time.sleep(0.2)

    def kliknij(self, napis, gdzie="aplikacja"):
        napis = tr(napis)
        ok = self.kod(
            f"(() => {{ const b = [...document.querySelectorAll('button, a')].filter((x) => x.innerText.trim() === {json.dumps(napis)} && !x.disabled).at(-1);"
            " b?.click(); return !!b; })()",
            gdzie,
        )
        assert ok, f"nie ma przycisku „{napis}” w: {self.tekst(gdzie)[-900:]}"

    def zaloguj(self, gdzie="strona"):
        self.kod(
            f"""(() => {{ const f = document.forms[0]; f.elements.login.value = {json.dumps(LOGIN)};
            f.elements.haslo.value = {json.dumps(HASLO)}; f.querySelector('button').click(); }})()""",
            gdzie,
        )

    def zrzut(self, nazwa, gdzie="aplikacja"):
        """Jasny i ciemny wygląd tego samego miejsca."""
        for motyw in ("ciemny", "jasny") if ZRZUTY else ():
            self("motyw", ciemny=motyw == "ciemny")
            time.sleep(0.6)  # przejścia na ekranie
            self("zrzut", gdzie=gdzie, plik=str(Path(ZRZUTY) / f"{nazwa}-{JEZYK}-{motyw}.png"))

    def zamknij(self):
        self.proces.stdin.close()
        try:
            self.proces.wait(15)
        except subprocess.TimeoutExpired:
            self.proces.kill()


def zrzut_kamila(nazwa):
    """To, co w tej chwili ma otwarte przeglądarka Kamila na tamtym komputerze."""
    if ZRZUTY:
        okno = npz.okno()
        (Path(ZRZUTY) / f"{nazwa}-{JEZYK}.png").write_bytes(okno.zrzut(okno.karta()))


@pytest.fixture
def dwa(tmp_path, monkeypatch, caplog):
    """Komputer Kamila (prawdziwa baza, droga przez przekaźnik, okno z przeglądarką) i laptop człowieka."""
    if not (Path(EKRAN) / "index.html").is_file() or not EKRAN:
        pytest.skip("brak zbudowanego ekranu aplikacji (OPENKAMIL_DIST_PROBY)")
    caplog.set_level("DEBUG")
    Strony.hasla, Strony.opoznienie = [], 0.0
    tls = _tls(tmp_path)
    strony = ThreadingHTTPServer(("127.0.0.1", 0), Strony)
    strony.socket = tls.wrap_socket(strony.socket, server_side=True)
    ekran = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Ekran, directory=EKRAN))
    for s in (strony, ekran):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    przekaznik = Przekaznik(tls)
    for k, v in {"OPENKAMIL_NARZEDZIE_PROBNE": "0", "OPENKAMIL_KATALOG_DANYCH": str(tmp_path / "kamil")}.items():
        monkeypatch.setenv(k, v)
    for modul, nazwa, wartosc in (
        (npz, "_okno", None),
        (uwaga, "_prosby", {}),
        (na_zywo, "_podglady", {}),
        (narzedzia, "_adres", "http://127.0.0.1:47999"),
    ):
        monkeypatch.setattr(modul, nazwa, wartosc)
    config.ustawienia.cache_clear()
    migruj()
    epoka_rozmow.przy_starcie()
    from openkamil.ai.api import _prosby_api
    from openkamil.app import utworz_api

    api = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers=H)

    def zapytaj(metoda, sciezka, cialo, jezyk):
        r = api.request(metoda, f"/ai{sciezka}", headers={"Accept-Language": jezyk}, json=cialo)
        return telefon_api.Odpowiedz(r.status_code, r.content, r.headers.get("X-Krok"))

    stan = {"adres": "", "praca": None, "odczyty": []}

    def wykonaj(tekst, _historia, _wybor=None, praca=None):  # noqa: ARG001
        """Zamiast modelu: te same narzędzia, które wybrałby Kamil."""
        w = {"dostawca": "claude", "ok": True, "szkice": [], "pliki": [], "formularze": [], "prosby": []}
        if stan["praca"] is None:
            stan["praca"], id_, _ = popros(stan["adres"], opis=tr(f"Zaloguj się na {stan['adres'].split('/')[2]}."))
            return {
                **w,
                "tekst": tr("Potrzebuję Twojego zalogowania."),
                "prosby": [p.model_dump() for p in _prosby_api([id_], tekst)],
            }
        odczyt, blad = wywolaj(stan["praca"], "przegladarka_odczyt")
        stan["odczyty"] += [tekst, odczyt]
        widzi = next((x.strip() for x in odczyt.splitlines() if tr("Masz 3") in x), "")
        return {**w, "tekst": widzi or f"Nie widzę konta. {blad}"}

    konta = [{"dostawca": "claude", "konto": None, "nazwa": "Claude", "zalogowany": True}]
    t = telefon.Telefony(
        tmp_path / "kamil",
        f"ws://127.0.0.1:{przekaznik.port}/przekaznik",
        "https://strona.test/start/",
        wykonaj,
        lambda: konta,
        api=zapytaj,
    )
    monkeypatch.setattr(telefon, "_telefony", t)
    pokoj, urz, _ = para(adres := t.paruj("Laptop Oli")["adres"])
    klucz = adres.partition("#para=")[2].split(".")[2]
    t.start()
    flagi = (
        "--ignore-certificate-errors",
        f"--host-resolver-rules=MAP *.example 127.0.0.1:{strony.server_address[1]},"
        f"MAP openkamil.com 127.0.0.1:{przekaznik.port_tls},MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
        "--disable-background-networking",
    )
    okno = _aplikacja(tmp_path, monkeypatch, ("--sejf-plik", *flagi))
    gdzie = {"id": "biuro", "nazwa": tr("Mac w biurze")}
    Ekran.okno = {"wlaczone": True, "uruchomienie": "1", "gdzie": gdzie, "mail": None, "urzadzenie": None}
    laptop = None
    try:
        next(okno)
        adres_ekranu = f"http://127.0.0.1:{ekran.server_address[1]}/index.html?w=aplikacja"
        # Najpierw sam obrazek spod tego adresu: aplikacja ma zastać gotowe zapisy okna, a nie dostać je w trakcie startu.
        laptop = Laptop(tmp_path / "laptop", adres_ekranu.replace("index.html?w=aplikacja", "favicon.svg"), flagi)
        zapis = {
            "ok-okno": json.dumps(gdzie),
            "ok-telefon-para": json.dumps(
                {"pokoj": pokoj, "urz": urz, "klucz": klucz, "dodano": int(time.time() * 1000)}
            ),
            "ok-jezyk": JEZYK,
            "ok-prefs": json.dumps({"motyw": "system"}),
        }
        laptop("jezyk", jezyk=JEZYK)
        laptop.kod(
            f"for (const [k, v] of Object.entries({json.dumps(zapis)})) localStorage.setItem(k, v); setTimeout(() => location.replace({json.dumps(adres_ekranu)}), 50); 1"
        )
        yield laptop, przekaznik, stan, t
        next(okno, None)
    finally:
        if laptop:
            laptop.zamknij()
        t._stop.set()
        przekaznik.zamknij()
        strony.shutdown()
        ekran.shutdown()
        config.ustawienia.cache_clear()


def zlec(laptop, stan, adres, tekst="Sprawdź moje konto."):
    """Człowiek pisze do Kamila na tamtym komputerze i dostaje prośbę o zalogowanie."""
    stan["adres"], tekst = adres, tr(tekst)
    koniec = time.time() + 40
    while not laptop.kod("!!document.querySelector('textarea')"):
        assert time.time() < koniec, laptop.tekst()[-900:]
        time.sleep(0.3)
    laptop.kod(
        f"""(() => {{ const p = document.querySelector('textarea');
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(p, {json.dumps(tekst)});
        p.dispatchEvent(new Event('input', {{ bubbles: true }}));
        setTimeout(() => document.querySelector('.ka-csend[type=submit]').click(), 200); }})()"""
    )
    laptop.czekaj("Zaloguj się tutaj", limit=60)


def nic_nie_zostalo(tmp_path, laptop, przekaznik, stan, t, caplog, capfd):
    """Hasła nie ma nigdzie. Zalogowanie jest tylko w przeglądarce Kamila, a z laptopa zniknęło całe."""
    otwarte = laptop("otwarte")
    assert otwarte["strony"] == [] and not [p for p in otwarte["profile"] if "logowanie" in p], otwarte
    zapisy = laptop.kod("JSON.stringify(Object.entries(localStorage)) + document.documentElement.outerHTML")
    tekst = caplog.text + "".join(capfd.readouterr()) + "".join(stan["odczyty"]) + "".join(przekaznik.widziane) + zapisy
    for s in (HASLO, *SEKRETY):
        assert s not in tekst, "sekret w dzienniku, rozmowie, przekaźniku albo w oknie aplikacji"
    assert slady(tmp_path, (HASLO,)) == []
    zle = [p for p in slady(tmp_path, SEKRETY) if not p.startswith("aplikacja-dane/")]
    assert zle == [], "zalogowanie poza przeglądarką Kamila"


@pytest.mark.parametrize(
    ("adres", "co_widzi"),
    [
        ("https://sklep.example/konto", "Masz 3 zamówienia"),
        ("https://notatki.example/konto", "Masz 3 notatki"),
        ("https://kalendarz.example/konto", "Masz 3 spotkania"),
    ],
    ids=["ciasteczka", "pamiec-strony", "okienko"],
)
def test_zalogowanie_z_laptopa(dwa, tmp_path, caplog, capfd, adres, co_widzi):
    laptop, przekaznik, stan, t = dwa
    zlec(laptop, stan, adres)
    laptop.zrzut("1-prosba")
    zrzut_kamila("kamil-1-czeka")
    laptop.kliknij("Zaloguj się tutaj")
    laptop.czekaj("E-mail", "Zaloguj przez", gdzie="strona")
    laptop.zrzut("2-okienko", "strona")
    laptop.zrzut("3-w-trakcie")
    if "kalendarz" in adres:
        laptop.kliknij("Zaloguj przez Konto Próbne", "strona")
        laptop.czekaj("E-mail", gdzie="drugie")
        laptop.zaloguj("drugie")
    else:
        laptop.zaloguj()
    laptop.czekaj("Masz 3", gdzie="strona")
    laptop.zrzut("4-zalogowany", "strona")
    laptop.zrzut("4-pasek", "pasek")
    laptop.kliknij("Udostępnij Kamilowi", "pasek")
    laptop.czekaj(co_widzi, limit=60)
    laptop.zrzut("5-kamil-pracuje")
    zrzut_kamila("kamil-2-zalogowany")
    assert Strony.hasla == [HASLO]
    if "notatki" in adres:
        assert len(przekaznik.duze) > 1, "duże zalogowanie miało pójść w częściach"
    nic_nie_zostalo(tmp_path, laptop, przekaznik, stan, t, caplog, capfd)


@pytest.mark.parametrize("doszla", [True, False], ids=["zerwane-po", "zerwane-przed"])
def test_wolne_i_zerwane_lacze(dwa, tmp_path, caplog, capfd, doszla):
    """Sekunda opóźnienia w każdą stronę, a łącze pada w środku wysyłki: człowiek nie robi nic drugi raz."""
    laptop, przekaznik, stan, t = dwa
    zlec(laptop, stan, "https://notatki.example/konto")
    przekaznik.opoznienie = 1.0
    przekaznik.zerwij_duze = {2: doszla}
    laptop.kliknij("Zaloguj się tutaj")
    laptop.czekaj("E-mail", gdzie="strona")
    laptop.zaloguj()
    laptop.czekaj("Masz 3", gdzie="strona")
    laptop.kliknij("Udostępnij Kamilowi", "pasek")
    laptop.czekaj("Masz 3 notatki", limit=90)
    assert len(przekaznik.duze) >= 2
    assert Strony.hasla == [HASLO]
    nic_nie_zostalo(tmp_path, laptop, przekaznik, stan, t, caplog, capfd)


def test_strona_nie_przyjmuje_przeniesionego_zalogowania(dwa, tmp_path, caplog, capfd):
    laptop, przekaznik, stan, t = dwa
    zlec(laptop, stan, "https://bank.example/konto")
    laptop.kliknij("Zaloguj się tutaj")
    laptop.czekaj("E-mail", gdzie="strona")
    laptop.zaloguj()
    laptop.czekaj("Saldo", gdzie="strona")
    laptop.kliknij("Udostępnij Kamilowi", "pasek")
    koniec = time.time() + 60
    while not laptop.kod("!!document.querySelector('input[type=password]')"):
        assert time.time() < koniec, laptop.tekst()[-900:]
        time.sleep(0.3)
    laptop.zrzut("6-nie-przyjela")
    assert stan["odczyty"] == [], "Kamil nie może myśleć, że już jest zalogowany"
    nic_nie_zostalo(tmp_path, laptop, przekaznik, stan, t, caplog, capfd)


@pytest.mark.parametrize("jak", ["anuluj", "ekran"])
def test_zamkniete_okienko_nie_zostawia_nic(dwa, tmp_path, caplog, capfd, jak):
    """Anulowanie i okno aplikacji wczytane od nowa: tymczasowy profil znika, a Kamil nadal czeka."""
    laptop, przekaznik, stan, t = dwa
    zlec(laptop, stan, "https://sklep.example/konto")
    laptop.kliknij("Zaloguj się tutaj")
    laptop.czekaj("E-mail", gdzie="strona")
    laptop.zaloguj()
    laptop.czekaj("Masz 3", gdzie="strona")
    if jak == "anuluj":
        laptop.kliknij("Anuluj", "pasek")
        laptop.czekaj("Kamil czeka, aż się zalogujesz.")
        laptop.zrzut("7-zamkniete")
    else:
        laptop.kod("setTimeout(() => location.reload(), 20); 1")
    time.sleep(1.5)
    assert next(iter(uwaga._prosby.values())).stan == uwaga.CZEKA
    nic_nie_zostalo(tmp_path, laptop, przekaznik, stan, t, caplog, capfd)
