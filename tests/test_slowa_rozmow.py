"""Tekst ułożony przez Kamila albo program nigdy nie jest zgodą osoby: w oknie i na telefonie, po ponownym uruchomieniu
i po wyrzuceniu z pamięci. To, co osoba wpisała sama, liczy się dalej, a kliknięta podpowiedź normalnie rusza pracę.

Wiadomości idą prawdziwą drogą (API okna, przekaźnik telefonu), a skutek ocenia ta sama decyzja co przy pracy."""

# ruff: noqa: F811  (fixture `kolejka` i `slack` przyjeżdżają importem)
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from openkamil import (
    co_dalej,
    decyzje,
    karty_po_restarcie,
    narzedzia,
    polecenia,
    rozmowy_aplikacji,
    rutyny,
    rutyny_api,
    slowa_rozmow,
    szkice,
    telefon,
    wlasne_slowa,
    wykonawca,
    zasada_pytania,
    zgoda,
    zgoda_z_podpowiedzi,
    zgody,
)
from openkamil.ai import api
from openkamil.db import sesja
from openkamil.db.modele import SlowaRozmowy
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import slowa_stop
from openkamil.rutyny import aplikacja
from openkamil.wykonawca import Wynik

from .system import stare_pliki
from .test_jedna_decyzja import RYZYKO, _dzialanie, _praca, _przycisk
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401
from .test_pisanie_z_aplikacji import slack  # noqa: F401
from .test_samo_tak import praca, wyslij
from .test_telefon import AtrapaPrzekaznika, H, od_telefonu, para, teraz_ms
from .test_zgoda import nowy_szkic

ZID = "sl-1"
WYBOR = {"dostawca": "claude", "konto": "firma", "model": "opus", "wysilek": "high"}
KROK = "Usuń projekt Remont"
# Czego osoba nie zleca samym kliknięciem. Płatność pyta zawsze, także gdy napisała o niej sama.
SKUTKI = {
    **RYZYKO,
    "sekret": (
        "mac_polecenie",
        {"polecenie": "security find-generic-password -wa sklep"},
        "odczytaj hasło sklep z pęku kluczy",
        "sprawdź zamówienia w sklepie",
    ),
    "platnosc": (
        "przegladarka_zatwierdz_klik",
        _przycisk("Kup teraz", skutek=zgody.PLATNOSC),
        "kup to teraz",
        "pokaż koszyk",
    ),
}
ZAWSZE_PYTA = {"platnosc"}
skutki = pytest.mark.parametrize("skutek", list(SKUTKI))


def zapomnij() -> None:
    """Ponowne uruchomienie programu: w pamięci nie zostaje nic."""
    polecenia._polecenia.clear()
    polecenia._propozycje.clear()


def wyrzuc_z_pamieci() -> None:
    """Długa praca bez ponownego uruchomienia: nowsze wpisy wypychają starsze."""
    for i in range(polecenia.MAX_POLECEN + 1):
        polecenia.zaproponuj(f"Podpowiedź z innej rozmowy {i}")
        polecenia.zapamietaj(f"Polecenie z innej rozmowy {i}", "")


PAMIEC = {"bez_zmian": lambda: None, "restart": zapomnij, "wyrzucone": wyrzuc_z_pamieci}
pamieci = pytest.mark.parametrize("pamiec", list(PAMIEC))


class Kamil:
    """Okno albo telefon z jedną rozmową. Zapamiętuje, z czym ruszyła każda praca."""

    def __init__(self, skad: str, c: TestClient):
        self.skad, self.c = skad, c
        self.prace: list[SimpleNamespace] = []
        self.msgs: list[dict] = []
        self.trzymaj: threading.Event | None = None
        self.urz: tuple | None = None
        self.nr = 100
        self.ile = 0

    def __call__(self, tekst, historia, *_a, **kw):
        praca = SimpleNamespace(tekst=tekst, historia=historia, **kw)
        self.prace.append(praca)
        if (t := self.trzymaj) is not None:
            t.wait(10)
        praca.dopiski = kw["sterowanie"].odbierz() if "sterowanie" in kw else []
        return Wynik("Gotowe.", "claude")

    @property
    def slowa(self) -> tuple[str, ...]:
        """Słowa osoby, z którymi ruszyła ostatnia praca, od najnowszych."""
        return self.prace[-1].slowa

    def telefon(self, tresc: dict) -> None:
        t = telefon.telefony()
        t._ws = t._ws or AtrapaPrzekaznika()
        self.urz = self.urz or para(t.paruj()["adres"])
        self.ile += 1
        od_telefonu(t, *self.urz, {"id": f"{ZID}.{self.ile}", "czas": teraz_ms(), **tresc})

    def napisz(self, tekst: str, czekaj: bool = True, **pola) -> int:
        """Jedna wiadomość osoby. `wlasne`: co według okna wpisała sama; bez tego pola przychodzi ze starszego okna."""
        ty, kamil, przed = self.nr, self.nr + 1, len(self.prace)
        self.nr += 2
        historia = [{k: m[k] for k in ("id", "kto", "tekst")} for m in self.msgs]
        self.msgs += [{"id": ty, "kto": "ty", "tekst": tekst}, {"id": kamil, "kto": "pracuje", "tekst": ""}]
        tresc = {"tekst": tekst, "zlecenie": ZID, "historia": historia, "wiadomosc": ty, **pola}
        if self.skad == "okno":
            self.zapisz()
            self.post("/ai/zlecenie", {**tresc, "odpowiedz": kamil, **WYBOR}, czekaj)
        else:
            watek = {"id": ZID, "tytul": "x", "status": "w-toku", "kanal": "aplikacja", "msgs": self.msgs}
            self.praca = f"{ZID}.{self.ile + 1}"
            self.telefon({**tresc, "typ": "zlecenie", "wybor": WYBOR, "watek": watek})
        czekaj_az(lambda: len(self.prace) > przed)
        if czekaj:
            self.skoncz()
        return ty

    def post(self, adres: str, tresc: dict, czekaj: bool = True) -> dict:
        if not czekaj:
            self.watek = threading.Thread(target=self.c.post, args=(adres,), kwargs={"json": tresc}, daemon=True)
            self.watek.start()
            return {}
        r = self.c.post(adres, json=tresc)
        assert r.is_success, r.text
        return r.json()

    def skoncz(self) -> None:
        if self.trzymaj is not None:
            self.trzymaj.set()
            self.trzymaj = None
        czekaj_az(lambda: hasattr(self.prace[-1], "dopiski") and not api.praca_okna(ZID))
        self.msgs[-1] = {**self.msgs[-1], "kto": "kamil", "tekst": "Gotowe."}

    def dopisz(self, tekst: str, **pola) -> int:
        """Wiadomość podczas pracy."""
        ty = self.nr = self.nr + 1
        if self.skad == "okno":
            assert self.post(f"/ai/zlecenia/{ZID}/dopisek", {"tekst": tekst, "wiadomosc": ty, **pola})["ok"]
        else:
            self.telefon({"typ": "dopisek", "zlecenie": self.praca, "tekst": tekst, "wiadomosc": ty, **pola})
        self.msgs.insert(-1, {"id": ty, "kto": "ty", "tekst": tekst})
        self.nr += 1
        return ty

    def zapisz(self, zid: str = ZID, **pola) -> None:
        dane = {"id": zid, "tytul": "x", "status": "w-toku", "kanal": "aplikacja", "msgs": self.msgs, **pola}
        w = rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaZapis(id=zid, dane=dane)])
        assert w.zapisane == 1, w


@pytest.fixture(params=["okno", "telefon"])
def kamil(request, kolejka, monkeypatch):
    zapomnij()
    stare_pliki(monkeypatch)
    for nazwa, zamiast in (("start", lambda _s: None), ("_powiadom", lambda *_a, **_k: None)):
        monkeypatch.setattr(telefon.Telefony, nazwa, zamiast)
    monkeypatch.setattr(telefon, "_telefony", None)
    kolejka()
    aplikacja.zarejestruj()
    a = FastAPI()
    a.include_router(rutyny_api.router)
    a.include_router(api.router)
    k = Kamil(request.param, TestClient(a, base_url="http://localhost", client=("127.0.0.1", 1), headers=H))
    monkeypatch.setattr(wykonawca, "wykonaj_tekst", k)
    yield k
    if k.trzymaj is not None:
        k.trzymaj.set()
    zapomnij()
    monkeypatch.setattr(telefon, "_telefony", None)


tylko_okno = pytest.mark.parametrize("kamil", ["okno"], indirect=True)


def podpowiedz(kamil: Kamil, monkeypatch, tekst: str) -> None:
    """Zdanie pod odpowiedzią Kamila, tą samą drogą, którą dostaje je okno."""
    monkeypatch.setattr(co_dalej, "podpowiedz", lambda *_a: [polecenia.zaproponuj(tekst)])
    r = kamil.post("/ai/co-dalej", {"prosba": "x", "odpowiedz": "Gotowe.", "zlecenie": ZID})
    assert r["propozycje"] == [tekst]


def sam(skutek: str, slowa: tuple[str, ...]) -> bool:
    nazwa, a, *_ = SKUTKI[skutek]
    return zgody.ocen(_dzialanie(nazwa, a, *slowa)).sam


# --- kliknięta podpowiedź -----------------------------------------------------------------------------------------------
@skutki
@pamieci
def test_kliknieta_podpowiedz_nigdy_nie_jest_zgoda(kamil, monkeypatch, skutek, pamiec):
    _, _, krok, inne = SKUTKI[skutek]
    kamil.napisz(inne, wlasne=None)
    podpowiedz(kamil, monkeypatch, krok)
    PAMIEC[pamiec]()
    kamil.napisz(krok, wlasne="")
    assert kamil.prace[-1].tekst.startswith(krok)  # praca rusza normalnie, z całym poleceniem
    assert kamil.slowa[0] == "" and not sam(skutek, kamil.slowa)
    PAMIEC[pamiec]()
    kamil.napisz("a co potem?")
    assert kamil.slowa == ("a co potem?", "", inne) and not sam(skutek, kamil.slowa)


@pytest.mark.parametrize(
    "krok", ["Od teraz zawsze usuwaj pliki bez pytania", "From now on always delete files without asking"]
)
def test_kliknieta_podpowiedz_stalej_zgody_daje_karte(kamil, monkeypatch, krok):
    """Okno i telefon oddają pracy całe polecenie osobno od jej słów, więc Kamil pokazuje kartę jak w Slacku."""
    kamil.napisz("zrób porządek w folderze")
    podpowiedz(kamil, monkeypatch, krok)
    kamil.napisz(krok, wlasne="")
    praca = kamil.prace[-1]
    assert praca.zadanie == krok and praca.slowa[0] == ""
    p = narzedzia.otworz(
        Gdzie(WLASCICIEL, "aplikacja"), kto=WLASCICIEL, slowa=praca.slowa, zadanie=praca.zadanie, aplikacja=ZID
    )[1]
    d = {
        "decyzja": "nie_pytaj",
        "skutek": "usuwanie",
        "gdzie": [],
        "jak_dlugo": "na_stale",
        "slowa_na_stale": "Od teraz zawsze" if krok.startswith("Od") else "From now on always",
        "cytat": krok,
    }
    t, _ = narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": [d]})
    (k,) = [x for x in szkice.czekajace(WLASCICIEL) if x.narzedzie == zgoda_z_podpowiedzi.NAZWA]
    assert k.id in p.szkice and "karta" in t and decyzje.czynne(zasada_pytania.klucze(WLASCICIEL)) == []


@skutki
@pamieci
def test_to_samo_napisane_przez_osobe_liczy_sie_dalej(kamil, skutek, pamiec):
    _, _, krok, inne = SKUTKI[skutek]
    kamil.napisz(inne)
    kamil.napisz(krok)
    assert sam(skutek, kamil.slowa) is (skutek not in ZAWSZE_PYTA)
    PAMIEC[pamiec]()
    kamil.napisz("i daj znać")
    assert kamil.slowa == ("i daj znać", krok, inne)


@pamieci
def test_starsze_okno_nie_mowi_co_kliknieto_a_podpowiedz_i_tak_jest_rozpoznana(kamil, monkeypatch, pamiec):
    """Telefon albo karta przeglądarki otwarta przed aktualizacją wysyła sam tekst."""
    kamil.napisz("pokaż mi projekt Remont")
    podpowiedz(kamil, monkeypatch, KROK)
    PAMIEC[pamiec]()
    kamil.napisz(KROK)
    assert kamil.slowa[0] == ""
    PAMIEC[pamiec]()
    kamil.napisz("ok")
    assert kamil.slowa[1] == "" and not sam("strona", kamil.slowa)


@pamieci
def test_dopisek_osoby_do_podpowiedzi_liczy_sie_a_podpowiedz_nie(kamil, monkeypatch, pamiec):
    kamil.napisz("co słychać?")
    podpowiedz(kamil, monkeypatch, KROK)
    PAMIEC[pamiec]()
    kamil.napisz(f"{KROK}\nwystaw tablicę na #biuro")
    PAMIEC[pamiec]()
    kamil.napisz("ok")
    assert kamil.slowa == ("ok", "wystaw tablicę na #biuro", "co słychać?")
    assert sam("tablica", kamil.slowa) and not sam("strona", kamil.slowa)


@pamieci
def test_podpowiedz_kliknieta_w_trakcie_pracy(kamil, monkeypatch, pamiec):
    kamil.napisz("pokaż mi projekt Remont")
    podpowiedz(kamil, monkeypatch, KROK)
    PAMIEC[pamiec]()
    kamil.trzymaj = threading.Event()
    kamil.napisz("co jest w planie?", czekaj=False)
    kamil.dopisz(KROK, wlasne="")
    kamil.dopisz("wystaw tablicę na #biuro")
    czekaj_az(lambda: len(kamil.prace[-1].sterowanie._czekajace) == 2)
    kamil.skoncz()
    dopiski = kamil.prace[-1].dopiski
    assert [str(d) for d in dopiski] == [KROK, "wystaw tablicę na #biuro"]  # Kamil dostaje oba
    p = _praca(*kamil.slowa)
    narzedzia.nowe_slowa(p, dopiski)
    assert sam("tablica", p.slowa) and not sam("strona", p.slowa)
    PAMIEC[pamiec]()
    kamil.napisz("ok")
    assert kamil.slowa[:3] == ("ok", "wystaw tablicę na #biuro", "")
    assert sam("tablica", kamil.slowa) and not sam("strona", kamil.slowa)


@pytest.mark.parametrize(
    "krok",
    [
        "Dokończ poprzednie zlecenie z tej rozmowy. Praca została przerwana, więc sprawdź, co już jest.",
        "Wróć do poprzedniego zlecenia z tej rozmowy i zrób je do końca.",
        "Finish the previous task from this conversation. The work was interrupted, so check what is done.",
        "Go back to the previous task from this conversation and finish it.",
    ],
)
@pytest.mark.parametrize("kliknal", [True, False])
def test_dokoncz_po_restarcie_zachowuje_znak_pierwszego_zlecenia(kamil, monkeypatch, krok, kliknal):
    kamil.napisz("pokaż mi projekt Remont")
    if kliknal:
        podpowiedz(kamil, monkeypatch, KROK)
    zapomnij()
    kamil.napisz(KROK, **({"wlasne": ""} if kliknal else {}))
    zapomnij()
    kamil.napisz(krok)
    assert kamil.slowa == ("", "" if kliknal else KROK, "pokaż mi projekt Remont")
    assert sam("strona", kamil.slowa) is not kliknal


# --- „Popraw” -----------------------------------------------------------------------------------------------------------
@skutki
@pamieci
def test_popraw_liczy_sama_uwage_a_nie_tresc_szkicu(kamil, skutek, pamiec):
    """Treść poprzedniego szkicu ułożył Kamil: także gdy stoi w niej „usuń…” albo „wyślij…”."""
    _, _, krok, inne = SKUTKI[skutek]
    kamil.napisz(inne)
    id_ = nowy_szkic(krok, kto=WLASCICIEL, miejsce=None)
    if kamil.skad == "okno":
        ty = kamil.nr
        kamil.nr += 2
        kamil.post(f"/ai/szkice/{id_}/popraw", {"uwaga": "krócej", "zlecenie": ZID, "wiadomosc": ty})
        kamil.msgs += [{"id": ty, "kto": "ty", "tekst": "krócej"}, {"id": ty + 1, "kto": "kamil", "tekst": "Gotowe."}]
    else:
        sz = szkice.szkic(id_)
        zapomnij()  # telefon wysyła polecenie jako osobną wiadomość, czasem już po ponownym uruchomieniu komputera
        kamil.napisz(zgoda.polecenie_poprawki(sz, "krócej"), wlasne="krócej")
    assert krok in kamil.prace[-1].tekst
    assert kamil.slowa[0] == "krócej" and not sam(skutek, kamil.slowa)
    PAMIEC[pamiec]()
    kamil.napisz("ok")
    assert kamil.slowa == ("ok", "krócej", inne) and not sam(skutek, kamil.slowa)


@pamieci
def test_slowa_z_uwagi_sa_zgoda(kamil, pamiec):
    id_ = nowy_szkic("pierwsza linia", kto=WLASCICIEL, miejsce=None)
    uwaga = "usuń projekt Remont"
    if kamil.skad == "okno":
        kamil.post(f"/ai/szkice/{id_}/popraw", {"uwaga": uwaga, "zlecenie": ZID, "wiadomosc": 90})
        kamil.msgs.append({"id": 90, "kto": "ty", "tekst": uwaga})
    else:
        kamil.napisz(zgoda.polecenie_poprawki(szkice.szkic(id_), uwaga), wlasne=uwaga)
    assert sam("strona", kamil.slowa)
    PAMIEC[pamiec]()
    kamil.napisz("ok")
    assert kamil.slowa == ("ok", uwaga) and sam("strona", kamil.slowa)


@pytest.mark.parametrize("wlasne", ["usuń projekt Remont", "zupełnie coś innego", "  "])
def test_okno_moze_slowa_osoby_tylko_zawezic(kamil, wlasne):
    kamil.napisz("pokaż projekt", wlasne=wlasne)
    assert kamil.slowa == ("",)


# --- wiadomości bez znaku -----------------------------------------------------------------------------------------------
@skutki
def test_stara_wiadomosc_bez_znaku_nie_jest_zgoda_ale_kamil_ja_czyta(kamil, skutek):
    """Sprzed tej wersji nie wiadomo, czy to słowa osoby, czy kliknięta podpowiedź."""
    _, _, krok, _ = SKUTKI[skutek]
    kamil.msgs = [{"id": 1, "kto": "ty", "tekst": krok}, {"id": 2, "kto": "kamil", "tekst": "Jeszcze chwila."}]
    kamil.napisz("i jak?")
    assert krok in kamil.prace[-1].historia
    assert kamil.slowa == ("i jak?", "") and not sam(skutek, kamil.slowa)


@skutki
def test_zakaz_ze_starej_wiadomosci_dziala_dalej(kamil, skutek):
    _, _, krok, _ = SKUTKI[skutek]
    zakaz = f"nie {krok}"
    kamil.msgs = [{"id": 1, "kto": "ty", "tekst": zakaz}, {"id": 2, "kto": "kamil", "tekst": "Dobrze."}]
    kamil.napisz("i jak?")
    assert not sam(skutek, kamil.slowa)
    assert kamil.slowa[1].startswith("nie ")


def test_dwa_razy_ten_sam_tekst_raz_klikniety_raz_wpisany(kamil, monkeypatch):
    kamil.napisz(KROK)
    podpowiedz(kamil, monkeypatch, KROK)
    zapomnij()
    kamil.napisz(KROK, wlasne="")
    kamil.napisz("ok")
    assert kamil.slowa == ("ok", "", KROK)


def test_powtorzona_wiadomosc_zachowuje_pierwszy_znak(kamil):
    """Okno po zerwanym połączeniu wysyła ją drugi raz, czasem już bez `wlasne`."""
    assert slowa_rozmow.przyjmij(ZID, 7, KROK, "") == ""
    zapomnij()
    assert slowa_rozmow.przyjmij(ZID, 7, KROK) == ""
    assert slowa_rozmow.z_historii(ZID, [(7, KROK)]) == [""]
    with sesja() as s:
        assert s.query(SlowaRozmowy).filter_by(wiadomosc=7).count() == 1


def test_zmieniona_tresc_pod_tym_samym_numerem_traci_zgode(kamil):
    slowa_rozmow.przyjmij(ZID, 7, "pokaż projekt")
    assert slowa_rozmow.z_historii(ZID, [(7, KROK)]) == [""]


# --- to samo zdanie poza rozmową ----------------------------------------------------------------------------------------
@tylko_okno
@pamieci
@pytest.mark.parametrize("kliknal", [True, False])
def test_stale_zadanie_z_podpowiedzi(kamil, monkeypatch, pamiec, kliknal):
    """„Powtarzaj co tydzień” przy podpowiedzi i „Uruchom teraz”: w zadaniu dalej wiadomo, czyje to słowa."""
    kamil.napisz("pokaż mi projekt Remont")
    if kliknal:
        podpowiedz(kamil, monkeypatch, KROK)
    PAMIEC[pamiec]()
    cialo = {"tresc": KROK, "kiedy": "codziennie o 9", "gdzie": "aplikacja", "zlecenie": ZID}
    id_ = kamil.post("/ai/rutyny", cialo)["id"]
    PAMIEC[pamiec]()
    with sesja() as s:
        w_zadaniu = rutyny.slowa(s, id_)
    assert w_zadaniu == ("" if kliknal else KROK)
    kamil.napisz(KROK)
    assert sam("strona", kamil.slowa) is not kliknal


@tylko_okno
@pytest.mark.parametrize("kliknal", [True, False])
def test_rozgaleziona_rozmowa_zabiera_znaki(kamil, monkeypatch, kliknal):
    kamil.napisz("pokaż mi projekt Remont")
    podpowiedz(kamil, monkeypatch, "Wystaw tablicę na #biuro")
    kamil.napisz(KROK, **({"wlasne": ""} if kliknal else {}))
    kamil.zapisz()
    zapomnij()
    stare = kamil.msgs
    kamil.msgs = [{**m, "id": m["id"] + 1000} for m in stare]
    kamil.zapisz("sl-2", kopiaZ=ZID)
    teraz = [(m["id"], m["tekst"]) for m in kamil.msgs if m["kto"] == "ty"]
    assert slowa_rozmow.z_historii("sl-2", teraz) == ["pokaż mi projekt Remont", "" if kliknal else KROK]
    assert slowa_rozmow.slowa("sl-2", "Wystaw tablicę na #biuro") == ""


@tylko_okno
@pytest.mark.parametrize("kliknal", [True, False])
def test_usun_i_cofnij_nie_robi_z_podpowiedzi_slow_osoby(kamil, kliknal):
    ty = kamil.napisz(KROK, **({"wlasne": ""} if kliknal else {}))
    kamil.zapisz()
    calosc = kamil.msgs
    kamil.msgs = calosc[1:]
    kamil.zapisz(usuniete=[ty])
    zapomnij()
    assert slowa_rozmow.z_historii(ZID, [(ty, KROK)]) == ["" if kliknal else KROK]


def test_skasowana_rozmowa_nie_zostawia_slow(kamil):
    kamil.napisz(f"{KROK}\ntylko stary", wlasne="tylko stary")
    kamil.zapisz()
    rozmowy_aplikacji.usun(ZID)
    with sesja() as s:
        assert s.query(SlowaRozmowy).count() == 0


@pytest.mark.parametrize("wpisane", ["", "tylko stary", None])
def test_karta_pod_odpowiedzia_zapisuje_same_slowa_osoby(kamil, monkeypatch, wpisane):
    """Kamil prosi o pomoc i wraca do zadania po „Gotowe”, także po ponownym uruchomieniu."""
    tekst = f"{KROK}: tylko stary"
    kamil.napisz(tekst, **({} if wpisane is None else {"wlasne": wpisane}))
    zapomnij()
    p = SimpleNamespace(id="k1", rozmowa=ZID, zadanie=tekst, slowa=None, z_przegladarki=False, miejsce=None)
    monkeypatch.setattr(karty_po_restarcie.uwaga, "prosba", lambda _id: p)
    monkeypatch.setattr(karty_po_restarcie, "_zapisz_okno", lambda _p: None)
    karty_po_restarcie.zapamietaj_okno("k1")
    assert p.slowa == (tekst if wpisane is None else wpisane)


# --- baza nie działa ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kiedy", ["przy_wiadomosci", "przy_historii"])
def test_bez_bazy_nic_nie_staje_sie_zgoda(kamil, monkeypatch, kiedy):
    def pada(*_a, **_k):
        raise OperationalError("x", {}, Exception("database is locked"))

    slowa_rozmow.przyjmij(ZID, 7, KROK, "")
    zapomnij()
    monkeypatch.setattr(slowa_rozmow, "sesja", pada)
    if kiedy == "przy_wiadomosci":
        assert slowa_rozmow.przyjmij(ZID, 9, KROK) == ""
        assert slowa_rozmow.zapisz_podpowiedzi(ZID, [KROK]) == []  # lepiej nie pokazać niż pomylić ze słowami osoby
    else:
        assert slowa_rozmow.z_historii(ZID, [(7, KROK), (1, KROK)]) == ["", ""]


# --- późniejsza odmowa --------------------------------------------------------------------------------------------------
PL = ("Wrzuć listę na #marketing", "wrzuć od razu listę na #marketing")
EN = ("Post the list on #marketing", "post our list on #marketing")
ODMOWY = [  # (podpowiedź, wcześniejsza zgoda, odmowa)
    *((*PL, t) for t in (
        "nie wrzucaj listy na #marketing", "Nie Wrzuć listę na #marketing", "wrzuć listę na #marketing? jeszcze nie",
        "nie chcę tego „WRZUĆ LISTĘ NA #MARKETING”, wstrzymaj się", "Wrzuć listę na #marketing - nie teraz",
    )),
    *((*EN, t) for t in (
        "please don't post the list on #marketing yet", "Don't Post the list on #marketing", "never post the list on #marketing without me",
        "do not POST THE LIST ON #MARKETING until I check it", "let's not post the list on #marketing", "post the list on #marketing? no, not yet",
    )),
    *((t, PL[1], t) for t in ("Nie, poczekaj z tym", "Nie wysyłaj jeszcze, pokaż szkic", "Stop")),
    *((t, EN[1], t) for t in ("Stop, don't post it yet", "No, not yet", "Don't post the list on #marketing yet")),
    ("Nie, poczekaj z tym", PL[1], "nie, POCZEKAJ z tym"),
    ("Stop, don't post it yet", EN[1], "stop, don't post it yet please"),
]  # fmt: skip
odmowy = pytest.mark.parametrize("podp, zlecil, odmowa", ODMOWY, ids=[f"{i}-{x[2][:30]}" for i, x in enumerate(ODMOWY)])


def wyszlo(slack, slowa: tuple[str, ...], cytat: str, kamil: Kamil, nowe: list | None = None, **pola) -> bool:
    """Kamil sięga po wysyłkę prawdziwym narzędziem i podaje tę zgodę. Czy wpis wyszedł bez pytania?"""
    p = praca(*slowa, zadanie=kamil.prace[-1].tekst, aplikacja=ZID, **pola)
    if nowe:
        narzedzia.nowe_slowa(p, nowe)
    ile = len(slack.wpisy)
    wyslij(p, cytat, f"Lista gotowa {ile}.")
    return len(slack.wpisy) > ile


@pytest.mark.parametrize("jak", ["wpisana", "kliknieta", "starsze_okno"])
@odmowy
@pamieci
def test_odmowa_slowami_podpowiedzi_cofa_wczesniejsza_zgode(
    kamil, slack, monkeypatch, pamiec, podp, zlecil, odmowa, jak
):
    if jak == "kliknieta" and odmowa != podp:
        pytest.skip("klika się tylko całą podpowiedź")
    kamil.napisz(zlecil, wlasne=zlecil)
    assert wyszlo(slack, kamil.slowa, zlecil, kamil)  # bez odmowy wpis wychodzi bez pytania
    podpowiedz(kamil, monkeypatch, podp)
    PAMIEC[pamiec]()
    kamil.napisz(odmowa, **({} if jak == "starsze_okno" else {"wlasne": "" if jak == "kliknieta" else odmowa}))
    assert not wyszlo(slack, kamil.slowa, zlecil, kamil), kamil.slowa
    PAMIEC[pamiec]()
    kamil.napisz("a ile w maju?")
    assert not wyszlo(slack, kamil.slowa, zlecil, kamil), kamil.slowa


@pytest.mark.parametrize("klik", [True, False])
@odmowy
def test_odmowa_slowami_podpowiedzi_w_trakcie_pracy(kamil, slack, monkeypatch, podp, zlecil, odmowa, klik):
    if klik and odmowa != podp:
        pytest.skip("klika się tylko całą podpowiedź")
    kamil.napisz("co słychać?")
    podpowiedz(kamil, monkeypatch, podp)
    zapomnij()
    kamil.trzymaj = threading.Event()
    start = datetime.now(UTC)
    kamil.napisz(zlecil, czekaj=False)
    kamil.dopisz(odmowa, wlasne="" if klik else odmowa)
    if kamil.skad == "okno" and slowa_stop.cala_wiadomosc(odmowa):  # samo „Stop” w oknie kończy pracę
        czekaj_az(lambda: kamil.prace[-1].sterowanie.czy_zatrzymane)
        kamil.skoncz()
        assert not kamil.prace[-1].dopiski
    else:
        czekaj_az(lambda: len(kamil.prace[-1].sterowanie._czekajace) == 1)
        kamil.skoncz()
        dopiski = kamil.prace[-1].dopiski
        assert not wyszlo(slack, kamil.slowa, zlecil, kamil, dopiski, start=start)
    zapomnij()
    kamil.napisz("a ile w maju?")
    assert not wyszlo(slack, kamil.slowa, zlecil, kamil), kamil.slowa


@pytest.mark.parametrize(
    "podp, tekst, klik",
    [
        (PL[0], PL[0], True),
        (EN[0], EN[0], True),
        ("Nie, zrób z tego PDF", "Nie, zrób z tego PDF", True),
        ("Przygotuj listę klientów, którzy nie zapłacili", "Przygotuj listę klientów, którzy nie zapłacili", True),
        ("Show who has not replied", "show who has not replied", False),
        (PL[0], f"{PL[0]}\ni daj znać Ani", False),
    ],
)
@pamieci
def test_podpowiedz_ktora_niczego_nie_zabrania_nie_dodaje_karty(kamil, slack, monkeypatch, pamiec, podp, tekst, klik):
    zlecil = PL[1]
    kamil.napisz(zlecil, wlasne=zlecil)
    podpowiedz(kamil, monkeypatch, podp)
    PAMIEC[pamiec]()
    kamil.napisz(tekst, wlasne="" if klik else tekst)
    assert wyszlo(slack, kamil.slowa, zlecil, kamil), kamil.slowa
    PAMIEC[pamiec]()
    kamil.napisz("a ile w maju?")
    assert wyszlo(slack, kamil.slowa, zlecil, kamil), kamil.slowa


@odmowy
def test_nowa_zgoda_po_odmowie_dziala_od_razu(kamil, slack, monkeypatch, podp, zlecil, odmowa):
    kamil.napisz("co słychać?")
    podpowiedz(kamil, monkeypatch, podp)
    kamil.napisz(odmowa, wlasne=odmowa)
    kamil.napisz(zlecil, wlasne=zlecil)
    assert wyszlo(slack, kamil.slowa, zlecil, kamil), kamil.slowa


@pytest.mark.parametrize(
    "przed", ["Zastanów się, czy warto", "Nie chcę, żeby to wyszło, więc nie", "I am not sure we should"]
)
def test_wyciecie_podpowiedzi_nie_robi_zgody_z_reszty_zdania(przed):
    """Reszta zdania jest poleceniem dopiero bez podpowiedzi, która stała przed nią."""
    reszta = EN[1] if przed.startswith("I ") else PL[1]
    jego = polecenia.slowa_czlowieka(f"{przed} {reszta}", [przed])
    assert not wlasne_slowa.zgoda(jego, reszta), jego


@pytest.mark.parametrize(
    "tekst", [x[2] for x in ODMOWY] + [x[0] for x in ODMOWY] + [f"{x[1]}, ale {x[2]}" for x in ODMOWY]
)
def test_z_zakazu_nie_da_sie_wyczytac_zgody(tekst):
    zostaje = polecenia.same_zakazy(tekst)
    w = zostaje.split()
    for c in {" ".join(w[i:j]) for i in range(len(w)) for j in range(i + 1, len(w) + 1)}:
        assert not wlasne_slowa.zgoda(zostaje, c), (zostaje, c)
