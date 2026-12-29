"""Seria maili: każda osoba dostaje swoje dane i swój plik, człowiek klika raz. SMTP jest udawany, nic nie wychodzi."""

import uuid

import openpyxl
import pytest

from openkamil import config, karta_zbiorcza, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie, NieWiadomo
from openkamil.poczta import konta, seria_maili, smtp
from openkamil.rozmowa.model import Miejsce

JA = "slack:T1:U0WL"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="U0WL")
WATEK = Miejsce("slack", "T1", "C1", "1700000000.0001")
KOLUMNY = ["Firma", "E-mail", "Kwota"]
TROJE = [
    ["Alfa", "alfa@test.local", "100,00 zł"],
    ["Beta", "beta@test.local", "20,50 zł"],
    ["Żuk", "zuk@test.local", "7 zł"],
]
PROSTY = {"temat": "Rozliczenie {Firma}", "tresc": "Dzień dobry,\ndo zapłaty: {Kwota}."}


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    k = konta.Konto(
        id="biuro",
        adres="biuro@test.local",
        nazwa="Biuro",
        imap_host="x.invalid",
        imap_port=1,
        smtp_host="x.invalid",
        smtp_port=1,
        login="biuro",
        tls="brak",
    )  # fmt: skip
    monkeypatch.setattr(konta, "konto", lambda skrzynka=None: k)
    monkeypatch.setattr(konta, "lista", lambda *_a: [k])
    monkeypatch.setattr(seria_maili, "PRZERWA", 0)


@pytest.fixture
def wyslane(monkeypatch):
    """Maile, które by wyszły: adres -> (treść, nazwy załączników, zawartości)."""
    poszly = []

    def udaje(_k, m):
        poszly.append(
            (
                str(m["To"]),
                str(m["Subject"]),
                m.get_body(preferencelist=("plain",)).get_content(),
                [(z.get_filename(), z.get_payload(decode=True)) for z in m.iter_attachments()],
            )
        )
        return (str(m["To"]),)

    monkeypatch.setattr(smtp, "wyslij", udaje)
    return poszly


def praca(zlecenie: str | None = None, **pliki: str) -> narzedzia.Praca:
    p = narzedzia.Praca(
        GDZIE, kto=JA, miejsce=WATEK, slowa=("wyślij wszystkim",), zlecenie=zlecenie or uuid.uuid4().hex
    )
    p.wejscie = p.katalog_wynikow().parent / f"wej-{uuid.uuid4().hex[:6]}"
    p.wejscie.mkdir()
    return p


def plik(p: narzedzia.Praca, nazwa: str, tekst: str = "x"):
    (p.wejscie / nazwa).write_text(tekst)


def seria(p: narzedzia.Praca, wiersze=TROJE, kolumny=KOLUMNY, **a) -> str:
    a = {"dane": {"kolumny": kolumny, "wiersze": wiersze}, **PROSTY, **a}
    return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_seria", p=p), a)


def karta(p: narzedzia.Praca) -> szkice.WidokSzkicu:
    assert len(p.szkice) == 1
    return szkice.szkic(p.szkice[0])


def kliknij(p: narzedzia.Praca):
    return szkice.zatwierdz(p.szkice[0], JA)


@pytest.mark.usefixtures("najpierw_karta")
def test_kazdy_dostaje_swoje_dane_po_jednym_kliknieciu(wyslane):
    p = praca()
    wynik = seria(p)
    assert "Na karcie: 3 maile" in wynik and not wyslane
    sz = karta(p)
    assert (
        sz.tytul.startswith("Wysłać 3 maile")
        and "biuro@test.local" in sz.dokad
        and "20,50 zł" in sz.podglad
        and "beta@test.local" in sz.podglad
    )
    r = kliknij(p)
    assert r.ok, r.tekst
    assert [(x[0], x[1]) for x in wyslane] == [
        ("alfa@test.local", "Rozliczenie Alfa"),
        ("beta@test.local", "Rozliczenie Beta"),
        ("zuk@test.local", "Rozliczenie Żuk"),
    ]
    assert "20,50 zł" in wyslane[1][2] and "100,00" not in wyslane[1][2]


@pytest.mark.parametrize(
    ("slowa", "poszlo"), [("wyślij wszystkim", 3), ("przygotuj maile z rozliczeniem dla tych firm", 0)]
)
def test_zlecenie_wyslania_wszystkim_idzie_od_razu_a_samo_przygotowanie_czeka(wyslane, slowa, poszlo):
    p = praca()
    p.slowa = (slowa,)
    a = {"dane": {"kolumny": KOLUMNY, "wiersze": TROJE}, **PROSTY, narzedzia.ZGODA: "wyślij wszystkim"}
    narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_seria", p=p), a)
    assert len(wyslane) == poszlo and len(p.szkice) == (0 if poszlo else 1)


@pytest.mark.usefixtures("najpierw_karta")
def test_lista_przed_przygotowaniem_maili_pyta_bez_ostrzezenia(wyslane, caplog):
    p = praca()
    a = {"dane": {"kolumny": KOLUMNY, "wiersze": TROJE}, **PROSTY}
    assert narzedzia._dzialanie(p, narzedzia._po_nazwie("poczta_seria", p=p), a) is None
    for _ in range(2):  # druga prośba porównuje się z kartą, która już czeka
        seria(p)
    assert not wyslane and karta(p).stan == szkice.CZEKA
    assert "opis działania" not in caplog.text


@pytest.mark.usefixtures("najpierw_karta")
def test_lista_z_excela_i_wlasny_zalacznik(wyslane):
    p = praca()
    w = openpyxl.Workbook()
    w.active.append(KOLUMNY)
    for x in (["FV/1 Alfa", "alfa@test.local", 100], ["Żuk & Syn", "zuk@test.local", 7.5], ["Razem", None, 107.5]):
        w.active.append(x)
    w.save(p.wejscie / "klienci.xlsx")
    plik(p, "Rozliczenie FV-1 Alfa.pdf", "dla alfy")
    plik(p, "rozliczenie_żuk - syn.pdf", "dla żuka")
    plik(p, "Regulamin.pdf", "wspólny")
    wynik = seria(p, dane=None, lista="klienci.xlsx", zalaczniki=["Rozliczenie {Firma}.pdf", "Regulamin.pdf"])
    assert "Na karcie: 2 maile" in wynik and "sumą" in wynik
    assert kliknij(p).ok
    assert [[t for _, t in x[3]] for x in wyslane] == [
        [b"dla alfy", "wspólny".encode()],
        ["dla żuka".encode(), "wspólny".encode()],
    ]


@pytest.mark.usefixtures("najpierw_karta")
def test_brak_pliku_adresu_albo_danych_pomija_tylko_te_osobe(wyslane):
    p = praca()
    wiersze = [*TROJE, ["Gama", "", "5 zł"], ["Delta", "delta(at)test.local", "5 zł"], ["Epsilon", "e@test.local", ""]]
    for f in ("Alfa", "Beta", "Delta", "Epsilon", "Gama", "Kowal"):
        plik(p, f"Rozliczenie {f}.pdf", f)
    wynik = seria(p, wiersze, zalaczniki=["Rozliczenie {Firma}.pdf"])
    assert "Na karcie: 2 maile" in wynik
    for co in (
        "brak: E-mail",
        "brak: Kwota",
        "nie jest adres",
        "nie ma pliku „Rozliczenie Żuk.pdf”",
        "Rozliczenie Kowal.pdf",
    ):
        assert co in wynik, co
        assert co in karta(p).podglad, co  # człowiek widzi to samo przed kliknięciem
    assert kliknij(p).ok and len(wyslane) == 2


@pytest.mark.usefixtures("najpierw_karta")
def test_cudzy_albo_niejednoznaczny_plik_nie_idzie_do_nikogo():
    p = praca()
    wiersze = [
        ["Kowalski", "a@test.local", "1"],
        ["Kowalski", "b@test.local", "2"],
        ["Nowak", "n@test.local", "3"],
        ["Lis", "l@test.local", "4"],
    ]
    for f in ("Kowalski", "Nowak", "Nowak (2)", "Lis"):
        plik(p, f"{f}.pdf", f)
    wynik = seria(p, wiersze, zalaczniki=["{Firma}.pdf"])
    assert "Na karcie: 1 mail." in wynik and "pasuje też do innej osoby" in wynik and "pasuje kilka plików" in wynik
    szkice.odrzuc(p.szkice[0], JA)
    p = praca()
    plik(p, "Kowalski.pdf")
    assert "Na karcie: 2 maile" in seria(p, wiersze[:2], zalaczniki=["{Firma}.pdf"], wspolne_pliki=True)


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("drugi", [["Kowalski", "", "2"], ["Kowalski", "b@test.local", ""]])
def test_plik_imiennika_bez_maila_nie_idzie_do_tego_pierwszego(drugi):
    p = praca()
    for f in ("Kowalski", "Lis"):
        plik(p, f"{f}.pdf", f)
    wiersze = [["Kowalski", "a@test.local", "1"], ["Lis", "l@test.local", "4"], drugi]
    wynik = seria(p, wiersze, zalaczniki=["{Firma}.pdf"])
    assert "Na karcie: 1 mail." in wynik and "pasuje też do innej osoby z listy (wiersz 3)" in wynik
    szkice.odrzuc(p.szkice[0], JA)
    p = praca()  # imiennik poza wybranymi wierszami to dalej inna osoba
    plik(p, "Kowalski.pdf")
    dane = {"kolumny": KOLUMNY, "wiersze": [["Kowalski", "a@test.local", "1"], ["Kowalski", "b@test.local", "2"]]}
    a = {"dane": dane, **PROSTY, "zalaczniki": ["{Firma}.pdf"], "wiersze": "1"}
    with pytest.raises(BladPamieci, match="innej osoby"):
        narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_seria", p=p), a)


@pytest.mark.usefixtures("najpierw_karta")
def test_jeden_mail_z_lista_pozycji_i_suma(wyslane):
    p = praca()
    kolumny = ["Klient", "Email", "Faktura", "Kwota", "Termin"]
    wiersze = [
        ["Alfa", "alfa@test.local", "FV/1", 1000, "2026-12-01"],
        ["Beta", "beta@test.local", "FV/2", 50, "2026-12-02"],
        ["Alfa", "ALFA@test.local", "FV/3", 234.5, "2026-12-03"],
        ["Gama", "gama@test.local", "FV/4", 10, "2026-12-03"],
        ["Gama", "gama@test.local", "FV/5", None, "2026-12-03"],
    ]
    wynik = seria(
        p,
        wiersze,
        kolumny,
        temat="Przypomnienie: {ile} do zapłaty",
        tresc="Dzień dobry, {Klient}.\n{lista}\nRazem: {suma: Kwota} zł",
        pozycja="- {Faktura}: {Kwota} zł",
    )
    assert "Na karcie: 2 maile" in wynik and "lista byłaby niepełna" in wynik and "gama@test.local" in wynik
    assert kliknij(p).ok
    adres, temat, tresc, _ = wyslane[0]
    assert (adres, temat) == ("alfa@test.local", "Przypomnienie: 2 do zapłaty")
    assert "- FV/1: 1000 zł\n- FV/3: 234,5 zł" in tresc and "Razem: 1\u00a0234,50 zł" in tresc


@pytest.mark.usefixtures("najpierw_karta")
def test_waluta_z_kolumny_nie_powtarza_sie(wyslane):
    p = praca()
    seria(p, tresc="Do zapłaty {Kwota} zł, razem {suma: Kwota} zł, {lista}", pozycja="{Kwota} zł")
    kliknij(p)
    assert "Do zapłaty 100,00 zł, razem 100,00\u00a0zł, 100,00 zł" in wyslane[0][2]


@pytest.mark.parametrize(
    ("zmiana", "slowa"),
    [
        ({"tresc": "{Imię}"}, "nie ma kolumny „Imię”"),
        ({"do": "ktos@test.local"}, "poczta_wyslij"),
        ({"do": "{Adres}"}, "nie ma kolumny „Adres”"),
        ({"tresc": "{lista}"}, "pozycja"),
        ({"pozycja": "{Kwota}"}, "wstaw {lista}"),
        ({"lista": "x.xlsx"}, "podaj lista"),
        ({"zalaczniki": ["{Firma}.pdf"]}, "Pliki w zleceniu"),
        ({"zalaczniki": ["regulamin.pdf"]}, "regulamin.pdf"),
        ({"dane": {"kolumny": ["Firma", "Kwota"], "wiersze": [["A", "1"]]}}, "w żadnej nie ma adresów"),
    ],
)
def test_blad_mowi_co_zrobic(zmiana, slowa):
    with pytest.raises(BladPamieci) as e:
        seria(praca(), **zmiana)
    assert slowa in str(e.value)


def test_za_dluga_lista_mowi_jak_podzielic():
    wiersze = [[f"F{i}", f"f{i}@test.local", "1"] for i in range(130)]
    with pytest.raises(BladPamieci, match=r"130 maili.*wiersze 1:100, potem od 101"):
        seria(praca(), wiersze)


@pytest.mark.usefixtures("najpierw_karta")
def test_dluga_karta_miesci_sie_a_calosc_jest_obok():
    p = praca()
    seria(
        p,
        [[f"Firma {i}", f"f{i}@test.local", f"{i} zł"] for i in range(1, 81)],
        tresc="Dzień dobry {Kwota}\n" + "x " * 600,
    )
    sz = karta(p)
    assert len(sz.podglad) <= karta_zbiorcza.MAX_KARTA and "Pierwszy mail:" in sz.podglad and "i jeszcze" in sz.podglad
    calosc = next(f for f in p.pliki if f.name == karta_zbiorcza.CALA_LISTA).read_text()
    assert "f80@test.local" in calosc and "80 zł" in calosc


@pytest.mark.usefixtures("najpierw_karta")
def test_powtorka_wysyla_tylko_brakujacym(wyslane, monkeypatch):
    udaje = smtp.wyslij

    def beta_odrzucona(k, m):
        if "beta" in str(m["To"]):
            raise BladPamieci("serwer nie zna adresu")
        return udaje(k, m)

    monkeypatch.setattr(smtp, "wyslij", beta_odrzucona)
    p = praca("zl-1")
    seria(p)
    assert "Udało się 2 z 3" in kliknij(p).tekst
    monkeypatch.setattr(smtp, "wyslij", udaje)
    p = praca("zl-1")  # ta sama praca, treść ułożona trochę inaczej
    wynik = seria(p, tresc="Witam, do zapłaty: {Kwota}")
    assert "Na karcie: 1 mail." in wynik and "już dostali" in wynik and "alfa@test.local" in wynik
    assert kliknij(p).ok and [x[0] for x in wyslane] == ["alfa@test.local", "zuk@test.local", "beta@test.local"]
    with pytest.raises(BladPamieci, match="jeszcze_raz"):
        seria(praca("zl-2"), TROJE[:1])  # inne zlecenie, ten sam mail
    assert "Na karcie: 1 mail." in seria(praca("zl-2"), TROJE[:1], jeszcze_raz=True)


@pytest.mark.usefixtures("najpierw_karta")
def test_ten_sam_mail_z_dwoch_kart_wychodzi_raz(wyslane):
    a, b = praca(), praca()
    seria(a)
    seria(b)
    assert kliknij(a).ok
    assert "wyszedł już z innej karty" in kliknij(b).tekst and len(wyslane) == 3


@pytest.mark.usefixtures("najpierw_karta")
def test_drugie_wywolanie_dopisuje_do_karty_i_nie_dubluje():
    p = praca()
    seria(p, TROJE[:2])
    seria(p, TROJE)
    assert len(karta_zbiorcza.pozycje(karta(p))) == 3
    seria(p, TROJE[:1], temat="Poprawka {Firma}")
    assert "Więcej niż jeden mail dostaną: alfa@test.local (2)" in karta(p).podglad


@pytest.mark.usefixtures("najpierw_karta")
def test_mail_o_nieznanym_losie_nie_idzie_drugi_raz_bez_sprawdzenia(wyslane, monkeypatch):
    udaje = smtp.wyslij

    def cisza(k, m):
        if "beta" in str(m["To"]):
            raise NieWiadomo("poczta rozłączyła się w trakcie")
        return udaje(k, m)

    monkeypatch.setattr(smtp, "wyslij", cisza)
    p = praca("zl-3")
    seria(p)
    kliknij(p)
    monkeypatch.setattr(smtp, "wyslij", udaje)
    with pytest.raises(BladPamieci, match="nie wiadomo, czy mail wyszedł: beta@test.local"):
        seria(praca("zl-3"))
    assert "Na karcie: 1 mail." in seria(praca("zl-3"), TROJE[1:2], jeszcze_raz=True)


@pytest.mark.usefixtures("najpierw_karta")
def test_limit_skrzynki_zatrzymuje_reszte(monkeypatch):
    proby = []

    def limit(_k, m):
        proby.append(str(m["To"]))
        raise BladPamieci("Mail nie wyszedł: 550 5.4.5 Daily user sending limit exceeded")

    monkeypatch.setattr(smtp, "wyslij", limit)
    p = praca()
    seria(p)
    r = kliknij(p)
    assert not r.ok and proby == ["alfa@test.local"] and "Pozostałych (2) nie zaczynałem" in r.tekst


@pytest.mark.usefixtures("najpierw_karta")
def test_zle_haslo_zatrzymuje_serie_od_razu(monkeypatch):
    proby = []

    def odmowa(_k, m):
        proby.append(str(m["To"]))
        raise konta.BladSkrzynki("haslo", "zmień hasło")

    monkeypatch.setattr(smtp, "wyslij", odmowa)
    p = praca()
    seria(p)
    r = kliknij(p)
    assert not r.ok and proby == ["alfa@test.local"] and "zatwierdź jeszcze raz" in r.tekst
    assert r.stan == szkice.CZEKA  # nic nie wyszło: po poprawieniu hasła wystarczy ta sama karta


@pytest.mark.usefixtures("najpierw_karta")
def test_zle_haslo_w_polowie_serii_nie_oddaje_karty(monkeypatch):
    """Część już wyszła: karta nie wraca do czekających, bo pierwszy mail poszedłby drugi raz."""
    proby = []

    def odmowa(_k, m):
        proby.append(str(m["To"]))
        if len(proby) == 2:
            raise konta.BladSkrzynki("haslo", "zmień hasło")
        return (str(m["To"]),)

    monkeypatch.setattr(smtp, "wyslij", odmowa)
    p = praca()
    seria(p)
    assert kliknij(p).stan != szkice.CZEKA and proby == ["alfa@test.local", "beta@test.local"]
    assert not kliknij(p).ok and len(proby) == 2


@pytest.mark.usefixtures("najpierw_karta")
def test_usunieta_skrzynka_mowi_czego_brakuje_a_po_podlaczeniu_ta_sama_karta(wyslane, monkeypatch):
    p, jest = praca(), konta.lista()
    seria(p)
    monkeypatch.setattr(konta, "lista", lambda *_a: [])
    r = kliknij(p)
    assert not r.ok and "Nie ma podłączonej skrzynki" in r.tekst and not wyslane
    monkeypatch.setattr(konta, "lista", lambda *_a: jest)
    assert kliknij(p).ok and len(wyslane) == 3
    assert not kliknij(p).ok and len(wyslane) == 3


@pytest.mark.usefixtures("najpierw_karta")
def test_inna_skrzynka_zostala_a_ta_z_karty_nie(wyslane, monkeypatch):
    p = praca()
    seria(p)

    def nie_ma(skrzynka=None):
        raise BladPamieci("skrzynki biuro@test.local już nie ma")

    monkeypatch.setattr(konta, "konto", nie_ma)
    assert "Pozostałych (2) nie zaczynałem" in kliknij(p).tekst and not wyslane


@pytest.mark.usefixtures("najpierw_karta")
def test_dlugi_wynik_nie_gubi_nieudanych(wyslane, monkeypatch):
    udaje = smtp.wyslij

    def ostatni_zly(k, m):
        if "f60@" in str(m["To"]):
            raise BladPamieci("serwer nie zna adresu")
        return udaje(k, m)

    monkeypatch.setattr(smtp, "wyslij", ostatni_zly)
    p = praca()
    seria(p, [[f"Firma {i}", f"f{i}@test.local", f"{i} zł"] for i in range(1, 61)])
    tekst = kliknij(p).tekst
    assert "Udało się 59 z 60" in tekst and "f60@test.local" in tekst and len(tekst) <= szkice.MAX_WYNIK


@pytest.mark.usefixtures("najpierw_karta")
def test_nieuzupelnione_miejsce_jest_na_karcie():
    p = praca()
    seria(p, tresc="Dzień dobry {Firma}, [data spotkania]")
    assert "[data spotkania]" in karta(p).podglad and "nieuzupełnione" in karta(p).podglad
