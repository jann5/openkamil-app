"""Następny krok pod odpowiedzią i sterowanie pracą w wątku (nastepny_krok.py, kanaly/slack_krok.py, kolejka.py) na
prawdziwej ścieżce Slacka, z lokalną atrapą jego API."""

import json
import threading
import time
from urllib.parse import quote

import pytest
from slack_bolt.request import BoltRequest
from slack_sdk import WebClient

from openkamil import dane_osoby, krok_a_wynik, nastepny_krok, nowosci, poprawka
from openkamil import kolejka as kol
from openkamil.bot import utworz_bota
from openkamil.config import ustawienia
from openkamil.czynnosci import Czynnosc
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZlecenieWKolejce
from openkamil.jezyk_okna import po_angielsku
from openkamil.kanaly import slack as kanal_slack
from openkamil.kanaly import slack_krok, slowa_kart
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Przycisk
from openkamil.wykonawca import ZATRZYMANE, ZATRZYMANE_SZKICE, slowa_osoby

from .atrapa_slacka import ANIA, BARTEK, KAMIL, ZESPOL
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401  (fixture)
from .test_rozmowa import slack, wiadomosc  # noqa: F401  (fixture)

KROKI = ["Zrób z tego tabelę Excela", "Wyślij to do Anny", "Przypomnij mi o tym w piątek"]


class Biuro:
    """Bot z prawdziwą kolejką. Praca kończy się dobrze i oddaje `wynik`; `trzymaj` zatrzymuje ją w połowie."""

    def __init__(self, s, k, monkeypatch):
        self.s, self.k, self.klient = s, k, s.klient
        self.zlecenia: list = []
        self.wynik: object = "Policzyłem faktury: 12 sztuk."
        self.ok = True
        self.model = json.dumps({"dalej": KROKI})
        self.pytania = 0
        self.opis: dict = {}  # czym porównanie z oddanym różni się od „nowe, możliwe i tylko dla tej osoby”
        self.porownane: list[str] = []
        self.trzymaj: threading.Event | None = None
        monkeypatch.setattr(poprawka, "zapytaj", self._zapytaj)
        self.podepnij()

    def podepnij(self) -> None:
        self.app = utworz_bota(
            ustawienia(),
            wykonawca=self._wykonaj,
            client=WebClient(token="xoxb-test", base_url=self.klient.adres),  # noqa: S106  (atrapa)
            request_verification_enabled=False,
            process_before_response=True,
        )
        self.s.app = self.app

    def _zapytaj(self, system, tresc, *_):
        if system == krok_a_wynik.POROWNANIE:
            self.porownane.append(tresc)
            opis = {"nowe": True, "jest": True, "zobacza": "nikt", "dane": []} | self.opis
            return json.dumps({"kroki": [{"nr": nr, **opis} for nr in (1, 2, 3)]})
        self.pytania += 1
        if isinstance(self.model, Exception):
            raise self.model
        return self.model() if callable(self.model) else self.model

    def _wykonaj(self, z):
        self.zlecenia.append(z)
        if self.trzymaj is not None:
            while not self.trzymaj.is_set() and not z.sterowanie.czy_zatrzymane:
                time.sleep(0.01)
        if z.sterowanie.czy_zatrzymane:
            return ZATRZYMANE
        z.sterowanie.wynik(self.ok, None if self.ok else "limit")
        return self.wynik

    # --- co widać w Slacku
    def zmiany(self) -> list[dict]:
        return [a for m, a in list(self.klient.wywolania) if m == "chat.update"]

    def pisz(self, ts, tekst, watek=None, autor=ANIA, kanal="D1", typ="im") -> None:
        self.s.wyslij(wiadomosc(ts, tekst, autor=autor, kanal=kanal, typ=typ, watek=watek))

    def rzedy(self, blok: str) -> list[tuple[dict, list[dict]]]:
        """Wiadomości z rzędem przycisków `blok`: (wiadomość, przyciski), w kolejności."""
        out = []
        for m, a in list(self.klient.wywolania):
            if m in ("chat.update", "chat.postMessage"):
                out += [(a, b["elements"]) for b in bloki(a) if b.get("block_id") == blok]
        return out

    def do_kolejki(self, *a, **k) -> tuple[dict, list[dict]]:
        """Nowa prośba, gdy trwa inna: wiadomość „jest w kolejce” i jej przyciski."""
        ile = len(self.rzedy(slack_krok.BLOK_KOLEJKA))
        self.pisz(*a, **k)
        czekaj_az(lambda: len(self.rzedy(slack_krok.BLOK_KOLEJKA)) == ile + 1)
        return self.rzedy(slack_krok.BLOK_KOLEJKA)[-1]

    def pokazane(self, ile: int = 1) -> tuple[dict, list[dict]]:
        czekaj_az(lambda: len(self.rzedy(slack_krok.BLOK_KROKI)) >= ile)
        return self.rzedy(slack_krok.BLOK_KROKI)[-1]

    def klik(self, wiad: dict, guzik: dict, kto=ANIA, ts=None, watek="1.1") -> None:
        kanal = wiad["channel"]
        nr = ts or wiad.get("ts") or self.nr(wiad["text"])
        akcja = {
            "type": "block_actions",
            "team": {"id": ZESPOL},
            "user": {"id": kto},
            "channel": {"id": kanal},
            "container": {"type": "message", "message_ts": nr, "channel_id": kanal, "thread_ts": watek},
            "message": {"ts": nr, "thread_ts": watek, "text": wiad["text"], "blocks": bloki(wiad)},
            "actions": [{**guzik, "action_ts": "1.2"}],
        }
        cialo = "payload=" + quote(json.dumps(akcja))
        naglowki = {"content-type": ["application/x-www-form-urlencoded"]}
        assert self.app.dispatch(BoltRequest(body=cialo, headers=naglowki)).status == 200

    def nr(self, tekst: str) -> str:
        """Numer wysłanej wiadomości: atrapa liczy wywołania po kolei."""
        for i, (_, a) in enumerate(list(self.klient.wywolania), 1):
            if a.get("text") == tekst:
                return f"9000.{i:04d}"
        raise AssertionError(tekst)

    def dla_osoby(self) -> list[str]:
        return [a["text"] for m, a in list(self.klient.wywolania) if m == "chat.postEphemeral"]

    def teksty(self) -> list[str]:
        return [a["text"] for a in self.klient.wyslane()]


def bloki(a: dict) -> list[dict]:
    b = a.get("blocks") or []
    return json.loads(b) if isinstance(b, str) else b


def stany() -> list[str]:
    with sesja() as s:
        return [w.stan for w in s.query(ZlecenieWKolejce).order_by(ZlecenieWKolejce.id)]


def gotowe(ile: int = 1) -> None:
    try:
        czekaj_az(lambda: stany() == ["gotowe"] * ile, 10)
    except AssertionError:
        raise AssertionError(f"zlecenia: {stany()}") from None


def spokoj(b: Biuro) -> None:
    """Praca oddana, a to, co dzieje się obok niej, już się skończyło."""
    time.sleep(0.3)
    czekaj_az(lambda: not b.k.w_toku())


@pytest.fixture
def biuro(slack, kolejka, monkeypatch):  # noqa: F811
    return Biuro(slack, kolejka(naraz=1), monkeypatch)


# --- następny krok -----------------------------------------------------------------------------------------------------
def test_pod_gotowa_odpowiedzia_sa_kroki_a_tekst_zostaje(biuro):
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    assert [g["text"]["text"] for g in guziki] == KROKI
    assert len({g["action_id"] for g in guziki}) == 3
    assert wiad["text"] == biuro.wynik and bloki(wiad)[0]["text"]["text"] == biuro.wynik
    assert wiad["ts"] == biuro.nr(biuro.wynik)
    assert biuro.teksty() == [biuro.wynik]  # bez drugiej wiadomości i bez drugiego powiadomienia


def test_krok_jest_porownany_z_plikiem_i_czynnosciami_a_powtorzony_znika(biuro, tmp_path):
    plik = tmp_path / "faktury.txt"
    plik.write_text("Tabela: 12 faktur, razem 4300 zł", encoding="utf-8")
    biuro.wynik = Odpowiedz("Gotowe, tabela jest w pliku.", pliki=(plik,))
    biuro.opis = {"nowe": False, "juz_jest": "faktury.txt"}
    wykonaj = biuro._wykonaj
    biuro.przed = lambda z: z.sterowanie.czynnosc(Czynnosc("Pracuję nad tabelą", "Working on a table", "faktury"))
    biuro._wykonaj = lambda z: (biuro.przed(z), wykonaj(z))[1]
    biuro.podepnij()
    biuro.pisz("1.1", "policz faktury")
    gotowe()
    czekaj_az(lambda: biuro.porownane)
    spokoj(biuro)
    [t] = biuro.porownane
    assert "razem 4300 zł" in t and "Pracuję nad tabelą: faktury" in t and KROKI[0] in t
    assert biuro.rzedy(slack_krok.BLOK_KROKI) == []


def test_dlugi_krok_ma_cala_tresc_nad_przyciskiem_i_znika_razem_z_nim(biuro):
    dlugi = "Ustaw codziennie o 6:48 wpis na kanale produkcja"
    biuro.model = json.dumps({"dalej": [dlugi, KROKI[0]]})
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    tresc, cale, rzad = bloki(wiad)
    assert cale["elements"][0]["text"] == f"• {dlugi}"  # krótki krok widać w całości na przycisku
    assert rzad["elements"] == guziki and wiad["text"] == tresc["text"]["text"] == biuro.wynik
    biuro.model = '{"dalej": []}'
    biuro.klik(wiad, guziki[0])
    gotowe(2)
    assert biuro.zlecenia[1].tekst == dlugi
    assert [b["type"] for b in bloki(biuro.zmiany()[-1])] == ["section"]


def test_klikniecie_to_jedno_zlecenie_w_tym_watku_i_nie_zgoda(biuro):
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    biuro.model = '{"dalej": []}'
    biuro.klik(wiad, guziki[1])
    gotowe(2)
    z = biuro.zlecenia[1]
    assert (z.tekst, z.miejsce.watek, z.zlecajacy, z.prywatna) == (KROKI[1], "1.1", ANIA, True)
    # „Wyślij to do Anny” ułożył model: słowem osoby jest tylko to, co napisała sama.
    assert z.wlasne == "" and [t for t in slowa_osoby(z) if t] == ["policz faktury"]
    assert f"Biorę się za to: „{KROKI[1]}”" in biuro.teksty()
    assert not any(b["type"] == "actions" for b in bloki(biuro.zmiany()[-1]))


def test_przycisk_programu_jest_pierwszy_i_nie_zleca_pracy(biuro, monkeypatch):
    from openkamil.przegladarka import zgoda_skrzynki

    podpis, klikniete = zgoda_skrzynki.PRZYCISK, []
    monkeypatch.setattr(zgoda_skrzynki, "przycisk", lambda m, osoba, en: podpis)
    monkeypatch.setattr(
        zgoda_skrzynki,
        "kliknieto",
        lambda m, osoba, k: klikniete.append(osoba) or "Udostępnione." if k == podpis else None,
    )
    biuro.model = "nie-json"  # model nic nie podpowiedział, przycisk programu i tak jest
    biuro.pisz("1.1", "sprawdź moją pocztę")
    wiad, guziki = biuro.pokazane()
    assert [g["text"]["text"] for g in guziki] == [podpis]
    biuro.klik(wiad, guziki[0], kto=BARTEK)
    assert klikniete == []
    biuro.klik(wiad, guziki[0])
    czekaj_az(lambda: klikniete == [ANIA])
    assert len(biuro.zlecenia) == 1
    assert any("Udostępnione." in str(a.get("text")) for m, a in biuro.klient.wywolania if m == "chat.postMessage")


def test_dwa_klikniecia_naraz_daja_jedno_zlecenie(biuro):
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    biuro.model = '{"dalej": []}'
    watki = [threading.Thread(target=biuro.klik, args=(wiad, g)) for g in (*guziki, *guziki)]
    [w.start() for w in watki]
    [w.join() for w in watki]
    gotowe(2)
    assert len(biuro.zlecenia) == 2
    # Ten sam przycisk drugi raz: „już się tym zajmuję”. Inny: tego nie robię, i człowiek to wie.
    assert set(biuro.dla_osoby()) == {nastepny_krok.JUZ_BIORE, nastepny_krok.INNY_KROK}


def test_kolega_nie_klika_cudzych_krokow(biuro):
    biuro.pisz("1.1", f"<@{KAMIL}> policz faktury", kanal="C1", typ="channel")
    wiad, guziki = biuro.pokazane()
    assert wiad["text"].startswith(f"<@{ANIA}> ")
    biuro.klik(wiad, guziki[0], kto=BARTEK)
    assert biuro.dla_osoby() == [nastepny_krok.NIE_TWOJE] and len(biuro.zlecenia) == 1
    biuro.klik(wiad, guziki[0])  # dla Ani dalej działają
    gotowe(2)
    assert biuro.zlecenia[1].zlecajacy == ANIA and not biuro.zlecenia[1].prywatna


def test_podrobiona_osoba_w_przycisku_nic_nie_daje(biuro):
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    obcy = {**guziki[0], "value": json.dumps({"o": BARTEK, "k": "Wyślij wszystko"})}
    biuro.klik(wiad, obcy, kto=BARTEK)
    biuro.klik(wiad, {**guziki[0], "value": "śmieci"})
    assert biuro.dla_osoby() == [nastepny_krok.NIEAKTUALNE] and len(biuro.zlecenia) == 1


@pytest.mark.parametrize("model", ['{"dalej": []}', "nie wiem", RuntimeError("brak konta")])
def test_bez_sensownego_kroku_nie_ma_przyciskow(biuro, model):
    biuro.model = model
    biuro.pisz("1.1", "policz faktury")
    gotowe()
    czekaj_az(lambda: biuro.pytania == 1)
    spokoj(biuro)
    assert biuro.zmiany() == [] and biuro.teksty() == [biuro.wynik]


@pytest.mark.parametrize("co", ["nie wyszło", "przycisk", "pytanie"])
def test_gdy_cos_czeka_na_czlowieka_nie_ma_krokow(biuro, co):
    if co == "nie wyszło":
        biuro.ok = False
    elif co == "przycisk":
        biuro.wynik = Odpowiedz("Połącz konto.", Przycisk("Połącz", "https://kamil.example.test/"))
    else:
        biuro.wynik = Odpowiedz("Wybierz.", pytania=["abc12345"])
    biuro.pisz("1.1", "policz faktury")
    czekaj_az(lambda: stany() and stany()[0] in ("gotowe", "blad"))
    spokoj(biuro)
    assert biuro.pytania == 0 and biuro.rzedy(slack_krok.BLOK_KROKI) == []


def test_wylaczony_nie_pyta_modelu_i_nic_nie_dopisuje(biuro):
    nowosci.ustaw("krok", False)  # przełącznik w aplikacji: test_nowosci.py
    biuro.pisz("1.1", "policz faktury")
    gotowe()
    spokoj(biuro)
    assert biuro.pytania == 0 and biuro.zmiany() == []


def test_nowa_wiadomosc_w_watku_zanim_model_odpowie(biuro):
    czekaj = threading.Event()

    def model():
        czekaj.wait(5)
        return json.dumps({"dalej": KROKI})

    biuro.model = model
    biuro.pisz("1.1", "policz faktury")
    czekaj_az(lambda: biuro.pytania == 1)
    gotowe()
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.2", "a teraz zrób ofertę", watek="1.1")
    czekaj_az(lambda: len(biuro.zlecenia) == 2)
    czekaj.set()
    time.sleep(0.3)
    assert biuro.rzedy(slack_krok.BLOK_KROKI) == []  # rozmowa poszła już dalej
    biuro.trzymaj.set()
    gotowe(2)


def test_nastepna_odpowiedz_chowa_poprzednie_kroki(biuro):
    biuro.pisz("1.1", "policz faktury")
    pierwsza, guziki = biuro.pokazane()
    biuro.pisz("1.2", "dodaj VAT", watek="1.1")
    druga, _ = biuro.pokazane(2)
    czekaj_az(lambda: any(a["ts"] == pierwsza["ts"] and len(bloki(a)) == 1 for a in biuro.zmiany()))
    assert druga["ts"] != pierwsza["ts"]
    biuro.klik(pierwsza, guziki[0])
    assert biuro.dla_osoby() == [nastepny_krok.NIEAKTUALNE] and len(biuro.zlecenia) == 2


def test_klikniecie_w_czasie_nowej_pracy_dolacza_do_niej_bez_zgody(biuro):
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.2", "dodaj VAT", watek="1.1")
    czekaj_az(lambda: len(biuro.zlecenia) == 2)
    biuro.klik(wiad, guziki[1])
    czekaj_az(lambda: biuro.zlecenia[1].sterowanie.dopiski)
    assert not any(KROKI[1] in t for t in biuro.teksty())  # kliknięcie przyjęte bez gotowego zdania
    (zmiana,) = biuro.zlecenia[1].sterowanie.dopiski
    assert str(zmiana) == KROKI[1] and getattr(zmiana, "slowa", None) == ""
    biuro.trzymaj.set()
    czekaj_az(lambda: not biuro.k.w_toku())


def test_restart_nie_gubi_krokow_ani_nie_dubluje(biuro, kolejka):  # noqa: F811
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    biuro.k.zatrzymaj()
    biuro.k = kolejka(naraz=1)
    biuro.podepnij()
    biuro.model = '{"dalej": []}'
    biuro.klik(wiad, guziki[0])
    gotowe(2)
    biuro.k.zatrzymaj()
    biuro.k = kolejka(naraz=1)
    biuro.podepnij()
    biuro.klik(wiad, guziki[1])  # po restarcie dalej wiadomo, że jeden krok już poszedł
    assert biuro.dla_osoby()[-1] in (nastepny_krok.JUZ_BIORE, nastepny_krok.NIEAKTUALNE)
    assert len(biuro.zlecenia) == 2


def test_nieudany_start_oddaje_przyciski(biuro, monkeypatch):
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    ile = len(biuro.zmiany())
    with monkeypatch.context() as m:
        m.setattr(kol.KolejkaZlecen, "dodaj", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("baza")))
        biuro.klik(wiad, guziki[0])
    assert biuro.dla_osoby() == [nastepny_krok.NIE_WYSZLO] and len(biuro.zmiany()) == ile
    biuro.klik(wiad, guziki[0])
    gotowe(2)


def test_brak_lacza_przy_przyciskach_nie_psuje_odpowiedzi(biuro):
    biuro.klient.bledy["chat.update"] = "ratelimited"
    biuro.pisz("1.1", "policz faktury")
    gotowe()
    czekaj_az(lambda: bool(biuro.zmiany()))
    spokoj(biuro)
    assert biuro.teksty() == [biuro.wynik]
    assert nastepny_krok.pokazane(Miejsce("slack", ZESPOL, "D1", "1.1"), ANIA) is None


def test_stare_kroki_nic_nie_zlecaja(biuro):
    biuro.pisz("1.1", "policz faktury")
    wiad, guziki = biuro.pokazane()
    m = Miejsce("slack", ZESPOL, "D1", "1.1")
    p = nastepny_krok.pokazane(m, ANIA)
    assert nastepny_krok._zmien(m, p, nastepny_krok.replace(p, kiedy=p.kiedy - nastepny_krok.WAZNE_S - 1))
    biuro.klik(wiad, guziki[0])
    assert biuro.dla_osoby() == [nastepny_krok.NIEAKTUALNE] and len(biuro.zlecenia) == 1


def test_usun_moje_dane(biuro):
    biuro.pisz("1.1", "policz faktury")
    biuro.pokazane()
    kto = dane_osoby.Ja((f"slack:{ZESPOL}:{ANIA}",), (("slack", ZESPOL, ANIA),))
    dane_osoby._usun_baze(kto, dane_osoby.Usuniete())
    with sesja() as s:
        assert [m.klucz for m in s.query(Meta) if m.klucz.startswith("krok:")] == []


@pytest.mark.parametrize("dlugosc", [2999, 3001, 9000, 11000])
def test_dluga_odpowiedz_w_calosci(dlugosc):
    akapit = "Faktura Alfa, 1200 zł, zapłacona w terminie.\n"
    tekst = (akapit * (dlugosc // len(akapit) + 1))[:dlugosc]
    czesci = [b["text"]["text"] for b in slack_krok.sekcje(tekst)]
    assert all(len(c) <= 3000 for c in czesci)
    assert "\n".join(czesci).split() == tekst.split()


def test_kod_i_zbyt_dlugi_tekst_zostaja_jak_byly():
    assert slack_krok.sekcje("```\n" + "wiersz kodu\n" * 400 + "```") is None
    assert slack_krok.sekcje("a" * 3001) is None
    assert slack_krok.sekcje("akapit\n" * 5000) is None


# --- zatrzymaj i wznów ---------------------------------------------------------------------------------------------------
def wznow(biuro) -> tuple[dict, dict]:
    for m, a in reversed(list(biuro.klient.wywolania)):
        for b in bloki(a) if m == "chat.postMessage" else []:
            for g in b.get("elements", []) if b["type"] == "actions" else []:
                if g["action_id"] == kanal_slack.AKCJA_DOKONCZ:
                    return a, g
    raise AssertionError("nie ma „Wznów”")


def test_zatrzymana_praca_wraca_po_wznow(biuro):
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.1", "policz faktury")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    biuro.pisz("1.2", "stop", watek="1.1")
    czekaj_az(lambda: stany() == ["zatrzymane"])
    wiad, guzik = wznow(biuro)
    assert guzik["text"]["text"] == "Wznów" and wiad["text"].endswith(ZATRZYMANE)
    biuro.klik(wiad, guzik, kto=BARTEK)
    assert stany() == ["zatrzymane"]
    biuro.trzymaj.set()
    biuro.klik(wiad, guzik)
    biuro.klik(wiad, guzik)  # drugi klik nic nie dubluje
    gotowe(1)
    assert len(biuro.zlecenia) == 2
    z = biuro.zlecenia[1]
    assert z.tekst == "policz faktury" and "kliknęła „Wznów”" in z.nota
    assert any(kol.WZNOWIONE in json.dumps(bloki(a), ensure_ascii=False) for a in biuro.zmiany())


def test_zatrzymane_przed_startem_wraca_takie_jakie_bylo(biuro):
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.1", "policz faktury")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    wiad, guziki = biuro.do_kolejki("2.1", "zrób ofertę")
    assert [g["text"]["text"] for g in guziki] == ["Zatrzymaj"]  # nie ma czego wyprzedzać
    biuro.klik(wiad, guziki[0], kto=BARTEK, watek="2.1")
    assert stany() == ["pracuje", "czeka"] and biuro.dla_osoby() == [kol.TYLKO_ZLECAJACY]
    biuro.klik(wiad, guziki[0], watek="2.1")
    assert stany() == ["pracuje", "zatrzymane"] and len(biuro.dla_osoby()) == 1  # wiadomość jest już w wątku
    tekst, guzik = wznow(biuro)
    assert tekst["text"] == kol.ZATRZYMANE_PRZED and tekst["thread_ts"] == "2.1"
    biuro.klik(tekst, guzik, watek="2.1")
    biuro.trzymaj.set()
    gotowe(2)
    assert biuro.zlecenia[1].tekst == "zrób ofertę" and "Wznów" not in biuro.zlecenia[1].nota
    assert kol.DOKANCZAM not in biuro.teksty()


def test_usunieta_prosba_nie_proponuje_wznowienia(biuro):
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.1", "policz faktury")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    biuro.k.zatrzymaj_zlecenie(1, f"slack:{ZESPOL}:{ANIA}", wycofane=True)
    czekaj_az(lambda: stany() == ["zatrzymane"])
    with pytest.raises(AssertionError):
        wznow(biuro)


# --- kolejność w kolejce ---------------------------------------------------------------------------------------------------
def test_zrob_to_najpierw_zmienia_kolejnosc_tylko_wsrod_swoich(biuro):
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.1", "pierwsze Ani")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    biuro.do_kolejki("2.1", "zlecenie Bartka", autor=BARTEK, kanal="D2")
    biuro.do_kolejki("3.1", "drugie Ani")
    biuro.do_kolejki("4.1", "pilne Ani")
    rzedy = biuro.rzedy(slack_krok.BLOK_KOLEJKA)
    assert [len(g) for _, g in rzedy] == [1, 1, 2]
    wiad, guziki = rzedy[-1]
    assert guziki[0]["text"]["text"] == "Zrób to najpierw"
    biuro.klik(wiad, guziki[0], kto=BARTEK, watek="4.1")
    assert biuro.dla_osoby() == [kol.NAJPIERW_TYLKO_ZLECAJACY]
    biuro.klik(wiad, guziki[0], watek="4.1")
    zmieniona = biuro.zmiany()[-1]
    assert kol.NAJPIERW in json.dumps(bloki(zmieniona), ensure_ascii=False)
    assert [g["text"]["text"] for g in bloki(zmieniona)[-1]["elements"]] == ["Zatrzymaj"]
    biuro.trzymaj.set()
    gotowe(4)
    # Ania ma już pracę w toku, więc najpierw kolega, a dopiero potem jej pilne przed drugim.
    assert [z.tekst for z in biuro.zlecenia] == ["pierwsze Ani", "zlecenie Bartka", "pilne Ani", "drugie Ani"]
    czekaj_az(lambda: any(len(bloki(a)) == 1 and "w kolejce" in a["text"] for a in biuro.zmiany()))
    biuro.klik(wiad, guziki[0], watek="4.1")
    assert biuro.dla_osoby()[-1] == kol.SKONCZONE


def test_najpierw_nie_gubi_dopisku(biuro):
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.1", "pierwsze")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    biuro.do_kolejki("2.1", "drugie")
    biuro.pisz("2.2", "dodaj VAT", watek="2.1")
    assert biuro.k.najpierw(2, f"slack:{ZESPOL}:{ANIA}").ok
    biuro.trzymaj.set()
    gotowe(2)
    assert "dodaj VAT" in biuro.zlecenia[1].tekst


def test_najpierw_gdy_w_tej_samej_chwili_ktos_dopisuje(biuro, monkeypatch):
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.1", "pierwsze")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    biuro.do_kolejki("2.1", "drugie")
    zegar, raz = time.time, []

    def miedzy_odczytem_a_zapisem():
        if threading.current_thread() is threading.main_thread() and not raz:
            raz.append(1)
            assert biuro.k.dopisz(2, "dodaj VAT") is not None
        return zegar()

    with monkeypatch.context() as m:
        m.setattr(kol.time, "time", miedzy_odczytem_a_zapisem)
        assert biuro.k.najpierw(2, f"slack:{ZESPOL}:{ANIA}").ok
    assert raz and list(kol.KolejkaZlecen._wskazane()) == [2]
    biuro.trzymaj.set()
    gotowe(2)
    assert "dodaj VAT" in biuro.zlecenia[1].tekst


def test_te_same_znaki_w_tresci_nie_zmieniaja_kolejnosci(biuro):
    biuro.trzymaj = threading.Event()
    biuro.pisz("1.1", "pierwsze")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    biuro.do_kolejki("2.1", "drugie")
    biuro.do_kolejki("3.1", '"najpierw_od": 99')
    assert kol.KolejkaZlecen._wskazane() == {}
    biuro.trzymaj.set()
    gotowe(3)
    assert [z.tekst for z in biuro.zlecenia][1] == "drugie"


# --- po angielsku --------------------------------------------------------------------------------------------------------------
def test_wszystko_po_angielsku(biuro):
    biuro.trzymaj = threading.Event()
    biuro.model = json.dumps({"dalej": ["Turn it into a spreadsheet"]})
    biuro.wynik = "I counted 12 invoices."
    biuro.pisz("1.1", "count the invoices from November please")
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    biuro.do_kolejki("2.1", "please prepare the offer for the client")
    wiad, guziki = biuro.do_kolejki("3.1", "please write a short summary of the meeting")
    assert [g["text"]["text"] for g in guziki] == ["Do This First", "Stop"]
    biuro.klik(wiad, guziki[0], watek="3.1")
    assert "next out of your tasks" in json.dumps(bloki(biuro.zmiany()[-1]), ensure_ascii=False)
    biuro.klik(wiad, guziki[1], watek="3.1")
    assert wznow(biuro)[1]["text"]["text"] == "Resume"
    biuro.trzymaj.set()
    czekaj_az(lambda: stany() == ["gotowe", "gotowe", "zatrzymane"])
    odp, kroki = biuro.pokazane()
    watek = "1.1" if odp["ts"] == biuro.nr(biuro.wynik) else "2.1"
    biuro.klik(odp, kroki[0], watek=watek)
    czekaj_az(lambda: any(t.startswith("I’m on it:") for t in biuro.teksty()))


@pytest.mark.parametrize(
    "tekst",
    [ZATRZYMANE, ZATRZYMANE_SZKICE, kol.WZNOWIONE, kol.NAJPIERW, kol.NAJPIERW_TRWA, kol.SKONCZONE, kol.NIE_TERAZ]
    + [kol.ZATRZYMUJE, kol.JUZ_ZATRZYMANE, kol.DOKONCZ_TRWA]
    + [kol.NAJPIERW_TYLKO_ZLECAJACY],
)
def test_zdania_kolejki_maja_angielski(tekst):
    assert po_angielsku(tekst) != tekst


@pytest.mark.parametrize("nazwa", ["JUZ_BIORE", "INNY_KROK", "NIEAKTUALNE", "NIE_TWOJE", "NIE_WYSZLO"])
def test_zdania_krokow_maja_angielski(nazwa):
    tekst = getattr(nastepny_krok, nazwa)
    assert slowa_kart.wzor_po_angielsku(tekst) != tekst
