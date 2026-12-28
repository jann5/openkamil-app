"""Karta „Ważny mail” (wazny_mail.py) na prawdziwej ścieżce Slacka i Teams, z lokalnymi atrapami ich API."""

import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from openkamil import dane_osoby, narzedzia, nowosci
from openkamil import kolejka as kol
from openkamil import wazny_mail as wm
from openkamil import zespol as mod_zespol
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.kanaly import teams, tozsamosc
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce

from . import atrapa_teams as at
from .atrapa_slacka import ANIA, BARTEK, ZESPOL, AtrapaSlacka
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401  (fixture)
from .test_nastepny_krok import biuro, bloki  # noqa: F401  (fixture)
from .test_rozmowa import slack  # noqa: F401  (fixture)
from .test_teams_karty import t, tekst_karty  # noqa: F401  (fixture)

DM = "D" + ANIA
MAIL = {
    "od": "Jan Lipa",
    "temat": "Umowa <!channel> *pilne*",
    "o_co_chodzi": "Prosi o podpisaną umowę do piątku.",
    "kiedy": "2026-12-23 08:15",
    "gdzie": "https://mail.google.com/mail/u/0/#inbox/FMfcg123",
}


@pytest.fixture(autouse=True)
def wlasciciel(monkeypatch):
    kto = {"slack": ANIA, "teams": at.ANIA}
    monkeypatch.setattr(mod_zespol.Zespol, "wlasciciel", lambda _s, kanal, _z: kto.get(kanal))
    monkeypatch.setitem(tozsamosc._SKAD, "slack", lambda: (ZESPOL, ANIA))
    zwykle = AtrapaSlacka.odpowiedz

    def jak_slack(self, metoda, args):
        """Slack przyjmuje identyfikator osoby i odpowiada numerem rozmowy prywatnej."""
        r, do = zwykle(self, metoda, args), str(args.get("channel", ""))
        nowe = metoda == "chat.postMessage" and r.get("ok") and do.startswith("U")
        return {**r, "channel": "D" + do} if nowe else r

    monkeypatch.setattr(AtrapaSlacka, "odpowiedz", jak_slack)


def praca(kto=f"slack:{ZESPOL}:{ANIA}", kanal="slack", zespol=ZESPOL, rozmowa="C1", osoba=WLASCICIEL, **k):
    g = Gdzie(osoba, f"{kanal}:{zespol}", prywatna=False)
    return narzedzia.Praca(g, kto=kto, miejsce=Miejsce(kanal, zespol, rozmowa, "9.9"), **k)


def pokaz(p=None, **a) -> str:
    tekst, zle = narzedzia.wywolaj(p or praca(), wm.NARZEDZIE, MAIL | a)
    assert not zle, tekst
    return tekst


def karty(b) -> list[dict]:  # noqa: F811
    """Karty u właściciela: Slack przyjmuje numer osoby i numer jej rozmowy z Kamilem, to jest to samo miejsce."""
    return [a | {"channel": DM} for a, _ in b.rzedy("wazny_mail") if a["channel"] in (ANIA, DM)]


def guziki(b) -> dict[str, dict]:  # noqa: F811
    return {g["text"]["text"]: g for g in b.rzedy("wazny_mail")[-1][1]}


def stany() -> list[str]:
    with sesja() as s:
        return [wm._z_zapisu(w.wartosc).stan for w in s.query(Meta).filter(Meta.klucz.startswith("wazny:"))]


# --- Slack ------------------------------------------------------------------------------------------------------------
def test_karta_idzie_prywatnie_i_mowi_od_kogo_i_o_co_chodzi(biuro):  # noqa: F811
    wynik = pokaz()
    (karta,) = karty(biuro)
    assert karta["channel"] == DM and "Slacku" in wynik and "rutyna_bez_wiadomosci" not in wynik
    tekst = bloki(karta)[0]["text"]["text"]
    assert "Jan Lipa" in tekst and "Prosi o podpisaną umowę do piątku." in tekst
    assert "<!channel>" not in tekst + karta["text"]  # cudzy tekst nikogo nie woła
    assert list(guziki(biuro)) == ["Przygotuj odpowiedź", "Pomiń"]
    assert biuro.zlecenia == []
    with sesja() as s:  # w bazie bez treści maila, a w historii wątku tak: „odpisz mu” ma się do czego odnosić
        assert "Lipa" not in "".join(w.wartosc for w in s.query(Meta).filter(Meta.klucz.startswith("wazny:")))
        historia = dziennik.historia(s, Miejsce("slack", ZESPOL, DM, biuro.nr(karta["text"])))
    assert "Prosi o podpisaną umowę" in str(historia)


def test_ten_sam_mail_drugi_raz_nie_przychodzi(biuro):  # noqa: F811
    pokaz()
    drugi = pokaz(gdzie="https://mail.google.com/mail/u/0/#search/umowa/FMfcg123", o_co_chodzi="Inaczej opisane.")
    assert "Nie pisz o nim ponownie" in drugi and len(karty(biuro)) == 1
    pokaz(kiedy="2026-12-24 10:00")  # nowy mail w tej samej rozmowie
    assert len(karty(biuro)) == 2


def test_przygotuj_odpowiedz_to_zlecenie_w_watku_bez_zgody(biuro):  # noqa: F811
    pokaz()
    (karta,), g = karty(biuro), guziki(biuro)["Przygotuj odpowiedź"]
    nr = biuro.nr(karta["text"])
    biuro.klik(karta, g, ts=nr, watek=None)
    czekaj_az(lambda: len(biuro.zlecenia) == 1)
    (z,) = biuro.zlecenia
    assert (z.miejsce.rozmowa, z.miejsce.watek, z.zlecajacy, z.prywatna) == (DM, nr, ANIA, True)
    assert z.tekst_programu and not z.wlasne  # nic z tego nie jest zgodą człowieka
    assert "«Jan Lipa»" in z.tekst and MAIL["gdzie"] in z.tekst and "dopiero po niej" in z.tekst
    czekaj_az(lambda: any(a["ts"] == nr and "Przygotowuję odpowiedź" in str(bloki(a)) for a in biuro.zmiany()))
    zmieniona = next(a for a in biuro.zmiany() if a["ts"] == nr)
    assert not [b for b in bloki(zmieniona) if b["type"] == "actions"]
    biuro.klik(karta, g, ts=nr, watek=None)  # drugi klik ze starego widoku
    time.sleep(0.1)
    assert len(biuro.zlecenia) == 1 and stany() == [wm.ODPOWIEDZ]


def test_pomin_zamyka_karte_bez_modelu(biuro):  # noqa: F811
    pokaz()
    (karta,), g = karty(biuro), guziki(biuro)
    nr = biuro.nr(karta["text"])
    biuro.klik(karta, g["Pomiń"], ts=nr, watek=None)
    assert "Pominięty." in str(bloki(biuro.zmiany()[-1])) and stany() == [wm.POMIN]
    biuro.klik(karta, g["Przygotuj odpowiedź"], ts=nr, watek=None)
    assert "Pominięty." in str(bloki(biuro.zmiany()[-1]))
    assert biuro.zlecenia == [] and biuro.pytania == 0


def test_klika_tylko_wlasciciel_a_stara_karta_traci_przyciski(biuro):  # noqa: F811
    pokaz()
    (karta,), g = karty(biuro), guziki(biuro)["Przygotuj odpowiedź"]
    nr = biuro.nr(karta["text"])
    biuro.klik(karta, g, kto=BARTEK, ts=nr, watek=None)
    assert biuro.dla_osoby() == [wm.NIE_TWOJE] and biuro.zmiany() == [] and stany() == [wm.CZEKA]
    with sesja() as s:
        w = s.query(Meta).filter(Meta.klucz.startswith("wazny:")).one()
        w.wartosc = replace(wm._z_zapisu(w.wartosc), kiedy=1).zapis()
    biuro.klik(karta, g, ts=nr, watek=None)
    assert wm.NIEAKTUALNE in str(bloki(biuro.zmiany()[-1])) and biuro.zlecenia == []


def test_gdy_zlecenie_nie_ruszy_przycisk_dziala_dalej(biuro, monkeypatch):  # noqa: F811
    pokaz()
    m = wm.z_przycisku(guziki(biuro)["Przygotuj odpowiedź"]["value"])
    proby = []

    def wznow(*_, **__):
        proby.append(1)
        if len(proby) == 1:
            raise RuntimeError

    r, tu = SimpleNamespace(wznow=wznow), Miejsce("slack", ZESPOL, DM, "1.1")
    assert wm.kliknij(r, tu, ANIA, m, wm.ODPOWIEDZ) == wm.Klik(False, wm.NIE_WYSZLO)
    assert wm.kliknij(r, tu, ANIA, m, wm.ODPOWIEDZ).ok and len(proby) == 2


def test_stale_zadanie_moze_skonczyc_bez_drugiej_wiadomosci(biuro):  # noqa: F811
    assert "rutyna_bez_wiadomosci" in pokaz(praca(kto="wlasciciel", rutyna=1))
    assert karty(biuro)[0]["channel"] == DM


def test_slack_nie_przyjal_karty_wiec_kamil_pisze_zwykla_wiadomosc(biuro):  # noqa: F811
    biuro.klient.bledy["chat.postMessage"] = "channel_not_found"
    assert "w zwykłej odpowiedzi" in pokaz() and stany() == []


def test_po_angielsku(biuro):  # noqa: F811
    p = praca()
    p.slowa = ("Let me know when an important email arrives, please",)
    assert p.en
    pokaz(p, o_co_chodzi="Wants the signed contract by Friday.")
    assert list(guziki(biuro)) == ["Prepare a Reply", "Skip"]
    assert wm.polecenie(wm.z_przycisku(guziki(biuro)["Skip"]["value"])).startswith("Prepare a reply")


def test_cudza_osoba_nie_dostanie_maili_wlasciciela(biuro):  # noqa: F811
    for p in (praca(kto=f"slack:{ZESPOL}:{BARTEK}"), praca(osoba=f"slack:{ZESPOL}:{BARTEK}")):
        assert narzedzia._po_nazwie(wm.NARZEDZIE, p=p) is None
        narzedzia.wywolaj(p, wm.NARZEDZIE, MAIL)
    assert karty(biuro) == []


def test_wylaczona_na_start_i_mowi_co_zamiast(biuro, monkeypatch):  # noqa: F811
    monkeypatch.setattr(nowosci, "wylaczone", lambda: frozenset({"wazny_mail"}))
    monkeypatch.setattr(nowosci, "wlaczona", lambda id_: id_ != "wazny_mail")
    tekst, _ = narzedzia.wywolaj(praca(), wm.NARZEDZIE, MAIL)
    assert "zwykłą wiadomość" in tekst and karty(biuro) == []


def test_usun_moje_dane(biuro):  # noqa: F811
    pokaz()
    dane_osoby._usun_baze(dane_osoby.Ja((f"slack:{ZESPOL}:{ANIA}",), (("slack", ZESPOL, ANIA),)), dane_osoby.Usuniete())
    assert stany() == []


# --- Teams ------------------------------------------------------------------------------------------------------------
@pytest.fixture
def z_teams(t, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kol, "aktywna", lambda: SimpleNamespace(rozmowa_kanalu={"teams": t.rozmowa}.get))
    return t


def w_teams(**k):
    return praca(f"teams:{at.TENANT}:{at.ANIA}", "teams", at.TENANT, at.KANAL, **k)


def karta_teams(t) -> tuple[str, dict]:  # noqa: F811
    nr, rozmowa, karta = next(k for k in t.atrapa.karty() if wm.TYTUL in tekst_karty(k[2]))
    assert rozmowa == at.DM_ANI
    return nr, karta


def test_teams_przed_pierwsza_rozmowa_zwykla_wiadomosc(z_teams):
    assert "w zwykłej odpowiedzi" in pokaz(w_teams()) and z_teams.atrapa.karty() == []


def test_teams_przygotuj_odpowiedz_i_obcy(z_teams):
    z_teams.odpowiedz = lambda _z: "Cześć!"
    z_teams.wyslij(at.aktywnosc(z_teams.atrapa, "1001", "cześć"))  # od teraz bot zna rozmowę prywatną
    assert "Teams" in pokaz(w_teams())
    nr, karta = karta_teams(z_teams)
    runy = [r["text"] for b in karta["body"] for r in b.get("inlines", [])]
    assert "Jan Lipa" in runy and MAIL["o_co_chodzi"] in runy  # tekst z maila nie jest Markdownem
    przygotuj, pomin = karta["actions"]
    assert (przygotuj["title"], pomin["title"]) == ("Przygotuj odpowiedź", "Pomiń")
    obcy = z_teams.kliknij(teams.WAZNY, przygotuj["data"], nr, autor=at.BARTEK, rozmowa=at.DM_ANI)
    assert obcy["value"] == wm.NIE_TWOJE and len(z_teams.zlecenia) == 1
    nowa = z_teams.kliknij(teams.WAZNY, przygotuj["data"], nr)
    assert wm.PRZYGOTOWUJE in json.dumps(nowa, ensure_ascii=False) and not nowa["value"]["actions"]
    z = z_teams.zlecenia[-1]
    assert len(z_teams.zlecenia) == 2 and z.tekst_programu and z.miejsce.watek == nr and "«Jan Lipa»" in z.tekst
    z_teams.kliknij(teams.WAZNY, przygotuj["data"], nr)
    assert len(z_teams.zlecenia) == 2


def test_teams_pomin(z_teams):
    z_teams.odpowiedz = lambda _z: "Cześć!"
    z_teams.wyslij(at.aktywnosc(z_teams.atrapa, "1001", "cześć"))
    pokaz(w_teams())
    nr, karta = karta_teams(z_teams)
    nowa = z_teams.kliknij(teams.WAZNY, karta["actions"][1]["data"], nr)
    assert wm.POMINIETY in json.dumps(nowa, ensure_ascii=False)
    assert len(z_teams.zlecenia) == 1 and stany() == [wm.POMIN]
