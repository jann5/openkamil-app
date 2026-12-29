"""Gotowa odpowiedź nie ginie, gdy komunikator jest nieosiągalny w chwili oddawania (openkamil.oddawanie)."""

import json
import time
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import jezyk_okna, oddawanie, siec, zgody
from openkamil import kolejka as kol
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Odpowiedz, Zlecenie
from openkamil.rozmowa.postep import Postep, Stan
from openkamil.rutyny import aplikacja
from openkamil.wysylka_plikow import NieDoszly
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, kanal_miejsce, kolejka, stany  # noqa: F401


def brak_sieci():
    return urllib.error.URLError("nodename nor servname provided")


def cisza():
    return TimeoutError("timed out")


class Odmowa(Exception):
    kod = 403


class Zrywany(Kanal):
    """Każda kolejna wysyłka zabiera następny błąd z listy; pusta lista: łącze działa."""

    def __init__(self, *bledy, znak=None):
        super().__init__()
        self.bledy, self.znak, self.pliki, self.karty, self.los = list(bledy), znak, [], [], None
        self.proby = 0

    def _moze(self):
        self.proby += 1
        if self.bledy:
            raise self.bledy.pop(0)

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        self._moze()
        return super().odpisz(miejsce, tekst, wzmianka, przycisk)

    def napisz(self, rozmowa, tekst):
        self._moze()
        self.wyslane.append((rozmowa, tekst))
        return "900.77"

    def znak_pracy(self, miejsce, wiadomosc, wlacz):  # noqa: ARG002
        if self.znak is not None:
            raise self.znak

    def wyslij_pliki(self, miejsce, pliki):  # noqa: ARG002
        if self.los is not None:
            los, self.los = self.los, None
            return los
        self.pliki += [p.name for p in pliki]
        return None

    def karta(self, miejsce, id_):  # noqa: ARG002
        self.karty.append(id_)


@pytest.fixture(autouse=True)
def szybko(monkeypatch):
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0,))
    monkeypatch.setattr(kol, "TIK", 0.02)


def zlec(k, kanal, wykonawca, ts="1.1", tekst="policz faktury"):
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    return k.dodaj(r, Zlecenie(kanal_miejsce(ts, "D1"), "U_ANIA", tekst, [], True), ts)


def liczony(wynik):
    razy = []

    def wykonawca(z):
        razy.append(z.tekst)
        return wynik

    return wykonawca, razy


def test_wynik_dochodzi_gdy_siec_wroci_a_praca_idzie_raz(kolejka):  # noqa: F811
    kanal = Zrywany(*(brak_sieci() for _ in range(5)))
    wykonawca, razy = liczony("Suma: 1200 zł.")
    id_ = zlec(kolejka(), kanal, wykonawca)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("1.1") == ["Suma: 1200 zł."] and len(razy) == 1
    with sesja() as s:
        assert "oddaj" not in json.loads(s.get(ZlecenieWKolejce, id_).dane)


def test_wynik_przezywa_wylaczenie_aplikacji(kolejka, monkeypatch):  # noqa: F811
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (3600,))
    wykonawca, razy = liczony(Odpowiedz("Raport gotowy.", szkice=(7,), pliki=(Path("raport.xlsx"),)))
    zerwany = Zrywany(brak_sieci())
    zerwany.los = "nie mam teraz połączenia: Slack"
    k = kolejka()
    id_ = zlec(k, zerwany, wykonawca)
    czekaj_az(lambda: stany()[id_] == "oddaje")
    k.zatrzymaj()
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        d = json.loads(w.dane)
        d["oddaj"]["gotowa"] -= 3600
        w.dane, w.nie_przed = json.dumps(d), datetime.now(UTC) - timedelta(seconds=1)
    kanal = Zrywany()
    k2 = kolejka(start=False)
    k2.zarejestruj(Rozmowa(kanal, wykonawca))
    k2.start()
    czekaj_az(lambda: stany()[id_] == "gotowe")
    (tekst,) = kanal.teksty("1.1")
    assert tekst.startswith("(Odpowiedź czekała od ") and tekst.endswith("\n\nRaport gotowy.")
    assert "nie udało mi się wysłać pliku" not in tekst  # plik doszedł razem z odpowiedzią
    assert kanal.pliki == ["raport.xlsx"] and kanal.karty == [7] and len(razy) == 1


def test_plik_ktory_juz_poszedl_nie_idzie_drugi_raz(kolejka):  # noqa: F811
    a, b, c = (Path(f"{n}.xlsx") for n in "abc")
    kanal = Zrywany(brak_sieci())
    kanal.los = NieDoszly.z("Slack", "", poszly=(a,), niepewne=(b,), nie_poszly=(c,))
    id_ = zlec(kolejka(), kanal, lambda z: Odpowiedz("Trzy pliki.", pliki=(a, b, c)))
    czekaj_az(lambda: stany()[id_] == "gotowe")
    (tekst,) = kanal.teksty("1.1")
    assert kanal.pliki == ["c.xlsx"] and "nie wiem, czy doszło: b.xlsx" in tekst and "c.xlsx" not in tekst


def test_plik_z_programu_w_tle_idzie_raz_choc_odpowiedz_wyszla_pozniej(kolejka, tmp_path):  # noqa: F811
    """Gotowe pliki są też w zapisie zlecenia, więc przy późniejszym oddaniu nie mogą pójść z dwóch miejsc."""
    plik = tmp_path / "film.mp4"
    plik.write_bytes(b"x")
    kanal, k = Zrywany(brak_sieci()), kolejka()
    r = Rozmowa(kanal, lambda z: Odpowiedz("Film gotowy.", pliki=z.gotowe))
    k.zarejestruj(r)
    id_ = k.dodaj(r, Zlecenie(kanal_miejsce("1.1", "D1"), "U_ANIA", "zrób film", [], True, gotowe=(plik,)), "1.1")
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("1.1") == ["Film gotowy."] and kanal.pliki == ["film.mp4"]


def test_cisza_komunikatora_jedna_powtorka_z_uprzedzeniem(kolejka):  # noqa: F811
    kanal = Zrywany(cisza())
    id_ = zlec(kolejka(), kanal, lambda z: "Gotowe.")
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("1.1") == [f"{oddawanie.MOZE_DRUGI_RAZ}\n\nGotowe."]


@pytest.mark.parametrize("bledy,prob", [([cisza, cisza], 2), ([Odmowa] * 3, 3)])
def test_bez_skutku_nie_probujemy_w_nieskonczonosc_ani_nie_mowimy_gotowe(kolejka, bledy, prob):  # noqa: F811
    kanal = Zrywany(*(b() for b in bledy))
    id_ = zlec(kolejka(), kanal, lambda z: "Gotowe.")
    czekaj_az(lambda: stany()[id_] == "blad")
    time.sleep(0.1)
    assert kanal.proby == prob and kanal.teksty("1.1") == []


def test_znak_pracy_bez_sieci_nie_zabiera_wyniku(kolejka):  # noqa: F811
    kanal = Zrywany(znak=brak_sieci())
    id_ = zlec(kolejka(), kanal, lambda z: "Gotowe.")
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("1.1") == ["Gotowe."]


def test_nowa_wiadomosc_w_watku_nie_ginie_w_skonczonym_zleceniu(kolejka, monkeypatch):  # noqa: F811
    """Odpowiedź czeka na łącze, a osoba pisze dalej: to nowe zlecenie, a nie dopisek do skończonego."""
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (3600,))
    k = kolejka()
    id_ = zlec(k, Zrywany(brak_sieci()), lambda z: "Gotowe.")
    czekaj_az(lambda: stany()[id_] == "oddaje")
    assert k.w_watku(kanal_miejsce("1.1", "D1"), "U_ANIA") is None and k.dopisz(id_, "i jeszcze maj") is None


def test_wiadomosc_o_pracy_poprawia_sie_razem_z_odpowiedzia(kolejka):  # noqa: F811
    class Zywy(Zrywany):
        widoki: list = []

        def pokaz_postep(self, miejsce, widok, nr):  # noqa: ARG002
            if widok.stan is Stan.ODPOWIEDZ and self.bledy:
                raise brak_sieci()
            self.widoki.append(widok.stan)
            return nr or "800.1"

    def wykonawca(z):
        z.postep("Liczę faktury.")
        return "Gotowe."

    kanal = Zywy(brak_sieci())
    id_ = zlec(kolejka(), kanal, wykonawca)
    czekaj_az(lambda: stany()[id_] == "gotowe" and kanal.widoki[-1] is Stan.ODPOWIEDZ)
    assert Stan.PRZERWANE not in kanal.widoki


def test_restart_bez_sieci_nie_zatrzymuje_pracy(kolejka):  # noqa: F811
    kanal = Zrywany(brak_sieci())
    wykonawca, razy = liczony("Gotowe.")
    k = kolejka(start=False)
    id_ = zlec(k, kanal, wykonawca)
    with sesja() as s:
        s.get(ZlecenieWKolejce, id_).stan = "pracuje"
    k.start()
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("1.1") == ["Gotowe."] and len(razy) == 1


def test_usterka_bez_sieci_tez_dochodzi(kolejka, monkeypatch):  # noqa: F811
    def zepsute(*_a):
        raise AttributeError("zepsute")

    monkeypatch.setattr(kol.KolejkaZlecen, "_odloz", zepsute)
    kanal = Zrywany(brak_sieci())
    id_ = zlec(kolejka(), kanal, lambda z: z.sterowanie.odloz(None) or "")
    czekaj_az(lambda: stany()[id_] == "przerwane")
    assert kanal.teksty("1.1") == [kol.USTERKA]


def test_wyslane_tuz_przed_wylaczeniem_nie_idzie_drugi_raz(kolejka, monkeypatch):  # noqa: F811
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (3600,))
    k = kolejka()
    kanal = Zrywany(brak_sieci())
    id_ = zlec(k, kanal, lambda z: "Gotowe.")
    czekaj_az(lambda: stany()[id_] == "oddaje")
    k._zaznacz_odpowiedz(id_)
    with sesja() as s:
        s.get(ZlecenieWKolejce, id_).nie_przed = datetime.now(UTC) - timedelta(seconds=1)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("1.1") == []


def test_po_angielsku_dopisek_tez(kolejka):  # noqa: F811
    kanal = Zrywany(cisza())
    id_ = zlec(kolejka(), kanal, lambda z: "Done.", tekst="Please prepare the list of unpaid invoices for this month")
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("1.1")[0].startswith("(You may be seeing this answer twice")


def test_limit_komunikatora_to_nie_odmowa():
    """„Spróbuj za 40 s” nie zużywa prób na odmowy i nikt nie puka wcześniej."""

    class Limit(Exception):
        kod, czekaj = 429, 40

    p = oddawanie.paczka(Odpowiedz("Gotowe."), "gotowe")
    assert [p.po_bledzie(Limit()) for _ in range(6)] == [40] * 6 and not p.niepewne
    slack = Exception("ratelimited")
    slack.response = SimpleNamespace(status_code=429, headers={"Retry-After": "7"})
    assert siec.za_ile(slack) == 7 and siec.za_ile(Odmowa()) is None


def zalegle(*teksty, **pola):
    return [
        oddawanie.Paczka(Odpowiedz(t, **pola), "gotowe", gotowa=time.time() - 60 * i) for i, t in enumerate(teksty)
    ][::-1]


def test_zalegle_wyniki_razem_niczego_nie_gubia():
    paczki = zalegle(*(f"Wynik {n}." for n in range(9)))
    paczki[0].odpowiedz = Odpowiedz("Wynik 8.", szkice=(4,), pliki=(Path("a.xlsx"),))
    o = oddawanie.razem(1, paczki)
    assert o.szkice == (4,) and o.pliki[0] == Path("a.xlsx")
    plik = o.pliki[1].read_text()
    assert "Starsze wyniki, 4, są w pliku „Wcześniejsze wyniki.txt”." in o.tekst
    assert all((f"Wynik {n}." in o.tekst) is (n < 5) and (f"Wynik {n}." in plik) is (n >= 5) for n in range(9))


def test_ten_sam_wynik_wiele_razy_to_jeden_wpis_a_dlugi_idzie_w_pliku():
    o = oddawanie.razem(1, zalegle("Awaria.", *["Bez zmian."] * 200, "x" * 7000))
    assert o.tekst.count("Bez zmian.") == 1 and "Awaria." in o.tekst and "x" * 7000 in o.pliki[0].read_text()


def test_zalegle_po_angielsku():
    en = lambda t: jezyk_okna.jak_osoba(t, "Please prepare the list of unpaid invoices for this month")  # noqa: E731
    o = oddawanie.razem(1, zalegle(*(f"Result {n}." for n in range(9))), en)
    assert "I couldn’t send them then: 9. The newest comes first.)" in o.tekst
    assert (
        "Older results, 4, are in the file “Earlier results.txt”." in o.tekst
        and o.pliki[0].name == "Earlier results.txt"
    )


def test_dogon_kasuje_pusta_wiadomosc_o_pracy():
    usuniete = []
    kanal = SimpleNamespace(pokaz_postep=lambda *_: "5", usun_postep=lambda m, nr: usuniete.append(nr))
    p = Postep(kanal, kanal_miejsce("1.1", "D1"), tik_s=None, znak_zycia_s=0)
    p.start()
    p.tik()
    p.zakoncz(Stan.ODPOWIEDZ)
    p.dogon()
    p.dogon()
    assert usuniete == ["5"]


@pytest.mark.parametrize(
    "kod,blad,moglo", [(200, "not_in_channel", False), (200, "internal_error", True), (503, "", True), (429, "", False)]
)
def test_odmowa_slacka_to_nie_cisza(kod, blad, moglo):
    e = Exception("slack")
    e.response = type("R", (dict,), {"status_code": kod})(error=blad)
    assert siec.moglo_dojsc(e) is moglo


# --- wynik, którego w miejscu prośby nie da się oddać -----------------------------------------------------------------
class Wyrzucony(Zrywany):
    """Kamila nie ma już na kanale C1. `prywatne`: czy rozmowa prywatna przyjmuje wiadomości."""

    def __init__(self, *bledy, prywatne=True):
        super().__init__(*bledy)
        self.prywatne, self.adresaci, self.w_watku = prywatne, [], []

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        raise Odmowa

    def rozmowa_prywatna(self, osoba):
        self.adresaci.append(osoba)
        return f"D-{osoba}"

    def napisz(self, rozmowa, tekst):
        if not self.prywatne:
            raise Odmowa
        return super().napisz(rozmowa, tekst)

    def wyslij_pliki(self, miejsce, pliki):
        if miejsce.rozmowa == "C1":
            return NieDoszly.z("Slack", "", nie_poszly=pliki)
        self.w_watku.append((miejsce.rozmowa, miejsce.watek))
        return super().wyslij_pliki(miejsce, pliki)


WYNIK = Odpowiedz("Zaległe: 3 faktury.", szkice=(7,), pliki=(Path("faktury.xlsx"),))


def na_kanale(k, kanal, wykonawca, tekst="policz faktury", prywatna=False, **pola):
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    m = kanal_miejsce("1.1", "D1" if prywatna else "C1")
    return k.dodaj(r, Zlecenie(m, "U_ANIA", tekst, [], prywatna, **pola), "1.1")


@pytest.fixture
def wlasciciel(monkeypatch):
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto == "slack:T1:U_ANIA")


def test_wyrzucony_z_kanalu_oddaje_wynik_prywatnie(kolejka, wlasciciel):  # noqa: F811
    kanal = Wyrzucony()
    wykonawca, razy = liczony(WYNIK)
    id_ = na_kanale(kolejka(), kanal, wykonawca)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    (tekst,) = kanal.teksty("D-U_ANIA")
    assert tekst == f"{oddawanie.INNA_DROGA_CO.format(co='policz faktury')}\n\nZaległe: 3 faktury."
    assert kanal.pliki == ["faktury.xlsx"] and kanal.karty == [7] and kanal.w_watku == [("D-U_ANIA", "900.77")]
    assert len(razy) == 1 and len(kanal.wyslane) == 1 and aplikacja.nieodebrane() == []


def test_bez_rozmowy_prywatnej_wynik_wlasciciela_jest_w_aplikacji(kolejka, wlasciciel):  # noqa: F811
    kanal = Wyrzucony(prywatne=False)
    id_ = na_kanale(kolejka(), kanal, lambda z: WYNIK)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    (w,) = aplikacja.nieodebrane()
    assert w["tekst"].endswith("tam, gdzie padła prośba.)\n\nZaległe: 3 faktury.") and w["tytul"] == "policz faktury"
    assert w["pliki"] == [Path("faktury.xlsx")] and w["szkice"] == (7,) and kanal.wyslane == []


def test_wynik_innej_osoby_nie_trafia_do_aplikacji_wlasciciela(kolejka, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: False)
    kanal = Wyrzucony(prywatne=False)
    id_ = na_kanale(kolejka(), kanal, lambda z: WYNIK)
    czekaj_az(lambda: stany()[id_] == "blad")
    assert aplikacja.nieodebrane() == [] and kanal.wyslane == []


def test_praca_za_zgoda_wlasciciela_wraca_do_proszacego(kolejka, wlasciciel):  # noqa: F811
    kanal = Wyrzucony()
    id_ = na_kanale(kolejka(), kanal, lambda z: "Gotowe.", od_innej="U_OLA")
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert [r for r, _ in kanal.wyslane] == ["D-U_OLA"] and set(kanal.adresaci) == {"U_OLA"}
    assert aplikacja.nieodebrane() == []


def test_rozmowa_prywatna_nie_przyjmuje_wiec_od_razu_aplikacja(kolejka, wlasciciel):  # noqa: F811
    kanal = Wyrzucony()
    id_ = na_kanale(kolejka(), kanal, lambda z: "Gotowe.", prywatna=True)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert len(aplikacja.nieodebrane()) == 1 and kanal.wyslane == [] and kanal.adresaci == []


def test_inna_droga_przezywa_brak_sieci_i_wylaczenie(kolejka, wlasciciel, monkeypatch):  # noqa: F811
    kanal = Wyrzucony(brak_sieci())
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0, 0, 0))
    k = kolejka()
    wykonawca, razy = liczony("Gotowe.")
    po_bledzie = oddawanie.Paczka.po_bledzie
    # Bez sieci w rozmowie prywatnej: czekamy z tą samą drogą, a nie uznajemy jej za straconą.
    monkeypatch.setattr(
        oddawanie.Paczka, "po_bledzie", lambda p, e: 3600 if po_bledzie(p, e) == 0 and p.droga else None
    )
    id_ = na_kanale(k, kanal, wykonawca)

    def paczka():
        with sesja() as s:
            return json.loads(s.get(ZlecenieWKolejce, id_).dane).get("oddaj") or {}

    czekaj_az(lambda: paczka().get("droga") == oddawanie.PRYWATNIE and kanal.proby == 1 and stany()[id_] == "oddaje")
    czekaj_az(lambda: paczka().get("proby") == 1)
    k.zatrzymaj()
    with sesja() as s:
        s.get(ZlecenieWKolejce, id_).nie_przed = datetime.now(UTC) - timedelta(seconds=1)
    nowy = Wyrzucony()
    k2 = kolejka(start=False)
    k2.zarejestruj(Rozmowa(nowy, wykonawca))
    k2.start()
    czekaj_az(lambda: stany()[id_] == "gotowe")
    (tekst,) = nowy.teksty("D-U_ANIA")
    assert tekst.startswith("(To odpowiedź na „policz faktury”.") and len(razy) == 1


def test_inna_droga_po_ciszy_uprzedza_o_powtorce_i_mowi_po_angielsku(kolejka, wlasciciel):  # noqa: F811
    kanal = Wyrzucony()
    kanal.odpisz = lambda *_a, **_k: (_ for _ in ()).throw(cisza())
    prosba = "Please prepare the list of unpaid invoices. Then sort them by the client name"
    id_ = na_kanale(kolejka(), kanal, lambda z: "Done.", tekst=prosba)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    (tekst,) = kanal.teksty("D-U_ANIA")
    assert tekst.startswith("(This is the answer to “Please prepare the list of unpaid invoices. Then")
    assert "You may be seeing this answer twice" in tekst and "couldn’t send it where" in tekst and "Jest" not in tekst


@pytest.mark.parametrize("aktywna,co", [(False, "To odpowiedź na „policz faktury”"), (True, "zadania „Faktury”")])
def test_stale_i_jednorazowe_zadanie_idzie_inna_droga_od_razu(kolejka, aktywna, co):  # noqa: F811
    id_ = na_kanale(kolejka(start=False), Wyrzucony(), lambda z: "Gotowe.")
    with sesja() as s:
        r = Rutyna(nazwa="Faktury", wlasciciel="U_ANIA", kanal="slack", zespol="T1", rozmowa="C1", tresc="r")
        r.pora, r.strefa, r.aktywna = "{}", "Europe/Warsaw", aktywna
        s.add(r)
        s.flush()
        s.get(ZlecenieWKolejce, id_).rutyna_id = r.id
    p = oddawanie.paczka(Odpowiedz("Gotowe."), "gotowe")
    assert kol.KolejkaZlecen._zmien_droge(id_, p) is True and p.droga == oddawanie.PRYWATNIE
    assert co in p.dopiski[0] and ("dokąd mam wysyłać" in p.dopiski[0]) is aktywna


@pytest.mark.parametrize("blad", [brak_sieci, cisza])
def test_popraw_na_karcie_rusza_choc_nota_nie_wyszla(kolejka, blad):  # noqa: F811
    """Karta jest już zamknięta, więc drugi raz kliknąć się nie da: praca musi ruszyć i oddać wynik po przerwie."""
    kanal, k = Zrywany(blad()), kolejka()
    wykonawca, razy = liczony("Poprawiony szkic gotowy.")
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.popraw(kanal_miejsce("1.1", "D1"), "U_ANIA", "Popraw szkic: krócej", "krócej", prywatna=True)
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.teksty("1.1") == ["Poprawiony szkic gotowy."] and len(razy) == 1


def test_popraw_gdzie_nie_wolno_pisac_nie_rusza_po_cichu(kolejka):  # noqa: F811
    kanal, k = Zrywany(Odmowa()), kolejka()
    wykonawca, razy = liczony("x")
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    with pytest.raises(Odmowa):
        r.popraw(kanal_miejsce("1.1", "D1"), "U_ANIA", "Popraw szkic: krócej", "krócej", prywatna=True)
    assert stany() == {} and razy == []
