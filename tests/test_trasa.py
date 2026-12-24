"""Trasa przez wiele adresów: rozpoznanie adresów, kolejność, godziny, plik i linki. Bez sieci: spis i drogi są podstawione."""

import io
import itertools
import json
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlsplit

import openpyxl
import pytest

from openkamil import config, seria, trasa
from openkamil.pamiec import BladPamieci
from openkamil.trasa import Miejsce
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików

# Wymyślone miasto na siatce: numer ulicy to kilometry na wschód, numer domu to kilometry na północ (w przybliżeniu).
SPIS = [
    ("Wzorowo", "ulica Prosta", "1", "00-001", 52.00, 21.00, "{Polska,mazowieckie,wzorowy,Wzorowo}"),
    ("Wzorowo", "ulica Prosta", "5", "00-001", 52.02, 21.00, "{Polska,mazowieckie,wzorowy,Wzorowo}"),
    ("Wzorowo", "ulica Prosta", "9", "00-001", 52.04, 21.00, "{Polska,mazowieckie,wzorowy,Wzorowo}"),
    ("Wzorowo", "ulica Jana Kowalskiego", "10", "00-002", 52.00, 21.05, "{Polska,mazowieckie,wzorowy,Wzorowo}"),
    ("Wzorowo", "ulica Długa", "3A", "00-003", 52.03, 21.05, "{Polska,mazowieckie,wzorowy,Wzorowo}"),
    ("Dąbrowa", "", "15", "11-111", 52.30, 21.00, "{Polska,mazowieckie,wzorowy,Dąbrowa}"),
    ("Dąbrowa", "", "15", "22-222", 50.30, 19.00, "{Polska,śląskie,inny,Dąbrowa}"),
    ("Wola Mała", "", "7", "05-555", 52.10, 21.10, "{Polska,mazowieckie,wzorowy,Miasteczko}"),
]
bez = seria.klucz


def _spis(pytanie: str) -> dict:
    """Jak prawdziwy spis: „[kod] Miasto, Ulica Nr”, „[kod] Miejscowość Nr”, „Miasto, Ulica”; zły kod to brak wyniku."""
    m = re.fullmatch(r"(?:(\d\d-\d{3}) )?([^,]+?)(?:, (.+?))?(?: (\d+\w*))?", pytanie)
    if not m:
        return {"results": None}
    kod, miasto, ulica, nr = m.groups()
    wynik = {}
    for c, s, n, k, y, x, j in SPIS:
        if bez(c) != bez(miasto) or kod and kod != k or nr and nr.upper() != n:
            continue
        if ulica and not set(trasa._slowa(ulica)) <= set(trasa._slowa(s)) or not ulica and s and nr:
            continue
        r = {"city": c, "street": s, "number": n if nr else None, "code": k, "x": x, "y": y, "jednostka": j}
        wynik[str(len(wynik) + 1)] = {**r, "accuracy": 1.0}
        if not nr:
            break
    return {"results": wynik or None}


@pytest.fixture
def siec(monkeypatch):
    pytania: list[str] = []

    def pobierz(url: str):
        pytania.append(unquote(url))
        if url.startswith(trasa.SPIS):
            return _spis(parse_qs(urlsplit(url).query)["address"][0])
        punkty = [tuple(map(float, p.split(",")))[::-1] for p in url.split("/driving/")[1].split("?")[0].split(";")]
        km = [[trasa._km(a, b) * 1000 for b in punkty] for a in punkty]
        return {"distances": km, "durations": [[x / 1000 * 60 for x in w] for w in km]}  # minuta na kilometr

    monkeypatch.setattr(trasa, "_pobierz", pobierz)
    for s in (trasa._ADRESY, trasa._DROGI):
        monkeypatch.setattr(s, "odstep", 0)
    monkeypatch.setattr(trasa.ustawienia(), "trasa_serwer", "https://routing.przyklad/routed-{rodzaj}")
    od_nowa()
    yield pytania
    od_nowa()


def od_nowa() -> None:
    trasa._spis.cache_clear()
    trasa._tabela.cache_clear()
    trasa._ADRESY.zeruj()
    trasa._DROGI.zeruj()


@pytest.mark.parametrize(
    ("adres", "gdzie", "uwaga"),
    [
        ("Wzorowo, ul. Prosta 5", "Prosta 5, 00-001 Wzorowo", ""),
        ("ul. Prosta 5, 00-001 Wzorowo", "Prosta 5, 00-001 Wzorowo", ""),
        ("Prosta 5 m. 12, Wzorowo", "Prosta 5, 00-001 Wzorowo", ""),
        ("ul. Prosta 5/12, Wzorowo, Polska", "Prosta 5, 00-001 Wzorowo", ""),
        ("Prosta 5 Wzorowo", "Prosta 5, 00-001 Wzorowo", ""),
        ("Wzorowo ul. Prosta 5", "Prosta 5, 00-001 Wzorowo", ""),
        ("Wzorowo Prosta 5", "Prosta 5, 00-001 Wzorowo", ""),
        ("Prosta, 5, 00-001, Wzorowo", "Prosta 5, 00-001 Wzorowo", ""),
        ("wzorowo, dluga 3 a", "Długa 3A, 00-003 Wzorowo", ""),
        ("Kowalskiego 10, 00-002 Wzorowo", "Jana Kowalskiego 10, 00-002 Wzorowo", ""),
        ("Piekarnia Zorza, ul. Prosta 5, Wzorowo", "Prosta 5, 00-001 Wzorowo", ""),
        ("Prosta 5\n00-001 Wzorowo", "Prosta 5, 00-001 Wzorowo", ""),
        ("Prosta 5, 00-950 Wzorowo", "Prosta 5, 00-001 Wzorowo", ""),  # kod urzędu
        ("Prosta 5, 01-999 Wzorowo", "Prosta 5, 00-001 Wzorowo", "w spisie ma kod 00-001"),
        ("Prosta 77, Wzorowo", "Prosta, 00-001 Wzorowo", "w spisie nie ma tego numeru, biorę środek ulicy"),
        ("Prosta, Wzorowo", "Prosta, 00-001 Wzorowo", "bez numeru domu, biorę środek ulicy"),
        ("Wola Mała 7, 05-555 Miasteczko", "Wola Mała 7, 05-555 Wola Mała", ""),
        ("Dąbrowa 15, 11-111 Dąbrowa", "Dąbrowa 15, 11-111 Dąbrowa", ""),
    ],
)
def test_adres_zapisany_po_ludzku(siec, adres, gdzie, uwaga):
    m = Miejsce(adres)
    assert trasa.znajdz(m) == ""
    assert (m.znaleziony, m.uwaga) == (gdzie, uwaga)


@pytest.mark.parametrize(
    "adres", ["Wola Mała 7, Wzorzec Wielki", "Wola Mała 7, 80-001 Wzorzec", "Prosta 5, 80-001 Wzorowo"]
)
def test_miejsce_w_innej_czesci_polski_to_pytanie_a_nie_zgadywanie(siec, adres):
    powod = trasa.znajdz(Miejsce(adres))
    assert "w spisie jest" in powod and "mazowieckie" in powod


def test_wspolrzedne_zamiast_adresu(siec):
    m = Miejsce("Hotel Wzór, 48.20849, 16.37208")
    assert trasa.znajdz(m) == "" and (m.lat, m.lon, m.znaleziony) == (48.20849, 16.37208, "Hotel Wzór")
    assert trasa._na_mape(m) == "48.20849,16.37208"
    assert not siec


def test_niejasne_i_nieznane_adresy_razem_z_droga_dalej(siec):
    miejsca = [Miejsce(x) for x in ("Dąbrowa 15", "Prosta 5, Wzorowo", "Nieistniejąca 4, Nigdzie")]
    with pytest.raises(BladPamieci) as e:
        trasa.znajdz_wszystkie(miejsca)
    t = str(e.value)
    assert "2 z 3" in t and "Dąbrowa 15" in t and "śląskie, gmina Dąbrowa" in t and "Nigdzie" in t
    assert "współrzędne" in t and "Prosta" not in t


@pytest.mark.parametrize(
    ("t", "ile"),
    [("8", 480), ("8:30", 510), ("08.30", 510), ("08:30:00", 510), ("od 9", 540), ("", None), (None, None)],
)
def test_godziny(t, ile):
    assert trasa.godzina(t, "od") == ile


def test_zla_godzina():
    with pytest.raises(BladPamieci, match="to nie godzina"):
        trasa.godzina("rano", "od")


def _losowe(n: int, ziarno: int, okna: bool = False) -> tuple[list[Miejsce], list[list[float]]]:
    r = random.Random(ziarno)  # noqa: S311
    p = [(r.uniform(0, 40), r.uniform(0, 40)) for _ in range(n + 1)]
    m = [Miejsce(str(i), postoj=r.choice([0, 10, 20])) for i in range(n)]
    for x in m if okna else []:
        if r.random() < 0.5:
            x.od = 480 + r.randrange(0, 180, 30)
            x.do = x.od + r.choice([30, 60, 120])
    return m, [[((a - c) ** 2 + (b - d) ** 2) ** 0.5 * r.uniform(1, 1.3) for c, d in p] for a, b in p]


@pytest.mark.parametrize("okna", [False, True])
def test_male_trasy_sa_najlepsze_z_mozliwych(okna):
    for ziarno in range(12):
        m, c = _losowe(6, ziarno, okna)
        for start, koniec in ((6, 6), (6, None), (None, None)):
            s = trasa._Szukanie(m, c, 480, start, koniec)
            naj = min(s.ocen(list(k)) for k in itertools.permutations(range(6)))
            jest = s.ocen(s.dokladnie())
            if naj[0] == 0:
                assert jest == pytest.approx(naj)
            else:
                assert jest[0] > 0  # nikt nie zdąży wszędzie; ważne, żeby nie udawać


def test_duze_trasy_prawie_najlepsze(monkeypatch):
    monkeypatch.setattr(trasa, "SZUKAJ_S", 0.4)
    for ziarno in range(4):
        m, c = _losowe(11, ziarno)
        s = trasa._Szukanie(m, c, 480, 11, 11)
        assert s.ocen(s.blisko())[2] <= s.ocen(s.dokladnie())[2] * 1.03
    m, c = _losowe(60, 1)
    k = trasa._Szukanie(m, c, 480, 60, 60).blisko()
    assert sorted(k) == list(range(60))


ADRESY = [
    {"adres": "Prosta 9, Wzorowo", "nazwa": "Nowak"},
    {"adres": "Kowalskiego 10, Wzorowo"},
    {"adres": "Prosta 5, Wzorowo", "nazwa": "Zorza"},
    {"adres": "Długa 3A, Wzorowo"},
]


def test_trasa_z_rozmowy(wejscie, siec, mcp):  # noqa: F811
    narzedzie, _, _ = mcp()
    tekst, blad = narzedzie("trasa_uloz", adresy=ADRESY, start="Prosta 1, Wzorowo", powrot=True)
    assert not blad, tekst
    kolejnosc = re.findall(r"^\d\. \d\d:\d\d (?:\w+, )?(\w+(?: \w+)? \w+), 00", tekst, re.M)
    assert kolejnosc in (
        ["Prosta 5", "Prosta 9", "Długa 3A", "Jana Kowalskiego 10"],
        ["Jana Kowalskiego 10", "Długa 3A", "Prosta 9", "Prosta 5"],
    )
    assert "Start 08:00: Prosta 1" in tekst and "Powrót " in tekst and "W podanej kolejności byłoby" in tekst
    assert "Przyjąłem: wyjazd 08:00, postój 10 min." in tekst and "OpenStreetMap" in tekst
    link = re.search(r"https://www\.google\S+", tekst)[0]
    q = parse_qs(urlsplit(link).query)
    assert q["origin"] == q["destination"] == ["Prosta 1, 00-001 Wzorowo"] and len(q["waypoints"][0].split("|")) == 4
    # Na zewnątrz idą same adresy i współrzędne, bez nazw klientów.
    assert not any("Nowak" in x or "Zorza" in x for x in siec)


def test_umowiona_godzina_wazniejsza_niz_kilometry(wejscie, siec, mcp):  # noqa: F811
    narzedzie, _, _ = mcp()
    adresy = [dict(x) for x in ADRESY]
    adresy[0]["do"] = "8:06"
    tekst, _ = narzedzie("trasa_uloz", adresy=adresy, start="Prosta 1, Wzorowo", wyjazd="8:00")
    assert re.search(r"^1\. 08:04 Nowak", tekst, re.M) and "PO CZASIE" not in tekst
    adresy[1]["do"] = "8:06"
    tekst, _ = narzedzie("trasa_uloz", adresy=adresy, start="Prosta 1, Wzorowo", wyjazd="8:00")
    assert "PO CZASIE: miało być do 08:06" in tekst and "W 1 miejscu nie da się zdążyć" in tekst
    adresy[1] = {**ADRESY[1], "od": "11:00"}
    tekst, _ = narzedzie("trasa_uloz", adresy=adresy, start="Prosta 1, Wzorowo", wyjazd="8:00")
    assert re.search(r"^4\. .*Kowalskiego 10.*czeka do 11:00", tekst, re.M)


def test_kolejnosc_czlowieka_i_sam_dojazd(wejscie, siec, mcp):  # noqa: F811
    narzedzie, _, _ = mcp()
    tekst, _ = narzedzie("trasa_uloz", adresy=ADRESY, kolejnosc="podana", postoj_min=0)
    assert re.search(r"1\. 08:00 Nowak.*\n2\. .*Kowalskiego 10.*\n3\. .*Zorza.*\n4\. .*Długa", tekst)
    assert "W podanej kolejności" not in tekst
    tekst, blad = narzedzie("trasa_uloz", adresy=[ADRESY[0]], start="Prosta 1, Wzorowo")
    assert not blad and "Razem 4,4 km i 4 min" in tekst
    tekst, blad = narzedzie("trasa_uloz", adresy=[ADRESY[0]])
    assert blad and "start" in tekst


def test_trasa_z_pliku_ma_kolumny_czlowieka_i_nawigacje(wejscie, siec, mcp):  # noqa: F811
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Dostawy na wtorek"])
    ws.append([])
    ws.append(["Klient", "Ulica", "Kod", "Miasto", "Telefon", "Do godziny"])
    ws.append(["Nowak", "Prosta 9", "00-001", "Wzorowo", "600 000 001", None])
    ws.append(["Kowal", "Kowalskiego 10", "00-002", "Wzorowo", "600 000 002", None])
    ws.append(["Zorza", "Prosta 5/2", "00-001", "Wzorowo", "600 000 003", None])
    ws.append(["Bez adresu", None, None, None, "600 000 004", None])
    ws.append(["Długi", "Długa 3 A", "00-003", "Wzorowo", "600 000 005", "8:06"])
    wb.save(wejscie / "dostawy.xlsx")
    narzedzie, _, praca = mcp()
    arg = {
        "lista": "dostawy.xlsx",
        "start": "Prosta 1, Wzorowo",
        "powrot": True,
        "kolumny": {"adres": ["Ulica", "Kod", "Miasto"], "nazwa": "Klient", "do": "Do godziny"},
    }
    tekst, blad = narzedzie("trasa_uloz", **arg)
    assert not blad, tekst
    assert "dostawy - trasa.xlsx" in tekst and "W wierszach 7 nie ma adresu" in tekst
    ws = openpyxl.load_workbook(praca.katalog_wynikow() / "dostawy - trasa.xlsx").active
    w = [[c.value for c in r] for r in ws.iter_rows()]
    assert w[0][:4] == ["Lp.", "Godzina", "Klient", "Ulica"] and w[0][-1] == "Nawigacja"
    assert [r[0] for r in w[1:7]] == ["Start", 1, 2, 3, 4, "Koniec"] and w[2][2] == "Długi"
    assert {r[6] for r in w[2:6]} == {f"600 000 00{i}" for i in (1, 2, 3, 5)}
    assert ws.cell(3, len(w[0])).hyperlink.target.endswith("destination=D%C5%82uga%203A%2C%2000-003%20Wzorowo")
    tekst, blad = narzedzie("trasa_uloz", **{**arg, "kolumny": {"adres": ["Adres"]}})
    assert blad and "nie ma kolumny Adres" in tekst and "Ulica" in tekst


def test_dluga_trasa_w_kilku_linkach_bez_luk():
    p = [trasa.Przystanek(Miejsce("x", znaleziony=f"Świętokrzyska {i}, 00-001 Wzorowo"), 0, 0, 1, 1) for i in range(30)]
    czesci = [parse_qs(urlsplit(x).query) for x in trasa.linki([y.miejsce for y in p], "rowerem")]
    assert all(a["destination"] == b["origin"] for a, b in itertools.pairwise(czesci))
    po_kolei = [czesci[0]["origin"][0]]
    for c in czesci:
        assert len(c["waypoints"][0].split("|")) <= trasa.W_LINKU and c["travelmode"] == ["bicycling"]
        po_kolei += [*c["waypoints"][0].split("|"), c["destination"][0]]
    assert po_kolei == [x.miejsce.znaleziony for x in p]
    assert all(len(x) <= trasa.MAX_LINK for x in trasa.linki([y.miejsce for y in p], "rowerem"))


def test_bez_mapy_drog_przyblizenie_nazwane_w_rozmowie_i_w_pliku(wejscie, siec, mcp, monkeypatch):  # noqa: F811
    pobierz, powod = trasa._pobierz, [OSError()]

    def bez_drog(url):
        if "routing" in url:
            raise powod[0]
        return pobierz(url)

    monkeypatch.setattr(trasa, "_pobierz", bez_drog)
    narzedzie, _, praca = mcp()
    arg = {"adresy": ADRESY, "start": "Prosta 1, Wzorowo", "nazwa": "Objazd"}
    tekst, blad = narzedzie("trasa_uloz", **arg)
    assert not blad and "PRZYBLIŻENIE: " in tekst and "Serwis z mapami dróg nie odpowiada" in tekst
    assert "w linii prostej" in tekst and "Razem ok. " in tekst and "https://www.google" in tekst
    assert "OpenStreetMap" not in tekst  # z tych map nic tu nie ma
    ws = openpyxl.load_workbook(praca.katalog_wynikow() / "Objazd.xlsx").active
    komorki = [str(c.value) for r in ws.iter_rows() for c in r if c.value is not None]
    assert "Dojazd (ok. min)" in komorki and any(x.startswith("PRZYBLIŻENIE: ") for x in komorki)

    od_nowa()
    powod[0] = trasa.Odmowa()
    tekst, blad = narzedzie("trasa_uloz", **arg)
    assert not blad and "nie przyjmuje pytań; spróbuj za kilkanaście minut" in tekst and "https://www.google" in tekst


@pytest.mark.parametrize(
    ("powod", "zdanie"), [(OSError(), "sprawdź internet"), (trasa.Odmowa(), "nie przyjmuje pytań")]
)
def test_bez_spisu_adresow_nawigacja_w_podanej_kolejnosci(wejscie, siec, mcp, monkeypatch, powod, zdanie):  # noqa: F811
    ile = []

    def nic(url):
        ile.append(url)
        raise powod

    monkeypatch.setattr(trasa, "_pobierz", nic)
    narzedzie, _, _ = mcp()
    adresy = [{"adres": f"Prosta {i}, Wzorowo"} for i in range(1, 41)]
    tekst, blad = narzedzie("trasa_uloz", adresy=adresy, start="Rynek 1, Wzorowo")
    assert not blad and zdanie in tekst and "nie policzyłem" in tekst and "w podanej kolejności" in tekst
    assert "origin=Rynek%201%2C%20Wzorowo" in tekst and "destination=Prosta%2040" in tekst
    assert len(ile) <= 4  # nie sprawdza po kolei czterdziestu adresów, gdy serwis milczy


def test_zrodla_danych_z_linkami_w_rozmowie_i_w_pliku(wejscie, siec, mcp):  # noqa: F811
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("trasa_uloz", adresy=ADRESY, start="Prosta 1, Wzorowo", nazwa="Objazd")
    assert not blad and "PRZYBLIŻENIE" not in tekst
    assert "GUGiK" in tekst and trasa.MAPA_OSM in tekst and trasa.BLAD_NA_MAPIE in tekst
    ws = openpyxl.load_workbook(praca.katalog_wynikow() / "Objazd.xlsx").active
    cele = {c.hyperlink.target for r in ws.iter_rows() for c in r if c.hyperlink}
    assert {trasa.MAPA_OSM, trasa.BLAD_NA_MAPIE} <= cele


def _miejsca(*punkty):
    return [Miejsce(str(i), lat=a, lon=b, znaleziony=str(i)) for i, (a, b) in enumerate(punkty)]


def test_ta_sama_trasa_nie_pyta_drugi_raz_i_serwer_mozna_zmienic(siec, monkeypatch):
    m = _miejsca((52, 21), (52.1, 21.1), (52.2, 21))
    minuty, km, przyblizenie, _ = trasa.przejazdy(m, "samochodem")
    assert przyblizenie is None and km[0][1] == pytest.approx(trasa._km((52, 21), (52.1, 21.1)))
    # Inna kolejność i powrót na start to te same miejsca.
    minuty2, _, _, _ = trasa.przejazdy([m[2], m[0], m[1], m[2]], "samochodem")
    assert len(siec) == 1 and minuty2[1][2] == minuty[0][1] and minuty2[0][3] == 0
    trasa.przejazdy(m, "rowerem")
    assert len(siec) == 2 and "routed-bike/" in siec[1]

    u = trasa.ustawienia()
    monkeypatch.setattr(u, "trasa_serwer", "http://moj-serwer:5000/")
    trasa.przejazdy(m, "samochodem")
    assert siec[2].startswith("http://moj-serwer:5000/table/v1/driving/21.00000,52.00000;")
    monkeypatch.setattr(u, "trasa_serwer", "")
    assert trasa.przejazdy(m, "samochodem")[2] == "" and len(siec) == 3


def test_domyslnie_bez_serwera_drog_zwykly_wynik_a_nie_awaria(wejscie, siec, mcp, monkeypatch):  # noqa: F811
    assert config.Ustawienia.model_fields["trasa_serwer"].default == config.SERWER_DROG == ""  # do zgody FOSSGIS
    monkeypatch.setattr(trasa.ustawienia(), "trasa_serwer", config.SERWER_DROG)
    narzedzie, _, _ = mcp()
    tekst, blad = narzedzie("trasa_uloz", adresy=ADRESY, start="Prosta 1, Wzorowo")
    assert not blad and tekst.startswith("Start 08:00") and tekst.count("PRZYBLIŻENIE") == 1
    assert "dokładne pokaże nawigacja" in tekst and "https://www.google" in tekst and "Uwaga" not in tekst
    assert not re.search("nie odpowiada|nie działa|wyłączon|spróbuj|serwis", tekst, re.I)
    assert all(x.startswith(trasa.SPIS) for x in siec)


def test_przyblizone_czasy_sa_bliskie_prawdziwym(siec, monkeypatch):
    monkeypatch.setattr(trasa.ustawienia(), "trasa_serwer", "")
    # Warszawa (centrum, Saska Kępa), Radom, Kraków; minuty z mapy dróg bez korków
    m = _miejsca((52.2319, 21.0067), (52.2350, 21.0520), (51.4027, 21.1471), (50.0614, 19.9366))
    minuty = trasa.przejazdy(m, "samochodem")[0][0]
    for ile, prawda in zip(minuty[1:], (10, 82, 206), strict=True):
        assert 0.75 < ile / prawda < 1.3


def test_brak_drogi_miedzy_para_nie_psuje_reszty(siec, monkeypatch):
    m = _miejsca((52, 21), (52.1, 21.1), (52.2, 21))
    d = [[0, 60, None], [60, 0, 60], [None, 60, 0]]
    monkeypatch.setattr(trasa, "_pobierz", lambda url: {"durations": d, "distances": d})
    minuty, _, przyblizenie, uwaga = trasa.przejazdy(m, "samochodem")
    assert przyblizenie is None and "nie zna drogi" in uwaga and sorted([minuty[0][2], minuty[0][1]])[0] == 1
    assert all(x is not None for w in minuty for x in w)


@pytest.fixture
def zegarek(monkeypatch):
    """Czas, który płynie tylko wtedy, gdy ktoś czeka."""

    class Zegar:
        teraz = 1000.0

        def monotonic(self):
            return self.teraz

        def sleep(self, s):
            self.teraz += s

    z = Zegar()
    monkeypatch.setattr(trasa, "time", z)
    return z


def test_najwyzej_jedno_pytanie_na_sekunde_takze_przy_ponowieniu(monkeypatch, zegarek):
    kiedy, odpowiedzi = [], [OSError(), 1, trasa.Odmowa(3), 2, 3]

    def pobierz(url):
        kiedy.append(zegarek.teraz)
        o = odpowiedzi.pop(0)
        if isinstance(o, Exception):
            raise o
        return o

    monkeypatch.setattr(trasa, "_pobierz", pobierz)
    s = trasa.Serwis(polaczenia=1, odstep=trasa._DROGI.odstep)
    assert [s.pytaj("x") for _ in range(3)] == [1, 2, 3]
    przerwy = [b - a for a, b in itertools.pairwise(kiedy)]
    assert min(przerwy) >= 1 and przerwy[2] >= 3  # serwis prosił o trzy sekundy


def test_po_odmowie_serwis_ma_spokoj(monkeypatch, zegarek):
    ile = []

    def odmowa(url):
        ile.append(url)
        raise trasa.Odmowa

    monkeypatch.setattr(trasa, "_pobierz", odmowa)
    s = trasa.Serwis(polaczenia=1, odstep=1)
    for _ in range(5):
        with pytest.raises(trasa.Odmowa):
            s.pytaj("x")
    assert len(ile) == 1
    zegarek.sleep(s.po_odmowie + 1)
    with pytest.raises(trasa.Odmowa):
        s.pytaj("x")
    assert len(ile) == 2


def test_jedno_polaczenie_naraz_przy_wielu_zleceniach(monkeypatch):
    razem, najwiecej, zamek = [0], [0], threading.Lock()

    def pobierz(url):
        with zamek:
            razem[0] += 1
            najwiecej[0] = max(najwiecej[0], razem[0])
        time.sleep(0.01)
        with zamek:
            razem[0] -= 1

    monkeypatch.setattr(trasa, "_pobierz", pobierz)
    s = trasa.Serwis(polaczenia=1, odstep=0)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(s.pytaj, "abcdef"))
    assert najwiecej[0] == 1


def test_co_serwis_mowi_o_odmowie_i_jak_sie_przedstawiamy(monkeypatch):
    naglowki = []

    def otworz(kod, tresc=b"", za=None):
        def _otworz(r, timeout):
            naglowki.append(r.get_header("User-agent"))
            if kod == 200:
                return io.BytesIO(tresc)
            h = Message()
            if za:
                h["Retry-After"] = za
            raise HTTPError(r.full_url, kod, "x", h, None)

        monkeypatch.setattr(trasa.urllib.request, "urlopen", _otworz)

    for kod, tresc, za, czekaj in [
        (429, b"", "7", 7),
        (403, b"", None, None),
        (503, b"", "Wed, 21 Oct 2026 07:28:00 GMT", None),
        (200, b"\n<html>Adres zablokowany</html>", None, None),
    ]:
        otworz(kod, tresc, za)
        with pytest.raises(trasa.Odmowa) as e:
            trasa._pobierz("https://x")
        assert e.value.za == czekaj
    otworz(400)
    with pytest.raises(ValueError):
        trasa._pobierz("https://x")
    otworz(502)
    with pytest.raises(HTTPError):
        trasa._pobierz("https://x")
    otworz(200, b'{"a": 1}')
    assert trasa._pobierz("https://x") == {"a": 1}
    assert set(naglowki) == {trasa.PROGRAM} and re.fullmatch(r"OpenKamil/[\d.]+", trasa.PROGRAM)


def test_odpowiedz_ktora_nie_jest_json_to_brak_adresu(monkeypatch):
    class Odpowiedz:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return b"Blad zapytania."

    monkeypatch.setattr(trasa.urllib.request, "urlopen", lambda *a, **k: Odpowiedz())
    trasa._spis.cache_clear()
    with pytest.raises(json.JSONDecodeError):
        trasa._pobierz("https://x")
    assert trasa._spis("???") == []
