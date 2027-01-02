"""Zadanie z okna aplikacji albo z telefonu wraca po zgodzie systemu z całą rozmową, tym samym kontem AI i modelem.

Idzie prawdziwą drogą: zlecenie przez API okna albo przez przekaźnik telefonu, powrót przez kanał aplikacji."""

# ruff: noqa: F811  (fixture `kolejka` i `system` przyjeżdżają importem)
import json
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import kolejka as kol
from openkamil import kolejka_zgody, polecenia, rozmowy_aplikacji, slowa_rozmow, telefon, wykonawca, zlecenia_okna
from openkamil.ai import api
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, ZlecenieWKolejce
from openkamil.rutyny import aplikacja
from openkamil.sterowanie import Sterowanie
from openkamil.wykonawca import Wynik

from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401
from .test_kolejka_zgody import czekajace, system  # noqa: F401
from .test_telefon import AtrapaPrzekaznika, H, od_telefonu, para, teraz_ms

ZID = "zg-1"
ZLECENIE = "wklej to do programu księgowego i wyślij do biura"
PIERWSZA = "Sprzedaż policzona: 1234 zł. Wkleję, gdy będzie zgoda na ekran."
WYBOR = {"dostawca": "claude", "konto": "firma", "model": "opus", "wysilek": "high"}
DAWNE = [{"id": 1, "kto": "ty", "tekst": "policz sprzedaż"}, {"id": 2, "kto": "kamil", "tekst": "Wyszło 1234 zł."}]

# Tak numeruje okno: odpowiedź, zlecenie, następna odpowiedź, następne zlecenie.
KOLEJNE = [{"id": 19, "kto": "ty", "tekst": "policz sprzedaż"}, {"id": 18, "kto": "kamil", "tekst": "Wyszło 1234 zł."}]


def dane(zid: str = ZID) -> dict:
    with sesja() as s:
        return json.loads(s.get(RozmowaAplikacji, zid).dane)


def msgs(zid: str = ZID) -> list[dict]:
    return dane(zid)["msgs"]


def wyslane(*msgs: dict) -> None:
    """Każda wiadomość osoby przeszła kiedyś przez zlecenie albo dopisek, więc ma swój znak (slowa_rozmow)."""
    for m in msgs:
        if m["kto"] == "ty":
            slowa_rozmow.przyjmij(ZID, m["id"], m["tekst"])


def dopisz(*nowe: dict, bez: tuple[int, ...] = ()) -> None:
    """Człowiek pisze w rozmowie albo kasuje z niej: okno zapisuje cały wątek."""
    wyslane(*nowe)
    d = dane()
    d["msgs"] = [m for m in d["msgs"] if m["id"] not in bez] + list(nowe)
    d["usuniete"] = [*d.get("usuniete", ()), *bez]
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaZapis(id=ZID, dane=d)])


def wiersze() -> list[tuple[str, str]]:
    with sesja() as s:
        return [(w.zrodlo, w.stan) for w in s.query(ZlecenieWKolejce).all()]


class Droga:
    """Okno numeruje najpierw odpowiedź, potem wiadomość człowieka, telefon odwrotnie."""

    def __init__(self, skad: str, c: TestClient, k):
        self.skad, self.c, self.k = skad, c, k
        self.prace: list[SimpleNamespace] = []
        self.ile_razy_czeka = 1
        self.odpowiedz = 20 if skad == "okno" else 21
        self.zlecenie = 21 if skad == "okno" else 20

    def __call__(self, tekst, historia, *_a, **kw):
        st = kw["sterowanie"]
        self.prace.append(SimpleNamespace(tekst=tekst, historia=historia, poprzednia=st.poprzednia, **kw))
        if len(self.prace) <= self.ile_razy_czeka:
            assert kol.czeka_na_zgode(SimpleNamespace(rodzic=None, bramka=st), ["ekran"])
            return Wynik(PIERWSZA if len(self.prace) == 1 else "Jeszcze jedna zgoda.", "claude")
        return Wynik("Wklejone.", "claude")

    def zlec(self, tekst: str = ZLECENIE, dawne: list[dict] = DAWNE) -> None:
        wyslane(*dawne)
        watek = [
            *dawne,
            {"id": self.zlecenie, "kto": "ty", "tekst": tekst},
            {"id": self.odpowiedz, "kto": "pracuje", "tekst": ""},
        ]
        historia = [{"id": m["id"], "kto": m["kto"], "tekst": m["tekst"]} for m in dawne]
        if self.skad == "okno":
            rozmowy_aplikacji.dopisz_zlecenie(ZID, {"tytul": "Sprzedaż", "msgs": watek})
            tresc = {"tekst": tekst, "zlecenie": ZID, "odpowiedz": self.odpowiedz, "historia": historia, **WYBOR}
            r = self.c.post("/ai/zlecenie", json=tresc)
            assert r.status_code == 200, r.text
        else:
            t = telefon.telefony()
            t._ws = AtrapaPrzekaznika()
            tresc = {"id": f"{ZID}.1", "czas": teraz_ms(), "typ": "zlecenie", "tekst": tekst, "zlecenie": ZID}
            watek = {"id": ZID, "tytul": "Sprzedaż", "status": "w-toku", "kanal": "aplikacja", "msgs": watek}
            tresc |= {"historia": historia, "wybor": WYBOR, "watek": watek}
            od_telefonu(t, *para(t.paruj()["adres"]), tresc)
        czekaj_az(lambda: czekajace() and msgs()[-1]["kto"] == "kamil" and not api.praca_okna(ZID))

    def zgoda(self, system) -> None:
        system.odpowiedz = "jest"
        self.obieg()

    def obieg(self) -> None:
        self.k._zgody_kiedy = -99
        self.k.obudz()


@pytest.fixture(params=["okno", "telefon"])
def droga(request, kolejka, system, monkeypatch):
    monkeypatch.setattr(telefon.Telefony, "start", lambda self: None)
    monkeypatch.setattr(telefon, "_telefony", None)
    monkeypatch.setattr(telefon.Telefony, "_powiadom", lambda *_a, **_k: None)
    k = kolejka()
    aplikacja.zarejestruj()
    a = FastAPI()
    a.include_router(api.router)
    d = Droga(request.param, TestClient(a, base_url="http://localhost", client=("127.0.0.1", 1), headers=H), k)
    monkeypatch.setattr(wykonawca, "wykonaj_tekst", d)
    yield d
    monkeypatch.setattr(telefon, "_telefony", None)


def test_wraca_z_rozmowa_kontem_modelem_i_wynikiem_w_tym_samym_miejscu(droga, system):
    droga.zlec()
    droga.zgoda(system)
    czekaj_az(lambda: msgs()[-1].get("tekst") == "Wklejone.")
    pierwsza, druga = droga.prace
    assert "Wyszło 1234 zł." in druga.historia and PIERWSZA in druga.historia and ZLECENIE in druga.historia
    assert druga.tekst.startswith(kolejka_zgody.NOTA) and ZLECENIE in druga.tekst
    assert druga.slowa == pierwsza.slowa == (ZLECENIE, "policz sprzedaż")  # nota Kamila to nie słowa człowieka
    assert ZLECENIE in druga.zadanie and ZLECENIE in pierwsza.zadanie  # z nim kliknięta podpowiedź daje kartę
    for pole in ("dostawca", "konto_ai", "model", "wysilek", "aplikacja", "skad", "zlecenie"):
        assert getattr(druga, pole) == getattr(pierwsza, pole), pole
    assert (druga.dostawca, druga.konto_ai, druga.model, druga.wysilek) == ("claude", "firma", "opus", "high")
    assert druga.aplikacja == ZID and druga.zlecenie
    assert [m["kto"] for m in msgs()] == ["ty", "kamil", "ty", "kamil", "kamil"]
    assert msgs()[3]["tekst"] == PIERWSZA and len({m["id"] for m in msgs()}) == 5
    assert not aplikacja.nieodebrane() and not czekajace()  # nie obok, jako osobna wiadomość
    droga.obieg()
    time.sleep(0.3)
    assert len(droga.prace) == 2


def test_widzi_co_czlowiek_odwolal_i_co_skasowal(droga, system):
    droga.zlec()
    dopisz(
        {"id": 30, "kto": "ty", "tekst": "hasło do banku to kot"},
        {"id": 31, "kto": "ty", "tekst": "jednak nie wysyłaj tego do biura"},
        {"id": 32, "kto": "kamil", "tekst": "Dobrze, nie wyślę."},
    )
    dopisz(bez=(30,))
    droga.zgoda(system)
    czekaj_az(lambda: msgs()[-1].get("tekst") == "Wklejone.")
    druga = droga.prace[1]
    assert "jednak nie wysyłaj tego do biura" in druga.historia and "Dobrze, nie wyślę." in druga.historia
    assert druga.slowa[0] == f"{ZLECENIE}\n\njednak nie wysyłaj tego do biura"
    assert "kot" not in druga.historia + "".join(druga.slowa)
    assert msgs()[-2]["tekst"] == "Dobrze, nie wyślę."  # wynik stoi na końcu, pod nowszymi wiadomościami


def test_dawne_tak_nie_jest_zgoda_na_nowsze_pytanie(droga, system):
    dawne = [DAWNE[0], {"id": 2, "kto": "kamil", "tekst": "Wkleić to do programu?"}]
    droga.zlec("tak", dawne)
    dopisz({"id": 33, "kto": "kamil", "tekst": "Usunąć też stary arkusz?"})
    droga.zgoda(system)
    czekaj_az(lambda: len(droga.prace) == 2)
    pierwsza, druga = droga.prace
    assert "Wkleić to do programu?" in str(pierwsza.poprzednia)
    assert druga.poprzednia == pierwsza.poprzednia and "stary arkusz" in druga.historia


def test_druga_zgoda_z_rzedu_pamieta_nowsze_slowa(droga, system):
    droga.ile_razy_czeka = 2
    droga.zlec()
    dopisz({"id": 30, "kto": "ty", "tekst": "tylko grudzień"})
    droga.zgoda(system)
    czekaj_az(lambda: len(droga.prace) == 2 and msgs()[-1].get("tekst") == "Jeszcze jedna zgoda.")
    dopisz({"id": 40, "kto": "ty", "tekst": "bez faktury 7"})
    droga.obieg()
    czekaj_az(lambda: msgs()[-1].get("tekst") == "Wklejone.")
    trzecia = droga.prace[2]
    assert trzecia.slowa[0].split("\n\n") == [ZLECENIE, "tylko grudzień", "bez faktury 7"]
    assert trzecia.tekst.count(kolejka_zgody.NOTA) == 1 and trzecia.model == "opus"


@pytest.mark.parametrize("dawne", [DAWNE, KOLEJNE, [KOLEJNE[0] | {"tekst": ZLECENIE}, KOLEJNE[1]]])
@pytest.mark.parametrize("co", ["zlecenie", "rozmowa"])
def test_usuniete_nie_wraca(droga, system, co, dawne):
    droga.zlec(dawne=dawne)
    if co == "zlecenie":
        dopisz(bez=(droga.zlecenie,))
    else:
        rozmowy_aplikacji.usun(ZID)
    droga.zgoda(system)
    czekaj_az(lambda: not czekajace())
    time.sleep(0.3)
    assert len(droga.prace) == 1


def test_usuniete_razem_z_odpowiedzia_nie_wraca(droga, system):
    droga.zlec(dawne=KOLEJNE)
    dopisz(bez=(droga.zlecenie, droga.odpowiedz))
    droga.zgoda(system)
    czekaj_az(lambda: not czekajace())
    time.sleep(0.3)
    assert len(droga.prace) == 1


@pytest.mark.parametrize("bez", [(19,), (18,), (19, 18)])
def test_usuniete_poprzednie_zlecenie_nie_zatrzymuje_tego(droga, system, bez):
    droga.zlec(dawne=KOLEJNE)
    dopisz(bez=bez)
    droga.zgoda(system)
    czekaj_az(lambda: msgs()[-1].get("tekst") == "Wklejone.")
    assert droga.prace[1].slowa[0] == ZLECENIE


@pytest.mark.parametrize("pisal", [True, False])
def test_usuniete_przed_druga_zgoda_nie_wraca(droga, system, pisal):
    droga.ile_razy_czeka = 2
    droga.zlec(dawne=KOLEJNE)
    if pisal:
        dopisz({"id": 30, "kto": "ty", "tekst": "tylko grudzień"})
    droga.zgoda(system)
    czekaj_az(lambda: len(droga.prace) == 2 and msgs()[-1].get("tekst") == "Jeszcze jedna zgoda.")
    dopisz(bez=(droga.zlecenie,))
    droga.obieg()
    czekaj_az(lambda: not czekajace())
    time.sleep(0.3)
    assert len(droga.prace) == 2


@pytest.mark.parametrize("po_restarcie", [False, True])
def test_kliknieta_podpowiedz_nie_jest_zgoda(droga, system, monkeypatch, po_restarcie):
    """Zgoda na ekran przychodzi często po ponownym uruchomieniu, a wtedy pamięć podpowiedzi jest pusta."""
    monkeypatch.setattr(polecenia, "_propozycje", type(polecenia._propozycje)())
    droga.zlec()
    krok = polecenia.zaproponuj("Wyślij wpis na kanał")
    slowa = (polecenia.slowa_czlowieka(f"{krok}\ntylko do Ani"),)
    wspolne = {"historia": "", "zalaczniki": None, "skad": "okno", "wybor": WYBOR}
    with zlecenia_okna.kopia(ZID, 40, Sterowanie(), tekst=krok, slowa=("",), **wspolne):
        pass
    with zlecenia_okna.kopia(ZID, 42, Sterowanie(), tekst=f"{krok}\ntylko do Ani\n\n[Sieć]", slowa=slowa, **wspolne):
        pass
    dopisz(
        {"id": 41, "kto": "ty", "tekst": krok},
        {"id": 40, "kto": "kamil", "tekst": "Wpis czeka na karcie."},
        {"id": 43, "kto": "ty", "tekst": f"{krok}\ntylko do Ani"},
        {"id": 42, "kto": "kamil", "tekst": "Dobrze."},
    )
    if po_restarcie:
        polecenia._propozycje.clear()
    droga.zgoda(system)
    czekaj_az(lambda: msgs()[-1].get("tekst") == "Wklejone.")
    assert droga.prace[1].slowa[0] == f"{ZLECENIE}\n\ntylko do Ani"


@pytest.mark.parametrize("inna_tresc", [False, True])
def test_poprawka_szkicu_numeruje_najpierw_zlecenie(inna_tresc):
    """„Popraw” i formularz: zlecenie, potem odpowiedź. Kamil dostaje przy nich inny tekst, niż stoi w rozmowie."""
    ty = [{"id": 10, "kto": "ty", "tekst": "krócej"}]
    kamil, nowsze = {"id": 11, "kto": "kamil", "tekst": "ok"}, {"id": 13, "kto": "ty", "tekst": "a ile w maju?"}
    o = {"odpowiedz": 11, "tekst": "Popraw szkic…" if inna_tresc else "krócej"}
    miejsce = kolejka_zgody._miejsce_zlecenia
    assert miejsce([*ty, kamil, nowsze], o, None, set()) == 0
    assert miejsce([kamil, nowsze], o, None, {10}) is None
    assert miejsce([*ty, nowsze], o, None, {11}) == 0


def test_nie_wchodzi_w_prace_ktora_w_tej_rozmowie_trwa(droga, system):
    droga.zlec()
    st = Sterowanie()
    with zlecenia_okna.kopia(
        ZID, 50, st, tekst="a ile w listopadzie?", historia="", slowa=("a ile w listopadzie?",), zalaczniki=None,
        skad="okno", wybor=WYBOR,
    ):  # fmt: skip
        droga.zgoda(system)
        time.sleep(0.5)
        assert len(droga.prace) == 1 and czekajace()
    droga.obieg()
    czekaj_az(lambda: len(droga.prace) == 2)


def test_powrot_to_jeden_zapis_wiec_nie_ruszy_dwa_razy(droga, system, monkeypatch):
    """Nagłe wyłączenie w dowolnej chwili zapisu: albo dalej czeka, albo już jest zleceniem, nigdy jedno i drugie."""
    droga.zlec()
    system.odpowiedz = "jest"
    prawdziwe = rozmowy_aplikacji.dopisz_w_zapisie

    def pada(*_a):
        raise RuntimeError("program zginął")

    monkeypatch.setattr(rozmowy_aplikacji, "dopisz_w_zapisie", pada)
    ((id_, _),) = czekajace()
    with pytest.raises(RuntimeError):
        kolejka_zgody._wznow(droga.k, id_)
    assert [s for s in wiersze() if s[1] in (kol.CZEKA, kol.PRACUJE)] == [] and len(czekajace()) == 1
    assert not any(m["kto"] == "pracuje" for m in msgs())
    monkeypatch.setattr(rozmowy_aplikacji, "dopisz_w_zapisie", prawdziwe)
    for _ in range(3):  # trzech strażników naraz
        kolejka_zgody._wznow(droga.k, id_)
    czekaj_az(lambda: msgs()[-1].get("tekst") == "Wklejone.")
    time.sleep(0.3)
    assert len(droga.prace) == 2
