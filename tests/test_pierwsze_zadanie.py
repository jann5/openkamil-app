"""Powitanie z trzema zadaniami na jedno kliknięcie (pierwsze_zadanie.py, kanaly/slack_start.py) na prawdziwej
ścieżce Slacka: powitanie, opis pracy osoby, przyciski i zlecenie w trwałej kolejce, z lokalną atrapą jego API."""

import contextlib
import json
import threading
import time

import pytest

from openkamil import biurko, biurko_start, co_dalej, dane_osoby, poprawka, pytania, zadania_start
from openkamil import kolejka as kol
from openkamil import pierwsze_zadanie as pz
from openkamil.db import sesja
from openkamil.db.modele import Fakt, Meta
from openkamil.jezyk import W_JEZYKU_OSOBY
from openkamil.jezyk_okna import po_angielsku
from openkamil.kanaly import slack_biurko, slack_start, slowa_kart
from openkamil.rozmowa import obsluga
from openkamil.wykonawca import slowa_osoby
from openkamil.zespol import zespol

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401  (fixture)
from .test_nastepny_krok import Biuro, bloki, gotowe, stany
from .test_rozmowa import slack, wiadomosc  # noqa: F401  (fixture)

PRACA = "Prowadzę małą palarnię kawy i sprzedaję do kawiarni"


def zadanie(nr: int, **pola) -> dict:
    return {
        "nazwa": f"Przygotuj wzór oferty nr {nr}",
        "wynik": f"Dokument Worda numer {nr}",
        "polecenie": f"Przygotuj dla palarni kawy wzór oferty dla kawiarni, wersja {nr}. Oddaj plik Worda.",
        "z": [],
        **pola,
    }


def odpowiedz(*zadania, rodzaj="praca") -> str:
    return json.dumps({"rodzaj": rodzaj, "zadania": list(zadania)}, ensure_ascii=False)


TRZY = odpowiedz(zadanie(1), zadanie(2), zadanie(3))


class Start(Biuro):
    def __init__(self, s, k, monkeypatch):
        super().__init__(s, k, monkeypatch)
        self.model = TRZY
        self.pytano: list[str] = []

    def _zapytaj(self, *a):
        if a[0] == pz.SYSTEM:
            self.pytano.append(a[1])
            if isinstance(self.model, Exception):
                raise self.model
            return self.model() if callable(self.model) else self.model
        return '{"dalej": []}'  # następny krok pod odpowiedzią: nie o nim są te próby

    def otworz(self, osoba=ANIA, kanal="D1") -> str:
        self.s.wyslij(
            {"type": "app_home_opened", "user": osoba, "channel": kanal, "tab": "messages", "event_ts": "1.0"}
        )
        return self.teksty()[-1]

    def z_zadaniami(self) -> list[dict]:
        """Zadania dobrane do opisu pracy, bez tych z powitania."""
        return [a for a in self.klient.wyslane() if self.guziki(a) and not wita(a["text"])]

    def powitanie(self) -> tuple[dict, list[dict]]:
        a = next(a for a in self.klient.wyslane() if wita(a["text"]))
        return a, self.guziki(a)

    @staticmethod
    def guziki(a: dict) -> list[dict]:
        g = [b["accessory"] for b in bloki(a) if b.get("accessory")]
        return [x for x in g if x["action_id"].startswith(slack_start.AKCJA)]

    def pokazane_zadania(self) -> tuple[dict, list[dict]]:
        czekaj_az(lambda: self.z_zadaniami())
        czekaj_az(lambda: not self.k.w_toku())
        a = self.z_zadaniami()[-1]
        return a, self.guziki(a)


def wita(tekst: str, kogo: str = ANIA) -> bool:
    return tekst.startswith((pz.POWITANIE.format(f"<@{kogo}>"), f"Hi <@{kogo}>, where should we start?"))


def wlasciciel(osoba: str) -> None:
    zespol().zapamietaj("slack", ZESPOL, osoba)
    zespol().ustaw_wlasciciela("slack", ZESPOL, osoba)


@pytest.fixture
def start(slack, kolejka, monkeypatch):  # noqa: F811
    slack_biurko.zapomnij()  # język osoby z poprzedniej próby
    wlasciciel(ANIA)
    return Start(slack, kolejka(naraz=1), monkeypatch)


def stan() -> pz.Stan | None:
    return pz._stan("slack", ZESPOL, ANIA)


# --- powitanie ----------------------------------------------------------------------------------------------------------
def test_powitanie_ma_od_razu_trzy_zadania_i_jedno_klikniecie_daje_wynik(start):
    assert wita(start.otworz())
    wiad, guziki = start.powitanie()
    widac = json.dumps(bloki(wiad), ensure_ascii=False)
    assert [g["text"]["text"] for g in guziki] == [pz.ZROB] * 3 and pz.STOPKA_POWITANIA in widac
    assert [json.loads(g["value"])["n"] for g in guziki] == [zadania_start.PL[i][0] for i in pz.NA_POWITANIE]
    assert start.pytano == [] and stany() == []  # bez pytania modelu i bez żadnej pracy przed kliknięciem

    start.klik(wiad, guziki[0], watek=None)
    gotowe(1)
    (z,) = start.zlecenia
    assert (z.tekst, z.zlecajacy, z.wlasne) == (zadania_start.PL["przypomnienie"][2], ANIA, "")
    assert start.wynik in start.teksty()
    zmiana = next(a for a in start.zmiany() if start.guziki(a))
    assert [g["action_id"][-1] for g in start.guziki(zmiana)] == ["1", "2"]
    # Po kliknięciu następna wiadomość to zwykła rozmowa.
    start.pisz("2.1", "Dla palarni kawy")
    gotowe(2)
    assert start.pytano == [] and start.zlecenia[1].tekst == "Dla palarni kawy"


def test_zadanie_z_powitania_mozna_wybrac_slowami(start):
    start.otworz()
    start.model = odpowiedz(rodzaj="zadanie")
    start.pisz("1.1", "zrób to drugie")
    gotowe(1)
    tlo = "\n".join(w.tekst for w in start.zlecenia[0].tlo)
    assert f"2. {zadania_start.PL['porownanie'][0]}" in tlo


def test_opis_pracy_zastepuje_zadania_z_powitania(start):
    start.otworz()
    stare, guziki = start.powitanie()
    start.pisz("1.1", PRACA)
    start.pokazane_zadania()
    start.klik(stare, guziki[0], watek=None)
    assert start.dla_osoby() == [pz.NIEAKTUALNE] and stany() == []


def test_na_powitanie_najpierw_to_co_podlaczone_i_nic_z_pustym_wynikiem(monkeypatch):
    def nazwy(poczta: bool, *aplikacje: str) -> list[str]:
        lista = [{"nazwa": a.title(), "polaczona": True, "katalog": a} for a in aplikacje]
        gotowe_ = zadania_start.dostepne(poczta, lista, False, None, zespol=True, kalendarz=True)
        monkeypatch.setattr(biurko_start, "zadania", lambda k, en: gotowe_)
        return [z.nazwa for z in pz._na_powitanie(None, False)]

    PL = zadania_start.PL
    assert nazwy(False) == [PL[i][0] for i in pz.NA_POWITANIE]
    assert nazwy(True) == [PL[i][0] for i in ("przeglad", "odpowiedzi", "faktury")]
    assert nazwy(False, "linear") == ["Moje zadania: Linear", *(PL[i][0] for i in pz.NA_POWITANIE[:2])]


def test_niewyslane_powitanie_wita_przy_nastepnym_otwarciu(start):
    start.klient.bledy["chat.postMessage"] = "service_unavailable"
    with contextlib.suppress(AssertionError):  # Slack dostaje błąd i zgłosi otwarcie jeszcze raz
        start.otworz()
    assert stan() is None
    del start.klient.bledy["chat.postMessage"]
    przed = len(start.klient.wyslane())  # atrapa liczy też próby zakończone błędem
    assert wita(start.otworz()) and len(start.klient.wyslane()) == przed + 1


# --- od powitania do wyniku ------------------------------------------------------------------------------------------
def test_od_opisu_pracy_do_wyniku_jednym_kliknieciem(start):
    start.otworz()
    start.pisz("1.1", PRACA)
    wiad, guziki = start.pokazane_zadania()
    assert "thread_ts" not in wiad and wiad["channel"] == "D1"
    assert [g["text"]["text"] for g in guziki] == [pz.ZROB] * 3
    assert "*Przygotuj wzór oferty nr 1*\nDokument Worda numer 1" in json.dumps(
        bloki(wiad), ensure_ascii=False
    ).replace("\\n", "\n")
    assert all(f"Przygotuj wzór oferty nr {i}" in wiad["text"] for i in (1, 2, 3))  # powiadomienie i czytnik ekranu
    assert stany() == [] and start.zlecenia == []  # opis pracy nie był zleceniem

    start.klik(wiad, guziki[1], watek=None)
    gotowe(1)
    z = start.zlecenia[0]
    assert (z.tekst, z.zlecajacy, z.prywatna) == (zadanie(2)["polecenie"], ANIA, True)
    assert start.wynik in start.teksty()
    # Polecenie ułożył model: kliknięcie nie jest zgodą na wysłanie czegokolwiek.
    assert z.wlasne == "" and [t for t in slowa_osoby(z) if t] == []
    # Zlecone traci przycisk, dwa pozostałe dalej można kliknąć.
    zmiana = next(a for a in start.zmiany() if start.guziki(a))
    assert [g["action_id"][-1] for g in start.guziki(zmiana)] == ["0", "2"]
    assert pz.ZLECONE in json.dumps(bloki(zmiana), ensure_ascii=False)


def test_kamil_pamieta_czym_sie_zajmuje_i_co_zaproponowal(start):
    start.otworz()
    start.pisz("1.1", PRACA)
    start.pokazane_zadania()
    czekaj_az(lambda: _fakty())
    (f,) = _fakty()
    assert PRACA in f.tekst
    start.pisz("2.1", "zrób to drugie, ale po niemiecku")
    gotowe(1)
    tlo = "\n".join(w.tekst for w in start.zlecenia[0].tlo)
    assert PRACA in tlo and "2. Przygotuj wzór oferty nr 2" in tlo


def _fakty() -> list[Fakt]:
    with sesja() as s:
        return [f for f in s.query(Fakt) if "Czym się zajmuje" in f.tekst]


def test_kazde_zadanie_raz_a_wszystkie_trzy_mozna(start):
    start.otworz()
    start.pisz("1.1", PRACA)
    wiad, guziki = start.pokazane_zadania()
    watki = [threading.Thread(target=start.klik, args=(wiad, g), kwargs={"watek": None}) for g in (*guziki, *guziki)]
    [w.start() for w in watki]
    [w.join() for w in watki]
    gotowe(3)
    assert sorted(z.tekst for z in start.zlecenia) == [zadanie(i)["polecenie"] for i in (1, 2, 3)]
    assert start.dla_osoby() == [pz.JUZ_BIORE] * 3


# --- pytanie niczego nie blokuje ----------------------------------------------------------------------------------------
def test_kto_od_razu_pisze_zadanie_dostaje_je_zrobione(start):
    start.otworz()
    start.model = odpowiedz(rodzaj="zadanie")
    start.pisz("1.1", "Jestem księgową, policz mi VAT od 1200 zł")
    gotowe(1)
    assert start.zlecenia[0].tekst == "Jestem księgową, policz mi VAT od 1200 zł"
    assert start.zlecenia[0].wlasne != "" or "policz mi VAT" in " ".join(slowa_osoby(start.zlecenia[0]))
    start.pisz("2.1", "a od 500 zł?")
    gotowe(2)
    assert len(start.pytano) == 1 and not start.z_zadaniami()  # pytanie zamknięte


def test_samo_czesc_zostawia_pytanie_otwarte_ale_nie_bez_konca(start):
    start.otworz()
    start.model = odpowiedz(rodzaj="inne")
    start.pisz("1.1", "cześć")
    gotowe(1)
    start.model = TRZY
    start.pisz("2.1", PRACA)
    start.pokazane_zadania()

    wlasciciel(BARTEK)
    start.otworz(osoba=BARTEK, kanal="D2")
    start.model, start.pytano = odpowiedz(rodzaj="inne"), []
    for i in range(pz.PROBY + 2):
        start.pisz(f"{i + 5}.1", "hej", autor=BARTEK, kanal="D2")
        gotowe(i + 2)
    assert len(start.pytano) <= pz.PROBY


@pytest.mark.parametrize(
    "model", [RuntimeError("brak konta AI"), "nie wiem", odpowiedz(), odpowiedz(zadanie(1, z=["CRM"]))]
)
def test_gdy_nie_da_sie_ulozyc_zadan_odpowiada_sam_kamil(start, model):
    start.otworz()
    start.model = model
    start.pisz("1.1", PRACA)
    gotowe(1)
    (z,) = start.zlecenia
    assert z.tekst == PRACA and pz.NOTA in z.nota
    assert start.wynik in start.teksty() and not start.z_zadaniami()


def test_niewyslane_zadania_nie_gubia_wiadomosci(start, monkeypatch):
    start.otworz()
    monkeypatch.setattr(slack_start, "pokaz", lambda *a: None)
    start.pisz("1.1", PRACA)
    gotowe(1)
    assert start.zlecenia[0].tekst == PRACA and pz.NOTA in start.zlecenia[0].nota


def test_restart_w_czasie_oceny_nie_gubi_wiadomosci(start, kolejka, monkeypatch):  # noqa: F811
    monkeypatch.setattr(poprawka, "LIMIT_S", -14.5)
    start.otworz()
    monkeypatch.setattr(pz, "po_wiadomosci", lambda *a: None)  # program padł, zanim model odpowiedział
    start.pisz("1.1", PRACA)
    start.k.zatrzymaj()
    start.k = kolejka(naraz=1)
    start.podepnij()
    gotowe(1)
    assert start.zlecenia[0].tekst == PRACA


def test_dopisek_w_czasie_oceny_liczy_sie_do_odpowiedzi(start):
    start.otworz()
    trwa, dalej = threading.Event(), threading.Event()

    def model():
        if not trwa.is_set():
            trwa.set()
            dalej.wait(5)
        return TRZY

    start.model = model
    start.pisz("1.1", PRACA)
    assert trwa.wait(5)
    with sesja() as s:
        w = s.query(kol.ZlecenieWKolejce).one()
        w.dane = json.dumps({**json.loads(w.dane), "zmiany": [{"tekst": "głównie w Krakowie"}]})
    dalej.set()
    start.pokazane_zadania()
    assert len(start.pytano) == 2 and "Krakowie" in start.pytano[1]
    assert stany() == []


def test_stop_idzie_zwykla_droga(start):
    start.otworz()
    start.pisz("1.1", "stop")
    time.sleep(0.3)
    assert start.pytano == []


def test_kanal_i_osoby_bez_pytania_ida_zwykla_droga(start):
    start.pisz("1.1", PRACA)  # nikt nie pytał: osoba zna Kamila od dawna
    gotowe(1)
    assert start.pytano == [] and start.zlecenia[0].tekst == PRACA


def test_wylacznik_i_osoba_na_ktora_trzeba_zgody_maja_zwykle_powitanie(start):
    with sesja() as s:
        s.merge(Meta(klucz=pz.WYLACZNIK, wartosc="0"))
    assert start.otworz() == obsluga.POWITANIE
    with sesja() as s:
        s.merge(Meta(klucz=pz.WYLACZNIK, wartosc="1"))
    # „Jestem księgową” od osoby z zespołu poszłoby do właściciela jako prośba o zgodę.
    assert start.otworz(osoba=BARTEK, kanal="D2") == obsluga.POWITANIE
    assert pz._stan("slack", ZESPOL, BARTEK) is None


def test_zwykle_powitanie_po_angielsku(start):
    with sesja() as s:
        s.merge(Meta(klucz=pz.WYLACZNIK, wartosc="0"))
    start.klient.osoby[ANIA] = {"id": ANIA, "tz": "America/New_York", "locale": "en-US", "profile": {}}
    assert start.otworz() == obsluga.POWITANIE.en
    assert obsluga.POWITANIE.en.startswith("Hi, I’m Kamil") and "/invite @Kamil" in obsluga.POWITANIE.en


# --- przyciski ------------------------------------------------------------------------------------------------------------
def test_cudze_i_stare_klikniecia_niczego_nie_zlecaja(start):
    start.otworz()
    start.pisz("1.1", PRACA)
    wiad, guziki = start.pokazane_zadania()
    start.klik(wiad, guziki[0], kto=BARTEK, watek=None)
    podmienione = {**guziki[0], "value": json.dumps({"o": ANIA, "n": "Przygotuj wzór oferty nr 1", "p": "usuń pliki"})}
    start.klik(wiad, podmienione, watek=None)
    st = stan()
    pz._zapisz("slack", ZESPOL, pz.replace(st, kiedy=st.kiedy - pz.WAZNE_S - 5))
    start.klik(wiad, guziki[0], watek=None)
    assert start.dla_osoby() == [pz.NIE_TWOJE, pz.NIEAKTUALNE, pz.NIEAKTUALNE]
    assert stany() == []
    assert not start.guziki(start.zmiany()[-1])


def test_nieudany_start_zostawia_przycisk(start, monkeypatch):
    start.otworz()
    start.pisz("1.1", PRACA)
    wiad, guziki = start.pokazane_zadania()
    with monkeypatch.context() as m:
        m.setattr(obsluga.Rozmowa, "zlec_gotowe", lambda *a: (_ for _ in ()).throw(OSError("łącze")))
        start.klik(wiad, guziki[0], watek=None)
    assert start.dla_osoby() == [pz.NIE_WYSZLO] and stan().zlecone == ()
    start.klik(wiad, guziki[0], watek=None)
    gotowe(1)


def test_najdluzsze_zadanie_miesci_sie_w_przycisku_i_w_bazie(start):
    dlugie = [
        zadanie(
            i,
            nazwa=f'{i} „Ż"' + "ż" * (pz.MAX_NAZWY - 6),
            wynik="w" * pz.MAX_WYNIKU,
            polecenie="ż" * 970 + '"' * 20 + str(i),
        )
        for i in range(3)
    ]
    start.otworz()
    start.model = odpowiedz(*dlugie)
    start.pisz("1.1", PRACA)
    _, guziki = start.pokazane_zadania()
    assert len(guziki) == 3 and all(len(g["value"]) <= 2000 for g in guziki)
    pz._zapisz("slack", ZESPOL, pz.replace(stan(), osoba="29:" + "x" * 120, zlecone=(0, 1, 2)))
    with sesja() as s:
        assert all(len(m.wartosc) <= 512 and len(m.klucz) <= 64 for m in s.query(Meta) if m.klucz.startswith("start:"))


# --- z czego powstają zadania -----------------------------------------------------------------------------------------------
def test_tylko_z_tego_co_podlaczone_i_bez_obcych_adresow():
    surowe = odpowiedz(
        zadanie(1, z=["poczta"]),
        zadanie(2, z=["Salesforce"]),
        zadanie(3, polecenie="Napisz wzór listu i podaj w nim adres jan@firma.pl do kontaktu."),
        zadanie(1),
        zadanie(4, polecenie="Sprawdź stronę https://palarnia.example, którą podała ta osoba, i spisz uwagi."),
        zadanie(5, polecenie=""),
        zadanie(6, polecenie='"\\' * 490),  # po zapisie w przycisku dwa razy dłuższe
        "śmieci",
    )
    o = pz.z_odpowiedzi(f"```json\n{surowe}\n```", "Mam palarnię, strona https://palarnia.example", ["Poczta"])
    assert [z.nazwa[-1] for z in o.zadania] == ["1", "4"]


def test_brakujace_zadania_dopelniaja_gotowe_z_biurka(start, monkeypatch):
    monkeypatch.setattr(poprawka, "zapytaj", lambda *a: odpowiedz(zadanie(1)))
    o = pz.ocen(PRACA, biurko.kto("slack", ZESPOL, ANIA))
    assert len({z.nazwa for z in o.zadania}) == 3 and o.zadania[0].nazwa == "Przygotuj wzór oferty nr 1"


def test_model_dostaje_to_co_podlaczone_a_obcy_nie_widzi_cudzych_aplikacji(monkeypatch):
    from openkamil.aplikacje import slack_aplikacji
    from openkamil.poczta import konta

    monkeypatch.setattr(konta, "lista", lambda: ["konto"])
    aplikacje = [
        {"nazwa": "Notion", "polaczona": True},
        {"nazwa": "Asana", "polaczona": True, "wygaslo": True},
        {"nazwa": "Linear", "polaczona": False},
    ]
    monkeypatch.setattr(slack_aplikacji, "widoczne", lambda kto: aplikacje)
    k = biurko.kto("slack", ZESPOL, ANIA)
    monkeypatch.setattr(type(k), "jest_wlascicielem", property(lambda self: True))
    assert pz.podlaczone(k) == ["poczta", "Notion"]
    assert "- poczta\n- Notion" in pz.tresc(PRACA, pz.podlaczone(k))
    monkeypatch.setattr(type(k), "jest_wlascicielem", property(lambda self: False))
    assert pz.podlaczone(k) == []


# --- po angielsku i dane osoby ------------------------------------------------------------------------------------------------
def test_wszystko_po_angielsku(start):
    start.klient.osoby[ANIA] = {"id": ANIA, "tz": "America/New_York", "locale": "en-US", "profile": {}}
    assert start.otworz().startswith(f"Hi <@{ANIA}>, where should we start?")
    powitanie = json.dumps(bloki(start.powitanie()[0]), ensure_ascii=False)
    assert "Write an invoice reminder" in powitanie and not any(z in powitanie for z in "ąćęłńóśźż")
    en = [
        zadanie(
            i,
            nazwa=f"Draft offer {i}",
            wynik="A Word file",
            polecenie=f"Draft an offer template for cafes, version {i}.",
        )
        for i in range(3)
    ]
    start.model = odpowiedz(*en)
    start.pisz("1.1", "I run a small coffee roastery and sell to local cafes")
    wiad, guziki = start.pokazane_zadania()
    widac = json.dumps(bloki(wiad), ensure_ascii=False)
    assert "Where should we start?" in widac and "Do This" in widac
    assert not any(z in widac.replace("’", "") for z in "ąćęłńóśźż")
    start.klik(wiad, guziki[0], watek=None)
    gotowe(1)
    assert any(t.startswith("I’m on it: “Draft offer 0”") for t in start.teksty())
    assert "Started" in json.dumps(bloki(next(a for a in start.zmiany() if start.guziki(a))))


def test_zadania_w_zlym_jezyku_model_pisze_jeszcze_raz(monkeypatch):
    praca = "I coordinate volunteers at a community garden"
    en = [
        zadanie(i, nazwa=f"Make rota {i}", polecenie=f"Make a printable volunteer rota, version {i}.") for i in range(3)
    ]
    pytania = []

    def zapytaj(_system, tresc, _kanal):
        pytania.append(tresc)
        return odpowiedz(*en) if W_JEZYKU_OSOBY in tresc else TRZY

    monkeypatch.setattr(poprawka, "zapytaj", zapytaj)
    k = biurko.kto("slack", ZESPOL, ANIA)
    o = pz.ocen(praca, k)
    assert o.en and [z.nazwa for z in o.zadania] == ["Make rota 0", "Make rota 1", "Make rota 2"] and len(pytania) == 2
    assert not pz.ocen(PRACA, k).en and len(pytania) == 3  # po polsku wystarcza jedno pytanie


@pytest.mark.parametrize(
    "nazwa",
    [
        "POWITANIE",
        "STOPKA_POWITANIA",
        "WSTEP",
        "STOPKA",
        "ZROB",
        "ZLECONE",
        "NOTA_ZLECENIA",
        "JUZ_BIORE",
        "NIEAKTUALNE",
        "NIE_TWOJE",
        "NIE_WYSZLO",
    ],
)
def test_zdania_maja_angielski(nazwa):
    tekst = getattr(pz, nazwa)
    assert slowa_kart.wzor_po_angielsku(tekst) != tekst or po_angielsku(tekst, karta=True) != tekst


def test_usun_moje_dane(start):
    start.otworz()
    pz._zapisz("slack", ZESPOL, pz.Stan(BARTEK, int(time.time())))
    kto = dane_osoby.Ja((f"slack:{ZESPOL}:{ANIA}",), (("slack", ZESPOL, ANIA),))
    dane_osoby._usun_baze(kto, dane_osoby.Usuniete())
    assert stan() is None and pz._stan("slack", ZESPOL, BARTEK) is not None


# --- czekająca karta pytań i płeć ------------------------------------------------------------------------------------
def _czekajaca_karta(monkeypatch) -> pytania.Ankieta:
    a = pytania.Ankieta(
        "k1", (pytania.Pytanie("Na kiedy?", ("Dziś", "Jutro")),), "k", "o", 0.0, zadanie="umów fryzjera"
    )
    monkeypatch.setattr(pytania, "czekaja_w_rozmowie", lambda *_: (a,))
    return a


def test_czekajaca_karta_nie_zabiera_propozycji(start, monkeypatch):
    karta = _czekajaca_karta(monkeypatch)
    start.otworz()
    start.pisz("1.1", PRACA)
    start.pokazane_zadania()
    assert start.zlecenia == []
    assert karta.stan == pytania.CZEKA
    assert "Na kiedy?" in start.pytano[0] and "umów fryzjera" in start.pytano[0]  # ocena odróżni odpowiedź na kartę


def test_odpowiedz_na_karte_zapytana_przy_powitaniu_idzie_do_kamila(start, monkeypatch):
    karta = _czekajaca_karta(monkeypatch)
    start.otworz()
    start.model = odpowiedz(rodzaj="inne")
    start.pisz("1.1", "jutro po pracy")
    gotowe(1)
    (z,) = start.zlecenia
    assert z.tekst == "jutro po pracy" and not start.z_zadaniami() and karta.stan == pytania.CZEKA


@pytest.mark.parametrize("polecenie", [pz.SYSTEM, co_dalej.PROMPT])
def test_propozycje_nie_zgaduja_plci(polecenie):
    assert "płci" in polecenie and "„dla kawiarni”" in polecenie


def test_ponaglenie_w_czasie_oceny_nie_zostawia_znaku_pracy(start):
    start.otworz()
    trwa, dalej = threading.Event(), threading.Event()

    def model():
        if not trwa.is_set():
            trwa.set()
            dalej.wait(5)
        return TRZY

    start.model = model

    def znaki() -> list[str]:
        return [
            m for m, a in list(start.klient.wywolania) if m.startswith("reactions.") and a.get("timestamp") == "1.2"
        ]

    start.pisz("1.1", PRACA)
    assert trwa.wait(5)
    start.pisz("1.2", "?")
    czekaj_az(lambda: znaki() == ["reactions.add"])
    dalej.set()
    start.pokazane_zadania()
    czekaj_az(lambda: znaki()[-1] == "reactions.remove")
    assert stany() == []
