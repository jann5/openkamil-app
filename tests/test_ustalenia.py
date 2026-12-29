"""Ustalenia z rozmowy: pokrycie w wiadomościach, linki, „nie ustalono”, daty, czytanie wątku i kanału ze Slacka."""

import itertools
from datetime import UTC, date, datetime, timedelta

import pytest
from slack_sdk.errors import SlackApiError

from openkamil import listy, ustalenia
from openkamil.kanaly import slack_ustalenia, slack_wpis
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.ustalenia import Rozmowa, Wiadomosc
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401

SRODA = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
KANAL, INNY_KANAL = "C0MARKETING", "C0ZARZAD00"
ANIA, MAREK, OLA, KAMIL = "UANIA", "UMAREK00", "UOLA0000", "UKAMIL00"


def wiad(autor, tekst, minuty=0, **kw):
    return Wiadomosc(autor, SRODA + timedelta(minutes=minuty), tekst, f"https://x.slack.com/{minuty}", **kw)


def rozmowa(*w):
    r = Rozmowa("wątek", list(w))
    ustalenia.porcja(r)
    return r


def rozmowa_o_stronie():
    return rozmowa(
        wiad("Ania Nowak", "Zróbmy nową stronę na WordPressie. Kto przygotuje teksty?"),
        wiad("Marek Lis", "Biorę to", 1),
        wiad("Kamil", "Mogę pomóc z tekstami do piątku.", 2, kamil=True),
        wiad("Ania Nowak", "Ok, do piątku. @Ola wybierz proszę zdjęcia na stronę główną", 3),
        wiad("Ola Wrona", "A co z budżetem na reklamy w styczniu?", 4),
    )


def test_punkty_maja_linki_osoby_i_daty_liczone_od_dnia_wiadomosci():
    u = ustalenia.zloz(
        rozmowa_o_stronie(),
        {
            "ustalenia": [{"tresc": "Strona na WordPressie", "wiadomosc": 1, "cytat": "nową stronę na WordPressie"}],
            "zadania": [
                {"tresc": "Teksty na stronę", "wiadomosc": 2, "cytat": "Biorę to", "druga_wiadomosc": 3,
                 "kto": "Marek", "termin": "do piątku"},
                {"tresc": "Wybór zdjęć", "wiadomosc": 3, "cytat": "wybierz proszę zdjęcia", "kto": "Ola"},
            ],
            "otwarte": [{"tresc": "Budżet na reklamy", "wiadomosc": 4, "cytat": "co z budżetem na reklamy"}],
        },
    )  # fmt: skip
    teksty, zdjecia = u.ktore("zadania")
    assert (teksty.kto, teksty.data, teksty.wiadomosc.link) == (
        "Marek Lis",
        date(2026, 12, 18),
        "https://x.slack.com/1",
    )
    assert zdjecia.kto == "Ola" and zdjecia.data is None and not zdjecia.termin
    t = ustalenia.tekst(u)
    assert t.index("**Zadania**") < t.index("**Ustalenia**") < t.index("**Do rozstrzygnięcia**")
    assert "do kiedy: piątek 18.12.2026" in t and "do kiedy: nie ustalono" in t
    assert "[Marek Lis, 16.12 10:01](https://x.slack.com/1)" in t and "potwierdza [Ania Nowak" in t


@pytest.mark.parametrize(
    ("punkt", "co"),
    [
        ({"wiadomosc": 1, "cytat": "zamawiamy nowe biurka dla wszystkich"}, "nie ma w wiadomości [1]"),
        ({"wiadomosc": 1, "cytat": "wybierz proszę zdjęcia"}, "jest w [3]"),
        ({"wiadomosc": 9, "cytat": "nową stronę na WordPressie"}, "od 1 do 4"),
        ({"wiadomosc": 2, "cytat": "biorę"}, "co najmniej 3"),
        ({"wiadomosc": 3, "cytat": "Mogę pomóc z tekstami"}, "nie ma w wiadomości"),  # to napisał Kamil
    ],
)
def test_punkt_bez_pokrycia_nie_wchodzi(punkt, co):
    with pytest.raises(BladPamieci, match="nie mają pokrycia") as e:
        ustalenia.zloz(rozmowa_o_stronie(), {"ustalenia": [{"tresc": "x", **punkt}]})
    assert co in str(e.value)


def test_osoba_i_termin_spoza_wiadomosci_to_nie_ustalono():
    u = ustalenia.zloz(
        rozmowa_o_stronie(),
        {"zadania": [{"tresc": "Zdjęcia", "wiadomosc": 3, "cytat": "wybierz proszę zdjęcia", "kto": "Bartek",
                      "termin": "do 20 grudnia", "data": "2026-12-20"}]},
    )  # fmt: skip
    (z,) = u.punkty
    assert not z.kto and not z.termin and z.data is None and len(u.uwagi) == 2


def test_autor_jako_wykonawca_gdy_prosi_kogos_innego_daje_uwage():
    u = ustalenia.zloz(
        rozmowa_o_stronie(),
        {"zadania": [{"tresc": "Zdjęcia", "wiadomosc": 3, "cytat": "wybierz proszę zdjęcia", "kto": "Ania Nowak"}]},
    )
    assert "Ola" in u.uwagi[0]


def test_nieprzeczytana_do_konca_rozmowa_nie_daje_ustalen():
    r = Rozmowa("kanał", [wiad("Ania", f"Wiadomość numer {i} " + "tekst " * 300, i) for i in range(30)])
    pierwsza = ustalenia.porcja(r)
    punkt = {"ustalenia": [{"tresc": "x", "wiadomosc": 1, "cytat": "Wiadomość numer 0"}]}
    assert len(pierwsza) < ustalenia.PORCJA + 4000 and not r.przeczytana
    with pytest.raises(BladPamieci, match="dalej=true"):
        ustalenia.zloz(r, punkt)
    while not r.przeczytana:
        ustalenia.porcja(r)
    assert ustalenia.zloz(r, punkt).punkty


def test_link_przy_kazdej_wiadomosci_od_czlowieka_a_w_dlugiej_rozmowie_z_narzedzia():
    r = rozmowa_o_stronie()
    t = ustalenia.porcja(r)
    assert ustalenia.linki(r) and all(t.count(f"(link: {w.link})") == 1 for w in r.ludzi)
    assert t.count("link:") == len(r.ludzi)
    dluga = Rozmowa("kanał", [wiad("Ania", f"Wiadomość {i}", i % 60) for i in range(ustalenia.LINKI_DO + 1)])
    assert not ustalenia.linki(dluga) and "link:" not in ustalenia.porcja(dluga)


def test_po_angielsku():
    r = rozmowa(wiad("Ann Lee", "I'll send the draft contract by Friday"))
    u = ustalenia.zloz(r, {"jezyk": "en", "zadania": [
        {"tresc": "Send the draft contract", "wiadomosc": 1, "cytat": "send the draft contract", "kto": "Ann",
         "termin": "by Friday"}]})  # fmt: skip
    t = ustalenia.tekst(u)
    assert "who: Ann Lee · due: Friday 18 Dec 2026" in t and "Nothing like this came up" in t


# --- Slack ----------------------------------------------------------------------------------------------------------
_kolejna = itertools.count()


def ts(dni_temu, sekunda=0):
    """Każda wiadomość ma w Slacku inny numer. Zegar Windowsa rusza się co kilkanaście ms, więc sam by tego nie dał."""
    chwila = (datetime.now(UTC) - timedelta(days=dni_temu)).timestamp() + sekunda
    return f"{chwila + next(_kolejna) / 100_000:.6f}"


class Slack:
    token = "t"  # noqa: S105

    def __init__(self):
        self.historia = {KANAL: [], INNY_KANAL: []}
        self.watki = {}
        self.czlonkowie = {KANAL: [ANIA, MAREK, OLA, KAMIL], INNY_KANAL: [MAREK, KAMIL]}
        self.bledy = {}  # (metoda, ile razy się uda) -> kod
        self.wolania = []

    def napisz(self, kto, tekst, t, *, w=None, kanal=KANAL, **kw):
        m = {"ts": t, "user": kto, "text": tekst, **kw}
        if w is None:
            self.historia[kanal].insert(0, m)
        else:
            m["thread_ts"] = w
            root = next(x for x in self.historia[kanal] if x["ts"] == w)
            root.update(thread_ts=w, reply_count=root.get("reply_count", 0) + 1, latest_reply=t)
            self.watki.setdefault(w, []).append(m)
        return t

    def _(self, metoda):
        self.wolania.append(metoda)
        kod, po = self.bledy.get(metoda, (None, 0))
        if kod and self.wolania.count(metoda) > po:
            raise SlackApiError("blad", {"ok": False, "error": kod})

    def auth_test(self):
        return {"user_id": KAMIL, "user": "kamil", "url": "https://firma.slack.com/"}

    def users_list(self, limit, cursor=None):
        return {"members": [{"id": i, "profile": {"display_name": n}} for i, n in
                            ((ANIA, "Ania Nowak"), (MAREK, "Marek Lis"), (OLA, "Ola Wrona"))]}  # fmt: skip

    def users_info(self, user):
        return {"user": {"name": user}}

    def conversations_list(self, **_):
        return {"channels": [{"id": KANAL, "name": "marketing", "is_member": True},
                             {"id": INNY_KANAL, "name": "zarzad", "is_member": True}]}  # fmt: skip

    def conversations_info(self, channel):
        return {"channel": {"id": channel, "is_private": channel == INNY_KANAL}}

    def conversations_members(self, channel, limit, cursor=None):
        return {"members": self.czlonkowie[channel]}

    def conversations_history(self, channel, oldest, latest, limit, cursor=None):
        self._("conversations_history")
        w = [m for m in self.historia[channel] if float(oldest) <= float(m["ts"]) <= float(latest)]
        i = int(cursor or 0)
        dalej = str(i + limit) if i + limit < len(w) else ""
        return {"messages": w[i : i + limit], "response_metadata": {"next_cursor": dalej}}

    def conversations_replies(self, channel, ts, limit, cursor=None):
        self._("conversations_replies")
        for root, odp in self.watki.items():
            if ts == root or any(m["ts"] == ts for m in odp):
                return {"messages": [next(m for m in self.historia[channel] if m["ts"] == root), *odp]}
        return {"messages": [m for m in self.historia[channel] if m["ts"] == ts]}


@pytest.fixture
def slack(monkeypatch):
    s = Slack()
    for d in ("_osoby", "_nazwy", "_ludzie", "_listy"):
        monkeypatch.setattr(slack_wpis, d, {})
    monkeypatch.setattr(slack_wpis, "klient", lambda _z: s)
    monkeypatch.setattr(slack_ustalenia.time, "sleep", lambda _s: None)
    return s


@pytest.fixture
def kamil(mcp, monkeypatch):  # noqa: F811
    def sesja(watek="1.0", gdzie=None, rozmowa=KANAL):
        monkeypatch.setattr("tests.test_pliki.GDZIE", gdzie or Gdzie(f"slack:T1:{ANIA}", "slack:T1", autor=ANIA))
        narzedzie, _, praca = mcp(miejsce=Miejsce("slack", "T1", rozmowa, watek))
        praca.slowa = praca.slowa or ("Zrób ustalenia z tej rozmowy.",)
        return (
            lambda n, **a: (
                narzedzie(n, **a) if n == "rozmowa_cala" else narzedzie("narzedzia_wywolaj", nazwa=n, argumenty=a)
            ),
            praca,
        )

    return sesja


def test_kanal_z_watkami_takze_zaczetymi_przed_okresem_a_potem_lista(slack, kamil):
    stary = slack.napisz(ANIA, "Targi w marcu: kto zamawia stoisko?", ts(10))
    slack.napisz(MAREK, "Zamówię stoisko na targi", ts(1), w=stary)
    slack.napisz(ANIA, "To zostało sprzed okresu", ts(9))
    nowy = slack.napisz(OLA, "Kupujemy &amp; wieszamy baner <https://sklep.pl|ze sklepu>, <@UMAREK00>?", ts(2))
    slack.napisz(MAREK, "Tak, kupujemy ten baner", ts(2, 5), w=nowy)
    slack.napisz(KAMIL, "Jasne!", ts(2, 9), w=nowy)
    slack.napisz(ANIA, "dołączyła", ts(1), subtype="channel_join")
    prosba = slack.napisz(ANIA, "<@UKAMIL00> zrób ustalenia z tej rozmowy", ts(0))
    wolaj, praca = kamil(prosba)

    t, blad = wolaj("rozmowa_cala")
    assert not blad and "tylko prośba" in t and "To już koniec" in t and "nie są do ciebie" in t
    assert "[2] " in t and "Zamówię stoisko" in t and "sprzed okresu" not in t and "dołączyła" not in t
    assert "Kupujemy & wieszamy baner ze sklepu, @Marek Lis?" in t and "[Kamil, bez numeru]" in t

    zadania = [
        {"tresc": "Zamówić stoisko", "wiadomosc": 2, "cytat": "Zamówię stoisko na targi", "kto": "Marek"},
        {"tresc": "Kupić baner", "wiadomosc": 4, "cytat": "Tak, kupujemy ten baner"},
    ]
    t, blad = wolaj("ustalenia_z_rozmowy", zadania=zadania, lista="Zadania marketing")
    assert not blad and "kto: Marek Lis" in t and "kto: nie ustalono" in t and "Założona lista" in t
    assert f"https://firma.slack.com/archives/{KANAL}/p" in t and f"thread_ts={stary}" in t
    w = listy.znajdz(praca.gdzie, praca.miejsce, "Zadania marketing")
    assert w.wierszy == 2 and w.zakres == "zespol"
    listy.zapisz(praca.gdzie, w, listy.z_obiektow(w.kolumny, [{listy.NR: 1, "Zrobione": True}]), slowa=())

    # Drugi raz ta sama rozmowa, inne słowa zadania: nic się nie dubluje i odhaczenie zostaje.
    zadania[1]["tresc"] = "Zakup banera"
    t, _ = wolaj("ustalenia_z_rozmowy", zadania=zadania, lista="zadania marketing")
    wiersze = listy.zapytaj(w, 'SELECT "Zadanie", "Zrobione" FROM lista').wiersze
    assert len(wiersze) == 2 and wiersze[0] == ("Zamówić stoisko", "tak") and "Pominięte: 1" in t


def test_watek_z_linku_do_odpowiedzi_i_z_kanalu_prywatnego(slack, kamil):
    root = slack.napisz(MAREK, "Podnosimy ceny od lutego", ts(3), kanal=INNY_KANAL)
    slack.napisz(MAREK, "Cennik zrobię do piątku", ts(2), w=root, kanal=INNY_KANAL)
    link = f"https://firma.slack.com/archives/{INNY_KANAL}/p{root.replace('.', '')}"
    wolaj, _ = kamil()
    t, blad = wolaj("rozmowa_cala", link=link)  # Ani nie ma na tym kanale
    assert blad and "nie ma na tym kanale" in t and "ceny" not in t
    slack.czlonkowie[INNY_KANAL].append(ANIA)
    t, blad = wolaj("rozmowa_cala", kanal="#zarzad", dni=5)  # teraz jest, ale odpowiedź czytałby cały zespół
    assert blad and "nie mają dostępu" in t and "ceny" not in t
    wolaj, _ = kamil(rozmowa="D1", gdzie=Gdzie(f"slack:T1:{ANIA}", "slack:T1", autor=ANIA, prywatna=True))
    t, blad = wolaj("rozmowa_cala", link=link)
    assert not blad and "Podnosimy ceny" in t and "Cennik zrobię" in t


def test_bledy_slacka_i_pusty_okres(slack, kamil):
    wolaj, _ = kamil()
    t, blad = wolaj("ustalenia_z_rozmowy", ustalenia=[])
    assert blad and "najpierw przeczytaj" in t
    t, blad = wolaj("rozmowa_cala", od="2026-01-01", do="2026-01-02")
    assert not blad and "nie ma tu wiadomości od ludzi" in t
    assert wolaj("rozmowa_cala", od="2026-01-01", do="2026-12-02")[1]
    assert "Nie widzę w tym Slacku kanału #sprzedaz" in wolaj("rozmowa_cala", kanal="#sprzedaz")[0]
    slack.bledy["conversations_history"] = ("missing_scope", 0)
    t, blad = wolaj("rozmowa_cala", dni=3)
    assert blad and "Administrator Slacka" in t


def test_przerwane_polaczenie_w_polowie_mowi_czego_brakuje(slack, kamil):
    for i in range(300):
        slack.napisz(ANIA, f"Sprawa {i}", ts(2, i))
    glowne = [slack.napisz(MAREK, f"Wątek {i}", ts(1, i)) for i in range(3)]
    for w in glowne:
        slack.napisz(OLA, "Zgoda na to", ts(0.5), w=w)
    slack.bledy = {"conversations_history": ("internal_error", 1), "conversations_replies": ("ratelimited", 1)}
    wolaj, praca = kamil()
    t, blad = wolaj("rozmowa_cala", dni=4)
    assert not blad and "starszych z tego okresu nie" in t and "w 2 wątkach" in t
    assert len(praca.rozmowa_do_ustalen.ludzi) == 201


def test_zadania_z_rozmowy_prywatnej_nie_wchodza_na_liste_zespolu(slack, kamil):
    """Listę widzi cały zespół, a osoba prosiła prywatnie i nie wskazała tej listy: narzędzie mówi, co dalej."""
    zespol = Gdzie("slack:T1", "slack:T1")
    ks = listy.kolumny(ustalenia.kolumny_listy("pl")[0])
    listy.zaloz(zespol, Miejsce("slack", "T1", KANAL, "1.1"), "Zadania biura", ks, zakres="zespol")
    root = slack.napisz(MAREK, "Cennik zrobię do piątku", ts(3))
    prywatnie = Gdzie(f"slack:T1:{ANIA}", "slack:T1", autor=ANIA, prywatna=True)
    wolaj, praca = kamil(rozmowa="D1", gdzie=prywatnie)
    assert not wolaj("rozmowa_cala", link=f"https://firma.slack.com/archives/{KANAL}/p{root.replace('.', '')}")[1]
    zadania = [{"tresc": "Cennik", "wiadomosc": 1, "cytat": "Cennik zrobię do piątku", "kto": "Marek"}]
    praca.slowa = ("zrób z tego ustalenia",)
    t, blad = wolaj("ustalenia_z_rozmowy", zadania=zadania, lista="Zadania biura")
    assert not blad and "kto: Marek Lis" in t and "lista nie" in t and "pytania_zadaj" in t
    w = listy.znajdz(zespol, Miejsce("slack", "T1", KANAL, "1.1"), "Zadania biura")
    assert w.wierszy == 0
