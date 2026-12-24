"""Osoba wyszła z zamkniętego kanału, zanim ruszyła praca, której wynik miał tam trafić (dostep_na_starcie.py)."""

import json
import re
import time
from datetime import UTC, datetime, timedelta
from urllib.error import URLError

import pytest

from openkamil import dostep_na_starcie as dns
from openkamil import kolejka as kol
from openkamil import rutyny, slad_pracy, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Specjalista, ZlecenieWKolejce
from openkamil.jezyk_okna import dwa, wersja
from openkamil.przerwanie import LIMIT, Przerwanie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import przebieg, zgody_rutyn
from openkamil.rutyny.pora import JEDNORAZOWO, Pora
from tests.test_rutyny import START, rutyna, swiat, zaloz  # noqa: F401

from .atrapa_slacka import ANIA, BARTEK
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401
from .test_rozmowa import slack  # noqa: F401
from .test_zlec_kamilowi import DM, biuro, komenda, okno, tylko_dla_niej, w_kolejce, wyslij_okno, z_kolejka  # noqa: F401

WYNIK = "Suma faktur: 1200 zł."


@pytest.fixture
def kanal(biuro, monkeypatch):  # noqa: F811
    """C1 jest zamknięty. `czlonkowie`: kto na nim jest; `blad`: co Slack odpowiada na pytanie o to."""
    b = biuro
    b.klient.kanaly = [{"id": "C1", "is_private": True, "is_member": True}]
    b.czlonkowie, b.blad = [ANIA, BARTEK], None
    b.wykonawca = lambda z: b.zlecenia.append(z) or WYNIK
    stara = b.klient.odpowiedz

    def odpowiedz(m, a):
        if m == "conversations.members":
            return {"ok": False, "error": b.blad} if b.blad else {"ok": True, "members": b.czlonkowie}
        return stara(m, a)

    monkeypatch.setattr(b.klient, "odpowiedz", odpowiedz)
    return b


def zaplanuj(b, kolejka, tekst="policz faktury z grudnia"):  # noqa: F811
    k = z_kolejka(b, kolejka(naraz=2))
    komenda(b)
    wyslij_okno(b, okno(b), tekst, kiedy=int(time.time()) + 3600, gdzie="C1")
    czekaj_az(lambda: w_kolejce() == [kol.CZEKA] and b.klient.wyslane())
    return k


def pora_nadeszla(k):
    with sesja() as s:
        s.query(ZlecenieWKolejce).one().nie_przed = None
        s.commit()
    with k._lock:
        k._lock.notify_all()


def na(b, gdzie) -> list[str]:
    return [a["text"] for a in b.klient.wyslane() if a["channel"] == gdzie]


# --- zlecenie zaplanowane ---------------------------------------------------------------------------------------------
def test_kto_wyszedl_dostaje_wynik_prywatnie_a_kanal_jedno_zdanie(kanal, kolejka):  # noqa: F811
    k = zaplanuj(kanal, kolejka)
    kanal.czlonkowie = [BARTEK]
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    (z,) = kanal.zlecenia
    assert (z.miejsce.rozmowa, z.prywatna, z.zamknieta, z.historia) == (DM, True, True, [])
    (wynik,) = na(kanal, DM)
    assert WYNIK in wynik and "nie ma Cię już na nim" in wynik and "policz faktury z grudnia" in wynik
    assert "napisz mi na który" in wynik
    zlecono, zdanie = na(kanal, "C1")
    assert "Zacznę" in zlecono and zdanie == dns.W_WATKU


def test_kto_nadal_jest_dostaje_jak_dotad(kanal, kolejka):  # noqa: F811
    k = zaplanuj(kanal, kolejka)
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    assert na(kanal, DM) == [] and WYNIK in na(kanal, "C1")[-1] and not kanal.zlecenia[0].prywatna


def test_otwarty_kanal_bez_zmian(kanal, kolejka):  # noqa: F811
    kanal.klient.kanaly = [{"id": "C1", "is_private": False, "is_member": True}]
    kanal.czlonkowie = [BARTEK]
    k = zaplanuj(kanal, kolejka)
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    assert na(kanal, DM) == [] and WYNIK in na(kanal, "C1")[-1]


def test_restart_po_przeniesieniu_nie_wraca_na_kanal(kanal, kolejka):  # noqa: F811
    k = zaplanuj(kanal, kolejka)
    kanal.czlonkowie = [BARTEK]
    kanal.klient.bledy["chat.postMessage"] = "internal_error"
    pora_nadeszla(k)
    czekaj_az(lambda: kanal.zlecenia and w_kolejce() != [kol.PRACUJE])
    k.zatrzymaj()
    with sesja() as s:
        w = s.query(ZlecenieWKolejce).one()
        assert (w.rozmowa, w.watek, json.loads(w.dane)["prywatna"]) == (DM, "", True)
        w.nie_przed = datetime.now(UTC) - timedelta(minutes=1)
        s.commit()
    kanal.klient.bledy.clear()
    kanal.czlonkowie = [ANIA, BARTEK]  # wróciła: raz podjęta decyzja zostaje
    ile = len(na(kanal, "C1"))
    z_kolejka(kanal, kolejka(naraz=2))
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE], 15)
    assert len(na(kanal, "C1")) == ile and WYNIK in na(kanal, DM)[-1]


def test_slack_nie_odpowiada_najpierw_czeka_potem_prywatnie(kanal, kolejka):  # noqa: F811
    k = zaplanuj(kanal, kolejka)
    kanal.blad = "internal_error"
    for _ in range(dns.PROBY - 1):
        pora_nadeszla(k)
        czekaj_az(lambda: w_kolejce() == [kol.CZEKA] and not k.w_toku() and _odlozone())
    assert kanal.zlecenia == [] and len(na(kanal, "C1")) == 1 and na(kanal, DM) == []
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    assert "nie mogę sprawdzić" in na(kanal, DM)[-1] and WYNIK in na(kanal, DM)[-1]
    assert na(kanal, "C1")[1:] == [dns.KANAL_NIE_WIEM]  # nie mówimy, że wyszła, bo tego nie wiemy


def _odlozone() -> bool:
    with sesja() as s:
        w = s.query(ZlecenieWKolejce).one()
        return w.nie_przed is not None and w.proby == 0


def test_bez_uprawnienia_od_razu_prywatnie(kanal, kolejka):  # noqa: F811
    k = zaplanuj(kanal, kolejka)
    kanal.blad = "missing_scope"
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    assert "Zezwól" not in na(kanal, DM)[-1] and WYNIK in na(kanal, DM)[-1]  # Slack nie podał, czego brakuje
    assert na(kanal, "C1")[1:] == [dns.KANAL_NIE_WIEM]


@pytest.mark.parametrize(("brakuje", "ma"), [("mpim:read", ""), ("groups:read,mpim:read", "chat:write,groups:read")])
def test_rozmowa_kilku_osob_bez_uprawnienia_mpim_zostaje(kanal, kolejka, brakuje, ma):  # noqa: F811
    k = zaplanuj(kanal, kolejka)
    kanal.klient.bledy["conversations.info"] = "missing_scope"
    kanal.klient.brakuje, kanal.klient.ma = brakuje, ma
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    assert WYNIK in na(kanal, "C1")[-1] and not any(WYNIK in t for t in na(kanal, DM))


BRAKI = [
    ("groups:read", dns.NIE_WIEM_BEZ_ZGODY),
    ("groups:read,mpim:read", dns.NIE_WIEM_BEZ_ZGODY),
    ("", dns.NIE_WIEM_BEZ_LISTY),
]


@pytest.mark.parametrize(("brakuje", "wzor"), BRAKI)
@pytest.mark.parametrize(
    ("prosba", "en"), [("policz faktury z grudnia", False), ("add up the December invoices", True)]
)
def test_rada_zalezy_od_tego_czego_brakuje_w_slacku(kanal, kolejka, brakuje, wzor, prosba, en):  # noqa: F811
    k = zaplanuj(kanal, kolejka, prosba)
    kanal.klient.bledy["conversations.info"], kanal.klient.brakuje = "missing_scope", brakuje
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    tekst = na(kanal, DM)[-1]
    assert str(wersja(dns.dopisek(wzor, prosba, zadanie=False), en)) in tekst and WYNIK in tekst
    assert tekst.count("another channel" if en else "inny kanał") == 1
    assert (("Allow" if en else "Zezwól") in tekst) is ("groups:read" in brakuje)
    assert na(kanal, "C1")[1:] == [str(wersja(dwa(dns.KANAL_NIE_WIEM), en))]


@pytest.mark.parametrize("wyszla", [True, False])
def test_druga_proba_wie_co_pierwsza_juz_zapisala(kanal, kolejka, wyszla):  # noqa: F811
    """Pierwsza próba dopisała wiersz i stanęła na limicie. Zanim ruszyła druga, osoba wyszła z kanału."""
    k = zaplanuj(kanal, kolejka)
    klucze = []

    def praca(z):
        kl = slad_pracy.klucz(z.sterowanie, f"slack:{z.miejsce.zespol}:{z.zlecajacy}", z.miejsce)
        klucze.append((kl, slad_pracy.odczytaj(kl)))
        if len(klucze) == 1:
            slad_pracy.zapisano(kl, "lista_zapisz", "abc", "Dopisany wiersz: Nowak")
            slad_pracy.czesci(kl, [{"nr": 1, "tytul": "t", "polecenie": "p", "wynik": "treść z kanału"}])
            z.sterowanie.przerwanie, z.sterowanie.odlozone = Przerwanie(LIMIT, "Claude", time.time() + 3600), True
        return WYNIK

    kanal.wykonawca = praca
    pora_nadeszla(k)
    czekaj_az(lambda: len(klucze) == 1 and w_kolejce() == [kol.CZEKA] and not k.w_toku())
    if wyszla:
        kanal.czlonkowie = [BARTEK]
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    (stary, _), (nowy, slad) = klucze
    assert [z.wynik for z in slad.zapisy] == ["Dopisany wiersz: Nowak"]
    assert bool(slad.czesci) is not wyszla  # wynik pomocnika z zamkniętego kanału nie idzie dalej
    assert (stary != nowy) is wyszla and (slad_pracy.odczytaj(stary) is None) is wyszla


def test_zwykla_prosba_ktora_dlugo_czekala_tez_jest_sprawdzana(kanal, kolejka):  # noqa: F811
    k = zaplanuj(kanal, kolejka)
    with sesja() as s:
        w = s.query(ZlecenieWKolejce).one()
        w.dane = json.dumps(json.loads(w.dane) | {"sam": False})
        w.utworzono = datetime.now(UTC) - timedelta(hours=3)
        s.commit()
    kanal.czlonkowie = [BARTEK]
    pora_nadeszla(k)
    czekaj_az(lambda: w_kolejce() == [kol.GOTOWE])
    assert kanal.zlecenia[0].prywatna


# --- stałe zadania i przypomnienia ------------------------------------------------------------------------------------
C = "C0POUFNE01"


@pytest.fixture
def grupa(swiat):  # noqa: F811
    swiat.jest = True

    def czyta(rozmowa, osoba):
        assert (rozmowa, osoba) == (C, "U_ANIA")
        if isinstance(swiat.jest, Exception):
            raise swiat.jest
        return swiat.jest

    swiat.kanal.czyta = czyta
    return swiat


def stale(**kw) -> int:
    id_ = zaloz(rutyny.Gdzie("slack", "T1", C, False), **kw)
    d = zgody_rutyn._wpis(id_, Miejsce("slack", "T1", C, ""), "U_ANIA", False, "")
    zgody.udziel(d, zgody.Przycisk("slack:T1:U_ANIA"))
    return id_


def test_stale_zadanie_idzie_prywatnie_gdy_osoba_wyszla(grupa):
    id_ = stale(nazwa="raport z faktur")
    grupa.przewin(START + timedelta(days=1))
    assert grupa.kanal.w_rozmowie(C) == ["Raport: 3 nowe faktury."] and grupa.kanal.w_rozmowie("U_ANIA") == []
    grupa.jest = False
    grupa.przewin(START + timedelta(days=2))
    assert grupa.kanal.w_rozmowie(C)[1:] == [dns.KANAL_ZADANIE]  # reszta wie, czemu wyniki tu nie przychodzą
    assert "raport z faktur" not in dns.KANAL_ZADANIE
    (tekst,) = grupa.kanal.w_rozmowie("U_ANIA")
    assert tekst.endswith("Raport: 3 nowe faktury.") and "raport z faktur" in tekst and "ma się skończyć" in tekst
    assert grupa.wykonawca.zlecenia[-1].prywatna and dns.NOTA in grupa.wykonawca.zlecenia[-1].nota
    assert rutyna(id_).wynik == "ok" and przebieg.odczytaj(id_)["wpis"] is False
    grupa.przewin(START + timedelta(days=3))
    assert len(grupa.kanal.w_rozmowie("U_ANIA")) == 2 and len(grupa.kanal.w_rozmowie(C)) == 2  # mówi to raz
    grupa.jest = True  # wróciła na kanał: następny wynik znowu tam
    grupa.przewin(START + timedelta(days=4))
    assert len(grupa.kanal.w_rozmowie(C)) == 3
    grupa.jest = None  # i znowu nie wiadomo: nowa zmiana, nowe zdanie
    grupa.przewin(START + timedelta(days=5))
    assert grupa.kanal.w_rozmowie(C)[3:] == [dns.KANAL_ZADANIE_NIE_WIEM]


def test_bez_zgody_na_wpisy_zadanie_nic_nie_mowi_na_kanale(grupa):
    id_ = zaloz(rutyny.Gdzie("slack", "T1", C, False))
    grupa.jest = False
    grupa.przewin(START + timedelta(days=1))
    assert grupa.kanal.w_rozmowie(C) == [] and len(grupa.kanal.w_rozmowie("U_ANIA")) == 1
    assert rutyna(id_).wynik == "ok"


@pytest.mark.parametrize("zgoda", [True, False])
@pytest.mark.parametrize("na", [("C9", False), ("D-U_ANIA", True)])
def test_zmiana_miejsca_w_trakcie_pracy_nie_omija_zgody(grupa, monkeypatch, na, zgoda):
    """Praca ruszyła na kanał, a zadanie ma już inne miejsce: na kanał idzie tylko to, na co jest zgoda."""
    gdzie = rutyny.Gdzie("slack", "T1", C, False)
    id_ = stale(watek="100.1") if zgoda else zaloz(gdzie, watek="100.1")
    ocenione, stara, praca = [], zgody.ocen, grupa.rozmowa.wykonawca

    def zmienia(zl):
        with sesja() as s:
            r = s.get(Rutyna, id_)
            r.rozmowa, r.prywatna = na
        return praca(zl)

    monkeypatch.setattr(grupa.rozmowa, "wykonawca", zmienia)
    monkeypatch.setattr(zgody, "ocen", lambda d, *a, **k: ocenione.append(d.odbiorcy[0]) or stara(d, *a, **k))
    grupa.przewin(START + timedelta(days=1))
    assert ocenione and set(ocenione) == {zgody_rutyn.odbiorca("slack", "T1", C, "U_ANIA", False)}
    wynik = "Raport: 3 nowe faktury."
    assert (wynik in grupa.kanal.w_rozmowie(C)) is zgoda
    assert any(wynik in t for t in grupa.kanal.w_rozmowie("U_ANIA")) is not zgoda
    assert grupa.kanal.w_rozmowie(na[0]) == [] and grupa.kanal.wyslane == []  # wątek zadania jest gdzie indziej


def test_jednorazowe_z_watku_nie_szuka_tego_watku_w_rozmowie_prywatnej(grupa):
    stale(pora=Pora(JEDNORAZOWO, 9, data="2026-12-16"), watek="100.1")
    grupa.jest = False
    grupa.przewin(START + timedelta(days=1))
    assert grupa.kanal.w_rozmowie(C) == [] and len(grupa.kanal.w_rozmowie("U_ANIA")) == 1
    assert grupa.kanal.wyslane == [("100.1", dns.KANAL_RAZ)]  # jedno zdanie w wątku prośby


def test_przypomnienie_idzie_prywatnie_a_bez_sieci_wraca(grupa):
    zaloz(
        rutyny.Gdzie("slack", "T1", C, False),
        pora=Pora(JEDNORAZOWO, 9, data="2026-12-16"),
        przypomnienie=True,
        nazwa="umowa",
    )
    grupa.jest = URLError("brak sieci")
    grupa.przewin(START + timedelta(days=1))
    assert grupa.kanal.nowe == []
    grupa.jest = False
    grupa.przewin(START + timedelta(days=1, hours=1))
    assert grupa.kanal.w_rozmowie(C) == [dns.KANAL_PRZYPOMNIENIE]
    (tekst,) = grupa.kanal.w_rozmowie("U_ANIA")
    assert "przypomnienie" in tekst and "nie ma Cię już na nim" in tekst


@pytest.mark.parametrize(("brakuje", "wzor"), BRAKI)
@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize("przypomnienie", [False, True])
def test_rada_przy_stalym_zadaniu_i_przypomnieniu(grupa, monkeypatch, brakuje, wzor, en, przypomnienie):
    monkeypatch.setattr(rutyny, "pisze_po_angielsku", lambda *a, **k: en)
    if przypomnienie:
        pora = Pora(JEDNORAZOWO, 9, data="2026-12-16")
        zaloz(rutyny.Gdzie("slack", "T1", C, False), pora=pora, przypomnienie=True, nazwa="umowa")
    else:
        stale(nazwa="umowa")
    grupa.jest = dns.BrakUprawnienia(frozenset(brakuje.split(",")) - {""})
    grupa.przewin(START + timedelta(days=1))
    (tekst,) = grupa.kanal.w_rozmowie("U_ANIA")
    co = "wyślij mi raport z nowych faktur" if przypomnienie else "umowa"
    assert str(wersja(dns.dopisek(wzor, co, zadanie=not przypomnienie), en)) in tekst
    assert (("Allow" if en else "Zezwól") in tekst) is ("groups:read" in brakuje)
    assert grupa.kanal.w_rozmowie(C) == [str(wersja(dwa(dns.KANAL_BEZ_LISTY), en))]


# --- plik z całą odpowiedzią ------------------------------------------------------------------------------------------
def test_plik_z_cala_odpowiedzia_nie_zdradza_prywatnego_specjalisty(tmp_path):
    from docx import Document

    from openkamil import wykonawca
    from openkamil.__main__ import migruj

    migruj()
    with sesja() as s:
        s.add(
            Specjalista(
                nazwa="Rozwód", zakres="osoba", klucz="slack:T1:U_ANIA", autor="slack:T1:U_ANIA", instrukcja="x"
            )
        )
        s.add(Specjalista(nazwa="Kadry", zakres="zespol", klucz="slack:T1", autor="slack:T1:U_ANIA", instrukcja="x"))

    class Praca:
        def katalog_wynikow(self):
            return tmp_path

    tekst = "**Rozwód:** Mam terminy.\n**Rozwód**: Drugi termin.\n\n**Kadry:** Urlop wpisany.\n\nKoniec."
    (p,) = wykonawca._cala_w_pliku(Praca(), tekst)
    calosc = "\n".join(a.text for a in Document(p).paragraphs)
    assert "Rozwód" not in calosc and "Mam terminy." in calosc and "Drugi termin." in calosc
    assert "Kadry" in calosc and "Koniec." in calosc


def test_zdania_maja_angielski_odpowiednik():
    for k, v in vars(dns).items():
        if k.isupper() and isinstance(v, str) and k != "NOTA":  # nota jest dla modelu
            en = dwa(v, *("X",) * v.count("{}")).en
            assert en != v and not re.search(r"[ąćęłńóśźż]", en), v
