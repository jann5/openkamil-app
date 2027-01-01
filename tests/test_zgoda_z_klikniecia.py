"""Kliknięcie „nie pytaj mnie o te wpisy” daje stałemu zadaniu zgodę albo od razu kartę zgody, bez przepisywania słów.
Liczy się tylko to, co osoba widziała, i tylko jej własne kliknięcie. Dane fikcyjne."""

from __future__ import annotations

import pytest

from openkamil import narzedzia, nastepny_krok, pytania, rutyny, szkice, zakres, zakres_wpis, zgoda_z_klikniecia, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil  # noqa: F401
from tests.test_wpis_na_kanal import ANIA, C, zespol  # noqa: F401
from tests.test_zakres_wpis import rozmowa, zgodz
from tests.test_zgoda_slowami_w_zadaniu import bieg, napisz, prywatne, wpisy  # noqa: F401

TRESC = f"Napisz na <#{C}>: „kawa gotowa”."
PYTANIE = f"Czy codzienny wpis o kawie na <#{C}> ma wychodzić bez pytania Cię o zgodę?"
WRZUCAJ = "Wrzucaj wpis o kawie bez pytania mnie o zgodę"
KROK = "Nie pytaj mnie o te wpisy"


def zadanie(slowa: str = f"codziennie o 9 napisz na <#{C}>: kawa gotowa") -> int:
    return prywatne(slowa, TRESC)


def odpowiedz(*pary: tuple[str, str], slowa: str = "", **a) -> narzedzia.Praca:
    """Praca po karcie z pytaniami: odpowiedzi są kliknięte, a osoba nic nie napisała."""
    p = rozmowa(slowa)
    p.zadanie = "\n".join([pytania.NAGLOWEK, *(f"- {q} → {o}" for q, o in pary)]) + pytania.ZLECENIE + KROK
    for k, v in a.items():
        setattr(p, k, v)
    return p


def krok(tekst: str = KROK, osoba: str = "U_ANIA") -> narzedzia.Praca:
    """Praca po kliknięciu propozycji pod gotową odpowiedzią."""
    p = rozmowa("")
    p.zadanie = tekst
    pokazane = nastepny_krok.Pokazane(osoba, "1.2", True, 0, True, nastepny_krok._odcisk(tekst))
    nastepny_krok._zapamietaj_klik(p.miejsce, pokazane)
    return p


def karty(p: narzedzia.Praca) -> list[szkice.WidokSzkicu]:
    return [x for i in p.szkice if (x := szkice.szkic(i)).narzedzie == zgoda_z_klikniecia.NAZWA]


def sam(id_: int, wpisy: list[str]) -> bool:  # noqa: F811
    ile = len(wpisy)
    p = bieg(id_)
    napisz(p, "kawa gotowa")
    return len(wpisy) == ile + 1 and p.szkice == []


# --- odpowiedź na pytanie, z której wszystko widać ----------------------------------------------------------------------
@pytest.mark.parametrize("komu", [(), (f"<#{C}>",)], ids=["bez", "kanal"])
@pytest.mark.parametrize("cytat", [WRZUCAJ, f"{PYTANIE} → {WRZUCAJ}", WRZUCAJ.lower()], ids=["sam", "calosc", "male"])
def test_odpowiedz_na_pytanie_daje_zgode_od_razu(wpisy, cytat, komu):  # noqa: F811
    id_ = zadanie()
    p = odpowiedz((PYTANIE, WRZUCAJ))
    t = zgodz(p, cytat, id_, komu=komu)
    assert "Zapisane, zgoda nr" in t and karty(p) == []
    assert zakres.dla_rutyny(id_).odbiorcy == {f"slack:T1:{C}"}
    assert sam(id_, wpisy)


def test_po_angielsku_tez(wpisy):  # noqa: F811
    id_ = zadanie(f"every day at 9 post to <#{C}>: coffee is ready")
    tak = "Post it without asking me"
    assert "Zapisane, zgoda nr" in zgodz(
        odpowiedz((f"Should the daily post on <#{C}> go out without asking?", tak)), tak, id_, komu=()
    )
    assert sam(id_, wpisy)


def test_przy_kilku_zadaniach_nazwa_albo_pora_wskazuje_to_jedno(wpisy):  # noqa: F811
    id_, inne = zadanie(), zadanie(f"codziennie o 15 napisz na <#{C}>: kawa gotowa")
    with sesja() as s:
        r = s.get(Rutyna, inne)
        r.pora = r.pora.replace('"godzina": 9', '"godzina": 15')
    p = odpowiedz((PYTANIE, WRZUCAJ))
    assert "stoi karta" in zgodz(p, WRZUCAJ, id_, komu=()) and len(karty(p)) == 1  # nie widać, o które chodzi
    pora = next(x["kiedy"] for x in rutyny.lista(ANIA) if x["id"] == id_)
    assert "9:00" in pora
    p = odpowiedz((PYTANIE.replace("wpis", "wpis o 9:00"), WRZUCAJ))
    assert "Zapisane, zgoda nr" in zgodz(p, WRZUCAJ, id_, komu=())


# --- nie wszystko widać: karta ------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "praca",
    [
        lambda: krok(),
        lambda: odpowiedz((PYTANIE, "Tak")),
        lambda: odpowiedz(("Co zmienić w tym zadaniu?", KROK)),
        lambda: odpowiedz((PYTANIE, "Wrzucaj bez pytania, ale tylko o kawie")),
    ],
    ids=["propozycja", "tak", "bez-miejsca", "warunek"],
)
def test_niejasny_zakres_pokazuje_karte_a_jej_klikniecie_daje_zgode(wpisy, praca):  # noqa: F811
    id_, p = zadanie(), praca()
    cytat = p.zadanie.split(" → ")[-1].split("\n")[0]
    t = zgodz(p, cytat, id_, komu=())
    [k] = karty(p)
    assert "stoi karta" in t and "Zgody jeszcze nie ma" in t and "Nie proś o przepisanie" in t
    assert zakres.dla_rutyny(id_) is None and not sam(id_, wpisy)
    assert "zamówienia" in k.tytul and "9:00" in k.podglad and "#social" in k.podglad and C not in k.podglad
    assert not szkice.zatwierdz(k.id, "slack:T1:U_INNY").ok and zakres.dla_rutyny(id_) is None
    w = szkice.zatwierdz(k.id, ANIA)
    assert w.ok and "bez pytania" in w.tekst, w
    assert zakres.dla_rutyny(id_).odbiorcy == {f"slack:T1:{C}"}
    assert sam(id_, wpisy)


def test_ta_sama_karta_nie_staje_dwa_razy_a_odrzucona_nic_nie_daje(wpisy):  # noqa: F811
    id_, p = zadanie(), krok()
    zgodz(p, KROK, id_, komu=())
    zgodz(p, KROK, id_, komu=(f"<#{C}>",))
    [k] = karty(p)
    szkice.odrzuc(k.id, ANIA)
    assert zakres.dla_rutyny(id_) is None and not sam(id_, wpisy)


def test_karta_po_usunieciu_zadania_nic_nie_zapisuje(wpisy):  # noqa: F811
    id_, p = zadanie(), krok()
    zgodz(p, KROK, id_, komu=())
    rutyny.usun(id_, ANIA)
    assert not szkice.zatwierdz(karty(p)[0].id, ANIA).ok
    assert zakres.dla_rutyny(id_) is None


# --- zakres nie rośnie --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("praca", [krok, lambda: odpowiedz((PYTANIE, WRZUCAJ))], ids=["propozycja", "odpowiedz"])
def test_miejsce_ktorego_nie_bylo_widac_nie_wchodzi(wpisy, praca):  # noqa: F811
    id_, p = zadanie(), praca()
    cytat = KROK if p.zadanie == KROK else WRZUCAJ
    assert "komu:" in zgodz(p, cytat, id_, komu=(f"<#{C}>", "<#C0INNY0001>"))
    assert zakres.dla_rutyny(id_) is None and karty(p) == []


@pytest.mark.parametrize(
    "praca",
    [
        lambda: odpowiedz((PYTANIE, WRZUCAJ), od_innej=True),
        lambda: odpowiedz((PYTANIE, WRZUCAJ), slowa=None, rutyna=1),
        lambda: krok(osoba="U_INNY"),
    ],
    ids=["zleca-ktos-inny", "w-uruchomieniu", "cudza-propozycja"],
)
def test_cudze_klikniecie_nic_nie_daje(wpisy, praca):  # noqa: F811
    id_, p = zadanie(), praca()
    t = zgodz(p, KROK if p.zadanie == KROK else WRZUCAJ, id_)
    assert "tych słów nie ma" in t and zakres.dla_rutyny(id_) is None and karty(p) == []


@pytest.mark.parametrize("nie", ["Nie, zawsze pytaj", "Tak, ale zawsze pytaj mnie przed wpisem", "Zmień godzinę na 8"])
def test_odpowiedz_bez_zgody_nie_daje_ani_zgody_ani_karty(wpisy, nie):  # noqa: F811
    id_, p = zadanie(), odpowiedz((PYTANIE, nie))
    t = zgodz(p, nie, id_, komu=())
    assert "nie ma w nim zgody" in t and "Nie proś jej o przepisanie" in t
    assert zakres.dla_rutyny(id_) is None and karty(p) == []


def test_pozniejsze_jednak_pytaj_wygrywa_z_kliknieciem(wpisy):  # noqa: F811
    id_, p = zadanie(), odpowiedz((PYTANIE, WRZUCAJ))
    p.slowa_na_start = p.slowa
    p.slowa = (*p.slowa, "jednak pytaj mnie przed każdym wpisem")
    assert "żeby przy takich działaniach pytać" in zgodz(p, WRZUCAJ, id_, komu=())
    p = odpowiedz((PYTANIE, WRZUCAJ), ("Na pewno?", "Od teraz pytaj mnie przed każdym wpisem"))
    assert "żeby przy takich działaniach pytać" in zgodz(p, WRZUCAJ, id_, komu=())
    assert zakres.dla_rutyny(id_) is None and karty(p) == []


def test_bez_stalego_zadania_mowi_co_dalej(wpisy):  # noqa: F811
    t = zgodz(krok(), KROK, None)
    assert "podaj stale_zadanie" in t and "wspólnej karcie" in t


@pytest.mark.parametrize(
    ("tekst", "zgoda"),
    [
        ("Nie, zawsze pytaj", False),
        ("Nie, pytaj mnie", False),
        ("Nie. Pytaj mnie za każdym razem", False),
        ("nie - dalej pytaj", False),
        ("Nie pytaj mnie", True),
        ("Nie, nie pytaj", True),
        ("Nie, nie musisz pytać", True),
    ],
)
def test_nie_z_przecinkiem_to_odmowa_a_nie_zgoda(tekst, zgoda):
    """„Nie, zawsze pytaj” było czytane jak „nie pytaj”, także gdy osoba to napisała sama."""
    z = zgody.rozpoznaj(tekst)
    assert (z is not None and z.intencja == zgody.STALA) is zgoda
    assert zakres_wpis.samodzielnie(tekst) is zgoda


def test_odpowiedz_na_pytanie_o_co_innego_daje_karte(wpisy):  # noqa: F811
    id_ = zadanie()
    p = odpowiedz((f"Jaki ma być codzienny wpis o kawie na <#{C}>?", WRZUCAJ))
    zgodz(p, WRZUCAJ, id_, komu=())
    assert len(karty(p)) == 1 and not sam(id_, wpisy)


def test_zgoda_zna_propozycje_z_dopiskiem(wpisy):  # noqa: F811
    from openkamil import polecenia

    polecenia.zaproponuj(KROK)
    p = rozmowa("dzięki")
    p.miejsce, p.aplikacja, p.zadanie = None, "a1", f"{KROK}, dzięki"
    k = zgoda_z_klikniecia._klik(p, KROK)
    assert (k.tekst, k.pytanie, k.pozniej) == (KROK, "", ("dzięki",))
    with polecenia._blokada:
        polecenia._propozycje.pop(KROK, None)
