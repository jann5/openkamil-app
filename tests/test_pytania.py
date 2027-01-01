"""Pytania Kamila na karcie (jedno po drugim, odpowiedzi do kliknięcia, „Nie wiem”, własna odpowiedź) i wiadomości
o postępie w wątku. Slack to atrapa, kliknięcia idą prawdziwą ścieżką Bolt. Nic nie idzie do internetu."""

import json

import pytest
from slack_sdk import WebClient

from openkamil import config, narzedzia, pomocnicy, pytania
from openkamil.__main__ import migruj
from openkamil.bot import utworz_bota
from openkamil.kanaly import slack as kanal_slacka
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Odpowiedz, Zlecenie
from openkamil.rozmowa.model import Miejsce

from .atrapa_slacka import ANIA, BARTEK, ZESPOL, AtrapaSlacka
from .test_zgoda import Slack, bloki, przyciski

KTO_ANIA = f"slack:{ZESPOL}:{ANIA}"
WATEK = "1.1"
DWA = [
    {"pytanie": "Za jaki okres zestawienie?", "opcje": ["Listopad", "Cały rok"]},
    {"pytanie": "W jakim pliku?", "opcje": ["Excel", "PDF", "Arkusz Google"]},
]


# --- model ----------------------------------------------------------------------------------------------------------
def test_sprawdz_przyjmuje_dobre_i_tlumaczy_zle():
    (p,) = pytania.sprawdz([{"pytanie": "  Który   okres? ", "opcje": ["Listopad", "listopad", "Rok", "Nie wiem"]}])
    assert p == pytania.Pytanie("Który okres?", ("Listopad", "Rok"))  # bez powtórek i bez stałych odpowiedzi
    for zle, fragment in [
        ([], "listę pytań"),
        ([{"pytanie": "A?", "opcje": ["x", "y"]}] * 5, "najwyżej 4"),
        ([{"pytanie": "", "opcje": ["x", "y"]}], "brak treści"),
        ([{"pytanie": "A?", "opcje": ["x", "Zdecyduj sam"]}], "2–4 różne"),
        ([{"pytanie": "A?", "opcje": ["a", "b", "c", "d", "e"]}], "2–4 różne"),
        (["A?"], "obiekt"),
    ]:
        with pytest.raises(pytania.BladPytan, match=fragment):
            pytania.sprawdz(zle)


def test_odpowiedzi_po_kolei_tylko_od_zlecajacego_i_raz():
    a = pytania.zapisz(pytania.sprawdz(DWA), KTO_ANIA, KTO_ANIA)
    karty, wznowione = [], []
    pytania.przypisz(
        a.id,
        miejsce=Miejsce("slack", ZESPOL, "D1", WATEK),
        zadanie="Zestawienie faktur",
        wznow=wznowione.append,
        odswiez=lambda x: karty.append(x.nr),
    )
    assert pytania.odpowiedz(a.id, 0, "Listopad", f"slack:{ZESPOL}:{BARTEK}").tekst.startswith(
        "Na te pytania odpowiada"
    )
    assert pytania.odpowiedz(a.id, 1, "PDF", KTO_ANIA).tekst == "To pytanie ma już odpowiedź."  # nie to pytanie
    assert pytania.odpowiedz(a.id, 0, "   ", KTO_ANIA).ok is False
    assert pytania.odpowiedz(a.id, 0, "Listopad", KTO_ANIA).ok and a.stan == pytania.CZEKA and wznowione == []
    assert pytania.odpowiedz(a.id, 0, "Cały rok", KTO_ANIA).ok is False  # podwójny klik na starej karcie
    assert pytania.odpowiedz(a.id, 1, pytania.NIE_WIEM, KTO_ANIA).ok
    assert a.stan == pytania.GOTOWE and a.odpowiedzi == ["Listopad", "Nie wiem"]
    assert karty == [1, 2] and wznowione == [a]  # karta po każdej odpowiedzi, Kamil raz, po ostatniej
    assert pytania.odpowiedz(a.id, 2, "x", KTO_ANIA).tekst == "Na te pytania już odpowiedziano."
    assert pytania.odpowiedz("ffffffff", 0, "x", KTO_ANIA).ok is False


def test_polecenie_wznowienia_i_wspolny_model_karty():
    a = pytania.zapisz(pytania.sprawdz(DWA), KTO_ANIA, KTO_ANIA)
    a.zadanie, a.odpowiedzi = "Zestawienie faktur", ["Cały rok"]
    s = a.slownik()
    assert s["biezace"] == 1 and s["stale"] == ["Nie wiem", "Zdecyduj sam"]
    assert s["pytania"][0] == {
        "tekst": "Za jaki okres zestawienie?",
        "opcje": ["Listopad", "Cały rok"],
        "odpowiedz": "Cały rok",
    }
    assert s["pytania"][1]["odpowiedz"] is None
    a.odpowiedzi.append(pytania.ZDECYDUJ)
    t = pytania.polecenie_wznowienia(a)
    assert t.startswith(pytania.NAGLOWEK)
    assert "- Za jaki okres zestawienie? → Cały rok" in t and "- W jakim pliku? → Zdecyduj sam" in t
    assert "„Nie wiem”" in t and "„Zdecyduj sam” znaczy, że wybierasz sam" in t
    assert pytania.zadanie_z(t) == "Zestawienie faktur" and pytania.zadanie_z("Zrób X") == "Zrób X"


# --- narzędzia Kamila -------------------------------------------------------------------------------------------------
@pytest.fixture
def praca():
    migruj()
    wyslane: list[str] = []
    token, p = narzedzia.otworz(
        Gdzie("wlasciciel", f"slack:{ZESPOL}", autor=ANIA),
        kto=KTO_ANIA,
        miejsce=Miejsce("slack", ZESPOL, "D1", WATEK),
        postep=wyslane.append,
    )
    yield p, wyslane
    narzedzia.zamknij(token)


def test_postep_idzie_do_watku_bez_konczenia_pracy(praca):
    p, wyslane = praca
    tekst, blad = narzedzia.wywolaj(p, "postep", {"tekst": "Zrobione: zebrałem dane z 3 arkuszy. Teraz: robię wykres."})
    assert not blad and "Pracuj dalej" in tekst
    narzedzia.wywolaj(p, "postep", {"tekst": "Zrobione: zebrałem dane z 3 arkuszy. Teraz: robię wykres."})  # powtórka
    assert wyslane == ["Zrobione: zebrałem dane z 3 arkuszy. Teraz: robię wykres."]
    tekst, blad = narzedzia.wywolaj(p, "postep", {"tekst": "Etap 2"})
    assert not blad and tekst.startswith("Nie wysłane") and len(wyslane) == 1  # bez zasypywania wątku
    for i in range(30):  # odstęp minął: kolejne idą, także po dwudziestu
        p.postep_kiedy -= narzedzia.ODSTEP_POSTEPU_S
        narzedzia.wywolaj(p, "postep", {"tekst": f"Etap {i + 3}"})
    assert len(wyslane) == 31
    assert narzedzia.wywolaj(p, "postep", {"tekst": " "})[1] is True


def test_pytania_zadaj_raz_na_zlecenie(praca):
    p, _ = praca
    zle, blad = narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": [{"pytanie": "A?", "opcje": ["tylko jedna"]}]})
    assert blad is True and "2–4 różne" in zle and p.pytania == []  # model poprawia wywołanie
    tekst, blad = narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": DWA})
    assert not blad and "Najpierw zrób wszystko, co od odpowiedzi nie zależy" in tekst
    assert len(p.pytania) == 1 and pytania.ankieta(p.pytania[0]).kto == KTO_ANIA
    assert narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": DWA})[1] is True  # jedna karta na zlecenie


def test_karta_z_pytaniem_nie_gubi_wynikow_pomocnikow(praca):
    p, _ = praca
    p.pomocnicy = pomocnicy.Zespol(lambda pm: setattr(pm, "wynik", "cennik gotowy"))
    zlec = {"czesci": [{"tytul": "Cennik", "polecenie": "zbierz ceny"}]}
    assert not narzedzia.wywolaj(p, "pomocnicy_zlec", zlec)[1]
    tekst, blad = narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": DWA})
    assert blad and "1 „Cennik”" in tekst and "pomocnicy_wynik" in tekst and p.pytania == []
    assert "cennik gotowy" in narzedzia.wywolaj(p, "pomocnicy_wynik", {})[0]
    assert not narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": DWA})[1]
    tekst, blad = narzedzia.wywolaj(p, "pomocnicy_zlec", zlec)  # po karcie nikt by ich nie odebrał
    assert blad and "po odpowiedzi" in tekst and len(p.pomocnicy.lista) == 1


def test_postep_i_pytania_tylko_w_zleceniach_z_komunikatora():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "aplikacja"))
    try:
        assert narzedzia.wywolaj(p, "postep", {"tekst": "x"})[1] is True
        assert narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": DWA})[1] is True
    finally:
        narzedzia.zamknij(token)
    wyslane: list[str] = []
    kto = "teams:tenant-1:29:ania"
    token, p = narzedzia.otworz(
        Gdzie("wlasciciel", "teams:tenant-1", autor="29:ania"),
        kto=kto,
        miejsce=Miejsce("teams", "tenant-1", "19:ogolny@thread.tacv2", "1700000000001"),
        postep=wyslane.append,
    )
    try:
        assert narzedzia.wywolaj(p, "postep", {"tekst": "Arkusz gotowy."})[1] is False
        assert wyslane == ["Arkusz gotowy."]
        tekst, blad = narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": DWA})
        assert not blad and pytania.ankieta(p.pytania[0]).kto == kto
    finally:
        narzedzia.zamknij(token)


# --- karta w Slacku ---------------------------------------------------------------------------------------------------
class SlackZPytaniami(Slack):
    """Kamil, który w pierwszym zleceniu raportuje postęp i pyta, a po odpowiedziach kończy."""

    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        if len(self.zlecenia) == 1:
            z.postep("Zrobione: zebrałem dane z 3 arkuszy. Teraz: sprawdzam okres.")
            a = pytania.zapisz(pytania.sprawdz(DWA), KTO_ANIA, KTO_ANIA)
            return Odpowiedz("Mam dwa pytania, zanim skończę.", pytania=(a.id,))
        return Odpowiedz("Zestawienie gotowe.")

    def odpowiedz(self, a: pytania.Ankieta, tekst: str, kto: str = ANIA, wpisana: bool = False) -> None:
        if wpisana:
            akcja = {"action_id": kanal_slacka.AKCJA_PYTANIE_TEKST, "block_id": f"kamil_pytania_tekst_{a.id}_{a.nr}"}
            akcja |= {"type": "plain_text_input", "value": tekst}
        else:
            (b,) = [b for b in przyciski(bloki(self.karta())) if b["text"]["text"] == tekst]
            akcja = {"action_id": b["action_id"], "block_id": f"kamil_pytania_{a.id}_{a.nr}", "value": b["value"]}
        self.interakcja(
            {
                "type": "block_actions",
                "team": {"id": ZESPOL},
                "user": {"id": kto, "team_id": ZESPOL},
                "container": {"type": "message", "channel_id": "D1", "message_ts": a.wiadomosc, "thread_ts": WATEK},
                "channel": {"id": "D1"},
                "message": {"ts": a.wiadomosc, "thread_ts": WATEK},
                "actions": [akcja],
            }
        )

    def karta(self) -> dict:
        zmiany = self.zmiany_karty()
        return zmiany[-1] if zmiany else self.atrapa.wyslane()[-1]

    def zmiany_karty(self) -> list[dict]:
        stany = tuple(kanal_slacka.STANY_POSTEPU.values())
        return [
            z for z in self.wywolania("chat.update") if not any(st in json.dumps(z, ensure_ascii=False) for st in stany)
        ]


@pytest.fixture
def slack(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-test")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaSlacka()
    s = SlackZPytaniami(atrapa)
    s.app = utworz_bota(
        config.ustawienia(),
        wykonawca=s.wykonawca,
        uruchom=lambda f: f(),
        client=WebClient(token="xoxb-test", base_url=atrapa.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    yield s
    atrapa.shutdown()
    atrapa.server_close()


def test_postep_pytania_po_kolei_i_kamil_konczy(slack):
    slack.wyslij("zrób zestawienie faktur")
    postep, odpowiedz, karta = slack.atrapa.wyslane()
    # Żywa wiadomość „Kamil pracuje…”: zdanie Kamila, a przed wynikiem stan zmienia się w miejscu.
    assert (
        postep["text"] == "Zrobione: zebrałem dane z 3 arkuszy. Teraz: sprawdzam okres."
        and postep["thread_ts"] == WATEK
    )
    assert "Kamil pracuje" in json.dumps(bloki(postep), ensure_ascii=False)
    (zamkniety,) = slack.wywolania("chat.update")
    assert "Czekam na Twoje odpowiedzi" in json.dumps(bloki(zamkniety), ensure_ascii=False)
    assert odpowiedz["text"] == "Mam dwa pytania, zanim skończę."
    assert karta["thread_ts"] == WATEK and karta["text"] == "Kamil pyta: Za jaki okres zestawienie?"
    b = bloki(karta)
    tekst = json.dumps(b, ensure_ascii=False)
    assert "Pytanie 1 z 2" in tekst and "*Za jaki okres zestawienie?*" in tekst
    assert [p["text"]["text"] for p in przyciski(b)] == ["Listopad", "Cały rok", "Nie wiem", "Zdecyduj sam"]
    (pole,) = [x for x in b if x["type"] == "input"]
    assert pole["dispatch_action"] is True and pole["element"]["action_id"] == kanal_slacka.AKCJA_PYTANIE_TEKST

    a = pytania.ankieta(json.loads(przyciski(b)[0]["value"])["a"])
    assert a.wiadomosc and a.wiadomosc.startswith("9000.")  # zapamiętana karta, do zmiany po odpowiedzi
    slack.odpowiedz(a, "Nie wiem", kto=BARTEK)  # nie ta osoba: tylko uprzejma informacja
    assert a.odpowiedzi == [] and slack.wywolania("chat.postEphemeral")[0]["user"] == BARTEK

    slack.odpowiedz(a, "Nie wiem")
    (zmiana,) = slack.zmiany_karty()
    assert zmiana["ts"] == a.wiadomosc and zmiana["text"] == "Kamil pyta: W jakim pliku?"
    tekst = json.dumps(bloki(zmiana), ensure_ascii=False)
    assert "Pytanie 2 z 2" in tekst and "*Nie wiem*" in tekst
    assert [p["text"]["text"] for p in przyciski(bloki(zmiana))] == [
        "Excel",
        "PDF",
        "Arkusz Google",
        "Nie wiem",
        "Zdecyduj sam",
    ]
    assert len(slack.zlecenia) == 1  # Kamil czeka na komplet

    slack.odpowiedz(a, "Excel, osobny arkusz na każdy miesiąc", wpisana=True)
    koniec = slack.zmiany_karty()[-1]
    assert przyciski(bloki(koniec)) == [] and "Dzięki, mam odpowiedzi" in json.dumps(bloki(koniec), ensure_ascii=False)
    assert len(slack.zlecenia) == 2
    dalej = slack.zlecenia[1]
    assert dalej.tekst.startswith(pytania.NAGLOWEK) and "→ Excel, osobny arkusz na każdy miesiąc" in dalej.tekst
    assert pytania.zadanie_z(dalej.tekst) == "zrób zestawienie faktur"
    assert slack.atrapa.wyslane()[-1]["text"] == "Zestawienie gotowe."


def test_odczyt_klikniecia():
    przycisk = {
        "actions": [{"action_id": "kamil_pytanie_2", "value": json.dumps({"a": "abcd0123", "n": 1, "o": "Nie wiem"})}]
    }
    assert kanal_slacka.odpowiedz_z_klikniecia(przycisk) == ("abcd0123", 1, "Nie wiem")
    pole = {
        "actions": [
            {"action_id": kanal_slacka.AKCJA_PYTANIE_TEKST, "block_id": "kamil_pytania_tekst_abcd0123_0", "value": "Q4"}
        ]
    }
    assert kanal_slacka.odpowiedz_z_klikniecia(pole) == ("abcd0123", 0, "Q4")
    assert kanal_slacka.odpowiedz_z_klikniecia({"actions": [{"action_id": "kamil_pytanie_0", "value": "zle"}]}) is None


# --- odpowiedź zwykłą wiadomością w wątku ------------------------------------------------------------------------------
def test_wiadomosc_zlecajacego_zamyka_karte_i_idzie_do_kamila_doslownie():
    m = Miejsce("slack", ZESPOL, "C1", "7.7")
    wznowione = []
    a = pytania.zapisz(pytania.sprawdz(DWA), KTO_ANIA, KTO_ANIA)
    pytania.przypisz(a.id, miejsce=m, zadanie="zrób zestawienie", wznow=wznowione.append, odswiez=None)
    pytania.odpowiedz(a.id, 0, "Listopad", KTO_ANIA)
    # Inna osoba albo inny wątek: karta czeka dalej.
    assert pytania.odpowiedz_wiadomoscia(m, f"slack:{ZESPOL}:{BARTEK}", "Excel") is None
    assert pytania.odpowiedz_wiadomoscia(Miejsce("slack", ZESPOL, "C1", "8.8"), KTO_ANIA, "Excel") is None
    assert a.stan == pytania.CZEKA and wznowione == []
    assert pytania.odpowiedz_wiadomoscia(m, KTO_ANIA, "Excel, i dodaj jeszcze grudzień") is a
    assert a.stan == pytania.GOTOWE and a.odpowiedzi == ["Listopad", pytania.W_WIADOMOSCI] and wznowione == [a]
    polecenie = pytania.polecenie_wznowienia(a)
    assert "→ Listopad" in polecenie and pytania.NAPISAL in polecenie
    assert "„Excel, i dodaj jeszcze grudzień”" in polecenie and pytania.zadanie_z(polecenie) == "zrób zestawienie"
    assert pytania.odpowiedz_wiadomoscia(m, KTO_ANIA, "jeszcze raz") is None  # raz


def test_samo_stop_nie_odpowiada_na_karte():
    from openkamil.rozmowa import Rozmowa
    from openkamil.rozmowa.model import Rodzaj, Zdarzenie

    m = Miejsce("slack", ZESPOL, "C1", "9.9")
    a = pytania.zapisz(pytania.sprawdz(DWA), KTO_ANIA, KTO_ANIA)
    pytania.przypisz(a.id, miejsce=m, zadanie="z", wznow=lambda _: None, odswiez=None)
    z = Zdarzenie("slack", ZESPOL, "C1", "9.9", Rodzaj.WIADOMOSC, "9.95", autor=ANIA, tekst="stop")
    assert Rozmowa(kanal=None)._na_karte_pytan(z, "stop") is False and a.stan == pytania.CZEKA
    assert Rozmowa(kanal=None)._na_karte_pytan(z, "Listopad, Excel") is True and a.stan == pytania.GOTOWE


def test_wiadomosc_w_watku_zamiast_klikniecia_konczy_to_samo_zadanie(slack):
    slack.wyslij("zrób zestawienie faktur")
    karta = slack.atrapa.wyslane()[-1]
    a = pytania.ankieta(json.loads(przyciski(bloki(karta))[0]["value"])["a"])
    slack.odpowiedz(a, "Nie wiem")
    # Wiadomość prywatna obok to osobne zlecenie, a karta czeka dalej. Odpowiedź w wątku karty kończy zadanie.
    slack.wyslij("policz mi VAT od 1200 zł", ts="1.4")
    assert a.stan == pytania.CZEKA and slack.zlecenia.pop().tekst == "policz mi VAT od 1200 zł"
    slack.wyslij("Listopad, a plik w Excelu", ts="1.5", watek=a.miejsce.watek)
    assert a.stan == pytania.GOTOWE and len(slack.zlecenia) == 2
    dalej = slack.zlecenia[1]
    assert "„Listopad, a plik w Excelu”" in dalej.tekst and pytania.zadanie_z(dalej.tekst) == "zrób zestawienie faktur"
    assert przyciski(bloki(slack.zmiany_karty()[-1])) == []
    assert slack.atrapa.wyslane()[-1]["text"] == "Zestawienie gotowe."


@pytest.mark.parametrize(
    ("napisal", "opcje", "widac"),
    [
        ("tak", ("Tak, na listę Awarie", "Nie, tylko dla mnie"), "Tak, na listę Awarie"),
        ("no thanks", ("Yes, on the list", "No, just for me"), "No, just for me"),
        ("tak", ("Tak, dziś", "Tak, jutro"), None),  # nie wiadomo które
        ("tak", ("Poniedziałek", "Wtorek"), None),
        ("tak, ale jutro", ("Tak", "Nie"), None),
        *((t, ("Tak, wyślij ofertę", "Nie, jeszcze nie"), None) for t in ("popraw", "zmień", "Popraw to, proszę")),
        *((t, ("Yes, send the offer", "No, not yet"), None) for t in ("change it", "fix it please", "update")),
        *((t, ("Tak, wyślij ofertę", "Nie"), "Tak, wyślij ofertę") for t in ("tak", "tak, popraw", "ok", "go ahead")),
        ("popraw", ("Tak, popraw", "Nie, zostaw"), "Tak, popraw"),
        ("popraw", ("Tak, wyślij i popraw", "Nie"), None),  # zgoda tylko na część
        ("fix it", ("Yes, please fix it", "No"), "Yes, please fix it"),
        ("change it", ("Yes, don't change it", "No"), None),
        ("popraw", ("Tak", "Nie"), None),
    ],
)
def test_wpisane_tak_wskazuje_odpowiedz_ktora_sie_od_niego_zaczyna(napisal, opcje, widac):
    a = pytania.Ankieta("a", (pytania.Pytanie("Zapisać?", opcje),), "k", "o", 0.0)
    a.odpowiedzi, a.napisal = [pytania.W_WIADOMOSCI], napisal
    tekst = pytania.polecenie_wznowienia(a)
    assert f"- Zapisać? → {widac or pytania.W_WIADOMOSCI}\n" in tekst and f"„{napisal}”" in tekst
    assert pytania.slowa_czlowieka(a, "zrób to") == f"{napisal}\nzrób to"
