"""„Co mnie ominęło?” i przekazanie spraw: od najważniejszego, tylko z miejsc tej osoby, a do zastępcy dokładnie to,
co właściciel zobaczył na karcie."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from openkamil import config, czego_brakuje, narzedzia, nieobecnosc, o_kliencie, pamiec, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.jezyk_okna import tytul_po_angielsku
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.poczta import imap, konta
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import _teraz
from tests.test_slack_szukaj import BOT, Slack, ts

OSOBA, INNY, OLA = "UJANKOWAL", "UANIANOWAK", "UOLAZYCH1"  # Slack ma dłuższe numery osób niż atrapa
GODZ = 60
DZIEN = 24 * GODZ
LUDZIE = {OSOBA: "Jan Kowal", INNY: "Ania Nowak", OLA: "Ola Zych", BOT: "Kamil"}


class Biuro(Slack):
    """Atrapa z imionami i wysyłką wiadomości prywatnej."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.wyslane: list[tuple[str, str]] = []
        self.bledy = {}
        self.goscie: set[str] = set()

    def users_info(self, user):
        return {"user": {"id": user, "profile": {"display_name": LUDZIE.get(user, "")}}}

    def users_list(self, limit, cursor=None):
        return {
            "members": [
                {"id": i, "profile": {"display_name": n, "real_name": n}, "is_restricted": i in self.goscie}
                for i, n in LUDZIE.items()
                if i != BOT
            ]
        }

    def chat_postMessage(self, channel, text, **_):  # noqa: N802
        self._blad("chat_postMessage")
        self.wyslane.append((channel, text))
        return {"ok": True, "channel": channel, "ts": "1.1"}


class Maile:
    def __init__(self, k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def foldery(self):
        return [imap.Folder("INBOX", "INBOX", "inbox")]

    def szukaj(self, folder, *, od_dnia, ile):
        return [
            imap.Mail("7", folder, "Jan <jan@demo.example>", ("biuro@firma.example",), (), "TAJNE Reklamacja",
                      _teraz() - timedelta(hours=1), "<7@x>", "", (), tekst="")
        ]  # fmt: skip


def watek(*wiad):
    """Wpis na kanale z odpowiedziami tak, jak pokazuje go historia kanału, i cały wątek osobno."""
    glowa = {**wiad[0], "reply_count": len(wiad) - 1, "latest_reply": wiad[-1]["ts"]}
    return {**glowa, "reply_users": list({m["user"] for m in wiad[1:]})}, list(wiad)


def m(minut, kto, tekst, **k):
    return {"ts": ts(minut), "user": kto, "text": tekst, **k}


@pytest.fixture
def biuro(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    stary, stary_w = watek(  # zaczęty przed nieobecnością, prośba przyszła w jej trakcie
        m(9 * DZIEN, OSOBA, "Oferta dla Jodły poszła"),
        m(2 * DZIEN, INNY, f"<@{OSOBA}> klient chce rabat, zgadzasz się?"),
    )
    zalatwiony, zalatwiony_w = watek(
        m(3 * DZIEN, INNY, f"<@{OSOBA}> podpiszesz protokół?"), m(2 * DZIEN, OSOBA, "Podpisane")
    )
    decyzja, decyzja_w = watek(
        m(4 * DZIEN, INNY, "Zmieniamy kuriera?"), m(4 * DZIEN - 5, OLA, "Tak, od stycznia bierzemy nowego")
    )
    slack = Biuro(
        {
            "D1": [],
            "C0OGOLNY": [
                decyzja, zalatwiony, stary,
                m(DZIEN, OLA, "<!channel> uzupełnijcie urlopy"),
                m(DZIEN + 5, INNY, f"<@{OSOBA}> dzięki za pomoc", reactions=[{"name": "ok", "users": [OSOBA]}]),
                m(DZIEN + 9, OLA, "dołączyła", subtype="channel_join"),
            ],
            "C0ZARZAD": [m(DZIEN, OLA, f"<@{OSOBA}> TAJNE zarzad: podwyżki")],
            "C0CUDZY1": [m(DZIEN, INNY, f"<@{OSOBA}> TAJNE cudzy")],
        },
        watki={
            ("C0OGOLNY", stary["ts"]): stary_w,
            ("C0OGOLNY", zalatwiony["ts"]): zalatwiony_w,
            ("C0OGOLNY", decyzja["ts"]): decyzja_w,
        },
        czlonkowie={"C0OGOLNY": [OSOBA, INNY, OLA, BOT], "C0ZARZAD": [OSOBA, OLA, BOT], "C0CUDZY1": [INNY, BOT]},
        kanaly={"C0OGOLNY": {"is_private": False}, "C0ZARZAD": {"is_private": True}},
    )  # fmt: skip
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: slack)
    monkeypatch.setattr(slack_wpis, "_osoby", {})
    monkeypatch.setattr(slack_wpis, "_ludzie", {})
    monkeypatch.setattr(slack_wpis, "_kanaly", lambda c: [
        {"id": "C0OGOLNY", "name": "ogolny", "is_member": True, "is_private": False},
        {"id": "C0ZARZAD", "name": "zarzad", "is_member": True, "is_private": True},
        {"id": "C0CUDZY1", "name": "cudzy-sekretny", "is_member": True, "is_private": False},
    ])  # fmt: skip
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto in (WLASCICIEL, f"slack:T1:{OSOBA}"))
    monkeypatch.setattr(konta, "lista", lambda *_a: [konta.Konto(
        id="k", adres="biuro@firma.example", nazwa="Biuro", imap_host="h", imap_port=1, smtp_host="h", smtp_port=1,
        login="b", tls="ssl")])  # fmt: skip
    monkeypatch.setattr(imap, "Skrzynka", Maile)
    return slack


def praca(rozmowa="D1", prywatna=True, osoba=WLASCICIEL, kto=OSOBA, slowa=(), **k):
    p = narzedzia.Praca(
        Gdzie(osoba, "slack:T1", prywatna=prywatna),
        kto=f"slack:T1:{kto}",
        miejsce=Miejsce("slack", "T1", rozmowa, "9.9"),
        **k,
    )
    p.slowa = tuple(slowa)
    return p


def wolaj(p, narzedzie, **a):
    tekst, blad = narzedzia.wywolaj(p, narzedzie, a)
    return tekst, blad


def sprawdz(p, **a):
    tekst, blad = wolaj(p, "nieobecnosc_sprawdz", **a)
    assert not blad, tekst
    return tekst


def czesc(tekst, nazwa):
    return tekst.split(f"## {nazwa}\n", 1)[1].split("\n## ", 1)[0] if f"## {nazwa}\n" in tekst else ""


# --- co mnie ominęło --------------------------------------------------------------------------------------------------
def test_najpierw_prosby_bez_odpowiedzi_potem_reszta_z_linkami(biuro):
    pamiec.zapisz_fakt(Gdzie(WLASCICIEL, "slack:T1"), "Nowy cennik obowiązuje od lutego")
    t = sprawdz(praca())
    prosby, decyzje = czesc(t, nieobecnosc.PROSBY), czesc(t, nieobecnosc.DECYZJE)
    assert "klient chce rabat" in prosby and "@Ania Nowak" in prosby and "Oferta dla Jodły" in prosby, t
    assert "TAJNE zarzad" in prosby
    assert prosby.index("klient chce rabat") < prosby.index("uzupełnijcie urlopy") and "(do całego kanału)" in prosby
    assert "podpiszesz protokół" not in t  # odpisała
    assert "dzięki za pomoc" not in t  # zareagowała
    assert "bierzemy nowego" in decyzje and "Nowy cennik" in decyzje
    assert "https://firma.slack.com/archives/C0OGOLNY/p" in prosby
    assert "Reklamacja" in czesc(t, nieobecnosc.MAILE)
    assert "dołączyła" not in t and "cudzy" not in t
    assert t.index(nieobecnosc.PROSBY) < t.index(nieobecnosc.DECYZJE) < t.index(nieobecnosc.MAILE)
    assert "ostatnie 7 dni" in t  # nie podano dat, więc wynik mówi, z jakiego czasu jest
    assert not biuro.inne


def test_na_kanale_nic_prywatnego_i_wiadomo_gdzie_zapytac(biuro):
    pamiec.zapisz_fakt(Gdzie(WLASCICIEL, "slack:T1"), "TAJNE osobiste", "osoba")
    t = sprawdz(praca("C0OGOLNY", prywatna=False))
    assert "TAJNE" not in t and "zarzad" not in t and "biuro@" not in t, t
    assert "klient chce rabat" in t and "w rozmowie prywatnej" in t


def test_inna_osoba_widzi_swoje_a_nie_wlasciciela(biuro):
    biuro.rozmowy["D2"] = []
    pamiec.zapisz_fakt(Gdzie(WLASCICIEL, "slack:T1"), "TAJNE osobiste", "osoba")
    t = sprawdz(praca("D2", osoba=f"slack:T1:{INNY}", kto=INNY))
    assert "TAJNE osobiste" not in t and "TAJNE zarzad" not in t and "Reklamacja" not in t
    assert "Podpisane" in czesc(t, nieobecnosc.SPRAWY)  # odpowiedź w wątku, który zaczęła


def test_pusto_mowi_ze_pusto_i_czego_nie_widac(biuro):
    biuro.rozmowy = dict.fromkeys(biuro.rozmowy, [])
    t = sprawdz(praca("C0OGOLNY", prywatna=False))
    assert "Nic nie znalazłem" in t and "prywatnych wiadomości między ludźmi" in t


@pytest.mark.parametrize(("dziala", "wlasciciel"), [(True, None), (True, OSOBA), (False, None)])
def test_slack_dziala_a_nie_wiadomo_kto_to_wlasciciel_mowi_co_kliknac(biuro, monkeypatch, dziala, wlasciciel):
    """Zlecenie z okna aplikacji: samo „nic nie znalazłem” wyglądałoby na spokojny tydzień."""
    from openkamil import zespol
    from openkamil.kanaly import slack_centrala

    zrodlo = SimpleNamespace(zespol=lambda: "T1", klient=lambda: biuro if dziala else None)
    monkeypatch.setattr(slack_centrala, "centrala", lambda: zrodlo)
    monkeypatch.setattr(zespol.zespol(), "wlasciciel", lambda kanal, z: wlasciciel, raising=False)
    p = narzedzia.Praca(Gdzie(WLASCICIEL, "aplikacja", prywatna=True), kto=WLASCICIEL)
    t = sprawdz(p)
    assert ("„To ja”" in t) is (dziala and not wlasciciel), t
    assert ("klient chce rabat" in t) is (dziala and bool(wlasciciel))
    assert ("„To ja”" in czego_brakuje.komunikatora("Slack").krok) is (dziala and not wlasciciel)
    assert "Komunikatory" in czego_brakuje.komunikatora("Teams").krok


@pytest.mark.parametrize("metoda", ["conversations_history", "conversations_replies", "conversations_members"])
def test_blad_slacka_nie_zabiera_reszty(biuro, metoda):
    biuro.bledy = {metoda: "ratelimited"}
    t = sprawdz(praca())
    assert "Reklamacja" in t and ("tego kanału" in t or "tych wątków" in t or "jeden z kanałów" in t)
    assert "cudzy" not in t


def test_wolne_zrodlo_nie_zatrzymuje_wyniku(biuro, monkeypatch):
    import threading

    stop = threading.Event()
    monkeypatch.setattr(o_kliencie, "LIMIT_CZASU", 1.0)
    monkeypatch.setattr(nieobecnosc, "ZRODLA", (
        ("Slack", lambda q, z: stop.wait(20), "rozmowa_szukaj"), *nieobecnosc.ZRODLA[1:],
    ))  # fmt: skip
    t = sprawdz(praca())
    stop.set()
    assert "Reklamacja" in t and "Slack: nie zdążyło odpowiedzieć w całości; dokończ: rozmowa_szukaj" in t


def test_zle_daty_mowia_co_zrobic(biuro):
    for a in ({"od": "wczoraj"}, {"od": "2999-01-01"}):
        t, blad = wolaj(praca(), "nieobecnosc_sprawdz", **a)
        assert blad and ("RRRR-MM-DD" in t or "Zapytaj" in t)


# --- przekazanie ------------------------------------------------------------------------------------------------------
@pytest.fixture
def spis(biuro):
    g = Gdzie(WLASCICIEL, "slack:T1")
    f = pamiec.zapisz_fakt(g, "Wysłać umowę Jodle", rodzaj="ustalenie", termin=_teraz() + timedelta(days=3))
    t = pamiec.zapisz_fakt(g, "Zadzwonić do księgowej", "osoba", rodzaj="ustalenie")
    tekst, blad = wolaj(praca(), "zastepstwo_sprawy")
    assert not blad, tekst
    w = {x.split("]")[0][3:]: x for x in tekst.splitlines() if x.startswith("- [w:")}
    return SimpleNamespace(
        tekst=tekst,
        zespol=f"u{f.id}",
        prywatne=f"u{t.id}",
        ogolny=next(k for k, x in w.items() if "klient chce rabat" in x),
        zarzad=next(k for k in w if "C0ZARZAD" in k),
    )


def karta(p, **a):
    a = {"komu": "Ania Nowak", "sprawy": [{"opis": "Zamówić papier"}], **a}
    przed = {s.id for s in szkice.czekajace(p.zlecajacy)}
    tekst, blad = wolaj(p, "zastepstwo_przekaz", **a)
    nowe = [s for s in szkice.czekajace(p.zlecajacy) if s.id not in przed]
    return tekst, blad, (nowe[0] if nowe else None)


def test_spis_ma_klucze_i_oznacza_prywatne(spis):
    linie = {x.split("]")[0][3:]: x for x in spis.tekst.splitlines() if x.startswith("- [")}
    assert "PRYWATNE" in linie[spis.prywatne] and "PRYWATNE" not in linie[spis.zespol]
    assert "Reklamacja" not in spis.tekst and "poczty nie ma w spisie" in spis.tekst


def test_idzie_dokladnie_to_co_na_karcie_i_tylko_raz(biuro, spis):
    sprawy = [
        {"klucz": spis.ogolny, "opis": "Odpisać klientowi o rabacie"},
        {"klucz": spis.zespol, "opis": "Wysłać umowę Jodle"},
        {"opis": "Zamówić papier"},
    ]
    _, blad, sz = karta(praca(), sprawy=sprawy, od="2027-01-04", do="2027-01-08")
    assert not blad and sz is not None and not biuro.wyslane  # samo przygotowanie niczego nie wysyła
    assert "Ania Nowak" in sz.tytul and "punkt 3" in sz.podglad and "@Jan Kowal prosi Cię o zastępstwo" in sz.podglad
    assert szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}").ok
    szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}")  # drugie kliknięcie
    assert len(biuro.wyslane) == 1
    kanal, tekst = biuro.wyslane[0]
    assert kanal == INNY and "04.01.2027 – 08.01.2027" in tekst and "https://firma.slack.com/archives/C0OGOLNY" in tekst
    assert "Tylko dla Ciebie" not in tekst
    assert slack_wpis.czytelny(f"slack:T1:{OSOBA}", tekst) in sz.podglad
    assert "przekazane na czas nieobecności" in czesc(sprawdz(praca()), nieobecnosc.SPRAWY)


@pytest.mark.usefixtures("najpierw_karta")
def test_prywatne_tylko_na_slowa_wlasciciela(biuro, spis):
    sprawy = [{"klucz": spis.prywatne, "opis": "Zadzwonić do księgowej"}]
    t, blad, sz = karta(praca(), sprawy=sprawy, prywatne_slowa="przekaż Ani też telefon do księgowej")
    assert blad and sz is None and spis.prywatne in t and "bez nich" in t
    p = praca(slowa=("Przekaż Ani też telefon do księgowej.",))
    _, blad, sz = karta(p, sprawy=sprawy, prywatne_slowa="przekaż Ani też telefon do księgowej")
    assert not blad and "tylko dla części zespołu: punkt 1" in sz.podglad


def test_zastepca_bez_dostepu_nie_dostaje_zamknietego_kanalu(biuro, spis):
    sprawy = [{"klucz": spis.zarzad, "opis": "Podwyżki"}]
    t, blad, sz = karta(praca(), sprawy=sprawy)
    assert blad and sz is None and "nie ma dostępu" in t and "dodać" in t
    _, blad, sz = karta(praca(), sprawy=sprawy, komu="Ola Zych")  # Ola tam jest
    assert not blad
    biuro.czlonkowie["C0ZARZAD"].remove(OLA)  # między kartą a kliknięciem straciła dostęp
    assert not szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}").ok and not biuro.wyslane


def test_gosc_jest_oznaczony_i_nie_dostaje_linku_do_kanalu(biuro, spis):
    biuro.goscie, biuro.czlonkowie["C0OGOLNY"] = {INNY}, [OSOBA, OLA, BOT]
    _, blad, sz = karta(praca())
    assert not blad and "gość" in sz.podglad
    t, blad, _ = karta(praca(), sprawy=[{"klucz": spis.ogolny, "opis": "Rabat"}])
    assert blad and "nie ma dostępu" in t


def test_cudzego_kanalu_nie_da_sie_przekazac_ani_odgadnac(biuro):
    t, blad, _ = karta(praca(), sprawy=[{"klucz": f"w:C0CUDZY1:{ts(DZIEN)}", "opis": "x"}])
    assert blad and "Nie ma sprawy" in t


def test_na_kanale_i_na_cudze_zlecenie_nie_ma_przekazania(biuro):
    for p in (praca("C0OGOLNY", prywatna=False), praca(kto=INNY)):
        for n, a in (
            ("zastepstwo_sprawy", {}),
            ("zastepstwo_przekaz", {"komu": "Ola Zych", "sprawy": [{"opis": "x"}]}),
        ):
            t, blad = wolaj(p, n, **a)
            assert blad and "napis" in t, t
    assert not biuro.wyslane


def test_zerwane_lacze_mowi_prawde(biuro):
    _, _, sz = karta(praca())
    biuro.bledy = {"chat_postMessage": "channel_not_found"}
    r = szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}")
    assert not r.ok and not biuro.wyslane


def test_po_angielsku(biuro):
    p = praca(slowa=("Please hand over my work to Ania Nowak while I am away",))
    assert p.en
    _, blad, sz = karta(p, sprawy=[{"opis": "Order paper"}], do="2027-01-08")
    assert not blad and "is asking you to cover" in sz.podglad and "until 08.01.2027" in sz.podglad
    assert (
        "Hand over" in tytul_po_angielsku(sz.tytul) and "Added by Kamil" in sz.podglad and "Tylko dla" not in sz.podglad
    )


@pytest.mark.parametrize("komu", ["Jan Kowal", "Nikt Taki", ""])
def test_zly_odbiorca_ma_droge_dalej(biuro, komu):
    t, blad, sz = karta(praca(), komu=komu)
    assert blad and sz is None and "apyta" in t


def test_ustalenie_dla_czesci_zespolu_nie_idzie_samo(biuro):
    pamiec.zapisz_fakt(praca().gdzie, "Podwyżka dla Oli", "ograniczony", rodzaj="ustalenie", dostep=[f"slack:T1:{OLA}"])
    spis, _ = wolaj(praca(), "zastepstwo_sprawy")
    (linia,) = [x for x in spis.splitlines() if "Podwyżka" in x]
    assert "PRYWATNE" in linia
    t, blad, sz = karta(praca(), sprawy=[{"klucz": linia.split("]")[0][3:], "opis": "Podwyżka dla Oli"}])
    assert blad and sz is None and "wyraźną prośbę" in t


# --- restart w połowie ------------------------------------------------------------------------------------------------
def test_restart_miedzy_karta_a_kliknieciem(biuro, spis):
    _, _, sz = karta(praca(), sprawy=[{"klucz": spis.ogolny, "opis": "Rabat"}])
    slack_wpis._osoby.clear()
    slack_wpis._ludzie.clear()
    assert szkice.po_restarcie() == [] and not biuro.wyslane
    assert szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}").ok
    assert [k for k, _ in biuro.wyslane] == [INNY]


@pytest.mark.parametrize("doszla", [True, False])
def test_restart_w_trakcie_wysylania_nie_wysyla_drugi_raz(biuro, monkeypatch, doszla):
    _, _, sz = karta(praca())
    wyslij = slack_wpis.opublikuj

    def pada(*a, **k):
        if doszla:
            wyslij(*a, **k)
        raise KeyboardInterrupt  # proces znika, nikt nie zapisuje wyniku

    monkeypatch.setattr(slack_wpis, "opublikuj", pada)
    with pytest.raises(KeyboardInterrupt):
        szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}")
    monkeypatch.setattr(slack_wpis, "opublikuj", wyslij)
    (po,) = szkice.po_restarcie()
    assert po.stan == szkice.BLAD and po.wynik
    assert not szkice.zatwierdz(sz.id, f"slack:T1:{OSOBA}").ok
    assert len(biuro.wyslane) == doszla
    assert "przekazane na czas nieobecności" not in sprawdz(praca())  # nie twierdzi, że poszło
