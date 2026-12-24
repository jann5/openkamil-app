"""Czyja jest poczta w przeglądarce: właściciel loguje się prywatnie, a jego skrzynkę ktoś inny dostaje za jego zgodą.

Atrapa strony udaje pocztę z logowaniem: przed logowaniem przenosi na login.example.net, po nim pokazuje skrzynkę."""

import pytest

from openkamil import narzedzia, rutyny, szkice, zespol_prosby
from openkamil import zespol as zespol_mod
from openkamil.jezyk_okna import tytul_po_angielsku
from openkamil.pamiec import WLASCICIEL
from openkamil.poczta import w_przegladarce
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor, zgoda_skrzynki
from openkamil.przegladarka.przegladarki import GLOWNA
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rutyny.pora import rozpoznaj
from openkamil.zespol import Zespol
from tests.test_przegladarka import ANIA, GDZIE, Atrapa, wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import OBCY, otworz, zlecenie
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture
from tests.test_zespol_prosby import Kanal, Wykonawca

MOJA, BIURO, OLI = "jan@prywatny.example", "biuro@firma.example", "ola@firma.example"
POCZTA = "poczta.example.com"
KTO_OLA, OLA = "slack:T1:UKOLEGA", "UKOLEGA"
ZDANIE = "[Do przekazania jednym zdaniem w odpowiedzi]"


@pytest.fixture
def poczta(okna, monkeypatch, tmp_path):  # noqa: F811, ARG001
    """`stan[id przeglądarki]` = login, na który jest zalogowana; bez wpisu strona poczty chce logowania."""
    stan: dict[str, str] = {}
    js = Atrapa.js

    def odczyt(self, karta, op, **a):
        w = js(self, karta, op, **a)
        if op not in ("odczyt", "stan"):
            return w
        login = stan.get(next(i for i, o in okna.items() if o is self))
        if POCZTA in self.adres and login:
            w |= {"konto": {"zalogowano": True, "login": login, "logowanie": False}, "tytul": f"Odebrane - {login}"}
        elif POCZTA in self.adres:
            w |= {
                "adres": f"https://login.example.net/?dalej=https://{POCZTA}/",
                "konto": {"zalogowano": False, "login": "", "logowanie": True},
            }
        return w

    monkeypatch.setattr(Atrapa, "js", odczyt)
    monkeypatch.setattr(w_przegladarce, "_plik", lambda: tmp_path / "przegladarka.json")
    monkeypatch.setattr(npz, "wlaczone", lambda: True)
    return stan


@pytest.fixture
def slack(poczta, tmp_path, monkeypatch):  # noqa: ARG001
    kanal, wyk = Kanal(), Wykonawca()
    rozmowa = Rozmowa(kanal, wyk, uruchom=lambda f: f())
    monkeypatch.setattr(zespol_prosby, "_rozmowa_kanalu", lambda k: rozmowa if k == "slack" else None)
    dostarczone = []
    monkeypatch.setitem(zespol_prosby.DOSTARCZ, "slack", lambda m, w, i: dostarczone.append((w, i)) or True)
    z = Zespol(tmp_path / "zespol", "https://k.example/start/", lambda team: "UANIA")
    z.zapamietaj_nazwe("slack", "T1", OLA, "Ola")
    monkeypatch.setattr(zespol_mod, "_zespol", z)
    s = type("Slack", (), {})()
    s.kanal, s.wyk, s.dostarczone = kanal, wyk, dostarczone
    return s


def oli(watek="1700000000.0009", slowa="sprawdź, czy przyszła faktura", **k):
    return zlecenie(OBCY, watek, KTO_OLA, zadanie=slowa, slowa=(slowa,), **k)


def moje():
    return {w["nazwa"]: w for w in npz.przegladarki()}


def zmien(p, **a):
    return wywolaj(p, "narzedzia_wywolaj", nazwa="przegladarki_zmien", argumenty=a)


def karty():
    return [s for s in szkice.czekajace(ANIA) if s.narzedzie == zgoda_skrzynki.NARZEDZIE]


def we_wspolnej(poczta, login=MOJA):
    poczta[GLOWNA] = login
    wybor.zauwazono_konto(GLOWNA, POCZTA, login)


# --- właściciel -------------------------------------------------------------------------------------------------------
def test_wlasciciel_loguje_sie_do_poczty_w_swojej_prywatnej_bez_pytania(poczta):
    p = zlecenie()
    tekst, blad = otworz(p)
    assert not blad and moje()["Prywatna"]["prywatna"] and p.przegladarka["nazwa"] == "Prywatna"
    assert "„Prywatna” (właśnie powstała)" in tekst and "nie pytaj" in tekst and ZDANIE not in tekst
    id_ = moje()["Prywatna"]["id"]
    poczta[id_] = MOJA  # człowiek się zalogował
    tekst, _ = wywolaj(p, "przegladarka_odczyt")
    assert ZDANIE in tekst and "„Prywatna”" in tekst and "udostępnij zespołowi" in tekst
    assert ZDANIE not in wywolaj(p, "przegladarka_odczyt")[0]  # jeden raz
    tekst, blad = otworz(zlecenie(watek="2.0"))
    assert not blad and "Przeglądarka: „Prywatna”" in tekst and ZDANIE not in tekst
    assert len(npz.przegladarki()) == 2


def test_istniejaca_prywatna_wystarcza_a_limit_przegladarek_nie_blokuje(poczta, monkeypatch):
    npz.dodaj_przegladarke("Moje sprawy", prywatna=True)
    otworz(p := zlecenie())
    assert p.przegladarka["nazwa"] == "Moje sprawy" and len(npz.przegladarki()) == 2


def test_gdy_prywatnej_nie_da_sie_zalozyc_mowi_ze_to_wspolna(poczta, monkeypatch):
    def pelno(*_a, **_k):
        raise npz.BladPrzegladarki("jest już 20 przeglądarek")

    monkeypatch.setattr(npz, "dodaj_przegladarke", pelno)
    tekst, blad = otworz(zlecenie())
    assert not blad and "jest już 20 przeglądarek" in tekst and "cały zespół" in tekst


def test_wskazana_i_wspolna_przegladarka_zostaja(poczta):
    b = npz.dodaj_przegladarke("Firma B")
    for p, a in (
        (zlecenie(), {"przegladarka": "Firma B"}),
        (zlecenie(), {"skrzynka": "wspolna"}),  # np. biuro@
    ):
        assert not otworz(p, **a)[1] and not p.przegladarka.get("prywatna")
    wywolaj(zlecenie(watek="5.0"), "przegladarki_wybierz", nazwa="Firma B")
    otworz(p := zlecenie(watek="5.0"))
    assert p.przegladarka["id"] == b["id"] and "Prywatna" not in moje()


def test_wlasciciel_dalej_pracuje_w_poczcie_ktora_ma_we_wspolnej(poczta):
    npz.dodaj_przegladarke("Firma B")
    we_wspolnej(poczta)
    for a in ({}, {"skrzynka": "swoja"}):
        tekst, blad = otworz(p := zlecenie(), **a)
        assert not blad and p.przegladarka["id"] == GLOWNA and MOJA in tekst
    assert "Prywatna" not in moje()


def test_stale_zadanie_nie_zaklada_przegladarki(poczta):
    kanal = rutyny.Gdzie("slack", "T1", "C1", prywatna=False)
    id_ = rutyny.zaloz(wlasciciel="UANIA", gdzie=kanal, tresc="sprawdź pocztę", pora=rozpoznaj("codziennie o 8:00"))
    assert not otworz(narzedzia.Praca(GDZIE, kto=ANIA, rutyna=id_))[1] and len(npz.przegladarki()) == 1


def test_udostepnienie_prywatnej_i_cofniecie(poczta, slack):
    otworz(zlecenie())
    id_ = moje()["Prywatna"]["id"]
    poczta[id_] = MOJA
    otworz(p := zlecenie())
    zmien(p, nazwa="Prywatna", prywatna=False)
    sz = szkice.szkic(p.szkice[-1])
    assert MOJA in sz.podglad and not wybor.zespolowa(id_, POCZTA)  # nic przed kliknięciem
    assert szkice.zatwierdz(sz.id, ANIA).ok
    tekst, blad = otworz(oli())
    assert not blad and "Przeglądarka: „Prywatna”" in tekst and karty() == []
    p = zlecenie()
    assert not zmien(p, nazwa="Prywatna", prywatna=True)[1] and not p.szkice
    otworz(kolega := oli())
    assert kolega.przegladarka["id"] != id_


@pytest.mark.parametrize("en", [False, True])
def test_przycisk_udostepnij_dziala_od_razu_i_tylko_dla_samej_poczty(poczta, slack, en):
    from tests.test_przegladarka import WATEK as TU

    otworz(zlecenie())
    id_ = moje()["Prywatna"]["id"]
    assert zgoda_skrzynki.przycisk(TU, "UANIA", en) == ""  # jeszcze nikt się nie zalogował
    poczta[id_] = MOJA
    otworz(zlecenie())
    podpis = zgoda_skrzynki.przycisk(TU, "UANIA", en)
    assert podpis == ("Share this mailbox with the team" if en else "Udostępnij tę pocztę zespołowi")
    assert (
        zgoda_skrzynki.przycisk(TU, OLA, en) == "" and zgoda_skrzynki.kliknieto(TU, "UANIA", "Wyślij to Annie") is None
    )
    wybor.zapisz_konto(id_, "bank.example.com", MOJA)  # z bankiem: najpierw karta z listą kont
    assert zgoda_skrzynki.przycisk(TU, "UANIA", en) == ""
    assert ("card" if en else "kartę") in zgoda_skrzynki.kliknieto(TU, "UANIA", podpis) and otworz(oli())[1] is False
    assert moje()["Prywatna"]["prywatna"]
    wybor.wylogowano(id_, "bank.example.com")
    assert ("Done" if en else "Gotowe") in zgoda_skrzynki.kliknieto(TU, "UANIA", podpis)
    assert not moje()["Prywatna"].get("prywatna") and wybor.zespolowa(id_, POCZTA)
    assert MOJA in otworz(oli("9.9"), przegladarka="Prywatna")[0]


def test_poczta_zespolu_na_karcie_i_cofniecie_od_razu(poczta, slack):
    we_wspolnej(poczta, BIURO)
    p = zlecenie()
    zmien(p, nazwa="Główna", poczta_zespolu=True)
    sz = szkice.szkic(p.szkice[-1])
    assert "Udostępnić zespołowi pocztę" in sz.tytul and BIURO in sz.podglad and otworz(oli())[1]
    assert szkice.zatwierdz(sz.id, ANIA).ok
    assert BIURO in otworz(oli())[0]
    p = zlecenie()
    assert not zmien(p, nazwa="Główna", poczta_zespolu=False)[1] and not p.szkice
    assert otworz(oli())[1]


def test_skrzynka_zespolu_po_wygasnieciu_zostaje_we_wspolnej(poczta):
    we_wspolnej(poczta, BIURO)
    wybor.udostepnij_skrzynke(GLOWNA, POCZTA, BIURO)
    del poczta[GLOWNA]
    otworz(zlecenie())
    assert "Prywatna" not in moje()


# --- ktoś inny i poczta właściciela -------------------------------------------------------------------------------------
@pytest.mark.parametrize("en", [False, True])
def test_inna_osoba_czeka_na_zgode_a_wlasciciel_ma_karte(poczta, slack, en):
    we_wspolnej(poczta)
    p = oli()
    p.jezyk_karty = en
    tekst, blad = otworz(p)
    assert blad and "skrzynka=wspolna" in tekst and "nie pytaj" in tekst and MOJA not in tekst
    tekst, blad = otworz(p, skrzynka="wspolna")
    assert not blad and "Właściciel dostał kartę" in tekst and MOJA not in tekst and POCZTA not in tekst
    [k] = karty()
    assert slack.dostarczone == [("UANIA", k.id)] and p.szkice == []
    assert MOJA in k.podglad and "sprawdź, czy przyszła faktura" in k.podglad and "Ola" in k.tytul
    podpisy = [w[1] for w in k.wybory]
    assert podpisy == (
        ["Yes, it’s a shared inbox", "Only this once"] if en else ["Tak, to skrzynka wspólna", "Tylko ten raz"]
    )
    assert ("asks for access" in tytul_po_angielsku(k.tytul)) and (("Ola writes:" in k.podglad) is en)
    assert "już kartę" in otworz(p, skrzynka="wspolna")[0] and len(karty()) == 1  # bez drugiej karty


def test_zgoda_na_stale_wznawia_zadanie_i_obejmuje_tylko_te_skrzynke(poczta, slack):
    we_wspolnej(poczta, BIURO)
    otworz(oli(), skrzynka="wspolna")
    [k] = karty()
    assert not szkice.zatwierdz(k.id, KTO_OLA, wybor="zawsze").ok  # Ola nie zgadza się za właściciela
    assert szkice.zatwierdz(k.id, ANIA, wybor="zawsze").ok
    [zl] = slack.wyk.zlecenia
    assert zl.zlecajacy == OLA and zl.miejsce.watek == "1700000000.0009" and "faktura" in zl.tekst
    assert not any(BIURO in x[1] for x in slack.kanal.odpisano)
    tekst, blad = otworz(oli("7.0"), skrzynka="wspolna")  # następne zadanie, bez pytania
    assert not blad and karty() == [] and "Główna" in wywolaj(oli(), "przegladarki_lista")[0]
    we_wspolnej(poczta)  # ktoś przelogował się na prywatną: zgoda jej nie obejmuje
    tekst, blad = otworz(oli("8.0"))
    assert blad and MOJA not in tekst


def test_zgoda_na_raz_dziala_w_tym_zadaniu_i_tylko_dla_tej_osoby(poczta, slack):
    we_wspolnej(poczta)
    p = oli(zlecenie="jeden")
    otworz(p, skrzynka="wspolna")
    assert szkice.zatwierdz(karty()[0].id, ANIA, wybor="raz").ok
    [zl] = slack.wyk.zlecenia
    assert zl.ciag == "jeden"
    assert not otworz(oli(zlecenie="jeden"), skrzynka="wspolna")[1]
    assert otworz(oli(zlecenie="drugie"))[1]
    obcy = zlecenie(OBCY.__class__("ktos", "slack:T1", autor="UKTOS"), kto="slack:T1:UKTOS", zlecenie="jeden")
    assert otworz(obcy)[1]


def test_odmowa_mowi_osobie_co_dalej(poczta, slack):
    we_wspolnej(poczta)
    otworz(oli(), skrzynka="wspolna")
    assert szkice.odrzuc(karty()[0].id, ANIA).ok
    assert slack.wyk.zlecenia == []
    miejsce, tekst, komu, _ = slack.kanal.odpisano[-1]
    assert miejsce.watek == "1700000000.0009" and komu == OLA
    assert "Nie mam zgody" in tekst and "w mojej poczcie" in tekst and MOJA not in tekst
    assert otworz(oli())[1]


def test_limit_czekajacych_prosb(poczta, slack):
    we_wspolnej(poczta)
    for i in range(zgoda_skrzynki.NA_OSOBE):
        assert not otworz(oli(f"{i}.0"), skrzynka="wspolna")[1]
    tekst, blad = otworz(oli("9.0"), skrzynka="wspolna")
    assert blad and "najpierw" in tekst and len(karty()) == zgoda_skrzynki.NA_OSOBE


def test_bez_komunikatora_mowi_jak_wlasciciel_moze_sie_zgodzic(poczta):
    we_wspolnej(poczta)
    p = narzedzia.Praca(OBCY, kto=KTO_OLA)
    tekst, blad = otworz(p, skrzynka="wspolna")
    assert blad and "to skrzynka wspólna dla zespołu" in tekst and MOJA not in tekst


def test_zadna_inna_droga_nie_pokazuje_cudzej_poczty(poczta, slack):
    we_wspolnej(poczta)
    otworz(zlecenie())  # właściciel ma ją otwartą na karcie
    p = oli()
    for nazwa, a in (
        ("przegladarka_odczyt", {}),
        ("przegladarka_zrzut", {}),
        ("przegladarka_klawisz", {"klawisz": "tab"}),
        ("przegladarka_przelacz", {"nr": 1}),
        ("przegladarka_karty", {}),
    ):
        wynik, blad = wywolaj(p, nazwa, **a)
        assert MOJA not in str(wynik) and (blad or nazwa == "przegladarka_karty"), (nazwa, wynik)
    assert okna_bez_zmian(p)


def okna_bez_zmian(p) -> bool:
    return p.odczyt_strony is None


def test_zwykla_strona_wspolna_dziala_bez_zgody(poczta, slack):
    we_wspolnej(poczta)
    assert not otworz(oli(), "sklep.example.com")[1] and karty() == []


# --- ktoś inny i jego własna poczta -------------------------------------------------------------------------------------
@pytest.mark.parametrize("wlasciciela_we_wspolnej", [True, False])
def test_wlasna_skrzynka_innej_osoby_nie_czeka_na_nikogo(poczta, slack, wlasciciela_we_wspolnej):
    if wlasciciela_we_wspolnej:
        we_wspolnej(poczta)
    p = oli()
    tekst, blad = otworz(p, skrzynka="swoja")
    assert not blad and p.przegladarka["nazwa"] == "Prywatna: Ola" and karty() == []
    id_ = p.przegladarka["id"]
    poczta[id_] = OLI
    tekst, blad = wywolaj(p, "przegladarka_odczyt")
    assert not blad and OLI in tekst and ZDANIE in tekst and "udostępnij" not in tekst
    otworz(p := oli("8.0"))  # następnym razem od razu tam
    assert p.przegladarka["id"] == id_
    # Właściciel ani nikt inny jej nie widzi i na nią nie trafia.
    assert "Prywatna: Ola" not in wywolaj(zlecenie(), "przegladarki_lista")[0]
    otworz(w := zlecenie())
    assert w.przegladarka is None or w.przegladarka["id"] != id_
    assert not any(k["id"] == id_ for k in wybor.z_kontami(wlasciciel=True))


def test_nikt_nie_zalogowany_inna_osoba_dostaje_wlasna_przegladarke(poczta, slack):
    otworz(p := oli())
    assert p.przegladarka["nazwa"] == "Prywatna: Ola" and wybor.czyje() == {p.przegladarka["id"]: "kolega"}
    assert WLASCICIEL not in wybor.czyje().values()
