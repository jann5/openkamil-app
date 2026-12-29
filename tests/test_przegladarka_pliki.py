"""Załącznik do maila w przeglądarce Kamila: plik z tego zlecenia trafia do pola wyboru pliku na stronie, bez okna
wyboru pliku. Pliki spoza zlecenia (reszta dysku, dowiązania) nie wychodzą."""

from pathlib import Path

import pytest

from openkamil import narzedzia, zachowanie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.strona import POLE_NA_STRONIE, POLE_Z_PULAPKI, pole_nr

from .test_przegladarka import ANIA, GDZIE, WATEK, Atrapa, baza, wywolaj  # noqa: F401  (fikstura autouse)


class AtrapaPoczty(Atrapa):
    """Strona poczty: przycisk „Załącz pliki” i pola, a do tego pole wyboru pliku, w które Kamil wstawia plik."""

    def __init__(self, elementy, pole_jest=True):
        super().__init__(elementy, adres="https://mail.example.com/compose")
        self.pole_jest = pole_jest
        self.pulapki = 0
        self.wstawione: list[tuple[str, list[str]]] = []

    def js(self, karta, op, **a):
        if op == "pulapka_pliku":
            self.pulapki += 1
            return True
        return super().js(karta, op, **a)

    def ustaw_pliki(self, karta, wyrazenie, sciezki):  # noqa: ARG002
        if not self.pole_jest:
            return False
        self.wstawione.append((wyrazenie, sciezki))
        return True


POCZTA = [
    {"rola": "textbox", "nazwa": "Do", "pole": True},
    {"rola": "button", "nazwa": "Załącz pliki"},
    {"rola": "button", "nazwa": "Wyślij"},
    {"rola": "file", "nazwa": "Wybierz plik"},
]


@pytest.fixture
def praca(tmp_path, monkeypatch):
    wejscie = tmp_path / "zalaczniki"
    wejscie.mkdir()
    (wejscie / "oferta.pdf").write_bytes(b"%PDF-1.4 oferta")
    monkeypatch.setattr(npz, "pobrane_kamila", lambda: tmp_path / "Pobrane" / "Kamil")
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, wejscie=wejscie)


@pytest.fixture
def poczta(monkeypatch):
    a = AtrapaPoczty(POCZTA)
    monkeypatch.setattr(npz, "_okno", a)
    return a


def test_plik_z_watku_trafia_do_maila_przez_przycisk_zalacz(poczta, praca):
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", plik="oferta.pdf", nr=2)
    assert not blad and tekst.startswith("Dołączono plik „oferta.pdf”")
    assert poczta.pulapki == 1 and poczta.klikniete == ["10,20"]  # klik w „Załącz” bez okna wyboru pliku
    ((wyrazenie, sciezki),) = poczta.wstawione
    assert wyrazenie == POLE_Z_PULAPKI
    kopia = Path(sciezki[0])  # folder zlecenia znika po nim, a strona sięga po plik dopiero po „Zatwierdź”
    assert kopia.name == "oferta.pdf" and praca.wejscie not in kopia.parents
    assert kopia.read_bytes() == (praca.wejscie / "oferta.pdf").read_bytes()


def test_plik_zrobiony_w_zleceniu_i_pole_pliku_wprost(poczta, praca):
    (praca.katalog_wynikow() / "Zestawienie listopad.xlsx").write_bytes(b"PK")
    odczyt, _ = wywolaj(praca, "przegladarka_odczyt")
    znacznik = praca.odczyt_strony.znacznik
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", plik="zestawienie LISTOPAD.xlsx", nr=4)
    assert not blad
    assert poczta.wstawione[0][0] == pole_nr(znacznik, 4) and poczta.pulapki == 0 and poczta.klikniete == []
    assert poczta.wstawione[0][1][0].endswith("Zestawienie listopad.xlsx")


def test_plik_pobrany_przez_przegladarke_kamila(poczta, praca, tmp_path):
    pobrane = tmp_path / "Pobrane" / "Kamil"
    pobrane.mkdir(parents=True)
    (pobrane / "faktura.pdf").write_bytes(b"%PDF")
    wywolaj(praca, "przegladarka_odczyt")
    _, blad = wywolaj(praca, "przegladarka_dolacz_plik", plik="faktura.pdf")
    assert not blad and poczta.wstawione[0][0] == POLE_NA_STRONIE


@pytest.mark.parametrize("plik", ["/etc/passwd", "../../.ssh/id_rsa", "haslo.txt", "tajne.txt"])
def test_plik_spoza_zlecenia_nie_wychodzi(poczta, praca, tmp_path, plik):
    tajne = tmp_path / "tajne.txt"
    tajne.write_text("sekret")
    (praca.wejscie / "haslo.txt").symlink_to(tajne)  # dowiązanie w folderze zlecenia też się nie liczy
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", plik=plik, nr=2)
    assert blad and "nie ma pliku" in tekst and "„oferta.pdf”" in tekst
    assert poczta.wstawione == [] and poczta.klikniete == []


def test_przycisk_wyslij_nie_jest_klikany_jako_zalacz(poczta, praca):
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", plik="oferta.pdf", nr=3)
    assert blad and "przegladarka_zatwierdz_klik" in tekst
    assert poczta.klikniete == [] and poczta.wstawione == []


def test_strona_bez_pola_pliku(monkeypatch, praca):
    a = AtrapaPoczty(POCZTA, pole_jest=False)
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_dolacz_plik", plik="oferta.pdf")
    assert blad and "nie ma pola do dołączenia pliku" in tekst and "nic nie dołączono" in tekst


def test_klik_w_pole_pliku_kieruje_do_dolaczania(poczta, praca):
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=4)
    assert blad and "przegladarka_dolacz_plik" in tekst


def test_dolaczanie_niedostepne_w_przegladzie_po_zleceniu():
    n = next(t for t in narzedzia.NARZEDZIA if t.nazwa == "przegladarka_dolacz_plik")
    assert n.dostepne(narzedzia.Praca(GDZIE)) and not n.dostepne(narzedzia.Praca(GDZIE, przeglad=True))


def test_jak_wyslac_z_zalacznikiem_mowia_narzedzia_przegladarki_nie_kontekst():
    k = zachowanie.kontekst(narzedzia=True, internet=True)
    assert zachowanie.PRZEGLADARKA_TAK in k and "przegladarka_dolacz_plik" not in k and "Kalendarz" not in k
    opisy = {n.nazwa: narzedzia.opis_dla_modelu(n) for n in narzedzia.NARZEDZIA}
    assert "przegladarka_zatwierdz_klik" in opisy["przegladarka_dolacz_plik"]
    assert "kalendarz, arkusze" in opisy["przegladarka_otworz"]
    assert "przegladarka_zatwierdz_klik" in opisy["przegladarka_otworz"]


# --- zwykłe programy na Macu: okno „Otwórz / Wybierz plik” ------------------------------------------------------------
class MacAtrapa:
    """Udaje openkamil.ekran.mac: drzewo okna z przyciskami i zapis klawiszy oraz wpisanego tekstu."""

    def __init__(self, przyciski):
        from types import SimpleNamespace

        self.wezly = [SimpleNamespace(nr=i + 1, rola="Button", nazwa=n) for i, n in enumerate(przyciski)]
        self.ruchy: list[tuple[str, str]] = []

    def drzewo(self, pid=None):  # noqa: ARG002
        return "Aplikacja: Poczta", self.wezly

    def klawisz(self, skrot):
        self.ruchy.append(("klawisz", skrot))

    def wpisz(self, tekst):
        self.ruchy.append(("wpisz", tekst))

    def fokus(self):
        return {"rola": "TextField", "nazwa": "Przejdź do folderu"}


@pytest.fixture
def ekran(monkeypatch):
    from openkamil.ekran import narzedzia_ekranu as ne

    monkeypatch.setattr(ne, "wlaczone", lambda: True)
    monkeypatch.setattr(ne.zm, "stan", lambda _z: True)  # zgoda macOS Dostępność: na CI jej nie ma
    monkeypatch.setattr(ne.time, "sleep", lambda _s: None)

    def z_mac(przyciski):
        m = MacAtrapa(przyciski)
        monkeypatch.setattr(ne, "_mac", lambda: m)
        return m

    return z_mac


def test_plik_zlecenia_w_oknie_wyboru_dowolnego_programu(ekran, praca):
    from openkamil.ekran import narzedzia_ekranu as ne

    m = ekran(["Anuluj", "Otwórz"])
    tekst = ne._wybierz_plik(praca, {"plik": "oferta.pdf"})
    assert tekst.startswith("Wybrano plik „oferta.pdf”")
    sciezka = str((praca.wejscie / "oferta.pdf").resolve())
    assert m.ruchy == [
        ("klawisz", "cmd+shift+g"),
        ("klawisz", "cmd+a"),
        ("wpisz", sciezka),
        ("klawisz", "enter"),
        ("klawisz", "enter"),
    ]


def test_bez_okna_wyboru_i_spoza_zlecenia_nic_sie_nie_dzieje(ekran, praca):
    from openkamil.ekran import narzedzia_ekranu as ne
    from openkamil.pamiec import BladPamieci

    m = ekran(["Wyślij", "Odpowiedz"])
    with pytest.raises(BladPamieci, match="nie widzę okna wyboru pliku"):
        ne._wybierz_plik(praca, {"plik": "oferta.pdf"})
    m = ekran(["Otwórz"])
    with pytest.raises(BladPamieci, match="nie ma pliku"):
        ne._wybierz_plik(praca, {"plik": "/etc/passwd"})
    assert m.ruchy == []
