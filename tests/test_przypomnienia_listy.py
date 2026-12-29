"""Pilnowanie terminów z listy (przypomnienia_listy.py): jedna zgoda, każdy dostaje prywatnie tylko swoje zadania i odhacza
je na miejscu. Slack jest na niby, ale odrzuca złe bloki tak jak prawdziwy i pamięta każdą wiadomość."""

import json
import threading
from datetime import UTC, date, datetime, timedelta
from urllib.error import URLError

import pytest

from openkamil import kopia_danych, listy, narzedzia, rutyny, szkice
from openkamil import przypomnienia_listy as pl
from openkamil import przypomnienia_narzedzia as pn
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.kanaly import slack_przypomnienia
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny.pora import POLSKA, rozpoznaj
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_tablica import _wiersz, b, lista, napisy, pola, praca, zapisz, zmien, zrobione  # noqa: F401
from tests.test_zbieranie import SZEF, biuro, tresc  # noqa: F401

DNI = [
    {"Zadanie": "Wysłać umowę", "Kto": "Ania", "Do kiedy": "2026-12-14", "Zrobione": False, "Notatka": "pilne"},
    {"Zadanie": "Zamówić stoły", "Do kiedy": "2026-12-16", "Zrobione": False},
    {"Zadanie": "Policzyć budżet", "Kto": "Bob", "Do kiedy": "2026-12-17", "Zrobione": False},
    {"Zadanie": "Zaprosić gości", "Kto": "Ewa", "Do kiedy": "2026-12-15", "Zrobione": True},
    {"Zadanie": "Wydrukować plakaty", "Kto": "Ania i Bob", "Do kiedy": "2026-12-16", "Zrobione": False},
    {"Zadanie": "Podsumować targi", "Kto": "Ania", "Do kiedy": "2027-01-20", "Zrobione": False},
]


def prosba(p=None, **a):
    p = p or praca("D_U_SZEF")
    wynik, zle = narzedzia.wywolaj(p, pn.PRZYPOMINAJ, {"lista": "Targi"} | a)
    assert not zle, wynik
    return max((s for s in szkice.czekajace(p.kto) if s.narzedzie == pn.PRZYPOMINAJ), key=lambda s: s.id)


def nie(p=None, **a) -> str:
    wynik, zle = narzedzia.wywolaj(p or praca("D_U_SZEF"), pn.PRZYPOMINAJ, {"lista": "Targi"} | a)
    assert zle, wynik
    return wynik


def pilnuj(b, p=None, **a) -> int:  # noqa: F811
    p = p or praca("D_U_SZEF")
    wynik = szkice.zatwierdz(prosba(p, **a).id, p.kto)
    assert "stałe zadanie nr" in str(wynik), wynik
    (id_,) = pl.moje("slack", "T1", "U_SZEF", listy.moje(p.gdzie, p.miejsce)[0].id)
    b.slack.wiadomosci.clear()
    return id_


def do(b, dzien: int, godzina: int = 9, minuta: int = 1) -> None:  # noqa: F811
    """Zegar idzie do tej chwili grudnia 2026 (czas polski), spojrzenie po spojrzeniu."""
    koniec = datetime(2026, 12, dzien, godzina - 1, minuta, tzinfo=UTC)
    while b.zegar.teraz < koniec:
        b.zegar.teraz = min(koniec, b.zegar.teraz + timedelta(minutes=30))
        b.h.krok()


def przyciski(w: dict) -> dict[str, dict]:
    czesci = [e for x in w["blocks"] if x["type"] == "actions" for e in x["elements"]]
    return {e["text"]["text"]: e for e in czesci if e["type"] == "button"}


def zadania(w: dict) -> set[str]:
    return set(napisy(w))


def body(w: dict, osoba: str, akcja: dict) -> dict:
    return {
        "user": {"id": osoba},
        "team": {"id": "T1"},
        "container": {"channel_id": w["channel"], "message_ts": w["ts"]},
        "message": {"ts": w["ts"], "blocks": w["blocks"]},
        "actions": [akcja],
    }


_czas = iter(range(1, 100_000))


def odhacz(b, w: dict, nr: int, osoba: str | None = None) -> None:  # noqa: F811
    e = next(e for e in pola(w) if any(o["value"] == str(nr) for o in e["options"]))
    wybrane = {int(o["value"]) for o in e.get("initial_options", [])} ^ {nr}
    opcje = [o for o in e["options"] if int(o["value"]) in wybrane]
    a = {"action_id": e["action_id"], "block_id": e["block_id"], "selected_options": opcje}
    slack_przypomnienia.odhacz(body(w, osoba or w["channel"][2:], a | {"action_ts": str(next(_czas))}), b.slack)


def cicho(b, w: dict, osoba: str | None = None, napis: str = "Nie przypominaj") -> None:  # noqa: F811
    e = przyciski(w)[napis]
    a = {"action_id": e["action_id"], "value": e["value"]}
    slack_przypomnienia.cicho(body(w, osoba or w["channel"][2:], a), b.slack)


def rutyna(id_: int) -> Rutyna:
    with sesja() as s:
        return s.get(Rutyna, id_)


# --- zgoda ----------------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_karta_mowi_komu_kiedy_i_o_czym_a_bez_zgody_nic_nie_wychodzi(b):  # noqa: F811
    lista(DNI)
    t = prosba().podglad
    for slowo in ("Lista: Targi", "Ania Nowak (3), Bob Lis (2)", "pokażę tylko Tobie (teraz: 1)", "dni robocze",
                  "dzień przed terminem", "najwyżej jedną wiadomość dziennie", "Nowa osoba", "Notatka"):  # fmt: skip
        assert slowo in t, t
    assert "Ewa" not in t  # jej zadanie jest zrobione
    do(b, 17)
    assert b.slack.wiadomosci == []


def test_karta_po_angielsku_jest_cala_po_angielsku(b, monkeypatch):  # noqa: F811
    monkeypatch.setattr(narzedzia.Praca, "en", True)
    lista(DNI)
    b.slack.konta = {"U_BOB": {"is_stranger": True}}
    sz = prosba(kiedy="every weekday at 9")
    for slowo in (
        "List: Targi",
        "Who gets reminders",
        "Bob Lis (this person is outside",
        "one day before",
        "at most one private message",
    ):
        assert slowo in sz.podglad, sz.podglad
    for polskie in ("Komu", "Kiedy:", "zadania", "konto", "dni"):
        assert polskie not in sz.podglad, sz.podglad


@pytest.mark.usefixtures("najpierw_karta")
def test_kazdy_dostaje_raz_tylko_swoje_a_reszte_widzi_ten_kto_prosi(b):  # noqa: F811
    lista(DNI)
    pilnuj(b)
    do(b, 16, 12)
    (ania,), (bob,), (szef,) = b.slack.u("U_ANIA"), b.slack.u("U_BOB"), b.slack.u("U_SZEF")
    assert zadania(ania) == {"Wysłać umowę", "Wydrukować plakaty"}
    assert zadania(bob) == {"Policzyć budżet", "Wydrukować plakaty"}
    assert zadania(szef) == {"Zamówić stoły"}
    assert "na prośbę <@U_SZEF>" in tresc(ania) and "Ania" not in str(napisy(ania))
    assert "na Twoją prośbę" in tresc(szef) and "nie ma osoby" in tresc(szef)
    assert "Po terminie" in tresc(ania) and b.slack.u("U_EWA") == []


def test_piatek_obejmuje_weekend_i_poniedzialek_a_cisza_gdy_nic_pilnego(b):  # noqa: F811
    lista([
        {"Zadanie": "Sobota", "Kto": "Ania", "Do kiedy": "2026-12-19", "Zrobione": False},
        {"Zadanie": "Poniedziałek", "Kto": "Ania", "Do kiedy": "2026-12-21", "Zrobione": False},
        {"Zadanie": "Wtorek", "Kto": "Ania", "Do kiedy": "2026-12-22", "Zrobione": False},
    ])  # fmt: skip
    id_ = pilnuj(b)
    do(b, 17, 12)
    assert b.slack.wiadomosci == [] and rutyna(id_).wynik == "bez_zmian"
    do(b, 18, 12)
    (w,) = b.slack.u("U_ANIA")
    assert zadania(w) == {"Sobota", "Poniedziałek"}
    do(b, 20, 20)
    assert len(b.slack.wiadomosci) == 1


def test_do_kiedy_liczy_od_nastepnego_przypomnienia():
    w_pn = rozpoznaj("w poniedziałki o 8")
    pn_8 = datetime(2026, 12, 14, 7, 0, 5, tzinfo=UTC)
    assert pl.do_kiedy(w_pn, pn_8, POLSKA, 0) == date(2026, 12, 20)
    assert pl.do_kiedy(w_pn, pn_8, POLSKA, 3) == date(2026, 12, 23)


@pytest.mark.parametrize(
    ("komorka", "ma_byc"),
    [("Ania, Bob i Ewa", ["Ania", "Bob", "Ewa"]), ("@Ania Nowak", ["Ania Nowak"]), ("<@U_ANIA|ania> <@U_BOB>", ["U_ANIA", "U_BOB"]),
     ("", []), ("Ania / Bob", ["Ania", "Bob"]), ("Igor Ilski", ["Igor Ilski"])],
)  # fmt: skip
def test_imiona_z_komorki(komorka, ma_byc):
    assert pl.imiona(komorka) == ma_byc


@pytest.mark.usefixtures("najpierw_karta")
def test_tylko_do_mnie_i_tylko_wybrani(b):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b, wszystko_do_mnie=True)
    do(b, 16, 12)
    assert zadania(b.slack.u("U_SZEF")[0]) == {"Wysłać umowę", "Zamówić stoły", "Policzyć budżet", "Wydrukować plakaty"}
    assert "Ania" in str(napisy(b.slack.u("U_SZEF")[0])) and len(b.slack.wiadomosci) == 1
    assert "pomijam" in prosba(komu=["@Bob Lis"]).podglad
    nowe = pilnuj(b, komu=["@Bob Lis"])
    assert nowe != id_ and rutyna(id_) is None  # druga zgoda zastępuje pierwszą
    do(b, 17, 12)
    assert {w["channel"] for w in b.slack.wiadomosci} == {"D_U_BOB"}


@pytest.mark.usefixtures("najpierw_karta")
def test_niejasne_imie_pokazuje_droge_dalej(b):  # noqa: F811
    lista([*DNI, {"Zadanie": "Kawa", "Kto": "biuro", "Do kiedy": "2026-12-16", "Zrobione": False}])
    w = nie()
    assert "„biuro”" in w and "kto_to" in w and "pomiń" in w
    pilnuj(b, kto_to=["biuro = pomiń", "Bob = @Ewa Kot"])
    do(b, 16, 12)
    assert zadania(b.slack.u("U_EWA")[0]) == {"Policzyć budżet", "Wydrukować plakaty"} and b.slack.u("U_BOB") == []
    assert "Kawa" in zadania(b.slack.u("U_SZEF")[0]) and "karcie zgody" not in tresc(b.slack.u("U_SZEF")[0])


def test_braki_na_liscie_i_zla_pora_mowia_co_zrobic(b):  # noqa: F811
    ks = [{"nazwa": "Zadanie", "typ": "tekst"}, {"nazwa": "Kto", "typ": "tekst"}]
    lista([{"Zadanie": "A", "Kto": "Ania"}], nazwa="Goła", kolumny=ks)
    w = nie(lista="Goła")
    assert "odhaczania" in w and "z datą" in w and "lista_zmien" in w
    lista([x | {"Kto": None} for x in DNI])
    assert "lista_zapisz" in nie() and "wszystko_do_mnie" in nie()
    assert "przypomnienie_ustaw" in nie(kiedy="jutro o 9", wszystko_do_mnie=True)
    assert "raz dziennie" in nie(kiedy="co 15 minut", wszystko_do_mnie=True)
    assert szkice.czekajace(SZEF) == []


def test_osoba_spoza_firmy_i_wylaczone_konto_nic_nie_dostaja(b):  # noqa: F811
    lista(DNI)
    b.slack.konta = {"U_ANIA": {"team_id": "T_INNA"}, "U_BOB": {"is_restricted": True}}
    assert "spoza firmy" in nie() and "wszystko_do_mnie" in nie()
    b.slack.konta.pop("U_BOB")
    assert "Do tych osób nie napiszę: Ania Nowak (to osoba spoza firmy)" in prosba().podglad
    pilnuj(b)
    b.slack.konta["U_BOB"] = {"deleted": True}  # odszedł już po zgodzie
    do(b, 16, 12)
    (w,) = b.slack.wiadomosci
    assert w["channel"] == "D_U_SZEF" and "Bob Lis (to konto jest wyłączone)" in tresc(w)
    assert zadania(w) == {"Wysłać umowę", "Zamówić stoły", "Policzyć budżet", "Wydrukować plakaty"}
    do(b, 17, 12)
    assert "wyłączone" not in tresc(b.slack.u("U_SZEF")[1])  # raz wystarczy


@pytest.mark.usefixtures("najpierw_karta")
def test_nowa_osoba_na_liscie_nie_dostaje_nic_bez_nowej_zgody(b):  # noqa: F811
    w = lista(DNI)
    pilnuj(b)
    zapisz(w, [{"Zadanie": "Zdjęcia", "Kto": "Ewa", "Do kiedy": "2026-12-16", "Zrobione": False},
               {"Zadanie": "Parking", "Kto": "Bob", "Do kiedy": "2026-12-16", "Zrobione": False}])  # fmt: skip
    do(b, 17, 12)
    assert b.slack.u("U_EWA") == [] and "Parking" in zadania(b.slack.u("U_BOB")[0])
    pierwsza, druga = b.slack.u("U_SZEF")
    assert "karcie zgody: Ewa" in tresc(pierwsza) and "Zdjęcia" in zadania(pierwsza)
    assert "karcie zgody" not in tresc(druga) and "Zdjęcia" in zadania(druga)


# --- odhaczanie -----------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_odhaczenie_zmienia_liste_i_te_sama_wiadomosc(b):  # noqa: F811
    w = lista(DNI)
    pilnuj(b)
    do(b, 16)
    (ania,) = b.slack.u("U_ANIA")
    odhacz(b, ania, 1)
    assert zrobione(w) == {1, 4} and len(b.slack.u("U_ANIA")) == 1
    assert "Zrobione* (1)" in tresc(ania) and zadania(ania) == {"Wysłać umowę", "Wydrukować plakaty"}
    odhacz(b, ania, 5)
    assert "Wszystko zrobione." in tresc(ania)
    odhacz(b, ania, 1)  # pomyłka: odznaczenie wraca na listę
    assert zrobione(w) == {4, 5}
    do(b, 17)
    assert zadania(b.slack.u("U_ANIA")[1]) == {"Wysłać umowę"}
    assert b.slack.szeptem == []


@pytest.mark.usefixtures("najpierw_karta")
def test_dwie_osoby_klikaja_naraz_i_nic_nie_ginie(b):  # noqa: F811
    w = lista(DNI)
    pilnuj(b)
    do(b, 16)
    (ania,), (bob,) = b.slack.u("U_ANIA"), b.slack.u("U_BOB")
    watki = [threading.Thread(target=odhacz, args=(b, *x)) for x in ((ania, 1), (bob, 3), (bob, 5))]
    [t.start() for t in watki]
    [t.join() for t in watki]
    assert zrobione(w) == {1, 3, 4, 5}


@pytest.mark.usefixtures("najpierw_karta")
def test_obcy_i_zadanie_ktore_zmienilo_osobe(b):  # noqa: F811
    w = lista(DNI)
    pilnuj(b)
    do(b, 16)
    (ania,) = b.slack.u("U_ANIA")
    odhacz(b, ania, 1, osoba="U_EWA")
    assert zrobione(w) == {4} and b.slack.szeptem.pop() == ("U_EWA", pl.NIE_TWOJE)
    with sesja() as s:
        x = _wiersz(s, w.id, 5)
        x.dane = json.dumps(json.loads(x.dane) | {"Kto": "Bob"})
    odhacz(b, ania, 1)
    assert zadania(ania) == {"Wysłać umowę"}
    b.slack.konta["U_ANIA"] = {"deleted": True}
    odhacz(b, ania, 1)
    assert zrobione(w) == {1, 4} and b.slack.szeptem.pop() == ("U_ANIA", pl.NIE_DA_SIE)


@pytest.mark.usefixtures("najpierw_karta")
def test_stara_wiadomosc_nie_odhacza_zadania_ktore_przeszlo_do_kogos_innego(b):  # noqa: F811
    w = lista(DNI)
    pilnuj(b)
    do(b, 16)
    (ania,), (szef,) = b.slack.u("U_ANIA"), b.slack.u("U_SZEF")
    with sesja() as s:
        for nr in (1, 2):
            x = _wiersz(s, w.id, nr)
            x.dane = json.dumps(json.loads(x.dane) | {"Kto": "Bob"})
    odhacz(b, ania, 1)
    assert zrobione(w) == {4} and b.slack.szeptem.pop() == ("U_ANIA", pl.NIE_DA_SIE)
    assert zadania(ania) == {"Wydrukować plakaty"}  # widać już tylko jej
    odhacz(b, ania, 5)
    odhacz(b, szef, 2)  # kto prosił o przypomnienia, prowadzi całą listę
    assert zrobione(w) == {2, 4, 5} and b.slack.szeptem == []


@pytest.mark.usefixtures("najpierw_karta")
def test_stary_przycisk_po_nowej_zgodzie_nic_nie_zmienia(b):  # noqa: F811
    w = lista(DNI)
    pilnuj(b)
    do(b, 16)
    (ania,) = b.slack.u("U_ANIA")
    pilnuj(b, dni=2)
    odhacz(b, ania, 1)
    cicho(b, ania)
    assert zrobione(w) == {4} and [x[1] for x in b.slack.szeptem] == [pl.NIEAKTUALNE] * 2


# --- wyłączanie -----------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_kto_nie_chce_wylacza_u_siebie_i_moze_wrocic(b):  # noqa: F811
    lista(DNI)
    pilnuj(b)
    do(b, 16)
    (ania,) = b.slack.u("U_ANIA")
    cicho(b, ania)
    assert b.slack.szeptem.pop() == ("U_ANIA", pl.WYLACZONE) and "wyłączone" in tresc(ania)
    assert "Ania Nowak nie chce" in b.slack.u("U_SZEF")[-1]["text"]
    cicho(b, ania, napis="Przypominaj znowu")
    cicho(b, ania)
    assert len(b.slack.u("U_SZEF")) == 2  # o tym samym mówię raz
    do(b, 17, 12)
    assert len(b.slack.u("U_ANIA")) == 1 and len(b.slack.u("U_BOB")) == 2
    cicho(b, ania, napis="Przypominaj znowu")
    do(b, 18, 12)
    assert len(b.slack.u("U_ANIA")) == 2


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("co", ["poza firmą", "poza rozmową", "nie wiadomo"])
def test_bez_dostepu_wylaczy_przypomnienia_ale_nowej_tresci_nie_zobaczy(b, monkeypatch, co):  # noqa: F811
    w = lista(DNI)
    pilnuj(b)
    do(b, 16)
    (ania,) = b.slack.u("U_ANIA")
    with sesja() as s:
        x = _wiersz(s, w.id, 1)
        x.dane = json.dumps(json.loads(x.dane) | {"Zadanie": "Wysłać umowę na 90 tys."})
    przed = json.dumps(ania["blocks"])
    if co == "poza firmą":
        b.slack.konta["U_ANIA"] = {"is_restricted": True}
    elif co == "poza rozmową":
        monkeypatch.setattr(slack_przypomnienia, "w_rozmowie", lambda *_: "nie ma jej w rozmowie")
    else:
        monkeypatch.setattr(slack_przypomnienia, "konto", lambda *_: (_ for _ in ()).throw(URLError("brak sieci")))
    cicho(b, ania)
    assert b.slack.szeptem.pop() == ("U_ANIA", pl.WYLACZONE) and json.dumps(ania["blocks"]) == przed
    if co == "nie wiadomo":
        odhacz(b, ania, 1)
        assert zrobione(w) == {4} and json.dumps(ania["blocks"]) == przed


# --- awarie ---------------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_urwana_odpowiedz_slacka_nie_daje_drugiej_wiadomosci(b):  # noqa: F811
    lista(DNI)
    pilnuj(b)
    b.slack.po_wyslaniu["D_U_ANIA"] = TimeoutError()
    do(b, 16, 12)
    assert [len(b.slack.u(x)) for x in ("U_ANIA", "U_BOB", "U_SZEF")] == [1, 1, 1]
    odhacz(b, b.slack.u("U_ANIA")[0], 1)
    assert "Zrobione* (1)" in tresc(b.slack.u("U_ANIA")[0])


@pytest.mark.usefixtures("najpierw_karta")
def test_bez_polaczenia_probuje_dalej_a_w_nocy_odpuszcza(b):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    b.slack.awaria["D_U_ANIA"] = URLError("brak sieci")
    do(b, 16, 11)
    assert b.slack.u("U_ANIA") == [] and len(b.slack.u("U_BOB")) == len(b.slack.u("U_SZEF")) == 1
    b.slack.awaria.clear()
    do(b, 16, 12)
    assert len(b.slack.u("U_ANIA")) == 1 and rutyna(id_).wynik == "ok"
    b.slack.awaria["D_U_ANIA"] = URLError("brak sieci")
    do(b, 17, 23)
    b.slack.awaria.clear()
    do(b, 18, 8, 30)
    assert len(b.slack.u("U_ANIA")) == 1
    do(b, 18, 10)
    assert len(b.slack.u("U_ANIA")) == 2


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("co", ["lista", "kolumna", "zakres"])
def test_gdy_nie_ma_juz_z_czego_przypominac_mowi_i_konczy(b, co):  # noqa: F811
    w = lista(DNI)
    id_ = pilnuj(b)
    if co == "lista":
        zmien(usun_liste=True)
    elif co == "kolumna":
        zmien(usun_kolumny=["Do kiedy"])
    else:
        with sesja() as s:
            s.get(listy.Lista, w.id).zakres = "osoba"
    b.slack.wiadomosci.clear()
    do(b, 17, 12)
    (jedna,) = b.slack.wiadomosci
    assert jedna["channel"] == "D_U_SZEF" and jedna["text"].startswith(
        "Zatrzymałem stałe zadanie „Terminy z listy: Targi”"
    )
    assert not rutyna(id_).aktywna


@pytest.mark.usefixtures("najpierw_karta")
def test_nowa_nazwa_kolumny_niczego_nie_psuje(b):  # noqa: F811
    lista(DNI)
    pilnuj(b)
    zmien(zmien_kolumny=[{"kolumna": "Do kiedy", "nazwa": "Termin"}, {"kolumna": "Kto", "nazwa": "Osoba"}])
    b.slack.wiadomosci.clear()
    do(b, 16, 12)
    assert zadania(b.slack.u("U_ANIA")[0]) == {"Wysłać umowę", "Wydrukować plakaty"}


# --- sterowanie jak każdym stałym zadaniem --------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_pauza_wznowienie_i_pora_tylko_z_nowa_zgoda(b):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    with pytest.raises(ValueError, match="nową kartę"):
        rutyny.zmien(id_, SZEF, pora=rozpoznaj("codziennie o 6"))
    assert rutyny.zmien(id_, SZEF, nazwa="Pilnowanie targów")
    rutyny.wstrzymaj(id_, SZEF)
    do(b, 16, 12)
    assert b.slack.wiadomosci == []
    rutyny.wznow(id_, SZEF)
    do(b, 17, 12)
    assert len(b.slack.u("U_ANIA")) == 1


@pytest.mark.usefixtures("najpierw_karta")
def test_po_powrocie_do_kopii_czeka_na_czlowieka(b):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    wynik = kopia_danych._zamknij_stare(b.zegar.teraz, {})
    assert "Terminy z listy: Targi" in wynik[4] and not rutyna(id_).aktywna


@pytest.mark.usefixtures("najpierw_karta")
def test_usuniete_dane_osoby_znikaja_z_cudzej_zgody(b):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    do(b, 16)
    cicho(b, b.slack.u("U_ANIA")[0])
    with sesja() as s:
        pl.usun_osoby(s, "slack", "T1", "U_ANIA")
    r = rutyna(id_)
    assert "U_ANIA" not in r.warunek + r.warunek_stan and "U_BOB" in r.warunek
    do(b, 17, 12)
    assert len(b.slack.u("U_ANIA")) == 1


# --- duża lista i prywatność ----------------------------------------------------------------------------------------
def test_piecdziesiat_dlugich_zadan_miesci_sie_w_slacku(b):  # noqa: F811
    lista([{"Zadanie": f"{i}. " + "bardzo długie zadanie " * 12, "Kto": "Ania", "Do kiedy": "2026-12-16", "Zrobione": False,
            "Notatka": "https://example.com/" + "x" * 80} for i in range(1, 51)])  # fmt: skip
    pilnuj(b)
    do(b, 16, 12)
    (w,) = b.slack.u("U_ANIA")
    assert len(napisy(w)) == 30 and "30 najpilniejszych z 50" in tresc(w)
    odhacz(b, w, 1)
    assert "Zrobione* (1)" in tresc(w)


@pytest.mark.usefixtures("najpierw_karta")
def test_prywatna_lista_mowi_na_karcie_co_zobacza_inni(b):  # noqa: F811
    lista(DNI, zakres="osoba")
    assert "Ta lista jest prywatna. Każda z tych osób zobaczy z niej tylko swoje" in prosba().podglad
    assert "prywatna" not in prosba(wszystko_do_mnie=True).podglad
    pilnuj(b)
    do(b, 16, 12)
    assert "Zamówić stoły" not in tresc(b.slack.u("U_ANIA")[0]) + tresc(b.slack.u("U_BOB")[0])


@pytest.mark.usefixtures("najpierw_karta")
def test_wiadomosc_po_angielsku(b, monkeypatch):  # noqa: F811
    monkeypatch.setattr(narzedzia.Praca, "en", True)
    lista(DNI)
    pilnuj(b)
    monkeypatch.setattr(slack_przypomnienia, "poznaj", lambda _z, o, _en: (f"D_{o}", None, True))
    do(b, 16)
    t = tresc(b.slack.u("U_ANIA")[0])
    assert "Tasks from the list “Targi”" in t and "asked me to send this reminder" in t and "Overdue" in t
    assert "Przypominam" not in t and "Nie przypominaj" not in przyciski(b.slack.u("U_ANIA")[0])


@pytest.mark.usefixtures("najpierw_karta")
def test_o_koniec_przypomnien_z_listy_narzedzie_mowi_co_zamiast(b):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    _, p = narzedzia.otworz(
        Gdzie(WLASCICIEL, "slack:T1"),
        kto=SZEF,
        miejsce=Miejsce("slack", "T1", "D_U_SZEF", "1.1"),
        slowa=("przypominaj z tej listy tylko do 31 stycznia",),
    )
    wynik, zle = narzedzia.wywolaj(p, "rutyna_zmien", {"akcja": "zmien", "numer": id_, "do_kiedy": "2027-01-31"})
    assert zle and "tym przypomnieniom z listy nie da się ustawić końca" in wynik and "akcja usun" in wynik, wynik
