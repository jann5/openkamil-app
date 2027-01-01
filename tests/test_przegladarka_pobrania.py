"""Pliki zapisywane po kliknięciu w oknie Chrome i na serwerze: nazwy, limity i notatki (bez przeglądarki)."""

import pytest

from openkamil.przegladarka import pobrania
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.pobrania import Pobrania, bezpieczna_nazwa


class Chrome:
    """Połączenie z przeglądarką, które zapamiętuje polecenia; zdarzenia podaje test."""

    def __init__(self, _adres):
        self.urwane, self.na_zdarzenie, self.polecenia = False, None, []

    def wyslij(self, metoda, parametry=None):
        self.polecenia.append((metoda, parametry))

    nadaj = wyslij

    def sluchaj(self):
        pass  # test nie potrzebuje wątku

    def zamknij(self):
        self.urwane = True


@pytest.fixture
def p(monkeypatch):
    c: list[Chrome] = []

    def nowe(adres):
        c.append(Chrome(adres))
        return c[-1]

    monkeypatch.setattr(pobrania, "Polaczenie", nowe)
    monkeypatch.setattr(Pobrania, "_sluchaj", lambda *_: None)
    x = Pobrania()
    x.wlacz("ws://a")
    x.c = c
    return x


def zacznij(p, id_, nazwa="raport.pdf", karta="K1"):
    d = {"guid": id_, "frameId": karta, "url": "https://bank.example/x", "suggestedFilename": nazwa}
    p._zdarzenie({"method": "Browser.downloadWillBegin", "params": d})


def postep(p, id_, stan="completed", ile=3, calosc=3):
    if stan == "completed":
        (pobrania.katalog_pobranych() / pobrania.W_TOKU / id_).write_bytes(b"abc")
    d = {"guid": id_, "state": stan, "receivedBytes": ile, "totalBytes": calosc}
    p._zdarzenie({"method": "Browser.downloadProgress", "params": d})


def uwagi(p, karta="K1", otwarte=("K1", "K2")):
    return p.uwagi(karta, lambda: otwarte)


def test_nazwa_ze_strony_jest_bezpieczna():
    assert bezpieczna_nazwa("../../.ssh/klucz") == "_.._.ssh_klucz"
    assert bezpieczna_nazwa("CON.txt") == "_CON.txt" and bezpieczna_nazwa(" . ") == "plik"
    assert bezpieczna_nazwa("fak\u202efdp.exe") == "fak_fdp.exe"
    dluga = bezpieczna_nazwa("a" * 300 + ".pdf")
    assert len(dluga) == 120 and dluga.endswith(".pdf")


def test_plik_pod_wolna_nazwa_i_notatka_raz(p):
    assert p.c[0].polecenia[0][1]["behavior"] == "allowAndName"
    zacznij(p, "1")
    assert uwagi(p) == {"pobieraSie": [{"nazwa": "raport.pdf", "strona": "bank.example", "odebrano": ""}]}
    zacznij(p, "2")
    postep(p, "1")
    postep(p, "2")
    k = pobrania.katalog_pobranych()
    n = uwagi(p)["pobrania"]
    assert [x["plik"] for x in n] == [str(k / "raport.pdf"), str(k / "raport (1).pdf")]
    assert n[0]["strona"] == "bank.example" and n[0]["stan"] == "zapisano"
    assert uwagi(p) == {} and not list((k / pobrania.W_TOKU).iterdir())


def test_notatka_trafia_do_karty_ktora_pobierala(p):
    zacznij(p, "1", karta="K2")
    postep(p, "1")
    assert uwagi(p, "K1") == {} and uwagi(p, "K2")["pobrania"]
    zacznij(p, "2", karta="zamknięta")
    postep(p, "2")
    assert uwagi(p, "K1")["pobrania"]


def test_limity_mowia_co_dalej(p, monkeypatch):
    for i in range(5):
        zacznij(p, str(i), f"{i}.pdf")
    assert p.c[0].polecenia[-1] == ("Browser.cancelDownload", {"guid": "4"})
    postep(p, "4", "canceled")
    assert "poczekaj, aż któryś się skończy" in uwagi(p)["pobrania"][0]["powod"]
    postep(p, "0", "inProgress", 10, pobrania.NAJWIEKSZY + 1)
    postep(p, "0")  # skończył się mimo przerwania
    n = uwagi(p)["pobrania"][0]
    assert n["stan"] == "odrzucono" and "2,0 GB" in n["powod"]
    assert not (pobrania.katalog_pobranych() / "0.pdf").exists()
    monkeypatch.setattr(pobrania, "ZASTOJ_S", -1)
    uwagi(p)
    postep(p, "1", "canceled")
    assert "5 minut" in uwagi(p)["pobrania"][0]["powod"]


def test_zamknieta_przegladarka_konczy_pobierania(p):
    zacznij(p, "1")
    p.wylacz()
    assert uwagi(p)["pobrania"][0]["stan"] == "przerwano"
    p.wlacz("ws://b")
    p.wlacz("ws://b")
    assert len(p.c) == 2


def test_bez_folderu_okno_dziala_a_notatka_mowi_czemu(monkeypatch, tmp_path):
    (tmp_path / "plik").write_text("")
    monkeypatch.setattr(pobrania, "katalog_pobranych", lambda: tmp_path / "plik" / "Kamil")
    c = Chrome("")
    monkeypatch.setattr(pobrania, "Polaczenie", lambda _: c)
    monkeypatch.setattr(Pobrania, "_sluchaj", lambda *_: None)
    x = Pobrania()
    x.wlacz("ws://a")
    assert c.polecenia[0][1] == {"behavior": "deny", "eventsEnabled": True}
    zacznij(x, "1")
    postep(x, "1", "canceled")
    assert "nie da się zapisać" in uwagi(x)["pobrania"][0]["powod"]


def test_wlasny_chrome_czlowieka_tylko_slucha():
    x = Pobrania()
    d = {"guid": "1", "frameId": "r", "url": "https://a.example/x", "suggestedFilename": "x.pdf"}
    x.zdarzenie_karty("K1", {"method": "Page.downloadWillBegin", "params": d})
    assert uwagi(x)["pobieraSie"]
    d = {"guid": "1", "state": "completed", "receivedBytes": 2048, "totalBytes": 2048}
    x.zdarzenie_karty("K1", {"method": "Page.downloadProgress", "params": d})
    n = uwagi(x)["pobrania"][0]
    assert n["stan"] == pobrania.U_CZLOWIEKA and "plik" not in n and n["rozmiar"] == "2 KB"


def test_notatki_zabrane_przez_czekanie_wracaja_do_odczytu():
    class Okno:
        n = [{"pobrania": [1], "http": "stare"}, {"pobrania": [2], "pobieraSie": [3]}, BladCDP("x"), {}]

        def uwagi(self, _karta):
            x = self.n.pop(0)
            if isinstance(x, Exception):
                raise x
            return x

    b = Okno()
    pobrania.odloz(b, "K", pobrania.uwagi_okna(b, "K"))
    u = pobrania.uwagi_okna(b, "K")
    assert u == {"pobrania": [1, 2], "pobieraSie": [3]}
    pobrania.odloz(b, "K", u)
    with pytest.raises(BladCDP):
        pobrania.uwagi_okna(b, "K")
    assert pobrania.uwagi_okna(b, "K") == {"pobrania": [1, 2]}
    assert pobrania.uwagi_okna(object(), "K") == {}
