"""Pamięć firmy: źródła, sprzeczności i historia faktów, cofanie, zakres ograniczony, prywatność rozmów jeden na jeden,
encje (klienci, osoby, projekty), ustalenia i limit przeglądu. Dane fikcyjne."""

from datetime import UTC, datetime

import pytest

from openkamil import narzedzia, pamiec, pamiec_encje, pamiec_tekst
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie, LimitPrzegladu, Zrodlo

ANIA = Gdzie("slack:T1:UANIA", "slack:T1", autor="Ania")
BOSS = Gdzie("slack:T1:UBOSS", "slack:T1", autor="Szef")
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola")
ANIA_DM = Gdzie("slack:T1:UANIA", "slack:T1", autor="Ania", prywatna=True)
INNY_ZESPOL = Gdzie("slack:T2:UPIOTR", "slack:T2")
APLIKACJA = Gdzie()


@pytest.fixture(autouse=True)
def baza():
    migruj()


def _teksty(g, **kw):
    return {f.tekst for f in pamiec.fakty(g, **kw)}


def test_tekst_odmiana_i_ogonki():
    assert {pamiec_tekst.rdzenie(w)[0] for w in ["faktura", "faktury", "fakturę", "fakturach", "fakturami"]} == {
        "faktur"
    }
    assert pamiec_tekst.duplikat("Faktury wysyłamy do Oli.", "faktury wysylamy do oli")
    assert not pamiec_tekst.duplikat("Faktury wysyłamy do Oli", "Faktury wysyłamy do Piotra")
    rdz = pamiec_tekst.rdzenie("Pan Kowalski z Hurtowni Demo dzwonił", ze_stop=True)
    assert pamiec_tekst.zawiera_nazwe(rdz, "Hurtownia Demo")
    assert pamiec_tekst.podobienstwo_nazw("Hurtownia Demo", "hurtowni demo") >= pamiec_encje.PODOBNA


def test_duplikat_dopisuje_zrodlo_zamiast_drugiego_faktu():
    a = pamiec.zapisz_fakt(ANIA, "Faktury wysyłamy do Oli", zrodlo=Zrodlo("slack", "C1/1.1", "Ania", "zlecenie"))
    b = pamiec.zapisz_fakt(OLA, "faktury wysylamy do oli.", zrodlo=Zrodlo("teams", "R9/2.2", "Ola", "zlecenie"))
    assert b.id == a.id and b.duplikat and not a.duplikat
    h = pamiec.historia_faktu(ANIA, a.id)
    assert [(z["kanal"], z["kto"]) for z in h["zrodla"]] == [("slack", "Ania"), ("teams", "Ola")]
    assert len(pamiec.fakty(ANIA)) == 1


def test_ten_sam_temat_nowszy_wygrywa_a_stary_jest_w_historii():
    stary = pamiec.zapisz_fakt(ANIA, "Faktury wysyłamy do Oli", temat="Kto dostaje faktury")
    nowy = pamiec.zapisz_fakt(BOSS, "Od stycznia faktury wysyłamy do Piotra", temat="kto dostaje  FAKTURY")
    assert nowy.zastapil == (stary.id,)
    assert _teksty(ANIA) == {"Od stycznia faktury wysyłamy do Piotra"}
    assert "Faktury wysyłamy do Oli" in _teksty(ANIA, stany=(pamiec.ZASTAPIONY,))
    h = pamiec.historia_faktu(ANIA, stary.id)
    assert h["stan"] == pamiec.ZASTAPIONY and h["zastapiony_przez"] == nowy.id
    assert "zastąpiony" in h["wersje"][0]["powod_zmiany"] and h["wersje"][0]["kto"] == "Szef"
    # Inny temat niczego nie zastępuje.
    pamiec.zapisz_fakt(ANIA, "Raporty w piątki", temat="raporty")
    assert len(pamiec.fakty(ANIA)) == 2


def test_cofniecie_przywraca_zastapiony_fakt():
    stary = pamiec.zapisz_fakt(ANIA, "Spotkanie zespołu w poniedziałek", temat="spotkanie zespołu")
    nowy = pamiec.zapisz_fakt(ANIA, "Spotkanie zespołu we wtorek", temat="spotkanie zespołu")
    wynik = pamiec.cofnij_fakt(ANIA, nowy.id)
    assert f"[{stary.id}]" in wynik
    assert _teksty(ANIA) == {"Spotkanie zespołu w poniedziałek"}
    with pytest.raises(BladPamieci):
        pamiec.cofnij_fakt(ANIA, nowy.id)  # już cofnięty


def test_poprawka_i_zapomnienie_da_sie_cofnac():
    f = pamiec.zapisz_fakt(ANIA, "Biuro otwarte od 8")
    pamiec.zmien_fakt(ANIA, f.id, "Biuro otwarte od 9", powod="nowe godziny")
    assert pamiec.historia_faktu(ANIA, f.id)["wersje"][0]["powod_zmiany"] == "nowe godziny"
    assert "Biuro otwarte od 8" in pamiec.cofnij_fakt(ANIA, f.id)
    assert "da się cofnąć" in pamiec.zmien_fakt(ANIA, f.id, "")
    assert pamiec.fakty(ANIA) == []
    pamiec.cofnij_fakt(ANIA, f.id)
    assert _teksty(ANIA) == {"Biuro otwarte od 8"}
    assert "na zawsze" in pamiec.usun_na_zawsze(ANIA, f.id)
    with pytest.raises(BladPamieci):
        pamiec.historia_faktu(ANIA, f.id)


def test_zakres_ograniczony_widza_tylko_wskazane_osoby():
    f = pamiec.zapisz_fakt(ANIA, "Podwyżka dla Oli od lutego", "ograniczony", dostep=["slack:T1:UBOSS"])
    assert f.zakres == "ograniczony"
    assert "Podwyżka dla Oli od lutego" in _teksty(ANIA_DM)
    assert "Podwyżka dla Oli od lutego" in _teksty(Gdzie("slack:T1:UBOSS", "slack:T1", prywatna=True))
    assert "Podwyżka dla Oli od lutego" not in _teksty(OLA)
    # Na otwartym kanale odpowiedź czyta cały zespół: wiedza ograniczona nie trafia tam nawet osobie z dostępem.
    assert "Podwyżka dla Oli od lutego" not in _teksty(ANIA)
    assert "Podwyżka dla Oli od lutego" not in _teksty(BOSS)
    # W zamkniętej rozmowie tylko wtedy, gdy każdy w niej ma dostęp.
    assert "Podwyżka dla Oli od lutego" in _teksty(Gdzie("slack:T1:UANIA", "slack:T1", widzowie=("slack:T1:UBOSS",)))
    assert "Podwyżka dla Oli od lutego" not in _teksty(
        Gdzie("slack:T1:UANIA", "slack:T1", widzowie=("slack:T1:UBOSS", "slack:T1:UOLA"))
    )
    assert pamiec.szukaj_faktow(OLA, "podwyżka") == []
    assert "Podwyżka dla Oli od lutego" not in _teksty(APLIKACJA)
    with pytest.raises(BladPamieci):
        pamiec.zmien_fakt(OLA, f.id, "")


def test_rozmowa_prywatna_zapisuje_w_pamieci_osoby():
    zakres, uwaga = pamiec.zakres_zapisu(ANIA_DM, "zespol", ["Pamiętaj, że wolę krótkie maile"])
    assert zakres == "osoba" and "prywatn" in uwaga
    assert pamiec.zakres_zapisu(ANIA_DM, "zespol", ["Zapamiętaj to dla całego zespołu: raporty w piątki"]) == (
        "zespol",
        None,
    )
    assert pamiec.zakres_zapisu(ANIA, "zespol", []) == ("zespol", None)
    assert pamiec.zakres_zapisu(ANIA_DM, "osoba", []) == ("osoba", None)
    with pytest.raises(BladPamieci):
        pamiec.zakres_zapisu(ANIA, "wszyscy", [])


def test_narzedzie_w_rozmowie_prywatnej_nie_zapisuje_dla_zespolu():
    token, praca = narzedzia.otworz(ANIA_DM)
    try:
        praca.slowa = ["Wolę dostawać faktury w PDF"]
        tekst, blad = narzedzia.wywolaj(praca, "pamiec_zapisz", {"tekst": "Ania woli faktury w PDF"})
        assert not blad and "prywatn" in tekst
    finally:
        narzedzia.zamknij(token)
    assert "Ania woli faktury w PDF" in _teksty(ANIA)
    assert "Ania woli faktury w PDF" not in _teksty(OLA)


def test_encje_lacza_fakty_z_roznych_watkow():
    pamiec_encje.zapisz_encje(ANIA, "klient", "Hurtownia Demo", aliasy=["HD"], opis="Hurtownia z Poznania (fikcyjna)")
    pamiec_encje.zapisz_encje(ANIA, "osoba", "Jan Kowalski")
    pamiec_encje.powiaz(ANIA, "Jan Kowalski", "Hurtownia Demo", "pracuje w")
    w1 = pamiec.zapisz_fakt(ANIA, "Hurtownia Demo płaci przelewem w 14 dni", zrodlo=Zrodlo("slack", "C1/1"))
    w2 = pamiec.zapisz_fakt(OLA, "Ceny dla Hurtowni Demo ustala Ola", zrodlo=Zrodlo("slack", "C2/5"))
    w3 = pamiec.zapisz_fakt(BOSS, "Jan Kowalski woli telefon niż mail", zrodlo=Zrodlo("teams", "R1/3"))
    assert "Hurtownia Demo" in w1.encje and "Hurtownia Demo" in w2.encje and "Jan Kowalski" in w3.encje
    o = pamiec_encje.o_encji(OLA, "hurtowni demo")
    assert o.encja.nazwa == "Hurtownia Demo"
    assert {f.id for f in o.fakty} == {w1.id, w2.id}
    assert [(n, f.id) for n, f in o.przez_powiazane] == [("Jan Kowalski", w3.id)]
    tekst = o.tekst()
    assert "pracuje w: Jan Kowalski" in tekst and "przelewem" in tekst and "telefon" in tekst
    # Szukanie po odmienionej nazwie znajduje fakty encji, także te bez słowa z zapytania.
    assert w1.id in {f.id for f in pamiec.szukaj_faktow(OLA, "Co wiemy o Hurtowni Demo?")}
    # Ta sama encja w innej odmianie nie robi duplikatu.
    pamiec_encje.zapisz_encje(OLA, "klient", "Hurtowni Demo")
    assert [e.nazwa for e in pamiec_encje.encje(OLA, "klient")] == ["Hurtownia Demo"]


def test_prywatny_fakt_o_kliencie_nie_wycieka_do_innych():
    pamiec_encje.zapisz_encje(ANIA, "klient", "Piekarnia Kłos")
    pamiec.zapisz_fakt(ANIA, "Piekarnia Kłos zamawia co wtorek")
    pamiec.zapisz_fakt(ANIA, "Nie lubię dzwonić do Piekarni Kłos", "osoba")
    pamiec.zapisz_fakt(ANIA, "Piekarnia Kłos dostanie rabat 10%", "ograniczony", dostep=["slack:T1:UBOSS"])
    dla_oli = pamiec_encje.o_encji(OLA, "Piekarnia Kłos").tekst()
    assert "wtorek" in dla_oli and "dzwonić" not in dla_oli and "rabat" not in dla_oli
    assert {f.tekst for f in pamiec.szukaj_faktow(OLA, "piekarnia kłos")} == {"Piekarnia Kłos zamawia co wtorek"}
    dla_szefa = pamiec_encje.o_encji(Gdzie("slack:T1:UBOSS", "slack:T1", prywatna=True), "Piekarnia Kłos").tekst()
    assert "rabat" in dla_szefa and "dzwonić" not in dla_szefa
    assert "rabat" not in pamiec_encje.o_encji(BOSS, "Piekarnia Kłos").tekst()  # otwarty kanał
    assert "dzwonić" in pamiec_encje.o_encji(ANIA, "Piekarnia Kłos").tekst()
    # Inny zespół nie zna tej encji wcale.
    with pytest.raises(BladPamieci):
        pamiec_encje.o_encji(INNY_ZESPOL, "Piekarnia Kłos")


def test_encja_z_rozmowy_prywatnej_zostaje_prywatna():
    pamiec_encje.zapisz_encje(ANIA_DM, "projekt", "Remont biura", opis="tajny plan")
    assert pamiec_encje.znajdz_encje(ANIA, "Remont biura") is not None
    assert pamiec_encje.znajdz_encje(OLA, "Remont biura") is None


def test_ustalenia_po_terminie_i_zrobione():
    pozniej = pamiec.zapisz_fakt(
        ANIA, "Wyślę ofertę Hurtowni Demo", rodzaj="ustalenie", kto_obiecal="Ania", termin=datetime(2027, 1, 20)
    )
    wczesniej = pamiec.zapisz_fakt(
        OLA, "Zadzwonię do Piekarni", rodzaj="ustalenie", kto_obiecal="Ola", termin=datetime(2027, 1, 5, tzinfo=UTC)
    )
    bez = pamiec.zapisz_fakt(BOSS, "Przejrzę umowy", rodzaj="ustalenie", kto_obiecal="Szef")
    assert [f.id for f in pamiec.ustalenia(ANIA)] == [wczesniej.id, pozniej.id, bez.id]
    assert [f.id for f in pamiec.ustalenia(ANIA, kto="ola")] == [wczesniej.id]
    assert "do 05.01.2027" in wczesniej.linia() and "otwarte" in wczesniej.linia()
    pamiec.oznacz_zrobione(OLA, wczesniej.id)
    assert wczesniej.id not in {f.id for f in pamiec.ustalenia(ANIA)}
    assert wczesniej.id in {f.id for f in pamiec.ustalenia(ANIA, otwarte=False)}
    with pytest.raises(BladPamieci):
        pamiec.oznacz_zrobione(ANIA, pamiec.zapisz_fakt(ANIA, "Zwykły fakt").id)


def test_limit_przegladu_cwierc_faktow():
    ids = [pamiec.zapisz_fakt(ANIA, f"Fakt numer {n} o kliencie {n}").id for n in range(12)]
    limit = LimitPrzegladu.dla(ANIA)
    assert limit.dozwolone == 3
    for i in ids[:3]:
        pamiec.zmien_fakt(ANIA, i, "", limit=limit)
    with pytest.raises(BladPamieci, match="25%"):
        pamiec.zmien_fakt(ANIA, ids[3], "", limit=limit)
    assert len(pamiec.fakty(ANIA)) == 9


def test_narzedzia_mcp_pamieci_firmy():
    token, praca = narzedzia.otworz(ANIA)
    w = lambda n, **a: narzedzia.wywolaj(praca, n, a)  # noqa: E731
    k = lambda n, **a: w("narzedzia_wywolaj", nazwa=n, argumenty=a)  # noqa: E731  narzędzia z katalogu
    try:
        assert w("pamiec_encja")[1]  # nie ma go na liście, tylko w katalogu
        assert not k("pamiec_encja", rodzaj="klient", nazwa="Hurtownia Demo", opis="fikcyjny klient")[1]
        tekst, blad = w("pamiec_zapisz", tekst="Hurtownia Demo płaci w 14 dni", temat="płatności hurtowni")
        assert not blad and "Hurtownia Demo" in tekst
        tekst, blad = w("pamiec_zapisz", tekst="Wyślę cennik", rodzaj="ustalenie", kto="Ania", termin="2027-01-10")
        assert not blad
        assert "Wyślę cennik" in k("pamiec_ustalenia")[0]
        assert "14 dni" in w("pamiec_o", nazwa="hurtowni demo")[0]
        fid = pamiec.fakty(ANIA, rodzaj="fakt")[0].id
        assert not w("pamiec_zmien", id=fid, tekst="Hurtownia Demo płaci w 30 dni", powod="nowa umowa")[1]
        assert "nowa umowa" in k("pamiec_historia", id=fid)[0]
        assert not k("pamiec_cofnij", id=fid)[1]
        assert "14 dni" in w("pamiec_o", nazwa="Hurtownia Demo")[0]
    finally:
        narzedzia.zamknij(token)
    token, praca = narzedzia.otworz(ANIA, przeglad=True)
    try:
        tekst, blad = narzedzia.wywolaj(
            praca, "narzedzia_wywolaj", {"nazwa": "pamiec_cofnij", "argumenty": {"id": fid}}
        )
        assert blad and "przegl" in tekst
    finally:
        narzedzia.zamknij(token)


@pytest.mark.tylko_sqlite
def test_migracja_pamieci_w_gore_i_w_dol(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    from openkamil.__main__ import KORZEN

    url = f"sqlite:///{tmp_path / 'baza.db'}"
    cfg = Config()
    cfg.set_main_option("script_location", str(KORZEN / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0005")
    s = create_engine(url)
    try:
        assert "encje" not in inspect(s).get_table_names()
        assert "temat" not in {k["name"] for k in inspect(s).get_columns("pamiec")}
    finally:
        s.dispose()
    command.upgrade(cfg, "head")
    s = create_engine(url)
    try:
        tabele = set(inspect(s).get_table_names())
        assert {
            "encje",
            "encje_powiazania",
            "pamiec_encje",
            "pamiec_zrodla",
            "pamiec_wersje",
            "pamiec_dostep",
        } <= tabele
    finally:
        s.dispose()


def test_po_usunieciu_kamil_wie_komu_fakt_zniknal():
    """Usunięty wpis kilku osób nie jest „zniknął dla całego zespołu”: Kamil dostaje w wyniku, kto go widział."""
    kilku = pamiec.zapisz_fakt(ANIA_DM, "Podwyżka dla Oli od lutego", "ograniczony", dostep=["slack:T1:UBOSS"])
    wszyscy = pamiec.zapisz_fakt(ANIA_DM, "Biuro zamykamy o 17", "zespol")
    jedna = pamiec.zapisz_fakt(ANIA_DM, "Ania woli krótkie odpowiedzi", "osoba")
    assert "tylko wybrane osoby, nie cały zespół" in pamiec.zmien_fakt(ANIA_DM, kilku.id, "")
    assert "znika dla wszystkich" in pamiec.zmien_fakt(ANIA_DM, wszyscy.id, "")
    assert "tylko ta osoba" in pamiec.zmien_fakt(ANIA_DM, jedna.id, "")
