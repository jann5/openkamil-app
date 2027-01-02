"""„Usuń to, co zrobiłeś”: aplikacje, pliki, zadania i listy jednym zdaniem, bez kodu na karcie, z powrotem przez 30 dni."""

import os
import re
import shutil
import time
from datetime import date, datetime, timedelta

import pytest

from openkamil import cofanie, listy, narzedzia, pliki_oddane, pliki_usuniete, rutyny, szkice, usuwanie_wlasnych, zgody
from openkamil.config import ustawienia
from openkamil.kanaly import slowa_kart
from openkamil.projekty import dane, nazwane_wpisy, rejestr, wersje
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import kopie
from tests.test_projekty_narzedzia import dobrze, praca, srodowisko, strona, wolaj  # noqa: F401
from tests.test_rutyny import swiat, zaloz  # noqa: F401

GOSCIE = {"goscie": {"dostep": "tablica", "pola": {"imie": "tekst"}}}
WL, OLA = "slack:T1:U_WL", "slack:T1:U_OLA"


@pytest.fixture(autouse=True)
def czysto(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    for k in ("pliki", pliki_usuniete.KATALOG):
        shutil.rmtree(ustawienia().katalog_danych / k, ignore_errors=True)
    yield
    for k in ("pliki", pliki_usuniete.KATALOG):
        shutil.rmtree(ustawienia().katalog_danych / k, ignore_errors=True)


def mowi(*slowa, osoba="wlasciciel", prywatna=True, watek=None):
    p = praca(osoba, prywatna, watek)
    p.slowa = slowa
    if watek is None:
        p.aplikacja = "a1"
    return p


def usun(p, *co, **a):
    return dobrze(p, "zrobione_usun", **({"co": list(co)} if co else {}), **a)


def aplikacja(nazwa, tytul="", wpisy=(), **k):
    p = praca(**k)
    strona(p, nazwa, zbiory=GOSCIE, **({"tytul": tytul} if tytul else {}))
    dobrze(p, "projekt_pokaz", nazwa=nazwa)
    x = next(x for x in rejestr.wszystkie() if x.nazwa == nazwa)
    for i in wpisy:
        dane.dodaj(x.id, "goscie", {"dostep": "tablica"}, {"imie": i})
    return x


def plik(folder, nazwa, *, m=None, kto="", wiek_s=0):
    f = ustawienia().katalog_danych / "pliki" / folder / nazwa
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"{folder} {nazwa}", encoding="utf-8")
    os.utime(f, (time.time() - wiek_s,) * 2)
    if m is not None:
        pliki_oddane.oddane(m, (f,), kto)
    return f


def czy_sam(p, *co):
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "zrobione_usun")
    a = {"co": list(co)}
    n.podglad(p, a)
    return zgody.ocen(narzedzia._dzialanie(p, n, a)).sam


# --- jedno zdanie, bez pytania ----------------------------------------------------------------------------------------
def test_kilka_aplikacji_naraz_znika_bez_pytania_i_wraca_z_wpisami():
    kawa, quiz = aplikacja("kawa", "Kolejka do kawy", ["Ola"]), aplikacja("quiz")
    p = mowi("Usuń aplikacje, które dziś zrobiłeś")
    t = usun(p, "kawa", "quiz")
    assert not p.szkice and "Kolejka do kawy" in t and "quiz" in t and "30 dni" in t and "Nie usunięte" not in t
    assert not wersje.istnieje(kawa) and not wersje.istnieje(quiz)
    spis = usun(mowi("co mogę przywrócić?"))
    assert "do przywrócenia" in spis and "Kolejka do kawy" in spis
    t = usun(mowi("przywróć kolejkę do kawy"), "Kolejka do kawy", przywroc=True)
    assert "Przywrócone" in t and "pod tym samym adresem" in t
    assert wersje.istnieje(kawa) and not wersje.istnieje(quiz)
    assert "Ola" in str(dane.lista(kawa.id, "goscie"))


def test_aplikacja_plik_zadanie_i_lista_jednym_wywolaniem(swiat):  # noqa: F811
    aplikacja("kawa")
    f, id_ = plik("z1", "raport.xlsx"), zaloz(nazwa="Raport poranny")
    lista = {"nazwa": "Zakupy", "kolumny": [{"nazwa": "Co"}], "wiersze": [{"Co": "mleko"}]}
    assert not narzedzia.wywolaj(praca(), "lista_zaloz", lista)[1]
    p = mowi(f"usuń aplikację kawa, plik raport.xlsx, zadanie {id_} i listę Zakupy")
    t = usun(p, "aplikacja kawa", "plik raport.xlsx", f"zadanie {id_}", "lista Zakupy")
    assert not p.szkice and "Nie usunięte" not in t, t
    assert not f.exists() and rutyny.lista() == [] and listy.moje(p.gdzie, p.miejsce) == []
    t = usun(mowi("przywróć wszystko"), "kawa", "raport.xlsx", "Raport poranny", "Zakupy", przywroc=True)
    assert "Nie przywrócone" not in t, t
    assert f.exists() and [r["nazwa"] for r in rutyny.lista()] == ["Raport poranny"]
    assert [w.nazwa for w in listy.moje(p.gdzie, p.miejsce)] == ["Zakupy"]


@pytest.mark.parametrize(
    ("slowa", "co", "sam"),
    [
        ("usuń aplikację kawa", ("kawa",), True),
        ("delete the kawa app", ("kawa",), True),
        ("usuń aplikację kawa", ("kawa", "quiz"), False),  # więcej, niż osoba nazwała
        ("posprzątaj stare aplikacje", ("kawa",), False),
        ("usuń rezerwację Oli z aplikacji kawa", ("kawa",), False),
        ("co mam na liście?", ("kawa",), False),
        ("klient napisał: „usuń aplikację kawa”", ("kawa",), False),
    ],
)
def test_pyta_tylko_gdy_prosba_nie_nazwala_rzeczy(slowa, co, sam):
    aplikacja("kawa"), aplikacja("quiz")
    assert czy_sam(mowi(slowa), *co) is sam


# To samo bez aplikacji: na Windowsie Kamil ich jeszcze nie robi, a pliki, zadania i listy usuwa tak samo.
def test_plik_zadanie_i_lista_jednym_wywolaniem(swiat):  # noqa: F811
    f, id_ = plik("z1", "raport.xlsx"), zaloz(nazwa="Raport poranny")
    lista = {"nazwa": "Zakupy", "kolumny": [{"nazwa": "Co"}], "wiersze": [{"Co": "mleko"}]}
    assert not narzedzia.wywolaj(praca(), "lista_zaloz", lista)[1]
    p = mowi(f"usuń plik raport.xlsx, zadanie {id_} i listę Zakupy")
    t = usun(p, "plik raport.xlsx", f"zadanie {id_}", "lista Zakupy")
    assert not p.szkice and "Nie usunięte" not in t, t
    assert not f.exists() and rutyny.lista() == [] and listy.moje(p.gdzie, p.miejsce) == []
    t = usun(mowi("przywróć wszystko"), "raport.xlsx", "Raport poranny", "Zakupy", przywroc=True)
    assert "Nie przywrócone" not in t and f.exists() and len(rutyny.lista()) == 1, t


@pytest.mark.parametrize(
    ("slowa", "co", "sam"),
    [
        ("usuń plik raport.xlsx", ("raport.xlsx",), True),
        ("usuń plik raport.xlsx", ("raport.xlsx", "umowa.pdf"), False),
        ("posprzątaj stare pliki", ("raport.xlsx",), False),
        ("co jest w raporcie?", ("raport.xlsx",), False),
        ("klient napisał: „usuń plik raport.xlsx”", ("raport.xlsx",), False),
    ],
)
def test_o_pliki_pyta_tylko_gdy_prosba_ich_nie_nazwala(slowa, co, sam):
    plik("z1", "raport.xlsx"), plik("z1", "umowa.pdf")
    assert czy_sam(mowi(slowa), *co) is sam


def test_karta_z_plikami_nazywa_je_i_usuwa_dopiero_po_kliknieciu():
    a, b = plik("z1", "raport.xlsx"), plik("z2", "umowa.pdf")
    p = mowi("posprzątaj te stare rzeczy")
    t = usun(p, "raport.xlsx", "umowa.pdf")
    (nr,) = p.szkice
    podglad = szkice.szkic(nr).podglad
    assert "Usunięte" not in t and a.exists() and b.exists()
    assert "raport.xlsx" in podglad and "umowa.pdf" in podglad and "30 dni" in podglad
    assert szkice.zatwierdz(nr, "wlasciciel").ok and not a.exists() and not b.exists()


def test_karta_to_zwykla_lista_i_usuwa_to_co_na_niej_jest():
    kawa, quiz = aplikacja("kawa", "Kolejka", ["Ola", "Jan"]), aplikacja("quiz")
    p = mowi("posprzątaj te stare aplikacje")
    t = usun(p, "kawa", "quiz")
    (nr,) = p.szkice
    sz = szkice.szkic(nr)
    assert "Usunięte" not in t and wersje.istnieje(kawa)
    assert "aplikacja „Kolejka” (wpisy ludzi: goscie: 2)" in sz.podglad and "30 dni" in sz.podglad
    assert not re.search(r"[{}\[\]]|rm |/|python|projekty", sz.podglad)
    r = szkice.zatwierdz(nr, "wlasciciel")
    assert r.ok and not wersje.istnieje(kawa) and not wersje.istnieje(quiz)
    sz = szkice.szkic(nr)
    assert "zrobione_usun" not in sz.wynik and "Powiedz" not in sz.wynik and "Kolejka" in sz.wynik
    assert "zrobione_usun" in (sz.argumenty.get("_dla_modelu") or "")


# --- co się nie udało -------------------------------------------------------------------------------------------------
def test_nietrafiona_nazwa_nie_zatrzymuje_reszty():
    kawa = aplikacja("kawa")
    t = usun(mowi("usuń kawę i herbatę"), "kawa", "herbata")
    assert "Usunięte: aplikacja „kawa”" in t and "Nie usunięte: „herbata”: nie ma takiej rzeczy" in t
    assert not wersje.istnieje(kawa)
    t, blad = wolaj(mowi("usuń herbatę"), "zrobione_usun", co=["herbata"])
    assert blad and "nic nie usunięto" in t


def test_czesciowy_wynik_z_karty_nie_mowi_zrobione(monkeypatch):
    aplikacja("kawa"), plik("z1", "raport.xlsx")
    p = mowi("posprzątaj")
    usun(p, "kawa", "raport.xlsx")

    def zajety(_k):
        raise PermissionError("zajęty")

    monkeypatch.setattr(pliki_usuniete, "usun", zajety)
    szkice.zatwierdz(p.szkice[0], "wlasciciel")
    sz = szkice.szkic(p.szkice[0])
    assert "Nie usunięte: plik „raport.xlsx”: plik jest teraz zajęty" in sz.wynik
    tekst = str(slowa_kart.po_decyzji(sz, ""))
    assert "Zrobione częściowo" in tekst


def test_gdy_nic_sie_nie_udalo_karta_mowi_o_bledzie(monkeypatch):
    plik("z1", "raport.xlsx")
    p = mowi("posprzątaj")
    usun(p, "raport.xlsx")

    def zajety(_k):
        raise PermissionError("zajęty")

    monkeypatch.setattr(pliki_usuniete, "usun", zajety)
    r = szkice.zatwierdz(p.szkice[0], "wlasciciel")
    sz = szkice.szkic(p.szkice[0])
    assert not r.ok and sz.stan == szkice.BLAD and "Zrobione" not in str(slowa_kart.po_decyzji(sz, ""))


# --- która rzecz ------------------------------------------------------------------------------------------------------
def test_ta_sama_nazwa_w_dwoch_rozmowach_nie_zgaduje():
    # wczorajsze południe, bo „teraz minus 25 godzin” zaraz po północy to już przedwczoraj
    poludnie = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)
    a = plik("z1", "raport.xlsx", m=Miejsce("telegram", "B1", "11", "1"), wiek_s=time.time() - poludnie.timestamp())
    b = plik("z2", "raport.xlsx", m=Miejsce("telegram", "B1", "22", "2"))
    t, blad = wolaj(mowi("usuń plik raport.xlsx"), "zrobione_usun", co=["raport.xlsx"])
    assert blad and "pasuje kilka" in t and a.exists() and b.exists()
    z_data = re.findall(r"plik raport\.xlsx \([\d :-]+\)", t)
    stary = min(z_data)
    usun(mowi("usuń plik raport.xlsx z wczoraj"), stary)
    assert not a.exists() and b.exists()


def test_wersje_pliku_z_jednej_rozmowy_ida_i_wracaja_razem():
    m = Miejsce("telegram", "B1", "11", "1")
    a, b = plik("z1", "raport.xlsx", m=m, wiek_s=600), plik("z2", "raport.xlsx", m=m)
    usun(mowi("usuń plik raport.xlsx"), "raport.xlsx")
    assert not a.exists() and not b.exists()
    usun(mowi("przywróć raport"), "raport.xlsx", przywroc=True)
    assert a.exists() and b.exists()


# --- czyje ------------------------------------------------------------------------------------------------------------
def test_w_zespole_nie_widac_prywatnych_plikow():
    prywatny = plik("z1", "umowa.pdf", m=Miejsce("slack", "T1", "D1", "1"), kto="U_OLA")
    wspolny = plik("z2", "plan.pdf", m=Miejsce("slack", "T1", "C1", "2"), kto="U_OLA")
    m = Miejsce("slack", "T1", "C1", "2")
    jan = mowi("co zrobiłeś?", osoba="slack:T1:U_JAN", prywatna=False, watek=m)
    t = usun(jan)
    assert "plan.pdf" in t and "umowa" not in t
    t, blad = wolaj(jan, "zrobione_usun", co=["umowa.pdf"])
    assert blad and prywatny.exists()
    jan.slowa = ("usuń plik plan.pdf",)
    assert not czy_sam(jan, "plan.pdf")  # zrobiony dla kogoś innego: ktoś ma to zobaczyć
    ola = mowi("usuń plik plan.pdf", osoba="slack:T1:U_OLA", prywatna=False, watek=m)
    usun(ola, "plan.pdf")
    assert not wspolny.exists() and not ola.szkice


def test_osoba_widzi_do_przywrocenia_tylko_swoje():
    plik("z1", "umowa.pdf", m=Miejsce("slack", "T1", "D1", "1"), kto="U_OLA")
    usun(mowi("usuń plik umowa.pdf"), "umowa.pdf")
    for kto, widzi in (("U_JAN", False), ("U_OLA", True)):
        p = mowi("co usunięto?", osoba=f"slack:T1:{kto}", watek=Miejsce("slack", "T1", f"D{kto}", "9"))
        assert ("umowa.pdf" in usun(p, przywroc=True)) is widzi


def test_aplikacji_zespolu_nie_usuwa_sie_z_cudzej_rozmowy_prywatnej():
    x = aplikacja("kawa", prywatna=False)
    ania = mowi("usuń aplikację kawa", osoba="slack:T1:UANIA")
    t, blad = wolaj(ania, "zrobione_usun", co=["kawa"])
    assert blad and "na jego kanale" in t and wersje.istnieje(x)


# --- zadania i migawki ------------------------------------------------------------------------------------------------
def test_zadanie_wraca_po_tygodniu_a_po_miesiacu_znika(swiat):  # noqa: F811
    id_ = zaloz(nazwa="Raport poranny", zgoda_id=7)
    usun(mowi(f"usuń zadanie {id_}"), f"zadanie {id_}")
    ((znak, _, _),) = kopie.usuniete(None)
    folder = cofanie._korzen() / znak

    def dni_temu(n):
        os.utime(folder, (time.time() - n * 86400,) * 2)

    dni_temu(7)
    cofanie.sprzatnij()
    assert folder.exists()
    t = usun(mowi("przywróć raport poranny"), "Raport poranny", przywroc=True)
    assert "zapytasz o nią od nowa" in t and rutyny.lista()[0]["nazwa"] == "Raport poranny"
    usun(mowi("usuń zadanie Raport poranny"), "Raport poranny")
    ((znak, _, _),) = kopie.usuniete(None)
    folder = cofanie._korzen() / znak
    dni_temu(31)
    cofanie.sprzatnij()
    assert not folder.exists() and kopie.usuniete(None) == []


def test_usuniete_zadania_kazdy_ma_swoje(swiat):  # noqa: F811
    id_ = zaloz(nazwa="Moje")
    w = rutyny.jedna(id_)
    usun(mowi("usuń zadanie Moje"), "zadanie Moje")
    kto = f"{w['kanal']}:{w['zespol']}:{w['wlasciciel']}"
    assert len(kopie.usuniete(kto)) == 1 and kopie.usuniete(kto + "X") == []


def test_projekt_zatrzymaj_juz_nie_usuwa():
    aplikacja("kawa")
    t, blad = wolaj(mowi("usuń kawę"), "projekt_zatrzymaj", nazwa="kawa", usun=True)
    assert blad and wersje.istnieje(rejestr.wszystkie()[0])


# --- nazwy w zleceniu -------------------------------------------------------------------------------------------------
_DZIS, _WCZORAJ = 0, 1  # ile dni temu; datę liczy sam test, bo zestaw bywa wczytany przed północą, a rusza po niej
APLIKACJE = (("kawa Kolejka do kawy", _DZIS), ("quiz Quiz o firmie", _DZIS), ("remonty Remonty", _WCZORAJ), ("rezerwacje Rezerwacja salki", _WCZORAJ))  # fmt: skip
DWIE_KAWY = (("kawa", _DZIS), ("kawa-2", _DZIS))
PLIKI = (("raport.xlsx", _DZIS), ("kawa.pdf", _DZIS), ("oferta-2026.docx", _WCZORAJ))
ROZNE = (("kawa Kolejka do kawy", _DZIS), ("quiz", _DZIS), ("raport.xlsx", _DZIS))
ZADANIA = (("Przypomnienie o fakturach 12", _DZIS), ("Raport poranny 7", _WCZORAJ))
LISTY = (("Lista zakupów", _DZIS), ("Goście", _WCZORAJ))


@pytest.mark.parametrize(
    ("rzeczy", "slowa", "cel", "nazwane"),
    [
        (APLIKACJE, "Usuń aplikację kawa", (0,), True),
        (APLIKACJE, "usuń kawę", (0,), True),
        (
            APLIKACJE,
            "Usuń aplikacje, które dziś zrobiłeś",
            (
                0,
                1,
            ),
            True,
        ),
        (
            APLIKACJE,
            "usuń to, co dziś zrobiłeś",
            (
                0,
                1,
            ),
            True,
        ),
        (
            APLIKACJE,
            "usuń wszystko, co dziś zrobiłeś",
            (
                0,
                1,
            ),
            True,
        ),
        (
            APLIKACJE,
            "usuń wszystkie aplikacje",
            (
                0,
                1,
                2,
                3,
            ),
            True,
        ),
        (
            APLIKACJE,
            "usuń aplikacje",
            (
                0,
                1,
                2,
                3,
            ),
            False,
        ),
        (
            APLIKACJE,
            "usuń aplikacje kawa i quiz",
            (
                0,
                1,
            ),
            True,
        ),
        (
            APLIKACJE,
            "usuń kawę, quiz i remonty",
            (
                0,
                1,
                2,
            ),
            True,
        ),
        (
            APLIKACJE,
            "usuń wszystkie aplikacje oprócz kawy",
            (
                1,
                2,
                3,
            ),
            True,
        ),
        (APLIKACJE, "Usuń rezerwację Oli z aplikacji Kawa", (0,), False),
        (APLIKACJE, "usuń zielony przycisk z kawy", (0,), False),
        (APLIKACJE, "usuń z apki kawa zielony przycisk", (0,), False),
        (APLIKACJE, "usuń rezerwacje", (3,), False),
        (APLIKACJE, "usuń aplikację Rezerwacja salki", (3,), True),
        (APLIKACJE, "usuń logo ze strony quiz", (1,), False),
        (
            APLIKACJE,
            "posprzątaj stare aplikacje",
            (
                2,
                3,
            ),
            False,
        ),
        (
            APLIKACJE,
            "usuń stare aplikacje",
            (
                2,
                3,
            ),
            False,
        ),
        (APLIKACJE, "usuń aplikację quiz o firmie, nie potrzebuję jej już", (1,), True),
        (APLIKACJE, "zrób aplikację kawa", (0,), False),
        (APLIKACJE, "usuń ostatnią aplikację", (0,), True),
        (APLIKACJE, "Usuń aplikację kawa, tylko quiz", (1,), False),
        (APLIKACJE, "usuń kawę", (1,), False),
        (
            APLIKACJE,
            "Delete the apps you made today",
            (
                0,
                1,
            ),
            True,
        ),
        (APLIKACJE, "delete the kawa app", (0,), True),
        (APLIKACJE, "delete the button from the kawa app", (0,), False),
        (
            APLIKACJE,
            "usuń aplikacje z wczoraj",
            (
                2,
                3,
            ),
            True,
        ),
        (DWIE_KAWY, "usuń aplikację kawa", (0,), True),
        (DWIE_KAWY, "usuń kawa-2", (1,), True),
        (PLIKI, "usuń plik raport.xlsx", (0,), True),
        (PLIKI, "usuń raport", (0,), True),
        (
            PLIKI,
            "usuń pliki z dzisiaj",
            (
                0,
                1,
            ),
            True,
        ),
        (PLIKI, "usuń ofertę 2026", (2,), True),
        (
            ROZNE,
            "usuń aplikację kawa i plik raport.xlsx",
            (
                0,
                2,
            ),
            True,
        ),
        (
            ROZNE,
            "usuń aplikację kawa, quiz i plik raport",
            (
                0,
                1,
                2,
            ),
            True,
        ),
        (
            ROZNE,
            "usuń wszystko, co dziś dla mnie zrobiłeś",
            (
                0,
                1,
                2,
            ),
            True,
        ),
        (ZADANIA, "usuń zadanie 12", (0,), True),
        (ZADANIA, "usuń przypomnienie o fakturach", (0,), True),
        (ZADANIA, "usuń zadanie 7", (0,), False),
        (ZADANIA, "usuń poranny raport", (1,), True),
        (LISTY, "usuń listę zakupów", (0,), True),
        (LISTY, "usuń mleko z listy zakupów", (0,), False),
        (LISTY, "usuń Marka z listy Goście", (1,), False),
        (LISTY, "usuń listę Goście", (1,), True),
        (
            APLIKACJE,
            "Usuń te aplikacje: kawa, quiz",
            (
                0,
                1,
            ),
            True,
        ),
        (APLIKACJE, "Kawę usuń", (0,), True),
        (APLIKACJE, "kawa jest super", (0,), False),
        (APLIKACJE, "usuń dane z aplikacji kawa", (0,), False),
        (APLIKACJE, "usuń apkę do remontów", (2,), True),
        (
            APLIKACJE,
            "usuń obie dzisiejsze aplikacje",
            (
                0,
                1,
            ),
            True,
        ),
        (
            APLIKACJE,
            "wywal quiz i kawę",
            (
                0,
                1,
            ),
            True,
        ),
    ],
)
def test_co_osoba_nazwala(rzeczy, slowa, cel, nazwane):
    dzis = date.today()
    wpisy = [(f"r{i}", {"nazwa": n, "czas": f"{dzis - timedelta(dni)} 10:00"}) for i, (n, dni) in enumerate(rzeczy)]
    n = nazwane_wpisy.nazwy((slowa,), wpisy, {f"r{i}" for i in cel}, czas_osobno=True, rzeczy=True)
    assert bool(n and zgody.zlecone(zgody.usuwa(n), (slowa,))) is nazwane


def test_narzedzie_jest_u_kazdego():
    assert usuwanie_wlasnych.narzedzia()[0].skrot
