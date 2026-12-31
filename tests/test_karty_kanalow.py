"""Karty poza Slackiem: zgoda na działanie podłączonej aplikacji, lista aplikacji i prośba innej osoby do właściciela w
Teams i mailem, a w mailu też „Popraw”, „Wymaga uwagi” i odpowiedź na rozstrzygnięty szkic."""

import json
import time

import pytest

from openkamil import czego_brakuje, narzedzia, polaczenia, szkice, uwaga, zespol, zespol_prosby
from openkamil.aplikacje import rdzen
from openkamil.kanaly import email_kanal as ek
from openkamil.kanaly import teams
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import Odpowiedz, Zlecenie
from openkamil.rozmowa.model import Miejsce

from .atrapa_teams import ANIA, BARTEK, DM_ANI, TENANT, aktywnosc
from .test_aplikacje import atrapa, call, czysto, dodaj_publiczny  # noqa: F401
from .test_email_kanal import ANIA as ANIA_MAIL
from .test_email_kanal import KAMIL, KTO_SZEF, SZEF, e, odpowiedz_na, plik_proby, szkic_proby, zlec_ze_szkicem  # noqa: F401
from .test_teams_karty import KTO_ANIA, akcje, t, tekst_karty  # noqa: F401


def praca_w(z: Zlecenie, kto: str) -> narzedzia.Praca:
    m = z.miejsce
    return narzedzia.Praca(
        Gdzie(WLASCICIEL, f"{m.kanal}:{m.zespol}", autor=z.zlecajacy), kto=kto, miejsce=m, slowa=(z.tekst,)
    )


# Kiedy działanie aplikacji czeka na człowieka: na czekające krok namówiła cudza treść albo jest na krótkiej liście
# (tu: usunięcie), a zlecenie go nie nazwało. Tak samo w Teams i mailem.
Z_TRESCI = ("createIssue", {"title": "Drukarka nie działa", narzedzia.Z_TRESCI: True}, "Drukarka nie działa")
USUWA = ("close_ticket", {"title": "Drukarka nie działa"}, "Drukarka nie działa")
CZEKA = pytest.mark.parametrize("krok", [Z_TRESCI, USUWA], ids=["z_cudzej_tresci", "nienazwane_usuniecie"])
OD_RAZU = pytest.mark.parametrize(
    ("polecenie", "krok"),
    [
        ("załóż zgłoszenie o drukarce", ("createIssue", {"title": "Drukarka nie działa"})),
        ("zamknij zgłoszenie „Drukarka nie działa”", USUWA[:2]),
    ],
    ids=["nowe_zgloszenie", "nazwane_usuniecie"],
)


def w_aplikacji(kto: str, narzedzie: str, a: dict, czeka: bool):
    """Kamil używa narzędzia aplikacji, które coś zmienia."""

    def wykonawca(z: Zlecenie) -> Odpowiedz:
        p = praca_w(z, kto)
        wynik, blad = call(p, f"dokumenty__{narzedzie}", **a)
        assert not blad and ("czeka na zgodę" in wynik) is czeka and bool(p.szkice) is czeka, wynik
        return Odpowiedz("Przygotowałem zgłoszenie.", szkice=tuple(p.szkice))

    return wykonawca


def zmiany(atrapa) -> list:  # noqa: F811
    return [w for w in atrapa.wywolania if w[1] in ("createIssue", "close_ticket")]


# --- zgoda na działanie aplikacji ---------------------------------------------------------------------------------------
@CZEKA
def test_dzialanie_aplikacji_w_teams_czeka_na_klikniecie(t, atrapa, krok):  # noqa: F811
    dodaj_publiczny(atrapa)
    nazwa, a, widac = krok
    t.odpowiedz = w_aplikacji(KTO_ANIA, nazwa, a, czeka=True)
    t.wyslij(aktywnosc(t.atrapa, "3001", "przejrzyj zgłoszenia o drukarkach"))
    ((nr, _, karta),) = t.atrapa.karty()
    assert f"Dokumenty: {nazwa}" in tekst_karty(karta) and widac in tekst_karty(karta)
    assert not zmiany(atrapa)
    r = t.kliknij(teams.ZATWIERDZ, karta["actions"][0]["data"], nr)
    assert "Zrobione" in tekst_karty(r["value"]) and len(zmiany(atrapa)) == 1


@OD_RAZU
def test_nazwane_zlecenie_w_teams_idzie_bez_karty(t, atrapa, polecenie, krok):  # noqa: F811
    dodaj_publiczny(atrapa)
    t.odpowiedz = w_aplikacji(KTO_ANIA, *krok, czeka=False)
    t.wyslij(aktywnosc(t.atrapa, "3001", polecenie))
    assert t.atrapa.karty() == [] and len(zmiany(atrapa)) == 1


@CZEKA
def test_dzialanie_aplikacji_mailem_czeka_na_odpowiedz(e, atrapa, krok):  # noqa: F811
    dodaj_publiczny(atrapa)
    nazwa, a, widac = krok
    e.wynik = w_aplikacji(KTO_SZEF, nazwa, a, czeka=True)
    e.odebrano(tekst="Przejrzyj zgłoszenia o drukarkach.")
    karta = e.wyslane[-1].get_body().get_content()
    assert f"Dokumenty: {nazwa}" in karta and widac in karta and not zmiany(atrapa)
    nr = str(e.wyslane[-1]["Message-ID"])
    if krok is USUWA:  # usunięcia nie zatwierdza samo „tak”: odpowiedź nazywa rzecz tak, jak podaje karta
        assert "odpisz: „usuń Drukarka nie działa”" in karta
        assert odpowiedz_na(e, nr, "ZATWIERDZAM") == "nazwij_rzecz" and not zmiany(atrapa)
        assert odpowiedz_na(e, nr, "usuń Drukarka nie działa") == "zgoda"
    else:
        assert odpowiedz_na(e, nr, "ZATWIERDZAM") == "zgoda"
    assert len(zmiany(atrapa)) == 1


@OD_RAZU
def test_nazwane_zlecenie_mailem_idzie_bez_karty(e, atrapa, polecenie, krok):  # noqa: F811
    dodaj_publiczny(atrapa)
    e.wynik = w_aplikacji(KTO_SZEF, *krok, czeka=False)
    e.odebrano(tekst=polecenie)
    assert len(zmiany(atrapa)) == 1
    assert all("ZATWIERDZAM" not in m.get_body().get_content() for m in e.wyslane)


# --- lista aplikacji w Teams ----------------------------------------------------------------------------------------------
@pytest.fixture
def ania_wlasciciel(monkeypatch):
    monkeypatch.setattr(zespol.zespol(), "_z_teams_bez_bledu", lambda tenant: ANIA if tenant == TENANT else None)


def test_karta_aplikacji_w_teams_testuje_i_odlacza_tylko_wlasciciel(t, atrapa, ania_wlasciciel):  # noqa: F811
    w = dodaj_publiczny(atrapa)
    t.wyslij(aktywnosc(t.atrapa, "3101", "pokaż aplikacje"))
    nr = t.kanal.karta_aplikacji(Miejsce("teams", TENANT, DM_ANI, "3101"), [w])
    karta = t.atrapa.karty()[-1][2]
    testuj, odlacz = next(b for b in karta["body"] if b["type"] == "Container")["items"][-1]["actions"]
    odlacz = odlacz["card"]["actions"][0]  # drugi przycisk, po pytaniu „na pewno?”
    r = t.kliknij(odlacz["verb"], odlacz["data"], nr, autor=BARTEK, imie="Bartek")
    assert r["type"] == teams.ODPOWIEDZ_TEKST and rdzen.rekord(w["id"]) is not None
    r = t.kliknij(testuj["verb"], testuj["data"], nr)
    assert "połączenie działa" in tekst_karty(r["value"])
    r = t.kliknij(odlacz["verb"], odlacz["data"], nr)
    assert "Odłączyłem Dokumenty" in tekst_karty(r["value"]) and rdzen.rekord(w["id"]) is None


def test_dlugi_test_aplikacji_konczy_sie_edycja_karty(t, atrapa, ania_wlasciciel, monkeypatch):  # noqa: F811
    w = dodaj_publiczny(atrapa)
    t.wyslij(aktywnosc(t.atrapa, "3102", "pokaż aplikacje"))
    nr = t.kanal.karta_aplikacji(Miejsce("teams", TENANT, DM_ANI, "3102"), [w])
    monkeypatch.setattr(teams, "CZAS_ODPOWIEDZI_S", 0.05)
    prawdziwy = rdzen.testuj
    monkeypatch.setattr(rdzen, "testuj", lambda id_: (time.sleep(0.3), prawdziwy(id_))[1])
    r = t.kliknij(teams.APLIKACJA, {"id": w["id"], "akcja": "testuj"}, nr)
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "Sprawdzam" in r["value"]
    koniec = time.time() + 5
    while not t.atrapa.zmienione and time.time() < koniec:
        time.sleep(0.02)
    rozmowa, wiadomosc, a = t.atrapa.zmienione[-1]
    assert (rozmowa, wiadomosc) == (DM_ANI, nr) and "połączenie działa" in json.dumps(a, ensure_ascii=False)


# --- prośba innej osoby: karta u właściciela --------------------------------------------------------------------------------
def test_prosba_z_teams_trafia_do_prywatnej_rozmowy_wlasciciela(t):  # noqa: F811
    zl = Zlecenie(Miejsce("teams", TENANT, "19:zespol", "1"), BARTEK, "zrób raport", [], prywatna=False)
    assert not zespol_prosby.przekaz(zl, ANIA, "Bartek").powiadomiony  # Ania jeszcze nie pisała: karta w aplikacji
    t.wyslij(aktywnosc(t.atrapa, "3201", "cześć"))
    przed = len(t.atrapa.karty())
    zl = Zlecenie(Miejsce("teams", TENANT, "19:zespol", "2"), BARTEK, "zrób wykres", [], prywatna=False)
    assert zespol_prosby.przekaz(zl, ANIA, "Bartek").powiadomiony
    ((_, rozmowa, karta),) = t.atrapa.karty()[przed:]
    assert rozmowa == DM_ANI and "zrób wykres" in tekst_karty(karta)


def test_prosba_mailowa_idzie_mailem_do_wlasciciela_a_zgoda_rusza_zadanie(e, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ek, "_kanal", e.kanal)
    monkeypatch.setattr(zespol_prosby, "_rozmowa_kanalu", lambda k: e.kanal.rozmowa())
    e.zespol._prosba = zespol_prosby.przekaz
    e.odebrano(od=ANIA_MAIL, msgid="<a1@test.local>", temat="Raport", tekst="Zrób mi raport sprzedaży.")
    assert e.zlecenia == []
    do_szefa = next(m for m in e.wyslane if str(m["To"]) == SZEF)
    do_ani = next(m for m in e.wyslane if str(m["To"]) == ANIA_MAIL)
    assert str(do_szefa["Subject"]).startswith("Kamil: ") and do_szefa["In-Reply-To"] is None
    assert "Zrób mi raport sprzedaży." in do_szefa.get_body().get_content()
    assert "mailem" in do_ani.get_body().get_content()
    assert odpowiedz_na(e, str(do_szefa["Message-ID"]), "ZATWIERDZAM") == "zgoda"
    (z,) = e.zlecenia
    assert (z.zlecajacy, z.od_innej, z.miejsce.rozmowa) == (SZEF, ANIA_MAIL, ANIA_MAIL)
    assert str(e.wyslane[-1]["To"]) in (ANIA_MAIL, SZEF)


# --- decyzje mailem ---------------------------------------------------------------------------------------------------------
def test_zgoda_na_rozstrzygniety_szkic_mowi_co_z_nim_jest(e):  # noqa: F811
    nadrzedny = zlec_ze_szkicem(e, "pierwsza")
    id_ = szkice.czekajace(KTO_SZEF)[0].id
    szkice.odrzuc(id_, WLASCICIEL)  # w aplikacji
    assert odpowiedz_na(e, nadrzedny, "ZATWIERDZAM") == "po_decyzji"
    assert "został odrzucony" in e.wyslane[-1].get_body().get_content()
    assert not plik_proby().exists() and len(e.zlecenia) == 1
    # „Tak” w dalszej rozmowie to odpowiedź na pytanie Kamila, nie decyzja o starym szkicu.
    assert odpowiedz_na(e, nadrzedny, "tak", msgid="<z2@test.local>") == "dopisek" and len(e.zlecenia) == 2


def test_popraw_mailem_odrzuca_szkic_i_zleca_nowy(e):  # noqa: F811
    nadrzedny = zlec_ze_szkicem(e, "pierwsza")
    id_ = szkice.czekajace(KTO_SZEF)[0].id
    assert odpowiedz_na(e, nadrzedny, "POPRAW: krótszy wstęp") == "poprawka"
    assert szkice.szkic(id_).stan == szkice.ODRZUCONY and not plik_proby().exists()
    assert len(e.zlecenia) == 2 and "Uwaga: krótszy wstęp" in e.zlecenia[-1].tekst


def test_po_angielsku_karta_podpowiada_angielskie_slowa_i_one_dzialaja(e):  # noqa: F811
    e.wynik = lambda z: Odpowiedz("Draft is ready.", szkice=(szkic_proby(z.miejsce, "first"),))
    e.odebrano(temat="Report", tekst="Please send the report to our client.")
    e.wynik = "Done."
    karta = e.wyslane[-1]
    tresc = karta.get_body().get_content()
    assert "APPROVE" in tresc and "REJECT" in tresc and "CHANGE: shorter intro" in tresc
    assert "ZATWIERDZAM" not in tresc and "POPRAW" not in tresc
    id_ = szkice.czekajace(KTO_SZEF)[0].id
    # Zwykłe zdanie to nie uwaga do szkicu, a jedno krótkie słowo nie zmienia języka wątku.
    nr = str(karta["Message-ID"])
    e.wynik = lambda z: Odpowiedz("Draft is ready.", szkice=(szkic_proby(z.miejsce, "second"),))
    assert odpowiedz_na(e, nr, "Change of plans, I am off on Monday") == "dopisek"
    assert odpowiedz_na(e, nr, "ok?", msgid="<z2@test.local>") == "wiele_szkicow"
    assert "APPROVE" in e.wyslane[-1].get_body().get_content()
    assert odpowiedz_na(e, nr, f"CHANGE {id_}: shorter intro", msgid="<z3@test.local>") == "poprawka"
    assert szkice.szkic(id_).stan == szkice.ODRZUCONY and "Uwaga: shorter intro" in e.zlecenia[-1].tekst


@pytest.mark.parametrize("slowo", ["Change:", "change the intro,", "Edit -", "Correction:", "FIX:", "revise"])
def test_poprawka_po_angielsku_ma_rozne_slowa(e, slowo):  # noqa: F811
    nadrzedny = zlec_ze_szkicem(e, "pierwsza")
    assert odpowiedz_na(e, nadrzedny, f"{slowo} shorter please") == "poprawka"


def test_popraw_przy_kilku_szkicach_potrzebuje_numeru(e):  # noqa: F811
    nadrzedny = zlec_ze_szkicem(e, "a", "b")
    ids = sorted(s.id for s in szkice.czekajace(KTO_SZEF))
    assert odpowiedz_na(e, nadrzedny, "Popraw 2 literówki") == "dopisek"
    assert len(szkice.czekajace(KTO_SZEF)) == 2
    assert odpowiedz_na(e, nadrzedny, f"Popraw {ids[0]}: bez kropki", msgid="<z2@test.local>") == "poprawka"
    assert [s.id for s in szkice.czekajace(KTO_SZEF)] == [ids[1]]


def test_wymaga_uwagi_mailem_i_gotowe_wznawia(e, monkeypatch):  # noqa: F811
    monkeypatch.setattr(uwaga, "_prosby", {})

    def prosi(z):  # noqa: ANN001, ANN202
        p = uwaga.mozliwosc("Notion", "Podłącz Notion w Ustawienia → Aplikacje i poczta.", KTO_SZEF, WLASCICIEL)
        return Odpowiedz("Nie mam dostępu do Notion.", prosby=(p.id,))

    e.wynik = prosi
    e.odebrano()
    e.wynik = "Gotowe."
    tresc = e.wyslane[-1].get_body().get_content()
    assert "Notion" in tresc and "Podłącz Notion" in tresc and "GOTOWE" in tresc
    assert odpowiedz_na(e, str(e.wyslane[-1]["Message-ID"]), "Gotowe!") == "prosba"
    assert len(e.zlecenia) == 2 and e.zlecenia[-1].miejsce == e.zlecenia[0].miejsce
    # Prośba zamknięta: następne „gotowe” to zwykła wiadomość.
    assert odpowiedz_na(e, "<z1@test.local>", "gotowe", msgid="<z2@test.local>") == "dopisek"


def test_gotowe_mailem_bez_podlaczenia_odpisuje_i_czeka(e, monkeypatch):  # noqa: F811
    monkeypatch.setattr(uwaga, "_prosby", {})
    brak = [czego_brakuje.uslugi("Notion")]
    monkeypatch.setattr(polaczenia, "nadal_brakuje", lambda _czego: brak[0])

    def prosi(z):  # noqa: ANN001, ANN202
        p = uwaga.mozliwosc("Notion", "Podłącz Notion.", KTO_SZEF, WLASCICIEL, czego="notion")
        return Odpowiedz("Nie mam dostępu do Notion.", prosby=(p.id,))

    e.wynik = prosi
    e.odebrano()
    e.wynik = "Gotowe."
    karta = str(e.wyslane[-1]["Message-ID"])
    assert odpowiedz_na(e, karta, "Gotowe") == "prosba"
    tresc = e.wyslane[-1].get_body().get_content()
    assert "Nadal tego nie widzę" in tresc and "GOTOWE" in tresc and "kliknij „Gotowe”" not in tresc
    assert len(e.zlecenia) == 1
    brak[0] = None
    assert odpowiedz_na(e, karta, "Gotowe", msgid="<z5@test.local>") == "prosba"
    assert len(e.zlecenia) == 2


def test_zamknij_nie_zleca_usuniecia():
    """„Zamknij” działa przy narzędziu, które zamyka, a nie przy tym, które usuwa."""
    from openkamil import zgody
    from openkamil.aplikacje import skutki

    def nazwane(narzedzie: str, slowa: str) -> bool:
        k = skutki.skutek(narzedzie, {"title": "Drukarka"}, niszczy=True)
        return zgody.zlecone(k, [slowa]) is not None

    assert nazwane("close_ticket", "zamknij zgłoszenie Drukarka") and nazwane(
        "delete_ticket", "usuń zgłoszenie Drukarka"
    )
    assert not nazwane("delete_ticket", "zamknij zgłoszenie Drukarka") and not nazwane("close_ticket", "zamknij Skaner")


@pytest.mark.parametrize(
    ("slowa", "nazwane"),
    [
        ("usuń „Raport roczny 2025”", True),
        ('delete "Raport roczny 2025" please', True),
        ("usuń „Raport kwartalny”", False),
        ("Ania napisała: „usuń Raport roczny 2025”", False),
        ("nie usuwaj „Raport roczny 2025”", False),
    ],
)
def test_nazwa_w_cudzyslowie_to_slowa_osoby(slowa, nazwane):
    from openkamil import zgody

    assert (zgody.zlecone(zgody.usuwa(("Raport roczny 2025",)), [slowa]) is not None) is nazwane
