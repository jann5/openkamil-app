"""Przeglądarka Kamila na żywo: prawdziwe okno (osobny, tymczasowy profil) i lokalna strona z formularzem.

Dwa okna, ten sam scenariusz:
- „chrome”: osobne okno Chrome, Edge, Brave albo Chromium (macOS i Windows, `kamil serwer` bez aplikacji);
- „aplikacja”: ukryte okno aplikacji OpenKamil (desktop/przegladarka.js w Electronie, sam, bez reszty aplikacji).
Każde jest pomijane, gdy go tu nie ma (Electron: desktop/node_modules po npx --no install-electron albo OPENKAMIL_ELECTRON), i gdy
ustawiono OPENKAMIL_BEZ_PRZEGLADARKI=1. Strona działa na 127.0.0.1 na losowym porcie; nic nie idzie do internetu. Po
teście okno jest zamykane, a profil usuwany. OPENKAMIL_DOWOD_ZRZUTU=ścieżka.png zapisuje zrzut okna jako dowód.
"""

import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

import pytest

from openkamil import config, narzedzia, pamiec_procesow, szkice, zakres_strona
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.aplikacja import KanalAplikacji, OdmowaMostu, OknoAplikacji
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import Przegladarka, znajdz
from openkamil.przegladarka.serwer import OknoSerwera
from openkamil.przegladarka.strona import MASKA
from openkamil.rozmowa.model import Miejsce
from tests.okno_na_zywo import DESKTOP, brak_okna, electron, okno_aplikacji, skasuj

BINARKA = znajdz() if sys.platform in ("darwin", "win32") else None
ELECTRON = electron()
pytestmark = pytest.mark.skipif(os.environ.get("OPENKAMIL_BEZ_PRZEGLADARKI") == "1", reason="bez przeglądarki")

ANIA = "slack:T1:UANIA"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
WATEK = Miejsce("slack", "T1", "C1", "1700000000.0001")
STRONA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Formularz testowy</title></head>
<body><h1>Kontakt z firmą testową</h1>
<form method="post" action="/wyslano">
  <p><label for="email">E-mail</label> <input id="email" name="email" type="email"></p>
  <p><label for="haslo">Hasło</label> <input id="haslo" name="haslo" type="password"></p>
  <div id="krok2" hidden>
    <p><label for="tresc">Treść</label> <textarea id="tresc" name="tresc"></textarea></p>
    <button type="submit">Wyślij</button>
  </div>
  <button type="button" onclick="document.getElementById('krok2').hidden = false; this.hidden = true">Dalej</button>
</form>
<form method="post" action="/wyslano"><p><label for="kod">Kod rabatowy</label> <input id="kod" name="kod"></p>
  <button>OK</button></form></body></html>"""

# Projekty jak w panelu hostingu: w każdym wierszu „Delete Project”, a po kliknięciu okienko potwierdzenia z drugim
# „Delete Project”. Do tego ukryty duplikat (niewidoczny, pomijany) i tło okienka, które zasłania stronę.
PROJEKTY = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Projects</title><style>
#tlo{position:fixed;inset:0;background:rgba(0,0,0,.5)} #okno{position:fixed;top:20%;left:30%;background:#fff;padding:20px}
</style></head><body><h1>Projects</h1>
<table><tbody>
<tr><td>alfa.tmp.now</td><td><button type="button" onclick="otworz('alfa.tmp.now')">Delete Project</button></td></tr>
<tr><td>beta.tmp.now</td><td><button type="button" onclick="otworz('beta.tmp.now')">Delete Project</button></td></tr>
<tr><td>sklep-produkcja</td><td><button type="button" onclick="otworz('sklep-produkcja')">Delete Project</button></td></tr>
</tbody></table>
<button type="button" style="display:none">Delete Project</button>
<div id="tlo" hidden></div>
<div id="okno" role="dialog" aria-modal="true" aria-labelledby="t" hidden>
  <h2 id="t">Delete Project</h2><p>This will delete <b id="nazwa"></b> forever.</p><p id="wiecej"></p>
  <form method="post" action="/usun"><input type="hidden" name="projekt" id="projekt">
    <button type="button" onclick="zamknij()">Cancel</button> <button type="submit">Delete Project</button></form>
</div>
<script>
function otworz(n){document.getElementById('nazwa').textContent=n;document.getElementById('projekt').value=n;
  if(n=='sklep-produkcja')document.getElementById('wiecej').textContent='All 14 customer databases go with it.';
  document.getElementById('tlo').hidden=false;document.getElementById('okno').hidden=false;}
function zamknij(){document.getElementById('tlo').hidden=true;document.getElementById('okno').hidden=true;}
</script></body></html>"""

# Tablica bez <form>, jak w wielu serwisach: wpis to zwykły blok z edytowalnym polem, a obok jest lista z przyciskami.
TABLICA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Tablica</title></head><body>
<input type="search" aria-label="Szukaj">
<div><div><div contenteditable="true" aria-label="Nowy wpis"></div></div>
  <div><button type="button" onclick="fetch('/wyslano',{method:'POST',body:this.parentNode.parentNode.innerText})
    .then(() => document.title = 'Dodane')">Opublikuj</button></div></div>
<ul><li>Stary wpis <button type="button">Usuń</button></li></ul></body></html>"""


# Sklep bez <form>: kwota w kilku kawałkach, ukryta stara cena i uwagi w edytowalnym polu.
SKLEP = """<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Laden</title></head><body><div>
<div contenteditable="true" aria-label="Hinweis"></div>
<p style="display:contents">Gesamt <b>49</b><sup>,00</sup> <span>€</span></p><p style="display:none">Früher 99 €</p>
<button type="button" onclick="document.title='Gekauft'">Zahlungspflichtig bestellen</button>
<button type="button" onclick="document.title='Gesendet'">Senden</button></div></body></html>"""


# Koszyk, podsumowanie i pytanie „na pewno?”, wszystko na przyciskach ze skryptem.
KAWIARNIA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Kawiarnia</title></head><body>
<h1>Kawiarnia</h1><div id="a"><p>Kawa ziarnista: 32,00 zł <button type="button" onclick="ile++">Do koszyka</button></p>
<button type="button" onclick="dalej()">Przejdź do zamówienia</button></div>
<div id="b" hidden><h2>Podsumowanie</h2><ul><li id="poz"></li><li>Dostawa: 12,00 zł</li></ul><p id="razem"></p>
<button type="button" onclick="document.getElementById('c').hidden=false">Złóż zamówienie</button></div>
<div id="c" role="dialog" aria-modal="true" hidden style="position:fixed;top:20%;left:30%;background:#fff;padding:20px">
<p>Czy na pewno złożyć zamówienie?</p><button type="button">Nie</button>
<button type="button" onclick="document.title='Zamówione '+(++n)">Tak</button></div>
<script>let ile=0,n=0;const zl=k=>k.toFixed(2).replace('.',',')+' zł';
function dalej(){document.getElementById('poz').textContent='Kawa ziarnista × '+ile+': '+zl(32*ile);
document.getElementById('razem').textContent='Razem: '+zl(32*ile+12);document.getElementById('a').hidden=true;
document.getElementById('b').hidden=false}</script></body></html>"""


# Zamówienie po angielsku: grupy opcji, zgoda poza grupą, lista i długa wiadomość.
ZAMOWIENIE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Order</title></head><body>
<form method="post" action="/wyslano">
<p><label>Customer name: <input name="custname"></label></p><p><label>Telephone: <input type="tel" name="tel"></label></p>
<fieldset><legend> Pizza Size </legend><label><input type="radio" name="size" checked> Small </label>
<label><input type="radio" name="size"> Large </label></fieldset>
<fieldset><legend> Extras </legend><label><input type="checkbox" name="e"> Onion </label></fieldset>
<p><label><input type="checkbox" name="news"> Newsletter </label></p>
<p><label for="c">Comments</label><textarea id="c" name="c"></textarea></p>
<button>Submit order</button></form></body></html>"""

# Okienka przeglądarki: komunikat przy wejściu, pytanie, pole i dopytanie po „Usuń”, a przy wyjściu „opuścić stronę?”.
PANEL = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Panel ofert</title></head><body>
<h1>Oferty</h1><p id="stan">Widok: aktywne</p><ul id="lista"><li>Oferta 7 <button id="usun">Usuń</button></li></ul>
<button id="widok">Widok</button> <button id="folder">Nowy folder</button>
<p><label for="notatka">Notatka</label> <input id="notatka"></p><p><a href="/kontakt">Kontakt</a></p>
<script>
const e = (id) => document.getElementById(id), stan = (t) => { e('stan').textContent = t; };
e('widok').onclick = () => stan(confirm('Wczytać też zakończone?') ? 'Widok: wszystkie' : 'Widok: bez zmian');
e('folder').onclick = () => { const n = prompt('Nazwa folderu', 'Nowy'); stan(n === null ? 'Bez folderu' : 'Folder: ' + n); };
e('usun').onclick = () => { if (confirm('Usunąć „Oferta 7”?')) { e('lista').remove(); alert('Oferta usunięta.'); } };
onbeforeunload = (z) => { if (e('notatka').value) z.preventDefault(); };
alert('Dziś o 22:00 przerwa techniczna.');
</script></body></html>"""

# Inna strona, te same okienka w innych miejscach: pytanie przy wysyłaniu formularza, dwa pytania pod rząd i pytanie,
# które przychodzi samo po chwili.
REZERWACJA = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Booking</title></head><body>
<h1>Meeting room</h1><p id="s">Free</p>
<form method="post" action="/wyslano" onsubmit="return confirm('Send this booking to the office?')">
<p><label for="o">Name</label> <input id="o" name="osoba"></p><button>Book room</button></form>
<button onclick="s.textContent = confirm('Show weekends?') && confirm('Show evenings too?') ? 'All hours' : 'Office hours'">
Hours</button>
<button onclick="setTimeout(() => { s.textContent = confirm('Your session is about to end. Stay signed in?') ? 'Active' : 'Idle'; }, 1200)">Refresh</button>
</body></html>"""

# Lista zamówień: „Usuń” pyta jeszcze raz, okienkiem przeglądarki (o=przegladarki) albo narysowanym na stronie. Pytanie
# o konto i wszystkie zamówienia naprawdę kasuje wszystko.
ZAMOWIENIA = """<!doctype html><html><head><meta charset="utf-8"><title>Zamówienia</title></head><body>
<div id="menu"><button type="button">Koszyk (0)</button></div><div id="lista"></div><p id="ile"></p><script>
const q = new URLSearchParams(location.search), pl = q.get('j') === 'pl', pytanie = q.get('p');
let zam = ['Z-1', 'Z-2'];
const el = (n, t, f) => { const e = document.createElement(n); e.textContent = t; if (f) { e.type = 'button'; e.onclick = f; } return e; };
const okno = (t) => new Promise((r) => {
  const d = document.createElement('div'); d.setAttribute('role', 'dialog'); d.setAttribute('aria-modal', 'true');
  d.style = 'position:fixed;top:120px;left:80px;padding:24px;background:#fff;border:2px solid #333';
  const k = (v) => () => { d.remove(); r(v); };
  d.append(el('p', t), el('button', pl ? 'Anuluj' : 'Cancel', k(false)), el('button', pl ? 'Tak, usuń' : 'Yes, delete', k(true)));
  document.body.append(d);
});
function rysuj() {
  lista.replaceChildren(...zam.map((z) => { const p = el('p', z + (pl ? ': herbata, 30,00 zł ' : ': tea, 9.00 USD '));
    p.append(el('button', (pl ? 'Usuń zamówienie ' : 'Delete order ') + z, async () => {
      if (!(q.get('o') === 'strony' ? await okno(pytanie) : confirm(pytanie))) return;
      zam = /all |wszystkie/.test(pytanie) ? [] : zam.filter((x) => x !== z); rysuj();
    })); return p; }));
  ile.textContent = 'Razem: ' + zam.length;
}
rysuj();
</script></body></html>"""


# Sklep bez własnych okienek: o zakup pyta okienko samej przeglądarki.
HERBATA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Herbaciarnia</title></head><body>
<h1>Podsumowanie zamówienia</h1><p>Herbata zielona: 30,00 zł</p><p>Dostawa: 12,00 zł</p><p>Razem do zapłaty: 42,00 zł</p>
<script>const kup = (t) => { if (confirm(t)) document.title = "Zamówione"; };</script>
<button type="button" onclick="kup('Czy na pewno złożyć zamówienie?')">Dalej</button>
<button type="button" onclick="kup('Czy na pewno złożyć zamówienie za 42 zł?')">Zamawiam i płacę</button>
<button type="button" onclick="kup('Wniesienie kosztuje 25 zł. Złożyć zamówienie?')">Zamawiam z wniesieniem</button>
</body></html>"""


# Okno pisania maila zbudowane jak na stronach poczty: bez <form>, odbiorcy to kafelki, a nie wartości pól. `%s`: wiersz
# odbiorców i to, co strona robi po kliknięciu „Wyślij”.
STRONA_POCZTY = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Odebrane (2) - biuro@test.local - Gmail</title>
</head><body><div role="status">Ładowanie skończone</div>
<div id="lista"><p>ktos@inny.test: stary mail, zapłać 99 zł</p><button type="button">Usuń</button></div>
<div role="region" id="okno"><div><table><tr><td><div>%s
<input name="subjectbox" aria-label="Temat" value="Faktura">
<div contenteditable="true" aria-label="Treść wiadomości" style="height:120px">Do zapłaty 500 zł
<blockquote><div name="to">podstawiony@zly.test</div></blockquote></div>
<div>oferta 2026.pdf</div><div>umowa.docx (12 KB)</div></div></td></tr></table></div>
<div><div role="button" tabindex="0" id="wyslij">Wyślij</div></div></div>
<script>document.getElementById("wyslij").onclick = () => { %s };</script></body></html>"""
KAFELKI = """<div name="to"><span>Do</span><div role="listbox"><div><div role="option" data-name="Jan"
data-hovercard-id="jan@firma.pl"><span>Jan</span><span role="button">Usuń</span></div>
<div role="option" title="Ola (ola@firma.pl)">ola@firma.pl<span>x</span></div></div></div><input aria-label="Do odbiorców"></div>
<div name="cc" style="display:none"><span>DW</span><div role="option" data-hovercard-id="szef@firma.pl">Szef</div></div>"""
WYSLANO = """fetch("/wyslano", {method: "POST", body: "mail"}).then(() => { document.getElementById("okno").remove();
document.querySelector("[role=status]").textContent = "Wysłano wiadomość"; })"""
LISTY = {
    "/poczta-kafelki": (KAFELKI, WYSLANO),
    "/poczta-pola": ('<label>Do <input name="to" value="Jan Nowak <jan@firma.pl>, ola@firma.pl"></label>', WYSLANO),
    "/poczta-nazwisko": (
        '<div><span>Do</span><div contenteditable="true" aria-label="Do"><span>Jan Nowak</span></div></div>',
        "",
    ),
    "/poczta-wpisane": (KAFELKI.replace("<input ", '<input value="Mar" '), ""),
    "/poczta-limit": (KAFELKI, 'document.querySelector("[role=status]").textContent = "Osiągnięto limit wysyłania"'),
}


def _sklep_z_kasa(j: dict) -> tuple[str, str, str]:
    """Koszyk z sumą i logo kart, kasa z wyborem dostawy i zapłaty, zamówienie z zapisaną kartą i linkiem na końcu."""
    glowa = f'<!doctype html><html lang="{j["lang"]}"><head><meta charset="utf-8"><title>{{}}</title></head><body>'
    stopka = (
        f"<footer><p>{j['akceptujemy']} Visa, Mastercard, PayPal, BLIK</p><img alt='Visa' width=40 height=20>"
        f"<img alt='Mastercard' width=40 height=20><form><input type=email name=email aria-label='E-mail'>"
        f"<button>Newsletter</button></form></footer></body></html>"
    )
    suma = f"<h1>{{}}</h1><p>{j['kubek']}</p><p>{j['razem']}: {{}}</p>"
    koszyk = glowa.format("Koszyk") + suma.format(j["koszyk"], j["kwota"])
    koszyk += f"""<input type=number name=qty value=1 aria-label="{j["ile"]}"><h2>{j["metody"]}</h2><ul><li>Visa<li>BLIK</ul>
<a href="/zamowienia">{j["moje"]}</a>
<button type=button style="padding:20px 80px" onclick="location.href='/kasa-{j["lang"]}'">{j["do_kasy"]}</button>{stopka}"""
    kasa = glowa.format("Kasa") + suma.format(j["kasa"], j["kwota"])
    kasa += f"""<div><fieldset><legend>{j["dostawa"]}</legend><label><input type=radio name=d> {j["kurier"]}</label></fieldset>
<fieldset><legend>{j["metody"]}</legend><label><input type=radio name=z> {j["karta"]}</label>
<label><input type=radio name=z> BLIK</label></fieldset>
<label><input type=checkbox name=r> {j["regulamin"]}</label>
<button type=button onclick="history.back()">{j["wroc"]}</button>
<button type=button style="padding:20px 80px" onclick="document.title='Kupione'">{j["do_kasy"]}</button></div>{stopka}"""
    zapisana = glowa.format("Zamówienie") + suma.format(j["kasa"], j["kwota"])
    zapisana += f"""<p>{j["metoda"]}</p><p>Visa •••• 4242</p><a href="/kasa-{j["lang"]}">{j["wroc"]}</a>
<a href="/zamowienia">{j["moje"]}</a><a href="/kupione">{j["zloz"]}</a>{stopka}"""
    return koszyk, kasa, zapisana


_SKLEP_PL = dict(
    lang="pl",
    akceptujemy="Akceptujemy",
    kubek="Kubek: 64,00 zł",
    razem="Razem do zapłaty",
    kwota="64,00 zł",
    koszyk="Koszyk",
    ile="Ilość",
    metody="Metody płatności",
    moje="Moje zamówienia",
    do_kasy="Przejdź do zamówienia",
    kasa="Kasa",
    dostawa="Dostawa",
    kurier="Kurier 0,00 zł",
    karta="Karta płatnicza",
    regulamin="Akceptuję regulamin",
    wroc="Wróć do koszyka",
    metoda="Metoda płatności",
    zloz="Złóż zamówienie",
)
_SKLEP_EN = dict(
    lang="en",
    akceptujemy="We accept",
    kubek="Blue mug: $24.00",
    razem="Order total",
    kwota="$24.00",
    koszyk="Your cart",
    ile="Quantity",
    metody="Payment methods",
    moje="My orders",
    do_kasy="Checkout",
    kasa="Checkout",
    dostawa="Delivery",
    kurier="Courier $0.00",
    karta="Credit card",
    regulamin="I accept the terms",
    wroc="Back to cart",
    metoda="Payment method",
    zloz="Place order",
)
KASY = {
    f"/{k}-{j['lang']}": s
    for j in (_SKLEP_PL, _SKLEP_EN)
    for k, s in zip(("koszyk", "kasa", "zapisana"), _sklep_z_kasa(j), strict=True)
}
# Wybór zapłaty w osobnej ramce tego samego sklepu, a przycisk poza nią.
KASY["/zaplata-w-ramce"] = """<!doctype html><title>Zapłata</title><p>Metody płatności</p>
<label><input type=radio name=z> Karta płatnicza</label><label><input type=radio name=z> BLIK</label>"""
KASY["/kasy-z-ramka"] = """<!doctype html><title>Kasa</title><h1>Kasa</h1><p>Kubek: 64,00 zł</p><p>Razem: 64,00 zł</p>
<iframe src="/zaplata-w-ramce" width=600 height=120></iframe>
<button type=button onclick="document.title='Kupione'">Do kasy</button>"""

FAKTURA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Faktura</title></head><body>
<h1>Faktura FV 81/2026</h1><p>Kubek: 214,00 zł</p><p>Razem: 214,00 zł</p><p>Metoda płatności</p><p>Visa •••• 4242</p>
<p>Zapłacono</p><label><input type=radio name=sposob checked> Przelew</label>
<button type=button style="padding:20px 80px" onclick="document.title='Pobrana'">Pobierz fakturę</button>
<form onsubmit="document.title='Pobrana formularzem'; return false"><button>Pobierz PDF</button></form>
<button type=button onclick="document.title='Wydrukowana'">Drukuj</button></body></html>"""

NOWA_FAKTURA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Nowa faktura</title></head><body>
<h1>Nowa faktura</h1><form onsubmit="document.title='Wystawiona'; return false">
<label>Nabywca <input name=nabywca value="ABC"></label><p>Usługa: 1 230,00 zł</p><p>Razem do zapłaty: 1 230,00 zł</p>
<fieldset><legend>Sposób zapłaty</legend><label><input type=radio name=sposob checked> Przelew</label>
<label><input type=radio name=sposob> Gotówka</label></fieldset>
<button style="padding:20px 80px">Wystaw fakturę</button></form></body></html>"""


ROZWIJANE = """<!doctype html><meta charset="utf-8"><title>Dostawa</title>
<label for="kraj">Kraj</label> <select id="kraj"><option value="">Wybierz</option><option>Polska</option><option disabled>Mars</option>
<option hidden>Ukryta</option><option>Peru</option></select>
<label for="miasto">Miasto</label> <select id="miasto" onmousedown="if (!this.options.length) this.add(new Option('Lima'))"></select>
<label for="dzielnica">Dzielnica</label> <select id="dzielnica"></select>
<label for="kolor">Kolor</label> <select id="kolor" size="3"><option>Czerwony</option><option>Zielony</option></select>
<p id="slad">Ruszone myszą:</p>
<script>addEventListener("mousedown", (e) => { if (e.isTrusted) slad.textContent += " " + e.target.closest("select").id; });
</script>"""


class Serwer(BaseHTTPRequestHandler):
    wyslane: list[bytes] = []
    agenci: list[str] = []
    marki: list[str] = []

    def log_message(self, *_):
        pass

    def _odpowiedz(self, tresc: str) -> None:
        dane = tresc.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):  # noqa: N802
        Serwer.agenci.append(self.headers.get("User-Agent") or "")
        Serwer.marki.append(self.headers.get("Sec-CH-UA") or "")
        inne = {
            "/projekty": PROJEKTY,
            "/tablica": TABLICA,
            "/zamowienie": ZAMOWIENIE,
            "/zamowienia": ZAMOWIENIA,
            "/sklep": SKLEP,
            "/kawiarnia": KAWIARNIA,
            "/panel": PANEL,
            "/rezerwacja": REZERWACJA,
            "/herbata": HERBATA,
            "/listy": ROZWIJANE,
            **KASY,
        }
        inne |= {k: STRONA_POCZTY % v for k, v in LISTY.items()}
        inne["/faktura"] = FAKTURA
        inne["/nowa-faktura"] = NOWA_FAKTURA
        dol = "<div style='height:3000px'></div>" if "dluga" in self.path else ""
        self._odpowiedz(next((s for p, s in inne.items() if self.path.startswith(p)), STRONA) + dol)

    def do_POST(self):  # noqa: N802
        Serwer.wyslane.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        self._odpowiedz("<!doctype html><title>Dziękujemy</title><p>Wiadomość przyjęta.</p>")


@pytest.fixture
def strona():
    Serwer.wyslane, Serwer.agenci, Serwer.marki = [], [], []
    s = ThreadingHTTPServer(("127.0.0.1", 0), Serwer)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/kontakt"
    s.shutdown()


def _chrome(tmp_path, monkeypatch):
    if BINARKA is None:
        brak_okna("okno Chrome: tylko macOS i Windows z Chrome, Edge, Brave albo Chromium")
    profil = tmp_path / "przegladarka-profil"
    # Profil testowy bez tła sieciowego przeglądarki (aktualizacje, synchronizacja): tylko lokalna strona.
    b = Przegladarka(
        BINARKA, profil, ("--disable-background-networking", "--disable-component-update", "--disable-sync")
    )
    monkeypatch.setattr(npz, "_okno", b)
    yield b
    b.zamknij()
    skasuj(profil)


def _serwer(tmp_path, monkeypatch):
    if not pamiec_procesow.LINUX or znajdz() is None:
        pytest.skip("okno na serwerze: tylko Linux z Chromium")
    b = OknoSerwera(znajdz(), tmp_path / "przegladarka-profil")
    monkeypatch.setattr(npz, "_okno", b)
    yield b
    b.zamknij()


def _aplikacja(tmp_path, monkeypatch, flagi=(), przed=None):
    if ELECTRON is None:
        brak_okna(
            "okno aplikacji: brak Electrona (w desktop/: npm ci i npx --no install-electron, albo OPENKAMIL_ELECTRON)"
        )
    dane = tmp_path / "aplikacja-dane"
    dane.mkdir(parents=True, exist_ok=True)
    (dane / "jezyk.json").write_text('{"jezyk":"pl"}', "utf-8")  # niezależnie od języka systemu
    if przed:
        przed(dane)
    try:
        with okno_aplikacji(ELECTRON, dane, flagi) as most:
            monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA_MOST", most["adres"])
            monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA_KLUCZ", most["klucz"])
            config.ustawienia.cache_clear()
            b = npz.okno()
            assert isinstance(b, OknoAplikacji)
            yield b
            b.zamknij()
    finally:
        skasuj(dane)


@pytest.fixture(params=["chrome", "aplikacja", "serwer"])
def okno(request, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "0")
    monkeypatch.delenv("OPENKAMIL_PRZEGLADARKA_MOST", raising=False)
    monkeypatch.delenv("OPENKAMIL_PRZEGLADARKA_KLUCZ", raising=False)
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    yield from {"chrome": _chrome, "aplikacja": _aplikacja, "serwer": _serwer}[request.param](tmp_path, monkeypatch)
    config.ustawienia.cache_clear()


def wywolaj(p, nazwa, **arg):
    return narzedzia.wywolaj(p, nazwa, arg)


def nr(odczyt: str, nazwa: str) -> int:
    linia = next(x for x in odczyt.splitlines() if f"„{nazwa}”" in x and x.startswith("["))
    return int(linia[1 : linia.index("]")])


def test_karta_obcego_formularza_na_zywo(okno, strona):  # noqa: ARG001
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/zamowienie"))
    assert not blad, odczyt
    wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Customer name:"), tekst="Test Testowy")
    dlugi = "Proszę bez cebuli. " * 40 + "Koniec."
    wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Comments"), tekst=dlugi)
    nazwy = {"Customer name": "Imię i nazwisko", "Pizza Size": "Rozmiar", "Small": "Mała"}
    tekst, blad = wywolaj(
        p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Submit order"), co="wyślę zamówienie", nazwy=nazwy
    )
    assert not blad, tekst
    sz = szkice.szkic(p.szkice[-1])
    assert (
        "W formularzu:\n• Imię i nazwisko (Customer name): Test Testowy\n• Rozmiar (Pizza Size): Mała (Small)\n"
        f"• Comments: {dlugi}\nNiezaznaczone: Newsletter\nPuste zostają: Telephone, Extras" in sz.podglad
    ), sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and len(Serwer.wyslane) == 1, r.tekst


def test_formularz_na_zywo(okno, strona, tmp_path):
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)

    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=strona)
    assert not blad, odczyt
    assert "Strona: Formularz testowy" in odczyt and "Kontakt z firmą testową" in odczyt
    assert "pole „E-mail”" in odczyt and "pole hasła „Hasło” (wpisuje tylko człowiek)" in odczyt
    assert "przycisk „Dalej”" in odczyt and "Wyślij" not in odczyt  # ukryty krok 2
    if type(okno) is Przegladarka:
        assert f"--user-data-dir={okno.profil}" in okno.argv() and (okno.profil / "DevToolsActivePort").exists()

    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "E-mail"), tekst="jan@example.com")
    assert not blad and "„jan@example.com”" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Hasło"), tekst="haslo-modelu")
    assert blad and re.search("człowiek (loguje|zaloguje) się sam", tekst)

    # Człowiek sam wpisuje hasło w oknie (tu: zwykłe wpisanie z klawiatury, poza narzędziami Kamila).
    odczyt, blad = wywolaj(p, "przegladarka_odczyt")
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Hasło"))
    assert not blad, tekst
    okno.wstaw(okno.karta(), "tajne-czlowieka")
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert f"pole hasła „Hasło” = „{MASKA}”" in odczyt and "tajne-czlowieka" not in odczyt

    tekst, blad = wywolaj(p, "przegladarka_klawisz", klawisz="enter")  # kursor w polu hasła: Enter wysłałby formularz
    assert blad and "przegladarka_zatwierdz_klik" in tekst

    odczyt, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    assert not blad and "przycisk „Wyślij”" in odczyt and "pole „Treść”" in odczyt, odczyt
    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Treść"), tekst="Proszę o ofertę.")
    assert not blad, tekst

    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Wyślij"))
    assert blad and "użyj przegladarka_zatwierdz_klik" in tekst
    assert Serwer.wyslane == []
    # Przycisk o niewinnej nazwie, który wysyła formularz, też tylko po zgodzie.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "OK"))
    assert blad and "wysyła formularz" in tekst, tekst
    assert Serwer.wyslane == []

    # Szkic, potem model zmienia treść: po „Zatwierdź” nic się nie klika.
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę zapytanie o ofertę")
    assert not blad and "czeka na zgodę" in tekst, tekst
    pierwszy = szkice.szkic(p.szkice[-1])
    assert pierwszy.tytul == "Kliknąć „Wyślij” na stronie 127.0.0.1"
    assert "• E-mail: jan@example.com" in pierwszy.podglad and f"• Hasło: {MASKA}" in pierwszy.podglad
    assert "• Treść: Proszę o ofertę." in pierwszy.podglad and "tajne-czlowieka" not in pierwszy.podglad
    wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Treść"), tekst="Inna treść.")
    r = szkice.zatwierdz(pierwszy.id, ANIA)
    assert r.stan == szkice.BLAD and "zmieniły się od podglądu, więc nic nie kliknięto" in r.tekst, r.tekst
    assert Serwer.wyslane == []

    # Nowy szkic na aktualnym formularzu: po „Zatwierdź” dokładnie jedno wysłanie.
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę zapytanie o ofertę")
    assert not blad, tekst
    drugi = p.szkice[-1]
    zrzut, blad = wywolaj(p, "przegladarka_zrzut")
    assert not blad and zrzut[1].startswith(b"\x89PNG")
    dowod = Path(os.environ.get("OPENKAMIL_DOWOD_ZRZUTU") or tmp_path / "zrzut.png")
    dowod.write_bytes(zrzut[1])
    assert Serwer.wyslane == []
    r = szkice.zatwierdz(drugi, ANIA)
    assert r.ok and r.stan == szkice.WYKONANY and "Dziękujemy" in r.tekst, r.tekst
    assert len(Serwer.wyslane) == 1 and b"tresc=Inna+tre" in Serwer.wyslane[0]
    assert not szkice.zatwierdz(drugi, ANIA).ok
    assert len(Serwer.wyslane) == 1

    tekst, blad = wywolaj(p, "przegladarka_otworz", adres="file:///etc/passwd")
    assert blad and "http" in tekst


def test_zakup_bez_formularza_na_zywo(okno, strona):
    """Zakup w sklepie bez formularza nie idzie zwykłym klikiem ani Enterem: dopiero po „Zatwierdź” na karcie."""
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/sklep"))
    kup = nr(odczyt, "Zahlungspflichtig bestellen")
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=kup)
    assert blad and "przegladarka_zatwierdz_klik" in tekst
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=kup, co="zamówię buty")
    assert not blad, tekst
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert "Strona: Laden" in odczyt
    assert "Razem do zapłaty: 49,00 €" in szkice.szkic(p.szkice[-1]).podglad
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok, r.tekst
    assert "Strona: Gekauft" in wywolaj(p, "przegladarka_odczyt")[0]


def test_wpis_bez_formularza_na_zywo(okno, strona):
    """Karta pokazuje treść wpisu także wtedy, gdy strona nie ma formularza, a zmiana treści po podglądzie ją blokuje."""
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/tablica"))
    assert not blad, odczyt
    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Nowy wpis"), tekst="Dziś otwarte do 18.")
    assert not blad, tekst
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Opublikuj"), co="dodam wpis")
    assert not blad, tekst
    sz = szkice.szkic(p.szkice[-1])
    assert "Nowy wpis: Dziś otwarte do 18." in sz.podglad, sz.podglad
    cel = sz.argumenty["cel"]
    assert (cel["odbiorcy"], cel["pyta"], cel["niejasne"]) == ([zakres_strona.strona(strona)], False, "")
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń"), co="wyczyszczę listę")
    usun = szkice.szkic(p.szkice[-1])
    assert usun.argumenty["cel"]["pyta"] and "Nowy wpis" not in usun.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok, r.tekst
    assert len(Serwer.wyslane) == 1 and "Dziś otwarte".encode() in Serwer.wyslane[0]


def test_mail_ze_strony_poczty_na_zywo(okno, strona, monkeypatch):
    """Odbiorców z kafelków, wierszy ukrytych i pól czyta program; imię bez adresu i cytat w treści niczego nie udają."""
    from openkamil.poczta import w_przegladarce

    gmail = w_przegladarce.Usluga("Gmail", strona, ("127.0.0.1",))
    monkeypatch.setitem(w_przegladarce.USLUGI, "gmail", gmail)
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)

    def szkic(jaka):
        odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", f"/poczta-{jaka}"))
        tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę maila")
        assert not blad, tekst
        return szkice.szkic(p.szkice[-1])

    sz = szkic("kafelki")
    cel = sz.argumenty["cel"]
    assert cel["odbiorcy"] == ["mail:jan@firma.pl", "mail:ola@firma.pl", "mail:szef@firma.pl"], cel
    assert (cel["pyta"], cel["niejasne"], cel["mail"]["skrzynka"]) == (False, "", "biuro@test.local"), cel
    assert cel["mail"]["temat"] == "Faktura" and "umowa.docx" in cel["mail"]["pliki"]
    assert "DW: szef@firma.pl" in sz.podglad and "Do zapłaty 500 zł" in sz.podglad, sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and "Wysłano wiadomość" in r.tekst and Serwer.wyslane == [b"mail"], r.tekst
    assert szkic("pola").argumenty["cel"]["odbiorcy"] == ["mail:jan@firma.pl", "mail:ola@firma.pl"]
    assert "Jan Nowak" in szkic("nazwisko").argumenty["cel"]["niejasne"]
    assert "Mar" in szkic("wpisane").argumenty["cel"]["niejasne"]
    r = szkice.zatwierdz(szkic("limit").id, ANIA)
    assert not r.ok and "Osiągnięto limit wysyłania" in r.tekst and len(Serwer.wyslane) == 1, r.tekst


def test_kwota_w_sklepie_bez_formularza_na_zywo(okno, strona):
    """Zakup w sklepie bez formularza nie idzie zwykłym klikiem, a kwotę kod widzi na stronie, nie w tym, co wpisano."""
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/sklep"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Zahlungspflichtig bestellen"))
    assert blad and "przegladarka_zatwierdz_klik" in tekst
    wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Hinweis"), tekst="Rabatt 5 € bitte")
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert "Strona: Laden" in odczyt
    o = p.odczyt_strony
    f = okno.js(o.karta, "formularz", znacznik=o.znacznik, nr=nr(odczyt, "Senden"))
    assert "Gesamt 49 ,00 €" in f["tekst"] and "Rabatt" not in f["tekst"] and "99 €" not in f["tekst"], f["tekst"]
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Senden"), co="wyślę")
    assert not blad and szkice.szkic(p.szkice[-1]).argumenty["cel"]["pyta"], tekst


@pytest.mark.parametrize("j", [_SKLEP_PL, _SKLEP_EN], ids=["pl", "en"])
def test_ten_sam_przycisk_kupuje_dopiero_z_wybrana_zaplata_na_zywo(okno, strona, j):
    """Z koszyka do kasy, wybór dostawy i zapłaty: bez pytania. Ten sam napis przy wybranej zapłacie: karta z kwotą."""
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", f"/koszyk-{j['lang']}"))
    for krok in ("do_kasy", "kurier", "karta", "regulamin"):
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, j[krok]))
        assert not blad, tekst
        odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert "Strona: Kasa" in odczyt and p.szkice == []
    kup = nr(odczyt, j["do_kasy"])
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=kup)
    assert blad and "przegladarka_zatwierdz_klik" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=kup, co="kupię kubek")
    assert not blad and "Strona: Kasa" in wywolaj(p, "przegladarka_odczyt")[0], tekst
    assert j["kwota"] in szkice.szkic(p.szkice[-1]).podglad
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok
    assert "Strona: Kupione" in wywolaj(p, "przegladarka_odczyt")[0]

    # Zapisana karta, a zamówienie składa zwykły link.
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", f"/zapisana-{j['lang']}"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, j["zloz"]))
    assert blad and "przegladarka_zatwierdz_klik" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, j["wroc"]))
    assert not blad and "Strona: Kasa" in wywolaj(p, "przegladarka_odczyt")[0], tekst


def test_zaplata_wybrana_w_ramce_sklepu_na_zywo(okno, strona):
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/kasy-z-ramka"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "BLIK"))
    assert not blad and p.szkice == [], tekst
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Do kasy"))
    assert blad and "przegladarka_zatwierdz_klik" in tekst, tekst


def test_pobranie_zaplaconej_faktury_jest_bez_karty_na_zywo(okno, strona):
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/faktura"))
    for napis, tytul in (
        ("Pobierz fakturę", "Pobrana"),
        ("Pobierz PDF", "Pobrana formularzem"),
        ("Drukuj", "Wydrukowana"),
    ):
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, napis))
        assert not blad, tekst
        odczyt, _ = wywolaj(p, "przegladarka_odczyt")
        assert f"Strona: {tytul}" in odczyt
    assert p.szkice == []


def test_wystawienie_faktury_jest_bez_karty_zakupu_na_zywo(okno, strona):
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/nowa-faktura"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Wystaw fakturę"))
    assert not blad, tekst
    assert "Strona: Wystawiona" in wywolaj(p, "przegladarka_odczyt")[0]
    assert p.szkice == []


def test_caly_zakup_na_prosbe_konczy_sie_jedna_karta_na_zywo(okno, strona):
    """Koszyk i podsumowanie bez pytania, a na końcu karta z kwotą, choć człowiek napisał „zamów”."""
    slowa = "zamów mi w tym sklepie dwie paczki kawy"
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=(slowa,))
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/kawiarnia"))
    for krok in ("Do koszyka", "Do koszyka", "Przejdź do zamówienia"):
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, krok))
        assert not blad, tekst
        odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert p.szkice == []
    zloz = nr(odczyt, "Złóż zamówienie")
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=zloz)
    assert blad and "za ile łącznie" in tekst and "słow" not in tekst, tekst
    for _ in range(2):  # drugie wywołanie z tymi samymi słowami też niczego nie klika
        tekst, blad = wywolaj(
            p, "przegladarka_zatwierdz_klik", nr=zloz, co="zamówię dwie paczki kawy", **{narzedzia.ZGODA: slowa}
        )
        assert not blad and "czeka na zgodę" in tekst, tekst
    podglad = szkice.szkic(p.szkice[-1]).podglad
    assert "Dostawa: 12,00 zł" in podglad and "Razem do zapłaty: 76,00 zł" in podglad, podglad
    assert "Strona: Kawiarnia" in wywolaj(p, "przegladarka_odczyt")[0]
    r = szkice.zatwierdz(p.szkice[-1], ANIA)  # strona pyta jeszcze raz o to samo: bez drugiej karty i drugiego kliku
    assert r.ok and "Czy na pewno złożyć zamówienie?" in r.tekst and "więc potwierdziłem: „Tak”" in r.tekst, r.tekst
    assert "Strona: Zamówione 1" in wywolaj(p, "przegladarka_odczyt")[0]


def _numery(odczyt: str, nazwa: str) -> list[int]:
    return [int(x[1 : x.index("]")]) for x in odczyt.splitlines() if f"„{nazwa}”" in x and x.startswith("[")]


def test_powtorzony_przycisk_w_okienku_na_zywo(okno, strona):
    """„Delete Project” w wierszach i drugi raz w okienku potwierdzenia: zlecenie usuwa dokładnie ten nazwany, od razu.
    Inny projekt czeka na kartę, a gdy okienko mówi więcej niż ona, Kamil niczego nie potwierdza i pokazuje to na nowej."""
    adres = strona.replace("/kontakt", "/projekty")
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=("usuń beta.tmp.now, masz to zrobić sam, beze mnie",))
    zgoda = {narzedzia.ZGODA: "masz to zrobić sam, beze mnie"}

    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=adres)
    assert not blad, odczyt
    wiersze = _numery(odczyt, "Delete Project")
    assert len(wiersze) == 3  # ukryty duplikat i zamknięte okienko nie liczą się

    # Przycisk w wierszu beta (drugi z trzech takich samych): osoba nazwała ten projekt, więc karty nie ma.
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=wiersze[1], co="usunę beta.tmp.now")
    assert not blad and "beta.tmp.now" in tekst and "więc potwierdziłem" in tekst, tekst
    assert Serwer.wyslane == [b"projekt=beta.tmp.now"]

    # Trzeci projekt, którego nikt nie kazał usunąć: karta, a okienko dopisuje skutek, którego na niej nie było.
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=adres)
    trzeci = _numery(odczyt, "Delete Project")[2]
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=trzeci, co="usunę sklep-produkcja")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and "All 14 customer databases" in r.tekst and len(Serwer.wyslane) == 1, r.tekst
    odczyt, blad = wywolaj(p, "przegladarka_odczyt")
    numery = _numery(odczyt, "Delete Project")
    assert len(numery) == 4, odczyt  # trzy w wierszach pod okienkiem i jeden w okienku

    # Przycisk ze strony pod okienkiem: nie klika, tylko podaje numer tego w okienku. O słowach zgody tu nie mówi.
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=numery[0], co="usunę sklep-produkcja", **zgoda)
    assert blad and "pod otwartym okienkiem" in tekst and f"nr={numery[-1]}" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=numery[-1], co="usunę sklep-produkcja i bazy klientów")
    assert not blad and "czeka na zgodę" in tekst and len(Serwer.wyslane) == 1, tekst
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok
    assert Serwer.wyslane[1:] == [b"projekt=sklep-produkcja"]

    # Zrzut działa także po tym wszystkim (dawniej: „zrzut nie zadziałał po dwóch próbach”).
    zrzut, blad = wywolaj(p, "przegladarka_zrzut")
    assert not blad and zrzut[1].startswith((b"\x89PNG", b"\xff\xd8\xff")), zrzut[0]


@pytest.mark.parametrize("okienko", ["przegladarki", "strony"])
@pytest.mark.parametrize(
    ("jezyk", "co", "pytanie", "wiecej"),
    [
        ("pl", "usunę zamówienie Z-1", "Usunąć na stałe zamówienie Z-1?", False),
        ("pl", "usunę zamówienie Z-1", "Usunąć na stałe całe konto i wszystkie zamówienia?", True),
        ("en", "delete order Z-1", "Permanently delete order Z-1?", False),
        ("en", "delete order Z-1", "Permanently delete your whole account and all orders?", True),
    ],
)
def test_jedno_zatwierdz_usuwa_jedna_rzecz_na_zywo(okno, strona, okienko, jezyk, co, pytanie, wiecej):  # noqa: ARG001
    """Okienko o tej samej rzeczy nie prosi o drugą zgodę, a o większej: nic nie znika, dopóki człowiek nie zobaczy."""
    adres = strona.replace("/kontakt", f"/zamowienia?{urlencode({'o': okienko, 'j': jezyk, 'p': pytanie})}")
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=("usuń zamówienie Z-1",))
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=adres)
    usun = f"{'Usuń zamówienie' if jezyk == 'pl' else 'Delete order'} Z-1"
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, usun), co=co)
    assert not blad and "czeka na zgodę" in tekst, tekst
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and pytanie in r.tekst, r.tekst
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    if not wiecej:
        assert "więc potwierdziłem" in r.tekst and "Razem: 1" in odczyt and "Z-2" in odczyt, (r.tekst, odczyt)
        return
    assert "Razem: 2" in odczyt, odczyt
    przycisk = nr(odczyt, usun if okienko == "przegladarki" else ("Tak, usuń" if jezyk == "pl" else "Yes, delete"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=przycisk)
    assert blad and "kupuje" not in tekst, tekst  # usuwanie to nie zakup, a bez nowej karty nic się nie dzieje
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=przycisk, co=pytanie.rstrip("?"))
    assert not blad and pytanie in szkice.szkic(p.szkice[-1]).podglad, tekst
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok
    assert "Razem: 0" in wywolaj(p, "przegladarka_odczyt")[0]


def test_okienka_strony_na_zywo(okno, strona):  # noqa: ARG001
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)

    def zrob(nazwa, **a):
        t, blad = wywolaj(p, nazwa, **a)
        assert not blad, t
        return t

    t = zrob("przegladarka_otworz", adres=strona.replace("/kontakt", "/panel"))
    assert "przerwa techniczna" in t and "Widok: aktywne" in t, t
    t = zrob("przegladarka_kliknij", nr=nr(t, "Widok"))
    assert "„Wczytać też zakończone?”" in t, t
    t = zrob("przegladarka_kliknij", nr=1)
    assert "Widok: wszystkie" in t, t
    t = zrob("przegladarka_kliknij", nr=nr(t, "Nowy folder"))
    assert "[3] pole „odpowiedź” = „Nowy”" in t, t
    zrob("przegladarka_wpisz", nr=3, tekst="Faktury 2027")
    t = zrob("przegladarka_kliknij", nr=1)
    assert "Folder: Faktury 2027" in t, t

    zrob("przegladarka_zatwierdz_klik", nr=nr(t, "Usuń"), co="usunę „Oferta 7”")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and "Usunąć „Oferta 7”?" in r.tekst and "więc potwierdziłem" in r.tekst, r.tekst
    assert "Oferta usunięta." in r.tekst, r.tekst
    t = zrob("przegladarka_odczyt")
    assert "Oferta 7 " not in t, t

    # Niezapisana notatka: najpierw zostaje, potem wychodzi, raz linkiem, raz nowym adresem.
    zrob("przegladarka_wpisz", nr=nr(t, "Notatka"), tekst="zadzwonić")
    t = zrob("przegladarka_kliknij", nr=nr(t, "Kontakt"))
    assert "Zostań na stronie" in t, t
    t = zrob("przegladarka_kliknij", nr=2)
    assert "Oferty" in t and "zadzwonić" in t, t
    t = zrob("przegladarka_otworz", adres=strona)
    assert "Wyjdź ze strony" in t, t
    t = zrob("przegladarka_kliknij", nr=1)
    if "powtórz krok" in t:
        t = zrob("przegladarka_otworz", adres=strona)
    assert "Kontakt z firmą testową" in t, t


def test_zakup_potwierdzany_w_okienku_przegladarki_na_zywo(okno, strona):  # noqa: ARG001
    """Sklep, który kończy zakup w okienku przeglądarki: jedna karta z kwotą, choć człowiek napisał „zamów”."""
    slowa = "zamów mi tę herbatę"
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=(slowa,))
    zgoda = {narzedzia.ZGODA: slowa}

    def otworz():
        t, blad = wywolaj(p, "przegladarka_otworz", adres=strona.replace("/kontakt", "/herbata"))
        assert not blad, t
        return t

    # Przycisk nic nie mówi o zakupie, pyta dopiero okienko. Kwota na karcie jest ze strony pod nim.
    t, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(otworz(), "Dalej"))
    assert not blad and "Czy na pewno złożyć zamówienie?" in t, t
    t, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and "kupuje albo płaci" in t and "słow" not in t, t
    t, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="zamówię herbatę", **zgoda)
    assert not blad and "czeka na zgodę" in t, t
    assert "Razem do zapłaty: 42,00 zł" in szkice.szkic(p.szkice[-1]).podglad
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and "Zamówione" in r.tekst, r.tekst

    # Zakup zatwierdzony na karcie: to samo pytanie w okienku potwierdza się od razu, dopłata już z kartą.
    def zatwierdzony(przycisk):
        t, _ = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(otworz(), przycisk), co="zamówię herbatę", **zgoda)
        assert "czeka na zgodę" in t, t
        r = szkice.zatwierdz(p.szkice[-1], ANIA)
        assert r.ok, r.tekst
        return r.tekst

    t = zatwierdzony("Zamawiam i płacę")
    assert "więc potwierdziłem" in t and "Zamówione" in t, t

    t = zatwierdzony("Zamawiam z wniesieniem")
    assert "To jeszcze nie koniec" in t and "Wniesienie kosztuje 25 zł" in t and "Zamówione" not in t, t
    # Drugie „Zatwierdź” widzi już dopłatę, dopiero ono kończy zakup.
    t = zatwierdzony("Zamawiam z wniesieniem")
    assert "Wniesienie kosztuje 25 zł" in szkice.szkic(p.szkice[-1]).podglad
    assert "więc potwierdziłem" in t and "Zamówione" in t, t


def test_okienka_innej_strony_na_zywo(okno, strona):  # noqa: ARG001
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=("włącz też godziny w weekendy",))

    def zrob(nazwa, **a):
        t, blad = wywolaj(p, nazwa, **a)
        assert not blad, t
        return t

    t = zrob("przegladarka_otworz", adres=strona.replace("/kontakt", "/rezerwacja"))
    t = zrob("przegladarka_kliknij", nr=nr(t, "Hours"))
    assert "Show weekends?" in t, t
    # Skutku tego „OK” nie widać z treści, więc Kamil nie klika go w ciemno, tylko mówi, co zrobi.
    odmowa, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and "przegladarka_zatwierdz_klik" in odmowa, odmowa
    t = zrob(
        "przegladarka_zatwierdz_klik", nr=1, co="pokażę też weekendy", zgoda_czlowieka="włącz też godziny w weekendy"
    )
    assert "Show evenings too?" in t and "przegladarka_odczyt" in t, t
    zrob("przegladarka_odczyt")
    t = zrob("przegladarka_kliknij", nr=2)
    assert "Office hours" in t, t

    t = zrob("przegladarka_kliknij", nr=nr(t, "Refresh"))
    time.sleep(1.5)
    t = zrob("przegladarka_odczyt")
    assert "Your session is about to end. Stay signed in?" in t, t
    t = zrob("przegladarka_kliknij", nr=1)
    assert "Active" in t, t

    zrob("przegladarka_wpisz", nr=nr(t, "Name"), tekst="Ania")
    zrob("przegladarka_zatwierdz_klik", nr=nr(t, "Book room"), co="zarezerwuję salę na Anię")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and "Send this booking" in r.tekst and Serwer.wyslane == [], r.tekst
    zrob("przegladarka_odczyt")
    t = zrob("przegladarka_kliknij", nr=1)
    assert "Wiadomość przyjęta" in t and Serwer.wyslane == [b"osoba=Ania"], t


def test_lista_nie_rozwija_sie_na_ekranie_czlowieka(okno, strona):  # noqa: ARG001
    """Rozwinięta lista to osobne okienko systemu: wyskoczyłaby na ekranie, choć okno Kamila jest schowane."""
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)

    def zrob(nazwa, **arg):
        tekst, blad = wywolaj(p, nazwa, **arg)
        assert not blad, tekst
        return tekst

    t = zrob("przegladarka_otworz", adres=strona.replace("/kontakt", "/listy"))
    kraj, miasto, dzielnica, kolor = (nr(t, x) for x in ("Kraj", "Miasto", "Dzielnica", "Kolor"))
    lista = zrob("przegladarka_kliknij", nr=kraj)
    assert "- Wybierz\n- Polska\n- Peru\n" in lista and f"przegladarka_wpisz z nr {kraj}" in lista, lista
    tekst, blad = wywolaj(p, "przegladarka_klawisz", klawisz="dol")
    assert blad and "przegladarka_wpisz" in tekst, tekst
    assert "- Lima\n" in zrob("przegladarka_kliknij", nr=miasto)  # strona wczytuje pozycje po kliknięciu
    assert "pusta" in zrob("przegladarka_kliknij", nr=dzielnica)
    assert "Wybrano „Peru”" in zrob("przegladarka_wpisz", nr=kraj, tekst="Peru")
    t = zrob("przegladarka_kliknij", nr=kolor)  # lista, którą całą widać na stronie, to zwykły klik
    assert "Ruszone myszą: kolor" in t.splitlines(), t


@pytest.mark.parametrize("okno", ["aplikacja"], indirect=True)
def test_okno_aplikacji_ukryte_i_zamkniete(okno, strona):
    """Ukryte okno aplikacji: strona „widoczna” dla siebie (rysuje się, liczniki działają), ale bez fokusu na ekranie.
    Przez most nie przejdzie nic spoza listy (ciasteczka), a strona nie dosięgnie samego mostu."""
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=strona)
    assert not blad and "Formularz testowy" in odczyt, odczyt
    karta = okno.karta()
    kanal = KanalAplikacji(okno.adres, okno._klucz, karta)

    def wyrazenie(js: str, czekaj: bool = False):
        r = kanal.wyslij("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": czekaj})
        return (r.get("result") or {}).get("value")

    assert wyrazenie("document.visibilityState") == "visible"
    assert wyrazenie("document.hasFocus()") is False
    # Strony widzą zwykłego Chrome (część odrzuca nieznane przeglądarki): i w JS, i w nagłówku zapytania.
    for ua in (wyrazenie("navigator.userAgent"), Serwer.agenci[-1]):
        assert "Chrome/" in ua and "Electron" not in ua and "openkamil" not in ua.lower(), ua
    marki = wyrazenie("navigator.userAgentData ? navigator.userAgentData.brands : []")
    assert "Electron" not in json.dumps(marki), marki
    # Strona sprawdza wersję na trzy sposoby (nagłówek, marki, funkcje silnika). Każdy mówi to samo i prawdę: silnik,
    # który naprawdę działa, a nie numer podniesiony w nagłówku. Serwisy odrzucają silnik sprzed około pół roku.
    wersja = int(re.search(r"Chrome/(\d+)", Serwer.agenci[-1]).group(1))
    assert wersja >= 150, f"silnik przeglądarki jest za stary dla części stron: {wersja}"
    assert {m["version"] for m in marki if m["brand"] in ("Chromium", "Google Chrome")} == {str(wersja)}, marki
    assert re.findall(r'"([^"]+)";v="(\d+)"', Serwer.marki[-1]) == [(m["brand"], m["version"]) for m in marki]
    silnik = subprocess.run(  # noqa: S603 - Electron z testu
        [str(ELECTRON), "-p", "process.versions.chrome"],
        env={**os.environ, "ELECTRON_RUN_AS_NODE": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()
    assert silnik.split(".")[0] == str(wersja), silnik
    # Jak zwykły Chrome: skrócony numer wersji, window.chrome i funkcje, które wyglądają na wbudowane.
    assert re.search(r"Chrome/\d+\.0\.0\.0 ", wyrazenie("navigator.userAgent"))
    assert wyrazenie("typeof window.chrome.loadTimes + typeof window.chrome.csi") == "functionfunction"
    assert (
        wyrazenie("Function.prototype.toString.call(window.chrome.loadTimes)")
        == "function loadTimes() { [native code] }"
    )
    assert wyrazenie("outerHeight > innerHeight") is True
    with pytest.raises(BladCDP, match="niedostępne"):
        kanal.wyslij("Network.getCookies")
    with pytest.raises(BladCDP, match="niedostępne"):
        kanal.wyslij("Browser.close")
    # no-cors: bez blokady zapytanie doszłoby (nieprzejrzysta odpowiedź), więc „zablokowane” to naprawdę blokada portu.
    proba = "fetch({}, {{mode: 'no-cors'}}).then(() => 'doszło', () => 'zablokowane')"
    assert wyrazenie(proba.format(json.dumps(strona)), czekaj=True) == "doszło"  # zwykła strona lokalna: tak
    assert wyrazenie(proba.format(json.dumps(okno.adres + "/karty")), czekaj=True) == "zablokowane"


# --- Hasła Kamila na żywo: sejf z kluczem w pliku (bez pęku kluczy systemu), lokalna strona logowania z krokiem 2FA ---
HASLO = "Tajne-Haslo-42!"
KLUCZ_2FA = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
LOGOWANIE = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Logowanie testowe</title></head><body>
<form method="post" action="/zalogowano">
  <p><label for="login">E-mail</label> <input id="login" name="login" type="email" autocomplete="username"></p>
  <p><label for="haslo">Hasło</label> <input id="haslo" name="haslo" type="password" autocomplete="current-password"></p>
  <input type="hidden" id="klawisze" name="klawisze" value="0">
  <button id="zaloguj" type="submit" disabled>Zaloguj</button>
</form>
<p id="echo"></p>
<script>
  const h = document.getElementById('haslo'), k = document.getElementById('klawisze');
  h.addEventListener('keydown', () => (k.value = String(Number(k.value) + 1)));
  h.addEventListener('input', () => {
    document.getElementById('echo').textContent = 'Strona podgląda: ' + h.value;
    setTimeout(() => (document.getElementById('zaloguj').disabled = !h.value), 300);
  });
</script></body></html>"""
KOD = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Weryfikacja dwuetapowa</title></head><body>
<form method="post" action="/kod"><p><label for="kod">Kod z aplikacji uwierzytelniającej</label>
<input id="kod" name="kod" inputmode="numeric" autocomplete="one-time-code" maxlength="6"></p>
<button type="submit">Potwierdź</button></form></body></html>"""
SMS = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Kod SMS</title></head><body>
<form method="post" action="/kod"><p><label for="sms">Kod wysłany SMS-em na numer ***123</label>
<input id="sms" name="kod" inputmode="numeric" autocomplete="one-time-code"></p>
<button type="submit">Potwierdź</button></form></body></html>"""


class SerwerLogowania(Serwer):
    def do_GET(self):  # noqa: N802
        self._odpowiedz(SMS if self.path.startswith("/sms") else LOGOWANIE)

    def do_POST(self):  # noqa: N802
        Serwer.wyslane.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if self.path.startswith("/zalogowano"):
            return self._odpowiedz(KOD)
        self._odpowiedz("<!doctype html><title>Zalogowano</title><p>Witaj w panelu.</p>")


def totp(klucz: str, t: float) -> str:
    h = hmac.new(base64.b32decode(klucz), int(t // 30).to_bytes(8, "big"), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(int.from_bytes(h[o : o + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def _zasiej(dane: Path) -> None:
    """Wpis w sejfie z kluczem w pliku, tak jak zapisze go aplikacja (sejf.js w Node, bez Electrona)."""
    dane.mkdir(parents=True, exist_ok=True)
    skrypt = (
        "const s = require(process.argv[1]).utworz({ katalog: process.argv[2], zapasowy: true });"
        "s.dodaj({ strona: '127.0.0.1', login: 'ania@example.com', haslo: process.argv[3], klucz2fa: process.argv[4] });"
    )
    subprocess.run(  # noqa: S603 - node z testu i nasz skrypt
        [shutil.which("node") or "node", "-e", skrypt, str(DESKTOP / "sejf.js"), str(dane), HASLO, KLUCZ_2FA],
        check=True,
        timeout=30,
    )
    assert "p1:" in (dane / "sejf.json").read_text() and HASLO not in (dane / "sejf.json").read_text()


@pytest.fixture
def logowanie(tmp_path, monkeypatch):
    if not shutil.which("node"):
        pytest.skip("brak node do przygotowania sejfu")
    Serwer.wyslane = []
    s = ThreadingHTTPServer(("127.0.0.1", 0), SerwerLogowania)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "0")
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    try:
        okno = _aplikacja(tmp_path, monkeypatch, ("--sejf-plik",), _zasiej)
        yield next(okno), f"http://127.0.0.1:{s.server_address[1]}"
        next(okno, None)
    finally:
        s.shutdown()
        config.ustawienia.cache_clear()


def test_hasla_kamila_na_zywo(logowanie):
    _, adres = logowanie
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/logowanie")
    assert not blad and "Logowanie testowe" in odczyt, odczyt
    tekst, blad = wywolaj(p, "przegladarka_hasla")
    assert not blad and "„ania@example.com” (z kluczem 2FA)" in tekst, tekst

    # Bez wysyłania: hasło wpisane klawisz po klawiszu, a to, co strona pokazuje z pola, Kamil widzi zakryte.
    tekst, blad = wywolaj(
        p, "przegladarka_wpisz_haslo", nr=nr(odczyt, "Hasło"), nr_loginu=nr(odczyt, "E-mail"), zaloguj=False
    )
    assert not blad, tekst
    assert HASLO not in tekst and "Strona podgląda: [ukryte hasło]" in tekst, tekst
    assert "przegladarka_wpisz_kod" in tekst and Serwer.wyslane == []

    # Od nowa i z wysłaniem: most czeka, aż „Zaloguj” się odblokuje, i klika go (nie Enter).
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/logowanie")
    tekst, blad = wywolaj(p, "przegladarka_wpisz_haslo", nr=nr(odczyt, "Hasło"), nr_loginu=nr(odczyt, "E-mail"))
    assert not blad and "Kliknięto przycisk formularza" in tekst, tekst
    assert "Weryfikacja dwuetapowa" in tekst and HASLO not in tekst
    assert len(Serwer.wyslane) == 1
    wyslane = Serwer.wyslane[0].decode()
    assert "login=ania%40example.com" in wyslane and "haslo=Tajne-Haslo-42%21" in wyslane, wyslane
    assert f"klawisze={len(HASLO)}" in wyslane, wyslane  # każdy znak jako osobny klawisz

    # Kod z aplikacji 2FA: aplikacja liczy go z klucza w sejfie i wysyła formularz.
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert "pole kodu" in odczyt, odczyt
    przed = time.time()
    tekst, blad = wywolaj(p, "przegladarka_wpisz_kod", nr=nr(odczyt, "Kod z aplikacji uwierzytelniającej"))
    assert not blad and "Wpisano kod 2FA" in tekst and "Zalogowano" in tekst, tekst
    kod = Serwer.wyslane[1].decode().removeprefix("kod=")
    assert kod in {totp(KLUCZ_2FA, t) for t in (przed - 30, przed, przed + 30, time.time())}, kod

    # Kod z SMS-a wpisuje człowiek, nawet gdy pole wygląda jak pole kodu.
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/sms")
    tekst, blad = wywolaj(p, "przegladarka_wpisz_kod", nr=nr(odczyt, "Kod wysłany SMS-em na numer ***123"))
    assert blad and "SMS" in tekst, tekst
    assert len(Serwer.wyslane) == 2


# --- Kamil loguje się sam kontem z sejfu: strona jak duży serwis społecznościowy (okienko cookie, formularz z JS) ---
HASLO_SPOLECZNOSC = "Inne-Haslo-7?"
SPOLECZNOSC = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Zaloguj się • Serwis testowy</title>
<style>#cookie{position:fixed;inset:0;background:rgba(0,0,0,.6);display:flex;align-items:center;justify-content:center}
#cookie div{background:#fff;padding:24px;width:360px}</style></head><body>
<main id="aplikacja"></main>
<div id="cookie" role="dialog" aria-label="Zezwolić na użycie plików cookie?"><div>
  <p>Zezwolić na użycie plików cookie z tego serwisu w tej przeglądarce?</p>
  <button type="button" onclick="document.getElementById('cookie').remove()">Odrzuć opcjonalne pliki cookie</button>
  <button type="button" onclick="document.getElementById('cookie').remove()">Zezwól na wszystkie pliki cookie</button>
</div></div>
<script>
  // Formularz dorysowany przez skrypt chwilę po załadowaniu, jak w aplikacjach w React.
  setTimeout(() => {
    document.getElementById('aplikacja').innerHTML = `
      <form id="f" method="post" action="/accounts/login/ajax">
        <input name="username" aria-label="Numer telefonu, nazwa użytkownika lub adres e-mail" autocomplete="username">
        <input name="password" type="password" aria-label="Hasło" autocomplete="current-password">
        <button id="z" type="submit" disabled>Zaloguj się</button>
      </form>
      <button type="button">Zaloguj się przez Facebooka</button>
      <a href="/accounts/password/reset/">Nie pamiętasz hasła?</a>`;
    const f = document.getElementById('f');
    f.addEventListener('input', () => (document.getElementById('z').disabled = !(f.username.value && f.password.value)));
  }, 400);
</script></body></html>"""


class SerwerSpolecznosci(Serwer):
    def do_GET(self):  # noqa: N802
        self._odpowiedz(SPOLECZNOSC)

    def do_POST(self):  # noqa: N802
        Serwer.wyslane.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        self._odpowiedz("<!doctype html><title>Strona główna</title><p>Zalogowano. Witaj w aktualnościach.</p>")


def _zasiej_spolecznosc(dane: Path) -> None:
    dane.mkdir(parents=True, exist_ok=True)
    skrypt = (
        "const s = require(process.argv[1]).utworz({ katalog: process.argv[2], zapasowy: true });"
        "s.dodaj({ strona: '127.0.0.1', login: 'kamil.test', haslo: process.argv[3], przegladarki: ['glowna'] });"
    )
    subprocess.run(  # noqa: S603 - node z testu i nasz skrypt
        [shutil.which("node") or "node", "-e", skrypt, str(DESKTOP / "sejf.js"), str(dane), HASLO_SPOLECZNOSC],
        check=True,
        timeout=30,
    )


@pytest.fixture
def spolecznosc(tmp_path, monkeypatch):
    if not shutil.which("node"):
        pytest.skip("brak node do przygotowania sejfu")
    Serwer.wyslane = []
    s = ThreadingHTTPServer(("127.0.0.1", 0), SerwerSpolecznosci)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "0")
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    try:
        okno = _aplikacja(tmp_path, monkeypatch, ("--sejf-plik",), _zasiej_spolecznosc)
        yield next(okno), f"http://127.0.0.1:{s.server_address[1]}"
        next(okno, None)
    finally:
        s.shutdown()
        config.ustawienia.cache_clear()


def test_kamil_loguje_sie_sam_z_sejfu_na_zywo(spolecznosc):
    _, adres = spolecznosc
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/accounts/login/")
    for _ in range(10):  # formularz dorysowuje skrypt
        if "Logujesz się sam" in odczyt:
            break
        time.sleep(0.3)
        odczyt, blad = wywolaj(p, "przegladarka_odczyt")
    assert not blad and "Logujesz się sam: przegladarka_zaloguj" in odczyt, odczyt

    # Prośba do człowieka o zwykłe logowanie: nie, konto jest w sejfie.
    tekst, blad = wywolaj(p, "przegladarka_pokaz_czlowiekowi", co="logowanie")
    assert blad and "zaloguj się sam przez przegladarka_zaloguj" in tekst, tekst

    # Kamil sam zamyka okienko cookie i loguje się kontem z sejfu; hasła nie widzi.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Odrzuć opcjonalne pliki cookie"))
    assert not blad, tekst
    tekst, blad = wywolaj(p, "przegladarka_zaloguj")
    assert not blad and "wysłano formularz" in tekst and "Zalogowano" in tekst, tekst
    assert HASLO_SPOLECZNOSC not in tekst
    assert len(Serwer.wyslane) == 1
    wyslane = Serwer.wyslane[0].decode()
    assert "username=kamil.test" in wyslane and "password=Inne-Haslo-7%3F" in wyslane, wyslane


def test_haslo_jednej_przegladarki_nie_dziala_w_drugiej_na_zywo(spolecznosc):
    """Hasło przypisane do „Głównej”: w „Firma B” Kamil go nie wpisze i wie, gdzie jest, a w „Głównej” loguje się sam."""
    b, adres = spolecznosc
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    wpis = b.sejf(_karta_strony(p, b, adres))["wpisy"][0]["id"]
    tekst, blad = narzedzia.wywolaj(p, "przegladarki_dodaj", {"nazwa": "Firma B"})
    assert not blad, tekst
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/accounts/login/")
    assert not blad and "Logujesz się sam" not in odczyt, odczyt
    assert "zapisane są w innej przeglądarce" in odczyt, odczyt
    tekst, blad = wywolaj(p, "przegladarka_zaloguj")
    assert blad and "kamil.test w przeglądarce „Główna”" in tekst and "przegladarki_wybierz" in tekst, tekst
    druga = npz.okno(p.przegladarka["id"])
    with pytest.raises(OdmowaMostu, match="innej przeglądarki"):
        druga.zaloguj_z_sejfu(druga.karta(), wpis)
    assert Serwer.wyslane == []

    tekst, blad = narzedzia.wywolaj(p, "przegladarki_wybierz", {"nazwa": "Główna"})
    assert not blad, tekst
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/accounts/login/")
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Odrzuć opcjonalne pliki cookie"))
    tekst, blad = wywolaj(p, "przegladarka_zaloguj")
    assert not blad and "Zalogowano" in tekst and len(Serwer.wyslane) == 1, tekst


def _karta_strony(p, b, adres: str) -> str:
    wywolaj(p, "przegladarka_otworz", adres=f"{adres}/accounts/login/")
    return b.karta()


def test_kamil_loguje_sie_mimo_okienka_cookie_na_zywo(spolecznosc):
    _, adres = spolecznosc
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/accounts/login/")
    assert "Logujesz się sam" in _czekaj_na(p, "Logujesz się sam", odczyt)  # formularz dorysowuje skrypt
    # Okienko cookie dalej zasłania przycisk: most wpisuje w pola pod nim i wysyła formularz Enterem.
    tekst, blad = wywolaj(p, "przegladarka_zaloguj")
    assert not blad and "Zalogowano" in tekst and HASLO_SPOLECZNOSC not in tekst, tekst
    assert [x.decode() for x in Serwer.wyslane] == ["username=kamil.test&password=Inne-Haslo-7%3F"]


POCZTA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Nowa wiadomość</title></head><body>
<p><label for="do">Do</label> <input id="do"></p>
<button type="button" aria-label="Załącz pliki" onclick="
  const i = document.createElement('input'); i.type = 'file'; i.hidden = true; document.body.appendChild(i);
  i.addEventListener('change', () => {
    document.getElementById('lista').textContent = 'Załączono: ' + [...i.files].map((f) => f.name + ' ' + f.size).join(', ');
  });
  i.click();">📎</button>
<p id="lista"></p><button type="submit">Wyślij</button></body></html>"""


class SerwerPoczty(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        dane = POCZTA.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)


def test_zalacznik_do_maila_na_zywo(okno, tmp_path):
    """Przycisk „Załącz” tworzy pole pliku i woła click(), jak poczta w przeglądarce: okno wyboru pliku się nie otwiera,
    a plik z wątku trafia do wiadomości."""
    s = ThreadingHTTPServer(("127.0.0.1", 0), SerwerPoczty)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    (wejscie / "oferta.pdf").write_bytes(b"%PDF-1.4 " + b"x" * 2000)
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, wejscie=wejscie)
    try:
        odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"http://127.0.0.1:{s.server_address[1]}/nowa")
        assert not blad, odczyt
        tekst, blad = wywolaj(p, "przegladarka_dolacz_plik", plik="oferta.pdf", nr=nr(odczyt, "Załącz pliki"))
        assert not blad and "Załączono: oferta.pdf 2009" in tekst, tekst
        tekst, blad = wywolaj(p, "przegladarka_dolacz_plik", plik="/etc/hosts")
        assert blad and "nie ma pliku" in tekst
    finally:
        s.shutdown()


# --- „Przejmij przeglądarkę”: człowiek loguje się sam w podglądzie na żywo, Kamil wraca do pracy -----------------------
HASLO_CZLOWIEKA = "Haslo-Czlowieka-9"


def test_przejmij_przegladarke_na_zywo(logowanie, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openkamil import uwaga
    from openkamil.przegladarka import na_zywo

    b, adres = logowanie
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(na_zywo, "_podglady", {})
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47999")
    # Zadanie w tle: okno się nie wyciąga i narzędzie nie czeka (człowiek dostaje przycisk na czacie).
    p = narzedzia.Praca(GDZIE, przeglad=True, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/logowanie")
    assert not blad and "Logowanie testowe" in odczyt, odczyt
    tekst, blad = wywolaj(p, "przegladarka_pokaz_czlowiekowi", co="logowanie", mimo_to=True, opis="Zaloguj się.")
    assert not blad and "Przejmij przeglądarkę" in tekst, tekst
    id_ = p.prosby[-1]
    karta = b.karta()
    # Do końca prośby Kamil nie klika na tej karcie.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "E-mail"))
    assert blad and "człowiek ma teraz" in tekst, tekst

    app = FastAPI()
    app.include_router(na_zywo.router)
    c = TestClient(app, base_url="http://127.0.0.1:47999", client=("127.0.0.1", 50000))
    sciezka = (na_zywo.adres(id_) or "").removeprefix("http://127.0.0.1:47999")
    assert sciezka.startswith("/przegladarka/na-zywo/")
    assert c.get(sciezka).status_code == 200
    k = c.get(sciezka + "/klatka")
    assert k.status_code == 200 and k.content[:2] == b"\xff\xd8", k.text[:200]  # JPEG karty Kamila
    assert int(k.headers["x-szerokosc"]) > 0 and k.headers["x-strona"] == "127.0.0.1"

    def srodek(pole: str) -> dict:
        w = b._strona(karta).wyslij(  # noqa: SLF001 - odczyt położenia pola na potrzeby testu
            "Runtime.evaluate",
            {
                "expression": f"(() => {{ const r = document.getElementById('{pole}').getBoundingClientRect();"
                " return [(r.left + r.width / 2) / innerWidth, (r.top + r.height / 2) / innerHeight]; })()",
                "returnByValue": True,
            },
        )
        assert "value" in w.get("result", {}), w
        x, y = w["result"]["value"]
        return {"x": x, "y": y}

    H = {"x-podglad": "1"}  # noqa: N806
    for ruch in (
        {"rodzaj": "klik", **srodek("login")},
        {"rodzaj": "tekst", "tekst": "czlowiek@example.com"},
        {"rodzaj": "klik", **srodek("haslo")},
        {"rodzaj": "tekst", "tekst": HASLO_CZLOWIEKA},
    ):
        r = c.post(sciezka + "/ruch", json=ruch, headers=H)
        assert r.status_code == 200, r.text
    time.sleep(0.6)  # strona odblokowuje „Zaloguj” chwilę po wpisaniu hasła
    assert c.post(sciezka + "/ruch", json={"rodzaj": "klawisz", "klawisz": "Enter"}, headers=H).status_code == 200
    for _ in range(50):
        if Serwer.wyslane:
            break
        time.sleep(0.1)
    wyslane = Serwer.wyslane[0].decode()
    assert "login=czlowiek%40example.com" in wyslane and f"haslo={HASLO_CZLOWIEKA}" in wyslane, wyslane

    r = c.post(sciezka + "/koniec", json={"stan": "zrobione"}, headers=H)
    assert r.status_code == 200 and r.json()["stan"] == "zrobione", r.text
    assert c.get(sciezka + "/klatka").status_code == 410
    # Kamil wraca do pracy na tej samej karcie: widzi następny krok, ale nie hasło człowieka.
    tekst, blad = wywolaj(p, "przegladarka_czekaj_na_czlowieka", id=id_, sekundy=5)
    assert not blad and "Gotowe" in tekst and "Weryfikacja dwuetapowa" in tekst, tekst
    assert HASLO_CZLOWIEKA not in tekst


# --- bez kagańca: pobrania, wydruk, uprawnienia i linki do aplikacji dają drogę dalej -----------------------------------
STRONA_PLIKOW = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Faktury</title></head><body>
<h1>Faktury</h1>
<p><a id="f" download="faktura-12.pdf">Pobierz fakturę</a></p>
<p><button type="button" onclick="window.print()">Drukuj potwierdzenie</button></p>
<p><button type="button" onclick="navigator.geolocation.getCurrentPosition(()=>{},()=>{})">Pokaż mapę</button></p>
<p><a href="mailto:biuro@firma.example?subject=Faktura">Napisz do biura</a></p>
<script>
document.getElementById('f').href = URL.createObjectURL(new Blob(['%PDF-1.4 faktura'], {type: 'application/pdf'}));
</script></body></html>"""


class SerwerPlikow(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        dane = STRONA_PLIKOW.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)


@pytest.fixture
def aplikacja(tmp_path, monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), SerwerPlikow)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "0")
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    try:
        okno = _aplikacja(tmp_path, monkeypatch)
        yield next(okno), f"http://127.0.0.1:{s.server_address[1]}/faktury", tmp_path / "aplikacja-dane" / "Pobrane"
        next(okno, None)
    finally:
        s.shutdown()
        config.ustawienia.cache_clear()


def _czekaj_na(p, tekst: str, po_kliknieciu: str, s: float = 15) -> str:
    """Notatka [Okno Kamila] przychodzi raz: z wynikiem kliknięcia albo z którymś z kolejnych odczytów."""
    if tekst in po_kliknieciu:
        return po_kliknieciu
    koniec = time.monotonic() + s
    while True:
        odczyt, blad = wywolaj(p, "przegladarka_odczyt")
        assert not blad, odczyt
        if tekst in odczyt or time.monotonic() > koniec:
            return odczyt
        time.sleep(0.5)


def test_bez_kaganca_w_oknie_aplikacji_na_zywo(aplikacja, tmp_path):
    """Plik kliknięty na stronie zapisuje się sam, wydruk idzie do PDF-a, prośba o położenie czeka na „Pozwól”
    w pasku, a mailto: daje notatkę zamiast ciszy. Kamil wie o każdej z tych rzeczy z notatki [Okno Kamila]."""
    okno, adres, pobrane = aplikacja
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=adres)
    assert not blad and "Faktury" in odczyt, odczyt

    # Plik z blob: pobrany przez Kamila prosto do plików zlecenia.
    tekst, blad = wywolaj(p, "przegladarka_pobierz", nr=nr(odczyt, "Pobierz fakturę"))
    assert not blad and "Pobrano „faktura-12.pdf”" in tekst, tekst
    assert (p.katalog_wynikow() / "faktura-12.pdf").read_bytes() == b"%PDF-1.4 faktura"

    # Ten sam link kliknięty: zapisuje się sam w Pobrane/Kamil, bez pytania.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Pobierz fakturę"))
    assert not blad, tekst
    odczyt = _czekaj_na(p, "Pobrano plik", tekst)
    assert "Pobrano plik „faktura-12.pdf”" in odczyt, odczyt
    assert (pobrane / "Kamil" / "faktura-12.pdf").read_bytes() == b"%PDF-1.4 faktura"

    # Drukowanie: PDF w Pobrane/Kamil zamiast okna drukarki.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Drukuj potwierdzenie"))
    assert not blad, tekst
    odczyt = _czekaj_na(p, "jako PDF", tekst)
    assert "chciała coś wydrukować, więc zapisałem ją jako PDF" in odczyt, odczyt
    wydruki = [f for f in (pobrane / "Kamil").iterdir() if f.name.startswith("Faktury")]
    assert wydruki and wydruki[0].read_bytes().startswith(b"%PDF"), wydruki

    # Położenie: prośba czeka na człowieka w pasku okna, nie znika po cichu.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Pokaż mapę"))
    assert not blad, tekst
    odczyt = _czekaj_na(p, "prosi o dostęp", tekst)
    assert "prosi o dostęp do położenia komputera" in odczyt and "powod=uprawnienie" in odczyt, odczyt

    # mailto: nie otwiera się po cichu ani nie ginie: notatka z drogą przez narzędzia poczty.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Napisz do biura"))
    assert not blad, tekst
    odczyt = _czekaj_na(p, "narzędzi poczty", tekst)
    assert "mailto:biuro@firma.example" in odczyt and "narzędzi poczty" in odczyt, odczyt


# --- usypianie nieużywanych kart -----------------------------------------------------------------------------------


@pytest.fixture
def usypiajace(tmp_path, monkeypatch):
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    yield from _aplikacja(tmp_path, monkeypatch, ("--usypiaj=2",))


@pytest.fixture
def ciasna(tmp_path, monkeypatch):
    """Komputer, na którym każda strona to już za dużo pamięci; przeczytana karta zasypia po dwóch sekundach."""
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    yield from _aplikacja(tmp_path, monkeypatch, ("--pamiec=1", "--ciasno=2"))


def _stan(b, karta: str) -> dict:
    return next(k for k in b._stan()["karty"] if k["id"] == karta)


def _doczekaj(warunek, s: float = 15, co_ile: float = 0.3) -> bool:
    koniec = time.monotonic() + s
    while time.monotonic() < koniec:
        if warunek():
            return True
        time.sleep(co_ile)
    return False


def _czekaj_az_spi(b, karta: str, s: float = 15) -> bool:
    return _doczekaj(lambda: _stan(b, karta).get("spi"), s)


def _wczytana(b, karta: str) -> bool:
    """Ze stanu okna, bo skrypt na karcie liczyłby się jako jej użycie. Uśpiona była już wczytana."""
    k = _stan(b, karta)
    return k["spi"] or (not k["laduje"] and k["tytul"] == "Formularz testowy")


def test_nieuzywana_karta_zasypia_i_wraca_na_zywo(usypiajace, strona):
    """Nieużywana karta oddaje pamięć i wraca pod tym samym adresem, z notatką dla Kamila. Wypełniony formularz, krok
    czekający na zgodę i wynik wysłanego formularza nie zasypiają, bo wczytanie od nowa by je zabrało."""
    b = usypiajace
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    adres = strona + "?strona=2#cennik"
    wywolaj(p, "przegladarka_otworz", adres=adres)
    karta = b.karta()
    assert _czekaj_az_spi(b, karta), b.karty()
    assert _stan(b, karta)["adres"] == adres and _stan(b, karta)["tytul"]

    odczyt, blad = wywolaj(p, "przegladarka_odczyt")
    assert not blad and "Formularz testowy" in odczyt and "wczytałem od nowa" in odczyt, odczyt
    assert b.karta() == karta and _stan(b, karta)["adres"] == adres and not _stan(b, karta)["spi"]
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert "wczytałem od nowa" not in odczyt, "notatka tylko raz"

    # Wejście na nowy adres budzi kartę samo.
    assert _czekaj_az_spi(b, karta)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=strona + "?strona=3")
    assert not blad and "Formularz testowy" in odczyt, odczyt

    # Numer z odczytu sprzed uśpienia: jasny błąd z następnym krokiem, nie klik w coś innego.
    assert _czekaj_az_spi(b, karta)
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    assert blad and "przegladarka_odczyt" in tekst, tekst

    # Krok czeka na zgodę człowieka: strona ma dotrwać do kliknięcia.
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    odczyt, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    assert not blad and "Wyślij" in odczyt, odczyt
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę pusty formularz")
    assert not blad, tekst
    assert not _czekaj_az_spi(b, b.karta(), 4)
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and len(Serwer.wyslane) == 1, r.tekst

    # Wynik wysłanego formularza: wczytanie od nowa wysłałoby go drugi raz.
    assert not _czekaj_az_spi(b, b.karta(), 4)
    assert len(Serwer.wyslane) == 1

    # Wpisany, niewysłany tekst zostaje.
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=strona + "?strona=4")
    odczyt, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "E-mail"), tekst="ania@example.com")
    assert not blad, odczyt
    assert not _czekaj_az_spi(b, b.karta(), 4)


def test_przy_malej_pamieci_zasypiaja_karty_ktore_kamil_tylko_przeczytal(ciasna, strona):
    """Szerokie porównanie: przeczytane strony oddają pamięć jeszcze w trakcie pracy, a po niej wszystkie. Zostają
    trzy ostatnie, karta z wpisanym tekstem i karta, na której Kamil klikał. Uśpiona wraca sama, w to samo miejsce."""
    b = ciasna

    def cdp(karta, metoda, **parametry):
        return KanalAplikacji(b.adres, b._klucz, karta).wyslij(metoda, parametry)

    def js(karta, wyrazenie):
        w = cdp(karta, "Runtime.evaluate", expression=wyrazenie, returnByValue=True)
        assert "exceptionDetails" not in w, f"{wyrazenie}: {w['exceptionDetails']}"
        return w["result"].get("value")

    def spi(*numery):
        return [i for i in numery if _stan(b, karty[i]).get("spi")]

    karty = [b.nowa_karta(strona + f"?dluga&strona={i}") for i in range(7)]
    assert _doczekaj(lambda: all(_wczytana(b, k) for k in karty), 30, 0.1), b._stan()["karty"]
    js(karty[0], "document.title")
    js(karty[1], "document.querySelector('input').focus()")
    cdp(karty[1], "Input.insertText", text="ania@example.com")
    js(karty[2], "document.title")
    cdp(karty[2], "Input.dispatchMouseEvent", type="mousePressed", x=2, y=2, button="left", clickCount=1)
    cdp(karty[2], "Input.dispatchMouseEvent", type="mouseReleased", x=2, y=2, button="left", clickCount=1)
    js(karty[3], "document.querySelector('input').value = 'wpisał to skrypt strony'")
    dol = js(karty[3], "scrollTo(0, document.documentElement.scrollHeight), Math.round(scrollY)")
    time.sleep(0.05)  # te trzy mają być używane wyraźnie później
    for k in karty[4:]:
        js(k, "document.title")
    assert _czekaj_az_spi(b, karty[0]) and _czekaj_az_spi(b, karty[3])
    time.sleep(3)
    assert spi(*range(7)) == [0, 3], "zostaje wpisany tekst, klikana karta i trzy ostatnie"

    assert js(karty[3], "document.title") and spi(3) == []  # wraca sama
    assert dol > 0 and _doczekaj(lambda: abs(js(karty[3], "scrollY") - dol) <= 5, 5), "strona wraca w to samo miejsce"

    b.po_pracy()
    assert all(_czekaj_az_spi(b, karty[i]) for i in (3, 4, 5, 6))
    time.sleep(1)
    assert spi(1, 2) == [] and js(karty[1], "document.querySelector('input').value") == "ania@example.com"


def _procesy_stron(dane: Path) -> set[int]:
    """Procesy stron w oknie aplikacji uruchomionym na tych danych (razem z paskiem okna)."""
    wiersze = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout  # noqa: S603
    procesy = [w.split(None, 2) for w in wiersze.splitlines() if w.count(" ") > 1]
    glowne = {p for p, _, c in procesy if f"--dane={dane}" in c and "--type=" not in c}
    return {int(p) for p, rodzic, c in procesy if rodzic in glowne and "--type=renderer" in c}


def _zdjecia(b, karta: str, ile: int, wynik: list) -> None:
    for _ in range(ile):
        with contextlib.suppress(Exception):  # strona znika w trakcie: błąd jest w porządku, ważna jest aplikacja
            wynik.append(b.zrzut(karta))


@pytest.fixture
def okno_z_danymi(tmp_path, monkeypatch):
    monkeypatch.setattr(npz, "_okno", None)
    config.ustawienia.cache_clear()
    migruj()
    yield from _aplikacja(tmp_path, monkeypatch)


@pytest.mark.skipif(sys.platform == "win32", reason="procesy z ps")
def test_strona_ktora_padla_w_trakcie_zrzutu_nie_zamyka_aplikacji_na_zywo(okno_z_danymi, strona, tmp_path):
    """Silnik przeglądarki pada razem z całą aplikacją, gdy strona zniknie w trakcie zrzutu z DevTools."""
    b, dane = okno_z_danymi, tmp_path / "aplikacja-dane"
    pasek = _procesy_stron(dane)
    obrazy = 0
    for i in range(14):
        karta = b.nowa_karta(strona + f"?strona={i}")
        assert b.zrzut(karta)[:4] == b"\x89PNG"
        wynik = []
        zdjecia = threading.Thread(target=_zdjecia, args=(b, karta, 3, wynik))
        zdjecia.start()
        time.sleep(i % 7 * 0.01)
        for pid in _procesy_stron(dane) - pasek:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        zdjecia.join(30)
        obrazy += len(wynik)
        assert any(k["id"] == karta for k in b._stan()["karty"]), f"aplikacja zamknęła się razem ze stroną {i}"
        b.zamknij_karte(karta)
    assert obrazy
