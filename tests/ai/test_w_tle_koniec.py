# ruff: noqa: F811  (fikstury z innych plików testów są też nazwami argumentów)
"""„Liczę w tle, wrócę z wynikiem” to prawdziwa odpowiedź, gdy program naprawdę działa: ani reguła zapowiedzi, ani
sprawdzenie końca nie każą Kamilowi czekać, odpytywać programu czy ustawiać przypomnienia."""

from types import SimpleNamespace

import pytest
from test_dlugie_zadania import program  # noqa: F401  (fikstura: udawany program AI)
from test_przerwana_praca import praca  # noqa: F401  (fikstura: prawdziwa kolejka i prawdziwy wykonawca)
from test_wykonawca import srodowisko  # noqa: F401  (fikstura)

from openkamil import kolejka as kol
from openkamil import komputer, narzedzia, zachowanie
from openkamil import wykonawca as w
from tests.test_kolejka_trwala import czekaj_az, dm, stany

ODPOWIEDZ = "Uruchomiłem to w tle. Teraz zbiorę wynik z programu i dam znać w tym wątku."


@pytest.mark.parametrize(
    ("dostawca", "prosba", "opis"),
    [
        ("claude", "pobierz cenniki trzech hurtowni oraz porównaj ceny", "pobieranie cenników"),
        ("chatgpt", "przelicz sprzedaż z całego roku oraz wskaż najsłabszy miesiąc", "przeliczanie sprzedaży"),
        ("claude", "spakuj zdjęcia z budowy oraz opisz, co na nich jest", "pakowanie zdjęć"),
    ],
)
def test_odpowiedz_o_programie_w_tle_idzie_od_razu(praca, program, monkeypatch, dostawca, prosba, opis):
    assert zachowanie.niedokonczone(ODPOWIEDZ)  # bez programu w tle reguła kazałaby iść dalej
    monkeypatch.setattr(komputer, "uruchom_w_tle", lambda *a, **k: SimpleNamespace(id="prog-1", opis=k.get("opis", "")))

    def krok(nr, req, p):
        if nr == 1:
            narzedzia._powloka_uruchom(p, {"polecenie": "licz", "w_tle": True, "opis": opis})
        return w.Przebieg([ODPOWIEDZ], uzyl=True, sesja="s-1")

    polecenia = program(krok)
    udawany, sedzia = w._przebieg, []

    def przebieg(ad, acct, req, *a):
        if not req.mcp_token and "Zlecenie człowieka" in req.prompt:
            sedzia.append(req.prompt)
            # Jak prawdziwy sędzia u testera: bez wiedzy o programie w tle uznaje, że praca nie jest skończona.
            if opis not in req.prompt:
                return w.Przebieg(['{"stan": "kontynuuj", "brakuje": "wynik albo przypomnienie"}'], sesja="obok")
        return udawany(ad, acct, req, *a)

    monkeypatch.setattr(w, "_przebieg", przebieg)
    _, kanal, r = praca.uruchom(dostawca)
    r.przyjmij(dm("1.1", "U_ANIA", prosba))
    czekaj_az(lambda: ODPOWIEDZ in kanal.teksty("1.1"), czas=20)
    czekaj_az(lambda: kol.PRACUJE not in stany().values())
    assert len(polecenia) == 1  # żadnej dodatkowej tury: człowiek dostaje odpowiedź od razu
    assert sedzia and opis in sedzia[0]  # sędzia dalej ocenia resztę prośby, ale wie o programie


def test_bez_programu_w_tle_zapowiedz_nadal_dostaje_dalszy_ciag(praca, program):
    """Sama obietnica bez działającego programu to nie wynik: reguła działa jak dotąd."""

    def krok(nr, req, p):
        return w.Przebieg(["Teraz zbiorę cenniki." if nr == 1 else "Gotowe."], uzyl=True, sesja="s-1")

    polecenia = program(krok)
    _, kanal, r = praca.uruchom("claude")
    r.przyjmij(dm("1.1", "U_ANIA", "pobierz cenniki"))
    czekaj_az(lambda: any("Gotowe." in t for t in kanal.teksty("1.1")), czas=20)
    assert len(polecenia) >= 2
