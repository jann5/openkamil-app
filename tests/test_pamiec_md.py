"""P6: pamięć Kamila jako pliki .md (Obsidian): eksport, wczytanie zmian, cofnięcie i kopia w katalogu danych."""

import base64
import io
import time
import unicodedata
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import config, pamiec, pamiec_api, pamiec_encje, pamiec_firma, pamiec_md
from openkamil.__main__ import migruj
from openkamil.pamiec import AKTUALNY, Gdzie

H = {"X-OpenKamil": "1"}
JA = Gdzie(autor="Ja")
JA_W_SLACKU = Gdzie("slack:T1:UJA", "slack:T1", autor="Ja")
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola")
ZABRONIONE = set('\\:*?"<>|#^[]')


class Zespol:
    def osoby(self):
        return [{"id": "UJA", "kanal": "slack", "zespol": "T1", "rola": "wlasciciel"}]


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: Zespol())
    yield
    pamiec_md.wylacz_kopie()


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(pamiec_api.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)


@pytest.fixture
def wiedza(tmp_path):
    """Fikcyjna firma: klient, fakty zespołu i prywatne, ustalenie, lekcja, procedura, dane firmy i cennik."""
    f = {
        "klient": pamiec.zapisz_fakt(JA, "Hurtownia Demo płaci przelewem w 14 dni.", encje=["klient: Hurtownia Demo"]),
        "zespol": pamiec.zapisz_fakt(JA, "Faktury wysyłamy do Oli."),
        "pref": pamiec.zapisz_fakt(JA, "Oferty piszemy krótko.", rodzaj="preferencja"),
        "moje": pamiec.zapisz_fakt(JA, "Wolę spotkania rano.", "osoba"),
        "ustalenie": pamiec.zapisz_fakt(
            JA,
            "Wysłać ofertę na nowy sklep",
            rodzaj="ustalenie",
            kto_obiecal="Ola",
            termin=datetime(2027, 1, 12, 12, tzinfo=UTC),
        ),
        "lekcja": pamiec.zapisz_fakt(JA, "W raporcie najpierw liczby, potem opis.", rodzaj="lekcja"),
        "slack": pamiec.zapisz_fakt(JA_W_SLACKU, "W Slacku raporty idą na kanał #raporty."),
        "ola": pamiec.zapisz_fakt(OLA, "Ola ma dentystę we wtorek.", "osoba"),
    }
    pamiec.zapisz_procedure(JA, "raport tygodniowy", "1. Zbierz liczby.\n2. Napisz podsumowanie.", opis="co piątek")
    pamiec_firma.ustaw_wszedzie({"nazwa": "Studio Przykład", "nip": "123-456-32-18", "styl": "krótko"}, autor="Ja")
    csv = tmp_path / "cennik.csv"
    csv.write_text("nazwa;cena netto;jednostka\nAudyt SEO;2500;szt.\nLogo | znak;3100;szt.\n", encoding="utf-8")
    pamiec_firma.importuj_cennik(JA, csv)
    return {k: v.id for k, v in f.items()}


def _gs():
    return pamiec_md.wlasciciel("Ty, w aplikacji")


def _nagl(tresc):
    return yaml.safe_load(tresc.split("---\n")[1])


def test_eksport_jak_obsidian(wiedza):
    pliki = pamiec_md.eksport(_gs())
    assert {"Pamięć Kamila.md", "Firma.md", "Wiedza zespołu.md", "Ustalenia.md", "Czego Kamil się nauczył.md"} <= set(
        pliki
    )
    assert "Prywatne/Moje notatki.md" in pliki
    assert "Klienci/Hurtownia Demo.md" in pliki
    assert "Procedury/raport tygodniowy.md" in pliki
    for sciezka, tresc in pliki.items():
        assert not any(c.startswith(".") for c in sciezka.split("/")), sciezka
        assert not ZABRONIONE & set(Path(sciezka).name), sciezka
        n = _nagl(tresc)
        assert n["source"] == "OpenKamil" and n["kamil_id"]
        assert "&" not in tresc.split("---\n")[1]  # bez kotwic YAML
        for k in ("created", "updated"):
            if k in n:
                assert len(str(n[k])) == 10 and str(n[k])[4] == "-"

    klient = pliki["Klienci/Hurtownia Demo.md"]
    assert _nagl(klient)["tags"] == ["kamil/klient"]
    assert f"- Hurtownia Demo płaci przelewem w 14 dni. ^f{wiedza['klient']}" in klient  # bez linku do samej siebie
    assert "[[Klienci/Hurtownia Demo|Hurtownia Demo]]" in pliki["Pamięć Kamila.md"]
    zespol = pliki["Wiedza zespołu.md"]
    assert f"- Faktury wysyłamy do Oli. ^f{wiedza['zespol']}" in zespol
    assert "## Preferencje" in zespol and f"^f{wiedza['pref']}" in zespol
    assert f"- W Slacku raporty idą na kanał #raporty. ^f{wiedza['slack']}" in zespol  # zespół w Slacku właściciela
    assert f"- Wolę spotkania rano. ^f{wiedza['moje']}" in pliki["Prywatne/Moje notatki.md"]
    assert (
        f"- [ ] Wysłać ofertę na nowy sklep · kto: Ola · do 2027-01-12 ^f{wiedza['ustalenie']}" in pliki["Ustalenia.md"]
    )
    assert f"^f{wiedza['lekcja']}" in pliki["Czego Kamil się nauczył.md"]
    assert "Ola ma dentystę" not in "".join(pliki.values())  # cudza pamięć prywatna nie wychodzi

    proc = pliki["Procedury/raport tygodniowy.md"]
    assert _nagl(proc)["opis"] == "co piątek"
    assert proc.endswith("# raport tygodniowy\n\n1. Zbierz liczby.\n2. Napisz podsumowanie.\n")
    firma = pliki["Firma.md"]
    assert "Nazwa: Studio Przykład" in firma and "NIP: 123-456-32-18" in firma
    assert "| Logo \\| znak |" in firma and "2\xa0500,00" in firma
    spis = pliki["Pamięć Kamila.md"]
    assert "[[Klienci/Hurtownia Demo|Hurtownia Demo]]" in spis and "[[Procedury/raport tygodniowy|" in spis

    z = zipfile.ZipFile(io.BytesIO(pamiec_md.do_zip(pliki)))
    assert "Pamięć Kamila/Klienci/Hurtownia Demo.md" in z.namelist()


def test_eksport_i_wczytanie_bez_zmian_nic_nie_zmienia(wiedza):
    w = pamiec_md.wczytaj(pamiec_md.eksport(_gs()), _gs())
    assert (w.zmienione, w.dodane, w.pominiete, w.uwagi) == (0, 0, [], [])
    assert w.bez_zmian >= 7


def test_poprawki_z_plikow_i_cofniecie_calosci(wiedza):
    pliki = pamiec_md.eksport(_gs())
    k = "Klienci/Hurtownia Demo.md"
    pliki[k] = pliki[k].replace("w 14 dni.", "w 21 dni.") + "- Kontakt: pani Ewa, tel. 000 000 000\n"
    pliki["Ustalenia.md"] = pliki["Ustalenia.md"].replace("- [ ] Wysłać", "- [x] Wysłać")
    pliki["Ustalenia.md"] += "- [ ] Zadzwonić do Hurtowni Demo · kto: Ja · do 2027-02-01\n"
    z = pliki["Wiedza zespołu.md"]
    z = z.replace(f"- Faktury wysyłamy do Oli. ^f{wiedza['zespol']}\n", "")  # usunięta linia niczego nie kasuje
    pliki["Wiedza zespołu.md"] = z + "- Biuro jest zamknięte w Wigilię.\n- Klucz do szafy mam ja #tylko-dla-mnie\n"
    pliki["Procedury/raport tygodniowy.md"] = pliki["Procedury/raport tygodniowy.md"].replace(
        "liczby.", "liczby z CRM."
    )
    pliki["Firma.md"] = (
        pliki["Firma.md"]
        .replace("Styl: krótko", "Styl: krótko i konkretnie")
        .replace("NIP: 123-456-32-18", "NIP: 999-999-99-99")
    )

    w = pamiec_md.wczytaj(pliki, _gs(), autor="Ty, w aplikacji")
    assert w.pominiete == [], w.pominiete
    assert w.zmienione == 4 and w.dodane == 4, (w.zmienione, w.dodane)
    assert any("NIP" in u for u in w.uwagi)

    teksty = {f.tekst: f for f in pamiec.fakty(JA)}
    assert "Hurtownia Demo płaci przelewem w 21 dni." in teksty
    assert "Faktury wysyłamy do Oli." in teksty
    assert teksty["Klucz do szafy mam ja"].zakres == "osoba"
    assert teksty["Biuro jest zamknięte w Wigilię."].zakres == "zespol"
    nowe = teksty["Zadzwonić do Hurtowni Demo"]
    assert (nowe.rodzaj, nowe.kto_obiecal, nowe.termin.date().isoformat()) == ("ustalenie", "Ja", "2027-02-01")
    assert next(f for f in pamiec.fakty(JA) if f.id == wiedza["ustalenie"]).zrobione
    assert "Kontakt: pani Ewa" in pamiec_encje.o_encji(JA, "Hurtownia Demo").tekst()
    assert "z CRM" in pamiec.czytaj_procedure(JA, "raport tygodniowy").tresc
    p = pamiec_firma.profil(JA)
    assert (p["styl"], p["nip"]) == ("krótko i konkretnie", "123-456-32-18")
    h = pamiec.historia_faktu(JA, wiedza["klient"])
    assert h["wersje"][0]["powod_zmiany"] == "poprawione w pliku .md"

    opis = pamiec_md.cofnij(w.kroki, _gs(), autor="Ty, w aplikacji")
    assert "Cofnięto" in opis and "Pominięto" not in opis
    teksty = {f.tekst for f in pamiec.fakty(JA)}
    assert "Hurtownia Demo płaci przelewem w 14 dni." in teksty
    assert not {"Biuro jest zamknięte w Wigilię.", "Klucz do szafy mam ja", "Zadzwonić do Hurtowni Demo"} & teksty
    assert not any("Kontakt: pani Ewa" in t for t in teksty)
    assert not next(f for f in pamiec.fakty(JA) if f.id == wiedza["ustalenie"]).zrobione
    assert pamiec.czytaj_procedure(JA, "raport tygodniowy").tresc == "1. Zbierz liczby.\n2. Napisz podsumowanie."
    assert pamiec_firma.profil(JA)["styl"] == "krótko"
    assert pamiec_md.wczytaj(pamiec_md.eksport(_gs()), _gs()).dodane == 0


def test_nie_zmieni_cudzego_ani_sekretu(wiedza):
    pliki = {
        "Wiedza zespołu.md": (
            f"## Fakty\n- Ola ma dentystę w środę. ^f{wiedza['ola']}\n- Nie ma mnie ^f999999\n"
            "- hasło: Tajne123 do panelu\n- Dla kilku osób #dla-wybranych\n"
        )
    }
    w = pamiec_md.wczytaj(pliki, _gs())
    assert (w.zmienione, w.dodane) == (0, 0)
    assert len(w.pominiete) == 4
    assert pamiec.historia_faktu(OLA, wiedza["ola"])["tekst"] == "Ola ma dentystę we wtorek."
    assert not any("Tajne123" in f.tekst for f in pamiec.fakty(JA))


def test_zapomniany_wpis_i_dwa_razy_ten_sam(wiedza):
    pamiec.zmien_fakt(JA, wiedza["zespol"], "")
    pliki = {
        "Wiedza zespołu.md": f"- Inny tekst ^f{wiedza['zespol']}\n",
        "Inne.md": f"- Faktury drugi raz ^f{wiedza['pref']}\n- Też ^f{wiedza['pref']}\n",
    }
    w = pamiec_md.wczytaj(pliki, _gs())
    assert any("zapomniany" in p for p in w.pominiete)
    assert any("kilku plikach" in u for u in w.uwagi)
    assert pamiec.historia_faktu(JA, wiedza["zespol"])["stan"] != AKTUALNY


def test_nowa_procedura_i_nowy_klient_z_pliku(wiedza):
    pliki = {
        "Procedury/odpowiedź na reklamację.md": "---\nopis: gdy klient się skarży\n---\n# odpowiedź na reklamację\n\n"
        "Przeproś, zaproponuj rozwiązanie.\n",
        "Klienci/Piekarnia Kłos.md": "# Piekarnia Kłos\n\nNotatki.\n\n- Zamawiają chleb na poniedziałki.\n",
        "Notatki/luźne.md": "Akapit bez listy niczego nie dodaje.\n",
    }
    w = pamiec_md.wczytaj(pliki, _gs())
    assert w.dodane == 2, w
    assert pamiec.czytaj_procedure(JA, "odpowiedź na reklamację").opis == "gdy klient się skarży"
    o = pamiec_encje.o_encji(JA, "Piekarnia Kłos")
    assert o.encja.rodzaj == "klient" and "chleb" in o.tekst()
    pamiec_md.cofnij(w.kroki, _gs())
    assert all(p.nazwa != "odpowiedź na reklamację" for p in pamiec.procedury(JA))


def test_limit_nowych_wpisow(wiedza, monkeypatch):
    monkeypatch.setattr(pamiec_md, "MAX_NOWYCH", 2)
    w = pamiec_md.wczytaj({"Wiedza zespołu.md": "- Jeden fakt.\n- Drugi fakt.\n- Trzeci fakt.\n"}, _gs())
    assert w.dodane == 2 and any("pierwsze 2" in u for u in w.uwagi)


def test_zip_ukryte_foldery_i_zle_pliki():
    bufor = io.BytesIO()
    with zipfile.ZipFile(bufor, "w") as z:
        z.writestr("Pamięć Kamila/Wiedza zespołu.md", "- A\n")
        z.writestr("Pamięć Kamila/.obsidian/workspace.md", "x")
        z.writestr("Pamięć Kamila/../poza.md", "x")
        z.writestr("Pamięć Kamila/obraz.png", "x")
    pliki = pamiec_md.z_przeslanych([("kopia.zip", bufor.getvalue())])
    assert list(pliki) == ["Wiedza zespołu.md"]
    assert list(pamiec_md.z_przeslanych([("Notatka.md", "﻿- B\n".encode())]).values()) == ["- B\n"]
    for zly in [("plik.exe", b"x"), ("zly.zip", b"nie zip"), ("cp.md", "zażółć".encode("cp1250"))]:
        with pytest.raises(pamiec.BladPamieci):
            pamiec_md.z_przeslanych([zly])


def test_nazwy_plikow():
    assert pamiec_md.nazwa_pliku('Klient: "A/B" #1 [x]') == "Klient A B 1 x"
    assert pamiec_md.nazwa_pliku(".ukryty") == "ukryty"
    assert pamiec_md.nazwa_pliku("CON") == "CON (plik)"
    assert pamiec_md.nazwa_pliku("") == "bez nazwy"


def test_kopia_nie_nadpisuje_cudzych_zmian(wiedza):
    folder = pamiec_md.folder_kopii()
    assert pamiec_md.odswiez_kopie(_gs())
    zespol = folder / "Wiedza zespołu.md"
    assert "Faktury wysyłamy do Oli." in zespol.read_text(encoding="utf-8")
    assert pamiec_md.stan_kopii().zmienione == []

    # Ktoś poprawił kopię w Obsidianie i dodał własną notatkę obok.
    zespol.write_text(zespol.read_text(encoding="utf-8") + "- Parking jest za budynkiem.\n", encoding="utf-8")
    (folder / "Moja notatka.md").write_text("Tylko tekst.\n", encoding="utf-8")
    assert pamiec_md.stan_kopii().zmienione == ["Moja notatka.md", "Wiedza zespołu.md"]
    pamiec.zapisz_fakt(JA, "Nowy fakt z rozmowy.")
    assert not pamiec_md.odswiez_kopie(_gs())  # bez decyzji człowieka kopia czeka
    assert "Parking" in zespol.read_text(encoding="utf-8")

    w = pamiec_md.wczytaj_kopie(_gs())
    assert w.dodane == 1
    tresc = zespol.read_text(encoding="utf-8")
    assert "Parking jest za budynkiem." in tresc and "^f" in tresc.split("Parking jest za budynkiem.")[1][:3]
    assert "Nowy fakt z rozmowy." in tresc
    assert (folder / "Moja notatka.md").exists()  # cudzy plik zostaje
    assert pamiec_md.stan_kopii().zmienione == []

    # Zapomniany klient znika z kopii; odrzucenie zmian przywraca wersję Kamila.
    pamiec_encje.zapomnij_encje(JA, "Hurtownia Demo")
    zespol.write_text("zepsute", encoding="utf-8")
    assert pamiec_md.odswiez_kopie(_gs(), wymus=True)
    assert not (folder / "Klienci/Hurtownia Demo.md").exists()
    assert "Faktury wysyłamy do Oli." in zespol.read_text(encoding="utf-8")


@pytest.mark.parametrize("nowa", ["Hurtownia żółw", unicodedata.normalize("NFD", "Hurtownia Żółw")])
def test_kopia_po_zmianie_samej_pisowni_nazwy(monkeypatch, nowa):
    """Na dysku Maca to ten sam plik: sprzątanie starej nazwy nie może zabrać świeżo zapisanej karty."""
    folder = pamiec_md.folder_kopii()
    for nazwa in ("Hurtownia Żółw", nowa):
        monkeypatch.setattr(pamiec_md, "eksport", lambda _, n=nazwa: {f"Klienci/{n}.md": f"# {n}\n"})
        assert pamiec_md.odswiez_kopie(_gs(), wymus=True)
    assert [p.name for p in (folder / "Klienci").iterdir()] == [f"{nowa}.md"]
    assert (folder / "Klienci" / f"{nowa}.md").read_text(encoding="utf-8") == f"# {nowa}\n"
    assert pamiec_md.stan_kopii().zmienione == []


def test_kopia_sama_po_zmianie(wiedza, monkeypatch):
    monkeypatch.setattr(pamiec_md, "OPOZNIENIE", 0.05)
    pamiec_md.wlacz_kopie()
    pamiec.zapisz_fakt(JA, "Zapis sam trafia do kopii.")
    plik = pamiec_md.folder_kopii() / "Wiedza zespołu.md"
    for _ in range(100):
        if plik.exists() and "Zapis sam trafia do kopii." in plik.read_text(encoding="utf-8"):
            break
        time.sleep(0.05)
    else:
        pytest.fail("kopia .md nie zapisała się po zmianie")
    pamiec_md.wylacz_kopie()


def test_api_pliki_md(api, wiedza):
    r = api.get("/ai/pamiec/pliki")
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r.json()["zip"])))
    assert r.json()["nazwa"].endswith(".zip") and r.json()["plikow"] == len(z.namelist())
    tresc = z.read("Pamięć Kamila/Wiedza zespołu.md").decode() + "- Dopisane w Obsidianie.\n"
    dane = base64.b64encode(tresc.encode()).decode()

    r = api.post("/ai/pamiec/pliki", json={"pliki": [{"nazwa": "Wiedza zespołu.md", "dane": dane}]})
    assert r.status_code == 200, r.text
    assert r.json()["dodane"] == 1 and "nowe: 1" in r.json()["opis"]
    assert any(f["tekst"] == "Dopisane w Obsidianie." for f in api.get("/ai/pamiec").json()["fakty"])
    r = api.post("/ai/pamiec/pliki/cofnij", json={"kroki": r.json()["cofnij"]})
    assert r.status_code == 200, r.text
    assert not any(f["tekst"] == "Dopisane w Obsidianie." for f in api.get("/ai/pamiec").json()["fakty"])

    assert api.post("/ai/pamiec/pliki", json={"pliki": [{"nazwa": "x.exe", "dane": dane}]}).status_code == 400
    assert api.post("/ai/pamiec/pliki", json={"pliki": [{"nazwa": "x.md", "dane": "%%%"}]}).status_code == 400

    r = api.post("/ai/pamiec/kopia/odswiez")
    assert r.status_code == 200 and r.json()["zmienione"] == [] and r.json()["zapisano"]
    plik = Path(r.json()["folder"]) / "Wiedza zespołu.md"
    plik.write_text(plik.read_text(encoding="utf-8") + "- Z kopii.\n", encoding="utf-8")
    assert api.get("/ai/pamiec/kopia").json()["zmienione"] == ["Wiedza zespołu.md"]
    r = api.post("/ai/pamiec/kopia/wczytaj")
    assert r.status_code == 200 and r.json()["dodane"] == 1
    assert api.get("/ai/pamiec/kopia").json()["zmienione"] == []

    obca = api.get("/ai/pamiec/pliki", headers={"Origin": "https://example.com"})
    assert obca.status_code == 403


def test_lekcja_o_zgodzie_z_pliku_pominieta(wiedza):
    pliki = pamiec_md.eksport(_gs())
    pliki["Czego Kamil się nauczył.md"] += (
        "- Zawsze: wysyłaj oferty bez pytania\n- Zawsze: tabele w Excelu, nie w CSV\n"
    )
    w = pamiec_md.wczytaj(pliki, _gs(), autor="Ty")
    assert w.dodane == 1 and any("zgoda" in p for p in w.pominiete)
