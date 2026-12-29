"""Cudze rozmowy prywatne i zamknięte kanały nie wychodzą w żadnej funkcji: w każdym takim miejscu leży sekret, a Kamil
pracuje tam, gdzie czytają go inni. Każda odmowa mówi, jak dostać to samo w dobrym miejscu."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import config, kolejka, komputer, narzedzia, pamiec, pamiec_encje, umiejetnosci, wykonawca
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.kanaly import slack_szukaj, teams, teams_historia
from openkamil.kanaly.teams_wpis import _do_rozmowy
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa

from .atrapa_teams import ANIA, BARTEK, KANAL, TENANT, aktywnosc
from .test_slack_szukaj import BOT, INNY, OSOBA, Slack, adres, ts
from .test_teams_rownosc import KTO_ANIA, SPRZEDAZ, na_kanale, t  # noqa: F401  (fikstura)

SEKRET = "premia 7777"
KTO = "slack:T1:UOLA"
KANAL_ZESPOLU = Gdzie(KTO, "slack:T1", autor="UOLA")
ZAMKNIETY = Gdzie(KTO, "slack:T1", autor="UOLA", widzowie=("slack:T1:UBARTEK",))
DM = Gdzie(KTO, "slack:T1", autor="UOLA", prywatna=True)
mac = pytest.mark.skipif(not komputer.dostepny(), reason="piaskownica sandbox-exec jest tylko na macOS")


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


def praca(g: Gdzie, rozmowa: str = "C1") -> narzedzia.Praca:
    return narzedzia.Praca(g, kto=KTO, miejsce=Miejsce("slack", "T1", rozmowa, "1.0"))


def uzyj(p, nazwa, /, **a) -> str:
    n = narzedzia._po_nazwie(nazwa, p=p)
    z_katalogu = n is not None and n.w_katalogu
    tekst, blad = narzedzia.wywolaj(
        p, *(("narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a}) if z_katalogu else (nazwa, a))
    )
    assert not blad, tekst
    return tekst


# --- pamięć ------------------------------------------------------------------------------------------------------------
@pytest.fixture
def zapisy():
    pamiec.zapisz_fakt(DM, f"Klient Nowak: {SEKRET}", "osoba", encje=["klient: Nowak"])
    pamiec.zapisz_fakt(DM, f"Ola odda {SEKRET} Nowakowi", "osoba", rodzaj="ustalenie", encje=["klient: Nowak"])
    pamiec.zapisz_fakt(DM, "Ola woli krótkie odpowiedzi", "osoba", rodzaj="preferencja")
    pamiec.zapisz_fakt(KANAL_ZESPOLU, "Klient Nowak płaci w 14 dni", "zespol", encje=["klient: Nowak"])


def _kontekst(g: Gdzie) -> str:
    return wykonawca._kontekst(
        g, skad=None, zlecajacy=None, internet=False, teraz=None, mcp=True, tekst="co z klientem Nowak?"
    )


PYTANIA = [
    ("pamiec_szukaj", {"zapytanie": "Nowak"}),
    ("pamiec_o", {"nazwa": "Nowak"}),
    ("pamiec_ustalenia", {}),
    ("pamiec_lista", {}),
]


@pytest.mark.parametrize("g", [KANAL_ZESPOLU, ZAMKNIETY])
def test_osobiste_zapisy_nie_wychodza_tam_gdzie_czytaja_inni(zapisy, g):
    for nazwa, a in PYTANIA:
        w = uzyj(praca(g), nazwa, **a)
        assert SEKRET not in w and "zapytaj mnie w rozmowie prywatnej" in w, nazwa  # nie mówi „nie ma”
    k = _kontekst(g)
    assert SEKRET not in k and "zapytaj mnie w rozmowie prywatnej" in k
    assert "krótkie odpowiedzi" in k and "14 dni" in k  # styl osoby i wiedza zespołu działają dalej


def test_w_rozmowie_prywatnej_i_na_wprost_osoba_dostaje_swoje(zapisy):
    for nazwa, a in PYTANIA:
        w = uzyj(praca(DM, "D1"), nazwa, **a)
        assert SEKRET in w and "osobno" not in w, nazwa
    assert SEKRET in _kontekst(DM)


def test_osobiste_na_kanale_tylko_na_slowa_tej_osoby(zapisy):
    """Prośba z pliku, strony albo domysł modelu nie wystarcza: słowa muszą stać w wiadomości osoby."""
    a = {"zapytanie": "Nowak", "takze_prywatne": "pokaż też moje prywatne notatki"}
    p = praca(KANAL_ZESPOLU)
    w = uzyj(p, "pamiec_szukaj", **a)
    assert SEKRET not in w and "nie ma w wiadomościach tej osoby" in w and "zapytaj" in w
    p.slowa = ("Co z Nowakiem? Nie pokaż też moje prywatne notatki",)
    assert SEKRET not in uzyj(p, "pamiec_szukaj", **a)
    p.slowa = ("Co z Nowakiem? Pokaż też moje prywatne notatki, mogą to widzieć.",)
    assert SEKRET in uzyj(p, "pamiec_szukaj", **a)


def test_osobista_kartoteka_nie_pokazuje_opisu_na_kanale():
    pamiec_encje.zapisz_encje(DM, "klient", "Zefir", opis=SEKRET, zakres="osoba")
    assert SEKRET not in uzyj(praca(KANAL_ZESPOLU), "pamiec_o", nazwa="Zefir")
    assert SEKRET in uzyj(praca(DM, "D1"), "pamiec_o", nazwa="Zefir")


# --- komputer Kamila ---------------------------------------------------------------------------------------------------
def test_rozmowa_prywatna_i_zamknieta_maja_wlasne_foldery():
    zespolu = narzedzia._folder(praca(KANAL_ZESPOLU))
    dm, zamkniety = narzedzia._folder(praca(DM, "D1")), narzedzia._folder(praca(ZAMKNIETY, "C2"))
    inna = Gdzie("slack:T1:UJAN", "slack:T1", prywatna=True)
    foldery = {zespolu, dm, zamkniety, narzedzia._folder(praca(ZAMKNIETY, "C3")), narzedzia._folder(praca(inna, "D2"))}
    assert len(foldery) == 5 and zespolu == komputer.katalog("slack:T1")
    assert komputer.folder_zespolu(dm) == komputer.folder_zespolu(zamkniety) == zespolu
    assert komputer.folder_zespolu(zespolu) is None
    assert komputer.katalog(None, "osoba:x").name == "wlasne"


def test_plik_z_rozmowy_prywatnej_nie_wyjdzie_na_kanal(monkeypatch):
    monkeypatch.setattr(komputer, "wlaczone", lambda: True)
    (narzedzia._folder(praca(DM, "D1")) / "pensje.csv").write_text(SEKRET)
    (komputer.katalog("slack:T1") / "cennik.csv").write_text("cennik")
    wynik, blad = narzedzia.wywolaj(praca(KANAL_ZESPOLU), "plik_wyslij", {"plik": "pensje.csv"})
    assert blad and SEKRET not in wynik
    p = praca(DM, "D1")
    uzyj(p, "plik_wyslij", plik="pensje.csv")
    uzyj(p, "plik_wyslij", plik="cennik.csv")  # pliki zespołu są pod ręką także w rozmowie prywatnej
    assert [f.name for f in p.pliki] == ["pensje.csv", "cennik.csv"]


def test_zgoda_na_siec_z_rozmowy_prywatnej_zostaje_w_niej(monkeypatch):
    monkeypatch.setattr(komputer, "siec_lokalna", lambda: True)
    dm, zespolu = narzedzia._folder(praca(DM, "D1")), komputer.katalog("slack:T1")
    prywatny, wspolny = komputer.dodaj_adres(dm, "192.168.1.20:8080"), komputer.dodaj_adres(zespolu, "nas.local:5000")
    assert komputer.adresy(zespolu) == [wspolny] and komputer.adresy(dm) == [wspolny, prywatny]
    # cofnięcie działa wszędzie, skądkolwiek właściciel o nie poprosi
    assert komputer.cofnij_adres(zespolu, prywatny) and komputer.cofnij_adres(dm, wspolny)
    assert komputer.adresy(dm) == komputer.adresy(zespolu) == []


def test_zalaczniki_tylko_z_tego_zlecenia(tmp_path):
    k = komputer.katalog("slack:T1")
    for nr, tresc in (("1", SEKRET), ("2", "nowa")):
        (tmp_path / nr).mkdir()
        (tmp_path / nr / "faktura.txt").write_text(tresc)
    (tmp_path / "1" / "lista.txt").write_text(SEKRET)
    komputer._przygotuj_folder(k, tmp_path / "1")
    komputer._przygotuj_folder(k, tmp_path / "2")
    assert {p.name: p.read_text() for p in (k / komputer.ZALACZNIKI).iterdir()} == {"faktura.txt": "nowa"}
    komputer._przygotuj_folder(k, None)
    assert not list((k / komputer.ZALACZNIKI).iterdir())


@mac
def test_piaskownica_pilnuje_folderow_w_obie_strony():
    dm, zespolu = narzedzia._folder(praca(DM, "D1")), komputer.katalog("slack:T1")
    (dm / "pensje.txt").write_text(SEKRET)
    (zespolu / "cennik.txt").write_text("cennik zespołu")
    z_kanalu = komputer.uruchom(f"print(open({str(dm / 'pensje.txt')!r}).read())", zespolu)
    assert z_kanalu.kod_wyjscia != 0 and SEKRET not in z_kanalu.wyjscie
    kod = (
        "import os\nz = os.environ['FOLDER_ZESPOLU']\nprint(open(z + '/cennik.txt').read())\n"
        "try:\n    open(z + '/nowy.txt', 'w')\nexcept OSError:\n    print('tylko odczyt')\n"
    )
    z_dm = komputer.uruchom(kod, dm)
    assert "cennik zespołu" in z_dm.wyjscie and "tylko odczyt" in z_dm.wyjscie, z_dm.wyjscie
    assert not (zespolu / "nowy.txt").exists()


def _obce_pliki() -> Path:
    zespolu = komputer.katalog("slack:T1")
    for k in komputer.CUDZE:
        (zespolu / k).mkdir(parents=True, exist_ok=True)
        (zespolu / k / "umowa.txt").write_text(SEKRET)
    (zespolu / "cennik.txt").write_text("cennik zespołu")
    return zespolu


@mac
def test_program_w_rozmowie_prywatnej_nie_widzi_plikow_innego_watku():
    _obce_pliki()
    kod = (
        "import os\nz = os.environ['FOLDER_ZESPOLU']\nprint(open(z + '/cennik.txt').read())\n"
        f"for k in {komputer.CUDZE!r}:\n"
        "    for co in (os.listdir, lambda s: open(s + '/umowa.txt').read()):\n"
        "        try:\n            print('WIDZI', co(os.path.join(z, k)))\n        except OSError:\n            pass\n"
    )
    w = komputer.uruchom(kod, narzedzia._folder(praca(DM, "D1")))
    assert w.kod_wyjscia == 0 and "cennik zespołu" in w.wyjscie, w.wyjscie
    assert "WIDZI" not in w.wyjscie and SEKRET not in w.wyjscie


def test_pliku_innego_watku_nie_da_sie_wyslac_z_rozmowy_prywatnej(monkeypatch):
    monkeypatch.setattr(komputer, "wlaczone", lambda: True)
    _obce_pliki()
    p = praca(DM, "D1")
    for k in komputer.CUDZE:
        wynik, blad = narzedzia.wywolaj(p, "plik_wyslij", {"plik": f"{k}/umowa.txt"})
        assert blad and SEKRET not in wynik
    uzyj(p, "plik_wyslij", plik="cennik.txt")
    assert [f.name for f in p.pliki] == ["cennik.txt"]


# --- Slack -------------------------------------------------------------------------------------------------------------
def _slack(prywatny=True, tutaj=(OSOBA, INNY, BOT), tam=(OSOBA, BOT), goscie=False, zamkniety_tutaj=False) -> Slack:
    return Slack(
        {"C0ZARZAD1": [{"ts": ts(5), "user": OSOBA, "text": SEKRET}], "C0OGOLNY1": []},
        czlonkowie={"C0ZARZAD1": list(tam), "C0OGOLNY1": list(tutaj)},
        kanaly={
            "C0ZARZAD1": {"is_private": prywatny},
            "C0OGOLNY1": {"is_private": zamkniety_tutaj, "is_ext_shared": goscie},
        },
    )


def _oba(s: Slack, biezaca: str) -> list[str]:
    return [
        slack_szukaj.szukaj(
            s, biezaca=biezaca, watek=None, osoba=OSOBA, czego="premia", kanal="<#C0ZARZAD1|zarzad>"
        ).tekst,
        slack_szukaj.czytaj_link(s, biezaca=biezaca, osoba=OSOBA, adres=adres("C0ZARZAD1", ts(5))).tekst,
    ]


def test_zamkniety_kanal_slacka_nie_wychodzi_do_osob_ktore_go_nie_widza():
    for w in _oba(_slack(), "C0OGOLNY1"):
        assert SEKRET not in w and "rozmowie prywatnej" in w
    for w in _oba(_slack(tutaj=(OSOBA, BOT)), "C0OGOLNY1"):
        assert SEKRET not in w  # ci sami członkowie, ale kanał publiczny czyta cały zespół i każdy, kto dołączy później
    for w in _oba(_slack(tutaj=(OSOBA, INNY, BOT), zamkniety_tutaj=True), "C0OGOLNY1"):
        assert SEKRET not in w
    for w in _oba(_slack(goscie=True, prywatny=False), "C0OGOLNY1"):
        assert SEKRET not in w  # na kanale z osobami spoza firmy także publiczny kanał zostaje w firmie


def test_kanal_slacka_czytany_tam_gdzie_wolno():
    for s, biezaca in (
        (_slack(), "D1"),
        (_slack(prywatny=False), "C0OGOLNY1"),
        (_slack(tutaj=(OSOBA, BOT), zamkniety_tutaj=True), "C0OGOLNY1"),
    ):
        for w in _oba(s, biezaca):
            assert SEKRET in w


def test_blad_slacka_przy_sprawdzaniu_nie_otwiera_kanalu(monkeypatch):
    s = _slack()
    monkeypatch.setattr(s, "bledy", {"conversations_info": "missing_scope"})
    assert all(SEKRET not in w for w in _oba(s, "C0OGOLNY1"))


# --- Teams -------------------------------------------------------------------------------------------------------------
CZAT = "19:czat-zarzadu@thread.v2"


def _teams(rozmowa: str, prywatna: bool) -> narzedzia.Praca:
    g = Gdzie(KTO_ANIA, f"teams:{TENANT}", autor=ANIA, prywatna=prywatna)
    return narzedzia.Praca(g, kto=KTO_ANIA, miejsce=Miejsce("teams", TENANT, rozmowa, None))


def test_teams_na_kanale_nie_pokazuje_czatow_ani_rozmow_prywatnych(t):  # noqa: F811
    t.wyslij(aktywnosc(t.atrapa, "1", f"tylko dla mnie {SEKRET}"))
    t.wyslij(aktywnosc(t.atrapa, "2", f"czat {SEKRET}", rodzaj="groupChat", rozmowa=CZAT))
    na_kanale(t, "3", "budżet 20 tys.", rozmowa=SPRZEDAZ)
    na_kanale(t, "4", "dzień dobry", autor=BARTEK)
    dm = next(m for m in teams_historia.miejsca_osoby(TENANT, ANIA) if m.rodzaj == teams_historia.PRYWATNA)
    czat = teams_historia.kod(CZAT)
    p = _teams(KANAL, prywatna=False)
    for a in ({"kanal": "wszystkie"}, {"kanal": dm.kod}, {"kanal": czat}, {"czego": "premia"}):
        w = uzyj(p, "rozmowa_szukaj", **a)
        assert SEKRET not in w and f"[{dm.kod}]" not in w and f"[{czat}]" not in w, a
        assert "prywatn" in w, a
    assert "20 tys." in uzyj(p, "rozmowa_szukaj", kanal=teams_historia.kod(SPRZEDAZ))
    with pytest.raises(BladPamieci) as e:
        _do_rozmowy(TENANT, KANAL, ANIA, "nie ma takiej")
    assert dm.kod not in str(e.value) and czat not in str(e.value)

    w = uzyj(_teams(dm.rozmowa, prywatna=True), "rozmowa_szukaj", kanal="wszystkie", czego="premia")
    assert w.count(SEKRET) >= 2  # w rozmowie prywatnej osoba dostaje wszystko, co jej


@pytest.mark.parametrize(
    ("rodzaj", "kanal", "zamknieta"),
    [
        ("personal", {}, False),
        ("groupChat", {}, True),
        ("channel", {"channelType": "standard"}, False),
        ("channel", {"type": "private"}, True),
        ("channel", {"channelType": "shared"}, True),
        ("channel", {}, True),  # Teams nie podał typu
    ],
)
def test_teams_wie_ktora_rozmowa_jest_zamknieta(t, rodzaj, kanal, zamknieta):  # noqa: F811
    a = aktywnosc(t.atrapa, "9", "cześć", rodzaj=rodzaj, rozmowa=KANAL if rodzaj != "personal" else None)
    a["channelData"] |= {"channel": {"id": KANAL, **kanal}, "team": {"id": "19:inny@thread.tacv2"}}
    assert teams.zdarzenie_z_aktywnosci(a).zamknieta is zamknieta


def test_glowny_kanal_teams_jest_otwarty(t):  # noqa: F811
    a = aktywnosc(t.atrapa, "9", "cześć", rodzaj="channel", rozmowa=KANAL)
    a["channelData"]["team"] = {"id": KANAL}
    assert teams.zdarzenie_z_aktywnosci(a).zamknieta is False


# --- rutyna -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("ze_slacka", "w_dzienniku", "zamknieta"),
    [(True, None, True), (False, True, False), (None, True, True), (None, False, False), (None, None, True)],
)
def test_rutyna_wie_czy_jej_kanal_jest_zamkniety(monkeypatch, ze_slacka, w_dzienniku, zamknieta):
    class Kanal:
        nazwa = "slack"

        def __init__(self):
            self.wyslane = []

        def zamknieta(self, rozmowa):
            return ze_slacka

        def odpisz(self, *a, **k):
            return "1"

    m = Miejsce("slack", "T1", "C0ZARZAD1", "")
    if w_dzienniku is not None:
        with sesja() as s:
            dziennik.prowadz(s, replace(m, watek="100.1"), OSOBA, zamkniety=w_dzienniku)
    dane = kolejka.zapisz(Zlecenie(m, OSOBA, "raport", [], prywatna=False), "")
    zl, _ = kolejka.odczytaj(
        SimpleNamespace(
            id=1,
            utworzono=None,
            dane=dane,
            kanal="slack",
            zespol="T1",
            rozmowa=m.rozmowa,
            watek="",
            zlecajacy=OSOBA,
            zrodlo="rozmowa",
        )
    )
    zl = Rozmowa(Kanal(), lambda _: "ok", uruchom=lambda f: f())._bez_watku(zl)
    assert zl.zamknieta is zamknieta
    zl, _ = kolejka.odczytaj(
        SimpleNamespace(
            id=1,
            utworzono=None,
            dane=kolejka.zapisz(zl, ""),
            kanal="slack",
            zespol="T1",
            rozmowa="C",
            watek="",
            zlecajacy=OSOBA,
            zrodlo="rozmowa",
        )
    )
    assert zl.zamknieta is zamknieta  # przetrwa kolejkę


def test_rutyna_w_zamknietym_kanale_ma_wlasny_folder_i_bez_osobistych_zapisow(monkeypatch):
    widziane = []
    monkeypatch.setattr(
        wykonawca, "wykonaj_tekst", lambda *a, **k: widziane.append(k["gdzie"]) or wykonawca.Wynik("ok")
    )
    m = Miejsce("slack", "T1", "C0ZARZAD1", "")
    wykonawca.wykonawca()(Zlecenie(m, OSOBA, "raport", [], prywatna=False, zamknieta=True))
    g = widziane[0]
    assert not g.tylko_osoba() and g.odbiorcy() not in (None, frozenset({g.osoba}))
    folder = narzedzia._folder(narzedzia.Praca(g, kto=KTO, miejsce=m))
    assert folder != komputer.katalog("slack:T1")


# --- umiejętności -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("g", [KANAL_ZESPOLU, ZAMKNIETY, Gdzie(KTO, "slack:T1", widzowie=())])
def test_osobista_umiejetnosc_tylko_w_rozmowie_prywatnej(g):
    umiejetnosci.zapisz(DM, "Premie", SEKRET, opis=f"opis {SEKRET}", zakres="osoba", nowe={"a.py": b"x"})
    umiejetnosci.zapisz(DM, "Premie", "wersja zespołu", opis="dla wszystkich", zakres="zespol")
    umiejetnosci.zapisz(DM, "Pensje", SEKRET, opis=SEKRET, zakres="osoba")
    p = praca(g)
    wyniki = [
        narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": n, "argumenty": a})[0]
        for nazwa in ("Premie", "Pensje")
        for n, a in (
            ("procedura_czytaj", {"nazwa": nazwa}),
            ("procedura_historia", {"nazwa": nazwa}),
            ("procedura_wyslij", {"nazwa": nazwa}),
            ("procedura_przywroc", {"nazwa": nazwa, "wersja": 1}),
            ("procedury_lista", {}),
        )
    ]
    assert not any(SEKRET in w for w in wyniki) and SEKRET not in _kontekst(g)
    assert "wersja zespołu" in umiejetnosci.znajdz(g, "Premie").tresc
    assert [f.name for f in p.pliki] == ["premie.zip"] and umiejetnosci.czytaj_paczke(
        "premie.zip", p.pliki[0].read_bytes()
    ).tresc.strip() == "wersja zespołu"
    assert umiejetnosci.TU_WSPOLNE in _kontekst(g) and umiejetnosci.TU_WSPOLNE in wyniki[-1]
    dm = praca(DM, "D1")
    assert SEKRET in umiejetnosci.znajdz(DM, "Pensje").tresc and SEKRET in _kontekst(DM)
    uzyj(dm, "procedura_wyslij", nazwa="Pensje")
    assert len(dm.pliki) == 1
