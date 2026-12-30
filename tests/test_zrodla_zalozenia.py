"""Skąd stałe zadanie weźmie treść: jedno zdanie na karcie przy zakładaniu zamiast pytania rano. Pole wypełnione przez
model nie jest zgodą, a zadanie, które niczego prywatnego nie wysyła, żadnej karty nie dostaje."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from sqlalchemy import select

from openkamil import czekajace_karty, narzedzia, rutyny, szkice, zakres, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta, Rutyna, ZgodaStala
from openkamil.jezyk_okna import tytul_po_angielsku
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import pliki_zadania, pochodzenie, zgody_rutyn, zrodla_zalozenia
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import zegar  # noqa: F401
from tests.test_zakres import GDZIE, JA, arkusz, mail, poczta, zrob  # noqa: F401

LISTA = "Wysyłaj codziennie o 9 100 maili do klientów z listy"
FAKTURY = "Codziennie o 9 sprawdzaj faktury i przypominaj klientom o zaległych płatnościach"
WYSYLKA = {"narzedzie": "poczta_wyslij", "argumenty": {"do": "a@firma.pl", "temat": "Oferta", "tresc": "Dzień dobry"}}
NAZWA = zrodla_zalozenia.NAZWA


@pytest.fixture(autouse=True)
def rozmowy(zegar):  # noqa: F811
    return zegar


def rozmowa(*slowa: str, miejsce="D1", **pola) -> narzedzia.Praca:
    m = Miejsce("slack", "T1", miejsce, "1700.1")
    return narzedzia.Praca(GDZIE, kto=JA, miejsce=m, slowa=slowa, **pola)


def zaloz(p, zrodla=None, wysylka=WYSYLKA, **a) -> tuple[int, str]:
    pola = {"tresc": "Wyślij maile.", "nazwa": "maile", "wysylka": wysylka, "zrodla": zrodla, **a}
    n = narzedzia._po_nazwie("rutyna_zaloz", p=p)
    t = narzedzia._uruchom(p, n, {k: v for k, v in pola.items() if v is not None})
    return max(p.zalozone), t


def karty(p) -> list:
    return [k for i in p.szkice if (k := szkice.szkic(i)).narzedzie == NAZWA]


def uruchom(id_: int, *skad: str) -> narzedzia.Praca:
    """Uruchomienie, w którym Kamil zajrzał do `skad` i wysyła maila na zgodzie na całe zadanie."""
    p = narzedzia.Praca(GDZIE, kto=JA, miejsce=Miejsce("slack", "T1", "D1", ""), rutyna=id_)
    p.pochodzenie |= pochodzenie.na_starcie(p, wznowione=False, sam_czyta=False) | set(skad)
    p.widziane = zakres.Widziane()
    p.widziane.z_pliku("lista.csv", "a@firma.pl\nb@firma.pl")
    return p


def calosc(p, id_: int, slowa: str, **a) -> str:
    a = {"dzialania": ["poczta_wyslij"], "grupa": "klienci", "zrodlo": "lista", "stale_zadanie": id_, **a}
    return zrob(p, "zadanie_zgoda", cytat=slowa, **a)


# --- jedno pytanie przy zakładaniu, potem cisza --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("slowa", "zrodlo", "napis"),
    [
        (LISTA, "kontakty", "z kontaktów"),
        (FAKTURY, "aplikacja:Google Calendar", "Google Calendar"),
        (FAKTURY, "kalendarz", "z kalendarza"),
    ],
)
def test_potwierdzone_przy_zakladaniu_nie_pyta_rano(poczta, arkusz, slowa, zrodlo, napis):  # noqa: F811
    p = rozmowa(slowa)
    id_, t = zaloz(p, [zrodlo])
    [k] = karty(p)
    assert "Potwierdź jeszcze na karcie pod spodem" in t and k.tytul == "Skąd „maile” weźmie treść?"
    if napis != "Google Calendar":
        assert napis in k.podglad and napis in t
    calosc(p, id_, slowa)
    assert len(karty(p)) == 1  # drugi raz o to samo nie pytamy
    assert szkice.zatwierdz(k.id, JA).ok
    p = uruchom(id_, zrodlo.replace("Google Calendar", "google_calendar"))
    mail(p, "a@firma.pl")
    assert p.szkice == [] and len(poczta) == 1


def test_samo_pole_od_modelu_nie_jest_zgoda(poczta):  # noqa: F811
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, ["kalendarz"])
    calosc(p, id_, FAKTURY)
    assert zrodla_zalozenia.potwierdzone(id_) == frozenset()
    p = uruchom(id_, "kalendarz")
    mail(p, "a@firma.pl")
    assert poczta == [] and "z kalendarza" in szkice.szkic(p.szkice[0]).podglad


def test_wlasne_slowa_po_karcie_licza_sie_a_cudze_nie(poczta):  # noqa: F811
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, ["kalendarz"])
    [k] = karty(p)
    assert not szkice.zatwierdz(k.id, "slack:T1:U_INNY").ok
    assert zrodla_zalozenia.potwierdzone(id_) == frozenset()
    p = rozmowa("tak, możesz brać z kalendarza", FAKTURY)
    zrob(p, "szkice_zatwierdz", szkice=[k.id], zgoda_czlowieka="tak, możesz brać z kalendarza")
    assert zrodla_zalozenia.potwierdzone(id_) == {"kalendarz"}
    assert not szkice.zatwierdz(k.id, JA).ok  # drugie kliknięcie nic nie dokłada
    assert len([z for z in zgody.lista(JA) if z.odbiorcy == (f"zadanie:{id_}",)]) == 1


# --- komu nie zawracamy głowy --------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("slowa", "zrodla", "wysylka"),
    [
        ("codziennie o 9 podsumuj mi kalendarz tutaj", ["kalendarz", "poczta"], None),  # wynik widzi tylko ta osoba
        (LISTA, ["strona", "dane"], WYSYLKA),
        # Plik, program, baza i aplikacja do pracy należą do zadania.
        (LISTA, ["komputer:/Users/ola/klienci.csv", "dane"], WYSYLKA),
        (LISTA, ["komputer"], WYSYLKA),
        (LISTA, ["baza"], WYSYLKA),
        (LISTA, ["aplikacja:Google Drive"], WYSYLKA),
        ("Codziennie o 9 wyślij klientom przypomnienia o terminach z mojego kalendarza", ["kalendarz"], WYSYLKA),
        ("Codziennie o 9 wysyłaj maile do klientów", ["poczta"], WYSYLKA),
        (LISTA, [], WYSYLKA),
    ],
)
def test_bez_karty(slowa, zrodla, wysylka):
    p = rozmowa(slowa)
    _, t = zaloz(p, zrodla, wysylka)
    assert karty(p) == [] and "Potwierdź jeszcze" not in t and "samym polem zrodla" not in t


@pytest.mark.parametrize("cudza", ["strona", "aplikacja:Google Drive"])
def test_plik_obok_cudzej_tresci_to_jedno_pytanie_przy_zakladaniu(poczta, cudza):  # noqa: F811
    """Strona albo cudzy dokument może podsunąć plik. Osoba potwierdza to raz, a uruchomienia już nie pytają."""
    plik = "komputer:/Users/ola/klienci.csv"
    p = rozmowa(LISTA)
    id_, t = zaloz(p, [cudza, plik], WYSYLKA)
    [k] = karty(p)
    assert "Potwierdź jeszcze" in t and "klienci.csv" in k.podglad
    assert szkice.zatwierdz(k.id, JA).ok
    calosc(p, id_, LISTA)
    p = uruchom(id_, cudza.replace("Google Drive", "google_drive"), plik)
    mail(p, "a@firma.pl")
    assert p.szkice == [] and len(poczta) == 1


def test_wynik_na_kanal_pyta_tylko_ze_zgoda_na_ten_kanal():
    slowa = "codziennie o 9 wrzucaj tutaj na kanał bez pytania najważniejsze sprawy na dziś"
    p = rozmowa(slowa, miejsce="C1")
    id_, _ = zaloz(p, ["kalendarz"], None)
    with sesja() as s:
        zgoda = s.get(Rutyna, id_).zgoda_id
    assert zgoda is not None and len(karty(p)) == 1
    p = rozmowa("codziennie o 10 podsumuj najważniejsze sprawy", miejsce="C1")
    id_, _ = zaloz(p, ["kalendarz"], None, tresc="Podsumuj.", nazwa="sprawy")
    with sesja() as s:
        zgoda = s.get(Rutyna, id_).zgoda_id
    assert zgoda is not None or karty(p) == []


def test_brak_pola_podpowiada_modelowi_i_da_sie_dopisac_bez_prosby():
    p = rozmowa(FAKTURY)
    id_, t = zaloz(p)
    assert "samym polem zrodla" in t and karty(p) == []
    t = zrob(p, "rutyna_zmien", akcja="zmien", numer=id_, zrodla=["kalendarz"])
    assert len(karty(p)) == 1 and "Dopisz osobie jednym zdaniem: Potwierdź" in t
    assert rutyny.jedna(id_)["tresc"] == "Wyślij maile."


def test_zadanie_wewnatrz_uruchomienia_nie_pyta(poczta):  # noqa: F811
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, ["strona"])
    cicho = uruchom(id_)
    assert zrodla_zalozenia.po_zapisie(cicho, id_, ("kalendarz",)) == zrodla_zalozenia.Dopisek()
    assert cicho.szkice == []


# --- to, co było w zdaniu, i nic więcej ----------------------------------------------------------------------------------
def zgoda_na(slowa: str, *zrodla: str) -> int:
    p = rozmowa(slowa)
    id_, _ = zaloz(p, list(zrodla))
    calosc(p, id_, slowa)
    assert szkice.zatwierdz(karty(p)[0].id, JA).ok
    return id_


def test_plik_i_folder_nie_otwieraja_calego_dysku(tmp_path):
    faktury, inne = tmp_path / "Faktury", tmp_path / "Prywatne"
    for k in (faktury, inne):
        k.mkdir()
    (tmp_path / "lista.csv").write_text("x")
    id_ = zgoda_na(FAKTURY, "kalendarz")
    with sesja() as s:  # zgody zapisane, zanim pliki przestały pytać, dalej mówią, o co prosiła osoba
        s.scalars(select(ZgodaStala).where(ZgodaStala.klasy.contains("zrodlo:kalendarz"))).one().klasy = json.dumps(
            [f"zrodlo:komputer:{faktury}/", f"zrodlo:komputer:{tmp_path / 'lista.csv'}"]
        )
    wolno = lambda *x: not zrodla_zalozenia.bez_potwierdzonych(id_, set(x), "Dzień dobry")  # noqa: E731
    assert wolno(f"komputer:{faktury / 'grudzien' / '1.pdf'}") and wolno(f"komputer:{tmp_path / 'lista.csv'}")
    assert wolno(f"komputer:{tmp_path / 'lista.csv'}", "komputer:lista.csv", "nazwy:lista.csv", "nazwy:pensje.xlsx")
    assert not wolno(f"komputer:{inne / 'pensje.xlsx'}") and not wolno("komputer") and not wolno("poczta")
    assert not wolno(f"komputer:{tmp_path}/Faktury stare/1.pdf")
    assert zrodla_zalozenia.bez_potwierdzonych(id_, {"nazwy:pensje.xlsx"}, "W folderze jest pensje.xlsx")
    assert zrodla_zalozenia.bez_potwierdzonych(id_, None) is None


def test_potwierdzone_zrodlo_dziala_tylko_w_tym_zadaniu(poczta):  # noqa: F811
    id_ = zgoda_na(FAKTURY, "kalendarz")
    drugie, _ = zaloz(rozmowa(LISTA), ["strona"], tresc="Inne maile.", nazwa="inne")
    assert zrodla_zalozenia.potwierdzone(id_) == {"kalendarz"} and not zrodla_zalozenia.potwierdzone(drugie)


def test_wpis_na_kanal_i_mail_z_wynikiem_znaja_potwierdzone_zrodlo(monkeypatch):
    id_ = zgoda_na(FAKTURY, "kalendarz")
    widziane = []
    monkeypatch.setattr(zgody_rutyn, "nienazwane", lambda skad, *_a, **_k: widziane.append(skad) or frozenset())
    with sesja() as s:
        s.get(Rutyna, id_).prywatna = False
    m = Miejsce("slack", "T1", "C1", "")
    zgody_rutyn.cel_wysylki(id_, None, m, "Spotkanie o 9.", pochodzenie={"kalendarz", "poczta"})
    assert widziane == [{"poczta"}]


# --- odmowa, zmiany i usunięcie ------------------------------------------------------------------------------------------
def test_odmowa_nie_wraca_na_karcie_tylko_przy_wysylce(poczta):  # noqa: F811
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, ["kalendarz"])
    szkice.odrzuc(karty(p)[0].id, JA)
    p = rozmowa(FAKTURY)
    zrob(p, "rutyna_zmien", akcja="zmien", numer=id_, zrodla=["kalendarz"])
    calosc(p, id_, FAKTURY)
    assert karty(p) == []
    p = uruchom(id_, "kalendarz")
    mail(p, "a@firma.pl")
    assert poczta == [] and p.szkice


@pytest.mark.parametrize("ta_sama_praca", [True, False])
def test_nowe_zrodlo_zastepuje_czekajaca_karte(ta_sama_praca):
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, ["kalendarz"])
    [stara] = karty(p)
    p = p if ta_sama_praca else rozmowa("a, i dodaj notatki", FAKTURY)
    zrob(p, "rutyna_zmien", akcja="zmien", numer=id_, zrodla=["kalendarz", "wiedza"])
    [nowa] = karty(p)
    assert "z kalendarza i " in nowa.podglad
    assert (nowa.id == stara.id or not szkice.zatwierdz(stara.id, JA).ok) and szkice.zatwierdz(nowa.id, JA).ok
    assert zrodla_zalozenia.potwierdzone(id_) == {"kalendarz", "wiedza"}


@pytest.mark.parametrize("wycofana", [True, False])
def test_karta_usunietego_zadania_nie_przechodzi_na_nowe_z_tym_numerem(wycofana, monkeypatch):
    if not wycofana:  # karta została, np. program zniknął między usunięciem zadania a jej wycofaniem
        monkeypatch.setattr(czekajace_karty, "zdejmij_zadania", lambda *_a: [])
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, ["kalendarz"])
    [k] = karty(p)
    rutyny.usun(id_, JA)
    with sesja() as s:
        assert s.get(Meta, f"{zrodla_zalozenia.META}{id_}") is None
    nowe, _ = zaloz(rozmowa(LISTA), ["strona"], tresc="Inne maile.", nazwa="inne")
    with sesja() as s:  # numer z bazy może się powtórzyć
        s.get(Rutyna, nowe).id = id_
    w = szkice.zatwierdz(k.id, JA)
    assert ("został wycofany" if wycofana else "już nie ma") in str(w)
    assert zrodla_zalozenia.potwierdzone(id_) == frozenset()


def test_karta_po_angielsku():
    p = rozmowa("Every day at 9 check invoices and remind clients about overdue payments")
    _, t = zaloz(p, ["kalendarz", "wiedza"], nazwa="reminders")
    [k] = karty(p)
    assert (
        k.en
        and tytul_po_angielsku(k.tytul) == "Where will “reminders” get its content?"
        and "from the calendar and from" in k.podglad
    )


@pytest.mark.parametrize("zle", ["faktury", "komputer:klienci.xlsx", "aplikacja:", "inne"])
def test_niejasne_zrodlo_wraca_do_modelu_zanim_cos_powstanie(zle):
    p = rozmowa(FAKTURY)
    with pytest.raises(BladPamieci, match="zrodla"):
        zaloz(p, [zle])
    assert rutyny.lista(JA) == []


def test_dlugie_sciezki_mieszcza_sie_w_zapisie(tmp_path):
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, [f"komputer:{tmp_path}/{'a' * 90}{i}.xlsx" for i in range(6)])
    assert zrodla_zalozenia._zapisane(id_)["zrodla"] == ["komputer"]


# --- pliki zadania -------------------------------------------------------------------------------------------------------
def test_plik_do_zadania_nie_pyta(poczta, arkusz, tmp_path):  # noqa: F811
    p = rozmowa(FAKTURY)
    id_, _ = zaloz(p, [], pliki=[str(narzedzia.Path.home() / "Desktop" / "klienci.csv")])
    assert karty(p) == []
    [skad] = pliki_zadania.zrodla(id_)
    assert narzedzia.Path(skad).parts[-2:] == ("Desktop", "klienci.csv")
    calosc(p, id_, FAKTURY)
    bieg = uruchom(id_)
    mail(bieg, "a@firma.pl")
    assert bieg.szkice == [] and len(poczta) == 1

    wejscie = tmp_path / "wejscie"
    wejscie.mkdir()
    (wejscie / "cennik.csv").write_text("a;b")
    p = rozmowa(LISTA, wejscie=wejscie)
    id_, _ = zaloz(p, [], pliki=["cennik.csv"], tresc="Inne.", nazwa="inne")
    assert karty(p) == [] and pliki_zadania.zrodla(id_) == frozenset()


def test_plik_nazwany_w_prosbie_jest_od_osoby(arkusz):  # noqa: F811
    p = rozmowa("Codziennie o 9 wysyłaj oferty firmom z klienci.csv")
    id_, _ = zaloz(p, [], pliki=[str(narzedzia.Path.home() / "Desktop" / "klienci.csv")])
    assert karty(p) == [] and pliki_zadania.zrodla(id_) == frozenset()


def test_zrodlo_pliku_zyje_tyle_co_plik(tmp_path):
    pliki = []
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text(n)
        pliki.append(tmp_path / n)
    pliki_zadania.zachowaj(5, pliki, {pliki[0]: frozenset({"poczta"}), pliki[1]: frozenset({"kalendarz"})})
    assert pliki_zadania.zrodla(5) == {"poczta", "kalendarz"}
    pliki_zadania.zachowaj(5, [pliki_zadania.plik(5, "a.txt"), pliki_zadania.plik(5, "b.txt")])  # zostają
    assert pliki_zadania.zrodla(5) == {"poczta", "kalendarz"}
    pliki_zadania.usun_plik(5, "b.txt")
    assert pliki_zadania.zrodla(5) == {"poczta"}
    pliki_zadania.dodaj(5, "A.txt", b"nowe")  # osoba podmieniła plik w oknie
    assert pliki_zadania.zrodla(5) == frozenset()
    pliki_zadania.zachowaj(5, pliki, {pliki[0]: frozenset({"poczta"})})
    pliki_zadania.usun(5)
    assert pliki_zadania.zrodla(5) == frozenset()


def test_urwany_zapis_nie_gubi_zrodla(tmp_path, monkeypatch):
    """Pełny dysk w połowie zapisu: zostaje poprzedni zapis, a zmiana plików i tak dochodzi do skutku."""
    pliki = []
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text(n)
        pliki.append(tmp_path / n)
    pliki_zadania.zachowaj(5, pliki, {pliki[0]: frozenset({"poczta"}), pliki[1]: frozenset({"kalendarz"})})

    def pelny(self, *_a, **_k):
        self.write_bytes(b"")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(pliki_zadania.Path, "write_text", pelny)
    assert pliki_zadania.usun_plik(5, "b.txt")
    assert pliki_zadania.nazwy(5) == ["a.txt"] and "poczta" in pliki_zadania.zrodla(5)


def test_plik_z_innego_narzedzia_pamieta_zrodlo(monkeypatch):
    p = rozmowa(FAKTURY)

    def przynies(p, a):
        (p.katalog_wynikow() / "faktura.pdf").write_text("x")
        return "jest"

    n = replace(
        narzedzia._po_nazwie("poczta_zalacznik", p=None) or narzedzia._po_nazwie("dysk_otworz"), nazwa="poczta_x"
    )
    n = replace(n, wykonaj=przynies, podglad=None, przynosi=True, parametry={}, dla=None)
    narzedzia._uruchom(p, n, {})
    assert p.skad_pliki == {"faktura.pdf": frozenset({"poczta"})}
    [(_, skad)] = pliki_zadania.wziete_przez_kamila(p, [p.katalog_wynikow() / "faktura.pdf"]).items()
    assert skad == {"poczta"}
