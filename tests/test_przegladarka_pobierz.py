"""przegladarka_pobierz: plik siecią przeglądarki Kamila do plików zlecenia, a na prośbę do rozmowy."""

from __future__ import annotations

import base64
import contextlib

import pytest

from openkamil import narzedzia, pliki, przepisy
from openkamil.pamiec import Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.okno import BladPrzegladarki, Przegladarka
from openkamil.rozmowa.model import Miejsce

from .test_przegladarka import Atrapa, baza  # noqa: F401  (fikstura autouse)

OSOBA = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")
WATEK = Miejsce("slack", "T1", "D1", "1700000000.0001")
STRONA = [
    {"rola": "link", "nazwa": "Cennik PDF", "href": "https://example.com/pliki/cennik%202027.pdf"},
    {"rola": "link", "nazwa": "Raport", "href": "https://example.com/r?id=7", "download": "raport.xlsx"},
    {"rola": "button", "nazwa": "Pokaż więcej"},
]


class AtrapaPliku(Atrapa):
    def __init__(self, dane=b"%PDF-1.4 cennik", naglowki=None, **k):
        super().__init__(STRONA, **k)
        self.dane, self.naglowki, self.pobrane = dane, naglowki or {}, []

    def js(self, karta, op, **a):
        if op == "link":
            e = self.znaczniki.get(f"{a.get('znacznik')}:{a.get('nr')}")
            return e and self._info(e) | {"link": e.get("href", ""), "nazwa_pliku": e.get("download", "")}
        return super().js(karta, op, **a)

    def pobierz(self, karta, adres, cel, limit):  # noqa: ARG002
        self.pobrane.append(adres)
        cel.write_bytes(self.dane)
        return self.naglowki


@pytest.fixture
def praca():
    return narzedzia.Praca(OSOBA, kto="slack:T1:UOLA", miejsce=WATEK)


def pobierz(p, **a):
    return narzedzia.wywolaj(p, "przegladarka_pobierz", a)


def na_dysku(p):
    """Wszystko, co zostało w folderze zlecenia, z niedokończonym pobieraniem włącznie. Poza notatką, jak pliki powstały:
    to ukryty folder, a listy plików pokazują tylko pliki."""
    return sorted(f.name for f in p.katalog_wynikow().iterdir() if f.name != przepisy.FOLDER)


def test_link_z_odczytu_do_plikow_zlecenia_bez_wysylki(praca, monkeypatch):
    okno = AtrapaPliku()
    monkeypatch.setattr(npz, "_okno", okno)
    narzedzia.wywolaj(praca, "przegladarka_odczyt", {})
    wynik, blad = pobierz(praca, nr=1)
    assert not blad and "nic nie wysłano" in wynik and "plik_wyslij z plik=„cennik 2027.pdf”" in wynik
    assert okno.pobrane == ["https://example.com/pliki/cennik%202027.pdf"] and praca.pliki == []
    plik = praca.katalog_wynikow() / "cennik 2027.pdf"
    assert plik.read_bytes() == b"%PDF-1.4 cennik"
    # Bez śmieci po pobieraniu, a plik da się od razu wysłać.
    assert na_dysku(praca) == ["cennik 2027.pdf"] == pliki.lista([praca.katalog_wynikow()])
    wynik, blad = narzedzia.wywolaj(praca, "plik_wyslij", {"plik": "cennik 2027.pdf"})
    assert not blad and [f.name for f in praca.pliki] == ["cennik 2027.pdf"]


def test_do_rozmowy_idzie_z_odpowiedzia_i_nie_nadpisuje(praca, monkeypatch):
    monkeypatch.setattr(npz, "_okno", AtrapaPliku())
    narzedzia.wywolaj(praca, "przegladarka_odczyt", {})
    wynik, blad = pobierz(praca, nr=2, do_rozmowy=True)
    assert not blad and "Pójdzie do tej rozmowy" in wynik
    wynik, blad = pobierz(praca, nr=2, do_rozmowy=True)
    assert not blad and [f.name for f in praca.pliki] == ["raport.xlsx", "raport (2).xlsx"]


def test_bez_argumentow_pobiera_otwarta_karte(praca, monkeypatch):
    okno = AtrapaPliku(naglowki={"content-type": "application/pdf"}, adres="https://example.com/podglad/7")
    monkeypatch.setattr(npz, "_okno", okno)
    wynik, blad = pobierz(praca, do_rozmowy=True)
    assert not blad and okno.pobrane == ["https://example.com/podglad/7"]
    assert [f.name for f in praca.pliki] == ["7.pdf"]


def test_przycisk_bez_adresu_mowi_co_dalej(praca, monkeypatch):
    monkeypatch.setattr(npz, "_okno", AtrapaPliku())
    narzedzia.wywolaj(praca, "przegladarka_odczyt", {})
    wynik, blad = pobierz(praca, nr=3)
    assert blad and "przegladarka_kliknij" in wynik and "bez nr" in wynik and praca.pliki == []


def test_tylko_http_i_https(praca, monkeypatch):
    okno = AtrapaPliku()
    monkeypatch.setattr(npz, "_okno", okno)
    wynik, blad = pobierz(praca, adres="file:///etc/passwd")
    assert blad and "http" in wynik and okno.pobrane == []


def test_okno_aplikacji_pobiera_samo_takze_blob(praca, monkeypatch):
    # Bez zgody człowieka: plik ze strony (także blob: z fakturą zrobioną na stronie) idzie prosto do plików zlecenia.
    class Okno(npz.OknoAplikacji):
        def __init__(self):
            self.pobrane = []

        def dziala(self):
            return True

        def karta(self):
            return "k1"

        def karty(self):
            return [{"id": "k1", "tytul": "Faktury", "adres": "https://example.com/"}]

        def js(self, karta, op, *_a, **_k):  # noqa: ARG002
            return {"adres": "https://example.com/", "tytul": "Faktury"}

        def pobierz(self, karta, adres, cel, limit):  # noqa: ARG002
            self.pobrane.append((karta, adres))
            cel.write_bytes(b"%PDF-1.4 faktura")
            return {"content-type": "application/pdf"}

    okno = Okno()
    monkeypatch.setattr(npz, "_okno", okno)
    wynik, blad = pobierz(praca, adres="https://example.com/a.pdf")
    assert not blad and "Pobrano „a.pdf”" in wynik and praca.pliki == []
    wynik, blad = pobierz(praca, adres="blob:https://example.com/0f1e2d")
    assert not blad and "do plików zlecenia" in wynik
    assert okno.pobrane == [("k1", "https://example.com/a.pdf"), ("k1", "blob:https://example.com/0f1e2d")]
    assert na_dysku(praca) == ["a.pdf", "plik ze strony.pdf"] == pliki.lista([praca.katalog_wynikow()])


@pytest.mark.parametrize(
    ("adres", "naglowki", "podana", "nazwa"),
    [
        ("https://x.pl/a/b/umowa.pdf?v=2", {}, "", "umowa.pdf"),
        ("https://x.pl/get", {"content-disposition": 'attachment; filename="faktura 12.pdf"'}, "", "faktura 12.pdf"),
        (
            "https://x.pl/get",
            {"content-disposition": "attachment; filename*=UTF-8''%C5%BC%C3%B3%C5%82w.png"},
            "",
            "żółw.png",
        ),
        ("https://x.pl/", {"content-type": "video/mp4"}, "", "plik.mp4"),
        ("https://x.pl/film", {"content-type": "video/mp4; codecs=avc1"}, "", "film.mp4"),
        ("https://x.pl/x", {}, "../../.ssh/id_rsa", "-..-.ssh-id_rsa"),
        ("https://x.pl/x", {"content-disposition": 'attachment; filename="..\\evil.sh"'}, "", "-evil.sh"),
    ],
)
def test_nazwa_pobranego_pliku(adres, naglowki, podana, nazwa):
    wynik = npz._nazwa_pobranego(adres, naglowki, podana)
    assert wynik == nazwa and "/" not in wynik and not wynik.startswith(".")


class Polaczenie:
    def __init__(self, zasob, kawalki):
        self.zasob, self.kawalki, self.wyslane = zasob, list(kawalki), []

    def wyslij(self, metoda, parametry=None, czas=None):  # noqa: ARG002
        self.wyslane.append(metoda)
        if metoda == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "R1"}}}
        if metoda == "Network.loadNetworkResource":
            assert parametry["frameId"] == "R1" and parametry["options"]["includeCredentials"]
            return {"resource": self.zasob}
        if metoda == "IO.read":
            dane, eof = self.kawalki.pop(0), not self.kawalki
            return {"data": base64.b64encode(dane).decode(), "base64Encoded": True, "eof": eof}
        if metoda == "IO.close":
            return {}
        raise AssertionError(metoda)


def okno_z(polaczenie):
    b = object.__new__(Przegladarka)
    b._strona = lambda karta: contextlib.nullcontext(polaczenie)  # noqa: ARG005
    return b


def test_pobieranie_siecia_przegladarki(tmp_path):
    c = Polaczenie(
        {"success": True, "stream": "S1", "httpStatusCode": 200, "headers": {"Content-Type": "a/b"}}, [b"ab", b"cd"]
    )
    cel = tmp_path / "plik"
    assert okno_z(c).pobierz("K1", "https://x.pl/f", cel, 100) == {"content-type": "a/b"}
    assert cel.read_bytes() == b"abcd" and c.wyslane[-1] == "IO.close"


def test_pobieranie_ponad_limit_nie_zostawia_pliku(tmp_path):
    c = Polaczenie({"success": True, "stream": "S1", "httpStatusCode": 200}, [b"x" * 60, b"x" * 60])
    cel = tmp_path / "plik"
    with pytest.raises(BladPrzegladarki, match="większy"):
        okno_z(c).pobierz("K1", "https://x.pl/f", cel, 100)
    assert not cel.exists() and c.wyslane[-1] == "IO.close"


@pytest.mark.parametrize(
    ("zasob", "powod"),
    [
        ({"success": False, "netErrorName": "net::ERR_NAME_NOT_RESOLVED"}, "ERR_NAME_NOT_RESOLVED"),
        ({"success": True, "stream": "S1", "httpStatusCode": 404}, "odpowiedziała 404"),
    ],
)
def test_nieudane_pobieranie_mowi_dlaczego(tmp_path, zasob, powod):
    c = Polaczenie(zasob, [])
    with pytest.raises(BladPrzegladarki, match=powod):
        okno_z(c).pobierz("K1", "https://x.pl/f", tmp_path / "plik", 100)
    assert not (tmp_path / "plik").exists()
