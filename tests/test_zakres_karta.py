"""Zgoda na całe stałe zadanie z karty: zakres to dokładnie to, co człowiek widział i kliknął."""

import json

import pytest

from openkamil import (
    config,
    dysk,
    jezyk_okna,
    karta_zbiorcza,
    narzedzia,
    rutyny,
    szkice,
    zakres,
    zakres_karta,
    zakres_miejsca,
    zgody,
)
from openkamil.__main__ import migruj
from openkamil.kanaly import karty_tekstowe, slack, teams
from openkamil.pamiec import Gdzie
from openkamil.poczta import konta, smtp
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny.pora import CODZIENNIE, Pora

JA = "slack:T1:U0WL"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="U0WL")
TRESC = "Wyślij raport do a@firma.pl i zapłać fakturę, potem usuń stare pliki"  # ułożył Kamil: niczego nie daje


@pytest.fixture(autouse=True)
def poczta(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    migruj()
    dom = tmp_path / "dom"
    (dom / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(dysk.Path, "home", classmethod(lambda cls: dom))
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(dom)]))
    k = konta.Konto(
        id="biuro",
        adres="biuro@test.local",
        nazwa="Biuro",
        imap_host="127.0.0.1",
        imap_port=993,
        smtp_host="127.0.0.1",
        smtp_port=465,
        login="biuro",
    )
    wyslane: list[str] = []
    monkeypatch.setattr(konta, "lista", lambda *_a: [k])
    monkeypatch.setattr(konta, "konto", lambda *_a: k)
    monkeypatch.setattr(konta, "adresy", lambda *_a: {k.adres})
    monkeypatch.setattr(smtp, "wyslij", lambda _k, m: wyslane.append(m["To"]) or ())
    return wyslane


def rutyna(tresc: str = TRESC, pora: Pora | None = None) -> int:
    return rutyny.zaloz(
        wlasciciel="U0WL",
        gdzie=rutyny.Gdzie("slack", "T1", "C1", False),
        tresc=tresc,
        pora=pora or Pora(CODZIENNIE),
        nazwa="Poranny raport",
    )


def dzien(id_: int, tresc: str = TRESC) -> narzedzia.Praca:
    """Uruchomienie stałego zadania sprzed aktualizacji: bez wątku i bez słów człowieka."""
    return narzedzia.Praca(GDZIE, kto=JA, miejsce=Miejsce("slack", "T1", "C1", ""), rutyna=id_, zadanie=tresc)


def zrob(p, nazwa, **a) -> str:
    n = narzedzia._po_nazwie(nazwa, p=p)
    assert n is not None, nazwa
    return narzedzia._uruchom(p, n, a)


def dopisz(p, linia: str, plik: str = "raport.txt") -> str:
    return zrob(p, "plik_dopisz", plik=plik, linia=linia)


def mail(p, do: str, tresc: str) -> str:
    return zrob(p, "poczta_wyslij", do=do, temat="Raport", tresc=tresc)


def karta(p) -> szkice.WidokSzkicu:
    (id_,) = p.szkice
    return szkice.szkic(id_)


def klik(p, wybor: str | None = zakres_karta.CALE) -> szkice.Rozstrzygniecie:
    w = szkice.zatwierdz(karta(p).id, JA, wybor=wybor)
    assert w.ok, w.tekst
    return w


def linie(plik: str = "raport.txt") -> list[str]:
    f = config.ustawienia().katalog_danych / "proba" / plik
    return f.read_text().splitlines() if f.exists() else []


def test_karta_mowi_co_dokad_i_jak_czesto_a_jeden_klik_wystarcza_na_zawsze(poczta):
    id_ = rutyna()
    p = dzien(id_)
    t = mail(p, "szef@firma.pl", "poniedziałek")
    sz = karta(p)
    assert "Zatwierdź całe zadanie / Tylko ten raz / Odrzuć / Popraw" in t
    assert "Stałe zadanie „Poranny raport” (codziennie o" in sz.podglad
    assert "bez pytania za każdym razem: wysyłać maile; odbiorcy: szef@firma.pl" in sz.podglad
    assert "poniedziałek" in sz.podglad and poczta == []
    w = klik(p)
    assert "Następnym razem zrobię to bez pytania" in w.tekst and poczta == ["szef@firma.pl"]
    assert "Stałe zadanie" not in szkice.szkic(sz.id).podglad  # po kliknięciu zostaje sam ślad działania

    p = dzien(id_)
    mail(p, "szef@firma.pl", "wtorek")
    assert p.szkice == [] and poczta == ["szef@firma.pl"] * 2
    assert "Osoba kliknęła na karcie" in zakres.nota(id_)


def test_inny_odbiorca_miejsce_i_rodzaj_pytaja(poczta):
    id_ = rutyna()
    p = dzien(id_)
    mail(p, "szef@firma.pl", "poniedziałek")
    klik(p)
    p = dzien(id_)
    mail(p, "szef@firma.pl, obcy@inna.pl", "wtorek")
    assert karta(p).wybory and poczta == ["szef@firma.pl"]
    p = dzien(id_)
    dopisz(p, "wtorek")  # inny rodzaj działania
    assert karta(p).wybory and linie() == []
    klik(p)
    p = dzien(id_)
    dopisz(p, "środa", plik="inny.txt")  # inne miejsce
    assert karta(p).wybory and linie("inny.txt") == []
    p = dzien(id_)
    dopisz(p, "środa")
    mail(p, "szef@firma.pl", "środa")  # obie zgody z kart działają obok siebie
    assert p.szkice == [] and linie() == ["wtorek", "środa"] and len(poczta) == 2


def test_tresc_zadania_ulozona_przez_kamila_niczego_nie_poszerza(poczta):
    id_ = rutyna()
    p = dzien(id_)
    dopisz(p, "poniedziałek")
    klik(p)
    p = dzien(id_)
    mail(p, "a@firma.pl", "adres stoi w treści zadania")
    assert p.szkice and poczta == []


def test_zgoda_jest_na_to_zadanie_nie_na_inne():
    pierwsze, drugie = rutyna(), rutyna()
    p = dzien(pierwsze)
    dopisz(p, "poniedziałek")
    klik(p)
    p = dzien(drugie)
    dopisz(p, "wtorek")
    assert p.szkice and linie() == ["poniedziałek"]
    p = narzedzia.Praca(GDZIE, kto=JA, miejsce=Miejsce("slack", "T1", "C1", "1700.1"))  # zwykła rozmowa
    dopisz(p, "wtorek")
    assert p.szkice and not karta(p).wybory


@pytest.mark.parametrize("wybor", [None, zakres_karta.RAZ, "cokolwiek"])
def test_tylko_ten_raz_pyta_nastepnego_dnia(wybor):
    id_ = rutyna()
    for i, linia in enumerate(("poniedziałek", "wtorek")):
        p = dzien(id_)
        dopisz(p, linia)
        assert len(linie()) == i
        assert "Następnym razem zrobię" not in klik(p, wybor).tekst
        assert len(linie()) == i + 1
    assert not zakres.lista(dzien(id_))


def test_cofnieta_zgoda_przywraca_karte():
    id_ = rutyna()
    p = dzien(id_)
    dopisz(p, "poniedziałek")
    klik(p)
    (z,) = zakres.lista(dzien(id_))
    assert "dopisywać do pliku próbnego" in z.zgoda.opis and z.zgoda.zrodlo == "przycisk"
    assert zgody.cofnij(z.id, JA)
    p = dzien(id_)
    dopisz(p, "wtorek")
    assert karta(p).wybory and linie() == ["poniedziałek"]


def _narzedzie(nazwa: str, parametry: dict, rodzaj: str = ""):
    zrobione: list[dict] = []
    n = narzedzia.Narzedzie(
        nazwa,
        "próba",
        {k: ("string", False, k) for k in parametry},
        lambda _p, a: zrobione.append(a) or "Zrobione.",
        podglad=lambda _p, a: szkice.Podglad("Próba", json.dumps(a, ensure_ascii=False)),
        w_zakresie="zmieniać dane w Notion",
        **({"dzialanie": lambda _p, a: zgody.Dzialanie(rodzaj, ("x",))} if rodzaj else {}),
    )
    return n, zrobione


@pytest.mark.parametrize(
    ("nazwa", "a"),
    [
        ("sklep__create_payment", {"projekt": "biuro"}),
        ("app__run", {"action": "delete_page", "page": "Raport"}),
        ("app__run", {"operacja": "zapłać fakturę", "projekt": "biuro"}),
        ("app__run", {"akcja": "usuń", "projekt": "biuro"}),
    ],
)
def test_platnosc_i_usuwanie_zawsze_pytaja_i_nie_ma_dla_nich_zgody_na_stale(nazwa, a):
    n, zrobione = _narzedzie(nazwa, a)
    id_ = rutyna()
    for _ in range(2):
        p = dzien(id_)
        narzedzia._uruchom(p, n, a)
        assert len(p.szkice) == 1 and not karta(p).wybory and zrobione == []


def test_platnosc_pyta_mimo_zgody_na_to_samo_narzedzie():
    n, zrobione = _narzedzie("app__run", {"action": "", "projekt": ""})
    id_ = rutyna()
    narzedzia.NARZEDZIA.append(n)
    try:
        p = dzien(id_)
        narzedzia._uruchom(p, n, {"action": "update", "projekt": "biuro"})
        klik(p)
        assert len(zrobione) == 1
        for zle in ("pay_invoice", "delete"):
            p = dzien(id_)
            narzedzia._uruchom(p, n, {"action": zle, "projekt": "biuro"})
            assert not karta(p).wybory and len(zrobione) == 1
    finally:
        narzedzia.NARZEDZIA.remove(n)


def test_usuwanie_plikow_z_maca_na_wspolnej_karcie_nie_dostaje_zgody_na_stale():
    d = dysk.Path.home() / "Desktop"
    (d / "a.txt").write_text("a")
    (d / "b.txt").write_text("b")
    id_ = rutyna()
    p = dzien(id_)
    zmiany = [
        {"akcja": "kopiuj", "plik": str(d / "a.txt"), "cel": str(d / "Kopie" / "a.txt")},
        {"akcja": "usun", "plik": str(d / "b.txt")},
    ]
    zrob(p, "dysk_zmien", zmiany=zmiany)
    assert not karta(p).wybory


def test_kopiowanie_do_tego_samego_folderu_idzie_dalej_a_do_innego_pyta():
    d = dysk.Path.home() / "Desktop"
    for x in "abc":
        (d / f"{x}.txt").write_text(x)
    id_ = rutyna()

    def kopiuj(x: str, folder: str) -> narzedzia.Praca:
        p = dzien(id_)
        cel = str(d / folder / f"{x}.txt")
        zrob(p, "dysk_zmien", zmiany=[{"akcja": "kopiuj", "plik": str(d / f"{x}.txt"), "cel": cel}])
        return p

    p = kopiuj("a", "Kopie")
    assert karta(p).wybory
    klik(p)
    assert (d / "Kopie" / "a.txt").exists()
    assert kopiuj("b", "Kopie").szkice == [] and (d / "Kopie" / "b.txt").exists()
    assert kopiuj("c", "Inne").szkice and not (d / "Inne" / "c.txt").exists()


def test_wspolna_karta_zgadza_sie_na_wszystkie_swoje_pozycje(poczta):
    id_ = rutyna()
    p = dzien(id_)
    mail(p, "a@firma.pl", "raport")
    mail(p, "b@firma.pl", "raport dla b")
    sz = karta(p)
    assert sz.wybory and "a@firma.pl" in sz.dopisek and "b@firma.pl" in sz.dopisek
    klik(p)
    assert sorted(poczta) == ["a@firma.pl", "b@firma.pl"]
    p = dzien(id_)
    mail(p, "b@firma.pl", "jutro")
    assert p.szkice == [] and len(poczta) == 3


def test_jednorazowe_zadanie_nie_pyta_o_zgode_na_przyszlosc():
    from datetime import date, timedelta

    from openkamil.rutyny.pora import JEDNORAZOWO

    jutro = (date.today() + timedelta(days=1)).isoformat()
    p = dzien(rutyna(pora=Pora(JEDNORAZOWO, data=jutro)))
    dopisz(p, "raz")
    assert not karta(p).wybory


def test_po_angielsku_karta_i_wynik_w_jezyku_zadania(poczta):
    tresc = "Every morning send the sales report to the boss and write what changed since yesterday"
    id_ = rutyna(tresc)
    p = dzien(id_, tresc)
    mail(p, "boss@firma.pl", "monday")
    sz = karta(p)
    assert sz.en and [n for _, n in sz.wybory] == ["Approve the whole task", "Just this once"]
    assert "Standing task “Poranny raport” (every day at" in sz.dopisek
    assert "without asking each time: send emails; recipients: boss@firma.pl" in sz.dopisek
    assert "Next time I’ll do this without asking" in klik(p).tekst and poczta == ["boss@firma.pl"]


def test_przyciski_w_slacku_teams_i_kartach_tekstowych():
    p = dzien(rutyna())
    dopisz(p, "poniedziałek")
    sz = karta(p)
    napisy = ["Zatwierdź całe zadanie", "Tylko ten raz", "Odrzuć", "Popraw"]
    bloki = slack.bloki_karty(sz)
    assert [e["text"]["text"] for b in bloki if b["type"] == "actions" for e in b["elements"]] == napisy
    w_teams = json.dumps(teams.karta_zgody(sz), ensure_ascii=False)
    w_tekscie = str(karty_tekstowe.karta_zgody(sz))
    for napis in napisy:
        assert f'"{napis}"' in w_teams and f"'{napis}'" in w_tekscie
    klik(p)
    po = json.dumps(slack.bloki_rozstrzygniete(szkice.szkic(sz.id), JA), ensure_ascii=False)
    assert "Następnym razem zrobię to bez pytania" in po and "Tylko ten raz" not in po


# --- karta mówi dokładnie to, co obejmie zgoda ------------------------------------------------------------------------
KAZDE = "Nie widzę, w którym miejscu w Notion to się dzieje, więc zgoda obejmie każde."
INNE = "O innego odbiorcę, miejsce albo rodzaj działania zapytam osobno."
INNE_BEZ_MIEJSCA = "O innego odbiorcę albo rodzaj działania zapytam osobno."


@pytest.fixture
def aplikacja():
    """Narzędzie podłączonej aplikacji: pola nazywa jej serwer, nie my."""
    zrobione: list[dict] = []
    n = narzedzia.Narzedzie(
        "notion__add_row",
        "próba",
        {},
        lambda _p, a: zrobione.append({k: v for k, v in a.items() if k[:1] != "_"}) or "Zrobione.",
        podglad=lambda _p, a: szkice.Podglad("Notion: wpis", json.dumps(a, ensure_ascii=False), dokad="Notion"),
        razem=karta_zbiorcza.lista,
        w_zakresie="zmieniać dane w Notion",
        schemat_wejscia={"type": "object"},
    )
    narzedzia.NARZEDZIA.append(n)
    yield lambda p, **a: narzedzia._uruchom(p, n, a), zrobione
    narzedzia.NARZEDZIA.remove(n)


def test_aplikacja_bez_widocznego_miejsca_mowi_ze_zgoda_obejmie_kazde(aplikacja):
    zrob_w, zrobione = aplikacja
    id_ = rutyna()
    p = dzien(id_)
    zrob_w(p, kubelek_xyz="Finanse", title="poniedziałek")
    sz = karta(p)
    assert sz.wybory and KAZDE in sz.dopisek and INNE_BEZ_MIEJSCA in sz.dopisek and INNE not in sz.dopisek
    klik(p)
    p = dzien(id_)
    zrob_w(p, kubelek_xyz="Kadry", title="wtorek")  # inne miejsce, którego nie widać: tak powiedziała karta
    assert p.szkice == [] and len(zrobione) == 2
    (z,) = zakres.lista(dzien(id_))
    assert z.zgoda.opis == ("zmieniać dane w Notion; miejsce w Notion: każde, bo nie widzę, w którym to się dzieje")


@pytest.mark.parametrize(
    ("pl", "en"),
    [
        (
            "zmieniać dane w Notion; miejsce w Notion: każde, bo nie widzę, w którym to się dzieje",
            "change data in Notion; place in Notion: any, because I can’t see where this happens",
        ),
        ("wysyłać maile; odbiorcy: a@firma.pl", "send emails; recipients: a@firma.pl"),
    ],
)
def test_lista_zgod_w_angielskim_oknie_mowi_to_samo(pl, en):
    assert jezyk_okna.przetlumacz({"opis": pl}) == {"opis": en}


def test_aplikacja_z_widocznym_miejscem_pyta_o_inne_i_to_obiecuje(aplikacja):
    zrob_w, zrobione = aplikacja
    id_ = rutyna()
    p = dzien(id_)
    zrob_w(p, database_id="finanse", title="poniedziałek")
    assert INNE in karta(p).dopisek and "zgoda obejmie każde" not in karta(p).dopisek
    klik(p)
    (z,) = zakres.lista(dzien(id_))
    assert z.zgoda.opis == "zmieniać dane w Notion"
    p = dzien(id_)
    zrob_w(p, database_id="kadry", title="wtorek")
    assert p.szkice and len(zrobione) == 1


def test_mail_ma_odbiorce_wiec_o_miejscu_nic_nie_mowi(poczta):
    id_ = rutyna()
    p = dzien(id_)
    mail(p, "szef@firma.pl", "poniedziałek")
    assert INNE in karta(p).dopisek and "Nie widzę" not in karta(p).dopisek
    klik(p)
    (z,) = zakres.lista(dzien(id_))
    assert "każde" not in z.zgoda.opis


def test_mail_z_aplikacji_nie_obiecuje_miejsca_i_nie_straszy_kazdym(aplikacja):
    p = dzien(rutyna())
    aplikacja[0](p, to="szef@firma.pl", subject="Raport")
    t = karta(p).dopisek
    assert INNE_BEZ_MIEJSCA in t and "Nie widzę" not in t and INNE not in t


def test_na_wspolnej_karcie_wystarczy_jedna_pozycja_bez_miejsca(aplikacja):
    id_ = rutyna()
    p = dzien(id_)
    aplikacja[0](p, database_id="finanse", title="x")
    aplikacja[0](p, kubelek_xyz="Kadry", title="y")
    sz = karta(p)
    assert sz.wybory and KAZDE in sz.dopisek and INNE not in sz.dopisek
    klik(p)
    (z,) = zakres.lista(dzien(id_))
    assert len(aplikacja[1]) == 2 and "miejsce w Notion: każde" in z.zgoda.opis


def test_po_angielsku_tez_mowi_ze_kazde(aplikacja):
    tresc = "Every morning add yesterday's numbers to the table and write what changed since the day before"
    id_ = rutyna(tresc)
    p = dzien(id_, tresc)
    aplikacja[0](p, drawer_xyz="Finance", title="monday")
    sz = karta(p)
    assert "I can’t see where in Notion this happens, so the approval will cover any place there." in sz.dopisek
    assert "ask separately about a different recipient or kind of action" in sz.dopisek
    klik(p)
    (z,) = zakres.lista(dzien(id_))
    assert z.en == "change data in Notion; place in Notion: any, because I can’t see where this happens"


@pytest.mark.parametrize(
    ("a", "komu", "widac"),
    [
        ({"projects": ["1"], "notes": "x"}, False, True),
        ({"usluga": "notion", "narzedzie": "notion-update-page", "argumenty": {"page_id": "x"}}, False, True),
        ({"usluga": "confluence", "narzedzie": "addComment", "argumenty": {"cloudId": "firma"}}, False, False),
        ({"cloudId": "firma", "issueIdOrKey": "WEB-1"}, False, True),
        ({"account": "biuro", "title": "x"}, False, False),
        ({"kind": "note", "text": "x"}, False, False),
        ({"issue_id": 5}, True, False),
        ({"wpisy": [{"kalendarz": "Praca"}, {"tytul": "y"}]}, False, False),
        ({}, False, False),
    ],
)
def test_kiedy_widac_miejsce(a, komu, widac):
    assert zakres_miejsca.widac(a, komu) is widac


# --- miejsce i rodzaj działania ---------------------------------------------------------------------------------------
def _w(a: dict, nazwa: str = "app__update_row", rodzaj: str = "", **k) -> frozenset[str]:
    return zakres_miejsca.wzory(nazwa, rodzaj, a, k.pop("komu", False), **k)


@pytest.mark.parametrize(
    ("a", "b", "to_samo"),
    [
        ({"spreadsheet_id": "A1", "values": [["1"]]}, {"spreadsheet_id": "A1", "values": [["2"]]}, True),
        ({"spreadsheet_id": "A1"}, {"spreadsheet_id": "B2"}, False),
        ({"parentPageId": "x", "title": "Raport pon"}, {"parentPageId": "x", "title": "Raport wt"}, True),
        ({"parentPageId": "x"}, {"parentPageId": "y"}, False),
        ({"parent": {"database_id": "x"}, "properties": {"Nazwa": "a"}}, {"parent": {"database_id": "y"}}, False),
        ({"plik": "raport 2026-12-22.xlsx"}, {"plik": "raport 2026-12-23.xlsx"}, True),
        ({"plik": "raport.xlsx"}, {"plik": "umowy.xlsx"}, False),
        ({"project": "WEB", "status": "open"}, {"project": "WEB", "status": "closed"}, False),
        ({"body": '{"projekt": "A", "opis": "x"}'}, {"body": '{"projekt": "B", "opis": "x"}'}, False),
        ({"project": "WEB", "issue_id": 1}, {"project": "WEB", "issue_id": 2}, True),
        ({"issue_id": 1}, {"issue_id": 2}, False),
        ({"cloudId": "firma", "issueId": 1}, {"cloudId": "firma", "issueId": 2}, False),
        ({"argumenty": {"page_id": "x"}}, {"argumenty": {"page_id": "y"}}, False),
    ],
)
def test_co_jest_tym_samym_miejscem(a, b, to_samo):
    assert (_w(a) == _w(b)) is to_samo


def test_lista_rzeczy_daje_odcisk_kazdego_miejsca():
    a = {"wpisy": [{"kalendarz": "Praca", "tytul": "x"}, {"kalendarz": "Dom", "tytul": "y"}]}
    assert len(_w(a)) == 2 and _w({"wpisy": a["wpisy"][:1]}) < _w(a)


def test_domyslna_i_wpisana_skrzynka_znacza_to_samo():
    assert _w({"temat": "x"}, skrzynka="biuro@test.local") != _w({"temat": "x"}, skrzynka="inne@test.local")
