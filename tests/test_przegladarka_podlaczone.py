"""Podłączone konto przed stroną: `przegladarka_otworz` mówi o nim najpierw, a strona drugiej firmy AI nie obchodzi „Nie”."""

import pytest

from openkamil import pomocnicy, szkice, zgoda_dostawcy
from openkamil.aplikacje import rdzen
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.poczta import konta
from openkamil.przegladarka import podlaczone
from openkamil.wiedza import uslugi
from tests.test_przegladarka import ANIA
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import otworz, zlecenie

MOJE = Gdzie(WLASCICIEL, "slack:T1", autor="UANIA", prywatna=True)
OBCY = Gdzie("kolega", "slack:T1", autor="UKOLEGA")
NOTION = {
    "id": "notion", "nazwa": "Notion", "adres": "https://mcp.notion.com/mcp", "logowanie": rdzen.OAUTH,
    "tokeny": "x", "osoba": WLASCICIEL,
}  # fmt: skip


def zespol(*kto, obrazy=()):
    def wybor(lista):
        def f(proszeni, *_):
            d = next((d for d in lista if d in proszeni), None)
            return pomocnicy.Wybor(pomocnicy.Konto(d, None, None, "m", None, d) if d else None)

        return f

    return pomocnicy.Zespol(lambda _: None, recenzent=wybor(kto), rysownik=wybor(obrazy))


@pytest.fixture
def aplikacje(monkeypatch):
    def ustaw(*rekordy):
        monkeypatch.setattr(rdzen, "rekordy", lambda: {r["id"]: r for r in rekordy})

    return ustaw


# --- druga firma AI --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("dostawca", "adres"), [("chatgpt", "chatgpt.com"), ("claude", "https://claude.ai/new"), ("grok", "grok.com")]
)
def test_podlaczone_konto_ai_jest_przed_strona(okna, dostawca, adres):
    p = zlecenie(MOJE)
    p.pomocnicy = zespol(dostawca, obrazy=(dostawca,))
    tekst, blad = otworz(p, adres)
    assert not blad and tekst.startswith("Konto ") and "druga_opinia" in tekst and "grafika_utworz" in tekst and okna


def test_konto_ai_ktorego_nie_ma_nie_jest_obiecane(okna):
    p = zlecenie(MOJE)
    p.pomocnicy = zespol("claude")
    assert "jest tu podłączone" not in otworz(p, "chatgpt.com")[0]
    assert "jest tu podłączone" not in otworz(zlecenie(MOJE), "chatgpt.com")[0]


def karta(p):
    zgoda_dostawcy.zapytaj(p, "chatgpt", zgoda_dostawcy.OPINIA, ("umowa.txt",))
    (sz,) = [s for s in szkice.czekajace(ANIA) if s.narzedzie == zgoda_dostawcy.NAZWA]
    return sz


def test_strona_nie_obchodzi_karty_ani_odmowy(okna):
    p = zlecenie(MOJE, zlecenie="a1", slowa=("sprawdź to w ChatGPT",))
    p.pomocnicy = zespol("chatgpt")
    sz = karta(p)
    tekst, blad = otworz(p, "https://chatgpt.com/")
    assert not blad and "Nie otworzyłem" in tekst and "czeka na kliknięcie" in tekst and not okna
    assert szkice.odrzuc(sz.id, ANIA).ok
    dalej = zlecenie(MOJE, zlecenie="a2", slowa=("dokończ",))
    tekst, blad = otworz(dalej, "https://chatgpt.com/")
    assert not blad and "nie zgodził się" in tekst and "nie szukaj innej drogi" in tekst and not okna
    assert "Nie otworzyłem" not in otworz(dalej, "claude.ai")[0]  # „Nie” było o jednej firmie
    sam = zlecenie(MOJE, zlecenie="a3", slowa=("otwórz ChatGPT i pokaż moje rozmowy",))
    assert "Nie otworzyłem" not in otworz(sam, "https://chatgpt.com/")[0]  # człowiek sam ją nazwał


@pytest.mark.parametrize(
    ("host", "sciezka", "kto"),
    [
        ("chatgpt.com", "", "chatgpt"),
        ("www.chatgpt.com", "/c/1", "chatgpt"),
        ("help.openai.com", "/", None),
        ("mojchatgpt.com", "/", None),
        ("github.com", "/copilot", "copilot"),
        ("github.com", "/copilot-docs/x", None),
        ("github.com", "/firma/repo", None),
    ],
)
def test_czyja_strona(host, sciezka, kto):
    assert zgoda_dostawcy.czyja_strona(host, sciezka) == kto


# --- aplikacje i poczta ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("adres", ["https://www.notion.so/Plan-1", "notion.com", "app.notion.com/x"])
def test_podlaczona_aplikacja_jest_przed_strona_i_mowi_raz(okna, aplikacje, adres):
    aplikacje(NOTION)
    p = zlecenie(MOJE)
    tekst, blad = otworz(p, adres)
    assert not blad and tekst.startswith("Ta usługa jest tu podłączona: Notion.") and "narzedzia_szukaj" in tekst
    assert "jest tu podłączona" not in otworz(p, adres)[0]


def test_nazwa_wystarcza_gdy_serwer_ma_inna_domene(aplikacje):
    aplikacje(NOTION | {"id": "github", "nazwa": "GitHub", "adres": "https://api.githubcopilot.com/mcp/"})
    assert "GitHub" in podlaczone.nota(zlecenie(MOJE), "https://github.com/firma/repo")[0]


@pytest.mark.parametrize(
    ("zmiana", "adres"),
    [
        ({}, "https://notion.site.example.com"),
        ({}, "https://kowalski.notion.site/oferta"),
        ({"wygaslo": True}, "https://www.notion.so"),
        ({"logowanie": rdzen.BRAK}, "https://www.notion.so"),
        ({"adres": "https://x.netlify.app/mcp", "nazwa": "Moja"}, "https://kowalski.netlify.app"),
        ({"adres": "http://127.0.0.1:9/mcp", "nazwa": "Moja"}, "http://127.0.0.1:8080"),
    ],
)
def test_bez_podlaczonego_konta_nie_ma_podpowiedzi(aplikacje, zmiana, adres):
    aplikacje(NOTION | zmiana)
    assert podlaczone.nota(zlecenie(MOJE), adres) == ("", True)


def test_kto_nie_ma_dostepu_ten_o_koncie_nie_slyszy(aplikacje, monkeypatch):
    p = zlecenie(OBCY)
    monkeypatch.setattr(konta, "lista", lambda: [type("K", (), {"adres": "szef@firma.pl"})])
    aplikacje(NOTION)
    assert podlaczone.nota(p, "https://www.notion.so") == podlaczone.nota(p, "https://mail.google.com") == ("", True)
    aplikacje(NOTION | {"zespol": True})
    assert "Notion (tylko odczyt)" in podlaczone.nota(p, "https://www.notion.so")[0]
    assert "szef@firma.pl" in podlaczone.nota(zlecenie(MOJE), "https://mail.google.com")[0]


def test_wiedza_tez_jest_przed_strona(aplikacje, monkeypatch):
    aplikacje()
    monkeypatch.setattr(uslugi, "_moze_czytac", lambda _, id_: id_ == "confluence")
    assert "usluga=confluence" in podlaczone.nota(zlecenie(MOJE), "https://firma.atlassian.net/wiki")[0]
    assert podlaczone.nota(zlecenie(MOJE), "https://www.notion.so") == ("", True)


def test_blad_podpowiedzi_nie_zatrzymuje_strony(okna, monkeypatch):
    monkeypatch.setattr(podlaczone, "_aplikacja", lambda *_: 1 / 0)
    tekst, blad = otworz(zlecenie(MOJE), "https://www.notion.so")
    assert not blad and okna and "podłączona" not in tekst
