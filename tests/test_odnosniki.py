"""Link w odpowiedzi mówi, co się otworzy: surowe dane mają podpis, a adres z kluczem dostępu nie wychodzi."""

import threading
import time
from email.message import Message

import pytest

from openkamil import komputer, narzedzia, odnosniki, zrodla
from openkamil.kanaly.slack_format import na_slacka
from openkamil.pamiec import Gdzie

POGODA = "https://api.pogoda-przyklad.com/v1/forecast?latitude=49.6&daily=temperature_2m_max"
PROGRAM = 'import urllib.request as u\nurl = ("https://api.pogoda-przyklad.com/v1/forecast?"\n "latitude=49.6&daily=temperature_2m_max")\nprint(u.urlopen(url).read())'


@pytest.fixture
def siec(monkeypatch):
    """Adres -> (kod, typ, treść). Zwraca słownik do uzupełnienia i listę adresów, do których ktoś zajrzał."""
    strony = {POGODA: (200, "application/json; charset=utf-8", b'{"daily": {}}')}
    pytane = []

    def jedno(adres, koniec):
        pytane.append(adres)
        if adres not in strony:
            raise zrodla.Niedostepne("nie ma")
        kod, typ, dane, *dokad = strony[adres]
        n = Message()
        if typ:
            n["content-type"] = typ
        if dokad:
            n["location"] = dokad[0]
        return kod, n, dane

    monkeypatch.setattr(zrodla, "_jedno", jedno)
    monkeypatch.setattr(zrodla, "wlaczone", lambda: True)
    return strony, pytane


@pytest.mark.parametrize(
    ("przed", "po"),
    [
        (f"Źródła:\n- [Pogoda Przykład]({POGODA})", f"Źródła:\n- [Pogoda Przykład, surowe dane]({POGODA})"),
        (f"Dane są [tutaj]({POGODA}).", f"Dane są [tutaj (pogoda-przyklad.com), surowe dane]({POGODA})."),
        (f"Źródło: {POGODA}.", f"Źródło: [pogoda-przyklad.com, surowe dane]({POGODA})."),
        (
            f"Źródło: <{POGODA}|Prognoza>, stan na dziś",
            f"Źródło: [Prognoza (pogoda-przyklad.com), surowe dane]({POGODA}), stan na dziś",
        ),
        (f"Źródło: <{POGODA}>", f"Źródło: [pogoda-przyklad.com, surowe dane]({POGODA})"),
        (f"**{POGODA}**", f"**[pogoda-przyklad.com, surowe dane]({POGODA})**"),
        (f"[{POGODA}]({POGODA})", f"[pogoda-przyklad.com, surowe dane]({POGODA})"),
        (f"[Surowe dane, Pogoda Przykład]({POGODA})", f"[Surowe dane, Pogoda Przykład]({POGODA})"),
        (f"Polecenie:\n```\ncurl {POGODA}\n```", f"Polecenie:\n```\ncurl {POGODA}\n```"),
    ],
)
def test_link_do_surowych_danych_zostaje_z_podpisem(siec, przed, po):
    assert odnosniki.dla_czlowieka(przed, [PROGRAM], "Jaka będzie pogoda?") == po


@pytest.mark.parametrize(
    ("typ", "dane", "zostaje"),
    [
        ("text/html; charset=utf-8", b"<html>", True),
        ("application/xhtml+xml", b"<html>", True),
        ("application/pdf", b"%PDF", True),
        ("text/csv", b"a;b", True),
        ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK", True),
        ("image/svg+xml", b"<svg/>", True),
        ("text/plain", b"Regulamin", True),
        ("", b"12", True),
        ("application/json", b"{}", False),
        ("application/geo+json", b"{}", False),
        ("application/x-ndjson", b"{}", False),
        ("text/xml", b"<a/>", False),
        ("application/rss+xml", b"<rss/>", False),
        ("text/plain", b'{"a": 1}', False),
        ("", b"[1, 2]", False),
    ],
)
def test_liczy_sie_to_co_adres_oddaje(siec, typ, dane, zostaje):
    siec[0][POGODA] = (200, typ, dane)
    tekst = f"Źródło: [Pogoda Przykład]({POGODA})"
    assert (odnosniki.dla_czlowieka(tekst, [PROGRAM]) == tekst) is zostaje


def test_przekierowanie_i_blad_api(siec):
    strony, _ = siec
    a, b = "https://dane.przyklad.pl/a", "https://dane.przyklad.pl/b"
    strony[a] = (302, "", b"", "/strona")
    strony["https://dane.przyklad.pl/strona"] = (200, "text/html", b"<p>")
    strony[b] = (401, "application/json", b'{"error": "key"}')
    assert (
        odnosniki.dla_czlowieka(f"[Raport]({a}) i [Dane GUS]({b})", [a, b])
        == f"[Raport]({a}) i [Dane GUS (przyklad.pl), surowe dane]({b})"
    )


def test_nie_zaglada_tam_gdzie_kamil_nie_byl(siec):
    strony, pytane = siec
    link = "https://sklep.pl/potwierdz?kod=1"
    strony[link] = (200, "application/json", b"{}")
    assert odnosniki.dla_czlowieka(f"Kliknij {link}", [PROGRAM]) == f"Kliknij {link}"
    assert odnosniki.dla_czlowieka(f"Źródło: {POGODA}", []) == f"Źródło: {POGODA}"
    assert pytane == []


def _zapytane(siec, program, link):
    """Czy sprawdzanie zajrzało pod `link`, gdy Kamil brał dane programem `program`."""
    strony, pytane = siec
    strony[link] = (200, "application/json", b"{}")
    tekst = f"Potwierdź: {link}"
    zmienione = odnosniki.dla_czlowieka(tekst, [program]) != tekst
    assert pytane == ([link] if zmienione else [])
    return zmienione


@pytest.mark.parametrize(
    ("program", "link"),
    [
        ("https://firma.pl/api/kursy", "https://firma.pl/potwierdz?token=abc"),
        ("https://firma.pl/api/kursy", "https://firma.pl/api/kursy?token=abc"),
        ("https://firma.pl/api/kursy", "https://firma.pl/api/kursy/usun"),
        ("https://firma.pl/api/kursy", "https://firma.pl/api/kursy2"),
        ("https://firma.pl/index.php?p=kursy&id=4", "https://firma.pl/index.php?p=potwierdz&id=4"),
        ("https://firma.pl/", "https://firma.pl/?token=abc"),
        ('get(f"https://firma.pl/{co}")', "https://firma.pl/potwierdz"),
        ('get("https://firma.pl/" + co)', "https://firma.pl/potwierdz"),
        ('B = "https://firma.pl"\nget(f"{B}/api/{co}")', "https://firma.pl/potwierdz"),
        ('get(f"https://firma.pl/api/{co}/kursy")', "https://firma.pl/api/potwierdz"),
    ],
)
def test_link_z_tej_samej_strony_ktorego_kamil_nie_otwieral(siec, program, link):
    assert not _zapytane(siec, program, link)


@pytest.mark.parametrize(
    ("program", "link"),
    [
        ("https://firma.pl/api/kursy?od=2026-12-01", "https://firma.pl/api/kursy?od=2026-12-01"),
        ("curl -s 'https://firma.pl/api/kursy/' | head", "https://firma.pl/api/kursy"),
        ('get("https://firma.pl/api/kursy", params={"waluta": w, "dni": 7})', "https://firma.pl/api/kursy?dni=7"),
        ('get(f"https://firma.pl/api/kursy/{waluta}/ostatni")', "https://firma.pl/api/kursy/usd/ostatni"),
        ('get("https://firma.pl/api/kursy/%s" % w)', "https://firma.pl/api/kursy/usd"),
        ('get("https://firma.pl/api/kursy/" + w)', "https://firma.pl/api/kursy/usd"),
        ('get("https://firma.pl/api/{}".format(w))', "https://firma.pl/api/usd"),
        ('B = "https://firma.pl/api"\nget(f"{B}/kursy/{w}?format=json")', "https://firma.pl/api/kursy/usd?format=json"),
        ('B = "https://firma.pl"\nget(B + "/api/kursy?" + q)', "https://firma.pl/api/kursy"),
        ('B="https://firma.pl/api"; curl "$B/kursy?dni=$D"', "https://firma.pl/api/kursy?dni=7"),
        ('get("https://firma.pl/api?m=" + quote("Nowy Sącz"))', "https://firma.pl/api?m=Nowy%20S%C4%85cz"),
    ],
)
def test_adres_zlozony_przez_program_jest_sprawdzany(siec, program, link):
    assert _zapytane(siec, program, link)


@pytest.mark.parametrize("link", ["https://irma.pl/x", "https://firma.pl.zla.com/x", "https://api.firma.pl/x"])
def test_host_porownywany_w_calosci(siec, link):
    assert not _zapytane(siec, "https://firma.pl/x", link)


@pytest.mark.parametrize(
    ("odpowiedz", "slowa", "podpis"),
    [
        ("Średni kurs dolara to 4,15 zł. {}", "What is the rate?", "surowe dane"),
        ("The average rate for the last 5 days is 4.15. {}", "Jaki jest kurs?", "raw data"),
        ("4.15 {}", "What is the average rate of the dollar?", "raw data"),
        ("4.15 {}", "ok\nWhat is the average rate of the dollar?", "raw data"),
        ("4,15 {}", "Jaki jest kurs dolara?", "surowe dane"),
        ("4,15 {}", "", "surowe dane"),
    ],
)
def test_podpis_w_jezyku_odpowiedzi(siec, odpowiedz, slowa, podpis):
    assert odnosniki.dla_czlowieka(odpowiedz.format(POGODA), [PROGRAM], slowa) == odpowiedz.format(
        f"[pogoda-przyklad.com, {podpis}]({POGODA})"
    )


@pytest.mark.parametrize(
    "slowa", ["Podaj mi adres API", f"Co jest pod {POGODA}?", "Podaj link do dokładnie tego adresu"]
)
def test_prosba_o_dokladny_adres_nie_wymaga_hasla(siec, slowa):
    assert f"]({POGODA})" in odnosniki.dla_czlowieka(f"To {POGODA}", [PROGRAM], slowa)


DLUGI = (
    "https://api.pogoda-przyklad.com/v1/forecast?daily=" + ",".join(f"pole_{n}" for n in range(200)) + "&m=Łódź_(PL)"
)


def test_dlugi_adres_i_nawiasy_na_slacku(siec):
    siec[0][DLUGI] = siec[0][POGODA]
    md = odnosniki.dla_czlowieka(f"Źródło: {DLUGI}.", [DLUGI])
    caly = DLUGI.replace("(", "%28").replace(")", "%29")
    assert md == f"Źródło: [pogoda-przyklad.com, surowe dane]({caly})."
    assert na_slacka(md) == f"Źródło: <{caly.replace('&', '&amp;')}|pogoda-przyklad.com, surowe dane>."


TABELA = "| Miasto | Źródło |\n|---|---|\n| Kraków | {0} |\n| Łódź | {0} |"


@pytest.mark.parametrize(("dalej", "po"), [("", ""), ("\n\nKoniec.", "\n\nKoniec."), ("\nKoniec.", "\n\nKoniec.")])
def test_w_tabeli_nazwa_a_link_pod_nia(siec, dalej, po):
    md = odnosniki.dla_czlowieka("Oto dane:\n\n" + TABELA.format(f"[Pogoda Przykład]({POGODA})") + dalej, [PROGRAM])
    link = f"- [Pogoda Przykład, surowe dane]({POGODA})"
    assert md == f"Oto dane:\n\n{TABELA.format('Pogoda Przykład')}\n\n{link}{po}"
    slack = na_slacka(md)
    assert f"• <{POGODA.replace('&', '&amp;')}|Pogoda Przykład, surowe dane>" in slack
    assert "http" not in slack.split("```")[1]


def test_kod_w_komorce_nie_wylacza_tabeli(siec):
    md = odnosniki.dla_czlowieka(TABELA.format(f"`dane` {POGODA}"), [PROGRAM])
    assert md == f"{TABELA.format('`dane` pogoda-przyklad.com')}\n\n- [pogoda-przyklad.com, surowe dane]({POGODA})"


def test_tabela_bez_surowych_danych_i_tabela_w_kodzie_bez_zmian(siec):
    for tekst in (TABELA.format("[Strona](https://firma.pl)"), "```\n" + TABELA.format(POGODA) + "\n```"):
        assert odnosniki.dla_czlowieka(tekst, [PROGRAM]) == tekst


K = "a1b2c3d4e5f60718293a4b5c6d7e8f90"


@pytest.mark.parametrize(
    ("program", "adres"),
    [
        ('get(f"https://api.firma.pl/kursy?appid={KLUCZ}")', f"https://api.firma.pl/kursy?appid={K}"),
        (
            'get("https://api.firma.pl/kursy", params={"q": m, "api_key": k})',
            f"https://api.firma.pl/kursy?q=x&api_key={K}",
        ),
        ('get("https://api.firma.pl/kursy?token=" + t)', "https://api.firma.pl/kursy?token=abc"),
        ("curl 'https://jan:tajne@api.firma.pl/kursy'", "https://jan:tajne@api.firma.pl/kursy"),
        ('get("https://api.firma.pl/kursy", auth=("jan", h))', "https://jan:tajne@api.firma.pl/kursy"),
        ('get(f"https://api.firma.pl/v6/{API_KEY}/latest")', "https://api.firma.pl/v6/krotki/latest"),
        (f'API_KEY = "{K}"\nget(f"https://api.firma.pl/v6/{{x}}/latest")', f"https://api.firma.pl/v6/{K}/latest"),
        (f'API_KEY={K}; curl "https://api.firma.pl/v6/$x/latest"', f"https://api.firma.pl/v6/{K}/latest"),
        ('get(f"https://api.firma.pl/{co}?key={k}")', f"https://api.firma.pl/kursy?key={K}"),
        ('get(f"https://api.firma.pl/bot{t}/getMe")', "https://api.firma.pl/bot123456:AAbbCCddEEffGGhhIIjjKKll/getMe"),
    ],
)
def test_adres_z_kluczem_nie_wychodzi(siec, program, adres):
    dla = lambda t: odnosniki.dla_czlowieka(t, [program])  # noqa: E731
    dlaczego = "bez linku: w adresie jest klucz dostępu"
    assert dla(f"Źródło: {adres}.") == f"Źródło: firma.pl ({dlaczego})."
    assert dla(f"[Kursy]({adres}) i <{adres}|Kursy>") == f"Kursy (firma.pl; {dlaczego}) i Kursy (firma.pl)"
    assert dla(TABELA.format(adres)) == f"{TABELA.format('firma.pl')}\n\n- firma.pl ({dlaczego})"
    en = odnosniki.dla_czlowieka(f"The source of this is {adres}", [program])
    assert en == "The source of this is firma.pl (no link: the address contains an access key)"
    for wzor in ("```\ncurl {}\n```", "`{}`", "![Wykres]({})"):
        assert "***" in (w := dla(wzor.format(adres))) and w.startswith(wzor[0])
        assert not any(x in w for x in (K, "tajne", "abc", "krotki", "AAbb"))
    assert siec[1] == []


@pytest.mark.parametrize(
    "adres",
    [
        "https://api.firma.pl/kursy?code=EUR&state=CA",
        "https://api.firma.pl/kursy?author=Kowalski&keyword=ogrody",
        "https://api.firma.pl/kursy?key=EXR.D.USD",
        "https://api.firma.pl/kursy?api_key=DEMO_KEY",
        "https://api.firma.pl/kursy?api_key={KLUCZ}",
        "https://api.firma.pl/kursy?sort_key=effectiveDate",
    ],
)
def test_zwykly_parametr_i_wzor_to_nie_klucz(siec, adres):
    siec[0][adres] = (200, "application/json", b"{}")
    program = f'sort_key = "effectiveDate"\nget("{adres}")'
    assert odnosniki.dla_czlowieka(f"Źródło: {adres}", [program]) == f"Źródło: [firma.pl, surowe dane]({adres})"


def test_link_z_tokenem_ktory_kamil_tylko_podaje_zostaje(siec):
    tekst = "Potwierdź: https://firma.pl/potwierdz?token=abc"
    assert odnosniki.dla_czlowieka(tekst, ["https://firma.pl/api/kursy"]) == tekst and siec[1] == []


def test_klucz_nie_wychodzi_takze_bez_dostepu_do_internetu(siec, monkeypatch):
    monkeypatch.setattr(zrodla, "wlaczone", lambda: False)
    a = f"https://api.firma.pl/kursy?appid={K}"
    assert K not in odnosniki.dla_czlowieka(f"{a} i {POGODA}", [a, PROGRAM])
    assert odnosniki.dla_czlowieka(POGODA, [PROGRAM]) == POGODA and siec[1] == []


@pytest.mark.parametrize(
    "obrazek", ["![x]({a})", '![x]({a} "Wykres")', "[![x]({a})]({a})", "![]({a})", '<img src="{a}">']
)
def test_obrazek_zostaje_w_calosci(siec, obrazek):
    a = "https://firma.pl/api/a.png"
    siec[0][a] = (200, "application/json", b"{}")
    tekst = obrazek.format(a=a)
    assert odnosniki.dla_czlowieka(tekst, [a]) == tekst and siec[1] == []
    assert odnosniki.dla_czlowieka(f"{tekst} i {a}", [a]) == f"{tekst} i [firma.pl, surowe dane]({a})"


def test_wolna_strona_nie_trzyma_odpowiedzi(monkeypatch):
    koniec = threading.Event()
    monkeypatch.setattr(zrodla, "wlaczone", lambda: True)
    monkeypatch.setattr(zrodla, "_jedno", lambda *_: koniec.wait(10))
    monkeypatch.setattr(odnosniki, "SPRAWDZANIE_S", 0.1)
    start = time.monotonic()
    assert odnosniki.dla_czlowieka(f"Źródło: {POGODA}", [PROGRAM]) == f"Źródło: {POGODA}"
    assert time.monotonic() - start < 2
    koniec.set()


def test_wynik_programu_z_internetem_mowi_jak_podac_zrodlo(monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    monkeypatch.setattr(komputer, "wlaczone", lambda: True)
    w = komputer.Wynik(0, "21 stopni", 0.1)
    monkeypatch.setattr(komputer, "uruchom", lambda *_, **__: w)
    monkeypatch.setattr(komputer, "powloka", lambda *_, **__: w)
    token, p = narzedzia.otworz(Gdzie(autor="U1"))
    try:
        assert odnosniki.RADA not in narzedzia._kod_uruchom(p, {"kod": "print(21)"}) and p.skad_dane == []
        for f, a in ((narzedzia._kod_uruchom, "kod"), (narzedzia._powloka_uruchom, "polecenie")):
            assert odnosniki.RADA in f(p, {a: f"curl {POGODA}"})
        assert len(p.skad_dane) == 2
    finally:
        narzedzia.zamknij(token)


def test_otwarta_strona_trafia_do_zrodel_pracy():
    from openkamil import wykonawca as w
    from openkamil.providers import RunRequest
    from openkamil.providers.base import Event

    class Ad:
        def run(self, _acct, _req):
            yield Event("tool_call", tool="WebFetch", data={"builtin": True, "input": {"url": POGODA}})
            yield Event("tool_call", tool="WebSearch", data={"builtin": True, "input": {"query": "pogoda"}})
            yield Event("text", text="21 stopni")
            yield Event("done", data={"ok": True})

    req = RunRequest("Pogoda", ".")
    assert w._przebieg(Ad(), None, req, "claude").teksty == ["21 stopni"] and req.otwarte == [POGODA]
