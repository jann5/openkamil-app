# ruff: noqa: F811
"""Po żadnej pracy nie zostaje wiadomość „Kamil pracuje…” z licznikiem i „Zatrzymaj”: przerwanej, skończonej bez łącza
ani tej, której ostatnia zmiana nie przeszła w komunikatorze."""

from datetime import timedelta

import pytest
from slack_sdk.errors import SlackApiError

from openkamil import kolejka as kol
from openkamil import kolejka_bloki, kolejka_zgody, po_tle
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly.slack import SlackKanal
from openkamil.rozmowa import Miejsce, Rozmowa, Zlecenie
from openkamil.rozmowa.postep import Postep, Stan, Widok

from .test_kolejka_trwala import Kanal, czekaj_az, kanal_miejsce, kolejka  # noqa: F401

M = Miejsce("slack", "T1", "D1", "1.0")


class KanalZBlokiem(Kanal):
    def __init__(self):
        super().__init__()
        self.zmiany: list[tuple[str | None, Widok]] = []
        self.usuniete: list[str] = []
        self.bez_lacza = False

    def pokaz_postep(self, miejsce, w, nr):  # noqa: ARG002
        if self.bez_lacza:
            raise ConnectionError("brak łącza")
        self.zmiany.append((nr, w))
        return nr or "500.1"

    def usun_postep(self, miejsce, nr):  # noqa: ARG002
        if self.bez_lacza:
            raise ConnectionError("brak łącza")
        self.usuniete.append(nr)


def _zostawione(kolejka, stan: str, linie: list[str], watek: str = "7.1", **zapis):
    """Zlecenie w danym stanie, po którym na czacie dalej stoi „Kamil pracuje…”."""
    kanal = KanalZBlokiem()
    k = kolejka(naraz=2, start=False)
    r = Rozmowa(kanal, lambda z: "nie ruszy")
    k.zarejestruj(r)
    id_ = k.dodaj(r, Zlecenie(kanal_miejsce(watek, "D1"), "U_ANIA", "zbierz dane", [], True), watek)
    kol.zapisz_postep(id_, {"nr": "500.1", "s": 300, "linie": linie, "zywa": True, **zapis})
    with sesja() as s:
        s.get(ZlecenieWKolejce, id_).stan = stan
    return k, kanal, id_


@pytest.mark.parametrize(
    ("stan", "linie", "jak", "usunieta"),
    [
        (kol.PRZERWANE, ["Zbieram dane."], Stan.PRZERWANE, False),
        (kol.PRZERWANE, [], Stan.PRZERWANE, False),
        (kol.BLAD, ["Zbieram dane."], Stan.PRZERWANE, False),
        (kol.ZATRZYMANE, [], Stan.PRZERWANE, False),
        (kol.GOTOWE, ["Zbieram dane."], Stan.ODPOWIEDZ, False),
        (kol.GOTOWE, [], None, True),  # pod spodem jest odpowiedź: pusta wiadomość znika
    ],
)
def test_wiadomosc_po_skonczonej_pracy_jest_domykana(kolejka, stan, linie, jak, usunieta):
    k, kanal, id_ = _zostawione(kolejka, stan, linie)
    kolejka_bloki.pilnuj(k, {})
    if usunieta:
        assert kanal.usuniete == ["500.1"] and not kanal.zmiany
    else:
        ((nr, w),) = kanal.zmiany
        assert (nr, w.stan, w.zatrzymaj, list(w.linie), w.minuty) == ("500.1", jak, None, linie, 5)
    assert kol.postep_zapisany(id_)["zywa"] is False
    kolejka_bloki.pilnuj(k, {})
    assert len(kanal.zmiany) + len(kanal.usuniete) == 1  # raz i koniec


@pytest.mark.parametrize("stan", [kol.CZEKA, kol.PRACUJE, kol.ODDAJE, po_tle.W_TLE, kolejka_zgody.NA_ZGODE])
def test_praca_ktora_trwa_zachowuje_swoja_wiadomosc(kolejka, stan):
    k, kanal, id_ = _zostawione(kolejka, stan, ["Zbieram dane."])
    kolejka_bloki.pilnuj(k, {})
    assert not kanal.zmiany and not kanal.usuniete and kol.postep_zapisany(id_)["zywa"] is True


def test_bez_lacza_probuje_pozniej_i_coraz_rzadziej(kolejka, monkeypatch):
    k, kanal, id_ = _zostawione(kolejka, kol.GOTOWE, ["Zbieram dane."], koniec=Stan.PYTA.value)
    teraz = [1000.0]
    monkeypatch.setattr(kolejka_bloki.time, "monotonic", lambda: teraz[0])
    proby: dict = {}
    kanal.bez_lacza = True
    kolejka_bloki.pilnuj(k, proby)
    assert proby[id_] == (1030.0, 60.0) and kol.postep_zapisany(id_)["zywa"] is True
    kanal.bez_lacza = False
    kolejka_bloki.pilnuj(k, proby)
    assert not kanal.zmiany  # jeszcze nie pora
    teraz[0] = 1031.0
    kolejka_bloki.pilnuj(k, proby)
    assert kanal.zmiany[-1][1].stan is Stan.PYTA  # tak, jak praca naprawdę się skończyła
    assert not proby and kol.postep_zapisany(id_)["zywa"] is False


def test_stare_wpisy_zostaja(kolejka):
    k, kanal, id_ = _zostawione(kolejka, kol.GOTOWE, ["Zbieram dane."])
    with sesja() as s:
        s.get(ZlecenieWKolejce, id_).zakonczono = kol._teraz() - kolejka_bloki.NAJDLUZEJ - timedelta(hours=1)
    kolejka_bloki.pilnuj(k, {})
    assert not kanal.zmiany


def test_uruchomiona_kolejka_sama_zamyka_wiadomosc_przerwanego_zlecenia(kolejka):
    k, kanal, id_ = _zostawione(kolejka, kol.PRZERWANE, ["Zbieram dane."])
    k.start()
    czekaj_az(lambda: kanal.zmiany and kol.postep_zapisany(id_)["zywa"] is False)
    assert kanal.zmiany[-1][1].stan is Stan.PRZERWANE


def test_nieudana_ostatnia_zmiana_zapisuje_czym_zamknac():
    kanal, zapisy = KanalZBlokiem(), []
    p = Postep(kanal, M, tik_s=None, utrwal=zapisy.append)
    p.dodaj("Zbieram dane.")
    kanal.bez_lacza = True
    p.zakoncz(Stan.ODPOWIEDZ)
    p.po_odpowiedzi(True)
    assert zapisy[-1]["zywa"] is True and zapisy[-1]["koniec"] == "odpowiedz"
    kanal.bez_lacza = False
    p.dogon()
    assert zapisy[-1]["zywa"] is False


def test_skasowana_pusta_wiadomosc_nie_zostaje_w_zapisie():
    kanal, zapisy = KanalZBlokiem(), []
    teraz = [0.0]
    p = Postep(kanal, M, tik_s=None, utrwal=zapisy.append, teraz=lambda: teraz[0])
    p.start()
    teraz[0] = 60.0
    p.tik()
    p.zakoncz(Stan.ODPOWIEDZ)
    p.po_odpowiedzi(True)
    assert kanal.usuniete == ["500.1"] and zapisy[-1] == {"nr": "500.1", "s": 60, "linie": [], "zywa": False}


class Klient:
    def __init__(self, blad: str):
        self.blad = blad

    def chat_update(self, **_):
        raise SlackApiError("x", {"ok": False, "error": self.blad})


def test_slack_mowi_o_nieudanej_zmianie_a_znikniętej_wiadomosci_nie_goni():
    w = Widok(Stan.PRZERWANE, 1, ("a",))
    kanal = SlackKanal(Klient("ratelimited"))
    with pytest.raises(SlackApiError):
        kanal.pokaz_postep(M, w, "500.1")
    kanal = SlackKanal(Klient("message_not_found"))
    assert kanal.pokaz_postep(M, w, "500.1") == "500.1"
