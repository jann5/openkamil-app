"""Poprawki po teście w Slacku: pliki do wątku i z wątku, wpis na kanale po zgodzie, kolejka zleceń.

Slacka udaje lokalny serwer HTTP (atrapa). Pobieranie plików ze Slacka jest podmienione; nic nie idzie do internetu.
"""

import threading
import time
from types import SimpleNamespace

import pytest
from slack_sdk import WebClient

from openkamil import config, narzedzia, szkice, wykonawca, zachowanie, zgoda
from openkamil.__main__ import migruj
from openkamil.bot import utworz_bota
from openkamil.kanaly import slack as kanal_slacka
from openkamil.kanaly import slack_kanal, slack_wpis
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.providers import Busy
from openkamil.rozmowa import Odpowiedz, Zlecenie
from openkamil.rozmowa.model import Miejsce
from openkamil.rozmowa.obsluga import SAME_PLIKI, W_KOLEJCE
from openkamil.szkice import WYKONANY
from openkamil.wykonawca import Kolejka, po_polsku, udawana_zgoda

from .atrapa_slacka import ANIA, BARTEK, ZESPOL, AtrapaSlacka
from .test_zgoda import Slack, bloki, klik, przyciski

KTO_ANIA = f"slack:{ZESPOL}:{ANIA}"
W_SLACKU = Miejsce("slack", ZESPOL, "D1", "1.1")
CSV = "numer,brutto,status\nFV/1,123.00,nieopłacona\n".encode()


class Bot(Slack):
    """Bot z testów zgody, ale wynik zlecenia ustawia każdy test, a pliki z załączników są spisywane w trakcie."""

    def __init__(self, atrapa: AtrapaSlacka):
        super().__init__(atrapa)
        self.wynik = "ok"
        self.widziane: list[tuple[Zlecenie, dict[str, bytes]]] = []

    def wykonawca(self, z: Zlecenie):
        pliki = {p.name: p.read_bytes() for p in z.zalaczniki.iterdir()} if z.zalaczniki else {}
        self.widziane.append((z, pliki))
        return self.wynik(z) if callable(self.wynik) else self.wynik

    def teksty(self) -> list[str]:
        return [w["text"] for w in self.wywolania("chat.postMessage")]


PAMIECI = (
    *(slack_wpis._nazwy, slack_wpis._osoby, slack_wpis._bez_nazw, slack_wpis._listy, slack_wpis._niepelne),
    *(slack_kanal._wspolne, slack_kanal._goscie),
)


@pytest.fixture(autouse=True)
def bez_nazw_kanalow():
    """Nazwy kanałów poznane w jednym teście nie przechodzą do następnego."""
    for pamiec in PAMIECI:
        pamiec.clear()
    yield
    for pamiec in PAMIECI:
        pamiec.clear()


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-test")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaSlacka()
    b = Bot(atrapa)
    b.app = utworz_bota(
        config.ustawienia(),
        wykonawca=lambda z: b.wykonawca(z),
        uruchom=lambda f: f(),
        client=WebClient(token="xoxb-test", base_url=atrapa.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    yield b
    atrapa.shutdown()
    atrapa.server_close()


def plik_slacka(id_: str, nazwa: str, rozmiar: int = len(CSV), **reszta) -> dict:
    return {
        "id": id_,
        "name": nazwa,
        "size": rozmiar,
        "url_private_download": f"https://files.slack.com/files-pri/{ZESPOL}-{id_}/download/{nazwa}",
        **reszta,
    }


@pytest.fixture
def pobrane(monkeypatch):
    """Pobieranie ze Slacka podmienione: nazwa pliku -> treść (albo wyjątek); zapisuje, o co prosiliśmy."""
    pliki: dict[str, bytes | Exception] = {}
    prosby: list[tuple[str, str]] = []

    def pobierz(adres: str, token: str, limit: int) -> bytes:
        prosby.append((adres, token))
        t = pliki.get(adres.rsplit("/", 1)[-1], b"")
        if isinstance(t, Exception):
            raise t
        return t

    monkeypatch.setattr(kanal_slacka, "_pobierz_http", pobierz)
    return pliki, prosby


# --- 1. gotowe pliki do wątku ------------------------------------------------------------------------------------------


def test_gotowy_plik_idzie_do_watku_przed_tekstem(bot, tmp_path):
    pdf = tmp_path / "Oferta - Złoty Kłos.pdf"
    pdf.write_bytes(b"%PDF-1.4 oferta")
    bot.wynik = Odpowiedz("Oferta jest w załączonym PDF.", pliki=(pdf,))
    bot.wyslij("zrób ofertę")
    metody = bot.atrapa.metody()
    assert metody.index("files.getUploadURLExternal") < metody.index("files.completeUploadExternal")
    ostatni_wpis = len(metody) - 1 - metody[::-1].index("chat.postMessage")
    assert metody.index("files.completeUploadExternal") < ostatni_wpis
    (koniec,) = bot.wywolania("files.completeUploadExternal")
    assert koniec["channel_id"] == "D1" and koniec["thread_ts"] == "1.1"
    assert bot.atrapa.przeslane == [b"%PDF-1.4 oferta"]
    assert bot.teksty()[-1] == "Oferta jest w załączonym PDF."


def test_gdy_plik_nie_doszedl_tekst_mowi_to_wprost(bot, tmp_path):
    pdf = tmp_path / "Oferta.pdf"
    pdf.write_bytes(b"%PDF")
    bot.atrapa.bledy["files.getUploadURLExternal"] = "missing_scope"
    bot.wynik = Odpowiedz("Oferta jest w załączonym PDF.", pliki=(pdf,))
    bot.wyslij("zrób ofertę")
    tekst = bot.teksty()[-1]
    assert tekst.startswith("Uwaga: nie udało mi się wysłać pliku do wątku")
    assert "uprawnienia do wysyłania plików" in tekst and "Oferta.pdf" in tekst
    assert bot.atrapa.przeslane == []


# --- 2. pliki z wątku do zlecenia ---------------------------------------------------------------------------------------


def test_plik_z_watku_trafia_do_zalacznikow_i_znika_po_zleceniu(bot, pobrane):
    pliki, prosby = pobrane
    pliki["faktury_listopad.csv"] = CSV
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {"ts": "1.1", "user": ANIA, "files": [plik_slacka("F1", "faktury_listopad.csv")]}
    ]
    bot.wynik = "Suma brutto: 123,00 zł."
    bot.wyslij("policz faktury z pliku")
    ((zl, z_plikami),) = bot.widziane
    assert z_plikami == {"faktury_listopad.csv": CSV} and zl.uwagi == ()
    ((adres, token),) = prosby
    assert adres.startswith("https://files.slack.com/") and token == "xoxb-test"  # noqa: S105  (atrapa)
    assert not zl.zalaczniki.exists()  # katalog tymczasowy usunięty po odpowiedzi
    (odczyt,) = [a for m, a in bot.atrapa.odczyty if m == "conversations.replies"]
    assert odczyt["channel"] == "D1" and odczyt["ts"] == "1.1"
    assert bot.teksty()[-1] == "Suma brutto: 123,00 zł."


def test_w_rozmowie_prywatnej_liczy_sie_plik_tuz_przed_prosba_tylko_od_zlecajacego(bot, pobrane):
    pliki, _ = pobrane
    pliki["faktury.csv"] = CSV
    pliki["cudzy.csv"] = CSV
    bot.atrapa.wiadomosci["conversations.history"] = [
        {"ts": "1.0", "user": ANIA, "files": [plik_slacka("F1", "faktury.csv")]},
        {"ts": "0.9", "user": BARTEK, "files": [plik_slacka("F2", "cudzy.csv")]},
    ]
    bot.wyslij("policz faktury z pliku wyżej")
    ((_, z_plikami),) = bot.widziane
    assert z_plikami == {"faktury.csv": CSV}


def test_sam_plik_bez_tekstu_kamil_pyta_co_zrobic(bot, pobrane):
    pliki, _ = pobrane
    pliki["faktury.csv"] = CSV
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {"ts": "1.1", "user": ANIA, "files": [plik_slacka("F1", "faktury.csv")]}
    ]
    bot.wyslij("")
    assert bot.widziane == []
    assert bot.teksty()[-1] == SAME_PLIKI.format(pliki="faktury.csv")


def test_pliki_z_watku_ida_do_pracy_a_uwagi_mowia_co_dalej(bot, pobrane):
    """Każdy rodzaj pliku trafia do pracy (ZIP otworzy kod_uruchom); uwaga tylko tam, gdzie trzeba coś zrobić."""
    pliki, _ = pobrane
    pliki["dobry.csv"] = CSV
    pliki["zdjecie.png"] = b"\x89PNG\r\n\x1a\n"
    pliki["archiwum.zip"] = b"PK\x03\x04"
    pliki["sredni.csv"] = CSV
    pliki["zablokowany.pdf"] = PermissionError("strona logowania")
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {
            "ts": "1.1",
            "user": ANIA,
            "files": [
                plik_slacka("F1", "archiwum.zip", rozmiar=4),
                plik_slacka("F2", "olbrzym.mov", rozmiar=500 * 1024 * 1024),
                plik_slacka("F3", "zablokowany.pdf"),
                plik_slacka("F4", "dobry.csv"),
                plik_slacka("F5", "stary.csv", mode="tombstone"),
                plik_slacka("F6", "zdjecie.png"),
                plik_slacka("F7", "sredni.csv", rozmiar=30 * 1024 * 1024),
                plik_slacka("F8", "umowa", mode="external", external_url="https://docs.google.com/d/1"),
                plik_slacka("F9", "Plan", filetype="quip", permalink="https://firma.slack.com/docs/T1/F9"),
            ],
        }
    ]
    bot.wynik = "Policzone."
    bot.wyslij("policz")
    ((zl, z_plikami),) = bot.widziane
    assert sorted(z_plikami) == ["archiwum.zip", "dobry.csv", "sredni.csv", "zdjecie.png"]
    uwagi = " ".join(zl.uwagi)
    assert "archiwum.zip" not in uwagi and "zdjecie.png" not in uwagi and "sredni.csv" not in uwagi
    assert "olbrzym.mov ma 500 MB" in uwagi and "folderu" in uwagi
    assert "stary.csv" in uwagi
    assert "https://docs.google.com/d/1" in uwagi and "przeglądarce" in uwagi
    assert "kanwa Slacka" in uwagi and "https://firma.slack.com/docs/T1/F9" in uwagi
    assert "Dodaj do Slacka" in uwagi  # brak files:read: co kliknąć
    tekst = bot.teksty()[-1]
    assert tekst.startswith("Policzone.\n\nUwaga: ") and "zablokowany.pdf" in tekst


def test_ponad_limit_plikow_mowi_ktore_zostaly(monkeypatch, tmp_path):
    monkeypatch.setattr(kanal_slacka, "MAX_PLIKOW", 2)
    pliki = [plik_slacka(f"F{i}", f"p{i}.csv") for i in range(4)]
    zapisane, uwagi = kanal_slacka.zapisz_pliki(pliki, tmp_path, "t", lambda a, t, limit: CSV)
    assert zapisane == ["p0.csv", "p1.csv"]
    (u,) = uwagi
    assert "p2.csv, p3.csv" in u and "ZIP" in u and "Dobiorę" in u


def test_strona_html_zamiast_pliku_to_brak_uprawnienia(bot, pobrane):
    pliki, _ = pobrane
    pliki["oferta.pdf"] = b"<!DOCTYPE html><html>zaloguj</html>"
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {"ts": "1.1", "user": ANIA, "files": [plik_slacka("F1", "oferta.pdf")]}
    ]
    bot.wyslij("przeczytaj")
    ((zl, z_plikami),) = bot.widziane
    assert z_plikami == {} and "uprawnienia do czytania plików" in zl.uwagi[0]


def test_uwagi_o_plikach_ida_do_modelu(monkeypatch):
    from openkamil.wykonawca import Wynik, wykonawca

    dostal = {}

    def atrapa(tekst, *a, **kw):
        dostal["tekst"] = tekst
        return Wynik("ok")

    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", atrapa)
    zl = Zlecenie(W_SLACKU, ANIA, "policz", [], True, uwagi=("Pliku x.png nie przeczytam.",))
    wykonawca()(zl)
    assert "Pliku x.png nie przeczytam." in dostal["tekst"]
    assert "nie pisz, że w wątku nie ma plików" in dostal["tekst"]


@pytest.mark.parametrize(
    "adres",
    [
        "http://files.slack.com/x",
        "https://evil.example.com/files.slack.com/x",
        "https://files.slack.com.evil.example/x",
        "file:///etc/passwd",
    ],
)
def test_pobieranie_tylko_z_https_slacka(adres):
    assert not kanal_slacka._host_slacka(adres)
    with pytest.raises(OSError, match="spoza Slacka"):
        kanal_slacka._pobierz_http(adres, "xoxb-test", 100)


def test_adresy_plikow_slacka_sa_dozwolone():
    assert kanal_slacka._host_slacka("https://files.slack.com/files-pri/T1-F1/download/a.csv")


def test_bezpieczne_nazwy_plikow():
    zajete: set[str] = set()
    assert kanal_slacka._bezpieczna_nazwa("../../etc/passwd", zajete) == "passwd"
    assert kanal_slacka._bezpieczna_nazwa("Faktury listopad.CSV", zajete) == "Faktury listopad.csv"
    assert kanal_slacka._bezpieczna_nazwa("faktury listopad.csv", zajete) == "faktury listopad (2).csv"
    assert kanal_slacka._bezpieczna_nazwa("a<b>|c.pdf", zajete) == "a_b__c.pdf"


# --- 3. wpis na kanale po zgodzie ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kanal", "adres", "etykieta", "osoba"),
    [
        ("<#C0NEW1234|new-channel>", "C0NEW1234", "#new-channel", False),
        ("<#C0NEW1234>", "C0NEW1234", "kanał C0NEW1234", False),
        ("#new-channel", "#new-channel", "#new-channel", False),
        ("C0NEW1234", "C0NEW1234", "kanał C0NEW1234", False),
        ("<@U0ANIA123>", "U0ANIA123", "osoba U0ANIA123", True),
        ("U0ANIA123", "U0ANIA123", "osoba U0ANIA123", True),
    ],
)
def test_cel_wpisu(kanal, adres, etykieta, osoba):
    c = slack_wpis.cel(kanal)
    assert (c.adres, c.etykieta, c.osoba) == (adres, etykieta, osoba)


@pytest.mark.parametrize("zly", ["", "jan@example.com", "<!channel>", "#Zła Nazwa"])
def test_zly_cel_wpisu(zly):
    with pytest.raises(BladPamieci):
        slack_wpis.cel(zly)


def test_wpis_bez_glosnych_wzmianek():
    t = slack_wpis.tekst_wpisu("Uwaga <!channel> i <!here|here>, oraz <!subteam^S123|@devs>")
    assert t == "Uwaga @channel i @here, oraz @devs"
    with pytest.raises(BladPamieci):
        slack_wpis.tekst_wpisu("x" * (slack_wpis.MAX_TEKST + 1))


def praca_w_slacku(**kw) -> narzedzia.Praca:
    return narzedzia.Praca(Gdzie(WLASCICIEL, f"slack:{ZESPOL}", autor=ANIA), kto=KTO_ANIA, miejsce=W_SLACKU, **kw)


def test_narzedzie_slacka_tylko_w_zleceniach_ze_slacka():
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "slack_napisz")
    assert n.podglad is not None and "slack_napisz" in narzedzia.ZA_ZGODA
    assert n.dostepne(praca_w_slacku())
    assert not n.dostepne(narzedzia.Praca(Gdzie(WLASCICIEL, "aplikacja"), kto=WLASCICIEL))
    assert not n.dostepne(praca_w_slacku(zapis=False))  # dostawca bez zapisu (Gemini)
    assert not n.dostepne(praca_w_slacku(przeglad=True))


def szkic_wpisu(kanal="<#C0NEW1234|new-channel>", tekst="Cześć zespole <!channel>!") -> int:
    """Jak Kamil w trakcie zlecenia: slack_napisz zapisuje szkic i niczego nie wysyła."""
    p = praca_w_slacku()
    n = narzedzia._po_nazwie("slack_napisz", p=p)
    wynik = narzedzia._uruchom(p, n, {"kanal": kanal, "tekst": tekst})
    assert "czeka na zgodę" in wynik
    return p.szkice[0]


def wpisy_na_kanale(bot: Bot) -> list[dict]:
    return [w for w in bot.wywolania("chat.postMessage") if w.get("channel") == "C0NEW1234"]


def slowa(blok) -> str:
    """Tekst bloku rich_text; link do kanału albo osoby jak w mrkdwn."""
    return "".join(
        e.get("text") or (f"<#{e['channel_id']}>" if e["type"] == "channel" else f"<@{e.get('user_id')}>")
        for czesc in blok["elements"]
        for e in czesc["elements"]
        if e["type"] != "emoji"
    )


def test_karta_wpisu_a_po_kliknieciu_wpis_dokladnie_raz(bot):
    id_ = szkic_wpisu()
    assert wpisy_na_kanale(bot) == []
    bot.wynik = Odpowiedz("Przygotowałem wpis na #new-channel, czeka na Twoją zgodę.", szkice=(id_,))
    bot.wyslij("napisz na #new-channel, że jutro demo")
    b = bloki(bot.wywolania("chat.postMessage")[-1])
    pola = slowa(b[0])
    assert "Komu: <#C0NEW1234>" in pola and "Slack, jako wpis Kamila" in pola
    assert [e["text"]["text"] for e in przyciski(b)] == ["Zatwierdź", "Odrzuć", "Popraw"]
    assert wpisy_na_kanale(bot) == []

    karta = zgoda.karta(id_)[1]
    bot.interakcja(klik("kamil_zatwierdz", id_, ANIA, karta))
    bot.interakcja(klik("kamil_zatwierdz", id_, ANIA, karta))
    (wpis,) = wpisy_na_kanale(bot)
    assert wpis["text"] == "Cześć zespole @channel!" and "thread_ts" not in wpis
    sz = szkice.szkic(id_)
    assert sz.stan == WYKONANY and sz.wynik == "Wpis jest na kanale #new-channel."


def test_kanal_bez_nazwy_na_karcie_jako_link_a_nie_surowe_id(bot):
    """Slack często przysyła kanał jako <#C…|> bez nazwy; karta ma pokazać #nazwę (link), nie identyfikator."""
    id_ = szkic_wpisu(kanal="<#C0NEW1234|>")
    assert szkice.szkic(id_).tytul == "Napisać na kanale C0NEW1234 w Slacku"
    bot.wynik = Odpowiedz("Przygotowałem wpis.", szkice=(id_,))
    bot.wyslij("napisz na kanale")
    karta = bot.wywolania("chat.postMessage")[-1]
    assert "Napisać na kanale <#C0NEW1234> w Slacku" in slowa(bloki(karta)[0])
    assert karta["text"] == "Czeka na Twoją zgodę: Napisać na kanale <#C0NEW1234> w Slacku"

    bot.interakcja(klik("kamil_zatwierdz", id_, ANIA, zgoda.karta(id_)[1]))
    assert szkice.szkic(id_).wynik == "Wpis jest na kanale C0NEW1234."
    po = bot.wywolania("chat.update")[-1]
    naglowek = slowa(bloki(po)[0])
    assert "Wpis jest na kanale <#C0NEW1234>." in naglowek and "kanał C0NEW1234" not in str(bloki(po))


def test_link_do_kanalu_tylko_dla_wpisu_slacka():
    assert slack_wpis.w_slacku("plik_dopisz", {"kanal": "C0NEW1234"}, "C0NEW1234") == "C0NEW1234"
    assert slack_wpis.w_slacku("slack_napisz", {"kanal": "<@U0ANIA123>"}, "U0ANIA123") == "U0ANIA123"
    assert slack_wpis.w_slacku("slack_napisz", {"kanal": "C0NEW1234"}, "na kanale C0NEW1234.") == (
        "na kanale <#C0NEW1234>."
    )


def test_klik_innej_osoby_nie_publikuje(bot):
    id_ = szkic_wpisu()
    bot.wynik = Odpowiedz("Przygotowałem wpis.", szkice=(id_,))
    bot.wyslij("napisz na #new-channel")
    bot.interakcja(klik("kamil_zatwierdz", id_, BARTEK, zgoda.karta(id_)[1]))
    assert wpisy_na_kanale(bot) == []
    assert szkice.szkic(id_).stan == "czeka"


def test_kamila_nie_ma_na_kanale_mowi_co_zrobic():
    atrapa = AtrapaSlacka()
    try:
        atrapa.bledy["chat.postMessage"] = "not_in_channel"
        slack_wpis.zapamietaj(ZESPOL, WebClient(token="xoxb-test", base_url=atrapa.adres))  # noqa: S106  (atrapa)
        with pytest.raises(BladPamieci, match="/invite @Kamil"):
            slack_wpis.opublikuj(KTO_ANIA, "<#C0NEW1234|new-channel>", "Cześć")
    finally:
        atrapa.shutdown()
        atrapa.server_close()


@pytest.mark.parametrize("przegladarka", [False, True])
def test_kontekst_to_fakty_a_zasady_slacka_ma_narzedzie(monkeypatch, przegladarka):
    monkeypatch.setattr(zachowanie, "_przegladarka", lambda: przegladarka)
    k = zachowanie.kontekst(narzedzia=True, slack=True)
    assert zachowanie.SLACK_TAK in k and zachowanie.SLACK_TAK not in zachowanie.kontekst(narzedzia=True)
    # W bloku nie ma reguł pod usługi: jak wysłać, mówi narzędzie.
    for regula in ("Kalendarz", "Arkusze", "zgoda_czlowieka", "przegladarka_zatwierdz_klik", "<#C"):
        assert regula not in k
    slack = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "slack_napisz")
    opis = narzedzia.opis_dla_modelu(slack)
    assert "Zatwierdź / Odrzuć" in opis and "<#C…|nazwa>" in opis


@pytest.mark.parametrize(
    ("tekst", "udawana"),
    [
        ("Szkic maila jest gotowy do zatwierdzenia.", True),
        ("Mail czeka na Twoją zgodę.", True),
        ("Kliknij „Zatwierdź”, a wyślę.", True),
        ("Wyślę po Twoim zatwierdzeniu.", True),
        ("To tylko szkic do skopiowania, poczta nie jest podłączona.", False),
        ("Faktura czeka na zapłatę.", False),
        ("Wpis nie powstał i nie ma karty do zatwierdzenia.", False),
        ("Nic nie czeka na Twoją zgodę.", False),
        ("Nic nie wysłałem, mail czeka na Twoją zgodę.", True),
        ("Nie ma załącznika. Mail czeka na Twoją zgodę.", True),
        ("Jeśli wpis w Kalendarzu nadal czeka na zatwierdzenie, odrzuć go.", False),
        ("Wcześniejsza karta z Kalendarzem nadal czeka na zatwierdzenie.", False),
        ("Jeśli się zgadzasz, kliknij przycisk zatwierdź.", True),
        ("The email is ready for your approval.", True),
        ("I haven't sent anything, the draft is waiting for your approval.", True),
        ("Click Approve and I'll send it.", True),
        ("I’ll post it once you approve.", True),
        ("If you agree, press “Approve”.", True),
        ("There is no card waiting for your approval.", False),
        ("The invoice is waiting for payment.", False),
        ("If the earlier card is still waiting for your approval, decline it.", False),
        ("The older card is still waiting for your approval.", False),
        ("The manager approved the budget and it is ready.", False),
        ("Die E-Mail ist fertig, klicken Sie bitte auf „Zatwierdź“, dann wird sie gesendet.", True),
        ("Лист готовий, натисніть «Approve», і я його надішлю.", True),
        ("Der Bericht ist fertig und liegt im Ordner.", False),
    ],
)
def test_udawana_zgoda(tekst, udawana):
    assert udawana_zgoda(tekst) is udawana


@pytest.mark.parametrize(
    ("zapisal", "czekaja", "dopisek"),
    [(False, [], wykonawca.BEZ_KARTY[0]), (False, ["karta"], wykonawca.BEZ_NOWEJ_KARTY[0]), (True, [], "")],
)
def test_dopisek_o_karcie_nie_zaprzecza_temu_co_jest(monkeypatch, zapisal, czekaja, dopisek):
    monkeypatch.setattr(wykonawca.szkice, "czekajace", lambda _kto: czekaja)
    praca = SimpleNamespace(zapisal=zapisal, zlecajacy="slack:T1:U1", en=False)
    assert wykonawca.uwaga_o_karcie("Mail czeka na Twoją zgodę.", praca) == dopisek


def test_dopisek_o_karcie_po_angielsku(monkeypatch):
    monkeypatch.setattr(wykonawca.szkice, "czekajace", lambda _kto: [])
    praca = SimpleNamespace(zapisal=False, zlecajacy="slack:T1:U1", en=True)
    assert wykonawca.uwaga_o_karcie("The email is ready for your approval.", praca) == wykonawca.BEZ_KARTY[1]


# --- 4. kolejka zleceń -----------------------------------------------------------------------------------------------


def czekaj(warunek, s: float = 5) -> None:  # noqa: ANN001
    koniec = time.monotonic() + s
    while not warunek():
        assert time.monotonic() < koniec, "nie doczekałem się"
        time.sleep(0.01)


def test_kolejka_po_kolei_z_numerem_miejsca():
    k = Kolejka()
    kolejnosc: list[str] = []
    numery: dict[str, int] = {}
    pusc = threading.Event()

    def zlecenie(nazwa: str) -> None:
        with k.miejsce("konto", lambda nr: numery.__setitem__(nazwa, nr)):
            kolejnosc.append(nazwa)
            if nazwa == "A":
                pusc.wait(5)

    watki = []
    for i, nazwa in enumerate("ABC", start=1):
        t = threading.Thread(target=zlecenie, args=(nazwa,))
        t.start()
        watki.append(t)
        czekaj(lambda i=i: k.czeka("konto") == i)
    assert kolejnosc == ["A"]
    pusc.set()
    for t in watki:
        t.join(5)
    assert kolejnosc == ["A", "B", "C"] and numery == {"B": 1, "C": 2}
    assert k.czeka("konto") == 0


def test_kolejka_inne_konto_nie_czeka_a_za_dlugo_to_busy():
    k = Kolejka(limit_s=0.2)
    with k.miejsce("konto"):
        with k.miejsce("inne"):
            pass
        with pytest.raises(Busy), k.miejsce("konto"):
            pass
        assert k.czeka("konto") == 1
    assert k.czeka("konto") == 0


def test_w_kolejce_kamil_daje_znac_w_watku(bot):
    def wynik(z: Zlecenie) -> str:
        z.w_kolejce(2)  # tak woła go wykonawca, gdy konto kończy wcześniejsze zlecenia
        return "Zrobione."

    bot.wynik = wynik
    bot.wyslij("zrób raport")
    assert bot.teksty()[-2:] == [W_KOLEJCE.format(nr=2), "Zrobione."]


def slack_zespolu(bot: Bot) -> None:
    """Klient Slacka tego zespołu, jak po pierwszym zdarzeniu (warstwa Slacka go zapamiętuje)."""
    slack_wpis.zapamietaj(ZESPOL, WebClient(token="xoxb-test", base_url=bot.atrapa.adres))  # noqa: S106  (atrapa)


def test_kamila_nie_ma_na_kanale_wynik_mowi_od_razu_przed_szkicem(bot):
    """Kamila nie ma na kanale: szkicu nie ma, a wynik od razu mówi, co ma zrobić osoba (nie dopiero po „Zatwierdź”)."""
    slack_zespolu(bot)
    bot.atrapa.bledy["conversations.history"] = "not_in_channel"
    p = praca_w_slacku()
    n = narzedzia._po_nazwie("slack_napisz", p=p)
    wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": "<#C0NEW1234|social>", "tekst": "Cześć"})
    assert blad and "Kamila nie ma na kanale <#C0NEW1234>" in wynik and "/invite @Kamil" in wynik
    assert "jeszcze raz" in wynik and p.szkice == [] and n is not None
    assert wpisy_na_kanale(bot) == []


def test_kanal_prywatny_bez_kamila_tez_mowi_od_razu(bot):
    slack_zespolu(bot)
    bot.atrapa.bledy["conversations.history"] = "channel_not_found"
    p = praca_w_slacku()
    wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": "C0NEW1234", "tekst": "Cześć"})
    assert blad and "/invite @Kamil" in wynik and p.szkice == []


def test_inny_blad_sprawdzania_kanalu_nie_blokuje_szkicu(bot):
    slack_zespolu(bot)
    bot.atrapa.bledy["conversations.history"] = "ratelimited"
    assert szkice.szkic(szkic_wpisu()).stan == "czeka"


def test_karta_pokazuje_nazwe_kanalu_z_wczesniejszego_linku(bot):
    """Model raz podał <#C…|social>, potem samo C…: karta i tak mówi „#social”, nie identyfikator."""
    slack_wpis.cel("<#C0NEW1234|social>")
    id_ = szkic_wpisu(kanal="C0NEW1234")
    assert szkice.szkic(id_).tytul == "Napisać na kanale #social w Slacku"


def test_nazwa_kanalu_z_conversations_info_gdy_slack_pozwala(bot, monkeypatch):
    monkeypatch.setattr(
        WebClient, "conversations_info", lambda self, channel: {"channel": {"id": channel, "name": "social"}}
    )
    monkeypatch.setattr(slack_wpis, "_kanaly", lambda client: None)
    slack_zespolu(bot)
    id_ = szkic_wpisu(kanal="<#C0NEW1234|>")
    assert szkice.szkic(id_).tytul == "Napisać na kanale #social w Slacku"


@pytest.mark.parametrize(
    ("przed", "po"),
    [
        ("Numery wzięłem z faktur.", "Numery wziąłem z faktur."),
        ("Wzięłeś to z maila?", "Wziąłeś to z maila?"),
        ("Wzięłam dane z arkusza.", "Wzięłam dane z arkusza."),
        (
            "Kurs EUR to 4,27 zł.\n\nSources:\n- [NBP](https://nbp.pl)",
            "Kurs EUR to 4,27 zł.\n\nŹródła:\n- [NBP](https://nbp.pl)",
        ),
        ("**Sources:**\n- x", "**Źródła:**\n- x"),
        ("Open Sources: projekt", "Open Sources: projekt"),
        ("The PDF is attached.\n\nSources:\n- [NIW](https://niw.gov.pl)",) * 2,
        (
            "Raport jest gotowy.\n\nSources:\n- The state of coffee",
            "Raport jest gotowy.\n\nŹródła:\n- The state of coffee",
        ),
    ],
)
def test_odpowiedz_po_polsku(przed, po):
    assert po_polsku(przed) == po


KANALY = [
    {"id": "C0NEW1234", "name": "new-channel", "is_member": True},
    {"id": "C0SOCIAL1", "name": "social", "is_member": False},
    {"id": "C0OGOLNY1", "name": "ogolny", "is_member": True},
]


def test_kanalu_nie_ma_wynik_podaje_istniejace_kanaly(bot):
    """#general nie istnieje: szkicu nie ma, wynik wymienia prawdziwe kanały, żeby Kamil wybrał albo zapytał."""
    slack_zespolu(bot)
    bot.atrapa.kanaly = KANALY
    p = praca_w_slacku()
    wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": "#general", "tekst": "Cześć"})
    assert blad and "Kanału #general nie ma w tym Slacku" in wynik and p.szkice == []
    assert "#new-channel" in wynik and "#ogolny" in wynik and "#social (bez Kamila)" in wynik
    assert "zapytaj osobę" in wynik


def test_kanal_po_nazwie_z_listy_idzie_na_jego_id(bot):
    slack_zespolu(bot)
    bot.atrapa.kanaly = KANALY
    id_ = szkic_wpisu(kanal="#ogolny")
    sz = szkice.szkic(id_)
    assert sz.tytul == "Napisać na kanale #ogolny w Slacku" and sz.argumenty["kanal"] == "<#C0OGOLNY1|ogolny>"


def test_kanal_z_listy_bez_kamila_mowi_o_invite(bot):
    slack_zespolu(bot)
    bot.atrapa.kanaly = KANALY
    p = praca_w_slacku()
    wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": "<#C0SOCIAL1|>", "tekst": "Cześć"})
    assert blad and "/invite @Kamil" in wynik and p.szkice == []


def test_karta_pokazuje_imiona_i_kanaly_a_do_slacka_idzie_surowa_tresc(bot):
    slack_zespolu(bot)
    bot.atrapa.kanaly = KANALY
    bot.atrapa.osoby["U0ANIA123"] = {"id": "U0ANIA123", "profile": {"display_name": "Ania Nowak"}}
    tresc = "Cześć <@U0ANIA123>, demo jest na <#C0OGOLNY1>. <@U0OBCY999> też zapraszam."
    id_ = szkic_wpisu(kanal="<#C0NEW1234|>", tekst=tresc)
    sz = szkice.szkic(id_)
    assert sz.podglad == "Cześć @Ania Nowak, demo jest na #ogolny. <@U0OBCY999> też zapraszam."
    assert sz.argumenty["tekst"] == tresc
    bot.wynik = Odpowiedz("Przygotowałem wpis.", szkice=(id_,))
    bot.wyslij("napisz na kanale")
    bot.interakcja(klik("kamil_zatwierdz", id_, ANIA, zgoda.karta(id_)[1]))
    (wpis,) = wpisy_na_kanale(bot)
    assert wpis["text"] == tresc


def test_wiadomosc_do_osoby_z_imieniem_na_karcie(bot):
    slack_zespolu(bot)
    bot.atrapa.osoby["U0ANIA123"] = {"id": "U0ANIA123", "real_name": "Ania Nowak", "profile": {}}
    p = praca_w_slacku()
    wynik = narzedzia._uruchom(p, narzedzia._po_nazwie("slack_napisz", p=p), {"kanal": "<@U0ANIA123>", "tekst": "Hej"})
    assert "czeka na zgodę" in wynik
    assert szkice.szkic(p.szkice[0]).tytul == "Napisać wiadomość w Slacku, odbiorca: Ania Nowak"
