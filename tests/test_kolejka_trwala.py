"""Trwała kolejka zleceń: kilka naraz, po równo między osobami, restart w trakcie (openkamil.kolejka)."""

import json
import os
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
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Rodzaj, Wpis, Zdarzenie, Zlecenie
from openkamil.rozmowa.postep import Stan
from openkamil.sterowanie import Sterowanie


class Kanal:
    """Komunikator na niby: zapisuje, co Kamil napisał w którym wątku."""

    nazwa = "slack"

    def __init__(self):
        self.lock = threading.Lock()
        self.wyslane: list[tuple[str, str]] = []  # (wątek, tekst)
        self.znaki: list[tuple[str, bool]] = []  # (wiadomość, włączony?) w kolejności
        self._nr = 0

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):  # noqa: ARG002
        with self.lock:
            self._nr += 1
            self.wyslane.append((miejsce.watek, tekst))
            return f"900.{self._nr}"

    def napisz(self, rozmowa, tekst):  # noqa: ARG002
        return None

    def znak_pracy(self, miejsce, wiadomosc, wlacz):  # noqa: ARG002
        with self.lock:
            self.znaki.append((wiadomosc, wlacz))

    def znak(self, wiadomosc: str) -> list[bool]:
        with self.lock:
            return [w for m, w in self.znaki if m == wiadomosc]

    def teksty(self, watek: str) -> list[str]:
        with self.lock:
            return [t for w, t in self.wyslane if w == watek]


def dm(ts: str, autor: str, tekst: str, rozmowa: str = "D1") -> Zdarzenie:
    return Zdarzenie("slack", "T1", rozmowa, ts, Rodzaj.WIADOMOSC, ts, autor=autor, tekst=tekst, prywatna=True)


def czekaj_az(warunek, czas: float = 20.0) -> None:
    """Limit jest dla zawieszonej pracy, nie dla wolnej maszyny. Po nim test mówi, na czym stanęła kolejka."""
    koniec = time.monotonic() + czas
    while time.monotonic() < koniec:
        if warunek():
            return
        time.sleep(0.02)
    with sesja() as s:
        kolejka = [(w.id, w.stan, w.nie_przed, w.blad) for w in s.query(ZlecenieWKolejce).all()]
    raise AssertionError(f"warunek nie spełnił się na czas; w kolejce: {kolejka}")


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
    assert kanal.teksty("5.1") == ["Policzone: 12 faktur."]  # sam wynik, bez słowa o uruchomieniu
    z = widzial[0]
    assert z.tekst == "policz faktury"  # słowa osoby bez dopisku (zgoda liczy się tylko z nich)
    assert z.nota == kol.NOTA_PO_RESTARCIE
    with sesja() as s:
        assert s.get(ZlecenieWKolejce, id_).proby == 2


class KanalZPostepem(Kanal):
    def __init__(self):
        super().__init__()
        self.postepy: list = []  # (numer wiadomości, widok)

    def pokaz_postep(self, miejsce, widok, nr):  # noqa: ARG002
        with self.lock:
            nr = nr or f"500.{len({x for x, _ in self.postepy}) + 2}"
            self.postepy.append((nr, widok))
            return nr


def test_po_restarcie_dalszy_ciag_pisze_w_tej_samej_wiadomosci_o_pracy(kolejka):
    k1 = kolejka(naraz=2, start=False)
    kanal = KanalZPostepem()
    r1 = Rozmowa(kanal, lambda z: "nie dojdzie")
    id_ = k1.dodaj(r1, Zlecenie(kanal_miejsce("5.9", "D1"), "U_ANIA", "zbierz dane", [], True), "5.9")
    assert k1._zajmij(id_)
    # 21 minut pracy i żywa wiadomość: tyle zostaje po programie, który zniknął.
    kol.zapisz_postep(id_, {"nr": "500.1", "s": 1260, "linie": ["Zbieram dane."], "zywa": True})
    w_trakcie: list[dict] = []

    def wykonawca(z: Zlecenie) -> str:
        z.zaczynam()
        z.postep("Dokańczam.")
        w_trakcie.append(kol.postep_zapisany(id_))
        return "Gotowe."

    k2 = kolejka(naraz=2, start=False)
    k2.zarejestruj(Rozmowa(kanal, wykonawca))
    k2.start()
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert {nr for nr, _ in kanal.postepy} == {"500.1"}  # żadnej drugiej wiadomości obok
    koniec = kanal.postepy[-1][1]
    assert (koniec.stan, koniec.zatrzymaj, koniec.linie) == (Stan.ODPOWIEDZ, None, ("Zbieram dane.", "Dokańczam."))
    assert koniec.minuty == 21  # od początku zlecenia, nie od restartu
    assert w_trakcie[0]["zywa"] is True and w_trakcie[0]["nr"] == "500.1"
    assert kol.postep_zapisany(id_)["zywa"] is False


def test_zlecenie_po_innej_pracy_czeka_na_nia_takze_po_restarcie(kolejka):
    """Program zniknął w chwili oddawania wyniku: tamta praca wraca od nowa, a wiadomość, która na nią czekała, nie
    rusza obok niej."""
    k1 = kolejka(naraz=2, start=False)
    kanal = Kanal()
    r1 = Rozmowa(kanal, lambda z: "nie dojdzie")
    pierwsze = k1.dodaj(r1, Zlecenie(kanal_miejsce("5.1", "D1"), "U_ANIA", "zrób cennik", [], True), "5.1")
    assert k1._zajmij(pierwsze)
    drugie = k1.dodaj(r1, Zlecenie(kanal_miejsce("5.2", "D1"), "U_ANIA", "?", [], True), "5.2", po=[pierwsze])
    puscic, ruszyly = threading.Event(), []

    def wykonawca(z: Zlecenie) -> str:
        ruszyly.append(z.tekst)
        if z.tekst == "zrób cennik":
            assert puscic.wait(10)
        return "Gotowe."

    k2 = kolejka(naraz=2, start=False)
    k2.zarejestruj(Rozmowa(kanal, wykonawca))
    k2.start()
    czekaj_az(lambda: ruszyly)
    time.sleep(2 * kol.TIK + 0.2)
    assert ruszyly == ["zrób cennik"]
    puscic.set()
    czekaj_az(lambda: stany()[drugie] == "gotowe")
    assert ruszyly == ["zrób cennik", "?"]


def test_dopisek_w_chwili_puszczania_po_innej_pracy_nie_ginie(kolejka, monkeypatch):
    k = kolejka(naraz=2, start=False)
    r = Rozmowa(Kanal(), lambda z: "nie dojdzie")
    id_ = k.dodaj(r, Zlecenie(kanal_miejsce("5.3", "D1"), "U_ANIA", "zrób cennik", [], True), "5.3", po=[999])
    zmien, dopisane = k._zmien_czekajace, []

    def z_dopiskiem(nr, zmiana, **pola):
        def po_odczycie(d):
            if not dopisane:  # osoba pisze między odczytem a zapisem
                dopisane.append(k.dopisz(nr, "z VAT"))
            zmiana(d)

        return zmien(nr, po_odczycie, **pola)

    monkeypatch.setattr(k, "_zmien_czekajace", z_dopiskiem)
    k._pusc_po_pracach()  # przegrywa z dopiskiem
    k._pusc_po_pracach()
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        d = json.loads(w.dane)
        assert w.nie_przed is None and kol.PO_PRACACH not in d
    assert dopisane == [""] and "z VAT" in d["tekst"]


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
                stan="zatwierdzony",  # już wykonywana: nie wiadomo, czy wyszła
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

    def wykonawca(z: Zlecenie) -> str | Odpowiedz:
        widzial.append(z)
        if len(widzial) == 1:
            koniec(z.w_tle.zapowiedz("pobieranie cenników"))
            return "Pobieram, dam znać w tym wątku."
        return Odpowiedz("Cenniki pobrane.", pliki=z.gotowe)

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


def test_nowy_program_z_numerem_po_zatrzymanym_oddaje_wynik(kolejka, tmp_path):
    """Zatrzymany program zwalnia swój wiersz, a SQLite daje jego numer następnemu. Wynik tego następnego ginął."""
    wroc = []

    def koniec(pierwszy):
        po_tle.zatrzymaj([pierwszy._wiersz])
        pierwszy("Zadanie w tle skończone.", (), tmp_path)  # zatrzymany: nic nie oddaje i zwalnia wiersz
        wroc.append(drugi := pierwszy.zapowiedz("pobieranie cenników"))
        if not os.environ.get("OPENKAMIL_TEST_BAZA_URL"):  # Postgres zawsze daje nowy numer, a wynik ma dojść tak samo
            assert drugi._wiersz == pierwszy._wiersz

    _, kanal, _, _ = _z_programem_w_tle(kolejka, "20.7", koniec)
    wroc[0]("Zadanie w tle skończone.", (), tmp_path)
    czekaj_az(lambda: "Cenniki pobrane." in kanal.teksty("20.7"))


def test_po_restarcie_zlecenie_wie_ze_jego_program_w_tle_juz_sie_skonczyl(kolejka, tmp_path):
    """Program skończył się, model dostał o tym wiadomość, a potem aplikacja zniknęła: wznowione zlecenie puszczało
    program drugi raz (przy wysyłce poszłaby dwa razy)."""
    k = kolejka()
    kanal = Kanal()
    trzymaj = threading.Event()
    wroc: list = []
    sterowania: list[Sterowanie] = []
    widzial: list[Zlecenie] = []

    def wykonawca(z: Zlecenie) -> str:
        widzial.append(z)
        if len(widzial) == 1:
            wroc.append(z.w_tle.zapowiedz("pobieranie cenników"))
            sterowania.append(z.sterowanie)
            trzymaj.wait(10)  # praca trwa dalej obok programu
        return "Cenniki pobrane."

    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("24.1", "U_ANIA", "pobierz cenniki i zrób zestawienie"))
    czekaj_az(lambda: bool(wroc))
    wroc[0]("Zadanie w tle skończone.", (), tmp_path)
    assert len(sterowania[0].odbierz_zawiadomienia()) == 1  # model dostał to z wynikiem narzędzia
    assert len(stany()) == 1 and len(widzial) == 1  # pracujące zlecenie: żadnego nowego
    k.zatrzymaj()  # aplikacja znika w trakcie pierwszej pracy
    k2 = kolejka(start=False)
    k2.zarejestruj(r)
    k2.start()
    try:
        czekaj_az(lambda: len(widzial) == 2)
        assert "„pobieranie cenników”" in widzial[1].nota and "Nie uruchamiaj ich drugi raz" in widzial[1].nota
        assert kol.NOTA_PO_RESTARCIE in widzial[1].nota
        czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    finally:
        trzymaj.set()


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


def _trzy_programy(kolejka, watek: str, trzymaj: threading.Event | None = None):
    """Zlecenie z trzema programami w tle. Z `trzymaj` pracuje dalej, aż ktoś je puści; bez niego od razu kończy."""
    k = kolejka()
    kanal = Kanal()
    kanal.pliki = []
    kanal.wyslij_pliki = lambda _m, pliki, _kto=None: kanal.pliki.extend(p.name for p in pliki)
    widzial: list[Zlecenie] = []
    wroc: list = []

    def wykonawca(z: Zlecenie) -> str | Odpowiedz:
        widzial.append(z)
        if len(widzial) > 1:
            return Odpowiedz("Arkusz gotowy.", pliki=z.gotowe)
        wroc.extend(z.w_tle.zapowiedz(f"część {i}") for i in (1, 2, 3))
        if trzymaj is not None:
            trzymaj.wait(10)
            return "Wszystko policzone."
        return "Liczę, dam znać w tym wątku."

    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm(watek, "U_ANIA", "policz paragony i zrób arkusz"))
    czekaj_az(lambda: len(wroc) == 3)
    if trzymaj is None:
        czekaj_az(lambda: "pracuje" not in stany().values())
    return k, kanal, r, widzial, wroc


def _skoncz(wroc, tmp_path, i: int) -> None:
    (katalog := tmp_path / f"w{i}").mkdir()
    (plik := katalog / f"czesc{i}.csv").write_text(str(i))
    wroc[i - 1](f"Program „część {i}” skończony.", (plik,), katalog)


def test_programy_skonczonego_zlecenia_wracaja_jednym(kolejka, tmp_path):
    _, kanal, _, widzial, wroc = _trzy_programy(kolejka, "30.1")
    for i in (1, 2):
        _skoncz(wroc, tmp_path, i)
    assert sorted(stany().values()) == ["gotowe", *[po_tle.W_TLE] * 3] and len(widzial) == 1
    _skoncz(wroc, tmp_path, 3)
    czekaj_az(lambda: "Arkusz gotowy." in kanal.teksty("30.1"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe", "gotowe"])
    assert len(widzial) == 2 and sorted(kanal.pliki) == ["czesc1.csv", "czesc2.csv", "czesc3.csv"]
    tekst = widzial[1].tekst
    assert all(f"„część {i}” skończony" in tekst for i in (1, 2, 3)) and "dostała już od Ciebie" in tekst


def test_programy_pracujacego_zlecenia_nie_zakladaja_nowego(kolejka, tmp_path):
    trzymaj = threading.Event()
    _, kanal, _, widzial, wroc = _trzy_programy(kolejka, "31.1", trzymaj)
    st = widzial[0].sterowanie
    for i in (1, 2, 3):
        _skoncz(wroc, tmp_path, i)
    assert len(stany()) == 4  # zlecenie i trzy powroty, które jeszcze nie doszły do modelu
    noty = st.odbierz_zawiadomienia()
    assert len(noty) == 3 and "„część 2”" in noty[1]
    assert list(stany().values()) == ["pracuje"]
    trzymaj.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert len(widzial) == 1 and kanal.teksty("31.1")[-1] == "Wszystko policzone."


@pytest.mark.parametrize("odlozone", [False, True])
def test_programy_o_ktorych_model_nie_uslyszal_ida_do_jednego_zlecenia(kolejka, tmp_path, odlozone):
    """Skończyły się, gdy zlecenie pracowało, a ono nie przeczytało wiadomości: po końcu rusza jedno. Gdy zlecenie
    odłożył limit konta, nie rusza żadne nowe, bo to samo wróci i dostanie wyniki."""
    trzymaj = threading.Event()
    _, kanal, _, widzial, wroc = _trzy_programy(kolejka, "33.1", trzymaj)
    for i in (1, 2, 3):
        _skoncz(wroc, tmp_path, i)
    if odlozone:
        widzial[0].sterowanie.odloz(time.time() + 3600)
    trzymaj.set()
    if odlozone:
        czekaj_az(lambda: list(stany().values()) == ["czeka"])
        assert len(widzial) == 1
    else:
        czekaj_az(lambda: "Arkusz gotowy." in kanal.teksty("33.1"))
        czekaj_az(lambda: list(stany().values()) == ["gotowe", "gotowe"])
        assert len(widzial) == 2 and len(kanal.pliki) == 3


def test_restart_z_trzema_zakonczonymi_programami(kolejka, tmp_path):
    """Trzy programy skończyły się, a model nie zdążył o nich przeczytać: po restarcie rusza tylko to zlecenie."""
    trzymaj = threading.Event()
    k, kanal, r, widzial, wroc = _trzy_programy(kolejka, "32.1", trzymaj)
    for i in (1, 2, 3):
        _skoncz(wroc, tmp_path, i)
    k.zatrzymaj()
    po_tle._trwa.clear()
    k2 = kolejka(start=False)
    k2.zarejestruj(r)
    k2.start()
    try:
        czekaj_az(lambda: "Arkusz gotowy." in kanal.teksty("32.1"))
        czekaj_az(lambda: list(stany().values()) == ["gotowe"])
        assert len(widzial) == 2 and sorted(kanal.pliki) == ["czesc1.csv", "czesc2.csv", "czesc3.csv"]
        assert all(f"„część {i}” skończony" in widzial[1].nota for i in (1, 2, 3))
        assert not [t for t in kanal.teksty("32.1") if "uruchomi" in t]
    finally:
        trzymaj.set()


def test_restart_po_zleceniu_dwa_skonczone_i_trzeci_przerwany_to_jedno_zlecenie(kolejka, tmp_path):
    k, kanal, r, widzial, wroc = _trzy_programy(kolejka, "33.1")
    for i in (1, 2):
        _skoncz(wroc, tmp_path, i)
    k.zatrzymaj()
    po_tle._trwa.clear()
    k2 = kolejka(start=False)
    k2.zarejestruj(r)
    k2.start()
    czekaj_az(lambda: "Arkusz gotowy." in kanal.teksty("33.1"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe", "gotowe"])
    z = widzial[1]
    assert len(widzial) == 2 and "„część 3”" in z.tekst and "przerwało ponowne uruchomienie" in z.tekst
    assert "„część 1” skończony" in z.tekst and "„część 2” skończony" in z.tekst
    assert z.wlasne == "policz paragony i zrób arkusz"


def test_zatrzymaj_wszystko_w_watku_tylko_tej_osoby(kolejka, tmp_path):
    k, kanal, r, widzial, wroc = _trzy_programy(kolejka, "34.1")
    _skoncz(wroc, tmp_path, 1)
    obcy = kolejka(start=False).dodaj(
        r, Zlecenie(kanal_miejsce("34.1", "D1"), "U_OLA", "moje", [], True), "34.1", wstrzymane_na=60
    )
    zatrzymane = k.zatrzymaj_w_watku(widzial[0].miejsce, "U_ANIA")
    assert len(zatrzymane) == 3 and all("program w tle" in x for x in zatrzymane)
    assert stany()[obcy] == "czeka" and po_tle.W_TLE not in stany().values()
    _skoncz(wroc, tmp_path, 2)  # zatrzymany program nic już nie oddaje
    assert len(widzial) == 1


def test_inne_watki_tej_osoby_w_tej_rozmowie(kolejka, tmp_path):
    k, kanal, r, widzial, wroc = _trzy_programy(kolejka, "35.1")
    m = widzial[0].miejsce
    czeka = kolejka(start=False)
    czeka.dodaj(r, Zlecenie(replace(m, watek="35.2"), "U_ANIA", "raport", [], True), "35.2", wstrzymane_na=60)
    czeka.dodaj(r, Zlecenie(replace(m, watek="35.3"), "U_OLA", "cudze", [], True), "35.3", wstrzymane_na=60)
    czeka.dodaj(
        r,
        Zlecenie(replace(m, watek="35.4", rozmowa="C_INNA"), "U_ANIA", "gdzie indziej", [], True),
        "35.4",
        wstrzymane_na=60,
    )
    assert k.inne_watki(m, "U_ANIA") == [("35.2", "raport")]
    obok = k.inne_watki(replace(m, watek="35.9"), "U_ANIA")
    assert [w for w, _ in obok] == ["35.1", "35.2"]  # także program w tle zakończonego zlecenia
    assert k.zatrzymaj_w_watku(replace(m, watek="35.2"), "U_ANIA") == ["zlecenie „raport”"]
    assert k.inne_watki(m, "U_ANIA") == []
