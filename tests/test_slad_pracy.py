"""Pliki zrobione przed przerwaniem zostają w zleceniu: „Dokończ” i ponowienie po restarcie nie robią ich od nowa."""

from types import SimpleNamespace

import pytest

from openkamil import narzedzia, przepisy, przerwanie, slad_pracy
from openkamil import wykonawca as wyk
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.rozmowa.model import Miejsce
from openkamil.sterowanie import Sterowanie


class Usluga:
    lokalnie = True

    def __init__(self, katalog):
        self.konto = SimpleNamespace(root=katalog)

    def konto_do_pracy(self, dostawca, konto):  # noqa: ARG002
        return "claude", SimpleNamespace(obsluguje_system=True), self.konto

    def konto_dziala(self, _konto):
        pass

    def zapewnij_pelny_program(self, dostawca):  # noqa: ARG002
        return None

    def zalecane(self, dostawca, konto):  # noqa: ARG002
        return None, None

    def ustawienia_pracy(self, dostawca, konto, model, wysilek):  # noqa: ARG002
        return model, wysilek


@pytest.fixture
def kamil(monkeypatch, tmp_path):
    """Zlecenie na niby: `praca(p, prompt)` gra model i dostaje sesję narzędzi tego zlecenia."""
    migruj()
    narzedzia.ustaw_adres("http://127.0.0.1:1")
    monkeypatch.setattr(wyk.uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(wyk, "potrzebny_przeglad", lambda *a: False)
    monkeypatch.setattr(wyk.pamiec_wyciaganie, "warto", lambda *a: False)
    monkeypatch.setattr(wyk, "odnowa_limitu", lambda *a: None)

    def zlec(praca, sterowanie, kto="slack:T1:U1"):
        def przebieg(ad, acct, req, dostawca):  # noqa: ARG001
            w = praca(narzedzia._praca(req.mcp_token), req.prompt)
            return w if isinstance(w, wyk.Przebieg) else wyk.Przebieg([w], uzyl=True, sesja="s1")

        monkeypatch.setattr(wyk, "_przebieg", przebieg)
        return wyk.wykonaj_tekst(
            "zrób trzy pliki",
            usluga=Usluga(tmp_path / "konto"),
            katalog_pracy=tmp_path / "praca",
            kto=kto,
            miejsce=Miejsce("slack", "T1", "D1", "1.1"),
            sterowanie=sterowanie,
        )

    yield zlec
    narzedzia.ustaw_adres(None)


def zrob(p, nazwa: str) -> None:
    f = p.katalog_wynikow() / nazwa
    f.write_text(nazwa, encoding="utf-8")
    narzedzia._oddaj(p, f)


def pada_po_pierwszym(p, prompt):  # noqa: ARG001
    zrob(p, "krok-1.txt")
    raise RuntimeError("aplikacja padła")


def slady() -> list:
    k = ustawienia().katalog_danych / slad_pracy.KATALOG
    return list(k.iterdir()) if k.is_dir() else []


def z_okna() -> Sterowanie:
    st = Sterowanie()
    st.slad = "aplikacja|abc"
    return st


def z_telefonu() -> Sterowanie:
    """Tak samo jak telefon.py: na serwerze zespołu klucz to numer rozmowy tego telefonu."""
    st = Sterowanie()
    st.slad = "telefon-u1-abc"
    return st


@pytest.mark.parametrize("sterowanie", [lambda: Sterowanie(7), z_okna], ids=["kolejka", "okno aplikacji"])
def test_druga_proba_widzi_gotowe_pliki_i_oddaje_je_razem(kamil, sterowanie):
    with pytest.raises(RuntimeError):
        kamil(pada_po_pierwszym, sterowanie())
    assert len(slady()) == 1

    def dokancza(p, prompt):
        assert "krok-1.txt" in prompt and "nie twórz ich od nowa" in prompt
        assert (p.katalogi()[-1] / "krok-1.txt").read_text(encoding="utf-8") == "krok-1.txt"
        zrob(p, "krok-2.txt")
        return "Gotowe."

    w = kamil(dokancza, sterowanie())
    assert w.ok and [p.name for p in w.pliki] == ["krok-1.txt", "krok-2.txt"]
    assert slady() == []

    # Zwykła następna wiadomość zaczyna z czystym folderem.
    def nastepne(p, prompt):
        assert "krok-1.txt" not in prompt and p.katalogi() == [] and p.pliki == []
        return "Jasne."

    assert kamil(nastepne, sterowanie()).pliki == ()


def test_pliki_oddane_przy_bledzie_nie_wracaja_drugi_raz(kamil):
    def limit(p, prompt):  # noqa: ARG001
        zrob(p, "krok-1.txt")
        return wyk.Przebieg([], blad="rate_limit", uzyl=True)

    w = kamil(limit, Sterowanie(7))
    assert not w.ok and [p.name for p in w.pliki] == ["krok-1.txt"]

    def dokancza(p, prompt):
        assert "krok-1.txt" in prompt and slad_pracy.ODDANE in prompt
        zrob(p, "krok-2.txt")
        return "Gotowe."

    assert [p.name for p in kamil(dokancza, Sterowanie(7)).pliki] == ["krok-2.txt"]


def test_limit_na_starcie_drugiej_proby_dalej_odklada_zlecenie(kamil):
    with pytest.raises(RuntimeError):
        kamil(pada_po_pierwszym, Sterowanie(7))
    w = kamil(lambda p, prompt: wyk.Przebieg([], blad="rate_limit"), Sterowanie(7))
    # Gotowy plik z pierwszej próby dochodzi od razu, nie dopiero po odnowieniu limitu, i tylko raz.
    assert w.przerwanie.powod == przerwanie.LIMIT and [p.name for p in w.pliki] == ["krok-1.txt"]
    assert "Już masz: krok-1.txt." in w.tekst and "Nie zacząłem" not in w.tekst
    assert kamil(lambda p, prompt: "Gotowe.", Sterowanie(7)).pliki == ()


def test_cudze_zlecenie_z_tym_samym_numerem_nie_widzi_plikow(kamil):
    with pytest.raises(RuntimeError):
        kamil(pada_po_pierwszym, Sterowanie(7))

    def inna(p, prompt):
        assert "krok-1.txt" not in prompt and p.katalogi() == []
        return "Jasne."

    assert kamil(inna, Sterowanie(7), kto="slack:T1:U2").pliki == ()


def test_uszkodzony_slad_nie_zatrzymuje_pracy(kamil):
    with pytest.raises(RuntimeError):
        kamil(pada_po_pierwszym, Sterowanie(7))
    slady()[0].write_text("{", encoding="utf-8")
    assert kamil(lambda p, prompt: "Gotowe.", Sterowanie(7)).ok


def reklamacje(p) -> list[str]:
    from openkamil import listy

    w = listy.znajdz(p.gdzie, p.miejsce, "Reklamacje")
    return [str(x[0]) for x in listy.zapytaj(w, 'SELECT "Klient" FROM lista ORDER BY "_wiersz"').wiersze]


def dopisz(p, klient: str) -> str:
    wynik, blad = narzedzia.wywolaj(p, "lista_zapisz", {"lista": "Reklamacje", "wiersze": [{"Klient": klient}]})
    assert not blad, wynik
    return wynik


@pytest.mark.parametrize("sterowanie", [lambda: Sterowanie(7), z_okna], ids=["kolejka", "okno aplikacji"])
def test_zapis_bez_karty_nie_powtarza_sie_po_przerwaniu(kamil, sterowanie):
    """Lista, przypomnienie albo dane firmy nie mają karty, więc bez śladu „Dokończ” zapisywało je drugi raz."""

    def pada(p, prompt):  # noqa: ARG001
        wynik, blad = narzedzia.wywolaj(p, "lista_zaloz", {"nazwa": "Reklamacje", "kolumny": [{"nazwa": "Klient"}]})
        assert not blad, wynik
        dopisz(p, "Nowak")
        raise RuntimeError("aplikacja padła")

    with pytest.raises(RuntimeError):
        kamil(pada, sterowanie())

    def dokancza(p, prompt):
        assert "to już jest zapisane" in prompt and "Lista założona" in prompt and "(lista_zapisz, " in prompt
        assert "folderze wyników" not in prompt, "plików nie było"
        assert "To jest już zapisane" in dopisz(p, "Nowak") and reklamacje(p) == ["Nowak"]
        assert "To jest już zapisane" not in dopisz(p, "Kowal"), "inny wiersz to reszta pracy"
        dopisz(p, "Nowak")  # drugi raz z rzędu: świadomie
        assert reklamacje(p) == ["Nowak", "Kowal", "Nowak"]
        return "Gotowe."

    assert kamil(dokancza, sterowanie()).ok and slady() == []

    def nastepne(p, prompt):
        assert "to już jest zapisane" not in prompt
        assert "To jest już zapisane" not in dopisz(p, "Nowak"), "nowa wiadomość to nowe zlecenie"
        return "Jasne."

    assert kamil(nastepne, sterowanie()).ok


def test_przerwana_praca_mowi_czlowiekowi_co_zapisala(kamil):
    def limit(p, prompt):  # noqa: ARG001
        zrob(p, "krok-1.txt")
        narzedzia.wywolaj(p, "lista_zaloz", {"nazwa": "Reklamacje", "kolumny": [{"nazwa": "Klient"}]})
        dopisz(p, "Nowak")
        return wyk.Przebieg([], blad="rate_limit", uzyl=True)

    w = kamil(limit, Sterowanie(7))
    assert "Już zrobione: Lista założona" in w.tekst and len(w.przerwanie.dzialania) == 2
    assert "nie powtarzaj ich" in w.przerwanie.nota()
    # Oddanie pliku nie gubi zapisów, a próba, która nawet nie ruszyła, dalej o nich mówi.
    w = kamil(lambda p, prompt: wyk.Przebieg([], blad="rate_limit"), Sterowanie(7))
    assert len(w.przerwanie.dzialania) == 2 and "Nie zacząłem" not in w.tekst


# --- „Zatrzymaj” w oknie i na telefonie: klucz to cała rozmowa, więc następna wiadomość bywa o czymś innym --------------
OKNA = pytest.mark.parametrize("sterowanie", [z_okna, z_telefonu], ids=["okno aplikacji", "telefon"])
STARE = "oferta-stara.txt"


def zatrzymana_praca(kamil, st: Sterowanie, klient: str = "Nowak", plik: str = STARE) -> None:
    """Zrobiła plik i dopisała klienta do listy, a potem człowiek kliknął „Zatrzymaj”."""

    def praca(p, prompt):  # noqa: ARG001
        zrob(p, plik)
        narzedzia.wywolaj(p, "lista_zaloz", {"nazwa": "Reklamacje", "kolumny": [{"nazwa": "Klient"}]})
        dopisz(p, klient)
        st.zatrzymaj()
        return "Nie zdążyłem."

    assert kamil(praca, st).tekst == wyk.ZATRZYMANE


@OKNA
def test_po_zatrzymaj_inna_prosba_idzie_od_czysta(kamil, sterowanie):
    zatrzymana_praca(kamil, sterowanie())

    def inna(p, prompt):
        # Nic nie każe używać resztek ani „podać całości”: model wie, że człowiek to zatrzymał, i ma je zostawić.
        for zdanie in ("poprzednia próba tego zlecenia", "to już jest zapisane", "nie twórz ich od nowa"):
            assert zdanie not in prompt
        assert "człowiek sam zatrzymał" in prompt and "Gdy prosi o coś innego, zrób tylko to, o co prosi" in prompt
        assert STARE not in przepisy.dopisek(p), "to nie jest prośba o poprawkę tamtego pliku"
        assert p.pliki == [] and not (p.katalog_wynikow() / STARE).exists(), "nowa prośba ma swój pusty folder"
        zrob(p, "nowe.txt")
        dopisz(p, "Kowal")
        return "Nowe gotowe."

    w = kamil(inna, sterowanie())
    assert w.ok and [x.name for x in w.pliki] == ["nowe.txt"]
    assert slady() == [], "udana odpowiedź o czymś innym też kończy ślad"

    def trzecia(p, prompt):
        assert STARE not in prompt and "zatrzymał" not in prompt
        assert "zapisała już" not in dopisz(p, "Nowak")
        return "Jasne."

    assert kamil(trzecia, sterowanie()).ok


@OKNA
def test_po_zatrzymaj_prosba_o_dokonczenie_korzysta_z_gotowego(kamil, sterowanie):
    zatrzymana_praca(kamil, sterowanie())

    def dokancza(p, prompt):
        assert f"człowiek je już dostał: {STARE}" in prompt and "(lista_zapisz, " in prompt
        tresc, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": STARE})
        assert not blad and STARE in tresc, tresc
        assert "człowiek potem zatrzymał" in dopisz(p, "Nowak") and reklamacje(p) == ["Nowak"]
        wynik, blad = narzedzia.wywolaj(p, "plik_wyslij", {"plik": STARE})
        assert not blad, wynik
        zrob(p, "reszta.txt")
        return "Całość gotowa."

    w = kamil(dokancza, sterowanie())
    assert w.ok and sorted(x.name for x in w.pliki) == [STARE, "reszta.txt"] and slady() == []


def test_ten_sam_wpis_w_nowej_sprawie_da_sie_zrobic(kamil):
    zatrzymana_praca(kamil, z_okna())

    def inna(p, prompt):  # noqa: ARG001
        assert "wywołaj narzędzie ponownie" in dopisz(p, "Nowak")
        dopisz(p, "Nowak")
        assert reklamacje(p) == ["Nowak", "Nowak"]
        return "Dopisane."

    assert kamil(inna, z_okna()).ok


def test_limit_w_nowej_prosbie_nie_miesza_jej_z_zatrzymana(kamil):
    """„Zatrzymaj”, inna prośba, limit, „Dokończ”: swoje rzeczy wracają jak zwykle, a zatrzymane dalej leżą osobno."""
    zatrzymana_praca(kamil, z_okna())

    def limit(p, prompt):  # noqa: ARG001
        zrob(p, "krok-1.txt")
        dopisz(p, "Kowal")
        return wyk.Przebieg([], blad="rate_limit", uzyl=True)

    w = kamil(limit, z_okna())
    assert [x.name for x in w.pliki] == ["krok-1.txt"] and "Reklamacje" in w.przerwanie.dzialania[0]
    assert len(w.przerwanie.dzialania) == 1 and STARE not in w.tekst, "człowiek czyta tylko o tej prośbie"

    def dokancza(p, prompt):
        swoje, zatrzymane = prompt.split("człowiek sam zatrzymał")
        swoje = swoje.split("[OpenKamil: poprzednia próba", 1)[1]
        assert "krok-1.txt" in swoje and "to już jest zapisane" in swoje and STARE not in swoje
        assert STARE in zatrzymane and "krok-1.txt" not in zatrzymane
        assert "To jest już zapisane" in dopisz(p, "Kowal") and "człowiek potem zatrzymał" in dopisz(p, "Nowak")
        return "Gotowe."

    assert kamil(dokancza, z_okna()).ok and slady() == []


def test_zatrzymane_dwa_razy_pamieta_obie_prace(kamil):
    zatrzymana_praca(kamil, z_okna())
    zatrzymana_praca(kamil, z_okna(), "Kowal", "umowa.txt")
    for _ in range(slad_pracy.MAX_ZATRZYMANYCH):  # „Zatrzymaj”, zanim coś powstało, nie wypycha wcześniejszych
        st = z_okna()
        kamil(lambda p, prompt, st=st: (p.katalog_wynikow(), st.zatrzymaj()) and "", st)

    def dokancza(p, prompt):
        assert STARE in prompt and "umowa.txt" in prompt and prompt.count("(lista_zapisz, ") == 2
        return "Gotowe."

    assert kamil(dokancza, z_okna()).ok and slady() == []


def test_zatrzymany_plik_ktorego_czlowiek_nie_dostal(kamil):
    """Aplikacja padła po zrobieniu pliku, a dokańczanie człowiek zatrzymał, zanim cokolwiek do niego doszło."""
    with pytest.raises(RuntimeError):
        kamil(pada_po_pierwszym, z_okna())
    slad_pracy.zatrzymana(z_okna().slad, oddane=False)

    def inna(p, prompt):
        assert "jeszcze nie dostał (oddasz przez plik_wyslij): krok-1.txt" in prompt
        return "Jasne."

    assert kamil(inna, z_okna()).pliki == ()  # nic nie dochodzi samo do odpowiedzi w innej sprawie


def test_zatrzymane_zanim_cos_powstalo_nie_zostawia_sladu(kamil):
    st = z_okna()
    kamil(lambda p, prompt: st.zatrzymaj() or "", st)
    assert slady() == []


def test_zatrzymane_w_kolejce_wznawia_sie_jak_dotad(kamil):
    st = Sterowanie(7)
    zatrzymana_praca(kamil, st)

    def wznawia(p, prompt):
        assert "poprzednia próba tego zlecenia" in prompt and "to już jest zapisane" in prompt
        assert "człowiek sam zatrzymał" not in prompt and (p.katalog_wynikow() / STARE).is_file()
        return "Gotowe."

    assert kamil(wznawia, Sterowanie(7)).ok and slady() == []
