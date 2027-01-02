"""Kamil na serwerze jednej osoby (naszym i jej własnym) ma to samo co w aplikacji. Każda różnica w narzędziach jest tu
wypisana z powodem: nowe narzędzie, którego serwer nie dostanie, zatrzyma ten test."""

import json
import sys

import pytest

from openkamil import komputer, narzedzia, pamiec_procesow
from openkamil.__main__ import migruj
from openkamil.ai.logowanie import LogowanieAi
from openkamil.config import ustawienia
from openkamil.pamiec import WLASCICIEL, Gdzie, zapisz_fakt
from openkamil.poczta import konta
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce
from openkamil.wykonawca import wykonaj_tekst
from tests.providers.helpers import fake_adapter, new_store

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="Kamil na serwerze działa w kontenerze z Linuksem; na Windowsie jest tylko aplikacja",
)

APLIKACJA = {
    "PRZEGLADARKA_MOST": "http://127.0.0.1:9/most",
    "PRZEGLADARKA_KLUCZ": "klucz",
    "DYSK_FOLDERY": '["/tmp"]',
}
NASZ = {"TRYB_DOSTAWCOW": "kamil_hosted", "KONTENER_DEDYKOWANY": "true"}
WLASNY = {"WLASNY_SERWER": "true", "KONTENER_DEDYKOWANY": "true"}
TRYBY = {"aplikacja": APLIKACJA, "nasz": NASZ, "wlasny": WLASNY}
WSPOLNE = {"brama": NASZ | {"BRAMA_SEKRET": "sekret"}, "bez_maszyny": {"TRYB_DOSTAWCOW": "kamil_hosted"}}

# --- różnice i ich powody ---------------------------------------------------------------------------------------------
FOLDERY = "foldery komputera osoby: serwer ich nie widzi, plik wrzuca się w panelu albo w Slacku"
EKRAN = "ekran komputera osoby: serwer go nie ma"
MAC = "programy macOS na komputerze osoby (Kalendarz, Kontakty, powiadomienia, schowek)"
HASLA = "Hasła Kamila trzyma aplikacja; na serwerze osoba loguje się sama przez „Przejmij przeglądarkę”"
SIEC = "sieć obok serwera jest nasza, nie osoby, więc nie ma na nią zgód"
ADRES = "kalendarz przez tajny adres zamiast programu Kalendarz z Maca"

TYLKO_APLIKACJA = {
    **dict.fromkeys(("arkusz_czytaj", "dysk_cofnij", "dysk_lista", "dysk_otworz", "dysk_zmien"), FOLDERY),
    **dict.fromkeys(
        (
            "ekran_drzewo",
            "ekran_klawisz",
            "ekran_kliknij",
            "ekran_kroki",
            "ekran_menu",
            "ekran_nagraj",
            "ekran_okna",
            "ekran_okno",
            "ekran_otworz",
            "ekran_otworz_program",
            "ekran_popros_o_zgode",
            "ekran_przeciagnij",
            "ekran_wpisz",
            "ekran_wybierz_plik",
            "ekran_zatwierdz_i_zapisz",
            "ekran_zatwierdz_krok",
            "ekran_zrzut",
        ),
        EKRAN,
    ),
    **dict.fromkeys(
        ("mac_kalendarz", "mac_kalendarz_zmien", "mac_kontakty", "mac_polecenie", "mac_powiadom", "mac_schowek"), MAC
    ),
    **dict.fromkeys(
        ("przegladarka_hasla", "przegladarka_wpisz_haslo", "przegladarka_wpisz_kod", "przegladarka_zaloguj"), HASLA
    ),
}
BRAK = {"nasz": TYLKO_APLIKACJA | dict.fromkeys(("powloka_adresy", "powloka_zezwol_adres"), SIEC)}
BRAK["wlasny"] = TYLKO_APLIKACJA
TYLKO_SERWER = dict.fromkeys(("kalendarz", "kalendarz_odlacz", "kalendarz_podlacz"), ADRES)


# --- kto zleca --------------------------------------------------------------------------------------------------------
def _praca(kto: str, kanal: str, rozmowa: str, **g) -> narzedzia.Praca:
    osoba = f"{kanal}:T1:{kto}"
    gdzie = Gdzie(WLASCICIEL if kto == "UWLASC" else osoba, f"{kanal}:T1", autor=kto, **g)
    return narzedzia.Praca(gdzie, kto=osoba, miejsce=Miejsce(kanal, "T1", rozmowa, "1"))


WLASCICIELA = {
    "panel": lambda: narzedzia.Praca(Gdzie(prywatna=True), aplikacja=""),
    "slack_prywatnie": lambda: _praca("UWLASC", "slack", "D1", prywatna=True),
    "teams_prywatnie": lambda: _praca("UWLASC", "teams", "a:1", prywatna=True),
}
INNYCH = {
    "slack_prywatnie": lambda: _praca("UKOLEGA", "slack", "D2", prywatna=True),
    "slack_kanal": lambda: _praca("UKOLEGA", "slack", "C2"),
    "slack_zamkniety": lambda: _praca("UKOLEGA", "slack", "G2", widzowie=("slack:T1:UOLA",)),
    "teams_prywatnie": lambda: _praca("UKOLEGA", "teams", "a:2", prywatna=True),
    "teams_kanal": lambda: _praca("UKOLEGA", "teams", "C2"),
    "spoza_zespolu": lambda: _praca("UGOSC", "slack", "C3", zewnetrzna=True),
}


@pytest.fixture
def tryb(tmp_path, monkeypatch):
    """Przełącza Kamila na aplikację na Macu albo na serwer z Linuksem. Skrzynka pocztowa właściciela jest podłączona."""

    def ustaw(nazwa: str) -> None:
        for k in {k for t in (*TRYBY.values(), *WSPOLNE.values()) for k in t}:
            monkeypatch.delenv(f"OPENKAMIL_{k}", raising=False)
        for k, v in ({"PRZEGLADARKA": "true"} | (TRYBY | WSPOLNE)[nazwa]).items():
            monkeypatch.setenv(f"OPENKAMIL_{k}", v)
        ustawienia.cache_clear()
        monkeypatch.setattr(sys, "platform", "darwin" if nazwa == "aplikacja" else "linux")
        monkeypatch.setattr(pamiec_procesow, "LINUX", nazwa != "aplikacja")

    migruj()
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    monkeypatch.setattr(spoznienie, "DOCKER", tmp_path / "nie_ma")
    skrzynka = konta.Konto("m1", "biuro@firma.example", "Biuro", "i.example", 993, "s.example", 465, "biuro")
    monkeypatch.setattr(konta, "lista", lambda osoba=WLASCICIEL: [skrzynka] if osoba in (None, WLASCICIEL) else [])
    yield ustaw
    ustawienia.cache_clear()


def zestaw(p: narzedzia.Praca) -> set[str]:
    return {n.nazwa for n in narzedzia.NARZEDZIA if n.dostepne(p)}


# --- te same narzędzia ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("gdzie", ["nasz", "wlasny"])
@pytest.mark.parametrize("kto", WLASCICIELA)
def test_wlasciciel_ma_na_serwerze_to_samo_co_w_aplikacji(tryb, gdzie, kto):
    tryb("aplikacja")
    w_aplikacji = zestaw(WLASCICIELA[kto]())
    tryb(gdzie)
    na_serwerze = zestaw(WLASCICIELA[kto]())
    assert w_aplikacji - na_serwerze == set(BRAK[gdzie]), "dopisz powód albo włącz to narzędzie na serwerze"
    assert na_serwerze - w_aplikacji == set(TYLKO_SERWER)
    assert {"pamiec_zapisz", "zrodla_sprawdz", "przegladarka_otworz", "plik_czytaj", "kod_uruchom"} <= na_serwerze


@pytest.mark.parametrize("gdzie", ["nasz", "wlasny"])
@pytest.mark.parametrize("kto", INNYCH)
def test_inna_osoba_ma_na_serwerze_najwyzej_to_co_przy_aplikacji(tryb, gdzie, kto):
    tryb("aplikacja")
    w_aplikacji = zestaw(INNYCH[kto]())
    tryb(gdzie)
    p = INNYCH[kto]()
    na_serwerze = zestaw(p)
    assert na_serwerze - w_aplikacji <= set(TYLKO_SERWER)
    assert w_aplikacji - na_serwerze <= set(BRAK[gdzie])
    assert not {"powloka_zezwol_adres", "powloka_adresy"} & na_serwerze


# --- granice między osobami -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("gdzie", TRYBY)
@pytest.mark.parametrize("kto", INNYCH)
def test_cudza_skrzynka_zamknieta(tryb, monkeypatch, gdzie, kto):
    tryb(gdzie)
    otwarte = []
    monkeypatch.setattr(konta, "konto", lambda *a, **_k: otwarte.append(a))
    p = INNYCH[kto]()
    for nazwa, arg in (("poczta_szukaj", {"zapytanie": "faktura"}), ("poczta_czytaj", {"uid": "1"})):
        assert nazwa in {n.nazwa for n in narzedzia.NARZEDZIA}
        tekst, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": arg})
        assert blad or "niedostępne" in tekst, tekst
    assert not otwarte


@pytest.mark.parametrize("gdzie", TRYBY)
def test_prywatne_rzeczy_wlasciciela_nie_ida_do_innych(tryb, gdzie):
    tryb(gdzie)
    zapisz_fakt(WLASCICIELA["slack_prywatnie"]().gdzie, "Marża na hurtowni Demo to 31 procent.", "osoba")
    pytanie = {"zapytanie": "marża hurtownia Demo"}
    assert "31 procent" in narzedzia.wywolaj(WLASCICIELA["slack_prywatnie"](), "pamiec_szukaj", pytanie)[0]
    for kto in INNYCH.values():
        assert "31 procent" not in narzedzia.wywolaj(kto(), "pamiec_szukaj", pytanie)[0]


# --- całe zlecenie ----------------------------------------------------------------------------------------------------
@pytest.fixture
def zlec(tryb, tmp_path, monkeypatch):
    """Zlecenie na koncie zalogowanym u Kamila, a nie na tym komputerze; zwraca, co dostał program AI."""
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    uslugi = []

    def f(gdzie: str, p: narzedzia.Praca | None = None) -> dict:
        tryb(gdzie)
        store, u = new_store(), ustawienia()
        usluga = LogowanieAi(
            store, {"claude": fake_adapter("claude", store)}, tryb=u.tryb_dostawcow, kontener_dedykowany=True
        )
        uslugi.append(usluga)
        konto = store.account("claude", "lokalny", "lokalny")
        monkeypatch.setattr(usluga, "konto_do_pracy", lambda *_a, **_k: ("claude", usluga.adaptery["claude"], konto))
        zrzut = tmp_path / "zrzut.json"
        kontekst = {"gdzie": p.gdzie, "zlecajacy": p.kto, "miejsce": p.miejsce} if p else {}
        w = wykonaj_tekst(f"DUMPENV:{zrzut}", usluga=usluga, katalog_pracy=tmp_path / "praca", **kontekst)
        assert w.ok, w.tekst
        d = json.loads(zrzut.read_text())
        return {"argv": " ".join(d["argv"]), "lista": d["pliki"].get("--settings", ""), "prompt": d["prompt"]}

    yield f
    for u in uslugi:
        u.zamknij()


@pytest.mark.parametrize("gdzie", ["nasz", "wlasny"])
@pytest.mark.parametrize("kto", ["wlasciciel", "inna_osoba"])
def test_zlecenie_na_serwerze_ma_narzedzia_pamiec_i_internet(zlec, gdzie, kto):
    w = zlec(gdzie, INNYCH["slack_kanal"]() if kto == "inna_osoba" else None)
    assert "mcp__kamil__pamiec_zapisz" in w["lista"] and "--mcp-config" in w["argv"]
    assert "WebSearch,WebFetch" in w["argv"] and '"WebSearch", "WebFetch"' in w["lista"]
    assert "pracujesz na serwerze" in w["prompt"] and "wrzucił go w panelu Kamila albo w Slacku" in w["prompt"]
    for klamstwo in ("nie masz narzędzi", "po zainstalowaniu aplikacji", "Pełny Kamil"):
        assert klamstwo not in w["prompt"]


@pytest.mark.parametrize("gdzie", WSPOLNE)
def test_wspolny_serwer_zostaje_zamkniety(zlec, gdzie):
    w = zlec(gdzie, WLASCICIELA["slack_prywatnie"]())
    assert (
        w["lista"] == ""
        and "--settings" not in w["argv"]
        and "--mcp-config" not in w["argv"]
        and "WebFetch" not in w["argv"]
    )
    assert "nie masz narzędzi, pamięci, plików ani internetu" in w["prompt"]
    assert not ustawienia().pelny_kamil


def test_w_aplikacji_nie_ma_dopisku_o_serwerze(zlec):
    w = zlec("aplikacja")
    assert "mcp__kamil__pamiec_zapisz" in w["lista"] and "pracujesz na serwerze" not in w["prompt"]
