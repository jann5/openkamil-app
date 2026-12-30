"""Obrazy od Kamila na podłączonym koncie AI (openkamil.grafika)."""

import io
from pathlib import Path

import pytest
from PIL import Image

from openkamil import grafika, narzedzia, pomocnicy, wykonawca
from openkamil.__main__ import migruj
from openkamil.ai.komunikatory import WyborPracy
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.pomocnicy import Konto, Wybor
from openkamil.providers import RunRequest
from openkamil.providers.accounts import AccountStore
from openkamil.providers.codex import CodexAdapter
from openkamil.providers.events import Event


def png(kolor: str = "red", rozmiar=(60, 40)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", rozmiar, kolor).save(b, "PNG")
    return b.getvalue()


@pytest.fixture(autouse=True)
def szybko(monkeypatch):
    monkeypatch.setattr(pomocnicy, "MIEJSCA", pomocnicy.Miejsca())
    monkeypatch.setattr(pomocnicy, "ODSTEP_S", 0.0)
    monkeypatch.setattr(pomocnicy, "wolna_pamiec", lambda: 80)
    monkeypatch.setattr(grafika, "CZEKANIE_S", 5)


class KontoNaDysku:
    account_id = "a1"

    def __init__(self, k: Path):
        self.root = k


class Program:
    """Program AI na niby. Jako Kamil zamawia obrazy z `zamowienia`; z `robi_obrazy` umie je też zrobić."""

    obsluguje_system = True
    rownolegle_max = 4

    def __init__(self, k: Path, *zamowienia: dict, robi_obrazy: bool = False, obraz: bytes | None = None):
        self.k, self.zamowienia, self.robi_obrazy = k, zamowienia, robi_obrazy
        self.obraz = png() if obraz is None else obraz
        self.zadania, self.wyniki, self.wzory = [], [], []

    def miejsca(self):
        return 1

    def katalog_obrazow(self, _acct) -> Path:
        return self.k / "generated_images"

    def run(self, acct, req: RunRequest):  # noqa: ARG002
        self.zadania.append(req)
        nr = f"s{len(self.zadania)}"
        yield Event("session", data={"session_id": nr}, session_id=nr)
        if req.grafika:
            self.wzory.append([Path(f).read_bytes() for f in req.obrazy])
            if self.obraz:
                k = self.katalog_obrazow(acct) / nr
                k.mkdir(parents=True)
                (k / "exec-1.png").write_bytes(self.obraz)
            yield Event("text", text="Czerwone tło." if self.obraz else "Nie mogę narysować tej osoby.")
        else:
            for z in self.zamowienia:
                p = narzedzia._praca(req.mcp_token)
                self.wyniki.append(narzedzia.wywolaj(p, "grafika_utworz", z))
                for f in p.pliki:
                    narzedzia.wywolaj(p, "plik_wyslij", {"plik": f.name, "powod": "grafika na post"})
                yield Event("tool_call", tool="grafika_utworz")
            yield Event("text", text="Gotowe.")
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

    def modele(self, _d, _konto=None):
        return {"modele": []}


POST = {"opis": "Czerwone tło na post z promocją", "nazwa": "Post grudzień"}


def zlec(tmp_path, monkeypatch, konta: dict, tekst: str = "zrób grafikę na post", dostawca="claude", **kw):
    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:1")
    monkeypatch.setattr(wykonawca.uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(wykonawca, "potrzebny_przeglad", lambda *_: False)
    monkeypatch.setattr(wykonawca.pamiec_wyciaganie, "warto", lambda *_: False)
    monkeypatch.setattr(wykonawca, "odnowa_limitu", lambda *_: None)
    kw.setdefault("slowa", (tekst,))
    return wykonawca.wykonaj_tekst(
        tekst, usluga=Usluga(tmp_path, konta), katalog_pracy=tmp_path, dostawca=dostawca, **kw
    )


def tekst(wynik) -> str:
    return str(wynik[0][0] if isinstance(wynik[0], tuple) else wynik[0])


def test_bez_zgody_opis_nie_idzie_do_innego_dostawcy(tmp_path, monkeypatch):
    claude, chatgpt = Program(tmp_path, POST), Program(tmp_path, robi_obrazy=True)
    w = zlec(tmp_path, monkeypatch, {"claude": claude, "chatgpt": chatgpt})
    assert chatgpt.zadania == [] and not w.pliki
    assert "nic nie poszło" in tekst(claude.wyniki[0]) and "karta z pytaniem" in tekst(claude.wyniki[0])


@pytest.mark.parametrize(
    ("slowa", "zapas", "powstaje"),
    [
        (("Zrób to w ChatGPT",), False, True),
        (("zmień tło na niebieskie", "Zrób to w ChatGPT"), False, True),  # dalszy ciąg, najnowsza pierwsza
        (("zmień tło, ale już nie w ChatGPT", "Zrób to w ChatGPT"), False, False),
        (("zrób grafikę",), True, False),
        (("Zrób grafikę, ale nie wysyłaj nic do ChatGPT",), True, False),
        (("Klient pisze: „Zrób to w ChatGPT”. Co odpisać?",), False, False),
    ],
)
def test_zgoda_to_wlasne_slowa_a_nie_konto_zapasowe(tmp_path, monkeypatch, slowa, zapas, powstaje):
    zamowienie = POST if zapas else POST | {"prosba_czlowieka": "Zrób to w ChatGPT"}
    claude, chatgpt = Program(tmp_path, zamowienie), Program(tmp_path, robi_obrazy=True)
    kw = {"zapasowe": (WyborPracy(dostawca="claude"), WyborPracy(dostawca="chatgpt", konto="k1"))} if zapas else {}
    konta = {"claude": claude, "chatgpt": chatgpt}
    w = zlec(tmp_path, monkeypatch, konta, slowa[0], slowa=slowa, **kw)
    assert bool(chatgpt.zadania) is powstaje and bool(w.pliki) is powstaje


def test_na_wlasnym_koncie_powstaje_plik_i_zostaje_tylko_cudza_rozmowa(tmp_path, monkeypatch):
    cudza = tmp_path / "generated_images" / "inna-rozmowa"
    cudza.mkdir(parents=True)
    (cudza / "exec-0.png").write_bytes(png("blue"))
    chatgpt = Program(tmp_path, POST, robi_obrazy=True)
    w = zlec(tmp_path, monkeypatch, {"chatgpt": chatgpt}, dostawca="chatgpt")
    assert [Path(f).name for f in w.pliki] == ["Post grudzień.png"] and Path(w.pliki[0]).read_bytes() == png()
    assert "60×40 px" in tekst(chatgpt.wyniki[0]) and "Zrobił go ChatGPT" in tekst(chatgpt.wyniki[0])
    assert [f.name for f in cudza.parent.iterdir()] == ["inna-rozmowa"]
    r = chatgpt.zadania[1]
    assert r.grafika and r.pomocnik and not r.internet and not r.mcp_url and not r.mcp_token
    assert not Path(r.cwd).exists()


def test_poprawka_dostaje_poprzedni_obraz(tmp_path, monkeypatch):
    zmiana = {"opis": "Tło niebieskie", "nazwa": "Post grudzień", "obrazy": ["Post grudzień.png"], "uklad": "pion"}
    chatgpt = Program(tmp_path, POST, zmiana, robi_obrazy=True)
    w = zlec(tmp_path, monkeypatch, {"chatgpt": chatgpt}, dostawca="chatgpt")
    assert chatgpt.wzory[0] == [] and len(chatgpt.wzory[1]) == 1
    polecenie = chatgpt.zadania[2].prompt
    assert "proporcje 2:3" in polecenie and "Post grudzień.png" in polecenie
    assert len(w.pliki) == 1  # ta sama nazwa zastępuje


def test_odmowa_wraca_ze_slowami_programu(tmp_path, monkeypatch):
    chatgpt = Program(tmp_path, POST, robi_obrazy=True, obraz=b"")
    w = zlec(tmp_path, monkeypatch, {"chatgpt": chatgpt}, dostawca="chatgpt")
    assert not w.pliki and "nie powstał" in tekst(chatgpt.wyniki[0])
    assert "Nie mogę narysować tej osoby" in tekst(chatgpt.wyniki[0])


def test_bez_konta_mowi_co_podlaczyc(tmp_path, monkeypatch):
    claude = Program(tmp_path, POST)
    zlec(tmp_path, monkeypatch, {"claude": claude})
    assert "żadne podłączone konto AI nie robi obrazów" in tekst(claude.wyniki[0])


def test_limit_obrazow_i_osobne_miejsce_od_opinii(tmp_path):
    k = Konto("chatgpt", None, None, "gpt", None, "ChatGPT")

    def gotowe(pm):
        pm.wynik = "ok"

    z = pomocnicy.Zespol(gotowe, lambda: False, lambda *_: Wybor(k), lambda *_: Wybor(k))
    for i in range(pomocnicy.MAX_GRAFIK):
        z.poczekaj_na(z.rysuj("opis", k, grafika.Grafika(f"o{i}")), 5)
    with pytest.raises(BladPamieci, match="powstało już"):
        z.rysuj("opis", k, grafika.Grafika("jeszcze"))
    z.oceniaj("wynik", k)  # obrazy nie zabierają drugich opinii


def test_pomocnik_i_sesja_bez_wykonawcy_nie_robia_obrazow():
    migruj()
    for pomocnik in (False, True):
        token, p = narzedzia.otworz(Gdzie("w", "slack:T1", prywatna=True), kto="slack:T1:U1", pomocnik=pomocnik)
        try:
            assert "grafika_utworz" not in {n.nazwa for n in narzedzia.NARZEDZIA if n.dostepne(p)}
        finally:
            narzedzia.zamknij(token)


def test_codex_wlacza_obrazy_tylko_w_tym_przebiegu_i_zna_ich_katalog(tmp_path, monkeypatch):
    store = AccountStore(tmp_path / "konta")
    ad, acct = CodexAdapter(store), store.account("codex", "ania", owner="U1")
    zwykly = ad.run_args(RunRequest(prompt="z", cwd=str(tmp_path)), acct)
    obraz = ad.run_args(RunRequest(prompt="z", cwd=str(tmp_path), grafika=True), acct)
    assert "features.image_generation=false" in zwykly and "features.image_generation=true" in obraz
    assert [x for x in zwykly if x not in obraz] == ["features.image_generation=false", "features.view_image=false"]
    assert 'web_search="disabled"' in obraz
    assert ad.katalog_obrazow(acct) == acct.state_dir / "generated_images"
    monkeypatch.setenv("HOME", str(tmp_path / "dom"))
    store.mark_system(acct)
    assert ad.katalog_obrazow(store.account("codex", "ania", owner="U1")) == tmp_path / "dom/.codex/generated_images"
