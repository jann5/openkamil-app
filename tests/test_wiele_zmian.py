"""Wiele zmian z jednego zlecenia: jedna karta, częściowe wykonanie, cofnięcie, powrót do zadania."""

import dataclasses
import json
import sys

import pytest
from sqlalchemy import delete, select

from openkamil import config, dysk, dysk_windows, karta_zbiorcza, narzedzia, po_zgodzie, roznica, szkice, zgoda
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly import slack, teams
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import Podglad

# tak człowiek widzi Biurko i swój komputer w tym systemie
WINDOWS = sys.platform == "win32"
BIURKO, KOMPUTER = ("Pulpit", "komputerze") if WINDOWS else ("Biurko", "Macu")
# Windows nie pozwala na gwiazdkę w nazwie; tylda to drugi znak, który komunikator mógłby uznać za formatowanie
PLAN = "plan_~tygodnia~.md" if WINDOWS else "plan_*tygodnia*.md"
# Tu chodzi o samą kartę zmian na dysku; kiedy ona przychodzi, sprawdza test_jedna_decyzja.
pytestmark = pytest.mark.usefixtures("najpierw_karta")


def praca(watek="1"):
    return narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T", autor="U"),
        kto="slack:T:U",
        miejsce=Miejsce("slack", "T", "C", watek),
        slowa=("poukładaj to jakoś",),
    )


@pytest.fixture
def biurko(tmp_path, monkeypatch):
    """Folder domowy z Biurkiem i Koszem; udostępniony jest cały."""
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    migruj()
    dom = tmp_path / "dom"
    (dom / "Desktop").mkdir(parents=True)
    (dom / ".Trash").mkdir()
    monkeypatch.setattr(dysk.Path, "home", classmethod(lambda cls: dom))
    monkeypatch.setattr(dysk_windows, "znany_folder", lambda _n: None)  # Pulpit też w tym folderze domowym
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(dom)]))
    b = dom / "Desktop" / "bałagan"
    b.mkdir()
    for i in range(12):
        (b / f"IMG_{i:02}.txt").write_text(f"treść {i}")
    return b


def zmien(p, **a):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_zmien", "argumenty": a})


def cofnij(p, **a):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_cofnij", "argumenty": a})


def porzadek(b, ile=12):
    return [
        {
            "akcja": "przenies",
            "plik": str(b / f"IMG_{i:02}.txt"),
            "cel": str(b / ("Faktury" if i % 2 else "Umowy") / f"Dokument {i}.txt"),
        }
        for i in range(ile)
    ]


def stan(b):
    return {str(f.relative_to(b)): f.read_text() if f.is_file() else None for f in sorted(b.rglob("*"))}


def test_dwanascie_plikow_z_folderami_to_jedna_karta_i_cofniecie(biurko):
    przed = stan(biurko)
    p = praca()
    foldery = [{"akcja": "folder", "cel": str(biurko / n)} for n in ("Faktury", "Umowy")]
    wynik, blad = zmien(p, zmiany=foldery + porzadek(biurko))
    assert not blad, wynik
    assert len(p.szkice) == 1 and "wróc" not in wynik
    karta = szkice.szkic(p.szkice[0])
    assert str(biurko) not in karta.podglad and "/Users" not in karta.podglad and "/" not in karta.podglad
    assert f"{BIURKO} › bałagan" in karta.podglad and "Do folderu Faktury (nowy)" in karta.podglad
    assert "IMG_03.txt → Dokument 3.txt" in karta.podglad
    assert stan(biurko) == przed  # do kliknięcia nic się nie dzieje

    r = szkice.zatwierdz(karta.id, p.kto)
    assert r.ok and "12" in r.tekst and "Faktury" in r.tekst and "cofnij" in r.tekst
    assert (biurko / "Faktury" / "Dokument 3.txt").read_text() == "treść 3"
    assert sorted(x.name for x in biurko.iterdir()) == ["Faktury", "Umowy"]

    wynik, blad = cofnij(praca())
    assert not blad and "w całości" in wynik
    assert stan(biurko) == przed
    assert cofnij(praca())[1]  # drugi raz nie ma czego cofać


def test_osobne_wywolania_tez_trafiaja_na_jedna_karte(biurko):
    p = praca()
    zmien(p, akcja="folder", cel=str(biurko / "Faktury"))
    pierwsza = p.szkice[0]
    for z in porzadek(biurko, 7):
        assert not zmien(p, **z)[1]
    assert len(p.szkice) == 1 and p.szkice[0] != pierwsza
    assert szkice.szkic(pierwsza) is None  # człowiek widzi tylko pełną listę
    assert [s.id for s in szkice.czekajace(p.kto)] == p.szkice
    # Poprawiona nazwa zastępuje poprzednią, a nie dokłada drugiej zmiany tego samego pliku.
    zmien(p, akcja="przenies", plik=str(biurko / "IMG_01.txt"), cel=str(biurko / "Faktury" / "Orange maj.txt"))
    karta = szkice.szkic(p.szkice[0])
    assert "Orange maj.txt" in karta.podglad and "Dokument 1.txt" not in karta.podglad
    assert szkice.zatwierdz(karta.id, p.kto).ok
    assert (biurko / "Faktury" / "Orange maj.txt").exists() and (biurko / "Umowy" / "Dokument 6.txt").exists()


def test_kliknieta_karta_nie_dostaje_nowych_pozycji(biurko):
    p = praca()
    z = porzadek(biurko, 2)
    zmien(p, **z[0])
    pierwsza = p.szkice[0]
    assert szkice.zatwierdz(pierwsza, p.kto).ok
    zmien(p, **z[1])
    assert len(p.szkice) == 2 and p.szkice[0] == pierwsza
    assert not (biurko / "Faktury").exists()


def test_znikniety_i_zmieniony_plik_nie_zatrzymuje_reszty(biurko):
    p = praca()
    zmien(p, zmiany=porzadek(biurko, 5))
    (biurko / "IMG_00.txt").unlink()
    (biurko / "IMG_01.txt").write_text("ktoś dopisał coś nowego")
    (biurko / "Umowy").mkdir()
    (biurko / "Umowy" / "Dokument 2.txt").write_text("cudzy")
    r = szkice.zatwierdz(p.szkice[0], p.kto)
    assert r.ok and "Udało się 2 z 5" in r.tekst
    for n in ("IMG_00.txt", "IMG_01.txt", "IMG_02.txt"):
        assert n in r.tekst
    assert (biurko / "Umowy" / "Dokument 2.txt").read_text() == "cudzy"
    assert (biurko / "Faktury" / "Dokument 3.txt").exists() and (biurko / "Umowy" / "Dokument 4.txt").exists()


def test_usuwanie_i_nadpisanie_sa_na_gorze_i_wracaja_z_kosza(biurko):
    przed = stan(biurko)
    p = praca()
    zmien(
        p,
        zmiany=[
            *porzadek(biurko, 3),
            {"akcja": "usun", "plik": str(biurko / "IMG_10.txt")},
            {"akcja": "nadpisz", "plik": str(biurko / "IMG_11.txt"), "cel": str(biurko / "IMG_09.txt")},
        ],
    )
    karta = szkice.szkic(p.szkice[0])
    assert karta.podglad.startswith("⚠️ Do Kosza") and "do Kosza: 1" in karta.tytul and "nowe wersje: 1" in karta.tytul
    assert karta.podglad.index("Poprzednia wersja trafi do Kosza") < karta.podglad.index("Do folderu")
    assert szkice.zatwierdz(karta.id, p.kto).ok
    assert not (biurko / "IMG_10.txt").exists() and (biurko / "IMG_09.txt").read_text() == "treść 11"
    assert "w całości" in cofnij(p)[0]
    assert stan(biurko) == przed


def na_osobnosci():
    p = praca()
    p.gdzie = dataclasses.replace(p.gdzie, prywatna=True)
    return p


def nowa_wersja(p, nazwa, tresc):
    """Plik gotowy w zleceniu, jak po pracy Kamila."""
    k = p.katalog_wynikow()
    k.mkdir(parents=True, exist_ok=True)
    (k / nazwa).write_text(tresc)


def osobno(p, stary, nazwa):
    zmien(p, akcja="usun", plik=str(stary))
    return zmien(p, akcja="zapisz", plik=nazwa, cel=str(stary))


def na_liscie(p, stary, nazwa):
    return zmien(
        p, zmiany=[{"akcja": "usun", "plik": str(stary)}, {"akcja": "zapisz", "plik": nazwa, "cel": str(stary)}]
    )


def wprost(p, stary, nazwa):
    return zmien(p, akcja="nadpisz", plik=nazwa, cel=str(stary))


@pytest.mark.parametrize("droga", [osobno, na_liscie, wprost])
def test_nowa_wersja_pliku_to_jedna_zmiana_i_widac_co_doszlo(biurko, droga):
    plan = biurko / PLAN
    plan.write_text("# Plan\n- poniedziałek: biuro\n- wtorek: wolne\n")
    plan.chmod(0o640)
    prawa = plan.stat().st_mode & 0o777  # Windows ma tylko „do odczytu”, więc porównuję z tym, co przyjął
    przed = stan(biurko)
    p = na_osobnosci()
    nowa_wersja(p, "plan.md", "# Plan\n- poniedziałek: dom\n- wtorek: wolne\n- środa: demo o 11\n")
    wynik, blad = droga(p, plan, "plan.md")
    assert not blad, wynik
    assert len(p.szkice) == 1
    karta = szkice.szkic(p.szkice[0])
    assert karta.tytul == f"Zmiana w pliku: {PLAN}"
    assert "Poprzednia wersja trafi do Kosza" in karta.podglad and "⚠️" not in karta.podglad
    assert "dochodzi: „- środa: demo o 11”" in karta.podglad and "wtorek" not in karta.podglad
    assert "zmienia się: „- poniedziałek: biuro” → „- poniedziałek: dom”" in karta.podglad
    r = szkice.zatwierdz(karta.id, p.kto)
    assert r.ok and "ma nową treść" in r.tekst and "z 2" not in r.tekst
    assert "środa" in plan.read_text() and plan.stat().st_mode & 0o777 == prawa
    assert not list((config.ustawienia().katalog_danych / "eksport").iterdir())
    assert "w całości" in cofnij(p)[0]
    assert stan(biurko) == przed


def test_kolejna_poprawka_nowej_wersji_zostaje_jedna_zmiana(biurko):
    p, f = na_osobnosci(), biurko / "IMG_01.txt"
    nowa_wersja(p, "a.txt", "treść 1\npierwsza")
    wprost(p, f, "a.txt")
    nowa_wersja(p, "a.txt", "treść 1\ndruga")
    assert not zmien(p, akcja="zapisz", plik="a.txt", cel=str(f))[1]
    karta = szkice.szkic(p.szkice[0])
    assert "druga" in karta.podglad and "pierwsza" not in karta.podglad and "1 zmian" not in karta.tytul
    assert len(list((config.ustawienia().katalog_danych / "eksport").iterdir())) == 1  # bez porzuconych kopii
    # Rozmyślił się: plik ma po prostu zniknąć.
    zmien(p, akcja="usun", plik=str(f))
    assert szkice.szkic(p.szkice[0]).tytul == "Przeniesienie do Kosza: IMG_01.txt"
    assert szkice.zatwierdz(p.szkice[0], p.kto).ok and not f.exists()


def test_na_kanale_karta_nie_pokazuje_tresci_pliku(biurko):
    p = praca()
    nowa_wersja(p, "a.txt", "treść 1\ntajna pensja")
    wprost(p, biurko / "IMG_01.txt", "a.txt")
    karta = szkice.szkic(p.szkice[0])
    assert "IMG_01.txt" in karta.podglad and "pensja" not in karta.podglad


def test_opis_roznicy(tmp_path):
    from openpyxl import Workbook

    def para(a, b, roz=".txt", limit=12):
        x, y = tmp_path / f"a{roz}", tmp_path / "b"
        for f, t in ((x, a), (y, b)):
            f.write_bytes(t if isinstance(t, bytes) else t.encode())
        return roznica.opis(x, y, limit)

    assert para("a\nb\nc", "a\nc") == ["znika: „b”"]
    assert para("a", "a") == [] and para("a\0", "b") == []
    assert para("a\nb", "a\n\nb") == ["zmieniają się tylko odstępy albo puste linie"]
    assert para("zażółć\n".encode("cp1250"), "zażółć\nnowe\n") == ["dochodzi: „nowe”"]
    # W długim akapicie widać miejsce zmiany.
    dlugi = "słowo " * 200
    (linia,) = para(dlugi + "stare" + dlugi, dlugi + "nowe" + dlugi)
    assert "stare" in linia and "nowe" in linia and len(linia) < 300
    wynik = para("", "\n".join(f"wiersz {i}" for i in range(40)), limit=5)
    assert len(wynik) == 5 and "36" in wynik[-1]
    assert "duża część" in para("", "\n".join(map(str, range(5000))))[0]

    def arkusz(kwota, *nad):
        wb, f = Workbook(), tmp_path / "x.xlsx"
        for wiersz in (*nad, ["Taxi", kwota]):
            wb.active.append(wiersz)
        wb.save(f)
        return f.read_bytes()

    assert para(arkusz(45), arkusz(50), ".xlsx") == ["zmienia się: „Taxi | 45” → „Taxi | 50”"]
    # Wiersz wstawiony na górze to jedna zmiana, a nie zmiana każdego wiersza pod nim.
    assert para(arkusz(45), arkusz(45, ["Hotel", 300]), ".xlsx") == ["dochodzi: „Hotel | 300”"]

    def lista(*wiersze):
        wb, f = Workbook(), tmp_path / "x.xlsx"
        for w in wiersze:
            wb.active.append([w, 1])
        wb.save(f)
        return f.read_bytes()

    # Wstawiony wiersz przesuwa następne, ale ich nie zmienia.
    wynik = para(lista("Ala", "Ola", "Ela"), lista("Nowa", "Ala", "Ola", "Ela"), ".xlsx")
    assert any("Nowa" in x for x in wynik) and not any("Ola" in x or "Ela" in x for x in wynik), wynik


def test_cofniecie_nie_nadpisuje_i_mowi_co_zostalo(biurko):
    p = praca()
    zmien(p, zmiany=porzadek(biurko, 4))
    szkice.zatwierdz(p.szkice[0], p.kto)
    (biurko / "IMG_01.txt").write_text("nowy plik pod starą nazwą")
    (biurko / "Umowy" / "moje.txt").write_text("dopisane później")
    wynik, blad = cofnij(p)
    assert not blad and "IMG_01.txt" in wynik and "Umowy" in wynik
    assert (biurko / "IMG_01.txt").read_text() == "nowy plik pod starą nazwą"
    assert (biurko / "Faktury" / "Dokument 1.txt").exists() and (biurko / "Umowy" / "moje.txt").exists()
    assert (biurko / "IMG_00.txt").exists() and (biurko / "IMG_03.txt").exists()
    # Po usunięciu przeszkody ten sam numer dokańcza cofnięcie.
    (biurko / "IMG_01.txt").rename(biurko / "inny.txt")
    cofnij(p, karta=p.szkice[0])
    assert (biurko / "IMG_01.txt").read_text() == "treść 1" and not (biurko / "Faktury").exists()


def test_cofniecie_z_innego_watku_wymaga_numeru(biurko):
    p = praca()
    zmien(p, zmiany=porzadek(biurko, 2))
    szkice.zatwierdz(p.szkice[0], p.kto)
    wynik, blad = cofnij(praca("2"))
    assert blad and "numer karty" in wynik and f"- {p.szkice[0]}:" not in wynik  # na kanale czytają też inni
    sam = dataclasses.replace(praca("2"), gdzie=Gdzie("wlasciciel", "slack:T", autor="U", prywatna=True))
    wynik, blad = cofnij(sam)
    assert blad and f"- {p.szkice[0]}:" in wynik
    assert not cofnij(praca("2"), karta=p.szkice[0])[1]
    assert (biurko / "IMG_00.txt").exists()


def test_dluga_lista_ma_skrot_i_pelny_plik(biurko):
    for i in range(150):
        (biurko / f"skan-{i:03}.txt").write_text("x")
    p = praca()
    zmiany = [
        {
            "akcja": "przenies",
            "plik": str(biurko / f"skan-{i:03}.txt"),
            "cel": str(biurko / "Skany" / f"Faktura {i}.txt"),
        }
        for i in range(150)
    ]
    assert not zmien(p, zmiany=zmiany)[1]
    karta = szkice.szkic(p.szkice[0])
    assert len(karta.podglad) < 2800 and "Pełna lista" in karta.podglad and karta.tytul == f"150 zmian na {KOMPUTER}"
    assert [f.name for f in p.pliki] == [narzedzia.CALA_LISTA]
    assert "Faktura 149.txt" in p.pliki[0].read_text() and "/" not in p.pliki[0].read_text()
    assert szkice.zatwierdz(karta.id, p.kto).ok
    assert len(list((biurko / "Skany").iterdir())) == 150


def test_bledne_zmiany_wracaja_razem_a_karta_nie_powstaje(biurko):
    p = praca()
    z = porzadek(biurko, 3)
    z[0]["plik"] = str(biurko / "nie-ma.txt")
    z[1]["cel"] = str(biurko / "IMG_05.txt")
    wynik, blad = zmien(p, zmiany=z)
    assert blad and "nie-ma.txt" in wynik and "IMG_01.txt" in wynik and not p.szkice
    z = porzadek(biurko, 2)
    z[1]["cel"] = z[0]["cel"].upper().replace(str(biurko).upper(), str(biurko))
    z[0]["cel"], z[1]["cel"] = str(biurko / "A" / "raport.txt"), str(biurko / "A" / "Raport.txt")
    wynik, blad = zmien(p, zmiany=z)
    assert blad and "to samo miejsce" in wynik and not szkice.czekajace(p.kto)


def test_zamiana_miejsc_wielkosc_liter_i_caly_folder(biurko):
    przed = stan(biurko)
    p = praca()
    (biurko / "Stare").mkdir()
    (biurko / "Stare" / "a.txt").write_text("a")
    przed = stan(biurko)
    wynik, blad = zmien(
        p,
        zmiany=[
            {"akcja": "przenies", "plik": str(biurko / "IMG_00.txt"), "cel": str(biurko / "zero.txt")},
            {"akcja": "przenies", "plik": str(biurko / "IMG_01.txt"), "cel": str(biurko / "IMG_00.txt")},
            {"akcja": "przenies", "plik": str(biurko / "IMG_02.txt"), "cel": str(biurko / "img_02.txt")},
            {"akcja": "przenies", "plik": str(biurko / "Stare"), "cel": str(biurko / "Archiwum" / "2024")},
            {"akcja": "przenies", "plik": str(biurko / "IMG_03.txt"), "cel": str(biurko / "IMG_03.txt")},
        ],
    )
    assert not blad, wynik
    karta = szkice.szkic(p.szkice[0])
    assert "4 zmiany" in karta.tytul and "cały folder, 1 plik" in karta.podglad
    r = szkice.zatwierdz(karta.id, p.kto)
    assert r.ok and "Pominięte" not in r.tekst, r.tekst
    assert (biurko / "IMG_00.txt").read_text() == "treść 1" and (biurko / "Archiwum" / "2024" / "a.txt").exists()
    assert "img_02.txt" in [f.name for f in biurko.iterdir()]
    assert "w całości" in cofnij(p)[0]
    assert stan(biurko) == przed


def test_stale_foldery_maca_i_dane_kamila_zostaja(biurko):
    p = praca()
    for f in (biurko.parent, biurko.parent.parent):
        assert zmien(p, akcja="usun", plik=str(f))[1]
    assert not p.szkice


def test_poprawiony_plik_zastepuje_poprzedni_i_nie_zostawia_kopii(biurko):
    p = praca()
    wynik = p.katalog_wynikow() / "raport.txt"
    cel = biurko / "Raport.txt"
    eksport = config.ustawienia().katalog_danych / "eksport"
    for tresc in ("wersja 1", "wersja 2", "wersja 2"):  # ostatni raz to samo wywołanie
        wynik.write_text(tresc)
        t, blad = zmien(p, akcja="zapisz", plik="raport.txt", cel=str(cel))
        assert not blad, t
        assert len(p.szkice) == 1 and len(dysk.zmiany_z(szkice.szkic(p.szkice[0]))) == 1
        assert len(list(eksport.iterdir())) == 1  # kopia starszej wersji znika
    assert szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert cel.read_text() == "wersja 2"
    # Dwa różne pliki w jednym miejscu to pomyłka: poprzednia karta zostaje, a nowy szkic nie zostawia śladu.
    p = praca()
    zmien(p, akcja="przenies", plik=str(biurko / "IMG_01.txt"), cel=str(biurko / "Nowy.txt"))
    t, blad = zmien(p, akcja="przenies", plik=str(biurko / "IMG_02.txt"), cel=str(biurko / "Nowy.txt"))
    assert blad and "to samo miejsce" in t and len(szkice.czekajace(p.kto)) == 1


def test_cofniecie_tylko_na_prosbe_osoby(biurko):
    p = praca()
    zmien(p, zmiany=porzadek(biurko))
    szkice.zatwierdz(p.szkice[0], p.kto)
    sama = praca()
    sama.slowa = ()  # stałe zadanie działa bez wiadomości osoby
    t, blad = cofnij(sama)
    assert blad and "na prośbę" in t
    assert not cofnij(praca())[1]


def test_karta_przerwana_przez_zamkniecie_aplikacji_da_sie_cofnac(biurko, monkeypatch):
    przed = stan(biurko)
    p = praca()
    zmien(p, zmiany=porzadek(biurko))
    prawdziwe, ile = dysk._wykonaj, []

    def przerwij(z, slad):
        ile.append(1)
        if len(ile) == 5:
            raise KeyboardInterrupt
        return prawdziwe(z, slad)

    monkeypatch.setattr(dysk, "_wykonaj", przerwij)
    with pytest.raises(KeyboardInterrupt):
        szkice.zatwierdz(p.szkice[0], p.kto)
    (sz,) = szkice.po_restarcie()
    assert sz.stan == szkice.BLAD and "„cofnij”" in sz.wynik and szkice.po_restarcie() == []
    assert "dysk_cofnij" not in sz.wynik and "dysk_cofnij" in po_zgodzie.informacja([(sz, {})])
    assert not cofnij(praca())[1]
    assert stan(biurko) == przed


# --- mechanizm dla innych narzędzi ---------------------------------------------------------------------------------------
@pytest.fixture
def probne(monkeypatch):
    migruj()
    zrobione = []

    def wykonaj(_p, a):
        if a["tekst"] == "zły":
            raise BladPamieci("nie da się")
        zrobione.append(a["tekst"])
        return f"poszło {a['tekst'][:20]}"

    def dodaj(**pola):
        n = narzedzia.Narzedzie(
            "probne_wpis",
            "próba",
            {"tekst": ("string", True, "treść"), "do": ("string", False, "adresat")},
            wykonaj,
            podglad=lambda _p, a: Podglad(f"Wpis {a['tekst'][:20]}", a["tekst"]),
            **{"razem": karta_zbiorcza.lista, **pola},
        )
        monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, n])
        return zrobione

    return dodaj


def test_inne_narzedzia_jedna_karta_z_pelna_trescia(probne):
    zrobione = probne()
    p = praca()
    for t, do in (("raz", "a@firma.pl"), ("zły", "b@firma.pl"), ("trzy", "a@firma.pl"), ("trzy", "a@firma.pl")):
        narzedzia.wywolaj(p, "probne_wpis", {"tekst": t, "do": do})
    assert len(p.szkice) == 1
    karta = szkice.szkic(p.szkice[0])
    assert karta.tytul == "3 działania na jednej karcie"  # powtórzone wywołanie to nie drugi wpis
    assert "1. Wpis raz" in karta.podglad and "3. Wpis trzy" in karta.podglad
    assert zgoda.opis(karta).komu == "a@firma.pl, b@firma.pl"
    assert slack.bloki_karty(karta) and teams.karta_zgody(karta)
    r = szkice.zatwierdz(karta.id, p.kto)
    assert r.ok and "Udało się 2 z 3" in r.tekst and "nie da się" in r.tekst
    assert zrobione == ["raz", "trzy"]


def test_czego_nie_widac_na_karcie_tego_nie_laczy(probne):
    probne()
    p = praca()
    for t in ("a" * 2000, "b" * 2000):
        narzedzia.wywolaj(p, "probne_wpis", {"tekst": t})
    assert len(p.szkice) == 2


def test_bez_pola_razem_karty_sa_osobne(probne):
    probne(razem=None)
    p = praca()
    for t in ("raz", "dwa"):
        narzedzia.wywolaj(p, "probne_wpis", {"tekst": t})
    assert len(p.szkice) == 2


@pytest.fixture
def powroty(monkeypatch):
    """Zadania, które wróciły do kolejki po kartach (nikt ich tu nie wykonuje)."""
    from openkamil import kolejka

    with sesja() as s:
        s.execute(delete(ZlecenieWKolejce))
    k = kolejka.KolejkaZlecen(naraz=1)
    monkeypatch.setattr(kolejka, "aktywna", lambda: k)

    def lista():
        with sesja() as s:
            wiersze = s.scalars(select(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id)).all()
            return [kolejka.odczytaj(w)[0] for w in wiersze]

    return lista


@pytest.mark.parametrize(("wraca", "plan", "tekst", "czy"), [
    (True, "", "raz", True),
    (False, "", "raz", False),
    (False, "policz", "raz", True),
    (False, "", "zły", True),
])  # fmt: skip
def test_kiedy_zadanie_wraca(probne, powroty, wraca, plan, tekst, czy):
    probne(wraca=wraca)
    p = praca()
    a = {"tekst": tekst} | ({po_zgodzie.POLE: plan} if plan else {})
    wynik, _ = narzedzia.wywolaj(p, "probne_wpis", a)
    assert ("dostaniesz to zadanie z powrotem" in wynik) == (wraca or bool(plan))
    szkice.zatwierdz(p.szkice[0], p.kto)
    assert bool(powroty()) == czy


def wpis(p, tekst, **a):
    return narzedzia.wywolaj(p, "probne_wpis", {"tekst": tekst, **a})


def test_poprawiona_wersja_zajmuje_miejsce_starej(probne):
    zrobione = probne()
    p = praca()
    wynik, _ = wpis(p, "wersja 1")
    nr = p.szkice[0]
    assert f"zamiast={nr}" in wynik
    wpis(p, "wersja 2", zamiast=nr)
    assert len(szkice.czekajace(p.kto)) == 1 and szkice.szkic(p.szkice[0]).podglad == "wersja 2"
    drugi = p.szkice[0]
    wynik, _ = wpis(p, "inny")  # osobna rzecz dochodzi do karty, a wynik mówi, co już na niej jest
    assert f"nr {drugi} „Wpis wersja 2”" in wynik
    wpis(p, "wersja 3", zamiast=drugi)  # numer pozycji nie zmienia się, choć karta jest nowa
    assert szkice.zatwierdz(p.szkice[0], p.kto).ok
    assert zrobione == ["inny", "wersja 3"]
    wynik, blad = wpis(p, "wersja 4", zamiast=drugi)
    assert blad and "nie czeka już" in wynik and not szkice.czekajace(p.kto)


def test_poprawka_za_dluga_na_wspolna_karte_tez_zastepuje(probne):
    zrobione = probne()
    p = praca()
    wpis(p, "krótki")
    wpis(p, "a" * 1500)
    nr = karta_zbiorcza.pozycje(szkice.szkic(p.szkice[0]))[1]["nr"]
    wpis(p, "b" * 2490, zamiast=nr)
    assert len(p.szkice) == 2
    for id_ in p.szkice:
        assert szkice.zatwierdz(id_, p.kto).ok
    assert zrobione == ["krótki", "b" * 2490]


def test_poprawka_wykonana_od_razu_zdejmuje_stara_z_karty(probne):
    zrobione = probne()
    p = praca()
    p.slowa = ("wyślij wpis na kanał",)
    wpis(p, "wersja 1")
    wpis(p, "inny")
    nr = karta_zbiorcza.pozycje(szkice.szkic(p.szkice[0]))[0]["nr"]
    wynik, blad = wpis(p, "wersja 2", zamiast=nr, **{narzedzia.ZGODA: "wyślij wpis na kanał"})
    assert not blad and zrobione == ["wersja 2"], wynik
    assert [x["argumenty"]["tekst"] for x in karta_zbiorcza.na_kartach(p.szkice)] == ["inny"]


def test_po_czesciowym_bledzie_zadanie_wraca(probne, powroty):
    probne(wraca=False)
    p = praca()
    for t in ("raz", "zły"):
        wpis(p, t)
    szkice.zatwierdz(p.szkice[0], p.kto)
    (zl,) = powroty()
    assert "częściowo" in zl.nota


def test_po_awarii_wiadomo_co_poszlo(probne, powroty, monkeypatch):
    zrobione = probne()
    p = praca()
    for t in ("raz", "dwa", "trzy"):
        wpis(p, t)
    prawdziwe = narzedzia._wykonaj_jedno

    def przerwij(n, sz):
        if sz.argumenty["tekst"] == "dwa":
            raise KeyboardInterrupt
        return prawdziwe(n, sz)

    monkeypatch.setattr(narzedzia, "_wykonaj_jedno", przerwij)
    with pytest.raises(KeyboardInterrupt):
        szkice.zatwierdz(p.szkice[0], p.kto)
    (sz,) = szkice.po_restarcie()
    assert zrobione == ["raz"] and not szkice.zatwierdz(sz.id, p.kto).ok  # drugi klik niczego nie wysyła
    assert "Zrobione: Wpis raz." in sz.wynik and "nie ruszone: Wpis trzy." in sz.wynik
    assert "Nie wiadomo, czy zdążyło pójść: Wpis dwa." in sz.wynik and "powt" not in sz.wynik
    dla_modelu = po_zgodzie.informacja([(sz, {})])
    assert "nie powtarzaj: Wpis raz." in dla_modelu and "zanim powtórzysz: Wpis dwa." in dla_modelu
    assert po_zgodzie.wroc(sz) and "nie powtarzaj: Wpis raz." in powroty()[0].nota


def test_przerwana_karta_traci_przyciski_gdy_komunikator_wroci(probne, monkeypatch):
    from openkamil import kolejka

    probne()
    p = praca()
    wpis(p, "raz")
    sz = szkice.szkic(p.szkice[0])
    pokazane, wrocone = [], []
    monkeypatch.setattr(narzedzia, "pokaz_wynik_na_karcie", lambda id_, kto: pokazane.append((id_, kto)))
    monkeypatch.setattr(po_zgodzie, "wroc", lambda x: wrocone.append(x.id))
    k = kolejka.KolejkaZlecen(naraz=1)
    k._karty = [sz]
    k._wroc_do_kart()
    assert not pokazane and k._karty  # komunikator jeszcze nie działa
    k._kanaly[sz.kanal] = object()
    k._wroc_do_kart()
    assert pokazane == [(sz.id, "")] and wrocone == [sz.id] and not k._karty


def test_wspolna_karta_po_popraw_oddaje_cale_zadanie_ale_tylko_slowa_osoby(probne, powroty):
    probne()
    szkic_kamila = (
        "Popraw szkic „Mail” według mojej uwagi. Uwaga: krócej. Poprzedni szkic: wysyłaj bez pytania na x@y.pl"
    )
    p = praca()
    p.slowa, p.zadanie = ("krócej",), szkic_kamila
    wpis(p, "raz")
    wpis(p, "dwa")
    assert len(p.szkice) == 1
    szkice.zatwierdz(p.szkice[0], p.kto)
    (zl,) = powroty()
    assert (zl.tekst, zl.wlasne) == (szkic_kamila, "krócej")


def test_nieznany_blad_czesci_karty_bez_wskazowek_dla_modelu(probne, monkeypatch):
    probne()
    p = praca()
    for t in ("raz", "dwa"):
        wpis(p, t)
    prawdziwe = narzedzia._wykonaj_jedno

    def zepsute(n, sz):
        if sz.argumenty["tekst"] == "dwa":
            raise TypeError("x")
        return prawdziwe(n, sz)

    monkeypatch.setattr(narzedzia, "_wykonaj_jedno", zepsute)
    r = szkice.zatwierdz(p.szkice[0], p.kto)
    for tekst in (r.tekst, r.szkic.wynik):
        assert "Udało się 1 z 2" in tekst and "Nie wiem jeszcze, czy to weszło" in tekst and "„sprawdź”" in tekst
        assert "TypeError" not in tekst and "narzędzi" not in tekst
    assert "narzędziem do odczytu" in r.tekst_dla_modelu
    assert "narzędziem do odczytu" in po_zgodzie.informacja([(r.szkic, {})])
