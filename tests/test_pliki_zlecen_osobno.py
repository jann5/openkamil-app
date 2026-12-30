"""Żadne zlecenie nie kasuje, nie nadpisuje i nie zabiera plików innego, które jeszcze pracuje.

Dwie osoby z jednego zespołu piszą na kanale, więc ich zlecenia mają ten sam folder na komputerze Kamila."""

import os
import threading

import pytest

from openkamil import config, komputer, narzedzia
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from tests.system import NA_WINDOWS, po, tresc

ANIA = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
OLA = Gdzie("wlasciciel", "slack:T1", autor="UOLA")
pytestmark = pytest.mark.skipif(not komputer.dostepny(), reason="na tym komputerze nie ma piaskownicy")


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


CZYTAJ_ALBO_BRAK = po("cat {} 2>/dev/null || echo brak", "if (Test-Path {0}) {{ cat {0} }} else {{ echo brak }}")
SKRYPT = po("sh {}.sh", "./{}.ps1").format


class Zlecenie:
    def __init__(self, gdzie=ANIA, zalaczniki=None):
        self.token, self.praca = narzedzia.otworz(gdzie, wejscie=zalaczniki)
        self.z_tla: list = []
        self.koniec = threading.Event()
        self.praca.w_tle = lambda polecenie, pliki, katalog: (self.z_tla.append((pliki, katalog)), self.koniec.set())

    def powloka(self, polecenie, **a) -> str:
        wynik, blad = narzedzia.wywolaj(self.praca, "powloka_uruchom", {"polecenie": polecenie, **a})
        assert not blad, wynik
        return wynik if isinstance(wynik, str) else wynik[0]

    def w_tle(self, polecenie) -> None:
        self.powloka(polecenie, w_tle=True, opis="program")

    def pliki(self) -> dict[str, str]:
        return {p.name: tresc(p) for p in self.praca.pliki}

    def pliki_z_tla(self) -> dict[str, str]:
        assert self.koniec.wait(60)
        return {p.name: tresc(p) for p in self.z_tla[0][0]}

    def zamknij(self) -> None:
        narzedzia.zamknij(self.token)


@pytest.mark.parametrize("sciezka", ["do_watku/zapis.txt", "$DO_WATKU/zapis.txt", "./do_watku/zapis.txt"])
def test_program_w_tle_nie_traci_pliku_gdy_rusza_inne_zlecenie(sciezka):
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    ania.w_tle(
        po(
            f"for i in 1 2 3 4 5 6; do echo $i >> {sciezka}; sleep 0.5; done",
            f"foreach ($i in 1..6) {{ echo $i >> {sciezka}; Start-Sleep -Milliseconds 500 }}",
        )
    )
    threading.Event().wait(1.2)
    ola.powloka("echo moje > do_watku/oli.txt")
    assert ania.pliki_z_tla() == {"zapis.txt": "1\n2\n3\n4\n5\n6\n"}
    assert ola.pliki() == {"oli.txt": "moje\n"}
    ania.zamknij()
    ola.zamknij()


def test_plik_programu_w_tle_nie_trafia_do_wyniku_drugiej_osoby():
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    ania.w_tle("sleep 1; echo tajne > do_watku/ani.txt; sleep 3")
    ola.powloka("sleep 2.5; echo moje > do_watku/oli.txt")
    assert ola.pliki() == {"oli.txt": "moje\n"}
    assert ania.pliki_z_tla() == {"ani.txt": "tajne\n"}
    ania.zamknij()
    ola.zamknij()


def test_dwa_programy_w_tle_naraz():
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    for kto, z in (("ania", ania), ("ola", ola)):
        z.w_tle(
            f"echo {kto} > do_watku/wynik.txt; echo {kto} > dane.csv; sleep 1.5; cat dane.csv >> do_watku/wynik.txt"
        )
    assert ania.pliki_z_tla() == {"wynik.txt": "ania\nania\n"}
    assert ola.pliki_z_tla() == {"wynik.txt": "ola\nola\n"}
    ania.zamknij()
    ola.zamknij()


def test_dwa_programy_w_tle_jednego_zlecenia_i_zwykle_polecenie_obok():
    z = Zlecenie()
    konce: list = []
    z.praca.w_tle = lambda polecenie, pliki, katalog: konce.append({p.name: tresc(p) for p in pliki})
    for n in ("1", "2"):
        z.w_tle(f"echo {n} > do_watku/czesc{n}.txt; sleep 1.5")
    z.powloka("echo x > do_watku/od_razu.txt")
    assert z.pliki() == {"od_razu.txt": "x\n"}
    for _ in range(300):
        if len(konce) == 2:
            break
        threading.Event().wait(0.1)
    assert sorted(konce, key=sorted) == [{"czesc1.txt": "1\n"}, {"czesc2.txt": "2\n"}]
    z.zamknij()


def test_zalacznik_jednej_osoby_nie_trafia_do_wyniku_drugiej(tmp_path):
    for kto in ("ania", "ola"):
        (tmp_path / kto).mkdir()
        (tmp_path / kto / "umowa.txt").write_text(f"tajne: {kto}\n")
    ania = Zlecenie(ANIA, tmp_path / "ania")
    ania.w_tle("sleep 1.5; cat zalaczniki/umowa.txt > do_watku/streszczenie.txt")
    ola = Zlecenie(OLA, tmp_path / "ola")
    assert "tajne: ola" in ola.powloka("cat zalaczniki/umowa.txt")
    assert ania.pliki_z_tla() == {"streszczenie.txt": "tajne: ania\n"}
    ania.zamknij()
    ola.zamknij()


def test_plik_roboczy_miedzy_krokami_nie_jest_nadpisany_przez_drugie_zlecenie():
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    ania.powloka("echo 100 > dane.csv")
    assert "brak" in ola.powloka(CZYTAJ_ALBO_BRAK.format("dane.csv"))  # Ania jeszcze pracuje
    ola.powloka("echo 999 > dane.csv")
    ania.powloka("cp dane.csv do_watku/raport.txt")
    ola.powloka("cp dane.csv do_watku/raport.txt")
    assert (ania.pliki(), ola.pliki()) == ({"raport.txt": "100\n"}, {"raport.txt": "999\n"})
    ania.zamknij()
    ola.zamknij()
    # Po obu zleceniach żadna wersja nie ginie.
    k = komputer.katalog("slack:T1")
    assert sorted(tresc(p) for p in k.glob("dane*.csv")) == ["100\n", "999\n"]


def test_to_co_zlecenie_zapisalo_zostaje_na_nastepne():
    pierwsze = Zlecenie()
    plik = po("skrypty/r.sh", "skrypty/r.ps1")
    pierwsze.powloka(f"mkdir skrypty; echo 'echo z-wczoraj' > {plik}; echo stary > do_usuniecia.txt")
    pierwsze.zamknij()
    drugie = Zlecenie(OLA)
    assert "z-wczoraj" in drugie.powloka(SKRYPT("skrypty/r"))
    zmiana = drugie.powloka(f"rm do_usuniecia.txt; echo 'echo z-dzisiaj' > {plik}")
    drugie.zamknij()
    trzecie = Zlecenie()
    assert "z-dzisiaj" in trzecie.powloka(SKRYPT("skrypty/r")), zmiana
    assert "do_usuniecia" not in trzecie.powloka("ls")
    trzecie.zamknij()


def test_program_w_tle_widzi_pliki_zlecenia_a_jego_pliki_zostaja():
    z = Zlecenie()
    z.powloka("echo 'echo policzone > suma.txt; cp suma.txt do_watku/suma.txt' > " + po("licz.sh", "licz.ps1"))
    z.w_tle(SKRYPT("licz"))
    assert z.pliki_z_tla() == {"suma.txt": "policzone\n"}
    z.zamknij()
    nastepne = Zlecenie()
    assert "policzone" in nastepne.powloka("cat suma.txt")
    nastepne.zamknij()


def test_wyslanie_pliku_z_folderu_bierze_wlasny(tmp_path):
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    for z, t in ((ania, "ania"), (ola, "ola")):
        z.powloka(f"mkdir filmy; echo {t} > filmy/klip.txt")
    wynik, blad = narzedzia.wywolaj(ania.praca, "plik_wyslij", {"plik": "filmy/klip.txt"})
    assert not blad, wynik
    assert ania.pliki() == {"klip.txt": "ania\n"}
    ania.zamknij()
    ola.zamknij()


def test_rozmowa_prywatna_nie_czyta_kopii_roboczych_zespolu():
    zespol = Zlecenie()
    zespol.powloka("echo sekret > notatka.txt")
    prywatna = komputer.katalog("slack:T1", "osoba:UOLA")
    w = komputer.powloka(
        po(
            'cat "$FOLDER_ZESPOLU"/.stanowiska/*/notatka.txt 2>/dev/null || echo zablokowane',
            "$x = cat $FOLDER_ZESPOLU/.stanowiska/*/notatka.txt -ErrorAction SilentlyContinue; "
            "if ($x) { $x } elseif (Test-Path $FOLDER_ZESPOLU) { echo zablokowane } else { echo zly-adres }",
        ),
        prywatna,
        siec=False,
    )
    assert w.wyjscie.strip() == "zablokowane"
    zespol.zamknij()


def test_program_nie_siega_do_kopii_i_folderu_poza_swoja():
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    ania.powloka("echo sekret > notatka.txt")
    w = ola.powloka(
        po(
            "cat ../*/notatka.txt 2>/dev/null || echo nie-czyta; "
            "echo x > ../../podrzut.txt 2>/dev/null || echo nie-pisze",
            "$x = cat ../*/notatka.txt -ErrorAction SilentlyContinue; if ($x) { $x } else { 'nie-' + 'czyta' }; "
            "try { [IO.File]::WriteAllText((Join-Path (Get-Location) '../../podrzut.txt'), 'x') } "
            "catch { 'nie-' + 'pisze' }",
        )
    )
    assert "sekret" not in w and "nie-czyta" in w and "nie-pisze" in w
    ania.zamknij()
    ola.zamknij()
    assert not (komputer.katalog("slack:T1") / "podrzut.txt").exists()


def test_pomocnik_widzi_pliki_robocze_zlecenia_a_jego_pliki_wracaja_do_niego():
    z = Zlecenie()
    z.powloka("echo 7 > liczby.txt")
    token, jego = narzedzia.otworz(ANIA, zapis=False, pomocnik=True)
    jego.rodzic = z.praca
    wynik, blad = narzedzia.wywolaj(
        jego, "powloka_uruchom", {"polecenie": "cp liczby.txt od_pomocnika.txt; cat liczby.txt"}
    )
    assert not blad and "7" in wynik
    narzedzia.zamknij(token)
    assert z.powloka("cat od_pomocnika.txt").endswith("7")
    assert not (komputer.katalog("slack:T1") / "od_pomocnika.txt").exists()  # zlecenie jeszcze trwa
    z.zamknij()
    assert tresc(komputer.katalog("slack:T1") / "od_pomocnika.txt") == "7\n"


def test_pliki_po_przerwaniu_restartem_wracaja_do_folderu(monkeypatch):
    stare = Zlecenie()
    stare.powloka("echo niedokonczone > brudnopis.txt")
    from openkamil import stanowiska

    monkeypatch.setattr(stanowiska, "_otwarte", set())  # nowy proces: nikt nie pamięta otwartej kopii
    nowe = Zlecenie(OLA)
    assert "niedokonczone" in nowe.powloka("cat brudnopis.txt")
    nowe.zamknij()


# --- po restarcie: zanim cokolwiek czyta folder, wracają do niego pliki przerwanej pracy ------------------------
PRYWATNA = Gdzie("wlasciciel", "slack:T1", autor="UANIA", prywatna=True)


def _restart(monkeypatch):
    from openkamil import stanowiska

    monkeypatch.setattr(stanowiska, "_otwarte", set())  # nowy proces: nikt nie pamięta otwartej kopii


def _wyslij(z, plik="raport.txt") -> tuple[str, bool]:
    wynik, blad = narzedzia.wywolaj(z.praca, "plik_wyslij", {"plik": plik})
    return (wynik if isinstance(wynik, str) else wynik[0]), blad


def _przerwane(monkeypatch, gdzie, stara=True) -> None:
    """Zlecenie zapisało nową wersję w swojej kopii i aplikacja wstała od nowa."""
    if stara:
        pierwsze = Zlecenie(gdzie)
        pierwsze.powloka("echo v0 > raport.txt")
        pierwsze.zamknij()
    Zlecenie(gdzie).powloka("echo v2 > raport.txt")
    _restart(monkeypatch)


@pytest.mark.parametrize("gdzie", [ANIA, PRYWATNA], ids=["kanal", "prywatna"])
@pytest.mark.parametrize("stara", [True, False], ids=["stara_byla", "starej_nie_bylo"])
def test_wysylka_od_razu_po_restarcie_bierze_nowa_wersje(monkeypatch, gdzie, stara):
    _przerwane(monkeypatch, gdzie, stara)
    dalej = Zlecenie(gdzie)
    wynik, blad = _wyslij(dalej)
    assert not blad, wynik
    assert dalej.pliki() == {"raport.txt": "v2\n"}
    dalej.zamknij()


def test_zmiana_innego_zlecenia_zostaje_a_przerwana_lezy_obok(monkeypatch):
    pierwsze = Zlecenie()
    pierwsze.powloka("echo v0 > raport.txt")
    pierwsze.zamknij()
    Zlecenie().powloka("echo v2 > raport.txt")
    inne = Zlecenie(OLA)
    inne.powloka("echo v3-oli > raport.txt")
    inne.zamknij()
    _restart(monkeypatch)
    dalej = Zlecenie()
    wynik, blad = _wyslij(dalej)
    assert not blad and "raport (2).txt" in wynik
    assert dalej.pliki() == {"raport.txt": "v3-oli\n"}
    assert tresc(komputer.katalog("slack:T1") / "raport (2).txt") == "v2\n"
    dalej.zamknij()


def test_kopie_zywej_pracy_i_programu_w_tle_zostaja_w_spokoju(monkeypatch):
    from openkamil import stanowiska

    pierwsze = Zlecenie()
    pierwsze.powloka("echo v0 > raport.txt")
    pierwsze.zamknij()
    zywe, w_tle = Zlecenie(OLA), Zlecenie(OLA)
    zywe.powloka("echo moje > zywe.txt")
    w_tle.w_tle("echo tlo > tlo.txt; sleep 12; cp tlo.txt do_watku/koniec.txt")
    threading.Event().wait(1)
    przerwane = Zlecenie()
    przerwane.powloka("echo v2 > raport.txt")
    klucz = narzedzia._klucz_kopii(przerwane.praca.katalog_wynikow())
    # Restart dotyczy tylko tego jednego: reszta pracy w tym procesie nadal żyje.
    monkeypatch.setattr(stanowiska, "_otwarte", {x for x in stanowiska._otwarte if x[1] != klucz})
    dalej = Zlecenie()
    wynik, blad = _wyslij(dalej)
    assert not blad and dalej.pliki() == {"raport.txt": "v2\n"}, wynik
    folder = komputer.katalog("slack:T1")
    assert not (folder / "zywe.txt").exists() and not (folder / "tlo.txt").exists()
    assert w_tle.pliki_z_tla() == {"koniec.txt": "tlo\n"}
    assert zywe.powloka("cat zywe.txt").endswith("moje")
    for z in (dalej, zywe, w_tle):
        z.zamknij()


def test_prywatna_dostaje_plik_przerwanej_pracy_z_folderu_zespolu(monkeypatch):
    _przerwane(monkeypatch, ANIA)
    dalej = Zlecenie(PRYWATNA)
    wynik, blad = _wyslij(dalej)
    assert not blad and dalej.pliki() == {"raport.txt": "v2\n"}, wynik
    dalej.zamknij()


def _ten_katalog(otwarty, folder) -> bool:
    """Czy otwarty katalog (na Macu i Linuksie deskryptor, na Windowsie `katalogi_windows.Katalog`) to ten folder."""
    if NA_WINDOWS:
        return os.path.samefile(otwarty.sciezka, folder)
    return os.path.samestat(os.fstat(otwarty), os.stat(folder))


@pytest.mark.parametrize("stara", [True, False], ids=["stara_byla", "starej_nie_bylo"])
@pytest.mark.parametrize("po_programie", [False, True], ids=["od_razu", "po_programie"])
def test_gdy_nie_da_sie_oddac_nie_wysyla_starej_i_mowi_gdzie_nowa(monkeypatch, stara, po_programie):
    from openkamil import stanowiska

    _przerwane(monkeypatch, ANIA, stara)
    przepisz = stanowiska._przepisz

    def brak_miejsca(z, nazwa, do, cel):
        if nazwa == "raport.txt" and _ten_katalog(do, komputer.katalog("slack:T1")):
            raise OSError(28, "brak miejsca")
        przepisz(z, nazwa, do, cel)

    monkeypatch.setattr(stanowiska, "_przepisz", brak_miejsca)
    dalej = Zlecenie()
    if po_programie:
        assert "nie udało się przenieść" in dalej.powloka("echo inne > inne.txt")
    wynik, blad = _wyslij(dalej)
    assert blad and "nowsza wersja" in wynik and ".stanowiska" in wynik, wynik
    assert dalej.pliki() == {}
    monkeypatch.setattr(stanowiska, "_przepisz", przepisz)
    if not po_programie:  # po programie kopia zlecenia ma starą treść, a folder już nową
        wynik, blad = _wyslij(dalej)
        assert not blad and dalej.pliki() == {"raport.txt": "v2\n"}, wynik
    dalej.zamknij()


def test_zlecenia_z_folderami_wynikow_o_tej_samej_nazwie_maja_osobne_kopie(tmp_path):
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    for kto, z in (("a", ania), ("o", ola)):
        (tmp_path / kto / "wyniki").mkdir(parents=True)
        z.praca._wyniki = tmp_path / kto / "wyniki"
    ania.powloka("echo ania > notatka.txt")
    assert "brak" in ola.powloka(CZYTAJ_ALBO_BRAK.format("notatka.txt"))
    ania.zamknij()
    ola.zamknij()


def _podmien(katalog, cel):
    """To, co może zrobić działający program: katalog odsuwa na bok i stawia w jego miejscu dowiązanie."""
    katalog.rename(katalog.with_name(f"{katalog.name}0"))
    katalog.symlink_to(cel)


def _dwie_kopie(tmp_path):
    from openkamil import stanowiska

    praca = komputer.katalog("slack:T1").resolve()
    zlecenie = stanowiska.otworz(praca, "zlecenie")
    w_tle = stanowiska.otworz(praca, "tlo", "zlecenie")
    poza = tmp_path / "poza"
    poza.mkdir()
    return stanowiska, praca, zlecenie, w_tle, poza


def test_podmiana_katalogu_tuz_przed_zapisem_nie_wyprowadza_pliku_na_zewnatrz(tmp_path, monkeypatch):
    stanowiska, praca, zlecenie, w_tle, poza = _dwie_kopie(tmp_path)
    (zlecenie / "d").mkdir()
    (w_tle / "d").mkdir()
    (w_tle / "d" / "plik").write_text("wynik")
    przepisz = stanowiska._przepisz

    def z_podmiana(*a):
        _podmien(zlecenie / "d", poza)
        przepisz(*a)

    monkeypatch.setattr(stanowiska, "_przepisz", z_podmiana)
    stanowiska.zamknij(praca, "tlo")
    assert not list(poza.iterdir())
    if NA_WINDOWS:  # otwartego katalogu nikt tam nie odsunie: podmiana się nie udaje, a plik czeka na następną próbę
        assert (w_tle / "d" / "plik").read_text() == "wynik" and not (zlecenie / "d0").exists()
        monkeypatch.setattr(stanowiska, "_przepisz", przepisz)
        stanowiska.zamknij(praca, "tlo")
        assert (zlecenie / "d" / "plik").read_text() == "wynik"
        return
    assert (zlecenie / "d0" / "plik").read_text() == "wynik"


def test_podmiana_katalogu_miedzy_sprawdzeniem_a_otwarciem_nie_wyprowadza_pliku_na_zewnatrz(tmp_path, monkeypatch):
    stanowiska, praca, zlecenie, w_tle, poza = _dwie_kopie(tmp_path)
    (zlecenie / "d").mkdir()
    (w_tle / "d").mkdir()
    (w_tle / "d" / "plik").write_text("wynik")
    mkdir, podmienione = stanowiska.os.mkdir, []

    def z_podmiana(nazwa, *a, **kw):
        if nazwa == "d" and "dir_fd" in kw and not podmienione:
            podmienione.append(True)
            _podmien(zlecenie / "d", poza)
        return mkdir(nazwa, *a, **kw)

    monkeypatch.setattr(stanowiska.os, "mkdir", z_podmiana)
    stanowiska.zamknij(praca, "tlo")
    assert podmienione and not list(poza.iterdir())
    assert w_tle.is_dir()  # nic nie ginie: nieoddany plik czeka na następną próbę
    stanowiska.zamknij(praca, "tlo")
    assert not list(poza.iterdir())
    assert (zlecenie / "d (2)" / "plik").read_text() == "wynik"


def test_podmiana_katalogu_u_zrodla_nie_wciaga_do_kopii_cudzego_pliku(tmp_path, monkeypatch):
    stanowiska, praca, zlecenie, _, poza = _dwie_kopie(tmp_path)
    (poza / "plik").write_text("sekret")
    (zlecenie / "d").mkdir()
    (zlecenie / "d" / "plik").write_text("jawne")
    drzewo, listy = stanowiska._drzewo, []

    def z_podmiana(korzen):
        wynik = drzewo(korzen)
        if "d/plik" in wynik:
            listy.append(True)
            if len(listy) == 2:  # drugi spis kopii zlecenia to spis źródła dla pomocnika
                _podmien(zlecenie / "d", poza)
        return wynik

    monkeypatch.setattr(stanowiska, "_drzewo", z_podmiana)
    pomocnik = stanowiska.otworz(praca, "pomocnik", "zlecenie")
    assert len(listy) >= 2 and "sekret" not in [tresc(p) for p in pomocnik.rglob("*") if p.is_file()]


def test_cudze_zmiany_i_usuniecia_nie_ruszaja_plikow_w_trakcie_pracy():
    pierwsze = Zlecenie()
    pierwsze.powloka("mkdir dane; echo 1 > dane/a.txt; echo 1 > dane/b.txt")
    pierwsze.zamknij()
    ania, ola = Zlecenie(ANIA), Zlecenie(OLA)
    ania.powloka("echo ok")
    zmiana = ola.powloka("rm dane/a.txt; echo 22 > dane/b.txt; echo 3 > dane/c.txt")
    ola.zamknij()
    assert ania.powloka(po("cat dane/a.txt dane/b.txt dane/c.txt", "cat dane/a.txt, dane/b.txt, dane/c.txt")).split()[
        -3:
    ] == ["1", "1", "3"], zmiana  # nowy plik przychodzi
    ania.zamknij()
    k = komputer.katalog("slack:T1") / "dane"
    assert {p.name: tresc(p) for p in k.iterdir()} == {"b.txt": "22\n", "c.txt": "3\n"}


def test_kopia_bez_spisu_jest_sprzatana():
    osierocona = komputer.katalog("slack:T1") / ".stanowiska" / "przerwane-zakladanie"
    osierocona.mkdir(parents=True)
    (osierocona / "polowa.txt").write_text("x")
    z = Zlecenie()
    z.powloka("echo ok")
    assert not osierocona.exists()
    z.zamknij()


@pytest.mark.parametrize("narzedzie", ["powloka_uruchom", "kod_uruchom"])
def test_pelny_dysk_program_nie_rusza_na_niepelnej_kopii(monkeypatch, narzedzie):
    from openkamil import stanowiska

    pierwsze = Zlecenie()
    pierwsze.powloka("echo faktura > faktury.csv")
    pierwsze.zamknij()
    monkeypatch.setattr(stanowiska, "_KLON", None)  # zwykła kopia, jak na Linuksie
    monkeypatch.setattr(stanowiska, "ZAPAS", 1 << 60)  # „wolnego miejsca jest za mało”
    drugie = Zlecenie(OLA)
    a = {"polecenie": "echo 1 > nowy.txt"} if narzedzie == "powloka_uruchom" else {"kod": "open('nowy.txt','w')"}
    wynik, blad = narzedzia.wywolaj(drugie.praca, narzedzie, a)
    assert blad and "brakuje miejsca" in wynik and "program nie ruszył" in wynik
    folder = narzedzia._folder(drugie.praca)
    assert not (folder / "nowy.txt").exists()
    assert not list((folder / stanowiska.KATALOG).glob("*"))  # niedokończona kopia nie zajmuje miejsca
    assert tresc(folder / "faktury.csv") == "faktura\n"
