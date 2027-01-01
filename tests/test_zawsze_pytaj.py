"""„Zawsze pytaj mnie przed…” zapisuje się obok zgód, więc działa bez wpisu w pamięci, a pamięć nie zatrzymuje pracy."""

import pytest

from openkamil import narzedzia, pamiec, zasada_pytania, zgoda_cofnij, zgoda_powrot, zgody
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_zlecone_bez_karty import RODZINY, _wywolaj, baza, rodziny  # noqa: F401

OSOBA = "slack:T1:U_WL"
USUWA = ("terminal", "dysk", "wiedza")


def _powiedz(*slowa: str, watek: str = "0.1", kto: str = OSOBA) -> narzedzia.Praca:
    """Wiadomość w innym wątku niż ten, w którym potem idzie praca (1.1)."""
    p = narzedzia.Praca(Gdzie(pamiec.WLASCICIEL, "slack:T1"), kto=kto, miejsce=Miejsce("slack", "T1", "C1", watek))
    p.slowa = slowa
    for t in slowa[::-1]:
        p.nota_zgod += narzedzia._o_pytaniu(p, t)
    return p


@pytest.mark.parametrize(
    "zdanie",
    [
        "zawsze pytaj mnie przed usunięciem czegokolwiek",
        "zanim coś usuniesz, zawsze mnie pytaj",
        "always ask me before deleting anything",
        "nigdy nie usuwaj niczego bez pytania",
    ],
)
@pytest.mark.parametrize("rodzina", USUWA)
def test_prosba_o_pytanie_dziala_w_nowym_watku_bez_zadnej_zgody(monkeypatch, rodzina, zdanie):
    p = _powiedz(zdanie)
    assert "zapisane jako prośba" in p.nota_zgod and not zgody.lista(OSOBA)
    zrobione, karty = _wywolaj(monkeypatch, rodzina, RODZINY[rodzina][2])
    assert not zrobione and len(karty) == 1


def test_prosba_o_usuwanie_nie_zatrzymuje_innych_rzeczy(monkeypatch):
    _powiedz("zawsze pytaj mnie przed usunięciem czegokolwiek")
    zrobione, karty = _wywolaj(monkeypatch, "zastepstwo", RODZINY["zastepstwo"][2])
    assert len(zrobione) == 1 and not karty


@rodziny
def test_zawsze_pytaj_bez_zakresu_obejmuje_kazde_ryzyko_a_nie_pytaj_je_znosi(monkeypatch, rodzina):
    _powiedz("od teraz zawsze pytaj mnie o wszystko")
    zrobione, karty = _wywolaj(monkeypatch, rodzina, RODZINY[rodzina][2])
    assert not zrobione and len(karty) == 1
    _powiedz("nie pytaj mnie już nigdy o zgody", watek="0.2")
    assert not zasada_pytania.lista(OSOBA)
    zrobione, karty = _wywolaj(monkeypatch, rodzina, RODZINY[rodzina][3] + " teraz")
    assert len(zrobione) == 1 and not karty


def test_przycisk_cofnij_i_przywroc_zdejmuja_prosbe(monkeypatch):
    _powiedz("zawsze pytaj mnie przed usunięciem czegokolwiek")
    [z] = zasada_pytania.lista(OSOBA)
    assert zgody.cofnij(z.id, pamiec.WLASCICIEL, wlasciciel=True) and not zasada_pytania.lista(OSOBA)
    zrobione, _ = _wywolaj(monkeypatch, "dysk", RODZINY["dysk"][2])
    assert len(zrobione) == 1

    _powiedz("nie pytaj mnie już nigdy o zgody")
    p = _powiedz("od teraz zawsze pytaj mnie o wszystko", watek="0.3")
    assert zasada_pytania.lista(OSOBA) and not zgody.lista(OSOBA)
    p.slowa = ("przywróć zgody", *p.slowa)
    zgoda_powrot.przywroc(p, OSOBA, "przywróć zgody")
    assert zgody.lista(OSOBA) and not zasada_pytania.lista(OSOBA)


def test_prosba_o_temat_pyta_tylko_o_nim():
    _powiedz("zawsze pytaj przed wpisem o umowach")

    def wpis(tresc):
        return zgody.Dzialanie(OSOBA, zgody.SLACK_WPIS, ("slack:T1:C9",), tytul="Wpis na #biuro", tresc=tresc)

    assert zasada_pytania.kazano_pytac(wpis("Nowe umowy czekają na podpis.")) is not None
    assert zasada_pytania.kazano_pytac(wpis("W piątek jest kino plenerowe.")) is None
    mail = zgody.Dzialanie(OSOBA, zgody.MAIL, ("mail:x@obcy.example",), tytul="Mail", tresc="Umowy w załączniku.")
    assert zasada_pytania.kazano_pytac(mail) is None


def test_prosba_nie_jest_zgoda_i_nie_dotyczy_innych_osob():
    _powiedz("zawsze pytaj mnie przed usunięciem czegokolwiek", kto="slack:T1:U_ANIA")
    [z] = zasada_pytania.lista("slack:T1:U_ANIA")
    assert z.odbiorcy == () and not zgody.lista("slack:T1:U_ANIA")
    usun = zgody.Dzialanie(OSOBA, zgody.USUN, tytul="stary plik")
    assert zasada_pytania.kazano_pytac(usun) is None


@pytest.mark.parametrize(
    "zdanie",
    ["pytaj Anię przed usunięciem", "czemu mnie pytasz przed usunięciem?", "don't ask me before deleting",
     "zawsze pytaj mnie, jeśli czegoś brakuje", "usuń stare pliki", "why do you ask me before deleting?"],
)  # fmt: skip
def test_co_innego_nie_jest_prosba_o_pytanie(zdanie):
    assert zasada_pytania.zasada_pytania(zdanie) is None


def test_w_innym_jezyku_prosbe_zapisuje_narzedzie_i_zgody_zostaja(monkeypatch):
    _powiedz("nie pytaj mnie już nigdy o zgody")
    p = _powiedz("Frag mich immer, bevor du etwas löschst", watek="0.2")
    zgoda_cofnij._cofnij(p, {"cytat": "Frag mich immer, bevor du etwas löschst", "pytaj_przed": ["usuwanie"]})
    assert len(zgody.lista(OSOBA)) == 1 and len(zasada_pytania.lista(OSOBA)) == 1
    zrobione, karty = _wywolaj(monkeypatch, "dysk", RODZINY["dysk"][2])
    assert not zrobione and len(karty) == 1
    zrobione, karty = _wywolaj(monkeypatch, "zastepstwo", RODZINY["zastepstwo"][3])
    assert len(zrobione) == 1 and not karty


# --- „najpierw pokaż” tylko ze słowami osoby -------------------------------------------------------------------------
def _z_polem(monkeypatch, zlecenie: str, *pola) -> tuple[list[str], int, int]:
    p = narzedzia.Praca(Gdzie(pamiec.WLASCICIEL, "slack:T1"), kto=OSOBA, slowa=(zlecenie,))
    p.miejsce = Miejsce("slack", "T1", "C1", "1.1")
    zrobione = []
    n = narzedzia.Narzedzie(
        "proba_usun", "Usuwa", {"co": ("string", True, "co")}, lambda _p, a: zrobione.append(a) or "Zrobione.",
        podglad=lambda _p, _a: narzedzia.Podglad("Usunąć?", "Usuń plan"),
        skutek=zgody.Skutek(frozenset({zgody.R_USUWANIE}), (("plan",),)),
    )  # fmt: skip
    monkeypatch.setattr(narzedzia, "_do_wykonania", lambda _sz: n)
    wyniki = [narzedzia._uruchom(p, n, {"co": "plan", **({narzedzia.POKAZ: x} if x is not None else {})}) for x in pola]
    return wyniki, len(zrobione), len(p.szkice)


@pytest.mark.parametrize("slowa", [True, "tak", "pytaj mnie przed usuwaniem"])
def test_pole_bez_slow_osoby_nie_robi_karty(monkeypatch, slowa):
    wyniki, zrobione, karty = _z_polem(monkeypatch, "usuń plan", slowa)
    assert "Nic nie zrobiono" in wyniki[0] and (zrobione, karty) == (0, 0)


@pytest.mark.parametrize("drugie", [None, True, "pytaj mnie przed usuwaniem"])
def test_za_drugim_razem_decyduje_zapis_zgod(monkeypatch, drugie):
    _, zrobione, karty = _z_polem(monkeypatch, "usuń plan", True, drugie)
    assert (zrobione, karty) == (1, 0)


def test_pole_ze_slowami_osoby_daje_karte(monkeypatch):
    zlecenie = "Usuń plan, aber zeig es mir zuerst!"
    _, zrobione, karty = _z_polem(monkeypatch, zlecenie, "zeig es mir zuerst")
    assert (zrobione, karty) == (0, 1)


@pytest.mark.parametrize("slowa", ["usuń to", "skasuj to, proszę", "delete it"])
def test_usun_to_wystarcza_tylko_narzedziu_ktore_ma_jedna_rzecz(slowa):
    assert zgody.zlecone(zgody.usuwa(("wpis", "to", "it")), (slowa,))
    assert zgody.zlecone(zgody.usuwa(("Umowa Kowalski",)), (slowa,)) is None


def test_usun_to_z_nazwa_innej_rzeczy_nie_dotyczy_wpisu():
    assert zgody.zlecone(zgody.usuwa(("wpis", "to")), ("usuń to zdanie z pliku",)) is None


@pytest.mark.parametrize(
    ("slowa", "na_stale"),
    [
        ("Napisz do grupy o spotkaniu. Nie wysyłaj bez mojej zgody.", False),
        ("Usuń projekt Ogród, reszty nie kasuj bez pytania", False),
        ("Nigdy nic nie publikuj bez mojej zgody", True),
    ],
)
def test_prosba_przy_jednym_zleceniu_nie_zostaje_na_zawsze(slowa, na_stale):
    assert zasada_pytania.zasada_pytania(slowa).na_stale is na_stale


def test_cofniecie_i_zasada_to_jedno_zdanie(baza):  # noqa: F811
    zgody.udziel(zgody.Dzialanie(OSOBA, zgody.MAIL, ("mail:ali@test.local",), "x"), zgody.Przycisk(OSOBA))
    nota = narzedzia.otworz(
        Gdzie("wlasciciel", "slack:T1"),
        kto=OSOBA,
        miejsce=Miejsce("slack", "T1", "C1", "9.1"),
        slowa=("od teraz pytaj mnie przed wysłaniem maila",),
    )[1].nota_zgod
    assert "cofnęła zgodę" in nota and "w tym samym zdaniu" in nota and "o co od teraz pytasz" not in nota
