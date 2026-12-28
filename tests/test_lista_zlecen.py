"""lista_zlecen: porządek po kilka naraz, cofnięcie i to, że nikt nie rusza ani nie widzi cudzych zleceń."""

import json
import re
import threading

import pytest

from openkamil import dane_osoby, historia_pracy, narzedzia, rozmowy_aplikacji, zgody, zlecenia_okna
from openkamil import kolejka as kol
from openkamil.ai.api import WynikZlecenia, rozmowy_w_toku
from openkamil.dawne_rozmowy import _znak
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rutyny import aplikacja
from openkamil.sterowanie import Sterowanie
from tests.test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401  (fikstura)
from tests.test_osobne_zlecenie import KanalZNumerami, prosba


def porzadek(p, **a):
    return narzedzia.wywolaj(p, "lista_zlecen", a)


def watek(zid, tytul, **pola):
    dane = {"tytul": tytul, "status": "gotowe", "msgs": [{"id": 1, "kto": "ty", "tekst": f"o {tytul}"}], **pola}
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaZapis(id=zid, dane=dane)])
    return _znak("aplikacja", zid)


def dane(zid):
    return next((x["dane"] for x in rozmowy_aplikacji.lista() if x["id"] == zid), None)


def zlecenie(osoba="U_ANIA", rozmowa="C9", tekst="Zrób zestawienie faktur", prywatna=False, stan="czeka", nr="7.7"):
    zl = Zlecenie(Miejsce("slack", "T1", rozmowa, nr), osoba, tekst, [], prywatna, slowa=tekst)
    with sesja() as s:
        w = ZlecenieWKolejce(
            stan=stan,
            kanal="slack",
            zespol="T1",
            rozmowa=rozmowa,
            watek=nr,
            wiadomosc=nr,
            zlecajacy=osoba,
            dane=kol.zapisz(zl, nr),
            # Odłożone na później, żeby samo nie ruszyło w trakcie testu.
            nie_przed=kol._teraz() + kol.timedelta(hours=3) if stan == "czeka" else None,
        )
        s.add(w)
        s.flush()
        return w.id


def stan(id_):
    with sesja() as s:
        return s.get(ZlecenieWKolejce, id_).stan


@pytest.fixture
def biuro(kolejka):  # noqa: F811
    k = kolejka()
    kanal = KanalZNumerami()
    k.zarejestruj(Rozmowa(kanal, lambda zl: "gotowe"))
    k.zarejestruj(Rozmowa(aplikacja.KanalAplikacji(), lambda zl: "gotowe"))
    return type("Biuro", (), {"kanal": kanal, "k": k})


# --- lista w aplikacji ------------------------------------------------------------------------------------------------
def test_kilka_naraz_i_cofniecie(biuro):
    a, b, c = watek("zA", "Faktury"), watek("zB", "Oferta dla Nowaka"), watek("zC", "Urlopy", archiwum=True)
    tu = watek("zTu", "Porządki")
    p = prosba(okno="zTu")
    lista, blad = porzadek(p)
    assert not blad and all(x in lista for x in (a, b, tu)) and c not in lista and "to ta rozmowa" in lista
    assert c in porzadek(p, ktore="archiwum")[0]
    assert b in (szukane := porzadek(p, czego="nowak")[0]) and a not in szukane

    tekst, blad = porzadek(p, co="archiwizuj", zlecenia=[a, b, c])
    assert not blad and "(2): „Faktury”, „Oferta dla Nowaka”" in tekst and "już tak było: „Urlopy”" in tekst
    assert dane("zA")["archiwum"] and dane("zB")["archiwum"] and dane("zA")["msgs"][0]["tekst"] == "o Faktury"
    tekst, _ = porzadek(p, co="cofnij")
    assert "Cofnięte (2)" in tekst
    assert not dane("zA").get("archiwum") and not dane("zB").get("archiwum") and dane("zC")["archiwum"]
    assert "Nie mam takiej zmiany" in porzadek(p, co="cofnij")[0]


def test_lista_mowi_co_da_sie_cofnac_a_przy_innych_tylko_stad(biuro):
    a, b = watek("zA", "Faktury"), watek("zB", "Oferta dla Nowaka")
    p = prosba(okno="zTu")
    assert "da się cofnąć" not in porzadek(p)[0]
    porzadek(p, co="przypnij", zlecenia=[a])
    porzadek(p, co="nazwij", zlecenia=[b], nazwy=["Nowak 2027"])
    lista, _ = porzadek(p)
    numery = re.findall(r"- zmiana (\d+) · .* · (.*)", lista)
    assert [x for _, x in numery] == ["nazwij: „Oferta dla Nowaka”", "przypnij: „Faktury”"]
    # Starsza zmiana cofa się po numerze, a nowsza zostaje.
    porzadek(p, co="cofnij", zmiana=int(numery[1][0]))
    assert not dane("zA").get("przypiete") and dane("zB")["tytul"] == "Nowak 2027"
    assert "Faktury”" not in porzadek(p)[0].split("da się cofnąć")[1]


def test_zatrzymane_da_sie_ruszyc_z_historii_a_przy_innych_nie_widac_prywatnego(biuro):
    k = zlecenie(rozmowa="D1", tekst="Ceny konkurencji", prywatna=True)
    p = prosba(rozmowa="D1", prywatna=True)
    porzadek(p, co="zatrzymaj", zlecenia=[f"k{k}"])
    assert "zatrzymaj: „Ceny konkurencji”" in porzadek(p)[0]
    praca, blad = narzedzia.wywolaj(p, "historia_pracy", {"praca": f"k{k}"})
    nr = int(re.search(r"co=cofnij i zmiana=(\d+)", praca).group(1))
    assert "Ceny konkurencji" not in porzadek(prosba(rozmowa="C1"))[0]
    assert "Cofnięte (1)" in porzadek(p, co="cofnij", zmiana=nr)[0]
    assert "cofnij" not in narzedzia.wywolaj(p, "historia_pracy", {"praca": f"k{k}"})[0]


def test_nazwy_i_przypiecie_wracaja_do_poprzednich(biuro):
    a, b = watek("zA", "Nowe zlecenie"), watek("zB", "Nowe zlecenie 2", przypiete=True)
    p = prosba(okno="zTu")
    tekst, blad = porzadek(p, co="nazwij", zlecenia=[b, a], nazwy=["Leasing auta", "Remont  biura"])
    assert not blad and dane("zA")["tytul"] == "Remont biura" and dane("zB")["tytul"] == "Leasing auta"
    pierwsza = int(tekst.split("zmiana=")[1].split(".")[0])
    porzadek(p, co="przypnij", zlecenia=[a])
    assert porzadek(p)[0].splitlines()[1].endswith("przypięte")
    # Cofnięcie wskazanej, starszej zmiany: przypięcie zostaje, a nazwa zmieniona potem ręcznie też.
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaZapis(id="zB", dane={"tytul": "Leasing 2027"})])
    tekst, _ = porzadek(p, co="cofnij", zmiana=pierwsza)
    assert dane("zA")["tytul"] == "Nowe zlecenie" and dane("zA")["przypiete"]
    assert dane("zB")["tytul"] == "Leasing 2027" and "ktoś zmienił to później" in tekst
    porzadek(p, co="cofnij")
    assert not dane("zA").get("przypiete")


def test_bledy_mowia_co_poprawic(biuro):
    a = watek("zA", "Faktury")
    p = prosba(okno="zTu")
    for pola, slowo in (
        ({"co": "nazwij", "zlecenia": [a]}, "nazwy"),
        ({"co": "archiwizuj"}, "co=pokaz"),
        ({"co": "archiwizuj", "zlecenia": ["r00000000"]}, "nie ma tego na liście"),
        ({"co": "usun", "zlecenia": [a]}, "archiwizuj"),
        ({"ktore": "stare"}, "aktywne"),
    ):
        tekst, blad = porzadek(p, **pola)
        assert blad and slowo in tekst, tekst
    assert dane("zA") == dane("zA") | {"tytul": "Faktury"} and not dane("zA").get("archiwum")


def test_usunieta_rozmowa_zabiera_swoj_zapis_cofniecia(biuro):
    a, b = watek("zA", "Tajna sprawa"), watek("zB", "Faktury")
    p = prosba(okno="zTu")
    porzadek(p, co="archiwizuj", zlecenia=[a, b])
    rozmowy_aplikacji.usun("zA")
    assert [x.dane["zid"] for x in historia_pracy.zmiany(["wlasciciel", "aplikacja::ty"])] == ["zB"]
    tekst, _ = porzadek(p, co="cofnij")
    assert "Tajna" not in tekst and not dane("zB").get("archiwum")


# --- zatrzymanie ------------------------------------------------------------------------------------------------------
def test_zatrzymanie_kilku_zlecen_i_powrot(biuro):
    a, b = zlecenie(tekst="Zestawienie faktur"), zlecenie(tekst="Opis produktu", nr="8.8")
    p = prosba(prywatna=True, rozmowa="D1")
    lista, _ = porzadek(p)
    assert f"k{a}" in lista and f"k{b}" in lista
    tekst, blad = porzadek(p, co="zatrzymaj", zlecenia=[f"k{a}", f"k{b}"])
    assert not blad and "Zatrzymane (2)" in tekst and {stan(a), stan(b)} == {"zatrzymane"}
    tekst, _ = porzadek(p, co="cofnij")
    assert "ruszyły same" in tekst and "nie dopytuj" in tekst
    czekaj_az(lambda: {stan(a), stan(b)} == {"gotowe"})


def test_zatrzymanie_pracy_z_okna_i_powrot(biuro, monkeypatch):
    znak = watek("zA", "Długi raport")
    start, dalej = threading.Event(), []

    def wykonaj(o, zl, st):
        dalej.append((o, zl))
        zlecenia_okna.oddaj(o, zl, WynikZlecenia(tekst="Raport gotowy.", dostawca=None, ok=True))

    monkeypatch.setattr(zlecenia_okna, "wykonaj", wykonaj)
    st = Sterowanie()

    def okno():
        from openkamil.ai import api

        praca = api.zacznij_prace("zA", st)
        with zlecenia_okna.kopia(
            "zA", 5, st, tekst="Zrób raport", historia="", slowa=("Zrób raport",), zalaczniki=None, skad="o", wybor={}
        ):
            start.set()
            czekaj_az(lambda: st.czy_zatrzymane)
        api.koniec_pracy("zA", praca)

    t = threading.Thread(target=okno)
    t.start()
    start.wait(5)
    p = prosba(okno="zTu")
    assert "teraz nad tym pracuje" in porzadek(p, ktore="trwa")[0]
    tekst, blad = porzadek(p, co="zatrzymaj", zlecenia=[znak])
    assert not blad and "Zatrzymane (1)" in tekst
    t.join(5)
    assert st.czy_zatrzymane and "zA" not in rozmowy_w_toku()
    tekst, _ = porzadek(p, co="cofnij")
    assert "Cofnięte (1)" in tekst
    czekaj_az(lambda: dane("zA")["msgs"][-1].get("tekst") == "Raport gotowy." if dalej else False)
    zl = dalej[0][1]
    # Słowa człowieka zostają jego, a praca zaczyna od sprawdzenia, co już zrobiono.
    assert zl.tekst == zl.wlasne == "Zrób raport" and "Zacznij od sprawdzenia" in zl.nota


def test_wlasnej_pracy_nie_zatrzymuje(biuro, monkeypatch):
    znak = watek("zTu", "Porządki")
    tekst, blad = porzadek(prosba(okno="zTu"), co="zatrzymaj", zlecenia=[znak])
    assert blad and "przycisk „Zatrzymaj”" in tekst


# --- kto co widzi -----------------------------------------------------------------------------------------------------
def test_cudzych_nie_widac_i_nie_da_sie_ruszyc(biuro, monkeypatch):
    monkeypatch.setattr(dane_osoby, "ja", lambda: type("Ja", (), {"w_komunikatorach": []})())
    znak = watek("zA", "Sprawa właściciela")
    cudze = zlecenie(osoba="U_OLA", tekst="Zwolnienie Marka")
    for p in (prosba(prywatna=True, rozmowa="D1"), prosba(rozmowa="C9"), prosba(okno="zTu")):
        assert "Marka" not in porzadek(p, ktore="wszystkie")[0]
        tekst, blad = porzadek(p, co="zatrzymaj", zlecenia=[f"k{cudze}"])
        assert blad and "Marka" not in tekst and stan(cudze) == "czeka"
    p = prosba(prywatna=True, rozmowa="D1")
    assert "właściciela" not in porzadek(p, ktore="wszystkie")[0]
    assert porzadek(p, co="archiwizuj", zlecenia=[znak])[1] and not dane("zA").get("archiwum")


def test_na_kanale_tylko_wlasne_z_tej_rozmowy(biuro, monkeypatch):
    ja = type("Ja", (), {"w_komunikatorach": [("slack", "T1", "U_ANIA")]})()
    monkeypatch.setattr(dane_osoby, "ja", lambda: ja)
    znak = watek("zA", "Podwyżki")
    tutaj = zlecenie(rozmowa="C1", tekst="Lista gości")
    prywatne = zlecenie(rozmowa="D1", prywatna=True, tekst="Pensje zespołu", nr="9.1")
    obok = zlecenie(rozmowa="C9", tekst="Budżet zarządu", nr="9.2")
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto == "slack:T1:U_ANIA")
    dm, kanal = prosba(prywatna=True, rozmowa="D1"), prosba(rozmowa="C1")
    dm.gdzie, kanal.gdzie = (Gdzie(WLASCICIEL, "slack:T1", prywatna=x) for x in (True, False))
    porzadek(dm, co="archiwizuj", zlecenia=[znak])
    wszystko, _ = porzadek(kanal, ktore="wszystkie")
    assert f"k{tutaj}" in wszystko and "inni" in wszystko
    assert not any(x in wszystko for x in ("Podwyżki", "Pensje", "Budżet", f"k{prywatne}", f"k{obok}"))
    # Cofnięcie na kanale nie sięga po porządki z rozmowy prywatnej.
    tekst, _ = porzadek(kanal, co="cofnij")
    assert "Podwyżki" not in tekst and dane("zA")["archiwum"]
    # Ta sama osoba w rozmowie prywatnej widzi swoje i cofa.
    assert "Cofnięte (1): „Podwyżki”" in porzadek(dm, co="cofnij")[0] and not dane("zA").get("archiwum")
    assert all(x in porzadek(dm)[0] for x in ("Podwyżki", "Pensje", "Budżet"))


def test_zlecenia_z_komunikatora_nie_da_sie_przypiac(biuro):
    a = zlecenie()
    tekst, blad = porzadek(prosba(prywatna=True, rozmowa="D1"), co="przypnij", zlecenia=[f"k{a}"])
    assert blad and "da się je tylko zatrzymać" in tekst


def test_zapis_cofniecia_jest_zaszyfrowany(biuro):
    a = watek("zA", "Tajna sprawa")
    porzadek(prosba(okno="zTu"), co="archiwizuj", zlecenia=[a])
    surowe = historia_pracy._sciezka().read_bytes()
    assert b"Tajna" not in surowe and json.dumps("zA").encode() not in surowe
