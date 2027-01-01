"""Pomocnicy: części zlecenia robione równolegle przez osobne programy AI (openkamil.pomocnicy)."""

import json
import re
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, pomocnicy, pomocnicy_stan, slad_pracy, wykonawca
from openkamil.__main__ import migruj
from openkamil.czynnosci import Czynnosc
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.providers import Busy, ProviderAdapter, RunRequest
from openkamil.providers.codex import CodexAdapter
from openkamil.providers.events import Event
from openkamil.sterowanie import Sterowanie


@pytest.fixture(autouse=True)
def szybko(monkeypatch):
    monkeypatch.setattr(pomocnicy, "MIEJSCA", pomocnicy.Miejsca())
    monkeypatch.setattr(pomocnicy, "ODSTEP_S", 0.0)
    monkeypatch.setattr(pomocnicy, "CZEKANIE_S", 5)
    monkeypatch.setattr(pomocnicy, "naraz", lambda: 3)
    monkeypatch.setattr(pomocnicy, "wolna_pamiec", lambda: 80)


@pytest.fixture
def praca():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", prywatna=True), kto="slack:T1:U1")
    yield p
    narzedzia.zamknij(token)


def wywolaj(p, nazwa, **a):
    wynik, blad = narzedzia.wywolaj(p, nazwa, a)
    return wynik, blad


def czekaj_az(warunek, s: float = 5) -> None:
    koniec = time.monotonic() + s
    while not warunek():
        assert time.monotonic() < koniec, "nie doczekałem się"
        time.sleep(0.02)


def czesci(n: int) -> list[dict]:
    return [{"tytul": f"Część {i}", "polecenie": f"zbadaj {i}"} for i in range(1, n + 1)]


def test_czesci_ida_rownolegle_a_wyniki_wracaja_razem(praca):
    razem = threading.Barrier(3, timeout=5)  # bez równoległości bariera nigdy się nie otworzy

    def uruchom(pm):
        razem.wait()
        pm.wynik = f"wynik {pm.nr}: {pm.polecenie}"

    praca.pomocnicy = pomocnicy.Zespol(uruchom)
    wynik, blad = wywolaj(praca, "pomocnicy_zlec", czesci=czesci(3))
    assert not blad and "1 „Część 1”" in wynik
    assert not praca.nowy_etap
    wynik, blad = wywolaj(praca, "pomocnicy_wynik")
    assert not blad and praca.nowy_etap  # gotowe części to etap, o którym człowiek jeszcze nie wie
    assert all(f"wynik {i}: zbadaj {i}" in wynik for i in (1, 2, 3)) and "To już wszyscy" in wynik
    assert "Wszystkie wyniki już masz" in wywolaj(praca, "pomocnicy_wynik")[0]


def test_blad_jednej_czesci_nie_psuje_reszty_i_mowi_co_dalej(praca):
    def uruchom(pm):
        if pm.nr == 1:
            raise RuntimeError("bum")
        pm.wynik = "dobrze"

    praca.pomocnicy = pomocnicy.Zespol(uruchom)
    wywolaj(praca, "pomocnicy_zlec", czesci=czesci(2))
    wynik, _ = wywolaj(praca, "pomocnicy_wynik")
    assert "Pomocnik 1 „Część 1”: nie skończył" in wynik and "Zrób tę część sam" in wynik
    assert "dobrze" in wynik


def test_oddaje_to_co_jest_i_mowi_na_kogo_czekac(praca, monkeypatch):
    monkeypatch.setattr(pomocnicy, "CZEKANIE_S", 0.3)
    puszczaj = threading.Event()

    def uruchom(pm):
        if pm.nr == 2:
            puszczaj.wait(5)
        pm.wynik = f"wynik {pm.nr}"

    praca.pomocnicy = pomocnicy.Zespol(uruchom)
    wywolaj(praca, "pomocnicy_zlec", czesci=czesci(2))
    pierwszy, _ = wywolaj(praca, "pomocnicy_wynik")
    assert "wynik 1" in pierwszy and "Jeszcze pracują: 2 „Część 2”" in pierwszy
    puszczaj.set()
    drugi, _ = wywolaj(praca, "pomocnicy_wynik")
    assert "wynik 2" in drugi and "wynik 1" not in drugi


def test_malo_pamieci_po_jednym_ale_do_konca(monkeypatch):
    monkeypatch.setattr(pomocnicy, "wolna_pamiec", lambda: 5)
    dziala, najwiecej, blokada = 0, 0, threading.Lock()

    def uruchom(pm):
        nonlocal dziala, najwiecej
        with blokada:
            dziala += 1
            najwiecej = max(najwiecej, dziala)
        time.sleep(0.05)
        with blokada:
            dziala -= 1
        pm.wynik = "ok"

    z = pomocnicy.Zespol(uruchom)
    z.zlec([("a", "a"), ("b", "b"), ("c", "c")])
    assert len(z.czekaj(10)) == 3 and najwiecej == 1


def test_miejsca_sa_wspolne_dla_wszystkich_zlecen(monkeypatch):
    monkeypatch.setattr(pomocnicy, "naraz", lambda: 2)
    dziala, najwiecej, blokada = 0, 0, threading.Lock()

    def uruchom(pm):
        nonlocal dziala, najwiecej
        with blokada:
            dziala += 1
            najwiecej = max(najwiecej, dziala)
        time.sleep(0.1)
        with blokada:
            dziala -= 1
        pm.wynik = "ok"

    a, b = pomocnicy.Zespol(uruchom), pomocnicy.Zespol(uruchom)
    a.zlec([("a", "a")] * 3)
    b.zlec([("b", "b")] * 3)
    assert len(a.czekaj(10)) == 3 and len(b.czekaj(10)) == 3 and 2 <= najwiecej <= 3  # trzecie: dodatkowe miejsce


def test_krotka_rzecz_nie_stoi_za_dluga_praca_z_innej_rozmowy(monkeypatch):
    monkeypatch.setattr(pomocnicy, "naraz", lambda: 2)
    trzyma, pierwsza, ruszyli = threading.Event(), threading.Event(), []

    def uruchom(pm):
        ruszyli.append(pm.tytul)
        if pm.tytul != "krótka":
            (pierwsza if pm.tytul == "a1" else trzyma).wait(10)
        pm.wynik = "ok"

    dluga, druga, trzecia = (pomocnicy.Zespol(uruchom) for _ in range(3))
    dluga.zlec([("a1", "a"), ("a2", "a"), ("a3", "a")])
    czekaj_az(lambda: len(ruszyli) == 2)
    druga.zlec([("krótka", "b")])
    assert len(druga.czekaj(3)) == 1 and ruszyli == ["a1", "a2", "krótka"]  # a3 czeka, krótka nie
    druga.zlec([("b1", "b")])
    czekaj_az(lambda: "b1" in ruszyli)
    trzecia.zlec([("c1", "c")])
    time.sleep(0.7)
    assert "a3" not in ruszyli and "c1" not in ruszyli  # dodatkowe miejsce jest jedno
    pierwsza.set()  # zwalnia się jedno miejsce
    czekaj_az(lambda: "c1" in ruszyli)  # kto nic nie ma w pracy, idzie pierwszy
    assert "a3" not in ruszyli
    trzyma.set()
    assert len(dluga.czekaj(10)) == 3 and len(trzecia.czekaj(10)) == 1


def test_zatrzymaj_zlecenia_konczy_czekajacych_pomocnikow(monkeypatch):
    monkeypatch.setattr(pomocnicy, "naraz", lambda: 1)
    st = Sterowanie(1)
    ruszyli = []

    def uruchom(pm):
        ruszyli.append(pm.nr)
        while not st.czy_zatrzymane:
            time.sleep(0.02)

    z = pomocnicy.Zespol(uruchom, lambda: st.czy_zatrzymane)
    z.zlec([("a", "a"), ("b", "b")])
    time.sleep(0.2)
    start = time.monotonic()
    st.zatrzymaj()
    z.czekaj(5)
    assert time.monotonic() - start < 3
    time.sleep(0.8)
    assert ruszyli == [1] and all(pm.gotowy for pm in z.lista)


def test_limit_czesci_w_zleceniu(praca):
    praca.pomocnicy = pomocnicy.Zespol(lambda pm: setattr(pm, "wynik", "ok"))
    for _ in range(2):
        assert not wywolaj(praca, "pomocnicy_zlec", czesci=czesci(12))[1]
    wynik, blad = wywolaj(praca, "pomocnicy_zlec", czesci=czesci(1))
    assert blad and "zostało miejsce na 0" in wynik
    assert wywolaj(praca, "pomocnicy_zlec", czesci=[{"tytul": "x"}])[1]


def test_opinie_i_obrazy_nie_zabieraja_miejsca_czesciom():
    z = pomocnicy.Zespol(lambda pm: setattr(pm, "wynik", "ok"))
    z.lista.append(pomocnicy.Pomocnik(1, "opinia", "oceń", konto=object(), gotowy=True, odebrany=True))
    assert len(z.zlec([("a", "a")] * pomocnicy.MAX_W_ZLECENIU)) == pomocnicy.MAX_W_ZLECENIU


def test_dlugie_wyniki_wracaja_po_kolei_i_zaden_nie_ginie(praca):
    """Program AI ucina bardzo długą odpowiedź narzędzia: sześć pełnych wyników idzie w kilku wywołaniach."""
    praca.pomocnicy = pomocnicy.Zespol(lambda pm: setattr(pm, "wynik", f"początek {pm.nr}\n" + "x" * 13000))
    wywolaj(praca, "pomocnicy_zlec", czesci=czesci(6))
    odpowiedzi = []
    while len(odpowiedzi) < 6:
        wynik, blad = wywolaj(praca, "pomocnicy_wynik")
        assert not blad and len(wynik) < 35000
        odpowiedzi.append(wynik)
        if "To już wszyscy" in wynik:
            break
        assert "Weź je następnym wywołaniem pomocnicy_wynik" in wynik
    assert len(odpowiedzi) == 3
    assert all(sum(f"początek {i}\n" in o for o in odpowiedzi) == 1 for i in range(1, 7))


def test_trudnosc_czesci_zostaje_po_zapisie_a_dawny_zapis_dziala(praca):
    praca.pomocnicy = z = pomocnicy.Zespol(lambda pm: setattr(pm, "wynik", "ok"))
    c = czesci(3)
    c[0]["trudnosc"], c[1]["trudnosc"] = "trudna", "prosta"
    assert not wywolaj(praca, "pomocnicy_zlec", czesci=c)[1]
    assert [pm.trudnosc for pm in z.lista] == ["trudna", "prosta", "zwykła"]
    assert z.lista[0].limit_s > z.lista[2].limit_s
    zapis = z.lista[0].zapis()
    assert pomocnicy.Pomocnik.z_zapisu(zapis, None).trudnosc == "trudna"
    del zapis["trudnosc"]
    assert pomocnicy.Pomocnik.z_zapisu(zapis, None).trudnosc == "zwykła"
    c[0]["trudnosc"] = "kosmiczna"
    wynik, blad = wywolaj(praca, "pomocnicy_zlec", czesci=c)
    assert blad and "prosta, zwykła, trudna" in wynik


@pytest.mark.parametrize(
    ("zlecenie", "trudnosc", "wynik"),
    [
        ("medium", "trudna", "high"),
        ("medium", "prosta", "low"),
        ("medium", "zwykła", "medium"),
        ("high", "trudna", "high"),  # sam z siebie nie wchodzi wyżej
        ("low", "prosta", "low"),
        ("max", "prosta", "max"),  # wybór człowieka
        (None, "trudna", None),  # model bez poziomów
    ],
)
def test_wysilek_czesci(zlecenie, trudnosc, wynik):
    assert pomocnicy.wysilek_czesci(zlecenie, trudnosc, lambda w: w) == wynik


def test_wysilek_ktorego_model_nie_ma_nie_zmienia_ustawienia():
    assert pomocnicy.wysilek_czesci("medium", "trudna", lambda _: None) == "medium"


def test_pomocnik_czyta_i_liczy_ale_nic_nie_wysyla_ani_nie_zleca_dalej():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", prywatna=True), zapis=False, pomocnik=True)
    try:
        ma = {n.nazwa for n in narzedzia._wszystkie() if n.dostepne(p)}
        assert {"plik_czytaj", "pamiec_szukaj", "xlsx_utworz"} <= ma
        assert not ma & (narzedzia.ZAPISUJACE | narzedzia.ZA_ZGODA | {"pomocnicy_zlec", "postep", "plik_wyslij"})
        wynik, blad = wywolaj(p, "pamiec_zapisz", tresc="x")
        assert blad and "Kamil ma zrobić" in wynik
        for nazwa in ("pamiec_encja", "pamiec_cofnij"):  # zapis z katalogu też jest zamknięty
            wynik, _ = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": {}})
            assert "Kamil ma zrobić" in wynik
    finally:
        narzedzia.zamknij(token)


def test_bez_pomocnikow_narzedzie_mowi_co_zrobic(praca):
    wynik, blad = wywolaj(praca, "pomocnicy_zlec", czesci=czesci(1))
    assert blad and "Zrób części sam" in wynik


def test_wszystkie_nazwy_z_listy_istnieja():
    assert pomocnicy.DLA_POMOCNIKA <= {n.nazwa for n in narzedzia.NARZEDZIA}


# Narzędzia plików, które działają poza plikami zlecenia (rozmowa, programy, strony, cennik) albo zużywają plan.
NIE_DLA_POMOCNIKA = {
    "plik_wyslij",
    "procedura_wyslij",
    "ekran_wybierz_plik",
    "przegladarka_dolacz_plik",
    "cennik_importuj",
    "grafika_utworz",
    "dysk_cofnij",
    "lista_zaloz",
    "lista_zapisz",
    "lista_zmien",
    "lista_cofnij",
    "dane_zmien",
    "panel_zapisz",
    "panel_cofnij",
    "specjalista_zapisz",
    "specjalista_usun",
    "specjalista_cofnij",
    "projekt_pokaz",
    "projekt_spakuj",
    "projekt_zatrzymaj",
    "zrobione_usun",
}


def test_o_kazdym_narzedziu_plikow_ktos_zdecydowal():
    nowe = {n.nazwa for n in narzedzia.NARZEDZIA if n.pliki and n.podglad is None}
    nowe -= pomocnicy.DLA_POMOCNIKA | NIE_DLA_POMOCNIKA
    assert not nowe, f"dopisz do pomocnicy.DLA_POMOCNIKA (tylko czyta albo robi plik) albo do NIE_DLA_POMOCNIKA: {nowe}"


def test_wolna_pamiec_na_tym_komputerze():
    if sys.platform in ("darwin", "linux"):
        assert 0 <= pomocnicy_prawdziwa() <= 100


pomocnicy_prawdziwa = pomocnicy.wolna_pamiec


# --- cały przebieg w wykonawcy ----------------------------------------------------------------------------------------
class Konto:
    account_id = "a1"

    def __init__(self, k: Path):
        self.root = k


class Program:
    """Program AI na niby: pierwsza tura Kamila zleca części i odpowiada, zanim odbierze wyniki."""

    obsluguje_system = True
    rownolegle_max = 4

    def __init__(self, odbiera: bool = False, pada: bool = False):
        self.zadania: list[RunRequest] = []
        self.odbiera = odbiera
        self.pada = pada

    def miejsca(self):
        return 1  # jedno miejsce na koncie: pomocnicy nie mogą na nie czekać

    def run(self, acct, req):  # noqa: ARG002
        self.zadania.append(req)
        p = narzedzia._praca(req.mcp_token) if req.mcp_token else None
        yield Event("session", data={"session_id": "s1"}, session_id="s1")
        if req.pomocnik:
            if "plik" in req.prompt.splitlines()[0]:
                arkusz = {"nazwa": "A", "kolumny": ["Cena"], "wiersze": [["1"]]}
                wynik, blad = narzedzia.wywolaj(p, "xlsx_utworz", {"nazwa": "dane.xlsx", "arkusze": [arkusz]})
                assert not blad, wynik
            yield Event("text", text=f"ustalone: {req.prompt.splitlines()[0]}")
        elif req.native_session is None:
            narzedzia.wywolaj(p, "pomocnicy_zlec", {"czesci": czesci(2)})
            yield Event("tool_call", tool="pomocnicy_zlec")
            if self.odbiera:
                yield Event("text", text=narzedzia.wywolaj(p, "pomocnicy_wynik", {})[0])
            else:
                yield Event("text", text="Zleciłem to pomocnikom.")
        else:
            if self.pada:  # program AI stanął, gdy składał wyniki
                yield Event("text", text="Składam wyniki.")
                yield Event("error", data={"category": "rate_limit"})
                yield Event("done", data={"ok": False})
                return
            wyniki = req.prompt.split("Dokończ zlecenie")[0]
            yield Event("text", text=f"Dopisuję.\n<dla_czlowieka>Całość: {wyniki}</dla_czlowieka>")
        yield Event("done", data={"ok": True})


class Usluga:
    lokalnie = True

    def __init__(self, ad, k):
        self.ad, self.k = ad, k

    def konto_do_pracy(self, *_):
        return "chatgpt", self.ad, Konto(self.k)

    def konto_dziala(self, _konto):
        pass

    def zapewnij_pelny_program(self, _):
        return None

    def zalecane(self, *_):
        return "model-x", "low"

    def ustawienia_pracy(self, _d, _k, model, wysilek):
        return model, wysilek


@pytest.fixture
def zlec(tmp_path, monkeypatch):
    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:1")
    monkeypatch.setattr(narzedzia, "_sesje", {})  # sesje innych testów nie liczą się tutaj
    monkeypatch.setattr(wykonawca.uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(wykonawca, "potrzebny_przeglad", lambda *_: False)
    monkeypatch.setattr(wykonawca.pamiec_wyciaganie, "warto", lambda *_: False)

    def f(ad, **kw):
        return wykonawca.wykonaj_tekst("porównaj dwie firmy", usluga=Usluga(ad, tmp_path), katalog_pracy=tmp_path, **kw)

    return f


@pytest.mark.parametrize("odbiera", [True, False])
def test_czlowiek_dostaje_calosc_nawet_gdy_kamil_nie_poczekal(zlec, odbiera, tmp_path):
    ad = Program(odbiera)
    w = zlec(ad)
    assert w.ok and "ustalone: zbadaj 1" in w.tekst and "ustalone: zbadaj 2" in w.tekst
    jego = [r for r in ad.zadania if r.pomocnik]
    assert len(jego) == 2 and all("pomocnikiem Kamila" in r.system and r.model == "model-x" for r in jego)
    assert all("pomocnicy_zlec" not in r.mcp_tools and "slack_napisz" not in r.mcp_tools for r in jego)
    assert len(ad.zadania) == (3 if odbiera else 4)
    assert "Dopisuję" not in w.tekst and "dla_czlowieka" not in w.tekst  # rozmowa z naszą notatką zostaje u nas
    assert not list(tmp_path.glob("pomocnik-*"))  # katalogi robocze posprzątane
    assert not narzedzia._sesje


def test_pomocnik_bez_narzedzi_nie_oddaje_ustalen(zlec, monkeypatch):
    """Program pomocnika nie wczytał narzędzi Kamila: Kamil dostaje powód, a nie zmyślone ustalenia."""
    monkeypatch.setattr(narzedzia, "wczytane", lambda token, _: token is None or not narzedzia._sesje[token].pomocnik)
    w = zlec(Program(odbiera=True))
    assert "ustalone" not in w.tekst and "nie miał teraz dostępu do moich narzędzi" in w.tekst


def test_przerwa_przy_skladaniu_wynikow_to_praca_do_dokonczenia(zlec):
    w = zlec(Program(pada=True))
    assert not w.ok and w.przerwanie is not None and w.przerwanie.powod == "limit"
    assert "połączenia wyników" in w.przerwanie.brakuje
    assert "Składam wyniki" not in w.tekst


def test_po_przerwie_kamil_wie_ze_wyniki_pomocnikow_przepadly(praca):
    praca.pomocnicy = pomocnicy.Zespol(lambda pm: None)  # wznowiona praca: nowy zespół, poprzedni już nie działa
    wynik, blad = wywolaj(praca, "pomocnicy_wynik")
    assert blad and "przepadły" in wynik and "pomocnicy_zlec" in wynik


def test_pomocnik_nie_zajmuje_miejsca_konta(tmp_path):
    """Zlecenie trzyma jedyne miejsce na koncie, a pomocnik i tak rusza (inaczej czekaliby na siebie)."""
    ad = CodexAdapter.__new__(CodexAdapter)
    ProviderAdapter.__init__(ad, None, [sys.executable, "-c", "print('{}')"])
    ad.rownolegle = 1
    ad._env = lambda acct: {}  # noqa: ARG005
    ad.run_args = lambda req, acct: []  # noqa: ARG005
    konto = Konto(tmp_path)
    zlecenie = ad.run(konto, RunRequest("a", str(tmp_path)))
    next(zlecenie)
    with pytest.raises(Busy):
        next(ad.run(konto, RunRequest("b", str(tmp_path))))
    assert list(ad.run(konto, RunRequest("c", str(tmp_path), pomocnik=True)))
    zlecenie.close()


def test_zly_numer_przy_zatrzymaniu(praca):
    praca.pomocnicy = pomocnicy.Zespol(lambda pm: None)
    with pytest.raises(BladPamieci):
        praca.pomocnicy.zatrzymaj(7)


def test_dziennik_mowi_jakich_narzedzi_uzyl_kamil_bez_tresci():
    from openkamil import narzedzia
    from openkamil.logi import konfiguracja_uvicorna

    assert narzedzia.podsumowanie(["pomocnicy_zlec", "pomocnicy_wynik", "pomocnicy_wynik"]) == (
        "pomocnicy_zlec, pomocnicy_wynik×2"
    )
    assert narzedzia.podsumowanie([]) == "żadne"
    assert konfiguracja_uvicorna()["loggers"]["openkamil"]["level"] == "INFO"


# --- przerwa w pracy: części zostają ----------------------------------------------------------------------------------
@pytest.fixture
def slad():
    """Ślad pracy na niby: to, co jedna próba zostawia następnej (przez JSON, jak na dysku)."""
    stan: dict = {"czesci": []}
    stan["zapisz"] = lambda lista: stan.update(czesci=json.loads(json.dumps(lista)))
    return stan


def test_po_przerwie_gotowe_wracaja_a_reszta_rusza_sama(praca, slad, tmp_path):
    (tmp_path / "ceny.xlsx").write_text("x")
    trzyma = threading.Event()

    def pierwsza(pm):
        if pm.nr == 2:
            trzyma.wait(5)
            raise RuntimeError("program padł razem z aplikacją")
        pm.pliki.append(tmp_path / "ceny.xlsx")
        pm.wynik = "ustalone 1"

    praca.pomocnicy = pomocnicy.Zespol(pierwsza, zapisz=slad["zapisz"])
    wywolaj(praca, "pomocnicy_zlec", czesci=czesci(2))
    praca.pomocnicy.odbierz(1, 5)
    praca.pomocnicy.zamknij()
    trzyma.set()

    ruszyli = []

    def druga(pm):
        ruszyli.append(pm.polecenie)
        pm.wynik = "ustalone 2"

    praca.pomocnicy = pomocnicy.Zespol(druga, zapisz=slad["zapisz"])
    praca.pomocnicy.przywroc(tuple(slad["czesci"]), tmp_path, nowa_sesja=True)
    wynik, blad = wywolaj(praca, "pomocnicy_wynik")
    assert not blad and "ustalone 1" in wynik and "ceny.xlsx" in wynik and "ustalone 2" in wynik
    assert ruszyli == ["zbadaj 2"]
    assert "3 „Część 1”" in wywolaj(praca, "pomocnicy_zlec", czesci=czesci(1))[0]  # numer się nie powtarza


def test_wznowiona_sesja_nie_dostaje_drugi_raz_tego_co_odebrala(slad):
    z = pomocnicy.Zespol(lambda pm: setattr(pm, "wynik", f"w{pm.nr}"), zapisz=slad["zapisz"])
    z.zlec([("a", "a"), ("b", "b")])
    z.odbierz(1, 5)
    assert z.poczekaj_na(z.lista[1], 5)
    z.zamknij()
    slad["czesci"][1]["odebrany"] = False
    nowy = pomocnicy.Zespol(lambda pm: None)
    nowy.przywroc(tuple(slad["czesci"]), None, nowa_sesja=False)
    assert [pm.nr for pm in nowy.nieodebrani()] == [2]
    nowy.od_nowa()  # sesji nie dało się wznowić
    assert [pm.nr for pm in nowy.nieodebrani()] == [1, 2]


def test_czesc_zatrzymana_albo_nieudana_i_odebrana_nie_rusza_drugi_raz(slad):
    trzyma = threading.Event()

    def uruchom(pm):
        if pm.nr == 1:
            raise RuntimeError("bum")
        trzyma.wait(5)

    z = pomocnicy.Zespol(uruchom, zapisz=slad["zapisz"])
    z.zlec([("a", "a"), ("b", "b"), ("c", "c")])
    z.odbierz(1, 5)
    z.zatrzymaj(2)
    z.zamknij()
    trzyma.set()
    assert [c["nr"] for c in slad["czesci"] if not c["stoi"]] == [3]
    ruszyly = []
    nowy = pomocnicy.Zespol(lambda pm: (ruszyly.append(pm.nr), setattr(pm, "wynik", "jest")))
    nowy.przywroc(tuple(slad["czesci"]), None, nowa_sesja=False)
    assert [pm.nr for pm in nowy.czekaj(5)] == ruszyly == [3]


def test_po_koncu_zlecenia_spozniony_pomocnik_nie_odtwarza_sladu():
    zapisy, trzyma = [], threading.Event()
    z = pomocnicy.Zespol(lambda pm: trzyma.wait(5), zapisz=zapisy.append)
    z.zlec([("a", "a")])
    z.zamknij()
    ile = len(zapisy)
    trzyma.set()
    assert z.poczekaj_na(z.lista[0], 5) and len(zapisy) == ile


def test_dlugi_wynik_czyta_sie_do_konca_i_drugi_raz(praca):
    calosc = "\n".join(f"wiersz {i}: {'x' * 40}" for i in range(900))
    praca.pomocnicy = pomocnicy.Zespol(lambda pm: setattr(pm, "wynik", calosc))
    wywolaj(praca, "pomocnicy_zlec", czesci=czesci(1))
    tekst, zebrane = wywolaj(praca, "pomocnicy_wynik")[0], ""
    while m := re.search(r"numer=1 i dalej_od=(\d+)\)", tekst):
        zebrane += tekst
        tekst, blad = wywolaj(praca, "pomocnicy_wynik", numer=1, dalej_od=int(m[1]))
        assert not blad
    zebrane += tekst
    assert all(f"wiersz {i}: " in zebrane for i in range(900))
    assert "wiersz 0:" in wywolaj(praca, "pomocnicy_wynik", numer=1)[0]
    assert wywolaj(praca, "pomocnicy_wynik", numer=1, dalej_od=10**6)[1]
    assert wywolaj(praca, "pomocnicy_wynik", dalej_od=5)[1]


class PadaPrzySkladaniu(Program):
    """Pierwsza próba: jedna część gotowa, na drugiej kończy się limit. Druga próba: nowa sesja, tylko odbiera."""

    def __init__(self):
        super().__init__()
        self.proba, self.siega = 1, True

    def run(self, acct, req):
        if req.pomocnik and self.proba == 1 and "zbadaj 2" in req.prompt:
            self.zadania.append(req)
            yield Event("error", data={"category": "rate_limit"})
            yield Event("done", data={"ok": False})
        elif req.pomocnik:
            yield from super().run(acct, req)
        else:
            self.zadania.append(req)
            p = narzedzia._praca(req.mcp_token)
            yield Event("session", data={"session_id": f"s{self.proba}"}, session_id=f"s{self.proba}")
            if self.proba == 1:
                narzedzia.wywolaj(p, "pomocnicy_zlec", {"czesci": czesci(2)})
                assert all(p.pomocnicy.poczekaj_na(pm, 5) for pm in p.pomocnicy.lista[:1])
                yield Event("error", data={"category": "rate_limit"})
                yield Event("done", data={"ok": False})
                return
            yield Event("tool_call", tool="pomocnicy_wynik")
            yield Event("text", text=narzedzia.wywolaj(p, "pomocnicy_wynik", {})[0] if self.siega else "To 10.")
            yield Event("done", data={"ok": True})


@pytest.mark.parametrize("o_tym_samym", [True, False])
def test_w_oknie_czesci_ruszaja_dopiero_gdy_kamil_po_nie_siegnie(zlec, o_tym_samym):
    def okno():
        st = Sterowanie()
        st.slad = "aplikacja|r1"
        return st

    ad = PadaPrzySkladaniu()
    assert not zlec(ad, sterowanie=okno()).ok
    ad.proba, ad.zadania, ad.siega = 2, [], o_tym_samym
    w = zlec(ad, sterowanie=okno())
    glowne = next(r for r in ad.zadania if not r.pomocnik)
    assert "Jeśli ta wiadomość jest o czymś innym, zostaw je" in glowne.prompt
    assert w.ok and ("ustalone: zbadaj 2" in w.tekst) is o_tym_samym
    assert len([r for r in ad.zadania if r.pomocnik]) == o_tym_samym
    assert len([r for r in ad.zadania if not r.pomocnik]) == 1  # bez dodatkowej tury z cudzymi wynikami


def test_limit_w_trakcie_badania_nie_kasuje_gotowych_czesci(zlec):
    ad = PadaPrzySkladaniu()
    st = Sterowanie(77)
    assert not zlec(ad, sterowanie=st).ok
    ad.proba, ad.zadania = 2, []
    w = zlec(ad, sterowanie=Sterowanie(77))
    assert w.ok and "ustalone: zbadaj 1" in w.tekst and "ustalone: zbadaj 2" in w.tekst
    glowne = next(r for r in ad.zadania if not r.pomocnik)
    assert "Gotowe: 1 „Część 1”" in glowne.prompt and "w którym stanęły: 2 „Część 2”" in glowne.prompt
    assert [r.prompt.splitlines()[0] for r in ad.zadania if r.pomocnik] == ["zbadaj 2"]
    ad.zadania = []
    zlec(ad, sterowanie=Sterowanie(77))  # udany koniec skasował ślad
    assert "rozdane pomocnikom" not in ad.zadania[0].prompt


# --- oczami człowieka: ile to potrwa, dopisek w trakcie, limit konta, „Zatrzymaj” ----------------------------------------
def test_widac_ile_czesci_jest_gotowych():
    widac, bramki = [], {i: threading.Event() for i in (1, 2, 3)}

    def uruchom(pm):
        z.czynnosc_pomocnika(pm)(Czynnosc("Szukam w sieci", "Searching the web", pm.polecenie))
        bramki[pm.nr].wait(5)
        pm.wynik = "ok"

    z = pomocnicy.Zespol(uruchom, czynnosc=lambda c: widac.append(c.tekst()))
    z.zlec([("Ceny", "a"), ("Opinie", "b"), ("Terminy", "c")])
    bramki[1].set()
    assert z.poczekaj_na(z.lista[0], 5)
    czekaj_az(lambda: "Robię resztę (gotowe 1 z 3 części): Opinie, Terminy" in widac)
    assert any(t.startswith("Robię to w 3 częściach") for t in widac)
    z.czynnosc_pomocnika(z.lista[1])(Czynnosc("Szukam w sieci", "Searching the web", "b"))
    assert widac[-1] == "Szukam w sieci (gotowe 1 z 3 części): b"
    z.bez_licznika = lambda: True  # Kamil sam pisze „3 z 12”, więc „1 z 3 części” obok tylko by myliło
    z.czynnosc_pomocnika(z.lista[1])(Czynnosc("Szukam w sieci", "Searching the web", "b"))
    assert widac[-1] == "Szukam w sieci: b"
    bramki[2].set()
    bramki[3].set()
    czekaj_az(lambda: widac[-1] == "Składam wyniki w całość")


def test_widac_ze_trwa_trudniejsza_czesc():
    """Mocniejszy model pracuje dłużej: człowiek wie, na co czeka, także gdy to jedyna oddana część."""
    pm = pomocnicy.Pomocnik(1, "Układ sal", "a", mocniejszy="mocny")
    c = pomocnicy_stan.zdanie([pm])
    assert c.tekst() == "Trwa trudniejsza część, to może potrwać dłużej: Układ sal"
    assert c.tekst("en", szczegol=False) == "Working on the harder part, this can take longer"
    k = pomocnicy_stan.krok(pm, Czynnosc("Szukam w sieci", "Searching the web", "x"), [pm])
    assert (k.tekst(), k.tekst("en")) == (
        "Trudniejsza część: szukam w sieci: x",
        "The harder part: searching the web: x",
    )
    zwykla = pomocnicy.Pomocnik(2, "Ceny", "b")
    assert (
        pomocnicy_stan.zdanie([pm, zwykla])
        .tekst()
        .startswith("Trwa trudniejsza część, to może potrwać dłużej (gotowe 0")
    )
    pm.bez_mocniejszego = "limitu zostało mało"  # robi ją model zlecenia, więc nie obiecujemy innego
    assert pomocnicy_stan.zdanie([pm]) is None
    assert pomocnicy_stan.krok(pm, Czynnosc("Szukam", "Searching"), [pm]).tekst() == "Szukam"


def test_jedna_czesc_i_druga_opinia_nie_sa_liczone():
    assert pomocnicy_stan.zdanie([pomocnicy.Pomocnik(1, "a", "a")]) is None
    inne = pomocnicy.Pomocnik(3, "opinia", "x", konto=SimpleNamespace(nazwa="Claude"))
    dwie = [pomocnicy.Pomocnik(1, "a", "a"), pomocnicy.Pomocnik(2, "b", "b"), inne]
    assert pomocnicy_stan.licznik(dwie) == (0, 2)
    dwie[0].gotowy = dwie[0].odebrany = True  # nie wyszło, Kamil robi to sam: nie liczymy jej jako wiecznie brakującej
    assert pomocnicy_stan.licznik(dwie) is None


def test_dopisek_czlowieka_konczy_czekanie_na_wyniki(praca):
    st, trzyma = Sterowanie(1), threading.Event()

    def uruchom(pm):
        if pm.nr == 2:
            trzyma.wait(10)
        pm.wynik = f"wynik {pm.nr}"

    praca.pomocnicy = pomocnicy.Zespol(uruchom, obudz=st.obudz)
    wywolaj(praca, "pomocnicy_zlec", czesci=czesci(2))
    threading.Timer(0.3, st.dopisz, ["pomiń drugą firmę"]).start()
    start = time.monotonic()
    wynik, blad = wywolaj(praca, "pomocnicy_wynik")
    assert not blad and time.monotonic() - start < 3
    assert "wynik 1" in wynik and "Człowiek właśnie coś dopisał" in wynik and "2 „Część 2”" in wynik
    trzyma.set()
    wynik, _ = wywolaj(praca, "pomocnicy_wynik")  # ta sama wiadomość nie budzi drugi raz
    assert "wynik 2" in wynik and "To już wszyscy" in wynik


class Dopisek(Program):
    """Kamil odpowiedział, zanim odebrał wyniki. Człowiek dopisuje, gdy praca czeka na drugą część."""

    def __init__(self, st, *, razem: bool = False):
        super().__init__()
        self.st, self.razem, self.trzyma = st, razem, threading.Event()

    def run(self, acct, req):
        if req.pomocnik and "zbadaj 2" in req.prompt:
            czekaj_az(lambda: any(r.pomocnik and "zbadaj 1" in r.prompt for r in self.zadania))
            self.st.dopisz("tylko firmy z Krakowa")
            if not self.razem:
                assert self.trzyma.wait(4), "dopisek czeka, aż skończą wszyscy pomocnicy"
        if not req.pomocnik and req.native_session and "tylko firmy z Krakowa" in req.prompt:
            self.zadania.append(req)
            self.trzyma.set()
            yield Event("session", data={"session_id": "s1"}, session_id="s1")
            yield Event("text", text="Biorę tylko Kraków.")
            yield Event("done", data={"ok": True})
            return
        yield from super().run(acct, req)


@pytest.mark.parametrize("razem", [False, True])
def test_dopisek_dochodzi_przed_wynikami_i_nic_nie_ginie(zlec, razem):
    st = Sterowanie(5)
    ad = Dopisek(st, razem=razem)
    w = zlec(ad, sterowanie=st)
    assert w.ok
    dalsze = [r.prompt for r in ad.zadania if not r.pomocnik and r.native_session]
    (dopisek,) = [t for t in dalsze if "tylko firmy z Krakowa" in t]
    (wyniki,) = [t for t in dalsze if "ustalone: zbadaj 1" in t and "ustalone: zbadaj 2" in t]  # raz i wszystkie
    if not razem:
        assert dalsze == [dopisek, wyniki] and "pomocnicy nadal pracują: 2 „Część 2”" in dopisek
    assert st.dopiski[0].dostarczona


def test_czesc_ktora_stanela_przez_limit_wraca_a_teraz_nie_jest_zlecana_drugi_raz(praca, slad):
    def uruchom(pm):
        if pm.nr == 1:
            pm.blad, pm.konto_stoi = "skończył się limit planu", True
        elif pm.nr == 2:
            pm.blad = "program się zatrzymał"
        else:
            pm.wynik = "jest"

    praca.pomocnicy = pomocnicy.Zespol(uruchom, zapisz=slad["zapisz"])
    wywolaj(praca, "pomocnicy_zlec", czesci=czesci(3))
    wynik, _ = wywolaj(praca, "pomocnicy_wynik")
    pierwszy, drugi = (next(t for t in wynik.split("\n\n") if t.startswith(f"Pomocnik {i} ")) for i in (1, 2))
    assert "skończył się limit planu" in pierwszy and "której części brakuje" in pierwszy
    assert "zleć ją jeszcze raz" in drugi and "zleć ją jeszcze raz" not in pierwszy
    assert [c["nr"] for c in slad["czesci"] if not c["stoi"]] == [
        1,
        3,
    ]  # po odnowieniu limitu rusza tylko to, co stanęło przez konto


class Zatrzymany(Program):
    """Pierwsza część gotowa, przy drugiej człowiek klika „Zatrzymaj”."""

    def __init__(self, st, *, wycofane: bool = False, gotowa=None):
        super().__init__()
        self.st, self.wycofane = st, wycofane
        self.gotowa = gotowa or (lambda: any("zbadaj 1" in str(c.szczegol) or c.czesci for c in st.pokazane))

    def run(self, acct, req):
        if self.st is not None and req.pomocnik and "zbadaj 2" in req.prompt:
            czekaj_az(self.gotowa)
            self.st.wycofane = self.wycofane
            self.st.zatrzymaj()
            yield Event("done", data={"ok": False})
            return
        yield from super().run(acct, req)


@pytest.mark.parametrize("czym", ["zlecenie", "pomocnik"])
def test_zatrzymany_pomocnik_konczy_cicho(zlec, monkeypatch, caplog, czym):
    st = Sterowanie(9)
    czesci_ = {}
    prawdziwy = wykonawca._pomocnik

    def pomocnik(pm, *a, **kw):
        czesci_[pm.nr] = pm
        return prawdziwy(pm, *a, **kw)

    class Klikniete(Program):
        def run(self, acct, req):
            if req.pomocnik and "zbadaj 2" in req.prompt:
                (st if czym == "zlecenie" else czesci_[2].sterowanie).zatrzymaj()
                yield Event("error", data={"category": "other"})
                yield Event("done", data={"ok": False})  # zabity program AI wygląda jak awaria
                return
            yield from super().run(acct, req)

    monkeypatch.setattr(wykonawca, "_pomocnik", pomocnik)
    with caplog.at_level("INFO"):
        zlec(Klikniete(odbiera=True), sterowanie=st)
        czekaj_az(lambda: czesci_[2].gotowy)
    assert czesci_[2].blad == "zatrzymany"
    assert [r for r in caplog.records if r.exc_info] == []


@pytest.mark.parametrize(
    ("kategoria", "powod", "konto_stoi"),
    [
        ("rate_limit", "skończył się limit planu ChatGPT", True),
        ("auth", "połączenie z kontem ChatGPT wygasło", True),
        ("other", "program ChatGPT nagle przestał działać", False),
    ],
)
def test_zwykly_pomocnik_mowi_dlaczego_stanal(zlec, caplog, kategoria, powod, konto_stoi):
    """Pomocnik na koncie Kamila, nie na drugim: powód i to, czy wróci, muszą dojść do Kamila."""
    wyniki = []

    class Staje(Program):
        def run(self, acct, req):
            if req.pomocnik and "zbadaj 2" in req.prompt:
                yield Event("error", data={"category": kategoria})
                yield Event("done", data={"ok": False})
                return
            for ev in super().run(acct, req):
                if ev.kind == "text" and not req.pomocnik:
                    wyniki.append(ev.text)
                yield ev

    zlec(Staje(odbiera=True), sterowanie=Sterowanie(9))
    assert powod in wyniki[0] and "ustalone: zbadaj 1" in wyniki[0] and "OpenKamil" not in wyniki[0]
    assert ("To sprawa konta AI" in wyniki[0]) is konto_stoi
    assert [r for r in caplog.records if r.exc_info] == []


@pytest.mark.parametrize("wycofane", [False, True])
def test_po_zatrzymaj_i_wznow_gotowe_czesci_zostaja(zlec, wycofane):
    st = Sterowanie(9)
    st.pokazane = []
    st.przy_czynnosci.append(st.pokazane.append)
    assert zlec(Zatrzymany(st, wycofane=wycofane), sterowanie=st).tekst == wykonawca.ZATRZYMANE
    ad = Zatrzymany(None)
    w = zlec(ad, sterowanie=Sterowanie(9))
    assert w.ok
    pytania = [r.prompt.splitlines()[0] for r in ad.zadania if r.pomocnik]
    if wycofane:  # osoba usunęła prośbę: nic po niej nie zostaje
        assert "rozdane pomocnikom" not in ad.zadania[0].prompt
    else:
        # Niedokończona część rusza od razu, więc jej zlecenie bywa pierwsze.
        glowne = next(r for r in ad.zadania if not r.pomocnik)
        assert "Gotowe: 1 „Część 1”" in glowne.prompt and pytania[0] == "zbadaj 2"


class PoZatrzymaniu(Program):
    """Następna wiadomość w oknie: `konczy` = człowiek prosi o dokończenie, inaczej pyta o coś innego."""

    def __init__(self, konczy: bool):
        super().__init__()
        self.konczy = konczy
        self.wyniki = self.nowe = ""

    def run(self, acct, req):
        if req.pomocnik:
            yield from super().run(acct, req)
            return
        self.zadania.append(req)
        p = narzedzia._praca(req.mcp_token)
        yield Event("session", data={"session_id": "s2"}, session_id="s2")
        if self.konczy:
            self.wyniki = narzedzia.wywolaj(p, "pomocnicy_wynik", {})[0]
            self.nowe = ", ".join(sorted(f.name for f in p.katalog_wynikow().iterdir() if f.is_file()))
        yield Event("text", text="Gotowe.")
        yield Event("done", data={"ok": True})


@pytest.mark.parametrize("klucz", ["aplikacja|r1", "telefon-u1-r1"])
@pytest.mark.parametrize("konczy", [True, False])
def test_po_zatrzymaj_w_oknie_czesci_czekaja_tylko_na_prosbe_o_dokonczenie(zlec, monkeypatch, klucz, konczy):
    def sterowanie():
        st = Sterowanie()
        st.slad, st.pokazane = klucz, []
        st.przy_czynnosci.append(st.pokazane.append)
        return st

    zlecone = [{"tytul": "Część 1", "polecenie": "zbadaj 1 i zrób plik"}, {"tytul": "Część 2", "polecenie": "zbadaj 2"}]
    monkeypatch.setitem(globals(), "czesci", lambda n: zlecone)  # noqa: ARG005
    st = sterowanie()

    def z_plikiem() -> bool:
        slad = slad_pracy.odczytaj(klucz)
        return slad is not None and any(c["wynik"] and c["pliki"] for c in slad.czesci)

    assert zlec(Zatrzymany(st, gotowa=z_plikiem), sterowanie=st).tekst == wykonawca.ZATRZYMANE

    ad = PoZatrzymaniu(konczy)
    w = zlec(ad, sterowanie=sterowanie())
    prompt = ad.zadania[0].prompt
    assert w.ok and "człowiek sam zatrzymał" in prompt and "rozdane pomocnikom" not in prompt
    assert "gotowe części u pomocników (weźmiesz przez pomocnicy_wynik): 1 „Część 1”" in prompt
    pytania = [r.prompt.splitlines()[0] for r in ad.zadania if r.pomocnik]
    if konczy:
        assert pytania == ["zbadaj 2"], "gotowa część nie idzie drugi raz"
        assert "ustalone: zbadaj 1" in ad.wyniki and "ustalone: zbadaj 2" in ad.wyniki
        assert "Pliki od niego: dane.xlsx" in ad.wyniki and ad.nowe == "dane.xlsx"
    else:
        assert pytania == [], "nikt nie robi zatrzymanej pracy dalej"
    assert slad_pracy.zatrzymane(klucz) is None
