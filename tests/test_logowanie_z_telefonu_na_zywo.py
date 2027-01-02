"""Logowanie z telefonu na prawdziwym oknie aplikacji: siedem rodzajów logowania na lokalnych stronach.

Telefon jest tu zwykłym klientem tego samego szyfrowanego kanału. Strony celowo zdradzają wpisane hasło (pokazują je w
treści), bo najważniejsze jest to, czego po próbie nie ma: hasła i kodu w bazie, dzienniku, plikach aplikacji, kanale
telefonu ani w niczym, co czyta Kamil. Próba jest pomijana bez Electrona (jak test_przegladarka_na_zywo.py).
"""

import base64
import contextlib
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from openkamil import config, narzedzia, telefon, uwaga
from openkamil.__main__ import migruj
from openkamil.przegladarka import na_zywo
from openkamil.przegladarka import narzedzia_przegladarki as npz

from .test_logowanie_z_telefonu import Telefon
from .test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, _aplikacja, pytestmark, wywolaj  # noqa: F401 - pytestmark
from .test_telefon import kamil  # noqa: F401 - fixture

LOGIN, HASLO, KOD = "ola.nowak@example.com", "Żółta-Łódka 77!&", "481516"


def _strona(tytul: str, tresc: str) -> str:
    return (
        f'<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>{tytul}</title><style>'
        "body{font:18px system-ui;max-width:420px;margin:60px auto}input{font:inherit;padding:10px;width:100%}"
        "button{font:inherit;padding:10px 24px;margin-top:12px}.k input{width:44px;margin-right:6px}</style></head>"
        f"<body><h1>{tytul}</h1>{tresc}</body></html>"
    )


def _formularz(dokad: str, blad: str = "") -> str:
    return f"""{blad}<form method="post" action="{dokad}"><p><label>E-mail <input name="login" type="email" autocomplete="username"></label></p>
<p><label>Hasło <input id="h" name="haslo" type="password" autocomplete="current-password"></label></p><button>Zaloguj</button></form>
<p id="echo"></p><script>document.getElementById('h').addEventListener('input', (e) => (document.getElementById('echo').textContent = 'Wpisano: ' + e.target.value));</script>"""


KROKI = """<form id="f"><p id="m"><label>E-mail <input id="mail" type="email" autocomplete="username"></label></p>
<p id="p" hidden><label>Hasło <input id="haslo" type="password"></label></p><button>Dalej</button></form><script>
const e = (id) => document.getElementById(id);
e('f').addEventListener('submit', (z) => { z.preventDefault();
  if (e('p').hidden) setTimeout(() => { e('m').hidden = true; e('p').hidden = false; }, 900);
  else fetch('/przyjmij', { method: 'POST', body: new URLSearchParams({ login: e('mail').value, haslo: e('haslo').value }) }).then(() => location.assign('/panel'));
});</script>"""
KRATKI = """<p>Wysłaliśmy kod na adres e-mail.</p><form class="k" method="post" action="/kod">%s<input type="hidden" name="kod"></form><script>
const k = [...document.querySelectorAll('input[maxlength]')];
k.forEach((p, i) => p.addEventListener('input', () => { if (p.value && k[i + 1]) k[i + 1].focus();
  if (k.every((x) => x.value)) { document.querySelector('[name=kod]').value = k.map((x) => x.value).join(''); document.forms[0].submit(); } }));
</script>""" % ("<input maxlength='1' inputmode='numeric' aria-label='Cyfra'>" * 6)
CIEN = """<div id="d"></div><script>const r = document.getElementById('d').attachShadow({ mode: 'open' });
r.innerHTML = '<label>Nazwa użytkownika <input id="u" autocomplete="username"></label><label>Hasło <input id="h" type="password"></label><button id="b">Zaloguj</button>';
const g = (i) => r.getElementById(i), wyslij = () => fetch('/przyjmij', { method: 'POST', body: new URLSearchParams({ login: g('u').value, haslo: g('h').value }) }).then(() => location.assign('/panel'));
g('b').addEventListener('click', wyslij); g('h').addEventListener('keydown', (e) => e.key === 'Enter' && wyslij());</script>"""
ZAGADKA = _formularz("/przyjmij-i-panel").replace(
    "<button>", '<iframe src="/captcha" width="304" height="78"></iframe><br><button>'
)

# Złe hasło zostaje w polu, a „oko” strony zamienia je w zwykły tekst: to samo pole albo nowe z tą samą treścią.
OKO = """<form id="f"><p><label>E-mail <input id="mail" type="email" autocomplete="username"></label></p>
<p><label>Hasło <input id="haslo" type="password"></label></p><button>Zaloguj</button></form><p id="b" role="alert" class="error"></p><script>
const e = (id) => document.getElementById(id);
e('f').addEventListener('submit', (z) => { z.preventDefault(); e('b').textContent = 'Nieprawidłowe hasło.';
  if (%s) { const n = e('haslo').cloneNode(); n.type = 'text'; n.value = e('haslo').value; e('haslo').replaceWith(n); } else e('haslo').type = 'text'; });
setInterval(() => fetch('/oko/pole', { method: 'POST', body: new URLSearchParams({ pole: 'x' + e('haslo').value }) }), 200);</script>"""
PLATNOSC = """<p>Sklep Przykład</p><p>Kwota: 149,00 PLN</p><p>Kod wysłaliśmy SMS-em. Wpisz go, żeby potwierdzić płatność.</p>
<form method="post" action="/kod"><label>Kod <input name="kod" inputmode="numeric" autocomplete="one-time-code" maxlength="6"></label><button>Potwierdź</button></form>"""


class Serwis(BaseHTTPRequestHandler):
    przyjete: list[dict] = []
    zgoda = 0.0
    oko = ""  # co stoi teraz w polu hasła na stronie z „okiem”

    def log_message(self, *_):
        pass

    def _daj(self, html: str, kod: int = 200, **naglowki):
        dane = html.encode()
        self.send_response(kod)
        for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(dane)), **naglowki}.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):  # noqa: N802
        s = self.path.split("?")[0]
        if s == "/http":
            auth = self.headers.get("Authorization", "")
            if not auth:
                return self._daj("Zaloguj się", 401, WWW_Authenticate='Basic realm="Archiwum", charset="UTF-8"')
            login, _, haslo = base64.b64decode(auth.removeprefix("Basic ")).decode().partition(":")
            Serwis.przyjete.append({"login": login, "haslo": haslo})
            return self._daj(_strona("Archiwum", "<p>Lista plików.</p>"))
        if s == "/zgoda/czekaj":
            return self._daj("tak" if time.time() > Serwis.zgoda else "nie")
        strony = {
            "/jeden/login": _strona("Zaloguj się do sklepu", _formularz("/jeden/kod")),
            "/kroki/login": _strona("Zaloguj się do konta", KROKI),
            "/kratki/login": _strona("Zaloguj się do banku", _formularz("/kratki/kod")),
            "/zgoda/login": _strona("Zaloguj się do poczty", _formularz("/zgoda/telefon")),
            "/cien/login": _strona("Panel klienta", CIEN),
            "/oko/login": _strona("Zaloguj się do klubu", OKO % "false"),
            "/oko-nowe/login": _strona("Zaloguj się do klubu", OKO % "true"),
            "/platnosc": _strona("Potwierdzenie", PLATNOSC),
            "/zagadka/login": _strona("Zaloguj się do forum", ZAGADKA),
            "/captcha": "<body style='font:16px system-ui'><label><input type=checkbox> Nie jestem robotem</label></body>",
            "/panel": _strona("Twoje konto", "<p>Witaj, masz 3 zamówienia.</p>"),
        }
        return self._daj(strony.get(s, "Nie ma"), 200 if s in strony else 404)

    def do_POST(self):  # noqa: N802
        surowe = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        d = {k: v[0] for k, v in parse_qs(surowe).items()}
        if self.path == "/oko/pole":
            Serwis.oko = d["pole"][1:]
            return self._daj("ok")
        Serwis.przyjete.append(d)
        s = self.path
        if s == "/jeden/kod" and d.get("haslo") != HASLO:
            zle = '<p role="alert" class="error">Nieprawidłowy e-mail lub hasło.</p>'
            return self._daj(_strona("Zaloguj się do sklepu", _formularz("/jeden/kod", zle)))
        if s == "/jeden/kod":
            pole = '<p>Kod wysłaliśmy SMS-em na numer ***123.</p><form method="post" action="/kod"><label>Kod <input name="kod" inputmode="numeric" autocomplete="one-time-code" maxlength="6"></label><button>Potwierdź</button></form>'
            return self._daj(_strona("Wpisz kod", pole))
        if s == "/kratki/kod":
            return self._daj(_strona("Potwierdź, że to Ty", KRATKI))
        if s == "/zgoda/telefon":
            Serwis.zgoda = time.time() + 5
            skrypt = "<script>setInterval(() => fetch('/zgoda/czekaj').then((r) => r.text()).then((t) => t === 'tak' && location.assign('/panel')), 500)</script>"
            return self._daj(
                _strona(
                    "Sprawdź telefon",
                    "<p>Otwórz aplikację Poczta i wybierz ten numer.</p><p style='font-size:48px'>42</p>" + skrypt,
                )
            )
        if s == "/przyjmij":
            return self._daj("ok")
        return self._daj("", 303, Location="/panel")


@pytest.fixture
def dom(tmp_path, monkeypatch, kamil):  # noqa: F811
    """Okno aplikacji, sparowany telefon i adres stron; baza jest prawdziwa."""
    if not shutil.which("node"):
        pytest.skip("brak node")
    Serwis.przyjete = []
    s = ThreadingHTTPServer(("127.0.0.1", 0), Serwis)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "0")
    monkeypatch.setattr(npz, "_okno", None)
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(na_zywo, "_podglady", {})
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47999")
    config.ustawienia.cache_clear()
    migruj()
    t, _ = kamil
    t.api = lambda *a, **k: None
    monkeypatch.setattr(telefon, "_telefony", t)
    okno = _aplikacja(tmp_path, monkeypatch, ("--sejf-plik",))
    try:
        next(okno)
        yield t, f"http://127.0.0.1:{s.server_address[1]}"
        next(okno, None)
    finally:
        s.shutdown()
        config.ustawienia.cache_clear()


def popros(adres: str, powod: str = "logowanie", opis: str = "Zaloguj się."):
    """Kamil trafia na logowanie i prosi człowieka. Zwraca pracę, numer prośby i bilet z przycisku."""
    p = narzedzia.Praca(GDZIE, przeglad=True, kto=ANIA, miejsce=WATEK)
    wywolaj(p, "przegladarka_otworz", adres=adres)
    tekst, blad = wywolaj(p, "przegladarka_pokaz_czlowiekowi", co="logowanie", powod=powod, mimo_to=True, opis=opis)
    assert not blad, tekst
    link = na_zywo.adres(p.prosby[-1])
    return p, p.prosby[-1], link.rpartition("=")[2] if "#przejmij=" in link else link.rpartition("/")[2]


def stan(tel: Telefon, bilet: str, *kroki: str, limit: float = 25) -> dict:
    """Czeka, aż karta na telefonie dojdzie do jednego z kroków."""
    koniec = time.time() + limit
    while True:
        o = tel("login_stan", bilet=bilet)
        s = o.get("logowanie") or {}
        if s.get("krok") in kroki or time.time() > koniec:
            assert s.get("krok") in kroki, o
            return s
        time.sleep(0.25)


def slady(katalog, wpisane=(HASLO, KOD)) -> list[str]:
    """Pliki, w których zostało hasło albo kod (też zapisane jak w adresie albo base64)."""
    from urllib.parse import quote, quote_plus

    szukane = {w.encode(k) for x in wpisane for w in (x, quote(x), quote_plus(x)) for k in ("utf-8", "utf-16-le")}
    szukane |= {base64.b64encode(x.encode())[:-4] for x in wpisane}
    znalezione = []
    for plik in katalog.rglob("*"):
        with contextlib.suppress(OSError):
            if plik.is_file() and any(x in plik.read_bytes() for x in szukane):
                znalezione.append(str(plik.relative_to(katalog)))
    return znalezione


def czyste(tekst: str) -> None:
    assert HASLO not in tekst and KOD not in tekst and "Zolta-Lodka" not in tekst, "Kamil zobaczył hasło albo kod"


def dane(haslo=HASLO):
    return {"login": LOGIN, "haslo": haslo}


def test_haslo_zle_haslo_i_kod_nie_zostaja_nigdzie(dom, tmp_path, caplog, capfd):
    t, adres = dom
    caplog.set_level("DEBUG")
    tel = Telefon(t, "iPhone Oli")
    p, id_, b = popros(f"{adres}/jeden/login")
    s = stan(tel, b, "haslo")
    assert s["adres"] == adres and s["poleLoginu"] is True
    assert tel.wyslij(b, dane("zle-haslo-1"), adres=adres)["ok"] is True
    s = stan(tel, b, "haslo")
    assert s["odrzucone"] is True and "Nieprawidłowy" in s["komunikat"], s
    assert tel.wyslij(b, dane(), adres=adres)["ok"] is True
    # Strona pokazuje wpisane hasło w treści: Kamil w tym czasie jej nie czyta ani nie robi zrzutu.
    for _ in range(6):
        for narz in ("przegladarka_odczyt", "przegladarka_zrzut"):
            czyste(wywolaj(p, narz)[0])
    s = stan(tel, b, "kod")
    assert s["kod"] == {"ile": 6, "cyfry": True, "skad": "sms"}, s
    assert tel.wyslij(b, {"kod": KOD}, krok="kod", adres=adres)["ok"] is True
    assert stan(tel, b, "zalogowano")["koniec"] is True
    assert [x.get("haslo") or x.get("kod") for x in Serwis.przyjete] == ["zle-haslo-1", HASLO, KOD]
    assert Serwis.przyjete[1]["login"] == LOGIN
    tekst, blad = wywolaj(p, "przegladarka_czekaj_na_czlowieka", id=id_, sekundy=5)
    assert not blad and "Twoje konto" in tekst, tekst
    czyste(tekst)
    czyste(caplog.text + "".join(capfd.readouterr()))
    assert slady(tmp_path) == []  # baza, pliki Kamila i profil okna


@pytest.mark.parametrize("rodzaj", ["kroki", "cien", "http"])
def test_inne_rodzaje_logowania(dom, tmp_path, rodzaj):
    t, adres = dom
    tel = Telefon(t, "iPhone Oli")
    p, id_, b = popros(
        f"{adres}/http" if rodzaj == "http" else f"{adres}/{rodzaj}/login", "http" if rodzaj == "http" else "logowanie"
    )
    assert stan(tel, b, "haslo")["poleLoginu"] is True
    assert tel.wyslij(b, dane(), adres=adres)["ok"] is True
    assert stan(tel, b, "zalogowano")["koniec"] is True
    assert Serwis.przyjete[-1] == {"login": LOGIN, "haslo": HASLO}
    czyste(wywolaj(p, "przegladarka_czekaj_na_czlowieka", id=id_, sekundy=5)[0])
    assert slady(tmp_path) == []


def test_kod_w_kratkach_i_potwierdzenie_w_telefonie(dom, tmp_path):
    t, adres = dom
    tel = Telefon(t, "iPhone Oli")
    _, _, b = popros(f"{adres}/kratki/login")
    stan(tel, b, "haslo")
    assert tel.wyslij(b, dane(), adres=adres)["ok"] is True
    assert stan(tel, b, "kod")["kod"]["ile"] == 6
    assert tel.wyslij(b, {"kod": KOD}, krok="kod", adres=adres)["ok"] is True
    assert stan(tel, b, "zalogowano")["koniec"] is True
    assert Serwis.przyjete[-1]["kod"] == KOD

    _, _, b = popros(f"{adres}/zgoda/login")
    stan(tel, b, "haslo")
    assert tel.wyslij(b, dane(), adres=adres)["ok"] is True
    assert stan(tel, b, "potwierdz")["numer"] == "42"
    assert stan(tel, b, "zalogowano")["koniec"] is True
    assert slady(tmp_path) == []


@pytest.mark.parametrize("rodzaj", ["oko", "oko-nowe"])
def test_haslo_pokazane_na_stronie_znika_zanim_kamil_wroci(dom, tmp_path, rodzaj):
    t, adres = dom
    tel = Telefon(t, "iPhone Oli")
    p, id_, b = popros(f"{adres}/{rodzaj}/login")
    stan(tel, b, "haslo", "strona")
    assert tel.wyslij(b, dane(), adres=adres)["ok"] is True
    koniec = time.time() + 15
    while Serwis.oko != HASLO and time.time() < koniec:
        time.sleep(0.1)
    assert Serwis.oko == HASLO
    czyste(wywolaj(p, "przegladarka_zrzut")[0])
    assert uwaga.rozstrzygnij(id_, uwaga.ANULOWANE, ANIA).ok
    koniec = time.time() + 15
    while time.time() < koniec:
        tekst, blad = wywolaj(p, "przegladarka_odczyt")
        czyste(tekst)
        if "Zaloguj się do klubu" in tekst and not blad:
            break
        time.sleep(0.3)
    assert "Zaloguj się do klubu" in tekst, tekst
    time.sleep(0.5)
    assert Serwis.oko == "", "karta wróciła do Kamila, a hasło dalej stoi w polu"
    assert slady(tmp_path) == []


def test_kod_do_platnosci_idzie_do_obrazu_strony(dom):
    t, adres = dom
    tel = Telefon(t, "iPhone Oli")
    _, _, b = popros(f"{adres}/platnosc", "kod_sms", "Potwierdź płatność 149 zł.")
    assert stan(tel, b, "kod", "strona")["krok"] == "strona"
    assert tel.wyslij(b, {"kod": KOD}, krok="kod", adres=adres).get("ok") is not True
    assert not Serwis.przyjete


def test_zagadka_idzie_do_obrazu_strony(dom):
    t, adres = dom
    tel = Telefon(t, "iPhone Oli")
    p, id_, b = popros(f"{adres}/zagadka/login")
    stan(tel, b, "haslo")
    assert tel.wyslij(b, dane(), adres=adres)["ok"] is True
    s = stan(tel, b, "strona")
    assert s["powod"] == "zagadka" and not Serwis.przyjete  # Kamil niczego nie obszedł i nie wysłał
    o = tel("okno_klatka", bilet=b, najwyzej=40_000)
    assert o.get("obraz") and len(base64.b64decode(o["obraz"])) <= 40_000, o.keys()
    # Człowiek kończy to sam w obrazie strony.
    assert "stan_okna" not in tel(
        "okno_ruch", bilet=b, nr=o["nr"], ruch={"rodzaj": "klawisz", "klawisz": "Enter"}, raz="r1"
    )
    stan(tel, b, "zalogowano")
    assert Serwis.przyjete[-1]["haslo"] == HASLO
    czyste(wywolaj(p, "przegladarka_czekaj_na_czlowieka", id=id_, sekundy=5)[0])
