"""osobne_zlecenie: nowa praca z rozmowy rusza w kolejce, a wynik wraca tam, gdzie chce osoba, i do nikogo więcej."""

import json

import pytest

from openkamil import dane_osoby, narzedzia, rozmowy_aplikacji, zlecenia_okna
from openkamil.db import sesja
from openkamil.db.modele import ProwadzonyWatek, ZlecenieWKolejce
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import aplikacja
from tests.test_kolejka_trwala import Kanal, czekaj_az, kolejka, stany  # noqa: F401  (fikstura)

ZADANIE = "Porównaj trzy oferty na druk ulotek z pliku i napisz, która wychodzi najtaniej."
SLOWA = "zrób mi z tego osobne zadanie i wyślij Oli wynik"


class KanalZNumerami(Kanal):
    """Komunikator, który oddaje numer nowej wiadomości i zna rozmowy prywatne."""

    def __init__(self, prywatne=("U_ANIA",)):
        super().__init__()
        self.prywatne, self.nowe = prywatne, []

    def napisz(self, rozmowa, tekst):
        self._nr += 1
        self.nowe.append((rozmowa, tekst))
        return f"800.{self._nr}"

    def rozmowa_prywatna(self, osoba):
        return f"D-{osoba}" if osoba in self.prywatne else None


@pytest.fixture
def biuro(kolejka, monkeypatch):  # noqa: F811
    k = kolejka()
    zrobione = []

    def wykonawca(zl):
        pliki = {f.name: f.read_text() for f in zl.zalaczniki.iterdir()} if zl.zalaczniki else {}
        zrobione.append((zl, pliki))
        return "Najtańsza jest druga oferta."

    kanal = KanalZNumerami()
    k.zarejestruj(Rozmowa(kanal, wykonawca))
    k.zarejestruj(Rozmowa(aplikacja.KanalAplikacji(), wykonawca))
    return type("Biuro", (), {"kanal": kanal, "zrobione": zrobione, "k": k})


def prosba(*, rozmowa="C1", prywatna=False, okno=None, slowa=(SLOWA,), nota=None, **pola):
    """Praca ze zlecenia, które naprawdę jest w kolejce, tak jak przy rozmowie."""
    with sesja() as s:
        w = ZlecenieWKolejce(
            stan="gotowe",
            kanal="aplikacja" if okno else "slack",
            zespol="" if okno else "T1",
            rozmowa=okno or rozmowa,
            watek=okno or "1.1",
            wiadomosc="1.1",
            zlecajacy="ty" if okno else "U_ANIA",
            dane=json.dumps({"tekst": SLOWA, "nota": nota}),
        )
        s.add(w)
        s.flush()
        ciag = f"z{w.id}-1225120000"
    if okno:
        return narzedzia.Praca(Gdzie(), aplikacja=okno, slowa=slowa, zlecenie=ciag, **pola)
    return narzedzia.Praca(
        Gdzie("slack:T1:U_ANIA", "slack:T1", prywatna=prywatna),
        kto="slack:T1:U_ANIA",
        miejsce=Miejsce("slack", "T1", rozmowa, "1.1"),
        slowa=slowa,
        zlecenie=ciag,
        **pola,
    )


def zaloz(p, **a):
    return narzedzia.wywolaj(p, "osobne_zlecenie", {"zadanie": ZADANIE, "nazwa": "Oferty na ulotki", **a})


def test_tutaj_nowy_watek_z_wynikiem_i_plikiem(biuro, tmp_path):
    (tmp_path / "oferty.csv").write_text("a;1\nb;2")
    p = prosba(wejscie=tmp_path)
    tekst, blad = zaloz(p, pliki=["oferty.csv"])
    assert not blad, tekst
    assert "w nowym wątku tej rozmowy" in tekst and "tutaj tej części nie rób" in tekst
    czekaj_az(lambda: biuro.zrobione and "czeka" not in stany().values() and "pracuje" not in stany().values())
    zl, pliki = biuro.zrobione[0]
    assert (zl.miejsce, zl.zlecajacy, zl.tekst) == (Miejsce("slack", "T1", "C1", "800.1"), "U_ANIA", ZADANIE)
    assert pliki == {"oferty.csv": "a;1\nb;2"}
    assert zl.slowa == SLOWA and zl.wlasne == SLOWA  # zgodą są tylko słowa człowieka, nie treść od Kamila
    assert not zl.prywatna
    assert biuro.kanal.nowe == [("C1", "Robię to osobno: Oferty na ulotki. Wynik napiszę tutaj.")]
    assert "Najtańsza jest druga oferta." in biuro.kanal.teksty("800.1")
    assert biuro.kanal.teksty("1.1") == []


def test_prywatnie_z_kanalu_nic_nie_zostaje_na_kanale(biuro):
    tekst, blad = zaloz(prosba(), gdzie="prywatnie")
    assert not blad and "w rozmowie prywatnej w Slacku" in tekst
    czekaj_az(lambda: biuro.kanal.teksty("800.1"))
    zl, _ = biuro.zrobione[0]
    assert zl.miejsce.rozmowa == "D-U_ANIA" and zl.prywatna
    assert {r for r, _ in biuro.kanal.nowe} == {"D-U_ANIA"}
    with sesja() as s:
        assert s.get(ProwadzonyWatek, ("slack", "T1", "D-U_ANIA", "800.1")).zlecajacy == "U_ANIA"


def test_bez_rozmowy_prywatnej_mowi_co_dalej(biuro):
    biuro.kanal.prywatne = ()
    tekst, blad = zaloz(prosba(), gdzie="prywatnie")
    assert blad and "gdzie=tu" in tekst
    assert biuro.kanal.nowe == [] and biuro.zrobione == []


def test_zamkniety_kanal_zostaje_zamkniety(biuro):
    from openkamil.rozmowa import dziennik

    p = prosba(rozmowa="G1")
    with sesja() as s:
        dziennik.prowadz(s, p.miejsce, "U_ANIA", zamkniety=True)
    assert not zaloz(p)[1]
    with sesja() as s:
        assert s.get(ProwadzonyWatek, ("slack", "T1", "G1", "800.1")).zamkniety


def test_prosba_innej_osoby_nie_staje_sie_zgoda_wlasciciela(biuro):
    assert not zaloz(prosba(od_innej="U_GOSC"))[1]
    czekaj_az(lambda: biuro.zrobione)
    assert biuro.zrobione[0][0].od_innej == "U_GOSC"


def test_ta_sama_praca_po_restarcie_nie_zaklada_drugiego(biuro):
    p = prosba()
    assert not zaloz(p)[1]
    drugi = narzedzia.Praca(p.gdzie, kto=p.kto, miejsce=p.miejsce, slowa=p.slowa, zlecenie=p.zlecenie)
    tekst, _ = zaloz(drugi)
    assert "już ruszyło" in tekst and len(biuro.kanal.nowe) == 1
    assert not zaloz(prosba())[1]  # nowa prośba o to samo to nowe zlecenie
    assert len(biuro.kanal.nowe) == 2


def test_osobne_zlecenie_nie_zaklada_nastepnych(biuro):
    assert not zaloz(prosba())[1]
    czekaj_az(lambda: biuro.zrobione)
    zl, _ = biuro.zrobione[0]
    dziecko = prosba(nota=zl.nota)
    tekst, _ = zaloz(dziecko, zadanie=ZADANIE + " Drugi raz.")
    assert "już jest osobne zlecenie" in tekst and len(biuro.kanal.nowe) == 1


def test_z_jednej_prosby_najwyzej_piec(biuro):
    p = prosba()
    odp = [zaloz(p, zadanie=f"{ZADANIE} Część {i}.")[0] for i in range(6)]
    assert all("Założone" in x for x in odp[:5]) and "już 5 osobnych zleceń" in odp[5]
    assert len(biuro.kanal.nowe) == 5


def test_aplikacja_nowa_rozmowa_na_liscie(biuro, monkeypatch, tmp_path):
    from openkamil.ai.api import WynikZlecenia

    zrobione, w_toku = [], []

    def watek(zid):
        return next(x for x in rozmowy_aplikacji.lista() if x["id"] == zid)["dane"]

    def pracuj(o, zl, st):
        w_toku.append((watek(o["zid"]), [f.name for f in zl.zalaczniki.iterdir()]))
        zlecenia_okna.oddaj(o, zl, WynikZlecenia(tekst="Druga jest najtańsza.", dostawca=None, ok=True))
        zrobione.append((o, zl))

    monkeypatch.setattr(zlecenia_okna, "wykonaj", pracuj)
    (tmp_path / "oferty.csv").write_text("a;1")
    tekst, blad = zaloz(prosba(okno="zStara", wejscie=tmp_path), pliki=["oferty.csv"])
    assert not blad and "w nowej rozmowie na liście w aplikacji" in tekst
    czekaj_az(lambda: zrobione)
    o, zl = zrobione[0]
    nowa, pliki = w_toku[0]
    assert zl.tekst == ZADANIE and zl.wlasne == SLOWA and pliki == ["oferty.csv"]
    assert nowa["tytul"] == "Oferty na ulotki" and nowa["status"] == "w-toku"
    assert [m["kto"] for m in nowa["msgs"]] == ["ty", "kamil", "pracuje"]
    # Treść od Kamila nie stoi w rozmowie jako słowa człowieka: późniejsze wiadomości wzięłyby ją za zgodę.
    assert nowa["msgs"][0]["tekst"] == SLOWA
    nowa = watek(o["zid"])
    assert [m["kto"] for m in nowa["msgs"]] == ["ty", "kamil", "kamil"]
    assert nowa["msgs"][-1]["tekst"] == "Druga jest najtańsza."


def test_z_aplikacji_na_slacka_wlasciciela(biuro, monkeypatch):
    ja = type("Ja", (), {"w_komunikatorach": [("slack", "T1", "U_ANIA")]})()
    monkeypatch.setattr(dane_osoby, "ja", lambda: ja)
    tekst, blad = zaloz(prosba(okno="zStara"), gdzie="slack")
    assert not blad and "prywatnej w Slacku" in tekst
    czekaj_az(lambda: biuro.zrobione)
    assert biuro.zrobione[0][0].miejsce.rozmowa == "D-U_ANIA" and biuro.zrobione[0][0].prywatna
    tekst, blad = zaloz(prosba(okno="zStara"), gdzie="teams")
    assert blad and "Teams" in tekst


def test_nie_wlasciciel_nie_ma_aplikacji_a_zly_cel_ma_droge(biuro):
    tekst, blad = zaloz(prosba(), gdzie="aplikacja")
    assert blad and "właściciel" in tekst
    tekst, blad = zaloz(prosba(), gdzie="#marketing")
    assert blad and "wpisz to w zadanie" in tekst
    tekst, blad = narzedzia.wywolaj(prosba(), "osobne_zlecenie", {"zadanie": "zrób to"})
    assert blad and "samo za siebie" in tekst
    assert biuro.kanal.nowe == []


def test_stale_zadanie_i_pomocnik_go_nie_maja(biuro):
    for p in (prosba(rutyna=3), prosba(pomocnik=True)):
        assert narzedzia.wywolaj(p, "osobne_zlecenie", {"zadanie": ZADANIE})[1]
    assert biuro.kanal.nowe == []


def test_bez_kolejki_mowi_ze_tutaj():
    from openkamil import kolejka as kol
    from openkamil.__main__ import migruj

    migruj()
    kol._ustaw(None)
    assert "Zrób to w tej rozmowie" in zaloz(prosba())[0]
