"""Dodatkowa tura (dalszy ciąg, „nie znalazłem”, sprawdzenie końca) nie gubi wyniku, który Kamil już miał."""

import pytest
from test_wykonawca import srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import uczenie_koniec as k
from openkamil import wykonawca as w
from openkamil.providers.events import Event

RAPORT = (
    "Wrocław: 14,50 EUR, 102 000 studentów (https://stat.example/wroclaw)\n"
    "Łódź: 11,20 EUR, 68 000 studentów (https://stat.example/lodz)\n"
    "Lublin: 10,90 EUR, 57 000 studentów (https://stat.example/lublin)"
)
UZUPELNIENIE = "Sprawdziłem jeszcze GUS: stopa bezrobocia zgadza się z raportem."


def test_samo_uzupelnienie_dochodzi_do_wyniku():
    calosc = k.calosc(RAPORT, UZUPELNIENIE)
    assert calosc.startswith(RAPORT) and calosc.endswith(UZUPELNIENIE)


def test_pelna_nowa_odpowiedz_zastepuje_poprzednia():
    # Te same dane w innym zapisie (spacja twarda, link Slacka, kropka zamiast przecinka) to nadal ten sam wynik.
    nowa = RAPORT.replace("102 000", "102\u00a0000").replace("14,50", "14.50").replace("(https", "<https")
    nowa = nowa.replace("wroclaw)", "wroclaw|GUS>") + "\nRanking: 1. Łódź"
    assert k.calosc(RAPORT, nowa) == nowa


@pytest.mark.parametrize("krotka", ["", "Teraz to zrobię.", "Nie znalazłem Adamczyka. Sprawdziłem 2 skrzynki."])
def test_odpowiedz_bez_wyniku_znika(krotka):
    assert k.calosc(krotka, UZUPELNIENIE) == UZUPELNIENIE


def test_liczby_z_sasiednich_kolumn_sa_osobne():
    assert k._fakty("2024 15 | 1 200,50\n37") == {"2024", "15", "120050", "37"}


def test_notatka_mowi_ze_czlowiek_nie_widzial_odpowiedzi():
    assert "nie zobaczył poprzedniej odpowiedzi" in k.notatka(k.Werdykt("kontynuuj", "ranking"), RAPORT)


def odpowiada(monkeypatch, u, tury: list[str]) -> list[str]:
    """Atrapa programu AI: kolejne tury tej samej sesji, każda po użyciu narzędzia."""
    polecenia = []

    def run(acct, req):
        polecenia.append(req.prompt)
        yield Event("session", session_id="s1", data={"session_id": "s1"})
        yield Event("tool_call", tool="strona_otworz")
        yield Event("text", text=tury[min(len(polecenia), len(tury)) - 1])
        yield Event("done", data={"ok": True})

    monkeypatch.setattr(u.adaptery["claude"], "run", run)
    return polecenia


def sedzia(monkeypatch, *werdykty):
    kolejne = iter(werdykty)
    monkeypatch.setattr(k, "ocen", lambda *a: next(kolejne, None))


def test_wykonawca_oddaje_wynik_z_poprzedniej_tury(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    polecenia = odpowiada(monkeypatch, u, [RAPORT, UZUPELNIENIE])
    monkeypatch.setattr(k, "warto_sprawdzic", lambda *a: True)
    sedzia(monkeypatch, k.Werdykt("kontynuuj", "bezrobocie"))
    wynik = w.wykonaj_tekst("porównaj miasta", usluga=u, katalog_pracy=d)
    assert len(polecenia) == 2
    assert RAPORT in wynik.tekst and UZUPELNIENIE in wynik.tekst


# Dodatkowa tura to rozmowa Kamila z nami. Człowiek dostaje z niej samą odpowiedź.
DOBRA = "Umowa z tarasem jest w folderze Umowy, plik taras.pdf. Aneksu nie znalazłem."


def test_nie_znalazlem_w_srodku_dobrej_odpowiedzi_nie_uruchamia_dodatkowej_tury(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    polecenia = odpowiada(monkeypatch, u, [DOBRA, "Zespół sprawdziłem, nie ma w nim innych Kamili."])
    sedzia(monkeypatch, k.Werdykt("oddane"))
    assert w.wykonaj_tekst("gdzie mam umowę", usluga=u, katalog_pracy=d).tekst == DOBRA
    assert len(polecenia) == 1


def test_gdy_sprawdzenie_nic_nie_zmienia_idzie_poprzednia_odpowiedz(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    polecenia = odpowiada(monkeypatch, u, [DOBRA, "Wynik jest ten sam co wcześniej. <bez_zmian/>"])
    jeszcze = k.Werdykt("kontynuuj", "data umowy")
    sedzia(monkeypatch, jeszcze, jeszcze)
    assert w.wykonaj_tekst("gdzie mam umowę", usluga=u, katalog_pracy=d).tekst == DOBRA
    assert len(polecenia) == 2  # po „bez zmian” sędzia nie pyta w kółko o to samo


def test_uwagi_do_sprawdzenia_zostaja_u_nas(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    nowa = f"{DOBRA} Podpisana 12 marca."
    odpowiada(monkeypatch, u, [DOBRA, f"Notatka ma rację.\n<dla_czlowieka>\n{nowa}\n</dla_czlowieka>\nGotowe."])
    sedzia(monkeypatch, k.Werdykt("kontynuuj", "data umowy"))
    assert w.wykonaj_tekst("gdzie i z kiedy jest umowa", usluga=u, katalog_pracy=d).tekst == nowa


@pytest.mark.parametrize(
    ("tekst", "dla"),
    [
        ("Zwykła odpowiedź.", "Zwykła odpowiedź."),
        ("Uwaga.\n<dla_czlowieka>A</dla_czlowieka>", "A"),
        ("<dla_czlowieka>Szkic</dla_czlowieka> poprawiam <dla_czlowieka>Całość</dla_czlowieka>", "Całość"),
        ("Uwaga. <dla_czlowieka>Bez końca", "Bez końca"),
        ("Bez początku</dla_czlowieka>", "Bez początku"),
        ("<bez_zmian/>", ""),
        ("<bez_zmian />\n<dla_czlowieka>Jednak nowa</dla_czlowieka>", "Jednak nowa"),
        ("<dla_czlowieka></dla_czlowieka>Tekst", "Tekst"),
    ],
)
def test_odpowiedz_dla_czlowieka_z_tekstu_modelu(tekst, dla):
    assert k.dla_czlowieka(tekst) == dla


def test_kazda_notatka_mowi_jak_oddac_odpowiedz():
    dalej = k.notatka(k.Werdykt("kontynuuj", "x"), RAPORT)
    zablokowane = k.notatka(k.Werdykt("zablokowane", "x", True), "Nie mogę.")
    for n in (dalej, zablokowane, k.z_koncowka("[OpenKamil: dokończ.]"), k.z_koncowka("dokończ.")):
        assert "<dla_czlowieka>" in n
    assert "<bez_zmian/>" in dalej and "<bez_zmian/>" not in zablokowane  # „nie mogę” wymaga próby, nie potwierdzenia
    assert dalej.endswith("]") and k.calosc(RAPORT, "") == RAPORT
