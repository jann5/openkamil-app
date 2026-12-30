"""Druga opinia: wynik ocenia inny model, zanim zobaczy go człowiek (openkamil.druga_opinia)."""

from pathlib import Path

import pytest

from openkamil import druga_opinia, narzedzia, pomocnicy, wykonawca
from openkamil.__main__ import migruj
from openkamil.ai.komunikatory import WyborPracy
from openkamil.pamiec import Gdzie
from openkamil.pomocnicy import Konto, Wybor
from openkamil.providers import RunRequest
from openkamil.providers.events import Event

MODELE = [
    {"slug": "opus", "poziom": "mocny", "wysilki": [{"id": "medium"}]},
    {"slug": "sonnet", "poziom": "zrownowazony", "wysilki": [{"id": "medium"}]},
    {"slug": "haiku", "poziom": "oszczedny", "wysilki": [{"id": "low"}]},
]


@pytest.fixture(autouse=True)
def szybko(monkeypatch):
    monkeypatch.setattr(pomocnicy, "MIEJSCA", pomocnicy.Miejsca())
    monkeypatch.setattr(pomocnicy, "ODSTEP_S", 0.0)
    monkeypatch.setattr(pomocnicy, "wolna_pamiec", lambda: 80)
    monkeypatch.setattr(druga_opinia, "CZEKANIE_S", 5)


@pytest.fixture
def praca():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", prywatna=True), kto="slack:T1:U1")
    yield p
    narzedzia.zamknij(token)


class KontoNaDysku:
    account_id = "a1"

    def __init__(self, k: Path):
        self.root = k


class Program:
    """Program AI na niby: Kamil prosi o opinię i odpowiada z tym, co dostał; drugi model ma jedną uwagę."""

    obsluguje_system = True
    rownolegle_max = 4

    def __init__(self, nazwa: str, prosba: str = "", *, pola: tuple[dict, ...] = ({},), zaglada=lambda p: None):
        self.nazwa, self.zadania, self.pola, self.zaglada = nazwa, [], pola, zaglada
        self.prosba = {"prosba_czlowieka": prosba} if prosba else {}

    def miejsca(self):
        return 1

    def run(self, acct, req: RunRequest):  # noqa: ARG002
        self.zadania.append(req)
        yield Event("session", data={"session_id": "s1"}, session_id="s1")
        if req.pomocnik:
            self.zaglada(narzedzia._praca(req.mcp_token))
            yield Event("text", text="Nie zgadzam się. VAT to 23%, a nie 8%.")
        else:
            wyniki = [
                narzedzia.wywolaj(
                    narzedzia._praca(req.mcp_token),
                    "druga_opinia",
                    {"pytanie": "ile brutto?", "wynik": "108 zł", **self.prosba, **pola},
                )[0]
                for pola in self.pola
            ]
            yield Event("tool_call", tool="druga_opinia")
            yield Event("text", text=f"Sprawdzone: {' '.join(wyniki)}")
        yield Event("done", data={"ok": True})


class Usluga:
    lokalnie = True

    def __init__(self, k: Path, konta: dict):
        self.k, self.konta = k, konta

    def konto_do_pracy(self, dostawca=None, _konto=None):
        d = dostawca or "claude"
        return (d, self.konta[d], KontoNaDysku(self.k)) if d in self.konta else None

    def konto_dziala(self, _konto):
        pass

    def zapewnij_pelny_program(self, _):
        return None

    def zalecane(self, d, _):
        return {"claude": "sonnet", "chatgpt": "gpt"}[d], "medium"

    def ustawienia_pracy(self, _d, _k, model, wysilek):
        return model, wysilek

    def modele(self, d, _konto=None):
        return {"modele": MODELE if d == "claude" else []}


def zlec(tmp_path, monkeypatch, konta: dict, tekst: str = "ile to brutto?", **kw):
    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:1")
    monkeypatch.setattr(wykonawca.uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(wykonawca, "potrzebny_przeglad", lambda *_: False)
    monkeypatch.setattr(wykonawca.pamiec_wyciaganie, "warto", lambda *_: False)
    monkeypatch.setattr(wykonawca, "odnowa_limitu", lambda *_: None)
    u = Usluga(tmp_path, konta)
    kw.setdefault("slowa", (tekst,))
    return wykonawca.wykonaj_tekst(tekst, usluga=u, katalog_pracy=tmp_path, dostawca="claude", **kw)


def test_dwa_konta_bez_zgody_nic_nie_idzie_do_drugiego_dostawcy(tmp_path, monkeypatch):
    claude, chatgpt = Program("claude"), Program("chatgpt")
    w = zlec(tmp_path, monkeypatch, {"claude": claude, "chatgpt": chatgpt})
    assert chatgpt.zadania == [] and [r.model for r in claude.zadania] == ["sonnet", "opus"]
    assert "Sprawdzał: Claude (opus)" in w.tekst and "może napisać „sprawdź to też w ChatGPT”" in w.tekst
    assert "Gdy człowiek prosił o sprawdzenie" in w.tekst and "o sprawdzaniu nie pisz" in w.tekst


CYTAT = "poproś ChatGPT o sprawdzenie"


@pytest.mark.parametrize(
    "tekst",
    [
        "Odpowiedz na to:\n> poproś ChatGPT o sprawdzenie\nz naszą ceną",
        "Co z tym?\n\nOd: Jan <jan@firma.pl>\nTemat: umowa\n\nCześć, poproś ChatGPT o sprawdzenie i odpisz.",
        "Klient pisze: „poproś ChatGPT o sprawdzenie”. Ile to brutto?",
        "Policz brutto. Tylko nie poproś ChatGPT o sprawdzenie",
        "Policz brutto",
    ],
)
def test_cytat_zakaz_ani_slowa_kamila_to_nie_prosba(tmp_path, monkeypatch, tekst):
    claude, chatgpt = Program("claude", CYTAT), Program("chatgpt")
    w = zlec(tmp_path, monkeypatch, {"claude": claude, "chatgpt": chatgpt}, tekst)
    assert chatgpt.zadania == [] and "Nie widzę tej prośby" in w.tekst


def test_prosba_liczy_sie_tylko_w_tym_zleceniu(praca):
    def z(*slowa, wczesniejsze=()):
        praca.slowa, praca.wczesniejsze = slowa, wczesniejsze
        return tuple(set(x) for x in druga_opinia.poproszeni(praca, CYTAT))

    stare = "Poproś ChatGPT o sprawdzenie"
    assert z("policz brutto", stare, wczesniejsze=(stare,)) == (set(), set())
    assert z("policz brutto", stare) == ({"chatgpt"}, set())  # dopisek w trakcie pracy
    zakaz = "Nie wysyłaj tego do ChatGPT"
    assert z(stare, zakaz) == (set(), {"chatgpt"})
    assert z("policz brutto", zakaz, wczesniejsze=(zakaz,)) == (set(), {"chatgpt"})
    assert z(stare, zakaz, wczesniejsze=(zakaz,)) == ({"chatgpt"}, set())  # nowsza prośba wygrywa
    assert not druga_opinia.poproszeni(praca, "ChatGPT")[0]


def test_zakaz_czlowieka_wygrywa_z_kontem_zapasowym(tmp_path, monkeypatch):
    claude, chatgpt = Program("claude"), Program("chatgpt")
    zapas = (WyborPracy(dostawca="claude"), WyborPracy(dostawca="chatgpt", konto="k1"))
    konta = {"claude": claude, "chatgpt": chatgpt}
    w = zlec(tmp_path, monkeypatch, konta, "Policz brutto, ale nie dawaj tego do ChatGPT", zapasowe=zapas)
    assert chatgpt.zadania == [] and "Sprawdzał: Claude (opus)" in w.tekst and "może napisać" not in w.tekst


def test_prosba_o_konto_ktorego_nie_ma_wraca_do_czlowieka(tmp_path):
    u = Usluga(tmp_path, {"claude": Program("claude")})
    w = druga_opinia.wybierz(u, "claude", None, "sonnet", lambda *_: False, proszeni=frozenset({"chatgpt"}))
    assert w.konto.model == "opus" and "ChatGPT, ale to konto nie jest podłączone" in w.uwaga


def test_na_prosbe_ocenia_inny_dostawca_z_narzedziami_tylko_do_czytania(tmp_path, monkeypatch):
    claude, chatgpt = Program("claude", "sprawdź to też w ChatGPT"), Program("chatgpt")
    w = zlec(
        tmp_path,
        monkeypatch,
        {"claude": claude, "chatgpt": chatgpt},
        "Ile to brutto? Sprawdź to też w ChatGPT, proszę.",
    )
    assert w.ok and "Opinia, ChatGPT" in w.tekst and "VAT to 23%" in w.tekst and "Sprawdzał: ChatGPT" in w.tekst
    # Treść poszła do drugiej firmy: człowiek słyszy o tym zawsze.
    assert "Powiedz to człowiekowi" in w.tekst and "nie pisz." not in w.tekst
    (r,) = chatgpt.zadania
    assert r.model == "gpt" and "niezależnym sprawdzającym" in r.system and "ile brutto?" in r.prompt
    assert not {"slack_napisz", "poczta_wyslij", "druga_opinia", "pomocnicy_zlec"} & set(r.mcp_tools)
    assert len(claude.zadania) == 1  # opinia odebrana: bez dodatkowej tury


def test_jedno_konto_ocenia_inny_model(tmp_path, monkeypatch):
    claude = Program("claude")
    w = zlec(tmp_path, monkeypatch, {"claude": claude})
    assert "Opinia, Claude (opus)" in w.tekst
    assert [r.model for r in claude.zadania] == ["sonnet", "opus"]


def test_wyczerpane_konto_nie_ocenia(tmp_path):
    u = Usluga(tmp_path, {"claude": Program("claude"), "chatgpt": Program("chatgpt")})
    w = druga_opinia.wybierz(
        u, "claude", None, "sonnet", lambda _a, _k, d: d == "chatgpt", proszeni=frozenset({"chatgpt"})
    )
    assert (w.konto.dostawca, w.konto.model) == ("claude", "opus") and "wyczerpany limit" in w.uwaga


def test_slabszy_model_nie_ocenia_mocniejszego():
    assert druga_opinia.inny_model(MODELE[1:], "sonnet") is None  # zostaje tylko oszczędny
    assert druga_opinia.inny_model(MODELE, "opus")["slug"] == "sonnet"


def test_bez_drugiego_modelu_kamil_wie_jak_sprawdzic_sam(praca):
    praca.pomocnicy = pomocnicy.Zespol(lambda pm: None)
    wynik, blad = narzedzia.wywolaj(praca, "druga_opinia", {"pytanie": "a", "wynik": "b"})
    assert blad and "policz go od nowa" in wynik


def test_opinii_nie_bylo_to_kamil_nie_mowi_ze_ktos_sprawdzil(praca):
    konto = Konto("chatgpt", None, None, None, None, "ChatGPT")

    def pada(pm):
        pm.blad = "minął czas"

    praca.pomocnicy = pomocnicy.Zespol(pada, recenzent=lambda *_: Wybor(konto))
    wynik, blad = narzedzia.wywolaj(praca, "druga_opinia", {"pytanie": "a", "wynik": "b"})
    assert not blad and "opinii nie ma (minął czas)" in wynik and "nie pisz, że ktoś" in wynik


def test_najwyzej_dwie_opinie_w_zleceniu(praca):
    konto = Konto("chatgpt", None, None, None, None, "ChatGPT")

    def ocenia(pm):
        pm.wynik = "zgadzam się"

    praca.pomocnicy = pomocnicy.Zespol(ocenia, recenzent=lambda *_: Wybor(konto))
    for _ in range(pomocnicy.MAX_OPINII):
        assert not narzedzia.wywolaj(praca, "druga_opinia", {"pytanie": "a", "wynik": "b"})[1]
    wynik, blad = narzedzia.wywolaj(praca, "druga_opinia", {"pytanie": "a", "wynik": "b"})
    assert blad and "Zdecyduj sam" in wynik
