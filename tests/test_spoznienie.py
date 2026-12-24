"""Dopisek „odpowiedź spóźniona”: kiedy jest, kiedy go nie ma, jak wygląda i że przetrwa trwałą kolejkę zleceń."""

from datetime import UTC, datetime, timedelta, timezone

from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce, Zlecenie

TERAZ = datetime(2026, 12, 17, 9, 0, tzinfo=UTC).timestamp()
WARSZAWA = timezone(timedelta(hours=1))  # grudzień: UTC+1


def test_zwykle_opoznienie_nie_jest_spoznieniem():
    assert spoznienie.spoznione_od(TERAZ - 5, teraz=TERAZ) is None
    assert spoznienie.spoznione_od(TERAZ - spoznienie.PROG_S, teraz=TERAZ) is None
    assert spoznienie.spoznione_od(None, teraz=TERAZ) is None
    assert spoznienie.spoznione_od(0, teraz=TERAZ) is None


def test_spoznienie_liczy_od_ostatniego_znaku_zycia_komputera():
    napisana = TERAZ - 3600
    # Bez znaku od przekaźnika: od chwili napisania.
    assert spoznienie.spoznione_od(napisana, teraz=TERAZ) == napisana
    # Przekaźnik widział komputer 10 minut przed wiadomością: od tej chwili.
    assert spoznienie.spoznione_od(napisana, (napisana - 600) * 1000, teraz=TERAZ) == napisana - 600
    # Znak życia po wiadomości (albo bzdura) nie przesuwa początku na później.
    assert spoznienie.spoznione_od(napisana, (napisana + 60) * 1000, teraz=TERAZ) == napisana
    assert spoznienie.spoznione_od(napisana, "wczoraj", teraz=TERAZ) == napisana
    assert spoznienie.spoznione_od(napisana, True, teraz=TERAZ) == napisana


def test_dopisek_po_polsku_w_czasie_komputera():
    teraz = datetime(2026, 12, 17, 9, 0, tzinfo=WARSZAWA).timestamp()
    od = datetime(2026, 12, 17, 8, 5, tzinfo=WARSZAWA).timestamp()
    assert spoznienie.dopisek_odpowiedzi(od, teraz, WARSZAWA) == "(Odpowiedź spóźniona: Kamil był wyłączony od 8:05.)"
    wczoraj = datetime(2026, 12, 16, 18, 5, tzinfo=WARSZAWA).timestamp()
    assert spoznienie.dopisek_odpowiedzi(wczoraj, teraz, WARSZAWA).endswith("wyłączony od wczoraj 18:05.)")
    dawno = datetime(2026, 12, 14, 18, 5, tzinfo=WARSZAWA).timestamp()
    assert spoznienie.dopisek_odpowiedzi(dawno, teraz, WARSZAWA).endswith("wyłączony od 14.12 18:05.)")


def test_dopisek_przetrwa_trwala_kolejke():
    from openkamil import kolejka
    from openkamil.db.modele import ZlecenieWKolejce

    m = Miejsce(kanal="slack", zespol="T1", rozmowa="D1", watek="1.1")
    zl = Zlecenie(
        miejsce=m,
        zlecajacy="U1",
        tekst="policz faktury",
        historia=[],
        prywatna=True,
        spoznienie="(Odpowiedź spóźniona: Kamil był wyłączony od 18:05.)",
    )
    w = ZlecenieWKolejce(
        kanal=m.kanal, zespol=m.zespol, rozmowa=m.rozmowa, watek=m.watek, zlecajacy="U1", dane=kolejka.zapisz(zl, "1.1")
    )
    assert kolejka.odczytaj(w)[0].spoznienie == zl.spoznienie


def test_na_komputerze_czlowieka(monkeypatch, tmp_path):
    from openkamil import config

    assert spoznienie.na_komputerze()
    (tmp_path / "dockerenv").touch()
    monkeypatch.setattr(spoznienie, "DOCKER", tmp_path / "dockerenv")
    assert not spoznienie.na_komputerze()  # Docker na serwerze
    monkeypatch.setattr(spoznienie, "DOCKER", tmp_path / "brak")
    for zmienna, wartosc in (
        ("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted"),
        ("OPENKAMIL_KONTENER_DEDYKOWANY", "true"),
        ("OPENKAMIL_BRAMA_SEKRET", "sekret-bramki-testowy"),
    ):
        monkeypatch.setenv(zmienna, wartosc)
        config.ustawienia.cache_clear()
        assert not spoznienie.na_komputerze(), zmienna  # nasz hosting
        monkeypatch.delenv(zmienna)
        config.ustawienia.cache_clear()
    assert spoznienie.na_komputerze()


def test_odpowiedz_na_wiadomosc_bez_planow_serwera():
    # O serwerze mówi właścicielowi tylko aplikacja (podpowiedz_serwera): odpowiedź w wątku nie.
    assert "plany serwera" not in spoznienie.dopisek_odpowiedzi(TERAZ - 3600, teraz=TERAZ, strefa=WARSZAWA)
