"""Pliki zrobione przed przerwaniem zostają w zleceniu: „Dokończ” i ponowienie po restarcie nie robią ich od nowa."""

from types import SimpleNamespace

import pytest
from sqlalchemy import update

from openkamil import narzedzia, pliki_oddane, powtorki, przepisy, przerwanie, slad_pracy, szkice
from openkamil import wykonawca as wyk
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Szkic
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
        miejsce = Miejsce("slack", "T1", "D1", "1.1")
        w = wyk.wykonaj_tekst(
            "zrób trzy pliki",
            usluga=Usluga(tmp_path / "konto"),
            katalog_pracy=tmp_path / "praca",
            kto=kto,
            miejsce=miejsce,
            sterowanie=sterowanie,
        )
        pliki_oddane.oddane(miejsce, w.pliki, kto.split(":")[-1])  # tak jak rozmowa/obsluga.py po wysłaniu
        return w

    yield zlec
    narzedzia.ustaw_adres(None)


def zrob(p, nazwa: str, *, wynik: bool = True) -> None:
    """`wynik`: Kamil od razu wskazuje plik do odpowiedzi; bez tego plik tylko powstał."""
    f = p.katalog_wynikow() / nazwa
    f.write_text(nazwa, encoding="utf-8")
    narzedzia._oddaj(p, f)
    if wynik:
        w, blad = narzedzia.wywolaj(p, "plik_wyslij", {"plik": nazwa, "powod": "wynik"})
        assert not blad, w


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
        assert not blad and "ponow" in wynik and not p.wybor.gotowe(), "ten plik człowiek już dostał"
        wynik, blad = narzedzia.wywolaj(p, "plik_wyslij", {"plik": STARE, "ponow": True})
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


# --- „zaczynam” i „zrobione” dla działań na zewnątrz: po restarcie nic nie idzie drugi raz w ciemno -------------------


class Zgon(BaseException):
    """Program ginie w trakcie działania: nic po nim się nie wykona."""


def _z_narzedziem(monkeypatch, wykonaj, nazwa: str = "sklep_zamow", **pola) -> None:
    n = narzedzia.Narzedzie(nazwa, "Zamów w sklepie.", {"co": ("string", True, "co zamówić")}, wykonaj, **pola)
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, n])


def _rzuca(e: BaseException):
    def wykonaj(p, a):  # noqa: ARG001
        raise e

    return wykonaj


def _po_przerwaniu(kamil, sterowanie) -> str:
    prompty = []
    kamil(lambda p, prompt: prompty.append(prompt) or "Jasne.", sterowanie)
    return prompty[0]


def _proba(kamil, sterowanie, *wywolania) -> None:
    """Pierwsza próba: działania po kolei, potem program pada."""

    def pada(p, prompt):  # noqa: ARG001
        for nazwa, a in wywolania:
            narzedzia.wywolaj(p, nazwa, a)
        raise RuntimeError("aplikacja padła")

    with pytest.raises((RuntimeError, Zgon)):
        kamil(pada, sterowanie)


@pytest.mark.parametrize("sterowanie", [lambda: Sterowanie(7), z_okna], ids=["kolejka", "okno aplikacji"])
def test_dzialanie_przerwane_w_polowie_nastepna_proba_sprawdza_u_celu(kamil, monkeypatch, sterowanie):
    _z_narzedziem(monkeypatch, _rzuca(Zgon()))
    _proba(kamil, sterowanie(), ("sklep_zamow", {"co": "toner"}))
    prompt = _po_przerwaniu(kamil, sterowanie())
    assert "nie mam potwierdzenia" in prompt and "sklep_zamow: co=toner" in prompt
    assert "sprawdź stan u celu" in prompt and "już się wykonały" not in prompt


def test_dzialanie_skonczone_przed_przerwaniem_nie_ma_isc_drugi_raz(kamil, monkeypatch):
    _z_narzedziem(monkeypatch, lambda p, a: f"Zamówiono: {a['co']}.")
    _proba(kamil, Sterowanie(7), ("sklep_zamow", {"co": "toner"}))
    prompt = _po_przerwaniu(kamil, Sterowanie(7))
    assert "już się wykonały" in prompt and "sklep_zamow: co=toner -> Zamówiono: toner" in prompt
    assert "nie mam potwierdzenia" not in prompt and slady() == []


def _z_przyczyna():
    try:
        raise OSError("zerwane połączenie")
    except OSError as e:
        raise narzedzia.BladPamieci("nie udało się dokończyć") from e


@pytest.mark.parametrize(
    "wykonaj, niepewne",
    [
        (_rzuca(narzedzia.BladPamieci("nie ma takiego przycisku")), False),
        (_rzuca(narzedzia.BladDoPoprawki("zły numer")), False),
        (_rzuca(narzedzia.NieWiadomo("rozłączyło się w trakcie wysyłania")), True),
        (lambda p, a: _z_przyczyna(), True),
        (_rzuca(KeyError("x")), True),
    ],
    ids=["odmowa przed", "złe wywołanie", "nie wiadomo", "błąd spod spodu", "usterka"],
)
def test_po_bledzie_slad_zostaje_tylko_gdy_moglo_dojsc(kamil, monkeypatch, wykonaj, niepewne):
    _z_narzedziem(monkeypatch, wykonaj)
    _proba(kamil, Sterowanie(7), ("sklep_zamow", {"co": "toner"}))
    assert ("nie mam potwierdzenia" in _po_przerwaniu(kamil, Sterowanie(7))) is niepewne


def test_udana_powtorka_zamyka_niepewny_slad(kamil, monkeypatch):
    proby = iter([narzedzia.NieWiadomo("rozłączyło się"), None])

    def zamow(p, a):  # noqa: ARG001
        if e := next(proby):
            raise e
        return "Zamówiono."

    _z_narzedziem(monkeypatch, zamow)
    _proba(kamil, Sterowanie(7), ("sklep_zamow", {"co": "toner"}), ("sklep_zamow", {"co": "toner"}))
    prompt = _po_przerwaniu(kamil, Sterowanie(7))
    assert "już się wykonały" in prompt and "nie mam potwierdzenia" not in prompt


@pytest.mark.parametrize("nazwa, pola", [("sklep_czytaj", {"czyta": True}), ("postep", {})])
def test_czytanie_i_zmiany_u_siebie_nie_maja_sladu(kamil, monkeypatch, nazwa, pola):
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [n for n in narzedzia.NARZEDZIA if n.nazwa != nazwa])
    _z_narzedziem(monkeypatch, _rzuca(Zgon()), nazwa, **pola)
    _proba(kamil, Sterowanie(7), (nazwa, {"co": "toner"}))
    assert slady() == []


def test_lista_u_siebie_zna_tylko_istniejace_narzedzia():
    assert narzedzia.U_SIEBIE <= {n.nazwa for n in narzedzia.NARZEDZIA}
    assert not narzedzia.U_SIEBIE & {"przegladarka_kliknij", "przegladarka_wpisz", "kod_uruchom", "powloka_uruchom"}


def test_pomocnik_zostawia_slad_u_prowadzacego(kamil, monkeypatch):
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [n for n in narzedzia.NARZEDZIA if n.nazwa != "powloka_uruchom"])
    _z_narzedziem(monkeypatch, _rzuca(Zgon()), "powloka_uruchom")

    def pada(p, prompt):  # noqa: ARG001
        _, jego = narzedzia.otworz(p.gdzie, kto=p.kto, miejsce=p.miejsce, zapis=False, pomocnik=True)
        jego.dziennik = p.slad
        narzedzia.wywolaj(jego, "powloka_uruchom", {"co": "toner"})

    with pytest.raises(Zgon):
        kamil(pada, Sterowanie(7))
    assert "powloka_uruchom: co=toner" in _po_przerwaniu(kamil, Sterowanie(7))


def test_slad_w_przegladarce_mowi_co_i_gdzie_bez_hasla():
    strona = SimpleNamespace(
        adres="https://sklep.example/koszyk?sesja=abc",
        elementy={3: {"rola": "button", "nazwa": "Zamawiam"}, 4: {"haslo": True, "nazwa": "Hasło"}},
    )
    p = SimpleNamespace(odczyt_strony=strona)
    klik = narzedzia._po_nazwie("przegladarka_kliknij")
    opis = narzedzia._co_robi(p, klik, {"nr": 3})
    assert "Zamawiam" in opis and "sklep.example/koszyk" in opis and "sesja" not in opis
    wpisz = narzedzia._po_nazwie("przegladarka_wpisz")
    assert "tajne123" not in narzedzia._co_robi(p, wpisz, {"nr": 4, "tekst": "tajne123"})


def test_zatrzymanie_i_zmiana_miejsca_nie_gubia_dzialan(kamil):  # noqa: ARG001
    wpis = slad_pracy.zaczynam("a", "sklep_zamow", "sklep_zamow: co=toner")
    slad_pracy.przenies_zapisy("a", "b")
    assert "co=toner" in slad_pracy.odczytaj("b").dopisek()
    slad_pracy.zatrzymana("a", oddane=False)
    assert slad_pracy.odczytaj("a") is None
    assert "niepewne" in slad_pracy.zatrzymane("a").dopisek() and wpis


def test_przerwana_karta_bez_pytania_jest_w_dopisku(kamil):  # noqa: ARG001
    gdzie = narzedzia.Gdzie(autor="slack:T1:U1", prywatna=True)
    znak = powtorki.znacznik("z1", "abc")
    podglad = szkice.Podglad("Mail do Nowaka", "Treść", "")
    sz = szkice.zapisz(gdzie, "slack:T1:U1", "poczta_wyslij", znak, podglad, None)
    assert powtorki.niepewne("slack:T1:U1", "z1") == "", "czekająca karta to nie przerwane działanie"
    with sesja() as s:
        s.execute(update(Szkic).where(Szkic.id == sz.id).values(stan=szkice.ZATWIERDZONY))
    szkice.po_restarcie()
    tekst = powtorki.niepewne("slack:T1:U1", "z1")
    assert "Mail do Nowaka" in tekst and "nie wiem, czy doszły" in tekst
    assert powtorki.niepewne("slack:T1:U1", "z2") == ""


def test_odmowa_przed_dzialaniem_nie_kasuje_wczesniejszej_niepewnosci():
    """Pierwsza próba mogła wysłać. Druga dostała odmowę narzędzia, więc nadal nie wiadomo, czy tamta doszła."""
    kl = "proba-odmowa"
    slad_pracy.zaczynam(kl, "slack_napisz", "slack_napisz: tekst=raport")  # program zginął przed wynikiem
    slad_pracy.rozstrzygnij(
        kl, slad_pracy.zaczynam(kl, "slack_napisz", "slack_napisz: tekst=raport"), slad_pracy.NIEPEWNE, "brak łącza"
    )
    slad_pracy.rozstrzygnij(
        kl, slad_pracy.zaczynam(kl, "slack_napisz", "slack_napisz: tekst=raport"), slad_pracy.ODMOWA
    )
    assert [d.stan for d in slad_pracy.odczytaj(kl).dzialania] == [slad_pracy.ZACZETE, slad_pracy.NIEPEWNE]
    slad_pracy.rozstrzygnij(kl, slad_pracy.zaczynam(kl, "slack_napisz", "slack_napisz: tekst=raport"), None)
    assert slad_pracy.NIEPEWNE not in [d.stan for d in getattr(slad_pracy.odczytaj(kl), "dzialania", ())]
