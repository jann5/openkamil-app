"""Kamil–Kamil: pula udostępnionych, pytanie do zespołu, prośba, zgoda właściciela i dokończenie zlecenia.

Dwa (albo trzy) komputery w jednym procesie: każdy ma własny katalog danych z pulą, a centralę udaje atrapa, która
dostarcza wiadomości w osobnych wątkach (jak prawdziwy przekaźnik) i wpisuje nadawcę sama.
"""

import json
import threading
import time
from pathlib import Path

import pytest

from openkamil import kamile, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.pamiec import WLASCICIEL, Gdzie, zapisz_fakt
from openkamil.rozmowa.model import Miejsce
from openkamil.wspolne import BEZ_PYTANIA, NIGDY, ZA_ZGODA, BladPuli, Pula, pasuje

ZESPOL = "T1"
ANIA, MAREK, OLA = "UANIA", "UMAREK", "UOLA"


class Centrala:
    """Atrapa centrali: kto jest online, imiona i opisy pul, dostarczanie wiadomości z podpisem nadawcy."""

    def __init__(self):
        self.kamile: dict[str, kamile.Kamile] = {}
        self.online: set[str] = set()
        self.nazwy: dict[str, str] = {}
        self.skrzynki: dict[str, list] = {}
        self.wyslane: list[tuple[str, str, dict]] = []

    def lacze(self, osoba: str):
        c = self

        class L:
            def wyslij(self, do: str, dane: dict) -> bool:
                c.wyslane.append((osoba, do, dane))
                cele = [o for o in c.kamile if o != osoba] if do == "*" else [do] if do in c.kamile else []
                for o in cele:
                    if o in c.online:
                        threading.Thread(target=c.kamile[o].odbierz, args=(osoba, json.loads(json.dumps(dane)))).start()
                    elif do != "*":
                        c.skrzynki.setdefault(o, []).append((osoba, dane))
                return True

            def katalog(self, czas: float = 5.0) -> list[dict]:
                return [
                    {"osoba": o, "nazwa": c.nazwy[o], "opis": k.pula.opis(), "online": o in c.online}
                    for o, k in c.kamile.items()
                    if o != osoba
                ]

        return L()

    def wlacz(self, osoba: str) -> None:
        """Komputer się budzi: dostaje to, co czekało w skrzynce."""
        self.online.add(osoba)
        for od, dane in self.skrzynki.pop(osoba, []):
            self.kamile[osoba].odbierz(od, dane)


@pytest.fixture
def zespol(tmp_path):
    migruj()
    c = Centrala()
    wznowione: dict[str, list] = {}
    karty: dict[str, list] = {}
    prosby: dict[str, list] = {}

    def komputer(osoba: str, nazwa: str, online: bool = True) -> kamile.Kamile:
        katalog = tmp_path / osoba
        katalog.mkdir()
        wznowione[osoba], karty[osoba], prosby[osoba] = [], [], []
        k = kamile.Kamile(
            Pula(katalog),
            c.lacze(osoba),
            kamile.Ja(ZESPOL, osoba, nazwa),
            katalog,
            pokaz_karte=lambda sz, p: karty[osoba].append((sz, p)),
            pokaz_prosbe=lambda p: prosby[osoba].append(p),
            wznow=lambda p, w: wznowione[osoba].append((p, w)),
        )
        c.kamile[osoba], c.nazwy[osoba] = k, nazwa
        if online:
            c.online.add(osoba)
        return k

    return c, komputer, wznowione, karty, prosby


def folder_ofert(k: kamile.Kamile, tryb: str = BEZ_PYTANIA, typy=("pdf", "excel")) -> Path:
    f = k.katalog / "Oferty"
    (f / "2026").mkdir(parents=True)
    (f / "2026" / "Oferta_Hurtownia_Demo.pdf").write_bytes(b"%PDF oferta hurtownia")
    (f / "Cennik 2026.xlsx").write_bytes(b"PK cennik")
    (f / "notatki.txt").write_text("prywatne")
    (f / ".ukryty.pdf").write_bytes(b"x")
    k.pula.zapisz(
        {
            "opis": "Oferty i cenniki dla klientów",
            "zrodla": [{"rodzaj": "folder", "sciezka": str(f), "tryb": tryb, "typy": list(typy)}],
        }
    )
    return f


def czekaj(warunek, s: float = 5.0) -> bool:
    koniec = time.time() + s
    while time.time() < koniec:
        if warunek():
            return True
        time.sleep(0.02)
    return False


# --- pula -------------------------------------------------------------------------------------------------------------
def test_pula_domyslnie_za_zgoda_i_bez_folderow(tmp_path):
    p = Pula(tmp_path)
    assert [(z.rodzaj, z.tryb) for z in p.zrodla()] == [("pliki_kamila", ZA_ZGODA), ("pamiec", ZA_ZGODA)]
    assert p.elementy() == [] and p.opis() == ""


def test_pula_rodzaje_plikow_wykluczenia_i_nigdy(zespol):
    _, komputer, *_ = zespol
    k = komputer(MAREK, "Marek Nowak")
    f = folder_ofert(k, typy=("pdf",))
    nazwy = [e.nazwa for e in k.pula.elementy()]
    assert nazwy == ["Oferta_Hurtownia_Demo.pdf"]  # tylko PDF, bez ukrytych i bez .txt
    (oferta,) = k.pula.elementy()
    assert oferta.dla_innych() == {
        "id": oferta.id,
        "rodzaj": "plik",
        "nazwa": "Oferta_Hurtownia_Demo.pdf",
        "rozmiar": oferta.rozmiar,
        "tryb": BEZ_PYTANIA,
    }
    assert "sciezka" not in json.dumps(oferta.dla_innych())
    k.pula.wyklucz(oferta.id)
    assert k.pula.elementy() == [] and k.pula.element(oferta.id) is None
    k.pula.wyklucz(oferta.id, False)
    u = k.pula.ustawienia()
    u["zrodla"][0]["tryb"] = NIGDY
    k.pula.zapisz(u)
    assert k.pula.elementy() == [] and k.pula.szukaj("oferta") == []
    assert f.is_dir()


@pytest.mark.parametrize("sciezka", ["/nie/ma/takiego", "wzgledna/sciezka", "~"])
def test_pula_nie_przyjmuje_zlego_folderu(tmp_path, sciezka):
    with pytest.raises(BladPuli):
        Pula(tmp_path).zapisz({"zrodla": [{"rodzaj": "folder", "sciezka": sciezka}]})


def test_szukanie_z_odmiana_i_bez_polskich_znakow():
    assert pasuje("ofertę dla hurtowni", "Oferta_Hurtownia_Demo.pdf") == 2
    assert pasuje("oferte hurtownia", "Oferta_Hurtownia_Demo.pdf") == 2
    assert pasuje("faktura 12", "faktura 125.pdf") == 2 and pasuje("faktura 12", "faktura 13.pdf") == 1
    assert pasuje("umowa", "Oferta_Hurtownia_Demo.pdf") == 0


def test_pamiec_zespolu_w_puli_prywatne_fakty_nie(zespol):
    _, komputer, *_ = zespol
    k = komputer(MAREK, "Marek Nowak")
    zapisz_fakt(Gdzie(WLASCICIEL), "Rabat dla Hurtowni Demo to 10%", "zespol")
    zapisz_fakt(Gdzie(WLASCICIEL), "Moja pensja to tajemnica", "osoba")
    assert [e.tekst for e in k.pula.elementy()] == ["Rabat dla Hurtowni Demo to 10%"]
    (fakt,) = k.pula.szukaj("Rabat")
    assert fakt.dla_innych()["nazwa"] == "Ustalenie zespołu"
    assert "10%" not in str(fakt.dla_innych())


# --- pytanie do zespołu -----------------------------------------------------------------------------------------------
def test_szukaj_pyta_wlaczone_kamile_a_wylaczone_sa_z_opisem(zespol):
    _, komputer, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    folder_ofert(marek)
    ola = komputer(OLA, "Ola Wiśniewska", online=False)
    ola.pula.zapisz({"opis": "Umowy z dostawcami", "zrodla": []})
    wyniki = ania.szukaj("oferta dla Hurtowni Demo")
    po_osobie = {w.osoba: w for w in wyniki}
    assert [e["nazwa"] for e in po_osobie[MAREK].elementy] == ["Oferta_Hurtownia_Demo.pdf"]
    assert po_osobie[OLA].online is False and po_osobie[OLA].opis == "Umowy z dostawcami"
    opis = kamile.opis_trafien(wyniki)
    assert "Marek Nowak" in opis and "od razu" in opis and "Ma to jedna osoba" in opis
    assert "Ola Wiśniewska (udostępnia: Umowy z dostawcami)" in opis


def test_gdy_ma_kilka_osob_kamil_pyta_od_kogo_a_gdy_nikt_kto_moze_miec(zespol):
    _, komputer, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    folder_ofert(komputer(MAREK, "Marek Nowak"))
    folder_ofert(komputer(OLA, "Ola Wiśniewska"))
    assert "od kogo wziąć" in kamile.opis_trafien(ania.szukaj("oferta hurtownia"))
    assert "kto może to mieć" in kamile.opis_trafien(ania.szukaj("umowa najmu biura"))


# --- prośba -----------------------------------------------------------------------------------------------------------
def test_rzecz_bez_pytania_przychodzi_od_razu_i_trafia_do_dziennika(zespol):
    _, komputer, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    folder_ofert(marek)
    (oferta,) = marek.pula.szukaj("oferta hurtownia")
    w = ania.popros(MAREK, elementy=[oferta.id], po_co="oferta dla klienta")
    assert w.stan == "dane" and [f.name for f in w.pliki] == ["Oferta_Hurtownia_Demo.pdf"]
    assert w.pliki[0].read_bytes() == b"%PDF oferta hurtownia"
    (wpis,) = marek.pula.dziennik()
    assert wpis["kto"] == ANIA and wpis["nazwa"] == "Ania Kowalska" and wpis["jak"] == "bez_pytania"
    assert [e["nazwa"] for e in wpis["elementy"]] == ["Oferta_Hurtownia_Demo.pdf"]


def test_duzy_plik_idzie_w_kawalkach(zespol):
    _, komputer, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    f = folder_ofert(marek)
    duzy = bytes(range(256)) * 2000  # 512 KB, kilka wiadomości przez przekaźnik
    (f / "Zestawienie.pdf").write_bytes(duzy)
    (e,) = [x for x in marek.pula.elementy() if x.nazwa == "Zestawienie.pdf"]
    w = ania.popros(MAREK, elementy=[e.id], po_co="raport")
    assert w.stan == "dane" and w.pliki[0].read_bytes() == duzy


def test_rzecz_za_zgoda_czeka_na_klikniecie_wlasciciela_i_zlecenie_rusza_samo(zespol):
    c, komputer, wznowione, karty, _ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    folder_ofert(marek, tryb=ZA_ZGODA)
    (oferta,) = marek.pula.szukaj("oferta hurtownia")
    kontekst = {"kanal": "slack", "zespol": ZESPOL, "rozmowa": "D1", "watek": "1.1", "zlecajacy": ANIA}
    w = ania.popros(MAREK, elementy=[oferta.id], po_co="oferta dla Hurtowni Demo", kontekst=kontekst)
    assert w.stan == "czeka" and w.pliki == []
    ((sz_id, prosba),) = karty[MAREK]
    sz = szkice.szkic(sz_id)
    assert sz.narzedzie == "zespol_oddaj" and "Oferta_Hurtownia_Demo.pdf" in sz.podglad
    assert "Ania Kowalska" in sz.podglad and "oferta dla Hurtowni Demo" in sz.podglad
    # Kliknąć może tylko właściciel danych, nie osoba, która prosi.
    kamile.ustaw(marek)
    assert not szkice.zatwierdz(sz_id, f"slack:{ZESPOL}:{ANIA}").ok
    r = szkice.zatwierdz(sz_id, f"slack:{ZESPOL}:{MAREK}")
    assert r.ok, r.tekst
    assert czekaj(lambda: wznowione[ANIA])
    ((p, wynik),) = wznowione[ANIA]
    assert wynik.stan == "dane" and [f.name for f in wynik.pliki] == ["Oferta_Hurtownia_Demo.pdf"]
    assert p["kontekst"]["watek"] == "1.1" and wynik.katalog.is_dir()
    assert marek.pula.dziennik()[0]["jak"] == "po_zgodzie"
    # Drugi klik niczego nie wysyła drugi raz.
    przed = len(c.wyslane)
    assert not szkice.zatwierdz(sz_id, f"slack:{ZESPOL}:{MAREK}").ok and len(c.wyslane) == przed


def test_odrzucenie_daje_uczciwa_odmowe(zespol):
    _, komputer, wznowione, karty, _ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    folder_ofert(marek, tryb=ZA_ZGODA)
    (oferta,) = marek.pula.szukaj("oferta hurtownia")
    ania.popros(MAREK, elementy=[oferta.id], po_co="x", kontekst={"kanal": "slack", "watek": "1.1"})
    ((sz_id, _),) = karty[MAREK]
    kamile.ustaw(marek)
    assert szkice.odrzuc(sz_id, f"slack:{ZESPOL}:{MAREK}").ok
    assert czekaj(lambda: wznowione[ANIA])
    assert wznowione[ANIA][0][1].stan == "odmowa" and marek.pula.dziennik() == []


def test_zgoda_bez_polaczenia_nie_uchodzi_za_oddana_i_karta_wraca(zespol, monkeypatch):
    c, komputer, wznowione, karty, _ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    folder_ofert(marek, tryb=ZA_ZGODA)
    (oferta,) = marek.pula.szukaj("oferta hurtownia")
    ania.popros(MAREK, elementy=[oferta.id], po_co="x", kontekst={"kanal": "slack", "watek": "1.1"})
    ((pierwsza, prosba),) = karty[MAREK]
    kamile.ustaw(marek)
    with monkeypatch.context() as m:
        m.setattr(marek.lacze, "wyslij", lambda do, dane: False, raising=False)
        r = szkice.zatwierdz(pierwsza, f"slack:{ZESPOL}:{MAREK}")
        assert "nie ma połączenia" in r.tekst and "jeszcze raz" in r.tekst
    assert marek.prosba_przyjeta(prosba["id"])["stan"] == "karta" and marek.pula.dziennik() == []
    marek.dosli()
    marek.dosli()  # karta wraca raz
    assert len(karty[MAREK]) == 2 and not wznowione[ANIA]
    assert szkice.zatwierdz(karty[MAREK][1][0], f"slack:{ZESPOL}:{MAREK}").ok
    assert czekaj(lambda: wznowione[ANIA]) and wznowione[ANIA][0][1].stan == "dane"


def test_odmowa_bez_polaczenia_dochodzi_po_jego_powrocie(zespol, monkeypatch):
    _, komputer, wznowione, karty, _ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    folder_ofert(marek, tryb=ZA_ZGODA)
    (oferta,) = marek.pula.szukaj("oferta hurtownia")
    ania.popros(MAREK, elementy=[oferta.id], po_co="x", kontekst={"kanal": "slack", "watek": "1.1"})
    kamile.ustaw(marek)
    with monkeypatch.context() as m:
        m.setattr(marek.lacze, "wyslij", lambda do, dane: False, raising=False)
        assert szkice.odrzuc(karty[MAREK][0][0], f"slack:{ZESPOL}:{MAREK}").ok
    assert not wznowione[ANIA]
    marek.dosli()
    assert czekaj(lambda: wznowione[ANIA]) and wznowione[ANIA][0][1].stan == "odmowa"


def test_prosba_do_wylaczonego_komputera_czeka_i_konczy_sie_po_wybudzeniu(zespol):
    c, komputer, wznowione, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak", online=False)
    folder_ofert(marek)
    (oferta,) = marek.pula.szukaj("oferta hurtownia")
    w = ania.popros(MAREK, elementy=[oferta.id], po_co="x", kontekst={"kanal": "slack", "watek": "1.1"}, czas=0.3)
    assert w.stan == "cisza"
    c.wlacz(MAREK)
    assert czekaj(lambda: wznowione[ANIA]) and wznowione[ANIA][0][1].stan == "dane"


def test_prosba_slowami_idzie_do_wlasciciela_a_on_oddaje_plik_ze_swojego_zlecenia(zespol):
    _, komputer, wznowione, _, prosby = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    w = ania.popros(MAREK, czego="umowa najmu biura", po_co="aneks", kontekst={"kanal": "slack", "watek": "1.1"})
    assert w.stan == "czeka"
    ((prosba,),) = [prosby[MAREK]]
    assert prosba["czego"] == "umowa najmu biura" and prosba["nazwa"] == "Ania Kowalska"
    # Marek odpisuje swojemu Kamilowi „wyślij jej umowę”: Kamil Marka ma plik w swoim zleceniu i oddaje go.
    kamile.ustaw(marek)
    p = narzedzia.Praca(
        Gdzie(WLASCICIEL, f"slack:{ZESPOL}"), kto=f"slack:{ZESPOL}:{MAREK}", slowa=("wyślij jej umowę",)
    )
    (p.katalog_wynikow() / "Umowa najmu.pdf").write_bytes(b"%PDF umowa")
    tekst, blad = narzedzia.wywolaj(
        p,
        "narzedzia_wywolaj",
        {
            "nazwa": "zespol_oddaj",
            "argumenty": {"prosba": prosba["id"], "pliki": ["umowa najmu.pdf"], "zgoda_czlowieka": "wyślij jej umowę"},
        },
    )
    assert not blad, tekst
    assert czekaj(lambda: wznowione[ANIA])
    wynik = wznowione[ANIA][0][1]
    assert wynik.stan == "dane" and wynik.pliki[0].read_bytes() == b"%PDF umowa"


def test_odpowiedz_od_kogos_innego_niz_adresat_jest_pomijana(zespol):
    _, komputer, wznowione, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    komputer(MAREK, "Marek Nowak", online=False)
    ania.popros(MAREK, czego="umowa", po_co="x", kontekst={"kanal": "slack", "watek": "1.1"}, czas=0.1)
    (id_,) = ania._stan()["wyslane"]
    ania.odbierz(OLA, {"rodzaj": "dane", "id": id_, "plikow": 0, "fakty": ["podrobione"]})
    time.sleep(0.2)
    assert wznowione[ANIA] == []


def test_rzeczy_spoza_puli_nie_mozna_wskazac_numerem(zespol):
    _, komputer, _, karty, prosby = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    marek = komputer(MAREK, "Marek Nowak")
    folder_ofert(marek, tryb=NIGDY)
    w = ania.popros(MAREK, elementy=["0123456789abcdef"], po_co="x", czas=1)
    assert w.stan == "czeka" and karty[MAREK] == [] and marek.pula.dziennik() == []


# --- narzędzia Kamila -------------------------------------------------------------------------------------------------
def praca_ani(slowa=("znajdź ofertę dla Hurtowni Demo",)) -> narzedzia.Praca:
    return narzedzia.Praca(
        Gdzie(WLASCICIEL, f"slack:{ZESPOL}"),
        kto=f"slack:{ZESPOL}:{ANIA}",
        miejsce=Miejsce("slack", ZESPOL, "D1", "1.1"),
        slowa=slowa,
    )


def test_narzedzia_szukaj_i_popros_daja_plik_w_zleceniu(zespol):
    _, komputer, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    folder_ofert(komputer(MAREK, "Marek Nowak"))
    kamile.ustaw(ania)
    p = praca_ani()
    tekst, blad = narzedzia.wywolaj(p, "zespol_szukaj", {"czego": "oferta Hurtownia Demo"})
    assert not blad and "Marek Nowak" in tekst
    id_ = tekst.split("[", 1)[1].split("]", 1)[0]
    tekst, blad = narzedzia.wywolaj(p, "zespol_popros", {"osoba": "Marek", "elementy": [id_], "po_co": "oferta"})
    assert not blad and "Oferta_Hurtownia_Demo.pdf" in tekst, tekst
    assert (p.wejscie / "Oferta_Hurtownia_Demo.pdf").is_file()  # plik_czytaj i dołączanie go widzą


def test_szukanie_mowi_gdy_pasuje_czesc_slow_albo_wiecej_niz_widac(zespol):
    _, komputer, *_ = zespol
    ania, marek = komputer(ANIA, "Ania Kowalska"), komputer(MAREK, "Marek Nowak")
    f = folder_ofert(marek)
    kamile.ustaw(ania)

    def szukaj(czego, n="zespol_szukaj"):
        if n == "zespol_szukaj":
            return narzedzia.wywolaj(praca_ani(), n, {"czego": czego})
        return narzedzia.wywolaj(praca_ani(), "narzedzia_wywolaj", {"nazwa": n, "argumenty": {"czego": czego}})

    t, blad = szukaj("oferta hurtownia")
    assert not blad and "najbliższe" not in t and "pierwszych" not in t
    assert "nie pasuje do wszystkich słów" in szukaj("oferta Piekarnia")[0]
    for i in range(25):
        (f / f"Umowa {i}.pdf").write_bytes(b"%PDF")
    t, _ = szukaj("umowa")
    assert t.count("Umowa") == 10 and "pokazuję pierwszych 10" in t
    t, blad = szukaj("umowa " * 60)
    assert blad and "300" in t
    kamile.ustaw(marek)
    t, _ = szukaj("umowa", "pula_szukaj")
    assert t.count("Umowa") == 20 and "pasuje więcej" in t
    assert "Najbliższe" in szukaj("oferta Piekarnia", "pula_szukaj")[0]


def test_prosba_slowami_tylko_do_osoby_wskazanej_przez_czlowieka(zespol):
    _, komputer, *_ = zespol
    kamile.ustaw(komputer(ANIA, "Ania Kowalska"))
    komputer(MAREK, "Marek Nowak")
    a = {"osoba": "Marek Nowak", "czego": "umowa najmu", "po_co": "aneks"}
    tekst, blad = narzedzia.wywolaj(praca_ani(("potrzebuję umowy najmu",)), "zespol_popros", a)
    assert blad and "kto może to mieć" in tekst
    p = praca_ani(("ma ją chyba Marek", "potrzebuję umowy najmu"))
    tekst, blad = narzedzia.wywolaj(p, "zespol_popros", a)
    assert not blad and "czekasz na jej zgodę" in tekst, tekst


def test_bez_centrali_i_bez_kolegow_to_nie_awaria_tylko_co_dalej(zespol, monkeypatch):
    _, komputer, *_ = zespol
    ania = komputer(ANIA, "Ania Kowalska")
    kamile.ustaw(ania)
    tekst, blad = narzedzia.wywolaj(praca_ani(), "zespol_szukaj", {"czego": "raport"})
    assert not blad and "nie ma jeszcze innych Kamili" in tekst and "rozmowa_szukaj" in tekst
    monkeypatch.setattr(ania.lacze, "katalog", lambda czas=5.0: None)  # centrala nie odpowiada
    tekst, blad = narzedzia.wywolaj(praca_ani(), "zespol_szukaj", {"czego": "raport"})
    assert not blad, tekst
    assert "nie mam połączenia" in tekst and "To nie usterka" in tekst and "rozmowa_szukaj" in tekst
    assert "awari" not in tekst


def test_bez_slacka_przyciskiem_narzedzi_zespolu_nie_ma():
    nazwy = narzedzia.bezposrednie()
    assert "zespol_szukaj" not in nazwy and "zespol_popros" not in nazwy


# --- API aplikacji: ekran „Udostępnione zespołowi” --------------------------------------------------------------------
@pytest.fixture
def api(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openkamil.ai.api import router
    from openkamil.config import ustawienia

    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    ustawienia.cache_clear()
    migruj()
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"})
    ustawienia.cache_clear()


def test_api_puli_ustawienia_podglad_wykluczenie_i_dziennik(api, tmp_path):
    s = api.get("/ai/wspolne").json()
    assert [(z["rodzaj"], z["tryb"]) for z in s["zrodla"]] == [("pliki_kamila", "za_zgoda"), ("pamiec", "za_zgoda")]
    assert s["typy"]["excel"] == "Excel i CSV" and s["dostepne"] is False
    oferty = tmp_path / "Oferty"
    oferty.mkdir()
    (oferty / "Oferta.pdf").write_bytes(b"%PDF")
    (oferty / "Cennik.xlsx").write_bytes(b"PK")
    nowe = {
        "opis": "Oferty dla klientów",
        "zrodla": [*s["zrodla"], {"rodzaj": "folder", "sciezka": str(oferty), "tryb": "bez_pytania", "typy": ["pdf"]}],
    }
    s = api.put("/ai/wspolne", json=nowe).json()
    folder = s["zrodla"][-1]
    assert folder["nazwa"] == "Folder Oferty" and folder["ile"] == 1 and s["opis"] == "Oferty dla klientów"
    (rzecz,) = api.get("/ai/wspolne/podglad").json()
    assert rzecz["nazwa"] == "Oferta.pdf" and rzecz["tryb"] == "bez_pytania" and "sciezka" not in rzecz
    api.post("/ai/wspolne/wyklucz", json={"id": rzecz["id"]})
    assert api.get("/ai/wspolne/podglad").json()[0]["wykluczona"] is True
    assert api.get("/ai/wspolne").json()["zrodla"][-1]["ile"] == 0
    zly = {"zrodla": [{"rodzaj": "folder", "sciezka": "/nie/ma"}]}
    assert api.put("/ai/wspolne", json=zly).status_code == 400
    assert api.get("/ai/wspolne/dziennik").json() == []


def test_api_puli_tylko_z_okna_aplikacji(api):
    r = api.put("/ai/wspolne", json={"opis": "x"}, headers={"Origin": "https://obca.example.com"})
    assert r.status_code == 403


def test_kontekst_mowi_o_kamilach_zespolu_tylko_gdy_dzialaja(zespol):
    from openkamil import zachowanie

    _, komputer, *_ = zespol
    assert zachowanie.ZESPOL_TAK not in zachowanie.kontekst(narzedzia=True)
    kamile.ustaw(komputer(ANIA, "Ania Kowalska"))
    k = zachowanie.kontekst(narzedzia=True)
    assert zachowanie.ZESPOL_TAK in k and "kto może to mieć" not in k
    assert zachowanie.ZESPOL_TAK not in zachowanie.kontekst(narzedzia=False)
    # Co zrobić z wynikiem szukania, mówi samo narzędzie.
    szukaj = next(n for n in kamile.narzedzia() if n.nazwa == "zespol_szukaj")
    assert "kto może to mieć" in szukaj.wskazowka and "imiona i nazwiska" in szukaj.wskazowka


def test_zamiana_udostepnionego_folderu_na_dowiazanie(zespol):
    _, komputer, *_ = zespol
    k = komputer(MAREK, "Marek Nowak")
    folder = folder_ofert(k)
    inny = folder.rename(folder.with_name("Prywatne"))
    folder.symlink_to(inny, target_is_directory=True)
    assert k.pula.elementy() == []


# --- prośby sprzed połączenia własnego AI ----------------------------------------------------------------------------
def test_prosby_sprzed_polaczenia_ai_przechodza_takze_od_kamila_ktory_byl_wylaczony(zespol):
    c, komputer, *_ = zespol
    ania, marek, ola = komputer(ANIA, "Ania"), komputer(MAREK, "Marek", online=False), komputer(OLA, "Ola")
    prosba = {"rozmowa": "C1", "watek": "5.0", "ts": "5.1"}
    u_marka = {ANIA: [prosba]}
    marek.oddaj_prosby = lambda osoba: u_marka.pop(osoba, [])
    podjete: list = []
    ania.podejmij = lambda p, do: podjete.append(p)
    assert ania.popros_o_czekajace()
    time.sleep(0.2)
    assert podjete == []  # komputer Marka śpi, Ola niczego nie ma
    c.wlacz(MAREK)
    assert czekaj(lambda: podjete == [{"rozmowa": "C1", "watek": "5.0", "ts": ["5.1"]}])
    marek.dosli()
    ania.dosli()
    time.sleep(0.2)
    assert len(podjete) == 1 and ola._stan()["przekazane"] == {}


def test_odpowiedz_o_prosbach_ktora_nie_wyszla_idzie_po_powrocie_polaczenia(zespol):
    c, komputer, *_ = zespol
    ania, marek = komputer(ANIA, "Ania"), komputer(MAREK, "Marek")
    marek.oddaj_prosby = lambda osoba: [{"rozmowa": "D1", "watek": "5.0", "ts": "5.0"}]
    podjete: list = []
    ania.podejmij = lambda p, do: podjete.append(p["ts"])
    wyslij, marek.lacze.wyslij = marek.lacze.wyslij, lambda do, dane: False
    ania.popros_o_czekajace()
    assert czekaj(lambda: marek._stan()["przekazane"])
    assert podjete == []
    marek.lacze.wyslij = wyslij
    marek.dosli()
    marek.dosli()
    assert czekaj(lambda: podjete == [["5.0"]])
