"""Trwała kolejka zleceń: kilka naraz, po równo między osobami, restart w trakcie (openkamil.kolejka)."""

import json
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import kolejka as kol
from openkamil import po_tle
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Szkic, ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Rodzaj, Wpis, Zdarzenie, Zlecenie
from openkamil.sterowanie import Sterowanie


class Kanal:
    """Komunikator na niby: zapisuje, co Kamil napisał w którym wątku."""

    nazwa = "slack"

    def __init__(self):
        self.lock = threading.Lock()
        self.wyslane: list[tuple[str, str]] = []  # (wątek, tekst)
        self._nr = 0

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):  # noqa: ARG002
        with self.lock:
            self._nr += 1
            self.wyslane.append((miejsce.watek, tekst))
            return f"900.{self._nr}"

    def napisz(self, rozmowa, tekst):  # noqa: ARG002
        return None

    def znak_pracy(self, miejsce, wiadomosc, wlacz):  # noqa: ARG002
        return None

    def teksty(self, watek: str) -> list[str]:
        with self.lock:
            return [t for w, t in self.wyslane if w == watek]


def dm(ts: str, autor: str, tekst: str, rozmowa: str = "D1") -> Zdarzenie:
    return Zdarzenie("slack", "T1", rozmowa, ts, Rodzaj.WIADOMOSC, ts, autor=autor, tekst=tekst, prywatna=True)


def czekaj_az(warunek, czas: float = 5.0) -> None:
    koniec = time.monotonic() + czas
    while time.monotonic() < koniec:
        if warunek():
            return
        time.sleep(0.02)
    raise AssertionError("warunek nie spełnił się na czas")


def stany() -> dict[int, str]:
    with sesja() as s:
        return {w.id: w.stan for w in s.query(ZlecenieWKolejce).all()}


@pytest.fixture
def kolejka():
    migruj()
    utworzone: list[kol.KolejkaZlecen] = []

    def nowa(naraz: int = 2, start: bool = True) -> kol.KolejkaZlecen:
        k = kol.KolejkaZlecen(naraz=naraz)
        kol._ustaw(k)
        utworzone.append(k)
        if start:
            k.start()
        return k

    yield nowa
    for k in utworzone:
        k.zatrzymaj()
    # Praca w toku kończy się sama i zapisuje wynik po numerze. Bez czekania zapisałaby go następnemu testowi.
    koniec = time.monotonic() + 5
    while any(k.w_toku() for k in utworzone) and time.monotonic() < koniec:
        time.sleep(0.02)
    kol._ustaw(None)


def test_dwa_zlecenia_od_dwoch_osob_naraz(kolejka):
    k = kolejka(naraz=2)
    razem = threading.Barrier(2, timeout=5)  # przejdą tylko, gdy obie prace trwają w tej samej chwili
    zrobione: list[str] = []

    def wykonawca(z: Zlecenie) -> str:
        razem.wait()
        zrobione.append(z.zlecajacy)
        return f"Gotowe dla {z.zlecajacy}."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "policz faktury", rozmowa="D1"))
    r.przyjmij(dm("1.2", "U_BARTEK", "zrób listę klientów", rozmowa="D2"))
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])
    assert sorted(zrobione) == ["U_ANIA", "U_BARTEK"]
    assert "Gotowe dla U_ANIA." in kanal.teksty("1.1")
    assert "Gotowe dla U_BARTEK." in kanal.teksty("1.2")


def test_bez_wolnego_miejsca_czeka_i_mowi_o_kolejce(kolejka):
    kolejka(naraz=1)
    puszczaj = threading.Event()

    def wykonawca(z: Zlecenie) -> str:
        puszczaj.wait(5)
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    r.przyjmij(dm("2.1", "U_ANIA", "pierwsze"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(dm("2.2", "U_ANIA", "drugie"))
    time.sleep(0.2)
    assert sorted(stany().values()) == ["czeka", "pracuje"]
    assert kanal.teksty("2.2") == [kol.W_KOLEJCE.format(nr=1)]
    puszczaj.set()
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])


def _zapisane(k, watek: str) -> tuple[Zlecenie, int]:
    zl = Zlecenie(Miejsce("slack", "T1", "D1", watek), "U_ANIA", f"sprawa {watek}", [], prywatna=True)
    with sesja() as s:
        w = ZlecenieWKolejce(
            kanal="slack", zespol="T1", rozmowa="D1", watek=watek, wiadomosc=watek, zlecajacy="U_ANIA", dane="{}"
        )
        s.add(w)
        s.flush()
        return zl, w.id


def test_zlecenie_ktore_rusza_w_trakcie_liczenia_nie_mowi_ze_czeka(kolejka, monkeypatch):
    """Obciążony komputer: zlecenie rusza między odczytami i liczone dwa razy dawało „jest w kolejce jako nr 1”."""
    k, kanal = kolejka(naraz=2, start=False), Kanal()
    _, pierwsze = _zapisane(k, "1.1")
    zl, drugie = _zapisane(k, "1.2")
    monkeypatch.setattr(kol.KolejkaZlecen, "dziala", True)
    with sesja() as s:
        s.get(ZlecenieWKolejce, pierwsze).stan = kol.PRACUJE
    k._w_toku[pierwsze] = object()
    prawdziwa = kol.sesja

    @contextmanager
    def sesja_i_start():
        with prawdziwa() as s:
            yield s
        with prawdziwa() as s:
            s.get(ZlecenieWKolejce, drugie).stan = kol.PRACUJE
        k._w_toku[drugie] = object()

    monkeypatch.setattr(kol, "sesja", sesja_i_start)
    k._zapowiedz_kolejke(drugie, Rozmowa(kanal, lambda z: "ok"), zl)
    k._w_toku.clear()
    assert kanal.wyslane == []


def test_odlozone_na_pozniej_nie_zajmuje_miejsca_w_kolejce(kolejka, monkeypatch):
    k, kanal = kolejka(naraz=1, start=False), Kanal()
    _, odlozone = _zapisane(k, "1.1")
    zl, nowe = _zapisane(k, "1.2")
    monkeypatch.setattr(kol.KolejkaZlecen, "dziala", True)
    with sesja() as s:
        s.get(ZlecenieWKolejce, odlozone).nie_przed = kol._teraz() + timedelta(hours=3)
    k._zapowiedz_kolejke(nowe, Rozmowa(kanal, lambda z: "ok"), zl)
    assert kanal.wyslane == []


def test_po_rowno_miedzy_osobami(kolejka):
    """Ania wrzuca trzy zlecenia, potem Bartek jedno: Bartek nie czeka na całą kolejkę Ani."""
    k = kolejka(naraz=2, start=False)
    kolejnosc: list[str] = []

    def wykonawca(z: Zlecenie) -> str:
        kolejnosc.append(z.tekst)
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    # Kolejka jeszcze nie rusza: zlecenia trafiają prosto do bazy (jak po restarcie).
    for i, ts in enumerate(("3.1", "3.2", "3.3")):
        k.dodaj(r, Zlecenie(kanal_miejsce(ts, "D1"), "U_ANIA", f"ania {i}", [], True), ts)
    k.dodaj(r, Zlecenie(kanal_miejsce("3.4", "D2"), "U_BARTEK", "bartek", [], True), "3.4")
    # Ania ma już jedno w toku: następne miejsce dostaje Bartek.
    k._w_toku[999] = "U_ANIA"
    k._rozdziel()
    czekaj_az(lambda: kolejnosc == ["bartek"])


def kanal_miejsce(ts: str, rozmowa: str):
    from openkamil.rozmowa.model import Miejsce

    return Miejsce("slack", "T1", rozmowa, ts)


def test_zapis_i_odczyt_zlecenia():
    from pathlib import Path

    from openkamil import pytania

    zl = Zlecenie(
        kanal_miejsce("4.1", "C1"),
        "U_ANIA",
        "zrób raport",
        [Wpis("4.0", "U_ANIA", "wcześniej", reakcje={"eyes": {"U_B", "U_A"}})],
        False,
        zalaczniki=Path("/tmp/x"),  # noqa: S108
        uwagi=("plik a.pdf nie otworzył się",),
        gotowe=(Path(__file__),),  # wynik zadania w tle ma dojść do wątku także przez kolejkę
        wznowienie=pytania.Wznowienie("claude", "sesja-1", Path("/tmp/k"), "konto"),  # noqa: S108
    )
    w = ZlecenieWKolejce(kanal="slack", zespol="T1", rozmowa="C1", watek="4.1", zlecajacy="U_ANIA")
    w.dane = kol.zapisz(zl, "4.1")
    odczytane, wiadomosc = kol.odczytaj(w)
    assert wiadomosc == "4.1"
    assert odczytane == replace(zl, slowa="zrób raport")  # kolejka zapisuje wprost, co napisał sam człowiek
    assert odczytane.historia[0].reakcje == {"eyes": {"U_A", "U_B"}}
    assert odczytane.wznowienie == zl.wznowienie


def test_restart_w_trakcie_zaczyna_jeszcze_raz(kolejka):
    """Proces padł, gdy zlecenie pracowało: po starcie rusza jeszcze raz i Kamil mówi o tym w wątku."""
    k1 = kolejka(naraz=2, start=False)
    kanal = Kanal()
    widzial: list[Zlecenie] = []
    r1 = Rozmowa(kanal, lambda z: "nie dojdzie")
    id_ = k1.dodaj(r1, Zlecenie(kanal_miejsce("5.1", "D1"), "U_ANIA", "policz faktury", [], True), "5.1")
    assert k1._zajmij(id_)  # pracuje… i wtedy aplikacja się wyłącza

    def wykonawca(z: Zlecenie) -> str:
        widzial.append(z)
        return "Policzone: 12 faktur."

    k2 = kolejka(naraz=2, start=False)  # nowy proces: pusta pamięć, ta sama baza
    k2.zarejestruj(Rozmowa(kanal, wykonawca))
    k2.start()
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("5.1")[0] == kol.PO_RESTARCIE
    assert "Policzone: 12 faktur." in kanal.teksty("5.1")
    z = widzial[0]
    assert z.tekst == "policz faktury"  # słowa osoby bez dopisku (zgoda liczy się tylko z nich)
    assert z.nota == kol.NOTA_PO_RESTARCIE
    with sesja() as s:
        assert s.get(ZlecenieWKolejce, id_).proby == 2


def test_restart_po_przygotowaniu_szkicu_nie_powtarza(kolejka):
    k1 = kolejka(naraz=2, start=False)
    kanal = Kanal()
    r1 = Rozmowa(kanal, lambda z: "nie dojdzie")
    id_ = k1.dodaj(r1, Zlecenie(kanal_miejsce("6.1", "D1"), "U_ANIA", "wyślij ofertę", [], True), "6.1")
    assert k1._zajmij(id_)
    with sesja() as s:
        s.add(
            Szkic(
                kto="slack:T1:U_ANIA",
                osoba="slack:T1:U_ANIA",
                narzedzie="slack_wyslij",
                argumenty="{}",
                tytul="Oferta",
                podglad="…",
                stan="czeka",
                kanal="slack",
                rozmowa="D1",
                watek="6.1",
                utworzono=datetime.now(UTC),
            )
        )
    wykonane: list[Zlecenie] = []
    k2 = kolejka(naraz=2, start=False)
    k2.zarejestruj(Rozmowa(kanal, lambda z: wykonane.append(z) or "x"))
    k2.start()
    czekaj_az(lambda: kanal.teksty("6.1") == [kol.PRZERWANE_SZKIC])
    time.sleep(0.3)
    assert stany()[id_] == "przerwane"
    assert wykonane == []
    assert kanal.teksty("6.1") == [kol.PRZERWANE_SZKIC]  # raz, nie co sekundę


def test_po_trzech_probach_poddaje_sie(kolejka):
    k1 = kolejka(naraz=2, start=False)
    kanal = Kanal()
    id_ = k1.dodaj(Rozmowa(kanal), Zlecenie(kanal_miejsce("7.1", "D1"), "U_ANIA", "x", [], True), "7.1")
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        w.stan, w.proby, w.zaczeto = "pracuje", kol.MAX_PROB, datetime.now(UTC)
    k2 = kolejka(naraz=2, start=False)
    k2.zarejestruj(Rozmowa(kanal, lambda z: "nie powinno ruszyć"))
    k2.start()
    czekaj_az(lambda: kanal.teksty("7.1") == [kol.PRZERWANE_PROBY])
    assert stany()[id_] == "przerwane"


def test_czeka_na_komunikator_po_restarcie(kolejka):
    """Zlecenie z bazy rusza dopiero, gdy jego komunikator jest podłączony."""
    k1 = kolejka(naraz=2, start=False)
    kanal = Kanal()
    id_ = k1.dodaj(Rozmowa(kanal), Zlecenie(kanal_miejsce("8.1", "D1"), "U_ANIA", "x", [], True), "8.1")
    k2 = kolejka(naraz=2)
    time.sleep(0.3)
    assert stany()[id_] == "czeka"
    k2.zarejestruj(Rozmowa(kanal, lambda z: "Zrobione."))
    czekaj_az(lambda: stany()[id_] == "gotowe")


def test_bez_kolejki_rozmowa_dziala_jak_dawniej():
    migruj()
    assert kol.aktywna() is None
    kanal = Kanal()
    r = Rozmowa(kanal, lambda z: "Gotowe.", uruchom=lambda f: f())
    r.przyjmij(dm("9.1", "U_ANIA", "zrób to"))
    assert "Gotowe." in kanal.teksty("9.1")
    assert stany() == {}


def test_limit_maszyny(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_ZLECENIA_NARAZ", "3")
    assert kol.limit_maszyny() == 3
    monkeypatch.setenv("OPENKAMIL_ZLECENIA_NARAZ", "99")
    assert kol.limit_maszyny() == 8
    monkeypatch.delenv("OPENKAMIL_ZLECENIA_NARAZ")
    assert kol.limit_maszyny() in (2, 3, 4)


def test_dane_w_bazie_bez_funkcji():
    zl = Zlecenie(kanal_miejsce("10.1", "D1"), "U_ANIA", "x", [], True, postep=lambda t: None)
    d = json.loads(kol.zapisz(zl, "10.1"))
    assert "postep" not in d


def _z_programem_w_tle(kolejka, watek: str, koniec):
    """Zlecenie, które uruchomiło program w tle i odpowiedziało „dam znać”. `koniec(w_tle)`: co dalej z programem."""
    k = kolejka()
    kanal = Kanal()
    kanal.pliki = []
    kanal.wyslij_pliki = lambda _m, pliki, _kto=None: kanal.pliki.extend(p.name for p in pliki)
    widzial: list[Zlecenie] = []

    def wykonawca(z: Zlecenie) -> str:
        widzial.append(z)
        if len(widzial) == 1:
            koniec(z.w_tle.zapowiedz("pobieranie cenników"))
            return "Pobieram, dam znać w tym wątku."
        return "Cenniki pobrane."

    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm(watek, "U_ANIA", "pobierz cenniki"))
    czekaj_az(lambda: "Pobieram, dam znać w tym wątku." in kanal.teksty(watek))
    czekaj_az(lambda: "pracuje" not in stany().values())
    return k, kanal, r, widzial


def test_zadanie_w_tle_po_zwyklym_koncu_oddaje_pliki_i_zdejmuje_powrot(kolejka, tmp_path):
    wroc = []
    k, kanal, _, widzial = _z_programem_w_tle(kolejka, "20.1", wroc.append)
    assert sorted(stany().values()) == ["gotowe", po_tle.W_TLE]
    assert k.lista() == []  # program to nie zlecenie w toku: nowa wiadomość osoby nie dopisuje się do niego
    (plik := tmp_path / "cenniki.xlsx").write_text("x")
    wroc[0]("Zadanie w tle skończone.", (plik,), tmp_path)
    czekaj_az(lambda: "Cenniki pobrane." in kanal.teksty("20.1"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe", "gotowe"])
    assert kanal.pliki == ["cenniki.xlsx"]
    assert widzial[1].wlasne == "pobierz cenniki"


def test_zadanie_w_tle_przerwane_restartem_wraca_do_watku(kolejka):
    """Kamil obiecał „dam znać w tym wątku”, a program zgasł razem z aplikacją."""
    k, kanal, r, widzial = _z_programem_w_tle(kolejka, "21.1", lambda _: None)
    k.zatrzymaj()
    po_tle._trwa.clear()  # nowy proces: programu już nie ma
    k2 = kolejka(start=False)
    k2.zarejestruj(r)
    k2.start()
    czekaj_az(lambda: "Cenniki pobrane." in kanal.teksty("21.1"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe", "gotowe"])
    z = widzial[1]
    assert "pobieranie cenników" in z.tekst and "przerwało ponowne uruchomienie" in z.tekst
    assert z.wlasne == "pobierz cenniki"  # do zgody dalej liczą się tylko słowa osoby
    assert "Pobieram, dam znać w tym wątku." in [w.tekst for w in z.historia]


def test_program_w_tle_ktory_kladzie_aplikacje_nie_rusza_bez_konca(kolejka):
    k, _, _, _ = _z_programem_w_tle(kolejka, "22.1", lambda _: None)
    k.zatrzymaj()
    po_tle._trwa.clear()
    for ile in range(1, kol.MAX_PROB + 1):
        with sesja() as s:
            w = s.query(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id.desc()).first()
            w.stan = po_tle.W_TLE
            nr = w.id
        kolejka(start=False).podnies_po_restarcie()
        assert stany()[nr] == ("przerwane" if ile == kol.MAX_PROB else "czeka")


def test_program_z_przerwanego_zlecenia_nie_wraca_drugi_raz(kolejka):
    """Zlecenie przerwane razem ze swoim programem rusza jeszcze raz samo, więc osobny powrót by je zdublował."""
    k1 = kolejka(start=False)
    r = Rozmowa(Kanal(), lambda z: "nie dojdzie")
    id_ = k1.dodaj(r, Zlecenie(kanal_miejsce("23.1", "D1"), "U_ANIA", "pobierz cenniki", [], True), "23.1")
    assert k1._zajmij(id_)
    with sesja() as s:
        zl, _ = kol.odczytaj(s.get(ZlecenieWKolejce, id_))
    po_tle.PoTle(r, replace(zl, sterowanie=Sterowanie(id_))).zapowiedz("pobieranie")
    po_tle._trwa.clear()
    kolejka(start=False).podnies_po_restarcie()
    assert stany() == {id_: "czeka"}


def test_program_ktory_nie_ruszyl_nie_zostawia_powrotu(kolejka):
    _z_programem_w_tle(kolejka, "24.1", lambda wroc: wroc.odwolaj())
    assert list(stany().values()) == ["gotowe"]
