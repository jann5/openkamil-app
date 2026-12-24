"""„możesz to codziennie wrzucać sam” ma objąć kanał, na który stałe zadanie i tak pisze, plik, który osoba do
niego dała, i dalszy ciąg po karcie. Inny kanał, inny plik i prawdziwa grupa ludzi zostają po staremu."""

from __future__ import annotations

import pytest

from openkamil import narzedzia, rutyny, szkice, zakres, zakres_karta, zakres_wpis, zgody
from openkamil.db import sesja
from openkamil.rutyny import pliki_zadania, warunki, zrodla_wysylki, zrodla_zalozenia
from openkamil.rutyny.zrodla_zgody import nienazwane
from tests.test_rutyny import swiat, zaloz  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil, zrob  # noqa: F401
from tests.test_wpis_na_kanal import ANIA, C, zespol  # noqa: F401
from tests.test_zakres_wpis import rozmowa, zgodz

PL = "codziennie o 23:28 wrzucaj na <#C0SOCIAL01> podsumowanie z tego pliku"
EN = "every day at 11:28 pm post a summary of this file to <#C0SOCIAL01>"
TAK_PL = "ok, możesz to codziennie wrzucać sam, bez pytania"
TAK_EN = "ok, you can post this every day on your own, without asking"
PLIK = "zamówienia grudzień.xlsx"
JEZYKI = pytest.mark.parametrize(
    ("slowa", "tak", "grupa"),
    [(PL, TAK_PL, "to codziennie wrzucać"), (EN, TAK_EN, "post this every day")],
    ids=["pl", "en"],
)


def prywatne(slowa: str, tresc: str = f"Z pliku „{PLIK}” zrób podsumowanie i wrzuć je na <#{C}>.") -> int:
    """Zadanie założone w rozmowie prywatnej: wynik idzie do osoby, a wpis na kanał Kamil robi narzędziem."""
    id_ = zaloz(rutyny.Gdzie("slack", "T1", "D1", True), nazwa="zamówienia", slowa=slowa)
    with sesja() as s:
        s.get(rutyny.Rutyna, id_).tresc = tresc
    return id_


def z_plikiem(id_: int, tmp_path) -> None:
    f = tmp_path / PLIK
    f.write_bytes(b"dane")
    pliki_zadania.zachowaj(id_, [f])


def bieg(id_: int, *skad: str, ciag: bool = False) -> narzedzia.Praca:
    p = rozmowa()
    p.rutyna, p.po_rutynie = (None, id_) if ciag else (id_, None)
    p.pochodzenie |= set(skad)
    return p


@pytest.fixture
def wpisy(zespol, monkeypatch):  # noqa: F811
    from openkamil.kanaly import slack_wpis

    lista = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda kto, kanal, tekst, po=None: lista.append(tekst) or "Wysłane.")
    monkeypatch.setitem(slack_wpis._nazwy, "C0INNY0001", "zarzad")
    return lista


def napisz(p: narzedzia.Praca, tekst: str, kanal: str = C) -> str:
    return zrob(p, "slack_napisz", kanal=f"<#{kanal}>", tekst=tekst)[0]


# --- zgoda słowami trafia w kanał zadania ------------------------------------------------------------------------------
@JEZYKI
@pytest.mark.parametrize("jak", ["grupa", "nic", "kanal"])
def test_zgoda_bez_nazwy_kanalu_obejmuje_kanal_zadania(wpisy, tmp_path, slowa, tak, grupa, jak):
    id_ = prywatne(slowa)
    z_plikiem(id_, tmp_path)
    pola = {"grupa": {"komu": (), "grupa": grupa, "zrodlo": PLIK}, "nic": {"komu": ()}, "kanal": {"komu": ("#social",)}}
    t = zgodz(rozmowa(tak), tak, id_, **pola[jak])
    z = zakres.dla_rutyny(id_)
    assert z is not None and not z.grupa and not z.zrodlo and zakres.bez_limitow(z), t
    for n in (1, 2):  # drugi dzień i drugi wpis tego samego dnia też idą same
        p = bieg(id_, f"komputer:{PLIK}")
        napisz(p, f"Zamówienia, wydanie {n}: 12 sztuk.")
        assert p.szkice == [] and len(wpisy) == n
    p = bieg(id_)
    napisz(p, "Zamówienia: 12 sztuk.", "C0INNY0001")
    assert len(wpisy) == 2 and len(p.szkice) == 1


@pytest.mark.parametrize(
    ("grupa", "ludzie"),
    [
        ("klienci, którzy nie zapłacili", True),
        ("customers who did not pay", True),
        ("ci, którzy wrzucają faktury", True),
        ("zarząd", True),
        ("to codziennie wrzucać", False),
        ("wrzucać na kanał", False),
        ("post this every day", False),
        ("it", False),
    ],
)
def test_opis_ludzi_zostaje_grupa(zespol, grupa, ludzie):  # noqa: F811
    assert (zakres_wpis.zamiast_grupy(prywatne(PL), TAK_PL, grupa, ["slack_napisz"]) == []) is ludzie


def test_mail_i_slowa_bez_zgody_nie_biora_kanalu(zespol):  # noqa: F811
    id_ = prywatne(PL)
    assert zakres_wpis.zamiast_grupy(id_, TAK_PL, "", ["poczta_wyslij"]) == []
    assert zakres_wpis.zamiast_grupy(id_, "wrzuć to jutro o 9", "", ["slack_napisz"]) == []


@pytest.mark.parametrize(
    ("slowa", "tresc"),
    [
        ("codziennie podsumuj z kanału <#C0SOCIAL01>, co ustalono", f"Podsumuj <#{C}>."),  # skąd, a nie dokąd
        ("summarise what was said in the morning from <#C0SOCIAL01>", f"Summarise <#{C}>."),
        (PL, "Podsumowanie wyślij osobie."),  # po zmianie zadanie już tam nie pisze
    ],
)
def test_kanal_ktory_nie_jest_miejscem_wpisu(zespol, slowa, tresc):  # noqa: F811
    assert zakres_wpis.miejsca(prywatne(slowa, tresc), TAK_PL) == []


# --- plik od osoby i czytanie własnego kanału --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "slowa", ["od jutra wrzucaj ten cennik na <#C0SOCIAL01> bez pytania mnie", EN + ", don't ask me"]
)
def test_plik_od_osoby_i_wlasny_kanal_nie_pytaja_o_zrodlo(wpisy, tmp_path, slowa):
    id_ = prywatne("dopisz na końcu Zapraszamy i przestaw na 23:49")
    z_plikiem(id_, tmp_path)
    zgodz(rozmowa(slowa), slowa, id_)
    p = bieg(id_, f"komputer:{PLIK}", f"komputer:{warunki._katalog() / str(id_) / PLIK}", "rozmowa:social")
    napisz(p, "Cennik: stolik 450 zł.")
    assert p.szkice == [] and wpisy == ["Cennik: stolik 450 zł."]


@pytest.mark.parametrize("zrodlo", [f"komputer:/Users/ania/Prywatne/{PLIK}", "komputer:pensje.xlsx", "rozmowa:zarzad"])
def test_inny_plik_i_inny_kanal_nadal_pytaja(wpisy, tmp_path, zrodlo):
    id_ = prywatne("dopisz na końcu Zapraszamy i przestaw na 23:49")
    z_plikiem(id_, tmp_path)
    slowa = "od jutra wrzucaj ten cennik na <#C0SOCIAL01> bez pytania mnie"
    zgodz(rozmowa(slowa), slowa, id_)
    p = bieg(id_, zrodlo)
    napisz(p, "Cennik: stolik 450 zł.")
    assert wpisy == [] and len(p.szkice) == 1


def test_plik_wziety_przez_kamila_nie_jest_od_osoby(zespol, tmp_path):  # noqa: F811
    id_ = prywatne(PL)
    f = tmp_path / PLIK
    f.write_bytes(b"dane")
    pliki_zadania.zachowaj(id_, [f], {f: frozenset({"komputer:/Users/ania/zamówienia grudzień.xlsx"})})
    assert not pliki_zadania.od_osoby(id_, f"komputer:{PLIK}")


@pytest.mark.parametrize(
    ("zalozenie", "zmiana", "zostaje"),
    [
        ("codziennie o 9 podsumuj mi nowe maile", "dopisz na końcu Zapraszamy, bez pytania", True),
        ("every day at 9 summarise my new emails for me", "add Welcome at the end, don't ask me", True),
        ("codziennie o 9 podsumuj mi nowe maile", "nie zaglądaj do poczty, weź kalendarz", False),
        ("codziennie o 9 podsumuj mi nowe maile", "już bez maili", False),
        ("every day at 9 summarise my new emails for me", "use my calendar instead", False),
        ("every day at 9 summarise my new emails for me", "don't read my email, use the calendar", False),
    ],
)
def test_zmiana_zadania_nie_gubi_zrodla_chyba_ze_osoba_je_zmienila(zespol, zalozenie, zmiana, zostaje):  # noqa: F811
    id_ = prywatne(zalozenie)
    assert zgody.dla_rutyny(id_, zgody.Slowa(ANIA, zalozenie), zgody.SLACK_DM, [ANIA]) is not None
    rutyny.zmien(id_, tresc="Nowe polecenie.", slowa=zmiana)
    assert (nienazwane({"poczta"}, zrodla_zalozenia.slowa_osoby(id_)) == set()) is zostaje


# --- dalszy ciąg po karcie ---------------------------------------------------------------------------------------------
def test_dalszy_ciag_ma_przycisk_na_cale_zadanie(wpisy):
    id_ = prywatne(PL)
    p = bieg(id_, ciag=True)
    napisz(p, "Zamówienia: 12 sztuk.")
    (sz,) = [szkice.szkic(i) for i in p.szkice]
    assert zakres_karta.CALE in [k for k, _ in sz.wybory] and zrodla_wysylki.zadanie(p) == id_
    assert szkice.zatwierdz(sz.id, ANIA, wybor=zakres_karta.CALE).ok
    for nastepny in (bieg(id_), bieg(id_, ciag=True)):
        napisz(nastepny, f"Zamówienia: {13 + len(wpisy)} sztuk.")
        assert nastepny.szkice == []
