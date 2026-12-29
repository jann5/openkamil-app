"""Żywa tablica (tablica.py, kanaly/slack_tablica.py): jedna wiadomość na kanale, która idzie za listą. Slack jest na
niby, ale odrzuca bloki tak jak prawdziwy i pamięta wiadomości, więc widać, co człowiek naprawdę by zobaczył."""

import json
import re
import threading
from datetime import timedelta
from urllib.error import URLError

import pytest
from sqlalchemy import select

from openkamil import kopia_danych, listy, narzedzia, szkice, tablica
from openkamil import tablica_narzedzia as tn
from openkamil.db import sesja
from openkamil.db.modele import Tablica, WierszListy, ZmianaListy
from openkamil.kanaly import slack_tablica
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_zbieranie import IMIONA, SZEF, Slack, biuro, blad, tresc  # noqa: F401

KANAL = "C1ZESPOL"
MOJE = Gdzie(WLASCICIEL, "slack:T1", prywatna=True)
ANIA = Gdzie("slack:T1:U_ANIA", "slack:T1", prywatna=True)
KOLUMNY = [
    {"nazwa": "Zadanie", "typ": "tekst"},
    {"nazwa": "Kto", "typ": "tekst"},
    {"nazwa": "Do kiedy", "typ": "data"},
    {"nazwa": "Zrobione", "typ": "tak_nie"},
    {"nazwa": "Notatka", "typ": "tekst"},
]
ZADANIA = [
    {"Zadanie": "Wysłać umowę", "Kto": "Ania", "Do kiedy": "2026-12-14", "Zrobione": False, "Notatka": "pilne"},
    {"Zadanie": "Zamówić stoły", "Do kiedy": "2026-12-16", "Zrobione": False},
    {"Zadanie": "Policzyć budżet", "Kto": "Bob", "Zrobione": False},
    {"Zadanie": "Zaprosić gości", "Kto": "Ewa", "Zrobione": True},
]


def _sprawdz(bloki: list[dict]) -> None:
    """Te same granice, przy których Slack odsyła invalid_blocks."""
    dobre = len(bloki) <= 50 and len({b["block_id"] for b in bloki if "block_id" in b}) == sum(
        "block_id" in b for b in bloki
    )
    for b in bloki:
        dobre &= len(b.get("block_id", "")) <= 255
        if b["type"] == "header":
            dobre &= 0 < len(b["text"]["text"]) <= 150
        if b["type"] == "section":
            dobre &= 0 < len(b["text"]["text"]) <= 3000
        if b["type"] == "table":
            znaki = len(re.sub(r'"(type|text|url|elements)"', "", json.dumps(b["rows"], ensure_ascii=False)))
            dobre &= len(b["rows"]) <= 100 and max(map(len, b["rows"])) <= 20 and znaki < 40_000
        for e in b.get("elements", []) if b["type"] == "actions" else []:
            for o in e.get("options", []):
                opis = o.get("description", {}).get("text", "x")
                dobre &= 0 < len(o["text"]["text"]) <= 75 and 0 < len(opis) <= 75 and len(o["value"]) <= 150
            dobre &= len(e.get("options", [])) <= 10
    if not dobre:
        raise blad("invalid_blocks")


class SlackTablic(Slack):
    def __init__(self):
        super().__init__()
        self.okna: list[dict] = []
        self.zmian = 0
        self.przy_zmianie: Exception | None = None
        self.zna_tabele = True

    def auth_test(self):
        return {"user_id": "U_KAMIL", "user": "kamil", "url": "https://firma.slack.com/"}

    def _przyjmij(self, blocks):
        _sprawdz(blocks or [])
        if not self.zna_tabele and any(b["type"] == "table" for b in blocks or []):
            raise blad("invalid_blocks")

    def chat_postMessage(self, channel, text, blocks=None, **p):
        self._przyjmij(blocks)
        return super().chat_postMessage(channel, text, blocks, **p)

    def chat_update(self, channel, ts, text, blocks=None, **_):
        if self.przy_zmianie:
            raise self.przy_zmianie
        self._przyjmij(blocks)
        if not any((w["channel"], w["ts"]) == (channel, ts) for w in self.wiadomosci):
            raise blad("message_not_found")
        self.zmian += 1
        super().chat_update(channel, ts, text, blocks)

    def views_open(self, trigger_id, view):  # noqa: ARG002
        assert len(view["blocks"]) <= 100 and len(view["title"]["text"]) <= 24
        self.okna.append(view)

    def na(self, rozmowa: str = KANAL) -> list[dict]:
        return [w for w in self.wiadomosci if w["channel"] == rozmowa]


@pytest.fixture
def b(biuro, monkeypatch):  # noqa: F811
    biuro.slack = SlackTablic()
    monkeypatch.setattr(tablica, "_teraz", biuro.zegar)
    monkeypatch.setattr(tablica, "_w_tle", lambda praca: praca())
    monkeypatch.setattr(tablica.time, "sleep", lambda _: None)
    monkeypatch.setattr(tablica, "_ostatnie", type(tablica._ostatnie)())
    yield biuro
    biuro.spokoj()  # po zgodzie rusza zlecenie z dalszym ciągiem; kończy się, zanim zniknie baza


# --- pomoc ----------------------------------------------------------------------------------------------------------
def praca(rozmowa: str = KANAL, g: Gdzie = MOJE, kto: str = SZEF):
    m = Miejsce("slack", "T1", rozmowa, "1.1")
    _, p = narzedzia.otworz(g, kto=kto, miejsce=m)
    p.slowa = ("zapisz to na listę dla zespołu",)
    return p


def lista(wiersze=ZADANIA, zakres="zespol", nazwa="Targi", kolumny=KOLUMNY, g=MOJE, rozmowa="D_U_SZEF"):
    ks = listy.kolumny(kolumny)
    podane = listy.z_obiektow(ks, wiersze) if wiersze else None
    w, _ = listy.zaloz(g, Miejsce("slack", "T1", rozmowa, ""), nazwa, ks, zakres=zakres, podane=podane)
    return w


def wolaj(p, nazwa: str, a: dict) -> tuple[str, bool]:
    """Narzędzia z katalogu Kamil woła tak samo jak każde inne spoza stałego zestawu."""
    if nazwa in ("lista_zapisz", tn.WYSTAW):
        return narzedzia.wywolaj(p, nazwa, a)
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a})


def zmien(**a) -> None:
    p = praca("D_U_SZEF")
    if a.get("dla_zespolu"):  # udostępnić listę może tylko jej osoba, własnymi słowami
        p.slowa = ("Niech lista Targi będzie dla całego zespołu",)
        p.zadanie = p.slowa[0]
    wynik, zle = wolaj(p, a.pop("co", "lista_zmien"), {"lista": "Targi"} | a)
    assert not zle, wynik


def karta(p=None, **a):
    p = p or praca()
    wynik, zle = narzedzia.wywolaj(p, tn.WYSTAW, {"lista": "Targi"} | a)
    assert not zle, wynik
    return next(s for s in szkice.czekajace(p.kto) if s.narzedzie == tn.WYSTAW)


def wystaw(p=None, **a) -> Tablica:
    p = p or praca()
    szkice.zatwierdz(karta(p, **a).id, p.kto)
    return tablica.wszystkie()[-1]


def nie(p=None, nazwa=tn.WYSTAW, **a) -> str:
    wynik, zle = wolaj(p or praca(), nazwa, a if nazwa != tn.WYSTAW else {"lista": "Targi"} | a)
    assert zle, wynik
    return wynik


def zapisz(w, wiersze) -> str:
    wynik, zle = narzedzia.wywolaj(praca("D_U_SZEF"), "lista_zapisz", {"lista": w.nazwa, "wiersze": wiersze})
    assert not zle, wynik
    return wynik


def pola(w: dict) -> list[dict]:
    return [e | {"block_id": x["block_id"]} for x in w["blocks"] if x["type"] == "actions" for e in x["elements"]
            if e["type"] == "checkboxes"]  # fmt: skip


def zaznaczone(w: dict) -> set[int]:
    return {int(o["value"]) for e in pola(w) for o in e.get("initial_options", [])}


def napisy(w: dict) -> dict[str, str]:
    return {o["text"]["text"]: o.get("description", {}).get("text", "") for e in pola(w) for o in e["options"]}


_czas = iter(range(1, 100_000))


def ruch(b, osoba: str, e: dict, wybrane: set[int], w: dict, kiedy: float | None = None) -> None:
    """Slack przysyła wszystkie zaznaczone pola bloku, taki jaki osoba miała na ekranie."""
    opcje = [o for o in e["options"] if int(o["value"]) in wybrane]
    a = {"action_id": e["action_id"], "block_id": e["block_id"], "selected_options": opcje}
    body = {
        "user": {"id": osoba},
        "team": {"id": "T1"},
        "container": {"channel_id": w["channel"], "message_ts": w["ts"]},
        "actions": [a | {"action_ts": str(kiedy or next(_czas))}],
    }
    slack_tablica.klik(body, b.slack)


def odhacz(b, nr: int, osoba: str = "U_ANIA", w: dict | None = None) -> None:
    w = w or b.slack.na()[0]
    e = next(e for e in pola(w) if any(o["value"] == str(nr) for o in e["options"]))
    byly = {int(o["value"]) for o in e.get("initial_options", [])}
    ruch(b, osoba, e, byly ^ {nr}, w)


def _wiersz(s, lista_: int, nr: int) -> WierszListy:
    return s.scalars(select(WierszListy).where(WierszListy.lista == lista_, WierszListy.nr == nr)).one()


def zrobione(w) -> set[int]:
    with sesja() as s:
        q = select(WierszListy).where(WierszListy.lista == w.id)
        return {x.nr for x in s.scalars(q) if json.loads(x.dane).get("Zrobione") is True}


def idz(b, **ile) -> None:
    b.zegar.teraz += timedelta(**ile)
    b.h.krok()


# --- zgoda i wygląd -------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_karta_mowi_co_zobaczy_kanal_a_bez_zgody_nic_nie_wychodzi(b):
    lista()
    sz = karta(tytul="Targi w Poznaniu", wstep="Spotkanie w czwartki")
    for slowo in ("Targi w Poznaniu", "Zadanie, Kto, Do kiedy, Zrobione, Notatka", "Do zrobienia: 3, zrobione: 1",
                  "Wysłać umowę", "Odhaczać może każda osoba", "bez pytania Cię", "nowa zgoda"):  # fmt: skip
        assert slowo in sz.podglad, sz.podglad
    idz(b, minutes=30)
    assert b.slack.wiadomosci == [] and tablica.wszystkie() == []


@pytest.mark.usefixtures("najpierw_karta")
def test_tablica_pokazuje_najpilniejsze_kto_do_kiedy_i_skad_dane(b):
    lista()
    wystaw()
    (w,) = b.slack.na()
    t = tresc(w)
    assert w["blocks"][0]["text"]["text"] == "Targi"
    assert t.index("Po terminie") < t.index("Na dziś") < t.index("Bez terminu") < t.index("Ostatnio zrobione")
    assert "Zrobione: 1 z 4" in t and "po terminie: 1" in t
    assert "Odświeżone: <!date^" in t and "Dane: lista „Targi” u Kamila" in t
    n = napisy(w)
    assert n["Wysłać umowę"] == "Ania · miało być do: pon 14.12 · pilne" and n["Zamówić stoły"].startswith("bez osoby")
    assert zaznaczone(w) == {4}


@pytest.mark.usefixtures("najpierw_karta")
def test_pusta_lista_i_pierwsza_pozycja(b):
    x = lista([])
    wystaw()
    (w,) = b.slack.na()
    assert slack_tablica.PUSTA in tresc(w)
    assert "żywa tablica w Slacku odświeży się sama" in zapisz(x, [{"Zadanie": "Kupić kawę"}])
    assert "Kupić kawę" in napisy(w) and slack_tablica.PUSTA not in tresc(w) and len(b.slack.na()) == 1


@pytest.mark.usefixtures("najpierw_karta")
def test_wybor_zamiast_tak_nie_i_kolumny_do_wyboru(b):
    ks = [{"nazwa": "Zadanie"}, {"nazwa": "Etap", "typ": "wybor", "opcje": ["nowe", "w toku", "gotowe"]},
          {"nazwa": "Koszt", "typ": "kwota"}]  # fmt: skip
    x = lista([{"Zadanie": "Baner", "Etap": "w toku", "Koszt": "1234,5"}], kolumny=ks)
    assert "nowe, w toku, gotowe" in nie(zrobione="Etap")
    sz = karta(zrobione="Etap", zrobione_gdy="Gotowe", kolumny=["Zadanie"])
    assert "Etap: gotowe" in sz.podglad and "Koszt" not in sz.podglad
    szkice.zatwierdz(sz.id, SZEF)
    (w,) = b.slack.na()
    assert "Koszt" not in json.dumps(w["blocks"]) and "1234" not in json.dumps(w["blocks"])
    odhacz(b, 1)
    with sesja() as s:
        assert json.loads(_wiersz(s, x.id, 1).dane)["Etap"] == "gotowe"
    odhacz(b, 1)  # pomyłka: wraca etap sprzed odhaczenia
    with sesja() as s:
        assert json.loads(_wiersz(s, x.id, 1).dane)["Etap"] == "w toku"


@pytest.mark.usefixtures("najpierw_karta")
def test_piecdziesiat_i_dwiescie_pozycji(b):
    dlugie = "Bardzo długa nazwa zadania, której nikt nie skrócił, a na tablicy nie ma na nią miejsca nr "
    lista([{"Zadanie": f"{dlugie}{i}", "Do kiedy": f"2026-12-{10 + i % 20:02d}"} for i in range(200)])
    wystaw()
    (w,) = b.slack.na()
    assert len(napisy(w)) <= 50 and sum(len(e["options"]) for e in pola(w)) == 50
    assert "Tu widać 50 najpilniejszych z 200." in tresc(w) and len(w["blocks"]) < 30
    (guzik,) = [e for x in w["blocks"] if x["type"] == "actions" for e in x["elements"] if e["type"] == "button"]
    assert guzik["text"]["text"] == "Cała lista (200)"
    body = {"user": {"id": "U_BOB"}, "team": {"id": "T1"}, "trigger_id": "x",
            "container": {"channel_id": KANAL, "message_ts": w["ts"]}, "actions": [guzik]}  # fmt: skip
    slack_tablica.cala(body, b.slack)
    okno = json.dumps(b.slack.okna[0], ensure_ascii=False)
    assert all(f"miejsca nr {i} " in okno for i in range(200))
    slack_tablica.cala(body | {"user": {"id": "U_EWA"}}, b.slack)  # spoza kanału
    assert len(b.slack.okna) == 1 and b.slack.szeptem == [("U_EWA", slack_tablica.NIE_Z_KANALU)]


# --- zwykła tabela --------------------------------------------------------------------------------------------------
WYNIKI = [{"nazwa": "Tydzień"}, {"nazwa": "Sprzedaż", "typ": "kwota"}, {"nazwa": "Link"}]


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("zna_tabele", [True, False])
def test_wyniki_tygodnia_sa_tabela_takze_w_starszym_slacku(b, zna_tabele):
    b.slack.zna_tabele = zna_tabele
    x = lista([{"Tydzień": "50", "Sprzedaż": "12500", "Link": "https://firma.example/r50"}], kolumny=WYNIKI)
    assert "bez odhaczania" in karta().podglad
    wystaw()
    (w,) = b.slack.na()
    t = json.dumps(w["blocks"], ensure_ascii=False)
    assert "12\u00a0500,00" in t and ("table" in {q["type"] for q in w["blocks"]}) == zna_tabele and not pola(w)
    zapisz(x, [{"Tydzień": "51", "Sprzedaż": "9000"}])
    assert "9\u00a0000,00" in json.dumps(w["blocks"], ensure_ascii=False) and len(b.slack.na()) == 1


@pytest.mark.usefixtures("najpierw_karta")
def test_duza_tabela_miesci_sie_i_mowi_ile_widac(b):
    ks = [{"nazwa": f"K{i}"} for i in range(8)]
    lista([{f"K{i}": f"{n} " + "treść " * 60 for i in range(8)} for n in range(150)], kolumny=ks)
    wystaw()
    (w,) = b.slack.na()
    (tab,) = [x for x in w["blocks"] if x["type"] == "table"]
    assert sum(len(k["text"]) for r in tab["rows"] for k in r) <= 10_000
    assert tab["rows"][-1][0]["text"].startswith("149 ") and "ostatnich pozycji z 150" in tresc(w)


# --- odświeżanie ----------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_zmiana_listy_zmienia_te_sama_wiadomosc_a_bez_zmian_cisza(b):
    x = lista()
    wystaw()
    for _ in range(20):
        idz(b, minutes=1)
    assert b.slack.zmian == 0
    listy.odhacz(x.id, "ktos", "Zrobione", True, {1: True})  # zmiana spoza narzędzia: dogania ją zegar
    idz(b, minutes=1)
    (w,) = b.slack.na()
    assert zaznaczone(w) == {1, 4} and b.slack.zmian == 1 and "po terminie" not in tresc(w)
    idz(b, days=1)
    assert "po terminie: 1" in tresc(w) and "śr 16.12" in napisy(w)["Zamówić stoły"] and b.slack.zmian == 2


@pytest.mark.usefixtures("najpierw_karta")
def test_usunieta_wiadomosc_nie_wraca_a_osoba_dowiaduje_sie_raz(b):
    x = lista()
    t = wystaw()
    b.slack.wiadomosci.clear()
    zapisz(x, [{"Zadanie": "Nowe"}])
    for _ in range(5):
        idz(b, days=1)
    assert b.slack.na() == []
    (w,) = b.slack.na("D_U_SZEF")
    assert "ktoś usunął jej wiadomość" in w["text"] and "wystawił ją od nowa" in w["text"]
    assert tablica.jedna(t.id).powod == "usunieta"
    assert wystaw().id != t.id and len(b.slack.na()) == 1  # na prośbę człowieka staje nowa


@pytest.mark.usefixtures("najpierw_karta")
def test_przerwa_w_sieci_ponawia_i_dogania(b):
    x = lista()
    t = wystaw()
    b.slack.przy_zmianie = URLError("offline")
    zapisz(x, [{"Zadanie": "Nowe"}])
    for _ in range(3):
        idz(b, minutes=1)
    assert tablica.jedna(t.id).bledy == 2 and "nieudane: 2" in wolaj(praca(), tn.STAN, {})[0]
    b.slack.przy_zmianie = None
    idz(b, minutes=10)
    assert "Nowe" in napisy(b.slack.na()[0]) and tablica.jedna(t.id).bledy == 0 and len(b.slack.na()) == 1


@pytest.mark.usefixtures("najpierw_karta")
def test_wiadomosc_doszla_a_odpowiedz_slacka_zginela(b):
    lista()
    b.slack.po_wyslaniu[KANAL] = URLError("reset")
    t = wystaw()
    assert t.stan == tablica.WYSYLA
    assert "Slack nie potwierdził" in wolaj(praca(), tn.STAN, {})[0]
    b.uruchom()  # restart w połowie
    idz(b, minutes=5)
    assert tablica.jedna(t.id).stan == tablica.ZYWA and len(b.slack.na()) == 1
    odhacz(b, 1)
    assert zaznaczone(b.slack.na()[0]) == {1, 4}


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("historia", [True, False])
def test_wiadomosc_nie_doszla(b, historia):
    lista()
    b.slack.awaria[KANAL] = URLError("offline")
    t = wystaw()
    del b.slack.awaria[KANAL]
    b.slack.historia = historia
    idz(b, minutes=5)
    if historia:
        assert tablica.jedna(t.id).stan == tablica.ZYWA and len(b.slack.na()) == 1
    else:  # nie da się sprawdzić, więc nie ma ryzyka drugiej: osoba się dowiaduje
        assert b.slack.na() == [] and "nie wiadomo, czy" in b.slack.na("D_U_SZEF")[0]["text"]


@pytest.mark.usefixtures("najpierw_karta")
def test_slack_odmawia_od_razu(b):
    lista()
    b.slack.awaria[KANAL] = blad("not_in_channel")
    szkice.zatwierdz(karta().id, SZEF)
    assert tablica.wszystkie() == [] and b.slack.wiadomosci == []


# --- odhaczanie -----------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_dwie_osoby_klikaja_naraz_i_zadna_zmiana_nie_ginie(b):
    x = lista()
    wystaw()
    (w,) = b.slack.na()
    stara = json.loads(json.dumps(w))  # obie patrzą na tę samą wersję, zanim się odświeży
    watki = [threading.Thread(target=odhacz, args=(b, nr, kto, stara)) for nr, kto in ((1, "U_ANIA"), (2, "U_BOB"))]
    [q.start() for q in watki]
    [q.join() for q in watki]
    assert zrobione(x) == {1, 2, 4} == zaznaczone(w)
    with sesja() as s:
        assert {"slack:T1:U_ANIA", "slack:T1:U_BOB"} <= {z.autor for z in s.scalars(select(ZmianaListy))}


@pytest.mark.usefixtures("najpierw_karta")
def test_seria_klikniec_jednej_osoby_i_spoznione_starsze(b):
    x = lista([{"Zadanie": f"Z{i}"} for i in range(5)])
    wystaw()
    w = json.loads(json.dumps(b.slack.na()[0]))
    (e,) = pola(w)
    ruch(b, "U_ANIA", e, {1}, w, 10.1)
    ruch(b, "U_ANIA", e, {1, 2, 3}, w, 10.3)
    ruch(b, "U_ANIA", e, {1, 2}, w, 10.2)  # doszło później, a jest starsze
    assert zrobione(x) == {1, 2, 3}
    ruch(b, "U_ANIA", e, {2, 3}, w, 10.4)
    assert zrobione(x) == {2, 3} == zaznaczone(b.slack.na()[0])


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("kto", ["spoza_kanalu", "gosc", "slack_milczy"])
def test_nie_kazdy_moze_odhaczac(b, monkeypatch, kto):
    x = lista()
    wystaw()
    if kto == "spoza_kanalu":
        b.slack.na_kanale.discard("U_ANIA")
    elif kto == "gosc":
        b.slack.konta["U_ANIA"] = {"is_restricted": True}
    else:
        monkeypatch.setattr(b.slack, "users_info", lambda **_: (_ for _ in ()).throw(URLError("offline")))
    odhacz(b, 1)
    assert zrobione(x) == {4}
    assert b.slack.szeptem == [
        ("U_ANIA", slack_tablica.NIE_SPRAWDZE if kto == "slack_milczy" else slack_tablica.NIE_Z_KANALU)
    ]


@pytest.mark.usefixtures("najpierw_karta")
def test_klikniecie_w_usuniety_wiersz_i_w_stara_tablice(b):
    x = lista()
    t = wystaw()
    stara = json.loads(json.dumps(b.slack.na()[0]))
    wolaj(praca("D_U_SZEF"), "lista_zapisz", {"lista": "Targi", "usun": [1]})
    odhacz(b, 1, w=stara)
    assert b.slack.szeptem.pop() == ("U_ANIA", tablica.NIE_MA_WIERSZA)
    odhacz(b, 2, w=stara | {"ts": "700.1"})  # przekazana dalej albo sprzed powrotu do kopii
    assert b.slack.szeptem.pop() == ("U_ANIA", tablica.NIEAKTUALNA)
    tablica.zamknij(t.id)
    odhacz(b, 2, w=stara)
    assert b.slack.szeptem.pop() == ("U_ANIA", tablica.NIEAKTUALNA) and zrobione(x) == {4}


# --- kto to widzi ---------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_prywatna_lista_nie_trafia_na_kanal(b):
    lista(zakres="osoba")
    p = praca("D_U_SZEF")
    assert "prywatna" in nie(p, kanal="#zespol") and "dla_zespolu" in nie(p, kanal="#zespol")
    wystaw(p, kanal="prywatnie")
    assert len(b.slack.na("D_U_SZEF")) == 1 and b.slack.na() == []
    odhacz(b, 1, "U_SZEF", b.slack.na("D_U_SZEF")[0])
    assert zaznaczone(b.slack.na("D_U_SZEF")[0]) == {1, 4}


@pytest.mark.usefixtures("najpierw_karta")
def test_osoby_spoza_firmy(b):
    lista()
    b.slack.obcy = True
    assert "spoza firmy" in nie() and "prywatnie" in nie()
    b.slack.obcy = False
    x = lista(nazwa="Plan")
    t = wystaw(lista="Plan")
    b.slack.obcy = True  # kanał udostępniono innej firmie później
    zapisz(x, [{"Zadanie": "Tajne"}])
    (w,) = b.slack.na()
    assert "Tajne" not in json.dumps(w["blocks"]) and "Wysłać" not in json.dumps(w["blocks"], ensure_ascii=False)
    assert tablica.jedna(t.id).powod == "obcy" and "spoza firmy" in b.slack.na("D_U_SZEF")[0]["text"]


@pytest.mark.usefixtures("najpierw_karta")
def test_brak_polaczenia_nie_zdejmuje_tablicy(b, monkeypatch):
    from openkamil.kanaly import slack_wpis

    x = lista()
    t = wystaw()
    monkeypatch.setattr(slack_wpis, "klient", lambda _z: None)
    zapisz(x, [{"Zadanie": "Nowe"}])
    assert tablica.jedna(t.id).stan == tablica.ZYWA
    monkeypatch.setattr(slack_wpis, "klient", lambda _z: b.slack)
    idz(b, minutes=3)
    assert "Nowe" in napisy(b.slack.na()[0])


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("jak", ["usunieta", "zawezona"])
def test_lista_znika_albo_wraca_do_prywatnych(b, jak):
    lista(zakres="osoba")
    zmien(dla_zespolu=True)
    t = wystaw()
    if jak == "usunieta":
        zmien(usun_liste=True)
    else:
        zmien(co="lista_cofnij")
    (w,) = b.slack.na()
    assert "umowę" not in json.dumps(w["blocks"], ensure_ascii=False) and slack_tablica.JUZ_NIE in tresc(w)
    assert tablica.jedna(t.id).powod == {"usunieta": "lista", "zawezona": "zakres"}[jak]


@pytest.mark.usefixtures("najpierw_karta")
def test_nowa_kolumna_nie_wychodzi_bez_zgody_a_zmiana_nazwy_nie_psuje(b):
    x = lista()
    wystaw()
    zmien(
        dodaj_kolumny=[{"nazwa": "Stawka", "typ": "kwota"}],
        zmien_kolumny=[{"kolumna": "Zrobione", "nazwa": "Gotowe"}],
    )
    zapisz(x, [{"Zadanie": "Montaż", "Stawka": "777"}])
    (w,) = b.slack.na()
    t = json.dumps(w["blocks"], ensure_ascii=False)
    assert "Montaż" in t and "777" not in t and "Stawka" not in t
    odhacz(b, 1)
    assert zaznaczone(w) == {1, 4}
    for _ in range(4):  # cofnięte: odhaczenie, zapis i zmiana kolumn; tablica idzie za starą nazwą
        zmien(co="lista_cofnij")
        if any(k.nazwa == "Zrobione" for k in listy.znajdz(MOJE, None, "Targi").kolumny):
            break
    odhacz(b, 2)
    assert zaznaczone(w) == {2, 4}


@pytest.mark.usefixtures("najpierw_karta")
def test_kolumna_zrobione_znikla(b):
    lista()
    wystaw()
    stara = json.loads(json.dumps(b.slack.na()[0]))
    zmien(usun_kolumny=["Zrobione"])
    (w,) = b.slack.na()
    assert not pola(w) and "table" in {x["type"] for x in w["blocks"]}
    odhacz(b, 1, w=stara)
    assert b.slack.szeptem == [("U_ANIA", tablica.NIEAKTUALNA)]


# --- druga, zmiana, koniec ------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_druga_ta_sama_i_zmiana_wygladu_po_nowej_karcie(b):
    lista()
    t = wystaw()
    assert f"numer: {t.id}" in nie()
    sz = karta(numer=t.id, tytul="Nowy tytuł", kolumny=["Zadanie"])
    assert sz.tytul.startswith("Zmienić") and b.slack.na()[0]["blocks"][0]["text"]["text"] == "Targi"
    szkice.zatwierdz(sz.id, SZEF)
    (w,) = b.slack.na()
    assert w["blocks"][0]["text"]["text"] == "Nowy tytuł" and "pilne" not in json.dumps(w["blocks"])


@pytest.mark.usefixtures("najpierw_karta")
def test_dwie_karty_naraz_jedna_tablica(b):
    lista()
    a, c = karta(), karta(tytul="Druga")
    for sz in (a, c):
        szkice.zatwierdz(sz.id, SZEF)
    assert len(b.slack.na()) == 1


@pytest.mark.usefixtures("najpierw_karta")
def test_cudza_tablica_i_koniec(b):
    lista()
    t = wystaw()
    ania = praca("D_U_ANIA", ANIA, "slack:T1:U_ANIA")
    assert "nie ma żywej tablicy" in nie(ania, tn.ZAMKNIJ, numer=t.id)
    assert "zamówiła inna osoba" in nie(praca(KANAL, ANIA, "slack:T1:U_ANIA"), tn.ZAMKNIJ, numer=t.id)
    assert "Nie ma tu żadnej" in wolaj(ania, tn.STAN, {})[0]
    stan = wolaj(praca("D_U_SZEF"), tn.STAN, {})[0]
    assert "#zespol" in stan and "lista „Targi”" in stan and "https://firma.slack.com/archives/C1ZESPOL/p" in stan
    wynik, zle = wolaj(praca(), tn.ZAMKNIJ, {})
    assert not zle and "Lista" not in wynik.split(".")[0]
    (w,) = b.slack.na()
    assert not pola(w) and "Nie jest już odświeżana" in tresc(w) and "Wysłać umowę" in tresc(w)
    assert b.slack.na("D_U_SZEF") == []  # sama o to prosiła


@pytest.mark.usefixtures("najpierw_karta")
def test_powrot_do_kopii_i_usuniecie_danych_osoby(b):
    lista()
    t = wystaw()
    assert kopia_danych._zamknij_stare(b.zegar.teraz, {})[5] == ["Targi"]
    zmian = b.slack.zmian
    idz(b, days=1)
    assert b.slack.zmian == zmian and tablica.jedna(t.id).powod == "kopia"
    with sesja() as s:
        assert tablica.usun_osoby(s, "slack", "T1", "U_ANIA") == 0 and tablica.usun_osoby(s, "slack", "T1", "U_SZEF")
    assert tablica.wszystkie() == []
    assert tablica.pozegnaj_usuniete() == 0  # po powrocie do kopii wyglądała na żywą: dopiero teraz ma dopisek
    assert "Nie jest już odświeżana" in tresc(b.slack.na()[0]) and tablica.jedna(t.id) is None


@pytest.mark.usefixtures("najpierw_karta")
def test_po_angielsku_bez_polskich_slow(b):
    ks = [{"nazwa": "Task"}, {"nazwa": "Who"}, {"nazwa": "Due", "typ": "data"}, {"nazwa": "Done", "typ": "tak_nie"}]
    wiersze = [{"Task": f"T{i}", "Due": f"2026-12-{i + 10}", "Done": i > 15} for i in range(20)] + [{"Task": "x"}]
    lista(wiersze, kolumny=ks)
    p = praca()
    p.slowa = ("Post a live board with our list, please",)
    p.zadanie = p.slowa[0]
    assert p.en
    t = wystaw(p)
    (w,) = b.slack.na()
    calosc = json.dumps([w["blocks"], slack_tablica.okno(*tablica.pokaz(t.id))], ensure_ascii=False)
    assert "was due Mon 14 Dec" in calosc and "Overdue" in calosc and "Updated:" in calosc and "This week" in calosc
    assert not re.search(r"[ąćęłńóśźż]", calosc), calosc
    tablica.zamknij(t.id, "zakres")
    assert "no longer updated" in b.slack.na("D_U_SZEF")[0]["text"] and "no longer updated" in tresc(w)
