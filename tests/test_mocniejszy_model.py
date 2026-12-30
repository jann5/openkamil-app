"""Trudna część zlecenia na mocniejszym modelu z tego samego konta AI (mocniejszy_model.py)."""

import time
from pathlib import Path

import pytest

from openkamil import druga_opinia, mocniejszy_model, narzedzia, pomocnicy, wykonawca
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.providers import opisy, uzycie
from openkamil.providers.base import RunRequest
from openkamil.providers.events import Event


def m(slug, nazwa, poziom, *wysilki, **pola):
    return {
        "slug": slug,
        "nazwa": nazwa,
        "poziom": poziom,
        "wysilki": [{"id": w} for w in wysilki or ("low", "medium", "high")],
        **pola,
    }


CLAUDE = [
    m("claude-fable-5-2", "Fable 5.2", opisy.MOCNY),
    m("claude-opus-5-6", "Opus 5.6", opisy.MOCNY),
    m("claude-sonnet-5-6", "Sonnet 5.6", opisy.ZROWNOWAZONY),
    m("claude-haiku-5-5", "Haiku 5.5", opisy.OSZCZEDNY, "low"),
    m("opus", "Opus", opisy.MOCNY, zapisany=True),
]
CHATGPT = [
    m("gpt-9", "GPT-9", opisy.MOCNY),
    m("gpt-9-terra", "GPT-9-Terra", opisy.ZROWNOWAZONY),
    m("gpt-9-mini", "GPT-9-Mini", opisy.OSZCZEDNY),
    m("gpt-8", "GPT-8", opisy.STARSZY),
]
SONNET, OPUS = "claude-sonnet-5-6", "claude-opus-5-6"


@pytest.fixture(autouse=True)
def szybko(monkeypatch):
    monkeypatch.setattr(pomocnicy, "MIEJSCA", pomocnicy.Miejsca())
    monkeypatch.setattr(pomocnicy, "ODSTEP_S", 0.0)
    monkeypatch.setattr(pomocnicy, "wolna_pamiec", lambda: 80)
    monkeypatch.setattr(uzycie, "_stan", {})


# --- który model ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("modele", "teraz", "slug"),
    [
        (CLAUDE, SONNET, OPUS),  # najbliższy z mocnych
        (CLAUDE, "sonnet", OPUS),  # zapisany skrót to ta sama rodzina
        (CLAUDE, "claude-haiku-5-5", OPUS),
        (CLAUDE, OPUS, None),
        (CLAUDE, "claude-fable-5-2", None),
        (CHATGPT, "gpt-9-terra", "gpt-9"),
        (CHATGPT, "gpt-8", "gpt-9"),
        (CHATGPT, "gpt-9", None),
        (CHATGPT[1:], "gpt-9-mini", "gpt-9-terra"),  # plan bez najmocniejszego
        (CHATGPT, None, None),  # model z planu: nie wiadomo, który to
        (CHATGPT, "nieznany", None),
        ([m("a", "A", opisy.MOCNY), m("b", "B", None)], "b", "a"),  # nowy model bez opisu poziomu
        ([m("b", "B", None), m("a", "A", opisy.MOCNY)], "b", None),
        ([], SONNET, None),
    ],
)
def test_mocniejszy_z_katalogu_konta(modele, teraz, slug):
    wynik = mocniejszy_model.ktory(modele, teraz)
    assert (wynik or {}).get("slug") == slug


def test_nazwa_od_czlowieka_wskazuje_model():
    fable = [CLAUDE[0]]
    assert mocniejszy_model.ktory(CLAUDE, SONNET, fable) == CLAUDE[0]
    assert mocniejszy_model.ktory(CLAUDE, OPUS, fable) == CLAUDE[0]  # równie mocny, ale sam o niego prosi
    assert mocniejszy_model.ktory(CLAUDE, OPUS, [CLAUDE[2]]) is None


@pytest.mark.parametrize(
    ("tekst", "slugi"),
    [
        ("rób wszystko na Opusie", {OPUS, "opus"}),
        ("Zrób to Sonnetem", {SONNET}),
        ("na sonnecie 5.6 proszę", {SONNET}),
        ("use claude-opus-5-6", {OPUS, "opus"}),
        ("opuszczam firmę w maju, przygotuj wypowiedzenie", set()),
        ("fabuła filmu o fryzjerze", set()),
    ],
)
def test_jak_czlowiek_nazywa_modele(tekst, slugi):
    assert {x["slug"] for x in mocniejszy_model.nazwane(CLAUDE, tekst)} == slugi


def test_nazwy_modeli_chatgpt_nie_myla_sie_ze_soba():
    def slugi(t):
        return {x["slug"] for x in mocniejszy_model.nazwane(CHATGPT, t)}

    assert slugi("zrób to na GPT-9") == slugi("zrób to na gpt 9.") == {"gpt-9"}
    assert slugi("weź GPT-9-Mini") == {"gpt-9-mini"}
    assert slugi("GPT-9.5 podobno jest dobry") == set()


# --- co należy do człowieka -------------------------------------------------------------------------------------------
class Uslugi:
    def __init__(self, modele=CLAUDE):
        self.lista = modele

    def modele(self, *_):
        return {"modele": self.lista}


@pytest.fixture
def praca():
    migruj()
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", prywatna=True), kto="slack:T1:U1")
    yield p
    narzedzia.zamknij(token)


PROBA = "dwa razy liczyłem grafik i nadal brakuje jednej osoby w sobotę"


def decyzja(
    p,
    prosba="",
    *,
    proba=PROBA,
    slowa=(),
    dawne=(),
    wybrany=False,
    malo=False,
    model=SONNET,
    modele=CLAUDE,
    dostawca="claude",
):
    p.slowa, p.wczesniejsze = (*slowa, *dawne), tuple(dawne)
    return mocniejszy_model.wybierz(
        Uslugi(modele), dostawca, None, model, p, prosba, nie_wyszlo=proba, wybrany=wybrany, malo=lambda: malo
    )  # fmt: skip


@pytest.mark.parametrize(
    "zadanie",
    [
        "zrób film o fryzjerze",
        "porównaj trzy umowy najmu",
        "napisz aplikację do grafiku",
        "ile kosztuje nowe biuro?",
        "hej",
    ],
)
def test_po_nieudanej_probie_pomaga_w_kazdej_pracy(praca, zadanie):
    d = decyzja(praca, slowa=(zadanie,))
    assert (d.slug, d.nazwa, d.powod) == (OPUS, "Opus 5.6", "")
    assert decyzja(praca, slowa=(zadanie,), model="gpt-9-terra", modele=CHATGPT, dostawca="chatgpt").slug == "gpt-9"


def test_sama_trudnosc_to_nie_powod(praca):
    for proba in ("", "trudne"):
        assert decyzja(praca, proba=proba, slowa=("ułóż grafik",)).powod == mocniejszy_model.BEZ_POWODU
    assert decyzja(praca, "użyj Opusa", proba="", slowa=("ułóż grafik, użyj Opusa",)).slug == OPUS


def test_wybor_czlowieka_zostaje(praca):
    assert decyzja(praca, wybrany=True).powod == mocniejszy_model.WYBRANY
    assert decyzja(praca, slowa=("rób wszystko na Sonnecie",)).powod == mocniejszy_model.WYBRANY
    assert (
        decyzja(praca, slowa=("i dodaj wykres",), dawne=("rób wszystko na Sonnecie",)).powod == mocniejszy_model.WYBRANY
    )
    assert decyzja(praca, slowa=("bez mocniejszego modelu, szkoda limitu",)).powod == mocniejszy_model.WYBRANY


@pytest.mark.parametrize(
    ("tekst", "prosba", "slug"),
    [
        ("Zrób raport, a trudne części mocniejszym modelem", "trudne części mocniejszym modelem", OPUS),
        ("do analizy użyj Opusa", "użyj Opusa", OPUS),
        ("analysis on a stronger model please", "on a stronger model", OPUS),
        ("scenariusz niech zrobi Fable", "niech zrobi Fable", "claude-fable-5-2"),
    ],
)
def test_prosba_w_tej_wiadomosci_wygrywa_z_wyborem(praca, tekst, prosba, slug):
    assert decyzja(praca, prosba, slowa=(tekst,), dawne=("rób wszystko na Sonnecie",), wybrany=True).slug == slug


@pytest.mark.parametrize(
    ("slowa", "dawne", "prosba"),
    [
        (("zrób raport",), (), "użyj mocniejszego modelu"),  # Kamil dopisał to sam
        (("zrób raport",), ("użyj mocniejszego modelu",), "użyj mocniejszego modelu"),  # to była tamta prośba
        (("nie używaj mocniejszego modelu",), (), "używaj mocniejszego modelu"),
        (("> użyj mocniejszego modelu\nco o tym myślisz?",), (), "użyj mocniejszego modelu"),  # cytat
        (("zrób raport o sprzedaży",), (), "zrób raport"),  # prawdziwe słowa, ale nie o modelu
    ],
)
def test_co_nie_jest_prosba(praca, slowa, dawne, prosba):
    assert decyzja(praca, prosba, slowa=slowa, dawne=dawne, wybrany=True).powod == mocniejszy_model.WYBRANY


def test_bez_mocniejszego_i_przy_malym_limicie_zostaje_model_zlecenia(praca):
    assert decyzja(praca, model=OPUS).powod == mocniejszy_model.NIE_MA
    assert decyzja(praca, dostawca="lokalny").powod == mocniejszy_model.NIE_MA
    assert decyzja(praca, malo=True).powod == mocniejszy_model.MALO
    assert decyzja(praca, "użyj Opusa", slowa=("użyj Opusa",), malo=True).powod == mocniejszy_model.MALO


def test_malo_limitu(tmp_path):
    konto, odczyty = KontoNaDysku(tmp_path), []

    def malo(*procenty):
        if procenty:
            okna = [{"nazwa": str(i), "procent": x, "reset": time.time() + 999} for i, x in enumerate(procenty)]
            uzycie.zapisz(konto, okna)
        return mocniejszy_model.malo_limitu(konto, lambda: odczyty.append(1))

    assert not malo() and odczyty == [1]  # nic nie wiadomo, więc pytamy dostawcę; bez odpowiedzi nie blokujemy
    assert not malo(10, 79) and malo(10, 80) and malo(100)
    assert odczyty == [1]  # świeżych danych nie czytamy drugi raz


def test_ten_sam_model_nie_ocenia_swojej_pracy():
    assert druga_opinia.inny_model(CLAUDE, SONNET, frozenset({OPUS}))["slug"] == "claude-fable-5-2"
    assert druga_opinia.inny_model(CHATGPT, "gpt-9-terra")["slug"] == "gpt-9"
    assert druga_opinia.inny_model(CHATGPT, "gpt-9-terra", frozenset({"gpt-9"})) is None


# --- całe zlecenie ----------------------------------------------------------------------------------------------------
class KontoNaDysku:
    account_id = "a1"

    def __init__(self, k: Path):
        self.root = k


class Program:
    """Kamil zleca dwie części, jedną na mocniejszym modelu. `odrzuca`: błąd tego modelu; `po_pracy`: dopiero w trakcie."""

    obsluguje_system = True
    rownolegle_max = 4

    def __init__(self, *, proba=PROBA, prosba="", odrzuca="", po_pracy=False, opinia=False):
        self.proba = proba
        self.prosba, self.odrzuca, self.po_pracy, self.opinia = prosba, odrzuca, po_pracy, opinia
        self.zadania: list[RunRequest] = []

    def miejsca(self):
        return 1

    def run(self, acct, req: RunRequest):  # noqa: ARG002
        self.zadania.append(req)
        yield Event("session", data={"session_id": f"s-{req.model}"}, session_id=f"s-{req.model}")
        p = narzedzia._praca(req.mcp_token)
        if not req.pomocnik:
            czesci = [
                {"tytul": "Analiza", "polecenie": "trudne", "mocniejszy_model": True},
                {"tytul": "Dane", "polecenie": "zwykłe"},
            ]
            pole = {"prosba_o_model": self.prosba} if self.prosba else {"nie_wyszlo": self.proba}
            odp = [narzedzia.wywolaj(p, "pomocnicy_zlec", {"czesci": czesci, **pole})[0]]
            odp.append(narzedzia.wywolaj(p, "pomocnicy_wynik", {})[0])
            if self.opinia:
                odp.append(narzedzia.wywolaj(p, "druga_opinia", {"pytanie": "ile?", "wynik": "108"})[0])
            yield Event("tool_call", tool="pomocnicy_wynik")
            yield Event("text", text="\n".join(odp))
        elif self.odrzuca and req.model == OPUS:
            if self.po_pracy:
                yield Event("tool_call", tool="plik_czytaj")
            yield Event("error", data={"category": self.odrzuca})
            yield Event("done", data={"ok": False})
            return
        else:
            yield Event("text", text=f"wynik z {req.model}")
        yield Event("done", data={"ok": True})

    def czesc(self, polecenie: str) -> list[RunRequest]:
        return [z for z in self.zadania if z.pomocnik and z.prompt.startswith(polecenie)]


class Usluga(Uslugi):
    lokalnie = True

    def __init__(self, k: Path, ad):
        super().__init__()
        self.k, self.ad = k, ad

    def konto_do_pracy(self, dostawca=None, _konto=None):
        return ("claude", self.ad, KontoNaDysku(self.k)) if dostawca in (None, "claude") else None

    def zapewnij_pelny_program(self, _):
        return None

    def konto_dziala(self, _konto):
        pass

    def zalecane(self, *_):
        return SONNET, "medium"

    def ustawienia_pracy(self, _d, _k, model, wysilek):
        return model, wysilek


@pytest.fixture
def zlec(tmp_path, monkeypatch):
    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:1")
    monkeypatch.setattr(wykonawca.uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(wykonawca, "potrzebny_przeglad", lambda *_: False)
    monkeypatch.setattr(wykonawca.pamiec_wyciaganie, "warto", lambda *_: False)
    monkeypatch.setattr(wykonawca, "odnowa_limitu", lambda *_: None)

    def f(ad, tekst="porównaj dwie umowy", **kw):
        return wykonawca.wykonaj_tekst(
            tekst, usluga=Usluga(tmp_path, ad), katalog_pracy=tmp_path, slowa=(tekst,), **kw
        ).tekst  # fmt: skip

    return f


def test_jedna_czesc_na_mocniejszym_reszta_na_modelu_zlecenia(zlec):
    ad = Program()
    tekst = zlec(ad)
    ((trudna,), (zwykla,)) = ad.czesc("trudne"), ad.czesc("zwykłe")
    assert (trudna.model, trudna.effort) == (OPUS, "high")
    assert (zwykla.model, zwykla.effort) == (SONNET, "medium")
    assert trudna.max_seconds == pomocnicy.LIMIT_TRUDNEJ_S
    assert "Na mocniejszym modelu (Opus 5.6) idzie: „Analiza”" in tekst
    assert tekst.count("Tę część zrobił mocniejszy model: Opus 5.6. Powiedz to człowiekowi jednym zdaniem") == 1


def test_bez_prosby_i_bez_proby_calosc_zostaje_na_modelu_zlecenia(zlec):
    ad = Program(proba="")
    assert mocniejszy_model.BEZ_POWODU in zlec(ad)
    assert {z.model for z in ad.zadania} == {SONNET}


def test_model_wybrany_w_aplikacji_zostaje_a_prosba_go_zmienia(zlec):
    ad = Program()
    tekst = zlec(ad, model=SONNET)
    assert {z.model for z in ad.zadania} == {SONNET}
    assert mocniejszy_model.WYBRANY in tekst and "zrobił mocniejszy model:" not in tekst
    ad = Program(prosba="mocniejszym modelem")
    zlec(ad, "analizę zrób mocniejszym modelem", model=SONNET)
    assert ad.czesc("trudne")[0].model == OPUS


@pytest.mark.parametrize("blad", sorted(mocniejszy_model.WRACA))
def test_gdy_plan_go_nie_przyjmie_czesc_konczy_model_zlecenia(zlec, blad):
    ad = Program(odrzuca=blad)
    tekst = zlec(ad)
    assert [z.model for z in ad.czesc("trudne")] == [OPUS, SONNET]
    assert ad.czesc("trudne")[1].native_session is None
    assert tekst.count(f"wynik z {SONNET}") == 2
    assert "Zrobił ją model zlecenia, a nie mocniejszy" in tekst and "zrobił mocniejszy model:" not in tekst


def test_przerwany_w_trakcie_oddaje_prace_modelowi_zlecenia(zlec):
    ad = Program(odrzuca="rate_limit", po_pracy=True)
    tekst = zlec(ad)
    dalej = [z for z in ad.zadania if z.native_session == f"s-{OPUS}"]
    assert [z.model for z in dalej] == [SONNET] and dalej[0].prompt == pomocnicy.DALEJ
    assert tekst.count(f"wynik z {SONNET}") == 2


def test_odmowy_tresci_nie_obchodzimy_innym_modelem(zlec):
    ad = Program(odrzuca="content")
    zlec(ad)
    assert [z.model for z in ad.czesc("trudne")] == [OPUS]


def test_opinie_o_pracy_mocniejszego_daje_jeszcze_inny_model(zlec):
    ad = Program(opinia=True)
    zlec(ad)
    assert ad.zadania[-1].model == "claude-fable-5-2"


def test_po_przerwie_czesc_pamieta_model_a_konto_moze_byc_inne(tmp_path):
    pm = pomocnicy.Pomocnik(1, "Analiza", "trudne", trudnosc="trudna", mocniejszy=OPUS, zrobil="Opus 5.6")
    pm.wynik, pm.gotowy = "gotowe", True
    po = pomocnicy.Pomocnik.z_zapisu(pm.zapis(), None)
    assert (po.mocniejszy, po.zrobil) == (OPUS, "Opus 5.6") and "Opus 5.6" in po.opis()
    stary = {k: v for k, v in pm.zapis().items() if k not in ("mocniejszy", "zrobil", "bez_mocniejszego")}
    assert pomocnicy.Pomocnik.z_zapisu(stary, None).mocniejszy == ""  # ślad sprzed tej wersji
    assert (
        mocniejszy_model.na_start(Uslugi(CHATGPT), "chatgpt", None, OPUS, lambda: False).powod
        == mocniejszy_model.NIE_MA
    )
    assert mocniejszy_model.na_start(Uslugi(), "claude", None, OPUS, lambda: True).powod == mocniejszy_model.MALO
