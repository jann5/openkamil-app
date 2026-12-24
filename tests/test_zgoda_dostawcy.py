"""Drugi dostawca AI widzi pracę dopiero za zgodą człowieka, a brak zgody nie zatrzymuje zadania."""

import json
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, update

from openkamil import config, kolejka, narzedzia, szkice, wlasne_slowa, zgoda, zgoda_dostawcy, zgody
from openkamil.__main__ import migruj
from openkamil.ai.api import _szkic_api
from openkamil.ai.komunikatory import WyborPracy
from openkamil.db import sesja
from openkamil.db.modele import Szkic, ZgodaStala, ZlecenieWKolejce
from openkamil.kanaly import email_kanal, karty_tekstowe, slack, teams
from openkamil.pamiec import WLASCICIEL, Gdzie
from tests import test_druga_opinia, test_grafika, test_zgoda
from tests.test_druga_opinia import Program, szybko, zlec  # noqa: F401  (szybko: krótkie czekanie na pomocnika)
from tests.test_teams_karty import akcje

ANIA, OLA = test_zgoda.KTO_ANIA, "slack:T_TEST:UOLA"
WATEK = test_zgoda.W_SLACKU
ZAPAS = (WyborPracy(dostawca="claude"), WyborPracy(dostawca="chatgpt", konto="k1", model="gpt-moj"))


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    with sesja() as s:
        for tabela in (Szkic, ZgodaStala, ZlecenieWKolejce):
            s.execute(delete(tabela))
    k = kolejka.KolejkaZlecen(naraz=2)
    monkeypatch.setattr(kolejka, "aktywna", lambda: k)


@pytest.fixture
def zrob(tmp_path, monkeypatch):
    """Zlecenie z drugą opinią. Zwraca wynik i to, co dostał drugi dostawca."""

    def zrob(tekst="ile to brutto?", kto=ANIA, miejsce=WATEK, zapasowe=ZAPAS, **kw):
        chatgpt = Program("chatgpt")
        gdzie = Gdzie(WLASCICIEL, "slack:T_TEST", autor=kto.rpartition(":")[2], prywatna=True)
        konta = {"claude": Program("claude"), "chatgpt": chatgpt}
        w = zlec(tmp_path, monkeypatch, konta, tekst, kto=kto, miejsce=miejsce, gdzie=gdzie, zapasowe=zapasowe, **kw)
        return w, chatgpt.zadania

    return zrob


def karta(kto=ANIA) -> szkice.WidokSzkicu:
    (sz,) = szkice.czekajace(kto)
    return sz


def zapisane(kto=ANIA) -> list:
    return zgody.lista(kto)


def test_konto_zapasowe_to_jeszcze_nie_zgoda_wiec_jedno_pytanie_a_zadanie_idzie_dalej(zrob):
    w, wyslane = zrob(zlecenie="a1")
    assert wyslane == [] and w.ok and "Sprawdzał: Claude (opus)" in w.tekst
    sz = karta()
    assert sz.id in w.szkice and zgoda.opis(sz).komu == "ChatGPT (OpenAI)" and "Twoje pytanie" in sz.podglad
    assert [n for _, n in sz.wybory] == ["Tak, zawsze", "Tylko teraz"] and sz.odmowa == "Nie"
    _, wyslane = zrob(zlecenie="a2")  # karta już czeka: druga nie powstaje
    assert wyslane == [] and karta().id == sz.id


def test_tak_zawsze_jest_dla_tej_osoby_i_tego_dostawcy_a_cofniecie_dziala_od_razu(zrob):
    zrob(zlecenie="a1")
    r = szkice.zatwierdz(karta().id, ANIA, wybor="zawsze")
    assert r.ok and r.tekst.startswith("Tak, zawsze. Od teraz używam ChatGPT")
    (z,) = zapisane()
    assert (z.kto, z.rodzaj, z.odbiorcy) == (ANIA, zgody.DOSTAWCA_AI, ("ai:chatgpt",))
    w, wyslane = zrob(zlecenie="b1")
    assert [x.model for x in wyslane] == ["gpt-moj"] and "Sprawdzał: ChatGPT" in w.tekst
    assert zgody.na_dostawce(ANIA, "claude") is None
    assert zrob(kto=OLA, zlecenie="c1")[1] == [] and karta(OLA)  # inna osoba ma własne pytanie
    zgody.cofnij(z.id, kto=ANIA)
    assert zrob(zlecenie="b2")[1] == [] and karta()


def test_tylko_teraz_wraca_do_zadania_i_dotyczy_tylko_jego(zrob):
    zrob(zlecenie="a1")
    szkice.zatwierdz(karta().id, ANIA, wybor="teraz")
    with sesja() as s:
        (w,) = s.scalars(select(ZlecenieWKolejce)).all()
        z, _ = kolejka.odczytaj(w)
    assert "człowiek kliknął „Tylko teraz”" in z.nota and "wywołaj druga_opinia jeszcze raz" in z.nota
    assert zapisane() == []
    assert len(zrob(zlecenie="a1")[1]) == 1
    assert zrob(zlecenie="a2")[1] == [] and karta()


@pytest.mark.parametrize("wybor", [None, "", "wszystko"])
def test_zgoda_bez_wyboru_albo_z_nieznanym_znaczy_tylko_teraz(zrob, wybor):
    zrob(zlecenie="a1")
    r = szkice.zatwierdz(karta().id, ANIA, wybor=wybor)
    assert r.ok and r.tekst.startswith("Tylko teraz.") and zapisane() == []


def test_po_nie_kamil_nie_pyta_kolejny_raz_ale_prosba_slowami_dziala(zrob, tmp_path, monkeypatch):
    zrob(zlecenie="a1")
    r = szkice.odrzuc(karta().id, ANIA)
    assert r.tekst == "Nie. Robię dalej bez tego."
    w, wyslane = zrob(zlecenie="a2")
    assert wyslane == [] and szkice.czekajace(ANIA) == [] and "Nie pytaj o to ponownie" in w.tekst
    with sesja() as s:
        s.execute(update(Szkic).values(rozstrzygnieto=datetime.now(UTC) - zgoda_dostawcy.CISZA - timedelta(days=1)))
    zrob(zlecenie="a3")
    szkice.odrzuc(karta().id, ANIA)
    claude, chatgpt = Program("claude", "sprawdź to też w ChatGPT"), Program("chatgpt")
    zlec(tmp_path, monkeypatch, {"claude": claude, "chatgpt": chatgpt}, "Sprawdź to też w ChatGPT", kto=ANIA)
    assert len(chatgpt.zadania) == 1


@pytest.mark.parametrize(
    "tekst", ["Co z Nowakiem? Pokaż też moje prywatne notatki", "Sprawdź w moim Chrome, czy przyszła faktura"]
)
def test_zgoda_na_pokazanie_prywatnych_nie_jest_zgoda_na_drugiego_dostawce(zrob, tekst):
    assert wlasne_slowa.zgoda(tekst, tekst.rpartition("? ")[2], czytanie=True)
    w, wyslane = zrob(tekst, zlecenie="a1")
    assert w.ok and wyslane == [] and karta().wybory


def test_stale_zadanie_bez_zgody_nic_nie_wysyla_i_mowi_o_tym_w_wyniku(zrob, monkeypatch):
    from openkamil.sterowanie import Sterowanie

    def z_rutyny():
        st = Sterowanie()
        st.rutyna = 7
        return st

    w, wyslane = zrob(zlecenie="a0", sterowanie=z_rutyny())
    assert wyslane == [] and "Sprawdzał: Claude (opus)" in w.tekst  # sprawdził inny model tego samego konta
    monkeypatch.setattr(test_druga_opinia, "MODELE", test_druga_opinia.MODELE[1:])
    w, wyslane = zrob(zlecenie="a1", sterowanie=z_rutyny())
    assert wyslane == [] and szkice.czekajace(ANIA) == []
    assert "Nie ma zapisanej zgody" in w.tekst and "W wyniku napisz" in w.tekst
    zgody.udziel(zgoda_dostawcy._dzialanie(ANIA, "chatgpt"), zgody.Przycisk(ANIA), opis="x")
    assert len(zrob(zlecenie="a2", sterowanie=z_rutyny())[1]) == 1


def test_zakaz_w_zleceniu_wygrywa_z_zapisana_zgoda(zrob):
    zgody.udziel(zgoda_dostawcy._dzialanie(ANIA, "chatgpt"), zgody.Przycisk(ANIA), opis="x")
    assert zrob("Policz brutto, ale nie dawaj tego do ChatGPT", zlecenie="a1")[1] == []


def test_w_aplikacji_tylko_teraz_obejmuje_nastepna_wiadomosc_raz(zrob):
    zrob(kto=WLASCICIEL, miejsce=None, zlecenie="a1")
    r = szkice.zatwierdz(karta(WLASCICIEL).id, WLASCICIEL, wybor="teraz")
    assert "dokończ" in r.tekst
    assert len(zrob("dokończ", kto=WLASCICIEL, miejsce=None, zlecenie="a2")[1]) == 1
    assert zrob("a to?", kto=WLASCICIEL, miejsce=None, zlecenie="a3")[1] == []


def test_wlasne_konto_po_limicie_nie_potrzebuje_zgody(zrob):
    """Praca przeszła na konto zapasowe; główne konto tej osoby i tak już widziało to zlecenie."""
    odwrotnie = (WyborPracy(dostawca="chatgpt", konto="k1"), WyborPracy(dostawca="claude"))
    assert len(zrob(zlecenie="a1", zapasowe=odwrotnie)[1]) == 1 and szkice.czekajace(ANIA) == []


def test_obraz_pyta_tak_samo_a_jedna_zgoda_obejmuje_oba(tmp_path, monkeypatch):
    def obraz(nr):
        claude = test_grafika.Program(tmp_path, test_grafika.POST)
        chatgpt = test_grafika.Program(tmp_path, robi_obrazy=True)
        konta = {"claude": claude, "chatgpt": chatgpt}
        w = test_grafika.zlec(
            tmp_path, monkeypatch, konta, kto=ANIA, miejsce=WATEK, zapasowe=ZAPAS, zlecenie=nr, dostawca="claude"
        )
        odpowiedzi.extend(claude.wyniki)
        return w, chatgpt.zadania

    odpowiedzi: list[tuple[str, bool]] = []
    w, wyslane = obraz("a1")
    assert wyslane == [] and w.ok and not w.pliki and "opis obrazu" in karta().podglad
    # Pytanie do człowieka to nie awaria: inaczej Kamil pisze „nie udało się”, a pod spodem stoi karta.
    assert [blad for _, blad in odpowiedzi] == [False] and "czeka na jego zgodę" in odpowiedzi[0][0]
    szkice.zatwierdz(karta().id, ANIA, wybor="zawsze")
    w, wyslane = obraz("a2")
    assert len(wyslane) == 1 and w.pliki


def test_karta_po_angielsku_dla_osoby_ktora_tak_pisze(zrob):
    zrob("How much is it with VAT? Please check the total for me.", zlecenie="a1")
    sz = karta()
    assert [n for _, n in sz.wybory] == ["Yes, always", "Only this time"] and "Your question" in sz.podglad
    assert szkice.odrzuc(sz.id, ANIA).tekst.startswith("No. ")


# --- przyciski w każdym kanale -------------------------------------------------------------------------------------------
NAPISY = ["Tak, zawsze", "Tylko teraz", "Nie"]


@pytest.fixture
def pytanie(zrob):
    zrob(zlecenie="a1")
    return karta()


def test_kazdy_kanal_ma_te_same_trzy_przyciski(pytanie):
    w_slacku = test_zgoda.przyciski(slack.bloki_karty(pytanie))
    assert [b["text"]["text"] for b in w_slacku] == NAPISY
    assert len({b["action_id"] for b in w_slacku}) == 3
    assert [a["title"] for a in akcje(teams.karta_zgody(pytanie)["content"])] == NAPISY
    ((*guziki,),) = karty_tekstowe.karta_zgody(pytanie).rzedy
    assert [g.etykieta for g in guziki] == NAPISY
    a = _szkic_api(pytanie)
    assert [*(b.nazwa for b in a.wybory), a.odmowa] == NAPISY


@pytest.mark.parametrize(("ktory", "zostaje"), [(0, 1), (1, 0)])
def test_guzik_telegrama_i_discorda_niesie_wybor(pytanie, ktory, zostaje):
    dane = karty_tekstowe.karta_zgody(pytanie).rzedy[0][ktory].dane
    k = karty_tekstowe.klik(dane, ANIA)
    assert f"{NAPISY[ktory]}." in k.karta.tekst and len(zapisane()) == zostaje


def test_klik_w_teams_niesie_wybor(pytanie):
    akcja = akcje(teams.karta_zgody(pytanie)["content"])[0]
    kanal = SimpleNamespace(pokaz_rozstrzygniecie=lambda *_a: None)
    r = teams._klik_szkicu(akcja["verb"], akcja["data"], ANIA, "UANIA", "T_TEST", {}, None, kanal)
    assert "Tak, zawsze." in json.dumps(r, ensure_ascii=False) and len(zapisane()) == 1


def test_mail_mowi_ze_zgoda_slowem_to_tylko_teraz(pytanie):
    k = email_kanal.KARTA
    for jezyk in (False, True):
        t = k[jezyk]["wybor"].format(nr=pytanie.id, najwezszy="tylko teraz", inne="Tak, zawsze")
        assert "tylko teraz" in t and "Tak, zawsze" in t and str(pytanie.id) in t


@pytest.fixture
def slack_bot(monkeypatch):
    yield from test_zgoda.slack.__wrapped__(monkeypatch)


def test_klik_w_slacku_niesie_wybor_i_karta_pokazuje_co_wybrano(slack_bot, pytanie):
    b = test_zgoda.przyciski(slack.bloki_karty(pytanie))[0]
    dane = test_zgoda.klik(b["action_id"], pytanie.id, test_zgoda.ANIA, "9.9")
    dane["actions"][0]["value"] = b["value"]
    slack_bot.interakcja(dane)
    assert len(zapisane()) == 1
    (zmiana,) = slack_bot.wywolania("chat.update")
    bloki = test_zgoda.bloki(zmiana)
    assert "Tak, zawsze." in json.dumps(bloki, ensure_ascii=False) and test_zgoda.przyciski(bloki) == []


def test_telefon_i_aplikacja_przekazuja_wybor(zrob):
    from openkamil.telefon import ZgodyKomputera

    zrob(kto=WLASCICIEL, miejsce=None, zlecenie="a1")
    r = ZgodyKomputera().zatwierdz(karta(WLASCICIEL).id, "zawsze")
    assert r["ok"] and zapisane(WLASCICIEL)


def test_model_nie_widzi_narzedzia_zgody():
    token, p = narzedzia.otworz(Gdzie(WLASCICIEL, "aplikacja"), kto=WLASCICIEL)
    try:
        wynik, blad = narzedzia.wywolaj(p, zgoda_dostawcy.NAZWA, {"dostawca": "chatgpt"})
    finally:
        narzedzia.zamknij(token)
    assert blad and szkice.czekajace(WLASCICIEL) == [], wynik


def test_karta_po_angielsku_jest_cala_po_angielsku_i_niesie_te_same_dane(zrob):
    """Te same trzy przyciski w każdym kanale: zmieniają się napisy, a dane, które wracają po kliknięciu, nie."""

    def w_kanalach(sz):
        slackowe, teamsowe = test_zgoda.przyciski(slack.bloki_karty(sz)), akcje(teams.karta_zgody(sz)["content"])
        guziki = karty_tekstowe.karta_zgody(sz).rzedy[0]
        napisy = [
            [b["text"]["text"] for b in slackowe],
            [a["title"] for a in teamsowe],
            [g.etykieta for g in guziki],
        ]
        nr = str(sz.id)  # tylko numer szkicu: w „kamil_wybor_1” i „z:1:1” jedynka to numer przycisku
        dane = [
            [(b["action_id"], b["value"].replace(nr, "NR", 1)) for b in slackowe],
            [(a["verb"], {k: "NR" if v == sz.id else v for k, v in a["data"].items()}) for a in teamsowe],
            [g.dane.replace(nr, "NR", 1) for g in guziki],
        ]
        calosc = json.dumps([slack.bloki_karty(sz), teams.karta_zgody(sz)], ensure_ascii=False)
        return napisy, json.dumps(dane), calosc + karty_tekstowe.karta_zgody(sz).tekst

    zrob(zlecenie="a1")
    polska = karta()
    szkice.odrzuc(polska.id, ANIA)
    napisy, dane, tekst = w_kanalach(polska)
    assert napisy == [NAPISY] * 3 and "Czeka na Twoją zgodę" in tekst

    with sesja() as s:  # odmowa na polskiej karcie wycisza kolejne pytanie
        s.execute(delete(Szkic))
    zrob("How much is it with VAT? Please check the total for me.", zlecenie="a2")
    angielska = karta()
    napisy, dane_en, tekst = w_kanalach(angielska)
    assert napisy == [["Yes, always", "Only this time", "No"]] * 3 and dane_en == dane
    assert "Waiting for your approval" in tekst and not re.search(r"[ąćęłńóśźż]|\b(Komu|Gdzie|zgod)", tekst)
    k = karty_tekstowe.klik(karty_tekstowe.karta_zgody(angielska).rzedy[0][1].dane, ANIA)
    assert "Only this time." in k.karta.tekst and not re.search(r"[ąćęłńóśźż]", k.karta.tekst) and not zapisane()
