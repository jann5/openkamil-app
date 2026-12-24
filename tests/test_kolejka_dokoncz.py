"""„Dokończ” pod komunikatem o przerwanym zleceniu: to samo zlecenie wraca do kolejki (openkamil.kolejka)."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import kolejka as kol
from openkamil import powtorki
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly import slack, teams
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import AKCJA_DOKONCZ, Wpis, Zlecenie

from .test_kolejka_trwala import Kanal as KanalBazowy
from .test_kolejka_trwala import czekaj_az, kanal_miejsce, kolejka, stany  # noqa: F401

ANIA = "slack:T1:U_ANIA"
BOB = "slack:T1:U_BOB"


class Kanal(KanalBazowy):
    """Do tego, co ma bazowy komunikator, dochodzi zapis przycisków dołączonych do odpowiedzi."""

    def __init__(self):
        super().__init__()
        self.przyciski: list[tuple[str, object]] = []

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        with self.lock:
            self.przyciski.append((tekst, przycisk))
        return super().odpisz(miejsce, tekst, wzmianka, przycisk)


def przerwane_po_restarcie(kolejka, kanal, ts: str = "7.1", zrodlo: str = "rozmowa"):  # noqa: F811
    """Zlecenie, które pracowało przy trzecim restarcie z rzędu: aplikacja się poddaje i mówi o tym w wątku."""
    k1 = kolejka(naraz=2, start=False)
    id_ = k1.dodaj(Rozmowa(kanal), Zlecenie(kanal_miejsce(ts, "D1"), "U_ANIA", "zrób raport", [], True), ts)
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        w.stan, w.proby, w.zaczeto, w.zrodlo = "pracuje", kol.MAX_PROB, datetime.now(UTC), zrodlo
    return id_


def test_komunikat_o_przerwaniu_ma_przycisk_dokoncz_a_klik_wznawia_to_samo_zlecenie(kolejka):  # noqa: F811
    kanal = Kanal()
    id_ = przerwane_po_restarcie(kolejka, kanal)
    widzial: list[Zlecenie] = []
    k2 = kolejka(naraz=2, start=False)
    k2.zarejestruj(Rozmowa(kanal, lambda z: widzial.append(z) or "Raport gotowy."))
    k2.start()
    czekaj_az(lambda: kanal.teksty("7.1") == [kol.PRZERWANE_PROBY])
    tekst, przycisk = kanal.przyciski[0]
    assert tekst == kol.PRZERWANE_PROBY
    assert (przycisk.etykieta, przycisk.akcja, przycisk.wartosc) == ("Dokończ", AKCJA_DOKONCZ, str(id_))
    assert stany()[id_] == "przerwane"

    # Cudze kliknięcie nic nie zmienia; zlecający wznawia to samo zlecenie, w tym samym wątku.
    assert k2.dokoncz_zlecenie(id_, BOB) == kol.Odp(False, kol.DOKONCZ_TYLKO_ZLECAJACY)
    assert stany()[id_] == "przerwane" and widzial == []
    assert k2.dokoncz_zlecenie(id_, ANIA) == kol.Odp(True, kol.DOKONCZ_OK)
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("7.1") == [kol.PRZERWANE_PROBY, kol.DOKANCZAM, "Raport gotowy."]
    (zl,) = widzial
    assert zl.tekst == "zrób raport" and zl.nota == kol.NOTA_DOKONCZ  # słowa osoby bez dopisku, nota osobno
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        assert w.proby == 1 and w.blad is None  # świeże próby, bo osoba o to prosi
    # Drugie kliknięcie w ten sam przycisk niczego nie dubluje.
    assert not k2.dokoncz_zlecenie(id_, ANIA).ok and len(widzial) == 1


def test_dokoncz_tylko_przerwane_i_nie_stale_uruchomienie_rutyny(kolejka):  # noqa: F811
    kanal = Kanal()
    k = kolejka(naraz=2, start=False)
    assert k.dokoncz_zlecenie(999, None) == kol.Odp(False, kol.NIE_MA)
    czeka = k.dodaj(Rozmowa(kanal), Zlecenie(kanal_miejsce("8.1", "D1"), "U_ANIA", "x", [], True), "8.1")
    assert k.dokoncz_zlecenie(czeka, ANIA) == kol.Odp(False, kol.DOKONCZ_TRWA)
    with sesja() as s:
        s.get(ZlecenieWKolejce, czeka).stan = "gotowe"
    assert k.dokoncz_zlecenie(czeka, ANIA) == kol.Odp(False, kol.DOKONCZ_NIE_TEN_STAN)
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, czeka)
        w.stan, w.zrodlo = "przerwane", "rutyna"
    assert k.dokoncz_zlecenie(czeka, None) == kol.Odp(False, kol.DOKONCZ_RUTYNA)


def test_przerwana_rutyna_bez_przycisku(kolejka):  # noqa: F811
    kanal = Kanal()
    id_ = przerwane_po_restarcie(kolejka, kanal, ts="9.1", zrodlo="rutyna")
    k2 = kolejka(naraz=2, start=False)
    k2.zarejestruj(Rozmowa(kanal, lambda z: "nie powinno ruszyć"))
    k2.start()
    czekaj_az(lambda: kanal.teksty("9.1") == [kol.PRZERWANE_PROBY])
    assert stany()[id_] == "przerwane" and all(p is None for _, p in kanal.przyciski)


def test_dokoncz_z_aplikacji_wznawia_zlecenie_wlasciciela(kolejka):  # noqa: F811
    from fastapi.testclient import TestClient

    from openkamil.app import utworz_api

    kanal = Kanal()
    id_ = przerwane_po_restarcie(kolejka, kanal, ts="10.1")
    k2 = kolejka(naraz=2, start=False)
    k2.zarejestruj(Rozmowa(kanal, lambda z: "Gotowe."))
    k2.start()
    czekaj_az(lambda: kanal.teksty("10.1") == [kol.PRZERWANE_PROBY])
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1))
    obca = c.post(f"/zlecenia/{id_}/dokoncz", headers={"X-OpenKamil": "1", "Origin": "https://zla.example"})
    assert obca.status_code == 403 and stany()[id_] == "przerwane"
    r = c.post(f"/zlecenia/{id_}/dokoncz", headers={"X-OpenKamil": "1"})
    assert r.status_code == 200 and r.json() == {"ok": True, "tekst": kol.DOKONCZ_OK}
    czekaj_az(lambda: stany()[id_] == "gotowe")


def test_przycisk_dokoncz_w_slacku_to_akcja_a_nie_link():
    (_, akcje) = slack.bloki_z_przyciskiem("Przerwane.", kol.przycisk_dokoncz(12))
    (guzik,) = akcje["elements"]
    assert guzik["action_id"] == slack.AKCJA_DOKONCZ and guzik["value"] == "12" and "url" not in guzik
    assert guzik["text"]["text"] == "Dokończ"
    # Zwykły przycisk z adresem zostaje linkiem.
    from openkamil.rozmowa.model import Przycisk

    (_, akcje) = slack.bloki_z_przyciskiem("Połącz.", Przycisk("Połącz swoje AI", "https://example.test"))
    assert akcje["elements"][0]["url"] == "https://example.test"


def test_przycisk_dokoncz_w_teams_to_action_execute():
    karta = teams.karta_z_przyciskiem(kol.przycisk_dokoncz(12))["content"]
    (a,) = karta["actions"]
    assert (a["type"], a["verb"], a["data"], a["title"]) == ("Action.Execute", teams.DOKONCZ, {"id": "12"}, "Dokończ")


def test_aplikacja_widzi_przerwane_zlecenia_i_dokancza_je(kolejka):  # noqa: F811
    """Ekran główny aplikacji: lista przerwanych z ostatnich dni (bez rutyn i bez starych), a po „Dokończ” znika."""
    from fastapi.testclient import TestClient

    from openkamil.app import utworz_api

    k = kolejka(naraz=1, start=False)
    r = Rozmowa(Kanal())
    ids = [
        k.dodaj(r, Zlecenie(kanal_miejsce(f"9.{i}", "D1"), "U_ANIA", f"raport {i}", [], True), f"9.{i}")
        for i in range(4)
    ]
    teraz = datetime.now(UTC)
    with sesja() as s:
        for id_, stan, kiedy, zrodlo in (
            (ids[0], kol.PRZERWANE, teraz, "rozmowa"),
            (ids[1], kol.PRZERWANE, teraz - timedelta(days=kol.PRZERWANE_DNI + 1), "rozmowa"),
            (ids[2], kol.PRZERWANE, teraz, "rutyna"),
            (ids[3], kol.GOTOWE, teraz, "rozmowa"),
        ):
            w = s.get(ZlecenieWKolejce, id_)
            w.stan, w.zakonczono, w.zrodlo = stan, kiedy, zrodlo
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    (z,) = c.get("/ai/zlecenia/przerwane").json()
    assert (z["id"], z["kanal"], z["tekst"]) == (ids[0], "slack", "raport 0")
    assert datetime.fromisoformat(z["przerwano"]) == teraz
    assert c.post(f"/ai/zlecenia/{ids[0]}/dokoncz").json() == {"ok": True, "tekst": kol.DOKONCZ_OK}
    assert stany()[ids[0]] == kol.CZEKA
    assert c.get("/ai/zlecenia/przerwane").json() == []
    spoza = TestClient(utworz_api(), base_url="http://localhost", client=("10.0.0.5", 1))
    assert spoza.get("/ai/zlecenia/przerwane").status_code == 403


def test_usterka_w_kolejce_nie_konczy_sie_cisza(kolejka, monkeypatch):  # noqa: F811
    """Wykonawca wrócił, a potem coś się zepsuło: osoba czyta o tym i jednym kliknięciem kończy zlecenie."""
    kanal, proby = Kanal(), []

    def wykonawca(z):
        proby.append(z)
        if len(proby) == 1:
            z.sterowanie.odloz(None)
            return ""
        return "Raport gotowy."

    def zepsute(*_a):
        raise AttributeError("zepsute")

    monkeypatch.setattr(kol.KolejkaZlecen, "_odloz", zepsute)
    k = kolejka(naraz=2, start=False)
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    k.start()
    id_ = k.dodaj(r, Zlecenie(kanal_miejsce("8.1", "D1"), "U_ANIA", "zrób raport", [], True), "8.1")
    czekaj_az(lambda: stany()[id_] == "przerwane")
    assert kanal.teksty("8.1") == [kol.USTERKA] and kanal.przyciski[-1][1].etykieta == "Dokończ"
    assert k.dokoncz_zlecenie(id_, ANIA).ok
    czekaj_az(lambda: stany()[id_] == "gotowe")
    assert kanal.teksty("8.1")[-1] == "Raport gotowy."


# --- „Zleć jeszcze raz” po powrocie do kopii danych -----------------------------------------------------------------------
def zamkniete_po_kopii(kolejka, kanal, co, ts="11.1", rozmowa="D1", tekst="napisz do Marka", **dane):  # noqa: F811
    zl = Zlecenie(kanal_miejsce(ts, rozmowa), "U_ANIA", tekst, [], rozmowa == "D1")
    id_ = kolejka(naraz=2, start=False).dodaj(Rozmowa(kanal), zl, ts)
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        w.dane = json.dumps({**json.loads(w.dane), **dane})
        kol.zamknij_po_kopii(w, co)
    return id_


@pytest.mark.parametrize("co,tresc", [("moglo", kol.PO_KOPII_MOGLO), ("nic", kol.PO_KOPII_NIC)])
def test_zlec_jeszcze_raz_to_nowe_zlecenie_tej_osoby(kolejka, co, tresc):  # noqa: F811
    kanal = Kanal()
    slady = {"powod_przerwania": "limit", "czekania": 3, "odpowiedziane": True, "nota": kol.NOTA_PO_RESTARCIE}
    id_ = zamkniete_po_kopii(kolejka, kanal, co, **slady)
    widzial: list[Zlecenie] = []
    k = kolejka(naraz=2, start=False)
    k.zarejestruj(Rozmowa(kanal, lambda z: widzial.append(z) or "Gotowe."))
    k.start()
    komunikat = kol.PO_KOPII.format(tekst="napisz do Marka") + tresc
    czekaj_az(lambda: kanal.wyslane == [("11.1", komunikat)])  # tylko w rozmowie, z której przyszło
    przycisk = kanal.przyciski[0][1]
    assert (przycisk.etykieta, przycisk.akcja) == ("Zleć jeszcze raz", AKCJA_DOKONCZ) and widzial == []

    assert k.dokoncz_zlecenie(id_, BOB) == kol.Odp(False, kol.DOKONCZ_TYLKO_ZLECAJACY)
    assert k.dokoncz_zlecenie(id_, ANIA) == kol.Odp(True, kol.JESZCZE_RAZ_OK)
    assert not k.dokoncz_zlecenie(id_, ANIA).ok  # drugi klik nic nie zleca
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "zatrzymane"])
    assert stany()[id_] == "zatrzymane" and kanal.teksty("11.1") == [komunikat, "Gotowe."]
    (zl,) = widzial
    assert (zl.tekst, zl.zlecajacy, zl.prywatna) == ("napisz do Marka", "U_ANIA", True)
    assert zl.nota == (kol.NOTA_JESZCZE_RAZ if co == "moglo" else None)
    assert powtorki.po_kopii(zl.ciag) == (co == "moglo")


def test_napisane_w_watku_zamiast_klikniecia_tez_pilnuje_kart(kolejka):  # noqa: F811
    kanal = Kanal()
    zamkniete_po_kopii(kolejka, kanal, "moglo")
    k = kolejka(naraz=2, start=False)
    id_ = k.dodaj(Rozmowa(kanal), Zlecenie(kanal_miejsce("11.1", "D1"), "U_ANIA", "zrób to", [], True), "11.2")
    with sesja() as s:
        assert powtorki.po_kopii(json.loads(s.get(ZlecenieWKolejce, id_).dane)["ciag"])


def test_dwa_klikniecia_naraz_zlecaja_raz(kolejka):  # noqa: F811
    """Telefon i komputer w tej samej chwili: oba widzą zlecenie jeszcze przerwane."""
    id_ = zamkniete_po_kopii(kolejka, Kanal(), "moglo")
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        d = json.loads(w.dane)
        assert [kol._jeszcze_raz(s, w, d), kol._jeszcze_raz(s, w, d)] == [True, False]
    assert sorted(stany().values()) == ["czeka", "zatrzymane"]


def test_kto_zlecal_po_angielsku_dostaje_wszystko_po_angielsku(kolejka):  # noqa: F811
    kanal = Kanal()
    slowa = "Please send the report to Mark. Then write to Ola: thanks"
    id_ = zamkniete_po_kopii(kolejka, kanal, "moglo", tekst=slowa)
    k = kolejka(naraz=2, start=False)
    k.zarejestruj(Rozmowa(kanal, lambda _: "Done."))
    k.start()
    czekaj_az(lambda: len(kanal.przyciski) == 1)
    tekst, przycisk = kanal.przyciski[0]
    assert tekst.startswith(
        f"I went back to an earlier data backup, so I closed this task:\n“{slowa}”\n\nSomething may"
    )
    assert (przycisk.etykieta, przycisk.akcja, przycisk.wartosc) == ("Run Again", AKCJA_DOKONCZ, str(id_))
    assert k.dokoncz_zlecenie(id_, BOB).tekst == "Only the person who asked for this task can finish it."
    assert k.zatrzymaj_zlecenie(id_, ANIA).tekst == "This task has already ended, so there’s nothing to stop."
    assert k.dokoncz_zlecenie(id_, ANIA) == kol.Odp(True, "Running it again. The result will come in the same thread.")
    czekaj_az(lambda: "gotowe" in stany().values())


def test_jezyk_z_wczesniejszych_slow_tej_osoby_a_nie_kamila():
    def zl(tekst, *historia):
        return Zlecenie(kanal_miejsce("1.1", "D1"), "U_ANIA", tekst, list(historia), True)

    ania = Wpis("1", "U_ANIA", "Can you send the report to the client?")
    kamil = Wpis("2", None, "This is the report for the client.", od_kamila=True)
    bob = Wpis("3", "U_BOB", "This is the report for the client.")
    assert kol.po_ludzku(kol.NIE_MA, zl("ok", ania)) == "I couldn’t find this task."
    for polskie in (zl("ok"), zl("ok", kamil, bob), zl("wyślij to", ania), zl("napisz do Marka")):
        assert kol.po_ludzku(kol.NIE_MA, polskie) == kol.NIE_MA
