"""Teams na wspólnym rdzeniu rozmowy: aktywność Bot Framework → rdzeń → odpowiedź przez Bot Connector (atrapa)."""

import json

import pytest
from fastapi.testclient import TestClient

from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZdarzenieRozmowy
from openkamil.kanaly import teams
from openkamil.kanaly.teams import (
    BladTeams,
    Konektor,
    TeamsKanal,
    adres_dozwolony,
    na_teams,
    obsluz,
    tekst_postepu,
    zdarzenie_z_aktywnosci,
)
from openkamil.rozmowa import Miejsce, Odpowiedz, Przycisk, Zlecenie
from openkamil.rozmowa.model import Rodzaj
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rozmowa.postep import Postep, Stan, Widok

from .atrapa_teams import ANIA, BARTEK, DM_ANI, KAMIL, KANAL, TENANT, AtrapaTeams, aktywnosc


class Teams:
    def __init__(self, atrapa: AtrapaTeams):
        self.atrapa = atrapa
        self.kanal = TeamsKanal(Konektor(emulator=True))
        self.zlecenia: list[Zlecenie] = []
        self.wynik: str | Odpowiedz = "Gotowe."
        self.rozmowa = Rozmowa(self.kanal, self.wykonawca, uruchom=lambda f: f())

    def wykonawca(self, z: Zlecenie):
        self.zlecenia.append(z)
        return self.wynik

    def wyslij(self, a: dict) -> str:
        return obsluz(a, self.rozmowa, self.kanal)


@pytest.fixture
def t():
    migruj()
    atrapa = AtrapaTeams()
    yield Teams(atrapa)
    atrapa.shutdown()
    atrapa.server_close()


def test_wiadomosc_prywatna_to_zlecenie_i_odpowiedz_w_tej_rozmowie(t):
    assert t.wyslij(aktywnosc(t.atrapa, "1001", "Zrób listę faktur")) == "zlecenie"
    assert [z.tekst for z in t.zlecenia] == ["Zrób listę faktur"]
    z = t.zlecenia[0]
    assert z.prywatna and z.zlecajacy == ANIA
    assert z.miejsce == Miejsce("teams", TENANT, DM_ANI, "1001")
    wiad = t.atrapa.wiadomosci()
    assert len(wiad) == 1
    rozmowa, a = wiad[0]
    assert rozmowa == DM_ANI and a["text"] == "Gotowe." and a["textFormat"] == "markdown"
    assert [e["type"] for e in a["entities"]] == ["https://schema.org/Message"]  # w rozmowie prywatnej bez wzmianki
    assert a["entities"][0]["additionalType"] == [
        "AIGeneratedContent"
    ]  # Teams pokazuje przy niej „Wygenerowane przez AI”
    # Znak pracy: wskaźnik pisania przed odpowiedzią.
    assert any(a.get("type") == "typing" for _, a in t.atrapa.wyslane)


def test_kanal_tylko_po_wzmiance_i_odpowiedz_w_watku_z_wzmianka(t):
    watek = f"{KANAL};messageid=2001"
    assert t.wyslij(aktywnosc(t.atrapa, "2001", "dzień dobry wszystkim", rodzaj="channel", rozmowa=watek)) == "pomin"
    assert t.atrapa.wyslane == []
    assert t.wyslij(aktywnosc(t.atrapa, "2002", "policz sprzedaż", rodzaj="channel", rozmowa=watek, wzmianka=True)) == (
        "zlecenie"
    )
    z = t.zlecenia[-1]
    assert z.tekst == "policz sprzedaż" and not z.prywatna
    assert z.miejsce == Miejsce("teams", TENANT, KANAL, "2001")  # wątek to post, w którym oznaczono Kamila
    rozmowa, a = t.atrapa.wiadomosci()[-1]
    assert rozmowa == watek  # odpowiedź w wątku posta
    assert a["text"] == "<at>Ania Nowak</at> Gotowe."
    assert a["entities"][1:] == [
        {"type": "mention", "text": "<at>Ania Nowak</at>", "mentioned": {"id": ANIA, "name": "Ania Nowak"}}
    ]


def test_nowy_post_z_wzmianka_zaczyna_watek(t):
    # Post na kanale (nie odpowiedź): Teams podaje rozmowę kanału bez messageid. Odpowiedź idzie w wątek tego posta.
    t.wyslij(aktywnosc(t.atrapa, "3001", "zrób raport", rodzaj="channel", rozmowa=KANAL, wzmianka=True))
    assert t.zlecenia[-1].miejsce.watek == "3001"
    assert t.atrapa.wiadomosci()[-1][0] == f"{KANAL};messageid=3001"


def test_watek_sprzed_wzmianki_i_tlo_kanalu_z_wiadomosci_od_teams(t):
    # Dzięki uprawnieniu RSC Teams daje Kamilowi każdą wiadomość kanału. Kamil nie odpisuje na nie, ale po „@Kamil”
    # zna cały wątek (jak w Slacku) i ostatnie posty kanału przed nim.
    inny = f"{KANAL};messageid=5001"
    t.wyslij(aktywnosc(t.atrapa, "5001", "jutro spotkanie o 10", rodzaj="channel", rozmowa=KANAL, autor=BARTEK))
    t.wyslij(aktywnosc(t.atrapa, "5002", "pasuje", rodzaj="channel", rozmowa=inny))
    watek = f"{KANAL};messageid=6001"
    assert (
        t.wyslij(aktywnosc(t.atrapa, "6001", "klient chce stronę i logo", rodzaj="channel", rozmowa=KANAL)) == "pomin"
    )
    t.wyslij(aktywnosc(t.atrapa, "6002", "zdjęć nie chcą", rodzaj="channel", rozmowa=watek, autor=BARTEK))
    t.wyslij(aktywnosc(t.atrapa, "6003", "pomyłka", rodzaj="channel", rozmowa=watek, autor=BARTEK))
    t.wyslij(
        {**aktywnosc(t.atrapa, "6003", "", rodzaj="channel", rozmowa=watek, autor=BARTEK), "type": "messageDelete"}
    )
    t.wyslij(
        {
            **aktywnosc(t.atrapa, "6002", "zdjęć na razie nie chcą", rodzaj="channel", rozmowa=watek, autor=BARTEK),
            "type": "messageUpdate",
        }
    )
    assert t.atrapa.wyslane == []  # bez „@Kamil” Kamil milczy
    t.wyslij(aktywnosc(t.atrapa, "6004", "zrób ofertę", rodzaj="channel", rozmowa=watek, wzmianka=True))
    z = t.zlecenia[-1]
    assert [(w.autor, w.tekst) for w in z.historia if not w.usunieta] == [
        (ANIA, "klient chce stronę i logo"),
        (BARTEK, "zdjęć na razie nie chcą"),
        (ANIA, "@Kamil zrób ofertę"),
    ]
    assert [w.tekst for w in z.tlo] == ["jutro spotkanie o 10"]  # posty kanału, bez odpowiedzi z innych wątków


def test_watek_z_kanalu_nie_trafia_do_rozmowy_prywatnej(t):
    t.wyslij(aktywnosc(t.atrapa, "7001", "tajny plan", rodzaj="channel", rozmowa=KANAL, autor=BARTEK))
    t.wyslij(aktywnosc(t.atrapa, "7002", "co słychać?"))
    z = t.zlecenia[-1]
    assert z.prywatna and all("tajny" not in w.tekst for w in (*z.historia, *z.tlo))


def test_w_prowadzonym_watku_zlecajacy_pisze_dalej_bez_wzmianki_a_inni_nie(t):
    watek = f"{KANAL};messageid=4001"
    t.wyslij(aktywnosc(t.atrapa, "4001", "przygotuj ofertę", rodzaj="channel", rozmowa=watek, wzmianka=True))
    assert t.wyslij(aktywnosc(t.atrapa, "4002", "dodaj rabat 5%", rodzaj="channel", rozmowa=watek)) == "zlecenie"
    assert (
        t.wyslij(
            aktywnosc(
                t.atrapa, "4003", "ja bym nie dawał", rodzaj="channel", rozmowa=watek, autor=BARTEK, imie="Bartek"
            )
        )
        == "dopisz"
    )
    assert [z.tekst for z in t.zlecenia] == ["przygotuj ofertę", "dodaj rabat 5%"]
    # Kamil widzi w historii wątku całą rozmowę, także swoją odpowiedź.
    teksty = [w.tekst for w in t.zlecenia[-1].historia]
    assert teksty[0] == "@Kamil przygotuj ofertę" and "Gotowe." in teksty


def test_powtorzona_aktywnosc_nie_daje_drugiego_zlecenia(t):
    a = aktywnosc(t.atrapa, "5001", "zrób coś")
    t.wyslij(a)
    assert t.wyslij(a) == "pomin"
    assert len(t.zlecenia) == 1


def test_powitanie_raz_po_instalacji(t):
    inst = aktywnosc(t.atrapa, "i1", "", typ="installationUpdate", action="add")
    assert t.wyslij(inst) == "powitanie"
    assert t.wyslij({**inst, "type": "conversationUpdate", "membersAdded": [{"id": KAMIL}]}) == "dodany"
    wiad = t.atrapa.wiadomosci()
    assert len(wiad) == 1 and wiad[0][0] == DM_ANI
    assert "Dodaj do zespołu" in wiad[0][1]["text"] and "/invite" not in wiad[0][1]["text"]


def test_przycisk_jako_karta_adaptive(t):
    t.wynik = Odpowiedz("Połącz swoje konto AI.", przycisk=Przycisk("Połącz swoje AI", "https://example.com/start"))
    t.wyslij(aktywnosc(t.atrapa, "6001", "hej"))
    a = t.atrapa.wiadomosci()[-1][1]
    karta = a["attachments"][0]
    assert karta["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert karta["content"]["actions"] == [
        {"type": "Action.OpenUrl", "title": "Połącz swoje AI", "url": "https://example.com/start"}
    ]


def test_dziennik_zapisuje_odpowiedz_kamila(t):
    t.wyslij(aktywnosc(t.atrapa, "7001", "zrób coś"))
    with sesja() as s:
        wiersze = s.query(ZdarzenieRozmowy).filter_by(kanal="teams").order_by(ZdarzenieRozmowy.id).all()
        assert [(w.autor, w.tekst, w.od_kamila) for w in wiersze] == [
            (ANIA, "zrób coś", False),
            (None, "Gotowe.", True),
        ]


def test_postep_jedna_wiadomosc_edytowana_w_miejscu(t):
    t.wyslij(aktywnosc(t.atrapa, "8001", "zrób coś"))  # adres rozmowy znany
    m = Miejsce("teams", TENANT, DM_ANI, "8001")
    p = Postep(t.kanal, m, tik_s=None)
    p.start()
    p.dodaj("Czytam faktury.")
    p.dodaj("Liczę sumy.")
    p.zakoncz(Stan.ODPOWIEDZ)
    p.po_odpowiedzi(True)
    nowe = [a for _, a in t.atrapa.wiadomosci() if "Kamil pracuje" in a["text"]]
    assert len(nowe) == 1
    assert [nr for _, nr, _ in t.atrapa.zmienione] == ["1700000000003"] * 2
    ostatnia = t.atrapa.zmienione[-1][2]["text"]
    assert "✓ Czytam faktury." in ostatnia and "✓ Liczę sumy." in ostatnia and "Gotowe" not in ostatnia


def test_adres_rozmowy_przetrwa_restart(t):
    t.wyslij(aktywnosc(t.atrapa, "9001", "zrób coś"))
    nowy = TeamsKanal(Konektor(emulator=True))  # nowy proces: adres z bazy
    assert nowy.adres(DM_ANI) == t.atrapa.adres
    with pytest.raises(BladTeams):
        nowy.adres("a:nieznana")


def test_zdarzenia_edycji_usuniecia_i_reakcji(t):
    baza = aktywnosc(t.atrapa, "1", "x", rodzaj="channel", rozmowa=f"{KANAL};messageid=10")
    e = zdarzenie_z_aktywnosci(
        {
            **baza,
            "type": "messageUpdate",
            "id": "11",
            "channelData": {"tenant": {"id": TENANT}, "eventType": "editMessage"},
        }
    )
    assert (e.rodzaj, e.watek, e.wiadomosc, e.rozmowa) == (Rodzaj.EDYCJA, "10", "11", KANAL)
    u = zdarzenie_z_aktywnosci({**baza, "type": "messageDelete", "id": "11"})
    assert u.rodzaj is Rodzaj.USUNIECIE
    r = zdarzenie_z_aktywnosci(
        {**baza, "type": "messageReaction", "replyToId": "11", "reactionsAdded": [{"type": "like"}]}
    )
    assert (r.rodzaj, r.reakcja, r.watek) == (Rodzaj.REAKCJA_DODANA, "like", None)


def test_tekst_z_html_i_innymi_wzmiankami():
    a = {
        "type": "message",
        "id": "1",
        "text": "<p><at>Kamil</at> zapytaj <at>Bartek Kowal</at> o&nbsp;cennik</p><p>i daj znać</p>",
        "recipient": {"id": KAMIL},
        "from": {"id": ANIA},
        "conversation": {"id": KANAL, "conversationType": "channel"},
        "channelData": {"tenant": {"id": TENANT}},
        "entities": [
            {"type": "mention", "text": "<at>Kamil</at>", "mentioned": {"id": KAMIL}},
            {"type": "mention", "text": "<at>Bartek Kowal</at>", "mentioned": {"id": BARTEK}},
        ],
    }
    z = zdarzenie_z_aktywnosci(a)
    assert z.wzmianka and z.tekst == "@Kamil zapytaj @Bartek Kowal o\xa0cennik\ni daj znać"


def test_wzmianka_innej_osoby_to_nie_wzmianka_kamila():
    a = {
        "type": "message",
        "id": "1",
        "text": "<at>Bartek</at> zerknij",
        "recipient": {"id": KAMIL},
        "from": {"id": ANIA},
        "conversation": {"id": KANAL, "conversationType": "channel"},
        "channelData": {"tenant": {"id": TENANT}},
        "entities": [{"type": "mention", "text": "<at>Bartek</at>", "mentioned": {"id": BARTEK}}],
    }
    assert not zdarzenie_z_aktywnosci(a).wzmianka


def test_format_teams():
    assert na_teams("Pierwszy wiersz\nDrugi wiersz") == "Pierwszy wiersz\n\nDrugi wiersz"
    assert na_teams("Lista:\n- jeden\n- dwa") == "Lista:\n\n- jeden\n- dwa"
    assert na_teams("**Suma:** 120 zł") == "**Suma:** 120 zł"
    assert na_teams("<at>Szef</at> <script>") == "&lt;at&gt;Szef&lt;/at&gt; &lt;script&gt;"
    assert na_teams("```\na<b\nc\n```") == "```\na<b\nc\n```"
    cytat = "Treść maila:\n> Do: ewa@firma.example\n> Temat: Oferta\n>\n> Dzień dobry,\nSprawdź, czy 3 > 2."
    assert na_teams(cytat) == (
        "Treść maila:\n\n> Do: ewa@firma.example\n>\n> Temat: Oferta\n>\n> Dzień dobry,\n\nSprawdź, czy 3 &gt; 2."
    )
    tabela = "| Faktura | Kwota |\n|---|---|\n| 1 | 20 zł |"
    assert na_teams(f"Do zapłaty:\n{tabela}\nRazem 20 zł") == f"Do zapłaty:\n\n{tabela}\n\nRazem 20 zł"
    assert na_teams("><at>x</at>") == "&gt;&lt;at&gt;x&lt;/at&gt;"


def test_wzmianka_nie_psuje_cytatu_ani_tabeli(t):
    t.kanal.nazwa_osoby = lambda osoba: "Ania"
    for blok in ("> cytat", "| a | b |", "- punkt", "## Tytuł"):
        assert t.kanal.wiadomosc(blok, ANIA)["text"] == f"<at>Ania</at>\n\n{blok}"
    assert t.kanal.wiadomosc("Gotowe.", ANIA)["text"] == "<at>Ania</at> Gotowe."


def test_tekst_postepu():
    w = Widok(Stan.PRACUJE, 2, ("Czytam.", "Liczę."))
    assert tekst_postepu(w) == "✓ Czytam.\n\n▸ Liczę.\n\n⏳ **Kamil pracuje** · 2 min"


@pytest.mark.parametrize(
    ("adres", "emulator", "wolno"),
    [
        ("https://smba.trafficmanager.net/emea/", False, True),
        ("https://smba.trafficmanager.net/emea/", True, False),
        ("https://europe.botframework.com/", False, True),
        ("http://smba.trafficmanager.net/emea/", False, False),
        ("https://smba.trafficmanager.net.zly.pl/", False, False),
        ("https://zly.pl/?smba.trafficmanager.net", False, False),
        ("http://localhost:56150", False, False),
        ("http://localhost:56150", True, True),
        ("http://10.0.0.5:56150", True, False),
    ],
)
def test_adres_dozwolony(adres, emulator, wolno):
    assert adres_dozwolony(adres, emulator) is wolno


def test_konektor_nie_wysyla_na_obcy_adres():
    with pytest.raises(BladTeams):
        Konektor(emulator=True).wyslij("https://zly.pl/", "a:1", {"type": "message"})


def test_konektor_pobiera_token_raz_i_dokleja_go():
    wywolania = []

    class Odp:
        def __init__(self, d):
            self.d = json.dumps(d).encode()

        def read(self):
            return self.d

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def otworz(req, czas):
        wywolania.append((req.full_url, req.get_header("Authorization")))
        if "login" in req.full_url:
            return Odp({"access_token": "tok-1", "expires_in": 3600})
        return Odp({"id": "99"})

    k = Konektor(app_id="app", haslo="tajne", tenant="t1", otworz=otworz)  # noqa: S106  (atrapa)
    for _ in range(2):
        assert k.wyslij("https://smba.trafficmanager.net/emea/", "a:1", {"type": "message"}) == "99"
    logowania = [w for w in wywolania if "login" in w[0]]
    assert logowania == [("https://login.microsoftonline.com/t1/oauth2/v2.0/token", None)]
    assert [w[1] for w in wywolania if "login" not in w[0]] == ["Bearer tok-1", "Bearer tok-1"]
    assert all("a%3A1" in w[0] for w in wywolania if "login" not in w[0])


def test_emulator_wylaczony_domyslnie():
    from openkamil.app import utworz_api

    r = TestClient(utworz_api()).post("/api/messages", json={})
    assert r.status_code in (404, 405)


def test_emulator_przyjmuje_tylko_adres_na_tym_komputerze(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_TEAMS_EMULATOR", "1")
    ustawienia.cache_clear()
    migruj()
    from openkamil.app import utworz_api

    atrapa = AtrapaTeams()
    try:
        przyjete = []

        class R:
            def powitaj(self, *a):
                return False

            def przyjmij(self, z):
                przyjete.append(z)
                return "zlecenie"

        kanal = TeamsKanal(Konektor(emulator=True))
        monkeypatch.setattr(teams_lokalny(), "_rozmowa", (R(), kanal))
        c = TestClient(utworz_api())
        zly = aktywnosc(atrapa, "1", "hej", serviceUrl="https://smba.trafficmanager.net/emea/")
        assert c.post("/api/messages", json=zly).status_code == 403
        assert c.post("/api/messages", json=aktywnosc(atrapa, "2", "hej")).status_code == 200
        assert [z.tekst for z in przyjete] == ["hej"]
        klik = c.post("/api/messages", json={**aktywnosc(atrapa, "3", ""), "type": "invoke"}).json()
        assert klik["statusCode"] == 200 and klik["type"] == "application/vnd.microsoft.activity.message"
    finally:
        atrapa.shutdown()
        atrapa.server_close()


def teams_lokalny():
    from openkamil.kanaly import teams_lokalny as m

    return m


def test_modul_bez_slacka():
    # Adapter Teams nie zależy od Slacka (osobny komunikator, ten sam rdzeń).
    import ast
    import inspect

    drzewo = ast.parse(inspect.getsource(teams))
    importy = {n.module for n in ast.walk(drzewo) if isinstance(n, ast.ImportFrom)}
    assert not any("slack" in (m or "") for m in importy)
