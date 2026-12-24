"""Zakres zapisu w rozmowie jeden na jeden z Kamilem (aplikacja, telefon, wiadomość prywatna w Slacku).

Uwagi o stylu zostają u osoby. Fakty o kliencie albo firmie mogą iść do zespołu, ale Kamil mówi to wprost, a pod
odpowiedzią w aplikacji są „Cofnij” i „Tylko dla mnie”.
"""

import pytest

from openkamil import narzedzia, pamiec
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie

APLIKACJA = Gdzie(autor="Ja", prywatna=True)
KOLEGA_Z_ZESPOLU = Gdzie("slack:T1:UOLA", "slack:T1")


@pytest.fixture(autouse=True)
def baza():
    migruj()


@pytest.fixture
def praca():
    def otworz(slowa=()):
        token, p = narzedzia.otworz(APLIKACJA, slowa=slowa)
        otwarte.append(token)
        return p

    otwarte: list[str] = []
    yield otworz
    for t in otwarte:
        narzedzia.zamknij(t)


def test_dotyczy_firmy_tylko_fakt_z_encja_klienta_albo_firmy():
    assert pamiec.dotyczy_firmy("fakt", ["klient: Hurtownia Demo"])
    assert pamiec.dotyczy_firmy("ustalenie", ["Kontrahent: Acme"])
    assert pamiec.dotyczy_firmy("fakt", ["firma: Demo sp. z o.o."])
    assert not pamiec.dotyczy_firmy("preferencja", ["klient: Hurtownia Demo"])
    assert not pamiec.dotyczy_firmy("fakt", ["osoba: Ola"])
    assert not pamiec.dotyczy_firmy("fakt", [])


def test_styl_z_prywatnej_rozmowy_zostaje_u_osoby():
    zakres, uwaga = pamiec.zakres_zapisu(APLIKACJA, "zespol", ["ma być krócej"])
    assert zakres == "osoba" and "tylko dla Ciebie" in uwaga


def test_fakt_o_kliencie_idzie_do_zespolu_i_kamil_mowi_to_wprost():
    zakres, uwaga = pamiec.zakres_zapisu(
        APLIKACJA, "zespol", ["Zapamiętaj, że klient Hurtownia Demo płaci 14 dni po terminie"], o_firmie=True
    )
    assert zakres == "zespol"
    assert "całego zespołu" in uwaga and "tylko dla mnie" in uwaga and "cofnij" in uwaga


def test_slowa_o_zespole_dalej_daja_zespol():
    assert pamiec.zakres_zapisu(APLIKACJA, "zespol", ["zapamiętaj to dla całego zespołu"])[0] == "zespol"


def test_narzedzie_zapisu_stylu_i_klienta_w_aplikacji(praca):
    p = praca(["Zapamiętaj, że klient Hurtownia Demo płaci 14 dni po terminie. I odpowiadaj krócej."])
    styl, blad = narzedzia.wywolaj(
        p, "pamiec_zapisz", {"tekst": "Odpowiedzi mają być krótsze", "rodzaj": "preferencja"}
    )
    assert not blad and "tylko dla Ciebie" in styl
    klient, blad = narzedzia.wywolaj(
        p,
        "pamiec_zapisz",
        {
            "tekst": "Hurtownia Demo płaci 14 dni po terminie",
            "encje": ["klient: Hurtownia Demo"],
            "temat": "płatności Hurtownia Demo",
        },
    )
    assert not blad and "całego zespołu" in klient
    zapisane = pamiec.fakty_o_numerach(APLIKACJA, p.zapamietane)
    assert [(f.tekst, f.zakres) for f in zapisane] == [
        ("Odpowiedzi mają być krótsze", "osoba"),
        ("Hurtownia Demo płaci 14 dni po terminie", "zespol"),
    ]


def test_procedura_z_prywatnej_rozmowy_nie_jest_zasada_zespolu(praca):
    p = praca(["ma być krócej, zawsze tak rób"])
    wynik, blad = narzedzia.wywolaj(
        p, "procedura_zapisz", {"nazwa": "odpowiedzi", "tresc": "Pisz krótko, do 3 zdań.", "opis": "każda odpowiedź"}
    )
    assert not blad and "tylko dla Ciebie" in wynik
    [proc] = pamiec.procedury(APLIKACJA)
    assert proc.zakres == "osoba"
    p2 = praca(["to ma być procedura dla całego zespołu"])
    wynik, blad = narzedzia.wywolaj(
        p2, "procedura_zapisz", {"nazwa": "oferta", "tresc": "Oferta zawsze w PDF.", "opis": "oferty"}
    )
    assert not blad
    assert {x.nazwa: x.zakres for x in pamiec.procedury(APLIKACJA)}["oferta"] == "zespol"


def test_tylko_dla_mnie_na_slowa_osoby():
    f = pamiec.zapisz_fakt(APLIKACJA, "Hurtownia Demo płaci 14 dni po terminie", zakres="zespol")
    with pytest.raises(BladPamieci):
        pamiec.tylko_dla_mnie(APLIKACJA, f.id, ["dzięki"])
    assert "tylko Ty" in pamiec.tylko_dla_mnie(APLIKACJA, f.id, ["to zostaw tylko dla mnie"])
    assert [x.zakres for x in pamiec.fakty_o_numerach(APLIKACJA, [f.id])] == ["osoba"]
    pamiec.cofnij_fakt(APLIKACJA, f.id)  # i da się to cofnąć
    assert [x.zakres for x in pamiec.fakty_o_numerach(APLIKACJA, [f.id])] == ["zespol"]


def _z_katalogu(p, nazwa, argumenty):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": argumenty})


def test_narzedzie_tylko_dla_mnie(praca):
    f = pamiec.zapisz_fakt(APLIKACJA, "Hurtownia Demo płaci 14 dni po terminie", zakres="zespol")
    _, blad = _z_katalogu(praca(["ok"]), "pamiec_tylko_dla_mnie", {"id": f.id})
    assert blad
    wynik, blad = _z_katalogu(praca(["nie dla zespołu, tylko dla mnie"]), "pamiec_tylko_dla_mnie", {"id": f.id})
    assert not blad and "tylko Ty" in wynik


@pytest.mark.parametrize("slowa", ["Nie mów o tym nikomu z biura", "keep that between us please"])
def test_tylko_dla_mnie_innymi_slowami_osoby(praca, slowa):
    f = pamiec.zapisz_fakt(APLIKACJA, "Hurtownia Demo płaci 14 dni po terminie", zakres="zespol")
    a = {"id": f.id, "prosba": slowa}
    wynik, blad = _z_katalogu(praca(["co wiesz o hurtowni?"]), "pamiec_tylko_dla_mnie", a)  # tych słów nie napisała
    assert blad and "pola prosba" in wynik
    wynik, blad = _z_katalogu(praca([slowa]), "pamiec_tylko_dla_mnie", a)
    assert not blad and "tylko Ty" in wynik


def test_fakty_o_numerach_pomija_cudze_i_zapomniane():
    moj = pamiec.zapisz_fakt(APLIKACJA, "Wolę krótkie odpowiedzi", zakres="osoba")
    cudzy = pamiec.zapisz_fakt(KOLEGA_Z_ZESPOLU, "Ola woli długie maile", zakres="osoba")
    stary = pamiec.zapisz_fakt(APLIKACJA, "Stary adres faktur", zakres="osoba")
    pamiec.zmien_fakt(APLIKACJA, stary.id, "")
    assert [f.id for f in pamiec.fakty_o_numerach(APLIKACJA, [cudzy.id, stary.id, moj.id, moj.id])] == [moj.id]


def test_odpowiedz_aplikacji_niesie_zapamietane_fakty():
    from openkamil.ai.api import _pamiec_api

    styl = pamiec.zapisz_fakt(APLIKACJA, "Odpowiedzi mają być krótsze", zakres="osoba")
    klient = pamiec.zapisz_fakt(APLIKACJA, "Hurtownia Demo płaci 14 dni po terminie", zakres="zespol")
    assert [(x.id, x.zakres) for x in _pamiec_api([styl.id, klient.id])] == [(styl.id, "osoba"), (klient.id, "zespol")]
    assert _pamiec_api(()) == []


def test_notatki_bez_prosby_o_zapamietanie_zostaja_u_osoby(praca):
    """„Zrób z notatek listę zadań” to nie prośba o wpis do wiedzy zespołu, nawet gdy w notatkach są klienci."""
    ustalenie = {
        "tekst": "Kasia przygotuje ofertę dla Hurtowni Demo do 28.12.2026",
        "rodzaj": "ustalenie",
        "encje": ["klient: Hurtownia Demo"],
    }
    wynik, blad = narzedzia.wywolaj(
        praca(["zrób z tych notatek listę zadań kto co do kiedy"]), "pamiec_zapisz", ustalenie
    )
    assert not blad and "tylko dla Ciebie" in wynik
    assert [f.zakres for f in pamiec.fakty(APLIKACJA)] == ["osoba"]


@pytest.mark.parametrize(
    "slowa", ["pamiętaj, że Demo płaci w 14 dni", "od teraz Demo płaci w 14 dni", "dopisz to do pamięci"]
)
def test_prosba_o_zapamietanie_daje_fakt_o_firmie_zespolowi(slowa):
    assert pamiec.zakres_zapisu(APLIKACJA, "zespol", [slowa], o_firmie=True)[0] == "zespol"


def test_to_co_wie_zespol_nie_zapisuje_sie_drugi_raz_u_osoby(praca):
    temat = "studio / stawka za koparkę"
    f = pamiec.zapisz_fakt(APLIKACJA, "Godzina koparki kosztuje 180 zł (nie podano, czy netto).", temat=temat)
    drugi = pamiec.zapisz_fakt(APLIKACJA, "Godzina koparki kosztuje 180 zł (z wiadomości).", "osoba", temat=temat)
    assert drugi.duplikat and drugi.id == f.id
    assert len(pamiec.historia_faktu(APLIKACJA, f.id)["zrodla"]) == 1  # cytat z rozmowy prywatnej nie idzie do zespołu
    wynik, blad = narzedzia.wywolaj(
        praca(["ok"]), "pamiec_zapisz", {"tekst": "Godzina koparki kosztuje 180 zł", "temat": temat, "zakres": "osoba"}
    )
    assert not blad and "wspólnej wiedzy" in wynik and "tylko dla Ciebie" not in wynik
    inna = pamiec.zapisz_fakt(APLIKACJA, "Godzina koparki kosztuje 200 zł", "osoba", temat=temat)
    preferencja = pamiec.zapisz_fakt(APLIKACJA, "Godzina koparki kosztuje 180 zł", "osoba", rodzaj="preferencja")
    assert not inna.duplikat and not preferencja.duplikat


def test_osobisty_fakt_nie_blokuje_zapisu_dla_zespolu():
    pamiec.zapisz_fakt(APLIKACJA, "Biuro jest czynne do 17", "osoba")
    assert not pamiec.zapisz_fakt(APLIKACJA, "Biuro jest czynne do 17").duplikat


NOTATKI = """Spotkanie 21.12, Hurtownia Demo
- od teraz Hurtownia Demo płaci w 14 dni
- Kasia zawsze wysyła ofertę w piątek, pamiętać o rabacie
- Ola przygotuje prezentację dla całego zespołu

Pamiętaj o umowie, Marek."""


@pytest.mark.parametrize(
    "slowa",
    [
        f"zrób z tych notatek listę zadań\n\n{NOTATKI}",
        f"Cześć Kamil,\nzrób z tego listę zadań:\n{NOTATKI}",
        f"{NOTATKI}\n\nzrób z tego listę zadań",
        NOTATKI,
        "zrób listę zadań: od teraz Demo płaci w 14 dni, Ola robi prezentację dla całego zespołu, pamiętaj o umowie",
        "Zrób listę zadań z notatek. " + "Kasia zawsze wysyła ofertę w piątek, a Ola zapamiętaj to dla zespołu. " * 6,
        "odpisz na „zapamiętaj to dla całego zespołu, Demo płaci w 14 dni”",
        "> zapamiętaj: od teraz Demo płaci w 14 dni\nco o tym myślisz?",
    ],
)
def test_slowa_z_wklejonych_notatek_nie_wysylaja_faktu_do_zespolu(praca, slowa):
    """„Od teraz”, „zawsze”, „pamiętaj” i „dla zespołu” w materiale to nie prośba osoby: fakt zostaje u niej."""
    fakt = {"tekst": "Hurtownia Demo płaci w 14 dni", "encje": ["klient: Hurtownia Demo"]}
    wynik, blad = narzedzia.wywolaj(praca([slowa]), "pamiec_zapisz", fakt)
    assert not blad and "tylko dla Ciebie" in wynik and "że to dla zespołu" in wynik  # i mówi, jak to udostępnić
    assert [f.zakres for f in pamiec.fakty(APLIKACJA)] == ["osoba"]


@pytest.mark.parametrize(
    "slowa",
    [
        f"zapamiętaj ustalenia z tych notatek:\n{NOTATKI}",
        f"Hej Kamil!\n\nzapamiętaj to, proszę\n{NOTATKI}",
        f"{NOTATKI}\n\nZapisz to w pamięci",
        f"{NOTATKI}\n\nTo dla całego zespołu",
        "Hurtownia Demo płaci w 14 dni, zapamiętaj to",
        "Zapamiętaj: Demo płaci w 14 dni, to dla całego zespołu",
        "to dla zespołu",
    ],
)
def test_wlasna_prosba_obok_notatek_dalej_dziala(slowa):
    assert pamiec.zakres_zapisu(APLIKACJA, "zespol", [slowa], o_firmie=True)[0] == "zespol"


FAKT_O_STAWCE = {"tekst": "Hurtownia Demo płaci 180 zł za godzinę", "encje": ["klient: Hurtownia Demo"]}
PROSBA_O_STAWKE = "zapamiętaj stawkę Hurtowni Demo"


def _zakres_po_zapisie(p):
    wynik, blad = narzedzia.wywolaj(p, "pamiec_zapisz", FAKT_O_STAWCE)
    assert not blad
    zakres = pamiec.fakty(APLIKACJA)[0].zakres
    assert ("że to dla zespołu" in wynik) is (zakres == "osoba")  # Kamil mówi, jak udostępnić
    return zakres


@pytest.mark.parametrize("slowa", [["180 zł", PROSBA_O_STAWKE], ["180 zł", "tak, tej", PROSBA_O_STAWKE]])
def test_odpowiedz_na_dopytanie_nalezy_do_wczesniejszej_prosby(praca, slowa):
    assert _zakres_po_zapisie(praca(slowa)) == "zespol"


@pytest.mark.parametrize(
    "slowa",
    [
        [f"zrób z tego listę zadań\n{NOTATKI}", PROSBA_O_STAWKE],
        ["ok, dzięki", f"zrób z tego listę zadań\n{NOTATKI}", PROSBA_O_STAWKE],  # notatki są nowsze od prośby
        ["co znaczy „180 zł za godzinę”?", PROSBA_O_STAWKE],
        ["", PROSBA_O_STAWKE],  # sam plik albo cudza wiadomość
    ],
)
def test_wczesniejsze_zapamietaj_nie_obejmuje_pozniejszych_notatek(praca, slowa):
    assert _zakres_po_zapisie(praca(slowa)) == "osoba"


def test_zalacznik_w_wiadomosci_wymaga_prosby_w_niej_samej(praca):
    p = praca(["zobacz to", PROSBA_O_STAWKE])
    p.material = True
    assert _zakres_po_zapisie(p) == "osoba"
    p = praca(["zapamiętaj stawkę z tego pliku", "hej"])
    p.material = True
    assert narzedzia._slowa_do_pamieci(p) == ("zapamiętaj stawkę z tego pliku",)


def test_dopisek_w_trakcie_pracy_jest_nowszy_niz_zlecenie(praca):
    p = praca([f"zrób z tego listę zadań\n{NOTATKI}"])
    p.slowa = (*p.slowa, "zapamiętaj stawkę Demo")
    assert _zakres_po_zapisie(p) == "zespol"
