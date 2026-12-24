"""Przerwana praca od początku do końca: prawdziwa kolejka, prawdziwy wykonawca, program AI podstawiony.

Program zapowiada pracę, używa narzędzia i staje. Dla każdego powodu i obu dostawców osoba ma od razu przeczytać, co
się stało i kiedy Kamil wróci, zlecenie nie może być „gotowe”, a potem ma się samo dokończyć w tej samej sesji."""

import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import kolejka as kol
from openkamil import przerwanie
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Rodzaj, Zdarzenie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany

ETAP = "Sprawdzę foldery i poszukam wzmianki."
PROGRAM = {"claude": "claude", "chatgpt": "codex"}
NAZWA = {"claude": "Claude", "chatgpt": "ChatGPT"}
SEKUNDA = 1 / 60  # w minutach


class KanalZPrzyciskiem(Kanal):
    def __init__(self):
        super().__init__()
        self.przyciski: list[str | None] = []

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        self.przyciski.append(przycisk.etykieta if przycisk is not None else None)
        return super().odpisz(miejsce, tekst, wzmianka, przycisk)


@pytest.fixture
def praca(srodowisko, monkeypatch):  # noqa: F811
    """Uruchamia kolejkę z prawdziwym wykonawcą na podanym koncie."""
    c, u, d = srodowisko
    migruj()
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    monkeypatch.setattr(kol, "ZAPAS_LIMIT_S", 0)
    kolejki: list[kol.KolejkaZlecen] = []

    def uruchom(dostawca: str, limit: str = "pytaj", zapasowe: str | None = None):
        for x in filter(None, (dostawca, zapasowe)):
            zaloguj(c, u, x)
        dane = {"wybor": {"dostawca": dostawca, "konto": "lokalny"}, "limit": limit}
        if zapasowe:
            dane["zapasowe"] = {"dostawca": zapasowe, "konto": "lokalny"}
        r = c.put("/ai/komunikatory/slack", headers=H, json=dane)
        assert r.status_code == 200, r.text
        return nowa_kolejka()

    def nowa_kolejka():
        k = kol.KolejkaZlecen(naraz=2)
        kol._ustaw(k)
        kolejki.append(k)
        kanal = KanalZPrzyciskiem()
        rozmowa = Rozmowa(kanal, w.wykonawca(d, bramka=SimpleNamespace(bramka=lambda fn: fn)))
        k.zarejestruj(rozmowa)
        k.start()
        return k, kanal, rozmowa

    yield SimpleNamespace(uruchom=uruchom, nowa_kolejka=nowa_kolejka, c=c, u=u, d=d)
    for k in kolejki:
        k.zatrzymaj()
    kol._ustaw(None)


def dane() -> dict:
    with sesja() as s:
        return json.loads(s.query(ZlecenieWKolejce).one().dane)


def wznowienia(d) -> list[dict]:
    plik = d / "wznowienia.jsonl"
    return [json.loads(x) for x in plik.read_text().splitlines()] if plik.exists() else []


def limit_do(praca, monkeypatch, dostawca: str, za_s: float) -> None:
    """Godzina odnowienia tam, gdzie podaje ją dostawca: Claude w zdarzeniu zadania, ChatGPT w osobnym odczycie."""
    reset = int(time.time() + za_s)
    if dostawca == "claude":
        (praca.d / "odnowa").write_text(str(reset))
    else:
        okna = [{"nazwa": "5h", "procent": 100, "reset": reset}]
        monkeypatch.setattr(w.uzycie, "odczytaj_codex", lambda exe, env: (okna, "team"))


def stoi(kanal: Kanal, watek: str = "1.1", stan: str = kol.CZEKA) -> str:
    czekaj_az(lambda: list(stany().values()) == [stan] and kanal.teksty(watek), czas=20)
    (tekst,) = kanal.teksty(watek)
    return tekst


POWODY = {
    "LIMIT": "skończył się limit planu {}",
    "PLATNOSC": "{} odrzucił pracę z powodu planu lub płatności",
    "PRZECIAZENIE": "{} jest teraz przeciążony",
    "LOGOWANIE": "połączenie z kontem {} wygasło",
    "AWARIA": "program {} nagle przestał działać",
}


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
@pytest.mark.parametrize("powod", list(POWODY))
def test_kazde_przerwanie_mowi_prawde_i_samo_sie_wznawia(praca, monkeypatch, powod, dostawca):
    for p in przerwanie._ODSTEPY_MIN:
        monkeypatch.setitem(przerwanie._ODSTEPY_MIN, p, (3 * SEKUNDA,))
    if dostawca == "chatgpt" and powod != "LIMIT":
        monkeypatch.setattr(w.uzycie, "odczytaj_codex", lambda exe, env: None)
    k, kanal, r = praca.uruchom(dostawca)
    if powod == "LIMIT":
        limit_do(praca, monkeypatch, dostawca, 4)
    r.przyjmij(dm("1.1", "U_ANIA", f"STAJE_{powod} znajdź umowę ze wzmianką o tarasie"))
    tekst = stoi(kanal)
    dlaczego = POWODY[powod].format(NAZWA[dostawca])
    assert tekst.startswith(f"Nie skończyłem jeszcze tego zlecenia. {dlaczego[0].upper()}{dlaczego[1:]}")
    assert ETAP not in tekst  # sama zapowiedź nic człowiekowi nie mówi
    if powod == "LOGOWANIE":  # kolejka sama widzi, że konto wróciło, więc osoba nie musi niczego klikać
        assert tekst.endswith("a wrócę do tego sam („stop” anuluje).")
    elif powod == "PLATNOSC":
        assert tekst.endswith("a potem kliknij tutaj „Dokończ”.") and "sam" not in tekst.split()
    else:
        assert "około" in tekst  # godzina powrotu albo najbliższej próby
    assert kanal.przyciski == (["Dokończ"] if powod == "PLATNOSC" else [None])
    if powod == "LOGOWANIE":
        assert "Połącz ponownie" in tekst
        zaloguj(praca.c, praca.u, dostawca)  # osoba połączyła konto: dalej idzie samo
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=25)
    koniec = f"Umowa z tarasem to nr 7. Skończył {PROGRAM[dostawca]}."
    assert kanal.teksty("1.1") == [tekst, koniec]  # zapowiedź nigdy nie poszła jako odpowiedź
    (wz,) = wznowienia(praca.d)
    assert wz["sesja"] == f"sess-{PROGRAM[dostawca]}"
    assert "Nie rób drugi raz niczego, co coś wysłało" in wz["prompt"]
    assert list(praca.d.glob("zlecenie-*")) == []  # katalog sesji sprzątnięty po skończonej pracy


@pytest.mark.parametrize("dostawca,model", [("claude", "Sonnet 5.6"), ("chatgpt", "GPT-B")])
def test_konto_nie_przyjelo_modelu(praca, dostawca, model):
    """Osoba dowiaduje się, który to model i co dalej. Kamil sam go nie podmienia i nie próbuje w kółko."""
    k, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_MODEL znajdź umowę"))
    tekst = stoi(kanal, stan=kol.PRZERWANE)
    assert f"{NAZWA[dostawca]} nie przyjął modelu {model} na tym koncie" in tekst
    assert tekst.endswith("W aplikacji OpenKamil wybierz inny model, a potem kliknij tutaj „Dokończ”.")
    assert kanal.przyciski == ["Dokończ"]


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_odrzucona_tresc_to_nie_awaria_konta(praca, dostawca):
    """Ta sama treść nie przejdzie drugi raz, więc Kamil nie próbuje sam, tylko mówi, co człowiek może zmienić."""
    k, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_TRESC znajdź umowę"))
    tekst = stoi(kanal, stan=kol.PRZERWANE)
    assert f"{NAZWA[dostawca]} nie przyjął treści tej prośby." in tekst and "przestał działać" not in tekst
    assert tekst.endswith(
        "Napisz tę prośbę inaczej. Albo w aplikacji OpenKamil wybierz inne konto AI, a potem kliknij tutaj „Dokończ”."
    )
    assert kanal.przyciski == ["Dokończ"]


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_przekroczony_czas_czeka_na_dokoncz(praca, monkeypatch, dostawca):
    monkeypatch.setattr(w, "LIMIT_S", 3)
    monkeypatch.setattr(w, "MAX_CIAGOW_STEROWANE", 0)
    k, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_CZAS znajdź umowę"))
    tekst = stoi(kanal, stan=kol.PRZERWANE)
    assert "to za długo na jeden raz" in tekst and "Kliknij „Dokończ”" in tekst
    assert kanal.przyciski == ["Dokończ"]
    (id_,) = stany()
    k.dokoncz_zlecenie(id_, "slack:T1:U_ANIA")
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=20)
    assert kanal.teksty("1.1")[-1].startswith("Umowa z tarasem to nr 7.")
    assert wznowienia(praca.d)[0]["sesja"] == f"sess-{PROGRAM[dostawca]}"


def test_czekajace_zlecenie_przezywa_restart(praca, monkeypatch):
    k, kanal, r = praca.uruchom("claude")
    limit_do(praca, monkeypatch, "claude", 5)
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_LIMIT znajdź umowę"))
    assert "Wrócę do tego sam" in stoi(kanal)
    k.zatrzymaj()
    _, po, _ = praca.nowa_kolejka()  # aplikacja wstała od nowa
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=20)
    assert po.teksty("1.1") == ["Umowa z tarasem to nr 7. Skończył claude."]  # bez drugiej wiadomości o limicie
    assert wznowienia(praca.d)[0]["sesja"] == "sess-claude"


@pytest.mark.parametrize("glowne,zapas", [("claude", "chatgpt"), ("chatgpt", "claude")])
def test_konto_zapasowe_konczy_prace_przerwana_w_polowie(praca, monkeypatch, glowne, zapas):
    k, kanal, r = praca.uruchom(glowne, "zapasowe", zapas)
    limit_do(praca, monkeypatch, glowne, 3600)
    r.przyjmij(dm("1.1", "U_ANIA", f"STAJE_LIMIT@{PROGRAM[glowne]} znajdź umowę"))
    czekaj_az(lambda: list(stany().values()) == ["gotowe"], czas=20)
    assert kanal.teksty("1.1")[-1].endswith(f"Umowa z tarasem to nr 7. Skończył {PROGRAM[zapas]}.")
    assert not any(ETAP in t for t in kanal.teksty("1.1"))
    assert list(praca.d.glob("zlecenie-*")) == []


def test_brak_platnosci_bez_wyczerpanego_okna_to_nie_limit(praca, monkeypatch):
    """Ten sam tekst „out of credits” znaczy co innego, gdy okna limitu są wolne: wtedy czekanie nic nie da."""
    wolne = [{"nazwa": "5h", "procent": 12, "reset": time.time() + 3600}]
    monkeypatch.setattr(w.uzycie, "odczytaj_codex", lambda exe, env: (wolne, "team"))
    k, kanal, r = praca.uruchom("chatgpt")
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_LIMIT znajdź umowę"))
    tekst = stoi(kanal)
    assert "z powodu planu lub płatności" in tekst and "Sprawdź płatność w ustawieniach planu ChatGPT" in tekst


def test_stop_konczy_czekanie_i_sprzata_sesje(praca, monkeypatch):
    k, kanal, r = praca.uruchom("claude")
    limit_do(praca, monkeypatch, "claude", 3600)
    r.przyjmij(dm("1.1", "U_ANIA", "STAJE_LIMIT znajdź umowę"))
    stoi(kanal)
    assert len(list(praca.d.glob("zlecenie-*"))) == 1  # sesja czeka na powrót
    r.przyjmij(
        Zdarzenie("slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, "1.2", autor="U_ANIA", tekst="stop", prywatna=True)
    )
    czekaj_az(lambda: list(stany().values()) == [kol.ZATRZYMANE])
    assert list(praca.d.glob("zlecenie-*")) == [] and wznowienia(praca.d) == []


def test_program_ktory_ciagle_pada_nie_kreci_sie_w_kolko(praca, monkeypatch):
    monkeypatch.setitem(przerwanie._ODSTEPY_MIN, przerwanie.AWARIA, (SEKUNDA, SEKUNDA))
    k, kanal, r = praca.uruchom("claude")
    pada = w.Przebieg([], "other", True, "s1", False, ostatni=ETAP)
    monkeypatch.setattr(w, "_przebieg", lambda *a: pada)
    r.przyjmij(dm("1.1", "U_ANIA", "znajdź umowę"))
    czekaj_az(lambda: list(stany().values()) == [kol.PRZERWANE], czas=20)
    assert dane()["czekania"] == 3  # pierwsza próba i dwie kolejne, potem decyduje osoba
    assert "Kliknij „Dokończ”" in kanal.teksty("1.1")[-1] and kanal.przyciski[-1] == "Dokończ"


def test_w_opisie_sa_tylko_konkrety():
    assert przerwanie.konkret("Sprawdzę 3 foldery.") == przerwanie.konkret("Sprawdziłem foldery.") == ""
    assert przerwanie.konkret("Sprawdziłem 12 z 20 umów. Teraz sprawdzę resztę.") == "Sprawdziłem 12 z 20 umów."


def test_opis_mowi_co_juz_poszlo():
    p = przerwanie.Przerwanie(przerwanie.LIMIT, "Claude", ruszyla=True, dzialania=("Wpis jest na kanale #oferty",))
    assert "Już zrobione: Wpis jest na kanale #oferty. Wrócę do tego sam około 9:00" in p.tekst(
        "około 9:00", pewna=True
    )
    assert "Wpis jest na kanale #oferty. Są gotowe, nie powtarzaj ich." in p.nota()
    duzo = replace(p, dzialania=("a", "b", "c", "d", "e"))
    assert "Już zrobione: a; b; c; i jeszcze 2." in duzo.tekst(None) and "a; b; c; d; e" in duzo.nota()


def test_kolejna_nieudana_proba_nie_mowi_ze_nic_nie_zaczal(praca, monkeypatch):
    k, kanal, r = praca.uruchom("claude")
    kolejne = [
        w.Przebieg([], "auth", True, "s1", False, ostatni=ETAP),
        w.Przebieg([], "billing", False, "s1", False),
    ]
    monkeypatch.setattr(przerwanie, "_ODSTEPY_MIN", {przerwanie.LOGOWANIE: (0,), przerwanie.PLATNOSC: (60,)})
    monkeypatch.setattr(w, "_przebieg", lambda *a: kolejne.pop(0))
    r.przyjmij(dm("1.1", "U_ANIA", "znajdź umowę"))
    czekaj_az(lambda: len(kanal.teksty("1.1")) == 2, czas=20)
    assert all(t.startswith("Nie skończyłem jeszcze") for t in kanal.teksty("1.1"))


def test_gotowy_plik_zostaje_i_jest_w_opisie(praca, monkeypatch, tmp_path):
    """Jak w zgłoszeniu: paczka gotowa, potem konto odmawia. Plik ma dojść, a opis mówi, czego jeszcze brakuje."""
    paczka = tmp_path / "umowy.zip"
    paczka.write_bytes(b"zip")
    p = w.Przebieg([], "rate_limit", True, "s1", False, ostatni=ETAP)
    wynik = w._przerwana_praca(
        p,
        "",
        None,
        w.Wynik("", "claude", ok=False, pliki=(paczka,)),
        u=praca.u,
        konto=(None, SimpleNamespace(root=tmp_path), None),
        brakuje="",
        minuty=2,
        wznowienie=None,
    )
    assert wynik.pliki == (paczka,)
    assert "Już masz: umowy.zip." in wynik.tekst and ETAP not in wynik.tekst
    assert "umowy.zip" in wynik.przerwanie.nota()  # po powrocie nie robi jej drugi raz


@pytest.mark.parametrize(
    "tekst,kategoria",
    [
        ("Your workspace is out of credits. Add credits to continue.", "billing"),
        ("You've hit your usage limit. Upgrade or try again later.", "rate_limit"),
        ("5-hour limit reached", "rate_limit"),
        ("stream disconnected before completion", "overloaded"),
        ("API Error: 529 Overloaded", "overloaded"),
        ("401 Unauthorized", "auth"),
        ("X's safeguards flagged this message (https://www.anthropic.com/legal/aup).", "content"),
        ("Output blocked by content filtering policy", "content"),
        ("You've hit your usage limit. See our usage policy.", "rate_limit"),
        ("See our privacy policy for details.", "other"),
        ("Not flagged by the classifier.", "other"),
        ("Segmentation fault", "other"),
    ],
)
def test_powod_z_tresci_komunikatu(tekst, kategoria):
    from openkamil.providers.events import classify

    assert classify(tekst) == kategoria


def test_opis_mowi_ile_czesci_jest_gotowych_tez_po_angielsku():
    from openkamil import jezyk_okna

    p = przerwanie.Przerwanie(przerwanie.LIMIT, "Claude", ruszyla=True, czesci=(3, 5))
    tekst = p.tekst("około 9:00", pewna=True)
    assert "Gotowe 3 z 5 części, nie zrobię ich drugi raz." in tekst
    assert "3 of 5 parts are ready, and I won’t redo them." in jezyk_okna.po_angielsku(tekst)
    assert "części, nie zrobię" not in replace(p, czesci=(0, 5)).tekst(None)
    assert przerwanie.polacz(p, replace(p, czesci=(4, 5))).czesci == (4, 5)
