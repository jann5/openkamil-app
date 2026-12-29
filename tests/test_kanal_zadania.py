"""Zgoda i zadanie na później sprawdzają kanał Slacka, zanim coś zapiszą. Slacka udaje lokalny serwer (atrapa)."""

import pytest

from openkamil import kanal_zadania, narzedzia, rutyny, szkice, zakres
from openkamil.kanaly import slack_kanal, slack_wpis
from openkamil.rozmowa.model import Miejsce

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_slack_poprawki import KTO_ANIA, bez_nazw_kanalow, bot, praca_w_slacku, slack_zespolu  # noqa: F401

SOCIAL, EKIPA_BIURO, ZARZAD, PLACE = "C0SOCIAL1", "C0EKIPA01", "C0ZARZAD1", "C0PLACE01"
KANALY = [
    {"id": SOCIAL, "name": "social", "is_member": True},
    {"id": EKIPA_BIURO, "name": "ekipa-biuro", "is_member": False},
    {"id": ZARZAD, "name": "ekipa-zarzad", "is_member": True, "is_private": True, "osoby": [BARTEK]},
    {"id": PLACE, "name": "ekipa-place", "is_member": True, "is_private": True, "osoby": [ANIA]},
]
CO_PONIEDZIALEK = "w każdy poniedziałek o 6:45 wrzucaj na kanał ekipa, kto gdzie pracuje"


@pytest.fixture
def slack(bot):  # noqa: F811
    slack_zespolu(bot)
    bot.atrapa.kanaly = [dict(k) for k in KANALY]
    return bot.atrapa


@pytest.fixture(autouse=True)
def od_razu_swieze(monkeypatch):
    monkeypatch.setattr(slack_kanal, "SWIEZE_S", -1)


def zgoda(slowa: str, *komu: str, **kw) -> tuple[str, bool, list]:
    p = praca_w_slacku(slowa=(slowa,), **kw)
    a = {"cytat": slowa, "dzialania": ["slack_napisz"], "komu": list(komu)}
    wynik, blad = narzedzia.wywolaj(p, "zadanie_zgoda", a)
    return wynik, blad, zakres.lista(p)


def zadanie(slowa: str, tresc: str) -> tuple[str, bool]:
    return narzedzia.wywolaj(praca_w_slacku(slowa=(slowa,)), "rutyna_zaloz", {"tresc": tresc, "nazwa": "plan"})


# --- zgoda ------------------------------------------------------------------------------------------------------------
def test_zgody_na_kanal_ktorego_nie_ma_nie_zapisuje_i_podaje_podobne(slack):
    wynik, blad, zgody = zgoda(CO_PONIEDZIALEK, "#ekipa")
    assert blad and zgody == [] and "Kanału #ekipa nie ma" in wynik and "nic nie zapisałem" in wynik
    podobne = wynik.split("Podobna nazwa: ")[1].split(".")[0]
    assert podobne == "#ekipa-place, #ekipa-biuro (bez Kamila)" and "#social" in wynik


def test_nazwa_zamknietego_kanalu_tylko_dla_tego_kto_na_nim_jest(slack):
    wynik, _, _ = zgoda(CO_PONIEDZIALEK, "#ekipa")
    assert "zarzad" not in wynik
    slack.bledy["users.conversations"] = "missing_scope"
    slack_kanal._wspolne.clear()
    wynik, _, _ = zgoda(CO_PONIEDZIALEK, "#ekipa")
    assert "zarzad" not in wynik and "place" not in wynik and "#ekipa-biuro" in wynik


def test_cudzy_zamkniety_kanal_wyglada_jak_nieistniejacy(slack):
    """Także podany numerem i przy szkicu wpisu: nie potwierdzamy ani nazwy, ani tego, że kanał jest."""
    wynik, blad, zgody = zgoda("wrzucaj na #ekipa-zarzad", "#ekipa-zarzad")
    assert blad and zgody == [] and "Kanału #ekipa-zarzad nie ma" in wynik and "Podobna nazwa: #ekipa-place" in wynik
    p = praca_w_slacku()
    for kanal in (ZARZAD, f"<#{ZARZAD}>"):
        wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": kanal, "tekst": "Hej"})
        assert blad and "zarzad" not in wynik and p.szkice == []


def test_kamila_nie_ma_na_kanale_wynik_mowi_co_zrobic(slack):
    wynik, blad, zgody = zgoda("wrzucaj na #ekipa-biuro", "#ekipa-biuro")
    assert blad and zgody == [] and "/invite @Kamil" in wynik


def test_po_dodaniu_kamila_zgoda_przechodzi_od_razu(slack):
    assert zgoda("wrzucaj na #ekipa-biuro", "#ekipa-biuro")[1]
    slack.kanaly[1]["is_member"] = True
    wynik, blad, zgody = zgoda("wrzucaj na #ekipa-biuro", "#ekipa-biuro")
    assert not blad and len(zgody) == 1 and "niesprawdzony" not in wynik


@pytest.mark.parametrize("komu", ["#social", "social", f"<#{SOCIAL}|social>"])
def test_kanal_ktory_jest_zapisuje_zgode_takze_bez_krzyzyka(slack, komu):
    wynik, blad, zgody = zgoda(f"ok to na {komu}", komu)
    assert not blad and len(zgody) == 1 and "Slacku:" not in wynik


@pytest.mark.parametrize(
    "slowa", ["ok", "ok, po angielsku", "tak, z #social", "tak, na #social", "ok to na #ekipa-place"]
)
def test_samo_ok_albo_inne_miejsce_nie_zapisuje_zgody_na_kanal(slack, slowa):
    assert zgoda(slowa, "#social")[2] == []


def test_slack_nie_odpowiada_zgoda_powstaje_a_osoba_wie_ze_niesprawdzone(slack):
    slack.bledy["conversations.list"] = "internal_error"
    wynik, blad, zgody = zgoda(CO_PONIEDZIALEK, "#ekipa")
    assert not blad and len(zgody) == 1 and "Kanał niesprawdzony: #ekipa" in wynik
    assert "Nie mogę teraz sprawdzić w Slacku: #ekipa" in wynik


def test_to_samo_po_angielsku(slack):
    slack.bledy["conversations.list"] = "internal_error"
    wynik, _, _ = zgoda("every Monday at 6:45 post the plan to #team", "#team")
    assert "I can’t check this in Slack right now: #team" in wynik and "Nie mogę teraz" not in wynik


def test_bez_dostepu_do_zamknietych_brak_na_liscie_to_nie_brak_kanalu(slack, monkeypatch):
    """Stara instalacja widzi tylko publiczne: #ekipa może być zamknięty, więc nie mówimy, że go nie ma."""
    slack_wpis._kanaly(slack_wpis.klient(ZESPOL))
    monkeypatch.setattr(slack_wpis, "lista_niepelna", lambda c: True)
    wynik, blad, zgody = zgoda(CO_PONIEDZIALEK, "#ekipa")
    assert not blad and len(zgody) == 1 and "niesprawdzony" in wynik


def test_gosc_nie_poznaje_innych_kanalow(slack):
    slack.osoby[ANIA] = {"id": ANIA, "is_restricted": True}
    wynik, blad, _ = zgoda(CO_PONIEDZIALEK, "#ekipa")
    assert blad and "#ekipa-place" in wynik and "#social" not in wynik and "biuro" not in wynik


# --- zadania na później -----------------------------------------------------------------------------------------------
def test_stalego_zadania_na_kanal_ktorego_nie_ma_nie_zaklada(slack):
    wynik, blad = zadanie(CO_PONIEDZIALEK, "Napisz na #ekipa, kto gdzie pracuje w tym tygodniu.")
    assert blad and "Kanału #ekipa nie ma" in wynik and "#ekipa-biuro" in wynik and rutyny.lista(KTO_ANIA) == []


def test_stale_zadanie_na_kanal_ktory_jest(slack):
    wynik, blad = zadanie(CO_PONIEDZIALEK, "Napisz na #social, kto gdzie pracuje. Zgłoszenie #12, kolor #ff8800.")
    assert not blad and "Założone stałe zadanie" in wynik and "niesprawdz" not in wynik


def test_stale_zadanie_niesprawdzone_gdy_slack_nie_odpowiada(slack):
    slack.bledy["conversations.list"] = "internal_error"
    wynik, blad = zadanie(CO_PONIEDZIALEK, "Napisz na #ekipa, kto gdzie pracuje.")
    assert not blad and "Nie mogę teraz sprawdzić w Slacku: #ekipa" in wynik.split("Odpowiedz osobie")[1]


def test_przypomnienie_z_zadaniem_i_zmiana_tresci_tez_sprawdzaja(slack):
    p = praca_w_slacku(slowa=("jutro o 9 wrzuć na ekipa plan dnia",))
    a = {"tekst": "plan dnia", "zadanie": "Wrzuć na #ekipa plan dnia."}
    wynik, blad = narzedzia.wywolaj(p, "przypomnienie_ustaw", a)
    assert blad and "Kanału #ekipa nie ma" in wynik
    assert not zadanie(CO_PONIEDZIALEK, "Napisz na #social, kto gdzie pracuje.")[1]
    slowa = "zmień to zadanie, niech pisze na ekipa"
    a = {"akcja": "zmien", "tresc": "Napisz na #ekipa, kto gdzie pracuje.", "prosba": slowa}
    wynik, blad = narzedzia.wywolaj(praca_w_slacku(slowa=(slowa,)), "rutyna_zmien", a)
    assert blad and "Kanału #ekipa nie ma" in wynik


def test_w_teamsach_i_bez_kanalu_w_tresci_nic_nie_pyta_slacka(slack):
    p = praca_w_slacku()
    assert kanal_zadania.w_tresci(p, "Podsumuj maile i wyślij mi raport") == kanal_zadania.Uwaga()
    p.miejsce = Miejsce("teams", ZESPOL, "19:x", "1")
    assert kanal_zadania.w_tresci(p, "Napisz na #ekipa") == kanal_zadania.Uwaga()
    assert slack.odczyty == []


@pytest.mark.parametrize(
    ("tekst", "kanaly"),
    [
        ("na #sprzedaż. Potem #hr-biuro, #a", ["#sprzedaż", "#hr-biuro", "#a"]),
        (f"<#{SOCIAL}|social> i #12", [f"<#{SOCIAL}|social>"]),
        ("strona.pl/#kontakt, strona.pl#oferta, kolor #FF8800 i #333", []),
    ],
)
def test_kanaly_w_tresci(tekst, kanaly):
    assert kanal_zadania.kanaly_w(tekst) == kanaly


def test_podobne_nazwy():
    k = [{"id": n, "name": n, "is_member": n != "marketing-pl"} for n in ("marketing-pl", "sprzedaż", "ogólny", "hr")]
    assert [x["name"] for x in slack_kanal.podobne("#sprzedaz", k)] == ["sprzedaż"]
    assert [x["name"] for x in slack_kanal.podobne("#markting", k)] == ["marketing-pl"]
    assert slack_kanal.podobne("#zupelnie-inny", k) == []


def test_wpis_na_kanal_z_polska_nazwa(slack):
    slack.kanaly.append({"id": "C0SPRZED1", "name": "sprzedaż", "is_member": True})
    p = praca_w_slacku()
    _, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": "#Sprzedaż", "tekst": "Hej"})
    assert not blad and szkice.szkic(p.szkice[0]).argumenty["kanal"] == "<#C0SPRZED1|sprzedaż>"
