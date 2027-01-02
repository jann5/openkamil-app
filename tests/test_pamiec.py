"""Pamięć, procedury i narzędzia Kamila (warstwy 3 i 4): zapis, widoczność, limity, historia i serwer MCP."""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import narzedzia, pamiec, zachowanie
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie

JA = Gdzie()
SLACK_JA = Gdzie("wlasciciel", "slack:T1")
SLACK_ANIA = Gdzie("slack:T1:UANIA", "slack:T1")
INNY_ZESPOL = Gdzie("slack:T2:UOLA", "slack:T2")


@pytest.fixture(autouse=True)
def baza():
    migruj()


def test_fakt_zapis_bez_duplikatow_i_poprawka():
    f = pamiec.zapisz_fakt(SLACK_ANIA, "Faktury wysyłamy do Oli")
    assert pamiec.zapisz_fakt(SLACK_ANIA, "faktury wysyłamy do oli").id == f.id
    assert [x.tekst for x in pamiec.fakty(SLACK_ANIA)] == ["Faktury wysyłamy do Oli"]
    assert "poprawiono" in pamiec.zmien_fakt(SLACK_ANIA, f.id, "Faktury wysyłamy do Oli i Piotra")
    assert pamiec.szukaj_faktow(SLACK_ANIA, "faktura")[0].tekst.endswith("Piotra")
    assert "usunięto" in pamiec.zmien_fakt(SLACK_ANIA, f.id, "")
    assert pamiec.fakty(SLACK_ANIA) == []


def test_widocznosc_osoba_zespol_i_aplikacja():
    pamiec.zapisz_fakt(SLACK_ANIA, "Ania woli krótkie maile", "osoba")
    pamiec.zapisz_fakt(SLACK_ANIA, "Raporty w piątki")
    pamiec.zapisz_fakt(INNY_ZESPOL, "Zespół 2 pracuje po angielsku")
    pamiec.zapisz_fakt(JA, "Firma nazywa się Przykład sp. z o.o. (dane przykładowe)")
    teksty = lambda g: {f.tekst for f in pamiec.fakty(g)}  # noqa: E731
    # Ania widzi swoje, swojego zespołu i wspólne; nie widzi drugiego zespołu.
    assert teksty(SLACK_ANIA) == {
        "Ania woli krótkie maile",
        "Raporty w piątki",
        "Firma nazywa się Przykład sp. z o.o. (dane przykładowe)",
    }
    # Właściciel w tym samym Slacku nie widzi osobistych faktów Ani.
    assert "Ania woli krótkie maile" not in teksty(SLACK_JA)
    # Aplikacja na komputer (bez zespołu) widzi fakty zespołów tej instalacji.
    assert {"Raporty w piątki", "Zespół 2 pracuje po angielsku"} <= teksty(JA)
    # Cudzego faktu nie da się zmienić.
    obcy = next(f for f in pamiec.fakty(INNY_ZESPOL) if "angielsku" in f.tekst)
    with pytest.raises(BladPamieci):
        pamiec.zmien_fakt(SLACK_ANIA, obcy.id, "")


@pytest.mark.parametrize("tekst", ["hasło: Tajne123", "karta 4111 1111 1111 1111", "klucz sk-abcdefghijklmnopqrstu"])
def test_sekrety_nie_trafiaja_do_pamieci(tekst):
    with pytest.raises(BladPamieci):
        pamiec.zapisz_fakt(JA, tekst)


@pytest.mark.parametrize(
    "tekst",
    ["Konto firmy: PL61 1090 1014 0000 0712 1981 2874", "Konto do przelewów 61109010140000071219812874"],
)
def test_numer_konta_firmy_to_nie_sekret(tekst):
    assert pamiec.zapisz_fakt(JA, tekst)
    with pytest.raises(BladPamieci):
        pamiec.zapisz_fakt(JA, tekst + ", karta 4111 1111 1111 1111")


@pytest.mark.parametrize(
    "tekst",
    [
        "Kod kreskowy kawy ziarnistej: 5901234123457",
        "Numer przesyłki 6200 1234 5678 9012 3456 7890",
        "Zamówienie w hurtowni nr 2026122200001234",
        "Telefony biura: 22 123 45 67 600 700 800",
    ],
)
def test_dlugi_numer_ktory_nie_jest_karta_da_sie_zapamietac(tekst):
    assert pamiec.zapisz_fakt(JA, tekst)


@pytest.mark.parametrize(
    "tekst", ["karta 4111-1111-1111-1111", "nr 12 4111 1111 1111 1111 123", "Amex 378282246310005", "4222222222222"]
)
def test_numer_karty_w_kazdym_zapisie_nie_trafia_do_pamieci(tekst):
    with pytest.raises(BladPamieci):
        pamiec.zapisz_fakt(JA, tekst)


def test_procedura_wersje_limit_przegladu_i_przywrocenie():
    tresc = "1. Zbierz liczby z tygodnia. 2. Podsumowanie na górze. 3. Wyślij szkic do Janka do akceptacji."
    with pytest.raises(BladPamieci):
        pamiec.zapisz_procedure(SLACK_JA, "raport tygodniowy", tresc)  # nowa bez opisu
    pamiec.zapisz_procedure(SLACK_JA, "raport tygodniowy", tresc, opis="cotygodniowy raport dla zespołu")
    mala = tresc.replace("na górze", "na samej górze, 3 zdania")
    assert "wersja 2" in pamiec.zapisz_procedure(SLACK_JA, "raport tygodniowy", mala, powod="krócej", przeglad=True)
    # Przegląd nie może przepisać procedury od zera; człowiek przez Kamila w zleceniu może.
    with pytest.raises(BladPamieci, match="25%"):
        pamiec.zapisz_procedure(SLACK_JA, "raport tygodniowy", "Coś zupełnie innego.", przeglad=True)
    assert "wersja 3" in pamiec.zapisz_procedure(SLACK_JA, "raport tygodniowy", "Coś zupełnie innego.")
    hist = pamiec.historia_procedury(SLACK_JA, "raport tygodniowy")
    assert [h["wersja"] for h in hist] == [3, 2, 1] and hist[2]["powod_zmiany_po"] == "krócej"
    pamiec.przywroc_procedure(SLACK_JA, "raport tygodniowy", 1)
    p = pamiec.czytaj_procedure(SLACK_JA, "raport tygodniowy")
    assert p.tresc == tresc and p.wersja == 4


def test_procedura_osoby_wygrywa_z_zespolowa():
    pamiec.zapisz_procedure(SLACK_ANIA, "mail do klienta", "Formalnie.", opis="maile do klientów")
    pamiec.zapisz_procedure(SLACK_ANIA, "mail do klienta", "Na ty, krótko.", opis="moje maile", zakres="osoba")
    assert pamiec.czytaj_procedure(SLACK_ANIA, "mail do klienta").tresc == "Na ty, krótko."
    assert pamiec.czytaj_procedure(SLACK_JA, "mail do klienta").tresc == "Formalnie."


def test_kontekst_pokazuje_pamiec_w_budzecie_i_procedury():
    fakty = [f"[{i}] (zespół) fakt numer {i} " + "x" * 200 for i in range(40)]
    blok = zachowanie.kontekst(fakty=fakty, procedury=[("raport", "co tydzień")], narzedzia=True)
    assert "[0] (zespół) fakt numer 0" in blok and "[39]" not in blok
    assert "starszych: pamiec_szukaj" in blok and "- raport: co tydzień" in blok
    assert zachowanie.PAMIEC_TAK in blok
    assert zachowanie.PAMIEC_NIE in zachowanie.kontekst()


# --- serwer MCP ---------------------------------------------------------------------------------------------------------
@pytest.fixture
def mcp():
    app = FastAPI()
    app.include_router(narzedzia.router)
    c = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))
    token, praca = narzedzia.otworz(SLACK_JA)
    n = iter(range(1, 1000))

    def rpc(metoda, params=None, tok=token):
        r = c.post(
            narzedzia.SCIEZKA,
            json={"jsonrpc": "2.0", "id": next(n), "method": metoda, "params": params or {}},
            headers={"Authorization": f"Bearer {tok}"},
        )
        return r

    def narzedzie(_narzedzie, /, **arg):
        wynik = rpc("tools/call", {"name": _narzedzie, "arguments": arg}).json()["result"]
        return wynik["content"][0]["text"], wynik["isError"]

    yield c, rpc, narzedzie, token, praca
    narzedzia.zamknij(token)


def test_mcp_initialize_lista_i_powiadomienia(mcp):
    c, rpc, _, token, _ = mcp
    r = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}).json()
    assert r["result"]["protocolVersion"] == "2025-06-18" and "tools" in r["result"]["capabilities"]
    pow_ = c.post(
        narzedzia.SCIEZKA,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert pow_.status_code == 202
    nazwy = [t["name"] for t in rpc("tools/list").json()["result"]["tools"]]
    # Narzędzie próbne jest wyłączone poza testem zgody, slack_napisz i teams_napisz są tylko w zleceniach ze swojego
    # komunikatora, a postep i pytania_zadaj w zleceniach ze Slacka albo Teams.
    # Pokazanie okna człowiekowi i Hasła Kamila są tylko w aplikacji OpenKamil (tu jej nie ma).
    tylko_w_aplikacji = (
        "przegladarka_pokaz_czlowiekowi",
        "przegladarka_czekaj_na_czlowieka",
        "przegladarka_zaloguj",
        "przegladarka_wpisz_haslo",
        "przegladarka_wpisz_kod",
        "przegladarka_hasla",
    )
    # kod_uruchom i przeglądarka zależą od komputera (piaskownica, przeglądarka); na Linuksie w CI ich nie ma.
    wylaczone = {t.nazwa for t in narzedzia.NARZEDZIA if t.wlaczone is not None and not t.wlaczone()}
    widoczne = tuple(
        n
        for n in narzedzia.BEZPOSREDNIE
        if n
        not in (
            "plik_dopisz",
            "slack_napisz",
            "teams_napisz",
            "telegram_napisz",
            "discord_napisz",
            "rozmowa_szukaj",
            "rozmowa_cala",  # poza Slackiem: u właściciela, gdy Slack jest podłączony (tu nie jest)
            "slack_szukaj",
            "slack_zareaguj",
            "postep",
            "pytania_zadaj",
            "pytania_odpowiedz",  # tylko gdy w innym wątku tej rozmowy czeka pytanie
            "wiedza_zapytaj",  # tylko w kanałach, które czyta ktoś spoza firmy
            "kanal_odpowiedz",
            "pomocnicy_zlec",  # pomocników daje wykonawca, a ta sesja jest bez niego
            "pomocnicy_wynik",
            "pomocnicy_dopisz",
            "czesc_zapisz",  # tylko pomocnik przy swojej części
            "druga_opinia",
            "specjalista_oddaj",  # sprawę oddaje wykonawca
            "grafika_utworz",
            "zbierz_odpowiedzi",  # tylko w Slacku
            "zbieranie_stan",
            "zbieranie_zakoncz",
            "prace_zatrzymaj",  # tylko gdy zlecenie zostawia prace w tle
            "osobne_zlecenie",  # zlecenie obok zakłada kolejka, a tej sesji tu nie ma
            "tablica_wystaw",
            "tablica_stan",
            "tablica_zamknij",
            "slack_kanal",
            "slack_kanal_pokaz",
            "zadanie_przydziel",
            "zadanie_stan",
            "lista_przypominaj",
            "rutyna_plik_dla_osoby",  # tylko w zatwierdzonej prośbie innej osoby
            "rutyna_bez_wiadomosci",  # tylko w uruchomieniu rutyny
            "rutyna_notatka",
            "rutyna_co_w_wyniku",
            "zgoda_cofnij",  # tylko gdy zlecenie ma słowa osoby
            "zgoda_zapisz",  # tak samo
            "przypomnienia_zaproponuj",  # tylko w rozmowie, nie w pracy w tle
            "procedura_zaproponuj",  # tylko przy pracy, o którą osoba prosi co najmniej trzeci raz
            *tylko_w_aplikacji,
        )
        and n not in wylaczone  # ekran i mac_polecenie: tylko na Macu właściciela (na Linuksie w CI wyłączone)
    )
    # Aplikacja ma własne rozmowa_szukaj (dawne_rozmowy.py), zapisane na liście dalej niż to ze Slacka.
    assert nazwy.count("rozmowa_szukaj") == 1
    assert tuple(n for n in nazwy if n != "rozmowa_szukaj") == widoczne and "procedura_przywroc" not in nazwy
    opis_szukaj = next(t for t in rpc("tools/list").json()["result"]["tools"] if t["name"] == "narzedzia_szukaj")
    assert "procedura_przywroc" in opis_szukaj["description"]  # model wie, co jest w katalogu
    assert c.get(narzedzia.SCIEZKA).status_code == 405


def test_mcp_bez_waznego_tokenu_albo_spoza_komputera(mcp):
    c, rpc, _, token, _ = mcp
    assert rpc("tools/list", tok="zly").status_code == 401
    obcy = TestClient(c.app, base_url="http://127.0.0.1", client=("192.168.1.20", 5000))
    r = obcy.post(
        narzedzia.SCIEZKA,
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 401
    narzedzia.zamknij(token)
    assert rpc("ping").status_code == 401  # po zleceniu token wygasa


def test_mcp_narzedzia_pamieci_i_katalogu(mcp):
    _, _, narzedzie, _, praca = mcp
    tekst, blad = narzedzie("pamiec_zapisz", tekst="Faktury wysyłamy do Oli")
    assert not blad and "Faktury wysyłamy do Oli" in tekst
    assert "Oli" in narzedzie("pamiec_szukaj", zapytanie="faktury")[0]
    tekst, blad = narzedzie("pamiec_zapisz", tekst="hasło: x123")
    assert blad and "hasło" in tekst
    tekst, blad = narzedzie("pamiec_zapisz")
    assert blad and "tekst" in tekst
    assert not narzedzie("procedura_zapisz", nazwa="raport", tresc="Podsumowanie na górze.", opis="raport")[1]
    assert "procedura_historia" in narzedzie("narzedzia_szukaj", zapytanie="historia procedury")[0]
    assert "wersja" in narzedzie("narzedzia_opisz", nazwa="procedura_przywroc")[0]
    lista, blad = narzedzie("narzedzia_wywolaj", nazwa="procedury_lista", argumenty={})
    assert not blad and "raport" in lista
    # Brak narzędzia mówi, co zrobić dalej (inne słowo, przeglądarka, podłączenie, szkic), bez listy usług.
    for wynik in (
        narzedzie("narzedzia_szukaj", zapytanie="gmail salesforce")[0],
        narzedzie("narzedzia_wywolaj", nazwa="gmail_wyslij")[0],
    ):
        assert "innym słowem" in wynik and "do skopiowania" in wynik and "salesforce" not in wynik.lower()
    assert {"pamiec_zapisz", "procedura_zapisz", "procedury_lista"} <= set(praca.uzyte)


def test_mcp_w_przegladzie_obowiazuje_limit_zmian():
    pamiec.zapisz_procedure(JA, "oferta", "Krok pierwszy. Krok drugi. Krok trzeci.", opis="oferty")
    token, praca = narzedzia.otworz(JA, przeglad=True)
    try:
        nowa = {"nazwa": "oferta", "tresc": "Inaczej całkiem."}
        nowa |= {"nie_zapamietywac": False, "tylko_to_polecenie": False}
        tekst, blad = narzedzia.wywolaj(praca, "procedura_zapisz", nowa)
        assert blad and "25%" in tekst
    finally:
        narzedzia.zamknij(token)


def test_narzedzia_maja_poprawne_schematy():
    for n in narzedzia.NARZEDZIA:
        s = n.schemat()
        json.dumps(s)
        assert set(s["required"]) <= set(s["properties"]) and n.opis


def test_codex_zatwierdza_z_gory_tylko_narzedzia_kamila(tmp_path):
    """codex exec odrzuca wywołania MCP, które czekają na zgodę; nasze zatwierdzamy w konfiguracji serwera kamil."""
    from openkamil.providers import RunRequest
    from openkamil.providers.accounts import AccountStore
    from openkamil.providers.codex import CodexAdapter

    store = AccountStore(tmp_path)
    ad = CodexAdapter(store, ["codex"])
    req = RunRequest(prompt="x", cwd=str(tmp_path), mcp_url="http://127.0.0.1:1/kamil/mcp")
    acct = store.account("codex", "a", "o")
    ad.prepare(req, acct)
    args = ad.run_args(req, acct)
    assert 'mcp_servers.kamil.default_tools_approval_mode="approve"' in args
    assert "approval_policy" not in " ".join(args)  # nie zmieniamy zasad dla innych narzędzi
    assert "default_tools_approval_mode" not in " ".join(
        ad.run_args(RunRequest(prompt="x", cwd="."), store.account("codex", "b", "o"))
    )
