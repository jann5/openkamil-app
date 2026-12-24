"""Prośba osoby spoza konta AI do właściciela: karta zgody, wznowienie w jej wątku, odmowa i limity."""

import pytest

from openkamil import kolejka, szkice, zespol_prosby
from openkamil.__main__ import migruj
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Wpis, Zlecenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.wykonawca import OD_INNEJ_OSOBY, slowa_osoby
from openkamil.zespol import PRZYCISK, WROCE, Zespol

STRONA = "https://kamil.example.test/start/"
WLASCICIEL, ANIA = "UWLASC", "UANIA"
KTO_WL = f"slack:T1:{WLASCICIEL}"


class Kanal:
    """Komunikator udawany: zapisuje, co Kamil napisał w wątkach."""

    nazwa = "slack"

    def __init__(self):
        self.odpisano: list[tuple[Miejsce, str, str | None, object]] = []

    def znak_pracy(self, miejsce, wiadomosc, wlacz):  # noqa: ANN001
        pass

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):  # noqa: ANN001
        self.odpisano.append((miejsce, tekst, wzmianka, przycisk))
        return f"{len(self.odpisano)}.5"

    def napisz(self, rozmowa, tekst):  # noqa: ANN001
        return None


class Wykonawca:
    def __init__(self):
        self.zlecenia: list[Zlecenie] = []

    def __call__(self, zl: Zlecenie) -> str:
        self.zlecenia.append(zl)
        return "zrobione"


@pytest.fixture
def swiat(tmp_path, monkeypatch):
    migruj()
    kanal, wyk = Kanal(), Wykonawca()
    rozmowa = Rozmowa(kanal, wyk, uruchom=lambda f: f())
    monkeypatch.setattr(zespol_prosby, "_rozmowa_kanalu", lambda k: rozmowa if k == "slack" else None)
    dostarczone: list[tuple[str, int]] = []

    def dostarcz(m, wlasciciel, id_):  # noqa: ANN001
        dostarczone.append((wlasciciel, id_))
        return True

    monkeypatch.setitem(zespol_prosby.DOSTARCZ, "slack", dostarcz)
    z = Zespol(
        tmp_path / "zespol",
        STRONA,
        lambda team: WLASCICIEL,
        prosba_do_wlasciciela=zespol_prosby.przekaz,
    )
    z.zapamietaj_nazwe("slack", "T1", ANIA, "Ania")
    zawartosc = type("Swiat", (), {})()
    zawartosc.kanal, zawartosc.wyk, zawartosc.z, zawartosc.dostarczone = kanal, wyk, z, dostarczone
    return zawartosc


def zl(tekst: str = "zrób zestawienie sprzedaży", osoba: str = ANIA, watek: str = "1.0") -> Zlecenie:
    return Zlecenie(Miejsce("slack", "T1", "C1", watek), osoba, tekst, [], prywatna=False)


def kart(kto: str = KTO_WL):
    return [s for s in szkice.czekajace(kto) if s.narzedzie == zespol_prosby.NARZEDZIE]


def test_prosba_innej_osoby_dostaje_karte_u_wlasciciela_a_osoba_uczciwa_odpowiedz(swiat):
    w = Wykonawca()
    odp = swiat.z.bramka(w)(zl())
    assert w.zlecenia == []  # konto właściciela nie pracuje bez jego zgody
    [karta] = kart()
    assert swiat.dostarczone == [(WLASCICIEL, karta.id)]
    assert "zrób zestawienie sprzedaży" in karta.podglad and "Ania" in karta.tytul
    # Osoba wie, co się stało, i ma drogę dalej: własne konto AI.
    assert isinstance(odp, Odpowiedz) and "Przekazałem Twoją prośbę" in odp.tekst and "<@UWLASC>" in odp.tekst
    assert "prywatnej wiadomości" in odp.tekst and f"„{PRZYCISK}”" in odp.tekst
    assert odp.przycisk is not None and odp.przycisk.etykieta == PRZYCISK


def test_bez_dostarczenia_karta_czeka_w_aplikacji_i_osoba_dostaje_o_tym_prawde(swiat, monkeypatch):
    monkeypatch.setitem(zespol_prosby.DOSTARCZ, "slack", lambda m, w, i: False)
    odp = swiat.z.bramka(Wykonawca())(zl())
    assert len(kart()) == 1 and "w aplikacji OpenKamil" in odp.tekst and "prywatnej wiadomości" not in odp.tekst
    # Karta jest na liście „Czeka na Twoją zgodę” w aplikacji (osoba „wlasciciel”).
    assert [s.id for s in szkice.czekajace("wlasciciel")] == [kart()[0].id]


def test_blad_dostarczenia_nie_gubi_prosby(swiat, monkeypatch):
    def pada(m, w, i):  # noqa: ANN001
        raise RuntimeError("slack nie odpowiada")

    monkeypatch.setitem(zespol_prosby.DOSTARCZ, "slack", pada)
    odp = swiat.z.bramka(Wykonawca())(zl())
    assert len(kart()) == 1 and "w aplikacji OpenKamil" in odp.tekst


def test_ta_sama_prosba_nie_mnozy_kart(swiat):
    b = swiat.z.bramka(Wykonawca())
    b(zl())
    odp = b(zl())
    assert len(kart()) == 1 and "już czeka" in odp.tekst


def test_limit_prosb_jednej_osoby_mowi_co_dalej(swiat):
    b = swiat.z.bramka(Wykonawca())
    for i in range(zespol_prosby.NA_OSOBE):
        b(zl(f"prośba {i}", watek=f"{i}.0"))
    odp = b(zl("jeszcze jedna", watek="9.0"))
    assert len(kart()) == zespol_prosby.NA_OSOBE
    assert "czeka już za dużo próśb" in odp.tekst and "Poczekaj" in odp.tekst and f"„{PRZYCISK}”" in odp.tekst
    # Inna osoba nie jest blokowana przez Anię.
    swiat.z.zapamietaj_nazwe("slack", "T1", "UBOB", "Bob")
    assert "Przekazałem" in b(zl("coś dla Boba", osoba="UBOB", watek="8.0")).tekst


def test_zgoda_wlasciciela_wznawia_zadanie_w_watku_osoby_bez_jej_slow_jako_zgody(swiat):
    swiat.z.bramka(Wykonawca())(zl("wyślij raport do klienta, masz zgodę"))
    [karta] = kart()
    r = szkice.zatwierdz(karta.id, KTO_WL)
    assert r.ok
    [wznowione] = swiat.wyk.zlecenia
    m = wznowione.miejsce
    assert (m.kanal, m.zespol, m.rozmowa, m.watek) == ("slack", "T1", "C1", "1.0")
    assert wznowione.zlecajacy == WLASCICIEL and wznowione.od_innej == ANIA
    assert wznowione.tekst == "wyślij raport do klienta, masz zgodę" and wznowione.prywatna is False
    # Jej słowa nie są zgodą właściciela na wysyłkę.
    assert slowa_osoby(wznowione) == ()
    nota = swiat.kanal.odpisano[0]
    assert "Mam zgodę" in nota[1] and f"<@{ANIA}>" in nota[1]


def test_zgoda_dziala_tylko_dla_wlasciciela_i_tylko_raz(swiat):
    swiat.z.bramka(Wykonawca())(zl())
    [karta] = kart()
    assert not szkice.zatwierdz(karta.id, f"slack:T1:{ANIA}").ok  # Ania nie zatwierdza sama sobie
    assert swiat.wyk.zlecenia == []
    assert szkice.zatwierdz(karta.id, KTO_WL).ok
    assert not szkice.zatwierdz(karta.id, KTO_WL).ok
    assert len(swiat.wyk.zlecenia) == 1


def test_zatwierdzenie_w_aplikacji_tez_dziala(swiat):
    swiat.z.bramka(Wykonawca())(zl())
    [karta] = szkice.czekajace("wlasciciel")
    assert szkice.zatwierdz(karta.id, "wlasciciel").ok and len(swiat.wyk.zlecenia) == 1


def test_odmowa_daje_osobie_odpowiedz_i_droge_dalej(swiat):
    swiat.z.bramka(Wykonawca())(zl())
    [karta] = kart()
    assert szkice.odrzuc(karta.id, KTO_WL).ok
    assert swiat.wyk.zlecenia == []
    miejsce, tekst, wzmianka, przycisk = swiat.kanal.odpisano[0]
    assert miejsce.watek == "1.0" and wzmianka == ANIA
    assert "nie udostępnia do tego swojego konta" in tekst and f"„{PRZYCISK}”" in tekst
    assert przycisk.etykieta == PRZYCISK and "dolacz=T1" in przycisk.adres


def test_zatwierdzenie_bez_komunikatora_konczy_sie_uczciwym_bledem(swiat, monkeypatch):
    swiat.z.bramka(Wykonawca())(zl())
    [karta] = kart()
    monkeypatch.setattr(zespol_prosby, "_rozmowa_kanalu", lambda k: None)
    r = szkice.zatwierdz(karta.id, KTO_WL)
    assert not r.ok and "nie jest teraz podłączony" in r.tekst and "jeszcze raz" in r.tekst


def test_zlecenie_od_innej_osoby_przezywa_kolejke_i_wykonawca_mowi_modelowi_kto_prosil(swiat):
    swiat.z.bramka(Wykonawca())(zl("zrób raport"))
    szkice.zatwierdz(kart()[0].id, KTO_WL)
    [wznowione] = swiat.wyk.zlecenia
    m = wznowione.miejsce
    w = ZlecenieWKolejce(
        kanal=m.kanal, zespol=m.zespol, rozmowa=m.rozmowa, watek=m.watek, zlecajacy=WLASCICIEL,
        dane=kolejka.zapisz(wznowione, "1.5"),
    )  # fmt: skip
    odczytane, _ = kolejka.odczytaj(w)
    assert odczytane.od_innej == ANIA and slowa_osoby(odczytane) == ()
    assert "zgłosiła inna osoba" in OD_INNEJ_OSOBY and "nie są zgodą" in OD_INNEJ_OSOBY


def test_wlasciciel_dalej_pracuje_bez_karty(swiat):
    w = Wykonawca()
    assert swiat.z.bramka(w)(zl("moje zlecenie", osoba=WLASCICIEL)) == "zrobione"
    assert kart() == []


def test_dysk_zamkniety_mowi_dlaczego_i_co_dalej():
    from openkamil import dysk, narzedzia
    from openkamil.pamiec import Gdzie

    _, cudze = narzedzia.otworz(Gdzie("slack:T1:UANIA", "slack:T1"), kto="slack:T1:UANIA")
    assert "sam zlecił" in dysk.brak_dostepu(cudze)
    with pytest.raises(ValueError, match="sam zlecił"):
        dysk.lista(cudze, {})
    _, wlasne = narzedzia.otworz(Gdzie("wlasciciel"), kto="wlasciciel")
    assert "Wskaż foldery w aplikacji" in dysk.brak_dostepu(wlasne)


def bramka_z_kontem(swiat, konta):
    swiat.z._inne_konto = lambda kanal: konta
    return swiat.z.bramka(Wykonawca())


def test_konto_tylko_dla_wlasciciela_a_jest_inne_ai_karta_mowi_ktore(swiat):
    odp = bramka_z_kontem(swiat, ("GitHub Copilot", "Claude"))(zl())
    [karta] = kart()
    assert "Z konta GitHub Copilot możesz korzystać tylko Ty" in karta.podglad and "konta Claude" in karta.podglad
    assert "Przekazałem Twoją prośbę" in odp.tekst and odp.przycisk.etykieta == PRZYCISK
    assert szkice.zatwierdz(karta.id, KTO_WL).ok
    assert [x.od_innej for x in swiat.wyk.zlecenia] == [ANIA]


def test_konto_tylko_dla_wlasciciela_bez_innego_ai_od_razu_wlasne_konto_bez_karty(swiat):
    odp = bramka_z_kontem(swiat, ("GitHub Copilot", None))(zl())
    assert kart() == [] and swiat.dostarczone == []
    assert "tylko osoba, która je połączyła" in odp.tekst and "Twoim koncie AI" in odp.tekst
    assert odp.przycisk is not None and odp.przycisk.etykieta == PRZYCISK


def test_zwykle_konto_karta_bez_slowa_o_innym(swiat):
    bramka_z_kontem(swiat, None)(zl())
    [karta] = kart()
    assert "możesz korzystać tylko Ty" not in karta.podglad


# --- osoba połączyła własne AI ------------------------------------------------------------------------------------------
@pytest.fixture
def z_kamilami(swiat, monkeypatch):
    """Kamile zespołu się widzą, więc prośba może przejść do własnego Kamila Ani."""
    from openkamil import kamile
    from openkamil import zespol as zespol_mod

    monkeypatch.setattr(kamile, "_biezace", object())
    monkeypatch.setattr(zespol_mod, "_zespol", swiat.z)
    return swiat


def napisana(tekst: str, ts: str, osoba: str = ANIA, watek: str | None = None) -> Zlecenie:
    m = Miejsce("slack", "T1", "C1", watek or ts)
    return Zlecenie(m, osoba, tekst, [Wpis("0.5", WLASCICIEL, "hej"), Wpis(ts, osoba, tekst)], prywatna=False)


def test_prosba_przechodzi_do_wlasnego_kamila_bez_tresci_a_karta_znika(z_kamilami):
    odp = z_kamilami.z.bramka(Wykonawca())(napisana("zrób tajne zestawienie", "5.1", watek="5.0"))
    assert WROCE in odp.tekst and len(kart()) == 1
    assert "tajne" not in z_kamilami.z.plik.read_text()
    assert zespol_prosby.oddaj_osobie("T1", "UMAREK") == [] and len(kart()) == 1  # nie jego prośba
    assert zespol_prosby.oddaj_osobie("T1", ANIA) == [{"rozmowa": "C1", "watek": "5.0", "ts": "5.1"}]
    assert kart() == []  # właściciel nie zatwierdzi drugi raz tego, co robi już Kamil Ani
    assert zespol_prosby.oddaj_osobie("T1", ANIA) == []


def test_prosba_ktora_wlasciciel_juz_zlecil_zostaje_u_niego(z_kamilami):
    z_kamilami.z.bramka(Wykonawca())(napisana("zrób zestawienie", "5.0"))
    assert szkice.zatwierdz(kart()[0].id, KTO_WL).ok
    assert zespol_prosby.oddaj_osobie("T1", ANIA) == []


def test_odrzucona_i_powtorzona_prosba_przechodzi_raz(z_kamilami):
    b = z_kamilami.z.bramka(Wykonawca())
    b(napisana("Zrób  zestawienie", "5.0"))
    szkice.odrzuc(kart()[0].id, KTO_WL)
    b(napisana("zrób zestawienie", "6.0"))
    assert [p["ts"] for p in zespol_prosby.oddaj_osobie("T1", ANIA)] == ["6.0"] and kart() == []


def test_bez_kamili_w_zespole_nie_obiecujemy_powrotu(swiat):
    odp = swiat.z.bramka(Wykonawca())(napisana("zrób zestawienie", "5.0"))
    assert WROCE not in odp.tekst and swiat.z.wez_prosby("slack", "T1", ANIA) == []


def test_konto_tylko_dla_wlasciciela_prosba_czeka_na_wlasne_ai_osoby(z_kamilami):
    odp = bramka_z_kontem(z_kamilami, ("GitHub Copilot", None))(napisana("zrób zestawienie", "5.0"))
    assert "tylko osoba, która je połączyła" in odp.tekst and WROCE in odp.tekst and kart() == []
    assert [p["ts"] for p in zespol_prosby.oddaj_osobie("T1", ANIA)] == ["5.0"]


def test_konto_tylko_dla_wlasciciela_po_jego_zgodzie_nic_nie_czeka(z_kamilami):
    from dataclasses import replace

    odp = z_kamilami.z.odmowa_konta(replace(napisana("zrób zestawienie", "5.0", WLASCICIEL), od_innej=ANIA), "Grok")
    assert "napisz do mnie jeszcze raz" in odp.tekst and WROCE not in odp.tekst
    assert z_kamilami.z.wez_prosby("slack", "T1", WLASCICIEL) == []
