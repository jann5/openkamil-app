"""Pliki w Teams: od osoby do Kamila (link do pobrania z rozmowy prywatnej) i od Kamila do osoby (karta zgody na plik,
po „Zezwól” wysyłka do OneDrive). Wszystko na atrapie; nic nie idzie do internetu."""

import pytest
from fastapi.testclient import TestClient

from openkamil.__main__ import migruj
from openkamil.kanaly.teams import (
    PLIK_WYSLANY,
    ZGODA_NA_PLIK,
    Konektor,
    TeamsKanal,
    adres_pliku_dozwolony,
    obsluz,
    obsluz_akcje,
    zalaczniki_z,
)
from openkamil.rozmowa import Miejsce, Odpowiedz, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa

from .atrapa_teams import ANIA, BARTEK, DM_ANI, KANAL, TENANT, AtrapaTeams, aktywnosc, plik_od, zgoda_na_plik


class Teams:
    def __init__(self, atrapa: AtrapaTeams, katalog):
        self.atrapa = atrapa
        self.kanal = TeamsKanal(Konektor(emulator=True))
        self.kanal.katalog_plikow = katalog / "teams-pliki"
        self.kanal.w_tle = lambda f: f()
        self.zlecenia: list[Zlecenie] = []
        self.widziane: list[dict[str, bytes]] = []  # pliki, które Kamil miał przy zleceniu
        self.wynik: str | Odpowiedz = "Gotowe."
        self.rozmowa = Rozmowa(self.kanal, self.wykonawca, uruchom=lambda f: f())

    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        pliki = {}
        if z.zalaczniki is not None:
            pliki = {p.name: p.read_bytes() for p in z.zalaczniki.iterdir()}
        self.widziane.append(pliki)
        return self.wynik

    def wyslij(self, a: dict) -> str:
        return obsluz(a, self.rozmowa, self.kanal)

    def teksty(self) -> list[str]:
        return [a.get("text") or "" for _, a in self.atrapa.wiadomosci()]


@pytest.fixture
def t(tmp_path):
    migruj()
    atrapa = AtrapaTeams()
    yield Teams(atrapa, tmp_path)
    atrapa.shutdown()
    atrapa.server_close()


def test_plik_z_wiadomosci_prywatnej_trafia_do_zlecenia(t):
    a = aktywnosc(t.atrapa, "1001", "Podsumuj ten raport", attachments=[plik_od(t.atrapa, "raport.csv", b"a;b\n1;2\n")])
    assert t.wyslij(a) == "zlecenie"
    assert t.widziane == [{"raport.csv": b"a;b\n1;2\n"}]
    assert t.zlecenia[0].uwagi == ()


def test_sam_plik_bez_tekstu_kamil_pyta_co_zrobic(t):
    a = aktywnosc(t.atrapa, "1001", "", attachments=[plik_od(t.atrapa, "faktury.xlsx", b"PK-xlsx")])
    t.wyslij(a)
    assert t.zlecenia == []  # nie zgaduje zadania
    assert t.teksty()[-1] == "Mam faktury.xlsx. Napisz, co mam z tym zrobić."


def test_plik_wyslany_chwile_przed_prosba_w_rozmowie_prywatnej(t):
    t.wyslij(aktywnosc(t.atrapa, "1001", "", attachments=[plik_od(t.atrapa, "umowa.txt", b"Umowa najmu")]))
    t.wyslij(aktywnosc(t.atrapa, "1002", "Streść umowę"))
    assert t.zlecenia[-1].tekst == "Streść umowę"
    assert t.widziane[-1] == {"umowa.txt": b"Umowa najmu"}


def test_plik_innej_osoby_nie_trafia_do_cudzego_zlecenia(t):
    inna = "a:dm-bartek"
    t.wyslij(
        aktywnosc(
            t.atrapa, "1001", "", autor=BARTEK, imie="Bartek", rozmowa=inna,
            attachments=[plik_od(t.atrapa, "pensje.csv", b"tajne")],
        )
    )  # fmt: skip
    t.wyslij(aktywnosc(t.atrapa, "1002", "Co masz?"))
    assert t.widziane[-1] == {}


def _png() -> bytes:
    import io

    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(b, "PNG")
    return b.getvalue()


def test_zdjecie_i_zip_trafiaja_do_zlecenia_bez_uwag(t):
    """ZIP-a plik_czytaj nie przeczyta, ale kod_uruchom go rozpakuje: plik idzie do pracy bez kagańca."""
    zdjecie = plik_od(t.atrapa, "paragon.jpg", b"\xff\xd8\xff\xe0JFIF")
    zip_ = plik_od(t.atrapa, "archiwum.zip", b"PK")
    t.wyslij(aktywnosc(t.atrapa, "1001", "Co tu jest?", attachments=[zdjecie, zip_]))
    assert t.widziane == [{"paragon.jpg": b"\xff\xd8\xff\xe0JFIF", "archiwum.zip": b"PK"}]
    assert not t.zlecenia[0].uwagi


def test_obraz_wklejony_bez_nazwy_dostaje_rozszerzenie_po_bajtach(t):
    t.atrapa.pliki["wklejony"] = _png()
    t.atrapa.pliki["dziwny"] = b"nie obraz"
    wklejony = {"contentType": "image/*", "contentUrl": f"{t.atrapa.adres}/pliki/wklejony"}
    dziwny = {"contentType": "image/*", "contentUrl": f"{t.atrapa.adres}/pliki/dziwny"}
    t.wyslij(aktywnosc(t.atrapa, "1001", "Co jest na zrzucie?", attachments=[wklejony, dziwny]))
    assert list(t.widziane[0]) == ["obraz.png"] and t.widziane[0]["obraz.png"] == _png()
    assert "Obrazu obraz nie rozpoznałem: poproś o JPG albo PNG" in " ".join(t.zlecenia[0].uwagi)


def test_obraz_z_bot_connectora_idzie_z_tokenem_tylko_do_microsoftu():
    """Obraz wklejony do rozmowy prywatnej leży w Bot Connectorze: token bota tylko pod adres Microsoftu."""
    from openkamil.kanaly.teams import Zalacznik

    zapytania = []

    class Odp:
        def __init__(self, tresc: bytes):
            self.tresc = tresc

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            return self.tresc if n < 0 else self.tresc[:n]

    def otworz(req, czas):  # noqa: ARG001
        zapytania.append(req)
        if "oauth2" in req.full_url:
            return Odp(b'{"access_token": "TOKEN-TESTOWY", "expires_in": 3600}')
        return Odp(b"\x89PNG\r\n\x1a\nobraz")

    k = Konektor(app_id="app", haslo="tajne", otworz=otworz)
    adres = "https://smba.trafficmanager.net/emea/v3/attachments/abc/views/original"
    assert k.pobierz_zalacznik(adres, 1000).startswith(b"\x89PNG")
    req = zapytania[-1]
    assert req.unredirected_hdrs["Authorization"] == "Bearer TOKEN-TESTOWY"  # nie pójdzie za przekierowaniem
    assert "Authorization" not in req.headers
    for zly in ("https://zly.example.com/v3/attachments/abc", "https://smba.trafficmanager.net/emea/v3/conversations"):
        with pytest.raises(OSError):
            k.pobierz_zalacznik(zly, 1000)

    kanal = TeamsKanal(k)
    z = Zalacznik(0, ANIA, DM_ANI, None, "obraz", "image/*", adres)
    assert kanal._pobierz(z).startswith(b"\x89PNG")

    class Centrala:  # łącze przez centralę nie ma tokenu bota
        emulator = False

    with pytest.raises(NotImplementedError):
        TeamsKanal(Centrala())._pobierz(z)


def test_plik_na_kanale_wymaga_graph_i_kamil_mowi_jak_obejsc(t):
    ref = {
        "contentType": "reference",
        "contentUrl": "https://contoso.sharepoint.com/sites/Zespol/x.pdf",
        "name": "x.pdf",
    }
    rozmowa = f"{KANAL};messageid=2001"
    t.wyslij(
        aktywnosc(
            t.atrapa, "2001", "zrób z tego tabelę", rodzaj="channel", rozmowa=rozmowa, wzmianka=True, attachments=[ref]
        )
    )
    uwagi = " ".join(t.zlecenia[0].uwagi)
    assert "x.pdf" in uwagi and "Microsoft Graph" in uwagi and "rozmowie prywatnej" in uwagi
    assert "przeglądarce" in uwagi and "https://contoso.sharepoint.com/sites/Zespol/x.pdf" in uwagi  # droga dalej
    assert "Uwaga: Pliku x.pdf" in t.teksty()[-1]


def test_html_zamiast_pliku_to_uwaga_a_nie_smieci(t):
    a = aktywnosc(
        t.atrapa, "1001", "Czytaj", attachments=[plik_od(t.atrapa, "oferta.pdf", b"<!DOCTYPE html><html>login")]
    )
    t.wyslij(a)
    assert t.widziane == [{}]
    assert "nie dał mi pobrać pliku oferta.pdf" in " ".join(t.zlecenia[0].uwagi)


def test_niebezpieczna_nazwa_pliku_zostaje_w_katalogu(t):
    zly = plik_od(t.atrapa, "x.txt", b"dane")
    zly["name"] = "../../etc/hasla.txt"
    t.wyslij(aktywnosc(t.atrapa, "1001", "Czytaj", attachments=[zly]))
    assert t.widziane == [{"hasla.txt": b"dane"}]


def test_kopia_tresci_html_i_karty_to_nie_pliki():
    a = {
        "type": "message", "id": "1", "conversation": {"id": DM_ANI, "conversationType": "personal"},
        "from": {"id": ANIA},
        "attachments": [
            {"contentType": "text/html", "content": "<p>hej</p>"},
            {"contentType": "application/vnd.microsoft.card.adaptive", "content": {}},
        ],
    }  # fmt: skip
    assert zalaczniki_z(a) == []


@pytest.mark.parametrize(
    "adres,emulator,wolno",
    [
        ("https://contoso.sharepoint.com/personal/a/x.csv", False, True),
        ("https://contoso-my.sharepoint.com/x", False, True),
        ("http://contoso.sharepoint.com/x", False, False),
        ("https://sharepoint.com.zly.pl/x", False, False),
        ("https://zly.pl/?sharepoint.com", False, False),
        ("http://127.0.0.1:9000/pliki/x", False, False),
        ("http://127.0.0.1:9000/pliki/x", True, True),
        ("file:///etc/passwd", True, False),
    ],
)
def test_adres_pliku_dozwolony(adres, emulator, wolno):
    assert adres_pliku_dozwolony(adres, emulator) is wolno


# --- od Kamila do osoby -----------------------------------------------------------------------------------------------
def karty_plikow(t: Teams) -> list[dict]:
    return [
        z for _, a in t.atrapa.wiadomosci() for z in a.get("attachments") or [] if z["contentType"] == ZGODA_NA_PLIK
    ]


def test_plik_od_kamila_karta_zgody_potem_wysylka_do_onedrive(t, tmp_path):
    gotowy = tmp_path / "zestawienie.xlsx"
    gotowy.write_bytes(b"PK-zestawienie")
    t.wynik = Odpowiedz("Zestawienie gotowe.", pliki=(gotowy,))
    t.wyslij(aktywnosc(t.atrapa, "1001", "Zrób zestawienie"))
    (karta,) = karty_plikow(t)
    assert karta["name"] == "zestawienie.xlsx" and karta["content"]["sizeInBytes"] == len(b"PK-zestawienie")
    assert t.teksty()[-1] == "Zestawienie gotowe."  # bez uwagi „nie udało się wysłać”
    kontekst = karta["content"]["acceptContext"]

    wynik = obsluz_akcje(zgoda_na_plik(t.atrapa, kontekst, nazwa="zestawienie.xlsx"), t.rozmowa, t.kanal)
    assert wynik == {}
    assert t.atrapa.wgrane == [("zestawienie.xlsx", b"PK-zestawienie", "bytes 0-13/14")]
    info = t.atrapa.wiadomosci()[-1][1]["attachments"][0]
    assert info["contentType"] == PLIK_WYSLANY and info["name"] == "zestawienie.xlsx"
    assert info["content"]["uniqueId"] == "u-9"
    assert not any(p.stat().st_size for p in (tmp_path / "teams-pliki").rglob("*") if p.is_file())  # treść nie zostaje

    # Drugie kliknięcie tej samej karty: Kamil mówi, że plik już jest, i nic nie wysyła.
    obsluz_akcje(zgoda_na_plik(t.atrapa, kontekst, nazwa="zestawienie.xlsx"), t.rozmowa, t.kanal)
    assert len(t.atrapa.wgrane) == 1
    assert t.teksty()[-1] == "Plik zestawienie.xlsx już wysłałem, jest w Twoim OneDrive."


def test_odrzucenie_pliku(t, tmp_path):
    gotowy = tmp_path / "oferta.pdf"
    gotowy.write_bytes(b"%PDF")
    t.wynik = Odpowiedz("Oferta gotowa.", pliki=(gotowy,))
    t.wyslij(aktywnosc(t.atrapa, "1001", "Zrób ofertę"))
    (karta,) = karty_plikow(t)
    obsluz_akcje(zgoda_na_plik(t.atrapa, karta["content"]["declineContext"], zezwol=False), t.rozmowa, t.kanal)
    assert t.atrapa.wgrane == []
    assert t.teksty()[-1] == "Dobrze, nie wysłałem pliku oferta.pdf."
    assert not any((tmp_path / "teams-pliki").iterdir())


def test_zly_kontekst_zgody_nie_dotyka_plikow(t, tmp_path):
    (tmp_path / "tajne").mkdir()
    (tmp_path / "tajne" / "x.txt").write_text("x")
    for kontekst in ({"plik": "../tajne"}, {"plik": ""}, "napis", {}):
        assert obsluz_akcje(zgoda_na_plik(t.atrapa, kontekst), t.rozmowa, t.kanal) == {}
    assert (tmp_path / "tajne" / "x.txt").exists() and t.atrapa.wgrane == []


def test_na_kanale_plik_od_kamila_nie_wychodzi_i_kamil_mowi_dlaczego(t, tmp_path):
    gotowy = tmp_path / "raport.pdf"
    gotowy.write_bytes(b"%PDF")
    t.wynik = Odpowiedz("Raport gotowy.", pliki=(gotowy,))
    rozmowa = f"{KANAL};messageid=2001"
    t.wyslij(aktywnosc(t.atrapa, "2001", "zrób raport", rodzaj="channel", rozmowa=rozmowa, wzmianka=True))
    assert karty_plikow(t) == []
    tekst = t.teksty()[-1]
    assert "nie udało mi się wysłać pliku do wątku" in tekst and "zgodzie administratora" in tekst
    assert "raport.pdf jest zapisany w OpenKamil" in tekst and "Raport gotowy." in tekst


def test_na_kanale_plik_idzie_do_rozmowy_prywatnej_zlecajacego(t, tmp_path):
    # Ania pisała już do Kamila prywatnie: plik z wątku na kanale dostaje tam jako kartę „Zezwól”.
    t.kanal.zapamietaj(aktywnosc(t.atrapa, "1000", "cześć"))
    gotowy = tmp_path / "oferta.pdf"
    gotowy.write_bytes(b"%PDF")
    t.wynik = Odpowiedz("Oferta gotowa.", pliki=(gotowy,))
    rozmowa = f"{KANAL};messageid=2101"
    t.wyslij(aktywnosc(t.atrapa, "2101", "zrób ofertę", rodzaj="channel", rozmowa=rozmowa, wzmianka=True))
    karty = [(r, z) for r, a in t.atrapa.wyslane for z in a.get("attachments") or [] if z["name"] == "oferta.pdf"]
    assert [r for r, _ in karty] == [DM_ANI]
    tekst = t.teksty()[-1]
    assert "wysłałem go Tobie w rozmowie prywatnej" in tekst and "Oferta gotowa." in tekst
    obsluz_akcje(
        zgoda_na_plik(t.atrapa, karty[0][1]["content"]["acceptContext"], nazwa="oferta.pdf"), t.rozmowa, t.kanal
    )
    assert [(n, b) for n, b, _ in t.atrapa.wgrane] == [("oferta.pdf", b"%PDF")]
    # Bartek nie pisał do Kamila prywatnie: jego plik zostaje na komputerze, Kamil mówi dlaczego.
    t.wyslij(
        aktywnosc(t.atrapa, "2201", "raport", rodzaj="channel", rozmowa=f"{KANAL};messageid=2201", wzmianka=True,
                  autor=BARTEK, imie="Bartek")
    )  # fmt: skip
    assert "zgodzie administratora" in t.teksty()[-1]


def test_wysylka_tylko_na_adres_onedrive(t, tmp_path):
    gotowy = tmp_path / "a.txt"
    gotowy.write_text("a")
    t.kanal.zapamietaj(aktywnosc(t.atrapa, "1000", ""))
    assert t.kanal.wyslij_pliki(Miejsce("teams", TENANT, DM_ANI, "1000"), (gotowy,)) is None
    kontekst = karty_plikow(t)[0]["content"]["acceptContext"]
    t.kanal.lacze = Konektor(emulator=False)  # prawdziwe Teams: wysyłka tylko na SharePoint po https
    obsluz_akcje(zgoda_na_plik(t.atrapa, kontekst, nazwa="a.txt"), t.rozmowa, t.kanal)
    assert t.atrapa.wgrane == []  # localhost to nie OneDrive
    assert next((tmp_path / "teams-pliki").iterdir()).is_dir()  # plik czeka, nic nie zginęło


def test_emulator_przyjmuje_zgode_na_plik(monkeypatch, tmp_path):
    from openkamil import config
    from openkamil.app import utworz_api
    from openkamil.kanaly import teams_lokalny

    monkeypatch.setenv("OPENKAMIL_TEAMS_EMULATOR", "1")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaTeams()
    try:
        kanal = TeamsKanal(Konektor(emulator=True))
        kanal.katalog_plikow = tmp_path
        monkeypatch.setattr(teams_lokalny, "_rozmowa", (Rozmowa(kanal, lambda z: "x", uruchom=lambda f: f()), kanal))
        klient = TestClient(utworz_api())
        r = klient.post("/api/messages", json=zgoda_na_plik(atrapa, {"plik": "nieznany-plik-123"}, zezwol=False))
        assert r.status_code == 200 and r.json() == {}
    finally:
        atrapa.shutdown()
        atrapa.server_close()
