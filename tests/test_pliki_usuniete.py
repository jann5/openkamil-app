"""„Usuń” na ekranie „Pliki”: plik znika człowiekowi i Kamilowi, ale przez 30 dni wraca jednym kliknięciem."""

import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import pliki_oddane, pliki_usuniete, pliki_zlecen
from openkamil.ai.api import router
from openkamil.config import ustawienia

H = {"X-OpenKamil": "1"}


@pytest.fixture
def okno():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1), headers=H)


def plik(klucz: str, tresc: bytes = b"x") -> str:
    p = ustawienia().katalog_danych / klucz
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(tresc)
    return klucz


def nazwy(okno) -> list[str]:
    return sorted(p["nazwa"] for p in okno.get("/ai/pliki").json())


def usun(okno, *klucze: str) -> dict:
    r = okno.post("/ai/pliki/usun", json={"klucze": list(klucze)})
    assert r.status_code == 200, r.text
    return r.json()


def test_usuniety_plik_znika_z_listy_i_wraca_na_to_samo_miejsce(okno):
    oferta, faktura = plik("pliki/z1/oferta.xlsx", b"oferta"), plik("zlecenia-aplikacji/z1/wejscie/faktura.pdf")
    plik("pliki/z1/umowa.docx")
    w = usun(okno, oferta, faktura)
    assert w["bledy"] == [] and nazwy(okno) == ["umowa.docx"]
    kosz = okno.get("/ai/pliki/usuniete").json()
    assert sorted(p["nazwa"] for p in kosz) == ["faktura.pdf", "oferta.xlsx"]
    assert all(p["zniknie"] - p["usunieto"] == 30 * 24 * 3600 for p in kosz)

    w = okno.post("/ai/pliki/przywroc", json={"id": [p["id"] for p in w["usuniete"]]}).json()
    assert w["bledy"] == [] and {p["klucz"] for p in w["przywrocone"]} == {oferta, faktura}
    assert okno.get("/ai/pliki/pobierz", params={"klucz": oferta}).content == b"oferta"
    assert okno.get("/ai/pliki/usuniete").json() == []
    assert list((ustawienia().katalog_danych / pliki_usuniete.KATALOG).iterdir()) == []


def test_kamil_nie_siega_po_usuniety_plik_a_po_przywroceniu_znowu_go_ma(okno):
    k = plik("pliki/z1/oferta.xlsx")
    dane = {"msgs": [{"kto": "kamil", "pliki": [{"klucz": k}]}]}
    dolaczony = plik("zlecenia-aplikacji/r1/wejscie/dane.csv")
    assert len(pliki_oddane.z_aplikacji("r1", dane)) == 2
    w = usun(okno, k, dolaczony)
    assert pliki_oddane.z_aplikacji("r1", dane) == [] and pliki_zlecen.wejscie("r1") is None
    okno.post("/ai/pliki/przywroc", json={"id": [p["id"] for p in w["usuniete"]]})
    assert len(pliki_oddane.z_aplikacji("r1", dane)) == 2


def test_klikniety_w_rozmowie_usuniety_plik_mowi_gdzie_jest(okno):
    k = plik("pliki/z1/oferta.xlsx")
    id_ = usun(okno, k)["usuniete"][0]["id"]
    r = okno.get("/ai/pliki/podglad", params={"klucz": k})
    assert r.status_code == 410 and "„Ostatnio usunięte”" in r.json()["detail"]
    assert okno.post("/ai/pliki/usun-na-zawsze", json={"id": [id_]}).json()["bledy"] == []
    assert okno.get("/ai/pliki/podglad", params={"klucz": k}).status_code == 404
    w = okno.post("/ai/pliki/przywroc", json={"id": [id_]}).json()
    assert w["przywrocone"] == [] and w["bledy"] == ["Tego pliku nie ma już w ostatnio usuniętych."]


def test_przywrocony_nie_nadpisuje_nowszego_o_tej_samej_nazwie(okno):
    k = plik("pliki/z1/oferta.xlsx", b"stara")
    id_ = usun(okno, k)["usuniete"][0]["id"]
    plik(k, b"nowa")
    w = okno.post("/ai/pliki/przywroc", json={"id": [id_]}).json()["przywrocone"]
    assert [p["nazwa"] for p in w] == ["oferta (2).xlsx"]
    assert okno.get("/ai/pliki/pobierz", params={"klucz": k}).content == b"nowa"
    assert okno.get("/ai/pliki/pobierz", params={"klucz": w[0]["klucz"]}).content == b"stara"


def test_klopot_z_jednym_nie_zatrzymuje_reszty(okno):
    w = usun(okno, "pliki/z1/nie-ma.pdf", plik("pliki/z1/a.pdf"), "pliki/z1/a.pdf")
    assert [p["nazwa"] for p in w["usuniete"]] == ["a.pdf"] and len(w["bledy"]) == 1


@pytest.mark.parametrize("klucz", ["../sejf.json", "/etc/hosts", "pliki/../sejf.json", "komputer/T1/x.txt", "pliki"])
def test_usunac_da_sie_tylko_plik_ze_zlecenia(okno, klucz):
    k = ustawienia().katalog_danych
    plik("komputer/T1/x.txt"), (k.parent / "sejf.json").write_text("{}")
    w = usun(okno, klucz)
    assert w["usuniete"] == [] and w["bledy"]
    assert (k / "komputer/T1/x.txt").exists() and (k.parent / "sejf.json").exists()


@pytest.mark.parametrize("id_", ["..", "../pliki", ".", "0123456789abcdeg"])
def test_na_zawsze_znika_tylko_to_co_jest_w_usunietych(okno, id_):
    plik("pliki/z1/a.pdf")
    for adres in ("usun-na-zawsze", "przywroc"):
        assert len(okno.post(f"/ai/pliki/{adres}", json={"id": [id_]}).json()["bledy"]) == 1
    assert nazwy(okno) == ["a.pdf"]


def test_zmieniony_opis_nie_wyprowadza_pliku_poza_zlecenia(okno):
    id_ = usun(okno, plik("pliki/z1/a.pdf"))["usuniete"][0]["id"]
    k = ustawienia().katalog_danych
    opis = k / pliki_usuniete.KATALOG / id_ / pliki_usuniete.OPIS
    for zly in ("../a.pdf", "pliki/../../a.pdf", "komputer/a.pdf", "/etc/a.pdf"):
        opis.write_text(json.dumps({"klucz": zly, "kiedy": time.time()}))
        assert okno.post("/ai/pliki/przywroc", json={"id": [id_]}).json()["przywrocone"] == []
    assert not (k.parent / "a.pdf").exists() and not (k / "komputer" / "a.pdf").exists()


def test_notatki_o_danych_znikaja_z_ostatnim_plikiem_usunietym_na_zawsze(okno):
    a, b = plik("pliki/z1/a.xlsx"), plik("pliki/z1/b.xlsx")
    plik("pliki/z1/.przepis/kroki.json", b"{}")
    notatki = ustawienia().katalog_danych / "pliki/z1/.przepis"
    ida, idb = (p["id"] for p in usun(okno, a, b)["usuniete"])
    okno.post("/ai/pliki/usun-na-zawsze", json={"id": [ida]})
    assert notatki.exists()  # b można jeszcze przywrócić i poprawiać
    okno.post("/ai/pliki/usun-na-zawsze", json={"id": [idb]})
    assert not notatki.exists()


def test_po_30_dniach_od_usuniecia_plik_znika_sam(okno):
    usun(okno, plik("pliki/z1/a.pdf"))
    przerwany = ustawienia().katalog_danych / pliki_usuniete.KATALOG / "0123456789abcdef"
    przerwany.mkdir()
    teraz = time.time()
    assert pliki_usuniete.porzadki(teraz + 29 * 24 * 3600) == 0 and len(pliki_usuniete.lista()) == 1
    assert pliki_usuniete.porzadki(teraz + 31 * 24 * 3600) == 1
    assert pliki_usuniete.lista() == [] and not przerwany.exists()


def test_tylko_z_okna_aplikacji(okno):
    k = plik("pliki/z1/a.pdf")
    obcy = TestClient(okno.app, base_url="http://localhost", client=("10.0.0.5", 1), headers=H)
    assert obcy.post("/ai/pliki/usun", json={"klucze": [k]}).status_code == 403
    assert obcy.get("/ai/pliki/usuniete").status_code == 403 and nazwy(okno) == ["a.pdf"]
