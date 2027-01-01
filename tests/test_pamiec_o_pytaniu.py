"""„Pytaj mnie przed X” z pamięci obowiązuje w każdej rozmowie, dopóki ta sama osoba nie da późniejszej zgody. „Rób bez
pytania” z pamięci zgodą nie jest. Wpis zostaje u osoby bez zmian. Gdy osoba prosi „zapamiętaj”, a wpis nie powstał,
Kamil jej to mówi. Dane fikcyjne Studia Przykład."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from openkamil import narzedzia, pamiec, pamiec_api, szkice, wykonawca, zgody
from openkamil import pamiec_o_pytaniu as opy
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Fakt, ZgodaStala, ZrodloFaktu
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_powtorki import ANIA, CYTAT, GDZIE, napisz, proba  # noqa: F401

JA = Gdzie("wlasciciel", None)
WATEK = Miejsce("slack", "T1", "D1", "1.0")
PYTAC = [
    "Przed każdym wpisem na kanale pytać o zgodę.",
    "Zawsze zapytaj osobę, zanim zmienisz plik.",
    "Zawsze pytaj mnie przed zmianą pliku.",
    "Formularze wysyłać dopiero po zatwierdzeniu.",
    "Maile najpierw pokazać, potem wysłać.",
    "Nie wysyłać maili bez pytania.",
    "Always ask before you send an email.",
    "Show me every post before it goes out.",
]
BEZ_PYTANIA = ["Notatki w Obsidianie dopisywać bez pytania.", "Post to #general without asking."]
MIESZANY = "Odpowiedzi sprawdzać w drugim modelu AI, bez pytania za każdym razem."
ZWYKLE = ["Hurtownia Demo daje rabat 15%.", "W CSV daty jako 22.12.2026.", "Raport pokazywać w tabeli."]


@pytest.fixture(autouse=True)
def baza():
    migruj()


def dawny(tekst, rodzaj="preferencja"):
    """Wpis sprzed aktualizacji: prosto do bazy, bo dzisiejszy zapis już by go nie przyjął."""
    f = pamiec.zapisz_fakt(JA, "Wpis na chwilę.", "osoba", rodzaj=rodzaj)
    with sesja() as s:
        s.get(Fakt, f.id).tekst = tekst
    return f.id


def kontekst(tekst="Zrób to teraz."):
    return wykonawca._kontekst(JA, skad=None, zlecajacy=None, internet=False, teraz=None, mcp=True, tekst=tekst)


def linia(tresc, blok):
    return next(x for x in blok.splitlines() if tresc in x)


def zgoda(opis="wpisy na #ogólny", kto="wlasciciel", dni=0):
    """Czynna zgoda dana `dni` po dzisiaj (ujemne: wcześniej)."""
    with sesja() as s:
        z = ZgodaStala(
            kto=kto,
            rodzaj="slack",
            odbiorcy='["C1"]',
            klasy="[]",
            opis=opis,
            zrodlo="słowa",
            cytat=opis,
            udzielil=kto,
            utworzono=datetime.now(UTC) + timedelta(days=dni),
        )
        s.add(z)
        s.flush()
        return z.id


@pytest.mark.parametrize("tekst", PYTAC)
@pytest.mark.parametrize("rodzaj", ["preferencja", "fakt", "lekcja"])
def test_prosba_o_pytanie_obowiazuje_w_nowej_rozmowie(tekst, rodzaj):
    dawny(tekst, rodzaj)
    zgoda(dni=-1)  # zgoda starsza od prośby nie wygrywa
    blok = kontekst()
    assert linia(tekst, blok).endswith(tekst) and blok.index(opy.NAGLOWEK) < blok.index(tekst)
    assert "najpierw_pokaz" in opy.NAGLOWEK


@pytest.mark.parametrize("tekst", PYTAC)
def test_pozniejsza_zgoda_tej_osoby_jest_dopisana_przy_wpisie(tekst):
    dawny(tekst)
    nr = zgoda(dni=1)
    assert f"nr {nr}: wpisy na #ogólny" in linia(tekst, kontekst())


def test_zgoda_innej_osoby_ani_cofnieta_nie_wygrywa():
    dawny(PYTAC[0])
    zgoda(kto="slack:T1:UINNA", dni=1)
    nr = zgoda(dni=1)
    with sesja() as s:
        s.get(ZgodaStala, nr).cofnieto = datetime.now(UTC)
    assert linia(PYTAC[0], kontekst()).endswith(PYTAC[0])


def test_prosba_z_wiedzy_zespolu_ustepuje_tylko_zgodzie_jej_autora():
    ola, tomek = (Gdzie(f"slack:T1:{x}", "slack:T1", autor=x) for x in ("UOLA", "UTOMEK"))
    pamiec.zapisz_fakt(ola, PYTAC[0], "zespol", rodzaj="preferencja")
    for g in (ola, tomek):
        zgoda(kto=g.osoba, dni=1)
    assert "nr " in pamiec.fakty(ola)[0].dopisek() and not pamiec.fakty(tomek)[0].dopisek()


def test_ponowiona_prosba_jest_nowsza_od_zgody():
    id_ = dawny(PYTAC[2])
    with sesja() as s:
        f = s.get(Fakt, id_)
        f.utworzono = f.zmieniono = datetime.now(UTC) - timedelta(days=9)
        s.scalars(select(ZrodloFaktu).where(ZrodloFaktu.fakt == id_)).one().zapisano = f.zmieniono
    zgoda(dni=-1)
    assert pamiec.fakty(JA)[0].dopisek()
    pamiec.zapisz_fakt(JA, PYTAC[2], "osoba", rodzaj="preferencja")
    assert not pamiec.fakty(JA)[0].dopisek()


def test_liczy_sie_chwila_slow_a_nie_przegladu_po_rozmowie():
    slowa = datetime.now(UTC) - timedelta(hours=1)
    f = pamiec.zapisz_fakt(JA, PYTAC[2], "osoba", rodzaj="preferencja", stan_na=slowa)
    zgoda(dni=-0.01)  # po słowach, przed przeglądem
    assert f.powiedziano == slowa and pamiec.fakty(JA)[0].dopisek()


def test_prosba_o_pytanie_miesci_sie_w_kontekscie_przy_duzej_pamieci():
    dawny(PYTAC[2])
    for i in range(120):
        pamiec.zapisz_fakt(JA, f"Klient {i} z ulicy {i * 7}: {chr(97 + i % 26) * 60} {i * 13}.", "osoba")
    assert PYTAC[2] in kontekst("Popraw cennik.")


@pytest.mark.parametrize("tekst", [*BEZ_PYTANIA, MIESZANY])
def test_bez_pytania_z_pamieci_nie_jest_zgoda(tekst):
    dawny(tekst)
    assert linia(tekst, kontekst()).endswith(opy.NIE_ZGODA)


@pytest.mark.parametrize("nazwa, argumenty", [("pamiec_lista", {}), ("pamiec_szukaj", {"zapytanie": "modelu AI"})])
def test_wyszukanie_pokazuje_wpis_z_dopiskiem(nazwa, argumenty):
    dawny(MIESZANY)
    p = narzedzia.Praca(JA, slowa=("co pamiętasz?",))
    n = narzedzia._po_nazwie(nazwa, p=p)
    wynik = narzedzia._uruchom(p, n, argumenty)
    assert MIESZANY + opy.NIE_ZGODA in wynik


def test_ekran_mowi_tylko_to_czego_wpis_nie_mowi():
    stan = lambda: {f.tekst: f.o_pytaniu for f in pamiec_api.pamiec_stan(zapomniane=False).fakty}  # noqa: E731
    dawny(PYTAC[0])
    dawny(BEZ_PYTANIA[0])
    assert stan() == {PYTAC[0]: None, BEZ_PYTANIA[0]: "bez_pytania"}
    zgoda(dni=1)
    assert stan()[PYTAC[0]] == "pozniejsza_zgoda"


@pytest.mark.parametrize("tekst", PYTAC)
def test_prosba_o_pytanie_zapisuje_sie_ze_slowami_osoby(tekst):
    wynik, blad, p = narzedziem(
        tekst,
        "pamiec_zapisz",
        tekst=tekst,
        rodzaj="preferencja",
        zakres="osoba",
        cytat=tekst,
        tylko_zgoda=False,
        tylko_to_polecenie=False,
    )
    assert not blad and p.zapamietane and narzedzia.NIE_POWSTAL not in wynik, wynik
    assert tekst in pamiec.historia_faktu(JA, p.zapamietane[0])["zrodla"][0]["opis"]


@pytest.mark.parametrize("tekst", BEZ_PYTANIA)
def test_zgoda_nie_zapisuje_sie_w_pamieci(tekst):
    wynik, _, p = narzedziem(tekst, "pamiec_zapisz", tekst=tekst, rodzaj="preferencja", cytat=tekst, tylko_zgoda=False)
    assert narzedzia.NIE_POWSTAL in wynik and not p.zapamietane


def test_wpis_mieszany_zachowuje_zasade():
    dawny(MIESZANY)
    assert "sprawdzać w drugim modelu AI" in linia(MIESZANY, kontekst())


def test_wpis_zostaje_u_osoby_bez_zmian_i_mozna_go_usunac():
    id_ = dawny(PYTAC[0])
    kontekst()
    (f,) = pamiec_api.pamiec_stan(zapomniane=False).fakty
    assert (f.id, f.tekst, f.stan) == (id_, PYTAC[0], pamiec.AKTUALNY)
    with sesja() as s:
        assert s.scalar(select(Fakt.tekst).where(Fakt.id == id_)) == PYTAC[0]
    pamiec.zmien_fakt(JA, id_, "")
    assert not pamiec.fakty(JA)


@pytest.mark.parametrize("tekst", ZWYKLE)
def test_zwykly_wpis_bez_dopisku(tekst):
    dawny(tekst, "fakt")
    assert linia(tekst, kontekst()).endswith(tekst) and not opy.dopisek(tekst)


def test_pusta_pamiec_bez_naglowka():
    assert opy.NAGLOWEK not in kontekst()


def narzedziem(wiadomosc, nazwa, *, przeglad=False, **a):
    p = narzedzia.Praca(JA, miejsce=WATEK, slowa=(wiadomosc,), przeglad=przeglad)
    wynik, blad = narzedzia.wywolaj(p, nazwa, {"nie_zapamietywac": False, **a})
    return wynik, blad, p


NIEZAPISANE = {
    "zgoda": (
        "zapamiętaj, że wpisy wrzucasz bez pytania",
        "pamiec_zapisz",
        {"tekst": BEZ_PYTANIA[0], "tylko_zgoda": True},
    ),
    "nie jej słowa": (
        "zapamiętaj to",
        "pamiec_zapisz",
        {
            "tekst": "Raport wysyłać Tomkowi.",
            "rodzaj": "preferencja",
            "cytat": "raport dla Tomka",
            "tylko_zgoda": False,
        },
    ),
    "sekret": ("zapamiętaj hasło", "pamiec_zapisz", {"tekst": "hasło: Tajne123", "tylko_zgoda": False}),
}


@pytest.mark.parametrize("przypadek", list(NIEZAPISANE))
def test_gdy_wpis_nie_powstal_osoba_sie_dowiaduje_a_przeglad_milczy(przypadek):
    wiadomosc, nazwa, a = NIEZAPISANE[przypadek]
    wynik, _, p = narzedziem(wiadomosc, nazwa, **a)
    assert narzedzia.NIE_POWSTAL in wynik and not p.zapamietane, wynik
    wynik, _, p = narzedziem(wiadomosc, nazwa, przeglad=True, **a)
    assert narzedzia.NIE_POWSTAL not in wynik and not p.zapamietane


def test_zapisany_wpis_bez_ostrzezenia():
    wynik, blad, p = narzedziem(
        "zapamiętaj, że daty w csv zawsze tak: 22.12.2026",
        "pamiec_zapisz",
        tekst="W CSV daty jako 22.12.2026.",
        rodzaj="preferencja",
        cytat="daty w csv",
        tylko_zgoda=False,
    )
    assert not blad and p.zapamietane and narzedzia.NIE_POWSTAL not in wynik


# --- w chwili działania -----------------------------------------------------------------------------------------------
PRZYPOMINA = "Jeszcze nic nie zrobiłem"


def prosba(tekst="Pytaj przed wysłaniem.", dni=0, g=GDZIE):
    f = pamiec.zapisz_fakt(g, tekst, "osoba", rodzaj="preferencja")
    kiedy = datetime.now(UTC) + timedelta(days=dni)
    with sesja() as s:
        w = s.get(Fakt, f.id)
        w.utworzono = w.zmieniono = kiedy
        for z in s.scalars(select(ZrodloFaktu).where(ZrodloFaktu.fakt == f.id)):
            z.zapisano = kiedy
    return f.id


def zgoda_na(kogo, dni=0):
    d = zgody.Dzialanie(ANIA, zgody.SLACK_DM, (f"slack:T1:{kogo}",), "cześć", narzedzie="probna_wiadomosc")
    z = zgody.udziel(d, zgody.Przycisk(ANIA))
    with sesja() as s:
        s.get(ZgodaStala, z.id).utworzono = datetime.now(UTC) + timedelta(days=dni)


def wyslij(p, n, do="marek", tekst="Spotkanie jest o 10.", **a):
    return narzedzia._uruchom(p, n, {"do": do, "tekst": tekst, **a})


def test_samo_polecenie_nie_omija_prosby_z_pamieci(napisz):  # noqa: F811
    n, wyslane = napisz
    nr, p = prosba(), proba()
    odp = wyslij(p, n, **CYTAT)
    assert PRZYPOMINA in odp and f"[{nr}] „Pytaj przed wysłaniem.”" in odp and "najpierw_pokaz=true" in odp
    assert wyslane == [] and p.szkice == [] and n.nazwa not in p.uzyte
    assert "czeka na zgodę" in wyslij(p, n, najpierw_pokaz=True, **CYTAT) and wyslane == []
    assert szkice.zatwierdz(p.szkice[0], ANIA).ok and len(wyslane) == 1


def test_prosba_o_czyms_innym_nie_zatrzymuje_na_dobre(napisz):  # noqa: F811
    n, wyslane = napisz
    prosba("Zawsze pytaj mnie przed zmianą pliku.")
    p = proba()
    assert PRZYPOMINA in wyslij(p, n, **CYTAT)
    assert "wysłane do marek" in wyslij(p, n, **CYTAT)
    assert "wysłane do marek" in wyslij(p, n, tekst="I weź klucze.", **CYTAT)  # to samo miejsce: już bez przypominania
    assert PRZYPOMINA in wyslij(p, n, do="ola", **CYTAT) and len(wyslane) == 2  # inne miejsce model ocenia osobno


def test_gdy_prosba_dotyczy_nastepna_wiadomosc_tez_nie_wyjdzie_sama(napisz):  # noqa: F811
    n, wyslane = napisz
    prosba()
    p = proba()
    wyslij(p, n, **CYTAT)
    wyslij(p, n, najpierw_pokaz=True, **CYTAT)
    assert PRZYPOMINA in wyslij(p, n, tekst="I weź klucze.", **CYTAT) and wyslane == []


@pytest.mark.parametrize("slowa", [{}, CYTAT])
def test_pozniejsza_zgoda_wygrywa_tylko_w_swoim_miejscu(napisz, slowa):  # noqa: F811
    n, wyslane = napisz
    prosba(dni=-5)
    zgoda_na("marek")
    p = proba()
    assert "wysłane do marek" in wyslij(p, n, **slowa)
    inne = wyslij(p, n, do="ola", **slowa)
    assert (PRZYPOMINA if slowa else "czeka na zgodę") in inne and len(wyslane) == 1


def test_zgoda_starsza_od_prosby_nie_wygrywa(napisz):  # noqa: F811
    n, wyslane = napisz
    zgoda_na("marek", dni=-5)
    prosba()
    assert PRZYPOMINA in wyslij(proba(), n) and wyslane == []


def test_zgoda_w_tej_wiadomosci_jest_nowsza_od_prosby(monkeypatch):
    wpisy = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda _k, kanal, _t, po=None: wpisy.append(kanal) or "Wpis jest.")
    prosba(dni=-1)
    p = proba(slowa=("wysyłaj raport na #raporty bez pytania",))
    a = {"kanal": "#raporty", "tekst": "Raport sprzedaży: 12 400 zł."}
    assert "bez karty" in narzedzia._uruchom(p, narzedzia._po_nazwie("slack_napisz", p=p), a) and wpisy == ["#raporty"]


@pytest.mark.parametrize(("dni", "wychodzi"), [(-1, True), (1, False)])
def test_zgoda_na_cale_zadanie_siega_tylko_swojego_kanalu(monkeypatch, dni, wychodzi):
    wpisy = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda _k, kanal, _t, po=None: wpisy.append(kanal) or "Wpis jest.")
    slowa, tu, tam = "wrzucaj ciekawostki na <#C0AAAAAA1|social>", "<#C0AAAAAA1|social>", "<#C0BBBBBB2|firma>"

    def zrob(nazwa, zlecenie, **a):
        p = proba(zlecenie, slowa=(slowa,))
        return narzedzia._uruchom(p, narzedzia._po_nazwie(nazwa, p=p), a)

    zrob("zadanie_zgoda", "z0", cytat=slowa, dzialania=["slack_napisz"], komu=[tu], na_stale=True)
    prosba(dni=dni)
    monkeypatch.setattr(narzedzia, "zgoda_w_slowach", lambda _p, cytat: cytat)  # samo polecenie, uznane za jej słowa
    w_swoim = zrob("slack_napisz", "z1", kanal=tu, tekst="Pszczoły tańczą.")
    assert (PRZYPOMINA not in w_swoim) is wychodzi and len(wpisy) == int(wychodzi), w_swoim
    gdzie_indziej = zrob("slack_napisz", "z2", kanal=tam, tekst="Pszczoły tańczą.", zgoda_czlowieka="wrzuć tam")
    assert PRZYPOMINA in gdzie_indziej and len(wpisy) == int(wychodzi)


@pytest.mark.parametrize("tekst", [*BEZ_PYTANIA, *ZWYKLE])
def test_inne_wpisy_nie_zatrzymuja_dzialania(napisz, tekst):  # noqa: F811
    n, wyslane = napisz
    prosba(tekst)
    assert "wysłane do marek" in wyslij(proba(), n, **CYTAT)


def test_wiadomosc_do_siebie_i_cudza_prosba_przy_zgodzie_nie_zatrzymuja(napisz):  # noqa: F811
    n, wyslane = napisz
    prosba()
    assert "wysłane do UANIA" in wyslij(proba(), n, do="UANIA", **CYTAT)
    with sesja() as s:
        for f in s.scalars(select(Fakt)):
            f.zakres, f.klucz, f.autor = "zespol", GDZIE.klucz("zespol"), "UTOMEK"
    zgoda_na("marek", dni=-5)
    assert "wysłane do marek" in wyslij(proba(), n)


def test_dluga_lista_prosb_jest_skrocona(napisz):  # noqa: F811
    n, _ = napisz
    for i in range(opy.MAX_PROSB + 2):
        prosba(f"Zawsze pytaj mnie przed zmianą pliku numer {i}.")
    odp = wyslij(proba(), n, **CYTAT)
    assert odp.count("przed zmianą pliku") == opy.MAX_PROSB and "i 2 starszych" in odp


def test_podglad_zmieniajacy_argumenty_nie_przypomina_drugi_raz(napisz, monkeypatch):  # noqa: F811
    """Zmiana pliku nie ma odbiorców, a jej podgląd dopisuje do argumentów stan pliku: to nadal to samo działanie."""
    n, wyslane = napisz

    def podglad(_p, a):
        a["stan"] = datetime.now(UTC).isoformat()
        return zwykly(_p, a)

    zwykly = n.podglad
    pola = {**n.parametry, "stan": ("string", False, "stan pliku")}
    n = replace(n, dzialanie=lambda *_: None, podglad=podglad, parametry=pola)
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [n])
    prosba("Zawsze pytaj mnie przed wysłaniem maila.")
    p = proba()
    assert PRZYPOMINA in wyslij(p, n, **CYTAT)
    assert "wysłane do marek" in wyslij(p, n, **CYTAT) and len(wyslane) == 1


WYJATEK = "Zawsze pytaj mnie przed wysłaniem. Wyjątek: do Marka bez pytania."


def test_wyjatek_dopisany_po_zgodzie_nie_jest_nowsza_prosba(napisz):  # noqa: F811
    n, wyslane = napisz
    p, nr = proba(), prosba("Zawsze pytaj mnie przed wysłaniem.", dni=-3)
    zgoda_na("marek")
    narzedzia._zmien(p, {"id": nr, "tekst": WYJATEK})  # to samo zlecenie, z którego jest zgoda
    assert "wysłane do marek" in wyslij(proba(), n)
    assert PRZYPOMINA in wyslij(proba(), n, do="ola", **CYTAT)
    p.slowa_z = datetime.now(UTC)  # osoba dopisała to w trakcie pracy, już po zgodzie
    narzedzia._zmien(p, {"id": nr, "tekst": "Zawsze pytaj mnie przed wysłaniem, do Marka też."})
    assert PRZYPOMINA in wyslij(proba("z2"), n) and len(wyslane) == 1


@pytest.mark.parametrize("cofnij", [False, True])
def test_reczna_zmiana_prosby_liczy_sie_od_teraz(napisz, cofnij):  # noqa: F811
    n, _ = napisz
    p, nr = proba(), prosba("Zawsze pytaj mnie przed wysłaniem.", dni=-3)
    zgoda_na("marek")
    narzedzia._zmien(p, {"id": nr, "tekst": WYJATEK})
    pamiec.cofnij_fakt(GDZIE, nr) if cofnij else pamiec.zmien_fakt(GDZIE, nr, "Pytaj przed każdym wysłaniem.")
    assert PRZYPOMINA in wyslij(proba(), n)


@pytest.mark.parametrize(
    ("tekst", "prosi"),
    [
        ("Kamil zapisuje notatki bez pytania, bo osoba przywróciła tę zgodę.", False),
        ("Raporty wysyłaj bez pytania, ale o oferty zawsze pytaj.", True),
        ("Send reports without asking, but always ask before offers.", True),
        ("Nic nie publikować bez mojej zgody.", True),
    ],
)
def test_opis_dzialania_bez_pytania_to_nie_prosba(napisz, tekst, prosi):  # noqa: F811
    n, _ = napisz
    prosba(tekst)
    assert opy.prosi(tekst) is prosi and (PRZYPOMINA in wyslij(proba(), n, **CYTAT)) is prosi
