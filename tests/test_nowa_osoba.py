"""Strona na start dla nowej osoby: tylko to, co widzi ona i osoba, która zleca, a wysyłka dopiero po kliknięciu."""

import pytest

from openkamil import config, listy, narzedzia, pamiec, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.jezyk_okna import tytul_po_angielsku
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_nieobecnosc import DZIEN, INNY, OLA, OSOBA, Biuro, m, praca, wolaj
from tests.test_slack_szukaj import BOT

GOSC = "UGOSC12345"
OSOBY = {OSOBA: ("Jan Kowal", "Szef"), INNY: ("Ania Nowak", "Księgowość i faktury"), OLA: ("Ola Zych", ""),
         GOSC: ("Gustaw Gość", "")}  # fmt: skip


class Zespol(Biuro):
    def users_info(self, user):
        return {"user": next((o for o in self.users_list(1)["members"] if o["id"] == user), {})}

    def users_list(self, limit, cursor=None):
        self._blad("users_list")
        return {
            "members": [
                {"id": i, "team_id": "T1", "is_restricted": i == GOSC,
                 "profile": {"display_name": n, "real_name": n, "title": t}}
                for i, (n, t) in OSOBY.items()
            ]
        }  # fmt: skip

    def files_list(self, channel, ts_from, count):
        nazwy = {"C0OGOLNY": "Regulamin_urlopow.pdf", "C0ZARZAD": "TAJNE_place.xlsx", "C0OBOJE1": "Plan_Oli.docx"}
        return {"files": [{"name": nazwy[channel], "created": 1.0, "permalink": f"https://firma.slack.com/{channel}"}]
                if channel in nazwy else []}  # fmt: skip


@pytest.fixture
def biuro(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    slack = Zespol(
        {
            "D1": [],
            "C0OGOLNY": [
                m(2 * DZIEN, INNY, "Faktury dla klientów wysyłam w piątki", reply_count=2, reply_users=[OSOBA]),
                m(DZIEN, OSOBA, "Remont magazynu startuje w styczniu", reply_count=1, reply_users=[INNY]),
            ],
            "C0ZARZAD": [m(DZIEN, OSOBA, "TAJNE podwyżki", reply_count=3, reply_users=[INNY])],
            "C0OBOJE1": [m(DZIEN, OSOBA, "Projekt Oli rusza", reply_count=1, reply_users=[OLA])],
            "C0TYLKOO": [m(DZIEN, OLA, "SEKRET Oli", reply_count=1, reply_users=[OLA])],
        },
        czlonkowie={"C0OGOLNY": [OSOBA, INNY, BOT], "C0ZARZAD": [OSOBA, INNY, BOT],
                    "C0OBOJE1": [OSOBA, OLA, GOSC, BOT], "C0TYLKOO": [OLA, BOT]},
        kanaly={"C0OGOLNY": {"is_private": False}, "C0ZARZAD": {"is_private": True}, "C0OBOJE1": {"is_private": True}},
    )  # fmt: skip
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: slack)
    monkeypatch.setattr(slack_wpis, "_osoby", {})
    monkeypatch.setattr(slack_wpis, "_ludzie", {})
    slack.lista = [
        {"id": "C0OGOLNY", "name": "ogolny", "is_member": True, "is_private": False, "purpose": {"value": "Dla firmy"}},
        {"id": "C0ZARZAD", "name": "zarzad", "is_member": True, "is_private": True},
        {"id": "C0OBOJE1", "name": "projekt-oli", "is_member": True, "is_private": True},
        {"id": "C0TYLKOO", "name": "sekret-oli", "is_member": True, "is_private": True},
        {"id": "C0WOLNY1", "name": "ploteczki", "is_member": False, "is_private": False},
    ]
    monkeypatch.setattr(slack_wpis, "_kanaly", lambda c: slack.lista)
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto in (WLASCICIEL, f"slack:T1:{OSOBA}"))
    g = praca().gdzie
    pamiec.zapisz_fakt(g, "Urlopy zatwierdza Ania", "zespol")
    pamiec.zapisz_fakt(g, "PRYWATNE hasło do sejfu", "osoba")
    pamiec.zapisz_fakt(g, "CZESCIOWE premia dla Jana", "ograniczony", dostep=[f"slack:T1:{OSOBA}"])
    pamiec.zapisz_fakt(
        g, "WSPOLNE biurko Oli przy oknie", "ograniczony", dostep=[f"slack:T1:{OLA}", f"slack:T1:{OSOBA}", WLASCICIEL]
    )
    pamiec.zapisz_procedure(g, "Reklamacje", "1. Zdjęcie", opis="jak przyjąć reklamację")
    pamiec.zapisz_procedure(g, "Moje sztuczki", "x", opis="PRYWATNE", zakres="osoba")
    return slack


def ola(**k):
    return praca(osoba=f"slack:T1:{OLA}", kto=OLA, **k)


def strona(p, **a):
    t, blad = wolaj(p, "nowa_osoba_sprawdz", **a)
    assert not blad, t
    return t


OBCE = ("TAJNE", "PRYWATNE", "CZESCIOWE", "zarzad")


# --- co jest na stronie -------------------------------------------------------------------------------------------------
def test_wprowadz_ole_tylko_to_co_widza_obie_osoby(biuro):
    t = strona(praca(), kto="Ola Zych")
    for x in (
        "Dla: Ola Zych", "Ania Nowak (<@UANIANOWAK>), Księgowość i faktury", "Urlopy zatwierdza Ania", "Reklamacje",
        "Remont magazynu", "Regulamin_urlopow.pdf", "https://firma.slack.com/archives/C0OGOLNY", "projekt-oli",
        "Plan_Oli.docx", "WSPOLNE", "może dołączyć sama", "#ploteczki",
    ):  # fmt: skip
        assert x in t, x
    assert not [x for x in (*OBCE, "SEKRET", "sekret-oli", "Moje sztuczki") if x in t]
    assert not biuro.wyslane


def test_jestem_tu_nowa_pokazuje_jej_miejsca(biuro):
    t = strona(ola())
    assert "SEKRET Oli" in t and "projekt-oli" in t and "Urlopy" in t and "WSPOLNE" in t
    assert not [x for x in OBCE if x in t]


def test_na_kanale_tylko_to_co_dla_wszystkich(biuro):
    for p, a in (
        (praca("C0OGOLNY", prywatna=False), {"kto": "Ola Zych"}),
        (ola(rozmowa="C0OGOLNY", prywatna=False), {}),
    ):
        t = strona(p, **a)
        assert "Urlopy" in t and "Remont" in t
        assert not [x for x in (*OBCE, "WSPOLNE", "SEKRET", "projekt-oli", "Plan_Oli") if x in t]


def test_zlecenie_innej_osoby_nie_widzi_zapisow_wlasciciela(biuro):
    p = praca()
    p.od_innej = "slack:T1:UKTOS"
    t = strona(p)
    assert not [x for x in (*OBCE, "WSPOLNE", "projekt-oli") if x in t]


def test_gosc_tylko_swoje_kanaly_i_ludzie_z_nich(biuro):
    t = strona(praca(), kto="Gustaw Gość")
    assert "projekt-oli" in t and "Jan Kowal" in t
    assert not [x for x in (*OBCE, "Urlopy", "Reklamacje", "Remont", "Ania", "ploteczki", "Regulamin") if x in t]


def test_osoby_nie_ma_jeszcze_w_slacku(biuro):
    t = strona(praca(), kto="Nowa Zatrudniona")
    assert "nie widzę osoby „Nowa Zatrudniona”" in t and "Remont" in t and "Urlopy" in t
    assert not [x for x in (*OBCE, "WSPOLNE", "projekt-oli") if x in t]


def test_temat_wskazuje_kogo_zapytac(biuro):
    t = strona(ola(), temat="faktury")
    ludzie = t.split("## Ludzie", 1)[1].split("\n## ", 1)[0]
    assert "Ania Nowak" in ludzie.splitlines()[1] and "rozmowy o tym: #ogolny 1" in ludzie
    assert "Remont" not in t and "SEKRET" not in t and "Regulamin" not in t
    t = strona(ola(), temat="kosmonauci")
    assert "nic nie znalazłem" in t and "Zapytaj osobę, która zna zespół" in t
    t, blad = wolaj(ola(), "nowa_osoba_sprawdz", temat="i")
    assert blad and "urlopy" in t


def test_lista_wspolna_tak_osobista_nie(biuro):
    g = praca().gdzie
    for nazwa, zakres in (("Klienci", "zespol"), ("PRYWATNE długi", "osoba")):
        listy.zaloz(g, None, nazwa, listy.kolumny([{"nazwa": "Firma"}]), zakres=zakres)
    for p, a in ((ola(), {}), (praca(), {"kto": "Ola Zych"}), (praca(), {})):
        t = strona(p, **a)
        assert "„Klienci”" in t and "PRYWATNE" not in t


# --- pusto i bez łącza --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("metoda", ["conversations_members", "conversations_history", "users_list"])
def test_zerwane_lacze_zostawia_reszte_strony(biuro, metoda):
    biuro.bledy = {metoda: "internal_error"}
    t = strona(ola())
    assert "Urlopy zatwierdza Ania" in t
    assert "Spróbuj jeszcze raz" in t or "nie pokazał teraz listy osób" in t
    assert not [x for x in OBCE if x in t]


def test_bez_slacka_i_pusta_firma(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: None)
    p = narzedzia.Praca(Gdzie(WLASCICIEL, None))
    t = strona(p, kto="Ola")
    assert "nic nie znalazłem" in t and "zapamiętasz to dla zespołu" in t


# --- wysłanie -----------------------------------------------------------------------------------------------------------
STRONA = "Cześć! Zacznij od https://firma.slack.com/archives/C0OGOLNY"


def karta(p, tekst=STRONA, komu="Ola Zych", **a):
    przed = {s.id for s in szkice.czekajace(p.zlecajacy)}
    t, blad = wolaj(p, "nowa_osoba_wyslij", komu=komu, tekst=tekst, **a)
    nowe = [s for s in szkice.czekajace(p.zlecajacy) if s.id not in przed]
    return t, blad, nowe[0] if nowe else None


@pytest.mark.usefixtures("najpierw_karta")
def test_idzie_dopiero_po_kliknieciu_i_raz(biuro):
    t, blad, sz = karta(praca(slowa=["wyślij Oli stronę na start bez pytania"]))
    assert not blad and sz is not None and not biuro.wyslane, t
    assert "Zacznij od" in sz.podglad and "na prośbę @Jan Kowal" in sz.podglad
    assert "getting-started" in tytul_po_angielsku(sz.tytul)
    slack_wpis._osoby.clear()  # restart między kartą a kliknięciem
    slack_wpis._ludzie.clear()
    assert szkice.po_restarcie() == []
    assert szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}").ok
    szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}")
    ((kanal, tekst),) = biuro.wyslane
    assert kanal == OLA and tekst.startswith(STRONA)


def test_odrzucona_nic_nie_wysyla(biuro):
    _, _, sz = karta(praca())
    szkice.odrzuc(sz.id, f"slack:T1:{OSOBA}")
    assert not szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}").ok and not biuro.wyslane


@pytest.mark.parametrize("link", ["https://firma.slack.com/archives/C0ZARZAD/p1", "<#C0ZARZAD|zarzad>"])
def test_link_ktorego_ona_nie_otworzy_nie_wchodzi_na_karte(biuro, link):
    t, blad, sz = karta(praca(), tekst=f"Zobacz {link}")
    assert blad and sz is None and "nowa_osoba_sprawdz" in t and "zarzad" not in t


def test_dostep_zabrany_miedzy_karta_a_kliknieciem(biuro):
    _, _, sz = karta(praca(), tekst="Zobacz <#C0OBOJE1>")
    biuro.czlonkowie["C0OBOJE1"] = [OSOBA, BOT]
    assert not szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}").ok and not biuro.wyslane


@pytest.mark.parametrize("komu", ["Jan Kowal", "Nikt Taki", ""])
def test_zly_odbiorca_ma_droge_dalej(biuro, komu):
    t, blad, sz = karta(praca(), komu=komu)
    assert blad and sz is None and ("apyta" in t or "w odpowiedzi" in t)
    assert "zastęp" not in t


@pytest.mark.usefixtures("najpierw_karta")
def test_po_angielsku_stopka_i_gosc(biuro):
    _, blad, sz = karta(
        praca(slowa=["Please send this getting started page to Gustaw"]),
        tekst="Hi! See <#C0OBOJE1>",
        komu="Gustaw Gość",
    )
    assert not blad and "Prepared by Kamil" in sz.podglad and "is a guest" in sz.podglad
    assert "Przygotował" not in sz.podglad


def test_miejsce_w_zamknietym_kanale_bez_nowej_osoby(biuro):
    g = Gdzie(WLASCICIEL, "slack:T1", widzowie=(f"slack:T1:{OSOBA}", f"slack:T1:{INNY}"))
    p = narzedzia.Praca(g, kto=f"slack:T1:{OSOBA}", miejsce=Miejsce("slack", "T1", "C0ZARZAD", "9.9"))
    t = strona(p, kto="Ola Zych")
    assert "Urlopy" in t and not [x for x in (*OBCE, "WSPOLNE", "projekt-oli") if x in t]
