"""Angielskie okno dostaje angielskie zdania serwera, a treść ludzi i polskie okno zostają bez zmian."""

import ast
import json
import re
from itertools import product
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.testclient import TestClient

from openkamil import jezyk_okna as j
from openkamil.providers import CopilotAdapter
from openkamil.teksty_en import KARTY, KAWALKI, ZDANIA

KOD = Path(j.__file__).parent
POLSKIE = re.compile(r"[ąćęłńóśźż]", re.I)


def _wzor(n: ast.AST) -> str | None:
    """Zdanie z kodu z `{}` w miejscach na wartości; None, gdy to zmienna."""
    if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tu":  # zdanie z osobną wersją na serwer
        return _wzor(n.args[0])
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = _wzor(n.left), _wzor(n.right)
        return (a or "{}") + (b or "{}") if a or b else None
    return None


def _bledy_api():
    for plik in sorted(KOD.rglob("*.py")):
        for n in ast.walk(ast.parse(plik.read_text())):
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "HTTPException":
                for a in [*n.args[1:], *(k.value for k in n.keywords if k.arg == "detail")]:
                    galezie = [a.body, a.orelse] if isinstance(a, ast.IfExp) else [a]
                    for g in galezie:
                        if (z := _wzor(g)) and re.search(r"[^\W\d_]", z.replace("{}", "")):
                            yield plik.relative_to(KOD).as_posix(), z


def test_kazdy_blad_api_ma_angielskie_zdanie():
    lista = {j._klucz(z) for z in ZDANIA}
    brak = {f"{plik}: {z}" for plik, z in _bledy_api() if j._klucz(z) not in lista}
    assert not brak, "Dopisz angielskie zdanie w src/openkamil/teksty_en.py:\n" + "\n".join(sorted(brak))


# Błędy, które okno pokazuje przez `HTTPException(…, str(e))`: tekst stoi przy wyjątku, nie przy HTTPException.
# Moduły, w których każdy błąd dochodzi do okna przy łączeniu usługi, i klasy błędów pokazywane skądkolwiek.
MODULY_OKNA = {"wiedza/mcp.py", "aplikacje/rdzen.py", "kanaly/telegram_api.py", "poczta/w_przegladarce.py"}
KLASY_OKNA = {
    "BladAi",
    "BladCDP",
    "BladDiscorda",
    "BladMowy",
    "BladPliku",
    "BladPolaczenia",
    "BladPuli",
    "BladSkrzynki",
    "BladTelegrama",
    "BladWarunku",
}


def _warianty(n: ast.AST) -> list[str]:
    """Każda wersja zdania: `x if … else y`, także w środku f-stringa, to dwa różne zdania."""
    if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tu":
        return _warianty(n.args[0])
    if isinstance(n, ast.IfExp):
        return _warianty(n.body) + _warianty(n.orelse)
    if isinstance(n, ast.JoinedStr):
        czesci = [
            _warianty(v.value) or ["{}"] if isinstance(v, ast.FormattedValue) else [v.value]  # type: ignore[attr-defined]
            for v in n.values
        ]
        return ["".join(c) for c in product(*czesci)]
    return [z] if (z := _wzor(n)) is not None else []


def _bledy_okna():
    for plik in sorted(KOD.rglob("*.py")):
        nazwa = plik.relative_to(KOD).as_posix()
        for n in ast.walk(ast.parse(plik.read_text())):
            if not (isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call) and n.exc.args):
                continue
            klasa = getattr(n.exc.func, "id", getattr(n.exc.func, "attr", ""))
            if klasa in KLASY_OKNA or (nazwa in MODULY_OKNA and klasa not in ("AssertionError", "HTTPException")):
                for z in _warianty(n.exc.args[0]):
                    # Doklejone na końcu gotowe zdanie (np. rada z innej listy) sprawdza się tam, gdzie powstaje.
                    z = re.sub(r"(?<=[.!?])(?: \{\})+$", "", z)
                    if re.search(r"[^\W\d_]", z.replace("{}", "")):
                        yield f"{nazwa}:{n.lineno}", z


def test_blad_z_wyjatku_tez_ma_angielskie_zdanie():
    lista = {j._klucz(z) for z in ZDANIA}
    brak = {
        f"{gdzie}: {z}"
        for gdzie, z in _bledy_okna()
        if j._klucz(z) not in lista and (POLSKIE.search(en := j.po_angielsku(z.replace("{}", "X1"))) or en == z)
    }
    assert not brak, "Dopisz angielskie zdanie w src/openkamil/teksty_en.py:\n" + "\n".join(sorted(brak))


@pytest.mark.parametrize(
    ("pl", "en"),
    [
        ("Nie znam adresu crm.firma.example (sprawdź pisownię).", "crm.firma.example (check"),
        ("Usługa nie wydała dostępu (HTTP 500).", "access (HTTP 500)."),
        ("Usługa nie wydała dostępu (HTTP 400, invalid_scope).", "access (HTTP 400, invalid_scope)."),
        (
            "Usługa odmówiła połączenia (HTTP 403). Spróbuj za chwilę, a jeśli to się powtórzy, poproś Kamila, żeby "
            "skorzystał z niej w swojej przeglądarce.",
            "refused the connection (HTTP 403). Try",
        ),
        (
            "W adresie jest klucz („appid”). Podaj adres bez niego, a w polu nagłówka wpisz „?appid”: klucz wpisany osobno "
            "trafi do sejfu i będzie dokładany do adresu.",
            "type “?appid” in",
        ),
    ],
)
def test_bledy_laczenia_po_angielsku(pl, en):
    wynik = j.po_angielsku(pl)
    assert en in wynik and not POLSKIE.search(wynik)


def test_zdania_nie_zgaduja_plci():
    """„zgodził(a) się” i „kliknąłeś/aś” piszemy bezosobowo albo w czasie teraźniejszym: „zgadza się”, „zgoda: Ania”."""
    zle = re.compile(r"\wł\(a\)|\w[łn]e?[aś]?\(aś\)|łeś/|łaś/")
    linie = (
        f"{p.relative_to(KOD)}:{i}: {w.strip()}"
        for p in sorted(KOD.rglob("*.py"))
        for i, w in enumerate(p.read_text().splitlines(), 1)
        if zle.search(w)
    )
    assert not (z := list(linie)), "Napisz bez zgadywania płci:\n" + "\n".join(z)


def test_podpisy_z_innych_modulow_maja_angielskie_nazwy():
    from openkamil import pamiec_firma, wspolne, zgoda

    for podpis in (*pamiec_firma.ETYKIETY.values(), *wspolne.NAZWY_TYPOW.values(), *zgoda._STAN.values()):
        assert j._klucz(podpis) in {j._klucz(k) for k in {**ZDANIA, **KAWALKI}}, podpis


@pytest.mark.parametrize("pl, en", [*ZDANIA.items(), *KAWALKI.items(), *KARTY.items()])
def test_lista_jest_spojna(pl, en):
    pl_z_listy, pl = pl, pl.replace("{=}", "{}")
    miejsca = pl.count("{}")
    numery = {int(n) for n in re.findall(r"\{(\d)\}", en)}
    assert (en.count("{}") == miejsca and not numery) or numery <= set(range(miejsca)), pl
    assert not POLSKIE.search(re.sub(r"„[^”]*”|“[^”]*”", "", en)), en
    assert "—" not in en
    if miejsca:
        assert pl_z_listy in {**KAWALKI, **KARTY} or not j.za_ogolny(pl), f"za ogólny wzór, złapie cudzy tekst: {pl}"
        assert "{}{}" not in pl


def test_nazwa_w_cudzyslowie_i_liczby_zostaja():
    wzor = next(z for z in ZDANIA if re.search(r"„\{\}”", z) and z.count("{}") == 1)
    wynik = j.po_angielsku(wzor.replace("{}", "Zadania na dziś"))
    assert "Zadania na dziś" in wynik and wynik != wzor.replace("{}", "Zadania na dziś")


def test_kilka_zdan_naraz_wszystkie_albo_zadne():
    a, b = [z for z in ZDANIA if "{}" not in z and z.endswith(".") and z.count(".") == 1][:2]
    assert j.po_angielsku(f"{a} {b}") == f"{ZDANIA[a]} {ZDANIA[b]}"
    mieszane = f"{a} Pani Ola prosi o fakturę."
    assert j.po_angielsku(mieszane) == mieszane


def _zlozone():
    """Zdania, które serwer składa z kawałków, prosto z funkcji, które je składają."""
    from openkamil import zgody
    from openkamil.rutyny import warunki, zgody_rutyn

    for kiedy in ("codziennie o 9:00", "w poniedziałki i środy o 8:30", "w pt. 18.12 o 15:30"):
        for co in [zgody_rutyn.co_przyjdzie(n, p) for n in (None, "Sprawdź tę listę") for p in (False, True)]:
            for mail in ((), ("ola@firma.test",), ("ola@firma.test", "jan@firma.test")):
                for prywatna, wlasne in ((True, False), (True, True), (False, False)):
                    yield "potwierdzenie", zgody_rutyn.potwierdzenie(kiedy, co, prywatna, mail=mail, wlasne=wlasne)
        for reszta in (
            "przypomnę tutaj w aplikacji, z powiadomieniem.",
            "zrobię to i dam wynik tutaj w aplikacji, z powiadomieniem.",
            "napiszę na #biuro bez pytania: „Raport”. Zmienisz to w Zaplanowanych.",
        ):
            yield "potwierdzenie", f"{kiedy[:1].upper()}{kiedy[1:]} {reszta}"
    for rodzaj in (zgody.MAIL, *zgody.DM, *zgody.WPISY):
        for odbiorcy in ((zgody.KAZDY,), ("ola@firma.test",), tuple(f"o{i}@firma.test" for i in range(7))):
            for rutyna in (None, "nr 3"):
                yield "opis", zgody._opis(rodzaj, odbiorcy, rutyna)
    for w in (
        {"rodzaj": "poczta"},
        {"rodzaj": "poczta", "od": "ola@firma.test"},
        {"rodzaj": "poczta", "od": "ola@firma.test", "temat": "Faktura"},
        {"rodzaj": "poczta", "temat": "Faktura"},
        {"rodzaj": "plik", "sciezka": "/dane/cennik.xlsx"},
        {"rodzaj": "strona", "adres": "https://firma.test/cennik"},
    ):
        yield "warunek", warunki.opis(w)
    yield (
        "podsumowanie",
        "Bez pytania w ostatnich 7 dniach (4):\n- 2× mail do ola@firma.test\n- 1× wpis\n- 1× wiadomość do Ciebie\n"
        "Na podstawie zgód nr 3, 5. Cofniesz każdą zgodę w aplikacji („Na co Kamil ma zgodę”) albo słowami "
        "„od teraz pytaj mnie”.",
    )


def test_zdania_zlozone_z_kawalkow_sa_cale_po_angielsku():
    zostalo = []
    for pole, pl in _zlozone():
        en = j.przetlumacz({pole: pl})[pole]
        reszta = re.sub(r"“[^”]*”|„[^”]*”", "", en)
        if (
            en == pl
            or POLSKIE.search(reszta)
            or re.search(r"\b(?:do Ciebie|do:|wynik|bez|mail na|tylko|rutyna)\b", reszta)
        ):
            zostalo.append(f"{pl}\n    -> {en}")
    assert not zostalo, "\n" + "\n".join(zostalo)


def _wiadomosci_programu():
    """Wszystko, co program sam pisze do osoby po powrocie do kopii, z kolejki i gdy praca stanęła."""
    from openkamil import kolejka, kopia_danych, powtorki, przerwanie
    from openkamil.rozmowa import obsluga

    pola = {
        "nr": 3,
        "ile": 2,
        "kiedy": "21.12.2026, 10:05",
        "tekst": "Zrób raport. Potem wyślij: Markowi „Cześć” i 3 pliki",
        "nazwy": "„Raport. Nowy”, „Wyślij: Ola”",
        "wyslane": "The post is in the channel #social",  # wynik działania tłumaczony osobno, przed wstawieniem
    }
    for m in (kolejka, kopia_danych):
        for nazwa, tekst in vars(m).items():
            if nazwa.isupper() and isinstance(tekst, str) and re.search(r" .*[.:](\n|$)", tekst):
                if not nazwa.startswith("NOTA_"):  # noty czyta model
                    yield tekst.format(**{k: pola[k] for k in re.findall(r"\{(\w+)\}", tekst)})
    yield powtorki.MOGLO_WYJSC
    yield obsluga.W_KOLEJCE.format(nr=2)
    P = przerwanie.Przerwanie
    for powod in (*przerwanie._ODSTEPY_MIN, przerwanie.CZAS):
        for reszta in ({}, {"ruszyla": True, "karty": 1, "pliki": ("a.pdf",), "etap": "Mam 12 z 20 umów. Są w pliku."}):
            admin = CopilotAdapter.zgoda_administratora if powod == przerwanie.FIRMA else None
            p = P(powod, "Claude", minuty=9, administrator=admin, **reszta)
            yield p.do_wlasciciela()
            yield p.tekst(None)
            yield p.tekst(None, przycisk=False)
            for kiedy in ("około 14:30", "jutro około 9:05", "18.12 około 9:05"):
                yield p.tekst(kiedy)
                yield p.tekst(kiedy, przycisk=False)
                yield p.tekst(kiedy, pewna=True, dlugo=True)
                yield p.tekst(kiedy, prywatnie=True)
            yield p.tekst_bez_kolejki("około 14:30")
            yield p.tekst_bez_kolejki("około 14:30", okno_wroci=False)


def test_wiadomosci_programu_sa_cale_po_angielsku():
    zostalo = []
    for pl in _wiadomosci_programu():
        en = j.po_angielsku(pl)
        reszta = re.sub(r"“.*”", "", en)  # w cudzysłowie są słowa człowieka i Kamila
        if en == pl or POLSKIE.search(reszta) or re.search(r"\b(?:nie|jest|się|sam|zlecenie|kopia)\b|„", reszta):
            zostalo.append(f"{pl}\n    -> {en}")
    assert not zostalo, "\n" + "\n".join(sorted(set(zostalo)))


def test_kropka_w_slowach_czlowieka_nie_dzieli_zdania():
    from openkamil import kolejka

    tresc = "Zrób raport. Potem wyślij: Markowi „Cześć. Do jutra.” i Oli"
    en = j.po_angielsku(kolejka.PO_KOPII.format(tekst=tresc) + kolejka.PO_KOPII_NIC)
    assert f"\n“{tresc}”\n" in en and en.startswith("I went back")
    uciete = "Napisz „Cześć. Do jut…"  # skrót uciął zamykający cudzysłów
    assert f"\n“{uciete}”\n" in j.po_angielsku(kolejka.PO_KOPII.format(tekst=uciete) + kolejka.PO_KOPII_NIC)


@pytest.mark.parametrize(
    "tekst", ["„Zrobione”\n„Dokończ”", "- Zrobione\n- Dokończ", "- i jeszcze 3\n„Tak”", "x. " * 4000]
)
def test_lista_i_cytat_bez_zdania_serwera_to_tresc_czlowieka(tekst):
    assert j.po_angielsku(tekst) == tekst


def test_pora_brzmi_tak_samo_jak_w_oknie():
    from openkamil.rutyny import pora, pora_en

    P = pora.Pora
    pory = [P(rodzaj=pora.CODZIENNIE, godzina=9), P(rodzaj=pora.DNI_ROBOCZE, godzina=16, minuta=30)]
    pory += [P(rodzaj=pora.TYGODNIOWO, godzina=8, dni=d) for d in ((0,), (1,), (2, 4), (0, 2, 4), (5, 6))]
    pory += [P(rodzaj=pora.MIESIECZNIE, godzina=8, minuta=5, dzien=d) for d in (1, 2, 3, 11, 22, pora.OSTATNI)]
    pory += [P(rodzaj=pora.TYGODNIOWO, godzina=8, dni=d, co=pora.CO_DWA) for d in ((1,), (0, 2, 4))]
    pory += [P(rodzaj=pora.MIESIECZNIE, godzina=8, dzien=d) for d in (-2, -4)]
    pory += [P(rodzaj=pora.CO_MINUT, co=c) for c in (15, 60, 120, 300, 720)]
    pory += [P(rodzaj=pora.JEDNORAZOWO, godzina=15, minuta=30, data=f"2026-12-{d}") for d in range(14, 21)]
    for p in pory:
        assert j.pora(p.opis()) == pora_en.opis(p), p.opis()
        if p.rodzaj != pora.JEDNORAZOWO:  # pole „Kiedy” oddaje serwerowi to, co okno pokazało
            assert pora.rozpoznaj(pora_en.opis(p)) == p


def test_krotki_kawalek_nie_rusza_calego_pola():
    assert j.po_angielsku("do klientów z Gdyni", True) == "do klientów z Gdyni"


# --- odpowiedzi -------------------------------------------------------------------------------------------------------
ZDANIE = "Za duże żądanie."


@pytest.fixture
def okno():
    api = FastAPI()
    api.add_middleware(j.JezykOkna)

    @api.get("/blad")
    def blad():
        raise HTTPException(413, ZDANIE)

    @api.get("/lista")
    def lista():
        return {
            "zadania": [{"kiedy": "codziennie o 9:00", "nazwa": ZDANIE, "polecenie": ZDANIE, "gdzie": "Zażółć"}],
            "tekst": "codziennie o 9:00",
            "liczba": 3,
        }

    @api.get("/duza")
    def duza():
        return {"detail": ZDANIE, "tresc": "ą" * j.MAX_ODPOWIEDZI}

    @api.get("/strumien")
    def strumien():
        return StreamingResponse(iter([json.dumps({"detail": ZDANIE}), "\n"]), media_type="application/x-ndjson")

    @api.get("/tekst")
    def tekst():
        return PlainTextResponse(ZDANIE)

    return TestClient(api)


def test_angielskie_okno_dostaje_angielskie_zdanie(okno):
    r = okno.get("/blad", headers={"Accept-Language": "en"})
    assert r.status_code == 413 and r.json() == {"detail": ZDANIA[ZDANIE]}
    assert int(r.headers["content-length"]) == len(r.content)


@pytest.mark.parametrize("jezyk", ["pl", "en-US,en;q=0.9", "", "de"])
def test_inne_okna_bez_zmian(okno, jezyk):
    assert okno.get("/blad", headers={"Accept-Language": jezyk}).json() == {"detail": ZDANIE}


def test_tresc_czlowieka_zostaje(okno):
    r = okno.get("/lista", headers={"Accept-Language": "en"}).json()
    assert r["zadania"] == [{"kiedy": "every day at 9:00", "nazwa": ZDANIE, "polecenie": ZDANIE, "gdzie": "Zażółć"}]
    assert r["tekst"] == "codziennie o 9:00"  # w polu z treścią krótkich kawałków nie ruszamy
    assert r["liczba"] == 3


def test_naglowek_karty_po_angielsku_a_slowa_czlowieka_doslownie():
    prosba = {"tytul": "Kamil potrzebuje: Popraw szkic", "opis": "x", "polecenie": None, "barwa": None}
    assert j.przetlumacz(prosba)["tytul"] == "Kamil needs: Popraw szkic"
    wybory = [{"klucz": "a", "nazwa": "Popraw szkic"}, {"klucz": "b", "nazwa": "Tylko dla Hurtowni Zorza"}]
    szkic = {"tytul": "Kamil potrzebuje: Notion", "co": "Oferta", "podglad": "Popraw szkic", "wybory": wybory}
    en = j.przetlumacz({"szkice": [szkic]})["szkice"][0]
    assert (en["tytul"], en["co"], en["podglad"]) == ("Kamil needs: Notion", "Oferta", "Popraw szkic")
    assert [w["nazwa"] for w in en["wybory"]] == ["Change draft", "Tylko dla Hurtowni Zorza"]
    zlecenie = {"tytul": "Kamil potrzebuje: Notion", "opis": "x"}  # nazwa zlecenia to słowa człowieka
    assert j.przetlumacz(zlecenie) == zlecenie


def test_karty_okna_maja_te_pola():
    """Po zmianie nazwy pola w API nagłówek karty po cichu wróciłby do polskiego."""
    from openkamil.ai.api import ProsbaApi, SzkicApi

    szkic, prosba = j.KARTY_OKNA
    assert szkic <= SzkicApi.model_fields.keys() and prosba <= ProsbaApi.model_fields.keys()


def test_strumien_plik_i_duza_odpowiedz_przechodza(okno):
    en = {"Accept-Language": "en"}
    assert ZDANIE in okno.get("/strumien", headers=en).json()["detail"]
    assert okno.get("/tekst", headers=en).text == ZDANIE
    duza = okno.get("/duza", headers=en)
    assert duza.json()["detail"] == ZDANIE and int(duza.headers["content-length"]) == len(duza.content)


def test_aplikacja_i_brama_maja_te_warstwe():
    from openkamil.app import utworz_api

    assert any(w.cls is j.JezykOkna for w in utworz_api().user_middleware)
    assert "add_middleware(JezykOkna)" in (KOD / "brama.py").read_text()
