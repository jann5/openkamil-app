"""GitHub Copilot w Kamilu: za wyłącznikiem, praca na koncie właściciela i prośby kolegów, które na to konto nie idą.
Program podstawiony, biblioteka i most prawdziwe."""

import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from helpers import atrapa_copilota
from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import konto_czeka, przerwanie, zachowanie
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.ai import logowanie
from openkamil.jezyk_okna import po_angielsku
from openkamil.providers import CopilotAdapter, policy
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Zlecenie
from openkamil.zespol import PRZYCISK, Zespol

SONNET = "claude-sonnet-5.6"


@pytest.fixture
def copilot(srodowisko, tmp_path, monkeypatch):  # noqa: F811
    """Kamil z włączonym Copilotem (wyłącznik `dodatkowe_ai`), Claude i ChatGPT jak zwykle."""
    c, u, d = srodowisko
    migruj()
    monkeypatch.setitem(logowanie.DOSTAWCY, "copilot", logowanie.DODATKOWI["copilot"])
    monkeypatch.setattr(logowanie, "Z_LOGOWANIEM", (*logowanie.Z_LOGOWANIEM, "copilot"))
    u.adaptery["copilot"] = CopilotAdapter(u.store, executable=atrapa_copilota(tmp_path))
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    return SimpleNamespace(c=c, u=u, d=d)


def wybierz(s, dostawca, **reszta):
    dane = {"wybor": {"dostawca": dostawca, "konto": "lokalny"}, **reszta}
    r = s.c.put("/ai/komunikatory/slack", headers=H, json=dane)
    assert r.status_code == 200, r.text


def katalog(s, prov):
    return s.u.store.account(prov, "lokalny", "lokalny").state_dir


def copilot_pracowal(s) -> bool:
    dziennik = katalog(s, "copilot") / "zadania.jsonl"
    return dziennik.exists() and '"session.create"' in dziennik.read_text()


def bez_konta_i_po_przerwanym_logowaniu(s, dostawca, nazwa):
    """Wspólne dla dodatkowych AI: brak konta i porzucone logowanie to jedno zdanie z drogą dalej, a Claude pracuje."""

    def praca(kto):
        return w.wykonaj_tekst("cześć", usluga=s.u, katalog_pracy=s.d, dostawca=kto, konto_ai="lokalny")

    zaloguj(s.c, s.u, "claude")
    droga = f"Konto {nazwa} nie jest połączone. Połącz je w Ustawieniach › Konta AI"
    r = praca(dostawca)
    assert not r.ok and droga in r.tekst
    assert s.c.post(f"/ai/{dostawca}/logowanie", headers=H).status_code == 200
    assert s.c.delete(f"/ai/{dostawca}/logowanie", headers=H).status_code == 204  # człowiek zamyka okno w połowie
    st = s.c.get(f"/ai/{dostawca}/status").json()
    assert not st["zalogowany"] and not st["logowanie_w_toku"]
    r = praca(dostawca)
    assert not r.ok and droga in r.tekst
    assert praca("claude").ok
    zaloguj(s.c, s.u, dostawca)  # i można zacząć od nowa
    assert praca(dostawca).ok


# --- wyłącznik ---------------------------------------------------------------------------------------
def test_domyslnie_wylaczony_i_niewidoczny(srodowisko):  # noqa: F811
    c, _, _ = srodowisko
    assert list(logowanie.DOSTAWCY) == ["claude", "chatgpt", "lokalny"]
    assert logowanie.Z_LOGOWANIEM == ("claude", "chatgpt")
    assert "copilot" not in c.get("/ai/konta").text
    assert c.get("/ai/copilot/status").status_code == 404
    assert c.post("/ai/copilot/logowanie", headers=H).status_code == 404


def test_wylaczony_po_wyborze_mowi_to_wprost(srodowisko):  # noqa: F811
    _, u, d = srodowisko
    r = w.wykonaj_tekst("cześć", usluga=u, katalog_pracy=d, dostawca="copilot", konto_ai="lokalny")
    assert not r.ok and r.tekst.startswith("GitHub Copilot jest w tej wersji Kamila wyłączone. Połącz Claude")


# --- jedno konto, jeden przycisk ---------------------------------------------------------------------
def test_polacz_otwiera_githuba_i_konczy_sie_samo(copilot):
    r = copilot.c.post("/ai/copilot/logowanie", headers=H).json()
    assert r["adres"].startswith("https://github.com/login/oauth/") and r["wymaga_kodu"] is False
    (katalog(copilot, "copilot") / "zatwierdzone").write_text("1")
    for _ in range(40):
        st = copilot.c.get("/ai/copilot/status").json()
        if st["zalogowany"]:
            break
        time.sleep(0.2)
    assert st["zalogowany"] and st["nazwa"] == "GitHub Copilot" and st["tozsamosc"] == "octocat"
    m = copilot.c.get("/ai/copilot/modele").json()["modele"]
    assert [x["nazwa"] for x in m] == ["Auto", "Claude Sonnet 5.6", "GPT-6 mini"]
    assert copilot.c.delete("/ai/copilot", headers=H).status_code == 200
    assert copilot.c.get("/ai/copilot/status").json()["zalogowany"] is False


def praca(s, tekst="cześć", **reszta):
    return w.wykonaj_tekst(tekst, usluga=s.u, katalog_pracy=s.d, dostawca="copilot", konto_ai="lokalny", **reszta)


def test_wlasciciel_pracuje_na_swoim_koncie(copilot):
    zaloguj(copilot.c, copilot.u, "copilot")
    r = praca(copilot, model=SONNET, wysilek="high")
    assert r.ok and r.tekst == "Gotowe." and r.dostawca == "copilot"


def test_kontekst_nie_obiecuje_wyszukiwarki_ktorej_to_konto_nie_ma():
    """Copilot dostaje tylko narzędzia Kamila, więc o internecie słyszy to, co jest prawdą; inni dostawcy bez zmian."""
    z = w.polecenie("Co robi przyklad-firma.pl?", internet=True)
    ad = CopilotAdapter.__new__(CopilotAdapter)
    dla_copilota = w._dla_dostawcy(ad, z)
    assert w.STRONY_NARZEDZIAMI in dla_copilota and zachowanie.STRONY_TAK not in dla_copilota
    assert w._dla_dostawcy(SimpleNamespace(), z) == z


@pytest.mark.parametrize(
    ("tekst", "powod", "slowa", "en"),
    [
        (
            "FIRMA",
            przerwanie.FIRMA,
            ("Twoja firma nie pozwala mi pracować na koncie GitHub Copilot", "włączyć „Copilot CLI”"),
            "Copilot CLI",
        ),
        (
            "TRESC",
            przerwanie.TRESC,
            ("GitHub Copilot nie przyjął treści tej prośby.", "Napisz tę prośbę inaczej."),
            "GitHub Copilot",
        ),
        (
            "BEZ_LICENCJI",
            przerwanie.PLATNOSC,
            ("GitHub Copilot odrzucił pracę z powodu planu", "ustawieniach planu GitHub Copilot"),
            "GitHub Copilot",
        ),
        ("LIMIT", przerwanie.LIMIT, ("skończył się limit planu GitHub Copilot",), "GitHub Copilot"),
        ("BEZ_MODELU", przerwanie.MODEL, ("GitHub Copilot nie przyjął",), "GitHub Copilot"),
        ("WYLOGOWANY", przerwanie.LOGOWANIE, ("GitHub Copilot",), "GitHub Copilot"),
    ],
)
def test_przerwana_praca_mowi_co_dalej(copilot, tekst, powod, slowa, en):
    zaloguj(copilot.c, copilot.u, "copilot")
    r = praca(copilot, tekst, model=SONNET)
    assert not r.ok and r.przerwanie.powod == powod
    for s in slowa:
        assert s.lower() in r.tekst.lower()
    ang = po_angielsku(r.tekst)
    assert ang != r.tekst and en in ang


def test_bez_konta_i_po_przerwanym_logowaniu_jest_droga_dalej(copilot):
    bez_konta_i_po_przerwanym_logowaniu(copilot, "copilot", "GitHub Copilot")


# --- prośba kolegi -----------------------------------------------------------------------------------
def zlecenie(od=None):
    return Zlecenie(Miejsce("slack", "T1", "C1", "1.0"), "UWLASC", "zrób raport", [], False, od_innej=od)


def zespol(s, prosby):
    def przekaz(*a):
        prosby.append(a)
        return SimpleNamespace(tekst="Przekazałem.", szkic=None)

    return Zespol(
        s.d / "zespol",
        "https://kamil.example.test/start/",
        lambda team: "UWLASC",
        prosba_do_wlasciciela=przekaz,
        dla_innych=konto_czeka.dla_innych,
    )


def test_prosba_kolegi_idzie_na_inne_polaczone_ai(copilot):
    zaloguj(copilot.c, copilot.u, "copilot")
    zaloguj(copilot.c, copilot.u, "claude")
    wybierz(copilot, "copilot")
    assert konto_czeka.dla_innych("slack") == ("GitHub Copilot", "Claude")
    odp = w.wykonawca(copilot.d)(zlecenie(od="UANIA"))  # właściciel zgodził się na karcie
    assert "odpowiedź claude" in getattr(odp, "tekst", odp)
    assert not copilot_pracowal(copilot)


def test_bez_innego_ai_kolega_od_razu_dostaje_wlasne_konto_takze_po_zgodzie(copilot):
    zaloguj(copilot.c, copilot.u, "copilot")
    wybierz(copilot, "copilot")
    assert konto_czeka.dla_innych("slack") == ("GitHub Copilot", None)
    prosby = []
    z = zespol(copilot, prosby)
    od_kolegi = z.bramka(lambda zl: "nie powinno ruszyć")(replace(zlecenie(), zlecajacy="UANIA"))
    po_zgodzie = w.wykonawca(copilot.d, bramka=z)(zlecenie(od="UANIA"))
    for odp in (od_kolegi, po_zgodzie):
        assert isinstance(odp, Odpowiedz) and "GitHub Copilot" in odp.tekst and "Twoim koncie AI" in odp.tekst
        assert odp.przycisk is not None and odp.przycisk.etykieta == PRZYCISK
    assert prosby == [] and not copilot_pracowal(copilot)


def test_ostatnia_bramka_nie_przepuszcza_prosby_kolegi(copilot):
    zaloguj(copilot.c, copilot.u, "copilot")
    r = praca(copilot, od_innej="UANIA")
    assert not r.ok and "Twoim koncie AI" in r.tekst and not copilot_pracowal(copilot)


def test_zapasowe_konto_tez_nie_robi_prosby_kolegi(copilot):
    """Limit na Claude: praca właściciela przechodzi na zapasowego Copilota, prośba kolegi nie."""
    from openkamil.ai.komunikatory import dla_innej, wczytaj
    from openkamil.config import ustawienia

    zaloguj(copilot.c, copilot.u, "copilot")
    zaloguj(copilot.c, copilot.u, "claude")
    wybierz(copilot, "claude", limit="zapasowe", zapasowe={"dostawca": "copilot", "konto": "lokalny"})
    ust = wczytaj(ustawienia().katalog_danych, "slack")
    dla, zamiast = dla_innej(copilot.u, ust)
    assert ust.zapasowe is not None and dla.zapasowe is None and dla.wybor == ust.wybor and zamiast is None


def test_to_cecha_dostawcy_a_nie_nazwa(copilot, monkeypatch):
    zaloguj(copilot.c, copilot.u, "claude")
    wybierz(copilot, "claude")
    assert konto_czeka.dla_innych("slack") is None  # Claude i ChatGPT: zwykła karta, jak dotąd
    monkeypatch.setitem(policy.POLICIES, "claude", replace(policy.POLICIES["claude"], tylko_wlasciciel=True))
    assert konto_czeka.dla_innych("slack") == ("Claude", None)
