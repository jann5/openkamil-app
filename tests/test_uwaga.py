"""Prośby Kamila o pomoc człowieka i karta „Wymaga uwagi” w Slacku (atrapa Slacka, bez internetu)."""

import json
import time

import pytest
from slack_sdk import WebClient

from openkamil import config, narzedzia, uwaga
from openkamil.bot import utworz_bota
from openkamil.kanaly import slack as kanal_slacka
from openkamil.przegladarka import na_zywo
from openkamil.rozmowa import Odpowiedz

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_zgoda import KTO_ANIA, WATEK, bloki, przyciski
from .test_zgoda import slack as slack  # noqa: F401 - fikstura

KTO_BARTEK = f"slack:{ZESPOL}:{BARTEK}"


class FalszywyMost:
    """Stan przejęć jak w aplikacji: człowiek kończy w pasku okna albo karta na czacie kończy przez most."""

    def __init__(self):
        self.stany: dict[str, str] = {}
        self.zakonczone: list[tuple[str, str]] = []

    def stan(self, id_: str) -> str:
        return self.stany.get(id_, "nie_ma")

    def koniec(self, id_: str, stan: str) -> None:
        self.zakonczone.append((id_, stan))
        self.stany[id_] = stan


@pytest.fixture(autouse=True)
def czysto(monkeypatch):
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(uwaga, "ODSTEP_S", 0.05)
    monkeypatch.setattr(uwaga, "_watek", None)  # wątek z innego pliku testów śpi jeszcze zwykłym odstępem
    m = FalszywyMost()
    uwaga.ustaw_most(m.stan, m.koniec)
    yield m
    uwaga.ustaw_most(None, None)  # type: ignore[arg-type]


def test_rozstrzyga_tylko_zlecajacy_i_tylko_raz(czysto):
    p = uwaga.zapisz("j1", "kod_sms", "Kod przyszedł SMS-em.", "bank.example", KTO_ANIA, "")
    assert p.tytul == "Kamil prosi: wpisz kod z SMS-a albo e-maila (bank.example)"
    assert [x.id for x in uwaga.czekajace(["j1", "j1", "j9"])] == ["j1"]

    r = uwaga.rozstrzygnij("j1", uwaga.ZROBIONE, KTO_BARTEK)
    assert not r.ok and "tylko osoba, która zleciła" in r.tekst and czysto.zakonczone == []

    r = uwaga.rozstrzygnij("j1", uwaga.ZROBIONE, KTO_ANIA)
    assert r.ok and r.tekst == "Gotowe" and czysto.zakonczone == [("j1", "zrobione")]
    r = uwaga.rozstrzygnij("j1", uwaga.ANULOWANE, KTO_ANIA)
    assert not r.ok and "już zamknięta" in r.tekst and len(czysto.zakonczone) == 1
    assert uwaga.czekajace(["j1"]) == []

    assert not uwaga.rozstrzygnij("j7", uwaga.ZROBIONE, KTO_ANIA).ok  # nie ma takiej prośby


def test_ta_sama_karta_nadpisuje_powod_a_nowa_po_koncu_jest_swieza():
    uwaga.zapisz("j1", "logowanie", "", "a.example", KTO_ANIA, "")
    p = uwaga.zapisz("j1", "captcha", "Test obrazkowy.", "a.example", KTO_ANIA, "")
    assert p.powod == "captcha" and len(uwaga._prosby) == 1  # noqa: SLF001
    uwaga.zakonczona("j1", "dziwny_stan")
    assert uwaga.prosba("j1").stan == uwaga.WYGASLO
    assert uwaga.zapisz("j1", "passkey", "", "a.example", KTO_ANIA, "").stan == uwaga.CZEKA


def test_gotowe_w_pasku_okna_zamyka_karte_i_wznawia(czysto):
    zdarzenia: list[str] = []
    uwaga.zapisz("j1", "logowanie", "", "a.example", KTO_ANIA, "")
    czysto.stany["j1"] = "czeka"
    p = uwaga.przypisz(
        "j1",
        miejsce=object(),  # type: ignore[arg-type]
        zadanie="pobierz fakturę",
        wznow=lambda p: zdarzenia.append("wznow"),
        odswiez=lambda p: zdarzenia.append(f"karta:{p.stan}"),
    )
    assert p is not None and uwaga.sprawdz_teraz() == 1 and zdarzenia == []
    czysto.stany["j1"] = "zrobione"  # człowiek kliknął Gotowe w pasku okna
    for _ in range(100):
        if len(zdarzenia) >= 2:  # „wznow” dochodzi chwilę po karcie
            break
        time.sleep(0.02)
    assert zdarzenia == ["karta:zrobione", "wznow"]
    assert "pobierz fakturę" in uwaga.polecenie_wznowienia(p) and "a.example" in uwaga.polecenie_wznowienia(p)

    # Anulowanie i wygaśnięcie zamykają kartę bez wznawiania.
    zdarzenia.clear()
    uwaga.zapisz("j2", "logowanie", "", "", KTO_ANIA, "")
    uwaga.przypisz(
        "j2",
        miejsce=object(),  # type: ignore[arg-type]
        zadanie="x",
        wznow=lambda p: zdarzenia.append("wznow"),
        odswiez=lambda p: zdarzenia.append(f"karta:{p.stan}"),
    )
    czysto.stany["j2"] = "nie_ma"  # aplikacja uruchomiona ponownie
    assert uwaga.sprawdz_teraz() == 0 and zdarzenia == ["karta:wygaslo"]


def test_karta_wymaga_uwagi_w_slacku_i_gotowe(slack, czysto, monkeypatch):  # noqa: F811
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47999")

    def wykonawca(z):
        slack.zlecenia.append(z)
        if len(slack.zlecenia) > 1:  # wznowienie po „Gotowe”
            return Odpowiedz("Zalogowane, faktura pobrana.")
        uwaga.zapisz("j1", "captcha", "Strona pyta o obrazki.", "sklep.example", KTO_ANIA, "")
        czysto.stany["j1"] = "czeka"
        return Odpowiedz("Potrzebuję Twojej pomocy w oknie przeglądarki.", prosby=("j1",))

    slack.app = utworz_bota(
        config.ustawienia(),
        wykonawca=wykonawca,
        uruchom=lambda f: f(),
        client=WebClient(token="xoxb-test", base_url=slack.atrapa.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    slack.wyslij("pobierz fakturę ze sklepu")
    tekst, karta = slack.atrapa.wyslane()[:2]
    assert tekst["text"] == "Potrzebuję Twojej pomocy w oknie przeglądarki."
    assert karta["thread_ts"] == WATEK and karta["text"].startswith("Wymaga uwagi: Kamil prosi: rozwiąż test")
    b = bloki(karta)
    assert "Strona pyta o obrazki." in json.dumps(b, ensure_ascii=False)
    pr = przyciski(b)
    assert [x["text"]["text"] for x in pr] == ["Przejmij przeglądarkę", "Gotowe", "Anuluj"]
    assert pr[0]["url"].startswith("http://127.0.0.1:47999/przegladarka/na-zywo/")
    assert pr[0]["url"].rsplit("/", 1)[1] == na_zywo.bilet("j1")  # ten sam bilet przy kolejnej karcie
    instrukcja = json.dumps(b, ensure_ascii=False)
    assert "Kliknij „Przejmij przeglądarkę”" in instrukcja and "nie zobaczy Twojego hasła" in instrukcja
    assert uwaga.prosba("j1").wiadomosc  # zapamiętane ts karty

    def klik(akcja: str, kto: str) -> None:
        slack.interakcja(
            {
                "type": "block_actions",
                "team": {"id": ZESPOL},
                "user": {"id": kto, "team_id": ZESPOL},
                "container": {"type": "message", "channel_id": "D1", "message_ts": "9.9", "thread_ts": WATEK},
                "channel": {"id": "D1"},
                "message": {"ts": "9.9", "thread_ts": WATEK},
                "actions": [{"action_id": akcja, "block_id": "kamil_prosba_j1", "value": "j1", "type": "button"}],
            }
        )

    klik(kanal_slacka.AKCJA_PROSBA_GOTOWE, BARTEK)  # ktoś inny: tylko cicha odpowiedź, prośba czeka
    assert slack.wywolania("chat.postEphemeral") and uwaga.prosba("j1").stan == uwaga.CZEKA
    klik(kanal_slacka.AKCJA_PROSBA_GOTOWE, ANIA)
    assert czysto.zakonczone == [("j1", "zrobione")]
    zmiana = slack.wywolania("chat.update")[-1]
    assert "Gotowe" in json.dumps(bloki(zmiana), ensure_ascii=False) and not przyciski(bloki(zmiana))
    assert len(slack.zlecenia) == 2 and "Człowiek kliknął „Gotowe”" in slack.zlecenia[1].tekst
    assert "pobierz fakturę ze sklepu" in slack.zlecenia[1].tekst
    assert not any("dokańczam" in w["text"] for w in slack.atrapa.wyslane())  # klik widać na karcie
