"""Strona, która coś tworzy: Kamil bierze wynik ze strony (obraz, nagranie, rysunek), łapie plik pobrany kliknięciem
i podaje go dalej po nazwie, także na inną stronę. Strony zastępcze, bez prawdziwych usług."""

from __future__ import annotations

import base64
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia, pliki
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import media_strony as ms
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.cdp import BladCDP

from .test_przegladarka import ANIA, GDZIE, WATEK, baza  # noqa: F401  (fikstura autouse)
from .test_przegladarka_na_zywo import _czekaj_na, nr, okno, wywolaj  # noqa: F401  (fikstura okna)
from .test_przegladarka_pliki import POCZTA, AtrapaPoczty
from .test_przegladarka_pobierz import AtrapaPliku

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40
DATA = "data:image/png;base64," + base64.b64encode(PNG).decode()


class AtrapaMediow(AtrapaPliku):
    media = [
        {"rodzaj": "obraz", "adres": "https://cdn.example.com/a/morze.png", "szer": 1024, "wys": 1024, "opis": "Morze"},
        {"rodzaj": "dzwiek", "adres": DATA.replace("image/png", "audio/wav"), "sekund": 4.2, "opis": ""},
        {"rodzaj": "rysunek", "adres": "", "szer": 800, "wys": 600, "ktory": 0},
    ]
    rysunek = DATA

    def js(self, karta, op, **a):
        if op == "media":
            return self.rysunek if "rysunek" in a else self.media
        return super().js(karta, op, **a)


@pytest.fixture
def praca(tmp_path, monkeypatch):
    monkeypatch.setattr(npz, "pobrane_kamila", lambda: tmp_path / "Pobrane" / "Kamil")
    ms._spisy.clear()
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)


def test_spis_a_potem_pobranie_po_numerze_mimo_nowych_rzeczy_na_stronie(praca, monkeypatch):
    b = AtrapaMediow(dane=PNG)
    monkeypatch.setattr(npz, "_okno", b)
    tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=0)
    assert not blad and "1. obraz 1024×1024, „Morze”" in tekst and "2. nagranie, 4.2 s" in tekst, tekst
    assert b.pobrane == []
    b.media = [{"rodzaj": "obraz", "adres": "https://cdn.example.com/reklama.png", "szer": 900, "wys": 300}, *b.media]
    tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=1)
    assert not blad and b.pobrane == ["https://cdn.example.com/a/morze.png"], tekst
    assert pliki.znajdz("morze.png", praca.katalogi()).read_bytes() == PNG


@pytest.mark.parametrize(("ktory", "koncowka"), [(2, ".wav"), (3, ".png")])
def test_nagranie_i_rysunek_bez_adresu_w_sieci(praca, monkeypatch, ktory, koncowka):
    b = AtrapaMediow()
    monkeypatch.setattr(npz, "_okno", b)
    tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=ktory)
    assert not blad and b.pobrane == [], tekst
    (nazwa,) = pliki.lista([praca.katalog_wynikow()])
    assert nazwa.endswith(koncowka) and f"„{nazwa}”" in tekst and len(tekst) < 600


@pytest.mark.parametrize(
    ("typ", "k"),
    [
        ("audio/wav", ".wav"),
        ("Audio/MPEG; codecs=mp3", ".mp3"),
        ("video/webm;codecs=vp9", ".webm"),
        ("", ""),
        (None, ""),
    ],
)
def test_koncowka_z_typu_podanego_przez_strone(typ, k):
    assert ms.koncowka(typ) == k


def test_rysunek_zamkniety_i_zly_numer_mowia_co_dalej(praca, monkeypatch):
    b = AtrapaMediow()
    b.rysunek = ""
    monkeypatch.setattr(npz, "_okno", b)
    tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=3)
    assert blad and "przegladarka_kliknij" in tekst
    tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=9)
    assert blad and "1. obraz" in tekst
    b.media = []
    tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=0)
    assert not blad and "przycisk pobierania" in tekst


def test_uszkodzony_i_za_duzy_plik_w_adresie(tmp_path):
    with pytest.raises(BladPamieci, match="uszkodzony"):
        ms.z_adresu_data("data:image/png;base64,@@@", tmp_path / "a", 100)
    with pytest.raises(BladPamieci, match="większy"):
        ms.z_adresu_data(DATA, tmp_path / "a", 10)
    assert not (tmp_path / "a").exists()
    assert ms.z_adresu_data("data:text/csv,a%3B1", tmp_path / "b", 100) == {"content-type": "text/csv"}
    assert (tmp_path / "b").read_bytes() == b"a;1"


def test_plik_pobrany_kliknieciem_jest_plikiem_zlecenia(praca, tmp_path):
    pobrany = tmp_path / "Pobrane" / "Kamil" / "lektor.mp3"
    pobrany.parent.mkdir(parents=True)
    pobrany.write_bytes(b"ID3 glos")
    (praca.katalog_wynikow() / "lektor.mp3").write_bytes(b"starszy")

    class Okno(npz.OknoAplikacji):
        def __init__(self):
            pass

        def komunikaty(self, karta):  # noqa: ARG002
            return []

        def uwagi(self, karta):  # noqa: ARG002
            n = {"nazwa": "lektor.mp3", "strona": "glos.example.com", "stan": "zapisano", "rozmiar": "1 KB"}
            return {"pobrania": [n | {"plik": str(pobrany)}, n | {"plik": str(tmp_path / "nie-ma.mp3")}]}

    tekst = npz._uwagi(Okno(), "k1", praca)
    assert "wśród plików zlecenia jako „lektor (2).mp3”" in tekst and tekst.count("wśród plików zlecenia") == 1
    plik = pliki.znajdz("lektor (2).mp3", praca.katalogi())
    plik.write_bytes(b"poprawiony")
    assert pobrany.read_bytes() == b"ID3 glos"  # praca na kopii: plik w Pobranych zostaje, jaki był
    (tmp_path / "dowiazanie.mp3").symlink_to(pobrany)
    assert ms.do_zlecenia(praca, tmp_path / "dowiazanie.mp3") == "" == ms.do_zlecenia(praca, None)


def test_kilka_plikow_naraz_na_stronie(praca, monkeypatch):
    for n in ("a.png", "b.png"):
        (praca.katalog_wynikow() / n).write_bytes(PNG)
    b = AtrapaPoczty(POCZTA)
    monkeypatch.setattr(npz, "_okno", b)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", pliki=["a.png", "b.png", "a.png"], nr=4)
    assert not blad and "Dołączono pliki „a.png”" in tekst and len(b.wstawione[0][1]) == 2
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", pliki=["a.png", "nie-ma.png"], nr=4)
    assert blad and "nie-ma.png" in tekst and len(b.wstawione) == 1
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", nr=4)
    assert blad and "podaj plik" in tekst

    def jeden(*_a):
        raise BladCDP("Non-multiple file input can only accept single file")

    b.ustaw_pliki = jeden
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", pliki=["a.png", "b.png"], nr=4)
    assert blad and "po kolei" in tekst


GENERATOR = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Pracownia</title></head><body>
<h1>Pracownia obrazów i głosu</h1><button id="g">Utwórz</button><p id="s">Gotowe do pracy</p><div id="w"></div>
<label>Dodaj pliki <input type="file" id="p" multiple></label><p id="l"></p>
<script>
const wav = () => { const b = new Uint8Array(16044), d = new DataView(b.buffer), t = (o, s) => [...s].forEach((c, i) =>
  b[o + i] = c.charCodeAt(0)); t(0, "RIFF"); d.setUint32(4, 16036, true); t(8, "WAVEfmt "); d.setUint32(16, 16, true);
  d.setUint16(20, 1, true); d.setUint16(22, 1, true); d.setUint32(24, 8000, true); d.setUint32(28, 16000, true);
  d.setUint16(32, 2, true); d.setUint16(34, 16, true); t(36, "data"); d.setUint32(40, 16000, true);
  return new Blob([b], { type: "audio/wav" }); };
g.onclick = () => { s.textContent = "Tworzę…"; setTimeout(() => {
  const c = document.createElement("canvas"); c.width = 640; c.height = 480;
  const x = c.getContext("2d"); x.fillStyle = "teal"; x.fillRect(0, 0, 640, 480);
  c.toBlob((b) => { const i = new Image(); i.alt = "Zatoka"; i.src = URL.createObjectURL(b); w.append(i, c);
    const a = document.createElement("audio"); a.controls = true; a.src = URL.createObjectURL(wav()); w.append(a);
    const k = document.createElement("button"); k.textContent = "Pobierz nagranie"; w.append(k);
    k.onclick = () => { const h = document.createElement("a"); h.href = URL.createObjectURL(wav());
      h.download = "nagranie.wav"; h.click(); };
    i.onload = () => { s.textContent = "Wynik jest na stronie"; }; }); }, 1500); };
p.onchange = () => { l.textContent = "Wgrane: " + [...p.files].map((f) => f.name + " " + f.size).join(", "); };
</script></body></html>"""


class Pracownia(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        dane = GENERATOR.encode()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)

    def log_message(self, *_a):
        pass


def _az(p, tekst: str, s: float = 20) -> str:
    koniec = time.monotonic() + s
    while True:
        odczyt, blad = wywolaj(p, "przegladarka_odczyt")
        assert not blad, odczyt
        if tekst in odczyt:
            return odczyt
        assert time.monotonic() < koniec, odczyt
        time.sleep(0.5)


def test_od_utworzenia_na_stronie_do_wgrania_na_innej_na_zywo(okno, praca):  # noqa: F811
    s = ThreadingHTTPServer(("127.0.0.1", 0), Pracownia)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        adres = f"http://127.0.0.1:{s.server_address[1]}/"
        odczyt, blad = wywolaj(praca, "przegladarka_otworz", adres=adres)
        assert not blad, odczyt
        tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=nr(odczyt, "Utwórz"))
        assert not blad, tekst
        odczyt = _az(praca, "Wynik jest na stronie")

        koniec = time.monotonic() + 20  # długość nagrania strona podaje dopiero po wczytaniu jego nagłówka
        while True:
            tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=0)
            if blad or "3. nagranie, 1 s" in tekst or time.monotonic() > koniec:
                break
            time.sleep(0.3)
        assert not blad and "1. obraz 640×480, „Zatoka”" in tekst and "2. rysunek 640×480" in tekst, tekst
        assert "3. nagranie, 1 s" in tekst, tekst
        for i in (1, 2, 3):
            tekst, blad = wywolaj(praca, "przegladarka_pobierz", media=i)
            assert not blad, tekst
        nazwy = pliki.lista([praca.katalog_wynikow()])
        assert sorted(n.rsplit(".", 1)[-1] for n in nazwy) == ["png", "png", "wav"], nazwy

        if isinstance(okno, npz.OknoAplikacji):  # osobne okno Chrome nie zapisuje plików po kliknięciu
            tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=nr(odczyt, "Pobierz nagranie"))
            assert not blad, tekst
            tekst = _czekaj_na(praca, "wśród plików zlecenia jako „nagranie.wav”", tekst)
            assert "wśród plików zlecenia jako „nagranie.wav”" in tekst, tekst
            assert pliki.znajdz("nagranie.wav", praca.katalogi()).stat().st_size == 16044

        obrazy = [n for n in nazwy if n.endswith("png")]
        tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", pliki=obrazy)
        assert not blad, tekst
        odczyt = _az(praca, "Wgrane: ")
        assert all(n in odczyt for n in obrazy), odczyt
    finally:
        s.shutdown()
