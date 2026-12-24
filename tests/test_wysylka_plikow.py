"""Pliki oddawane w rozmowie: cisza komunikatora to „nie wiem, czy doszło” (bez drugiej wysyłki), a gdy nie poszła tylko
część plików, człowiek słyszy które (wysylka_plikow.py)."""

import urllib.error
from pathlib import Path

import pytest
from slack_sdk.errors import SlackApiError, SlackRequestError

from openkamil import pliki_oddane, szkice, wysylka_plikow
from openkamil.kanaly.slack import BRAK_FILES_WRITE, SlackKanal
from openkamil.kanaly.teams import KANAL_BEZ_PLIKOW, BladTeams, BrakLacza
from openkamil.pamiec import NieWiadomo
from openkamil.rozmowa.model import Miejsce, Odpowiedz
from openkamil.siec import moze_poszlo
from tests.atrapa_teams import DM_ANI, KANAL, TENANT, aktywnosc, zgoda_na_plik
from tests.test_discord import JANEK, ZESPOL, dc, dm  # noqa: F401
from tests.test_rutyny_plik_dla_osoby import SZEF, czekajace, mac, poproś, prosba, przesun, swiat, zmien  # noqa: F401
from tests.test_teams_pliki import karty_plikow, obsluz_akcje, t  # noqa: F401
from tests.test_telegram import JANEK as JANEK_TG
from tests.test_telegram import ZESPOL as ZESPOL_TG
from tests.test_telegram import tg  # noqa: F401

WATEK = Miejsce("slack", "T1", "D1", "1700000000.0001")


@pytest.fixture
def pliki(tmp_path):
    k = tmp_path / "do-wyslania"
    k.mkdir()
    wynik = tuple(k / n for n in ("a.pdf", "b.pdf", "c.pdf"))
    for p in wynik:
        p.write_bytes(b"%PDF")
    return wynik


def nazwy(ps):
    return [p.name for p in ps]


# --- wspólny mechanizm ----------------------------------------------------------------------------------------------
def test_wszystkie_doszly(pliki):
    assert wysylka_plikow.po_kolei("X", pliki, lambda p: None) is None


def test_odmowa_jednego_nie_zatrzymuje_pozostalych_i_nazywa_tylko_jego(pliki):
    powod = wysylka_plikow.po_kolei("X", pliki, lambda p: "za duży" if p.name == "b.pdf" else None)
    assert nazwy(powod.poszly) == ["a.pdf", "c.pdf"] and nazwy(powod.nie_poszly) == ["b.pdf"]
    tekst = wysylka_plikow.dla_czlowieka(powod, pliki)
    assert "b.pdf" in tekst and "za duży" in tekst and "a.pdf" not in tekst and "c.pdf" not in tekst


@pytest.mark.parametrize(("blad", "pole"), [(NieWiadomo("cisza"), "niepewne"), (wysylka_plikow.BrakLacza(), None)])
def test_gdy_komunikator_milczy_nastepnych_nie_probuje(pliki, blad, pole):
    proby = []

    def wyslij(p):
        proby.append(p.name)
        if p.name == "b.pdf":
            raise blad

    powod = wysylka_plikow.po_kolei("X", pliki, wyslij)
    assert proby == ["a.pdf", "b.pdf"] and nazwy(powod.poszly) == ["a.pdf"]
    assert nazwy(powod.niepewne) == (["b.pdf"] if pole else [])
    assert nazwy(powod.nie_poszly) == (["c.pdf"] if pole else ["b.pdf", "c.pdf"])
    tekst = wysylka_plikow.dla_czlowieka(powod, pliki)
    assert ("nie wiem, czy doszło: b.pdf" in tekst) is bool(pole) and "a.pdf" not in tekst and "c.pdf" in tekst


def test_zwykly_powod_dotyczy_wszystkich(pliki):
    tekst = wysylka_plikow.dla_czlowieka("usterka po mojej stronie", pliki)
    assert "a.pdf, b.pdf, c.pdf" in tekst and "usterka po mojej stronie" in tekst


# --- Slack ----------------------------------------------------------------------------------------------------------
class KlientSlacka:
    def __init__(self, blad):
        self.blad, self.proby = blad, 0

    def files_upload_v2(self, **_):
        self.proby += 1
        raise self.blad


@pytest.mark.parametrize(
    "blad",
    [
        TimeoutError("timed out"),
        ConnectionResetError(),
        SlackApiError("x", {"ok": False, "error": "internal_error"}),
    ],
)
def test_slack_milczy(pliki, blad):
    k = KlientSlacka(blad)
    powod = SlackKanal(k).wyslij_pliki(WATEK, pliki)
    assert powod.niepewne == pliki and not powod.nie_poszly and k.proby == 1
    tekst = wysylka_plikow.dla_czlowieka(powod, pliki)
    assert "nie wiem, czy doszło: a.pdf, b.pdf, c.pdf" in tekst and "odczytać" not in tekst


@pytest.mark.parametrize(
    ("blad", "slowa"),
    [
        (urllib.error.URLError("brak DNS"), "nie mam teraz połączenia"),
        (SlackRequestError("Failed to upload a file"), "Slack nie przyjął pliku"),
        (SlackApiError("x", {"ok": False, "error": "not_in_channel"}), "nie ma na tym kanale"),
        (PermissionError("plik"), "nie dało się odczytać"),
    ],
)
def test_slack_pewna_odmowa(pliki, blad, slowa):
    powod = SlackKanal(KlientSlacka(blad)).wyslij_pliki(WATEK, pliki)
    assert slowa in powod and not isinstance(powod, wysylka_plikow.NieDoszly)


# --- Telegram i Discord ---------------------------------------------------------------------------------------------
def test_telegram_jeden_odrzucony_a_potem_cisza(tg, pliki):  # noqa: F811
    m = Miejsce("telegram", ZESPOL_TG, str(JANEK_TG["id"]), "1")
    k = tg.m.kanal()
    tg.atrapa.wgrane.clear()
    tg.atrapa.bledy["sendDocument"] = [(400, "Bad Request")]
    powod = k.wyslij_pliki(m, pliki)
    assert nazwy(powod.nie_poszly) == ["a.pdf"] and nazwy(powod.poszly) == ["b.pdf", "c.pdf"]
    tg.atrapa.wgrane.clear()
    tg.atrapa.bledy["sendDocument"] = [(502, "Bad Gateway")]
    powod = k.wyslij_pliki(m, pliki)
    assert nazwy(powod.niepewne) == ["a.pdf"] and [w[0] for w in tg.atrapa.wgrane] == ["a.pdf"]


def test_discord_cisza_nie_wysyla_drugi_raz(dc, pliki):  # noqa: F811
    dc.dodaj_serwer()
    dc.atrapa.wgrane.clear()
    dc.atrapa.bledy[f"POST /channels/{dm(JANEK)}/messages"] = [(502, None)]
    powod = dc.m.kanal().wyslij_pliki(Miejsce("discord", ZESPOL, "dm:" + dm(JANEK), "1"), pliki[:1])
    assert nazwy(powod.niepewne) == ["a.pdf"] and len(dc.atrapa.wgrane) <= 1


# --- Teams ----------------------------------------------------------------------------------------------------------
def _psuj(t, monkeypatch, blad, *, doszlo):  # noqa: F811
    prawdziwe = t.kanal._wyslij

    def wyslij(m, a):
        if a.get("attachments"):
            if doszlo:
                prawdziwe(m, a)
            raise blad
        return prawdziwe(m, a)

    monkeypatch.setattr(t.kanal, "_wyslij", wyslij)


@pytest.mark.parametrize("blad", [TimeoutError(), BladTeams(502), moze_poszlo(BladTeams(0, "cisza"))])
def test_teams_karta_mogla_dojsc_wiec_zezwol_dalej_dziala(t, pliki, monkeypatch, blad):  # noqa: F811
    t.kanal.zapamietaj(aktywnosc(t.atrapa, "1000", ""))
    _psuj(t, monkeypatch, blad, doszlo=True)
    powod = t.kanal.wyslij_pliki(Miejsce("teams", TENANT, DM_ANI, "1000"), pliki[:1])
    assert nazwy(powod.niepewne) == ["a.pdf"] and len(karty_plikow(t)) == 1
    kontekst = karty_plikow(t)[0]["content"]["acceptContext"]
    monkeypatch.undo()
    obsluz_akcje(zgoda_na_plik(t.atrapa, kontekst, nazwa="a.pdf"), t.rozmowa, t.kanal)
    assert [n for n, *_ in t.atrapa.wgrane] == ["a.pdf"]


@pytest.mark.parametrize(
    ("blad", "slowa"),
    [
        (BrakLacza(0, "brak"), "połączenia"),
        (urllib.error.URLError("brak DNS"), "połączenia"),
        (BladTeams(403), "Teams nie przyjął"),
    ],
)
def test_teams_pewna_odmowa_nie_zostawia_kopii(t, pliki, monkeypatch, blad, slowa):  # noqa: F811
    t.kanal.zapamietaj(aktywnosc(t.atrapa, "1000", ""))
    _psuj(t, monkeypatch, blad, doszlo=False)
    powod = t.kanal.wyslij_pliki(Miejsce("teams", TENANT, DM_ANI, "1000"), pliki[:1])
    assert slowa in powod and nazwy(powod.nie_poszly) == ["a.pdf"] and not powod.niepewne
    assert not [p for p in t.kanal.katalog_plikow.rglob("*") if p.is_file()]


def test_teams_plik_oddany_prywatnie_nie_jest_porazka_ani_plikiem_watku(t, pliki, monkeypatch):  # noqa: F811
    zapisane = []
    monkeypatch.setattr(pliki_oddane, "oddane", lambda m, ps, kto="": zapisane.append(nazwy(ps)))
    t.kanal.zapamietaj(aktywnosc(t.atrapa, "1000", "cześć"))
    t.wynik = Odpowiedz("Gotowe.", pliki=pliki[:1])
    r = f"{KANAL};messageid=2101"
    t.wyslij(aktywnosc(t.atrapa, "2101", "zrób", rodzaj="channel", rozmowa=r, wzmianka=True))
    tekst = t.teksty()[-1]
    assert "a.pdf: Teams pozwala" in tekst and "rozmowie prywatnej" in tekst and "nie udało" not in tekst
    assert zapisane == []


# --- rutyna „wyślij plik, gdy się zmieni” ------------------------------------------------------------------------------
def test_rutyna_po_ciszy_nie_wysyla_tej_samej_wersji_co_kwadrans(mac, monkeypatch):  # noqa: F811
    plik = mac.root / "cennik.csv"
    poproś(prosba(), plik)
    szkice.zatwierdz(czekajace()[0].id, SZEF)
    proby = []

    def cisza(m, ps):
        proby.append([p.read_text() for p in ps])
        return wysylka_plikow.NieDoszly.z("Slack", "", niepewne=ps)

    odpisane = []
    prawdziwe = mac.kanal.odpisz
    monkeypatch.setattr(mac.kanal, "wyslij_pliki", cisza)
    monkeypatch.setattr(mac.kanal, "odpisz", lambda m, x, *a, **k: (odpisane.append(x), prawdziwe(m, x, *a, **k))[1])
    zmien(plik, "a;3\n")
    przesun(mac)
    przesun(mac)
    assert proby == [["a;3\n"]]
    assert len([x for x in odpisane if "Slack nie potwierdził" in x]) == 1
    zmien(plik, "a;4\n")  # nowa wersja to nowa wysyłka
    przesun(mac)
    assert proby == [["a;3\n"], ["a;4\n"]]


@pytest.mark.parametrize("los", ["poszly", "niepewne"])
def test_rutyna_z_kanalu_teams_oddaje_prywatnie_raz(mac, monkeypatch, los):  # noqa: F811
    """Plik poszedł do rozmowy prywatnej zamiast do wątku: to nie porażka, więc nie wraca co kwadrans."""
    plik = mac.root / "cennik.csv"
    poproś(prosba(), plik)
    szkice.zatwierdz(czekajace()[0].id, SZEF)
    proby, odpisane = [], []

    def prywatnie(m, ps):
        proby.append(nazwy(ps))
        n = wysylka_plikow.NieDoszly.z("Teams", "", **{los: ps})
        n.prywatnie = "wysłałem go Tobie w rozmowie prywatnej ze mną"
        return n

    prawdziwe = mac.kanal.odpisz
    monkeypatch.setattr(mac.kanal, "wyslij_pliki", prywatnie)
    monkeypatch.setattr(mac.kanal, "odpisz", lambda m, x, *a, **k: (odpisane.append(x), prawdziwe(m, x, *a, **k))[1])
    zmien(plik, "a;3\n")
    przesun(mac)
    przesun(mac)
    assert len(proby) == 1
    assert len(odpisane) == 1 and "się zmienił" in odpisane[0] and "rozmow" in odpisane[0]
    assert "Wyżej" not in odpisane[0] and "nie udało" not in odpisane[0]


def test_los_plikow_jest_tez_po_angielsku_a_nazwy_doslowne():
    a, b, c = Path("oferta {nowa}.pdf"), Path("umowa.docx"), Path("tej rozmowy")
    powod = wysylka_plikow.NieDoszly.z("Teams", "Teams przestał odpowiadać", niepewne=(a,), nie_poszly=(b, c))
    tekst = wysylka_plikow.dla_czlowieka(powod, (a, b, c))
    assert "nie wiem, czy doszło: oferta {nowa}.pdf" in tekst and "umowa.docx, tej rozmowy" in tekst
    assert "whether this arrived: oferta {nowa}.pdf" in tekst.en and "umowa.docx, tej rozmowy" in tekst.en
    assert "Teams stopped responding" in tekst.en and "Uwaga" not in tekst.en


@pytest.mark.parametrize(
    "powod",
    [
        "pliku nie dało się odczytać na tym komputerze",
        "plik a.pdf jest większy niż 1 GB, a tyle Slack przyjmuje w jednym pliku",
        "nie mam teraz połączenia: Slack",
        BRAK_FILES_WRITE,
        KANAL_BEZ_PLIKOW,
    ],
)
def test_kazdy_powod_ma_angielskie_slowa(powod):
    tekst = wysylka_plikow.dla_czlowieka(powod, (Path("a.pdf"),))
    assert powod in tekst and powod not in tekst.en and "a.pdf" in tekst.en


def test_los_plikow_po_angielsku():
    """Kto pisze po angielsku, dostaje całe zdanie o plikach po angielsku; nazwy plików zostają dosłowne."""
    from pathlib import Path

    from openkamil import jezyk_okna, wysylka_plikow
    from openkamil.kanaly import teams

    a, b, c = Path("Umowa Łódź.pdf"), Path("b.xlsx"), Path("c.docx")
    los = wysylka_plikow.NieDoszly.z("Teams", "Teams przestał odpowiadać", poszly=[a], niepewne=[b], nie_poszly=[c])
    los.prywatnie = teams.PLIK_W_PRYWATNEJ
    los_pl = wysylka_plikow.dla_czlowieka(los, (a, b, c))
    assert (
        "nie wiem, czy doszło: b.xlsx. Teams tego nie potwierdził" in los_pl and "Plik c.docx jest zapisany" in los_pl
    )
    assert los_pl.en.startswith("Umowa Łódź.pdf: Teams lets bots") and "b.xlsx. Teams didn’t confirm it" in los_pl.en
    assert "(Teams stopped responding). The file c.docx is saved" in los_pl.en
    for powod in (
        "Slack nie potwierdził, czy plik doszedł",
        "nie mam teraz połączenia: Discord",
        "usterka po mojej stronie",
    ):
        z = wysylka_plikow.dla_czlowieka(powod, (b,))
        assert f"({powod})" in z and powod not in z.en
    for z in (
        "Plik a.pdf już wysłałem, jest w Twoim OneDrive.",
        "Plik a.pdf już wysyłałem, więc nie wysyłam go drugi raz. Jeśli za chwilę nie będzie go w Twoim OneDrive, "
        "poproś mnie o niego jeszcze raz.",
        "Nie wiem, czy plik a.pdf doszedł, bo OneDrive tego nie potwierdził. Nie wysyłam go drugi raz, żeby nie było "
        "dwóch. Sprawdź tutaj: https://x.sharepoint.com/a.pdf\n\nJeśli go tam nie ma, poproś mnie o niego jeszcze raz.",
        "Nie wiem, czy plik a.pdf doszedł, bo OneDrive tego nie potwierdził. Nie wysyłam go drugi raz, żeby nie było "
        "dwóch. Sprawdź w swoim OneDrive.\n\nJeśli go tam nie ma, poproś mnie o niego jeszcze raz.",
    ):
        en = jezyk_okna.po_angielsku(z, karta=True)
        assert "a.pdf" in en and "OneDrive" in en and not {"Plik", "plik", "Sprawdź", "Jeśli"} & set(en.split()), en
