"""Rutyny o stałej porze (openkamil.rutyny): zegar na przyspieszonym czasie, warunek bez modelu AI, Wstrzymaj,
restart, nadrabianie po uśpieniu i alarm po porażkach."""

import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from openkamil import kolejka as kol
from openkamil import rutyny
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa, spoznienie
from openkamil.rozmowa.model import Odpowiedz, Zlecenie
from openkamil.rutyny import harmonogram as har
from openkamil.rutyny import pora as modul_pory
from openkamil.rutyny.pora import CODZIENNIE, Pora, rozpoznaj
from tests.test_kolejka_trwala import Kanal, czekaj_az

WARSZAWA = "Europe/Warsaw"
DM = rutyny.Gdzie("slack", "T1", "D1", True)
KANAL_C = rutyny.Gdzie("slack", "T1", "C1", False)
START = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)  # 8:00 w Warszawie


class KanalZRozmowa(Kanal):
    """Komunikator na niby, który zapisuje też nowe wiadomości poza wątkiem (wyniki rutyn, alarmy)."""

    def __init__(self):
        super().__init__()
        self.nowe: list[tuple[str, str]] = []  # (rozmowa, tekst)

    def napisz(self, rozmowa, tekst):
        with self.lock:
            self._nr += 1
            self.nowe.append((rozmowa, tekst))
            return f"700.{self._nr}"

    def w_rozmowie(self, rozmowa: str) -> list[str]:
        with self.lock:
            return [t for r, t in self.nowe if r == rozmowa]


class Wykonawca:
    def __init__(self, odpowiedz: str | Exception = "Raport: 3 nowe faktury."):
        self.odpowiedz = odpowiedz
        self.zlecenia: list[Zlecenie] = []
        self.lock = threading.Lock()

    def __call__(self, zl: Zlecenie) -> str | Odpowiedz:
        with self.lock:
            self.zlecenia.append(zl)
        if isinstance(self.odpowiedz, Exception):
            raise self.odpowiedz
        return self.odpowiedz


class Zegar:
    def __init__(self, teraz: datetime = START):
        self.teraz = teraz

    def __call__(self) -> datetime:
        return self.teraz


@pytest.fixture
def swiat():
    """Kolejka zleceń, komunikator na niby i zegar rutyn na przyspieszonym czasie."""
    migruj()
    kolejki: list[kol.KolejkaZlecen] = []

    class Swiat:
        def __init__(self):
            self.zegar = Zegar()
            self.kanal = KanalZRozmowa()
            self.wykonawca = Wykonawca()
            self.uruchom()

        def uruchom(self) -> None:
            """Start (albo restart) aplikacji: nowa kolejka, nowy rdzeń rozmowy i nowy zegar rutyn."""
            for k in kolejki:
                k.zatrzymaj()
                # Po prawdziwym restarcie stary program nie istnieje; tu jego wątek mógłby oddać wynik drugi raz.
                czekaj_az(lambda k=k: not k._oddaje)
            self.k = kol.KolejkaZlecen(naraz=2)
            kol._ustaw(self.k)
            kolejki.append(self.k)
            self.k.start()
            self.rozmowa = Rozmowa(self.kanal, self.wykonawca)
            self.k.zarejestruj(self.rozmowa)
            self.h = har.Harmonogram(kolejka=self.k, teraz=self.zegar)

        def krok(self) -> int:
            n = self.h.krok()
            if n:
                self.spokoj()
            return n

        def spokoj(self) -> None:
            def gotowe() -> bool:
                with sesja() as s:
                    czeka = (
                        s.query(ZlecenieWKolejce)
                        .filter(ZlecenieWKolejce.stan.in_(("czeka", "pracuje", "oddaje")))
                        .count()
                    )
                return czeka == 0 and not self.k.w_toku()

            czekaj_az(gotowe)

        def przewin(self, do: datetime, co: timedelta = timedelta(minutes=15)) -> list[datetime]:
            """Zegar idzie co `co` aż do `do`; zwraca chwile, w których ruszyła rutyna."""
            ruszyly = []
            while self.zegar.teraz < do:
                self.zegar.teraz = min(do, self.zegar.teraz + co)
                if self.krok():
                    ruszyly.append(self.zegar.teraz)
            return ruszyly

    s = Swiat()
    yield s
    for k in kolejki:
        k.zatrzymaj()
    kol._ustaw(None)


def zaloz(gdzie=DM, pora: Pora | None = None, **kw) -> int:
    return rutyny.zaloz(
        wlasciciel="U_ANIA",
        gdzie=gdzie,
        tresc="wyślij mi raport z nowych faktur",
        pora=pora or Pora(CODZIENNIE, 9),
        strefa=WARSZAWA,
        teraz=START,
        **kw,
    )


def rutyna(id_: int) -> Rutyna:
    with sesja() as s:
        r = s.get(Rutyna, id_)
        s.expunge(r)
        return r


def nastepna(id_: int) -> datetime:
    n = rutyna(id_).nastepna
    return n if n.tzinfo else n.replace(tzinfo=UTC)


# --- test „gotowe” z planu: codziennie o 9 na DM, trzy dni bez pytań ------------------------------------------------


def test_na_windowsie_strefa_ma_nazwe_wiec_zmiana_czasu_nie_przesuwa_rutyn(monkeypatch):
    monkeypatch.delenv("TZ")
    monkeypatch.setattr(modul_pory, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr("openkamil.windows.strefa", lambda: "Europe/London")
    assert modul_pory.strefa_komputera() == "Europe/London"


def test_codziennie_o_9_na_dm_przez_trzy_dni_bez_pytan(swiat):
    pora = rozpoznaj("codziennie o 9 wysyłaj mi raport na DM")
    assert pora == Pora(CODZIENNIE, 9)
    id_ = zaloz(pora=pora)
    ruszyly = swiat.przewin(START + timedelta(days=3))
    # 9:00 w Warszawie to 8:00 UTC; każdego dnia dokładnie raz.
    assert ruszyly == [datetime(2026, 12, d, 8, 0, tzinfo=UTC) for d in (16, 17, 18)]
    assert len(swiat.wykonawca.zlecenia) == 3
    # Wynik idzie nową wiadomością do rozmowy prywatnej; Kamil o nic nie pyta i nie pisze nic więcej.
    assert swiat.kanal.w_rozmowie("D1") == ["Raport: 3 nowe faktury."] * 3
    assert swiat.kanal.wyslane == []
    zl = swiat.wykonawca.zlecenia[0]
    assert zl.miejsce.watek == "" and zl.zlecajacy == "U_ANIA" and zl.prywatna
    assert "bez pytań" in zl.nota and "bez proszenia o potwierdzenie" in zl.nota
    assert zl.uwagi == ()  # na czas: bez dopisku o spóźnieniu
    r = rutyna(id_)
    assert r.wynik == "ok" and r.bledy == 0
    assert nastepna(id_) == datetime(2026, 12, 19, 8, 0, tzinfo=UTC)


def test_wynik_rutyny_trafia_do_dziennika_jako_nowy_watek(swiat):
    zaloz()
    swiat.przewin(START + timedelta(hours=2))
    from openkamil.db.modele import ZdarzenieRozmowy as WpisRozmowy

    with sesja() as s:
        wpisy = s.query(WpisRozmowy).filter(WpisRozmowy.rozmowa == "D1").all()
        assert [(w.watek, w.tekst, w.od_kamila) for w in wpisy] == [("700.1", "Raport: 3 nowe faktury.", True)]


# --- warunek: bez zmian cisza i zero wywołań modelu -----------------------------------------------------------------


def test_warunek_bez_zmian_zero_wywolan_modelu(swiat, tmp_path):
    plik = tmp_path / "faktury.csv"
    plik.write_text("a\n")
    id_ = zaloz(warunek={"rodzaj": "plik", "sciezka": str(plik)})
    assert swiat.przewin(START + timedelta(days=2)) == []
    assert swiat.wykonawca.zlecenia == []  # dwa dni bez zmian: model ani razu
    assert swiat.kanal.nowe == []
    assert rutyna(id_).wynik == "bez_zmian"
    assert nastepna(id_) == datetime(2026, 12, 18, 8, 0, tzinfo=UTC)

    plik.write_text("a\nb\n")  # zmiana: rutyna rusza raz, potem znów cisza
    swiat.przewin(START + timedelta(days=4))
    assert len(swiat.wykonawca.zlecenia) == 1
    assert rutyna(id_).wynik == "bez_zmian"


def test_brak_pliku_warunku_liczy_sie_jako_porazka(swiat, tmp_path):
    plik = tmp_path / "faktury.csv"
    plik.write_text("a\n")
    id_ = zaloz(warunek={"rodzaj": "plik", "sciezka": str(plik)})
    plik.unlink()
    swiat.przewin(START + timedelta(days=2))
    assert swiat.wykonawca.zlecenia == []
    r = rutyna(id_)
    assert r.wynik == "blad" and r.bledy == 2 and r.alarm
    (alarm,) = swiat.kanal.w_rozmowie("D1")
    assert "nie zadziałało 2 razy z rzędu" in alarm and "faktury.csv" in alarm


# --- Wstrzymaj, Wznów, Usuń ----------------------------------------------------------------------------------------


def test_wstrzymana_nie_rusza_a_wznowiona_nie_nadrabia(swiat):
    id_ = zaloz()
    assert rutyny.wstrzymaj(id_)
    assert swiat.przewin(START + timedelta(days=2)) == []
    assert swiat.wykonawca.zlecenia == []
    assert rutyny.wznow(id_, teraz=swiat.zegar.teraz)
    # Wznowiona 18.12 o 8:00 w Warszawie: najbliższa pora dziś o 9, bez nadrabiania dwóch przegapionych dni.
    assert nastepna(id_) == datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
    swiat.przewin(START + timedelta(days=2, hours=2))
    assert len(swiat.wykonawca.zlecenia) == 1
    assert swiat.wykonawca.zlecenia[0].uwagi == ()


def _wynik(id_: int) -> tuple[str | None, str | None]:
    w = rutyny.jedna(id_)
    return w["ostatnio"], w["wynik"]


def test_trwajace_uruchomienie_nie_pokazuje_poprzedniego_wyniku_a_zatrzymane_zostaje_zatrzymane(swiat):
    """Data była nowa, a obok niej stało „Zrobione” z poprzedniego dnia."""
    id_ = zaloz()
    swiat.przewin(START + timedelta(hours=1))
    assert _wynik(id_)[1] == "ok"

    pracuje, koniec = threading.Event(), threading.Event()

    def dlugo(zl):
        pracuje.set()
        koniec.wait(10)
        return "Raport."

    swiat.rozmowa.wykonawca = dlugo
    swiat.zegar.teraz = START + timedelta(days=1, hours=1)
    try:
        assert swiat.h.krok() == 1 and pracuje.wait(10)
        ostatnio, wynik = _wynik(id_)
        assert ostatnio.startswith("2026-12-17") and wynik is None
        with sesja() as s:
            nr = s.query(ZlecenieWKolejce).filter_by(stan="pracuje").one().id
        assert swiat.k.zatrzymaj_zlecenie(nr, None).ok
    finally:
        koniec.set()
    swiat.spokoj()
    assert _wynik(id_)[1] == "zatrzymane" and rutyna(id_).bledy == 0
    with sesja() as s:  # sprzątanie starych zleceń nie przywraca poprzedniego wyniku
        s.query(ZlecenieWKolejce).delete()
    assert _wynik(id_)[1] == "zatrzymane"

    swiat.rozmowa.wykonawca = swiat.wykonawca
    swiat.przewin(START + timedelta(days=2, hours=1))
    assert _wynik(id_)[1] == "ok"


def test_zatrzymane_zanim_ruszylo_i_porzucone_po_restarcie_nie_maja_starego_wyniku(swiat):
    id_ = zaloz()
    swiat.przewin(START + timedelta(hours=1))
    swiat.k.zatrzymaj()  # kolejka stoi: uruchomienie zostaje w kolejce
    swiat.zegar.teraz = START + timedelta(days=1, hours=1)
    assert swiat.h.krok() == 1 and _wynik(id_)[1] is None
    with sesja() as s:
        nr = s.query(ZlecenieWKolejce).filter_by(stan="czeka").one().id
    assert swiat.k.zatrzymaj_zlecenie(nr, None).ok
    assert _wynik(id_)[1] == "zatrzymane"

    with sesja() as s:  # program padał przy tym zleceniu tyle razy, że Kamil już go nie podejmuje
        w = s.get(ZlecenieWKolejce, nr)
        w.stan, w.proby, w.zaczeto = "pracuje", kol.MAX_PROB, datetime.now(UTC)
    assert _wynik(id_)[1] is None
    swiat.k.podnies_po_restarcie()
    assert _wynik(id_)[1] == "blad"


def test_wstrzymanie_odwoluje_uruchomienie_czekajace_w_kolejce(swiat):
    id_ = zaloz()
    swiat.k.zatrzymaj()  # kolejka stoi: uruchomienie zostaje w kolejce
    swiat.zegar.teraz = START + timedelta(hours=1)
    assert swiat.h.krok() == 1
    assert rutyny.wstrzymaj(id_)
    with sesja() as s:
        assert [w.stan for w in s.query(ZlecenieWKolejce).all()] == ["zatrzymane"]
    assert rutyny.jedna(id_)["wynik"] == "zatrzymane"


def test_tylko_wlasciciel_zmienia_swoja_rutyne(swiat):
    id_ = zaloz()
    assert not rutyny.wstrzymaj(id_, kto="slack:T1:U_OBCY")
    assert rutyny.wstrzymaj(id_, kto="slack:T1:U_ANIA")
    assert not rutyny.usun(id_, kto="slack:T1:U_OBCY")
    assert [r["id"] for r in rutyny.lista("slack:T1:U_ANIA")] == [id_]
    assert rutyny.lista("slack:T1:U_OBCY") == []
    assert rutyny.usun(id_, kto="slack:T1:U_ANIA")
    assert rutyny.lista() == []


def test_zmiana_pory_liczy_nastepne_uruchomienie_od_nowa(swiat):
    id_ = zaloz()
    assert rutyny.zmien(id_, pora=rozpoznaj("w dni robocze o 7:30"), teraz=START)
    # 16.12.2026 to środa, 8:00 w Warszawie: 7:30 już minęło, więc czwartek 17.12 o 7:30 (6:30 UTC).
    assert nastepna(id_) == datetime(2026, 12, 17, 6, 30, tzinfo=UTC)
    assert rutyny.jedna(id_)["kiedy"] == "w dni robocze o 7:30"


# --- restart i uśpienie ---------------------------------------------------------------------------------------------


def test_restart_nie_gubi_rutyn(swiat):
    id_ = zaloz()
    swiat.przewin(START + timedelta(hours=2))
    swiat.uruchom()  # aplikacja wyłączona i włączona ponownie
    assert [r["id"] for r in rutyny.lista()] == [id_]
    swiat.przewin(START + timedelta(days=1, hours=2))
    assert len(swiat.wykonawca.zlecenia) == 2


def test_po_uspieniu_nadrabia_raz_z_dopiskiem_spoznione(swiat):
    id_ = zaloz()
    # Komputer śpi od 16.12 8:00 do 18.12 12:00 (czasu Warszawy): dwie pory przegapione.
    swiat.zegar.teraz = datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    assert swiat.krok() == 1
    assert swiat.krok() == 0
    (wynik,) = swiat.kanal.w_rozmowie("D1")
    assert wynik.startswith(
        "(Spóźnione: zaplanowane na 16.12 9:00, Kamil był wtedy wyłączony.)\n\n"
        "(Pominięte kolejne pory tego zadania: 2, bo nie mogłem wtedy pracować.)\n\nRaport: 3 nowe faktury."
    )
    assert "Uwaga:" not in wynik
    assert nastepna(id_) == datetime(2026, 12, 19, 8, 0, tzinfo=UTC)


def test_na_serwerze_spoznienie_bez_planow_serwera(swiat, monkeypatch, tmp_path):
    zaloz()
    (tmp_path / "dockerenv").touch()
    monkeypatch.setattr(spoznienie, "DOCKER", tmp_path / "dockerenv")  # Kamil w kontenerze na serwerze
    swiat.zegar.teraz = datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    assert swiat.krok() == 1
    (wynik,) = swiat.kanal.w_rozmowie("D1")
    assert wynik.startswith("(Spóźnione: zaplanowane na 16.12 9:00, Kamil był wtedy wyłączony.)\n\n")
    assert "plany serwera" not in wynik


def test_komunikator_niepodlaczony_rutyna_czeka(swiat):
    id_ = zaloz()
    swiat.k._kanaly.clear()  # Slack jeszcze się nie połączył
    swiat.zegar.teraz = START + timedelta(hours=2)
    assert swiat.krok() == 0
    assert nastepna(id_) == datetime(2026, 12, 16, 8, 0, tzinfo=UTC)  # pora nie przepada
    swiat.k.zarejestruj(swiat.rozmowa)
    assert swiat.krok() == 1
    assert swiat.kanal.w_rozmowie("D1")[0].startswith("(Spóźnione: zaplanowane na 9:00, Kamil był wtedy wyłączony.)")


def test_zwykle_opoznienie_zegara_bez_dopisku(swiat):
    zaloz()
    swiat.zegar.teraz = START + timedelta(hours=1, seconds=90)  # pora 9:00, zegar ruszył 90 s później
    assert swiat.krok() == 1
    assert "Spóźnione" not in swiat.kanal.w_rozmowie("D1")[0]


def test_poprzednie_uruchomienie_jeszcze_trwa_ta_pora_przepada(swiat):
    id_ = zaloz()
    swiat.k.zatrzymaj()
    swiat.zegar.teraz = START + timedelta(hours=1)
    assert swiat.h.krok() == 1
    swiat.zegar.teraz = START + timedelta(days=1, hours=1)
    assert swiat.h.krok() == 0  # pierwsze jeszcze czeka: drugiego nie dokładamy
    with sesja() as s:
        assert s.query(ZlecenieWKolejce).count() == 1
    assert nastepna(id_) == datetime(2026, 12, 18, 8, 0, tzinfo=UTC)


def test_dwa_zegary_nie_uruchamiaja_rutyny_dwa_razy(swiat):
    zaloz()
    swiat.k.zatrzymaj()
    drugi = har.Harmonogram(kolejka=swiat.k, teraz=swiat.zegar)
    swiat.zegar.teraz = START + timedelta(hours=1)
    assert swiat.h.krok() + drugi.krok() == 1


# --- alarm po dwóch porażkach ---------------------------------------------------------------------------------------


def test_alarm_raz_po_dwoch_porazkach_z_rzedu(swiat):
    swiat.wykonawca.odpowiedz = RuntimeError("konto AI wylogowane")
    id_ = zaloz()
    swiat.przewin(START + timedelta(hours=2))
    assert rutyna(id_).bledy == 1
    assert not any("nie zadziałało" in t for t in swiat.kanal.w_rozmowie("D1"))
    swiat.przewin(START + timedelta(days=2, hours=2))
    alarmy = [t for t in swiat.kanal.w_rozmowie("D1") if "nie zadziałało" in t]
    assert len(alarmy) == 1  # po drugiej porażce jeden alarm, po trzeciej już nie
    assert "„wyślij mi raport z nowych faktur” (codziennie o 9:00) nie zadziałało 2 razy z rzędu" in alarmy[0]
    assert rutyna(id_).bledy == 3

    swiat.wykonawca.odpowiedz = "Raport gotowy."  # udane uruchomienie zeruje licznik i pozwala na nowy alarm
    swiat.przewin(START + timedelta(days=3, hours=2))
    r = rutyna(id_)
    assert (r.bledy, r.alarm, r.wynik) == (0, False, "ok")


def test_alarm_z_rutyny_na_kanale_idzie_prywatnie_do_wlasciciela(swiat):
    swiat.wykonawca.odpowiedz = RuntimeError("konto AI wylogowane")
    zaloz(gdzie=KANAL_C)
    swiat.przewin(START + timedelta(days=1, hours=2))
    assert any("nie zadziałało" in t for t in swiat.kanal.w_rozmowie("U_ANIA"))
    assert not any("nie zadziałało" in t for t in swiat.kanal.w_rozmowie("C1"))


def test_porazka_wedlug_wykonawcy_liczy_sie_do_alarmu(swiat):
    class Wylogowany(Wykonawca):
        def __call__(self, zl):
            super().__call__(zl)
            zl.sterowanie.wynik(False, "Konto AI wymaga ponownego połączenia")
            return "Konto AI wymaga ponownego połączenia w aplikacji Kamila."

    swiat.wykonawca = Wylogowany()
    swiat.rozmowa.wykonawca = swiat.wykonawca
    id_ = zaloz()
    swiat.przewin(START + timedelta(days=1, hours=2))
    assert rutyna(id_).bledy == 2
    alarm = [t for t in swiat.kanal.w_rozmowie("D1") if "nie zadziałało" in t][0]
    assert "Ostatnio: Konto AI wymaga ponownego połączenia." in alarm


# --- aplikacja: lista, Wstrzymaj, Wznów, Zmień, Usuń ----------------------------------------------------------------


def test_api_rutyn(swiat):
    from openkamil.app import utworz_api

    id_ = zaloz()
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    (r,) = c.get("/ai/rutyny").json()
    assert (r["id"], r["kiedy"], r["aktywna"], r["prywatna"]) == (id_, "codziennie o 9:00", True, True)
    assert c.post(f"/ai/rutyny/{id_}/wstrzymaj").json()["aktywna"] is False
    assert c.post(f"/ai/rutyny/{id_}/wznow").json()["aktywna"] is True
    z = c.patch(f"/ai/rutyny/{id_}", json={"kiedy": "co poniedziałek o 10", "tresc": "raport tygodniowy"}).json()
    assert (z["kiedy"], z["tresc"]) == ("w poniedziałki o 10:00", "raport tygodniowy")
    zle = c.patch(f"/ai/rutyny/{id_}", json={"kiedy": "kiedyś"})
    assert zle.status_code == 422 and "codziennie o 9" in zle.json()["detail"]
    obca = c.post(f"/ai/rutyny/{id_}/wstrzymaj", headers={"Origin": "https://zla.example"})
    assert obca.status_code == 403
    odp = c.delete(f"/ai/rutyny/{id_}").json()
    assert odp.pop("cofnij") and odp == {"ok": True, "wycofane": 0}
    assert c.delete(f"/ai/rutyny/{id_}").status_code == 404
    assert c.get("/ai/rutyny").json() == []

    spoza = TestClient(utworz_api(), base_url="http://localhost", client=("10.0.0.5", 1))
    assert spoza.get("/ai/rutyny").status_code == 403
