"""Druga firma AI dostaje tylko pliki, które człowiek widział z nazwy, a pytanie bez pliku idzie bez żadnej nazwy."""

import pytest

from openkamil import narzedzia, pomocnicy, szkice, zgoda_dostawcy, zgody
from openkamil.pamiec import WLASCICIEL, Gdzie
from tests import test_grafika
from tests.test_druga_opinia import Program, szybko, zlec  # noqa: F401  (szybko: krótkie czekanie na pomocnika)
from tests.test_zgoda_dostawcy import ANIA, WATEK, ZAPAS, baza, karta  # noqa: F401  (baza: czyste karty i zgody)

PLIKI = {"umowa.txt": "czynsz 4200 zł", "place.csv": "Nowak;9100", "aneks.txt": "aneks nr 7"}


@pytest.fixture
def zalaczniki(tmp_path):
    k = tmp_path / "zalaczniki"
    k.mkdir()
    for nazwa, tresc in PLIKI.items():
        (k / nazwa).write_text(tresc)
    return k


class Zagladajacy:
    """Drugi program, który próbuje otworzyć wszystko, co się da."""

    def __init__(self):
        self.lista, self.otwarte, self.inne = "", {}, {}

    def __call__(self, p):
        self.lista = narzedzia.wywolaj(p, "plik_czytaj", {})[0]
        for n in PLIKI:
            wynik, blad = narzedzia.wywolaj(p, "plik_czytaj", {"nazwa": n})
            if not blad:
                self.otwarte[n] = wynik
        self.inne = {n.nazwa for n in narzedzia.NARZEDZIA if n.dostepne(p) and pomocnicy.niedostepne(p, n) is None}


@pytest.fixture
def zrob(tmp_path, monkeypatch, zalaczniki):
    def zrob(*wskazane, zlecenie="a1", prosba="", tekst="Ile to 12% z 3650 zł?", zapasowe=ZAPAS, konta=None, **pola):
        widzi = Zagladajacy()
        claude = Program("claude", prosba, pola=tuple({"pliki": [*w], **pola} for w in wskazane or ((),)))
        chatgpt = Program("chatgpt", zaglada=widzi)
        w = zlec(
            tmp_path, monkeypatch, konta or {"claude": claude, "chatgpt": chatgpt}, tekst,
            kto=ANIA, miejsce=WATEK, zapasowe=zapasowe, zlecenie=zlecenie, zalaczniki=zalaczniki,
            gdzie=Gdzie(WLASCICIEL, "slack:T_TEST", autor="UANIA", prywatna=True),
        )  # fmt: skip
        return w, chatgpt.zadania, widzi

    return zrob


def na_zawsze():
    return zgody.udziel(zgoda_dostawcy._dzialanie(ANIA, "chatgpt"), zgody.Przycisk(ANIA), opis="x")


def test_pytanie_bez_pliku_idzie_bez_zadnej_nazwy_i_nic_sie_nie_otworzy(zrob):
    zrob()
    assert "Żaden plik tam nie pójdzie." in karta().podglad and not any(n in karta().podglad for n in PLIKI)
    szkice.zatwierdz(karta().id, ANIA, wybor="zawsze")
    w, (zadanie,), widzi = zrob(zlecenie="a2")
    assert not any(n in zadanie.prompt or n in widzi.lista for n in PLIKI)
    assert widzi.otwarte == {} and "Nie dostałeś żadnych plików" in widzi.lista
    assert "nie dostał żadnego pliku" in w.tekst


def test_druga_firma_nie_siega_do_pamieci_poczty_dysku_ani_aplikacji(zrob):
    na_zawsze()
    _, (zadanie,), widzi = zrob()
    assert widzi.inne <= pomocnicy.DLA_OBCEGO and "plik_czytaj" in widzi.inne
    assert set(zadanie.mcp_tools) <= pomocnicy.DLA_OBCEGO
    assert not any(n.zapisuje or n.podglad for n in narzedzia.NARZEDZIA if n.nazwa in pomocnicy.DLA_OBCEGO)


def test_zgoda_na_zawsze_nie_obejmuje_pliku_a_po_kliknieciu_idzie_tylko_ten_z_karty(zrob):
    na_zawsze()
    w, wyslane, _ = zrob(["umowa.txt"])
    assert wyslane == [] and "nie obejmuje plików" in w.tekst
    assert "Pójdą też pliki: umowa.txt." in karta().podglad and "place.csv" not in karta().podglad
    szkice.zatwierdz(karta().id, ANIA, wybor="teraz")
    _, (zadanie,), widzi = zrob(["umowa.txt"])
    assert [*widzi.otwarte] == ["umowa.txt"] and "4200" in widzi.otwarte["umowa.txt"]
    assert "umowa.txt" in zadanie.prompt and "place.csv" not in zadanie.prompt and "aneks.txt" not in zadanie.prompt


def test_zgoda_na_jeden_plik_nie_jest_zgoda_na_drugi_ani_w_nastepnym_zleceniu(zrob):
    zrob(["umowa.txt"])
    szkice.zatwierdz(karta().id, ANIA, wybor="zawsze")
    assert zrob(["umowa.txt", "place.csv"])[1] == [] and "place.csv" in karta().podglad
    szkice.odrzuc(karta().id, ANIA)
    assert len(zrob(["umowa.txt"])[1]) == 1
    assert zrob(["umowa.txt"], zlecenie="b1")[1] == []


def test_cofnieta_zgoda_na_zawsze_zatrzymuje_tez_plik_z_jej_karty(zrob):
    zrob(["umowa.txt"])
    szkice.zatwierdz(karta().id, ANIA, wybor="zawsze")
    zgody.cofnij(zgody.lista(ANIA)[0].id, kto=ANIA)
    assert zrob(["umowa.txt"])[1] == []


def test_dwa_sprawdzenia_w_jednej_odpowiedzi_to_jedna_karta_ze_wszystkimi_plikami(zrob):
    w, wyslane, _ = zrob(["umowa.txt"], ["aneks.txt"])
    assert wyslane == [] and w.szkice.count(karta().id) == 1
    assert "umowa.txt, aneks.txt" in karta().podglad
    szkice.zatwierdz(karta().id, ANIA, wybor="teraz")
    _, wyslane, widzi = zrob(["umowa.txt"], ["aneks.txt"])
    assert len(wyslane) == 2 and set(widzi.otwarte) == {"umowa.txt", "aneks.txt"}


def test_prosba_slowami_wysyla_tylko_wskazany_plik_i_kamil_mowi_ktory(zrob):
    slowa = "Policz czynsz z umowy i sprawdź to też w ChatGPT"
    w, (zadanie,), widzi = zrob(["umowa.txt"], prosba="sprawdź to też w ChatGPT", tekst=slowa, dane="place.csv: Nowak")
    assert [*widzi.otwarte] == ["umowa.txt"] and "aneks.txt" not in zadanie.prompt
    assert "dostał z plików tylko: umowa.txt. Napisz człowiekowi" in w.tekst
    assert "Piszesz o place.csv, a tego nie widział" in w.tekst


def test_ta_sama_firma_widzi_wszystkie_pliki_zlecenia(zrob):
    widzi = Zagladajacy()
    claude = Program("claude", zaglada=widzi)
    w, *_ = zrob(konta={"claude": claude}, zapasowe=())
    assert set(widzi.otwarte) == set(PLIKI) and "dostał" not in w.tekst


def test_plik_ktorego_nie_ma_wraca_do_kamila(zrob):
    w, wyslane, _ = zrob(["faktura.pdf"])
    assert wyslane == [] and szkice.czekajace(ANIA) == [] and "faktura.pdf" in w.tekst


def test_obraz_czlowieka_nie_idzie_na_zapisana_zgode_bez_pytania(tmp_path, monkeypatch, zalaczniki):
    (zalaczniki / "logo.png").write_bytes(test_grafika.png())
    na_zawsze()

    def obraz(nr, **pola):
        claude = test_grafika.Program(tmp_path, {**test_grafika.POST, **pola})
        chatgpt = test_grafika.Program(tmp_path / nr, robi_obrazy=True)
        test_grafika.zlec(
            tmp_path, monkeypatch, {"claude": claude, "chatgpt": chatgpt}, kto=ANIA, miejsce=WATEK, zapasowe=ZAPAS,
            zlecenie=nr, zalaczniki=zalaczniki,
        )  # fmt: skip
        return chatgpt

    (sam_opis,) = obraz("a1").zadania
    assert not sam_opis.obrazy and not any(n in sam_opis.prompt for n in (*PLIKI, "logo.png"))
    assert obraz("a2", obrazy=["logo.png"]).zadania == [] and "logo.png" in karta().podglad
    szkice.zatwierdz(karta().id, ANIA, wybor="teraz")
    chatgpt = obraz("a2", obrazy=["logo.png"])
    assert len(chatgpt.zadania) == 1 and len(chatgpt.wzory[0]) == 1
    assert not any(n in chatgpt.zadania[0].prompt for n in PLIKI)


def test_karta_z_plikami_jest_po_angielsku_a_nazwy_plikow_bez_zmian(zrob):
    """Dwa pytania z jednej odpowiedzi to jedna karta: cała w języku osoby, z oboma plikami, i ta sama zgoda co po polsku."""
    zrob(["umowa.txt"], ["place.csv"], tekst="What is 12% of 3650 zł? Check it against the contract, please.")
    sz = karta()
    assert sz.en and sz.tytul == "Check this answer in ChatGPT too?"
    assert "These files would go too: umowa.txt, place.csv." in sz.podglad and "Pójd" not in sz.podglad
    assert "I will still ask about every file" in sz.podglad
    assert [n for _, n in sz.wybory] == ["Yes, always", "Only this time"] and sz.odmowa == "No"
    assert sz.argumenty[zgoda_dostawcy.RODZAJ] == zgoda_dostawcy.OPINIA
    assert sz.argumenty[zgoda_dostawcy.PLIKI] == ["umowa.txt", "place.csv"]
