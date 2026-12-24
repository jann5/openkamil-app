"""Rozmowa z osobami spoza zespołu (Slack Connect, goście, inna organizacja w Teams): w każdym źródle wiedzy zespołu leży
sekret i żaden nie wychodzi. Zlecający dostaje pytanie prywatnie, a właściciel może włączyć wiedzę na stałe i ją cofnąć."""

import json
from dataclasses import replace

import pytest
from slack_sdk.errors import SlackApiError

from openkamil import kolejka, komputer, narzedzia, pamiec, pamiec_firma, pytania, szkice, uczenie, wykonawca
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly import slack_wpis, teams, teams_wpis, zewnetrzne
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa

SPRAWDZ = zewnetrzne._sprawdz  # prawdziwe sprawdzenie; conftest podmienia je na „rozmowa zespołu”
SEKRET = "premia 7777"
OLA, SZEF, GOSC = "UOLA", "USZEF", "UGOSC"
KTO = f"slack:T1:{OLA}"
ZEW = Gdzie(KTO, "slack:T1", autor=OLA, zewnetrzna=True)
DM = Gdzie(KTO, "slack:T1", autor=OLA, prywatna=True)
KANAL = replace(ZEW, zewnetrzna=False)


class Slack:
    """Klient Slacka: kanał C1 wspólny z inną firmą, C2 zwykły, C3 nie do ustalenia."""

    def __init__(self):
        self.kanaly = {
            "C0KANAL01": {"name": "projekt", "is_channel": True, "is_member": True, "is_ext_shared": True},
            "C0KANAL02": {"name": "biuro", "is_channel": True, "is_member": True, "is_ext_shared": False},
            "C0KANAL03": {"name": "cos"},
            "C0KANAL04": {"name": "czeka", "is_ext_shared": False, "is_pending_ext_shared": True},
        }
        self.osoby = {
            OLA: {"id": OLA, "team_id": "T1"},
            SZEF: {"id": SZEF, "team_id": "T1"},
            GOSC: {"id": GOSC, "team_id": "T1", "is_restricted": True},
            "UOBCY": {"id": "UOBCY", "team_id": "T9"},
        }
        self.bledy = self.listy = 0
        self.na_kanale = [OLA, SZEF]

    def conversations_info(self, channel):
        if self.bledy:
            self.bledy -= 1
            raise OSError("slack nie odpowiada")
        return {"channel": self.kanaly[channel]}

    def conversations_members(self, channel, limit, cursor=None):
        return {"members": self.na_kanale}

    def users_list(self, limit, cursor=None):
        self.listy += 1
        return {"members": [o for o in self.osoby.values() if o["team_id"] == "T1"]}

    def users_info(self, user):
        return {"user": self.osoby.get(user, {})}


class Czat:
    nazwa = "slack"

    def __init__(self):
        self.napisane, self.odpisane = [], []

    def znak_pracy(self, *a):
        pass

    def rozmowa_prywatna(self, osoba):
        return f"D-{osoba}"

    def napisz(self, rozmowa, tekst):
        self.napisane.append((rozmowa, tekst))
        return "50.5"

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        self.odpisane.append((miejsce, tekst))
        return "60.5"


@pytest.fixture(autouse=True)
def swiat(monkeypatch):
    migruj()
    monkeypatch.setattr(zewnetrzne, "_sprawdz", SPRAWDZ)
    zewnetrzne._znani.clear()
    monkeypatch.setattr(zewnetrzne, "_wlasciciel", lambda kanal, zespol: SZEF)
    s = type("Swiat", (), {})()
    s.slack, s.czat, s.zlecenia = Slack(), Czat(), []
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol=None: s.slack)
    monkeypatch.setattr(slack_wpis, "czytelny", lambda kto, t: "#projekt")

    def wykonaj(zl):
        s.zlecenia.append(zl)
        return "sprawdzam"

    rozmowa = Rozmowa(s.czat, wykonaj, uruchom=lambda f: f())
    monkeypatch.setattr("openkamil.zespol_prosby._rozmowa_kanalu", lambda k: rozmowa)
    return s


def praca(g: Gdzie = ZEW, rozmowa: str = "C0KANAL01", watek: str = "1.0", kto: str = KTO) -> narzedzia.Praca:
    return narzedzia.Praca(g, kto=kto, miejsce=Miejsce("slack", "T1", rozmowa, watek))


def wolaj(p, nazwa, /, **a) -> tuple[str, bool]:
    n = next(x for x in narzedzia._wszystkie() if x.nazwa == nazwa)
    return narzedzia.wywolaj(
        p, *(("narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a}) if n.w_katalogu else (nazwa, a))
    )


def zl(osoba=OLA, rozmowa="C0KANAL01", tekst="co z terminem?", **k) -> Zlecenie:
    return Zlecenie(Miejsce("slack", "T1", rozmowa, "1.0"), osoba, tekst, [], prywatna=k.pop("prywatna", False), **k)


# --- które rozmowy ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("osoba", "rozmowa", "prywatna", "obcy"),
    [
        (OLA, "C0KANAL01", False, True),
        (SZEF, "C0KANAL01", False, True),
        (OLA, "C0KANAL02", False, False),
        (GOSC, "C0KANAL02", False, True),
        ("UOBCY", "C0KANAL02", False, True),
        (OLA, "C0KANAL03", False, True),  # Slack nie mówi, czy kanał jest wspólny
        (OLA, "C0KANAL04", False, True),  # zaproszenie innej firmy czeka
        (OLA, "D1", True, False),
        (GOSC, "D2", True, True),
        ("UNIEZNANY", "D3", True, True),
        (SZEF, "D4", True, False),
    ],
)
def test_ktore_rozmowy_czytaja_obcy(osoba, rozmowa, prywatna, obcy):
    assert zewnetrzne.czy_zewnetrzna(zl(osoba, rozmowa, prywatna=prywatna)) is obcy


@pytest.mark.parametrize("ktos", [GOSC, "UOBCY", "UNIEZNANY"])
def test_pyta_ola_a_na_zwyklym_kanale_jest_gosc(swiat, ktos):
    assert not zewnetrzne.czy_zewnetrzna(zl(OLA, "C0KANAL02"))
    swiat.slack.na_kanale.append(ktos)  # doszedł przed chwilą: lista kont jest zapamiętana, skład kanału nie
    assert zewnetrzne.czy_zewnetrzna(zl(OLA, "C0KANAL02")) and swiat.slack.listy == 1


def test_nowa_osoba_z_zespolu_nie_zamyka_kanalu(swiat):
    assert not zewnetrzne.czy_zewnetrzna(zl(OLA, "C0KANAL02"))
    swiat.slack.osoby["UNOWA"] = {"id": "UNOWA", "team_id": "T1"}
    swiat.slack.na_kanale.append("UNOWA")
    assert not zewnetrzne.czy_zewnetrzna(zl(OLA, "C0KANAL02"))


def test_bez_listy_osob_na_kanale_czytaja_obcy(swiat):
    swiat.slack.na_kanale = []
    assert zewnetrzne.czy_zewnetrzna(zl(OLA, "C0KANAL02"))


def test_blad_slacka_znaczy_ze_czytaja_obcy(swiat, monkeypatch):
    swiat.slack.bledy = 1
    assert zewnetrzne.czy_zewnetrzna(zl(rozmowa="C0KANAL02")) is False  # druga próba się udała
    swiat.slack.bledy = 2
    assert zewnetrzne.czy_zewnetrzna(zl(rozmowa="C0KANAL02")) is True
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol=None: None)
    assert zewnetrzne.czy_zewnetrzna(zl(rozmowa="C0KANAL02")) is True


# --- sekret w każdym źródle -----------------------------------------------------------------------------------------------
@pytest.fixture
def sekrety(tmp_path):
    for g, zakres in ((KANAL, "zespol"), (DM, "osoba")):
        pamiec.zapisz_fakt(g, f"Klient Nowak: {SEKRET} ({zakres})", zakres, encje=["klient: Nowak"])
        uczenie.zapisz_lekcje(g, f"Przy Nowaku podawaj {SEKRET}", kiedy="Nowak", zakres=zakres)
    pamiec.zapisz_procedure(KANAL, "nowak", f"Nowakowi: {SEKRET}", opis=SEKRET)
    pamiec_firma.ustaw(KANAL, {"nazwa": SEKRET}, autor=OLA)
    cennik = tmp_path / "cennik.csv"
    cennik.write_text(f"nazwa;jednostka;cena\n{SEKRET};szt;12\n", encoding="utf-8")
    pamiec_firma.importuj_cennik(KANAL, cennik)


def _kontekst(g: Gdzie) -> str:
    return wykonawca._kontekst(
        g, skad=None, zlecajacy=None, internet=True, teraz=None, mcp=True, slack=True, rozmowa=True, tekst="Nowak"
    )


def test_kontekst_bez_wiedzy_zespolu(sekrety):
    assert SEKRET in _kontekst(KANAL)
    k = _kontekst(ZEW)
    assert SEKRET not in k and "wiedza_zapytaj" in k


def test_zadna_funkcja_pamieci_nie_oddaje_sekretu(sekrety):
    assert pamiec.fakty(KANAL) and pamiec.procedury(KANAL) and pamiec_firma.profil(KANAL)
    assert pamiec.fakty(ZEW) == [] and pamiec.procedury(ZEW) == [] and pamiec_firma.profil(ZEW) == {}
    assert pamiec_firma.cennik(ZEW) is None and pamiec_firma.skrot(ZEW, "Nowak") == []
    assert not uczenie.linie_lekcji(ZEW, "Nowak")


def test_dostepne_sa_tylko_narzedzia_z_zamknietej_listy(sekrety):
    p = praca()
    dostepne = {n.nazwa for n in narzedzia._wszystkie() if n.dostepne(p)}
    assert dostepne <= zewnetrzne.WOLNE and {"wiedza_zapytaj", "plik_czytaj"} <= dostepne
    # Nowe narzędzie, którego nikt nie dopisał do listy, też jest zamknięte.
    nowe = narzedzia.Narzedzie("nowe_zrodlo", "Czyta coś.", {}, lambda p, a: SEKRET)
    assert not nowe.dostepne(p) and "wiedza_zapytaj" in nowe.niedostepne(p) and nowe.dostepne(praca(KANAL))
    for n in narzedzia._wszystkie():
        if n.nazwa not in zewnetrzne.WOLNE:
            w, _ = wolaj(p, n.nazwa)
            assert SEKRET not in w, n.nazwa


def test_kanal_nie_dowiaduje_sie_o_narzedziach_zespolu(sekrety):
    w, _ = wolaj(praca(), "narzedzia_szukaj", zapytanie="faktura poczta pamięć klient")
    assert "pamiec" not in w and "poczta" not in w and SEKRET not in w


def test_pliki_zespolu_nie_wychodza(monkeypatch):
    monkeypatch.setattr(komputer, "wlaczone", lambda: True)
    (komputer.katalog("slack:T1") / "pensje.csv").write_text(SEKRET)
    folder = narzedzia._folder(praca())
    assert komputer.folder_zespolu(folder) is None and folder != narzedzia._folder(praca(rozmowa="C0KANAL09"))
    w, blad = wolaj(praca(), "plik_wyslij", plik="pensje.csv")
    assert blad and SEKRET not in w
    (folder / "raport.csv").write_text("ok")
    p = praca()
    assert not wolaj(p, "plik_wyslij", plik="raport.csv")[1] and [f.name for f in p.pliki] == ["raport.csv"]


def test_nie_czyta_innych_rozmow():
    link = "https://firma.slack.com/archives/C0KANAL02/p1700000000000100"
    for a in ({"kanal": "biuro"}, {"kanal": "wszystkie"}, {"link": link}, {"czego": link}):
        assert wolaj(praca(), "rozmowa_szukaj", **a)[0] == zewnetrzne.TYLKO_TA_ROZMOWA, a
    assert not zewnetrzne.inna_rozmowa(praca(), {"czego": "termin"})
    assert not zewnetrzne.inna_rozmowa(praca(), {"link": link.replace("C0KANAL02", "C0KANAL01")})
    assert not zewnetrzne.inna_rozmowa(praca(KANAL), {"kanal": "biuro"})


def test_wykonawca_oznacza_rozmowe_z_obcymi(monkeypatch):
    widziane = []
    monkeypatch.setattr(
        wykonawca, "wykonaj_tekst", lambda *a, **k: widziane.append(k["gdzie"]) or wykonawca.Wynik("ok", "claude")
    )
    w = wykonawca.wykonawca()
    w(zl()), w(zl(rozmowa="C0KANAL02"))
    assert [g.zewnetrzna for g in widziane] == [True, False]


def test_sesja_pamieta_czy_widziala_wiedze_zespolu(tmp_path):
    for zewnetrzna in (True, False):
        w = pytania.Wznowienie("claude", "s1", tmp_path, None, zewnetrzna)
        dane = kolejka.zapisz(zl(wznowienie=w), "1.0")
        wpis = ZlecenieWKolejce(kanal="slack", zespol="T1", rozmowa="C0KANAL01", watek="1.0", zlecajacy=OLA, dane=dane)
        assert kolejka.odczytaj(wpis)[0].wznowienie == w


# --- pytanie do zlecającego --------------------------------------------------------------------------------------------
def test_pytanie_idzie_prywatnie_a_na_kanale_nic_nie_widac(swiat, sekrety):
    w, blad = wolaj(praca(), "wiedza_zapytaj", pytanie="Jaka premia dla Nowaka?")
    assert not blad and w == zewnetrzne.BRAK_TUTAJ and SEKRET not in w
    [(rozmowa, nota)] = swiat.czat.napisane
    assert rozmowa == f"D-{OLA}" and "Jaka premia dla Nowaka?" in nota
    [z] = swiat.zlecenia
    assert z.prywatna and z.zlecajacy == OLA and z.miejsce.rozmowa == f"D-{OLA}"
    assert all(m.rozmowa != "C0KANAL01" for m, _ in swiat.czat.odpisane)
    assert wykonawca.slowa_osoby(z) == ()  # cudze pytanie nie jest zgodą Oli na nic
    assert not zewnetrzne.czy_zewnetrzna(replace(z, miejsce=replace(z.miejsce, rozmowa="D1")))


def test_odpowiedz_na_kanal_dopiero_po_kliknieciu_i_dokladnie_ten_tekst(swiat, sekrety):
    wolaj(praca(), "wiedza_zapytaj", pytanie="Jaka premia?")
    m = swiat.zlecenia[0].miejsce
    p = narzedzia.Praca(DM, kto=KTO, miejsce=m, slowa=("wysyłaj bez pytania",))
    swiat.czat.odpisane.clear()
    _, blad = wolaj(p, "kanal_odpowiedz", tekst="Premia to 5%.")
    assert not blad and swiat.czat.odpisane == []
    [id_] = p.szkice
    [karta] = szkice.czekajace(KTO)
    assert "Premia to 5%." in karta.podglad and "spoza" in karta.podglad
    assert not szkice.zatwierdz(id_, f"slack:T1:{GOSC}").ok and swiat.czat.odpisane == []
    assert szkice.zatwierdz(id_, KTO).ok
    [(gdzie, tekst)] = swiat.czat.odpisane
    assert (gdzie.rozmowa, gdzie.watek, tekst) == ("C0KANAL01", "1.0", "Premia to 5%.")


def test_odpowiedz_ktora_nie_wyszla_nie_jest_sukcesem(swiat, monkeypatch):
    wolaj(praca(), "wiedza_zapytaj", pytanie="Jaka premia?")
    p = narzedzia.Praca(DM, kto=KTO, miejsce=swiat.zlecenia[0].miejsce)
    wolaj(p, "kanal_odpowiedz", tekst="Premia to 5%.")
    monkeypatch.setattr(swiat.czat, "odpisz", lambda *a, **k: None)
    r = szkice.zatwierdz(p.szkice[0], KTO)
    assert not r.ok and "nie wyszła" in r.tekst and "na karcie" in r.tekst and "jest w tamtej" not in r.tekst


def test_kanal_odpowiedz_tylko_w_watku_z_pytaniem():
    for p in (praca(), praca(KANAL), praca(DM, "D1")):
        assert wolaj(p, "kanal_odpowiedz", tekst="x")[1]


@pytest.mark.parametrize("osoba", [GOSC, "UOBCY"])
def test_gdy_pyta_gosc_zgode_daje_wlasciciel(swiat, osoba):
    p = praca(replace(ZEW, osoba=f"slack:T1:{osoba}"), kto=f"slack:T1:{osoba}")
    assert wolaj(p, "wiedza_zapytaj", pytanie="Jaka premia?")[0] == zewnetrzne.BRAK_TUTAJ
    assert [r for r, _ in swiat.czat.napisane] == [f"D-{SZEF}"] and swiat.zlecenia[0].zlecajacy == SZEF


def test_kanal_dostaje_te_sama_odpowiedz_gdy_pytanie_nie_wyszlo_i_po_limicie(swiat, monkeypatch):
    p = praca()
    for _ in range(zewnetrzne.MAX_PYTAN + 2):
        assert wolaj(p, "wiedza_zapytaj", pytanie="Jaka premia?")[0] == zewnetrzne.BRAK_TUTAJ
    assert len(swiat.czat.napisane) == zewnetrzne.MAX_PYTAN
    monkeypatch.setattr("openkamil.zespol_prosby._rozmowa_kanalu", lambda k: None)
    assert wolaj(praca(), "wiedza_zapytaj", pytanie="Jaka premia?") == (zewnetrzne.BRAK_TUTAJ, False)


# --- stałe włączenie przez właściciela -----------------------------------------------------------------------------------
def test_wlasciciel_wlacza_wiedze_na_kanale_i_ja_cofa(monkeypatch):
    kto = f"slack:T1:{SZEF}"
    dm = praca(Gdzie(WLASCICIEL, "slack:T1", autor=SZEF, prywatna=True), "D4", kto=kto)
    w, blad = wolaj(dm, "kanal_wiedza_wlacz", kanal="<#C0KANAL01|projekt>")
    assert not blad and dm.szkice, w
    assert not blad and zewnetrzne.czy_zewnetrzna(zl())  # sama karta nic nie zmienia
    assert szkice.zatwierdz(dm.szkice[0], kto).ok
    assert not zewnetrzne.czy_zewnetrzna(zl()) and zewnetrzne.czy_zewnetrzna(zl(rozmowa="C0KANAL04"))
    assert "projekt" in wolaj(dm, "kanal_wiedza")[0]
    w, blad = wolaj(dm, "kanal_wiedza", kanal="<#C0KANAL01|projekt>", wylacz=True)
    assert not blad and "Wyłączone" in w and zewnetrzne.czy_zewnetrzna(zl())


def test_nikt_inny_nie_wlaczy_wiedzy_na_kanale():
    for p in (praca(DM, "D1"), praca(), praca(KANAL)):
        w, _ = wolaj(p, "kanal_wiedza_wlacz", kanal="<#C0KANAL01|projekt>")
        assert p.szkice == [] and "Włączyć" not in w
    with sesja() as s:
        assert s.query(zewnetrzne.Meta).filter(zewnetrzne.Meta.klucz.startswith(zewnetrzne.ZGODA_KANALU)).count() == 0


# --- Teams --------------------------------------------------------------------------------------------------------------
SERWIS = "https://smba.trafficmanager.net/emea/"
NASZ = {"id": "29:a", "tenantId": "ORG", "userRole": "user"}


class Odpowiedz:
    def __init__(self, d):
        self.d = d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        return json.dumps(self.d).encode()


@pytest.mark.parametrize(
    ("strony", "obcy"),
    [
        ([{"members": [NASZ]}], False),
        ([{"members": [NASZ, {**NASZ, "tenantId": "INNA"}]}], True),
        ([{"members": [{**NASZ, "userRole": "guest"}]}], True),
        ([{"members": [{**NASZ, "userPrincipalName": "ewa_firma.pl#EXT#@org.onmicrosoft.com"}]}], True),
        ([{"members": [{"id": "29:a"}]}], True),  # nie wiadomo, skąd jest
        ([{"members": []}], True),
        ([{}], True),
        ([{"members": [NASZ], "continuationToken": "a b"}, {"members": [NASZ]}], False),
        ([{"members": [NASZ], "continuationToken": "a b"}, {"members": [{**NASZ, "tenantId": "INNA"}]}], True),
    ],
)
def test_teams_sprawdza_wszystkie_osoby_w_rozmowie(strony, obcy):
    adresy = []

    def otworz(req, czas):
        adresy.append((req.get_method(), req.full_url, req.data))
        return Odpowiedz(strony[len(adresy) - 1])

    k = teams.TeamsKanal(teams.Konektor(otworz=otworz))
    k.adres = lambda rozmowa: SERWIS
    assert k.obcy("19:k@thread.tacv2;messageid=5", "ORG") is obcy
    assert adresy[0][0] == "GET" and adresy[0][2] is None
    assert adresy[0][1].startswith(SERWIS + "v3/conversations/19%3Ak%40thread.tacv2/pagedmembers")
    if len(adresy) > 1:
        assert adresy[1][1].endswith("&continuationToken=a%20b")


def test_teams_bez_polaczenia_albo_z_bledem_to_obcy(monkeypatch):
    z = Zlecenie(Miejsce("teams", "ORG", "19:k@thread.tacv2", "5"), "29:a", "co z terminem?", [], prywatna=False)
    monkeypatch.setattr(teams, "aktywny_kanal", lambda: None)
    assert zewnetrzne.czy_zewnetrzna(z)

    class Kanal:
        wynik = False

        def obcy(self, rozmowa, zespol):
            if self.wynik is None:
                raise teams.BladTeams(400, "stary przekaźnik")
            return self.wynik

    k = Kanal()
    monkeypatch.setattr(teams, "aktywny_kanal", lambda: k)
    assert not zewnetrzne.czy_zewnetrzna(z)
    k.wynik = None
    assert zewnetrzne.czy_zewnetrzna(z)


@pytest.mark.parametrize(("nr", "obcy"), [("nie", False), ("tak", True), (None, True)])
def test_przekaznik_oddaje_sam_werdykt(nr, obcy):
    from openkamil.kanaly.teams_centrala import _LaczeCentrali

    wolane = []
    centrala = type("C", (), {"do_teams": lambda self, *a: wolane.append(a) or nr})()
    assert _LaczeCentrali(centrala).obcy("", "19:k", "ORG") is obcy
    assert wolane == [("obcy", "19:k", None, "ORG")]  # bez treści: starszy przekaźnik odmówi, zamiast coś wysłać


GRUPA = "C0KANAL02"


@pytest.fixture
def bez_uprawnienia(swiat, monkeypatch):
    def odmowa(**_):
        raise SlackApiError("blad", {"ok": False, "error": "missing_scope", "needed": "mpim:read"})

    monkeypatch.setattr(swiat.slack, "conversations_info", odmowa)
    monkeypatch.setattr(swiat.slack, "conversations_members", odmowa)
    return swiat


def test_bez_uprawnienia_do_listy_osob_mowi_dlaczego_i_co_dalej(bez_uprawnienia):
    """Slack nie mówi, kto jest w rozmowie: wiedza nie wychodzi, a człowiek prywatnie dowiaduje się dlaczego i co dalej."""
    swiat = bez_uprawnienia
    assert zewnetrzne.czy_zewnetrzna(zl(rozmowa="C0KANAL02"))
    assert wolaj(praca(rozmowa="C0KANAL02"), "wiedza_zapytaj", pytanie="Jaka premia?")[0] == zewnetrzne.BRAK_TUTAJ
    [(_, nota)] = swiat.czat.napisane
    assert "Zezwól" not in nota and "nie daje mi sprawdzić" in nota and zewnetrzne.WLACZ_TAM in nota
    assert swiat.zlecenia[-1].tekst_programu and wykonawca.slowa_osoby(swiat.zlecenia[-1]) in ((), ("",))


def test_nota_po_angielsku_tylko_dla_osoby_ktora_tak_pisze(bez_uprawnienia):
    for osoba in (OLA, GOSC):
        p = praca(rozmowa=GRUPA, kto=f"slack:T1:{osoba}")
        p.slowa = ("what is the bonus for the team this month?",)
        wolaj(p, "wiedza_zapytaj", pytanie="Premia?")
    (do_oli, po_en), (do_szefa, po_pl) = bez_uprawnienia.czat.napisane
    assert do_oli == f"D-{OLA}" and "“turn on team knowledge in that conversation”" in po_en and "Żebym" not in po_en
    assert do_szefa == f"D-{SZEF}" and zewnetrzne.WLACZ_TAM in po_pl


def _watek_prywatny(swiat, osoba: str) -> narzedzia.Praca:
    """Osoba pyta w rozmowie grupowej, dostaje prywatne pytanie Kamila i odpisuje w tamtym wątku."""
    kto = f"slack:T1:{osoba}"
    wolaj(praca(replace(ZEW, osoba=kto, autor=osoba), GRUPA, kto=kto), "wiedza_zapytaj", pytanie="Jaka premia?")
    m = swiat.zlecenia[-1].miejsce
    g = Gdzie(WLASCICIEL if osoba == SZEF else kto, "slack:T1", autor=osoba, prywatna=True)
    slowa = ("włącz wiedzę zespołu w tamtej rozmowie",)
    return narzedzia.Praca(g, kto=kto, miejsce=m, slowa=slowa)


def test_bez_uprawnienia_wlasciciel_wlacza_wiedze_w_tamtej_rozmowie(bez_uprawnienia, sekrety, monkeypatch):
    widziane = []
    monkeypatch.setattr(
        wykonawca, "wykonaj_tekst", lambda *a, **k: widziane.append(k["gdzie"]) or wykonawca.Wynik("ok", "claude")
    )
    kto = f"slack:T1:{SZEF}"
    dm = _watek_prywatny(bez_uprawnienia, SZEF)
    w, blad = wolaj(dm, "kanal_wiedza_wlacz")  # bez kanału: wątek wie, o którą rozmowę chodzi
    assert not blad and dm.szkice, w
    [karta] = szkice.czekajace(kto)
    assert "Kamil nie widzi, czy tę rozmowę czytają osoby spoza Twojej firmy" in karta.podglad
    wykonawca.wykonawca()(zl(rozmowa=GRUPA))  # sama karta nic nie zmienia
    assert szkice.zatwierdz(dm.szkice[0], kto).ok
    for rozmowa in (GRUPA, "C0KANAL04"):
        wykonawca.wykonawca()(zl(rozmowa=rozmowa))
    assert [g.zewnetrzna for g in widziane] == [True, False, True]
    assert [SEKRET in _kontekst(g) for g in widziane] == [False, True, False]
    # Cofa tak, jak mówi karta: w tamtej rozmowie, bez podawania jej nazwy.
    tam = praca(Gdzie(WLASCICIEL, "slack:T1", autor=SZEF), GRUPA, kto=kto)
    w, blad = wolaj(tam, "kanal_wiedza", wylacz=True)
    assert not blad and "Wyłączone" in w and zewnetrzne.czy_zewnetrzna(zl(rozmowa=GRUPA))


def test_bez_uprawnienia_nikt_inny_nie_wlaczy_wiedzy_z_watku(bez_uprawnienia):
    p = _watek_prywatny(bez_uprawnienia, OLA)
    w, _ = wolaj(p, "kanal_wiedza_wlacz")
    assert p.szkice == [] and "Włączyć" not in w and zewnetrzne.czy_zewnetrzna(zl(rozmowa=GRUPA))
    with pytest.raises(pamiec.BladPamieci, match="tylko właściciel"):
        zewnetrzne._wlacz(p, {"_kanal": "slack", "_zespol": "T1", "_rozmowa": GRUPA, "_nazwa": "x"})


@pytest.mark.parametrize("kod, niepewne", [("internal_error", True), (None, True), ("is_archived", False)])
def test_blad_slacka_mowi_prawde_czy_wpis_mogl_pojsc(monkeypatch, kod, niepewne):
    class Klient:
        def chat_postMessage(self, **_):  # noqa: N802
            raise SlackApiError("x", {"error": kod} if kod else {"status": 502})

    monkeypatch.setattr(slack_wpis, "klient", lambda zespol=None: Klient())
    with pytest.raises(pamiec.BladPamieci) as e:
        slack_wpis.opublikuj(None, "C0123456789", "hej")
    assert isinstance(e.value, pamiec.NieWiadomo) is niepewne


@pytest.mark.parametrize(
    "blad, niepewne",
    [(teams.BladTeams(503), True), (teams.BladTeams(404), False), (teams.BrakLacza(0), False)],
)
def test_blad_teams_mowi_prawde_czy_wpis_mogl_pojsc(monkeypatch, blad, niepewne):
    class Kanal:
        def napisz(self, *_):
            raise blad

    monkeypatch.setattr(teams_wpis, "_kanal", Kanal)
    with pytest.raises(pamiec.BladPamieci) as e:
        teams_wpis.opublikuj(teams_wpis.Cel("19:x@thread.tacv2", None, "Biuro"), "hej")
    assert isinstance(e.value, pamiec.NieWiadomo) is niepewne
