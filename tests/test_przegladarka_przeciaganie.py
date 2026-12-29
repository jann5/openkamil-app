"""przegladarka_przeciagnij: tablice, kolejność, suwaki, przesunięcie i upuszczenie pliku na prawdziwych stronach lokalnych.

Strony robią to na dwa sposoby, jakie spotyka się w sieci: przeciąganie z przeglądarki (dragstart, drop) i własne
śledzenie myszy. W Chrome, w oknie aplikacji i w Chromium na serwerze."""

import json
import re
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from openkamil import narzedzia, szkice
from openkamil.przegladarka import przeciaganie
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

__all__ = ["pytestmark"]
GLOWA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>{0}</title><style>
body{{font:16px sans-serif;margin:20px}} .kol{{width:220px;min-height:260px;padding:10px;background:#eee}} #t{{display:flex;gap:20px}}
.karta,.wiersz{{background:#fff;border:1px solid #999;margin:8px 0;padding:12px;user-select:none}}
#tor{{position:relative;width:420px;height:48px;background:#ddd;border-radius:24px;text-align:center;line-height:48px}}
#galka{{position:absolute;left:2px;top:2px;width:44px;height:44px;border-radius:22px;background:#17a}}
.szyna{{position:relative;width:400px;height:8px;background:#ccc;margin:30px 20px}}
.szyna>div{{position:absolute;top:-8px;width:24px;height:24px;margin-left:-12px;background:#17a;border-radius:12px}}
#klocek{{position:absolute;left:60px;top:200px;width:120px;height:60px;background:#fc6;cursor:grab}}
#strefa{{border:3px dashed #88a;padding:50px;width:400px}}</style></head><body><h1>{0}</h1>"""
# Tablica na przeciąganiu z przeglądarki: dane w dataTransfer, kolumna „Archiwum” niczego nie przyjmuje.
TABLICA = (
    GLOWA.format("Tablica zleceń")
    + """<div id="t"></div><p id="log"></p><script>
const dane = {'Do zrobienia': ['Rower Ani', 'Zapłać fakturę za prąd', 'Koło Marka'], 'W toku': ['Hamulec Oli', 'Łańcuch Piotra'],
  'Gotowe': [], 'Archiwum': []};
const rysuj = () => { t.innerHTML = ''; for (const [k, l] of Object.entries(dane)) {
  const d = document.createElement('section'); d.className = 'kol'; d.innerHTML = '<h2>' + k + '</h2><div class="lista"></div>';
  for (const n of l) { const c = document.createElement('div'); c.className = 'karta'; c.draggable = true; c.textContent = n;
    c.ondragstart = (e) => { e.dataTransfer.setData('text/plain', n); e.dataTransfer.effectAllowed = 'move'; };
    d.lastChild.append(c); }
  if (k !== 'Archiwum') { d.ondragover = (e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; };
    d.ondrop = (e) => { e.preventDefault(); const n = e.dataTransfer.getData('text/plain'), na = e.target.closest('.karta');
      for (const x of Object.values(dane)) if (x.includes(n)) x.splice(x.indexOf(n), 1);
      const i = na ? l.indexOf(na.textContent) : l.length; l.splice(i < 0 ? l.length : i, 0, n); rysuj();
      log.textContent = 'zapisano: ' + n + ' w ' + k; }; }
  d.draggable = k === 'Gotowe';  // kolumny też bywają do przestawiania
  t.append(d); } };
rysuj(); addEventListener('mouseup', () => { log.textContent += ' mysz'; });
</script></body></html>"""
)
# Lista, która układa się w trakcie przeciągania (jak popularne biblioteki): wstawia rzecz przy celu od strony, z której jedzie.
KOLEJNOSC = (
    GLOWA.format("Kolejność w menu")
    + """<div id="t" style="display:block;width:300px"></div><script>
for (const n of ['Zupa', 'Pierogi', 'Schabowy', 'Sernik', 'Kompot']) { const w = document.createElement('div');
  w.className = 'wiersz'; w.draggable = true; w.textContent = n; t.append(w); }
let r = null; t.ondragstart = (e) => { r = e.target; e.dataTransfer.setData('text', ''); };
t.ondragover = (e) => { e.preventDefault(); const c = e.target.closest('.wiersz'); if (!c || c === r || !r) return;
  if (r.compareDocumentPosition(c) & 4) c.after(r); else c.before(r); };
t.ondragend = () => { r = null; };
</script></body></html>"""
)
# To samo na zdarzeniach wskaźnika: strona sama śledzi mysz, uchwyt jest osobny, a przy uchwycie stoi przycisk.
MYSZ = (
    GLOWA.format("Plan dnia")
    + """<ul id="t" style="display:block;width:340px;padding:0;list-style:none"></ul><script>
for (const n of ['Pobudka', 'Kawa', 'Dostawa', 'Zamknięcie']) { const w = document.createElement('li'); w.className = 'wiersz';
  w.innerHTML = '<span class="drag-handle" style="cursor:grab">⠿</span> <b></b> <button>Edytuj</button>';
  w.querySelector('b').textContent = n; t.append(w); }
t.addEventListener('pointerdown', (e) => { if (!e.target.closest('.drag-handle')) return; const w = e.target.closest('li');
  const y0 = e.clientY; let rusza = false;
  const m = (z) => { if (!rusza && Math.abs(z.clientY - y0) < 6) return; rusza = true;
    w.style.pointerEvents = 'none'; const c = document.elementFromPoint(z.clientX, z.clientY); w.style.pointerEvents = '';
    const na = c && c.closest('li'); if (!na || na === w) return; const s = na.getBoundingClientRect();
    if (z.clientY < s.top + s.height / 2) na.before(w); else na.after(w); };
  const k = () => { removeEventListener('pointermove', m); removeEventListener('pointerup', k); };
  addEventListener('pointermove', m); addEventListener('pointerup', k); });
</script></body></html>"""
)
SUWAKI = (
    GLOWA.format("Filtr noclegów")
    + """<p>Cena od <b id="p0"></b> do <b id="p1"></b></p><div class="szyna" id="s">
<div role="slider" tabindex="0" aria-label="Cena od" aria-valuemin="0" aria-valuemax="1000"></div>
<div role="slider" tabindex="0" aria-label="Cena do" aria-valuemin="0" aria-valuemax="1000"></div></div>
<label>Osób <input type="range" id="osob" min="1" max="12" value="2"></label>
<div id="klocek">Klocek</div><script>
const w = [100, 900], g = [...s.children]; const rys = () => g.forEach((x, i) => { x.style.left = w[i] / 10 + '%';
  x.setAttribute('aria-valuenow', w[i]); x.setAttribute('aria-valuetext', w[i] + ' zł'); document.getElementById('p' + i).textContent = w[i] + ' zł'; });
rys(); const ust = (i, v) => { v = Math.round(v / 10) * 10; w[i] = i ? Math.max(w[0], Math.min(1000, v)) : Math.max(0, Math.min(w[1], v)); rys(); };
g.forEach((x, i) => { x.onpointerdown = (e) => { x.setPointerCapture(e.pointerId); x.onpointermove = (z) => {
    const r = s.getBoundingClientRect(); ust(i, (z.clientX - r.left) / r.width * 1000); }; };
  x.onpointerup = () => { x.onpointermove = null; };
  x.onkeydown = (e) => { if (e.key === 'ArrowRight') ust(i, w[i] + 10); if (e.key === 'ArrowLeft') ust(i, w[i] - 10); }; });
const kl = document.getElementById('klocek'); kl.onmousedown = (e) => { const dx = e.clientX - kl.offsetLeft, dy = e.clientY - kl.offsetTop;
  const m = (z) => { kl.style.left = z.clientX - dx + 'px'; kl.style.top = z.clientY - dy + 'px'; };
  addEventListener('mousemove', m); addEventListener('mouseup', () => removeEventListener('mousemove', m), { once: true }); };
</script></body></html>"""
)
ZAPLATA = (
    GLOWA.format("Kasa")
    + """<p>Razem 249,00 zł</p><div id="tor"><span>Przesuń, aby zapłacić</span><div id="galka"></div></div><p id="log"></p>
<div style="display:flex;gap:30px"><div class="karta" draggable="true" id="k">Szkic oferty</div><div class="karta" id="kosz">Usuń na stałe</div></div>
<script>const G = document.getElementById('galka'), T = document.getElementById('tor'); let n = 0;
G.onmousedown = (e) => { const x0 = e.clientX; let p = 0; const m = (z) => { p = Math.max(0, Math.min(374, z.clientX - x0)); G.style.left = 2 + p + 'px'; };
  addEventListener('mousemove', m); addEventListener('mouseup', () => { removeEventListener('mousemove', m);
    if (p > 360) log.textContent = 'zapłacono razy ' + (++n); else G.style.left = '2px'; }, { once: true }); };
kosz.ondragover = (e) => e.preventDefault(); kosz.ondrop = () => { k.remove(); log.textContent = 'usunięto szkic'; };
</script></body></html>"""
)
PLIK = (
    GLOWA.format("Dokumenty")
    + """<div id="strefa">Przeciągnij pliki tutaj</div><ul id="l"></ul><p id="obok">Pomoc: zadzwoń</p><script>
strefa.ondragover = (e) => { if ([...e.dataTransfer.types].includes('Files')) e.preventDefault(); };
strefa.ondrop = async (e) => { e.preventDefault(); for (const f of e.dataTransfer.files) { const w = document.createElement('li');
  w.textContent = f.name + ': ' + (await f.text()); l.append(w); } };
</script></body></html>"""
)
FORMULARZ = PLIK.replace(  # upuszczony plik idzie dopiero z formularzem, po zgodzie człowieka
    '<p id="obok">',
    '<form method="post" enctype="multipart/form-data"><input type="file" name="p" id="p" hidden>'
    '<button>Wyślij dokument</button></form><p id="obok">',
).replace("e.preventDefault(); for", "e.preventDefault(); p.files = e.dataTransfer.files; for")
STRONY = {
    "tablica": TABLICA,
    "kolejnosc": KOLEJNOSC,
    "mysz": MYSZ,
    "suwaki": SUWAKI,
    "kasa": ZAPLATA,
    "plik": PLIK,
    "formularz": FORMULARZ,
    "tablica-500": TABLICA.replace("log.textContent = 'zapisano", "fetch('/zepsute'); log.textContent = 'zapisano"),
    "kasa-500": ZAPLATA.replace("log.textContent = 'zapłacono", "fetch('/zepsute'), log.textContent = 'zapłacono"),
}


class Strona(BaseHTTPRequestHandler):
    dostane: ClassVar[list[bytes]] = []

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(500 if self.path == "/zepsute" else 200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(STRONY.get(self.path.strip("/"), "").encode())

    def do_POST(self):
        self.dostane.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Przyjete")


@pytest.fixture
def adres():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Strona)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/"
    s.shutdown()


def _otworz(okno, adres, ktora, **k):  # noqa: ARG001
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, **k)
    tekst, blad = wywolaj(p, "przegladarka_otworz", adres=adres + ktora)
    assert not blad, tekst
    return p, tekst


def _ciag(p, **a):
    return wywolaj(p, "przegladarka_przeciagnij", **a)


def _js(okno, kod):
    b = okno
    with b._strona(b.karta()) as c:
        return c.wyslij("Runtime.evaluate", {"expression": kod, "returnByValue": True})["result"].get("value")


def _kolumny(okno):
    return json.loads(
        _js(
            okno,
            "JSON.stringify(Object.fromEntries([...document.querySelectorAll('.kol')].map((k) => "
            "[k.querySelector('h2').textContent, [...k.querySelectorAll('.karta')].map((x) => x.textContent)])))",
        )
    )


def _wiersze(okno):
    return _js(
        okno, "[...document.querySelectorAll('.wiersz')].map((x) => (x.querySelector('b') || x).textContent).join(' ')"
    )


def test_tablica_na_zywo(okno, adres):
    p, odczyt = _otworz(okno, adres, "tablica")
    assert "da się przeciągnąć" in odczyt
    tekst, blad = _ciag(p, co=str(nr(odczyt, "Rower Ani")), na="W toku")
    assert not blad, tekst
    assert _kolumny(okno)["W toku"][-1:] == ["Rower Ani"] or "Rower Ani" in _kolumny(okno)["W toku"]
    assert "pod „W toku”" in tekst and "z 3" in tekst
    assert "mysz" not in _js(okno, "document.getElementById('log').textContent")  # strona widzi samo upuszczenie
    # pusta kolumna, a treść karty nie jest celem: „Zapłać fakturę” to dalej zwykłe przestawienie
    tekst, blad = _ciag(p, co="Zapłać fakturę za prąd", na="Gotowe")
    assert not blad, tekst
    assert _kolumny(okno)["Gotowe"] == ["Zapłać fakturę za prąd"]
    tekst, blad = _ciag(p, co="Koło Marka", na="Hamulec Oli", gdzie="przed")
    assert not blad, tekst
    assert _kolumny(okno)["W toku"][:2] == ["Koło Marka", "Hamulec Oli"]
    przed = _kolumny(okno)
    tekst, blad = _ciag(p, co="Łańcuch Piotra", na="Archiwum")
    assert blad and "nie przyjmuje" in tekst and "Przenieś" in tekst
    assert _kolumny(okno) == przed


def test_kolejnosc_na_zywo(okno, adres):
    p, _ = _otworz(okno, adres, "kolejnosc")
    for co, na, gdzie, jest in (
        ("Zupa", "Sernik", "za", "Pierogi Schabowy Sernik Zupa Kompot"),
        ("Kompot", "Pierogi", "przed", "Kompot Pierogi Schabowy Sernik Zupa"),
        ("Kompot", "Sernik", "przed", "Pierogi Schabowy Kompot Sernik Zupa"),
        ("Zupa", "Pierogi", "za", "Pierogi Zupa Schabowy Kompot Sernik"),
    ):
        tekst, blad = _ciag(p, co=co, na=na, gdzie=gdzie)
        assert not blad, tekst
        assert _wiersze(okno) == jest
        assert "Uwaga" not in tekst and "z 5" in tekst
    tekst, blad = _ciag(p, co="Zupa", na="Pierogi", gdzie="za")
    assert not blad and "już stoi" in tekst and _wiersze(okno) == "Pierogi Zupa Schabowy Kompot Sernik"


def test_lista_sledzaca_mysz_na_zywo(okno, adres):
    p, _ = _otworz(okno, adres, "mysz")
    for co, na, gdzie, jest in (
        ("Pobudka", "Dostawa", "za", "Kawa Dostawa Pobudka Zamknięcie"),
        ("Zamknięcie", "Kawa", "przed", "Zamknięcie Kawa Dostawa Pobudka"),
        ("Zamknięcie", "Pobudka", "przed", "Kawa Dostawa Zamknięcie Pobudka"),
    ):
        tekst, blad = _ciag(p, co=co, na=na, gdzie=gdzie)
        assert not blad, tekst
        assert _wiersze(okno) == jest
    tekst, blad = _ciag(p, co="Edytuj", na="Kawa")
    assert blad and "pasuje do kilku" in tekst
    tekst, blad = _ciag(p, co="Obiad", na="Kawa")
    assert blad and "nie widać" in tekst and "przegladarka_odczyt" in tekst


def test_suwaki_i_przesuniecie_na_zywo(okno, adres):
    p, odczyt = _otworz(okno, adres, "suwaki")
    od, do = nr(odczyt, "Cena od"), nr(odczyt, "Cena do")
    for ktory, ile, wynik in ((od, "250 zł", "250"), (do, "610", "610"), (od, "255", "2[56]0")):
        tekst, blad = _ciag(p, co=str(ktory), wartosc=ile)
        assert not blad, tekst
        assert re.search(rf"stoi teraz na {wynik}", tekst), tekst
        od, do = nr(tekst, "Cena od"), nr(tekst, "Cena do")
    assert "najbliższa" in tekst and _js(okno, "p1.textContent") == "610 zł"
    tekst, blad = _ciag(p, co=str(od), wartosc="5000")
    assert blad and "zakres od 0 do 1000" in tekst
    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=od, tekst="300")
    assert blad and "przegladarka_przeciagnij" in tekst
    tekst, blad = _ciag(p, co="Osób", wartosc="7")
    assert not blad, tekst
    assert _js(okno, "osob.value") == "7"
    tekst, blad = _ciag(p, co="Klocek", w_prawo=150, w_dol=40)
    assert not blad, tekst
    assert _js(okno, "klocek.offsetLeft + ' ' + klocek.offsetTop") == "210 240" and "150 px w prawo i 40 px" in tekst
    tekst, blad = _ciag(p, co="Klocek", w_prawo=3)
    assert blad and "przynajmniej" in tekst


def test_ruch_ktory_konczy_idzie_przez_zgode_na_zywo(okno, adres):
    p, _ = _otworz(okno, adres, "kasa")
    log = "document.getElementById('log').textContent"
    for a in ({"na": "koniec"}, {"w_prawo": 380}):
        tekst, blad = _ciag(p, co="Przesuń, aby zapłacić", **a)
        assert blad and "przegladarka_zatwierdz_klik" in tekst and "przeciagnij_na" in tekst and not _js(okno, log)
    numer = int(re.search(r"z nr (\d+)", tekst)[1])
    tekst, blad = wywolaj(
        p, "przegladarka_zatwierdz_klik", nr=numer, przeciagnij_na="koniec", co="zapłacę 249 zł za zamówienie"
    )
    assert not blad, tekst
    assert "przesunięcie do końca" in szkice.szkic(p.szkice[-1]).podglad
    assert not _js(okno, log)  # sama karta niczego nie rusza
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert (
        r.ok and "Przesunięto „Przesuń, aby zapłacić” do końca" in r.tekst and _js(okno, log) == "zapłacono razy 1"
    ), r.tekst

    p, _ = _otworz(okno, adres, "kasa")
    tekst, blad = _ciag(p, co="Szkic oferty", na="Usuń na stałe")
    assert blad and "przegladarka_zatwierdz_klik" in tekst and not _js(okno, log)
    numer = int(re.search(r"z nr (\d+)", tekst)[1])
    tekst, blad = wywolaj(
        p, "przegladarka_zatwierdz_klik", nr=numer, przeciagnij_na="Usuń na stałe", co="usunę szkic oferty"
    )
    assert not blad, tekst
    sz = szkice.szkic(p.szkice[-1])
    assert "przeciągnięcie na „Usuń na stałe”" in sz.podglad, sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and "na „Usuń na stałe”" in r.tekst and _js(okno, log) == "usunięto szkic", r.tekst


def test_upuszczenie_pliku_na_zywo(okno, adres, tmp_path):
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    (wejscie / "umowa.txt").write_text("treść umowy")
    p, _ = _otworz(okno, adres, "plik", wejscie=wejscie)
    tekst, blad = _ciag(p, plik="umowa.txt", na="Przeciągnij pliki tutaj")
    assert not blad, tekst
    assert "umowa.txt: treść umowy" in tekst
    tekst, blad = _ciag(p, plik="umowa.txt", na="Pomoc: zadzwoń")
    assert blad and "przegladarka_dolacz_plik" in tekst


def test_serwer_odmowil_po_ruchu_na_zywo(okno, adres):
    """Strona już przestawiła kartę u siebie, ale zapis się nie udał: Kamil ma to usłyszeć."""
    p, _ = _otworz(okno, adres, "tablica-500")
    tekst, blad = _ciag(p, co="Rower Ani", na="Gotowe")
    assert not blad and "Uwaga: serwer odpowiedział błędem 500. Nie zakładaj" in tekst, tekst
    p, tekst = _otworz(okno, adres, "kasa-500")
    tekst, blad = _ciag(p, co="Przesuń, aby zapłacić", na="koniec")
    numer = int(re.search(r"z nr (\d+)", tekst)[1])
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=numer, przeciagnij_na="koniec", co="zapłacę 249 zł")
    assert not blad, tekst
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert not r.ok and r.niepewne and "przeciągnąłem" in r.tekst and "nie wiem, czy to doszło" in r.tekst, r.tekst


def test_upuszczony_plik_czeka_na_zgode_na_zywo(okno, adres, tmp_path):
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    (wejscie / "umowa.txt").write_text("tresc umowy")
    p, _ = _otworz(okno, adres, "formularz", wejscie=wejscie)
    tekst, blad = _ciag(p, plik="umowa.txt", na="Przeciągnij pliki tutaj")
    assert not blad, tekst
    numer = nr(tekst, "Wyślij dokument")
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=numer, co="wyślę umowę")
    assert not blad, tekst
    shutil.rmtree(wejscie)  # koniec zlecenia, człowiek jeszcze nie kliknął
    Strona.dostane.clear()
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and len(Strona.dostane) == 1 and b"tresc umowy" in Strona.dostane[0], r.tekst


@pytest.mark.parametrize(
    ("rzecz", "cel", "pyta"),
    [
        ({"nazwa": "Zapłać fakturę"}, {"nazwa": "Gotowe", "rola": "generic"}, False),
        ({"nazwa": "A"}, {"nazwa": "Kosz", "rola": "generic"}, True),
        ({"nazwa": "A"}, {"nazwa": "", "klasy": "drop trash-zone", "rola": "generic"}, True),
        ({"nazwa": "A"}, {"nazwa": "Koszule", "klasy": "", "rola": "generic"}, False),
        ({"nazwa": "A"}, {"nazwa": "Wyślij", "rola": "button"}, True),
        ({"nazwa": "", "tor": "Slide to pay"}, None, True),
        ({"nazwa": "", "tor": "Przesuń, aby zamówić taxi"}, None, True),
        ({"nazwa": "Przesuń, aby porównać"}, None, False),
        ({"nazwa": "Kup za", "rola": "slider"}, None, False),
        ({"nazwa": "Klocek"}, None, False),
    ],
)
def test_co_konczy(rzecz, cel, pyta):
    assert bool(przeciaganie._konczy(rzecz, cel)) is pyta
