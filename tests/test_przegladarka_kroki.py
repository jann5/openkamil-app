"""przegladarka_kroki: cały formularz w jednym wywołaniu, z tymi samymi zasadami zgody co pojedyncze kliknięcie.

Prawdziwe strony lokalne w Chrome, w oknie aplikacji i w Chromium na serwerze."""

import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia
from openkamil.przegladarka import kroki
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.strona import do_wybieraka
from openkamil.sterowanie import Sterowanie
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

__all__ = ["pytestmark"]
STRONA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Zgłoszenie</title>
<style>.ladne input{position:absolute;opacity:0;width:0;height:0}</style></head><body><h1>Zgłoszenie</h1>
<form method="post" action="/wyslano"><div id="k1">
<label>Imię <input name="imie" required></label> <label>E-mail <input type="email" name="mail" required></label>
<label>Telefon <input name="tel" id="tel"></label> <label>Data przyjazdu <input type="date" name="data" required min="2026-01-01"></label>
<label>Godzina <input type="time" name="godz"></label> <label>Osób <input type="range" id="r" min="0" max="40" step="5" value="10"></label>
<label for="kraj">Kraj</label><select id="kraj"><option>wybierz</option><option>Polska</option><option>Czechy</option></select>
<label for="miasto">Miasto</label><select id="miasto" disabled><option>wybierz</option></select>
<fieldset><legend>Rozliczenie</legend><label><input type="radio" name="f" value="1"> Faktura</label>
<label><input type="radio" name="f" value="2"> Paragon</label></fieldset>
<label class="ladne"><input type="checkbox" id="kaw"> Kawa na miejscu</label>
<label>Uwagi <textarea name="uwagi"></textarea></label>
<button type="button" id="dalej" disabled>Dalej</button></div><div id="k2"></div></form>
<button type="button" id="pyt">Wyczyść</button> <a href="/druga">Druga strona</a>
<a href="/druga" target="_blank">Regulamin w nowej karcie</a>
<a href="/zepsuta">Archiwum zgłoszeń</a> <a href="/zepsuta" target="_blank">Archiwum obok</a>
<button type="button" onclick="fetch('/zepsuta')">Policz cenę</button> <button type="button" id="usz">Odśwież cennik</button>
<p id="licz"></p><script>
e_usz = () => { if (confirm('Odświeżyć cennik?')) location.href = '/zepsuta'; }; document.getElementById('usz').onclick = e_usz;
const e = (id) => document.getElementById(id);
e('tel').oninput = () => { e('tel').value = e('tel').value.replace(/\\D/g, '').replace(/(\\d{3})(?=\\d)/g, '$1 '); };
e('kraj').onchange = () => setTimeout(() => { e('miasto').disabled = false;
  e('miasto').innerHTML = '<option>wybierz</option><option>Gdynia</option><option>Kraków</option>'; }, 900);
e('miasto').onchange = () => { e('dalej').disabled = false; };
let klikow = 0;
e('kaw').onchange = () => { e('licz').textContent = 'zmian kawy: ' + (++klikow); };
e('dalej').onclick = () => setTimeout(() => { e('k1').hidden = true; e('k2').innerHTML =
  '<label>NIP <input name="nip" required></label> <label>Nazwa firmy <input name="firma"></label>' +
  '<label>Hasło do panelu <input type="password" name="h"></label> <button>Wyślij zgłoszenie</button>'; }, 500);
e('pyt').onclick = () => { if (confirm('Wyczyścić wszystko?')) e('licz').textContent = 'wyczyszczono'; };
</script></body></html>"""
DRUGA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Druga</title></head><body><h1>Druga</h1>
<h2>Osoba 1</h2><p><label>Imię <input></label></p><h2>Osoba 2</h2><p><label>Imię <input></label></p>
<label>Miasto <input></label></body></html>"""


class Strona(BaseHTTPRequestHandler):
    wyslane = 0

    def log_message(self, *_):
        pass

    def odpowiedz(self, tresc: str) -> None:
        self.send_response(500 if self.path == "/zepsuta" else 200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(tresc.encode())

    def do_GET(self):  # noqa: N802
        self.odpowiedz(DRUGA if self.path == "/druga" else STRONA)

    def do_POST(self):  # noqa: N802
        type(self).wyslane += 1
        self.odpowiedz("Wysłano")


@pytest.fixture
def formularz(okno):  # noqa: ARG001, F811
    s = ThreadingHTTPServer(("127.0.0.1", 0), Strona)
    s.daemon_threads = True
    Strona.wyslane = 0
    threading.Thread(target=s.serve_forever, daemon=True).start()
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"http://127.0.0.1:{s.server_address[1]}/")
    assert not blad, odczyt
    yield p, odczyt
    s.shutdown()


def rob(p, *k) -> str:
    tekst, blad = wywolaj(p, "przegladarka_kroki", kroki=list(k))
    assert not blad, tekst
    return tekst


def test_caly_formularz_i_wysylka_przez_zgode(formularz):
    """Pola każdego rodzaju, lista zależna od poprzedniej, przycisk, który włącza się po wypełnieniu, i drugi krok, którego
    na początku nie było. Wysyłka nie idzie: paczka staje i wskazuje przycisk do zatwierdzenia."""
    p, o = formularz
    start = time.monotonic()
    tekst = rob(
        p,
        {"nr": nr(o, "Imię"), "wpisz": "Zażółć"},
        {"nr": nr(o, "E-mail"), "wpisz": "a@example.com"},
        {"nr": nr(o, "Telefon"), "wpisz": "501234567"},
        {"nr": nr(o, "Data przyjazdu"), "wpisz": "5.01.2027"},
        {"nr": nr(o, "Godzina"), "wpisz": "9:30"},
        {"nr": nr(o, "Osób"), "wpisz": "25"},
        {"nr": nr(o, "Kraj"), "wpisz": "Polska"},
        {"nr": nr(o, "Miasto"), "wpisz": "Gdynia"},
        {"nr": nr(o, "Faktura"), "zaznacz": True},
        {"nr": nr(o, "Kawa na miejscu"), "zaznacz": True},
        {"nr": nr(o, "Uwagi"), "wpisz": "Dwie\nlinie"},
        {"nr": nr(o, "Dalej"), "kliknij": True},
        {"nazwa": "NIP", "wpisz": "5260001246"},
        {"nazwa": "wyślij", "kliknij": True},
        {"nazwa": "Nazwa firmy", "wpisz": "Za późno"},
    )
    assert "Zrobione: kroki 1–13 z 15" in tekst and "Krok 14" in tekst and "wysyła formularz" in tekst, tekst
    assert "Nie zrobione: krok 15" in tekst and "przegladarka_zatwierdz_klik" in tekst, tekst
    assert f"W odczycie niżej to [{nr(tekst, 'Wyślij zgłoszenie')}]" in tekst and "= „5260001246”" in tekst, tekst
    assert "Za późno" not in tekst and Strona.wyslane == 0 and time.monotonic() - start < 20
    b = npz.okno()
    with b._strona(p.odczyt_strony.karta) as c:
        w = c.wyslij(
            "Runtime.evaluate",
            {
                "expression": "[...document.forms[0].elements].filter(x => x.name && x.name != 'f').map(x => x.value).join('|')"
                "+ '#' + document.querySelector('[name=f]:checked').value + e('r').value + e('kaw').checked + klikow",
                "returnByValue": True,
            },
        )["result"]["value"]
    assert w.replace("\r", "") == (
        "Zażółć|a@example.com|501 234 567|2027-01-05|09:30|Dwie\nlinie|5260001246||#125true1"
    )


def test_pierwszy_blad_zatrzymuje_i_mowi_co_zrobione(formularz):
    p, o = formularz
    start = time.monotonic()
    tekst = rob(
        p,
        {"nr": nr(o, "Imię"), "wpisz": "Jan"},
        {"nr": nr(o, "Kraj"), "wpisz": "Atlantyda"},
        {"nr": nr(o, "Uwagi"), "wpisz": "nie wpisuj"},
    )
    assert "Zrobione: krok 1 z 3 („Imię”)." in tekst and "Krok 2" in tekst and "Czechy" in tekst, tekst
    assert "Nie zrobione: krok 3" in tekst and "= „Jan”" in tekst and "nie wpisuj" not in tekst, tekst
    assert time.monotonic() - start < 12
    # nic nie zrobione: zwykły błąd, a numery z odczytu zostają ważne
    o = tekst
    for zly in (
        {"nr": nr(o, "Godzina"), "wpisz": "rano"},
        {"nr": nr(o, "Osób"), "wpisz": "23"},
        {"nazwa": "Nie ma takiego", "kliknij": True},
        {"nr": 999, "wpisz": "x"},
        {"nr": nr(o, "Imię")},
        {"nr": nr(o, "Imię"), "wpisz": "x", "kliknij": True},
        {"klawisz": "f13"},
    ):
        tekst, blad = wywolaj(p, "przegladarka_kroki", kroki=[zly])
        assert blad, (zly, tekst)
    assert "= „Jan”" in rob(p, {"nr": nr(o, "Godzina"), "wpisz": "9"})


def test_zaznaczenie_braki_i_haslo(formularz):
    """Zaznaczone zostaje zaznaczone, a na koniec Kamil widzi, czego strona jeszcze wymaga. Hasła paczka nie wpisze."""
    p, o = formularz
    kawa = nr(o, "Kawa na miejscu")
    tekst = rob(p, {"nr": kawa, "zaznacz": True}, {"nr": kawa, "zaznacz": True}, {"nazwa": "Imię", "wpisz": "Ola"})
    assert "Zrobione wszystkie kroki (3)" in tekst and "zmian kawy: 1" in tekst, tekst
    braki = tekst.partition("przed wysłaniem:")[2].partition("\n\n")[0]
    assert "„E-mail”" in braki and "„Data przyjazdu”" in braki and "„Imię”" not in braki, tekst
    o = rob(
        p,
        {"nazwa": "Kraj", "wpisz": "Polska"},
        {"nazwa": "Miasto", "wpisz": "Kraków"},
        {"nazwa": "Dalej", "kliknij": True},
        {"czekaj": "NIP"},
    )
    tekst = rob(p, {"nazwa": "NIP", "wpisz": "1"}, {"nazwa": "Hasło do panelu", "wpisz": "tajne-haslo"})
    assert "Zrobione: krok 1 z 2" in tekst and "tajne-haslo" not in tekst and "(wpisuje tylko człowiek)" in tekst, tekst


def test_okienko_inna_strona_i_nowa_karta(formularz):
    p, o = formularz
    tekst = rob(p, {"nr": nr(o, "Wyczyść"), "kliknij": True}, {"nr": nr(o, "Imię"), "wpisz": "x"})
    assert "Strona pyta w okienku" in tekst and "Wyczyścić wszystko?" in tekst and "Nie zrobione: krok 2" in tekst, (
        tekst
    )
    tekst, blad = wywolaj(p, "przegladarka_kroki", kroki=[{"nr": 1, "kliknij": True}])
    assert blad and "Najpierw na nie odpowiedz" in tekst
    o, _ = wywolaj(p, "przegladarka_kliknij", nr=2)
    # numer ze starej strony nie trafia w nową, nazwa tak; dwa takie same pola: wybór należy do Kamila
    tekst = rob(p, {"nr": nr(o, "Druga strona"), "kliknij": True}, {"nr": nr(o, "Miasto"), "wpisz": "Łódź"})
    assert "strona jest już inna" in tekst and "Łódź" not in tekst and "Osoba 2" in tekst, tekst
    tekst = rob(p, {"nazwa": "Miasto", "wpisz": "Łódź"}, {"nazwa": "Imię", "wpisz": "Ewa"})
    assert "pasuje do kilku" in tekst and "jeden z: [1], [2]" in tekst and "= „Łódź”" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_kroki", kroki=[{"nazwa": "Imię", "wpisz": "Ewa"}])
    assert blad and "[1] pole „Imię”; [2] pole „Imię”" in tekst, tekst
    o, _ = wywolaj(p, "przegladarka_historia", co="wstecz")
    tekst = rob(p, {"nazwa": "Regulamin", "kliknij": True}, {"nazwa": "Miasto", "wpisz": "Sopot"})
    assert "Zrobione wszystkie" in tekst and "Otworzyła się nowa karta" in tekst and "= „Sopot”" in tekst, tekst


@pytest.mark.parametrize("co", ["Archiwum zgłoszeń", "Archiwum obok", "Policz cenę"])
def test_blad_serwera_zatrzymuje_paczke(formularz, co):
    """Nowa strona, nowa karta albo prośba skryptu z błędem 500: dalszych kroków nie ma, „zrobione wszystkie” też nie."""
    p, _ = formularz
    tekst = rob(p, {"nazwa": "Uwagi", "wpisz": "a"}, {"nazwa": co, "kliknij": True}, {"nazwa": "Uwagi", "wpisz": "bbb"})
    assert f"Po „kliknij „{co}””: uwaga: " in tekst and "błędem 500. Nie zakładaj" in tekst, tekst
    assert "Zrobione: kroki 1–2 z 3" in tekst and "Nie zrobione: krok 3" in tekst and "bbb" not in tekst, tekst


def test_blad_na_ostatnim_kroku_i_po_okienku(formularz):
    p, _ = formularz
    tekst = rob(p, {"nazwa": "Policz cenę", "kliknij": True})
    assert "błędem 500" in tekst and "Zrobione wszystkie" not in tekst, tekst
    # Późniejsze wpisywanie nie ciągnie za sobą dawnego błędu.
    tekst = rob(p, {"nazwa": "Uwagi", "wpisz": "a"}, {"nazwa": "Kawa na miejscu", "zaznacz": True})
    bez_adresu = re.sub(r"\S*127\.0\.0\.1\S*", "", tekst)  # numer portu bywa z „500” w środku
    assert "Zrobione wszystkie" in tekst and "500" not in bez_adresu, tekst
    tekst = rob(p, {"nazwa": "Odśwież cennik", "kliknij": True})
    assert "Strona pyta w okienku" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert not blad and "Uwaga: strona odpowiedziała błędem 500" in tekst, tekst


def test_czlowiek_przerywa(formularz):
    p, o = formularz
    s = Sterowanie()
    p.bramka = s
    threading.Timer(1.5, s.zatrzymaj).start()
    tekst = rob(p, {"nr": nr(o, "Imię"), "wpisz": "Jan"}, {"czekaj": "Nigdy"}, {"nr": nr(o, "Uwagi"), "wpisz": "x"})
    assert "Zrobione: krok 1 z 3" in tekst and "atrzyma" in tekst, tekst


def test_postac_dla_wybieraka():
    assert do_wybieraka("date", "05.01.2027") == "2027-01-05" == do_wybieraka("date", "2027-01-05")
    assert do_wybieraka("time", "9.05") == "09:05" and do_wybieraka("time", "17") == "17:00"
    assert do_wybieraka("datetime-local", "5.1.2027 godz. 9:30") == "2027-01-05T09:30"
    assert do_wybieraka("month", "3.2027") == "2027-03" and do_wybieraka("range", "12,5 %") == "12.5"
    assert do_wybieraka("", " 5.01.2027") == "5.01.2027"


def test_kroki_sprawdzone_przed_pierwszym_ruchem():
    from openkamil.pamiec import BladPamieci

    assert kroki._krok({"nr": "[4]", "wpisz": 12}, 1) == {"co": "wpisz", "wartosc": "12", "nr": 4, "nazwa": ""}
    for zly in (
        "x",
        {},
        {"nr": 1, "usun": True},
        {"wpisz": "x"},
        {"nr": 1, "zaznacz": "tak"},
        {"nr": True, "kliknij": True},
    ):
        with pytest.raises(BladPamieci, match="krok 2"):
            kroki._krok(zly, 2)
