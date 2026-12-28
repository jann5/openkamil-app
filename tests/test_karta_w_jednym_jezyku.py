"""Karta do zgody w oknie aplikacji jest cała w jednym języku: okna, a gdy karty w nim nie ma, w swoim własnym. Nigdy
pół na pół. Dane fikcyjne."""

import json
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete

from openkamil import jezyk_okna, karta_listy, listy, szkice, zgoda_dostawcy
from openkamil.ai.api import SzkicApi, _szkic_api
from openkamil.db import sesja
from openkamil.db.modele import Lista, Szkic
from openkamil.jezyk_okna import dwa, polacz, z_przekladem
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad
from tests.test_karta_listy import DM, INACZEJ, OLA_DM, PO_ANGIELSKU, dm, karta, udostepnij, zaloz
from tests.test_listy import baza  # noqa: F401

KTO = OLA_DM.osoba
POLSKIE = re.compile(r"[ąćęłńóśżź]|\b(dla|tylko|nie|lista|listę|zespołu|przez|komu|gdzie)\b", re.I)
ANGIELSKIE = re.compile(r"\b(the|for|only|not|your|team|everyone|list|this|will|it)\b", re.I)


@pytest.fixture(autouse=True)
def bez_kart(baza):  # noqa: F811
    with sesja() as s:
        s.execute(delete(Szkic))
        s.execute(delete(Lista))


@pytest.fixture
def okno():
    api = FastAPI()
    api.add_middleware(jezyk_okna.JezykOkna)

    @api.get("/karta/{id_}")
    def jedna(id_: int) -> SzkicApi:
        return _szkic_api(szkice.szkic(id_))

    klient = TestClient(api)
    return lambda id_, jezyk=None: klient.get(f"/karta/{id_}", headers={"Accept-Language": jezyk or ""}).json()


def slowa(k: dict, *bez: str) -> str:
    """Wszystko, co człowiek czyta na karcie, bez słów, które napisał ktoś z ludzi."""
    pola = [k[p] or "" for p in ("tytul", "co", "komu", "gdzie", "podglad", "stan_opis", "wynik", "odmowa", "brak")]
    tekst = "\n".join([*pola, *(w["nazwa"] for w in k["wybory"])])
    for b in bez:
        tekst = tekst.replace(b, "")
    return tekst


def po_staremu(id_: int) -> None:
    """Karta zapisana przed tą zmianą: zna tylko język, w którym powstała."""
    with sesja() as s:
        x = s.get(Szkic, id_)
        a = json.loads(x.argumenty)
        del a["_na_karcie"]["druga"]
        x.argumenty = json.dumps(a)


def lista(slowa_osoby: str) -> int:
    zaloz(dm("załóż listę"), nazwa="Zguby")
    udostepnij(dm(slowa_osoby), nazwa="Zguby")
    return karta().id


def test_polska_karta_listy_w_angielskim_oknie_jest_cala_po_angielsku(okno):
    id_ = lista(INACZEJ)
    en, pl = okno(id_, "en"), okno(id_, "pl")
    assert (en["jezyk"], pl["jezyk"]) == ("en", "pl")
    assert not POLSKIE.search(slowa(en, "Zguby")), slowa(en)
    assert not ANGIELSKIE.search(slowa(pl, "Zguby")), slowa(pl)
    assert "Zguby" in en["tytul"] + en["podglad"]  # nazwa listy to słowa człowieka
    assert [w["klucz"] for w in en["wybory"]] == [w["klucz"] for w in pl["wybory"]]
    assert okno(id_) == pl  # okno bez języka: karta w swoim


def test_angielska_karta_listy_w_polskim_oknie_jest_cala_po_polsku(okno):
    id_ = lista(PO_ANGIELSKU)
    assert szkice.szkic(id_).en
    pl, en = okno(id_, "pl"), okno(id_, "en")
    assert pl["jezyk"] == "pl" and not ANGIELSKIE.search(slowa(pl, "Zguby")), slowa(pl)
    assert en["jezyk"] == "en" and not POLSKIE.search(slowa(en, "Zguby")), slowa(en)


@pytest.mark.parametrize(("prosba", "swoj", "obcy"), [(INACZEJ, "pl", "en"), (PO_ANGIELSKU, "en", "pl")])
def test_karta_zapisana_wczesniej_zostaje_cala_w_swoim_jezyku(okno, prosba, swoj, obcy):
    id_ = lista(prosba)
    po_staremu(id_)
    k = okno(id_, obcy)
    assert k == okno(id_, swoj) and k["jezyk"] == swoj
    assert "For całego" not in slowa(k)
    assert not (ANGIELSKIE if swoj == "pl" else POLSKIE).search(slowa(k, "Zguby"))


def test_po_kliknieciu_wynik_jest_w_jezyku_karty(okno):
    id_ = lista(INACZEJ)
    assert szkice.zatwierdz(id_, KTO, wybor=szkice.szkic(id_).wybory[0][0]).ok
    en, pl = okno(id_, "en"), okno(id_, "pl")
    assert en["jezyk"] == "en" and en["wynik"] and not POLSKIE.search(slowa(en, "Zguby")), slowa(en)
    assert pl["wynik"] == szkice.szkic(id_).wynik and not ANGIELSKIE.search(slowa(pl, "Zguby"))


def zapisz(podglad: Podglad, en=False, argumenty=None) -> int:
    return szkice.zapisz(OLA_DM, KTO, "proba", argumenty or {}, podglad, DM, en=en).id


def test_slowa_czlowieka_zostaja_doslownie_w_obu(okno):
    tresc = "Popraw szkic. Tylko dla mnie."  # wygląda jak słowa programu, ale napisał to człowiek
    id_ = zapisz(Podglad(dwa("Usunięcie „{}”", tresc), polacz(z_przekladem("Treść:", "Text:"), "\n", tresc)))
    en = okno(id_, "en")
    assert en["podglad"] == f"Text:\n{tresc}" and tresc in en["tytul"]


def test_podglad_z_zapisanej_karty_nie_udaje_drugiego_jezyka(okno):
    id_ = zapisz(
        Podglad("Wyślij szkic", "Nikt tego nie przełożył.", wybory=(("a", "Tylko dla mnie"),), jeden_jezyk=True)
    )
    k = okno(id_, "en")
    assert k["jezyk"] == "pl" and k["wybory"][0]["nazwa"] == "Tylko dla mnie"


def test_dopisek_i_przyciski_dolozone_pozniej_sa_w_obu(okno):
    id_ = zapisz(Podglad(z_przekladem("Mail", "Email"), z_przekladem("Treść", "Text")))
    wybory = (("a", z_przekladem("Na zawsze", "Always")), ("b", z_przekladem("Raz", "Once")))
    szkice.na_karcie(id_, {"wybory": wybory, "dopisek": z_przekladem("Uwaga", "Note")})
    en, pl = okno(id_, "en"), okno(id_, "pl")
    assert (en["podglad"], [w["nazwa"] for w in en["wybory"]]) == ("Note\n\nText", ["Always", "Once"])
    assert (pl["podglad"], [w["nazwa"] for w in pl["wybory"]]) == ("Uwaga\n\nTreść", ["Na zawsze", "Raz"])


def test_nieprzetlumaczony_blad_zostawia_cala_karte_w_jej_jezyku(okno, monkeypatch):
    from openkamil import narzedzia

    id_ = zapisz(Podglad(z_przekladem("Mail", "Email"), z_przekladem("Treść", "Text")))

    def pada(*_a, **_k):
        raise BladPamieci("zupełnie nieznany powód xyz")

    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", pada)
    szkice.zatwierdz(id_, KTO)
    k = okno(id_, "en")
    assert k["stan"] == "blad" and k["jezyk"] == "pl" and k["podglad"] == "Treść" and "xyz" in k["wynik"]


def test_nieznany_blad_programu_jest_w_obu(okno, monkeypatch):
    from openkamil import narzedzia

    id_ = zapisz(Podglad(z_przekladem("Mail", "Email"), z_przekladem("Treść", "Text")))
    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", lambda *_a, **_k: 1 / 0)
    szkice.zatwierdz(id_, KTO)
    en, pl = okno(id_, "en"), okno(id_, "pl")
    assert en["jezyk"] == "en" and not POLSKIE.search(en["wynik"]), en["wynik"]
    assert pl["jezyk"] == "pl" and not ANGIELSKIE.search(pl["wynik"])


@pytest.mark.parametrize("rodzaj", [zgoda_dostawcy.OPINIA, zgoda_dostawcy.OBRAZ])
def test_karta_dostawcy_ma_oba_jezyki(okno, rodzaj):
    podglad = szkice.w_obu(lambda en: zgoda_dostawcy._podglad("claude", rodzaj, (), en))
    en = okno(zapisz(podglad), "en")
    assert en["jezyk"] == "en" and not POLSKIE.search(slowa(en)), slowa(en)


def test_karta_listy_zna_oba_jezyki_na_kazdym_przycisku():
    zaloz(dm("załóż listę"), nazwa="Zguby")
    with sesja() as s:
        w = listy._widok(s.query(Lista).one())
    p = karta_listy._podglad(w)
    for t in (p.tytul, p.tekst, p.odmowa, *(n for _, n in p.wybory)):
        assert t.en != str(t)
