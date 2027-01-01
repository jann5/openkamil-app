"""Żywa wiadomość „Kamil pracuje…”: zdania Kamila, licznik minut, znak życia i stan na końcu."""

import asyncio
import json
from datetime import timedelta

import pytest

from openkamil import narzedzia, nota_postepu, plan_zadania, po_zgodzie, szkice, uwaga
from openkamil.__main__ import migruj
from openkamil.kanaly import karty_tekstowe, teams
from openkamil.kanaly import slack as kanal_slacka
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Miejsce, Odpowiedz, Zlecenie, obsluga
from openkamil.rozmowa.obsluga import BLAD, _zakoncz_z_kartami
from openkamil.rozmowa.postep import Postep, Stan, Widok
from openkamil.szkice import Podglad

from .test_rozmowa import slack, wiadomosc  # noqa: F401  (fixture)
from .test_zgoda import bloki

M = Miejsce("slack", "T1", "D1", "1.0")


class Zegar:
    def __init__(self):
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class Kanal:
    nazwa = "slack"

    def __init__(self):
        self.pokazane: list[tuple[Widok, str | None]] = []
        self.odpisane: list[str] = []

    def pokaz_postep(self, miejsce, w, nr):
        self.pokazane.append((w, nr))
        return nr or "500.1"

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        self.odpisane.append(tekst)
        return f"600.{len(self.odpisane)}"


@pytest.fixture
def zegar():
    return Zegar()


def postep(kanal, zegar, zapisane=None):
    return Postep(
        kanal, M, (lambda nr, t: zapisane.append((nr, t))) if zapisane is not None else None, teraz=zegar, tik_s=None
    )


def test_zdania_dopisywane_do_jednej_wiadomosci(zegar):
    k, zapisane = Kanal(), []
    p = postep(k, zegar, zapisane)
    p.start()
    p.dodaj("Sprawdzam faktury z listopada, zaczynam od nieopłaconych.")
    zegar.t += 130
    p.dodaj("Arkusz gotowy. Teraz robię wykres.")
    p.zakoncz(Stan.ODPOWIEDZ)
    p.po_odpowiedzi(True)
    (w1, nr1), (w2, nr2), (w3, nr3) = k.pokazane
    assert nr1 is None and nr2 == nr3 == "500.1"  # jedna wiadomość, potem edycje w miejscu
    assert w1 == Widok(Stan.PRACUJE, 0, ("Sprawdzam faktury z listopada, zaczynam od nieopłaconych.",))
    assert w2.minuty == 2 and len(w2.linie) == 2 and w3.stan is Stan.ODPOWIEDZ
    assert zapisane == [("500.1", "Sprawdzam faktury z listopada, zaczynam od nieopłaconych.")]  # do historii raz
    assert k.odpisane == []


def test_skonczona_praca_po_angielsku_w_kazdym_komunikatorze():
    """Licznik i „odpowiedź niżej” są w języku osoby, która zlecała; polskie bez zmian."""
    for minuty, linie, pl, po_en in (
        (0, (), "Odpowiedź niżej", "The answer is below"),
        (4, ("A.",), "pracy", "of work"),
    ):
        for en, jest, brak in ((False, pl, po_en), (True, po_en, pl)):
            w = Widok(Stan.ODPOWIEDZ, minuty, linie, en=en)
            for tekst in (
                json.dumps(kanal_slacka.bloki_postepu(w), ensure_ascii=False),
                teams.tekst_postepu(w),
                str(karty_tekstowe.karta_postepu(w)),
            ):
                assert jest in tekst and brak not in tekst


def test_znak_zycia_bez_zdania_i_licznik_co_minute(zegar):
    k = Kanal()
    p = postep(k, zegar)
    p.tik()
    assert k.pokazane == []  # praca jeszcze nie ruszyła (kolejka)
    p.start()
    zegar.t += 30
    p.tik()
    assert k.pokazane == []  # krótka praca: bez wiadomości
    zegar.t += 20
    p.tik()
    assert k.pokazane == [(Widok(Stan.PRACUJE, 0, ()), None)]
    p.tik()
    assert len(k.pokazane) == 1  # ta sama minuta: nic nie wysyłamy
    zegar.t += 60
    p.tik()
    assert k.pokazane[-1] == (Widok(Stan.PRACUJE, 1, ()), "500.1")
    p.zakoncz(Stan.PYTA)
    zegar.t += 600
    p.tik()
    p.zakoncz(Stan.PRZERWANE)  # stan zamknięty raz
    assert [w.stan for w, _ in k.pokazane] == [Stan.PRACUJE, Stan.PRACUJE, Stan.PYTA]


def test_krotka_praca_bez_wiadomosci(zegar):
    k = Kanal()
    p = postep(k, zegar)
    p.start()
    p.zakoncz(Stan.GOTOWE)
    assert k.pokazane == []


def test_komunikator_bez_zywej_wiadomosci_dostaje_osobne_zdania(zegar):
    class Prosty:
        nazwa = "inny"

        def __init__(self):
            self.odpisane = []

        def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
            self.odpisane.append(tekst)
            return "1.1"

    k, zapisane = Prosty(), []
    p = postep(k, zegar, zapisane)
    p.start()
    p.dodaj("Zaczynam.")
    p.dodaj("Teraz wykres.")
    p.zakoncz(Stan.GOTOWE)
    assert k.odpisane == ["Zaczynam.", "Teraz wykres."] and len(zapisane) == 2


def test_usterka_komunikatora_nie_zatrzymuje_pracy(zegar):
    class Zepsuty(Kanal):
        def pokaz_postep(self, miejsce, w, nr):
            raise RuntimeError("slack nie odpowiada")

    p = postep(Zepsuty(), zegar)
    p.start()
    p.dodaj("Zaczynam.")
    p.zakoncz(Stan.GOTOWE)
    assert p.nr is None


def test_zegar_w_tle_pokazuje_znak_zycia():
    k = Kanal()
    p = Postep(k, M, znak_zycia_s=0.01, tik_s=0.02)
    p.start()
    for _ in range(200):
        if k.pokazane:
            break
        p._koniec.wait(0.01)
    p.zakoncz(Stan.GOTOWE)
    assert k.pokazane and k.pokazane[0][0].stan is Stan.PRACUJE and k.pokazane[-1][0].stan is Stan.GOTOWE


def test_bloki_postepu_w_slacku():
    w = Widok(Stan.PRACUJE, 3, ("Sprawdzam backend.", "Serwer działa. Teraz Slack <!channel>."))
    b = kanal_slacka.bloki_postepu(w)
    assert b[0]["text"]["text"] == "✓  Sprawdzam backend."
    # bieżące zdanie osobno: Slack nie schowa go pod „Show more” razem z długą listą zrobionych
    assert b[1]["text"]["text"] == "▸  Serwer działa. Teraz Slack &lt;!channel&gt;."
    assert b[2]["elements"][0]["text"] == ":hourglass_flowing_sand: *Kamil pracuje*  ·  3 min"
    koniec = kanal_slacka.bloki_postepu(Widok(Stan.GOTOWE, 0, w.linie))
    assert (
        len(koniec) == 2
        and koniec[0]["elements"][0]["text"] == "✓  Sprawdzam backend.\n✓  Serwer działa. Teraz Slack &lt;!channel&gt;."
    )
    assert koniec[1]["elements"][0]["text"] == ":white_check_mark: *Gotowe*"
    # Wynik jest w odpowiedzi pod spodem: zostają kroki i czas, bez drugiego „Gotowe” nad nią.
    assert kanal_slacka.bloki_postepu(Widok(Stan.ODPOWIEDZ, 0, w.linie)) == koniec[:1]
    (_, czas) = kanal_slacka.bloki_postepu(Widok(Stan.ODPOWIEDZ, 3, w.linie))
    assert czas["elements"][0]["text"] == "3 min pracy"
    (jedno, _) = kanal_slacka.bloki_postepu(Widok(Stan.PRACUJE, 0, ("Zaczynam od faktur.",)))
    assert jedno["text"]["text"] == "▸  Zaczynam od faktur."
    assert kanal_slacka.bloki_postepu(Widok(Stan.PRACUJE, 1, ()))[0]["type"] == "context"
    assert w.tekst() == "Sprawdzam backend.\nSerwer działa. Teraz Slack <!channel>."  # tekst bez licznika


def _stan(wywolanie: dict) -> str:
    return json.dumps(bloki(wywolanie)[-1], ensure_ascii=False)


def test_slack_koniec_przed_wynikiem_i_przerwane_przy_bledzie(slack):  # noqa: F811
    def wykonawca(z: Zlecenie):
        z.zaczynam()
        z.postep("Sprawdzam faktury z listopada.")
        z.postep("Zestawienie gotowe. Teraz sprawdzam terminy.")
        slack.zlecenia.append(z)
        if len(slack.zlecenia) == 1:
            return "Zrobione: ✓ zestawienie, ✓ terminy."
        raise RuntimeError("awaria")

    slack.wykonawca = wykonawca
    slack.wyslij(wiadomosc("1.0", "zrób zestawienie", typ="im", kanal="D1"))
    pierwsza, wynik = slack.klient.wyslane()
    assert pierwsza["thread_ts"] == "1.0" and pierwsza["text"] == "Sprawdzam faktury z listopada."
    zmiany = [a for m, a in slack.klient.wywolania if m == "chat.update"]
    assert [z["text"] for z in zmiany] == [
        "Sprawdzam faktury z listopada.\nZestawienie gotowe. Teraz sprawdzam terminy.",
    ] * 2
    assert "pracuje" not in str(zmiany[-1]) and "Gotowe" not in str(zmiany[-1])  # o końcu mówi sama odpowiedź
    assert wynik["text"].endswith("Zrobione: ✓ zestawienie, ✓ terminy.")
    metody = [m for m, _ in slack.klient.wywolania if m.startswith("chat.")]
    assert metody == ["chat.postMessage", "chat.update", "chat.update", "chat.postMessage"]  # stan przed wynikiem

    slack.wyslij(wiadomosc("2.0", "jeszcze raz", typ="im", kanal="D1"))
    assert slack.klient.wyslane()[-1]["text"] == BLAD
    assert "Przerwane" in _stan([a for m, a in slack.klient.wywolania if m == "chat.update"][-1])


def _pasek(slack) -> str:  # noqa: F811
    return _stan([a for m, a in slack.klient.wywolania if m == "chat.update"][-1])


def _z_karta(slack, ile: int = 1, **argumenty) -> list[int]:  # noqa: F811
    """Zlecenie, które kończy się kartami zgody na działanie, które nic jeszcze nie zrobiło."""
    gdzie = Gdzie("wlasciciel", "slack:T1", autor="U1")
    podglad = Podglad("Wyślij", "Mail do klienta")
    ids = [szkice.zapisz(gdzie, "U1", "wyslij_probny", argumenty, podglad, M).id for _ in range(ile)]

    def wykonawca(z: Zlecenie):
        z.zaczynam()
        z.postep("Przygotowuję maila do klienta.")
        z.postep("Treść gotowa, zostaje wysyłka.")
        return Odpowiedz("Przygotowałem szkic.", szkice=tuple(ids))

    slack.wykonawca = wykonawca
    slack.wyslij(wiadomosc("1.0", "wyślij maila", typ="im", kanal="D1"))
    return ids


@pytest.mark.parametrize(
    ("klik", "napis"),
    [
        (lambda i: szkice.zatwierdz(i, "U1"), "Gotowe"),
        (lambda i: szkice.odrzuc(i, "U1"), "Odrzucone"),
    ],
)
def test_z_karta_zgody_gotowe_dopiero_po_wykonaniu(slack, monkeypatch, klik, napis):  # noqa: F811
    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", lambda *_: "wysłane")
    [id_] = _z_karta(slack)
    assert "Czeka na Twoją zgodę" in _pasek(slack) and "Gotowe" not in _pasek(slack)
    klik(id_)
    assert napis in _pasek(slack) and "Czeka" not in _pasek(slack)


def test_dwie_karty_i_nieudane_wykonanie(slack, monkeypatch):  # noqa: F811
    def padlo(*_):
        raise RuntimeError("awaria")

    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", padlo)
    pierwsza, druga = _z_karta(slack, ile=2)
    szkice.odrzuc(pierwsza, "U1")
    assert "Czeka na Twoją zgodę" in _pasek(slack)  # druga karta dalej wisi
    szkice.zatwierdz(druga, "U1")
    assert "Nie udało się" in _pasek(slack)


def test_karta_prosby_o_krok_czlowieka(zegar):
    pr = uwaga.mozliwosc("Bank", "Zaloguj się", "U1", "U1")
    k = Kanal()
    p = postep(k, zegar)
    p.start()
    p.dodaj("Otwieram bank.")
    zegar.t += 60
    _zakoncz_z_kartami(p, Odpowiedz("Potrzebuję Cię.", prosby=(pr.id,)))
    assert k.pokazane[-1][0].stan is Stan.POMOC
    zegar.t += 600  # czekanie na człowieka to nie praca
    uwaga.rozstrzygnij(pr.id, uwaga.ZROBIONE, "U1")
    assert (k.pokazane[-1][0].stan, k.pokazane[-1][0].minuty) == (Stan.KROK, 1)


def test_karta_bedaca_krokiem_zadania_nie_mowi_gotowe(slack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", lambda *_: "wysłane")
    [id_] = _z_karta(slack, **{po_zgodzie.KLUCZ: {"zlecenie": "z1", "zadanie": "dokończ", "plan": ""}})
    monkeypatch.setattr(po_zgodzie, "wroc", lambda sz: True)
    szkice.zatwierdz(id_, "U1")
    assert "Dalszy ciąg niżej" in _pasek(slack)


# --- wiadomość bez zdania Kamila (sam znak życia) ---------------------------------------------------------------------
class KanalZUsuwaniem(Kanal):
    def __init__(self, padnie: bool = False):
        super().__init__()
        self.padnie, self.usuniete = padnie, []

    def usun_postep(self, miejsce, nr):
        if self.padnie:
            raise RuntimeError("nie wolno")
        self.usuniete.append(nr)


def _sam_znak_zycia(k, zegar, zapisane=None) -> Postep:
    p = postep(k, zegar, zapisane)
    p.start()
    zegar.t += 50
    p.tik()
    p.zakoncz(Stan.ODPOWIEDZ)
    return p


def test_pusta_wiadomosc_znika_po_odpowiedzi(zegar):
    k, zapisane = KanalZUsuwaniem(), []
    p = _sam_znak_zycia(k, zegar, zapisane)
    assert k.usuniete == []  # odpowiedzi jeszcze nie ma
    p.po_odpowiedzi(True)
    assert k.usuniete == ["500.1"] and [w.stan for w, _ in k.pokazane] == [Stan.PRACUJE]
    assert zapisane == [("500.1", "Kamil pracuje…"), ("500.1", None)]
    p.po_odpowiedzi(True)
    assert k.usuniete == ["500.1"]


@pytest.mark.parametrize("k", [Kanal(), KanalZUsuwaniem(padnie=True)])
def test_wiadomosc_ktorej_nie_da_sie_usunac_wskazuje_odpowiedz(zegar, k):
    _sam_znak_zycia(k, zegar).po_odpowiedzi(True)
    w = k.pokazane[-1][0]
    assert (w.stan, w.po_pracy(), w.zatrzymaj) == (Stan.ODPOWIEDZ, "Odpowiedź niżej", None)
    for tekst in (teams.tekst_postepu(w), karty_tekstowe.karta_postepu(w).tekst):
        assert tekst == "Odpowiedź niżej"


@pytest.mark.parametrize("linie", [(), ("Czytam faktury.",)])
def test_odpowiedz_nie_doszla_wiec_praca_nie_wyglada_na_skonczona(zegar, linie):
    k = KanalZUsuwaniem()
    p = postep(k, zegar)
    p.start()
    for t in linie:
        p.dodaj(t)
    zegar.t += 50
    p.tik()
    p.zakoncz(Stan.ODPOWIEDZ)
    p.po_odpowiedzi(False)
    assert k.usuniete == [] and k.pokazane[-1][0].stan is Stan.PRZERWANE


def test_slack_usuwa_pusta_wiadomosc_dopiero_po_odpowiedzi(slack, monkeypatch):  # noqa: F811
    class OdRazu(Postep):
        def start(self):
            super().start()
            with self._blokada:
                self._pokaz()

    monkeypatch.setattr(obsluga, "Postep", OdRazu)

    def wykonawca(z: Zlecenie):
        z.zaczynam()
        return "Zrobione."

    slack.wykonawca = wykonawca
    slack.wyslij(wiadomosc("1.0", "zrób zestawienie", typ="im", kanal="D1"))
    czaty = [(m, a) for m, a in slack.klient.wywolania if m.startswith("chat.")]
    assert [m for m, _ in czaty] == ["chat.postMessage", "chat.postMessage", "chat.delete"]
    assert czaty[1][1]["text"].endswith("Zrobione.") and czaty[2][1]["channel"] == "D1"


@pytest.mark.parametrize("stan", list(Stan))
def test_kazdy_komunikator_umie_kazdy_stan(stan):
    """Stan bez napisu w jednym komunikatorze zostawiał tam „Kamil pracuje” z przyciskiem „Zatrzymaj” na zawsze."""
    w = Widok(stan, 2, ("Czytam faktury.",), zatrzymaj=7)
    for obraz in (
        str(kanal_slacka.bloki_postepu(w)),
        teams.tekst_postepu(w),
        karty_tekstowe.karta_postepu(w).tekst,
    ):
        assert "Czytam faktury." in obraz and "2 min" in obraz
    assert bool(karty_tekstowe.karta_postepu(w).rzedy) is (stan is Stan.PRACUJE)


def test_jeden_dlugi_krok_miesci_sie_w_wiadomosci():
    k = karty_tekstowe.karta_postepu(Widok(Stan.ODPOWIEDZ, 0, ("a" * 5000,)), 1000)
    assert 900 < len(k.tekst) <= 1000


def test_karta_z_ostatnim_dzialaniem_mowi_gotowe_choc_ma_droge_powrotu(slack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", lambda *_: "wysłane")
    droga = po_zgodzie.zapis("z1", "wyślij maila", True, "", krok=False)
    [id_] = _z_karta(slack, **droga)
    szkice.zatwierdz(id_, "U1")
    assert "Gotowe" in _pasek(slack) and "Dalszy ciąg niżej" not in _pasek(slack)


def test_gotowa_praca_nie_zostaje_z_licznikiem_ktory_nie_nadazyl(zegar):
    for linia, zostaje in (
        ("📋 Zrobione 0 z 3. Teraz: Zebrać dane", False),
        ("📋 0 of 3 steps done. Now: Collect data", False),
        ("📋 Zrobione 3 z 3.", True),
    ):
        k = Kanal()
        p = postep(k, zegar)
        p.start()
        p.dodaj("Zbieram dane.")
        p.dodaj(linia)
        p.zakoncz(Stan.ODPOWIEDZ)
        assert k.pokazane[-1][0].linie == ("Zbieram dane.",)  # w historii same zdania

        p = postep(k := Kanal(), zegar)
        p.start()
        p.dodaj(linia)  # bez żadnego zdania zostaje ślad planu, o ile doszedł do końca
        p.zakoncz(Stan.ODPOWIEDZ)
        assert p.linie == ([linia] if zostaje else [])


def test_stan_planu_to_jedna_biezaca_linia_na_dole_a_w_historii_same_zdania(zegar):
    from openkamil.ai.api import _PracaOkna

    k = Kanal()
    watek = postep(k, zegar)
    watek.start()
    okno = _PracaOkna()
    for dopisz in (watek.dodaj, okno.postep):
        dopisz("📋 Zrobione 0 z 2. Teraz: Kraków")
        dopisz("Sprawdzam Kraków.")
        dopisz("📋 Zrobione 1 z 2. Teraz: Łódź")
        dopisz("Kraków gotowy, teraz Łódź.")
    stan = "📋 Zrobione 1 z 2. Teraz: Łódź"
    assert k.pokazane[-1][0].linie == tuple(okno.kroki) == ("Sprawdzam Kraków.", "Kraków gotowy, teraz Łódź.", stan)
    watek.czynnosc("Składam wyniki w całość")
    assert watek.widok().teraz == ""  # z planem stan mówi tylko jego linia, bez drugiego, sprzecznego opisu
    for dopisz in (watek.dodaj, okno.postep):  # wszystko zrobione: linia stanu ustępuje następnemu zdaniu
        dopisz("📋 Zrobione 2 z 2.")
        dopisz("Składam zestawienie.")
    assert k.pokazane[-1][0].linie == tuple(okno.kroki)
    assert not any(x.startswith("📋") for x in okno.kroki) and okno.kroki[-1] == "Składam zestawienie."
    assert watek.widok().teraz == "Składam wyniki w całość"  # bez planu czynność wraca


def test_plan_sam_przypomina_sie_gdy_licznik_stoi(monkeypatch):
    p = narzedzia.Praca(Gdzie())
    assert plan_zadania.przypomnienie(p) == ""  # krótka prośba: bez planu nic nie dopisujemy
    plan = {"cel": "tabela", "kroki": [{"opis": "zbierz"}, {"opis": "sprawdź"}]}
    assert not narzedzia.wywolaj(p, "plan_zadania", plan)[1]
    assert plan_zadania.przypomnienie(p) == ""
    p.uzyte += ["szukaj"] * plan_zadania.PRZYPOMNIJ_PO
    assert "pokazuje 0 z 2" in plan_zadania.przypomnienie(p)
    assert plan_zadania.przypomnienie(p) == ""  # raz na serię, nie pod każdym wynikiem
    monkeypatch.setattr(p, "plan_czas", p.plan_czas - plan_zadania.PRZYPOMNIJ_PO_S)
    assert plan_zadania.przypomnienie(p)
    zrobione = {"kroki": [{"opis": "zbierz", "zrobione": True}, {"opis": "sprawdź", "zrobione": True}]}
    assert not narzedzia.wywolaj(p, "plan_zadania", zrobione)[1]
    p.uzyte += ["szukaj"] * plan_zadania.PRZYPOMNIJ_PO
    assert plan_zadania.przypomnienie(p) == ""


# --- zdania w trakcie: przypomnienie pod wynikiem narzędzia ----------------------------------------------------------
def _praca_z_postepem(prywatna=True):
    migruj()
    p = narzedzia.Praca(Gdzie("wlasciciel", "slack:T1", prywatna=prywatna))
    p.postep, p.miejsce = lambda _: None, M
    return p


def _wstecz(p, s):
    """Tak, jakby praca trwała już `s` sekund dłużej."""
    p.start -= timedelta(seconds=s)
    for pole in ("postep_kiedy", "postep_przypomniany"):
        if getattr(p, pole) is not None:
            setattr(p, pole, getattr(p, pole) - s)


def test_pierwsze_zdanie_tylko_w_dluzszej_pracy():
    p = _praca_z_postepem()
    p.uzyte += ["szukaj"]
    assert nota_postepu.przypomnienie(p, "szukaj") == ""  # krótka prośba kończy się samą odpowiedzią
    _wstecz(p, 30)
    p.uzyte += ["czytaj"]
    assert nota_postepu.przypomnienie(p, "czytaj") == nota_postepu.PIERWSZE
    assert nota_postepu.przypomnienie(p, "czytaj") == ""  # nie pod każdym wynikiem
    _wstecz(p, nota_postepu.CISZA_S)
    assert nota_postepu.przypomnienie(p, "czytaj") == nota_postepu.PIERWSZE  # dalej bez zdania
    assert nota_postepu.przypomnienie(_praca_z_postepem(), "pomocnicy_zlec") == nota_postepu.PIERWSZE


@pytest.mark.parametrize("zmiana", ({"postep": None}, {"pomocnik": True}))
def test_bez_przypomnienia_gdzie_nie_ma_komu_pisac(zmiana):
    p = _praca_z_postepem()
    for pole, wartosc in zmiana.items():
        setattr(p, pole, wartosc)
    assert nota_postepu.przypomnienie(p, "pomocnicy_zlec") == ""


def test_zdanie_po_etapie_i_po_dlugiej_ciszy():
    p = _praca_z_postepem()
    assert not narzedzia.wywolaj(p, "postep", {"tekst": "Zbieram ceny z pięciu sklepów."})[1]
    p.nowy_etap = True
    assert nota_postepu.przypomnienie(p, "szukaj") == ""  # właśnie o tym napisał
    _wstecz(p, 60)
    p.nowy_etap = True
    assert nota_postepu.przypomnienie(p, "szukaj") == nota_postepu.ETAP
    assert nota_postepu.przypomnienie(p, "szukaj") == ""
    _wstecz(p, nota_postepu.CISZA_S)
    assert nota_postepu.przypomnienie(p, "szukaj") == nota_postepu.CISZA
    wspolny = _praca_z_postepem(prywatna=False)
    wspolny.postepy.append("Zaczynam.")
    _wstecz(wspolny, nota_postepu.CISZA_S)
    assert nota_postepu.przypomnienie(wspolny, "szukaj") == ""  # przy innych ludziach oszczędniej


def test_zrobiony_krok_planu_to_etap():
    p = _praca_z_postepem()
    kroki = [{"opis": "zbierz"}, {"opis": "policz"}]
    assert not narzedzia.wywolaj(p, "plan_zadania", {"cel": "tabela", "kroki": kroki})[1]
    assert not p.nowy_etap
    kroki[0]["zrobione"] = True
    assert not narzedzia.wywolaj(p, "plan_zadania", {"kroki": kroki})[1]
    assert p.nowy_etap
    p.nowy_etap = False
    kroki[1]["zrobione"] = True
    assert not narzedzia.wywolaj(p, "plan_zadania", {"kroki": kroki})[1]
    assert not p.nowy_etap  # po ostatnim kroku idzie już sama odpowiedź


def test_przypomnienie_dochodzi_tym_samym_wejsciem_co_kazde_narzedzie():
    """Ta sama droga (MCP) u każdego dostawcy AI, więc nota nie zależy od modelu ani kanału."""
    p = _praca_z_postepem()
    _wstecz(p, 60)
    p.uzyte += ["szukaj"]

    def wywolaj(nazwa, argumenty):
        wiadomosc = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": nazwa, "arguments": argumenty},
        }
        return [c["text"] for c in asyncio.run(narzedzia._obsluz(wiadomosc, p))["result"]["content"]]

    assert nota_postepu.PIERWSZE in wywolaj("narzedzia_szukaj", {"zapytanie": "arkusz"})
    assert wywolaj("postep", {"tekst": "Mam dane, liczę sumy."}) == [
        "Wysłane do wątku. Pracuj dalej bez kończenia; odpowiedź końcową daj, gdy całe zlecenie będzie gotowe."
    ]


@pytest.mark.parametrize(
    ("zdanie", "zostaje"),
    [
        (
            "Planuję 7 dni: najpierw trasa i pociągi, potem noclegi; niczego nie rezerwuję ani nie wysyłam.",
            "Planuję 7 dni: najpierw trasa i pociągi, potem noclegi.",
        ),
        (
            "Sprawdzam 12 palarni na ich stronach. Nic nigdzie nie wysyłam, dopóki trwa to zadanie.",
            "Sprawdzam 12 palarni na ich stronach.",
        ),
        ("I'm starting with the route, and I won't book anything.", "I'm starting with the route."),
        ("Szkic gotowy; nic nie wysłałem.", "Szkic gotowy; nic nie wysłałem."),
        ("Szkic gotowy, nic nie wysyłam, bo brakuje adresu.", "Szkic gotowy, nic nie wysyłam, bo brakuje adresu."),
        ("Nic nie wysyłam.", "Nic nie wysyłam."),
        (
            "Szkic do Ani jest gotowy. Nic nie wysyłam, dopóki nie wybierzesz: 1200 zł czy 1500 zł?",
            "Szkic do Ani jest gotowy. Nic nie wysyłam, dopóki nie wybierzesz: 1200 zł czy 1500 zł?",
        ),
        (
            "Dziękuję za ofertę. Niczego nie zamawiam w tym kwartale.",
            "Dziękuję za ofertę. Niczego nie zamawiam w tym kwartale.",
        ),
        ("Thanks for the offer. I won't buy the licence this year.",) * 2,
    ],
)
def test_zdanie_o_postepie_nie_powtarza_jej_zakazow(zdanie, zostaje):
    assert nota_postepu.bez_jej_zakazow(zdanie) == zostaje


@pytest.mark.parametrize(
    ("slowa", "zostaje"),
    [
        ("Zrób pięć plików. Nic nikomu nie wysyłaj.", "Gotowe. Nic nikomu nie wysłałem."),
        ("Zrób pięć plików i wyślij je Ani.", None),
    ],
)
def test_odpowiedz_koncowa_nie_powtarza_jej_zakazu(slowa, zostaje):
    odpowiedz = "Gotowe. Nic nikomu nie wysłałem i w tym zadaniu niczego do ludzi nie wysyłam."
    assert nota_postepu.odpowiedz_bez_jej_zakazow(odpowiedz, (slowa,)) == (zostaje or odpowiedz)
    for tresc in (
        "Szkic czeka. Dopóki nie potwierdzisz, niczego nie wysyłam.",
        "Szkic do Ani:\nDziękuję za ofertę. Niczego nie zamawiam.",  # w szkicu nie ma mowy o zadaniu
        "Dziękuję za ofertę. Niczego nie zamawiam w tym kwartale.",
        "Gotowe. W tym zadaniu niczego nie wysyłam, dopóki nie wybierzesz: 1200 zł czy 1500 zł?",
    ):
        assert nota_postepu.odpowiedz_bez_jej_zakazow(tresc, (slowa,)) == tresc
