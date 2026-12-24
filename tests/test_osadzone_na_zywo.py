"""Strony złożone z części: ramki, gotowe elementy z własnym wnętrzem (shadow DOM) i klikalne kafelki bez roli.

Człowiek widzi jedną stronę, więc Kamil też ma ją widzieć w całości, klikać i wpisywać tymi samymi narzędziami, a zgoda
na wysłanie i maskowanie haseł mają działać tak samo jak na zwykłej stronie. Strony są lokalne i celowo różne.
"""

import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia, szkice
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj  # noqa: F401
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

GLOWA = '<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>{}</title><style>{}</style></head><body>'

# Formularz z gotowych elementów: pola i przycisk mają własne wnętrze, a <form> stoi na zewnątrz.
WNIOSEK = (
    GLOWA.format("Wniosek", "")
    + """<h1>Wniosek urlopowy</h1><form method="post" action="/przyjete">
<f-pole label="Powód" name="powod"></f-pole><f-pole label="Hasło" name="haslo" type="password"></f-pole>
<f-przycisk type="button" id="pomoc">Pokaż zasady</f-przycisk> <f-przycisk type="submit">Dalej</f-przycisk></form>
<f-okno id="o"><p>Urlop zgłasza się 3 dni wcześniej.</p></f-okno><script>
class Pole extends HTMLElement { static formAssociated = true;
  constructor() { super(); this.w = this.attachInternals(); const s = this.attachShadow({ mode: 'open' });
    s.innerHTML = `<label for="i">${this.getAttribute('label')}</label>
      <input id="i" type="${this.getAttribute('type') || 'text'}"><style>label{color:navy}</style>`;
    s.querySelector('input').oninput = (e) => this.w.setFormValue(e.target.value); } }
class Przycisk extends HTMLElement { constructor() { super();
  this.attachShadow({ mode: 'open' }).innerHTML = '<button><slot></slot></button>';
  this.shadowRoot.querySelector('button').onclick = () => {
    if (this.getAttribute('type') === 'submit') this.closest('form').requestSubmit(); }; } }
class Okno extends HTMLElement { constructor() { super(); this.attachShadow({ mode: 'open' }).innerHTML =
  `<div role="dialog" aria-modal="true" hidden style="position:fixed;inset:40px;background:#fff"><slot></slot>
   <f-przycisk type="button">Rozumiem</f-przycisk></div>`; }
  otworz(tak) { this.shadowRoot.querySelector('div').hidden = !tak; } }
customElements.define('f-pole', Pole); customElements.define('f-przycisk', Przycisk); customElements.define('f-okno', Okno);
pomoc.onclick = () => o.otworz(true);
o.shadowRoot.querySelector('f-przycisk').onclick = () => { o.otworz(false); document.title = 'Zasady znane'; };
</script></body></html>"""
)

# Stary system firmowy: menu na stronie, właściwa praca w ramce, a w ramce jeszcze edytor w ramce.
KADRY = (
    GLOWA.format("Kadry", "iframe{border:7px solid gray;padding:5px;width:700px;height:420px;margin:30px}")
    + '<nav><a href="#a">Pracownicy</a></nav><iframe src="/kadry-praca" title="Praca"></iframe></body></html>'
)
KADRY_PRACA = (
    GLOWA.format("w", "iframe{width:400px;height:80px}#t{position:fixed;inset:0;background:#fff}")
    + """<h2>Nowe ogłoszenie</h2><form method="post" action="/przyjete"><label>Stanowisko <input name="s"></label>
<iframe id="ed" src="/kadry-edytor"></iframe><button>OK</button></form>
<button onclick="t.hidden = false">Podgląd</button><div style="height:1500px"></div><p>Stopka działu kadr</p>
<div id="t" role="dialog" aria-modal="true" hidden>Tak zobaczą to kandydaci
<button onclick="t.hidden = true; parent.document.title = 'Obejrzane'">Zamknij podgląd</button></div></body></html>"""
)
KADRY_EDYTOR = GLOWA.format("e", "") + '<div contenteditable="true" aria-label="Opis pracy"><br></div></body></html>'

# Lista z kafelków i wierszy z samą obsługą kliknięcia, ładne pole zaznaczenia i „Wybierz plik” z ukrytym polem.
SKRZYNKA = (
    GLOWA.format(
        "Zgłoszenia",
        ".w,.k,label{cursor:pointer}.w{display:flex;gap:20px;padding:8px}label input{position:absolute;opacity:0;width:0;height:0}",
    )
    + """<h1>Zgłoszenia</h1><div id="l"></div><div class="k" id="nowe"><span>Nowe</span> <b>zgłoszenie</b></div>
<label><input type="checkbox" id="z"><span>Tylko pilne</span></label>
<label><input type="file" id="p"><span>Wybierz plik</span></label><p id="s"></p><script>
[['Anna Kowal', 'Nie działa drukarka'], ['Piotr Lis', 'Prośba o dostęp']].forEach(([kto, co]) => {
  const w = document.createElement('div'); w.className = 'w';
  w.innerHTML = `<span>${kto}</span><span>${co}</span><button>Przypisz</button>`;
  w.addEventListener('click', () => { document.title = 'Otwarte: ' + co; });
  w.querySelector('button').addEventListener('click', (e) => { e.stopPropagation(); document.title = 'Przypisane: ' + kto; });
  l.append(w); });
nowe.addEventListener('click', () => { document.title = 'Nowe zgłoszenie'; });
z.onchange = () => { s.textContent = z.checked ? 'Filtr: pilne' : 'Filtr: wszystkie'; };
p.onchange = () => { s.textContent = 'Wybrano: ' + p.files[0].name; };
</script></body></html>"""
)


class Serwer(BaseHTTPRequestHandler):
    wyslane: list[bytes] = []

    def log_message(self, *_):
        pass

    def _oddaj(self, tresc: str) -> None:
        dane = tresc.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):  # noqa: N802
        strony = {
            "/wniosek": WNIOSEK,
            "/kadry": KADRY,
            "/kadry-praca": KADRY_PRACA,
            "/kadry-edytor": KADRY_EDYTOR,
            "/skrzynka": SKRZYNKA,
        }
        if self.path == "/rezerwacja":  # kalendarz innej firmy (inny host), wbudowany w stronę
            obcy = f"http://localhost:{self.server.server_address[1]}/kalendarz"
            ramka = f'<iframe src="{obcy}" title="Wybór terminu" style="width:600px;height:300px"></iframe>'
            piksel = f'<iframe src="{obcy}?licznik" style="width:3px;height:3px"></iframe>'
            return self._oddaj(GLOWA.format("Rezerwacja", "") + f"<h1>Umów wizytę</h1>{ramka}{piksel}</body></html>")
        self._oddaj(strony.get(self.path, GLOWA.format("Kalendarz", "") + "<button>Wtorek 10:00</button>"))

    def do_POST(self):  # noqa: N802
        Serwer.wyslane.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        self._oddaj(GLOWA.format("Przyjęte", "") + "<p>Przyjęto.</p>")


@pytest.fixture
def adres():
    Serwer.wyslane = []
    s = ThreadingHTTPServer(("127.0.0.1", 0), Serwer)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


@pytest.fixture
def p(okno, tmp_path):  # noqa: ARG001 - okno przeglądarki na czas testu
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    (wejscie / "zdjecie.png").write_bytes(b"x" * 100)
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, wejscie=wejscie)


def rob(p, nazwa, **a) -> str:
    tekst, blad = wywolaj(p, nazwa, **a)
    assert not blad, tekst
    return tekst


def test_formularz_z_gotowych_elementow(p, adres):
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/wniosek")
    assert "Wniosek urlopowy" in t and "color:navy" not in t and "3 dni wcześniej" not in t, t
    # Okienko i jego przycisk też mają własne wnętrze; dopóki stoi, zasłania formularz.
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Pokaż zasady"))
    assert "3 dni wcześniej" in t, t
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Rozumiem"))
    assert "Strona: Zasady znane" in t, t
    rob(p, "przegladarka_wpisz", nr=nr(t, "Powód"), tekst="Wyjazd rodzinny")
    t = rob(p, "przegladarka_odczyt")
    assert "Wyjazd rodzinny" in t, t
    # Enter w polu wysłałby formularz tak samo jak przycisk.
    tekst, blad = wywolaj(p, "przegladarka_klawisz", klawisz="enter")
    assert blad and not Serwer.wyslane, tekst
    # Nazwa „Dalej” nic nie mówi, ale przycisk wysyła formularz, w którym stoi.
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(t, "Dalej"))
    assert blad and "przegladarka_zatwierdz_klik" in tekst and not Serwer.wyslane, tekst
    rob(p, "przegladarka_zatwierdz_klik", nr=nr(t, "Dalej"), co="wyślę wniosek")
    sz = szkice.szkic(p.szkice[-1])
    assert "Powód: Wyjazd rodzinny" in sz.podglad and "Hasło" in sz.podglad, sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and len(Serwer.wyslane) == 1 and b"powod=Wyjazd" in Serwer.wyslane[0], (r.tekst, Serwer.wyslane)


def test_haslo_we_wnetrzu_elementu_jest_zamaskowane(p, adres):
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/wniosek")
    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(t, "Hasło"), tekst="Tajne-123")
    assert blad or "Tajne-123" not in tekst, tekst
    assert "Tajne-123" not in rob(p, "przegladarka_odczyt")


def test_praca_w_ramce(p, adres):
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/kadry")
    assert "Nowe ogłoszenie" in t and "Pracownicy" in t and "Osadzone z innej strony" not in t, t
    # Okienko w ramce zasłania ramkę, ale nie menu obok.
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Podgląd"))
    assert "Tak zobaczą to kandydaci" in t, t
    rob(p, "przegladarka_kliknij", nr=nr(t, "Pracownicy"))
    t = rob(p, "przegladarka_odczyt")
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Zamknij podgląd"))
    assert "Strona: Obejrzane" in t, t
    rob(p, "przegladarka_wpisz", nr=nr(t, "Stanowisko"), tekst="Księgowa")
    rob(p, "przegladarka_wpisz", nr=nr(t, "Opis pracy"), tekst="Praca w Łodzi")
    t = rob(p, "przegladarka_odczyt")
    assert "Księgowa" in t and "Praca w Łodzi" in t, t
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(t, "OK"))
    assert blad and "przegladarka_zatwierdz_klik" in tekst and not Serwer.wyslane, tekst
    rob(p, "przegladarka_zatwierdz_klik", nr=nr(t, "OK"), co="dodam ogłoszenie")
    sz = szkice.szkic(p.szkice[-1])
    assert "Stanowisko: Księgowa" in sz.podglad and "Opis pracy: Praca w Łodzi" in sz.podglad, sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and len(Serwer.wyslane) == 1, r.tekst


def test_przewijanie_w_ramce(p, adres):
    rob(p, "przegladarka_otworz", adres=f"{adres}/kadry")
    t = rob(p, "przegladarka_przewin", tekst="Stopka działu kadr")
    assert "Znaleziono" in t and "Nowe ogłoszenie" not in t, t


def test_kafelki_wiersze_i_ladne_pola(p, adres):
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/skrzynka")
    klikalne = re.findall(r"^\[\d+\] .*do kliknięcia.*$", t, re.M)
    assert len(klikalne) == 3 and "Przypisz" not in " ".join(klikalne), t
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Piotr Lis Prośba o dostęp"))
    assert "Strona: Otwarte: Prośba o dostęp" in t, t
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Przypisz"))
    assert "Strona: Przypisane: Anna Kowal" in t, t
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Nowe zgłoszenie"))
    assert "Strona: Nowe zgłoszenie" in t, t
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Tylko pilne"))
    assert "Filtr: pilne" in t and re.search(r"pole zaznaczenia „Tylko pilne”.*zaznaczone", t), t
    t = rob(p, "przegladarka_dolacz_plik", plik="zdjecie.png", nr=nr(t, "Wybierz plik"))
    assert "Wybrano: zdjecie.png" in t, t


def test_kafelek_ktory_placi_czeka_na_zgode_a_wiersz_nie(p, adres, monkeypatch):
    """Przycisk zrobiony z <div> podlega tym samym zgodom. Wiersz listy, w którym ktoś o coś prosi, tylko się otwiera."""
    klik = """<div style="cursor:pointer" onclick="document.title='{}'">{}</div>"""
    pakiet = klik.format(
        "Kupione", "<b>Pakiet Pro</b><p>Dla firm do 20 osób, faktury i arkusze</p><span>Kup teraz</span>"
    )
    tresc = (
        pakiet
        + klik.format("Zapłacone", "Zapłać 49 zł")
        + klik.format("Otwarte", "Ola Wrona: proszę, wyślij umowę i zapłać")
    )
    monkeypatch.setattr("tests.test_osadzone_na_zywo.WNIOSEK", GLOWA.format("Kasa", "") + tresc + "</body></html>")
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/wniosek")
    for nazwa in ("Zapłać 49 zł", "Pakiet Pro Dla firm do 20 osób, faktury i arkusze Kup teraz"):
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(t, nazwa))
        assert blad and "przegladarka_zatwierdz_klik" in tekst, tekst
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Ola Wrona: proszę, wyślij umowę i zapłać"))
    assert "Strona: Otwarte" in t, t


def test_czesc_z_innego_serwisu_ma_podany_adres(p, adres):
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/rezerwacja")
    obcy = adres.replace("127.0.0.1", "localhost") + "/kalendarz"
    assert f"- „Wybór terminu”: {obcy}" in t and "licznik" not in t and "Wtorek" not in t, t
    assert nr(rob(p, "przegladarka_otworz", adres=obcy), "Wtorek 10:00")
