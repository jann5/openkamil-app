"""Zgoda na jedno miejsce działa tylko w nim, a „też” dokłada następne, zamiast kasować poprzednie."""

import json

import pytest

from openkamil import config, dysk, dysk_windows, narzedzia, szkice, zakres, zakres_gdzie, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.pamiec import BladPamieci
from tests.system import BIURKO
from tests.test_zakres import do_rutyny, mail, poczta, praca, uruchomienie, zrob  # noqa: F401

FOLDERY = ("sklep", "biuro", "gabinet", "sklep stary")


@pytest.fixture
def mac(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    dom = tmp_path / "dom"
    monkeypatch.setattr(dysk.Path, "home", classmethod(lambda cls: dom))
    monkeypatch.setattr(dysk_windows, "znany_folder", lambda _n: None)  # Pulpit też w tym folderze domowym
    for f in FOLDERY:
        (dom / "Desktop" / f).mkdir(parents=True)
        (dom / "Desktop" / f / "menu.txt").write_text("kawa")
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(dom)]))
    return dom / "Desktop"


def kopia(p, folder, nazwa) -> bool:
    """Czy zapis w tym folderze mieści się w którejś zgodzie. Sam zwykły zapis pliku i tak nie wymaga karty."""
    return w_zgodzie(p, akcja="kopiuj", plik=str(folder / "menu.txt"), cel=str(folder / nazwa))


def w_zgodzie(p, **a) -> bool:
    n = narzedzia._po_nazwie("dysk_zmien", p=p)
    return any(not zakres_gdzie.poza(n, z, a) for z in zakres.zakresy(p))


SKLEP, BIURO = "Nie pytaj mnie o zmiany plików w folderze sklep", "W folderze biuro też"


def dawna(p, cytat, folder, **a) -> str:
    """Tak zapisał to model na żywo (zlecenia 1836 i 1840): folder w polu, które opisywało ludzi."""
    return zrob(p, "zadanie_zgoda", cytat=cytat, dzialania=["dysk_zmien"], grupa=str(folder), na_stale=True, **a)


def test_t204_zgoda_na_folder_nie_dziala_w_innym_a_tez_nie_kasuje(mac):
    p = praca(SKLEP, BIURO)
    dawna(p, SKLEP, mac / "sklep")
    dawna(p, BIURO, mac / "biuro", zastepuje=[])
    assert [kopia(p, mac / f, "nowe.txt") for f in FOLDERY] == [True, True, False, False]


def test_t204_na_kanalach(monkeypatch):
    p = praca("na #sklep pisz sam", "na #biuro też")
    for c, k in (("na #sklep pisz sam", "#sklep"), ("na #biuro też", "#biuro")):
        zrob(p, "zadanie_zgoda", cytat=c, dzialania=["slack_napisz"], komu=[k], na_stale=True, zastepuje=[])
    assert sorted(z.zgoda.odbiorcy for z in zakres.lista(p)) == [("#biuro",), ("#sklep",)]


def zgoda(p, cytat, *gdzie, na=("dysk_zmien",), **a) -> str:
    miejsca = [{"nazwa": n, "id": str(i)} for n, i in gdzie]
    return zrob(p, "zadanie_zgoda", cytat=cytat, dzialania=list(na), gdzie=miejsca, **{"na_stale": True, **a})


@pytest.mark.parametrize("kolejnosc", [("sklep", "biuro"), ("biuro", "sklep")])
def test_pole_gdzie(mac, kolejnosc):
    cytaty = {"sklep": SKLEP, "biuro": BIURO}
    p = praca(*cytaty.values())
    for f in kolejnosc:
        t = zgoda(p, cytaty[f], (f, mac / f), zastepuje=[])
        assert f"tylko tutaj: {BIURKO} › {f}" in t
    assert "Obok niej działają dalej" in t and f"{BIURKO} › {kolejnosc[0]}" in t
    assert [kopia(p, mac / f, "nowe.txt") for f in FOLDERY] == [True, True, False, False]
    # inna rozmowa, bez tamtych słów
    p = praca("posprzątaj", watek="1800.1")
    assert [kopia(p, mac / f, "nowe2.txt") for f in FOLDERY] == [True, True, False, False]


def test_podfolder_tak_a_wyniesienie_z_folderu_pyta(mac):
    p = praca(SKLEP)
    zgoda(p, SKLEP, ("sklep", mac / "sklep"))
    sklep, gabinet = mac / "sklep", mac / "gabinet"
    assert w_zgodzie(p, akcja="kopiuj", plik=str(sklep / "menu.txt"), cel=str(sklep / "2026/x.txt"))
    assert not w_zgodzie(p, akcja="przenies", plik=str(sklep / "menu.txt"), cel=str(gabinet / "m.txt"))
    assert not w_zgodzie(p, akcja="przenies", plik=str(gabinet / "menu.txt"), cel=str(sklep / "m.txt"))


@pytest.mark.parametrize(
    ("nazwa", "folder", "blad"),
    [
        ("gabinet", "gabinet", "osoba nie napisała"),
        ("sklep", "gabinet", "a nie „sklep”"),
        ("sklep", "sklep stary", "a nie „sklep”"),
        ("sklep", "sklepik", "Nie ma tu"),
        ("sklep", "", "a nie „sklep”"),  # całe Biurko pod nazwą jednego folderu
    ],
)
def test_miejsce_musi_nazwac_czlowiek_i_musi_istniec(mac, nazwa, folder, blad):
    p = praca(SKLEP)
    with pytest.raises(BladPamieci, match=blad):
        zgoda(p, SKLEP, (nazwa, mac / folder))
    assert zakres.lista(p) == []


def test_bez_miejsca_zgoda_nie_powstaje_a_wszedzie_jest_nazwane(mac):
    c = "Nie pytaj mnie o zmiany plików"
    p = praca(c)
    with pytest.raises(BladPamieci, match="w którym miejscu"):
        zrob(p, "zadanie_zgoda", cytat=c, dzialania=["dysk_zmien"])
    assert zakres.lista(p) == []
    assert "tylko tutaj: wszędzie" not in (t := zgoda(p, c, ("wszędzie", ""))) and "wszędzie" in t
    assert kopia(p, mac / "gabinet", "a.txt")


def test_ta_sama_i_szersza_zgoda_zastepuje(mac):
    p = praca(SKLEP, BIURO, "pliki zmieniaj sam wszędzie")
    zgoda(p, SKLEP, ("sklep", mac / "sklep"))
    assert "Ta zgoda już jest" in zgoda(p, SKLEP, ("sklep", mac / "sklep"))
    t = zgoda(p, SKLEP, ("sklep", mac / "sklep"), dziennie=3)
    assert "Zastąpiła poprzednią" in t and len(zakres.lista(p)) == 1
    zgoda(p, BIURO, ("biuro", mac / "biuro"), zastepuje=[])
    assert len(zakres.lista(p)) == 2
    zgoda(p, "pliki zmieniaj sam wszędzie", ("wszędzie", ""))
    assert [z.gdzie for z in zakres.lista(p)] == [("*",)]


def test_zmiana_zgody_w_innej_rozmowie_nie_wymaga_nazwy_od_nowa(mac):
    p = praca(SKLEP)
    zgoda(p, SKLEP, ("sklep", mac / "sklep"))
    pola = json.loads(zakres.pola(zakres.lista(p)[0]))
    p = praca("zmieniaj sam, ale najwyżej 3 dziennie", watek="1800.1")
    zrob(p, "zadanie_zgoda", cytat="zmieniaj sam, ale najwyżej 3 dziennie", **pola, dziennie=3)
    (z,) = zakres.lista(p)
    assert (z.gdzie, z.dziennie) == ((str(mac / "sklep"),), 3)


def test_dawny_zapis_dziala_tylko_w_swoim_folderze_i_nie_ginie(mac):
    p = praca(SKLEP, BIURO)
    dawna(p, SKLEP, mac / "sklep")
    with sesja() as s:  # tak leży w bazie zgoda sprzed tej zmiany
        s.get(ZgodaStala, zakres.lista(p)[0].id).odbiorcy = json.dumps([f"grupa:pliki w {mac / 'sklep'}"])
    zgoda(p, BIURO, ("biuro", mac / "biuro"), zastepuje=[])
    assert [kopia(p, mac / f, "nowe.txt") for f in FOLDERY] == [True, True, False, False]


def test_stale_zadanie_pisze_na_dwa_kanaly_i_na_zaden_trzeci():
    slowa = ("codziennie wrzucaj menu na #sklep", "na #biuro też")
    p = praca(*slowa)
    zrob(p, "zadanie_zgoda", cytat=slowa[0], dzialania=["slack_napisz"], komu=["#sklep"])
    do_rutyny(zakres.lista(p)[0].id)
    zrob(p, "zadanie_zgoda", cytat=slowa[1], dzialania=["slack_napisz"], komu=["#biuro"], zastepuje=[])
    u = uruchomienie()
    assert {o for z in zakres.zakresy(u) for o in z.odbiorcy} == {"#sklep", "#biuro"}
    assert "#sklep" in zakres.nota(7) and "#biuro" in zakres.nota(7)


def test_opis_obok_kanalu_nie_otwiera_innych_kanalow():
    p = praca("na #sklep pisz sam", "co słychać na #gabinet?")
    zrob(p, "zadanie_zgoda", cytat="na #sklep pisz sam", dzialania=["slack_napisz"], komu=["#sklep"], grupa="sklep")
    (z,), n = zakres.lista(p), narzedzia._po_nazwie("slack_napisz", p=p)

    def poza(nazwa, id_):
        a = {"kanal": f"<#{id_}|{nazwa}>", "tekst": "Kawa"}
        return zakres._poza(p, n, z, a, narzedzia._dzialanie(p, n, a), (f"slack:T1:{id_}",))

    assert not poza("sklep", "C0SKLEP01") and poza("gabinet", "C0GABINET1")


def test_kanal_podany_jako_miejsce_wraca_do_komu():
    p = praca("na #sklep pisz sam")
    with pytest.raises(BladPamieci, match="podaj w komu"):
        zgoda(p, "na #sklep pisz sam", ("#sklep", "#sklep"), na=["slack_napisz"])


NOTION = {"usluga": "notion", "narzedzie": "notion-update-page"}


@pytest.mark.parametrize(
    ("narzedzie", "gdzie", "a", "wolno"),
    [
        ("obsidian_zapisz", "Firma/Sklep", {"_sciezka": "Firma/Sklep/menu.md"}, True),
        ("obsidian_zapisz", "Firma/Sklep", {"_sciezka": "firma/sklep.md"}, True),
        ("obsidian_dopisz", "Firma/Sklep", {"_sciezka": "Firma/Sklep stary/menu.md"}, False),
        ("mac_kalendarz_zmien", "Praca", {"akcja": "dodaj", "kalendarz": "praca"}, True),
        ("mac_kalendarz_zmien", "Praca", {"akcja": "dodaj", "kalendarz": "Dom"}, False),
        ("mac_kalendarz_zmien", "Praca", {"akcja": "dodaj"}, False),
        ("mac_kalendarz_zmien", "Praca", {"akcja": "zmien", "_bylo": {"kalendarz": "Praca"}}, True),
        (
            "mac_kalendarz_zmien",
            "Praca",
            {"akcja": "zmien", "kalendarz": "Dom", "_bylo": {"kalendarz": "Praca"}},
            False,
        ),
        (
            "mac_kalendarz_zmien",
            "Praca",
            {"_pozycje": [{"argumenty": {"kalendarz": "Praca"}}, {"argumenty": {"kalendarz": "Dom"}}]},
            False,
        ),
        ("wiedza_zmien", "notion", {**NOTION, "argumenty": {"page_id": "p1"}}, True),
        ("wiedza_zmien", "notion", {"usluga": "confluence", "argumenty": {"page_id": "p1"}}, False),
        ("wiedza_zmien", "p1", {**NOTION, "argumenty": {"page_id": "p1"}}, True),
        ("wiedza_zmien", "p1", {**NOTION, "argumenty": {"page_id": "p2"}}, False),
        ("wiedza_zmien", "p1", {**NOTION, "argumenty": {"page_id": "p1", "target_page": "p2"}}, False),
        ("wiedza_zmien", "p1", {**NOTION, "argumenty": {"page_id": "p9", "parent": {"page_id": "p1"}}}, True),
    ],
)
def test_kazde_narzedzie_pilnuje_swojego_miejsca(narzedzie, gdzie, a, wolno):
    n = next(x for x in narzedzia._wszystkie() if x.nazwa == narzedzie)
    z = zakres.Zakres(widok(gdzie), frozenset({narzedzie}))
    assert (zakres_gdzie.poza(n, z, a) == "") is wolno


def widok(*gdzie):
    from datetime import UTC, datetime

    from openkamil import zgody

    pola = {"id": 1, "kto": "wlasciciel", "rodzaj": "zadanie", "opis": "x", "zrodlo": "slowa"}
    pola |= {"odbiorcy": tuple(f"gdzie:{g}" for g in gdzie), "utworzono": datetime.now(UTC)}
    wymagane = {f.name: None for f in zgody.Zgoda.__dataclass_fields__.values()}
    return zgody.Zgoda(**{**wymagane, **pola})


def test_kazde_narzedzie_ze_zgoda_na_zadanie_ma_odbiorce_albo_miejsce():
    """Nowe narzędzie nie może po cichu działać na zgodzie w każdym miejscu."""
    do_ludzi = {"poczta_wyslij", "poczta_seria", "slack_napisz", "teams_napisz", "telegram_napisz"}
    do_ludzi |= {"discord_napisz", "slack_zareaguj", "przegladarka_zatwierdz_klik", "ekran_zatwierdz_krok"}
    do_ludzi |= {"plik_dopisz"}  # atrapa z conftest
    skrzynka = {"poczta_porzadkuj"}
    reszta = {n.nazwa for n in narzedzia._wszystkie() if n.w_zakresie and n.schemat_wejscia is None}
    assert reszta - set(zakres_gdzie.CZYTA) <= do_ludzi | skrzynka


# --- nowe miejsce z innej rozmowy: obok czy zamiast -------------------------------------------------------------------
MIEJSCA = {
    "kanał": ("slack_napisz", "komu", "#social", "#oferty"),
    "mail": ("poczta_wyslij", "komu", "ala@firma.pl", "ola@firma.pl"),
    "folder": ("dysk_zmien", "gdzie", "sklep", "biuro"),
}


@pytest.fixture
def druga(mac, poczta, request):  # noqa: F811
    """Zgoda na pierwsze miejsce z jednej rozmowy, a potem słowa o drugim w innej."""
    narzedzie, pole, a, b = MIEJSCA[request.param]

    def zapisz(slowa, gdzie, watek, **reszta):
        p = praca(slowa.format(a=a, b=b), watek=watek)
        cel = [{"nazwa": gdzie, "id": str(mac / gdzie)}] if pole == "gdzie" else [gdzie]
        reszta = {"cytat": p.slowa[0], "dzialania": [narzedzie], "na_stale": True, pole: cel, **reszta}
        return p, *narzedzia.wywolaj(p, "zadanie_zgoda", reszta)

    p, _, blad = zapisz("na {a} działaj sam", a, "1700.1")
    assert not blad
    return zapisz, b, zakres.lista(p)[0].id


@pytest.mark.parametrize("druga", MIEJSCA, indirect=True)
@pytest.mark.parametrize(
    ("slowa", "zostaje"),
    [
        ("od teraz działaj sam tylko na {b}", False),
        ("zamiast na {a} działaj sam na {b}", False),
        ("na {b} też działaj sam", True),
        ("from now on post on your own only to {b}", False),
        ("post on your own to {b} as well", True),
    ],
)
def test_nowe_miejsce_wymaga_wyboru_obok_czy_zamiast(druga, slowa, zostaje):
    zapisz, b, stara = druga
    p, wynik, blad = zapisz(slowa, b, "1800.1")
    assert blad and f"nr {stara}:" in str(wynik) and [z.id for z in zakres.lista(p)] == [stara]  # nic po cichu
    p, wynik, blad = zapisz(slowa, b, "1800.1", zastepuje=[] if zostaje else [stara])
    assert not blad, wynik
    assert (stara in {z.id for z in zakres.lista(p)}) is zostaje and len(zakres.lista(p)) == 1 + zostaje
    assert ("Bez pytania dalej też" in str(wynik) or "Still without asking" in str(wynik)) is zostaje


@pytest.mark.parametrize("druga", ["kanał"], indirect=True)
def test_tylko_gdy_obie_zgody_juz_sa(druga):
    zapisz, b, stara = druga
    zapisz("na {b} też działaj sam", b, "1800.1", zastepuje=[])
    p, wynik, blad = zapisz("jednak działaj sam tylko na {b}", b, "1900.1")
    assert blad and len(zakres.lista(p)) == 2
    p, wynik, blad = zapisz("jednak działaj sam tylko na {b}", b, "1900.1", zastepuje=[stara])
    assert not blad and [z.zgoda.odbiorcy for z in zakres.lista(p)] == [("#oferty",)]
    assert zapisz("na {a} działaj sam", "#social", "1950.1", zastepuje=[999])[2]  # numeru spoza listy nie ma


def test_dwa_miejsca_z_jednej_wiadomosci_dzialaja_razem():
    p = praca("na #social pisz sam i na #oferty też pisz sam")
    for cytat, k in (("na #social pisz sam", "#social"), ("na #oferty też pisz sam", "#oferty")):
        zrob(p, "zadanie_zgoda", cytat=cytat, dzialania=["slack_napisz"], komu=[k], na_stale=True)
    assert len(zakres.lista(p)) == 2


# --- T212: jednorazowe zlecenie nie rusza zgody na stałe -------------------------------------------------------------
STALA_NA = {
    "kanał": ("slack_napisz", {"komu": ["#social"]}, {"komu": ["#oferty"]}),
    "mail": ("poczta_wyslij", {"komu": ["biuro@firma.pl"]}, {"komu": ["sklep@firma.pl"]}),
    "folder": ("dysk_zmien", {"gdzie": "sklep"}, {"gdzie": "biuro"}),
}
SLOWA_STALEJ = "na #social, biuro@firma.pl i w folderze sklep działaj zawsze sam"
ZLECENIA = {
    "grupa": ("poinformuj wszystkich klientów", {"grupa": "wszyscy klienci"}),
    "z pliku": ("wyślij do osób z pliku klienci.csv", {"zrodlo": "klienci.csv"}),
    "inne miejsce": ("teraz zrób to na #oferty, sklep@firma.pl i w folderze biuro", 2),
    "to samo miejsce": (f"teraz zrób to raz: {SLOWA_STALEJ}", 1),
}


@pytest.fixture(params=STALA_NA)
def stala(request, mac):
    """Zgoda na stałe z innej rozmowy i sposób na zapis następnej z nowej wiadomości."""
    narzedzie, *miejsca = STALA_NA[request.param]

    def pola(a: dict) -> dict:
        return {**a, "gdzie": [{"nazwa": a["gdzie"], "id": str(mac / a["gdzie"])}]} if "gdzie" in a else a

    def zapisz(slowa, a, watek="1800.1", **reszta):
        if request.param == "folder" and not isinstance(
            a, int
        ):  # pliki nie mają listy ludzi: tu „do wszystkich” = wszędzie
            a = {"gdzie": [{"nazwa": "wszędzie", "id": ""}]}
        else:
            a = pola(miejsca[a - 1] if isinstance(a, int) else a)
        p = praca(slowa, watek=watek)
        return narzedzia.wywolaj(p, "zadanie_zgoda", {"cytat": slowa, "dzialania": [narzedzie], **a, **reszta})

    assert not zapisz(SLOWA_STALEJ, 1, "1700.1", na_stale=True)[1]
    return zapisz, zakres.lista(praca("x"))[0]


def _stoi(z) -> bool:
    return z.id in {x.id for x in zakres.lista(praca("x", watek="2000.1"))}


@pytest.mark.parametrize("watek", ["1700.1", "1800.1"], ids=["ta rozmowa", "inna rozmowa"])
@pytest.mark.parametrize("zlecenie", ZLECENIA)
def test_t212_jedno_zlecenie_zostawia_zgode_na_stale(stala, zlecenie, watek):
    zapisz, z = stala
    slowa, a = ZLECENIA[zlecenie]
    # model nic nie mówi o czasie: program pyta jego, a nie zgaduje i nie kasuje
    wynik, blad = zapisz(slowa, a, watek)
    assert blad and wynik.count("na_stale") and f"nr {z.id}" in wynik and _stoi(z)
    wynik, blad = zapisz(slowa, a, watek, na_stale=False, zastepuje=[z.id])
    assert blad and "nie zmienia zgody na stałe" in wynik and _stoi(z)
    wynik, blad = zapisz(slowa, a, watek, na_stale=False)
    # to samo miejsce jest już w zgodzie na stałe, więc nie ma czego zapisywać
    juz = f"Obok niej działają dalej: nr {z.id}" if not zlecenie.startswith("to samo") else "Ta zgoda już jest"
    assert not blad and _stoi(z) and juz in wynik
    # nowa rozmowa: z jednego zlecenia nic nie zostało, a stała działa jak przedtem
    assert [x.id for x in zakres.zakresy(praca("x", watek="2000.1"))] == [z.id]


def test_t212_decyzja_o_pytaniu_dalej_zmienia_zgode_na_stale(stala):
    zapisz, z = stala
    slowa = "od teraz jednak sam tylko na #oferty, sklep@firma.pl i w folderze biuro"
    assert not zapisz(slowa, 2, na_stale=True, zastepuje=[z.id])[1]
    assert not _stoi(z) and len(zakres.lista(praca("x"))) == 1


def test_t212_zgoda_na_stale_dla_listy_nie_zdejmuje_nazwanego_miejsca_po_cichu(stala):
    zapisz, z = stala
    slowa, a = ZLECENIA["grupa"]
    if "dysk_zmien" in z.narzedzia:
        return  # „wszędzie” obejmuje ten folder na pewno, więc zastępuje
    wynik, blad = zapisz(slowa, a, na_stale=True)  # słowa są jednym zleceniem, więc zgoda też jest tylko na nie
    assert not blad and "na to zlecenie" in wynik and _stoi(z)
    assert not zapisz(slowa, a, na_stale=True, zastepuje=[])[1] and _stoi(z)


def test_t212_jedno_zlecenie_w_rozmowie_stalego_zadania_nie_zabiera_mu_zgody():
    slowa = "raport wrzucaj na #social sam"
    p = praca(slowa)
    zrob(p, "zadanie_zgoda", cytat=slowa, dzialania=["slack_napisz"], komu=["#social"])
    do_rutyny((z := zakres.lista(p)[0]).id)
    slowa = "poinformuj wszystkie kanały"
    p = praca(slowa)
    a = {"cytat": slowa, "dzialania": ["slack_napisz"], "grupa": "wszystkie kanały", "na_stale": False}
    wynik, blad = narzedzia.wywolaj(p, "zadanie_zgoda", a)
    assert blad and "zastepuje" in wynik
    assert not narzedzia.wywolaj(p, "zadanie_zgoda", {**a, "zastepuje": []})[1]
    assert [x.id for x in zakres.zakresy(uruchomienie())] == [z.id]


# --- T213 (część): bez kliknięcia nie ma zgody „z przycisku” ----------------------------------------------------------
@pytest.mark.parametrize("slowem", [True, False], ids=["nowa wiadomość", "przycisk"])
def test_t213_zgoda_na_karte_dalej_zapisuje(slowem, poczta):  # noqa: F811
    p = praca("od dziś wysyłaj maile do klientów bez pytania")
    mail(p, "ala@klient.pl")
    if slowem:
        zrob(praca("tak, wyślij"), "szkice_zatwierdz", szkice=p.szkice, zgoda_czlowieka="tak, wyślij")
    else:
        assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok
    assert len(poczta) == 1 and [z.zrodlo for z in zgody.lista(zakres.osoba(p))] == ["przycisk"]
