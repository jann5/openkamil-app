"""Poprawiona i usunięta wiadomość, dosłany plik i restart: też dochodzą do zlecenia w toku (przez kolejkę)."""

import threading
from pathlib import Path

from openkamil import kolejka as kol
from openkamil import pliki_rozmowy
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Rodzaj, Zdarzenie, Zlecenie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, kanal_miejsce, stany
from tests.test_zlecenia_sterowanie import kolejka, w_watku  # noqa: F401


def praca_czekajaca(dalej: threading.Event, wynik: dict):
    """Wykonawca na niby: czeka, aż test coś dośle, potem bierze to jak wykonawca (dalsza tura)."""

    def wykonawca(z: Zlecenie) -> str:
        dalej.wait(5)
        wynik["zmiany"] = z.sterowanie.do_tury(domknij=True)
        wynik["pliki"] = sorted(p.name for p in z.zalaczniki.iterdir()) if z.zalaczniki else []
        z.sterowanie.po_turze(True)
        return "Gotowe."

    return wykonawca


def zmiana(rodzaj: Rodzaj, wiadomosc: str, tekst: str | None = None) -> Zdarzenie:
    return Zdarzenie("slack", "T1", "D1", "1.1", rodzaj, wiadomosc, autor="U_ANIA", tekst=tekst, prywatna=True)


def uruchom(k, kanal, wynik):
    dalej = threading.Event()
    r = Rozmowa(kanal, praca_czekajaca(dalej, wynik))
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "przygotuj umowę dla Piekarni"))
    czekaj_az(lambda: "pracuje" in stany().values())
    return r, dalej


def test_poprawiona_wiadomosc_dochodzi_do_zlecenia(kolejka):  # noqa: F811
    kanal, wynik = Kanal(), {}
    r, dalej = uruchom(kolejka(), kanal, wynik)
    r.przyjmij(w_watku("1.1", "1.2", "U_ANIA", "termin płatności 7 dni"))
    r.przyjmij(zmiana(Rodzaj.EDYCJA, "1.2", "termin płatności 14 dni"))
    dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    pierwsza, druga = wynik["zmiany"]
    assert pierwsza == "termin płatności 7 dni"
    assert "Było: „termin płatności 7 dni”" in druga and "obowiązuje: „termin płatności 14 dni”" in druga
    assert druga.slowa == "termin płatności 14 dni" and druga.cofa == "termin płatności 7 dni"
    assert kanal.znak("1.2")[0] is True
    assert kanal.teksty("1.1") == ["Gotowe."]  # ani przyjęcie, ani poprawka nie dostają gotowego zdania


def test_usunieta_wiadomosc_dochodzi_a_usuniete_zlecenie_staje(kolejka):  # noqa: F811
    kanal, wynik = Kanal(), {}
    r, dalej = uruchom(kolejka(), kanal, wynik)
    r.przyjmij(w_watku("1.1", "1.2", "U_ANIA", "dodaj karę umowną"))
    czekaj_az(lambda: kanal.znak("1.2") == [True])
    r.przyjmij(zmiana(Rodzaj.USUNIECIE, "1.2"))  # model jeszcze nie widział dopisku: znika
    dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert wynik["zmiany"] == []

    k = kolejka()
    r.wykonawca = praca_az_do_zatrzymania
    k.zarejestruj(r)
    r.przyjmij(dm("2.1", "U_ANIA", "wyślij raport"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(Zdarzenie("slack", "T1", "D1", "2.1", Rodzaj.USUNIECIE, "2.1", autor="U_ANIA", prywatna=True))
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "zatrzymane"])


def praca_az_do_zatrzymania(z: Zlecenie) -> str:
    z.sterowanie.zatrzymane.wait(5)
    return "Zatrzymałem."


class KanalZPlikami(Kanal):
    def __init__(self):
        super().__init__()
        self.pliki: list[str] = []

    def pobierz_pliki(self, miejsce, katalog: Path, zlecajacy, prywatna):  # noqa: ARG002
        for nazwa in self.pliki:
            (katalog / nazwa).write_text("dane")
        return []


def test_doslany_plik_trafia_do_zalacznikow_zlecenia_w_toku(kolejka):  # noqa: F811
    kanal, wynik = KanalZPlikami(), {}
    r, dalej = uruchom(kolejka(), kanal, wynik)
    kanal.pliki = ["cennik.csv"]
    r.przyjmij(
        Zdarzenie(
            "slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, "1.2", autor="U_ANIA", tekst="", prywatna=True,
            pliki=("cennik.csv",),
        )
    )  # fmt: skip
    dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert wynik["pliki"] == ["cennik.csv"]
    (dopisek,) = wynik["zmiany"]
    assert "cennik.csv" in dopisek and dopisek.slowa == ""  # nazwa pliku to nie słowa zgody
    assert len(stany()) == 1  # bez drugiego zlecenia z pytaniem „co z tym zrobić?”


def test_doslany_plik_ktorego_nie_da_sie_pobrac_nie_udaje_ze_jest(kolejka):  # noqa: F811
    uwaga = "Plik skan.pdf nie jest już dostępny w Slacku."

    class KanalBezPliku(Kanal):
        def __init__(self):
            super().__init__()
            self.uwagi: list[str] = []
            self.pobrania = 0

        def pobierz_pliki(self, miejsce, katalog: Path, zlecajacy, prywatna):  # noqa: ARG002
            uwagi, self.pobrania = list(self.uwagi), self.pobrania + 1
            return uwagi

    kanal, wynik = KanalBezPliku(), {}
    r, dalej = uruchom(kolejka(), kanal, wynik)
    czekaj_az(lambda: kanal.pobrania == 1)  # pliki z początku zlecenia już pobrane
    kanal.uwagi = [uwaga]
    r.przyjmij(
        Zdarzenie(
            "slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, "1.2", autor="U_ANIA", tekst="", prywatna=True,
            pliki=("skan.pdf",),
        )
    )  # fmt: skip
    dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    (dopisek,) = wynik["zmiany"]
    assert uwaga in dopisek and "powiedz, jeśli któregoś brakuje" in dopisek
    assert kanal.teksty("1.1") == [uwaga, "Gotowe."]  # o braku pliku osoba wie od razu, bez „przyjąłem”


def test_dopisek_przezywa_restart_w_trakcie(kolejka):  # noqa: F811
    k1 = kolejka(naraz=1)
    kanal = Kanal()
    r1 = Rozmowa(kanal, lambda z: "nie dojdzie")
    k1.zatrzymaj()
    id_ = k1.dodaj(r1, Zlecenie(kanal_miejsce("5.1", "D1"), "U_ANIA", "policz faktury", [], True), "5.1")
    assert k1._zajmij(id_)  # pracuje, osoba dopisuje, model widzi to tylko w wyniku narzędzia…
    k1._zapisz_zmiany(
        id_, [{"tekst": "tylko z listopada", "slowa": "tylko z listopada", "cofa": "", "dostarczona": False}]
    )
    with sesja() as s:  # …i aplikacja się wyłącza
        assert "tylko z listopada" in s.get(ZlecenieWKolejce, id_).dane

    wynik: dict = {}
    dalej = threading.Event()
    dalej.set()
    k2 = kol.KolejkaZlecen(naraz=1)
    kol._ustaw(k2)
    try:
        k2.zarejestruj(Rozmowa(kanal, praca_czekajaca(dalej, wynik)))
        k2.start()
        czekaj_az(lambda: stany()[id_] == "gotowe")
    finally:
        k2.zatrzymaj()
    assert wynik["zmiany"] == ["tylko z listopada"]


def test_usuniety_plik_bez_slow_tez_dochodzi_do_zlecenia_w_toku(kolejka, tmp_path):  # noqa: F811
    kanal, wynik = Kanal(), {}
    r, dalej = uruchom(kolejka(), kanal, wynik)
    r.przyjmij(Zdarzenie("slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, "1.2", "U_BARTEK", "", True))
    pliki_rozmowy.zacznij(tmp_path, "1.1", "U_ANIA")
    (tmp_path / "zly.csv").write_text("z")
    pliki_rozmowy.dopisz(tmp_path / "zly.csv", pliki_rozmowy.Pochodzenie("F1", "zly.csv", None, "U_ANIA", "1.2"))
    r.przyjmij(zmiana(Rodzaj.USUNIECIE, "1.2"))
    r.przyjmij(zmiana(Rodzaj.USUNIECIE, "1.9"))  # nie miała ani słów, ani plików: cisza
    dalej.set()
    czekaj_az(lambda: "gotowe" in stany().values())
    pliki_rozmowy.zapomnij(tmp_path)
    assert [str(x) for x in wynik["zmiany"] if "Usunięta" in x] == [
        "Usunięta wiadomość z plikami. Nie korzystaj z nich. Pliki z tej wiadomości: zly.csv."
    ]
